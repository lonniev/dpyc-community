# NIP-05 for tollbooth-dpyc.org

`https://tollbooth-dpyc.org/.well-known/nostr.json` is served by
[`lonniev/tollbooth-relay`](https://github.com/lonniev/tollbooth-relay), the
same Cloudflare Worker that runs `wss://relay.tollbooth-dpyc.org`. It reads the
names live from the relay's D1 database (`allowed_pubkeys.nip05_name`), so a
new or renamed name shows up on the next request with no PR and no redeploy.

This repository no longer holds or serves NIP-05 names. The
`tollbooth-dpyc-nip05` Worker (`infra/nip05-worker/`), `scripts/build_nip05.py`,
and the old S3/CloudFront stack (`infra/nip05-stack.yaml`) are retired.
`infra/archive/nostr.json` is a frozen snapshot of the 21 names that were
published when the relay took over. tollbooth-relay's D1 migration
`0002_nip05_name.sql` backfilled exactly these names. Nothing reads or serves
the snapshot, so editing it changes nothing.

## The contract (unchanged for every client)

- `GET` or `HEAD` `/.well-known/nostr.json` returns every name, sorted, plus a `relays` map.
- `?name=<local-part>` (case-insensitive) returns only that name. An unknown name returns `{"names":{},"relays":{}}`.
- Headers: `Access-Control-Allow-Origin: *`, `Content-Type: application/json; charset=utf-8`, short public cache. No redirects.
- Other `/.well-known/*` paths on the apex return 404. Every other apex path returns 301 to `https://tollbooth-dpyc.com`.
- `relays` lists the relays from `relays.json`, first-party first. They come from the relay's `NIP05_RELAYS` var, so a `relays.json` reorder or addition also needs a one-line `NIP05_RELAYS` change in `tollbooth-relay/wrangler.toml`.

## Adding, renaming or removing a name

- **eXcalibur agents:** `provision_nostr_agent` with `nip05 = name@tollbooth-dpyc.org` registers the name. Changing or clearing it frees the old name.
- **Any trusted operator key** (`source = 'nip05'` in the relay's allowlist): call NIP-86 `setnip05([pubkey, name])` on `https://relay.tollbooth-dpyc.org/` with NIP-98 auth. Pass `""` or `null` to clear. A name another pubkey holds is refused with 409.
- **By hand:** see the "NIP-05 names" section of tollbooth-relay's `DEPLOY.md`.

NIP-05 names never grant or limit relay access. NIP-86 access depends on the allowlist `source`, never on a name.
