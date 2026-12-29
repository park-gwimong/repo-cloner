# 프로젝트 구조와 실행 흐름

## 런타임 모듈

실행 코드는 `repo_cloner/` 패키지 하나에 있습니다.

| 파일 | 책임 |
| --- | --- |
| `repo_cloner/core.py` | CLI 인자, JSON 읽기, provider별 목록 조회와 페이지 순회, 실행 계획, 안전한 Git 작업, 상태 점검, 집계 |
| `repo_cloner/api.py` | provider API용 HTTPS 클라이언트: 인증 헤더, 재시도, 설정한 호스트 밖 요청과 리다이렉트 거부 |
| `repo_cloner/logins.py` | `tokenFrom`: GitHub CLI·Git credential helper에서 토큰을 읽는 조회와 호스트 규칙 |
| `repo_cloner/fields.py` | 설정에서 읽는 필드 목록, 알 수 없는 필드 거부 |
| `repo_cloner/export.py` | TUI 선택을 비밀 값 없는 batch 파일로 저장 |
| `repo_cloner/base.py` | 모듈이 함께 쓰는 오류 형식, 저장소 레코드, 입력 검사 |
| `repo_cloner/tui.py` | 터미널 모드 복구, 키 입력, 경로 편집, 단일·복수 선택, 최종 확인, 메모리상의 실행 설정 |
| `repo_cloner/progress.py` | 실행 대시보드, stdout/stderr 수집, 비대화형 Git 인증, 취소 시 프로세스 트리 정리 |
| `repo_cloner/_version.py` | 버전(`__version__`) |
| `repo_cloner.py` | 설치하지 않고 실행하기 위한 실행 파일. 패키지의 main만 호출 |

설치 명령 `repo-cloner`는 pyproject.toml의 `repo_cloner:main`을 호출합니다.
`python -m repo_cloner`와 `python repo_cloner.py`도 같은 main(`repo_cloner.core.main`)을 호출합니다. TUI는 기본 모드이며 batch/-i는 TUI 모듈을 불러오지 않습니다.
터미널 없이 실행한 batch만 비대화형 Git 환경을 만들기 위해 `repo_cloner/progress.py`의 `noninteractive_environment`를 불러옵니다.

```mermaid
flowchart TD
    A[main: CLI 인자] --> B{실행 모드}
    B -->|기본 TUI| C[인증 JSON 읽기]
    C --> D[TerminalUI.configure: 경로와 연결 선택]
    D --> E[run: 메모리의 전체 설정]
    B -->|batch 또는 -i| F[run: 전체 JSON 읽기]
    F --> G[대상 조회와 필터]
    E --> G
    G --> H[모드별 선택 및 실행 계획]
    H --> I{dry-run}
    I -->|예| J[계획과 결과 출력]
    I -->|아니오| K[clone 또는 안전한 update]
    K --> J
```

TUI configure가 생성하는 destination/protocol/sources는 파일에 저장되지 않습니다.
run은 같은 실행 엔진을 세 모드에서 재사용합니다. `--status`도 같은 조회·필터·경로 계산을 거친 뒤 실행 대신
읽기 전용 점검(`_status_report`)을 수행하며, 기존 저장소 판정에는 update와 같은 `_snapshot` 검사를 사용합니다.
`--fetch`는 update의 fetch·tracking ref 갱신 단계만 같은 검사와 함께 수행하고(`_fetch_tracking`), `--dry-run`은 같은 `_snapshot`으로 건너뛸 사유를 미리 계산합니다(`_update_blocker`).
실제 실행은 저장 경로의 잠금 파일(`_run_lock`)로 같은 경로의 동시 실행을 막습니다. `-i`는 번호 기반 선택,
TUI는 UI 선택 함수를 전달하며 batch는 선택 단계를 생략합니다.

API 목록 조회는 동기적으로 수행하고 저장소는 기본으로 순차 처리합니다.
batch/-i의 진행률 heartbeat는 출력이 터미널일 때만 경과 시간을 출력합니다. `jobs`가 2 이상이면 `_run_parallel`이 스레드 풀에서
저장소별로 같은 `clone` 함수를 실행하며, 작업마다 ContextVar 컨텍스트를 복사해 건너뛴 사유와 비대화형 설정을 전달합니다.
TUI에서는 ContextVar로 실행 범위에만 Git 실행 어댑터를 연결합니다. Git stdout/stderr는 별도 reader 스레드가 수집하고,
메인 스레드는 진행 화면과 취소 키를 처리합니다. Git 내부 검사에 필요한 stdout은 원래 형식으로 실행 엔진에 반환합니다.
TUI와 터미널 없이 실행한 batch(표준 입력이 터미널이 아님)의 Git 프로세스에는 stdin 비활성화, GIT_TERMINAL_PROMPT=0, GCM_INTERACTIVE=never를 적용합니다.
기존 SSH 실행 파일과 옵션을 유지하면서 OpenSSH에는 BatchMode=yes·StrictHostKeyChecking=yes,
PuTTY/plink 계열에는 -batch를 적용합니다. 터미널 없이 실행한 batch에는 응답 없는 호스트에서 멈추지 않도록 OpenSSH ConnectTimeout·ServerAlive 옵션과, HTTPS 전송이 멈추면 끝내는 `GIT_HTTP_LOW_SPEED_LIMIT`·`GIT_HTTP_LOW_SPEED_TIME`(이미 지정된 값은 유지)도 더합니다. 사용자 정의 SSH 래퍼는 이 옵션을 지원해야 합니다.
설정은 자식 프로세스 환경에만 적용하며 전역 Git/SSH 설정을 변경하지 않습니다.
Git 명령의 안전 조건과 원격 식별 정책은 [SAFETY.md](SAFETY.md)를 참고하세요.

## 저장소 구조

```text
repo-cloner/
├── repo_cloner/                 # 실행 코드 패키지
│   ├── core.py                  # CLI, 목록 조회, 계획, clone/update, 상태 점검
│   ├── api.py                   # provider API HTTPS 클라이언트
│   ├── logins.py                # tokenFrom 조회
│   ├── fields.py                # 설정 필드 검사
│   ├── export.py                # batch 파일 저장
│   ├── base.py                  # 공용 오류 형식·저장소 레코드
│   ├── tui.py                   # 키보드 입력, 설정 화면, 선택·확인
│   ├── progress.py              # 실행 대시보드, Git 출력 수집·프로세스 취소
│   └── _version.py              # 버전
├── repo_cloner.py               # 설치 없이 실행하는 실행 파일 (python repo_cloner.py)
├── pyproject.toml               # 패키징, repo-cloner 명령, 린트 설정 (버전은 repo_cloner/_version.py)
├── examples/                    # 인증 및 provider별 batch 예제
├── docs/                        # 사용·설정·안전·구조 문서 (한국어), assets/demo.gif
├── tests/                       # 표준 unittest 테스트
├── .github/
│   ├── workflows/tests.yml      # 린트, OS·Python 조합 테스트
│   ├── workflows/release.yml    # 태그 push 시 CHANGELOG로 GitHub Release 생성
│   ├── workflows/publish.yml    # PyPI 배포(수동 실행)
│   ├── scripts/                 # 보조 스크립트(실패 테스트 주석, CHANGELOG 절 추출, README 데모 그림 생성)
│   ├── dependabot.yml           # GitHub Actions 버전 월간 갱신
│   ├── ISSUE_TEMPLATE/          # 버그 및 기능 요청 양식
│   └── pull_request_template.md
├── README.md / README.ko.md     # 영어(기본)·한국어 소개
├── CONTRIBUTING.md / CONTRIBUTING.ko.md
├── SECURITY.md / CODE_OF_CONDUCT.md
├── CHANGELOG.md
└── LICENSE
```

핵심 파일 중심의 구조이며 로컬 자격 증명·도구 파일은 생략했습니다.
`repo_cloner/core.py`가 TUI 모듈을 필요할 때 불러오므로 TUI 파일을 따로 실행할 필요가 없습니다.

## 지원 파일

- `docs/`: 주제별 문서. README는 소개·설치·시작과 주요 동작만 설명하고 상세 문서로 연결합니다. README는 영어(`README.md`)와 한국어(`README.ko.md`)를 함께 유지합니다.
- `examples/`: 비밀 값 대신 placeholder를 사용한 설정. 개인 작업 파일로 복사해서 사용합니다.
- `tests/`: API·키 입력 mock 테스트와 실제 임시 Git 원격을 이용한 갱신 테스트입니다.
- `.github/`: CI와 릴리스 workflow, 이슈 양식, PR 템플릿입니다.
- `CONTRIBUTING.md`: 개발·검증 절차입니다. `CHANGELOG.md`는 동작·호환성 변경을 기록합니다.

실행 코드는 `repo_cloner/` 패키지에 두고, 설치 없이 쓰던 `python repo_cloner.py`는 루트의 실행 파일로 유지합니다.
`core.py`에는 목록 조회·Git 작업·상태 점검이 함께 남아 있습니다. 테스트가 이 모듈의 `_git`, `clone`, `repositories` 등을 바꿔 끼워 동작을 검증하므로,
이 부분을 더 나누려면 그 테스트가 가리키는 대상도 함께 옮겨야 합니다. 그래서 다른 부분에 의존하지 않는 코드(API 클라이언트, 토큰 조회, 필드 검사, batch 저장)만 먼저 분리했습니다.

Windows에서는 Git 프로세스를 시작하는 시간이 점검 시간의 대부분을 차지합니다. 그래서 `core.py`는 여러 값을 한 명령으로 읽고,
답이 정상 형식이 아니면 개별 명령으로 다시 물어 정확한 사유를 찾습니다. 결과를 이미 아는 명령은 실행하지 않습니다.
명령을 생략할 때는 그 명령이 함께 알려 주던 저장소 손상도 계속 드러나야 합니다. 예를 들어 Git이 읽지 못한 참조를 경고하면 이력 조회를 생략하지 않습니다.
저장소 하나에 실행하는 명령 수의 상한은 `tests/test_git_commands.py`가 검사합니다.


문서·폴더 구성은 [Ruff](https://github.com/astral-sh/ruff)의 문서/기여 분리,
[yt-dlp](https://github.com/yt-dlp/yt-dlp)의 목차·명령 옵션·예제 중심 설명,
[Textual](https://github.com/Textualize/textual)의 사용자·개발 문서 구분을 참고했습니다.
이 프로젝트의 규모와 표준 라이브러리 기반 실행 방식에 맞게 적용했습니다.

[README](../README.ko.md) · [기여 방법](../CONTRIBUTING.ko.md)
