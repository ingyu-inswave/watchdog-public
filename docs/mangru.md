# mangru(망루) — AI 세션 엔진 (loopback:7071, 화면 없음)

> AI 세션을 수집하고 집계하는 headless 엔진 mangru 의 구조, vendor 편입 방식, 운영을 다룹니다. mangru 를
> 갱신하거나, 업스트림 코드를 고치거나, 관제소의 AI 세션 화면을 손대려는 Claude 세션이 읽습니다.
> `tools/watchdog/CLAUDE.md` 의 문서 표와 `tools/README.md` 가 이 문서로 넘깁니다. 화면 쪽 사정은
> [`console-screens.md`](console-screens.md), 플러그인 모듈은 [`components.md`](components.md) 가 맡습니다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| mangru 가 무엇이고 관제소와 어떻게 이어지는지 안다 | [mangru 는 무엇인가](#mangru-는-무엇인가), [구조](#구조) |
| 유닛을 깔거나 serve 바인드를 고친다 | [구조](#구조) |
| 업스트림을 당겨 오거나 vendor 트리를 다룬다 | [vendor 구성 (tools/mangru)](#vendor-구성-toolsmangru) |
| 수동 갱신, 코드 수정 뒤 반영 | [운영](#운영) |

## mangru 는 무엇인가

mangru 는 회사 agentmon CLI(`tools/agmon`, npm `@inswave/agmon`)를 claude-home 에 vendor 로 들여온
것이다.

2026-08-10 에 방향을 뒤집었다(2단계). UI 정본은 관제소(console.py)이고, mangru 는 수집, JSONL 파싱, 집계,
API 만 맡는 headless 엔진으로 내려왔다. 1단계의 wg0:8100 caddy 프록시, app-shell ext 탭, 홈 타일은
은퇴했다(업스트림 diff 0 으로 원복).

관제소 쪽 소비자는 개인 플러그인 `tools/watchdog-personal/mangru/`(이슈 #961 판 B)다.

- `ai_sessions.py` 가 agmon 의 sessions 기능을 관제소 스타일로 그린다(`/ai/s/…` 상세, 그리고 아직 걷지 않았다면 옛 `/ai/usage` 사용량 대시보드).
  두 경로의 페이지 함수는 같은 디렉터리의 `ai_routes.py` 에 있다. 사용량 화면의 정본은 본체의 `/usage`(`usage_page.py`, 이슈 #20436)로 옮겼고
  옛 대시보드는 그리로 접는다 — 본체가 `console.ABSORBED["/ai/usage"]` 로 보내되 **플러그인이 같은 경로를 등록하고 있으면 플러그인이 먼저 받으니**
  `plugin.py` 의 `reg.get("/ai/usage", …)` 를 지워야 접힌다([`console-screens.md`](console-screens.md) 「`/usage` 토큰 사용량」).
- `plugin.py` 가 그 화면과 세션 제공자(`sessionref`)를 등록한다.
- 플러그인이 꺼지면 세션 링크는 글자로만 남고 `/ai/s/…` 는 404 다.
- 배포는 `bin/deploy-console` 이 `<배포 자리>-personal/` 로 옮긴다([`deploy.md`](deploy.md) 「관제소 디렉터리와 배포 자리」).

terminal 기능은 ttyd `-a`(url-arg)와 `bin/hub-term` 으로 대체했다. agmon 코드를 쓰지 않고 CDN 에도 기대지
않는다.

## 구조

```
관제소(/ai, wg0:8097) ──HTTP──▶ mangru serve(127.0.0.1:7071)
   mangru 플러그인(ai_sessions.py)  /api/sessions · /api/session/:agent/:id
터미널(/sessions 열기·새 세션) ──▶ ttyd:8098 ?arg=세션명 → ~/bin/hub-term → tmux new -A
```

그림의 `/ai` 목록과 `/sessions` 는 이슈 #354(2026-09-05)로 목록과 내비 등재가 접혀 지금은 `/issues` 로
302 한다. 세션 상세 `/ai/s/<id>` 는 살아 있고, `/ai/usage` 는 본체 `/usage` 로 접혔다(플러그인 등록을 걷은 뒤). 자세한 사정은
[`console-screens.md`](console-screens.md) 의 AI 세션 항목에 있다.

> **주의**
> serve 는 loopback 밖으로 내지 않는다. 이것은 불변 조건이다. 뷰어와 API 에 인증이 전혀 없고, 무인증
> 원격 실행급 엔드포인트(`POST /api/term/sessions` 와 WS tmux 셸, `POST /api/run-command`)가 있다. wg0
> 노출이 다시 필요하면 인증 앞단부터 놓는다.

전역 npm agmon CLI(일상 collect 와 dashboard)와 같은 `~/.agmon/data.db` 를 WAL 로 공유한다. 두 쪽의 스키마
격차는 주간 pull 이 1주 안으로 유지한다.

### 유닛 깔기

유닛은 엔진 `mangru-serve.service` 와 주간 pull `mangru-pull.timer`(월 10:00, 짝 서비스
`mangru-pull.service`)다. 템플릿은 개인 mangru 플러그인의 `systemd/*.in` 이고(이슈 #1053), 설치는 `bin/units` 로
사람이 한다(`docs/deploy.md` 「systemd 유닛」).

1. 관제소 디렉터리에서 계획을 보고 설치한다. `install --yes` 가 파일을 쓰고 `daemon-reload` 를 친다.

   ```bash
   WATCHDOG_PLUGIN_PATH=../watchdog-personal python3 bin/units install         # 계획
   WATCHDOG_PLUGIN_PATH=../watchdog-personal python3 bin/units install --yes   # 설치
   ```

2. `systemctl --user enable --now mangru-serve mangru-pull.timer` 로 켠다.

적용 확인은 셋이다. `systemctl --user is-active mangru-serve mangru-pull.timer` 가 두 줄 모두 `active` 를
내고, `systemctl --user list-timers mangru-pull.timer` 의 다음 실행이 월요일 10:00 이며,
`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7071/healthz` 가 `200` 이다.

되돌리기는 `systemctl --user disable --now mangru-serve mangru-pull.timer` 다.

1단계에 설치한 `/usr/local/bin/caddy` 는 지금 쓰지 않지만 남겨 두었다. 다시 노출할 일이 생기면 재사용한다.

## vendor 구성 (tools/mangru)

업스트림 트리를 어떻게 들여오고, 들여온 트리를 다룰 때 무엇을 피해야 하는지 다루는 절이다.

### 편입 방식

- squash vendor 다. agentmon 모노레포의 `tools/agmon` 하위 트리만 편입한다. 어느 업스트림 지점까지
  들여왔는지는 squash 커밋의 `mangru-upstream:` 트레일러(업스트림 main SHA)가 SOT 다.
- dist/ 는 추적하지 않는다. 업스트림은 dist 를 커밋하지만 우리는 로컬에서 빌드한다. pull 스크립트가
  수신 트리에서 dist 를 mktree 필터로 걷어낸다.
- vitest 는 `--testTimeout=15000` 으로 돈다. 업스트림 pulse CLI 테스트의 5s 기본값이 부하 중인 타워에서
  경계선에 걸리기 때문이다(2026-08-10 실측 5012ms 실패, 단독 실행은 통과). 파일을 고치지 않고 CLI 인자로
  완화했고, mangru-pull 에 반영돼 있다.

### 함정

- git subtree CLI 를 쓰지 않는다. git 2.51.0 subtree 는 다단 prefix 를 dirname 으로 잘라먹는다. add 와
  split 모두 그랬다(2026-08-09 샌드박스 재현, `tools/mangru` 를 지정하면 `tools/` 병합이 됨). 그래서 add 와
  pull 을 전부 plumbing(`commit-tree`+`merge -Xsubtree`)으로 한다.
  `tools/watchdog-personal/mangru/bin/mangru-pull` 이 그 실례다.
- 라이브 세션 중에는 ~/.claude 에서 read-tree 류를 직접 실행하지 않는다. 세션 JSONL 과 sync 데몬이
  트리를 늘 더럽힌다. 임시 클론에서 작업한 뒤 fetch 와 merge 로 들여온다.

### ext 를 되살릴 때

ext 를 되살릴 일이 생기면, 업스트림과의 접점은 server.ts handle() 위임과 app-shell TABS 두 곳이
정석이었다. 1단계 커밋 ba878501 을 참조한다.

## 운영

### 수동 갱신

저장소의 개인 플러그인 디렉터리(`tools/watchdog-personal`)에서 `mangru/bin/mangru-pull` 을 돌린다. 멱등이라 이미 최신이면
`up-to-date` 를 찍고 끝난다. 업스트림 캐시는 `~/.cache/mangru-upstream` 이고, 없으면 자동으로 클론한다.

스크립트는 새 squash 커밋을 만들어 merge 하고, 빌드와 테스트를 거쳐 `mangru-serve` 를 재기동한다. 충돌,
더티 트리, 빌드 실패는 관제소 알림(`watchdog notify --kind alert`)으로 알린다. 실패한 갱신은 스스로 멈춘다. merge 충돌이면
`merge --abort` 로 물리고, 빌드나 테스트가 실패하면 서비스는 이전 dist 로 계속 뜬다.

적용 확인은 스크립트 끝 줄 `갱신 완료 — upstream …` 과
`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:7071/healthz` 의 `200` 이다.

### 수정 후 반영

업스트림 파일 수정은 최소로 한다. 새 기능은 관제소 mangru 플러그인(`watchdog-personal/mangru/ai_sessions.py`)
쪽에서 API 를 소비해 푸는 길을 먼저 검토한다. 그래도 vendor 코드를 고쳤다면 다음으로 반영한다.

```bash
cd ~/.claude/tools/mangru && npm run build && systemctl --user restart mangru-serve
```

적용 확인은 `systemctl --user is-active mangru-serve` 가 `active` 이고 healthz 가 `200` 인 것이다.
되돌리기는 커밋 전이라면 고친 파일을 `git checkout --` 으로 되돌린 뒤 같은 빌드와 재기동 명령을 다시
돌린다. 커밋하지 않은 채로 두면 다음 주간 pull 의 dirty 가드(`tools/mangru` 아래 `git status` 가
비어 있지 않으면 멈춘다)가 pull 을 보류시킨다.
