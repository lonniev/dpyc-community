"""Tests for the Symbol anchor audit.

Every test here pins a mistake the audit actually made while being written against the live
graph, because each one produced a plausible-looking report that was wrong:

  * a leaf-only search passed `PrefectClosureExecutor.submit` on a different class's `submit`
  * requiring the capitalised parent then reported the LIVE `PatronFundingStatus` as deleted,
    because its parent is the file name, not a type
  * a malformed-name verdict short-circuited the anchor check, so before the migration —
    when nothing conforms — the audit checked no anchors at all
  * duplicate Service nodes double every row from `symbols_in_service`, inflating counts for
    exactly the repos that are doubled
  * run against the live graph (1166 symbols) it reported 22 STALE anchors that were all live:
    default exports, module-level names, a `__version__` anchored to pyproject.toml, Swift
    module-qualified types and an argument-label method. Each is pinned below WITH the
    stale twin that must still be caught, because an audit that stops reporting is as broken
    as one that reports wrongly

Run: pytest tests/test_symbol_audit.py
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from symbol_audit import (
    Finding,
    _parent_and_leaf,
    audit,
    audit_row,
    collect_rows,
    format_markdown,
    format_report,
    main,
    service_names,
    stale_count,
    strip_repo_prefix,
    symbol_present,
)
from symbol_index import _service_rows

PY = "python"
TS = "typescript"
SWIFT = "swift"


# --- fqn decomposition -------------------------------------------------------

def test_strip_repo_prefix_only_strips_a_real_repo_slug():
    assert strip_repo_prefix("tollbooth-dpyc:tollbooth.runtime.f") == "tollbooth.runtime.f"
    # Rust's '::' is not a repo prefix, nor is a line-numbered path
    assert strip_repo_prefix("dpyc_crypto::schnorr::verify") == "dpyc_crypto::schnorr::verify"
    assert strip_repo_prefix("server.py:42") == "server.py:42"
    # pre-migration bare names pass through untouched
    assert strip_repo_prefix("tollbooth.runtime.f") == "tollbooth.runtime.f"


def test_parent_is_returned_only_when_it_looks_like_a_type():
    assert _parent_and_leaf("repo:mod.Klass.method") == ("Klass", "method")
    assert _parent_and_leaf("repo:mod.submodule.func") == (None, "func")
    # Swift labels are part of the name, not path structure
    assert _parent_and_leaf("repo:App.Svc.notify(npub:dm:)") == ("Svc", "notify")


# --- symbol presence ---------------------------------------------------------

def test_a_surviving_file_does_not_prove_a_surviving_symbol():
    """The half a path-existence check misses — and the reason this audit reads the file."""
    text = "class JobExecutor:\n    def submit(self): ...\n"
    ok, _ = symbol_present(text, "repo:mod.JobExecutor.submit", PY)
    assert ok
    # the class is gone; only a leaf search would wrongly pass on the other `submit`
    gone, missing = symbol_present(text, "repo:mod.PrefectClosureExecutor.submit", PY)
    assert not gone and missing == "type PrefectClosureExecutor"


def test_parent_matching_the_file_stem_is_a_path_segment_not_a_type():
    """`FundingStatusPanels.PatronFundingStatus` — the parent is the FILE. A live export
    must not be reported as deleted."""
    text = "export function PatronFundingStatus() {}\n"
    fqn = "repo:frontend.src.components.FundingStatusPanels.PatronFundingStatus"
    parts = ("frontend", "src", "components", "FundingStatusPanels")
    assert symbol_present(text, fqn, TS, file_parts=parts) == (True, "")
    # without that hint the heuristic produces the false positive this guards against
    assert symbol_present(text, fqn, TS)[0] is False


def test_unknown_language_never_claims_a_deletion():
    assert symbol_present("", "repo:a.b", "cobol") == (True, "")
    assert symbol_present("", "repo:a.b", None) == (True, "")


def test_missing_leaf_is_reported(tmp_path):
    assert symbol_present("def other(): ...", "repo:mod.gone", PY) == (False, "gone")


# --- row verdicts ------------------------------------------------------------

def _row(fqn, file, repo="r", lang=PY):
    return {"fqn": fqn, "file": file, "repo": repo, "lang": lang}


def test_verdicts_over_a_real_tree(tmp_path):
    repo = tmp_path / "r"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def alive(): ...\n")
    assert audit_row(_row("r:src.m.alive", "src/m.py"), tmp_path).verdict == "ok"
    assert audit_row(_row("r:src.m.dead", "src/m.py"), tmp_path).verdict == "symbol_gone"
    assert audit_row(_row("r:src.g.x", "src/gone.py"), tmp_path).verdict == "file_gone"
    assert audit_row(_row("r:src.m.alive", None), tmp_path).verdict == "unanchored"
    assert audit_row(_row("nope:a.b", "src/m.py", repo="nope"), tmp_path).verdict == "no_repo"


def test_naming_is_an_independent_axis_and_never_short_circuits_the_anchor(tmp_path):
    """Before the migration NOTHING conforms — an audit that answered 'malformed' and
    checked no anchors would be useless exactly when it is most needed."""
    repo = tmp_path / "r"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "m.py").write_text("def alive(): ...\n")
    bare = audit_row(_row("src.m.alive", "src/m.py"), tmp_path)   # no <repo>: prefix
    assert bare.conforms is False and bare.naming            # naming is reported
    assert bare.verdict == "ok"                              # ...and the anchor still judged
    stale = audit_row(_row("src.m.dead", "src/m.py"), tmp_path)
    assert stale.conforms is False and stale.verdict == "symbol_gone"


def test_naming_reason_is_a_class_so_the_report_can_count_it(tmp_path):
    a = audit_row(_row("one.two", None), tmp_path)
    b = audit_row(_row("three.four", None), tmp_path)
    # the quoted fqn is stripped, so two different bad names share one reason
    assert a.naming == b.naming and "'" not in a.naming


# --- the 22 false positives, each with the real drift it must not hide -------

def _tree(tmp_path, files, repo="r"):
    for rel, text in files.items():
        path = tmp_path / repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def test_default_export_is_present_when_the_module_has_one(tmp_path):
    root = _tree(tmp_path, {"web/Hero.tsx": "export default function Hero() {}\n",
                            "web/Old.tsx": "export function Old() {}\n"})
    row = _row("r:web/Hero#default", "web/Hero.tsx", lang=TS)
    assert audit_row(row, root).verdict == "ok"
    # the stale twin: the default export was removed, a named export remains
    gone = audit_row(_row("r:web/Old#default", "web/Old.tsx", lang=TS), root)
    assert gone.verdict == "symbol_gone" and gone.detail == "missing: default"


def test_default_export_spelled_as_a_re_export_is_present(tmp_path):
    root = _tree(tmp_path, {"web/Page.ts": "const Page = 1\nexport { Page as default }\n"})
    assert audit_row(_row("r:web/Page#default", "web/Page.ts", lang=TS), root).verdict == "ok"


def test_a_symbol_named_default_in_python_is_not_a_default_export(tmp_path):
    """`export default` is TypeScript's; it must not vouch for a Python `default`."""
    assert symbol_present("export default 1\n", "r:mod.default", PY) == (False, "default")


def test_a_module_level_symbol_needs_only_its_file(tmp_path):
    root = _tree(tmp_path, {"tests/test_deploy_smoke.py": "def test_a(): ...\n",
                            "src/pkg/server.py": "x = 1\n"})
    assert audit_row(_row("r:tests.test_deploy_smoke", "tests/test_deploy_smoke.py"),
                     root).verdict == "ok"
    assert audit_row(_row("r:pkg.server", "src/pkg/server.py"), root).verdict == "ok"
    assert audit_row(_row("server", "src/pkg/server.py"), root).verdict == "ok"
    # ...but the file is still the claim: moved away, the module is reported gone
    assert audit_row(_row("r:tests.test_deploy_smoke", "tests/moved.py"),
                     root).verdict == "file_gone"


def test_a_module_docstring_symbol_needs_only_its_file(tmp_path):
    root = _tree(tmp_path, {"src/pkg/util.py": "VALUE = 1\n"})
    assert audit_row(_row("r:pkg.util.__doc__", "src/pkg/util.py"), root).verdict == "ok"


def test_a_symbol_inside_a_module_is_still_looked_for(tmp_path):
    """The module-level pass must not turn every symbol in `server.py` into a free pass."""
    root = _tree(tmp_path, {"src/pkg/server.py": "def live(): ...\n"})
    assert audit_row(_row("r:pkg.server.live", "src/pkg/server.py"), root).verdict == "ok"
    gone = audit_row(_row("r:pkg.server.dead", "src/pkg/server.py"), root)
    assert gone.verdict == "symbol_gone" and gone.detail == "missing: dead"


def test_an_anchor_on_a_data_file_is_not_code_rather_than_stale(tmp_path):
    """`__version__` is resolved from package metadata and anchored to pyproject.toml; the
    extensionless `.deploy-trigger` is a marker. Neither has a definition to find."""
    root = _tree(tmp_path, {"pyproject.toml": '[project]\nversion = "1"\n',
                            ".deploy-trigger": "x\n"})
    assert audit_row(_row("r:pkg.__version__", "pyproject.toml"), root).verdict == "not_code"
    assert audit_row(_row("r:.deploy-trigger", ".deploy-trigger"), root).verdict == "not_code"
    # a data file that is GONE is still stale: only the symbol search is skipped
    assert audit_row(_row("r:pkg.__version__", "gone.toml"), root).verdict == "file_gone"


def test_a_version_removed_from_its_python_module_is_stale(tmp_path):
    """The stale twin of the pyproject case: anchored to real source, the symbol is checked."""
    root = _tree(tmp_path, {"src/pkg/__init__.py": '__version__ = "1"\n',
                            "src/other/__init__.py": "VALUE = 1\n"})
    assert audit_row(_row("r:pkg.__version__", "src/pkg/__init__.py"), root).verdict == "ok"
    gone = audit_row(_row("r:other.__version__", "src/other/__init__.py"), root)
    assert gone.verdict == "symbol_gone"


SWIFT_FILE = (
    "final class OpenRouterService {\n"
    "    func send() {}\n"
    "}\n"
    "class AppDelegate: NSObject {\n"
    "    func application(\n"
    "        _ application: UIApplication,\n"
    "        didReceiveRemoteNotification userInfo: [AnyHashable: Any],\n"
    "        fetchCompletionHandler completionHandler: @escaping (Int) -> Void\n"
    "    ) {\n"
    "        let x = 1\n"
    "    }\n"
    "}\n"
)


def test_swift_module_qualified_names_judge_the_type_not_the_module(tmp_path):
    root = _tree(tmp_path, {"PricingStudio/Services/OpenRouterService.swift": SWIFT_FILE})
    file = "PricingStudio/Services/OpenRouterService.swift"
    # `PricingStudio` is the module (the target's directory) — declared nowhere in source
    assert audit_row(_row("PricingStudio.OpenRouterService", file, lang=SWIFT),
                     root).verdict == "ok"
    assert audit_row(_row("r:PricingStudio.OpenRouterService.send", file, lang=SWIFT),
                     root).verdict == "ok"
    # the stale twins: the type is gone though the module name still matches the path...
    gone = audit_row(_row("PricingStudio.RemovedService", file, lang=SWIFT), root)
    assert gone.verdict == "symbol_gone" and gone.detail == "missing: RemovedService"
    # ...and a method of a type that is gone is not rescued by the module rule
    nested = audit_row(_row("PricingStudio.RemovedService.send", file, lang=SWIFT), root)
    assert nested.verdict == "symbol_gone" and nested.detail == "missing: type RemovedService"


def test_swift_argument_label_counts_as_the_methods_name(tmp_path):
    file = "PricingStudio/PricingStudioApp.swift"
    root = _tree(tmp_path, {file: SWIFT_FILE})
    live = _row("r:PricingStudio.AppDelegate.didReceiveRemoteNotification", file, lang=SWIFT)
    assert audit_row(live, root).verdict == "ok"
    # the stale twin: the label is gone from the declaration, only `application` is left
    root = _tree(tmp_path, {file: SWIFT_FILE.replace("didReceiveRemoteNotification", "didGetPush")})
    assert audit_row(live, root).verdict == "symbol_gone"


def test_a_swift_label_is_only_a_name_inside_a_func_declaration(tmp_path):
    """The label pattern must not match a mention in a comment or a call site."""
    text = ("class AppDelegate {\n"
            "    // wired into didReceiveRemoteNotification: by the system\n"
            "    func other() { handler(didReceiveRemoteNotification: 1) }\n"
            "}\n")
    assert symbol_present(text, "r:A.AppDelegate.didReceiveRemoteNotification", SWIFT) == (
        False, "didReceiveRemoteNotification")


def test_a_retired_symbol_is_not_reported_again(tmp_path):
    root = _tree(tmp_path, {"src/m.py": "def alive(): ...\n"})
    retired = {**_row("r:src.m.dead", "src/m.py"), "status": "obsolete"}
    gone_file = {**_row("r:src.m.moved", "src/old.py"), "status": "obsolete"}
    assert audit_row(retired, root).verdict == "obsolete"
    assert audit_row(gone_file, root).verdict == "obsolete"     # even with its file gone
    # the same stale anchor, not retired, is still reported — retiring is the only way out
    assert audit_row(_row("r:src.m.dead", "src/m.py"), root).verdict == "symbol_gone"
    # a status that is not 'obsolete' (None from the graph) does not skip anything
    assert audit_row({**_row("r:src.m.dead", "src/m.py"), "status": None},
                     root).verdict == "symbol_gone"


def test_report_counts_retired_and_data_anchors_but_lists_only_what_needs_action():
    findings = [
        Finding("r:a.gone", "r", "a.py", "symbol_gone", "missing: gone"),
        Finding("r:b.ok", "r", "b.py", "ok"),
        Finding("r:c.old", "r", "c.py", "obsolete", "retired by a human; not judged"),
        Finding("r:d.__version__", "r", "pyproject.toml", "not_code", "anchored to pyproject.toml"),
    ]
    out = format_report(findings)
    assert "obsolete     1" in out and "not_code     1" in out
    assert "STALE 1/2" in out                      # neither obsolete nor not_code is judged
    assert "[symbol_gone] r: r:a.gone" in out
    assert "r:c.old" not in out                    # retired: no action left to take
    assert "r:d.__version__" in out                # visible, though not stale


def test_the_live_graph_audit_has_no_false_positives_and_keeps_the_real_drift(tmp_path):
    """The shape of the 22 live false positives together with 3 genuinely stale anchors."""
    root = _tree(tmp_path, {
        "frontend/Hero.tsx": "export default function Hero() {}\n",
        "tests/test_deploy_smoke.py": "def test_a(): ...\n",
        "pyproject.toml": "[project]\n",
        "PricingStudio/App.swift": SWIFT_FILE,
        "src/m.py": "def alive(): ...\n",
    })
    live = [
        _row("r:frontend/Hero#default", "frontend/Hero.tsx", lang=TS),
        _row("r:tests.test_deploy_smoke", "tests/test_deploy_smoke.py"),
        _row("r:pkg.__version__", "pyproject.toml"),
        _row("PricingStudio.OpenRouterService", "PricingStudio/App.swift", lang=SWIFT),
        _row("r:PricingStudio.AppDelegate.didReceiveRemoteNotification",
             "PricingStudio/App.swift", lang=SWIFT),
    ]
    stale = [
        _row("r:src.m.dead", "src/m.py"),                        # symbol removed
        _row("r:src.moved.alive", "src/moved.py"),               # file removed
        _row("r:frontend/Hero#default", "frontend/Old.tsx", lang=TS),  # file removed
    ]
    assert stale_count(audit(live, root)) == 0
    assert stale_count(audit(live + stale, root)) == 3


# --- the live graph read -----------------------------------------------------

class _FakeGraph:
    """A client that answers the two read templates and records every tool it was asked for."""

    def __init__(self, symbols, retired):
        self.symbols, self.retired, self.calls = symbols, retired, []

    async def call_tool(self, name, params):
        self.calls.append((name, params["repo_name"]))
        if name.endswith("_symbols_in_service"):
            rows = self.symbols.get(params["repo_name"], [])
        elif name.endswith("_unused_or_obsolete_symbols"):
            rows = self.retired.get(params["repo_name"], [])
        else:
            raise AssertionError(f"the audit called {name}, which is not a read it needs")
        return {"success": True, "rows": rows}


class _Key:
    npub = "npub1x"


def test_collect_rows_marks_retired_symbols_and_never_writes():
    graph = _FakeGraph(
        symbols={"a-mcp": [{"symbol": "a-mcp:a.live", "file": "a.py", "lang": PY},
                           {"symbol": "a-mcp:a.dead", "file": "a.py", "lang": PY},
                           {"symbol": "a-mcp:a.idle", "file": "a.py", "lang": PY}],
                 "b-mcp": [{"symbol": "b-mcp:b.f", "file": "b.py", "lang": PY}]},
        retired={"a-mcp": [{"symbol": "a-mcp:a.dead", "status": "obsolete"},
                           # merely unused is an observation, NOT a retirement: still audited
                           {"symbol": "a-mcp:a.idle", "status": None, "usage": "unused"}]})
    rows = asyncio.run(collect_rows(graph, ["a-mcp", "b-mcp"], _Key()))
    by_fqn = {r["fqn"]: r for r in rows}
    assert by_fqn["a-mcp:a.dead"]["status"] == "obsolete"
    assert by_fqn["a-mcp:a.live"]["status"] is None
    assert by_fqn["a-mcp:a.idle"]["status"] is None
    assert by_fqn["b-mcp:b.f"] == {"fqn": "b-mcp:b.f", "file": "b.py", "lang": PY,
                                   "repo": "b-mcp", "status": None}
    assert {name for name, _ in graph.calls} == {"cypher_symbols_in_service",
                                                 "cypher_unused_or_obsolete_symbols"}


def test_a_failed_read_is_an_error_not_an_empty_service():
    class Failing:
        async def call_tool(self, name, params):
            return {"success": False, "error": "boom"}

    with pytest.raises(RuntimeError, match="symbols_in_service failed"):
        asyncio.run(_service_rows(Failing(), "symbols_in_service", "a-mcp", _Key()))


def test_service_names_are_the_checkouts_plus_the_registry(tmp_path):
    (tmp_path / "repos" / "checked-out-mcp").mkdir(parents=True)
    (tmp_path / "repos" / "stray-file").write_text("not a repo")
    operators = tmp_path / "operators"
    operators.mkdir()
    (operators / "npub1a.json").write_text(
        '{"npub": "npub1a", "role": "operator", "services": ['
        '{"name": "Task Booth", "repo": "taskbooth-mcp", "url": "u", "description": "d"},'
        '{"name": "checked-out-mcp", "url": "u", "description": "d"}]}')
    assert service_names(tmp_path / "repos", operators) == ["checked-out-mcp", "taskbooth-mcp"]


# --- command line ------------------------------------------------------------

def test_cli_writes_markdown_and_stale_count_and_still_exits_zero(tmp_path, monkeypatch, capsys):
    root = _tree(tmp_path, {"src/m.py": "def alive(): ...\n"})
    rows = tmp_path / "rows.json"
    rows.write_text('[{"fqn": "r:src.m.alive", "file": "src/m.py", "lang": "python", "repo": "r"},'
                    ' {"fqn": "r:src.m.dead", "file": "src/m.py", "lang": "python", "repo": "r"}]')
    md, out = tmp_path / "report.md", tmp_path / "github_output"
    out.write_text("earlier=1\n")
    monkeypatch.setattr(sys, "argv", ["symbol_audit.py", "--input", str(rows), "--repos-root",
                                      str(root), "--markdown", str(md), "--stale-output", str(out)])
    assert main() == 0                                  # a stale anchor is not a build break
    assert "STALE 1/2" in capsys.readouterr().out
    assert md.read_text().startswith("## Symbol anchor audit") and "r:src.m.dead" in md.read_text()
    assert out.read_text() == "earlier=1\nstale=1\n"   # appended, not overwritten


def test_markdown_states_that_nothing_was_written():
    assert "nothing was written to the graph" in format_markdown([]).lower()


def test_graph_mode_without_a_key_stops_before_reading(tmp_path, monkeypatch):
    monkeypatch.delenv("JOURNEYMAN_NSEC", raising=False)
    monkeypatch.setattr(sys, "argv", ["symbol_audit.py", "--graph", "--repos-root", str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2


# --- the workflow's rolling issue --------------------------------------------

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "intention-forward-map.yml"
TITLE = "Symbol anchor drift (rolling report)"


def _workflow_step(name):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["harvest"]["steps"]
    return next(s for s in steps if s.get("name") == name)


def _run_issue_step(tmp_path, stale, existing):
    """Run the rolling-issue step's REAL shell with a `gh` that answers from canned issues
    (through the real `jq`, so the step's own filter is what picks the issue) and records
    the commands it was given (needs `jq`, which every CI runner has). Returns the recorded
    `gh` command lines."""
    script = _workflow_step("Keep the rolling drift issue current")["run"]
    (tmp_path / "bin").mkdir()
    issues = tmp_path / "issues.json"
    issues.write_text(json.dumps(existing))
    log = tmp_path / "gh.log"
    gh = tmp_path / "bin" / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        'echo "$*" >> "$GH_LOG"\n'
        'if [ "$1 $2" = "issue list" ]; then\n'
        '  while [ "$1" != "--jq" ]; do shift; done\n'
        '  jq -r "$2" "$GH_ISSUES"\n'
        "fi\n")
    gh.chmod(0o755)
    (tmp_path / "audit-report.md").write_text("## report\n")
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "STALE": str(stale),
           "GH_LOG": str(log), "GH_ISSUES": str(issues)}
    subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, check=True)
    return [line for line in log.read_text().splitlines() if not line.startswith("issue list")]


def test_drift_with_no_issue_yet_opens_one(tmp_path):
    assert _run_issue_step(tmp_path, 3, []) == [
        f"issue create --title {TITLE} --body-file audit-report.md"]


def test_drift_updates_the_open_issue_in_place(tmp_path):
    existing = [{"number": 7, "state": "OPEN", "title": TITLE},
                {"number": 9, "state": "OPEN", "title": TITLE + " (unrelated look-alike)"}]
    assert _run_issue_step(tmp_path, 3, existing) == [
        "issue edit 7 --body-file audit-report.md"]


def test_returning_drift_reopens_the_closed_issue_instead_of_a_new_one(tmp_path):
    cmds = _run_issue_step(tmp_path, 2, [{"number": 7, "state": "CLOSED", "title": TITLE}])
    assert cmds == ["issue reopen 7 --comment Drift is back: 2 stale anchors.",
                    "issue edit 7 --body-file audit-report.md"]


def test_a_clean_sweep_closes_the_open_issue(tmp_path):
    cmds = _run_issue_step(tmp_path, 0, [{"number": 7, "state": "OPEN", "title": TITLE}])
    assert cmds == ["issue close 7 --comment Clean sweep: no stale anchors."]


def test_a_clean_sweep_with_nothing_open_does_nothing(tmp_path):
    assert _run_issue_step(tmp_path, 0, []) == []


def test_a_clean_sweep_leaves_an_already_closed_issue_alone(tmp_path):
    assert _run_issue_step(tmp_path, 0, [{"number": 7, "state": "CLOSED", "title": TITLE}]) == []


def test_the_audit_step_lays_out_the_checkouts_the_audit_reads(tmp_path):
    """The step's REAL shell, with a stand-in `python` that records how it is called: the
    SDKs resolve to their release-tag checkouts (not the fleet's default-branch copies),
    every other fleet repo and this one are there too, and the report reaches the summary."""
    script = _workflow_step("Audit the graph's symbol anchors")["run"]
    for rel in ("fleet/a-mcp", "fleet/tollbooth-dpyc", "tollbooth-dpyc", "tollbooth-web"):
        (tmp_path / rel).mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    python = tmp_path / "bin" / "python"
    python.write_text('#!/bin/bash\necho "$*" > args.txt\necho "## the report" > audit-report.md\n')
    python.chmod(0o755)
    summary = tmp_path / "summary.md"
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
           "GITHUB_OUTPUT": str(tmp_path / "output"), "GITHUB_STEP_SUMMARY": str(summary)}
    subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, check=True)

    repos = tmp_path / "audit-repos"
    assert sorted(p.name for p in repos.iterdir()) == [
        "a-mcp", "dpyc-community", "tollbooth-dpyc", "tollbooth-web"]
    assert (repos / "tollbooth-dpyc").resolve() == (tmp_path / "tollbooth-dpyc").resolve()
    assert (repos / "a-mcp").resolve() == (tmp_path / "fleet" / "a-mcp").resolve()
    assert (repos / "dpyc-community").resolve() == tmp_path.resolve()
    args = (tmp_path / "args.txt").read_text().split()
    assert args[:3] == ["scripts/symbol_audit.py", "--graph", "--repos-root"]
    assert "--stale-output" in args and str(tmp_path / "output") in args
    assert summary.read_text() == "## the report\n"


def test_the_audit_step_is_read_only_and_leaves_the_sweep_alone():
    """No write tool, no operator key, and the same advisory/full-sweep gating as its
    neighbours; the Journeyman secret is still the job's one identity."""
    text = WORKFLOW.read_text()
    audit = _workflow_step("Audit the graph's symbol anchors")
    assert "symbol_audit.py --graph" in audit["run"]
    assert "OPERATOR_NSEC" not in json.dumps(yaml.safe_load(text)["jobs"])  # not just a comment
    assert audit["if"].count("inputs.service == ''") == 1       # a full sweep only
    assert audit["continue-on-error"] == "${{ inputs.advisory || false }}"
    assert yaml.safe_load(text)["jobs"]["harvest"]["env"] == {
        "JOURNEYMAN_NSEC": "${{ secrets.JOURNEYMAN_NSEC }}"}


# --- aggregate ---------------------------------------------------------------

def test_duplicate_rows_are_collapsed(tmp_path):
    """Duplicate Service nodes make symbols_in_service return every row twice."""
    rows = [_row("r:a.b", None)] * 3 + [_row("r:c.d", None)]
    assert len(audit(rows, tmp_path)) == 2


def test_report_names_the_half_a_path_check_would_miss():
    findings = [
        Finding("r:a.gone", "r", "a.py", "symbol_gone", "missing: gone", True, ""),
        Finding("r:b.ok", "r", "b.py", "ok", "", True, ""),
    ]
    out = format_report(findings)
    assert "STALE 1/2" in out
    assert "path-only check would miss" in out


def test_report_is_never_a_gate():
    """A stale anchor is a fact to act on, not a build break."""
    import symbol_audit
    src = (REPO_ROOT / "scripts" / "symbol_audit.py").read_text()
    assert "return 0  # a report, never a gate" in src
    assert not hasattr(symbol_audit, "SystemExit_on_findings")
