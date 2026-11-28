"""check_listing gates the registry publish, so each rule must fail for its own reason."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from check_listing import FAMILY_MARKER, listing_problems

TOPICS = ["dpyc", "tollbooth", "mcp", "bitcoin"]


def _repo(tmp_path: Path, **overrides) -> Path:
    server = {
        "description": "Weather stats — a Tollbooth DPYC™ Operator",
        "websiteUrl": "https://cafe.tollbooth-dpyc.com/products/tollbooth-sample",
    }
    server.update(overrides.get("server", {}))
    (tmp_path / "server.json").write_text(json.dumps(server))
    (tmp_path / "glama.json").write_text(json.dumps(overrides.get("glama", {"maintainers": ["lonniev"]})))
    (tmp_path / "README.md").write_text(overrides.get("readme", f"# Sample\n\n{FAMILY_MARKER}\n"))
    return tmp_path


def test_a_complete_listing_passes(tmp_path):
    assert listing_problems(_repo(tmp_path), TOPICS) == []


@pytest.mark.parametrize(
    ("overrides", "topics", "expected"),
    [
        ({"server": {"description": "Weather stats — Tollbooth-monetized"}}, TOPICS, "lacks"),
        ({"server": {"description": "Tollbooth DPYC " + "x" * 90}}, TOPICS, "the registry allows 100"),
        ({"server": {"websiteUrl": ""}}, TOPICS, "websiteUrl"),
        ({"glama": {"maintainers": ["someone-else"]}}, TOPICS, "maintainer"),
        ({"readme": "# Sample\n"}, TOPICS, "dpyc-family"),
        ({}, ["dpyc", "mcp"], "tollbooth"),
    ],
)
def test_each_rule_fails_alone(tmp_path, overrides, topics, expected):
    problems = listing_problems(_repo(tmp_path, **overrides), topics)
    assert len(problems) == 1
    assert expected in problems[0]


def test_missing_files_are_named(tmp_path):
    problems = listing_problems(tmp_path, TOPICS)
    assert any("server.json is missing" in p for p in problems)
    assert any("glama.json is missing" in p for p in problems)
    assert any("README.md" in p for p in problems)
