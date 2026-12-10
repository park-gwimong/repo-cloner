"""Every way of starting the tool reaches the same code, also from a checkout that is not installed."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import repo_cloner
from repo_cloner import core

ROOT = Path(__file__).resolve().parent.parent


class EntryPointTests(unittest.TestCase):
    def version_from(self, *command, cwd=ROOT):
        result = subprocess.run([sys.executable, *command, "--version"], cwd=cwd, capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_the_launcher_file_runs_without_installing(self):
        expected = f"repo-cloner {repo_cloner.__version__}"
        self.assertEqual(self.version_from("repo_cloner.py"), expected)
        # Also from another folder, the way a scheduled task or a wrapper script starts it.
        with tempfile.TemporaryDirectory() as elsewhere:
            self.assertEqual(self.version_from(str(ROOT / "repo_cloner.py"), cwd=elsewhere), expected)

    def test_the_package_runs_as_a_module(self):
        self.assertEqual(self.version_from("-m", "repo_cloner"), f"repo-cloner {repo_cloner.__version__}")

    def test_the_command_starts_the_same_main(self):
        # pyproject.toml names repo_cloner:main for the repo-cloner command.
        with patch.object(core, "main", return_value=7) as main:
            self.assertEqual(repo_cloner.main(), 7)
        main.assert_called_once_with()

    def test_the_version_is_kept_in_one_place(self):
        self.assertEqual(repo_cloner.__version__, core.__version__)
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = {attr = "repo_cloner._version.__version__"}', project)
        self.assertIn('packages = ["repo_cloner"]', project)
        self.assertIn('repo-cloner = "repo_cloner:main"', project)

    def test_the_old_module_names_are_gone(self):
        # They were top-level modules of their own; an installed copy now holds one package.
        self.assertFalse((ROOT / "repo_cloner_tui.py").exists())
        self.assertFalse((ROOT / "repo_cloner_progress.py").exists())
        self.assertTrue((ROOT / "repo_cloner" / "__main__.py").is_file())


if __name__ == "__main__":
    unittest.main()
