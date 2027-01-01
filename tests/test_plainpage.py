"""`/talk` 화면의 서버 몫(`plainpage`, 이슈 #20544) — 주소와 되돌림, 목록 조각, 새 대화 칸, 폴더·모델 판.

자료의 차례와 상태는 `test_plainlist.py` 가 잰다. 여기서는 그린 글만 본다."""
import datetime as dt
import re
import sqlite3

import pytest

import claude_run
import driver
import plainchat
import plainlist
import plainpage
import repos
import tracker
import ui
from helpers import LiveConsole
from test_plainlist import _ask, _at, _chat, _quiet, _out_memory, _outside  # noqa: F401 — `_quiet`·`_out_memory` 는 autouse 픽스처다

PHONE = {"Sec-CH-UA-Mobile": "?1"}

LEVELS = list(claude_run.EFFORT_LEVELS)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _no_agents(monkeypatch):
    import console
    monkeypatch.setattr(console, "_agents_shown", lambda: ([], ""))


def _get(path, headers=None):
    with LiveConsole() as lc:
        return lc.request("GET", path, headers)


def _bare(html):
    """`<template>` 안(숨은 씨앗)과 스크립트를 뺀 글."""
    return re.sub(r"<(template|script)\b.*?</\1>", "", html, flags=re.S)


def _row_tag(html, iid):
    m = re.search(rf'<a class="pc-row[^>]*data-id="{iid}"[^>]*>', html)
    return m.group(0) if m else ""


def _repos(monkeypatch, *rows):
    """`repo_pick.light_judged` 대역 — `(키, 이름, 못 띄우는 까닭)`."""
    monkeypatch.setattr(plainpage.repo_pick, "light_judged", lambda conn: [
        {"key": k, "name": n, "path": f"~/git/{k}", "can_launch": not why, "word": "세션 못 띄움" if why else "",
         "caps": {"session": {"text": why}}} for k, n, why in rows])


# ── 화면 ────────────────────────────────────────────────────────────────────

def test_page_has_list_and_new_pane_together(conn):
    iid, _ = _chat(conn)
    st, h, body = _get("/talk")
    assert st == 200 and h["content-type"].startswith("text/html")
    assert _row_tag(body, iid) and 'id="pc-new"' in body and 'id="pc-text"' in body and 'id="pc"' in body
    assert "<h1" in body and "일반 대화" not in body
    new = re.search(r'<section[^>]*id="pc-new"[^>]*>', body).group(0)
    assert " hidden" not in new and 'aria-label="새 대화"' in new
    assert "aria-current" not in _row_tag(body, iid)


def test_page_of_one_chat_selects_it_and_loads_it_in_the_frame(conn):
    iid, _ = _chat(conn)
    other, _ = _chat(conn, "다른 물음이다 여기에")
    st, _h, body = _get(f"/talk/{iid}")
    assert st == 200 and f'data-sel="{iid}"' in body
    assert 'aria-current="true"' in _row_tag(body, iid) and "aria-current" not in _row_tag(body, other)
    assert re.search(rf'<iframe[^>]*src="/issues/{iid}/talk\?wdiw=1"', body)
    assert " hidden" in re.search(r'<section[^>]*id="pc-new"[^>]*>', body).group(0)


@pytest.mark.parametrize("path, headers", [
    ("/talk/{}", PHONE), ("/talk/{}", {"User-Agent": "Mozilla/5.0 (iPhone) Mobile/15E148 Safari"}),
    ("/talk/{}?chrome=0", None), ("/talk/{}?wdstage=1", None), ("/talk/{}?wdiw=1", None)])
def test_phone_and_own_windows_get_the_conversation_itself(conn, path, headers):
    """폰 껍데기와 따로 창은 이미 한 겹이라 틀에 다시 싣지 않는다."""
    iid, _ = _chat(conn)
    st, _h, body = _get(path.format(iid), headers)
    assert st == 200 and 'id="pc"' not in body and 'id="tk-menu"' in body


def test_phone_list_is_the_same_page(conn):
    iid, _ = _chat(conn)
    st, _h, body = _get("/talk", PHONE)
    assert st == 200 and _row_tag(body, iid) and 'id="pc-text"' in body


# ── 되돌림 ──────────────────────────────────────────────────────────────────

def test_issue_number_goes_to_the_issue_screen_with_its_query(conn):
    iid = tracker.create(conn, "보통 이슈", size="S")
    st, h, _b = _get(f"/talk/{iid}?session=abc")
    assert (st, h["location"]) == (302, f"/issues/{iid}/talk?session=abc")


def test_promoted_chat_is_an_issue(conn):
    iid, _ = _chat(conn)
    plainchat.promote(conn, iid, "이슈가 된 대화")
    assert _get(f"/talk/{iid}")[1].get("location") == f"/issues/{iid}/talk"
    assert _get(f"/issues/{iid}/talk")[0] == 200


def test_chat_number_under_issues_comes_back_unless_framed(conn):
    iid, _ = _chat(conn)
    st, h, _b = _get(f"/issues/{iid}/talk?session=abc")
    assert (st, h["location"]) == (302, f"/talk/{iid}?session=abc")
    assert _get(f"/issues/{iid}/talk?wdiw=1")[0] == 200


def test_unknown_addresses_are_404():
    assert _get("/talk/new")[0] == 404 and _get("/talk/x")[0] == 404
    st, h, _b = _get("/talk/99999")                   # 없는 번호는 이슈 쪽이 답한다
    assert st == 302 and _get(h["location"])[0] == 404


# ── 목록 ────────────────────────────────────────────────────────────────────

def test_empty_list_says_two_lines_and_has_no_filter(conn):
    html = _bare(_get("/talk")[2])
    assert "여기서 첫 대화를 시작한다" in html
    assert "글 칸에 묻거나 시킬 일을 쓰면 세션이 바로 뜬다. 나가도 이 목록에 남아 다시 이어 간다." in html
    assert "data-pc-q" not in html
    _chat(conn)
    html = _bare(_get("/talk")[2])
    assert "data-pc-q" in html and "여기서 첫 대화를" not in html


def test_title_is_text(conn):
    iid, _ = _chat(conn, "<script>alert(1)</script> 이 글이 이름이다")
    for html in (_get("/talk")[2], plainpage.render_list(conn, {}), plainpage.render_list(conn, {"q": ["<script>"]}),
                 _get(f"/talk/{iid}")[2]):
        assert "<script>alert" not in html
    assert "&lt;script&gt;alert(1)" in plainpage.render_list(conn, {})


def test_row_says_state_folder_and_time(conn):
    wait, _ = _chat(conn, at=_at(hours=2))
    _ask(conn, wait)
    fail, _ = _chat(conn, rows=(), fail_kind="trust", turn="")
    html = plainpage.render_list(conn, {})
    assert html.index("나를 기다림") < html.index(f'data-id="{wait}"')
    row = html[html.index(f'data-id="{wait}"'):].split("</a>")[0]
    assert "contact_support" in row and "저장소 없음" in row
    assert re.search(r'class="pc-tm num">(\d\d:\d\d|(\d{4}-)?\d\d-\d\d)<', row)      # 1월 1일 새벽이면 두 시간 전이 지난해다
    row = html[html.index(f'data-id="{fail}"'):].split("</a>")[0]
    assert "못 띄움" in row and "폴더를 바꿔야 뜬다" in row
    assert 'data-state="fail"' in _row_tag(html, fail) and f'href="/talk/{fail}"' in _row_tag(html, fail)


def test_row_time_is_clock_today_and_date_before_with_the_year_when_it_differs():
    now = dt.datetime(2027, 1, 1, 1, 30)
    got = [plainpage._time(at, now, "") for at in ("2027-01-01T00:10:00", "2026-12-31T23:30:00")]
    assert got == ["00:10", "2026-12-31"] and plainpage._time("2026-12-31T23:30:00", now, "어제") == "23:30"
    assert plainpage._time("2026-12-30T09:00:00", dt.datetime(2026, 12, 31, 9), "") == "12-30"


def test_row_of_a_chat_that_became_an_issue_names_it(conn):
    iid, _ = _chat(conn)
    plainchat.promote(conn, iid, "이슈가 된 대화")
    assert f"이슈 #{iid}" in plainpage.render_list(conn, {})


def test_filter_marks_the_word_and_zero_offers_the_search_screen(conn):
    _chat(conn, "재부팅 뒤에 남는 것을 찾아 달라")
    html = plainpage.render_list(conn, {"q": ["재부팅"]})
    assert "<mark>재부팅</mark>" in html and "필터 지우기" in html and "맞는 대화 1" in html
    html = plainpage.render_list(conn, {"q": ["젠킨스"]})
    assert "「젠킨스」에 맞는 대화가 없다" in html and "최근 10분의 답은 아직 빠질 수 있다" in html
    assert "/search?q=" in html and "필터 지우기" in html


def test_archive_view_and_its_way_back(conn):
    iid, _ = _chat(conn)
    keep, _ = _chat(conn, "남는 대화다 여기에")
    plainchat.archive(conn, iid)
    assert not _row_tag(plainpage.render_list(conn, {}), iid)
    assert "보관한 대화 보기" in plainpage.render_list(conn, {})
    html = plainpage.render_list(conn, {"arch": ["1"]})
    assert _row_tag(html, iid) and not _row_tag(html, keep) and "대화 목록으로" in html


def test_more_button_carries_the_cursor(conn, monkeypatch):
    monkeypatch.setattr(plainlist, "PAGE", 2)
    ids = [_chat(conn, f"물음 {n} 번이다 여기에", at=_at(hours=n))[0] for n in range(1, 4)]
    html = plainpage.render_list(conn, {})
    cur = re.search(r'data-before="([^"]+)"', html).group(1)
    assert not _row_tag(html, ids[2]) and "더 오래된 대화 2개 더 보기" in html
    html = plainpage.render_list(conn, {"before": [cur]})
    assert _row_tag(html, ids[2]) and not _row_tag(html, ids[0]) and "data-before" not in html


def test_other_repository_chats_are_offered(conn, monkeypatch):
    _chat(conn)
    monkeypatch.setattr(ui, "shown_scope", lambda: "edge")
    html = plainpage.render_list(conn, {})
    assert "전체에서 1건 보기" in html and "repo=all" in html and "여기서 첫 대화를" not in html


def test_list_route_gives_only_the_fragment(conn):
    iid, _ = _chat(conn)
    st, h, body = _get("/talk/list?q=")
    assert st == 200 and h.get("cache-control") == "no-store"
    assert _row_tag(body, iid) and "<html" not in body and "pc-new" not in body


def test_read_failure_offers_to_read_again_and_keeps_the_new_pane(conn, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is <locked>")
    monkeypatch.setattr(plainlist, "build", boom)
    st, _h, body = _get("/talk")
    html = _bare(body)
    assert st == 200 and "목록을 읽지 못했다" in html and "다시 받기" in html and 'id="pc-text"' in html
    assert "<locked>" not in body
    st, _h, body = _get("/talk/list")
    assert st == 500 and "다시 받기" in body


# ── 새 대화 칸 ──────────────────────────────────────────────────────────────

def _place(html):
    return re.search(r'<template id="pc-place">(.*?)</template>', html, re.S).group(1)


def test_folder_order_is_now_then_none_then_recent(conn, monkeypatch):
    _repos(monkeypatch, ("aa", "가", ""), ("bb", "나", ""), ("cc", "다", ""), ("dd", "라", "신뢰하지 않은 폴더"))
    monkeypatch.setattr(plainchat, "pick_repo", lambda conn, scope: "bb")
    monkeypatch.setattr(repos, "issue_tag_repo", lambda conn, iid: {a: "aa", c: "cc"}.get(iid))
    a, _ = _chat(conn, at=_at(hours=3))
    c, _ = _chat(conn, at=_at(hours=1))
    html = _place(plainpage.render_page("tok", q={}))
    assert re.findall(r'data-repo="([^"]+)"', html) == ["bb", "none", "cc", "aa", "dd"]
    on = re.findall(r'aria-checked="true"[^>]*data-repo="([^"]+)"', html)
    assert on == ["bb"] and "시작한 뒤에는 못 바꾼다" in html and "어느 저장소도 읽지 않는다" in html
    dd = re.search(r'<button[^>]*data-repo="dd"[^>]*>.*?</button>', html, re.S).group(0)
    assert " disabled" in dd and "신뢰하지 않은 폴더" in dd


def test_none_first_is_listed_once(conn, monkeypatch):
    _repos(monkeypatch, ("aa", "가", ""))
    monkeypatch.setattr(plainchat, "pick_repo", lambda conn, scope: "none")
    html = plainpage.render_page("tok", q={})
    assert re.findall(r'data-repo="([^"]+)"', _place(html)) == ["none", "aa"]
    assert re.search(r'data-pc-norepo[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-pc-norepo', html)
    assert 'data-pc-last="aa"' in html


def test_new_form_carries_what_the_post_reads(conn):
    html = plainpage.render_page("tok<", q={})
    form = re.search(r"<form[^>]*data-pc-form.*?</form>", html, re.S).group(0)
    assert 'action="/talk/new"' in form and 'method="post"' in form and 'enctype="multipart/form-data"' in form
    assert set(re.findall(r'name="([^"]+)"', form)) == {"token", "nonce", "repo", "model", "effort", "text", "files"}
    assert 'value="tok&lt;"' in form and "data-wd-compose" in form


def test_model_panel_marks_the_first_value(conn):
    tracker.setting_set(conn, "chat.model", "sonnet")
    conn.commit()
    html = re.search(r'<template id="pc-model">(.*?)</template>', plainpage.render_page("tok", q={}), re.S).group(1)
    on = list(zip(re.findall(r'aria-checked="true"[^>]*data-model="([^"]*)"', html), re.findall(r'aria-checked="true"[^>]*data-effort="([^"]*)"', html), strict=True))
    o = plainchat._opts(conn, {"launch_model": "", "launch_effort": ""})
    assert on == [(o["model"], o["effort"])] and o["model"] == "sonnet"
    assert "처음 값은 설정 「대화」이다" in html


@pytest.mark.parametrize("effort,cells", [("high", LEVELS), ("-", ["-", *LEVELS])])
def test_model_panel_picks_model_and_effort_apart(conn, effort, cells):
    tracker.setting_set(conn, "launch.effort", effort)
    html = re.search(r'<template id="pc-model">(.*?)</template>', plainpage.render_page("tok", q={}), re.S).group(1)
    assert re.findall(r'data-model="([^"]*)"', html) == ["opus", "sonnet", "fable"]
    assert re.findall(r'role="radio"[^>]*data-effort="([^"]*)"', html) == cells
    assert re.findall(r'aria-checked="true" tabindex="0" data-effort="([^"]*)"', html) == [effort] and (">기본<" in html) == (effort == "-")
    assert "높을수록 오래 생각하고 한도를 더 쓴다" in html


def test_first_model_outside_the_list_leads_it(conn, monkeypatch):
    """목록에서 빠진 모델이 처음 값이면 그 줄이 맨 앞에 서고 다섯 단계를 모두 받는다."""
    monkeypatch.setattr(plainpage, "_unset", lambda conn: ("-", "high"))
    rows, first, _src = plainpage._models(conn)
    assert (rows[0].name, rows[0].label, list(rows[0].efforts)) == ("-", "기본 모델", LEVELS) and first == ("-", "high") and len(rows) == 4


def test_account_line_reads_the_room(conn, monkeypatch):
    monkeypatch.setattr(plainpage.acctroom, "active", lambda: {"name": "a", "weekly": 27, "ts": 1766049720})
    html = plainpage.render_page("tok", q={})
    assert "이번 주 27% 씀" in html and "에 잼" in html
    monkeypatch.setattr(plainpage.acctroom, "active", lambda: None)
    assert "아직 못 쟀다" in plainpage.render_page("tok", q={})


def test_how_it_works_and_the_way_to_the_assistant(conn):
    html = plainpage.render_page("tok", q={})
    assert "세션이 고른 폴더에서 바로 일한다. 코드를 고치면 작업 폴더를 따로 만들고 머지 큐로 올린다." in html
    assert 'href="/secretary"' in html and "조수에게" in html


def test_markup_is_balanced(conn):
    """조각과 칸을 글로 이어 붙인다 — 닫지 않은 꼬리표 하나가 두 칸을 겹친다."""
    from html.parser import HTMLParser
    iid, _ = _chat(conn)

    class P(HTMLParser):
        void = {"input", "br", "img", "meta", "link", "hr"}

        def __init__(self):
            super().__init__()
            self.st = []

        def handle_starttag(self, tag, attrs):
            if tag not in self.void:
                self.st.append(tag)

        def handle_endtag(self, tag):
            assert self.st and self.st.pop() == tag, (tag, self.getpos())

    for html in (plainpage.render_list(conn, {}), plainpage.render_list(conn, {"q": ["없는낱말"]}), plainpage.render_list(conn, {"arch": ["1"]}),
                 plainpage.error_html(), re.search(r'<div id="pc".*</template></div></div>(?=<script>)', plainpage.render_page("t", iid=iid, q={}), re.S).group(0)):
        p = P()
        p.feed(html)
        assert p.st == []


# ── 관제소 밖에서 연 세션(판 2) ─────────────────────────────────────────────

@pytest.fixture
def no_registry(monkeypatch):
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])


def _ago(**ago):
    """밖에서 연 세션의 때는 진짜 시계에서 센다 — 화면이 진짜 시계로 지난 30일(`plainoutside.DAYS`)만 찾아, 박힌 `NOW` 로는 그 뒤에 진다."""
    return dt.datetime.now() - dt.timedelta(**ago)


def _sid_tag(html, sid):
    m = re.search(rf'<a class="pc-row[^>]*data-sid="{sid}"[^>]*>', html)
    return m.group(0) if m else ""


def test_row_without_a_number_links_to_the_open_address_and_carries_the_session(conn, no_registry):
    sid = _outside("터미널에서 친 글", at=_ago(hours=1))
    st, _h, body = _get("/talk")
    tag = _sid_tag(body, sid)
    assert st == 200 and tag
    assert f'href="/talk?open={sid}"' in tag and "data-id" not in tag and "aria-current" not in tag
    assert 'data-out="밖에서 시작"' in tag and 'data-state=""' in tag and "data-can-archive" not in tag and "data-pinned" not in tag
    row = body[body.index(tag):]
    row = row[:row.index("</a>")]
    assert 'class="pc-ic' in row and ">terminal<" in row and "밖에서 시작 · 나: 터미널에서 친 글" in row


def test_row_that_is_selected_is_not_confused_with_the_row_without_a_number(conn, no_registry):
    iid, _ = _chat(conn)
    sid = _outside(at=_ago(hours=3))
    _st, _h, body = _get(f"/talk/{iid}")
    assert 'aria-current="true"' in _row_tag(body, iid) and "aria-current" not in _sid_tag(body, sid)
    assert 'data-open="/talk/open"' in body and 'id="pc-nope"' in body


def test_numbered_outside_row_shows_the_mark_and_keeps_its_number(conn, no_registry):
    import plainoutside
    sid = _outside(at=_ago(hours=1), say="답이다")
    iid = plainoutside.adopt(conn, sid, lambda: [], plainlist.dt.datetime.now())
    _st, _h, body = _get("/talk")
    tag = _row_tag(body, iid)
    assert tag and "data-sid" not in tag and 'data-out="밖에서 시작"' in tag


def test_live_terminal_word_is_on_the_row_that_is_open_in_a_terminal(conn, monkeypatch):
    import sessguard
    sid = _outside(at=_ago(hours=1))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [{"sid": sid, "bg": sid[:8], "kind": "interactive", "status": "idle", "spare": False}])
    _st, _h, body = _get("/talk")
    assert 'data-out="터미널에도 켜져 있음"' in _sid_tag(body, sid)


def test_open_address_only_asks_and_never_makes_a_conversation(conn, no_registry):
    sid = _outside(at=_ago(hours=1))
    st, _h, body = _get(f"/talk?open={sid}")
    assert st == 200 and conn.execute("SELECT COUNT(*) FROM plain_chat").fetchone()[0] == 0
    form = re.search(r'<form class="pc-open"[^>]*>.*?</form>', body, re.S).group(0)
    assert 'method="post"' in form and 'action="/talk/open"' in form and f'name="sid" value="{sid}"' in form and 'name="token"' in form
    assert "이 세션을 대화로 연다" in form and "대화로 열기" in form
    assert conn.execute("SELECT COUNT(*) FROM plain_chat").fetchone()[0] == 0


def test_open_address_says_so_when_the_session_cannot_be_opened(conn, no_registry):
    gone = "aaaaaaaa-1111-4222-8333-944455556666"
    _st, _h, body = _get(f"/talk?open={gone}")
    assert "대화로 열 수 없는 세션이다" in body and 'class="pc-open"' not in body
    _st, _h, body = _get("/talk?open=../etc")
    assert 'class="pc-open"' not in body and "대화로 열 수 없는" not in body                                              # 세션 번호 꼴이 아니면 쪽지가 없다


def test_form_post_from_that_note_opens_the_conversation_without_a_script(conn, no_registry):
    import auth
    sid = _outside(at=_ago(hours=1))
    with LiveConsole() as lc:
        st, h, _b = lc.request("POST", "/talk/open", {"Accept": "text/html", "Content-Type": "application/x-www-form-urlencoded"},
                               body=f"token={auth.page_token()}&sid={sid}".encode())
    assert st == 303 and re.fullmatch(r"/talk/\d+", h["location"])
    assert conn.execute("SELECT COUNT(*) FROM plain_chat WHERE nonce=?", (f"out:{sid}",)).fetchone()[0] == 1


def test_effort_cells_carry_the_levels_only_another_driver_takes():
    """다른 구동기의 모델만 받는 단계는 Claude 의 다섯 단계 뒤에 선다. Claude 만이면 다섯 그대로다."""
    claude, mini = driver.Row("opus", "Opus", "claude", ("low", "max")), driver.Row("mini", "mini", "api", ("minimal", "low"))
    cells = lambda *rows: re.findall(r'data-effort="([^"]*)"', plainpage._efforts("low", rows))
    assert cells(claude) == list(plainpage._levels()) and cells(claude, mini) == [*plainpage._levels(), "minimal"]
