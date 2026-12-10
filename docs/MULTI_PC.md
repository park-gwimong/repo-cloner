# 여러 PC에서 같은 구성 만들기

[README](../README.ko.md) · [TUI 가이드](TUI.md) · [Batch 가이드](BATCH.md) · [상태 점검](STATUS.md)

TUI에서 한 번 고른 저장소 구성을 **토큰 없는 batch 파일**로 저장하고, 다른 PC에서는 그 파일로 batch를 실행합니다.

1. 첫 PC에서 TUI로 저장소를 선택하고 확인 화면 다음의 `Save batch file`을 고릅니다.
   이어서 저장 범위를 고릅니다.
   - `Only the repositories selected now`: 지금 고른 저장소만 고정합니다.
   - `All repositories in these projects/accounts`: 고른 저장소가 속한 프로젝트·조직·계정의 저장소 전체를 대상으로 합니다. 원격에 나중에 생긴 저장소도 자동으로 포함됩니다.
   기본 저장 위치는 인증 파일 옆의 `batch.json`입니다. `--dry-run`으로 실행해도 저장할 수 있습니다.
2. 저장된 파일에는 선택한 저장소 이름이 고정되고, 인증 값 대신 인증 파일 경로가 `"credentials": "./repositories.json"`처럼 기록됩니다.
3. 다른 PC에는 같은 이름의 인증 파일을 각자 만들고, batch 파일을 복사하거나 dotfiles 등 Git 저장소로 공유합니다.
4. 다른 PC에서 실행합니다.

```bash
python repo_cloner.py --batch --config batch.json --dry-run
python repo_cloner.py --batch --config batch.json
```

PC를 옮기기 전후에는 `--status`로 상태를 확인하세요. 아무것도 바꾸지 않고 설정과 로컬 폴더를 비교해
아직 clone하지 않은 저장소와 이 PC에만 있는 작업(push 안 한 커밋, stash, 로컬 변경)을 알려 줍니다. 상태별 의미는 [상태 점검](STATUS.md)을 보세요.

```bash
python repo_cloner.py --status --config batch.json
```

## 저장된 batch 파일

저장된 batch는 TUI와 **같은 폴더 구조**(`<저장 경로>/<프로젝트명 또는 계정·조직명>/<저장소>`)를 만듭니다.
저장 경로와 인증 파일 경로는 batch 파일 기준 상대 경로(`./...`), 홈 폴더 아래면 `~/...`로 기록하므로
운영체제가 달라도 그대로 사용할 수 있습니다. 둘 다 아니면 절대 경로로 기록하니 필요하면 직접 수정하세요.
`Only the repositories selected now`로 저장하면 API source는 고른 저장소 이름만 `include`에 기록하므로 나중에 원격에 생긴 저장소는 포함되지 않습니다.
`All repositories ...`로 저장하면 `include` 없이 프로젝트·계정 전체를 조회합니다. 직접 Git URL은 프로젝트 목록이 없으므로 TUI에서 입력한 URL 전체를 기록합니다.
batch 파일 기본 이름은 Git 제외 대상입니다. 공유용 저장소에 올릴 때도 인증 파일은 올리지 마세요.

## dotfiles와 함께 쓰기

새 PC의 개발 환경을 dotfiles 저장소(chezmoi 등)로 맞추고 있다면, repo-cloner를 그 마지막 단계로 쓸 수 있습니다.
dotfiles에는 **토큰 없는** batch 설정만 둡니다.

0.8.0 다음 버전부터는 source에 `"tokenFrom": "gh"`(GitHub CLI) 또는 `"tokenFrom": "git-credential"`(Git credential helper)을 적어 두면 실행할 때 그곳에서 토큰을 읽습니다([설정](CONFIGURATION.md#토큰을-파일에-두지-않기-tokenfrom)).
이 경우 실행 스크립트가 토큰을 다룰 필요가 없어 아래 3번은 `python -m repo_cloner --batch --config <파일>` 한 줄이면 됩니다.

그 전 버전이거나 토큰을 다른 방법으로 구해야 하면, 실행할 때만 토큰을 넣은 임시 파일을 만들어 넘깁니다.
임시 파일 없이 넘기려면 batch 설정에 `"credentials": "-"`를 쓰고 `{"token": "..."}` JSON을 표준 입력으로 보냅니다([설정](CONFIGURATION.md#표준-입력으로-인증-값-전달)).

1. dotfiles의 설치 단계에서 repo-cloner를 설치합니다.

   ```bash
   python -m pip install "git+https://github.com/park-gwimong/repo-cloner.git@v0.8.0"
   ```

   버전 태그를 지정하면 모든 PC가 같은 버전을 설치합니다.

2. 토큰을 뺀 batch 설정을 dotfiles에 둡니다. TUI의 `Save batch file` → `All repositories in these projects/accounts`로 저장한 파일에서
   `projects`·`include`·`exclude`를 옮기면 됩니다. 기존 폴더 구조를 유지하려면 `layout`을 맞춥니다.
   - Bitbucket 프로젝트를 TUI와 같은 `<저장 경로>/<프로젝트 표시 이름>/<저장소>`로 받으려면 `"layout": "project"`
   - GitHub 개인 계정을 계정명이 아닌 원하는 폴더 이름 아래에 받으려면 기본 layout에 source `name`을 그 폴더 이름으로
3. (`tokenFrom`을 쓰지 않을 때) 실행 스크립트가 토큰을 구해 임시 batch 파일을 만들고, repo-cloner를 실행한 뒤 **성공·실패와 관계없이** 그 파일을 지웁니다.
   GitHub는 `gh auth token`의 값을 쓰면 토큰을 따로 보관하지 않아도 됩니다.
   토큰을 내주는 CLI가 없는 서비스(Bitbucket 등)는 스크립트가 처음 한 번만 묻고 `git credential approve`로 Git에 설정된 credential helper(Windows 자격 증명 관리자, macOS 키체인 등)에 보관한 뒤 다음부터 `git credential fill`로 꺼내 쓰면,
   토큰을 dotfiles나 평문 파일에 두지 않고도 매번 입력하지 않아도 됩니다. 저장된 값이 없을 때 Git이 직접 묻지 않도록 조회할 때는 `GIT_TERMINAL_PROMPT=0`과 `GCM_INTERACTIVE=never`를 지정하세요.

   ```python
   import json, os, shutil, subprocess, sys, tempfile

   token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
   batch = {"destination": os.path.expanduser("~/Documents/Git"), "protocol": "ssh",
            "sources": [{"name": "my-account", "provider": "github-user", "token": token}]}
   folder = tempfile.mkdtemp()
   try:
       config = os.path.join(folder, "batch.json")
       with os.fdopen(os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
           json.dump(batch, handle)
       code = subprocess.run([sys.executable, "-m", "repo_cloner", "--batch", "--config", config]).returncode
   finally:
       shutil.rmtree(folder, ignore_errors=True)
   sys.exit(code)
   ```

4. 이미 쓰던 PC에 처음 적용할 때는 같은 설정으로 `--status`를 먼저 돌려, 기존 저장소가 `OK`로 인식되는지 확인하세요.
   폴더 이름이 원격의 프로젝트·저장소 이름과 다르면 `MISSING`(새로 clone)과 `EXTRA`(기존 폴더)로 나뉘어 중복이 생깁니다.
   이때는 기존 폴더 이름을 원격 이름에 맞추면 그대로 갱신 대상이 됩니다.
