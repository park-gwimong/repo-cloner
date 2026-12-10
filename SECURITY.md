# Security Policy

## Supported versions

Security fixes are made on the latest release only. Check your version with `repo-cloner --version`.

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**, or go straight to
<https://github.com/park-gwimong/repo-cloner/security/advisories/new>. Only the maintainer can read the report.

Helpful details:

- the version, operating system, and the provider involved (GitHub, GitLab, Bitbucket Cloud, Bitbucket Server / Data Center, plain Git URLs);
- the steps or a minimal configuration that reproduces the problem, with every token, username and private key removed;
- what an attacker could do with it.

This project is maintained by one person in their spare time. Reports are read and answered as soon as possible, but there is no guaranteed response time.

## What matters most here

The tool handles API tokens and updates working copies, so these are the reports that matter most:

- an API token or other credential that ends up in output, logs, a saved batch file or a Git URL;
- any way to make the tool discard local work. It is designed never to run `reset`, `clean`, `stash` or `rebase`;
- running code from a repository's own content or configuration while the tool inspects or updates it;
- API requests that leave HTTPS, follow a redirect to another host, or skip certificate verification.

## If you exposed a token

Revoke it at the provider and issue a new one. Removing it from an issue, a commit or a log afterwards does not make it safe again.

---

## 한국어 요약

보안 문제는 공개 이슈로 올리지 말고, 저장소 **Security** 탭의 **Report a vulnerability**(<https://github.com/park-gwimong/repo-cloner/security/advisories/new>)로 비공개 신고해 주세요.
버전·운영체제·provider와 재현 방법을 적되 토큰, 사용자 이름, 개인 키는 반드시 지워 주세요.
최신 릴리스만 보안 수정 대상이며, 한 사람이 여가 시간에 유지하는 프로젝트라 응답 기한은 약속하지 않습니다.
실수로 노출한 토큰은 해당 서비스에서 폐기하고 다시 발급하세요.
