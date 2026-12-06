"""The radio packet: one staff status update, small enough for a LoRa text message.

Format (plain ASCII so it fits in a Meshtastic text message):

    BC1|RIV|8|OUT|tkq3ab|9f2c41d0
    │   │   │ │   │      └ signature: first 8 hex chars of HMAC-SHA256 with the site device's key
    │   │   │ │   └ time, in minutes since 1970, base 36
    │   │   │ └ status: AVL = food available, LOW = running low, OUT = out of food, CLS = closed
    │   │   └ the site's own update number (#8)
    │   └ site code
    └ protocol version

About 30 bytes, far under the couple of hundred bytes a Meshtastic text message can carry.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from . import config

VERSION = "BC1"
STATUSES = {"AVL": "Food available", "LOW": "Running low", "OUT": "Out of food", "CLS": "Closed"}


class PacketError(ValueError):
    pass


@dataclass(frozen=True)
class StatusUpdate:
    site: str
    seq: int
    status: str
    ts: int  # unix seconds (minute precision)

    @property
    def label(self) -> str:
        return STATUSES.get(self.status, self.status)


def device_key(site: str) -> bytes:
    """Each site's designated staff device has its own key. Demo keys are derived from one secret."""
    return hashlib.sha256(f"{config.DEVICE_SECRET}:{site}".encode()).digest()


def _b36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = chars[r] + out
        if n == 0:
            return out


def _sign(body: str, site: str) -> str:
    return hmac.new(device_key(site), body.encode(), hashlib.sha256).hexdigest()[:8]


def encode(update: StatusUpdate) -> str:
    if update.status not in STATUSES:
        raise PacketError(f"unknown status {update.status}")
    body = f"{VERSION}|{update.site}|{update.seq}|{update.status}|{_b36(update.ts // 60)}"
    return f"{body}|{_sign(body, update.site)}"


def decode(text: str) -> StatusUpdate:
    """Parse a packet and check its signature. Raises PacketError if anything is off."""
    parts = text.strip().split("|")
    if len(parts) != 6 or parts[0] != VERSION:
        raise PacketError("not a Breadcrumb packet")
    _, site, seq, status, minutes, sig = parts
    body = "|".join(parts[:5])
    if not hmac.compare_digest(sig, _sign(body, site)):
        raise PacketError("signature doesn't match this site's device")
    if status not in STATUSES:
        raise PacketError(f"unknown status {status}")
    return StatusUpdate(site=site, seq=int(seq), status=status, ts=int(minutes, 36) * 60)
