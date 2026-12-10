from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import unittest
from unittest.mock import patch

from repo_cloner import core as app
from test_status import GitTestCase


class UnattendedBatchTests(GitTestCase):
    def setUp(self):
        super().setUp()
        self.dest = self.fixture.root / "dest"
        self.team = self.dest / "team"
        self.team.mkdir(parents=True)

    def batch(self, names=("target",), *, tty, **settings):
        config = self.fixture.root / "batch.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [{
            "name": "team", "provider": "git",
            "repositories": [{"name": n, "url": str(self.fixture.remote)} for n in names],
        }], **settings}), encoding="utf-8")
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
        # The same for HTTPS: a transfer stalled for a minute fails; a slow one that moves does not.
        self.assertEqual(kwargs["env"]["GIT_HTTP_LOW_SPEED_LIMIT"], "1")
        self.assertEqual(kwargs["env"]["GIT_HTTP_LOW_SPEED_TIME"], "60")
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        # Git draws its progress meter with carriage returns; keep it out of logs.
        self.assertNotIn("--progress", command)
        # The update path uses the same policy.
        code, output, calls = self.batch(tty=False)
        self.assertEqual(code, 0, output)
        updates = [kwargs for command, kwargs in calls if "fetch" in command]
        self.assertTrue(updates)
        self.assertTrue(all(kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0" for kwargs in updates))

    def test_own_https_stall_limits_are_kept(self):
        with patch.dict("os.environ", {"GIT_HTTP_LOW_SPEED_LIMIT": "500", "GIT_HTTP_LOW_SPEED_TIME": "300"}):
            code, output, calls = self.batch(tty=False)
        self.assertEqual(code, 0, output)
        (_command, kwargs), = self.clone_calls(calls)
        self.assertEqual(kwargs["env"]["GIT_HTTP_LOW_SPEED_LIMIT"], "500")
        self.assertEqual(kwargs["env"]["GIT_HTTP_LOW_SPEED_TIME"], "300")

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

    def test_fetch_all_is_read_from_the_configuration(self):
        self.batch(tty=False)
        target, writer = self.team / "target", self.fixture.writer
        self.fixture.git(writer, "checkout", "-b", "side")
        self.fixture.git(writer, "commit", "--allow-empty", "-m", "side")
        self.fixture.git(writer, "push", "origin", "side")

        def side():
            return self.fixture.git(target, "for-each-ref", "refs/remotes/origin/side").stdout

        self.run_config()
        self.assertEqual(side(), "")
        self.run_config(fetchAll=True, source={"fetchAll": False})
        self.assertEqual(side(), "")
        code, output = self.run_config(source={"fetchAll": True})
        self.assertEqual(code, 0, output)
        self.assertIn("unchanged=1", output)
        self.assertNotEqual(side(), "")
        for bad in ({"fetchAll": "yes"}, {"source": {"fetchAll": 1}}):
            with self.assertRaises(app.ClonerError):
                self.run_config(**bad)

    def test_jobs_process_repositories_side_by_side_with_the_same_results(self):
        names = ("one", "two", "three", "four")
        code, output, calls = self.batch(names, tty=True, jobs=3)
        self.assertEqual(code, 0, output)
        self.assertIn("Jobs: up to 3 repositories at a time", output)
        self.assertIn("cloned=4", output)
        self.assertIn("Progress: 4/4 (100%)", output)
        for name in names:
            self.assertTrue((self.team / name / ".git").exists(), name)
        clones = self.clone_calls(calls)
        self.assertEqual(len(clones), 4)
        for command, kwargs in clones:
            # Even on a terminal: prompts and meters from several processes would collide.
            self.assertNotIn("--progress", command)
            self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        # A second run updates them and reports problems in configuration order.
        (self.team / "three" / "scratch.txt").write_text("local\n", encoding="utf-8")
        (self.team / "blocked").write_text("a file\n", encoding="utf-8")
        self.fixture.push_change("remote\n")
        code, output, _ = self.batch(("blocked", *names), tty=False, jobs=4)
        self.assertEqual(code, 0, output)
        self.assertIn("updated=3", output)
        self.assertIn("skipped=2", output)
        tail = output[output.index("Needs attention (2):"):].splitlines()
        self.assertTrue(tail[1].startswith("SKIP  team/blocked | existing path is not a regular directory"))
        self.assertTrue(tail[2].startswith("SKIP  team/three | working tree or index has local changes"))

    def test_jobs_report_failures_and_keep_going(self):
        real = app.clone

        def flaky(repo, parent, dry_run):
            if repo.name == "two":
                raise app.ClonerError("Clone failed (CalledProcessError)")
            return real(repo, parent, dry_run)

        with patch.object(app, "clone", side_effect=flaky):
            code, output, _ = self.batch(("one", "two", "three"), tty=False, jobs=2)
        self.assertEqual(code, 1)
        self.assertIn("cloned=2", output)
        self.assertIn("failed=1", output)
        self.assertIn("FAIL  team/two | Clone failed (CalledProcessError)", output)

    def test_jobs_must_be_a_small_whole_number(self):
        for bad in (0, 17, 1.5, "4", True):
            with self.subTest(jobs=bad), self.assertRaises(app.ClonerError):
                self.batch(tty=False, jobs=bad)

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
