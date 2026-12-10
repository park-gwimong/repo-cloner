"""The error type, the repository record and the input checks every module shares."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class ClonerError(Exception):
    """An actionable configuration, API or clone error."""


def _ascii_host(host: str, *, ipv6: bool = False) -> str | None:
    try:
        host.encode("ascii")
    except UnicodeEncodeError:
        return None
    pattern = r"[0-9A-Fa-f:.]+" if ipv6 else r"[A-Za-z0-9.-]+"
    return host.lower() if re.fullmatch(pattern, host) else None


@dataclass(frozen=True)
class Repository:
    name: str
    url: str
    # Bitbucket project display name or GitHub owner login, used by layout "project".
    namespace: str | None = field(default=None, compare=False)
    # Initialize submodules on clone and after a safe update ("submodules": true).
    submodules: bool = field(default=False, compare=False)
    # Update even when untracked files exist ("allowUntracked": true).
    untracked: bool = field(default=False, compare=False)
    # Also fetch every branch and new tag of the upstream remote ("fetchAll": true).
    fetch_all: bool = field(default=False, compare=False)
    # GitHub repository flags used by skipArchived / skipForks.
    archived: bool = field(default=False, compare=False)
    fork: bool = field(default=False, compare=False)


def folder_name(value: str) -> str:
    if (not isinstance(value, str) or not value or value in {".", ".."}
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', value)
            or value.endswith((".", " "))
            or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", value, re.I)):
        raise ClonerError(f"Invalid folder name: {value!r}")
    return value


def required(source: dict, key: str) -> str:
    value = source.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ClonerError(f"Missing or invalid setting: {key}")
    return value
