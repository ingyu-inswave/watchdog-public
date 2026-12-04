"""달력 설정 셋(cal.view·cal.overlay_personal·cal.work_id) — google 플러그인 설정 자리(⑥, 판 G #1022).

`tests/test_defaults.py`·`tests/test_settings_page.py` 의 달력 건을 옮겼다. 판정의 주인은 그대로다 —
`cal.view` 는 `calendar_page.view_of`(`_view_pref`), `cal.overlay_personal` 은 `calsync.overlay_on`.
`defaults.coerce` 는 그 판정과 동치일 뿐 대신하지 않는다."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page  # noqa: E402
import calsync  # noqa: E402
import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402

CAL_KEYS = ("cal.view", "cal.overlay_personal", "cal.work_id")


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

def test_plugin_registers_the_three_cal_settings_with_their_groups():
    """`cal.view` 는 핵심 그룹 「화면·동작」(ui)에, 둘은 플러그인 그룹 「달력·동기화」(cal)에 선다.
    플러그인 칸은 핵심 칸 뒤, 플러그인 그룹은 핵심 그룹 뒤다."""
    reg = ghelpers.register()
    got = [(s.key, s.group, g) for s, g in reg.settings]
    assert got == [("cal.view", "ui", None),
                   ("cal.overlay_personal", "cal", ("cal", "달력·동기화")),
                   ("cal.work_id", "cal", ("cal", "달력·동기화"))]
    # 콘솔이 실은 표에서: 핵심 칸 뒤, 핵심 그룹 뒤
    keys = defaults.keys()
    assert keys.index("cal.view") > keys.index("steward.focus")
    assert [g for g, _t in defaults.GROUPS][-1] == "cal"
    assert dict(defaults.GROUPS)["cal"] == "달력·동기화"


# ---- 공장값·판정 동치(옛 test_defaults) ------------------------------------------

def test_factory_cal_equals_owner_defaults():
    f = defaults.factory()
    assert f["cal.view"] == calendar_page.view_of("")
    assert f["cal.overlay_personal"] is True
    assert f["cal.work_id"] == ""


def test_overlay_truthiness_is_explicit_zero_only():
    """일반 bool 은 "1" 만 켬. overlay 만 '명시 "0" 이어야 꺼짐'."""
    for raw in ("", "0", "1", "yes"):
        assert defaults.coerce("cal.overlay_personal", raw) is (raw != "0")


def test_cal_keys_match_owner_judgement():
    """주인 판정(calendar_page.view_of·calsync.overlay_on)과 raw ∈ {"","0","1"}(+뷰 이름) 전수 동치."""
    for raw in ("", "0", "1"):
        _set(**{"cal.overlay_personal": raw})
        conn = tracker.connect()
        try:
            assert defaults.get(conn, "cal.overlay_personal") is \
                calsync.overlay_on(conn), raw
        finally:
            conn.close()
    for raw in ("", "0", "1", "month", "week", "day", "yearly"):
        assert defaults.coerce("cal.view", raw) == calendar_page.view_of(raw)


def test_work_id_accepts_gate_and_form_name():
    assert defaults.accepts("cal.work_id", "")
    assert defaults.accepts("cal.work_id", "abc%40group.calendar.google.com")
    assert not defaults.accepts("cal.work_id", "a b")
    assert defaults.form_name("cal.overlay_personal") == "cal_overlay_personal"


def test_cal_view_choices_are_calendar_page_views():
    """선택지의 SOT 는 `calendar_page.VIEWS` — 옛 `defaults.VIEWS`·`settings_page.VIEWS` 복제 상수는 없다."""
    assert defaults.choices("cal.view") == calendar_page.VIEWS
    assert not hasattr(defaults, "VIEWS") and not hasattr(settings_page, "VIEWS")
    assert dict(defaults.spec("cal.view").options) == {"month": "월", "week": "주", "day": "일"}


# ---- 설정 화면(옛 test_settings_page) ----------------------------------------------

def test_렌더_저장값_반영_cal_view():
    _set(**{"cal.view": "week"})
    html = settings_page.render_page("T")
    assert '<option value="week" selected>' in html
    assert "달력·동기화" in html and 'name="cal_work_id"' in html


def test_저장_라운드트립과_주인_판정():
    # `_form=settings` 는 화면 폼의 표식이다 — 이게 있어야 "안 실린 체크박스
    # = 0" 규칙이 돈다(부분 POST 는 보낸 키만 바꾼다, 아래 부분 POST 절).
    code, _b, loc = settings_page.handle_save(
        _f(token="T", _form="settings", cal_view="day", merge_auto="1"))
    assert (code, loc) == (200, "/settings")
    conn = tracker.connect()
    assert tracker.setting_get(conn, "cal.view", "") == "day"
    assert tracker.setting_get(conn, "merge.auto", "") == "1"
    # 체크 안 한 박스(overlay)는 폼에 안 실려도 "0" 으로 쓴다 — 안 쓰면
    # 마지막 켬을 영영 못 끈다(notifications 음소거와 같은 갈래).
    assert tracker.setting_get(conn, "cal.overlay_personal", "") == "0"
    # 주인 판정이 그 값을 그대로 읽는다
    assert calsync.overlay_on(conn) is False
    conn.close()


def test_저장은_모르는_뷰를_버린다():
    _set(**{"cal.view": "week"})
    settings_page.handle_save(_f(token="T", cal_view="yearly"))
    assert _vals("cal.view") == ("week",)


def test_work_id_라운드트립과_안_보낸_overlay_는_0():
    code, _b, loc = settings_page.handle_save(_f(
        token="T", _form="settings", cal_work_id="work-cal@example.com"))
    assert (code, loc) == (200, "/settings")
    conn = tracker.connect()
    d = defaults.load(conn)
    conn.close()
    assert d["cal.work_id"] == "work-cal@example.com"
    assert d["cal.overlay_personal"] is False


def test_부분_POST_는_달력_칸을_안_덮는다():
    """`bin/console post /settings/save launch_model=sonnet` 가 전체 폼으로 읽히면 overlay 가 "0",
    work_id 가 "" 로 덮인다(독립 리뷰 Important 2 실측). 표식이 없으면 보낸 키만 쓴다."""
    _set(**{"cal.overlay_personal": "1", "cal.work_id": "work-cal@example.com",
            "cal.view": "week"})
    settings_page.handle_save(_f(token="T", launch_model="sonnet"))
    assert _vals(*CAL_KEYS) == ("week", "1", "work-cal@example.com")
    settings_page.handle_save(_f(token="T", cal_overlay_personal="0"))
    assert _vals("cal.overlay_personal") == ("0",)
