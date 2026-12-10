"""The configuration fields this version reads; anything else is refused with a suggestion."""

from __future__ import annotations

import difflib

from .base import ClonerError
from .logins import _LOGIN_KEYS


_TOP_LEVEL_FIELDS = frozenset({
    "credentials", "destination", "protocol", "layout", "submodules", "allowUntracked", "fetchAll", "jobs",
    "sources",
})
_SOURCE_FIELDS = frozenset({
    "name", "provider", "destination", "include", "exclude", "credentials", "submodules", "allowUntracked",
    "fetchAll",
}) | _LOGIN_KEYS
_PROVIDER_FIELDS = {
    "github": frozenset({"organization", "apiUrl", "skipArchived", "skipForks"}),
    # organization stays known so the dedicated github-user message explains the mistake.
    "github-user": frozenset({"organization", "apiUrl", "affiliation", "skipArchived", "skipForks"}),
    "gitlab": frozenset({"group", "baseUrl", "includeSubgroups", "skipArchived", "skipForks"}),
    "bitbucket-cloud": frozenset({"workspace", "project", "projects"}),
    "bitbucket-server": frozenset({"baseUrl", "project", "projects"}),
    "git": frozenset({"repositories"}),
}
_REPOSITORY_FIELDS = frozenset({"name", "url"})


def _unknown_field(field: str, known: frozenset[str], where: str) -> ClonerError:
    close = difflib.get_close_matches(field, known, n=1, cutoff=0.6) or [
        name for name in known if name.casefold() == field.casefold()]
    hint = f"; did you mean {close[0]!r}?" if close else ""
    return ClonerError(f"Unknown {where}{hint}")


def _check_fields(config: dict) -> None:
    """Refuse fields this version does not read, so a typo never silently changes nothing.

    Runs after the dedicated checks, whose messages say more for fields known elsewhere.
    """
    for key in config:
        if key not in _TOP_LEVEL_FIELDS:
            raise _unknown_field(key, _TOP_LEVEL_FIELDS, f"configuration field {key!r}")
    every_provider = frozenset().union(*_PROVIDER_FIELDS.values())
    for source in config.get("sources") or ():
        name = source.get("name")
        own = _PROVIDER_FIELDS.get(source.get("provider"))
        if own is None:
            continue  # An unknown provider has its own error when the source is listed.
        for key in source:
            if key in _SOURCE_FIELDS or key in own:
                continue
            if key in every_provider:
                raise ClonerError(f"Field {key!r} is not used by provider {source['provider']} (source {name!r})")
            raise _unknown_field(key, _SOURCE_FIELDS | own, f"field {key!r} in source {name!r}")
        entries = source.get("repositories") if source.get("provider") == "git" else None
        for entry in entries if isinstance(entries, list) else ():
            for key in entry if isinstance(entry, dict) else ():
                if key not in _REPOSITORY_FIELDS:
                    raise _unknown_field(key, _REPOSITORY_FIELDS,
                                         f"field {key!r} in repository {entry.get('name')!r} of source {name!r}")
