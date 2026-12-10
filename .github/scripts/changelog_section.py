"""Print the CHANGELOG.md section of one version, for use as GitHub Release notes.

Usage: python changelog_section.py v0.8.0 [CHANGELOG.md]
Exits with 1 when the version has no section or the section is empty.
"""

import re
import sys
from pathlib import Path


def section(text: str, version: str) -> str:
    """Return the body under `## [version] - date`, up to the next `## ` heading."""
    version = version.removeprefix("v")
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if re.match(rf"^## \[{re.escape(version)}\](\s|$)", line):
            start = index + 1
            break
    if start is None:
        return ""
    end = len(lines)
    for index in range(start, len(lines)):
        if lines[index].startswith("## "):
            end = index
            break
    return "\n".join(lines[start:end]).strip()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[2]) if len(argv) > 2 else Path("CHANGELOG.md")
    body = section(path.read_text(encoding="utf-8"), argv[1])
    if not body:
        print(f"No CHANGELOG section for {argv[1]} in {path}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
