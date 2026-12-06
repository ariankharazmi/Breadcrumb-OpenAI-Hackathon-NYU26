"""Coordinator briefing: turns the directory, the audit log and unmatched requests into a short to-do list.

The facts are computed in code. AI only writes them up in plain language (and is told not to add
anything). Without an API key, the same facts come out as template bullets.
"""
from __future__ import annotations

import json
import time

from . import ai, bot, config, store


def facts() -> dict:
    now = int(time.time())
    sites = store.list_sites()
    pantries = [s for s in sites if s["kind"] == "pantry"]

    status = []
    for s in pantries:
        age = round((now - s["ts"]) / 60) if s["ts"] else None
        status.append({"site": s["name"], "status": s["status_label"] or "No update",
                       "minutes_since_update": age, "fresh": s["fresh"]})

    # Group unmatched requests by the nearest named place, so "7 near Grand St" is countable.
    places = {name: coords for name, (coords, _) in bot.LANDMARKS.items()}
    groups: dict[str, int] = {}
    for r in store.unmatched_requests():
        name = min(places, key=lambda n: bot.miles((r["lat"], r["lng"]), places[n]))
        groups[name] = groups.get(name, 0) + 1
    unmatched = [{"near": k, "count": v} for k, v in sorted(groups.items(), key=lambda kv: -kv[1])]

    log = store.recent_log(200)
    since = now - 3 * 3600
    recent = [l for l in log if l["at"] >= since]
    return {
        "time": bot.clock(now),
        "sites": status,
        "unmatched_requests": unmatched,
        "status_changes_last_3h": [
            {"site": next((s["name"] for s in sites if s["code"] == l["site"]), l["site"]),
             "status": l["status"], "at": bot.clock(l["at"]), "via": l["via"]}
            for l in recent if l["kind"] == "status" and l["decision"] == "applied"
        ],
        "outdated_updates_blocked_last_3h": sum(1 for l in recent if l["decision"] in ("ignored", "rejected")),
        "residents_alerted_last_3h": sum(int(l["reason"].split()[3]) for l in recent if l["kind"] == "alert"),
        "fresh_minutes": config.FRESH_MINUTES,
    }


def _template(f: dict) -> str:
    lines = []
    for s in f["sites"]:
        if s["status"] == "Out of food":
            lines.append(f"• {s['site']} is out of food. Partner desks are redirecting people; consider sending a delivery.")
    for s in f["sites"]:
        if s["status"] != "Out of food" and not s["fresh"]:
            hours = (s["minutes_since_update"] or 0) // 60
            lines.append(f"• {s['site']} hasn’t confirmed food in {hours} hours. Call them for an update.")
    for g in [g for g in f["unmatched_requests"] if g["count"] >= 3][:2]:
        lines.append(f"• {g['count']} requests near {g['near']} couldn’t be matched to a confirmed site. "
                     "Check nearby pantries or plan a pop-up distribution there.")
    for s in f["sites"]:
        if s["status"] == "Running low":
            lines.append(f"• {s['site']} is running low. Line up a backup site for this afternoon.")
    if f["residents_alerted_last_3h"]:
        n = f["residents_alerted_last_3h"]
        lines.append(f"• {n} resident{'s' if n != 1 else ''} we had sent to a pantry got a heads-up after it ran out.")
    if f["outdated_updates_blocked_last_3h"]:
        n = f["outdated_updates_blocked_last_3h"]
        lines.append(f"• {n} outdated update{'s were' if n != 1 else ' was'} blocked by the sync rules. No action needed.")
    return "\n".join(lines) or "• All sites have recent confirmations and every request was matched. No action needed."


def write() -> dict:
    f = facts()
    if ai.enabled():
        try:
            resp = ai.client().responses.create(
                model=config.OPENAI_MODEL,
                input=("You write the briefing for the coordinator of a neighborhood food-assistance network. "
                       "Write 3 to 5 bullet points, most urgent first. Each bullet says what is happening and one "
                       "concrete action. Use only the facts below: no invented numbers, names or times. "
                       "Plain language, no headings, start each bullet with '• '.\n\nFacts:\n" + json.dumps(f)),
            )
            return {"text": resp.output_text.strip(), "source": f"OpenAI {config.OPENAI_MODEL}", "facts": f}
        except Exception as e:
            return {"text": _template(f), "source": f"template (OpenAI error: {e.__class__.__name__})", "facts": f}
    return {"text": _template(f), "source": "template (no OPENAI_API_KEY)", "facts": f}
