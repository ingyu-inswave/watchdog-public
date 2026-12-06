"""대화 목록 조각(`/sessions/talk`)과 옛 대화 보기 주소 — 이슈 #2348 판 1, #2417 판단 4·5.

자료 층(`rows`·`gone` …)은 `test_talklist.py` 가 잰다. 여기서는 옛 대화 주소가 어디로 302 하는지, 행·묶음·쪽·빈 상태·끝 줄의 글과 주소,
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


# ── 옛 대화 보기 주소(이슈 #2417 판단 4) ──

@pytest.mark.parametrize("q,loc", [
    ({"view": ["talk"]}, "/issues"),
    ({"view": ["talk"], "q": ["2348"], "p": ["2"]}, "/issues?q=2348"),
    ({"q": ["머지 큐"]}, "/issues?q=%EB%A8%B8%EC%A7%80%20%ED%81%90"),
    ({}, None), ({"view": ["rounds"]}, None), ({"s": ["abcd1234"]}, None),
    ({"more": ["1"]}, None), ({"step": ["x"]}, None), ({"view": ["rounds"], "q": ["x"]}, None),
])
def test_legacy_talk_addresses_redirect_to_issues(q, loc):
    assert talklist.legacy_redirect(q) == loc


# ── 행·묶음 ──

def test_talk_view_rows_link_to_talk_face(fake_rows):
    html = talklist.render_list({}, now=NOW)
    assert f'href="/issues/101/talk#s-{_sid(101)[:8]}"' in html
    assert "#101" in _text(html) and "답 기다리는 일" in _text(html)
    assert 'data-tl-info="/issues/101"' in html
    assert len(_rows(html)) == 5                    # 이슈 하나 = 한 줄(이슈 없는 세션은 행이 아니다)


def test_rows_carry_no_terminal_link(conn, monkeypatch):
    """대화 목록 행은 웹 터미널 주소(`data-tl-term`)를 싣지 않는다(이슈 #2395) — bg id 가 있는 회차도."""
    conn.execute("INSERT INTO issue(id, title, created, updated) VALUES (?,?,?,?)",
                 (301, "bg 있음", "2026-11-01T00:00:00", "2026-11-01T00:00:00"))
    sid = "abcdef12-1111-4222-8333-444444444444"
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,?)", (301, "i301", sid, "2026-12-01T09:00:00", "11112222", "launch"))
    conn.commit()
    _fake(monkeypatch, [{"iid": 301, "group": "work"}], {sid})
    html = talklist.render_list({}, now=NOW)
    assert 'data-iid="301"' in html and "data-tl-term" not in html and "cc-11112222" not in html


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
    assert "view=talk" not in html and 'href="/issues" data-tl-clear' in html          # 옛 대화 보기 주소를 걷었다(#2417)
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


# ── 메뉴 시트 꼴(이슈 #2417 판단 6·26 — 이슈 목록 행의 내 차례 → 진행 중) ──

def _cell(name):
    return {"name": name, "state": "idle", "word": "없음"}


def _frow(iid, bucket, title="일", status="구현 · 답 기다림 3분"):
    return {"iid": iid, "title": title, "bucket": bucket, "status": status, "free": iid is None,
            "slices": [_cell(n) for n in ("계획", "구현", "검증", "리포트", "닫기")], "arcs": None,
            "arcs_none": "머지 축 없음", "center": "w" if bucket == "me" else "",
            # 진짜 `flow.collect(done_facts=False)` 행처럼 회차 자리 없는 대화 주소를 단다(리뷰 지적 — 이 키가 없으면
            # 「사실의 sid8 이 먼저」를 못 잰다)
            "talk_href": f"/issues/{iid}/talk" if iid else ""}


def _fake_flow(monkeypatch, out, seen=None):
    import flow

    def collect(conn, **kw):
        if seen is not None:
            seen.update(kw)
        return {"issues": [], "notes": [], "stale": ""}

    def rows(**got):
        assert "notes" not in got and "stale" not in got           # 알림 둘은 `rows` 재료가 아니다
        return out
    monkeypatch.setattr(flow, "collect", collect)
    monkeypatch.setattr(flow, "rows", rows)


def test_menu_top_rows_come_from_flow_rows_me_then_run(monkeypatch):
    seen = {}
    _fake_flow(monkeypatch, [_frow(1745, "me"), _frow(2294, "me"), _frow(20002, "run", status="구현 · 도는 중"),
                             _frow(2417, "run"), _frow(2400, "done"), _frow(2401, "wait")], seen)
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert re.findall(r'data-iid="(\d+)"', html) == ["1745", "2294", "20002"]
    assert html.count('nw-k st-warn">내 차례<') == 2 and html.count('nw-k st-acc">진행 중<') == 1
    assert "tl-g-me" in html and "tl-g-run" in html and "wf-ring" in html
    assert "도는 중" in _text(html) and "구현 · 도는 중" not in _text(html)     # 둘째 줄은 단계 뒤 글
    assert "나를 기다림" not in html and "일하는 중" not in html and "sl-sec" not in html
    assert 'href="/issues"' in html and "이슈에서 모두 보기" in _text(html)        # 끝 줄은 이슈 목록으로(판단 26)
    assert seen.get("branches") is False and not seen.get("done_facts")        # 브랜치 조회·끝난 행 재료는 안 모은다
    assert len(_rows(talklist.render_list({"top": ["1"]}, now=NOW))) == 1


def test_menu_top_skips_issueless_rows_and_carries_talk_href_and_mine(conn, monkeypatch):
    _add(conn, 301, "답 기다리는 일")
    _add(conn, 302, "도는 일", sid="")
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,updated)"
                 " VALUES (301,?,?,?,?,?,?)", (_sid(301), "m1", "say", "<b>됐나?</b>", "2026-12-02T10:00:00",
                                              "2026-12-02T10:00:00"))
    conn.commit()
    _fake_flow(monkeypatch, [_frow(None, "me", title="이슈 없는 세션"), _frow(301, "me", title="<i>답</i>"),
                             _frow(302, "run")])
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert re.findall(r'data-iid="(\d+)"', html) == ["301", "302"] and "이슈 없는 세션" not in html
    assert f'href="/issues/301/talk#s-{_sid(301)[:8]}"' in html and 'href="/issues/302/talk"' in html
    assert 'data-tl-info="/issues/301"' in html
    assert "나: &lt;b&gt;됐나?&lt;/b&gt;" in html and "<b>됐나" not in html
    assert "&lt;i&gt;답&lt;/i&gt;" in html and html.count('class="tl-s"') == 1


def test_menu_top_without_rows_keeps_all_link(monkeypatch):
    _fake_flow(monkeypatch, [_frow(2400, "done")])
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert _rows(html) == [] and "이슈에서 모두 보기" in html


def test_menu_top_says_failure_as_a_fragment_alert(monkeypatch):
    import flow

    def boom(conn, **kw):
        raise RuntimeError("db 잠김")
    monkeypatch.setattr(flow, "collect", boom)
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert "대화 목록을 만들 수 없다" in html and "db 잠김" in html and "<html" not in html


def test_top_out_of_range_is_the_plain_fragment(fake_rows):
    assert len(_rows(talklist.render_list({"top": ["9"]}, now=NOW))) > 3        # 범위 밖은 보통 조각


# ── 세션 목록 캐시가 아직 없을 때(첫 기동) ──

def test_talk_view_pending_cache(conn, monkeypatch):
    _add(conn, 201, "끝난 일")
    conn.commit()
    _fake(monkeypatch, [], {_sid(201)}, stale=sessionlist.PENDING)
    html = talklist.render_list({}, now=NOW)
    assert "세션 상태를 모으는 중이다" in html and "data-pending" in html
    assert len(_rows(html)) == 1 and "tl-g-ended" in html          # 판정이 없으면 기록 남은 이슈는 끝남으로 선다


# ── 펼침 판 부품(대화 면 머리가 쓴다) ──

def test_view_parts_are_gone():                     # 「대화 · 세션별」 보기 나눔과 대화 보기 화면은 걷었다(#2417 판단 4·5)
    for name in ("view_of", "seg", "VIEWS", "render_view", "TITLE"):
        assert not hasattr(talklist, name), name
    assert (talklist.ALL_LABEL, talklist.ALL_HREF) == ("이슈에서 모두 보기", "/issues")


def test_panel_parts(fake_rows):
    html = talklist.panel("도는", talklist.render_list({"q": ["도는"]}, now=NOW))
    assert 'id="tl"' in html and 'data-src="/sessions/talk"' in html
    assert "data-tl-q" in html and 'value="도는"' in html and "data-tl-list" in html and len(_rows(html)) == 2


def test_filter_input_is_escaped():
    html = talklist.panel('"><b>', "")
    assert 'value="&quot;&gt;&lt;b&gt;"' in html


def test_icons_exist():
    names = set(open("assets/msr-icons.txt", encoding="utf-8").read().split())
    for _w, icon, _t in talklist.GROUP_WORD.values():
        assert icon in names, icon
    assert {"forum", "chevron_right", "expand_more", "filter_list", "hourglass_top", "article"} <= names


# ── 콘솔 라우트 ──

def test_console_routes(monkeypatch):
    from helpers import LiveConsole
    _fake(monkeypatch, [], set())               # 세션별 보기는 완전한 행을 그리므로 판정은 비워 둔다 — 보기 가름만 잰다
    with LiveConsole() as lc:
        code, body = lc.get("/sessions")
        assert code == 200 and 'id="sl"' in body and 'id="tl"' not in body      # 맨 /sessions 는 세션별(#2417 판단 5)
        assert "tl-seg" not in body and "view=talk" not in body
        code, body = lc.get("/sessions?view=rounds")
        assert code == 200 and 'id="sl"' in body and "tl-seg" not in body
        code, loc, _b = lc.get_raw("/sessions?view=talk&q=2348&p=2")
        assert (code, loc) == (302, "/issues?q=2348")                          # 옛 대화 보기 주소(판단 4)
        code, loc, _b = lc.get_raw("/sessions?q=x")
        assert (code, loc) == (302, "/issues?q=x")
        code, body = lc.get("/sessions?s=abcd1234")
        assert code == 200 and 'id="sl"' in body                  # 옛 주소는 개인 모드에서도 세션별
        code, body = lc.get("/sessions?more=1")
        assert code == 200 and 'id="sl"' in body
        code, body = lc.get("/sessions/talk?top=3")
        assert code == 200 and "<html" not in body and "이슈에서 모두 보기" in body


# ── 스크립트 계약(동작은 눈 게이트가 잰다) ──

def test_js_contract():
    js = ui.TALKLIST_JS
    for s in ("window.WDTalk", "mount", "data-tl-q", "data-tl-list", "data-tl-more", "data-tl-clear", "data-pending",
              "esqSheet.open", "pointer:coarse", "navigator.vibrate", "대화 면", "정보 면"):
        assert s in js, s
    assert "tlTerm" not in js                                            # 시트의 웹 터미널 줄은 걷었다(#2395)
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
