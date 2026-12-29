"""Plan and publish the Tollbooth DPYC fleet to the Official MCP Registry.

The registry key (MCP_PRIVATE_KEY) lives only in lonniev/dpyc-community. This module
is the allow-list and the per-repo policy behind
`.github/workflows/mcp-registry-fleet-publish.yml`: which repos may be published,
which git ref to check out, when a tag rewrites `server.json` `version`, and how a
registry "duplicate version" answer differs from a real failure.

The 23 names are the registry fleet. They are not `network-status.json` and not the
escalation allow-list — those include repos that are not registry servers and omit
servers that are. A name absent from FLEET is rejected before checkout.

Usage (env-driven, from the workflow):
    mcp_registry_fleet.py plan
    mcp_registry_fleet.py publish-fleet
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from check_listing import listing_problems

# v1.8.35 was tagged 2026-12-17 with an empty asset list: the linux tarball 404s,
# so there is no sigstore bundle to verify. v1.8.34 is the newest release that
# publishes the tarball and mcp-publisher_linux_amd64.tar.gz.sigstore.json.
# The workflow pins the same string; tests refuse a drift between the two.
MCP_PUBLISHER_VERSION = "v1.8.34"

# sigstore/cosign-installer v4.1.4. The workflow pins the same commit; tests
# read the pin from the workflow and refuse a drift between the two.
COSIGN_INSTALLER_SHA = "881c63bd87e38389154debd8331404ce7ca8a3ab"

NAMESPACE_PREFIX = "com.tollbooth-dpyc/"
DOMAIN = "tollbooth-dpyc.com"

# Certificate identity the registry's release workflow signs publisher binaries with.
PUBLISHER_CERTIFICATE_IDENTITY = (
    "https://github.com/modelcontextprotocol/registry/.github/workflows/release.yml"
    "@refs/tags/" + MCP_PUBLISHER_VERSION
)
PUBLISHER_OIDC_ISSUER = "https://token.actions.githubusercontent.com"

FLEET: tuple[str, ...] = (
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
FLEET_SET = frozenset(FLEET)

PUBLISHED = "published"
ALREADY = "already-published"
DRY = "dry-run"
FAILED = "failed"

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_SAFE_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
# v1.2, v1.2.3, v1.2.3-rc.1, v1.2.3+build.5. A bare "v" plus words is a branch.
_VERSION_TAG = re.compile(r"^v([0-9]+(?:\.[0-9]+){1,2}(?:[-+][0-9A-Za-z.-]+)?)$")
_DUPLICATE = re.compile(
    r"cannot publish duplicate version|duplicate version|already exists|version already",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Plan:
    repos: tuple[str, ...]
    ref: str
    dry_run: bool
    version: str
    branch: str


@dataclass(frozen=True)
class Outcome:
    repo: str
    status: str
    detail: str


def normalize_repo_token(token: str) -> str:
    """A payload may say ``beesknees-mcp`` or ``lonniev/beesknees-mcp``.

    A single ``owner/name`` prefix is stripped when the owner is a GitHub login.
    The clone URL is built from the workflow repository's owner, never from that
    prefix, so a foreign owner cannot redirect the checkout. ``../name`` and any
    other non-login prefix is rejected rather than treated as a path.
    """
    token = token.strip()
    if token.count("/") == 1:
        owner, _, name = token.partition("/")
        if owner and name:
            if not _OWNER.fullmatch(owner):
                raise ValueError(f"repo {token!r} is not an allow-listed name")
            return name
    return token


def select_repos(spec: str) -> tuple[str, ...]:
    """``all`` or a comma-separated subset of FLEET, in the caller's order."""
    spec = (spec or "").strip()
    if not spec:
        raise ValueError('repos is empty; pass "all" or a comma-separated allow-list')
    if spec == "all":
        return FLEET
    names: list[str] = []
    unknown: list[str] = []
    for raw in spec.split(","):
        name = normalize_repo_token(raw)
        if not name:
            continue
        if name == "all":
            raise ValueError('"all" cannot be combined with repo names')
        if name not in FLEET_SET:
            unknown.append(name)
            continue
        if name in names:
            raise ValueError(f"duplicate repo {name}")
        names.append(name)
    if unknown:
        raise ValueError(
            "not in the Tollbooth DPYC MCP allow-list: " + ", ".join(unknown)
        )
    if not names:
        raise ValueError("no repos named")
    return tuple(names)


def checkout_branch(ref: str) -> str:
    """Git name for ``git clone --branch``, or ``""`` to take the default branch.

    Accepts ``v0.4.9``, ``refs/tags/v0.4.9``, ``refs/heads/main``, and a plain
    branch name. Rejects anything ``git`` could treat as an option or a path.
    """
    ref = (ref or "").strip()
    if not ref:
        return ""
    if ref.startswith("refs/") and not ref.startswith(("refs/tags/", "refs/heads/")):
        raise ValueError(
            f"ref {ref!r} is not a branch or a tag; pass v0.4.9, refs/tags/v0.4.9, "
            "or a branch name"
        )
    if not _SAFE_REF.fullmatch(ref) or ref.startswith("-") or ".." in ref:
        raise ValueError(f"ref {ref!r} is not a branch or tag name this workflow will check out")
    name = ref
    for prefix in ("refs/tags/", "refs/heads/"):
        if name.startswith(prefix):
            name = name[len(prefix) :]
            break
    if (
        not name
        or name.startswith(("-", "/"))
        or name.endswith("/")
        or ".." in name
        or "//" in name
        or not _SAFE_REF.fullmatch(name)
    ):
        raise ValueError(f"ref {ref!r} is not a branch or tag name this workflow will check out")
    return name


def version_from_ref(ref: str) -> str:
    """Version to write into ``server.json`` when ``ref`` is a ``v*`` tag, else ``""``.

    ``refs/heads/v1.2.3`` is a branch and does not sync. A bare ``v1.2.3`` does:
    that is how a manual dispatch names a tag.
    """
    ref = (ref or "").strip()
    if ref.startswith("refs/tags/"):
        name = ref[len("refs/tags/") :]
    elif ref.startswith("refs/"):
        return ""
    else:
        name = ref
    match = _VERSION_TAG.fullmatch(name)
    return match.group(1) if match else ""


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() == "true"


def build_plan(
    *,
    event_name: str,
    input_repos: str | None,
    input_ref: str | None,
    input_dry_run: object,
    dispatch_repo: str | None,
    dispatch_ref: str | None,
) -> Plan:
    event = (event_name or "").strip()
    if event == "workflow_dispatch":
        repos = select_repos(input_repos or "")
        ref = (input_ref or "").strip()
        dry_run = _as_bool(input_dry_run)
    elif event == "repository_dispatch":
        repos = select_repos(dispatch_repo or "")
        ref = (dispatch_ref or "").strip()
        dry_run = False
    else:
        raise ValueError(
            f"unexpected event {event!r}; this workflow accepts "
            "workflow_dispatch and repository_dispatch only"
        )
    return Plan(
        repos=repos,
        ref=ref,
        dry_run=dry_run,
        version=version_from_ref(ref),
        branch=checkout_branch(ref),
    )


def build_plan_from_env() -> Plan:
    return build_plan(
        event_name=os.environ.get("EVENT_NAME", ""),
        input_repos=os.environ.get("INPUT_REPOS", ""),
        input_ref=os.environ.get("INPUT_REF", ""),
        input_dry_run=os.environ.get("INPUT_DRY_RUN", ""),
        dispatch_repo=os.environ.get("DISPATCH_REPO", ""),
        dispatch_ref=os.environ.get("DISPATCH_REF", ""),
    )


def namespace_problem(name: object) -> str | None:
    """``None`` when ``name`` is ``com.tollbooth-dpyc/<server>``."""
    if isinstance(name, str) and name.startswith(NAMESPACE_PREFIX):
        rest = name[len(NAMESPACE_PREFIX) :]
        if rest and "/" not in rest:
            return None
        return (
            f"server.json name is {name!r}; expected {NAMESPACE_PREFIX}<server> "
            "with a single path segment"
        )
    return (
        f"server.json name is {name!r}; it must start with {NAMESPACE_PREFIX!r}. "
        f"The DNS namespace for {DOMAIN} is {NAMESPACE_PREFIX}*. "
        "io.github.lonniev/* is the old GitHub OIDC name and is not published from here."
    )


def _read_object(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def apply_gate(root: Path, topics_csv: str, sync_version: str) -> list[str]:
    """Listing check plus the namespace rule. Sync ``version`` only when both pass."""
    topics = [t for t in (topics_csv or "").split(",") if t]
    try:
        problems = listing_problems(root, topics)
    except (AttributeError, TypeError) as exc:
        problems = [f"server.json could not be checked: {exc}"]
    server_path = root / "server.json"
    server = _read_object(server_path)
    if isinstance(server, dict):
        problem = namespace_problem(server.get("name"))
        if problem:
            problems.append(problem)
        elif sync_version and not problems:
            server["version"] = sync_version
            server_path.write_text(
                json.dumps(server, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
    elif server_path.is_file() and not any("server.json" in p for p in problems):
        problems.append("server.json is not a JSON object")
    return problems


def publish_outcome(rc: int, output: str) -> str:
    """A duplicate version is already on the registry; any other nonzero is a failure."""
    if rc == 0:
        return PUBLISHED
    if _DUPLICATE.search(output or ""):
        return ALREADY
    return FAILED


def one_line(text: str, limit: int = 180) -> str:
    line = " ".join((text or "").split())
    if len(line) > limit:
        return line[: limit - 1] + "…"
    return line


def publish_fleet(
    repos: list[str],
    *,
    branch: str,
    sync_version: str,
    dry_run: bool,
    workspace: object,
    work: Path,
) -> list[Outcome]:
    """Publish every repo. One repo's failure does not skip the ones after it."""
    unknown = [repo for repo in repos if repo not in FLEET_SET]
    if unknown:
        raise ValueError("refusing to publish outside the allow-list: " + ", ".join(unknown))
    work.mkdir(parents=True, exist_ok=True)
    return [
        _one_repo(
            repo,
            branch=branch,
            sync_version=sync_version,
            dry_run=dry_run,
            workspace=workspace,
            work=work,
        )
        for repo in repos
    ]


def _one_repo(
    repo: str,
    *,
    branch: str,
    sync_version: str,
    dry_run: bool,
    workspace: object,
    work: Path,
) -> Outcome:
    dest = work / repo
    try:
        if dest.exists():
            shutil.rmtree(dest)
        workspace.fetch(repo, branch or None, dest)  # type: ignore[attr-defined]
        topics = workspace.topics_csv(repo).strip()  # type: ignore[attr-defined]
        problems = apply_gate(dest, topics, sync_version)
        if problems:
            return Outcome(repo, FAILED, "; ".join(problems))
        rc, out = workspace.validate(dest)  # type: ignore[attr-defined]
        if rc != 0:
            return Outcome(repo, FAILED, one_line(out) or "mcp-publisher validate failed")
        if dry_run:
            return Outcome(repo, DRY, "validated; publish skipped")
        rc, out = workspace.publish(dest)  # type: ignore[attr-defined]
        status = publish_outcome(rc, out)
        if status == PUBLISHED:
            detail = "published"
        else:
            detail = one_line(out) or (
                "version already published" if status == ALREADY else "mcp-publisher publish failed"
            )
        return Outcome(repo, status, detail)
    except Exception as exc:  # noqa: BLE001 — one repo's failure must not skip the rest
        return Outcome(repo, FAILED, one_line(str(exc)) or exc.__class__.__name__)


def exit_code(outcomes: list[Outcome]) -> int:
    """Duplicate versions and dry runs are success. Any ``failed`` row fails the job."""
    return 1 if any(outcome.status == FAILED for outcome in outcomes) else 0


def render_summary(outcomes: list[Outcome], *, dry_run: bool, ref: str) -> str:
    lines = [
        "## MCP Registry fleet publish",
        "",
        f"Ref: `{ref or '(default branch)'}`",
        f"Mode: {'dry run' if dry_run else 'publish'}",
        "",
        "| repo | status | detail |",
        "|---|---|---|",
    ]
    for outcome in outcomes:
        detail = outcome.detail.replace("|", "\\|")
        lines.append(f"| `{outcome.repo}` | {outcome.status} | {detail} |")
    failed = [outcome.repo for outcome in outcomes if outcome.status == FAILED]
    if failed:
        lines.extend(["", "Failed: " + ", ".join(f"`{repo}`" for repo in failed)])
    return "\n".join(lines) + "\n"


def write_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        print(text)
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)


def emit_outcomes(outcomes: list[Outcome], *, dry_run: bool, ref: str) -> int:
    for outcome in outcomes:
        print(f"{outcome.repo}: {outcome.status} — {outcome.detail}", flush=True)
        if outcome.status == FAILED:
            print(f"::error::{outcome.repo}: {outcome.detail}")
        elif outcome.status == ALREADY:
            print(f"::notice::{outcome.repo}: version already published")
    write_summary(render_summary(outcomes, dry_run=dry_run, ref=ref))
    return exit_code(outcomes)


def _child_env() -> dict[str, str]:
    """Drop the registry key if it was inherited. Publish must not see it."""
    env = dict(os.environ)
    env.pop("MCP_PRIVATE_KEY", None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, env=_child_env(), check=False
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


class GitHubWorkspace:
    """Shallow-clone a public fleet repo and run the verified mcp-publisher on it."""

    def __init__(self, owner: str, publisher: Path):
        if not _OWNER.fullmatch(owner or ""):
            raise ValueError(f"owner {owner!r} is not a GitHub login")
        if not publisher.is_file():
            raise ValueError(f"mcp-publisher binary not found at {publisher}")
        self.owner = owner
        self.publisher = publisher

    def fetch(self, repo: str, branch: str | None, dest: Path) -> None:
        if repo not in FLEET_SET:
            raise ValueError(f"{repo} is not allow-listed")
        cmd = ["git", "clone", "--depth", "1", "--quiet"]
        if branch:
            if checkout_branch(branch) != branch:
                raise ValueError(f"refusing branch {branch!r}")
            cmd += ["--branch", branch]
        cmd += [f"https://github.com/{self.owner}/{repo}.git", str(dest)]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=_child_env(), check=False)
        if proc.returncode != 0:
            raise RuntimeError(one_line(proc.stderr or proc.stdout or "git clone failed"))

    def topics_csv(self, repo: str) -> str:
        if repo not in FLEET_SET:
            raise ValueError(f"{repo} is not allow-listed")
        proc = subprocess.run(
            ["gh", "api", f"repos/{self.owner}/{repo}/topics", "-q", '.names | join(",")'],
            capture_output=True,
            text=True,
            env=_child_env(),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(one_line(proc.stderr or proc.stdout or "could not read GitHub topics"))
        return proc.stdout.strip()

    def validate(self, root: Path) -> tuple[int, str]:
        return _run([str(self.publisher), "validate", "server.json"], root)

    def publish(self, root: Path) -> tuple[int, str]:
        return _run([str(self.publisher), "publish", "server.json"], root)


def _write_github_output(plan: Plan) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        raise ValueError("GITHUB_OUTPUT is unset")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("repos<<__FLEET_REPOS__\n")
        fh.write("\n".join(plan.repos))
        fh.write("\n__FLEET_REPOS__\n")
        fh.write(f"ref={plan.ref}\n")
        fh.write(f"dry_run={'true' if plan.dry_run else 'false'}\n")
        fh.write(f"version={plan.version}\n")
        fh.write(f"branch={plan.branch}\n")


def cmd_plan() -> int:
    try:
        plan = build_plan_from_env()
        _write_github_output(plan)
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    mode = "dry run" if plan.dry_run else "publish"
    ref = plan.ref or "(default branch)"
    version = plan.version or "(as committed)"
    print(f"{mode}: {len(plan.repos)} repo(s), ref {ref}, server.json version {version}")
    for repo in plan.repos:
        print(f"  {repo}")
    return 0


def cmd_publish_fleet() -> int:
    repos = [line.strip() for line in os.environ.get("REPOS", "").splitlines() if line.strip()]
    if not repos:
        print("::error::no repos to publish", file=sys.stderr)
        return 1
    publisher = Path(os.environ.get("PUBLISHER", ""))
    owner = os.environ.get("OWNER", "").strip()
    dry_run = _as_bool(os.environ.get("DRY_RUN", ""))
    try:
        workspace = GitHubWorkspace(owner, publisher)
        outcomes = publish_fleet(
            repos,
            branch=os.environ.get("BRANCH", "").strip(),
            sync_version=os.environ.get("SYNC_VERSION", "").strip(),
            dry_run=dry_run,
            workspace=workspace,
            work=Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir())) / "mcp-registry-fleet",
        )
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return emit_outcomes(outcomes, dry_run=dry_run, ref=os.environ.get("REF", "").strip())


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {"plan", "publish-fleet"}:
        print("usage: mcp_registry_fleet.py plan|publish-fleet", file=sys.stderr)
        return 2
    if argv[1] == "plan":
        return cmd_plan()
    return cmd_publish_fleet()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
