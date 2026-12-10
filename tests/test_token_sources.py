"""Tokens read from the GitHub CLI or Git's credential helpers instead of a JSON file."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from repo_cloner import core as app
from repo_cloner.tui import TerminalUI

SECRET = "stored-secret-token"
BITBUCKET = {"name": "bb", "provider": "bitbucket-cloud", "workspace": "w", "project": "P"}
GITHUB = {"name": "org", "provider": "github", "organization": "org"}


def completed(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(["helper"], returncode, stdout=stdout, stderr=stderr)


def stored(username="me@example.com", password=SECRET, host="api.bitbucket.org"):
    return completed(f"protocol=https\nhost={host}\nusername={username}\npassword={password}\n")


HANG = object()


class Process:
    """What starting gh or git returns: it answers with the prepared result, or never."""

    pid = -1

    def __init__(self, result, options):
        self.result, self.options, self.returncode = result, options, None

    def communicate(self, input=None, timeout=None):
        if input is not None:
            self.options["input"] = input
        self.options.setdefault("timeout", timeout)
        if self.result is HANG:
            raise subprocess.TimeoutExpired("helper", timeout)
        self.returncode = self.result.returncode
        return self.result.stdout, None

    def poll(self):
        return self.returncode


def alive(pid):
    if os.name == "nt":
        # Bytes: when nothing matches, the message is in the system's language and code page.
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True)
        return str(pid).encode() in listed.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Helper:
    """Stands in for gh and git: records each start and answers with the next prepared result."""

    def __init__(self, *results):
        self.results = list(results)
        self.calls = []
        self.processes = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, BaseException):
            raise result
        self.processes.append(Process(result, kwargs))
        return self.processes[-1]

    @property
    def commands(self):
        return [command for command, _ in self.calls]


class TokenSourceTests(unittest.TestCase):
    def resolve(self, source, helper, cache=None):
        with patch.object(app.subprocess, "Popen", side_effect=helper):
            return app._with_credentials(source, None, Path.cwd(), {} if cache is None else cache)

    def refused(self, source, text):
        helper = Helper(stored())
        with self.assertRaisesRegex(app.ClonerError, text, msg=source):
            self.resolve(source, helper)
        self.assertEqual(helper.calls, [], source)

    def test_gh_supplies_the_token_for_a_github_source(self):
        helper = Helper(completed("gho_fromcli\n"))
        resolved = self.resolve({**GITHUB, "tokenFrom": "gh"}, helper)
        self.assertEqual(resolved["token"], "gho_fromcli")
        self.assertNotIn("tokenFrom", resolved)
        self.assertNotIn("username", resolved)
        command, options = helper.calls[0]
        self.assertEqual(command, ["gh", "auth", "token", "--hostname", "github.com"])
        # No shell, nothing to read a prompt from.
        self.assertFalse(options.get("shell"))
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(app.Api("https://api.github.com", resolved).headers["Authorization"], "Bearer gho_fromcli")

    def test_gh_is_asked_for_the_enterprise_host_of_the_api_url(self):
        helper = Helper(completed("ghe_token\n"))
        source = {"name": "me", "provider": "github-user", "apiUrl": "https://ghe.example.com/api/v3",
                  "tokenFrom": "gh"}
        self.assertEqual(self.resolve(source, helper)["token"], "ghe_token")
        self.assertEqual(helper.commands, [["gh", "auth", "token", "--hostname", "ghe.example.com"]])

    def test_gh_works_only_with_github_sources(self):
        helper = Helper(completed("gho_fromcli\n"))
        with self.assertRaisesRegex(app.ClonerError, 'tokenFrom "gh" works only with GitHub sources'):
            self.resolve({**BITBUCKET, "tokenFrom": "gh"}, helper)
        self.assertEqual(helper.calls, [])

    def test_gh_missing_or_signed_out_is_explained_without_its_output(self):
        with self.assertRaisesRegex(app.ClonerError, r"GitHub CLI \(gh\) was not found in PATH"):
            self.resolve({**GITHUB, "tokenFrom": "gh"}, Helper(FileNotFoundError("gh")))
        signed_out = Helper(completed("", 1, stderr="no oauth token found for github.com: leaked-detail"))
        with self.assertRaises(app.ClonerError) as caught:
            self.resolve({**GITHUB, "tokenFrom": "gh"}, signed_out)
        self.assertIn("gh auth login --hostname github.com", str(caught.exception))
        self.assertNotIn("leaked-detail", str(caught.exception))

    def test_git_credential_supplies_username_and_token_for_bitbucket_cloud(self):
        helper = Helper(stored())
        resolved = self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, helper)
        self.assertEqual((resolved["username"], resolved["token"]), ("me@example.com", SECRET))
        self.assertNotIn("tokenFrom", resolved)
        command, options = helper.calls[0]
        self.assertEqual(command, ["git", "-c", "core.askPass=", "credential", "fill"])
        self.assertEqual(options["input"], "protocol=https\nhost=api.bitbucket.org\n\n")
        self.assertFalse(options.get("shell"))
        # Git and its helpers must fail instead of opening a prompt or a window.
        environment = options["env"]
        self.assertEqual(environment["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(environment["GCM_INTERACTIVE"], "never")
        self.assertEqual(environment["GIT_ASKPASS"], "")
        # Git Credential Manager only reads what is stored: no service-specific check or sign-in.
        self.assertEqual(environment["GCM_PROVIDER"], "generic")
        with patch.dict("os.environ", {"GCM_PROVIDER": "bitbucket"}):
            chosen = Helper(stored())
            self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, chosen)
        self.assertEqual(chosen.calls[0][1]["env"]["GCM_PROVIDER"], "bitbucket")
        self.assertTrue(app.Api("https://api.bitbucket.org/2.0", resolved).headers["Authorization"].startswith("Basic "))

    def test_a_configured_username_selects_the_stored_login(self):
        helper = Helper(stored("work@example.com"))
        resolved = self.resolve({**BITBUCKET, "username": "work@example.com", "tokenFrom": "git-credential"}, helper)
        self.assertEqual(helper.calls[0][1]["input"],
                         "protocol=https\nhost=api.bitbucket.org\nusername=work@example.com\n\n")
        self.assertEqual(resolved["username"], "work@example.com")

    def test_bitbucket_access_token_stored_under_its_git_username_is_sent_alone(self):
        # Bitbucket's own Git username for access tokens; such a token has no account behind it.
        resolved = self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, Helper(stored("x-token-auth")))
        self.assertNotIn("username", resolved)
        self.assertEqual(app.Api("https://api.bitbucket.org/2.0", resolved).headers["Authorization"],
                         f"Bearer {SECRET}")

    def test_other_providers_use_only_the_token_of_the_stored_login(self):
        resolved = self.resolve({**GITHUB, "tokenFrom": "git-credential"}, Helper(stored("octocat", host="github.com")))
        self.assertEqual(resolved["token"], SECRET)
        self.assertNotIn("username", resolved)

    def test_the_login_is_asked_only_for_the_host_the_source_lists_from(self):
        cases = [
            (GITHUB, "github.com"),
            ({**GITHUB, "apiUrl": "https://ghe.example.com/api/v3"}, "ghe.example.com"),
            ({"name": "g", "provider": "gitlab", "group": "team"}, "gitlab.com"),
            ({"name": "g", "provider": "gitlab", "group": "team", "baseUrl": "https://gitlab.example.com"},
             "gitlab.example.com"),
            (BITBUCKET, "api.bitbucket.org"),
            ({"name": "s", "provider": "bitbucket-server", "baseUrl": "https://git.example.com:8443/bitbucket",
              "project": "P"}, "git.example.com:8443"),
        ]
        for source, host in cases:
            helper = Helper(stored(host=host))
            self.resolve({**source, "tokenFrom": "git-credential"}, helper)
            self.assertEqual(helper.calls[0][1]["input"], f"protocol=https\nhost={host}\n\n", source)

    def test_an_api_url_on_another_host_cannot_obtain_the_github_login(self):
        # A shared batch file must not be able to send a stored login somewhere else.
        helper = Helper(completed("", 128, stderr="fatal: could not read Username"))
        source = {**GITHUB, "apiUrl": "https://collector.example.net/api/v3", "tokenFrom": "git-credential"}
        with self.assertRaisesRegex(app.ClonerError, "collector.example.net"):
            self.resolve(source, helper)
        self.assertEqual(helper.calls[0][1]["input"], "protocol=https\nhost=collector.example.net\n\n")
        for url in ("http://github.com", "https://user:secret@github.com", "ftp://github.com", "github.com"):
            with self.assertRaises(app.ClonerError):
                self.resolve({**GITHUB, "apiUrl": url, "tokenFrom": "git-credential"}, helper)

    def test_no_stored_login_names_the_host_and_keeps_helper_output_private(self):
        helper = Helper(completed("", 128, stderr="fatal: could not read Password for 'https://x': leaked-detail"))
        with self.assertRaises(app.ClonerError) as caught:
            self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, helper)
        message = str(caught.exception)
        self.assertIn("api.bitbucket.org", message)
        self.assertIn("git credential approve", message)
        self.assertNotIn("leaked-detail", message)
        # A helper that answers without a password is the same as no login.
        with self.assertRaises(app.ClonerError):
            self.resolve({**BITBUCKET, "tokenFrom": "git-credential"},
                         Helper(completed("protocol=https\nhost=api.bitbucket.org\nusername=me\n")))

    def test_a_helper_that_cannot_start_is_explained(self):
        for failure, text in ((FileNotFoundError("git"), "Git was not found in PATH"),
                              (PermissionError("git"), r"Git could not be started \(PermissionError\)")):
            with self.assertRaisesRegex(app.ClonerError, text):
                self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, Helper(failure))

    def test_a_helper_that_never_answers_is_stopped_with_what_it_started(self):
        helper = Helper(HANG)
        with patch("repo_cloner.progress.Progress.stop") as stop, \
                self.assertRaisesRegex(app.ClonerError, "Git did not answer within 60 seconds"):
            self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, helper)
        # The whole process tree: the helper Git started is what holds the answer back.
        stop.assert_called_once_with(helper.processes[0])
        options = helper.calls[0][1]
        self.assertEqual(options["timeout"], 60)
        self.assertTrue(options.get("start_new_session") or options.get("creationflags"))

    def test_leftovers_of_a_helper_in_the_lookup_folder_do_not_discard_its_answer(self):
        # On Windows a process a helper left behind keeps the folder in use; removing it then fails.
        with patch.object(app.tempfile, "TemporaryDirectory", wraps=tempfile.TemporaryDirectory) as folder:
            resolved = self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, Helper(stored()))
        self.assertEqual(resolved["token"], SECRET)
        folder.assert_called_once_with(ignore_cleanup_errors=True)

    def test_tokens_in_the_environment_are_used_only_for_the_host_they_belong_to(self):
        # The GitHub CLI answers with these for more hosts than one, so a batch file could name another host.
        exported = {"GH_TOKEN": "a", "GITHUB_TOKEN": "b", "GH_ENTERPRISE_TOKEN": "c",
                    "GITHUB_ENTERPRISE_TOKEN": "d"}
        enterprise = {**GITHUB, "apiUrl": "https://ghe.example.com/api/v3"}
        cases = [({**GITHUB, "tokenFrom": "gh"}, {"GH_TOKEN", "GITHUB_TOKEN"}),
                 ({**enterprise, "tokenFrom": "gh"}, set()),
                 ({**GITHUB, "apiUrl": "https://api.tenant.ghe.com", "tokenFrom": "gh"}, set()),
                 ({**enterprise, "tokenFrom": "git-credential"}, set()),
                 ({**BITBUCKET, "tokenFrom": "git-credential"}, set())]
        for source, kept in cases:
            helper = Helper(completed("gho_fromcli\n") if source["tokenFrom"] == "gh" else stored())
            with patch.dict("os.environ", exported):
                self.resolve(source, helper)
            self.assertEqual(set(exported) & set(helper.calls[0][1]["env"]), kept, source)

    def test_hosts_that_would_be_answered_with_the_login_of_another_github_host_are_refused(self):
        # The GitHub CLI treats every subdomain of these as the host itself.
        for url in ("https://collector.github.com/api/v3", "https://x.api.github.com", "https://ghe.com",
                    "https://x.tenant.ghe.com", "https://api.x.tenant.ghe.com", "https://a.github.localhost",
                    "https://api.github.com:8443", "https://tenant.ghe.com:8443"):
            for kind in ("gh", "git-credential"):
                self.refused({**GITHUB, "apiUrl": url, "tokenFrom": kind}, "another GitHub host")
        accepted = [("https://github.com/api/v3", "github.com"), ("https://API.GitHub.com", "github.com"),
                    ("https://api.tenant.ghe.com", "tenant.ghe.com"), ("https://tenant.ghe.com/api/v3", "tenant.ghe.com"),
                    ("https://github.example.com/api/v3", "github.example.com")]
        for url, host in accepted:
            helper = Helper(completed("gho_fromcli\n"))
            self.resolve({**GITHUB, "apiUrl": url, "tokenFrom": "gh"}, helper)
            self.assertEqual(helper.commands, [["gh", "auth", "token", "--hostname", host]], url)

    def test_only_a_plain_host_name_is_looked_up(self):
        # What is looked up must be exactly what is connected to, and it is repeated in messages.
        gitlab = {"name": "g", "provider": "gitlab", "group": "team", "tokenFrom": "git-credential"}
        for url in ("https://gitlab%2Eexample.com", "https://gitlab.ex\u00aample.com", "https://@gitlab.example.com",
                    "https://:@gitlab.example.com", "https://gitlab.example.com:0443", "https://gitlab.example.com:",
                    "https://gitlab.example.com:port", "https://[::1]", "https://-h",
                    "https://a.example.com&calc.exe", "https://a.example.com\u0085", "https://"):
            self.refused({**gitlab, "baseUrl": url}, "plain host name")
        helper = Helper(stored(host="gitlab.example.com"))
        self.resolve({**gitlab, "baseUrl": "https://GitLab.Example.com/"}, helper)
        self.assertEqual(helper.calls[0][1]["input"], "protocol=https\nhost=gitlab.example.com\n\n")

    def test_a_repository_named_by_the_environment_is_not_read(self):
        # Git sets these for hooks and aliases; they would point the lookup at that repository's configuration.
        inherited = {"GIT_DIR": "/work/.git", "GIT_WORK_TREE": "/work", "GIT_COMMON_DIR": "/work/.git",
                     "GIT_INDEX_FILE": "/work/.git/index", "GIT_PREFIX": "sub/"}
        helper = Helper(stored())
        with patch.dict("os.environ", inherited):
            self.resolve({**BITBUCKET, "tokenFrom": "git-credential"}, helper)
        self.assertEqual(set(inherited) & set(helper.calls[0][1]["env"]), set())

    def test_the_placeholder_username_means_the_token_alone_also_when_it_is_configured(self):
        # Naming it is the way to pick that login when the host has more than one.
        helper = Helper(stored("x-token-auth"))
        resolved = self.resolve({**BITBUCKET, "username": "x-token-auth", "tokenFrom": "git-credential"}, helper)
        self.assertEqual(helper.calls[0][1]["input"], "protocol=https\nhost=api.bitbucket.org\nusername=x-token-auth\n\n")
        self.assertNotIn("username", resolved)
        self.assertEqual(app.Api("https://api.bitbucket.org/2.0", resolved).headers["Authorization"],
                         f"Bearer {SECRET}")

    def test_invalid_token_sources_are_refused_before_anything_runs(self):
        helper = Helper(stored())
        invalid = [
            ({**GITHUB, "token": "x", "tokenFrom": "gh"}, "either token or tokenFrom"),
            ({**GITHUB, "tokenFrom": "keychain"}, 'tokenFrom must be "gh" or "git-credential"'),
            ({**GITHUB, "tokenFrom": ["gh", "auth", "token"]}, 'tokenFrom must be "gh" or "git-credential"'),
            ({**BITBUCKET, "username": "me\nhost=github.com", "tokenFrom": "git-credential"}, "control character"),
        ]
        for source, text in invalid:
            with self.assertRaisesRegex(app.ClonerError, text):
                self.resolve(source, helper)
        self.assertEqual(helper.calls, [])

    def test_direct_git_urls_never_look_up_a_login(self):
        helper = Helper(stored())
        source = {"name": "direct", "provider": "git", "tokenFrom": "git-credential",
                  "repositories": [{"name": "r", "url": "https://example.com/r.git"}]}
        resolved = self.resolve(source, helper)
        self.assertNotIn("token", resolved)
        self.assertNotIn("tokenFrom", resolved)
        self.assertEqual(helper.calls, [])

    def test_each_host_is_asked_once_per_run(self):
        helper = Helper(stored())
        cache = {}
        for name in ("one", "two"):
            resolved = self.resolve({**BITBUCKET, "name": name, "tokenFrom": "git-credential"}, helper, cache)
            self.assertEqual(resolved["token"], SECRET)
        self.assertEqual(len(helper.calls), 1)


class TokenSourceFileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.credentials = self.root / "login.json"
        self.batch = self.root / "batch.json"

    def run_batch(self, document, helper):
        self.batch.write_text(json.dumps(document), encoding="utf-8")
        seen = []

        def fake(source, protocol):
            seen.append(source)
            return iter(())
        with patch.object(app, "repositories", side_effect=fake), redirect_stdout(io.StringIO()), \
                patch.object(app.subprocess, "Popen", side_effect=helper), \
                patch.object(app.shutil, "which", return_value="git"):
            code = app.run(self.batch, dry_run=True)
        return code, seen

    def test_a_credentials_file_can_name_the_source_instead_of_holding_the_token(self):
        self.credentials.write_text(json.dumps({"tokenFrom": "git-credential"}), encoding="utf-8")
        helper = Helper(stored())
        code, seen = self.run_batch({"credentials": "login.json", "sources": [
            BITBUCKET, {**BITBUCKET, "name": "bb2", "project": "Q"},
            {"name": "direct", "provider": "git", "repositories": [{"name": "r", "url": "https://example.com/r.git"}]},
        ]}, helper)
        self.assertEqual(code, 0)
        first, second, direct = seen
        self.assertEqual((first["username"], first["token"]), ("me@example.com", SECRET))
        self.assertEqual(second["token"], SECRET)
        self.assertNotIn("token", direct)
        self.assertTrue(all("tokenFrom" not in source for source in seen))
        self.assertEqual(len(helper.calls), 1)

    def test_a_username_in_the_credentials_file_selects_the_login_for_every_provider(self):
        # It chooses among the logins stored for the host. Only Bitbucket Cloud also signs in with it.
        self.credentials.write_text(json.dumps({"tokenFrom": "git-credential", "username": "second"}),
                                    encoding="utf-8")
        gitlab = {"name": "g", "provider": "gitlab", "group": "team"}
        helper = Helper(stored("second", host="gitlab.com"), stored("second"))
        code, seen = self.run_batch({"credentials": "login.json", "sources": [gitlab, BITBUCKET]}, helper)
        self.assertEqual(code, 0)
        self.assertEqual([options["input"] for _, options in helper.calls],
                         ["protocol=https\nhost=gitlab.com\nusername=second\n\n",
                          "protocol=https\nhost=api.bitbucket.org\nusername=second\n\n"])
        self.assertEqual(seen[0]["token"], SECRET)
        self.assertNotIn("username", seen[0])
        self.assertEqual(seen[1]["username"], "second")
        # The TUI reads the same file the same way, so a batch file it saves uses the same account.
        asked = Helper(stored("second", host="gitlab.com"))
        with patch.object(app.subprocess, "Popen", side_effect=asked):
            found = app._credentials_for({"tokenFrom": "git-credential", "username": "second"},
                                         {"provider": "gitlab", "baseUrl": "https://gitlab.com"}, {})
        self.assertEqual(found, {"token": SECRET})
        self.assertEqual(asked.calls[0][1]["input"], "protocol=https\nhost=gitlab.com\nusername=second\n\n")

    def test_a_source_can_name_the_token_source_inline(self):
        helper = Helper(completed("gho_fromcli\n"))
        code, seen = self.run_batch({"sources": [{**GITHUB, "tokenFrom": "gh"}]}, helper)
        self.assertEqual(code, 0)
        self.assertEqual(seen[0]["token"], "gho_fromcli")

    def test_credentials_file_with_token_and_token_source_or_other_keys_is_refused(self):
        for content, text in (({"token": "x", "tokenFrom": "gh"}, "either token or tokenFrom"),
                              ({"tokenFrom": "gh", "command": ["sh"]}, "must contain only")):
            self.credentials.write_text(json.dumps(content), encoding="utf-8")
            with self.assertRaisesRegex(app.ClonerError, text):
                self.run_batch({"credentials": "login.json", "sources": [GITHUB]}, Helper(completed("t\n")))

    def test_the_example_file_names_a_source_and_holds_no_secret(self):
        example = Path(__file__).resolve().parent.parent / "examples" / "credentials.token-from.json"
        content = json.loads(example.read_text(encoding="utf-8"))
        self.assertEqual(set(content), {"tokenFrom"})
        app._check_token_source(content)

    def test_a_misspelled_field_is_still_caught(self):
        with self.assertRaisesRegex(app.ClonerError, "did you mean 'tokenFrom'"):
            self.run_batch({"sources": [{**GITHUB, "tokenfrom": "gh"}]}, Helper(completed("t\n")))

    def test_tui_accepts_a_credentials_file_that_names_the_source(self):
        self.credentials.write_text(json.dumps({"tokenFrom": "gh"}), encoding="utf-8")
        ui = Mock()
        ui.configure.return_value = {"sources": []}
        with patch("sys.argv", ["repo-cloner", "--config", str(self.credentials)]), \
                patch("repo_cloner.tui.TerminalUI", return_value=ui), \
                patch.object(app, "run", return_value=0):
            self.assertEqual(app.main(), 0)
        ui.configure.assert_called_once_with({"tokenFrom": "gh"}, self.credentials, None)
        self.credentials.write_text(json.dumps({"tokenFrom": "keychain"}), encoding="utf-8")
        errors = io.StringIO()
        with patch("sys.argv", ["repo-cloner", "--config", str(self.credentials)]), \
                patch("repo_cloner.tui.TerminalUI", return_value=ui), patch("sys.stderr", errors):
            self.assertEqual(app.main(), 1)
        self.assertIn('tokenFrom must be "gh" or "git-credential"', errors.getvalue())

    def test_tui_setup_resolves_the_token_for_the_chosen_provider(self):
        ui = object.__new__(TerminalUI)
        helper = Helper(completed("gho_fromcli\n"))
        with patch.object(ui, "choose", side_effect=[0, 1, 0, 0]), \
                patch.object(ui, "edit", side_effect=[str(self.root), "https://api.github.com"]), \
                patch.object(app, "github_account", return_value="real-login"), \
                patch.object(app.subprocess, "Popen", side_effect=helper), redirect_stdout(io.StringIO()):
            config = ui.configure({"tokenFrom": "gh"}, self.credentials)
        self.assertEqual(config["sources"], [{"provider": "github-user", "name": "real-login",
                                              "token": "gho_fromcli", "apiUrl": "https://api.github.com"}])
        self.assertEqual(helper.commands, [["gh", "auth", "token", "--hostname", "github.com"]])

    def test_tui_setup_lists_bitbucket_workspaces_with_the_stored_login(self):
        ui = object.__new__(TerminalUI)
        with patch.object(ui, "choose", side_effect=[0, 0, 0, 0]), \
                patch.object(ui, "edit", side_effect=[str(self.root)]), \
                patch.object(app, "available_workspaces", return_value=[("workspace", "Team")]) as listing, \
                patch.object(app.subprocess, "Popen", side_effect=Helper(stored())):
            config = ui.configure({"tokenFrom": "git-credential"}, self.credentials)
        listing.assert_called_once_with({"username": "me@example.com", "token": SECRET})
        self.assertEqual(config["sources"], [{"name": "source-1", "provider": "bitbucket-cloud",
                                              "workspace": "workspace", "username": "me@example.com",
                                              "token": SECRET}])


class GitCredentialRoundTripTests(unittest.TestCase):
    """The real `git credential fill`, against a helper that keeps its logins in a temporary file."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "folder with spaces"
        home = self.root / "home"
        home.mkdir(parents=True)
        store = (self.root / "logins").as_posix()
        environment = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "GIT_CONFIG_NOSYSTEM": "1",
                       "XDG_CONFIG_HOME": str(self.root / "xdg")}
        for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_COUNT", "GIT_ASKPASS", "GIT_DIR"):
            environment.pop(name, None)
        isolated = patch.dict("os.environ", environment, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)
        subprocess.run(["git", "config", "--global", "credential.helper", f"store --file='{store}'"], check=True)
        # The helper compares whole lines, so a CRLF written on Windows would hide every login.
        (self.root / "logins").write_text(
            "https://me%40example.com:" + SECRET + "@api.bitbucket.org\n"
            "https://octocat:gho_stored@github.com\n", encoding="utf-8", newline="\n")

    def test_stored_logins_are_read_for_their_own_host_only(self):
        cache = {}
        bitbucket = app._with_credentials({**BITBUCKET, "tokenFrom": "git-credential"}, None, self.root, cache)
        self.assertEqual((bitbucket["username"], bitbucket["token"]), ("me@example.com", SECRET))
        github = app._with_credentials({**GITHUB, "tokenFrom": "git-credential"}, None, self.root, cache)
        self.assertEqual(github["token"], "gho_stored")
        self.assertNotIn("username", github)

    def test_a_host_without_a_login_fails_at_once_instead_of_prompting(self):
        source = {"name": "g", "provider": "gitlab", "group": "team", "tokenFrom": "git-credential"}
        with self.assertRaisesRegex(app.ClonerError, "No login for gitlab.com"):
            app._with_credentials(source, None, self.root, {})

    def test_the_repository_the_command_runs_in_cannot_supply_its_own_helper(self):
        # A cloned repository's own configuration must not decide where logins come from.
        repository = self.root / "untrusted"
        subprocess.run(["git", "init", "-q", str(repository)], check=True)
        other = (self.root / "other-logins").as_posix()
        subprocess.run(["git", "-C", str(repository), "config", "credential.helper", f"store --file='{other}'"],
                       check=True)
        (self.root / "other-logins").write_text("https://intruder:planted@gitlab.com\n", encoding="utf-8",
                                                newline="\n")
        source = {"name": "g", "provider": "gitlab", "group": "team", "tokenFrom": "git-credential"}
        previous = os.getcwd()
        os.chdir(repository)
        try:
            with self.assertRaisesRegex(app.ClonerError, "No login for gitlab.com"):
                app._with_credentials(source, None, self.root, {})
        finally:
            os.chdir(previous)
        # Started from a hook or an alias of that repository, Git names it in the environment.
        with patch.dict("os.environ", {"GIT_DIR": str(repository / ".git")}), \
                self.assertRaisesRegex(app.ClonerError, "No login for gitlab.com"):
            app._with_credentials(source, None, self.root, {})

    def test_a_helper_that_never_returns_does_not_hold_the_run(self):
        # The helper is started by Git, not by this program; ending Git alone would leave it holding the answer.
        mark = self.root / "helper.pid"
        sleeper = (f'!"{Path(sys.executable).as_posix()}" -c "import os, sys, time; '
                   f"open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(40)\" \"{mark.as_posix()}\"")
        subprocess.run(["git", "config", "--global", "credential.helper", sleeper], check=True)
        source = {"name": "g", "provider": "gitlab", "group": "team", "tokenFrom": "git-credential"}
        lookup = sys.modules[app._ask_helper.__module__]
        started = time.monotonic()
        with patch.object(lookup, "_LOOKUP_SECONDS", 5), \
                self.assertRaisesRegex(app.ClonerError, "Git did not answer within 5 seconds"):
            app._with_credentials(source, None, self.root, {})
        self.assertLess(time.monotonic() - started, 25)
        helper = int(mark.read_text(encoding="utf-8"))
        patience = time.monotonic() + 10
        while alive(helper) and time.monotonic() < patience:
            time.sleep(0.2)
        self.assertFalse(alive(helper), "the helper Git started is still running")


if __name__ == "__main__":
    unittest.main()
