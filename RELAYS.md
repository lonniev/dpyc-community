# DPYC Supported Nostr Relays

`relays.json` in this repository is the **single source of truth** for which Nostr
relays the DPYC federation uses. Every Tollbooth server (via the `tollbooth-dpyc`
wheel) and every front-end (the Pricing Studio iOS app) fetches this list over
GitHub raw HTTPS. There is no hardcoded relay list anywhere else — change the set
here and the whole federation follows.

Raw URL clients fetch:

```
https://raw.githubusercontent.com/lonniev/dpyc-community/main/relays.json
```

The NIP-05 document at `tollbooth-dpyc.org/.well-known/nostr.json` is served by
`lonniev/tollbooth-relay` from its D1 (see [`infra/NIP05.md`](infra/NIP05.md)). It
publishes this URL list under `relays` through the relay's `NIP05_RELAYS` var, so
when this file changes, mirror the new order in `tollbooth-relay/wrangler.toml`.

## Curation criteria

A relay belongs on this list only if it meets **all** of these:

1. **Reliable** — high, proven uptime.
2. **Open for writes** — accepts events from arbitrary npubs with no payment or
   allow-list gate.
3. **Keeps what it accepts** — holds an event until its reader fetches it. A relay
   whose NIP-11 document says it stores events only in memory (e.g. `memlay`)
   acknowledges writes and answers reads, then loses the event; it is ranked last,
   and `tollbooth-dpyc` never pins it as a Secure Courier rendezvous.

The open-write requirement is not optional: the Secure Courier delivers
credential DMs from *arbitrary patron npubs* to operators. A paywalled or
metadata-only relay (however well-run) would silently reject those writes and
strand the flow, so such relays are excluded even when they are individually
excellent (e.g. `nostr.wine`, which is paid; profile-only relays like
`purplepag.es`).

## First-party relay

Since `relays.json` 1.5.0 (2026-12-24), `wss://relay.tollbooth-dpyc.org` — the
federation's own relay (`lonniev/tollbooth-relay`) — is first and flagged
`primary: true`, with `relay.primal.net` as the first fallback. It differs from
the third-party members on criterion 2: general writes are limited to its D1
allowlist (Tollbooth DPYC operator keys and the agents they vouch for via NIP-86), while NIP-59 gift wraps (kind 1059), the envelopes Secure
Courier credential DMs travel in, are open to any sender. It is listed because
it is ours to keep reliable, not because it is an open relay for arbitrary
writes.

## Client behavior

Clients cache the fetched list and refresh only when their **cache is older than
3 days**. There is no baked-in fallback list:

- **Fresh cache (< 3 days)** → used directly, no fetch.
- **Stale or absent cache** → refetch from GitHub raw.
- **Refresh fails but a previously-fetched copy exists** → keep serving that
  last-known-good copy (stale-if-error) rather than going dark.
- **Cold start with no cache and an unreachable GitHub** → relay-dependent
  operations fail closed. This is the same trust model the members registry
  already uses (`members/read-only-lookup-cache.json`).

## Usage protocol — how the federation uses the set

The relays in `relays.json` form one shared pool. Different subsystems draw on it
differently:

| Subsystem | Strategy |
|---|---|
| **Secure Courier DMs** (credentials) | Try relays in order; **pin the first relay that serves DM reads, is not in-memory (NIP-11) and accepts the publish** as the per-conversation rendezvous (the chosen relay is embedded in the DM so the responder replies there). |
| **Identity proof** (`request/receive_npub_proof`) | Drain **only** the pinned rendezvous relay from the courier exchange. |
| **Audit trail** (ledger events) | **Broadcast to all** relays, fire-and-forget. |
| **Bootstrap config** (kind-30078, NIP-33) | Publish/poll across the whole set. |
| **Profile** (kind-0 read/publish) | Fan out across the whole set. |

Array order is **fallback** preference order. The entry flagged `primary: true`
(or, absent that flag, the first entry) is the courier's first rendezvous try
when nothing better is known.

Live ordering is measured, not declared. The DPYC Oracle probes every relay in
this set and serves `get_relays()` with the reachable ones first, so a relay
that is down is demoted within minutes without a PR. A relay's position here
therefore expresses judgement about the *set*; the Oracle expresses the truth
about *right now*. The declared order still governs two cases: a cold Oracle
that cannot reach any relay, and clients that read this file directly.

Curation — which relays belong in the set at all — remains a human decision made
here. A relay that is merely down is demoted automatically and stays in the
file; remove it only when it stops meeting the criteria above, or when the
federation agrees nothing of ours can still be sitting on it. On 2026-12-23
four defunct relays left the set (`relay.0xchat.com`, `relay.nostr.band`,
`relay.mostr.pub`, `nostr-pub.wellorder.net`). `relay.damus.io` stayed: a live
probe that day still got its NIP-11 document and intermittent WSS handshakes.

## Editing the set

1. Edit `relays.json` — add/remove relays, bump `version`, update `updated_at`.
2. Open a PR. CI (`validate-relays.yml`) validates it against
   `schemas/relays.schema.json`.
3. On merge to `main`, clients pick up the change on their next cache refresh
   (within 3 days; sooner on a cold start).
