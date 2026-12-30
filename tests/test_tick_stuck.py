"""아침 알림의 「내가 풀 이슈」(이슈 #20795) — `tick.check_quiet_release` 가 조용시간이 끝날 때 콘솔에 막힌 이슈를 묻는다.

콘솔에 묻는 `tick.stuck_now` 는 루트 conftest 가 막는다. 진짜 함수를 재는 시험은 아래 `REAL_STUCK_NOW`(모을 때 붙잡는다)를 부른다."""
import io
import json
import threading
import types
import urllib.error

import pytest

import apppush
import config
import console
import notify
import stuck_page
import stucksheet
import tick
import tracker

REAL_STUCK_NOW = tick.stuck_now
AT = "2026-08-21T08:00:00"


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        tracker.setting_set(c, "notify.quiet_last", "1")
        yield c
    finally:
        c.close()


def _night(conn, n):
    for i in range(n):
        conn.execute("INSERT INTO notification(at,kind,title,gate) VALUES(?,?,?,?)",
                     (f"2026-08-21T0{i}:00:00", "batch", f"밤 {i}", "quiet"))
    conn.commit()


def _sheet(n=3, asks=6):
    me = [{"iid": 20790, "short": "예약해도 안 뜬다, 뒤로 4건"}, {"iid": None, "short": "머지에서 졌다"},
          {"iid": 20683, "short": "결정을 기다린다"}, {"iid": 20701, "short": "막혔다"}, {"iid": 20702, "short": "막혔다"}]
    return {"me": me[:n], "asks": asks, "auto": 2}


def _run(conn, stuck_fn, at=AT):
    out = []
    tick.check_quiet_release(conn, now=at, emit_fn=lambda **kw: out.append(kw), stuck_fn=stuck_fn)
    return out


def _old(n):
    return {"kind": "quiet_digest", "title": f"밤사이 {n}건", "body": "조용시간에 막힌 알림이 있다",
            "url": f"{config.OPS_SVC_BASE}/notifications", "tags": ["mailbox"], "lane": "log",
            "about": "밤사이 쌓인 알림", "gist": f"조용시간에 막힌 알림 {n}건"}


def test_morning_says_what_i_solve(conn):
    _night(conn, 2)
    assert _run(conn, lambda: _sheet()) == [{
        "kind": "quiet_digest", "title": "내가 풀 이슈 3건",
        "body": "#20790 예약해도 안 뜬다, 뒤로 4건\n머지에서 졌다\n#20683 결정을 기다린다\n답할 결정 6건 · 밤사이 알림 2건",
        "url": f"{config.OPS_SVC_BASE}/issues/stuck", "tags": ["mailbox"], "lane": "ask",
        "about": "내가 풀 이슈 3건",
        "gist": ("#20790 예약해도 안 뜬다, 뒤로 4건", "머지에서 졌다", "#20683 결정을 기다린다", "답할 결정 6건 · 밤사이 알림 2건")}]


@pytest.mark.parametrize("n,asks,night,body", [
    (5, 6, 0, "#20790 예약해도 안 뜬다, 뒤로 4건\n머지에서 졌다\n#20683 결정을 기다린다\n그 밖 2건\n답할 결정 6건"),
    (1, 0, 1, "#20790 예약해도 안 뜬다, 뒤로 4건\n밤사이 알림 1건"),
    (1, 0, 0, "#20790 예약해도 안 뜬다, 뒤로 4건"),
])
def test_body_counts_the_rest_and_drops_zero(conn, n, asks, night, body):
    _night(conn, night)
    assert [e["body"] for e in _run(conn, lambda: _sheet(n, asks))] == [body]


def test_sent_even_with_no_night_rows(conn):
    got = _run(conn, lambda: _sheet(1))
    assert [(e["title"], e["body"]) for e in got] == [("내가 풀 이슈 1건", "#20790 예약해도 안 뜬다, 뒤로 4건\n답할 결정 6건")]


_MINE = [{"iid": 20790, "short": "예약해도 안 뜬다, 뒤로 4건"}, {"iid": 20785, "short": "자동 발사가 막혔다"},
         {"iid": 20799, "short": "머지에서 졌다"}, {"iid": 20683, "short": "결정을 기다린다"}, {"iid": 20701, "short": "막혔다"}]
_THREE = "#20790 예약해도 안 뜬다, 뒤로 4건\n#20785 자동 발사가 막혔다\n#20799 머지에서 졌다\n"


@pytest.mark.parametrize("n,asks,night,body", [
    (3, 6, 28, _THREE + "답할 결정 6건 · 밤사이 알림 28건\n→ 막힌 이슈"),
    (5, 6, 28, _THREE + "그 밖 2건\n답할 결정 6건 · 밤사이 알림 28건\n→ 막힌 이슈"),
    (3, 0, 0, _THREE + "→ 막힌 이슈"),
    (5, 0, 0, _THREE + "그 밖 2건\n→ 막힌 이슈"),
])
def test_phone_shows_a_line_per_issue(conn, n, asks, night, body):
    """폰에 가는 것은 원장의 본문이 아니라 꼴 손질 결과다(`notify.shape_note`). 앱 푸시는 그 줄바꿈 그대로 싣는다."""
    for i in range(night):
        conn.execute("INSERT INTO notification(at,kind,title,gate) VALUES(?,?,?,?)",
                     (f"2026-08-21T03:{i:02d}:00", "batch", f"밤 {i}", "quiet"))
    conn.commit()
    note = notify.shape_note(_run(conn, lambda: {"me": _MINE[:n], "asks": asks, "auto": 0})[0])
    assert (note["title"], note["body"]) == (f"답 필요 · 내가 풀 이슈 {n}건", body)
    doc = apppush.compose(note)
    assert (doc["title"], doc["body"]) == (note["title"], body)


def _boom():
    raise RuntimeError("판정이 던졌다")


@pytest.mark.parametrize("stuck_fn", [
    lambda: None, _boom, lambda: ["?"], lambda: {}, lambda: {"me": "셋", "asks": 1, "auto": 0},
    lambda: {"me": [{"iid": 1}], "asks": 1, "auto": 0}, lambda: {"me": [{"iid": 1, "short": 2}], "asks": 1, "auto": 0},
    lambda: {"me": [{"iid": "1", "short": "가"}], "asks": 1, "auto": 0},
    lambda: {"me": [{"iid": 1, "short": "가"}], "asks": "6", "auto": 0},
    lambda: {"me": [{"iid": 1, "short": "가"}], "asks": 1, "auto": None},
])
def test_falls_back_when_console_is_down(conn, stuck_fn):
    _night(conn, 2)
    assert _run(conn, stuck_fn) == [_old(2)]


def test_silent_when_console_is_down_and_no_night_rows(conn):
    assert _run(conn, lambda: None) == []


def test_empty_me_keeps_old_digest(conn):
    _night(conn, 2)
    assert _run(conn, lambda: _sheet(0)) == [_old(2)]
    tracker.setting_set(conn, "notify.quiet_last", "1")
    conn.execute("DELETE FROM notification")
    conn.commit()
    assert _run(conn, lambda: _sheet(0)) == []


def test_setting_off_never_asks(conn):
    tracker.setting_set(conn, "stuck.morning", "0")
    _night(conn, 2)
    asked = []
    assert _run(conn, lambda: asked.append(1) or _sheet()) == [_old(2)]
    assert asked == []


@pytest.mark.parametrize("killed", [SystemExit, KeyboardInterrupt])
def test_a_tick_killed_while_asking_leaves_it_to_the_next(conn, killed):
    _night(conn, 2)

    def dies():
        raise killed()
    with pytest.raises(killed):
        _run(conn, dies)
    assert tracker.setting_get(conn, "notify.quiet_last") == "1"
    assert [e["title"] for e in _run(conn, lambda: _sheet(1), at="2026-08-21T08:05:00")] == ["내가 풀 이슈 1건"]
    assert _run(conn, lambda: _sheet(1), at="2026-08-21T08:10:00") == []


def test_two_ticks_send_it_once(conn):
    """물어보는 동안 손으로 돌린 tick 이 겹쳐도 하나만 나간다."""
    _night(conn, 2)
    out = []

    def overlapped():
        out.extend(_run(conn, lambda: _sheet(1)))
        return _sheet(1)
    out.extend(_run(conn, overlapped))
    assert [e["title"] for e in out] == ["내가 풀 이슈 1건"]
    assert tracker.setting_get(conn, "notify.quiet_last") == "0"


def test_asked_only_on_the_transition(conn):
    asked = []
    ask = lambda: asked.append(1) or _sheet()
    assert _run(conn, ask, at="2026-08-21T03:00:00") == []          # 아직 조용시간
    assert asked == []
    assert len(_run(conn, ask)) == 1 and asked == [1]
    assert _run(conn, ask, at="2026-08-21T08:05:00") == [] and asked == [1]


def _answer(monkeypatch, reply):
    seen = []

    def fake(name, path, **kw):
        seen.append((name, path, kw))
        if isinstance(reply, BaseException):
            raise reply
        return io.BytesIO(reply)

    monkeypatch.setattr(config, "cli_request", fake)
    return seen


def test_stuck_now_asks_the_console_for_the_sheet(monkeypatch):
    seen = _answer(monkeypatch, json.dumps(_sheet()).encode())
    assert REAL_STUCK_NOW() == _sheet()
    assert seen == [("tick", "/issues/stuck.json", {"timeout": 60})]


@pytest.mark.parametrize("reply", [
    TimeoutError("timed out"), urllib.error.HTTPError("u", 503, "no list", {}, None), urllib.error.URLError("refused"),
    b"<html>login</html>", b"[]", b'{"error": "x"}', b'{"me": [], "asks": "1", "auto": 0}',
])
def test_stuck_now_swallows_timeout_503_and_garbage(monkeypatch, capsys, reply):
    _answer(monkeypatch, reply)
    assert REAL_STUCK_NOW() is None
    err = capsys.readouterr().err
    assert err.startswith("[watch] 막힌 이슈를 못 물었다") and err.count("\n") == 1


def test_the_sheet_the_console_builds_passes_the_check():
    """콘솔이 짓는 꼴(`stucksheet.as_json`)이 바뀌어 검사에 안 맞으면 알림이 조용히 옛 꼴로 돌아간다."""
    sheet = types.SimpleNamespace(me=[types.SimpleNamespace(iid=7, short="막혔다"), types.SimpleNamespace(iid=None, short="졌다")],
                                  auto=[1], asks=0)
    assert tick._stuck_checked(stucksheet.as_json(sheet))["me"][0] == {"iid": 7, "short": "막혔다"}


def test_stuck_now_reads_a_real_console(monkeypatch, relay_srv):
    """진짜 콘솔 처리기에 붙는다 — 끝점 주소가 맞아야 답이 오고, 세션 목록이 없는 503 은 「못 물었다」다."""
    reply = [(503, {"error": "세션 목록이 아직 없다"}), (200, _sheet())]
    monkeypatch.setattr(stuck_page, "json_reply", lambda: reply.pop(0))
    threading.Thread(target=relay_srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("WATCHDOG_OPS", f"http://127.0.0.1:{relay_srv.server_address[1]}")
    monkeypatch.setenv("WATCHDOG_TOKEN", console._read_token())
    try:
        assert REAL_STUCK_NOW() is None
        assert REAL_STUCK_NOW() == _sheet()
    finally:
        relay_srv.shutdown()


def test_tests_never_reach_the_console():
    """`stuck_fn` 을 안 준 시험에서도 콘솔에 안 나간다 — 루트 conftest 가 `tick.stuck_now` 를 막는다."""
    assert tick.stuck_now is not REAL_STUCK_NOW and tick.stuck_now() is None
