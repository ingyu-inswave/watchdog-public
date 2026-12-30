"""달력 설정 셋(cal.overlay_personal·cal.work_id·cal.lead_min) — google 플러그인 설정 자리(⑥, 판 G #1022).

`tests/test_defaults.py`·`tests/test_settings_page.py` 의 달력 건을 옮겼다. 판정의 주인은 그대로다 —
`cal.overlay_personal` 은 `calsync.overlay_on`. `defaults.coerce` 는 그 판정과 동치일 뿐 대신하지 않는다.
옛 「달력 기본 뷰」(`cal.view`)는 #2348 판 3 에서 걷혔다 — 첫 보기 기억은 `plan.view`(`tests/test_plan_views.py`)."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calsync  # noqa: E402
import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402

CAL_KEYS = ("cal.overlay_personal", "cal.work_id")


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _set(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


def _vals(*keys):
    conn = tracker.connect()
    out = tuple(tracker.setting_get(conn, k, "") for k in keys)
    conn.close()
    return out


# ---- 자리 배선 ----------------------------------------------------------------

def test_plugin_registers_its_settings_with_their_groups():
    """셋은 플러그인 그룹 「달력·동기화」(cal)에, 넷은 「지난번 이야기」(premeet)에 선다 — 「달력 기본 뷰」(`cal.view`)는 판 3 에서 걷혔다.
    플러그인 칸은 핵심 칸 뒤, 플러그인 그룹은 핵심 그룹 뒤다."""
    reg = ghelpers.register()
    got = [(s.key, s.group, g) for s, g in reg.settings]
    assert got == [("cal.overlay_personal", "cal", ("cal", "달력·동기화")),
                   ("cal.work_id", "cal", ("cal", "달력·동기화")),
                   ("cal.lead_min", "cal", ("cal", "달력·동기화")),
                   *((f"premeet.{k}", "premeet", ("premeet", "지난번 이야기")) for k in ("on", "lead_min", "allday_at", "mail_days"))]
    # 콘솔이 실은 표에서: 핵심 칸 뒤, 핵심 그룹 뒤
    keys = defaults.keys()
    assert "cal.view" not in keys
    assert keys.index("cal.overlay_personal") > keys.index("steward.focus")
    order = [g for g, _t in defaults.GROUPS]      # 플러그인 그룹끼리의 차례는 실린 차례라 여기서 안 잰다(회의록도 제 그룹을 둔다)
    core = {s.group for s in defaults.SPECS[:keys.index("steward.focus") + 1]}
    assert order.index("cal") > max(order.index(g) for g in core)
    assert dict(defaults.GROUPS)["cal"] == "달력·동기화"


# ---- 공장값·판정 동치(옛 test_defaults) ------------------------------------------

def test_factory_cal_equals_owner_defaults():
    f = defaults.factory()
    assert f["cal.overlay_personal"] is True
    assert f["cal.work_id"] == "" and f["cal.lead_min"] == 15


def test_overlay_truthiness_is_explicit_zero_only():
    """일반 bool 은 "1" 만 켬. overlay 만 '명시 "0" 이어야 꺼짐'."""
    for raw in ("", "0", "1", "yes"):
        assert defaults.coerce("cal.overlay_personal", raw) is (raw != "0")


def test_cal_keys_match_owner_judgement():
    """주인 판정(calsync.overlay_on)과 raw ∈ {"","0","1"} 전수 동치."""
    for raw in ("", "0", "1"):
        _set(**{"cal.overlay_personal": raw})
        conn = tracker.connect()
        try:
            assert defaults.get(conn, "cal.overlay_personal") is \
                calsync.overlay_on(conn), raw
        finally:
            conn.close()


def test_work_id_accepts_gate_and_form_name():
    assert defaults.accepts("cal.work_id", "")
    assert defaults.accepts("cal.work_id", "abc%40group.calendar.google.com")
    assert not defaults.accepts("cal.work_id", "a b")
    assert defaults.form_name("cal.overlay_personal") == "cal_overlay_personal"


# ---- 설정 화면(옛 test_settings_page) ----------------------------------------------

def test_렌더는_달력_동기화_칸만_싣고_기본_뷰_칸은_없다():
    html = settings_page.render_page("T")
    assert "달력·동기화" in html and 'name="cal_work_id"' in html
    assert 'name="cal_view"' not in html and "달력 기본 뷰" not in html


def test_저장_라운드트립과_주인_판정():
    # `_form=settings` 는 화면 폼의 표식이다 — 이게 있어야 "안 실린 체크박스
    # = 0" 규칙이 돈다(부분 POST 는 보낸 키만 바꾼다, 아래 부분 POST 절).
    code, _b, loc = settings_page.handle_save(
        _f(token="T", _form="settings", merge_auto="1"))
    assert code == 200 and loc.startswith("/settings?done=") and "bad=" not in loc   # 전체 폼 저장은 쓴 칸 수를 싣는다(이슈 #20485)
    conn = tracker.connect()
    assert defaults.raw(conn, "merge.auto") == "1"         # 공장값과 같은 칸은 전체 폼이 쓰지 않는다(시안 12절) — 읽는 값은 그대로 켬
    # 체크 안 한 박스(overlay)는 폼에 안 실려도 "0" 으로 쓴다 — 안 쓰면
    # 마지막 켬을 영영 못 끈다(notifications 음소거와 같은 갈래).
    assert tracker.setting_get(conn, "cal.overlay_personal", "") == "0"
    # 주인 판정이 그 값을 그대로 읽는다
    assert calsync.overlay_on(conn) is False
    conn.close()


def test_걷힌_cal_view_폼_값은_저장되지_않는다():
    """옛 화면을 열어 둔 채 보낸 `cal_view` 는 모르는 칸이라 버려진다 — 옛 저장값은 `plan.view_pref` 가 읽기만 한다."""
    _set(**{"cal.view": "week"})
    settings_page.handle_save(_f(token="T", cal_view="day"))
    assert _vals("cal.view") == ("week",)


def test_work_id_라운드트립과_안_보낸_overlay_는_0():
    code, _b, loc = settings_page.handle_save(_f(
        token="T", _form="settings", cal_work_id="work-cal@example.com"))
    assert code == 200 and loc.startswith("/settings?done=") and "bad=" not in loc   # 전체 폼 저장은 쓴 칸 수를 싣는다(이슈 #20485)
    conn = tracker.connect()
    d = defaults.load(conn)
    conn.close()
    assert d["cal.work_id"] == "work-cal@example.com"
    assert d["cal.overlay_personal"] is False


def test_부분_POST_는_달력_칸을_안_덮는다():
    """`bin/console post /settings/save launch_model=sonnet` 가 전체 폼으로 읽히면 overlay 가 "0",
    work_id 가 "" 로 덮인다(독립 리뷰 Important 2 실측). 표식이 없으면 보낸 키만 쓴다."""
    _set(**{"cal.overlay_personal": "1", "cal.work_id": "work-cal@example.com"})
    settings_page.handle_save(_f(token="T", launch_model="sonnet"))
    assert _vals(*CAL_KEYS) == ("1", "work-cal@example.com")
    settings_page.handle_save(_f(token="T", cal_overlay_personal="0"))
    assert _vals("cal.overlay_personal") == ("0",)
