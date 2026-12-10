# Contributing

**English** · [한국어](CONTRIBUTING.ko.md)

Bug reports, documentation fixes, tests and feature changes are welcome. Please check the existing issues first. Issues and pull requests can be written in English or Korean.

Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report security problems privately as described in [SECURITY.md](SECURITY.md), not in a public issue.

## Development setup

You need Python 3.10 or later and Git. Run everything from the repository root.

```bash
python -m venv .venv
# PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e .
python -m pip install ruff
python -m unittest discover -s tests -v
ruff check .
repo-cloner --help
```

There are no third-party runtime dependencies, and the tests use `unittest`. Provider APIs and key input are mocked, and Git behavior is checked against temporary local repositories. Never use a real service token or a personal account in a test.

## Making a change

1. Describe the problem and how to reproduce it in the issue or the pull request.
2. Keep the change to one purpose, and verify the behavior it touches.
3. When an option, a configuration field, a destination path or an exit code changes, update both READMEs (`README.md` and `README.ko.md`), the matching document under `docs/`, and the examples.
4. Record changes that affect users under `Unreleased` in CHANGELOG.md.
5. Open the pull request with the test results and any known limits.

```bash
# Example: only the TUI changed
python -m unittest discover -s tests -p "test_tui*.py" -v
# Before submitting
python -m unittest discover -s tests -v
ruff check .
git diff --check
```

If a TUI screen changed, regenerate the picture in the README: `python -m pip install pillow`, then `python .github/scripts/render_demo.py docs/assets/demo.gif`.
If you changed documentation only, check the relative links, the JSON examples and the dry-run commands of any example you copied.
CI runs the linter, and the full tests, the package install and the command help on Windows, Linux and macOS with Python 3.10, 3.13 and 3.14. A pull request can be merged when the `passed` check is green.

### Documentation languages

`README.md` (English) and `README.ko.md` (Korean) are kept in step. The guides under `docs/`, `examples/README.md` and CHANGELOG.md are in Korean. Command output and messages in the code are in English.

## Code and data protection

Keep Python 3.10 syntax and the behavior of both Windows and POSIX terminals. A change to Git behavior must be verified to keep local modifications and commits.
Automatic `reset`, `clean`, `stash` or `rebase`, and putting an API token into a URL, go against the current protection policy. The conditions are in the [safety policy](docs/SAFETY.md).

Do not commit `repositories.json`, `batch.json`, `.env`, private keys or tokens. Use obviously fake values in examples and tests, and remove authorization headers and secrets from error reports.

## Pull request description

Write what the problem was, what the behavior is after the change, and which tests you ran. For a TUI change, attach an example screen without secrets when you can.
State compatibility changes and new token scope requirements, and link related issues.

## Releasing

The version lives in one place: `__version__` in `repo_cloner/_version.py`. pyproject.toml reads it.

1. Raise `__version__` and move the `Unreleased` entries in CHANGELOG.md under `## [x.y.z] - YYYY-MM-DD`.
2. Merge to main, then tag that commit and push the tag.

```bash
git tag -a v0.9.0 -m "v0.9.0"
git push origin v0.9.0
```

Pushing the tag runs two workflows: `tests` checks that the tag equals `__version__`, and `release` creates the GitHub Release with that version's CHANGELOG section as its notes. Users install a tag with the pipx command in the README, so update the tag shown there.

### Publishing to PyPI (optional)

The PyPI package name is `project-repo-cloner` (`repo-cloner` is taken by another project). The command name stays `repo-cloner`.
The `publish` workflow only runs by hand, so nothing is uploaded before these steps.

1. On PyPI, register this repository as a trusted publisher (workflow `publish.yml`, environment `pypi`). If the project does not exist yet, register it as a pending publisher.
2. In the GitHub repository settings, create the environment `pypi` (add required reviewers if you want).
3. After pushing the tag, run `publish` under Actions and enter the tag (for example `v0.9.0`). It checks the tag against `__version__`, runs the tests, builds, runs `twine check` and uploads.

Local check: `python -m pip install build twine && python -m build && python -m twine check dist/*`

[README](README.md) · [Architecture](docs/ARCHITECTURE.md) · [MIT License](LICENSE)
