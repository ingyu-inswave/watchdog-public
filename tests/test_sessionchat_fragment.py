"""이슈 화면 세션 대화 — 답 조각(이슈 #807 spec 7절)."""
import json
import os
import re
from html import unescape

import pytest

import sessionchat
import sessionchat_data as sd
import tracker
import transcript_data as td
from helpers import fake_sessions

_LIVE = object()


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _file(tmp_path, monkeypatch, rows, sid=sd.SID):
    d = tmp_path / "projects" / "-home-x"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    (d / f"{sid}.jsonl").write_text(td.lines(rows))


def _chat(conn, iid, mid, text="내 글", mode="socket", fids=(), created=None):
    cid = tracker.add_session_chat(conn, iid, sd.SID, mid, mode, text, list(fids))
    if created:
        conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (created, cid))
    return cid


def _frag(conn, iid, *, agents=_LIVE, stamp_in="", sid=sd.SID, now=None, registry=_LIVE):
    """등록부는 늘 넘긴다 — 기본은 그 세션의 idle 행 하나(기계의 진짜 등록부를 읽지 않는다)."""
    return sessionchat.render_fragment(
        conn, iid, sid, token="tok", agents=sd.live(status="idle") if agents is _LIVE else agents,
        agents_err="", stamp_in=stamp_in, registry=[sd.reg(status="idle")] if registry is _LIVE else registry,
        now=now or sd.NOW)


def _mark(mid, iid=None):
    return f"[관제소 이슈 #{iid or 7} 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]"


def test_fragment_draws_items_in_file_order_with_my_text_from_the_table(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", text="안녕 <b>")
    _file(tmp_path, monkeypatch, [td.user("프롬프트"), td.peer(_mark("c1a2b3c4d", iid) + "\n안녕 <b>"),
                                  td.tool_use("Bash"), td.tool_result(), td.answer("**답**")])
    code, html = _frag(conn, iid)
    assert code == 200
    p, m, t, a = (html.index(x) for x in ("발사 프롬프트 · 프롬프트", 'class="ln mine"', 'class="ln tool"',
                                          'class="ln say"'))
    assert p < m < t < a
    assert "안녕 &lt;b&gt;" in html and "<b>답</b>" in html and 'data-k="t:toolu_1"' in html
    assert 'data-block="idle"' in html and 'data-live="1"' in html and 'data-asked="1"' in html


def test_fragment_puts_unread_my_text_last_and_counts_old_text_first(conn, tmp_path, monkeypatch):
    """읽기 전 글은 마지막 턴 뒤에, 기록 꼬리보다 오래된 글은 하나씩 그리지 않고 개수로 접는다(설계 5.3)."""
    iid = sd.issue_with_session(conn)
    old = _chat(conn, iid, "m1", text="옛 우편", mode="session")
    conn.execute("UPDATE issue_session_chat SET created='2026-09-01T10:00:00' WHERE id=?", (old,))
    _chat(conn, iid, "c99999999", text="방금 보냄", created="2026-09-25T20:30:05")
    _file(tmp_path, monkeypatch, [td.answer("답", ts="2026-09-25T11:00:00.000Z")])
    _, html = _frag(conn, iid)
    assert html.index("옛 글 1건은 전체 기록에서") < html.index("답") < html.index("방금 보냄")
    assert "옛 우편" not in html and "<time>20:30:05</time>" in html and '<div class="sa-line">받음</div>' in html


def test_fragment_same_stamp_is_304(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer("답")])
    code, html = _frag(conn, iid)
    st = html.split('data-stamp="')[1].split('"')[0]
    assert st.startswith("idle|")
    assert _frag(conn, iid, stamp_in=st) == (304, "")
    assert _frag(conn, iid, stamp_in="0:0:idle")[0] == 200


def test_fragment_stamp_breaks_on_a_new_chat_row_or_a_state_change(conn, tmp_path, monkeypatch):
    """파일이 안 바뀌어도 방금 보낸 글이나 state 가 바뀌면 304 가 아니다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer("답")])
    _, html = _frag(conn, iid)
    st = html.split('data-stamp="')[1].split('"')[0]
    assert _frag(conn, iid, stamp_in=st) == (304, "")
    _chat(conn, iid, "c1a2b3c4d", text="새 글")
    code, html2 = _frag(conn, iid, stamp_in=st)
    assert code == 200 and "새 글" in html2
    st2 = html2.split('data-stamp="')[1].split('"')[0]
    assert _frag(conn, iid, stamp_in=st2) == (304, "")
    blocked = sd.live(status="idle", state="blocked")
    assert _frag(conn, iid, stamp_in=st2, agents=blocked)[0] == 200


@pytest.mark.parametrize("rows, status, state, want, text", [
    ([td.answer("x")], None, "", "gone", sessionchat.NOW_TEXT["gone"]),
    ([td.info(td.HELD)], "idle", "working", "held", sessionchat.NOW_TEXT["held"]),
    ([td.tool_use("AskUserQuestion", "q", {"questions": [{"question": "A 나 B?"}]})], "waiting", "blocked", "card",
     "질문 카드 · A 나 B?"),
    ([td.tool_use("Bash")], "waiting", "blocked", "perm_term", sessionchat.NOW_TEXT["perm_term"]),  # perm_ask 행이 없다
    ([td.answer("x")], "busy", "working", "busy", sessionchat.NOW_TEXT["busy"]),
    ([td.answer("질문?")], "idle", "blocked", "ask", sessionchat.NOW_TEXT["ask"])])
def test_fragment_now_line_kind_and_text(conn, tmp_path, monkeypatch, rows, status, state, want, text):
    """`data-block` 은 지금 줄의 종류(`transcript.now_line`)이고, 붙박이 자리(`.sc-mid`)가 그 종류의 글을 그린다 —
    질문 카드는 지금 줄 대신 카드다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, rows)
    agents = {} if status is None else sd.live(status=status, state=state)
    _, html = _frag(conn, iid, agents=agents, registry=[] if status is None else [sd.reg(status=status)])
    assert f'data-block="{want}"' in html
    mid = html[html.index('class="sc-mid"'):]
    assert text in mid
    if want != "card":
        assert f'class="now" data-kind="{want}"' in mid                  # 알림 영역이 아니다 — 읽는 칸은 `.sc-live` 하나(이슈 #20026)


def test_fragment_unasked_list_keeps_file_judgement_only(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.tool_use("AskUserQuestion", "q")])
    _, html = sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=None, agents_err="ssh 실패",
                                          registry=[sd.reg(status="waiting")], now=sd.NOW)
    assert 'data-asked="0"' in html and 'data-block="card"' in html and 'title="원문: ssh 실패"' in html
    assert "세션 상태를 못 물어봤다" in html and "세션이 끝났다는 뜻이 아니다" in html


def test_fragment_without_a_file_says_so_and_keeps_my_text(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", text="내 글")
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    code, html = _frag(conn, iid)
    assert code == 200 and "아직 기록이 없다" in html and "내 글" in html
    assert 'data-stamp="idle|' in html


def test_fragment_shows_every_answer_of_the_last_turn_without_a_cap(conn, tmp_path, monkeypatch):
    """8건 상한(`SHOW_MAX`)을 걷었다 — 접기는 턴 묶음이 맡는다. uuid 없는 글도 열쇠가 겹치지 않는다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer(f"답 {i}\n본문") for i in range(10)])
    _, html = _frag(conn, iid)
    assert html.count('class="ln say"') == 10 and "답 0" in html and "<details" not in html
    keys = re.findall(r'data-k="([^"]+)"', html)
    assert len(keys) == len(set(keys))


def test_fragment_draws_thumbnails_and_escapes(conn, tmp_path, monkeypatch):
    import issue_file
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    _chat(conn, iid, "c1a2b3c4d", text="<script>", fids=[fid])
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n<script>")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{fid}/img"' in html and "&lt;script&gt;" in html


def test_fragment_draws_non_image_attachment_as_download_link(conn, tmp_path, monkeypatch):
    """이미지가 아닌 첨부(이슈 #2022)는 깨진 썸네일이 아니라 이름 달린 내려받기 링크다."""
    import issue_file
    iid = sd.issue_with_session(conn)
    img = issue_file.save(conn, iid, "a.png", sd.PNG)
    log = issue_file.save(conn, iid, "<s>.log", b"ERROR\n")
    _chat(conn, iid, "c1a2b3c4d", text="둘", fids=[img, log])
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n둘")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{img}/img"' in html
    assert f'src="/issues/{iid}/file/{log}/img"' not in html
    assert f'href="/issues/{iid}/file/{log}" download' in html and "&lt;s&gt;.log" in html


def test_fragment_draws_deleted_attachment_as_text_not_thumbnail(conn, tmp_path, monkeypatch):
    """첨부 행이 지워진 글(이슈 #2029)은 깨진 썸네일이 아니라 「지워진 파일」 글 칸이다 — 링크도 걸지 않는다."""
    import issue_file
    iid = sd.issue_with_session(conn)
    img = issue_file.save(conn, iid, "a.png", sd.PNG)
    gone = issue_file.save(conn, iid, "b.png", sd.PNG)
    _chat(conn, iid, "c1a2b3c4d", text="둘", fids=[img, gone])
    issue_file.delete(conn, iid, gone)
    _file(tmp_path, monkeypatch, [td.peer(_mark("c1a2b3c4d", iid) + "\n둘")])
    _, html = _frag(conn, iid)
    assert f'src="/issues/{iid}/file/{img}/img"' in html
    assert f"/issues/{iid}/file/{gone}" not in html
    assert html.count("지워진 파일") == 1


def test_fragment_404_for_a_session_of_another_issue(conn):
    iid = sd.issue_with_session(conn)
    other = "22222222-2222-4333-8444-555555555555"
    assert _frag(conn, iid, sid=other) == (404, "")


def test_fragment_head_has_the_full_transcript_link_and_sent_window(conn, tmp_path, monkeypatch):
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    iid = sd.issue_with_session(conn)
    _chat(conn, iid, "c1a2b3c4d", created="2026-09-25T20:30:05")
    _file(tmp_path, monkeypatch, [])
    _, html = _frag(conn, iid, now=sd.NOW + 30)
    assert f'href="/ai/s/claude-code/{sd.SID}"' in html and 'data-sent="30"' in html


def test_fragment_head_without_session_provider_has_no_transcript_link(conn, tmp_path,
                                                                      monkeypatch):
    """세션 제공자가 없으면(mangru 를 끈 설치) 「전체 기록」 링크를 안 낸다 — 없는 화면으로
    가는 404 링크 대신 링크 없음이다. 머리 칸은 그대로 선다."""
    from helpers import no_sessions
    no_sessions(monkeypatch)
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [])
    _, html = _frag(conn, iid)
    assert "/ai/s/" not in html and "전체 기록" not in html
    assert 'class="sc-headx" data-k="head"' in html


# ── 뿌리의 신호 속성(#20026) ──────────────────────────────────────────────
def _sig(html):
    """조각 **뿌리** 태그의 (`data-now`, `data-sig`) — 뿌리 밖에 있으면 못 찾는다."""
    root = re.match(r'<div class="sc-frag"[^>]*>', html)[0]
    return int(re.search(r' data-now="(\d+)"', root)[1]), json.loads(unescape(re.search(r' data-sig="([^"]*)"', root)[1]))


def _mid_h(html):
    return re.search(r'class="sc-mid" data-k="[^"]*" data-h="([0-9a-f]{10})"', html)[1]


def test_fragment_root_carries_server_time_and_signal_outside_the_mid_fingerprint(conn, tmp_path, monkeypatch):
    """마지막 줄 시각은 새 줄마다 바뀐다 — 지금 줄 지문에 들면 줄마다 바닥 카드 노드가 갈려 고르던 답이 지워진다."""
    iid = sd.issue_with_session(conn)
    busy = {"registry": [sd.reg(status="busy")], "agents": sd.live(status="busy")}
    rows = [td.turn_user("일", "p1", ts=td.T(1)), td.tool_use('Ba"sh<>', "b", ts=td.T(3))]
    _file(tmp_path, monkeypatch, rows)
    _code, a = _frag(conn, iid, **busy)
    now, sig = _sig(a)
    assert now == int(sd.NOW * 1000)
    assert sig == {"kind": "busy", "sub": "", "hold": 5, "row": 1790734803000, "turn": 1790734801000, "ended": None,
                   "tools": [{"id": "b", "name": 'Ba"sh<>', "t0": 1790734803000}]}
    _file(tmp_path, monkeypatch, rows + [td.queued("끼운 글", ts=td.T(9), kind="task")])
    _code, b = _frag(conn, iid, **busy)
    assert _sig(b)[1]["row"] == 1790734809000 and _mid_h(b) == _mid_h(a)


def test_fragment_clock_does_not_move_the_stamp(conn, tmp_path, monkeypatch):
    """`data-now` 는 그릴 때마다 다르다 — 도장에 들면 기다리는 요청이 0.2초마다 깬다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.answer("답")])
    _code, a = _frag(conn, iid)
    _code, b = _frag(conn, iid, now=sd.NOW + 7)
    st = [re.search(r'data-stamp="([^"]+)"', h)[1] for h in (a, b)]
    assert st[0] == st[1] and _sig(b)[0] - _sig(a)[0] == 7000
    assert _frag(conn, iid, stamp_in=st[0], now=sd.NOW + 19) == (304, "")


def test_fragment_signal_names_subagents_and_stays_when_nothing_is_readable(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _code, html = _frag(conn, iid, registry=None)                                    # 등록부도 기록도 못 읽었다
    assert _sig(html)[1] == {"kind": "unknown", "sub": "", "hold": 5, "row": None, "turn": None, "ended": None, "tools": []}
    _file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=td.T(1)), td.tool_use("Bash", "b", ts=td.T(3))])
    p = td.subagent(tmp_path / "projects" / "-home-x", sd.SID, "a1", [td.tool_use("Bash", "s1", ts=td.T(4))])
    os.utime(p, (1790734805, 1790734805))
    _code, html = _frag(conn, iid, registry=[sd.reg(status="shell")])
    assert _sig(html)[1]["subs"] == {"n": 1, "sig": 1790734805000, "tool": {"name": "Bash", "t0": 1790734804000}}
    _code, html = _frag(conn, iid, registry=[])                                      # 꺼진 세션에는 도는 것이 없다
    sig = _sig(html)[1]
    assert (sig["kind"], sig["tools"], "subs" in sig) == ("gone", [], False) and sig["row"] == 1790734803000


def test_fragment_signal_lists_background_tasks(conn, tmp_path, monkeypatch):
    """이 프로세스가 선 때를 알면 도는 작업 목록을 싣고, 하위 작업 값(`subs`)도 같은 표에서 낸다(이슈 #20124). 모르면 두 열쇠가 없다."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=td.T(1)), *td.shell("b1", td.T(3), desc='시험 "<b>'),
                                  *td.shell("b2", td.T(4)), td.task_note("b2", td.T(5), "failed", "x failed with exit code 2")])
    td.subagent(tmp_path / "projects" / "-home-x", sd.SID, "a1", [td.tool_use("Bash", "s1", ts=td.T(4))], desc="리뷰")
    with monkeypatch.context() as m:
        m.setattr(sessionchat.transcript, "subagents", lambda p: pytest.fail("표가 있는데 따로 읽었다"))
        _code, html = _frag(conn, iid, registry=[sd.reg(status="shell", started_at=1790734800000)])
    sig = _sig(html)[1]
    assert [(x["id"], x["kind"], x["name"]) for x in sig["bg"]] == [("b1", "shell", '시험 "<b>'), ("a1", "agent", "리뷰")]
    assert sig["ends"] == {"b2": {"status": "failed", "code": 2, "at": 1790734805000}} and sig["subs"]["n"] == 1
    for reg in (sd.reg(status="shell"), None):
        _code, html = _frag(conn, iid, registry=reg and [reg])
        assert not {"bg", "ends"} & set(_sig(html)[1])


def test_fragment_signal_survives_a_lone_surrogate(conn, tmp_path, monkeypatch):
    """작업 이름에 짝 없는 대리 문자가 들어도 조각이 UTF-8 로 나간다 — 보통 글은 그대로 실린다."""
    iid = sd.issue_with_session(conn)
    rows = [td.turn_user("일", "p1", ts=td.T(1)), *td.shell("b1", td.T(3), desc="시험 @@ 끝 😀 \\")]
    _file(tmp_path, monkeypatch, rows)
    f = tmp_path / "projects" / "-home-x" / f"{sd.SID}.jsonl"
    f.write_text(f.read_text().replace("@@", "\\ud83d"))                # 기록에는 JSON 이스케이프로 남는다
    _code, html = _frag(conn, iid, registry=[sd.reg(status="shell", started_at=1790734800000)])
    sig = _sig(html.encode("utf-8").decode("utf-8"))[1]
    assert sig["bg"][0]["name"] == "시험 \ud83d 끝 😀 \\" and "끝 😀" in html


def test_sig_attrs_lists_no_task_of_a_process_that_is_not_up():
    bg = {"items": [{"id": "b1"}], "ends": {"b0": {"status": "completed", "code": 0, "at": 1}}, "subs": []}
    for kind, items in (("shell", bg["items"]), ("waking", []), ("relay", []), ("gone", [])):
        sig = _sig(f'<div class="sc-frag"{sessionchat.sig_attrs({"kind": kind}, [], [], 1.0, bg)}>')[1]
        assert (sig["bg"], sig["ends"]) == (items, bg["ends"])


def test_sig_attrs_waking_counts_from_its_own_start_and_runs_nothing():
    """깨우는 중·다음 회차 뜨는 중의 시간은 그 일의 시작부터다. 꺼진 프로세스가 남긴 도구와 하위 작업을 실으면 화면이 「하위 작업을
    기다리는 중」으로 읽는다."""
    rows = [td.turn_user("일", "p1", ts=td.T(1)), td.tool_use("Agent", "b", ts=td.T(3))]
    subs = [{"id": "a1", "desc": "d", "tool": None, "tools": [], "mtime": 5.0}]
    for kind in ("waking", "relay"):
        h = sessionchat.sig_attrs({"kind": kind, "at": 1790734850000}, rows, subs, 1790734860.25)
        now, sig = _sig(f'<div class="sc-frag"{h}>')
        assert now == 1790734860250
        assert sig == {"kind": kind, "sub": "", "row": 1790734850000, "turn": None, "ended": None, "tools": []}


def test_fragment_signal_carries_why_the_next_round_is_held(conn, tmp_path, monkeypatch):
    """이슈 #20467 — 다음 회차를 붙든 대기 태그를 세션 목록과 같은 말로 싣는다. 계정 여유가 먼저이고, 태그가 없으면 열쇠가 없다.
    태그만 바뀌어도 도장이 바뀐다(다음 회차가 떠서 태그가 빠지면 지금 줄이 다시 선다)."""
    iid = sd.issue_with_session(conn)
    _file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=td.T(1))])

    def held():
        return _sig(_frag(conn, iid)[1])[1].get("held")

    def stamp():
        return sessionchat.issue_stamp(conn, iid, sd.SID, registry=[sd.reg(status="idle")], agents=sd.live(status="idle"))

    assert held() is None and sessionchat.held_why(conn, iid) == ""
    s0 = stamp()
    tracker.add_issue_tag(conn, iid, "wait:merge")
    assert held() == "머지 기다림" and stamp() != s0
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    assert held() == "계정 여유 기다림"
    tracker.add_issue_tag(conn, iid, "repo:watchdog")
    assert sessionchat.held_why(conn, iid) == "계정 여유 기다림"
