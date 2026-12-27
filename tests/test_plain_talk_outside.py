"""관제소 밖에서 연 대화의 대화 면(이슈 #20544 판 2 Task 4) — 머리·첫 줄·내 글 꼴·지금 줄·질문 카드·메뉴.

`test_plain_talk.py` 의 보통 이슈 골든은 건드리지 않는다. 이 파일은 같은 면에 사람 터미널에 켜져 있는 세션(등록부 `kind=interactive`)이
있을 때와 없을 때를 견준다."""
import json
import re

import pytest

import commits
import plainchat
import plainoutside
import repos
import sessionchat
import sessionctl
import talk_data as tk
import talkview
import tracker
import transcript_data as td
from test_plain_talk import _page

TEXT = "머지큐 왜 처리가 시작되지않지?"
REPLY = "앞 요청이 게이트에서 멈춰 있다."
REAL_INBOUND_OK = sessionchat.inbound_ok        # 아래 `_quiet` 가 덮기 전의 것


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(sessionchat, "inbound_ok", lambda: True)


def _row(sid, status="idle", kind="interactive"):
    return {"sid": sid, "bg": sid[:8], "kind": kind, "status": status, "spare": False, "pid": 4242, "proc_start": "1", "status_at": 0,
            "started_at": 0, "sock": "", "cwd": "/srv/x/git/edge", "waiting_for": "", "name": ""}


def _outside(conn, tmp_path, monkeypatch, rows=None, *, mine=True):
    """밖에서 연 대화 하나(번호 표지 `out:<sid>`, 세션 출처 `attach`) → (번호, sid). 기록은 사람 글과 답 하나다."""
    sid = tk.sid_of(1)
    iid, _new = plainchat.create(conn, TEXT, repo=repos.NO_REPO, nonce="")
    if mine:
        conn.execute("UPDATE plain_chat SET nonce=? WHERE issue_id=?", (plainoutside.KEY_HEAD + sid, iid))
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    tk.session(conn, iid, 0, n=1, origin="attach" if mine else "launch")
    tk.transcript(tmp_path, monkeypatch, sid, rows or [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.answer(REPLY, ts=tk.z(53)),
                                                       td.turn_end(ts=tk.z(54), uuid="e1")])
    return iid, sid


def _flow(conn, iid, registry):
    code, h = talkview.render_flow(conn, iid, sid="", frm=tk.loc(-60), token="tok", agents={}, registry=registry, now=tk.T0 + 3600)
    assert code == 200
    return h


def _log(h):
    """흐름 조각에서 기록 줄 몫(`.sc-log`)만 — 그 앞은 받는 세션 시트 같은 숨은 틀이다."""
    return h[h.index('class="sc-log"'):]


def _page_of(iid, registry):
    code, h = talkview.render_page("tok", iid, agents={}, registry=registry)
    assert code == 200
    return re.sub(r"<(script|style)\b.*?</\1>", "", h, flags=re.S)


def _text(h):
    return " ".join(re.sub(r"<[^>]+>", " ", h).split())


def test_flow_starts_with_the_outside_line_and_the_typed_text_is_my_text(conn, tmp_path, monkeypatch):
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    h = _flow(conn, iid, [_row(sid)])
    t = _text(_log(h))
    assert "관제소 밖에서 시작" in t and "관제소에서 시작" not in t
    assert re.search(r'class="ln mine typed"[^>]*>.*?터미널에서 친 글.*?' + re.escape(TEXT), h, flags=re.S)
    assert "발사 글" not in t and "1회차" not in t              # 접힌 발사 글도 회차 줄도 없다
    assert "ln other human" not in h                           # 옛 「패널 밖 글」 꼴이 아니라 내 글 꼴이다


def test_flow_of_an_ordinary_chat_keeps_the_launch_look(conn, tmp_path, monkeypatch):
    """밖에서 연 표지가 없는 대화는 그대로다 — 첫 글은 발사문의 말풍선이고 「관제소 밖에서 시작」이 안 선다."""
    iid, sid = _outside(conn, tmp_path, monkeypatch, mine=False,
                        rows=[td.turn_user(TEXT + plainchat.tail(1), "p1", ts=tk.z(1)), td.answer(REPLY, ts=tk.z(53))])
    t = _text(_flow(conn, iid, []))
    assert "관제소 밖에서 시작" not in t and "터미널에서 친 글" not in t


def test_a_human_typed_later_line_is_my_text_too(conn, tmp_path, monkeypatch):
    rows = [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.answer(REPLY, ts=tk.z(53)), td.turn_end(ts=tk.z(54), uuid="e1"),
            td.turn_user("그럼 지금 바로 앞당겨 줘", "p2", ti=2, pi=2, ts=tk.z(80)), td.answer("앞당겼다.", ts=tk.z(90)),
            td.turn_end(ts=tk.z(91), uuid="e2")]
    iid, sid = _outside(conn, tmp_path, monkeypatch, rows)
    h = _flow(conn, iid, [_row(sid)])
    assert len(re.findall(r'class="ln mine typed"', h)) == 2 and "그럼 지금 바로 앞당겨 줘" in h


def test_head_icon_and_data_term_follow_the_registry(conn, tmp_path, monkeypatch):
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    on, off = _page_of(iid, [_row(sid)]), _page_of(iid, [])
    assert 'data-term="1"' in _flow(conn, iid, [_row(sid)]) and 'data-term="1"' not in _flow(conn, iid, [])   # 조각 뿌리가 JS 에 알린다
    icon = re.search(r'class="tk-id tk-plc">(.*?)</span>', on, flags=re.S)[1]
    assert "terminal" in icon                                  # 밖에서 연 대화의 머리 아이콘(꺼졌어도 그렇다)
    assert "terminal" in re.search(r'class="tk-id tk-plc">(.*?)</span>', off, flags=re.S)[1]
    assert 'data-opts="0"' in _flow(conn, iid, [_row(sid)])        # 켜진 터미널은 저장 옵션이 있어도 모델 바꾸기가 끄는 길이라 0


def test_menu_has_no_place_line_for_an_outside_chat_but_an_ordinary_chat_keeps_it(conn, tmp_path, monkeypatch):
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    ordinary, _ = plainchat.create(conn, "보통 대화 하나", repo=repos.NO_REPO, nonce="")
    assert 'data-pc-op="place"' not in _page_of(iid, [_row(sid)])
    assert 'data-pc-op="place"' in _page_of(ordinary, [])
    assert 'data-pc-op="rename"' in _page_of(iid, [_row(sid)])


# ── 지금 줄 ─────────────────────────────────────────────────────────────────────

def _dock(conn, iid, registry):
    h = _page_of(iid, registry)
    h = h[h.index('<div id="sessionchat"'):]
    return h


def test_now_line_for_an_idle_terminal_session(conn, tmp_path, monkeypatch):
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    t = _text(_flow(conn, iid, [_row(sid)]))
    assert "터미널에도 켜져 있음" in t and "여기서 보낸 글과 답이 그 화면에도 보인다" in t
    assert "글을 보내면 이어진다" not in t


def test_now_line_asks_for_approval_when_the_settings_do_not_accept_inbound(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(sessionchat, "inbound_ok", lambda: False)
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    t = _text(_flow(conn, iid, [_row(sid)]))
    assert "터미널에도 켜져 있음" in t and "터미널에서 승인해야 읽힌다" in t and "그 화면에도 보인다" not in t


def test_ended_session_falls_back_to_the_plain_rest_line(conn, tmp_path, monkeypatch):
    iid, sid = _outside(conn, tmp_path, monkeypatch)
    t = _text(_flow(conn, iid, []))
    assert "터미널에도 켜져 있음" not in t and "답을 마침" in t


def test_busy_terminal_session_has_no_kill_and_no_stop_without_a_gate(conn, tmp_path, monkeypatch):
    rows = [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.tool_use("Bash", "b1", {"command": "make"}, ts=tk.z(3))]
    iid, sid = _outside(conn, tmp_path, monkeypatch, rows)
    monkeypatch.setattr(sessionctl, "has_gate", lambda s: False)
    h = _flow(conn, iid, [_row(sid, "busy")])
    assert 'data-act="kill"' not in h and 'data-act="stop"' not in h and "작업 중" in _text(h)
    monkeypatch.setattr(sessionctl, "has_gate", lambda s: True)
    h = _flow(conn, iid, [_row(sid, "busy")])
    assert 'data-act="stop"' in h and 'data-act="kill"' not in h       # 문이 있으면 턴만 세운다 — 세션을 끄는 단추는 끝내 없다
    h = _flow(conn, iid, [_row(sid, "busy", kind="bg")])               # 같은 세션이 백그라운드면 전처럼 끄는 길이 있다
    assert 'data-act="stop"' in h


def test_a_terminal_card_is_read_only_and_says_where_to_answer(conn, tmp_path, monkeypatch):
    ask = {"questions": [{"question": "언제 배포할까?", "header": "배포", "multiSelect": False,
                          "options": [{"label": "지금", "description": "바로"}, {"label": "퇴근 뒤", "description": "18:30"}]}]}
    rows = [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.tool_use("AskUserQuestion", "q1", ask, ts=tk.z(3))]
    iid, sid = _outside(conn, tmp_path, monkeypatch, rows)
    monkeypatch.setattr(sessionctl, "has_gate", lambda s: False)
    h = _flow(conn, iid, [_row(sid, "busy")])
    assert "터미널에서 답한다" in _text(h) and "이 질문은 그 터미널에서 답한다" in _text(h)
    assert 'data-act="answer-kill"' not in h and 'data-act="answer"' not in h
    plain = _flow(conn, iid, [_row(sid, "busy", kind="bg")])           # 백그라운드면 전처럼 끄고 답 보내기가 선다
    assert 'data-act="answer-kill"' in plain


def test_value_line_does_not_complain_about_a_missing_statusline_file(conn, tmp_path, monkeypatch):
    rows = [td.turn_user(TEXT, "p1", ts=tk.z(1)), td.tool_use("Bash", "b1", {"command": "make"}, ts=tk.z(3))]
    iid, sid = _outside(conn, tmp_path, monkeypatch, rows)
    monkeypatch.setattr(sessionchat, "_statusline_mtime", lambda s, base=None: None)
    assert "값 파일이 없다" not in _text(_flow(conn, iid, [_row(sid, "busy")]))
    assert "값 파일이 없다" in _text(_flow(conn, iid, [_row(sid, "busy", kind="bg")]))   # 백그라운드 세션은 전처럼 알린다


# ── 소켓 글 받기 설정 ───────────────────────────────────────────────────────────

def test_inbound_ok_reads_the_settings_file_and_remembers_it_by_mtime(tmp_path, monkeypatch):
    import claudedirs
    import os
    monkeypatch.setattr(sessionchat, "inbound_ok", REAL_INBOUND_OK)
    monkeypatch.setattr(claudedirs, "sub", lambda name: str(tmp_path / name))
    monkeypatch.setattr(sessionchat, "_INBOUND", {})
    f = tmp_path / "settings.json"
    assert sessionchat.inbound_ok() is False                         # 파일이 없다
    f.write_text(json.dumps({"crossSessionInbound": "accept"}))
    assert sessionchat.inbound_ok() is True
    f.write_text(json.dumps({"crossSessionInbound": "ask"}))
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000_000))
    assert sessionchat.inbound_ok() is False                         # 바뀐 파일을 다시 읽는다
    f.write_text("{깨짐")
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000_000))
    assert sessionchat.inbound_ok() is False
    f.write_text(json.dumps(["accept"]))
    os.utime(f, ns=(f.stat().st_atime_ns, f.stat().st_mtime_ns + 5_000_000_000))
    assert sessionchat.inbound_ok() is False
