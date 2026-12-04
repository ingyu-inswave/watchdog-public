import re

import executor
import sessionchat
import sessionchat_data as sd
import transcript_data as td
from transcript_data import T


def _team(monkeypatch, rows, status="busy", gap=0, live=True, received=""):
    text = td.lines(rows)
    monkeypatch.setattr(sessionchat, "_team", lambda: True)
    monkeypatch.setattr(sessionchat, "_check_sid_team", lambda conn, iid, sid: ({sid: {}}, None))
    monkeypatch.setattr(sessionchat, "_team_status",
                        lambda conn, sid: {"live": live, "status": status, "state": "", "received": received})
    monkeypatch.setattr(sessionchat.transcript, "mirror", lambda sid: (text, len(text), gap))


def _frag(conn):
    return sessionchat.render_fragment(conn, 1, sd.SID, token="tok", agents=None, now=sd.NOW, path_for=lambda sid: None)


def _stamp(html):
    return re.search(r'data-stamp="([^"]*)"', html).group(1)


def test_team_every_matches_the_executor_beat():
    assert sessionchat.TEAM_EVERY_S == executor.BEAT_SEC


def test_team_fragment_draws_the_same_now_line_and_says_every(conn, monkeypatch):
    _team(monkeypatch, [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(2))])
    code, html = _frag(conn)
    assert code == 200 and 'data-wait="0"' in html and "sleep 8" in html and "15초마다" in html and "권한 창" not in html


def test_team_fragment_with_mirror_gap_draws(conn, monkeypatch):
    _team(monkeypatch, [td.answer("꼬리만")], status="idle", gap=1)
    code, html = _frag(conn)
    assert code == 200 and "꼬리만" in html


def test_team_stamp_moves_with_team_status_liveness_and_received(conn, monkeypatch):
    rows = [td.turn_user("일", "p1", ts=T(1)), td.answer("답", ts=T(2))]
    _team(monkeypatch, rows, status="busy")
    busy = _stamp(_frag(conn)[1])
    _team(monkeypatch, rows, status="idle")
    idle = _stamp(_frag(conn)[1])
    _team(monkeypatch, rows, status="idle", live=False)
    gone = _stamp(_frag(conn)[1])
    _team(monkeypatch, rows, status="idle", received="2026-09-25 11:30:05")
    later = _stamp(_frag(conn)[1])
    assert len({busy, idle, gone, later}) == 4


def test_team_stamp_moves_with_the_mirror_end_and_gap(conn, monkeypatch):
    rows = [td.turn_user("일", "p1", ts=T(1)), td.answer("답", ts=T(2))]
    _team(monkeypatch, rows, status="idle")
    base = _stamp(_frag(conn)[1])
    _team(monkeypatch, rows + [td.answer("한 줄 더", ts=T(3))], status="idle")
    longer = _stamp(_frag(conn)[1])
    _team(monkeypatch, rows, status="idle", gap=1)
    gapped = _stamp(_frag(conn)[1])
    assert len({base, longer, gapped}) == 3


ASK = {"questions": [{"header": "A/B 선택", "question": "A와 B 중?", "multiSelect": True,
                      "options": [{"label": "A (Recommended)", "description": "a"}, {"label": "B", "description": "b"}]}]}


def test_team_card_stays_a_view(conn, monkeypatch):
    """설계 5.13 — 팀 모드는 조작 손잡이를 그리지 않는다. 카드는 판 1 보기 그대로(보기 `disabled`, 알림 줄 `CARD_NOTE_TERM`,
    [답하기] 터미널 길)이고 「다른 답」·「하나도 안 고름」·[답 보내기]·[끄고 답 보내기]·[멈춤]이 없다."""
    _team(monkeypatch, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))], status="waiting")
    code, html = _frag(conn)
    mid = html[html.index('class="sc-mid"'):]
    assert code == 200 and 'class="cq"' in mid and sessionchat.CARD_NOTE_TERM in mid
    assert 'data-act="answer"' not in html and 'data-act="answer-kill"' not in html and 'data-act="stop"' not in html
    assert 'value="A (Recommended)" disabled' in mid and "disabled" in mid
    assert "__other" not in mid and "__none" not in mid and sessionchat.CARD_PICK_TERM in mid
