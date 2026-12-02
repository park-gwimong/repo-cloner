# `--status` 로컬 전용 작업 보고 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `--status`가 다른 로컬 브랜치의 미push 커밋을 `AHEAD`로, stash를 `WARN`으로 보고해 거짓 OK를 없앤다.

**Architecture:** `repo_cloner.py`에 읽기 전용 헬퍼 `_local_only_work`를 추가하고 `_inspect`가 결과를 상태·detail에
합친다. SKIP 저장소는 대상이 자기 worktree 루트일 때만 같은 정보를 덧붙인다.

**Tech Stack:** Python 3 표준 라이브러리, Git CLI, unittest.

**Spec:** `docs/superpowers/specs/2026-12-02-status-local-only-work-design.md`

## Global Constraints

- 읽기 전용: fetch 금지, Git 상태 변경 금지. 모든 Git 호출은 기존 `_git_required`/`_git_optional` 사용(`core.fsmonitor=false` 유지).
- 새 상태 이름 추가 금지. `_STATUS_STATES` 변경 없음.
- 외부 의존성 추가 금지.
- detail 문구: `N unpushed commit(s) on other branches: a, b` (이름 최대 3개, 초과분은 `, +K more`),
  `1 stash entry exists only on this PC` / `N stash entries exist only on this PC`.

## Review Focus

- 상위 폴더가 다른 저장소 안인 SKIP 대상: 상위 저장소의 브랜치·stash를 보고하면 안 된다 → Task 2 테스트.
- 커밋 없는 새 로컬 브랜치: 보고하지 않아야 한다 → Task 1 테스트.
- 현재 브랜치 AHEAD 커밋을 다른 브랜치가 포함: 다른 브랜치 수에 이중 계산하지 않는다 → Task 1 테스트.
- BEHIND + 다른 브랜치 미push: `AHEAD`가 되고 behind 정보는 detail에 남는다 → Task 1 테스트.
- 원격 추적 ref가 아예 없는 저장소: 오류 없이 동작(모든 다른 브랜치 커밋이 로컬 전용으로 계산되는 것은 허용).

---

### Task 1: 다른 브랜치 미push 커밋과 stash 보고

**Files:**
- Modify: `repo_cloner.py` (`_inspect` 근처, 약 1128-1170)
- Test: `tests/test_status.py` (`StatusTests`)

**Interfaces:**
- Produces: `_local_only_work(target: Path, exclude_head: bool) -> tuple[list[str], bool]` — (detail 노트 목록,
  다른 브랜치 미push 커밋 존재 여부). 커밋 수: `rev-list --count --branches --not --remotes [HEAD]`;
  0보다 크면 `for-each-ref refs/heads`의 각 브랜치에 같은 count로 이름 수집. stash: `rev-parse -q --verify refs/stash`
  (exit 1 = 없음) 후 `rev-list --walk-reflogs --count refs/stash`.

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_unpushed_commits_on_other_branches_are_ahead`: `git switch -c feature`, 커밋 1개, `git switch main` →
    코드 1, 줄이 `AHEAD `로 시작, `"1 unpushed commit(s) on other branches: feature"` 포함.
  - `test_new_branch_without_commits_stays_ok`: `git branch empty` → 코드 0, `OK `.
  - `test_current_branch_commits_are_not_counted_twice`: main에 로컬 커밋 1개 후 `git branch copy` →
    `"1 local commit(s) not pushed"` 포함, `"other branches"` 미포함.
  - `test_behind_with_unpushed_branch_is_ahead`: push_change+fetch(BEHIND), feature 브랜치 커밋 →
    `AHEAD `로 시작, `"behind"`와 `"other branches: feature"` 모두 포함.
  - `test_stash_warns`: 파일 수정 후 `git stash` → 코드 1, `WARN `, `"1 stash entry exists only on this PC"`.
- [ ] **Step 2: 실행해 실패 확인** — `python3 -m unittest tests.test_status -k unpushed -k stash -k twice -k new_branch -k behind_with` (cwd `tests/`): FAIL.
- [ ] **Step 3: `_local_only_work` 구현, `_inspect`에서 snapshot 성공 후 호출(`exclude_head=True`).** 미push가 있으면
  state가 ok/behind일 때 `ahead`로 올리고 노트를 detail에 덧붙인다; 기존 `notes` 처리(ok→warn)는 stash에도 적용.
- [ ] **Step 4: 전체 status 테스트 통과 확인** — `python3 -m unittest test_status` (cwd `tests/`): OK.
- [ ] **Step 5: 커밋** — `feat: --status reports unpushed commits on other branches and stashes`

### Task 2: SKIP 저장소 보강과 문서

**Files:**
- Modify: `repo_cloner.py` (`_inspect`의 `_SkipUpdate` 처리), `README.md` 상태 표, `docs/TROUBLESHOOTING.md` 해결표, `CHANGELOG.md` Unreleased
- Test: `tests/test_status.py`

**Interfaces:**
- Consumes: `_local_only_work` (Task 1).
- Produces: `_is_worktree_root(target: Path) -> bool` — `.git` 존재 + `rev-parse --show-toplevel`이 대상과 같은 실제 경로.
  Git 오류면 False.

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_skip_also_reports_stash_and_other_branches`: feature 브랜치 커밋 + stash + 작업 폴더 수정 →
    `SKIP `으로 시작, `"local changes"`, `"other branches: feature"`, `"stash"` 모두 포함.
  - `test_skip_inside_another_repository_reports_nothing_extra`: `self.team`을 `git init`하고 그 안에 브랜치 커밋+stash,
    `self.target`의 `.git` 대신 빈 `target2` 폴더(설정 이름 `target2`) → `SKIP`, `"other branches"`·`"stash"` 미포함.
- [ ] **Step 2: 실패 확인.**
- [ ] **Step 3: 구현** — SKIP일 때 `_is_worktree_root`가 참이면 `_local_only_work(target, exclude_head=False)` 노트를
  detail 앞쪽 사유 뒤에 덧붙인다. `ClonerError`는 무시하고 SKIP 유지. HEAD가 unborn/detached여도 동작해야 하므로 exclude_head=False.
- [ ] **Step 4: 문서** — README: AHEAD "push하지 않은 로컬 커밋(다른 브랜치 포함)", WARN에 "stash". TROUBLESHOOTING:
  AHEAD 행에 다른 브랜치는 `git push -u origin <브랜치>` 또는 삭제, WARN(stash) 행 `git stash list`로 확인 후 적용·삭제.
  CHANGELOG Unreleased `### 변경`.
- [ ] **Step 5: 전체 테스트** — `python3 -m unittest discover -s tests`: OK.
- [ ] **Step 6: 커밋** — `feat: --status adds local-only work to SKIP entries; document it`
