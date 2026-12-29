# 문제 해결

Bitbucket Cloud용 API 토큰은 **Create API token with scopes → Bitbucket**을 선택하고,
저장소 목록 조회에 필요한 **`read:repository:bitbucket`** 권한을 명시적으로 지정해 발급하세요.
Admin이나 Write를 선택해도 Read가 자동으로 포함되지 않습니다.
발급 절차는 [공식 API 토큰 생성 안내](https://support.atlassian.com/bitbucket-cloud/docs/create-an-api-token/),
권한 동작은 [공식 REST API 문서](https://developer.atlassian.com/cloud/bitbucket/rest/)를 참고하세요.

| 증상 | 확인할 항목 |
| --- | --- |
| HTTP 401 | 이메일과 토큰의 계정 일치 여부, 만료·폐기 여부, Bitbucket용 scope를 지정해 발급했는지 확인 |
| HTTP 403 | `read:repository:bitbucket` 권한과 계정의 대상 저장소 접근 권한 확인 |
| 조회 성공인데 저장소 0개 | workspace 식별자, 프로젝트 **키와 대소문자**, 접근 가능한 저장소 유무 확인 |
| 목록 조회는 성공하지만 clone 실패 | `protocol`에 맞는 SSH 키 또는 Git HTTPS 인증 설정 확인 |
| `API request timed out` | 응답 지연. 최대 3회 시도 후에도 실패하면 네트워크·VPN·서비스 상태 확인 |
| `API DNS lookup failed` / `API connection failed` | DNS, VPN, 방화벽, 프록시 연결 확인 |
| `API TLS verification/handshake failed` | 사용 중인 Python의 인증서 신뢰 설정과 HTTPS 프록시 확인 |
| `API returned invalid JSON` | API 대신 프록시 로그인 화면이나 오류 페이지가 반환되는지 확인 |

일시적인 연결 실패·응답 시간 초과·HTTP 502/503/504는 1초, 2초 대기 후 재시도하며 최대 3회 요청합니다.
각 요청의 소켓 시간 제한은 60초입니다. 인증·TLS·JSON 오류는 자동 재시도하지 않습니다.

`project`에는 표시 이름 대신 실제 키를 입력합니다. 예를 들어 실제 키가 `SDSP`라면
`sdsp`로 조회했을 때 결과가 없을 수 있습니다. `-i --dry-run`으로 프로젝트 목록을 조회해 선택하면
키를 직접 입력하지 않고도 대상과 저장 경로를 확인할 수 있습니다.


## TUI 및 설정 파일

| 증상 | 해결 방법 |
| --- | --- |
| Workspace listing failed / HTTP 403 | 토큰의 `read:workspace:bitbucket` scope와 계정의 workspace 접근 권한 확인 |
| No accessible Bitbucket workspaces | 토큰 계정의 workspace 소속과 접근 권한 확인 |
| TUI config must contain only username and token | 전체 설정은 `--batch --config batch.json` 또는 `-i --config batch.json`으로 실행 |
| sources must be a nonempty list | batch에는 인증 전용 repositories.json 대신 전체 설정 파일을 지정 |
| requires an interactive terminal | 터미널에서 TUI 실행. 리다이렉션·예약 실행은 `--batch` 사용 |
| Duplicate project folder / Invalid folder name | 같은 표시 이름의 프로젝트를 분리해서 실행하거나 이름 수정. batch는 source.name으로 경로를 직접 구분 가능 |
| 화면이 작아 조작할 수 없음 | 터미널을 61열 × 12행 이상으로 확대 후 키 입력 |
| Git was not found in PATH | Git 설치 후 새 터미널에서 git --version 확인 |
| GitHub 개인 계정을 조직으로 조회해 404 발생 | GitHub 메뉴에서 Personal account 선택. Organization은 실제 조직 식별자만 입력 |
| Permission denied (publickey) | 해당 서비스에 등록된 SSH 키와 SSH agent 설정 확인 |
| Host key verification failed | 서비스가 공개한 지문과 비교하여 로컬 SSH known_hosts 설정 확인 |

## batch 설정 (credentials · layout · submodules)

| 오류 메시지 | 원인과 해결 |
| --- | --- |
| `Cannot read credentials file <경로> (FileNotFoundError)` | 참조한 인증 파일이 없음. 상대 경로는 **batch 파일이 있는 폴더 기준**이므로 위치를 확인하고, 다른 PC라면 그 PC에도 인증 파일을 만듦 |
| `Credentials file is not valid JSON: <경로>` | 인증 파일의 JSON 문법 오류. 주석·끝 쉼표 제거 |
| `Credentials file must contain only username and token: <경로>` | 인증 파일에 다른 필드가 있음. 전체 설정 파일(batch)을 인증 파일로 지정하지 않았는지 확인 |
| `Use either credentials or inline token/username in a source, not both` | 한 source에 `credentials`와 `token`/`username`을 함께 씀. 하나만 남김 |
| `credentials must be a nonempty path string` | `credentials` 값이 비었거나 문자열이 아님 |
| `Folder '<이름>' is already used by another source; use distinct names or layout "source"` | `layout: "project"`에서 두 프로젝트·source가 같은 폴더(대소문자 무시)로 모임. 표시 이름을 바꾸거나 기본 layout 사용 |
| `Project name '<이름>' cannot be used as a folder name; use layout "source"` | 프로젝트 표시 이름에 `/` 등 폴더에 쓸 수 없는 문자가 있음. 기본 layout 사용 |
| `skipArchived is only supported for GitHub sources` | `skipArchived`·`skipForks`는 `github`·`github-user` source에만 지정 |
| `layout must be source or project` / `submodules must be true or false` | 값의 철자·형식 확인. `submodules`는 따옴표 없는 `true`/`false` |
| `Submodule update failed; the main repository is unchanged by this step (...)` | 서브모듈 URL 접근 권한(SSH 키·Git 인증)이나 서브모듈 안의 로컬 변경 확인. 본 저장소의 fast-forward는 이미 끝났을 수 있음 |

## TUI에서 batch 파일 저장

| 메시지 | 원인과 해결 |
| --- | --- |
| `Batch file cannot be saved: Two selected sources use the folder '<이름>'; ...` | 저장할 source 이름이 겹침. 실행은 계속되며 파일만 저장하지 않음. 겹치지 않게 나눠 실행 |
| `Batch file not saved: ...` | 저장 위치의 권한이나 디스크 상태 확인. 실행은 계속됨 |
| 다른 PC에서 GitHub 또는 Bitbucket 인증 실패 | TUI는 한 인증 파일만 쓰므로 저장된 batch의 모든 source가 같은 파일을 가리킴. 서비스별로 `credentials`를 고쳐 다른 파일을 지정 |

## `--status` 결과 해결

| 상태 | 할 일 |
| --- | --- |
| `BEHIND` | batch를 실행하면 fast-forward됨 |
| `AHEAD` | 해당 저장소에서 `git push`. PC를 옮기기 전에 처리 |
| `AHEAD (... unpushed commit(s) on other/local branches: ...)` | 표시된 브랜치를 `git push -u origin <브랜치>`로 올리거나, 필요 없으면 `git branch -D <브랜치>`로 삭제 |
| `WARN (... stash ... only on this PC)` | `git stash list`로 확인 후 `git stash pop`으로 적용해 커밋하거나 `git stash drop`으로 삭제. stash는 push되지 않음 |
| `DIVERGED` | 해당 저장소에서 직접 rebase 또는 merge 후 push. 이 도구는 자동으로 합치지 않음 |
| `MISSING` | batch를 실행하면 clone됨 |
| `SKIP (working tree or index has local changes)` | 변경을 커밋·stash하거나 되돌림 |
| `SKIP (remote URL does not exactly match ...)` | 사유 끝의 `this clone uses <URL>`이 이 clone의 원격 주소. 저장소 이름을 바꿨거나 옮겼다면 이 주소가 예전 것. 필요하면 `git remote -v`로 확인. SSH/HTTPS 형식이나 끝의 `.git` 차이도 다른 주소로 봄. batch의 `protocol`과 맞추거나 `git remote set-url` |
| Bitbucket Cloud 저장소가 모두 `SKIP (remote URL does not exactly match ...)` | Bitbucket이 SSH clone 주소의 호스트를 `ssh.bitbucket.org`로 바꿨습니다. 예전에 받은 `git@bitbucket.org:...` 저장소는 `git remote set-url origin git@ssh.bitbucket.org:<workspace>/<repo>.git`으로 바꾸세요. 처음 접속하면 호스트 키 확인이 필요합니다(공식 키: `https://bitbucket.org/site/ssh`) |
| `SKIP (HEAD is detached or unborn)` / `SKIP (missing or ambiguous upstream ...)` | 원격 추적 브랜치로 `git switch`하거나 `git branch --set-upstream-to` |
| `SKIP (working tree or index has local changes)`인데 untracked 파일뿐임 | 파일을 커밋·삭제·`.gitignore`에 추가하거나, 설정에 `"allowUntracked": true` ([설정](CONFIGURATION.md#untracked-파일이-있는-저장소-갱신-allowuntracked)) |
| `SKIP (Git refused the fast-forward; an untracked file is probably in the way)` | 원격이 추가한 파일과 같은 경로에 untracked 파일이 있음. 그 파일을 옮기거나 지운 뒤 다시 실행 |
| `Fetch of all branches failed; the current branch step is unaffected (...)` | `"fetchAll": true`의 추가 fetch가 실패함(네트워크·인증 등). `remote.<이름>.tagOpt`가 `--tags`이고 원격에서 옮겨진 태그가 있을 때도 발생(`git config --get remote.origin.tagOpt`로 확인). 현재 브랜치 갱신 결과는 그대로. 원인을 해결하고 다시 실행하거나 해당 저장소에서 `git fetch --prune`으로 확인 |
| `Fetch of all branches not run: a fetch refspec of remote ... writes outside refs/remotes/ (...)` | 그 원격에 로컬 브랜치나 태그로 직접 받는 refspec이 있어 `fetchAll`을 실행하지 않음. 표시된 refspec을 `git config --unset`으로 지우거나, 그 source에 `"fetchAll": false` |
| `WARN (submodules not initialized ...)` | batch를 실행하거나 `git submodule update --init --recursive` |
| `WARN (uses Git LFS but git-lfs is not installed ...)` | git-lfs 설치 후 `git lfs install`, 해당 저장소에서 `git lfs pull` |
| `EXTRA` | 필요한 저장소면 batch 설정에 추가하고, 아니면 직접 정리. 이 도구는 지우지 않음. 최상위 폴더가 EXTRA면 예전 layout·source 이름으로 받은 폴더인지 확인. `uncommitted changes`·`unpushed commit(s)`·stash가 함께 나오면 이 PC에만 있는 작업이므로 PC를 옮기기 전에 push하거나 옮겨 둠. `shares history with <저장소>`가 나오면 원격에서 이름이 바뀌거나 옮겨져 새 이름으로 다시 받은 저장소의 옛 폴더이거나 같은 저장소의 두 번째 복사본일 가능성이 큼. 이 PC에만 있는 작업을 새 폴더로 옮긴 뒤 옛 폴더를 직접 정리. 새 이름이 아직 `MISSING`이면 `--status --fetch`에서만 `..., which is not cloned yet (old name?)`로 표시됨 |
| `fetch failed (...); comparison uses the last fetch` | `--status --fetch`에서 해당 저장소의 fetch 실패. 네트워크·Git 인증을 확인. 비교 결과는 마지막 fetch 기준 |
| `Another repo-cloner run is using ...` | 같은 저장 경로에서 다른 실행이 진행 중. 끝난 뒤 다시 실행. 예약 실행이 자주 겹치면 실행 간격을 늘림 |
| `Top-level check skipped: a listing failed ...` | 조회 실패 원인(인증·네트워크)을 해결한 뒤 다시 실행하면 최상위 검사도 수행 |
| `PARTIAL` | 실패한 clone이 남긴 `.clone-*` 임시 폴더. 내용 확인 후 삭제하고 다시 실행 |
| `HEAD names a commit that cannot be read` (`ERROR`, batch는 `FAIL`) | 저장소가 손상되어 현재 커밋을 읽을 수 없음. 해당 폴더에서 `git fsck`로 확인. 작업 파일과 push하지 않은 작업(다른 브랜치·stash)을 먼저 백업한 뒤 다른 폴더에 다시 clone. 이 도구는 손상된 저장소를 고치거나 지우지 않음 |
| `ERROR` | 표시된 Git 오류 확인. `git status`가 해당 폴더에서 정상 동작하는지 확인 |

`--status`는 fetch하지 않으므로 BEHIND·AHEAD는 마지막 fetch 기준입니다. 최신 원격과 비교하려면 먼저 batch를 실행하세요.

오류를 보고할 때 OS, Python/Git 버전, 실행 명령, 비밀 값을 지운 설정과 로그를 첨부하세요.
username, token, 인증 헤더, 개인 키는 포함하지 마세요.


## SSH 호스트 확인에서 멈춘 것처럼 보일 때

`Are you sure you want to continue connecting (yes/no/[fingerprint])?`는 GitHub 서버의 SSH 호스트 키를
아직 신뢰 목록에 등록하지 않아 SSH가 답변을 기다리는 상태입니다. API 토큰 인증과는 별개입니다.
TUI 실행에서는 이 질문을 기다리지 않고 해당 저장소를 실패로 처리하며 `AUTH / SSH SETUP REQUIRED`를 표시합니다.
기존 batch/-i에서는 Git의 질문이 그대로 나타날 수 있습니다.

같은 실행 계정과 Git이 사용하는 SSH 환경에서 별도로 다음 명령으로 확인하세요.

```bash
ssh -T git@github.com
```

표시된 지문을 [GitHub 공식 호스트 키 지문](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)과
비교하고 일치할 때 승인합니다. 정상 인증 뒤에도 GitHub의 이 테스트 명령은 셸 접근을 제공하지 않으므로 종료 코드 1일 수 있습니다.
설명은 [공식 SSH 연결 테스트](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/testing-your-ssh-connection)를 참고하세요.
Windows에서는 Git 내장 SSH와 Windows OpenSSH가 다를 수 있으므로 Git의 core.sshCommand, GIT_SSH_COMMAND 및 SSH 경로를 확인하세요.
암호화된 개인 키는 실행 전에 SSH agent에 준비하고 HTTPS는 Git Credential Manager에서 인증을 준비하세요.

10초 이상 출력이 없는 경우 대시보드는 마지막 출력 이후 시간을 표시합니다. 출력이 없다는 이유만으로
인증 대기라고 단정하지 않습니다. 네트워크·서버·사용자 정의 credential helper 지연도 가능하며 Q로 중단할 수 있습니다.

[README로 돌아가기](../README.ko.md)
