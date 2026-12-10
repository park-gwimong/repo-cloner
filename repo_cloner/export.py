"""Writing a TUI selection as a batch file that holds no secrets."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .base import ClonerError, Repository
from .logins import _LOGIN_KEYS


def _portable_path(path: Path, base: Path) -> str:
    """Prefer a path that also works on other PCs: relative, then ~/, then absolute."""
    path = Path(os.path.abspath(path))
    try:
        relative = path.relative_to(base)
        return "./" + relative.as_posix() if relative.parts else "."
    except ValueError:
        pass
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def _literal_pattern(name: str) -> str:
    """Escape glob characters so an include pattern matches one exact name."""
    return re.sub(r"([*?\[])", r"[\1]", name)


@dataclass(frozen=True)
class BatchExport:
    """A TUI selection that can be written as a batch file without secrets."""
    destination: Path
    protocol: str
    credentials: Path | None
    sources: tuple[dict, ...]             # only the selected repositories
    whole_sources: tuple[dict, ...] = ()  # every repository in the same projects/accounts

    def document(self, batch_path: Path, whole: bool = False) -> dict:
        base = Path(os.path.abspath(batch_path)).parent
        document = {}
        if self.credentials is not None:
            document["credentials"] = _portable_path(self.credentials, base)
        document["destination"] = _portable_path(self.destination, base)
        document["protocol"] = self.protocol
        chosen = self.whole_sources if whole else self.sources
        document["sources"] = [dict(source) for source in chosen]
        return document


_EXPORT_OMIT = frozenset({
    "name", "provider", "credentials", "projects", "include", "exclude", "repositories",
}) | _LOGIN_KEYS


def batch_export(root: Path, protocol: str, credentials: Path | None,
                 expanded: list, tasks: list, origins: list[int]) -> BatchExport:
    """Describe the selection as batch sources that reproduce the same paths.

    ``sources`` pins the selected repositories; ``whole_sources`` keeps the same
    projects/accounts without a repository list, so later repositories are included.
    """
    groups: dict[int, list[Repository]] = {}
    for (repo, _parent, _label), origin in zip(tasks, origins, strict=True):
        groups.setdefault(origin, []).append(repo)
    sources = []
    whole_sources = []
    names = set()
    uses_api = False
    for origin, repos in groups.items():
        source, parts = expanded[origin]
        if len(parts) != 1:
            raise ClonerError(f"{'/'.join(parts)} cannot be saved as one batch source")
        name = parts[0]
        if name.casefold() in names:
            raise ClonerError(f"Two selected sources use the folder {name!r}; batch source names must be unique")
        names.add(name.casefold())
        provider = source["provider"]
        entry = {"name": name, "provider": provider}
        entry.update((key, value) for key, value in source.items() if key not in _EXPORT_OMIT)
        whole = dict(entry)
        if provider == "git":
            entry["repositories"] = [{"name": repo.name, "url": repo.url} for repo in repos]
            # Direct URLs have no project to list, so "whole" keeps every URL entered.
            whole["repositories"] = [dict(item) for item in source["repositories"]]
        else:
            uses_api = True
            entry["include"] = [_literal_pattern(repo.name) for repo in repos]
        sources.append(entry)
        whole_sources.append(whole)
    return BatchExport(Path(os.path.abspath(root)), protocol,
                       Path(os.path.abspath(credentials)) if uses_api and credentials else None,
                       tuple(sources), tuple(whole_sources))


def write_batch(path: Path, export: BatchExport, whole: bool = False) -> Path:
    """Write the batch file atomically so an existing file is never half-written."""
    path = Path(os.path.abspath(Path(path).expanduser()))
    text = json.dumps(export.document(path, whole), indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return path
