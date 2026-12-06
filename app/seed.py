"""Demo data: a fictional neighborhood placed on a real map so the tiles look right."""
from __future__ import annotations

import random
import time

from . import store
from .mesh import mesh
from .packets import StatusUpdate, encode

#        code   name                          kind        address               lat       lng       hours               requirements          on mesh
SITES = [
    ("RIV", "Riverside Pantry",            "pantry",   "212 Riverside Ave",  40.7134, -73.9860, "10 a.m.–4 p.m.",   "No ID needed",       True),
    ("EAS", "Eastside Community Center",   "referral", "48 Eastside Pl",     40.7172, -73.9835, "9 a.m.–7 p.m.",    "Referral desk",      True),
    ("STM", "St. Mary’s Church Pantry",    "pantry",   "15 Church St",       40.7212, -73.9808, "10 a.m.–6 p.m.",   "No ID needed",       True),
    ("HAR", "Harbor Food Bank",            "pantry",   "300 Harbor Blvd",    40.7075, -74.0020, "Noon–5 p.m.",      "Photo ID requested", False),
    ("GRD", "Grand St Pantry",             "pantry",   "90 Grand St",        40.7185, -73.9930, "11 a.m.–3 p.m.",   "No ID needed",       False),
]
# Who can hear whom on the nearby mesh. Riverside can't reach St. Mary's directly: Eastside relays.
LINKS = [("RIV", "EAS"), ("EAS", "STM")]

# (site, update number, status, minutes ago). Grand St's last confirmation is old, so it isn't "fresh".
STATUSES = [("RIV", 7, "AVL", 35), ("STM", 5, "AVL", 20), ("HAR", 2, "AVL", 50), ("GRD", 4, "AVL", 300)]

# Earlier requests the bot couldn't match, for the coordinator map (rounded, no personal data).
UNMATCHED_CLUSTERS = [((40.7192, -73.9945), 12, 0.0016), ((40.7300, -74.0040), 7, 0.0013)]


def run() -> None:
    store.reset()
    for site in SITES:
        store.add_site(*site)
    mesh.reset({code: name for code, name, *_, on_mesh in SITES if on_mesh}, LINKS)

    now = int(time.time())
    for site, seq, status, minutes_ago in STATUSES:
        text = encode(StatusUpdate(site, seq, status, now - minutes_ago * 60))
        mesh.remember(text)
        store.ingest_packet(text, via="morning sync")
    for code in mesh.nodes:
        mesh.set_internet(code, True)  # every desk starts the day online and in sync

    rng = random.Random(7)
    for (lat, lng), n, spread in UNMATCHED_CLUSTERS:
        for _ in range(n):
            store.log_request(lat + rng.gauss(0, spread), lng + rng.gauss(0, spread), matched=False, lang="en")

    store.db().execute("DELETE FROM sync_log")
    store.db().commit()
