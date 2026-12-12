# 플러그인 쓰는 법

관제소의 플러그인은 두 갈래다. 관제소(서버) 쪽 플러그인은 화면과 배치 잡과 알림 발송처를 더한다. 세션 쪽 플러그인 `watchdog` 는
관제소가 띄운 Claude 세션 안에서 스킬과 훅으로 돈다. 두 갈래가 어떻게 나뉘는지는 [`structure.md`](structure.md) 에 있다.

## 관제소 쪽 플러그인 켜고 끄기

켤 플러그인은 사이트 설정 `~/.watchdog/site.toml` 의 `[plugins] enabled` 가 정한다.

```toml
[plugins]
enabled = ["google", "meetings"]
```

- `bin/install` 이 쓰는 초안은 `enabled = []` 이다. 핵심만 켜진다. google, meetings 는 저마다 자격증명이나 서버가 있어야
  돌아서 처음에는 아무것도 켜지 않는다.
- 이름을 더하면 켜지고 빼면 꺼진다. `enabled` 키를 통째로 지우면 찾은 플러그인 전부가 켜지므로, 지우지 말고 빈 목록으로 둔다.
- 고친 뒤에는 `bin/install` 을 다시 돌린다. 사이트 설정이 바뀐 것을 보고 관제소를 다시 띄우고, 켠 플러그인의 systemd 유닛도
  깐다(끈 플러그인의 유닛은 새로 깔지 않는다).
- 플러그인을 꺼도 그 플러그인이 쓰던 DB 표와 데이터는 남는다. 다시 켜면 그대로 보인다.

플러그인마다 자기 값은 `[plugins.<이름>]` 절에 둔다. 어떤 키가 있는지는 레포 뿌리의 `site.example.toml` 에 있다.

| 플러그인 | 켜기 전에 할 일 |
|---|---|
| `google` | OAuth 클라이언트를 만들고 동의를 받는다. [`plugins/google/README.md`](../plugins/google/README.md) |
| `meetings` | 음성 인식 도구를 깐다. 폰 녹음을 가져오려면 `[plugins.meetings] phone_ssh` 를 적는다. [`plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) |
| `gitbench` | `[plugins.gitbench] roots` 에 작업 폴더를 모아 둔 폴더(예: `["~/project/git"]`)를 적는다. 안 적으면 관제소에 등록한 저장소만 보인다. `[plugins] enabled` 키가 없는 사이트에선 켜진다 — 키가 있으면 `"gitbench"` 를 더한다. 읽기·가져오기(fetch)에 더해 push·머지·Pull·선택 업데이트를 미리보기 상자부터 한다(강제 push·체크아웃은 없다, 안전 규칙은 README). [`plugins/gitbench/README.md`](../plugins/gitbench/README.md) |
| `webpush` | 사람이 `WEB_PUSH` 범위 연계 API 토큰을 토큰 파일(기본 `~/.watchdog/webpush-token`, 권한 600)에 쓴다. `[plugins.webpush]` 에 서버·업무 ID·웹 앱 ID 를 적고, `[notify] sinks` 와 `[plugins] enabled` 에 `"webpush"` 를 더한다. 기기마다 `/webpush` 화면에서 구독한다. [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `dbbench` | JDK 17 이상을 `~/.jdks` 에 두거나 `[plugins.dbbench] java`(env `WATCHDOG_JAVA` 가 이긴다)로 정하고, `<관제소>/plugins/dbbench/bin/dbbench-deps` 를 돌려 드라이버와 다리를 깐다. 연결·비밀번호는 `~/.watchdog/dbbench/` 에만 산다. 연결의 「SSH 터널」 칸을 쓰려면 이 머신에서 `ssh <사람@호스트>` 가 비밀번호 없이(키 인증) 돼야 한다 |
| `edgesquare` | 아래 「바깥 경로」를 적는다 |

### 바깥 경로

이 레포 밖에 있는 플러그인은 `[plugins] path` 에 그 부모 디렉터리를 적어서 싣는다. EdgeSquare 플러그인이 그렇다.
EdgeSquare 레포의 `tools/watchdog-plugins/` 아래에 발행된다.

```toml
[plugins]
enabled = ["edgesquare"]
path = ["/home/<you>/git/EdgeSquare/tools/watchdog-plugins"]
```

`<you>` 는 자기 사용자 이름이다. 관제소는 배포 사본에서 돌므로 절대 경로로 적는다. EdgeSquare 플러그인은 EdgeSquare 레포의
`git pull` 로 갱신된다. 갱신 뒤에는 관제소를 다시 띄운다(`systemctl --user restart console`).

자기만 쓰는 개인 플러그인도 같은 방법으로 싣는다. 디렉터리 하나에 `plugin.py`(`register(reg)` 함수)를 두고, 그 부모를
`path` 에 더하고, 이름을 `enabled` 에 더한다.

### 플러그인이 안 켜질 때

등록 중에 오류가 난 플러그인은 그것만 꺼지고 관제소는 뜬다. 사유는 관제소 로그와 알림함에 남는다.

```bash
journalctl --user -u console | grep '\[plugin\]'
```

실패한 플러그인은 `[plugin] 등록 실패: <이름> — <사유>` 한 줄로 찍힌다.

## 세션 쪽 플러그인 `watchdog`

관제소가 띄운 세션이 결과를 리포트로 남기고, 다음 세션에 일을 넘기고, 관제소 이슈와 이어지게 하는 Claude Code 플러그인이다.
`bin/install` 7단계가 배포 사본의 `claude-plugin/` 을 디렉터리 마켓 `watchdog` 로 등록하고, `watchdog@watchdog` 를 사용자 범위로
설치한다. 새로 여는 세션부터 실린다.

### 스킬과 에이전트

| 이름 | 종류 | 하는 일 |
|---|---|---|
| `watchdog:session-report` | 스킬 | 작업을 마치거나 사람 결정이 필요해 멈출 때, 요청 항목별 증거가 붙은 변경 리포트를 만들어 관제소 이슈에 붙인다 |
| `watchdog:handoff` | 스킬 | 다음 세션에 이어 갈 일을 인계 문서로 남기고, 인계된 일을 다시 집는다 |
| `watchdog:independent-checker` | 에이전트 | 끝난 일을 그 일을 한 세션의 판정이나 증거를 보지 않고 사용자처럼 다시 확인한다. `watchdog proof prompt <증거 자리>` 가 찍는 글로 띄운다 |
| `watchdog:recipient-checker` | 에이전트 | 요건의 받는 사람이 되어, 이 판 계획과 이미 있는 결과물(매뉴얼, 데모 대본과 캡처)을 받으면 무엇을 물을지를 기능·문서·납품물로 갈라 낸다. 일한 세션의 판정과 증거는 받지 않고, 도구는 읽기·찾기·쓰기뿐이다(Bash 없음). `req-check prepare <이슈> --out <새 폴더> --plan <계획 파일> …` 가 찍는 글로 띄우고, 결과는 `req-check record` 로 남긴다 |
| `watchdog:code-reviewer` | 에이전트 | T3 작업을 머지 큐에 올리기 직전에 한 번, 대화 맥락 없이 브랜치 전체를 계획과 코드 규칙에 대어 본다. 고친 뒤의 상태에서 같은 행동이 어떻게 떨어지는지까지 짚는다. T1·T2 는 부르지 않는다(팀 규칙 「작업 규모」) |

세션 안에서 쓰는 명령도 같이 실린다. `handoff-relay`(인계 뒤 새 세션을 띄우는 이어달리기, 조수는 `--ledger <이슈>`), `ctx`(지금 세션의 컨텍스트 사용량),
`watchdog`(관제소 명령으로 넘기는 심)이다.

### 훅

| 시점 | 하는 일 |
|---|---|
| 세션 시작 | 이 세션이 붙은 관제소 이슈를 맥락에 넣는다. 이슈에 붙지 않은 세션에는 아무것도 넣지 않는다 |
| 세션 시작, 작업 자리 바뀜 | 세션이 지금 있는 폴더를 관제소에 적는다. 관제소는 이것으로 코드 코멘트를 받을 세션을 찾는다 |
| 도구 호출 뒤, 프롬프트 입력, 멈춤 | 관제소 코드 뷰어에서 이 세션에 보낸 코드 코멘트를 집어 맥락에 붙인다. 온 것이 없으면 바로 끝난다. 멈춘 세션은 코멘트가 오면 깨어난다 |
| Bash 실행 전 | 머지 큐를 거치지 않고 `git worktree remove` 로 워크트리를 지우려 하면 막는다. 큐를 타면 머지 뒤 백업이 남는다 |
| 세션 시작(새 세션·`/clear`·압축 뒤)과 subagent 시작 | 관제소 팀 규칙 한 겹(`rules/team-rules.md`)을 맥락에 넣는다. subagent 에는 짧은 판(`rules/team-rules-subagent.md`, 이슈 #20340 — 이슈 흐름은 controller 몫이라 뺐다)을 싣는다. 첫 줄이 「관제소 팀 규칙(플러그인 <판>)」(짧은 판은 「…, subagent 짧은 판)」)이라 실렸는지 대화 기록에서 보인다. 끄려면 환경변수 `WATCHDOG_TEAM_RULES=off` |
| subagent 띄우기 전(Agent 도구) | 모델을 적지 않고 띄운 subagent 에 설정 화면 「subagent 모델」 카드의 역할별 모델(기본 sonnet, 머지 리뷰·독립 확인은 opus)을 채운다. 모델을 적은 호출과 표에 없는 종류(Explore·fork 등)는 그대로 둔다. 권한 모드 auto 에서는 채우지 않고 모델을 적어 다시 부르라고 되돌린다 — 훅 없이도 그 모델로 돌 호출(정의가 같은 모델을 박은 역할, 전역 기본 `CLAUDE_CODE_SUBAGENT_MODEL` 이 같은 general-purpose)은 그대로 보낸다. 채운 기록은 관제소 홈의 `subagent-model-fills.jsonl`. 끄려면 환경변수 `WATCHDOG_SUBAGENT_MODEL=off`. 설계는 `specs/2026-12-12-subagent-models.md` |
| 멈춤 | 이슈에 붙은 백그라운드 세션이 대화 글로만 물었으면(보기 나열, 「~할까요?」, 「정해 주세요」) 한 번 되돌려 결정 카드로 올리게 한다. 이번 턴에 올린 결정이 있으면 그냥 지나간다. 끄려면 환경변수 `WATCHDOG_ASK_CARD=off` |

훅은 관제소를 찾지 못하면 조용히 끝난다. 관제소가 없는 머신에서 이 플러그인이 세션을 막지 않는다.
팀 규칙 훅만은 관제소가 없어도 규칙을 낸다 — 규칙 글이 플러그인 안에 있다.

### 갱신

갱신은 관제소 갱신과 같다. 클론에서 `git pull` 뒤 `bin/install` 을 다시 돌린다. 플러그인 버전은 발행할 때 정해진다.
플러그인 내용이 지난 발행과 같으면 버전도 그대로고, 바뀌었으면 `0.<발행 날짜>.<원본 커밋 수>` 로 새 버전이 붙는다. install 은
발행본의 버전을 그대로 쓰고 다시 찍지 않는다. 그래서 `claude plugin list` 에 보이는 버전이 발행 버전과 같다. 플러그인은
배포 사본 자리에서 그대로 실려 버전이 아무것도 고정하지 않는다. 판은 클론의 체크아웃이 정한다 — `git pull && bin/install`
뒤 새 세션부터 새 판이고, 이미 떠 있는 세션의 훅도 그 순간부터 새 스크립트를 부른다. 옛 판으로 돌아가려면
`git checkout r<n>` 뒤 `bin/install`. 버전은 `claude plugin list` 에 보이는 표시일 뿐이다.

지금 깔린 판은 다음으로 본다.

```bash
claude plugin list
```
