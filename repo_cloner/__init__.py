"""Clone and safely update repositories from GitHub, GitLab, Bitbucket and plain Git URLs.

The command line is in repo_cloner.core, the full-screen setup in repo_cloner.tui and the
execution dashboard in repo_cloner.progress.
"""

from ._version import __version__

__all__ = ["__version__", "main"]


def main() -> int:
    """Entry point of the repo-cloner command."""
    from .core import main as run

    return run()
