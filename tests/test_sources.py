from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from repo_cloner import core as app


class Stdin(io.StringIO):
    def __init__(self, text="", tty=False):
        super().__init__(text)
        self.tty = tty

    def isatty(self):
        return self.tty


class SourceTestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "batch.json"

    def run_batch(self, document, *, dry_run=True, stdin=None, **kwargs):
        self.config.write_text(json.dumps({"destination": "./clones", **document}), encoding="utf-8")
        targets = []

        def clone(repo, parent, dry):
            targets.append(parent / repo.name)
            return "planned" if dry else "cloned"

        output = io.StringIO()
        with patch.object(app, "clone", side_effect=clone), \
                patch.object(app.sys, "stdin", stdin or Stdin()), \
                patch.object(app.shutil, "which", return_value="git"), \
                redirect_stdout(output), redirect_stderr(output):
            code = app.run(self.config, dry_run, **kwargs)
        return code, targets, output.getvalue()


class GitLabTests(SourceTestCase):
    def item(self, path, **extra):
        return {"path": path, "ssh_url_to_repo": f"git@git.example.com:platform/{path}.git",
                "http_url_to_repo": f"https://git.example.com/platform/{path}.git",
                "namespace": {"name": "Platform", "full_path": "platform"}, **extra}

    def source(self, **extra):
        return {"name": "work", "provider": "gitlab", "baseUrl": "https://git.example.com",
                "group": "platform/apps", "token": "test-secret", **extra}

    def test_group_projects_are_listed_page_by_page_with_bearer_auth(self):
        headers = []

        def get(api, url):
            headers.append(api.headers["Authorization"])
            page = parse_qs(urlsplit(url).query)["page"][0]
            return [self.item(f"repo-{index}") for index in range(100)] if page == "1" else [self.item("last")]

        with patch.object(app.Api, "get", autospec=True, side_effect=get) as api_get:
            repos = list(app.repositories(self.source(), "ssh"))
        self.assertEqual(len(repos), 101)
        self.assertEqual(repos[-1].name, "last")
        self.assertEqual(repos[-1].url, "git@git.example.com:platform/last.git")
        self.assertEqual(set(headers), {"Bearer test-secret"})
        url = urlsplit(api_get.call_args_list[0].args[1])
        self.assertEqual(url.netloc, "git.example.com")
        # The group path is one URL segment, so its slash is encoded.
        self.assertTrue(api_get.call_args_list[0].args[1].startswith(
            "https://git.example.com/api/v4/groups/platform%2Fapps/projects?"))
        self.assertEqual(parse_qs(url.query)["include_subgroups"], ["false"])

    def test_protocol_subgroups_and_flags(self):
        items = [self.item("live"), self.item("old", archived=True),
                 self.item("copy", forked_from_project={"id": 1})]
        with patch.object(app.Api, "get", return_value=items) as get:
            repos = list(app.repositories(self.source(includeSubgroups=True), "https"))
        self.assertEqual(repos[0].url, "https://git.example.com/platform/live.git")
        self.assertEqual([(repo.archived, repo.fork) for repo in repos], [(False, False), (True, False), (False, True)])
        self.assertEqual(parse_qs(urlsplit(get.call_args.args[0]).query)["include_subgroups"], ["true"])
        with patch.object(app.Api, "get", return_value=items):
            code, targets, output = self.run_batch({"sources": [self.source(skipArchived=True, skipForks=True)]})
        self.assertEqual(code, 0, output)
        self.assertEqual(targets, [self.root / "clones" / "work" / "live"])

    def test_defaults_to_gitlab_com_and_requires_a_group(self):
        source = {"name": "oss", "provider": "gitlab", "group": "inkscape"}
        with patch.object(app.Api, "get", return_value=[]) as get:
            list(app.repositories(source, "ssh"))
        self.assertTrue(get.call_args.args[0].startswith("https://gitlab.com/api/v4/groups/inkscape/projects?"))
        with patch.object(app.Api, "get") as get, self.assertRaises(app.ClonerError):
            list(app.repositories({"name": "oss", "provider": "gitlab"}, "ssh"))
        get.assert_not_called()

    def test_project_layout_uses_the_last_group_segment(self):
        with patch.object(app.Api, "get", return_value=[self.item("live")]):
            code, targets, output = self.run_batch({"layout": "project", "sources": [self.source()]})
        self.assertEqual(code, 0, output)
        self.assertEqual(targets, [self.root / "clones" / "apps" / "live"])


class SourceDestinationTests(SourceTestCase):
    def git_source(self, name, **extra):
        return {"name": name, "provider": "git",
                "repositories": [{"name": "repo", "url": "https://example.com/repo.git"}], **extra}

    def test_source_destination_holds_the_repositories_directly(self):
        elsewhere = self.root / "elsewhere"
        code, targets, output = self.run_batch({"sources": [
            self.git_source("plain"),
            self.git_source("relative", destination="./work"),
            self.git_source("absolute", destination=str(elsewhere)),
        ]})
        self.assertEqual(code, 0, output)
        self.assertEqual(targets, [self.root / "clones" / "plain" / "repo",
                                   self.root / "work" / "repo", elsewhere / "repo"])

    def test_cli_destination_moves_only_sources_without_their_own(self):
        code, targets, output = self.run_batch(
            {"sources": [self.git_source("plain"), self.git_source("own", destination="./work")]},
            destination=self.root / "override")
        self.assertEqual(targets, [self.root / "override" / "plain" / "repo", self.root / "work" / "repo"])

    def test_project_list_nests_keys_below_the_source_destination(self):
        def listing(source, protocol):
            return iter([app.Repository("svc", f"https://example.com/{source['project']}.git", "Name")])

        with patch.object(app, "repositories", side_effect=listing):
            code, targets, output = self.run_batch({"sources": [{
                "name": "bb", "provider": "bitbucket-server", "baseUrl": "https://bb.example.com",
                "projects": ["A", "B"], "destination": "./work"}]})
        self.assertEqual(code, 0, output)
        self.assertEqual(targets, [self.root / "work" / "A" / "svc", self.root / "work" / "B" / "svc"])

    def test_two_sources_cannot_write_the_same_folder(self):
        code, targets, output = self.run_batch({"sources": [
            self.git_source("one", destination="./work"), self.git_source("two", destination="./work")]})
        self.assertEqual(code, 1)
        self.assertEqual(len(targets), 1)
        self.assertIn("Duplicate repository destination", output)

    def test_invalid_source_destination_stops_at_start(self):
        for bad in ("", "  ", 3, None):
            with self.subTest(value=bad), self.assertRaises(app.ClonerError):
                self.run_batch({"sources": [self.git_source("one", destination=bad)]})

    def test_real_run_locks_every_destination_and_status_knows_the_folder(self):
        inside = self.root / "clones" / "nested"
        document = {"sources": [self.git_source("plain"), self.git_source("own", destination=str(inside))]}
        code, targets, output = self.run_batch(document, dry_run=False)
        self.assertEqual(code, 0, output)
        self.assertTrue((self.root / "clones" / app._LOCK_NAME).exists())
        self.assertTrue((inside / app._LOCK_NAME).exists())
        # A folder a source names is not reported as unused by the configuration.
        (inside / "repo" / ".git").mkdir(parents=True)
        local_work = {"unpushedCommits": 0, "otherBranchCommits": 0, "changedFiles": 0,
                      "stashes": 0, "dirtyWorktrees": 0}
        with patch.object(app, "_inspect", return_value=("ok", "up to date", local_work)):
            code, _, output = self.run_batch(document, status=True)
        self.assertNotIn("EXTRA", output)


class StdinCredentialTests(SourceTestCase):
    def document(self):
        return {"credentials": "-", "sources": [
            {"name": "mine", "provider": "github-user"},
            {"name": "org", "provider": "github", "organization": "acme"}]}

    def test_token_is_read_once_from_standard_input(self):
        headers = []

        def get(api, url):
            headers.append(api.headers.get("Authorization"))
            return []

        with patch.object(app.Api, "get", autospec=True, side_effect=get):
            code, _, output = self.run_batch(self.document(), stdin=Stdin('{"token": "piped-secret"}'))
        self.assertEqual(code, 0, output)
        self.assertEqual(headers, ["Bearer piped-secret"] * 2)
        self.assertNotIn("piped-secret", output)

    def test_terminal_invalid_json_and_unknown_fields_are_rejected_without_echo(self):
        cases = [(Stdin(tty=True), "pipe it in"), (Stdin("not json piped-secret"), "not valid JSON"),
                 (Stdin('{"token": "piped-secret", "extra": 1}'), "only username and token")]
        for stdin, message in cases:
            with self.subTest(message=message), self.assertRaises(app.ClonerError) as raised:
                self.run_batch(self.document(), stdin=stdin)
            self.assertIn(message, str(raised.exception))
            self.assertNotIn("piped-secret", str(raised.exception))

    def test_interactive_mode_cannot_share_standard_input(self):
        with self.assertRaises(app.ClonerError) as raised:
            self.run_batch(self.document(), stdin=Stdin('{"token": "piped-secret"}'), interactive=True)
        self.assertIn("standard input", str(raised.exception))


if __name__ == "__main__":
    unittest.main()


class UnknownFieldTests(SourceTestCase):
    def git_source(self, **extra):
        return {"name": "personal", "provider": "git",
                "repositories": [{"name": "one", "url": "git@example.com:o/one.git"}], **extra}

    def message(self, document):
        with self.assertRaises(app.ClonerError) as raised:
            self.run_batch(document)
        return str(raised.exception)

    def test_misspelled_top_level_field_stops_at_start_with_a_suggestion(self):
        message = self.message({"fetchall": True, "sources": [self.git_source()]})
        self.assertIn("Unknown configuration field 'fetchall'", message)
        self.assertIn("did you mean 'fetchAll'?", message)

    def test_misspelled_source_field_names_the_source(self):
        message = self.message({"sources": [self.git_source(allowUntraced=True)]})
        self.assertIn("Unknown field 'allowUntraced' in source 'personal'", message)
        self.assertIn("did you mean 'allowUntracked'?", message)

    def test_field_of_another_provider_is_rejected(self):
        message = self.message({"sources": [{
            "name": "work", "provider": "gitlab", "group": "platform", "organization": "acme"}]})
        self.assertIn("Field 'organization' is not used by provider gitlab (source 'work')", message)

    def test_unknown_repository_entry_field_stops_at_start(self):
        source = self.git_source()
        source["repositories"][0]["branch"] = "main"
        message = self.message({"sources": [source]})
        self.assertIn("Unknown field 'branch' in repository 'one' of source 'personal'", message)

    def test_every_documented_field_is_accepted(self):
        document = {
            "credentials": "auth.json", "protocol": "https", "layout": "source", "submodules": True,
            "allowUntracked": True, "fetchAll": True, "jobs": 2,
            "sources": [self.git_source(destination="./mine", include=["o*"], exclude=["x*"],
                                        submodules=False, allowUntracked=False, fetchAll=False)],
        }
        (self.root / "auth.json").write_text(json.dumps({"token": "t"}), encoding="utf-8")
        code, targets, output = self.run_batch(document)
        self.assertEqual(code, 0, output)

    def test_specific_messages_still_win_over_the_generic_one(self):
        message = self.message({"sources": [{
            "name": "work", "provider": "bitbucket-cloud", "workspace": "w", "project": "P",
            "skipForks": True}]})
        self.assertIn("skipForks is only supported for GitHub and GitLab sources", message)
