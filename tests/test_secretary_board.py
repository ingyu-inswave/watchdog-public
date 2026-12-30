"""조수 판(이슈 #20111 판 3 작업 3) — 낱말(시안 6절 둘째 표)·목록·「볼 것」 수(7절)·`/secretary` 행선지(결정 10·37)와 주소들.

등록부는 `sessguard.registry_rows()` 꼴의 행을 손으로 짓는다. 진짜 세션은 띄우지 않는다."""
import json
import re
import time
import urllib.parse

import pytest

import console
import next_action
import permask
import repos
import secretary
import secretary_board as sbd
import secretary_ledger
import sessionchat
import tempsec
import tracker
import transcript
from helpers import LiveConsole, relay_request

SID, BG = "5ec0aaaa-1111-4222-8333-444444444444", "5ec0aaaa"
TSID, TBG = "7e30bbbb-1111-4222-8333-444444444444", "7e30bbbb"


def _reg(sid=SID, bg=BG, status="busy", at=0):
    return {"sid": sid, "bg": bg, "pid": 4242, "status": status, "status_at": at, "started_at": 0, "waiting_for": "",
            "sock": "", "cwd": "", "kind": "bg", "spare": False, "name": ""}


def _sec(conn, *, session=True):
    iid = tracker.create(conn, secretary.title_for(conn, repos.NO_REPO), body="조수", tags=repos.with_tag(secretary_ledger.TAG, repos.NO_REPO), owner="me", size="S")
    if session:
        tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID, bg_id=BG)
    return iid


def _temp(conn, sec, text="타워 디스크 봐 줘", *, session=False):
    with tempsec.lock():
        child = tempsec.create_child(conn, sec, text, [])
    if session:
        tracker.add_session(conn, child, f"i{child}x1", claude_sid=TSID, bg_id=TBG)
    return child


def _ago(sec):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - sec))


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """질문 카드·권한 요청·기록 꼬리는 비어 있다 — 시험이 필요한 것만 채운다."""
    monkeypatch.setattr(permask, "card_waits", lambda conn, live=None: [])
    monkeypatch.setattr(permask, "open_rows", lambda conn: [])
    monkeypatch.setattr(sbd, "_tail_rows", lambda sid: [])


# ── 낱말(시안 6절 둘째 표) ─────────────────────────────────────────────────────

def test_word_table(conn, monkeypatch):
    sec = _sec(conn)
    w = lambda reg: sbd.word(conn, sec, reg)       # noqa: E731
    # 작업 중 — 등록부가 일하는 중(하위 작업만 도는 때도 busy 다), 깨우는 중, 세대를 바꾸는 중
    assert w([_reg(status="busy")]) == w([_reg(status="shell")]) == "작업 중"
    monkeypatch.setattr(sessionchat, "waking", lambda sid: sid == SID)
    assert w([]) == "작업 중"
    monkeypatch.setattr(sessionchat, "waking", lambda sid: False)
    lease = tracker.lease_add(conn, sec, "relay", BG, "9999aaaa")
    assert w([]) == "작업 중"
    tracker.lease_mark(conn, lease, "closed_at")
    # 쉬는 중 · 종료됨
    assert w([_reg(status="idle")]) == "쉬는 중"
    assert w([]) == w([_reg(sid="x", bg="other", status="busy")]) == "종료됨"
    # 답 기다림 — 등록부의 기다림, 승인 창·계정 한도(기록 꼬리), 권한 요청, 질문 카드, 열린 결정
    assert w([_reg(status="waiting")]) == "답 기다림"
    monkeypatch.setattr(sbd, "_tail_rows", lambda sid: [{"type": "user"}])
    for kind in ("held", "limit"):
        monkeypatch.setattr(transcript, "block", lambda rows, kind=kind, **kw: kind)
        assert w([_reg(status="idle")]) == "답 기다림", kind
    monkeypatch.setattr(transcript, "block", lambda rows, **kw: "idle")
    assert w([_reg(status="idle")]) == "쉬는 중"
    monkeypatch.setattr(permask, "open_rows", lambda conn: [{"session_id": SID, "created_at": _ago(60)}])
    assert w([_reg(status="busy")]) == "답 기다림"              # 볼 것이 작업 중을 이긴다
    monkeypatch.setattr(permask, "open_rows", lambda conn: [])
    monkeypatch.setattr(permask, "card_waits", lambda conn, live=None: [{"iid": sec, "sid": SID}])
    assert w([_reg(status="idle")]) == "답 기다림"
    monkeypatch.setattr(permask, "card_waits", lambda conn, live=None: [])
    did = tracker.add_decision(conn, sec, title="어느 쪽", body="1) 예 2) 아니오")
    assert w([]) == "답 기다림"                                  # 결정을 올리고 턴을 끝낸 세션도 답을 기다린다
    tracker.defer_decision(conn, did, True)
    assert w([]) == "종료됨"                                     # 밀어 둔 결정은 메뉴 숫자처럼 안 센다


def test_word_temp_launching_and_unsure(conn):
    sec = _sec(conn)
    child = _temp(conn, sec)
    assert sbd.word(conn, child, []) == "띄우는 중"               # 이슈는 섰고 세션은 아직
    cid = tracker.add_session_chat(conn, sec, SID, "m1", "socket", "맡김", "", state="temp")
    tracker.set_session_chat_state(conn, cid, "unsure", child_id=child)
    assert sbd.word(conn, child, []) == "상태 모름"               # 떴는지 모르는 임시 조수(결정 33)
    other = _temp(conn, sec, "둘째", session=True)
    assert sbd.word(conn, other, []) == "종료됨"
    assert sbd.word(conn, other, [_reg(TSID, TBG, "busy")]) == "작업 중"


def test_word_unknown_registry(conn):
    sec = _sec(conn)
    child = _temp(conn, sec)
    assert sbd.word(conn, sec, None) == sbd.word(conn, child, None) == "상태 모름"
    b = sbd.board(conn, None, None, 100.0)
    assert b["sec"]["word"] == "상태 모름" and b["temps"][0]["word"] == "상태 모름" and not b["busy"]


def test_words_are_the_spec_six_not_the_talk_head_words():
    assert sbd.WORDS == ("작업 중", "답 기다림", "쉬는 중", "종료됨", "상태 모름", "띄우는 중")
    assert sessionchat.STATUS_WORD["waiting"] == "나를 기다림"       # 대화 머리 낱말은 그대로다


# ── 목록 ──────────────────────────────────────────────────────────────────────

def test_board_shape_and_order(conn):
    sec = _sec(conn)
    a = _temp(conn, sec, "첫 부탁\n둘째 줄")
    b = _temp(conn, sec, "둘째 부탁", session=True)
    conn.execute("UPDATE issue SET created=? WHERE id=?", ("2020-01-02T14:47:10", a))
    conn.commit()
    cid = tracker.add_session_chat(conn, sec, SID, "m1", "socket", "타워 디스크 봐 줘\n자세히", "")
    now = time.time()
    got = sbd.board(conn, None, [_reg(status="busy", at=int((now - 120) * 1000)), _reg(TSID, TBG, "idle")], now)
    assert list(got) == ["at", "name", "sec", "temps", "see", "full", "busy", "secs", "repos"]
    assert got["at"] == now and got["name"] == "조수" and got["busy"] and not got["full"]
    s = got["sec"]
    assert s is got["secs"][0] and list(s)[:5] == ["id", "repo", "label", "word", "since"]
    assert (s["id"], s["word"], s["url"]) == (sec, "작업 중", f"/secretary/{sec}") and abs(s["since"] - (now - 120)) < 1
    assert s["tail"] == "타워 디스크 봐 줘"                         # 이 일을 시작한 뒤 닿은 사람 글의 첫 줄
    assert [t["id"] for t in got["temps"]] == [a, b]               # 먼저 맡긴 것이 위
    t = got["temps"][0]
    assert list(t) == ["id", "ask", "word", "since", "given", "url"]
    assert (t["ask"], t["word"], t["given"], t["url"]) == ("첫 부탁", "띄우는 중", "14:47", f"/secretary/{a}")
    assert got["temps"][1]["word"] == "쉬는 중"
    # 사람 글로 시작하지 않은 일이면 꼬리가 빈다
    conn.execute("UPDATE issue_session_chat SET updated=? WHERE id=?", (_ago(3600), cid))
    conn.commit()
    assert sbd.board(conn, None, [_reg(status="busy", at=int((now - 120) * 1000))], now)["sec"]["tail"] == ""
    _temp(conn, sec, "셋째")
    assert sbd.board(conn, None, [], now)["full"]


def test_see_counts_and_clears_on_seen(conn):
    sec = _sec(conn)
    child = _temp(conn, sec)
    me, other = 1, 2
    reg = [_reg(status="idle")]
    assert sbd.board(conn, me, reg, 0)["see"] == 0
    tracker.add_log(conn, sec, f"{tempsec.RESULT_HEAD} #{child} 디스크 62%")
    tracker.add_log(conn, sec, f"{tempsec.LATE_HEAD} #{child} 늦은 세션을 껐다")      # 늦은 세션 끔은 안 센다
    assert sbd.board(conn, me, reg, 0)["see"] == 1
    later = _ago(-5)
    tracker.seen_set(conn, child, me, later)                     # 그 임시 조수 대화를 봤다
    assert sbd.board(conn, me, reg, 0)["see"] == 0
    assert sbd.board(conn, other, reg, 0)["see"] == 1            # 사람마다
    assert sbd.board(conn, None, reg, 0)["see"] == 1
    # 조수 대화의 못 띄움·떴는지 모름·전달 안 됨 행 — 조수 대화를 본 때 걷힌다
    cid = tracker.add_session_chat(conn, sec, SID, "m2", "socket", "글", "", state="temp")
    tracker.set_session_chat_state(conn, cid, "after", reason="temp_fail")
    tracker.add_session_chat(conn, sec, SID, "m3", "socket", "글", "", state="failed")
    tracker.add_session_chat(conn, sec, SID, "m4", "socket", "글", "", state="sent")
    assert sbd.board(conn, me, reg, 0)["see"] == 2
    tracker.seen_set(conn, sec, me, _ago(-10))
    assert sbd.board(conn, me, reg, 0)["see"] == 0
    # 답 기다림인 조수는 볼 것 — 보기만 해서는 안 걷힌다
    assert sbd.board(conn, me, [_reg(status="waiting")], 0)["see"] == 1


def test_viewing_a_secretary_chat_writes_the_seen_time(conn):
    """대화 화면을 열면 적는 열람(`seen_mark`)은 리포트가 없으면 안 적는다 — 조수·임시 조수 이슈는 새 줄이 있으면 적는다."""
    sec = _sec(conn)
    child = _temp(conn, sec)
    plain = tracker.create(conn, "보통 이슈", size="S")
    for iid in (sec, child, plain):
        tracker.seen_set(conn, iid, 1, "2026-01-01T00:00:00")
    tracker.add_log(conn, sec, f"{tempsec.RESULT_HEAD} #{child} 끝")
    tracker.add_log(conn, plain, "줄")
    for iid in (sec, child, plain):
        tracker.seen_mark(conn, iid, 1)
    assert tracker.seen_get(conn, sec, 1) > "2026-01-01T00:00:00"
    assert tracker.seen_get(conn, child, 1) > "2026-01-01T00:00:00"      # 결과 줄은 부모에 있다
    assert tracker.seen_get(conn, plain, 1) == "2026-01-01T00:00:00"     # 다른 이슈는 종전대로


# ── 행선지 ────────────────────────────────────────────────────────────────────

def test_dest_rules(conn):
    assert sbd.dest(conn) == ("go", secretary.PAGE_PATH)          # 조수 이슈가 없다
    sec = _sec(conn, session=False)
    assert sbd.dest(conn) == ("go", f"/secretary/{sec}")          # 꺼져 있어도 그 대화
    _temp(conn, sec)
    assert sbd.dest(conn) == ("pick", None)                        # 안 끝난 임시 조수가 있으면 목록


def test_dest_closed_secretary_with_temps(conn):
    sec = _sec(conn)
    child = _temp(conn, sec)
    tracker.update(conn, sec, state="done")
    assert sbd.dest(conn) == ("pick", None)
    b = sbd.board(conn, None, [], 0)
    assert b["sec"] is None and [t["id"] for t in b["temps"]] == [child]
    html = sbd.render_pick("tok", b)
    rows = re.findall(r'<a class="sec-row" href="([^"]+)"[^>]*>.*?<b>([^<]*)</b>', html)
    assert rows[0] == (secretary.PAGE_PATH, "조수 · 시작 전")            # 첫 줄이 시작 화면으로
    assert rows[1] == (f"/secretary/{child}", "타워 디스크 봐 줘")


def test_pick_page_carries_voice_to_the_talks_only(conn):
    """바로가기 `?voice=1` 이 고르기 화면을 거쳐도 고른 대화가 녹음을 시작한다(이슈 #20347)."""
    sec = _sec(conn)
    child = _temp(conn, sec)
    b = sbd.board(conn, None, [], 0)
    hrefs = lambda html: re.findall(r'<a class="sec-row" href="([^"]+)"', html)
    html = sbd.render_pick("tok", b, True)
    assert hrefs(html) == [f"/secretary/{sec}?voice=1", f"/secretary/{child}?voice=1"] and sbd.VOICE_HINT in html
    plain = sbd.render_pick("tok", b)
    assert "voice=1" not in plain and sbd.VOICE_HINT not in plain
    assert hrefs(sbd.render_pick("tok", {**b, "secs": [], "temps": []}, True)) == [secretary.PAGE_PATH]


def test_pick_page_give_box_only_while_busy_and_says_why_when_full(conn):
    sec = _sec(conn)
    _temp(conn, sec)
    title = re.compile(r"<title>([^<]*)</title>")
    idle = sbd.render_pick("tok", sbd.board(conn, None, [_reg(status="idle")], 0))
    assert "대화 고르기" in title.search(idle).group(1) and "임시 조수에게 바로 맡기기" not in idle
    assert 'name="wd-refresh" content="30"' in idle or 'http-equiv="refresh" content="30"' in idle
    busy = sbd.render_pick("tok", sbd.board(conn, None, [_reg(status="busy")], 0))
    assert "임시 조수에게 바로 맡기기" in busy and 'placeholder="임시 조수에게 맡길 일"' in busy
    assert f'action="/issues/{sec}/sessionchat"' in busy and 'name="when" value="temp"' in busy
    assert f'data-draft="temp:{sec}"' in busy                                            # 쓰던 글을 남긴다(이슈 #20683)
    assert re.search(r'name="once" value="[0-9a-f]{20}"', busy)
    _temp(conn, sec, "둘")
    _temp(conn, sec, "셋")
    full = sbd.render_pick("tok", sbd.board(conn, None, [_reg(status="busy")], 0))
    assert tempsec.FULL_TEXT in full and "<textarea" not in full


# ── 주소 ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    with LiveConsole() as lc:
        yield lc


def test_secretary_talk_route_302_for_plain_issue(conn, live):
    plain = tracker.create(conn, "보통 이슈", size="S")
    assert live.get_raw(f"/secretary/{plain}")[:2] == (302, f"/issues/{plain}/talk")
    assert live.get_raw(f"/secretary/{plain}?session=ab")[:2] == (302, f"/issues/{plain}/talk?session=ab")    # 질의를 잇는다
    sec = _sec(conn)
    child = _temp(conn, sec)
    for iid in (sec, child):
        code, _loc, body = live.get_raw(f"/secretary/{iid}")
        assert code == 200 and 'data-flow="/issues/%d/talk/flow"' % iid in body, iid


def test_secretary_entry_route(conn, live):
    assert live.get_raw("/secretary")[:2] == (302, secretary.PAGE_PATH)
    sec = _sec(conn)
    assert live.get_raw("/secretary")[:2] == (302, f"/secretary/{sec}")
    _temp(conn, sec)
    code, _loc, body = live.get_raw("/secretary")
    assert code == 200 and "대화 고르기" in body
    before = conn.execute("PRAGMA data_version").fetchone()[0]
    live.get_raw("/secretary")
    assert conn.execute("PRAGMA data_version").fetchone()[0] == before    # GET 은 아무것도 안 쓴다


def test_state_endpoint_json(conn, live):
    sec = _sec(conn)
    child = _temp(conn, sec)
    code, h, raw = live.request("GET", "/secretary/state")
    obj = json.loads(raw)
    assert code == 200 and h["content-type"].startswith("application/json") and h["cache-control"] == "no-store"
    assert obj["name"] == "조수" and obj["sec"]["id"] == sec and [t["id"] for t in obj["temps"]] == [child]
    assert obj["temps"][0]["word"] == "띄우는 중"


def test_seen_post_records(conn, live):
    sec = _sec(conn)
    child = _temp(conn, sec)
    me = next_action.reader(conn)
    assert me is not None
    form = lambda **kw: (urllib.parse.urlencode(kw).encode(), "application/x-www-form-urlencoded")   # noqa: E731
    post = lambda path, body: live.request("POST", path, {"Content-Type": body[1]}, body[0])          # noqa: E731
    assert post(f"/secretary/{child}/seen", form())[0] == 403
    assert tracker.seen_get(conn, child, me) is None
    code, _h, raw = post(f"/secretary/{child}/seen", form(token="tok"))
    assert (code, json.loads(raw)["ok"]) == (200, True) and tracker.seen_get(conn, child, me)
    plain = tracker.create(conn, "보통 이슈", size="S")
    assert post(f"/secretary/{plain}/seen", form(token="tok"))[0] == 404


def test_fold_post(conn, live, monkeypatch):
    sec = _sec(conn)
    child = _temp(conn, sec)
    form = (urllib.parse.urlencode({"token": "tok"}).encode(), "application/x-www-form-urlencoded")
    code, _h, raw = live.request("POST", f"/secretary/{child}/fold", {"Content-Type": form[1]}, form[0])
    assert code == 200 and json.loads(raw)["ok"] and tracker.get(conn, child)["state"] == "done"
    code, _h, raw = live.request("POST", f"/secretary/{child}/fold", {"Content-Type": form[1]}, form[0])
    assert code == 409 and not json.loads(raw)["ok"]


def test_secretary_routes_open_offsite(conn):
    """사외 길에는 허용 목록이 없다 — 명시한 404 만 막힌다. 조수 주소 셋은 폰에서 열려야 한다(`/statusbar` 의 사외 규칙은 #20109 몫이다)."""
    import tlsserve
    sec = _sec(conn)
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        for path in ("/secretary", f"/secretary/{sec}", "/secretary/state"):
            s, _h, _b = relay_request(srv, "GET", path, origin="https://team.example.org")
            assert s in (200, 302), (path, s)
    finally:
        srv.server_close()


# ── 저장소마다 조수(이슈 #20243 판 1 작업 4) ──────────────────────────────────────

def _sec_at(conn, key, *, session=False, sid=SID, bg=BG):
    """`조수,repo:<key>` 조수 → 번호."""
    iid = tracker.create(conn, secretary.title_for(conn, key), body="조수", tags=repos.with_tag(secretary_ledger.TAG, key),
                         owner="me", size="S")
    if session:
        tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=bg)
    return iid


def _notify(conn, iid, title, at):
    conn.execute("INSERT INTO notification(at, kind, title, issue_id) VALUES (?, 'other', ?, ?)", (at, title, iid))
    conn.commit()


def _s(repo, see=0, see_at=None, chat_at=None):
    return {"repo": repo, "see": see, "see_at": see_at, "chat_at": chat_at}


def test_choose_order():
    a, b, wd = _s("aa", 1, 10), _s("bb", 2, 20), _s("watchdog")
    assert sbd.choose([a, wd, b]) is b                                   # ① 볼 것이 가장 늦게 생긴 조수
    plain = [_s("aa", chat_at=5), _s("bb"), _s("watchdog", chat_at=1)]
    assert sbd.choose(plain, view="bb") is plain[1]                      # ② 보는 저장소의 조수
    assert sbd.choose(plain) is plain[2]                                 # ③ 「전체」면 관제소 조수
    no_home = [_s("aa", chat_at=5), _s("bb", chat_at=9), _s("none")]
    assert sbd.choose(no_home) is no_home[1]                             # ④ 최근 사람 글
    quiet = [_s("aa"), _s("bb")]
    assert sbd.choose(quiet) is quiet[0]                                 # ⑤ 첫 조수
    assert sbd.choose([]) is None


def test_board_lists_each_secretary(conn, monkeypatch):
    monkeypatch.setattr(repos, "names", lambda conn: {"edge": "EdgeSquare", "watchdog": "관제소"})
    ed = _sec_at(conn, "edge")
    wd = _sec_at(conn, "watchdog")
    b = sbd.board(conn, None, [], 0)
    assert list(b) == ["at", "name", "sec", "temps", "see", "full", "busy", "secs", "repos"]
    assert len(b["secs"]) == 2 and b["sec"]["repo"] == "watchdog" and b["sec"]["id"] == wd
    assert list(b["secs"][0]) == ["id", "repo", "label", "word", "since", "tail", "url", "see", "see_at", "chat_at",
                                  "temps_n", "last", "kids"]
    assert {s["repo"]: s["label"] for s in b["secs"]} == {"edge": "EdgeSquare", "watchdog": "관제소"}
    assert b["repos"] == [{"key": "edge", "name": "EdgeSquare", "sec": ed}, {"key": "watchdog", "name": "관제소", "sec": wd}]
    none = _sec_at(conn, repos.NO_REPO)
    assert sbd.board(conn, None, [], 0)["repos"][-1] == {"key": repos.NO_REPO, "name": repos.NO_REPO_NAME, "sec": none}


def test_see_counts_reply_after_seen(conn):
    sec = _sec_at(conn, "watchdog")
    me = 1
    tracker.seen_mark(conn, sec, me, "2026-01-01T00:00:00")
    _notify(conn, sec, "#%d 타워 디스크는 62%%다\n자세히" % sec, "2026-01-01T00:05:00")
    s = sbd.board(conn, me, [], 0)["secs"][0]
    assert s["see"] == 1 and s["last"] == "#%d 타워 디스크는 62%%다" % sec
    assert s["see_at"] == time.mktime(time.strptime("2026-01-01T00:05:00", "%Y-%m-%dT%H:%M:%S"))
    assert sbd.board(conn, me, [], 0)["see"] == 1
    tracker.seen_mark(conn, sec, me, "2026-01-01T00:10:00")             # 창을 다시 열었다 — 답 알림만 와도 적힌다
    s = sbd.board(conn, me, [], 0)["secs"][0]
    assert (s["see"], s["last"], s["see_at"]) == (0, "", None)


def test_temps_follow_chosen_secretary(conn):
    ed = _sec_at(conn, "edge")
    _sec_at(conn, "watchdog")
    _temp(conn, ed)
    b = sbd.board(conn, None, [], 0)
    assert b["sec"]["repo"] == "watchdog" and b["temps"] == []
    assert {s["repo"]: s["temps_n"] for s in b["secs"]} == {"edge": 1, "watchdog": 0}
    # 창이 고른 조수가 판의 `sec` 와 달라도 그 임시 조수로 갈 수 있게 줄마다 자식 링크를 싣는다(이슈 #20243 작업 8)
    kids = {s["repo"]: s["kids"] for s in b["secs"]}
    assert kids["watchdog"] == [] and [list(k) for k in kids["edge"]] == [["id", "ask", "url"]]
    assert kids["edge"][0]["url"] == f"/secretary/{kids['edge'][0]['id']}"


def test_full_counts_all_temps(conn):
    ed = _sec_at(conn, "edge")
    wd = _sec_at(conn, "watchdog")
    _temp(conn, ed, "하나")
    _temp(conn, ed, "둘")
    mine = _temp(conn, wd, "셋")
    b = sbd.board(conn, None, [], 0)
    assert b["full"] is True and [t["id"] for t in b["temps"]] == [mine]


def test_dest_repo_query(conn):
    assert sbd.dest(conn, repo="edge") == ("go", "/secretary/start?repo=edge")
    ed = _sec_at(conn, "edge")
    assert sbd.dest(conn, repo="edge") == ("go", f"/secretary/{ed}")
    wd = _sec_at(conn, "watchdog")
    assert sbd.dest(conn) == ("go", f"/secretary/{wd}")                  # 「전체」면 관제소 조수
    _temp(conn, ed)
    assert sbd.dest(conn) == ("go", f"/secretary/{wd}")                  # 다른 조수의 임시 조수는 고르기를 부르지 않는다
    assert sbd.dest(conn, repo="edge") == ("go", f"/secretary/{ed}")


def test_home_row_without_board(conn):
    assert sbd.home_row(conn, secretary.open_all(conn)) is None
    ed = _sec_at(conn, "edge")
    assert sbd.home_row(conn, secretary.open_all(conn))["id"] == ed
    wd = _sec_at(conn, "watchdog")
    assert sbd.home_row(conn, secretary.open_all(conn))["id"] == wd
    assert sbd.home_row(conn, secretary.open_all(conn), view="edge")["id"] == ed


def test_pick_rows_one_per_secretary(conn, monkeypatch):
    monkeypatch.setattr(repos, "names", lambda conn: {"edge": "EdgeSquare", "watchdog": "관제소"})
    ed = _sec_at(conn, "edge")
    wd = _sec_at(conn, "watchdog")
    child = _temp(conn, wd)
    html = sbd.render_pick("tok", sbd.board(conn, None, [], 0))
    rows = re.findall(r'<a class="sec-row" href="([^"]+)"[^>]*>.*?<b>([^<]*)</b>', html)
    assert rows == [(f"/secretary/{ed}", "EdgeSquare 조수"), (f"/secretary/{wd}", "관제소 조수"),
                    (f"/secretary/{child}", "타워 디스크 봐 줘")]


def test_dest_with_board_follows_the_button(conn):
    """판을 주면 `dest` 는 단추와 같은 조수다 — 볼 것(답 알림)이 있는 edge 조수가 관제소 조수를 이긴다."""
    me = 1
    ed = _sec_at(conn, "edge")
    wd = _sec_at(conn, "watchdog")
    for iid in (ed, wd):
        tracker.seen_mark(conn, iid, me, "2026-01-01T00:00:00")
    assert sbd.dest(conn, board=sbd.board(conn, me, [], 0)) == ("go", f"/secretary/{wd}")
    _notify(conn, ed, f"#{ed} 답", "2026-01-01T00:05:00")
    b = sbd.board(conn, me, [], 0)
    assert b["sec"]["id"] == ed and sbd.dest(conn, board=b) == ("go", f"/secretary/{ed}")
    assert sbd.dest(conn) == ("go", f"/secretary/{wd}")                  # 판 없이는 종전대로(볼 것 안 셈)
    _temp(conn, ed)
    assert sbd.dest(conn, board=sbd.board(conn, me, [], 0)) == ("pick", None)    # 고른 조수의 임시 조수 → 고르기


def test_secretary_entry_follows_reply(conn, live):
    """`GET /secretary` 는 단추와 같은 조수로 간다 — 본 때 뒤에 답 알림이 온 edge 조수, 없으면 관제소 조수."""
    me = next_action.reader(conn)
    ed = _sec_at(conn, "edge")
    wd = _sec_at(conn, "watchdog")
    for iid in (ed, wd):
        tracker.seen_mark(conn, iid, me, "2026-01-01T00:00:00")
    assert live.get_raw("/secretary")[:2] == (302, f"/secretary/{wd}")
    _notify(conn, ed, f"#{ed} 답", "2026-01-01T00:05:00")
    assert live.get_raw("/secretary")[:2] == (302, f"/secretary/{ed}")
    state = json.loads(live.request("GET", "/secretary/state")[2])
    assert state["sec"]["id"] == ed                                      # 단추가 읽는 판과 같다


def test_secretary_entry_carries_voice_to_the_talk_only(conn, live):
    """바로가기 `?voice=1`(이슈 #20347)은 조수 대화로 갈 때만 이어지고, `1` 이 아닌 값은 버린다."""
    assert live.get_raw("/secretary?voice=1")[:2] == (302, secretary.PAGE_PATH)        # 시작 화면에는 녹음할 대화가 없다
    assert live.get_raw("/secretary?repo=edge&voice=1")[:2] == (302, "/secretary/start?repo=edge")
    ed = _sec_at(conn, "edge")
    assert live.get_raw("/secretary?voice=1")[:2] == (302, f"/secretary/{ed}?voice=1")
    assert live.get_raw("/secretary?repo=edge&voice=1")[:2] == (302, f"/secretary/{ed}?voice=1")
    for other in ("0", "true", "11"):
        assert live.get_raw(f"/secretary?voice={other}")[:2] == (302, f"/secretary/{ed}")
    child = _temp(conn, ed)
    code, body = live.request("GET", "/secretary?voice=1")[::2]
    assert code == 200 and f'href="/secretary/{child}?voice=1"'.encode() in (body if isinstance(body, bytes) else body.encode())


def test_secretary_entry_repo_query_route(conn, live):
    assert live.get_raw("/secretary?repo=edge")[:2] == (302, "/secretary/start?repo=edge")
    ed = _sec_at(conn, "edge")
    assert live.get_raw("/secretary?repo=edge")[:2] == (302, f"/secretary/{ed}")


def test_tail_skips_drop_messages_and_the_swap_line(conn):
    sec = _sec(conn)
    since = time.time() - 5
    tracker.add_session_chat(conn, sec, SID, "c0000000a", "socket", "「앞 글」 대신 이 글을 따른다.\n\n고친 글", [])
    tracker.add_session_chat(conn, sec, SID, "c0000000b", "socket", "「고친 글」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다.", [],
                             via="drop")
    assert sbd._tail(conn, sec, since) == "고친 글"


def test_picker_order_is_the_scope_picker_order(conn, monkeypatch):
    """조수 고르개의 줄 번호는 보는 저장소 고르개(`g r`)의 번호와 같다(이슈 #20799) — 두 목록이 다른 길(`repos.names`,
    `config.MERGE_REPOS`)에서 오지만 차례가 같아야 외울 번호가 하나다."""
    import config
    for k in ("zeta", "alpha", "mid"):                    # 글자 차례가 아니라 등록 차례다
        repos.add(conn, k, github=f"x/{k}", base="main", label=k.upper())
    monkeypatch.setattr(config, "_registry_rows", lambda: repos.pairs(conn))
    monkeypatch.setattr(repos, "spec_of", lambda row, er, over: ({"label": row["label"]}, None))
    scope_keys = list(config.repos())
    assert [k for k in scope_keys if k in ("zeta", "alpha", "mid")] == ["zeta", "alpha", "mid"]
    assert [r["key"] for r in sbd.board(conn, None, [], 0)["repos"]] == scope_keys
