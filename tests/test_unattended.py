from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import repo_cloner as app
from test_status import GitTestCase


class UnattendedBatchTests(GitTestCase):
    def setUp(self):
        super().setUp()
        self.dest = self.fixture.root / "dest"
        self.team = self.dest / "team"
        self.team.mkdir(parents=True)

    def batch(self, names=("target",), *, tty):
        config = self.fixture.root / "batch.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [{
            "name": "team", "provider": "git",
            "repositories": [{"name": n, "url": str(self.fixture.remote)} for n in names],
        }]}), encoding="utf-8")
        calls = []
        real = subprocess.run

        def run(command, **kwargs):
            calls.append((list(command), kwargs))
            return real(command, **kwargs)

        class Stream(io.StringIO):
            def isatty(self):
                return tty

        stream = Stream()
        with patch.object(app.sys, "stdin", Stream()), redirect_stdout(stream), redirect_stderr(stream), \
                patch.object(app.subprocess, "run", side_effect=run):
            code = app.run(config)
        return code, stream.getvalue(), calls

    def clone_calls(self, calls):
        return [(command, kwargs) for command, kwargs in calls if command[:2] == ["git", "clone"]]

    def test_without_a_terminal_git_never_waits_for_a_prompt(self):
        code, output, calls = self.batch(tty=False)
        self.assertEqual(code, 0, output)
        (command, kwargs), = self.clone_calls(calls)
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(kwargs["env"]["GCM_INTERACTIVE"], "never")
        self.assertIn("BatchMode=yes", kwargs["env"]["GIT_SSH_COMMAND"])
        # A host that stops answering must end the run, not hang it.
        self.assertIn("ConnectTimeout=30", kwargs["env"]["GIT_SSH_COMMAND"])
        self.assertIn("ServerAliveInterval=15", kwargs["env"]["GIT_SSH_COMMAND"])
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        # Git draws its progress meter with carriage returns; keep it out of logs.
        self.assertNotIn("--progress", command)
        # The update path uses the same policy.
        code, output, calls = self.batch(tty=False)
        self.assertEqual(code, 0, output)
        updates = [kwargs for command, kwargs in calls if "fetch" in command]
        self.assertTrue(updates)
        self.assertTrue(all(kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0" for kwargs in updates))

    def test_with_a_terminal_prompts_and_progress_stay_as_before(self):
        code, output, calls = self.batch(tty=True)
        self.assertEqual(code, 0, output)
        (command, kwargs), = self.clone_calls(calls)
        self.assertNotIn("env", kwargs)
        self.assertNotIn("stdin", kwargs)
        self.assertIn("--progress", command)

    def test_no_heartbeat_lines_without_a_terminal(self):
        real_clone = app.clone

        def slow_clone(*args):
            # Longer than one heartbeat interval.
            self.assertFalse(app.threading.Event().wait(1.3))
            return real_clone(*args)

        with patch.object(app, "clone", side_effect=slow_clone):
            code, output, _ = self.batch(tty=False)
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count("RUNNING team/target"), 1)

    def test_skipped_and_failed_repositories_are_listed_again_at_the_end(self):
        self.batch(tty=False)
        (self.team / "target" / "scratch.txt").write_text("local\n", encoding="utf-8")
        (self.team / "blocked").write_text("a file where a clone should go\n", encoding="utf-8")
        code, output, _ = self.batch(names=("target", "blocked", "fine"), tty=False)
        self.assertEqual(code, 0, output)
        tail = output[output.index("Done:"):]
        self.assertIn("Needs attention (2):", tail)
        self.assertIn(f"SKIP  team/target | working tree or index has local changes | {self.team / 'target'}", tail)
        self.assertIn(f"SKIP  team/blocked | existing path is not a regular directory | {self.team / 'blocked'}", tail)
        self.assertNotIn("team/fine", tail)

    def test_failures_are_listed_again_and_clean_runs_have_no_recap(self):
        code, output, _ = self.batch(tty=False)
        self.assertNotIn("Needs attention", output)
        with patch.object(app, "clone", side_effect=app.ClonerError("Clone failed (CalledProcessError)")):
            code, output, _ = self.batch(names=("other",), tty=False)
        self.assertEqual(code, 1)
        tail = output[output.index("Done:"):]
        self.assertIn("Needs attention (1):", tail)
        self.assertIn("FAIL  team/other | Clone failed (CalledProcessError)", tail)


    def run_config(self, **settings):
        config = self.fixture.root / "batch.json"
        source = {"name": "team", "provider": "git",
                  "repositories": [{"name": "target", "url": str(self.fixture.remote)}],
                  **settings.pop("source", {})}
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [source], **settings}),
                          encoding="utf-8")
        return self.run_quiet(app.run, config)

    def test_allow_untracked_is_read_from_the_configuration(self):
        self.batch(tty=False)
        (self.team / "target" / "notes.txt").write_text("local\n", encoding="utf-8")
        self.fixture.push_change("remote\n")
        code, output = self.run_config()
        self.assertIn("skipped=1", output)
        code, output = self.run_config(allowUntracked=True, source={"allowUntracked": False})
        self.assertIn("skipped=1", output)
        code, output = self.run_config(source={"allowUntracked": True})
        self.assertEqual(code, 0, output)
        self.assertIn("updated=1", output)
        self.assertTrue((self.team / "target" / "notes.txt").exists())
        for bad in ({"allowUntracked": "yes"}, {"source": {"allowUntracked": 1}}):
            with self.assertRaises(app.ClonerError):
                self.run_config(**bad)

    def test_a_second_run_on_the_same_destination_is_refused(self):
        with app._run_lock(self.dest):
            with self.assertRaises(app.ClonerError) as raised:
                with app._run_lock(self.dest):
                    pass
            self.assertIn("Another repo-cloner run is using", str(raised.exception))
        # Released with the first run: the next one proceeds.
        with app._run_lock(self.dest):
            pass

    def test_only_a_real_run_takes_the_lock(self):
        lock = self.dest / app._LOCK_NAME
        config = self.fixture.root / "batch.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [{
            "name": "team", "provider": "git",
            "repositories": [{"name": "target", "url": str(self.fixture.remote)}],
        }]}), encoding="utf-8")
        self.run_quiet(app.run, config, True)
        self.run_quiet(app.run, config, status=True)
        self.assertFalse(lock.exists())
        self.batch(tty=False)
        self.assertTrue(lock.exists())
        # The lock file is not reported as something on disk outside the configuration.
        code, output = self.run_quiet(app.run, config, status=True)
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
