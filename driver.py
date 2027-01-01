"""구동기 자리(이슈 #20632, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.2) — 세션을 띄우고 읽는 일을 누가 하나.

구동기는 둘뿐이다(`NAMES`). `claude` 는 핵심이 들고(`ClaudeDriver`), `api` 는 플러그인이 `reg.driver(obj)` 로 넣는다. 세션 행과
발사 원장의 빈 값은 Claude 다. `dispatch`·`sessguard`·`transcript`·`permask` 의 공개 함수는 이름과 꼴을 그대로 두고 안에서 이
모듈로 가른다.

구동기 객체는 `NAME`, `FEATURES`(frozenset — 그 구동기에만 있는 기능 이름)와 아래 메서드(`METHODS`)를 갖는다.

걸리는 시간의 약속: `live`·`session_row`·`owns`·`rows`·`row_names`·`models`·`full` 은 이 머신의 파일만 읽고 곧바로 돌아온다(화면이 그릴
때마다 부른다). `send`·`stop`·`interrupt`·`answer` 는 30초보다 짧은 제 시간 제한을 갖고, 그것을 넘기면 나중에라도 하지 않는다 —
핵심은 넘긴 부름을 못 한 것으로 적는다(늦게 전한 권한 답은 다시 `pending` 이 된 행과 어긋난다). 핵심은 읽기 2초, 나머지 30초에서
기다리기를 그만두고 `DriverError` 를 낸다(`_Timed`). 그래서 이 열한 메서드는 **부를 때마다 다른 스레드**에서 돈다 — sqlite 연결과
스레드 지역 값을 부름 사이에 들고 있지 않는다. `start`·`resume`·`short`·`work` 는 부른 스레드에서 돌고 시한이 없다.

- `start(prompt, seq, *, cwd, model, once, display, effort, skip_perms, perm_mode) -> Started` — 실패는 던지지 않고 `rc != 0` 과
  `out` 으로 말한다. Claude 만 몸통(`dispatch._launch_now`)의 예외를 그대로 올린다 — 지금 부르는 쪽이 그 예외를 읽는다.
  `ctx_max`(끊을 선의 %)는 Claude 에만 온다 — Claude 훅이 읽는 값이다. `allow`(한 번짜리에 열어 줄 허용 규칙, 이슈 #20743)도 Claude 에만
  온다 — 다른 구동기는 `once` 의 도구 요청을 스스로 승인해야 한다(물을 사람이 없다).
  `agent` 와 `sid`(한 번짜리의 에이전트 정의와 미리 정한 세션 번호, 이슈 #20731)도 Claude 에만 온다.
  `heir`(`(옛 세션 id, 브랜치, 커밋, 인계문)`, 이슈 #20643)는 이어달리기일 때만, Claude 밖의 구동기에만 온다. 새 세션은 그 커밋에 선 그
  이름의 브랜치에서 `HANDOFF.md` 와, 옛 세션이 그 이슈(`seq` 의 번호)와 그 브랜치로 찍은 증거를 갖고 시작한다. 모델, effort, 권한, 폴더는 옛
  세션의 것이고 함께 온 값은 안 쓴다. 네 값은 상자가 보낸 글이다 — 구동기가 옛 세션의 것인지 스스로 확인하고, 아니면 띄우지 않는다. 지면 옛
  세션에는 아무 일도 없다. 같은 옛 세션을 이어받은 세션이 살아 있으면 커밋이 달라도 둘째를 띄우지 않고 그 `id8` 을 준다 — 답을 못 들은 옛
  세션이 더 커밋하고 다시 부른다.
  `once=True` 는 한 턴을 돌고 끝나는 발사라 `id8` 이 빈 글이다. 그 밖에 `rc` 0 이면 `id8` 을 반드시 준다.
- `send(sock, text, *, timeout)` — 못 넣으면 `DriverError`. 글이 떠났는데 들어갔는지 모르면 `Unsure` 다. 위 약속의 예외다: 멎은
  세션이 풀리면 그 글이 나중에 들어간다. 그래서 핵심은 `Unsure` 를 받으면 저절로 다시 보내지 않고, 사람에게 모른다고 말한다.
- `resume(sid, prompt, cwd) -> Resumed` — 끝난 세션을 앞 대화 그대로 다시 띄워 글을 넣는다. 그새 떠 있거나 뜨는 중이면 둘째를 띄우지 않고
  그 세션에 넣는다(한꺼번에 불려도 글마다 한 번씩 들어간다). 글이 떠났는데 들어갔는지 모르면 `Unsure` 를 던진다.
- `stop(id8) -> (멈췄나, 글)` — 세션을 끝낸다.
- `interrupt(id8) -> (멈췄나, 글)` — 도는 턴만 끊고 세션은 살려 둔다(글을 이어 받는다). 참이면 돌아온 뒤 도는 턴이 없다(원래 없었어도
  참) — 행은 `idle` 이고 기록에는 「사람이 끊은 턴」 줄이 선다. 기다리던 권한 요청은 닫는다. 산 세션이 아니거나 못 끊으면 거짓과 까닭이다.
  Claude 만 다르다: 참은 멈춤 표식을 걸었다는 뜻이고 턴은 다음 도구 앞에서 선다(`sessionctl`).
- `live(ended=False) -> [행]` — `sessguard.registry_rows` 의 칸에 `state`(`working`·`blocked`·`done`)를 더한다. Claude 밖의 구동기는 세
  칸을 더 낸다: `resumable`(끝난 뒤 이어 띄울 수 있나 — `once` 로 띄웠거나 상자를 치웠으면 거짓), `heir_of`(이어받은 옛 세션의 `id8`, 이어받지 않았으면 빈 글)와 `heir_head`(그때 이어받은 커밋, 같은 때 빈 글). 핵심은 이
  칸으로 이미 뜬 이어받은 세션을 알아본다 — 세션이 스스로 바꿀 수 없는 값이어야 한다. 이 머신의 파일만
  읽고 네트워크에 나가지 않는다. 못 읽으면 던진다 — 빈 목록이 아니다. `ended=True` 면 끝난 세션도 싣고(`owns` 가 제 것이라고 하는
  것 모두) 그 행의 `pid` 는 0 이다. 끝난 행의 `state` 는 끝난 모양이다(`sessionlist.ended_shape`): `done` 은 턴을 마치고 끝남(쉬는
  서버를 구동기가 내린 것도 여기다), `stopped` 는 사람이나 세션이 일부러 세움, `working` 은 `stop` 밖에서 일하다 사라짐(끊김)이다.
- `session_row(id8) -> 행 | None` — 그 세션 하나의 `live(ended=True)` 행. 그 세션의 기록만 읽는다(목록이 회차마다 묻는다).
- `rows(sid) -> 기록 파일 경로 | None` — 줄의 꼴은 Claude 의 기록과 같다. `row_names() -> frozenset[sid]` 는 기록이 남은 세션.
  화면이 기대는 줄은 아래 「기록의 줄」에 있다.
- `answer(sid, rid, decision, reason, answers) -> bool` — 참이면 전했고, 거짓이면 기다리는 쪽이 스스로 읽어 간다. 못 전하면 `DriverError`.
  기다리는 쪽이 답을 이미 받은 뒤에는 던지지 않는다 — 던지면 쓰인 승인이 `expired` 로 적힌다.
  `answer` 는 사람이 답할 때만 불린다. 자동 승인(설정 `launch.perm_answer` 가 `auto`)이면 `permask.open_request` 가 행을 처음부터
  `allow` 로 넣고 `answer` 를 부르지 않는다. 그래서 구동기는 요청을 연 직후 그 행의 상태를 읽는다(`permask.get`) — `pending` 이
  아니면 그 상태가 답이다(`allow` 만 승인).
- `models() -> Models` — `by_model` 은 모델마다 받는 effort 다. None 이거나 적지 않은 모델은 `efforts` 전부를, 빈 튜플은 아무것도 안 받는다.
  `refused` 는 제 모델이지만 지금 세션을 안 받는 것 `{모델: 까닭}` 이다. 그 이름으로 띄우면 다른 모델이나 구동기로 넘기지 않고 그 까닭으로
  거절한다. `default` 인 모델도 그렇다. 고쳐야 풀리는 것(꺼진 서버)은 `names` 에 없어 고르는 칸에 안 서고, 기다리면 풀리는 것(쉬는 서버, 다 쓴 하루
  금액)은 `names` 에도 있다. 빼면 모두 막힌 때에 고르는 칸이 Claude 의 목록으로 바뀐다. `default` 가 빈 글이면 모델을 안 고른 세션이 안 뜨고 `why` 가 그 까닭이다.
  `short` 는 `default` 가 빈 글일 때 짧은 부름이 쓸 모델이다(빈 글이면 짧은 부름도 거절한다). `told` 는 `refused` 가운데 구동기가 사람에게 이미 알린
  모델이고, 핵심은 그 거절을 다시 알리지 않는다(`issues.driver_alert`). `waits` 는 `refused` 가운데 사람이 손대지 않아도 때가 되면 풀리는 모델이다(쉬는
  서버, 다 쓴 하루 금액). 자동 발사는 그 거절이면 줄을 선다(`paused`).
- `full(spare=(), ahead=0) -> 까닭` — 새 세션을 받을 자리가 없으면 `FULL_HEAD` 로 시작하는 까닭, 있으면 빈 글. `spare`(sid 나 id8)는 부르는 쪽이 멈추고 새로
  띄울 세션이라 세지 않는다. `ahead` 는 먼저 줄 서서 자리만 나면 뜰 것의 수이고 산 세션처럼 센다. `spare` 가 쥔 자리가 있으면 그 자리로 뜨는 것이라 `ahead` 를
  안 센다. 없어도 되는 메서드다(Claude 에는 없다). 묻기만 하고 자리를 잡지는 않는다: `start`(`heir` 는 뺀다)와 `resume` 이 띄우는 순간에
  다시 세고, 졌으면 `out` 에 같은 까닭을 싣는다. 자동 발사도(`launchgate.slot_block`) 사람이 누른 띄우기도(`issues._launch_or_wait`) 이 까닭이면 줄을 선다.
- `owns(x) -> bool` — sid·id8·sock 어느 것이든 받는다. 끝난 세션도 제 것이면 참이다.
- `short(system, text, *, what, model, effort, timeout) -> Short(body, error, stop, cost_usd, ms)` — 세션 없이 글을 한 번 주고 답을
  받는다(이슈 분류와 요약, 이슈 #20643). `what` 은 무엇을 시켰는지의 영문 한 낱말(`triage`·`summary`)이고, `model`·`effort` 는
  `short_route` 가 맞춘 값이다(`effort` 는 None 일 수 있다). 부른 스레드에서 돌고 핵심의 시한이 없으니 `timeout`(초) 안에 스스로
  끝낸다. 던지지 않는다. 답을 받았으면 `body` 만 차고, 졌으면 `error` 에 사람이 읽을 그 부름의 까닭을 적는다. `stop` 은 이
  관제소의 사정(키, 연결, 잔액)으로 져서 다음 것을 불러도 똑같이 질 때의 한 줄 까닭이고, 그때도 `error` 를 채운다. 여러 건을 도는
  쪽은 `stop` 을 보면 회차를 멈춘다. 둘 다 화면과 기록에 그대로 실리므로 키를 적지 않는다. `cost_usd` 를 모르면 0 이 아니라 None 이다.
  **Claude 에는 없다**(`NOT_CLAUDE`) — Claude 의 짧은 부름은 부르는 모듈마다 제 명령을 갖고 있고, 부르기 전에 `short_route` 로 가른다.
- `work(role, prompt, *, cwd, model, effort, sec, caller="", base=None, files="") -> Worked(rc, report, branches, note, sid)` — 일꾼 하나가 맡은 일을 끝낼
  때까지 기다린다(`bin/side-run`, 이슈 #20731). `role` 은 `impl` 이나 `review`(읽고 보고만 한다)다. 부른 스레드에서 돌고 핵심의 시한이 없으니
  `sec`(초) 안에 스스로 끝낸다. 던지지 않고, 어떻게 끝나든(부른 프로세스가 죽어도) 도는 일꾼을 남기지 않는다. `rc` 는 0 마쳤다, 1 잘못
  끝났다(오류, 끊김, 빈 답), 3 거절해서 아무것도 안 띄웠다, 4 시한이 지났다. `report` 는 마지막 답이고 `rc` 가 0 이면 비지 않는다. `branches` 는 새
  커밋이 든, 원래 저장소의 브랜치 이름이다. `note` 는 사람이 읽을 한 줄이고 화면에 그대로 실리니 키를 적지 않는다. `sid` 는 띄운 것이
  없으면 빈 글이다. `caller` 는 부른 세션의 sid(사람이면 빈 글)이고 일꾼의 금액은 그 세션의 이슈로 센다. `base`(`(브랜치, 커밋)`)는 상자 안에서
  불렀을 때만 온다 — 원래 저장소에 이미 있는 그 커밋에서 시작한다. 세션 없이 관제소가 이슈의 일로 부르면 `caller` 는 `for_issue(번호)` 다. `files` 는
  일꾼에게 보일 폴더이고 그 안의 파일(링크와 하위 폴더는 뺀다)의 사본이 `WORK_FILES` 에 읽기만 되게 선다. 줄 때만 온다. 일꾼은 세션처럼 자리 하나를 쓰고, 자리가 없으면 기다리지 않고 3 이다: 제
  일꾼을 기다리는 세션이 서로 막는다. 관제소에 닿지 못하고, 이어 띄울 수 없고, 이슈의 세션 목록에 안 선다. 없어도 되는 메서드이고
  Claude 에는 없다(`siderun` 이 스스로 돌린다). 부르는 길은 `driver.work` 하나다.

- `worker_model() -> (model, why)` — 모델을 안 정한 `work` 가 쓸 모델이다(설정 「하위 일꾼 모델」). 안 골랐으면 둘 다 빈 글이고, 골랐는데 지금
  못 쓰면 `model` 이 빈 글이고 `why` 가 그 까닭이다. 빈 글이면 부르는 쪽이 기본 모델로 맡긴다. 없어도 되는 메서드다.

산 행의 약속 셋: `kind` 는 `bg`, `sock` 은 글을 받을 수 있는 동안 있는 파일의 절대경로, `pid`·`proc_start` 는 그 세션 하나를 맡은
프로세스의 것이다(`forcerelay.terminate` 가 그 pid 에 신호를 보낸다 — `live_rows` 가 0 이하와 관제소 자신을 거른다). 턴을 마치고
쉬는 산 세션의 `state` 는 `done` 이 아니다 — 자동 정리(`claude_run.finished`)가 그 글자로 쓸어 간다. 쉬는 세션을 `working` 으로
적으면 산 세션으로 세고 발사 자리 하나를 차지한다.

산 행의 칸에서 부르는 쪽이 기대는 값: `status` 는 `busy`(턴이 도는 중 — 도는 중 화면과 한도 깨우기가 이 글자로 가른다)·`idle`·
`waiting` 이다. 권한 답을 기다리면 `waiting` 이고 `waiting_for` 는 `permission` 으로 시작한다. `status_at`(그 상태가 된 때)과
`started_at` 은 epoch 밀리초이고 `status_at` 은 `stop` 에도 옮겨 간다.

기록의 줄(`transcript.turns`·`now_line`·`block` 이 읽는 것). 모든 줄에 `type`, `uuid`, `timestamp`(`Z` 로 끝나는 UTC)가 있다.
- 받은 글: `type` 이 `user`, `message.content` 는 글. 세션을 띄운 글은 `origin.kind` 가 `human` 이고 `turnPosition` 이
  `{"promptIndex": 1, "turnIndex": 1}` 이다. 터미널이 없는 구동기는 그 뒤에 넣은 글을 `origin` `{"kind": "peer", "name": "관제소"}` 와
  `isMeta` 로 적는다 — `human` 이면 화면이 「터미널에서 친 글」이라고 한다. `promptId`·`turnPromptId` 는 턴마다 새 값이다 — 같으면 두
  턴이 하나로 묶인다. 관제소가 넣은 글의 머리 줄은 그대로 둔다(그 번호로 「읽음」과 「답함」을 가린다).
- 답: `type` 이 `assistant`, `message` 에 `id`, `model`, `content`(블록 목록), `usage`. 도구를 부르면 `tool_use` 블록이고 그 결과는
  `tool_use_id` 가 같은 `tool_result` 블록을 단 `user` 줄이다 — 결과 줄이 없으면 도는 도구로 보인다.
- 턴의 끝: `type` 이 `system`, `subtype` 이 `turn_duration`, `durationMs`. 턴마다 마지막에 하나를 쓴다. 없으면 다음 글이 올 때 그 턴이
  「턴이 끊겼다」로 서고 보낸 글이 「답함」이 되지 않는다. 권한 답을 기다리는 동안에는 아직 쓰지 않는다.
- 턴이 끝난 뒤에 구동기가 하는 말: `type` 이 `system`, `subtype` 이 `transcript.DRIVER_NOTE`, `content` 는 글. 끝 줄을 따로 쓰지 않는다 —
  화면에 그 줄만 서고 앞 턴의 끝과 답은 그대로다. 턴이 도는 중의 말은 「답」 줄로 적는다. 구동기가 모델에게 넣은 말(물음 되돌리기, 맥락
  크기)은 도는 중이어도 이 줄로 적고 열린 턴 안에 선다. 모델이 읽은 글은 싣지 않는다.
- 사람이 끊은 턴: 끝 줄 대신 `origin` 없는 `user` 줄이고 글이 `transcript.INTERRUPT_HEAD` 로 시작한다.

모든 세션 id 는 소문자 UUID 이고 여덟 글자 id 는 `sid[:8]` 이다. API 쪽 id 는 관제소가 짓는다(`new_sid`).

고르기: 설정 `driver.on` 이 하나만 켰으면 늘 그것이고, 안 맞는 모델은 `fit` 이 갈아 끼운다. `both` 면 **고른 모델이 구동기를 정한다** —
그 모델을 목록에 가진 구동기로 뜨고, 안 골랐거나 아무 목록에도 없는 이름이면 `driver.default` 다. 이슈와 배치에는 구동기 칸이 없다. 고른
모델의 구동기가 실리지 않았으면 거절하고 다른 것으로 넘기지 않는다. 모델은 막이를 못 이긴다: 요청이 못 박은 것(`require`)과 이슈의 표식
(`pinned`)이 다르면 어느 모델이어도 안 뜬다. 발사 앞에서 묻는 자리는 실제로 띄울 모델을 `model` 로 주거나 `choosing` 안에서 묻는다.

싣기: 콘솔에서는 `plugin_registry.load_all` 이 넣고, 콘솔 밖 프로세스(머지 워커·배치·CLI)에서는 `others()` 가 처음 불릴 때
`plugin_registry.load_drivers` 를 한 번 부른다.

`tracker` 처럼 아래층 모듈이 이 모듈을 싣으므로 최상위 import 는 표준 라이브러리와 `claude_run` 뿐이다. 나머지는 함수 안에서 싣는다.
"""
import collections
import contextlib
import contextvars
import datetime
import functools
import os
import sys
import threading
import time
import uuid
from collections import namedtuple

import claude_run

CLAUDE, API = "claude", "api"
NAMES = (CLAUDE, API)
LABELS = {CLAUDE: "Claude", API: "API"}
METHODS = ("start", "send", "resume", "stop", "interrupt", "live", "session_row", "rows", "answer", "models", "owns",
           "row_names", "short")
NOT_CLAUDE = ("short",)         # `METHODS` 가운데 Claude 에 없는 것 — 플러그인의 구동기는 모두 가져야 한다(`check`)
MAY = ("full", "work")         # 없어도 되는 메서드
MORE_CELLS = ("state", "resumable", "heir_of", "heir_head")      # `live` 의 행이 등록부 행보다 더 갖는 칸 — 등록부에 섞을 때 뺀다
READS = ("live", "session_row", "owns", "rows", "row_names", "models", "full")
ACTS = ("send", "stop", "interrupt", "answer")
READ_SEC, ACT_SEC = 2, 30       # 다른 구동기를 기다리는 시한(`_Timed`) — `READS` 와 `ACTS`
Started = namedtuple("Started", "label rc out id8")
Resumed = namedtuple("Resumed", "ok out id8 stray")
# default 는 names 가운데 하나이거나 빈 글, by_model 은 {모델: (effort, …)}. 뒤의 다섯은 머리말의 `models` 에 있다
Models = namedtuple("Models", "names efforts default by_model refused why short told waits", defaults=(None, {}, "", "", frozenset(), frozenset()))
Short = namedtuple("Short", "body error stop cost_usd ms")
Worked = namedtuple("Worked", "rc report branches note sid", defaults=("", (), "", ""))
Row = namedtuple("Row", "name label driver efforts")       # 고르는 칸의 한 줄(`catalog`)
USES = ("session", "short", "subagent")

_TABLE = {}                     # 이름 → 구동기 객체. claude 는 담지 않는다
_OWNER = {}                     # 이름 → 넣은 플러그인 — 같은 플러그인을 `load_all` 이 다시 실으면 제 것을 갈아 끼운다
_ready = False                  # 콘솔 밖 싣기를 마쳤나 — 마치기 전에는 다른 스레드가 빈 표를 「없다」로 읽지 않게 기다린다
_busy = False                   # 싣는 중(같은 스레드가 등록 도중 다시 물으면 지금 표를 준다)
_failed = None                  # 싣기가 던진 (시각, 사유) — `RETRY_SEC` 동안은 다시 싣지 않고 이 사유를 낸다
RETRY_SEC = 10
_SAID = set()                   # `say` 가 이미 낸 줄
FULL_HEAD = "API 자리가 없다"     # 자리가 없다는 까닭의 머리(`full`)
SERVER_HEAD = "API 서버 탓에 일꾼이 못 마쳤다"     # 일꾼(`work`)이 제 일이 아니라 서버 때문에 진 까닭의 머리
WORK_FILES = "/run/wd/files"    # 일꾼에게 준 파일(`work` 의 `files`)이 일꾼에게 보이는 자리
_ISSUE_HEAD = "issue:"
PAUSE_HEAD = "API 모델이 잠시 막혔다"  # 기다리면 풀리는 거절이라는 까닭의 머리(`paused`)
_TOLD = collections.deque(maxlen=20)        # 구동기가 이미 알렸다고 한 거절의 까닭(`told`)


def say(line):
    """stderr 한 줄 — 같은 글은 프로세스당 한 번만 낸다(화면이 다시 그려질 때마다 쌓이지 않게)."""
    if line not in _SAID:
        _SAID.add(line)
        print(line, file=sys.stderr, flush=True)


class DriverError(Exception):
    """구동기가 일을 못 했다. 글이 곧 사유다."""


class Unsure(DriverError):
    """시킨 일이 됐는지 모른다. 됐을 수 있으므로 저절로 다시 하지 않는다."""


class Refused(Exception):
    """띄우거나 이어 띄울 구동기가 없다. 글이 곧 사유다."""


class _LoadError(DriverError, Refused):
    """구동기를 싣는 일 자체가 졌다 — 읽는 쪽(`DriverError`)과 고르는 쪽(`Refused`)이 모두 제 갈래로 받는다."""


class ClaudeDriver:
    """Claude Code 구동기 — 지금 있는 몸통을 부를 때 이름으로 찾는다(시험이 `dispatch._launch_now` 따위를 갈아 끼운다).
    `dispatch.run_claude` 같은 공개 함수로 돌아가지 않는다 — 그쪽이 이 객체를 부른다."""
    NAME = CLAUDE
    FEATURES = frozenset({"swap_model", "rename", "attach"})

    def start(self, prompt, seq, *, cwd="~", model=None, once=False, display="", effort=None, skip_perms=False,
              perm_mode=None, ctx_max=None, allow=None, agent=None, sid=None, shut=None):
        import dispatch
        label, rc, out = dispatch._launch_now(prompt=prompt, seq=seq, cwd=cwd, model=model, once=once, display=display,
                                              effort=effort, skip_perms=skip_perms, perm_mode=perm_mode,
                                              **({"ctx_max": ctx_max} if ctx_max else {}), **({"allow": allow} if allow else {}),
                                              **({"agent": agent, "sid": sid} if agent else {}), **({"shut": shut} if shut is not None else {}))
        return Started(label, rc, out, claude_run.parse_bg_id(out))

    def send(self, sock, text, *, timeout=None):
        import peersock
        try:
            peersock.post(sock, text, **({} if timeout is None else {"timeout": timeout}))
        except peersock.PeerError as e:
            raise DriverError(str(e)) from e

    def resume(self, sid, prompt, cwd):
        import dispatch
        return Resumed(*dispatch._resume_now(sid, prompt, cwd))

    def stop(self, id8):
        import dispatch
        return dispatch._stop_now(id8)

    def interrupt(self, id8):
        import sessionctl
        return sessionctl._interrupt_now(id8)

    def live(self, ended=False):
        """등록부의 산 세션. 끝난 세션은 등록부에 없어 `ended` 여도 더 싣지 않는다 — 그 목록은 `dispatch.agents_all` 이 낸다.
        쉬는 세션(`idle`)도 `working` 이다 — CLI 의 `state` 처럼 산 세션을 `done` 으로 적지 않는다."""
        import sessguard
        return [dict(r, state="blocked" if r["status"] == "waiting" else "working") for r in sessguard._claude_rows()]

    def session_row(self, id8):
        return next((r for r in self.live() if r["bg"] == id8), None)

    def rows(self, sid):
        import transcript
        return transcript._claude_path(sid)

    def row_names(self):
        import transcript
        return transcript._claude_names()

    def answer(self, sid, rid, decision, reason, answers):
        return False            # 권한 훅이 표를 스스로 읽어 간다

    def models(self):
        return Models(claude_run.MODELS, claude_run.EFFORT_LEVELS, claude_run.MODELS[0])

    def owns(self, x):
        return False            # Claude 는 「아무도 제 것이라고 하지 않은 나머지」다


_CLAUDE = ClaudeDriver()

_INSIDE = threading.local()     # .on — 시한을 재는 스레드 안이다. 구동기가 제 일 도중 다시 물은 것은 바깥 시한이 덮는다


class _Timed:
    """플러그인 구동기를 감싸 `start`·`resume`·`short`·`work` 밖의 부름에 시한을 둔다. 실린 구동기는 모두 이 꼴로 나간다(`others`·`get`).

    부를 때마다 데몬 스레드 하나를 쓴다. 스레드를 돌려쓰면 막힌 부름 하나가 뒤의 부름을 줄 세우고, `ThreadPoolExecutor` 는 막힌
    스레드가 있으면 프로세스가 안 끝난다. 시한을 넘긴 스레드는 끊을 길이 없어 남는다. 넘긴 것이 읽기면 그것이 끝날 때까지 읽기가,
    `ACTS` 면 `ACTS` 가 기다리지 않고 바로 진다 — 남는 스레드가 쌓이지 않는다. 두 갈래는 서로 막지 않는다: `owns`·`live` 는 Claude
    세션을 다루는 길도 거치므로 막힌 `send` 하나가 세우면 안 되고, 읽기가 막힌 세션도 사람이 멈춰 볼 수 있어야 한다."""

    def __init__(self, obj):
        self._obj, self._late, self._lock = obj, [], threading.Lock()       # _late — 시한을 넘기고 도는 (메서드, 끝남)

    def __getattr__(self, name):
        value = getattr(self._obj, name)
        if name in READS or name in ACTS:
            return functools.partial(self._call, name, value)
        return value

    def __eq__(self, other):
        return self._obj is (other._obj if isinstance(other, _Timed) else other)

    def __hash__(self):
        return id(self._obj)

    def _call(self, name, fn, /, *args, **kw):
        if getattr(_INSIDE, "on", False):
            return fn(*args, **kw)
        read = name in READS
        with self._lock:
            self._late = [x for x in self._late if not x[1].is_set()]
            stuck = next((m for m, _done in self._late if (m in READS) == read), "")
        if stuck:
            raise DriverError(f"{_label(self)}: 앞서 부른 「{stuck}」 이 아직 안 끝나 「{name}」 을 부르지 않았다")
        got, done, ctx = [], threading.Event(), contextvars.copy_context()

        def run():
            _INSIDE.on = True
            try:
                value = ctx.run(fn, *args, **kw)
                got.append((list(value) if name == "live" else value, None))     # 늦게 도는 생성기도 시한 안에서 다 읽는다
            except BaseException as e:  # noqa: BLE001 — 부른 스레드에서 그대로 다시 던진다
                got.append((None, e))
            finally:
                done.set()
        try:
            threading.Thread(target=run, name=f"driver-{name}", daemon=True).start()
        except RuntimeError as e:
            raise DriverError(f"{_label(self)}: 「{name}」 을 부를 스레드를 못 띄웠다 — {e}") from e
        limit = READ_SEC if read else ACT_SEC
        if not done.wait(limit):
            with self._lock:
                self._late.append((name, done))
            late = f"{_label(self)}: 「{name}」 이 {limit}초 안에 안 끝났다"
            raise DriverError(late) if read else Unsure(f"{late}. 됐는지 모른다")
        value, err = got[0]
        if err is not None:
            raise err
        return value


_TIMED = {}                     # 이름 → 감싼 것. 막힌 부름을 기억해야 해서 부를 때마다 새로 감싸지 않는다


def _timed(obj):
    t = _TIMED.get(obj.NAME)
    if t is None or t._obj is not obj:
        t = _TIMED[obj.NAME] = _Timed(obj)
    return t


def check(entries):
    """`[(플러그인, 구동기)]` 를 넣지 않고 검사만 한다 — 이름·메서드·겹침이 틀리면 ValueError. 같은 플러그인이 전에 넣은 것은
    겹침이 아니다 — 콘솔에서 `load_all` 보다 먼저 구동기를 물으면 그 플러그인을 두 번 싣는다."""
    seen = set()
    for plugin, obj in entries:
        name = getattr(obj, "NAME", None)
        if name not in NAMES:
            raise ValueError(f"{plugin}: 모르는 구동기 이름: {name!r} — {list(NAMES)}")
        if name == CLAUDE:
            raise ValueError(f"{plugin}: 구동기 {CLAUDE} 는 핵심이 든다")
        missing = [m for m in METHODS if not callable(getattr(obj, m, None))]
        if missing:
            raise ValueError(f"{plugin}: 구동기 {name} 에 메서드가 없다: {missing}")
        if name in seen or (name in _TABLE and _OWNER.get(name) != plugin):
            raise ValueError(f"{plugin}: 구동기 {name} 을 이미 누가 넣었다")
        seen.add(name)


def add(entries):
    entries = list(entries)
    check(entries)
    _TABLE.update({obj.NAME: obj for _plugin, obj in entries})
    _OWNER.update({obj.NAME: plugin for plugin, obj in entries})


def _ensure():
    """콘솔 밖 프로세스면 `DRIVER` 표식이 든 플러그인을 한 번 싣는다. 싣기가 던지면 `_LoadError` 다.

    잠금은 등록부의 것 하나만 쓴다 — 여기 따로 두면 싣는 중에 묻는 스레드와 물어서 싣는 스레드가 서로 기다린다. 플러그인을
    등록하는 도중에 물었으면 그 플러그인의 구동기가 아직 없으므로 마친 것으로 적지 않고, 다음에 물을 때 마저 넣는다."""
    global _ready, _busy
    if _ready:
        return
    _raise_recent()
    try:
        import plugin_registry
        with plugin_registry.LOAD_LOCK:
            if _ready or _busy:
                return
            _raise_recent()             # 기다리는 사이 앞 스레드가 졌다
            _busy = True
            try:
                plugin_registry.load_drivers()
                _ready = not plugin_registry.registering()
            except Exception as e:  # noqa: BLE001 — 잠금을 쥔 채 적어야 기다리던 스레드가 다시 다 싣지 않는다
                raise _note_failed(e) from e
            finally:
                _busy = False
    except _LoadError:
        raise
    except Exception as e:  # noqa: BLE001 — 못 실은 것을 「없다」로 접지 않는다
        raise _note_failed(e) from e


def _note_failed(e):
    global _failed
    _failed = (time.monotonic(), f"구동기 플러그인을 못 실었다 — {type(e).__name__}: {e}")
    return _LoadError(_failed[1])


def drop(plugins):
    """그 플러그인들이 넣은 구동기를 표에서 뺀다 — `plugin_registry.load_all` 이 지게 한 플러그인이 콘솔 밖 길로 먼저 넣은 것."""
    for name, plugin in list(_OWNER.items()):
        if plugin in plugins:
            _TABLE.pop(name, None)
            _OWNER.pop(name, None)


def _raise_recent():
    if _failed and time.monotonic() - _failed[0] < RETRY_SEC:
        raise _LoadError(_failed[1])


def others():
    """claude 밖의 실린 구동기 객체들."""
    _ensure()
    return tuple(_timed(_TABLE[n]) for n in NAMES if n in _TABLE)


def loaded():
    """실린 구동기 이름. 맨 앞은 늘 claude 다."""
    return (CLAUDE, *(d.NAME for d in others()))


def get(name):
    """이름으로 구동기 객체. 없으면 `Refused` — Claude 로 넘기지 않는다."""
    if name == CLAUDE:
        return _CLAUDE
    _ensure()
    if name in _TABLE:
        return _timed(_TABLE[name])
    label = LABELS.get(name)
    if label is None:
        raise Refused(f"구동기 「{name}」 은 모르는 이름이다")
    import plugin_registry
    why = plugin_registry.driver_failures()
    raise Refused(f"구동기 「{label}」 가 실리지 못했다 — {why}" if why else
                  f"구동기 「{label}」 가 없다 — 그것을 넣는 플러그인이 켜져 있지 않다")


def _label(d):
    return f"구동기 「{LABELS[d.NAME]}」"


def owner(x):
    """sid·id8·sock 가운데 하나의 주인 구동기. 아무도 제 것이라고 하지 않으면 None(Claude 몫)이다.
    구동기가 답을 못 하면 `DriverError` 다 — 「모른다」를 Claude 로 접으면 남의 세션에 옛 몸통이 닿는다."""
    if not x:
        return None
    for d in others():
        try:
            mine = d.owns(x)
        except Exception as e:  # noqa: BLE001
            raise DriverError(f"{_label(d)}: 세션 주인을 못 물었다 — {e}") from e
        if mine:
            return d
    return None


def name_of(conn, sid):
    """sid·id8 의 세션을 맡은 구동기 이름 — 화면이 쓴다. 주인(`owner`)이 없으면 발사 원장이 적은 것(플러그인이 빠져도 남는다)이고
    둘 다 없으면 claude 다. 주인을 못 물으면 던지지 않고 사유를 남기고 원장을 본다. 실렸는지는 `missing` 이 답한다."""
    try:
        d = owner(sid)
        if d is not None:
            return d.NAME
    except DriverError as e:
        say(f"[driver] {e} — 발사 원장의 구동기로 그린다")
    import tracker
    return tracker.driver_of_bg(conn, str(sid or "")[:8]) or CLAUDE


def _ledger(x, conn=None):
    """발사 원장이 적은 그 세션의 구동기 이름(플러그인이 빠져도 남는다). 원장에 없거나 Claude 이거나 못 읽으면 빈 글이다."""
    if not x:
        return ""
    try:
        import tracker
        if conn is not None:
            return tracker.driver_of_bg(conn, str(x)[:8])
        conn = tracker.connect()
        try:
            return tracker.driver_of_bg(conn, str(x)[:8])
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        say(f"[driver] 발사 원장을 못 읽어 구동기를 Claude 로 본다 — {e!r}")
        return ""


def missing(name):
    """그 이름의 구동기가 실려 있지 않나 — 못 실은 것도 참이다."""
    try:
        return name not in loaded()
    except DriverError:
        return name != CLAUDE


# ── Claude 에만 있는 기능 ──────────────
# 세션마다 가리는 것은 그 세션의 구동기를 따르고(`can`·`shows`) 설정을 안 본다 — API 로 돌려도 도는 Claude 세션은 그대로다.
# 관제소 전체에서 가리는 것(계정·한도·Claude 전용 설정 칸)은 설정 「구동기」를 따른다(`uses_claude`).

def can(x, feature, conn=None):
    """sid·id8 의 세션에 그 기능이 있나 — `swap_model`(뜬 세션의 모델 바꾸기)·`rename`(세션 이름 고치기)·`attach`(터미널에서 붙기).
    주인이 없거나 주인을 못 물으면 발사 원장을 본다 — 플러그인이 빠지거나 깨진 API 세션을 Claude 로 보지 않는다. 원장도 모르면
    못 물은 것은 `DriverError`, 주인이 없는 것은 Claude 다. `conn` 을 주면 원장을 그 연결로 읽는다."""
    err = None
    try:
        d = owner(x)
    except DriverError as e:
        d, err = None, e
    if d is None and (name := _ledger(x, conn)) not in ("", CLAUDE):
        return name in _TABLE and feature in _TABLE[name].FEATURES
    if err is not None:
        raise err
    return feature in (d or _CLAUDE).FEATURES


def shows(x, feature, fallback, conn=None):
    """화면이 쓰는 `can` — 답을 못 얻으면 사유를 남기고 `fallback` 이다."""
    try:
        return can(x, feature, conn)
    except DriverError as e:
        say(f"[driver] {e} — 「{feature}」 는 {'있는' if fallback else '없는'} 것으로 그린다")
        return fallback


_USES = contextvars.ContextVar("driver_uses", default=None)


def asked_once(fn):
    """`fn` 이 도는 동안 `uses_claude` 의 답을 한 번만 읽는다 — 목록을 그리며 행마다 물으면 그때마다 DB 를 연다."""
    @functools.wraps(fn)
    def run(*a, **k):
        if _USES.get() is not None:
            return fn(*a, **k)
        mark = _USES.set(uses_claude())
        try:
            return fn(*a, **k)
        finally:
            _USES.reset(mark)
    return run


def uses_claude(conn=None):
    """관제소 전체에서 Claude 를 쓰나. 상태 표시줄처럼 자주 묻는 자리가 있어, 구동기 플러그인이 없으면 설정을 읽지 않고 참이다
    (못 실은 것도 참이다 — 있는 것을 감추지 않는다). 행마다 묻는 그리기는 `asked_once` 안에서 부른다."""
    if (known := _USES.get()) is not None:
        return known
    try:
        if loaded() == (CLAUDE,):
            return True
    except DriverError:
        return True
    return CLAUDE in enabled(conn)


def agents_word(more=""):
    """세션 목록을 못 읽었거나 거기 없다는 사유에 적을 목록의 이름 — Claude 를 쓰는 관제소는 치던 명령 그대로다."""
    return f"claude agents{more}" if uses_claude() else "세션 목록"


REPLY_HEAD = "driver: "         # 세션이 부른 `issue-*` 의 응답에 덧붙는 줄 — `config.cli_driver` 가 읽는다


def reply_line(conn, id8):
    """그 세션의 구동기를 CLI 에 알리는 응답 한 줄, Claude 세션이거나 세션을 모르면 빈 글. CLI 는 DB 도 플러그인도 못 보는 상자 안에서
    돌 수 있어 서버가 말한다."""
    name = name_of(conn, id8) if id8 else CLAUDE
    return "" if name == CLAUDE else REPLY_HEAD + name


ENDED_STATES = ("done", "stopped", "working")     # 끝난 행의 `state` — 뜻은 머리말


def _check_pid(d, row, ended):
    pid = row.get("pid")
    if type(pid) is int and pid != os.getpid() and (pid > 0 or (pid == 0 and ended and row.get("state") in ENDED_STATES)):
        return
    raise DriverError(f"{_label(d)}: 세션 {row.get('bg')} 의 pid 가 세션 프로세스가 아니다({pid!r})")


def live_rows(ended=False):
    """claude 밖 구동기의 산 세션(등록부 행 꼴에 `state` 를 더한 것). `ended=True` 면 끝난 세션(pid 0, `state` 는 `ENDED_STATES`)도 싣는다.
    못 읽으면 `DriverError` 다. 산 행의 pid 가 0 이하이거나 이 프로세스면 거절한다 — 받은 쪽이 그 pid 에 신호를 보낸다."""
    out = []
    for d in others():
        try:
            rows = list(d.live(ended=ended))
        except DriverError:
            raise
        except Exception as e:  # noqa: BLE001 — 못 물어본 것을 「없다」로 접지 않는다
            raise DriverError(f"{_label(d)}: 산 세션을 못 읽었다 — {type(e).__name__}: {e}") from e
        for r in rows:
            _check_pid(d, r, ended)
        out += rows
    return out


def agent_row(row):
    """등록부 행 → `claude_run.parse_agents` 행 꼴. 끝난 세션(pid 0)의 `pid` 는 그쪽처럼 빈 글이다."""
    return {"id": row["bg"], "sid": row["sid"], "name": row.get("name") or "",
            "kind": claude_run.BG_KIND if row.get("kind") == "bg" else str(row.get("kind") or ""),
            "cwd": row.get("cwd") or "", "state": row.get("state") or "", "status": row.get("status") or "",
            "pid": str(row.get("pid") or ""), "startedAt": str(row.get("started_at") or "")}


def session_row(id8):
    """claude 밖 구동기의 세션 하나의 행(끝난 것도). 어느 구동기의 것도 아니면 None 이고, 못 물으면 `DriverError` 다."""
    d = owner(id8)
    if d is None:
        return None
    try:
        row = d.session_row(id8)
    except DriverError:
        raise
    except Exception as e:  # noqa: BLE001 — `live_rows` 와 같다
        raise DriverError(f"{_label(d)}: 세션을 못 읽었다 — {type(e).__name__}: {e}") from e
    if row is not None:
        _check_pid(d, row, True)
    return row


def rested(row):
    """`agents_all` 행이 **쉬어 내려간** claude 밖 구동기 세션인가(이슈 #20731) — API 구동기 주인이고, pid 가 없고,
    구동기의 세션 행이 `resumable` 이 참이며 `state == "done"` 일 때만 참이다. `stopped`(사람·관제소가 멈춤)·
    `working`(끊김)·`resumable=False`(한 번짜리·상자 치움)와 주인을 못 묻는 `DriverError` 는 거짓으로 접는다 —
    진짜 끝난 세션 쪽이라 `codesend.targets` 의 상한에 그대로 걸린다."""
    if not isinstance(row, dict) or row.get("pid"):
        return False
    key = row.get("id") or row.get("bg") or row.get("sid") or ""
    if not key:
        return False
    try:
        r = session_row(key)
    except DriverError:
        return False
    return bool(isinstance(r, dict) and not r.get("pid") and r.get("resumable") and r.get("state") == "done")


def job_state(id8):
    """claude 밖 구동기 세션의 상태 — Claude 의 잡 `state.json` 에서 읽는 두 칸(`state`, `updatedAt` 은 `Z` 로 끝나는 UTC 글).
    어느 구동기의 것도 아니면 None 이고, 못 물으면 `DriverError` 다."""
    row = session_row(id8)
    if row is None:
        return None
    at = datetime.datetime.fromtimestamp((row.get("status_at") or 0) / 1000, datetime.timezone.utc)
    return {"state": row.get("state") or "", "updatedAt": at.isoformat(timespec="milliseconds").replace("+00:00", "Z")}


def new_sid():
    """관제소가 짓는 세션 id — 소문자 UUID."""
    return str(uuid.uuid4())


# ── 고르는 규칙 — 설정 「구동기」 둘(`driver.on`·`driver.default`) ──────────────

REQUIRE_HEADER = "X-Watchdog-Require-Driver"
_REQUIRED = contextvars.ContextVar("driver_required", default="")
_MAY_PIN = contextvars.ContextVar("driver_may_pin", default=True)


def require(name, *, may_pin=True):
    """이 요청(스레드) 안의 발사를 그 구동기로만 하게 한다. 빈 값이면 푼다. 콘솔이 요청마다 머리말 `REQUIRE_HEADER` 로 부른다.
    `may_pin` 이 거짓이면 발사만 묶고 이슈에 표식(`pin`)은 안 단다 — 머리말은 누구나 달 수 있어, 머리 토큰이 맞는 요청만 표식을 단다.

    API 세션의 상자가 보낸 발사 요청이 이 머리말을 달고 온다. 중계가 구동기를 물어본 뒤 콘솔이 띄우기 전에 사람이 설정을 바꾸면 상자
    안의 글이 상자 밖 세션의 지시문이 되므로, 띄울 구동기를 정하는 자리(`pick`·`for_resume`)가 거절한다. 모르는 이름이면 모두 거절이다."""
    _REQUIRED.set(name or "")
    _MAY_PIN.set(bool(may_pin))


def required():
    """지금 요청이 못 박은 구동기 이름, 없으면 빈 글."""
    return _REQUIRED.get()


@contextlib.contextmanager
def requiring(name, *, may_pin=None):
    """이 안의 발사를 그 구동기로만 하게 한다. 빈 값이면 요청이 못 박은 것을 그대로 둔다. `may_pin` 은 `require` 의 것이고 안 주면 바깥의 것이다."""
    token = _REQUIRED.set(name or _REQUIRED.get())
    pin_token = _MAY_PIN.set(_MAY_PIN.get() if may_pin is None else may_pin)
    try:
        yield
    finally:
        _MAY_PIN.reset(pin_token)
        _REQUIRED.reset(token)


# 요청이 끝난 뒤의 발사(tick, 다른 스레드, 다른 프로세스)는 이 문맥을 못 받는다. 그래서 상자가 글을 쓴 이슈와 상자가 시킨 발사의 이슈에
# 표식 `driver:<이름>` 을 달고, 사람이 안 누른 발사가 지나는 문(`launchgate`)이 그 표식을 읽는다. 어떤 까닭으로 맡긴 발사든(자리, 계정
# 여유, 머지, 날짜, 결정) 표식 하나로 막힌다. 표식은 사람이 Claude 로 띄우거나 Claude 세션을 붙이면 떨어진다(`tracker.add_session`).

def pins():
    """이 요청이 이슈에 달 표식의 구동기 이름, 안 다는 요청이면 빈 글. 이름은 태그 글에 그대로 붙으므로 아는 것만 받는다."""
    want = _REQUIRED.get()
    return want if want in NAMES and _MAY_PIN.get() else ""


def pin(conn, iid):
    """이 요청이 구동기를 못 박았으면(`pins`) 그 이슈에 표식을 단다. 아니면 아무것도 안 한다."""
    want = pins()
    if want:
        import tracker
        tracker.pin_driver(conn, int(iid), want)


def pin_launch(conn, iid):
    """상자가 시킨 발사의 이슈에 표식을 단다 — Claude 로만 뜨는 이슈(`issue_refusal`)는 뺀다. 그 발사는 요청 안에서 거절되고, 표식까지
    달면 상자와 상관없는 다음 발사가 막힌다."""
    want = pins()
    if want and not issue_refusal(want, conn, iid):
        pin(conn, iid)


def pinned(row):
    """이슈 행의 표식이 가리키는 구동기 이름, 없으면 빈 글."""
    import tracker
    return next((t[len(tracker.DRIVER_TAG_PREFIX):] for t in ((row["tags"] if row else "") or "").split(",")
                 if t.startswith(tracker.DRIVER_TAG_PREFIX)), "")


def pin_refusal(conn, row, model=None):
    """표식이 못 박은 구동기가 지금 뜰 것과 달라 스스로 띄우지 않는 까닭, 없으면 빈 글. `model` 은 띄울 모델이고 안 주면 이 이슈의 것이다
    (`pick`). 구동기를 못 고르는 것은 `refusal` 이 말한다."""
    want = pinned(row)
    if not want:
        return ""
    try:
        name = _choose(conn, model, row["id"])
    except (DriverError, Refused):
        return ""
    if name == want:
        return ""
    return (f"{PIN_HEAD}「{LABELS.get(want, want)}」 로만 스스로 띄운다. 지금 설정과 모델로는 「{LABELS[name]}」 로 뜬다 — "
            "읽어 보고 사람이 띄운다")


PIN_HEAD = "상자 안에서 쓴 글이 있어 구동기 "


def _required(name):
    want = _REQUIRED.get()
    if want and want != name:
        raise Refused(f"이 요청은 구동기 「{LABELS.get(want, want)}」 로만 띄울 수 있는데 지금은 「{LABELS[name]}」 로 뜬다")
    return name


def issue_refusal(name, conn, iid):
    """그 구동기로 그 이슈의 세션을 띄우지 않는 까닭, 띄워도 되면 빈 글(이슈 #20637). 조정 이슈, 조정 하위 이슈, 조수 이슈는 Claude 로만
    띄운다 — 상자 안의 세션은 다른 이슈와 다른 세션에 닿지 못해 조정과 조수의 일을 못 하고, 하위 이슈의 글은 상자 밖의 조정자에게 간다."""
    if name == CLAUDE or iid is None:
        return ""
    import coord
    import secretary_ledger
    import tracker
    own = conn is None
    if own:
        conn = tracker.connect()
    try:
        row = tracker.get(conn, int(iid))
        what = ("조정 이슈" if coord.is_coord(row) else "조수 이슈" if row and secretary_ledger.is_any(row) else
                "조정 하위 이슈" if row and coord.parent_coord(conn, int(iid), row) else "")
        how = f"{LABELS[CLAUDE]} 모델을 고르거나 " if what and by_model(conn) else ""
    finally:
        if own:
            conn.close()
    return (f"{what} #{int(iid)} 은 구동기 「{LABELS[name]}」 로 띄우지 않는다. {how}설정 「구동기」 를 {LABELS[CLAUDE]} 로 두고 띄운다"
            if what else "")


def _settings(conn, *keys):
    """설정 값들. `conn` 이 None 이면 여기서 열고 닫는다. 못 읽으면 던진다."""
    import defaults
    if conn is not None:
        return [defaults.get(conn, k) for k in keys]
    import tracker
    conn = tracker.connect()
    try:
        return [defaults.get(conn, k) for k in keys]
    finally:
        conn.close()


def enabled(conn=None):
    """설정 `driver.on` 이 켠 구동기 이름 — 실렸는지는 안 본다. 설정을 못 읽으면 실린 것 모두다(읽는 쪽이 세션을 빠뜨리지 않게)."""
    try:
        on, = _settings(conn, "driver.on")
    except Exception:  # noqa: BLE001
        return loaded()
    return NAMES if on == "both" else (on,)


def by_model(conn=None):
    """고른 모델이 구동기를 정하는 관제소인가 — 설정 `driver.on` 이 `both` 다. 못 읽으면 거짓이다(그때의 거절은 `pick` 이 낸다)."""
    try:
        return _settings(conn, "driver.on") == ["both"]
    except Exception:  # noqa: BLE001
        return False


_BLANK = ("", "-", None)        # 모델을 안 고른 값
_CHOOSING = contextvars.ContextVar("driver_choosing", default=(None, None))


@contextlib.contextmanager
def choosing(iid=None, model=None, *, keep=False):
    """이 안에서 `model` 없이 묻는 것(`pick`·`refusal`·`launches_claude`)을 이슈 `iid` 를 `model` 로 띄우는 일로 답한다 — 발사 자리, 폴더 신뢰,
    PC 고르기처럼 모델을 모르는 깊은 자리가 발사와 같은 답을 내게 한다. `model` 은 이름이거나 이름을 내는 함수(구동기가 모델로 갈릴 때만
    부른다)이고, 안 골랐으면 「-」다. 안 주거나 `keep` 이면 바깥이 같은 이슈에 준 것을 잇고, 그것도 없으면 이슈의 것이다. 다른 이슈의 물음에는 안 듣는다."""
    was = _CHOOSING.get()
    token = _CHOOSING.set(was if was[0] == iid and was[1] is not None and (keep or model is None) else (iid, model))
    try:
        yield
    finally:
        _CHOOSING.reset(token)


def asks_issue(fn):
    """`fn(conn, 이슈, …)` 안의 물음을 그 이슈의 것으로 답하게 한다(`choosing`). 이슈가 None 이면 이슈 없는 세션이다."""
    @functools.wraps(fn)
    def run(conn, *a, **kw):
        iid = a[0] if a else kw.get("issue_id", kw.get("iid"))
        with choosing(None if iid is None else int(iid)):
            return fn(conn, *a, **kw)
    return run


def _asked_model(conn, model, iid):
    """`pick` 이 볼 모델 — 준 것, `choosing` 의 것, 이슈가 다음에 뜰 모델(`issues.next_model`) 차례다. 다 없으면 빈 글이다."""
    if model is None:
        of, named = _CHOOSING.get()
        iid = of if iid is None else int(iid)
        model = named if iid == of else None
    if model is None and iid is not None:
        import issues
        import tracker
        if conn is not None:
            return issues.next_model(conn, iid)
        with contextlib.closing(tracker.connect()) as own:
            return issues.next_model(own, iid)
    return model() if callable(model) else model


def _home(model):
    """모델을 목록에 가진 구동기 이름, 안 골랐거나 아무도 모르는 이름이면 빈 글. claude 밖의 구동기에 물어야 하는데 실리지 않았거나 목록을
    못 내면 `Refused` 다 — 그 구동기의 모델일 수 있어 다른 것으로 넘기지 않는다."""
    if model in _BLANK or model in claude_run.SHORT_MODELS and model not in _CLAUDE.models().names:
        return ""
    if model in _CLAUDE.models().names:
        return CLAUDE
    for name in NAMES:
        if name == CLAUDE:
            continue
        if name not in loaded():
            raise Refused(f"모델 「{model}」 을 돌릴 구동기 「{LABELS[name]}」 가 실리지 않아 띄우지 않았다. 플러그인을 켜거나 다른 모델을 고른다")
        try:
            m = get(name).models()
        except Exception as e:  # noqa: BLE001
            raise Refused(f"구동기 「{LABELS[name]}」: 모델 목록을 못 물었다 — {e}") from e
        if model in m.names or model in m.refused:      # 지금 못 띄우는 제 모델도 그 구동기의 것이다. `fit` 이 까닭을 말한다
            return name
    return ""


def homeless(model, conn=None):
    """「둘 다」인데 이 모델의 구동기가 실리지 않았나 — 발사가 거절하게 값을 그대로 둘 것이다(`pick`). 설정 기본으로 바꾸면 다른 구동기로 뜬다."""
    if not by_model(conn):
        return False
    try:
        _home(model)
    except (DriverError, Refused):
        return True
    return False


def pick(conn=None, model=None, iid=None):
    """새 세션을 띄울 구동기 이름. 고른 것이 실려 있지 않으면 `Refused` — Claude 로 넘기지 않는다.
    `driver.on` 이 `both` 면 `model`(띄울 모델)이 정한다(머리말 「고르기」). `model` 은 이름이거나 이름을 내는 함수이고, 안 골랐으면 「-」다.
    안 주면 `choosing` 의 것, `iid` 가 다음에 뜰 모델 차례로 보고, 그것도 없으면 안 고른 것이다.
    하나만 켰으면 `model` 도 이슈도 안 본다.
    `driver.on` 이 claude 면 무엇이 실렸는지 묻지 않는다 — 깨진 구동기 플러그인이 Claude 발사를 막지 않는다.
    설정을 못 읽으면 실린 것이 claude 하나이고 못 실은 구동기도 없을 때만 claude 이고, 아니면 `Refused` 다.
    이 요청이 구동기를 못 박았으면(`require`) 다른 것은 `Refused` 다."""
    return _required(_choose(conn, model, iid))


def _choose(conn, model=None, iid=None):
    try:
        on, default = _settings(conn, "driver.on", "driver.default")
    except Exception as e:  # noqa: BLE001
        import plugin_registry
        if loaded() == (CLAUDE,) and not plugin_registry.driver_failures():
            return CLAUDE
        raise Refused(f"설정 「구동기」 를 못 읽어 띄우지 않았다 — {e}") from e
    if on == CLAUDE:
        return CLAUDE
    name = on
    if on == "both":
        name = _home(_asked(conn, model, iid)) or default       # 어느 모델인지 모르면 어느 구동기인지도 모른다
    if name not in loaded():
        raise Refused(f"구동기 「{LABELS[name]}」 가 실리지 않아 띄우지 않았다. 플러그인을 켜거나 설정 「구동기」 를 바꾼다")
    return name


def _asked(conn, model, iid):
    """`_asked_model` 인데 못 읽으면 `Refused` 다."""
    try:
        return _asked_model(conn, model, iid)
    except Refused:             # 모델을 내는 함수가 `fit` 의 거절을 그대로 올렸다. 못 읽은 것이 아니다
        raise
    except Exception as e:  # noqa: BLE001
        raise Refused(f"띄울 모델을 못 읽어 띄우지 않았다 — {e}") from e


def refusal(conn=None, iid=None, model=None):
    """지금 새 세션을 띄우면 `dispatch.run_claude` 가 낼 구동기의 거절 까닭, 띄울 수 있으면 빈 글 — 쉬는 세션을 멈추고 띄우는 길이
    멈추기 앞에서 묻는다(뒤에서 거절하면 세션만 잃는다). 이슈의 세션이면 `iid` 를 준다(`issue_refusal`). `model` 은 `pick` 과 같다."""
    try:
        name = pick(conn, model, iid)
        if name != CLAUDE:
            m = _models(name)           # 모델 목록을 못 물으면 여기서도 거절이다
            if m.refused or not m.default:      # 거절할 모델이 있을 때만 어느 모델로 뜨는지 본다
                fit(name, _asked(conn, model, iid), None)
            return issue_refusal(name, conn, iid)
    except (DriverError, Refused) as e:
        return str(e)
    return ""


def launches_claude(conn=None, iid=None, model=None):
    """자동 발사를 지금 하면 Claude 로 가나 — 계정 여유 브레이크(`launchgate`)와 폴더 신뢰(`repos.untrusted`)가 묻는다. 인자는 `pick` 과 같다. 설정
    `driver.on` 이 claude 면 무엇이 실렸는지 묻지 않고 참이다(`pick`). 고를 수 없으면(`pick` 이 거절 — API 로 정했는데 플러그인이
    없거나 깨졌다) 거짓이다 — 발사가 제 사유를 말하게 둔다."""
    try:
        return pick(conn, model, iid) == CLAUDE
    except (DriverError, Refused):
        return False


# ── 모델과 노력 목록 ──────────────
# 받는 값(`model_ok`·`effort_ok`)은 **실린** 구동기 어느 것의 목록에든 있으면 된다 — 옛 이슈의 저장값을 다시 저장할 수 있어야 한다.
# 보기 목록(`model_names`·`effort_names`)은 설정 「구동기」가 **켠** 것만 잇는다. 못 싣거나 목록을 못 내는 구동기는 뺀다 — 깨진 플러그인이
# 화면과 Claude 값 검사를 세우지 않는다(그 구동기의 값을 안 받을 뿐이다).

def _other_models():
    """claude 밖의 실린 구동기마다 (이름, `Models`)."""
    try:
        found = others()
    except DriverError as e:
        say(f"[driver] 구동기를 못 실어 그 모델 목록을 뺀다 — {e}")
        return []
    out = []
    for d in found:
        try:
            out.append((d.NAME, d.models()))
        except Exception as e:  # noqa: BLE001
            say(f"[driver] {_label(d)}: 모델 목록을 못 물어 뺀다 — {e!r}")
    return out


def _ok(field, value):
    if value in getattr(_CLAUDE.models(), field):       # Claude 의 값은 플러그인을 싣지 않고 답한다
        return True
    return any(value in getattr(m, field) for _name, m in _other_models())


def model_ok(value):
    """`refused` 의 이름도 받는다 — 저장값을 버리면 까닭을 말하는 대신 다른 모델로 뜬다."""
    return value in _CLAUDE.models().names or any(value in m.names or bool(value) and value in m.refused for _name, m in _other_models())


def model_usable(value):
    """지금 띄울 수 있는 모델인가 — `model_ok` 에서 `refused` 를 뺀 것이다. 고르는 칸이 저장값에 「지금 못 쓰는」을 다는 데 쓴다."""
    return value in _CLAUDE.models().names or any(value in m.names and value not in m.refused for _name, m in _other_models())


def effort_ok(value):
    return _ok("efforts", value)


def accepts(models, name):
    """그 모델이 받는 effort. `name` 이 비었으면 그 구동기의 것 전부다."""
    if not name or models.by_model is None:
        return tuple(models.efforts)
    return tuple(models.by_model.get(name, models.efforts))


def step_down(effort, allowed):
    """`allowed` 가 받는 effort — 받으면 그대로, 안 받으면 그 아래에서 받는 가장 높은 단계, 없으면 None. 그냥 빼면 모델 기본이
    고른 값이나 구현 상한보다 높을 수 있다."""
    if effort in allowed:
        return effort
    levels = claude_run.EFFORT_LEVELS
    if effort not in levels:
        return None
    return next((v for v in reversed(levels[:levels.index(effort)]) if v in allowed), None)


def _shown(conn):
    """고르는 칸에 낼 (구동기, `Models`) — 켠 것만, claude 가 앞."""
    claude = (CLAUDE, _CLAUDE.models())
    found = _other_models()
    if not found:
        return [claude]
    on = enabled(conn)
    return [x for x in (claude, *found) if x[0] in on]


def _listed(field, conn):
    values = tuple(dict.fromkeys(v for _name, m in _shown(conn) for v in getattr(m, field)))
    return values or tuple(getattr(_CLAUDE.models(), field))


def label(name):
    """화면에 보이는 모델 이름 — Claude 의 것은 첫 글자를 키우고, 다른 구동기의 것은 이름 그대로다."""
    return name.capitalize() if name in claude_run.SHORT_MODELS else name


def _rows_of(driver_name, models, names):
    return [Row(n, label(n), driver_name, accepts(models, n)) for n in names]


def catalog(use="session", conn=None):
    """고를 수 있는 모델의 줄. `session`(세션 발사)은 켠 구동기 모두, `short`(짧은 부름)와 `subagent` 는 haiku 가 든 Claude 만이고
    플러그인을 싣지 않는다."""
    if use not in USES:
        raise ValueError(f"모르는 쓰임: {use!r} — {list(USES)}")
    own = _CLAUDE.models()
    if use != "session":
        return tuple(_rows_of(CLAUDE, own, claude_run.SHORT_MODELS))
    rows = {}
    for name, m in _shown(conn):
        for row in _rows_of(name, m, m.names):
            rows.setdefault(row.name, row)
    return tuple(rows.values()) or tuple(_rows_of(CLAUDE, own, own.names))


_NEUTRAL = ("", "-", "inherit")     # 모델이 아닌 보기(정하지 않음, 기본 모델, 물려받기)


def _owners(conn):
    """모델 이름 → 구동기. Claude 밖의 구동기가 없으면 빈 것이다(설정도 안 읽는다)."""
    try:
        return {r.name: r.driver for r in catalog("session", conn)} if others() else {}
    except DriverError as e:
        say(f"[driver] {e} — 모델 보기에 구동기를 안 적는다")
        return {}


def model_driver(model, conn=None):
    """`model` 이 Claude 밖 구동기의 것이면 그 이름, 아니면 빈 글 — 아직 안 띄운 이슈의 「API」 표지가 묻는다."""
    name = _owners(conn).get(model, CLAUDE)
    return "" if name == CLAUDE else name


def group_owners(conn=None):
    """모델 칸을 구동기마다 묶을 때의 {모델 이름: 구동기} — 「둘 다」가 아니거나 Claude 밖의 구동기가 없으면 빈 것이다."""
    whose = _owners(conn)
    return whose if whose and by_model(conn) else {}


def other_model(conn=None):
    """「둘 다」 관제소에서 Claude 밖의 구동기 하나와 그 모델 하나 → `(LABELS 의 이름, 모델)`, 없으면 `("", "")` — 폴더 신뢰처럼 Claude 에만 있는 까닭으로
    못 띄우는 저장소가 다른 모델로는 뜨는지 화면이 묻는다."""
    return next(((LABELS[n], m) for m, n in group_owners(conn).items() if n != CLAUDE), ("", ""))


def option_groups(options, whose):
    """모델 칸의 보기 `[(값, 글)]` → `[(묶음 이름, [보기])]`, `whose` 는 `group_owners`. 두 구동기의 모델이 함께 설 때만 구동기마다
    묶는다(이름은 `LABELS`). 아니면 이름 없는 묶음 하나라 칸의 글자가 그대로다. 모델이 아닌 보기는 이름 없이 맨 앞, 어느 목록에도 없는
    값(지금 못 쓰는 저장값)은 이름 없이 맨 뒤에 선다."""
    options = list(options)
    mine = {n: [o for o in options if o[0] not in _NEUTRAL and whose.get(o[0]) == n] for n in NAMES}
    if sum(map(bool, mine.values())) < 2:
        return [("", options)]
    front = [o for o in options if o[0] in _NEUTRAL]
    back = [o for o in options if o[0] not in _NEUTRAL and o[0] not in whose]
    return [g for g in (("", front), *((LABELS[n], mine[n]) for n in NAMES), ("", back)) if g[1]]


def pick_data(conn=None):
    """화면 스크립트에 싣는 표. `pick` 은 모델을 안 고른 새 세션을 띄울 구동기(못 고르면 빈 글), `instead` 는 그 구동기가 안 받는 모델 대신 쓸
    것이다. `both` 면 줄마다 제 구동기로 떠 바꾸지 않는다.
    `off` 는 실렸지만 켜지 않은 구동기의 모델 이름 — 어느 목록에도 없는 이름(서버 `fit` 이 claude 에서 그대로 둔다)과 가른다.
    `conn` 이 없으면 하나를 열어 끝까지 쓴다 — 설정을 물을 때마다 따로 열지 않는다."""
    if conn is None:
        import tracker
        with contextlib.closing(tracker.connect()) as own:
            return pick_data(own)
    try:
        name = pick(conn, "-")
        instead = _claude_instead(_CLAUDE.models(), conn) if name == CLAUDE else get(name).models().default
    except Exception as e:  # noqa: BLE001 — 구동기가 깨져도 화면은 선다
        say(f"[driver] 띄울 구동기를 못 골라 화면에 대신 쓸 모델을 안 싣는다 — {e}")
        name, instead = "", ""
    rows = catalog("session", conn)
    listed = {r.name for r in rows}
    off = dict.fromkeys(n for m in (_CLAUDE.models(), *(m for _d, m in _other_models())) for n in m.names if n not in listed)
    return {"levels": list(claude_run.EFFORT_LEVELS), "off": list(off),
            "rows": [[r.name, r.label, r.driver, list(r.efforts)] for r in rows],
            "pick": name, "instead": instead, **({"both": True} if any(r.driver != CLAUDE for r in rows) and by_model(conn) else {}), "labels": dict(LABELS)}


def model_names(conn=None):
    """고르는 칸에 낼 모델 — 켠 구동기들의 목록을 겹침 없이 이은 것(claude 가 앞)."""
    return _listed("names", conn)


def effort_names(conn=None):
    return _listed("efforts", conn)


def _claude_instead(own, conn=None):
    """Claude 가 안 받는 다른 구동기의 모델 대신 쓸 것 — 설정 `launch.model` 이 Claude 의 것이면 그것, 아니면 Claude 의 기본."""
    try:
        value, = _settings(conn, "launch.model")
    except Exception:  # noqa: BLE001
        return own.default
    return value if value in own.names else own.default


def chosen(key, value, issue_id=None):
    """`value`(발사의 `model`·`effort`)가 사람이나 이슈가 고른 값인가 — 설정 기본 `launch.<key>` 와 같으면 아무도 안 고른
    값이다. 그 이슈의 판에 그 값을 정했으면 같아도 고른 것이다. 못 읽으면 고른 것으로 본다(바꿨다고 말하는 쪽)."""
    import tracker
    try:
        conn = tracker.connect()
        try:
            if value != _settings(conn, f"launch.{key}")[0]:
                return True
            row = tracker.get(conn, issue_id) if issue_id is not None else None
            return bool(row) and row.get(f"launch_{key}") == value
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return True


def _models(name):
    d = get(name)
    try:
        return d.models()
    except Exception as e:  # noqa: BLE001
        raise Refused(f"{_label(d)}: 모델 목록을 못 물었다 — {e}") from e


def fit(name, model, effort):
    """그 구동기가 받는 (model, effort). 모르는 모델은 기본 모델로, 그 모델이 안 받는 노력은 아래 단계로 낮추거나 None
    으로(`step_down`) — 부르는 쪽의 값은 Claude 의 목록에서 골라 온다. 목록을 못 묻거나, 그 구동기가 지금 못 띄운다는 모델이거나(`Models.refused`),
    기본 모델이 없으면(까닭은 `Models.why`) `Refused` 다. claude 는 **다른 구동기의 값**만 갈아 끼우고(API 로 정해 둔 이슈를
    Claude 로 띄운다 — `_claude_instead`), 아무 구동기의 것도 아닌 값은 그대로 둔다(검증은 `claude_run.build_argv`)."""
    if name == CLAUDE:
        own = _CLAUDE.models()
        if model and model not in own.names and model_ok(model):
            model = _claude_instead(own)
        if effort and effort not in accepts(own, model) and effort_ok(effort):
            effort = step_down(effort, accepts(own, model))
        return model, effort
    m = _models(name)
    if model not in m.names and model not in m.refused:
        model = m.default
    if why := m.refused.get(model, "") if model else m.why or "띄울 모델이 없다":       # `names` 에 있어도 지금은 못 띄울 수 있다
        if model in m.told and why not in _TOLD:
            _TOLD.append(why)
        raise Refused(f"구동기 「{LABELS[name]}」: {why}")
    return model, step_down(effort, accepts(m, model))


def full(conn=None, iid=None, model=None, spare=tuple, ahead=None):
    """지금 새 세션을 띄우면 자리가 없어 질 까닭(구동기의 `full`), 자리가 있으면 빈 글. 인자는 `pick` 과 같고, `spare()` 는 멈추고 새로 띄울 세션들의
    id8 이다(자리가 없을 때만 부른다). `ahead()` 는 먼저 줄 서서 자리만 나면 뜰 것의 수다(자리가 있을 때만 부른다). 자리를 안 세는 구동기와 어차피 거절할 발사(`refusal`)도 빈 글이다. 못 물어도 빈 글이다 — 띄우는 순간 구동기가 다시 센다."""
    try:
        name = pick(conn, model, iid)
        ask = None if name == CLAUDE else getattr(get(name), "full", None)
        if ask is None:
            return ""
        why = ask()
        n = 0 if why or ahead is None else ahead()
        if n:
            why = ask((), n)
        if why and (more := tuple(spare())):
            why = ask(more, n) if n else ask(more)
        return why if why and not refusal(conn, iid, model) else ""
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, Refused):
            say(f"[driver] 자리를 못 물었다 — {type(e).__name__}: {e}")
        return ""


def paused(conn=None, iid=None, model=None):
    """지금 거절할 까닭이 기다리면 풀리는 것이면(`Models.waits`) `PAUSE_HEAD` 로 시작하는 그 까닭, 아니면 빈 글. 인자는 `pick` 과 같다."""
    try:
        name = pick(conn, model, iid)
        m = Models((), (), "") if name == CLAUDE else _models(name)
        if not m.waits:
            return ""
        asked = _asked(conn, model, iid)
        if asked not in m.names and asked not in m.refused:         # `fit` 과 같다
            asked = m.default
        return f"{PAUSE_HEAD} — {m.refused.get(asked, '')}" if asked in m.waits and not issue_refusal(name, conn, iid) else ""
    except (DriverError, Refused):
        return ""


def told(why):
    """이 프로세스가 `fit` 에서 받은 거절의 까닭 `why` 를 구동기가 사람에게 이미 알렸나(`Models.told`)."""
    return any(x in (why or "") for x in _TOLD)


def is_full(why):
    """자리가 없어 못 띄웠다는 글인가(`full`). `start`·`resume` 의 `out` 은 앞에 다른 말이 붙는다."""
    return FULL_HEAD in (why or "")


def short_route(model, effort, conn=None):
    """짧은 부름(이슈 분류·요약)이 지금 갈 곳 → (구동기 이름, model, effort). 모델을 안 고른 세션과 같은 곳이고(`pick`), 못 고르면 `Refused` 다 —
    Claude 로 넘기지 않는다. Claude 로 가면 받은 값 그대로다: 짧은 부름은 `Models` 에 없는 haiku 도 받아 `fit` 을 거치면 바뀔 수 있다."""
    name = pick(conn, "-")
    if name == CLAUDE:
        return name, model, effort
    m = _models(name)
    if model not in m.names and not m.default and m.short:
        return name, m.short, step_down(effort, accepts(m, m.short))
    return name, *fit(name, model, effort)


def for_issue(iid):
    """세션 없이 그 이슈의 일로 부르는 `work` 의 `caller`."""
    return f"{_ISSUE_HEAD}{int(iid)}"


def issue_of(caller):
    """`for_issue` 가 지은 글의 이슈 번호, 세션의 sid 면 None."""
    n = caller[len(_ISSUE_HEAD):] if caller.startswith(_ISSUE_HEAD) else ""
    return int(n) if n.isdecimal() else None


def has_work(name):
    """그 구동기가 일꾼(`work`)을 낼 수 있나."""
    try:
        return getattr(get(name), "work", None) is not None
    except (DriverError, Refused):
        return False


def workers(conn=None):
    """일꾼에게 시킬 수 있는, 켠 구동기의 `Models`(Claude 밖의 것), 없으면 None. 다른 구동기가 안 실렸으면 설정을 안 읽는다."""
    return next((m for name, m in _other_models() if has_work(name) and name in enabled(conn)), None)


def work(name, role, prompt, *, cwd, model, effort, sec, caller="", base=None, files=""):
    """그 구동기의 일꾼에게 일 하나를 맡기고 끝날 때까지 기다린다 → `Worked`(머리말의 `work`). 던지지 않는다. 일꾼이 없는 구동기면 `rc` 가 3 이고,
    약속을 어긴 답(던짐, 모르는 `rc`, 마쳤다면서 빈 보고)은 1 이다."""
    try:
        fn = getattr(get(name), "work", None)
    except (DriverError, Refused) as e:
        return Worked(3, note=str(e))
    if fn is None:
        return Worked(3, note=f"구동기 「{LABELS[name]}」 에는 일꾼이 없다")
    try:
        got = Worked(*fn(role, prompt, cwd=cwd, model=model, effort=effort, sec=sec, caller=caller, base=base,
                         **({"files": files} if files else {})))
    except Exception as e:  # noqa: BLE001
        return Worked(1, note=f"구동기 「{LABELS[name]}」: 일꾼의 답을 못 받았다 — {type(e).__name__}: {e}")
    if got.rc not in (0, 1, 3, 4):
        return got._replace(rc=1, note=f"구동기 「{LABELS[name]}」 가 모르는 종료 코드를 냈다: {got.rc}")
    if got.rc == 0 and not (got.report or "").strip():
        return got._replace(rc=1, note=got.note or "일꾼의 답이 빈 글이다")
    return got


def unset_model(model, conn=None):
    """공장값 그대로라 아무도 안 고른 모델 `model` 대신 띄울 것 — 「둘 다」에서 `driver.default` 가 다른 구동기면 그 구동기의 기본 모델이다.
    공장값은 Claude 의 이름이라 그대로 쓰면 아무것도 안 고른 이슈가 `driver.default` 와 상관없이 Claude 로 뜬다. 그 구동기에 못 물으면
    「-」다(`pick` 이 거절한다)."""
    if model in _BLANK or model not in _CLAUDE.models().names or not by_model(conn):
        return model
    name, = _settings(conn, "driver.default")
    if name == CLAUDE:
        return model
    try:
        return fit(name, None, None)[0] or "-"
    except (DriverError, Refused):
        return "-"


def launch_settings(conn):
    """발사가 쓸 설정 `launch.*` — `defaults.load(conn, "launch")` 에서 공장값 그대로인 모델만 `unset_model` 로 바꾼 것이다. 고른 값은 그대로다."""
    import defaults
    out = defaults.load(conn, "launch")
    if by_model(conn):
        for key in ("launch.model", "launch.next_model", "launch.resume_model", "launch.spawn_model"):
            if defaults.resolve(conn, key).src == "factory":
                out[key] = unset_model(out[key], conn)
    return out


def launch_values(model, effort):
    """그 모델과 effort 로 지금 띄우면 실제로 쓸 (model, effort) — 기본값을 보여 주는 자리가 쓴다. 빈 값과 「-」(지정 안 함)은 구동기가 채우지 않으면 그대로고,
    구동기를 못 고르거나 못 물으면 받은 값 그대로다. 실린 것이 claude 하나면 설정을 읽지 않는다."""
    blank = ("", "-", None)
    try:
        if loaded() == (CLAUDE,):
            return model, effort
        m, e = fit(pick(model=model or "-"), None if model in blank else model, None if effort in blank else effort)
    except (DriverError, Refused):
        return model, effort
    return m or model, e or (effort if effort in blank else "")


def for_resume(sid):
    """끝난 세션을 이어 띄울 구동기 이름 — 주인(`owner`), 없으면 발사 원장. 원장이 가리키는 구동기가 실려 있지 않으면
    `Refused`, 주인을 못 물으면 `DriverError` 다. 원장(DB)을 못 읽으면 claude 로 본다."""
    d = owner(sid)
    if d is not None:
        return _required(d.NAME)
    name = _ledger(sid)
    return _required(get(name).NAME if name else CLAUDE)


def visible(conn):
    """설정 「구동기」 카드를 보이나 — 둘이 실렸거나, 하나여도 `driver.on` 이 공장값이 아니면(되돌릴 자리) 선다."""
    return len(loaded()) > 1 or _settings(conn, "driver.on") != [CLAUDE]
