"""The four-step stage demo, run end to end through the API."""
import time

from fastapi.testclient import TestClient

from app.main import app


def directory(c):
    return {s["code"]: (s["seq"], s["status"]) for s in c.get("/api/state").json()["directory"]}


def test_stage_demo():
    with TestClient(app) as c:
        # 1. Publish a flyer: creates an event, leaves live status alone.
        draft = c.post("/api/flyer/extract", data={"text": "FOOD DRIVE\n15 Church St\nSat 10am - 2pm\nNo ID needed"}).json()
        assert draft["address"] == "15 Church St" and draft["start_time"] == "10:00"
        before = directory(c)
        c.post("/api/flyer/publish", json=draft)
        assert directory(c) == before

        # 2. Outage: Riverside runs out. Nearby desks know; the directory doesn't yet.
        c.post("/api/outage", json={"on": True})
        assert c.post("/api/sites/RIV/status", json={"status": "OUT"}).json()["bytes"] < 40
        time.sleep(0.4)
        state = c.get("/api/state").json()
        desks = {n["site"]: n["view"]["RIV"]["status"] for n in state["mesh"]["nodes"]}
        assert desks == {"RIV": "OUT", "EAS": "OUT", "STM": "OUT"}  # St. Mary's heard it via Eastside
        assert directory(c)["RIV"] == (7, "AVL")

        # 3. Eastside reconnects and forwards its queue. WhatsApp now points elsewhere.
        c.post("/api/sites/EAS/internet", json={"on": True})
        assert directory(c)["RIV"] == (8, "OUT")
        reply = c.post("/api/chat", json={"text": "I need food near the library"}).json()["reply"]
        assert "St. Mary" in reply and "Skip Riverside Pantry for now" in reply

        # 4. A delayed copy of #7 can't reopen Riverside.
        c.post("/api/replay", json={"site": "RIV", "seq": 7})
        time.sleep(0.4)
        assert directory(c)["RIV"] == (8, "OUT")
        reasons = [l["reason"] for l in c.get("/api/state").json()["sync_log"]]
        assert "Ignored #7. This site already has update #8." in reasons


def test_sms_fallback_and_webhook():
    with TestClient(app) as c:
        c.post("/api/reset", json={})
        # Wi-Fi down but phones have signal: the update reaches the directory by SMS right away.
        for site in ("RIV", "EAS", "STM"):
            c.post(f"/api/sites/{site}/internet", json={"on": False})
        c.post("/api/sites/RIV/status", json={"status": "OUT"})
        assert directory(c)["RIV"] == (8, "OUT")

        # Twilio webhook: resident question and an unsigned/forged staff packet.
        xml = c.post("/whatsapp", data={"Body": "food near hope park"}).text
        assert "<Response><Message>" in xml and "St. Mary" in xml
        forged = c.post("/whatsapp", data={"Body": "BC1|RIV|99|AVL|htr3b|00000000"}).text
        assert "signature" in forged
        assert directory(c)["RIV"] == (8, "OUT")


def test_alert_reaches_resident_we_sent_to_riverside():
    with TestClient(app) as c:
        c.post("/api/reset", json={})
        say = lambda t: c.post("/api/chat", json={"text": t, "session": "parent"}).json()["reply"]
        assert "Riverside Pantry" in say("I need food near the library")
        assert "Another option" in say("anything else?")
        assert say("thanks").startswith("You're welcome")

        c.post("/api/outage", json={"on": True})
        c.post("/api/sites/RIV/status", json={"status": "OUT"})
        time.sleep(0.3)
        assert c.get("/api/state").json()["outbox"] == []  # directory hasn't heard yet
        c.post("/api/sites/EAS/internet", json={"on": True})
        alerts = [m for m in c.get("/api/state").json()["outbox"] if m["session"] == "parent"]
        assert len(alerts) == 1 and "Riverside Pantry just ran out" in alerts[0]["text"]
        assert "St. Mary" in alerts[0]["text"]


def test_running_low_and_briefing():
    with TestClient(app) as c:
        c.post("/api/reset", json={})
        c.post("/api/sites/STM/status", json={"status": "LOW"})
        reply = c.post("/api/chat", json={"text": "food near hope park"}).json()["reply"]
        assert "running low" in reply
        text = c.post("/api/briefing", json={}).json()["text"]
        assert "Grand St Pantry hasn’t confirmed food" in text and "running low" in text


def test_real_phone_over_webhook():
    with TestClient(app) as c:
        c.post("/api/reset", json={})
        me = "whatsapp:+15555550123"
        assert c.get("/whatsapp").status_code == 200  # tunnel check page
        # A real pin from wherever the hackathon is: far from the demo neighborhood, so it snaps.
        xml = c.post("/whatsapp", data={"From": me, "Body": "", "Latitude": "40.6943", "Longitude": "-73.9866",
                                        "Label": "Hackathon venue"}).text
        assert "Riverside Pantry" in xml and "Demo:" in xml
        xml = c.post("/whatsapp", data={"From": me, "Body": "I need food near the library"}).text
        assert "Riverside Pantry" in xml
        assert "Voice notes aren" in c.post("/whatsapp", data={"From": me, "NumMedia": "1",
                                                              "MediaContentType0": "audio/ogg", "MediaUrl0": "x"}).text
        line = c.get("/api/state").json()["line"]
        assert line[0]["who"] == "WhatsApp ···0123" and line[0]["text"].startswith("[location pin]")
        assert "+1555" not in str(line)  # numbers are masked on the dashboard

        # The don't-go alert goes to the phone too (mirrored; actually sent only with Twilio credentials).
        c.post("/api/sites/RIV/status", json={"status": "OUT"})
        line = c.get("/api/state").json()["line"]
        assert line[-1]["kind"] == "alert" and "Riverside Pantry just ran out" in line[-1]["text"]
