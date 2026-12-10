import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "changelog_section.py"
spec = importlib.util.spec_from_file_location("changelog_section", SCRIPT)
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

CHANGELOG = """# Changes

## Unreleased

## [0.10.0] - 2027-01-02

### Added

- ten

## [0.1.0] - 2026-01-01

First release.

- one
"""


class ChangelogSectionTests(unittest.TestCase):
    def test_returns_the_body_of_the_requested_version(self):
        self.assertEqual(notes.section(CHANGELOG, "v0.10.0"), "### Added\n\n- ten")
        self.assertEqual(notes.section(CHANGELOG, "0.1.0"), "First release.\n\n- one")

    def test_a_version_is_not_matched_by_its_prefix(self):
        self.assertEqual(notes.section(CHANGELOG, "v0.1"), "")
        self.assertEqual(notes.section(CHANGELOG, "v0.10"), "")

    def test_missing_or_empty_sections_give_nothing(self):
        self.assertEqual(notes.section(CHANGELOG, "v9.9.9"), "")
        self.assertEqual(notes.section(CHANGELOG, "Unreleased"), "")

    def test_every_tagged_release_of_this_project_has_notes(self):
        text = (SCRIPT.parent.parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
        import repo_cloner
        self.assertTrue(notes.section(text, "v" + repo_cloner.__version__))


if __name__ == "__main__":
    unittest.main()
