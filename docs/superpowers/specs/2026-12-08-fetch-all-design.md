# `fetchAll`: 모든 원격 브랜치·태그 정보 갱신 (설계)

## 의도

기존 저장소는 현재 브랜치의 upstream 하나만 갱신한다. 그래서 다른 브랜치의 새 커밋, 새 브랜치, 새 태그,
원격에서 지워진 브랜치는 로컬에 반영되지 않는다. 여러 PC에서 저장소들을 "최신 상태"로 맞추려는 사용자는
각 저장소에서 `git fetch --all --prune`을 따로 돌려야 한다. 이를 선택 설정 하나로 대신한다.

## 목표 / 비목표

- 목표: 켠 저장소에서 upstream 원격의 모든 브랜치 추적 ref와 태그를 받고, 원격에서 지워진 브랜치의 추적 ref를 정리.
- 비목표: 현재 브랜치가 아닌 로컬 브랜치의 fast-forward, upstream이 아닌 다른 원격의 fetch, 새 CLI 옵션.
- 반목표: 기본 동작 변경(설정이 없으면 지금과 완전히 같아야 함), 작업 파일·index·로컬 브랜치·stash 변경,
  현재 브랜치 갱신의 검증 절차(FETCH_HEAD 확인, tracking ref 비교·교환) 약화.

## 접근 방식

- **A. 원격 정보만 갱신 (선택됨)**: 추적 ref와 태그만 받는다. 로컬 브랜치는 지금처럼 현재 브랜치만 fast-forward.
  로컬 작업을 잃을 경로가 없고 기존 갱신 코드를 건드리지 않는다. 단점: 다른 로컬 브랜치는 체크아웃 후 직접 당겨야 한다.
- B. 다른 로컬 브랜치도 fast-forward: 편하지만 브랜치마다 upstream·분기·worktree 점유 검사가 필요해 범위가 크다. 기각.
- C. 기존 fetch 명령의 `--refmap=`/`--no-prune`을 조건부로 빼기: 코드가 적지만 현재 브랜치 갱신의 검증된 경로를
  바꾸게 된다. 기각. 대신 그 절차가 끝난 뒤 별도 단계로 실행한다.

## 설계

- 설정: `"fetchAll": true`. `submodules`, `allowUntracked`와 같은 방식으로 최상위와 source에 둘 수 있고 source 값이 우선.
  불리언이 아니면 설정 오류. 기본값 `false`. batch·`-i`·TUI 모두 같은 경로로 적용된다.
- 명령: `git fetch --prune --no-prune-tags --no-recurse-submodules -- <upstream 원격>`. (리뷰 뒤 보강: 태그 정리 설정 무시,
  `refs/remotes/` 밖에 쓰는 refspec이 있으면 실행하지 않고 `failed`, 실행 직전에 원격 URL을 다시 검증.) 원격에 설정된 fetch refspec을 그대로 쓴다.
  태그는 Git 기본 동작(받은 커밋을 가리키는 새 태그만 받음)에 맡긴다. `--tags`를 쓰지 않는 이유: 원격에서 옮겨진
  태그가 있으면 Git이 덮어쓰기를 거부하며 fetch 전체를 실패로 끝내기 때문이다. 기존 로컬 태그는 바꾸거나 지우지 않는다.
  다른 갱신 명령과 같은 임시 hook 디렉터리와 `core.fsmonitor=false`를 쓴다.
- 실행 시점: 현재 브랜치 단계(fetch → 검증 → fast-forward → 선택적 submodule)가 끝난 뒤. 결과가 `updated`,
  `unchanged`, "ahead/diverged" `skipped`일 때 실행한다.
- 건너뛴 저장소: 로컬 변경·진행 중 Git 작업 등으로 `skipped`가 된 경우에도, 현재 브랜치의 upstream 원격이 하나로
  해석되고 그 URL이 설정과 일치하면 실행한다(작업 트리를 건드리지 않으므로). URL 불일치, detached HEAD, upstream 없음,
  Git worktree가 아닌 경우에는 실행하지 않는다. 결과 표시는 원래의 `SKIP` 사유 그대로다.
- 실패: submodule 단계와 같은 관례로 `ClonerError`("Fetch of all branches failed; the current branch step is
  unaffected (...)")를 내어 그 저장소를 `failed`로 집계한다. 이미 끝난 fast-forward는 되돌리지 않는다.
- `--status`: `--fetch`가 있을 때만, `fetchAll`인 저장소에 같은 fetch를 실행한다. 실패하면 기존과 같이 `WARN`
  노트(마지막 fetch 기준으로 비교). `--fetch` 없는 `--status`와 `--dry-run`은 지금처럼 아무것도 받지 않는다.
- 새로 clone하는 저장소는 이미 모든 브랜치·태그를 받으므로 변화 없음.
- 알려 둘 영향: 추적 ref가 정리되면, 원격에서 지워진(예: squash merge 뒤 삭제된) 브랜치에만 있던 로컬 커밋이
  `--status`에서 "push 안 한 커밋"으로 나타날 수 있다. 사실에 맞는 보고이므로 그대로 두고 문서에 적는다.
- 문서: `docs/CONFIGURATION.md`(필드 표 2곳과 절 추가), `docs/SAFETY.md`(다른 ref를 건드리지 않는다는 문단에 예외 명시),
  README(갱신 설명과 `--fetch` 설명), `docs/BATCH.md`, `docs/TROUBLESHOOTING.md`, CHANGELOG Unreleased.
- 테스트: 실제 Git 저장소를 만드는 기존 테스트 방식으로 — 새 브랜치·새 태그 수신, 삭제된 브랜치 추적 ref 정리,
  다른 로컬 브랜치·작업 파일 불변, 설정이 없을 때 기존 동작 유지, 로컬 변경으로 건너뛴 저장소에서도 수신,
  URL 불일치 시 미실행, fetch 실패 시 `failed`, `--status --fetch` 연동, 불리언이 아닌 값 거부.

## 구현자 재량

- 헬퍼 함수 이름과 분리 방식, `Repository` 필드 이름, 건너뛴 저장소의 원격 검증을 `_snapshot`에서 분리하는 방법.
