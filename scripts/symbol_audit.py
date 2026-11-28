#!/usr/bin/env python3
"""Audit the factory graph's code Symbols against the code they claim to describe.

The graph records where a symbol lives (``anchor_symbol`` -> ``file_path`` +
``verified_at_sha``) but nothing ever reads it back, so an anchor rots silently: the code
moves or dies, the node keeps pointing at it, and the next agent greps a scope that no
longer contains what it was promised.

**File existence is only the cheap half.** Measured on tollbooth-dpyc 2026-08-07: of 36
anchored symbols, 6 were stale and only ONE was file-missing. A file survives the refactor
that guts it — ``PrefectClosureExecutor.submit`` and ``async_executor._harvest_artifacts``
were anchored to ``src/tollbooth/async_executor.py``, which still exists, while the class
they name had been deleted outright. So this audit reads the file and looks for the symbol
INSIDE it. A path-only check reports a clean bill of health on a graph a sixth stale.

Second trap, and the reason ``_parent_and_leaf`` exists: a leaf-only search gives FALSE
PASSES. ``PrefectClosureExecutor.submit`` matched a *different* class's ``def submit`` in the
same file. When the parent looks like a type, the type must be found too.

This is a REPORT, never a gate. It writes nothing — not to the graph, not to the repos —
and it exits 0 whatever it finds, because a stale anchor is a fact to act on, not a build
break. Verdicts:

    ok          the anchored file exists and the symbol is in it
    file_gone   the anchored path does not exist at HEAD
    symbol_gone the file is there; the symbol is not (the half a path check misses)
    unanchored  the graph never recorded a file_path — nothing to check
    no_repo     the repo is not checked out locally, so this row was not judged
    not_code    the anchor is a file that is not source in the symbol's language
                (`__version__` anchored to pyproject.toml, `.deploy-trigger`) — there is
                no definition to find, and a file that exists is all that can be said
    obsolete    a human already retired the symbol (``status='obsolete'``); retiring is the
                answer to a stale anchor, so reporting it again would be noise

A symbol that names the MODULE itself — `tests.test_deploy_smoke` anchored to
`tests/test_deploy_smoke.py`, `server` to `server.py`, `Hero#default` (a default export) —
has no definition line to find: the file's existence is the claim, and it is checked.

Naming conformance (``factory/README.md`` -> "Symbol names in the graph") is reported on a
SEPARATE axis, never as a verdict: before the migration nothing conforms, and an audit that
answered "malformed" for every row and checked no anchors would be useless exactly when the
staleness report is most needed.

Usage:
    # rows: [{"fqn": ..., "file": ..., "lang": ..., "repo": ..., "status": ...}, ...]
    python scripts/symbol_audit.py --input symbols.json --repos-root ~/Development/.../DPYC
    python scripts/symbol_audit.py --input symbols.json --repos-root .. --verdict symbol_gone

    # live: read every Service's symbols from the graph (read-only templates, Journeyman
    # key from env), judge them against the checkouts in --repos-root, and for CI write the
    # report as markdown and the stale count as a step output:
    JOURNEYMAN_NSEC="$(cat <secure-file>)" python scripts/symbol_audit.py --graph \
        --repos-root audit-repos --markdown report.md --stale-output "$GITHUB_OUTPUT"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intention_harvest import (  # the shared naming doctrine and the registry of services
    RoleKey,
    check_symbol_fqn,
    load_operators,
    npub_from_nsec,
)
from symbol_index import _service_rows  # the graph's per-service read call

# A Swift argument-label clause is part of the NAME (`foo(npub:dm:)`); strip it before
# splitting a dotted path, or the labels' colons get mistaken for path structure.
_SWIFT_LABELS = re.compile(r"\((?:(?:[A-Za-z_][A-Za-z0-9_]*|_):)*\)$")
# A parent that names a TYPE — the thing a leaf-only search would let you skip.
_TYPE_LIKE = re.compile(r"^[A-Z]")

#: Per language, how a definition of ``{name}`` is spelled. Deliberately generous: this
#: audit's job is to catch a symbol that is GONE, so a false "present" costs less than a
#: false "deleted" that sends someone chasing live code.
_DEFINITION_PATTERNS: dict[str, tuple[str, ...]] = {
    "python": (r"^\s*(?:async\s+)?def\s+{name}\b", r"^\s*class\s+{name}\b",
               r"^\s*{name}\s*(?::[^=]+)?=", r"^\s*{name}\s*:\s*\w"),
    "typescript": (r"\b(?:function|class|interface|type|enum)\s+{name}\b",
                   r"\b(?:const|let|var)\s+{name}\b", r"^\s*{name}\s*[:(]",
                   r"\b{name}\s*=\s*(?:function|\()"),
    "swift": (r"\bfunc\s+{name}\b", r"\b(?:class|struct|enum|protocol|actor)\s+{name}\b",
              r"\b(?:let|var)\s+{name}\b",
              # An argument LABEL is part of the name too (`foo(npub:dm:)` is how the graph
              # spells it), and a protocol method like `application(_:didReceiveRemoteNotification:
              # fetchCompletionHandler:)` is DECLARED as `func application(...,
              # didReceiveRemoteNotification userInfo: ...)`, so its label sits mid-signature.
              r"\bfunc\s+\w+\s*\([^{{]*?\b{name}\s+\w+\s*:"),
    "rust": (r"\bfn\s+{name}\b", r"\b(?:struct|enum|trait|impl|type)\s+{name}\b",
             r"\b(?:const|static)\s+{name}\b"),
}
_DEFINITION_PATTERNS["javascript"] = _DEFINITION_PATTERNS["typescript"]

#: `<path>#default` names a module's default export, which no `default` identifier defines:
#: it is spelled `export default ...` or `export { X as default }`.
_DEFAULT_EXPORT = (r"\bexport\s+default\b", r"\bas\s+default\b")

#: The suffixes of source files per language. An anchor on anything else (`pyproject.toml`
#: for `__version__`, which is resolved from package metadata; the extensionless
#: `.deploy-trigger`) has no definition in it to look for.
_SOURCE_SUFFIXES: dict[str, tuple[str, ...]] = {
    "python": (".py",),
    "typescript": (".ts", ".tsx", ".js", ".jsx", ".mjs"),
    "swift": (".swift",),
    "rust": (".rs",),
}
_SOURCE_SUFFIXES["javascript"] = _SOURCE_SUFFIXES["typescript"]


@dataclass(frozen=True)
class Finding:
    fqn: str
    repo: str
    file: str | None
    verdict: str
    detail: str = ""
    #: Naming conformance is an INDEPENDENT axis from anchor staleness, and must never
    #: short-circuit it. Before the migration nothing conforms, which is precisely when the
    #: staleness report is most needed — an audit that answered "malformed" 78 times and
    #: checked no anchors would be useless exactly when it matters.
    conforms: bool = True
    naming: str = ""


def strip_repo_prefix(fqn: str) -> str:
    """Return the import-path part of a `<repo>:<path>` fqn (pre-migration names pass through)."""
    repo, sep, rest = fqn.partition(":")
    # Only treat it as a prefix when it looks like a repo slug — Rust's `::` and a stray
    # `file.py:42` must not be mistaken for one.
    return rest if sep and re.fullmatch(r"[a-z0-9][a-z0-9-]*", repo) else fqn


def _parent_and_leaf(fqn: str) -> tuple[str | None, str]:
    """Split a symbol into (containing type, leaf name).

    The parent is returned ONLY when it looks like a type, because that is the case where a
    leaf-only search silently passes: `Foo.submit` finds some *other* class's `submit`.
    """
    path = _SWIFT_LABELS.sub("", strip_repo_prefix(fqn))
    parts = re.split(r"\.|::|#|/", path)
    parts = [p for p in parts if p]
    if not parts:
        return None, ""
    leaf = parts[-1]
    parent = parts[-2] if len(parts) > 1 else None
    return (parent if parent and _TYPE_LIKE.match(parent) else None), leaf


def symbol_present(text: str, fqn: str, lang: str | None,
                   file_parts: tuple[str, ...] = ()) -> tuple[bool, str]:
    """Is ``fqn`` defined anywhere in ``text``? Returns (present, what_was_missing).

    ``file_parts`` is the anchored file's path with its suffix dropped, as segments:
    ``("frontend", "src", "components", "FundingStatusPanels")``. It suppresses the false
    positives a capitalisation heuristic alone cannot avoid:

    * a capitalised parent that is one of those segments is a path, not a containing type.
      In `frontend.src.components.FundingStatusPanels.PatronFundingStatus` the parent is the
      FILE, and demanding a `type FundingStatusPanels` inside it reports a live export as
      deleted; in Swift's `PricingStudio.OpenRouterService` it is the MODULE, which is the
      target's directory and is declared nowhere in source.
    * a leaf that IS the file's own name (`tests.test_deploy_smoke`, `server`) names the
      module, not something inside it. So does `__doc__`. The file was found; that is the
      whole claim.
    """
    patterns = _DEFINITION_PATTERNS.get((lang or "").lower())
    if not patterns:
        return True, ""  # unknown language: never claim a deletion we cannot see
    parent, leaf = _parent_and_leaf(fqn)
    if leaf == "__doc__" or file_parts[-1:] == (leaf,):
        return True, ""
    if parent in file_parts:
        parent = None
    is_default_export = leaf == "default" and (lang or "").lower() in ("typescript", "javascript")
    for name, label in ((parent, f"type {parent}"), (leaf, leaf)):
        if not name:
            continue
        spellings = (_DEFAULT_EXPORT if is_default_export and name == leaf
                     else [p.format(name=re.escape(name)) for p in patterns])
        if not any(re.search(p, text, re.MULTILINE) for p in spellings):
            return False, label
    return True, ""


def _naming(fqn: str) -> tuple[bool, str]:
    try:
        check_symbol_fqn(fqn)
    except ValueError as exc:
        # First sentence only — but split on ". ", never ".", or a dotted fqn is mangled
        # ("symbol fqn 'tollbooth" instead of the actual complaint). Then drop the quoted
        # name itself, so the report can COUNT reasons instead of printing 78 rows that
        # each occur exactly once.
        reason = str(exc).split(". ")[0]
        return False, re.sub(r"'[^']*'", "", reason).replace("  ", " ").strip()
    return True, ""


def audit_row(row: dict, repos_root: Path) -> Finding:
    fqn, repo = row.get("fqn", ""), row.get("repo", "")
    file_path, lang = row.get("file"), row.get("lang")
    conforms, naming = _naming(fqn)

    def finding(verdict: str, detail: str = "") -> Finding:
        return Finding(fqn, repo, file_path, verdict, detail, conforms, naming)

    if row.get("status") == "obsolete":
        return finding("obsolete", "retired by a human; not judged")
    if not file_path:
        return finding("unanchored", "no file_path recorded")
    root = repos_root / repo
    if not root.is_dir():
        return finding("no_repo", f"{root} not checked out")
    target = root / file_path
    if not target.exists():
        return finding("file_gone", "path absent at HEAD")
    suffixes = _SOURCE_SUFFIXES.get((lang or "").lower())
    if suffixes and target.suffix not in suffixes:
        return finding("not_code", f"anchored to {target.name}, not {lang} source")
    file_parts = (*Path(file_path).parts[:-1], target.stem)
    present, missing = symbol_present(target.read_text(errors="replace"), fqn, lang,
                                      file_parts=file_parts)
    if not present:
        return finding("symbol_gone", f"missing: {missing}")
    return finding("ok")


def audit(rows: list[dict], repos_root: Path) -> list[Finding]:
    # The graph can hand back the same row twice (duplicate Service nodes double every row
    # from symbols_in_service — cypher-mcp fix/service-identity-one-key), so dedupe first or
    # every count is inflated for exactly the repos that are doubled.
    seen: set[tuple] = set()
    out: list[Finding] = []
    for row in rows:
        key = (row.get("fqn"), row.get("repo"), row.get("file"))
        if key in seen:
            continue
        seen.add(key)
        out.append(audit_row(row, repos_root))
    return out


def stale_count(findings: list[Finding]) -> int:
    """Anchors that are provably wrong: the file is gone, or the symbol is gone from it."""
    return sum(f.verdict in ("symbol_gone", "file_gone") for f in findings)


def format_report(findings: list[Finding], only: str | None = None) -> str:
    counts = Counter(f.verdict for f in findings)
    lines = [f"{len(findings)} distinct symbols audited", "", "ANCHORS"]
    for verdict in ("ok", "symbol_gone", "file_gone", "unanchored", "no_repo", "not_code",
                    "obsolete"):
        if counts.get(verdict):
            lines.append(f"  {verdict:12s} {counts[verdict]}")
    stale = stale_count(findings)
    checked = stale + counts.get("ok", 0)
    if checked:
        lines.append(f"  -> STALE {stale}/{checked} of the anchors that could be checked"
                     + (f"; {counts['symbol_gone']} of them have a file that still exists,"
                        " so a path-only check would miss them"
                        if counts.get("symbol_gone") else ""))
    nonconforming = [f for f in findings if not f.conforms]
    lines += ["", f"NAMING  {len(findings) - len(nonconforming)}/{len(findings)} conform"]
    for reason, n in Counter(f.naming for f in nonconforming).most_common():
        lines.append(f"  {n:>4}  {reason}")

    # `ok` needs no action; `obsolete` is the action already taken.
    detail = [f for f in findings
              if f.verdict not in ("ok", "obsolete") and (not only or f.verdict == only)]
    if detail:
        lines.append("")
        for f in sorted(detail, key=lambda f: (f.verdict, f.repo, f.fqn)):
            flag = "" if f.conforms else "  [also malformed]"
            lines.append(f"  [{f.verdict}] {f.repo}: {f.fqn}"
                         + (f"  ({f.detail})" if f.detail else "") + flag)
    return "\n".join(lines)


def format_markdown(findings: list[Finding]) -> str:
    """The report as a GitHub step summary / issue body."""
    return ("## Symbol anchor audit\n\n"
            "Report only: nothing was written to the graph or to any repo. Anchors a human "
            "already retired are not judged.\n\n"
            f"```text\n{format_report(findings)}\n```\n")


# --------------------------------------------------------------------------- #
# The live graph (read-only)
# --------------------------------------------------------------------------- #

def service_names(repos_root: Path, operators_dir: Path) -> list[str]:
    """Every Service worth reading: each repo checked out, and each the registry names.

    The checkouts are what can be judged; the registry adds the services that are not
    checked out, so they surface as ``no_repo`` rather than vanish from the report.
    """
    checked_out = {p.name for p in repos_root.iterdir() if p.is_dir()}
    return sorted(checked_out | {s.name for s in load_operators(operators_dir)})


async def collect_rows(client: Any, repos: list[str], key: RoleKey) -> list[dict]:
    """Audit rows for ``repos`` from the graph's READ templates; never a write.

    ``symbols_in_service`` lists every symbol but not whether a human retired it;
    ``unused_or_obsolete_symbols`` lists the retired ones (and merely unused ones, which
    are NOT retired and stay in the audit).
    """
    rows: list[dict] = []
    for repo in repos:
        retired = {r["symbol"] for r in
                   await _service_rows(client, "unused_or_obsolete_symbols", repo, key)
                   if r.get("status") == "obsolete"}
        for r in await _service_rows(client, "symbols_in_service", repo, key):
            rows.append({"fqn": r["symbol"], "file": r.get("file"), "lang": r.get("lang"),
                         "repo": repo,
                         "status": "obsolete" if r["symbol"] in retired else None})
    return rows


async def graph_rows(url: str, repos: list[str], key: RoleKey) -> list[dict]:
    from tollbooth.mcp_client import service_client

    async with service_client(url, key.nsec) as client:
        return await collect_rows(client, repos, key)


def main() -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path,
                        help="JSON list of {fqn, file, lang, repo, status} rows from the graph")
    source.add_argument("--graph", action="store_true",
                        help="read the rows from the live graph (JOURNEYMAN_NSEC in the env)")
    ap.add_argument("--repos-root", required=True, type=Path,
                    help="directory holding the repo checkouts")
    ap.add_argument("--operators-dir", type=Path, default=here.parent / "members" / "operators",
                    help="with --graph: the registry whose services are read as well")
    ap.add_argument("--url", default=os.environ.get("CYPHER_MCP_URL",
                                                    "https://cypher-mcp.fastmcp.app/mcp"))
    ap.add_argument("--verdict", help="show only this verdict in the detail list")
    ap.add_argument("--markdown", type=Path,
                    help="also write the report here as markdown (a step summary / issue body)")
    ap.add_argument("--stale-output", type=Path,
                    help="append `stale=<count>` here (pass $GITHUB_OUTPUT) for a later step")
    args = ap.parse_args()

    repos_root = args.repos_root.expanduser().resolve()
    if args.graph:
        nsec = os.environ.get("JOURNEYMAN_NSEC", "")
        if not nsec:
            ap.error("--graph needs JOURNEYMAN_NSEC in the environment")
        repos = service_names(repos_root, args.operators_dir)
        rows = asyncio.run(graph_rows(args.url, repos, RoleKey(npub_from_nsec(nsec), nsec)))
    else:
        rows = json.loads(args.input.read_text())
    findings = audit(rows, repos_root)
    print(format_report(findings, args.verdict))
    if args.markdown:
        args.markdown.write_text(format_markdown(findings))
    if args.stale_output:
        with args.stale_output.open("a") as out:
            out.write(f"stale={stale_count(findings)}\n")
    return 0  # a report, never a gate


if __name__ == "__main__":
    raise SystemExit(main())
