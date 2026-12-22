"""팀 기본값·잠금의 콘솔 사본(이슈 #20575 Task 3) — 받기·채우기·떠나기·걸기·풀기·데우기. 망은 `FakeApi` 로 막는다(진짜 서버는 안 부른다).

「틀리기 쉬운 자리」 1(관리자가 건 값이 옛 일지에 덮인다)·2(풀자마자 옛 upsert 가 되살린다)·3(세대가 바뀌면 순번이 작아진다)·
5(화면 캐시가 옛 값을 쥔다)를 여기서 잡는다."""
import json
import sqlite3

import pytest

import defaults
import team_fixture
import teamapply
import teamjobs
import teampull
import teamschema
import teamset
import teamsync
import tracker

PACE = "launch.pace"          # 고르기 칸 — 공장값 auto
BOOL = "merge.auto"           # 켬·끔 칸 — 공장값 1
FIND = "search.find.todos"    # 켬·끔 칸, 바뀌면 검색 창 색인이 낡는다


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    tracker.setting_set(c, "team.srv.cs_head", "0")                         # 한 번 채운 콘솔 — 일지는 그 뒤 것만 듣는다
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _fresh_print():
    teamset._LAST_PRINT[0] = None
    yield
    teamset._LAST_PRINT[0] = None


def row(key=PACE, value="low", mode="default", by="alice", updated="2026-12-21T09:00:00"):
    return {"key": key, "value": value, "mode": mode, "label": "", "shown": "", "note": "", "by": by, "updated": updated}


def ch(key, seq, op="upsert", **kw):
    return {"seq": seq, "tx": seq, "at": "2026-12-21T09:00:00", "by": "alice", "via": "console", "entity": "console_setting", "op": op,
            "id": key, "issue_id": None, "fields": [], "data": row(key, **kw)}


def apply(conn, *changes, seen=None):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="bob", after=[], seen=seen)
    with teamschema.applying(conn, "t"):
        for c in changes:
            teamapply.apply(conn, c, ctx)
    return ctx


def copy(conn, key=PACE):
    v = tracker.setting_get(conn, defaults.TEAM_PREFIX + key, "")
    return json.loads(v) if v else None


def put_copy(conn, key, **d):
    tracker.setting_set(conn, defaults.TEAM_PREFIX + key, json.dumps(d, ensure_ascii=False))


# ── 받기 ──────────────────────────────────────────────────────────────

def test_upsert_is_stored_and_resolves(conn):
    apply(conn, ch(PACE, 5, value="low", mode="lock"))
    assert copy(conn) == {"value": "low", "mode": "lock", "by": "alice", "at": "2026-12-21T09:00:00", "seq": 5}
    assert defaults.resolve(conn, PACE).src == "lock" and defaults.get(conn, PACE) == "low"


def test_older_journal_does_not_overwrite_newer_copy(conn):
    """1 — 자기 콘솔이 답으로 사본을 먼저 고쳤고(순번 10) 받기 커서는 뒤에 있다. 옛 일지(7)가 와도 덮지 않는다."""
    put_copy(conn, PACE, value="high", mode="lock", by="alice", at="t", seq=10)
    apply(conn, ch(PACE, 7, value="low", mode="default"))
    assert copy(conn)["value"] == "high" and copy(conn)["seq"] == 10
    apply(conn, ch(PACE, 11, value="mid", mode="default"))
    assert copy(conn)["value"] == "mid" and copy(conn)["seq"] == 11


def test_delete_leaves_marker_that_old_upsert_cannot_revive(conn):
    """2 — 풀린 자리 표지를 남겨 두니 풀자마자 도착한 옛 upsert 가 되살리지 못한다."""
    apply(conn, ch(PACE, 5, value="low", mode="lock"))
    apply(conn, ch(PACE, 9, op="delete", value="low", mode="lock"))
    assert copy(conn) == {"mode": "", "seq": 9}
    assert defaults.resolve(conn, PACE).src == "factory"
    apply(conn, ch(PACE, 6, value="low", mode="lock"))                      # 되살리려는 옛 일지
    assert copy(conn) == {"mode": "", "seq": 9} and defaults.get(conn, PACE) == "auto"
    apply(conn, ch(PACE, 12, value="high", mode="default"))                 # 다시 건 새 일지는 받는다
    assert copy(conn)["mode"] == "default" and defaults.get(conn, PACE) == "high"


# ── 첫 합류·다시 받기 — 옛 일지가 값이 되지 않는다(리뷰 4) ───────────────────

def page(changes, nxt, more=False):
    return {"changes": changes, "next": nxt, "head": nxt, "more": more}


def test_resync_pages_only_hold_and_mark_seen(conn):
    """3 — 다시 받는 동안(`ctx.seen`) 일지는 사본을 안 고친다. 모아 두었다가 끝에서 한 번에 바꾼다."""
    put_copy(conn, PACE, value="high", mode="lock", by="alice", at="t", seq=900)
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="bob", after=[], seen=set(), held={})
    with teamschema.applying(conn, "t"):
        teamapply.apply(conn, ch(PACE, 3, value="low"), ctx)
        teamapply.apply(conn, ch(BOOL, 4, op="delete"), ctx)
    assert copy(conn)["value"] == "high" and copy(conn, BOOL) is None
    assert ctx.seen == {("console_setting", PACE), ("console_setting", BOOL)}
    assert ctx.held[PACE]["value"] == "low" and ctx.held[PACE]["seq"] == 3 and ctx.held[BOOL]["mode"] == ""


def test_swap_replaces_the_old_generation_whole(conn):
    conn.execute("DELETE FROM setting WHERE key='team.srv.cs_head'")
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=900)
    put_copy(conn, BOOL, mode="", seq=901)
    put_copy(conn, FIND, value="1", mode="default", by="a", at="t", seq=902)
    tracker.setting_set(conn, "team.srv.team.label", "그대로")
    teamset.swap(conn, {FIND: {"value": "0", "mode": "default", "by": "a", "at": "t", "seq": 7}, PACE: {"mode": "", "seq": 6}}, 9)
    assert copy(conn, PACE) is None and copy(conn, BOOL) is None and copy(conn, FIND)["value"] == "0"
    assert tracker.setting_get(conn, "team.srv.team.label") == "그대로"
    apply(conn, ch(PACE, 9, value="high"))                                                # 받은 데까지는 이미 셌다
    assert copy(conn, PACE) is None
    apply(conn, ch(PACE, 10, value="high"))
    assert copy(conn, PACE)["value"] == "high"


def test_swap_keeps_what_the_tick_filled_later_from_the_same_generation(conn):
    """다시 받는 사이 10분 채우기가 새 세대의 더 늦은 목록을 넣었으면 그것을 둔다. 걸기의 답(`seq` 큰 행)도 둔다."""
    tracker.setting_set(conn, "team.srv.cs_head", "30")
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=30)
    teamset.swap(conn, {PACE: {"value": "low", "mode": "default", "by": "a", "at": "t", "seq": 5}}, 20)
    assert copy(conn)["value"] == "high"
    put_copy(conn, BOOL, value="0", mode="lock", by="a", at="t", seq=42)
    teamset.swap(conn, {}, 40)
    assert copy(conn) is None and copy(conn, BOOL)["seq"] == 42


def test_teampull_resync_walks_through_new_generation(conn, monkeypatch):
    """세대가 바뀐 서버 — 새 순번이 작아도 새 값이 들어오고, 새 서버에 없는 칸은 걷힌다."""
    tracker.setting_set(conn, "team.srv.cs_head", "901")
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=900)
    put_copy(conn, BOOL, value="0", mode="default", by="a", at="t", seq=901)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, page([ch(PACE, 2, value="low", mode="default")], 2))
    assert teampull.resync(conn) is not None
    assert copy(conn, PACE)["value"] == "low" and copy(conn, BOOL) is None
    apply(conn, ch(BOOL, 3, value="0", mode="lock"))                                      # 새 세대의 다음 일지는 곧바로 듣는다
    assert defaults.resolve(conn, BOOL).src == "lock"


def _history():
    """200건이 넘는 일지 — 첫 쪽에 옛 잠금과 옛 기본값, 셋째 쪽에 풀림과 지금 값."""
    p1 = [ch(PACE, 1, value="low", mode="lock"), ch(BOOL, 2, value="0", mode="lock")] + [ch("no.such.key", n, value="x") for n in range(3, 201)]
    p2 = [ch("no.such.key", n, value="x") for n in range(201, 401)]
    p3 = [ch(PACE, 401, op="delete"), ch(PACE, 402, value="high", mode="default"), ch(BOOL, 403, op="delete")]
    return page(p1, 200, True), page(p2, 400, True), page(p3, 403)


def _watch(monkeypatch, conn):
    """쪽마다 넣은 뒤 듣는 값 `[(PACE 값, 온 곳, BOOL 온 곳)…]`."""
    seen, real = [], teampull._page

    def _page(c, *a, **kw):
        got = real(c, *a, **kw)
        r = defaults.resolve(conn, PACE)
        seen.append((r.value, r.src, defaults.resolve(conn, BOOL).src))
        return got
    monkeypatch.setattr(teampull, "_page", _page)
    return seen


def test_resync_cut_in_the_middle_never_puts_an_old_lock_in_force(conn, monkeypatch):
    p1, p2, p3 = _history()
    tracker.setting_set(conn, "team.srv.cs_head", "900")
    put_copy(conn, PACE, value="high", mode="default", by="a", at="t", seq=900)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, p1)
    api.on("GET", "/changes", 503, {"error": "db_busy"})                                 # 둘째 쪽에서 서버가 끊긴다
    seen = _watch(monkeypatch, conn)
    tracker.setting_set(conn, "team.resync", "1")
    assert teampull.resync(conn) is None and teamsync.setting(conn, "team.resync") == "1"
    assert seen == [("high", "team", "factory")] * 2
    api = team_fixture.FakeApi(monkeypatch)                                              # 살아났다 — 처음부터 끝까지
    for p in (p1, p2, p3):
        api.on("GET", "/changes", 200, p)
    seen.clear()
    assert teampull.resync(conn) is not None
    assert seen == [("high", "team", "factory")] * 3
    assert defaults.resolve(conn, PACE).src == "team" and defaults.get(conn, PACE) == "high" and copy(conn, PACE)["seq"] == 402
    assert copy(conn, BOOL) is None


def test_fill_during_a_cut_resync_brings_the_new_generation(conn, monkeypatch):
    """다시 받기가 끊긴 채여도 10분 채우기는 새 세대의 목록을 넣는다 — 옛 세대의 큰 순번이 막지 않는다."""
    p1, _p2, _p3 = _history()
    tracker.setting_set(conn, "team.srv.cs_head", "900")
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=900)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, p1)
    api.on("GET", "/changes", 400, {"error": "x"})
    api.on("GET", "/console-settings", 200, _list(head=403))
    assert teampull.resync(conn) is None
    assert teamset.fill(conn) == "ok" and defaults.resolve(conn, PACE).src == "factory"


def test_first_pull_without_a_filled_copy_takes_no_values_and_asks_for_a_fill(conn, monkeypatch):
    """첫 합류 — 채우기를 못 했으면 옛 일지로 값을 만들지 않고, 다음 바퀴가 채우게 `cs_api` 를 비운다. 채운 뒤의 일지는 곧바로 듣는다."""
    p1, p2, p3 = _history()
    conn.execute("DELETE FROM setting WHERE key='team.srv.cs_head'")
    tracker.setting_set(conn, teamset.API_KEY, "old")
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, p1)
    api.on("GET", "/changes", 503, {"error": "db_busy"})
    teampull.pull_once(conn)
    assert teamset.rows(conn) == {} and teamset.api_state(conn) == ""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/console-settings", 200, _list(row(PACE, "high"), head=403))
    api.on("GET", "/changes", 200, p2)
    api.on("GET", "/changes", 200, page(p3["changes"] + [ch(BOOL, 404, value="0", mode="lock")], 404))
    conn.execute("DELETE FROM setting WHERE key IN ('team.down_until', 'team.last_pull')")
    conn.commit()
    assert teamset.fill(conn) == "ok"
    seen = _watch(monkeypatch, conn)
    teampull.pull_once(conn)
    assert seen == [("high", "team", "factory"), ("high", "team", "lock")]


def test_join_fills_before_the_first_pull(monkeypatch):
    """합류는 목록부터 채운다 — 쪽 사이에서도, 둘째 쪽이 끊겨도 옛 잠금이 듣지 않는다."""
    p1, _p2, _p3 = _history()
    c = tracker.connect()
    try:
        teamsync.teamrange.reserve(c)
        api = team_fixture.FakeApi(monkeypatch)
        api.on("GET", "/me", 200, {"login": "alice", "epoch": "e0", "role": "member", "head": 403,
                                   "ranges": team_fixture.RANGES})
        api.on("GET", "/console-settings", 200, _list(row(PACE, "high"), head=403))
        api.on("GET", "/changes", 200, p1)
        api.on("GET", "/changes", 0, {"error": "net"})
        seen = _watch(monkeypatch, c)
        assert teamsync.join(c)[0] == 0
        assert seen == [("high", "team", "factory")] * 2
        assert [x[1] for x in api.calls][:2] == ["/me", "/console-settings"]
    finally:
        c.close()


def test_joining_another_range_drops_the_old_team_theme_for_the_browser(conn, monkeypatch):
    """번호대가 달라 첫 합류로 다시 들면 앞 팀의 사본을 지운다 — 보기 칸이면 그때도 때를 남긴다."""
    import view
    put_copy(conn, "view.theme", value="term-dark", mode="default", by="a", at="t", seq=5)
    before = view.state(conn, None)["at"]
    monkeypatch.setattr(teamsync.teamrange, "check_join", lambda c, r: [])
    monkeypatch.setattr(teamschema, "install", lambda *a, **k: None)
    api = team_fixture.FakeApi(monkeypatch)
    ranges = {**team_fixture.RANGES, "issue": [team_fixture.RANGES["issue"][0], team_fixture.RANGES["issue"][1] + 1]}
    api.on("GET", "/me", 200, {"login": "alice", "epoch": "e5", "role": "member", "head": 0, "ranges": ranges})
    api.on("GET", "/console-settings", 200, _list(head=0))
    api.on("GET", "/changes", 200, page([], 0))
    assert teamsync.join(conn)[0] == 0
    st = view.state(conn, None)
    assert st["theme"] == "default" and st["at"] > before


def test_unknown_entity_shape_is_ignored(conn):
    apply(conn, {**ch(PACE, 4), "id": None})
    apply(conn, {**ch(PACE, 4), "data": "깨짐"})
    assert copy(conn)["mode"] == ""                                         # 꼴 밖 upsert 는 풀린 자리와 같다


# ── rows ──────────────────────────────────────────────────────────────

def test_rows_keeps_only_known_well_formed_values(conn):
    put_copy(conn, PACE, value="low", mode="default", by="alice", at="12-21", seq=1)
    put_copy(conn, BOOL, value="true", mode="lock", by="alice", at="t", seq=2)           # 켬·끔 칸에 true — 꼴 밖
    put_copy(conn, FIND, mode="", seq=3)                                                 # 풀린 자리
    put_copy(conn, "no.such.key", value="x", mode="default", by="a", at="t", seq=4)       # 이 콘솔이 모르는 칸
    put_copy(conn, "launch.effort", value="아무거나", mode="lock", by="a", at="t", seq=5)   # 고르기 칸 밖의 값
    tracker.setting_set(conn, defaults.TEAM_PREFIX + "chat.phone_slot", "깨진 json")
    assert teamset.rows(conn) == {PACE: {"value": "low", "mode": "default", "by": "alice", "at": "12-21"}}


# ── 채우기 ────────────────────────────────────────────────────────────

def _list(*rows, head=20):
    return {"settings": list(rows), "head": head}


def test_fill_writes_rows_and_markers_with_head_as_seq(conn, monkeypatch):
    put_copy(conn, BOOL, value="0", mode="lock", by="a", at="t", seq=3)                  # 목록에 없다 — 풀렸다
    api = team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list(row(PACE, "low", "lock")))
    assert teamset.fill(conn) == "ok"
    assert copy(conn, PACE) == {"value": "low", "mode": "lock", "by": "alice", "at": "2026-12-21T09:00:00", "seq": 20}
    assert copy(conn, BOOL) == {"mode": "", "seq": 20}
    assert copy(conn, FIND) is None                                                     # 없던 칸에 표지를 만들지 않는다
    assert teamset.api_state(conn) == "ok" and [c[:2] for c in api.calls] == [("GET", "/console-settings")]


def test_fill_does_not_overwrite_newer_copy(conn, monkeypatch):
    put_copy(conn, PACE, value="high", mode="lock", by="alice", at="t", seq=25)           # 자기 콘솔이 더 새 답으로 고쳤다
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list(row(PACE, "low"), head=20))
    assert teamset.fill(conn) == "ok"
    assert copy(conn)["value"] == "high" and copy(conn)["seq"] == 25


def test_fill_then_old_journal_cannot_override(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list(row(PACE, "low"), head=20))
    teamset.fill(conn)
    apply(conn, ch(PACE, 8, value="high"))                                                # 채운 것보다 옛 일지
    assert copy(conn)["value"] == "low"


def test_fill_404_means_old_and_keeps_copy_then_200(conn, monkeypatch):
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=5)
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/console-settings", 404, {"error": "not_found"})
    api.on("GET", "/console-settings", 200, _list(row(PACE, "low"), head=9))
    assert teamset.fill(conn) == "old" and teamset.api_state(conn) == "old"
    assert copy(conn)["value"] == "high"                                                  # 사본은 안 건드린다
    assert teamset.fill(conn) == "ok" and teamset.api_state(conn) == "ok"                 # 서버가 올라왔다
    assert copy(conn)["value"] == "low"


@pytest.mark.parametrize("code", [0, 500, 503, 403])
def test_fill_failure_keeps_copy_and_never_cuts_the_sync(conn, monkeypatch, code):
    """덤 끝점 하나의 실패가 받기 전체를 끊김 표시로 막지 않는다 — 사본·`cs_api` 는 그대로다."""
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=5)
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", code, {"error": "x"})
    assert teamset.fill(conn) == "down" and copy(conn)["value"] == "high" and teamset.api_state(conn) == ""
    assert teamsync.setting(conn, "team.down_until") == "" and teamsync.can_talk(conn)


def test_fill_410_sets_resync(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 410, {"error": "epoch_changed", "epoch": "e9"})
    assert teamset.fill(conn) == "down" and teamsync.setting(conn, "team.resync") == "1"


def test_fill_wrong_shape_is_old_and_not_joined_is_down(conn, monkeypatch):
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, {"settings": "x"})
    assert teamset.fill(conn) == "old" and teamset.rows(conn) == {}
    conn.execute("DELETE FROM setting WHERE key='team.ranges'")
    conn.commit()
    api = team_fixture.FakeApi(monkeypatch)
    assert teamset.fill(conn) == "down" and api.calls == []


def test_fill_during_refused_or_left_asks_nothing(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list(row()))
    tracker.setting_set(conn, "team.state", "refused")
    assert teamset.fill(conn) == "down" and api.calls == [] and copy(conn) is None


def test_fill_401_marks_refused_and_keeps_copy(conn, monkeypatch):
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=5)
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 401, {"error": "unauthorized"})
    assert teamset.fill(conn) == "down" and teamsync.setting(conn, "team.state") == "refused"
    assert copy(conn)["value"] == "high"


def test_copy_kept_while_refused_upgrade_and_down(conn, monkeypatch):
    """거절·끊김 동안 사본은 그대로다 — 값과 잠금이 계속 걸린다."""
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=5)
    team_fixture.FakeApi(monkeypatch)
    for state in ("refused", "upgrade"):
        tracker.setting_set(conn, "team.state", state)
        teamsync.run_cycle(conn)
        assert defaults.get(conn, PACE) == "high"
    tracker.setting_set(conn, "team.state", "ok")
    teamsync.mark_down(conn)
    assert teamsync.run_cycle(conn) == "down" and defaults.get(conn, PACE) == "high"


# ── 떠나기·다시 합류 ──────────────────────────────────────────────────

def test_forget_removes_copy_and_api_marker_only(conn):
    put_copy(conn, PACE, value="high", mode="lock", by="a", at="t", seq=5)
    tracker.setting_set(conn, teamset.API_KEY, "ok")
    tracker.setting_set(conn, "team.srv.team.label", "그대로")
    tracker.setting_set(conn, "team.srv.csx", "비슷한 이름")
    teamset.forget(conn)
    assert copy(conn) is None and teamset.api_state(conn) == ""
    assert tracker.setting_get(conn, "team.srv.team.label") == "그대로" and tracker.setting_get(conn, "team.srv.csx") == "비슷한 이름"


def test_leave_returns_to_my_value_and_dry_run_keeps_copy(conn):
    tracker.setting_set(conn, PACE, "high")                                              # 잠기기 전 내 값
    put_copy(conn, PACE, value="low", mode="lock", by="a", at="t", seq=5)
    assert defaults.get(conn, PACE) == "low"
    assert teamsync.leave(conn, dry_run=True)[0] == 0
    assert copy(conn) is not None and defaults.get(conn, PACE) == "low"
    assert teamsync.leave(conn)[0] == 0
    assert copy(conn) is None and defaults.get(conn, PACE) == "high"                     # 팀 값이 아니라 내 값
    assert tracker.setting_get(conn, PACE) == "high"                                     # 내 행은 고치지 않았다


def test_rejoin_fill_revives_copy(conn, monkeypatch):
    put_copy(conn, PACE, value="low", mode="lock", by="alice", at="t", seq=5)
    teamsync.leave(conn)
    assert copy(conn) is None
    teamsync.set_setting(conn, "team.state", "ok")                                       # 다시 합류가 적는 것
    team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list(row(PACE, "low", "lock"), head=7))
    assert teamsync.fill_team_values(conn) is None
    assert defaults.get(conn, PACE) == "low" and defaults.resolve(conn, PACE).src == "lock"


def test_fill_does_not_resurrect_after_leaving(conn, monkeypatch):
    """받는 사이에 떠났다 — 지운 사본을 되살리지 않는다."""
    def leaving(method, path, **kw):
        other = tracker.connect()
        try:
            teamsync.leave(other)
        finally:
            other.close()
        return 200, _list(row(PACE, "low", "lock")), {}
    monkeypatch.setattr(teamsync.teamapi, "call", leaving)
    assert teamset.fill(conn) == "down" and copy(conn) is None and teamset.api_state(conn) == ""


def test_first_fill_overtaken_by_another_pull_asks_again(conn, monkeypatch):
    """처음 채우는 사이 다른 프로세스가 더 뒤의 일지를 지나갔다 — 그 일지의 값은 사본에 없으니 한 번 더 채우게 둔다. 두 번째 채우기가 닫는다."""
    conn.execute("DELETE FROM setting WHERE key=?", (teamset.HEAD_KEY,))
    conn.commit()
    def pulled(method, path, **kw):
        other = tracker.connect()
        try:
            tracker.setting_set(other, "team.cursor", "501")
        finally:
            other.close()
        return 200, _list(row(PACE, "low", "lock"), head=500), {}
    monkeypatch.setattr(teamsync.teamapi, "call", pulled)
    assert teamset.fill(conn) == "ok" and copy(conn)["value"] == "low" and teamset.api_state(conn) == ""
    monkeypatch.setattr(teamsync.teamapi, "call", lambda *a, **kw: (200, _list(head=501), {}))
    assert teamset.fill(conn) == "ok" and teamset.api_state(conn) == "ok" and copy(conn)["mode"] == ""


# ── 부르는 때 ─────────────────────────────────────────────────────────

def _cs(monkeypatch, **kw):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/changes", 200, {"changes": [], "next": 0, "head": 0, "more": False})
    if kw:
        api.on("GET", "/console-settings", kw.get("code", 200), kw.get("body", _list()))
    return api


def _asked(api):
    return [c for c in api.calls if c[1] == "/console-settings"]


def test_run_cycle_fills_once_when_api_state_is_empty(conn, monkeypatch):
    api = _cs(monkeypatch, body=_list(row(PACE, "low")))
    assert teamsync.run_cycle(conn) == "ok"
    assert len(_asked(api)) == 1 and teamset.api_state(conn) == "ok" and copy(conn)["value"] == "low"
    teamsync.run_cycle(conn)
    assert len(_asked(api)) == 1                                                          # 아는 서버는 다시 안 묻는다


def test_run_cycle_old_server_asks_once_and_failure_is_spaced(conn, monkeypatch):
    api = _cs(monkeypatch, code=404, body={"error": "not_found"})
    teamsync.run_cycle(conn)
    teamsync.run_cycle(conn)
    assert len(_asked(api)) == 1 and teamset.api_state(conn) == "old"
    conn.execute("DELETE FROM setting WHERE key IN (?, 'team.cs_fill_at')", (teamset.API_KEY,))
    conn.commit()
    api2 = team_fixture.FakeApi(monkeypatch)
    api2.on("GET", "/changes", 200, {"changes": [], "next": 0, "head": 0, "more": False})
    api2.on("GET", "/console-settings", 403, {"error": "forbidden"})                      # 404 도 5xx 도 아닌 실패 — 끊김 표시는 없다
    t0 = teamsync.now_str()
    teamsync.run_cycle(conn, now=t0)
    teamsync.run_cycle(conn, now=t0)
    assert len(_asked(api2)) == 1                                                         # 60초 안에는 다시 안 묻는다
    teamsync.run_cycle(conn, now=teamsync.plus(t0, teamsync.CS_FILL_RETRY + 1))
    assert len(_asked(api2)) == 2


def test_tick_fills_and_catches_new_server(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, {"role": "member"})
    api.on("GET", "/teamjobs", 200, {"jobs": []})
    api.on("GET", "/console-settings", 200, _list(row(PACE, "low"), head=4))
    tracker.setting_set(conn, teamset.API_KEY, "old")                                     # 옛 서버가 올라온 새 서버가 됐다
    teamjobs.tick()
    assert teamset.api_state(conn) == "ok" and copy(conn)["value"] == "low"


def test_tick_survives_fill_failure(conn, monkeypatch):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/me", 200, {"role": "member"})
    api.on("GET", "/teamjobs", 200, {"jobs": []})
    monkeypatch.setattr(teamset, "fill", lambda c: 1 / 0)
    assert teamjobs.tick() == 0                                                           # 터져도 tick 은 그대로 끝난다


def test_join_end_fill_failure_does_not_fail_join(conn, monkeypatch):
    monkeypatch.setattr(teamset, "fill", lambda c: 1 / 0)
    assert teamsync.fill_team_values(conn) is None


# ── 걸기·풀기 ─────────────────────────────────────────────────────────

def _post_api(monkeypatch, code=200, body=None, path="/console-settings/launch.pace"):
    return team_fixture.FakeApi(monkeypatch).on("POST", path, code, body)


def test_set_team_updates_copy_from_answer_and_marks_admin(conn, monkeypatch):
    put_copy(conn, PACE, value="low", mode="default", by="bob", at="t", seq=3)
    new = row(PACE, "high", "lock", by="alice", updated="2026-12-21T10:00:00")
    api = _post_api(monkeypatch, 200, {"setting": new, "prev": row(PACE, "low"), "epoch": "e0", "seq": 40})
    got = teamset.set_team(conn, PACE, "high", "lock", label="세션 발사", shown="높음", note="결과")
    assert got == {"ok": True, "msg": "", "code": 200, "row": new, "prev": row(PACE, "low")}
    sent = json.loads(api.calls[0][2])
    assert sent["op_id"].startswith("pcA0001-cs-") and {k: sent[k] for k in ("value", "mode", "label", "shown", "note")} == {
        "value": "high", "mode": "lock", "label": "세션 발사", "shown": "높음", "note": "결과"}
    assert copy(conn) == {"value": "high", "mode": "lock", "by": "alice", "at": "2026-12-21T10:00:00", "seq": 40}
    assert teamjobs.my_role(conn) == "admin" and defaults.resolve(conn, PACE).src == "lock"
    apply(conn, ch(PACE, 30, value="low"))                                                # 받기 커서가 뒤에 있다 — 옛 일지가 못 덮는다
    assert copy(conn)["value"] == "high"


def test_set_team_no_change_uses_pull_cursor_as_seq(conn, monkeypatch):
    tracker.setting_set(conn, "team.cursor", "17")
    same = row(PACE, "low")
    _post_api(monkeypatch, 200, {"setting": same, "prev": same, "epoch": "e0", "seq": None})
    got = teamset.set_team(conn, PACE, "low", "default", label="", shown="", note="")
    assert got["ok"] and got["row"] == same and copy(conn)["seq"] == 17 and copy(conn)["value"] == "low"
    # 사본이 이미 커서보다 새롭다면 덮지 않는다
    put_copy(conn, PACE, value="high", mode="lock", by="x", at="t", seq=99)
    teamset.set_team(conn, PACE, "low", "default", label="", shown="", note="")
    assert copy(conn)["value"] == "high"


def test_press_knocks_while_the_rest_after_a_cut_is_on(conn, monkeypatch):
    """끊긴 뒤의 쉬는 시간에도 사람이 누르면 서버가 살아났나 본다 — 답이 없으면 쉬는 시간과 실패 수는 그대로다."""
    teamsync.mark_down(conn)
    before = (teamsync.setting(conn, "team.down_until"), teamsync.setting(conn, "team.down_tries"))
    api = team_fixture.FakeApi(monkeypatch)
    got = teamset.clear_team(conn, PACE)
    assert not got["ok"] and got["msg"] == teamset.DOWN_MSG and [c[1] for c in api.calls] == ["/health"]
    assert before == (teamsync.setting(conn, "team.down_until"), teamsync.setting(conn, "team.down_tries"))
    api.on("GET", "/health", 200, {}).on("POST", "/console-settings/launch.pace/clear", 200, {"setting": None, "prev": None, "epoch": "e0", "seq": 41})
    assert teamset.clear_team(conn, PACE)["ok"] and teamsync.can_talk(conn)
    api.calls.clear()
    teamset.clear_team(conn, PACE)
    assert [c[1] for c in api.calls] == ["/console-settings/launch.pace/clear"]                 # 성한 날에는 두드리지 않는다


def test_answer_that_comes_after_leaving_leaves_no_copy(conn, monkeypatch):
    """걸기의 답을 기다리는 사이 떠났다 — 서버에는 걸렸지만 떠난 콘솔에 잠금 사본이 서지 않는다."""
    new = row(PACE, "high", "lock")
    team_fixture.leave_during(monkeypatch, "POST", "/console-settings/launch.pace", 200, {"setting": new, "prev": None, "epoch": "e0", "seq": 40})
    got = teamset.set_team(conn, PACE, "high", "lock", label="", shown="", note="")
    assert got["ok"] and copy(conn) is None and defaults.resolve(conn, PACE).src == "factory"
    assert not conn.in_transaction


def test_404_that_comes_after_leaving_leaves_no_api_mark(conn, monkeypatch):
    team_fixture.leave_during(monkeypatch, "GET", "/console-settings", 404, {"error": "not_found"})
    assert teamset.fill(conn) == "old" and teamset.api_state(conn) == ""


def test_no_change_answer_does_not_cover_a_change_pulled_meanwhile(conn, monkeypatch):
    """「바뀐 것 없음」 답을 기다리는 사이 다른 관리자의 새 값이 받기로 들어왔다 — 답은 그보다 앞의 모습이라 덮지 않는다."""
    tracker.setting_set(conn, "team.cursor", "17")
    same = row(PACE, "low")

    def call(method, path, **kw):
        other = tracker.connect()
        try:
            apply(other, ch(PACE, 50, value="high", mode="lock"))
            tracker.setting_set(other, "team.cursor", "50")
        finally:
            other.close()
        return 200, {"setting": same, "prev": same, "epoch": "e0", "seq": None}, {}
    monkeypatch.setattr(teamsync.teamapi, "call", call)
    assert teamset.set_team(conn, PACE, "low", "default", label="", shown="", note="")["ok"]
    assert copy(conn)["value"] == "high" and copy(conn)["seq"] == 50


@pytest.mark.parametrize("how", ["post", "fill"])
def test_pull_cannot_slip_between_reading_the_seq_and_writing(conn, monkeypatch, how):
    """순번을 읽은 뒤 쓰기 전에 받기가 새 일지를 넣으려 하면 잠금에 막힌다 — 옛 답이 새 값을 덮는 틈이 없다."""
    api = team_fixture.FakeApi(monkeypatch)
    api.on("POST", "/console-settings/launch.pace", 200, {"setting": row(PACE, "low"), "prev": None, "epoch": "e0", "seq": 40})
    api.on("GET", "/console-settings", 200, _list(row(PACE, "low"), head=40))
    put_copy(conn, PACE, value="low", mode="lock", by="a", at="t", seq=3)
    real, tried = teamset._put_row, []

    def slip(c, key, d):
        if not tried:
            other = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], timeout=0)
            try:
                other.execute("BEGIN IMMEDIATE")
                tried.append("들어왔다")
            except sqlite3.OperationalError:
                tried.append("막혔다")
            finally:
                other.close()
        real(c, key, d)
    monkeypatch.setattr(teamset, "_put_row", slip)
    if how == "post":
        assert teamset.set_team(conn, PACE, "low", "default", label="", shown="", note="")["ok"]
    else:
        assert teamset.fill(conn) == "ok"
    assert tried == ["막혔다"] and copy(conn)["seq"] == 40


def test_clear_team_leaves_marker(conn, monkeypatch):
    put_copy(conn, PACE, value="low", mode="lock", by="bob", at="t", seq=3)
    api = _post_api(monkeypatch, 200, {"setting": None, "prev": row(PACE, "low", "lock"), "epoch": "e0", "seq": 41},
                    path="/console-settings/launch.pace/clear")
    got = teamset.clear_team(conn, PACE)
    assert got["ok"] and got["row"] is None and got["prev"]["value"] == "low"
    assert copy(conn) == {"mode": "", "seq": 41} and defaults.get(conn, PACE) == "auto"
    assert api.calls[0][1] == "/console-settings/launch.pace/clear" and "value" not in json.loads(api.calls[0][2])
    apply(conn, ch(PACE, 5, value="low", mode="lock"))                                    # 풀자마자 옛 일지
    assert copy(conn) == {"mode": "", "seq": 41}


def test_clear_nothing_to_clear_writes_marker_at_cursor(conn, monkeypatch):
    tracker.setting_set(conn, "team.cursor", "8")
    _post_api(monkeypatch, 200, {"setting": None, "prev": None, "epoch": "e0", "seq": None}, path="/console-settings/launch.pace/clear")
    assert teamset.clear_team(conn, PACE)["ok"] and copy(conn) == {"mode": "", "seq": 8}


def test_403_makes_me_member_and_says_so(conn, monkeypatch):
    tracker.setting_set(conn, teamjobs.ROLE_KEY, "admin")
    put_copy(conn, PACE, value="low", mode="default", by="bob", at="t", seq=3)
    _post_api(monkeypatch, 403, {"error": "admin_only"})
    got = teamset.set_team(conn, PACE, "high", "lock", label="", shown="", note="")
    assert got["ok"] is False and got["msg"] == "이제 팀 관리자가 아니다" and got["code"] == 403
    assert teamjobs.my_role(conn) == "member" and copy(conn)["value"] == "low"
    assert not teamset.can_set(conn)


def test_404_marks_old_and_says_versions_differ(conn, monkeypatch):
    tracker.setting_set(conn, teamset.API_KEY, "ok")
    _post_api(monkeypatch, 404, {"error": "not_found"})
    got = teamset.clear_team(conn, PACE)
    assert got["msg"] == "서버와 관제소의 판이 다를 수 있다" and teamset.api_state(conn) == "old"
    assert not teamset.can_set(conn)
    api = team_fixture.FakeApi(monkeypatch).on("GET", "/console-settings", 200, _list())  # 서버가 올라오면 10분 안에 되살아난다
    assert teamset.fill(conn) == "ok" and teamset.api_state(conn) == "ok"


@pytest.mark.parametrize("code,state,word", [
    (0, "", "팀 서버가 답하지 않는다"), (503, "", "팀 서버가 답하지 않는다"),
    (401, "", "팀 서버가 연결을 거절했다"), (0, "refused", "팀 서버가 연결을 거절했다"),
    (400, "", "서버와 관제소의 판이 다를 수 있다"), (409, "", "코드 409")])
def test_failures_keep_copy_and_say_why(conn, monkeypatch, code, state, word):
    put_copy(conn, PACE, value="low", mode="default", by="bob", at="t", seq=3)
    if state:
        tracker.setting_set(conn, "team.state", state)
    _post_api(monkeypatch, code, {"error": "x"})
    got = teamset.set_team(conn, PACE, "high", "lock", label="", shown="", note="")
    assert not got["ok"] and word in got["msg"] and got["row"] is None and got["prev"] is None
    assert copy(conn)["value"] == "low"


def test_copy_db_console_cannot_ask_the_server(conn, monkeypatch):
    """사본 DB 콘솔(`teamsync.is_copy`)은 서버를 안 부른다 — 지금 규칙대로 못 닿은 것으로 답한다."""
    monkeypatch.setattr(teamsync, "is_copy", lambda c: True)
    api = _post_api(monkeypatch, 200, {"setting": row(), "prev": None, "seq": 9})
    got = teamset.set_team(conn, PACE, "low", "default", label="", shown="", note="")
    assert not got["ok"] and got["msg"] == "팀 서버가 답하지 않는다" and api.calls == [] and copy(conn) is None


def test_can_set(conn):
    assert not teamset.can_set(conn)
    tracker.setting_set(conn, teamset.API_KEY, "ok")
    assert not teamset.can_set(conn)                                                      # 관리자가 아니다
    tracker.setting_set(conn, teamjobs.ROLE_KEY, "admin")
    assert teamset.can_set(conn)
    tracker.setting_set(conn, teamset.API_KEY, "old")
    assert not teamset.can_set(conn)
    tracker.setting_set(conn, teamset.API_KEY, "ok")
    tracker.setting_set(conn, "team.state", "left")
    assert not teamset.can_set(conn)
    tracker.setting_set(conn, "team.state", "ok")
    conn.execute("DELETE FROM setting WHERE key='team.ranges'")
    conn.commit()
    assert not teamset.can_set(conn)                                                      # 합류 안 했다


# ── 데우기 ────────────────────────────────────────────────────────────

class _Warm:
    def __init__(self, monkeypatch):
        self.calls = []
        import desk
        import findlist
        import phoneslot
        import subbrake
        for mod, name in ((desk, "warm_window"), (desk, "warm_popout"), (phoneslot, "warm"), (findlist, "mark_stale"),
                          (subbrake, "export")):
            monkeypatch.setattr(mod, name, lambda *a, _n=f"{mod.__name__}.{name}", **k: self.calls.append((_n, a)))


def test_warm_runs_the_four_caches_and_find_only_when_asked(monkeypatch):
    w = _Warm(monkeypatch)
    teamset.warm()
    assert [n for n, _a in w.calls] == ["desk.warm_window", "desk.warm_popout", "phoneslot.warm", "subbrake.export"]
    w.calls.clear()
    teamset.warm(find=True)
    assert [n for n, _a in w.calls] == ["desk.warm_window", "desk.warm_popout", "phoneslot.warm", "findlist.mark_stale",
                                        "subbrake.export"]


def test_warm_if_changed_follows_values_not_seq(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(teamset, "warm", lambda c=None, *, find=False: seen.append(find))
    assert teamset.warm_if_changed(conn) is True and seen == [False]                      # 이 프로세스가 처음 본다
    assert teamset.warm_if_changed(conn) is False and seen == [False]
    put_copy(conn, PACE, value="low", mode="lock", by="a", at="t", seq=5)
    assert teamset.warm_if_changed(conn) is True and seen == [False, False]
    put_copy(conn, PACE, value="low", mode="lock", by="b", at="later", seq=9)             # 순번·건 사람만 바뀌었다
    assert teamset.warm_if_changed(conn) is False
    put_copy(conn, FIND, value="1", mode="default", by="a", at="t", seq=10)
    assert teamset.warm_if_changed(conn) is True and seen[-1] is True                     # 검색 칸 — 색인이 낡는다
    put_copy(conn, PACE, mode="", seq=11)                                                 # 풀었다
    assert teamset.warm_if_changed(conn) is True and seen[-1] is False
    teamset.forget(conn)                                                                  # CLI 로 떠났다
    assert teamset.warm_if_changed(conn) is True and teamset.warm_if_changed(conn) is False


def test_run_cycle_warms_when_copy_changed_even_if_left(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(teamset, "warm", lambda c=None, *, find=False: seen.append(find))
    team_fixture.FakeApi(monkeypatch)
    tracker.setting_set(conn, "team.state", "left")
    assert teamsync.run_cycle(conn) == "left" and seen == [False]
    put_copy(conn, PACE, value="low", mode="lock", by="a", at="t", seq=5)                 # CLI 가 합류하며 채웠다
    assert teamsync.run_cycle(conn) == "left" and len(seen) == 2
    assert teamsync.run_cycle(conn) == "left" and len(seen) == 2


def test_run_cycle_not_joined_does_not_warm(monkeypatch):
    c = tracker.connect()
    try:
        seen = []
        monkeypatch.setattr(teamset, "warm", lambda cc=None, *, find=False: seen.append(find))
        assert teamsync.run_cycle(c) == "off" and seen == []
    finally:
        c.close()


def test_warm_failure_does_not_stop_the_cycle(conn, monkeypatch):
    monkeypatch.setattr(teamset, "warm", lambda c=None, *, find=False: 1 / 0)
    tracker.setting_set(conn, "team.state", "left")
    assert teamsync.run_cycle(conn) == "left"
