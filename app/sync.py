"""The sync rule. Every copy of the data (each radio desk and the online directory) uses this same function.

Rules:
1. Only a site's own signed device can change its live food status (checked in packets.decode).
2. Each site numbers its own updates. A higher number wins. Clocks are never compared,
   because a device that has been offline for hours may have the wrong time.
3. Flyers create scheduled events. They never touch live status (see store.publish_event).
4. Every ignored update gets a reason, so the log can explain itself.
"""
from __future__ import annotations

from dataclasses import dataclass

from .packets import StatusUpdate


@dataclass
class SiteState:
    seq: int
    status: str
    ts: int


def decide(current: SiteState | None, update: StatusUpdate) -> tuple[str, str]:
    """Return (decision, reason). decision is 'applied', 'duplicate' or 'ignored'."""
    if current is None or update.seq > current.seq:
        return "applied", f"#{update.seq} is the newest update from this site"
    if update.seq == current.seq:
        return "duplicate", f"Already have #{update.seq}"
    return "ignored", f"Ignored #{update.seq}. This site already has update #{current.seq}."
