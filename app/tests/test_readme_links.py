"""Keep the README documentation links usable on case-sensitive hosts."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_links_match_document_names():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    targets = set(re.findall(r"\]\((docs/[^()\s#]+\.md)(?:#[^)]*)?\)", readme))
    assert targets, "Expected documentation links in README.md"
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").rglob("*.md")}
    missing = targets - actual
    assert not missing, f"Missing or wrongly cased links: {sorted(missing)}"
