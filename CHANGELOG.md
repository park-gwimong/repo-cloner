# 변경 기록

사용자에게 영향을 주는 변경을 기록합니다. 버전은 `repo_cloner/_version.py`의 `__version__`이며 `repo-cloner --version`으로 확인합니다.
버전별 항목은 같은 이름의 Git 태그(`v0.1.0` 등)에 해당합니다.

## Unreleased

## [0.9.2] - 2026-12-30

### 변경

- `HEAD`가 가리키는 커밋을 읽을 수 없는 저장소를 batch가 `skipped` 대신 `failed`로 처리합니다. 이런 저장소가 있으면 종료 코드가 0에서 1로 바뀌며, `--dry-run`에서도 같습니다. 이 저장소에는 `fetchAll`의 추가 fetch도 실행하지 않습니다. 나머지 저장소는 계속 처리합니다. 첫 커밋이 없는 브랜치와 정상적인 detached HEAD는 계속 건너뜁니다.
- 저장소마다 실행하는 Git 명령 수를 줄여, 프로세스 시작이 느린 Windows에서 특히 빨라집니다. 검사 항목, 상태, 종료 코드는 그대로입니다. 변경할 것이 없는 저장소 하나를 기준으로 `--dry-run` 32 → 5개, batch 55 → 19개, `--status` 21 → 6개, `--status --fetch` 59 → 19개, `--status --offline` 12 → 3개입니다.
- `--status --offline`도 `HEAD`가 가리키는 커밋을 읽을 수 없는 `ERROR`의 사유를 `HEAD names a commit that cannot be read`로 표시합니다.

### 수정

- `--status`에서 저장소를 점검하다 예외가 발생해도 해당 저장소만 `ERROR`로 표시하고 나머지를 계속 점검합니다.
- `--status --fetch`에서 저장소를 하나씩 fetch하다 예외가 발생해도 나머지를 계속 점검합니다. 해당 저장소는 `jobs`가 2 이상일 때처럼 마지막 fetch 기준으로 비교합니다.

## [0.9.1] - 2026-12-29

### 변경

- `--status --offline`에서 상태 설명과 `localWork` 집계에 같은 Git 조회 결과를 사용해 점검이 빨라졌습니다.

### 수정

- `--status --offline`으로 저장소를 하나씩 점검할 때 예외가 발생해도 해당 저장소만 `ERROR`로 표시하고 나머지를 계속 점검합니다.
- `--status`에서 상태 판정 후 추가 집계만 실패하면 상태와 설명, 종료 코드를 유지하고 JSON에서 해당 저장소의 `localWork`를 생략합니다.
- `--status`에서 `HEAD`가 가리키는 커밋을 읽을 수 없으면 `ERROR`로 표시합니다. 첫 커밋이 없는 브랜치는 계속 `SKIP`으로 표시합니다.
- `--status --offline`에서 Git 오류로 `HEAD` 조회에 실패하면 `ERROR`로 표시합니다.

## [0.9.0] - 2026-12-28

### 추가

- `"fetchAll": true`이면 batch가 어느 worktree에도 체크아웃되지 않고 같은 원격의 upstream보다 뒤처진 로컬 브랜치도 fast-forward합니다. `--status`는 다른 브랜치가 뒤처졌다는 안내만 덧붙이며, 상태와 로컬 브랜치는 바꾸지 않습니다.
- `--status --fetch`에도 `jobs`를 적용해 여러 저장소를 동시에 fetch할 수 있습니다. 결과는 설정 순서대로 표시합니다.
- `--status --offline`으로 네트워크와 인증 정보 없이 로컬 작업과 마지막 fetch 기준의 차이를 점검합니다. `jobs`로 여러 저장소를 동시에 점검할 수 있습니다. `MISSING`·`EXTRA`와 원격 URL 불일치는 확인하지 않습니다. `--status --json`에는 오프라인 점검 여부를 나타내는 `offline` 필드가 추가됩니다.
- `--status --json`이 설정 저장소별로 push하지 않은 커밋 수(현재 브랜치와 다른 브랜치 구분), 변경된 파일 수, stash 수, 커밋하지 않은 변경이 있는 linked worktree 수를 `localWork`에 표시합니다. 로컬 변경으로 `SKIP`된 저장소도 포함합니다.
- 토큰을 JSON 파일에 적지 않고 이미 보관된 곳에서 읽을 수 있습니다. 인증 파일이나 source에 `token` 대신 `"tokenFrom": "gh"`(GitHub CLI의 `gh auth token`) 또는 `"tokenFrom": "git-credential"`(Git credential helper: Windows 자격 증명 관리자, macOS 키체인 등)을 적습니다. 로그인 정보는 그 source가 조회하는 서비스의 호스트로만 찾으므로 설정 파일이 저장된 값을 다른 서버로 보내게 할 수 없습니다. 조회는 Git의 입력 요청을 끄고 60초 제한으로 실행합니다. TUI의 인증 파일에도 쓸 수 있습니다.
- `--status --fetch`가 원격에서 이름이 바뀐 저장소를 새 이름을 받기 전에도 알려 줍니다. 설정에는 있지만 아직 clone하지 않은(`MISSING`) 저장소의 원격에 브랜치·태그 커밋만 묻고, 설명되지 않은 `EXTRA` 저장소가 그 커밋을 이미 가지고 있으면 `shares history with <저장소>, which is not cloned yet (old name?)`를 덧붙입니다. 아무것도 내려받거나 바꾸지 않으며, `--fetch` 없이는 지금처럼 로컬 정보만 씁니다.

### 변경

- 실행 코드를 최상위 모듈 3개(`repo_cloner`, `repo_cloner_tui`, `repo_cloner_progress`)에서 `repo_cloner` 패키지 하나로 옮김. 설치하면 site-packages에 패키지 하나만 생깁니다. `repo-cloner` 명령, `python -m repo_cloner`, 저장소에서 실행하는 `python repo_cloner.py`는 그대로 동작합니다. CLI가 아니라 Python에서 내부 모듈을 직접 import하던 경우에는 `repo_cloner_tui`·`repo_cloner_progress`가 `repo_cloner.tui`·`repo_cloner.progress`로, `repo_cloner`의 함수가 `repo_cloner.core`로 옮겨졌습니다.
- `--status --dry-run`은 이제 사용법 오류(종료 코드 2)입니다. 이전에는 `--dry-run`을 조용히 무시했고, `--fetch`와 함께 주면 fetch가 그대로 실행되어 "아무것도 하지 않는다"는 뜻으로 오해할 수 있었습니다.
- 태그를 push하면 CHANGELOG의 해당 버전 절을 본문으로 GitHub Release를 만드는 `release` workflow 추가.
- CI에 린트(ruff)와 브랜치 보호용 `passed` 검사 추가. 이슈 양식을 입력 폼으로 바꿈.
- 내부 계획 문서(`docs/superpowers/`)를 저장소에서 제외.

### 문서

- README를 영어(`README.md`, 기본)와 한국어(`README.ko.md`)로 나누고 소개·설치·빠른 시작 중심으로 줄임. TUI 사용법, 여러 PC 구성과 dotfiles 연동, `--status` 상세는 `docs/TUI.md`, `docs/MULTI_PC.md`, `docs/STATUS.md`로 옮김.
- 코드와 맞지 않던 옵션 설명 수정: `--config`·`--destination`이 batch·`-i`·`--status`에서 갖는 의미, `--status`와 `--dry-run`의 관계, `--fetch`·`--json`은 `--status`가 필요함.
- Bitbucket Cloud Access Token(`username` 없이 Bearer)과 계정 API 토큰의 차이, GitHub 개인 계정의 `affiliation`, 실행 뒤에도 남는 `.repo-cloner.lock` 파일 안내 추가.
- 기여 안내를 영어(`CONTRIBUTING.md`)와 한국어(`CONTRIBUTING.ko.md`)로 제공. 보안 정책(`SECURITY.md`)과 행동 강령(`CODE_OF_CONDUCT.md`) 추가.

## [0.8.0] - 2026-12-09

### 변경

- batch·`-i`·`--status`가 문서에 없는 설정 필드를 시작할 때 거절하고 비슷한 이름을 제안. 최상위, source, `git` provider의 저장소 항목이 대상이며 다른 provider 전용 필드도 거절. 지금까지 조용히 무시되던 오타나 남은 필드가 있는 설정은 고쳐야 함.
- 패키지 메타데이터 정리(GitLab 포함 설명, SPDX 라이선스, 분류, 프로젝트 URL). PyPI 배포용 수동 `publish` workflow 추가(설정 전에는 아무것도 올리지 않음).

### 추가

- `--status`가 설정 저장소의 linked worktree를 EXTRA로 표시하지 않고, 커밋하지 않은 변경이 있는 worktree를 원래 저장소 줄에 `WARN`으로 표시(worktree가 저장 경로 밖에 있어도).
- 터미널 없는 batch(그리고 `jobs` 2 이상, `--status --fetch`)가 HTTPS 전송이 60초 동안 멈추면 실패로 끝냄(`GIT_HTTP_LOW_SPEED_LIMIT=1`·`GIT_HTTP_LOW_SPEED_TIME=60`). SSH의 ServerAlive와 같은 역할이며 직접 지정한 값이 있으면 그대로 씀.
- `--status`가 EXTRA 저장소와 같은 역사(같은 최초 커밋)를 가진 설정 저장소를 `shares history with <source>/<저장소>`로 표시. 원격에서 이름이 바뀌거나 옮겨진 저장소의 옛 폴더를 찾는 데 씀. JSON에는 `sameHistoryAs`. 로컬 정보만 쓰며 상태·종료 코드·remote는 바꾸지 않음.

## [0.7.0] - 2026-12-09

### 추가

- `fetchAll`(최상위·source): 기존 저장소에서 upstream 원격의 모든 브랜치 추적 ref와 새 태그를 받고, 원격에서 지워진 브랜치의 추적 ref를 정리. 기본값은 지금처럼 현재 브랜치만 받음. 로컬 브랜치·작업 파일·기존 태그는 바꾸지 않음. `--status --fetch`도 이 설정을 따름.

## [0.6.0] - 2026-12-07

### 추가

- `gitlab` provider(batch·`-i`): GitLab 그룹의 프로젝트를 조회. 자체 서버는 `baseUrl`, 하위 그룹은 `includeSubgroups`. `skipArchived`·`skipForks` 지원.
- source별 `destination`: 그 source의 저장소를 지정한 폴더 바로 아래에 저장.
- `"credentials": "-"`: 인증 JSON을 표준 입력에서 읽음. 토큰을 파일에 쓰지 않고 넘길 수 있음.
- `jobs`(최상위, 1~16): batch와 `-i`에서 저장소를 여러 개 동시에 처리. 기본값 1은 지금과 같은 순차 처리. 2 이상이면 Git·SSH가 입력을 묻지 않음.
- `allowUntracked`(최상위·source): untracked 파일만 있는 저장소도 갱신. 기본값은 지금처럼 건너뜀. 갱신이 untracked 파일을 덮어쓰게 되면 건너뜀. `--status`는 `WARN`으로 표시.
- `github-user` source의 `affiliation`: 협업자로 참여한 저장소(`collaborator`)와 소속 조직 저장소(`organization_member`)도 조회. 기본값은 `owner`.

### 변경

- 원격 URL 불일치 SKIP 사유에 이 clone이 쓰는 주소를 함께 표시(`this clone uses <URL>`).

### 문서

- 안전 정책 문서의 `--dry-run`·동시 실행 설명을 0.5.0 동작에 맞게 수정.

## [0.5.0] - 2026-12-06

### 문서

- README에 dotfiles와 함께 쓰는 방법(토큰 없는 batch 설정, 실행 시 임시 파일로 토큰 전달, 기존 PC 적용 전 `--status` 확인) 추가.
- 문제 해결에 Bitbucket SSH 호스트가 `ssh.bitbucket.org`로 바뀌어 기존 clone이 SKIP되는 경우 추가.

### 추가

- batch가 끝날 때 건너뛰거나 실패한 저장소를 사유·경로와 함께 `Needs attention` 아래에 다시 나열.
- `--status --fetch`: 비교 전에 각 저장소의 upstream을 fetch. batch 갱신과 같은 검사를 거치며 작업 트리와 로컬 브랜치는 바꾸지 않음.
- `--status --json`: 결과를 JSON 문서로 표준 출력에 기록(진행 줄은 표준 오류).
- 같은 저장 경로에서 실행이 겹치지 않도록 실제 실행 중 `.repo-cloner.lock` 잠금을 사용. 이미 실행 중이면 오류로 종료.
- `--status`가 EXTRA 저장소의 커밋하지 않은 변경, 어느 원격에도 없는 커밋, stash를 표시. EXTRA 폴더는 그런 저장소만 아래 줄에 따로 나열.

### 수정

- Windows에서 UTF-8이 아닌 이름의 로컬 브랜치가 있으면 `--status`가 `Git command failed (exit 128)`로 실패하던 문제. 브랜치별 커밋 수를 이름 대신 커밋 ID로 셈.

### 변경

- `--dry-run`이 기존 저장소의 로컬 상태를 읽어(Git 읽기 전용 명령, fetch 없음) 실행 때 건너뛸 사유가 있으면 `SKIP`과 사유를 표시하고 `skipped`로 집계. 지금까지는 모두 `UPDATE?`·`planned`였음. Git이 없으면 이전처럼 검사 없이 `UPDATE?`.
- 표준 입력이 터미널이 아닌 batch(예약 작업, CI)는 Git·SSH가 입력을 기다리지 않고 실패. TUI와 같은 비대화형 설정(`GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`, SSH `BatchMode=yes`·`StrictHostKeyChecking=yes`)을 적용하고, 응답 없는 SSH 호스트에서 멈추지 않도록 `ConnectTimeout=30`·`ServerAliveInterval=15`·`ServerAliveCountMax=4`를 더함. 처음 접속하는 호스트의 키를 SSH 설정으로 자동 수락하던 예약 실행은 키를 미리 등록해야 함.
- 출력이 터미널이 아니면 1초마다 반복하던 진행 줄과 Git 전송 진행률을 출력하지 않음. 저장소마다 시작·결과 줄만 남음.
- `--status`가 다른 로컬 브랜치에만 있는 push 안 한 커밋을 `AHEAD`로, stash를 `WARN`으로 표시. 지금까지는 이런 저장소가 `OK`로 표시됨. `SKIP` 저장소에도 같은 정보를 덧붙임.

## [0.4.0] - 2026-11-29

### 추가

- `--status`가 저장 경로 최상위에서 어떤 source도 쓰지 않는 폴더(Git 저장소가 있는 경우)를 EXTRA로 표시. 조회 실패 시에는 건너뜀.

## [0.3.0] - 2026-11-10

### 추가

- TUI batch 저장 시 범위 선택: 지금 고른 저장소만, 또는 프로젝트·계정 전체(나중에 생긴 저장소 자동 포함).

## [0.2.1] - 2026-11-10

### 수정

- 기존 저장소 검사·update 때 저장소 설정의 `core.fsmonitor` 명령이 실행되던 문제. 모든 Git 명령에 `-c core.fsmonitor=false` 적용.

### 변경

- CI에 Python 3.14 추가.

## [0.2.0] - 2026-11-10

### 추가

- GitHub source `skipArchived`·`skipForks`: 보관·fork 저장소 제외. 선택 화면에 `[archived]`·`[fork]` 표시.

### 변경

- batch 예제가 토큰 대신 `credentials`로 인증 파일을 참조. 중복된 batch.shared-credentials.json 제거.
- 예제가 참조하는 인증 파일(github.json, bitbucket-cloud.json, bitbucket-server.json)을 Git 제외 대상에 추가.
- 문제 해결 문서에 credentials·layout·submodules 오류, batch 저장, `--status` 상태별 해결 방법 추가.
- CI 액션을 Node 24 기반 v7로 올리고 Dependabot으로 액션 버전을 매월 갱신.

## [0.1.1] - 2026-11-10

### 수정

- 저장 경로의 상위 폴더가 링크(macOS `/var` → `/private/var`, Windows junction 등)이면 기존 저장소 update를 항상 건너뛰던 문제.
- 설정 파일 폴더 경로를 실제 경로로 바꾸지 않고 입력한 그대로 사용(macOS `/private/var`, Windows 8.3 짧은 이름이 화면과 저장 경로에 나타나던 문제).
- macOS·Windows CI 실패 해결. CI가 모든 OS 결과를 끝까지 보고하고, 실패한 테스트를 로그인 없이 볼 수 있는 주석으로 남김.

## [0.1.0] - 2026-11-10

첫 배포 버전입니다.

### 추가

- `--version` 옵션과 단일 버전 관리, pipx 설치 안내.
- TUI 선택을 batch 파일로 저장. 토큰 대신 인증 파일 경로를 기록하고, TUI와 같은 폴더 구조를 재현.
- batch `credentials` 필드: 최상위 또는 source별로 username·token 인증 파일을 참조.
- `--status` 모드: 설정과 로컬 상태 비교(읽기 전용, fetch 없음). OK/BEHIND/AHEAD/DIVERGED/MISSING/SKIP/WARN/EXTRA/PARTIAL 표시.
- batch `submodules` 설정: clone 시 서브모듈 포함, 안전한 update 뒤 서브모듈 갱신.
- Git LFS 저장소인데 git-lfs가 없으면 clone 직후와 `--status`에서 경고.
- batch·`-i` `layout: "project"`: TUI와 같은 폴더(프로젝트 표시 이름, 조직·계정명) 사용. 기본값 `source`는 기존 경로 유지.
- TUI 실행 대시보드: 전체 진행률, 현재 저장소·경과 시간, Git 로그, 결과 집계 및 프로세스 트리 취소.
- TUI의 Git/SSH 입력 대기를 비활성화하고 인증·호스트 키 확인 실패를 별도로 안내.
- GitHub 개인 계정 모드: 토큰으로 계정명 자동 확인, 본인 소유 공개·비공개 저장소 조회 및 선택. batch provider는 github-user.
- 기본 키보드 TUI: 저장 경로 편집, 서비스·workspace·프로젝트·저장소 선택.
- Bitbucket Cloud 사용자 workspace 목록 조회 및 페이지 순회.
- 여러 프로젝트 처리, 실행 대상 미리 보기, 진행률 및 결과 집계.
- provider별 examples/, batch·설정·안전·문제 해결 문서, 기여 가이드와 이슈·PR 템플릿.

### 변경

- 기본 실행은 TUI이며 자동화는 `--batch --config batch.json`을 명시.
- TUI 설정은 username·token 전용. 전체 작업 설정은 메모리에서 만들고 저장하지 않음.
- TUI Bitbucket 경로는 프로젝트 표시 이름 아래에 저장소를 배치. batch/-i 기본 경로 규칙은 유지(`layout: "project"`로 TUI와 통일 가능).
- TUI 마지막 Enter는 실행, N/Esc/Q는 취소. 번호 입력 모드의 마지막 Enter는 계속 취소.
- 루트 repositories.example.json은 examples/credentials.json으로 이동.
- 루트 repositories.batch.example.json은 examples/batch.all-providers.json으로 이동.
- 프로젝트와 무관한 gjc-install.ps1 제거.

### 호환성 안내

- 기존 전체 JSON은 별도 파일에 보관하고 `--batch` 또는 `-i`로 실행.
- workspace 자동 조회는 API 토큰에 `read:workspace:bitbucket` scope가 필요.
- TUI와 batch의 저장 경로가 다르므로 기존 저장소를 재사용할 때 미리 보기로 확인.
- 예제 파일을 새 위치에서 직접 실행하면 상대 destination 기준도 바뀜. 복사해서 사용할 것을 권장.
