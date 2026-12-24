"""알림함 거르기 칸(이슈 #20007 판 4, 시안 `specs/2026-12-06-screen-find-mockups/decisions.md` 판단 30·37·40·41·45).

- 이슈 묶음은 번호 앞자리와 이슈 제목으로, 묶음 밖 알림은 화면에 보이는 첫 줄로 걸린다. 본문은 안 본다.
- 실린 50줄 밖까지 서버가 거르고, 표지의 수는 거른 전체의 묶음 수다.
- 칩과 AND 이고 화면의 링크가 모두 글을 지닌다. 0건이어도 칩 줄은 남는다.
- 치는 동안의 화면 몫(web/listfind.js)은 `test_listfind_js.py` 가 잰다.
"""
import datetime as dt
import re
import sqlite3
import urllib.parse

import notifications
import notify
import tracker
import ui
from helpers import LiveConsole

Q = "%EA%B0%80%20%26"          # 「가 &」


def _at(i):
    """어제 10시에서 i 분 뒤 — 원장 보존(30일)에 걸리지 않게 오늘에서 만들고, 접기(같은 날 같은 제목)가 자정을 넘지 않게 낮에 둔다."""
    return (dt.datetime.combine(dt.date.today() - dt.timedelta(days=1), dt.time(10)) + dt.timedelta(minutes=i)).isoformat()


def _put(*rows):
    """(종류, 제목[, 이슈 번호[, 본문]]) 들을 차례대로(뒤가 새것) 원장에 넣는다."""
    c = tracker.connect()
    try:
        for i, (kind, title, *rest) in enumerate(rows):
            notify._store(c, _at(i), kind, title, rest[1] if len(rest) > 1 else "", "", 3, rest[0] if rest else None, "", "")
        c.commit()
    finally:
        c.close()


def _issue(title, iid=None):
    c = tracker.connect()
    try:
        got = tracker.create(c, title, size="M")
        if iid:
            c.execute("UPDATE issue SET id=? WHERE id=?", (iid, got))
            c.commit()
        return iid or got
    finally:
        c.close()


def _frag(q="", **kw):
    return notifications.render_list_fragment("tok", q=q, **kw)


def _mark(html):
    m = re.search(r'<i hidden data-wd-total="([^"]*)" data-q="([^"]*)"></i>', html)
    return m.groups()


def _names(html):
    """화면에 서는 줄 — 묶음은 이슈 제목, 묶음 밖 알림은 첫 줄."""
    return re.findall(r'data-title="([^"]*)"', html)


# ── 무엇으로 걸리나 ─────────────────────────────────────────────────────────

def test_groups_match_by_number_prefix_and_issue_title_not_by_the_notice_title():
    a, b = _issue("관제소 찾기", 7123), _issue("회의록 정리", 7200)
    _put(("decision", "결정이 왔다", a), ("merge", "머지 끝", b))
    for q in ("712", "#712", "#7123", "관제소 712", "찾기  관제소"):
        assert (_names(_frag(q)), _mark(_frag(q))[0]) == (["관제소 찾기"], "1"), q
    assert _names(_frag("7")) == ["회의록 정리", "관제소 찾기"]             # 새것 먼저
    assert _names(_frag("123")) == []                                  # 번호는 앞자리로만
    assert _names(_frag("결정이")) == []                                 # 묶음의 이름은 이슈 제목이다


def test_rows_outside_groups_match_by_the_first_line_on_screen():
    _put(("batch", "🔴 Push 실패", None, "본문에만 있는 낱말 712"), ("cal_soon", "곧 시작: 회의"),
         ("decision", "지워진 이슈 소식", 999999))
    assert _names(_frag("push")) == ["기록 · Push 실패"]                  # 대소문자 무시, 머리 이모지는 화면에 없다(폰 꼴 제목)
    assert _names(_frag("🔴")) == []
    assert _names(_frag("지워진")) == ["답 필요 · 지워진 이슈 소식"]        # 지워진 이슈는 번호 없이 원장 제목이 대상이다
    assert _names(_frag("999999")) == []                                # 없는 이슈의 번호로는 안 걸린다


def test_body_text_does_not_match():
    a = _issue("이름")
    _put(("batch", "배치 결과", None, "비밀낱말"), ("decision", "결정", a, "비밀낱말"))
    html = _frag("비밀낱말")
    assert _names(html) == [] and _mark(html) == ("0", "비밀낱말")


def test_server_and_row_attributes_agree():
    """화면 맞춤(JS `match`)은 행의 `data-ids`·`data-title` 만 본다 — 서버가 고른 줄과 같은 답이어야 한다."""
    a = _issue("관제소 712 찾기")
    _put(("decision", "결정", a), ("batch", "✅ 배치 712"), ("batch", "그 밖"))
    html = _frag()
    rows = [(re.search(r'data-ids="([^"]*)"', t), re.search(r'data-title="([^"]*)"', t).group(1))
            for t in re.findall(r"<[a-z]+ [^>]*data-title=[^>]*>", html)]
    for q in ("712", f"#{a}", "배치", "관제소 찾기", "없는 글"):
        want = [t for m, t in rows if tracker.filter_match(q, t, (m.group(1),) if m else ())]
        assert _names(_frag(q)) == want, q


# ── 실린 줄 밖·수·더 보기 ───────────────────────────────────────────────────

def test_a_group_beyond_the_first_page_is_found_and_the_total_is_for_everything():
    far, near = _issue("먼 관제소"), _issue("가까운 관제소")
    _put(("decision", "옛 결정", far), ("batch", "관제소 배치"),
         *[("batch", f"채움 {i:03d}") for i in range(60)],
         ("decision", "결정 하나", near), ("merge", "머지 하나", near))
    assert "먼 관제소" not in _names(_frag())
    html = _frag("관제소")
    assert _names(html) == ["가까운 관제소", "기록 · 관제소 배치", "먼 관제소"]
    assert _mark(html) == ("3", "관제소")                                 # 알림 넷, 묶음 둘 + 묶음 밖 하나
    assert "알림 2건" in html and "data-wd-nmore" not in html
    html = _frag("채움", n=50)
    assert len(_names(html)) == 50 and _mark(html)[0] == "60"           # 수는 그린 줄이 아니라 전체다
    assert f'href="/notifications?n=100&amp;q={"%EC%B1%84%EC%9B%80"}" data-keepq>더 보기(다음 50)</a>' in html
    assert "data-wd-nmore" not in _frag("채움", n=100)


def test_more_address_keeps_kinds_and_text():
    _put(*[("merge", f"가 & {i:03d}") for i in range(51)])
    assert f'<div class="btns" data-wd-nmore><a class="btn ghost wide" href="/notifications?n=100&amp;kind=merge&amp;q={Q}" data-keepq>' \
        in _frag("가 &", kind="merge")


def test_without_text_the_mark_is_blank_and_the_list_is_as_before():
    assert _mark(_frag("  ")) == ("", "")
    assert notifications.EMPTY_ALL in _frag() and notifications.EMPTY_FILTER in _frag(kind="merge_fail")
    _put(*[("batch", f"알림 {i:03d}") for i in range(51)])
    html = _frag()
    assert _mark(html) == ("", "") and len(_names(html)) == 50 and 'href="/notifications?n=100" data-keepq>' in html
    assert html.startswith("<i hidden ") and 'data-subj="알림이" hidden>' in html


# ── 칩·종류 더 ──────────────────────────────────────────────────────────────

def test_text_and_chips_are_both_required_and_every_link_keeps_the_text():
    _put(("decision", "가 & 결정"), ("merge", "가 & 머지"), ("decision", "나 결정"))
    html = notifications.render_page("tok", kind="decision", q=" 가 & ")
    assert _names(html) == ["답 필요 · 가 &amp; 결정"] and _mark(html) == ("1", "가 &amp;")
    hrefs = re.findall(r'<a [^>]*href="(/notifications(?:\?[^"]*)?)" data-keepq>', html)
    # 해제, 칩 다섯(모두 + 갈래 넷), 모두 보기
    assert len(hrefs) == 7 and all(h.endswith(f"q={Q}") for h in hrefs)
    assert f'href="/notifications?lane=ask&amp;kind=decision&amp;q={Q}" data-keepq' in html     # 갈래 칩은 종류·글을 지닌다
    form = html[html.index('<form class="nmore-list"'):]
    assert '<input type="hidden" name="q" value="가 &amp;" data-keepq>' in form[:form.index("</form>")]
    lane = notifications.render_page("tok", lane="ask", q=" 가 & ")
    assert _names(lane) == ["답 필요 · 가 &amp; 결정"]                                       # 갈래·글 AND
    form = lane[lane.index('<form class="nmore-list"'):]
    assert '<input type="hidden" name="lane" value="ask">' in form[:form.index("</form>")]


def test_more_kinds_chip_says_how_many_boxes_are_checked_and_has_no_icon():
    def head(*kinds):
        return re.search(r'<summary class="chip( on)?" data-more-n>(.*?)</summary>', notifications.render_page("tok", kind=kinds)).groups()
    check = ui.icon("check")
    assert head() == (None, "종류 더")
    assert head("merge") == (" on", check + "종류 더 · 1")
    assert head("merge", "batch", "ci") == (" on", check + "종류 더 · 3")
    assert head("decision", "decision_resume") == (" on", check + "종류 더 · 2")     # 목록이 모든 종류라 칩으로 접지 않는다


# ── 쪽 꼴 ──────────────────────────────────────────────────────────────────

def test_page_order_box_and_folded_sections():
    _put(("decision", "결정 하나"))
    c = tracker.connect()
    try:
        tracker.setting_set(c, "notify.min_prio", "5")                 # 경고 줄이 서게
    finally:
        c.close()
    html = notifications.render_page("tok", kind="decision", q="결정")
    marks = ["답 필요·이상 1건", '<div class="fbox-bar"><div class="fbox"', "결정 알림만 보는 중", '<div class="chips nchips">',
             '<div data-wd-nlist><i hidden data-wd-total="1" data-q="결정"></i><div data-rows', 'data-subj="알림이" hidden>',
             '<div data-wd-fhide><div class="alert">', "<summary>알림 설정</summary>",
             f"</details></div><script>{ui.FILTERBOX_JS}</script><script>{ui.LISTFIND_JS}</script>"]
    at = [html.index(m) for m in marks]
    assert at == sorted(at), at
    inp = re.search(r"<input [^>]*data-wd-filter[^>]*>", html).group(0)
    assert 'placeholder="이슈 번호·제목 필터"' in inp and 'data-unit="알림 묶음"' in inp and 'value="결정"' in inp
    assert 'data-wd-lst="[data-wd-nlist]"' in inp
    assert "[data-wd-nmore][hidden]{display:none}" in notifications._CSS     # `.btns` 는 flex 라 [hidden] 을 이긴다


def test_zero_line_stands_in_the_list_and_chips_stay():
    _put(("decision", "결정 하나"))
    html = notifications.render_page("tok", q="없는 글")
    root = html[html.index("<div data-wd-nlist>"):html.index("<div data-wd-fhide>")]
    assert '<p data-wd-fzt>「없는 글」에 맞는 알림이 없다</p>' in root and "통합 검색에서 「없는 글」 찾기" in root
    assert "data-rows" not in root and notifications.EMPTY_ALL not in root and _mark(root) == ("0", "없는 글")
    assert '<div class="chips nchips">' in html and "답 필요·이상 1건" in html        # 머리 수는 거르기와 상관없다(판단 40)


def test_read_all_button_names_everything_it_will_change_while_filtering():
    a = _issue("이슈")
    _put(("decision", "결정 하나", a), ("decision", "결정 하나", a), ("batch", "배치"), ("merge", "머지"), ("merge", "머지 둘"))
    plain = notifications.render_page("tok")
    assert "답 필요·이상 1건" in plain                                      # 같은 날 같은 제목은 한 줄, 배치·머지는 기록
    assert '<span data-wd-readall data-n="4">모두 읽음</span></button>' in plain
    html = notifications.render_page("tok", q="머지")                        # 거른 것 가운데 안 읽은 줄만 — 글을 지우면 `data-n`
    assert '<span data-wd-readall data-n="4">2건 모두 읽음</span></button>' in html and '<i hidden data-wd-unread="2"></i>' in html
    none = notifications.render_page("tok", q="없는 글")
    assert 'data-keep-label="risk" disabled>' in none and '>0건 모두 읽음</span>' in none      # 0건이면 못 누른다(이슈 #20680)
    kind = notifications.render_page("tok", kind="merge")
    assert '<span data-wd-readall data-n="2" data-kinds>2건 모두 읽음</span>' in kind
    assert "data-wd-readall" not in notifications.render_page("tok", lane="log").split("<script>")[0]     # 「이 갈래 읽음」이 같은 일을 한다
    assert '>1,234건 모두 읽음</span>' in notifications._read_all_form("tok", 1234, "가")


def _unread(q="", kind=""):
    c = tracker.connect()
    try:
        k = notifications.parse_kinds(kind)
        return notifications._unread_of(notifications._found(c, k, q, None)[0]) if q else notifications._found_unread(c, k, None)
    finally:
        c.close()


def test_read_all_changes_only_what_the_filter_shows_and_can_be_undone():
    """0건을 걸고 눌러 전부가 읽음이 되던 것(이슈 #20680 D2) — 거른 것만 바꾸고, 방금 읽은 것만 되돌린다."""
    _put(("batch", "배치"), ("merge", "머지"), ("merge", "머지 둘"), ("decision", "결정 하나"))
    assert notifications.handle_read({"all": ["1"], "q": ["없는 글"]}) == (200, "", "/notifications?q=" + urllib.parse.quote("없는 글"))
    assert _unread() == 4
    _c, _b, loc = notifications.handle_read({"all": ["1"], "q": ["머지 둘"]})
    first = loc.split("read=")[1]
    assert _unread() == 3 and _unread("머지 둘") == 0
    _c, _b, loc = notifications.handle_read({"all": ["1"], "kind": ["merge"], "q": [""]})
    assert loc.startswith("/notifications?kind=merge&read=") and _unread() == 2
    _c, _b, loc = notifications.handle_read({"all": ["1"], "q": [""]})
    assert _unread() == 0
    page = notifications.render_page("tok", read=loc.split("read=")[1])
    assert "2건을 읽음으로 바꿨다" in page and 'name="undo" value="' + loc.split("read=")[1] in page
    assert notifications.handle_read({"undo": [loc.split("read=")[1]], "q": [""]}) == (200, "", "/notifications")
    assert _unread() == 2                                            # 앞서 읽은 둘은 그대로 읽음이다
    assert "읽음으로 바꿨다" not in notifications.render_page("tok", read=loc.split("read=")[1])      # 되돌린 뒤에는 줄이 없다
    for bad in ("", "x", first[:19], "%"):                           # 꼴이 다르면 아무것도 안 되돌린다(초까지면 한 줄 읽음과 겹친다)
        notifications.handle_read({"undo": [bad]})
    assert _unread() == 2


def test_text_is_escaped_everywhere():
    _put(("batch", 'a<b>"x"</b>'))
    q = 'a<b>"x"'
    for html in (notifications.render_page("tok", q=q), notifications.render_page("tok", q='"><img src=x>'), _frag(q)):
        assert "<b>\"x\"" not in html and "<img src=x" not in html
    assert _names(_frag(q)) == ["기록 · a&lt;b&gt;&quot;x&quot;&lt;/b&gt;"]
    assert _mark(_frag(q)) == ("1", "a&lt;b&gt;&quot;x&quot;")


# ── 라우트·실패 ─────────────────────────────────────────────────────────────

def test_route_serves_the_page_and_the_bare_fragment():
    _put(("decision", "가 & 결정"), ("merge", "가 & 머지"), ("decision", "나 결정"))
    with LiveConsole() as c:
        st, page = c.get(f"/notifications?kind=decision&q={Q}")
        fst, frag = c.get(f"/notifications?kind=decision&q={Q}&frag=list")
        _st, other = c.get(f"/notifications?q={Q}&frag=rows")
    assert (st, fst) == (200, 200)
    assert page.startswith("<!doctype html>") and _names(page) == ["답 필요 · 가 &amp; 결정"]
    assert frag.startswith('<i hidden data-wd-total="1" data-q="가 &amp;"></i>') and _names(frag) == ["답 필요 · 가 &amp; 결정"]
    assert "<html" not in frag and "<script" not in frag and "data-wd-fbox" not in frag
    assert other.startswith("<!doctype html>")                           # 모르는 조각 이름은 쪽이다


def test_failure_is_500_for_the_fragment_and_a_readable_page_otherwise(monkeypatch):
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is <locked>")
    monkeypatch.setattr(notify, "recent", boom)
    with LiveConsole() as c:
        fst, frag = c.get(f"/notifications?q={Q}&frag=list")
        st, page = c.get(f"/notifications?kind=merge&q={Q}")
    assert fst == 500 and "data-wd-total" not in frag and "<html" not in frag and "database is &lt;locked&gt;" in frag
    assert st == 200 and notifications.LOAD_FAIL in page
    assert f'href="/notifications?kind=merge&amp;q={Q}" data-keepq>다시 읽기</a>' in page
    assert "data-wd-fbox" not in page.split("<body", 1)[-1].split("nfail", 1)[0]       # 거를 목록이 없으면 칸도 없다


def test_read_all_button_icon_is_done_all():
    """이슈 #20279 판 2 어긋남 23 — 「모두 읽음」은 `done_all`(일괄), `check` 는 개별 완료 몫이고 글자는 남는다."""
    h = notifications._read_all_form("tok", 3, "")
    assert 'data-keep-label="risk"' in h and ui.icon("done_all") in h and ui.icon("check") not in h and "모두 읽음" in h
