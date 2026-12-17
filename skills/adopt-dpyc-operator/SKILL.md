---
name: adopt-dpyc-operator
description: Bring a repo you own into the DPYC Software Factory — CODEOWNERS, the agentic workflows, the pipeline secrets, branch protection, auto-merge, and the MCP registry entry. Use after `bootstrap-dpyc-operator` has produced a working operator, or when an existing repo of yours is missing the factory apparatus. NOT for operators other people own.
license: Apache-2.0
---

# Adopt an operator into the Factory

`bootstrap-dpyc-operator` builds an operator **anyone** can run: it wraps an API, joins the
network, and takes sats. This skill does the other half, and it is **owner-only**.

Everything here binds the repo to one identity: `@lonniev` in CODEOWNERS, the factory App's
private key, the Porter and Journeyman nsecs, reusable workflows in `lonniev/dpyc-community`,
and a `com.tollbooth-dpyc/*` name in the Official MCP Registry. The registry private key
(`MCP_PRIVATE_KEY`) lives only in `dpyc-community`; a server repo does not get a copy.
Someone else running this would produce a repo that answers to a person who is not them.
That is why it lives here and not in the public exemplar.

## The distinction worth holding

A repo can be a **working operator** and not be **adopted**. roastify-mcp was exactly that for
a day: live, credentialled, priced, serving real data — and merging its own commits straight
to `main` with no code-owner gate, no doctrine lint, no GitHub Release on a tag, and absent
from the registry. Nothing failed, because nothing was watching. Adoption is what makes the
repo's mistakes visible.

## Procedure

### 1. Confirm this is yours to adopt
The repo must be under your account and intended for the factory. If you are helping someone
build a DPYC operator they will own, stop — `bootstrap-dpyc-operator` is the whole job.

### 2. Copy the furniture from the live exemplar
Clone `tollbooth-sample` fresh; never copy from memory or from a sibling that may have drifted.

```bash
git clone --depth 1 https://github.com/lonniev/tollbooth-sample.git /tmp/exemplar
```

Take, verbatim unless noted:

| From the exemplar | Adapt? |
|---|---|
| `.github/CODEOWNERS` | **yes** — rewrite the propagation note (below) |
| `.github/workflows/agentic-*.yml` (all of them) | no — thin callers into `dpyc-community` |
| `.github/workflows/doctrine-lint.yml` | no |
| `.github/workflows/release.yml` | no |
| `.github/workflows/changelog.yml`, `scripts/changelog.py`, `changelog.d/README.md` | no — changelog fragments; `scripts/sync-changelog-fragments.sh <repo>` installs them |
| `.github/workflows/publish-mcp-registry.yml` | keep until Phase 3 — see **Registry publish** below |
| `server.json` | **yes** — `name` is `com.tollbooth-dpyc/<server>`, plus description, repository URL, remote URL |
| `constraints/example_*.json` | no |

Diff rather than eyeball, so a newly added workflow is not silently skipped:

```bash
for f in $(cd /tmp/exemplar && find .github server.json constraints -type f | sort); do
  [ -f "$f" ] || echo "MISSING: $f"
done
```

**CODEOWNERS keeps its shape and changes its note.** The shape is default-deny: catch-all
first (`* @lonniev`), carve-outs after (`/tests/`, `*.md`), because CODEOWNERS is
last-match-wins — written the other way round, any file not yet imagined lands unreviewed.
The note at the foot must describe *this* operator's sensitive surface, not the exemplar's
weather service. Name the specific thing a plausible-looking edit could break. For a
bring-your-own-key operator that is the credential gate: a default key added to the resolver
would hand one patron's world to every caller.

**Registry publish.** `server.json` `"name"` is `com.tollbooth-dpyc/<server>` (the DNS
namespace for `tollbooth-dpyc.com`). `dpyc-community`'s
`.github/workflows/mcp-registry-fleet-publish.yml` is what publishes it. Do not copy
`MCP_PRIVATE_KEY` into the server repo.

The exemplar may still carry `publish-mcp-registry.yml`. That caller uses GitHub OIDC,
which the registry maps to `io.github.lonniev/*`, and it stays only so those callers do
not break before they are replaced. Leave the file in place until that replacement. The
replacement is a thin dispatch — no checkout — on `workflow_dispatch` and on a `v*` tag:

```yaml
name: Publish to MCP Registry
on:
  workflow_dispatch:
  push:
    tags: ["v*"]
permissions:
  contents: read
jobs:
  dispatch:
    runs-on: ubuntu-latest
    steps:
      - name: Mint a token that can dispatch dpyc-community
        id: app
        uses: actions/create-github-app-token@v3
        with:
          app-id: ${{ secrets.DPYC_BOT_APP_ID }}
          private-key: ${{ secrets.DPYC_BOT_PRIVATE_KEY }}
          owner: lonniev
          repositories: dpyc-community
          permission-contents: write
      - name: Ask the fleet publisher
        env:
          GH_TOKEN: ${{ steps.app.outputs.token }}
        run: |
          set -euo pipefail
          gh api --method POST repos/lonniev/dpyc-community/dispatches \
            -f event_type=mcp-registry-publish \
            -f client_payload[repo]="${GITHUB_REPOSITORY#*/}" \
            -f client_payload[ref]="$GITHUB_REF"
```

`GITHUB_TOKEN` cannot dispatch another repository. This App token can push to
`dpyc-community`, which is why the job checks nothing out. A dry run from a laptop,
without that token, is:

```bash
gh workflow run "DPYC MCP Registry fleet publish" --repo lonniev/dpyc-community \
  -f repos=<repo> -f ref=vX.Y.Z -f dry_run=true
```

Drop `-f dry_run=true` to publish. `ref` empty uses the default branch; a `v*` tag also
sets `server.json` `version`.

### 3. Repo settings
```bash
gh api repos/<owner>/<repo> --method PATCH -f allow_auto_merge=true
```
Not optional. `agentic-auto-merge.yml` calls `gh pr merge --auto`, and GitHub refuses that
outright — `Auto merge is not allowed for this repository` — when the toggle is off. The
workflow then fails on **every approved PR**, and it reads as a broken check rather than a
missing setting.

### 4. Branch protection
CODEOWNERS is an inert text file until protection requires code-owner review. Match the
exemplar rather than inventing a policy:

```bash
gh api repos/lonniev/tollbooth-sample/branches/main/protection \
  --jq '{checks: .required_status_checks.contexts,
         codeowners: .required_pull_request_reviews.require_code_owner_reviews,
         approvals: .required_pull_request_reviews.required_approving_review_count}'
```

Required checks name the *job*, not the workflow (e.g. `test (3.12)`), so read the target
repo's own CI job name before setting it — a context that never reports leaves every PR
blocked forever.

### 5. Pipeline secrets — five of them
Two scripts in `dpyc-community/scripts/`, split by what they carry:

```bash
scripts/bootstrap-factory-secrets.sh <repo>   # PORTER_NSEC, JOURNEYMAN_NSEC
scripts/set_pipeline_secrets.sh <app-key.pem> <repo>   # DPYC_BOT_APP_ID, DPYC_BOT_PRIVATE_KEY, ANTHROPIC_API_KEY
```

Both pipe values through stdin rather than argv, print only secret *names*, and read
`dpyc-community/.env` (gitignored) so nothing need be retyped. With no repo argument they
discover the estate from the checkouts under the working directory — pass the repo explicitly
when adopting just one.

⚠️ **Run these from a real terminal, not from an agent harness.** `gh secret set` needs a TTY;
without one it sets an **empty** secret and says nothing. An empty `DPYC_BOT_PRIVATE_KEY` fails
exactly like a missing one, several steps later, in a workflow log.

The account is a user, not an org, so there is no org-level fallback: every repo carries its
own five. Fork PRs never receive them, which is deliberate — never reach for
`pull_request_target` to work around it.

**Two more, only if the repo ships a frontend.** Not every operator does, and a deploy
credential on a repo with nothing to deploy is one more thing to rotate for no reason:

```bash
scripts/set_pages_secrets.sh <repo>   # CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID
```

That token deploys a Pages project and can do nothing else. It cannot create the DNS record a
custom domain needs, and `deploy-frontend.yml` does not attach the domain. A human attaches the
custom domain to the Pages project in the dashboard, which adds the CNAME.

**A frontend uses the one wallet.** Wallet UX is DPYC brand: layout, scope and behavior are the
same on every site. Use `Wallet` or `BalanceAndTopUp` from `@tollbooth-dpyc/web/react`, import
`@tollbooth-dpyc/web/wallet.css`, and restyle through its variables, with `decorateTile` for tile
names and marks. Never draw a top-up card of your own.

### 6. Install the App on the repo

Separate from the secrets, and the step most likely to be missed — because it fails *after*
everything else looks correctly configured. The secrets let a workflow authenticate **as**
the App; the installation is what gives that App access **to this repo**. Every agentic
workflow mints a scoped App token as its first step, so without it they all fail identically.

**https://github.com/settings/installations** → the factory App → **Configure** → under
*Repository access*, add the repo.

There is no CLI path worth relying on: a normal `gh` token gets
`403 — You must authenticate with an access token authorized to a GitHub App` from
`/user/installations`. Do it in the browser.

**Read the failure carefully, because it is good news in disguise.** A missing installation
surfaces as:

```
Not Found … /rest/apps/apps#get-a-repository-installation-for-the-authenticated-app  (404)
```

That 404 means the App *authenticated successfully* and then found no installation covering
this repo — which simultaneously proves `DPYC_BOT_APP_ID` and `DPYC_BOT_PRIVATE_KEY` are
correct and non-empty, ruling out the silent-empty-secret trap from step 5. A bad or blank
key fails earlier, and differently. Distinguish the two before re-provisioning secrets that
were fine.

### 7. Verify, then let it prove itself
```bash
gh secret list --repo <owner>/<repo>          # expect five NAMES
gh api repos/<owner>/<repo>/branches/main/protection --jq .required_status_checks.contexts
gh run list --repo <owner>/<repo> --limit 5   # agentic runs green, not red
# and one that exercises the App end to end:
gh run rerun <deploy-verify-run-id> --repo <owner>/<repo> --failed
```

**Then check the service reports its own commit sha**, because `deploy-verify` is
worthless without it and the failure is silent:

```bash
curl -s -X POST https://<host>/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"<slug>_service_status","arguments":{}}}' \
  | sed -n 's/^data: //p' | jq '.result.structuredContent.build_info'
```

Expect three keys:

```json
{ "fastmcp_cloud_url": "…", "fastmcp_cloud_git_commit_sha": "…", "fastmcp_cloud_git_repo": "…" }
```

Only `fastmcp_cloud_url` means Horizon is injecting env for the project but not the git
pair — the deployment is not associated with the GitHub repo the way a repo-linked one
is. Nothing in the repo causes this: `fastmcp.json`, the SDK version and `deployment.env`
are identical across services that do and do not report it. A project already linked to its
repo can still report no sha (FieldData, BeesKnees, ChartRemotely), and only Prefect can fix
that, so note it and move on.

The consequence if you skip this: `deploy-verify` cannot confirm any deploy for that
service, ever. It will report "healthy, cannot confirm the exact live commit" on every
merge — which is honest and harmless, but you lose the check the whole workflow exists
for, and a genuinely stale wheel will look exactly like a healthy one.

The real proof is the next PR: opened by the factory App, checks woken by a human-credential
commit, approved by you, landed by auto-merge. If any of those four steps needs a hand, the
adoption is incomplete — see `factory/README.md` for the PR procedure itself.

## What goes wrong

- **Taking only `ci.yml`.** The commonest failure, because the repo looks fine: tests run,
  CI is green, and nothing announces the absent gate. Diff the exemplar's `.github/`.
- **CODEOWNERS without branch protection.** A file that reads like a policy and enforces
  nothing.
- **`server.json` left with the exemplar's identity.** Publishes the wrong name and endpoint.
  The name has to be `com.tollbooth-dpyc/<server>`; `io.github.lonniev/*` is the old OIDC
  namespace and the fleet publisher rejects it.
- **Setting secrets from a harness.** Silent empties. See step 5.
- **A Python `.gitignore` swallowing a JS app.** The exemplar's root `.gitignore` carries a
  bare `lib/` from its virtualenv section, which matches ANY directory of that name —
  including `frontend/src/lib`. The files stay on disk, so `tsc` and `vite build` both pass
  locally; only a deploy, checking out what git actually has, finds the app has no lib, and
  it reports that as a wall of unrelated-looking type errors rather than as an absence. Any
  operator that grows a frontend needs `!frontend/src/lib/` in the root `.gitignore`.
- **A service that never reports a commit sha.** `build_info` carries only
  `fastmcp_cloud_url` and `deploy-verify` can never confirm a deploy. It is on Horizon's
  side, not anything in the repo: beesknees-mcp, chartremotely and fielddata-mcp are in this
  state, with `fastmcp.json` files matching services that report it.
  Until lonniev/dpyc-community#221 this ALSO produced a false "Deploy did not land"
  issue on every merge, because the probe's `"<sha> <version>"` string became `" 0.1.2"`
  and `read` slid the version into the sha variable.
- **Provisioning the secrets and stopping there.** The App still has no access to the repo,
  so every agentic workflow dies at its first step with a 404 that names an *apps* endpoint
  rather than a secret. See step 6 — and do not re-set the secrets in response; that 404 is
  evidence they already work.
- **Reaching for `gh pr merge --admin` when a PR stalls.** That bypasses the code-owner gate
  instead of satisfying it, on repos that move money. If a PR is blocked, find out which
  required check or review is missing — the answer is usually a repo setting from step 3 or 4.

## What NOT to do

- Do not run this against a repo someone else owns.
- Do not copy the factory files from a sibling operator; clone the exemplar. Siblings drift.
- Do not hardcode the App id, nsecs, or key paths into the repo. They live in secrets and in
  the gitignored `.env`.
- Do not weaken CODEOWNERS to make an agent's PR land unattended. The gate is the product.
