import base64
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from repo_cloner import core as app


def bb_item(name="repo", protocol="ssh"):
    return {"slug": name, "links": {"clone": [{"name": protocol, "href": "git@example.com:p/repo.git"}]}}


class ProviderTests(unittest.TestCase):
    def test_explicit_repositories_preserve_names_and_urls_without_api(self):
        source = {
            "provider": "git",
            "repositories": [
                {"name": "my-copy", "url": "git@github.com:org/original.git"},
                {"name": "web", "url": "https://example.com/team/web.git"},
            ],
        }
        with patch.object(app, "Api") as api:
            self.assertEqual(list(app.repositories(source, "ssh")), [
                app.Repository("my-copy", "git@github.com:org/original.git"),
                app.Repository("web", "https://example.com/team/web.git"),
            ])
        api.assert_not_called()

    def test_explicit_repositories_validate_entire_list_before_yielding(self):
        valid = {"name": "first", "url": "https://example.com/first.git"}
        for invalid in (
            {"name": "FIRST", "url": "https://example.com/other.git"},
            {"name": "../escape", "url": "https://example.com/other.git"},
            {"name": "bad", "url": "ext::command"},
            {"name": "bad", "url": "/local/repo"},
            {"name": "bad", "url": "https://secret@example.com/repo.git"},
            {"name": "bad"},
            "not an object",
        ):
            with self.subTest(invalid=invalid):
                iterator = app.repositories({"provider": "git", "repositories": [valid, invalid]}, "ssh")
                with self.assertRaises(app.ClonerError):
                    next(iterator)
        for invalid in (None, [], "https://example.com/repo.git"):
            with self.subTest(entries=invalid), self.assertRaises(app.ClonerError):
                list(app.repositories({"provider": "git", "repositories": invalid}, "ssh"))

    def test_github_pagination(self):
        item = {"name": "repo", "ssh_url": "git@github.com:o/repo.git"}
        with patch.object(app.Api, "get", side_effect=[[item] * 100, [item]]) as get:
            repos = list(app.repositories({"provider": "github", "organization": "org"}, "ssh"))
        self.assertEqual(len(repos), 101)
        self.assertIn("page=2", get.call_args.args[0])

    def test_cloud_filter_and_next(self):
        next_url = "https://api.bitbucket.org/2.0/next"
        with patch.object(app.Api, "get", side_effect=[
            {"values": [bb_item()], "next": next_url}, {"values": []}
        ]) as get:
            repos = list(app.repositories({"provider": "bitbucket-cloud", "workspace": "w", "project": "ABC"}, "ssh"))
        self.assertEqual(len(repos), 1)
        self.assertIn("project.key%3D%22ABC%22", get.call_args_list[0].args[0])
        self.assertEqual(get.call_args.args[0], next_url)

    def test_server_offset_and_https_link(self):
        with patch.object(app.Api, "get", side_effect=[
            {"values": [], "isLastPage": False, "nextPageStart": 37},
            {"values": [bb_item(protocol="http")], "isLastPage": True}
        ]) as get:
            repos = list(app.repositories({"provider": "bitbucket-server", "baseUrl": "https://example.com", "project": "P"}, "https"))
        self.assertEqual(len(repos), 1)
        self.assertIn("start=37", get.call_args.args[0])

    def test_invalid_offset(self):
        with patch.object(app.Api, "get", return_value={"values": [], "isLastPage": False, "nextPageStart": 0}):
            with self.assertRaises(app.ClonerError):
                list(app.repositories({"provider": "bitbucket-server", "baseUrl": "https://example.com", "project": "P"}, "ssh"))

    def test_auth_and_cross_host_rejection(self):
        with patch.dict("os.environ", {"TEST_TOKEN": "secret", "TEST_EMAIL": "me@example.com"}):
            api = app.Api("https://example.com", {"token": "secret", "username": "me@example.com"})
        expected = base64.b64encode(b"me@example.com:secret").decode()
        self.assertEqual(api.headers["Authorization"], "Basic " + expected)
        for url in ("https://other.example.com/page", "http://example.com/page"):
            with self.assertRaises(app.ClonerError):
                api.get(url)

    def test_missing_token(self):
        # The environment stays: without SYSTEMROOT the first use of OpenSSL in a Windows process fails.
        with self.assertRaises(app.ClonerError):
            app.Api("https://example.com", {"token": ""})


class RemoteIdentityTests(unittest.TestCase):
    def test_only_safe_default_normalization_is_equal(self):
        self.assertEqual(
            app._remote_identity("https://EXAMPLE.com:443/org/repo"),
            app._remote_identity("https://example.com/org/repo"),
        )
        self.assertEqual(
            app._remote_identity("ssh://GIT@EXAMPLE.com:22/org/repo"),
            app._remote_identity("ssh://GIT@example.com/org/repo"),
        )
        self.assertEqual(
            app._remote_identity("git@EXAMPLE.com:org/repo"),
            app._remote_identity("git@example.com:org/repo"),
        )

    def test_strict_spelling_and_transport_boundaries(self):
        equal = app._remote_identity("https://example.com/org/repo")
        for different in (
            "http://example.com/org/repo",
            "ssh://example.com/org/repo",
            "git@example.com:org/repo",
            "https://example.com/ORG/repo",
            "https://example.com/org/repo.git",
            "https://example.com/org/repo/",
            "https://example.com/org%2Frepo",
            "https://example.com:8443/org/repo",
            "https://user@example.com/org/repo",
            "https://example.com/org/repo?x=1",
            "https://example.com/org/repo#part",
            "file:///tmp/repo",
            "/tmp/repo",
            "ext::helper",
        ):
            self.assertNotEqual(equal, app._remote_identity(different))

        self.assertNotEqual(
            app._remote_identity("ssh://git@example.com/org/repo"),
            app._remote_identity("ssh://deploy@example.com/org/repo"),
        )
        self.assertNotEqual(
            app._remote_identity("git@example.com:org/repo"),
            app._remote_identity("git@example.com:ORG/repo"),
        )
        self.assertIsNone(app._remote_identity("deploy@example.com:org/repo"))

    def test_malformed_and_ambiguous_urls_are_rejected(self):
        for value in (
            "",
            "https://",
            "https:///repo",
            "https://example.com:bad/repo",
            "https://example.com/repo?query",
            "https://example.com/repo#fragment",
            "https://user:password@example.com/repo",
            "ssh://git:password@example.com/repo",
            "ssh://example.com:22",
            "git@example.com:",
            "git@example.com:repo with space",
            "git@example.com:repo?query",
            "git@example.com:repo#fragment",
            "deploy@example.com:repo",
            "git@example.com:\x01repo",
            "git@example.com:repo\x00",
        ):
            self.assertIsNone(app._remote_identity(value), value)


class GitCommandTests(unittest.TestCase):
    def test_expected_absence_is_distinguished_from_git_failure(self):
        missing = subprocess.CompletedProcess(["git"], 1, b"", b"")
        with patch.object(app, "_git", return_value=missing):
            self.assertIsNone(
                app._git_optional(
                    Path("."),
                    ["symbolic-ref", "-q", "HEAD"],
                    Path("."),
                    expected_exit_codes=(1,),
                )
            )
            self.assertIsNone(app._oid(Path("."), "missing", Path("."), optional=True))

        diagnostic = subprocess.CompletedProcess(["git"], 1, b"", b"permission denied")
        with patch.object(app, "_git", return_value=diagnostic):
            with self.assertRaises(app.ClonerError):
                app._oid(Path("."), "HEAD", Path("."), optional=True)

        corrupt = subprocess.CompletedProcess(
            ["git"], 3, b"", b"fatal: bad config line 1 in file .git/config"
        )
        with patch.object(app, "_git", return_value=corrupt):
            with self.assertRaises(app.ClonerError):
                app._config_values(Path("."), "remote.origin.url", Path("."))
        broken_repo = subprocess.CompletedProcess(
            ["git"], 128, b"", b"fatal: not a git repository (or any of the parent directories): .git"
        )
        with patch.object(app, "_git", return_value=broken_repo):
            with self.assertRaises(app.ClonerError):
                app._oid(Path("."), "HEAD", Path("."), optional=True)

    def test_utf8_surrogateescape_decoding_preserves_git_bytes(self):
        result = subprocess.CompletedProcess(["git"], 0, b"bad-\xe2\x98\x83\0", b"")
        with patch.object(app, "_git", return_value=result):
            self.assertEqual(
                app._git_optional(Path("."), ["status"], Path(".")),
                "bad-☃\0",
            )
        invalid = subprocess.CompletedProcess(["git"], 0, b"bad-\xff", b"")
        with patch.object(app, "_git", return_value=invalid):
            value = app._git_optional(Path("."), ["status"], Path("."))
        self.assertEqual(value.encode("utf-8", "surrogateescape"), b"bad-\xff")

    def test_absolute_cwd_and_no_dash_c(self):
        result = subprocess.CompletedProcess(["git"], 0, b"", b"")
        worktree = Path(tempfile.gettempdir()) / "repo cloner worktree"
        hooks = Path(tempfile.gettempdir()) / "repo cloner hooks"
        with patch.object(app.subprocess, "run", return_value=result) as run:
            app._git(worktree, ["status"], hooks)
        command = run.call_args.args[0]
        self.assertNotIn("-C", command)
        self.assertEqual(run.call_args.kwargs["cwd"], os.path.abspath(worktree))
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertEqual(run.call_args.kwargs["errors"], "surrogateescape")
        self.assertIn(f"core.hooksPath={os.path.abspath(hooks)}", command)


def _run_git(cwd: Path, *args: str, env: dict[str, str], check: bool = True):
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=env,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class GitFixture:
    """A bare remote, writer clone and target clone isolated from user Git config."""

    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "fixture root with spaces"
        self.root.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = os.environ.copy()
        self.env.update({
            "GIT_CONFIG_NOSYSTEM": "1",
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.root / "xdg"),
            "GIT_ALLOW_PROTOCOL": "file",
        })
        self.remote = self.root / "remote.git"
        self.writer = self.root / "writer"
        self.target = self.root / "target"
        self._create()

    def close(self):
        self.temp.cleanup()

    def git(self, cwd: Path, *args: str, check: bool = True):
        return _run_git(cwd, *args, env=self.env, check=check)

    def _create(self):
        _run_git(self.root, "init", "--bare", str(self.remote), env=self.env)
        _run_git(self.root, "init", str(self.writer), env=self.env)
        self.git(self.writer, "config", "user.name", "Fixture User")
        self.git(self.writer, "config", "user.email", "fixture@example.com")
        self.git(self.writer, "symbolic-ref", "HEAD", "refs/heads/main")
        (self.writer / "file.txt").write_text("one\n", encoding="utf-8")
        self.git(self.writer, "add", "file.txt")
        self.git(self.writer, "commit", "-m", "one")
        self.git(self.writer, "remote", "add", "origin", str(self.remote))
        self.git(self.writer, "push", "-u", "origin", "main")
        self.git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.git(self.root, "clone", "--branch", "main", str(self.remote), str(self.target))
        self.git(self.target, "config", "user.name", "Fixture User")
        self.git(self.target, "config", "user.email", "fixture@example.com")

    def push_change(self, content: str):
        (self.writer / "file.txt").write_text(content, encoding="utf-8")
        self.git(self.writer, "add", "file.txt")
        self.git(self.writer, "commit", "-m", content.strip())
        self.git(self.writer, "push", "origin", "main")

    def target_head(self) -> str:
        return self.git(self.target, "rev-parse", "HEAD").stdout.strip()

    def remote_head(self) -> str:
        return self.git(self.writer, "rev-parse", "HEAD").stdout.strip()

    def lose_head_commit(self, clone: Path) -> str:
        # Remove only a new loose object: the clone may share older objects with the remote.
        self.git(clone, "commit", "--allow-empty", "-m", "local only")
        oid = self.git(clone, "rev-parse", "HEAD").stdout.strip()
        obj = clone / ".git" / "objects" / oid[:2] / oid[2:]
        obj.chmod(stat.S_IREAD | stat.S_IWRITE)
        obj.unlink()
        return oid


class ExistingUpdateTests(unittest.TestCase):
    def setUp(self):
        self.fixture = GitFixture()
        self.addCleanup(self.fixture.close)
        self.output = io.StringIO()
        self.stdout = redirect_stdout(self.output)
        self.stderr = redirect_stderr(self.output)
        self.stdout.__enter__()
        self.stderr.__enter__()
        self.addCleanup(self.stderr.__exit__, None, None, None)
        self.addCleanup(self.stdout.__exit__, None, None, None)
        self.env_patch = patch.dict("os.environ", self.fixture.env, clear=True)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def repo(self):
        return app.Repository("target", str(self.fixture.remote))

    def local_identity(self, value: str):
        return ("local", os.path.normcase(os.path.normpath(os.path.abspath(value))))

    def update(self):
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            return app.clone(self.repo(), self.fixture.root, False)

    def test_behind_branch_fast_forwards_to_fetched_oid(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("two\n")
        fetched = self.fixture.remote_head()
        self.assertNotEqual(initial, fetched)
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.target_head(), fetched)
        self.assertEqual((self.fixture.target / "file.txt").read_text(), "two\n")

    def test_explicit_selection_clones_and_updates_at_overridden_destination(self):
        self.fixture.push_change("selected update\n")
        fetched = self.fixture.remote_head()
        config = self.fixture.root / "selection.json"
        config.write_text(json.dumps({
            "destination": str(self.fixture.root / "unused"),
            "sources": [{
                "name": self.fixture.root.name,
                "provider": "git",
                "include": ["target", "new-copy"],
                "repositories": [
                    {"name": name, "url": str(self.fixture.remote)}
                    for name in ("target", "new-copy", "excluded")
                ],
            }],
        }), encoding="utf-8")
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.run(config, destination=self.fixture.root.parent), 0)
        self.assertEqual(self.fixture.target_head(), fetched)
        self.assertEqual(
            self.fixture.git(self.fixture.root / "new-copy", "rev-parse", "HEAD").stdout.strip(),
            fetched,
        )
        self.assertFalse((self.fixture.root / "excluded").exists())
        self.assertFalse((self.fixture.root / "unused").exists())
        self.assertIn("cloned=1 updated=1 unchanged=0 skipped=1 planned=0 failed=0", self.output.getvalue())

    def test_update_through_linked_parent_folder(self):
        # Parent folders may be links (macOS /var -> /private/var, Windows junctions).
        link = self.fixture.root.parent / "linked parent"
        if os.name == "nt":
            subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(link), str(self.fixture.root)],
                           check=True, capture_output=True)
        else:
            os.symlink(self.fixture.root, link)
        try:
            self.fixture.push_change("two\n")
            with patch.object(app, "_remote_identity", side_effect=self.local_identity):
                self.assertEqual(app.clone(self.repo(), link, False), "updated")
            self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())
        finally:
            if os.name == "nt":
                os.rmdir(link)
            else:
                os.unlink(link)

    def test_same_tip_is_unchanged(self):
        head = self.fixture.target_head()
        self.assertEqual(self.update(), "unchanged")
        self.assertEqual(self.fixture.target_head(), head)

    def test_local_commit_is_preserved_and_tracking_can_fetch(self):
        (self.fixture.target / "local.txt").write_text("local\n", encoding="utf-8")
        self.fixture.git(self.fixture.target, "add", "local.txt")
        self.fixture.git(self.fixture.target, "commit", "-m", "local")
        local_head = self.fixture.target_head()
        self.fixture.push_change("remote\n")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), local_head)
        self.assertEqual((self.fixture.target / "local.txt").read_text(), "local\n")

    def test_dirty_worktree_is_skipped_before_fetch(self):
        before = self.fixture.remote_head()
        (self.fixture.target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), before)
        self.assertEqual((self.fixture.target / "file.txt").read_text(), "edited\n")

    def test_staged_change_is_skipped_and_preserved(self):
        (self.fixture.target / "staged.txt").write_text("staged\n", encoding="utf-8")
        self.fixture.git(self.fixture.target, "add", "staged.txt")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.git(self.fixture.target, "diff", "--cached", "--name-only").stdout.strip(), "staged.txt")

    def test_untracked_change_is_skipped_and_preserved(self):
        untracked = self.fixture.target / "untracked.txt"
        untracked.write_text("untracked\n", encoding="utf-8")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(untracked.read_text(), "untracked\n")

    def update_allowing_untracked(self):
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            return app.clone(replace(self.repo(), untracked=True), self.fixture.root, False)

    def test_allow_untracked_updates_and_keeps_the_untracked_file(self):
        untracked = self.fixture.target / "untracked.txt"
        untracked.write_text("untracked\n", encoding="utf-8")
        self.fixture.push_change("remote\n")
        self.assertEqual(self.update_allowing_untracked(), "updated")
        self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())
        self.assertEqual(untracked.read_text(), "untracked\n")

    def test_allow_untracked_still_skips_modified_and_staged_files(self):
        (self.fixture.target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.fixture.push_change("remote\n")
        head = self.fixture.target_head()
        self.assertEqual(self.update_allowing_untracked(), "skipped")
        self.assertEqual(self.fixture.target_head(), head)
        self.assertEqual((self.fixture.target / "file.txt").read_text(), "edited\n")

    def test_allow_untracked_skips_when_the_update_would_write_over_the_file(self):
        (self.fixture.writer / "new.txt").write_text("from remote\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", "new.txt")
        self.fixture.git(self.fixture.writer, "commit", "-m", "add new.txt")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        mine = self.fixture.target / "new.txt"
        mine.write_text("mine\n", encoding="utf-8")
        head = self.fixture.target_head()
        self.assertEqual(self.update_allowing_untracked(), "skipped")
        self.assertIn("an untracked file is probably in the way", self.output.getvalue())
        self.assertEqual(self.fixture.target_head(), head)
        self.assertEqual(mine.read_text(), "mine\n")

    def update_all(self):
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            return app.clone(replace(self.repo(), fetch_all=True), self.fixture.root, False)

    def refs(self, *patterns: str) -> list[str]:
        return self.fixture.git(
            self.fixture.target, "for-each-ref", "--format=%(refname)", *patterns).stdout.split()

    def push_branch(self, name: str):
        writer = self.fixture.writer
        self.fixture.git(writer, "checkout", "-b", name)
        (writer / f"{name}.txt").write_text(f"{name}\n", encoding="utf-8")
        self.fixture.git(writer, "add", f"{name}.txt")
        self.fixture.git(writer, "commit", "-m", name)
        self.fixture.git(writer, "push", "origin", name)
        self.fixture.git(writer, "checkout", "main")

    def behind_branches(self, *names: str):
        self.push_branch("side")
        target = self.fixture.target
        self.fixture.git(target, "fetch")
        for name in names:
            self.fixture.git(target, "branch", name)
            self.fixture.git(target, "branch", "--set-upstream-to=origin/side", name)

    def ref_oid(self, ref: str) -> str:
        return self.fixture.git(self.fixture.target, "rev-parse", ref).stdout.strip()

    def test_fetch_all_fast_forwards_only_other_branch_refs(self):
        self.behind_branches("side", "topic/한글")
        target = self.fixture.target
        old, new = self.ref_oid("HEAD"), self.ref_oid("origin/side")
        self.assertNotEqual(old, new)
        self.fixture.git(target, "tag", "mine")
        index = (target / ".git" / "index").read_bytes()
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.ref_oid("side"), new)
        self.assertEqual(self.ref_oid("topic/한글"), new)
        self.assertEqual(self.ref_oid("origin/side"), new)
        self.assertEqual(self.ref_oid("mine"), old)
        self.assertEqual(self.ref_oid("HEAD"), old)
        self.assertEqual(self.fixture.git(target, "symbolic-ref", "HEAD").stdout.strip(), "refs/heads/main")
        self.assertEqual((target / ".git" / "index").read_bytes(), index)
        self.assertEqual((target / "file.txt").read_text(), "one\n")
        self.assertFalse((target / "side.txt").exists())
        self.assertIn(f"FAST-FORWARD {target} other branches: side, topic/\\ud55c\\uae00", self.output.getvalue().splitlines())

    def test_without_fetch_all_and_in_dry_run_other_branches_stay(self):
        self.behind_branches("side")
        old = self.ref_oid("side")
        self.assertEqual(self.update(), "unchanged")
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.clone(replace(self.repo(), fetch_all=True), self.fixture.root, True), "planned")
        self.assertEqual(self.ref_oid("side"), old)
        self.assertNotIn("FAST-FORWARD", self.output.getvalue())

    def test_fetch_all_preserves_ahead_and_diverged_branches(self):
        self.behind_branches("diverged")
        target = self.fixture.target
        self.fixture.git(target, "switch", "diverged")
        self.fixture.git(target, "commit", "--allow-empty", "-m", "local")
        local = self.ref_oid("HEAD")
        self.fixture.git(target, "branch", "ahead")
        self.fixture.git(target, "branch", "--set-upstream-to=origin/main", "ahead")
        self.fixture.git(target, "switch", "main")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.ref_oid("ahead"), local)
        self.assertEqual(self.ref_oid("diverged"), local)

    def test_fetch_all_preserves_branch_checked_out_in_linked_worktree(self):
        self.behind_branches("busy", "free")
        linked = self.fixture.root / "linked"
        self.fixture.git(self.fixture.target, "worktree", "add", str(linked), "busy")
        old = self.ref_oid("busy")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.ref_oid("busy"), old)
        self.assertEqual(self.ref_oid("free"), self.ref_oid("origin/side"))

    def test_fetch_all_preserves_branch_checked_out_under_another_letter_case(self):
        self.behind_branches("side")
        linked = self.fixture.root / "linked"
        # Where file names ignore case, Git accepts "Side" for "side" and records that spelling in HEAD.
        added = self.fixture.git(self.fixture.target, "worktree", "add", str(linked), "Side", check=False)
        if added.returncode:
            self.skipTest("branch names are case-sensitive here")
        old = self.ref_oid("side")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.ref_oid("side"), old)
        self.assertEqual(self.fixture.git(linked, "status", "--porcelain").stdout, "")

    def test_fetch_all_preserves_other_branches_during_target_operation(self):
        self.behind_branches("side")
        old = self.ref_oid("side")
        git_dir = self.fixture.target / ".git"
        for marker in ("rebase-merge", "MERGE_HEAD"):
            with self.subTest(marker=marker):
                (git_dir / marker).mkdir()
                self.assertEqual(self.update_all(), "skipped")
                self.assertEqual(self.ref_oid("side"), old)
                (git_dir / marker).rmdir()

    def test_fetch_all_preserves_branches_during_linked_rebase_even_when_folder_is_missing(self):
        target = self.fixture.target
        linked = self.fixture.root / "linked"
        self.fixture.push_change("two\n")
        self.fixture.git(target, "fetch")
        self.fixture.git(target, "worktree", "add", "-b", "side", str(linked), "origin/main")
        self.fixture.git(target, "branch", "--track", "other", "origin/main")
        old = self.ref_oid("side")
        (target / "file.txt").write_text("conflict\n", encoding="utf-8")
        self.fixture.git(target, "commit", "-am", "conflict")
        self.assertNotEqual(self.fixture.git(linked, "rebase", "main", check=False).returncode, 0)
        self.assertIn("detached", self.fixture.git(target, "worktree", "list", "--porcelain").stdout)
        self.fixture.push_change("three\n")
        for missing in (False, True):
            with self.subTest(missing=missing):
                if missing:
                    shutil.rmtree(linked)
                self.assertEqual(self.update_all(), "skipped")
                self.assertNotEqual(self.ref_oid("origin/main"), old)
                self.assertEqual(self.ref_oid("side"), old)
                self.assertEqual(self.ref_oid("other"), old)

    def test_fetch_all_from_linked_target_checks_main_bisect_and_checkout(self):
        self.behind_branches("side")
        target = self.fixture.target
        linked = self.fixture.root / "linked"
        self.fixture.git(target, "worktree", "add", "-b", "linked", str(linked), "origin/main")
        self.fixture.git(target, "branch", "--set-upstream-to=origin/side", "main")
        old = self.ref_oid("main")
        marker = target / ".git" / "BISECT_START"
        marker.touch()
        repo = replace(self.repo(), name="linked", fetch_all=True)
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.clone(repo, self.fixture.root, False), "unchanged")
            self.assertEqual(self.ref_oid("side"), old)
            marker.unlink()
            self.assertEqual(app.clone(repo, self.fixture.root, False), "unchanged")
        self.assertEqual(self.ref_oid("main"), old)
        self.assertEqual(self.ref_oid("side"), self.ref_oid("origin/side"))

    def test_fetch_all_fast_forwards_other_branches_despite_local_changes(self):
        self.behind_branches("side")
        target = self.fixture.target
        self.fixture.push_change("two\n")
        old = self.ref_oid("main")
        (target / "file.txt").write_text("staged\n", encoding="utf-8")
        self.fixture.git(target, "add", "file.txt")
        (target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.assertEqual(self.update_all(), "skipped")
        self.assertEqual(self.ref_oid("main"), old)
        self.assertEqual(self.ref_oid("side"), self.ref_oid("origin/side"))
        self.assertEqual(self.fixture.git(target, "show", ":file.txt").stdout, "staged\n")
        self.assertEqual((target / "file.txt").read_text(), "edited\n")

    def test_fetch_all_skips_another_remote_and_missing_upstream(self):
        self.behind_branches("other", "ambiguous")
        target = self.fixture.target
        self.fixture.git(target, "remote", "add", "mirror", str(self.fixture.remote))
        self.fixture.git(target, "fetch", "mirror")
        self.fixture.git(target, "branch", "--set-upstream-to=mirror/side", "other")
        self.fixture.git(target, "config", "--add", "branch.ambiguous.remote", "origin")
        self.fixture.git(target, "branch", "--no-track", "side")
        old = self.ref_oid("HEAD")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.ref_oid("other"), old)
        self.assertEqual(self.ref_oid("ambiguous"), old)
        self.assertEqual(self.ref_oid("side"), old)

    def test_fetch_all_preserves_symbolic_local_branch(self):
        self.behind_branches("alias")
        target = self.fixture.target
        self.fixture.git(target, "symbolic-ref", "refs/heads/alias", "refs/heads/main")
        old = self.ref_oid("main")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.fixture.git(target, "symbolic-ref", "refs/heads/alias").stdout.strip(), "refs/heads/main")
        self.assertEqual(self.ref_oid("main"), old)

    def test_fetch_all_skips_concurrent_branch_change(self):
        self.behind_branches("side")
        self.fixture.push_change("two\n")
        real = app._git

        def race(target, args, *rest, **kwargs):
            if args[0] == "update-ref" and "refs/heads/side" in args:
                self.fixture.git(target, "update-ref", "refs/heads/side", "HEAD")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update_all(), "updated")
        self.assertEqual(self.ref_oid("side"), self.fixture.remote_head())
        self.assertNotIn("FAST-FORWARD", self.output.getvalue())

    def test_fetch_all_branch_failure_names_earlier_moves(self):
        self.behind_branches("first", "second")
        old = self.ref_oid("second")
        real = app._git

        def deny(target, args, *rest, **kwargs):
            if args[0] == "update-ref" and "refs/heads/second" in args:
                return subprocess.CompletedProcess(args, 1, "", "permission denied")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=deny):
            with self.assertRaisesRegex(app.ClonerError, "first"):
                self.update_all()
        self.assertEqual(self.ref_oid("first"), self.ref_oid("origin/side"))
        self.assertEqual(self.ref_oid("second"), old)

    def test_fetch_all_fails_closed_when_worktrees_cannot_be_listed(self):
        self.behind_branches("side")
        old = self.ref_oid("side")
        real = app._git

        def fail(target, args, *rest, **kwargs):
            if args == ["worktree", "list", "--porcelain"]:
                raise app.ClonerError("cannot list worktrees")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=fail), self.assertRaisesRegex(app.ClonerError, "worktrees"):
            self.update_all()
        self.assertEqual(self.ref_oid("side"), old)

    def test_fetch_all_rechecks_ancestry_and_reports_git_errors(self):
        self.behind_branches("side")
        old = self.ref_oid("side")
        real = app._git

        def comparison(target, args, *rest, **kwargs):
            if args[:2] == ["merge-base", "--is-ancestor"]:
                return subprocess.CompletedProcess(args, exit_code, "", "")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=comparison):
            exit_code = 1
            self.assertEqual(self.update_all(), "unchanged")
            self.assertEqual(self.ref_oid("side"), old)
            exit_code = 128
            with self.assertRaisesRegex(app.ClonerError, "128"):
                self.update_all()
        self.assertEqual(self.ref_oid("side"), old)

    def test_fetch_all_receives_new_branches_and_tags(self):
        self.push_branch("side")
        self.fixture.git(self.fixture.writer, "tag", "v1", "side")
        self.fixture.git(self.fixture.writer, "push", "origin", "v1")
        self.assertEqual(self.update(), "unchanged")
        self.assertEqual(self.refs("refs/remotes/origin/side", "refs/tags"), [])
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.refs("refs/remotes/origin/side", "refs/tags"),
                         ["refs/remotes/origin/side", "refs/tags/v1"])
        self.assertEqual(self.refs("refs/heads"), ["refs/heads/main"])

    def test_fetch_all_prunes_a_deleted_branch_but_keeps_the_local_one(self):
        self.push_branch("side")
        self.update_all()
        self.fixture.git(self.fixture.target, "branch", "side", "origin/side")
        kept = self.fixture.git(self.fixture.target, "rev-parse", "side").stdout
        self.fixture.git(self.fixture.writer, "push", "origin", "--delete", "side")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.refs("refs/remotes/origin/side"), [])
        self.assertEqual(self.fixture.git(self.fixture.target, "rev-parse", "side").stdout, kept)

    def test_fetch_all_runs_after_an_update_and_for_local_changes_or_ahead(self):
        self.fixture.push_change("two\n")
        self.push_branch("side")
        self.assertEqual(self.update_all(), "updated")
        self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())
        self.assertEqual(self.refs("refs/remotes/origin/side"), ["refs/remotes/origin/side"])

        (self.fixture.target / "file.txt").write_text("edited\n", encoding="utf-8")
        self.push_branch("b")
        self.assertEqual(self.update_all(), "skipped")
        self.assertEqual(self.refs("refs/remotes/origin/b"), ["refs/remotes/origin/b"])
        self.assertEqual((self.fixture.target / "file.txt").read_text(), "edited\n")

        self.fixture.git(self.fixture.target, "commit", "-am", "local")
        local_head = self.fixture.target_head()
        self.push_branch("c")
        self.assertEqual(self.update_all(), "skipped")
        self.assertEqual(self.refs("refs/remotes/origin/c"), ["refs/remotes/origin/c"])
        self.assertEqual(self.fixture.target_head(), local_head)

    def test_fetch_all_keeps_a_local_tag_the_remote_moved(self):
        self.push_branch("side")
        self.fixture.git(self.fixture.writer, "tag", "v1", "side")
        self.fixture.git(self.fixture.writer, "push", "origin", "v1")
        self.update_all()
        original = self.fixture.git(self.fixture.target, "rev-parse", "v1").stdout
        self.fixture.git(self.fixture.writer, "tag", "-f", "v1", "main")
        self.fixture.git(self.fixture.writer, "push", "-f", "origin", "v1")
        self.push_branch("later")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.fixture.git(self.fixture.target, "rev-parse", "v1").stdout, original)
        self.assertEqual(self.refs("refs/remotes/origin/later"), ["refs/remotes/origin/later"])

    def test_fetch_all_is_not_run_for_a_mismatched_url_or_detached_head(self):
        self.push_branch("side")
        self.fixture.git(self.fixture.target, "config", "remote.origin.url", str(self.fixture.root / "other.git"))
        self.assertEqual(self.update_all(), "skipped")
        self.assertFalse((self.fixture.target / ".git" / "FETCH_HEAD").exists())
        self.fixture.git(self.fixture.target, "config", "remote.origin.url", str(self.fixture.remote))
        self.fixture.git(self.fixture.target, "checkout", "--detach")
        self.assertEqual(self.update_all(), "skipped")
        self.assertEqual(self.refs("refs/remotes/origin/side"), [])

    def test_fetch_all_follows_the_configured_refspec_of_a_single_branch_clone(self):
        self.fixture.git(self.fixture.target, "config", "remote.origin.fetch",
                         "+refs/heads/main:refs/remotes/origin/main")
        self.push_branch("side")
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.refs("refs/remotes/origin/side"), [])

    def test_fetch_all_failure_fails_the_repository_after_the_fast_forward(self):
        self.fixture.push_change("two\n")
        real = app._git

        def failing(target, args, *rest, **kwargs):
            if args[:2] == ["fetch", "--prune"]:
                raise app.ClonerError("boom")
            return real(target, args, *rest, **kwargs)

        with patch.object(app, "_git", side_effect=failing):
            with self.assertRaisesRegex(
                    app.ClonerError,
                    r"Fetch of all branches failed; the current branch step is unaffected \(boom\)"):
                self.update_all()
        self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())

    def test_fetch_all_keeps_local_tags_when_tag_pruning_is_configured(self):
        target = self.fixture.target
        self.fixture.git(target, "tag", "mine")
        for number, key in enumerate(("fetch.pruneTags", "remote.origin.pruneTags")):
            self.fixture.git(target, "config", key, "true")
            self.push_branch(f"side{number}")
            self.assertEqual(self.update_all(), "unchanged")
            self.assertEqual(self.refs("refs/tags"), ["refs/tags/mine"])
            self.assertEqual(self.refs(f"refs/remotes/origin/side{number}"), [f"refs/remotes/origin/side{number}"])
            self.fixture.git(target, "config", "--unset", key)

    def test_fetch_all_refuses_a_remote_whose_refspecs_write_outside_tracking_refs(self):
        target = self.fixture.target
        self.fixture.git(target, "tag", "mine")
        self.fixture.git(target, "branch", "rel/mine")
        kept = self.fixture.git(target, "rev-parse", "rel/mine").stdout
        self.push_branch("side")
        for spec in ("+refs/tags/*:refs/tags/*", "+refs/heads/rel/*:refs/heads/rel/*"):
            self.fixture.git(target, "config", "--add", "remote.origin.fetch", spec)
            with self.assertRaisesRegex(app.ClonerError, r"writes outside refs/remotes/"):
                self.update_all()
            self.assertEqual(self.refs("refs/tags"), ["refs/tags/mine"])
            self.assertEqual(self.fixture.git(target, "rev-parse", "rel/mine").stdout, kept)
            self.assertEqual(self.refs("refs/remotes/origin/side"), [])
            self.fixture.git(target, "config", "--unset", "remote.origin.fetch", spec.replace("+", r"\+").replace("*", r"\*"))
        self.assertEqual(self.update_all(), "unchanged")
        self.assertEqual(self.refs("refs/remotes/origin/side"), ["refs/remotes/origin/side"])

    def test_fetch_all_checks_the_remote_again_right_before_fetching(self):
        self.push_branch("side")
        with patch.object(app, "_upstream_remote", return_value=None) as verify:
            self.assertEqual(self.update_all(), "unchanged")
        verify.assert_called_once()
        self.assertEqual(self.refs("refs/remotes/origin/side"), [])

    def test_url_mismatch_names_the_url_this_clone_uses(self):
        other = app.Repository("target", str(self.fixture.remote) + "-other")
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.clone(other, self.fixture.root, False), "skipped")
        self.assertIn(f"remote URL does not exactly match the configured repository "
                      f"(this clone uses {self.fixture.remote})", self.output.getvalue())

    def test_nonascii_dirty_filename_is_decoded_and_preserved(self):
        untracked = self.fixture.target / "한글-☃.txt"
        untracked.write_text("untracked\n", encoding="utf-8")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(untracked.read_text(), "untracked\n")

    def test_assume_unchanged_index_entry_is_skipped(self):
        self.fixture.git(self.fixture.target, "update-index", "--assume-unchanged", "file.txt")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), self.fixture.remote_head())

    def test_skip_worktree_index_entry_is_skipped(self):
        self.fixture.git(self.fixture.target, "update-index", "--skip-worktree", "file.txt")
        self.assertEqual(self.update(), "skipped")

    def test_progress_marker_paths_use_one_git_process(self):
        markers = (
            "MERGE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "REVERT_HEAD",
            "sequencer", "BISECT_START", "index.lock", "HEAD.lock", "config.lock",
            "packed-refs.lock", "shallow.lock",
        )
        with patch.object(app, "_run_git_process", wraps=app._run_git_process) as git:
            paths = app._progress_marker_paths(self.fixture.target, self.fixture.root / "hooks")
        self.assertEqual(git.call_count, 1)
        self.assertEqual(paths, tuple(self.fixture.target / ".git" / marker for marker in markers))

    def test_operation_marker_is_skipped(self):
        marker = Path(
            self.fixture.git(self.fixture.target, "rev-parse", "--git-path", "MERGE_HEAD").stdout.strip()
        )
        if not marker.is_absolute():
            marker = self.fixture.target / marker
        marker.write_text("0" * 40 + "\n", encoding="ascii")
        self.assertEqual(self.update(), "skipped")
        marker.unlink()

    def test_all_common_operation_markers_are_skipped(self):
        markers = (
            "rebase-apply",
            "rebase-merge",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "sequencer",
            "BISECT_START",
            "index.lock",
        )
        for name in markers:
            marker = Path(self.fixture.git(self.fixture.target, "rev-parse", "--git-path", name).stdout.strip())
            if not marker.is_absolute():
                marker = self.fixture.target / marker
            if name in {"rebase-apply", "rebase-merge", "sequencer"}:
                marker.mkdir()
            else:
                marker.write_text("marker\n", encoding="ascii")
            try:
                self.assertEqual(self.update(), "skipped", name)
            finally:
                if marker.is_dir() and not marker.is_symlink():
                    shutil.rmtree(marker)
                else:
                    marker.unlink()

    def test_custom_tracking_mapping_is_resolved_without_invention(self):
        self.fixture.git(self.fixture.target, "config", "--unset-all", "remote.origin.fetch")
        self.fixture.git(
            self.fixture.target,
            "config",
            "--add",
            "remote.origin.fetch",
            "+refs/heads/*:refs/remotes/cache/*",
        )
        self.fixture.git(self.fixture.target, "update-ref", "-d", "refs/remotes/cache/main")
        self.fixture.push_change("custom\n")
        expected = self.fixture.remote_head()
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.target_head(), expected)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", "refs/remotes/cache/main").stdout.strip(),
            expected,
        )

    def test_ambiguous_fetch_mappings_are_skipped(self):
        self.fixture.git(self.fixture.target, "config", "--add", "remote.origin.fetch", "refs/heads/main:refs/remotes/other/main")
        self.fixture.push_change("ambiguous\n")
        self.assertEqual(self.update(), "skipped")

    def test_missing_fetch_mapping_is_skipped(self):
        self.fixture.git(self.fixture.target, "config", "--unset-all", "remote.origin.fetch")
        self.fixture.push_change("no-map\n")
        self.assertEqual(self.update(), "skipped")

    def test_local_upstream_is_skipped(self):
        self.fixture.git(self.fixture.target, "config", "branch.main.remote", ".")
        self.assertEqual(self.update(), "skipped")

    def test_malformed_branch_merge_is_skipped(self):
        self.fixture.git(self.fixture.target, "config", "branch.main.merge", "refs/tags/main")
        self.assertEqual(self.update(), "skipped")

    def test_symbolic_tracking_destination_is_skipped(self):
        self.fixture.git(self.fixture.target, "config", "--unset-all", "remote.origin.fetch")
        self.fixture.git(
            self.fixture.target,
            "config",
            "--add",
            "remote.origin.fetch",
            "refs/heads/main:refs/remotes/custom/main",
        )
        (self.fixture.target / ".git" / "refs" / "remotes" / "custom").mkdir(parents=True, exist_ok=True)
        self.fixture.git(
            self.fixture.target,
            "symbolic-ref",
            "refs/remotes/custom/main",
            "refs/remotes/origin/main",
        )
        self.assertEqual(self.update(), "skipped")

    def test_unborn_branch_is_skipped(self):
        self.fixture.git(self.fixture.target, "checkout", "--orphan", "unborn")
        self.fixture.git(self.fixture.target, "rm", "-rf", ".")
        self.assertEqual(self.update(), "skipped")

    def test_remote_rewrite_to_diverged_commit_is_skipped(self):
        base = self.fixture.target_head()
        self.fixture.push_change("old remote history\n")
        self.assertEqual(self.update(), "updated")
        local_head = self.fixture.target_head()
        self.fixture.git(self.fixture.writer, "reset", "--hard", base)
        (self.fixture.writer / "remote.txt").write_text("remote\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", "remote.txt")
        self.fixture.git(self.fixture.writer, "commit", "-m", "remote")
        self.fixture.git(self.fixture.writer, "push", "--force", "origin", "main")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), local_head)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", "refs/remotes/origin/main").stdout.strip(),
            self.fixture.remote_head(),
        )

    def test_remote_rewind_is_skipped_but_tracking_metadata_moves(self):
        base = self.fixture.target_head()
        self.fixture.push_change("remote-child\n")
        child = self.fixture.remote_head()
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.target_head(), child)
        self.fixture.git(self.fixture.writer, "reset", "--hard", base)
        self.fixture.git(self.fixture.writer, "push", "--force", "origin", "main")
        self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), child)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", "refs/remotes/origin/main").stdout.strip(),
            base,
        )

    def test_rewritten_remote_can_still_be_a_fast_forward_from_initial_head(self):
        base = self.fixture.target_head()
        self.fixture.push_change("old-tracking\n")
        old_tracking = self.fixture.remote_head()
        self.fixture.git(self.fixture.target, "fetch", "origin")
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", "refs/remotes/origin/main").stdout.strip(),
            old_tracking,
        )
        self.fixture.git(self.fixture.writer, "reset", "--hard", base)
        (self.fixture.writer / "new.txt").write_text("new\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", "new.txt")
        self.fixture.git(self.fixture.writer, "commit", "-m", "rewritten-new")
        self.fixture.git(self.fixture.writer, "push", "--force", "origin", "main")
        fresh = self.fixture.remote_head()
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.target_head(), fresh)

    def test_fetch_has_no_destination_before_conditional_tracking_publication(self):
        old = self.fixture.target_head()
        self.fixture.push_change("publication\n")
        fresh = self.fixture.remote_head()
        real_git = app._git
        fetches = []
        publications = []

        def observe(target, args, hooks_path=None, **kwargs):
            result = real_git(target, args, hooks_path, **kwargs)
            if args[0] == "fetch":
                fetches.append(args)
                self.assertEqual(args[-1], "refs/heads/main:")
                self.assertEqual(
                    self.fixture.git(target, "rev-parse", "refs/remotes/origin/main").stdout.strip(),
                    old,
                )
                self.assertEqual(self.fixture.git(target, "rev-parse", "FETCH_HEAD").stdout.strip(), fresh)
            elif args[0] == "update-ref":
                publications.append(args)
                self.assertEqual(args, ["update-ref", "--no-deref", "refs/remotes/origin/main", fresh, old])
            return result

        with patch.object(app, "_git", side_effect=observe):
            self.assertEqual(self.update(), "updated")
        self.assertEqual(len(fetches), 1)
        self.assertEqual(len(publications), 1)

    def test_tracking_compare_and_swap_detects_a_concurrent_update(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("concurrent tracking\n")
        fresh = self.fixture.remote_head()
        real_git = app._git
        commands = []

        def race(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            if args[0] == "update-ref":
                self.fixture.git(target, "update-ref", "refs/remotes/origin/main", fresh)
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertNotIn("merge", commands)
        self.assertEqual(commands.count("fetch"), 1)
        self.assertEqual(commands.count("update-ref"), 1)

    def test_tracking_publication_error_is_failed_without_fast_forward(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("publication failure\n")
        real_git = app._git
        commands = []

        def deny(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            if args[0] == "update-ref":
                return subprocess.CompletedProcess(args, 1, "", "permission denied")
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_git", side_effect=deny):
            with self.assertRaisesRegex(app.ClonerError, "publication failed"):
                self.update()
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertNotIn("merge", commands)

    def test_tracking_deleted_at_compare_and_swap_is_not_recreated(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("deleted tracking\n")
        tracking = "refs/remotes/origin/main"
        real_git = app._git
        commands = []

        def race(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            if args[0] == "update-ref":
                self.fixture.git(target, "update-ref", "-d", tracking)
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", "--verify", "--quiet", tracking, check=False).returncode,
            1,
        )
        self.assertNotIn("merge", commands)
        self.assertEqual(commands.count("fetch"), 1)
        self.assertEqual(commands.count("update-ref"), 1)

    def test_tracking_created_at_zero_old_compare_and_swap_is_preserved(self):
        initial = self.fixture.target_head()
        tracking = "refs/remotes/origin/main"
        self.fixture.git(self.fixture.target, "update-ref", "-d", tracking)
        self.fixture.push_change("created tracking\n")
        real_git = app._git
        commands = []

        def race(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            if args[0] == "update-ref":
                self.assertEqual(args[-1], "0" * len(initial))
                self.fixture.git(target, "update-ref", tracking, initial)
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "rev-parse", tracking).stdout.strip(), initial,
        )
        self.assertNotIn("merge", commands)
        self.assertEqual(commands.count("fetch"), 1)
        self.assertEqual(commands.count("update-ref"), 1)

    def test_tracking_changed_after_publication_prevents_fast_forward(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("post-publication race\n")
        tracking = "refs/remotes/origin/main"
        real_git = app._git
        commands = []

        def race(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            result = real_git(target, args, hooks_path, **kwargs)
            if args[0] == "update-ref":
                self.assertEqual(result.returncode, 0)
                self.fixture.git(target, "update-ref", tracking, initial)
            return result

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertNotIn("merge", commands)
        self.assertEqual(commands.count("fetch"), 1)
        self.assertEqual(commands.count("update-ref"), 1)

    def test_late_same_oid_symbolic_metadata_conversion_preserves_referent(self):
        target = self.fixture.target
        initial = self.fixture.target_head()
        before_file = (target / "file.txt").read_bytes()
        before_index = (target / ".git" / "index").read_bytes()
        self.fixture.push_change("late symbolic race\n")
        fresh = self.fixture.remote_head()
        self.fixture.git(target, "fetch", "--refmap=", "origin", "refs/heads/main:")
        tracking = "refs/remotes/origin/main"
        real_git = app._git
        publications = []

        def race(directory, args, hooks_path=None, **kwargs):
            if args[0] == "update-ref":
                publications.append(args)
                self.fixture.git(directory, "symbolic-ref", tracking, "refs/heads/main")
            return real_git(directory, args, hooks_path, **kwargs)

        with tempfile.TemporaryDirectory() as hooks, patch.object(app, "_git", side_effect=race):
            app._publish_tracking(target, tracking, initial, fresh, Path(hooks))
        self.assertEqual(len(publications), 1)
        self.assertIn("--no-deref", publications[0])
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertEqual((target / "file.txt").read_bytes(), before_file)
        self.assertEqual((target / ".git" / "index").read_bytes(), before_index)
        self.assertEqual(self.fixture.git(target, "rev-parse", tracking).stdout.strip(), fresh)
        # CAS compares OIDs, not ref kinds; it may replace the symbolic metadata.
        self.assertEqual(
            self.fixture.git(target, "symbolic-ref", "-q", tracking, check=False).returncode, 1,
        )

    def test_symbolic_tracking_race_does_not_change_the_local_branch(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("symbolic race\n")
        real_git = app._git
        commands = []

        def race(target, args, hooks_path=None, **kwargs):
            commands.append(args[0])
            result = real_git(target, args, hooks_path, **kwargs)
            if args[0] == "fetch":
                self.fixture.git(target, "symbolic-ref", "refs/remotes/origin/main", "refs/heads/main")
            return result

        with patch.object(app, "_git", side_effect=race):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertNotIn("update-ref", commands)
        self.assertNotIn("merge", commands)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "symbolic-ref", "refs/remotes/origin/main").stdout.strip(),
            "refs/heads/main",
        )

    def test_invalid_fetch_head_fails_before_tracking_publication(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("invalid fetch head\n")
        real_git = app._git
        for invalid in ("", "not-an-oid\t\tbranch\n", f"{initial}\t\tbranch\n{initial}\t\tbranch\n"):
            with self.subTest(invalid=invalid):
                commands = []

                def corrupt(target, args, hooks_path=None, **kwargs):
                    commands.append(args[0])  # noqa: B023 - used inside this subTest only
                    result = real_git(target, args, hooks_path, **kwargs)
                    if args[0] == "fetch":
                        (self.fixture.target / ".git" / "FETCH_HEAD").write_text(invalid, encoding="utf-8")  # noqa: B023
                    return result

                with patch.object(app, "_git", side_effect=corrupt):
                    with self.assertRaises(app.ClonerError):
                        self.update()
                self.assertNotIn("update-ref", commands)
                self.assertNotIn("merge", commands)
                self.assertEqual(self.fixture.target_head(), initial)

    def test_fetch_head_change_before_publication_is_skipped(self):
        initial = self.fixture.target_head()
        self.fixture.push_change("changed fetch head\n")
        original = app._fetched_commit
        calls = 0

        def change(target, hooks_path):
            nonlocal calls
            oid = original(target, hooks_path)
            calls += 1
            if calls == 1:
                (self.fixture.target / ".git" / "FETCH_HEAD").write_text(
                    f"{initial}\t\tbranch\n", encoding="utf-8",
                )
            return oid

        with patch.object(app, "_fetched_commit", side_effect=change):
            self.assertEqual(self.update(), "skipped")
        self.assertEqual(self.fixture.target_head(), initial)
        self.assertEqual(calls, 2)

    def test_ignored_collision_fails_without_overwriting_file(self):
        (self.fixture.writer / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", ".gitignore")
        self.fixture.git(self.fixture.writer, "commit", "-m", "ignore")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        self.fixture.git(self.fixture.target, "pull", "--ff-only")
        ignored = self.fixture.target / "ignored.txt"
        ignored.write_text("keep\n", encoding="utf-8")
        (self.fixture.writer / "ignored.txt").write_text("remote\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", "-f", "ignored.txt")
        self.fixture.git(self.fixture.writer, "commit", "-m", "tracked")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        with self.assertRaises(app.ClonerError):
            self.update()
        self.assertEqual(ignored.read_text(), "keep\n")

    def test_linked_worktree_with_upstream_can_update(self):
        linked = self.fixture.root / "linked"
        self.fixture.git(self.fixture.writer, "worktree", "add", "-b", "linked", str(linked), "origin/main")
        self.fixture.git(linked, "config", "branch.linked.remote", "origin")
        self.fixture.git(linked, "config", "branch.linked.merge", "refs/heads/main")
        self.fixture.push_change("two\n")
        expected = self.fixture.remote_head()
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.clone(app.Repository("linked", str(self.fixture.remote)), self.fixture.root, False), "updated")
        self.assertEqual(self.fixture.git(linked, "rev-parse", "HEAD").stdout.strip(), expected)

    def test_stale_tracking_ref_is_recreated(self):
        self.fixture.git(self.fixture.target, "update-ref", "-d", "refs/remotes/origin/main")
        self.fixture.push_change("two\n")
        fetched = self.fixture.remote_head()
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.target_head(), fetched)

    def test_url_mismatch_and_no_upstream_are_skipped(self):
        other = self.fixture.root / "other.git"
        self.fixture.git(self.fixture.root, "init", "--bare", str(other))
        self.fixture.git(self.fixture.target, "remote", "set-url", "origin", str(other))
        self.assertEqual(self.update(), "skipped")
        self.fixture.git(self.fixture.target, "config", "--unset-all", "branch.main.remote")
        self.assertEqual(self.update(), "skipped")

    def test_pushurl_is_not_part_of_fetch_identity(self):
        self.fixture.git(self.fixture.target, "config", "remote.origin.pushurl", str(self.fixture.root / "push-only.git"))
        self.fixture.push_change("two\n")
        self.assertEqual(self.update(), "updated")

    def test_saved_hooks_are_not_run_and_config_is_unchanged(self):
        hooks = self.fixture.root / "saved hooks"
        hooks.mkdir()
        sentinel = self.fixture.root / "hook-ran"
        hook = hooks / "post-merge"
        hook.write_text(
            f"#!/bin/sh\nprintf ran > '{sentinel.as_posix()}'\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)
        reference_hook = hooks / "reference-transaction"
        reference_hook.write_text(
            f"#!/bin/sh\nprintf ran > '{sentinel.as_posix()}'\n",
            encoding="utf-8",
        )
        reference_hook.chmod(0o755)
        self.fixture.git(self.fixture.target, "config", "core.hooksPath", str(hooks))
        config = self.fixture.target / ".git" / "config"
        before = config.read_bytes()
        self.fixture.push_change("hooks\n")
        real_git = app._git
        calls = []

        def observe_git(target, args, hooks_path=None, **kwargs):
            calls.append((Path(target), Path(hooks_path) if hooks_path is not None else None, tuple(args)))
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_git", side_effect=observe_git):
            self.assertEqual(self.update(), "updated")
        self.assertFalse(sentinel.exists())
        self.assertEqual(config.read_bytes(), before)
        self.assertTrue(calls)
        hook_paths = {str(path) for _, path, _ in calls}
        self.assertEqual(len(hook_paths), 1)
        self.assertIn(" ", next(iter(hook_paths)))
        self.assertTrue(all(path.is_absolute() for target, path, _ in calls))
        self.assertTrue(all(target == Path(os.path.abspath(self.fixture.target)) for target, _, _ in calls))
        self.assertTrue(all("-C" not in args for _, _, args in calls))
        fetches = [args for _, _, args in calls if args and args[0] == "fetch"]
        merges = [args for _, _, args in calls if args and args[0] == "merge"]
        self.assertEqual(len(fetches), 1)
        self.assertIn("--refmap=", fetches[0])
        self.assertFalse(any(arg.startswith("+") for arg in fetches[0]))
        self.assertEqual(len(merges), 1)
        self.assertIn("--ff-only", merges[0])
        self.assertIn("--no-autostash", merges[0])
        self.assertIn("--no-overwrite-ignore", merges[0])

    def test_noncolliding_ignored_file_is_preserved_during_update(self):
        (self.fixture.writer / ".gitignore").write_text("local-only.txt\n", encoding="utf-8")
        self.fixture.git(self.fixture.writer, "add", ".gitignore")
        self.fixture.git(self.fixture.writer, "commit", "-m", "ignore")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        self.fixture.git(self.fixture.target, "pull", "--ff-only")
        ignored = self.fixture.target / "local-only.txt"
        ignored.write_text("keep\n", encoding="utf-8")
        self.fixture.push_change("tracked-after-ignore\n")
        self.assertEqual(self.update(), "updated")
        self.assertEqual(ignored.read_text(), "keep\n")

    def test_submodule_recursion_setting_is_overridden_per_command(self):
        self.fixture.git(self.fixture.target, "config", "submodule.recurse", "true")
        self.fixture.push_change("no-recursion\n")
        self.assertEqual(self.update(), "updated")

    def test_dirty_submodule_is_skipped_and_recursion_is_not_attempted(self):
        subremote = self.fixture.root / "subremote.git"
        subwriter = self.fixture.root / "subwriter"
        self.fixture.git(self.fixture.root, "init", "--bare", str(subremote))
        self.fixture.git(self.fixture.root, "init", str(subwriter))
        self.fixture.git(subwriter, "config", "user.name", "Fixture User")
        self.fixture.git(subwriter, "config", "user.email", "fixture@example.com")
        self.fixture.git(subwriter, "symbolic-ref", "HEAD", "refs/heads/main")
        (subwriter / "sub.txt").write_text("sub\n", encoding="utf-8")
        self.fixture.git(subwriter, "add", "sub.txt")
        self.fixture.git(subwriter, "commit", "-m", "sub")
        self.fixture.git(subwriter, "remote", "add", "origin", str(subremote))
        self.fixture.git(subwriter, "push", "-u", "origin", "main")
        self.fixture.git(subremote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.fixture.git(self.fixture.writer, "submodule", "add", str(subremote), "submodule")
        self.fixture.git(self.fixture.writer, "add", ".gitmodules", "submodule")
        self.fixture.git(self.fixture.writer, "commit", "-m", "submodule")
        self.fixture.git(self.fixture.writer, "push", "origin", "main")
        self.fixture.git(self.fixture.target, "pull", "--ff-only", "origin", "main")
        self.fixture.git(self.fixture.target, "submodule", "update", "--init")
        (self.fixture.target / "submodule" / "sub.txt").write_text("dirty\n", encoding="utf-8")
        self.fixture.push_change("parent-after-submodule\n")
        self.fixture.git(self.fixture.target, "config", "submodule.recurse", "true")
        self.assertEqual(self.update(), "skipped")

    def test_fetch_state_race_is_skipped_without_retry(self):
        self.fixture.push_change("race\n")
        real_snapshot = app._snapshot
        calls = 0

        def racing_snapshot(*args):
            nonlocal calls
            calls += 1
            snapshot = real_snapshot(*args)
            if calls == 2:
                return replace(snapshot, head_oid="0" * 40)
            return snapshot

        with patch.object(app, "_remote_identity", side_effect=self.local_identity), \
                patch.object(app, "_snapshot", side_effect=racing_snapshot):
            self.assertEqual(app.clone(self.repo(), self.fixture.root, False), "skipped")
        self.assertEqual(calls, 2)

    def test_postcondition_branch_change_fails_without_rollback(self):
        self.fixture.push_change("postcondition\n")
        real_git = app._git

        def branch_race(target, args, hooks_path=None, **kwargs):
            result = real_git(target, args, hooks_path, **kwargs)
            if args and args[0] == "merge":
                merged = self.fixture.git(self.fixture.target, "rev-parse", "HEAD").stdout.strip()
                self.fixture.git(self.fixture.target, "branch", "raced", merged)
                self.fixture.git(self.fixture.target, "symbolic-ref", "HEAD", "refs/heads/raced")
            return result

        with patch.object(app, "_remote_identity", side_effect=self.local_identity), \
                patch.object(app, "_git", side_effect=branch_race):
            with self.assertRaisesRegex(app.ClonerError, "unexpected HEAD"):
                app.clone(self.repo(), self.fixture.root, False)
        self.assertEqual(
            self.fixture.git(self.fixture.target, "symbolic-ref", "-q", "HEAD").stdout.strip(),
            "refs/heads/raced",
        )

    def test_git_update_error_does_not_stop_next_repository(self):
        target2 = self.fixture.root / "target2"
        self.fixture.git(self.fixture.root, "clone", "--branch", "main", str(self.fixture.remote), str(target2))
        self.fixture.git(target2, "config", "user.name", "Fixture User")
        self.fixture.git(target2, "config", "user.email", "fixture@example.com")
        self.fixture.push_change("next\n")
        config = self.fixture.root / "run.json"
        config.write_text(
            json.dumps({
                "destination": str(self.fixture.root.parent),
                "sources": [{"name": self.fixture.root.name}],
            }),
            encoding="utf-8",
        )
        repositories = [
            app.Repository("target", str(self.fixture.remote)),
            app.Repository("target2", str(self.fixture.remote)),
        ]
        real_git = app._git

        def fail_first(target, args, hooks_path=None, **kwargs):
            if Path(target).name == "target" and args and args[0] == "fetch":
                raise app.ClonerError("simulated fetch failure")
            return real_git(target, args, hooks_path, **kwargs)

        with patch.object(app, "_remote_identity", side_effect=self.local_identity), \
                patch.object(app, "repositories", return_value=repositories), \
                patch.object(app, "_git", side_effect=fail_first):
            self.assertEqual(app.run(config, False), 1)
        self.assertEqual(self.fixture.git(target2, "rev-parse", "HEAD").stdout.strip(), self.fixture.remote_head())

    def test_multiple_fetch_urls_are_skipped(self):
        self.fixture.git(self.fixture.target, "config", "--add", "remote.origin.url", str(self.fixture.root / "other.git"))
        self.fixture.push_change("two\n")
        self.assertEqual(self.update(), "skipped")

    def test_explicit_fetch_does_not_update_other_refs(self):
        self.fixture.git(self.fixture.target, "branch", "keep")
        self.fixture.git(self.fixture.target, "tag", "keep-tag")
        before_branch = self.fixture.git(self.fixture.target, "rev-parse", "refs/heads/keep").stdout.strip()
        before_tag = self.fixture.git(self.fixture.target, "rev-parse", "refs/tags/keep-tag").stdout.strip()
        self.fixture.push_change("two\n")
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.fixture.git(self.fixture.target, "rev-parse", "refs/heads/keep").stdout.strip(), before_branch)
        self.assertEqual(self.fixture.git(self.fixture.target, "rev-parse", "refs/tags/keep-tag").stdout.strip(), before_tag)

    def test_detached_head_is_skipped(self):
        self.fixture.git(self.fixture.target, "checkout", "--detach", "HEAD")
        self.assertEqual(self.update(), "skipped")

    def assert_unreadable_head_fails(self):
        self.fixture.lose_head_commit(self.fixture.target)
        repo = replace(self.repo(), fetch_all=True)
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run), \
                    patch.object(app, "_remote_identity", side_effect=self.local_identity), \
                    self.assertRaisesRegex(app.ClonerError, "^HEAD names a commit that cannot be read$"):
                app.clone(repo, self.fixture.root, dry_run)
        self.assertFalse((self.fixture.target / ".git" / "FETCH_HEAD").exists())

    def test_unreadable_head_commit_fails(self):
        self.assert_unreadable_head_fails()

    def test_unreadable_detached_head_commit_fails(self):
        self.fixture.git(self.fixture.target, "switch", "--detach")
        self.assert_unreadable_head_fails()

    def test_batch_with_an_unreadable_head_exits_1_and_continues(self):
        self.fixture.lose_head_commit(self.fixture.target)
        source = self.fixture.root.name
        config = self.fixture.root / "batch.json"
        for jobs, copy in ((1, "cloned"), (2, "unchanged")):
            config.write_text(json.dumps({"destination": str(self.fixture.root.parent), "jobs": jobs, "sources": [{
                "name": source, "provider": "git",
                "repositories": [{"name": name, "url": str(self.fixture.remote)} for name in ("target", "copy")],
            }]}), encoding="utf-8")
            self.output.truncate(0)
            with self.subTest(jobs=jobs), patch.object(app, "_remote_identity", side_effect=self.local_identity):
                self.assertEqual(app.run(config), 1)
                output = self.output.getvalue()
                self.assertIn(f"FAIL  {source}/target | HEAD names a commit that cannot be read | ", output)
                self.assertIn("skipped=0 planned=0 failed=1", output)
                self.assertIn(f"{copy}=1", output)

    def test_batch_dry_run_with_an_unreadable_head_exits_1_and_continues(self):
        copy = self.fixture.root / "copy"
        self.fixture.git(self.fixture.root, "clone", str(self.fixture.remote), str(copy))
        self.fixture.lose_head_commit(self.fixture.target)
        source = self.fixture.root.name
        config = self.fixture.root / "batch.json"
        config.write_text(json.dumps({"destination": str(self.fixture.root.parent), "sources": [{
            "name": source, "provider": "git",
            "repositories": [{"name": name, "url": str(self.fixture.remote)} for name in ("target", "copy")],
        }]}), encoding="utf-8")
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            self.assertEqual(app.run(config, dry_run=True), 1)
        output = self.output.getvalue()
        self.assertIn(f"1 | {source}/target | FAIL | {self.fixture.target}", output)
        self.assertIn(f"2 | {source}/copy | UPDATE? | {copy}", output)
        self.assertIn(f"FAIL  {source}/target | HEAD names a commit that cannot be read | ", output)
        self.assertIn("skipped=0 planned=1 failed=1", output)

    def test_non_git_directory_is_skipped_without_git_or_temp(self):
        target = self.fixture.root / "empty"
        target.mkdir()
        with patch.object(app.subprocess, "run") as run, \
                patch.object(app.tempfile, "TemporaryDirectory") as temporary:
            self.assertEqual(app.clone(app.Repository("empty", "https://example.com/repo"), self.fixture.root, False), "skipped")
        run.assert_not_called()
        temporary.assert_not_called()

    def dry_run(self):
        with patch.object(app, "_remote_identity", side_effect=self.local_identity):
            return app.clone(self.repo(), self.fixture.root, True)

    def test_dry_run_existing_directory_runs_only_read_only_git(self):
        with patch.object(app.subprocess, "run", wraps=app.subprocess.run) as run, \
                patch.object(app.tempfile, "TemporaryDirectory") as temporary:
            self.assertEqual(self.dry_run(), "planned")
        self.assertTrue(run.call_args_list)
        for call in run.call_args_list:
            self.assertIn("--no-optional-locks", call.args[0])
            self.assertNotIn("fetch", call.args[0])
        temporary.assert_not_called()
        self.assertIn("local checks passed", self.output.getvalue())

    def test_dry_run_reports_the_reason_an_update_would_be_skipped(self):
        (self.fixture.target / "untracked.txt").write_text("local", encoding="utf-8")
        self.assertEqual(self.dry_run(), "skipped")
        self.assertIn("working tree or index has local changes", self.output.getvalue())

    def test_dry_run_without_git_leaves_eligibility_unchecked(self):
        with patch.object(app.shutil, "which", return_value=None), \
                patch.object(app.subprocess, "run") as run:
            self.assertEqual(self.dry_run(), "planned")
        run.assert_not_called()
        self.assertIn("eligibility not checked", self.output.getvalue())

    def test_dry_run_missing_target_does_not_create_parent(self):
        parent = self.fixture.root / "absent"
        repo = app.Repository("repo", "git@example.com:p/repo.git")
        with patch.object(app.subprocess, "run") as run, \
                patch.object(app.tempfile, "TemporaryDirectory") as temporary:
            self.assertEqual(app.clone(repo, parent, True), "planned")
        self.assertFalse(parent.exists())
        run.assert_not_called()
        temporary.assert_not_called()

    def test_prepare_cleanup_failure_reports_path(self):
        hooks = self.fixture.root / "prepare hooks"
        hooks.mkdir()
        (hooks / "occupied").write_text("x", encoding="utf-8")

        class BrokenTemporary:
            name = str(hooks)

            def cleanup(self):
                raise OSError("cannot remove")

        with patch.object(app.tempfile, "TemporaryDirectory", return_value=BrokenTemporary()):
            with self.assertRaises(app.ClonerError):
                self.update()
        self.assertIn(str(hooks), self.output.getvalue())
        shutil.rmtree(hooks)

    def test_git_error_and_cleanup_failure_preserve_original_error(self):
        hooks = self.fixture.root / "error hooks"
        hooks.mkdir()

        class BrokenTemporary:
            name = str(hooks)

            def cleanup(self):
                raise OSError("cannot remove")

        with patch.object(app.tempfile, "TemporaryDirectory", return_value=BrokenTemporary()), \
                patch.object(app, "_snapshot", side_effect=app.ClonerError("fetch setup failed")):
            with self.assertRaisesRegex(app.ClonerError, "fetch setup failed"):
                self.update()
        self.assertIn(str(hooks), self.output.getvalue())
        shutil.rmtree(hooks)

    def test_keyboard_interrupt_and_cleanup_failure_preserve_130_path(self):
        hooks = self.fixture.root / "interrupt hooks"
        hooks.mkdir()

        class BrokenTemporary:
            name = str(hooks)

            def cleanup(self):
                raise OSError("cannot remove")

        with patch.object(app.tempfile, "TemporaryDirectory", return_value=BrokenTemporary()), \
                patch.object(app, "_snapshot", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.update()
        self.assertIn(str(hooks), self.output.getvalue())
        shutil.rmtree(hooks)

    def test_success_with_cleanup_failure_is_not_reported_as_updated(self):
        hooks = self.fixture.root / "success hooks"
        hooks.mkdir()
        self.fixture.push_change("cleanup\n")

        class BrokenTemporary:
            name = str(hooks)

            def cleanup(self):
                raise OSError("cannot remove")

        with patch.object(app.tempfile, "TemporaryDirectory", return_value=BrokenTemporary()):
            with self.assertRaisesRegex(app.ClonerError, "Temporary hooks directory cleanup failed"):
                self.update()
        self.assertIn(str(hooks), self.output.getvalue())
        shutil.rmtree(hooks)

    def test_existing_file_is_preserved(self):
        file_target = self.fixture.root / "file-target"
        file_target.write_text("keep", encoding="utf-8")
        self.assertEqual(app.clone(app.Repository("file-target", "https://example.com/repo"), self.fixture.root, False), "skipped")
        self.assertEqual(file_target.read_text(), "keep")

    @unittest.skipUnless(os.name == "nt", "Windows junction contract")
    def test_windows_junction_is_preserved_without_git(self):
        junction = self.fixture.root / "junction-target"
        subprocess.run(
            ["cmd", "/d", "/c", "mklink", "/J", str(junction), str(self.fixture.target)],
            check=True, capture_output=True,
        )
        try:
            self.assertTrue(app._is_reparse_point(junction))
            with patch.object(app.subprocess, "run") as run, \
                    patch.object(app.tempfile, "TemporaryDirectory") as temporary:
                self.assertEqual(
                    app.clone(
                        app.Repository(junction.name, "https://example.com/repo"),
                        self.fixture.root, False,
                    ),
                    "skipped",
                )
            run.assert_not_called()
            temporary.assert_not_called()
            self.assertTrue(junction.is_dir())
            self.assertEqual((self.fixture.target / "file.txt").read_text(), "one\n")
        finally:
            junction.rmdir()

    def test_symlink_is_preserved(self):
        file_target = self.fixture.root / "link-source"
        file_target.write_text("keep", encoding="utf-8")
        link = self.fixture.root / "link-target"
        try:
            link.symlink_to(file_target)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are unavailable")
        self.assertEqual(app.clone(app.Repository("link-target", "https://example.com/repo"), self.fixture.root, False), "skipped")
        self.assertTrue(link.is_symlink())


class CloneFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = io.StringIO()
        self.stdout = redirect_stdout(self.output)
        self.stderr = redirect_stderr(self.output)
        self.stdout.__enter__()
        self.stderr.__enter__()
        self.addCleanup(self.stderr.__exit__, None, None, None)
        self.addCleanup(self.stdout.__exit__, None, None, None)

    def tearDown(self):
        self.temp.cleanup()

    def test_new_clone_success_and_existing_invalid_git_is_failed(self):
        repo = app.Repository("repo", "git@example.com:p/repo.git")

        def fake_clone(args, check):
            target = Path(args[-1])
            target.mkdir()
            (target / ".git").mkdir()
            (target / "file").write_text("content", encoding="utf-8")

        with patch.object(app.subprocess, "run", side_effect=fake_clone) as run:
            self.assertEqual(app.clone(repo, self.root, False), "cloned")
        self.assertEqual(run.call_count, 1)
        self.assertEqual((self.root / "repo/file").read_text(), "content")
        with self.assertRaises(app.ClonerError):
            app.clone(repo, self.root, False)

    def test_failed_clone_not_marked_complete(self):
        repo = app.Repository("repo", "git@example.com:p/repo.git")

        def fake_clone(args, check):
            Path(args[-1]).mkdir()
            raise subprocess.CalledProcessError(128, args)

        with patch.object(app.subprocess, "run", side_effect=fake_clone):
            with self.assertRaises(app.ClonerError):
                app.clone(repo, self.root, False)
        self.assertFalse((self.root / "repo").exists())
        self.assertEqual(len(list(self.root.glob(".clone-*"))), 1)

    def test_invalid_paths_and_remote_helpers(self):
        for name in ("..", "../escape", "a/b", "a\\b", "CON", "trailing."):
            with self.assertRaises(app.ClonerError):
                app.folder_name(name)
        with self.assertRaises(app.ClonerError):
            app.clone(app.Repository("repo", "ext::command"), self.root, True)

    def test_source_failure_continues_and_counts_six_result_kinds(self):
        config = self.root / "config.json"
        config.write_text(json.dumps({"sources": [{"name": "a"}, {"name": "b"}]}), encoding="utf-8")
        repo = app.Repository("repo", "git@example.com:p/repo.git")
        with patch.object(app, "repositories", side_effect=[app.ClonerError("failure"), [repo]]):
            self.assertEqual(app.run(config, True), 1)
        output = self.output.getvalue()
        self.assertIn("planned=1", output)
        self.assertIn("updated=0 unchanged=0 skipped=0", output)
        self.assertFalse((self.root / "clones").exists())

    def test_clone_failure_continues(self):
        config = self.root / "config.json"
        config.write_text(json.dumps({"sources": [{"name": "a"}]}), encoding="utf-8")
        repo = app.Repository("repo", "git@example.com:p/repo.git")
        other = app.Repository("other", "git@example.com:p/other.git")
        with patch.object(app, "repositories", return_value=[repo, other]), \
                patch.object(app, "clone", side_effect=[app.ClonerError("failure"), "planned"]):
            self.assertEqual(app.run(config, True), 1)
        self.assertIn("planned=1 failed=1", self.output.getvalue())

    def test_only_safe_skips_return_zero(self):
        config = self.root / "config.json"
        config.write_text(json.dumps({"sources": [{"name": "a"}]}), encoding="utf-8")
        repo = app.Repository("repo", "git@example.com:p/repo.git")
        with patch.object(app, "repositories", return_value=[repo]), \
                patch.object(app, "clone", return_value="skipped"):
            self.assertEqual(app.run(config, True), 0)
        self.assertIn("failed=0", self.output.getvalue())

    def test_main_returns_130_on_interrupt(self):
        with patch.object(app, "run", side_effect=KeyboardInterrupt), \
                patch("sys.argv", ["repo_cloner.py", "--batch"]):
            self.assertEqual(app.main(), 130)
        self.assertIn("Interrupted", self.output.getvalue())

    def test_all_six_counts_are_unique_per_repository(self):
        config = self.root / "config.json"
        config.write_text(json.dumps({"sources": [{"name": "a"}]}), encoding="utf-8")
        repos = [app.Repository(str(index), "git@example.com:p/repo.git") for index in range(6)]
        with patch.object(app, "repositories", return_value=repos), \
                patch.object(
                    app,
                    "clone",
                    side_effect=["cloned", "updated", "unchanged", "skipped", "planned", app.ClonerError("failure")],
                ):
            self.assertEqual(app.run(config, True), 1)
        self.assertIn(
            "cloned=1 updated=1 unchanged=1 skipped=1 planned=1 failed=1",
            self.output.getvalue(),
        )


class DestinationSelectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "settings" / "repos.json"
        self.config.parent.mkdir()
        self.data = {
            "destination": "../copies",
            "sources": [{
                "name": "chosen",
                "provider": "git",
                "repositories": [
                    {"name": "renamed", "url": "git@github.com:org/original.git"},
                ],
            }],
        }
        self.output = io.StringIO()
        stdout = redirect_stdout(self.output)
        stderr = redirect_stderr(self.output)
        stdout.__enter__()
        stderr.__enter__()
        self.addCleanup(stderr.__exit__, None, None, None)
        self.addCleanup(stdout.__exit__, None, None, None)

    def save(self):
        self.config.write_text(json.dumps(self.data), encoding="utf-8")

    def test_config_relative_destination_and_offline_preview(self):
        self.save()
        with patch.object(app, "Api") as api, \
                patch.object(app.subprocess, "run") as git, \
                patch.object(app.tempfile, "TemporaryDirectory") as temporary:
            self.assertEqual(app.run(self.config, True), 0)
        api.assert_not_called()
        git.assert_not_called()
        temporary.assert_not_called()
        target = self.root / "copies" / "chosen" / "renamed"
        self.assertIn(f"PLAN  CLONE git@github.com:org/original.git -> {target}", self.output.getvalue())
        self.assertFalse(target.parent.exists())

    def test_cli_relative_destination_uses_working_directory(self):
        self.save()
        old_cwd = Path.cwd()
        os.chdir(self.root)
        try:
            with patch("sys.argv", [
                "repo_cloner.py", "--batch", "--config", str(self.config),
                "--destination", "command copies", "--dry-run",
            ]):
                self.assertEqual(app.main(), 0)
        finally:
            os.chdir(old_cwd)
        self.assertIn(str(self.root / "command copies" / "chosen" / "renamed"), self.output.getvalue())
        self.assertFalse((self.root / "command copies").exists())
        self.assertFalse((self.root / "copies").exists())

    def test_absolute_destination_overrides_config_and_routes_real_run(self):
        self.save()
        destination = self.root / "absolute copies"
        with patch.object(app.shutil, "which", return_value="git"), \
                patch.object(app, "clone", return_value="cloned") as clone:
            self.assertEqual(app.run(self.config, destination=destination), 0)
        clone.assert_called_once_with(
            app.Repository("renamed", "git@github.com:org/original.git"),
            destination / "chosen", False,
        )

    def test_config_destination_expands_home(self):
        self.data["destination"] = "~/copies"
        self.save()
        with patch.dict(os.environ, {"HOME": str(self.root), "USERPROFILE": str(self.root)}):
            self.assertEqual(app.run(self.config, True), 0)
        self.assertIn(str(self.root / "copies" / "chosen" / "renamed"), self.output.getvalue())

    def test_filters_are_case_sensitive_and_exclude_wins(self):
        source = self.data["sources"][0]
        source["include"] = ["api-*", "web-?"]
        source["exclude"] = ["*-old"]
        source["repositories"] = [
            {"name": name, "url": f"https://example.com/{name}.git"}
            for name in ("api-core", "api-old", "web-a", "API-extra", "notes")
        ]
        self.save()
        with patch.object(app, "clone", return_value="planned") as clone:
            self.assertEqual(app.run(self.config, True), 0)
        self.assertEqual([call.args[0].name for call in clone.call_args_list], ["api-core", "web-a"])
        self.assertIn("skipped=3 planned=2 failed=0", self.output.getvalue())

    def test_exclude_only_can_select_nothing_without_creating_folders(self):
        self.data["sources"][0]["exclude"] = ["*"]
        self.save()
        with patch.object(app, "clone") as clone:
            self.assertEqual(app.run(self.config, True), 0)
        clone.assert_not_called()
        self.assertIn("skipped=1 planned=0 failed=0", self.output.getvalue())
        self.assertFalse((self.root / "copies").exists())

    def test_api_name_errors_do_not_abort_filtered_repository_processing(self):
        self.data["sources"][0].update({
            "provider": "github", "organization": "org", "include": ["*"],
        })
        self.data["sources"][0].pop("repositories")  # a github source has no repository list
        self.save()
        valid = app.Repository("valid", "https://example.com/valid.git")
        with patch.object(app, "repositories", return_value=[
            app.Repository(None, "https://example.com/bad.git"),
            app.Repository("../escape", "https://example.com/bad.git"),
            valid,
        ]), patch.object(app, "clone", return_value="planned") as clone:
            self.assertEqual(app.run(self.config, True), 1)
        clone.assert_called_once_with(valid, self.root / "copies" / "chosen", True)
        self.assertIn("skipped=0 planned=1 failed=2", self.output.getvalue())

    def test_invalid_patterns_fail_before_listing_or_cloning(self):
        for key in ("include", "exclude"):
            for invalid in ("*", None, [""], ["  "], [1]):
                with self.subTest(key=key, invalid=invalid):
                    self.data["sources"][0][key] = invalid
                    self.save()
                    with patch.object(app, "repositories") as repositories, \
                            patch.object(app, "clone") as clone, \
                            self.assertRaises(app.ClonerError):
                        app.run(self.config, True)
                    repositories.assert_not_called()
                    clone.assert_not_called()
            del self.data["sources"][0][key]

    def test_invalid_destination_is_reported_before_listing(self):
        for invalid in ("", " ", None, 12, []):
            with self.subTest(destination=invalid):
                self.data["destination"] = invalid
                self.save()
                with patch.object(app, "repositories") as repositories, \
                        self.assertRaises(app.ClonerError):
                    app.run(self.config, True)
                repositories.assert_not_called()

    def test_invalid_explicit_source_does_not_block_the_next_source(self):
        self.data["sources"].insert(0, {
            "name": "invalid", "provider": "git",
            "repositories": [{"name": "bad", "url": "ext::command"}],
        })
        self.save()
        self.assertEqual(app.run(self.config, True), 1)
        self.assertIn("planned=1 failed=1", self.output.getvalue())

    def test_existing_preview_skips_and_redacts_invalid_url(self):
        target = self.root / "renamed"
        target.mkdir()
        with patch.object(app.subprocess, "run") as git, \
                patch.object(app.tempfile, "TemporaryDirectory") as temporary:
            self.assertEqual(app.clone(
                app.Repository("renamed", "https://secret@example.com/repo.git"),
                self.root, True,
            ), "skipped")
        git.assert_not_called()
        temporary.assert_not_called()
        self.assertIn("configured remote URL is not safely identifiable", self.output.getvalue())
        self.assertNotIn("secret", self.output.getvalue())


if __name__ == "__main__":
    unittest.main()
