#!/usr/bin/env python3
"""Assemble the NIP-05 document served at tollbooth-dpyc.org/.well-known/nostr.json.

`infra/nostr.json` holds the name → hex pubkey map. `relays.json` holds the
canonical relay list. This script joins them: every published pubkey gets the
same ordered relay URLs, so adding a relay is a one-line `relays.json` edit.

The Cloudflare Worker in `infra/nip05-worker/` performs the same join at
request time. Keep the two in lockstep; `tests/test_nip05.py` checks that.

Usage:
    python scripts/build_nip05.py
    python scripts/build_nip05.py --name goodearth
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
NAMES_PATH = REPO_ROOT / "infra" / "nostr.json"
RELAYS_PATH = REPO_ROOT / "relays.json"


def load_json(path: Path) -> dict:
    with path.open() as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return data


def relay_urls(relays_doc: dict) -> list[str]:
    """Ordered wss:// URLs from relays.json — the federation's relay source of truth."""
    relays = relays_doc.get("relays")
    if not isinstance(relays, list) or not relays:
        raise ValueError("relays.json must contain a non-empty relays array")
    urls: list[str] = []
    for entry in relays:
        url = entry.get("url") if isinstance(entry, dict) else None
        if not isinstance(url, str) or not url.startswith("wss://"):
            raise ValueError(f"relay entry is missing a wss:// url: {entry!r}")
        urls.append(url)
    return urls


def names_map(names_doc: dict) -> dict[str, str]:
    names = names_doc.get("names")
    if not isinstance(names, dict) or not names:
        raise ValueError("infra/nostr.json must contain a non-empty names object")
    out: dict[str, str] = {}
    for handle, pubkey in names.items():
        if not isinstance(handle, str) or handle != handle.lower():
            raise ValueError(f"NIP-05 handle must be lowercase: {handle!r}")
        if not isinstance(pubkey, str) or len(pubkey) != 64 or pubkey != pubkey.lower():
            raise ValueError(f"NIP-05 pubkey for {handle!r} must be 64 lowercase hex chars")
        try:
            bytes.fromhex(pubkey)
        except ValueError as exc:
            raise ValueError(f"NIP-05 pubkey for {handle!r} is not hex") from exc
        out[handle] = pubkey
    return out


def assemble_nip05(
    names_doc: dict,
    relays_doc: dict,
    name: str | None = None,
) -> dict:
    """Return `{names, relays}` for the full document or one `?name=` lookup.

    Lookup is case-insensitive. An unknown handle yields empty maps, still a
    successful NIP-05 body. The relays map is keyed by hex pubkey.
    """
    names = names_map(names_doc)
    urls = relay_urls(relays_doc)

    if name is not None and name != "":
        wanted = name.lower()
        pubkey = names.get(wanted)
        if pubkey is None:
            return {"names": {}, "relays": {}}
        return {"names": {wanted: pubkey}, "relays": {pubkey: list(urls)}}

    relays = {pubkey: list(urls) for pubkey in names.values()}
    return {"names": dict(names), "relays": relays}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", help="Assemble the ?name= filtered document")
    parser.add_argument(
        "--names",
        type=Path,
        default=NAMES_PATH,
        help="Path to the names document (default: infra/nostr.json)",
    )
    parser.add_argument(
        "--relays",
        type=Path,
        default=RELAYS_PATH,
        help="Path to relays.json (default: relays.json)",
    )
    args = parser.parse_args(argv)

    try:
        doc = assemble_nip05(load_json(args.names), load_json(args.relays), args.name)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"build_nip05: {exc}", file=sys.stderr)
        return 1

    json.dump(doc, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
