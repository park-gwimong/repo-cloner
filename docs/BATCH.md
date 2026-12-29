# Batch 모드 가이드

[README](../README.ko.md) · [설정 항목](CONFIGURATION.md) · [예제](../examples/README.md) · [갱신 정책](SAFETY.md)

batch는 JSON에 지정한 source·프로젝트·저장소를 **화면 선택이나 실행 확인 없이 순서대로 처리**하는 모드입니다.
같은 대상을 반복 동기화하거나 예약 작업·CI에서 실행할 때 사용합니다. 별도 백그라운드 서비스는 아니며, 저장소는 기본으로 하나씩 처리합니다([동시에 여러 저장소 처리](#동시에-여러-저장소-처리-jobs)).

## 목차

- [설정 파일 준비](#설정-파일-준비)
- [실행 순서](#실행-순서)
- [프로젝트별 저장 경로](#프로젝트별-저장-경로)
- [여러 프로젝트와 필터](#여러-프로젝트와-필터)
- [진행률과 종료 코드](#진행률과-종료-코드)
- [동시에 여러 저장소 처리](#동시에-여러-저장소-처리-jobs)
- [자동화와 로그](#자동화와-로그)
- [재실행과 제한](#재실행과-제한)

## 설정 파일 준비

TUI의 `repositories.json`은 username·token만 담습니다. batch에는 **전체 작업 설정**이 필요하므로
`--config batch.json`을 명시하세요. `--batch`만 붙여도 기본 파일명이 batch.json으로 바뀌지는 않습니다.
두 파일을 자동으로 합치지는 않지만, batch에 `"credentials": "./repositories.json"`을 쓰면 인증은 그 파일에서 읽습니다.
TUI에서 고른 구성을 batch 파일로 저장하는 방법은 [여러 PC에서 같은 구성 만들기](MULTI_PC.md)를 보세요.

가장 간단한 예제는 API 인증이 필요 없는 직접 URL 방식입니다.

```json
{
  "destination": "./clones",
  "sources": [
    {
      "name": "personal",
      "provider": "git",
      "repositories": [
        {
          "name": "repo-cloner",
          "url": "https://github.com/park-gwimong/repo-cloner.git"
        }
      ]
    }
  ]
}
```

이 내용을 프로젝트 루트의 `batch.json`으로 저장하면 대상은 `clones/personal/repo-cloner`입니다.
Git URL의 접근 권한은 로컬 Git 인증을 사용합니다.

## 실행 순서

```bash
# 1. 조회와 계획만 확인
python repo_cloner.py --batch --config batch.json --dry-run
# 2. 같은 설정으로 실제 실행 (확인 입력 없음)
python repo_cloner.py --batch --config batch.json
# 3. 저장 루트를 이번 실행만 변경
python repo_cloner.py --batch --config batch.json --destination "D:/Git Copies"
```

설치했다면 `python repo_cloner.py` 대신 `repo-cloner`를 사용할 수 있습니다.
macOS/Linux에서는 환경에 따라 `python3`를 사용하세요. 명령 예제는 프로젝트 루트에서 실행합니다.

1. JSON, source 이름, 필터, 프로젝트 목록과 저장 루트를 검사합니다.
2. 각 source의 저장소를 조회합니다. API provider는 모든 페이지를 순회하고 `git` provider는 JSON의 URL 목록을 읽습니다.
3. include/exclude를 적용하고 전체 실행 대상·예상 동작·경로를 표시합니다.
4. 없는 경로는 clone하고 기존 일반 디렉터리는 안전한 갱신 조건을 검사합니다.
5. 처리 결과를 집계하고 종료 코드를 반환합니다.

batch는 workspace나 프로젝트 목록을 찾아 선택하지 않습니다. 설정의 workspace 및 프로젝트 **키**를 사용합니다.
프로젝트 표시 이름을 키 대신 넣으면 기대한 저장소를 찾지 못할 수 있습니다.

GitHub 개인 계정은 [github-user 예제](../examples/batch.github-user.json)를 사용합니다.
`provider: "github-user"`와 token을 지정하면 본인 소유 저장소를 조회하며 organization 필드는 넣지 않습니다.
계정명 입력은 필요 없고 저장 폴더명은 source.name으로 지정합니다. 조직은 기존 provider github를 사용합니다.

`--dry-run`은 폴더를 만들거나 저장소를 바꾸지 않고 fetch도 하지 않습니다. API source는 조회를 위해 네트워크와 인증이 필요합니다.
기존 저장소는 로컬 상태만 읽어 실행 때 건너뛸 사유가 있으면 `SKIP`과 사유를 표시하고 `skipped`로 집계합니다
(로컬 변경, 원격 URL 불일치, detached HEAD, 마지막 fetch 기준으로 push 안 한 커밋 등). Git이 설치되어 있지 않으면 이 검사를 생략합니다.
`HEAD`가 가리키는 커밋을 읽을 수 없는 저장소는 실제 실행과 dry-run 모두 `failed`로 집계합니다. dry-run은 목록에도 `FAIL`로 표시합니다.
`UPDATE?`는 로컬 검사를 통과한 갱신 후보라는 뜻입니다. 원격의 새 커밋과 Git 인증은 실제 실행에서 확인하므로 dry-run 성공이 갱신 성공을 보장하지는 않습니다.

## 프로젝트별 저장 경로

| batch 설정 | 실제 경로 |
| --- | --- |
| Bitbucket 단일 `project` | `<destination>/<source.name>/<repository>` |
| Bitbucket `projects` 목록 | `<destination>/<source.name>/<PROJECT_KEY>/<repository>` |
| GitHub 조직 | `<destination>/<source.name>/<repository>` |
| GitHub 개인 계정 (`github-user`) | `<destination>/<source.name>/<repository>` |
| 직접 Git URL | `<destination>/<source.name>/<repository.name>` |

위 표는 기본값 `"layout": "source"`의 규칙이며 TUI의 `<destination>/<프로젝트 표시 이름>/<repository>`와 다릅니다.

### TUI와 같은 경로 쓰기 (`"layout": "project"`)

최상위에 `"layout": "project"`를 지정하면 batch와 `-i`도 TUI와 같은 폴더를 사용합니다.

| 대상 | `layout: "project"` 경로 |
| --- | --- |
| Bitbucket (`project` / `projects`) | `<destination>/<프로젝트 표시 이름>/<repository>` |
| GitHub 조직 | `<destination>/<organization>/<repository>` |
| GitHub 개인 계정 | `<destination>/<토큰 계정명>/<repository>` |
| 직접 Git URL | `<destination>/<source.name>/<repository.name>` |

```json
{
  "credentials": "./repositories.json",
  "destination": "./clones",
  "layout": "project",
  "sources": [
    {"name": "company", "provider": "bitbucket-cloud", "workspace": "YOUR_WORKSPACE", "projects": ["APP", "OPS"]}
  ]
}
```

- 프로젝트 표시 이름은 저장소 목록 응답에서 읽으므로 추가 API 호출이나 권한이 필요 없습니다. source.name은 로그 표시용 식별자로만 쓰입니다.
- 서로 다른 source나 프로젝트가 같은 폴더(대소문자 무시)로 모이면 뒤쪽 항목을 실패로 처리하고 나머지는 계속합니다.
- 표시 이름에 `/` 등 폴더에 쓸 수 없는 문자가 있으면 해당 프로젝트는 실패합니다. 이때는 기본 layout을 쓰세요.
- 서버에서 프로젝트 이름을 바꾸면 다음 실행부터 새 이름의 폴더에 clone합니다. 기존 폴더는 옮기지 않습니다.
- TUI 실행에는 이 설정이 적용되지 않습니다(TUI는 항상 이 규칙을 씁니다).

기본 layout에서 프로젝트명 바로 아래에 저장하려면 **프로젝트마다 source를 하나씩 만들고 `name`을 프로젝트명으로 설정**하는 방법도 있습니다.

```json
{
  "destination": "./clones",
  "protocol": "ssh",
  "sources": [
    {
      "name": "관제 시스템",
      "provider": "bitbucket-cloud",
      "workspace": "YOUR_WORKSPACE",
      "project": "CONTROL",
      "credentials": "./repositories.json"
    }
  ]
}
```

`credentials`는 username·token만 담은 인증 파일 경로입니다. 대신 source에 `username`·`token`을 직접 넣어도 됩니다.

```text
clones/
└── 관제 시스템/       # source.name
    ├── api/
    └── web/
```

JSON의 상대 destination은 설정 파일 위치 기준입니다. CLI `--destination`은 명령 실행 폴더 기준이며 JSON보다 우선합니다.
생략하면 설정 파일 옆의 `clones`를 사용합니다. `~`는 홈으로 확장하고 `$HOME`·`%USERPROFILE%` 같은 문자열은 확장하지 않습니다.
Windows JSON 경로는 `D:/GitCopies`처럼 슬래시를 사용하면 편합니다.

## 여러 프로젝트와 필터

```json
{
  "destination": "./clones",
  "protocol": "ssh",
  "sources": [
    {
      "name": "company",
      "provider": "bitbucket-cloud",
      "workspace": "YOUR_WORKSPACE",
      "projects": ["APP", "OPS"],
      "credentials": "./repositories.json",
      "include": ["api-*", "web-*"],
      "exclude": ["*-archive"]
    }
  ]
}
```

이 예제는 `clones/company/APP/<repo>`와 `clones/company/OPS/<repo>`에 저장합니다.
`project`와 `projects`는 동시에 사용할 수 없으며 `projects`는 비어 있지 않은 고유한 키 목록이어야 합니다.
여러 source를 배열에 추가하면 다른 계정·서비스도 한 번에 처리합니다. API 인증은 최상위 `credentials`로 한 번에 지정하거나 source마다 지정합니다.

필터는 API 조회 **후** 저장소 이름에 적용합니다. 대소문자를 구분하는 glob이며 `*`, `?`, `[abc]`를 지원합니다.
include가 없거나 `[]`이면 전체가 후보입니다. include에 일치해도 exclude에 일치하면 제외됩니다.

GitHub source는 `"skipArchived": true`로 보관(archived)된 저장소, `"skipForks": true`로 fork한 저장소를 제외할 수 있습니다.
제외한 저장소는 `SKIP [source/repo] (archived)`처럼 사유와 함께 `skipped`에 집계됩니다. Bitbucket source에 지정하면 시작 단계에서 오류입니다.
TUI·`-i` 선택 화면에서는 필터와 관계없이 GitHub 저장소 이름 뒤에 `[archived]`, `[fork]`를 표시합니다.
패턴은 문자열 목록이어야 합니다. 필터 제외는 `skipped`에 포함되며 전부 제외되면 폴더를 만들지 않고 정상 종료합니다.

## 진행률과 종료 코드

```text
Targets: 2 repositories
# | Source / Repository | Action | Destination
1 | company/APP/api-main | CLONE | .../company/APP/api-main
2 | company/OPS/web-admin | UPDATE? | .../company/OPS/web-admin
Progress: 0/2 (0%) RUNNING company/APP/api-main elapsed=0s
Progress: 1/2 (50%) CLONED company/APP/api-main
Progress: 2/2 (100%) UPDATED company/OPS/web-admin
Done: cloned=1 updated=1 unchanged=0 skipped=0 planned=0 failed=0
```

진행률은 **처리 완료한 저장소 수 / 실행 대상 저장소 수**입니다. 실패·건너뜀도 완료 수에 포함합니다.
필터 제외나 source 조회 실패는 대상 분모 밖에서 집계됩니다.

건너뛰거나 실패한 저장소가 있으면 `Done:` 줄 뒤에 사유와 경로를 한 번 더 모아 보여 줍니다. 긴 로그에서 마지막 몇 줄만 보면 됩니다.

```text
Done: cloned=0 updated=3 unchanged=14 skipped=1 planned=0 failed=1
Needs attention (2):
SKIP  company/APP/api-main | working tree or index has local changes | .../company/APP/api-main
FAIL  company/OPS/web-admin | Clone failed (CalledProcessError) | .../company/OPS/web-admin
```

출력이 터미널일 때만 처리 중인 저장소의 경과 시간을 1초마다 다시 출력하고 Git 전송 진행률(`git clone --progress`)을 켭니다.
파일이나 파이프로 보내면 저장소마다 시작·결과 줄만 남습니다.

| 결과 | 의미 |
| --- | --- |
| `cloned` | 새 저장소 복제 완료 |
| `updated` | 기존 저장소 fast-forward 완료 |
| `unchanged` | 이미 원격과 같은 상태 |
| `skipped` | 필터 제외, 경로 비대상, 안전 조건 미충족 등으로 건너뜀 |
| `planned` | dry-run의 clone/update 후보 |
| `failed` | 조회 또는 저장소 처리 실패 |

| 종료 코드 | 의미 |
| --- | --- |
| `0` | 실패 없이 종료. skipped만 있어도 0 |
| `1` | 설정 오류, Git 부재, 조회/처리 실패 등 |
| `2` | argparse가 잘못된 CLI 옵션이나 충돌한 모드 옵션을 거절 |
| `130` | Ctrl+C 등 사용자가 중단 |

처리 중 잡힌 source 조회 오류와 저장소별 오류는 실패로 집계하고 나머지를 계속합니다.
시작 단계의 설정 오류는 실행 자체를 중단합니다. 예기치 않은 내부 오류나 강제 프로세스 종료까지 복구하는 것은 아닙니다.
여러 저장소를 하나의 트랜잭션으로 처리하지 않으므로 일부 실패해도 이미 완료한 clone/update는 남습니다.

## 동시에 여러 저장소 처리 (`jobs`)

최상위에 `"jobs": 4`처럼 지정하면 저장소를 그 수만큼 동시에 처리합니다(1~16, 기본값 1). 저장소마다 수행하는 clone·갱신 절차와 안전 검사는 같습니다.
저장소가 많고 대부분 변경이 없는 반복 동기화에서 효과가 큽니다. 저장소 19개를 갱신하는 실행이 49초에서 `jobs: 6`으로 10초가 된 사례가 있습니다.

```json
{
  "destination": "./clones",
  "jobs": 4,
  "sources": []
}
```

batch에서 `jobs`가 2 이상이면 다음이 달라집니다.

- 터미널에서 실행해도 Git·SSH가 입력을 묻지 않고 실패합니다(터미널 없이 실행한 batch와 같은 설정). 여러 프로세스의 질문을 구분할 수 없기 때문입니다. SSH 키 암호는 미리 ssh-agent에 등록해 두세요.
- 저장소별 `RUNNING` 줄과 Git 전송 진행률을 출력하지 않고, 끝난 순서대로 `Progress: 완료 수/전체` 줄을 출력합니다. 여러 저장소의 줄이 섞일 수 있습니다.
- `Needs attention` 요약은 설정 순서대로 나열합니다.
- Ctrl+C를 누르면 새 저장소를 시작하지 않고, 실행 중이던 Git 명령이 끝나면 종료합니다.
  `--status --fetch`에서도 `jobs`가 2 이상일 때 Ctrl+C를 누르면 새 저장소의 fetch를 시작하지 않고 실행 중인 Git 명령이 모두 끝난 뒤 종료합니다.

[`--status --fetch`](STATUS.md#원격의-최신-커밋까지-비교---fetch)에도 `jobs`가 적용됩니다. 여러 저장소를 동시에 fetch해도 결과는 설정 순서대로 표시합니다.
`--status --offline`에서는 로컬 점검에 적용됩니다. TUI와 `--dry-run`에는 적용되지 않습니다. 호스트가 동시 접속 수를 제한하면 값을 낮추세요.

## 자동화와 로그

batch는 앱의 선택·확인 입력을 없애지만, **Git/SSH의 암호·호스트 키·인증 입력까지 자동 해결하지는 않습니다.**
예약 실행 계정에서 먼저 Git 인증을 준비하세요.

**표준 입력이 터미널이 아니면**(cron, 작업 스케줄러, CI, 다른 프로그램이 실행한 경우) batch는 답할 사람이 없다고 보고
Git이 입력을 기다리는 대신 실패하게 합니다. 해당 저장소는 `failed`로 집계되고 나머지는 계속 처리합니다.

- Git 프로세스의 표준 입력을 닫고 `GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`를 적용합니다.
- 기존 SSH 실행 파일과 옵션은 유지하면서 OpenSSH에는 `BatchMode=yes`·`StrictHostKeyChecking=yes`, PuTTY/plink 계열에는 `-batch`를 더합니다.
  처음 접속하는 호스트는 자동으로 신뢰하지 않으므로 호스트 키를 미리 `known_hosts`에 등록해 두세요.
- OpenSSH에는 `ConnectTimeout=30`, `ServerAliveInterval=15`, `ServerAliveCountMax=4`도 더합니다. 연결이 안 되거나 응답이 약 1분간 끊긴 호스트에서
  멈춰 있지 않고 실패합니다. 전송이 진행 중이면 시간이 오래 걸려도 끊지 않습니다.
- HTTPS에는 `GIT_HTTP_LOW_SPEED_LIMIT=1`, `GIT_HTTP_LOW_SPEED_TIME=60`을 적용해 60초 동안 사실상 아무것도 받지 못한 전송을 실패로 끝냅니다. 두 환경변수를 직접 지정했으면 그 값을 씁니다(Git 설정 `http.lowSpeedLimit`·`http.lowSpeedTime`보다 환경변수가 우선하므로, 설정 파일 값을 쓰려면 환경변수로 지정하세요).
- 자식 프로세스 환경에만 적용하며 전역 Git/SSH 설정은 바꾸지 않습니다. TUI 실행과 같은 정책입니다.

터미널에서 직접 실행하면(출력만 파일로 보내는 경우 포함) 지금까지처럼 Git이 암호를 물을 수 있습니다.
그때도 묻지 않게 하려면 아래 예제처럼 환경변수를 직접 지정하세요.

PowerShell:

```powershell
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'never'
$env:GIT_SSH_COMMAND = 'ssh -o BatchMode=yes'
python repo_cloner.py --batch --config batch.json *> batch.log
$result = $LASTEXITCODE
exit $result
```

macOS/Linux:

```bash
GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never GIT_SSH_COMMAND='ssh -o BatchMode=yes' \
  python3 repo_cloner.py --batch --config batch.json > batch.log 2>&1
result=$?
exit "$result"
```

`exit` 예제는 독립 실행 스크립트용입니다. 터미널에서 직접 시도할 때는 결과 변수를 출력해 확인할 수 있습니다.
로그에는 저장소·프로젝트·경로가 포함되므로 공유 전에 확인하세요.

cron·Windows 작업 스케줄러에는 Python 실행 파일, 스크립트, 설정 파일, destination의 절대 경로를 지정하는 것이 명확합니다.
Git이 실행 계정의 PATH에 있어야 하며 그 계정의 SSH 키·Git Credential Manager 설정이 사용됩니다.
이 도구 자체에는 스케줄러와 Git 명령 전체의 실행 시간 제한이 없습니다(터미널 없는 실행은 응답이 끊긴 연결만 끊습니다). 같은 저장 경로의 실행이 겹치면 잠금으로 나중 실행이 오류로 끝납니다([재실행과 제한](#재실행과-제한)).

## 재실행과 제한

같은 설정으로 다시 실행하면 기존 경로를 검사합니다. clone을 무조건 덮어쓰거나 로컬 변경을 버리지 않습니다.
현재 브랜치는 원격 URL과 upstream, 작업 트리 상태를 확인한 뒤 안전할 때만 fast-forward합니다.
진행 중 Git 작업, 로컬 수정, untracked 파일, 원격 URL 차이는 건너뛰는 사유입니다.
기본값에서는 현재 브랜치의 upstream만 받습니다. `"fetchAll": true`이면 다른 원격 브랜치와 새 태그도 받고,
어느 worktree에도 체크아웃되지 않은 로컬 브랜치가 같은 원격의 upstream보다 뒤처졌으면 fast-forward합니다([설정](CONFIGURATION.md#모든-브랜치태그-정보-받기-fetchall)).
로컬 변경으로 현재 브랜치를 건너뛰어도 다른 브랜치는 갱신할 수 있습니다. 갱신한 이름은 `FAST-FORWARD <경로> other branches: ...` 줄에 표시하며,
저장소 집계는 현재 브랜치의 결과를 따릅니다. 추가 단계에서 오류가 나면 `failed`로 집계합니다.
`stash`, `reset`, `clean`, `rebase`를 실행하지 않습니다. 서브모듈은 기본적으로 초기화하지 않으며 `"submodules": true`로 켤 수 있습니다([설정](CONFIGURATION.md#서브모듈과-git-lfs)).
실행 전후 상태 비교는 `python repo_cloner.py --status --config batch.json`을 사용하세요. `--fetch`를 더하면 원격의 최신 커밋까지 비교하고 `--json`은 결과를 JSON으로 출력합니다([상태 점검](STATUS.md)).

실제 실행은 저장 경로에 `.repo-cloner.lock` 파일로 잠금을 잡습니다. 같은 저장 경로에서 다른 실행이 진행 중이면
`Another repo-cloner run is using ...` 오류로 끝나며 아무것도 바꾸지 않습니다. 예약 실행이 이전 실행과 겹칠 때를 위한 것입니다.
잠금은 프로세스가 끝나면 운영체제가 해제하므로 비정상 종료 뒤에 파일이 남아 있어도 다음 실행을 막지 않습니다. `--dry-run`과 `--status`는 잠금을 잡지 않습니다.

실패한 clone의 임시 폴더는 `.clone-<임의 값>`으로 남을 수 있습니다. 출력된 경로를 확인하고 원인을 해결하세요.
일부 갱신은 skipped여도 FETCH_HEAD나 tracking metadata를 갱신했을 수 있습니다. 정확한 보호 범위는 [안전 정책](SAFETY.md)을 보세요.
이 도구는 전체 refs를 보관하는 mirror/백업 도구가 아니며 로컬 미커밋 변경을 백업하지 않습니다.

같은 전체 설정을 번호 메뉴로 선택해서 실행하려면 다음을 사용하세요.

```bash
python repo_cloner.py -i --config batch.json --dry-run
python repo_cloner.py -i --config batch.json
```

`-i`의 마지막 확인은 `y`가 실행이고 Enter는 취소입니다. TUI의 Enter 실행과 다릅니다.
`--batch`, `-i`, `--tui`, `--status`는 상호 배타적입니다.
