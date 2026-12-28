# 설정 파일 레퍼런스

[README](../README.ko.md) · [batch 실행](BATCH.md) · [JSON 예제](../examples/README.md)

## 두 가지 설정 형식

| 구분 | TUI (기본) | batch / 번호 입력 모드 |
| --- | --- | --- |
| 권장 파일 | repositories.json | batch.json |
| 최상위 필드 | username, token(또는 token 대신 tokenFrom)만 허용 | credentials, destination, protocol, layout, submodules, allowUntracked, fetchAll, jobs, sources |
| 인증 위치 | 최상위 | 참조한 인증 파일 또는 sources의 각 항목 |
| 작업 대상·경로 | TUI에서 입력·선택 | 파일에서 읽음 |
| 저장·파일 병합 | 선택하면 batch 파일로 저장 | `credentials`로 지정한 인증 파일만 읽음 |

JSON 파일은 UTF-8이며 BOM이 있어도 읽습니다. 주석과 trailing comma는 허용하지 않습니다.
batch·`-i`·`--status`는 아래에 문서화되지 않은 필드를 시작할 때 거절합니다(`Unknown configuration field 'fetchall'; did you mean 'fetchAll'?`). 최상위, source, 직접 URL의 저장소 항목 모두 해당하며, 다른 provider에서만 쓰는 필드(예: `gitlab` source의 `organization`)도 거절합니다. 오타가 조용히 무시되지 않게 하기 위해서입니다.

## TUI 인증

```json
{"username": "you@example.com", "token": "YOUR_TOKEN"}
```

Bitbucket Cloud는 두 값을 Basic 인증에 사용합니다. GitHub·Bitbucket Server TUI는 token만 Bearer 인증에 사용합니다.
token만 있으면 Bearer 인증, `{}`는 익명 조회·직접 URL 용도입니다. username만 있으면 오류입니다.
지정한 값은 비어 있지 않은 문자열이어야 하며 제어 문자를 넣을 수 없습니다.

## Batch 최상위 필드

| 필드 | 형식 / 기본값 | 설명 |
| --- | --- | --- |
| `credentials` | 문자열 / 없음 | 모든 source의 기본 인증 파일 경로. 설정 파일 기준 상대 경로, `~` 지원 |
| `destination` | 문자열 / `./clones` | 설정 파일 기준 저장 루트. CLI --destination이 우선 |
| `protocol` | `ssh` 또는 `https` / `ssh` | API provider의 clone URL 형식 |
| `submodules` | `true` / `false` / `false` | 서브모듈 초기화 기본값. source별 `submodules`가 우선 |
| `allowUntracked` | `true` / `false` / `false` | untracked 파일만 있는 저장소도 갱신. source별 값이 우선 ([아래](#untracked-파일이-있는-저장소-갱신-allowuntracked)) |
| `fetchAll` | `true` / `false` / `false` | 모든 원격 브랜치와 새 태그를 받고, batch에서는 체크아웃하지 않은 로컬 브랜치도 조건에 따라 fast-forward. source별 값이 우선 ([아래](#모든-브랜치태그-정보-받기-fetchall)) |
| `jobs` | 정수 1~16 / `1` | 동시에 처리할 저장소 수. 2 이상이면 Git이 입력을 묻지 않음 ([batch 가이드](BATCH.md#동시에-여러-저장소-처리-jobs)) |
| `layout` | `source` 또는 `project` / `source` | 저장 폴더 규칙. `project`는 TUI와 같은 경로 ([batch 가이드](BATCH.md#tui와-같은-경로-쓰기-layout-project)) |
| `sources` | 비어 있지 않은 객체 배열 / 필수 | 순서대로 실행할 연결 및 대상 |

## Source 공통 필드

| 필드 | 형식 | 설명 |
| --- | --- | --- |
| `name` | 필수 문자열 | 저장 폴더 이름. source 간 대소문자를 무시하고 고유해야 함 |
| `provider` | 필수 문자열 | github, github-user, gitlab, bitbucket-cloud, bitbucket-server, git |
| `destination` | 선택 문자열 | 이 source의 저장소를 직접 담을 폴더. 최상위 destination과 source 이름 폴더 대신 사용 ([아래](#source별-저장-경로-destination)) |
| `include` | 문자열 배열 / `[]` | 저장소 이름 glob. 빈 목록이면 전체 후보 |
| `exclude` | 문자열 배열 / `[]` | 저장소 이름 glob. include보다 우선 |
| `credentials` | 선택 문자열 | 이 source만 쓸 인증 파일 경로. 최상위 credentials보다 우선 |
| `submodules` | 선택 `true`/`false` | 이 source의 서브모듈 초기화 여부. 최상위 값보다 우선 |
| `allowUntracked` | 선택 `true`/`false` | 이 source의 untracked 허용 여부. 최상위 값보다 우선 |
| `fetchAll` | 선택 `true`/`false` | 이 source의 모든 브랜치·태그 정보 수신과 다른 로컬 브랜치의 fast-forward 여부. 최상위 값보다 우선 |
| `skipArchived` | 선택 `true`/`false` / `false` | GitHub·GitLab 전용. 보관(archived)된 저장소 제외 |
| `skipForks` | 선택 `true`/`false` / `false` | GitHub·GitLab 전용. fork한 저장소 제외 |
| `token` | 선택 문자열 | 실제 API 토큰. 환경변수 이름이 아님 |
| `username` | 선택 문자열 | token과 함께 있으면 Basic 인증. token 없이 단독 사용 불가 |
| `tokenFrom` | 선택 `"gh"` / `"git-credential"` | token 대신, 토큰을 읽어 올 곳. token과 함께 쓸 수 없음([아래](#토큰을-파일에-두지-않기-tokenfrom)) |

batch의 기존 API provider는 두 인증 필드가 있으면 Basic, token만 있으면 Bearer 인증입니다.
`github-user`는 token이 필수이며 username 유무와 관계없이 Bearer 인증을 사용합니다.
GitHub·Bitbucket Server PAT 예제는 username 없이 token만 지정합니다. 직접 URL provider는 API 인증을 사용하지 않습니다.
`tokenEnv`, `usernameEnv`, `.env` 기반 API 인증은 지원하지 않습니다.

## 인증 파일 참조 (`credentials`)

batch 파일에 토큰을 넣지 않으려면 TUI와 같은 형식(username·token만 있는 JSON)의 파일을 참조합니다.

```json
{
  "credentials": "./repositories.json",
  "destination": "./clones",
  "sources": [
    {"name": "관제 시스템", "provider": "bitbucket-cloud", "workspace": "YOUR_WORKSPACE", "project": "CONTROL"},
    {"name": "my-org", "provider": "github", "organization": "YOUR_ORGANIZATION", "credentials": "~/secrets/github.json"}
  ]
}
```

- 참조한 파일의 값은 TUI와 같은 규칙으로 적용합니다. token은 모든 API provider에, username은 Bitbucket Cloud에만 사용합니다.
- 우선순위: source의 `token`/`username` 직접 지정 또는 source `credentials` → 최상위 `credentials`.
- 한 source에 `credentials`와 `token`/`username`을 함께 쓰면 오류입니다. `git` provider는 인증 파일을 읽지 않습니다.
- 파일이 없거나 username·token·tokenFrom 외의 필드가 있으면 시작 단계에서 중단합니다. 오류 메시지에 인증 값은 표시하지 않습니다.

### 표준 입력으로 인증 값 전달

`"credentials": "-"`는 파일 대신 **표준 입력**에서 같은 형식의 JSON(`{"token": "..."}` 또는 username·token)을 한 번 읽습니다.
다른 스크립트가 토큰을 파일에 쓰지 않고 넘길 때 사용합니다. 최상위와 source 어디에 쓰든 같은 입력을 공유합니다.

```bash
printf '{"token": "%s"}' "$(gh auth token)" | python repo_cloner.py --batch --config batch.json
```

- 표준 입력이 터미널이면 오류로 끝납니다. `-i`와 TUI는 표준 입력으로 답을 받으므로 함께 쓸 수 없습니다.
- 표준 입력을 쓰는 실행은 터미널 없이 실행한 batch로 취급되어 Git·SSH가 입력을 묻지 않습니다([batch 가이드](BATCH.md#자동화와-로그)).
- 환경변수나 설정에 적은 임의의 명령으로 토큰을 읽는 방식은 지원하지 않습니다. GitHub CLI와 Git credential helper는 [`tokenFrom`](#토큰을-파일에-두지-않기-tokenfrom)으로 읽습니다.

TUI 확인 화면 다음에 `Save batch file`을 선택하면 이 형식의 batch 파일을 자동으로 만듭니다.
저장 범위는 둘 중 하나를 고릅니다.

| 범위 | API source | 직접 URL source |
| --- | --- | --- |
| 지금 고른 저장소만 | 고른 이름을 `include`에 고정 | 고른 URL만 `repositories`에 기록 |
| 프로젝트·계정 전체 | `include` 없음. 나중에 생긴 저장소도 포함 | TUI에서 입력한 URL 전체 기록 |

include 이름의 `*`, `?`, `[`는 glob이 아닌 문자로 처리되도록 `[*]`처럼 기록합니다.

### 토큰을 파일에 두지 않기 (`tokenFrom`)

0.8.0 다음 버전부터, `token`을 적는 자리(인증 파일, 표준 입력 JSON, source)에 `token` 대신 `tokenFrom`을 적으면 실행할 때 그곳에서 토큰을 읽습니다.
파일에 비밀 값이 남지 않으므로 batch 파일과 인증 파일을 그대로 dotfiles에 둘 수 있습니다.

```json
{
  "destination": "~/Documents/Git",
  "sources": [
    {"name": "my-account", "provider": "github-user", "tokenFrom": "gh"},
    {"name": "관제 시스템", "provider": "bitbucket-cloud", "workspace": "YOUR_WORKSPACE", "project": "CONTROL",
     "tokenFrom": "git-credential"}
  ]
}
```

| 값 | 읽는 방법 | 조건 |
| --- | --- | --- |
| `"gh"` | `gh auth token --hostname <호스트>` | `github`, `github-user` 전용. GitHub CLI로 로그인(`gh auth login`)되어 있어야 함 |
| `"git-credential"` | `git credential fill` (Git에 설정된 credential helper) | 모든 API provider. 해당 호스트의 로그인 정보가 저장되어 있어야 함 |

- **조회하는 호스트는 provider가 정합니다.** `github`·`github-user`는 `github.com`(`apiUrl`을 바꾸면 그 호스트), `gitlab`·`bitbucket-server`는 `baseUrl`의 호스트, `bitbucket-cloud`는 `api.bitbucket.org`입니다.
  설정에서 다른 호스트를 지정하는 방법은 없습니다. 그래서 공유받은 설정 파일이 이 PC에 저장된 로그인 정보를 다른 서버로 보내게 할 수 없습니다.
  URL의 호스트는 영문·숫자·`.`·`-`로 된 이름(필요하면 `:포트`)이어야 합니다. `user@` 형태, 퍼센트 인코딩, IPv6 주소는 거부합니다. 조회하는 이름과 실제로 접속하는 이름이 달라질 여지를 없애기 위해서입니다.
  GitHub CLI는 `github.com`과 `ghe.com` tenant의 하위 도메인에 대해서도 그 호스트의 로그인으로 답합니다. 그래서 이 계열에서는 `github.com`·`api.github.com`, `<tenant>.ghe.com`·`api.<tenant>.ghe.com`만 받고 다른 하위 도메인은 거부합니다.
- 읽은 값은 직접 적은 `token`과 똑같이 쓰입니다. `git-credential`이 돌려준 사용자 이름은 Bitbucket Cloud에서만 `username`으로 쓰고(Basic 인증), 사용자 이름이 Bitbucket의 Access Token용 Git 사용자 이름인 `x-token-auth`이면 저장된 이름이든 직접 적은 이름이든 토큰만 Bearer로 보냅니다.
  한 호스트에 로그인 정보가 여러 개 저장되어 있으면 `username`을 함께 적어 그 이름의 것을 고릅니다. 인증 파일에 적은 `username`은 모든 provider에서 고르는 데 쓰이고, API 인증에는 위 규칙대로 Bitbucket Cloud에서만 쓰입니다. source에 직접 적은 `username`은 고르는 데에도, 기존 규칙대로 API 인증(Basic)에도 쓰입니다.
- 조회는 Git과 Git Credential Manager의 입력 요청을 끄고 실행합니다(`GIT_TERMINAL_PROMPT=0`, `GCM_INTERACTIVE=never`). 저장된 값이 없으면 호스트 이름과 함께 오류로 끝나고, gh와 Git이 낸 출력은 표시하지 않습니다.
  60초 안에 답이 없으면 gh/Git과 그것이 실행한 helper까지 종료하고 오류로 끝납니다. 브라우저 로그인이나 비밀번호 관리자 잠금 해제처럼 helper가 직접 띄우는 창은 막지 못합니다.
  Git Credential Manager는 저장된 값을 그대로 읽기만 하도록 `GCM_PROVIDER=generic`으로 호출합니다. 환경변수로 직접 지정한 값이 있으면 그 값을 따릅니다.
- 실행한 폴더가 어떤 저장소 안이어도 그 저장소의 Git 설정(`credential.helper` 등)은 읽지 않습니다. Git이 hook이나 alias에 넘기는 `GIT_DIR` 같은 환경변수도 조회할 때는 지웁니다. 사용자·시스템 설정의 helper만 씁니다.
- 환경변수의 GitHub 토큰은 그 토큰이 속한 호스트에만 씁니다. `GH_TOKEN`·`GITHUB_TOKEN`은 `github.com`을 조회할 때만 gh에 전달하고, `GH_ENTERPRISE_TOKEN`·`GITHUB_ENTERPRISE_TOKEN`은 전달하지 않습니다. gh가 이 값들을 호스트를 가리지 않고 돌려주기 때문입니다. GitHub Enterprise Server는 `gh auth login --hostname <호스트>`로 저장한 로그인을 씁니다.
- 어느 호스트에나 같은 값을 답하도록 직접 만든 credential helper는 여기서도 그렇게 답합니다. Git으로 HTTPS 저장소를 받을 때와 같은 조건입니다.
- 같은 호스트는 한 번의 실행에서 한 번만 조회합니다. `git` provider는 조회하지 않습니다.
- TUI의 인증 파일에도 쓸 수 있습니다(`{"tokenFrom": "gh"}`). provider를 고른 뒤 그 호스트로 조회합니다.

**어떤 로그인 정보가 맞는가**

- GitHub: `gh`가 가장 간단합니다. `git-credential`은 HTTPS로 Git을 쓰면서 Git Credential Manager나 `gh auth setup-git`으로 `github.com` 로그인 정보가 저장된 경우에 맞습니다. SSH만 쓰는 PC에는 저장된 값이 없습니다.
- GitLab: 저장된 값이 `read_api` scope를 가진 토큰이어야 목록을 조회할 수 있습니다.
- Bitbucket Cloud: Git용 로그인 정보(`bitbucket.org`)는 API에 맞지 않으므로 API 토큰을 `api.bitbucket.org`로 한 번 저장합니다. 아래 명령을 실행하고 네 줄과 빈 줄을 입력합니다(입력한 값은 화면에 보이지만 명령 기록에는 남지 않습니다).

  ```text
  $ git credential approve
  protocol=https
  host=api.bitbucket.org
  username=you@example.com
  password=YOUR_API_TOKEN

  ```

  workspace·프로젝트·저장소 Access Token은 `username=x-token-auth`로 저장합니다. 지울 때는 같은 내용을 `git credential reject`에 입력합니다.

## Provider별 필드

| provider | 필수 항목 | 선택 항목 / 범위 |
| --- | --- | --- |
| `github` | `organization` | `apiUrl` 기본 https://api.github.com. GitHub Enterprise API URL 지정 가능 |
| `github-user` | `token` | 토큰 사용자가 소유한 저장소. `apiUrl`은 GitHub와 동일. organization 지정 불가. `affiliation`으로 협업·조직 저장소 포함 가능 |
| `gitlab` | `group` | 그룹 전체 경로(`team` 또는 `team/sub`). `baseUrl` 기본 https://gitlab.com, 자체 서버는 HTTPS 주소 지정. `includeSubgroups`(기본 `false`)로 하위 그룹 포함. `token`은 선택(공개 그룹) |
| `bitbucket-cloud` | `workspace`, `project` 또는 `projects` | workspace 식별자와 정확한 프로젝트 키 |
| `bitbucket-server` | `baseUrl`, `project` 또는 `projects` | HTTPS 서버 주소. context path 포함 가능 |
| `git` | `repositories` | 비어 있지 않은 name·url 객체 배열 |

`-i`는 Bitbucket 프로젝트를 조회해서 선택하므로 project/projects를 생략할 수 있습니다.
batch는 프로젝트 키를 미리 지정해야 합니다. `projects`는 Bitbucket에만 사용할 수 있으며 `project`와 동시에 지정하지 않습니다.
키 목록의 빈 값·중복은 오류입니다. 단일 project와 projects 목록은 저장 경로가 다릅니다.

`github`는 조직 저장소, `github-user`는 인증된 사용자 본인 소유 저장소를 조회합니다.
개인 모드는 공개·비공개 여부와 관계없이 토큰으로 조회 가능한 항목만 표시하며 기본으로는 조직·다른 소유자의 협업 저장소를 제외합니다.
batch와 `-i`에서 `github-user` source에 `"affiliation": ["owner", "collaborator"]`처럼 지정하면 범위를 넓힙니다.
값은 `owner`(본인 소유), `collaborator`(협업자로 초대받은 저장소), `organization_member`(소속 조직의 저장소) 중에서 고릅니다. 생략하면 `owner`입니다.
소유자가 달라도 모두 같은 source 폴더에 저장하므로 이름이 같은 저장소가 둘이면 뒤의 것은 `Duplicate repository destination`으로 실패합니다. `exclude`로 빼거나 source를 나누세요.
소유자가 여럿이면 `layout: "project"`는 쓸 수 없습니다(폴더 하나로 정할 수 없음).
`gitlab`은 batch와 `-i`에서만 쓸 수 있으며(TUI 선택 화면 없음) 그룹의 프로젝트를 조회합니다. 토큰에는 `read_api` scope가 필요합니다.
저장소 폴더 이름은 프로젝트 경로(path)이며, `includeSubgroups`로 받은 하위 그룹 저장소도 같은 source 폴더에 저장하므로 이름이 겹치면 뒤의 것은 실패합니다.
`layout: "project"`에서는 그룹 경로의 마지막 부분이 폴더 이름입니다. 개인 네임스페이스의 프로젝트는 `git` provider로 URL을 직접 지정하세요.
GitHub Projects 보드는 지원하지 않습니다. TUI는 `/user`로 계정명을 확인해 폴더 이름으로 사용하고,
batch는 다른 provider처럼 source.name을 폴더 이름으로 사용합니다.
개인 batch 예제는 [batch.github-user.json](../examples/batch.github-user.json)을 참고하세요.

## source별 저장 경로 (`destination`)

source에 `"destination"`을 지정하면 그 source의 저장소를 `<최상위 destination>/<source 이름>` 대신 **그 폴더 바로 아래**에 받습니다.
한 설정 파일로 서로 다른 위치(예: 개인·회사 폴더)를 함께 관리할 때 사용합니다. 상대 경로는 설정 파일 위치 기준이고 `~`를 쓸 수 있습니다.

```json
{
  "destination": "~/Git",
  "sources": [
    {"name": "me", "provider": "github-user"},
    {"name": "work", "provider": "gitlab", "group": "platform", "destination": "~/Work/platform"}
  ]
}
```

- 위 예에서 개인 저장소는 `~/Git/me/<저장소>`, 회사 저장소는 `~/Work/platform/<저장소>`입니다.
- `projects` 목록은 `<source destination>/<프로젝트 키>/<저장소>`입니다. `layout: "project"`의 폴더 규칙은 이 source에 적용하지 않습니다.
- CLI `--destination`은 최상위 destination만 바꿉니다. source에 지정한 경로는 그대로입니다.
- 두 source가 같은 폴더를 가리키고 저장소 이름이 겹치면 뒤의 것은 `Duplicate repository destination`으로 실패합니다.
- 실제 실행은 source destination마다 잠금 파일을 둡니다. `--status`의 최상위 EXTRA 검사는 최상위 destination만 대상으로 합니다.
- TUI에서는 쓸 수 없습니다.

## untracked 파일이 있는 저장소 갱신 (`allowUntracked`)

기본값에서는 untracked 파일이 하나라도 있으면 그 저장소를 건너뜁니다. `"allowUntracked": true`이면 untracked 파일은 무시하고
나머지 안전 조건(수정·staged 파일 없음, URL 일치, fast-forward만)을 그대로 검사해 갱신합니다. untracked 파일은 건드리지 않습니다.
원격의 새 커밋이 같은 경로에 파일을 추가하면 Git이 덮어쓰기를 거부하므로 그 저장소는 아무것도 바꾸지 않고
`SKIP (Git refused the fast-forward; an untracked file is probably in the way)`로 끝납니다.
`.gitignore`에 있는 파일은 원래부터 검사 대상이 아닙니다. `--status`는 이런 저장소를 `WARN (untracked files exist only on this PC)`로 표시합니다.

## 모든 브랜치·태그 정보 받기 (`fetchAll`)

기본값에서는 기존 저장소의 현재 브랜치 upstream 하나만 받습니다. 다른 브랜치의 새 커밋, 새 브랜치, 새 태그,
원격에서 지워진 브랜치는 로컬에 반영되지 않습니다. `"fetchAll": true`이면 현재 브랜치 단계가 끝난 뒤
`git fetch --prune --no-prune-tags --no-recurse-submodules -- <upstream 원격>`을 한 번 더 실행합니다.

- 받는 것: 그 원격에 설정된 fetch refspec의 모든 원격 추적 브랜치(`origin/*`)와, 받은 커밋을 가리키는 새 태그.
  원격에서 지워진 브랜치의 추적 ref는 정리합니다. 현재 브랜치의 추적 ref(`origin/<현재 브랜치>`)도 건너뛴 저장소를 포함해 원격 상태를 따라갑니다.
- batch는 fetch 뒤 어느 worktree에도 체크아웃되지 않은 로컬 브랜치 중 **같은 원격의 upstream보다 뒤처진 브랜치**를 fast-forward합니다.
  로컬 변경이나 push하지 않은 커밋 때문에 현재 브랜치가 `SKIP`되어도 실행합니다.
- 앞서거나 이력이 갈라진 브랜치, 다른 원격을 추적하는 브랜치, upstream이 없거나 모호한 브랜치, 추적 ref가 사라진 브랜치,
  symbolic ref는 그대로 둡니다. 대상 worktree에 진행 중인 Git 작업이나 잠금이 있거나 어느 worktree에서든 rebase·bisect가 진행 중이면
  fetch만 하고 다른 로컬 브랜치는 모두 그대로 둡니다.
- 이 추가 단계에서 **바꾸지 않는 것**은 작업 파일, index, HEAD, stash, 이미 있는 로컬 태그입니다. 원격에서 태그가 다른 커밋으로 옮겨져도 로컬 태그는 그대로입니다.
- 현재 브랜치의 원격 URL이 다르거나, HEAD가 detached이거나, upstream이 없거나, Git worktree가 아니면 추가 fetch도 실행하지 않습니다.
- 추가 fetch나 다른 브랜치의 fast-forward가 실패하면 해당 저장소를 `failed`로 집계합니다. 이미 끝난 fast-forward는 되돌리지 않습니다.
- 그 원격의 fetch refspec 중 `refs/remotes/` 밖(`refs/heads/*`, `refs/tags/*` 등)에 쓰는 것이 하나라도 있으면 실행하지 않고
  `failed`로 끝납니다. 그런 설정에서는 이 fetch가 로컬 브랜치나 태그를 덮어쓰거나 지울 수 있기 때문입니다.
  `fetch.pruneTags`·`remote.<이름>.pruneTags` 설정은 무시하므로 로컬에만 있는 태그는 지워지지 않습니다.
- `remote.<이름>.tagOpt`가 `--tags`이면 Git이 모든 태그를 받으려 하고, 원격에서 옮겨진 태그가 있으면 덮어쓰기를 거부하며 이 단계가 실패합니다(로컬 태그는 그대로).
- `--dry-run`과 `--fetch` 없는 `--status`는 아무것도 받지 않습니다. `--status --fetch`는 이 설정이 켜진 저장소에서 같은 fetch를 실행하되 로컬 브랜치는 옮기지 않습니다.
- 새로 clone하는 저장소는 원래 모든 브랜치와 태그를 받으므로 차이가 없습니다.

추적 ref가 정리되면, 원격에서 지워진 브랜치(예: squash merge 뒤 삭제된 브랜치)에만 있던 로컬 커밋이 `--status`에서
push 안 한 커밋(`AHEAD`)으로 나타날 수 있습니다. 그 커밋은 실제로 어느 원격 브랜치에도 없으므로, 필요 없으면 로컬 브랜치를 지우세요.

## 서브모듈과 Git LFS

`"submodules": true`이면 clone에 `--recurse-submodules`를 사용하고, 기존 저장소는 안전 검사와 fast-forward(또는 이미 최신 확인)가
끝난 뒤 `git submodule update --init --recursive`를 실행합니다. 작업 트리가 깨끗한 경우에만 이 단계에 도달합니다.
서브모듈 단계가 실패하면 해당 저장소를 `failed`로 집계합니다. 이미 끝난 fast-forward는 되돌리지 않습니다.
서브모듈 URL 접근에도 로컬 Git 인증이 필요하며, `file`·`ext` 같은 프로토콜 허용 여부는 Git 기본 정책을 따릅니다.

Git LFS는 별도 설정이 없습니다. git-lfs가 설치되어 있으면 Git이 clone·checkout 때 자동으로 파일을 받습니다.
루트 `.gitattributes`에 `filter=lfs`가 있는데 git-lfs가 없으면 clone 직후와 `--status`에서 경고합니다.
git-lfs를 설치한 뒤 해당 저장소에서 `git lfs pull`을 실행하세요.

## 직접 URL

```json
{
  "name": "personal",
  "provider": "git",
  "repositories": [
    {"name": "local-folder", "url": "git@github.com:OWNER/REPOSITORY.git"}
  ]
}
```

repositories의 name은 로컬 폴더명이며 URL에서 추측하지 않습니다. 동일 source 안에서 대소문자만 다른 이름도 중복입니다.
HTTPS, ssh://, git@host:path 형식을 지원합니다. 로컬 경로·file://·실행형 remote helper는 지원하지 않습니다.
직접 지정한 URL에는 전역 protocol이 적용되지 않습니다. HTTPS 사용자 정보·비밀번호·토큰을 URL에 넣지 마세요.

## 경로와 이름

source.name, 프로젝트 키, 저장소 폴더명에는 `..`, `/`, `\`, Windows 예약 이름, 끝 점·공백 등을 사용할 수 없습니다.
TUI의 프로젝트 표시 이름도 같은 폴더명 검사를 받습니다. TUI는 표시 이름을 자동 변환하지 않습니다.

| 입력 | 기준 |
| --- | --- |
| JSON destination의 상대 경로 | JSON 파일이 있는 폴더 |
| CLI --destination 상대 경로 | 현재 작업 디렉터리 |
| TUI에서 편집한 상대 경로 | 현재 작업 디렉터리 |
| 절대 경로 | 그대로 사용 |
| `~` | 사용자 홈으로 확장 |
| `$HOME`, `%USERPROFILE%` 문자열 | JSON에서 확장하지 않음 |

설정 파일을 다른 폴더로 옮기면 JSON 상대 destination의 실제 위치도 바뀝니다.
source.name이나 destination을 변경해도 기존 저장소를 자동 이동하지 않습니다.

## 인증 권한과 저장

Bitbucket Cloud TUI workspace 조회에는 `read:workspace:bitbucket`, 저장소·프로젝트 탐색에는 `read:repository:bitbucket`이 필요합니다.
batch는 workspace 목록을 조회하지 않으므로 이 기능을 위해 workspace 읽기 scope를 추가할 필요는 없습니다.
API 토큰의 권한과 계정 자체의 접근 권한을 모두 충족해야 합니다.
Git clone/update 인증은 SSH 키·로컬 Git 자격 증명으로 별도 처리합니다.

루트 repositories.json·batch.json은 Git 제외 대상입니다. 인증을 참조로만 둔 batch 파일은 공유해도 되지만 참조된 인증 파일은 공유하지 마세요. 다른 경로·이름의 개인 설정은 직접 제외하고 파일 접근 권한도 관리하세요.
API는 HTTPS만 허용하고 리다이렉트를 따르지 않습니다. 인증서를 우회하는 옵션은 없습니다.
