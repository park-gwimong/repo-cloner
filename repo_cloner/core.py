"""Bulk clone and safely fast-forward Git repositories."""

from __future__ import annotations

from ._version import __version__

import argparse
from contextlib import ExitStack, contextmanager, redirect_stdout
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field, replace as _replace
import errno
from fnmatch import fnmatchcase
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Iterator
from urllib.parse import quote, urlencode, urlsplit
from uuid import uuid4
from .base import ClonerError, Repository, _ascii_host, folder_name, required
from .api import Api
from .logins import _LOGIN_KEYS, _TOKEN_FROM, _check_token_source, _token_from_store, _with_login_file
from .logins import _ask_helper, _credentials_for  # noqa: F401
from .export import batch_export
from .export import BatchExport, _portable_path, write_batch  # noqa: F401
from .fields import _check_fields


_git_process_runner = ContextVar("git_process_runner", default=None)
# SSH command cache while a batch runs without a terminal; None when prompts are allowed.
_unattended = ContextVar("unattended", default=None)
# Reasons for skipped repositories, collected so a batch can repeat them at the end.
_skip_reasons = ContextVar("skip_reasons", default=None)
# Dry-run checks already shown in the preview, scoped to this execution.
_PreviewChecks = dict[Path, tuple[bool, str | None] | ClonerError]
_preview_checks = ContextVar("preview_checks", default=None)
# True while repositories are processed side by side ("jobs" above 1).
_parallel = ContextVar("parallel", default=False)


def _run_git_process(command, **kwargs):
    runner = _git_process_runner.get()
    if runner is not None:
        return runner(command, **kwargs)
    ssh_commands = _unattended.get()
    if ssh_commands is not None:
        # Nobody can answer a prompt: fail instead of waiting for one forever.
        from .progress import noninteractive_environment

        if "input" not in kwargs:
            kwargs.setdefault("stdin", subprocess.DEVNULL)
        kwargs["env"] = noninteractive_environment(kwargs.get("cwd"), ssh_commands, keepalive=True)
    return subprocess.run(command, **kwargs)


def _is_terminal(stream) -> bool:
    """False for files, pipes and a missing stream (e.g. a Windows service has no stdin)."""
    try:
        return stream is not None and stream.isatty()
    except (AttributeError, ValueError):
        return False


def _skip_message(target: Path, reason: str) -> str:
    reasons = _skip_reasons.get()
    if reasons is not None:
        reasons.append(reason)
    return f"SKIP  {target} ({reason})"


class _SkipUpdate(Exception):
    """An existing repository cannot be updated without risking local state."""


class _NotWorktree(_SkipUpdate):
    """The target is not a verified worktree root. Never report its parent's local work."""


class _UnreadableHead(ClonerError):
    """HEAD names a commit that Git cannot read: the repository is damaged, not merely unborn."""

    def __init__(self):
        super().__init__("HEAD names a commit that cannot be read")


@dataclass(frozen=True)
class _Worktree:
    branch_ref: str | None
    head_oid: str | None
    markers: tuple[Path, ...]


@dataclass(frozen=True)
class _Upstream:
    remote: str
    source_ref: str
    tracking_ref: str
    raw_url: str
    effective_url: str
    # Publication can change the tracking tip without changing the upstream configuration.
    tracking_oid: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class _UpdateSnapshot:
    head_oid: str
    branch_ref: str
    upstream: _Upstream
    status: str
    hidden_index: tuple[str, ...]


_OID_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_REF_RE = re.compile(r"^refs/heads/[^/\x00]+(?:/[^/\x00]+)*$")
_TRACKING_RE = re.compile(r"^refs/remotes/[^/\x00]+(?:/[^/\x00]+)*$")
_PROGRESS_MARKERS = (
    "MERGE_HEAD", "rebase-apply", "rebase-merge", "CHERRY_PICK_HEAD", "REVERT_HEAD",
    "sequencer", "BISECT_START", "index.lock", "HEAD.lock", "config.lock", "packed-refs.lock", "shallow.lock",
)


def _remote_identity(url: str):
    """Return a strict, comparison-only identity for a supported Git URL.

    The result intentionally retains path, user and encoding spelling.  Only
    URL scheme spelling, ASCII host case and an omitted/default port are
    normalized.  ``None`` means the value is not a URL form that this tool can
    safely identify.
    """
    if (not isinstance(url, str) or not url or "\\" in url
            or any(ord(char) < 0x20 or ord(char) == 0x7F for char in url)
            or any(char.isspace() for char in url)):
        return None

    # SCP syntax is not parsed by urllib.  Keep its user and path verbatim.
    scp = re.fullmatch(r"(git)@([^:/\s]+):(.+)", url)
    if scp and "?" not in scp.group(3) and "#" not in scp.group(3):
        user, host, path = scp.groups()
        normalized_host = _ascii_host(host)
        if normalized_host is None:
            return None
        return ("scp", user, normalized_host, path)

    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme not in {"https", "ssh"} or not parsed.netloc:
            return None
        if parsed.netloc.endswith(":"):
            return None
        if ("?" in url or "#" in url or parsed.query or parsed.fragment
                or parsed.password is not None):
            return None
        host = parsed.hostname
        if not host:
            return None
        if not parsed.path:
            return None
        normalized_host = _ascii_host(host, ipv6=":" in host)
        if normalized_host is None:
            return None
        try:
            port = parsed.port
        except ValueError:
            return None
        default = 443 if scheme == "https" else 22
        normalized_port = default if port in (None, default) else port
        # urllib's hostname is not guaranteed to preserve a raw IPv6
        # spelling, so reject bracketed/ambiguous values rather than guessing.
        if ":" in host and not (urlsplit(url).netloc.startswith("[") or
                                re.search(r"@\[", urlsplit(url).netloc)):
            return None
        user = None
        if scheme == "ssh":
            # urlsplit exposes a decoded username on some Python versions;
            # parse the raw authority so user spelling remains strict.
            authority = parsed.netloc.rsplit("@", 1)
            if len(authority) == 2:
                user = authority[0]
                if not user or ":" in user or "@" in user:
                    return None
            elif "@" in parsed.netloc:
                return None
        elif parsed.username is not None or "@" in parsed.netloc:
            return None
        return (scheme, user, normalized_host, normalized_port, parsed.path)
    except ValueError:
        return None


def _git(
    target: Path,
    args: list[str],
    hooks_path: Path | None = None,
    *,
    read_only: bool = False,
    extra_config: tuple[str, ...] = (),
    check: bool = True,
    input: str | None = None,
) -> subprocess.CompletedProcess:
    """Run Git from one absolute cwd without invoking a shell; input, if given, is its standard input."""
    target_abs = Path(os.path.abspath(os.fspath(target)))
    # A repository's own config may name a command to run as core.fsmonitor;
    # never run it, just as saved hooks are never run.
    command = ["git", "-c", "core.fsmonitor=false"]
    if hooks_path is not None:
        hooks_abs = os.path.abspath(os.fspath(hooks_path))
        command.extend(["-c", f"core.hooksPath={hooks_abs}"])
    command.extend(extra_config)
    if read_only:
        command.append("--no-optional-locks")
    command.extend(args)
    try:
        return _run_git_process(
            command,
            cwd=str(target_abs),
            check=check,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            **({} if input is None else {"input": input}),
        )
    except FileNotFoundError:
        raise ClonerError("Git was not found in PATH. Install Git first.") from None
    except subprocess.CalledProcessError as exc:
        raise ClonerError(f"Git command failed (exit {exc.returncode})") from None
    except OSError as exc:
        raise ClonerError(f"Git command failed ({type(exc).__name__})") from None


def _decode_git_output(value: bytes | str | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "surrogateescape")
    if isinstance(value, str):
        return value
    return ""


def _git_stdout(result: subprocess.CompletedProcess) -> str:
    return _decode_git_output(result.stdout)


def _git_stderr(result: subprocess.CompletedProcess) -> str:
    return _decode_git_output(result.stderr)


def _expected_git_absence(result: subprocess.CompletedProcess, expected_exit_codes: tuple[int, ...]) -> bool:
    return result.returncode in expected_exit_codes and not _git_stderr(result)


def _git_result(
    target: Path,
    args: list[str],
    hooks_path: Path,
    *,
    expected_exit_codes: tuple[int, ...],
) -> subprocess.CompletedProcess | None:
    result = _git(target, args, hooks_path, read_only=True, check=False)
    if result.returncode == 0:
        return result
    if _expected_git_absence(result, expected_exit_codes):
        return None
    raise ClonerError(f"Git command failed (exit {result.returncode})")


def _git_optional(
    target: Path,
    args: list[str],
    hooks_path: Path,
    *,
    expected_exit_codes: tuple[int, ...] = (),
) -> str | None:
    result = _git_result(
        target,
        args,
        hooks_path,
        expected_exit_codes=expected_exit_codes,
    )
    if result is None:
        return None
    return _git_stdout(result).rstrip("\r\n")


def _git_required(target: Path, args: list[str], hooks_path: Path) -> str:
    result = _git(target, args, hooks_path, read_only=True)
    return _git_stdout(result).rstrip("\r\n")


def _single_line(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    lines = value.splitlines()
    if len(lines) != 1 or not lines[0]:
        return None
    return lines[0]


def _safe_ref(value: str, pattern: re.Pattern[str]) -> bool:
    if not pattern.fullmatch(value):
        return False
    if any(ord(char) < 0x20 or ord(char) == 0x7F or char.isspace() for char in value):
        return False
    if any(token in value for token in ("..", "@{", "*", "?", "\\", "^", "~", ":")):
        return False
    return not any(part in {"", ".", ".."} for part in value.split("/"))


def _fetch_destination(spec: str, source_ref: str) -> str | None:
    """Resolve one configured fetch refspec to the requested source."""
    if not isinstance(spec, str) or not spec or spec.startswith("^"):
        return None
    if spec.startswith("+"):
        spec = spec[1:]
    if spec.count(":") != 1:
        return None
    source, destination = spec.split(":", 1)
    if not source or not destination:
        return None
    if source == source_ref:
        return destination
    if source.endswith("/*") and destination.endswith("/*"):
        source_prefix = source[:-1]
        if source_ref.startswith(source_prefix):
            return destination[:-1] + source_ref[len(source_prefix):]
    return None


def _config_values(target: Path, key: str, hooks_path: Path) -> list[str]:
    result = _git_result(
        target,
        ["config", "--get-all", key],
        hooks_path,
        expected_exit_codes=(1,),
    )
    if result is None:
        return []
    value = _git_stdout(result).rstrip("\r\n")
    return value.splitlines() if value else []


def _upstream_config(target: Path, hooks_path: Path | None) -> dict[str, list[str]]:
    # Match only the section prefix. A branch name need not be valid UTF-8.
    result = _git_result(target, ["config", "--null", "--get-regexp", r"^(branch|remote|url)\."],
                         hooks_path, expected_exit_codes=(1,))
    if result is None:
        return {}
    values: dict[str, list[str]] = {}
    for entry in _git_stdout(result).split("\0")[:-1]:
        key, _, value = entry.partition("\n")  # Valueless keys have no separator.
        values.setdefault(key, []).append(value)
    # Preserve the line handling of config --get-all, including repeated and empty values.
    return {key: "\n".join(items).rstrip("\r\n").splitlines() for key, items in values.items()}


def _normalize_path(path: Path | str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(path))))


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _git_path_args(markers: tuple[str, ...]) -> list[str]:
    return [arg for marker in markers for arg in ("--git-path", marker)]


def _resolve_git_path(target: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else Path(os.path.abspath(target / path))


def _git_paths(target: Path, markers: tuple[str, ...], hooks_path: Path | None) -> tuple[Path, ...]:
    args = ["rev-parse", *_git_path_args(markers)]
    lines = _git_required(target, args, hooks_path).splitlines()
    if len(lines) != len(markers) or not all(lines):
        raise ClonerError("Git returned an invalid internal path")
    return tuple(_resolve_git_path(target, line) for line in lines)


def _oid(target: Path, ref: str, hooks_path: Path, *, optional: bool = False) -> str | None:
    args = ["rev-parse", "--verify", f"{ref}^{{commit}}"]
    if optional:
        args.insert(2, "--quiet")
        value = _git_optional(target, args, hooks_path, expected_exit_codes=(1,))
    else:
        value = _git_required(target, args, hooks_path)
    if value is None:
        if optional:
            return None
        raise ClonerError("Git did not return a commit ID")
    if not _OID_RE.fullmatch(value):
        raise ClonerError("Git returned an invalid commit ID")
    return value.lower()


def _raw_head(target: Path, hooks_path: Path | None) -> str | None:
    """Read HEAD without requiring its commit object to exist. An unborn branch has no value."""
    return _git_optional(target, ["rev-parse", "-q", "--verify", "HEAD"], hooks_path, expected_exit_codes=(1,))


def _head_oid(target: Path, hooks_path: Path | None) -> str | None:
    """The commit of HEAD, or None on an unborn branch. A commit that cannot be read is an error."""
    oid = _oid(target, "HEAD", hooks_path, optional=True)
    if oid is None and _raw_head(target, hooks_path) is not None:
        raise _UnreadableHead
    return oid


@dataclass(frozen=True)
class _RefInfo:
    oid: str
    symref: str
    upstream: str


def _list_refs(target: Path, hooks_path: Path | None, atoms: str, *patterns: str) -> tuple[list[list[str]], bool]:
    """One list of values per ref, starting with its object ID, and whether Git warned about a ref it left out."""
    result = _git(target, ["for-each-ref", f"--format=%(objectname) {atoms}", *patterns], hooks_path, read_only=True)
    # No value can contain a space: ref names never do.
    rows = [line.split(" ") for line in _git_stdout(result).split("\n") if line]
    if any(len(row) != atoms.count("%") + 1 or not _OID_RE.fullmatch(row[0]) for row in rows):
        raise ClonerError("Git returned an invalid ref listing")
    return rows, bool(_git_stderr(result))


def _read_refs(target: Path, hooks_path: Path | None, *refs: str) -> dict[str, _RefInfo]:
    """The given refs that exist. Git omits a broken or dangling ref, so a missing one needs a closer look."""
    rows, _ = _list_refs(target, hooks_path, "%(refname) %(symref) %(upstream)", *refs)
    # Git treats each argument as a prefix as well; keep exact matches only.
    return {ref: _RefInfo(oid.lower(), symref, upstream) for oid, ref, symref, upstream in rows if ref in refs}


def _direct_ref_oid(target: Path, ref: str, hooks_path: Path) -> str | None:
    info = _read_refs(target, hooks_path, ref).get(ref)
    if info is not None:
        if info.symref:
            raise _SkipUpdate("tracking ref became symbolic")
        return info.oid
    # for-each-ref omits dangling symrefs. Do not mistake one for an absent ref.
    if _git_optional(
        target, ["symbolic-ref", "-q", ref], hooks_path, expected_exit_codes=(1,)
    ) is not None:
        raise _SkipUpdate("tracking ref became symbolic")
    value = _git_optional(
        target, ["rev-parse", "--verify", "--quiet", ref], hooks_path,
        expected_exit_codes=(1,),
    )
    if value is not None and not _OID_RE.fullmatch(value):
        raise ClonerError("Git returned an invalid tracking object ID")
    return value.lower() if value is not None else None


def _fetched_commit(target: Path, hooks_path: Path) -> str:
    result = _git(target, ["rev-parse", "--git-path", "FETCH_HEAD", "FETCH_HEAD^{commit}"],
                  hooks_path, read_only=True, check=False)
    lines = _git_stdout(result).splitlines()
    if len(lines) != 2 or not lines[0]:
        raise ClonerError(f"Git command failed (exit {result.returncode})" if result.returncode
                          else "Git returned an invalid internal path")
    try:
        records = _resolve_git_path(target, lines[0]).read_text(
            encoding="utf-8", errors="surrogateescape",
        ).splitlines()
    except OSError as exc:
        raise ClonerError(f"Cannot read FETCH_HEAD ({type(exc).__name__})") from None
    if len(records) != 1 or "\t" not in records[0]:
        raise ClonerError("FETCH_HEAD must contain exactly one fetched branch")
    raw_oid = records[0].partition("\t")[0]
    if not _OID_RE.fullmatch(raw_oid):
        raise ClonerError("FETCH_HEAD contains an invalid object ID")
    # File and record errors take precedence over a failed revision lookup.
    if result.returncode:
        raise ClonerError(f"Git command failed (exit {result.returncode})")
    if lines[1].lower() != raw_oid.lower():
        raise ClonerError("FETCH_HEAD is not a direct commit")
    return raw_oid.lower()


def _publish_tracking(
    target: Path, ref: str, old_oid: str | None, fetched_oid: str, hooks_path: Path,
) -> None:
    if _direct_ref_oid(target, ref, hooks_path) != old_oid:
        raise _SkipUpdate("tracking ref changed before publication")
    if old_oid == fetched_oid:
        return
    result = _git(
        target,
        ["update-ref", "--no-deref", ref, fetched_oid, old_oid or "0" * len(fetched_oid)],
        hooks_path, check=False,
    )
    if result.returncode:
        if _direct_ref_oid(target, ref, hooks_path) != old_oid:
            raise _SkipUpdate("tracking ref changed during publication")
        raise ClonerError(f"Tracking ref publication failed (exit {result.returncode})")
    if _direct_ref_oid(target, ref, hooks_path) != fetched_oid:
        raise _SkipUpdate("tracking ref changed after publication")


def _hidden_index_entries(target: Path, hooks_path: Path) -> tuple[str, ...]:
    value = _git_required(target, ["ls-files", "-v", "-z"], hooks_path)
    entries = tuple(entry for entry in value.split("\x00") if entry)
    hidden = tuple(entry for entry in entries if entry[:1] in {"h", "s", "S"})
    if hidden:
        raise _SkipUpdate("assume-unchanged or skip-worktree index entries")
    return entries


def _check_markers(paths: tuple[Path, ...]) -> None:
    if any(_present(path) for path in paths):
        raise _SkipUpdate("Git operation or lock is in progress")


def _progress_marker_paths(target: Path, hooks_path: Path | None) -> tuple[Path, ...]:
    paths = _git_paths(target, _PROGRESS_MARKERS, hooks_path)
    _check_markers(paths)
    return paths


def _read_upstream(target: Path, branch_ref: str, expected_url: str, hooks_path: Path | None) -> _Upstream:
    expected_identity = _remote_identity(expected_url)
    if expected_identity is None:
        raise _SkipUpdate("unsupported or malformed expected remote URL")
    config = _upstream_config(target, hooks_path)
    branch_name = branch_ref.removeprefix("refs/heads/")
    remotes = config.get(f"branch.{branch_name}.remote", [])
    merges = config.get(f"branch.{branch_name}.merge", [])
    if len(remotes) != 1 or len(merges) != 1:
        raise _SkipUpdate("missing or ambiguous upstream configuration")
    remote, source_ref = remotes[0], merges[0]
    if (not remote or remote == "." or remote.startswith("-")
            or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F for char in remote)
            or not _safe_ref(source_ref, _REF_RE)):
        raise _SkipUpdate("upstream is not a single remote branch")
    fetch_specs = config.get(f"remote.{remote}.fetch", [])
    destinations = [
        destination
        for spec in fetch_specs
        if (destination := _fetch_destination(spec, source_ref)) is not None
    ]
    if len(destinations) != 1:
        raise _SkipUpdate("upstream has no single configured fetch mapping")
    tracking_ref = destinations[0]
    if not _safe_ref(tracking_ref, _TRACKING_RE):
        raise _SkipUpdate("upstream destination is not a direct tracking ref")
    refs = _read_refs(target, hooks_path, branch_ref, tracking_ref)
    tracking = refs.get(tracking_ref)
    if tracking is None:
        symbolic = _git_optional(target, ["symbolic-ref", "-q", tracking_ref], hooks_path,
                                 expected_exit_codes=(1,)) is not None
    else:
        symbolic = bool(tracking.symref)
    if symbolic:
        raise _SkipUpdate("upstream destination is symbolic")
    configured = refs[branch_ref].upstream if branch_ref in refs else ""
    if configured and configured != tracking_ref:
        raise _SkipUpdate("upstream ref mapping is ambiguous")

    raw_urls = config.get(f"remote.{remote}.url", [])
    if len(raw_urls) != 1:
        raise _SkipUpdate("remote has no single fetch URL")
    effective = raw_urls[0]
    if any(key.startswith("url.") and key.endswith(".insteadof") for key in config):
        effective = _git_required(target, ["remote", "get-url", "--all", remote], hooks_path)
    effective_url = _single_line(effective)
    if effective_url is None:
        raise _SkipUpdate("remote has no single effective URL")
    raw_identity = _remote_identity(raw_urls[0])
    effective_identity = _remote_identity(effective_url)
    if raw_identity is None or effective_identity is None:
        raise _SkipUpdate("remote URL is not safely identifiable")
    if raw_identity != expected_identity or effective_identity != expected_identity:
        # An identifiable URL has no password, query or HTTPS user, so it is safe to show.
        raise _SkipUpdate(f"remote URL does not exactly match the configured repository (this clone uses {raw_urls[0]})")
    return _Upstream(remote, source_ref, tracking_ref, raw_urls[0], effective_url,
                     tracking.oid if tracking is not None else None)


def _read_worktree(target_abs: Path, hooks_path: Path | None) -> _Worktree:
    """Verify the root and read HEAD and the worktree-specific marker paths together."""
    if not _present(target_abs / ".git"):
        raise _NotWorktree("directory is not a Git worktree")
    args = ["rev-parse", "--is-inside-work-tree", "--show-toplevel", *_git_path_args(_PROGRESS_MARKERS),
            "HEAD^{commit}", "--symbolic-full-name", "HEAD"]
    result = _git(target_abs, args, hooks_path, read_only=True, check=False)
    lines = _git_stdout(result).splitlines()
    # Git prints the earlier answers even when --show-toplevel or HEAD later fails.
    inside = lines[0] if lines else None
    if inside == "false":
        raise _NotWorktree("directory is not a non-bare Git worktree")
    if inside != "true":
        raise ClonerError(f"Git command failed (exit {result.returncode})")
    expected = 2 + len(_PROGRESS_MARKERS) + 2
    top = lines[1] if len(lines) > 1 else None
    root = _real_key(target_abs)
    if not top or len(lines) > expected or len(root.splitlines()) > 1:
        # A line break in the root can even mask a missing HEAD line.
        top = _single_line(_git_required(target_abs, ["rev-parse", "--show-toplevel"], hooks_path))
    if top is None:
        raise ClonerError("Git did not return the worktree root")
    # Git reports the resolved path, so resolve links in parent folders on both
    # sides (e.g. macOS /var -> /private/var). The target itself is never a link.
    if _real_key(top) != root:
        raise _NotWorktree("directory is inside another Git worktree")
    if (result.returncode == 0 and len(lines) == expected and all(lines[2:-2])
            and _OID_RE.fullmatch(lines[-2]) and (lines[-1] == "HEAD" or _safe_ref(lines[-1], _REF_RE))):
        markers = tuple(_resolve_git_path(target_abs, line) for line in lines[2:-2])
        return _Worktree(None if lines[-1] == "HEAD" else lines[-1], lines[-2].lower(), markers)

    # Ambiguous HEAD (including a branch named HEAD), unborn and unreadable commits
    # need the individual queries to distinguish a skip from a damaged repository.
    branch_ref = _single_line(
        _git_optional(
            target_abs,
            ["symbolic-ref", "-q", "HEAD"],
            hooks_path,
            expected_exit_codes=(1,),
        )
    )
    if branch_ref is not None and not _safe_ref(branch_ref, _REF_RE):
        branch_ref = None
    head_oid = _head_oid(target_abs, hooks_path)
    return _Worktree(branch_ref, head_oid, _git_paths(target_abs, _PROGRESS_MARKERS, hooks_path))


def _upstream_remote(target: Path, expected_url: str, hooks_path: Path | None) -> str | None:
    """The current branch's upstream remote when its URL is the configured one, whatever the worktree state."""
    target_abs = Path(os.path.abspath(os.fspath(target)))
    try:
        branch_ref = _read_worktree(target_abs, hooks_path).branch_ref
        if branch_ref is None:
            return None
        return _read_upstream(target_abs, branch_ref, expected_url, hooks_path).remote
    except _SkipUpdate:
        return None


def _fetch_all(target: Path, remote: str, hooks_path: Path | None) -> None:
    """Refresh every tracking ref the remote's own refspecs name; local branches and existing tags stay."""
    for spec in _config_values(target, f"remote.{remote}.fetch", hooks_path):
        # A refspec that writes to refs/heads or refs/tags would let this fetch replace or prune local work.
        destination = spec.partition(":")[2]
        if not spec.startswith("^") and destination and not destination.startswith("refs/remotes/"):
            raise ClonerError(
                f"Fetch of all branches not run: a fetch refspec of remote {remote} writes outside "
                f"refs/remotes/ ({spec}); the current branch step is unaffected")
    try:
        # --no-prune-tags: fetch.pruneTags or remote.<name>.pruneTags would delete local-only tags.
        _git(target, ["fetch", "--prune", "--no-prune-tags", "--no-recurse-submodules", "--", remote],
             hooks_path)
    except ClonerError as exc:
        raise ClonerError(
            f"Fetch of all branches failed; the current branch step is unaffected ({exc})") from None


def _behind_branches(target: Path, hooks_path: Path | None) -> list[str]:
    """Local branch refs strictly behind their configured upstream at the last fetch."""
    heads = _git_required(target, ["for-each-ref", "--format=%(upstream:trackshort) %(refname)", "refs/heads"],
                          hooks_path)
    return [line.removeprefix("< ") for line in heads.split("\n") if line.startswith("< refs/heads/")]


def _fast_forward_other_branches(
    target: Path, expected_url: str, remote: str, hooks_path: Path | None,
) -> list[str]:
    """Advance only idle local branches that track the remote just fetched."""
    try:
        _progress_marker_paths(target, hooks_path)
    except _SkipUpdate:
        return []
    candidates = _behind_branches(target, hooks_path)
    if not candidates:
        return []

    # A rebase or bisect can detach HEAD. Check Git's records even for a missing worktree.
    common = _single_line(_git_required(target, ["rev-parse", "--git-common-dir"], hooks_path))
    if common is None:
        raise ClonerError("Git returned an invalid common directory")
    common_dir = target / common
    git_dirs = [common_dir]
    if _present(common_dir / "worktrees"):
        git_dirs.extend((common_dir / "worktrees").iterdir())
    if any(_present(directory / marker) for directory in git_dirs
           for marker in ("rebase-merge", "rebase-apply", "BISECT_START")):
        return []

    listing = _git_required(target, ["worktree", "list", "--porcelain"], hooks_path)
    # Where file names ignore case, HEAD can name the branch "side" as "Side"; both are the same ref.
    checked_out = {line.removeprefix("branch ").casefold() for line in listing.split("\n")
                   if line.startswith("branch refs/heads/")}
    moved = []
    for ref in candidates:
        if ref.casefold() in checked_out:
            continue
        name = _printable(ref.removeprefix("refs/heads/"))
        try:
            local_oid = _direct_ref_oid(target, ref, hooks_path)
            if local_oid is None:
                continue
            upstream = _read_upstream(target, ref, expected_url, hooks_path)
            if upstream.remote != remote:
                continue
            tracking_oid = _direct_ref_oid(target, upstream.tracking_ref, hooks_path)
            if tracking_oid is None or local_oid == tracking_oid:
                continue
            ancestry = _git(target, ["merge-base", "--is-ancestor", local_oid, tracking_oid],
                            hooks_path, read_only=True, check=False)
            if ancestry.returncode == 1:
                continue
            if ancestry.returncode:
                raise ClonerError(f"Ancestry check failed (exit {ancestry.returncode})")
            result = _git(target, ["update-ref", "--no-deref", "-m", "repo-cloner: fast-forward",
                                   ref, tracking_oid, local_oid], hooks_path, check=False)
            if result.returncode:
                if _direct_ref_oid(target, ref, hooks_path) != local_oid:
                    continue
                raise ClonerError(f"Branch update failed (exit {result.returncode})")
        except _SkipUpdate:
            continue
        except ClonerError as exc:
            earlier = f"; already fast-forwarded: {', '.join(moved)}" if moved else ""
            raise ClonerError(f"Cannot fast-forward {name}: {exc}{earlier}") from None
        moved.append(name)
    return moved


def _snapshot(target: Path, expected_url: str, hooks_path: Path,
              allow_untracked: bool = False) -> _UpdateSnapshot:
    target_abs = Path(os.path.abspath(os.fspath(target)))
    worktree = _read_worktree(target_abs, hooks_path)
    return _snapshot_from_worktree(target_abs, worktree, expected_url, hooks_path, allow_untracked)


def _snapshot_from_worktree(target_abs: Path, worktree: _Worktree, expected_url: str,
                            hooks_path: Path | None, allow_untracked: bool) -> _UpdateSnapshot:
    if worktree.branch_ref is None:
        raise _SkipUpdate("HEAD is detached or unborn")
    if worktree.head_oid is None:
        raise _SkipUpdate("HEAD has no commit")
    _check_markers(worktree.markers)
    status = _git_required(
        target_abs,
        ["status", "--porcelain=v1", "-z", f"--untracked-files={'no' if allow_untracked else 'all'}",
         "--ignore-submodules=none"],
        hooks_path,
    )
    if status:
        raise _SkipUpdate("working tree or index has local changes")
    hidden_index = _hidden_index_entries(target_abs, hooks_path)
    upstream = _read_upstream(target_abs, worktree.branch_ref, expected_url, hooks_path)
    return _UpdateSnapshot(worktree.head_oid, worktree.branch_ref, upstream, status, hidden_index)


def _assert_same(before: _UpdateSnapshot, after: _UpdateSnapshot) -> None:
    if before != after:
        raise _SkipUpdate("repository state changed during update checks")


def _tracking_commit(target: Path, snapshot: _UpdateSnapshot) -> str | None:
    # Only equality with the verified HEAD proves this object is already a commit.
    if snapshot.upstream.tracking_oid == snapshot.head_oid:
        return snapshot.head_oid
    return _oid(target, snapshot.upstream.tracking_ref, None, optional=True)


def _ref_counts(target: Path, left: str, right: str, hooks_path: Path) -> tuple[int, int]:
    if left == right:
        return 0, 0
    value = _single_line(
        _git_required(target, ["rev-list", "--left-right", "--count", f"{left}...{right}"], hooks_path)
    )
    if value is None:
        raise ClonerError("Git returned an invalid ancestry comparison")
    fields = value.split()
    if len(fields) != 2:
        raise ClonerError("Git returned an invalid ancestry comparison")
    try:
        counts = tuple(int(field) for field in fields)
    except ValueError:
        raise ClonerError("Git returned an invalid ancestry comparison") from None
    if any(count < 0 for count in counts):
        raise ClonerError("Git returned an invalid ancestry comparison")
    return counts  # type: ignore[return-value]


def _prepare_hooks(target: Path) -> tuple[tempfile.TemporaryDirectory, Path]:
    temporary = tempfile.TemporaryDirectory(prefix="repo cloner hooks-")
    hooks = Path(os.path.abspath(temporary.name))
    target_abs = Path(os.path.abspath(os.fspath(target)))
    try:
        if not hooks.is_dir() or any(hooks.iterdir()):
            raise OSError("temporary hooks directory is not empty")
        if _normalize_path(hooks) == _normalize_path(target_abs):
            raise OSError("temporary hooks directory is the worktree")
        try:
            if os.path.commonpath((_normalize_path(hooks), _normalize_path(target_abs))) == _normalize_path(target_abs):
                raise OSError("temporary hooks directory is inside the worktree")
        except ValueError:
            pass
    except BaseException:
        cleanup_error: BaseException | None = None
        try:
            temporary.cleanup()
        except BaseException as exc:
            cleanup_error = exc
        if cleanup_error is not None:
            print(
                f"Temporary hooks directory cleanup failed ({hooks}): {cleanup_error}",
                file=sys.stderr,
            )
        raise
    return temporary, hooks


def _update_submodules(target: Path, hooks_path: Path | None) -> None:
    try:
        _git(target, ["submodule", "update", "--init", "--recursive"], hooks_path)
    except ClonerError as exc:
        raise ClonerError(f"Submodule update failed; the main repository is unchanged by this step ({exc})") from None


def _uses_lfs(target: Path) -> bool:
    try:
        text = (target / ".gitattributes").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "filter=lfs" in text


_lfs_available: bool | None = None


def _lfs_installed() -> bool:
    global _lfs_available
    if _lfs_available is None:
        try:
            result = subprocess.run(["git", "lfs", "version"], capture_output=True,
                                    stdin=subprocess.DEVNULL, check=False)
            _lfs_available = result.returncode == 0
        except OSError:
            _lfs_available = False
    return _lfs_available


_LFS_WARNING = "uses Git LFS but git-lfs is not installed; large files are pointer files. Install git-lfs, then run: git lfs pull"


def _update_existing(repo: Repository, target: Path) -> str:
    """Fetch the configured upstream and fast-forward one existing worktree."""
    target_abs = Path(os.path.abspath(os.fspath(target)))
    if not _present(target_abs / ".git"):
        print(_skip_message(target, "directory is not a Git worktree"))
        return "skipped"
    if _remote_identity(repo.url) is None:
        print(_skip_message(target, "configured remote URL is not safely identifiable"))
        return "skipped"
    try:
        temporary, hooks_path = _prepare_hooks(target_abs)
    except KeyboardInterrupt:
        raise
    except (OSError, ClonerError) as exc:
        raise ClonerError(f"Cannot prepare temporary hooks directory: {exc}") from None

    result: str | None = None
    message: str | None = None
    operation_error: BaseException | None = None
    cleanup_error: BaseException | None = None
    try:
        try:
            initial = _snapshot(target, repo.url, hooks_path, repo.untracked)
            old_tracking_oid = initial.upstream.tracking_oid
            if old_tracking_oid is None:
                old_tracking_oid = _direct_ref_oid(target, initial.upstream.tracking_ref, hooks_path)
            _git(
                target,
                [
                    "fetch",
                    "--no-tags",
                    "--no-recurse-submodules",
                    "--no-prune",
                    "--refmap=",
                    "--",
                    initial.upstream.remote,
                    f"{initial.upstream.source_ref}:",
                ],
                hooks_path,
            )
            fetched_oid = _fetched_commit(target, hooks_path)
            after_fetch = _snapshot(target, repo.url, hooks_path, repo.untracked)
            _assert_same(initial, after_fetch)
            if _fetched_commit(target, hooks_path) != fetched_oid:
                raise _SkipUpdate("FETCH_HEAD changed after fetch")
            _publish_tracking(
                target, initial.upstream.tracking_ref, old_tracking_oid, fetched_oid, hooks_path,
            )
            _assert_same(initial, _snapshot(target, repo.url, hooks_path, repo.untracked))
            left, right = _ref_counts(target, initial.head_oid, fetched_oid, hooks_path)
            if left:
                result = "skipped"
                message = _skip_message(target, "local branch is ahead of or diverged from upstream")
            elif right == 0:
                result = "unchanged"
                message = f"OK    {target} (already up to date)"
            else:
                before_merge = _snapshot(target, repo.url, hooks_path, repo.untracked)
                _assert_same(initial, before_merge)
                if _direct_ref_oid(target, initial.upstream.tracking_ref, hooks_path) != fetched_oid:
                    raise _SkipUpdate("tracking ref changed before fast-forward")
                if _fetched_commit(target, hooks_path) != fetched_oid:
                    raise _SkipUpdate("FETCH_HEAD changed before fast-forward")
                try:
                    _git(
                        target,
                        [
                            "merge",
                            "--ff-only",
                            "--no-autostash",
                            "--no-overwrite-ignore",
                            fetched_oid,
                        ],
                        hooks_path,
                        extra_config=("-c", "submodule.recurse=false"),
                    )
                except ClonerError:
                    # Git refuses, before changing anything, to write over an untracked file.
                    if not repo.untracked or _oid(target, "HEAD", hooks_path) != initial.head_oid:
                        raise
                    _assert_same(initial, _snapshot(target, repo.url, hooks_path, repo.untracked))
                    raise _SkipUpdate(
                        "Git refused the fast-forward; an untracked file is probably in the way"
                    ) from None
                final_branch = _single_line(
                    _git_optional(
                        target,
                        ["symbolic-ref", "-q", "HEAD"],
                        hooks_path,
                        expected_exit_codes=(1,),
                    )
                )
                final_head = _oid(target, "HEAD", hooks_path)
                if final_branch != initial.branch_ref or final_head != fetched_oid:
                    raise ClonerError("Git fast-forward completed with an unexpected HEAD")
                result = "updated"
                message = f"UPDATE {target}"
            if repo.submodules:
                # Only reached after the clean-tree checks, so local work is never overwritten.
                _update_submodules(target, hooks_path)
        except _SkipUpdate as exc:
            result = "skipped"
            message = _skip_message(target, str(exc))
        except BaseException as exc:
            operation_error = exc
        if operation_error is None and repo.fetch_all:
            # Refresh the remote and advance idle branches even if the current branch was skipped.
            try:
                # Verified again here: the checked step may have ended because the remote changed.
                remote = _upstream_remote(target, repo.url, hooks_path)
                if remote is not None:
                    _fetch_all(target, remote, hooks_path)
                    names = _fast_forward_other_branches(target, repo.url, remote, hooks_path)
                    if names:
                        print(f"FAST-FORWARD {target} other branches: {', '.join(names)}")
            except BaseException as exc:
                operation_error = exc
    finally:
        try:
            temporary.cleanup()
            if hooks_path.exists() or hooks_path.is_symlink():
                raise OSError("temporary hooks directory still exists")
        except BaseException as exc:
            cleanup_error = exc
    if cleanup_error is not None:
        print(
            f"Temporary hooks directory cleanup failed ({hooks_path}): {cleanup_error}",
            file=sys.stderr,
        )
    if operation_error is not None:
        raise operation_error
    if cleanup_error is not None:
        if isinstance(cleanup_error, KeyboardInterrupt):
            raise cleanup_error
        raise ClonerError(f"Temporary hooks directory cleanup failed: {hooks_path}") from None
    if result is None:
        raise ClonerError("Existing repository update produced no result")
    if message is not None:
        print(message)
    return result


def _namespace(item: dict, key: str, field_name: str) -> str | None:
    owner = item.get(key)
    value = owner.get(field_name) if isinstance(owner, dict) else None
    return value if isinstance(value, str) and value else None


def clone_link(item: dict, protocol: str, server: bool = False) -> Repository:
    name = "http" if server and protocol == "https" else protocol
    for link in item["links"]["clone"]:
        if link["name"] == name:
            return Repository(item["slug"], link["href"], _namespace(item, "project", "name"))
    raise ClonerError(f"Missing {protocol} clone URL for {item['slug']}")


def github_account(source: dict) -> str:
    """Resolve the token owner's login without relying on a configured username."""
    api = Api(source.get("apiUrl", "https://api.github.com"), {"token": required(source, "token")})
    user = api.get(f"{api.base}/user")
    if not isinstance(user, dict):
        raise ClonerError("Invalid GitHub account response")
    return folder_name(required(user, "login"))


def repositories(source: dict, protocol: str) -> Iterator[Repository]:
    provider = required(source, "provider")
    if provider == "git":
        entries = source.get("repositories")
        if not isinstance(entries, list) or not entries:
            raise ClonerError("repositories must be a nonempty list for provider git")
        selected = []
        names = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ClonerError("Each repository must contain name and url")
            name = folder_name(required(entry, "name"))
            url = required(entry, "url")
            if _remote_identity(url) is None:
                raise ClonerError(f"Unsupported clone URL for repository {name!r}")
            if name.casefold() in names:
                raise ClonerError(f"Duplicate repository name: {name}")
            names.add(name.casefold())
            selected.append(Repository(name, url))
        yield from selected
    elif provider in {"github", "github-user"}:
        if provider == "github-user":
            if "organization" in source:
                raise ClonerError("github-user does not accept organization; use provider github for organizations")
            api = Api(source.get("apiUrl", "https://api.github.com"), {"token": required(source, "token")})
            endpoint = f"{api.base}/user/repos?affiliation={_affiliation(source)}"
        else:
            api = Api(source.get("apiUrl", "https://api.github.com"), source)
            org = quote(required(source, "organization"), safe="")
            endpoint = f"{api.base}/orgs/{org}/repos?type=all"
        page = 1
        while True:
            items = api.get(f"{endpoint}&per_page=100&page={page}")
            if not isinstance(items, list):
                raise ClonerError("Invalid GitHub repository list response")
            for item in items:
                yield Repository(item["name"], item["ssh_url" if protocol == "ssh" else "clone_url"],
                                 _namespace(item, "owner", "login"),
                                 archived=item.get("archived") is True, fork=item.get("fork") is True)
            if len(items) < 100:
                break
            page += 1
    elif provider == "gitlab":
        api = Api(source.get("baseUrl", "https://gitlab.com"), source)
        group = quote(required(source, "group").strip("/"), safe="")
        subgroups = "true" if _flag(source, "includeSubgroups") else "false"
        page = 1
        while True:
            items = api.get(f"{api.base}/api/v4/groups/{group}/projects?include_subgroups={subgroups}"
                            f"&with_shared=false&order_by=id&sort=asc&per_page=100&page={page}")
            if not isinstance(items, list):
                raise ClonerError("Invalid GitLab project list response")
            for item in items:
                yield Repository(item["path"], item["ssh_url_to_repo" if protocol == "ssh" else "http_url_to_repo"],
                                 _namespace(item, "namespace", "name"),
                                 archived=item.get("archived") is True,
                                 fork=isinstance(item.get("forked_from_project"), dict))
            if len(items) < 100:
                break
            page += 1
    elif provider == "bitbucket-cloud":
        api = Api("https://api.bitbucket.org/2.0", source)
        workspace = quote(required(source, "workspace"), safe="")
        query = urlencode({"pagelen": 100, "q": "project.key=" + json.dumps(required(source, "project"))})
        url = f"{api.base}/repositories/{workspace}?{query}"
        visited = set()
        while url:
            if url in visited:
                raise ClonerError("API returned a repeated pagination URL")
            visited.add(url)
            data = api.get(url)
            for item in data["values"]:
                yield clone_link(item, protocol)
            url = data.get("next")
    elif provider == "bitbucket-server":
        api = Api(required(source, "baseUrl"), source)
        project = quote(required(source, "project"), safe="")
        start = 0
        while True:
            data = api.get(f"{api.base}/rest/api/1.0/projects/{project}/repos?limit=100&start={start}")
            for item in data["values"]:
                yield clone_link(item, protocol, server=True)
            if data["isLastPage"]:
                break
            next_start = data["nextPageStart"]
            if not isinstance(next_start, int) or next_start <= start:
                raise ClonerError("Invalid API pagination offset")
            start = next_start
    else:
        raise ClonerError(f"Unsupported provider: {provider}")


def _is_reparse_point(path: Path) -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        import stat

        attributes = path.lstat().st_file_attributes
    except (AttributeError, OSError, TypeError):
        return False
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _update_blocker(repo: Repository, target: Path) -> tuple[bool, str | None]:
    """Local reason an update of target would be skipped: (checked, reason).

    Read-only and without a fetch, so it shows what is known before execution.
    checked is False when Git is unavailable or the repository cannot be read.
    A HEAD without its commit is raised: execution is certain to fail on it.
    """
    if _remote_identity(repo.url) is None:
        return True, "configured remote URL is not safely identifiable"
    if not shutil.which("git"):
        return False, None
    try:
        snapshot = _snapshot(target, repo.url, None, repo.untracked)
        tracking = _tracking_commit(target, snapshot)
        if tracking is not None and _ref_counts(target, snapshot.head_oid, tracking, None)[0]:
            return True, "local branch is ahead of or diverged from upstream (as of the last fetch)"
    except _SkipUpdate as exc:
        return True, str(exc)
    except _UnreadableHead:
        raise
    except ClonerError:
        return False, None
    return True, None


def clone(repo: Repository, parent: Path, dry_run: bool) -> str:
    target = parent / folder_name(repo.name)
    if target.exists() or target.is_symlink() or _is_reparse_point(target):
        if not target.is_dir() or target.is_symlink() or _is_reparse_point(target):
            print(_skip_message(target, "existing path is not a regular directory"))
            return "skipped"
        if dry_run:
            checks = _preview_checks.get()
            outcome = checks.get(target) if checks is not None else None
            if isinstance(outcome, ClonerError):
                raise outcome
            checked, reason = outcome if outcome is not None else _update_blocker(repo, target)
            if reason is not None:
                print(_skip_message(target, reason))
                return "skipped"
            note = "local checks passed; the remote is checked during execution" if checked \
                else "eligibility not checked"
            print(f"PLAN  UPDATE? {repo.url} -> {target} ({note})")
            return "planned"
        return _update_existing(repo, target)
    # Never allow local paths or executable Git remote helpers from API responses.
    if _remote_identity(repo.url) is None:
        raise ClonerError("Unsupported clone URL")
    if dry_run:
        print(f"PLAN  CLONE {repo.url} -> {target}")
        return "planned"
    parent.mkdir(parents=True, exist_ok=True)
    temporary = parent / f".clone-{uuid4().hex}"
    print(f"CLONE {target}", flush=True)
    try:
        command = ["git", "clone"]
        # The TUI reads the meter through its runner; a log file would only collect carriage returns.
        # Several meters at once would overwrite each other.
        if _git_process_runner.get() is not None or (_is_terminal(sys.stderr) and not _parallel.get()):
            command.append("--progress")
        if repo.submodules:
            command.append("--recurse-submodules")
        _run_git_process([*command, "--", repo.url, str(temporary)], check=True)
        # Reserve the destination atomically; do not overwrite a concurrent clone.
        target.mkdir()
        try:
            # Git creates the worktree in temporary; move its contents into the reserved directory.
            for child in temporary.iterdir():
                child.rename(target / child.name)
            temporary.rmdir()
        except BaseException:
            print(f"Incomplete destination requires inspection: {target}", file=sys.stderr)
            raise
    except (OSError, subprocess.CalledProcessError) as exc:
        if temporary.exists():
            print(f"Partial clone retained: {temporary}", file=sys.stderr)
        raise ClonerError(f"Clone failed ({type(exc).__name__})") from None
    if _uses_lfs(target) and not _lfs_installed():
        print(f"WARN  {target} {_LFS_WARNING}", flush=True)
    return "cloned"


_STDIN_CREDENTIALS = "-"


def _load_credentials(reference: str, base_dir: Path, cache: dict) -> dict:
    """Read a username/token JSON file; relative paths use the batch file folder.

    "-" reads the same JSON from standard input, so a wrapper can hand over a token
    without writing it to a file.
    """
    if reference == _STDIN_CREDENTIALS:
        if reference not in cache:
            if _is_terminal(sys.stdin):
                raise ClonerError('credentials "-" reads JSON from standard input; pipe it in')
            try:
                data = json.loads(sys.stdin.read().lstrip("\ufeff"))
            except (OSError, AttributeError) as exc:
                raise ClonerError(f"Cannot read credentials from standard input ({type(exc).__name__})") from None
            except ValueError:
                raise ClonerError("Credentials on standard input are not valid JSON") from None
            if not isinstance(data, dict) or set(data) - _LOGIN_KEYS:
                raise ClonerError("Credentials on standard input must contain only username and token, or tokenFrom")
            _check_token_source(data)
            cache[reference] = data
        return cache[reference]
    path = Path(reference).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    path = Path(os.path.abspath(path))
    key = _normalize_path(path)
    if key not in cache:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            raise ClonerError(f"Cannot read credentials file {path} ({type(exc).__name__})") from None
        except ValueError:
            raise ClonerError(f"Credentials file is not valid JSON: {path}") from None
        if not isinstance(data, dict) or set(data) - _LOGIN_KEYS:
            raise ClonerError(f"Credentials file must contain only username and token, or tokenFrom: {path}")
        _check_token_source(data)
        cache[key] = data
    return cache[key]


def _with_credentials(source: dict, default: str | None, base_dir: Path, cache: dict) -> dict:
    """Merge a referenced credentials file into one source, like TUI does.

    The token is used by every API provider; username only by Bitbucket Cloud.
    A source's own credentials or inline token/username replace the default.
    tokenFrom, inline or in the file, is replaced by the token it names.
    """
    reference = source.get("credentials")
    inline = any(key in source for key in _LOGIN_KEYS)
    if reference is not None and inline:
        raise ClonerError("Use either credentials or inline token/username in a source, not both")
    if reference is None:
        if inline or default is None:
            return _token_from_store(source, cache)
        reference = default
    if not isinstance(reference, str) or not reference.strip():
        raise ClonerError("credentials must be a nonempty path string")
    resolved = {key: value for key, value in source.items() if key != "credentials"}
    provider = source.get("provider")
    if provider == "git":
        return resolved
    return _with_login_file(resolved, _load_credentials(reference, base_dir, cache), cache)


def _offer_batch_save(ui, config_path: Path, root: Path, protocol: str,
                      expanded: list, tasks: list, origins: list[int]) -> None:
    save = getattr(ui, "save_batch", None)
    if save is None:
        return
    try:
        export = batch_export(root, protocol, config_path, expanded, tasks, origins)
    except ClonerError as exc:
        print(f"Batch file cannot be saved: {exc}", file=sys.stderr, flush=True)
        return
    save(export, Path(os.path.abspath(config_path)).parent / "batch.json")


_LOCK_NAME = ".repo-cloner.lock"
_MAX_JOBS = 16
_STATUS_STATES = ("ok", "behind", "ahead", "diverged", "missing", "skip", "warn", "partial", "extra", "error")


def _count(target: Path, args: list[str]) -> int:
    value = _single_line(_git_required(target, args, None))
    if value is None or not value.isdigit():
        raise ClonerError("Git returned an invalid commit count")
    return int(value)


def _printable(name: str) -> str:
    """A Git ref name made safe to print on any console: undecodable bytes and control
    characters become "?", and non-ASCII characters are escaped."""
    cleaned = "".join(char if char.isprintable() and not 0xDC80 <= ord(char) <= 0xDCFF else "?"
                      for char in name)
    return cleaned.encode("ascii", "backslashreplace").decode("ascii")


def _branch_summary(names: list[str]) -> str:
    return ", ".join(names[:3]) + (f", +{len(names) - 3} more" if len(names) > 3 else "")


@dataclass(frozen=True)
class _LocalBranch:
    oid: str
    track: str
    upstream: str
    ref: str


@dataclass(frozen=True)
class _LocalRefs:
    branches: tuple[_LocalBranch, ...]
    has_stash: bool
    damaged: bool  # Git left out a ref it could not read.


def _read_local_refs(target: Path) -> _LocalRefs:
    # The object type and the remote-tracking refs are only read to notice damage, as a history walk would:
    # Git fails on a ref whose object is gone and warns about a ref file without a valid ID.
    rows, damaged = _list_refs(target, None, "%(objecttype) %(upstream:trackshort) %(upstream) %(refname)",
                               "refs/heads", "refs/stash", "refs/remotes")
    return _LocalRefs(tuple(_LocalBranch(oid, track, upstream, ref) for oid, _, track, upstream, ref in rows
                            if ref.startswith("refs/heads/")),
                      any(row[-1] == "refs/stash" for row in rows), damaged)


def _behind_note(refs: _LocalRefs, current_ref: str) -> str:
    names = [_printable(branch.ref.removeprefix("refs/heads/")) for branch in refs.branches
             if branch.track == "<" and branch.ref != current_ref]
    return f"; {len(names)} other branch(es) behind upstream: {_branch_summary(names)}" if names else ""


@dataclass(frozen=True)
class _WorkCounts:
    """Counts needed for the status and its notes.

    With no tracking comparison, ahead is unknown and branch_commits covers all local branches.
    """
    ahead: int | None
    branch_commits: int
    stashes: int


def _stash_count(target: Path, refs: _LocalRefs) -> int | None:
    # A stash that Git left out of the listing because it is damaged is an error, not an absent stash.
    if not refs.has_stash and (not refs.damaged or _git_optional(
            target, ["rev-parse", "-q", "--verify", "refs/stash"], None, expected_exit_codes=(1,)) is None):
        return None
    return _count(target, ["rev-list", "--walk-reflogs", "--count", "refs/stash"])


def _local_only_work(target: Path, *, ahead: int | None = None, head: str | None = None,
                     refs: _LocalRefs | None = None) -> tuple[list[str], _WorkCounts]:
    """Exclude commits reachable from HEAD only when the ahead/behind check already reports them."""
    if refs is None:
        refs = _read_local_refs(target)
    notes = []
    exclude_head = ahead is not None
    exclude = ["--not", "--remotes"] + (["HEAD"] if exclude_head else [])
    # Without a history walk: every branch is at HEAD, or its upstream on a remote contains it. A local
    # upstream can also show '=' or '<' while neither tip has reached a remote. The walk reports a damaged ref.
    covered = not refs.damaged and all(
        (exclude_head and branch.oid == head)
        or (branch.track in ("=", "<") and branch.upstream.startswith("refs/remotes/"))
        for branch in refs.branches)
    unpushed = 0 if covered else _count(target, ["rev-list", "--count", "--branches", *exclude])
    if unpushed:
        # Count by commit id, not by name: a ref name that is not valid UTF-8 cannot be passed
        # back to Git as an argument on Windows, where arguments are Unicode.
        names = [
            _printable(branch.ref.removeprefix("refs/heads/"))
            for branch in refs.branches if _count(target, ["rev-list", "--count", branch.oid, *exclude])
        ]
        where = "other branches" if exclude_head else "local branches"
        notes.append(f"{unpushed} unpushed commit(s) on {where}: {_branch_summary(names)}")
    stashes = _stash_count(target, refs)
    if stashes is not None:
        notes.append("1 stash entry exists only on this PC" if stashes == 1
                     else f"{stashes} stash entries exist only on this PC")
    return notes, _WorkCounts(ahead, unpushed, stashes or 0)


def _changed_files(target: Path) -> int:
    status = _git_required(target, ["status", "--porcelain=v1", "-z", "--untracked-files=normal"], None)
    paths = iter(status.split("\0"))
    changed = 0
    for entry in paths:
        if not entry:
            break
        changed += 1
        if "R" in entry[:2] or "C" in entry[:2]:
            next(paths, None)  # A rename or copy has a second path in the same entry.
    return changed


def _local_work_counts(target: Path, work: _WorkCounts | None = None, *, worktree: _Worktree | None = None,
                       changed: int | None = None) -> dict[str, int]:
    """Complete the JSON counts, reusing the checks that determined the status."""
    if work is not None and work.ahead is not None:
        unpushed, other = work.ahead, work.branch_commits
    else:
        head = worktree.head_oid if worktree is not None else _oid(target, "HEAD", None, optional=True)
        has_head = head is not None
        # A detached HEAD can have unpushed commits even when every branch is pushed.
        all_pushed = work is not None and work.branch_commits == 0
        if not has_head or (all_pushed and worktree is not None and worktree.branch_ref is not None):
            unpushed = 0
        else:
            unpushed = _count(target, ["rev-list", "--count", "HEAD", "--not", "--remotes"])
        if work is not None and (not has_head or all_pushed):
            other = work.branch_commits
        else:
            args = ["rev-list", "--count", "--branches", "--not", "--remotes"]
            other = _count(target, args + (["HEAD"] if has_head else []))
    return {
        "unpushedCommits": unpushed,
        "otherBranchCommits": other,
        "changedFiles": changed if changed is not None else _changed_files(target),
        "stashes": work.stashes if work is not None else (_stash_count(target, _read_local_refs(target)) or 0),
        "dirtyWorktrees": 0,
    }


def _is_worktree_root(target: Path) -> bool:
    """True when target is the root of its own Git worktree, not a folder inside another one."""
    if not _present(target / ".git"):
        return False
    try:
        top = _single_line(_git_required(target, ["rev-parse", "--show-toplevel"], None))
    except ClonerError:
        return False
    return top is not None and (
        _normalize_path(os.path.realpath(top)) == _normalize_path(os.path.realpath(target))
    )


def _branch_status(target: Path, head: str, tracking: str | None,
                   missing: str, refs: _LocalRefs) -> tuple[str, str, list[str], _WorkCounts]:
    """Compare with the last fetch and include work on branches outside that comparison."""
    if tracking is None:
        ahead = None
        state, detail = "ok", missing
    else:
        ahead, behind = _ref_counts(target, head, tracking, None)
        if ahead and behind:
            state, detail = "diverged", f"{ahead} local and {behind} remote commits differ; batch will skip it"
        elif ahead:
            state, detail = "ahead", f"{ahead} local commit(s) not pushed"
        elif behind:
            state, detail = "behind", f"{behind} commit(s) behind; batch will fast-forward"
        else:
            state, detail = "ok", "up to date"
    # Without a tracking ref nothing compares HEAD, so its commits count here too.
    notes, work = _local_only_work(target, ahead=ahead, head=head, refs=refs)
    if work.branch_commits and state in ("ok", "behind"):
        if state == "ok" and tracking is not None:
            detail = "current branch up to date"
        state = "ahead"
    return state, detail, notes, work


def _inspect(repo: Repository, target: Path) -> tuple[str, str, dict[str, int] | None]:
    """Read-only local state of one target; uses the same checks as update."""
    if not (target.exists() or target.is_symlink() or _is_reparse_point(target)):
        return "missing", "not cloned yet; batch will clone it", None
    if not target.is_dir() or target.is_symlink() or _is_reparse_point(target):
        return "skip", "existing path is not a regular directory", None
    if _remote_identity(repo.url) is None:
        try:
            counts = _local_work_counts(target) if _is_worktree_root(target) else None
        except ClonerError:
            counts = None
        return "skip", "configured remote URL is not safely identifiable", counts
    try:
        target_abs = Path(os.path.abspath(os.fspath(target)))
        worktree = _read_worktree(target_abs, None)
        snapshot = _snapshot_from_worktree(target_abs, worktree, repo.url, None, repo.untracked)
    except _NotWorktree as exc:
        return "skip", f"{exc}; batch will skip it", None
    except _SkipUpdate as exc:
        detail = f"{exc}; batch will skip it"
        counts = None
        try:
            notes, work = _local_only_work(target)
            detail = "; ".join([detail, *notes])
            counts = _local_work_counts(target, work, worktree=worktree)
        except ClonerError:
            pass  # The extra report is best effort; the SKIP reason stands.
        return "skip", detail, counts
    except ClonerError as exc:
        return "error", str(exc), None
    try:
        tracking = _tracking_commit(target, snapshot)
        refs = _read_local_refs(target)
        state, detail, notes, work = _branch_status(target, snapshot.head_oid, tracking,
                                                   "no remote-tracking ref yet", refs)
        changed = 0  # The snapshot found nothing; only allowUntracked keeps some files out of it.
        if repo.untracked and _git_required(
                target, ["ls-files", "--others", "--exclude-standard", "--directory", "--no-empty-directory"],
                None):
            # allowUntracked lets batch update around them; they still exist nowhere else.
            notes.append("untracked files exist only on this PC")
            changed = None
        if repo.submodules:
            lines = _git_required(target, ["submodule", "status", "--recursive"], None).splitlines()
            if any(line.startswith("-") for line in lines):
                notes.append("submodules not initialized; batch will initialize them")
        if _uses_lfs(target) and not _lfs_installed():
            notes.append(_LFS_WARNING)
        behind = _behind_note(refs, snapshot.branch_ref)
    except ClonerError as exc:
        return "error", str(exc), None
    if notes:
        state = "warn" if state == "ok" else state
        detail = "; ".join([detail, *notes])
    try:
        counts = _local_work_counts(target, work, worktree=worktree, changed=changed)
    except ClonerError:
        counts = None  # Only the supplemental JSON counts are unavailable.
    return state, detail + behind, counts


def _inspect_offline(target: Path) -> tuple[str, str, dict[str, int] | None]:
    """Inspect the worktree and its own upstream without consulting configured remotes."""
    worktree = None
    changed = None
    try:
        try:
            worktree = _read_worktree(target, None)
            branch_ref, head = worktree.branch_ref, worktree.head_oid
            if branch_ref is None or head is None:
                raise _SkipUpdate("HEAD is detached or unborn")
            _check_markers(worktree.markers)
            changed = _changed_files(target)
            if changed:
                raise _SkipUpdate("local changes; batch will skip it")
        except _SkipUpdate as exc:
            state, detail = "skip", str(exc)
            notes, work = _local_only_work(target)
            behind = ""
        else:
            refs = _read_local_refs(target)
            if any(branch.ref == branch_ref and branch.track == "=" and branch.oid == head
                   for branch in refs.branches):
                tracking = head
            else:
                upstream = _git(target, ["rev-parse", "-q", "--verify", "@{upstream}"], read_only=True, check=False)
                tracking = _git_stdout(upstream).strip() if upstream.returncode == 0 else None
            state, detail, notes, work = _branch_status(target, head, tracking, "no upstream", refs)
            behind = _behind_note(refs, branch_ref)
        counts = _local_work_counts(target, work, worktree=worktree, changed=changed)
        linked, counts["dirtyWorktrees"] = _worktree_notes(target, set(), root_checked=worktree is not None)
    except ClonerError as exc:
        return "error", str(exc), None
    if notes or linked:
        state = "warn" if state == "ok" else state
        detail = "; ".join([detail, *notes, *linked])
    return state, detail + behind, counts


_FETCH_FAILURE_NOTE = "fetch failed ({}); comparison uses the last fetch"


def _fetch_exception_note(exc: Exception) -> str:
    return _FETCH_FAILURE_NOTE.format(type(exc).__name__)


def _inspection_error(exc: Exception) -> tuple[str, str, None]:
    """The result for a repository whose inspection failed unexpectedly; the others are still reported."""
    return "error", str(exc), None


def _fetch_tracking(repo: Repository, target: Path) -> str | None:
    """Refresh the upstream tracking ref exactly as update does, leaving the worktree alone.

    Only repositories that pass the update checks are fetched; for the others the
    status line already says why batch would skip them. With "fetchAll" the remote's
    other branches and new tags follow, as in batch. Returns a note on failure.
    """
    if (not target.is_dir() or target.is_symlink() or _is_reparse_point(target)
            or _remote_identity(repo.url) is None):
        return None
    try:
        temporary, hooks_path = _prepare_hooks(target)
    except (OSError, ClonerError) as exc:
        return _fetch_exception_note(exc)
    note: str | None = None
    try:
        try:
            initial = _snapshot(target, repo.url, hooks_path, repo.untracked)
            old_tracking_oid = initial.upstream.tracking_oid
            if old_tracking_oid is None:
                old_tracking_oid = _direct_ref_oid(target, initial.upstream.tracking_ref, hooks_path)
            _git(
                target,
                ["fetch", "--no-tags", "--no-recurse-submodules", "--no-prune", "--refmap=", "--",
                 initial.upstream.remote, f"{initial.upstream.source_ref}:"],
                hooks_path,
            )
            fetched_oid = _fetched_commit(target, hooks_path)
            _assert_same(initial, _snapshot(target, repo.url, hooks_path, repo.untracked))
            _publish_tracking(target, initial.upstream.tracking_ref, old_tracking_oid, fetched_oid, hooks_path)
        except _SkipUpdate:
            pass
        except _UnreadableHead:
            return None  # Nothing was fetched; the status line reports the damaged repository.
        except ClonerError as exc:
            note = _FETCH_FAILURE_NOTE.format(exc)
        try:
            if note is None and repo.fetch_all:
                # As in batch: also for a repository the update would skip, when its remote is the configured one.
                remote = _upstream_remote(target, repo.url, hooks_path)
                if remote is not None:
                    _fetch_all(target, remote, hooks_path)
        except ClonerError as exc:
            note = _FETCH_FAILURE_NOTE.format(exc)
    finally:
        try:
            temporary.cleanup()
        except OSError:
            pass
    return note


def _find_repositories(folder: Path, depth: int) -> list[Path]:
    """Git worktrees under folder, looking at most depth levels down."""
    if depth <= 0:
        return []
    found = []
    try:
        children = sorted(folder.iterdir())
    except OSError:
        return []
    for child in children:
        if child.name.startswith(".") or not child.is_dir() or child.is_symlink():
            continue
        found.extend([child] if _present(child / ".git") else _find_repositories(child, depth - 1))
    return found


def _unconfigured_work(target: Path) -> list[str]:
    """Work in a repository outside the configuration that exists only on this PC.

    Such a repository has no configured remote to compare with, so everything that
    is not on one of its own remotes counts. Best effort: an unreadable repository
    reports nothing rather than failing the whole status run.
    """
    try:
        if not _is_worktree_root(target):
            return []
        notes = []
        if _git_required(target, ["status", "--porcelain=v1", "-z", "--untracked-files=normal"], None):
            notes.append("uncommitted changes")
        return notes + _local_only_work(target)[0]
    except ClonerError:
        return []


def _linked_worktrees(target: Path) -> list[Path]:
    """Existing linked worktrees of the repository at target (its main worktree excluded)."""
    try:
        # Line format, not -z: that needs Git 2.36, and a path with a line break is not worth it.
        listing = _git_required(target, ["worktree", "list", "--porcelain"], None)
    except ClonerError:
        return []
    paths = [line[len("worktree "):] for line in listing.splitlines() if line.startswith("worktree ")]
    return [path for path in map(Path, paths[1:]) if path.is_dir()]


def _real_key(path: Path | str) -> str:
    return _normalize_path(os.path.realpath(path))


def _worktree_notes(target: Path, known: set[str], *, root_checked: bool = False) -> tuple[list[str], int]:
    """Record target's linked worktrees in known; note those with uncommitted changes, which exist only here."""
    try:
        # A standalone Git directory has no other worktrees. A gitfile or an unreadable
        # directory needs Git to locate the common directory and its worktree records.
        with os.scandir(target / ".git") as entries:
            if not any(entry.name.casefold() in ("commondir", "worktrees") for entry in entries):
                return [], 0
    except OSError:
        pass
    if not root_checked and not _is_worktree_root(target):
        return [], 0
    dirty = []
    for worktree in _linked_worktrees(target):
        known.add(_real_key(worktree))
        try:
            if _git_required(worktree, ["status", "--porcelain=v1", "-z", "--untracked-files=normal"], None):
                dirty.append(str(worktree))
        except ClonerError:
            continue
    if not dirty:
        return [], 0
    shown = ", ".join(dirty[:3]) + (f", and {len(dirty) - 3} more" if len(dirty) > 3 else "")
    return [f"uncommitted changes in {len(dirty)} linked worktree(s): {shown}"], len(dirty)


def _root_commits(target: Path) -> frozenset[str]:
    """Root commits reachable from HEAD: shared by every copy of a repository, whatever its name or URL."""
    try:
        return frozenset(_git_required(target, ["rev-list", "--max-parents=0", "HEAD"], None).split())
    except ClonerError:
        return frozenset()


def _advertised_objects(url: str) -> frozenset[str]:
    """Branch and tag tips the remote at url advertises; empty when it cannot be asked.

    One round trip that downloads nothing. It runs where clone would, so the same Git
    configuration and credentials apply.
    """
    if _remote_identity(url) is None:
        return frozenset()
    try:
        result = _run_git_process(["git", "ls-remote", "--heads", "--tags", "--", url], check=True, shell=False,
                                  capture_output=True, text=True, encoding="utf-8", errors="surrogateescape")
    except (OSError, subprocess.CalledProcessError):
        return frozenset()
    return frozenset(fields[0] for line in _git_stdout(result).splitlines()
                     if (fields := line.split()) and _OID_RE.fullmatch(fields[0]))


def _stored_objects(target: Path, oids: frozenset[str]) -> frozenset[str]:
    """Which of oids are commits or tags already stored in target. Reads only what is on disk."""
    try:
        # A partial clone downloads an object it lacks when asked about it: never cause that.
        if _git_optional(target, ["config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$"],
                         None, expected_exit_codes=(1,)):
            return frozenset()
        result = _git(target, ["cat-file", "--batch-check"], read_only=True,
                      input="".join(f"{oid}\n" for oid in sorted(oids)))
    except ClonerError:
        return frozenset()
    return frozenset(fields[0] for line in _git_stdout(result).splitlines()
                     if len(fields := line.split()) == 3 and fields[1] in ("commit", "tag"))


class _HistoryMatcher:
    """Names the configured repository that an unconfigured one shares its history with.

    A repository renamed or moved on the remote is cloned again under its new name and
    leaves the old folder behind; this names the new one without touching either. Cloned
    repositories are compared by root commit. Their histories are read only when the first
    candidate asks, so a run without EXTRA repositories costs nothing. Several matches
    (a fork next to its upstream) say nothing.

    pending lists configured repositories that are not cloned yet and is given only with
    --fetch. When no cloned repository matches, their remotes are asked once for their
    branch and tag tips; a candidate that already stores one of those commits is the old
    copy. Nothing is downloaded, so a copy older than every tip stays unexplained.
    """

    def __init__(self, configured: list[tuple[str, Path]], pending: list[tuple[str, str]] | None = None):
        self._configured = configured  # (label, path); filled by the caller before the first match
        self._pending = pending        # (label, URL)
        self._roots: list[tuple[str, frozenset[str]]] | None = None
        self._tips: list[tuple[str, frozenset[str]]] | None = None
        self._not_cloned: set[str] = set()

    def __call__(self, target: Path) -> str | None:
        """The one configured repository that shares target's history, if exactly one does."""
        if not _is_worktree_root(target):
            return None
        roots = _root_commits(target)
        if not roots:
            return None
        if self._roots is None:
            self._roots = [(label, found) for label, path in self._configured
                           if _is_worktree_root(path) and (found := _root_commits(path))]
        labels = {label for label, found in self._roots if found & roots}
        if labels or not self._pending:
            return labels.pop() if len(labels) == 1 else None
        labels = self._pending_matches(target)
        if len(labels) != 1:
            return None
        self._not_cloned |= labels
        return labels.pop()

    def _pending_matches(self, target: Path) -> set[str]:
        if self._tips is None:
            print(f"Status: asking the remote of each repository that is not cloned yet ({len(self._pending)}) "
                  "for its branch and tag tips, to explain EXTRA repositories", flush=True)
            # This is only a hint: never wait for a credential or host-key prompt, terminal or not.
            token = _unattended.set({}) if _unattended.get() is None else None
            try:
                self._tips = [(label, tips) for label, url in self._pending if (tips := _advertised_objects(url))]
            finally:
                if token is not None:
                    _unattended.reset(token)
        if not self._tips:
            return set()
        stored = _stored_objects(target, frozenset().union(*(tips for _, tips in self._tips)))
        return {label for label, tips in self._tips if tips & stored}

    def note(self, label: str) -> str:
        if label in self._not_cloned:
            return f"shares history with {label}, which is not cloned yet (old name?)"
        return f"shares history with {label} (old name or a second copy?)"


def _report_top_level(root: Path, top_folders: set[str], counts: dict, emit, match,
                      worktrees: frozenset[str] | set[str] = frozenset()) -> None:
    """Report folders directly under the destination that no source uses."""
    try:
        children = sorted(root.iterdir())
    except OSError:
        return
    for child in children:
        if (child.name.startswith(".") or not child.is_dir() or child.is_symlink()
                or child.name.casefold() in top_folders or _real_key(child) in worktrees):
            continue
        inner = []
        same = None
        if _present(child / ".git"):
            same = match(child)
            detail = "; ".join(["Git repository not in this configuration",
                                *([match.note(same)] if same else []), *_unconfigured_work(child)])
        else:
            # Old layouts nest repositories one or two levels down.
            found = [repo for repo in _find_repositories(child, 2) if _real_key(repo) not in worktrees]
            if not found:
                continue
            local = matching = 0
            for repo in found:
                notes, repo_same = _unconfigured_work(repo), match(repo)
                local += bool(notes)
                matching += bool(repo_same)
                if notes or repo_same:
                    inner.append(("/".join(repo.relative_to(root).parts),
                                  "; ".join([*([match.note(repo_same)] if repo_same else []), *notes]),
                                  repo, repo_same))
            summary = "".join([f"; {local} with local-only work" if local else "",
                               f"; {matching} matching configured repositories" if matching else ""])
            detail = f"folder not used by this configuration ({len(found)} Git repositories inside{summary})"
        counts["extra"] += 1
        emit("extra", child.name, detail, child, inner, same)


def _offline_folders(sources: list[dict], root: Path, base_dir: Path,
                     project_layout: bool) -> list[tuple[Path, str]]:
    """Scan each source's folder once, keeping the first label for a shared path."""
    folders = {}
    for source in sources:
        label = source["name"]
        folder = _source_destination(source, base_dir)
        if folder is None:
            if project_layout:
                folder, label = root, ""
            else:
                folder = root / label
        folders.setdefault(_real_key(folder), (folder, label))
    return list(folders.values())


def _status_entry(state: str, name: str, detail: str, path: Path, local_work: dict[str, int] | None,
                  json_out) -> dict:
    entry = {"state": state, "name": name, "detail": detail, "path": str(path)}
    if local_work is not None:
        entry["localWork"] = local_work
    if json_out is None:
        print(f"{state.upper():<8} {name} | {detail} | {path}", flush=True)
    return entry


def _parallel_status(jobs: int, worker, arguments, on_error) -> Iterator:
    """Run each status task in its own context and yield results in submission order."""
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(copy_context().run, worker, *args) for args in arguments]
        try:
            for future in futures:
                try:
                    result = future.result()
                except Exception as exc:
                    result = on_error(exc)
                yield result
        except BaseException:
            pool.shutdown(wait=True, cancel_futures=True)
            raise


def _offline_report(folders: list[tuple[Path, str]], root: Path, json_out, jobs: int = 1) -> int:
    """Report repositories found on disk without enumerating the remote sources."""
    print("Status: offline local check (no network); MISSING and EXTRA are not reported", flush=True)
    counts = dict.fromkeys(_STATUS_STATES, 0)
    entries = []

    def targets() -> Iterator[tuple[str, Path]]:
        seen = set()
        for folder, label in folders:
            for target in _find_repositories(folder, 2):
                key = _real_key(target)
                if key in seen:
                    continue
                seen.add(key)
                name = target.relative_to(folder).as_posix()
                if label:
                    name = f"{label}/{name}"
                yield name, target

    def emit(name, target, result):
        state, detail, local_work = result
        counts[state] += 1
        entries.append(_status_entry(state, name, detail, target, local_work, json_out))

    # Even read-only Git commands can fetch missing objects in a partial clone.
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    token = _git_process_runner.set(partial(subprocess.run, env=env, stdin=subprocess.DEVNULL))
    try:
        tasks = list(targets()) if jobs > 1 else targets()
        if jobs > 1 and len(tasks) > 1:
            args = ((target,) for _, target in tasks)
            results = _parallel_status(jobs, _inspect_offline, args, _inspection_error)
            for (name, target), result in zip(tasks, results, strict=True):
                emit(name, target, result)
        else:
            for name, target in tasks:
                try:
                    result = _inspect_offline(target)
                except Exception as exc:
                    result = _inspection_error(exc)
                emit(name, target, result)
    finally:
        _git_process_runner.reset(token)
    return _finish_status(counts, entries, root, json_out, offline=True)


def _status_report(tasks: list, listing_failed: int, root: Path | None = None,
                   top_folders: set[str] | None = None, *, fetch: bool = False, json_out=None,
                   jobs: int = 1) -> int:
    """Compare the configuration with the disk; changes nothing unless fetch is requested.

    With json_out the report is written there as one JSON document instead of lines.
    """
    counts = dict.fromkeys(_STATUS_STATES, 0)
    entries = []

    def emit(state: str, name: str, detail: str, path: Path, inside=(), same: str | None = None,
             local_work: dict[str, int] | None = None) -> None:
        entry = _status_entry(state, name, detail, path, local_work, json_out)
        if same:
            entry["sameHistoryAs"] = same
        if inside:
            entry["inside"] = [{"name": inner, "detail": notes, "path": str(where),
                                **({"sameHistoryAs": inner_same} if inner_same else {})}
                               for inner, notes, where, inner_same in inside]
        entries.append(entry)
        if json_out is None:
            for inner, notes, where, _inner_same in inside:
                print(f"{'':<8} {inner} | {notes} | {where}", flush=True)

    print("Status: fetching each repository's upstream branch first; worktrees are not changed" if fetch
          else "Status: local check only (no fetch); ahead/behind use each repository's last fetch", flush=True)
    targets = set()
    parents = {}
    configured: list[tuple[str, Path]] = []
    pending: list[tuple[str, str]] = []  # not cloned yet; their remotes may explain an EXTRA repository
    match = _HistoryMatcher(configured, pending if fetch else None)
    worktrees: set[str] = set()  # linked worktrees of configured repositories: part of them, not EXTRA
    # Parallel Git or SSH prompts would be indistinguishable even at a terminal.
    parallel_fetch = fetch and jobs > 1 and len(tasks) > 1
    token = _unattended.set({}) if parallel_fetch or (fetch and not _is_terminal(sys.stdin)) else None
    try:
        fetch_notes = None
        if parallel_fetch:
            args = ((repo, parent / repo.name) for repo, parent, _ in tasks)
            fetch_notes = list(_parallel_status(jobs, _fetch_tracking, args, _fetch_exception_note))
        for index, (repo, parent, label) in enumerate(tasks):
            target = parent / repo.name
            if fetch_notes is not None:
                note = fetch_notes[index]
            else:
                try:
                    note = _fetch_tracking(repo, target) if fetch else None
                except Exception as exc:
                    note = _fetch_exception_note(exc)
            try:
                state, detail, local_work = _inspect(repo, target)
                if state not in ("missing", "error"):
                    # A completed snapshot or counts for a skipped repository already verified the root.
                    root_checked = state != "skip" or local_work is not None
                    notes, dirty = _worktree_notes(target, worktrees, root_checked=root_checked)
                    if local_work is not None:
                        local_work["dirtyWorktrees"] = dirty
                    for extra_note in notes:
                        state = "warn" if state == "ok" else state
                        detail = f"{detail}; {extra_note}"
            except Exception as exc:
                state, detail, local_work = _inspection_error(exc)
            if note:
                state = "warn" if state == "ok" else state
                detail = f"{detail}; {note}"
            counts[state] += 1
            emit(state, f"{label}/{repo.name}", detail, target, local_work=local_work)
            configured.append((f"{label}/{repo.name}", target))
            if state == "missing":
                pending.append((f"{label}/{repo.name}", repo.url))
            targets.add(_normalize_path(target))
            parents.setdefault(_normalize_path(parent), (parent, label))
    finally:
        if token is not None:
            _unattended.reset(token)
    # Report what is on disk next to configured repositories but not in the configuration.
    for parent, label in parents.values():
        try:
            children = sorted(parent.iterdir())
        except OSError:
            continue
        for child in children:
            if (_normalize_path(child) in targets or not child.is_dir() or child.is_symlink()
                    or _real_key(child) in worktrees):
                continue
            same = None
            if child.name.startswith(".clone-"):
                state, detail = "partial", "temporary folder left by a failed clone; inspect and delete it"
            elif _present(child / ".git"):
                state = "extra"
                same = match(child)
                detail = "; ".join(["Git repository not in this configuration",
                                    *([match.note(same)] if same else []), *_unconfigured_work(child)])
            else:
                continue
            counts[state] += 1
            emit(state, f"{label}/{child.name}", detail, child, same=same)
    top_level_checked = False
    if root is not None and top_folders is not None:
        if listing_failed:
            # A failed source's folder is unknown, so it could be misreported as EXTRA.
            print("Top-level check skipped: a listing failed, so the configured folders are incomplete",
                  flush=True)
        else:
            _report_top_level(root, top_folders, counts, emit, match, worktrees)
            top_level_checked = True
    return _finish_status(counts, entries, root, json_out, listing_failed=listing_failed,
                          top_level_checked=top_level_checked, fetch=fetch)


def _finish_status(counts: dict, entries: list, root: Path | None, json_out, *, listing_failed: int = 0,
                   top_level_checked: bool = False, fetch: bool = False, offline: bool = False) -> int:
    print("Summary: " + " ".join(f"{key}={value}" for key, value in counts.items())
          + f" listing_failed={listing_failed}", flush=True)
    in_sync = not listing_failed and all(value == 0 for key, value in counts.items() if key != "ok")
    success = "In sync locally." if offline else "In sync with the configuration."
    print(success if in_sync else "Needs attention: see entries other than OK.", flush=True)
    if json_out is not None:
        document = {
            "version": 1,
            "offline": offline,
            "destination": None if root is None else str(root),
            "fetched": fetch,
            "inSync": in_sync,
            "listingFailed": listing_failed,
            "topLevelChecked": top_level_checked,
            "summary": counts,
            "entries": entries,
        }
        json_out.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        json_out.flush()
    return 0 if in_sync else 1


def _repo_tags(repo: Repository) -> str:
    """Selection-menu hints such as " [archived]"."""
    tags = [flag for _key, flag in _GITHUB_FLAGS if getattr(repo, flag)]
    return "".join(f" [{tag}]" for tag in tags)


_GITHUB_FLAGS = (("skipArchived", "archived"), ("skipForks", "fork"))


def _github_flags(source: dict) -> list[tuple[str, str]]:
    """Validate skipArchived / skipForks and return the enabled (setting, flag) pairs."""
    enabled = []
    for key, flag in _GITHUB_FLAGS:
        if key not in source:
            continue
        if not isinstance(source[key], bool):
            raise ClonerError(f"{key} must be true or false")
        if source.get("provider") not in {"github", "github-user", "gitlab"}:
            raise ClonerError(f"{key} is only supported for GitHub and GitLab sources")
        if source[key]:
            enabled.append((key, flag))
    return enabled


_AFFILIATIONS = ("owner", "collaborator", "organization_member")


def _affiliation(source: dict) -> str:
    """Validate github-user "affiliation" and return the API query value (default: owner)."""
    if "affiliation" not in source:
        return "owner"
    if source.get("provider") != "github-user":
        raise ClonerError("affiliation is only supported for provider github-user")
    value = source["affiliation"]
    if (not isinstance(value, list) or not value or len(set(map(str, value))) != len(value)
            or any(item not in _AFFILIATIONS for item in value)):
        raise ClonerError("affiliation must be a nonempty list of owner, collaborator, organization_member")
    return ",".join(value)


def _flag(config: dict, key: str, default: bool = False) -> bool:
    value = config.get(key, default)
    if not isinstance(value, bool):
        raise ClonerError(f"{key} must be true or false")
    return value


def _source_destination(source: dict, base_dir: Path) -> Path | None:
    """Folder that holds this source's repositories instead of <destination>/<source name>."""
    if "destination" not in source:
        return None
    value = source["destination"]
    if not isinstance(value, str) or not value.strip():
        raise ClonerError("source destination must be a nonempty path string")
    path = Path(value).expanduser()
    return Path(os.path.abspath(path if path.is_absolute() else base_dir / path))


def _patterns(source: dict, key: str) -> list[str]:
    value = source.get(key, [])
    if not isinstance(value, list) or any(
        not isinstance(pattern, str) or not pattern.strip() for pattern in value
    ):
        raise ClonerError(f"{key} must be a list of nonempty name patterns")
    return value


def _project_sources(source: dict) -> list[tuple[dict, tuple[str, ...]]]:
    """Expand project lists while keeping legacy single-project paths stable."""
    if "projects" not in source:
        return [(source, (source["name"],))]
    if source.get("provider") not in {"bitbucket-cloud", "bitbucket-server"}:
        raise ClonerError("projects is only supported for Bitbucket sources")
    if "project" in source:
        raise ClonerError("Use either project or projects, not both")
    projects = source["projects"]
    if not isinstance(projects, list) or not projects:
        raise ClonerError("projects must be a nonempty list of project keys")
    seen = set()
    expanded = []
    for project in projects:
        if not isinstance(project, str) or not project.strip():
            raise ClonerError("projects must contain nonempty project keys")
        folder_name(project)
        if project.casefold() in seen:
            raise ClonerError(f"Duplicate project key: {project}")
        seen.add(project.casefold())
        child = {key: value for key, value in source.items() if key != "projects"}
        child["project"] = project
        expanded.append((child, (source["name"], project)))
    return expanded


LAYOUTS = ("source", "project")


def _project_folder(source: dict, repos: list[Repository]) -> str:
    """Folder used by layout "project"; matches the folder TUI would choose.

    Bitbucket: project display name. GitHub organization: organization.
    GitHub personal account: owner login. Direct Git URLs: source name.
    """
    provider = source["provider"]
    if provider == "github":
        value = required(source, "organization")
    elif provider == "gitlab":
        value = required(source, "group").strip("/").rpartition("/")[2]
    elif provider in {"github-user", "bitbucket-cloud", "bitbucket-server"}:
        names = {repo.namespace for repo in repos if repo.namespace}
        if len(names) > 1:
            raise ClonerError("Repositories in one project report different project names")
        # With no repositories nothing is created, so the fallback is only a label.
        value = names.pop() if names else source.get("project") or source["name"]
    else:
        value = source["name"]
    try:
        return folder_name(value)
    except ClonerError:
        raise ClonerError(
            f"Project name {value!r} cannot be used as a folder name; use layout \"source\""
        ) from None


def _select_indices(title: str, labels: list[str]) -> list[int]:
    print(f"\n{title} ({len(labels)})", flush=True)
    for index, label in enumerate(labels, 1):
        clean = "".join(char if char.isprintable() else "?" for char in label)
        print(f"  {index:>3}. {clean}", flush=True)
    if not labels:
        return []
    while True:
        try:
            answer = input("Select numbers (1,3-5), all, none, or q to cancel: ").strip().lower()
        except EOFError:
            raise KeyboardInterrupt from None
        if answer == "q":
            raise KeyboardInterrupt
        if answer == "all":
            return list(range(len(labels)))
        if answer == "none":
            return []
        chosen = set()
        try:
            for part in answer.split(","):
                match = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", part)
                if not match:
                    raise ValueError
                start = int(match[1])
                end = int(match[2] or match[1])
                if not 1 <= start <= end <= len(labels):
                    raise ValueError
                chosen.update(range(start - 1, end))
            return sorted(chosen)
        except ValueError:
            print("Invalid selection. Use listed numbers, all, none, or q.", flush=True)


def available_workspaces(credentials: dict) -> list[tuple[str, str]]:
    """List the authenticated user's Cloud workspaces, following every page."""
    api = Api("https://api.bitbucket.org/2.0", credentials)
    url = f"{api.base}/user/workspaces?pagelen=100"
    visited = set()
    found = {}
    while url:
        if not isinstance(url, str):
            raise ClonerError("Invalid workspace pagination URL")
        if url in visited:
            raise ClonerError("API returned a repeated workspace pagination URL")
        visited.add(url)
        print(f"Workspace discovery: page {len(visited)} ({len(found)} workspaces found)...", flush=True)
        try:
            data = api.get(url)
        except ClonerError as exc:
            raise ClonerError(
                f"Workspace listing failed: {exc}. Check the account's workspace access "
                "and API token scope read:workspace:bitbucket."
            ) from None
        if not isinstance(data, dict) or not isinstance(data.get("values"), list):
            raise ClonerError("Invalid workspace list response")
        for item in data["values"]:
            workspace = item.get("workspace") if isinstance(item, dict) else None
            if not isinstance(workspace, dict):
                raise ClonerError("Invalid workspace list entry")
            slug = required(workspace, "slug")
            name = workspace.get("name") or slug
            if not isinstance(name, str):
                raise ClonerError("Invalid workspace display name")
            found[slug] = name
        url = data.get("next")
    return sorted(found.items(), key=lambda item: (item[1].casefold(), item[0]))


def available_projects(source: dict) -> list[tuple[str, str]]:
    """Discover Cloud projects from accessible repositories using repository read scope."""
    provider = source["provider"]
    if provider == "bitbucket-cloud":
        api = Api("https://api.bitbucket.org/2.0", source)
        workspace = quote(required(source, "workspace"), safe="")
        query = urlencode({"pagelen": 100, "fields": "values.project.key,values.project.name,next"})
        url = f"{api.base}/repositories/{workspace}?{query}"
    else:
        api = Api(required(source, "baseUrl"), source)
        url = f"{api.base}/rest/api/1.0/projects?limit=100&start=0"
    found = {}
    visited = set()
    start = 0
    while url:
        if url in visited:
            raise ClonerError("API returned a repeated pagination URL")
        visited.add(url)
        print(f"Project discovery: page {len(visited)} ({len(found)} projects found)...", flush=True)
        data = api.get(url)
        for item in data["values"]:
            project = item.get("project") if provider == "bitbucket-cloud" else item
            if not project:
                continue
            key = folder_name(required(project, "key"))
            found[key] = str(project.get("name", key))
        if provider == "bitbucket-cloud":
            url = data.get("next")
        elif data["isLastPage"]:
            break
        else:
            next_start = data["nextPageStart"]
            if not isinstance(next_start, int) or next_start <= start:
                raise ClonerError("Invalid API pagination offset")
            start = next_start
            url = f"{api.base}/rest/api/1.0/projects?limit=100&start={start}"
    return sorted(found.items())


def _interactive_sources(sources: list[dict], selector=None, *, project_folders=False) -> tuple[list, int]:
    select = selector or _select_indices
    selected = (select("Sources", [s["name"] for s in sources])
                if len(sources) > 1 else [0])
    expanded = []
    failed = 0
    for index in selected:
        source = sources[index]
        if source.get("provider") not in {"bitbucket-cloud", "bitbucket-server"}:
            expanded.extend(_project_sources(source))
            continue
        print(f"[{source['name']}] Discovering accessible projects...", flush=True)
        try:
            projects = available_projects(source)
        except (ClonerError, KeyError, TypeError, ValueError) as exc:
            print(f"[{source['name']}] Project listing failed: {exc}", file=sys.stderr, flush=True)
            failed += 1
            continue
        selected_projects = select(
            f"Projects in {source['name']}", [f"{key} | {name}" for key, name in projects])
        for project_index in selected_projects:
            key, project_name = projects[project_index]
            child = {k: v for k, v in source.items() if k != "projects"}
            child["project"] = key
            if project_folders:
                parts = (folder_name(project_name),)
            else:
                parts = ((source["name"],) if source.get("project") == key
                         else (source["name"], key))
            expanded.append((child, parts))
    if project_folders:
        seen = set()
        for _, parts in expanded:
            path_key = tuple(part.casefold() for part in parts)
            if path_key in seen:
                raise ClonerError(f"Duplicate project folder: {'/'.join(parts)}; select projects with distinct names")
            seen.add(path_key)
    return expanded, failed


@contextmanager
def _run_lock(root: Path):
    """Keep two runs from changing the same destination at once (e.g. overlapping scheduled runs).

    The operating system releases the lock when the process ends, so a crash leaves
    nothing stale. Where locking is unavailable the run continues without it.
    """
    handle = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        handle = open(root / _LOCK_NAME, "a+b")
    except OSError:
        pass  # A destination that cannot be written fails with its own message during the run.
    try:
        if handle is not None:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise ClonerError(
                        f"Another repo-cloner run is using {root}; wait for it to finish and run again"
                    ) from None
        yield
    finally:
        if handle is not None:
            handle.close()


def _run_with_progress(repo: Repository, parent: Path, dry_run: bool,
                       completed: int, total: int, label: str) -> str:
    started = time.monotonic()
    stopped = threading.Event()

    def report():
        elapsed = time.monotonic() - started
        print(f"Progress: {completed}/{total} ({completed * 100 // total}%) "
              f"RUNNING {label} elapsed={elapsed:.0f}s", flush=True)

    def heartbeat():
        while not stopped.wait(1):
            report()

    report()
    worker = None
    if not dry_run and _is_terminal(sys.stdout):
        worker = threading.Thread(target=heartbeat, daemon=True)
        worker.start()
    try:
        return clone(repo, parent, dry_run)
    finally:
        stopped.set()
        if worker is not None:
            worker.join()


def run(config_path: Path, dry_run: bool = False, destination: Path | None = None,
        *, interactive: bool = False, ui=None, config: dict | None = None, progress_ui=None,
        status: bool = False, fetch: bool = False, offline: bool = False, json_out=None) -> int:
    interactive = interactive or ui is not None
    select = ui.select if ui is not None else _select_indices
    if config is None:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict):
        raise ClonerError("Configuration must be a JSON object")
    protocol = config.get("protocol", "ssh")
    if protocol not in {"ssh", "https"}:
        raise ClonerError("protocol must be ssh or https")
    layout = config.get("layout", "source")
    if layout not in LAYOUTS:
        raise ClonerError("layout must be source or project")
    # TUI chooses its own project folders, so layout only applies to batch and -i.
    project_layout = layout == "project" and ui is None
    default_submodules = _flag(config, "submodules")
    default_untracked = _flag(config, "allowUntracked")
    default_fetch_all = _flag(config, "fetchAll")
    jobs = config.get("jobs", 1)
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= _MAX_JOBS:
        raise ClonerError(f"jobs must be a whole number from 1 to {_MAX_JOBS}")
    sources = config.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ClonerError("sources must be a nonempty list")
    default_credentials = config.get("credentials")
    if default_credentials is not None and (
            not isinstance(default_credentials, str) or not default_credentials.strip()):
        raise ClonerError("credentials must be a nonempty path string")
    base_dir = Path(os.path.abspath(config_path)).parent
    credential_cache: dict = {}
    names = set()
    expanded = []
    resolved_sources = []
    for source in sources:
        if not isinstance(source, dict):
            raise ClonerError("Each source must be an object")
        if not (status and offline):
            source = _with_credentials(source, default_credentials, base_dir, credential_cache)
        _flag(source, "submodules", default_submodules)
        _flag(source, "allowUntracked", default_untracked)
        _flag(source, "fetchAll", default_fetch_all)
        _affiliation(source)
        if _source_destination(source, base_dir) is not None and ui is not None:
            raise ClonerError("source destination is only supported in batch and -i")
        resolved_sources.append(source)
        name = folder_name(required(source, "name"))
        if name.casefold() in names:
            raise ClonerError(f"Duplicate source name: {name}")
        names.add(name.casefold())
        _patterns(source, "include")
        _patterns(source, "exclude")
        _github_flags(source)
        expanded.extend(_project_sources(source))
    _check_fields(config)
    sources = resolved_sources
    if destination is not None:
        root = Path(os.path.abspath(destination.expanduser()))
    else:
        configured = config.get("destination", "./clones")
        if not isinstance(configured, str) or not configured.strip():
            raise ClonerError("destination must be a nonempty path string")
        root = Path(configured).expanduser()
        if not root.is_absolute():
            root = Path(os.path.abspath(config_path)).parent / root
        root = Path(os.path.abspath(root))
    if status and offline:
        return _offline_report(_offline_folders(sources, root, base_dir, project_layout), root, json_out, jobs)
    if not dry_run and not shutil.which("git"):
        raise ClonerError("Git was not found in PATH. Install Git first.")
    counts = dict.fromkeys(("cloned", "updated", "unchanged", "skipped", "planned", "failed"), 0)
    print(f"Destination: {root}", flush=True)
    if interactive and _STDIN_CREDENTIALS in credential_cache:
        raise ClonerError('credentials "-" uses standard input, which -i and TUI need for your answers')
    if interactive:
        expanded, counts["failed"] = _interactive_sources(sources, select, project_folders=ui is not None)
    tasks = []
    origins = []  # index into expanded for each task, used to save a batch file
    targets = set()
    project_folders: dict[str, int] = {}
    top_folders: set[str] = set()  # destination subfolders used by sources, for --status
    lock_roots = set()  # folders a real run writes into
    for index, (source, parts) in enumerate(expanded, 1):
        label = "/".join(parts)
        print(f"[{index}/{len(expanded)} {label}] Fetching repositories...", flush=True)
        try:
            repos = list(repositories(source, protocol))
            if project_layout:
                folder = _project_folder(source, repos)
                owner = project_folders.setdefault(folder.casefold(), index)
                if owner != index:
                    raise ClonerError(
                        f"Folder {folder!r} is already used by another source; "
                        "use distinct names or layout \"source\""
                    )
                parts = (folder,)
                label = folder
        except (ClonerError, KeyError, TypeError, ValueError) as exc:
            print(f"[{label}] Listing failed: {exc}", file=sys.stderr, flush=True)
            counts["failed"] += 1
            continue
        own = _source_destination(source, base_dir)
        if own is None:
            parent = root.joinpath(*parts)
            top_folders.add(parts[0].casefold())
            lock_roots.add(root)
        else:
            # The source names its own folder; only project keys of a "projects" list nest below it.
            parent = own.joinpath(*parts[1:]) if not project_layout else own
            lock_roots.add(own)
            try:
                top_folders.add(own.relative_to(root).parts[0].casefold())
            except (ValueError, IndexError):
                pass  # Outside the main destination (or the destination itself): nothing to mark there.
        print(f"[{label}] Found {len(repos)} repositories", flush=True)
        include = _patterns(source, "include")
        exclude = _patterns(source, "exclude")
        skip_flags = _github_flags(source)
        for repo in repos:
            try:
                name = folder_name(repo.name)
                flagged = next((flag for _key, flag in skip_flags if getattr(repo, flag)), None)
                if flagged:
                    print(f"SKIP  [{label}/{name}] ({flagged})", flush=True)
                    counts["skipped"] += 1
                    continue
                if (
                    include and not any(fnmatchcase(name, pattern) for pattern in include)
                ) or any(fnmatchcase(name, pattern) for pattern in exclude):
                    print(f"SKIP  [{label}/{name}] (name filter)", flush=True)
                    counts["skipped"] += 1
                    continue
                target_key = str(parent / name).casefold()
                if target_key in targets:
                    raise ClonerError("Duplicate repository destination (another repository "
                                      "with the same name uses this folder)")
                targets.add(target_key)
                if source.get("submodules", default_submodules):
                    repo = _replace(repo, submodules=True)
                if source.get("allowUntracked", default_untracked):
                    repo = _replace(repo, untracked=True)
                if source.get("fetchAll", default_fetch_all):
                    repo = _replace(repo, fetch_all=True)
                tasks.append((repo, parent, label))
                origins.append(index - 1)
            except (ClonerError, OSError) as exc:
                print(f"[{label}/{repo.name}] {exc}", file=sys.stderr, flush=True)
                counts["failed"] += 1
    if interactive:
        selected = select("Repositories", [
            f"{label}/{repo.name}{_repo_tags(repo)} -> {parent / repo.name}" for repo, parent, label in tasks])
        counts["skipped"] += len(tasks) - len(selected)
        tasks = [tasks[index] for index in selected]
        origins = [origins[index] for index in selected]
    if status:
        return _status_report(tasks, counts["failed"], root, top_folders, fetch=fetch, json_out=json_out,
                              jobs=jobs)
    print(f"Targets: {len(tasks)} repositories", flush=True)
    preview = []
    checks: _PreviewChecks = {}
    print("# | Source / Repository | Action | Destination", flush=True)
    for index, (repo, parent, label) in enumerate(tasks, 1):
        target = parent / repo.name
        action = "UPDATE?" if target.is_dir() else "CLONE"
        if target.is_symlink() or _is_reparse_point(target) or (target.exists() and not target.is_dir()):
            action = "SKIP"
        elif dry_run and action == "UPDATE?":
            # Dry-run can afford the local checks; the reason follows on the repository's own line.
            try:
                outcome = _update_blocker(repo, target)
                checks[target] = outcome
                if outcome[1] is not None:
                    action = "SKIP"
            except ClonerError as exc:
                checks[target] = exc
                action = "FAIL"
        print(f"{index} | {label}/{repo.name} | {action} | {target}", flush=True)
        preview.append(f"{action} | {label}/{repo.name} -> {target}")
    print("UPDATE? = local checks passed; the remote is checked during execution" if dry_run
          else "UPDATE? = eligibility will be checked during execution", flush=True)
    if ui is not None and tasks:
        confirmed = ui.confirm(preview, dry_run=dry_run)
        if not dry_run and not confirmed:
            print("Cancelled. No repositories were changed.", flush=True)
            return 1 if counts["failed"] else 0
        _offer_batch_save(ui, config_path, root, protocol, expanded, tasks, origins)
    elif interactive and tasks and not dry_run:
        try:
            answer = input(f"Execute {len(tasks)} selected repositories? [y/N]: ").strip().lower()
        except EOFError:
            raise KeyboardInterrupt from None
        if answer not in {"y", "yes"}:
            print("Cancelled. No repositories were changed.", flush=True)
            return 1 if counts["failed"] else 0
    if dry_run or not tasks:
        return _execute(tasks, counts, dry_run, interactive, progress_ui, checks=checks)
    with ExitStack() as locks:
        # Always in the same order, so two runs cannot each hold what the other waits for.
        for folder in sorted(lock_roots, key=_normalize_path):
            locks.enter_context(_run_lock(folder))
        return _execute(tasks, counts, dry_run, interactive, progress_ui, jobs)


def _run_parallel(tasks: list, counts: dict, jobs: int, attention: list) -> None:
    """Process repositories side by side; each one still runs the same clone/update steps.

    Lines of different repositories interleave, so every line names its repository.
    """
    def work(repo, parent):
        reasons = []
        _skip_reasons.set(reasons)
        _parallel.set(True)
        try:
            return clone(repo, parent, False), reasons
        except (ClonerError, OSError) as exc:
            return exc, reasons

    results = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        # Worker threads do not see this thread's context, so hand each task a copy.
        futures = {pool.submit(copy_context().run, work, repo, parent): index
                   for index, (repo, parent, _label) in enumerate(tasks)}
        try:
            for completed, future in enumerate(as_completed(futures), 1):
                index = futures[future]
                repo, parent, label = tasks[index]
                outcome, reasons = future.result()
                if isinstance(outcome, Exception):
                    print(f"[{label}/{repo.name}] {outcome}", file=sys.stderr, flush=True)
                    results[index] = f"FAIL  {label}/{repo.name} | {outcome} | {parent / repo.name}"
                    outcome = "failed"
                elif outcome == "skipped":
                    reason = reasons[-1] if reasons else "see the SKIP line above"
                    results[index] = f"SKIP  {label}/{repo.name} | {reason} | {parent / repo.name}"
                counts[outcome] += 1
                print(f"Progress: {completed}/{len(tasks)} ({completed * 100 // len(tasks)}%) "
                      f"{outcome.upper()} {label}/{repo.name}", flush=True)
        except BaseException:
            # Stop handing out work; repositories already running finish their current Git command.
            pool.shutdown(wait=True, cancel_futures=True)
            raise
    attention.extend(results[index] for index in sorted(results))


def _execute(tasks: list, counts: dict, dry_run: bool, interactive: bool, progress_ui, jobs: int = 1,
             *, checks: _PreviewChecks | None = None) -> int:
    if progress_ui is not None and tasks and not dry_run:
        from .progress import execute

        return execute(progress_ui, tasks, counts, clone, ClonerError, _git_process_runner)
    # A batch started without a terminal (scheduler, CI, pipe) cannot answer a Git or SSH prompt.
    # Side by side, prompts from several Git processes could not be told apart either.
    unattended = not dry_run and ((not interactive and not _is_terminal(sys.stdin)) or jobs > 1)
    attention = []
    reasons = []
    tokens = [(_skip_reasons, _skip_reasons.set(reasons))]
    if dry_run:
        tokens.append((_preview_checks, _preview_checks.set(checks)))
    if unattended:
        tokens.append((_unattended, _unattended.set({})))
    try:
        if jobs > 1 and len(tasks) > 1:
            print(f"Jobs: up to {jobs} repositories at a time", flush=True)
            _run_parallel(tasks, counts, jobs, attention)
            tasks = []
        for completed, (repo, parent, label) in enumerate(tasks):
            del reasons[:]
            try:
                outcome = _run_with_progress(repo, parent, dry_run, completed, len(tasks),
                                             f"{label}/{repo.name}")
                counts[outcome] += 1
                if outcome == "skipped":
                    reason = reasons[-1] if reasons else "see the SKIP line above"
                    attention.append(f"SKIP  {label}/{repo.name} | {reason} | {parent / repo.name}")
            except (ClonerError, OSError) as exc:
                outcome = "failed"
                counts[outcome] += 1
                print(f"[{label}/{repo.name}] {exc}", file=sys.stderr, flush=True)
                attention.append(f"FAIL  {label}/{repo.name} | {exc} | {parent / repo.name}")
            print(f"Progress: {completed + 1}/{len(tasks)} ({(completed + 1) * 100 // len(tasks)}%) "
                  f"{outcome.upper()} {label}/{repo.name}", flush=True)
    finally:
        for variable, token in reversed(tokens):
            variable.reset(token)
    print("Done: " + " ".join(f"{key}={value}" for key, value in counts.items()), flush=True)
    if attention:
        # In a long log the reasons scroll away; repeat them where the run ends.
        print(f"Needs attention ({len(attention)}):", flush=True)
        for line in attention:
            print(line, flush=True)
    return 1 if counts["failed"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="repo-cloner", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--config", type=Path, default=Path("repositories.json"),
        help="Credentials JSON for TUI (default: repositories.json); full configuration for --batch/-i",
    )
    parser.add_argument(
        "--destination", type=Path,
        help="Initial TUI destination, or batch override; relative paths use the current directory",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List clone/update candidates without Git or temporary directories (not with --status)",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--interactive", "-i", action="store_true",
        help="Discover projects and select repositories from numbered menus before execution",
    )
    modes.add_argument(
        "--tui", action="store_true",
        help="Full-screen setup and selection (default; requires a terminal)",
    )
    modes.add_argument(
        "--batch", action="store_true",
        help="Run a full sources configuration without terminal menus",
    )
    modes.add_argument(
        "--status", action="store_true",
        help="Compare a full sources configuration with local folders; read-only unless --fetch is given",
    )
    parser.add_argument(
        "--offline", action="store_true",
        help="With --status, check local repositories without network access or credentials (incompatible with --fetch)",
    )
    parser.add_argument(
        "--fetch", action="store_true",
        help="With --status: fetch each repository's upstream branch first (worktrees are not changed)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="With --status: write the report to stdout as JSON; progress lines go to stderr",
    )
    args = parser.parse_args()
    if args.offline and not args.status:
        parser.error("--offline requires --status")
    if args.offline and args.fetch:
        parser.error("--offline cannot be combined with --fetch")
    if (args.fetch or args.json) and not args.status:
        parser.error("--fetch and --json require --status")
    if args.status and args.dry_run:
        # Silently ignoring it would look like a promise that --fetch does not keep.
        parser.error("--dry-run cannot be combined with --status; --status already changes no worktree "
                     "(only --fetch updates remote-tracking refs)")
    try:
        if args.status:
            if not args.json:
                return run(args.config, False, args.destination, status=True, fetch=args.fetch,
                           offline=args.offline)
            report = sys.stdout
            # Keep stdout a single JSON document; everything else is progress.
            with redirect_stdout(sys.stderr):
                return run(args.config, False, args.destination, status=True, fetch=args.fetch,
                           offline=args.offline, json_out=report)
        if not args.batch and not args.interactive:
            from .tui import TerminalUI

            ui = TerminalUI()
            credentials = json.loads(args.config.read_text(encoding="utf-8-sig"))
            if not isinstance(credentials, dict) or set(credentials) - _LOGIN_KEYS:
                raise ClonerError("TUI config must contain only username and token, or tokenFrom; "
                                  "use --batch or -i for a legacy sources file")
            _check_token_source(credentials)
            # Validate before opening setup; never display authentication values.
            Api("https://example.com", {"token": "read during setup", **credentials}
                if _TOKEN_FROM in credentials else credentials)
            config = ui.configure(credentials, args.config, args.destination)
            return run(args.config, args.dry_run, ui=ui, config=config, progress_ui=ui)
        return run(args.config, args.dry_run, args.destination, interactive=args.interactive)
    except (ClonerError, OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. No successful result is reported; inspect any partial clone.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
