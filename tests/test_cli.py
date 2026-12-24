from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from repo_cloner import core as app


class CliTests(unittest.TestCase):
    def test_version_prints_package_version_and_exits(self):
        output = io.StringIO()
        with patch("sys.argv", ["repo-cloner", "--version"]), redirect_stdout(output), \
                patch("repo_cloner.tui.TerminalUI") as ui:
            with self.assertRaises(SystemExit) as caught:
                app.main()
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"repo-cloner {app.__version__}")
        ui.assert_not_called()

    def test_status_rejects_dry_run_instead_of_ignoring_it(self):
        # --status never changes a worktree, so --dry-run would promise nothing more;
        # with --fetch it would even be wrong, because the fetch still runs.
        for extra in ([], ["--fetch"], ["--json"]):
            errors = io.StringIO()
            with patch("sys.argv", ["repo-cloner", "--status", "--dry-run", *extra]), \
                    redirect_stderr(errors), patch.object(app, "run") as run, \
                    self.assertRaises(SystemExit) as caught:
                app.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--dry-run cannot be combined with --status", errors.getvalue())
            run.assert_not_called()

    def test_dry_run_still_works_with_batch(self):
        with patch("sys.argv", ["repo-cloner", "--batch", "--dry-run", "--config", "batch.json"]), \
                patch.object(app, "run", return_value=0) as run:
            self.assertEqual(app.main(), 0)
        run.assert_called_once_with(Path("batch.json"), True, None, interactive=False)

    def test_offline_requires_status_and_rejects_fetch(self):
        for flags, message in (
            (["--offline"], "--offline requires --status"),
            (["--status", "--offline", "--fetch"], "--offline cannot be combined with --fetch"),
        ):
            errors = io.StringIO()
            with self.subTest(flags=flags), patch("sys.argv", ["repo-cloner", *flags]), \
                    redirect_stderr(errors), patch.object(app, "run") as run:
                with self.assertRaises(SystemExit) as caught:
                    app.main()
                self.assertEqual(caught.exception.code, 2)
                self.assertIn(message, errors.getvalue())
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
