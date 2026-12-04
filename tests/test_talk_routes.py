"""대화 면 주소·페이지·흐름 조각·탭 상태(이슈 #2245 설계 6.1·6.6, 판단 26) — 라우트를 진짜 소켓으로 지나가며 잰다.

시각은 지금 기준 상대값이다(`talk_data.loc`·`z`, 판정 C10) — 세션 행 `created` 를 `loc(0)` 으로 옮기고 기록 줄은 그 뒤
`z(10)` 이다."""
import re

import pytest

import commits
import config
import console
import sessionchat
import sessionchat_data as sd
import talk_data as tk
import talkflow
import talkview
import tracker
import transcript_data as td
from helpers import LiveConsole


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    # 기다림 갈래는 캐시만 본다 — 두 갈래가 같은 목록을 봐야 agents `state` 가 도장을 흔들지 않는다
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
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
    assert f'href="/issues/{iid}"' in page and 'data-act="view-set"' in page and 'data-act="view"' in page
    assert code2 == code3 == 200 and "보낸 글" in frag and "세션의 답" in frag and 'data-wait="1"' in frag
    assert f'data-sid="{sd.SID}"' in frag and 'data-lock=""' in frag and f'data-from="{tk.loc(0)}"' in frag
    assert "세션의 답" in frag3
    assert code4 == 200 and 'class="st ' in st
    assert snap() == before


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


def test_team_mode_page_draws_no_form(env, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "is_team", lambda: True)
    monkeypatch.setattr(sessionchat, "_team", lambda: True)
    conn = tracker.connect()
    iid = _issue(conn)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    h = talkview.render_page("tok", iid, agents=None, registry=None, ttyd="")[1]
    assert 'id="sessionchat" class="sc talk"' in h
    assert "<form" not in h and "<textarea" not in h and "attach_file" not in h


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
