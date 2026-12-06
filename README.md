# Breadcrumb (OpenAI x NYU Hackathon Dec 2026)

---Built for OpenAI x NYU Hackathon Dec 2026---

When a pantry runs out of food during an internet outage, Breadcrumb lets the community center down the street know before it sends another family there. Staff post the update once. It travels by internet, SMS or a nearby mesh, whichever still works, and residents get the same answer on WhatsApp. **UN SDG 2: Zero Hunger.**

## Run it (5 minutes)

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # optional: add your OpenAI key
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000. Without any keys it runs in fallback mode (pattern-matching flyer reader, English/Spanish templates). Add `OPENAI_API_KEY` to `.env` to read flyer photos, understand any language and transcribe voice notes. A sample flyer image is in `samples/flyer.png`.

Run the tests: `pytest` (10 tests, including the full stage demo and resident alerts).

## Show it on your phone (WhatsApp, about 10 minutes)

Twilio’s WhatsApp sandbox is free and needs no business approval. Your laptop runs the server; a tunnel gives it a public address Twilio can reach.

1. **Twilio account.** Sign up at twilio.com, then in the Console open Messaging → Try it out → Send a WhatsApp message. Note the sandbox number (usually +1 415 523 8886) and your join phrase (`join <two-words>`).
2. **Join from your phone.** In WhatsApp, send the join phrase to the sandbox number.
3. **Fill in `.env`:** `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` (Console home page), and `TWILIO_SANDBOX_JOIN=join <two-words>`. Add `OPENAI_API_KEY` for voice notes and any language.
4. **Start the server:** `uvicorn app.main:app --port 8000`
5. **Open a tunnel** in a second terminal, either:
   - `cloudflared tunnel --url http://localhost:8000` (no account; install with `brew install cloudflared`), or
   - `ngrok http 8000` (free account).
   Copy the `https://…` address it prints. Open `https://…/whatsapp` in a browser: you should see “Breadcrumb webhook is up.”
6. **Point Twilio at it.** In the sandbox settings, set **When a message comes in** to `https://…/whatsapp`, method **POST**, and save. Put the same address in `.env` as `PUBLIC_URL` and restart, so the dashboard shows it.
7. **Text the sandbox:** *“I need food near the library”*. Replies, follow-ups and don’t-go alerts arrive on your phone, and every message also appears on the dashboard’s resident line (numbers masked as `WhatsApp ···1234`).

**Location pins:** your real location is outside the fictional neighborhood, so a pin more than `DEMO_SNAP_MILES` (1 mile) from every site is treated as Main St library, and the reply says so. Set `DEMO_SNAP_MILES=0` for real use.

**Let judges try it:** with `TWILIO_SANDBOX_JOIN` set, the dashboard shows a QR code that opens WhatsApp with the join message filled in. Each person must join once; the sandbox may ask people to rejoin after a few days.

**If nothing comes back:** check the tunnel URL still works (quick tunnels change each time you restart them), the Twilio URL ends in `/whatsapp`, and the method is POST. To reject requests that didn’t come from Twilio, set `TWILIO_VALIDATE=1` (needs `PUBLIC_URL`).

## The three-minute demo

| Step | Click | What judges see |
|---|---|---|
| 1. Intake | **Read flyer** → check the fields → **Approve listing** | AI drafts the listing; a person approves it. The audit log says the flyer created an event and left live status unchanged. |
| 2. Resident asks | Chip **I need food near the library** | The bot sends them to Riverside: address, walking time, ID rules, when staff confirmed, a directions link. |
| 3. Outage | **Start neighborhood outage**, then Riverside’s **Set: out of food** | A 28-byte packet hops Riverside → Eastside → St. Mary’s. Every desk shows Riverside out of food; the directory still shows #7. |
| 4. Reconnect | Eastside’s **Wi-Fi down** label (click to restore) | Eastside forwards its queue, the directory flips to #8, and the resident gets an **automatic alert** pointing them to St. Mary’s. |
| 5. Replay + briefing | **Replay** Riverside #7, then **Generate coordinator briefing** | *“Ignored #7. This site already has update #8.”* Then a to-do list for the coordinator. |

**Reset demo data** restores the morning state. **Cell network** on its own shows the SMS fallback: cut one site’s Wi-Fi while cell is up, post an update, and it reaches the directory immediately by SMS. Other chips: *anything else?* (next option), *thanks*, a location pin, and Spanish.

## Features

- **Resident answers** only from staff confirmations within `FRESH_MINUTES`: name, address, walking time, hours, ID rules, confirmation time, a Google Maps walking link, and a warning about any closer pantry that just ran out.
- **Follow-ups:** “anything else?” gives the next option; “thanks” gets a short reply.
- **Don’t-go alerts:** if a pantry the bot recommended runs out or closes within `SESSION_MINUTES` (default 120), everyone it sent there gets a heads-up with the next option. In the simulator they appear in the resident line; on WhatsApp they go out through Twilio’s Messages API (set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`; the sender defaults to the sandbox number).
- **Running low** status: still recommended, with “go soon.”
- **Coordinator briefing:** facts computed in code (out-of-food sites, stale confirmations, unmatched request clusters, blocked updates, alerts sent); AI writes them up, or a template does.

## How each technology is used

| Technology | What it does here | File |
|---|---|---|
| HMAC signatures (Python stdlib) | Each site’s designated staff device signs its updates. Forged or edited packets are rejected. | `app/packets.py` |
| Per-site update numbers | The one sync rule every copy uses: higher number wins; clocks are never compared. | `app/sync.py` |
| SQLite | The online directory: sites, live status, flyer events, sync log, unmatched requests. | `app/store.py` |
| asyncio mesh simulation | Each desk keeps its own view, relays packets with a hop limit, queues them offline, flushes as a gateway. | `app/mesh.py` |
| OpenAI Responses API + Structured Outputs | Flyer photo or text → fixed JSON fields for volunteer review. Also reads a resident’s language and place. | `app/ai.py` |
| OpenAI transcription | WhatsApp voice notes → text. | `app/ai.py` |
| Twilio (WhatsApp + SMS webhook) | Residents ask for food; staff phones can text signed packets when Wi-Fi is down. | `app/main.py` |
| FastAPI | The web server and JSON API. | `app/main.py` |
| Twilio Messages API | Sends don’t-go alerts that aren’t replies to an incoming message. | `app/outbound.py` |
| OpenAI (briefing) | Writes the coordinator briefing from facts computed in code, told to add nothing. | `app/briefing.py` |
| Leaflet + leaflet.heat | Coordinator map: site statuses and “Requests we couldn’t match.” | `static/app.js` |
| Meshtastic / bitchat-style Bluetooth | The real offline transports, for after the hackathon. Same packets. | `app/transports.py` |

AI never decides whether food is available. Only signed staff updates do, and the bot only recommends a pantry whose staff confirmed food within `FRESH_MINUTES` (default 120).

## What’s real and what’s simulated

- **Real:** packet format and signatures, sync rules, directory, flyer extraction, WhatsApp/SMS webhook, bot answers, privacy rules.
- **Simulated:** the nearby mesh (no radios or Bluetooth app yet) and the neighborhood. Sites and landmarks are fictional, placed on a real map.

## Privacy

Request records store no phone number and no message text. Locations are rounded to about 100 meters and deleted after `REQUEST_RETENTION_DAYS` (default 30). For follow-ups and alerts, the bot remembers each conversation (phone number, place, language, which pantry it suggested) **in memory only** for `SESSION_MINUTES` (default 120), never on disk.

## Project layout

```
app/
  packets.py     signed 28-byte status packets
  sync.py        the conflict rule
  store.py       online directory (SQLite)
  mesh.py        simulated nearby mesh + SMS fallback
  transports.py  Meshtastic adapter and notes for Bluetooth/SMS
  ai.py          OpenAI calls, each with a fallback
  bot.py         resident answers, follow-ups and don’t-go alerts
  outbound.py    Twilio Messages API for alerts
  briefing.py    coordinator briefing
  seed.py        demo neighborhood
  main.py        FastAPI routes + Twilio webhook
static/          dashboard (HTML, CSS, JS; no build step)
tests/           sync rules and the full stage demo
samples/         a sample flyer image
```
