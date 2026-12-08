# 배포 — 사무실타워 상주

> 관제소를 사무실타워에 올리고 유지하는 손 작업의 정본입니다. 코드 반영, 사이트 설정, launcher 설치, systemd 유닛,
> 알림 발송처, ntfy 서버, TLS 인증서를 다룹니다. 배포가 실패했다는 알림을 받았거나, 유닛이나 인증서를 손봐야 하는 세션이
> 읽습니다. `tools/watchdog/CLAUDE.md` 에서 분리한 SOT입니다. 감시 점검의 기준은 [`monitoring.md`](monitoring.md),
> 세션 CLI 계약은 [`sessions.md`](sessions.md) 에 있습니다. 아래 `<관제소 주소>` 는 관제소를 띄운 머신의 주소(site.toml
> `[console] bind`)입니다. 타워의 실제 주소, 인증서 발급 명령, 백업 디스크 같은 타워 고유 값은 claude-home 의 개인 문서
> `tools/watchdog-personal/tower-ops.md` 에 있습니다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| 아래 명령의 `<관제소>` 와 「배포 자리」가 어디인지 안다 | 「관제소 디렉터리와 배포 자리」 |
| 머지한 코드를 상주 사본에 반영한다, 배포 실패 알림을 처리한다 | 「코드 반영(`bin/deploy-console`)」 |
| 관제소를 공개 레포에 발행한다, 발행 번호와 호환 번호(`COMPAT`)를 안다, claude-home 브랜치를 작업 레포로 옮긴다 | 「발행(`bin/publish`)」 |
| 관제소 주소, 바인드, 인증서 자리, 켤 플러그인 같은 사이트 값을 바꾼다 | 「사이트 설정(`site.toml`, 이슈 #1050)」 |
| 팀 서버를 세우거나 띄운다, 서버 사이트 키·포털·유닛·nginx 경로·백업과 되돌리기를 안다, 콘솔을 서버에 잇는다 | 「서버 모듈(`watchdog-server`, 이슈 #2294)」 |
| 사외 브라우저·폰이 서버를 거쳐 자기 콘솔에 닿는 길을 켠다·끈다, nginx 중계 조각·`relay.log`·끄는 법을 안다 | 「서버 모듈」 아래 「사외 길(판 F, 이슈 #2294)」 |
| 셸에서 `watchdog` 이 안 불린다, 하위 명령 목록을 본다 | 「`watchdog` 명령(이슈 #1105)」 |
| 팀원 머신에 관제소를 새로 깔거나 발행본을 받아 갱신한다 | 「팀 설치(`bin/install`, 이슈 #1108)」 |
| 팀원 머신에서 관제소를 걷어 낸다 | 「팀 설치」 아래 「되돌리기(`bin/uninstall`, 이슈 #20107)」 |
| 발사 wrapper(`subexec-claude-run`, `hub-term`)를 고쳤다 | 「launcher 설치(`~/bin/`)」 |
| 유닛 템플릿(`systemd/*.in`, `<플러그인>/systemd/*.in`)을 더하거나 고쳤다, 배치나 백업 timer 를 켠다 | 「systemd 유닛」 |
| 통합검색 본문 색인(`~/.watchdog/search`)을 처음 깔거나, 지우거나, 낡았는지 본다 | 「본문 색인(이슈 #1382)」 |
| 알림이 Discord 나 ntfy 로 가는 경로를 바꾼다 | 「알림 발송처(이슈 #949)」 |
| ntfy 컨테이너가 안 뜨거나 주소를 바꿨다 | 「ntfy 서버」 |
| 인증서를 발급하거나 갱신한다, 인증서 게이트에 걸렸다 | 「인증서(이슈 #732)」 |
| 관제소를 http 로 되돌린다 | 「되돌리기(https → http)」 |

## 관제소 디렉터리와 배포 자리

이 문서와 다른 관제소 문서는 두 자리를 이름으로 부릅니다.

- **관제소 디렉터리**는 저장소 안의 관제소 코드 자리입니다. site.toml `[paths] cli_bin` 의 부모이고, 세션이 부르는
  CLI 는 그 아래 `bin/` 에 있습니다. 명령 예시의 `<관제소>/bin/…` 은 이 자리의 `bin/` 입니다.
- **배포 자리**는 상주 서비스가 도는 배포 사본입니다. site.toml `[paths] deploy_dir` 로 정하고, 개인 플러그인 사본은 그
  옆 `<배포 자리>-personal` 입니다.

`cli_bin` 은 `~` 를 펴지 않은 글자 그대로 세션 발사문에 나갑니다. 사용자 site.toml 은 이슈 #1052 전의 경로 글자를 그대로
두므로 세션이 받는 발사문이 바이트 단위로 같습니다(판 전후는 `tests/live/prompt-golden.py` 로 대조합니다). `cli_bin` 을
비우면 관제소 디렉터리의 `bin/` 을 절대경로로 씁니다. 빈칸이 든 값과 `~` 를 편 뒤에도 상대 경로인 값은 기동 거부입니다.
`deploy_dir` 를 비우면 배포 사본 없이 제자리에서 도는 설치로 보고, `bin/deploy-console` 은 「배포 자리가 없다」 로
거절합니다. `bin/deploy-console` 이 만든 배포 사본에는 `bin/` 이 없으므로 그 배포를 쓰는 사이트는 `deploy_dir` 와 함께
`cli_bin` 도 적어야 합니다. 비어 있으면 배포가 거절합니다. 팀 설치(`bin/install`)는 배포 사본에 `bin/` 을 옮기므로 `cli_bin`
을 비워 두고, 그러면 배포 사본의 `bin/` 이 쓰입니다. `deploy_dir` 는 저장소 밖 전용 자리여야 합니다. 상대 경로나 홈, 저장소와 그 안은 거절합니다. 코드는 이 값을 `config.WD_DIR`(코드가 도는 자리),
`config.CLI_BIN`, `config.DEPLOY_DIR` 로 읽습니다([`components.md`](components.md) 의 `config.py` 행).

같은 절의 `ctx_cmd` 는 세션이 컨텍스트 사용량을 잴 명령입니다(이슈 #1106). 발사문 꼬리에 글자 그대로 나가고
(`config.CTX_CMD`, 정적 글의 자리표시자 `{wd_ctx}`), 비우면 세션 쪽 플러그인 `watchdog` 의 명령 `ctx --json` 입니다.

## 코드 반영(`bin/deploy-console`)

상주 서비스는 저장소가 아니라 배포 사본(배포 자리)에서 돕니다. 저장소의 코드를 그 사본으로 옮기는 일은
`bin/deploy-console` 한 명령이 하고, 동기화, 재시작, 도달 확인까지 한 번에 끝냅니다.

### 배포 집합

무엇을 옮기는지는 스크립트가 SOT 입니다. 스크립트는 자기 자리의 부모(관제소 디렉터리)에서 읽고, 워크트리에서 부르면
「워크트리에서는 배포하지 않는다」 로 거절합니다(이슈 #1052). 그래서 워크트리에서 고친 코드는 머지되기 전까지 배포되지
않습니다.

- 최상위 `*.py` glob 이 기본입니다.
- 여기에 `docs/`, `prompts/`(콘솔이 이슈 조정 세션을 띄울 때 읽는 역할 지시문, 이슈 #841), `plugins/`, 고정
  자산 배열이 더해집니다.
- `web/` 도 옮깁니다. ui.py 가 import 때 읽는 셸 JS 입니다(이슈 #735).
- `diff-report/*.py`(테스트 빼고)를 배포 자리의 `diff-report/` 로 옮깁니다. 콘솔의 `/code`, `/git` 이 diff 를 그리는
  렌더 함수라, 없으면 실패로 셉니다(이슈 #1052).
- 콘솔이 돌면서 경로로 읽는 하위 폴더 파일(스크립트의 `path_files`)을 옮깁니다(이슈 #20019). `secret-scrub/scrub.py` 는
  「팀으로 올리기」 카드의 비밀 거름 규칙이고, `diff-report/capture` 와 `capture.mjs` 는 화면 마킹이 화면을 찍는 도구입니다.
  import 로 싣는 것이 아니라서 빠져도 콘솔은 뜨고 그 화면을 열 때에야 드러납니다. 새로 경로로 읽는 파일이 생기면 이 목록에
  더합니다. 안 더하면 `tests/test_deploy_console.py` 가 배포 사본에 없는 파일과 그것을 읽는 모듈을 짚습니다.
- 개인 묶음은 `<배포 자리>-personal` 로 갑니다. 자리는 env `WATCHDOG_PERSONAL_SRC`, 사이트 설정 `[paths] personal_src`,
  관제소 디렉터리의 형제 `watchdog-personal`(있을 때만) 순으로 찾습니다(`config.PERSONAL_SRC`, 이슈 #2294). 셋 다 없으면
  개인 묶음이 없는 체크아웃입니다. 배포는 `건너뜀: 개인 묶음` 한 줄을 찍고 개인 사본·개인 사이트 설정 깔기를 건너뜁니다.
- 형제 `tools/lib` 는 더 옮기지 않습니다(이슈 #2294). 그 유일한 파일 `html2text.py` 는 google 플러그인 `gapi/` 에 있어
  `plugins/` 와 함께 갑니다. 옛 배포 사본에 남은 `lib/` 는 배포가 한 번 통째로 지웁니다(`치움: lib/`).

`plugins/` 는 콘솔이 기동할 때 `plugins/<이름>/plugin.py` 를 읽어 화면을 등록하는 자리입니다(이슈 #934). 그래서 배포는 이
디렉터리를 통째로 바꾸되, 플러그인의 `tests/` 와 `__pycache__` 는 싣지 않습니다. `plugin.py` 가 하나도 없으면 배포가 실패합니다.

저장소가 지운 파일은 배포 사본에서도 치웁니다(이슈 #765). 대상은 최상위 `*.py`, `assets/`, `diff-report/*.py`, `secret-scrub/` 네 자리이고, git 이력에
있던 파일만입니다. 이력에 없는 파일은 손으로 넣은 것으로 보고 `주의:` 경고만 찍습니다. 그 줄이 보이면 사람이 판단합니다.

`bin/*` 은 배포 사본으로 옮기지 않습니다. 발사 wrapper 둘은 발사 타깃이 이 머신일 때 `~/bin/` 에 같이 깝니다(「launcher 설치(`~/bin/`)」). 팀 설치(`bin/install`)는 같은
복사 단계를 함께 쓰면서 `bin/` 도 옮깁니다(「팀 설치(`bin/install`, 이슈 #1108)」).

### 자동 배포와 손 배포

claude-home 머지는 배포를 자동으로 칩니다(이슈 #705, 2026-09-21). 머지 워커의 `drain()` 이 패스 끝에 저장소당 한 번
실행합니다(`config.MERGE_REPOS["claude"]["deploy"]`).

그래도 손으로 칠 자리는 남아 있습니다. 배포 실패는 큐를 세우지 않고 알림 한 건(알림 종류 `blocked`. 세션의 입력 대기 상태와는 다른 말입니다)과 이슈 로그로만 남기 때문에, 그
알림을 받으면 사람이 직접 칩니다. 아래 「유닛 설치와 변경」을 밟아야 풀리는 실패가 정확히 그 경우입니다.

이 자동화를 켜는 첫 배포는 사람이 칩니다. 워커는 배포 자리의 사본을 돌리므로(`merge-worker.service` 의 `ExecStart`),
이 기능을 머지한 그 머지는 아직 옛 워커가 처리합니다. 사람이 `bin/deploy-console` 을 한 번 친 다음 claude-home 머지부터
자동입니다.

머지 워커의 줄과 락은 저장소마다입니다(이슈 #1538, `~/.watchdog/merge-worker.<저장소>.lock`). 자동 배포는
`~/.watchdog/merge-deploy.lock` 을 쥔 채 치고, 그동안 새 워커는 뜨자마자 나갑니다. 옛 단일 락(`merge-worker.lock`)은
바깥과의 계약이라 지우지 않습니다. edge-follow 와 EdgeSquare `bin/nightly-full` 이 그 파일을 EX 로 잡고, 새 워커는 도는 동안
그 파일을 SH 로 쥡니다. 그래서 새 워커가 돌면 그 둘이 비켜서고, 그 둘(또는 옛 코드 워커)이 쥐면 새 워커가 저장소를 가리지
않고 비켜섭니다. nightly-full 이 도는 동안은 claude-home 머지도 기다립니다. 고칠 자리는 EdgeSquare 쪽(nightly-full 이
`merge-worker.edge.lock` 을 잡는다)입니다. 이 판을 싣는 배포 직후에는 옛 워커가 끝날 때까지 머지가 잠시 멈춘 것처럼 보일 수
있고, 다음 timer(5분)가 집습니다. 손으로 치는 `bin/deploy-console` 은 이 락
밖이니, 머지 워커가 도는 중에는 치지 않는 편이 안전합니다.

### 배포 절차

> **주의** 배포는 `console.service` 와 `subexec.service` 를 재시작합니다(subexec 는 home 플러그인을 켠 설치에서만). 되돌리는 옵션은 스크립트에 없습니다. 되돌리기는
> 저장소를 되돌리고 다시 배포하는 것입니다(아래 「되돌리기」).

1. 반영할 변경이 메인 체크아웃 `~/.claude` 에 머지되어 있는지 확인합니다.
2. 메인 체크아웃의 `<관제소>/bin/deploy-console` 을 실행합니다. 스크립트가 스스로 관제소 디렉터리로 이동하므로 어느
   디렉터리에서 쳐도 됩니다. 워크트리의 사본은 거절합니다.
3. `실패:` 로 시작하는 줄이 나오면 바로 아래 `고치기:` 줄을 따르고 2단계를 다시 칩니다. 재시작 전 게이트에서 멈춘 실패는
   아무것도 복사하지 않았으므로 옛 콘솔이 그대로 돕니다.

변경이 없으면 `변경 없음 — 복사·재시작 생략` 을 찍고 종료코드 0 으로 끝납니다.

### 적용 확인

- 종료코드가 0 이고 마지막 줄이 `배포 완료 — 모듈 N개+assets, console.service subexec.service 재시작·화면 마커·…` 로
  시작하면 스크립트가 아래 「배포가 재는 것」의 항목을 모두 통과한 것입니다.
- `systemctl --user is-active console subexec` 가 두 줄 모두 `active` 입니다.
- 특정 함수가 실렸는지 볼 때는 배포 사본을 직접 grep 합니다. 예: `grep -c "def issues_of_session" <배포 자리>/tracker.py` 가
  1 이상.
- `주의: 감시 스냅샷이 없다` 는 배포와 별개입니다. 감시 timer 를 따로 봅니다.
- 배포가 끝까지 지나면(`변경 없음` 종료 포함) `기록: <배포 자리>/DEPLOYED_FROM (<sha>)` 한 줄이 찍히고, 배포 사본에
  `{"sha": 원본 HEAD, "at": 시각, "dirty": 커밋 안 된 변경 여부}` 가 남습니다(이슈 #2298). 머지 큐 화면(`/merge`)이 이 표로
  claude-home 머지 카드에 「배포됨·배포 전」을 답니다(`deploymark.py`). 헬스체크에서 멈춘 배포와 git 밖 설치는 표를 안 씁니다.
  복사·재시작 뒤 멈춘 배포는 `DEPLOYED_FROM.pending` 을 남기고, 다음 배포는 파일이 같아도 `다시: 앞 배포가 끝까지 못 갔다` 를
  찍고 재시작·확인을 다시 탄 뒤에야 표를 씁니다(표식은 그때 걷힙니다). 화면에 「배포 기록 없음」이 뜨면 다음 배포부터 보이고,
  「배포 표를 못 쟀다」는 표는 있는데 그 sha 를 저장소에서 못 찾았거나 git 이 실패한 것입니다(다음 갱신에 다시 잽니다).

### 되돌리기

1. `~/.claude` 에서 문제 커밋을 되돌리는 커밋을 만듭니다(머지 커밋이면 `git revert -m 1 <머지>`). main 에 넣는 일이므로
   사용자 확인을 받습니다.
2. `bin/deploy-console` 을 다시 칩니다. 되돌린 저장소 상태가 그대로 배포 사본으로 갑니다.

배포 중간에 디렉터리 교체가 실패하면 스크립트가 비켜 둔 옛 트리를 제자리로 되돌리고 멈춥니다. 그것마저 실패하면 옛 트리가
있는 경로를 `실패:` 줄에 찍으니 그 경로를 손으로 옮깁니다.

### 배포가 재는 것

| 시점 | 무엇을 재나 | 실패하면 |
|---|---|---|
| 맨 앞 | 메인 체크아웃에서 불렀는가(워크트리면 거절, 이슈 #1052) | 아무것도 안 하고 멈춤 |
| 맨 앞 | 개인 쪽 `site.toml` 이 TOML 로 읽히고 `config` 가 값을 받는가. 읽히면 `~/.watchdog/site.toml` 로 깔거나 다르면 차이를 찍고 덮는다(이슈 #1050) | 깔지도 복사하지도 않고 멈춤 |
| 사이트 설정을 깐 뒤 | `[paths] deploy_dir` 가 있고 지워도 되는 자리인가(절대 경로, 홈·저장소·관제소 디렉터리와 그 안이 아님, `-personal` 자리도). `cli_bin` 이 적혀 있는가. 그 자리에 `issue-new` 가 있는가 | 앞 둘은 복사 없이 멈춤, 셋째는 `주의:` 한 줄 |
| 사이트 설정을 깐 뒤 | `~/.local/bin/watchdog` 가 `cli_bin` 의 `watchdog` 를 가리키는가. 아니면 심링크를 깔거나 바꾼다(이슈 #1105). 코드가 안 바뀐 배포에서도 돈다 | `주의:` 한 줄. 심링크가 아닌 파일은 덮지 않음 |
| 복사 전 | launcher(`~/bin/` 의 wrapper)가 저장소와 같은가(발사 타깃이 이 머신일 때만). 다르거나 없으면 게이트를 다 지난 뒤 콘솔보다 먼저 깐다(이슈 #1129) | 못 깔면 복사 없이 멈춤 |
| 복사 전 | 켠 소유자의 유닛을 렌더한 결과가 `~/.config/systemd/user/` 의 설치본과 글자로 같고(없음, 다름, 심링크가 실패) timer 가 모두 enable 되어 있는가(`bin/units check`, 같은 조건, 이슈 #1053) | 복사 없이 멈춤 |
| 복사 전 | 재시작할 서비스와 렌더한 유닛 이름(`bin/units render`) 전부가 `NeedDaemonReload` = `no` 인가(이슈 #961) | 복사 없이 멈춤 |
| 복사 전 | 인증서와 키가 읽히고 짝이 맞고 하루 이상 남았는가(`tlsserve.cert_problem`, 이슈 #732) | 복사 없이 멈춤 |
| 재시작 뒤 | 두 서비스가 active 인가 | `journalctl --user -u <유닛>` 안내 |
| 재시작 뒤 | `/infra` 가 200 이고 본문에 `워크스페이스` 가 있는가, `/` 가 지금 화면을 그렸는가 | 실패 |
| 재시작 뒤 | 고정 자산과 셸 자산(CSS, JS, manifest)이 200 인가 | 실패 |
| 재시작 뒤 | 평문 `http://<host>:8097/infra` 가 308 로 https 에 돌아오는가, 미리보기 `https://<host>:8100/` 가 TLS 로 답하는가(404) | 실패 |

유닛 게이트와 인증서 게이트가 생긴 이유는 「systemd 유닛」과 「인증서(이슈 #732)」에 있습니다.

## 발행(`bin/publish`)

관제소는 작업 레포에서 고치고 공개 레포에 발행합니다(이슈 #2294 판 A). 발행 도구 `bin/publish` 는 이 파일이 든 git
저장소의 `main` 을 원본으로 삼고, 관제소 디렉터리까지의 접두를 `git rev-parse --show-prefix` 로 잽니다. 그래서 관제소가
저장소의 하위 디렉터리여도 뿌리여도 같은 명령입니다. 받는 곳은 site.toml `[publish] repo_dir` 의 발행 클론입니다.
발행 트리는 관제소 디렉터리에서 `pubgate.PUBLISH_EXCLUDE`(기록, 설계 원문, 작업 레포 선언 `.watchdog/`, git 훅
`.githooks/` 등)와 프로젝트 플러그인, 캐시를 뺀 것입니다. 게이트 셋(비밀, 신원, 고객사 이름)과 pytest 레인 (1) 을 지나야
올라갑니다.

```bash
<관제소>/bin/publish --dry-run                          # 트리·게이트·pytest 까지 재고 아무것도 쓰지 않습니다
<관제소>/bin/publish --push                             # 발행 커밋과 태그 r<n> 을 원격에 한 번에 올립니다
<관제소>/bin/publish --dry-run --repo-dir <빈 임시 클론>  # 발행 클론을 건드리지 않고 잽니다
```

팀 규칙 글 `claude-plugin/rules/team-rules.md` 가 바뀐 발행은 한 번 `WATCHDOG_TEAM_RULES=on` 으로 세션을 띄워 실린 글을
읽어 봅니다. 작성자 PC 는 같은 뜻이 개인 규칙과 두 벌 실리지 않게 `~/.claude/settings.json` 의 `env` 에
`WATCHDOG_TEAM_RULES=off` 를 두고 끕니다(결정 2294.36). 팀원 PC 는 켠 채로 둡니다.

### 공개본에 없는 파일로 가는 링크

작업 레포의 문서는 설계서(`specs/`)나 이슈 조정자 안내처럼 발행에서 빠지는 파일을 링크해도 됩니다. `bin/publish` 가 발행 트리를
만들 때 `pubgate.publish_docs` 로 걷습니다(이슈 #20117).

- md 는 저절로 됩니다. 링크를 풀고 글자만 남깁니다.
- HTML 안내서는 링크가 든 조각(메뉴 항목, 표의 행)을 `<!-- 작업 레포만 -->` 과 `<!-- /작업 레포만 -->` 으로 감쌉니다.
  감싼 조각은 공개본에서 통째로 빠집니다. 감싸지 않으면 `tests/test_pubgate.py` 가 머지 게이트에서 파일과 줄을 짚습니다.

### 머지마다 발행

발행은 관제소 머지마다 칩니다. 작업 레포 선언의 머지 뒤 작업 `public-publish` 가 머지 워커의 배포와 push 뒤에
`bin/publish --push` 를 한 번 부릅니다. 한 패스에 머지가 여럿이면 한 번 돕니다. 첫 발행 r1 은 사람 승인 뒤 손으로 치고,
r1 이 공개 레포에 오른 뒤에 배치 화면(`/batch`)에서 그 작업 행을 켭니다.

발행은 7분쯤 걸립니다. 그 가운데 core 시험이 6분이고, 전체 시험의 워커 상한(`fullslots.WORKERS` = 6)으로 나눠 돕니다(이슈
#20016 — 한 프로세스로 돌 때는 약 30분이라 한도 1800초에 걸렸습니다). `pytest-xdist` 가 없는 기계에서는 예전처럼 한
프로세스로 돕니다. 결과 줄에 걸린 시간이 실리니 한도에 다시 가까워지는지는 그 줄로 봅니다.

발행은 머지 줄 락 밖에서 돕니다(선언의 `detach = true`, 이슈 #2380). 머지 워커는 락 안에서 대기만 세우고,
락을 놓은 뒤 발행을 분리 유닛으로 띄우고 곧바로 끝납니다. 그래서 발행이 도는 동안에도 다음 머지가 처리됩니다. 발행끼리는
겹치지 않습니다. 앞 발행이 도는 동안 들어온 머지는 대기에 이슈 번호만 더하고, 앞 발행이 끝나면 그때의 main 으로 한 번
더 돕니다. 흐름의 상세는 [`components.md`](components.md) 「머지 뒤 작업 `on.merge`」입니다.

운영에서 확인하는 길은 셋입니다.

- 머지 워커가 끝날 때 저널에 남기는 보고 한 줄(`journalctl --user | grep "'merged'"`)의 `hooks` 에
  「repo.watchdog.public-publish: 대기 — 머지 줄 락 밖에서 돈다」가, `hooks_fired` 에 「… 성공 — 저장소 작업을 띄웠다(분리
  실행)」가 찍힙니다. 워커는 띄우고 몇 초 안에 끝납니다.
- 도는 발행은 `systemctl --user list-units 'run-*'` 에 `batch.py --repo-job <행 id> … --issues <번호들>` 로 보입니다. 도는
  동안 `flock -n ~/.watchdog/repo-job.<행 id>.lock true` 는 실패합니다(락이 쥐어져 있습니다).
- 밀린 대기는 `batch_job` 행의 `hook_due`·`hook_issues` 에 있습니다. 실행 결과는 `batch_run` 에 한 줄씩 남습니다.

`--push` 는 발행 트리를 만들고 플러그인 버전을 찍은 뒤, 트리가 발행 클론 HEAD 와 `release.json` 만 빼고 같으면 게이트와
pytest 없이 「변경 없음」으로 0 을 냅니다. 번호도 쓰지 않습니다. 발행에서 빠지는 곳이나 프로젝트 플러그인만 바뀐 머지가
이 길입니다. 문서만 바뀐 머지도 발행 대상이 바뀌면 발행됩니다. `--dry-run` 은 같은 판정을 한 줄 찍고 끝까지 돕니다.

훅의 실패(게이트나 pytest 빨강, 원격 보호에서 멈춤)는 머지 실패가 아닙니다. 「머지 훅 실패」 알림 한 건이고 큐는 서지
않습니다. 다음 머지의 발행이 클론 HEAD 와 다시 견주므로, 빠진 발행은 다음 머지가 함께 싣습니다. 빨강이 이어지면 공개
레포는 마지막 초록 판에 머뭅니다.

공개 레포 CI(`.github/workflows/ci.yml`)는 공개 레포에서만 돕니다(job 의 `if: ${{ !github.event.repository.private }}`).
작업 레포는 비공개라 머지마다 돌면 무료 실행 시간을 금세 넘고, 머지 전 확인은 로컬 게이트가 합니다. 실행 하나가 길어
발행이 겹치므로 같은 ref 의 새 실행이 앞 실행을 끊습니다(`concurrency`).

### 발행 번호와 호환 번호

발행 번호는 공개 레포 발행 커밋의 순번입니다. 첫 발행이 1이고, 발행 클론 HEAD 의 `release.json` 의 `number` 에 1을
더합니다. 발행 커밋의 제목은 `관제소 발행 r<n> — watchdog <원본 SHA 12자리>` 이고, 태그 `r<n>` 을 달아
`git push --atomic origin main refs/tags/r<n>` 한 번으로 올립니다. 원격이나 클론에 같은 태그가 이미 있으면 원격 보호처럼
아무것도 쓰지 않고 멈춥니다(종료코드 3). 사람이 원격을 보고 정합니다. 트리 뿌리의 `release.json` 은 이런 꼴입니다.

```json
{"number": 12, "compat": 1, "source": "<원본 SHA 40자리>", "published": "2026-12-03"}
```

`published` 는 한국 날짜입니다. 세션 쪽 플러그인 버전은 플러그인이 바뀐 발행에만 `0.<발행 날짜>.<발행 번호>` 로 찍힙니다.
`bin/install`·`deploy-console` 은 `release.json` 을 최상위 고정 파일로 배포 사본에 옮기고, 관제소는 `release.number()` 로 그
번호를 읽습니다. 원본 트리에는 이 파일이 없어 0 입니다.

`compat` 은 발행한 원본의 `release.COMPAT` 입니다. 발행이 머지마다 나므로 발행 번호의 차는 몇 시간 만에 벌어집니다. 그래서
설치본을 거절할지는 발행 번호가 아니라 호환 번호의 차로 잽니다. **`COMPAT` 은 서버 API 의 계약이 하위 호환이 아니게 바뀌는
커밋에서만 사람이 올립니다.** 판 B 가 만드는 계약 골든(`tests/test_server_api_contract.py`)이 바뀌는 커밋이 그 자리입니다.
골든에 `COMPAT` 값을 함께 적어 두므로, 계약이 바뀌었는데 골든의 `compat` 칸과 상수가 그대로면 시험이 빨갛게 「호환 번호를
올리거나 하위 호환이면 골든의 `compat_kept` 에 까닭을 적어라」를 찍습니다. 새 칸이나 새 경로처럼 옛 설치본이 그대로 도는
추가는 올리지 않고 그 까닭을 적습니다.

### claude-home 에서 시작한 브랜치 옮기기

전환 때 claude-home 워크트리에서 관제소 파일을 고치던 브랜치는 claude-home 으로 머지할 수 없습니다. 고친 파일은 git 충돌이
나고, 새 파일은 `watchdog-absent` 레인이 막습니다. 그 브랜치의 관제소 몫은 패치로 떠서 작업 레포 워크트리에 붙입니다.

```bash
# claude-home 쪽 — 브랜치가 main 에서 갈라진 자리부터 관제소 디렉터리 몫만, 경로는 관제소 디렉터리 기준으로 뜹니다
base="$(git -C ~/.claude merge-base main <브랜치>)"
git -C ~/.claude diff --binary "$base"..<브랜치> --relative=tools/watchdog > p.diff
# 작업 레포 워크트리 뿌리에서 붙입니다
git apply --3way p.diff
```

`--relative` 가 관제소 디렉터리 밖의 변경을 빼고 경로 앞의 접두를 떼므로 작업 레포 뿌리에 그대로 붙습니다. `--binary` 는
그림 같은 이진 파일도 싣습니다. `--3way` 는 작업 레포가 그새 움직인 자리를 충돌 표식으로 남깁니다. 붙인 뒤 작업 레포에서
게이트를 돌리고 평소처럼 머지 요청합니다. 관제소 밖 파일도 함께 고친 브랜치면 그 몫은 claude-home 에 따로 머지합니다.
이슈는 레포 태그를 하나만 달 수 있으므로 관제소 쪽을 본 이슈로 두고 claude-home 쪽은 후속 이슈로 팝니다.

## 사이트 설정(`site.toml`, 이슈 #1050)

설치마다 다른 값(관제소 주소와 바인드, 인증서 자리, 켤 플러그인과 바깥 플러그인 경로, 알림 발송처, 기본 머지 저장소,
code-server 주소)은 사이트 설정 파일 하나에 둡니다. 핵심 코드에는 중립 기본값만 있습니다.

- 자리는 `~/.watchdog/site.toml` 입니다. 환경변수 `WATCHDOG_SITE` 를 주면 그 경로를 읽습니다.
- 값은 환경변수, `site.toml`, 중립 기본값 순으로 정합니다. 환경변수 이름은 그대로 살아 있고 언제나 이깁니다.
- 절과 키, 중립 기본값은 `site.example.toml` 이 정본입니다. 읽는 코드는 `sitecfg.py` 하나입니다.
- 파일이 없으면 빈 설정으로 봅니다. 깨진 TOML 이면 `config` 를 싣는 순간 기동을 거부하고, 오류 줄에 파일 경로가 찍힙니다.
- 비밀값(토큰, 웹훅 주소, DB 비밀번호)은 이 파일에 넣지 않습니다. 지금처럼 따로 둔 파일에서 읽습니다.

사용자 관제소의 값은 claude-home 의 `tools/watchdog-personal/site.toml` 이 정본입니다. 손으로 `~/.watchdog/site.toml` 을
고치지 말고 그 파일을 고쳐 머지합니다. `bin/deploy-console` 이 배포 맨 앞에서 그 파일을 먼저 TOML 로 읽어 보고, 깨졌으면
아무것도 하지 않고 멈춥니다. 읽히면 `~/.watchdog/site.toml` 이 없을 때 깔고(권한 600), 다를 때 `diff -u` 를 찍은 뒤
덮습니다. 깔거나 덮으면 재시작이 따라옵니다. 개인 쪽에 `site.toml` 이 없는 설치(팀 설치)는 이 단계를 건너뜁니다. 개인
플러그인 배포 사본에는 이 파일이 가지 않습니다.

이슈 #1051 이 더한 절은 넷입니다. 예시와 중립 기본값은 `site.example.toml` 에 있습니다.

- 플러그인 절 `[plugins.<이름>]` 에는 그 플러그인만 읽는 값을 둡니다(`sitecfg.section("<이름>")`). ntfy 는 서버 주소
  (`server`)이고, 비면 발행하지 않고 home 의 ntfy 점검과 폰 명령 채널도 접속 실패 갈래로 갑니다. edgesquare 는 체크아웃
  (`checkout`)과 대장 자리(`devhome`)이고, meetings 는 폰 ssh 주소(`phone_ssh`)입니다. 폰 주소가 비면 녹음 인제스트가
  폰을 부르지 않고 로그 한 줄로 끝납니다. 팀 서버 주소처럼 팀이 함께 쓰는 값은 site.toml 이 아니라 그 플러그인의
  `TEAM_LITERALS` 와 상수에 있습니다.
- `[me]` 는 이 관제소를 쓰는 사람입니다(`name`, `email`). 브리핑이 git 활동을 그 작성자로 거르고, 회의록 메일이 그 주소를
  참조로 넣습니다. 비면 git 절을 모으지 않고 참조를 넣지 않습니다.
- `[[links]]` 는 드로어 「바로가기」 한 줄입니다(`id`, `label`, `url`, `hotkey`). 플러그인이 `reg.link` 로 낸 줄이
  그 뒤에 붙고, 한 줄도 없으면 「바로가기」 머리가 사라집니다. `url` 은 `http://`, `https://` 또는 `/` 로 시작하고, `hotkey`
  는 비우거나 화면 글자와 겹치지 않는 한 글자입니다. 어기면 기동을 거부합니다.
- `[backup] dir` 는 상태 저장소 백업 자리입니다(「백업 유닛」). 비면 백업과 그 점검이 함께 꺼집니다.

새 절을 읽는 코드는 머지 순간 저장소에서 바로 돕니다(백업 유닛 04:00, 회의록 인제스트 둘, 세션 셸의 `bin/notify`). 배포가
`~/.watchdog/site.toml` 을 덮기 전에 이들이 먼저 새 코드로 옛 파일을 읽으면 백업이 조용히 꺼지고 ntfy 알림이 가지 않습니다.
그래서 새 절을 더하는 판은 머지 큐에 등록하기 전에 `tools/watchdog-personal/site.toml` 을 `~/.watchdog/site.toml` 로 먼저
깝니다(`install -m 600`). 옛 코드는 모르는 절을 읽지 않으므로 먼저 깔아도 무해합니다. 이슈 #1052 의 `[paths]` 도 같은
절차로 먼저 깝니다. 빠지면 머지된 CLI 가 `cli_bin` 을 몰라 안내문에 관제소 디렉터리의 절대경로를 적습니다.

바인드가 루프백(`127.0.0.0/8`, `::1`, `localhost`)이고 인증서 파일이 없으면 관제소와 미리보기는 평문으로 뜨고,
관제소 주소 기본값도 `http://` 입니다. 루프백이어도 인증서 파일이 있으면 https 이고, 루프백이 아닌 바인드는 인증서가
없으면 기동을 거부합니다(「인증서(이슈 #732)」).

설정 값을 옮기는 판은 머지 전에 `tests/live/site-parity.py` 로 판 전후의 값 목록을 대조합니다. 같은 유닛 env 와 같은
사이트 파일로 재야 하므로, 아직 안 깐 브랜치의 유닛은 `bin/units render --out <디렉터리>` 로 렌더한 뒤
`--unit <유닛> --unit-file <디렉터리>/<유닛>` 으로 읽힙니다.

## 서버 모듈(`watchdog-server`, 이슈 #2294)

팀 이슈의 원본을 드는 서버입니다. 이슈 API(`/api/v1/`), 변경 일지, 리포트·첨부 올리기, 관제소 포털 다섯 화면, 연결 토큰을
듭니다. 세션은 띄우지 않고 알림도 보내지 않습니다. 세션은 각자 PC 의 개인 콘솔이 띄웁니다. 코드는 관제소 디렉터리의
`server/` 와 `bin/watchdog-server` 이고, 콘솔 모듈(`console`, `issues`, `ui`, `codeview`, `plugin_registry`)과 플러그인을
import 하지 않습니다(`tests/test_server_boundary.py`). API 계약과 DB 의 정본은 설계 `specs/2026-12-03-team-shape-pan-b-server-module.md`
2.3·2.4 입니다. 옛 팀 모드(`[console] mode = "team"`, 실행기, 팀 머지 큐, 계정 풀)는 이 판에서 걷었습니다. 사이트에 그 값이
남아 있으면 콘솔이 「팀 모드는 없어졌다」로 뜨기를 거절합니다.

143 에 서버를 깔고 옛 팀 콘솔에서 넘어가는 일은 판 E 몫입니다. 옛 팀 콘솔은 그때까지 마지막 발행 sha 그대로 돕니다. 아래는
서버 하나를 세우는 차례입니다.

### 자리와 설치

서버는 자기 상태 디렉터리 `~/.watchdog-server/` 와 자기 사이트 파일(`WATCHDOG_SITE`, 기본 `~/.watchdog-server/site.toml`)을
씁니다. DB·리포트·첨부 트리(`WATCHDOG_TRACKER_DB`·`WATCHDOG_REPORTS_DIR`·`WATCHDOG_FILES_DIR`)도 비어 있으면 그 아래로
심으므로(`server/conf.py`) 같은 호스트의 개인 콘솔(`~/.watchdog/`)과 섞이지 않습니다. 파이썬은 3.11 이상입니다.

```bash
<관제소>/bin/watchdog-server init                  # 스키마·세대·[server.first_ids] 시작 번호·씨앗 사람 끄기. 두 번 쳐도 같습니다
<관제소>/bin/watchdog-server user add <GitHub 아이디> --admin   # 첫 사람이자 첫 관리자. 숫자 id 는 첫 로그인이 묶습니다
<관제소>/bin/watchdog-server units --install       # 바뀔 유닛과 diff 만 찍습니다
<관제소>/bin/watchdog-server units --install --yes # 쓰고 daemon-reload, 백업 timer 켜기
systemctl --user enable --now watchdog-server.service
<관제소>/bin/watchdog-server status                # 읽기만 — 서버 판·세대·마지막 순번·표마다 다음 번호와 번호대·사람 행
```

`serve` 는 유닛이 부르는 길이고, 손으로 띄울 때도 같은 명령입니다. 상태 확인은 인증 없이 받는 유일한 끝점
`GET <서버 주소>/api/v1/health` 입니다.

### 서버 사이트 키

서버 사이트 파일의 `[console]` 절은 서버 사이트의 주소를 뜻합니다. 키 이름은 콘솔과 같고 기본값만 다릅니다.

| 키 | 값 |
|---|---|
| `[console] bind` | 기본 `127.0.0.1`. https 는 역프록시가 끝냅니다 |
| `[console] port` | 기본 8098(같은 호스트의 콘솔 8097 과 함께 뜹니다) |
| `[console] url` | 링크와 GitHub 콜백의 기준 공개 주소. `base_path` 까지 품습니다(예 `https://<도메인>/watchdog`) |
| `[console] base_path` | 역프록시 접두(예 `/watchdog`). 비우거나 `/` 로 시작하고 `/` 로 끝나지 않는 값 |
| `[console] cookie_secure` | 적지 않으면 참입니다(서버는 늘 https 뒤). 루프백 사본에서 가짜 로그인을 쓸 때만 `false` |
| `[auth.github] client_id`·`secret_file` | GitHub 앱 클라이언트 ID 와 비밀값 파일(기본 `~/.watchdog-server/github-login-secret`, 600) |
| `[server.first_ids]` | 표 이름 → 시작 번호. `init` 이 표마다 다음 번호를 그 값으로 올리고 설정 `server.first_ids` 에 남깁니다 |
| `[server.ceilings]` | 표 이름 → 상한. 빠진 표는 `teamrange.CEILINGS`. 상한을 넘는 만들기는 409 입니다 |
| `[backup] dir` | 서버 백업 자리. 비면 `~/.watchdog-server-backup` 입니다(서버는 백업을 끄지 않습니다) |

로그인은 GitHub App 의 사용자 인증이고, 사람 목록(포털 「사람」)에 없는 계정은 `/login?err=not-allowed` 입니다. 앱의 콜백
주소는 `[console] url` 뒤에 `/auth/github/callback` 을 붙인 주소입니다. 시험용 가짜 로그인 `WATCHDOG_GITHUB_FAKE=1` 은
루프백 사본에서만 받아들이고, 서버 운영 자리(`~/.watchdog-server/` 의 DB 와 사이트 파일)에서는 켜지지 않습니다.

### 포털

포털은 관리 일만 합니다. 이슈 화면은 없고, 이슈는 각자 콘솔에서 봅니다. 모든 화면은 쿠키 세션과 폼 CSRF 를 거칩니다.

| 화면 | 하는 일 |
|---|---|
| `/` | 내 콘솔이 사외 길로 이어져 있으면 `/c/<아이디>/` 로 보냅니다. 아니면 아래 첫 화면을 내고 「내 콘솔」 줄에 까닭(서버 스위치 꺼짐, 허용 안 함, 콘솔이 켜지 않음)을 적습니다 |
| `/?admin=1` | 관리 첫 화면. 쓸 수 있는 화면으로 가는 목록(관리자는 다섯, 팀원은 「내 연결 토큰」), 서버 판·세대·순번. 콘솔로 보내지 않습니다 |
| `/repos` | 팀 레포 목록·더하기·켜고 끄기 |
| `/projects` | 팀 프로젝트 목록·더하기·이름·상태·브리프 고치기(지우지 않고 상태 `done` 으로 둡니다) |
| `/settings` | 팀 설정 `team.label`·`team.version_lag`·`relay.enabled` |
| `/people` | 사람 넣기, 이름 고치기, 끄고 켜기, 관리자 정하고 내리기(마지막 사람은 끄지 못하고 마지막 관리자는 내리거나 끄지 못합니다). 잘못 넣은 사람은 확인 화면을 한 번 거쳐 지웁니다 — 한 번도 로그인하지 않았고 연결 토큰도 기록도 없는 사람만 지워지고, 기록이 붙은 사람은 확인 화면이 까닭을 적고 「대신 끄기」를 냅니다(이슈 #20104). 아이디 오타는 지우고 다시 넣습니다. 지우기는 변경 일지 `person` `delete` 로 콘솔들의 사람 목록에서도 빠집니다 |
| `/token` | 내 연결 토큰 — 콘솔이 서버에 닿을 때 싣는 `wdc_` 글. 평문은 발급 때 한 번만 보입니다 |

설치한 앱이나 바깥 링크로 서버 첫 주소를 열면 내 관제소가 뜨게 한 것입니다(이슈 #20046). 관리 화면은 콘솔 메뉴 「바로가기」의
「팀 서버 관리」(`[team] url` 이 있으면 섭니다)나 포털 머리의 이름으로 들어갑니다. 새 경로 대신 쿼리를 쓴 것은 서버가 콘솔보다
늦게 올라가도 옛 서버가 같은 첫 화면을 내게 하려는 것입니다.

포털의 쓰기는 모두 변경 일지에 한 행씩 남습니다.

**관리자와 팀원(이슈 #20049).** `/repos`·`/projects`·`/settings`·`/people` 은 관리자만 씁니다. 팀원에게는 메뉴와 첫 화면 목록에
「내 연결 토큰」만 서고, 네 화면을 주소로 열거나 폼을 보내면 까닭과 관리자 아이디가 적힌 403 입니다. API(`/api/v1/`), 연결 토큰,
사외 길은 역할을 보지 않으므로 팀원의 콘솔 연결과 동기화는 그대로입니다. 역할 칸은 `user.role` 이고, 콘솔로 가는 사람 행에는
싣지 않습니다.

관리자가 한 명도 없으면 켜진 사람 모두가 네 화면을 쓰고 화면에 그렇다고 적힙니다. 역할을 안 쓰던 서버를 올린 직후에 아무도
못 들어가는 순간이 없게 한 것입니다. 첫 관리자는 포털 「사람」의 「관리자로 정하기」나 서버 머신의 셸에서 정합니다. 포털은 켜져 있고
한 번은 로그인한 사람만 받습니다. 잘못 적은 아이디가 하나뿐인 관리자가 되면 모두가 막히기 때문입니다. 셸은 새 서버의 첫 사람도
정해야 해서 그것을 보지 않습니다. 역할을 안 쓰던 서버를 올릴 때는 새 코드를 받은 뒤 서버를 다시 띄우기 전에 셸에서 정하면 모두가
관리 화면을 쓰는 시간이 없습니다(옛 서버는 역할을 읽지 않습니다).

```bash
<관제소>/bin/watchdog-server user admin <GitHub 아이디>         # 관리자로 정합니다(서버가 떠 있어도, 멈춰 있어도 됩니다)
<관제소>/bin/watchdog-server user admin <GitHub 아이디> --off   # 내립니다. 마지막 관리자는 거절합니다
<관제소>/bin/watchdog-server status                             # 사람 행의 끝 칸이 역할입니다
```

### 콘솔에서 서버로 닿기

개인 콘솔의 사이트 설정에 `[team] url`(서버 사이트의 뿌리, 예 `https://<도메인>/watchdog`)과 `[team] token_file`(기본
`~/.watchdog/team-token`, 첫 줄, 600)을 적고, 포털 `/token` 에서 받은 토큰을 그 파일에 둡니다. 확인은
`watchdog team check` 이고, 닿으면 서버 주소·내 아이디·세대·순번을 찍고 0 으로, 고칠 것이 있으면 그것을 한 줄로 말하고
1 로 끝납니다. 서버에 닿지 못하면(연결 거절·이름 풀기·시간 초과·TLS) `팀 서버에 닿지 못했다(<주소>): <까닭> — <고칠 것>`
한 줄과 3 으로 끝납니다(`join`·`held drop` 도 같습니다). 콘솔이 언제 받고 보내는지(동기화)는 판 C 몫입니다. 팀원 PC 에서는 `bin/install --team-url <주소>
--team-token-file <경로>` 가 이 둘을 깔고 `team check` 뒤 `team join` 까지 합니다(아래 「팀 설치」).

**판 머리와 426.** 콘솔은 모든 요청에 판 머리 `X-Watchdog-Version: <호환>.<발행>`(`release.compat()`·`release.number()`)을
싣고, 서버는 모든 응답에 `X-Watchdog-Server-Version` 을 답니다. 콘솔의 호환 번호가 서버가 받는 최저보다 낮으면 서버는
`me`·`health` 밖의 요청을 426 으로 거절합니다. 콘솔은 응답마다 판 상태를 설정 `team.link` 에 바뀔 때만 적고, 그 상태가
화면 머리 띠(뒤졌으면 주황, 막혔거나 토큰이 거절됐으면 빨강)와 알림 한 건으로 드러납니다. 띠의 갱신 명령은
`~/.watchdog/install.json` 의 `src` 로 짓습니다. 요청에 칸을 더하는 커밋은 `release.COMPAT` 을 올리고 그 칸을 `teamver.server_at_least(k)` 가 참일 때만 싣는다. `COMPAT` 이 오른 발행은 서버를 그 판으로 올려야 새 칸이 실린다(판 D 3.2).

**서버 첫 번호(번호 맞추기, 판 E).** 서버를 처음 세우는 날, 합류하기 전의 작성자 콘솔에서 `watchdog team first-ids` 를
한 번 칩니다. 한 트랜잭션 안에서 일곱 표마다 서버 첫 번호(개인 DB 의 가장 큰 번호 + 1)를 재고 개인 다음 번호를 상한 + 1 로
올린 뒤, 결과를 서버 사이트에 그대로 붙일 `[server.first_ids]` 절로 찍습니다. 개인 다음 번호를 올리는 일은 되돌릴 수
없습니다. 기록은 설정 `team.cutover_ids` 에 남아 다시 쳐도 같은 숫자를 찍고 아무것도 바꾸지 않습니다. 기록이 없는데 합류한
콘솔이거나 상한을 넘는 표가 있으면 거절하고 1 로 끝납니다(기록이 있으면 합류 뒤에도 그 기록을 찍습니다). 기록이 깨졌으면
다시 재지 않고 거절합니다. `watchdog team first-ids --show` 는 그 기록을 다시 찍기만 하고 기록이 없으면
1 로 끝납니다. 서버 갱신 명령처럼 번호를 읽기만 하는 쪽은 `--show` 를 씁니다.

**부딪힘과 팀 프로젝트 입양(판 E 3.6).** 합류한 콘솔에서 `watchdog team check` 는 서버 줄 뒤에 `부딪힘 <n>` 한 줄과 부딪힘
줄을 함께 찍습니다. 부딪힘은 정보라 종료 코드는 바꾸지 않습니다. 팀 레포와 키·GitHub 이 같은 개인 레포(ㄱ)는 받기가 저절로
입양합니다. 팀 프로젝트와 키가 같은 개인 프로젝트(ㄹ)는 그대로 두고 부딪힘 줄 끝에 `watchdog team adopt-project <키>` 를
붙입니다. 사람이 그 명령을 치면 서버의 그 키 팀 프로젝트를 받아 로컬 행을 팀으로 돌립니다. 로컬 `id`·판본·마일스톤·첨부와
`default_repo` 같은 로컬 칸은 그대로이고, 이름·상태·브리프만 서버 값이 됩니다(옛 브리프는 판본 기록에 남습니다). 그 뒤
같은 프로세스가 처음부터 다시 받아 입양 전에 묶지 않았던 팀 이슈의 연결을 묶습니다. 서버에 그 키가 없거나 이 PC 에 그
프로젝트가 없거나 이미 팀이면 바꾸지 않고 1, 서버에 닿지 못하면 3 으로 끝납니다.

### 유닛

`server/systemd/*.in` 의 셋을 `watchdog-server units` 가 그 명령을 친 트리 자리로 렌더합니다. 콘솔의 배포 사본을 거치지
않습니다. 이름이 `watchdog-server*` 인 것은 같은 호스트의 콘솔 유닛(`console.service`, `backup-state.*`)과 겹치지 않게 하려는
것입니다.

| 유닛 | 하는 일 |
|---|---|
| `watchdog-server.service` | `bin/watchdog-server serve`. 서버 자리 넷(사이트·DB·리포트·첨부)을 심습니다 |
| `watchdog-server-backup.service` | `bin/backup-state --server`. `tracker.db`·`reports`·`files` 셋만 담습니다 |
| `watchdog-server-backup.timer` | 매일 04:30(콘솔 백업 04:00 과 겹치지 않게), 놓치면 다음 부팅 뒤 보충 |

### nginx 경로

서버 사이트는 역프록시 접두 하나 아래에 섭니다. 143 에서는 옛 팀 콘솔 자리 `/watchdog/` 를 물려받습니다.

| 경로 | 무엇 |
|---|---|
| `/watchdog/` 와 그 아래 화면 | 포털 |
| `/watchdog/api/v1/` | 이슈 API |
| `/watchdog/c/<아이디>/` | 사외 길의 브라우저 쪽 문(판 F). 서버 스위치가 꺼져 있으면 404 `reserved` 입니다. 아래 「사외 길」 |
| `/watchdog/relay/v1/connect` | 사외 길의 콘솔 쪽 문(웹소켓). 아래 nginx 조각이 따로 있어야 지납니다 |

nginx 는 `location /watchdog/` 하나를 두고 `proxy_pass` 를 서버 포트로 보냅니다. 143 의 기존 블록은 포트만 8097 에서 8098 로
바꾸면 되고, 전환하는 날 그 한 줄을 고친 뒤 `nginx -t` 와 **`reload` 만** 합니다(`restart` 는 사이트를 끊습니다).

```nginx
location /watchdog/ {
    proxy_pass http://127.0.0.1:8098/;     # 끝 슬래시: 접두를 떼고 넘깁니다
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_read_timeout 3600s;
    proxy_set_header Host              $host;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 200M;             # 첨부 한 파일 상한 200 MiB 와 같게(콘솔과 같은 값)
}
```

로그인 쿠키는 `Path=<base_path>/` 이므로 끝 슬래시 없는 `/watchdog` 은 `/watchdog/` 로 리다이렉트되어야 합니다. 서버가 받는
경로에는 접두가 없고, 접두를 떼는 일은 역프록시 몫입니다. 사외 길을 열 때만 그 아래에 `location /watchdog/relay/` 를
더합니다(아래 「사외 길」). `/watchdog/c/` 는 위 블록을 그대로 지납니다.

올리기 상한은 콘솔과 같습니다. 리포트 본문 8 MiB, 묶음 8 MiB·파일 200개, 한 번 올리기 17 MiB, 첨부 한 파일 200 MiB 입니다.
콘솔이 받은 것이 서버에서 거절되면 보낼 칸에 영영 남기 때문입니다.

### 사외 길(판 F, 이슈 #2294)

사외 브라우저나 폰이 팀 서버를 거쳐 **자기 콘솔**에 닿는 길입니다. 콘솔이 서버로 먼저 나가 웹소켓 하나를 열어 두고(콘솔 쪽 포트는
열지 않습니다), 서버는 `https://<도메인>/watchdog/c/<아이디>/` 로 들어온 브라우저 요청을 그 연결 위로 콘솔에 넘기고 응답을
되돌려 씁니다. 인계 이어달리기의 relay(`relay-guard`)와는 다른 길입니다(`GLOSSARY.md` 「사외 길」). 코드는 `relayproto.py`(웹소켓과
중계 프레임, 서버와 콘솔이 한 벌을 나눠 씁니다), `server/relay.py`(허브·문지기·허용), `relay_client.py`(콘솔 쪽 나가는 연결),
`bin/relay`(콘솔 상태 읽기·끄기)입니다.

**서버는 사외 요청을 평문으로 봅니다.** 사외 화면의 요청과 응답 본문은 서버 프로세스를 지나갑니다. 서버를 운영하는 사람은 그
내용을 볼 수 있다는 뜻입니다. 그래서 콘솔이 켜기 전에 이 문장을 확인 화면에 보여 줍니다. 서버 코드는 본문을 저장하지 않고
(아래 `relay.log` 는 쿼리 없이 경로의 첫 마디와 상태만 적습니다), 그래도 서버 운영자를 믿을 수 없는 자리에는 켜지 않습니다.

**한 사람 한 PC.** 사람마다 허용은 토큰 하나뿐이고(`relay_grant` 한 사람 한 행) 산 연결도 하나입니다. 같은 토큰이 다시 오면
옛 연결을 닫고 바꾸며, 다른 토큰의 산 연결이 남아 있으면 두 번째 콘솔은 409 `relay_taken` 을 받고 300초 뒤에 다시 묻습니다.
허용을 다른 토큰으로 옮기면 옛 PC 의 연결은 닫힙니다.

같은 PC 의 사본 콘솔은 토큰 파일이 같고 떠 간 DB 에 켜짐 설정이 남아 있어, 이으면 산 콘솔의 연결을 빼앗습니다. 그래서 DB 가
`~/.watchdog/tracker.db` 가 아닌 콘솔은 루프백이 아닌 팀 서버에 사외 길을 잇지 않고 상태에 「사본 DB 로 뜬 콘솔이다」를 보입니다(이슈 #2406).
팀 동기화도 같은 잣대(`teamapi.is_copy`)로 멈춥니다. 사본에서 고친 팀 이슈는 그 사본에만 남고 `/team` 에 「사본」이 섭니다(이슈 #20029).

**nginx 조각.** 143 의 기존 `location /watchdog/` 는 `Connection ""` 으로 업그레이드 머리를 지우므로 중계 연결만 따로 받는
자리를 더합니다. 이것이 사외 길을 여는 143 쪽 실행이고(`nginx -t` 뒤 **`reload` 만**), 서버 쪽 포트는 위 `proxy_pass` 와 같은
값입니다.

```nginx
location /watchdog/relay/ {
    proxy_pass http://127.0.0.1:8098/relay/;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 120s;
    proxy_send_timeout 120s;
}
```

읽기·쓰기 120초는 25초 ping 의 네 배 남짓입니다. 죽은 연결이 nginx 에 오래 남지 않게 3600초 대신 이 값을 둡니다.

**켜는 차례.** 켜는 문이 둘이고 둘 다 사람이 누릅니다.

1. 서버 스위치 — 포털 `/settings` 의 `relay.enabled`(기본 꺼짐). 꺼져 있으면 `/c/` 는 404 `reserved`, 연결 요청은 403
   `relay_off` 입니다. 서버는 이 값을 2초 캐시로 읽고, 끄면 산 연결을 닫습니다.
2. 사람마다 허용 — 포털 `/token` 의 토큰 줄 「사외 길 허용」(확인 화면에서 「허용」)입니다. 서버 안에서는
   `POST /token/relay/grant` 이고 쿠키 세션과 폼 CSRF 가 있어야 하므로 연결 토큰(Bearer)으로는 못 엽니다. 허용이 없으면 콘솔은
   403 `relay_not_allowed` 를 받고 30초마다 다시 묻습니다(콘솔 상태 「포털 허용 기다림」). 「거두기」(`/token/relay/revoke`)는
   허용 행을 지우고 그 PC 의 연결을 닫습니다. 허용은 PC 에 대한 것이고 로그아웃은 브라우저에 대한 것이라, 로그아웃은 허용을
   남기고 그 사람의 진행 중인 사외 화면 스트림만 끊습니다.
3. 콘솔 쪽 스위치 — 그 PC 콘솔 `/settings` 의 「사외 길」 칸(설정 `relay.enabled`·`relay.owner_login`). 서버가 아는 내
   아이디(`GET /me`)를 확인 화면에 보여 주고 사람이 「켠다」를 눌러야 켜집니다. 터미널에는 켜는 명령이 없습니다
   (`bin/relay` 는 `status`·`off` 뿐).

**끄는 법.** 어느 하나만 해도 사외 화면은 닫힙니다.

- 서버 스위치를 끈다(포털 `/settings`) — 모든 사람의 길이 한꺼번에 닫힙니다.
- 포털에서 그 사람의 허용을 거둔다, 또는 그 연결 토큰을 폐기한다(`/token`) — 그 사람의 연결이 닫힙니다. 토큰이 폐기되면
  콘솔은 401 로 멈춥니다.
- 그 PC 콘솔에서 끈다 — 설정 화면의 「사외 길」 칸 또는 `watchdog relay off`(`/relay/off`). 콘솔 쪽 끄기는 5초 안에 닿고
  `watchdog relay status` 가 한 줄(상태·주인·사외 주소·까닭)로 읽습니다.

**남는 틈 — 같은 출처.** 사외 길은 포털·EdgeSquare(`/esq/`)·고객 지원(`/support/`)·팀 포털(`/team/`)과 한 출처(`https://<도메인>`)에 있고,
같은 출처 검사(설계 3.6)는 그 안의 다른 앱 스크립트를 막지 못합니다. 같은 출처 스크립트는 `fetch('/watchdog/c/<아이디>/…',
{referrer: '/watchdog/c/<아이디>/', credentials: 'include'})` 로 `Referer` 를 접두 아래로 꾸밀 수 있고, 브라우저는 `Sec-Fetch-Site:
same-origin` 을 그대로 붙입니다. 2026-12-06 headless Chrome 으로 한 출처에 `/esq/page` 와 `/watchdog/c/alice/…` 를 두고 재니 서버가 받은 머리가
`Referer=…/watchdog/c/alice/`·`Sec-Fetch-Site=same-origin` 이었고 `/esq/page` 스크립트가 응답 본문을 읽었습니다. 잰 것은 본문 읽기까지이고, 콘솔 화면에 쓰기 토큰이 들어 있으니 그것도 읽힐 것으로
봅니다(추론). 반대 방향(콘솔 화면 스크립트가 같은 출처의 포털 화면을 부르는 것)도 같은 이치로 열려 있다고 보지만 재지는 않았습니다.
2026-12-08 부터는 「뒤로」가 막히지 않게 `Referer` 없이 화면을 통째로 여는 `GET` 도 받습니다(이슈 #20062). 그래서 같은 출처의 다른 앱이
`Referer` 없이 새 창으로 연 콘솔 화면도 그 앱이 읽습니다(크롬으로 제목 읽기까지 쟀습니다). 꾸민 `Referer` 로 이미 읽히던 것과 같은 범위입니다.
같은 출처 안에서 이 판의 검사로는 막을 길을 찾지 못했고, 리뷰가 권한 해법은 사외 길을 **별도 출처(하위 도메인)** 로 가르는 것입니다(설계 갈림길 1 보기 2).
그래서 143 에서 서버 스위치를 켜는 일은 이 사실을 알고 사람이 정합니다(Task 11).

**남는 틈 — 사외 길로 열지 않는 것.** code-server·웹 터미널(웹소켓), 사본 콘솔(관제소 쓰기 권한을 그대로 든다), 팀 포털 시안, 웹소켓을 쓰는
세션 서버는 사외 길로 열지 않습니다(이슈 #20059 설계 5절). 그 주소는 사외 화면에서 `/offsite/…` 안내 화면으로 바뀝니다. code-server 와
웹 터미널은 「원래 주소로 열기」와 「주소 복사」만 섭니다. `/code` 화면 미리보기의 옛 8100 주소도 같은 안내 화면이고, 새로 누르는 단추는
`/screen/…` 으로 엽니다. 관제소 호스트의 다른 포트에 뜬 사본 콘솔, 팀 포털, 웹소켓 서버는 세션이 띄운 다른 서버와 주소로 가르지 못해
「열기」도 함께 섭니다. 사본 콘솔과 팀 포털은 누르면 등록 검사가 거절해 까닭이 보이고, 웹소켓 서버는 등록돼 화면은 열리지만 웹소켓을
쓰는 부분이 움직이지 않습니다.

**`relay.log`.** 서버 DB 곁(운영 자리에서는 `~/.watchdog-server/relay.log`)에 줄 단위로 덧붙입니다. 줄 꼴은
`<시각> <아이디> <종류> <내용>` 이고 종류는 `grant`·`revoke`(내용은 토큰 이름표)와 `req`(내용은 `<메서드> <경로의 첫 마디>
<상태> <응답 본문 바이트>`), `deny`(문지기가 콘솔에 넘기지 않고 돌려보낸 요청 — `<메서드> <경로의 첫 마디> <상태> <까닭>`.
까닭은 같은 출처 403 이면 `site=… mode=… dest=… ref|noref`, 503 이면 `no_link`·`busy`·`gone`, 이슈 #20064)입니다. 로그인 전
차례(스위치·아이콘·대문자·로그인·남의 아이디)의 응답은 남기지 않습니다. 쿼리 문자열과 본문, `Referer` 주소는 적지 않습니다.
쓰지 못해도 요청은 막지 않고 서버 stderr 에 한 줄을 남깁니다. 콘솔 쪽에서는 사외 길 연결이 닫힐 때마다 ops.log 에
`RELAY 사외 길 연결이 닫혔다(<까닭>) — 받던 요청 N건을 끊었다` 한 줄이 남습니다 — 까닭 `bad_requests` 는 한 연결에서 거절(서명·번호
순서 등)이 세 번 나 콘솔이 닫은 것이고, 그때 받던 요청은 모두 실패합니다.

**서버 배포와 `assets/`.** `bin/deploy-console` 과 `bin/install` 은 `server/` 를 배포 사본에 싣지 않습니다. 서버는 전체
체크아웃에서 돌고(유닛이 그 트리 경로로 렌더됩니다), 사외 화면이 로그인 전에도 받는 앱 아이콘(`assets/console-icon*.{svg,png}`)도
그 체크아웃의 `assets/` 에서 읽습니다. 서버를 올릴 때는 그 체크아웃을 같은 판으로 맞춰야 합니다.

**확인.** 서버 하나와 콘솔 둘(alice·bob)을 임시 자리에 띄워 위 차례를 사람이 쓰는 순서 그대로 걷는 두 스크립트가 있습니다.
둘 다 진짜 `~/.watchdog`·`~/.watchdog-server`·떠 있는 서버·콘솔·컨테이너에 손대지 않습니다.

```bash
<관제소>/tests/live/relay-e2e.sh          # 서버 직결 — 허용 전후·화면·스트림·20초 기다림·50 MiB 첨부·끄기 다섯 길
<관제소>/tests/live/relay-nginx-e2e.sh    # nginx:1.26 일회용 컨테이너 경유 — 101 이 nginx 를 지나는지, 서버를 죽였다 띄워 다시 잇기
```

종료 코드는 0 모두 통과, 1 하나라도 실패, 2 준비 실패(docker·이미지가 없는 경우 포함)입니다.

### 백업과 되돌리기

`watchdog-server-backup.timer` 가 매일 04:30 에 `bin/backup-state --server` 를 부릅니다. DB 는 sqlite backup API 로 뜨고
`reports`·`files` 트리를 함께 담으며 14일을 둡니다. 스냅숏 옆 `RESTORE.md` 에는 서버 유닛(`watchdog-server.service`)과 서버 DB
자리가 적힙니다. 원본과 같은 디스크면 「같은 장치」 경고가 날마다 뜹니다. 끄지 않습니다.

**호스트 밖 사본.** 팀 이슈의 원본은 서버에만 있고 143 은 디스크가 하나라, 작성자 타워가 날마다 143 의 가장 최근 스냅숏
하나를 ssh 로 당겨 둡니다(설계 갈림길 1, 보기 1). 당기는 일은 claude-home 개인 층 home 플러그인의 배치 잡 `server-backup-pull`(매일 05:00, 처음엔 꺼 둔다)이고 전환 뒤 켭니다. 각자 콘솔의
사본은 백업으로 세지 않습니다. 콘솔은 리포트 본문과 첨부를 일부만 미리 받기 때문입니다.

**되돌리기.** 차례는 넷입니다.

1. `systemctl --user stop watchdog-server.service`
2. 스냅숏의 `tracker.db` 와 `reports`·`files` 트리를 서버 자리(`~/.watchdog-server/`)로 복사합니다.
3. `<관제소>/bin/watchdog-server new-epoch` — 세대를 바꿉니다. 바꾸지 않으면 되돌린 뒤의 변경을 콘솔이 못 받습니다.
   콘솔은 다음 받기에서 410 `epoch_changed` 를 받고 처음부터 다시 받습니다. 관리자를 정하기 전의 스냅숏이면 관리자가 없는 상태로
   돌아가니 `watchdog-server status` 로 역할을 보고 `user admin <아이디>` 로 다시 정합니다.
4. `systemctl --user start watchdog-server.service`

**복원 연습.** 스냅숏을 다른 디렉터리에 풀고 `WATCHDOG_SITE`·`WATCHDOG_TRACKER_DB`·`WATCHDOG_REPORTS_DIR`·`WATCHDOG_FILES_DIR` 를
그 아래로, `[console] port` 를 빈 포트로 준 사본 서버를 띄워 `status` 와 `health` 를 봅니다. 운영 서버의 자리는 건드리지 않습니다.

### 옛 팀 콘솔에서 남은 것

- `watchdog migrate`(plan·export·import·seal·undo)는 옛 팀 콘솔로 이슈를 옮기던 명령입니다. 코드는 남아 있고, 판 C 가 서버
  동기화에 맞게 고쳐 씁니다. 옛 차례는 이행 설계 `specs/2026-10-16-team-migration-design.md` 6.1 과 git 이력에 있습니다.
- `watchdog repo redirect <키> <주소> | --clear` 는 개인 콘솔의 한 저장소를 「머지 안 받음」으로 돌립니다(이슈 #1165). 머지 요청은
  그 주소를 알려 주며 409 로 거절합니다.

## `watchdog` 명령(이슈 #1105)

사람, 훅, 세션이 관제소 CLI 를 부르는 한 이름입니다. 원본은 관제소 디렉터리의 `bin/watchdog` 이고, 하위 명령을 같은
`bin/` 의 실행 파일로 넘깁니다.

| 친 것 | 실제로 도는 것 |
|---|---|
| `watchdog <하위 명령> [인자...]` | `<cli_bin>/<하위 명령> [인자...]`. 예: `watchdog issue-log 97 "한 줄"` |
| `watchdog proof`, `capture`, `serve` | 관제소 디렉터리 `diff-report/` 의 같은 이름 도구 |
| `watchdog diff-report` | `python3 diff-report/diff_report.py` |
| `watchdog url` | 관제소 주소 한 줄. CLI 들이 쓰는 값(`config.OPS_SVC_BASE`)과 같습니다 |
| `watchdog help` | 하위 명령 목록 |

없는 이름은 목록을 찍고 종료코드 2 로 끝납니다. `/` 가 든 이름이나 `.` 으로 시작하는 이름은 받지 않아서 `bin/` 밖의 파일은
돌지 않습니다.

**깔리는 자리.** `bin/deploy-console` 이 배포마다 `~/.local/bin/watchdog` 를 `[paths] cli_bin` 의 `watchdog` 로 가리키는
심링크로 맞춥니다. `watchdog` 은 심링크를 따라가 자기 `bin/` 을 찾으므로, 사용자 머신에서는 저장소 트리를 부릅니다. 그
자리에 사람이 둔 일반 파일이 있으면 덮지 않고 `주의:` 를 찍습니다. 치우고 다시 배포하면 깔립니다.

**PATH 전제.** 셸 PATH 에 `~/.local/bin` 이 있어야 합니다. Ubuntu 의 `~/.profile` 은 그 디렉터리가 있으면 더하지만, 처음
만들어진 직후에는 다시 로그인해야 들어옵니다. 배포는 PATH 를 재지 않습니다. 머지 워커가 치는 배포의 PATH 는 사용자 셸과
달라서 재면 매번 거짓 주의가 되기 때문입니다.

**확인.** 새 셸에서 다음 셋이 돌면 됩니다.

```bash
watchdog issue-log --help      # usage: issue-log <이슈번호> "<로그 한 줄>"
watchdog url                   # 관제소 주소
watchdog proof --help          # usage: proof [-h] {dir,prompt,status} ...
```

## 팀 설치(`bin/install`, 이슈 #1108)

팀원은 발행 레포를 `git clone` 하고 그 자리에서 `bin/install` 을 한 번 돌립니다. 갱신은 `git pull` 뒤 `bin/install` 을 다시
돌리는 것입니다. 단계마다 이미 된 것은 건드리지 않고 그렇다고 찍으므로 몇 번을 돌려도 결과가 같습니다. 사용자 머신(사무실타워)은
이 명령을 쓰지 않고 지금처럼 `bin/deploy-console` 로 배포합니다. 있는 `~/.watchdog/site.toml` 이 `[paths] cli_bin` 을 적었으면
사용자 머신으로 보고 아무것도 쓰지 않고 「사용자 머신 — bin/deploy-console 을 써라」로 멈춥니다(팀 초안은 `cli_bin` 을 비웁니다).

```bash
git clone <발행 레포> && cd <클론>
bin/install --webhook-file <웹훅 URL 한 줄이 든 파일> \
    --team-url <팀 운영자가 알려 주는 주소> --team-token-file <연결 토큰 파일>   # 서버 없이 쓰려면 --no-team
```

웹훅과 연결 토큰은 입력으로 받아도 됩니다(화면에 안 보입니다). install 이 하는 일은 아래 단계입니다.

| 단계 | 하는 일 |
|---|---|
| 1 전제 | Python 3.11 이상, git, claude(`claude --version` 의 판도 찍습니다 — 10초 안에 못 읽으면 「판 모름」, 막지 않습니다), systemd 사용자 서비스. claude 설정의 `crossSessionInbound` 가 `"accept"` 가 아니면 안내만 합니다(설정 파일은 고치지 않습니다) |
| 0 판 | 클론의 발행 번호·호환 번호와 지난 설치(배포 사본)의 발행 번호. 배포 자리가 정해져야 읽으므로 쓰기 전 검사 뒤, 1단계 다음에 찍습니다. 클론이 더 낮으면 「옛 판으로 내린다」만 찍고 이어 갑니다(`git checkout r<n> && bin/install` 이 되돌리는 길) |
| 2 | `~/.watchdog`(700) |
| 3 | 콘솔 토큰(600) |
| 4 | `site.toml` 초안과 Discord 웹훅. 팀 서버 주소를 받았으면 초안에 `[team] url` 을 적고, 없으면 그 절을 주석으로 둡니다 |
| 4-1 팀 서버 | 주소는 `--team-url`, 없으면 있는 `site.toml` 의 `[team] url`, 그것도 없으면 묻습니다(`--yes`·`--dry-run` 은 묻지 않고 개인으로). `https://` 만 받습니다(루프백만 `http://`). 코드에 기본 주소는 없습니다. 있는 `site.toml` 의 `[team] url` 과 다른 `--team-url` 을 주면 그 한 줄만 바꾸고 「팀 서버 주소를 바꾼다: <옛> → <새>」 를 찍습니다(같으면 아무 줄도 없습니다). 주소가 없으면 4-2 를 건너뜁니다 |
| 4-2 연결 토큰 | `~/.watchdog/team-token`(600). `--team-token-file` 을 주면 그 첫 줄로 둡니다(이미 있어도 바꿉니다 — 토큰을 새로 받은 날). 주지 않으면 없을 때만 입력으로 받습니다. 꼴은 `wdc_` 와 43자의 URL 안전 글자이고, 값은 찍지 않고 argv 가 아니라 표준입력으로 넘깁니다. `--yes` 인데 토큰이 없으면 포털 주소를 안내하고 8단계의 서버 확인을 건너뜁니다(실패로 끝내지 않습니다) |
| 4-3 개인 번호대 | `teamrange.reserve` — 일곱 표의 다음 번호를 개인 번호대 첫 번호(이슈 20001)로 올립니다. 옛 행은 그대로이고 몇 번 돌려도 같습니다. `--no-team` 이어도 합니다 |
| 5~7 | 배포 사본(`release.json` 이 함께 갑니다), systemd 유닛, `watchdog` 명령과 세션 쪽 플러그인 `watchdog` |
| 8 확인 | 관제소가 200 으로 답하는지 보고 시험 알림을 1건 보낸 뒤 「Discord 에 도착했나요? [y/N]」 를 묻습니다. N 이면 0 이 아닌 값으로 끝납니다. 주소와 토큰이 있으면 이어서 `watchdog team check` → 통과하면 `watchdog team join` |
| 9 기록 | `~/.watchdog/install.json`(600) — `{"src": 클론 자리, "release": "<호환>.<발행>", "at": 시각}` |

- **팀 서버 확인은 설치를 실패로 끝내지 않습니다.** `team check` 가 실패하면 그 출력 아래에 갈래별 한 줄을 찍습니다 —
  서버에 닿지 못했으면 「주소와 망을 확인하고 watchdog team check」, 토큰을 받지 않으면 「포털 <주소>/token 에서 토큰을 새로
  받아라」, 판이 폭 밖이면 「이 클론이 호환 <Ck>(r<Cn>), 서버가 호환 <Sk>(r<Sn>)다 — git pull 뒤 다시」. 갈래마다 끝에
  「고친 뒤: watchdog team check && watchdog team join」 을 더합니다. `join` 이 로컬 번호를 이유로 멈추면(`teamrange.check_join`)
  그 출력을 그대로 보이고 역시 0 으로 끝납니다.
- **이미 합류.** `teamrange.joined` 가 참이고 `team.state` 가 `left` 가 아니면 install 은 `join` 을 부르지 않고
  「이미 합류 — watchdog team status 로 본다」만 찍습니다. 판 C 의 `join` 은 다시 합류(커서를 잇는다)로 끝나므로, 이 판정은
  install 쪽에 두었습니다 — 몇 번 돌려도 같게.
- **`install.json`.** 콘솔 띠가 갱신 명령(`cd <src> && git pull && bin/install`)을 적을 때 읽습니다. 지금 파일의 `src`·`release`
  와 같으면 다시 쓰지 않습니다(`at` 만 바뀌는 다시 쓰기는 「두 번 돌린 HOME 이 같다」를 깹니다). `.site.installed`(site.toml
  해시)와는 하는 일이 달라 둘 다 둡니다.

- **배포 사본 자리.** `site.toml` `[paths] deploy_dir` 입니다. 초안 값은 홈 아래 `watchdog` 입니다. 다만 발행 레포 이름도
  `watchdog` 이라 홈에서 그냥 `git clone` 하면 클론이 바로 그 자리가 됩니다. 그 자리가 클론 자체이거나 그 안·위이면 초안은
  `~/.local/share/watchdog` 으로 잡고 그렇다고 한 줄 찍습니다. 이미 있는 `site.toml` 의 `deploy_dir` 가 클론·홈·`~/.watchdog`
  과 겹치면 토큰이나 웹훅을 쓰기 전에 멈추고 고칠 자리를 알려 줍니다. `deploy_dir` 를 클론 밖 전용 자리로 고친 뒤 다시 돌립니다.
- **배포 사본.** 그 자리에 `bin/deploy-console` 과 같은 복사 단계로 옮깁니다. install 은 deploy-console 의 울타리
  (`# >>> 이름` … `# <<< 이름`)를 이름으로 떼어 싣고, 거기에 `bin/` 실행 파일, `diff-report` 의 `proof`·`capture`·`serve`,
  `systemd/` 템플릿을 더 옮깁니다. 그래서 `watchdog proof` 같은 명령이 배포
  사본에서 풀립니다. 저장소 트리에서만 뜻이 있는 `deploy-console`·`install`·`publish`·`claude-test`·`regen-msr-subset` 은
  옮기지 않습니다. 개인 site.toml 설치, `cli_bin` 필수 검사, launcher 대조, 인증서 게이트처럼 사용자 머신에만 맞는 단계는
  deploy-console 에만 있습니다.
- **`site.toml` 초안.** 없을 때만 씁니다(이름, 메일, 켤 플러그인 없음, 발송처 `discord`, 배포 자리). 이미 있으면 덮지 않고 초안과의
  차이만 보입니다. google·meetings·ntfy 플러그인은 저마다 자격증명이나 서버가 있어야 돌아서 초안은 아무것도 켜지 않습니다.
  켜려면 `[plugins] enabled` 에 이름을 더하고 install 을 다시 돌립니다. 콘솔은 플러그인과 발송처를 뜰 때 읽으므로, install 은
  설치를 마칠 때 그 `site.toml` 의 해시만 `~/.watchdog/.site.installed`(600)에 남기고 다음 실행에서 파일이 달라졌으면 콘솔을
  다시 띄웁니다.
- **웹훅은 필수입니다.** `~/.watchdog/discord-webhook` 이 없고 `--webhook-file` 도 입력도 없으면 배포 사본을 깔기 전에 멈춥니다.
  이미 있는 파일도 `--webhook-file`·입력과 같은 꼴 검사(http(s) 주소 한 줄)를 거치고, 틀리면 값을 찍지 않고 멈춥니다.
  `--dry-run` 은 웹훅이 없어도 멈추지 않고 「여기서 묻거나 멈춘다」를 찍은 뒤 나머지 단계를 이어 보입니다.
- **WSL2.** `systemctl --user` 가 안 되면 `/etc/wsl.conf` 에 `[boot]` 절의 `systemd=true` 를 넣으라는 안내를 찍고 멈춥니다.

| 플래그 | 뜻 |
|---|---|
| `--yes` | 묻지 않습니다. 웹훅은 파일이나 `--webhook-file` 로만 받고, 도착 질문은 「예」로 칩니다(발송 성공까지만 잽니다). 팀 서버 주소도 묻지 않습니다 |
| `--team-url <주소>` | 팀 서버 주소 — `https://`, 루프백만 `http://`. 없으면 묻습니다(`--yes` 면 묻지 않고 개인으로) |
| `--team-token-file <경로>` | 연결 토큰을 이 파일 첫 줄에서 읽습니다 |
| `--no-team` | 팀 서버 단계(4-1·4-2·8 의 서버 확인)를 건너뜁니다 — 개인으로만 씁니다 |
| `--no-systemd` | 유닛 설치와 콘솔 기동·200 확인을 건너뜁니다. 시험 알림과 도착 질문은 그대로입니다 |
| `--no-claude-plugin` | claude 가 없어도 멈추지 않고, 세션 쪽 플러그인은 배포 사본에 복사만 합니다 |
| `--dry-run` | 아무 데도 쓰지 않고 할 일만 찍습니다. 시험 알림도 보내지 않습니다 |
| `--name`, `--email` | 초안의 `[me]` 값입니다. 없으면 `git config --global` 의 값을 씁니다 |

### 되돌리기(`bin/uninstall`, 이슈 #20107)

`bin/install` 의 짝입니다. 같은 클론에서 돌리면 설치가 깐 것을 걷고, 이슈 DB·토큰이 든 `~/.watchdog` 는 지울지 묻고 기본으로
남깁니다. 배포 사본의 `bin/` 에는 옮기지 않습니다(지우는 자리 안에서 돌면 셸이 읽던 스크립트가 사라집니다). 사용자 머신(`site.toml`
이 `[paths] cli_bin` 을 적었다)이거나 `site.toml` 을 못 읽으면(사용자 머신인지 가릴 수 없다) 아무것도 바꾸지 않고 멈춥니다.
몇 번을 돌려도 결과가 같습니다.

| 단계 | 걷는 것 | 건드리지 않는 경우 |
|---|---|---|
| 1 확인 | 배포 자리를 `[paths] deploy_dir`(없으면 `~/.local/bin/watchdog` 심링크)에서 읽습니다 | 홈·`~/.watchdog`·클론과 겹치거나, 있는데 배포 사본 표식(`console.py`, `bin/units`)이 없거나 git 저장소면 그 자리를 믿지 않고 2~5단계를 모두 건너뜁니다 |
| 2 유닛 | `~/.config/systemd/user` 에서 배포 자리를 가리키는 `.service` 와 같은 이름의 `.timer`·`.path` 를 stop·disable 하고 지운 뒤 `daemon-reload` | 다른 자리를 가리키는 유닛, `--no-systemd`(유닛이 남았으면 5단계도 건너뜁니다) |
| 3 PATH | `~/.local/bin/watchdog` | 배포 사본의 `bin/watchdog` 가 아닌 곳을 가리키거나 심링크가 아닐 때 |
| 4 플러그인 | `watchdog@watchdog`(user 범위)와 디렉터리 마켓 `watchdog` | 마켓이 다른 자리를 가리킬 때, `--no-claude-plugin` |
| 5 배포 사본 | 배포 자리 통째 | 1 확인을 통과하지 못했을 때 |
| 6 기록 | `~/.watchdog/install.json`, `.site.installed` | — |
| 7 데이터 | `~/.watchdog` — 묻고 `y` 일 때만 지웁니다. 팀 서버로 못 보낸 줄이 있으면 그 수를 함께 보입니다 | 기본(Enter), `--yes` |

팀 서버 쪽 사람 등록과 연결 토큰은 서버에 남습니다. `watchdog team leave` 는 이 머신 DB 의 표식만 바꾸므로 되돌리기가 부르지
않고, `[team] url` 이 있으면 「팀 운영자에게 말해 지운다」를 안내합니다. claude 설정(`~/.claude/settings.json`)·linger·클론 폴더도
건드리지 않습니다. 플래그는 `--yes`(묻지 않고 데이터를 남긴다), `--dry-run`(할 일만 찍는다), `--no-systemd`, `--no-claude-plugin`
넷입니다.

## launcher 설치(`~/bin/`)

claude-run 타깃(타워)은 `bin/subexec-claude-run` 과 `bin/hub-term` 을 `~/bin/` 에 설치해 씁니다. 콘솔이 wrapper 의 출력
형식에 기대어 살기 때문에 둘은 같은 배포에서 맞춰야 합니다. 발사 타깃이 이 머신이면 `bin/deploy-console` 이 저장소와 다르거나
없는 wrapper 를 찾아 콘솔과 같이 깝니다(이슈 #1129). 머지 큐의 자동 배포도 같은 길을 타므로 wrapper 를 고친 머지에 손 설치
단계는 없습니다. 발사 타깃이 원격이면 이 드리프트는 재지 못하고 `주의:` 만 찍습니다. 그 머신의 `~/bin/` 은 거기서 아래
「원격 타깃 설치」대로 깝니다.

### 순서: wrapper 를 먼저

wrapper 인자를 추가하는 변경은 wrapper 를 먼저 재설치하고 콘솔을 배포합니다. 새 wrapper 는 옛 호출에 하위 호환이고, 옛
wrapper 는 새 인자를 조용히 무시합니다. 그래서 순서가 뒤집히면 발사는 성공하면서 카드에서 고른 옵션만 소리 없이
떨어집니다(#45 리뷰). `bin/deploy-console` 은 모든 게이트를 지난 뒤, 콘솔 사본을 덮기 전에 wrapper 를 깔아 이 순서를
지킵니다. 제자리에서 덮지 않고 옆 이름(`~/bin/.<이름>.new.<pid>`)에 쓴 뒤 이름을 바꿔 끼우므로 도는 중인 발사는 옛 파일을
끝까지 읽습니다.

### 적용 확인

배포 출력에 `설치: ~/bin/<이름>` 이 찍히고 배포가 성공으로 끝나면 깔린 것입니다. 관제소 디렉터리에서 친
`diff bin/subexec-claude-run ~/bin/subexec-claude-run` 이 아무것도 찍지 않는 것이 같은 판정입니다. `실패: ~/bin/… 를 못
깔았다` 가 찍히면 콘솔 사본은 옛것 그대로이니 안내된 `cp` 를 친 뒤 다시 배포합니다.

### 원격 타깃 설치

1. 변경이 메인 체크아웃에 머지되어 있는지 확인합니다.
2. 그 머신에서 `cp bin/subexec-claude-run ~/bin/subexec-claude-run` 과 같은 꼴로, 바뀐 wrapper 를 복사합니다(`hub-term` 도
   같습니다).
3. 콘솔 쪽 변경이 있으면 「배포 절차」를 이어서 밟습니다.

되돌리기는 저장소에서 그 변경을 되돌린 뒤 다시 배포하는 것입니다. `~/bin` 만 옛것으로 돌리면 다음 배포가 저장소의 것으로
다시 깝니다.

## systemd 유닛

관제소의 상주 서비스와 timer 는 systemd user 유닛입니다. 유닛은 소유자의 템플릿에서 렌더해 `~/.config/systemd/user/` 에
설치합니다(이슈 #1053). 로직은 `units.py`, 명령은 `bin/units` 입니다.

- 템플릿 자리는 핵심이 관제소 디렉터리의 `systemd/<유닛 이름>.in`, 플러그인이 `<플러그인>/systemd/<유닛 이름>.in` 입니다. 켠
  플러그인(`[plugins] enabled`, 환경변수 `WATCHDOG_PLUGINS`)의 몫만 렌더되고 배포가 요구합니다. google 을 끈 설치에는
  `calsync`·`weekly-report` 유닛이 없습니다.
- 개인 플러그인의 유닛(home 의 `subexec`·`ttyd-term`·`ttyd-btop`, mangru 의 셋)은 `tools/watchdog-personal/<플러그인>/systemd/`
  에 있습니다. 개인 사본 경로는 배포와 같은 `-personal` 꼬리 관례로 짓습니다(`@DEPLOY_DIR@-personal/…`).
- 자리표시자는 일곱입니다. `@WD_DIR@` 는 세션 CLI 의 부모(`[paths] cli_bin`, 없으면 관제소 디렉터리), `@DEPLOY_DIR@` 는
  `[paths] deploy_dir`(없으면 `@WD_DIR@` 와 같은 값), `@TLS_CERT@`·`@TLS_KEY@` 는 `[tls]`, `@CONSOLE_BIND@` 는
  `[console] bind`, `@PYTHON@` 은 `[console] python`(기본 `/usr/bin/python3`)입니다. 홈 아래 경로는 systemd 지정자 `%h/<상대>` 로 채웁니다. 모르는 `@대문자@` 가 있으면 렌더를
  거절합니다. 파이썬 인터프리터는 `@PYTHON@` 로 채웁니다. 자리표시자 하나뿐인 줄이 빈 값이면 그 줄이 통째로 빠집니다.

| 명령 | 하는 일 |
|---|---|
| `bin/units render [--out DIR]` | 켠 소유자의 유닛을 `<소유자>` 탭 `<유닛 이름>` 줄로 찍는다. `--out` 이면 빈 디렉터리에 렌더한 파일을 쓴다 |
| `bin/units check` | 렌더 결과와 설치본을 대조한다. 읽기만 한다. 없음, 다름, 심링크, enable 안 된 timer 가 실패(종료코드 1) |
| `bin/units install [--yes]` | `--yes` 없이는 바뀔 파일과 diff 만 찍는다. `--yes` 면 쓰고 `daemon-reload` 한 번, timer 를 켜고(enable) active 가 아니면 띄운다(start). 재시작은 안 한다 |

> **주의** 설치(`install --yes`)는 사람이 칩니다(결정 1049.7). 배포(`bin/deploy-console`)는 `render` 와 `check` 만 부릅니다.

개인 템플릿은 저장소에서 읽어야 합니다. 사이트 설정 `[plugins] path` 는 배포 사본(`<배포 자리>-personal`)이라, 그대로 두면
아직 배포하지 않은 개인 템플릿 대신 옛 사본을 읽습니다. 그래서 `bin/units` 를 칠 때는 관제소 디렉터리에서
`WATCHDOG_PLUGIN_PATH=../watchdog-personal`(개인 묶음 자리, 위 「무엇을 옮기는지」)을 앞에 붙입니다. `bin/deploy-console` 도
두 호출에 개인 묶음 자리를 줍니다. 자리표시자 값은 템플릿이 놓인 자리와 무관하므로 결과 글자는 같습니다.

### 유닛 목록

전체 목록과 소유자는 `bin/units render` 가 찍습니다. 사람이 자주 보는 것은 다음입니다.

| 유닛 | 역할 |
|---|---|
| `watchdog.timer` + `watchdog.service` | 5분 주기. service 는 oneshot 이고 핵심 tick 러너 `tick.py` 를 돌린다 |
| `subexec.service` | 명령 구독, 상주 |
| `console.service` | 웹, 상주 |
| `batch.timer` + `batch.service` | 배치(이슈 #68). 아래 「배치 유닛」 |
| `backup-state.timer` + `backup-state.service` | 상태 백업(이슈 #531). 아래 「백업 유닛」 |
| `talk-index.timer` + `talk-index.service` | 10분마다 대화 발화 캐시를 갱신하고, 이어 본문 색인을 한 번 맞춘다. 아래 「본문 색인(이슈 #1382)」 |
| `weekly-report.timer` | 목 08:20 gmail 초안. 성격이 달라 배치에 넣지 않고 그대로 둔다. 판 G 부터 서비스는 배포 사본의 `<배포 자리>/plugins/google/weekly_report.py` 를 돈다 |

ops-svc.service 는 console.service 로 대체되었습니다. 마이그레이션할 때는 `disable --now ops-svc` 뒤에 console 을
enable 합니다. `/op`, `/confirm` 경로와 포트가 그대로라 기존 알림 버튼과 호환됩니다.

감시(`watchdog.service`), 배치(`batch.service`), 폰 명령(`subexec.service`)은 개인 플러그인 사본(`<배포 자리>-personal`)을
싣습니다. 그 경로와 알림 발송처는 콘솔처럼 사이트 설정 `[plugins] path`·`[notify] sinks` 에서 받고, 유닛 env 에 박지
않습니다(이슈 #1050·#1053). 사이트 설정에서 경로가 빠지면 tick 이 home 플러그인을 못 찾아 인프라 감시가 오류 줄 없이
멈추고, 배치 payload 의 알림 줄이 phone-say 대신 기본 `bin/notify` 로 채워집니다.

### 유닛 설치와 변경

> **주의** 템플릿을 더하거나 고치면, 이 절차를 밟기 전까지 `bin/deploy-console` 이 실패합니다. 유닛 드리프트 게이트가
> 미설치나 다름으로 잡기 때문이고, 그것이 그 게이트의 목적입니다.

1. 관제소 디렉터리에서 `WATCHDOG_PLUGIN_PATH=../watchdog-personal python3 bin/units install` 을 쳐서 바뀔 파일과 diff 를
   봅니다. 각 줄의 `new`·`changed`·`symlink` 가 쓸 까닭입니다.
2. 같은 명령에 `--yes` 를 붙여 칩니다. 바뀐 파일을 쓰고(심링크였던 자리도 일반 파일이 됩니다) `systemctl --user daemon-reload`
   를 한 번 칩니다. enable 안 된 timer 는 `enable`(`--now` 없이), `.wants` 링크가 설치 자리 밖을 가리키는 timer 는
   `reenable` 합니다. 파일을 쓰고 `daemon-reload` 를 빠뜨리는 일이 이 명령으로는 생기지 않습니다(이슈 #961).
3. 상주 서비스(`console`, `subexec`, ttyd 둘)는 다음 재시작에 새 정의로 뜹니다. 새 timer 를 지금 한 번 돌리려면
   `systemctl --user start <이름>.service` 를 칩니다.
4. 「배포 절차」를 밟습니다.

적용 확인:

- 같은 꼴의 `bin/units check` 가 `유닛 N개 — 설치본과 같다` 를 찍고 0 으로 끝납니다.
- `systemctl --user list-timers <이름>.timer` 에 다음 실행 시각이 보입니다.
- `bin/deploy-console` 이 유닛 쪽 `실패:` 없이 지나갑니다.

되돌리기: timer 를 끄려면 `systemctl --user disable --now <이름>.timer` 를 칩니다. 다만 그 템플릿이 켠 소유자에 남아 있는 한
배포 게이트가 enable 안 된 timer 를 실패로 잡습니다. 유닛을 아예 거두는 것이라면 저장소에서 그 템플릿을 지우거나 그
플러그인을 끄고, 설치본은 `systemctl --user disable --now` 뒤 손으로 지웁니다(`bin/units` 는 설치본을 지우지 않습니다).
유닛 내용을 되돌리는 것이라면 저장소를 되돌린 뒤 1~4단계를 다시 밟습니다.

### 유닛 드리프트 게이트(2026-08-19)

유닛 설치는 `bin/deploy-console` 이 잽니다(2026-08-19). 켠 소유자의 렌더 결과가 `~/.config/systemd/user/` 에 없거나 다르거나
심링크이면, 또는 timer 가 enable 되어 있지 않으면 배포가 실패합니다. 대조는 `bin/units check` 한 줄이고 렌더 결과로
합니다(이슈 #1053). 심링크를 실패로 세는 것은 저장소 파일을 가리키던 설치본(판 D 전의 `calsync` 둘)이 템플릿 이사 한 번에
끊겼기 때문입니다.

이 게이트가 없던 동안 `batch.{timer,service}` 는 설치 절차를 아무도 밟지 않아 한 번도 자동으로 돈 적이 없었습니다. 실행 이력은
손으로 누른 2건뿐이었고, 그 사이 배포는 매번 초록이었습니다. 유닛을 재지 않는 배포는 "코드를 옮겼다"까지만 말합니다.

파일이 같아도 `daemon-reload` 를 빠뜨렸으면 배포가 실패합니다(이슈 #961). 재시작 전에 재시작할 서비스와 렌더한 유닛마다
`systemctl --user show -p NeedDaemonReload --value` 를 물어 `no` 가 아니면 멈춥니다. 옛 정의로 재시작한 콘솔은 옛 env 로
떠서, 개인 플러그인이 「플러그인 꺼짐」 알림도 없이 빠질 수 있기 때문입니다. 고치는 법은 `systemctl --user daemon-reload`
한 줄입니다.

### 메모리 부족 정책(이슈 #20112)

systemd 는 기본으로, 메모리 부족 때 커널이 프로세스 하나를 죽이면 그 유닛이나 범위(scope)의 나머지도 모두 죽입니다
(`OOMPolicy=stop`). tmux 창 하나가 범위 하나라서, 세션이 띄운 크롬 하나가 죽으면 같은 범위의 데몬과 bg 세션이 함께 죽습니다.
2026-12-08 에 세션 일곱이 그렇게 사라졌습니다. `systemd/user.conf.d/watchdog-oom.conf` 는 사용자 매니저의 기본값을
`continue` 로 바꿔, 커널이 고른 프로세스만 죽고 나머지는 살게 합니다.

이 파일은 유닛이 아니라 사용자 매니저 설정입니다. 그 사용자의 모든 user 유닛에 걸리므로(정책을 따로 적은 유닛은 빼고)
`bin/units`·`bin/install`·배포는 깔지도 재지도 않습니다. 사람이 기계마다 한 번 깝니다.

깔기(관제소 디렉터리에서):

```bash
install -D -m 644 systemd/user.conf.d/watchdog-oom.conf ~/.config/systemd/user.conf.d/watchdog-oom.conf
systemctl --user daemon-reload
```

적용 확인:

- `systemctl --user show -p DefaultOOMPolicy` 가 `DefaultOOMPolicy=continue` 를 찍습니다.
- 이미 떠 있던 범위도 바뀝니다. `systemctl --user show 'tmux-spawn-*.scope' -p Id -p OOMPolicy` 가 모두 `continue` 입니다.
  세션을 다시 띄우거나 `daemon-reexec` 를 칠 일은 없습니다(systemd 259 에서 잰 것입니다).

되돌리기: 파일을 지우고 다시 읽힙니다. 떠 있는 범위도 `stop` 으로 돌아갑니다.

```bash
rm ~/.config/systemd/user.conf.d/watchdog-oom.conf
systemctl --user daemon-reload
```

메모리 부족 자체를 막지는 않습니다. 커널이 세션 프로세스를 고르면 그 세션은 죽습니다. 그렇게 작업 중에 사라진 회차는 배치가
폰에 알립니다([`components.md`](components.md) 「작업 중 사라진 회차 알림」).

### 배치 유닛(이슈 #68)

`bin/units install --yes` 가 `batch.{timer,service}` 를 설치하고 timer 를 켭니다(절차는 「유닛 설치와 변경」). 10분마다
`batch.py` 가 due 잡을 확인합니다. 잡이 늘어도 유닛은 이것 하나이고, 잡 정의는 `batch_job` 표에 있습니다.

### 백업 유닛(이슈 #531)

매일 04:00 에 `bin/backup-state` 가 `tracker.db`, 본문 트리 다섯을 백업 자리의 `<날짜>/` 로 뜨고, 14일
지난 스냅샷을 지웁니다. 하루치는 144MiB 입니다(`du -sb` 실측. `du -sh` 의 147M 은 블록 점유라 다른 잣대입니다).

목적지는 `$HOME` 밖이고 원본과 다른 디스크입니다(타워의 장치 이름과 여유는 개인 문서에 있습니다). 같은 디스크면 디스크
고장을 막지 못합니다. 자리는 site.toml `[backup] dir` 로 정합니다(이슈 #1051). 비어 있으면 `bin/backup-state` 는
「백업 꺼짐」 한 줄과 0 으로 끝나고, 핵심 자체 점검의 백업 점검도 빠집니다([`monitoring.md`](monitoring.md) 「점검 세트」).

진입점이 `bin/*` 이라 배포 사본(배포 자리)이 아니라 저장소에서 돕니다(`mangru-pull.service` 와 같은 자리). 옛 자리
`~/.watchdog/backup/` 은 이 도구가 더 이상 보지 않습니다. 거기 남은 스냅샷은 운영자가 치웁니다.

> **주의** 목적지 디렉터리는 운영자가 미리 만듭니다(관제소를 돌리는 `<사용자>` 소유). 폴백도 `ConditionPathIsDirectory=` 도 일부러 두지
> 않았습니다. 폴백은 같은 디스크로 되돌아가는 길이고, condition 실패는 systemd 가 성공으로 세는 '건너뜀'이라 백업이 조용히
> 0건이 됩니다. 디렉터리가 없으면 크게 실패하는 쪽이 맞습니다.

설치 절차:

1. site.toml `[backup] dir` 의 디렉터리가 있고 `<사용자>` 소유인지 확인합니다.
2. 「유닛 설치와 변경」의 1~2단계로 `backup-state.{timer,service}` 를 설치합니다. timer 는 `bin/units install --yes` 가
   켜고 띄웁니다(새 설치는 지난 실행 기록이 없어 바로 돌지 않고 다음 04:00 에 처음 돕니다).

이 절차를 밟기 전에는 `bin/deploy-console` 이 실패합니다. 유닛 드리프트 게이트가 새 유닛 둘을 미설치로 잡기
때문입니다.

적용 확인은 `systemctl --user is-enabled backup-state.timer` 가 `enabled` 인 것, 그리고 다음 04:00 이 지난 뒤
`[backup] dir` 의 디렉터리에 그날 날짜 디렉터리가 생긴 것입니다. 되돌리기는 「유닛 설치와 변경」의 되돌리기와 같습니다.

### 본문 색인(이슈 #1382)

통합검색의 관제소 갈래와 대화 1층은 본문 색인 `~/.watchdog/search`(사이트가 바꾸려면 환경변수 `WATCHDOG_SEARCH_DIR`)를 읽습니다.
안에는 `search.db`, 잠금 파일 `.lock`, 심볼 색인 `symbols/`(edge 저장소 develop 의 `git archive` 에서 짓습니다)가 있습니다. 짓는 쪽은 콘솔 프로세스의 색인
스레드이고, `talk-index.service` 의 두 번째 단계(`indexer.py once`)가 백업입니다. 콘솔이 내려가 있어도 색인이 10분 넘게
낡지 않게 하려는 것입니다.

- 이 자리는 백업에 넣지 않습니다. 원천(tracker DB, 리포트, 회의록·메모, 대화 캐시, edge 저장소의 develop)에서 다시 지을
  수 있는 파생물입니다. 지우면 콘솔의 색인 스레드나 다음 타이머 회차가 다시 짓습니다. 그동안 검색 화면은 0행과 「본문
  색인이 아직 없다」나 「본문 색인을 짓는 중이다」를 냅니다.
- 첫 기동은 원천 순서대로 짓습니다(tracker, 리포트, 플러그인 파일 갈래, 대화, 심볼). 회의록·메모 갈래는 콘솔 프로세스에서만
  짓습니다. 타이머의 1회 실행은 그 갈래를 건드리지 않습니다.
- 색인 스키마 판(`indexer.SCHEMA_VERSION`)을 올리는 배포는 콘솔을 함께 다시 띄웁니다. 옛 콘솔의 색인 스레드와 새 타이머의 `once` 가 판이 다른 서로의 색인을 번갈아 지우고 다시 짓습니다.
- 백업 단계는 `ExecStart=-…` 라서 원천 하나가 실패해도 `talk-index.service` 가 failed 가 되지 않습니다. edge 저장소의
  develop 을 못 읽는 머신에서는 심볼 원천이 늘 실패합니다. 원천별 상태는 관제소 디렉터리에서
  `python3 indexer.py stats` 로 봅니다.

이 판을 깔 때는 유닛 정의가 바뀌었으므로(`talk-index.service` 에 줄이 늘었다) 「유닛 설치와 변경」 1~2단계를 사람이 밟습니다.
`bin/units install` 이 찍는 계획에서 `talk-index.service` 가 `changed` 로 나오고 diff 가 두 번째 `ExecStart` 줄과 그 주석뿐인지
확인한 뒤 `--yes` 를 붙여 칩니다. 이 단계를 밟기 전에는 유닛 드리프트 게이트가 `bin/deploy-console` 을 실패시킵니다.

적용 확인은 `systemctl --user cat talk-index.service` 에 `indexer.py once` 줄이 보이는 것, 다음 타이머 회차 뒤
`python3 indexer.py stats` 의 원천마다 `asof` 가 선 것입니다. 되돌리기는 「유닛 설치와 변경」의 되돌리기와 같습니다.

## 알림 발송처(이슈 #949)

알림이 어디로 나가는지를 정하는 설정입니다. 핵심이 싣는 발송처는 Discord 웹훅 하나입니다.

- 웹훅 주소는 비밀값이라 `~/.watchdog/discord-webhook` 에 첫 줄로 넣고 권한을 600 으로 둡니다. 파일은 사용자가 직접 만듭니다.
- 파일이 없으면 Discord 발송처는 `False` 를 돌려주고, 알림은 알림함에만 남습니다.
- 켤 발송처는 환경변수 `WATCHDOG_NOTIFY_SINKS`(쉼표로 구분), 사이트 설정 `[notify] sinks`, `discord` 순으로 정합니다.
- 사용자 관제소는 사이트 설정에 `sinks = ["ntfy"]` 를 적어 ntfy 플러그인 발송처를 켭니다. 유닛 env 가 없는 세션 셸의
  `bin/notify` 도 이 값을 따릅니다(이슈 #1050).
- 유닛은 이 값을 env 로 박지 않습니다. `console` 유닛의 줄은 이슈 #1050 이, `batch`, `merge-worker`, `watchdog`,
  `issue-remind`, `calsync`, `stt-audio-ingest`, `weekly-report` 일곱의 줄은 이슈 #1053 이 걷었습니다. 세션 셸과 모든
  유닛이 같은 사이트 설정 값을 봅니다.

유닛 템플릿을 고쳤으면 「유닛 설치와 변경」 절차대로 `bin/units install --yes` 로 설치한 뒤 배포합니다. 설치본이 렌더
결과와 다르면 유닛 드리프트 게이트가 배포를 실패시킵니다.

## ntfy 서버

폰 알림을 중계하는 ntfy 는 2026-08-11 부터 타워의 docker 컨테이너로 돕니다. 저장소 밖 로컬 상태입니다.

### 구성

| 항목 | 값 |
|---|---|
| 컨테이너 | docker `ntfy`, `--restart unless-stopped` |
| 포트 | `-p <관제소 주소>:24680:80`. wg0 주소에 바인드하므로 사내 WiFi 로는 열리지 않는다 |
| 설정 | `~/ntfy/etc/server.yml` |
| 데이터 | `~/ntfy/{cache,lib}` |
| 주소 | 환경변수 `WATCHDOG_NTFY`, 없으면 site.toml `[plugins.ntfy] server`(이슈 #1051). ntfy 플러그인의 `publish.NTFY_BASE` 와 home 의 구독 주소 `homeconf.CMD_URL` 이 같은 값에서 나온다 |

### 부팅 순서

`ntfy-container.service`(system 유닛, `After=wg-quick@wg0`)가 wg0 이 올라온 뒤 `docker start ntfy` 를 한 번 더 겁니다.
restart policy 만으로는 부족하기 때문입니다.

없는 주소에 바인드하면 컨테이너가 `Created` 에 머뭅니다. 이것은 policy 가 걸리기 전 단계라 자동 복구가 되지 않습니다
(2026-08-11 실증). 그리고 부팅 때 `docker.service` 와 `wg-quick@wg0` 는 같은 시각에 병렬로 시작해 순서 보장이 없습니다(journal
실측).

### ntfy 주소를 바꿨을 때

주소(`WATCHDOG_NTFY` 또는 `[plugins.ntfy] server`)를 바꿨으면 `subexec` 를 반드시 재시작합니다. subexec 는 구독 주소를 시작할 때 한 번 읽기 때문에, 띄워 둔
프로세스는 옛 서버를 계속 듣습니다.

1. 주소를 바꿉니다.
2. `systemctl --user restart subexec` 를 칩니다.

적용 확인은 `systemctl --user is-active subexec` 가 `active` 이고, 새 주소의 `/v1/health` 가 `{"healthy":true}` 를 돌려주는
것입니다(`curl -s <ntfy 주소>/v1/health`, 주소는 `[plugins.ntfy] server` 값). 되돌리기는 옛 주소로 되돌리고 같은 재시작을 치는 것입니다.

## 토큰과 저장소 밖 파일

- 토큰은 `~/.watchdog/token` 입니다. `bin/install` 이 없을 때만 `secrets.token_urlsafe(24)` 로 만들고 권한은 600 입니다.
  값은 install 출력에도 찍히지 않습니다. 이미 있으면 그대로 두므로 install 을 다시 돌려도 토큰은 바뀌지 않습니다.
- Discord 웹훅 URL 은 `~/.watchdog/discord-webhook`(600)이고, 사이트 설정은 `~/.watchdog/site.toml`(600)입니다. 둘 다
  install 이 깔고 비밀값(토큰, 웹훅)은 `site.toml` 에 넣지 않습니다.
- 팀 서버의 GitHub 앱 비밀값은 서버 자리 `~/.watchdog-server/github-login-secret`(600)이고, 팀 서버 연결 토큰은 콘솔의
  `~/.watchdog/team-token`(600)입니다. 둘 다 사람이 만듭니다(「서버 모듈」). 사이트 설정에는 넣지 않습니다.
- `state.json`, `snapshot.json`, `subexec_since`, `subexec_seq`, token 은 gitignore 대상입니다.

## 인증서(이슈 #732)

관제소와 터미널이 싣는 TLS 인증서의 위치, 발급과 갱신 절차, 배포 게이트를 다룹니다. 2026-09-23 부터 씁니다.

### 무엇이 어디 있나

mkcert leaf 한 장 `~/.watchdog/tls/tower.crt` 와 `tower.key` 를 ttyd(8098, 8099)가 싣습니다. 이슈 #732 2차 머지부터는
관제소(8097)와 미리보기(8100)도 같은 파일을 싣습니다.

- 디렉터리는 700, 키는 600 이고 저장소와 증적 밖에 둡니다.
- 경로 정본은 `config.TLS_CERT` 와 `TLS_KEY` 입니다. 값은 환경변수, 사이트 설정 `[tls]`, 중립 기본값
  `~/.watchdog/tls/console.*` 순이고, 사용자 관제소는 사이트 설정에 `tower.*` 를 적습니다(이슈 #1050). ttyd 유닛은 home
  플러그인 템플릿의 `@TLS_CERT@`·`@TLS_KEY@` 자리를 렌더가 같은 값으로 채웁니다(바인드도 `@CONSOLE_BIND@`, 이슈 #1053).
- 클라이언트(폰의 사용자 CA, 타워와 노트북의 NSS 와 시스템 CA)가 믿는 것은 루트(`~/.local/share/mkcert/rootCA.pem`)입니다.
  그래서 leaf 를 갈아도 클라이언트는 손댈 것이 없습니다.
- 만료 30일 전부터 watch 의 tls_cert 점검이 부릅니다([monitoring.md](monitoring.md)).

### 발급과 갱신

발급과 갱신은 손으로 합니다(자동화 없음). 아래 `<관제소 주소>` 와 `<호스트명>` 은 인증서가 받을 이름입니다. 타워에서
실제로 치는 줄은 개인 문서 `tools/watchdog-personal/tower-ops.md` 에 있습니다.

> **주의** mkcert 는 같은 경로의 옛 leaf 와 키를 덮어씁니다. 이 절차에는 옛 파일로 돌아가는 단계가 없습니다. 클라이언트는
> 루트를 믿으므로, 잘못 발급했으면 같은 절차로 다시 발급하는 것이 되돌리기입니다.

```bash
install -d -m 700 ~/.watchdog/tls
CAROOT=~/.local/share/mkcert mkcert -cert-file ~/.watchdog/tls/tower.crt \
    -key-file ~/.watchdog/tls/tower.key <관제소 주소> localhost 127.0.0.1 <호스트명>
chmod 600 ~/.watchdog/tls/tower.key
# 다음 python3 줄은 관제소 디렉터리에서 칩니다
python3 -c 'import time, config, tlsserve; print(tlsserve.cert_problem(
    config.TLS_CERT, config.TLS_KEY, time.time(), 86400) or "OK")'  # 게이트(아래)와 같은 판정
systemctl --user restart ttyd-term ttyd-btop console
```

마지막 파이썬 한 줄이 `OK` 가 아니면 재시작하지 않습니다. 짝이 틀린 채 재시작하면 `tlsserve.load_context_or_exit` 가 기동을
거부해 콘솔이 재시작 고리에 빠집니다. 손으로 돌리는 이 경로에는 아래 배포 게이트가 없어서 알림도 오지 않습니다.

적용 확인:

- `openssl x509 -enddate -noout -in ~/.watchdog/tls/tower.crt` 가 새 만료일을 찍습니다.
- `systemctl --user is-active ttyd-term ttyd-btop console` 이 세 줄 모두 `active` 입니다.
- `curl -s --http1.1 -o /dev/null -w '%{http_code}\n' https://<관제소 주소>:8098/` 가 401 을 돌려줍니다(TLS 는 통과하고 로그인에서
  멈춘 상태입니다). `--http1.1` 을 붙이는 이유는 「ttyd 는 TLS 로 받는다」에 있습니다.

### 인증서 게이트

`bin/deploy-console` 은 재시작 전에 인증서와 키가 읽히고, 짝이 맞고, 하루 이상 남았는지 잽니다(`tlsserve.cert_problem`, 이슈
#732). 실패하면 복사도 재시작도 하지 않고 멈추므로 옛 콘솔이 삽니다. 이때 스크립트는 `고치기: docs/deploy.md 「인증서」` 를
찍습니다. 위 「발급과 갱신」을 밟고 다시 배포합니다.

재시작 뒤에는 평문 `http://<host>:8097/infra` 가 308 로 https 에 돌아오는지, 미리보기 `https://<host>:8100/` 가 TLS 로
답하는지(404)도 잽니다.

### ttyd 는 TLS 로 받는다

ttyd 는 `-S -C -K` 로 TLS 를 받습니다. 같은 포트로 온 평문 요청에는 ttyd(libwebsockets)가 `301` 로 `https://` 의 같은 경로와
쿼리를 돌려줍니다(2026-09-23 컷오버 1 실측). 그래서 옛 `http://…:8098` 즐겨찾기는 https origin 의 로그인 창을 한 번 거쳐
이어집니다. 핵심 화면의 세션 터미널 링크는 걷었습니다(#2395 — ttyd-term 은 11-14 부터 꺼져 있고 다시 켜지 않습니다). 터미널 제공자 자리(`console.ttyd_base()`)는 home 플러그인 계약이라 남아 있습니다.

판정용 curl 에는 `--http1.1` 을 붙입니다. h2 로 자격 없는 401 을 받으면 ttyd 가 스트림을 닫지 않아 curl 이 `(16)` 으로
끝납니다(코드는 401 로 찍힙니다).

## 되돌리기(https → http)

관제소를 https 에서 http 로 되돌리는 절차입니다. 콘솔은 http 로 돌아가고 ttyd 는 https 로 남습니다.

> **주의** 순서가 중요합니다. `install-console-app --remove` 는 되돌리기 전에, 지금 깔린(새) 코드로 먼저 칩니다. 순서가
> 뒤집히면(되돌린 뒤에 `--remove` 를 치면) 옛 스크립트는 `x-scheme-handler/http` 만 되돌리고 `x-scheme-handler/https` 는
> `console-app-open.desktop` 에 남깁니다. 그러면 그 옛 `route` 가 관제소가 아닌 https 링크까지 전부 앱 프로필로 쥡니다.

1. 지금 깔린 코드로 `<관제소>/bin/install-console-app --remove` 를 칩니다. 이 판의 스크립트는
   `SCHEMES=(http https)` 둘 다 이전 기본 핸들러로 되돌립니다.
2. 2차 머지를 되돌리는 커밋(`git revert -m 1 <머지2>`)을 main 에 넣고(사용자 확인) 다음 단계로 갑니다.
3. `bin/deploy-console` 을 칩니다.
4. 데스크톱은 되돌린(옛) 코드로 `install-console-app` 을 다시 칩니다.

적용 확인은 3단계의 `bin/deploy-console` 이 종료코드 0 으로 끝나는 것, 그리고 1단계 직후
`xdg-mime query default x-scheme-handler/https` 가 `console-app-open.desktop` 이 아닌 것입니다.
