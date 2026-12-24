"""relays.json orders the set; the order is what operators and the Oracle serve first."""

import json
from pathlib import Path

RELAYS = json.loads((Path(__file__).resolve().parent.parent / "relays.json").read_text())
URLS = [r["url"] for r in RELAYS["relays"]]

# Confirmed defunct on 2026-12-23: NXDOMAIN, TLS handshake failure, a WSS-breaking
# redirect, or an origin that answers 503 with no relay process. A live probe that
# still finds NIP-11 + WSS is not this list — relay.damus.io stayed for that reason.
BURIED = {
    "wss://relay.0xchat.com",
    "wss://relay.nostr.band",
    "wss://relay.mostr.pub",
    "wss://nostr-pub.wellorder.net",
}


def test_every_relay_is_listed_once_and_is_wss():
    assert len(URLS) == len(set(URLS))
    assert all(u.startswith("wss://") for u in URLS)


def test_the_primary_relay_is_first():
    primaries = [r["url"] for r in RELAYS["relays"] if r.get("primary")]
    assert primaries == [URLS[0]]
    assert URLS[0] == "wss://relay.tollbooth-dpyc.org"


def test_the_first_party_relay_leads_and_primal_is_the_first_fallback():
    """v1.5.0 puts the federation's own relay first; primal keeps its rank among third parties."""
    assert RELAYS["version"] == "1.5.0"
    assert URLS[:2] == ["wss://relay.tollbooth-dpyc.org", "wss://relay.primal.net"]


def test_an_in_memory_relay_is_ranked_last_and_stays_a_member():
    """snort runs memlay (NIP-11, 2026-12-08): it acknowledges writes, then loses the event."""
    assert URLS[-1] == "wss://relay.snort.social"
    assert "memlay" in RELAYS["relays"][-1]["notes"]


def test_the_version_is_semver():
    assert len(RELAYS["version"].split(".")) == 3


def test_defunct_relays_are_buried():
    """Membership shrinks only for relays the federation agrees are gone."""
    listed = set(URLS)
    assert listed.isdisjoint(BURIED)
    assert "wss://relay.damus.io" in listed
