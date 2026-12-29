# 안전한 갱신과 데이터 보호

결과는 실행 전 대상 표의 경로에 저장됩니다. batch의 여러 프로젝트 형식에서는 source 이름 아래에
프로젝트 키 폴더가 추가됩니다. TUI는 프로젝트 표시 이름을 폴더로 사용합니다. 없는 경로는 clone하고,
이미 있는 **일반 디렉터리**는 안전 조건을 모두 만족할 때만 현재 브랜치의 명시적
upstream을 갱신합니다. 별도 `--update` 옵션은 없습니다. 실행 중 같은 저장소나
출력 위치를 다른 프로세스에서 변경하지 마세요. 같은 저장 경로에서 이 도구를 동시에 두 번 실행하는 것은
잠금 파일(`.repo-cloner.lock`)로 막지만, 다른 프로그램의 변경까지 원자적으로 잠그지는 않습니다.

기존 저장소를 갱신하려면 다음 조건이 모두 필요합니다.

- `.git` worktree이며 현재 브랜치에 커밋과 단일 원격 upstream이 있어야 합니다.
- `branch.<현재 브랜치>.remote/merge`가 하나의 원격 `refs/heads/*`를 가리키고,
  원격 fetch refspec에서 실제로 하나의 직접 `refs/remotes/*` tracking ref로
  해석되어야 합니다. 설정에 없는 목적지를 임의로 만들지 않으며 custom tracking
  경로도 안전한 단일 매핑이면 사용할 수 있습니다. detached/unborn HEAD, local
  upstream, 복수/누락/기호식 매핑, 진행 중 merge/rebase/cherry-pick/revert/bisect,
  index 잠금은 건너뜁니다. `HEAD`가 가리키는 커밋을 읽을 수 없으면 손상된 저장소이므로
  건너뛰지 않고 `failed`로 끝내며, fetch도 하지 않습니다.
- 현재 upstream 원격의 fetch URL 하나가 API가 반환한 clone URL과 **엄격히 같은
  형식과 주소**여야 합니다. HTTPS끼리, `ssh://`끼리, SCP형(`git@host:path`)끼리만
  비교합니다. ASCII host 대소문자와 HTTPS 443/SSH 22의 생략만 정규화하며,
  `.git`, 끝 `/`, 경로 대소문자/encoding, SSH 사용자, alias, 식별을 바꾸는
  `insteadOf`, query/fragment/userinfo 차이는 추정하지 않습니다. 다르면
  `skipped`입니다.
  `pushurl`은 비교하지 않습니다.

예를 들어 `https://example.com/org/repo`와
`https://EXAMPLE.com:443/org/repo`는 같은 주소로 보지만,
`https://example.com/org/repo.git`, `ssh://example.com/org/repo`,
`git@example.com:org/repo`, `https://example.com/org/repo/`는 각각 다른
표현이므로 갱신하지 않습니다.
- staged/unstaged/삭제/untracked 파일, dirty submodule, assume-unchanged/
  skip-worktree 인덱스 항목이 없어야 합니다. `"allowUntracked": true`인 저장소는 untracked 파일만 예외로 허용합니다.
  그때도 untracked 파일은 바꾸지 않으며, 갱신이 그 파일을 덮어쓰게 되면 Git이 거부하고 `skipped`로 끝납니다.

조건을 통과하면 현재 upstream 한 개만 목적지 ref 없이 `FETCH_HEAD`로 가져옵니다.
`--refmap=`, `--no-tags`, `--no-prune`으로 다른 branch/tag/tracking ref의 변경을
막으며 서브모듈은 재귀 fetch하지 않습니다(`"submodules": true`면 아래 마지막 단계에서만 갱신). 가져온 단일 커밋을
검증한 뒤 기존 tracking ref가 검사 당시 값일 때만 원자적 비교·교환으로 갱신합니다.
현재 로컬 브랜치는 그 정확한 커밋 ID까지 fast-forward만 수행합니다.
local-only 또는 diverged 커밋은 보존하고 `skipped`로 끝납니다.
원격 이력이 교체되거나 되감겨도 로컬 커밋은 버리지 않습니다. 다만 `skipped`여도
`FETCH_HEAD`와 해당 tracking metadata/OID는 새 원격 상태를 반영할 수 있습니다.
작업 파일, index, 로컬 branch 커밋은 보호됩니다.

`"fetchAll": true`인 저장소는 예외로, 위 단계가 끝난 뒤 `git fetch --prune --no-prune-tags --no-recurse-submodules -- <upstream 원격>`을
한 번 더 실행합니다. 이 명령은 현재 브랜치의 것을 포함해 그 원격의 모든 tracking ref를 원격 상태로 갱신·삭제하고(비교·교환 없이) 새 태그를 만듭니다.
작업 트리 상태 때문에 건너뛴 저장소에서도 실행하지만, upstream 원격의
URL이 위 기준으로 일치하는지 실행 직전에 다시 확인합니다. 그 원격의 fetch refspec 중 `refs/remotes/` 밖에 쓰는 것이 있으면
로컬 branch나 태그가 바뀔 수 있으므로 실행하지 않고 `failed`로 끝냅니다. 태그 정리(`pruneTags`) 설정은 무시합니다([설정](CONFIGURATION.md#모든-브랜치태그-정보-받기-fetchall)).

추가 fetch가 성공하면 batch는 기본 worktree와 모든 linked worktree에서 체크아웃 중인 브랜치를 제외합니다. 이름의 대소문자만 다른 브랜치도 함께 제외합니다.
대상 worktree에 진행 중인 Git 작업이나 잠금이 있거나, 어느 worktree에서든 rebase·bisect가 진행 중이면 다른 브랜치는 하나도 옮기지 않습니다.
이때 HEAD가 detached이거나 linked worktree 폴더가 사라져도 공통 Git 디렉터리에 남은 작업 기록을 확인합니다. worktree 목록 조회에 실패하면 `failed`로 끝냅니다.

나머지 로컬 브랜치는 위와 같은 URL·upstream 검사를 통과하고, 방금 fetch한 원격을 추적하며, 현재 커밋이 추적 브랜치 커밋의 조상일 때만
fast-forward합니다. symbolic ref는 건너뛰고, `git update-ref --no-deref`로 검사한 커밋 ID가 그대로일 때만 로컬 브랜치를 옮깁니다.
그 사이에 바뀐 브랜치는 건너뜁니다. 오류가 나면 이미 옮긴 브랜치 이름을 알리고 되돌리지 않습니다.
이 추가 단계는 작업 파일, index, HEAD, 기존 태그를 바꾸지 않습니다. `--status --fetch`는 로컬 브랜치를 옮기지 않습니다.

갱신 명령은 저장된 hook 설정을 바꾸지 않고 작업 트리 밖의 빈 임시 hook 디렉터리를
사용합니다. 기존 저장소에 실행하는 모든 Git 명령(update와 `--status` 검사)은 `-c core.fsmonitor=false`로
저장소 설정에 적힌 fsmonitor 명령도 실행하지 않습니다. 단, Git LFS 같은 파일 필터(`filter.<이름>.clean`)는
`git status`·fast-forward 때 Git이 실행할 수 있습니다. 필터를 끄면 LFS 저장소가 동작하지 않으므로 막지 않습니다.
신뢰할 수 없는 사람이 만든 폴더를 저장 경로 안에 두지 마세요.

`--dry-run`은 API 목록 조회와 기존 저장소의 로컬 상태 읽기만 수행합니다. fetch, 임시 디렉터리 생성, clone,
저장소 변경은 하지 않습니다. 기존 저장소는 Git 읽기 전용 명령으로 위 조건을 검사해 건너뛸 사유가 있으면 `skipped`,
없으면 `planned`입니다(Git이 없으면 검사 없이 `planned`). `HEAD`의 커밋을 읽을 수 없으면 실제 실행처럼 `failed`입니다. 없는 clone 대상은 `planned`, 파일/심볼릭 링크/junction 같은
명백한 비대상은 `skipped`입니다.

마지막에 저장소당 한 번씩 다음 여섯 개 집계를 표시합니다.
`cloned`, `updated`, `unchanged`, `skipped`, `planned`, `failed`.
목록 조회 실패도 `failed`에 포함하며 한 source의 실패 뒤에도 나머지를 계속
처리합니다. 실패가 있으면 종료 코드 1, 안전하게 건너뛴 경우는 0, 사용자가
선택 중 `q`·입력 종료·Ctrl+C로 중단하면 130입니다. 번호 입력 모드(`-i`)의 실행 확인에서 `n` 또는 Enter를 입력하면
저장소를 변경하지 않고 종료하며, 앞선 조회 실패가 없으면 0, 있으면 1입니다. 실패한 clone은 `.clone-<임의 값>` 임시 폴더를 남길 수
하므로 출력된 경로를 확인한 뒤 원인을 해결하고 다시 실행하세요. 갱신은 stash,
reset, clean, rebase를 하지 않습니다. `"submodules": true`인 저장소만 깨끗한 상태 확인과 fast-forward 뒤
`git submodule update --init --recursive`를 실행하며, 이 단계도 같은 임시 hook 디렉터리를 사용합니다. 갱신용
임시 hook 디렉터리 정리에 실패하면 오류와 해당 절대 경로를 출력하며, 이미 수행된
fast-forward를 되돌리지 않습니다.

clone은 `.clone-<임의 값>` 폴더에서 먼저 실행됩니다. clone 실패 시 해당 경로를 출력하고 재실행 시 다시 시도합니다. 성공 후 최종 폴더로 내용을 옮기는 도중 중단되면 최종 폴더도 불완전할 수 있습니다. 출력된 경로를 확인하고 불완전한 폴더를 정리한 후 다시 실행하세요. 실행 중 같은 출력 위치를 다른 프로세스에서 변경하지 마세요.

API 통신은 HTTPS만 허용하며 인증 정보 보호를 위해 리다이렉트를 따르지 않습니다. 사내 인증서는 운영체제/Python에서 신뢰하도록 설정해야 합니다.

`tokenFrom`으로 GitHub CLI나 Git credential helper에서 읽는 로그인 정보는 그 source가 목록을 조회하는 서비스의 호스트로만 찾고, 그 서비스로만 보냅니다. 설정 파일에서 조회할 호스트를 따로 지정할 수 없으므로
다른 사람이 만든 설정 파일이 저장된 로그인 정보를 다른 서버로 보내게 할 수 없습니다. 같은 이유로 GitHub CLI가 다른 호스트의 로그인으로 답하는 하위 도메인은 거부하고, 환경변수의 GitHub 토큰은 `github.com`을 조회할 때만 전달합니다.
조회는 Git의 입력 요청을 끄고 60초 제한으로 실행하며, 설정에 적힌 임의의 명령은 실행하지 않고, 실행 폴더나 `GIT_DIR`이 가리키는 저장소의 Git 설정은 읽지 않습니다.


TUI 최종 확인에서는 Enter/Y가 실행, N/Esc/Q가 취소입니다. batch는 확인 입력이 없습니다.

[README로 돌아가기](../README.ko.md)
