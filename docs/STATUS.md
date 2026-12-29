# 상태 점검 (`--status`)

[README](../README.ko.md) · [여러 PC에서 같은 구성 만들기](MULTI_PC.md) · [Batch 가이드](BATCH.md) · [문제 해결](TROUBLESHOOTING.md#--status-결과-해결)

`--status`는 batch와 같은 전체 설정 파일을 읽어 **설정과 로컬 폴더를 비교**합니다. 아무것도 바꾸지 않습니다.
PC를 옮기기 전에 이 PC에만 있는 작업을 찾거나, 새 PC가 설정과 맞는지 확인할 때 사용합니다.

```bash
python repo_cloner.py --status --config batch.json
```

## 상태 표

| 상태 | 의미 |
| --- | --- |
| `OK` | 현재 브랜치가 최신 상태 (마지막 fetch 기준) |
| `BEHIND` | 현재 브랜치가 원격보다 뒤처짐. batch가 fast-forward |
| `AHEAD` | **push하지 않은 로컬 커밋** 있음(현재 브랜치 또는 다른 로컬 브랜치). PC를 옮기기 전에 push 필요 |
| `DIVERGED` | 로컬과 원격이 갈라짐. batch는 건너뜀 |
| `MISSING` | 아직 clone하지 않음. batch가 clone |
| `SKIP` | 로컬 변경·URL 불일치·detached HEAD 등. batch가 건너뛰는 사유와 같음 |
| `WARN` | stash가 있음(이 PC에만 있음), linked worktree에 커밋하지 않은 변경, 서브모듈 미초기화, Git LFS를 쓰는데 git-lfs 미설치 등 |
| `EXTRA` | 설정에 없는 Git 저장소, 또는 저장 경로 최상위에 있는데 어떤 source도 쓰지 않는 폴더 |
| `PARTIAL` | 실패한 clone이 남긴 `.clone-*` 임시 폴더 |
| `ERROR` | Git 검사 실패 |

첫 커밋이 없는 브랜치는 `SKIP`입니다. `HEAD`가 가리키는 커밋을 읽을 수 없으면 `ERROR`입니다.
예를 들어 커밋 객체가 사라지면 `HEAD names a commit that cannot be read`로 표시합니다. batch는 이런 저장소를 `failed`로 처리합니다.
한 저장소를 점검하다 오류가 발생해도 그 저장소만 `ERROR`로 표시하고 나머지를 계속 점검합니다.

모든 항목이 `OK`이고 목록 조회 실패가 없으면 종료 코드 0입니다. 텍스트 출력의 마지막 줄은
`--offline`일 때 `In sync locally.`, 그 외에는 `In sync with the configuration.`입니다.
`OK`가 아닌 항목이 있거나 목록 조회에 실패하면 종료 코드 1이며, 마지막 줄은 `Needs attention: see entries other than OK.`입니다.

현재 브랜치 외에 각자의 upstream보다 뒤처진 로컬 브랜치가 있으면 `5 other branch(es) behind upstream: a, b, c, +2 more`처럼
이름을 세 개까지 표시하고 나머지는 개수로 나타냅니다. `fetchAll` 설정과 관계없이 `--offline`에서도 표시하며, `SKIP`에는 붙이지 않습니다.
이 안내만으로는 상태나 종료 코드가 바뀌지 않습니다. `OK`는 그대로 `OK`이고, JSON에서는 기존 `detail`에만 덧붙입니다.

## 네트워크 없이 점검 (`--offline`)

```bash
python repo_cloner.py --status --offline --config batch.json
python repo_cloner.py --status --offline --json --config batch.json
```

`--offline`은 전체 설정 파일에서 점검할 폴더를 정하고, 그 안의 Git 저장소를 두 단계 아래까지 찾습니다.
원격 목록 조회, fetch, `git ls-remote`를 하지 않습니다. `tokenFrom`으로 토큰을 찾거나 인증 파일과 표준 입력을 읽지도 않습니다.
`--status`가 필요하며 `--fetch`와 함께 쓸 수 없습니다.

| 설정 | 탐색을 시작하는 폴더 | 표시 이름 예시 |
| --- | --- | --- |
| source에 별도 `destination`이 있음 | 해당 경로(상대 경로는 설정 파일 기준) | `team/repo1` |
| 별도 경로 없이 `"layout": "project"` | 최상위 `destination` | `Proj A/repo1` |
| 그 외 | 최상위 `destination` 아래의 source 이름 폴더 | `team/repo1` |

같은 실제 경로는 한 번만 점검합니다. 없는 폴더는 건너뛰며, 저장소가 하나도 없으면 빈 결과와 종료 코드 0을 반환합니다.
오프라인 점검에도 설정의 `jobs`(기본값 1, 범위 1~16)가 적용되며, 병렬로 점검해도 결과는 저장소를 찾은 순서대로 표시합니다.
발견한 저장소는 설정의 이름 필터와 관계없이 점검합니다. 원격 목록과 비교해야 알 수 있는 `MISSING`·`EXTRA`와 원격 URL 불일치는 보고하지 않습니다.

현재 브랜치는 마지막 fetch 때의 upstream과 비교합니다. upstream이 없으면 `no upstream`으로 표시합니다.
다른 브랜치에만 있는 push하지 않은 커밋, stash, linked worktree의 변경도 확인합니다.
`allowUntracked`를 켜도 추적하지 않는 파일은 로컬 변경으로 간주해 `SKIP`으로 표시합니다.
detached HEAD, 첫 커밋이 없는 저장소, rebase 등 Git 작업이 진행 중인 저장소도 사유와 함께 `SKIP`으로 표시합니다.

`--json`을 더하면 `"offline": true`가 들어갑니다. `ERROR`를 제외한 각 항목에 `localWork`가 표시되며,
`inSync`는 발견한 저장소가 모두 `OK`인지 나타냅니다. 일반 `--status`와 `--status --fetch`에서는 `"offline": false`입니다.

## 원격의 최신 커밋까지 비교 (`--fetch`)

`--status`는 fetch하지 않으므로 원격의 최신 커밋은 반영하지 않습니다. 원격 목록 조회에는 batch와 같은 API 인증이 필요합니다.
원격의 최신 커밋까지 비교하려면 `--fetch`를 더합니다. 기본값에서는 현재 브랜치의 upstream만 fetch하며,
batch가 건너뛸 저장소(로컬 변경, URL 불일치 등)는 fetch하지 않습니다.
`"fetchAll": true`인 저장소는 다른 원격 브랜치와 새 태그 정보도 받으며, 로컬 변경으로 건너뛰는 저장소도 원격 URL이 일치하면 받습니다([설정](CONFIGURATION.md#모든-브랜치태그-정보-받기-fetchall)).
`--status --fetch`는 `fetchAll`을 켜도 작업 트리와 로컬 브랜치를 바꾸지 않습니다.

설정의 [`jobs`](BATCH.md#동시에-여러-저장소-처리-jobs)(기본값 1, 범위 1~16)로 동시에 fetch할 저장소 수를 정합니다.
여러 저장소를 동시에 fetch할 때는 터미널에서도 Git·SSH가 입력을 기다리지 않습니다. 모든 fetch가 끝나면 설정 순서대로 점검하고 결과를 표시합니다.
한 저장소의 fetch가 실패해도 나머지 저장소는 계속 점검합니다. 실패한 저장소는 마지막 fetch 기준으로 비교하고, 결과가 `OK`이면 `WARN`으로 표시합니다.

```bash
python repo_cloner.py --status --fetch --config batch.json
```

## JSON 출력 (`--json`)

```bash
python repo_cloner.py --status --json --config batch.json > status.json
```

`--json`은 결과를 JSON 문서 하나로 표준 출력에 쓰고 진행 줄은 표준 오류로 보냅니다. 다른 스크립트나 알림에서 읽을 때 사용합니다.
문서에는 형식 버전 `version`(현재 1), 저장 경로 `destination`, `offline`, `inSync`, `fetched`, `listingFailed`, `topLevelChecked`, 상태별 개수 `summary`, 항목 목록 `entries`(`state`, `name`, `detail`, `path`, EXTRA 폴더의 `inside`, 같은 역사의 설정 저장소 `sameHistoryAs`)가 들어 있습니다.
종료 코드는 `--json`이 없을 때와 같습니다.

설정에 있는 저장소의 로컬 작업을 집계하면 `entries`의 해당 항목에 `localWork`가 들어갑니다. 로컬 변경으로 `SKIP`된 저장소도 포함합니다.
다음 경우에는 `localWork`를 생략합니다.

- `MISSING`·`ERROR`·`EXTRA`·`PARTIAL` 항목
- `SKIP` 항목 중 대상 경로가 일반 디렉터리가 아니거나 자체 작업 트리의 루트가 아닌 경우
- 상태를 판정한 뒤 추가 집계를 완료하지 못한 경우(상태와 관계없이 생략)

`localWork`가 없으면 로컬 작업의 수를 확인하지 못한 것입니다. 각 값을 0으로 간주하지 마세요.

| `localWork` 필드 | 의미 |
| --- | --- |
| `unpushedCommits` | `HEAD`의 커밋 중 upstream의 원격 추적 브랜치에 없는 커밋 수. `SKIP` 등으로 비교할 브랜치를 확인하지 못하면 어느 원격 추적 브랜치에도 없는 커밋만 셉니다. |
| `otherBranchCommits` | 다른 로컬 브랜치의 커밋 중 `HEAD`와 모든 원격 추적 브랜치에서 도달할 수 없는 커밋 수. 여러 브랜치에 있는 같은 커밋은 한 번만 셉니다. |
| `changedFiles` | 추적하지 않는 파일을 포함한 `git status --porcelain=v1 -z --untracked-files=normal` 항목 수. 이름을 바꾼 파일은 하나로 셉니다. |
| `stashes` | 저장소의 stash 항목 수 |
| `dirtyWorktrees` | 커밋하지 않은 변경이 있는 linked worktree 수 |

## 이 PC에만 있는 작업과 EXTRA

다른 로컬 브랜치의 커밋은 어느 원격 추적 브랜치(마지막 fetch 기준)에도 없을 때만 push 안 한 것으로 봅니다. 커밋 없이 만든 브랜치는 push 안 한 작업으로 표시하지 않습니다.
`SKIP` 저장소에도 다른 브랜치의 push 안 한 커밋과 stash가 있으면 사유 뒤에 함께 표시합니다.
EXTRA는 source 폴더 안의 저장소와, 저장 경로 바로 아래 폴더 중 어떤 source도 쓰지 않으면서 Git 저장소가 있는 폴더(두 단계 안)를 표시합니다.

- 커밋하지 않은 변경, 어느 원격에도 없는 커밋, stash가 있으면 함께 표시합니다. 설정에 없는 저장소는 다른 PC에 없을 가능성이 높기 때문입니다.
  폴더가 EXTRA일 때는 그런 저장소만 바로 아래 줄에 따로 나열합니다(집계의 `extra`는 폴더 하나로 셉니다).
- 이 PC에 있는 설정 저장소 하나와 같은 역사(같은 최초 커밋)를 가지면 `shares history with <source>/<저장소> (old name or a second copy?)`를 덧붙입니다.
  원격에서 이름이 바뀌거나 옮겨진 저장소를 batch가 새 이름으로 받은 뒤 남은 옛 폴더일 때가 많습니다. 최상위 폴더 안의 그런 저장소는 로컬 작업이 없어도 아래 줄에 나열합니다.
  같은 역사의 설정 저장소가 둘 이상(fork와 원본 등)이면 표시하지 않습니다. 상태·종료 코드·remote·폴더는 바꾸지 않습니다.
- 새 이름을 아직 받지 않아 `MISSING`인 저장소와는 `--fetch`를 줄 때만 연결합니다. 위 방법으로 설명되지 않는 EXTRA 저장소가 있으면 `MISSING` 저장소의 원격에 브랜치·태그가 가리키는 커밋만 묻고(`git ls-remote`, 내려받지 않음),
  EXTRA 저장소가 그 커밋 중 하나를 이미 가지고 있으면 `shares history with <source>/<저장소>, which is not cloned yet (old name?)`를 덧붙입니다.
  옛 폴더가 원격의 모든 브랜치·태그보다 오래되었으면(마지막 fetch 뒤 전부 새 커밋으로 바뀐 경우) 연결하지 못합니다. batch로 새 이름을 받은 뒤 다시 `--status`를 실행하면 위 방법으로 표시됩니다.
  이 조회는 터미널에서도 인증 프롬프트를 띄우지 않고, 응답하지 않는 원격은 건너뜁니다. partial clone인 EXTRA 저장소는 조회 대상에서 뺍니다(없는 객체를 묻는 것만으로 내려받을 수 있기 때문입니다).
- 설정 저장소의 linked worktree(`git worktree add`)는 저장 경로 안에 있어도 EXTRA로 보지 않습니다. 대신 어디에 있든 커밋하지 않은 변경이 있으면 원래 저장소 줄에 `WARN`으로 경로와 함께 표시합니다.
- 저장소가 없는 일반 폴더와 `.`으로 시작하는 폴더는 표시하지 않습니다. name 필터로 제외한 저장소가 source 폴더에 있으면 EXTRA로 표시됩니다.

목록 조회가 실패한 source가 있으면 최상위 검사는 건너뜁니다(어떤 폴더가 설정에 속하는지 확실하지 않기 때문입니다).
