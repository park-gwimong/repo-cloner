# Project Repo Cloner

[![Tests](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml/badge.svg)](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/park-gwimong/repo-cloner)](https://github.com/park-gwimong/repo-cloner/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[English](README.md) · **한국어**

`repo-cloner`는 GitHub 개인 계정·조직, GitLab 그룹, Bitbucket 프로젝트, 직접 지정한 Git URL의 저장소를 일괄 clone하고, 로컬 작업을 위험하게 하지 않으면서 최신 상태로 갱신하는 터미널 도구입니다.

- **파괴적인 옵션이 아예 없습니다.** `reset`·`clean`·`stash`·`rebase`를 실행하지 않고 강제 옵션도 없습니다. 기존 clone은 안전할 때만 fast-forward하고, 그렇지 않으면 사유와 함께 건너뜁니다.
- **모든 PC에서 같은 저장소 구성.** TUI에서 한 번 고른 선택을 토큰 없는 batch 파일로 저장해 다른 PC에서 그대로 실행합니다.
- **PC를 떠나기 전에 이 PC에만 있는 작업을 알려 줍니다.** `--status`가 push 안 한 커밋, stash, 로컬 변경, 설정에 없는 저장소를 나열합니다.

Python 3.10 이상과 Git만 있으면 됩니다. 런타임 외부 라이브러리는 없습니다.

![TUI 화면: 서비스 선택, 저장소 선택, 대상 확인, 실행](https://raw.githubusercontent.com/park-gwimong/repo-cloner/main/docs/assets/demo.gif)

*위 화면은 실제 TUI 코드가 샘플 저장소로 그린 것입니다.*

명령과 출력 메시지는 영어이고, [docs/](docs/)의 상세 가이드는 한국어입니다.

## 목차

- [주요 기능](#주요-기능)
- [설치](#설치)
- [빠른 시작](#빠른-시작)
- [실행 모드](#실행-모드)
- [다른 PC에서 같은 구성 만들기](#다른-pc에서-같은-구성-만들기)
- [Batch 모드](#batch-모드)
- [인증](#인증)
- [실행 옵션](#실행-옵션)
- [안전한 갱신과 종료 코드](#안전한-갱신과-종료-코드)
- [문서 안내](#문서-안내)
- [개발과 기여](#개발과-기여)
- [라이선스](#라이선스)

## 주요 기능

- **지원 서비스**: GitHub 개인 계정·Organization(GitHub Enterprise 포함), GitLab 그룹(batch·`-i`), Bitbucket Cloud, Bitbucket Server / Data Center, 직접 Git URL
- **키보드 TUI**: workspace → 프로젝트 → 저장소 선택, 저장 경로 편집
- **예약 실행에 맞춘 batch**: 입력 대기 없음, 응답이 끊긴 SSH·HTTPS 연결 종료, 저장 경로별 실행 잠금, 문서에 없는 설정 필드 거절(비슷한 이름 제안)
- **필터**: include/exclude 이름 패턴, archived·fork 제외(GitHub·GitLab), GitHub 개인 계정의 협업·조직 저장소 포함(`affiliation`)
- **선택 기능**: 동시 처리(`jobs`), 모든 원격 브랜치·새 태그 정보 받기(`fetchAll`), 서브모듈, source별 저장 경로, untracked 파일만 있는 clone 갱신(`allowUntracked`)
- **토큰은 이미 있는 곳에서**: JSON 파일 대신 GitHub CLI나 Git credential helper에서 토큰을 읽을 수 있습니다(`tokenFrom`).
- **`--status`**로 설정과 로컬 폴더를 비교합니다. `--offline`으로 네트워크와 인증 정보 없이 점검하고, `--fetch`로 원격의 최신 커밋까지 비교할 수 있습니다. `--json`으로 결과를 다른 도구에 전달합니다.
- **`--dry-run`**: 대상과 경로, 기존 clone을 건너뛸 사유를 아무것도 바꾸지 않고 표시

복제 단위는 일반 작업 트리입니다. 전체 refs를 보관하는 mirror·백업 도구가 아니며 커밋하지 않은 변경을 백업하지 않습니다.

## 설치

| 항목 | 요구 사항 |
| --- | --- |
| Python | 3.10 이상 |
| Git | 실제 clone/update 시 PATH에 설치 필요 |
| TUI 터미널 | ANSI 지원, 최소 61열 × 12행, 직접 연결된 표준 입력·출력 |
| 네트워크 | API 조회용 HTTPS와 저장소 URL에 맞는 SSH/HTTPS 연결 |

PyPI에는 아직 배포하지 않았습니다. 소스 체크아웃에서 실행하거나 Git 태그로 설치하세요.

```bash
# 소스에서 바로 실행
git clone https://github.com/park-gwimong/repo-cloner.git
cd repo-cloner
python repo_cloner.py --help

# 또는 체크아웃한 폴더에서 명령으로 설치
python -m pip install .
repo-cloner --help
```

PC마다 저장소를 clone하지 않고 같은 버전을 설치하려면 [pipx](https://pipx.pypa.io/)에 릴리스 태그를 지정합니다.

```bash
pipx install "git+https://github.com/park-gwimong/repo-cloner.git@v0.8.0"
repo-cloner --version
# 새 버전으로 바꿀 때: 원하는 태그로 다시 설치
pipx install --force "git+https://github.com/park-gwimong/repo-cloner.git@vX.Y.Z"
```

태그 없이 설치하면 설치한 시점의 main을 사용하므로 PC마다 버전이 달라질 수 있습니다.
설치한 명령은 현재 폴더의 `repositories.json`을 기본값으로 읽으므로 설정 파일이 있는 폴더에서 실행하거나 `--config`로 경로를 지정하세요.
pipx가 없으면 `python -m pip install --user pipx` 후 `python -m pipx ensurepath`를 실행하고 터미널을 다시 여세요. macOS/Linux에서는 환경에 따라 `python` 대신 `python3`를 사용합니다.

## 빠른 시작

`examples/credentials.json`을 `repositories.json`으로 복사하고 인증 정보를 입력하세요.

```json
{
  "username": "you@example.com",
  "token": "YOUR_TOKEN"
}
```

```bash
cp examples/credentials.json repositories.json   # PowerShell: Copy-Item examples/credentials.json repositories.json
python repo_cloner.py --dry-run                  # Git 실행 없이 설정·조회·미리 보기
python repo_cloner.py                            # 저장소를 고른 뒤 clone 또는 갱신
```

`repositories.json`에는 **username과 token만**(또는 token 대신 [`tokenFrom`](#토큰을-파일에-두지-않기)) 저장합니다. 저장 경로, provider, workspace, 프로젝트, 저장소 목록은 실행할 때마다 TUI에서 정하며 이 파일에 기록하지 않습니다.
같은 선택을 반복하려면 [batch 파일로 저장](#다른-pc에서-같은-구성-만들기)합니다. 이 파일은 Git 제외 대상이고 인증 값은 화면에 표시하지 않습니다.
직접 Git URL만 사용하면 `{}`로 작성해도 됩니다. 예제 원본에는 실제 인증 값을 넣지 마세요.

## 실행 모드

| 모드 | 명령 | 설정 파일 | 선택과 확인 | 권장 상황 |
| --- | --- | --- | --- | --- |
| TUI (기본) | `python repo_cloner.py` | 인증 전용 `repositories.json` | 화면에서 선택, 마지막 Enter로 실행 | 목록을 탐색하며 수동 실행 |
| Batch | `python repo_cloner.py --batch --config batch.json` | 전체 설정 | 없음 | 같은 대상 반복 실행, 예약 작업, CI |
| 번호 입력 | `python repo_cloner.py -i --config batch.json` | 전체 설정 | 번호 선택 후 `y`로 실행, Enter는 취소 | 단순 콘솔에서 선택 실행 |
| 상태 점검 | `python repo_cloner.py --status --config batch.json` | 전체 설정 | 없음 (`--fetch` 없이는 읽기 전용) | 이 PC가 설정과 맞는지, push 안 한 작업이 있는지 확인 |

TUI·batch·번호 입력은 `--dry-run`을 지원합니다. 네 모드는 동시에 지정할 수 없습니다. GitLab은 TUI 선택 화면이 없으므로 batch나 `-i`를 사용하세요.

화면 흐름, 키, GitHub 개인 계정 사용법은 [TUI 가이드](docs/TUI.md)를 보세요.

## 다른 PC에서 같은 구성 만들기

1. 첫 PC에서 TUI로 저장소를 선택하고 확인 화면 다음의 `Save batch file`을 고릅니다. 지금 고른 저장소만 저장하거나, 고른 프로젝트·계정의 저장소 전체를 대상으로 저장해 나중에 생긴 저장소도 자동으로 포함할 수 있습니다.
2. 저장된 파일에는 선택 내용과, 토큰 대신 `"credentials": "./repositories.json"` 같은 인증 파일 경로가 기록됩니다.
3. 다른 PC에는 같은 이름의 인증 파일을 각자 만들고, batch 파일을 복사하거나 dotfiles 저장소로 공유합니다.
4. 실행합니다.

```bash
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
```

PC를 떠나기 전과 새 PC를 준비한 뒤에는 설정과 비교해 보세요. `--status`는 아무것도 바꾸지 않습니다.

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

| 상태 | 의미 |
| --- | --- |
| `OK` | 최신 상태 (마지막 fetch 기준) |
| `BEHIND` | 원격보다 뒤처짐. batch가 fast-forward |
| `AHEAD` | **push하지 않은 로컬 커밋** 있음(현재 브랜치 또는 다른 로컬 브랜치). PC를 옮기기 전에 push 필요 |
| `DIVERGED` | 로컬과 원격이 갈라짐. batch는 건너뜀 |
| `MISSING` | 아직 clone하지 않음. batch가 clone |
| `SKIP` | 로컬 변경·URL 불일치·detached HEAD 등. batch가 건너뛰는 사유와 같음 |
| `WARN` | 이 PC에만 있거나 확인이 필요한 것: stash, linked worktree의 커밋하지 않은 변경, 서브모듈 미초기화, git-lfs 미설치 |
| `EXTRA` | 설정에 없는 Git 저장소, 또는 저장 경로 최상위에 있는데 어떤 source도 쓰지 않는 폴더 |
| `PARTIAL` | 실패한 clone이 남긴 `.clone-*` 임시 폴더 |
| `ERROR` | Git 검사 실패 |

`--status`는 fetch하지 않으므로 마지막 fetch 기준으로 비교합니다. `--fetch`를 더하면 각 clone의 upstream을 먼저 fetch하고(작업 트리와 로컬 브랜치는 그대로), `--json`은 결과를 JSON 문서 하나로 표준 출력에 씁니다.
모든 항목이 `OK`이고 조회 실패가 없으면 종료 코드 0, 그 외에는 1입니다.

`--status --offline`은 원격 목록을 조회하거나 인증 정보를 읽지 않고 source 폴더의 저장소를 점검합니다. 로컬 작업과 마지막 fetch 기준의 차이를 표시하며 `MISSING`·`EXTRA`와 원격 URL 불일치는 확인하지 않습니다.

자세한 내용: [여러 PC에서 같은 구성 만들기와 dotfiles 연동](docs/MULTI_PC.md), [상태 점검 가이드](docs/STATUS.md).

## Batch 모드

batch는 JSON에 지정한 저장소를 **확인 입력 없이 순서대로 clone/update**합니다. 아래는 API가 필요 없는 예제입니다.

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
python repo_cloner.py --batch --config batch.json --dry-run   # 미리 보기
python repo_cloner.py --batch --config batch.json             # 실행
```

결과는 `clones/personal/repo-cloner`입니다. `--batch`만 지정해도 기본 파일명이 바뀌지 않으므로 `--config`를 명시하세요.

**저장 경로**

| 모드 | 경로 |
| --- | --- |
| TUI | `<destination>/<프로젝트 표시 이름, 계정명 또는 조직명>/<저장소>` |
| batch·`-i` (기본 `"layout": "source"`) | `<destination>/<source.name>/<저장소>`. Bitbucket `projects` 목록은 `<프로젝트 키>/`가 더해짐 |
| batch·`-i` + `"layout": "project"` | TUI와 같은 경로 |
| source에 `"destination"` 지정 | `<source.destination>/<저장소>` |

JSON의 상대 `destination`은 설정 파일 위치 기준이고, CLI `--destination`의 상대 경로는 현재 폴더 기준입니다. 경로가 바뀌어도 기존 폴더를 옮기지 않습니다.

**터미널 없는 실행.** 표준 입력이 터미널이 아니면(cron, 작업 스케줄러, CI) Git·SSH가 입력을 기다리지 않고 실패하며, 응답이 약 1분간 끊긴 연결도 실패로 끝냅니다.
인증 자체를 대신하지는 않으므로 SSH 키·Git Credential Manager와 호스트 키를 미리 준비하세요.
같은 저장 경로에서 실행이 겹치면 나중 실행은 잠금 오류로 끝납니다. 잠금에 쓰는 `.repo-cloner.lock` 파일은 실행이 끝난 뒤에도 저장 경로에 남으며 다음 실행을 막지 않습니다.

provider별 예제, 필터, `jobs`, 로그, 예약 실행은 [Batch 가이드](docs/BATCH.md), [설정 레퍼런스](docs/CONFIGURATION.md), [예제 목록](examples/README.md)을 보세요.

## 인증

**목록 조회(API) 인증과 Git clone 인증은 별개입니다.**

- **API 토큰** (인증 파일):
  - **Bitbucket Cloud 계정 API 토큰**(`ATATT`로 시작): `username`에 토큰을 발급한 계정 이메일, `token`에 토큰을 넣습니다. 둘을 Basic 인증에 사용합니다. 저장소 조회용 `read:repository:bitbucket` scope가 필요하고, TUI의 워크스페이스 목록에는 `read:workspace:bitbucket`도 필요합니다.
  - **Bitbucket Cloud workspace·프로젝트·저장소 Access Token**(`ATCTT`로 시작): `username` 없이 `token`만 넣습니다. Bearer 인증으로 보내며, 이메일을 함께 넣으면 `API HTTP 401`로 실패합니다. workspace를 설정에 직접 적는 batch에서 사용하세요.
  - **GitHub, GitLab, Bitbucket Server / Data Center**: `token`을 Bearer 인증에 사용하며 `username`은 전송하지 않습니다.
  - **직접 Git URL**: API 토큰을 사용하지 않습니다.
- **Git**: 본인의 SSH 키 또는 Git Credential Manager를 사용합니다. Git URL에는 비밀번호나 토큰을 넣지 않습니다.

batch 파일은 `"credentials": "./repositories.json"`으로 인증 파일을 참조할 수 있어 batch 파일 자체에는 토큰을 넣지 않아도 됩니다. `"credentials": "-"`는 인증 JSON을 표준 입력에서 읽습니다.
`.env`·환경변수는 API 인증에 사용하지 않습니다. API 요청은 HTTPS만 쓰고 리다이렉트를 따르지 않습니다.

### 토큰을 파일에 두지 않기

인증 파일이나 source에 `token` 대신, 토큰이 이미 보관된 곳을 적을 수 있습니다(0.8.0 다음 버전부터).

```json
{"tokenFrom": "gh"}
```

| `tokenFrom` | 토큰을 읽는 곳 | 쓰임 |
| --- | --- | --- |
| `"gh"` | GitHub CLI (`gh auth token`) | GitHub source. `gh auth login`을 한 PC |
| `"git-credential"` | Git credential helper(Windows 자격 증명 관리자, macOS 키체인, libsecret 등, `git credential fill`) | Git이 이미 로그인 정보를 보관하고 있거나 직접 저장해 둔 모든 provider |

로그인 정보는 목록을 조회하는 서비스의 호스트로만 찾습니다. `github.com`, GitLab·Bitbucket Server의 호스트, Bitbucket Cloud는 `api.bitbucket.org`입니다.
설정에서 다른 호스트를 지정할 수 없으므로, 받은 batch 파일이 저장된 로그인 정보를 다른 곳으로 보내게 할 수 없습니다. 조회는 Git의 입력 요청을 끄고 60초 제한으로 실행하며, 저장된 값이 없으면 어느 호스트인지 알리고 멈춥니다.
이런 파일에는 비밀 값이 없으므로 dotfiles 등에 커밋해도 됩니다. [자세한 규칙과 Bitbucket Cloud 토큰 저장 방법](docs/CONFIGURATION.md#토큰을-파일에-두지-않기-tokenfrom)

## 실행 옵션

| 옵션 | 동작 |
| --- | --- |
| 옵션 없음 / `--tui` | TUI 설정 및 프로젝트·저장소 선택 |
| `--config PATH` | TUI는 인증 JSON, `--batch`·`-i`·`--status`는 전체 설정 파일의 경로. 기본값 `repositories.json` |
| `--destination PATH` | TUI는 저장 경로의 초기값(화면에서 변경 가능). `--batch`·`-i`·`--status`는 설정의 최상위 `destination` 대신 사용(source별 `destination`은 그대로). 상대 경로는 현재 폴더 기준 |
| `--dry-run` | 조회·대상 표시만 수행. 폴더를 만들거나 저장소를 바꾸지 않으며, 기존 저장소는 로컬 상태만 읽어 건너뛸 사유를 표시 |
| `--batch` | 전체 설정 파일로 확인 입력 없이 일괄 실행 |
| `--interactive`, `-i` | 전체 설정 파일로 번호 입력 모드 실행 |
| `--status` | 전체 설정과 로컬 폴더 비교. 읽기 전용, fetch 없음 |
| `--offline` | `--status`와 함께 사용. 네트워크와 인증 정보 없이 로컬 저장소 점검. `--fetch`와 함께 사용할 수 없음 |
| `--fetch` | `--status`와 함께 사용. 비교 전에 각 저장소의 upstream을 fetch (작업 트리는 그대로) |
| `--json` | `--status`와 함께 사용. 결과를 JSON으로 표준 출력에 기록 |
| `--version` | 설치된 버전 출력 |
| `--help` | 도움말 |

`--tui`, `--batch`, `-i`, `--status`는 함께 사용할 수 없고, `--offline`·`--fetch`·`--json`은 `--status` 없이 쓸 수 없습니다.
`--status`는 `--dry-run`과도 함께 쓸 수 없습니다(종료 코드 2). 원래 worktree를 바꾸지 않고, `--fetch`는 `--dry-run`과 상관없이 fetch하기 때문입니다.
TUI는 인증 전용 형식만 받습니다. `sources`가 있는 전체 설정 파일은 오류로 끝나므로 `--batch`, `-i`, `--status`로 실행하세요.

## 안전한 갱신과 종료 코드

없는 경로는 clone합니다. 기존 clone의 현재 브랜치는 아래 검사를 모두 통과할 때만 upstream으로 fast-forward합니다.

- 원격 URL이 서비스가 알려 준 주소와 정확히 같다.
- 로컬 수정, untracked 파일, 진행 중인 Git 작업이 없다.
- 현재 브랜치의 upstream이 하나로 분명하다.

로컬 커밋은 보존합니다. 서브모듈은 `"submodules": true`일 때만 갱신합니다. untracked 파일만 있는 경우에도 현재 브랜치를 갱신하려면 `"allowUntracked": true`로 설정하세요.
미리 보기의 `UPDATE?`는 갱신 후보라는 뜻이며 원격은 실제 실행에서 확인합니다.

`"fetchAll": true`이면 batch는 다른 원격 브랜치와 새 태그도 받고, 어느 worktree에도 체크아웃되지 않은 로컬 브랜치가 같은 원격의 upstream보다 뒤처졌으면 fast-forward합니다.
로컬 변경으로 현재 브랜치를 건너뛴 경우에도 적용합니다. `--status --fetch`는 뒤처진 브랜치를 알려 주고 로컬 브랜치는 그대로 둡니다.

실행이 끝나면 `cloned`, `updated`, `unchanged`, `skipped`, `planned`, `failed`를 집계하고, 건너뛰거나 실패한 저장소를 사유와 함께 다시 나열합니다.
실패한 저장소가 있어도 나머지를 계속 처리하며, 도중에 중단해도 이미 완료한 작업은 되돌리지 않습니다.
실패한 clone은 `.clone-<임의 값>` 임시 폴더를 남길 수 있으니 출력된 경로를 확인한 뒤 다시 실행하세요.

| 종료 코드 | 의미 |
| --- | --- |
| `0` | 실패 없이 종료(건너뛴 저장소는 실패가 아님). `--status`는 모두 일치 |
| `1` | 설정 오류, Git 없음, 조회 또는 저장소 처리 실패. `--status`는 확인할 항목 있음 |
| `2` | 잘못된 옵션이나 함께 쓸 수 없는 조합 |
| `130` | 키보드로 중단 |

정확한 조건은 [안전 정책](docs/SAFETY.md)에 있습니다.

## 문서 안내

| 문서 | 내용 |
| --- | --- |
| [TUI 가이드](docs/TUI.md) | 화면 흐름, 키, GitHub 개인 계정, Bitbucket 워크스페이스 |
| [여러 PC에서 같은 구성 만들기](docs/MULTI_PC.md) | batch 파일 저장, 다른 PC와 dotfiles에서 사용 |
| [상태 점검 가이드](docs/STATUS.md) | `--status`의 모든 상태, `--offline`, `--fetch`, `--json`, `EXTRA` 상세 |
| [Batch 가이드](docs/BATCH.md) | 전체 설정 실행, 경로, 필터, 로그·예약 실행, 종료 코드 |
| [설정 레퍼런스](docs/CONFIGURATION.md) | provider별 필드, 인증·경로 규칙 |
| [안전 정책](docs/SAFETY.md) | clone/update 보호 조건과 재실행의 한계 |
| [문제 해결](docs/TROUBLESHOOTING.md) | API 인증·네트워크·Git·TUI 오류 |
| [구조 설명](docs/ARCHITECTURE.md) | 모듈의 역할과 실행 흐름, 저장소 구조 |
| [예제 목록](examples/README.md) | 서비스별 복사해서 사용할 JSON |
| [변경 기록](CHANGELOG.md) | 버전별 변경과 호환성 |

## 개발과 기여

```bash
python -m unittest discover -s tests -v
```

저장소 루트에서 실행하세요. Git이 PATH에 있어야 하며 실제 API 토큰은 필요 없습니다. API와 키 입력은 mock으로, Git 동작은 임시 로컬 저장소로 검증합니다.
GitHub Actions는 Windows/Linux/macOS와 Python 3.10/3.13/3.14 조합으로 실행합니다.

개발 환경과 릴리스 절차는 [기여 안내](CONTRIBUTING.ko.md)를 보세요. 버그 보고와 기능 제안은 [이슈 양식](https://github.com/park-gwimong/repo-cloner/issues/new/choose)을 사용하고, 보안 문제는 [SECURITY.md](SECURITY.md)의 방법으로 비공개 신고해 주세요.

## 라이선스

[MIT](LICENSE). Atlassian, GitHub 또는 GitLab의 공식 도구가 아닙니다.
