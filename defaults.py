"""설정 레지스트리 — **설정 가능한 기본값의 SOT 는 `SPECS` 하나**(이슈 #240 C).

발사 폼 기본값이 렌더(`issues._session_launch_card`)·파싱(`handle_session_launch`)
·승계(`_auto_launch`) 세 곳에 리터럴로 흩어져 있었고, 빠른등록은
`tracker.create` 시그니처 기본값만 썼다. `/settings` 에 설정할 값이 3개뿐이라
기본값을 바꾸려면 코드를 고쳐야 했다. 이제 화면(`settings_page`)은 이 표를
순회해 렌더·저장만 하고, 판정은 `coerce` 한 곳이다.

계약 세 줄:
- **행이 없으면 공장값이 오늘 동작과 바이트 동일**하다(발사 프롬프트·
  `run_claude` kwargs 불변) — `tests/test_defaults.py` 가 `inspect.signature(
  tracker.create)` 와 대조한다.
- **기존 키의 주인 판정은 안 건드린다** — merge.auto 는 merge_queue 가, cal 둘
  (cal.view·cal.overlay_personal)은 google 플러그인이 판정한다(판 G 가 그 칸을
  플러그인 설정 자리로 옮겼다). 여기 `coerce` 는 그 판정과 **동치**여야 하고(raw ∈
  {"","0","1"} 전수), 어긋나면 같은 테스트가 잡는다. overlay 의 '명시 "0" 이어야
  꺼짐'(tracker.setting_get 주석)이 bool 판정을 키마다 갈라 둔 이유다.
- import 는 `tracker`·`claude_run`·`people` 까지(셋 다 `config` 와 `tracker` 만 끌어온다) —
  `issues`·`dispatch` 는 **금지**(순환·무게).

Spec = (key, group, label, help, kind, options, default, validate)
- kind ∈ select · int · bool · text · secret(text 와 같은 검증이고, 화면은 값을 다시 보이지 않는다 —
  끝 4자만 보이고 빈 제출은 「그대로」다).
- scope ∈ team(기본) · person — 사람 칸은 `people.PERSON_KEYS` 와 같아야 한다.
- options: select·int 는 `(값, 라벨)` 튜플(int 는 값이 int). bool·text 는 ().
- default: 저장 문자열 그대로(int 도 int 로 둔다 — coerce 가 돌려주는 형).
- validate: text 는 정규식(전체 일치), bool 은 raw→bool 진리 함수. 그 밖엔 None.

API: `spec(key)` · `form_name(key)`(`.`→`_`) · `coerce(key, raw)`(순수) ·
`accepts(key, raw)`(저장 게이트) · `get(conn, key)` · `load(conn, group=None)` ·
`factory(group=None)`. `load`/`factory` 는 **전체 키 이름**을 키로 하는 dict 다
(`d["launch.model"]`) — 그룹 접두를 벗기면 독자 쪽 grep 그물(모든 키에 독자가
있다)이 키 문자열을 못 찾는다.
"""
import re
from collections import namedtuple

import claude_run
import people
import tracker

# `scope` — 「team」은 모두가 같은 값(`setting` 표), 「person」은 사람마다(`people.pref_*`; 개인 모드는 같은 `setting` 표).
# `team_only` — 팀 모드에서만 뜻이 있는 칸(개인 모드엔 화면에도 저장에도 없다 — 개인 모드 응답이 그대로여야 한다).
Spec = namedtuple("Spec", "key group label help kind options default validate scope team_only",
                  defaults=("team", False))

# 그룹 id → 화면 카드 제목. 순서가 곧 화면 순서.
GROUPS = (("ui", "화면·동작"),
          ("launch", "세션 발사 기본값"),
          ("issue", "이슈 등록 기본값"),
          ("steward", "이슈 정리"),
          ("dispose", "위임 처분"),
          ("notify", "알림"))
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

# 권한 모드 select(이슈 #197) — 허용 값의 SOT 는 claude_run.PERM_MODES(CLI 계약).
# '-' = 지정 안 함. plan 은 "이 이슈는 설계까지만" 의 표기이자 강제다 — 세션이
# 계획서를 내고 승인 대기(blocked)에서 멈추고, 그 blocked 가 기존 알림 경로를
# 탄다. skip_perms 체크와는 상호 배타(핸들러가 plan 을 우선해 체크를 끈다).
SESSION_PERM_OPTIONS = (("-", "권한 모드 기본"),
                        ("plan", "plan — 설계까지만(계획 승인 대기에서 멈춤)"))
SESSION_PERM_MODES = tuple(v for v, _label in SESSION_PERM_OPTIONS)
assert set(SESSION_PERM_MODES) - {"-"} == set(claude_run.PERM_MODES)

# 발사 방향 select(이슈 #660) — 이 이슈를 맡을 세션이 **어디까지 하고 멈추나**.
# perm_mode 와는 다른 축이다: perm_mode 는 도구 제약(plan 이면 편집이 막힌다),
# 이쪽은 의도다. 종전엔 의도를 고르는 자리가 없어 프롬프트 머리말·지침이 늘
# "처리하고 issue-close 로 닫아라" 였고, plan 으로 띄워도 followup_block 꼬리만
# 설계로 바뀌어 앞뒤가 어긋났다. 'do' 가 공장값이라 안 고르면 종전 프롬프트와
# 바이트 동일하다(전문 등가 테스트 계약 유지).
SESSION_MODE_OPTIONS = (
    ("do", "처리 — 끝까지 하고 닫는다"),
    ("design", "설계까지 — 접근안 내고 멈춘다(이슈 안 닫음)"),
    ("probe", "조사만 — 파악·진단, 코드 0줄(이슈 안 닫음)"))
SESSION_MODES = tuple(v for v, _label in SESSION_MODE_OPTIONS)

# 컨텍스트 상한 옵션(기본 70 — 이슈 #30 추가요건). select 값 목록과 서버 검증이
# 같은 상수를 쓴다(SESSION_MODELS 와 같은 논거). **목록 밖 값은 저장해도 공장값
# 70 으로 떨어진다**(parse_ctx) — 새 값은 DB 가 아니라 여기에 먼저 넣어라. 25 는
# 2026-09-15 설정 기본을 30→25 로 내리며 추가했다(10% 단위의 유일한 예외).
CTX_CHOICES = (25, 30, 40, 50, 60, 70, 80, 90)
CTX_DEFAULT = 70

# 판 밖 발사 동시 상한 선택지(이슈 #768) — 살아 있는 판 밖 발사 세션 수의 상한.
# 기본 2 는 #703 큐 상한과 같은 크기다(부하일 머지 게이트 실패는 경합이었다).
SPAWN_CAP_CHOICES = (1, 2, 3, 4)

# 승인 대기열 동시 상한(이슈 #914 spec 4.3) — 0 은 자동 발사 끔. 판 밖 발사의
# `launch.spawn_cap` 과 따로 센다(합쳐 최대 5+4 가 아니라 기본 3+2).
QUEUE_CAP_CHOICES = (0, 1, 2, 3, 4, 5)

# 관리인 하루 상한(이슈 #914 spec 5.2) — 승인·닫기·병합·선행 합계.
STEWARD_CAP_CHOICES = (10, 20, 30, 40, 50, 60)

# 위임 처분 하루 상한(이슈 #1963) — 관제소 전체와 발견처 이슈당. 이슈 정리자 상한(30)보다 낮게 시작한다
# (11-01 이후 판 밖 등록 결정 157건/19일 ≈ 하루 8건).
DISPOSE_DAILY_CAP_CHOICES = (5, 10, 15, 20, 30)
DISPOSE_ISSUE_CAP_CHOICES = (2, 3, 4, 6, 8)
# 위임 처분 표본 대조의 주 1회 표본 수 — 0 이면 묻지 않는다(`disposition.run_sample`).
DISPOSE_SAMPLE_K_CHOICES = (0, 2, 3, 5)

def parse_ctx(raw, default=CTX_DEFAULT):
    """폼·API 의 ctx_max → 허용 목록 안 정수. 밖이면 `default` — 발사가 값 검증
    때문에 막히면 안 된다(model 폴백과 같은 계약). `default` 는 설정된 기본
    (`launch.ctx_max`)을 넘기는 자리 — 안 넘기면 공장값 70."""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return default
    return v if v in CTX_CHOICES else default


def _is_one(raw):
    return raw == "1"


# 제출 시각 글의 꼴 — 독자 `team_queue.parse_schedule` 이 받는 꼴과 같다(룰링 T2a, 시험이 둘을 대조한다): 요일(이름·범위·
# 쉼표 목록) 하나와 쉼표로 나눈 HH:MM, 묶음 여럿은 `;`. 한 줄, 200자까지. 화면이 받은 값을 독자가 못 읽으면 주기 제출이
# 소리 없이 멈춘다.
_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)"
_DAYS = rf"{_DAY}(?:-{_DAY})?(?:[ \t]*,[ \t]*{_DAY}(?:-{_DAY})?)*"
_HM = r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]"
_SCHEDULE_PART = rf"[ \t]*{_DAYS}[ \t]+{_HM}(?:[ \t]*,[ \t]*{_HM})*[ \t]*"
_SUBMIT_SCHEDULE_RE = re.compile(rf"(?i)(?=.{{1,200}}\Z){_SCHEDULE_PART}(?:;{_SCHEDULE_PART})*")


def _labeled(values, labels):
    return tuple((v, labels.get(v, v)) for v in values)


SPECS = (
    # ---- 화면·동작 ---- (「달력 기본 뷰」 cal.view 는 google 플러그인이 이 그룹 끝에 붙인다)
    Spec("merge.auto", "ui", "머지 큐 자동 실행",
         "끄면 등록이 waiting 으로 서고 사람이 /merge 에서 승인한다",
         "bool", (), "1", _is_one),
    # 팀 머지 큐(P5)의 팀 설정 셋 — 팀 모드에만 뜻이 있다(개인 모드엔 화면도 저장도 없다).
    Spec("team_merge.auto", "ui", "팀 큐 자동 승인",
         "끄면 제출이 waiting 으로 서고 관리자가 /merge 에서 손으로 승인한다",
         "bool", (), "1", _is_one, "team", True),
    Spec("merge.submit_mode_default", "ui", "기본 제출 방법",
         "사람이 제 제출 방법을 고르지 않았을 때 쓰는 값. 주기는 정한 시각에, 즉시는 개인 큐 머지가 끝날 때마다, "
         "손으로만은 자동 제출 없이 「지금 제출」로만 올린다",
         "select", (("schedule", "주기"), ("immediate", "즉시"), ("manual", "손으로만")), "schedule", None,
         "team", True),
    Spec("merge.submit_schedule_default", "ui", "기본 제출 시각",
         "제출 방법이 주기인데 사람이 시각을 따로 안 적었을 때 쓰는 시각. 요일 범위와 쉼표로 나눈 HH:MM "
         "(예: mon-fri 07:30,12:00,18:00). 한 줄, 200자까지",
         "text", (), "mon-fri 07:30,12:00,18:00", _SUBMIT_SCHEDULE_RE, "team", True),
    # ---- 세션 발사 기본값(이슈 상세 「옵션 바꿔 띄우기」 폼의 초기값 · 자동 이어발사의 빈칸 채움) ----
    Spec("launch.mode", "launch", "방향",
         "세션이 어디까지 하고 멈추나. 분석 계열(설계까지·조사만)은 리포트만 "
         "붙이고 이슈를 닫지 않는다. 후속·이어발사엔 승계되지 않는다",
         "select", SESSION_MODE_OPTIONS, "do", None),
    Spec("launch.model", "launch", "모델",
         "발사 폼 select 의 초기 선택. 목록 밖 제출도 이 값으로 떨어진다",
         "select", SESSION_MODEL_OPTIONS, "opus", None),
    Spec("launch.effort", "launch", "effort",
         "'-' 는 지정 안 함(CLI 기본)",
         "select", SESSION_EFFORT_OPTIONS, "-", None),
    Spec("launch.perm_mode", "launch", "권한 모드",
         "plan 은 '이 이슈는 설계까지만' — 후속·이어발사엔 승계되지 않는다",
         "select", SESSION_PERM_OPTIONS, "-", None),
    Spec("launch.ctx_max", "launch", "컨텍스트 상한",
         "프롬프트 끝에 붙는 예산 지침의 %. 이어발사는 부모 세션 값이 우선",
         "int", tuple((c, f"{c}%") for c in CTX_CHOICES), CTX_DEFAULT, None),
    # 「후속 자동 발사 기본 체크」(launch.auto_next)는 이슈 #1481 에서 걷었다 — 세션이 넘기면 그 체크와
    # 상관없이 뜨므로 발사 칸도 이 설정도 더 하는 일이 없다. 저장된 옛 행은 읽는 키가 없어 쓰이지 않는다.
    Spec("launch.skip_perms", "launch", "권한 확인 생략 기본 체크",
         "위험 플래그 — 초기 체크 상태만. 폼에서 체크를 풀면 꺼진다",
         "bool", (), "0", _is_one),
    Spec("launch.notify", "launch", "폰 알림 기본 체크",
         "세션이 막히거나 사슬이 완주하면 ntfy 로 알린다 — 초기 체크 상태만",
         "bool", (), "0", _is_one),
    # ---- 판 밖 발견 즉시 발사(이슈 #768, `bin/issue-new --now`) ----
    # 발사 옵션은 부모 세션이 아니라 여기서 온다(issues._spawn_opts) — 판 밖
    # 발사는 사슬이 아니라서 부모 옵션(예: 컨텍스트 25%)을 물려받지 않는다.
    Spec("launch.spawn_model", "launch", "판 밖 발사 모델",
         "세션이 판 밖 발견을 `issue-new --now` 로 등록 즉시 띄울 때의 모델",
         "select", SESSION_MODEL_OPTIONS, "opus", None),
    Spec("launch.spawn_effort", "launch", "판 밖 발사 effort",
         "세션이 판 밖 발견을 `issue-new --now` 로 등록 즉시 띄울 때의 "
         "effort — '-' 는 지정 안 함(CLI 기본)",
         "select", SESSION_EFFORT_OPTIONS, "medium", None),
    Spec("launch.spawn_ctx_max", "launch", "판 밖 발사 컨텍스트 상한",
         "판 밖 발사 세션 프롬프트 끝 예산 지침의 %. S 한 건을 한 세션에 끝낼 몫",
         "int", tuple((c, f"{c}%") for c in CTX_CHOICES), 40, None),
    Spec("launch.spawn_cap", "launch", "판 밖 발사 동시 상한",
         "살아 있는 판 밖 발사 세션이 이 수에 닿으면 새 발사는 `wait:slot` 으로 "
         "기다렸다가 자리가 나면 뜬다",
         "int", tuple((n, f"{n}개") for n in SPAWN_CAP_CHOICES), 2, None),
    # 승인 대기열(이슈 #914) — 옛 「하루 한 번 2건」 자동 발사를 대신한다. 독자는 `issues.launch_ready_now`.
    Spec("launch.queue_cap", "launch", "자동 발사 동시 상한",
         "승인된 이슈(담당 클로드·칩 바로가능)를 살아 있는 세션이 이 수에 닿을 때까지 10분 "
         "tick 마다 띄운다. 0 이면 자동 발사를 끈다(판정 칸·이슈 정리자 승인도 대기열에만 선다)",
         "int", tuple((n, "0 (끔)" if n == 0 else f"{n}개") for n in QUEUE_CAP_CHOICES),
         3, None),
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
         "int", tuple((n, f"{n}건") for n in STEWARD_CAP_CHOICES), 30, None),
    Spec("steward.focus", "steward", "이슈 정리자 우선순위 메모",
         "이슈 정리자가 회차마다 먼저 읽는다. 지목한 일은 우선순위 높음으로 승인하고 미뤄도 "
         "된다고 한 일은 미룬다. 바꾸면 미룬 일을 다시 본다. 한 줄, 500자까지",
         "text", (), "", re.compile(r"^[^\r\n]{0,500}$")),
    # 판 밖 위임 처분(이슈 #1963) — 켜고 끔과 하루 상한 둘(독자 `disposition.check`), 주 1회 표본 수(독자
    # `disposition.run_sample`).
    Spec("dispose.on", "dispose", "위임 처분",
         "세션이 판 밖 발견을 묻지 않고 이 판에서 이어서·등록만·기록만으로 처분하게 한다. 끄면 모든 위임 처분을 "
         "거절해 세션이 판 밖 발견을 결정으로 묻는다",
         "bool", (), "1", _is_one),
    Spec("dispose.daily_cap", "dispose", "위임 처분 하루 상한",
         "그날 관제소 전체의 위임 처분이 이 수에 닿으면 나머지는 거절해 결정으로 묻게 한다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_DAILY_CAP_CHOICES), 15, None),
    Spec("dispose.issue_cap", "dispose", "위임 처분 이슈당 하루 상한",
         "그날 한 발견처 이슈의 위임 처분이 이 수에 닿으면 그 이슈의 나머지는 거절해 결정으로 묻게 한다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_ISSUE_CAP_CHOICES), 4, None),
    Spec("dispose.sample_k", "dispose", "위임 처분 표본 수",
         "주 1회 지난주 위임 처분 가운데 이 수만큼 무작위로 골라 맞았는지 결정으로 묻는다(위임 처분 표본 대조). "
         "0 이면 묻지 않는다",
         "int", tuple((n, f"{n}건") for n in DISPOSE_SAMPLE_K_CHOICES), 3, None),
    # ---- 알림(팀 모드만 — 개인 모드의 알림 설정은 /notifications 폼이, 발송처는 플러그인이 정본이다) ----
    Spec("notify.route", "notify", "알림 받는 사람",
         "이슈에 걸린 알림을 그 이슈의 마지막 세션을 시킨 사람(없으면 담당 사람, 둘 다 없으면 관리자 전원)에게만 "
         "보낼지, 꺼지지 않은 모든 사람에게 보낼지. 이슈 없는 알림은 앞쪽이면 관리자 전원이다",
         "select", (("routed", "이슈 담당자에게"), ("all", "모든 사람에게")), "routed", None,
         "team", True),
    Spec("notify.discord_webhook", "notify", "내 Discord 웹훅",
         "내 알림을 받을 Discord 웹훅 주소. 비밀값이라 저장하면 다시 보이지 않고 끝 4자만 보인다. 비워서 저장하면 그대로 둔다. "
         "없으면 알림이 알림함에만 남는다",
         "secret", (), "", re.compile(r"^https://(?:discord|discordapp)\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+$"),
         "person", True),
    # 내 code-server 주소(이슈 #1246) — 손으로 적는 덮어쓰기다. 열기 링크는 보통 그 워크트리를 실은 실행기의 주소(맥박이
    # 올린 `executor.code_server_url`)로 열리고, 이 값은 그 사람의 폐기 안 된 실행기가 하나뿐일 때만 그 주소 대신 쓴다
    # (`codeopen.team_view`) — 둘 이상이면 어느 PC 의 주소인지 모른다. 꼴은 `people.CODE_URL_RE` 하나다 — 그대로 링크가 된다.
    Spec("code.server_url", "ui", "내 code-server 주소",
         "보통은 비워 둔다 — 열기 링크는 실행기 설치가 정한 주소로 열린다. 실행기가 하나뿐이고 VPN 이나 리버스 프록시로 "
         "다른 주소를 거쳐야 하면 여기 적는다(http(s)://호스트[:포트][/경로]). 실행기가 둘 이상이면 쓰지 않는다",
         "text", (), "", re.compile(r"(?:" + people.CODE_URL_RE.pattern + r")?"),
         "person", True),
)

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
        if spec_.kind == "bool" and not callable(spec_.validate):
            raise ValueError(f"{spec_.key}: bool 은 진리 함수(validate)가 있어야 한다")
        if spec_.kind in ("text", "secret") and not hasattr(spec_.validate, "fullmatch"):
            raise ValueError(f"{spec_.key}: {spec_.kind} 는 정규식(validate)이 있어야 한다")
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
    """select·int 의 허용 값 튜플(라벨 제외)."""
    return tuple(v for v, _label in _BY_KEY[key].options)


def accepts(key, raw):
    """저장 게이트 — 이 raw 를 그대로 써도 되나. bool 은 저장 쪽이 "1"/"0" 으로
    정규화해 쓰므로 여기선 항상 True."""
    s = _BY_KEY[key]
    if s.kind == "select":
        return raw in choices(key)
    if s.kind == "int":
        try:
            return int(raw) in choices(key)
        except (TypeError, ValueError):
            return False
    if s.kind in ("text", "secret"):
        return raw is not None and s.validate.fullmatch(raw) is not None
    return True


def coerce(key, raw):
    """저장 문자열(또는 None) → 독자가 쓰는 값. 순수 함수.

    select: 목록 밖은 **설정된 기본**(공장값)으로. int: 그 키의 선택지 밖이면
    공장값(`launch.ctx_max` 에선 `parse_ctx` 와 같다). bool: 키별 진리 함수
    (overlay 만 '명시 "0" 이어야 꺼짐'). text: 정규식 밖은 공장값 — 저장
    게이트(`accepts`)가 막지만 CLI·옛 행이 남긴 값을 독자가 그대로 믿지
    않는다."""
    s = _BY_KEY[key]
    if s.kind == "select":
        return raw if raw in choices(key) else s.default
    if s.kind == "int":
        # 그 키의 선택지로 잰다(이슈 #768) — `parse_ctx` 는 컨텍스트 목록
        # (CTX_CHOICES)만 알아서, 컨텍스트가 아닌 int 칸(판 밖 발사 동시
        # 상한 1~4)을 그걸로 재면 저장값이 무엇이든 공장값으로 접힌다.
        # `launch.ctx_max` 는 선택지가 곧 CTX_CHOICES 라 결과가 같다.
        try:
            v = int(raw)
        except (TypeError, ValueError):
            return s.default
        return v if v in choices(key) else s.default
    if s.kind == "bool":
        return s.validate(s.default if raw is None else raw)
    if s.kind in ("text", "secret"):
        return raw if accepts(key, raw) else s.default
    raise ValueError(f"알 수 없는 kind: {s.kind!r}")


def get(conn, key, user=None):
    """현재 값. `scope="person"` 키는 `user`(사람 id 나 `.user_id` 를 가진 주체)의 값이다 —
    개인 모드는 사람을 가리지 않고 `setting` 표를 읽는다(`people.pref_get`)."""
    s = _BY_KEY[key]
    if s.scope == "person":
        return coerce(key, people.pref_get(conn, key, user, s.default))
    return coerce(key, tracker.setting_get(conn, key, s.default))


def load(conn, group=None, user=None):
    """그룹(또는 전체)의 현재 값 — 행이 없는 키는 공장값. 키는 전체 이름. `user` 는 사람 설정 키의 사람."""
    return {k: get(conn, k, user) for k in keys(group)}


def factory(group=None):
    """행이 하나도 없을 때의 값 — 오늘 동작과 바이트 동일해야 하는 그 값."""
    return {k: coerce(k, _BY_KEY[k].default) for k in keys(group)}
