# `--status`: 이 PC에만 있는 작업 보고 (설계)

## 의도

`--status`는 "이 PC를 떠나도 되는가"에 답해야 한다. 지금은 현재 브랜치만 검사해서, 다른 로컬 브랜치에만 있는
push 안 한 커밋·push한 적 없는 브랜치·stash가 있어도 OK를 보여 준다. 거짓 OK는 기능 부재보다 나쁘다
(경쟁 도구 조사 보고서 결론, 1순위 과제).

## 목표 / 비목표

- 목표: 위 세 경우를 OK가 아닌 상태로 보고. 종료 코드 1.
- 비목표(별도 작업): 선택형 fetch, JSON 출력, worktree 인식, batch 동작 변경.
- 반목표: 새 상태 이름 추가, 어떤 Git 상태든 변경(읽기 전용 유지), fetch.

## 접근 방식

- **A. 기존 상태 재사용 (선택됨)**: 다른 브랜치의 미push 커밋은 `AHEAD`(README의 "PC를 옮기기 전에 push 필요"와
  의미가 같음), stash는 `WARN`. 상태 어휘와 문서 표가 그대로 유지된다. 단점: 원인은 detail을 읽어야 안다.
- B. 새 상태 `LOCAL`: 한눈에 구분되지만 상태가 11개로 늘고 문서·습관이 바뀐다. 기각.

## 설계

- 판정 기준은 브랜치 단위가 아니라 커밋 단위: 어떤 원격 추적 ref에서도 닿지 않는 로컬 브랜치 커밋
  (`git rev-list --count --branches --not --remotes HEAD`). HEAD에서 닿는 커밋은 기존 AHEAD/DIVERGED가 이미
  보고하므로 제외한다. 커밋 없는 새 브랜치는 잃을 것이 없으므로 보고하지 않는다. 원격에서 지워진 브랜치도 같은
  기준으로 잡힌다. 마지막 fetch 기준이라는 기존 한계는 그대로다.
- 수가 0보다 크면 해당 브랜치 이름(최대 3개, 나머지는 개수)을 detail에 적는다.
- 상태 결합: 현재 브랜치가 OK/BEHIND면 `AHEAD`로 올린다. DIVERGED는 그대로 둔다. detail에
  `N unpushed commit(s) on other branches: a, b`를 덧붙인다.
- stash: `refs/stash`가 있으면 `1 stash entry exists` / `N stash entries exist only on this PC` 노트. OK면 `WARN`으로.
- SKIP 저장소에도, 대상 폴더가 그 자체로 Git worktree의 루트일 때만(상위 저장소를 잘못 검사하지 않도록) 같은
  정보를 detail에 덧붙인다. 이 추가 검사가 실패해도 SKIP 판정은 바꾸지 않는다.
- 문서: README 상태 표의 AHEAD·WARN 설명, TROUBLESHOOTING 해결표, CHANGELOG Unreleased.

## 구현자 재량

- 헬퍼 함수 이름과 분리 방식, 브랜치 이름 표시 상한(3).
