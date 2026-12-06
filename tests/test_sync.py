import pytest

from app.packets import PacketError, StatusUpdate, decode, encode
from app.sync import SiteState, decide


def test_packet_round_trip_and_size():
    u = StatusUpdate(site="RIV", seq=8, status="OUT", ts=1_796_000_000)
    text = encode(u)
    assert len(text.encode()) < 40
    back = decode(text)
    assert (back.site, back.seq, back.status) == ("RIV", 8, "OUT")


def test_tampered_packet_is_rejected():
    text = encode(StatusUpdate(site="RIV", seq=8, status="OUT", ts=1_796_000_000))
    forged = text.replace("|OUT|", "|AVL|")
    with pytest.raises(PacketError):
        decode(forged)


def test_another_site_cannot_sign_for_riverside():
    stm = encode(StatusUpdate(site="STM", seq=99, status="AVL", ts=1_796_000_000))
    forged = stm.replace("|STM|", "|RIV|")
    with pytest.raises(PacketError):
        decode(forged)


def test_replaying_7_after_8_keeps_out_of_food():
    current = SiteState(seq=8, status="OUT", ts=1_796_000_000)
    old = StatusUpdate(site="RIV", seq=7, status="AVL", ts=1_795_990_000)
    decision, reason = decide(current, old)
    assert decision == "ignored"
    assert reason == "Ignored #7. This site already has update #8."


def test_newer_number_wins_even_with_an_older_clock():
    current = SiteState(seq=8, status="OUT", ts=1_796_000_000)
    newer_but_bad_clock = StatusUpdate(site="RIV", seq=9, status="AVL", ts=1_700_000_000)
    assert decide(current, newer_but_bad_clock)[0] == "applied"


def test_duplicate():
    current = SiteState(seq=8, status="OUT", ts=1_796_000_000)
    assert decide(current, StatusUpdate("RIV", 8, "OUT", 1_796_000_000))[0] == "duplicate"
