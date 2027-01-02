"""설정 레지스트리 — **설정 가능한 기본값의 SOT 는 `SPECS` 하나**(이슈 #240 C).

발사 폼 기본값이 렌더(`issues._session_launch_card`)·파싱(`handle_session_launch`)
·승계(`_auto_launch`) 세 곳에 리터럴로 흩어져 있었고, 빠른등록은
`tracker.create` 시그니처 기본값만 썼다. `/settings` 에 설정할 값이 3개뿐이라
기본값을 바꾸려면 코드를 고쳐야 했다. 이제 화면(`settings_page`)은 이 표를
순회해 렌더·저장만 하고, 판정은 `coerce` 한 곳이다.

계약 세 줄:
- **행이 없으면 공장값이 오늘 동작과 바이트 동일**하다(발사 프롬프트·
  `run_claude` kwargs 불변) — `tests/test_defaults.py` 가 `inspect.signature(
  tracker.create)` 와 대조한다 — 예외 셋: `launch.acct_floor`(90, 스냅숏 없는 관제소에서는 오늘 동작과 같다)·`launch.limit_wake`·`launch.limit_wake_batch`(스냅숏이 없으면 아무것도 안 한다, 이슈 #20275)·`subagent.model_*` 여섯(모델을 안 적은 subagent 호출을 세션 모델 대신 사람이 고른 모델로 채운다, 결정 20339.2)·`resv.first_pick`(여유가 없을 때만 오늘과 다르다, 이슈 #20485 3-2)·`launch.pace`(자동 — 스냅숏이 없는 관제소에서는 늘 보통이라 오늘 동작과 같다, 이슈 #20511).
- **기존 키의 주인 판정은 안 건드린다** — merge.auto 는 merge_queue 가, cal 키
  (cal.overlay_personal)는 google 플러그인이 판정한다(판 G 가 그 칸을 플러그인 설정
  자리로 옮겼다. `cal.view` 는 판 3 에서 걷혔다 — 첫 보기 기억은 `plan.view`). 여기 `coerce` 는 그 판정과 **동치**여야 하고(raw ∈
  {"","0","1"} 전수), 어긋나면 같은 테스트가 잡는다. overlay 의 '명시 "0" 이어야
  꺼짐'(tracker.setting_get 주석)이 bool 판정을 키마다 갈라 둔 이유다.
- import 는 `tracker`·`claude_run`·`people` 까지(셋 다 `config` 와 `tracker` 만 끌어온다) —
  `issues`·`dispatch` 는 **금지**(순환·무게). `driver` 는 세션 모델 칸(`pick`)이 물을 때만 함수 안에서 싣는다.

Spec = (key, group, label, help, kind, options, default, validate)
- kind ∈ select · int · bool · text · secret(text 와 같은 검증이고, 화면은 값을 다시 보이지 않는다 —
  끝 4자만 보이고 빈 제출은 「그대로」다).
- scope ∈ team(기본) · person — 사람 칸은 `people.PERSON_KEYS` 와 같아야 한다.
- options: select·int 는 `(값, 라벨)` 튜플(int 는 값이 int). bool·text 는 (). 폭(`range`)이 있는 int 는 선택지가
  고르는 목록이 아니라 화면 숫자 칸의 제안(`<datalist>`)이다.
- default: 저장 문자열 그대로(int 도 int 로 둔다 — coerce 가 돌려주는 형).
- validate: text 는 정규식(전체 일치), bool 은 raw→bool 진리 함수, int 는 받는 폭 `range`(이슈 #20252 — 폭 안이면
  선택지 밖 수도 받는다. None 이면 선택지만 받는 옛 꼴이고 화면도 고르기 칸이다), `MADE_PICK` 인
  select 는 보기를 내는 함수. 그 밖엔 None.
- pick: 모델·effort 칸의 쓰임과 갈래(`PICKS`). `session.*` 이면 `options` 는 Claude 의 보기이고, 보이는 것은 켠 구동기의 목록
  (`options_of`)이며 받는 값은 실린 구동기 어느 것의 것이든이다(`driver.model_ok`). 나머지는 `options` 가 전부다. 답 초안의 두
  칸(`DRAFT_KEYS`)은 `short.*` 인데도 API 의 일꾼을 켰으면 그 목록을 잇는다 — `options` 가 앞에 그대로 선다.

API: `spec(key)` · `form_name(key)`(`.`→`_`) · `coerce(key, raw)`(순수) ·
`accepts(key, raw)`(저장 게이트) · `reject(key, raw)`(게이트가 거절한 까닭 한 줄) · `bounds(key)`(int 폭) · `get(conn, key)` · `load(conn, group=None)` ·
`factory(group=None)`. `load`/`factory` 는 **전체 키 이름**을 키로 하는 dict 다
(`d["launch.model"]`) — 그룹 접두를 벗기면 독자 쪽 grep 그물(모든 키에 독자가
있다)이 키 문자열을 못 찾는다.
"""
import contextlib
import json
import re
import sys
import traceback
from collections import namedtuple

import claude_run
import people
import tracker
import view

# `scope` — 「team」은 모두가 같은 값(`setting` 표), 「person」은 사람마다(`people.pref_*`; 개인 콘솔은 같은 `setting` 표).
# `team_ask` — 플러그인 칸이 팀에 걸 때 확인받는지(`True`·`False`, `None` 은 안 적음 = 확인받는다, 설계 7.3.1).
Spec = namedtuple("Spec", "key group label help kind options default validate scope team_ask pick",
                  defaults=("team", None, ""))
PICKS = tuple(f"{use}.{what}" for use in ("session", "short", "subagent") for what in ("model", "effort"))
# 보기가 등록한 PC 인 칸(이슈 #20676). 등록에서 빠진 값도 지우지 않는다 — 「없음」으로 읽으면 사본이 말없이 멎는다.
PC_PICK = "pc.copy"
# 보기를 함수가 내는 고르기 칸(이슈 #20731). `validate` 가 `() -> ((값, 라벨), …)` 이고 `options` 는 늘 앞에 서는 것이다. 목록에서 빠진 저장값도
# 지우지 않는다 — 공장값으로 읽으면 고르지 않은 것을 말없이 쓴다. 그 값을 못 쓰는 까닭은 읽는 쪽이 말한다.
MADE_PICK = "made"
_MADE_MAX = 200
_PC_NAME = re.compile(r"[a-z0-9][a-z0-9\-]{0,23}")     # `pcs.validate` 의 이름 꼴
# 이 관제소가 무엇을 받아 적을지 정하는 칸(`per_console`) — 팀의 「모두」가 개발용 관제소의 「시험 폴더만」을 덮으면 사람의 실제 파일 이름이 남는다
LOCAL_ONLY = frozenset(("app.files_scope", "meetings.me",
                        # 묻지 않고 정하기(이슈 #20794) — 팀이 잠그면 브레이크가 끄지 못하고, 팀 값이 끈 것을 되켠다
                        "settle.fork", "settle.outside", "settle.launch", "settle.screen", "settle.method", "settle.brake_pct",
                        # PC 에 붙기(이슈 #20898) — 팀 설정이 남의 관제소에서 터미널을 켜면 안 된다
                        "term.on", "term.domain", "term.keep_min", "term.idle_min"))
# 제 길로만 켜는 칸 — 설정 저장(`settings_page.handle_save`, 끄기만 받는다)과 공장값·팀 값의 길은 온 자리를 안 재므로 이것을 켜지 않는다. 그 길로 켤 수 있으면
# 도메인으로 연 화면에서 터미널을 켜거나, 닫아 둔 도메인을 도메인 쪽이 도로 여는 것이 된다(이슈 #20898, `termset_view.may_turn_on`)
OWN_DOOR = frozenset(("term.on", "term.domain"))

# 그룹 id → 화면 카드 제목. 순서가 곧 화면 순서.
GROUPS = (("desk", "데스크톱 창"),       # 고르면 바로 거는 카드(`settings_page._desk_card`, 이슈 #20433)
          ("ui", "화면·동작"),
          ("search", "검색 창에 싣기"),   # 독자는 `findlist.enabled`(이슈 #20485 6-1)
          ("view", "보기"),
          ("launch", "세션 발사 기본값"),
          ("driver", "구동기"),          # 구동기가 하나이고 공장값이면 카드를 감춘다(`driver.visible`, 이슈 #20632)
          ("chat", "대화"),             # 이슈 없이 여는 대화 `/talk`(이슈 #20544)
          ("voice", "음성"),            # 음성 메시지(이슈 #20346)
          ("secretary", "조수"),        # 낮 교체 둘 — 독자는 `secretary.swap_pass`(이슈 #20568 판 2)
          ("image", "첨부 그림"),        # 줄인 사본의 상한 — 독자는 `imgcap.cap`(이슈 #20568 판 3)
          ("subagent", "subagent 모델"),
          ("subctx", "subagent 맥락"),   # 키는 `subagent.*` 지만 카드는 모델(이슈 #20339)과 따로 선다(이슈 #20341)
          ("once", "요약·분류·판 짜기·재해석"),   # 한 번 부르고 끝나는 호출과 세션(이슈 #20644)
          ("pcpick", "무거운 실행 고르기"),   # 키는 `pc.*` — 등록 카드 「PC」(`sec-pc`)와 따로 선다(이슈 #20545)
          ("pcperf", "다른 PC 의 성능"),      # 키는 `pc.procs` — 성능 탭이 `/settings#sec-g-pcperf` 로 잇는다(이슈 #20559)
          ("pccopy", "사본 PC"),        # 관제소 자료의 사본을 둘 PC(이슈 #20676)
          ("term", "PC 에 붙기"),       # 터미널과 원격 데스크톱(이슈 #20898) — 독자는 `termdoor`
          ("issue", "이슈 등록 기본값"),
          ("steward", "이슈 정리"),
          ("said", "시킨 말 처리"),       # 독자는 `said.on`(이슈 #20836)
          ("settle", "묻지 않고 정하기"),
          ("dispose", "위임 처분"),
          ("tmpsweep", "임시 폴더 정리"),
          ("sweep", "세션 정리"),        # 독자는 `batch.sweep_finished`(이슈 #20818)
          ("secret", "비밀값"),          # 세션이 청한 값을 언제 지우나(이슈 #20726)
          ("rules", "규칙 화면"),
          ("update", "업데이트"),
          ("stagemap", "이슈 스카이라인"),
          ("mark", "화면 마킹"),
          ("ask", "팀원 요청"),     # 답 초안 세션 설정 셋(이슈 #20494 판 3)
          ("customer", "고객 기록"))     # 고객마다 한 화면 `/customers/<번호>`(이슈 #20796)
# 「달력·동기화」(cal) 그룹은 google 플러그인이 설정 자리로 낸다(판 G) — 핵심 그룹 뒤에 선다.

# ---- 발사 옵션 상수(이슈 #240 C2 로 issues.py 에서 이사 — issues 는 재수출) ----

# 발사 폼 model select — 값 목록(SESSION_MODELS)과 라벨은 한 자리에서 파생시킨다.
# 핸들러(issues.handle_session_launch)의 허용 목록 검증도 이 값 목록을 그대로
# 쓴다 — 둘을 따로 두면 select 옵션과 서버 검증이 갈릴 수 있다.
SESSION_MODEL_OPTIONS = (("opus", "opus(기본)"), ("-", "기본 모델"),
                         ("sonnet", "sonnet"), ("fable", "fable"))
SESSION_MODELS = tuple(v for v, _label in SESSION_MODEL_OPTIONS)
# 값 목록의 SOT 는 claude_run.MODELS(CLI 계약) — SESSION_PERM_MODES 와 같은
# 방식으로 묶는다. 라벨·순서는 여기 그대로 두되(첫 항목이 select 기본),
# **집합이 갈리면 부팅에서 터진다**: 갈리면 select 에 뜨는 값이 ssh 경계
# 검증에서 거절돼 "고를 수는 있는데 발사가 안 되는 모델" 이 생긴다.
# `assert` 가 아니라 `raise` 다 — `python -O` 면 assert 는 통째로 사라지고
# 부팅 게이트가 조용히 없어진다(독립 리뷰 Minor). 오늘 상주 콘솔은 -O 가
# 아니지만, 게이트의 유효성을 실행 플래그에 맡길 이유가 없다.
if set(SESSION_MODELS) - {"-"} != set(claude_run.MODELS):
    raise RuntimeError(
        "모델 목록이 갈렸다 — defaults.SESSION_MODEL_OPTIONS "
        f"{sorted(set(SESSION_MODELS) - {'-'})} vs claude_run.MODELS "
        f"{sorted(claude_run.MODELS)}")

# effort select(이슈 #45) — 허용 값의 SOT 는 claude_run.EFFORT_LEVELS(CLI 계약)다.
# 여기선 라벨만 붙인다(SESSION_MODELS 와 같은 논거). '-' = 지정 안 함(기본).
SESSION_EFFORT_OPTIONS = (("-", "effort 기본"),) + tuple(
    (v, f"effort {v}") for v in claude_run.EFFORT_LEVELS)
SESSION_EFFORTS = tuple(v for v, _label in SESSION_EFFORT_OPTIONS)

# 회차 성격 갈래 칸(이슈 #20336) — 이어 회차·재개 회차의 모델·effort. 「물려받기」는 이 칸을 안 쓴다는 값이다 —
# 모델 `-`·effort `-` 는 이미 「CLI 기본으로 띄운다」는 뜻이라 그 자리를 대신할 수 없다. 목록은 위 둘에서 파생한다.
INHERIT = "inherit"
ROUND_MODEL_OPTIONS = ((INHERIT, "물려받기"),) + SESSION_MODEL_OPTIONS
ROUND_EFFORT_OPTIONS = ((INHERIT, "물려받기"),) + SESSION_EFFORT_OPTIONS

# 새 대화의 모델·effort(이슈 #20544) — 빈 값은 「세션 발사 기본값」(`launch.*`)을 그대로 쓴다. 「-」(CLI 기본)는 두지 않는다:
# 새 대화 칸에서 고른 값은 이슈 행의 판에 정한 값(`launch_model`·`launch_effort`)에 남는데 그 칸이 「-」를 안 받는다.
CHAT_SAME = ("", "세션 발사 기본값과 같게")
CHAT_MODEL_OPTIONS = (CHAT_SAME,) + tuple((v, v) for v in claude_run.MODELS)
CHAT_EFFORT_OPTIONS = (CHAT_SAME,) + tuple((v, v) for v in claude_run.EFFORT_LEVELS)

# 짧은 부름과 subagent 의 보기(이슈 #20644) — 이름의 정본은 `claude_run.SHORT_MODELS` 다. 한 번 도는 세션(판 짜기·재해석)은
# 세션 목록을 쓰되 「-」(CLI 기본)를 두지 않는다.
SHORT_MODEL_OPTIONS = tuple((v, v) for v in claude_run.SHORT_MODELS)
SHORT_EFFORT_OPTIONS = tuple((v, v) for v in claude_run.EFFORT_LEVELS)
ONCE_MODEL_OPTIONS = tuple((v, v) for v in claude_run.MODELS)

# fable 을 고를 수 있는 칸의 설명 끝에 붙는다 — 고르는 자리에서 값을 알게 한다(단가의 정본은 `usageprice.PRICES`).
FABLE_COST = "fable 은 입력과 출력이 opus 의 두 배, sonnet 의 네 배 단가다"

# 권한 모드 select(이슈 #197) — 허용 값의 SOT 는 claude_run.PERM_MODES(CLI 계약).
# '-' = 지정 안 함. plan 은 "이 이슈는 설계까지만" 의 표기이자 강제다 — 세션이
# 계획서를 내고 승인 대기(blocked)에서 멈추고, 그 blocked 가 기존 알림 경로를
# 탄다. skip_perms 체크와는 상호 배타(핸들러가 plan 을 우선해 체크를 끈다).
SESSION_PERM_OPTIONS = (("-", "권한 모드 기본"),
                        ("plan", "plan — 설계까지만(계획 승인 대기에서 멈춤)"))
SESSION_PERM_MODES = tuple(v for v, _label in SESSION_PERM_OPTIONS)
assert set(SESSION_PERM_MODES) - {"-"} == set(claude_run.PERM_MODES)

# 발사 방향 select(이슈 #660, 다섯으로 #20611) — 이 이슈를 맡을 세션이 **어디까지 하고 멈추나**. 적게 나가는 것부터 늘어놓는다.
# perm_mode 와는 다른 축이다: perm_mode 는 도구 제약(plan 이면 편집이 막힌다), 이쪽은 의도다. 어느 회차가 어느 방향으로 뜨나는
# `launchmode` 가 정한다. 'do' 발사문은 방향이 없던 때의 글과 바이트까지 같다(전문 등가 시험).
SESSION_MODE_OPTIONS = (
    ("probe", "조사만 — 코드는 안 고친다"),
    ("design", "설계까지 — 방법만 내고 멈춘다"),
    ("approve", "설계 확인 — 승인하면 끝까지"),
    ("review", "머지 전 확인 — 만들고 멈춘다"),
    ("do", "처리 — 묻지 않고 끝까지"))
SESSION_MODES = tuple(v for v, _label in SESSION_MODE_OPTIONS)
# 옵션 줄에 적는 짧은 이름. 「처리」는 멈추지 않는 방향이라 적지 않는다. `web/launch.js` 의 `MODE` 가 같은 표다.
SESSION_MODE_WORD = {v: label.split(" — ")[0] for v, label in SESSION_MODE_OPTIONS if v != "do"}
# 고른 방향 아래에 보이는 두 줄 — (어디서 멈추나, 바깥에 나가는 것)
SESSION_MODE_HELP = {
    "probe": ("알아낸 것을 보고하고 멈춘다. 이슈는 열어 둔다", "없음"),
    "design": ("방법을 적어 내고 멈춘다. 만드는 세션은 내가 따로 띄운다", "없음"),
    "approve": ("만들기 전에 방법을 결정 카드로 묻는다",
                "승인하면 만들어서 원래 코드에 합친다(머지). push 와 배포는 저장소 설정을 따른다"),
    "review": ("만들고 시험한 뒤 결과를 보여 주고 결정 카드로 묻는다",
               "승인 전에는 없음. 승인하면 원래 코드에 합친다(머지). push 와 배포는 저장소 설정을 따른다"),
    "do": ("멈추지 않는다. 막히는 갈림길만 묻는다",
           "원래 코드에 합친다(머지). push 와 배포는 저장소 설정을 따른다"),
}
# 자동 발사의 방향 칸 둘 — 「위 방향과 같게」는 이 칸을 안 쓴다는 값이다
MODE_SAME = "same"
AUTO_MODE_OPTIONS = ((MODE_SAME, "위 방향과 같게"),) + SESSION_MODE_OPTIONS

# 컨텍스트 상한 옵션(기본 70 — 이슈 #30 추가요건). 발사 폼 select 의 보기다. 25 는
# 2026-09-15 설정 기본을 30→25 로 내리며 추가했다(10% 단위의 유일한 예외).
# **받는 값은 보기가 아니라 폭(`CTX_RANGE`)이다**(이슈 #20252 — 설정 화면에서 수를 직접 적는다). 폭 밖은
# 저장해도 공장값 70 으로 떨어진다(parse_ctx).
CTX_CHOICES = (25, 30, 40, 50, 60, 70, 80, 90)
CTX_RANGE = range(10, 91)
CTX_DEFAULT = 70
# 상한 % 의 눈금 — 관제소가 띄우는 세션의 맥락 창(100만 토큰)이다. 세션이 끊을 선은 이 창의 % 를 토큰으로 바꾼 값이다(이슈 #20692).
CTX_WINDOW = 1_000_000

LEVEL_CAP_MAX = 50        # 동시 상한 여섯 칸(기준값 둘, 단계마다의 수 넷)이 받는 끝 — 까닭은 아래 `LEVEL_CAP_RANGE`

# 바로 띄우기 동시 상한 선택지(이슈 #768) — `issue-new --now` 로 뜬 산 세션 수의 상한.
# 기본 2 는 #703 큐 상한과 같은 크기다(부하일 머지 게이트 실패는 경합이었다).
SPAWN_CAP_CHOICES = (1, 2, 3, 4)
SPAWN_CAP_RANGE = range(1, LEVEL_CAP_MAX + 1)

# 승인 대기열 동시 상한(이슈 #914 spec 4.3) — 0 은 자동 발사 끔. 판 밖 발사의
# `launch.spawn_cap` 과 따로 센다(합쳐 최대 5+4 가 아니라 기본 3+2).
QUEUE_CAP_CHOICES = (0, 1, 2, 3, 4, 5)
QUEUE_CAP_RANGE = range(0, LEVEL_CAP_MAX + 1)

# 처리량 단계마다 사람이 정하는 동시 수(이슈 #20610) — 낮음·높음 × 자동 발사·바로 띄우기 넷이 같은 폭을 쓴다. 0 은 안 정함(기준에 맞춘 셈).
# 끝은 잘못 적은 수를 막는 막이다(설정으로 빼지 않는다) — PC 를 늘리는 사람이 직접 정하게 넉넉히 둔다(결정 20610.1). 근거는
# `specs/2026-12-18-pace-throttle-design.md` 9절. 두 기준값의 끝도 이 수다 — 보통이 10 에서 막히면 단계 사이가 벌어지기만 한다.
LEVEL_CAP_RANGE = range(0, LEVEL_CAP_MAX + 1)
LEVEL_CAP_OPTIONS = ((0, "0 (안 정함)"),) + tuple((n, f"{n}개") for n in (1, 2, 3, 4, 6, 8, 10, 15, 20))

# 계정 여유 기준(이슈 #20259 설계 4.2) — 활성 계정 주간 사용 %. 0 은 브레이크 끔. 독자는 `launchgate.acct_block`.
ACCT_FLOOR_CHOICES = (0, 80, 85, 90, 95, 100)
ACCT_FLOOR_RANGE = range(0, 101)

# 관리인 하루 상한(이슈 #914 spec 5.2) — 승인·닫기·병합·선행 합계.
STEWARD_CAP_CHOICES = (10, 20, 30, 40, 50, 60)
STEWARD_CAP_RANGE = range(1, 201)

# 위임 처분 하루 상한(이슈 #1963) — 관제소 전체와 발견처 이슈당. 이슈 정리자 상한(30)보다 낮게 시작한다
# (11-01 이후 판 밖 등록 결정 157건/19일 ≈ 하루 8건).
DISPOSE_DAILY_CAP_CHOICES = (5, 10, 15, 20, 30)
DISPOSE_ISSUE_CAP_CHOICES = (2, 3, 4, 6, 8)
DISPOSE_DAILY_CAP_RANGE = range(1, 101)
DISPOSE_ISSUE_CAP_RANGE = range(1, 31)
# 위임 처분 표본 대조의 주 1회 표본 수 — 0 이면 묻지 않는다(`disposition.run_sample`).
DISPOSE_SAMPLE_K_CHOICES = (0, 2, 3, 5)
DISPOSE_SAMPLE_K_RANGE = range(0, 21)
# 공유 화면의 줄 수(이슈 #20652) — 폰 한 화면에 결정과 「새로 시작」까지 서는 폭이다.
SHARE_RECENT_RANGE = range(3, 9)
TODO_FOLD_RANGE = range(0, 366)     # 리포트 할 일을 접는 날수(이슈 #20787)
SHARE_OFTEN_RANGE = range(0, 4)
# 고객 기록(이슈 #20796). 메일의 날 수는 한 번에 받는 상한(`customer_log.MAIL_LIMIT`)이 따로 막는다
CUSTOMER_RUN_RANGE = range(0, 51)
CUSTOMER_ROWS_RANGE = range(5, 201)
CUSTOMER_MAIL_DAYS_RANGE = range(7, 366)
CUSTOMER_REPLY_DAYS_RANGE = range(0, 91)
TALK_PAIR_SHORT_RANGE = range(0, 401)    # 답으로 보지 않을 짧은 글(이슈 #20883) — 끝은 답으로 대신 고르는 글의 길이(`talkpair.BIG`)다
TALK_SYNC_MB_RANGE = range(0, 201)       # 첨부를 미리 올리는 크기(이슈 #20783) — 끝은 첨부 하나의 상한(`issue_file.MAX_FILE_BYTES`)이다
# 규칙 화면(이슈 #20293)의 재기 기준 셋 — 규칙 파일 글자 상한, 상한 가까움 %, 메모리 목차 목표 %. 독자는 `rules.limits`.
RULES_LIMIT_CHOICES = (8000, 10000, 12000, 15000)
RULES_LIMIT_RANGE = range(1000, 100001)
RULES_NEAR_CHOICES = (80, 90, 95)
RULES_NEAR_RANGE = range(50, 101)
RULES_MEMIDX_CHOICES = (50, 70, 90)
RULES_MEMIDX_RANGE = range(10, 101)
# 새 버전 확인 간격(이슈 #20310, 설계서 #20253 판 4 6절) — 분. 아래 끝 10분은 공개 저장소를 두드리지 않는 바닥이라
# 코드 상수(`updateinfo.CHECK_FLOOR_MIN`·`CHECK_CEIL_MIN`)와 같아야 한다(`tests/test_updateinfo.py` 가 잰다).
UPDATE_EVERY_CHOICES = (15, 30, 60, 360)
UPDATE_EVERY_RANGE = range(10, 1441)
UPDATE_AUTO_HOURS_CHOICES = (1, 2, 3, 6)   # 저절로 깔기 시간대의 길이(이슈 #20877) — 위 끝이 하루보다 짧아야 이웃한 두 시간대가 안 겹친다
UPDATE_AUTO_HOURS_RANGE = range(1, 13)
# 바쁜 PC 로 볼 부하(이슈 #20545) — 코어당 %. 0 은 끔. 위 끝은 과부하 문턱(`pcs.LOAD15_PER_CORE_MAX` 1.5)이다 — 그 위는 어차피 안 받는다.
PC_BUSY_LOAD_CHOICES = (0, 20, 30, 50, 75, 100)
PC_BUSY_LOAD_RANGE = range(0, 151)
LINE_HOT_WAIT_CHOICES = (0, 5, 10, 20, 30, 60)  # 과부하인 이 머신 대신 다른 PC 를 기다리는 분(이슈 #20701) — 0 은 바로
LINE_HOT_WAIT_RANGE = range(0, 61)
LINE_BUNDLE_CHOICES = (1, 2, 3, 4)   # 한 게이트로 묶는 머지 수(이슈 #20701 판 3) — 1 은 안 묶기
LINE_BUNDLE_RANGE = range(1, 5)
# 저절로 보내기까지의 분(이슈 #20442). 1분 밑은 안 된다 — 메모 상자의 「쓰는 중」 신호가 20초마다라, 그보다 짧으면 쓰는 사이에 간다.
MARK_QUIET_RANGE = range(1, 61)
# 임시 폴더 정리(이슈 #20354) — 지우는 나이와 급한 기준. 아래 끝이 1 인 까닭은 0 이면 방금 만든 것도 지워서다.
TMP_PYTEST_HOURS_RANGE = range(1, 169)
TMP_DAYS_RANGE = range(1, 31)
SWEEP_WAIT_HOURS_RANGE = range(1, 73)   # 배경 명령을 기다려 주는 시간 — 무거운 시험의 줄과 실행은 길어야 3시간 남짓이다(2026-12-29 실측)
TMP_PRESSURE_PCT_RANGE = range(50, 100)
SKY_BASE_DAYS_RANGE = range(1, 91)      # 이슈 스카이라인 기준 기간(일) — 하루부터 석 달
SKY_BASE_PCT_RANGE = range(50, 100)     # 기준 백분위 — 50 밑은 절반이 넘음이라 기준이 아니다
SKY_WINDOW_H_RANGE = range(1, 169)      # 다시 보기 창(시간) — 한 시간부터 이레
SKY_REPLAY_S_RANGE = range(5, 601)      # 다시 보기 길이(초) — 5초 밑은 눈이 못 따라가고 10분 넘으면 보다 만다
SKY_AGE_STEP_RANGE = range(1, 1441)     # 나이 계단(분) — 1분부터 하루
SKY_WALL_NOW_RANGE = range(10, 3601)    # 전광판 지금 시간(초)
SKY_WALL_REPLAY_RANGE = range(10, 601)  # 전광판 다시 보기 길이(초)
# subagent 맥락 브레이크(이슈 #20341) — 토큰 수. 받는 값은 이 보기뿐이라 int(숫자 칸, 폭)가 아니라 select 다 — 훅은 계약 표
# 밖 값을 공장값으로 접으므로 폭 안의 아무 수나 받으면 화면 값과 훅 동작이 소리 없이 갈린다. 0 은 끔. 저장값은 글자이고
# `subbrake.payload` 가 int 로 바꿔 낸다.
# 독자는 `subbrake.export` 가 쓰는 `subagent-brake.json` 을 읽는 claude-home `hooks/context-budget-guard.py` 다 —
# 그 훅의 공장값 상수가 아래 공장값과 같아야 한다.
SUBAGENT_CUT_CHOICES = (0, 150000, 200000, 250000, 300000, 400000)
SUBAGENT_STEP_CHOICES = (50000, 100000, 150000, 200000)
# 조수 낮 교체(이슈 #20568 판 2) — 맥락 문턱은 토큰 수다. 받는 값이 이 보기뿐이라 위 subagent 선과 같이 select(글자 값)이고 0 은 끔이다.
# 조용한 시간은 45분까지만 받는다 — 쉬는 조수는 60분이면 데몬이 끄고, 배치 tick 이 10분이라 50분이면 보는 때를 놓칠 수 있다.
SECRETARY_SWAP_CHOICES = (0, 80000, 100000, 120000, 150000, 200000)
SECRETARY_IDLE_RANGE = range(10, 46)
# 위 `*_CHOICES` 는 화면 숫자 칸의 제안이고, 받는 값은 `*_RANGE` 다(이슈 #20252 — 사람이 수를 직접 적는다).

# subagent 모델·effort(이슈 #20339) — 플러그인 훅 `claude-plugin/hooks/subagent-model.py` 가 모델이나 effort 를 안 적은 Agent 호출에
# 그 칸을 채우는 값. 「채우지 않음」(`inherit`)은 그 칸을 채우지 않는다 — 모델은 정의의 `model:`, 없으면 전역 `CLAUDE_CODE_SUBAGENT_MODEL`,
# 없으면 세션 모델이 정하고, effort 는 정의의 `effort:`, 없으면 세션 값이 정한다. 값 목록은 훅의 `CHOICES`·`EFFORTS` 와 같아야
# 한다(`tests/test_subagent_model_hook.py`).
SUBAGENT_MODEL_OPTIONS = SHORT_MODEL_OPTIONS + ((INHERIT, "채우지 않음"),)
SUBAGENT_EFFORT_OPTIONS = ((INHERIT, "채우지 않음"),) + SHORT_EFFORT_OPTIONS

DRIVER_ROLE_OPTIONS = (("", "기본값 따름"), ("claude", "Claude"), ("api", "API"))

def ctx_tokens(pct):
    """컨텍스트 상한 % → 끊을 선(토큰). 발사가 세션 env 에 싣고(`dispatch._launch_now`), 기본값은 `subbrake.export` 가 파일로 낸다."""
    return int(pct) * CTX_WINDOW // 100


def parse_ctx(raw, default=CTX_DEFAULT):
    """폼·API 의 ctx_max → 허용 폭(`CTX_RANGE`) 안 정수. 밖이면 `default` — 발사가 값 검증
    때문에 막히면 안 된다(model 폴백과 같은 계약). `default` 는 설정된 기본
    (`launch.ctx_max`)을 넘기는 자리 — 안 넘기면 공장값 70."""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return default
    return v if v in CTX_RANGE else default


def _is_one(raw):
    return raw == "1"


def _labeled(values, labels):
    return tuple((v, labels.get(v, v)) for v in values)


SPECS = (
    # ---- 화면·동작 ---- (`cal.view` 「달력 기본 뷰」는 판 3 에서 걷혔다 — 첫 보기 기억은 `plan.view`)
    Spec("merge.auto", "ui", "머지 큐 자동 실행",
         "끄면 등록이 waiting 으로 서고 사람이 /merge 에서 승인한다",
         "bool", (), "1", _is_one),
    # 도메인으로 열기(이슈 #2294 판 F) — 켜는 스위치·주인(`relay.enabled`·`relay.owner_login`) 둘뿐이고 일반 설정 폼 한 번에 켜지면 안 돼서 여기 없다.
    # 알림·데스크톱 링크가 여는 주소는 이 스위치가 정한다(주소를 고르는 설정 칸은 이슈 #20219 로 걷혔다).
    # 독자는 `sessionlist.cost_view`(이슈 #20209). 펼친 요약은 이 값과 상관없이 금액과 토큰을 둘 다 적는다
    Spec("sessions.cost_view", "ui", "세션 비용 칸",
         "세션 목록과 이슈 줄의 비용 칸에 사용 금액(달러)을 보일지 토큰 사용량(2.2M 꼴)을 보일지. 회차가 여럿인 이슈는 전 회차 합이다",
         "select", (("usd", "사용 금액(달러)"), ("tokens", "토큰 사용량")), "usd", None, "person"),
    # 독자는 `usage_page`(이슈 #20436) — 주소에 `days` 가 없을 때의 첫 기간
    Spec("usage.period", "ui", "사용량 화면 첫 기간",
         "토큰 사용량 화면을 열 때 먼저 보일 기간. 화면 위 단추로 그때그때 바꿀 수 있다",
         "select", (("7", "최근 7일"), ("14", "최근 14일"), ("30", "최근 30일")), "7", None, "person"),
    # 독자는 `usageshare.is_on`(이슈 #20436 판 4) — 켜면 배치 「토큰 사용량 팀에 보내기」가 날짜마다 접은 합계를 팀 서버에 올리고
    # `/usage` 의 팀 탭이 팀 합계를 받는다. 콘솔 설정이다 — 보내는 배치에는 누른 사람이 없고 개인 콘솔은 한 사람 것이다
    Spec("usage.team_share", "ui", "사용량 팀에 보내기",
         "켜면 하루 세 번, 날짜마다 접은 합계(날짜·모델·주 세션인지 하위인지·팀 저장소·팀 이슈 번호·계정 구별값·토큰과 환산 금액·"
         "요청 수·못 센 회차 수)를 팀 서버에 올리고 사용량 화면의 팀 탭이 열린다. 제목·대화 글·발사문·파일 경로·개인 이슈 번호·"
         "시각·계정 메일은 올리지 않는다. 끄면 그날부터 안 올라가고, 올린 것은 팀 탭에서 지운다",
         "select", (("off", "보내지 않음"), ("send", "합계를 보냄")), "off", None),
    # 독자는 `flow_view.title_lines` — 목록 뿌리의 CSS 변수(`--row-title-lines`)로 싣는다. 좁은 꼴(목록 900px 밑)만 읽고 데스크톱 꼴은
    # 늘 한 줄이다. 꼬리 줄 수 2 는 CSS 상수(이슈 #20284 판단 25)
    Spec("issues.row_title_lines", "ui", "이슈 목록 제목 줄 수",
         "폰과 좁은 창에서 이슈 제목을 몇 줄까지 보일지. 두 줄이면 한 화면에 드는 행이 8개에서 6개로 준다",
         "select", (("1", "한 줄"), ("2", "두 줄")), "1", None, "person"),
    # 데스크톱 창을 여는 꼴(이슈 #20433) — 독자는 `desk.warm_window`(→ `ui.set_desk_window` 캐시 → `desk.render_shell` 의 꼴). 두 값 모두 셸이 서고 꼴만 갈린다 — `tabs` 는 탭 줄이 있는 셸, `single` 은 칸 하나 셸.
    # 쿠키나 `localStorage` 에 두지 않는다 — 주소마다 따로 살아 말없이 꺼져 있던 것이 옛 켬끔을 걷은 까닭이다(#20219)
    Spec("desk.window", "desk", "창을 여는 꼴",
         "데스크톱의 앱 창과 브라우저 탭에 관제소 탭 줄을 세울지. 「한 화면씩」이면 나란히 보기가 없다. "
         "폰은 늘 한 화면씩이다",
         "select", (("tabs", "여러 화면을 탭으로 (MDI)"), ("single", "한 화면씩 (SDI)")), "tabs", None),
    # 이슈 목록에서 이슈를 여는 꼴(이슈 #20445 판 1) — 독자는 `flow_view.open_in`(→ 목록 뿌리 `data-open-in` → `web/issuewin.js`).
    # 공장값 `pane` 은 시안(4회차)이 권하고 사람이 결정 20445.4 에서 확정했다. 「한 화면씩」과 셸 없는 화면에서만 걸린다
    Spec("issues.open_in", "ui", "이슈 목록에서 열기",
         "목록 행을 두 번 누르거나 Enter 로 열 때. 「이슈 창」은 목록 오른쪽에 얹고, 「따로 창」은 브라우저 창 하나를 다시 쓴다. "
         "둘 다 j·k 로 다음 이슈로 넘긴다. 「탭으로」 창에서는 지금처럼 탭으로 연다",
         "select", (("pane", "이슈 창"), ("window", "따로 창"), ("page", "화면째 (지금)")), "pane", None, "person"),
    # 이슈 둘레의 들머리(이슈 #20806) — 독자는 `issues._around_entry`(→ `issuegraph.worth`). 값은 언급 뺀 이웃의 문턱이다
    Spec("around.entry_min", "ui", "이슈에 「그림으로 보기」를 세울 때",
         "이슈의 관계 칸에 설 「그림으로 보기」는 그 이슈가 어디서 나왔고 무엇이 남았는지 그림으로 연다. 부모, 요건, 선행처럼 "
         "이어진 이슈를 세고 글에서 부르기만 한 이슈는 세지 않는다",
         "select", (("0", "늘"), ("1", "이어진 이슈가 하나라도 있으면"), ("3", "셋 이상이거나 남은 일이 있으면"),
                    ("6", "여섯 이상이거나 남은 일이 있으면")), "3", None, "person"),
    # 「최근 2주」의 큰 갈래 문턱(이슈 #20806) — 독자는 `river_page.reply`. 두 주의 길이, 이름 일곱, 1,000개 상한은 코드 상수다
    Spec("river.big_min", "ui", "최근 2주에서 이름을 붙일 갈래의 크기",
         "「최근 2주」는 두 주 동안 난 이슈를 물줄기로 보는 화면이다. 한 이슈에서 이만큼 이상 갈라져 나온 갈래에 큰 것부터 일곱까지 짙은 띠와 "
         "이름을 단다. 그만한 갈래가 하나도 없는 두 주에는 다섯 개 이상 가운데 큰 셋에 단다",
         "select", (("5", "5개 이상"), ("8", "8개 이상"), ("12", "12개 이상"), ("20", "20개 이상")), "12", None, "person"),
    # 「전체 지도」에서 이름이 서는 곳의 크기(이슈 #20806) — 독자는 `issuemap_job.run_layout`. 지도는 콘솔에 하나를 저장해 두므로 사람 칸이 아니다
    Spec("map.place_min", "ui", "전체 지도에서 이름을 붙일 곳의 크기",
         "「전체 지도」는 모든 이슈를 점으로 놓고 이어진 것끼리 「곳」으로 모아 보는 화면이다. 곳에 든 이슈가 이만큼 이상이면 이름을 붙이고, "
         "그보다 작은 곳은 이름 없는 흐린 덩이로 선다. 바꾼 값은 다음 「전체 지도 자리 셈」(배치)부터 먹는다",
         "select", (("8", "8개 이상"), ("12", "12개 이상"), ("20", "20개 이상")), "12", None),
    # 이슈 목록 짜임(이슈 #20762) — 독자는 `flow_view.layout_of`(→ `render_list(layout=)` → `group_view.draw`). 옛 짜임의 값(`state`·`under`·`pins`)은 공장값으로 읽는다
    Spec("issues.layout", "ui", "이슈 목록 짜임",
         "이슈 목록 작업 탭의 묶음을 어떻게 늘어놓을지. 「세 열」은 지금, 다음, 끝남을 나란히 세우고, 폰처럼 좁은 화면에서는 탭 셋이 된다. "
         "「시간 순 한 줄」은 끝난 이슈가 위에, 앞으로 할 이슈가 아래에 선다",
         "select", (("list", "위에서 아래로"), ("cols", "세 열"), ("time", "시간 순 한 줄")), "list", None, "person"),
    # 세션이 도는 PC(이슈 #20908) — 독자는 `pcmark.where`(→ 대화의 `talkview`, 이슈 목록의 `group_view`). 다른 PC 를 하나도 등록하지 않았으면 셋 다 안 보인다
    Spec("pc.talk", "ui", "대화에 세션이 도는 PC",
         "대화 바닥의 모델 이름 앞과 폰 머리의 이슈 번호 뒤에 그 세션이 도는 PC 의 이름을 보일지. 등록한 PC 가 관제소 PC 하나뿐이면 보이지 않는다",
         "select", (("always", "늘 보인다"), ("far", "다른 PC 일 때만")), "always", None, "person"),
    Spec("pc.list", "ui", "이슈 목록에 세션이 도는 PC",
         "이슈 목록의 「처리 중」에서 세션이 도는 PC 의 이름을 어디에 보일지. 머리 한 줄은 「모두 tower」나 「tower 3 · lg 1」처럼 PC 마다 몇 건인지 말한다",
         "select", (("head", "머리 한 줄과 다른 PC 의 줄에"), ("all", "줄마다 늘"), ("far", "다른 PC 의 줄에만")), "head", None, "person"),
    Spec("pc.sent", "ui", "다른 PC 에 보낸 시험",
         "세션이 시험을 다른 PC 에 보내 둔 동안 대화와 이슈 목록에 「lg 에서 시험 도는 중」을 함께 보일지",
         "select", (("1", "보인다"), ("0", "보이지 않는다")), "1", None, "person"),
    # 막힌 이슈 한 장(이슈 #20795) — 독자는 `tick.check_quiet_release`(아침 알림)와 `stucksheet.sheet`(화면)
    Spec("stuck.morning", "ui", "아침 알림에 막힌 이슈 싣기",
         "조용시간이 끝날 때, 내가 풀어야 하는 막힌 이슈가 있으면 「밤사이 n건」 대신 그 이슈를 알린다",
         "select", (("1", "싣는다"), ("0", "싣지 않는다")), "1", None),
    Spec("stuck.late_days", "ui", "못 뜨는 예약으로 볼 차이",
         "앞 이슈가 이만큼 넘게 늦게 돌면 그 뒤의 이슈를 「막힌 이슈」에 올린다. 예약이 없는 이슈는 오늘부터 센다",
         "select", (("1", "1일"), ("3", "3일"), ("7", "7일"), ("14", "14일"), ("0", "보지 않는다")), "3", None),
    # 독자는 `timeline.log_fold`(→ `timeline.units`, 이슈 #20621 결정 8). 접는 머리표 목록은 코드 상수 `timeline.CLEANUP_TAGS`
    Spec("issues.log_fold", "ui", "이슈 기록 — 뒷정리 줄",
         "워크트리 정리, push, 배포, 회차 시작 같은 뒷정리 줄을 이슈 기록에서 바로 앞 줄 밑에 접을지. "
         "「모두 펴기」면 제 시각에 따로 서고 처음에 펴는 줄 수에도 든다. 실패·되돌림 줄은 접지 않는다",
         "select", (("fold", "접기"), ("open", "모두 펴기")), "fold", None, "person"),
    # 할 일 접기(이슈 #20787) — 독자는 `todos_model.fold_rule`. 화면·메뉴 숫자·낮 묶음이 같은 판정으로 센다. 사람 칸이 아니다 — 낮 묶음은 보는 사람이 없다
    Spec("todos.fold_days", "ui", "할 일 접기 — 생긴 지 며칠",
         "세션 리포트가 쌓은 할 일은 이만큼 지나면 할 일 화면의 「접은 할 일」로 간다. 지워지지 않고 한 번에 펼 수 있고 필터에도 나온다. "
         "메뉴 숫자와 낮 묶음 알림은 접은 것을 세지 않는다. 0 이면 날수로는 접지 않는다",
         "int", ((0, "0 (끔)"), (7, "7일"), (14, "14일"), (30, "30일")), 14, TODO_FOLD_RANGE),
    Spec("todos.fold_closed", "ui", "할 일 접기 — 이슈가 닫히면",
         "이슈가 닫힌 뒤 그 이슈의 할 일을 언제 접을지. 세션은 리포트를 올리고 곧 이슈를 닫으므로 「바로」면 방금 생긴 할 일도 접힌 채 선다",
         "select", (("0", "바로"), ("1", "하루 뒤"), ("3", "3일 뒤"), ("7", "7일 뒤"), ("off", "접지 않기")), "0", None),
    # 처리 중 줄의 올림 글이 말하는 「출력 없음」(이슈 #20699 — 보이는 글에서는 #20762 가 뺐다) — 독자는 `outpulse.quiet_s`(→ `judge`). 도는 도구나 하위 작업이 없는 세션만 잰다
    Spec("issues.pulse_quiet_min", "ui", "출력 없음으로 볼 때까지",
         "이슈 목록에서 처리 중 줄의 토큰 수에 마우스를 올리면 뜨는 글에, 도는 명령도 없이 새 출력이 이만큼 없으면 「출력 없음」이라고 적는다",
         "select", (("2", "2분"), ("3", "3분"), ("5", "5분"), ("10", "10분")), "3", None, "person"),
    # 미리 지은 화면을 먼저 내기(이슈 #20669) — 독자는 `console._pb_first`(→ `prebuild.Manager`). 뒤에서 다시 짓는 간격은 이 값의 3분의 1이다
    Spec("prebuild.first_s", "ui", "방금 지은 화면을 먼저 보이기",
         "이슈 목록·이슈 상세·머지 화면을 열 때, 그새 무엇이 바뀌었어도 이 시간 안에 지어 둔 화면이면 먼저 보이고 뒤에서 고친다. "
         "내가 무엇을 누른 뒤와 그 이슈의 것이 바뀐 상세는 늘 새로 짓는다. 끔이면 무엇이든 바뀔 때마다 새로 지어 기다린다",
         "select", (("0", "끔"), ("10", "10초"), ("30", "30초"), ("60", "60초")), "60", None),
    # 오래 안 연 목록(이슈 #20853) — 독자는 `console._pb_keep`(→ `prebuild.Manager`). 이 값의 절반마다 짓는다. 공장값 10분은 사람이 골랐다(결정 20853.1)
    Spec("prebuild.keep_s", "ui", "오래 안 연 이슈 목록도 먼저 보이기",
         "이슈 목록을 한동안 안 열었어도 뒤에서 가끔 지어 두었다가, 지은 지 이 시간 안이면 먼저 보이고 바로 새 내용으로 고친다. "
         "이 시간의 절반마다 한 번 짓는다. 끔이거나 「방금 지은 화면을 먼저 보이기」가 끔이면 10분 넘게 안 연 목록은 새로 짓기를 기다린다",
         "select", (("0", "끔"), ("180", "3분"), ("300", "5분"), ("600", "10분")), "600", None),
    # 느려짐 알림(이슈 #20671) — 독자는 `selfcheck._speed_limit`. 공장값 0.7초는 사람이 승인한 값이다(결정 20663.4)
    Spec("speed.alert_s", "ui", "화면이 느려지면 알리기",
         "하루 한 번 저녁에, 그날 새로 연 화면의 응답 시간 가운데 값이 이보다 느리면 한 번 알리고 다시 빨라지면 한 번 알린다. "
         "새로 연 화면이 100번에 못 미친 날은 보지 않는다",
         "select", (("0", "끔"), ("0.5", "0.5초"), ("0.7", "0.7초"), ("1", "1초")), "0.7", None),
    # 게이트 시간 알림(이슈 #20816) — 독자는 `selfcheck._gate_limit`. 공장값 15분은 사람이 정한 기준이다(결정 20195.59)
    Spec("gate.alert_min", "ui", "머지 게이트가 길어지면 알리기",
         "하루 한 번 저녁에, 지난 7일 머지 게이트가 걸린 시간의 가운데 값이 이보다 길면 저장소마다 한 번 알리고 다시 짧아지면 한 번 알린다. "
         "길어진 채면 한 주에 한 번 다시 알린다. 7일 동안 8번에 못 미친 저장소는 보지 않는다",
         "select", (("0", "끔"), ("10", "10분"), ("15", "15분"), ("20", "20분"), ("30", "30분")), "15", None),
    # PC 과부하 알림(이슈 #20886) — 독자는 `selfcheck._busy_rule`. 한눈 알림에 PC 를 보이는 폰이 없으면 「오래갈 때만」도 넘을 때마다 울린다
    Spec("pc.overload_ring", "ui", "PC 과부하 알림", "「오래갈 때만」이어도 메모리를 95% 넘게 쓰면 바로 울린다",
         "select", (("long", "오래갈 때만"), ("every", "넘을 때마다"), ("off", "울리지 않는다")), "long", None),
    Spec("pc.overload_hours", "ui", "오래간다고 보는 시간", "",
         "select", (("1", "1시간"), ("2", "2시간"), ("3", "3시간"), ("6", "6시간")), "2", None),
    # 흔들린 시험만 남은 머지 요청(이슈 #20837) — 독자는 `merge_worker._shaky_again`. 공장값은 사람이 승인한 값이다(결정 20837.1)
    Spec("gate.shaky", "ui", "흔들린 시험만 남은 머지 요청",
         "머지 게이트에서 졌다가 그 시험만 다시 도니 통과한 것만 남았을 때 어떻게 할지. 머지하면 그 시험은 머지 큐 화면의 flaky 누적 표에 남는데, "
         "가끔만 드러나는 결함이 섞여 들어갈 수 있다. 한 번 더 돌기를 골라도 두 번째에는 머지한다. "
         "진 시험만 다시 도는 명령을 선언한 저장소(지금은 관제소)에만 쓴다",
         "select", (("merge", "머지하고 표에 남긴다"), ("again", "게이트를 한 번 더 돈다")), "merge", None),
    # 진 시험만 다시 도는 명령이 없는 저장소의 빨강(이슈 #20837) — 독자는 `merge_worker._red_again`
    Spec("gate.red_again", "ui", "진 게이트를 한 번 더 돌기",
         "머지 게이트가 졌을 때 그 요청을 바로 떨어뜨리지 않고 줄에 한 번 다시 세워 처음부터 다시 돈다. 그사이 뒤의 요청이 먼저 간다. "
         "두 번째에 통과하면 머지하고 앞 판에서 진 시험은 머지 큐 화면의 flaky 누적 표에 남는다. 또 지면 떨어뜨린다. "
         "진 시험만 다시 도는 명령이 없는 저장소(EdgeSquare, claude-home, 앱)에만 쓴다",
         "select", (("on", "한 번 더 돈다"), ("off", "바로 떨어뜨린다")), "on", None),
    # 진 요청이 줄을 세우나(이슈 #20837) — 독자는 `merge_worker._base_suspect`
    Spec("gate.red_halt", "ui", "진 요청이 있을 때 머지 줄",
         "머지 게이트에서 진 요청을 떨어뜨린 뒤 그 저장소의 머지 줄을 세울지. 의심될 때만이면 기준 브랜치의 끝을 초록으로 잰 기록이 없거나, "
         "그사이 머지 없이 서로 다른 두 이슈의 요청이 같은 시험으로 졌거나, 게이트가 판정을 못 냈거나 진 시험 이름을 못 읽었을 때만 선다. "
         "그 밖에는 그 요청만 떨어지고 다음 요청으로 간다. "
         "진 시험만 다시 도는 명령이 없는 저장소(EdgeSquare, claude-home, 앱)에만 쓴다",
         "select", (("suspect", "기준 브랜치가 의심될 때만 세운다"), ("always", "늘 세운다")), "suspect", None),
    # 상한에 닿은 머지 요청(이슈 #20837) — 독자는 `redfollow.after_limit`
    Spec("gate.red_end", "ui", "세 번 진 머지 요청",
         "같은 이슈의 요청이 제 탓으로 세 번 지거나 까닭을 가리지 않고 여섯 번 이어 못 들어갔을 때 어떻게 할지. 진단 세션은 앞 실패의 로그를 모두 "
         "읽고 고치며, 머지가 들어가기 전에는 한 번만 뜬다. 그 뒤에도 못 들어가면 세션을 한 번 더 띄울지 요청을 거둘지 결정 카드로 묻는다. "
         "알리기만 하면 세션도 카드도 없이 알림 한 통이 간다",
         "select", (("diagnose", "진단 세션을 띄우고 그래도 지면 묻는다"), ("card", "바로 묻는다"), ("notify", "알리기만 한다")), "diagnose", None),
    # 여러 이슈의 요청을 흔든 시험의 이슈(이슈 #20837) — 독자는 `flakyfix.hand_over`
    Spec("flaky.launch", "ui", "여러 요청을 흔든 시험의 이슈",
         "머지 게이트에서 서로 다른 이슈의 요청을 둘 이상 흔든 시험에는 이슈가 하나 열린다. 바로 띄우면 하루 두 개까지 "
         "세션을 띄워 고치고(판 밖 발사의 동시 상한을 함께 쓴다), 나머지는 다음 날 띄운다. 등록만이면 열어 두기만 한다",
         "select", (("launch", "바로 띄운다"), ("keep", "등록만")), "launch", None),
    # 새 이슈 창(이슈 #20485 판 2 3-1) — 독자는 `newissue.frag`(→ 폼 `data-ni-primary`·`data-ni-after`·보던 화면 체크) → `web/newissue.js`
    Spec("newissue.primary", "ui", "새 이슈 창 — 채운 단추",
         "새 이슈 창에서 채운 단추와 Ctrl+Enter 가 무엇을 할지. 담기만이면 세션은 이슈에서 따로 띄운다",
         "select", (("save", "담기만"), ("launch", "담고 세션 시작")), "save", None, "person"),
    Spec("newissue.after_launch", "ui", "새 이슈 창 — 세션을 띄운 뒤",
         "「담고 세션 시작」 뒤에 보던 화면에 머물지 그 대화로 갈지. 데스크톱 셸이면 대화는 새 칸에 열린다",
         "select", (("stay", "이 화면에 머물고 알림"), ("talk", "대화 면으로 간다")), "stay", None, "person"),
    Spec("newissue.where", "ui", "새 이슈 창 — 보던 화면 함께 적기",
         "새 이슈 본문 끝에 글을 쓰기 시작한 화면의 이름과 주소를 한 줄 붙인다. 창에서 이슈마다 끌 수 있다",
         "bool", (), "1", _is_one, "person"),
    # 따로 창(이슈 #20297) — 독자는 `desk.warm_popout`(→ `ui.set_popout` 캐시 → `ui.page` 머리 단추·`desk.render_shell`)
    Spec("desk.popout_btn", "ui", "따로 열기 단추",
         "데스크톱 화면 머리에 이 화면만 따로 창으로 여는 단추를 둔다. 폰에는 없다",
         "bool", (), "1", _is_one),
    Spec("desk.popout_size", "ui", "따로 창 크기",
         "따로 열기·창으로 떼기가 여는 창의 크기. 대화 면의 새 창은 늘 좁게다",
         "select", (("narrow", "좁게 560×860"), ("mid", "보통 960×860"), ("wide", "넓게 1280×900")), "mid", None),
    # 파일 링크를 여는 꼴(이슈 #20581) — 같은 캐시를 타고 `ui.page` 가 `<body data-codewin>` 으로 싣는다(→ `web/popout.js`)
    Spec("desk.code_open", "ui", "파일 링크 열기",
         "이슈·결정·대화 화면에서 저장소 파일 링크를 누를 때. 「따로 창」은 메뉴 없이 그 파일만 띄우고 크기는 「따로 창 크기」를 따른다. "
         "Ctrl+누름과 가운데 누름은 늘 새 탭이다. 코드 화면 안에서 파일을 오갈 때와 폰은 바뀌지 않는다",
         "select", (("window", "따로 창"), ("page", "링크대로 (새 탭이나 그 자리)")), "window", None),
    # 새 창으로 여는 관제소 화면 링크(이슈 #20665) — 같은 길로 `<body data-linkwin>` 에 싣는다. 파일 링크는 위 `desk.code_open` 이 맡는다
    Spec("desk.link_open", "ui", "새 창 링크 열기",
         "데스크톱에서 새 창으로 열리는 이슈·결정·대화·문서 링크를 누를 때. 「따로 창」은 메뉴와 상태 표시줄 없이 그 화면만 띄우고 "
         "크기는 「따로 창 크기」를 따른다. 「링크대로」면 관제소가 통째로 하나 더 뜬다. Ctrl+누름과 가운데 누름은 늘 새 탭이고 폰은 바뀌지 않는다",
         "select", (("window", "따로 창"), ("page", "링크대로 (새 탭)")), "window", None),
    # 독자는 `repo_panel.render`(이슈 #20179 판 5 작업 3, r1 판단 20) — 정리 칸 고르는 판의 「고르면 다음 이슈로」 끄개가 같은 값을 바꾼다.
    Spec("repo.pick_advance", "ui", "고르면 다음 이슈로",
         "「안 정함」 정리 칸의 고르는 판에서 저장소를 고르면 같은 판에 다음 이슈가 바로 들어온다. 끄면 고른 뒤 판이 닫힌다",
         "bool", (), "1", _is_one, "person"),
    # ---- 여기서 묻기(이슈 #20628) ----
    # 독자는 덮개 스크립트 — 끄면 단추만 안 뜨고 키와 머리 단추로는 묻는다
    Spec("here.chip", "ui", "여기서 묻기 — 글을 고르면 묻기 단추",
         "코드·문서·대화 화면에서 글을 고르면 그 옆에 묻기 단추를 띄운다",
         "select", (("on", "띄운다"), ("off", "안 띄운다")), "on", None, "person"),
    Spec("here.model", "ui", "여기서 묻기 — 답하는 모델",
         "물음에 답하는 모델. 일하는 세션과 따로 부른다. "
         + FABLE_COST,
         "select", SHORT_MODEL_OPTIONS, "sonnet", None, "person", pick="short.model"),
    Spec("here.effort", "ui", "여기서 묻기 — 답하는 effort",
         "물음에 답할 때의 effort. 높을수록 오래 생각하고 답이 늦다. high 부터는 두 분까지 기다린다",
         "select", SHORT_EFFORT_OPTIONS, "low", None, "person", pick="short.effort"),
    Spec("here.scope", "ui", "여기서 묻기 — 함께 읽는 글",
         "답할 때 읽던 글을 얼마나 함께 보낼지",
         "select", (("all", "글 전체"), ("near", "고른 글 둘레만")), "all", None, "person"),
    Spec("here.web", "ui", "여기서 묻기 — 웹에서 찾아보기",
         "답 아래에 웹에서 찾아보는 단추를 둘지. 나가는 것은 확인한 검색어뿐이다",
         "select", (("click", "누를 때만"), ("off", "단추 없음")), "click", None, "person"),
    # 독자는 `herask_db.sweep`
    Spec("here.keep", "ui", "여기서 묻기 — 물은 것 두는 날",
         "이 날이 지난 물음과 답은 그 기록 파일과 함께 지운다. 마지막으로 이어 물은 때부터 센다",
         "select", (("7", "7일"), ("30", "30일"), ("90", "90일")), "30", None, "person"),
    # ---- 보기(이슈 #20317) ---- 독자는 `view.state` — 문서 뿌리 값과 머리 인라인(`view.root_attrs`·`view.boot_script`)
    # 이름·설명은 시안 설정 화면 「보기」 카드 글 그대로다(`specs/2026-12-11-global-view-mockups/work/gen.py` `settings_main`)
    Spec("view.fz_desk", "view", "글자 크기 — 데스크톱",
         "본문 글자와 목록 행 높이. 메뉴·머리 줄·하단 탭·작성 줄은 그대로다. 폰이 아닌 창이 이 값을 쓴다",
         "select", tuple((str(px), view.pct(px)) for px in view.STEPS), str(view.DEF), None, "person"),
    Spec("view.fz_phone", "view", "글자 크기 — 폰",
         "같은 뜻. 터치 폰(폭 1179px 이하)이 이 값을 쓴다",
         "select", tuple((str(px), view.pct(px)) for px in view.STEPS), str(view.DEF), None, "person"),
    Spec("view.theme", "view", "테마",
         "모든 화면의 색. 「기본」은 기기의 밝음·어두움을 따른다. 터미널 테마는 글꼴도 고정폭이다",
         "select", view.THEMES, view.THEMES[0][0], None, "person"),
    # 대화 화면에만 걸리는 둘(이슈 #20662) — 저장과 다른 창 맞추기는 위 셋과 같은 길이고, 읽는 것은 `web/talk.css` 다. 줄 길이는 `talk.width`(화면·동작)
    Spec("view.talk_gap", "view", "대화 줄 간격",
         "대화 화면에서 세션이 쓴 글의 줄 사이. 문단, 목록, 소제목 사이도 함께 바뀐다. 데스크톱과 폰이 같은 값을 쓴다. 대화 화면에서 "
         "Alt 와 + 또는 - 로도 바꾼다",
         "select", tuple((str(v), n) for v, n in view.TALK_GAPS), str(view.GAP_DEF), None, "person"),
    Spec("view.talk_font", "view", "대화 글꼴",
         "대화 화면의 글꼴. 다른 화면은 그대로다. 프리텐다드(1.5MB)와 IBM 플렉스(0.8MB)는 그 글꼴로 대화를 처음 열 때 파일을 받는다. 노토 하나로는 기기에 노토가 "
         "없으면 기기 글꼴이다. 터미널 테마에서는 고정폭 글꼴이 이긴다",
         "select", view.TALK_FONTS, view.TALK_FONTS[0][0], None, "person"),
    # 독자는 `mineadd.project_names`(이슈 #20152 판 2, 1회차 판단 57) — 「내가 할 일」 한 줄 담기 아래 프로젝트 단추의 차례
    Spec("mine.proj_order", "ui", "한 줄 담기 프로젝트 차례",
         "「내가 할 일」 한 줄 담기 아래 프로젝트 단추를 어떤 차례로 세울지. 마지막에 쓴 순은 직접 하는 일을 가장 최근에 담은 프로젝트가 앞이다",
         "select", (("recent", "이 화면에서 마지막에 쓴 순"), ("name", "가나다 순")), "recent", None, "person"),
    # 독자는 `mineweekact.lead`(이슈 #20152 판 3, 1회차 판단 8) — 매주 하는 일이 「지금 할 것」에 서는 때
    Spec("mine.week_lead", "ui", "매주 하는 일이 서는 때",
         "「내가 할 일」에서 매주 하는 일을 차례 며칠 전부터 「지금 할 것」에 세울지. 그 전에는 「14일 안 기한」에 선다",
         "select", (("1", "하루 전부터"), ("0", "그날부터"), ("2", "이틀 전부터")), "1", None, "person"),
    # 독자는 `tooldoor.notify`(이슈 #20434 판 2) — 바깥 도구 문으로 온 알림. 알림함에만이면 원장에 사유 `tool` 로만 남고, 폰으로도면
    # 결과 갈래(`lane="result"`)로 보내 그 갈래의 받는 방식을 따른다
    Spec("tool.notify", "ui", "바깥 도구 알림",
         "바깥 도구가 보낸 알림을 어디로 받을지. 알림함에만이면 폰이 울리지 않는다",
         "select", (("inbox", "알림함에만"), ("phone", "폰으로도 보낸다")), "inbox", None, "person"),
    # 폰 앱이 알리는 파일 목록 가운데 받을 것(이슈 #20704) — 독자는 `appdoor._files`. PC 마다 갈리는 값이라 팀이 못 내려 준다(`LOCAL_ONLY`)
    Spec("app.files_scope", "ui", "폰에서 받을 폴더",
         "폰 앱의 「옮긴 파일 지우기」가 보내는 목록 가운데 무엇을 받을지. 시험 폴더만이면 이름이 watchdog-test 인 폴더의 목록만 받고, "
         "다른 폴더는 이름도 적지 않고 돌려보낸다",
         "select", (("all", "모두"), ("test", "시험 폴더만")), "all", None),
    # 결정 알림에서 바로 답하기(이슈 #20790) — 독자는 `phoneanswer.on`
    Spec("app.answer", "ui", "폰 알림에서 바로 답하기",
         "결정 알림의 단추를 누르면 앱을 열지 않고 답을 보낼지. 되돌릴 수 있는 결정에만 단추가 선다. 끄면 단추를 눌렀을 때 화면이 열린다",
         "bool", (), "1", _is_one),
    # 이어진 시계에서 답하기(이슈 #20793) — 독자는 `phoneanswer.ask`. 「폰 알림에서 바로 답하기」가 꺼져 있으면 이것도 안 듣는다
    Spec("app.answer_watch", "ui", "시계에서도 바로 답하기",
         "폰과 이어진 시계에 뜬 결정 알림에서도 답을 보낼지. 폰이 잠겨 있어도 답이 간다. 잠금을 안 건 시계를 벗어 두면 남이 누를 수 있다. "
         "끄면 시계에서 누른 답은 폰이 풀려 있을 때만 간다. 「폰 알림에서 바로 답하기」를 켰을 때만 듣는다",
         "bool", (), "1", _is_one),
    # 이 일 지켜보기(이슈 #20791) — 독자는 `livewatch`
    Spec("watch.hours", "ui", "지켜보는 시간",
         "「이 일 지켜보기」로 폰에 세운 알림을 몇 시간 뒤에 거둘지. 알림의 「12시간 더」 같은 단추도 이만큼 늘린다",
         "select", (("4", "4시간"), ("8", "8시간"), ("12", "12시간"), ("24", "24시간")), "12", None),
    Spec("watch.end_ring", "ui", "지켜보던 일이 끝나면",
         "지켜보던 일이 끝났을 때 폰이 한 번 울릴지. 조용한 시간에는 고른 것과 상관없이 울리지 않는다",
         "select", (("ring", "한 번 울린다"), ("quiet", "조용히 바뀐다")), "ring", None),
    # 폰 하단 켜진 탭을 다시 누를 때(이슈 #20564) — 독자는 `phoneslot.warm` → `ui.set_nav_retap` 캐시 → `ui._team_nav` 의 `data-retap`.
    # 폰이 읽는 값이라 데스크톱은 보지 않는다. 결정 20564.18
    # 폰 하단 「검색」 칸(이슈 #20619) — 독자는 `phoneslot.warm` → `ui.set_nav_find` 캐시 → `ui._team_nav` 의 `data-find` → web/findpress.js
    Spec("nav.find", "ui", "하단 검색 칸을 누르면",
         "폰에서 하단 「검색」 칸을 누를 때. 바로 통합 검색은 한 번에 통합 검색이 열린다. 화면 필터 먼저는 이 화면의 필터에 "
         "커서를 주고 한 번 더 누르면 통합 검색이다. 필터가 없는 화면은 어느 쪽이든 바로 통합 검색이다",
         "select", (("screen", "화면 필터 먼저"), ("all", "바로 통합 검색")), "all", None, "person"),
    # 폰의 부하(이슈 #20679, 띠 #20769, PC 여럿 #20848) — 독자는 `phoneslot.warm` → `ui.set_fab` 캐시 → `.fab` 의 `data-load`·`data-breath`·`data-users`·`data-pcs`(띠는 `ui.loadstrip_html`)
    Spec("fab.load", "ui", "폰의 부하 표시",
         "폰에서 타워 부하를 어디에 보일지. 띠는 화면을 옮겨도 같은 자리에 선다. 보이지 않음이어도 ＋ 판 안의 부하 줄은 남는다",
         "select", (("top", "맨 위 띠"), ("bot", "맨 아래 띠"), ("both", "위아래 띠"), ("topfab", "맨 위 띠와 ＋ 단추의 고리"),
                    ("all", "세 군데 모두"), ("fab", "＋ 단추의 고리"), ("off", "보이지 않음")), "top", None, "person"),
    Spec("fab.pcs", "ui", "PC 가 여럿일 때 부하 띠",
         "일을 받는 PC 가 둘 이상일 때 폰의 띠를 어떻게 나눌지. 나란히면 오른쪽 끝이, 겹이면 위가 관제소 PC 다. ＋ 단추의 고리는 늘 관제소 PC 만 말한다",
         "select", (("side", "PC 마다 나란히"), ("lay", "PC 마다 한 겹"), ("one", "관제소 PC 만")), "side", None, "person"),
    Spec("fab.breath", "ui", "폰의 부하가 넘을 때 알리기",
         "폰에서 부하가 문턱을 넘는 순간 잠깐 알릴지. ＋ 단추의 고리가 서면 단추가 숨 쉬듯 움직이고, 띠만 서면 ＋ 위에 「부하 넘침」이 6초 선다",
         "bool", (), "1", _is_one, "person"),
    Spec("fab.users", "ui", "＋ 판에 많이 쓰는 것",
         "폰에서 ＋ 판을 열 때 부하가 넘어 있으면 많이 쓰는 이슈 둘을 함께 보일지",
         "select", (("1", "켬(넘었을 때)"), ("0", "끔")), "1", None, "person"),
    Spec("nav.retap", "ui", "켜진 하단 탭을 다시 누르면",
         "폰에서 켜진 하단 탭을 다시 누를 때. 목록을 내린 동안에는 어느 쪽이든 맨 위로 간다",
         "select", (("view", "화면 안 보기 바꾸기"), ("top", "맨 위로만")), "view", None, "person"),
    # 폰 하단 끝 단추의 자리 — 독자는 `phoneslot`(→ `ui.set_phone_slot` 캐시 → `ui.sec_html`). 그 단추를 길게 눌러도 같은 행을 쓴다.
    # 카드는 `chat` 에서 `ui` 로 옮겼다(이슈 #20564 판단 18) — 열쇠와 저장값은 그대로다
    Spec("chat.phone_slot", "ui", "폰 하단 오른쪽 끝 단추",
         "그 단추를 길게 눌러도 고른다. 여기에 없는 둘은 폰 메뉴의 「이슈」 아래에 선다. 데스크톱은 그대로다",
         "select", (("secretary", "조수"), ("chat", "대화"), ("field", "지원")), "secretary", None, "person"),
    # 폰 공유로 온 파일을 넣을 자리 고르기(이슈 #20652) — 독자는 `share_page.first`. 두 묶음을 합친 줄 수의 상한(최근 줄 수 + 1)은 코드가 정한다
    Spec("share.recent", "ui", "공유 화면 — 최근 대화 줄 수",
         "폰에서 파일을 관제소로 공유하면 서는 「어디에 넣을까」 화면의 최근 대화. 「자주 공유한 곳」이 서면 합쳐서 한 줄 많은 데까지만 보인다",
         "int", ((3, "3줄"), (5, "5줄"), (8, "8줄")), 3, SHARE_RECENT_RANGE, "person"),
    Spec("share.often", "ui", "공유 화면 — 자주 공유한 곳 줄 수",
         "「어디에 넣을까」 맨 위에 자주 또는 최근에 공유해 보낸 대화를 몇 줄 세울지",
         "int", ((0, "안 세움"), (2, "2줄"), (3, "3줄")), 2, SHARE_OFTEN_RANGE, "person"),
    # 대화 글의 줄 길이(이슈 #20662) — 독자는 `talkview.read_prefs`(→ 대화 면 뿌리 `data-width` → `web/talk.css`). 줄 간격과 글꼴은 「보기」 그룹이다
    Spec("talk.width", "ui", "대화 글 줄 길이",
         "데스크톱 대화 화면에서 글 한 줄이 어디서 꺾일지. 표와 코드, 도구 줄은 그대로 넓게 쓴다. 폰은 화면 폭이 정한다",
         "select", (("short", "짧게 (한 줄 약 75자)"), ("mid", "중간 (약 100자)"), ("wide", "넓게 (약 135자)")), "wide", None, "person"),
    # 대화 집중 보기의 아래 줄(이슈 #20741) — 독자는 `talkview.read_prefs`(→ 대화 면 뿌리 `data-focus-line` → `web/talkfocus.js`·`web/talk.css`).
    # 나를 부르는 일이 있으면 어느 값이든 줄이 선다. 보는 동안은 그 이슈의 새 결정이 폰에 울리지 않아 이 줄이 유일한 알림이라 끄는 값이 없다
    Spec("talk.focus_line", "ui", "집중 보기 아래 줄",
         "대화를 본문만 남겨 볼 때 상태와 나가기가 있는 맨 아래 한 줄. 부를 때만이면 결정, 물음, 끊김이 있을 때와 본문을 누른 뒤 4초 동안 선다",
         "select", (("always", "늘 보인다"), ("call", "부를 때만 보인다")), "always", None, "person"),
    # 물음과 답의 짝(이슈 #20883) — `talk.pair` 의 독자는 `talkview.read_prefs`(→ 대화 면 뿌리 `data-pair` → `web/talkpair.js`), 글자 수는 `talkpair` 다
    Spec("talk.pair", "ui", "안 본 답",
         "내가 보낸 글의 답을 아직 안 봤을 때 대화에서 어떻게 보일지. 답이 화면에 이미 보이면 어느 값이든 따로 안 세운다",
         "select", (("end", "대화 맨 끝에 내 글과 함께 세운다"), ("open", "대화를 답 자리에서 연다"), ("off", "세우지 않는다")), "end", None, "person"),
    Spec("talk.pair_short", "ui", "답으로 보지 않을 짧은 글",
         "세션이 백그라운드 작업을 남긴 채 이 글자 수를 안 넘는 글로 턴을 끝내면 답이 아니라 「일을 이어 가는 중」으로 보인다. 0자면 짧은 글도 모두 답이다",
         "int", ((0, "0자"), (80, "80자"), (160, "160자"), (240, "240자"), (400, "400자")), 160, TALK_PAIR_SHORT_RANGE, "person"),
    # 보낸 글을 몇 초 들고 있다가 넘기기(이슈 #20705) — 독자는 보내기 라우트 하나(`console.sessionchat_send`)와 다른 대화로 옮기기다
    Spec("talk.hold_s", "ui", "보내기 취소 시간",
         "세션에 보낸 글을 이만큼 들고 있다가 넘긴다. 그 사이에 취소하면 세션은 그 글을 읽지 않는다",
         "select", (("0", "끔"), ("3", "3초"), ("5", "5초"), ("10", "10초")), "5", None, "person"),
    # 쓰던 글을 기기 사이에 잇기(이슈 #20783) — 독자는 `talkdraft` 와 대화 면 뿌리다
    Spec("talk.sync", "ui", "쓰던 글을 기기 사이에 잇기",
         "보내기 전에 쓰던 글과 붙인 첨부를 관제소에 두고, 같은 대화를 연 다른 기기의 글 칸에도 보인다. 비밀값으로 보이는 글과 파일은 "
         "그 기기에만 둔다. 끄면 쓰던 글이 기기 안에만 남는다",
         "select", (("1", "켬"), ("0", "끔")), "1", None, "person"),
    Spec("talk.sync_mb", "ui", "첨부를 미리 올리는 크기",
         "이 크기까지의 첨부는 붙이는 순간 관제소로 올려 다른 기기에서도 보인다. 넘는 파일은 보낼 때 올리고, 다른 기기에는 이름만 보인다",
         "int", ((0, "미리 안 올린다"), (10, "10MB"), (30, "30MB"), (100, "100MB"), (200, "200MB")), 30, TALK_SYNC_MB_RANGE, "person"),
    # ---- 세션 발사 기본값(이슈 상세 「옵션 바꿔 띄우기」 폼의 초기값 · 자동 이어발사의 빈칸 채움) ----
    Spec("launch.mode", "launch", "방향",
         "세션이 어디까지 하고 멈추나. 띄울 때 고른 방향은 이슈에 적혀 다음 회차로 이어진다. 조사만과 설계까지는 리포트만 "
         "붙이고 이슈를 닫지 않는다. 설계 확인과 머지 전 확인은 승인해야 원래 코드에 합치고(머지), 후속 이슈에도 이어진다",
         "select", SESSION_MODE_OPTIONS, "review", None),
    Spec("launch.model", "launch", "모델",
         "이슈를 처음 띄울 때의 모델. 사람이 누른 띄우기, 조수에게 부탁했거나 사람 글에서 나온 이슈, 승인된 이슈의 자동 발사가 "
         "쓴다. 세션이 스스로 찾아 띄운 것은 아래 「세션이 찾아 띄울 때」, 다음 회차는 아래 이어·재개 회차 칸을 쓴다. "
         + FABLE_COST,
         "select", SESSION_MODEL_OPTIONS, "opus", None, pick="session.model"),
    Spec("launch.effort", "launch", "effort",
         "이슈를 처음 띄울 때의 effort. 쓰이는 발사는 위 「모델」과 같다. '-' 는 지정 안 함(CLI 기본)",
         "select", SESSION_EFFORT_OPTIONS, "-", None, pick="session.effort"),
    # 자동 발사의 방향 둘(이슈 #20611, 결정 20611.1) — 독자는 `launchmode.auto`. 이슈에 적힌 방향이 이 칸보다 먼저다.
    Spec("launch.auto_mode", "launch", "자동 발사 방향",
         "승인 대기열과 부탁받아 바로 띄운 이슈가 처음 뜰 때의 방향. 이슈에 적힌 방향이 있으면 그것을 쓴다",
         "select", AUTO_MODE_OPTIONS, MODE_SAME, None),
    # 회차 성격 갈래(이슈 #20336) — 독자는 `issues._launch_opts_from`(`issues.ROUND_KEYS`). 차례는 판에 정한 값 → 이 칸 →
    # 앞 세션 값 → 위 설정 기본이다. 공장값 「물려받기」는 이 칸을 건너뛰어 오늘 동작과 같다.
    Spec("launch.next_model", "launch", "이어 회차 모델",
         "합격선 안 이어달리기·인계 후속·닫기 뒤 다음 판으로 뜨는 회차의 모델. 물려받기는 판에 정한 값이 없으면 "
         "앞 세션 값을 쓴다(오늘 동작). "
         + FABLE_COST,
         "select", ROUND_MODEL_OPTIONS, INHERIT, None, pick="session.model"),
    Spec("launch.next_effort", "launch", "이어 회차 effort",
         "합격선 안 이어달리기·인계 후속·닫기 뒤 다음 판으로 뜨는 회차의 effort. 물려받기는 판에 정한 값이 없으면 "
         "앞 세션 값을 쓴다(오늘 동작)",
         "select", ROUND_EFFORT_OPTIONS, INHERIT, None, pick="session.effort"),
    Spec("launch.resume_model", "launch", "재개 회차 모델",
         "push·머지·결정 답·착지·날짜로 다시 뜨는 회차의 모델. 물려받기는 판에 정한 값이 없으면 앞 세션 값을 "
         "쓴다(오늘 동작). "
         + FABLE_COST,
         "select", ROUND_MODEL_OPTIONS, INHERIT, None, pick="session.model"),
    Spec("launch.resume_effort", "launch", "재개 회차 effort",
         "push·머지·결정 답·착지·날짜로 다시 뜨는 회차의 effort. 물려받기는 판에 정한 값이 없으면 앞 세션 값을 "
         "쓴다(오늘 동작)",
         "select", ROUND_EFFORT_OPTIONS, INHERIT, None, pick="session.effort"),
    # 단계 상한(이슈 #20356) — 독자는 `issues._stage_cap`. 설계 때 고른 높은 effort 가 구현 회차로 물려 내려가지 않게 한다.
    Spec("launch.impl_effort_cap", "launch", "구현 단계 이후 effort 상한",
         "이슈가 구현·머지·내보내기 단계면 자동으로 뜨는 회차의 effort 를 이 값 밑으로 깎는다. 설계 단계와 단계를 모르는 "
         "이슈는 그대로 물려받는다. 판에 정한 값과 사람이 발사 폼에서 고른 값은 깎지 않는다. '-' 는 상한 없음",
         "select", (("-", "상한 없음"),) + tuple((v, f"effort {v}") for v in claude_run.EFFORT_LEVELS), "high", None),
    Spec("launch.perm_mode", "launch", "권한 모드",
         "plan 은 '이 이슈는 설계까지만' — 후속·이어발사엔 승계되지 않는다",
         "select", SESSION_PERM_OPTIONS, "-", None),
    Spec("launch.ctx_max", "launch", "컨텍스트 상한",
         "세션이 맥락을 이만큼(100만 토큰의 %) 쓰면 새 세션으로 넘기라고 알린다. 바꾼 값은 다음에 띄우는 세션부터 먹고, "
         "다음 회차는 앞 세션 값이 우선이다. 관제소가 띄우지 않은 세션은 지금 값을 따른다. 조수는 늘 25%, "
         "기술지원·내 도구 잇기·임시 조수는 늘 90%다",
         "int", tuple((c, f"{c}%") for c in CTX_CHOICES), CTX_DEFAULT, CTX_RANGE),
    # 「후속 자동 발사 기본 체크」(launch.auto_next)는 이슈 #1481 에서 걷었다 — 세션이 넘기면 그 체크와
    # 상관없이 뜨므로 발사 칸도 이 설정도 더 하는 일이 없다. 저장된 옛 행은 읽는 키가 없어 쓰이지 않는다.
    Spec("launch.skip_perms", "launch", "권한 확인 생략 기본 체크",
         "위험 플래그 — 초기 체크 상태만. 폼에서 체크를 풀면 꺼진다",
         "bool", (), "0", _is_one),
    # 독자는 `permask._auto_on`(이슈 #20151). 공장값은 묻는 쪽이다 — 자동은 사람이 설정 화면에서 고른다.
    Spec("launch.perm_answer", "launch", "권한 요청",
         "백그라운드 세션이 명령을 돌려도 되는지 물을 때. 자동이면 묻지 않고 승인하고 폰에 무음 알림만 보낸다. Claude Code 가 위험하다고 "
         "멈춘 명령도 그대로 돈다. 질문 카드, 계획 승인, 권한 모드 plan 으로 띄운 세션은 자동이어도 사람이 답한다. 바꾼 뒤에 온 요청부터 먹는다",
         "select", (("ask", "내가 직접 승인"), ("auto", "자동으로 승인하고 알림만")), "ask", None),
    Spec("launch.notify", "launch", "폰 알림 기본 체크",
         "세션이 막히거나 사슬이 완주하면 폰으로 알린다 — 초기 체크 상태만",
         "bool", (), "0", _is_one),
    # ---- 세션이 찾아 띄울 때(이슈 #768, `bin/issue-new --now`) ----
    # 발사 옵션은 부모 세션이 아니라 여기서 온다(`issues.ROUND_KEYS`·`_spawn_opts`) — 사슬이 아니라서 부모 옵션(예:
    # 컨텍스트 25%)을 물려받지 않는다. 같은 명령이라도 사람이 바란 일(`issues._is_asked`)은 위 일반 기본값이다(이슈 #20432).
    Spec("launch.spawn_model", "launch", "세션이 찾아 띄울 때 모델",
         "세션이 일하다 찾은 다른 문제를 사람에게 묻지 않고 이슈로 열어 바로 띄울 때만 쓴다(기록에는 「판 밖 발사」로 남는다). "
         "조수에게 부탁했거나 사람 글에서 나온 이슈는 위 「모델」을 쓴다. "
         + FABLE_COST,
         "select", SESSION_MODEL_OPTIONS, "opus", None, pick="session.model"),
    Spec("launch.spawn_effort", "launch", "세션이 찾아 띄울 때 effort",
         "위 「세션이 찾아 띄울 때 모델」과 같은 발사의 effort. '-' 는 지정 안 함(CLI 기본)",
         "select", SESSION_EFFORT_OPTIONS, "medium", None, pick="session.effort"),
    Spec("launch.spawn_mode", "launch", "세션이 찾아 띄울 때 방향",
         "위 「세션이 찾아 띄울 때 모델」과 같은 발사의 방향. 「위 방향과 같게」는 맨 위 「방향」을 따른다",
         "select", AUTO_MODE_OPTIONS, MODE_SAME, None),
    Spec("launch.spawn_ctx_max", "launch", "세션이 찾아 띄울 때 컨텍스트 상한",
         "같은 발사에서 새 세션으로 넘기라고 알리는 선(100만 토큰의 %)과 발사문 예산 지침의 %. 작은(S) 일 한 건을 한 세션에 끝낼 몫",
         "int", tuple((c, f"{c}%") for c in CTX_CHOICES), 40, CTX_RANGE),
    Spec("launch.spawn_cap", "launch", "바로 띄우기 동시 상한",
         "이슈를 열자마자 띄운(`issue-new --now`) 세션이 이 수만큼 살아 있으면 새 것은 기다렸다가 자리가 나면 뜬다. "
         "세션이 찾아 띄운 것과 조수가 부탁받아 바로 띄운 작은 일을 함께 센다. 처리량 단계가 이 값을 기준으로 늘이고 줄인다",
         "int", tuple((n, f"{n}개") for n in SPAWN_CAP_CHOICES), 2, SPAWN_CAP_RANGE),
    # 승인 대기열(이슈 #914) — 옛 「하루 한 번 2건」 자동 발사를 대신한다. 독자는 `issues.launch_ready_now`.
    Spec("launch.queue_cap", "launch", "자동 발사 동시 상한",
         "승인된 이슈(담당 클로드·칩 바로가능)를 살아 있는 세션이 이 수에 닿을 때까지 10분 "
         "tick 마다 위 「모델」·「effort」 값으로 띄운다. 0 이면 자동 발사를 끈다(담당을 클로드로 정한 이슈와 이슈 정리자 승인도 대기열에만 선다). 처리량 단계가 이 값을 기준으로 늘이고 줄인다",
         "int", tuple((n, "0 (끔)" if n == 0 else f"{n}개") for n in QUEUE_CAP_CHOICES),
         3, QUEUE_CAP_RANGE),
    # 처리량 단계(이슈 #20511 판 2, 설계 3·5절) — 독자는 `pace.level`·`pace.tick`·`pace.choose`. 공장값 auto 는 「공장값 = 오늘 동작」의
    # 예외다 — 계정 스냅숏이 없는 관제소는 자동이 늘 보통이라 오늘 동작과 같다. 저장 값은 판단 39, 화면 글은 판단 25.
    Spec("launch.pace", "launch", "처리량 단계",
         "위 두 동시 상한을 이 단계로 늘이고 줄인다 — 멈춤 0, 보통 그대로, 낮음과 높음은 아래 칸에서 정한 수(안 정하면 낮음 절반, 높음 두 배에 6까지). 자동이면 10분마다 계정 "
         "사용 속도를 보고 빠듯하면 낮음, 넉넉하면 높음으로 오르내린다(올릴 때는 앞 변경에서 30분 뒤). 손으로 고르면 「자동」을 고를 "
         "때까지 그대로다. 조수가 부탁받아 바로 띄운 일은 기준값 밑으로 내려가지 않고(높음은 받는다), "
         "사람이 누른 띄우기는 이 단계를 타지 않는다",
         "select", (("auto", "자동 — 여유를 보고 오르내린다"), ("stop", "멈춤"), ("low", "낮음"), ("mid", "보통"), ("high", "높음")),
         "auto", None, "person"),
    # 단계마다의 동시 수(이슈 #20610) — 독자는 `pace.picks`. 보통은 위 두 기준값이 정하고 멈춤은 늘 0 이라 칸이 없다. 공장값 0(안 정함)은 오늘 셈 그대로다.
    # 기준보다 큰 낮음·작은 높음은 저장하되 보통 값으로 돈다(`pace.scale`) — 기준을 나중에 바꿔도 저장이 거절되지 않게 값이 아니라 셈에서 막는다.
    Spec("launch.queue_low", "launch", "낮음일 때 자동 발사 수",
         "처리량 단계가 낮음일 때 「자동 발사 동시 상한」 대신 쓰는 수. 0 이면 안 정한 것이라 그 상한의 절반(올림)으로 돈다. 그 상한보다 크게 고르면 그 상한으로 돌고, 상한이 0(끔)이면 여기서 정해도 0이다",
         "int", LEVEL_CAP_OPTIONS, 0, LEVEL_CAP_RANGE),
    Spec("launch.queue_high", "launch", "높음일 때 자동 발사 수",
         "처리량 단계가 높음일 때 「자동 발사 동시 상한」 대신 쓰는 수. 0 이면 안 정한 것이라 그 상한의 두 배(6까지)로 돈다. 그 상한보다 작게 고르면 그 상한으로 돌고, 상한이 0(끔)이면 여기서 정해도 0이다. "
         "자동 발사와 바로 띄우기는 따로 세므로 둘을 더한 만큼 한꺼번에 돌 수 있다. 24코어 PC 한 대에서는 세션 10개가 함께 일할 때 부하가 코어 수를 넘었다",
         "int", LEVEL_CAP_OPTIONS, 0, LEVEL_CAP_RANGE),
    Spec("launch.spawn_low", "launch", "낮음일 때 바로 띄우기 수",
         "처리량 단계가 낮음일 때 「바로 띄우기 동시 상한」 대신 쓰는 수. 0 이면 안 정한 것이라 그 상한의 절반(올림)으로 돈다. 그 상한보다 크게 고르면 그 상한으로 돈다. 조수가 부탁받아 띄운 일은 그 상한 밑으로 내려가지 않는다",
         "int", LEVEL_CAP_OPTIONS, 0, LEVEL_CAP_RANGE),
    Spec("launch.spawn_high", "launch", "높음일 때 바로 띄우기 수",
         "처리량 단계가 높음일 때 「바로 띄우기 동시 상한」 대신 쓰는 수. 0 이면 안 정한 것이라 그 상한의 두 배(6까지)로 돈다. 그 상한보다 작게 고르면 그 상한으로 돈다",
         "int", LEVEL_CAP_OPTIONS, 0, LEVEL_CAP_RANGE),
    Spec("launch.high_open", "launch", "높음일 때 수 제한",
         "처리량 단계가 높음일 때 위에서 정한 수로 막을지, 수를 세지 않고 띄울지. 무제한이어도 정한 수를 넘는 몫은 10분마다 갈래별로 4개까지만 새로 띄우고, 이 PC 에 남은 메모리가 15% 밑이면 위에서 정한 수로 돌아온다. "
         "계정 여유 기준과 자동 발사 동시 상한 0(끔)은 그대로 막는다. 단계가 자동이면 자동이 높음으로 올렸을 때도 무제한이다",
         "select", (("none", "정한 수까지만"), ("queue", "자동 발사만 무제한"), ("spawn", "바로 띄우기만 무제한"), ("both", "둘 다 무제한")),
         "none", None),
    Spec("launch.pace_room", "launch", "자동 높임 문턱",
         "자동이 높음으로 올리는 때 — 지금 속도가 써도 되는 속도(가장 이른 초기화까지 다 안 차게 쓸 수 있는 속도)의 이만큼 이하이고 "
         "남은 양이 30% 이상일 때",
         "select", (("0.3", "써도 되는 속도의 30% 이하"), ("0.5", "절반 이하"), ("0.7", "70% 이하")), "0.5", None, "person"),
    # 계정 여유 브레이크(이슈 #20259) — 독자는 `launchgate.acct_block`. 공장값 90 은 「공장값 = 오늘 동작」의 첫 예외다.
    Spec("launch.acct_floor", "launch", "계정 여유 기준",
         "활성 계정의 주간 사용이 이 % 이상이면 자동 발사(이어달리기·사건 재개·승인 대기열·날짜 깨우기)를 미루고, "
         "밑으로 내려가면 다시 띄운다. 사람이 누른 띄우기와 결정 답 재개, 조수 교체는 막지 않는다. "
         "계정 사용량을 모르면 정한 때 예약은 막지 않고, 「계정 여유가 돌아오면」 예약은 읽힐 때까지 기다린다. 자동 전환이 켜져 있으면 활성 계정과 바꿀 계정 중 여유가 큰 쪽으로 판정한다",
         "int", tuple((n, "0 (끔)" if n == 0 else f"{n}%") for n in ACCT_FLOOR_CHOICES),
         90, ACCT_FLOOR_RANGE),
    # 띄울 PC(이슈 #20676) — 독자는 `pcpick`. 다른 PC 가 세션을 받을 때만 듣는다.
    Spec("launch.pc_order", "launch", "세션을 띄울 PC 고르기",
         "세션을 받는 PC 가 여럿일 때 새 이슈의 첫 세션을 어디에 먼저 띄울지. 자리가 남고 늘 켜 둔 PC 가 먼저이고, 그 가운데 고르는 차례다. "
         "순위는 「PC」 카드의 차례다. 사람이 고른 PC 와 앞 회차가 돈 PC 는 이것보다 먼저다",
         "select", (("load", "덜 바쁜 PC"), ("rank", "순위대로")), "load", None),
    # 끊긴 PC(이슈 #20676 판 7) — 독자는 앞의 것이 `selfcheck.lost_round`, 뒤의 것이 `pcmove.facts` 와 `pclink.wanted`(다리가 작업 허가를 주나).
    Spec("link.alert_min", "launch", "PC 가 닿지 않으면 알리기",
         "세션을 받는 다른 PC 가 이만큼 닿지 않으면 도는 세션 수와 함께 알린다. 가끔 켜는 PC 는 도는 세션이 있을 때만 알린다. 5분마다 보므로 그만큼 늦을 수 있다",
         "select", (("0", "끔"), ("5", "5분"), ("15", "15분")), "5", None),
    Spec("link.move", "launch", "닿지 않는 PC 의 이슈 옮기기",
         "관제소가 조율하면 끊긴 PC 의 세션은 9분 뒤 스스로 멈추고, 20분이 지나면 그 이슈를 다른 PC 로 옮긴다. 사람이 고르면 세션은 끊겨도, 관제소가 꺼져도 계속 "
         "돌고, 옮기는 것은 사람이 그 PC 가 꺼진 것을 보고 누른다. 바꾼 값은 그 PC 와 이어졌을 때부터 듣는다",
         "select", (("auto", "관제소가 조율한다"), ("hand", "사람이 고른다")), "auto", None),
    # 팀 이슈 자동 발사(이슈 #20524) — 독자는 `teamsync.auto_here`(→ `tracker.launch_queue`·`batch.slot_waiters`·`batch.acct_waiters`)와
    # `teamsync.auto_clause`(→ 분류·정리·보류 재고·위임 처분·묵은 이슈·판 깨우기 배치, 이슈 #20690).
    # 설정 표는 콘솔마다라 같은 팀 계정으로 붙은 PC 마다 따로 켜고 끈다.
    Spec("launch.team_auto", "launch", "팀 이슈 자동 발사",
         "끄면 이 PC 는 팀 이슈를 스스로 띄우지도, 배치로 분류·정리하거나 묻지도 않는다(개인 이슈는 그대로). 예약은 이 PC 에서 "
         "띄웠거나 건 것만 깨운다. 같은 팀 계정으로 PC 를 둘 이상 붙였으면 하나만 켜 둔다 — 모두 끄면 팀 이슈를 분류할 PC 가 없다. 켜 두어도 이슈 저장소가 이 PC 에 "
         "안 묶인 팀 이슈는 건너뛴다. 사람이 누른 띄우기와 결정 답 재개는 막지 않는다",
         "bool", (), "1", _is_one),
    # 예약 시각(이슈 #20485 3-2) — 독자는 `resv_view._when`(시각 칸 처음 값)과 `issues._handoff_wait_until`(날짜만 준 `--wait-until`).
    Spec("resv.default_time", "launch", "예약 시각 기본값",
         "예약 창의 시각 칸 처음 값이고, 세션이 시각 없이 날짜만 준 예약(`--wait-until <날짜>`)의 시각이다. 24시간 「HH:MM」. "
         "이미 걸린 날짜만 예약은 08:00 그대로다",
         "text", (), "08:00", re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")),
    # 예약 창 처음 고를 줄(이슈 #20485 3-2) — 독자는 `resv_view._when`. 공장값 room 은 「공장값 = 오늘 동작」의 예외다 — 여유가 있거나 못 읽으면
    # 오늘처럼 「내일」이고, 여유가 없을 때만 「계정 여유가 돌아오면」을 골라 둔다.
    Spec("resv.first_pick", "launch", "예약 창 처음 고를 줄",
         "예약을 새로 걸 때 처음 골라 둘 줄. 변경 창은 늘 지금 예약을 골라 둔다",
         "select", (("room", "여유가 없으면 「계정 여유가 돌아오면」"), ("d1", "늘 「내일」")), "room", None),
    # 한도로 선 세션 깨우기(이슈 #20275) — 독자는 `limitwake`(작업 4). 스냅숏이 없으면 아무것도 안 해 오늘 동작과 같다.
    Spec("launch.limit_wake", "launch", "한도로 선 세션 깨우기",
         "활성 계정에 여유가 생기면(주간·5시간 모두 자동 전환 기준 밑, 자동 전환이 꺼져 있으면 계정 여유 기준 밑) 계정 한도로 "
         "멈춘 세션을 10분 안에 깨운다. 사람 터미널 세션은 깨우지 않는다. 계정 사용량을 모르면 깨우지 않는다",
         "select", (("any", "여유가 생기면 언제든"), ("after_switch", "자동 전환 뒤에만"), ("off", "깨우지 않는다")),
         "any", None),
    Spec("launch.limit_wake_batch", "launch", "한도로 선 배치 세션",
         "배치가 띄운 세션도 깨울까. 잡이 빼 달라고 한 세션(EdgeSquare push 처럼 사람이 미루는 것)은 어느 쪽이든 깨우지 않는다",
         "select", (("1", "깨운다"), ("0", "깨우지 않는다")), "1", None),
    # ---- 구동기(이슈 #20632) ---- 독자는 `driver.enabled`·`driver.pick`·`driver.visible`.
    Spec("driver.on", "driver", "쓸 구동기",
         "세션을 실제로 돌리는 프로그램. API 만 고르면 새 세션이 모두 API 모델로 뜬다. 이미 뜬 세션은 바뀌지 않는다",
         "select", (("claude", "Claude 만"), ("api", "API 만"), ("both", "둘 다")), "claude", None),
    Spec("driver.default", "driver", "새 세션의 기본 구동기",
         "「둘 다」에서 모델을 안 고른 세션이 뜨는 구동기. 이슈, 배치, 설정에서 모델을 골랐으면 그 모델의 구동기로 뜬다. "
         "하나만 켰으면 켠 것을 쓴다",
         "select", (("claude", "Claude"), ("api", "API")), "claude", None),
    # 일꾼의 구동기(이슈 #20731) — 독자는 `siderun._choose`
    Spec("driver.role.impl", "driver", "구현 일꾼의 구동기",
         "세션이 `side-run` 으로 구현 하나를 맡길 때 일꾼이 도는 구동기. 모델을 골라 맡기면 그 모델의 구동기로 돈다. "
         "API 일꾼이 서버 탓에 지면 Claude 로 한 번 더 한다. 「둘 다」에서만 쓴다",
         "select", DRIVER_ROLE_OPTIONS, "", None),
    Spec("driver.role.review", "driver", "검토 일꾼의 구동기",
         "세션이 `side-run` 으로 검토 하나를 맡길 때 일꾼이 도는 구동기. 나머지는 위 칸과 같다",
         "select", DRIVER_ROLE_OPTIONS, "", None),
    # ---- 대화(이슈 #20544) ---- 독자는 `plainchat`. 권한 모드와 컨텍스트 상한은 위 「세션 발사 기본값」을 그대로 잇는다.
    # 「0」도 참인 글이다 — 켬·끔 둘은 `plainchat.promote_hint`·`answer_push` 로 읽는다.
    Spec("chat.start_dir", "chat", "새 대화의 폴더",
         "새 대화 칸이 처음 고르는 폴더. 전체를 보고 있거나 그 저장소를 쓸 수 없으면 마지막에 쓴 폴더, 그것도 없으면 "
         "「저장소 없음」이다",
         "select", (("scope", "보고 있는 저장소"), ("last", "마지막에 쓴 폴더"), ("none", "저장소 없음")), "scope", None),
    Spec("chat.model", "chat", "새 대화의 모델",
         "대화를 새로 시작할 때의 모델. 새 대화 칸에서 고른 값이 있으면 그것이 이긴다. "
         + FABLE_COST,
         "select", CHAT_MODEL_OPTIONS, "", None, pick="session.model"),
    Spec("chat.effort", "chat", "새 대화의 effort",
         "대화를 새로 시작할 때의 effort. 새 대화 칸에서 고른 값이 있으면 그것이 이긴다",
         "select", CHAT_EFFORT_OPTIONS, "", None, pick="session.effort"),
    Spec("chat.outside", "chat", "관제소 밖에서 연 세션",
         "터미널이나 claude agents 에서 연 세션을 대화 목록에 함께 보일지. 30일 안에 쓴 것만 싣고, 다른 세션이 시험으로 띄운 것은 뺀다",
         "select", (("both", "함께 보인다"), ("term", "터미널만 보인다"), ("off", "보이지 않는다")), "both", None),
    Spec("chat.promote_hint", "chat", "코드를 고치기 시작하면 이슈로 바꾸기 권하기",
         "대화에서 코드를 고치기 시작하거나 일이 커지면 「이슈로 바꾸기」를 한 번 권할지. 권하지 않아도 메뉴에서 바꿀 수 있다",
         "select", (("1", "권한다"), ("0", "권하지 않는다")), "1", None),
    Spec("chat.answer_push", "chat", "안 보고 있을 때 온 답의 폰 알림",
         "보고 있지 않은 대화에 답이 오면 폰으로 알릴지",
         "select", (("1", "보낸다"), ("0", "보내지 않는다")), "1", None),
    # ---- 음성 메시지(이슈 #20346) ---- 독자는 `voicefile.prune`(tick)·`voicefile.after_text`.
    Spec("talk.voice_keep", "voice", "음성 메시지 소리 두는 날",
         "음성 메시지의 녹음 소리를 며칠 두고 지울지. 소리는 이 관제소에만 두고 세션에 주지 않는다. 받아쓴 글은 대화에 남는다. "
         "아직 못 받아쓴 소리는 다시 받아쓸 수 있게 7일까지 둔다",
         "select", (("0", "받아쓰면 바로 지운다"), ("1", "하루"), ("7", "7일")), "7", None),
    # 음성 대화(이슈 #20349) — 독자는 `talkview.read_voice`(→ 대화 면 뿌리 `data-vread`·`data-vrate`·`data-vlisten` → `web/talkvoice.js`)
    Spec("talk.voice_read", "voice", "들려주는 분량",
         "음성 대화에서 답을 얼마나 들려줄지. 요점은 기다리는 결정, 글의 첫 문장, 끝 문단만 들려주고 나머지는 몇 개가 화면에 있다고 말한다",
         "select", (("brief", "요점"), ("all", "마지막 글 전부")), "brief", None, "person"),
    Spec("talk.voice_rate", "voice", "들려주는 빠르기", "음성 대화에서 폰이나 PC 가 말하는 빠르기",
         "select", (("0.8", "0.8배"), ("1.0", "1.0배"), ("1.25", "1.25배"), ("1.5", "1.5배")), "1.0", None, "person"),
    Spec("talk.voice_listen", "voice", "들려준 뒤",
         "답을 들려준 다음에 어떻게 할지. 저절로 듣기를 골라도 목소리가 없는 기기에서는 누를 때까지 기다린다",
         "select", (("tap", "누르면 듣는다"), ("auto", "저절로 듣는다")), "tap", None, "person"),
    # 통화(이슈 #20871) — 독자는 `plugins/call`. 빠르기는 `talk.voice_rate`, 맡기기 전 취소할 시간은 `talk.hold_s` 를 함께 쓴다(설계서 5절).
    Spec("call.model", "voice", "통화 담당 모델",
         "통화에서 대답하는 아르고가 쓰는 모델. 클수록 조언이 낫고 계정 사용량을 더 쓴다. 다음 통화부터 적용된다",
         "select", (("haiku", "Haiku"), ("sonnet", "Sonnet"), ("opus", "Opus")), "opus", None, "person"),      # haiku 는 답하기 전에 생각해 첫 소리가 1초쯤 늦다(2027-01-01)
    Spec("call.talk", "voice", "통화에서 말하는 길이",
         "통화에서 아르고가 한 번에 얼마나 말할지. 짧게는 한두 문장이고 조언은 물을 때만 한다. 보통은 세 문장까지이고 조언 한마디를 보탠다. "
         "자세히는 까닭과 다음 할 일까지 네댓 문장이다. 다음 통화부터 적용된다",
         "select", (("short", "짧게, 물은 것만"), ("normal", "보통, 조언 한마디까지"), ("long", "자세히, 까닭과 다음 할 일까지")), "normal", None, "person"),
    Spec("call.voice", "voice", "통화 목소리",
         "통화에서 대답을 읽는 목소리. 빠르기는 「들려주는 빠르기」를 함께 쓴다",
         "select", (("F1", "여자 1"), ("F2", "여자 2"), ("F3", "여자 3"), ("F4", "여자 4"), ("F5", "여자 5"),
                    ("M1", "남자 1"), ("M2", "남자 2"), ("M3", "남자 3"), ("M4", "남자 4"), ("M5", "남자 5")), "M3", None, "person"),
    Spec("call.pause", "voice", "통화에서 말이 끝났다고 보는 틈",
         "말을 멈추고 이만큼 조용하면 대답한다. 말하다가 자주 끊기면 느긋하게 둔다. 아이디어 통화는 따로 정한다",
         "select", (("0.6", "짧게 0.6초"), ("0.9", "보통 0.9초"), ("1.6", "느긋하게 1.6초")), "0.9", None, "person"),
    Spec("call.barge", "voice", "대답 중에 끼어들기", "통화에서 대답을 듣다가 어떻게 멈출지",
         "select", (("voice", "말하면 멎는다"), ("tap", "눌러야 멎는다")), "voice", None, "person"),
    Spec("call.name", "voice", "통화 담당의 이름",
         "통화에서 대답하는 목소리의 이름. 통화 시작 줄에 서고, 이름을 물으면 이 이름으로 답한다. 비우면 이름이 없다. 열두 글자까지",
         "text", (), "아르고", re.compile(r"^[^\x00-\x1f\x7f]{0,12}$"), "person"),
    Spec("call.again", "voice", "맡기는 말 다시 듣기",
         "통화에서 일을 맡기는 말만 정확한 모델로 한 번 더 듣는다. 뜻이 달라지면 고쳐 보이고 말한 뒤 시작한다. "
         "모델을 안 깐 관제소에서는 이 칸과 상관없이 빠른 글로 간다",
         "select", (("on", "정확한 모델로 다시 듣는다"), ("off", "빠른 글로 바로")), "on", None, "person"),
    Spec("call.wait", "voice", "통화의 대답이 늦을 때",
         "내 말이 끝나고 2초 남짓 대답이 안 나오면 「맡기고 기다리는 동안의 소리」에서 고른 대기음을 내서 기다리면 된다는 것을 알릴지. "
         "그 칸이 「안 낸다」면 조용하다. 빨리 대답할 때는 안 난다",
         "select", (("tone", "기다리는 소리를 낸다"), ("quiet", "조용히 기다린다")), "tone", None, "person"),
    Spec("call.miss", "voice", "잇달아 못 들었을 때",
         "내 말을 두 번 잇달아 글로 못 옮겼을 때 낮은 두 음과 짧은 진동으로도 알릴지. 화면에는 어느 쪽이든 뜬다. "
         "「지금 보내기」를 눌렀는데 못 들었으면 이 칸과 상관없이 말로 답한다",
         "select", (("sound", "글과 소리로"), ("text", "글로만")), "sound", None, "person"),
    Spec("call.result", "voice", "통화 중 맡긴 일이 끝나면",
         "맡긴 일이 끝났을 때 말이 비기를 기다려 말로 알릴지. 화면에는 어느 쪽이든 뜬다. 시작하기 전에 취소할 시간은 「보내기 취소 시간」을 함께 쓴다",
         "select", (("say", "말이 비면 말로"), ("text", "글로만")), "say", None, "person"),
    Spec("call.hold_tone", "voice", "맡기고 기다리는 동안의 소리",
         "통화에서 일을 맡기고 답을 기다리는 동안 내는 대기음. 일하는 중이거나 읽기를 기다릴 때만 나고, 말하거나 일이 멈추면 멎는다. "
         "아르고가 찾아보는 동안과 대답이 늦을 때에도 같은 소리가 난다",
         "select", (("drop", "물방울"), ("ring", "신호음"), ("tick", "똑똑"), ("song", "오르골"), ("off", "안 낸다")), "drop", None, "person"),
    Spec("call.mute_tone", "voice", "음소거하고 있는 동안의 소리",
         "관제소 앱이 쥔 통화에서 음소거하고 있다는 것을 낮은 음으로 알리는 간격. 안 낸다를 고르면 1분마다 낮은 음 하나만 난다. "
         "브라우저로 건 통화에서는 나지 않는다. 다음 통화부터 적용된다",
         "select", (("8", "8초마다"), ("30", "30초마다"), ("off", "안 낸다")), "8", None, "person"),
    Spec("call.hold_say", "voice", "맡기고 기다리는 동안의 말",
         "맡긴 일이 지금 어디쯤인지 가끔 말로 알릴지. 일이 멈추거나 내가 누를 차례가 되면 이 칸과 상관없이 한 번 말한다",
         "select", (("often", "15초, 40초, 그 뒤 1분마다"), ("rare", "30초, 그 뒤 2분마다"), ("off", "말하지 않는다")), "often", None, "person"),
    Spec("call.idle", "voice", "말이 없으면 통화 끝내기",
         "이만큼 말이 없고 맡긴 일도 없으면 30초 전에 알리고 끝낸다",
         "select", (("3", "3분"), ("5", "5분"), ("10", "10분")), "5", None, "person"),
    # ---- PC 에 붙기(이슈 #20898) ---- 독자는 `termdoor`. 넷 모두 `LOCAL_ONLY`. 산 셸 수 같은 안전 막이는 코드 상수다.
    Spec("term.on", "term", "PC 에 붙기",
         "연결된 PC 의 터미널과 원격 데스크톱 링크를 관제소 화면에 낸다. 터미널은 허락한 기기에서만 열린다. 끄면 열린 셸을 모두 닫는다",
         "bool", (), "0", _is_one),
    Spec("term.domain", "term", "도메인으로도 터미널 열기",
         "팀 서버의 도메인 주소로 연 화면에서도 허락한 기기면 터미널을 연다. 끄면 직접 주소로 연 화면에서만 열린다",
         "bool", (), "1", _is_one),
    Spec("term.keep_min", "term", "창을 닫은 뒤 셸을 살리는 시간",
         "보는 창이 없어도 이만큼은 셸이 산다. 글자가 오가는 동안에는 더 남고, 길어도 12시간이다",
         "select", (("1", "1분"), ("10", "10분"), ("30", "30분"), ("120", "120분")), "30", None),
    Spec("term.idle_min", "term", "안 쓰면 닫는 시간",
         "창이 떠 있어도 글쇠와 화면 글이 이만큼 없으면 셸을 닫는다. 글 없이 오래 도는 명령은 tmux 안에서 돌린다",
         "select", (("30", "30분"), ("60", "60분"), ("240", "240분"), ("0", "안 닫음")), "60", None),
    # 아이디어 통화(이슈 #20896) — `calllog.idea_settings` 가 읽는다. 목소리, 빠르기, 이름, 끼어들기, 끝내기 따위는 위 통화 칸을 함께 쓴다(설계 6절).
    Spec("idea.talk", "voice", "아이디어 통화의 말수",
         "많이 말할수록 다른 생각을 더 자주 내놓는다. 통화 중에 「듣기만 해」라고 하면 그 통화만 준다",
         "select", (("less", "주로 듣기"), ("normal", "보통"), ("more", "적극적으로")), "normal", None, "person"),
    Spec("idea.wait", "voice", "아이디어 통화에서 대답하기 전에 기다리는 시간",
         "말을 멈추고 이만큼 조용하면 대답한다. 물음으로 끝내거나 「의견 묻기」를 누르면 안 기다린다",
         "select", (("1.5", "짧게 1.5초"), ("2.5", "보통 2.5초"), ("4", "느긋하게 4초")), "2.5", None, "person"),
    Spec("idea.long", "voice", "아이디어 통화에서 오래 조용할 때",
         "생각에 잠겨 말이 없을 때 먼저 말을 걸지. 「말이 없으면 통화 끝내기」는 어느 쪽이든 그대로다",
         "select", (("wait", "기다린다"), ("nudge", "20초 넘게 조용하면 한 번 말을 건다")), "wait", None, "person"),
    Spec("idea.cue", "voice", "말을 기다리는 동안의 「똑」 소리",
         "아이디어 통화에서 듣고 있다는 것을 소리로 알린다. 음소거하면 안 난다",
         "select", (("every", "20초마다"), ("once", "처음 한 번만"), ("off", "안 낸다")), "every", None, "person"),
    Spec("idea.model", "voice", "아이디어 통화의 모델", "Opus 는 다른 쪽을 더 자주 짚는다. 다음 통화부터 적용된다",
         "select", (("sonnet", "Sonnet"), ("opus", "Opus")), "opus", None, "person"),
    Spec("idea.find", "voice", "아이디어 통화 중에 찾아보는 것",
         "말하는 동안 비슷한 것이 이미 있는지 뒤에서 찾아 화면에 보이고 말에 보탠다",
         "select", (("code", "이슈와 코드까지"), ("issues", "이슈와 아이디어만"), ("off", "안 찾는다")), "code", None, "person"),
    Spec("idea.end", "voice", "아이디어 통화를 끝내면",
         "바로 정리하면 걸기 전에 보이는 계정이 글을 읽는다. 아주 짧거나 끊긴 통화는 어느 쪽이든 남기기만 한다",
         "select", (("tidy", "바로 정리한다"), ("keep", "남기기만 한다")), "tidy", None, "person"),
    # ---- 조수 낮 교체(이슈 #20568 판 2) ---- 독자는 `secretary.swap_pass`. 켜고 끄기와 이력은 배치 화면의 잡 「조수 낮 교체」가 든다.
    Spec("secretary.swap_at", "secretary", "낮 교체 맥락 문턱",
         "조수의 맥락이 이 선 이상이고 아래 시간만큼 조용하면 관제소가 원장 갱신과 교체를 시킨다. 끔이면 시키지 않는다. "
         "쉬는 조수는 60분이면 꺼지고 꺼진 조수는 새벽 교체가 맡는다. 켜고 끄기와 이력은 배치 화면에서 본다",
         "select", tuple((str(n), "끔" if n == 0 else f"{n // 1000}k 토큰") for n in SECRETARY_SWAP_CHOICES), "100000", None),
    Spec("secretary.swap_idle", "secretary", "낮 교체 조용한 시간",
         "조수가 일을 마치고 이만큼 쉬었을 때만 교체를 시킨다. 45분을 넘기지 못한다 — 쉬는 조수는 60분이면 꺼진다",
         "int", tuple((n, f"{n}분") for n in (15, 30, 45)), 30, SECRETARY_IDLE_RANGE),
    # ---- 첨부 그림(이슈 #20568 판 3) ---- 독자는 `imgcap.cap`. 공장값은 결정 20568.1 의 답이다.
    Spec("image.cap", "image", "첨부 그림 한 장의 크기",
         "큰 그림은 이 크기로 줄인 사본을 세션에 먼저 준다. 원본은 그대로 두고 그 자리도 함께 알린다. "
         "ffmpeg 가 없는 기계에서는 원본을 준다",
         "select", (("1000", "1,000 토큰"), ("1500", "1,500 토큰"), ("2000", "2,000 토큰"), ("0", "줄이지 않는다")), "1500", None),
    # ---- subagent 모델·effort(이슈 #20339) ---- 독자는 플러그인 훅 `claude-plugin/hooks/subagent-model.py`(관제소 DB 를 읽기
    # 전용으로 읽는다). 호출에 `model`·`effort` 를 적으면 그 값이 이기고, 훅이 없는 세션은 전역 settings 의
    # `CLAUDE_CODE_SUBAGENT_MODEL` 과 정의의 `model:`·`effort:` 가 정한다. 모델 공장값은 결정 20339.2 에서 사람이 고른 값이다.
    Spec("subagent.model_default", "subagent", "모델을 안 적은 subagent",
         "세션이 모델을 적지 않고 띄운 일반 subagent(general-purpose)의 모델. 계획서 task 가 모델을 정했으면 그 값이 이긴다. "
         "채우지 않음이면 전역 기본(CLAUDE_CODE_SUBAGENT_MODEL), 그것도 없으면 세션 모델로 돈다. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "sonnet", None, pick="subagent.model"),
    Spec("subagent.effort_default", "subagent", "effort 를 안 적은 subagent",
         "세션이 effort 를 적지 않고 띄운 일반 subagent(general-purpose)의 effort. 모델을 적은 호출에도 따로 채운다. "
         "채우지 않음이면 세션 effort 로 돈다",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    Spec("subagent.model_review", "subagent", "머지 리뷰",
         "머지 큐에 올리기 전 독립 리뷰(code-reviewer)를 모델 없이 띄웠을 때의 모델. 채우지 않음이면 정의에 박힌 모델(opus)로 돈다. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "opus", None, pick="subagent.model"),
    Spec("subagent.effort_review", "subagent", "머지 리뷰 effort",
         "머지 큐에 올리기 전 독립 리뷰(code-reviewer)를 effort 없이 띄웠을 때의 effort. "
         "채우지 않음이면 정의에 박힌 effort, 그것도 없으면 세션 effort 로 돈다",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    Spec("subagent.model_check", "subagent", "독립 확인",
         "결과 리포트를 사용자 자리에서 다시 보는 독립 확인자(independent-checker)를 모델 없이 띄웠을 때의 모델. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "opus", None, pick="subagent.model"),
    Spec("subagent.effort_check", "subagent", "독립 확인 effort",
         "독립 확인자(independent-checker)를 effort 없이 띄웠을 때의 effort",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    Spec("subagent.model_recipient", "subagent", "받는 사람 점검",
         "납품물을 받는 사람이 되어 물을 것을 뽑는 점검(recipient-checker)을 모델 없이 띄웠을 때의 모델. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "sonnet", None, pick="subagent.model"),
    Spec("subagent.effort_recipient", "subagent", "받는 사람 점검 effort",
         "받는 사람 점검(recipient-checker)을 effort 없이 띄웠을 때의 effort",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    Spec("subagent.model_uiux", "subagent", "화면 설계",
         "화면을 만들기 전에 무엇이어야 하는지 정하는 화면 설계 에이전트(ui-ux-expert)를 모델 없이 띄웠을 때의 모델. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "opus", None, pick="subagent.model"),
    Spec("subagent.effort_uiux", "subagent", "화면 설계 effort",
         "화면 설계 에이전트(ui-ux-expert)를 effort 없이 띄웠을 때의 effort",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    Spec("subagent.model_qa", "subagent", "반입물 시험",
         "납품물을 사이트 조건으로 띄워 보는 시험 에이전트(qa-expert)를 모델 없이 띄웠을 때의 모델. "
         + FABLE_COST,
         "select", SUBAGENT_MODEL_OPTIONS, "opus", None, pick="subagent.model"),
    Spec("subagent.effort_qa", "subagent", "반입물 시험 effort",
         "반입물 시험 에이전트(qa-expert)를 effort 없이 띄웠을 때의 effort",
         "select", SUBAGENT_EFFORT_OPTIONS, INHERIT, None, pick="subagent.effort"),
    # ---- subagent 맥락(이슈 #20341) — 독자는 `subbrake.export` → claude-home `hooks/context-budget-guard.py` ----
    # 이 다섯 값은 콘솔이 기동과 설정 저장 때 `<관제소 상태 뿌리>/subagent-brake.json` 에 내보내고, subagent 를 띄우고
    # 이어 가는 훅이 그 파일을 읽는다. 공장값은 사람이 승인한 값이다(이슈 #20341 승인 범위).
    Spec("subagent.brake_cut", "subctx", "subagent 맥락 브레이크 선",
         "subagent 맥락이 이 선을 넘으면 새 일을 멈추고 한 것·남은 것을 보고하게 한다. 리뷰어와 독립 확인자는 빼고 건다. "
         "끔이면 걸지 않는다",
         "select", tuple((str(n), "끔" if n == 0 else f"{n // 1000}k 토큰") for n in SUBAGENT_CUT_CHOICES),
         "250000", None),
    Spec("subagent.brake_step", "subctx", "브레이크 다시 거는 간격",
         "선을 넘은 subagent 가 멈추지 않고 이어 가면 맥락이 이만큼 더 늘 때마다 다시 멈추라고 알린다",
         "select", tuple((str(n), f"{n // 1000}k 토큰") for n in SUBAGENT_STEP_CHOICES), "100000", None),
    Spec("subagent.brake_scope", "subctx", "브레이크를 거는 subagent",
         "모두: 리뷰어와 독립 확인자 말고 모든 subagent. 구현과 화면 설계만: 일반 구현 subagent 와 ui-ux-expert 에만 건다",
         "select", (("all", "모두(리뷰어·독립 확인자 빼고)"), ("impl_ux", "구현과 화면 설계만")), "all", None),
    Spec("subagent.read_rule", "subctx", "구현 subagent 읽기 규칙",
         "구현 subagent 를 띄울 때 읽기 규칙(찾고 나서 그 둘레만 읽기, 한 번 읽은 자리 다시 찍지 않기)을 지시문에 덧붙인다",
         "bool", (), "1", _is_one),
    Spec("subagent.ux_round", "subctx", "화면 설계 다음 라운드",
         "ui-ux-expert 의 다음 라운드를 어떻게 이어 갈까. 새로 띄우기면 앞 라운드에 이어 말 걸기(SendMessage)를 막고 "
         "새 subagent 로 띄우게 한다 — 앞 라운드 맥락을 다시 읽느라 커지지 않는다",
         "select", (("new", "새로 띄운다"), ("continue", "이어 말 건다")), "new", None),
    # ---- 요약·분류·판 짜기·재해석(이슈 #20644) — 독자는 `issue_summary`·`issue_triage`·`issues` ----
    Spec("brief.model", "once", "이슈 요약 모델",
         "이슈 화면의 「요약설명」을 쓸 때의 모델. 「전체 지도」의 곳 이름도 이 모델이 짓는다. "
         + FABLE_COST,
         "select", SHORT_MODEL_OPTIONS, "sonnet", None, pick="short.model"),
    Spec("brief.effort", "once", "이슈 요약 effort",
         "이슈 화면의 「요약설명」을 쓸 때의 effort. 「전체 지도」의 곳 이름도 이 effort 로 짓는다. 「effort 기본」은 지정하지 않는다",
         "select", SESSION_EFFORT_OPTIONS, "-", None, pick="short.effort"),
    Spec("triage.model", "once", "이슈 분류 모델",
         "크기와 담당, 선행 이슈를 제안하는 분류기의 모델. "
         + FABLE_COST,
         "select", SHORT_MODEL_OPTIONS, "sonnet", None, pick="short.model"),
    Spec("triage.effort", "once", "이슈 분류 effort",
         "크기와 담당, 선행 이슈를 제안하는 분류기의 effort. 「effort 기본」은 지정하지 않는다",
         "select", SESSION_EFFORT_OPTIONS, "-", None, pick="short.effort"),
    Spec("once.plan_model", "once", "판 짜기 모델",
         "이슈를 판으로 나누는 세션의 모델. "
         + FABLE_COST,
         "select", ONCE_MODEL_OPTIONS, "fable", None, pick="session.model"),
    Spec("once.plan_effort", "once", "판 짜기 effort",
         "이슈를 판으로 나누는 세션의 effort. 「effort 기본」은 지정하지 않는다",
         "select", SESSION_EFFORT_OPTIONS, "-", None, pick="session.effort"),
    Spec("once.redo_model", "once", "재해석 모델",
         "이슈를 다시 읽고 다듬는 재해석 세션의 모델. "
         + FABLE_COST,
         "select", ONCE_MODEL_OPTIONS, "opus", None, pick="session.model"),
    Spec("once.redo_effort", "once", "재해석 effort",
         "이슈를 다시 읽고 다듬는 재해석 세션의 effort. 「effort 기본」은 지정하지 않는다",
         "select", SESSION_EFFORT_OPTIONS, "-", None, pick="session.effort"),
    # ---- 이슈 등록 기본값(빠른등록 · `tracker.create` 시그니처와 공장값 동치) ----
    # size 만 예외다 — create 가 빈 size 를 거절하므로(이슈 #703 크기 게이트)
    # 공장값이 ''면 빠른등록이 통째로 막힌다. 그래서 여기만 'M' 이다.
    Spec("issue.prio", "issue", "우선순위", "빠른등록·CLI 의 기본",
         "select", _labeled(tracker.PRIOS, tracker.PRIO_LABEL), "normal", None),
    Spec("issue.kind", "issue", "종류", "",
         "select", _labeled(tracker.TASK_KINDS, tracker.KIND_LABEL), "normal", None),
    Spec("issue.owner", "issue", "처리 주체",
         "「클로드에게」 버튼이 이 값보다 우선한다",
         "select", _labeled(tracker.OWNERS, tracker.OWNER_LABEL), "", None),
    # 선택지에 ''("미정")가 없다(이슈 #703 재검토) — 게이트 이전엔 "사람이
    # 미정을 고르면 게이트가 거절하는 게 맞다, 그때 폼이 이유를 말한다"고
    # 남겨 뒀지만 실측해 보니 handle_create 는 거절을 토스트 없이 원래
    # 화면으로 조용히 돌려보낼 뿐이다(독립 리뷰). 고를 수 없는 결과로
    # 이어지는 선택지를 보여주는 게 정직하지 않으므로 선택지 자체를 없앤다.
    # coerce() 가 choices 밖 값을 공장값으로 접으므로, 이미 저장된 옛 ''
    # 값도 다음 로드에서 자동으로 'M' 으로 되돌아간다(마이그레이션 불필요).
    Spec("issue.size", "issue", "크기", "",
         "select", _labeled(tracker.SIZES, tracker.SIZE_LABEL), "M", None),
    Spec("issue.tags", "issue", "태그",
         "쉼표 구분. 폼·CLI 가 태그를 명시하면 그 값이 이긴다",
         "text", (), "", re.compile(r"^[^\r\n]*$")),
    Spec("issue.channel", "issue", "전달 채널", "",
         "select", _labeled(tracker.CHANNELS, tracker.CHANNEL_LABEL), "", None),
    # 이슈 관리인(이슈 #914) — 회차 모드·하루 상한·우선순위 메모. 독자는 `steward.py`.
    Spec("steward.mode", "steward", "이슈 정리자 모드",
         "제안: 이슈 정리자가 판단을 기록만 하고 아무것도 안 바꾼다. 실행: 위임 정책 안에서 "
         "승인·닫기·병합·선행을 직접 한다. 바꾸면 다음 회차부터 먹는다",
         "select", (("suggest", "제안"), ("run", "실행")), "suggest", None),
    Spec("steward.daily_cap", "steward", "이슈 정리자 하루 상한",
         "그날 이슈 정리자의 승인·닫기·병합·선행 합계가 이 수에 닿으면 그 넷을 거절한다",
         "int", tuple((n, f"{n}건") for n in STEWARD_CAP_CHOICES), 30, STEWARD_CAP_RANGE),
    Spec("steward.focus", "steward", "이슈 정리자 우선순위 메모",
         "이슈 정리자가 회차마다 먼저 읽는다. 지목한 일은 우선순위 높음으로 승인하고 미뤄도 "
         "된다고 한 일은 미룬다. 바꾸면 미룬 일을 다시 본다. 한 줄, 500자까지",
         "text", (), "", re.compile(r"^[^\r\n]{0,500}$")),
    # 묻지 않고 정하기(이슈 #20794) — 종류마다 켬·끔(이름은 `settle.KINDS`)과 브레이크 문턱. 독자는 `settle.why_ask`·`brake` 와 승인
    # 카드다. 팀은 내려 주지 못한다(`LOCAL_ONLY`) — 팀이 잠그면 브레이크가 끄지 못한다.
    Spec("settle.fork", "settle", "설계 갈림길",
         "설계서나 계획서의 갈리는 방법을 세션이 권한 쪽으로 정하고, 저녁에 모아 보인다",
         "bool", (), "1", _is_one, "person"),
    Spec("settle.outside", "settle", "판 밖 등록",
         "판 밖 발견을 남길지 묻지 않고 권한 쪽으로 정한다. 띄우는 것은 저녁 알림에 실린 다음 날 아침에 뜬다",
         "bool", (), "0", _is_one, "person"),
    Spec("settle.launch", "settle", "이슈 띄우기",
         "후속 이슈를 만들고 띄울지 권한 쪽으로 정한다. 띄우는 것은 저녁 알림에 실린 다음 날 아침에 뜬다",
         "bool", (), "0", _is_one, "person"),
    Spec("settle.screen", "settle", "화면 세부",
         "자리, 이름, 글자, 보일지를 권한 쪽으로 정한다",
         "bool", (), "0", _is_one, "person"),
    Spec("settle.method", "settle", "동작 방식",
         "어떻게 돌게 할지, 어느 쪽을 따를지를 권한 쪽으로 정한다",
         "bool", (), "0", _is_one, "person"),
    Spec("settle.brake_pct", "settle", "다시 묻는 비율",
         "사람이 본 것에서 뒤집은 비율이 이 값을 넘으면 그 종류를 끄고 다시 묻는다",
         "select", tuple((n, f"{n}퍼센트") for n in ("10", "15", "20", "30")), "20", None, "person"),
    # 사람 말의 처리(이슈 #20836) — 독자는 `said.on`(멈춤 훅의 조회와 닫기)
    Spec("said.gate", "said", "시킨 말 처리 확인",
         "내가 보낸 말마다 세션이 어떻게 했는지 남기게 한다. 남기지 않은 말이 있으면 세션을 턴 끝에 한 번 되돌리고 이슈를 닫지 못하게 한다",
         "bool", (), "1", _is_one),
    # 판 밖 위임 처분(이슈 #1963) — 켜고 끔과 하루 상한 둘(독자 `disposition.check`), 주 1회 표본 수(독자
    # `disposition.run_sample`).
    Spec("dispose.on", "dispose", "위임 처분",
         "세션이 판 밖 발견을 묻지 않고 이 판에서 이어서·등록만·기록만으로 처분하게 한다. 끄면 모든 위임 처분을 "
         "거절해 세션이 판 밖 발견을 결정으로 묻는다",
         "bool", (), "1", _is_one),
    Spec("dispose.daily_cap", "dispose", "위임 처분 하루 상한",
         "그날 관제소 전체의 위임 처분이 이 수에 닿으면 나머지는 거절해 결정으로 묻게 한다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_DAILY_CAP_CHOICES), 15, DISPOSE_DAILY_CAP_RANGE),
    Spec("dispose.issue_cap", "dispose", "위임 처분 이슈당 하루 상한",
         "그날 한 발견처 이슈의 위임 처분이 이 수에 닿으면 그 이슈의 나머지는 거절해 결정으로 묻게 한다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_ISSUE_CAP_CHOICES), 4, DISPOSE_ISSUE_CAP_RANGE),
    Spec("dispose.sample_k", "dispose", "위임 처분 표본 수",
         "주 1회 지난주 위임 처분 가운데 이 수만큼 무작위로 골라 맞았는지 결정으로 묻는다(위임 처분 표본 대조). "
         "0 이면 묻지 않는다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_SAMPLE_K_CHOICES), 3, DISPOSE_SAMPLE_K_RANGE),
    # 임시 폴더 정리(이슈 #20354) — 독자는 `tmpsweep.load_rule`. 켜고 끄기와 시각은 배치 화면이 정본이다.
    Spec("tmpsweep.pytest_hours", "tmpsweep", "시험 자리를 지우는 나이",
         "pytest 가 남긴 임시 자리가 이만큼 안 바뀌었으면 지운다. 도는 시험의 자리는 나이와 상관없이 남긴다. 정리를 켜고 끄기와 시각은 배치 화면에서 정한다",
         "int", tuple((n, f"{n}시간") for n in (1, 3, 6, 12, 24)), 3, TMP_PYTEST_HOURS_RANGE),
    Spec("tmpsweep.days", "tmpsweep", "나머지를 지우는 나이",
         "그 밖의 임시 파일과 폴더가 이만큼 안 바뀌었으면 지운다. 산 프로그램이 쓰는 것은 남긴다",
         "int", tuple((n, f"{n}일") for n in (1, 2, 3, 7)), 3, TMP_DAYS_RANGE),
    Spec("tmpsweep.pressure_pct", "tmpsweep", "급한 기준을 쓰는 사용률",
         "임시 폴더 사용률이 이 값을 넘으면 나머지를 급할 때의 나이로 지운다",
         "int", tuple((n, f"{n}%") for n in (70, 80, 90)), 80, TMP_PRESSURE_PCT_RANGE),
    Spec("tmpsweep.pressure_days", "tmpsweep", "급할 때 나머지를 지우는 나이",
         "사용률이 위 값을 넘은 동안만 쓴다",
         "int", tuple((n, f"{n}일") for n in (1, 2, 3)), 1, TMP_DAYS_RANGE),
    # 끝난 세션 자동 정리(이슈 #20818) — 독자는 `batch.sweep_finished`. 유예 15분과 하루는 상수다(`SWEEP_GRACE_MIN`·`SWEEP_QUIET_HOURS`).
    Spec("sweep.wait_hours", "sweep", "배경 명령을 기다려 주는 시간",
         "턴을 마친 세션은 15분 뒤에 저절로 꺼진다. 배경 명령이 아직 돌면 이 시간까지 끄지 않고 결과를 기다리게 둔다. "
         "이슈가 닫힌 세션은 기다리지 않는다",
         "int", tuple((n, f"{n}시간") for n in (2, 4, 6, 12, 24)), 6, SWEEP_WAIT_HOURS_RANGE),
    # 비밀값(이슈 #20726) — 독자는 `secretask.fill` 이다. 보기는 `secretstore.KEEP_SEC` 와 같고, 최장 7일과 「이슈를 닫으면 지운다」는 상수다.
    Spec("secret.keep", "secret", "비밀값을 지우는 때",
         "세션이 청해 사람이 넣은 비밀값을 언제 지울지. 값을 넣는 순간의 설정을 쓰고, 이슈를 닫으면 이 설정과 상관없이 지운다. "
         "어느 것을 골라도 7일을 넘기지 않는다",
         "select", (("once", "한 번 쓰면"), ("1h", "1시간 뒤"), ("8h", "8시간 뒤"), ("24h", "24시간 뒤"), ("close", "이슈를 닫을 때")),
         "8h", None),
    # 규칙 화면(이슈 #20293) — 독자는 rules.limits. 팀 규칙 8,000·메모리 목차 25,000 은 외부 계약이라 상수(rules.py)다
    Spec("rules.claude_md_limit", "rules", "규칙 파일 글자 상한",
         "규칙 화면이 CLAUDE.md 꼴 규칙 파일의 글자 수를 이 값과 견준다. 넘으면 고칠 것이다. "
         "팀 규칙(8,000자)과 메모리 목차(25,000자)는 이 값을 쓰지 않는다",
         "int", tuple((n, f"{n:,}자") for n in RULES_LIMIT_CHOICES), 12000, RULES_LIMIT_RANGE),
    Spec("rules.near_ratio", "rules", "상한 가까움 경고",
         "규칙 파일과 팀 규칙이 상한의 이 비율 이상이면 살필 것이다",
         "int", tuple((n, f"{n}%") for n in RULES_NEAR_CHOICES), 90, RULES_NEAR_RANGE),
    Spec("rules.memory_index_target", "rules", "메모리 목차 목표",
         "메모리 목차(MEMORY.md)가 읽기 한도 25,000자의 이 비율을 넘으면 살필 것이다",
         "int", tuple((n, f"{n}%") for n in RULES_MEMIDX_CHOICES), 70, RULES_MEMIDX_RANGE),
    Spec("rules.fix_launch", "rules", "고치기 맡기기 이슈를 바로 띄우나",
         "규칙 화면에서 맡기면 이슈를 만든 뒤 세션을 바로 띄운다. 「등록만」이면 이슈만 만들고 띄우기는 이슈 화면에서 한다. "
         "점검 맡기기는 띄울 때 조사 모드로 띄운다",
         "select", (("launch", "띄운다"), ("queue", "등록만")), "launch", None),
    # 새 버전 저절로 확인(이슈 #20310, 결정 20253.14) — 독자는 `updateinfo.tick_check`(핵심 tick 일 `update_check`). 공개 설치에서만
    # 돈다 — 작성자 관제소는 tick 이 건너뛰므로 값이 하는 일이 없다. 공장값 켬은 「공장값 = 오늘 동작」의 예외다(사람이 고른 값).
    Spec("update.auto_check", "update", "새 버전 저절로 확인",
         "공개 설치에서 정해 둔 간격마다 공개 저장소에 새 발행이 있는지 확인한다. 새 버전이 있으면 상태 표시줄 버전 칸이 알리고, "
         "올리는 것은 사람이 업데이트 화면에서 누르거나 「새 버전 저절로 깔기」를 켠다. 끄면 저절로 확인만 멈춘다 — 화면을 열 때(10분에 한 번)와 「업데이트 확인」 단추는 "
         "그대로 공개 저장소에 닿고, 저절로 깔기 시간대에는 확인한다",
         "bool", (), "1", _is_one),
    Spec("update.check_every", "update", "새 버전 확인 간격",
         "저절로 확인의 간격(분). 마지막 확인이 이보다 오래됐을 때만 공개 저장소에 닿는다. 10분 밑으로는 내리지 못한다",
         "int", tuple((n, f"{n}분") for n in UPDATE_EVERY_CHOICES), 30, UPDATE_EVERY_RANGE),
    # 새 버전 저절로 깔기(이슈 #20877, 결정 20877.1) — 독자는 셋 다 `autoupdate.settings`(핵심 tick 일 `auto_update`, `/update` 머리 줄).
    Spec("update.auto_install", "update", "새 버전 저절로 깔기",
         "공개 설치에서 정한 시간대에 새 버전을 한 번 스스로 깔고 관제소를 다시 켠다. 도는 일이 있거나 누가 글을 쓰는 중이면 5분마다 다시 보고, 시간대가 "
         "끝나면 다음 날로 미룬다. 한 번 실패한 버전은 다시 깔지 않는다. 새 버전 저절로 확인을 꺼 두어도 이 시간대에는 공개 저장소에 확인한다. "
         "작성자 관제소에서는 하는 일이 없다",
         "bool", (), "0", _is_one),
    Spec("update.auto_at", "update", "저절로 깔기 시작 시각",
         "새 버전 저절로 깔기의 시간대가 시작하는 때. 24시간 「HH:MM」. 밤에 꺼지는 PC 면 켜져 있는 시각으로 바꾼다",
         "text", (), "03:00", re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")),
    Spec("update.auto_hours", "update", "저절로 깔기 시간대 길이",
         "시작 시각부터 몇 시간 동안 깔 틈을 볼지. 이 안에 못 깔면 다음 날 같은 시각에 다시 본다. 자정을 넘겨도 된다",
         "int", tuple((n, f"{n}시간") for n in UPDATE_AUTO_HOURS_CHOICES), 2, UPDATE_AUTO_HOURS_RANGE),
    # ---- 이슈 스카이라인(이슈 #20328 판 2, 시안 R4.21) ---- 독자는 `skyline_page.settings`(모형 기준선·쪽 `data-cfg` → `web/skyline.js`).
    # 공장값은 시안에서 고른 값이다.
    Spec("stagemap.base_days", "stagemap", "기준을 세는 기간",
         "기준선(단계마다 점선)은 이 기간 안에 닫힌 이슈가 그 단계에 머문 시간에서 낸다",
         "int", ((7, "지난 7일"), (14, "지난 14일"), (28, "지난 28일")), 14, SKY_BASE_DAYS_RANGE),
    Spec("stagemap.base_pct", "stagemap", "기준 백분위",
         "그 기간 닫힌 이슈가 단계에 머문 시간의 몇 % 를 기준선으로 할지. 높일수록 넘는 건물이 줄어든다",
         "int", ((75, "75%"), (85, "85%"), (95, "95%")), 85, SKY_BASE_PCT_RANGE),
    Spec("stagemap.window_h", "stagemap", "다시 보기 창",
         "다시 보기·시간 띠·되돌이 횟수·칸 너비를 세는 지난 시간",
         "int", ((6, "6시간"), (12, "12시간"), (24, "24시간"), (48, "48시간")), 24, SKY_WINDOW_H_RANGE),
    Spec("stagemap.replay_s", "stagemap", "다시 보기 길이",
         "창 전체를 몇 초에 돌려 볼지",
         "int", ((20, "20초"), (45, "45초"), (90, "90초")), 45, SKY_REPLAY_S_RANGE),
    Spec("stagemap.skip_lead", "stagemap", "첫 사건 앞 건너뛰기",
         "다시 보기를 첫 사건 직전부터 시작한다",
         "bool", (), "1", _is_one),
    Spec("stagemap.age_step_min", "stagemap", "다시 보기 나이 계단",
         "다시 보기 중 건물 높이가 오르는 간격",
         "int", ((15, "15분"), (60, "60분")), 60, SKY_AGE_STEP_RANGE),
    Spec("stagemap.wall_cycle", "stagemap", "전광판 순환",
         "전광판이 지금과 다시 보기를 번갈아 보인다. 화면의 움직임 줄이기가 켜져 있으면 지금만 보인다",
         "bool", (), "1", _is_one),
    Spec("stagemap.wall_now_s", "stagemap", "전광판 지금 시간",
         "순환할 때 전광판이 지금 모습을 보이는 시간",
         "int", ((60, "60초"), (120, "120초"), (300, "300초")), 120, SKY_WALL_NOW_RANGE),
    Spec("stagemap.wall_replay_s", "stagemap", "전광판 다시 보기 길이",
         "순환할 때 전광판이 다시 보기를 돌리는 시간",
         "int", ((30, "30초"), (60, "60초"), (90, "90초")), 60, SKY_WALL_REPLAY_RANGE),
    Spec("stagemap.wall_night", "stagemap", "전광판 밤 흐림",
         "이 시각 동안 전광판을 40% 흐리게 한다",
         "select", (("off", "끔"), ("22-7", "22~7시"), ("23-6", "23~6시")), "22-7", None),
    Spec("stagemap.wall_shift", "stagemap", "전광판 번인 옮김",
         "전광판이 60초마다 화면 전체를 2px 씩 아홉 자리로 옮겨 화면에 자국이 남지 않게 한다",
         "bool", (), "1", _is_one),
    # ---- 검색 창에 싣기(이슈 #20485 6-1, 판단 19·38) ---- 독자는 `findlist.enabled`. 이름 색인이 콘솔에 하나라 사람 칸이 아니다(판단 36·38)
    Spec("search.find.customers", "search", "검색 창에 싣기 — 고객",
         "고객 이름과 달리 부르는 이름을 싣는다. 고객은 첫 줄에 서고 고르면 그 고객의 화면이 열린다",
         "bool", (), "1", _is_one),
    Spec("search.find.settings", "search", "검색 창에 싣기 — 설정 항목",
         "설정 화면의 칸과 카드를 검색 창에 싣는다. 고르면 설정 화면이 친 낱말로 필터를 건 채 그 칸에 닿는다",
         "bool", (), "1", _is_one),
    Spec("search.find.keys", "search", "검색 창에 싣기 — 단축키",
         "단축키 화면의 키와 하는 일을 싣는다. 「글자 크기」로 찾으면 글자 작게·크게 키(-·=)가 나온다",
         "bool", (), "1", _is_one),
    Spec("search.find.batch", "search", "검색 창에 싣기 — 배치",
         "배치 이름을 싣는다. 고르면 배치 화면이 친 낱말로 필터를 건 채 그 배치에 닿는다",
         "bool", (), "1", _is_one),
    Spec("search.find.todos", "search", "검색 창에 싣기 — 할 일",
         "열린 할 일을 싣는다. 같은 사유 줄이 많아(「메일 발송」 31건) 다른 결과를 밀어낼 수 있다",
         "bool", (), "0", _is_one),
    Spec("search.find.merge", "search", "검색 창에 싣기 — 머지 큐 요청",
         "머지 요청(브랜치·이슈 번호·저장소)을 싣는다. 이슈 행과 겹치는 결과가 는다",
         "bool", (), "0", _is_one),
    Spec("search.find.live", "search", "검색 창에 싣기 — 관전 워크트리",
         "관전 화면의 워크트리 이름을 싣는다. 워크트리가 자주 생기고 지워져 결과가 자주 바뀐다",
         "bool", (), "0", _is_one),
    # ---- 고객 기록(이슈 #20796, 설계 5절) ---- 독자는 `customer_log`(묶는 수와 줄 수는 `gather` 가 화면에 넘긴다)
    Spec("customer.run_min", "customer", "잇달아 닫은 이슈를 묶는 수",
         "「지난 기록」에서 사이에 다른 기록 없이 이만큼 잇달아 닫은 이슈를 한 줄로 묶는다. 누르면 펴진다. 0 이면 묶지 않는다",
         "int", ((0, "안 묶음"), (2, "2건"), (3, "3건"), (5, "5건")), 3, CUSTOMER_RUN_RANGE),
    Spec("customer.rows", "customer", "처음에 보일 줄", "「지난 기록」에 처음 서는 줄 수다. 나머지는 「더 보기」로 편다",
         "int", ((10, "10줄"), (20, "20줄"), (40, "40줄"), (80, "80줄")), 20, CUSTOMER_ROWS_RANGE),
    Spec("customer.mail_days", "customer", "메일을 며칠 치 볼지", "제목에 고객 이름이 든 메일을 찾는 기간이다. 한 번에 300통까지 받는다",
         "int", ((30, "30일"), (90, "90일"), (180, "180일"), (365, "365일")), 365, CUSTOMER_MAIL_DAYS_RANGE),
    Spec("customer.reply_days", "customer", "답하지 않은 메일을 위에 둘 날",
         "상대 글로 끝난 메일을 이 날 수 동안 「안 끝난 것」에 세운다. 0 이면 세우지 않는다",
         "int", ((0, "안 둠"), (7, "7일"), (14, "14일"), (30, "30일")), 14, CUSTOMER_REPLY_DAYS_RANGE),
    # ---- 무거운 실행 고르기(이슈 #20545, 결정 20545.1) ---- 독자는 `pcs.current_board`(→ `crowded`)와 `pcgoes.look`.
    Spec("pc.busy_load", "pcpick", "바쁜 PC 로 볼 부하",
         "5분 부하가 코어 수의 이 % 이상이면 바쁜 PC 다. PC 카드에 「바쁨」이 서고, 이 머신이 바쁠 때 작은 시험을 보낼 한가한 PC(`bin/pc idle`)에서 "
         "빠진다. 줄에 선 무거운 시험은 바쁜 PC 도 받는다. 0 이면 부하는 보지 않는다",
         "int", tuple((n, "0 (끔)" if n == 0 else f"{n}%") for n in PC_BUSY_LOAD_CHOICES), 30, PC_BUSY_LOAD_RANGE),
    # ---- 무거운 시험 한 줄(이슈 #20701, 설계 5장) ---- 독자는 `pcs.run_turn`.
    Spec("line.skip", "pcpick", "맨 앞 시험이 빈 PC 에서 못 돌 때",
         "줄의 맨 앞 것이 빈 PC 에서 못 도는 종류일 때다. 뒤의 것을 먼저 보내도 맨 앞 것은 자리를 잃지 않는다",
         "select", (("next", "뒤의 것을 먼저 보낸다"), ("wait", "기다린다")), "next", None),
    Spec("line.after_merge", "pcpick", "머지 다음 차례",
         "머지가 늘 먼저다. 그다음을 배치와 세션 가운데 누가 서는가다",
         "select", (("batch", "배치 먼저"), ("came", "온 차례대로")), "batch", None),
    Spec("line.hot_wait", "pcpick", "이 머신이 과부하일 때 다른 PC 를 기다리는 시간",
         "이 머신이 과부하면 머지가 아닌 시험은 온 때부터 이만큼 다른 PC 가 비기를 먼저 기다리고, 그래도 안 비면 이 머신에서 돈다. "
         "0 이면 바로 이 머신으로도 간다. 갈 다른 PC 가 없으면 기다리지 않는다",
         "int", tuple((n, "안 기다림" if n == 0 else f"{n}분") for n in LINE_HOT_WAIT_CHOICES), 20, LINE_HOT_WAIT_RANGE),
    # 묶기 두 칸(판 3) — `line.bundle` 의 독자는 머지 워커가 요청을 태우는 `merge_worker._board`, `line.join` 은 `pcs.run_turn`.
    Spec("line.bundle", "pcpick", "기다리던 머지를 한 게이트로 묶는 수",
         "저장소 선언이 묶기를 허락한 곳에서, 차례가 온 머지가 뒤에서 기다리던 같은 저장소·기준 브랜치의 머지를 "
         "이 수까지 함께 태워 게이트를 한 번만 돈다. 빨강이면 반씩 갈라 다시 돈다. 1 이면 묶지 않는다",
         "int", tuple((n, "안 묶음" if n == 1 else f"{n}건") for n in LINE_BUNDLE_CHOICES), 4, LINE_BUNDLE_RANGE),
    Spec("line.join", "pcpick", "같은 워크트리의 같은 시험은 한 번만 돌기",
         "같은 워크트리에서 같은 시험을 다시 부르면, 새로 돌지 않고 앞에 선 것의 결과를 함께 받는다. "
         "끄면 부를 때마다 따로 돈다",
         "bool", (), "1", _is_one),
    # ---- 세션의 전체 시험(이슈 #20708, 결정 20708.1) ---- 독자는 `pcs._api_full_ask`. 8분과 24시간은 `pcs` 의 상수다(`FULL_MIN_S`·`FULL_WINDOW_S`).
    Spec("test.session_full", "pcpick", "세션이 다시 부르는 전체 시험",
         "세션이 직접 부른 전체 시험 가운데 8분 넘게 끝까지 돈 것을 세어, 같은 이슈가 24시간 안에 다시 부르면 고른 대로 한다(자정을 넘겨도 센다). 등록하면 머지 게이트가 어차피 전체 시험을 도는 브랜치도 똑같이 묻는다. 시한 초과나 취소로 "
         "끝난 것은 세지 않는다. 머지 게이트, 배치, main 전체 시험은 건드리지 않는다",
         "select", (("ask", "막고 까닭을 적게 한다"), ("tell", "막지 않고 알리기만 한다"), ("off", "아무것도 하지 않는다")), "ask", None),
    # ---- 전체 시험의 때(이슈 #20816, 결정 20816.3·20816.5) ---- 독자는 `deployhold.wanted`. 2시간, 10분 간격, 세 번은 `deployhold` 의 상수다.
    Spec("gate.full_when", "pcpick", "머지와 배포를 돌리는 파일을 고친 관제소 머지의 전체 시험",
         "머지 워커, 배포 파일, DB 표를 고친 관제소 머지 요청이 전체 시험을 받는 때다. 머지 뒤로 두면 짧은 점검만 받고 바로 머지되고, main 의 전체 시험이 "
         "초록이거나 진 시험이 모두 다른 머지 탓으로 밝혀질 때까지 관제소 자동 배포를 멈춰 둔다. 손으로 하는 배포는 막지 않는다. 다른 저장소의 머지는 그대로다",
         "select", (("after", "머지 뒤에 돌고, 그 결과를 보고 배포한다"), ("before", "머지 전에 돈다")), "after", None),
    # ---- 게이트에 자리 내기(이슈 #20816) ---- 독자는 `merge_worker._room_wanted`. 훑는 간격과 문턱은 `gateroom` 의 상수다.
    Spec("gate.room", "pcpick", "머지 시험이 도는 동안 세션의 무거운 실행을 뒤로",
         "이 머신에서 머지 시험이 도는 동안, Claude 세션이 띄운 실행 가운데 CPU 를 많이 쓰는 것(브라우저 확인, 스크립트)에 머지 시험보다 적은 몫을 준다. "
         "멈추지는 않고, 머지 시험이 끝나면 제 속도로 돈다. Claude 와 사람이 터미널에서 띄운 것은 그대로다",
         "bool", (), "1", _is_one),
    # ---- 다른 PC 의 성능(이슈 #20559, 시안 판단 33) ---- 독자는 `perf_view.answer`. 재는 간격은 설정이 아니다(`pcs.FAST_S` 줄의 까닭).
    Spec("pc.procs", "pcperf", "다른 PC 의 프로세스",
         "성능 탭에서 다른 PC 를 고르면 그 PC 의 프로세스를 이 머신과 같은 표로 본다. 명령줄에서 비밀값 꼴인 글은 이 머신과 같은 규칙으로 가린다. "
         "안 보면 그 PC 를 훑지 않고, 그 자리에 관제소가 보낸 실행이 선다. 등록한 PC 모두에 함께 적용한다",
         "select", (("same", "이 머신과 똑같이 본다 (명령줄까지)"), ("off", "안 본다 (관제소가 보낸 실행만)")), "same", None),
    # ---- 사본 PC(이슈 #20676) ---- 독자는 `batch.console_copy`·`console_copy_tick`, `selfcheck`, `pc_view`. 늦음의 문턱은 `copystate` 상수다.
    Spec("copy.pc", "pccopy", "사본을 둘 PC",
         "고른 PC 에 10분마다 이 관제소의 사본을 둔다. 보내는 것은 이슈 DB, 첨부, 리포트, 대화 기록, 저장소의 모든 브랜치, 커밋 안 한 변경이다. "
         "그 PC 의 디스크를 여기서 이것들이 차지하는 만큼 쓴다. 그 PC 를 쓰는 사람은 대화 기록과 저장소를 읽을 수 있다. "
         "비밀값은 `bin/console-copy --secrets <PC>` 로 따로 놓는다",
         "select", (("", "없음"),), "", None, pick=PC_PICK),
    # ---- 화면 마킹(이슈 #20442, 결정 20442.1) ---- 독자는 `markbatch`. 담당자가 따로 있는 팀원 콘솔에서만 하는 일이 있다.
    # `mark.shot` 의 독자는 `inbox.mark_status` → `web/mark.js`(이슈 #20485 판 2).
    Spec("mark.to", "mark", "찍은 마크가 가는 곳",
         "팀원이 화면에 찍은 마크를 관제소 담당자에게 보낼지, 내 인박스에 담을지. 보내면 그림을 팀원 모두가 본다. 바꾸면 다음 마크부터다",
         "select", (("keeper", "관제소 담당자에게 저절로 보낸다"), ("inbox", "내 인박스에 담는다")), "keeper", None),
    Spec("mark.quiet", "mark", "저절로 보내기까지",
         "마지막으로 찍고 이만큼 지나면 모아 둔 마크를 보낸다. 마킹을 끄면 기다리지 않고 보낸다",
         "int", ((1, "1분"), (5, "5분"), (10, "10분"), (30, "30분")), 5, MARK_QUIET_RANGE),
    Spec("mark.portal", "mark", "팀 포털 마크 가져오기",
         "관제소 담당자의 콘솔이 팀 포털에 팀원이 찍은 마크를 이만큼마다 가져와 찍은 사람마다 받은 요청으로 세운다. 끄면 인박스의 단추로만 가져온다",
         "select", (("10", "10분마다"), ("30", "30분마다"), ("60", "60분마다"), ("0", "끔")), "10", None),
    # 공장값 `crop` 은 사용자 결정(2026-12-18, specs/2026-12-18-multishot-design.md 9절)
    Spec("mark.shot", "mark", "마킹 자리의 그림",
         "자리를 고르면 그 순간 화면을 찍어 마크에 붙인다. 고른 자리만 오릴지, 창 전체에 자리 테를 그릴지, 찍지 않고 받는 세션이 다시 찍게 할지",
         "select", (("crop", "고른 자리만 오린다"), ("ring", "창 전체에 자리 테를 그린다"), ("off", "찍지 않는다 — 세션이 선택자로 다시 찍는다")),
         "crop", None),
    # ---- 팀원 요청 · 답 초안 세션(이슈 #20494 판 3) ---- 사람마다 다르다. 독자는 `askdraft`(`offer_auto`·`build_argv`).
    Spec("ask.draft_mode", "ask", "답 초안을 쓰는 때",
         "팀원 요청에 답 초안 세션이 초안을 쓰는 때. 누를 때만이면 요청 줄의 단추를 눌러야 쓴다",
         "select", (("manual", "누를 때만"), ("picked", "고른 사람의 요청은 저절로"), ("auto", "요청이 오면 저절로")),
         "manual", None, "person"),
    Spec("ask.draft_from", "ask", "저절로 쓸 사람",
         "「고른 사람의 요청은 저절로」일 때 초안을 저절로 쓸 팀원의 로그인. 쉼표로 이어 적는다. 비면 아무것도 저절로 안 뜬다",
         "text", (), "", re.compile(r"^([A-Za-z0-9._-]+(,[A-Za-z0-9._-]+)*)?$"), "person"),
    Spec("ask.draft_model", "ask", "답 초안 세션 모델",
         "답 초안 세션이 쓰는 모델. "
         + FABLE_COST,
         "select", SHORT_MODEL_OPTIONS, "sonnet", None, "person", pick="short.model"),
    Spec("ask.draft_effort", "ask", "답 초안 세션 effort",
         "답 초안 세션의 effort. 「effort 기본」은 지정하지 않고 띄운다",
         "select", SESSION_EFFORT_OPTIONS, "-", None, "person", pick="short.effort"),
)

DRAFT_KEYS = ("ask.draft_model", "ask.draft_effort")        # 짧은 부름 가운데 API 의 일꾼도 하는 것(이슈 #20731)

# Claude 를 안 쓰는 관제소(`driver.uses_claude`)에서 설정 화면이 감춘 줄로 그리고 찾기에서 빼는 칸(이슈 #20632). 세션을 띄우는 칸은
# 켠 구동기의 목록을 보이므로(`options_of`) 여기 들지 않는다.
CLAUDE_KEYS = frozenset((
    "launch.acct_floor", "launch.limit_wake", "launch.limit_wake_batch", "launch.pace_room", "ask.draft_model", "ask.draft_effort",
    *(s.key for s in SPECS if s.key.startswith(("subagent.model_", "subagent.effort_", "brief.", "triage.")))))

_BY_KEY = {s.key: s for s in SPECS}
assert len(_BY_KEY) == len(SPECS), "설정 키 중복"
assert {s.group for s in SPECS} <= {g for g, _t in GROUPS}, "등재 안 된 그룹"

# ---- 플러그인 설정 자리(⑥, 판 G) ----
# 플러그인은 `reg.setting(spec, group=None)` 으로 칸을 더한다. `group` 은 `spec.group` 이 GROUPS 에
# 없을 때 주는 `(그룹 id, 화면 제목)` 이다. 넣기는 모듈 전역 `SPECS`·`_BY_KEY`·`GROUPS` 를 새 값으로
# 갈아 끼운다 — 이 모듈의 함수와 `settings_page` 는 부를 때 전역을 읽으므로 부분 갱신이 없다.
# 플러그인 칸은 핵심 칸 뒤, 플러그인 그룹은 핵심 그룹 뒤에 선다.
KINDS = ("select", "int", "bool", "text", "secret")


def check_specs(entries):
    """플러그인 설정 묶음 `[(spec, group)]` 을 넣지 않고 잰다. 안 되면 ValueError.
    키 겹침(핵심·이미 실린 플러그인·묶음 안), 등재 안 된 그룹, `KINDS` 밖 kind 를 거절한다."""
    keys_ = set(_BY_KEY)
    groups = dict(GROUPS)
    for spec_, group in entries:
        if not isinstance(spec_, Spec):
            raise ValueError(f"설정 항목은 defaults.Spec 이어야 한다: {spec_!r}")
        if spec_.key in keys_:
            raise ValueError(f"설정 키가 겹친다: {spec_.key}")
        if spec_.kind not in KINDS:
            raise ValueError(f"{spec_.key}: 모르는 kind {spec_.kind!r} — {KINDS}")
        if spec_.kind in ("select", "int") and not spec_.options:
            raise ValueError(f"{spec_.key}: {spec_.kind} 는 선택지가 있어야 한다")
        if spec_.kind == "int" and not (spec_.validate is None or _is_span(spec_.validate)):
            raise ValueError(f"{spec_.key}: int 의 validate 는 None 이거나 비지 않은 range 여야 한다")
        if spec_.kind == "bool" and not callable(spec_.validate):
            raise ValueError(f"{spec_.key}: bool 은 진리 함수(validate)가 있어야 한다")
        if spec_.kind in ("text", "secret") and not hasattr(spec_.validate, "fullmatch"):
            raise ValueError(f"{spec_.key}: {spec_.kind} 는 정규식(validate)이 있어야 한다")
        if spec_.pick and (spec_.pick not in (*PICKS, MADE_PICK) or spec_.kind != "select"):
            raise ValueError(f"{spec_.key}: pick 은 select 칸의 {(*PICKS, MADE_PICK)} 중 하나여야 한다: {spec_.pick!r}")
        if spec_.pick == MADE_PICK and not callable(spec_.validate):
            raise ValueError(f"{spec_.key}: pick 이 {MADE_PICK!r} 면 보기를 내는 함수(validate)가 있어야 한다")
        if spec_.scope not in ("team", "person"):
            raise ValueError(f"{spec_.key}: scope 는 team·person 중 하나여야 한다: {spec_.scope!r}")
        if group is not None:
            if not (isinstance(group, tuple) and len(group) == 2
                    and all(isinstance(g, str) and g for g in group)):
                raise ValueError(f"{spec_.key}: 그룹은 (id, 제목) 이어야 한다: {group!r}")
            gid, title = group
            if gid != spec_.group:
                raise ValueError(f"{spec_.key}: 그룹 id 가 spec.group 과 다르다: {gid!r}")
            if groups.get(gid, title) != title:
                raise ValueError(f"{spec_.key}: 그룹 {gid!r} 의 제목이 이미 {groups[gid]!r} 이다")
            groups[gid] = title
        if spec_.group not in groups:
            raise ValueError(f"{spec_.key}: 등재 안 된 그룹 {spec_.group!r} — 그룹을 함께 줘라")
        keys_.add(spec_.key)


def add_specs(entries):
    """검사를 통과한 `[(spec, group)]` 을 넣는다 — 전역 셋을 새 값으로 갈아 끼운다."""
    global SPECS, _BY_KEY, GROUPS
    groups = list(GROUPS)
    for spec_, group in entries:
        if group is not None and group[0] not in {g for g, _t in groups}:
            groups.append(tuple(group))
    SPECS = SPECS + tuple(spec_ for spec_, _group in entries)
    _BY_KEY = {s.key: s for s in SPECS}
    GROUPS = tuple(groups)


def spec(key):
    return _BY_KEY[key]


def keys(group=None):
    return tuple(s.key for s in SPECS if group is None or s.group == group)


def form_name(key):
    """폼 필드명 — `.` 은 폼 이름으로 어색하고 JS 에서 `.` 접근이 꼬인다."""
    return key.replace(".", "_")


def choices(key):
    """select·int 의 적어 둔 선택지 값(라벨 제외) — 세션을 띄우는 칸은 다른 구동기의 값도 받으니 `accepts` 로 묻는다."""
    return tuple(v for v, _label in _BY_KEY[key].options)


def effort_key(model_key):
    """모델 칸의 짝 effort 칸 — 키 끝마디의 `model` 이 `effort` 다."""
    head, dot, tail = model_key.rpartition(".")
    return head + dot + tail.replace("model", "effort", 1)


def effort_model(key):
    """effort 칸의 짝 모델 칸 — `effort_key` 의 거꾸로."""
    head, dot, tail = key.rpartition(".")
    return head + dot + tail.replace("effort", "model", 1)


def form_options(options, names):
    """고르는 칸의 보기 — 켠 구동기들의 목록(`names`)이다. 거기 든 Claude 의 보기(`options`)는 그 차례와 이름으로 앞에 서고, 모델이나
    effort 이름이 아닌 보기(「-」 지정 안 함·빈 값·물려받기)는 구동기와 무관해 늘 둔다."""
    have = {v for v, _label in options}
    return [*(o for o in options if o[0] in ("-", "", INHERIT) or o[0] in names), *((v, v) for v in names if v not in have)]


SESSION_PICKS = ("session.model", "session.effort")


def _pick_names(pick, conn):
    import driver
    return (driver.model_names if pick == "session.model" else driver.effort_names)(conn)


def copy_pc_names(conn=None):
    """사본을 둘 수 있는 PC 이름 — 등록한 것 가운데 이 머신(`local`)이 아닌 것."""
    import pcs
    rows = pcs.rows_from_db() if conn is None else pcs.rows(conn)
    return [r["name"] for r in rows if r["ssh"] != "local"]


def session_options(conn=None):
    """보기가 때마다 다른 칸(`pick` 이 `session.*` 이거나 `PC_PICK`·`MADE_PICK`)의 `{키: 보기}` — 여러 칸을 그리는 화면이 갈래마다 한 번만 묻게 한다."""
    names = {p: _pick_names(p, conn) for p in SESSION_PICKS}
    out = {s.key: tuple(form_options(s.options, names[s.pick])) for s in SPECS if s.pick in names}
    out.update({s.key: options_of(s, conn) for s in SPECS if s.pick in (PC_PICK, MADE_PICK)})
    out.update(_draft_options(conn))
    return out


def _draft_options(conn=None):
    """답 초안 두 칸의 `{키: 보기}` — 일꾼을 가진 API 구동기를 안 켰으면 빈 것이다(적어 둔 보기 그대로다)."""
    import driver
    m = driver.workers(conn)
    if m is None:
        return {}
    claude = driver.CLAUDE in driver.enabled(conn)
    out = {}
    for key, names in zip(DRAFT_KEYS, (m.names, m.efforts)):
        own = _BY_KEY[key].options
        out[key] = tuple(form_options(own, (*(v for v, _l in own), *names) if claude else names))
    return out


# Claude 를 안 쓰는 관제소(`driver.uses_claude` 가 거짓)의 도움말(이슈 #20731) — 화면의 담당 값과 단추 글이 「세션」이라 도움말도 그 말로 선다.
_HELP_SESSION = {
    "launch.queue_cap": (("담당 클로드·칩 바로가능", "담당 세션·칩 바로가능"), ("담당을 클로드로 정한", "담당을 세션으로 정한")),
    "issue.owner": (("「클로드에게」 버튼이", "「세션에 맡기고 담기」 버튼이"),),
}


def help_of(s, claude=True):
    """칸의 도움말 — `claude` 가 거짓이면 그 관제소에 없는 「클로드」를 「세션」으로 바꾼 글이다."""
    text = s.help
    for old, new in () if claude else _HELP_SESSION.get(s.key, ()):
        text = text.replace(old, new)
    return text


def options_of(s, conn=None):
    """칸에 보일 보기 `((값, 라벨), …)` — 세션을 띄우는 칸(`pick` 이 `session.*`)은 켠 구동기의 목록이고 나머지는 `s.options` 다."""
    if s.key in DRAFT_KEYS:
        return _draft_options(conn).get(s.key, s.options)
    if s.key == "issue.owner":
        labels = tracker.owner_labels(conn)
        return tuple((v, labels.get(v, v)) for v, _label in s.options)
    if s.pick == PC_PICK:
        return (*s.options, *((n, n) for n in copy_pc_names(conn)))
    if s.pick == MADE_PICK:
        try:
            return (*s.options, *s.validate())
        except Exception as e:  # noqa: BLE001 — 플러그인 하나가 설정 화면을 세우지 않는다
            print(f"[defaults] {s.key}: 보기를 못 냈다 — {type(e).__name__}: {e}", file=sys.stderr)
            return s.options
    if s.pick not in SESSION_PICKS:
        return s.options
    return tuple(form_options(s.options, _pick_names(s.pick, conn)))


def with_value(s, options, *values):
    """보기에 없는 값을 끝에 더한 보기. 안 더하면 Claude 를 끈 관제소의 `opus` 같은 지금 값 대신 첫 보기가 골라진 채 서고, 저장할 때
    그것이 실린다."""
    have, labels, out = {v for v, _label in options}, dict(s.options), tuple(options)
    for v in dict.fromkeys(values):
        if v not in have:
            word = {PC_PICK: "등록 안 된 PC: ", MADE_PICK: "목록에 없다: "}.get(s.pick, "")
            out += ((v, labels.get(v, f"{word}{v}")),)
    return out


def _option_ok(s, raw):
    """select 칸이 받는 값인가. 세션을 띄우는 칸은 실린 다른 구동기의 값도 받는다 — 보기 밖일 때만 물어, 흔한 길에서 플러그인을 안
    싣는다. 플러그인이 내려가면 저장된 값은 그대로 있고 읽는 값만 공장값이다."""
    if raw in tuple(o for o, _l in s.options):
        return True
    if s.pick == PC_PICK:
        return bool(_PC_NAME.fullmatch(raw or ""))
    if s.pick == MADE_PICK:
        return bool(raw) and len(raw) <= _MADE_MAX and raw.isprintable() and raw == raw.strip()
    if not raw or s.pick not in SESSION_PICKS and s.key not in DRAFT_KEYS:
        return False
    import driver
    return driver.model_ok(raw) if s.pick.endswith(".model") else driver.effort_ok(raw)


def _is_span(v):
    return isinstance(v, range) and len(v) > 0


def bounds(key):
    """int 칸의 받는 폭 `(최소, 최대, 걸음)` — 폭이 없는 칸(선택지만 받는 옛 꼴)은 None."""
    return spec_bounds(_BY_KEY[key])


def spec_bounds(s):
    """`bounds` 의 Spec 판 — 레지스트리에 안 실린 칸(화면 시험의 가짜 칸)도 잰다."""
    if s.kind != "int" or not _is_span(s.validate):
        return None
    return s.validate[0], s.validate[-1], s.validate.step


def _int_ok_spec(s, v):
    return v in s.validate if _is_span(s.validate) else v in tuple(o for o, _l in s.options)


def _int_ok(key, v):
    return _int_ok_spec(_BY_KEY[key], v)


def _int_of(raw):
    """십진 정수 글 → int, 아니면 None. `int()` 가 받는 꼴(밑줄 `1_0`·전각 숫자)은 받지 않는다 — 화면에 적은 글이 곧 값이다."""
    t = (raw or "").strip() if isinstance(raw, str) else str(raw) if isinstance(raw, int) else ""
    return int(t) if re.fullmatch(r"-?[0-9]{1,9}", t) else None


def reject(key, raw):
    """저장 게이트(`accepts`)가 이 raw 를 거절하는 까닭 한 줄 — 받으면 빈 글. 설정 화면이 그 칸 옆에 그대로 보인다
    (이슈 #20252). int 는 무엇이 틀렸는지(수가 아님·폭 밖·걸음 밖)를 폭과 함께 말한다."""
    s = _BY_KEY[key]
    if s.kind == "int":
        v = _int_of(raw)
        b = bounds(key)
        if b is None:
            if v is None or v not in choices(key):
                return "고를 수 있는 값이 아니다 — " + ", ".join(str(c) for c in choices(key)) + " 가운데 하나"
            return ""
        lo, hi, step = b
        span = f"{lo}~{hi}" + (f", {step}씩" if step != 1 else "")
        if v is None:
            return f"정수가 아니다 — {span} 사이의 수를 적는다" if (raw or "").strip() else f"비었다 — {span} 사이의 수를 적는다"
        if v < lo or v > hi:
            return f"받는 폭 밖이다({v}) — {span} 사이의 수를 적는다"
        if v not in s.validate:
            return f"걸음에 안 맞는다({v}) — {span}"
        return ""
    if s.kind == "select":
        return "" if _option_ok(s, raw) else "고를 수 있는 값이 아니다"
    if s.kind in ("text", "secret"):
        return "" if raw is not None and s.validate.fullmatch(raw) is not None else "꼴이 맞지 않는다"
    return ""


def accepts(key, raw):
    """저장 게이트 — 이 raw 를 그대로 써도 되나. bool 은 저장 쪽이 "1"/"0" 으로
    정규화해 쓰므로 여기선 항상 True. int 는 폭(`validate` 의 range)이 있으면 폭 안의 수, 없으면 선택지 안의 수다."""
    return accepts_spec(_BY_KEY[key], raw)


def accepts_spec(s, raw):
    """`accepts` 의 Spec 판 — 표에 안 실린 항목도 잰다."""
    if s.kind == "select":
        return _option_ok(s, raw)
    if s.kind == "int":
        v = _int_of(raw)
        return v is not None and _int_ok_spec(s, v)
    if s.kind in ("text", "secret"):
        return raw is not None and s.validate.fullmatch(raw) is not None
    return True


def coerce_spec(s, raw):
    """저장 문자열(또는 None) → 독자가 쓰는 값. 순수 함수. `coerce` 의 Spec 판 — 표에 안 실린 항목(플러그인 설정)도 잰다.

    select: 목록 밖(`_option_ok`)은 **설정된 기본**(공장값)으로. int: 그 키의 폭(없으면 선택지) 밖이면
    공장값(`launch.ctx_max` 에선 `parse_ctx` 와 같다). bool: 키별 진리 함수
    (overlay 만 '명시 "0" 이어야 꺼짐'). text: 정규식 밖은 공장값 — 저장
    게이트(`accepts`)가 막지만 CLI·옛 행이 남긴 값을 독자가 그대로 믿지
    않는다."""
    if s.kind == "select":
        return raw if _option_ok(s, raw) else s.default
    if s.kind == "int":
        # 그 키의 선택지로 잰다(이슈 #768) — `parse_ctx` 는 컨텍스트 목록
        # (CTX_CHOICES)만 알아서, 컨텍스트가 아닌 int 칸(판 밖 발사 동시
        # 상한 1~4)을 그걸로 재면 저장값이 무엇이든 공장값으로 접힌다.
        # `launch.ctx_max` 는 폭이 곧 CTX_RANGE 라 결과가 같다. 폭이 있으면 선택지 밖 수도 받는다(이슈 #20252).
        try:
            v = int(raw)
        except (TypeError, ValueError):
            return s.default
        return v if _int_ok_spec(s, v) else s.default
    if s.kind == "bool":
        return s.validate(s.default if raw is None else raw)
    if s.kind in ("text", "secret"):
        return raw if raw is not None and s.validate.fullmatch(raw) is not None else s.default
    raise ValueError(f"알 수 없는 kind: {s.kind!r}")


def coerce(key, raw):
    """`coerce_spec` 의 키 판 — 표에 실린 항목."""
    return coerce_spec(_BY_KEY[key], raw)


# ---- 값의 차례 — 잠금 > 내 값 > 팀 기본값 > 공장값(이슈 #20575, 설계 7.1·7.4) ----
# 팀 값 사본 `team.srv.cs.<키>`(JSON `{"value","mode","by","at","seq"}`)는 팀 일지 적용이 쓴다. `mode` 는 `default`·`lock`,
# 풀린 자리는 `""` 표지로 남아 있다(옛 일지가 되살리지 못하게). `team.own.<키>`(값 `1`)는 사람이 손으로 고른 칸의 표지다.
# 이 차례가 사는 곳은 여기 `resolve_spec` 하나와, 별도 프로세스라 따로 두는 `claude-plugin/hooks/subagent-model.py` 뿐이다.
TEAM_PREFIX = "team.srv.cs."
OWN_PREFIX = "team.own."

Resolved = namedtuple("Resolved", "value raw src team own")
# value 독자가 쓰는 값 · raw 그 저장 글 · src "lock"|"own"|"team"|"factory" · team 사본 `{"value","mode","by","at"}`
# (꼴 밖·풀림이면 None) · own 내 값이 있으면 그 행의 저장 글(잠겨도 준다), 아니면 None.


class Locked(Exception):
    """팀이 잠근 칸에 쓰려 했다."""

    def __init__(self, key):
        super().__init__(f"팀이 잠근 칸이다: {key}")
        self.key = key


def per_console(s):
    """팀이 내려 줄 수 없는 칸 — 비밀값, 이름이 관제소마다 다른 고르기(PC, 보기를 함수가 내는 칸), 관제소마다 따로 정해야 하는 칸(`LOCAL_ONLY`). PC 고르기가 팀 값으로
    잠기면 그 이름의 PC 가 없는 팀원은 끌 수 없는 알림을 받는다."""
    return s.kind == "secret" or s.pick in (PC_PICK, MADE_PICK) or s.key in LOCAL_ONLY


def team_accepts(s, raw):
    """팀 사본의 값이 이 칸에 들어갈 수 있나. 팀이 못 내려 주는 칸(`per_console`)은 늘 거짓, 나머지는 `well_formed` 다."""
    return not per_console(s) and well_formed(s, raw)


def well_formed(s, raw):
    """저장된 글이 이 칸의 꼴인가. 켬·끔은 `0`·`1` 만(`accepts` 가 늘 참이라 따로 — 엉뚱한 글이 「끔」으로 잠기지 않게),
    나머지는 저장 게이트와 같다."""
    if not isinstance(raw, str):
        return False
    if s.kind == "bool":
        return raw in ("0", "1")
    return accepts_spec(s, raw)


def _team_of(s, text):
    """사본 행의 글 → 쓸 수 있는 팀 값 `{"value","mode","by","at"}`, 아니면 None(없음·깨진 JSON·풀린 자리·꼴 밖)."""
    if not text:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    mode, value = d.get("mode"), d.get("value")
    if mode not in ("default", "lock") or not team_accepts(s, value):
        return None
    return {"value": value, "mode": mode, "by": d.get("by") or "", "at": d.get("at") or ""}


def _resolve_rows(s, row, team_text, marked):
    """행 셋(값 행의 글·사본 글·내 값 표지 유무)에서 차례대로 값을 정한다 — 순수 함수, 읽기는 부른 쪽 몫."""
    team = _team_of(s, team_text)
    # 내 값: 행이 있고 (표지가 있거나 공장값과 다르다). 표지 없이 공장값과 같은 옛 행은 저장 단추가 쓴 것일 수 있어 내 값이 아니다.
    mine = row is not None and (marked or coerce_spec(s, row) != coerce_spec(s, s.default))
    own = row if mine else None
    if team is not None and team["mode"] == "lock":
        return Resolved(coerce_spec(s, team["value"]), team["value"], "lock", team, own)
    if mine:
        return Resolved(coerce_spec(s, row), row, "own", team, own)
    if team is not None:
        return Resolved(coerce_spec(s, team["value"]), team["value"], "team", team, own)
    if row is not None:
        return Resolved(coerce_spec(s, row), row, "factory", team, own)
    return Resolved(coerce_spec(s, s.default), str(s.default), "factory", team, own)


def resolve_spec(conn, s, user=None):
    """`resolve` 의 Spec 판 — 표에 안 실린 항목(플러그인 설정·화면 시험의 가짜 칸)도 잰다. 읽기는 SQL 한 번이다.
    사람 설정 칸도 같은 `setting` 표다(`people.pref_get`)라 `user` 는 받기만 한다."""
    keys_ = (s.key, TEAM_PREFIX + s.key, OWN_PREFIX + s.key)
    rows = {r[0]: r[1] for r in conn.execute(
        "SELECT key, value FROM setting WHERE key IN (?,?,?)", keys_)}
    return _resolve_rows(s, rows.get(keys_[0]), rows.get(keys_[1]), keys_[2] in rows)


def resolve(conn, key, user=None):
    """한 칸의 값과 어디서 왔는지(`Resolved`). 표에 없는 키는 KeyError."""
    return resolve_spec(conn, _BY_KEY[key], user)


def raw(conn, key, user=None):
    """이긴 쪽의 저장 글 — 저장 글을 직접 읽던 독자(`merge.auto` 등)가 쓴다."""
    return resolve(conn, key, user).raw


def is_locked(conn, key):
    """팀이 이 칸을 잠갔나 — 쓸 수 있는 잠금 사본이 있을 때만 참."""
    r = conn.execute("SELECT value FROM setting WHERE key=?", (TEAM_PREFIX + key,)).fetchone()
    t = _team_of(_BY_KEY[key], r[0] if r else None)
    return t is not None and t["mode"] == "lock"


def said_since(conn, key):
    """`key` 를 쓰는 동안 두르는 것 — 「시킨 말 처리 확인」이면 켠 때를 남긴다(`said.gate_write`, 이슈 #20836), 다른 칸이면 아무것도 안 한다."""
    if key != "said.gate":
        return contextlib.nullcontext()
    import said    # 함수 안 — said 가 이 모듈을 부른다
    return said.gate_write(conn)


AFTER = []      # 설정 한 칸을 쓴 뒤 부르는 것 — `fn(키)`. 이 프로세스에서 쓴 것만 안다. 커밋한 뒤라 읽으면 새 값이다(`termdoor` 가 셸에 알린다)


def _after(key):
    for fn in AFTER:
        try:
            fn(key)
        except Exception:  # noqa: BLE001 — 이미 저장됐다. 알리기가 터져도 저장은 된 것이다
            traceback.print_exc()


def put(conn, key, raw, user=None):
    """설정 값을 쓰는 길 하나 — 값 행과 「내가 고른 칸」 표지 `team.own.<키>` 를 한 커밋으로 쓴다. 잠긴 칸이면 `Locked`
    (아무 행도 안 바뀐다). 값이 공장값과 같아도 표지가 있어 내 값이다(설계 7.4). 값의 꼴 검사는 부르는 쪽(`accepts`) 몫이다."""
    _BY_KEY[key]    # 모르는 키는 KeyError
    if is_locked(conn, key):
        raise Locked(key)
    now = tracker._now()
    seen = view.shot(conn) if key in view.KEYS else None
    import settle    # 함수 안 — settle 이 이 모듈을 부른다
    kind = settle.kind_of(key)
    was = kind and get(conn, key)
    up = ("INSERT INTO setting(key,value,updated) VALUES(?,?,?) "
          "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated")
    with said_since(conn, key):
        conn.execute(up, (key, str(raw), now))
        conn.execute(up, (OWN_PREFIX + key, "1", now))
    if kind:
        settle.stamp_on(conn, kind, was)     # 꺼진 종류를 켠 때를 남긴다(이슈 #20794)
    if seen:
        view.settle(conn, seen)
    conn.commit()
    _after(key)


def follow_team(conn, key, user=None):
    """「팀 기본값 따르기」 — 값 행과 표지를 함께 지운다. 잠긴 칸이면 `Locked`. 보기 칸이면 지운 때를 남긴다(`view.settle`) — 안 남기면
    브라우저가 기기 사본의 내 값을 계속 쓴다."""
    _BY_KEY[key]
    if is_locked(conn, key):
        raise Locked(key)
    seen = view.shot(conn) if key in view.KEYS else None
    import settle    # 함수 안 — settle 이 이 모듈을 부른다
    kind = settle.kind_of(key)
    was = kind and get(conn, key)
    with said_since(conn, key):
        gone = conn.execute("DELETE FROM setting WHERE key IN (?,?)", (key, OWN_PREFIX + key)).rowcount
    if seen:
        if gone:
            view.keep_known(conn, [key], seen[0])       # 안 적으면 오래 안 연 기기가 옛 값을 다시 내 값으로 올린다
        view.settle(conn, seen, moved=gone > 0)
    if kind:
        settle.stamp_on(conn, kind, was)
    conn.commit()
    _after(key)


def sweep_legacy(conn):
    """표지(`team.own.<키>`)가 없는 옛 칸 행을 가른다(이슈 #20509) → 지운 키 목록. 보이는 값은 어느 쪽이든 그대로다.

    - 지금 공장값과 같은 행은 지운다. 이미 내 값이 아니라(`_resolve_rows`) 다음에 공장값이 바뀌면 따라간다.
    - 공장값과 다른 행은 사람이 고른 값이라 표지를 단다. 안 달면 뒤의 판에서 공장값이 그 값과 같아지는 순간 위의 행이 되어 지워지고,
      공장값이 또 바뀔 때 고른 값이 말없이 바뀐다. 단 것은 돌려주는 목록에 없다.

    비밀값과 꼴이 틀린 옛 값(이미 공장값으로 읽힌다)은 건드리지 않는다. 보기 칸을 지우면
    `view.settle` 이 때(`at`)를 그대로 지키고(앞으로 보내면 기기가 아직 못 보낸 보기 값을 공장값이 덮는다) `view.keep_known` 이 값이
    있던 키임을 남긴다. 표지는 `at` 에 들지 않는다.

    읽기와 쓰기는 쓰기 자물쇠 하나 안이다 — 사이에 다른 프로세스가 저장한 값을 지우지 않게. 부른 쪽이 이미 트랜잭션 안이면 거기에 얹고
    커밋과 되돌리기도 부른 쪽 몫이다."""
    outer = conn.in_transaction
    if not outer:
        conn.execute("BEGIN IMMEDIATE")
    try:
        rows = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM setting")}
        old = [s for s in SPECS if s.key in rows and OWN_PREFIX + s.key not in rows and s.kind != "secret" and well_formed(s, rows[s.key])]
        gone = [s.key for s in old if coerce_spec(s, rows[s.key]) == coerce_spec(s, s.default)]
        now = tracker._now()
        conn.executemany("INSERT INTO setting(key,value,updated) VALUES(?,'1',?)",
                         [(OWN_PREFIX + s.key, now) for s in old if s.key not in gone])
        views = [k for k in gone if k in view.KEYS]
        seen = view.shot(conn) if views else None
        conn.executemany("DELETE FROM setting WHERE key=?", [(k,) for k in gone])
        if views:
            view.keep_known(conn, views, seen[0])
            view.settle(conn, seen)
        if not outer:
            conn.commit()
    finally:
        if not outer and conn.in_transaction:
            conn.rollback()
    return gone


def get(conn, key, user=None):
    """현재 값(차례는 `resolve_spec`). `scope="person"` 키는 `user`(사람 id 나 `.user_id` 를 가진 주체)의 값이다 —
    개인 모드는 사람을 가리지 않고 `setting` 표를 읽는다(`people.pref_get`). 팀 값이 하나도 없으면 오늘과 같다."""
    return resolve(conn, key, user).value


def get_or_factory(key, conn=None):
    """`get` 인데 못 읽으면 공장값 — 설정 하나 때문에 짧은 부름이 지면 안 된다. `conn` 이 없으면 열고 닫는다."""
    try:
        if conn is not None:
            return get(conn, key)
        with contextlib.closing(tracker.connect()) as own:
            return get(own, key)
    except Exception:  # noqa: BLE001 — 잠긴 DB, 깨진 파일
        traceback.print_exc()
        return factory()[key]


def _prefix_end(prefix):
    return prefix[:-1] + chr(ord(prefix[-1]) + 1)


def resolve_all(conn, group=None):
    """그룹(또는 전체)의 `{키: Resolved}` — 행이 없는 키는 공장값. 키는 전체 이름. 값 행·사본·표지 행을 SQL 한 번으로 읽는다
    (`LIKE` 대신 범위 비교)."""
    specs = [s for s in SPECS if group is None or s.group == group]
    if not specs:
        return {}
    ks = [s.key for s in specs]
    sql = ("SELECT key, value FROM setting WHERE key IN (" + ",".join("?" * len(ks)) + ")"
           " OR (key >= ? AND key < ?) OR (key >= ? AND key < ?)")
    args = ks + [TEAM_PREFIX, _prefix_end(TEAM_PREFIX), OWN_PREFIX, _prefix_end(OWN_PREFIX)]
    rows = {r[0]: r[1] for r in conn.execute(sql, args)}
    return {s.key: _resolve_rows(s, rows.get(s.key), rows.get(TEAM_PREFIX + s.key), OWN_PREFIX + s.key in rows) for s in specs}


def load(conn, group=None, user=None):
    """그룹(또는 전체)의 현재 값(`resolve_all`). `user` 는 사람 설정 키의 사람."""
    return {k: r.value for k, r in resolve_all(conn, group).items()}


def factory(group=None):
    """행이 하나도 없을 때의 값 — 오늘 동작과 바이트 동일해야 하는 그 값."""
    return {k: coerce(k, _BY_KEY[k].default) for k in keys(group)}
