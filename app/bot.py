"""The resident-facing answer. Used by the Twilio WhatsApp/SMS webhook and by the dashboard's simulator.

The answer comes only from the directory: the nearest pantry whose staff confirmed food
("Food available" or "Running low") within FRESH_MINUTES. Hours alone are never enough.

Conversations are remembered in memory only, for SESSION_MINUTES, so the bot can:
  * answer "anything else?" with the next option,
  * reply sensibly to "thanks",
  * send a heads-up if the pantry it recommended runs out before they get there.
Nothing about the conversation is written to disk; it's dropped when the time is up.
"""
from __future__ import annotations

import itertools
import math
import re
import time

from . import ai, config, outbound, store

# Demo landmarks. A real deployment would use a geocoder limited to the service area.
LANDMARKS = {
    "Main St library": ((40.7142, -73.9875), ["main st library", "library", "biblioteca"]),
    "Hope Park": ((40.7195, -73.9850), ["hope park", "park", "parque"]),
    "the bus terminal": ((40.7110, -73.9910), ["bus terminal", "terminal", "bus station", "estación"]),
    "Grand St": ((40.7188, -73.9940), ["grand st", "grand street", "calle grand"]),
    "Hudson Houses": ((40.7298, -74.0038), ["hudson houses", "hudson"]),
}
MAX_MILES = 1.0  # walking distance

REQUIREMENTS_ES = {"No ID needed": "No se necesita ID", "Photo ID requested": "Se pide identificación con foto"}

THANKS = re.compile(r"^\W*(thanks?|thank you|thx|ty|ok(ay)?|cool|great|got it|gracias|vale|bye|adi[oó]s)\b", re.I)
MORE = re.compile(r"\b(anything else|any other|other (place|option|site|pantr)\w*|another|something else|"
                  r"otro|otra|m[aá]s opciones|alg[uú]n otro|otra opci[oó]n)\b", re.I)

SESSIONS: dict[str, dict] = {}   # conversation key (phone number or simulator id) -> what we told them
OUTBOX: list[dict] = []          # messages the server sent on its own, for the dashboard simulator
LINE: list[dict] = []            # real WhatsApp/SMS traffic, mirrored on the dashboard (numbers masked)
_ids = itertools.count(1)


def reset() -> None:
    SESSIONS.clear()
    OUTBOX.clear()
    LINE.clear()


def mask(number: str) -> str:
    digits = "".join(ch for ch in number if ch.isdigit())
    kind = "WhatsApp" if number.startswith("whatsapp:") else "SMS"
    return f"{kind} ···{digits[-4:]}" if digits else kind


def mirror(number: str, direction: str, text: str, kind: str = "reply") -> None:
    """Record a real phone message for the dashboard. Masked number, in memory only, last 60 kept."""
    LINE.append({"id": next(_ids), "who": mask(number), "dir": direction, "text": text, "kind": kind, "at": time.time()})
    del LINE[:-60]


def _purge() -> None:
    cutoff = time.time() - config.SESSION_MINUTES * 60
    for key in [k for k, s in SESSIONS.items() if s["at"] < cutoff]:
        del SESSIONS[key]


# ---- helpers ------------------------------------------------------------------------------------
def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def walk_minutes(mi: float) -> int:
    """About 20 minutes per mile, rounded to 5."""
    return max(5, int(round(mi * 20 / 5)) * 5)


def directions(site: dict) -> str:
    return f"https://www.google.com/maps/dir/?api=1&destination={site['lat']},{site['lng']}&travelmode=walking"


def find_place(*texts: str | None):
    for text in texts:
        if not text:
            continue
        low = text.lower()
        for name, (coords, aliases) in LANDMARKS.items():
            if any(a in low for a in aliases):
                return name, coords
    return None


def clock(ts: int) -> str:
    t = time.localtime(ts)
    hour = t.tm_hour % 12 or 12
    return f"{hour}:{t.tm_min:02d} {'a.m.' if t.tm_hour < 12 else 'p.m.'}"


def pantries_near(here: tuple[float, float]) -> list[dict]:
    out = [s for s in store.list_sites() if s["kind"] == "pantry"]
    for s in out:
        s["miles"] = miles(here, (s["lat"], s["lng"]))
    return sorted(out, key=lambda s: s["miles"])


def confirmed(here: tuple[float, float], exclude=()) -> list[dict]:
    now = int(time.time())
    return [s for s in pantries_near(here)
            if s["status"] in ("AVL", "LOW") and store.is_fresh(s["ts"], now)
            and s["miles"] <= MAX_MILES and s["code"] not in exclude]


def describe(site: dict, es: bool, header: str | None = None) -> str:
    reqs = site["requirements"] or ""
    walk = walk_minutes(site["miles"])
    if es:
        lines = [header or "Hay comida hoy en:", f"*{site['name']}*",
                 f"{site['address']} · a unos {walk} minutos a pie",
                 f"Horario: {site['hours']} · {REQUIREMENTS_ES.get(reqs, reqs)}",
                 f"Confirmado por el personal a las {clock(site['ts'])}"]
        if site["status"] == "LOW":
            lines.append("Queda poca comida; ve pronto.")
        lines.append(f"Cómo llegar: {directions(site)}")
    else:
        lines = [header or "Food is available today at:", f"*{site['name']}*",
                 f"{site['address']} · about a {walk}-minute walk",
                 f"Open {site['hours']} · {reqs}",
                 f"Confirmed by staff at {clock(site['ts'])}"]
        if site["status"] == "LOW":
            lines.append("They're running low, so go soon.")
        lines.append(f"Directions: {directions(site)}")
    return "\n".join(lines)


# ---- answering ----------------------------------------------------------------------------------
def answer(text: str, lat: float | None = None, lng: float | None = None,
           session: str | None = None, channel: str = "sim") -> dict:
    _purge()
    text = text or ""
    s = SESSIONS.get(session) if session else None
    parsed = ai.parse_resident(text)
    lang = parsed.get("language") or "en"
    if s and not re.search(r"[a-zA-Z]{4,}", text.replace("thanks", "")):
        lang = s["lang"]  # very short replies keep the conversation's language
    es = lang == "es"

    demo_note = ""
    located = None
    if lat is None and not find_place(parsed.get("place"), text) and not THANKS.match(text) \
            and not (s and MORE.search(text)) and parsed.get("place"):
        located = ai.locate(parsed["place"])  # GPT turns a typed address into approximate coordinates
        if located:
            lat, lng = located["lat"], located["lng"]

    if lat is not None and lng is not None:
        default = located["label"] if located and located.get("label") else ("tu ubicación" if es else "your location")
        place, here = default, (lat, lng)
        sites = store.list_sites()
        if config.DEMO_SNAP_MILES and sites and min(miles(here, (x["lat"], x["lng"])) for x in sites) > config.DEMO_SNAP_MILES:
            place, here = "Main St library", LANDMARKS["Main St library"][0]
            demo_note = (f"\n\n(Demo: {default} está fuera del vecindario de prueba, así que usé Main St library.)" if es
                         else f"\n\n(Demo: {default} is outside the demo neighborhood, so I used Main St library.)")
    else:
        found = find_place(parsed.get("place"), text)
        if found:
            place, here = found
        elif THANKS.match(text):
            return _done("De nada. Escríbenos cuando necesites comida." if es
                         else "You're welcome. Text again anytime you need food.", lang, None, None)
        elif s and MORE.search(text):
            return _next_option(s, es, lang)
        else:
            return _done("¿Cerca de qué lugar o calle estás? También puedes compartir tu ubicación." if es
                         else "What landmark or street are you near? You can also share your location.",
                         lang, None, None)

    options = confirmed(here)
    if session:
        SESSIONS[session] = {"here": here, "place": place, "lang": lang, "channel": channel,
                             "site": options[0]["code"] if options else None,
                             "shown": [options[0]["code"]] if options else [], "at": time.time()}

    if not options:
        store.log_request(*here, matched=False, lang=lang)
        return _done(f"No tengo una opción confirmada recientemente cerca de {place}. "
                     "Puedes preguntar en el mostrador de cualquier sitio participante." if es else
                     f"I don't have a recently confirmed option near {place}. "
                     "You can also ask at the desk of any partner site.", lang, False, place)

    best = options[0]
    msg = describe(best, es)
    out = [p for p in pantries_near(here) if p["status"] == "OUT" and p["miles"] < best["miles"]]
    if out:
        o = out[0]
        msg += (f"\n\nEvita {o['name']} por ahora: se quedó sin comida a las {clock(o['ts'])}." if es
                else f"\n\nSkip {o['name']} for now: it ran out of food at {clock(o['ts'])}.")
    store.log_request(*here, matched=True, lang=lang)
    return _done(msg + demo_note, lang, True, place)


def _next_option(s: dict, es: bool, lang: str) -> dict:
    options = confirmed(s["here"], exclude=s["shown"])
    s["at"] = time.time()
    if not options:
        return _done("Es la única opción cercana con comida confirmada ahora mismo." if es
                     else "That's the only nearby site with food confirmed right now.", lang, None, s["place"])
    nxt = options[0]
    s["shown"].append(nxt["code"])
    return _done(describe(nxt, es, header="Otra opción:" if es else "Another option:"), lang, True, s["place"])


def _done(reply: str, lang: str, matched: bool | None, place: str | None) -> dict:
    if lang not in ("en", "es"):  # templates exist for English and Spanish; AI translates the rest
        reply = ai.translate(reply, lang)
    return {"reply": reply, "language": lang, "matched": matched, "place": place}


# ---- "don't go" alerts ----------------------------------------------------------------------------
def on_status_applied(update) -> None:
    """Called by the directory for every accepted update. If a pantry we recommended ran out or closed,
    tell the people we sent there in the last SESSION_MINUTES, and give them the next option."""
    if update.status not in ("OUT", "CLS"):
        return
    _purge()
    site = next((x for x in store.list_sites() if x["code"] == update.site), None)
    if not site:
        return
    sent = 0
    for key, s in list(SESSIONS.items()):
        if s.get("site") != update.site:
            continue
        es = s["lang"] == "es"
        what_es = "se quedó sin comida" if update.status == "OUT" else "cerró"
        what_en = "just ran out of food" if update.status == "OUT" else "just closed"
        msg = (f"Aviso: {site['name']} {what_es} ({clock(update.ts)})." if es
               else f"Update: {site['name']} {what_en} ({clock(update.ts)}).")
        options = confirmed(s["here"], exclude=[update.site])
        if options:
            msg += "\n\n" + describe(options[0], es, header="Todavía hay comida en:" if es else "Food is still available at:")
            s["site"] = options[0]["code"]
            s["shown"].append(options[0]["code"])
        else:
            msg += ("\n\nNo tengo otra opción confirmada cerca ahora. Puedes preguntar en cualquier sitio participante." if es
                    else "\n\nI don't have another confirmed option nearby right now. You can ask at any partner desk.")
            s["site"] = None
        if s["lang"] not in ("en", "es"):
            msg = ai.translate(msg, s["lang"])
        _deliver(key, s["channel"], msg)
        sent += 1
    if sent:
        store.log("alert", update.site, update.seq, update.status, "applied",
                  f"Heads-up sent to {sent} resident(s) we had sent to {site['name']}", "resident line")


def _deliver(key: str, channel: str, text: str) -> None:
    if channel == "sim":
        OUTBOX.append({"id": next(_ids), "session": key, "text": text, "at": time.time()})
        del OUTBOX[:-50]
    else:
        mirror(key, "out", text, kind="alert")
        outbound.send(key, text)


store.listeners.append(on_status_applied)