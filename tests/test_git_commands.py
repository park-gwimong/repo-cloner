"""Git process budgets and cases where a combined query needs more information."""

import io
import json
from unittest.mock import patch

from repo_cloner import core as app
from test_status import CHANGED_FILES, LOCAL_REFS, GitTestCase


class GitProcessTests(GitTestCase):
    def setUp(self):
        super().setUp()
        # Keep the fixture's writer and bare remote outside the scanned destination.
        destination = self.fixture.root / "dest"
        team = destination / "team"
        team.mkdir(parents=True)
        self.target = self.fixture.target.rename(team / "target")
        self.fixture.target = self.target
        self.config = self.fixture.root / "batch.json"
        self.config.write_text(json.dumps({"destination": str(destination), "sources": [{
            "name": "team", "provider": "git",
            "repositories": [{"name": "target", "url": str(self.fixture.remote)}],
        }]}), encoding="utf-8")

    def git(self, *args):
        return self.fixture.git(self.target, *args).stdout.strip()

    def check_batch(self, outcome, limit, *, dry_run=False, fetch_all=False):
        if fetch_all:
            config = json.loads(self.config.read_text(encoding="utf-8"))
            config["fetchAll"] = True
            self.config.write_text(json.dumps(config), encoding="utf-8")
        commands, spying = self.git_commands()
        with spying:
            code, output = self.run_quiet(app.run, self.config, dry_run=dry_run)
        self.assertEqual(code, 0, output)
        self.assertIn(f"100%) {outcome.upper()} team/target", output)
        self.assertIn(f"{outcome}=1", output)
        self.assertLessEqual(len(commands), limit, commands)
        snapshots = {"planned": 1, "unchanged": 3, "updated": 4}[outcome]
        self.assertEqual(sum("--ignore-submodules=none" in cmd for cmd in commands), snapshots)
        self.assertEqual(sum("ls-files" in cmd and "-v" in cmd for cmd in commands), snapshots)
        self.assertEqual(sum("FETCH_HEAD^{commit}" in cmd for cmd in commands),
                         {"planned": 0, "unchanged": 2, "updated": 3}[outcome])
        return commands

    def status(self, state, *, limit=None, **options):
        report = io.StringIO()
        commands, spying = self.git_commands()
        with spying:
            code, output = self.run_quiet(app.run, self.config, status=True, json_out=report, **options)
        self.assertEqual(code, int(state != "ok"), output)
        document = json.loads(report.getvalue())
        self.assertEqual(document["fetched"], options.get("fetch", False))
        self.assertEqual(document["offline"], options.get("offline", False))
        entry, = document["entries"]
        self.assertEqual(entry["state"], state, entry)
        if state == "ok":
            self.assertEqual(entry["detail"], "up to date")
            self.assertEqual(entry["localWork"], {"unpushedCommits": 0, "otherBranchCommits": 0,
                                                  "changedFiles": 0, "stashes": 0, "dirtyWorktrees": 0})
        if limit is not None:
            self.assertLessEqual(len(commands), limit, commands)
        if options.get("fetch"):
            self.assertEqual(sum("--ignore-submodules=none" in cmd for cmd in commands), 3)
            self.assertEqual(sum("ls-files" in cmd and "-v" in cmd for cmd in commands), 3)
        return entry

    def test_dry_run(self):
        commands = self.check_batch("planned", 5, dry_run=True)
        self.assertTrue(all("--no-optional-locks" in command for command in commands))

    def test_unchanged(self):
        commands = self.check_batch("unchanged", 19)
        self.assertEqual(sum("fetch" in command for command in commands), 1)
        self.assertFalse(any("update-ref" in command for command in commands))

    def test_updated(self):
        self.fixture.push_change("two\n")
        self.assertNotEqual(self.fixture.target_head(), self.fixture.remote_head())
        self.check_batch("updated", 32)
        self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())
        self.assertEqual((self.target / "file.txt").read_text(encoding="utf-8"), "two\n")

    def test_unchanged_fetch_all(self):
        commands = self.check_batch("unchanged", 26, fetch_all=True)
        self.assertEqual(sum("fetch" in command for command in commands), 2)

    def test_status(self):
        self.status("ok", limit=6)

    def test_status_fetch(self):
        self.status("ok", limit=19, fetch=True)
        self.assertTrue((self.target / ".git" / "FETCH_HEAD").is_file())

    def test_status_offline(self):
        self.status("ok", limit=3, offline=True)

    def test_status_modified_tracked_file(self):
        (self.target / "file.txt").write_text("edit\n", encoding="utf-8")
        entry = self.status("skip", limit=4)
        self.assertEqual(entry["detail"], "working tree or index has local changes; batch will skip it")
        self.assertEqual(entry["localWork"], {"unpushedCommits": 0, "otherBranchCommits": 0,
                                              "changedFiles": 1, "stashes": 0, "dirtyWorktrees": 0})

    def test_branch_named_head(self):
        self.git("update-ref", "refs/heads/HEAD", "HEAD")
        self.git("symbolic-ref", "HEAD", "refs/heads/HEAD")
        self.git("config", "branch.HEAD.remote", "origin")
        self.git("config", "branch.HEAD.merge", "refs/heads/main")
        self.status("ok")
        self.status("ok", offline=True)

    def test_multiline_root_on_an_unborn_branch_keeps_the_root_error(self):
        # The extra line in the path offsets the missing HEAD line in the combined output.
        self.git("symbolic-ref", "HEAD", "refs/heads/unborn")
        target = self.target.rename(self.target.with_name("two\u2028lines"))
        with self.assertRaisesRegex(app.ClonerError, "^Git did not return the worktree root$"):
            app._snapshot(target, str(self.fixture.remote), None)

    def test_tracking_prefix_does_not_match_a_nested_ref(self):
        tracking = "refs/remotes/origin/main"
        self.git("update-ref", "-d", tracking)
        self.git("update-ref", f"{tracking}/child", "HEAD")
        self.assertIsNone(app._direct_ref_oid(self.target, tracking, None))
        snapshot = app._snapshot(self.target, str(self.fixture.remote), None)
        self.assertIsNone(snapshot.upstream.tracking_oid)

    def test_dangling_symbolic_tracking_ref(self):
        tracking = "refs/remotes/origin/main"
        self.git("symbolic-ref", tracking, "refs/remotes/origin/missing")
        entry = self.status("skip")
        self.assertTrue(entry["detail"].startswith("upstream destination is symbolic; batch will skip it"))
        with self.assertRaisesRegex(app._SkipUpdate, "^tracking ref became symbolic$"):
            app._direct_ref_oid(self.target, tracking, None)

    def test_unchanged_tracking_still_checks_for_symbolic_conversion(self):
        tip = self.fixture.target_head()
        tracking = "refs/remotes/origin/main"
        self.git("symbolic-ref", tracking, "refs/heads/main")
        with self.assertRaisesRegex(app._SkipUpdate, "^tracking ref became symbolic$"):
            app._publish_tracking(self.target, tracking, tip, tip, None)
        self.assertEqual(self.git("symbolic-ref", tracking), "refs/heads/main")

    def test_fetch_head_file_errors_take_priority_over_revision_errors(self):
        path = self.target / ".git" / "FETCH_HEAD"
        with self.assertRaisesRegex(app.ClonerError, r"^Cannot read FETCH_HEAD \(FileNotFoundError\)$"):
            app._fetched_commit(self.target, None)
        self.git("tag", "-a", "indirect", "-m", "tag")
        tag = self.git("rev-parse", "refs/tags/indirect")
        for data, message in (
                ("", "FETCH_HEAD must contain exactly one fetched branch"),
                ("bad\t\tbranch\n", "FETCH_HEAD contains an invalid object ID"),
                ("f" * len(tag) + "\t\tbranch\n", "Git command failed (exit 128)"),
                (f"{tag}\t\tbranch\n", "FETCH_HEAD is not a direct commit")):
            path.write_text(data, encoding="utf-8")
            with self.subTest(message=message), self.assertRaises(app.ClonerError) as error:
                app._fetched_commit(self.target, None)
            self.assertEqual(str(error.exception), message)

    def test_unborn_branch_still_identifies_its_remote(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/unborn")
        self.git("config", "branch.unborn.remote", "origin")
        self.git("config", "branch.unborn.merge", "refs/heads/main")
        self.assertEqual(app._upstream_remote(self.target, str(self.fixture.remote), None), "origin")

    def test_instead_of_changes_the_effective_url(self):
        raw = self.git("config", "remote.origin.url")
        self.git("config", "url.https://example.invalid/.insteadOf", raw)
        entry = self.status("skip")
        self.assertEqual(entry["detail"], "remote URL does not exactly match the configured repository "
                         f"(this clone uses {raw}); batch will skip it")

    def test_valueless_config_entry(self):
        with (self.target / ".git" / "config").open("a", encoding="utf-8") as config:
            config.write('[remote "origin"]\n\tprune\n')
        self.status("ok")

    def test_unrelated_branch_config_with_non_utf8_name(self):
        with (self.target / ".git" / "config").open("ab") as config:
            config.write(b'[branch "bad\xffname"]\n\tremote = origin\n')
        self.status("ok", limit=6)

    def test_unexpected_ref_listing_is_an_error(self):
        real = app._run_git_process

        def incomplete(command, **kwargs):
            result = real(command, **kwargs)
            if LOCAL_REFS[1] in command:
                result.stdout = "incomplete\n"
            return result

        with patch.object(app, "_run_git_process", side_effect=incomplete):
            self.assertEqual(self.status("error")["detail"], "Git returned an invalid ref listing")

    def test_damaged_ref_outside_the_current_branch_is_an_error(self):
        # Batch cannot fetch into such a repository, so skipping the history walk must not hide the damage.
        refs = self.target / ".git" / "refs"
        for name in ("heads/other", "remotes/origin/other", "stash"):
            for content in ("\0" * 41, "a" * 40 + "\n"):  # what a power failure leaves, and a lost object
                (refs / name).write_text(content, encoding="ascii")
                for offline in (False, True):
                    with self.subTest(name=name, content=content, offline=offline):
                        self.assertRegex(self.status("error", offline=offline)["detail"],
                                         r"^Git command failed \(exit \d+\)$")
            (refs / name).unlink()
        self.status("ok")

    def test_allowed_untracked_files_are_counted(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        self.config.write_text(json.dumps({**config, "allowUntracked": True}), encoding="utf-8")
        self.status("ok", limit=7)
        (self.target / "drafts").mkdir()
        for name in ("draft", "drafts/one", "drafts/two"):
            (self.target / name).touch()
        entry = self.status("warn")
        self.assertEqual(entry["detail"], "up to date; untracked files exist only on this PC")
        self.assertEqual(entry["localWork"]["changedFiles"], 2)

    def test_other_branch_has_unpushed_commits(self):
        self.git("switch", "-c", "feature")
        self.git("commit", "--allow-empty", "-m", "local")
        self.git("switch", "main")
        entry = self.status("ahead")
        self.assertEqual(entry["detail"], "current branch up to date; 1 unpushed commit(s) on other branches: feature")
        self.assertEqual(entry["localWork"]["otherBranchCommits"], 1)
        self.assertEqual(entry["localWork"]["unpushedCommits"], 0)

    def test_matching_local_upstreams_do_not_prove_commits_are_pushed(self):
        self.git("switch", "-c", "feature")
        self.git("commit", "--allow-empty", "-m", "local")
        self.git("branch", "copy")
        self.git("switch", "main")
        # Both branches show '=' but their common tip is on no remote.
        for branch, upstream in (("feature", "copy"), ("copy", "feature")):
            self.git("config", f"branch.{branch}.remote", ".")
            self.git("config", f"branch.{branch}.merge", f"refs/heads/{upstream}")
        for offline in (False, True):
            with self.subTest(offline=offline):
                entry = self.status("ahead", offline=offline)
                self.assertIn("1 unpushed commit(s) on other branches: copy, feature", entry["detail"])
                self.assertEqual(entry["localWork"]["otherBranchCommits"], 1)

    def test_linked_worktree_with_changes(self):
        linked = self.target.parent / "linked"
        self.git("worktree", "add", str(linked))
        (linked / "draft").touch()
        entry = self.status("warn")
        # Git reports the resolved path; the temporary folder can be a link or a short Windows name.
        self.assertIn(f"uncommitted changes in 1 linked worktree(s): {linked.resolve()}", entry["detail"])
        self.assertEqual(entry["localWork"]["dirtyWorktrees"], 1)
        self.assertEqual(entry["localWork"]["changedFiles"], 0)

    def test_detached_commit_is_unpushed_even_if_all_branches_are_pushed(self):
        self.git("switch", "--detach")
        self.git("commit", "--allow-empty", "-m", "detached")
        for offline in (False, True):
            with self.subTest(offline=offline):
                entry = self.status("skip", offline=offline)
                self.assertEqual(entry["localWork"]["unpushedCommits"], 1)
                self.assertEqual(entry["localWork"]["otherBranchCommits"], 0)

    def test_dirty_status_keeps_skip_reason_when_counts_fail(self):
        (self.target / "file.txt").write_text("edit\n", encoding="utf-8")
        for args in (CHANGED_FILES, LOCAL_REFS):
            with self.subTest(args=args), self.fail_git(args):
                entry = self.status("skip")
                self.assertEqual(entry["detail"], "working tree or index has local changes; batch will skip it")
                self.assertNotIn("localWork", entry)

    def test_dry_run_error_is_reused_only_during_the_batch(self):
        with patch.object(app, "_update_blocker", side_effect=app._UnreadableHead()) as blocker:
            code, output = self.run_quiet(app.run, self.config, dry_run=True)
        self.assertEqual(code, 1)
        self.assertIn("FAIL  team/target | HEAD names a commit that cannot be read", output)
        blocker.assert_called_once()
        repo = app.Repository("target", str(self.fixture.remote))
        self.assertEqual(self.run_quiet(app.clone, repo, self.target.parent, True)[0], "planned")
