"""Check that a DPYC server's directory listing names the family.

Directories (the official MCP Registry, Glama, and the aggregators that copy them) index
four things a repo controls: the server.json description and websiteUrl, a glama.json
claim, the README, and the GitHub topics. "Tollbooth" alone collides with a dozen unrelated
HTTP-402 projects, so each listing must carry the phrase "Tollbooth DPYC" and link back to
the family. A release that drifts from that fails here, before mcp-publisher runs.

Usage: check_listing.py <repo-root> <comma-separated GitHub topics>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

FAMILY_PHRASE = "Tollbooth DPYC"
FAMILY_MARKER = "<!-- dpyc-family -->"
REQUIRED_TOPICS = ("dpyc", "tollbooth", "mcp")
MAINTAINER = "lonniev"
DESCRIPTION_MAX = 100  # the registry schema's maxLength


def listing_problems(root: Path, topics: list[str]) -> list[str]:
    """Return every way the listing at ``root`` falls short; empty means it passes."""
    problems: list[str] = []

    server = _load_json(root / "server.json", problems)
    if server is not None:
        description = server.get("description", "")
        if FAMILY_PHRASE not in description:
            problems.append(f'server.json description lacks "{FAMILY_PHRASE}"')
        if len(description) > DESCRIPTION_MAX:
            problems.append(
                f"server.json description is {len(description)} characters; "
                f"the registry allows {DESCRIPTION_MAX}"
            )
        if not str(server.get("websiteUrl", "")).startswith("https://"):
            problems.append("server.json has no https websiteUrl")

    glama = _load_json(root / "glama.json", problems)
    if glama is not None and MAINTAINER not in glama.get("maintainers", []):
        problems.append(f'glama.json does not list "{MAINTAINER}" as a maintainer')

    readme = root / "README.md"
    if not readme.is_file() or FAMILY_MARKER not in readme.read_text(encoding="utf-8"):
        problems.append(f"README.md lacks the {FAMILY_MARKER} section")

    missing = [t for t in REQUIRED_TOPICS if t not in topics]
    if missing:
        problems.append(f"GitHub topics lack: {', '.join(missing)}")

    return problems


def _load_json(path: Path, problems: list[str]) -> dict | None:
    if not path.is_file():
        problems.append(f"{path.name} is missing")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        problems.append(f"{path.name} is not valid JSON: {exc}")
        return None


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    topics = [t for t in argv[2].split(",") if t]
    problems = listing_problems(Path(argv[1]), topics)
    for problem in problems:
        print(f"::error::{problem}")
    if not problems:
        print("Listing names the Tollbooth DPYC family.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
