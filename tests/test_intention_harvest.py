"""Tests for the Intention Service forward-map harvester (Task 2).

Pins the pure planners and — most importantly — the security boundary: the derived pass
and all structural edges are Journeyman writes; only the authoritative why and the
invariants are Operator writes; provenance is never a parameter. The cypher-mcp gate is
the real enforcer, but these tests keep the harvester from ever *intending* a mis-signed
call.

Run: pytest tests/test_intention_harvest.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import intention_harvest as ih
from intention_harvest import (
    JOURNEYMAN,
    OPERATOR,
    Service,
    canonical_service_name,
    keywords_from_tools,
    load_operators,
    parse_patent_schedule,
    plan_authored,
    plan_derived,
    plan_patent,
)


def test_npub_from_nsec_round_trips_and_handles_empty():
    import pytest
    PrivateKey = pytest.importorskip("pynostr.key").PrivateKey
    pk = PrivateKey()  # random keypair
    assert ih.npub_from_nsec(pk.nsec) == pk.public_key.bech32()  # derives the matching npub
    assert ih.npub_from_nsec("") == ""                            # empty in -> empty out


def test_parse_patent_schedule_reads_the_committed_doc(tmp_path):
    md = tmp_path / "sched.md"
    md.write_text(
        "# Reference Numeral Schedule\n\n"
        "## Nostr / Identity (600-series)\n\n"
        "| Ref. | Element | Appears in FIG. |\n"
        "|------|---------|-----------------|\n"
        "| 610 | Secure Courier channel | 5 |\n"
        "| 614 | Poison nonce | 5 |\n\n"
        "## Governance (700-series)\n\n"
        "| 708 | Ban process | 6 |\n"
    )
    els = parse_patent_schedule(md)
    assert len(els) == 3
    sc = next(e for e in els if e["ref"] == 610)
    assert sc == {"ref": 610, "name": "Secure Courier channel", "figures": "5",
                  "claim_family": "Nostr / Identity (600-series)"}
    assert next(e for e in els if e["ref"] == 708)["claim_family"] == "Governance (700-series)"
    # header/separator rows (non-numeric first cell) are skipped
    assert all(isinstance(e["ref"], int) for e in els)


def test_parse_the_real_patent_schedule():
    doc = REPO_ROOT / "docs" / "patent" / "REFERENCE-NUMERAL-SCHEDULE.md"
    if not doc.exists():
        import pytest
        pytest.skip("patent schedule not present")
    els = parse_patent_schedule(doc)
    assert len(els) >= 100  # ~121 numerals
    assert any(e["ref"] == 610 and "Courier" in e["name"] for e in els)


def test_plan_patent_upserts_elements_and_links_traces():
    elements = [{"ref": 610, "name": "Secure Courier channel", "figures": "5", "claim_family": "CF4"}]
    manifest = {
        "capabilities": [{"name": "Secure Courier", "patent_refs": [610]}],
        "invariants": [{"name": "Credentials are never echoed", "patent_refs": [610, 614]}],
    }
    calls = plan_patent(elements, manifest)
    tools = [c.tool for c in calls]
    assert "upsert_patent_element" in tools
    assert tools.count("link_capability_to_patent") == 1
    assert tools.count("link_invariant_to_patent") == 2
    # patent tracing is Journeyman-signed (a citation index, not authoritative why)
    assert all(c.role == JOURNEYMAN for c in calls)
    # refs are ints, never strings
    assert all(isinstance(c.params.get("patent_ref", 0), int) for c in calls)


def test_canonical_service_name_slugifies_and_skips_npub_placeholders():
    assert canonical_service_name("schwab-mcp") == "schwab-mcp"
    assert canonical_service_name("Excalibur MCP") == "excalibur-mcp"
    assert canonical_service_name("tollbooth-fermyon") == "tollbooth-fermyon"
    assert canonical_service_name("npub1qchpfnuw76g") is None
    assert canonical_service_name("") is None
    assert canonical_service_name(None) is None


# --- role wiring -------------------------------------------------------------

def test_role_property_matches_table():
    for tool, role in ih.ROLE_FOR_TOOL.items():
        assert ih._call(tool, x=1).role == role

def test_unknown_tool_is_rejected():
    with pytest.raises(KeyError):
        ih._call("delete_everything")


# --- symbol identity ---------------------------------------------------------

@pytest.mark.parametrize("fqn", [
    "tollbooth-dpyc:tollbooth.runtime.OperatorRuntime.debit_or_deny",   # python
    "pricing-studio:PricingStudioCore.ConstraintSolver.resolve",        # swift
    "excalibur-mcp:frontend/src/lib/schedulerState#deriveSchedulerState",  # ts keeps its path
    "tollbooth-wasmcp:dpyc_crypto::schnorr::verify",                    # rust '::' survives
    # Swift argument labels ARE the name — Xcode calls it this, so the graph must too.
    "pricing-studio:PricingStudio.AuthorityDetailView.classifyBooksHealthLoad(_:)",
    "pricing-studio:PricingStudio.Services.DMPollingService.postApprovalNotification(npub:dm:challenge:)",
])
def test_canonical_symbol_fqns_are_accepted(fqn):
    assert ih.check_symbol_fqn(fqn) == fqn


@pytest.mark.parametrize("fqn", [
    "mark_sent",                                        # no repo prefix -> cross-repo collision
    "excalibur-mcp:",                                   # repo but no symbol
    ":foo.bar",                                         # no repo
    "Excalibur-MCP:a.b",                                # display name, not a slug
    "excalibur-mcp:src.excalibur_mcp.db.posts.mark_sent",   # 'src' prefix
    "excalibur-mcp:excalibur_mcp/db/posts.py",          # file extension
    "excalibur-mcp:posts.mark_sent:42",                 # line number
    "excalibur-mcp:posts.mark_sent(claim_stamp)",       # a parameter list, not Swift labels
    "pricing-studio:Foo.bar(String,Int)",               # types churn; labels don't
    "excalibur-mcp:posts mark_sent",                    # whitespace
    "",
    None,
])
def test_malformed_symbol_fqn_raises(fqn):
    with pytest.raises(ValueError):
        ih.check_symbol_fqn(fqn)


def test_authored_symbols_are_validated_not_merely_nudged():
    """A malformed fqn is refused outright, unlike a MISSING link (which only nudges).

    The distinction is the point: the graph MERGEs every symbol write, so it can never
    reject a bad name — it mints a junk node instead. A partial graph is fine; a wrong
    one is not.
    """
    with pytest.raises(ValueError):
        ih.plan_authored({"capabilities": [{"name": "C", "symbols": ["mark_sent"]}]})
    with pytest.raises(ValueError):
        ih.plan_authored({"invariants": [{"name": "I", "rule": "r", "guards": ["mark_sent"]}]})
    # ...while omitting the link entirely stays perfectly legal.
    assert ih.plan_authored({"invariants": [{"name": "I", "rule": "r"}]})


# --- load_operators ----------------------------------------------------------

def test_load_operators_flattens_and_skips_non_operators(tmp_path):
    (tmp_path / "op1.json").write_text(json.dumps({
        "npub": "npub1a", "role": "operator",
        "services": [{"name": "schwab-mcp", "url": "https://s/mcp", "description": "brokerage"}],
    }))
    (tmp_path / "op2.json").write_text(json.dumps({
        "npub": "npub1b", "role": "operator",
        "services": [{"name": "thebrain-mcp", "url": "https://b/mcp"}],
    }))
    (tmp_path / "advocate.json").write_text(json.dumps({  # not an operator -> skipped
        "npub": "npub1c", "role": "advocate", "services": [{"name": "collector"}],
    }))
    (tmp_path / "nonpub.json").write_text(json.dumps({  # no npub -> skipped
        "role": "operator", "services": [{"name": "ghost"}],
    }))
    svcs = load_operators(tmp_path)
    names = {s.name for s in svcs}
    assert names == {"schwab-mcp", "thebrain-mcp"}
    assert next(s for s in svcs if s.name == "schwab-mcp").npub == "npub1a"


def _write_operator(directory, npub, *services):
    (directory / f"{npub}.json").write_text(json.dumps(
        {"npub": npub, "role": "operator", "services": list(services)}))


def test_a_records_repo_field_names_the_service_when_the_display_name_slugs_wrong(tmp_path):
    """"Task Booth" slugs to `task-booth`; the repo, and so the graph's Service key, is
    `taskbooth-mcp`. Slugifying alone minted a twin node on every harvest."""
    _write_operator(tmp_path, "npub1a",
                    {"name": "Task Booth", "repo": "taskbooth-mcp", "url": "https://t/mcp"})
    assert [s.name for s in load_operators(tmp_path)] == ["taskbooth-mcp"]


def test_without_a_repo_field_the_slugified_name_is_still_the_repo(tmp_path):
    _write_operator(tmp_path, "npub1a", {"name": "Excalibur MCP", "url": "https://e/mcp"})
    assert [s.name for s in load_operators(tmp_path)] == ["excalibur-mcp"]


def test_a_repo_field_rescues_a_placeholder_name(tmp_path):
    """The repo is the identity; a name that is an npub is only a bad label."""
    _write_operator(tmp_path, "npub1a",
                    {"name": "npub1qchpfnuw76g", "repo": "some-mcp", "url": "https://s/mcp"})
    assert [s.name for s in load_operators(tmp_path)] == ["some-mcp"]


def test_deploying_a_misnamed_repo_finds_its_service(tmp_path, capsys, monkeypatch):
    """deploy-verify passes the REPO name as --service. Before the repo field, deploying
    taskbooth-mcp matched nothing ('no operator service named') and was silently skipped."""
    _write_operator(tmp_path, "npub1a",
                    {"name": "Task Booth", "repo": "taskbooth-mcp", "url": "https://t/mcp"},
                    {"name": "Other MCP", "url": "https://o/mcp"})
    monkeypatch.setattr(sys, "argv", [
        "intention_harvest.py", "--mode", "derived", "--dry-run",
        "--operators-dir", str(tmp_path), "--service", "taskbooth-mcp"])
    assert ih.main() == 0
    out = capsys.readouterr().out
    assert '"repo_name": "taskbooth-mcp"' in out
    assert "other-mcp" not in out


def test_the_committed_registry_names_each_service_by_its_graph_key():
    """The registry as shipped: the two services whose repo is not their slugified name
    carry it explicitly, and no two services collide on one graph key."""
    names = [s.name for s in load_operators(REPO_ROOT / "members" / "operators")]
    assert "taskbooth-mcp" in names and "tollbooth-purser" in names
    assert "task-booth" not in names and "purser-mcp" not in names
    assert len(names) == len(set(names))


def test_every_committed_repo_field_satisfies_the_schema_pattern():
    schema = json.loads((REPO_ROOT / "schemas" / "member.schema.json").read_text())
    pattern = schema["$defs"]["service"]["properties"]["repo"]["pattern"]
    repos = [svc["repo"]
             for path in (REPO_ROOT / "members" / "operators").glob("*.json")
             for svc in json.loads(path.read_text()).get("services", []) if "repo" in svc]
    assert repos and all(re.fullmatch(pattern, repo) for repo in repos)


# --- keyword extraction ------------------------------------------------------

def test_keywords_strip_prefix_dedup_and_append_description():
    svc = Service("schwab-mcp", "npub1a", "u", "Charles Schwab brokerage data")
    tools = [
        {"name": "schwab_get_option_chain"},
        {"name": "schwab_get_stock_quote"},
        {"name": "schwab_get_option_chain"},  # dup
    ]
    kw = keywords_from_tools(svc, tools)
    parts = [p.strip() for p in kw.split(",")]
    assert parts.count("get option chain") == 1
    assert "get stock quote" in parts
    assert parts[-1] == "charles schwab brokerage data"


# --- derived plan ------------------------------------------------------------

def test_plan_derived_registers_all_and_caps_only_reachable():
    services = [
        Service("schwab-mcp", "npub1a", "u1", "brokerage"),
        Service("cold-mcp", "npub1b", "u2", "cold"),  # unreachable: no tools
    ]
    tools_by = {"schwab-mcp": [{"name": "schwab_get_quote"}]}
    calls = plan_derived(services, tools_by)
    kinds = [(c.tool, c.params.get("repo_name") or c.params.get("owner_repo")) for c in calls]
    assert ("register_service", "schwab-mcp") in kinds
    assert ("register_service", "cold-mcp") in kinds
    assert ("upsert_capability", "schwab-mcp") in kinds
    assert ("upsert_capability", "cold-mcp") not in kinds  # unreachable -> no capability
    assert all(c.role == JOURNEYMAN for c in calls)  # derived pass is Journeyman-only


# --- authored plan -----------------------------------------------------------

def _manifest():
    return {
        "capabilities": [{
            "name": "Secure Courier",
            "owners": ["tollbooth-dpyc"],
            "consumers": ["schwab-mcp"],
            "keywords": "courier",
            "why": "because\n   reasons  wrap",
            "symbols": ["tollbooth-dpyc:tollbooth.secure_courier.SecureCourier"],
        }],
        "invariants": [{
            "name": "nsec only",
            "rule": "operators are nsec only",
            "guards": ["tollbooth-dpyc:tollbooth.identity_proof.verify"],
        }],
    }

def test_plan_authored_roles_and_ordering():
    calls = plan_authored(_manifest())
    tools = [c.tool for c in calls]
    # structure precedes the authoritative why
    assert tools.index("upsert_capability") < tools.index("authorize_capability_why")
    role_of = {c.tool: c.role for c in calls}
    assert role_of["upsert_capability"] == JOURNEYMAN
    assert role_of["link_capability_consumer"] == JOURNEYMAN
    assert role_of["bind_capability_to_symbol"] == JOURNEYMAN
    assert role_of["authorize_capability_why"] == OPERATOR
    assert role_of["assert_invariant"] == OPERATOR
    assert role_of["guard_invariant_symbol"] == OPERATOR

def test_authored_why_whitespace_is_collapsed():
    why = next(c for c in plan_authored(_manifest())
               if c.tool == "authorize_capability_why").params["why"]
    assert why == "because reasons wrap"


# --- the security boundary (the point of the whole design) -------------------

def test_only_operator_writes_authoritative_or_invariants():
    calls = plan_authored(_manifest()) + plan_derived(
        [Service("s", "npub1", "u", "d")], {"s": [{"name": "s_do"}]})
    operator_only = {"authorize_capability_why", "assert_invariant", "guard_invariant_symbol"}
    for c in calls:
        if c.tool in operator_only:
            assert c.role == OPERATOR
        else:
            assert c.role == JOURNEYMAN

def test_provenance_is_never_a_call_param():
    calls = plan_authored(_manifest()) + plan_derived(
        [Service("s", "npub1", "u", "d")], {"s": [{"name": "s_do"}]})
    for c in calls:
        assert "provenance" not in c.params, c.tool


def test_connection_coverage_is_a_nudge_never_a_gate():
    # A fully-linked node is silent; a node missing a derivable link is surfaced as a
    # nudge — but the harvester still plans/authors it (assert_invariant needs only
    # name+rule). Coverage never removes a call or raises.
    manifest = {
        "invariants": [
            {"name": "fully linked", "rule": "MUST", "guards": ["tollbooth-dpyc:a.b"], "patent_refs": [610]},
            {"name": "bare invariant", "rule": "renew"},  # no guards, no patent
        ],
        "capabilities": [
            {"name": "linked cap", "symbols": ["tollbooth-dpyc:x.y"], "patent_refs": [400], "why": "because"},
            {"name": "bare cap", "owners": ["r"]},  # no symbols/patent/why
        ],
    }
    cov = ih.connection_coverage(manifest)
    # The linked nodes are NOT nagged.
    assert not any("fully linked" in line for line in cov)
    assert not any("linked cap" in line for line in cov)
    # The unlinked nodes ARE surfaced (as advice).
    assert any("bare invariant" in line for line in cov)
    assert any("bare cap" in line for line in cov)
    # And the bare invariant is still authored — coverage does not gate the write.
    calls = ih.plan_authored(manifest)
    assert any(c.tool == "assert_invariant" and c.params.get("name") == "bare invariant" for c in calls)
    # Empty manifest: no nudges, no crash.
    assert ih.connection_coverage({}) == []
