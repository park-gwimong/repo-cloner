# TUI 가이드

[README](../README.ko.md) · [여러 PC에서 같은 구성 만들기](MULTI_PC.md) · [설정 항목](CONFIGURATION.md) · [문제 해결](TROUBLESHOOTING.md)

옵션 없이 실행하면(`python repo_cloner.py` 또는 `repo-cloner`) 키보드 TUI가 열립니다.
인증 전용 파일(`repositories.json`)만 읽고, 저장 경로와 대상은 화면에서 정합니다.
GitLab은 TUI 선택 화면이 없으므로 [batch](BATCH.md)나 `-i`를 사용하세요.

## 실행 흐름

1. **저장 경로 입력**: 기본값은 인증 파일 옆의 `clones`입니다. 직접 입력하는 상대 경로는 현재 실행 폴더 기준이며 `~`를 지원합니다. 입력만으로 폴더를 만들지 않습니다.
2. **SSH / HTTPS 선택**: API에서 가져올 저장소의 clone URL 형식을 선택합니다.
3. **서비스 설정**: Bitbucket Cloud는 워크스페이스 목록에서 선택합니다. GitHub는 개인 계정/조직을 선택하고 API 주소를 입력합니다. 개인 계정명은 토큰으로 자동 확인하며 조직명은 직접 입력합니다. Bitbucket Server의 HTTPS 주소 또는 직접 Git URL도 입력할 수 있습니다.
4. **연결 추가**: 필요하면 다른 서비스 연결이나 직접 Git URL을 추가합니다. 별도의 source 폴더 이름은 입력하지 않습니다. 프로젝트 정보가 없는 직접 Git URL은 묶어서 저장할 프로젝트명을 입력합니다.
5. **프로젝트·저장소 선택**: 접근 가능한 목록을 조회하고 여러 항목을 선택합니다.
6. **대상 확인**: 작업 종류와 최종 저장 경로를 검토한 뒤 `Enter` 또는 `Y`로 실행합니다. `N`, `Esc`, `Q`는 실행을 취소합니다.
7. **batch 파일 저장 (선택)**: 이번 선택을 batch 파일로 저장할지 묻습니다. 기본값(`Enter`)은 저장하지 않고 계속하며, 저장 여부와 관계없이 실행은 진행됩니다. 자세한 내용은 [여러 PC에서 같은 구성 만들기](MULTI_PC.md)를 보세요.

Bitbucket 프로젝트는 `<저장 경로>/<프로젝트명>/<저장소 이름>`에 저장됩니다.
폴더명은 API에서 조회한 프로젝트 표시 이름이며 프로젝트 키는 조회에만 사용합니다.
예를 들어 `KEY` 키의 프로젝트명이 `관제 시스템`이면 `clones/관제 시스템/api` 형태입니다.
GitHub는 `<저장 경로>/<개인 계정명 또는 조직명>/<저장소 이름>`, 직접 Git URL은 `<저장 경로>/<입력한 프로젝트명>/<저장소 이름>`에 저장됩니다.
같은 이름의 프로젝트를 동시에 선택하거나 프로젝트명을 폴더명으로 사용할 수 없으면 실행 전에 오류로 중단합니다.
`--batch`·`-i`는 기본적으로 설정 기반 경로 규칙을 쓰며, `"layout": "project"`를 지정하면 TUI와 같은 경로를 씁니다.
저장 경로를 바꾸면 새 경로를 대상으로 실행하며 기존 폴더를 이동하지 않습니다.

입력 화면에서는 `Ctrl+U`로 기존 값을 지우고 새 값을 입력하세요. 한글·공백·대소문자를 유지합니다.
`←` / `→`, `Home` / `End`로 입력 위치를 이동하고 `Backspace`로 삭제합니다.
입력 중 `Q`는 일반 문자이며 `Esc` 또는 `Ctrl+C`로 취소합니다.

| 선택 화면 키 | 동작 |
| --- | --- |
| `↑` / `↓`, `k` / `j` | 항목 이동 |
| `Space` | 다중 선택 화면에서 선택/해제 |
| `A` / `N` | 전체 선택/해제 |
| `Enter` | 다음 단계 또는 단일 옵션 선택 |
| `PageUp` / `PageDown`, `Home` / `End` | 긴 목록 이동 |
| `←` / `→` | 긴 저장 경로 좌우 스크롤 |
| `Q`, `Esc`, `Ctrl+C` | 취소 |

다중 선택의 초기 상태는 선택 없음입니다. dry-run 확인 화면에서는 `Enter`로 미리 보기를 마칩니다.
목록 조회는 일반 터미널에 표시하고, 실제 clone/update는 전체 화면 진행 TUI에 표시합니다.
전체 진행 막대, 완료 개수, 현재 저장소, 전체·현재 작업 경과 시간, 최근 처리 결과와 Git 로그를 한 화면에서 확인할 수 있습니다.
10초 이상 Git 출력이 없으면 무응답 시간과 프로세스 실행 중 상태를 표시합니다. 완료 후 Enter로 결과 화면을 닫습니다.
실행 중 Q/Esc/Ctrl+C는 현재 Git 프로세스 트리를 중단하며 이미 완료한 작업은 유지합니다.
TUI에서는 Git 인증 입력을 비활성화합니다. SSH 호스트 키 확인이나 인증이 필요하면 해당 저장소를 실패로 표시하고
`AUTH / SSH SETUP REQUIRED`와 원인을 안내합니다. 호스트 키를 자동 승인하지 않으며, 인증을 준비한 뒤 다시 실행해야 합니다.
Git Credential Manager/SSH 설정 외의 사용자 정의 인증 도구는 별도 대기 동작을 할 수 있으며 Q로 중단할 수 있습니다.
실패한 저장소의 진단과 남은 임시 clone 경로는 화면 종료 후에도 터미널에 출력합니다.
메뉴를 닫으면 이전 화면과 커서를 복구합니다.
Windows ANSI 콘솔(예: Windows Terminal), macOS/Linux 터미널에서 최소 61열 × 12행으로 사용하세요.
크기를 바꾸면 다음 키 입력 때 다시 그립니다. 파일·파이프 입출력 환경에서는 `--batch`를 사용하세요.

## GitHub 개인 계정 사용하기

```bash
python repo_cloner.py --config repositories-github.json
```

`repositories-github.json`은 [빠른 시작](../README.ko.md#빠른-시작)의 `repositories.json`과 같은 인증 전용 형식입니다. GitHub 조회에서는 token만 사용합니다.
`repositories-*.json` 이름의 파일은 Git 제외 대상입니다.
`GitHub (Personal / Organization)` → `Personal account (my repositories)`를 선택하고
GitHub API URL은 기본값 `https://api.github.com`을 사용하세요. Enterprise는 해당 서버의 API 주소를 입력합니다.
토큰 계정이 `octocat`이면 계정명을 입력할 필요 없이 `octocat` 폴더 아래에 저장합니다.

개인 계정 목록은 **인증된 사용자 본인 소유**의 저장소이며, 토큰이 허용하는 공개·비공개 저장소를 포함합니다.
TUI의 개인 목록에는 다른 소유자의 협업 저장소나 조직 소유 저장소를 포함하지 않습니다. 조직은 Organization 메뉴,
개별 협업 저장소는 Direct Git URLs를 사용하세요.
batch와 `-i`에서는 `github-user` source에 `"affiliation": ["owner", "collaborator"]`처럼 지정해 협업자로 참여한 저장소와 소속 조직의 저장소까지 넓힐 수 있습니다([설정](CONFIGURATION.md#provider별-필드)).
공식 [인증 사용자 저장소 API](https://docs.github.com/en/rest/repos/repos#list-repositories-for-the-authenticated-user)의
`affiliation`으로 조회하며 기본값은 `owner`입니다. GitHub Projects 보드는 지원하지 않습니다.

## Bitbucket Cloud 워크스페이스 목록

Bitbucket Cloud를 고르면 토큰으로 접근할 수 있는 워크스페이스를 조회해 목록으로 보여 줍니다.
워크스페이스는 [공식 사용자 워크스페이스 API](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-workspaces/#api-user-workspaces-get)로 모든 페이지를 조회합니다.
목록에서는 이름과 식별자를 표시하며, 이름이 없는 응답은 식별자만 표시합니다. 방향키와 `Enter`로 선택하고 `Esc`·`Q`로 취소할 수 있습니다.
조회 실패나 빈 목록이면 원인을 안내하고 중단하며, workspace를 직접 입력하도록 전환하지 않습니다.
토큰에는 저장소 조회용 `read:repository:bitbucket`과 워크스페이스 선택용 `read:workspace:bitbucket` scope가 필요합니다.
workspace·프로젝트·저장소 Access Token은 사용자 계정에 속하지 않으므로 workspace를 직접 적는 batch에서 사용하세요([인증](../README.ko.md#인증)).
