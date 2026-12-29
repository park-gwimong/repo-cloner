from concurrent.futures import Future
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import patch

from repo_cloner import core as app
from test_repo_cloner import GitFixture


LOCAL_REFS = ["for-each-ref",
              "--format=%(objectname) %(objecttype) %(upstream:trackshort) %(upstream) %(refname)",
              "refs/heads", "refs/stash", "refs/remotes"]
CHANGED_FILES = ["status", "--porcelain=v1", "-z", "--untracked-files=normal"]


class GitTestCase(unittest.TestCase):
    def setUp(self):
        self.fixture = GitFixture()
        self.addCleanup(self.fixture.close)
        env = patch.dict("os.environ", self.fixture.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        identity = patch.object(app, "_remote_identity", side_effect=self.local_identity)
        identity.start()
        self.addCleanup(identity.stop)

    @staticmethod
    def local_identity(value):
        return ("local", os.path.normcase(os.path.normpath(os.path.abspath(value))))

    def run_quiet(self, func, *args, **kwargs):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            result = func(*args, **kwargs)
        return result, output.getvalue()

    def git_commands(self):
        """Record every Git command the tool runs while the returned patch is active."""
        commands = []
        real = app._run_git_process

        def spy(command, **kwargs):
            commands.append(command)
            return real(command, **kwargs)
        return commands, patch.object(app, "_run_git_process", side_effect=spy)

    def assert_queries_once(self, commands):
        args = [cmd[cmd.index("--no-optional-locks") + 1:] for cmd in commands]
        self.assertEqual(sum("--show-toplevel" in cmd for cmd in args), 1)
        self.assertEqual(sum("HEAD^{commit}" in cmd for cmd in args), 1)
        # Equal tips and a pushed branch need no additional history walks.
        self.assertFalse(any("--left-right" in cmd for cmd in args))
        self.assertFalse(any(cmd[:4] == ["rev-list", "--count", "HEAD", "--not"] for cmd in args))
        self.assertFalse(any("--branches" in cmd for cmd in args))
        self.assertEqual([cmd for cmd in args if "refs/heads" in cmd], [LOCAL_REFS])
        self.assertEqual([cmd for cmd in args if "refs/stash" in cmd or cmd[0] == "stash"],
                         [LOCAL_REFS])

    def fail_git(self, args, code=128, stderr=""):
        real = app._run_git_process

        def run(command, **kwargs):
            if command[-len(args):] != args:
                return real(command, **kwargs)
            result = subprocess.CompletedProcess(command, code, "", stderr)
            if kwargs["check"]:
                result.check_returncode()
            return result
        return patch.object(app, "_run_git_process", side_effect=run)

    def lose_head_commit(self):
        return self.fixture.lose_head_commit(self.target)

    def create_unreadable_heads(self):
        oid = self.lose_head_commit()
        self.fixture.git(self.team, "clone", str(self.fixture.remote), "bad-ref")
        ref = self.team / "bad-ref" / ".git" / "refs" / "heads" / "main"
        ref.write_text("a" * len(oid) + "\n", encoding="ascii")


class StatusTests(GitTestCase):
    def setUp(self):
        super().setUp()
        # A destination folder that holds only configured clones.
        self.dest = self.fixture.root / "dest"
        self.team = self.dest / "team"
        self.target = self.team / "target"
        self.team.mkdir(parents=True)
        self.fixture.git(self.team, "clone", "--branch", "main", str(self.fixture.remote), str(self.target))
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(self.target, "config", key, value)

    def head(self):
        return self.fixture.git(self.target, "rev-parse", "HEAD").stdout.strip()

    def status(self, names=("target",), **source):
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [{
            "name": "team", "provider": "git",
            "repositories": [{"name": n, "url": str(self.fixture.remote)} for n in names], **source,
        }]}), encoding="utf-8")
        return self.run_quiet(app.run, config, status=True)

    def line(self, output, name):
        return next(line for line in output.splitlines() if f"/{name} |" in line)

    def test_clean_repository_is_in_sync_and_nothing_changes(self):
        head = self.head()
        fetch_head = self.target / ".git" / "FETCH_HEAD"
        self.fixture.push_change("remote only\n")
        code, output = self.status()
        self.assertEqual(code, 0)
        # No fetch: the new remote commit is not seen, and no Git state is written.
        self.assertTrue(self.line(output, "target").startswith("OK "))
        self.assertIn("In sync", output)
        self.assertEqual(self.head(), head)
        self.assertFalse(fetch_head.exists())

    def test_clean_repository_reuses_branch_stash_and_root_checks(self):
        commands, spying = self.git_commands()
        with spying:
            self.assertEqual(self.json_report()[0], 0)
        self.assert_queries_once(commands)

    def test_behind_ahead_and_diverged_use_the_last_fetch(self):
        self.fixture.push_change("two\n")
        self.fixture.git(self.target, "fetch")
        code, output = self.status()
        self.assertEqual(code, 1)
        self.assertIn("BEHIND", self.line(output, "target"))
        self.assertIn("1 commit(s) behind", output)
        self.assertNotIn("other branch(es) behind", output)

        (self.target / "local.txt").write_text("x", encoding="utf-8")
        self.fixture.git(self.target, "add", "local.txt")
        self.fixture.git(self.target, "commit", "-m", "local")
        _, output = self.status()
        self.assertIn("DIVERGED", self.line(output, "target"))

        self.fixture.git(self.target, "merge", "--no-edit", "origin/main")
        _, output = self.status()
        self.assertIn("AHEAD", self.line(output, "target"))
        self.assertIn("not pushed", output)

    def commit(self, name):
        (self.target / f"{name}.txt").write_text(name, encoding="utf-8")
        self.fixture.git(self.target, "add", f"{name}.txt")
        self.fixture.git(self.target, "commit", "-m", name)

    def commit_on_branch(self, branch):
        self.fixture.git(self.target, "switch", "-c", branch)
        self.commit(branch)
        self.fixture.git(self.target, "switch", "main")

    def test_unpushed_commits_on_other_branches_are_ahead(self):
        self.commit_on_branch("feature")
        code, output = self.status()
        self.assertEqual(code, 1)
        self.assertTrue(self.line(output, "target").startswith("AHEAD "))
        self.assertIn("1 unpushed commit(s) on other branches: feature", output)

    def test_new_branch_without_commits_stays_ok(self):
        self.fixture.git(self.target, "branch", "empty")
        code, output = self.status()
        self.assertEqual(code, 0)
        self.assertTrue(self.line(output, "target").startswith("OK "))

    def test_other_branches_behind_are_informational_online_and_offline(self):
        for name in ("a1", "a2", "a3", "a4", "a5"):
            self.fixture.git(self.target, "branch", "--track", name, "origin/main")
        self.fixture.push_change("two\n")
        self.fixture.git(self.target, "fetch")
        self.fixture.git(self.target, "merge", "--ff-only", "origin/main")
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        for offline in (False, True):
            with self.subTest(offline=offline):
                report = io.StringIO()
                code, _ = self.run_quiet(app.run, config, status=True, offline=offline, json_out=report)
                self.assertEqual(code, 0)
                entry, = json.loads(report.getvalue())["entries"]
                self.assertEqual(entry["state"], "ok")
                self.assertEqual(entry["detail"], "up to date; 5 other branch(es) behind upstream: a1, a2, a3, +2 more")
                self.assertEqual(set(entry), {"name", "path", "state", "detail", "localWork"})

    def test_current_branch_commits_are_not_counted_twice(self):
        self.commit("local")
        self.fixture.git(self.target, "branch", "copy")
        _, output = self.status()
        self.assertIn("1 local commit(s) not pushed", output)
        self.assertNotIn("other branches", output)

    def test_behind_with_unpushed_branch_is_ahead(self):
        self.fixture.push_change("two\n")
        self.fixture.git(self.target, "fetch")
        self.commit_on_branch("feature")
        _, output = self.status()
        line = self.line(output, "target")
        self.assertTrue(line.startswith("AHEAD "))
        self.assertIn("behind", line)
        self.assertIn("other branches: feature", line)

    def test_many_unpushed_branches_are_summarized(self):
        for name in ("a1", "a2", "a3", "a4", "a5"):
            self.commit_on_branch(name)
        _, output = self.status()
        self.assertIn("5 unpushed commit(s) on other branches: a1, a2, a3, +2 more", output)

    def test_commits_without_remote_tracking_ref_are_ahead(self):
        # Cloning an empty remote sets an upstream but creates no tracking ref.
        empty = self.fixture.root / "empty.git"
        self.fixture.git(self.fixture.root, "init", "--bare", "-b", "main", str(empty))
        target = self.team / "fresh"
        self.fixture.git(self.team, "clone", str(empty), str(target))
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(target, "config", key, value)
        (target / "a.txt").write_text("a", encoding="utf-8")
        self.fixture.git(target, "add", "a.txt")
        self.fixture.git(target, "commit", "-m", "a")
        state, detail, counts = app._inspect(app.Repository("fresh", str(empty)), target)
        self.assertEqual(state, "ahead")
        self.assertIn("1 unpushed commit(s) on local branches: main", detail)
        self.assertEqual(counts["unpushedCommits"], 1)
        self.assertEqual(counts["otherBranchCommits"], 0)

    def test_ahead_from_other_branch_says_current_branch_is_up_to_date(self):
        self.commit_on_branch("feature")
        _, output = self.status()
        self.assertIn("| current branch up to date; 1 unpushed", self.line(output, "target"))

    def test_unprintable_branch_names_are_escaped(self):
        self.commit_on_branch("esc\u009bx")
        # A branch name that is not valid UTF-8; packed-refs avoids file-name limits.
        oid = self.fixture.git(self.target, "rev-parse", "esc\u009bx").stdout.strip()
        packed = self.target / ".git" / "packed-refs"
        lines = packed.read_bytes().splitlines() if packed.exists() else []
        lines = [line for line in lines if not line.startswith(b"#")]  # drop the "sorted" header
        packed.write_bytes(b"\n".join([*lines, oid.encode() + b" refs/heads/bad\xffname", b""]))
        notes, _ = app._local_only_work(self.target, ahead=0)
        text = "; ".join(notes)
        text.encode("ascii")  # nothing a narrow console codec could fail on
        self.assertIn("esc?x", text)

    def test_stash_warns(self):
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.fixture.git(self.target, "stash")
        code, output = self.status()
        self.assertEqual(code, 1)
        self.assertTrue(self.line(output, "target").startswith("WARN "))
        self.assertIn("1 stash entry exists only on this PC", output)

    def test_skip_also_reports_stash_and_other_branches(self):
        self.commit_on_branch("feature")
        (self.target / "file.txt").write_text("stashed\n", encoding="utf-8")
        self.fixture.git(self.target, "stash")
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        code, output = self.status()
        self.assertEqual(code, 1)
        line = self.line(output, "target")
        self.assertTrue(line.startswith("SKIP "))
        self.assertIn("local changes", line)
        self.assertIn("1 unpushed commit(s) on local branches: feature", line)
        self.assertIn("1 stash entry exists only on this PC", line)

    def test_skip_inside_another_repository_reports_nothing_extra(self):
        # The source folder is itself a repository with local-only work;
        # an empty configured folder inside it must not report that work.
        self.fixture.git(self.team, "init", "-b", "main")
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(self.team, "config", key, value)
        (self.team / "outer.txt").write_text("outer", encoding="utf-8")
        self.fixture.git(self.team, "add", "outer.txt")
        self.fixture.git(self.team, "commit", "-m", "outer")
        self.fixture.git(self.team, "switch", "-c", "outer-feature")
        (self.team / "outer.txt").write_text("feature", encoding="utf-8")
        self.fixture.git(self.team, "commit", "-am", "feature")
        (self.team / "target2").mkdir()
        _, output = self.status(names=("target", "target2"))
        line = self.line(output, "target2")
        self.assertTrue(line.startswith("SKIP "))
        self.assertNotIn("other branches", line)
        self.assertNotIn("stash", line)

    def test_skip_reasons_match_update_checks(self):
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        commands, spying = self.git_commands()
        with spying:
            code, output = self.status()
        self.assertEqual(code, 1)
        self.assertIn("SKIP", self.line(output, "target"))
        self.assertIn("local changes", output)
        self.assertFalse(any(cmd[-4:] == ["rev-parse", "-q", "--verify", "HEAD"] for cmd in commands))

    def test_skip_after_the_head_check_keeps_the_counts(self):
        self.fixture.git(self.target, "branch", "--unset-upstream")
        for changed, reason in ((0, "missing or ambiguous upstream configuration"),
                                (1, "working tree or index has local changes")):
            if changed:
                (self.target / "draft.txt").touch()
            with self.subTest(reason=reason):
                entry, = self.json_entries()
                self.assertEqual(entry["state"], "skip")
                self.assertEqual(entry["detail"], f"{reason}; batch will skip it")
                self.assertEqual(entry["localWork"]["unpushedCommits"], 0)
                self.assertEqual(entry["localWork"]["changedFiles"], changed)

    def test_unreadable_head_commits_are_errors(self):
        self.create_unreadable_heads()
        code, entries = self.json_report("bad-ref")
        self.assertEqual(code, 1)
        self.assertEqual([e["name"] for e in entries], ["team/target", "team/bad-ref"])
        for entry in entries:
            with self.subTest(name=entry["name"]):
                self.assertEqual(entry["state"], "error")
                self.assertEqual(entry["detail"], "HEAD names a commit that cannot be read")
                self.assertNotIn("localWork", entry)

    def test_unreadable_detached_head_is_an_error(self):
        self.fixture.git(self.target, "switch", "--detach")
        self.lose_head_commit()
        code, (entry,) = self.json_report()
        self.assertEqual(code, 1)
        self.assertEqual((entry["state"], entry["detail"]), ("error", "HEAD names a commit that cannot be read"))
        self.assertNotIn("localWork", entry)

    def test_fetch_does_not_add_a_note_to_an_unreadable_head(self):
        self.lose_head_commit()
        code, output = self.fetch_status(fetchAll=True)
        self.assertEqual(code, 1)
        self.assertEqual(self.line(output, "target"),
                         f"ERROR    team/target | HEAD names a commit that cannot be read | {self.target}")
        self.assertFalse((self.target / ".git" / "FETCH_HEAD").exists())

    def test_inspection_exception_is_an_error_for_that_repository(self):
        for name in ("_inspect", "_worktree_notes"):
            real = getattr(app, name)

            def failing(*args, _real=real, **kwargs):
                if self.target in args:
                    raise RuntimeError("cannot inspect target")
                return _real(*args, **kwargs)

            with self.subTest(function=name), patch.object(app, name, side_effect=failing):
                code, entries = self.json_report("new-one")
                self.assertEqual(code, 1)
                self.assertEqual([(entry["name"], entry["state"]) for entry in entries],
                                 [("team/target", "error"), ("team/new-one", "missing")])
                self.assertEqual(entries[0]["detail"], "cannot inspect target")
                self.assertNotIn("localWork", entries[0])

    def test_unborn_head_is_skipped_unless_the_head_check_fails(self):
        self.fixture.git(self.target, "switch", "--orphan", "unborn")
        code, (entry,) = self.json_report()
        self.assertEqual(code, 1)
        self.assertEqual(entry["state"], "skip")
        self.assertEqual(entry["detail"], "HEAD has no commit; batch will skip it")
        self.assertEqual(entry["localWork"]["unpushedCommits"], 0)
        with self.fail_git(["rev-parse", "-q", "--verify", "HEAD"]):
            entry, = self.json_entries()
        self.assertEqual(entry["state"], "error")
        self.assertEqual(entry["detail"], "Git command failed (exit 128)")
        self.assertNotIn("localWork", entry)

    def test_missing_extra_and_partial_entries(self):
        self.fixture.git(self.team, "init", str(self.team / "stray"))
        (self.team / ".clone-abc123").mkdir()
        (self.team / "plain-folder").mkdir()
        code, output = self.status(names=("target", "new-one"))
        self.assertEqual(code, 1)
        self.assertIn("MISSING", self.line(output, "new-one"))
        self.assertIn("EXTRA", self.line(output, "stray"))
        self.assertIn("PARTIAL", self.line(output, ".clone-abc123"))
        self.assertNotIn("plain-folder", output)
        self.assertIn("missing=1", output)

    def status_with(self, sources):
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": sources}), encoding="utf-8")
        return self.run_quiet(app.run, config, status=True)

    def team_source(self, **extra):
        return {"name": "team", "provider": "git",
                "repositories": [{"name": "target", "url": str(self.fixture.remote)}], **extra}

    def test_top_level_reports_unconfigured_folders_with_repositories(self):
        self.fixture.git(self.dest, "init", str(self.dest / "loose-repo"))
        (self.dest / "old-layout" / "company").mkdir(parents=True)
        self.fixture.git(self.dest, "init", str(self.dest / "old-layout" / "company" / "api"))
        self.fixture.git(self.dest, "init", str(self.dest / "old-layout" / "web"))
        (self.dest / "notes").mkdir()
        (self.dest / ".cache").mkdir()
        self.fixture.git(self.dest, "init", str(self.dest / ".cache" / "hidden-repo"))
        # A configured source whose filter matches nothing still owns its folder.
        (self.dest / "quiet").mkdir()
        self.fixture.git(self.dest, "init", str(self.dest / "quiet" / "kept"))
        code, output = self.status_with([self.team_source(), {
            "name": "quiet", "provider": "git", "include": ["nothing-*"],
            "repositories": [{"name": "kept", "url": str(self.fixture.remote)}]}])
        self.assertEqual(code, 1)
        self.assertIn("EXTRA    loose-repo | Git repository not in this configuration", output)
        self.assertIn("EXTRA    old-layout | folder not used by this configuration (2 Git repositories inside)", output)
        for quiet in ("notes", ".cache", "hidden-repo", "EXTRA    quiet", "EXTRA    team"):
            self.assertNotIn(quiet, output)
        self.assertIn("extra=2", output)

    def commit_in(self, repo, name="note.txt"):
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(repo, "config", key, value)
        (repo / name).write_text("work\n", encoding="utf-8")
        self.fixture.git(repo, "add", name)
        self.fixture.git(repo, "commit", "-m", "local work")

    def test_extra_repositories_report_work_that_exists_only_here(self):
        # A repository outside the configuration is the one most likely to exist on no other PC.
        stray = self.team / "stray"
        self.fixture.git(self.team, "init", str(stray))
        self.commit_in(stray)
        (stray / "draft.txt").write_text("not committed\n", encoding="utf-8")
        empty = self.team / "empty-extra"
        self.fixture.git(self.team, "init", str(empty))
        loose = self.dest / "loose-repo"
        self.fixture.git(self.dest, "init", str(loose))
        self.commit_in(loose)
        code, output = self.status_with([self.team_source()])
        self.assertEqual(code, 1)
        line = self.line(output, "stray")
        self.assertIn("Git repository not in this configuration; uncommitted changes; "
                      "1 unpushed commit(s) on local branches:", line)
        self.assertTrue(self.line(output, "empty-extra").rstrip().endswith(
            f"Git repository not in this configuration | {empty}"))
        self.assertIn("EXTRA    loose-repo | Git repository not in this configuration; "
                      "1 unpushed commit(s) on local branches:", output)

    def test_unconfigured_folder_lists_inner_repositories_with_local_only_work(self):
        old = self.dest / "old-layout"
        (old / "company").mkdir(parents=True)
        api, web = old / "company" / "api", old / "web"
        self.fixture.git(self.dest, "init", str(api))
        self.fixture.git(self.dest, "init", str(web))
        (api / "draft.txt").write_text("not committed\n", encoding="utf-8")
        code, output = self.status_with([self.team_source()])
        self.assertEqual(code, 1)
        self.assertIn("EXTRA    old-layout | folder not used by this configuration "
                      "(2 Git repositories inside; 1 with local-only work)", output)
        self.assertIn(f"         old-layout/company/api | uncommitted changes | {api}", output)
        self.assertNotIn("old-layout/web |", output)
        # The folder is still one entry in the summary.
        self.assertIn("extra=1", output)

    def old_copy(self, path):
        """A clone of the configured remote under another name, as a rename leaves behind."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fixture.git(path.parent, "clone", "--branch", "main", str(self.fixture.remote), str(path))
        return path

    def test_extra_with_the_history_of_a_configured_repository_names_it(self):
        old = self.old_copy(self.team / "old-name")
        self.commit_in(old)
        unrelated = self.team / "unrelated"
        self.fixture.git(self.team, "init", str(unrelated))
        self.commit_in(unrelated)
        code, output = self.status_with([self.team_source()])
        self.assertEqual(code, 1)
        line = self.line(output, "old-name")
        self.assertIn("EXTRA    team/old-name | Git repository not in this configuration; "
                      "shares history with team/target (old name or a second copy?); "
                      "1 unpushed commit(s) on local branches:", line)
        self.assertNotIn("shares history", self.line(output, "unrelated"))
        # Still an EXTRA: the hint changes no state, count or exit code.
        self.assertIn("extra=2", output)

    def test_top_level_repositories_and_old_layouts_get_the_hint(self):
        self.old_copy(self.dest / "loose-copy")
        old = self.dest / "old-layout"
        self.old_copy(old / "company" / "target")
        self.fixture.git(self.dest, "init", str(old / "web"))
        code, output = self.status_with([self.team_source()])
        self.assertIn("EXTRA    loose-copy | Git repository not in this configuration; "
                      "shares history with team/target (old name or a second copy?)", output)
        self.assertIn("EXTRA    old-layout | folder not used by this configuration "
                      "(2 Git repositories inside; 1 matching configured repositories)", output)
        # Listed even without local-only work, because the hint says where its copy lives now.
        self.assertIn(f"         old-layout/company/target | shares history with team/target "
                      f"(old name or a second copy?) | {old / 'company' / 'target'}", output)
        self.assertNotIn("old-layout/web |", output)

    def test_no_hint_when_several_configured_repositories_share_the_history(self):
        # A fork configured next to its upstream: the old copy could belong to either.
        self.old_copy(self.team / "fork")
        self.old_copy(self.team / "old-name")
        code, output = self.status(names=("target", "fork"))
        self.assertNotIn("shares history", output)

    def test_hint_is_in_the_json_report(self):
        self.old_copy(self.team / "old-name")
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        report = io.StringIO()
        self.run_quiet(app.run, config, status=True, json_out=report)
        entries = {entry["name"]: entry for entry in json.loads(report.getvalue())["entries"]}
        self.assertEqual(entries["team/old-name"]["sameHistoryAs"], "team/target")
        self.assertNotIn("sameHistoryAs", entries["team/target"])

    # A repository renamed on the remote that this PC has not cloned under the new name yet:
    # the configuration lists it as MISSING and the old folder is an EXTRA.

    def renamed_remote(self):
        """A second remote with a history of its own, and the clone that pushes to it."""
        root = self.fixture.root
        remote, writer = root / "renamed.git", root / "renamed-writer"
        self.fixture.git(root, "init", "--bare", str(remote))
        self.fixture.git(root, "init", str(writer))
        self.fixture.git(writer, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit_in(writer, "renamed.txt")
        self.fixture.git(writer, "remote", "add", "origin", str(remote))
        self.fixture.git(writer, "push", "-u", "origin", "main")
        self.fixture.git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
        return remote, writer

    def renamed_status(self, remote, *, fetch=True, names=("new-name",), json_out=None):
        source = self.team_source()
        source["repositories"] += [{"name": name, "url": str(remote)} for name in names]
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [source]}), encoding="utf-8")
        return self.run_quiet(app.run, config, status=True, fetch=fetch, json_out=json_out)

    def clone_of(self, remote, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fixture.git(path.parent, "clone", "--branch", "main", str(remote), str(path))
        return path

    MISSING_HINT = "shares history with team/new-name, which is not cloned yet (old name?)"

    def test_fetch_names_the_missing_repository_an_extra_was_cloned_from(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        code, output = self.renamed_status(remote)
        self.assertEqual(code, 1)
        self.assertIn(f"EXTRA    team/old-name | Git repository not in this configuration; {self.MISSING_HINT}",
                      self.line(output, "old-name"))
        self.assertIn("MISSING  team/new-name | not cloned yet; batch will clone it", output)
        # The hint changes no state or count.
        self.assertIn("missing=1", output)
        self.assertIn("extra=1", output)

    def test_missing_remotes_are_asked_only_with_fetch(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        commands, spying = self.git_commands()
        with spying:
            code, output = self.renamed_status(remote, fetch=False)
        self.assertNotIn("shares history", output)
        self.assertFalse([command for command in commands if "ls-remote" in command])

    def test_missing_remotes_are_not_asked_without_an_unexplained_extra(self):
        remote, _ = self.renamed_remote()
        # This copy is explained by a repository that is already cloned, so nothing is left to ask.
        self.old_copy(self.team / "old-name")
        commands, spying = self.git_commands()
        with spying:
            code, output = self.renamed_status(remote)
        self.assertIn("shares history with team/target (old name or a second copy?)", self.line(output, "old-name"))
        self.assertFalse([command for command in commands if "ls-remote" in command])

    def test_hint_survives_new_commits_when_a_tag_still_points_into_the_copy(self):
        remote, writer = self.renamed_remote()
        self.fixture.git(writer, "tag", "v1")
        self.fixture.git(writer, "push", "origin", "v1")
        self.clone_of(remote, self.team / "old-name")
        self.commit_in(writer, "later.txt")
        self.fixture.git(writer, "push", "origin", "main")
        code, output = self.renamed_status(remote)
        self.assertIn(self.MISSING_HINT, self.line(output, "old-name"))

    def test_no_hint_when_every_advertised_ref_is_newer_than_the_copy(self):
        # Nothing on disk proves the link without downloading history, so nothing is claimed.
        remote, writer = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        self.commit_in(writer, "later.txt")
        self.fixture.git(writer, "push", "origin", "main")
        code, output = self.renamed_status(remote)
        self.assertNotIn("shares history", output)

    def test_no_hint_when_several_missing_repositories_match(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        code, output = self.renamed_status(remote, names=("new-name", "mirror"))
        self.assertNotIn("shares history", output)

    def test_missing_remote_that_cannot_be_reached_gives_no_hint_and_no_error(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        code, output = self.renamed_status(self.fixture.root / "gone.git")
        self.assertEqual(code, 1)
        self.assertNotIn("shares history", output)
        self.assertIn("error=0", output)
        self.assertIn("EXTRA    team/old-name | Git repository not in this configuration", output)

    def test_missing_hint_reaches_top_level_copies_and_the_json_report(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.dest / "loose-copy")
        report = io.StringIO()
        code, output = self.renamed_status(remote, json_out=report)
        entries = {entry["name"]: entry for entry in json.loads(report.getvalue())["entries"]}
        self.assertEqual(entries["loose-copy"]["sameHistoryAs"], "team/new-name")
        self.assertIn(self.MISSING_HINT, entries["loose-copy"]["detail"])
        self.assertEqual(entries["team/new-name"]["state"], "missing")

    def test_a_partial_clone_is_never_asked_for_objects_it_might_download(self):
        # Looking up a commit in a partial clone can fetch it from its remote: that would change the copy.
        remote, _ = self.renamed_remote()
        copy = self.clone_of(remote, self.team / "old-name")
        self.fixture.git(copy, "config", "remote.origin.promisor", "true")
        commands, spying = self.git_commands()
        with spying:
            code, output = self.renamed_status(remote)
        self.assertNotIn("shares history", output)
        self.assertFalse([command for command in commands if "cat-file" in command])

    def test_asking_missing_remotes_never_waits_for_a_prompt_even_at_a_terminal(self):
        remote, _ = self.renamed_remote()
        self.clone_of(remote, self.team / "old-name")
        seen = []
        real = app.subprocess.run

        def spy(command, **kwargs):
            if "ls-remote" in command:
                seen.append(kwargs.get("env") or {})
            return real(command, **kwargs)
        # At a terminal the fetch itself may prompt; the hint is not worth a question.
        with patch.object(app.subprocess, "run", side_effect=spy), \
                patch.object(app, "_is_terminal", return_value=True):
            code, output = self.renamed_status(remote)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].get("GIT_TERMINAL_PROMPT"), "0")
        self.assertIn(self.MISSING_HINT, output)

    def test_linked_worktrees_of_a_configured_repository_are_not_extra(self):
        # Agents and people add worktrees next to a clone; they are part of it, not drift.
        self.fixture.git(self.target, "worktree", "add", "-b", "feature", str(self.team / "target-feature"))
        self.fixture.git(self.target, "worktree", "add", "--detach", str(self.dest / "loose-worktree"))
        code, output = self.status()
        self.assertEqual(code, 0, output)
        self.assertNotIn("EXTRA", output)
        self.assertNotIn("shares history", output)
        self.assertIn("OK       team/target |", output)

    def test_uncommitted_changes_in_a_linked_worktree_warn_on_its_repository(self):
        elsewhere = self.fixture.root / "agent-worktrees" / "task"
        self.fixture.git(self.target, "worktree", "add", "--detach", str(elsewhere))
        clean = self.team / "target-clean"
        self.fixture.git(self.target, "worktree", "add", "--detach", str(clean))
        (elsewhere / "draft.txt").write_text("not committed\n", encoding="utf-8")
        code, output = self.status()
        self.assertEqual(code, 1)
        line = self.line(output, "target")
        self.assertTrue(line.startswith("WARN     team/target | up to date; "
                                        "uncommitted changes in 1 linked worktree(s): "), line)
        self.assertIn(str(elsewhere.name), line)
        self.assertNotIn("target-clean", line)

    def test_configured_histories_are_not_read_without_an_extra(self):
        calls = []
        real = app._root_commits

        def spy(target):
            calls.append(target)
            return real(target)
        with patch.object(app, "_root_commits", side_effect=spy):
            code, _ = self.status()
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])

    def test_top_level_check_is_skipped_when_a_listing_fails(self):
        self.fixture.git(self.dest, "init", str(self.dest / "unknown"))
        real = app.repositories

        def listing(source, protocol):
            if source["name"] == "broken":
                raise app.ClonerError("API HTTP 503")
            return real(source, protocol)
        with patch.object(app, "repositories", side_effect=listing):
            code, output = self.status_with([self.team_source(), {
                "name": "broken", "provider": "github", "organization": "o"}])
        self.assertEqual(code, 1)
        self.assertIn("Top-level check skipped", output)
        self.assertNotIn("EXTRA    unknown", output)

    def test_lfs_repository_warns_when_git_lfs_is_missing(self):
        (self.fixture.writer / ".gitattributes").write_text("*.bin filter=lfs diff=lfs merge=lfs -text\n",
                                                            encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", ".gitattributes")
        self.fixture.git(self.fixture.writer, "commit", "-m", "lfs")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        self.fixture.git(self.target, "pull", "--ff-only")
        with patch.object(app, "_lfs_installed", return_value=False):
            code, output = self.status()
        self.assertEqual(code, 1)
        self.assertIn("WARN", self.line(output, "target"))
        self.assertIn("git lfs pull", output)
        with patch.object(app, "_lfs_installed", return_value=True):
            self.assertEqual(self.status()[0], 0)

    def test_repository_fsmonitor_command_is_never_run(self):
        # A command in the repository's own config must not run during checks or updates.
        self.fixture.push_change("two\n")
        self.fixture.git(self.target, "fetch")
        # Set after the helper's own fetch, which would run the command itself.
        sentinel = self.fixture.root / "fsmonitor ran.txt"
        self.fixture.git(self.target, "config", "core.fsmonitor",
                         f"echo ran >> '{sentinel.as_posix()}'")
        code, output = self.status()
        self.assertIn("BEHIND", self.line(output, "target"))
        result, _ = self.run_quiet(app.clone, app.Repository("target", str(self.fixture.remote)), self.team, False)
        self.assertEqual(result, "updated")
        self.assertFalse(sentinel.exists())

    def test_fetch_sees_new_remote_commits_without_changing_the_worktree(self):
        head = self.head()
        self.fixture.push_change("remote only\n")
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        code, output = self.run_quiet(app.run, config, status=True, fetch=True)
        self.assertEqual(code, 1)
        self.assertIn("BEHIND", self.line(output, "target"))
        self.assertEqual(self.head(), head)
        # batch then fast-forwards from what was fetched.
        result, _ = self.run_quiet(app.clone, app.Repository("target", str(self.fixture.remote)), self.team, False)
        self.assertEqual(result, "updated")

    def test_fetch_failure_is_a_warning_and_keeps_the_last_fetch(self):
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        real = app._git

        def failing(target, args, *rest, **kwargs):
            if args[0] == "fetch":
                raise app.ClonerError("Git command failed (exit 128)")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=failing):
            code, output = self.run_quiet(app.run, config, status=True, fetch=True)
        self.assertEqual(code, 1)
        line = self.line(output, "target")
        self.assertTrue(line.startswith("WARN "))
        self.assertIn("fetch failed (Git command failed (exit 128)); comparison uses the last fetch", line)

    def fetch_three(self, jobs):
        source = self.team_source()
        for name in ("zulu", "alpha"):
            self.clone_of(self.fixture.remote, self.team / name)
            source["repositories"].append({"name": name, "url": str(self.fixture.remote)})
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [source], "jobs": jobs}),
                          encoding="utf-8")
        report = io.StringIO()
        code, _ = self.run_quiet(app.run, config, status=True, fetch=True, json_out=report)
        return code, json.loads(report.getvalue())["entries"]

    def test_fetch_runs_in_parallel_with_jobs(self):
        barrier = threading.Barrier(3, timeout=5)

        def fetch_together(repo, target):
            barrier.wait()
            self.assertEqual(target, self.team / repo.name)
            self.assertEqual(app._unattended.get(), {})

        with patch.object(app, "_is_terminal", return_value=True), \
                patch.object(app, "_fetch_tracking", side_effect=fetch_together) as fetch:
            code, entries = self.fetch_three(jobs=3)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(code, 0, entries)
        self.assertEqual([entry["name"] for entry in entries], ["team/target", "team/zulu", "team/alpha"])
        self.assertIsNone(app._unattended.get())

    def test_fetch_exception_becomes_warn_for_that_repository(self):
        self.check_fetch_exception(jobs=1)

    def test_parallel_fetch_exception_becomes_warn_for_that_repository(self):
        self.check_fetch_exception(jobs=3)

    def check_fetch_exception(self, jobs):
        def failing(repo, target):
            if repo.name == "zulu":
                raise OSError("cannot fetch zulu")

        with patch.object(app, "_fetch_tracking", side_effect=failing):
            code, entries = self.fetch_three(jobs=jobs)
        self.assertEqual(code, 1)
        self.assertEqual([(entry["name"], entry["state"]) for entry in entries],
                         [("team/target", "ok"), ("team/zulu", "warn"), ("team/alpha", "ok")])
        self.assertIn("fetch failed (OSError); comparison uses the last fetch", entries[1]["detail"])

    def test_parallel_fetch_interrupt_cancels_queued_fetch(self):
        busy = threading.Barrier(3, timeout=5)
        release = threading.Event()

        class Pool(app.ThreadPoolExecutor):
            def submit(self, *args, **kwargs):
                future = super().submit(*args, **kwargs)
                future.add_done_callback(lambda _: release.set())
                return future

        def fetch(repo, target):
            # Keep both workers busy until cancellation of the queued fetch releases them.
            if repo.name != "alpha":
                busy.wait()
                release.wait(5)

        def interrupt():
            busy.wait()
            raise KeyboardInterrupt

        with patch.object(app, "ThreadPoolExecutor", Pool), \
                patch.object(Future, "result", side_effect=interrupt), \
                patch.object(app, "_fetch_tracking", side_effect=fetch) as tracking, \
                self.assertRaises(KeyboardInterrupt):
            self.fetch_three(jobs=2)
        self.assertCountEqual([call.args[0].name for call in tracking.call_args_list], ["target", "zulu"])

    def test_jobs_one_keeps_sequential_fetch(self):
        calls = []

        def record(repo, target):
            calls.append((repo.name, threading.current_thread()))

        with patch.object(app, "_fetch_tracking", side_effect=record):
            code, _ = self.fetch_three(jobs=1)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [(name, threading.main_thread()) for name in ("target", "zulu", "alpha")])

    def test_fetch_leaves_a_repository_with_local_changes_alone(self):
        (self.target / "scratch.txt").write_text("local\n", encoding="utf-8")
        self.fixture.push_change("remote only\n")
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        code, output = self.run_quiet(app.run, config, status=True, fetch=True)
        self.assertTrue(self.line(output, "target").startswith("SKIP "))
        self.assertFalse((self.target / ".git" / "FETCH_HEAD").exists())

    def push_branch(self, name):
        writer = self.fixture.writer
        self.fixture.git(writer, "checkout", "-b", name)
        self.fixture.git(writer, "commit", "--allow-empty", "-m", name)
        self.fixture.git(writer, "push", "origin", name)
        self.fixture.git(writer, "checkout", "main")

    def tracking(self, name):
        return self.fixture.git(self.target, "for-each-ref", f"refs/remotes/origin/{name}").stdout

    def fetch_status(self, fetch=True, **extra):
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source(**extra)]}),
                          encoding="utf-8")
        return self.run_quiet(app.run, config, status=True, fetch=fetch)

    def test_fetch_with_fetch_all_refreshes_other_branches(self):
        head = self.head()
        self.push_branch("side")
        self.fetch_status()
        self.assertEqual(self.tracking("side"), "")
        code, output = self.fetch_status(fetchAll=True)
        self.assertEqual(code, 0, output)
        self.assertNotEqual(self.tracking("side"), "")
        self.assertEqual(self.head(), head)
        self.push_branch("side2")
        self.fetch_status(fetch=False, fetchAll=True)
        self.assertEqual(self.tracking("side2"), "")

    def test_fetch_with_fetch_all_notes_but_never_moves_other_branches(self):
        old = self.head()
        self.fixture.git(self.fixture.writer, "push", "origin", "main:refs/heads/side")
        self.fixture.git(self.target, "fetch")
        self.fixture.git(self.target, "branch", "--track", "side", "origin/side")
        self.push_branch("side")
        code, output = self.fetch_status(fetchAll=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.fixture.git(self.target, "rev-parse", "side").stdout.strip(), old)
        self.assertNotEqual(self.fixture.git(self.target, "rev-parse", "origin/side").stdout.strip(), old)
        self.assertIn("1 other branch(es) behind upstream: side", self.line(output, "target"))

    def test_fetch_with_fetch_all_also_refreshes_a_repository_with_local_changes(self):
        scratch = self.target / "scratch.txt"
        scratch.write_text("local\n", encoding="utf-8")
        self.push_branch("side")
        code, output = self.fetch_status(fetchAll=True)
        self.assertTrue(self.line(output, "target").startswith("SKIP "))
        self.assertNotEqual(self.tracking("side"), "")
        self.assertEqual(scratch.read_text(), "local\n")

    def test_fetch_all_failure_in_status_is_a_warning(self):
        real = app._git

        def failing(target, args, *rest, **kwargs):
            if args[:2] == ["fetch", "--prune"]:
                raise app.ClonerError("boom")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=failing):
            code, output = self.fetch_status(fetchAll=True)
        self.assertEqual(code, 1)
        line = self.line(output, "target")
        self.assertTrue(line.startswith("WARN "), line)
        self.assertIn("fetch failed (", line)
        self.assertIn("boom", line)
        self.assertIn("comparison uses the last fetch", line)

    def test_json_report_is_one_document_with_every_entry(self):
        extra = self.team / "side"
        self.fixture.git(self.team, "init", str(extra))
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        report = io.StringIO()
        code, _ = self.run_quiet(app.run, config, status=True, json_out=report)
        document = json.loads(report.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(document["version"], 1)
        self.assertFalse(document["inSync"])
        self.assertFalse(document["fetched"])
        self.assertEqual(document["summary"]["ok"], 1)
        self.assertEqual(document["summary"]["extra"], 1)
        states = {entry["name"]: entry for entry in document["entries"]}
        self.assertEqual(states["team/target"]["state"], "ok")
        self.assertEqual(states["team/target"]["path"], str(self.target))
        self.assertEqual(states["team/side"]["state"], "extra")
        self.assertNotIn("localWork", states["team/side"])

    def json_report(self, *other_names, **settings):
        source = self.team_source(**settings)
        source["repositories"] += [{"name": name, "url": str(self.fixture.remote)} for name in other_names]
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [source]}), encoding="utf-8")
        report = io.StringIO()
        code, _ = self.run_quiet(app.run, config, status=True, json_out=report)
        return code, json.loads(report.getvalue())["entries"]

    def json_entries(self, *other_names):
        return self.json_report(*other_names)[1]

    def test_changed_file_count_failure_keeps_state_detail_and_exit_code(self):
        for untracked in (False, True):
            with self.subTest(untracked=untracked):
                if untracked:
                    (self.target / "draft.txt").touch()
                code, (entry,) = self.json_report(allowUntracked=untracked)
                self.assertEqual(code, int(untracked))
                self.assertEqual(entry["state"], "warn" if untracked else "ok")
                self.assertEqual(entry.pop("localWork")["changedFiles"], int(untracked))
                # Without untracked files the snapshot already proves zero, so fail the JSON step itself.
                with self.fail_git(CHANGED_FILES) if untracked else patch.object(
                        app, "_local_work_counts", side_effect=app.ClonerError("count failed")):
                    self.assertEqual(self.json_report(allowUntracked=untracked), (code, [entry]))

    def test_failed_status_note_queries_are_errors(self):
        for args, settings in (
            (LOCAL_REFS, {}),
            (["ls-files", "--others", "--exclude-standard", "--directory", "--no-empty-directory"],
             {"allowUntracked": True}),
            (["submodule", "status", "--recursive"], {"submodules": True}),
            (["rev-list", "--count", "--branches", "--not", "--remotes", "HEAD"], {}),
        ):
            if "--branches" in args:
                self.commit_on_branch("feature")  # Force a history walk even though main is up to date.
            with self.subTest(args=args), self.fail_git(args):
                code, (entry,) = self.json_report(**settings)
                self.assertEqual(code, 1)
                self.assertEqual(entry["state"], "error")
                self.assertEqual(entry["detail"], "Git command failed (exit 128)")
                self.assertNotIn("localWork", entry)

    def test_json_reports_local_work_counts(self):
        self.commit("local")
        self.commit_on_branch("feature")
        (self.target / "file.txt").write_text("stashed\n", encoding="utf-8")
        self.fixture.git(self.target, "stash")
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        (self.target / "draft.txt").write_text("untracked\n", encoding="utf-8")
        commands, spying = self.git_commands()
        with spying:
            entry = self.json_entries()[0]
        self.assertEqual(entry["localWork"], {"unpushedCommits": 1, "otherBranchCommits": 1,
                                              "changedFiles": 2, "stashes": 1, "dirtyWorktrees": 0})
        self.assertFalse([command for command in commands if "--no-optional-locks" not in command])

    def test_skipped_repository_reports_changed_files(self):
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        entry = self.json_entries()[0]
        self.assertEqual(entry["state"], "skip")
        self.assertEqual(entry["localWork"]["changedFiles"], 1)

    def test_dirty_linked_worktree_is_counted(self):
        worktree = self.team / "wt"
        self.fixture.git(self.target, "worktree", "add", str(worktree))
        (worktree / "file.txt").write_text("edited\n", encoding="utf-8")
        entry = self.json_entries()[0]
        self.assertEqual(entry["state"], "warn")
        self.assertEqual(entry["localWork"]["dirtyWorktrees"], 1)
        self.assertEqual(entry["localWork"]["changedFiles"], 0)

    def test_missing_entry_has_no_local_work(self):
        (self.team / ".clone-abc123").mkdir()
        (self.team / "broken" / ".git").mkdir(parents=True)
        entries = {entry["state"]: entry for entry in self.json_entries("new-one", "broken")}
        self.assertNotIn("localWork", entries["missing"])
        self.assertNotIn("localWork", entries["error"])
        self.assertNotIn("localWork", entries["partial"])
        self.assertEqual(entries["ok"]["localWork"], {"unpushedCommits": 0, "otherBranchCommits": 0,
                                                      "changedFiles": 0, "stashes": 0, "dirtyWorktrees": 0})

    def test_local_work_uses_the_upstream_or_all_remotes_when_skipped(self):
        self.commit("local")
        self.fixture.git(self.target, "update-ref", "refs/remotes/origin/backup", "HEAD")
        entry = self.json_entries()[0]
        self.assertEqual(entry["localWork"]["unpushedCommits"], 1)
        # A rename has two NUL-terminated paths but is one status entry.
        self.fixture.git(self.target, "mv", "file.txt", "renamed.txt")
        entry = self.json_entries()[0]
        self.assertEqual(entry["state"], "skip")
        self.assertEqual(entry["localWork"]["unpushedCommits"], 0)
        self.assertEqual(entry["localWork"]["changedFiles"], 1)

    def test_cli_json_keeps_stdout_for_the_document(self):
        config = self.fixture.root / "status.json"
        config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.team_source()]}),
                          encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["repo-cloner", "--status", "--json", "--config", str(config)]), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(app.main(), 0)
        self.assertTrue(json.loads(stdout.getvalue())["inSync"])
        self.assertIn("Summary:", stderr.getvalue())

    def test_cli_fetch_and_json_require_status(self):
        for flag in ("--fetch", "--json"):
            with patch("sys.argv", ["repo-cloner", "--batch", flag]), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as raised:
                app.main()
            self.assertEqual(raised.exception.code, 2)

    def test_allow_untracked_repository_is_a_warning_not_a_skip(self):
        (self.target / "notes.txt").write_text("local\n", encoding="utf-8")
        _, output = self.status()
        self.assertTrue(self.line(output, "target").startswith("SKIP "))
        code, output = self.status(allowUntracked=True)
        self.assertEqual(code, 1)
        line = self.line(output, "target")
        self.assertTrue(line.startswith("WARN "))
        self.assertIn("untracked files exist only on this PC", line)

    def test_cli_status_mode(self):
        with patch("sys.argv", ["repo-cloner", "--status", "--config", "batch.json"]), \
                patch("repo_cloner.tui.TerminalUI") as ui, \
                patch.object(app, "run", return_value=0) as run:
            self.assertEqual(app.main(), 0)
        ui.assert_not_called()
        run.assert_called_once_with(Path("batch.json"), False, None, status=True, fetch=False, offline=False)


class OfflineStatusTests(GitTestCase):
    def setUp(self):
        super().setUp()
        self.dest = self.fixture.root / "dest"
        self.team = self.dest / "team"
        self.target = self.team / "target"
        self.team.mkdir(parents=True)
        self.fixture.git(self.team, "clone", "--branch", "main", str(self.fixture.remote), str(self.target))
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(self.target, "config", key, value)
        self.config = self.fixture.root / "status.json"
        self.source = {"name": "team", "provider": "git",
                       "repositories": [{"name": "target", "url": str(self.fixture.remote)}]}

    def write_config(self, **settings):
        self.config.write_text(json.dumps({"destination": str(self.dest), "sources": [self.source],
                                           **settings}), encoding="utf-8")

    def report(self, **settings):
        self.write_config(**settings)
        buf = io.StringIO()
        code, _ = self.run_quiet(app.run, self.config, status=True, offline=True, json_out=buf)
        return code, json.loads(buf.getvalue())

    def assert_work(self, state, detail, *, unpushed=0, other=0, changed=0, stashes=0):
        code, doc = self.report()
        self.assertEqual(code, 0 if state == "ok" else 1)
        entry, = doc["entries"]
        self.assertEqual((entry["state"], entry["detail"]), (state, detail))
        self.assertEqual(entry["localWork"], {"unpushedCommits": unpushed, "otherBranchCommits": other,
                                              "changedFiles": changed, "stashes": stashes, "dirtyWorktrees": 0})

    def test_offline_clean_repository_queries_each_value_once(self):
        commands, spying = self.git_commands()
        with spying:
            self.assert_work("ok", "up to date")
        self.assertLessEqual(len(commands), 12)
        self.assertEqual(sum("status" in cmd for cmd in commands), 1)
        self.assert_queries_once(commands)

    def test_offline_early_skip_does_not_report_parent_worktrees(self):
        linked = self.fixture.root / "linked"
        self.fixture.git(self.target, "worktree", "add", str(linked))
        (linked / "draft").touch()
        folder = self.target / "nested"
        folder.mkdir()
        state, detail, counts = app._inspect_offline(folder)
        self.assertEqual((state, detail), ("skip", "directory is not a Git worktree"))
        self.assertEqual(counts["dirtyWorktrees"], 0)

    def test_offline_branch_counts_with_and_without_upstream(self):
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "main")
        self.assert_work("ahead", "1 local commit(s) not pushed", unpushed=1)
        self.fixture.git(self.target, "switch", "-c", "feature")
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "feature")
        self.fixture.git(self.target, "switch", "main")
        self.assert_work("ahead", "1 local commit(s) not pushed; 1 unpushed commit(s) on other branches: feature",
                         unpushed=1, other=1)
        self.fixture.git(self.target, "branch", "--unset-upstream")
        all_branches = "2 unpushed commit(s) on local branches: feature, main"
        self.assert_work("ahead", f"no upstream; {all_branches}", unpushed=1, other=1)
        self.fixture.git(self.target, "mv", "file.txt", "renamed.txt")
        (self.target / "draft.txt").touch()
        self.assert_work("skip", f"local changes; batch will skip it; {all_branches}",
                         unpushed=1, other=1, changed=2)

    def test_offline_detached_and_unborn_branch_counts(self):
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "on main")
        self.fixture.git(self.target, "switch", "--detach", "origin/main")
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "detached")
        detail = "HEAD is detached or unborn; 1 unpushed commit(s) on local branches: main"
        self.assert_work("skip", detail, unpushed=1, other=1)
        self.fixture.git(self.target, "switch", "--orphan", "unborn")
        self.assert_work("skip", detail, other=1)

    def test_offline_stash_counts_and_notes(self):
        for count, note in ((1, "1 stash entry exists only on this PC"), (2, "2 stash entries exist only on this PC")):
            (self.target / "file.txt").write_text(f"edit {count}\n", encoding="utf-8")
            self.fixture.git(self.target, "stash")
            self.assert_work("warn", f"up to date; {note}", stashes=count)

    def test_offline_reports_local_work_without_listing(self):
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "local")
        with patch.object(app, "repositories", side_effect=AssertionError("network")), \
                patch.object(app, "_token_from_store", side_effect=AssertionError("credentials")), \
                patch.object(app, "_remote_identity", side_effect=AssertionError("URL check")), \
                patch.object(app.subprocess, "run", wraps=app.subprocess.run) as git:
            code, doc = self.report()
        self.assertEqual(code, 1)
        self.assertTrue(doc["offline"])
        self.assertFalse(doc["inSync"])
        self.assertFalse(doc["fetched"])
        self.assertFalse(doc["topLevelChecked"])
        self.assertEqual(doc["listingFailed"], 0)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["destination"], str(self.dest))
        self.assertEqual(doc["summary"]["ahead"], 1)
        entry, = doc["entries"]
        self.assertEqual(entry["name"], "team/target")
        self.assertEqual(entry["path"], str(self.target))
        self.assertEqual(entry["state"], "ahead")
        self.assertEqual(entry["localWork"]["unpushedCommits"], 1)
        for call in git.call_args_list:
            command = call.args[0]
            self.assertIn("--no-optional-locks", command)
            self.assertFalse({"fetch", "ls-remote", "credential", "gh"}.intersection(command))
            # A read in a partial clone must not fetch missing objects behind our back.
            self.assertEqual(call.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(call.kwargs["stdin"], app.subprocess.DEVNULL)

    def test_offline_ignores_token_from_stdin_and_missing_credentials(self):
        source = {"name": "team", "provider": "github-user"}
        for extra, settings in (({"tokenFrom": "gh"}, {}), ({}, {"credentials": "-"}),
                                ({}, {"credentials": "./nope.json"})):
            with self.subTest(extra=extra, settings=settings), patch("sys.stdin") as stdin, \
                    patch.object(app, "_with_credentials", side_effect=AssertionError("credentials")), \
                    patch.object(app, "_token_from_store", side_effect=AssertionError("token")), \
                    patch.object(app, "repositories", side_effect=AssertionError("network")):
                stdin.read.side_effect = AssertionError("stdin")
                code, doc = self.report(sources=[{**source, **extra}], **settings)
                self.assertEqual(code, 0)
                self.assertEqual(doc["summary"]["ok"], 1)

    def test_offline_before_anything_is_cloned_is_empty_and_in_sync(self):
        missing = self.fixture.root / "new"
        code, doc = self.report(destination=str(missing))
        self.assertEqual(code, 0)
        self.assertTrue(doc["inSync"])
        self.assertEqual(doc["entries"], [])
        self.assertFalse(missing.exists())

    def test_offline_sequential_inspections_keep_order_and_isolate_errors(self):
        for name in ("zulu", "alpha"):
            self.fixture.git(self.team, "clone", str(self.fixture.remote), name)
        inspect = app._inspect_offline

        def inspect_one(target):
            if target == self.target:
                raise OSError("cannot inspect target")
            return inspect(target)

        with patch.object(app, "_inspect_offline", side_effect=inspect_one), \
                patch.object(app, "ThreadPoolExecutor", side_effect=AssertionError("unexpected thread pool")):
            code, doc = self.report(jobs=1)
        self.assertEqual(code, 1)
        self.assertEqual([(entry["name"], entry["state"]) for entry in doc["entries"]],
                         [("team/alpha", "ok"), ("team/target", "error"), ("team/zulu", "ok")])
        self.assertEqual(doc["entries"][1]["detail"], "cannot inspect target")
        self.assertNotIn("localWork", doc["entries"][1])

    def test_offline_single_repository_inspection_error(self):
        for jobs in (1, 3):
            with self.subTest(jobs=jobs), patch.object(app, "_inspect_offline", side_effect=OSError("broken")), \
                    patch.object(app, "ThreadPoolExecutor", side_effect=AssertionError("unexpected thread pool")):
                code, doc = self.report(jobs=jobs)
                self.assertEqual(code, 1)
                self.assertEqual(doc["summary"]["error"], 1)
                self.assertEqual(doc["entries"], [{"name": "team/target", "path": str(self.target),
                                                   "state": "error", "detail": "broken"}])

    def test_offline_sequential_prints_before_interrupt(self):
        self.fixture.git(self.team, "clone", str(self.fixture.remote), "zulu")
        self.write_config()
        output = io.StringIO()
        with patch.object(app, "_inspect_offline", side_effect=[OSError("broken"), KeyboardInterrupt]), \
                redirect_stdout(output), self.assertRaises(KeyboardInterrupt):
            app.run(self.config, status=True, offline=True)
        self.assertIn(f"ERROR    team/target | broken | {self.target}", output.getvalue())

    def test_offline_parallel_inspections_keep_order_and_isolate_errors(self):
        for name in ("zulu", "alpha"):
            self.fixture.git(self.team, "clone", str(self.fixture.remote), name)
        barrier = threading.Barrier(3, timeout=5)
        inspect = app._inspect_offline

        def inspect_together(target):
            barrier.wait()
            if target == self.target:
                raise OSError("cannot inspect target")
            return inspect(target)

        with patch.object(app, "_inspect_offline", side_effect=inspect_together), \
                patch.object(app.subprocess, "run", wraps=app.subprocess.run) as git:
            code, doc = self.report(jobs=3)
        self.assertEqual(code, 1)
        self.assertEqual(doc["summary"]["ok"], 2)
        self.assertEqual(doc["summary"]["error"], 1)
        self.assertEqual([(entry["name"], entry["state"]) for entry in doc["entries"]],
                         [("team/alpha", "ok"), ("team/target", "error"), ("team/zulu", "ok")])
        self.assertEqual(doc["entries"][1]["detail"], "cannot inspect target")
        self.assertNotIn("localWork", doc["entries"][1])
        for call in git.call_args_list:
            self.assertEqual(call.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(call.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(call.kwargs["stdin"], app.subprocess.DEVNULL)

    def test_offline_unreadable_head_commits_are_errors(self):
        self.create_unreadable_heads()
        code, doc = self.report()
        self.assertEqual(code, 1)
        self.assertEqual([e["name"] for e in doc["entries"]], ["team/bad-ref", "team/target"])
        for entry in doc["entries"]:
            with self.subTest(name=entry["name"]):
                self.assertEqual(entry["state"], "error")
                self.assertNotIn("localWork", entry)

    def test_offline_unreadable_detached_head_is_an_error(self):
        self.fixture.git(self.target, "switch", "--detach")
        self.lose_head_commit()
        code, doc = self.report()
        self.assertEqual(code, 1)
        entry, = doc["entries"]
        self.assertEqual((entry["state"], entry["detail"]), ("error", "HEAD names a commit that cannot be read"))

    def test_offline_failed_head_check_is_an_error(self):
        for code, stderr in ((128, ""), (1, "permission denied")):
            with self.subTest(code=code), self.fail_git(["HEAD^{commit}", "--symbolic-full-name", "HEAD"],
                                                        code, stderr):
                result, doc = self.report()
                self.assertEqual(result, 1)
                entry, = doc["entries"]
                self.assertEqual(entry["state"], "error")
                self.assertEqual(entry["detail"], f"Git command failed (exit {code})")
                self.assertNotIn("localWork", entry)

    def test_offline_detached_unborn_and_rebase_in_progress_are_skip(self):
        self.fixture.git(self.target, "switch", "--detach")
        self.fixture.git(self.team, "init", "unborn")
        self.fixture.git(self.team, "clone", str(self.fixture.remote), "rebasing")
        (self.team / "rebasing" / ".git" / "rebase-merge").mkdir()
        code, doc = self.report()
        self.assertEqual(code, 1)
        self.assertEqual(doc["summary"]["skip"], 3)
        entries = {entry["name"]: entry for entry in doc["entries"]}
        for name in ("team/target", "team/unborn", "team/rebasing"):
            entry = entries[name]
            self.assertEqual(entry["state"], "skip")
            self.assertEqual(entry["detail"], "Git operation or lock is in progress" if name == "team/rebasing"
                             else "HEAD is detached or unborn")
            self.assertIn("localWork", entry)

    def test_offline_never_rewrites_the_index(self):
        tracked = self.target / "file.txt"
        stat = tracked.stat()
        os.utime(tracked, ns=(stat.st_atime_ns, stat.st_mtime_ns - 2_000_000_000))
        index = self.target / ".git" / "index"
        before = index.read_bytes(), index.stat().st_mtime_ns
        self.assertEqual(self.report()[0], 0)
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
        self.assertFalse((index.parent / "index.lock").exists())

    def test_offline_project_layout_scans_project_folders(self):
        self.fixture.git(self.dest, "clone", str(self.fixture.remote), "Proj A/repo1")
        code, doc = self.report(layout="project")
        self.assertEqual(code, 0)
        self.assertEqual([entry["name"] for entry in doc["entries"]], ["Proj A/repo1", "team/target"])

    def test_offline_deduplicates_source_destinations_and_overlapping_scans(self):
        sources = [{**self.source, "name": name, "destination": "./dest/team"} for name in ("a", "b")]
        sources.append(self.source)
        self.assertEqual(app._offline_folders(sources, self.dest, self.fixture.root, True),
                         [(self.team, "a"), (self.dest, "")])
        code, doc = self.report(sources=sources, layout="project")
        self.assertEqual(code, 0)
        self.assertEqual([entry["name"] for entry in doc["entries"]], ["a/target"])

    def test_offline_json_counts_untracked_files_even_when_allowed(self):
        (self.target / "draft.txt").write_text("draft", encoding="utf-8")
        self.write_config(allowUntracked=True)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["repo-cloner", "--status", "--offline", "--json", "--config", str(self.config)]), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(app.main(), 1)
        entry, = json.loads(stdout.getvalue())["entries"]
        self.assertEqual(entry["state"], "skip")
        self.assertEqual(entry["detail"], "local changes; batch will skip it")
        self.assertEqual(entry["localWork"]["changedFiles"], 1)
        self.assertIn("Summary:", stderr.getvalue())

    def test_offline_text_without_upstream_and_broken_repository(self):
        self.fixture.git(self.target, "branch", "--unset-upstream")
        self.write_config()
        with patch("sys.argv", ["repo-cloner", "--status", "--offline", "--config", str(self.config)]):
            code, output = self.run_quiet(app.main)
        self.assertEqual(code, 0)
        self.assertIn("Status: offline local check (no network); MISSING and EXTRA are not reported", output)
        self.assertIn(f"OK       team/target | no upstream | {self.target}", output)
        self.assertIn("Summary: ok=1", output)
        (self.team / "broken" / ".git").mkdir(parents=True)
        code, doc = self.report()
        self.assertEqual(code, 1)
        self.assertEqual(doc["entries"][0]["state"], "error")
        self.assertNotIn("localWork", doc["entries"][0])
        self.assertEqual(doc["entries"][1]["state"], "ok")

    def test_offline_compares_last_fetch_and_includes_other_branches(self):
        self.fixture.push_change("two\n")
        self.fixture.git(self.target, "fetch")
        self.assertEqual(self.report()[1]["entries"][0]["state"], "behind")
        self.fixture.git(self.target, "switch", "-c", "feature")
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "feature")
        self.fixture.git(self.target, "switch", "main")
        entry, = self.report()[1]["entries"]
        self.assertEqual(entry["state"], "ahead")
        self.assertIn("behind", entry["detail"])
        self.assertIn("other branches: feature", entry["detail"])
        self.assertEqual(entry["localWork"]["otherBranchCommits"], 1)
        self.fixture.git(self.target, "commit", "--allow-empty", "-m", "main")
        self.assertEqual(self.report()[1]["entries"][0]["state"], "diverged")

    def test_offline_reports_stashes_and_dirty_linked_worktrees(self):
        (self.target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.fixture.git(self.target, "stash")
        entry, = self.report()[1]["entries"]
        self.assertEqual(entry["state"], "warn")
        self.assertEqual(entry["localWork"]["stashes"], 1)
        self.fixture.git(self.target, "stash", "drop")
        linked = self.fixture.root / "linked"
        self.fixture.git(self.target, "worktree", "add", str(linked))
        (linked / "draft").touch()
        entry, = self.report()[1]["entries"]
        self.assertEqual(entry["state"], "warn")
        self.assertEqual(entry["localWork"]["dirtyWorktrees"], 1)

    def test_offline_still_validates_configuration(self):
        for settings, message in (
            ({"layout": "unknown"}, "layout"),
            ({"jobs": 0}, "jobs"),
            ({"sources": []}, "sources"),
            ({"sources": [self.source, self.source]}, "Duplicate source name"),
            ({"sources": [{**self.source, "destination": ""}]}, "source destination"),
            ({"destination": ""}, "destination"),
            ({"unknown": True}, "Unknown configuration field"),
        ):
            with self.subTest(settings=settings), self.assertRaisesRegex(app.ClonerError, message):
                self.report(**settings)

    def test_online_json_says_offline_false(self):
        self.write_config()
        buf = io.StringIO()
        code, _ = self.run_quiet(app.run, self.config, status=True, json_out=buf)
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(buf.getvalue())["offline"])


class SubmoduleTests(GitTestCase):
    def setUp(self):
        super().setUp()
        root = self.fixture.root
        self.sub_remote = root / "sub.git"
        self.sub_writer = root / "sub-writer"
        self.fixture.git(root, "init", "--bare", str(self.sub_remote))
        self.fixture.git(root, "init", str(self.sub_writer))
        for key, value in (("user.name", "Fixture User"), ("user.email", "fixture@example.com")):
            self.fixture.git(self.sub_writer, "config", key, value)
        self.fixture.git(self.sub_writer, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit_sub("v1\n")
        self.fixture.git(self.sub_writer, "remote", "add", "origin", str(self.sub_remote))
        self.fixture.git(self.sub_writer, "push", "-u", "origin", "main")
        self.fixture.git(self.sub_remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.fixture.git(self.fixture.writer, "submodule", "add", str(self.sub_remote), "lib")
        self.fixture.git(self.fixture.writer, "commit", "-m", "add submodule")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")

    def commit_sub(self, content):
        (self.sub_writer / "lib.txt").write_text(content, encoding="utf-8")
        self.fixture.git(self.sub_writer, "add", "lib.txt")
        self.fixture.git(self.sub_writer, "commit", "-m", content.strip())

    def repo(self, name, submodules=True):
        return app.Repository(name, str(self.fixture.remote), submodules=submodules)

    def test_clone_initializes_submodules_only_when_enabled(self):
        result, _ = self.run_quiet(app.clone, self.repo("with-sub"), self.fixture.root, False)
        self.assertEqual(result, "cloned")
        self.assertEqual((self.fixture.root / "with-sub" / "lib" / "lib.txt").read_text(), "v1\n")
        self.run_quiet(app.clone, self.repo("without-sub", submodules=False), self.fixture.root, False)
        self.assertFalse((self.fixture.root / "without-sub" / "lib" / "lib.txt").exists())

    def test_update_follows_submodule_pointer_and_initializes_existing_clones(self):
        # The fixture target was cloned before the submodule existed and is behind.
        result, _ = self.run_quiet(app.clone, self.repo("target"), self.fixture.root, False)
        self.assertEqual(result, "updated")
        lib = self.fixture.target / "lib" / "lib.txt"
        self.assertEqual(lib.read_text(), "v1\n")

        self.commit_sub("v2\n")
        self.fixture.git(self.sub_writer, "push", "origin", "main")
        self.fixture.git(self.fixture.writer, "submodule", "update", "--remote", "lib")
        self.fixture.git(self.fixture.writer, "commit", "-am", "bump lib")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        result, _ = self.run_quiet(app.clone, self.repo("target"), self.fixture.root, False)
        self.assertEqual(result, "updated")
        self.assertEqual(lib.read_text(), "v2\n")
        status = self.fixture.git(self.fixture.target, "status", "--porcelain").stdout
        self.assertEqual(status, "")

    def test_status_reports_uninitialized_submodules(self):
        self.run_quiet(app.clone, self.repo("plain", submodules=False), self.fixture.root, False)
        state, detail, _ = app._inspect(self.repo("plain"), self.fixture.root / "plain")
        self.assertEqual(state, "warn")
        self.assertIn("submodules not initialized", detail)
        self.assertEqual(app._inspect(self.repo("plain", submodules=False), self.fixture.root / "plain")[0], "ok")

    def test_invalid_submodules_setting_stops_at_start(self):
        config = self.fixture.root / "bad.json"
        source = {"name": "x", "provider": "git",
                  "repositories": [{"name": "r", "url": str(self.fixture.remote)}]}
        for document in ({"submodules": "yes", "sources": [source]},
                         {"sources": [{**source, "submodules": 1}]}):
            config.write_text(json.dumps(document), encoding="utf-8")
            with self.subTest(document=document), self.assertRaisesRegex(app.ClonerError, "submodules"):
                self.run_quiet(app.run, config, dry_run=True)


if __name__ == "__main__":
    unittest.main()
