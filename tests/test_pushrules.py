"""알림 싱크 공용 규칙(이슈 #20594 판 1 Task 4) — 웹 푸시 시험의 같은 이름 사례를 `pushrules` 로도 한 벌 재고, 앱에서 치운 알림을 합친다.

웹 푸시 플러그인의 표·파일 없이도 돈다(핵심 원장만 읽는다)."""
import ast
import datetime
import json
import pathlib

import pytest

import pushrules
import retract
import tracker

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _iso(**delta):
    return (datetime.datetime.now() - datetime.timedelta(**delta)).replace(microsecond=0).isoformat()


def _note(conn, kind, title="t", *, at=None, sent=1, dedup="", issue_id=None, cleared=None):
    cur = conn.execute("INSERT INTO notification(at,kind,title,prio,issue_id,dedup,sent,gate,cleared_at) VALUES(?,?,?,?,?,?,?,?,?)",
                       (at or _iso(), kind, title, 3, issue_id, dedup, sent, "", cleared))
    conn.commit()
    return cur.lastrowid


def _decision(conn, iid, *, state="open", deferred=None):
    seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
    conn.execute("INSERT INTO issue_decision(issue_id,seq,title,created,state,deferred_at) VALUES(?,?,?,?,?,?)",
                 (iid, seq, "d", "2026-12-14T10:00:00", state, deferred))
    conn.commit()


def _chat(conn, iid, at, *, via="", state="sent"):
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state,updated,via)"
                 " VALUES(?,?,?,?,?,?,?,?,?)", (iid, "s", "m", "say", "글", at, state, at, via))
    conn.commit()


# ── 핵심만 쓴다 ──────────────────────────────────────────────────────────────────────────────

def test_pushrules_imports_no_plugin():
    tree = ast.parse((ROOT / "pushrules.py").read_text(encoding="utf-8"))
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            names.add(n.module.split(".")[0])
    assert not names & {"wpsend", "wpcard", "wpapi", "wppage", "plugins", "webpush"}, names


# ── dec_open ─────────────────────────────────────────────────────────────────────────────────

def test_dec_open(conn):
    _decision(conn, 77)
    _decision(conn, 77, state="answered")
    assert pushrules.dec_open(conn, 77) is True
    conn.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=77")
    conn.commit()
    assert pushrules.dec_open(conn, 77) is False


def test_dec_open_deferred_decision_counts_as_not_open(conn):
    _decision(conn, 79, deferred="2026-12-14T11:00:00")
    assert pushrules.dec_open(conn, 79) is False
    assert pushrules.dec_open(conn, "79") is False       # 문자열 번호도 받는다
    assert pushrules.dec_open(conn, 80) is False         # 결정이 없는 이슈


# ── target ───────────────────────────────────────────────────────────────────────────────────

def _row(conn, nid):
    return conn.execute("SELECT id, kind, title, issue_id, dedup FROM notification WHERE id=?", (nid,)).fetchone()


def test_target_is_public(conn):
    nid = _note(conn, "perm_ask", dedup="perm_ask_again:12")
    assert pushrules.target(_row(conn, nid)) == ("perm_ask", "perm_ask:12", None)


def test_target_per_kind(conn):
    assert pushrules.target(_row(conn, _note(conn, "perm_ask"))) [1].startswith("perm_ask:n")
    assert pushrules.target(_row(conn, _note(conn, "blocked", issue_id=5))) == ("blocked", "blocked:#5", 5)
    assert pushrules.target(_row(conn, _note(conn, "merge_fail", "🚨 머지 실패: #12 br-a"))) == (
        "merge_fail", "merge_fail:#12:br-a", 12)
    nid = _note(conn, "merge_fail", "알 수 없는 꼴")
    assert pushrules.target(_row(conn, nid)) == ("merge_fail", f"merge_fail:n{nid}", None)
    assert pushrules.target(_row(conn, _note(conn, "watch_fail", "⚠️ disk"))) == (
        "watch_fail", "watch_fail:감시 실패: disk", None)
    assert pushrules.target(_row(conn, _note(conn, "watch_fail", "x", dedup="claude-relogin:edge04:3"))) == (
        "login", "login:edge04", None)
    for dedup in ("pc_busy:lg:long:1", "pc_busy:lg:mem:2"):                # 한 PC 의 과부하 장은 하나다(이슈 #20886)
        assert pushrules.target(_row(conn, _note(conn, "watch_fail", dedup, dedup=dedup))) == (
            "watch_fail", "watch_fail:pc_busy:lg", None)


def test_strip_glyphs():
    assert pushrules.strip_glyphs("🚨 머지 실패: #12 br", "merge_fail") == "머지 실패: #12 br"
    assert pushrules.strip_glyphs("⚠️ disk", "watch_fail") == "감시 실패: disk"
    assert pushrules.strip_glyphs("#2393 내 글", "other") == "#2393 내 글"
    assert pushrules.strip_glyphs("⚠️ disk", "batch") == "disk"


# ── same_target ──────────────────────────────────────────────────────────────────────────────

def test_same_target_returns_earlier_sent_uncleared_rows_latest_first(conn):
    a1 = _note(conn, "blocked", "막힘: x", issue_id=12)
    a2 = _note(conn, "blocked", "막힘: x 또", issue_id=12)
    _note(conn, "blocked", "막힘: y", issue_id=13)                    # 다른 대상
    _note(conn, "blocked", "거둔 것", issue_id=12, cleared=_iso())      # 이미 거뒀다
    _note(conn, "blocked", "안 나간 것", issue_id=12, sent=0)
    new = _note(conn, "blocked", "막힘: x 또또", issue_id=12, sent=0)
    assert pushrules.same_target(f"n{new}") == [f"n{a2}", f"n{a1}"]


def test_same_target_ignores_decisions_old_rows_and_bad_seq(conn):
    d1 = _note(conn, "decision", "결정", issue_id=4)
    d2 = _note(conn, "decision", "결정 또", issue_id=4)
    assert pushrules.same_target(f"n{d2}") == []                       # 결정은 바꿔 끼지 않는다
    old = _note(conn, "blocked", "묵음", issue_id=9, at=_iso(days=retract.WINDOW_DAYS + 2))
    new = _note(conn, "blocked", "새것", issue_id=9)
    assert pushrules.same_target(f"n{new}") == [] and old and d1
    for bad in ("wd.dec.4", "n99999", "", None, 7):
        assert pushrules.same_target(bad) == []


def test_same_target_caps_at_twenty(conn):
    ids = [_note(conn, "blocked", "막힘", issue_id=3) for _ in range(25)]
    got = pushrules.same_target(f"n{ids[-1]}")
    assert got == [f"n{i}" for i in reversed(ids[:-1])][:20] and len(got) == 20


# ── talk_over ────────────────────────────────────────────────────────────────────────────────

def _issue(conn):
    return tracker.create(conn, "이슈", size="S")


def test_talk_over_after_chat(conn):
    iid = _issue(conn)
    sent = _iso(minutes=30)
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", sent) is False
    _chat(conn, iid, _iso(minutes=10))
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", sent) is True
    assert pushrules.talk_over(conn, f"wd.chat.{iid}", sent) is True       # 대화 카드도 같은 판정
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", _iso()) is False     # 보낸 때가 더 늦다


def test_talk_over_ignores_scheduled_and_unsent_chat(conn):
    iid = _issue(conn)
    _chat(conn, iid, _iso(minutes=10), via="sched")
    _chat(conn, iid, _iso(minutes=5), state="queued")
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", _iso(minutes=30)) is False


def test_talk_over_after_issue_view(conn):
    iid = _issue(conn)
    conn.execute("INSERT INTO issue_seen(issue_id,user_id,seen_at) VALUES(?,?,?)", (iid, 1, _iso(minutes=10)))
    conn.commit()
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", _iso(minutes=30)) is True
    assert pushrules.talk_over(conn, f"wd.talk.{iid}", _iso()) is False


def test_talk_over_bad_tag_is_false(conn):
    for tag in ("n5", "wd.dec.5", "wd.talk.x", "", None):
        assert pushrules.talk_over(conn, tag, _iso(days=1)) is False


# ── app_dismissed ────────────────────────────────────────────────────────────────────────────

def _seen(conn, tag, at, how="close"):
    conn.execute("INSERT INTO app_seen(tag,how,at) VALUES(?,?,?)", (tag, how, at))
    conn.commit()


def test_app_dismissed_reads_window_and_known_tags(conn):
    _seen(conn, "n5", _iso(minutes=10))
    _seen(conn, "wd.dec.77", _iso(minutes=20), "click")
    _seen(conn, "n6", _iso(days=3))                  # 창 밖
    _seen(conn, "i9", _iso(minutes=5))               # 웹 푸시가 안 세는 표지
    _seen(conn, "wd.acct", _iso(minutes=5))
    since = _iso(days=1)
    got = pushrules.app_dismissed(conn, since)
    assert set(got) == {"n5", "wd.dec.77"}
    assert got["wd.dec.77"] >= since


def test_app_dismissed_survives_a_non_text_time(conn):
    """`at` 이 글이 아닌 행(손으로 고친 DB)은 건너뛰고 나머지는 읽는다."""
    _seen(conn, "n5", b"\xff")
    _seen(conn, "n6", _iso(minutes=5))
    assert set(pushrules.app_dismissed(conn, _iso(days=1))) == {"n6"}


def test_app_dismissed_empty_and_missing_table(conn):
    assert pushrules.app_dismissed(conn, _iso(days=1)) == {}
    conn.execute("DROP TABLE app_seen")
    assert pushrules.app_dismissed(conn, _iso(days=1)) == {}


def test_ring_gap_min():
    assert pushrules.RING_GAP_MIN == 15


# ── 웹 푸시가 같은 것을 쓴다 ─────────────────────────────────────────────────────────────────

def _wp():
    import sys
    plug = str(ROOT / "plugins" / "webpush")
    if plug not in sys.path:
        sys.path.insert(0, plug)
    import wpcard
    import wpsend
    return wpsend, wpcard


def test_webpush_uses_the_same_functions():
    wpsend, wpcard = _wp()
    assert wpcard.target is pushrules.target and wpcard.strip_glyphs is pushrules.strip_glyphs
    assert wpsend.dec_open is pushrules.dec_open and wpsend.RING_GAP_MIN == pushrules.RING_GAP_MIN
    assert wpsend.TALK_TAG is pushrules.TALK_TAG
    assert wpcard._ROW_KINDS == pushrules.row_kinds()


def test_wp_dismissed_merges_app(monkeypatch, tmp_path):
    """앱에서 치운 표지가 웹 푸시의 「이미 봄」에 든다 — 둘 다 있으면 늦은 때."""
    wpsend, _ = _wp()
    p = tmp_path / "ev.log"
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(p))
    now = datetime.datetime.now().replace(microsecond=0)
    web, app = now - datetime.timedelta(minutes=30), now - datetime.timedelta(minutes=10)
    p.write_text(json.dumps({"type": "close", "tag": "n7", "at": app.isoformat()}) + "\n"
                 + json.dumps({"type": "close", "tag": "n8", "at": app.isoformat()}) + "\n", encoding="utf-8")
    conn = tracker.connect()
    try:
        _seen(conn, "n5", app.isoformat())                                # 앱에서만
        _seen(conn, "n7", web.isoformat())                                # 둘 다 — 웹이 늦다
        _seen(conn, "n8", (app + datetime.timedelta(minutes=5)).isoformat())    # 둘 다 — 앱이 늦다
        _seen(conn, "wd.dec.77", app.isoformat(), "click")
        _seen(conn, "n9", (now - datetime.timedelta(days=retract.WINDOW_DAYS + 1)).isoformat())   # 창 밖
    finally:
        conn.close()
    got = wpsend.dismissed(now)
    assert got == {"n5": app.isoformat(), "n7": app.isoformat(), "wd.dec.77": app.isoformat(),
                   "n8": (app + datetime.timedelta(minutes=5)).isoformat()}


def test_wp_dismissed_app_only_without_event_file(monkeypatch, tmp_path):
    wpsend, _ = _wp()
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(tmp_path / "none.log"))
    now = datetime.datetime.now().replace(microsecond=0)
    conn = tracker.connect()
    try:
        _seen(conn, "n5", (now - datetime.timedelta(minutes=3)).isoformat())
    finally:
        conn.close()
    assert wpsend.dismissed(now) == {"n5": (now - datetime.timedelta(minutes=3)).isoformat()}


def test_wp_dismissed_survives_an_unreadable_app_record(monkeypatch, tmp_path, capfd):
    """앱 기록을 못 읽어도(DB 가 안 열린다) 웹 푸시의 관측 기록은 그대로 돌려주고 한 줄만 남긴다 — 「이미 봄」 판정이 통째로 죽지 않는다."""
    wpsend, _ = _wp()
    p = tmp_path / "ev.log"
    monkeypatch.setenv("WATCHDOG_WEBPUSH_EVENTS", str(p))
    now = datetime.datetime.now().replace(microsecond=0)
    web = now - datetime.timedelta(minutes=10)
    p.write_text(json.dumps({"type": "close", "tag": "n7", "at": web.isoformat()}) + "\n", encoding="utf-8")

    def locked():
        raise tracker.sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(wpsend.tracker, "connect", locked)
    assert wpsend.dismissed(now) == {"n7": web.isoformat()}
    err = capfd.readouterr().err
    assert "OperationalError" in err and "앱에서 치운 기록을 못 읽었다" in err
