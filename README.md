# Project Repo Cloner

[![Tests](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml/badge.svg)](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/park-gwimong/repo-cloner)](https://github.com/park-gwimong/repo-cloner/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**English** · [한국어](README.ko.md)

`repo-cloner` clones every repository of a GitHub account or organization, a GitLab group, a Bitbucket project or a list of Git URLs, and keeps those clones up to date without putting local work at risk.

- **No destructive options.** It never runs `reset`, `clean`, `stash` or `rebase`, and there is no force flag. An existing clone is only fast-forwarded, and only when that is safe. Everything else is skipped with a reason.
- **The same repositories on every PC.** Pick repositories once in the TUI, save the selection as a batch file that contains no tokens, and run that file on your other machines.
- **Know what exists only on this PC before you leave it.** `--status` lists unpushed commits, stashes, local changes and repositories that are not in the configuration.

It needs Python 3.10 or later and Git. There are no third-party runtime dependencies.

![The TUI: choosing a provider, selecting repositories, reviewing the targets and running](https://raw.githubusercontent.com/park-gwimong/repo-cloner/main/docs/assets/demo.gif)

*The screens above are drawn by the TUI code itself, with sample repositories.*

The command-line interface and its messages are in English. The detailed guides under [docs/](docs/) are written in Korean for now.

## Contents

- [Features](#features)
- [Install](#install)
- [Quick start](#quick-start)
- [Modes](#modes)
- [The same repositories on another PC](#the-same-repositories-on-another-pc)
- [Batch mode](#batch-mode)
- [Authentication](#authentication)
- [Options](#options)
- [Safe updates and exit codes](#safe-updates-and-exit-codes)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

## Features

- **Providers**: GitHub personal accounts and organizations (including GitHub Enterprise), GitLab groups (batch and `-i`), Bitbucket Cloud, Bitbucket Server / Data Center, and plain Git URLs.
- **Keyboard TUI**: choose a workspace, then projects, then repositories, and edit the destination path on screen.
- **Batch mode for scheduled runs**: no prompts, a stalled SSH or HTTPS connection is ended instead of hanging, only one run per destination at a time, and configuration fields the tool does not know are rejected with a suggestion.
- **Filters**: include and exclude name patterns, skip archived repositories and forks (GitHub, GitLab), and widen a GitHub personal account to collaborator and organization repositories (`affiliation`).
- **Optional behavior**: parallel jobs (`jobs`), all remote branches and new tags (`fetchAll`), submodules, a separate destination per source, and updating clones that only contain untracked files (`allowUntracked`).
- **Tokens stay where they already are**: a token can be read from the GitHub CLI or from Git's credential helpers instead of a JSON file (`tokenFrom`).
- **`--status`** compares the configuration with local folders. Use `--offline` to check local work without network access or credentials, `--fetch` to compare against the latest remote commits, and `--json` to write a report for other tools.
- **`--dry-run`**: shows the targets and paths, and for existing clones the reason each one would be skipped, without changing anything.

It works on ordinary working trees. It is not a mirror or backup tool: it does not keep every ref, and it does not back up uncommitted changes.

## Install

| Requirement | |
| --- | --- |
| Python | 3.10 or later |
| Git | on `PATH` for real clone and update runs |
| Terminal for the TUI | ANSI support, at least 61 columns × 12 rows, directly attached standard input and output |
| Network | HTTPS for the provider APIs, and SSH or HTTPS for the repositories |

The project is not published on PyPI yet. Run it from a checkout, or install it from a Git tag.

```bash
# Run from source
git clone https://github.com/park-gwimong/repo-cloner.git
cd repo-cloner
python repo_cloner.py --help

# Or install the command from the checkout
python -m pip install .
repo-cloner --help
```

To install the same version on several machines without cloning, use [pipx](https://pipx.pypa.io/) with a release tag:

```bash
pipx install "git+https://github.com/park-gwimong/repo-cloner.git@v0.9.0"
repo-cloner --version
```

Without a tag, each machine gets whatever `main` was when it was installed. The installed command reads `repositories.json` from the current folder unless `--config` says otherwise. On macOS and Linux, use `python3` where `python` is not available.

## Quick start

Copy `examples/credentials.json` to `repositories.json` and fill in your values.

```json
{
  "username": "you@example.com",
  "token": "YOUR_TOKEN"
}
```

```bash
cp examples/credentials.json repositories.json   # PowerShell: Copy-Item examples/credentials.json repositories.json
python repo_cloner.py --dry-run                  # set up, list and preview without running Git
python repo_cloner.py                            # choose repositories, then clone or update them
```

`repositories.json` holds **only `username` and `token`** (or [`tokenFrom`](#keeping-the-token-out-of-files) in place of the token). The destination, provider, workspace, projects and repositories are chosen in the TUI each time and are not written to this file. To repeat a selection, [save it as a batch file](#the-same-repositories-on-another-pc). The file is ignored by Git, and its values are never shown on screen. If you only use plain Git URLs, `{}` is enough.

## Modes

| Mode | Command | Configuration file | Selection and confirmation | Use it for |
| --- | --- | --- | --- | --- |
| TUI (default) | `python repo_cloner.py` | credentials only (`repositories.json`) | on screen; the final Enter runs | browsing and running by hand |
| Batch | `python repo_cloner.py --batch --config batch.json` | full configuration | none | repeated runs, scheduled jobs, CI |
| Numbered menus | `python repo_cloner.py -i --config batch.json` | full configuration | type numbers, then `y`; Enter cancels | plain consoles |
| Status | `python repo_cloner.py --status --config batch.json` | full configuration | none; read-only without `--fetch` | checking a PC against the configuration |

The TUI, batch and numbered-menu modes accept `--dry-run`. The four modes cannot be combined. GitLab has no TUI screen; use batch or `-i` for it.

More on the TUI (screens, keys, GitHub personal accounts): [TUI guide](docs/TUI.md).

## The same repositories on another PC

1. On the first PC, select repositories in the TUI and choose `Save batch file` after the review screen. You can save only the repositories you selected, or every repository of the selected projects and accounts so that repositories created later are included automatically.
2. The saved file records the selection and a reference such as `"credentials": "./repositories.json"` instead of the token.
3. On each other PC, create a credentials file with the same name and copy the batch file, or share it through a dotfiles repository.
4. Run it.

```bash
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
```

Before you leave a PC, and after you set up a new one, compare it with the configuration. `--status` changes nothing.

```text
$ python repo_cloner.py --status --config batch.json
OK       acme/api-gateway | up to date | /home/me/Git/acme/api-gateway
BEHIND   acme/web-frontend | 3 commit(s) behind; batch will fast-forward | /home/me/Git/acme/web-frontend
AHEAD    acme/billing-service | 2 local commit(s) not pushed | /home/me/Git/acme/billing-service
WARN     acme/mobile-app | up to date; 1 stash entry exists only on this PC | /home/me/Git/acme/mobile-app
MISSING  acme/docs | not cloned yet; batch will clone it | /home/me/Git/acme/docs
EXTRA    acme/old-prototype | Git repository not in this configuration | /home/me/Git/acme/old-prototype
Summary: ok=1 behind=1 ahead=1 diverged=0 missing=1 skip=0 warn=1 partial=0 extra=1 error=0 listing_failed=0
Needs attention: see entries other than OK.
```

| State | Meaning |
| --- | --- |
| `OK` | up to date, as of the last fetch |
| `BEHIND` | behind the remote; a batch run fast-forwards it |
| `AHEAD` | **local commits that were never pushed**, on the current or another local branch; push them before you leave this PC |
| `DIVERGED` | local and remote history differ; batch skips it |
| `MISSING` | not cloned yet; batch clones it |
| `SKIP` | local changes, a different remote URL, a detached HEAD and so on; the same reasons batch skips a clone |
| `WARN` | work that exists only on this PC or needs attention: a stash, uncommitted changes in a linked worktree, uninitialized submodules, Git LFS without `git-lfs` |
| `EXTRA` | a Git repository that is not in the configuration, or a top-level folder that no source uses |
| `PARTIAL` | a `.clone-*` folder left by a failed clone |
| `ERROR` | a Git check failed |

`--status` does not fetch, so it compares against what the last fetch saw. Add `--fetch` to fetch each clone's upstream first (working trees and local branches stay as they are), and `--json` to write the report as a single JSON document on standard output. The exit code is 0 when everything is `OK` and every listing succeeded, otherwise 1.

`--status --offline` scans the source folders without listing remote repositories or reading credentials. It reports local work and compares against the last fetch. It skips `MISSING`, `EXTRA` and remote URL checks.

Details: [reproducing a setup and using it from dotfiles](docs/MULTI_PC.md), [status guide](docs/STATUS.md).

## Batch mode

Batch mode clones or updates the repositories named in a JSON file, in order, **without asking anything**. This example needs no API:

```json
{
  "destination": "./clones",
  "sources": [
    {
      "name": "personal",
      "provider": "git",
      "repositories": [
        {"name": "repo-cloner", "url": "https://github.com/park-gwimong/repo-cloner.git"}
      ]
    }
  ]
}
```

```bash
python repo_cloner.py --batch --config batch.json --dry-run   # preview
python repo_cloner.py --batch --config batch.json             # run
```

The result is `clones/personal/repo-cloner`. `--batch` does not change the default file name, so pass `--config`.

**Where repositories go**

| Mode | Path |
| --- | --- |
| TUI | `<destination>/<project display name, account or organization>/<repository>` |
| Batch and `-i` (default `"layout": "source"`) | `<destination>/<source.name>/<repository>`; a Bitbucket `projects` list adds `<PROJECT_KEY>/` |
| Batch and `-i` with `"layout": "project"` | the same paths as the TUI |
| A source with its own `"destination"` | `<source.destination>/<repository>` |

A relative `destination` in JSON is resolved from the configuration file's folder; `--destination` on the command line is resolved from the current folder. Changing a path never moves existing folders.

**Unattended runs.** When standard input is not a terminal (cron, Task Scheduler, CI), Git and SSH fail instead of waiting for input, and a connection that stops responding for about a minute is ended. Authentication itself is still yours to prepare: SSH keys or Git Credential Manager, and known host keys. Runs on the same destination do not overlap; the later one ends with a lock error. The lock file `.repo-cloner.lock` stays in the destination after a run and does not block the next one.

Everything else (provider examples, filters, `jobs`, logs, scheduling): [batch guide](docs/BATCH.md), [configuration reference](docs/CONFIGURATION.md), [examples](examples/README.md).

## Authentication

Listing repositories through a provider API and cloning with Git are **authenticated separately**.

- **API token**, from the credentials file:
  - **Bitbucket Cloud, account API token** (starts with `ATATT`): set `username` to the account email and `token` to the token. They are sent as Basic authentication. The token needs the `read:repository:bitbucket` scope, and `read:workspace:bitbucket` for the TUI's workspace list.
  - **Bitbucket Cloud, workspace, project or repository access token** (starts with `ATCTT`): set `token` only. It is sent as a Bearer token, and adding an email makes the API answer `API HTTP 401`. Use it in batch mode with the workspace written in the configuration.
  - **GitHub, GitLab, Bitbucket Server / Data Center**: `token` is sent as a Bearer token. `username` is not sent.
  - **Plain Git URLs**: no API token is used.
- **Git**: your own SSH keys or Git Credential Manager. The tool never puts a password or token into a Git URL.

A batch file can point at a credentials file with `"credentials": "./repositories.json"`, so the batch file itself contains no token, or read the credentials from standard input with `"credentials": "-"`. Environment variables and `.env` files are not used for API authentication. API requests use HTTPS only and do not follow redirects.

### Keeping the token out of files

Instead of `token`, a credentials file or a source can say where the token is already kept (since 0.9.0):

```json
{"tokenFrom": "gh"}
```

| `tokenFrom` | The token is read from | Use it for |
| --- | --- | --- |
| `"gh"` | the GitHub CLI, as `gh auth token` | GitHub sources, after `gh auth login` |
| `"git-credential"` | Git's credential helpers (Windows Credential Manager, macOS Keychain, libsecret and others), as `git credential fill` | any provider whose login Git already stores, or one you store yourself |

The login is looked up only for the service being listed: `github.com`, the host of your GitLab or Bitbucket Server, or `api.bitbucket.org` for Bitbucket Cloud. A configuration cannot name another host, so a batch file you were given cannot send a stored login somewhere else. The lookup runs with Git's prompts switched off and a 60-second limit; when nothing is stored the run stops and says for which host. Such a file holds no secret and can be committed, for example to dotfiles. [Details and storing a Bitbucket Cloud token](docs/CONFIGURATION.md#토큰을-파일에-두지-않기-tokenfrom).

## Options

| Option | Effect |
| --- | --- |
| no option, `--tui` | TUI setup and selection |
| `--config PATH` | the credentials JSON for the TUI; the full configuration for `--batch`, `-i` and `--status`. Default `repositories.json` |
| `--destination PATH` | the initial destination in the TUI (editable on screen); in `--batch`, `-i` and `--status` it replaces the top-level `destination` of the configuration (a source's own `destination` is kept). Relative paths use the current folder |
| `--dry-run` | list targets only. Creates no folders and changes no repository; existing clones are read locally to show why they would be skipped |
| `--batch` | run a full configuration without menus or confirmation |
| `--interactive`, `-i` | run a full configuration with numbered menus |
| `--status` | compare a full configuration with the local folders. Read-only, no fetch |
| `--offline` | scan local repositories without network access or credentials. Requires `--status` and conflicts with `--fetch` |
| `--fetch` | with `--status`: fetch each clone's upstream first. Working trees are not changed |
| `--json` | with `--status`: write the report as JSON on standard output |
| `--version` | print the installed version |
| `--help` | help |

Choose one of `--tui`, `--batch`, `-i` and `--status`. The options `--offline`, `--fetch` and `--json` require `--status`. Combining `--status` with `--dry-run` is a usage error (exit code 2). Status checks already leave working trees alone, and `--dry-run` would not prevent a requested fetch. The TUI accepts only a credentials file. Run a full configuration with `sources` using `--batch`, `-i` or `--status`.

## Safe updates and exit codes

A path that does not exist is cloned. In an existing clone, batch fast-forwards the current branch to its upstream only when all of the following conditions hold.

- The remote URL exactly matches the one the provider reports.
- There are no local modifications or untracked files, and no Git operation is in progress.
- The current branch has a single, unambiguous upstream.

Local commits are kept. Submodules are updated only with `"submodules": true`. If the only changes are untracked files, set `"allowUntracked": true` to update the current branch without overwriting them. `UPDATE?` in a preview marks a candidate whose remote is checked during the run.

With `"fetchAll": true`, batch also fetches other remote branches and new tags. It fast-forwards local branches that are behind their upstream on that remote and aren't checked out in any worktree. This can happen even when local changes cause batch to skip the current branch. `--status --fetch` reports branches that are behind and leaves all local branches in place.

A run ends with the counts `cloned`, `updated`, `unchanged`, `skipped`, `planned` and `failed`, and lists every skipped or failed repository again with its reason. A failure does not stop the remaining repositories, and completed work is not rolled back when a run is interrupted. A failed clone can leave a `.clone-<random>` folder; check the printed path before you run again.

| Exit code | Meaning |
| --- | --- |
| `0` | finished without failures (skipped repositories do not count as failures); for `--status`, everything is in sync |
| `1` | a configuration error, missing Git, or a listing or repository failure; for `--status`, something needs attention |
| `2` | an invalid option or a combination that is not allowed |
| `130` | interrupted from the keyboard |

The exact rules are in the [safety policy](docs/SAFETY.md).

## Documentation

The guides are in Korean.

| Document | Contents |
| --- | --- |
| [TUI guide](docs/TUI.md) | screens, keys, GitHub personal accounts, Bitbucket workspaces |
| [Reproducing a setup](docs/MULTI_PC.md) | saving a batch file, using it on other PCs and from dotfiles |
| [Status guide](docs/STATUS.md) | every `--status` state, `--offline`, `--fetch`, `--json`, `EXTRA` details |
| [Batch guide](docs/BATCH.md) | full configuration runs, paths, filters, logs, scheduling, exit codes |
| [Configuration reference](docs/CONFIGURATION.md) | every field, per provider |
| [Safety policy](docs/SAFETY.md) | what is checked before a clone is updated |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | API, network, Git and TUI errors |
| [Architecture](docs/ARCHITECTURE.md) | the modules and the execution flow |
| [Examples](examples/README.md) | JSON files to copy, per provider |
| [Changelog](CHANGELOG.md) | changes and compatibility notes per version |

## Contributing

```bash
python -m unittest discover -s tests -v
```

Run it from the repository root. The tests need Git on `PATH` and no real API token: provider APIs and key input are mocked, and Git behavior is checked against temporary local repositories. GitHub Actions runs them on Windows, Linux and macOS with Python 3.10, 3.13 and 3.14.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and the release steps, and use the [issue forms](https://github.com/park-gwimong/repo-cloner/issues/new/choose) for bug reports and feature requests. Report security problems privately as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). This is not an official tool of Atlassian, GitHub or GitLab.
