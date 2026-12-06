"""Messages the server sends on its own (alerts), through Twilio's REST API.

Replies to a resident's message go back in the webhook response (TwiML). Alerts can't, because
nobody just messaged us, so they use the Messages API instead. WhatsApp allows these free-form
follow-ups within 24 hours of the person's last message, which covers our 2-hour window.
"""
from __future__ import annotations

import threading

import httpx

from . import config


def send(to: str, body: str) -> None:
    sender = config.TWILIO_WHATSAPP_FROM if to.startswith("whatsapp:") else config.TWILIO_SMS_FROM
    if not (config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN and sender):
        return  # no credentials: alerts only show in the dashboard simulator

    def run() -> None:
        try:
            httpx.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json",
                data={"From": sender, "To": to, "Body": body},
                auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
                timeout=10,
            )
        except httpx.HTTPError:
            pass  # an alert is best-effort; never let it break a status update

    threading.Thread(target=run, daemon=True).start()
