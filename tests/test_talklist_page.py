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


@pytest.fixture(autouse=True)
def _fresh_pin_memo():
    """펼침 판 고정 행 기억(`talklist._PIN_MEMO`)은 시험마다 비운다 — 앞 시험의 행이 같은 서명으로 새지 않게."""
    talklist._PIN_MEMO.clear()
    yield
    talklist._PIN_MEMO.clear()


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
    assert 'data-tl-info="/issues/101#info"' in html
    assert len(_rows(html)) == 5                    # 이슈 하나 = 한 줄(이슈 없는 세션은 행이 아니다)


def test_working_rows_stand_still_with_the_shape_of_their_state(conn, monkeypatch):
    """일하는 중 행의 점(이슈 #20026) — 세션 목록의 판정을 그대로 읽고, 「N분 전 값」 칩이 서면 모두 흐린 빈 고리다."""
    for iid in (102, 103):
        _add(conn, iid, f"도는 일 {iid}")
    conn.commit()
    sl_rows = [{"iid": 102, "group": "work", "kind": "working"}, {"iid": 103, "group": "work", "kind": "quiet"}]

    def marks():
        html = talklist.render_list({}, now=NOW)
        return dict(re.findall(r'data-iid="(\d+)"[^>]*><span class="tl-ic"><i class="([^"]+)"', html)), _text(html)
    _fake(monkeypatch, sl_rows, set())
    got, t = marks()
    assert got == {"102": "mk ok", "103": "mk ink open"} and "일하는 중 2" in t and "조용함 · 세션 1" in t
    _fake(monkeypatch, sl_rows, set(), stale=sessionlist.stale_note(90, ""))
    assert marks()[0] == {"102": "mk open", "103": "mk open"}
    assert "tl-spin" not in ui.CSS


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
    # 공용 0건 줄(`ui.filter_zero`, 이슈 #20007 판 3) — 「거르기 지우기」 대신 「통합 검색에서 「q」 찾기」(지우기는 칸 안 단추·Esc)
    assert "「9999」에 맞는 대화가 없다" in _text(html) and "통합 검색에서 「9999」 찾기" in html and 'data-sw-q="9999"' in html
    assert "data-tl-clear" not in html and "거르기 지우기" not in html
    assert "view=talk" not in html                                                   # 옛 대화 보기 주소를 걷었다(#2417)
    assert html.startswith('<i hidden data-wd-total="0" data-q="9999"></i>')       # 칸 안 「대화 0건」 표지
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


_LEAD = {"me": "me", "run": "work", "done": "done"}


def _frow(iid, bucket, title="일", status="구현 · 답 기다림 3분", stage=None, why=None, lead=None):
    """흐름 행의 모양 — 대화 줄이 읽는 앞자리 표지·까닭·단계(이슈 #20145)는 상태 글의 「 · 」 뒤를 까닭으로 흉내 낸다."""
    return {"iid": iid, "title": title, "bucket": bucket, "status": status, "free": iid is None,
            "lead": _LEAD.get(bucket, "") if lead is None else lead,
            "why": status.split(" · ", 1)[-1] if why is None else why, "note": [],
            **({"stage": {"w": stage}} if stage else {}),
            "slices": [_cell(n) for n in ("계획", "구현", "검증", "리포트", "닫기")], "arcs": None,
            "arcs_none": "머지 축 없음", "center": "w" if bucket == "me" else "",
            # 회차 자리 없는 대화 주소를 단다(리뷰 지적 — 이 키가 없으면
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
    _fake_flow(monkeypatch, [_frow(1745, "me"), _frow(2294, "me"), _frow(20002, "run", status="구현 · 도는 중", stage="구현"),
                             _frow(2417, "run"), _frow(2400, "done"), _frow(2401, "wait")], seen)
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert re.findall(r'data-iid="(\d+)"', html) == ["1745", "2294", "20002"]
    # 둘째 줄은 「단계 낱말 · 까닭」, 까닭은 앞자리 표지의 색(이슈 #20145 r2 9절) — 원판 자리는 표지다
    assert html.count('nw-k st-warn">답 기다림 3분<') == 2 and html.count('nw-k st-ok">도는 중<') == 1
    assert "tl-g-me" in html and "tl-g-run" in html and "wf-ring" not in html and html.count("wf-mk") == 3
    assert '<b class="tl-sw">구현</b> · <span class="tl-k' in html
    # 대화 목록의 묶음 낱말은 안 쓴다 — 「일하는 중」은 앞자리 표지의 읽는 이름으로만 선다
    assert "나를 기다림" not in html and "일하는 중" not in _text(html) and "sl-sec" not in html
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
    assert 'data-tl-info="/issues/301#info"' in html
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


def _pin(r, rank):
    return {**r, "pin": True, "pin_rank": rank}


_PIN_OUT = [_frow(1745, "me"), _pin(_frow(2294, "me"), 2), _frow(20002, "run", status="구현 · 도는 중"),
            _pin(_frow(2400, "done", status="끝 · 닫힘 2시간 전"), 1), _pin(_frow(2401, "wait", status="대기"), None),
            _frow(2417, "run")]


def test_menu_top_puts_pins_first_outside_the_cap(monkeypatch):
    """고정(이슈 #20011 판 2 D3) — 고정 행 전부가 고정 차례(NULL 앞)로 맨 앞, `top` 상한에 세지 않고 뒤 줄에 두 번 서지 않는다."""
    _fake_flow(monkeypatch, _PIN_OUT)
    html = talklist.render_list({"top": ["2"]}, now=NOW)
    assert re.findall(r'data-iid="(\d+)"', html) == ["2401", "2400", "2294", "1745", "20002"]
    assert html.count("tl-pin") == 3 and html.count(">push_pin<") == 3
    assert 'class="msr msr--fill" aria-hidden="true">push_pin</span> <span class="tl-k' in html
    assert 'class="tl-row tl-g-hold tl-pin"' in html and 'nw-k st-mute">대기<' in html
    assert 'class="tl-row tl-g-done tl-pin"' in html and 'nw-k st-mute">닫힘 2시간 전<' in html
    assert 'class="tl-row tl-g-me" href="/issues/1745/talk"' in html                # 고정 아닌 행엔 표식 없음
    assert "이슈에서 모두 보기" in _text(html)
    # 꼬리(머지 전 리뷰) — 대기 행은 「대기 · 대기」가 아니라 낱말 하나, 닫힌 행은 「닫힘」을 잃지 않는다
    t = _text(html)
    assert "대기 · 대기" not in t and "닫힘 2시간 전" in t


def test_menu_top_collects_once_with_pins(monkeypatch):
    """재료는 `collect(pins=True)` 한 번 — 고정 행과 뒤 줄을 같은 흐름 행에서 고른다(머지 전 리뷰)."""
    import flow
    calls = []

    def collect(conn, **kw):
        calls.append(kw)
        return {"issues": [], "notes": [], "stale": ""}
    monkeypatch.setattr(flow, "collect", collect)
    monkeypatch.setattr(flow, "rows", lambda **got: list(_PIN_OUT))
    html = talklist.render_list({"top": ["2"]}, now=NOW)
    assert len(calls) == 1 and calls[0].get("pins") is True and calls[0].get("branches") is False
    assert re.findall(r'data-iid="(\d+)"', html)[:3] == ["2401", "2400", "2294"]


def test_menu_top_closed_pin_keeps_its_whole_status(monkeypatch):
    _fake_flow(monkeypatch, [_pin(_frow(2400, "done", status="닫힘 · 2시간 전", stage="쓸 수 있음",
                                        why="관제소 10:58 배포 · 닫힘 2시간 전"), 1),
                             _pin(_frow(2402, "done", status="회차 끝 · 3분 전 · 판 2 끝", why="띄울 차례 · 2회차 끝남 · 3분 전",
                                        lead="me"), 2),
                             _pin(_frow(2401, "wait", status="설계 · 선행 #3 기다림", stage="설계", lead="wait"), 3)])
    t = _text(talklist.render_list({"top": ["3"]}, now=NOW))
    assert "쓸 수 있음 · 관제소 10:58 배포 · 닫힘 2시간 전" in t and "띄울 차례 · 2회차 끝남 · 3분 전" in t
    assert "설계 · 선행 #3 기다림" in t


def test_menu_top_without_pin_material_is_the_old_lines(monkeypatch):
    import flow_view

    def boom(conn, **kw):
        raise RuntimeError("고정 못 읽음")
    _fake_flow(monkeypatch, _PIN_OUT)
    monkeypatch.setattr(flow_view, "_pins_of", boom)
    html = talklist.render_list({"top": ["3"]}, now=NOW)
    assert re.findall(r'data-iid="(\d+)"', html) == ["1745", "2294", "20002"]
    assert "tl-pin" not in html and "push_pin" not in html and "고정 못 읽음" not in html


# ── 펼침 판 꼴 고정 절(이슈 #20011 판 2 D4) ──

def _fake_pins(monkeypatch, out):
    import flow_view
    monkeypatch.setattr(flow_view, "pin_rows", lambda conn, **kw: list(out))
    monkeypatch.setattr(talklist, "_pin_sig", lambda conn: ((1, 1),))       # 고정이 있는 것으로 — 없으면 재료를 안 모은다


def _sec(html, name):
    m = re.search(rf'<h2 class="sl-sec">{name} <b>(\d+)</b>', html)
    return int(m.group(1)) if m else None


def test_panel_pin_section_first_and_rows_leave_their_groups(fake_rows, monkeypatch):
    _fake_pins(monkeypatch, [_pin({**_frow(102, "run", title="도는 일 하나"), "member_ids": [102]}, 1),
                             _pin({**_frow(250, "wait", title="대화 없는 고정", status="대기"), "member_ids": [250, 201]},
                                  2)])
    html = talklist.render_list({}, now=NOW)
    assert html.index('class="sl-grp sl-pin tl-grp"') < html.index("나를 기다림")
    assert _sec(html, "고정") == 2 and _sec(html, "일하는 중") == 1 and _sec(html, "그 밖") == 1
    ids = re.findall(r'data-iid="(\d+)"', html)
    assert ids[:2] == ["102", "250"] and ids.count("102") == 1 and "201" not in ids     # 사슬 구성원도 뺀다
    assert html.count("tl-pin") == 2 and 'class="tl-row tl-g-hold tl-pin"' in html


def test_panel_pin_section_filters_with_q(fake_rows, monkeypatch):
    _fake_pins(monkeypatch, [_pin(_frow(102, "run", title="도는 일 하나"), 1), _pin(_frow(250, "wait", title="딴 일"), 2)])
    html = talklist.render_list({"q": ["도는"]}, now=NOW)
    assert _sec(html, "고정") == 1 and 'data-iid="250"' not in html
    assert _sec(html, "일하는 중") == 1                                             # 103 만 — 102 는 고정 절에
    only = talklist.render_list({"q": ["딴 일"]}, now=NOW)                          # 대화 행 없이 고정만 맞아도 빈 상태가 아니다
    assert _sec(only, "고정") == 1 and "맞는 대화가 없다" not in only


def test_panel_pin_filter_matches_chain_member_numbers(fake_rows, monkeypatch):
    """거르기는 고정 행의 사슬 구성원 번호까지 본다(이슈 목록 `tracker.filter_match` 처럼) — 그 구성원의 대화 줄은 빠진다."""
    _fake_pins(monkeypatch, [_pin({**_frow(250, "wait", title="사슬 대표"), "member_ids": [250, 103]}, 1)])
    html = talklist.render_list({"q": ["103"]}, now=NOW)
    assert _sec(html, "고정") == 1 and re.findall(r'data-iid="(\d+)"', html) == ["250"]


def _count_pin_rows(monkeypatch, out=()):
    import flow_view
    calls = []

    def fake(conn, **kw):
        calls.append(kw)
        return list(out)
    monkeypatch.setattr(flow_view, "pin_rows", fake)
    return calls


def test_panel_without_pins_does_not_collect(fake_rows, monkeypatch):
    calls = _count_pin_rows(monkeypatch)
    talklist.render_list({}, now=NOW)
    talklist.render_list({"q": ["도는"]}, now=NOW)
    assert calls == []


def test_panel_memo_reuses_rows_for_the_same_pin_state(conn, fake_rows, monkeypatch):
    calls = _count_pin_rows(monkeypatch, [_pin({**_frow(102, "run", title="도는 일 하나"), "member_ids": [102]}, 1)])
    tracker.set_pinned(conn, 102, 1)
    first = talklist.render_list({}, now=NOW)
    talklist.render_list({"q": ["도는"]}, now=NOW)
    talklist.render_list({"p": ["1"]}, now=NOW)
    assert len(calls) == 1 and _sec(first, "고정") == 1
    tracker.set_pinned(conn, 103, 1)                                     # 고정 상태가 바뀌면 그 자리에서 다시 모은다
    talklist.render_list({}, now=NOW)
    assert len(calls) == 2
    conn.execute("UPDATE issue SET pin_rank=9 WHERE id=102")              # 차례만 바뀌어도
    conn.commit()
    talklist.render_list({}, now=NOW)
    assert len(calls) == 3
    monkeypatch.setattr(talklist, "PIN_TTL", 0)                          # 기억 시간이 지나면
    talklist.render_list({}, now=NOW)
    assert len(calls) == 4


def test_panel_memo_is_bypassed_when_now_is_given(conn, fake_rows, monkeypatch):
    import datetime as dt
    calls = _count_pin_rows(monkeypatch)
    tracker.set_pinned(conn, 102, 1)
    at = dt.datetime(2026, 12, 6, 10, 0, 0)
    talklist.render_list({}, now=at)
    talklist.render_list({}, now=at)
    assert len(calls) == 2 and all(c.get("now") == at for c in calls)


def test_panel_later_pages_have_no_pin_section_but_still_skip(fake_rows_40, monkeypatch):
    _fake_pins(monkeypatch, [_pin(_frow(239, "wait", status="대기"), 1)])
    first = talklist.render_list({}, now=NOW)
    assert _sec(first, "고정") == 1 and _sec(first, "그 밖") == 39
    second = talklist.render_list({"p": ["1"]}, now=NOW)
    assert "sl-pin" not in second and len(_rows(second)) == 9 and 'data-iid="239"' not in second


def test_panel_pin_section_from_the_real_pin_rows(conn, fake_rows):
    """대역 없이 — DB 의 고정(`set_pinned`)이 `flow_view.pin_rows` 를 지나 고정 절에 선다(재료가 조용히 터져 빠지지 않는다)."""
    tracker.set_pinned(conn, 102, 1)
    html = talklist.render_list({}, now=NOW)
    assert _sec(html, "고정") == 1 and _sec(html, "일하는 중") == 1
    assert re.findall(r'data-iid="(\d+)"', html)[0] == "102"


def test_panel_without_pin_material_is_the_old_list(fake_rows, monkeypatch):
    import flow_view

    def boom(conn, **kw):
        raise RuntimeError("고정 못 읽음")
    monkeypatch.setattr(flow_view, "pin_rows", boom)
    html = talklist.render_list({}, now=NOW)
    assert "sl-pin" not in html and _sec(html, "일하는 중") == 2 and len(_rows(html)) == 5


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
    for g, (_w, icon, _t) in talklist.GROUP_WORD.items():
        assert (icon in names) == (g != "work"), g          # 일하는 중은 아이콘 대신 상태 점이다(이슈 #20026)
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
    for s in ("window.WDTalk", "mount", "data-tl-q", "data-tl-list", "data-tl-more", "data-pending", "'.tl-old'",
              "esqSheet.open", "pointer:coarse", "대화 면", "정보 면",
              "window.wdFilter.mount(input", "data-wd-total"):
        assert s in js, s
    assert "tlTerm" not in js                                            # 시트의 웹 터미널 줄은 걷었다(#2395)
    # 쉬는 시간·지우기는 공용 거르기 모듈(150ms, 이슈 #20007 판 3) 몫이다
    # 손맛 값은 공용 모듈 `esqFeel.K` 한 곳이다(이슈 #20186) — 시간 `K.hold`·움직임 `K.slop`·진동 `esqFeel.buzz`, 진행은 `esqFeel.hold(행)`
    for s in ("K().hold", "K().slop", "K().pending", "esqFeel.hold(row)", "esqFeel.buzz("):
        assert s in js, s
    for s in ("HOLD_MS", "MOVE_PX", "BUZZ_MS", "PENDING_MS", "navigator.vibrate"):
        assert s not in js, s
    assert "WAIT_MS" not in js and "data-tl-clear" not in js
    assert "'/sessions" not in js and '"/sessions' not in js            # 주소는 서버가 그린 data-src·href 에서 읽는다(경로 접두 글자 없음)


def test_js_parses():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    r = subprocess.run([node, "--check", "web/talklist.js"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ── 행 길게 누르기(이슈 #20186) — node 위 가짜 DOM. 시계는 감싼 함수의 인자로 넘긴다 ──

_LP = r"""
var T = [], NOW = {t: 0}, LOG = [];
function st(f, ms){ T.push({f: f, at: NOW.t + ms}); return T.length; }
function ct(id){ if (id && T[id - 1]) T[id - 1].f = null; }
function tick(ms){ NOW.t += ms; T.forEach(function(x){ if (x.f && x.at <= NOW.t){ var f = x.f; x.f = null; f(); } }); }
function El(){ this.ls = {}; this.dataset = {}; this.attrs = {}; }
El.prototype.addEventListener = function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); };
El.prototype.fire = function(t, e){ (this.ls[t] || []).forEach(function(f){ f(e); }); };
El.prototype.getAttribute = function(k){ return this.attrs[k] || null; };
var list = new El(); list.querySelector = function(){ return null; };
var row = new El(); row.attrs.href = '/issues/7/talk'; row.dataset.tlInfo = '/issues/7';
row.querySelector = function(){ return {textContent: '이슈 7'}; };
var root = new El(); root.dataset.src = '/sessions/talk';
root.querySelector = function(s){ return s === '[data-tl-list]' ? list : null; };
root.contains = function(){ return true; };
var feel = {K: {hold: 500, slop: 8, buzz: 10, pending: 5000},
  hold: function(el){ LOG.push('hold'); return {cancel: function(){ LOG.push('cancel'); }, end: function(){ LOG.push('end'); }}; },
  buzz: function(ms){ LOG.push('buzz' + (ms || '')); }};
var win = new El(); win.esqFeel = feel; win.matchMedia = function(){ return {matches: true}; };
var sheetApi = win.esqSheet = {open: function(html, o){ LOG.push('sheet:' + o.hold); return true; }};
var doc = new El(); doc.getElementById = function(){ return null; }; doc.querySelector = function(){ return null; };
function menu(){ var e = {p: false, preventDefault: function(){ this.p = true; }}; doc.fire('contextmenu', e); LOG.push('menu:' + (e.p ? 'blocked' : 'shown')); }
new Function('window', 'document', 'setTimeout', 'clearTimeout', 'matchMedia', 'esqSheet', SRC)(
  win, doc, st, ct, win.matchMedia, sheetApi);
win.WDTalk.mount(root);
function down(x, y){ root.fire('pointerdown', {pointerType: 'touch', button: 0, pointerId: 3, clientX: x, clientY: y,
  target: {closest: function(){ return row; }}}); }
"""


def _lp(body):
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    js = "var SRC = " + json.dumps(ui.TALKLIST_JS) + ";\n" + _LP + body + "\nconsole.log(JSON.stringify(LOG));"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_row_hold_shows_progress_then_opens_the_sheet_at_k_hold():
    """누르면 `esqFeel.hold(행)` 진행이 차고, `K.hold`(500ms)에 시트·진동·진행 끝. 그 전에는 아무것도 열리지 않는다."""
    assert _lp("down(10, 10); tick(499); LOG.push('|'); tick(1);") == ["hold", "|", "sheet:3", "buzz", "end"]


def test_row_hold_cancels_past_k_slop_and_on_release():
    """`K.slop`(8px) 넘게 움직이거나 손을 떼면 진행을 되감고(`cancel`) 시트를 안 연다. 8px 이하 떨림은 그대로 간다."""
    r = _lp("down(10, 10); root.fire('pointermove', {clientX: 15, clientY: 16}); tick(500);"
            " LOG.push('|'); down(10, 10); root.fire('pointermove', {clientX: 19, clientY: 10}); tick(500);"
            " LOG.push('|'); down(10, 10); tick(200); root.fire('pointerup', {}); tick(500);")
    assert r == ["hold", "sheet:3", "buzz", "end", "|", "hold", "cancel", "|", "hold", "cancel"]


def test_row_hold_blocks_link_menu_while_sheet_finger_is_down():
    """이슈 #20254 — 시트가 먼저 열리면 브라우저 길게 누르기의 메뉴 사건은 시트(목록 밖)에서 난다. 시트를 연 손가락이 눌려 있는
    동안은 문서 어디서 난 것이든 막고, 그 손가락을 떼면(다른 손가락의 떼기는 아니다) 다시 브라우저 몫이다. 시트 전에는 막지 않는다
    (행 위 사건은 뿌리의 막이 몫)."""
    r = _lp("down(10, 10); tick(200); menu(); tick(300); menu();"
            " win.fire('pointerup', {pointerId: 9}); menu(); win.fire('pointerup', {pointerId: 3}); menu();")
    assert r == ["hold", "menu:shown", "sheet:3", "buzz", "end", "menu:blocked", "menu:blocked", "menu:shown"]
