"""이슈 목록의 「요건」 거르기 칩·요건 행 알약·빈 목록(이슈 #1556, Task 14 2부).

모양의 계약은 승인된 시안 r2(`specs/2026-11-08-requirement-card-mockups/decisions.md`) 19·20·21·43·44·45번이다.
화면 이름은 사용자가 정한 그대로 — 칩 「요건」(옛 「요건만」 아님), 끄는 단추 「요건 필터 끄기」."""
import html as _html
import re
from urllib.parse import parse_qs, urlparse

import pytest

import issues
import tracker
import ui

TOK = "tok"


def _new(conn, title, **kw):
    kw.setdefault("size", "S")
    return tracker.create(conn, title, **kw)


def _chip_hrefs(html):
    """{칩 글: (href 쿼리 사전, 켜짐 여부)} — `_chip` 이 낸 `<a class="chip…">` 만."""
    out = {}
    # 켜진 칩은 aria-current 와 글 앞 check 아이콘을 단다(`ui.filter_chip`, 이슈 #20007 판 3)
    for cls, href, label in re.findall(r'<a class="chip( on)?"(?: aria-current="true")? href="([^"]*)">(?:<span class="msr" aria-hidden="true">check</span>)?([^<]*)</a>', html):
        q = parse_qs(urlparse(_html.unescape(href)).query)
        out[_html.unescape(label)] = ({k: v[0] for k, v in q.items()}, bool(cls))
    return out


def _chips(**kw):
    conn = tracker.connect()
    try:
        return _chip_hrefs(issues._filter_chips(conn, kw.pop("state", None), kw.pop("tag", None),
                                                kw.pop("q", None), kw.pop("kind", None), **kw))
    finally:
        conn.close()


def _search_form(html):
    return html.split('class="searchbar">', 1)[1].split("</form>", 1)[0]


# ── 칩 자리와 켜짐 ───────────────────────────────────────────────────────────────────────

def test_req_chip_sits_after_states_before_archive(conn):
    html = issues.render_issues_page(TOK)
    first_row = html.split('<div class="chips scrollx">', 1)[1].split("</div>", 1)[0]
    labels = [_html.unescape(x) for x in re.findall(r'<a class="chip(?: on)?"(?: aria-current="true")? href="[^"]*">(?:<span class="msr" aria-hidden="true">check</span>)?([^<]*)</a>', first_row)]
    states = ["열림", "진행", "예약", "보류", "닫힘 · 일 아직", "완료"]      # 「예약」은 상태가 아니라 계산한 사실이지만 같은 줄에 선다(이슈 #20018)
    assert labels[:len(states) + 3] == ["전체"] + states + ["요건", "보관함"]
    assert "요건만" not in html


def test_req_chip_off_by_default_on_when_filtered(conn):
    off = _chips()
    assert off["요건"] == ({"req": "1"}, False)
    assert off["전체"][1] is True
    on = _chips(req_only=True)
    assert on["요건"][1] is True
    # 켜진 칩을 누르면 끈다 — 남는 칸이 없으니 옛 목록(view=list)으로
    assert on["요건"][0] == {"view": "list"}
    # 「요건」이 켜지면 「전체」는 꺼진 것으로 낸다(두 칩이 같이 파래지면 화면이 두 말을 한다)
    assert on["전체"][1] is False


# ── 시안 43번: 다른 칩과 서로 싣는 규칙(규칙 하나에 단언 하나) ─────────────────────────────

def test_req_combines_with_state_chip(conn):
    on = _chips(req_only=True)
    assert on["완료"][0] == {"state": "done", "req": "1"}


def test_req_chip_keeps_state_when_toggled(conn):
    assert _chips(state="done")["요건"][0] == {"state": "done", "req": "1"}
    assert _chips(state="done", req_only=True)["요건"][0] == {"state": "done"}


def test_all_chip_clears_req(conn):
    assert "req" not in _chips(req_only=True)["전체"][0]


def test_tag_chip_carries_req(conn):
    _new(conn, "태그 단 것", tags="kb")
    assert _chips(req_only=True)["#kb"][0] == {"tag": "kb", "req": "1"}


def test_kind_chip_carries_req(conn):
    label = tracker.KIND_LABEL[tracker.TASK_KINDS[0]]
    assert _chips(req_only=True)[label][0] == {"kind": tracker.TASK_KINDS[0], "req": "1"}


def test_project_chip_carries_req(conn):
    tracker.project_create(conn, "pk", "프로젝트")
    assert _chips(req_only=True)["@pk"][0] == {"project": "pk", "req": "1"}


def test_owner_chip_carries_req(conn):
    on = _chips(req_only=True)
    assert on["직접"][0] == {"owner": "me", "req": "1"}
    assert on["클로드"][0] == {"owner": "claude", "req": "1"}
    assert on["미정"][0] == {"owner": "none", "req": "1"}


def test_filter_field_keeps_req_in_the_address(conn):
    """검색 폼은 도구줄 거르기 칸이 대신한다(이슈 #2344 판단 34) — 칸은 폼이 아니라 지금 주소의 `q` 만 바꾼다(issuefind.js
    `withQ`). 그래서 요건 거르기(`req=1`)는 주소에 남은 채 몸통 조각을 받는다 — 몸통의 칩이 `req` 를 싣는다."""
    html = issues.render_issues_page(TOK, req_only=True, q="x")
    assert 'class="searchbar"' not in html and "data-wd-filter" in html
    assert 'req=1' in issues.render_issues_page(TOK, req_only=True, q="x", frag=True)


def test_archive_chip_clears_req(conn):
    assert _chips(req_only=True)["보관함"][0] == {"archived": "1"}
    # 보관함 안에서 「요건」을 누르면 보관함을 싣지 않는다(보관함은 다른 화면)
    assert "archived" not in _chips(archived=True)["요건"][0]


def test_expand_and_merge_do_not_carry_req(conn):
    on = _chips(req_only=True)
    assert on["후속 펼치기"][0] == {"expand": "1"}
    assert on["병합 모드"][0] == {"merge": "1"}


def test_req_chip_does_not_carry_expand_or_merge(conn):
    assert _chips(expand=True)["요건"][0] == {"req": "1"}
    assert _chips(merge=True)["요건"][0] == {"req": "1"}


def test_row_back_carries_req(conn):
    """행 폼(완료·판정)이 돌아올 자리도 거르기를 싣는다 — ✓ 하나에 거르기가 풀리면 안 된다."""
    _new(conn, "요건 하나", is_req=1)
    html = issues.render_issues_page(TOK, req_only=True)
    assert '<input type="hidden" name="back" value="/issues?req=1">' in html
    assert issues.safe_back("/issues?req=1") == "/issues?req=1"


# ── 거른 목록 ────────────────────────────────────────────────────────────────────────────

def test_req_list_shows_only_requirements(conn):
    r = _new(conn, "요건 가", is_req=1)
    n = _new(conn, "일반 나")
    html = issues.render_issues_page(TOK, req_only=True)
    assert f'href="/issues/{r}"' in html and "요건 가" in html
    assert f'href="/issues/{n}"' not in html and "일반 나" not in html
    # 거르면 순서 끌기를 잠근다(일부만 보이는 목록에 순번을 다시 매기면 안 보이는 이슈와 꼬인다)
    assert "data-reorder" not in html


def test_req_list_keeps_requirement_that_starts_a_chain(conn):
    """요건이 사슬 시작점이고 후속이 열려 있어도, 거른 목록은 대표(후속)로 접지 않고 요건 자신을 낸다."""
    r = _new(conn, "사슬 시작 요건", is_req=1, state="done")   # 닫힌 시작점 + 열린 후속 = 접으면 후속이 대표
    tail = _new(conn, "후속 판", parent_id=r)
    html = issues.render_issues_page(TOK, req_only=True)
    # 후속이 열린 닫힌 요건은 「닫힘 · 일 아직」 줄로 간다(이슈 #20270)(완료 행은 싣지 않는다 — 이슈 #2344 판단 35) — 후속이 대표로 서지 않는다.
    # 거르기가 끌기를 잠가 줄은 완료가 있을 때만 서고, 요건 거르기는 링크가 못 실어 수 없이 낱말만 낸다
    assert '<span>닫힘 · 일 아직 — 이어 생긴 이슈가 아직 열려 있다</span>' in html and "일 아직 <b>" not in html
    assert f'href="/issues/{r}"' not in html
    assert f"#{tail} 후속 판" not in html
    assert f'href="/issues/{r}"' in issues.render_issues_page(TOK, req_only=True, state="pend")


def test_req_and_done_state_is_closed_requirements(conn):
    _new(conn, "열린 요건", is_req=1)
    _new(conn, "닫힌 요건", is_req=1, state="done")
    _new(conn, "닫힌 일반", state="done")
    html = issues.render_issues_page(TOK, state="done", req_only=True)
    assert "닫힌 요건" in html
    assert "열린 요건" not in html and "닫힌 일반" not in html


# ── 시안 20·45번: 요건 행 알약 ──────────────────────────────────────────────────────────

_PILL = '<span class="pill idle">요건</span>'


def _row(html, iid):
    m = re.search(rf'<div class="row[^"]*" data-key="issue-{iid}".*?<div class="row-detail">', html, re.S)
    assert m, iid
    return m.group(0)


def test_pill_on_requirement_row_only(conn):
    r = _new(conn, "요건 행", is_req=1)
    n = _new(conn, "일반 행")
    html = issues.render_issues_page(TOK)
    assert f'#{r} 요건 행</a> {_PILL}</div>' in _row(html, r)
    assert _PILL not in _row(html, n)


def test_pill_on_collapsed_chain_root_requirement(conn):
    """접힌 사슬은 굵은 제목이 시작점이다 — 시작점이 요건이면 굵은 제목 끝에, └ 줄(후속)엔 안 붙는다.
    (시작점이 닫혀 있어야 표시 행이 후속이 된다 — 미완이 둘이면 최소 id 인 시작점이 대표다.)"""
    r = _new(conn, "시작 요건", is_req=1, state="done")
    tail = _new(conn, "후속", parent_id=r)
    row = _row(issues.render_issues_page(TOK), tail)
    assert f'#{r} 시작 요건</a> {_PILL}</div>' in row
    assert f'#{tail} 후속</a></div>' in row


# ── 시안 21·44번: 빈 목록 ────────────────────────────────────────────────────────────────

def _empty(html):
    return html.split('<p class="empty">', 1)[1].split("</div>", 1)[0]


def _next(href, text):
    """빈 자리의 다음 동작 단추(단추 규칙 1-8, 이슈 #20506)."""
    return ui.next_link("filter_list_off", text, href)


def test_empty_req_list_says_how_to_make_one(conn):
    _new(conn, "일반만 있다")
    card = _empty(issues.render_issues_page(TOK, req_only=True))
    assert card.startswith("요건이 아직 없다</p>")
    assert "「요건으로 지정」" in card and "<code>issue-new --req new</code>" in card
    assert _next("/issues?view=list", "요건 필터 끄기") in card
    assert "검색어 지우기" not in card and "요건만" not in card


def test_empty_req_list_off_link_keeps_other_filters(conn):
    card = _empty(issues.render_issues_page(TOK, state="hold", req_only=True))
    assert _next("/issues?state=hold", "요건 필터 끄기") in card


def test_empty_req_list_with_other_filter_does_not_say_none_yet(conn):
    _new(conn, "열린 요건", is_req=1)
    card = _empty(issues.render_issues_page(TOK, state="hold", req_only=True))
    assert card.startswith("조건에 맞는 요건이 없다</p>")
    assert "아직 없다" not in card


def test_empty_req_search_clears_query_keeps_req(conn):
    _new(conn, "디바이스 공유", is_req=1)
    card = _empty(issues.render_issues_page(TOK, q="iM뱅크", req_only=True))
    assert card.startswith("「iM뱅크」에 맞는 요건이 없다</p>")
    assert _next("/issues?req=1", "검색어 지우기") in card
    assert "요건이 아직 없다" not in card


def test_other_empty_states_unchanged(conn):
    assert "아직 이슈가 없다" in issues.render_issues_page(TOK)
    assert "「없는말」에 맞는 이슈가 없다" in issues.render_issues_page(TOK, q="없는말")   # 공용 0건 줄(#20007 판 3)


# ── 콘솔 배선: `req=1` 만 켠다 ───────────────────────────────────────────────────────────

@pytest.fixture
def live():
    from helpers import LiveConsole
    with LiveConsole() as lc:
        yield lc


def test_console_req_query_wires_filter(conn, live):
    _new(conn, "요건 라", is_req=1)
    _new(conn, "일반 마")
    code, _h, body = live.request("GET", "/issues?req=1", {})
    assert code == 200
    assert "요건 라" in body and "일반 마" not in body
    # 모르는 값은 끈 것으로 본다
    code, _h, body = live.request("GET", "/issues?req=yes", {})
    assert code == 200
    assert "요건 라" in body and "일반 마" in body
