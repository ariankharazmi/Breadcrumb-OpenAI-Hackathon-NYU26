"""Breadcrumb web server (FastAPI).

Run:  uvicorn app.main:app --reload --port 8000
Then open http://localhost:8000 for the demo dashboard.
Point your Twilio WhatsApp sandbox's "When a message comes in" URL at https://<your-ngrok-url>/whatsapp
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from contextlib import asynccontextmanager
from xml.sax.saxutils import escape

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, bot, briefing, config, seed, store
from .mesh import mesh


@asynccontextmanager
async def lifespan(_app: FastAPI):
    seed.run()
    bot.reset()
    yield


app = FastAPI(title=config.APP_NAME, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=config.ROOT / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(config.ROOT / "static" / "index.html")


# ---- Dashboard state --------------------------------------------------------------------------
@app.get("/api/state")
def state():
    return {
        "app_name": config.APP_NAME,
        "now": time.time(),
        "fresh_minutes": config.FRESH_MINUTES,
        "ai": {"enabled": ai.enabled(), "model": config.OPENAI_MODEL if ai.enabled() else None},
        "directory": store.list_sites(),
        "events": store.list_events(),
        "sync_log": store.recent_log(),
        "unmatched": store.unmatched_requests(),
        "landmarks": {name: coords for name, (coords, _) in bot.LANDMARKS.items()},
        "mesh": mesh.snapshot(),
        "outbox": bot.OUTBOX[-50:],
        "line": bot.LINE[-60:],
        "phone": {
            "number": config.TWILIO_SANDBOX_NUMBER,
            "join": config.TWILIO_SANDBOX_JOIN,
            "webhook": f"{config.PUBLIC_URL}/whatsapp" if config.PUBLIC_URL else None,
            "alerts_enabled": bool(config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN),
        },
    }


@app.post("/api/reset")
def reset():
    seed.run()
    bot.reset()
    return {"ok": True}


# ---- 1. Flyer review --------------------------------------------------------------------------
@app.post("/api/flyer/extract")
async def flyer_extract(file: UploadFile | None = File(None), text: str = Form("")):
    image = None
    if file is not None and file.filename:
        data = await file.read()
        if len(data) > 8 * 1024 * 1024:
            raise HTTPException(413, "Image too large (8 MB max)")
        image = (data, file.content_type or "image/jpeg")
    if not image and not text.strip():
        raise HTTPException(400, "Upload a flyer photo or paste its text")
    return ai.extract_flyer(text=text or None, image=image)


class Draft(BaseModel):
    title: str | None = None
    organization: str | None = None
    address: str | None = None
    date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    requirements: list[str] = []
    notes: str | None = None


@app.post("/api/flyer/publish")
def flyer_publish(draft: Draft):
    event_id = store.publish_event(draft.model_dump())
    return {"ok": True, "id": event_id}


# ---- 2-4. Staff updates, outages, replay -------------------------------------------------------
class StatusBody(BaseModel):
    status: str  # AVL | OUT | CLS


@app.post("/api/sites/{code}/status")
async def post_status(code: str, body: StatusBody):
    if code not in {s["code"] for s in store.list_sites()}:
        raise HTTPException(404, "Unknown site")
    text = await mesh.post_update(code, body.status)
    return {"packet": text, "bytes": len(text.encode())}


class Toggle(BaseModel):
    on: bool


@app.post("/api/sites/{code}/internet")
def set_internet(code: str, body: Toggle):
    if code not in mesh.nodes:
        raise HTTPException(404, "Site is not on the mesh")
    mesh.set_internet(code, body.on)
    return {"ok": True}


@app.post("/api/cell")
def set_cell(body: Toggle):
    mesh.cell_up = body.on
    return {"ok": True}


@app.post("/api/outage")
def outage(body: Toggle):
    """on=True: Wi-Fi and cell service both down around the partner sites. on=False: everything back."""
    mesh.cell_up = not body.on
    for code in mesh.nodes:
        mesh.set_internet(code, not body.on)
    return {"ok": True}


class ReplayBody(BaseModel):
    site: str
    seq: int


@app.post("/api/replay")
async def replay(body: ReplayBody):
    if body.seq not in mesh.history.get(body.site, {}):
        raise HTTPException(404, "That update was never sent")
    text = await mesh.replay(body.site, body.seq)
    return {"packet": text}


# ---- 5. Residents -----------------------------------------------------------------------------
class ChatBody(BaseModel):
    text: str = ""
    lat: float | None = None
    lng: float | None = None
    session: str | None = None


@app.post("/api/chat")
def chat(body: ChatBody):
    """The dashboard's WhatsApp simulator. Same code path as the real webhook below."""
    return bot.answer(body.text, body.lat, body.lng, session=body.session, channel="sim")


@app.post("/api/briefing")
def coordinator_briefing():
    return briefing.write()


def _twilio_signature_ok(request: Request, params: dict) -> bool:
    """Twilio signs each webhook: HMAC-SHA1 of the public URL plus the sorted form fields."""
    url = config.PUBLIC_URL + request.url.path
    payload = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(config.TWILIO_AUTH_TOKEN.encode(), payload.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), request.headers.get("X-Twilio-Signature", ""))


def _twiml(message: str) -> Response:
    return Response(f"<?xml version='1.0' encoding='UTF-8'?><Response><Message>{escape(message)}</Message></Response>",
                    media_type="application/xml")


@app.get("/whatsapp")
def whatsapp_check():
    """Open this URL in a browser to check your tunnel works before pasting it into Twilio."""
    return Response("Breadcrumb webhook is up. Paste this URL into Twilio (method POST).", media_type="text/plain")


@app.post("/whatsapp")
async def whatsapp(request: Request):
    """Twilio webhook for WhatsApp and SMS. Twilio expects TwiML back within 15 seconds."""
    form = await request.form()
    params = {k: str(v) for k, v in form.items()}
    if config.TWILIO_VALIDATE and not _twilio_signature_ok(request, params):
        raise HTTPException(403, "Bad Twilio signature")

    sender = params.get("From", "")
    body = params.get("Body", "").strip()

    def reply(text: str) -> Response:
        if sender:
            bot.mirror(sender, "out", text)
        return _twiml(text)

    # A staff phone texting a signed status packet (the SMS fallback when Wi-Fi is down).
    if body.startswith("BC1|"):
        if sender:
            bot.mirror(sender, "in", body, kind="staff")
        result = store.ingest_packet(body, via="SMS from staff phone")
        if result["decision"] == "applied":
            return reply(f"Recorded update #{result['seq']}.")
        return reply(result["reason"])

    lat = float(params["Latitude"]) if params.get("Latitude") else None
    lng = float(params["Longitude"]) if params.get("Longitude") else None

    # A voice note: download it from Twilio (needs your account credentials) and transcribe it.
    if params.get("NumMedia", "0") != "0" and params.get("MediaContentType0", "").startswith("audio"):
        if not (ai.enabled() and config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN):
            if sender:
                bot.mirror(sender, "in", "[voice note]")
            return reply("Voice notes aren't set up yet. Please type where you are, like “food near the library”.")
        async with httpx.AsyncClient(follow_redirects=True, timeout=10) as http:
            audio = await http.get(params["MediaUrl0"], auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN))
        heard = ai.transcribe(audio.content)
        body = heard or body
        shown = f"[voice note] {heard}" if heard else "[voice note]"
    elif lat is not None:
        label = params.get("Label") or params.get("Address") or ""
        shown = f"[location pin] {label}".strip() + (f"\n{body}" if body else "")
    else:
        shown = body
    if sender:
        bot.mirror(sender, "in", shown)

    channel = "whatsapp" if sender.startswith("whatsapp:") else "sms"
    return reply(bot.answer(body, lat, lng, session=sender or None, channel=channel)["reply"])
