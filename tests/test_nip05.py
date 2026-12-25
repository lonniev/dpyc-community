"""The frozen NIP-05 snapshot and the retirement of the in-repo NIP-05 Worker.

tollbooth-relay serves https://tollbooth-dpyc.org/.well-known/nostr.json from its
D1 (see infra/NIP05.md). infra/archive/nostr.json is the snapshot its migration
0002 backfilled; these tests keep it a valid seed and keep the retired serving
paths from coming back unnoticed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = json.loads((ROOT / "infra" / "archive" / "nostr.json").read_text())
LOCAL_PART = re.compile(r"^[a-z0-9._-]{1,64}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")

# Published at https://tollbooth-dpyc.org/.well-known/nostr.json on 2026-12-24,
# the day tollbooth-relay took the document over.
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


def test_snapshot_is_the_published_set_at_handover():
    assert SNAPSHOT["names"] == LIVE_NAMES
    assert len(LIVE_NAMES) == 21


def test_snapshot_is_a_valid_tollbooth_relay_seed():
    names = SNAPSHOT["names"]
    assert all(LOCAL_PART.match(n) for n in names), "names must be lowercase NIP-05 local-parts"
    assert all(HEX64.match(pk) for pk in names.values()), "pubkeys must be lowercase 64-hex"
    assert len(set(names.values())) == len(names), "one name per pubkey"


def test_the_retired_serving_paths_stay_retired():
    assert not (ROOT / "infra" / "nostr.json").exists()
    assert not (ROOT / "infra" / "nip05-worker").exists()
    assert not (ROOT / "scripts" / "build_nip05.py").exists()
    assert not (ROOT / "infra" / "nip05-stack.yaml").exists()
    assert "tollbooth-relay" in (ROOT / "infra" / "NIP05.md").read_text()
