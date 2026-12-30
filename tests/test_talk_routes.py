"""대화 면 주소·페이지·흐름 조각·탭 상태(이슈 #2245 설계 6.1·6.6, 판단 26) — 라우트를 진짜 소켓으로 지나가며 잰다.

시각은 지금 기준 상대값이다(`talk_data.loc`·`z`, 판정 C10) — 세션 행 `created` 를 `loc(0)` 으로 옮기고 기록 줄은 그 뒤
`z(10)` 이다."""
import errno
import json
import os
import re
import threading
import time
import urllib.parse

import pytest

import bgtasks
import commits
import console
import issue_file
import secretary_ledger
import secretgate
import sessionchat_data as sd
import talk_data as tk
import talkdraft
import talkflow
import talkview
import tracker
import transcript_data as td
from helpers import LiveConsole
from test_sessionchat_routes import _get, _multipart, _post, _post_form


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    # 기다림 갈래는 캐시만 본다 — 두 갈래가 같은 목록을 봐야 agents `state` 가 도장을 흔들지 않는다
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_registry_shown", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)


def _issue(conn):
    """세션 행 하나가 붙은 이슈 — 그 행 `created` 를 `loc(0)` 으로(판정 C10) → 이슈 번호."""
    iid = sd.issue_with_session(conn)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (tk.loc(0), iid))
    conn.commit()
    return iid


def test_paths():
    assert console.parse_issue_path("/issues/5/talk") == (5, "talk")
    assert console.parse_issue_path("/issues/5/talk/flow") == (5, "talk/flow")
    assert console.parse_issue_path("/issues/5/talk/state") == (5, "talk/state")
    # 끝 `/` 는 다른 갈래(`/issues/5/log/`)와 같은 관용으로 받는다(판정 C9)
    assert console.parse_issue_path("/issues/5/talk/") == (5, "talk")
    for bad in ("/issues/5/talk/x", "/issues/5/talk/flow/x", "/issues/5/flow", "/issues/5/state/talk"):
        assert console.parse_issue_path(bad) == (None, "")
    # 새 세션으로 넘어가기(이슈 #20300) — 같은 4조각 예외(GET 만)
    assert console.parse_issue_path("/issues/5/relay-now/preview") == (5, "relay-now/preview")
    assert console.parse_issue_path("/issues/5/relay-now/brief") == (5, "relay-now/brief")
    for bad in ("/issues/5/relay-now/x", "/issues/5/relay-now/preview/x", "/issues/5/relay-now"):
        assert console.parse_issue_path(bad) == (None, "")


def test_page_moves_the_dock_and_flow_get_writes_nothing(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("세션의 답", ts=tk.z(10))])
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "보낸 글", [])
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                         for t in ("issue_session_chat", "issue_log", "issue_file", "search_journal"))
    found = []
    monkeypatch.setattr(commits, "discover", lambda i: (found.append(i), ([], ""))[1])
    with LiveConsole() as c:
        code, page = c.get(f"/issues/{iid}/talk")
        monkeypatch.setattr(commits, "discover", lambda i: (_ for _ in ()).throw(AssertionError("discover")))
        before = snap()
        code2, frag = c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}")
        code3, frag3 = c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}&wait=1")
        code4, st = c.get(f"/issues/{iid}/talk/state")
    assert found == [iid]                                       # 페이지 GET 만 커밋을 찾는다(메모를 채운다)
    assert code == 200 and 'id="sessionchat" class="sc talk"' in page and 'name="sid"' in page
    assert f'<input type="hidden" name="sid" value="{sd.SID}">' in page
    assert 'class="sc-dockwrap"' in page and 'data-flow="/issues/%d/talk/flow"' % iid in page
    # `data-frag` 는 전 화면에 실리는 `ui.FRAG_JS` 가 처음에 `[data-frag]` 를 모두 받아 `replaceWith` 하는 이름이다 — 대화 면
    # 뿌리에 달면 뿌리가 흐름 조각으로 갈려 바닥 칸·흐름 상자가 사라진다(Task 10 고침 2, 브라우저 실측)
    assert not re.search(r"<[a-zA-Z][^<>]*\sdata-frag[\s=>]", page)        # 어느 요소에도(셸 스크립트 글자는 요소가 아니다)
    assert 'class="sc-headslot"' in page and 'class="tk-pend"' in page and '<dialog class="tk-sheet"' in page
    # 칠하기 색(`hl_css`, 판단 56)이 실리고 대화 면 CSS 가 그 뒤에 와서 줄 그릇·바탕을 덮는다(판 2)
    assert -1 < page.find(".hl .k {") < page.find("#sessionchat.talk pre.rows>.dl{")
    assert re.search(r'<nav class="faces"[^>]*>.*aria-current="page".*class="tk-tabslot"', page)
    assert f'href="/issues/{iid}#info"' in page and 'data-act="view-set"' in page and 'data-act="view"' in page
    assert code2 == code3 == 200 and "보낸 글" in frag and "세션의 답" in frag and 'data-wait="1"' in frag
    assert f'data-sid="{sd.SID}"' in frag and 'data-lock=""' in frag and f'data-from="{tk.loc(0)}"' in frag
    assert "세션의 답" in frag3
    assert code4 == 200 and 'class="st ' in st
    assert snap() == before


def test_secwin_flow_get_is_compact(env, tmp_path, monkeypatch):
    """조수 창 모드(이슈 #20243 작업 6) — 흐름 GET 에 `chrome=0&secwin=1` 이 함께 실릴 때만 사람 몫 줄로 좁혀 그린다(`compact`).
    `secwin=1` 만이거나 `chrome=0` 만이면 그대로다. 페이지 GET 은 같은 두 질의로 뿌리에 `data-secwin` 을 단다."""
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.turn_user("일", "p1", ts=tk.z(1)), td.tool_use("Bash", "t1", ts=tk.z(5)),
                                                  td.tool_result("t1", ts=tk.z(6)), td.answer("세션의 답", ts=tk.z(10))])
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    seen, real = [], talkflow.build
    monkeypatch.setattr(talkflow, "build", lambda *a, **kw: (seen.append(kw.get("compact", False)), real(*a, **kw))[1])
    with LiveConsole() as c:
        frags = {q: c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}{q}")
                 for q in ("&chrome=0&secwin=1", "&secwin=1", "&chrome=0", "")}
        win_page = c.get(f"/issues/{iid}/talk?chrome=0&secwin=1")[1]
        panel_page = c.get(f"/issues/{iid}/talk?chrome=0")[1]
    assert seen == [True, False, False, False]
    assert all(code == 200 and "세션의 답" in h for code, h in frags.values())
    assert 'data-k="t:t1"' not in frags["&chrome=0&secwin=1"][1] and 'data-k="t:t1"' in frags[""][1]
    assert re.search(r'<div id="sessionchat"[^>]*\sdata-secwin[\s=>]', win_page)
    assert not re.search(r'<div id="sessionchat"[^>]*\sdata-secwin[\s=>]', panel_page)


def test_window_flow_draws_its_lines_once(env, tmp_path, monkeypatch):
    """창 모드 흐름 GET 은 줄을 한 번만 그린다(7·8 리뷰 M7) — 도장(`flow_stamp`)이 그린 줄과 열쇠 수를 `render_flow` 가 이어 받는다.
    이어 받은 조각이 처음부터 그린 조각과 글자까지 같다."""
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("세션의 답", ts=tk.z(10))])
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    calls, real = [], talkview.render_items
    monkeypatch.setattr(talkview, "render_items", lambda *a, **kw: (calls.append(1), real(*a, **kw))[1])
    with LiveConsole() as c:
        once = c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}&chrome=0&secwin=1")
        n = len(calls)
    assert once[0] == 200 and "세션의 답" in once[1] and n == 1


def test_secretary_entry_redirect_keeps_window_mode(env, monkeypatch):
    """창 안 `/secretary` 입구의 302 는 `chrome=0` 과 `secwin=1` 을 함께 잇는다(이슈 #20243 리뷰 I1) — 창 밖 패널은 `chrome=0` 만."""
    import secretary_board
    monkeypatch.setattr(secretary_board, "dest", lambda conn, **kw: ("go", "/secretary/7"))
    monkeypatch.setattr(console.Handler, "_secretary_board", staticmethod(lambda conn: None))
    with LiveConsole() as c:
        win = c.get_raw("/secretary?chrome=0&secwin=1")
        panel = c.get_raw("/secretary?chrome=0")
        voice = c.get_raw("/secretary?voice=1&chrome=0&secwin=1")
    assert win[0] == 302 and win[1].endswith("/secretary/7?chrome=0&secwin=1")
    assert voice[0] == 302 and voice[1].endswith("/secretary/7?voice=1&chrome=0&secwin=1")
    assert panel[0] == 302 and panel[1].endswith("/secretary/7?chrome=0")


def test_same_stamp_is_304_and_missing_issue_or_foreign_session_is_404(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    with LiveConsole() as c:
        frag = c.get(f"/issues/{iid}/talk/flow")[1]
        st = frag.split('data-stamp="')[1].split('"')[0]
        again = c.get(f"/issues/{iid}/talk/flow?stamp={st}")
        gone = c.get("/issues/99999/talk")
        foreign = c.get(f"/issues/{iid}/talk/flow?session=deadbeef")
        foreign_page = c.get(f"/issues/{iid}/talk?session=deadbeef")
        bad = c.get(f"/issues/{iid}/talk/nope")
    assert f'data-sid="{sd.SID}"' in frag                       # sid 가 비면 기본 받는 세션
    assert again == (304, "")
    assert gone[0] == 404 and foreign[0] == 404 and foreign_page[0] == 404 and bad[0] == 404


def test_session_view_chip_and_page_without_sessions_locks_the_form(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    empty = tracker.create(conn, "세션 없음", size="S")
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    with LiveConsole() as c:
        one = c.get(f"/issues/{iid}/talk?session={sd.BG}")[1]
        none = c.get(f"/issues/{empty}/talk")[1]
    assert f"세션 {sd.BG} 만 보는 중" in one and f'href="/issues/{iid}/talk"' in one and f'data-session="{sd.BG}"' in one
    assert 'data-lock="none"' in none and "보낼 세션이 없다" in none and "세션 띄우기" in none
    assert f'href="/issues/{empty}#launch"' in none and re.search(r"<textarea[^>]*disabled", none)
    assert 'type="submit"' not in none


def test_wait_answers_when_a_history_line_lands(env, tmp_path, monkeypatch):
    import threading
    import time
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    with LiveConsole() as c:
        st = c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}")[1].split('data-stamp="')[1].split('"')[0]
        threading.Timer(0.5, lambda: tracker.add_log(tracker.connect(), iid, "새 기록")).start()
        t0 = time.monotonic()
        code, html = c.get(f"/issues/{iid}/talk/flow?sid={sd.SID}&stamp={st}&wait=1")
    assert code == 200 and "새 기록" in html and 0.4 < time.monotonic() - t0 < 2.0


def test_other_issue_log_does_not_wake_a_talk_face(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = _issue(conn)
    other = tracker.create(conn, "남의 이슈", size="S")
    memo = {}
    stamp = lambda: talkview.flow_stamp(conn, iid, sid=sd.SID, frm="", before="", session="", registry=[],
                                        agents=None, memo=memo)
    a = stamp()
    tracker.add_log(tracker.connect(), other, "남의 로그")      # 다른 연결 — data_version 이 움직인다
    assert stamp() == a
    tracker.add_log(tracker.connect(), iid, "내 로그")
    assert stamp() != a


def test_account_snapshot_alone_moves_the_flow_stamp(tmp_path, monkeypatch):
    """계정 스냅숏·깨우기 상태 파일만 바뀌어도 도장이 옮긴다(이슈 #20290) — 한도 지금 줄의 판정이 그 둘을 읽는다. 한도·로그인
    끊김으로 선 세션이 있을 때만이다(리뷰 m3) — 아니면 5분마다 다시 쓰이는 스냅숏이 모든 대화를 다시 그리게 한다."""
    import config
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = _issue(conn)
    memo = {}
    stamp = lambda: talkview.flow_stamp(conn, iid, sid=sd.SID, frm="", before="", session="", registry=[],  # noqa: E731
                                        agents=None, memo=memo)
    rows = [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("첫 답", ts=tk.z(5))]
    tk.transcript(tmp_path, monkeypatch, sd.SID, rows)
    a = stamp()
    with open(config.ACCT_ROOM_PATH, "w") as f:
        f.write("{}")
    assert stamp() == a                                                   # 한도로 안 선 세션 — 스냅숏이 바뀌어도 그대로
    rows.append(dict(td.answer("You've hit your weekly limit · resets 12am (Asia/Seoul)", ts=tk.z(9)),
                     isApiErrorMessage=True, uuid="lim-1"))
    tk.transcript(tmp_path, monkeypatch, sd.SID, rows)
    a = stamp()
    assert stamp() == a
    with open(config.ACCT_ROOM_PATH, "w") as f:
        f.write("{ }")
    b = stamp()
    assert b != a
    with open(config.LIMIT_WAKE_PATH, "w") as f:
        f.write("{}")
    assert stamp() != b


def test_compact_stamp_ignores_tool_lines(tmp_path, monkeypatch):
    """창 모드 도장(`compact=True`, 리뷰 M2)은 도구 줄만 는 기록에는 안 움직이고(창 조각이 같다) 조수 답이 붙으면 움직인다. 보통 도장은 둘 다에
    움직인다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = _issue(conn)
    rows = [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("첫 답", ts=tk.z(5))]
    tk.transcript(tmp_path, monkeypatch, sd.SID, rows)
    memo, wmemo = {}, {}
    stamp = lambda m, c: talkview.flow_stamp(conn, iid, sid=sd.SID, frm="", before="", session="", registry=[],  # noqa: E731
                                             agents=None, memo=m, compact=c)
    a, wa = stamp(memo, False), stamp(wmemo, True)
    rows += [td.tool_use("Bash", "t1", ts=tk.z(8)), td.tool_result("t1", ts=tk.z(9))]
    tk.transcript(tmp_path, monkeypatch, sd.SID, rows)
    b, wb = stamp(memo, False), stamp(wmemo, True)
    assert b != a and wb == wa
    rows += [td.answer("둘째 답", ts=tk.z(12))]
    tk.transcript(tmp_path, monkeypatch, sd.SID, rows)
    assert stamp(memo, False) != b and stamp(wmemo, True) != wb


def test_history_sql_runs_only_when_data_version_moves(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = _issue(conn)
    memo = {}
    calls = []
    real = talkview._history
    monkeypatch.setattr(talkview, "_history", lambda c, i, m: (calls.append(i), real(c, i, m))[1])
    for _ in range(3):
        talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None, memo=memo)
    assert calls == [iid]
    tracker.add_log(tracker.connect(), iid, "새 줄")
    talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None, memo=memo)
    assert calls == [iid, iid]


def test_missing_transcripts_are_searched_again_only_for_fresh_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = tracker.create(conn, "기록 찾기", size="S")
    old, _ = tk.session(conn, iid, 0, n=1)                                   # 여섯 시간 전 — 다시 안 찾는다
    new, nb = tk.session(conn, iid, 0, n=2)
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?", (tracker._now(), nb))    # 막 뜬 세션
    conn.commit()
    asked = []
    real = talkview.transcript.path_for
    monkeypatch.setattr(talkview.transcript, "path_for", lambda s: (asked.append(s), real(s))[1])
    memo = {}
    stamp = lambda: talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None,
                                        memo=memo)
    for _ in range(3):
        b = stamp()
    assert asked.count(old) == 1 and asked.count(new) == 3
    tk.transcript(tmp_path, monkeypatch, new, [td.answer("첫 줄", ts=tk.z(10))])
    assert stamp() != b and memo["paths"][new]                # 막 생긴 기록이 도장을 옮긴다


def test_default_sid_prefers_lease_new_generation_then_live_then_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    empty = tracker.create(conn, "빈", size="S")
    assert talkview.default_sid(conn, empty, talkflow.threads(conn, empty), registry=[], agents=None) == ("", "none")

    iid = tracker.create(conn, "받는 세션", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 60, n=2)
    s3, b3 = tk.session(conn, iid, 120, n=3)
    for s in (s1, s2):
        tk.transcript(tmp_path, monkeypatch, s, [td.answer("x", ts=tk.z(1))])

    def pick(registry=(), agents=None):
        return talkview.default_sid(conn, iid, talkflow.threads(conn, iid), registry=list(registry), agents=agents)

    # 산 행이 없으면 흐름에 대화가 실리는 가장 새 실(3 은 기록이 없어 보관 지남)
    assert pick() == (s2, "")
    # 등록부에 산 행이 있는 가장 새 실
    assert pick([sd.reg(sid=s1, bg=b1)]) == (s1, "")
    # 등록부를 못 읽으면 agents 의 pid 로 본다
    assert talkview.default_sid(conn, iid, talkflow.threads(conn, iid), registry=None,
                                agents=sd.live(sid=s1, bg=b1)) == (s1, "")
    # 열린 잠금의 new_bg 실이 풀리면 그것이 먼저다(기록이 없어도 — 그때는 보관 지남 잠금)
    tracker.lease_add(conn, iid, "relay", b2, b3)
    assert pick([sd.reg(sid=s1, bg=b1)]) == (s3, "expired")

    # 실이 모두 기록이 없으면 가장 새 실이고 잠근다
    only = tracker.create(conn, "보관 지남", size="S")
    s9, _ = tk.session(conn, only, 0, n=9)
    assert talkview.default_sid(conn, only, talkflow.threads(conn, only), registry=[], agents=None) == (s9, "expired")


def test_tab_state_draws_the_default_session_kind(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    h = talkview.tab_state(conn, iid, registry=[sd.reg(status="busy")], agents=None)
    assert h.startswith('<span class="st ') and 'data-kind="' in h
    empty = tracker.create(conn, "빈", size="S")
    assert talkview.tab_state(conn, empty, registry=[], agents=None) == ""
    old = tracker.create(conn, "보관 지남", size="S")
    tk.session(conn, old, 0, n=7)                                            # 기록이 없다 — 보관 지난 회차
    assert 'data-kind="gone"' in talkview.tab_state(conn, old, registry=[], agents=None)


def test_decision_answer_and_follow_up_issue_move_the_stamp(tmp_path, monkeypatch):
    """행 수·MAX(id) 가 그대로인 바뀜 — 결정 답(상태만 바뀐다)과 후속 이슈(남의 이슈 행)도 도장을 옮긴다."""
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = _issue(conn)
    memo = {}
    stamp = lambda: talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None,
                                        memo=memo)
    did = tracker.add_decision(tracker.connect(), iid, title="무엇을", body="본문", at=tk.loc(40))
    a = stamp()
    w = tracker.connect()
    w.execute("UPDATE issue_decision SET state='answered', answer='가', answered_at=? WHERE id=?", (tk.loc(50), did))
    w.commit()
    b = stamp()
    assert b != a
    tracker.create(tracker.connect(), "후속", size="S", parent_id=iid)
    assert stamp() != b


def test_tool_full_view_is_read_only_and_scoped_to_this_issue(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    big = "\n".join(f"{i}" for i in range(362))
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.tool_use("Bash", tid="toolu_1", inp={"command": "seq 362"}, ts=tk.z(10)),
                                                 td.tool_result("toolu_1", big, ts=tk.z(11)),
                                                 td.tool_use("Bash", tid="a.b", inp={"command": "true"}, ts=tk.z(12)),
                                                 td.tool_result("a.b", "x", ts=tk.z(13))])
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                         for t in ("issue_session_chat", "issue_log", "issue_file", "search_journal"))
    before = snap()
    with LiveConsole() as c:
        dotted = c.get(f"/issues/{iid}/talk/tool?sid={sd.SID}&tid=a.b")      # 기록에 있어도 id 꼴이 어긋나면 404
        ok = c.get(f"/issues/{iid}/talk/tool?sid={sd.SID}&tid=toolu_1")
        miss = c.get(f"/issues/{iid}/talk/tool?sid={sd.SID}&tid=toolu_9")
        bad = c.get(f"/issues/{iid}/talk/tool?sid={sd.SID}&tid=..%2Fx")
        foreign = c.get(f"/issues/{iid}/talk/tool?sid=ffffffff-2222-4333-8444-555555555555&tid=toolu_1")
        gone = c.get(f"/issues/99999/talk/tool?sid={sd.SID}&tid=toolu_1")
    assert ok[0] == 200 and ok[1].count('class="dl ctx"') == 362 and 'class="hl rows all"' in ok[1]
    assert miss[0] == bad[0] == foreign[0] == gone[0] == dotted[0] == 404
    assert snap() == before
    assert console.parse_issue_path("/issues/5/talk/tool") == (5, "talk/tool")


OTHER = "66666666-7777-4888-9999-aaaaaaaaaaaa"


@pytest.fixture
def task(env, tmp_path, monkeypatch):
    """도는 명령 `b1` 이 있는 세션 → `(이슈 번호, 기록 경로, 출력 경로, 등록부 행 목록)`. 목록을 비우면 세션이 꺼진 것이다."""
    conn = tracker.connect()
    iid = _issue(conn)
    conn.close()
    root = tmp_path / "claude-tmp"
    out = root / "-srv-u-repo" / sd.SID / "tasks" / "b1.output"
    out.parent.mkdir(parents=True)
    out.write_text("<b>첫 줄</b>\n")
    monkeypatch.setattr(bgtasks, "TMP_ROOT", str(root))
    path = tk.transcript(tmp_path, monkeypatch, sd.SID, [td.turn_user("일", "p1", ts=tk.z(9)),
                                                         *td.shell("b1", tk.z(10), cmd="python3 bench.py > a.log", out=str(out))])
    reg = [sd.reg(status="shell", started_at=tk.ms(0))]
    monkeypatch.setattr(console, "_registry_or_none", lambda: (reg, ""))
    monkeypatch.setattr(console, "_registry_shown", lambda: (reg, ""))
    return iid, path, out, reg


def test_task_detail_route(task):
    iid, path, out, _reg = task
    conn = tracker.connect()
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                         for t in ("issue_session_chat", "issue_log", "issue_file", "search_journal"))
    before = snap()
    assert console.parse_issue_path("/issues/5/talk/task") == (5, "talk/task")
    with LiveConsole() as c:
        def ask(v=""):
            code, hdrs, body = c.request("GET", f"/issues/{iid}/talk/task?sid={sd.SID}&id=b1&v={v}")
            assert hdrs["cache-control"] == "no-store"
            return code, hdrs.get("content-type", ""), body
        code, ctype, body = ask()
        d = json.loads(body)
        assert code == 200 and ctype.startswith("application/json") and d["cmd"] == "python3 bench.py > a.log" and d["to"] == "a.log"
        assert d["out"]["text"] == "<b>첫 줄</b>" and (d["kind"], d["miss"], d["agent"], d["end"]) == ("shell", False, None, None)
        same = ask(d["v"])
        assert same[0] == 304 and same[2] == ""
        with open(out, "a") as f:
            f.write("둘째 줄\n")
        code, _ctype, body = ask(d["v"])
        e = json.loads(body)
        assert code == 200 and e["out"]["text"] == "<b>첫 줄</b>\n둘째 줄" and ask(e["v"])[0] == 304
        with open(path, "a") as f:
            f.write(td.lines([td.task_note("b1", tk.z(60), "failed", "x failed with exit code 144")]))
        code, _ctype, body = ask(e["v"])
        g = json.loads(body)
        assert code == 200 and g["end"] == {"status": "failed", "code": 144, "at": tk.ms(60)} and g["out"] == e["out"]
    assert snap() == before


def test_task_detail_survives_broken_text_in_the_record(task):
    """기록의 글에 짝 잃은 서로게이트가 있어도 답한다 — UTF-8 로 못 쓰는 글자다."""
    iid, path, _out, _reg = task
    with open(path, "a") as f:
        f.write(td.lines(td.shell("b2", tk.z(20), cmd="XX")).replace("XX", "echo \\ud83d"))
    with LiveConsole() as c:
        code, body = c.get(f"/issues/{iid}/talk/task?sid={sd.SID}&id=b2")
    assert code == 200 and json.loads(body)["cmd"] == "echo \ud83d"


def test_task_detail_is_scoped_to_this_issue_and_process(task, tmp_path, monkeypatch):
    iid, path, out, reg = task
    conn = tracker.connect()
    other = sd.issue_with_session(conn, claude_sid=OTHER, bg="ef567890")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (tk.loc(0), other))
    conn.commit()
    reg.append(sd.reg(sid=OTHER, bg="ef567890", status="shell", started_at=tk.ms(0)))
    with open(path, "a") as f:
        f.write(td.lines(td.shell("b.1", tk.z(20), out=str(out))))                 # 표에 있어도 번호 꼴이 어긋나면 안 연다
    tk.transcript(tmp_path, monkeypatch, OTHER, td.shell("b9", tk.z(10)))
    with LiveConsole() as c:
        def ask(i, sid, tid):
            return c.get(f"/issues/{i}/talk/task?sid={sid}&id={tid}")
        assert ask(other, OTHER, "b9")[0] == 200 and ask(iid, sd.SID, "b1")[0] == 200
        for q in ((iid, OTHER, "b9"), (other, sd.SID, "b1"), (iid, sd.SID, "b9"), (iid, sd.SID, "zz"), (iid, sd.SID, "b.1"),
                  (iid, sd.SID, "..%2Fb1"), (iid, sd.SID, ""), (iid, "", "b1"), (99999, sd.SID, "b1")):
            assert ask(*q) == (404, ""), q
        reg[0]["started_at"] = tk.ms(30)                                           # 다시 뜬 프로세스의 작업이 아니다
        assert ask(iid, sd.SID, "b1") == (404, "")
        reg[0]["started_at"] = tk.ms(0)
        del reg[0]                                                                 # 세션이 꺼졌다
        assert ask(iid, sd.SID, "b1") == (404, "")
        monkeypatch.setattr(console, "_registry_or_none", lambda: (None, "못 읽음"))
        monkeypatch.setattr(console, "_registry_shown", lambda: (None, "못 읽음"))
        assert ask(iid, sd.SID, "b1") == (404, "")


def test_task_detail_path_is_not_taken_from_the_request(task, tmp_path):
    """요청의 어떤 값도 여는 자리가 되지 않는다 — 기록에 적힌 자리가 이 세션의 작업 폴더가 아니면 그 파일도 안 연다."""
    iid, path, out, _reg = task
    (tmp_path / "secret").write_text("비밀")
    with open(path, "a") as f:
        f.write(td.lines(td.shell("b2", tk.z(20), out=str(tmp_path / "secret"))))
    os.symlink(tmp_path / "secret", out.parent / "b3.output")
    with open(path, "a") as f:
        f.write(td.lines(td.shell("b3", tk.z(21), out=str(out.parent / "b3.output"))))
    with LiveConsole() as c:
        for tid in ("b2", "b3"):
            code, body = c.get(f"/issues/{iid}/talk/task?sid={sd.SID}&id={tid}&out={tmp_path}/secret&path={tmp_path}/secret")
            d = json.loads(body)
            assert code == 200 and d["out"] is None and d["miss"] is True and "비밀" not in body


# ── 쓰던 글을 기기 사이에 잇기(이슈 #20783) — 모듈의 셈은 `test_talkdraft.py` ─────────────────

DN1, DN2 = "a" * 20, "b" * 20
SECRET = "비밀번호: hunter2-Zx9!"


@pytest.fixture
def draft(env, monkeypatch):
    """(콘솔, 이슈). 라우트마다의 감사 줄은 `logged` 에 모인다."""
    logged = []
    monkeypatch.setattr(console, "_log", lambda method, path, tok, code: logged.append((method, path, code)))
    conn = tracker.connect()
    tracker.setting_set(conn, "talk.hold_s", "0")
    with LiveConsole() as c:
        c.logged = logged
        yield c, _issue(conn)


def _write(c, iid, t, **kw):
    d = {"rev": talkdraft.rev_of(iid), "t": t, "s": "", "f": [], "ago": 0, "dev": "p1", "kind": "phone", **kw}
    code, _h, raw = _post_form(c.base, f"/issues/{iid}/talk/draft", {"token": "tok", "d": json.dumps(d)})
    return code, json.loads(raw)


def _upload(c, iid, data, name="a.txt", token="tok"):
    body, ctype = _multipart({"token": token}, [("f", name, data)])
    code, _h, raw = _post(c.base, f"/issues/{iid}/talk/draft/file", body, ctype)
    return code, json.loads(raw)


def test_draft_paths():
    assert console.is_talk_draft("/issues/5/talk/draft") and console.is_talk_draft_move("/issues/5/talk/draft/move")
    assert console.is_talk_draft_upload("/issues/5/talk/draft/file")
    fid = "d" + "0" * 16
    assert console.is_talk_draft_file(f"/issues/5/talk/draft/file/{fid}")
    for bad in ("/issues/5/talk/draft/x", "/issues/5/talk/draft/", "/issues/x/talk/draft", "/issues/5/talk/draft/file/7",
                f"/issues/5/talk/draft/file/{fid}.s", f"/issues/5/talk/draft/file/{fid}/", "/issues/5/talk/draft/file/../state.json"):
        assert not any(f(bad) for f in (console.is_talk_draft, console.is_talk_draft_move, console.is_talk_draft_upload, console.is_talk_draft_file)), bad
    assert not console._human_press("/issues/5/talk/draft", {}) and not console._human_press("/issues/5/talk/draft/file", {})


def test_draft_write_read_and_conflict(draft):
    c, iid = draft
    code, got = _write(c, iid, "쓰던 글")
    assert code == 200 and got["ok"]
    code, h, raw = _get(c.base, f"/issues/{iid}/talk/draft?rev=0")
    assert code == 200 and json.loads(raw)["t"] == "쓰던 글" and h["Cache-Control"] == "no-store"
    code, _h, raw = _get(c.base, f"/issues/{iid}/talk/draft?rev={got['rev']}")
    assert (code, raw) == (304, b"")
    code, now = _write(c, iid, "늦은 글", rev=1)
    assert code == 409 and now["now"]["t"] == "쓰던 글"
    assert _post_form(c.base, f"/issues/{iid}/talk/draft", {"token": "틀림", "d": "{}"})[0] == 403
    assert _post_form(c.base, f"/issues/{iid}/talk/draft", {"token": "tok", "d": "{"})[0] == 400
    end = time.monotonic() + 10
    while len([x for x in c.logged if x[0] == "POST"]) < 3 and time.monotonic() < end:
        time.sleep(0.01)                                       # 감사 줄은 답을 보낸 뒤에 적힌다
    assert [x[2] for x in c.logged if x[0] == "POST"] == [409, 403, 400]       # 치는 동안의 200 은 안 남긴다


def test_draft_wait_wakes(draft, monkeypatch):
    c, iid = draft
    rev = _write(c, iid, "하나")[1]["rev"]
    got = []
    t = threading.Thread(target=lambda: got.append(_get(c.base, f"/issues/{iid}/talk/draft?rev={rev}&wait=1")))
    t.start()
    _write(c, iid, "둘")
    t.join(10)
    assert got[0][0] == 200 and json.loads(got[0][2])["t"] == "둘"
    monkeypatch.setattr(talkdraft, "WAIT_S", 0.05)
    assert _get(c.base, f"/issues/{iid}/talk/draft?rev={talkdraft.rev_of(iid)}&wait=1")[0] == 304


def test_draft_get_writes_nothing(draft):
    c, iid = draft
    assert _get(c.base, f"/issues/{iid}/talk/draft?rev=5")[0] == 200
    assert _get(c.base, f"/issues/{iid}/talk/flow")[0] == 200
    assert not os.path.exists(talkdraft.base())


def test_flow_says_the_draft_revision_and_stops_waiting(draft, tmp_path, monkeypatch):
    c, iid = draft
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    code, h, raw = _get(c.base, f"/issues/{iid}/talk/flow")
    stamp = re.search(rb'data-stamp="([^"]+)"', raw)[1].decode()
    assert code == 200 and h["X-Draft"] == "0"
    rev = _write(c, iid, "글")[1]["rev"]
    q = f"/issues/{iid}/talk/flow?stamp={urllib.parse.quote(stamp)}"
    code, h, _raw = _get(c.base, q)
    assert code == 304 and h["X-Draft"] == str(rev)            # 도장은 안 흔들린다
    t0 = time.monotonic()
    code, h, raw = _get(c.base, f"{q}&wait=1&dv=0")
    assert (code, raw, h["X-Draft"]) == (304, b"", str(rev)) and time.monotonic() - t0 < 5
    monkeypatch.setattr(console.sessionchat.wait_fragment, "__kwdefaults__", {**console.sessionchat.wait_fragment.__kwdefaults__, "budget": 0.5})
    t0 = time.monotonic()
    assert _get(c.base, f"{q}&wait=1&dv={rev}")[0] == 304 and time.monotonic() - t0 >= 0.5
    assert _get(c.base, f"{q}&wait=1&dv=x")[0] == 304           # 꼴이 틀린 판은 안 본다


def test_a_state_that_cannot_be_read_now_answers_nothing_new(draft, tmp_path, monkeypatch):
    """화면이 빈 초안으로 읽으면 글 칸을 지운다. 묻는 길은 500, 기다리는 길은 304, 흐름의 판은 수가 아닌 `-` 다. 다시 읽히면 그대로다."""
    c, iid = draft
    tk.transcript(tmp_path, monkeypatch, sd.SID, [td.answer("답", ts=tk.z(10))])
    f = _upload(c, iid, b"x")[1]["f"]
    rev = _write(c, iid, "글", f=[f])[1]["rev"]
    stamp = re.search(rb'data-stamp="([^"]+)"', _get(c.base, f"/issues/{iid}/talk/flow")[2])[1].decode()
    flow = f"/issues/{iid}/talk/flow?stamp={urllib.parse.quote(stamp)}"
    monkeypatch.setattr(talkdraft, "WAIT_S", 0.05)
    monkeypatch.setattr(console.sessionchat.wait_fragment, "__kwdefaults__", {**console.sessionchat.wait_fragment.__kwdefaults__, "budget": 0.3})

    def no(path, *a, **kw):
        if str(path).endswith("state.json"):
            raise OSError(errno.EMFILE, "Too many open files", str(path))
        return open(path, *a, **kw)
    talkdraft._mem.clear()
    with monkeypatch.context() as m:
        m.setattr(talkdraft, "open", no, raising=False)
        for q in ("", "?rev=0", f"?rev={rev}"):
            code, _h, raw = _get(c.base, f"/issues/{iid}/talk/draft{q}")
            assert code == 500 and b'"rev"' not in raw, q
        for n in (0, rev):
            code, _h, raw = _get(c.base, f"/issues/{iid}/talk/draft?rev={n}&wait=1")
            assert (code, raw) == (304, b"")
        code, h, _raw = _get(c.base, flow)
        assert (code, h["X-Draft"]) == (304, "-")
        t0 = time.monotonic()
        code, h, _raw = _get(c.base, f"{flow}&wait=1&dv={rev}")
        assert (code, h["X-Draft"]) == (304, "-") and time.monotonic() - t0 >= 0.3      # 달라졌다고 깨면 화면이 쉬지 않고 묻는다
        assert _get(c.base, f"/issues/{iid}/talk/draft/file/{f['id']}")[0] == 500
        for code, got in (_write(c, iid, "덮는 글", rev=rev), _upload(c, iid, b"y")):
            assert code == 500 and "못했다" in got["error"] and tmp_path.name not in got["error"]
    code, h, raw = _get(c.base, f"/issues/{iid}/talk/draft")
    assert code == 200 and (json.loads(raw)["t"], json.loads(raw)["rev"], len(json.loads(raw)["f"])) == ("글", rev, 1)
    assert _get(c.base, flow)[1]["X-Draft"] == str(rev)


def test_expired_drafts_are_swept_by_writes_and_by_sends(draft, monkeypatch):
    """쓰는 요청이 없는(잇기를 끈) 관제소에서는 보내기가 기한 지우기를 돌린다."""
    c, iid = draft
    ran = threading.Event()
    monkeypatch.setattr(talkdraft, "tidy", ran.set)
    _write(c, iid, "글")
    assert ran.wait(5)
    ran.clear()
    tracker.setting_set(tracker.connect(), "talk.sync", "0")
    assert console._drafted(iid, {"text": ["글"]}, [], lambda fields, files: (200, {"ok": True})) == (200, {"ok": True}) and ran.is_set()


def test_draft_off(draft):
    c, iid = draft
    tracker.setting_set(tracker.connect(), "talk.sync", "0")
    assert _write(c, iid, "글") == (200, {"held": "off", "rev": 0, "k": ""})
    assert json.loads(_get(c.base, f"/issues/{iid}/talk/draft?rev=0&wait=1")[2])["off"] is True
    assert _get(c.base, f"/issues/{iid}/talk/flow?dv=1")[1]["X-Draft"] is None
    assert not os.path.exists(talkdraft.base())


def test_draft_file_is_inline_only_when_it_is_a_picture(draft):
    c, iid = draft
    png, html = _upload(c, iid, sd.PNG, "image.png")[1]["f"], _upload(c, iid, b"<script>1</script>", "쪽.html")[1]["f"]
    code, h, raw = _get(c.base, f"/issues/{iid}/talk/draft/file/{png['id']}?small=1")
    assert (code, h["Content-Type"], raw) == (200, "image/png", sd.PNG) and "sandbox" in h["Content-Security-Policy"]
    code, h, _raw = _get(c.base, f"/issues/{iid}/talk/draft/file/{html['id']}")
    assert code == 200 and h["Content-Type"] == "application/octet-stream" and h["Content-Disposition"].startswith("attachment")
    assert h["X-Content-Type-Options"] == "nosniff"
    assert _get(c.base, f"/issues/{iid + 1}/talk/draft/file/{png['id']}")[0] == 404
    assert _upload(c, iid, b"x", token="틀림")[0] == 403


def test_every_self_scanning_path_scans(draft, monkeypatch):
    """문이 안 훑는 길이 스스로도 안 훑으면 비밀값이 그대로 저장된다. 표에 길이 늘면 여기에 부르는 법을 더한다."""
    c, iid = draft
    conn = tracker.connect()
    sec = tracker.create(conn, "조수", size="S", tags=secretary_ledger.TAG)
    temp = tracker.create(conn, "임시", size="S", tags=secretary_ledger.TEMP_TAG, parent_id=sec)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (temp,))
    conn.commit()
    call = {
        "/issues/<id>/talk/draft": lambda: _write(c, iid, SECRET),
        "/issues/<id>/talk/draft/file": lambda: _upload(c, iid, SECRET.encode()),
        "/issues/<id>/talk/draft/move": lambda: (lambda r: (r[0], json.loads(r[2])))(
            _post_form(c.base, f"/issues/{temp}/talk/draft/move", {"token": "tok", "to": sec, "rev": 0, "text": SECRET})),
    }
    lines = [line for why, block in secretgate.ROUTES if why == secretgate.SELF_WHY for line in block.split()]
    assert sorted(lines) == sorted(call)
    real, ran = secretgate.scan_parts, []
    monkeypatch.setattr(secretgate, "scan_parts", lambda *a: ran.append(1) or real(*a))
    for line in lines:
        ran.clear()
        code, got = call[line]()
        assert ran and code == 200 and got["held"] == "secret", line
        assert secretgate.skip_reason(line.replace("<id>", "5")) == secretgate.SELF_WHY
    for d, _dirs, names in os.walk(talkdraft.base()):
        for n in names:
            with open(os.path.join(d, n), "rb") as f:
                assert b"hunter2" not in f.read()


def _seen_body(monkeypatch, where, name, answer):
    """그 길의 몸통을 가짜로 바꾸고 받은 (칸, 파일) 을 모은다."""
    got = []

    def body(*a, **kw):
        fields = next(x for x in a if isinstance(x, dict))
        got.append((fields, kw["files"] if "files" in kw else a[-1]))
        return answer
    monkeypatch.setattr(where, name, body)
    return got


@pytest.mark.parametrize("path, where, name, file_name, answer", [
    ("/issues/{}/sessionchat", console, "sessionchat_send", "img", (200, {"ok": True, "mid": "c1"})),
    ("/issues/{}/relay-now", console.forcerelay, "handle_post", "img", (202, {"ok": 1, "id": 1})),
    ("/issues/{}/sessionchat/mine/move", console, "sessionchat_act", "img", (200, {"ok": True})),
    ("/talk/{}/add", console.plainchat, "handle_op", "files", (200, {"ok": True, "id": 1})),
    ("/talk/{}/restart", console.plainchat, "handle_op", "files", (200, {"ok": False, "id": 1, "fail_kind": "cap", "error": "x"})),
])
def test_every_way_out_of_the_composer_takes_the_draft_once(draft, monkeypatch, path, where, name, file_name, answer):
    c, iid = draft
    f = _upload(c, iid, b"data", "로그.txt")[1]["f"]
    k = _write(c, iid, "글", f=[f])[1]["k"]
    got = _seen_body(monkeypatch, where, name, answer)
    fields = {"token": "tok", "text": "글", "fids": f["id"], "draft": k}
    body, ctype = _multipart({**fields, "dn": DN1}, [])
    code, _h, raw = _post(c.base, path.format(iid), body, ctype)
    assert (code, json.loads(raw)) == answer
    sent, files = got[0]
    assert sent["fids"] == [""] and [(x["name"], x["filename"], x["data"]) for x in files] == [(file_name, "로그.txt", b"data")]
    assert talkdraft.look(iid)["t"] == "" and talkdraft.look(iid)["f"] == []
    body, ctype = _multipart({**fields, "dn": DN2}, [])
    code, _h, raw = _post(c.base, path.format(iid), body, ctype)
    assert code == 409 and json.loads(raw)["spent"] is True and len(got) == 1


@pytest.mark.parametrize("when", ["kept", "sched"])
def test_keeping_for_later_goes_through_the_same_door(draft, when):
    """임시저장과 예약은 보내기 주소의 `when` 이다 — 몸통까지 진짜로 지난다."""
    c, iid = draft
    f = _upload(c, iid, sd.PNG, "image.png")[1]["f"]
    k = _write(c, iid, "나중 글", f=[f])[1]["k"]
    fields = {"token": "tok", "text": "나중 글", "fids": f["id"], "draft": k, "dn": DN1, "when": when, "due": "room"}
    body, ctype = _multipart(fields, [])
    first, again = (json.loads(_post(c.base, f"/issues/{iid}/sessionchat", body, ctype)[2]) for _ in range(2))
    assert first["ok"] and again == first                       # 답을 잃고 다시 올려도 한 줄이다
    conn = tracker.connect()
    rows = conn.execute("SELECT text, state, fids FROM issue_session_chat WHERE issue_id=?", (iid,)).fetchall()
    assert [(r["text"], r["state"]) for r in rows] == [("나중 글", when)]
    assert [issue_file.read(conn, iid, x["id"]) for x in tracker.files_for(conn, iid)] == [sd.PNG] and talkdraft.look(iid)["t"] == ""


def test_a_moved_draft_reaches_the_secretary(draft):
    c, _iid = draft
    conn = tracker.connect()
    sec = tracker.create(conn, "조수", size="S", tags=secretary_ledger.TAG)
    temp = tracker.create(conn, "임시", size="S", tags=secretary_ledger.TEMP_TAG, parent_id=sec)
    rev = _write(c, temp, "임시 글")[1]["rev"]
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (temp,))
    conn.commit()
    ask = {"token": "tok", "to": sec, "rev": rev, "text": "임시 글"}
    assert json.loads(_post_form(c.base, f"/issues/{temp}/talk/draft/move", ask)[2])["ok"]
    assert json.loads(_post_form(c.base, f"/issues/{temp}/talk/draft/move", ask)[2])["none"] is True
    assert talkdraft.look(sec)["t"] == "임시 글"
    assert _post_form(c.base, f"/issues/{temp}/talk/draft/move", {**ask, "to": "x"})[0] == 400
