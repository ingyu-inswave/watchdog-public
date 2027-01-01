"""내 말풍선 그리기(이슈 #20705) — 상태 한 줄, 그림 하나, 점 셋. 무엇을 그릴지는 `sentact.look`(`test_sentact_state.py`)이 가르고 여기는
그 값이 흐름에 어떻게 서나, 언제 다시 그려지나, 무엇을 더 읽나를 잰다."""
import re

import pytest

import chathold
import icon_scan
import screensend
import sentact
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import talk_data as tk
import talkflow
import talkmine
import talkview
import tracker
import transcript
import transcript_data as td
from test_sentact_acts import _promote
from test_sentact_state import DEST, DUE, MID, MOVED, NOW, TABLE, _lad, _row

NAMES = {"undo": "보내기 취소", "stop": "이 글 멈춤", "more": "더 보기 — 이 글"}
ICONS = {"undo": '<span class="msr" aria-hidden="true">undo</span>', "stop": '<span class="msr msr--fill" aria-hidden="true">stop</span>',
         "more": '<span class="msr" aria-hidden="true">more_horiz</span>'}
ACTS = sessionchat.Acts(can_stop=True, can_kill=True)
MARK = "[관제소 이슈 #{} 대화 {} · 사용자가 보냄 · 지금]\n{}"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _draw(c, lad, acts=ACTS, **kw):
    """흐름이 그리는 길(`LogCtx.mine`) 그대로 — 줄 HTML, 안 그리면 ''."""
    c = {"fids": "", "child_id": None, "reason": "", **c}
    ctx = sessionchat.LogCtx(iid=7, chats=[c], lads={c["mid"]: lad}, files={}, alive=True, keys=sessionchat._Keys(), acts=acts, card=True, **kw)
    return "".join(ln.html for ln in ctx.mine(c))


def _hash(html):
    return re.search(r'data-h="([0-9a-f]+)"', html)[1]


def _bubble(html, mid=MID):
    """조각에서 그 글의 줄만."""
    i = html.index(f'data-k="m:{mid}"')
    j = html.find('data-k="', i + 10)
    return html[html.rindex("<", 0, i):j if j > 0 else len(html)]


def _parts(html):
    """→ (상태 줄, 그림, 메뉴 차례, 흐린 줄). 줄도 그림도 하나가 아니면 진다."""
    line = re.findall(r'<div class="sa-line[^"]*">(.*?)</div>', html)
    one = re.findall(r'<button type="button" class="sa-one" data-sa="(\w+)" aria-label="([^"]+)" title="([^"]+)"[^>]*>(.*?)</button>', html)
    assert (len(line), len(one), html.count('role="menu"')) == (1, 1, 1), html
    key, name, title, icon = one[0]
    assert (name, title, icon) == (NAMES[key], NAMES[key], ICONS[key]) and f'data-look="{key}"' in html
    foot = re.search(r'<p class="sa-foot">([^<]*)</p>', html)
    return re.sub(r"<[^>]+>", "", line[0]), key, re.findall(r'role="menuitem" data-sa="(\w+)"', html), foot[1] if foot else ""


def _opened(html, tail):
    """화면이 점 셋을 열었을 때의 줄 — 말풍선의 줄에, `data-notail` 이 없으면 조각 뿌리 `data-sa-tail` 의 줄을 끝에 붙인다."""
    rows = re.findall(r'role="menuitem" data-sa="(\w+)"', html)
    return rows + ([tail] if tail and not re.search(r'<div class="sa-menu"[^>]* data-notail', html) else [])


def _tail(html):
    """조각 뿌리의 `data-sa-tail`."""
    return re.match(r'<div class="sc-frag"[^>]*? data-sa-tail="(\w*)"', html)[1]


def _hashes(html):
    """내 말풍선의 {열쇠: 지문}."""
    return dict(re.findall(r'<div class="ln mine" data-k="([^"]+)" data-h="(\w+)"', html))


# ── 상태 표 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("args,line,icon,menu", [p for p in TABLE if p.id not in ("올리는 중", "안 닿음", "인계 중")])
def test_every_row_of_the_table(args, line, icon, menu, monkeypatch):
    """상태 표의 행이 흐름에 그대로 선다 — 남은 초는 숫자 대신 빈 칸이다(올리는 중과 안 닿음은 화면이 그린다, 인계 중은 아래)."""
    chat, lad = args.get("chat") or _row(), {**_lad(), **(_lad() if args.get("lad") is None else args["lad"])}
    if args.get("did"):
        monkeypatch.setattr(sentact, "did", lambda _t, _m: args["did"])
    acts = ACTS._replace(**{k: args[k] for k in ("busy", "stopping", "can_stop", "can_kill") if k in args},
                         moved={chat["id"]: {**args["moved"], "to": 9}} if args.get("moved") else None)
    kw = {"now": 0}
    ctx_turn = {"entries": [], "hook_stop": None} if lad.get("stopped") else None
    c = {"fids": "", "child_id": None, "reason": "", **chat}
    ctx = sessionchat.LogCtx(iid=7, chats=[c], lads={c["mid"]: lad}, files={}, alive=True, keys=sessionchat._Keys(), acts=acts, card=True, **kw)
    html = ctx.mine(c, tn=ctx_turn)[0].html
    got = _parts(html)
    tail = sentact.tail(acts.stopping, acts.can_stop, acts.busy)
    assert got[:2] == (re.sub(r"^\d+(?=초 뒤)", "", line), icon) and _opened(html, tail) == menu
    assert not tail or tail not in got[2]                    # 세션의 끝줄은 말풍선에 안 든다 — 뿌리에 한 번이다
    assert ("data-due=" in html) == ("초 뒤" in line)
    assert html.startswith('<div class="ln mine" data-k="m:') and f'data-mid="{MID}"' in html


def test_parked_message_waits_for_the_next_round():
    rows = [_row(state="held", via="relay", sid="", fids="")]
    keys = sessionchat._Keys()
    one, = talkview.parked_lines(7, rows, {"st": "stopping", "n_new": 8}, keys=keys)
    assert _parts(one) == ("8회차가 뜨면 보냄", "undo", ["again", "move"], "세션은 아직 이 글을 모른다")
    assert f'data-k="m:{MID}"' in one and "tk-park" not in one
    nxt, = talkview.parked_lines(7, rows, None, keys=sessionchat._Keys())
    assert _parts(nxt)[0] == "다음 회차가 뜨면 보냄"


def test_one_line_one_icon():
    """어느 상태든 상태 줄 하나, 그림 하나 — 옛 사다리와 말풍선 안 단추는 없다."""
    for p in TABLE:
        args = p.values[0]
        if p.id in ("올리는 중", "안 닿음", "인계 중"):
            continue
        html = _draw(args.get("chat") or _row(), {**_lad(), **(args.get("lad") or {})}, now=0,
                     acts=ACTS._replace(moved={1: {"name": DEST, "st": "sent", "due": None, "to": 9}}))
        _parts(html)
        assert 'class="lad' not in html and "gloss" not in html and "data-act=" not in html


def test_menu_is_out_of_the_tab_order_until_opened():
    """닫힌 메뉴는 `hidden` 이라 Tab 이 안 닿는다. 메뉴 단추만 여는 단추라고 말한다."""
    more, stop = _draw(_row(), _lad("ans")), _draw(_row(), _lad("read"))
    assert '<div class="sa-menu" role="menu" aria-label="더 보기 — 이 글" hidden>' in more
    assert 'aria-haspopup="menu" aria-expanded="false"' in more and "aria-haspopup" not in stop
    assert "#sessionchat.talk .sa-menu[hidden]{display:none}" in open("web/talk.css", encoding="utf-8").read()


def test_open_goes_to_where_the_message_went():
    moved = _draw(MOVED, _lad("recv"), acts=ACTS._replace(moved={1: {"name": DEST, "st": "sent", "due": None, "to": 9}}))
    assert '<button type="button" role="menuitem" data-sa="open" data-href="/issues/9/talk">열기</button>' in moved
    given = _draw(_row(state="given", child_id=42), _lad("given"))
    assert 'data-sa="open" data-href="/secretary/42"' in given and _parts(given)[0] == "임시 조수에게 줌"


def test_screen_message_only_moves():
    html = _draw(_row(text=screensend.HEAD + "\n주소"), _lad("ans"))
    assert _parts(html)[2] == ["move"]


def test_rewritten_message_shows_the_swap_line_above_the_text():
    html = _draw(_row(text="「앞 글」 대신 이 글을 따른다.\n\n고친 글"), _lad("read"))
    assert '<div class="sa-swap">「앞 글」 대신 이 글을 따른다.</div><div class="txt">고친 글</div>' in html


def test_resent_message_says_so_in_the_menu():
    got = _parts(_draw(_row(state="failed"), _lad("lost", why="소켓 실패", resent=True)))
    assert got[2] == ["again", "move"] and got[3] == "아래에 다시 보냈다"


# ── 안 그리는 것, 그대로 둔 것 ────────────────────────────────────────────────

def test_cancelled_not_drawn():
    assert _draw(_row(state="withdrawn"), _lad("drop")) == ""
    moved = _draw(_row(state="withdrawn", fate="move"), _lad("drop"), acts=ACTS._replace(moved={1: {"name": DEST, "st": "sent", "due": None, "to": 9}}))
    assert _parts(moved)[:2] == (f"「{DEST}」로 옮겼다", "more")


def test_no_icon_on_answers():
    """카드 답, 떴는지 모르는 임시 조수 글, 첫 글, 결정 답에는 그림이 없다."""
    card = _draw(_row(text="질문 카드 「고를 것」에 대한 사용자 답:\n- 가"), _lad("read", recv=None, first=None))
    unsure = _draw(_row(state="unsure", child_id=5), _lad("sent", ctx="unsure", child=5, recv=None, first=None))
    first = sessionchat._mine_html(7, _row(mid=""), None, {}, key="m:first", card=True)
    dec = talkview.dec_mine_html(7, {"id": 1, "issue_id": 7, "seq": 1, "title": "t", "answer": "글", "answer_opt": None, "options": "", "body": "", "kind": "", "answered_at": ""}, "글", key="m:dec-1")
    for html in (card, unsure, first, dec):
        assert "sa-one" not in html and "sa-menu" not in html and "data-look" not in html
    assert 'class="lad"' in card and "세션이 읽었다" in card
    assert 'data-act="pass"' in unsure


@pytest.mark.parametrize("kw", [dict(via="drop"), dict(via="relay", reason="drop")])
def test_drop_message_is_one_dim_line(kw):
    text = "「앞 글」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다."
    html = _draw(_row(text=text, **kw), _lad("recv"))
    assert 'class="ln sa-drop"' in html and text in html and "sa-one" not in html and "ln mine" not in html
    park, = talkview.parked_lines(7, [_row(text=text, state="held", sid="", via="relay", reason="drop")], None, keys=sessionchat._Keys())
    assert 'class="ln sa-drop"' in park and "sa-one" not in park
    assert "전달 안 됨" in _draw(_row(text=text, **{**kw, "state": "failed"}), _lad("lost"))


# ── 지문과 도장 ───────────────────────────────────────────────────────────────

def test_fingerprint_ignores_seconds():
    """남은 초는 지문에도 글에도 없다 — 초마다 갈리면 1초마다 말풍선이 갈아 끼워진다. 때가 바뀌면 갈린다."""
    row, lad = _row(state="hold", due=DUE), _lad("sent")
    a, b = _draw(row, lad, now=NOW / 1000), _draw(row, lad, now=NOW / 1000 + 2)
    assert a == b and '<span class="sa-n" aria-hidden="true"></span>초 뒤 보냄' in a
    assert f'data-due="{chathold.due_ms(row)}"' in a
    assert _hash(_draw({**row, "due": DUE[:-1] + "9"}, lad)) != _hash(a)


def test_overdue_temp_message_is_being_launched():
    row, lad = _row(state="temp", due=DUE), _lad("sent", ctx="temp")
    assert _parts(_draw(row, lad, now=NOW / 1000))[:2] == ("초 뒤 임시 조수에게", "undo")
    assert _parts(_draw(row, lad, now=NOW / 1000 + 60))[:2] == ("임시 조수를 띄우는 중", "more")


def _flow(conn, iid, status="idle", *, sid=sd.SID, bg=sd.BG, now=None, memo=None, stamp_in="", compact=False, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(talkview.ui, "secwin_on", lambda: compact)
    return talkview.render_flow(conn, iid, sid=sid, token="t", agents={}, registry=[sd.reg(sid=sid, bg=bg, status=status)],
                                now=now, memo=memo, stamp_in=stamp_in)


def _stamp(html):
    return re.search(r'data-stamp="([^"]+)"', html)[1]


@pytest.fixture
def talk(conn, tmp_path, monkeypatch):
    """세션 하나가 붙은 이슈와 끝난 턴 하나."""
    monkeypatch.setattr(sessionctl, "stoppable", lambda _c, _s: True)
    iid = sd.issue_with_session(conn)
    path = sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p0", ts=tk.z(0)), td.turn_end(ts=tk.z(1))])
    return iid, path


def _send(conn, iid, mid=MID, text="다음은 뭐하지?", at=60, **kw):
    cid = tracker.add_session_chat(conn, iid, sd.SID, mid, "socket", text, [], **kw)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?", (tk.loc(at), tk.loc(at), cid))
    conn.commit()
    return cid


def _hold(conn, iid, mid=MID, due="2099-01-01T00:00:05.000", **kw):
    cid = _send(conn, iid, mid, state="hold", **kw)
    conn.execute("UPDATE issue_session_chat SET due=? WHERE id=?", (due, cid))
    conn.commit()
    return cid


def test_hold_to_sent_to_read_is_one_bubble_with_one_key(conn, talk):
    """넘어가는 동안 같은 열쇠의 말풍선이 하나씩만 선다 — 화면이 초점과 열린 메뉴를 지킨다. 세션 기록이 없던 때도 같다."""
    iid, path = talk
    cid = _hold(conn, iid)
    seen = []
    for step in ("hold", "sent", "read"):
        if step == "sent":
            conn.execute("UPDATE issue_session_chat SET state='sent', due='' WHERE id=?", (cid,))
            conn.commit()
        if step == "read":
            with open(path, "a", encoding="utf-8") as f:
                f.write(td.lines([td.peer_turn(MARK.format(iid, MID, "다음은 뭐하지?"), "p1", 1, tk.z(61))]))
        code, html = _flow(conn, iid, "busy" if step == "read" else "idle")
        log = html[html.index('class="sc-log"'):html.index('class="tk-pairx"')]               # 앞의 바닥 조각에는 끄기 확인 칸이 읽는 자료로 글이 한 번 더 있다
        assert code == 200 and log.count("다음은 뭐하지?") == 1 and html.count(f'data-k="m:{MID}"') == 1
        assert f'data-k="m:{MID}~2"' not in html
        seen.append(_parts(_bubble(html))[:2])
    assert seen == [("초 뒤 보냄", "undo"), ("받음", "stop"), ("읽음", "stop")]


@pytest.mark.parametrize("compact", [False, True])
def test_hold_row_stands_in_both_modes_and_does_not_restamp_each_second(conn, talk, monkeypatch, compact):
    iid, _path = talk
    _hold(conn, iid)
    _c, a = _flow(conn, iid, now=1000.0, compact=compact, monkeypatch=monkeypatch)
    assert _parts(_bubble(a))[1] == "undo"
    code, _h = _flow(conn, iid, now=1001.0, compact=compact, stamp_in=_stamp(a))
    assert code == 304


def test_hold_row_stands_even_when_its_thread_is_not_drawn(conn, tmp_path, monkeypatch):
    """기록이 아직 없는 세션 — 취소할 길이 이 말풍선뿐이라 빠지면 안 된다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    iid = sd.issue_with_session(conn)
    _hold(conn, iid)
    _c, html = _flow(conn, iid)
    assert html.count(f'data-k="m:{MID}"') == 1 and _parts(_bubble(html))[:2] == ("초 뒤 보냄", "undo")


@pytest.mark.parametrize("compact", [False, True])
def test_stamp_follows_everything_the_bubble_says(conn, talk, monkeypatch, compact):
    """들고 있는 글, 넘김, 관계, 받는 쪽 상태, 멈춤 표식, 세션의 일이 바뀔 때마다 도장이 갈리고, 안 바뀌면 그대로다."""
    iid, _path = talk
    there = tracker.create(conn, "받는 이슈", size="S")
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:00:00")      # 같은 초 — `updated` 로는 안 갈린다
    marks = {"stop": None}
    monkeypatch.setattr(sessionctl, "marker", lambda _s: marks["stop"])
    monkeypatch.setattr(sessionctl, "stamp", lambda _s: marks["stop"])
    monkeypatch.setattr(talkview.ui, "secwin_on", lambda: compact)
    prev, status = [], "idle"

    def step(name):
        _c, h = _flow(conn, iid, status)
        s = _stamp(h)
        assert s not in prev, name
        assert _flow(conn, iid, status, stamp_in=s)[0] == 304, name
        prev.append(s)
        return h
    step("처음")
    cid = _hold(conn, iid)
    step("들고 있는 글이 섰다")
    tracker.set_session_chat_state(conn, cid, "sent", due="")
    step("넘겼다")
    dest = tracker.add_session_chat(conn, there, "", "c0000de57", "socket", "글", [], state="hold")
    conn.execute("UPDATE issue_session_chat SET due='2099-01-01T00:00:05' WHERE id=?", (dest,))
    tracker.set_session_chat_fate(conn, cid, "move", dest)
    assert "받는 이슈" in step("옮기는 중")
    conn.execute("UPDATE issue SET title='새 이름' WHERE id=?", (there,))
    conn.commit()
    assert "새 이름" in step("받는 대화의 이름이 바뀌었다")
    tracker.set_session_chat_state(conn, dest, "sent")
    assert "로 옮겼다" in step("받는 쪽이 넘어갔다")
    tracker.set_session_chat_state(conn, dest, "failed", reason="x")
    assert "에 전달 안 됨" in step("받는 쪽이 못 갔다")
    status = "busy"
    assert _tail(step("일하는 중")) == "all"
    marks["stop"] = {"id": 1, "mtime_ns": 5}
    assert _tail(step("멈춤을 걸었다")) == "unstop"
    marks["stop"] = None
    status = "idle"
    second = _hold(conn, iid, "c000000b2")
    step("둘째 글")
    tracker.set_session_chat_state(conn, second, "withdrawn", only_from="hold")
    assert "c000000b2" not in step("취소했다")


# ── 멈춘 글, 세션의 사정 ──────────────────────────────────────────────────────

def test_stopped_turn_says_what_it_did(conn, talk):
    """관제소 멈춤 문이 세운 턴은 턴 끝 줄이 있어 사다리가 「답함」이다 — 말풍선은 「멈췄다」다."""
    iid, path = talk
    cid = _send(conn, iid)
    tracker.set_session_chat_fate(conn, cid, "stop")
    with open(path, "a", encoding="utf-8") as f:
        f.write(td.lines([
            td.peer_turn(MARK.format(iid, MID, "글"), "p1", 1, tk.z(61)), td.tool_use("Edit", "e1", {"file_path": "/a"}, ts=tk.z(62)),
            td.tool_result("e1", ts=tk.z(63)),
            {"type": "attachment", "timestamp": tk.z(64), "attachment": {"type": "hook_stopped_continuation", "message": sessionctl.STOP_HEAD + "c1]"}},
            td.turn_end(ts=tk.z(65))]))
    got = _parts(_bubble(_flow(conn, iid)[1]))
    assert got == ("멈췄다 · 파일 1개 고침", "more", ["again", "move"], "세션은 이 글을 기억한다")


def test_old_answered_has_more_only(conn, talk, monkeypatch):
    """답이 끝난 옛 글은 점 셋만 — 그 글 때문에 기록을 더 읽거나 다른 글을 세지 않는다."""
    iid, path = talk
    rows = []
    for i in range(30):
        mid = f"c{i:08x}"
        _send(conn, iid, mid, f"글 {i}", at=60 + i * 10)
        rows += [td.peer_turn(MARK.format(iid, mid, f"글 {i}"), f"q{i}", 1, tk.z(61 + i * 10)), td.turn_end(ts=tk.z(65 + i * 10))]
    with open(path, "a", encoding="utf-8") as f:
        f.write(td.lines(rows))

    def never(*_a, **_k):
        raise AssertionError("답이 끝난 글에 쓰지 않는다")
    for name in ("reach", "solo", "did"):
        monkeypatch.setattr(sentact, name, never)
    _c, html = _flow(conn, iid)
    assert html.count('data-look="more"') == 30 and "data-look=\"stop\"" not in html
    assert _parts(_bubble(html, "c00000003")) == ("답함 5.0초", "more", ["again", "move"], "읽음 +1.0초 · 답함 +5.0초")


def test_no_query_per_message(conn, talk):
    """글과 옮긴 글이 늘어도 질의 수는 그대로다."""
    iid, _path = talk

    def count():
        seen = []
        conn.set_trace_callback(seen.append)
        _flow(conn, iid)
        conn.set_trace_callback(None)
        return len(seen)

    def add(n):
        for i in range(n):
            mid = f"c{len(mids):07x}a"
            mids.append(mid)
            there = tracker.create(conn, f"받는 이슈 {i}", size="S")
            dest = tracker.add_session_chat(conn, there, "", "d" + mid[1:], "socket", "글", [])
            tracker.set_session_chat_fate(conn, _send(conn, iid, mid), "move", dest)
            _hold(conn, iid, "b" + mid[1:])
    mids = []
    add(2)
    few = count()
    add(12)
    assert count() == few


def test_acts_of_reads_nothing_for_a_dead_session(conn, monkeypatch):
    def never(*_a):
        raise AssertionError("꺼진 세션은 안 본다")
    monkeypatch.setattr(sessionctl, "marker", never)
    monkeypatch.setattr(sessionctl, "stoppable", never)
    assert sessionchat.acts_of(conn, sd.SID, {}, job=False, path="", moved={}) == sessionchat.Acts(moved={})


@pytest.mark.parametrize("status,mark,stopping,busy", [
    ("busy", None, False, True), ("busy", {"id": 1}, True, True), ("idle", {"id": 1}, False, False),      # 끝난 턴의 남은 표식
    ("waiting", None, False, False),                                          # 답을 기다리는 세션에는 모두 멈춤이 안 선다
    ("shell", {"id": 1}, False, False)])
def test_acts_of_a_live_session(conn, monkeypatch, status, mark, stopping, busy):
    monkeypatch.setattr(sessionctl, "marker", lambda _s: mark)
    monkeypatch.setattr(sessionctl, "stoppable", lambda _c, _s: True)
    a = sessionchat.acts_of(conn, sd.SID, sd.reg(status=status), job=False, path="", moved=None)
    assert (a.stopping, a.busy, a.can_stop, a.can_kill) == (stopping, busy, True, True)


def test_waking_message_can_stop_without_a_gate(conn):
    html = _draw(_row(state="waking"), _lad("sent", ctx="waking"), acts=sessionchat.Acts())
    assert _parts(html)[:2] == ("깨우는 중", "stop")


# ── 취소와 끄기 ───────────────────────────────────────────────────────────────

def test_cancelled_message_leaves_no_log_line_and_no_loose_attachment(conn, talk):
    """취소한 글은 말풍선도 `[대화]` 로그 줄도 안 서고, 그 첨부가 「첨부」 줄로 떨어져 나오지도 않는다."""
    iid, _path = talk
    fid = tracker.add_file(conn, iid, "표.pdf", 3)
    cid = tracker.add_session_chat(conn, iid, sd.SID, MID, "socket", "거둔 글", [fid], state="after")
    tk.log(conn, iid, 60, f"[대화] → {sd.SID[:8]}: 거둔 글 ({MID}, socket)")
    assert "거둔 글" in _flow(conn, iid)[1]
    tracker.set_session_chat_state(conn, cid, "withdrawn", only_from="after")
    html = _flow(conn, iid)[1]
    assert "거둔 글" not in html and "표.pdf" not in html


def test_text_withdrawn_by_switching_the_session_off_stays_as_undelivered(conn, talk):
    """세션을 끄면 들고 있던 글도 `withdrawn` 이다 — 사람이 취소한 것이 아니니 글이 말없이 사라지지 않고 「전달 안 됨」으로 남는다."""
    iid, _path = talk
    cid = _hold(conn, iid, text="끄기 전에 쓴 글")
    code, _obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=[], held=tracker.hold_chats(conn, iid),
                                 stop_session=lambda _bg: (True, ""))
    assert code == 200 and tracker.session_chat_row(conn, iid, cid)["state"] == "withdrawn"
    html = _bubble(_flow(conn, iid)[1])
    assert "끄기 전에 쓴 글" in html
    assert _parts(html) == ("전달 안 됨 · 세션이 꺼졌다", "more", ["again", "move", "resend"], "세션은 아직 이 글을 모른다")


def test_messages_without_a_log_keep_their_name_in_a_secretary_talk():
    """조수 대화는 로그 없는 글을 「이슈 기록에 남긴 글」로 부른다 — 띄우기를 기다리는 글과 글 칸에서 바로 옮긴 글은 대화에 쓴 글이다."""
    base = {"mode": "socket", "text": "글", "fids": "", "created": tk.loc(0), "reason": ""}
    chats = [{**base, "mid": "a", "state": "temp"}, {**base, "mid": "b", "state": "withdrawn", "fate": "move"},
             {**base, "mid": "c", "state": "sent", "via": "drop"}, {**base, "mid": "d", "state": "sent"}]
    assert set(talkflow._field_forward({"field": True, "chats": chats})["who"]) == {"d"}


def test_search_does_not_find_a_cancelled_message(conn, talk):
    import talkfind
    iid, _path = talk
    cid = _send(conn, iid, text="찾을낱말 글")
    assert talkfind.find(conn, iid, "찾을낱말")["total"] == 1
    tracker.set_session_chat_state(conn, cid, "withdrawn")
    assert talkfind.find(conn, iid, "찾을낱말")["total"] == 0


# ── 아이콘 ────────────────────────────────────────────────────────────────────

def test_font_has_the_icons():
    have = {x.strip() for x in open(icon_scan.MANIFEST, encoding="utf-8") if not x.startswith("#")}
    assert {"undo", "stop", "more_horiz", sessionchat.MOVE_ICON} <= have & set(icon_scan.scan_sources())
    assert sessionchat.MOVE_ICON == "move_item"


def test_stop_buttons_use_the_stop_icon():
    """`pause` 는 보기만 멈추는 그림이다 — 세션을 멈추는 자리는 `stop` 이다."""
    import chatsched_view
    import datetime
    assert ">stop</span>모두 멈춤</button>" in sessionchat.BTN_STOP
    assert ">pause<" not in sessionchat.BTN_STOP + chatsched_view.menu_html("dock", now=datetime.datetime(2026, 12, 24), mode="busy")


def _fragment(conn, iid, status="idle"):
    return sessionchat.render_fragment(conn, iid, sd.SID, token="t", agents={}, registry=[sd.reg(status=status)])[1]


@pytest.mark.parametrize("draw", [_fragment, lambda c, i, status="idle": _flow(c, i, status)[1],
                                  lambda c, i, status="idle": _flow(c, i, status, compact=True)[1]], ids=["옛 조각", "흐름", "창 모드"])
def test_the_session_tail_is_said_once_and_no_bubble_is_replaced(conn, talk, monkeypatch, draw, request):
    """쉬다가 일을 시작해도 말풍선은 하나도 안 갈린다 — 「모두 멈춤」은 조각 뿌리에 한 번 선다."""
    monkeypatch.setattr(talkview.ui, "secwin_on", lambda: "창" in request.node.callspec.id)
    iid, path = talk
    with open(path, "a", encoding="utf-8") as f:
        f.write(td.lines([td.peer_turn(MARK.format(iid, "c000000e1", "옛 글"), "p1", 1, tk.z(10)), td.turn_end(ts=tk.z(20)),
                          td.peer_turn(MARK.format(iid, MID, "다음은 뭐하지?"), "p2", 2, tk.z(61))]))
    _send(conn, iid, "c000000e1", "옛 글", at=9)
    _send(conn, iid)
    _send(conn, iid, "c000000a2", "아직 안 읽은 글", at=70)
    _hold(conn, iid, "c000000a3", text="들고 있는 글", at=80)
    idle, busy = draw(conn, iid), draw(conn, iid, status="busy")
    assert len(_hashes(idle)) == 4 and _hashes(idle) == _hashes(busy)
    assert (_tail(idle), _tail(busy)) == ("", "all")
    for mid in (MID, "c000000e1", "c000000a2", "c000000a3"):
        assert _opened(_bubble(busy, mid), _tail(busy))[-1] == "all"
        assert "all" not in _opened(_bubble(idle, mid), _tail(idle))


def test_a_screen_message_never_gets_the_tail():
    html = _draw(_row(text=screensend.HEAD + "\n주소"), _lad("read"), acts=ACTS._replace(busy=True))
    assert _opened(html, "all") == ["move"] and " data-notail" in html


def test_waking_stop_keeps_its_own_row():
    """세션에 멈춤이 안 서 있어도 깨우는 중 멈춤을 건 글의 끝줄은 「멈춤 취소」다 — 「모두 멈춤」이 덧붙지 않는다."""
    html = _draw(_row(state="waking", fate="stop"), _lad("sent", ctx="waking"), acts=ACTS._replace(busy=True))
    assert _opened(html, "all") == ["again", "move", "unstop"]


def test_a_thread_that_is_not_the_roots_keeps_its_own_tail():
    """뿌리의 끝줄은 받는 세션 것이다 — 다른 세션의 말풍선에는 화면이 안 붙이고, 그 세션이 일하면 그 줄을 제가 든다."""
    acts = ACTS._replace(busy=True)
    assert _opened(_draw(_row(), _lad("read"), acts=acts, root_tail=False), "unstop") == ["again", "move", "all"]
    assert _opened(_draw(_row(), _lad("ans"), root_tail=False), "all") == ["again", "move"]


@pytest.mark.parametrize("draw", [_fragment, lambda c, i: _flow(c, i)[1]], ids=["옛 조각", "흐름"])
def test_resent_is_said_only_while_the_copy_stands(conn, talk, draw):
    """다시 보낸 글이 5초 동안 든 때부터 옛 글은 「아래에 다시 보냈다」이고, 그 사본을 취소하면 도로 [다시 보내기]다."""
    iid, _path = talk
    old = _send(conn, iid, "c000000f1", "못 간 글", state="failed", reason="소켓 실패")
    new = _hold(conn, iid, text="못 간 글", at=70, resend_of=old)
    html = draw(conn, iid)
    was = _parts(_bubble(html, "c000000f1"))
    assert "resend" not in was[2] and was[3] == sessionchat.RESENT_FOOT
    assert html.index('data-k="m:c000000f1"') < html.index(f'data-k="m:{MID}"')
    tracker.set_session_chat_state(conn, new, "withdrawn", only_from="hold")
    html = draw(conn, iid)
    was = _parts(_bubble(html, "c000000f1"))
    assert "resend" in was[2] and was[3] != sessionchat.RESENT_FOOT and f'data-k="m:{MID}"' not in html
    assert not tracker.session_chat_resent(conn, iid, old)           # 누르면 정말 다시 보낸다


@pytest.mark.parametrize("copy,resent", [(dict(state="hold"), True), (dict(state="failed"), True), (dict(state="withdrawn"), False),
                                         (dict(state="withdrawn", reason=transcript.WHY_KILLED), True),
                                         (dict(state="withdrawn", fate="move"), True)],
                         ids=["든 글", "못 간 글", "취소한 글", "끄기가 거둔 글", "옮긴 글"])
def test_cancelled_copy_does_not_count_as_resent(copy, resent):
    chats = [_row(state="failed"), _row("c000000b2", 2, resend_of=1, **copy)]
    assert transcript.ladders([], chats, alive=None)[MID]["resent"] is resent


@pytest.mark.parametrize("live", [True, False], ids=["일함", "깨우는 중"])
@pytest.mark.parametrize("written", [True, False], ids=["기록 있음", "기록 아직 없음"])
def test_one_bubble_from_hold_to_read(conn, tmp_path, monkeypatch, written, live):
    """보내기 전 → 넘김 → 깨움 → 읽음 — 어느 때도 말풍선 하나이고 `[대화]` 로그 줄과 겹쳐 서지 않는다. 기록이 아직 없는 대화도 같다."""
    monkeypatch.setattr(sessionctl, "stoppable", lambda _c, _s: True)
    iid = sd.issue_with_session(conn)
    conn.execute("UPDATE issue_session SET created=?", (tracker._now(),))        # 갓 뜬 세션 — 기록이 없어도 보관 지남이 아니다
    conn.commit()
    head = [td.turn_user("일", "p0", ts=tk.z(0)), td.turn_end(ts=tk.z(1))]
    if written:
        path = sd.rows_file(tmp_path, monkeypatch, head)
    else:
        monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    if not live:
        monkeypatch.setattr(sessionwake, "running", lambda _s: True)
    cid = _hold(conn, iid)
    seen = []
    for step in ("hold", "sent", "waking", "read"):
        if step == "sent":
            tracker.set_session_chat_state(conn, cid, "sent", due="")
            tracker.add_log(conn, iid, sessionchat._log_line("8d0eb842", "다음은 뭐하지?", 0, 0, f"{MID}, socket"))
        if step == "waking":
            conn.execute("UPDATE issue_session_chat SET state='waking', mode='resume' WHERE id=?", (cid,))
            conn.commit()
        if step == "read":
            conn.execute("UPDATE issue_session_chat SET state='sent', mode='socket' WHERE id=?", (cid,))
            conn.commit()
            rows = [td.peer_turn(MARK.format(iid, MID, "다음은 뭐하지?"), "p1", 1, tk.z(61))]
            if written:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(td.lines(rows))
            else:
                sd.rows_file(tmp_path, monkeypatch, head + rows)
        _c, html = _flow(conn, iid, "busy" if step == "read" else "idle")
        log = html[html.index('class="sc-log"'):html.index('class="tk-pairx"')]
        assert (log.count("다음은 뭐하지?"), html.count(f'data-k="m:{MID}'), log.count("← 글")) == (1, 1, 0), step
        seen.append(_parts(_bubble(html))[1])
        if step != "hold":                                          # 내 글 목록(보낸 글)이 같은 말풍선을 가리킨다
            item, = talkmine.items(conn, iid, threads=talkflow.threads(conn, iid, agents={}, registry=[sd.reg()]))
            assert item["key"] == f"m:{MID}", step
    assert seen[0] == "undo" and len(seen) == 4


def test_an_expired_thread_keeps_its_log_line(conn, tmp_path, monkeypatch):
    """기록이 지워진 옛 실의 글은 말풍선으로 되살아나지 않는다 — `[대화]` 로그가 이력 줄로 남는다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    iid = sd.issue_with_session(conn)
    conn.execute("UPDATE issue_session SET created=?", ("2026-09-01T00:00:00",))
    conn.commit()
    _send(conn, iid)
    tracker.add_log(conn, iid, sessionchat._log_line("8d0eb842", "다음은 뭐하지?", 0, 0, f"{MID}, socket"))
    _c, html = _flow(conn, iid)
    log = html[html.index('class="sc-log"'):html.index('class="tk-pairx"')]
    assert f'data-k="m:{MID}"' not in html and log.count("← 글") == 1


@pytest.mark.parametrize("created,live,drawn", [("2026-09-01T00:00:00", False, False), (None, False, True), ("2026-09-01T00:00:00", True, True)],
                         ids=["오래된", "갓 뜬", "오래됐지만 산 목록"])
def test_shared_thread_without_a_transcript(conn, tmp_path, monkeypatch, created, live, drawn):
    """다른 이슈와 나눈 세션도 기록이 지워진 지 오래면 글이 말풍선으로 되살아나지 않는다 — `[대화]` 로그 줄이 남는다. 갓 떴거나 아직
    도는 세션이면 기록이 아직 없는 것이라 말풍선이 선다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    iid = sd.issue_with_session(conn)
    sd.issue_with_session(conn)                                     # 같은 bg 가 두 이슈에 붙었다
    conn.execute("UPDATE issue_session SET created=?", (created or tracker._now(),))
    conn.commit()
    mids = ("c000000a1", "c000000a2", "c000000a3")
    for mid, state in zip(mids, ("sent", "failed", "held")):
        _send(conn, iid, mid, state=state)
        tracker.add_log(conn, iid, sessionchat._log_line("8d0eb842", "다음은 뭐하지?", 0, 0, f"{mid}, socket"))
    agents = {sd.BG: {"state": "idle"}} if live else {}
    code, html = talkview.render_flow(conn, iid, sid=sd.SID, session=sd.BG, token="t", agents=agents, registry=[])
    log = html[html.index('class="sc-log"'):html.index('class="tk-pairx"')]
    assert code == 200
    assert ([f'data-k="m:{m}"' in html for m in mids], log.count("← 글")) == (([True] * 3, 0) if drawn else ([False] * 3, 3))


def test_old_panel_stamp_follows_messages_of_the_old_number(conn, tmp_path, monkeypatch):
    """팀으로 올려 번호가 바뀐 대화 — 옛 조각이 옛 번호의 글을 그리니 도장도 그 글을 본다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-24T10:00:00")      # 같은 초 — `updated` 로는 안 갈린다
    old = sd.issue_with_session(conn)
    cid = _send(conn, old)
    new = _promote(conn, old)

    def frag(stamp_in=""):
        return sessionchat.render_fragment(conn, new, sd.SID, token="t", agents={}, registry=[sd.reg()], stamp_in=stamp_in)
    seen = []
    for step in ("처음", "못 갔다", "관계가 섰다"):
        if step == "못 갔다":
            tracker.set_session_chat_state(conn, cid, "failed", reason="x")
        if step == "관계가 섰다":
            tracker.set_session_chat_fate(conn, cid, "swap", cid)
        code, html = frag()
        assert code == 200 and f'data-k="m:{MID}"' in html, step
        assert _stamp(html) not in seen, step
        assert frag(_stamp(html))[0] == 304, step
        seen.append(_stamp(html))

