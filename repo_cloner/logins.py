"""Where an API token comes from when it is not written in a file: the GitHub CLI or Git's credential helpers."""

from __future__ import annotations

import os
import subprocess
import tempfile
from urllib.parse import urlsplit

from .base import ClonerError, _ascii_host, required


_CREDENTIAL_KEYS = frozenset({"username", "token"})

# Instead of a token, credentials may name where the token is kept.
_TOKEN_FROM = "tokenFrom"
_TOKEN_SOURCES = ("gh", "git-credential")
_LOGIN_KEYS = _CREDENTIAL_KEYS | {_TOKEN_FROM}
# Bitbucket's Git username for workspace, project and repository access tokens: the token stands alone.
_TOKEN_ONLY_USERNAMES = frozenset({"x-token-auth"})
# How long gh or git may take to answer.
_LOOKUP_SECONDS = 60
# Git sets these for hooks and aliases. They name a repository, whose configuration a lookup would then read.
_GIT_REPOSITORY_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")
# Tokens the GitHub CLI takes from the environment instead of a stored login. It answers with the first pair for
# github.com and every *.ghe.com host, and with the second pair for any other host, so neither is bound to the
# host that is asked for.
_GH_TOKEN_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN")
_GH_ANY_HOST_TOKEN_VARIABLES = ("GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
# The GitHub CLI answers for every subdomain of these with the login of the host itself.
_GITHUB_HOST_FAMILIES = ("github.com", "ghe.com", "github.localhost")


def _check_token_source(values: dict) -> None:
    if _TOKEN_FROM not in values:
        return
    if "token" in values:
        raise ClonerError("Use either token or tokenFrom, not both")
    if values[_TOKEN_FROM] not in _TOKEN_SOURCES:
        raise ClonerError('tokenFrom must be "gh" or "git-credential"')


def _github_login_host(host: str, port: int | None) -> str:
    """The host a GitHub login is stored under for an API host.

    The GitHub CLI, and Git Credential Manager's GitHub support, answer for a subdomain of
    github.com or of a ghe.com tenant with the login of that host. There only the API hosts
    GitHub documents are accepted, so a token cannot be sent to a different host.
    """
    family = next((name for name in _GITHUB_HOST_FAMILIES if host == name or host.endswith("." + name)), None)
    if family is None:
        return host if port is None else f"{host}:{port}"
    labels = host.split(".")
    if port is None and all(labels):
        if host in ("github.com", "api.github.com"):
            return "github.com"
        if host == "github.localhost":
            return host
        if family == "ghe.com" and (len(labels) == 3 or len(labels) == 4 and labels[0] == "api"):
            # <tenant>.ghe.com, whose API is api.<tenant>.ghe.com
            return ".".join(labels[-3:])
    raise ClonerError(f"tokenFrom cannot be used with {host}: it would be answered with the login of "
                      "another GitHub host")


def _credential_host(source: dict) -> str:
    """The host whose stored login this source may use: the service it lists repositories from.

    It is derived from the provider, never written next to the login, so a configuration
    cannot ask for the login of one service and send it to another.
    """
    provider = source.get("provider")
    if provider in ("github", "github-user"):
        base = source.get("apiUrl", "https://api.github.com")
    elif provider == "gitlab":
        base = source.get("baseUrl", "https://gitlab.com")
    elif provider == "bitbucket-cloud":
        base = "https://api.bitbucket.org"
    elif provider == "bitbucket-server":
        base = required(source, "baseUrl")
    else:
        raise ClonerError(f"Unsupported provider: {provider}")
    parsed = port = None
    if isinstance(base, str) and not any(ord(char) <= 32 or ord(char) == 127 for char in base):
        try:
            parsed = urlsplit(base)
            port = parsed.port
        except ValueError:
            parsed = None
    host = _ascii_host(parsed.hostname) if parsed is not None and parsed.hostname else None
    # A plain host name and at most a port: what is looked up is then exactly what is connected to,
    # and it can be repeated in a message.
    if (host is None or parsed.scheme != "https" or host.startswith("-")
            or parsed.netloc.lower() != (host if port is None else f"{host}:{port}")):
        raise ClonerError("tokenFrom needs an HTTPS API URL with a plain host name and no credentials")
    if provider in ("github", "github-user"):
        return _github_login_host(host, port)
    return host if port is None else f"{host}:{port}"


def _ask_helper(command: list[str], program: str, host: str, *, input: str | None = None) -> str | None:
    """Run gh or git to read the login stored for host; None when it reports none.

    It can fail but does not ask, it is stopped after _LOOKUP_SECONDS, and what it prints is never shown.
    """
    env = os.environ.copy()
    unbound = _GH_ANY_HOST_TOKEN_VARIABLES if host == "github.com" else (
        *_GH_ANY_HOST_TOKEN_VARIABLES, *_GH_TOKEN_VARIABLES)
    for name in (*_GIT_REPOSITORY_VARIABLES, *unbound):
        env.pop(name, None)
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_ASKPASS="", SSH_ASKPASS="")
    # Git Credential Manager: hand back what is stored as it is, without a service-specific
    # check, refresh or sign-in. A provider the user chose stays.
    env.setdefault("GCM_PROVIDER", "generic")
    # Its own process group, so that whatever it starts can be stopped together with it.
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    # An empty folder, so the configuration of a repository the command happens to run in is not read.
    # A process that a helper left behind can keep the folder in use; that must not discard the answer.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as neutral:
        env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.abspath(neutral))
        try:
            process = subprocess.Popen(
                command, cwd=neutral, env=env, shell=False, text=True, encoding="utf-8", errors="replace",
                stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **group)
        except FileNotFoundError:
            raise ClonerError(f"{program} was not found in PATH") from None
        except OSError as exc:
            raise ClonerError(f"{program} could not be started ({type(exc).__name__})") from None
        try:
            output, _ = process.communicate(input, timeout=_LOOKUP_SECONDS)
        except subprocess.TimeoutExpired:
            # A helper Git started may be what waits, and it holds the pipe: end the whole tree,
            # then give the pipe a moment instead of waiting for it without a limit.
            from .progress import Progress

            Progress.stop(process)
            try:
                process.communicate(timeout=5)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
            raise ClonerError(f"{program} did not answer within {_LOOKUP_SECONDS} seconds") from None
    return output if process.returncode == 0 else None


def _gh_login(host: str) -> dict:
    output = _ask_helper(["gh", "auth", "token", "--hostname", host], "GitHub CLI (gh)", host)
    token = (output or "").strip()
    if not token or len(token.split()) != 1:
        raise ClonerError(f"GitHub CLI has no login for {host}; run: gh auth login --hostname {host}")
    return {"token": token}


def _git_credential_login(host: str, username: str | None) -> dict:
    request = f"protocol=https\nhost={host}\n" + (f"username={username}\n" if username else "") + "\n"
    output = _ask_helper(["git", "-c", "core.askPass=", "credential", "fill"], "Git", host, input=request)
    fields = dict(line.split("=", 1) for line in (output or "").splitlines() if "=" in line)
    if not fields.get("password"):
        raise ClonerError(
            f"No login for {host} in Git's credential helpers. Store one first: run \"git credential approve\", "
            f"enter protocol=https, host={host}, username=<name> and password=<token> on separate lines, "
            "then an empty line")
    login = {"token": fields["password"]}
    if fields.get("username"):
        login["username"] = fields["username"]
    return login


def _token_from_store(source: dict, cache: dict, select: str | None = None) -> dict:
    """Replace tokenFrom in a source with the token it names, read for that source's own host.

    select names the stored login to take when the source has no username of its own.
    """
    if _TOKEN_FROM not in source:
        return source
    _check_token_source(source)
    resolved = {key: value for key, value in source.items() if key != _TOKEN_FROM}
    provider = source.get("provider")
    if provider == "git":
        return resolved
    kind = source[_TOKEN_FROM]
    if kind == "gh" and provider not in ("github", "github-user"):
        raise ClonerError('tokenFrom "gh" works only with GitHub sources; use "git-credential" for other providers')
    username = source.get("username", select)
    if username is not None and (not isinstance(username, str) or not username
                                 or any(ord(char) < 32 or ord(char) == 127 for char in username)):
        raise ClonerError("Invalid control character in setting: username")
    host = _credential_host(source)
    key = (_TOKEN_FROM, kind, host, username)
    if key not in cache:
        cache[key] = _gh_login(host) if kind == "gh" else _git_credential_login(host, username)
    login = cache[key]
    resolved["token"] = login["token"]
    if provider == "bitbucket-cloud":
        # Sign in with the configured name, else the stored one. The placeholder means the token alone.
        name = resolved.get("username", login.get("username"))
        if name is None or name in _TOKEN_ONLY_USERNAMES:
            resolved.pop("username", None)
        else:
            resolved["username"] = name
    return resolved


def _with_login_file(source: dict, values: dict, cache: dict) -> dict:
    """A source with the login of a credentials file: the token for every API provider, the username
    for Bitbucket Cloud only. With tokenFrom, the file's username also picks the stored login."""
    resolved = dict(source)
    for key in ("token", _TOKEN_FROM):
        if key in values:
            resolved[key] = values[key]
    if source.get("provider") == "bitbucket-cloud" and "username" in values:
        resolved["username"] = values["username"]
    return _token_from_store(resolved, cache, values.get("username"))


def _credentials_for(credentials: dict, source: dict, cache: dict) -> dict:
    """TUI: the username and token for source, looked up now when the file only says where the token is."""
    if _TOKEN_FROM not in credentials:
        return credentials
    described = {key: value for key, value in source.items() if key not in _LOGIN_KEYS}
    resolved = _with_login_file(described, credentials, cache)
    return {key: resolved[key] for key in ("username", "token") if key in resolved}
