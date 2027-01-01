"""설정 레지스트리 `defaults`(이슈 #240 C) — 공장값=오늘 동작(첫 예외 launch.acct_floor — test_factory_launch_equals_todays_literals 주석) · 주인 판정 동치 ·
독자 grep 그물 · 발사/등록 배선."""
import inspect
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import helpers  # noqa: E402
from helpers import launch_from_registry, module_sources  # noqa: E402
import claude_run  # noqa: E402
import defaults  # noqa: E402
import issues  # noqa: E402
import people  # noqa: E402
import pytest  # noqa: E402
import tracker  # noqa: E402

WD = pathlib.Path(__file__).resolve().parents[1]


def _set(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


# ---- 공장값 = 오늘 동작 -------------------------------------------------------

def test_factory_launch_equals_todays_literals():
    """행이 없을 때 발사 폼·run_claude 가 받던 리터럴 그대로다(바이트 동일)."""
    assert defaults.factory("launch") == {
        # 방향(이슈 #20611) — 「공장값 = 오늘 동작」의 예외다. 새로 설치한 관제소는 머지 전에 승인을 받고, 이미 쓰던
        # 관제소는 이행이 `do` 를 적어 오늘 동작을 지킨다(`tests/test_launchmode.py`).
        "launch.mode": "review", "launch.auto_mode": "same", "launch.spawn_mode": "same",
        "launch.model": "opus", "launch.effort": "-", "launch.perm_mode": "-",
        # 회차 성격 갈래(이슈 #20336) — 「물려받기」는 칸을 건너뛰어 오늘 고르는 값과 같다.
        "launch.next_model": "inherit", "launch.next_effort": "inherit",
        "launch.resume_model": "inherit", "launch.resume_effort": "inherit",
        # 단계 상한(이슈 #20356) — 사람이 고른 공장값 high. 구현 단계 이후 자동 발사만 깎는다.
        "launch.impl_effort_cap": "high",
        "launch.ctx_max": 70,
        "launch.skip_perms": False, "launch.perm_answer": "ask", "launch.notify": False,
        # 판 밖 발사(이슈 #768) — 새 경로라 오늘 동작과 겹치지 않는다.
        "launch.spawn_model": "opus", "launch.spawn_effort": "medium",
        "launch.spawn_ctx_max": 40, "launch.spawn_cap": 2,
        # 승인 대기열(이슈 #914) — 하루 한 번 2건 발사를 대신하는 동시 상한이라 오늘 동작과 겹치지 않는다.
        "launch.queue_cap": 3,
        # 처리량 단계(이슈 #20511 판 2) — 「공장값 = 오늘 동작」의 예외다. 계정 스냅숏이 없는 관제소(공개판)에서는 자동이 늘
        # 보통이라 두 상한이 기준값 그대로고, 있는 관제소에서는 여유에 따라 오르내린다(결정 20511.1).
        "launch.pace": "auto", "launch.pace_room": "0.5", "launch.pc_order": "load", "link.alert_min": "5", "link.move": "auto",
        # 단계마다의 동시 수(이슈 #20610) — 안 정함이 오늘 셈(낮음 절반, 높음 두 배에 6까지) 그대로다.
        "launch.queue_low": 0, "launch.queue_high": 0, "launch.spawn_low": 0, "launch.spawn_high": 0,
        "launch.high_open": "none",
        # 팀 이슈 자동 발사(이슈 #20524) — 켬이 오늘 동작이다(저장소 안 묶인 팀 이슈 건너뛰기는 설정과 상관없이 선다).
        "launch.team_auto": True,
        # 계정 여유 기준(이슈 #20259) — 「공장값 = 오늘 동작」의 첫 예외다. 계정 스냅숏이 없는 관제소(공개판)에서는
        # 막지 않으므로 오늘 동작과 같고, 있는 관제소에서는 남은 10%를 사람이 직접 시키는 일 몫으로 둔다.
        "launch.acct_floor": 90,
        # 한도로 선 세션 깨우기(이슈 #20275) — 계정 스냅숏이 없으면 아무것도 안 하므로 오늘 동작과 겹친다.
        "launch.limit_wake": "any", "launch.limit_wake_batch": "1",
        # 예약 시각(이슈 #20485 3-2) — 08:00 은 오늘 깨우는 시각 그대로다. 처음 고를 줄 room 은 예외 — 여유가 없을 때만
        # 「계정 여유가 돌아오면」을 골라 두고, 여유가 있거나 못 읽으면 오늘처럼 「내일」이다.
        "resv.default_time": "08:00", "resv.first_pick": "room"}


def test_resv_default_time_accepts_24h_only():
    """예약 시각 기본값(이슈 #20485 3-2) — 「HH:MM」 24시간만 받는다."""
    assert defaults.accepts("resv.default_time", "18:30")
    assert defaults.accepts("resv.default_time", "00:00") and defaults.accepts("resv.default_time", "23:59")
    for bad in ("24:00", "8:00", "", "1830"):
        assert not defaults.accepts("resv.default_time", bad), bad
    assert defaults.accepts("resv.first_pick", "d1") and not defaults.accepts("resv.first_pick", "bogus")


def test_limit_wake_specs_registered():
    """한도로 선 세션 깨우기 두 키(이슈 #20275) — 공장값과 거절."""
    assert defaults.coerce("launch.limit_wake", None) == "any"
    assert defaults.coerce("launch.limit_wake_batch", None) == "1"
    assert defaults.accepts("launch.limit_wake", "after_switch") and defaults.accepts("launch.limit_wake_batch", "0")
    assert not defaults.accepts("launch.limit_wake", "bogus")
    assert not defaults.accepts("launch.limit_wake_batch", "bogus")


def test_acct_floor_choices_and_off():
    assert defaults.choices("launch.acct_floor") == defaults.ACCT_FLOOR_CHOICES == (0, 80, 85, 90, 95, 100)
    assert defaults.coerce("launch.acct_floor", "0") == 0
    assert defaults.coerce("launch.acct_floor", "50") == 50          # 수 칸은 직접 적는다(이슈 #20252) — 범위 0~100
    assert defaults.coerce("launch.acct_floor", "101") == 90
    assert defaults.coerce("launch.acct_floor", None) == 90
    assert defaults.accepts("launch.acct_floor", "95") and defaults.accepts("launch.acct_floor", "50")
    assert not defaults.accepts("launch.acct_floor", "101") and not defaults.accepts("launch.acct_floor", "-1")


def test_factory_issue_equals_tracker_create_signature():
    """빠른등록 공장값은 `tracker.create` 시그니처 기본값과 같다 — size 만
    예외다(create 가 빈 size 를 거절해 공장값이 ''면 빠른등록이 막히므로
    'M', 이슈 #703 크기 게이트)."""
    sig = inspect.signature(tracker.create).parameters
    f = defaults.factory("issue")
    for k in ("prio", "kind", "owner", "channel", "tags"):
        assert f[f"issue.{k}"] == sig[k].default, k
    assert f["issue.size"] == "M"


def test_factory_ui_equals_owner_defaults():
    """달력 칸(cal.*)은 google 플러그인 설정이라 `plugins/google/tests/test_cal_settings.py` 가 잰다(판 G)."""
    f = defaults.factory()
    assert f["merge.auto"] is True


def test_load_without_rows_is_factory():
    conn = tracker.connect()
    try:
        assert defaults.load(conn) == defaults.factory()
    finally:
        conn.close()


# ---- coerce 계약 ----------------------------------------------------------------

def test_select_outside_list_falls_back_to_configured_default():
    assert defaults.coerce("launch.model", "gpt-9") == "opus"
    assert defaults.coerce("issue.prio", "urgent") == "normal"
    assert defaults.coerce("launch.ctx_max", "95") == 70          # 폭(10~90) 밖
    assert defaults.coerce("launch.ctx_max", "55") == 55          # 보기 밖이어도 폭 안이면 받는다(이슈 #20252)
    assert defaults.coerce("launch.ctx_max", "50") == 50
    # 저장된 오염 값도 독자에겐 공장값이다(CLI·옛 행이 남긴 값을 안 믿는다)
    _set(**{"issue.prio": "urgent", "issue.tags": "a\nb"})
    conn = tracker.connect()
    try:
        assert defaults.get(conn, "issue.prio") == "normal"
        assert defaults.get(conn, "issue.tags") == ""
    finally:
        conn.close()


def test_bool_truthiness_contract():
    """일반 bool 은 "1" 만 켬. overlay 만 '명시 "0" 이어야 꺼짐'."""
    for raw in ("", "0", "1", "yes"):
        assert defaults.coerce("merge.auto", raw) is (raw == "1")
        assert defaults.coerce("launch.skip_perms", raw) is (raw == "1")
    # overlay('명시 "0" 이어야 꺼짐')는 google 플러그인 설정이다 — test_cal_settings 가 잰다(판 G).


def test_legacy_merge_auto_matches_owner_judgement():
    """기존 키 merge.auto — 주인 판정(merge_queue 인라인)과 raw ∈ {"","0","1"} 전수 동치.
    달력 키(cal.overlay_personal)는 google 플러그인 설정이라 test_cal_settings 가 잰다(판 G — `cal.view` 는 판 3 에서 걷혔다)."""
    for raw in ("", "0", "1"):
        _set(**{"merge.auto": raw})
        conn = tracker.connect()
        try:
            # merge_queue.py 의 판정 문자 그대로(`setting_get(...,"1") == "1"`)
            assert defaults.get(conn, "merge.auto") is (
                tracker.setting_get(conn, "merge.auto", "1") == "1"), raw
        finally:
            conn.close()


def test_accepts_gate():
    assert defaults.accepts("issue.tags", "a, b")
    assert not defaults.accepts("issue.tags", "a\nb")
    assert defaults.accepts("launch.ctx_max", "60")
    assert not defaults.accepts("launch.ctx_max", "")
    # 이슈 #703 크기 게이트 재검토 — '' 는 더 이상 유효한 값이 아니다(고를 수
    # 없는 값을 보이는 폼은 정직하지 않다). XL 은 원래도 밖이다.
    assert not defaults.accepts("issue.size", "") and not defaults.accepts(
        "issue.size", "XL")


def test_form_name_maps_dot_to_underscore():
    assert defaults.form_name("launch.skip_perms") == "launch_skip_perms"
    names = [defaults.form_name(k) for k in defaults.keys()]
    assert len(set(names)) == len(names)


# ---- SOT 정합 · 독자 그물 ---------------------------------------------------

def test_options_equal_their_sot():
    assert defaults.choices("launch.effort") == ("-",) + claude_run.EFFORT_LEVELS
    assert defaults.choices("launch.perm_mode") == ("-",) + claude_run.PERM_MODES
    assert defaults.choices("issue.channel") == tracker.CHANNELS
    assert defaults.choices("issue.prio") == tracker.PRIOS
    # 'idea'(인박스 조각, 이슈 #354)는 이슈 등록 기본값 선택지에 없다 — 화면
    # 선택지의 SOT 는 KINDS 전체가 아니라 TASK_KINDS(조각 제외)다.
    assert defaults.choices("issue.kind") == tracker.TASK_KINDS
    assert defaults.choices("issue.owner") == tracker.OWNERS
    assert defaults.choices("issue.size") == tracker.SIZES
    assert defaults.choices("launch.ctx_max") == defaults.CTX_CHOICES
    # 회차 성격 갈래(이슈 #20336) — 「물려받기」 + 발사 폼과 같은 목록(한 자리에서 파생)
    for key in ("launch.next_model", "launch.resume_model"):
        assert defaults.spec(key).options == (("inherit", "물려받기"),) + defaults.SESSION_MODEL_OPTIONS, key
        assert defaults.choices(key) == ("inherit",) + defaults.SESSION_MODELS, key
    for key in ("launch.next_effort", "launch.resume_effort"):
        assert defaults.spec(key).options == (("inherit", "물려받기"),) + defaults.SESSION_EFFORT_OPTIONS, key
        assert defaults.choices(key) == ("inherit", "-") + claude_run.EFFORT_LEVELS, key
    assert defaults.choices("launch.impl_effort_cap") == ("-",) + claude_run.EFFORT_LEVELS


def test_issues_reexports_are_the_same_objects():
    for name in ("SESSION_MODEL_OPTIONS", "SESSION_MODELS",
                 "SESSION_EFFORT_OPTIONS", "SESSION_EFFORTS",
                 "SESSION_PERM_OPTIONS", "SESSION_PERM_MODES",
                 "CTX_CHOICES", "CTX_DEFAULT", "parse_ctx"):
        assert getattr(issues, name) is getattr(defaults, name), name
    assert issues.parse_ctx("95", default=50) == 50
    assert issues.parse_ctx("55", default=50) == 55               # 받는 값은 보기가 아니라 폭이다(이슈 #20252)


def test_ctx_max_25_survives_as_saved_default():
    """설정 기본 25(2026-09-15)는 목록 밖이면 저장돼도 조용히 공장값 70 이 된다 —
    저장 게이트와 독자 판정 양쪽에서 25 가 25 로 읽혀야 한다."""
    assert defaults.accepts("launch.ctx_max", "25")
    assert defaults.coerce("launch.ctx_max", "25") == 25
    assert issues.parse_ctx("25") == 25


def test_int_setting_is_judged_by_its_own_range():
    """int 칸의 독자 판정은 그 키의 폭을 본다(이슈 #768 → #20252). 컨텍스트 폭
    (10~90)으로 재면 동시 상한 3 을 저장해도 공장값 2 로 접힌다 — 계획 작성
    중 실측한 결함이다. 보기(선택지)는 화면 제안이고 받는 값은 폭이다."""
    assert defaults.SPAWN_CAP_CHOICES == (1, 2, 3, 4)
    assert defaults.choices("launch.spawn_cap") == (1, 2, 3, 4)
    assert defaults.bounds("launch.spawn_cap") == (1, 50, 1)
    assert defaults.coerce("launch.spawn_cap", "3") == 3
    assert defaults.coerce("launch.spawn_cap", "1") == 1
    assert defaults.coerce("launch.spawn_cap", "9") == 9          # 보기 밖, 폭 안
    assert defaults.coerce("launch.spawn_cap", "60") == 2
    assert defaults.coerce("launch.spawn_cap", "0") == 2
    assert defaults.coerce("launch.spawn_cap", "x") == 2
    assert defaults.coerce("launch.spawn_cap", None) == 2
    assert defaults.accepts("launch.spawn_cap", "4") and defaults.accepts("launch.spawn_cap", "9")
    assert not defaults.accepts("launch.spawn_cap", "60")
    # 컨텍스트 칸은 parse_ctx 와 같은 결과
    assert defaults.coerce("launch.spawn_ctx_max", "60") == 60
    assert defaults.coerce("launch.spawn_ctx_max", "55") == 55
    assert defaults.coerce("launch.spawn_ctx_max", "95") == 40
    assert defaults.coerce("launch.ctx_max", "95") == 70
    assert defaults.coerce("launch.ctx_max", "25") == 25


def test_queue_cap_is_zero_to_five_and_zero_means_off():
    """승인 대기열 동시 상한(이슈 #914) — 0 은 「끔」이라 거절되는 값이 아니다.
    선택지 밖으로 읽혀 공장값 3 으로 접히면 끈 사람의 자동 발사가 다시 켜진다."""
    assert defaults.choices("launch.queue_cap") == defaults.QUEUE_CAP_CHOICES == (0, 1, 2, 3, 4, 5)
    assert defaults.coerce("launch.queue_cap", "0") == 0
    assert defaults.coerce("launch.queue_cap", "5") == 5
    assert defaults.coerce("launch.queue_cap", "6") == 6          # 보기 밖, 폭(0~50) 안 — 이슈 #20252
    assert defaults.coerce("launch.queue_cap", "51") == 3
    assert defaults.coerce("launch.queue_cap", None) == 3
    assert defaults.accepts("launch.queue_cap", "0")
    assert not defaults.accepts("launch.queue_cap", "51")


def test_spawn_selects_share_the_launch_option_lists():
    assert defaults.choices("launch.spawn_model") == defaults.SESSION_MODELS
    assert defaults.choices("launch.spawn_effort") == defaults.SESSION_EFFORTS
    assert defaults.choices("launch.spawn_ctx_max") == defaults.CTX_CHOICES


def test_spawn_opts_split_by_who_asked():
    """세션이 찾아 띄운 것은 제 칸(spawn_*)을, 사람이 바란 것은 세션 발사 기본값을 읽는다(이슈 #20432) — 컨텍스트는
    `_spawn_opts` 가, 모델·effort 는 회차 성격이 고른다."""
    _set(**{"launch.model": "sonnet", "launch.effort": "high", "launch.ctx_max": "25"})
    conn = tracker.connect()

    def got(asked):
        opts = issues._spawn_opts(conn, asked)
        eff = issues._launch_opts_from({}, opts, defaults.load(conn, "launch"),
                                       issues.ROUND_ASKED if asked else issues.ROUND_SPAWN)
        return eff["model"], eff["effort"], opts["ctx_max"], opts["notify"]
    try:
        assert got(False) == ("opus", "medium", 40, 1)
        assert got(True) == ("sonnet", "high", 25, 1)
        assert issues._spawn_cap(conn) == 2
        tracker.setting_set(conn, "launch.spawn_ctx_max", "60")
        tracker.setting_set(conn, "launch.spawn_effort", "low")
        tracker.setting_set(conn, "launch.spawn_cap", "3")
        assert got(False) == ("opus", "low", 60, 1)
        assert got(True) == ("sonnet", "high", 25, 1)
        assert issues._spawn_cap(conn) == 3
    finally:
        conn.close()


def test_defaults_imports_stay_light():
    """issues·calendar_page·dispatch 를 끌어오면 순환·무게다(달력 뷰 목록은 판 G 가
    google 플러그인 설정으로 옮겼다)."""
    src = (WD / "defaults.py").read_text(encoding="utf-8")
    for mod in ("issues", "calendar_page", "dispatch", "calsync",
                "merge_queue", "publish", "notify"):
        assert not re.search(rf"^(import|from) {mod}\b", src, re.M), mod


def test_every_key_has_a_reader_outside_registry():
    """설정 키마다 독자가 있다 — 화면에만 있고 아무도 안 읽는 키는 사용자를
    속이는 스위치다. 소스 grep(레지스트리·설정 화면·테스트 제외). 키를 늘어놓고 설명만 하는 `teamset_notes`·`people` 도
    뺀다. 세션 쪽 플러그인 훅(`claude-plugin/hooks/*.py`)은 독자다 — `subagent.*` 는 그 훅이 관제소 DB 를 직접 읽는다(이슈 #20339)."""
    skip = {"defaults.py", "settings_page.py", "teamset_notes.py", "people.py"}
    sources = [p for p in map(pathlib.Path, module_sources()) if p.name not in skip]
    sources += sorted((WD / "claude-plugin" / "hooks").glob("*.py"))
    texts = [p.read_text(encoding="utf-8") for p in sources]
    # 키를 지어 읽는 자리(`issues._once_opts`)는 글자가 없다 — 짓는 줄과 부르는 줄이 둘 다 있어야 읽는 것이다
    built = {f"once.{which}_{what}": ('f"once.{which}_{what}"', f'_once_opts(conn, "{which}")')
             for which in ("plan", "redo") for what in ("model", "effort")}
    # 종류마다의 켬·끔(`settle.key_of`, 이슈 #20794)도 지어 읽는다
    built.update({f"settle.{kind}": ('f"settle.{kind}"', "defaults.get(conn, key_of(kind))")
                  for kind in ("fork", "outside", "launch", "screen", "method")})
    for key in defaults.keys():
        needles = built.get(key, (f'"{key}"',))
        assert all(any(n in t for t in texts) for n in needles), f"독자 없는 설정 키: {key}"


# ---- 배선: 발사 폼 렌더·파싱 · 자동 이어발사 · 빠른등록 --------------------

def test_launch_card_renders_settings_as_selected_and_checked():
    _set(**{"launch.model": "sonnet", "launch.ctx_max": "50",
            "launch.notify": "1", "launch.effort": "high"})
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert '<option value="sonnet" selected>' in html
    assert '<option value="50" selected>' in html
    assert '<option value="high" selected>' in html
    assert 'name="notify" value="1" checked>' in html
    assert 'name="skip_perms" value="1">' in html        # 설정 안 함 → 해제


def test_launch_card_without_rows_is_todays_form():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert '<option value="opus" selected>' in html
    assert f'<option value="{issues.CTX_DEFAULT}" selected>' in html
    for name in ("skip_perms", "notify"):
        assert f'name="{name}" value="1">' in html, name
    assert 'name="auto_next"' not in html      # 칸을 걷었다(이슈 #1481)


def _capture(monkeypatch, captured):
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False,
                        perm_mode=None, issue_id=None, ctx_max=None):
        captured.update(prompt=prompt, cwd=cwd, model=model, effort=effort,
                        skip_perms=skip_perms, perm_mode=perm_mode)
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])


def test_launch_parse_out_of_list_falls_back_to_settings(monkeypatch, tmp_path):
    """목록 밖 model·폭 밖 ctx 제출 → 설정 기본. cwd 는 폼 필드가 아니라 등록 저장소 자리.
    위험 플래그는 설정이 켜져 있어도 제출에 "1" 이 없으면 꺼진다."""
    _set(**{"launch.model": "sonnet", "launch.ctx_max": "50",
            "launch.skip_perms": "1"})
    conn = tracker.connect()
    cwd = launch_from_registry(monkeypatch, conn, tmp_path)
    iid = tracker.create(conn, "제목", size="M", tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    conn.close()
    captured = {}
    _capture(monkeypatch, captured)
    code, _b, loc = issues.handle_session_launch(iid, {
        "token": ["t"], "model": ["gpt-9"], "ctx_max": ["95"],
        "pf_force": ["1"]})
    assert code == 200 and loc, loc
    assert captured["model"] == "sonnet"
    assert captured["cwd"] == cwd
    assert "50%" in captured["prompt"]
    assert captured["skip_perms"] is False
    conn = tracker.connect()
    sess = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert (sess["model"], sess["ctx_max"]) == ("sonnet", 50)


def test_launch_parse_without_rows_is_todays_kwargs(monkeypatch, tmp_path):
    conn = tracker.connect()
    cwd = launch_from_registry(monkeypatch, conn, tmp_path)
    iid = tracker.create(conn, "제목", size="M", tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    conn.close()
    captured = {}
    _capture(monkeypatch, captured)
    issues.handle_session_launch(iid, {"token": ["t"], "pf_force": ["1"]})
    assert (captured["cwd"], captured["model"], captured["effort"],
            captured["skip_perms"], captured["perm_mode"]) == (
        cwd, "opus", None, False, None)
    assert "70%" in captured["prompt"]


def test_auto_launch_last_wins_settings_fill_only_blanks(monkeypatch, tmp_path):
    """부모 세션 값이 이긴다 — 설정은 빈칸(옛 행·목록 밖)만 채운다. auto_next·
    skip_perms·notify 는 설정을 안 본다(사슬 중간 위험 플래그 켜짐 방지)."""
    _set(**{"launch.model": "sonnet", "launch.ctx_max": "40",
            "launch.effort": "high",
            "launch.skip_perms": "1", "launch.notify": "1"})
    conn = tracker.connect()
    cwd = launch_from_registry(monkeypatch, conn, tmp_path)
    iid = tracker.create(conn, "제목", size="M", tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    conn.close()
    captured = {}
    _capture(monkeypatch, captured)
    conn = tracker.connect()
    line = issues._auto_launch(conn, iid, {
        "ctx_max": 60, "model": "fable", "effort": "low",
        "skip_perms": 0, "notify": 0}, auto_next=False)
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert line.startswith("launched"), line
    assert (captured["model"], captured["effort"]) == ("fable", "low")
    assert "60%" in captured["prompt"]
    assert captured["cwd"] == cwd                      # 세션 행엔 없는 값 — 등록 저장소 자리
    assert captured["skip_perms"] is False             # 설정 "1" 이어도 last 승계
    assert (row["skip_perms"], row["notify"]) == (0, 0)
    # 빈칸(옛 행)만 설정이 채운다
    captured = {}
    _capture(monkeypatch, captured)
    conn = tracker.connect()
    line = issues._auto_launch(conn, iid, {"ctx_max": None, "model": "",
                                          "effort": "", "skip_perms": 0,
                                          "notify": 0}, auto_next=False)
    conn.close()
    assert line.startswith("launched"), line
    assert (captured["model"], captured["effort"]) == ("sonnet", "high")
    assert "40%" in captured["prompt"]


def test_handle_create_uses_issue_defaults_and_button_wins(monkeypatch):
    _set(**{"issue.prio": "high", "issue.kind": "dated", "issue.owner": "me",
            "issue.size": "M", "issue.tags": "a, b", "issue.channel": "메일"})
    # 「클로드에게」 버튼은 브라우저 폼에서만 나온다 — owner 게이트(이슈 #703)가
    # web 출처를 요구하므로, 실제 console.do_POST 가 심을 값을 여기서 흉내낸다.
    tracker.set_src("web", "빠른등록 폼")
    try:
        issues.handle_create({"title": ["기본값"], "back": ["/"]})
        issues.handle_create({"title": ["버튼"], "back": ["/"], "to_claude": ["1"],
                              "tags": ["x"]})
    finally:
        tracker.clear_src()
    conn = tracker.connect()
    a = conn.execute("SELECT * FROM issue WHERE title='기본값'").fetchone()
    b = conn.execute("SELECT * FROM issue WHERE title='버튼'").fetchone()
    conn.close()
    assert (a["prio"], a["kind"], a["owner"], a["size"], a["channel"]) == (
        "high", "dated", "me", "M", "메일")
    assert a["tags"] == tracker.norm_tags("a, b")
    assert b["owner"] == "claude" and b["tags"] == tracker.norm_tags("x")


def test_handle_create_without_rows_matches_signature_defaults():
    """size 만 예외다 — 공장값 'M' 이 create 시그니처 기본값 None 과 다르다
    (이슈 #703 크기 게이트, 공장값이 ''면 빠른등록이 막힌다)."""
    issues.handle_create({"title": ["공장"], "back": ["/"]})
    conn = tracker.connect()
    a = conn.execute("SELECT * FROM issue WHERE title='공장'").fetchone()
    conn.close()
    sig = inspect.signature(tracker.create).parameters
    assert (a["prio"], a["kind"], a["owner"], a["channel"],
            a["tags"]) == tuple(sig[k].default for k in (
                "prio", "kind", "owner", "channel", "tags"))
    assert a["size"] == "M"


def test_edit_form_channel_select_comes_from_tracker_channels():
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", channel="전화", size="M")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert '<option value="" selected>' not in html.split('name="channel"')[1][:60]
    assert '<option value="전화" selected>' in html
    for c in tracker.CHANNELS[1:]:
        assert f'<option value="{c}">' in html or \
            f'<option value="{c}" selected>' in html, c


def test_coerce_spec_works_on_unregistered_spec_and_matches_coerce():
    s = defaults.Spec("x.n", "g", "수", "h", "int", ((1, "a"), (3, "b")), 1, range(0), None)
    assert defaults.coerce_spec(s, "3") == 3 and defaults.coerce_spec(s, "2") == 1
    for sp in defaults.SPECS:
        assert defaults.choices(sp.key) == tuple(o for o, _l in sp.options)
        for raw in (None, "", "1", "0", "x", "3"):
            assert defaults.coerce(sp.key, raw) == defaults.coerce_spec(sp, raw)


def test_search_find_keys_are_team_bools_in_search_group():
    """검색 창에 싣기(이슈 #20485 6-1, 판단 19·38) — 색인이 콘솔에 하나라 사람 칸이 아니고, 카드는 「화면·동작」 바로 뒤다."""
    for k in ("search.find.customers", "search.find.settings", "search.find.keys", "search.find.batch"):
        s = defaults.spec(k)
        assert (s.kind, s.group, s.scope, s.default, s.validate) == ("bool", "search", "team", "1", defaults._is_one)
    ids = [g for g, _t in defaults.GROUPS]
    assert dict(defaults.GROUPS)["search"] == "검색 창에 싣기" and ids.index("search") == ids.index("ui") + 1


def test_search_find_list_screens_are_off_by_default():
    """목록 화면 원천 셋(판 2, 판단 57) — 다른 결과를 밀어내거나 자주 바뀌어 공장값은 끔이다."""
    for k in ("search.find.todos", "search.find.merge", "search.find.live"):
        s = defaults.spec(k)
        assert (s.kind, s.group, s.scope, s.default, s.validate) == ("bool", "search", "team", "0", defaults._is_one)
    assert tuple(defaults.keys("search"))[-3:] == ("search.find.todos", "search.find.merge", "search.find.live")


def test_level_number_specs_registered():
    """단계마다의 동시 수 넷(이슈 #20610) — 직접 적는 수이고 0 은 안 정함(공장값). 끝은 안전 막이 상수이고 두 기준값의 끝과 같다."""
    assert defaults.LEVEL_CAP_MAX == 50
    for k in ("launch.queue_low", "launch.queue_high", "launch.spawn_low", "launch.spawn_high"):
        assert defaults.bounds(k) == (0, 50, 1) and defaults.coerce(k, None) == 0
        assert defaults.accepts(k, "0") and defaults.accepts(k, "37") and not defaults.accepts(k, "51")
        assert defaults.coerce(k, "37") == 37 and defaults.coerce(k, "99") == 0
    assert defaults.bounds("launch.queue_cap") == (0, 50, 1) and defaults.bounds("launch.spawn_cap") == (1, 50, 1)


def test_pace_specs_registered():
    """처리량 단계 두 키(이슈 #20511 판 2, 판단 25·39) — 저장 값·공장값·거절, 자리는 두 상한 밑·계정 여유 기준 위(판단 24)."""
    assert defaults.choices("launch.pace") == ("auto", "stop", "low", "mid", "high")
    assert defaults.choices("launch.pace_room") == ("0.3", "0.5", "0.7")
    assert defaults.coerce("launch.pace", None) == "auto" and defaults.coerce("launch.pace", "fast") == "auto"
    assert defaults.coerce("launch.pace_room", None) == "0.5" and not defaults.accepts("launch.pace_room", "0.9")
    keys = defaults.keys("launch")
    i = keys.index("launch.pace")
    assert keys[i - 1:i + 7] == ("launch.queue_cap", "launch.pace", "launch.queue_low", "launch.queue_high", "launch.spawn_low",
                                 "launch.spawn_high", "launch.high_open", "launch.pace_room")               # 단계마다의 수는 단계 바로 밑(이슈 #20610)
    assert keys.index("launch.pace_room") + 1 == keys.index("launch.acct_floor")
    assert "처리량 단계가 이 값을 기준으로 늘이고 줄인다" in defaults.spec("launch.spawn_cap").help
    assert "처리량 단계가 이 값을 기준으로 늘이고 줄인다" in defaults.spec("launch.queue_cap").help


# ---- 모델과 effort 칸(이슈 #20644) ------------------------------------------

LEVELS = list(claude_run.EFFORT_LEVELS)
SHORT, ONCE, BASE = ["haiku", "sonnet", "opus", "fable"], ["opus", "sonnet", "fable"], ["-", *LEVELS]
SUBS = {"default": "sonnet", "review": "opus", "check": "opus", "recipient": "sonnet", "uiux": "opus", "qa": "opus"}


@pytest.mark.parametrize("key, group, scope, options, factory, pick", [
    ("here.model", "ui", "person", SHORT, "sonnet", "short.model"),
    ("here.effort", "ui", "person", LEVELS, "low", "short.effort"),
    ("ask.draft_model", "ask", "person", SHORT, "sonnet", "short.model"),
    ("ask.draft_effort", "ask", "person", BASE, "-", "short.effort"),
    *[(f"subagent.model_{k}", "subagent", "team", [*SHORT, "inherit"], v, "subagent.model") for k, v in SUBS.items()],
    *[(f"subagent.effort_{k}", "subagent", "team", ["inherit", *LEVELS], "inherit", "subagent.effort") for k in SUBS],
    ("brief.model", "once", "team", SHORT, "sonnet", "short.model"),
    ("brief.effort", "once", "team", BASE, "-", "short.effort"),
    ("triage.model", "once", "team", SHORT, "sonnet", "short.model"),
    ("triage.effort", "once", "team", BASE, "-", "short.effort"),
    ("once.plan_model", "once", "team", ONCE, "fable", "session.model"),
    ("once.plan_effort", "once", "team", BASE, "-", "session.effort"),
    ("once.redo_model", "once", "team", ONCE, "opus", "session.model"),
    ("once.redo_effort", "once", "team", BASE, "-", "session.effort"),
])
def test_model_and_effort_specs(key, group, scope, options, factory, pick):
    s = defaults.spec(key)
    assert (s.group, s.scope, s.kind, s.pick) == (group, scope, "select", pick)
    assert list(defaults.choices(key)) == options and defaults.factory()[key] == factory
    assert (key in people.PERSON_KEYS) == (scope == "person")
    if "-" in options:
        assert dict(s.options)["-"] == "effort 기본"


def test_every_model_spec_has_its_effort_next_and_says_the_fable_price():
    ks = defaults.keys()
    models = [s.key for s in defaults.SPECS if s.pick.endswith(".model")]
    assert len([k for k in models if not k.startswith(("meetings.", "photos."))]) == 17      # 플러그인 칸은 켜고 끔에 따라 는다
    for key in models:
        assert ks[ks.index(key) + 1] == defaults.effort_key(key) and defaults.effort_model(defaults.effort_key(key)) == key
        assert defaults.spec(defaults.effort_key(key)).pick == defaults.spec(key).pick.replace("model", "effort")
        assert "fable 은 입력과 출력이 opus 의 두 배, sonnet 의 네 배 단가다" in defaults.spec(key).help, key
    assert {s.key for s in defaults.SPECS if s.pick.endswith(".effort")} == {defaults.effort_key(k) for k in models}
    assert defaults.effort_key("launch.next_model") == "launch.next_effort"
    assert defaults.effort_key("subagent.model_review") == "subagent.effort_review"
    assert defaults.spec("launch.impl_effort_cap").pick == ""


def test_once_card_sits_after_subctx():
    ids = [g for g, _t in defaults.GROUPS]
    assert ids[ids.index("subctx") + 1] == "once" and dict(defaults.GROUPS)["once"] == "요약·분류·판 짜기·재해석"


def test_accepts_by_use():
    assert defaults.accepts("here.model", "fable") and defaults.accepts("subagent.model_qa", "fable")
    assert not defaults.accepts("once.plan_model", "haiku") and not defaults.accepts("launch.model", "haiku")


def test_options_without_other_drivers_are_the_written_ones():
    """다른 구동기가 없으면 보기는 적어 둔 것과 차례까지 같다."""
    for s in defaults.SPECS:
        assert tuple(defaults.options_of(s)) == tuple(s.options), s.key


def test_common_values_do_not_ask_the_drivers(monkeypatch):
    """보기 안의 값과 세션 밖 칸은 구동기 플러그인을 싣지 않는다."""
    import driver
    monkeypatch.setattr(driver, "others", lambda: pytest.fail("구동기를 물었다"))
    for s in defaults.SPECS:
        for v, _label in s.options if s.pick else ():
            assert defaults.accepts_spec(s, v) and defaults.coerce_spec(s, v) == v
    assert not defaults.accepts("here.model", "fake-big") and not defaults.accepts("launch.model", "")


def _unload(monkeypatch):
    import driver
    monkeypatch.setattr(driver, "_TABLE", {})


@pytest.mark.parametrize("lock", [False, True])
def test_api_model_is_stored_and_survives_the_plugin_going_away(monkeypatch, tmp_path, lock):
    helpers.fake_driver(monkeypatch, tmp_path)
    assert defaults.accepts("launch.model", "fake-big") and defaults.reject("launch.model", "fake-big") == ""
    assert defaults.accepts("once.plan_model", "fake-big") and defaults.accepts("chat.model", "fake-small")
    assert not defaults.accepts("here.model", "fake-big") and not defaults.accepts("subagent.model_qa", "fake-big")
    assert not defaults.accepts("launch.model", "gpt")
    conn = tracker.connect()
    try:
        if lock:
            tracker.setting_set(conn, defaults.TEAM_PREFIX + "launch.model",
                                '{"value": "fake-big", "mode": "lock", "by": "a", "at": "2026-12-23T09:00:00", "seq": 1}')
        else:
            defaults.put(conn, "launch.model", "fake-big")
        got = defaults.resolve(conn, "launch.model")
        assert (got.value, got.src) == ("fake-big", "lock" if lock else "own")
        assert defaults.load(conn, "launch")["launch.model"] == "fake-big"
        _unload(monkeypatch)
        got = defaults.resolve(conn, "launch.model")
        assert got.value == "opus" and defaults.get(conn, "launch.model") == "opus"
        assert (got.src, got.own) == (("factory", None) if lock else ("own", "fake-big"))
        assert defaults.sweep_legacy(conn) == []
        helpers.fake_driver(monkeypatch, tmp_path)
        assert defaults.get(conn, "launch.model") == "fake-big"          # 다시 실으면 돌아온다
    finally:
        conn.close()


def test_options_follow_the_drivers_that_are_on(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)

    def values(on, key):
        _set(**{"driver.on": on})
        conn = tracker.connect()
        try:
            got = [v for v, _label in defaults.options_of(defaults.spec(key), conn)]
            assert [v for v, _label in defaults.session_options(conn).get(key, defaults.spec(key).options)] == got
            return got
        finally:
            conn.close()
    assert values("claude", "launch.model") == ["opus", "-", "sonnet", "fable"]
    assert values("both", "launch.model") == ["opus", "-", "sonnet", "fable", "fake-small", "fake-big"]
    assert values("api", "launch.model") == ["-", "fake-small", "fake-big"]
    assert values("api", "launch.next_model") == ["inherit", "-", "fake-small", "fake-big"]
    assert values("api", "chat.model") == ["", "fake-small", "fake-big"]
    assert values("api", "launch.effort") == ["-", "low", "high"]
    assert values("api", "here.model") == SHORT


def test_check_specs_refuses_an_unknown_pick():
    def one(**kw):
        return defaults.Spec("x.model", "ui", "모델", "", "select", (("opus", "opus"),), "opus", None, **kw)
    defaults.check_specs([(one(pick="session.model"), None)])
    with pytest.raises(ValueError, match="pick"):
        defaults.check_specs([(one(pick="session.models"), None)])


def test_launch_defaults_carry_an_api_model_only_when_it_is_on(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    conn = tracker.connect()
    try:
        defaults.put(conn, "launch.model", "fake-big")
        got = {}
        for on in ("both", "claude"):
            defaults.put(conn, "driver.on", on)
            got[on] = issues.launch_opts_default(conn)["model"]
        assert got == {"both": "fake-big", "claude": "opus"}
    finally:
        conn.close()
