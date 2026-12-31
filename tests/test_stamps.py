"""The stamp rule on its own: newest wins per key, a wrap is safe, a tie is settled the same way everywhere."""

from __future__ import annotations

from custom_components.lumilang import stamps
from custom_components.lumilang.stamps import Clock, Stamp, Table

from .fake_panel import read_dn


def test_a_counter_wraps_and_the_later_stamp_still_wins():
    assert stamps.after(1, 65535) and not stamps.after(65535, 1)
    assert stamps.after(100, 99) and not stamps.after(99, 100) and not stamps.after(7, 7)


def test_a_table_keeps_the_newest_and_drops_a_duplicate_or_an_older_message():
    table = Table(stamps.HA)
    assert table.admit("page", Stamp("p", 5))
    assert not table.admit("page", Stamp("p", 5)) and not table.admit("page", Stamp("p", 4))
    assert table.admit("page", Stamp("p", 6)) and table.admit("vol", Stamp("p", 1))  # keys are separate
    assert table.admit("page", None)  # an unstamped sender is the unstamped world's: as before


def test_a_party_ignores_its_own_stamp_coming_back():
    table = Table(stamps.HA)
    assert not table.admit("page", Stamp("h", 9))


def test_a_tie_goes_to_the_later_gesture_then_to_a_gesture_over_an_automation():
    assert Stamp("e", 5, t=2000).beats(Stamp("p", 5, t=1000)) and not Stamp("p", 5, t=1000).beats(Stamp("e", 5, t=2000))
    assert Stamp("p", 5, t=1).beats(Stamp("h", 5))  # a party with a clock beats one without
    assert (
        Stamp("e", 5).beats(Stamp("p", 5)) and Stamp("p", 5).beats(Stamp("m", 5)) and Stamp("m", 5).beats(Stamp("h", 5))
    )
    assert not Stamp("h", 5).beats(Stamp("h", 5))


def test_a_clock_passes_what_it_sees_and_resumes_past_what_it_stored():
    clock = Clock(stamps.HA, wall=False)
    assert clock.tick().n == 1
    clock.see(Stamp("p", 40))
    assert clock.tick().n == 42
    clock.see(Stamp("p", 3))  # an older stamp only moves it on
    assert clock.n == 43
    clock.resume(1000)
    assert clock.n == 1000 + stamps.CLOCK_HEADROOM


def test_a_payload_without_its_reserved_keys_and_its_stamp():
    data, stamp = read_dn({"page": 2, "~o": "h", "~n": 70000, "~t": 12})
    assert data == {"page": 2} and stamp == Stamp("h", 70000 % 65536, 12)
    assert read_dn({"page": 2}) == ({"page": 2}, None)
    assert stamps.read({"o": "pp", "n": 1}) is None and stamps.read({"o": "p", "n": True}) is None


def test_a_new_document_jumps_the_clock_past_a_tap_still_in_flight():
    clock = Clock(stamps.HA, wall=False)
    clock.n = 10
    clock.jump(stamps.NEW_DOCUMENT)
    assert clock.tick().n == 10 + stamps.NEW_DOCUMENT + 1
