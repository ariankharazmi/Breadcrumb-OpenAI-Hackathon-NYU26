"""Simulated nearby mesh. This stands in for the offline link we don't have hardware for yet.

The mesh could be phones relaying over Bluetooth (the way bitchat works, no hardware) or
LoRa radios (Meshtastic, kilometers of range). Either way the packets and rules are identical.

Each partner site on the mesh is a RadioNode. A node:
  * keeps its own copy of everyone's status ("what this desk knows"),
  * uses the same sync rule as the online directory,
  * rebroadcasts packets to neighbors in radio range, with a hop limit (flooding,
    the way Meshtastic relays messages),
  * if its building has internet, it acts as a gateway and forwards packets to the directory,
  * if not, it queues them and flushes the queue when the internet comes back.

How an update leaves the staff device, in order of preference:
  1. the building's internet, straight to the directory,
  2. SMS from the staff phone, if the cell network still works (no hardware needed),
  3. the nearby mesh only, queued until some desk on the mesh gets internet back.
It is always broadcast on the mesh too, so nearby desks hear it right away.

With real hardware, `_transmit` is replaced by the transport (see transports.py):
send the same packet text and feed received text into `receive`.
"""
from __future__ import annotations

import asyncio
import itertools
import time
from collections import deque
from dataclasses import dataclass, field

from . import config, store
from .packets import PacketError, StatusUpdate, decode, encode
from .sync import SiteState, decide

HOP_LIMIT = 3


@dataclass
class RadioNode:
    site: str
    name: str
    internet: bool = True
    view: dict[str, SiteState] = field(default_factory=dict)
    queue: list[str] = field(default_factory=list)
    seen: set = field(default_factory=set)


class Mesh:
    def __init__(self) -> None:
        self.nodes: dict[str, RadioNode] = {}
        self.links: set[frozenset] = set()
        self.history: dict[str, dict[int, str]] = {}  # every packet each device has sent, by update number
        self.radio_log: deque = deque(maxlen=60)
        self.in_flight: dict[int, dict] = {}
        self._ids = itertools.count(1)
        self._tasks: set[asyncio.Task] = set()
        self.cell_up = True  # can staff phones still send SMS?

    # ---- setup -------------------------------------------------------------------------
    def reset(self, radio_sites: dict[str, str], links: list[tuple[str, str]]) -> None:
        for t in list(self._tasks):
            t.cancel()
        self.nodes = {code: RadioNode(code, name) for code, name in radio_sites.items()}
        self.links = {frozenset(l) for l in links}
        self.history = {}
        self.cell_up = True
        self.radio_log.clear()
        self.in_flight.clear()

    def neighbors(self, site: str) -> list[str]:
        return sorted(next(iter(l - {site})) for l in self.links if site in l)

    def remember(self, text: str) -> None:
        u = decode(text)
        self.history.setdefault(u.site, {})[u.seq] = text

    def next_seq(self, site: str) -> int:
        """The staff device numbers its own updates."""
        sent = max(self.history.get(site, {0: ""}).keys())
        known = store.site_state(site)
        return max(sent, known.seq if known else 0) + 1

    # ---- staff actions -------------------------------------------------------------------
    async def post_update(self, site: str, status: str) -> str:
        """Staff at `site` tap a status button on their designated device."""
        update = StatusUpdate(site=site, seq=self.next_seq(site), status=status, ts=int(time.time()))
        text = encode(update)
        self.remember(text)
        if site not in self.nodes:  # an online-only site with no radio
            store.ingest_packet(text, via="staff device (online)")
            return text
        self._log(site, None, text, "posted", f"Staff posted #{update.seq}: {update.label}")
        await self.receive(site, text, hops_left=HOP_LIMIT, came_from=None, copy_id=next(self._ids))
        return text

    async def replay(self, site: str, seq: int) -> str:
        """A delayed copy of an old packet shows up on the mesh (the demo's stress test)."""
        text = self.history[site][seq]
        origin = site if site in self.nodes else next(iter(self.nodes))
        self._log(origin, None, text, "replayed", f"A delayed copy of {site} #{seq} reappears on the mesh")
        await self.receive(origin, text, hops_left=HOP_LIMIT, came_from=None, copy_id=next(self._ids))
        return text

    def set_internet(self, site: str, on: bool) -> None:
        node = self.nodes[site]
        node.internet = on
        if not on:
            return
        # Back online: this desk becomes a gateway. Flush what it heard over radio...
        for text in node.queue:
            store.ingest_packet(text, via=f"{node.name} gateway (queued during outage)")
        node.queue.clear()
        # ...and catch its own view up with anything the directory learned meanwhile.
        for code, state in store.all_states().items():
            if decide(node.view.get(code), StatusUpdate(code, state.seq, state.status, state.ts))[0] == "applied":
                node.view[code] = state

    # ---- radio ---------------------------------------------------------------------------
    async def receive(self, site: str, text: str, hops_left: int, came_from: str | None, copy_id: int) -> None:
        node = self.nodes[site]
        if (copy_id, site) in node.seen:
            return
        node.seen.add((copy_id, site))
        try:
            update = decode(text)
        except PacketError as e:
            self._log(site, came_from, text, "rejected", str(e))
            return

        decision, reason = decide(node.view.get(update.site), update)
        if decision == "applied":
            node.view[update.site] = SiteState(update.seq, update.status, update.ts)
        if came_from is not None:
            self._log(site, came_from, text, decision, reason)

        if node.internet:
            via = f"{node.name} gateway" if came_from else f"{node.name} staff device (online)"
            store.ingest_packet(text, via=via)
        else:
            if came_from is None and self.cell_up:
                # The staff phone has no Wi-Fi but still has signal: send the same packet by SMS.
                store.ingest_packet(text, via=f"SMS from {node.name} staff phone")
            if text not in node.queue and decision == "applied":
                node.queue.append(text)

        if hops_left > 0:
            for nb in self.neighbors(site):
                if nb != came_from:
                    self._spawn(self._transmit(site, nb, text, hops_left - 1, copy_id))

    async def _transmit(self, a: str, b: str, text: str, hops_left: int, copy_id: int) -> None:
        fid = next(self._ids)
        self.in_flight[fid] = {"id": fid, "from": a, "to": b, "packet": text,
                               "bytes": len(text.encode()), "start": time.time(), "duration": config.RADIO_DELAY}
        try:
            await asyncio.sleep(config.RADIO_DELAY)
        finally:
            self.in_flight.pop(fid, None)
        await self.receive(b, text, hops_left, a, copy_id)

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _log(self, at: str, came_from: str | None, text: str, decision: str, reason: str) -> None:
        self.radio_log.appendleft({
            "at": time.time(), "site": at, "from": came_from, "packet": text,
            "bytes": len(text.encode()), "decision": decision, "reason": reason,
        })

    # ---- for the dashboard ---------------------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "nodes": [
                {"site": n.site, "name": n.name, "internet": n.internet, "queued": len(n.queue),
                 "view": {k: vars(v) for k, v in n.view.items()}}
                for n in self.nodes.values()
            ],
            "links": [sorted(l) for l in self.links],
            "cell_up": self.cell_up,
            "in_flight": list(self.in_flight.values()),
            "radio_log": list(self.radio_log),
            "history": {site: sorted(seqs) for site, seqs in self.history.items()},
        }


mesh = Mesh()
