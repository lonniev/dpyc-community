# NIP-05 Worker for tollbooth-dpyc.org

This Worker is the intended host for `https://tollbooth-dpyc.org/.well-known/nostr.json`.

`infra/nostr.json` is the name → hex pubkey source of truth. `relays.json` is the relay source of truth. The Worker joins them on every request, so adding `wss://relay.tollbooth-dpyc.org` later is a one-line `relays.json` edit.

NIP-05 fetchers, including `tollbooth-dpyc`, refuse HTTP redirects. `/.well-known/nostr.json` is always HTTP 200. Other paths on `tollbooth-dpyc.org` 301 to `https://tollbooth-dpyc.com`.

## What it serves

| Request | Response |
|---|---|
| `GET`/`HEAD /.well-known/nostr.json` | Full `{ names, relays }` |
| `GET`/`HEAD /.well-known/nostr.json?name=<handle>` | That handle only; unknown handle → empty maps, still 200 |
| `OPTIONS /.well-known/nostr.json` | 204 with CORS |
| `GET /` and any other non-`.well-known` path | 301 to `https://tollbooth-dpyc.com` |

NIP-05 headers: `Content-Type: application/json; charset=utf-8`, `Access-Control-Allow-Origin: *`, `Access-Control-Allow-Methods: GET, HEAD, OPTIONS`, `Cache-Control: public, max-age=300`.

Name lookup is case-insensitive. Handles are stored lowercase.

## Local check

```bash
python scripts/build_nip05.py
python scripts/build_nip05.py --name GoodEarth
node --test infra/nip05-worker/test/nip05.test.js
```

From this directory, after `npx wrangler dev`:

```bash
curl -sS "http://127.0.0.1:8787/.well-known/nostr.json?name=goodearth"
curl -sSI "http://127.0.0.1:8787/"
```

## Zero-downtime cutover

Live traffic today is S3 + CloudFront (`infra/nip05-stack.yaml`) on Route 53. Do not deploy or change DNS from this PR.

1. **Preview on workers.dev.** From `infra/nip05-worker/`:
   ```bash
   npx wrangler deploy
   ```
   Confirm `https://tollbooth-dpyc-nip05.<subdomain>.workers.dev/.well-known/nostr.json` returns the 20 names, the relays map, CORS, and HTTP 200 with `?name=`. Confirm `/` 301s to `https://tollbooth-dpyc.com`.

2. **Move the zone to Cloudflare** (cleanest transfer: the Worker Custom Domain needs an active Cloudflare zone). Add `tollbooth-dpyc.org` as a Cloudflare zone and recreate the current records so the apex still aliases the CloudFront distribution. Then change the registrar nameservers. Traffic keeps hitting S3 + CloudFront while the new zone is verified.

3. **Attach the hostname.** The `production` env already declares the Custom Domain:
   ```bash
   npx wrangler deploy --env production
   ```
   Cloudflare issues the certificate and replaces the apex record so `tollbooth-dpyc.org` points at the Worker.

4. **Verify production** before touching AWS:
   ```bash
   curl -sSI "https://tollbooth-dpyc.org/.well-known/nostr.json"
   curl -sS "https://tollbooth-dpyc.org/.well-known/nostr.json?name=goodearth"
   curl -sSI "https://tollbooth-dpyc.org/"
   ```
   Expect HTTP 200 and JSON on the well-known path (never a redirect), and 301 to `https://tollbooth-dpyc.com` on `/`.

5. **Keep the S3 stack** until the new path has been stable. Tear-down is a later change.

Rollback: point nameservers (or the Custom Domain) back at the CloudFront distribution. The S3 object is unchanged.
