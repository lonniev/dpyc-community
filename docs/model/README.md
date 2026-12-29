# DPYC™ Software Factory — architecture model

A formal model of the agentic pipeline that triages, fixes, reviews and lands work across
the fleet: its crew, the common behavior every repo inherits from this repository, the
guards on who may change what, both funding rails, the tech stack, and the state machines
that govern an issue, a pull request, and an outage.

## Read it

**[The article, rendered](https://lonniev.github.io/dpyc-community/model/factory-model.html)** —
model, diagrams and source as one page, published by GitHub Pages straight from `main`.
Nothing to build and no URL to hunt for; it updates when this directory does.

For a PDF, open that page and print it — it has a print stylesheet, so the rail collapses
and diagrams stay whole. GitHub also renders [`diagrams.md`](./diagrams.md) natively,
mermaid and all, if you only want the pictures.

| File | What it is |
|---|---|
| [`dpyc-factory.sysml`](./dpyc-factory.sysml) | The model — SysML v2 textual notation. Twelve packages: vocabulary, items, identity, platform, intention graph, roles, distribution, behavior (state machines), guards, fleet, deployment, assurance. |
| [`diagrams.md`](./diagrams.md) | Six Mermaid renderings — tech stack, crew, issue lifecycle, PR lifecycle, funding rails, escalation sequence — plus the guard map as a table. |
| [`factory-model.html`](./factory-model.html) | The two above, plus the model source, as one print-ready page. **Generated — never hand-edit.** |
| `build_page.py`, `page.css` | The generator. `python3 build_page.py` rewrites `factory-model.html` from the sources beside it. |
| `check.mjs`, `package.json` | Diagram checks. `npm install && npx playwright install chromium && node check.mjs` parses and renders every mermaid block in a real Chromium with the locked mermaid; exits non-zero on failure. |
| `check_states.py` | State-machine completeness. Asks which *ambient* events — those GitHub, the canary or a human can deliver at any moment — have no transition in a given state. Exits non-zero on any unexplained gap. |
| `check_workflows.py` | Workflow-graph startability. Every reusable-workflow caller job uses only the keys GitHub permits, so no file silently fails to parse. Added after a stray `continue-on-error` took `deploy-verify` down fleet-wide; exits non-zero on any illegal key. |

Mermaid was chosen over PlantUML because GitHub renders it inline with no toolchain — the
diagrams stay readable in the same place the source they describe lives.

## What is deliberately *not* in the model

- **The Digest's prose output and the Housekeeper's tidy heuristics.** Both are inline
  prompts whose specifics change often; the model captures their trigger, scope, token
  and tier, which is what governs their blast radius.
- **Per-repo CI internals** beyond runner OS and required-check name. Each repo's
  `ci.yml` is its own concern; the Factory only cares that a green context exists and is
  required.
- **The DPYC network's own economics** — Authorities, certification, demurrage. The
  Factory *consumes* that network as a patron; it does not define it.

## Provenance — element → source map

Every modelled element traces to code in this repository. Where a comment in the model
explains *why* something is shaped the way it is, that rationale came from the source
file's own header comments, which are unusually rich.

| Model element | Source |
|---|---|
| `Roles::Porter`, `Behavior::IssueLifecycle` triage branches | `factory/porter.prompt.md`, `.github/workflows/service-desk.yml` |
| `Roles::Journeyman`, no-change close, reuse-before-build, prove-the-fix | `factory/journeyman.prompt.md`, `.github/workflows/engineering.yml` |
| `Roles::QA`, the invariant checklist | `.github/workflows/qa.yml` (inline prompt) |
| `Roles::PRDialogue` / `PRRevision`, and the split between them | `.github/workflows/pr-dialogue.yml`, `pr-revision.yml`, `factory/pr-revision.prompt.md`, `factory/README.md` |
| `Roles::Housekeeper` | `.github/workflows/housekeeper.yml`, `factory/housekeeper.prompt.md` |
| `Roles::Digest` | `.github/workflows/digest.yml` |
| `Roles::Escalation`, `Guards::G6`, `G7`, escalation sequence | `.github/workflows/escalation.yml` |
| `Roles::AutoMerge` + the low-risk path pattern | `.github/workflows/auto-merge.yml` |
| `Roles::ApprovalMerge` | `.github/workflows/approval-merge.yml` |
| `Roles::DoctrineLint`, `Guards::G1`–`G4`, `G11` | `scripts/doctrine_lint.py`, `.github/workflows/doctrine-lint.yml` |
| `Roles::DeployVerify` | `.github/workflows/deploy-verify.yml`, `scripts/deploy-verify-caller.yml` |
| `Roles::FundingSentinel`, `Guards::G13` | `factory/actions/funding-sentinel/{action.yml,detect_signature.py}` |
| `Roles::CreditCanary`, `Behavior::FundingLifecycle`, the replay table | `.github/workflows/factory-credit-canary.yml` |
| `Roles::BlockRetire`, `Behavior::FundingBlockLifecycle` | `.github/workflows/block-retire.yml`, `factory/actions/funding-sentinel/stamp_cypher.py` |
| `Roles::Scout`, `Identity::ScoutReporter` | `tollbooth-dpyc/src/tollbooth/tools/report_issue.py`, the FIELD REPORTS clause in `factory/porter.prompt.md`, `allowed_non_write_users` in `service-desk.yml` |
| `Identity::AgentKeyring`, `Guards::G9` | the `--mcp-config` blocks in `service-desk.yml` / `engineering.yml`; `tollbooth.agent_keyring` in the SDK |
| `Identity::HolderConnection`, `HolderWallet`, `CourierNonce`, `ProofGrant` | tollbooth-dpyc `holder_auth.py`, `vaults/holder_store.py`, `tools/proof.py` (`receive_npub_proof`), `identity_proof.require_held_grant`, `proven_npub.py` (grant lifetimes) |
| `Platform::OpenRouter`, the tier map | `factory/actions/resolve-model/action.yml` |
| `Vocabulary::*` — all 32 labels | `scripts/apply_labels.sh` |
| `Distribution::ThinCaller` and every caller guard | `scripts/factory-callers/agentic-*.yml` |
| `Distribution::SyncFactoryCallers`, `ApplyLabels`, `RequireCICChecks` | `scripts/sync-factory-callers.sh`, `apply_labels.sh`, `require_ci_checks.py` |
| `Guards::G3` (branch protection profile) | `scripts/require_ci_checks.py`, `scripts/factory-CODEOWNERS` |
| `IntentionGraph::*`, `Guards::G10` | cypher-mcp's `scripts/factory_vocabulary.py` write templates; the `mcp__graph__*` grants in the role workflows |
| `Fleet::*` | the escalation allowlist in `escalation.yml`, cross-checked against the working-directory checkouts |

## Reading the model

Three ideas explain most of its shape, and they are worth holding while reading:

1. **Behavior is data; powers are not.** Role prompts live in `factory/*.prompt.md` and
   the crew may evolve them by PR. The workflow skeleton that grants permissions, mints
   tokens and sets `--allowedTools` is human-only — and that separation is *structural*,
   because the GitHub App carries no `workflows: write`, so an agent token cannot push
   such an edit even under a successful injection.
2. **Judgement gets an agent; policy gets bash.** Every gate that could actually land
   code — merge, escalation, lint, deploy verification — is LLM-free, which makes it
   immune both to prompt injection and to an exhausted key at the moment it matters.
3. **Containment is funding, not policy.** Each agent is a DPYC patron holding its own
   nsec and buying its own memory-graph writes with sats. The human's routine oversight
   is topping up balances; a drained agent degrades gracefully rather than stalling.

## Verification

Everything here is machine-checked, and the checks run in CI — the `model` job in
`.github/workflows/ci.yml`. That job always reports, deliberately without a `paths:`
filter: a path-filtered workflow posts no status on PRs that miss the filter, and a
required context that sometimes never posts leaves merges pending forever, which is the
trap `scripts/require_ci_checks.py` exists to refuse. It skips its own expensive steps
when `docs/model` is untouched, so it stays cheap while remaining safe to require.

Four gates run there:

1. **`check_workflows.py`** — the workflow graph will actually *start*: every
   reusable-workflow caller job uses only the keys GitHub permits, so no file silently
   fails to parse. Tracked separately from the model diff, because a workflow-only change
   is exactly what once slipped a `docs/model/` path filter and broke deploy-verify.
2. **`check_states.py`** — state-machine completeness.
3. **The page is current** — `build_page.py` is re-run and the result diffed against the
   committed `factory-model.html`, so editing a source without rebuilding cannot land.
4. **`check.mjs`** — every mermaid block parses *and* renders.

Run all three locally exactly as CI does:

```
python3 docs/model/check_states.py --verbose
python3 docs/model/build_page.py && git diff --exit-code -- docs/model/factory-model.html
cd docs/model && npm ci && node check.mjs
```

`sysml validate` is **not** in CI — it needs a Rust toolchain and a `cargo install`, which
is a poor trade against how rarely the grammar breaks. Run it by hand when the model
changes shape.

**The model** parses clean under [nomograph-sysml](https://github.com/nomograph-ai/sysml),
a Rust CLI over `tree-sitter-sysml`:

```
cargo install nomograph-sysml
sysml validate docs/model/dpyc-factory.sysml
{"file":"docs/model/dpyc-factory.sysml","valid":true,"diagnostics":[]}
```

Indexing reports 494 elements and 981 relationships, including all 14 requirements, four
state machines with 42 transitions, ten enumerations and twelve packages — so the grammar
is understood, not merely tokenized.

`sysml check all` still reports findings, and as of **v0.2.0 every one of them is a tool
limitation rather than a defect in the model**. Each was isolated to a minimal reproducer:

| Check | Findings | Why |
|---|---|---|
| `DanglingReferences` | 205 | `String` / `Boolean` / `Integer` / `Real` resolve to the SysML v2 standard library, which is not in the index; the remainder are literal value bindings (`= "reader"`, `= false`, `= Provenance::'human-authored'`) counted as unresolved targets. |
| `OrphanRequirements`, `UnverifiedRequirements`, `MissingVerification` | 15 / 15 / 26 | The indexer extracts only `Member` and `TypedBy` relationships — `Satisfy` and `Verify` are never produced, so these checks cannot pass for any model. An eight-line file with `satisfy requirement R by t;` and `verify requirement R;` reports the same findings. |
| `UnconnectedPorts` | 3 | `Connect` is likewise not extracted, and the check also flags port *definitions*, which are never themselves connected. |
| `MetamodelConformance` | 1 | Reports `port def GraphToolPort` as having no type. A port def *is* a type; a two-line canonical port def reproduces it. |

So treat a clean `validate` as the meaningful signal today, and the `check` counts as noise
until the indexer grows those relationship kinds.

With thanks to [Nomograph Labs](https://nomograph.ai/) for the tool — a hand-authored model
is only a claim until something with a real grammar agrees with it.

**The state machines** are checked for completeness by `check_states.py`. Its first run
found six gaps, and acting on them changed the *workflows*, not just the model:

- **No mutual exclusion existed anywhere.** Not one role workflow had a `concurrency:`
  block, so two Journeymen could branch the same `agent/fix-<n>` and race pushes — with the
  credit canary's `agent/fix` re-toggle as the likeliest trigger. `agent/working` was a
  beacon being read as a lock. Every role now carries a per-item concurrency group
  (guard G15); QA is the only one that cancels in flight, because it would otherwise
  review a head that a new push already replaced.
- **A PR closed without merging stranded its issue.** It kept `agent/fix` while no agent
  was coming back, and nothing in the pipeline noticed. The Housekeeper gained an UNSTRAND
  sweep that returns such issues to triage.
- **An owner approval overrides `qa/flag`,** because `approval-merge.yml` reads no `qa/*`
  label at all. That is the intended ordering — QA advises the human rather than vetoing
  them — but it was undocumented, and is now stated in the workflow itself.

The other three were model drift from workflows that already handled the case, and the
check now holds the model to them.

**The diagrams** all parse and render under Mermaid's own engine, in a real Chromium —
`check.mjs` in this directory runs `mermaid.parse()` then `mermaid.render()` over every
fenced block in `diagrams.md` with the mermaid the lockfile pins, and `build_page.py` pins the
page's CDN import to that same version, so readers get the build CI rendered. (A jsdom
stand-in used to do the rendering; it failed six diagrams Chrome drew fine the day mermaid
11.17 landed, which is how it stopped being trusted.) Two constructs to avoid in a **sequence** diagram, both of which
bit this document: a literal `--` in message text is lexed as the start of an arrow token,
and a `;` anywhere in a note ends the statement early. Mermaid 13 draws labels as SVG text:
`<br>`, `<b>` and `<i>` still format, and any other tag (`<code>` included) is drawn as
written.

## Caveats

Both files are a snapshot of `main` as read on 2026-08-21. The Factory changes itself by
PR, so re-derive rather than trust this model when the answer matters — `factory/README.md`
is the crew's own living table, and the workflow headers are the authoritative rationale.

The assurance case in §12 is written for a conformant reader. Because nomograph 0.2.0 does
not extract those relationships, its traceability is currently legible to humans and to
other SysML v2 tooling, but invisible to the checker.
