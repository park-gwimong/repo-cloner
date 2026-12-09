# Project Repo Cloner

[![Tests](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml/badge.svg)](https://github.com/park-gwimong/repo-cloner/actions/workflows/tests.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

GitHub 개인 계정·조직, GitLab 그룹, Bitbucket 프로젝트, 직접 지정한 Git URL의 저장소를 일괄 clone하고 안전하게 갱신하는 터미널 도구입니다.
**파괴적인 옵션이 아예 없고**(reset·clean·stash·rebase·강제 덮어쓰기 없음), **다른 PC에서 같은 구성을 재현하며**, **PC를 떠나기 전에 이 PC에만 있는 작업을 알려 줍니다**(`--status`).
**기본 실행은 TUI**입니다. 저장 경로와 조회할 서비스를 화면에서 설정한 뒤 프로젝트·저장소를 선택합니다.
Python 3.10 이상과 Git이 필요하며 런타임 외부 라이브러리는 없습니다.

[시작하기](#빠른-시작) · [Batch 가이드](docs/BATCH.md) · [설정 레퍼런스](docs/CONFIGURATION.md) · [문제 해결](docs/TROUBLESHOOTING.md) · [기여](CONTRIBUTING.md)

## 목차

- [주요 기능](#주요-기능)
- [요구 사항과 설치](#요구-사항과-설치)
- [빠른 시작](#빠른-시작)
- [실행 모드 비교](#실행-모드-비교)
- [TUI 실행 흐름](#tui-실행-흐름)
- [여러 PC에서 같은 구성 만들기](#여러-pc에서-같은-구성-만들기)
- [Batch 모드](#batch-모드)
- [인증](#인증)
- [실행 옵션](#실행-옵션)
- [안전한 갱신과 결과](#안전한-갱신과-결과)
- [문서 안내](#문서-안내)
- [프로젝트 구조](#프로젝트-구조)
- [개발과 기여](#개발과-기여)
- [라이선스](#라이선스)

## 주요 기능

- GitHub 개인 계정·Organization, GitLab 그룹(batch·`-i`), Bitbucket Cloud, Bitbucket Server / Data Center 및 직접 Git URL 지원
- 키보드 TUI의 workspace → 프로젝트 → 저장소 선택과 저장 경로 편집
- 여러 source·프로젝트를 처리하는 batch 및 include/exclude 이름 필터, GitHub·GitLab archived·fork 제외
- 선택적 동시 처리(`jobs`), 모든 원격 브랜치·태그 정보 받기(`fetchAll`), source별 저장 경로
- 예약 실행에 맞춘 batch: 입력 대기 없음, 응답이 끊긴 SSH·HTTPS 연결 종료, 저장 경로별 실행 잠금, 문서에 없는 설정 필드 거절
- TUI 선택을 토큰 없는 batch 파일로 저장해 다른 PC에서 같은 구성 재현
- `--status`로 설정과 로컬 상태 비교 (미clone·push 안 한 커밋·stash·로컬 변경·설정에 없는 저장소, 이름이 바뀐 저장소의 옛 폴더, linked worktree의 변경)
- 선택적 서브모듈 초기화와 Git LFS 미설치 경고
- 실행 대상과 경로 미리 보기(건너뛸 사유 포함), 저장소 단위 진행률 및 결과 집계
- 기존 작업 트리를 검사하고 현재 upstream만 fast-forward하는 갱신 정책
- Python 표준 라이브러리 기반 구현, Windows/macOS/Linux CI 구성

복제 단위는 Git 저장소의 일반 작업 트리입니다. 전체 refs를 보관하는 mirror 백업,
로컬 미커밋 변경 백업은 지원하지 않습니다. 저장소는 기본으로 하나씩 처리하며 batch 설정의 `"jobs"`로 여러 개를 동시에 처리할 수 있습니다. 서브모듈은 batch 설정의 `"submodules": true`로 켤 수 있습니다.

## 요구 사항과 설치

| 항목 | 요구 사항 |
| --- | --- |
| Python | 3.10 이상 |
| Git | 실제 clone/update 시 PATH에 설치 필요 |
| TUI 터미널 | ANSI 지원, 최소 61열 × 12행, 직접 연결된 표준 입력·출력 |
| 네트워크 | API 조회용 HTTPS와 저장소 URL에 맞는 SSH/HTTPS 연결 |

```bash
git clone https://github.com/park-gwimong/repo-cloner.git
cd repo-cloner
python --version
git --version
python repo_cloner.py --help
```

소스에서 바로 실행할 수 있습니다. 명령으로 설치하려면 다음을 사용하세요.
아래 설치는 현재 체크아웃을 대상으로 하며 PyPI 배포 여부를 전제로 하지 않습니다.

```bash
python -m venv .venv
# 가상환경 활성화 후
python -m pip install .
repo-cloner --help
```

PowerShell 활성화: `.venv\Scripts\Activate.ps1`, macOS/Linux 활성화: `source .venv/bin/activate`.

### 여러 PC에 같은 버전 설치 (pipx)

PC마다 저장소를 clone하지 않고 [pipx](https://pipx.pypa.io/)로 명령만 설치할 수 있습니다.
**버전 태그를 지정하면** 모든 PC가 같은 버전을 사용합니다.

```bash
pipx install "git+https://github.com/park-gwimong/repo-cloner.git@v0.8.0"
repo-cloner --version
# 새 버전으로 바꿀 때: vX.Y.Z를 원하는 태그로 바꿔 다시 설치
pipx install --force "git+https://github.com/park-gwimong/repo-cloner.git@vX.Y.Z"
```

pipx가 없으면 `python -m pip install --user pipx` 후 `python -m pipx ensurepath`를 실행하고 터미널을 다시 여세요.
태그 없이 설치하면 설치한 시점의 main을 사용하므로 PC마다 버전이 달라질 수 있습니다.
설치한 명령은 현재 폴더의 `repositories.json`을 기본값으로 읽으므로 설정 파일이 있는 폴더에서 실행하거나 `--config`로 경로를 지정하세요.

macOS/Linux 환경에 따라 `python` 대신 `python3`를 사용하세요.
가상환경 활성화가 제한된 환경에서는 해당 환경의 Python 실행 파일을 직접 지정해도 됩니다.

## 빠른 시작

`examples/credentials.json`을 `repositories.json`으로 복사하고 인증 정보를 입력하세요.

```json
{
  "username": "you@example.com",
  "token": "YOUR_TOKEN"
}
```

`repositories.json`에는 **username과 token만** 저장합니다. 저장 경로, provider, workspace, 조직,
프로젝트, 저장소 목록은 TUI에서 설정하며 파일에 기록하지 않습니다. 실행할 때마다 다시 설정합니다.
인증 정보는 화면에 표시하지 않습니다. 이 파일은 Git 제외 대상입니다.

```powershell
# Windows PowerShell
Copy-Item examples/credentials.json repositories.json
```

```bash
# macOS / Linux
cp examples/credentials.json repositories.json
```

복사한 파일의 YOUR_TOKEN과 이메일을 수정하세요. 예제 원본에는 실제 인증 값을 넣지 마세요.
직접 Git URL만 사용할 경우 repositories.json을 `{}`로 작성해도 됩니다.

```bash
python repo_cloner.py
# Git 실행 없이 설정·조회·미리 보기
python repo_cloner.py --dry-run
# 설치 후 명령으로 실행
python -m pip install .
repo-cloner
```

## 실행 모드 비교

| 모드 | 명령 | 설정 파일 | 선택과 확인 | 권장 상황 |
| --- | --- | --- | --- | --- |
| TUI (기본) | `python repo_cloner.py` | 인증 전용 repositories.json | 화면 설정·다중 선택, 마지막 Enter로 실행 | 목록을 탐색하며 수동 실행 |
| Batch | `python repo_cloner.py --batch --config batch.json` | 전체 source 설정 | 앱 선택·확인 없음 | 같은 대상 반복 실행, 예약 작업, CI |
| 번호 입력 | `python repo_cloner.py -i --config batch.json` | 전체 source 설정 | 번호 선택 후 y로 실행, Enter는 취소 | 단순 콘솔에서 선택 실행 |
| 상태 점검 | `python repo_cloner.py --status --config batch.json` | 전체 source 설정 | 없음 (`--fetch` 없이는 읽기 전용) | 다른 PC와 맞는지, push 안 한 작업이 있는지 확인 |

세 실행 모드 모두 `--dry-run`을 지원합니다. `--batch`, `-i`, `--tui`, `--status`는 동시에 지정할 수 없습니다.
전체 설정 파일은 `"credentials"` 필드로 인증 전용 파일을 참조할 수 있습니다. 지정하지 않으면 두 파일을 합치지 않습니다.

## TUI 실행 흐름

1. **저장 경로 입력**: 기본값은 인증 파일 옆의 `clones`입니다. 직접 입력하는 상대 경로는 현재 실행 폴더 기준이며 `~`를 지원합니다. 입력만으로 폴더를 만들지 않습니다.
2. **SSH / HTTPS 선택**: API에서 가져올 저장소의 clone URL 형식을 선택합니다.
3. **서비스 설정**: Bitbucket Cloud는 워크스페이스 목록에서 선택합니다. GitHub는 개인 계정/조직을 선택하고 API 주소를 입력합니다. 개인 계정명은 토큰으로 자동 확인하며 조직명은 직접 입력합니다. Bitbucket Server의 HTTPS 주소 또는 직접 Git URL도 입력할 수 있습니다.
4. **연결 추가**: 필요하면 다른 서비스 연결이나 직접 Git URL을 추가합니다. 별도의 source 폴더 이름은 입력하지 않습니다. 프로젝트 정보가 없는 직접 Git URL은 묶어서 저장할 프로젝트명을 입력합니다.
5. **프로젝트·저장소 선택**: 접근 가능한 목록을 조회하고 여러 항목을 선택합니다.
6. **대상 확인**: 작업 종류와 최종 저장 경로를 검토한 뒤 `Enter` 또는 `Y`로 실행합니다. `N`, `Esc`, `Q`는 실행을 취소합니다.
7. **batch 파일 저장 (선택)**: 이번 선택을 batch 파일로 저장할지 묻습니다. 기본값(`Enter`)은 저장하지 않고 계속하며, 저장 여부와 관계없이 실행은 진행됩니다. 자세한 내용은 [여러 PC에서 같은 구성 만들기](#여러-pc에서-같은-구성-만들기)를 보세요.

Bitbucket 프로젝트는 `<저장 경로>/<프로젝트명>/<저장소 이름>`에 저장됩니다.
폴더명은 API에서 조회한 프로젝트 표시 이름이며 프로젝트 키는 조회에만 사용합니다.
예를 들어 `KEY` 키의 프로젝트명이 `관제 시스템`이면 `clones/관제 시스템/api` 형태입니다.
GitHub는 `<저장 경로>/<개인 계정명 또는 조직명>/<저장소 이름>`, 직접 Git URL은 `<저장 경로>/<입력한 프로젝트명>/<저장소 이름>`에 저장됩니다.
같은 이름의 프로젝트를 동시에 선택하거나 프로젝트명을 폴더명으로 사용할 수 없으면 실행 전에 오류로 중단합니다.
`--batch`·`-i`는 기본적으로 설정 기반 경로 규칙을 쓰며, `"layout": "project"`를 지정하면 TUI와 같은 경로를 씁니다.
저장 경로를 바꾸면 새 경로를 대상으로 실행하며 기존 폴더를 이동하지 않습니다.

입력 화면에서는 `Ctrl+U`로 기존 값을 지우고 새 값을 입력하세요. 한글·공백·대소문자를 유지합니다.
`←` / `→`, `Home` / `End`로 입력 위치를 이동하고 `Backspace`로 삭제합니다.
입력 중 `Q`는 일반 문자이며 `Esc` 또는 `Ctrl+C`로 취소합니다.

| 선택 화면 키 | 동작 |
| --- | --- |
| `↑` / `↓`, `k` / `j` | 항목 이동 |
| `Space` | 다중 선택 화면에서 선택/해제 |
| `A` / `N` | 전체 선택/해제 |
| `Enter` | 다음 단계 또는 단일 옵션 선택 |
| `PageUp` / `PageDown`, `Home` / `End` | 긴 목록 이동 |
| `←` / `→` | 긴 저장 경로 좌우 스크롤 |
| `Q`, `Esc`, `Ctrl+C` | 취소 |

다중 선택의 초기 상태는 선택 없음입니다. dry-run 확인 화면에서는 `Enter`로 미리 보기를 마칩니다.
목록 조회는 일반 터미널에 표시하고, 실제 clone/update는 전체 화면 진행 TUI에 표시합니다.
전체 진행 막대, 완료 개수, 현재 저장소, 전체·현재 작업 경과 시간, 최근 처리 결과와 Git 로그를 한 화면에서 확인할 수 있습니다.
10초 이상 Git 출력이 없으면 무응답 시간과 프로세스 실행 중 상태를 표시합니다. 완료 후 Enter로 결과 화면을 닫습니다.
실행 중 Q/Esc/Ctrl+C는 현재 Git 프로세스 트리를 중단하며 이미 완료한 작업은 유지합니다.
TUI에서는 Git 인증 입력을 비활성화합니다. SSH 호스트 키 확인이나 인증이 필요하면 해당 저장소를 실패로 표시하고
`AUTH / SSH SETUP REQUIRED`와 원인을 안내합니다. 호스트 키를 자동 승인하지 않으며, 인증을 준비한 뒤 다시 실행해야 합니다.
Git Credential Manager/SSH 설정 외의 사용자 정의 인증 도구는 별도 대기 동작을 할 수 있으며 Q로 중단할 수 있습니다.
실패한 저장소의 진단과 남은 임시 clone 경로는 화면 종료 후에도 터미널에 출력합니다.
메뉴를 닫으면 이전 화면과 커서를 복구합니다.
Windows ANSI 콘솔(예: Windows Terminal), macOS/Linux 터미널에서 최소 61열 × 12행으로 사용하세요.
크기를 바꾸면 다음 키 입력 때 다시 그립니다. 파일·파이프 입출력 환경에서는 `--batch`를 사용하세요.

### GitHub 개인 계정 사용하기

```bash
python repo_cloner.py --config repositories-github.json
```

`repositories-github.json`에는 기존처럼 username·token만 둡니다. GitHub 조회에서는 token만 사용합니다.
`GitHub (Personal / Organization)` → `Personal account (my repositories)`를 선택하고
GitHub API URL은 기본값 `https://api.github.com`을 사용하세요. Enterprise는 해당 서버의 API 주소를 입력합니다.
토큰 계정이 `park-gwimong`이면 계정명을 입력할 필요 없이 `park-gwimong` 폴더 아래에 저장합니다.

개인 계정 목록은 **인증된 사용자 본인 소유**의 저장소이며, 토큰이 허용하는 공개·비공개 저장소를 포함합니다.
다른 소유자의 협업 저장소나 조직 소유 저장소는 개인 목록에 포함하지 않습니다. 조직은 Organization 메뉴,
개별 협업 저장소는 Direct Git URLs를 사용하세요.
공식 [인증 사용자 저장소 API](https://docs.github.com/en/rest/repos/repos#list-repositories-for-the-authenticated-user)의
`affiliation=owner`로 조회합니다. GitHub Projects 보드는 지원하지 않습니다.

## 여러 PC에서 같은 구성 만들기

TUI에서 한 번 고른 저장소 구성을 **토큰 없는 batch 파일**로 저장하고, 다른 PC에서는 그 파일로 batch를 실행합니다.

1. 첫 PC에서 TUI로 저장소를 선택하고 확인 화면 다음의 `Save batch file`을 고릅니다.
   이어서 저장 범위를 고릅니다.
   - `Only the repositories selected now`: 지금 고른 저장소만 고정합니다.
   - `All repositories in these projects/accounts`: 고른 저장소가 속한 프로젝트·조직·계정의 저장소 전체를 대상으로 합니다. 원격에 나중에 생긴 저장소도 자동으로 포함됩니다.
   기본 저장 위치는 인증 파일 옆의 `batch.json`입니다. `--dry-run`으로 실행해도 저장할 수 있습니다.
2. 저장된 파일에는 선택한 저장소 이름이 고정되고, 인증 값 대신 인증 파일 경로가 `"credentials": "./repositories.json"`처럼 기록됩니다.
3. 다른 PC에는 같은 이름의 인증 파일을 각자 만들고, batch 파일을 복사하거나 dotfiles 등 Git 저장소로 공유합니다.
4. 다른 PC에서 실행합니다.

```bash
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
```

PC를 옮기기 전후에는 `--status`로 상태를 확인하세요. 아무것도 바꾸지 않고 설정과 로컬 폴더를 비교합니다.

```bash
python repo_cloner.py --status --config batch.json
```

| 상태 | 의미 |
| --- | --- |
| `OK` | 최신 상태 (마지막 fetch 기준) |
| `BEHIND` | 원격보다 뒤처짐. batch가 fast-forward |
| `AHEAD` | **push하지 않은 로컬 커밋** 있음(현재 브랜치 또는 다른 로컬 브랜치). PC를 옮기기 전에 push 필요 |
| `DIVERGED` | 로컬과 원격이 갈라짐. batch는 건너뜀 |
| `MISSING` | 아직 clone하지 않음. batch가 clone |
| `SKIP` | 로컬 변경·URL 불일치·detached HEAD 등. batch가 건너뛰는 사유와 같음 |
| `WARN` | stash가 있음(이 PC에만 있음), linked worktree에 커밋하지 않은 변경, 서브모듈 미초기화, Git LFS를 쓰는데 git-lfs 미설치 등 |
| `EXTRA` | 설정에 없는 Git 저장소, 또는 저장 경로 최상위에 있는데 어떤 source도 쓰지 않는 폴더 |
| `PARTIAL` | 실패한 clone이 남긴 `.clone-*` 임시 폴더 |
| `ERROR` | Git 검사 실패 |

`--status`는 fetch하지 않으므로 원격의 최신 커밋은 반영하지 않습니다. 원격 목록 조회에는 batch와 같은 API 인증이 필요합니다.
원격의 최신 커밋까지 비교하려면 `--fetch`를 더합니다. batch가 갱신할 때와 같은 방식으로 현재 브랜치의 upstream만 fetch하고 작업 트리와 로컬 브랜치는 바꾸지 않습니다.
batch가 건너뛸 저장소(로컬 변경, URL 불일치 등)는 fetch하지 않습니다. fetch가 실패한 저장소는 `WARN`으로 표시하고 마지막 fetch 기준으로 비교합니다.
`"fetchAll": true`인 저장소는 다른 원격 브랜치와 새 태그 정보도 받으며, 로컬 변경으로 건너뛰는 저장소도 원격 URL이 일치하면 받습니다([설정](docs/CONFIGURATION.md#모든-브랜치태그-정보-받기-fetchall)).

```bash
python repo_cloner.py --status --fetch --config batch.json
python repo_cloner.py --status --json --config batch.json > status.json
```

`--json`은 결과를 JSON 문서 하나로 표준 출력에 쓰고 진행 줄은 표준 오류로 보냅니다. 다른 스크립트나 알림에서 읽을 때 사용합니다.
문서에는 `inSync`, `fetched`, `listingFailed`, `topLevelChecked`, 상태별 개수 `summary`, 항목 목록 `entries`(`state`, `name`, `detail`, `path`, EXTRA 폴더의 `inside`, 같은 역사의 설정 저장소 `sameHistoryAs`)가 들어 있습니다.
모든 항목이 `OK`이고 조회 실패가 없으면 종료 코드 0, 그 외에는 1입니다.
다른 로컬 브랜치의 커밋은 어느 원격 추적 브랜치(마지막 fetch 기준)에도 없을 때만 push 안 한 것으로 봅니다. 커밋 없이 만든 브랜치는 표시하지 않습니다.
`SKIP` 저장소에도 다른 브랜치의 push 안 한 커밋과 stash가 있으면 사유 뒤에 함께 표시합니다.
EXTRA는 source 폴더 안의 저장소와, 저장 경로 바로 아래 폴더 중 어떤 source도 쓰지 않으면서 Git 저장소가 있는 폴더(두 단계 안)를 표시합니다.

- 커밋하지 않은 변경, 어느 원격에도 없는 커밋, stash가 있으면 함께 표시합니다. 설정에 없는 저장소는 다른 PC에 없을 가능성이 높기 때문입니다.
  폴더가 EXTRA일 때는 그런 저장소만 바로 아래 줄에 따로 나열합니다(집계의 `extra`는 폴더 하나로 셉니다).
- 이 PC에 있는 설정 저장소 하나와 같은 역사(같은 최초 커밋)를 가지면 `shares history with <source>/<저장소> (old name or a second copy?)`를 덧붙입니다.
  원격에서 이름이 바뀌거나 옮겨진 저장소를 batch가 새 이름으로 받은 뒤 남은 옛 폴더일 때가 많습니다. 최상위 폴더 안의 그런 저장소는 로컬 작업이 없어도 아래 줄에 나열합니다.
  로컬 정보만 쓰므로 아직 clone되지 않은 `MISSING`과는 연결하지 않고, 같은 역사의 설정 저장소가 둘 이상(fork와 원본 등)이면 표시하지 않습니다. 상태·종료 코드·remote·폴더는 바꾸지 않습니다.
- 설정 저장소의 linked worktree(`git worktree add`)는 저장 경로 안에 있어도 EXTRA로 보지 않습니다. 대신 어디에 있든 커밋하지 않은 변경이 있으면 원래 저장소 줄에 `WARN`으로 경로와 함께 표시합니다.
- 저장소가 없는 일반 폴더와 `.`으로 시작하는 폴더는 표시하지 않습니다. name 필터로 제외한 저장소가 source 폴더에 있으면 EXTRA로 표시됩니다.

목록 조회가 실패한 source가 있으면 최상위 검사는 건너뜁니다(어떤 폴더가 설정에 속하는지 확실하지 않기 때문입니다).

저장된 batch는 TUI와 **같은 폴더 구조**(`<저장 경로>/<프로젝트명 또는 계정·조직명>/<저장소>`)를 만듭니다.
저장 경로와 인증 파일 경로는 batch 파일 기준 상대 경로(`./...`), 홈 폴더 아래면 `~/...`로 기록하므로
운영체제가 달라도 그대로 사용할 수 있습니다. 둘 다 아니면 절대 경로로 기록하니 필요하면 직접 수정하세요.
`Only the repositories selected now`로 저장하면 API source는 고른 저장소 이름만 `include`에 기록하므로 나중에 원격에 생긴 저장소는 포함되지 않습니다.
`All repositories ...`로 저장하면 `include` 없이 프로젝트·계정 전체를 조회합니다. 직접 Git URL은 프로젝트 목록이 없으므로 TUI에서 입력한 URL 전체를 기록합니다.
batch 파일 기본 이름은 Git 제외 대상입니다. 공유용 저장소에 올릴 때도 인증 파일은 올리지 마세요.

### dotfiles와 함께 쓰기

새 PC의 개발 환경을 dotfiles 저장소(chezmoi 등)로 맞추고 있다면, repo-cloner를 그 마지막 단계로 쓸 수 있습니다.
dotfiles에는 **토큰 없는** batch 설정만 두고, 실행할 때만 토큰을 넣은 임시 파일을 만들어 넘기는 방식입니다.
임시 파일 없이 넘기려면 batch 설정에 `"credentials": "-"`를 쓰고 `{"token": "..."}` JSON을 표준 입력으로 보냅니다([설정](docs/CONFIGURATION.md#표준-입력으로-인증-값-전달)).

1. dotfiles의 설치 단계에서 repo-cloner를 설치합니다.

   ```bash
   python -m pip install "git+https://github.com/park-gwimong/repo-cloner.git"
   ```

2. 토큰을 뺀 batch 설정을 dotfiles에 둡니다. TUI의 `Save batch file` → `All repositories in these projects/accounts`로 저장한 파일에서
   `projects`·`include`·`exclude`를 옮기면 됩니다. 기존 폴더 구조를 유지하려면 `layout`을 맞춥니다.
   - Bitbucket 프로젝트를 TUI와 같은 `<저장 경로>/<프로젝트 표시 이름>/<저장소>`로 받으려면 `"layout": "project"`
   - GitHub 개인 계정을 계정명이 아닌 원하는 폴더 이름 아래에 받으려면 기본 layout에 source `name`을 그 폴더 이름으로
3. 실행 스크립트가 토큰을 구해 임시 batch 파일을 만들고, repo-cloner를 실행한 뒤 **성공·실패와 관계없이** 그 파일을 지웁니다.
   GitHub는 `gh auth token`의 값을 쓰면 토큰을 따로 보관하지 않아도 됩니다.

   ```python
   import json, os, shutil, subprocess, sys, tempfile

   token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
   batch = {"destination": os.path.expanduser("~/Documents/Git"), "protocol": "ssh",
            "sources": [{"name": "my-account", "provider": "github-user", "token": token}]}
   folder = tempfile.mkdtemp()
   try:
       config = os.path.join(folder, "batch.json")
       with os.fdopen(os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
           json.dump(batch, handle)
       code = subprocess.run([sys.executable, "-m", "repo_cloner", "--batch", "--config", config]).returncode
   finally:
       shutil.rmtree(folder, ignore_errors=True)
   sys.exit(code)
   ```

4. 이미 쓰던 PC에 처음 적용할 때는 같은 설정으로 `--status`를 먼저 돌려, 기존 저장소가 `OK`로 인식되는지 확인하세요.
   폴더 이름이 원격의 프로젝트·저장소 이름과 다르면 `MISSING`(새로 clone)과 `EXTRA`(기존 폴더)로 나뉘어 중복이 생깁니다.
   이때는 기존 폴더 이름을 원격 이름에 맞추면 그대로 갱신 대상이 됩니다.

## Batch 모드

batch는 JSON에 지정한 저장소를 **확인 입력 없이 순서대로 clone/update**합니다.
TUI에서 선택했던 결과를 자동 재사용하는 기능이 아니라 별도의 재현 가능한 작업 설정을 실행하는 방식입니다.

API가 필요 없는 예제로 시작할 수 있습니다. 아래 내용을 프로젝트 루트의 `batch.json`에 저장하세요.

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
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
```

첫 명령은 미리 보기이고 두 번째는 실제 실행입니다. 위 예제의 결과는 `clones/personal/repo-cloner`입니다.
API provider를 사용하면 해당 source에 workspace·조직·프로젝트 키를 추가하고, 인증은 `"credentials": "./repositories.json"`처럼 인증 파일을 참조하거나 source에 직접 넣습니다.
`--batch`만 지정해도 파일명이 batch.json으로 바뀌지 않으므로 `--config`를 명시하세요.

### 저장 경로 규칙

| 모드와 대상 | 저장 경로 |
| --- | --- |
| TUI Bitbucket | `<destination>/<프로젝트 표시 이름>/<저장소>` |
| TUI GitHub 개인 계정 / 조직 | `<destination>/<계정명 또는 조직명>/<저장소>` |
| TUI 직접 URL | `<destination>/<입력한 프로젝트명>/<저장소>` |
| Batch 단일 project / GitHub / 직접 URL | `<destination>/<source.name>/<저장소>` |
| Batch projects 목록 | `<destination>/<source.name>/<프로젝트 키>/<저장소>` |
| Batch·`-i` source에 `"destination"` 지정 | `<source.destination>/<저장소>` (projects 목록은 `<source.destination>/<프로젝트 키>/<저장소>`) |
| Batch·`-i` + `"layout": "project"` | TUI와 동일 (프로젝트 표시 이름, 조직명, 계정명, 직접 URL은 source.name) |

여러 PC에서 TUI와 batch를 섞어 쓴다면 batch 설정 최상위에 `"layout": "project"`를 지정하세요.
기본값 `"source"`는 기존 경로를 그대로 유지하므로, 이미 clone한 저장소가 있다면 바꾸기 전에 `--dry-run`으로 경로를 확인하세요.
경로가 바뀌어도 기존 폴더를 옮기지 않고 새 위치에 clone합니다.
JSON destination의 상대 경로는 **설정 파일 위치**, CLI --destination의 상대 경로는 **현재 작업 디렉터리** 기준입니다.

### 처리와 자동화

설정 검사 → 저장소 조회 → 필터 → 전체 대상 표시 → clone/update(기본 순차, `"jobs"`로 동시 처리) → 결과 집계 순서입니다.
잡힌 조회·저장소 처리 오류는 실패로 집계하고 나머지를 계속하며, 시작 단계의 설정 오류는 실행을 중단합니다.
문서에 없는 설정 필드도 시작 단계에서 거절하고 비슷한 이름을 제안합니다(`Unknown configuration field 'fetchall'; did you mean 'fetchAll'?`).
같은 설정으로 재실행하면 기존 경로를 검사해 안전한 경우만 갱신합니다.

터미널 없이 실행한 batch(예약 작업, CI)는 Git·SSH가 입력을 기다리지 않고 실패하며, 응답이 약 1분간 끊긴 SSH 연결과 60초 동안 멈춘 HTTPS 전송도 실패로 끝냅니다.
인증 자체를 대신하지는 않으므로 예약 실행 계정에서 SSH 키·Git Credential Manager와 호스트 키를 미리 준비하세요.
같은 저장 경로에서 실행이 겹치면 나중 실행은 잠금 오류로 끝납니다.
상세한 Bitbucket 예제, 필터, 로그 저장, 예약 실행과 종료 코드 설명은 [Batch 가이드](docs/BATCH.md)를 보세요.

## 인증

- Bitbucket Cloud: `username`은 토큰을 발급한 계정 이메일, `token`은 Bitbucket API 토큰입니다. 둘을 Basic 인증에 사용합니다.
- GitHub, GitLab, Bitbucket Server / Data Center: `token`을 Bearer 인증에 사용하며 `username`은 전송하지 않습니다.
- 직접 Git URL: 목록 조회 API 인증을 사용하지 않습니다.
- Bearer 인증만 필요하면 `username`을 생략할 수 있습니다. 익명 조회나 직접 URL만 사용하면 `{}`도 허용합니다. 항목을 지정한 경우 빈 문자열은 허용하지 않습니다.

이번 실행에 추가한 API source들은 같은 토큰을 사용하므로 해당 서비스에 맞는 인증 파일을 선택하세요.
batch는 `credentials` 필드로 같은 형식의 인증 파일을 참조할 수 있어 batch 파일에 토큰을 넣지 않아도 됩니다.
다른 계정은 `--config`로 별도 인증 파일을 지정할 수 있습니다. `.env`·환경변수는 API 인증에 사용하지 않습니다.
**목록 조회 인증과 Git clone 인증은 별개입니다.** SSH 키 또는 Git Credential Manager 등 로컬 Git 인증을 설정하세요.
Git URL에는 비밀번호나 토큰을 넣지 않습니다. Bitbucket Cloud 토큰에는 저장소 조회용 `read:repository:bitbucket`과 워크스페이스 선택용 `read:workspace:bitbucket` scope가 필요합니다.
워크스페이스는 [공식 사용자 워크스페이스 API](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-workspaces/#api-user-workspaces-get)로 모든 페이지를 조회합니다.
목록에서는 이름과 식별자를 표시하며, 이름이 없는 응답은 식별자만 표시합니다. 방향키와 `Enter`로 선택하고 `Esc`·`Q`로 취소할 수 있습니다.
조회 실패나 빈 목록이면 원인을 안내하고 중단하며, workspace를 직접 입력하도록 전환하지 않습니다.

## 실행 옵션

| 옵션 | 동작 |
| --- | --- |
| 옵션 없음 / `--tui` | TUI 설정 및 프로젝트·저장소 선택 |
| `--config PATH` | 인증 JSON 경로. 기본값 `repositories.json` |
| `--destination PATH` | TUI 저장 경로의 초기값. 화면에서 변경 가능 |
| `--dry-run` | 조회·대상 표시만 수행. 폴더를 만들거나 저장소를 바꾸지 않으며, 기존 저장소는 로컬 상태만 읽어 건너뛸 사유를 표시 |
| `--batch` | 별도의 전체 source 설정 파일로 확인 입력 없이 일괄 실행 |
| `--interactive`, `-i` | 별도의 전체 source 설정 파일로 기존 번호 입력 모드 실행 |
| `--status` | 전체 source 설정과 로컬 폴더 비교. 읽기 전용, fetch 없음 |
| `--fetch` | `--status`와 함께 사용. 비교 전에 각 저장소의 upstream을 fetch (작업 트리는 그대로). `fetchAll`인 저장소는 모든 브랜치 정보도 받음 |
| `--json` | `--status`와 함께 사용. 결과를 JSON으로 표준 출력에 기록 |
| `--version` | 설치된 버전 출력. PC 간 버전 확인용 |
| `--help` | 도움말 |

`--tui`, `--batch`, `-i`, `--status`는 함께 사용할 수 없습니다.
기존 전체 설정 파일은 별도 이름으로 보관하고 `--batch` 또는 `-i`로 실행하세요.
TUI는 인증 전용 형식을 검사하며 기존 전체 설정 파일을 자동 변경하지 않습니다.

```bash
python repo_cloner.py --destination "D:/Git Copies"
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
python repo_cloner.py -i --config batch.json
```

전체 설정 예제는 [examples/batch.all-providers.json](examples/batch.all-providers.json),
프로젝트별 설정·include/exclude·API 문제 해결 및 갱신 조건은 [일괄 실행 참고 문서](docs/BATCH.md)를 보세요.
별도 파일에 실제 토큰을 넣었다면 해당 파일도 커밋하지 마세요.

## 안전한 갱신과 결과

없는 경로는 clone하고 기존 일반 디렉터리는 안전 조건을 확인한 뒤 현재 upstream만 fast-forward합니다.
원격 URL이 다르거나 로컬 수정·untracked 파일·진행 중 Git 작업·불명확한 upstream이 있으면 건너뜁니다.
untracked 파일만 있는 저장소도 갱신하려면 batch 설정에 `"allowUntracked": true`를 지정합니다([설정](docs/CONFIGURATION.md#untracked-파일이-있는-저장소-갱신-allowuntracked)).
다른 브랜치와 새 태그 정보까지 받으려면 `"fetchAll": true`를 지정합니다. 로컬 브랜치는 그대로 현재 브랜치만 fast-forward합니다([설정](docs/CONFIGURATION.md#모든-브랜치태그-정보-받기-fetchall)).
로컬 커밋은 보존하며 stash, reset, clean, rebase를 실행하지 않습니다. 서브모듈은 `"submodules": true`일 때만 clone 시 함께 받고, 안전 검사를 통과한 update 뒤에 `git submodule update --init --recursive`로 맞춥니다.
Git LFS를 쓰는 저장소(루트 `.gitattributes`에 `filter=lfs`)인데 git-lfs가 없으면 clone 직후 `WARN`을 출력합니다.
`UPDATE?`는 갱신 후보이며 안전 검사가 끝났다는 뜻은 아닙니다. `--dry-run`은 로컬에서 알 수 있는 사유(로컬 변경, URL 불일치, push 안 한 커밋 등)를 미리 검사해 해당 저장소를 `SKIP`으로 표시합니다. 원격의 새 커밋은 실제 실행에서 확인합니다.
같은 저장 경로에서 실행이 이미 진행 중이면 두 번째 실행은 시작하지 않고 오류로 끝납니다(예약 실행이 겹치는 경우).

진행률은 처리한 저장소 수를 기준으로 하며 마지막에 `cloned`, `updated`, `unchanged`,
`skipped`, `planned`, `failed`를 집계합니다. 실패한 source·저장소 뒤에도 나머지를 처리합니다.
건너뛰거나 실패한 저장소는 집계 뒤에 사유와 함께 다시 나열합니다.
터미널 없이 실행한 batch(예약 작업, CI)는 Git·SSH가 입력을 기다리거나 끊긴 연결에서 멈추지 않고 실패하게 합니다.
실패가 있으면 종료 코드 1, 정상 종료는 0, 키보드 취소는 130입니다.
잘못된 CLI 옵션이나 상호 배타적인 옵션 조합은 종료 코드 2입니다.
실행 전 확인에서 취소하면 변경 없이 종료하며 앞선 조회 실패가 없다면 0입니다.
실행 도중 중단했을 때는 이미 완료한 작업을 되돌리지 않습니다.

실패한 clone은 `.clone-<임의 값>` 임시 폴더나 불완전한 최종 폴더를 남길 수 있습니다.
출력된 경로를 확인한 뒤 다시 실행하세요. 동시에 같은 저장 경로를 변경하지 마세요.
dry-run은 API 조회와 기존 저장소의 로컬 상태 읽기만 하며 fetch·clone·폴더 생성은 하지 않습니다.

정확한 원격 URL 비교, upstream 검사, FETCH_HEAD/tracking ref 변경 범위는 [안전 정책](docs/SAFETY.md)에 설명되어 있습니다.

## 문서 안내

| 문서 | 내용 |
| --- | --- |
| [Batch 가이드](docs/BATCH.md) | 전체 설정 실행, 경로, 필터, 로그·예약 실행, 종료 코드 |
| [설정 레퍼런스](docs/CONFIGURATION.md) | TUI/batch 형식, provider별 필드, 인증·경로 규칙 |
| [안전 정책](docs/SAFETY.md) | clone/update 보호 조건과 재실행의 한계 |
| [문제 해결](docs/TROUBLESHOOTING.md) | API 인증·네트워크·Git·TUI 오류 |
| [구조 설명](docs/ARCHITECTURE.md) | 세 Python 모듈의 역할과 실행 흐름 |
| [예제 목록](examples/README.md) | 서비스별 복사해서 사용할 JSON |
| [변경 기록](CHANGELOG.md) | 주요 변경과 설정·동작 호환성 |

## 프로젝트 구조

```text
repo-cloner/
├── repo_cloner.py               # 진입점, API, 계획, clone/update
├── repo_cloner_tui.py           # 키보드 입력, 설정 화면, 선택·확인
├── repo_cloner_progress.py      # 실행 대시보드, Git 출력 수집·프로세스 취소
├── pyproject.toml              # 패키징, repo-cloner 명령 (버전은 repo_cloner.__version__)
├── examples/                   # 인증 및 provider별 batch 예제
├── docs/                       # 사용·설정·안전·구조 문서
├── tests/                      # 표준 unittest 테스트
├── .github/
│   ├── workflows/tests.yml     # OS·Python 조합 CI
│   ├── workflows/publish.yml   # PyPI 배포(수동 실행)
│   ├── ISSUE_TEMPLATE/         # 버그 및 기능 요청 양식
│   └── pull_request_template.md
├── CONTRIBUTING.md
├── CHANGELOG.md
├── README.md
└── LICENSE
```

핵심 파일 중심의 구조이며 로컬 자격 증명·도구 파일은 생략했습니다.
Python 모듈은 소스 직접 실행과 설치 명령을 모두 지원하도록 루트에 둡니다.
`repo_cloner.py`가 TUI 모듈을 필요할 때 불러오므로 TUI 파일을 따로 실행할 필요가 없습니다.
기존 루트의 예제 JSON 두 개는 `examples/credentials.json`, `examples/batch.all-providers.json`으로 이동했습니다.

## 개발과 기여

```bash
python -m unittest discover -s tests -v
```

저장소 루트에서 실행하세요. `tests` 폴더 안에서 실행하면 이미 설치된 다른 버전의 `repo_cloner`를 불러올 수 있습니다.
테스트는 실제 API 토큰 없이 API 조회, 인증, TUI 설정·선택·취소, dry-run,
임시 Git 원격을 이용한 안전한 갱신을 검증합니다. Git이 PATH에 있어야 합니다.
GitHub Actions는 Windows/Linux/macOS와 Python 3.10/3.13/3.14 조합으로 테스트·설치·명령 도움말을 확인합니다.
개발 환경과 PR 검증 방법은 [CONTRIBUTING.md](CONTRIBUTING.md)를 보세요.
버그 보고와 기능 제안은 [Issues](https://github.com/park-gwimong/repo-cloner/issues)에서 양식을 사용하세요.

문서·폴더 구성은 [Ruff](https://github.com/astral-sh/ruff)의 문서/기여 분리,
[yt-dlp](https://github.com/yt-dlp/yt-dlp)의 목차·명령 옵션·예제 중심 설명,
[Textual](https://github.com/Textualize/textual)의 사용자·개발 문서 구분을 참고했습니다.
이 프로젝트의 규모와 표준 라이브러리 기반 실행 방식에 맞게 적용했습니다.

## 라이선스

[MIT](LICENSE). Atlassian, GitHub 또는 GitLab의 공식 도구가 아닙니다.
