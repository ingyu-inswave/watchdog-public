"""`/sessions` 의 「대화」 보기와 목록 조각(`/sessions/talk`) — 이슈 #2348 판 1.

자료 층(`rows`·`gone` …)은 `test_talklist.py` 가 잰다. 여기서는 어느 보기로 서는지, 행·묶음·쪽·빈 상태·끝 줄의 글과 주소,
세션 목록 캐시가 아직 없을 때, 콘솔 라우트를 잰다. 세션 목록(판정)은 `sessionlist._assembled` 를 대역으로 갈아 끼운다.
"""
import re

import pytest

import console
import sessionlist
import talklist
import tracker
import transcript
import ui

NOW = None


def _sid(n):
    return f"{n:08d}-1111-4222-8333-444444444444"


def _add(conn, iid, title, created="2026-12-01T09:00:00", sid=None):
    conn.execute("INSERT INTO issue(id, title, created, updated) VALUES (?,?,?,?)",
                 (iid, title, "2026-11-01T00:00:00", "2026-11-01T00:00:00"))
    sid = _sid(iid) if sid is None else sid
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,?)", (iid, f"i{iid}", sid, created, sid[:8] or "x" * 8, "launch"))
    return sid


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _fake(monkeypatch, sl_rows, have, stale=""):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, *, wait=True: ((sl_rows, [], 0), stale))
    monkeypatch.setattr(transcript, "sid_names", lambda ttl=60: frozenset(have))


@pytest.fixture
def fake_rows(conn, monkeypatch):
    """나를 기다림 101 · 일하는 중 102·103 · 그 밖 201·202(기록 남음) · 이슈 없는 세션 한 줄."""
    for iid, title in ((101, "답 기다리는 일"), (102, "도는 일 하나"), (103, "도는 일 둘"), (201, "끝난 일 하나"), (202, "끝난 일 둘")):
        _add(conn, iid, title)
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,updated)"
                 " VALUES (101,?,?,?,?,?,?)", (_sid(101), "m1", "say", "답 왔나?", "2026-12-02T10:00:00", "2026-12-02T10:00:00"))
    conn.commit()
    sl_rows = [{"iid": 101, "group": "wait"}, {"iid": 102, "group": "work"}, {"iid": 103, "group": "work"},
               {"iid": 201, "group": "ended"}, {"iid": None, "group": "work"}]
    _fake(monkeypatch, sl_rows, {_sid(i) for i in (101, 102, 103, 201, 202)})


@pytest.fixture
def fake_rows_40(conn, monkeypatch):
    for iid in range(200, 240):
        _add(conn, iid, f"끝난 일 {iid}")
    conn.commit()
    _fake(monkeypatch, [], {_sid(i) for i in range(200, 240)})


def _rows(html):
    return re.findall(r'<a class="tl-row tl-g-', html)


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ── 어느 보기로 서나 ──

def test_bare_sessions_personal_is_talk():
    assert talklist.view_of({}, team=False) == "talk"


def test_bare_sessions_team_is_rounds():
    assert talklist.view_of({}, team=True) == "rounds"


def test_old_query_goes_rounds():                   # 결정 답 뒤 돌아오는 길(`decisions.py`·`sessionlist.handle_launch`)
    for q in ({"s": ["abcd1234"]}, {"more": ["1"]}, {"view": ["rounds"]}, {"step": ["0"]}):
        assert talklist.view_of(q, team=False) == "rounds"
    assert talklist.view_of({"view": ["talk"]}, team=True) == "talk"
    assert talklist.view_of({"more": [""]}, team=False) == "talk"


# ── 행·묶음 ──

def test_talk_view_rows_link_to_talk_face(fake_rows):
    html = talklist.render_list({}, now=NOW)
    assert f'href="/issues/101/talk#s-{_sid(101)[:8]}"' in html
    assert "#101" in _text(html) and "답 기다리는 일" in _text(html)
    assert 'data-tl-info="/issues/101"' in html
    assert len(_rows(html)) == 5                    # 이슈 하나 = 한 줄(이슈 없는 세션은 행이 아니다)


def test_terminal_link_uses_bg_id_not_claude_sid(conn, monkeypatch):
    """터미널 링크는 가장 나중 세션의 `bg_id` 로 짓는다 — `claude_sid` 앞 여덟 자는 터미널 id 가 아니다.
    bg_id 가 빈(옛 tmux) 회차는 sid 앞 여덟 자가 bg id 꼴이어도 터미널 행동이 없다."""
    for iid, title in ((301, "bg 있음"), (302, "bg 빔")):
        conn.execute("INSERT INTO issue(id, title, created, updated) VALUES (?,?,?,?)",
                     (iid, title, "2026-11-01T00:00:00", "2026-11-01T00:00:00"))
    sid = "abcdef12-1111-4222-8333-444444444444"
    for iid, bg in ((301, "11112222"), (302, "")):
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                     " VALUES (?,?,?,?,?,?)", (iid, f"i{iid}", sid, "2026-12-01T09:00:00", bg, "launch"))
    conn.commit()
    _fake(monkeypatch, [{"iid": 301, "group": "work"}, {"iid": 302, "group": "work"}], {sid})
    html = talklist.render_list({}, now=NOW, ttyd_base="http://t")
    row301 = html[html.index('data-iid="301"'):html.index('data-iid="302"')]
    row302 = html[html.index('data-iid="302"'):]
    assert "data-tl-term=" in row301 and "cc-11112222" in row301 and "cc-abcdef12" not in html
    assert "data-tl-term" not in row302


def test_talk_view_group_heads_and_counts(fake_rows):
    t = _text(talklist.render_list({}, now=NOW))
    assert "나를 기다림 1" in t and "일하는 중 2" in t and "그 밖 2" in t
    assert t.index("나를 기다림") < t.index("일하는 중") < t.index("그 밖")


def test_row_tail_state_word_sessions_and_mine(fake_rows):
    html = talklist.render_list({}, now=NOW)
    row = html[html.index('data-iid="101"'):html.index('data-iid="102"')]
    assert "나를 기다림" in row and "세션 1" in row and "나: 답 왔나?" in row and "contact_support" in row
    assert "tl-s" not in html[html.index('data-iid="102"'):html.index('data-iid="103"')]      # 보낸 글이 없으면 셋째 칸 없음


def test_rest_paged_30(fake_rows_40):
    first = talklist.render_list({}, now=NOW)
    assert len(_rows(first)) == 30 and "data-tl-more" in first and 'data-p="1"' in first
    assert "그 밖 40" in _text(first)
    second = talklist.render_list({"p": ["1"]}, now=NOW)
    assert len(_rows(second)) == 10 and "data-tl-more" not in second and "sl-sec" not in second


def test_bad_page_is_first_page(fake_rows_40):
    assert len(_rows(talklist.render_list({"p": ["x"]}, now=NOW))) == 30


# ── 거르기·빈 상태 ──

def test_filter_narrows(fake_rows):
    html = talklist.render_list({"q": ["도는"]}, now=NOW)
    assert len(_rows(html)) == 2 and "그 밖" not in _text(html)


def test_empty_filter_echoes_value(fake_rows):      # 판단 77
    html = talklist.render_list({"q": ["9999"]}, now=NOW)
    assert "「9999」에 맞는 대화가 없다" in _text(html) and "거르기 지우기" in html and "data-tl-clear" in html
    assert "<script" not in talklist.render_list({"q": ["<script>x"]}, now=NOW)         # 되울림은 이스케이프


def test_empty_filter_gone_issue(conn, fake_rows):  # 판단 80 — 세션은 있었는데 기록이 지워진 이슈
    _add(conn, 104, "지워진 기록", created="2026-11-01T08:00:00", sid=_sid(104))
    conn.commit()
    t = _text(talklist.render_list({"q": ["104"]}, now=NOW))
    assert "#104 은 보관 기간이 지나 대화가 없다 (마지막 세션 11-01)" in t and "#104 정보 면 열기" in t
    assert 'href="/issues/104"' in talklist.render_list({"q": ["104"]}, now=NOW)


def test_end_line_dropped_count(conn, fake_rows_40):     # 판단 80 — 마지막 쪽에서만
    _add(conn, 300, "지워진 기록", created="2026-11-01T08:00:00", sid=_sid(300))
    conn.commit()
    first = talklist.render_list({}, now=NOW)
    assert "싣지 않았다" not in first
    last = talklist.render_list({"p": ["1"]}, now=NOW)
    assert "여기까지다. 보관 기간이 지나 대화가 없는 이슈 1개는 싣지 않았다" in _text(last)
    assert 'href="/issues"' in last and "이슈에서 찾기" in last


def test_orphan_line_links_rounds(fake_rows):
    html = talklist.render_list({}, now=NOW)
    assert "이슈 없는 세션 — 세션별 보기에서" in _text(html) and 'href="/sessions?view=rounds"' in html


def test_no_orphan_line_without_orphans(conn, monkeypatch):
    _add(conn, 201, "끝난 일")
    conn.commit()
    _fake(monkeypatch, [], {_sid(201)})
    assert "이슈 없는 세션" not in talklist.render_list({}, now=NOW)


# ── 메뉴 시트 꼴 ──

def test_top3_sheet_fragment(conn, fake_rows, monkeypatch):
    for iid in (111, 112):
        _add(conn, iid, f"더 도는 일 {iid}")
    conn.commit()
    sl_rows = [{"iid": 101, "group": "wait"}, {"iid": 102, "group": "work"}, {"iid": 103, "group": "work"},
               {"iid": 111, "group": "work"}, {"iid": 112, "group": "work"}, {"iid": 201, "group": "ended"}]
    _fake(monkeypatch, sl_rows, {_sid(i) for i in (101, 102, 103, 111, 112, 201)})
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert len(_rows(html)) == 3 and "sl-sec" not in html and "나를 기다림 1" not in _text(html)
    assert 'data-iid="101"' in html and 'data-iid="201"' not in html     # 나를 기다림이 먼저, 끝난 것은 안 선다
    assert 'href="/sessions"' in html and "대화 모두 보기" in _text(html)
    assert len(_rows(talklist.render_list({"top": ["1"]}, now=NOW))) == 1
    assert len(_rows(talklist.render_list({"top": ["9"]}, now=NOW))) > 3        # 범위 밖은 보통 조각


def test_top_without_busy_rows_keeps_all_link(conn, monkeypatch):
    _add(conn, 201, "끝난 일")
    conn.commit()
    _fake(monkeypatch, [], {_sid(201)})
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert _rows(html) == [] and "대화 모두 보기" in html


# ── 세션 목록 캐시가 아직 없을 때(첫 기동) ──

def test_talk_view_pending_cache(conn, monkeypatch):
    _add(conn, 201, "끝난 일")
    conn.commit()
    _fake(monkeypatch, [], {_sid(201)}, stale=sessionlist.PENDING)
    html = talklist.render_list({}, now=NOW)
    assert "세션 상태를 모으는 중이다" in html and "data-pending" in html
    assert len(_rows(html)) == 1 and "tl-g-ended" in html          # 판정이 없으면 기록 남은 이슈는 끝남으로 선다


# ── 보기 나눔·화면 ──

def test_seg_marks_current():
    t = talklist.seg("talk")
    assert t.count('aria-current="page"') == 1 and 'href="/sessions?view=talk" aria-current="page"' in t
    assert 'href="/sessions?view=rounds"' in t and "대화" in t and "세션별" in t
    r = talklist.seg("rounds")
    assert 'href="/sessions?view=rounds" aria-current="page"' in r and 'view=talk" aria-current' not in r


def test_rounds_page_carries_seg(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, *, wait=True: (([], [], 0), ""))
    html = sessionlist.render_page("tok", {})
    assert 'class="chips tl-seg"' in html and 'view=rounds" aria-current="page"' in html and 'id="sl"' in html


def test_render_view_page(fake_rows):
    html = talklist.render_view("tok", {"q": ["도는"]}, now=NOW)
    assert "<title>관제소 · 대화</title>" in html and 'id="tl"' in html and 'data-src="/sessions/talk"' in html
    assert "data-tl-q" in html and 'value="도는"' in html and "data-tl-list" in html
    assert ui.TALKLIST_JS in html and len(_rows(html)) == 2
    assert 'view=talk" aria-current="page"' in html


def test_filter_input_is_escaped(fake_rows):
    html = talklist.render_view("tok", {"q": ['"><b>']}, now=NOW)
    assert 'value="&quot;&gt;&lt;b&gt;"' in html


def test_icons_exist():
    names = set(open("assets/msr-icons.txt", encoding="utf-8").read().split())
    for _w, icon, _t in talklist.GROUP_WORD.values():
        assert icon in names, icon
    assert {"forum", "chevron_right", "expand_more", "filter_list", "hourglass_top", "article", "terminal"} <= names


# ── 콘솔 라우트 ──

def test_console_routes(monkeypatch):
    from helpers import LiveConsole
    _fake(monkeypatch, [], set())               # 세션별 보기는 완전한 행을 그리므로 판정은 비워 둔다 — 보기 가름만 잰다
    with LiveConsole() as lc:
        code, body = lc.get("/sessions")
        assert code == 200 and 'id="tl"' in body and 'id="sl"' not in body
        code, body = lc.get("/sessions?view=rounds")
        assert code == 200 and 'id="sl"' in body and 'class="chips tl-seg"' in body
        code, body = lc.get("/sessions?s=abcd1234")
        assert code == 200 and 'id="sl"' in body                  # 옛 주소는 개인 모드에서도 세션별
        code, body = lc.get("/sessions?more=1")
        assert code == 200 and 'id="sl"' in body
        code, body = lc.get("/sessions/talk?top=3")
        assert code == 200 and "<html" not in body and "대화 모두 보기" in body


def test_console_decides_view_by_mode():
    """팀 콘솔은 로그인 문 뒤라 라이브로 못 잰다 — 가름이 `config.is_team()` 에서 오는지만 글로 짚는다(보기 가름 자체는 `view_of`)."""
    import pathlib
    src = pathlib.Path(console.__file__).read_text(encoding="utf-8")
    assert 'talklist.view_of(q, team=config.is_team()) == "talk"' in src


# ── 스크립트 계약(동작은 눈 게이트가 잰다) ──

def test_js_contract():
    js = ui.TALKLIST_JS
    for s in ("window.WDTalk", "mount", "data-tl-q", "data-tl-list", "data-tl-more", "data-tl-clear", "data-pending",
              "esqSheet.open", "pointer:coarse", "navigator.vibrate", "대화 면", "정보 면", "터미널"):
        assert s in js, s
    assert "HOLD_MS = 500" in js and "MOVE_PX = 8" in js and "BUZZ_MS = 10" in js and "WAIT_MS = 250" in js
    assert "'/sessions" not in js and '"/sessions' not in js            # 주소는 서버가 그린 data-src·href 에서 읽는다(경로 접두 글자 없음)


def test_js_parses():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    r = subprocess.run([node, "--check", "web/talklist.js"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
