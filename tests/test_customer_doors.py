"""다른 화면에서 고객 기록으로 들어오는 길(`customer_doors.py`, 이슈 #20796 판단 19) — 이슈 상세의 머리 줄과 「고객 고치기」·「고객 정하기」.
이름은 모두 지어냈다."""
import itertools
import re

import pytest

import console
import customer
import customer_doors
import issues
import plugin_registry
import tracker
import ui
from test_next_view import conn, _ok_sessions  # noqa: F401 — 픽스처(임시 DB·세션 목록 없음)
from test_page_acts import _fab, _names, _sec


class _Box:
    """`meeting_sheet` 대역 — 하나만 읽는 `title` 이 무엇을 물었는지 남긴다. 목록(`titles`)은 부르면 진다."""

    def __init__(self, texts):
        self.texts, self.asked = texts, []

    def title(self, mid):
        self.asked.append(mid)
        return {"id": mid, "title": self.texts[mid], "text": self.texts[mid]} if mid in self.texts else None

    def titles(self):
        raise AssertionError("이슈 상세는 회의록 목록을 읽지 않는다")


@pytest.fixture
def box(monkeypatch):
    got = _Box({"m1": "가온 단말 회의", "m2": "주간 점검"})
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_sheet", got)
    return got


def _issue(conn, title, **kw):  # noqa: F811
    iid = tracker.create(conn, title, size="M", **kw)
    tracker.update(conn, iid, state="doing")
    return iid


def _book(conn):  # noqa: F811
    return (customer.save(conn, 0, "가온물산", ["가온"]), customer.save(conn, 0, "마루운수", ["마루"]))


def _attach(conn, iid, pid):  # noqa: F811
    conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?, ?)", (iid, pid))
    conn.commit()


def _page(iid):
    return issues.render_issue_detail("tok", iid)[1]


def _head(html):
    return html[html.index('<div class="card id-head">'):html.index('<div class="id-grid">')]


def _line(html):
    """머리의 고객 줄 — 없으면 빈 글."""
    got = re.search(r'<span class="id-cu"[^>]*>.*?</span>', _head(html), re.S)
    return re.sub(r"<[^>]+>", "", got[0]) if got else ""


def _pick(html):
    return re.findall(r'<button type="button"[^>]*data-cu-pick[^>]*>.*?</button>', html, re.S)


def _acts(html):
    return _names(_sec(_fab(html), "fabhere")[2])


def test_no_names_means_nothing(conn, box):  # noqa: F811
    iid = _issue(conn, "가온 단말 수량표")
    html = _page(iid)
    assert "data-cu-pick" not in html and "wdCuPan" not in html and 'class="id-cu"' not in html and "고객 고치기" not in _acts(html)


def test_recognised_issue_has_link_menu_and_act(conn, box):  # noqa: F811
    a, _b = _book(conn)
    iid = _issue(conn, "가온 단말 수량표")
    html = _page(iid)
    assert _line(html) == "고객 가온물산" and f'href="/customers/{a}"' in _head(html)
    button, = _pick(html)
    assert f'data-kind="issue" data-key="{iid}"' in button and 'data-pact="id-cu"' in button and "고객 고치기" in button
    head = _head(html)
    assert head.index('<div class="id-mpanel">') < head.index(button) < head.index('<div class="id-tail"')
    assert "고객 고치기" in _acts(html)


@pytest.mark.parametrize("title", ["단말 수량표", "가온과 마루 합동 점검"])
def test_unrecognised_issue_only_offers_in_more_menu(conn, box, title):  # noqa: F811
    _book(conn)
    iid = _issue(conn, title)
    html = _page(iid)
    assert not _line(html)
    button, = _pick(html)
    assert "고객 정하기" in button and "data-pact" not in button
    assert not {"고객 고치기", "고객 정하기"} & set(_acts(html))


def test_issue_in_two_customers_shows_both_links(conn, box):  # noqa: F811
    a, b = _book(conn)
    iid = _issue(conn, "합동 점검")
    for key, name in (("p1", "가온 창고"), ("p2", "마루 배차")):
        _attach(conn, iid, tracker.project_create(conn, key, name))
    html = _page(iid)
    assert _line(html) == "고객 가온물산, 마루운수"
    assert f'href="/customers/{a}"' in _head(html) and f'href="/customers/{b}"' in _head(html)


def test_issue_from_a_meeting_reads_only_that_meeting(conn, box):  # noqa: F811
    _book(conn)
    iid = _issue(conn, "수량표 고치기", source="meeting:m1#0")
    assert _line(_page(iid)) == "고객 가온물산" and box.asked == ["m1"]


def test_issue_of_a_part_shows_the_joined_meetings_customer(conn, box, monkeypatch):  # noqa: F811
    """합친 회의록에 든 것(m2)에서 나온 이슈는 합친 회의록(m9)의 고객이고, 사람이 고친 것도 합친 회의록의 것을 따른다(이슈 #20811)."""
    _book(conn)
    monkeypatch.setattr(box, "title", lambda mid: {"id": "m9", "title": "가온 합본", "text": "가온 합본"} if mid in ("m2", "m9") else None)
    iid = _issue(conn, "수량표 고치기", source="meeting:m2#0")
    assert _line(_page(iid)) == "고객 가온물산"
    maru = conn.execute("SELECT id FROM customer WHERE name='마루운수'").fetchone()[0]
    customer.fix(conn, "meeting", "m9", maru)
    assert _line(_page(iid)) == "고객 마루운수"


def test_title_that_settles_it_reads_no_meeting(conn, box):  # noqa: F811
    _book(conn)
    iid = _issue(conn, "마루 배차 단말", source="meeting:m1#0")
    assert _line(_page(iid)) == "고객 마루운수" and box.asked == []


def test_received_request_with_a_known_customer_still_opens(conn, box):  # noqa: F811
    """나를 기다리는 받은 요청은 「지금 할 일」·「안 하고 닫기」·「완료」가 다 선다 — 고객 칸까지 넣으면 「이 화면」 칸이 넘친다."""
    _book(conn)
    iid = tracker.create(conn, "가온 단말 수량표", size="M", src=("web", tracker.PORTAL_MARK_HEAD + "you"))
    html = _page(iid)
    assert {"안 하고 닫기", "완료로 닫기"} <= set(_acts(html)) and len(_acts(html)) == ui.ACTS_MAX
    assert "고객 고치기" not in _acts(html)
    button, = _pick(html)                                   # 더 보기의 단추는 남는다
    assert "고객 고치기" in button


@pytest.mark.parametrize("pinned,go,done,close,cu", list(itertools.product(
    (False, True), (None, ("지금 할 일", "flag")), (False, True), (False, True), (False, True))))
def test_detail_acts_never_overflow(pinned, go, done, close, cu):
    acts = issues.detail_acts(1, pinned=pinned, go=go, done=done, close=close, cu=cu)
    ui._check_acts(acts)                                    # 넘치면 ValueError — 상세가 통째로 500 이 된다
    assert any(a[0] == "cu" for a in acts) == (cu and not (close and go and done))


def test_unreadable_customer_data_leaves_the_page(conn, box, monkeypatch, capsys):  # noqa: F811
    _book(conn)
    iid = _issue(conn, "가온 단말 수량표")
    monkeypatch.setattr(customer, "book", lambda c: 1 / 0)
    html = _page(iid)
    assert "가온 단말 수량표" in _head(html) and "data-cu-pick" not in html and not _line(html)
    assert "ZeroDivisionError" in capsys.readouterr().err


@pytest.mark.parametrize("change", ["name", "alias", "fix", "project"])
def test_cached_detail_is_rebuilt_when_the_customer_changes(conn, box, change):  # noqa: F811
    """미리 지어 둔 상세는 그 이슈의 지문(`console._pb_own`)이 같으면 옛 판을 먼저 낸다 — 이름·고친 연결·프로젝트 이름이 지문에 든다."""
    a, b = _book(conn)
    iid = _issue(conn, "가온 단말 수량표")
    pid = tracker.project_create(conn, "p1", "창고")
    _attach(conn, iid, pid)
    before = console._pb_own(iid)
    if change == "name":
        customer.save(conn, a, "가온상사", ["가온"])
    elif change == "alias":
        customer.save(conn, b, "마루운수", ["마루", "수량표"])
    elif change == "fix":
        customer.fix(conn, "issue", str(iid), b)
    else:
        conn.execute("UPDATE project SET name='마루 창고' WHERE id=?", (pid,))
    conn.commit()
    assert before and console._pb_own(iid) != before


def test_another_issues_fix_keeps_this_detail(conn, box):  # noqa: F811
    """한 이슈의 고객을 고쳤다고 지어 둔 상세가 모두 낡지 않는다 — 프로젝트·회의록의 고친 연결은 지문에 든다."""
    a, _b = _book(conn)
    iid, other = _issue(conn, "수량표"), _issue(conn, "점검표")
    before = console._pb_own(iid)
    customer.fix(conn, "issue", str(other), a)
    conn.commit()
    assert console._pb_own(iid) == before
    for kind, key in (("meeting", "m2"), ("project", "p9"), ("issue", str(iid))):
        customer.fix(conn, kind, key, a)
        conn.commit()
        after = console._pb_own(iid)
        assert after != before, kind
        before = after


def test_meeting_lines_and_buttons(conn):  # noqa: F811
    a, _b = _book(conn)
    whos = customer_doors.meeting("m1", "가온 단말 회의")
    assert whos == ((a, "가온물산"),)
    assert customer_doors.meeting("m2", "주간 점검") == ()
    assert "고객 정하기" in customer_doors.pick_button("meeting", "m2", ())
