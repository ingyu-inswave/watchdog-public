"""talkpair — 흐름 끝의 짝(`last`), 목록의 답(`talkmine`), 본 것(`pair_seen`)과 그 주소(이슈 #20883, 계획 1.3~1.6). 시각은 지금 기준
상대값이다(`talk_data`)."""
import json
import os

import pytest

import console
import sessionacts
import sessionchat
import sessionchat_data as sd
import talk_data as tk
import talkflow
import talkmine
import talkpair
import talkview
import teamsync
import tracker
import transcript_data as td
from helpers import LiveConsole

A, B, C = "c0000000a", "c0000000b", "c0000000c"
LONG = "**결론**입니다. 이 쪽을 권합니다. " + "가" * 200 + "\n\n둘째 문단."


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def mine(mid, sec, n=1):
    return td.peer_turn(f"[관제소 이슈 #1 대화 {mid} · 사용자가 보냄 · 2027-01-01 09:00]\n\n물음", f"p{mid}{n}", ts=tk.z(sec))


def say(text, sec, uuid):
    return dict(td.answer(text, ts=tk.z(sec)), uuid=uuid)


def end(sec):
    return td.turn_end(ts=tk.z(sec))


class Talk:
    """회차 하나인 대화 — 기록 행과 보낸 글을 함께 짓는다."""

    def __init__(self, conn, tmp_path, monkeypatch, n=1):
        self.conn, self.tmp, self.mp = conn, tmp_path, monkeypatch
        self.iid = tracker.create(conn, "짝", size="S")
        self.sid, self.bg = tk.session(conn, self.iid, 0, n=n)
        self.rows = [td.turn_user("일", "p0", ts=tk.z(1)), say("시작", 2, "u0"), end(3)]
        self.write()

    def write(self, *rows):
        self.rows += rows
        self.path = tk.transcript(self.tmp, self.mp, self.sid, self.rows)

    def send(self, mid, sec, text="물음", **kw):
        cid = tk.chat(self.conn, self.iid, sec, kw.pop("sid", self.sid), mid, text, fids=kw.pop("fids", ()))
        for k, v in kw.items():
            self.conn.execute(f"UPDATE issue_session_chat SET {k}=? WHERE id=?", (v, cid))
        self.conn.commit()
        return cid

    def reg(self, **kw):
        return [sd.reg(sid=self.sid, bg=self.bg, **kw)]

    def threads(self, registry):
        return talkflow.threads(self.conn, self.iid, agents={}, registry=registry)

    def last(self, registry="live", **kw):
        registry = self.reg() if registry == "live" else registry
        return talkpair.last(self.conn, self.iid, self.threads(registry), registry=registry, **kw)

    def items(self, registry="live"):
        registry = self.reg() if registry == "live" else registry
        return {x["mid"]: x for x in talkmine.items(self.conn, self.iid, threads=self.threads(registry), registry=registry)}

    def seen(self, mid, key):
        return talkpair.mark_seen(self.conn, self.iid, mid, key)


@pytest.fixture
def t(conn, tmp_path, monkeypatch):
    return Talk(conn, tmp_path, monkeypatch)


# ── last ─────────────────────────────────────────────────────────────────────

def test_last_shape(t):
    t.send(A, 10, "어느 쪽이 낫나")
    t.write(mine(A, 11), say(LONG, 20, "u1"), say("뒤의 말", 21, "u2"), end(22))
    # 같은 턴의 끝 글은 짧고 400자 넘는 글도 없다 — 짧은 진짜 답
    got = t.last()
    assert got["key"] == "ans:u2" and got["between"] is True
    t.write(mine(B, 31), say(LONG, 40, "u3"), end(41), td.note_turn("n1", tk.z(50)), say("더 한 말", 51, "u4"), end(52))
    t.send(B, 30, "그럼 이것은")
    got = t.last()
    html = got.pop("html")
    assert got == {"mids": [B], "texts": ["그럼 이것은"], "asked": tk.loc(30), "st": "ans", "key": "ans:u3", "akey": "u3", "at": tk.loc(40),
                   "lead": "결론입니다. 이 쪽을 권합니다. " + "가" * 200, "more": True, "held": None, "after": 1, "between": False,
                   "seen": False, "older": 0}
    assert "<strong>결론</strong>" in html or "<b>결론</b>" in html
    assert "둘째 문단" in html


def test_none_without_my_words(t):
    assert t.last() is None
    t.send(A, 10, sessionacts.card_text([{"question": "어느 쪽"}], {"어느 쪽": "가"}))
    t.send(B, 11, "이 글은 빼라", via="drop")
    t.send(C, 12, sessionchat.WAKE_HEADS[0] + " — 이어 가라")
    assert t.last() is None


@pytest.mark.parametrize("kw", [{"state": "failed"}, {"state": "given"}, {"fate": "swap"}, {"fate": "drop"}, {"state": "withdrawn"}])
def test_words_nobody_will_answer_are_skipped(t, kw):
    """세션에 안 갔거나 거둔 글은 답을 기다리는 글이 아니다 — 앞 글의 짝이 그대로 마지막이다."""
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    t.send(B, 15, "못 간 글", **kw)
    assert t.last()["mids"] == [A]
    assert "a" not in t.items().get(B, {})


def test_resent_original_is_skipped(t):
    cid = t.send(A, 10, "옛 글")
    t.send(B, 20, "다시 보낸 글", resend_of=cid)
    assert t.last()["mids"] == [B] and "a" not in t.items()[A]


def test_unread_words_wait(t):
    t.send(A, 10)
    got = t.last()
    assert (got["st"], got["key"], got["akey"], got["html"], got["lead"], got["at"]) == ("wait", "wait:", "", "", "", "")
    t.send(B, 12, "하나 더")
    assert t.last()["mids"] == [A, B]                   # 아직 안 읽힌 글끼리는 한 묶음이다
    assert t.last(registry=[])["st"] == "none"          # 세션이 없다 — 읽힐 일이 없다
    assert t.last(registry=None)["st"] == "wait"        # 등록부를 못 읽었다 — 굳히지 않는다


@pytest.mark.parametrize("kw", [{"state": "waking"}, {"state": "held"}, {"state": "after"}, {"state": "held", "sid": "", "via": "relay"}])
def test_words_on_their_way_wait_without_a_session(t, kw):
    t.send(A, 10, **kw)
    assert t.last(registry=[])["st"] == "wait"


def test_background_work_holds_then_hardens(t, monkeypatch):
    t.send(A, 10)
    t.write(mine(A, 11), say("시험 결과를 기다린다.", 20, "u1"), end(21))
    running = {"items": [{"id": "b1"}], "ends": {}, "subs": []}
    monkeypatch.setattr(sessionchat, "bg_of", lambda path, row: running if row else None)
    assert t.last()["key"] == "hold:u1" and t.last()["lead"] == "시험 결과를 기다린다."
    assert t.last(registry=[])["key"] == "short:u1"     # 끝나지 않은 작업을 두고 세션이 끝났다
    assert t.last(registry=None)["st"] == "hold"        # 도는 작업을 모르면 끝났다고 하지 않는다
    monkeypatch.setattr(sessionchat, "bg_of", lambda path, row: {"items": [], "ends": {}, "subs": []})
    assert t.last()["key"] == "ans:u1"


def test_maybe_carries_the_earlier_words(t):
    t.send(A, 10)
    t.write(mine(A, 11), say("**네**, 그렇게 했다.\n기다린다.", 20, "u1"), end(21), td.note_turn("n1", tk.z(30)), say(LONG, 31, "u2"), end(32))
    got = t.last()
    assert got["key"] == "maybe:u2" and got["held"] == {"at": tk.loc(20), "text": "네, 그렇게 했다. 기다린다."}


def test_attachment_only_words(t):
    import issue_file
    fid = issue_file.save(t.conn, t.iid, "a.png", sd.PNG)
    doc = issue_file.save(t.conn, t.iid, "a.txt", b"x")
    t.send(A, 10, "", fids=[fid])
    t.send(B, 11, "", fids=[fid, doc])
    assert t.last()["texts"] == ["그림 1장만 보냄", "그림 1장 · 파일 1개만 보냄"]


def test_answer_in_an_earlier_round(t, conn, tmp_path, monkeypatch):
    """창 밖 실이어도 읽는다. 기록이 지워진 회차의 글은 짝이 없다."""
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    tk.session(conn, t.iid, 1000, n=2)
    assert t.last(registry=[])["key"] == "ans:u1"
    os.unlink(t.path)
    monkeypatch.setattr(talkflow.transcript, "path_for", lambda sid: None)
    assert talkpair.last(conn, t.iid, talkflow.threads(conn, t.iid, agents={}, registry=[], path_for=lambda s: None), registry=[]) is None


# ── 본 것 ────────────────────────────────────────────────────────────────────

def test_seen_follows_the_key(t):
    t.send(A, 10)
    assert t.seen(A, "wait:") == (200, {"ok": True})
    assert t.last()["seen"] is True
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    assert t.last()["seen"] is False                    # 기다리는 중에 걷었어도 답이 오면 다시 선다
    t.seen(A, "ans:u1")
    assert t.last()["seen"] is True
    assert [tuple(r) for r in t.conn.execute("SELECT mid, person, key, issue_id FROM pair_seen WHERE mid<>''")] == [(A, 0, "ans:u1", t.iid)]


def test_later_words_count_as_seen_and_older_counts_the_rest(t):
    """답보다 뒤에 보낸 글이 있으면 그 답은 본 것이다. 답이 오기 앞서 보낸 글이 있으면 그 답은 안 본 채 남는다."""
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    t.send(B, 30)
    t.write(mine(B, 31), say(LONG, 40, "u2"), end(41))
    assert (t.last()["seen"], t.last()["older"]) == (False, 0)
    t.send(C, 35)
    t.write(mine(C, 42), say(LONG, 50, "u3"), end(51))
    got = t.last()
    assert (got["mids"], got["seen"], got["older"]) == ([C], False, 1)
    items = t.items()
    assert [items[m]["a"]["new"] for m in (A, B, C)] == [False, True, True]
    t.seen(B, "ans:u2")
    assert t.last()["older"] == 0 and t.items()[B]["a"]["new"] is False


def test_failed_words_after_the_answer_still_show_the_person_was_there(t):
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    t.send(B, 30, state="failed")
    assert t.last()["mids"] == [A] and t.last()["seen"] is True


def test_baseline_is_planted_once_for_an_old_database(conn, tmp_path):
    p = tmp_path / "old.db"
    old = tracker.connect(p)
    assert [tuple(r) for r in old.execute("SELECT mid, person, key FROM pair_seen")] == [("", 0, "0")]     # 새 DB
    iid = tracker.create(old, "옛 이슈", size="S")
    ids = [tracker.add_session_chat(old, iid, "s", f"c0000000{n}", "socket", "글", []) for n in range(3)]
    old.execute("DROP TABLE pair_seen")
    old.commit()
    old.close()
    tracker._PREPARED.clear()
    for _ in range(2):
        c = tracker.connect(p)
        assert c.execute("SELECT key FROM pair_seen WHERE mid=''").fetchone()[0] == str(ids[-1])
        tracker.add_session_chat(c, iid, "s", "c00000009", "socket", "글", [])
        c.close()
        tracker._PREPARED.clear()


def test_words_before_the_deploy_are_seen(t):
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    t.conn.execute("UPDATE pair_seen SET key=(SELECT MAX(id) FROM issue_session_chat) WHERE mid=''")
    t.conn.commit()
    assert t.last()["seen"] is True and t.items()[A]["a"]["new"] is False


def test_mark_seen_refuses_strangers(t):
    other = tracker.create(t.conn, "남의 이슈", size="S")
    t.send(A, 10)
    assert talkpair.mark_seen(t.conn, other, A, "wait:")[0] == 404
    assert t.seen("c99999999", "wait:")[0] == 404 and t.seen("", "0")[0] == 404
    for bad in ("", "ans", "뭐:u1", "ans:" + "u" * 300, "ans:u 1", "ans:<b>"):
        assert t.seen(A, bad)[0] == 400, bad
    assert t.conn.execute("SELECT COUNT(*) FROM pair_seen WHERE mid<>''").fetchone()[0] == 0


def test_seen_rows_leave_with_the_issue(t):
    t.send(A, 10)
    t.seen(A, "wait:")
    assert "pair_seen" in teamsync.PURGE_ISSUE_TABLES
    tracker.delete(t.conn, t.iid)
    assert [r[0] for r in t.conn.execute("SELECT mid FROM pair_seen")] == [""]


def test_reading_writes_nothing(t):
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    before = t.conn.total_changes
    t.last(), t.items(), talkmine.render(t.conn, t.iid, v_in="", agents={}, registry=t.reg())
    talkmine.answer(t.conn, t.iid, A, agents={}, registry=t.reg())
    assert t.conn.total_changes == before and not t.conn.in_transaction


# ── 목록과 판 표시 ───────────────────────────────────────────────────────────

def test_items_carry_the_answer(t):
    t.send(A, 10)
    t.send(B, 12)
    t.write(mine(A, 11), mine(B, 13, 2), say("# 제목\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |\n\n" + LONG + " `끝`" + "하" * 2000, 20, "u1"), end(21))
    a, b = (t.items()[m]["a"] for m in (A, B))
    assert set(a) == {"st", "at", "text", "key", "same", "new"}
    assert (a["same"], b["same"]) == (True, False)      # 목록은 새것이 위다 — 앞 글이 「위 글과 같은 답」이다
    assert b["st"] == "ans" and b["at"] == tk.loc(20) and b["key"] == "ans:u1" and b["new"] is True
    assert b["text"].startswith("제목\n가 나\n1 2\n결론입니다.") and "끝하하" in b["text"] and len(b["text"]) == 1200


def test_render_and_flow_agree_on_the_version(t):
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    v = json.loads(talkmine.render(t.conn, t.iid, v_in="", agents={}, registry=t.reg())[1])["v"]
    assert v.endswith("|aans:u1:0:0")
    h = talkview.render_flow(t.conn, t.iid, sid=t.sid, token="t", agents={}, registry=t.reg())[1]
    assert f'data-mine-v="{v}"' in h
    assert talkmine.render(t.conn, t.iid, v_in=v, agents={}, registry=t.reg()) == (304, "")
    t.seen(A, "ans:u1")
    code, body = talkmine.render(t.conn, t.iid, v_in=v, agents={}, registry=t.reg())
    assert code == 200 and json.loads(body)["v"].endswith("|aans:u1:1:0")


def test_answer_body(t):
    t.send(A, 10)
    assert talkmine.answer(t.conn, t.iid, A, agents={}, registry=t.reg()) == (404, "")          # 아직 답이 없다
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    code, body = talkmine.answer(t.conn, t.iid, A, agents={}, registry=t.reg())
    got = json.loads(body)
    assert code == 200 and set(got) == {"st", "at", "html", "held"} and got["held"] is None
    assert got["st"] == "ans" and got["at"] == tk.loc(20) and got["html"] == t.last()["html"]
    assert talkmine.answer(t.conn, t.iid, "c99999999", agents={}, registry=[]) == (404, "")
    assert talkmine.answer(t.conn, 987654, A, agents={}, registry=[]) == (404, "")


def test_short_setting_is_read(t, monkeypatch):
    t.send(A, 10)
    t.write(mine(A, 11), say("나" * 100, 20, "u1"), end(21))
    monkeypatch.setattr(sessionchat, "bg_of", lambda path, row: {"items": [{}], "ends": {}, "subs": []})
    assert t.last()["st"] == "hold"
    tracker.setting_set(t.conn, "talk.pair_short", "50")
    assert t.last()["st"] == "ans"
    tracker.setting_set(t.conn, "talk.pair_short", "이상한 값")
    assert t.last()["st"] == "hold"


def test_prefs_put_the_choice_on_the_root(conn):
    assert 'data-pair="end"' in talkview.read_prefs(conn)
    for v in ("open", "off"):
        tracker.setting_set(conn, "talk.pair", v)
        assert f'data-pair="{v}"' in talkview.read_prefs(conn)


# ── 주소 ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def web(t, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({}, 0))
    monkeypatch.setattr(console, "_registry_shown", lambda: (t.reg(), ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u1"), end(21))
    with LiveConsole() as c:
        yield c


def test_route_answer(web, t):
    code, hdrs, body = web.request("GET", f"/issues/{t.iid}/talk/mine?answer={A}")
    assert code == 200 and hdrs["content-type"] == "application/json; charset=utf-8" and json.loads(body)["st"] == "ans"
    assert web.request("GET", f"/issues/{t.iid}/talk/mine?answer=c99999999")[0] == 404
    assert t.conn.execute("SELECT COUNT(*) FROM pair_seen WHERE mid<>''").fetchone()[0] == 0


def test_route_pair_seen(web, t):
    path = f"/issues/{t.iid}/talk/pair-seen"
    code, _loc, _body = web.post(path, {"mid": A, "key": "ans:u1"}, token="틀림")
    assert code == 403 and t.last()["seen"] is False
    code, _loc, body = web.post(path, {"mid": A, "key": "ans:u1"}, token="tok")
    assert code == 200 and json.loads(body) == {"ok": True} and t.last()["seen"] is True
    assert web.post(path, {"mid": "c99999999", "key": "ans:u1"}, token="tok")[0] == 404
    assert web.post(path, {"mid": A}, token="tok")[0] == 400
    assert web.request("GET", path)[0] == 404
    assert console._human_press(path, {}) is False      # 화면이 스스로 보내는 기록이다 — 지어 둔 화면을 안 버린다
