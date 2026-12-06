"""Real transports, for after the hackathon. The demo uses the simulation in mesh.py instead.

Every transport carries the same thing: the ~30-byte signed text packet from packets.py.
So swapping the simulation for hardware means two calls: send(text) and on_text(text).

1. SMS (no hardware): the staff phone texts the packet to your Twilio number.
   Twilio posts it to /whatsapp (the same webhook handles SMS and WhatsApp), and main.py
   sees the "BC1|" prefix and stores it as a status update. Already wired up.

2. LoRa with Meshtastic (kilometers of range, ~$20-40 per radio):
   pip install meshtastic, plug a radio into the gateway computer over USB, then use the
   MeshtasticTransport class below. Not tested here: we don't have a radio.

3. Bluetooth phone mesh, bitchat-style (no hardware, ~30-100 m per hop):
   needs a native mobile app (Bluetooth LE isn't available to web pages in a useful way).
   bitchat is open source; its Bluetooth mesh layer could carry these packets unchanged.
"""
from __future__ import annotations

from typing import Callable


class MeshtasticTransport:
    """Bridge between a USB-connected Meshtastic radio and Breadcrumb."""

    def __init__(self, on_text: Callable[[str], None], dev_path: str | None = None) -> None:
        import meshtastic.serial_interface  # imported here so the demo runs without it
        from pubsub import pub

        self.on_text = on_text
        self.iface = meshtastic.serial_interface.SerialInterface(devPath=dev_path)
        pub.subscribe(self._on_receive, "meshtastic.receive.text")

    def _on_receive(self, packet, interface) -> None:
        text = packet.get("decoded", {}).get("text", "")
        if text.startswith("BC1|"):
            self.on_text(text)  # e.g. store.ingest_packet(text, via="LoRa gateway")

    def send(self, text: str) -> None:
        self.iface.sendText(text)  # Meshtastic relays it across the mesh by itself
