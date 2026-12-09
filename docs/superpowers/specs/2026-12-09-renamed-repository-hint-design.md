# 이름이 바뀌거나 옮겨진 저장소 안내 — 설계

## 의도

원격에서 저장소 이름이 바뀌거나 다른 프로젝트·workspace로 옮겨지면 API 목록에는 새 이름만 나온다. batch는 새 이름으로
새로 clone하고, 옛 폴더는 `--status`에서 아무 설명 없이 `EXTRA`로 남는다. 사용자는 그 폴더가 무엇인지, 지워도 되는지
직접 조사해야 한다. 경쟁 도구 조사(`reports/`)가 "remote를 자동으로 고치지 말고 진단으로 다루라"고 권한 항목이다.
실제 사용자 보고는 아직 없으므로 가볍게, 기존 안전 모델을 건드리지 않게 만든다.

## 목표

- `--status`가 `EXTRA` 저장소 줄에 "설정의 어느 저장소와 같은 역사인지"를 덧붙인다.
- 최상위의 쓰이지 않는 폴더 안 저장소(옛 폴더 구조)도 같은 방식으로 안내한다.
- JSON 출력에도 같은 정보를 필드로 넣는다.

## 비목표·금지

- remote URL 변경, 폴더 이동·삭제 등 어떤 쓰기도 하지 않는다. (금지)
- 네트워크를 쓰지 않는다. `--fetch` 여부와 무관하게 로컬 정보만 쓴다. (`--status`의 "로컬 검사" 약속 유지)
- 상태 분류·종료 코드·Summary는 바꾸지 않는다. 안내가 붙어도 `EXTRA`다.
- batch 출력은 바꾸지 않는다(batch는 원래 EXTRA를 보고하지 않음).
- 아직 clone되지 않은 `MISSING`과의 연결은 하지 않는다. 디스크에 아무 정보가 없어 네트워크 없이는 판단할 수 없다.

## 접근 방식

| 방식 | 장점 | 단점 |
| --- | --- | --- |
| A. root commit 비교 (선택) | 로컬만, provider 무관, 이름·위치·URL이 모두 바뀌어도 잡힘 | 새 이름이 clone된 뒤에만 동작, fork는 구분 못 함 |
| B. 호스팅 API 리다이렉트(옛 이름 조회) | MISSING만 있어도 동작 | provider별 구현, 네트워크·인증 필요, Bitbucket은 리다이렉트 보장 없음 |
| C. `--fetch`일 때 `git ls-remote`로 커밋 비교 | MISSING도 가능 | 저장소 쌍마다 네트워크, 느림, 인증 프롬프트 위험 |

A를 고른 이유: 수요가 확인되지 않은 기능에 provider별 코드나 네트워크를 더할 근거가 약하다. 일반적인 흐름(batch가 새 이름을
clone → `--status`)에서는 A로 충분하다. B·C는 실제 요청이 생기면 `--fetch` 전용으로 덧붙일 수 있다.

## 동작

- 비교 대상: 이번 실행에서 디스크에 존재하는 설정 저장소(대상 폴더가 그 자체로 worktree root인 것). 상태(`OK`·`SKIP` 등)는 무관.
- 지문: `git rev-list --max-parents=0 HEAD`의 결과(root commit 집합). HEAD에 커밋이 없거나 명령이 실패하면 지문 없음.
- EXTRA 후보(부모 폴더 안 EXTRA 저장소, 최상위의 저장소 폴더, 최상위 미사용 폴더 안의 저장소)의 지문과 하나 이상
  겹치는 설정 저장소가 **정확히 하나**일 때만 안내한다. 둘 이상이면(fork와 upstream을 함께 설정한 경우 등) 안내하지 않는다.
- 설정 저장소의 지문은 EXTRA 후보가 하나라도 있을 때만, 처음 필요할 때 한 번 계산한다. EXTRA가 없으면 추가 비용 없음.
- 출력: `Git repository not in this configuration; shares history with team/new-name (old name or a second copy?)` 처럼
  기존 첫 문구 바로 뒤, 로컬 작업 노트 앞에 둔다. 최상위 미사용 폴더 안 저장소는 로컬 작업이 없어도 안내가 있으면
  아래 줄에 나열하고, 폴더 요약에 `N matching configured repositories`를 덧붙인다.
- JSON: 해당 entry(및 `inside` 항목)에 `"sameHistoryAs": "team/new-name"`. 없으면 필드를 넣지 않는다. 문서 `version`은
  1 유지(필드 추가만).
- shallow clone은 root가 실제 root가 아니어서 안내가 안 나올 수 있다(오탐 없는 누락으로 허용).

## 빌더에게 남긴 것

- 헬퍼 이름·배치, 문구의 세부 표현(위 의미 유지), 테스트 구성.
- 문서: README `--status` 설명, `docs/CONFIGURATION.md`/`TROUBLESHOOTING.md` 중 적절한 곳에 "이름이 바뀐 저장소" 안내, CHANGELOG `Unreleased`.
