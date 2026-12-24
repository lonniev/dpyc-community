"""NIP-05 names, relays-map assembly, and the Cloudflare Worker handler."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMES = json.loads((ROOT / "infra" / "nostr.json").read_text())
RELAYS = json.loads((ROOT / "relays.json").read_text())
WORKER_TEST = ROOT / "infra" / "nip05-worker" / "test" / "nip05.test.js"

# Live document at https://tollbooth-dpyc.org/.well-known/nostr.json on 2026-12-24.
# Every handle and hex pubkey was checked against that response. Eighteen match
# a members/ record; options-trader and lonnie-patron are published identities
# that are not registry members, and they stay because the live file is the
# source of the current mapping.


def _build_nip05():
    spec = importlib.util.spec_from_file_location(
        "build_nip05", ROOT / "scripts" / "build_nip05.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


nip05 = _build_nip05()

LIVE_NAMES = {
    "prime-curator": "f96a16d41cae6021ff59b3e2a4af138722b597be3300a107d9e9b36f875b1845",
    "goodearth": "a8edc063f47e37e351fe95c31192defa2e4e60ce1cbe34765adfc53b82fef6ae",
    "schwab": "a662cc8e2185810e005010c25d98368796047ad968897d992efef8a924f99f7b",
    "excalibur": "2a003b3a1084c546ff5b952bbcec9aa22bf0781cf653ca4553df6213e3441711",
    "fermyon": "ecb13718ffad9a729bc0071918b6f8af29868d438d0090576805ca38f7e13a16",
    "chartremotely": "92091dc5c879b8a6592c4a5f05acacee7c72812d2d9f170817fd3bdb761b229a",
    "optionality": "062e14cf8ef6912da3442bab9a13b229b002f92bd0db52ee5593d8383476e482",
    "taxsort": "80b4fcb31c6867de94051ed7391495769dd1159f5c42a8dd075023bfbb9e228c",
    "roastify": "e66814f6eac445aa5d560d846be7b24de24a47fa180a2bcd773b0efe028b1e61",
    "sample": "62cb70e2d603176e19291dfd6e4cec8321f38dd21bfe9c178b405a38f3d8a2f0",
    "cypher": "3359492969f68b053dd78f5ed956f3d07702b03eeba736c52dc9fabe9d3db782",
    "thebrain": "229e0ef9b16b777d7a2fbb46fe3c6f38890a87c125a2fe5f832e5a6ab4e70544",
    "beesknees": "204e2f91873e366e883417e2ff40be6b34c80903c2278080fcfe2a6f4e317462",
    "fielddata": "153c75f44325760826e3bce0a2832727f1acb79af8563579fad1376ed5efa118",
    "options-trader": "ef77ce72c5d91702cdda2f1ac83706d6f4aec73ba8eddea2f806baa654791836",
    "lonnie-patron": "694a5d44e800667c50b55e6df32cccebf8c336683bc112608067db26feb4f63c",
    "lonnie-agent": "04040788950193e07536f8aebe609129dc6138f5e3ac0b3632264f360199f537",
    "newengland-authority": "a7afb241ba83bdb3dadf693139e3d5dc2060966ecb5b650690717ea9d9632d1e",
    "northamerica-authority": "1737bdd3ae99cf672ae2d3739248230b9e9171851b0433262ce5691210026361",
    "penultimate-authority": "4f2e07e3e815ef6e5c8ec9f14c52ed9cec2fdf2dcc09acc68657798168c42e35",
    "taskbooth": "7be76f8b8919f12bf510ce78b180bff9eef8a2af505cd9f094850990adaebd87",
}


def test_repo_nostr_json_matches_the_published_names():
    assert nip05.names_map(NAMES) == LIVE_NAMES
    assert len(LIVE_NAMES) == 21
    assert len(set(LIVE_NAMES.values())) == 21


def test_relays_map_is_generated_from_relays_json():
    doc = nip05.assemble_nip05(NAMES, RELAYS)
    urls = nip05.relay_urls(RELAYS)
    assert urls == [entry["url"] for entry in RELAYS["relays"]]
    assert set(doc["relays"]) == set(LIVE_NAMES.values())
    for pubkey in LIVE_NAMES.values():
        assert doc["relays"][pubkey] == urls


def test_adding_a_relay_is_a_relays_json_change_only():
    extra = {
        "relays": [*RELAYS["relays"], {"url": "wss://relay.tollbooth-dpyc.org"}],
    }
    doc = nip05.assemble_nip05(NAMES, extra)
    for pubkey in LIVE_NAMES.values():
        assert doc["relays"][pubkey][-1] == "wss://relay.tollbooth-dpyc.org"
        assert doc["relays"][pubkey][:-1] == nip05.relay_urls(RELAYS)


def test_name_filter_is_case_insensitive_and_unknown_is_empty():
    hit = nip05.assemble_nip05(NAMES, RELAYS, "GoodEarth")
    assert hit["names"] == {"goodearth": LIVE_NAMES["goodearth"]}
    assert hit["relays"] == {LIVE_NAMES["goodearth"]: nip05.relay_urls(RELAYS)}

    miss = nip05.assemble_nip05(NAMES, RELAYS, "nobody")
    assert miss == {"names": {}, "relays": {}}


def test_worker_http_suite():
    """CORS, ?name=, no redirect on the well-known path, 301 on /."""
    subprocess.run(
        ["node", "--test", str(WORKER_TEST)],
        check=True,
        cwd=ROOT,
    )


def test_every_pubkey_lists_the_first_party_relay_first():
    """relays.json 1.5.0: the NIP-05 relays map offers wss://relay.tollbooth-dpyc.org first."""
    doc = nip05.assemble_nip05(NAMES, RELAYS)
    assert len(doc["relays"]) == 21
    for pubkey in LIVE_NAMES.values():
        assert doc["relays"][pubkey][0] == "wss://relay.tollbooth-dpyc.org"
