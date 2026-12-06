"""Everything that uses OpenAI. Each function has a plain fallback, so the demo still runs
without an API key or without Wi-Fi.

Where AI is used, and where it deliberately is not:
  * Reading flyers -> a draft listing that a volunteer reviews.   (AI)
  * Understanding a resident's message (language, place).         (AI)
  * Transcribing WhatsApp voice notes.                              (AI)
  * Translating the reply into languages beyond English/Spanish.    (AI, facts kept exact)
  * Deciding whether food is available.                             (never AI: staff only)
"""
from __future__ import annotations

import base64
import json
import re

from . import config

_client = None


def enabled() -> bool:
    return bool(config.OPENAI_API_KEY)


def client():
    global _client
    if _client is None:
        from openai import OpenAI

        _client = OpenAI(api_key=config.OPENAI_API_KEY, max_retries=0, timeout=6)
    return _client


def _structured(prompt: str, schema: dict, name: str, image: tuple[bytes, str] | None = None) -> dict:
    """One call to the Responses API with Structured Outputs: the reply must match `schema`."""
    content: list[dict] = [{"type": "input_text", "text": prompt}]
    if image:
        data, mime = image
        content.append({"type": "input_image", "image_url": f"data:{mime};base64,{base64.b64encode(data).decode()}"})
    resp = client().responses.create(
        model=config.OPENAI_MODEL,
        input=[{"role": "user", "content": content}],
        text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
    )
    return json.loads(resp.output_text)


def _nullable(kind: str = "string") -> dict:
    return {"type": [kind, "null"]}


# ---- 1. Flyers ------------------------------------------------------------------------------
FLYER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": _nullable(),
        "organization": _nullable(),
        "address": _nullable(),
        "date": {"type": ["string", "null"], "description": "YYYY-MM-DD if the flyer gives a full date, else as written"},
        "start_time": {"type": ["string", "null"], "description": "24-hour HH:MM"},
        "end_time": {"type": ["string", "null"], "description": "24-hour HH:MM"},
        "requirements": {"type": "array", "items": {"type": "string"}},
        "notes": _nullable(),
        "uncertain_fields": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "organization", "address", "date", "start_time", "end_time",
                 "requirements", "notes", "uncertain_fields"],
}

FLYER_PROMPT = (
    "You are digitizing a food distribution announcement for volunteers to review. "
    "Extract only what the announcement states. Use null for anything not stated; never guess. "
    "Times in 24-hour HH:MM. Requirements are things a person must bring or qualify for "
    "(ID, proof of address, own bags, appointment). List any field you were unsure about in uncertain_fields.\n\n"
)


def extract_flyer(text: str | None = None, image: tuple[bytes, str] | None = None) -> dict:
    if enabled():
        try:
            draft = _structured(FLYER_PROMPT + (text or ""), FLYER_SCHEMA, "flyer", image)
            draft["_source"] = f"OpenAI {config.OPENAI_MODEL}"
            return draft
        except Exception as e:  # keep the demo alive if the API call fails
            draft = _fallback_flyer(text or "")
            draft["_source"] = f"fallback (OpenAI error: {e.__class__.__name__})"
            return draft
    draft = _fallback_flyer(text or "")
    draft["_source"] = "fallback (no OPENAI_API_KEY)"
    if image and not text:
        draft["notes"] = "Reading photos needs an OpenAI key. Paste the flyer's text instead, or fill in the fields."
    return draft


_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)", re.I)


def _to_24h(h: str, m: str | None, ampm: str) -> str:
    hour = int(h) % 12 + (12 if ampm.lower().startswith("p") else 0)
    return f"{hour:02d}:{m or '00'}"


def _fallback_flyer(text: str) -> dict:
    """Regex-only extraction. Good enough for typed announcements, not for photos."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    times = [_to_24h(*m) for m in _TIME.findall(text)]
    address = next((l for l in lines if re.search(r"\d+\s+\w+.*\b(st|street|ave|avenue|blvd|pl|place|rd|road)\b", l, re.I)), None)
    date = next((m.group(0) for m in [re.search(
        r"\b(mon|tues?|wed(nes)?|thu(rs)?|fri|sat(ur)?|sun)(day)?\b[^\n,]*|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}",
        text, re.I)] if m), None)
    reqs = [l for l in lines if re.search(r"\b(ID|bring|proof|bags?|appointment|register)\b", l, re.I)]
    return {
        "title": lines[0] if lines else None,
        "organization": None,
        "address": address,
        "date": date.strip() if date else None,
        "start_time": times[0] if times else None,
        "end_time": times[1] if len(times) > 1 else None,
        "requirements": reqs,
        "notes": None,
        "uncertain_fields": ["organization", "date"] if text else [],
    }


# ---- 2. Resident messages --------------------------------------------------------------------
RESIDENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "language": {"type": "string", "description": "ISO 639-1 code of the message, e.g. en, es, fa, ar"},
        "place": {"type": ["string", "null"], "description": "Landmark, street, address or neighborhood the person says they are near, in English"},
        "about_food": {"type": "boolean"},
    },
    "required": ["language", "place", "about_food"],
}

_SPANISH = re.compile(r"\b(necesito|comida|estoy|cerca|d[oó]nde|hola|gracias|hoy|ayuda|despensa|biblioteca|parque)\b", re.I)


def parse_resident(text: str) -> dict:
    if enabled():
        try:
            return _structured(
                "A resident messaged a food-assistance line. Identify their language, the place they say "
                "they are near (translated to English, like the library; keep street addresses as written), and whether they are asking about food.\n\nMessage: " + text,
                RESIDENT_SCHEMA, "resident",
            )
        except Exception:
            pass
    return {"language": "es" if _SPANISH.search(text) else "en", "place": None, "about_food": True}


LOCATE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "found": {"type": "boolean"},
        "lat": {"type": ["number", "null"]},
        "lng": {"type": ["number", "null"]},
        "label": {"type": ["string", "null"], "description": "Short name for the place, e.g. 370 Jay St"},
    },
    "required": ["found", "lat", "lng", "label"],
}


def locate(place: str) -> dict | None:
    """Approximate coordinates for an address or landmark the resident typed.
    Demo stand-in for a real geocoder (Google, Mapbox or OpenStreetMap) in production."""
    if not enabled() or not place:
        return None
    try:
        out = _structured(
            "Give approximate latitude and longitude for this place a person typed. If it is a street address or a "
            "well-known landmark you can place with confidence, set found=true. If you are not confident, set "
            "found=false and leave the coordinates null. Do not guess.\n\nPlace: " + place,
            LOCATE_SCHEMA, "locate",
        )
    except Exception:
        return None
    if out.get("found") and out.get("lat") is not None and out.get("lng") is not None:
        return out
    return None


def translate(message: str, language: str) -> str:
    """Only used for languages without a built-in template. Names, numbers and times stay exact."""
    if not enabled():
        return message
    try:
        resp = client().responses.create(
            model=config.OPENAI_MODEL,
            input=(f"Translate this WhatsApp message into the language with ISO code '{language}'. "
                   "Keep names, addresses, numbers, distances and times exactly as written. "
                   "Add nothing. Reply with the translation only.\n\n" + message),
        )
        return resp.output_text.strip()
    except Exception:
        return message


# ---- 3. Voice notes --------------------------------------------------------------------------
def transcribe(audio: bytes, filename: str = "voice.ogg") -> str:
    if not enabled():
        return ""
    result = client().audio.transcriptions.create(model=config.OPENAI_TRANSCRIBE_MODEL, file=(filename, audio))
    return result.text