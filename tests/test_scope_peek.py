"""잠시 보기 띠·범위 밖 머리·따라가지 않는 화면 줄(이슈 #20179 판 4 작업 8 — r1 판단 24·26·47·48·49, r2 판단 66·67·72·73·81).

- 잠시 보기(`ui.peek()`)는 따라가는 셋(`/issues` 모든 보기·`/decisions`·`/merge`)과 그 아래 하나를 여는 화면에서만 띠를 세운다 — 셸 띠
  (기억한 값을 적고 「X로 바꾸기」·「Y로 돌아가기」), 레일 고르개 아래 「이 화면만 X」, 쪽 제목 옆 「X · 잠시 보기」, 문서 표지 `data-peek`(표시줄
  첫 칸이 읽는다). 숫자(레일 고르개 이름)는 기억한 값 그대로다(판단 47).
- 범위 밖 머리: 이슈 정보·대화 면이 이슈 범위 ≠ 보이는 범위이고 보이는 범위가 「전체」가 아니면 「이 이슈는 X 일이다 · 보는 저장소(Y)는 그대로다」 +
  「X로 바꾸기」(판단 49).
- 「이 화면은 저장소를 가리지 않는다」 줄: 따라가는 셋과 줄 없음(`/keys`·`/show`·하나를 여는 화면) 밖이면 기본으로 선다. `/gitbench` 만 글이 다르다.
"""
import re

import pytest

import config
import decisions
import issues
import scope
import talkview
import tracker
import ui


def _text(html):
    """글만 — 아이콘(글꼴 리거처 이름)과 태그를 뗀다."""
    return re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", html))


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    import scope
    monkeypatch.setattr(scope, "_PLUGIN_FOLLOW", [])       # 플러그인이 더한 따라가는 화면(`reg.scope_follow`) — 플러그인을 켰든 껐든 같게
    ui.clear_scope()
    ui.set_request_path(None)
    yield
    ui.clear_scope()
    ui.set_request_path(None)


def _page(path, *, query="", scope_key=None, peek=None, body="<p>본문</p>"):
    ui.set_request_path(path)
    ui.set_request_query(query)
    ui.set_scope(scope_key, peek)
    return ui.page("화면", body)


# ── 띠 ──────────────────────────────────────────────────────────────

def _band(html):
    m = re.search(r'<div class="pkband"[^>]*data-peek-band[^>]*>.*?</div>', html, re.S)
    return m.group(0) if m else ""


def test_band_on_a_following_screen_names_both_scopes_and_its_two_ways_out():
    html = _page("/issues", query="view=made&repo=edge", scope_key="claude", peek="edge")
    band = _band(html)
    assert band, "잠시 보기 띠가 없다"
    text = _text(band)
    assert "EdgeSquare 일을 이 화면에서만 보는 중이다" in text
    assert "이 기기가 기억한 저장소는 claude-home 그대로이고 메뉴 숫자도 그 기준이다" in text
    # 바꾸기 — 그 낱말로 POST /scope(셸 스크립트), 스크립트가 없거나 못 바꾸면 지금 주소(잠시 보기)
    keep = re.search(r'<a [^>]*data-scope-to="edge"[^>]*>EdgeSquare로 바꾸기</a>', band)
    assert keep and 'href="/issues?view=made&amp;repo=edge"' in keep.group(0)
    # 돌아가기 — 지금 주소에서 repo= 만 뺀다(다른 질의는 남는다)
    back = re.search(r'<a [^>]*data-peek-drop[^>]*>claude-home로 돌아가기</a>', band)
    assert back and 'href="/issues?view=made"' in back.group(0)


def test_peek_marks_rail_title_and_document_but_the_rail_name_stays_remembered():
    html = _page("/decisions", query="repo=edge", scope_key="claude", peek="edge")
    assert re.search(r'<html [^>]*data-peek="EdgeSquare"', html) and 'data-peek-word="edge"' in html
    assert re.search(r'<div class="dpeek" data-peek-only>.*?이 화면만 EdgeSquare</div>', html)
    assert re.search(r'<span class="ptag" data-pc data-peek-only>.*?EdgeSquare · 잠시 보기</span>', html)
    # 레일 고르개는 기억한 값(판단 47) — 이름도 낱말도
    assert '<span class="dscn" data-scope-name>claude-home</span>' in html and 'data-scope-word="claude"' in html
    # 레일 줄은 고르개 뒤·「다른 저장소」 줄 앞(작업 7 보고 — order:1 로 아래 줄)
    assert html.index('class="dscope"') < html.index('class="dpeek"') < html.index('data-scope-others')


def test_peek_all_is_the_whole_scope_word():
    html = _page("/merge", query="repo=all", scope_key="edge", peek=scope.PEEK_ALL)
    band = _text(_band(html))
    assert "전체 일을 이 화면에서만 보는 중이다" in band and "기억한 저장소는 EdgeSquare 그대로" in band
    assert re.search(r'data-scope-to="all"[^>]*>전체로 바꾸기</a>', html)
    assert "EdgeSquare로 돌아가기" in band and 'href="/merge"' in _band(html)
    assert 'data-peek="전체"' in html and 'data-peek-word="all"' in html and "이 화면만 전체" in html


def test_peek_band_stays_on_the_single_issue_opened_from_the_peeked_list():
    html = _page("/issues/12", query="repo=edge", scope_key=None, peek="edge")      # 판단 48 — 연 이슈 정보에도 남는다
    assert _band(html) and "전체로 돌아가기" in _band(html)


def test_no_peek_no_marks():
    html = _page("/issues", scope_key="edge")
    assert not _band(html) and "data-peek" not in html and "잠시 보기" not in html and 'class="dpeek"' not in html


def test_peek_on_a_screen_that_does_not_follow_draws_nothing():
    """따라가지 않는 화면의 `?repo=` 는 본문을 바꾸지 않는다 — 띠가 서면 거짓말이다."""
    html = _page("/infra", query="repo=edge", scope_key="claude", peek="edge")
    # 머리 「따로 열기」 툴팁(이슈 #20297 설계 3.1 「이 화면만 따로 창으로 연다」)은 잠시 보기 표지가 아니다 — 떼고 잰다
    assert not _band(html) and "data-peek" not in html and "이 화면만" not in html.replace("이 화면만 따로 창으로 연다", "")


def test_relay_band_has_only_the_way_back(monkeypatch):
    """사외 길(판 6 전)은 쿠키가 안 남아 「X로 바꾸기」가 409 로 같은 주소를 다시 실을 뿐이다 — 단추를 걷고 「돌아가기」만 둔다(접두 붙은 주소)."""
    config.set_request_base("/r/abc", None)
    try:
        html = _page("/issues", query="view=made&repo=edge", scope_key=None, peek="edge")
    finally:
        config.set_request_base(None)
    band = _band(html)
    assert "EdgeSquare 일을 이 화면에서만 보는 중이다" in _text(band)
    assert "바꾸기" not in band and "data-scope-to" not in band
    assert re.search(r'<a [^>]*href="/r/abc/issues\?view=made"[^>]*data-peek-drop[^>]*>전체로 돌아가기</a>', band)


# ── 따라가지 않는 화면 줄(판단 66·67) ──────────────────────────────────

NOT_FOLLOW_LINE = "이 화면은 저장소를 가리지 않는다"


def _line(html):
    m = re.search(r'<p class="scnote"[^>]*>(.*?)</p>', html, re.S)
    return _text(m.group(1)) if m else None


def _plugin_paths():
    """플러그인이 등록한 메뉴 경로 — 판단 66 이 이름을 든 셋(`/dbbench`·`/db`·`/secretary`)과 `/gitbench`·`/assist` 는 늘 잰다(이 시험 설치에
    플러그인이 안 꽂혀도 규칙은 경로로 정한다). `/dbbench` 는 #20183 판 3 부터 `reg.scope_follow` 로 따라가는 화면이 되지만, 이 파일은
    플러그인이 더한 따라가는 화면을 비우고 재므로(fixture `clean`) 핵심 규칙만 본다 — 작업대 쪽은 `plugins/dbbench/tests/test_dbb_page.py`."""
    return {"/dbbench", "/db", "/secretary", "/gitbench", "/assist"}


def test_every_menu_screen_that_does_not_follow_has_the_line():
    """`ui.SUBNAV` 와 플러그인 경로를 돌며 줄 유무를 단언한다 — 새 화면은 기본으로 줄이 선다."""
    paths = {p for items in ui.SUBNAV.values() for p, _l, _i in items} | _plugin_paths()
    paths |= {"/infra/check", "/sessions", "/search", "/requests", "/new-screen-nobody-listed"}
    follow = {"/issues", "/decisions", "/merge", "/rules"}          # 규칙(이슈 #20293)도 보는 저장소를 따른다
    for path in sorted(paths):
        line = _line(_page(path, scope_key="claude"))
        if path in follow or path == "/keys":
            assert line is None, path
        elif path == "/gitbench":
            assert line == "이 화면의 저장소는 여기서 고른다 — 보는 저장소(claude-home)와 따로다", path
        else:
            assert line == f"{NOT_FOLLOW_LINE} — 보는 저장소(claude-home)와 상관없이 모든 저장소다", path


@pytest.mark.parametrize("path", ["/keys", "/show", "/show/abc/x.html", "/issues/12", "/issues/12/talk", "/issues/12/report/3",
                                  "/merge/40/gate", "/ai/s/abcd1234", "/decisions", "/issues", "/merge",
                                  "/skyline"])
def test_screens_without_the_line(path):
    assert _line(_page(path, scope_key="claude")) is None


def test_requests_screen_does_not_follow():
    """판단 67 — 내 요청은 따라가지 않는다(줄을 단다)."""
    # 다시 받지 않는 화면이라 고르개로 바꾸면 이름은 `scope.js` rename 이 `[data-scope-name]` 으로 간다(최종 리뷰 Important)
    assert re.search(r'<p class="scnote"[^>]*>.*<span data-scope-name>EdgeSquare</span>', _page("/requests", scope_key="edge"), re.S)
    assert _line(_page("/requests", scope_key="edge")) == f"{NOT_FOLLOW_LINE} — 보는 저장소(EdgeSquare)와 상관없이 모든 저장소다"


def test_line_names_all_when_nothing_is_remembered():
    assert _line(_page("/batch")) == f"{NOT_FOLLOW_LINE} — 보는 저장소(전체)와 상관없이 모든 저장소다"


def test_outside_a_request_there_is_no_line():
    ui.set_request_path(None)
    assert _line(ui.page("화면", "<p>x</p>")) is None


# ── 범위 밖 머리(판단 49) ──────────────────────────────────────────────

def _foreign(html):
    m = re.search(r'<div class="scforeign"[^>]*>.*?</div>', html, re.S)
    return m.group(0) if m else ""


@pytest.fixture
def two():
    conn = tracker.connect()
    a = tracker.create(conn, "엣지 일", size="S", tags="repo:edge")
    b = tracker.create(conn, "안 정한 일", size="S")
    conn.commit()
    conn.close()
    return a, b


def test_issue_info_out_of_scope_says_whose_work_and_offers_the_switch(two):
    a, _b = two
    ui.set_scope("claude", None)
    head = _foreign(issues.render_issue_detail("tok", a)[1])
    text = _text(head)
    assert "이 이슈는 EdgeSquare 일이다 · 보는 저장소(claude-home)는 그대로다." in text
    assert "<span data-scope-name>claude-home</span>" in head   # 고르개로 바꾸면 rename 이 함께 고친다
    assert re.search(r'<a [^>]*data-scope-to="edge"[^>]*>EdgeSquare로 바꾸기</a>', head)


def test_talk_face_carries_the_same_head(two):
    a, _b = two
    ui.set_scope("claude", None)
    _code, html = talkview.render_page("tok", a, agents={}, registry=None)
    assert "이 이슈는 EdgeSquare 일이다" in _text(_foreign(html))
    # 스크립트 없이 눌렀을 때의 주소는 지금 면이다 — 대화 면에서 누르면 대화 면의 잠시 보기(작업 8 리뷰 Minor 7)
    ui.set_request_path(f"/issues/{a}/talk")
    _code, html = talkview.render_page("tok", a, agents={}, registry=None)
    assert f'href="{ui.addr(f"/issues/{a}/talk?repo=edge")}"' in _foreign(html)
    ui.set_request_path(None)
    assert f'href="{ui.addr(f"/issues/{a}?repo=edge")}"' in _foreign(issues.render_issue_detail("tok", a)[1])


def test_no_head_inside_the_scope_or_on_all(two):
    a, b = two
    ui.set_scope("edge", None)
    assert not _foreign(issues.render_issue_detail("tok", a)[1])
    ui.set_scope(None, None)
    assert not _foreign(issues.render_issue_detail("tok", a)[1])
    ui.set_scope("edge", scope.PEEK_ALL)                 # 잠시 전체 — 보이는 범위가 전체다
    assert not _foreign(issues.render_issue_detail("tok", a)[1])


def test_undecided_issue_is_named_as_such(two):
    _a, b = two
    ui.set_scope("edge", None)
    head = _foreign(issues.render_issue_detail("tok", b)[1])
    text = _text(head)
    assert "이 이슈는 「안 정함」 칸이다 · 보는 저장소(EdgeSquare)는 그대로다." in text
    assert re.search(r'data-scope-to="undecided"[^>]*>안 정함으로 바꾸기</a>', head)     # 받침 있는 이름은 「으로」


def test_peek_at_the_issues_own_scope_draws_no_head(two):
    """잠시 본 범위와 이슈 범위가 같으면 머리가 없다. 이슈가 기억한 범위의 것이면(잠시 보기만 다르다) 띠가 이미 말한다 — 바꾸기가 돌아가기와 같다."""
    a, _b = two
    ui.set_scope("claude", "edge")
    assert not _foreign(issues.render_issue_detail("tok", a)[1])
    ui.set_scope("edge", "claude")
    assert not _foreign(issues.render_issue_detail("tok", a)[1])


# ── 목록 카드 머리(판단 81) ──────────────────────────────────────────

@pytest.fixture
def decs(monkeypatch):
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [])
    conn = tracker.connect()
    a = tracker.create(conn, "엣지 일", size="S", tags="repo:edge")
    did = tracker.add_decision(conn, a, title="물음", body="b", options=["가", "나"])
    conn.commit()
    yield conn, a, did
    conn.close()


def test_open_decisions_card_head_names_the_peeked_scope(decs):
    ui.set_request_path("/decisions")
    ui.set_scope("claude", "edge")
    html = decisions.render_page("tok", {})
    assert '<span class="card-title">EdgeSquare 답할 결정</span>' in html
    ui.set_scope("edge", None)                         # 기억한 범위면 종전 글
    assert '<span class="card-title">답할 결정</span>' in decisions.render_page("tok", {})


def test_record_view_from_the_closed_decision_alert_has_band_and_head(decs):
    """갈림길 2 — 범위 밖 닫힌 결정 알림은 `/decisions?f=all&d=<n>&repo=<낱말>` 로 와서 띠와 목록 머리를 그린다."""
    conn, _a, did = decs
    tracker.answer_decision(conn, did, answer="가", by="human")
    conn.commit()
    ui.set_request_path("/decisions")
    ui.set_request_query(f"f=all&d={did}&repo=edge")
    ui.set_scope("claude", "edge")
    html = decisions.render_page("tok", {"f": ["all"], "d": [str(did)]})
    assert _band(html) and "EdgeSquare 일을 이 화면에서만 보는 중이다" in _text(_band(html))
    assert re.search(r'<h2 class="pkh">.*?EdgeSquare 결정 · 전체</h2>', html)
    assert f'href="/decisions?f=all&amp;d={did}"' in _band(html)       # 돌아가기는 초점 행을 남긴다


# ── 범위를 바꾸는 본문 링크는 잠시 보기 동안 잠시 보기 주소(판단 24 — 기억은 띠의 바꾸기로만, 리뷰 Important 1) ─────────

def _links(html):
    return re.findall(r'<a [^>]*>', html)


def test_scope_to_links_are_plain_peek_links_during_a_peek():
    """한 규칙 한 자리(`flow_view.scope_to`) — 잠시 보기가 없으면 `POST /scope`(셸 스크립트가 쿠키를 바꾼다), 있으면 맨 잠시 보기 링크다.
    차례별 「안 정함 n」, 「저장소 없음」 빈 상태의 「안 정함 n건 보기」, 머지 큐 줄 없는 범위의 「전체 줄 보기」가 같은 길이다."""
    import flow_view
    import merge_queue

    def three():
        return (flow_view.unpicked_link("edge", 3, "tok"), flow_view.scope_empty("none", unpicked=3, token="tok"),
                merge_queue.no_lane_html("", "tok"))

    ui.set_scope("claude", None)                               # 잠시 보기 없음 — 범위를 바꾼다
    for html, word in zip(three(), ("undecided", "undecided", "all")):
        (a,) = [x for x in _links(html) if "repo=" in x]
        assert f'data-scope-to="{word}"' in a and 'data-scope-url="/scope"' in a and f"repo={word}" in a, html
        # 바꾼 범위의 이름도 싣는다 — 셸이 다른 칸을 그 이름으로 따라가게 한다(판 6 작업 3 고침, `wd:scope` 의 name). `data-scope-name` 이
        # 아닌 까닭: 그 속성은 「이름을 갈 자리」 표지라(`web/scope.js` `rename`) 링크 글이 범위 이름으로 덮인다
        assert f'data-scope-label="{"전체" if word == "all" else "안 정함"}"' in a and "data-scope-name" not in a, html
    ui.set_scope("claude", "edge")                             # 잠시 보기 — 맨 링크, 기억은 그대로
    for html, word in zip(three(), ("undecided", "undecided", "all")):
        (a,) = [x for x in _links(html) if "repo=" in x]
        assert "data-scope-" not in a and f'href="/{"merge" if word == "all" else "issues"}?repo={word}"' in a, html


def test_band_and_foreign_head_still_change_the_scope_during_a_peek(two):
    """띠의 「X로 바꾸기」와 범위 밖 머리의 「X로 바꾸기」는 이름 그대로 바꾸기다 — 잠시 보기 중에도 `POST /scope`."""
    a, _b = two
    html = _page("/issues", query="repo=edge", scope_key="claude", peek="edge")
    assert 'data-scope-to="edge"' in _band(html)
    ui.set_scope("claude", "")
    assert 'data-scope-to="edge"' in _foreign(issues.render_issue_detail("tok", a)[1])


def test_follow_set_is_the_same_in_the_script():
    """띠가 서는 자리(`ui.SCOPE_FOLLOW`)와 셸 스크립트가 잇는 자리(`web/scope.js` 의 `FOLLOW`·`FAMILY`)는 같은 셋이다."""
    names = "|".join(p.strip("/") for p in ui.SCOPE_FOLLOW)
    assert f"var FOLLOW=/^\\/({names})\\/?$/;" in ui.SCOPE_JS
    assert f"var FAMILY=/^\\/({names})(\\/|$)/;" in ui.SCOPE_JS
