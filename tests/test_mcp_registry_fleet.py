"""The fleet publisher's allow-list, ref rules, and per-repo failure policy.

The workflow in .github/workflows/mcp-registry-fleet-publish.yml is the shell around
this module: cosign, the pinned mcp-publisher, and the one login step that can see
MCP_PRIVATE_KEY. These tests pin the policy that shell must not drift from, including
"one duplicate does not skip the other repos".
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_listing
import doctrine_lint
import mcp_registry_fleet as fleet


def _load_check_workflows():
    """Load the checker by path. CI runs `pytest`, which does not put the repo root
    on sys.path, so `import docs.model` fails at collection."""
    path = REPO_ROOT / "docs" / "model" / "check_workflows.py"
    spec = importlib.util.spec_from_file_location("check_workflows", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_workflows = _load_check_workflows()

EXPECTED_FLEET = (
    "beesknees-mcp",
    "ChartRemotely-mcp",
    "cypher-mcp",
    "dpyc-oracle",
    "excalibur-mcp",
    "fielddata-mcp",
    "foliosteward-mcp",
    "goodearth-mcp",
    "HomeData-mcp",
    "optionality-mcp",
    "performantrelay-mcp",
    "roastify-mcp",
    "schwab-mcp",
    "taskbooth-mcp",
    "taxsort-mcp",
    "thebrain-mcp",
    "tollbooth-authority",
    "tollbooth-authority-newengland",
    "tollbooth-authority-northamerica",
    "tollbooth-oauth2-collector",
    "tollbooth-purser",
    "tollbooth-sample",
    "tollbooth-shortlinks",
)

WORKFLOW = REPO_ROOT / ".github/workflows/mcp-registry-fleet-publish.yml"
OLD_WORKFLOW = REPO_ROOT / ".github/workflows/mcp-registry-publish.yml"


def _listing(root: Path, *, name: str, version: str = "0.1.0", description: str | None = None) -> None:
    server = {
        "name": name,
        "description": description or "Weather stats — a Tollbooth DPYC™ Operator",
        "websiteUrl": "https://cafe.tollbooth-dpyc.com/products/tollbooth-sample",
        "version": version,
    }
    (root / "server.json").write_text(json.dumps(server), encoding="utf-8")
    (root / "glama.json").write_text(json.dumps({"maintainers": ["lonniev"]}), encoding="utf-8")
    (root / "README.md").write_text(f"# Sample\n\n{check_listing.FAMILY_MARKER}\n", encoding="utf-8")


class _Fake:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.names: dict[str, str] = {}
        self.versions: dict[str, str] = {}
        self.descriptions: dict[str, str] = {}
        self.publish_rc: dict[str, int] = {}
        self.publish_out: dict[str, str] = {}

    def fetch(self, repo: str, branch: str | None, dest: Path) -> None:
        self.calls.append(("fetch", repo, branch))
        dest.mkdir(parents=True)
        _listing(
            dest,
            name=self.names.get(repo, f"com.tollbooth-dpyc/{repo}"),
            version=self.versions.get(repo, "0.1.0"),
            description=self.descriptions.get(repo),
        )

    def topics_csv(self, repo: str) -> str:
        self.calls.append(("topics", repo))
        return "dpyc,tollbooth,mcp"

    def validate(self, root: Path) -> tuple[int, str]:
        version = json.loads((root / "server.json").read_text(encoding="utf-8"))["version"]
        self.calls.append(("validate", root.name, version))
        return 0, "valid"

    def publish(self, root: Path) -> tuple[int, str]:
        self.calls.append(("publish", root.name))
        return self.publish_rc.get(root.name, 0), self.publish_out.get(root.name, "ok")


def _run(tmp_path: Path, repos: list[str], fake: _Fake, **kwargs) -> list[fleet.Outcome]:
    return fleet.publish_fleet(
        repos,
        branch=kwargs.get("branch", ""),
        sync_version=kwargs.get("sync_version", ""),
        dry_run=kwargs.get("dry_run", False),
        workspace=fake,
        work=tmp_path,
    )


def test_allow_list_is_the_registry_repos():
    assert fleet.FLEET == EXPECTED_FLEET
    assert len(fleet.FLEET) == 23
    assert len(set(fleet.FLEET)) == 23
    assert fleet.FLEET == tuple(sorted(fleet.FLEET, key=str.casefold))


def test_all_selects_the_fleet_in_order():
    assert fleet.select_repos("all") == EXPECTED_FLEET
    assert fleet.select_repos("  all  ") == EXPECTED_FLEET


def test_subset_keeps_caller_order_and_accepts_an_owner_prefix():
    assert fleet.select_repos(" goodearth-mcp, lonniev/beesknees-mcp ") == (
        "goodearth-mcp",
        "beesknees-mcp",
    )


@pytest.mark.parametrize(
    ("spec", "match"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("not-a-server", "allow-list"),
        ("beesknees-mcp,not-a-server", "not-a-server"),
        ("chartremotely-mcp", "allow-list"),
        ("homedata-mcp", "allow-list"),
        ("all,beesknees-mcp", "cannot be combined"),
        ("beesknees-mcp,beesknees-mcp", "duplicate"),
        ("../beesknees-mcp", "allow-list"),
        ("beesknees-mcp/", "allow-list"),
    ],
)
def test_select_rejects(spec, match):
    with pytest.raises(ValueError, match=match):
        fleet.select_repos(spec)


@pytest.mark.parametrize(
    ("ref", "branch", "version"),
    [
        ("", "", ""),
        ("main", "main", ""),
        ("refs/heads/main", "main", ""),
        ("v0.4.9", "v0.4.9", "0.4.9"),
        ("refs/tags/v0.4.9", "v0.4.9", "0.4.9"),
        ("v1.2.3-rc.1", "v1.2.3-rc.1", "1.2.3-rc.1"),
        ("refs/heads/v1.2.3", "v1.2.3", ""),
        ("feature/add-x", "feature/add-x", ""),
    ],
)
def test_ref_checkout_and_version_sync(ref, branch, version):
    assert fleet.checkout_branch(ref) == branch
    assert fleet.version_from_ref(ref) == version


@pytest.mark.parametrize("ref", ["v0.4.9;touch /tmp/x", "-main", "refs/pull/1/head", "a..b", "ma\nin"])
def test_ref_injection_is_rejected(ref):
    with pytest.raises(ValueError):
        fleet.checkout_branch(ref)


def test_manual_plan_dry_run_and_tag():
    plan = fleet.build_plan(
        event_name="workflow_dispatch",
        input_repos="tollbooth-sample",
        input_ref="v1.2.3",
        input_dry_run="true",
        dispatch_repo="",
        dispatch_ref="",
    )
    assert plan.repos == ("tollbooth-sample",)
    assert plan.dry_run is True
    assert plan.version == "1.2.3"
    assert plan.branch == "v1.2.3"


def test_dispatch_plan_publishes_one_repo_and_reads_refs_tags():
    plan = fleet.build_plan(
        event_name="repository_dispatch",
        input_repos="all",
        input_ref="",
        input_dry_run="true",
        dispatch_repo="lonniev/goodearth-mcp",
        dispatch_ref="refs/tags/v0.4.9",
    )
    assert plan.repos == ("goodearth-mcp",)
    assert plan.dry_run is False
    assert plan.version == "0.4.9"
    assert plan.branch == "v0.4.9"


@pytest.mark.parametrize(
    "repo",
    ["foliosteward-mcp", "HomeData-mcp", "performantrelay-mcp"],
)
def test_new_fleet_names_plan_on_manual_dispatch(repo):
    plan = fleet.build_plan(
        event_name="workflow_dispatch",
        input_repos=repo,
        input_ref="v0.1.0",
        input_dry_run="false",
        dispatch_repo="",
        dispatch_ref="",
    )
    assert plan.repos == (repo,)
    assert plan.dry_run is False
    assert plan.version == "0.1.0"
    assert plan.branch == "v0.1.0"


def test_dispatch_from_homedata_mcp_plans_the_cased_repo_name():
    plan = fleet.build_plan(
        event_name="repository_dispatch",
        input_repos="all",
        input_ref="",
        input_dry_run="true",
        dispatch_repo="lonniev/HomeData-mcp",
        dispatch_ref="refs/tags/v0.1.0",
    )
    assert plan.repos == ("HomeData-mcp",)
    assert plan.dry_run is False
    assert plan.version == "0.1.0"
    assert plan.branch == "v0.1.0"


def test_dispatch_without_a_repo_fails():
    with pytest.raises(ValueError, match="empty"):
        fleet.build_plan(
            event_name="repository_dispatch",
            input_repos="all",
            input_ref="",
            input_dry_run="",
            dispatch_repo="",
            dispatch_ref="",
        )


def test_unknown_event_fails():
    with pytest.raises(ValueError, match="unexpected event"):
        fleet.build_plan(
            event_name="push",
            input_repos="all",
            input_ref="",
            input_dry_run="",
            dispatch_repo="",
            dispatch_ref="",
        )


def test_namespace_problem_names_the_old_prefix_and_the_required_one():
    problem = fleet.namespace_problem("io.github.lonniev/beesknees")
    assert problem is not None
    assert "io.github.lonniev/beesknees" in problem
    assert "com.tollbooth-dpyc/" in problem
    assert fleet.namespace_problem("com.tollbooth-dpyc/beesknees-mcp") is None
    assert fleet.namespace_problem("com.tollbooth-dpyc/") is not None
    assert fleet.namespace_problem(None) is not None


@pytest.mark.parametrize(
    ("rc", "output", "status"),
    [
        (0, "", fleet.PUBLISHED),
        (0, "cannot publish duplicate version", fleet.PUBLISHED),
        (1, "Error: cannot publish duplicate version", fleet.ALREADY),
        (1, "version already exists", fleet.ALREADY),
        (1, "HTTP 400 duplicate version", fleet.ALREADY),
        (1, "schema: repository.url is required", fleet.FAILED),
        (2, "", fleet.FAILED),
    ],
)
def test_publish_outcome(rc, output, status):
    assert fleet.publish_outcome(rc, output) == status


def test_gate_syncs_version_only_when_the_listing_and_namespace_pass(tmp_path):
    _listing(tmp_path, name="com.tollbooth-dpyc/tollbooth-sample", version="0.1.0")
    assert fleet.apply_gate(tmp_path, "dpyc,tollbooth,mcp", "9.9.9") == []
    written = json.loads((tmp_path / "server.json").read_text(encoding="utf-8"))
    assert written["version"] == "9.9.9"
    assert written["name"] == "com.tollbooth-dpyc/tollbooth-sample"


def test_gate_does_not_rewrite_a_rejected_namespace(tmp_path):
    _listing(tmp_path, name="io.github.lonniev/tollbooth-sample", version="0.1.0")
    problems = fleet.apply_gate(tmp_path, "dpyc,tollbooth,mcp", "9.9.9")
    assert any("io.github.lonniev/tollbooth-sample" in p for p in problems)
    written = json.loads((tmp_path / "server.json").read_text(encoding="utf-8"))
    assert written["version"] == "0.1.0"


def test_one_duplicate_does_not_stop_the_rest(tmp_path):
    fake = _Fake()
    fake.publish_rc = {"beesknees-mcp": 1, "cypher-mcp": 1}
    fake.publish_out = {
        "beesknees-mcp": "cannot publish duplicate version",
        "cypher-mcp": "schema error: boom",
    }
    repos = ["beesknees-mcp", "goodearth-mcp", "cypher-mcp"]
    outcomes = _run(tmp_path, repos, fake)
    assert [o.status for o in outcomes] == [fleet.ALREADY, fleet.PUBLISHED, fleet.FAILED]
    assert [c for c in fake.calls if c[0] == "publish"] == [
        ("publish", "beesknees-mcp"),
        ("publish", "goodearth-mcp"),
        ("publish", "cypher-mcp"),
    ]
    assert fleet.exit_code(outcomes) == 1


def test_already_published_alone_is_success(tmp_path):
    fake = _Fake()
    fake.publish_rc = {"tollbooth-sample": 1}
    fake.publish_out = {"tollbooth-sample": "version already exists"}
    outcomes = _run(tmp_path, ["tollbooth-sample"], fake)
    assert outcomes[0].status == fleet.ALREADY
    assert fleet.exit_code(outcomes) == 0


def test_dry_run_validates_and_does_not_publish(tmp_path):
    fake = _Fake()
    outcomes = _run(tmp_path, ["tollbooth-sample", "goodearth-mcp"], fake, dry_run=True)
    assert [o.status for o in outcomes] == [fleet.DRY, fleet.DRY]
    assert not any(c[0] == "publish" for c in fake.calls)
    assert [c for c in fake.calls if c[0] == "validate"] == [
        ("validate", "tollbooth-sample", "0.1.0"),
        ("validate", "goodearth-mcp", "0.1.0"),
    ]
    assert fleet.exit_code(outcomes) == 0


def test_tag_version_is_what_validate_sees(tmp_path):
    fake = _Fake()
    fake.versions = {"tollbooth-sample": "0.1.0"}
    _run(tmp_path, ["tollbooth-sample"], fake, sync_version="0.4.9", branch="v0.4.9")
    assert ("fetch", "tollbooth-sample", "v0.4.9") in fake.calls
    assert ("validate", "tollbooth-sample", "0.4.9") in fake.calls


def test_bad_namespace_skips_publish_and_the_next_repo_still_runs(tmp_path):
    fake = _Fake()
    fake.names = {"beesknees-mcp": "io.github.lonniev/beesknees"}
    outcomes = _run(tmp_path, ["beesknees-mcp", "goodearth-mcp"], fake)
    assert outcomes[0].status == fleet.FAILED
    assert "io.github.lonniev/beesknees" in outcomes[0].detail
    assert outcomes[1].status == fleet.PUBLISHED
    assert ("publish", "beesknees-mcp") not in fake.calls
    assert ("publish", "goodearth-mcp") in fake.calls


def test_listing_failure_skips_publish(tmp_path):
    fake = _Fake()
    fake.descriptions = {"tollbooth-sample": "no family phrase here"}
    outcomes = _run(tmp_path, ["tollbooth-sample"], fake)
    assert outcomes[0].status == fleet.FAILED
    assert "Tollbooth DPYC" in outcomes[0].detail
    assert not any(c[0] == "publish" for c in fake.calls)


def test_checkout_failure_is_recorded_and_the_next_repo_runs(tmp_path):
    class _BrokenFetch(_Fake):
        def fetch(self, repo, branch, dest):
            self.calls.append(("fetch", repo, branch))
            if repo == "beesknees-mcp":
                raise RuntimeError("git clone failed")
            super().fetch(repo, branch, dest)

    fake = _BrokenFetch()
    outcomes = _run(tmp_path, ["beesknees-mcp", "goodearth-mcp"], fake)
    assert outcomes[0].status == fleet.FAILED
    assert "git clone failed" in outcomes[0].detail
    assert outcomes[1].status == fleet.PUBLISHED


def test_outside_the_allow_list_publishes_nothing(tmp_path):
    fake = _Fake()
    with pytest.raises(ValueError, match="allow-list"):
        _run(tmp_path, ["beesknees-mcp", "not-a-server"], fake)
    assert fake.calls == []


def test_child_env_drops_the_registry_key(monkeypatch):
    monkeypatch.setenv("MCP_PRIVATE_KEY", "do-not-leak")
    env = fleet._child_env()
    assert "MCP_PRIVATE_KEY" not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_summary_names_every_repo_and_only_failures(tmp_path, monkeypatch):
    fake = _Fake()
    fake.publish_rc = {"beesknees-mcp": 1}
    fake.publish_out = {"beesknees-mcp": "cannot publish duplicate version"}
    outcomes = _run(tmp_path, ["beesknees-mcp", "goodearth-mcp"], fake)
    text = fleet.render_summary(outcomes, dry_run=False, ref="v0.4.9")
    assert "`beesknees-mcp`" in text
    assert "`goodearth-mcp`" in text
    assert "already-published" in text
    assert "Failed:" not in text
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert fleet.emit_outcomes(outcomes, dry_run=False, ref="v0.4.9") == 0
    assert "beesknees-mcp" in summary.read_text(encoding="utf-8")


def test_plan_cli_writes_github_output(tmp_path, monkeypatch):
    out = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("INPUT_REPOS", "tollbooth-sample")
    monkeypatch.setenv("INPUT_REF", "refs/tags/v1.2.3")
    monkeypatch.setenv("INPUT_DRY_RUN", "false")
    monkeypatch.delenv("DISPATCH_REPO", raising=False)
    monkeypatch.delenv("DISPATCH_REF", raising=False)
    assert fleet.main(["mcp_registry_fleet.py", "plan"]) == 0
    text = out.read_text(encoding="utf-8")
    assert "tollbooth-sample\n__FLEET_REPOS__" in text
    assert "version=1.2.3\n" in text
    assert "branch=v1.2.3\n" in text
    assert "dry_run=false\n" in text
    assert "ref=refs/tags/v1.2.3\n" in text


def test_publish_cli_rejects_an_unknown_repo_without_a_binary_run(tmp_path, monkeypatch):
    binary = tmp_path / "mcp-publisher"
    binary.write_text("nope", encoding="utf-8")
    monkeypatch.setenv("REPOS", "not-a-server\n")
    monkeypatch.setenv("PUBLISHER", str(binary))
    monkeypatch.setenv("OWNER", "lonniev")
    monkeypatch.setenv("DRY_RUN", "true")
    assert fleet.main(["mcp_registry_fleet.py", "publish-fleet"]) == 1


def test_publish_cli_refuses_a_missing_publisher(tmp_path, monkeypatch):
    monkeypatch.setenv("REPOS", "tollbooth-sample\n")
    monkeypatch.setenv("PUBLISHER", str(tmp_path / "missing"))
    monkeypatch.setenv("OWNER", "lonniev")
    assert fleet.main(["mcp_registry_fleet.py", "publish-fleet"]) == 1


def _workflow_code(text: str) -> list[str]:
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


def test_workflow_pins_cosign_and_never_prints_the_key():
    text = WORKFLOW.read_text(encoding="utf-8")
    code = _workflow_code(text)
    joined = "\n".join(code)
    assert f"MCP_PUBLISHER_VERSION: {fleet.MCP_PUBLISHER_VERSION}" in text
    assert fleet.MCP_PUBLISHER_VERSION == "v1.8.34"
    pin = re.search(r"sigstore/cosign-installer@([0-9a-f]{40})\b", joined)
    assert pin, "mcp-registry-fleet-publish.yml must pin sigstore/cosign-installer to a commit SHA"
    assert pin.group(1) == fleet.COSIGN_INSTALLER_SHA
    assert "cosign verify-blob" in joined
    assert "--bundle" in joined
    assert fleet.PUBLISHER_CERTIFICATE_IDENTITY.endswith(fleet.MCP_PUBLISHER_VERSION)
    assert (
        "https://github.com/modelcontextprotocol/registry/.github/workflows/"
        "release.yml@refs/tags/${MCP_PUBLISHER_VERSION}"
    ) in joined
    assert f'--certificate-oidc-issuer "{fleet.PUBLISHER_OIDC_ISSUER}"' in joined
    assert "login dns --domain tollbooth-dpyc.com" in joined
    assert "secrets.MCP_PRIVATE_KEY" in joined
    assert "--private-key" not in joined
    assert "mcp_registry_fleet.py plan" in joined
    assert "mcp_registry_fleet.py publish-fleet" in joined
    assert "workflow_dispatch" in text
    assert "repository_dispatch" in text
    assert "mcp-registry-publish" in text
    assert 'default: "all"' in text
    for line in code:
        if "echo" in line:
            assert "$MCP_PRIVATE_KEY" not in line
            assert "${MCP_PRIVATE_KEY" not in line


def test_workflow_graph_and_doctrine_accept_the_new_file():
    assert check_workflows.violations(WORKFLOW) == []
    text = WORKFLOW.read_text(encoding="utf-8")
    assert doctrine_lint.lint_workflow(text) == []
    assert doctrine_lint.lint_ci_workflow(text) == []


def test_old_publisher_stays_oidc_and_points_at_the_fleet_workflow():
    text = OLD_WORKFLOW.read_text(encoding="utf-8")
    assert "mcp-registry-fleet-publish.yml" in text
    assert "DEPRECATED" in text
    assert "login github-oidc" in text
    assert "./mcp-publisher publish" in text
    assert "workflow_call" in text
