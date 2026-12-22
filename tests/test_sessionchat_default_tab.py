"""이슈 작성칸의 기본 탭과 흐름 상세 패널(이슈 #1181 → #2245).

산 세션 판단(`sessionchat.live_sid` — 살아 있는 목록 행에 pid)은 그대로 산다. 세션에 보내기는 대화 면
(`/issues/<id>/talk`, 이슈 #2245)으로 옮겨, 정보 면 작성칸은 기록이 늘 첫 탭이고 흐름 패널은 기록 칸 하나다. 세션
행이 있으면 둘 다 그 위에 「대화 열기」 한 줄이 선다."""
import re

import pytest
from helpers import LiveConsole

import console
import flow
import flow_view as fv
import issues
import sessionchat
import sessionchat_data as sd
import sessionlist as sl
import tracker
import ui


@pytest.fixture
def no_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _issue(claude_sid=sd.SID):
    conn = tracker.connect()
    try:
        return sd.issue_with_session(conn, claude_sid=claude_sid)
    finally:
        conn.close()


def _first_pane(html, name):
    """작성칸 첫 탭 — 라디오 `<name>-1` 이 checked 이고 pane `cp1` 의 종류(`cp-<종류>`)를 돌려준다."""
    assert re.search(rf'<input type="radio" class="ctab" name="{name}" id="{name}-1" checked', html)
    m = re.search(r'<div class="cpane cp1 cp-(\w+)"', html)
    return m.group(1) if m else None


def _panel(iid, agents):
    code, h = fv.render_panel("TOK", iid, agents=agents)
    assert code == 200
    return h


# ── 산 세션 판단 ──────────────────────────────────────────────────────────────

def test_live_sid_needs_a_pid_in_the_live_list():
    rows = [{"claude_sid": sd.SID, "bg_id": sd.BG, "tmux": "x"}]
    assert sessionchat.live_sid(rows, sd.live()) == sd.SID
    assert sessionchat.live_sid(rows, sd.live(pid="")) == ""          # 목록에 있어도 pid 가 없으면 멈춘 세션
    assert sessionchat.live_sid(rows, {}) == ""
    assert sessionchat.live_sid(rows, None) == ""                     # 조회 실패는 「없다」로 접는다
    assert sessionchat.live_sid([], sd.live()) == ""


# ── 작성칸 — 기록이 늘 첫 탭, 세션이 있으면 대화 면 줄(이슈 #2245) ────────────────────────────────────

def _detail(iid, agents):
    code, html = issues.render_issue_detail("tok", iid, agents=agents)
    assert code == 200
    return html


@pytest.mark.parametrize("agents", [sd.live(), {}, None])
def test_record_is_always_the_first_tab_on_both_places(no_sessions, agents):
    """산 세션이 있어도 없어도 작성칸 기본은 기록이다 — 세션에 보내기 탭은 대화 면으로 옮겼다. 흐름 상세 패널은 탭 없이
    기록 칸 하나다."""
    iid = _issue()
    h = _detail(iid, agents)
    assert _first_pane(h, f"ctab{iid}") == "log"
    assert re.findall(rf'<label for="ctab{iid}-\d">([^<]+)</label>', h) == ["댓글·결정 기록", "후속 등록"]
    assert "cp-send" not in h and 'id="sessionchat"' not in h and ui.SESSIONCHAT_JS not in h
    p = _panel(iid, agents)
    assert 'class="composer"' not in p and 'id="sessionchat"' not in p
    assert p.count('<form class="wf-plog"') == 1


def test_a_session_puts_the_talk_face_line_in_the_record_box(no_sessions):
    """세션 행이 있으면 정보 면 작성칸의 글 칸 아래에 「대화 열기」 한 줄(이슈 #20621 답 12), 흐름 동작 판에는 같은 표지가 숨어 선다(줄은 「대화 열기」가 맡는다,
    이슈 #20145) — `data-live` 는 산 세션 판단(`talkview.face_live`)이고 화면 마킹이 읽는다. 세션 행이 없으면 둘 다 없다(판단 26)."""
    iid = _issue()
    go = f'<p class="tk-go" data-iid="{iid}" data-live='
    link = f'href="/issues/{iid}/talk">'
    h = _detail(iid, sd.live())
    at = h.index(go + '"1">')
    field = h.index("data-wd-compose")
    assert h.index('<div class="composer"') < field < at < h.index(link, at) < h.index("</p>", at) and "대화 열기" in h[at:h.index("</p>", at)]
    mark = f'<span class="tk-go" data-iid="{iid}" data-live="%d" hidden></span>'
    assert go + '"0">' in _detail(iid, {}) and mark % 1 in _panel(iid, sd.live()) and mark % 0 in _panel(iid, {})
    conn = tracker.connect()
    try:
        bare = tracker.create(conn, "세션 없는 이슈", size="M")
    finally:
        conn.close()
    assert "tk-go" not in _detail(bare, sd.live()) and "tk-go" not in _panel(bare, sd.live())


def test_panel_route_passes_the_live_list(monkeypatch, no_sessions):
    iid = _issue()
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    with LiveConsole() as c:
        s, body = c.get(f"/issues/{iid}/panel")
    assert s == 200 and f'<span class="tk-go" data-iid="{iid}" data-live="1" hidden>' in body


def test_issues_page_no_longer_preloads_the_chat_script(monkeypatch):
    """패널에 세션 대화가 없어 /issues 가 sessionchat.js 를 미리 싣지 않는다 — flow.js 도 `scBind` 를 부르지 않는다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: ([], [], ""))
    h = fv.render_page("TOK")
    assert ui.SESSIONCHAT_JS not in h and f"<script>{ui.FLOW_JS}</script>" in h
    assert "scBind" not in ui.FLOW_JS and "#sessionchat" not in ui.FLOW_JS


# ── 스크립트 ─────────────────────────────────────────────────────────────────

def test_sessionchat_js_exposes_bind_per_root():
    """대화 면 뿌리(`#sessionchat.talk`)는 실린 자리에서 바로 묶는다."""
    js = ui.SESSIONCHAT_JS
    assert "window.scBind = bind;" in js
    assert "function bind(root){" in js and "root.dataset.ready" in js
    assert "document.getElementById('sessionchat')" in js           # 전체 화면은 실린 자리에서 바로 묶는다
    assert "root.isConnected" in js                                   # 떨어진 패널 뿌리는 다시 받기를 멈춘다
