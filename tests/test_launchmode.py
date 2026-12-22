"""이슈의 방향(이슈 #20611) — 보기 다섯, 자동·손 발사가 방향을 고르는 차례, 기존 관제소의 이행."""
import sqlite3
import threading

import pytest

import defaults
import launchmode
import secretary_ledger
import team_fixture
import tracker

TEAM = 301


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _issue(conn, mode="", **kw):
    iid = tracker.create(conn, kw.pop("title", "이슈"), size="S", **kw)
    if mode:
        launchmode.record(conn, iid, mode)
    return iid


def _row(conn, iid):
    return tracker.get(conn, iid)


# ---- 보기와 공장값 -------------------------------------------------------------

def test_options_run_from_least_to_most():
    assert defaults.SESSION_MODE_OPTIONS == (
        ("probe", "조사만 — 코드는 안 고친다"),
        ("design", "설계까지 — 방법만 내고 멈춘다"),
        ("approve", "설계 확인 — 승인하면 끝까지"),
        ("review", "머지 전 확인 — 만들고 멈춘다"),
        ("do", "처리 — 묻지 않고 끝까지"))
    assert defaults.AUTO_MODE_OPTIONS == (("same", "위 방향과 같게"),) + defaults.SESSION_MODE_OPTIONS


def test_factory_values():
    f = defaults.factory("launch")
    assert (f["launch.mode"], f["launch.auto_mode"], f["launch.spawn_mode"]) == ("review", "same", "same")


def test_every_mode_has_two_help_lines():
    assert tuple(defaults.SESSION_MODE_HELP) == defaults.SESSION_MODES
    assert all(len(v) == 2 and all(v) for v in defaults.SESSION_MODE_HELP.values())
    # 원래 코드에 합치는 방향은 「머지」를 풀어 쓴다
    for mode in ("approve", "review", "do"):
        assert "원래 코드에 합친다(머지)" in defaults.SESSION_MODE_HELP[mode][1]
    assert defaults.SESSION_MODE_HELP["probe"][1] == defaults.SESSION_MODE_HELP["design"][1] == "없음"


# ---- 값 읽기와 적기 -------------------------------------------------------------

@pytest.mark.parametrize("raw, want", [("do", "do"), ("approve", "approve"), ("", ""), (None, ""), ("same", ""), ("구현", "")])
def test_clean_and_recorded_drop_unknown_values(raw, want):
    assert launchmode.clean(raw) == want
    assert launchmode.recorded({"launch_mode": raw}) == want


def test_recorded_of_missing_row_or_column_is_blank(conn):
    assert launchmode.recorded(None) == "" and launchmode.recorded({"id": 1}) == ""
    assert launchmode.recorded(conn.execute("SELECT 1 AS id").fetchone()) == ""


def test_record_writes_only_the_column(conn):
    iid = _issue(conn)
    conn.execute("UPDATE issue SET updated='2026-01-01T00:00:00' WHERE id=?", (iid,))
    conn.commit()
    before = _row(conn, iid)
    launchmode.record(conn, iid, "review")
    assert not conn.in_transaction
    assert _row(conn, iid) == {**before, "launch_mode": "review"}


def test_record_ignores_unknown_mode_and_missing_issue(conn):
    iid = _issue(conn, "approve")
    launchmode.record(conn, iid, "구현")
    launchmode.record(conn, 999999, "do")
    assert launchmode.recorded(_row(conn, iid)) == "approve"


def test_record_joins_the_callers_transaction(conn):
    iid = _issue(conn)
    conn.execute("UPDATE issue SET prio='high' WHERE id=?", (iid,))
    launchmode.record(conn, iid, "do")
    assert conn.in_transaction
    conn.rollback()
    assert launchmode.recorded(_row(conn, iid)) == ""


@pytest.mark.parametrize("kw", [{"tags": secretary_ledger.TAG}, {"tags": f"x,{secretary_ledger.TEMP_TAG}"},
                                {"tags": tracker.COORD_TAG}, {"kind": tracker.CHAT_KIND}])
def test_record_skips_issues_that_take_no_mode(conn, kw):
    iid = _issue(conn, **kw)
    assert not launchmode.takes_mode(_row(conn, iid))
    launchmode.record(conn, iid, "review")
    assert _row(conn, iid)["launch_mode"] == ""


def test_plain_issue_takes_a_mode(conn):
    assert launchmode.takes_mode(_row(conn, _issue(conn, tags="repo:edge")))
    assert not launchmode.takes_mode(None)


# ---- 자동 회차의 차례 ------------------------------------------------------------

def _settings(conn, mode="review", auto="same", spawn="same"):
    for k, v in (("launch.mode", mode), ("launch.auto_mode", auto), ("launch.spawn_mode", spawn)):
        tracker.setting_set(conn, k, v)


def test_auto_recorded_mode_beats_everything(conn):
    _settings(conn, "do", auto="probe", spawn="probe")
    parent = _issue(conn, "review")
    row = _row(conn, _issue(conn, "design", parent_id=parent))
    for first in ("", "auto", "spawn"):
        assert launchmode.auto(conn, row, first=first) == "design"


def test_auto_first_round_uses_its_own_setting_before_the_parent(conn):
    _settings(conn, "do", auto="probe", spawn="design")
    row = _row(conn, _issue(conn, parent_id=_issue(conn, "review")))
    assert launchmode.auto(conn, row, first="auto") == "probe"
    assert launchmode.auto(conn, row, first="spawn") == "design"
    # 후속과 다음 판은 같은 일을 잇는 것이라 그 칸을 안 본다
    assert launchmode.auto(conn, row) == "review"


def test_auto_same_falls_through_to_the_parent_then_the_setting(conn):
    _settings(conn, "do")
    child = _row(conn, _issue(conn, parent_id=_issue(conn, "approve")))
    alone = _row(conn, _issue(conn))
    for first in ("", "auto", "spawn"):
        assert launchmode.auto(conn, child, first=first) == "approve"
        assert launchmode.auto(conn, alone, first=first) == "do"


@pytest.mark.parametrize("mode", ["do", "design", "probe", ""])
def test_auto_inherits_only_gated_modes(conn, mode):
    _settings(conn, "approve")
    row = _row(conn, _issue(conn, parent_id=_issue(conn, mode)))
    assert launchmode.auto(conn, row) == "approve"


def _opened_by(conn, bg, **kw):
    return _row(conn, _issue(conn, src=("cli", "issue-new", bg), **kw))


def test_auto_inherits_from_the_issue_of_the_session_that_opened_it(conn):
    _settings(conn, "do")
    origin = _issue(conn, "review")
    tracker.add_session(conn, origin, "s1", bg_id="aaaa1111")
    row = _opened_by(conn, "aaaa1111")
    assert row["parent_id"] is None
    assert launchmode.auto(conn, row, first="spawn") == "review"
    assert launchmode.auto(conn, _opened_by(conn, "bbbb2222")) == "do"        # 어느 이슈에도 안 붙은 세션


def test_opener_is_the_launched_issue_not_one_attached_later(conn):
    _settings(conn, "do")
    origin, other = _issue(conn, "review"), _issue(conn, "do")
    tracker.add_session(conn, origin, "s1", bg_id="aaaa1111")
    row = _opened_by(conn, "aaaa1111")
    for iid in (other, row["id"]):                     # 새 이슈 자신에 붙어도 자기를 낳은 이슈로 치지 않는다
        conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, origin) VALUES(?, '', '', 'aaaa1111', 'commit')",
                     (iid,))
    conn.commit()
    assert launchmode.auto(conn, row) == "review"


def test_parent_wins_over_the_opening_session(conn):
    _settings(conn, "do")
    origin = _issue(conn, "review")
    tracker.add_session(conn, origin, "s1", bg_id="aaaa1111")
    assert launchmode.auto(conn, _opened_by(conn, "aaaa1111", parent_id=_issue(conn, "do"))) == "do"


def test_auto_falls_back_to_the_setting_when_the_lookup_breaks(conn):
    _settings(conn, "approve")
    row = _opened_by(conn, "aaaa1111")
    conn.execute("ALTER TABLE issue_session RENAME TO gone")
    assert launchmode.auto(conn, row) == "approve"


def test_setting_reads_factory_for_unknown_value(conn):
    assert launchmode.setting(conn) == "review"
    tracker.setting_set(conn, "launch.mode", "구현")
    assert launchmode.setting(conn) == "review"
    tracker.setting_set(conn, "launch.mode", "do")
    assert launchmode.setting(conn) == "do"


# ---- 사람이 누르는 폼, 이어받기, 권한 모드 --------------------------------------------

@pytest.mark.parametrize("mode, sessions, want", [
    ("review", 3, "review"), ("design", 0, "design"), ("design", 1, "do"), ("probe", 2, "do"), ("", 0, "do")])
def test_manual_start_value(conn, mode, sessions, want):
    _settings(conn, "do")
    assert launchmode.manual(conn, _row(conn, _issue(conn, mode)), sessions=sessions) == want


def test_carried_keeps_even_a_stopping_mode(conn):
    _settings(conn, "do")
    assert launchmode.carried(conn, _row(conn, _issue(conn, "design"))) == "design"
    assert launchmode.carried(conn, _row(conn, _issue(conn))) == "do"


@pytest.mark.parametrize("mode, perm, want", [
    ("review", "plan", "design"), ("approve", "plan", "design"), ("do", "plan", "design"), ("probe", "plan", "probe"),
    ("design", "plan", "design"), ("review", "-", "review"), ("do", "", "do"), ("do", None, "do")])
def test_plan_permission_pulls_the_mode_down_to_design(mode, perm, want):
    assert launchmode.with_perm(mode, perm) == want


# ---- 이슈 칸 저장 ---------------------------------------------------------------

def test_update_accepts_only_listed_modes(conn):
    iid = _issue(conn)
    for mode in defaults.SESSION_MODES + ("",):
        assert tracker.update(conn, iid, launch_mode=mode) and _row(conn, iid)["launch_mode"] == mode
    tracker.update(conn, iid, launch_mode="review")
    for bad in ("same", "구현", None):
        assert not tracker.update(conn, iid, launch_mode=bad, title="안 바뀜")
    assert (_row(conn, iid)["launch_mode"], _row(conn, iid)["title"]) == ("review", "이슈")


def test_mode_of_a_team_issue_stays_on_this_pc(conn):
    team_fixture.joined(conn, login="me")
    team_fixture.team_issue(conn, TEAM, assignee="me", size="S")
    n = conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]
    assert tracker.update(conn, TEAM, launch_mode="approve")
    launchmode.record(conn, TEAM, "review")
    assert _row(conn, TEAM)["launch_mode"] == "review"
    assert conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == n


def test_deleting_an_issue_drops_its_approvals(conn):
    a, b = _issue(conn), _issue(conn)
    for iid in (a, b):
        conn.execute("INSERT INTO launch_ask(did, issue_id, kind, repo, branch, at) VALUES(?, ?, 'merge', 'edge', 'b', '')", (iid, iid))
        conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, 'merge', 'edge', 'b', ?, 't', '')",
                     (iid, iid))
    conn.commit()
    tracker.delete(conn, a)
    for table in ("launch_ask", "launch_ok"):
        assert [r[0] for r in conn.execute(f"SELECT issue_id FROM {table}")] == [b]


# ---- 이미 쓰던 관제소의 이행 ---------------------------------------------------------

def _age(conn, *, launched, mode=None):
    """`launch_mode` 칸이 없던 때의 DB 로 되돌린다."""
    iid = _issue(conn)
    if launched:
        tracker.add_session(conn, iid, "s1", bg_id="aaaa1111")
    if mode is not None:
        tracker.setting_set(conn, "launch.mode", mode)
    for view in ("issue_task", "issue_live"):
        conn.execute(f"DROP VIEW {view}")
    conn.execute("ALTER TABLE issue DROP COLUMN launch_mode")
    conn.commit()
    conn.close()


def _stored():
    c = tracker.connect()
    try:
        return tracker.setting_get(c, "launch.mode", None), launchmode.setting(c)
    finally:
        c.close()


@pytest.mark.parametrize("launched, mode, want", [
    (True, None, ("do", "do")), (False, None, (None, "review")), (True, "design", ("design", "design"))])
def test_upgrade_keeps_do_only_for_a_console_already_in_use(launched, mode, want):
    _age(tracker.connect(), launched=launched, mode=mode)
    assert _stored() == want


def test_reopening_does_not_bring_back_a_removed_value():
    _age(tracker.connect(), launched=True)
    assert _stored() == ("do", "do")
    c = tracker.connect()
    c.execute("DELETE FROM setting WHERE key='launch.mode'")
    c.commit()
    c.close()
    assert _stored() == (None, "review")


def _hooked(hook):
    """`do` 를 적는 문장 바로 앞에서 `hook()` 을 한 번 부르는 연결 클래스."""
    calls = []

    class Conn(sqlite3.Connection):
        def execute(self, sql, *a):
            if not calls and "INTO setting" in sql and "'launch.mode'" in sql:
                calls.append(sql)
                hook()
            return super().execute(sql, *a)
    return Conn, calls


def test_lock_between_the_column_and_the_value_is_retried_as_a_whole():
    """칸만 남고 `do` 를 못 적으면 다시 하는 쪽이 칸을 보고 지나가 쓰던 관제소가 「머지 전 확인」으로 바뀐다."""
    _age(tracker.connect(), launched=True)

    def locked():
        raise sqlite3.OperationalError("database is locked")
    cls, calls = _hooked(locked)
    c = tracker.connect(factory=cls)
    assert calls and not c.in_transaction
    c.close()
    assert _stored() == ("do", "do")


def test_second_connection_never_sees_the_column_without_the_value():
    _age(tracker.connect(), launched=True)
    seen, late = [], []
    other = threading.Thread(target=lambda: late.append(_stored()))

    def midway():
        raw = sqlite3.connect(tracker.DB_PATH)
        cols = {r[1] for r in raw.execute("PRAGMA table_info(issue)")}
        value = raw.execute("SELECT value FROM setting WHERE key='launch.mode'").fetchone()
        raw.close()
        seen.append(("launch_mode" in cols, value))
        other.start()                                  # 이행 도중에 여는 접속 — 앞 접속이 끝낼 때까지 기다린다
    cls, _calls = _hooked(midway)
    tracker.connect(factory=cls).close()
    other.join(20)
    assert seen == [(False, None)]
    assert late == [("do", "do")]
