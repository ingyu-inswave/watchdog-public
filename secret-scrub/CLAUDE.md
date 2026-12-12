# secret-scrub 도구

claude-home 동기화(세션 transcript·history.jsonl 등)가 시크릿을 GitHub로 흘리는 누수를 **커밋 시점에** 차단한다. git `pre-commit` 훅이 모든 commit 경로(auto-sync `sync-pull.sh`·수동 `/sync`·일반 commit)를 한 곳에서 가로챈다.

## 동작

- **staged blob 만 마스킹**하고 작업트리는 건드리지 않는다 → 라이브 세션 transcript 기록과 race 없음. 작업트리엔 원문이 남고(푸시 안 됨), 커밋·푸시되는 버전만 `[REDACTED-…]`.
- 두 갈래 탐지:
  1. **토큰 모양 패턴** — Atlassian(`ATATT…`)·GitHub(`gho_`/`ghp_`/`github_pat_`)·Anthropic(`sk-ant-`)·OpenAI(`sk-`)·AWS(`AKIA`)·Slack(`xox_-`)·Discord 3-파트·Discord 웹훅 URL(`discord.com/api/webhooks/<id>/<토큰>`, ptb·canary·discordapp 포함)·WireGuard `PrivateKey =`.
  2. **명령줄·설정에 적힌 비밀번호** — `sshpass -p<값>`·`SSHPASS=<값>`·`mysql/mariadb -u… -p<값>`·`PASSWORD=`/`PW:` 대입·`--pass`/`--pw <값>` 인자·JSON 키 `"pwd":` 의 값(이스케이프형 포함)·SQL `IDENTIFIED BY` 뒤 값·`Authorization: Bearer <토큰>`. **값만 가리고 명령 형태는 남긴다**(무엇을 했는지는 읽혀야 한다). `$VAR`·`${VAR}`·`$(cmd)` 같은 *참조*는 비밀이 아니라 그대로 두고, `-prune`·`-print`·`-printf`·`-pubkey` 처럼 `-p` 로 시작하는 동명 옵션은 치환하지 않는다. 값 자리 규칙은 `_PW_VALUE` 한 곳에 모아 멱등성(이미 가린 자리 재치환 금지)까지 함께 건다.
     **코드 꼴 값은 커밋 규칙이 건너뛴다**(이슈 #20189) — 대입·키 두 규칙(`PASSWORD=`·`pw:`)의 값이 `true`·`false`·`null`·`none`·`undefined`·`nil`, 세 자리 이하 숫자, 함수 호출·첨자(`os.environ[…]`·`require(…)`)이거나 이름이 `--` 로 시작하는 CSS 사용자 속성(`--rpw:112px`)이면 가리지 않는다. 가리면 작업 트리는 멀쩡해 시험은 초록인데 커밋본 코드만 깨진다. `==` 는 비교라 대입으로 보지 않는다(이슈 #20216).
     **`=` 뒤에 공백을 둔 대입은 따옴표 값만 가린다**(이슈 #20216, `password = "<값>"`) — 따옴표 짝은 남겨 커밋본 문법을 지키고, 닫는 따옴표 뒤가 문장 끝일 때만(`"PASS" + "WORD"` 같은 조각은 둔다), 공백 든 문구·경로·밑줄 낀 대문자 이름(환경변수 이름 상수)·`…password` 낱말·한 글자는 뺀다. 공백 뒤 맨 낱말(`PWD= 14건`)은 그대로다. 이 규칙은 커밋·기록 두 규칙이 같다. 규칙은 둘이다 — **커밋 규칙** `PATTERNS`(커밋·push 검사·정착·`--check`/`--files`, 그리고 발행 게이트 pubgate·teampromote·migrate 가 이 이름을 읽는다)와 **기록 규칙** `STRICT_PATTERNS`(옛 꼴, `scrub_text` 기본값과 `find_password_values`). 주간보고 harness 게이트(LEFTOVER)는 `pw=require(` 같은 자리를 잔존으로 세므로 harness·대화 보관은 기록 규칙 그대로다. 커밋 규칙은 `scrub_text(text, commit_values(values))` 처럼 값 묶음 표지로 고른다 — 키워드로 하면 `scrub_text` 를 두 인자 함수로 바꿔 끼우는 claude-home 훅 시험이 깨진다.
  3. **실제 값 매칭** — `~/.claude/.env`·`tools/atlassian/credentials.json`(token)·`channels/discord/.env`, 그리고 `~/.watchdog/` 의 전용 비밀 파일(`token`·교체 뒤 남긴 `token.old*`·`iptime_pw`·`jira-cred`·`ttyd-cred`·`claude-accounts/*/.credentials.json` 의 OAuth·`discord-webhook`)과 `~/.claude/.credentials.json`, claude-home 이 추적하는 `tools/discord/webhook.txt` 의 값을 **런타임에 읽어** 마스킹(스크립트에 시크릿 비저장). 패턴으로 못 잡는 값(예: 32-hex 커스텀 시크릿, 관제소 토큰)까지 차단. → **시크릿을 `.env`에 넣으면 자동 보호.** 길이 하한은 출처별이다 — 비밀 아닌 값이 섞이는 `.env` 류는 16자, 파일 자체가 비밀인 `~/.watchdog/` 류는 8자(`iptime_pw` 가 9자). 관제소 토큰은 이 출처가 없던 동안 origin 21파일에 평문으로 나갔다(이슈 #928 — 토큰 교체로 무효화). **토큰을 교체하면 옛 값을 `~/.watchdog/token.old-<날짜>` 로 남겨라** — 교체 전에 적힌 세션 기록이 뒤늦게 커밋될 때 옛 값도 계속 가려진다.

- **커밋 마스킹이 건너뛰는 자리**(`masking_exempt`) — 이 도구 자기 디렉터리(`SELF_PREFIXES`)와 일부러 추적하는 비밀 `TRACKED_SECRETS`(`tools/discord/webhook.txt`). 웹훅 파일은 동기화로 받는 다른 머신이 그 URL 을 그대로 써야 하므로 커밋본을 가리면 그 머신의 발송이 끊긴다. 같은 값이 다른 파일(세션 기록 등)에 적히면 값 대조로 가린다. 견본은 조각을 이어 지어 `scrub_text()` 를 이 디렉터리에 대도 0건이다(관제소 발행 트리 게이트) — 접두 면제는 그 전에 만든 옛 blob 몫이다.

## 세 겹 — 커밋, push, 작업 트리

pre-commit 한 겹으로는 안 닫힌다(이슈 #741). 훅은 인덱스를 가리고 index.lock 을 쥐지 않으며, 커밋은 훅이 끝난 뒤 인덱스를 다시 읽는다. 그 사이 **동시에 뜬 다른 sync 의 `git add -A`** 가 가림 전 파일을 다시 올리면 가림 전 값이 커밋된다. 09-25 08:43 실측: 훅이 「2건 마스킹」을 찍은 파일이 커밋 `400b7dba6` 에 가림 전으로 들어갔고, 같은 순간 겹친 둘째 sync 는 `cannot lock ref 'HEAD'` 로 커밋에 실패했다. 이렇게 샌 blob 이 그날 미push 커밋 209개 안에 47개였다 — 드문 사고가 아니라 세션이 몰려 뜰 때마다 난다. 그래서 겹을 나눈다.

- **sync 직렬화** — 인덱스를 쓰는 sync 는 모두 `.git/claude-sync.lock` 을 쥔다. `sync-pull.sh`(SessionStart 훅이 `--detach` 로 떼어 띄운다, 20초 대기)·`sync-push.sh`(45초, 지금 부르는 곳은 없다)는 스스로 쥐고, 단계를 나눠 치는 `/sync` 는 미리보기·커밋·pull 을 `scripts/sync-locked.sh` 로 친다(커밋은 잠금 안에서 `git add -A` 를 다시 한 뒤 친다). 못 쥐면 그 판은 건너뛰고 변경은 작업 트리에 남아 다음 판이 커밋한다. 잠금은 `flock -o <파일> <명령>` 으로 flock 이 쥔다 — 셸이 fd 로 쥐면 뒤로 떨어진 자식(post-commit 의 이슈 연결, 자동 gc)이 fd 를 물고 나가 스크립트가 끝나도 잠금이 남는다. sync 안에선 자동 gc 도 끈다. 원인 자리를 막는 겹이다. 머지 큐 워커가 메인 체크아웃에서 치는 머지는 이 잠금 밖이다(워커 겹침 검사가 스테이지된 변경을 보고 멈춘다).
- **pre-commit** — staged blob 을 가린다. 가림이 실패하면(blob 을 못 읽음·못 씀·index 갱신 실패·예외) **커밋을 막는다**. 예전엔 `|| true` 가 실패를 삼켰다. python3·scrub.py 가 없을 때만 막지 않는다(fresh clone). 가릴 목록은 `--no-renames` 로 뽑는다 — 세션 기록이 프로젝트 디렉터리 사이를 옮겨 다니면 git 이 rename 으로 짝지어 `--diff-filter=ACM` 에서 빠지고, 옮겨진 기록이 가림 없이 커밋된다(이슈 #821, 09-30 미push 구간의 더러운 blob 5개가 모두 이 경로).
- **pre-push** — 원격에 없는 blob 을 같은 규칙으로 다시 재고 남은 값이 있으면 **push 를 막는다**. 커밋 경로·경합과 무관하다. 두 겹으로 잰다. **값 대조**는 나가는 blob 마다 늘 한다(글자 대조라 빠르다). **패턴 검사**는 정규식이라 느려서(0.1~0.3초/MB) 이 규칙으로 이미 잰 blob 을 건너뛴다 — 훅이 잰 blob 은 git 공통 디렉터리의 `secret-scrub-rules-<지문>` 에 적힌다. **지문은 scrub.py 바이트만이다.** 비밀값을 지문에 섞으면 OAuth 토큰이 갱신될 때마다 목록이 통째로 버려져, 미push 구간 전부(11-16 실측 5.3GB)를 다시 재다 머지 뒤 push 120초 상한에 사흘 동안 걸렸다(이슈 #1823). 값을 `.env` 에 넣으면 지문은 그대로지만 값 대조가 이미 잰 blob 도 다시 보므로 push 에서 막힌다. 새로 통과한 blob 은 32개마다 목록에 적는다 — 시간 상한에 끊긴 push 도 잰 만큼은 남아 다음 push 가 이어서 잰다. 목록은 속도용이라 지워도 안전하다(다음 push 가 다시 잰다). 워크트리마다 scrub.py 가 다르면 지문이 여럿 공존하고, 7일 넘게 안 쓴 목록만 치운다. 규칙을 바꾼 직후 첫 push 는 목록이 비어 미push 구간 전부를 패턴으로 잰다. 막히면 폰으로 한 번 알린다(`SECRET_SCRUB_NO_ALERT=1` 로 끔).
- **작업 트리 정착**(`--settle`, `sync-pull.sh` 가 auto-commit 뒤 호출) — 훅은 작업 트리를 안 건드리므로 가릴 것이 있는 파일은 커밋 뒤에도 메인 체크아웃에서 영구 ` M` 이고, 머지 큐 겹침 검사를 막는다. `projects/` 아래 `*.jsonl` 중 **1시간 이상 안 바뀌었고, 다른 프로세스가 안 열었고, 가린 결과가 HEAD blob 과 바이트까지 같은 것**만 작업 트리도 가린다(같다는 것은 새 내용이 없다는 뜻이라 잃을 것이 없다). 메모리·스킬 파일은 로컬 사본에 실제 값이 있어야 쓰이는 것이 있어 대상이 아니다 — 그 파일들은 여전히 ` M` 으로 남는다. 크기·mtime 을 다시 본 뒤 쓰기까지의 짧은 창에 같은 기록이 이어 쓰이면 그 줄을 덮을 수 있다 — 1시간 멈춤 조건으로 좁혔을 뿐 닫지는 않았다.

## push 가 막혔을 때

막힌 커밋은 아직 원격에 없다. 그 blob 을 가린 새 커밋을 얹는 것으로는 안 된다 — 이력에 blob 이 남아 그대로 나간다. **미push 구간을 로컬에서 다시 써서 가려야 한다**(원격 이력을 안 건드리므로 force push 는 필요 없다). 이 재작성 도구는 아직 없다(이슈 #741 결정 741.2). 급하면 `SECRET_SCRUB_DISABLE=1 git push` 로 넘길 수 있지만 그러면 값이 나간다.

옛 blob 을 붙든 살아 있는 워크트리 브랜치도 같은 지도로 다시 써야 하는데, **그 브랜치에 filter-branch 를 직접 치지 마라.** filter-branch 는 마지막으로 다시 쓴 커밋의 커미터 환경변수를 내보낸 채 `update-ref` 를 쳐서, reflog 의 `filter-branch: rewrite` 줄에 실행 시각 대신 tip 커밋의 커미터 시각이 찍힌다. 그 브랜치를 쓰는 세션에게는 자기 커밋이나 rebase 와 같은 초에 이력이 저절로 바뀐 것으로 보인다. 이슈 #827 실측: #809 는 15:16 에 재작성했는데 reflog 에는 직전 커밋 시각 15:05:48 이 찍혔고, 원인을 못 찾은 #803 세션이 15:21 에 재작성을 되돌려 막힌 blob 을 되살렸다(1분 뒤 rebase 가 우연히 씻었다). 순서는 이렇다.

1. 그 tip 에 임시 브랜치를 만들어 그쪽을 filter-branch 한다.
2. `git update-ref -m "secret-scrub 재작성 #<이슈> — 백업 refs/backup/<브랜치>-before-<이슈>" refs/heads/<브랜치> <새> <옛>` 로 옮긴다. 이 줄은 지금 시각과 사유를 reflog 에 남긴다.
3. 브랜치 이름이 가리키는 이슈(`i803-…` 면 #803)에 `issue-log` 로 옛→새 SHA 를 한 줄 남기고, 트리는 같으니 SHA 대신 트리로 대조하라고 적는다.

받는 쪽에서 설명 안 되는 `filter-branch: rewrite` 를 보면, 되돌리기 전에 `git for-each-ref refs/backup | grep <브랜치>` 와 이슈 로그부터 본다. 백업 ref 가 있으면 이 재작성이고, 되돌리면 막힌 blob 이 돌아온다.

## 통합 (PC별 1회)

```bash
cd ~/.claude && git config core.hooksPath .githooks
```

훅·로직은 추적되어 다른 PC로 전파되지만 `core.hooksPath`는 로컬 설정이라 PC마다 1회 필요(→ SETUP.md). 비활성: `SECRET_SCRUB_DISABLE=1 git commit …`. python3 부재/스크립트 누락 시 fail-open(커밋 막지 않음).

## 사용·테스트

```bash
python3 scrub.py --staged          # pre-commit 이 호출(staged blob 마스킹+index 갱신, 실패 시 1)
python3 scrub.py --pre-push        # pre-push 가 호출(stdin=훅 입력, 남은 값이 있으면 1)
python3 scrub.py --settle          # 멈춘 세션 기록의 작업 트리 정착(--min-idle 초, 기본 3600)
python3 scrub.py --check FILE…      # 시크릿 있으면 exit 1 (커밋 시 마스킹될지 점검)
python3 scrub.py --files FILE…      # 지정 파일 in-place 마스킹(수동 정리)
python3 tests/test_scrub.py        # 단위 테스트
python3 -m pytest tests/           # 위 스크립트를 pytest 로(tests/test_scripts.py 어댑터)
```

훅 경로 시험(임시 저장소에 훅을 심어 커밋·push·정착을 돈다)은 그 훅(`.githooks/`)을 가진 저장소 쪽 시험이다 —
claude-home 의 `tools/secret-scrub/tests/test_hooks.py` 이고, 관제소 트리의 이 `scrub.py` 를 복사해 잰다(이슈 #2294).
관제소 작업 레포의 훅(관제소 트리의 `.githooks/`, 이 `scrub.py` 를 `$ROOT/secret-scrub/scrub.py` 로 부른다)은
관제소 `tests/test_repo_githooks.py` 가 잰다 — 그 레포 뿌리 자리 `secret-scrub/` 도 `SELF_PREFIXES` 면제다(spec 3.10).

## agmon harness 제출 게이트

`~/.claude/tools/gmail/harness-scrub <입력.zip> [출력.zip]` 이 harness zip 을 제출 가능한 상태로 만든다. 셸은 zip 을 풀고 묶기만 하고, 본체는 `gmail/harness_scrub.py` 다 — 이 도구(`scrub_text`)로 가린 뒤 **harness 전용 규칙 `HARNESS_RULES`** 로 한 번 더 가린다 → JSON 파싱 검증 → 멱등성 확인 → **독립 패턴으로 재검사해 실제 값이 남으면 zip 을 만들지 않고 종료코드 1**. 주간보고 스킬 4단계에 의무로 박혀 있다. 카나리는 `python3 tools/gmail/tests/test_harness_scrub.py`.

**harness 전용 규칙을 커밋 훅에 올리지 않는 이유**: Oracle `계정/<값>@`·`user X using <값>`·`printf '<값>' | base64` 같은 형태는 코드와 문서에서 흔한 모양이라, 커밋 마스커에 넣으면 커밋본의 코드를 지운다(위 `pw:` 사건과 같은 종류). harness 제출본은 남이 읽는 기록이라 과하게 가려도 잃는 것이 적다. 그래서 둘을 나눴다(이슈 #979). **알려진 실제 값(`load_secret_values`)도 harness 쪽은 가린다** — 커밋 훅은 원래 가리고, 옛 harness 게이트는 잡기만 해서 매주 손으로 치환했다.

**왜 도구여야 하는가**: agmon 의 PII redaction 은 이메일·경로·URL·IP·토큰만 가린다. 명령줄 비밀번호는 대상이 아니라 원본에 평문으로 남고, **21·22 회차 주간보고 제출본이 그대로 나갔다**(2026-08-27 확인). 22·23 회차 모두 그 자리에서 정규식을 지어 손으로 지웠는데 **두 번 다 놓쳤다** — 22 회차는 sshpass 계열만 훑어 `mysql -p` 34건·`PWD=` 14건을 남겼고, 23 회차는 공백형만 보고 `sshpass -p값` 붙임형 255건을 남겼다. 붙임형·이스케이프 따옴표·`sed` 치환문 안의 `-u` 처럼 매번 다른 형태로 새기 때문에 즉석 정규식으로는 안 닫힌다.

게이트는 마스커와 따로 두 눈을 더 쓴다. 하나는 키워드 뒤 값(LEFTOVER)이고, 다른 하나는 **비밀번호 자리에서 본 값이 다른 자리에 다시 적혔는지**다(`find_password_values`). 뒤의 눈은 말줄임을 뗀 값이 8자 이상이고 글자 종류가 둘 이상일 때만 쓴다. 한 종류뿐인 값(`edgesquare`)까지 치환하면 경로·패키지 이름이 지워진다.

**trip-wire — 게이트 통과는 무누수 증명이 아니다.** 25회차 zip 은 "잔존 0" 으로 나갔는데 평가자가 `SSHPASS=` 대입·이스케이프된 `\"pwd\":` 키의 값·`--pass <값>` 을 찾았다(이슈 #637). 마스커의 가정(이름에 password·pw, 바로 뒤에 `=`·`:`)을 게이트도 공유했기 때문이다. 새 형태를 찾으면 **마스커 패턴(harness 에만 필요하면 `HARNESS_RULES`)과 게이트 양쪽에** 넣고 카나리를 더하고, 그 회차 제출본을 새 게이트에 다시 넣어 잔존 0 이 되는지 확인하라. 마스커 패턴을 뺀 카나리에서는 게이트가 zip 생성을 거부해야 한다(#637 실측: 25회차 102건, 26회차 22건 거부). 27~29회차는 이 일을 세션이 즉석 앞 단계 스크립트로 했고 매주 새 형태를 놓쳤다 — 앞 단계를 다시 만들지 말고 본체에 넣어라(#979).

**표지 함정**: 가린 표지(`[REDACTED-…]`·`‹REDACTED-…›`)가 비밀번호 자리에 있으면(`sshpass -p` 뒤에 따옴표로 싼 `[REDACTED-SECRET]`) 표지 자체가 "본 값"으로 읽혀 게이트가 가린 자리마다 막는다(29회차 실측). `as_secret` 이 `REDACTED` 가 든 값을 빼고, 가림 규칙은 `[REDACTED`·`<`·`$` 로 시작하는 값을 건너뛴다. 값 앞의 agmon 자리표시(`‹EMAIL›:`)는 값이 아니라 앞부분으로 넘긴다 — `‹` 로 시작한다고 통째로 건너뛰면 `printf '‹EMAIL›:<값>' | base64` 의 값까지 놓친다(1회차 리뷰). 게이트도 같다: 자리표시·`$` 참조가 *들었다*고 건너뛰지 말고 걷어 낸 뒤 남은 글자를 잰다.

## 한계

- 커밋 **이후**(이미 push된 히스토리)는 마스킹 못 함 — 그건 토큰 **회전**으로 무효화. 이 도구는 *앞으로의* 누수 차단.
- 새 시크릿 유형은 패턴 추가 필요(`PATTERNS`). `.env`에 넣은 값은 패턴 없이도 자동 마스킹.
