"""relays.json orders the set; the order is what operators and the Oracle serve first."""

import json
from pathlib import Path

RELAYS = json.loads((Path(__file__).resolve().parent.parent / "relays.json").read_text())
URLS = [r["url"] for r in RELAYS["relays"]]


def test_every_relay_is_listed_once_and_is_wss():
    assert len(URLS) == len(set(URLS))
    assert all(u.startswith("wss://") for u in URLS)


def test_the_primary_relay_is_first():
    primaries = [r["url"] for r in RELAYS["relays"] if r.get("primary")]
    assert primaries == [URLS[0]]


def test_an_in_memory_relay_is_ranked_last_and_stays_a_member():
    """snort runs memlay (NIP-11, 2026-12-08): it acknowledges writes, then loses the event."""
    assert URLS[-1] == "wss://relay.snort.social"
    assert "memlay" in RELAYS["relays"][-1]["notes"]


def test_the_version_is_semver():
    assert len(RELAYS["version"].split(".")) == 3
