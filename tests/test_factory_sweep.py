"""콘솔이 뜰 때 옛 설정 행 지우기(이슈 #20509 작업 3).

표지(`team.own.<키>`)가 없고 지금 공장값과 같은 행, 공장 이름과 같은 메뉴·묶음 이름을 지운다. 지우기 앞뒤로 사람이 보는 값은
모든 칸에서 같아야 한다."""
import inspect
import json
import os
import re
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import console  # noqa: E402
import defaults  # noqa: E402
import mymenu  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
import view  # noqa: E402
from test_view_js import _run  # noqa: E402

OLD = "2000-01-01T00:00:00"


def _set(conn, key, value):
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated", (key, value, OLD))
    conn.commit()


def _keys(conn):
    return {r[0] for r in conn.execute("SELECT key FROM setting")}


def _dump(conn):
    return sorted(tuple(r) for r in conn.execute("SELECT key, value, updated FROM setting"))


def _team(conn, key, value, mode):
    _set(conn, defaults.TEAM_PREFIX + key,
         json.dumps({"value": value, "mode": mode, "by": "admin", "at": "2026-12-21 10:00:00", "seq": 7}))


def _other(s):
    """공장값과 다르고 저장 게이트를 지나는 값 — 팀 값 씨앗. 못 고르면 None."""
    if s.kind == "select":
        return next((o for o, _l in s.options if o != s.default), None)
    if s.kind == "bool":
        return "0" if str(s.default) != "0" else "1"
    if s.kind == "int":
        return next((str(o) for o, _l in s.options if o != s.default), None)
    return None


def _seen(conn):
    """사람이 보는 것 — 칸마다 (값, 저장 글, 출처, 내 값, 팀 사본)과 `load`."""
    got = {}
    for s in defaults.SPECS:
        r = defaults.resolve_spec(conn, s)
        got[s.key] = (r.value, r.raw, r.src, r.own, r.team)
    return got, defaults.load(conn)


# ---- 설정 행 ------------------------------------------------------------------

def test_only_unmarked_factory_rows_go(conn):
    _set(conn, "launch.effort", "-")                        # 표지 없음·공장값과 같음 → 지운다
    _set(conn, "merge.auto", "1")                           # 표지 있음 → 남는다
    _set(conn, defaults.OWN_PREFIX + "merge.auto", "1")
    _set(conn, "launch.model", "sonnet")                    # 값이 다르다 → 남고 내 값 표지를 단다
    _set(conn, "launch.spawn_cap", "banana")                # 꼴이 틀림 → 남는다
    _set(conn, "issues.order_urgent", "yes")                # 켬·끔은 0·1 만 → 남는다
    _set(conn, "desk.window", "no-such")
    _set(conn, mymenu.KEY, '["/issues"]')
    _set(conn, "merge.halted", "")                          # 칸이 아닌 행
    before = _keys(conn)
    assert defaults.sweep_legacy(conn) == ["launch.effort"]
    assert _keys(conn) == before - {"launch.effort"} | {defaults.OWN_PREFIX + "launch.model"}


def test_every_factory_row_goes_and_nothing_seen_changes(conn):
    """모든 핵심 칸에 공장값 행을 깔고 팀 기본값·잠금·깨진 사본을 섞는다 — 보이는 값은 지우기 앞뒤가 같다."""
    for i, s in enumerate(defaults.SPECS):
        _set(conn, s.key, str(s.default))
        alt = _other(s)
        r = i % 4
        if r == 1 and alt is not None:
            _team(conn, s.key, alt, "default")
        elif r == 2 and alt is not None:
            _team(conn, s.key, alt, "lock")
        elif r == 3:
            _set(conn, defaults.TEAM_PREFIX + s.key, "{broken")
    before = _seen(conn)
    theme = view.state(conn, None)
    assert sorted(defaults.sweep_legacy(conn)) == sorted(s.key for s in defaults.SPECS)
    assert _seen(conn) == before
    after = view.state(conn, None)
    for k in ("theme", "fz_desk", "fz_phone", "raw", "lock", "team_lock"):
        assert after[k] == theme[k], k
    assert not {s.key for s in defaults.SPECS} & _keys(conn)


def test_secret_row_stays(conn, monkeypatch):
    sec = defaults.Spec("x.token", "ui", "t", "h", "secret", (), "", re.compile(r"[a-z]*"))
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS + (sec,))
    _set(conn, "x.token", "")
    assert defaults.sweep_legacy(conn) == []
    assert "x.token" in _keys(conn)


def test_view_row_delete_keeps_at(conn):
    _set(conn, "view.theme", "default")
    before = view.state(conn, None)
    assert defaults.sweep_legacy(conn) == ["view.theme"]
    after = view.state(conn, None)
    assert after["at"] == before["at"] and after["theme"] == before["theme"]


def test_second_sweep_changes_nothing(conn):
    _set(conn, "view.theme", "default")
    _set(conn, "launch.effort", "-")
    _set(conn, mymenu.NAMES_KEY, '{"name": {"/plan": "일정"}, "tab": {}}')
    _set(conn, mymenu.TOOLS_KEY, '{"order": [], "hide": [], "names": {"/inbox": "챙기기"}}')
    defaults.sweep_legacy(conn)
    mymenu.sweep_factory_names(conn)
    once = _dump(conn)
    assert defaults.sweep_legacy(conn) == [] and mymenu.sweep_factory_names(conn) == 0
    assert _dump(conn) == once


# ---- 메뉴 이름·묶음 이름 ------------------------------------------------------

def _row(conn, key):
    r = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def test_menu_name_equal_to_factory_goes_others_stay(conn):
    assert ui.factory_name("/plan") == "일정" and ui.factory_name("/code") == "코드"
    _set(conn, mymenu.NAMES_KEY, json.dumps(
        {"name": {"/plan": "일정", "/code": "코드 보기", "/no-such": "x"}, "tab": {"/merge": "머지"}}, ensure_ascii=False))
    assert mymenu.sweep_factory_names(conn) == 1
    assert _row(conn, mymenu.NAMES_KEY) == json.dumps(
        {"name": {"/code": "코드 보기", "/no-such": "x"}, "tab": {"/merge": "머지"}}, ensure_ascii=False)


def test_menu_names_row_goes_when_both_empty_and_stays_with_tab(conn):
    _set(conn, mymenu.NAMES_KEY, '{"name": {"/plan": "일정"}, "tab": {}}')
    assert mymenu.sweep_factory_names(conn) == 1
    assert _row(conn, mymenu.NAMES_KEY) is None
    _set(conn, mymenu.NAMES_KEY, json.dumps({"name": {"/plan": "일정"}, "tab": {"/plan": "일"}}, ensure_ascii=False))
    assert mymenu.sweep_factory_names(conn) == 1
    assert _row(conn, mymenu.NAMES_KEY) == json.dumps({"name": {}, "tab": {"/plan": "일"}}, ensure_ascii=False)


def test_name_with_plugin_short_label_is_kept_unless_own_tab(conn, monkeypatch):
    """공장 짧은 이름이 있는 화면은 내 이름을 지우면 하단 탭 글이 짧은 이름으로 바뀐다 — 내 짧은 이름이 없으면 둔다."""
    monkeypatch.setattr(ui, "TAB_LABELS", {"/plan": "짧게", "/code": "짧게"})
    row = json.dumps({"name": {"/plan": "일정"}, "tab": {}}, ensure_ascii=False)
    _set(conn, mymenu.NAMES_KEY, row)
    assert mymenu.sweep_factory_names(conn) == 0
    assert _row(conn, mymenu.NAMES_KEY) == row
    _set(conn, mymenu.NAMES_KEY, json.dumps({"name": {"/code": "코드"}, "tab": {"/code": "코"}}, ensure_ascii=False))
    assert mymenu.sweep_factory_names(conn) == 1


def test_group_name_equal_to_factory_goes_order_and_hide_stay(conn):
    order = [["/inbox", ["/inbox"]], ["+1", ["/plan"]]]
    _set(conn, mymenu.TOOLS_KEY, json.dumps(
        {"order": order, "hide": ["/code"], "names": {"/inbox": "챙기기", "+1": "새 묶음", "/docs": "자료"},
         "gone": ["/infra"]}, ensure_ascii=False))
    assert mymenu.sweep_factory_names(conn) == 1
    assert _row(conn, mymenu.TOOLS_KEY) == json.dumps(
        {"order": order, "hide": ["/code"], "names": {"+1": "새 묶음", "/docs": "자료"}, "gone": ["/infra"]},
        ensure_ascii=False)


def test_group_names_key_dropped_when_empty_row_stays(conn):
    _set(conn, mymenu.TOOLS_KEY, '{"order": [], "hide": ["/code"], "names": {"/inbox": "챙기기"}}')
    assert mymenu.sweep_factory_names(conn) == 1
    assert _row(conn, mymenu.TOOLS_KEY) == '{"order": [], "hide": ["/code"]}'


@pytest.mark.parametrize("raw", ["{broken", "[1]", '{"name": 3, "names": []}', '{"name": {"/no-such": null}}',
                                 '{"names": {"+9": null}}', ""])
def test_broken_menu_rows_are_left_alone(conn, raw):
    _set(conn, mymenu.NAMES_KEY, raw)
    _set(conn, mymenu.TOOLS_KEY, raw)
    before = _dump(conn)
    assert mymenu.sweep_factory_names(conn) == 0
    assert _dump(conn) == before


# ---- 콘솔 ---------------------------------------------------------------------

def test_console_sweep_prints_one_line(conn, capsys):
    _set(conn, "launch.effort", "-")
    _set(conn, mymenu.NAMES_KEY, '{"name": {"/plan": "일정"}, "tab": {}}')
    console._factory_sweep()
    out = capsys.readouterr().out
    assert out == "옛 설정 행 2개를 지웠다: launch.effort, 메뉴·묶음 이름 1개\n"
    console._factory_sweep()
    assert capsys.readouterr().out == ""


def test_console_sweep_drops_filed_items_that_became_factory(conn, monkeypatch, capsys):
    """업데이트로 올린 값이 공장값이 됐으면 다음에 콘솔이 뜰 때 기록에서 걷힌다. 화면에 안 서는 일이라 줄도 안 남긴다."""
    seen = []
    monkeypatch.setattr(console.factory_basket, "prune", lambda c: seen.append(c) or 1)
    console._factory_sweep()
    assert len(seen) == 1 and capsys.readouterr().out == ""


@pytest.mark.parametrize("target", ["connect", "sweep_legacy", "sweep_factory_names", "prune"])
def test_console_sweep_db_error_does_not_stop_start(conn, monkeypatch, capsys, target):
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    owner = {"connect": tracker, "sweep_legacy": defaults, "sweep_factory_names": mymenu, "prune": console.factory_basket}[target]
    _set(conn, "launch.effort", "-")
    monkeypatch.setattr(owner, target, boom)
    console._factory_sweep()
    got = capsys.readouterr()
    assert "database is locked" in got.err
    if target in ("sweep_factory_names", "prune"):             # 앞에서 지운 것은 그대로 알린다
        assert "launch.effort" in got.out


def test_main_sweeps_after_site_hide_before_recover():
    src = inspect.getsource(console.main)
    assert src.index("apply_site_hide()") < src.index("_factory_sweep()") < src.index("_temp_recover()")


# ---- 사람이 고른 옛 값과 동시 저장(이슈 #20509 리뷰) ------------------------------

EFFORT, EFFORT_OWN = "launch.effort", defaults.OWN_PREFIX + "launch.effort"


def _factory(monkeypatch, key, value):
    """다음 판이 이 칸의 공장값을 바꾼 것처럼."""
    new = defaults._BY_KEY[key]._replace(default=value)
    monkeypatch.setattr(defaults, "SPECS", tuple(new if s.key == key else s for s in defaults.SPECS))
    monkeypatch.setitem(defaults._BY_KEY, key, new)


def test_old_chosen_value_survives_factory_catching_up_and_moving_on(conn, monkeypatch):
    """표지 없는 옛 「높음」(공장값 `-`) → 공장값이 「높음」이 된 판 → 공장값이 「낮음」이 된 판. 사람이 고른 값은 끝까지 「높음」이다."""
    _set(conn, EFFORT, "high")
    for factory in ("-", "high", "low"):
        _factory(monkeypatch, EFFORT, factory)
        assert defaults.sweep_legacy(conn) == []
        r = defaults.resolve(conn, EFFORT)
        assert (r.value, r.src, r.own) == ("high", "own", "high"), factory
    defaults.follow_team(conn, EFFORT)                      # 「공장값 따르기」는 행과 표지를 함께 지운다
    assert not {EFFORT, EFFORT_OWN} & _keys(conn)
    assert defaults.sweep_legacy(conn) == [] and defaults.get(conn, EFFORT) == "low"


def test_marking_changes_nothing_seen_and_only_deletions_are_told(conn, capsys):
    """공장값과 다른 옛 행 전부에 팀 기본값·잠금·깨진 사본을 섞는다 — 보이는 값도, 보기 값의 때도 그대로이고 두 번째는 아무것도 안 쓴다."""
    want = set()
    for i, s in enumerate(defaults.SPECS):
        alt = _other(s)
        if alt is None:
            continue
        _set(conn, s.key, alt)
        want.add(defaults.OWN_PREFIX + s.key)
        if i % 4 in (1, 2):
            _team(conn, s.key, str(s.default), ("default", "lock")[i % 4 - 1])
        elif i % 4 == 3:
            _set(conn, defaults.TEAM_PREFIX + s.key, "{broken")
    assert {defaults.OWN_PREFIX + k for k in ("view.theme", "view.fz_desk")} <= want
    seen, shown = _seen(conn), view.state(conn, None)
    console._factory_sweep()
    assert capsys.readouterr().out == ""
    assert _seen(conn) == seen and view.state(conn, None) == shown
    assert {k for k in _keys(conn) if k.startswith(defaults.OWN_PREFIX)} == want
    once = _dump(conn)
    assert defaults.sweep_legacy(conn) == [] and _dump(conn) == once


def test_broken_and_secret_rows_get_no_mark(conn, monkeypatch):
    sec = defaults.Spec("x.token", "ui", "t", "h", "secret", (), "", re.compile(r"[a-z]*"))
    monkeypatch.setattr(defaults, "SPECS", defaults.SPECS + (sec,))
    _set(conn, "x.token", "abc")
    _set(conn, EFFORT, "없는 값")
    before = _dump(conn)
    assert defaults.sweep_legacy(conn) == [] and _dump(conn) == before


def test_value_saved_during_sweep_is_not_lost(conn):
    """읽은 뒤 지우기 앞에 다른 연결이 같은 칸을 저장하려 하면 쓰기 자물쇠가 막는다 — 저장은 지우기가 끝난 뒤에 되고, 지워지지 않는다."""
    _set(conn, EFFORT, "-")
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    other = sqlite3.connect(path, timeout=0, check_same_thread=False)
    tries = []

    def save():
        try:
            other.execute("UPDATE setting SET value='high' WHERE key=?", (EFFORT,))
            other.commit()
            tries.append("saved")
        except sqlite3.OperationalError:
            other.rollback()
            tries.append("locked")

    conn.set_trace_callback(lambda q: save() if q.startswith("DELETE FROM setting") and not tries else None)
    defaults.sweep_legacy(conn)
    conn.set_trace_callback(None)
    assert tries == ["locked"]
    defaults.put(other, EFFORT, "high")
    other.close()
    assert defaults.sweep_legacy(conn) == [] and defaults.get(conn, EFFORT) == "high"


def test_sweep_failure_rolls_back_and_frees_the_lock(conn, monkeypatch):
    _set(conn, "view.theme", "default")
    _set(conn, EFFORT, "high")
    before = _dump(conn)

    def boom(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(view, "settle", boom)
    with pytest.raises(sqlite3.OperationalError):
        defaults.sweep_legacy(conn)
    assert not conn.in_transaction and _dump(conn) == before


def test_sweep_inside_callers_transaction_leaves_it_open(conn):
    _set(conn, EFFORT, "-")
    before = _dump(conn)
    conn.execute("INSERT INTO setting(key, value, updated) VALUES('x.mine', '1', '')")
    assert defaults.sweep_legacy(conn) == [EFFORT] and conn.in_transaction
    conn.rollback()
    assert _dump(conn) == before


def test_swept_view_key_does_not_take_a_stale_device_value(conn):
    """보기 값 화면이 생기기 전(`talk:fz`·`talk:theme`) 뒤로 안 연 기기 — 서버에 값이 있었으니 지운 뒤에도 옛 기기 값을 올리지 않는다.
    한 번도 값이 없던 칸은 예전처럼 옮긴다."""
    _set(conn, "view.fz_desk", "14")

    def posts():
        attrs = dict(re.findall(r' (data-[a-z-]+)="([^"]*)"', view.root_attrs(view.state(conn, None))))
        r = _run("", pre="store['talk:fz'] = '18'; store['talk:theme'] = 'term-dark'", attrs=attrs)
        return sorted(k for c in r["calls"] for k in re.findall(r"view_[a-z_]+", c["body"]))
    before, at = posts(), view.state(conn, None)["at"]
    assert not any("fz" in k for k in before) and any("theme" in k for k in before)
    assert defaults.sweep_legacy(conn) == ["view.fz_desk"]
    assert posts() == before
    st = view.state(conn, None)
    assert st["unset"] == ("view.theme", "view.fz_phone", "view.talk_gap", "view.talk_font") and st["at"] == at


def test_swept_view_key_is_remembered_beside_a_later_row(conn):
    """다른 보기 행이 더 늦어 `at` 표지가 필요 없을 때도 기록은 남고, 기록이 `at` 을 움직이지 않는다. 두 번 나눠 지워도 둘 다 남는다."""
    _set(conn, "view.fz_desk", "14")
    conn.execute("INSERT INTO setting(key, value, updated) VALUES('view.theme', 'term-dark', '2026-12-11T10:00:00')")
    conn.commit()
    at = view.state(conn, None)["at"]
    assert defaults.sweep_legacy(conn) == ["view.fz_desk"]
    _set(conn, "view.fz_phone", "14")
    assert defaults.sweep_legacy(conn) == ["view.fz_phone"]
    st = view.state(conn, None)
    assert st["unset"] == ("view.talk_gap", "view.talk_font") and st["at"] == at and st["theme"] == "term-dark"


def test_following_a_view_key_does_not_take_a_stale_device_value(conn):
    """「공장값 따르기」·「팀 기본값 따르기」로 행이 사라진 보기 칸도 「값 없음」이 아니다 — 오래 안 연 기기가 옛 값을 다시 내 값으로 올리지 않는다."""
    assert "view.theme" in view.state(conn, None)["unset"]
    defaults.follow_team(conn, "view.theme")                    # 지울 것이 없으면 아무것도 안 적는다
    assert "view.theme" in view.state(conn, None)["unset"]
    defaults.put(conn, "view.theme", "term-dark", None)
    defaults.follow_team(conn, "view.theme")
    st = view.state(conn, None)
    assert "view.theme" not in st["unset"] and st["raw"]["view.theme"] == defaults.spec("view.theme").default
