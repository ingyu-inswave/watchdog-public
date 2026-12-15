"""화면 마킹 요청 — 담당자가 받는 카드와 「안 하고 닫기」(이슈 #20442 작업 4, 판단 19·22~32).

나는 bob(관제소 담당자)이고 alice 가 마크 묶음을 보냈다. 받은 카드는 마크마다 번호·그림·메모·화면을 찍은 차례로 보이고, 선택자와 좌표는 카드
끝에 한 번 접힌다. 「안 하고 닫기」는 나를 기다리는 받은 요청에만 서고 「절단」으로 닫는다.
"""
import re

import pytest

import issues
import markreq
import newissue
import tracker
from test_screensend_recv import _detail, _meta, _no_sessions, _session, _text  # noqa: F401 — fixture
from test_screensend_team import REQ, SID, _screen_send, desk  # noqa: F401 — fixture

MK = 160
PORTAL_ID = 161
JPG = b"\xff\xd8\xff\xe0JPEG"
PIC1, PIC2 = "mark-20261215-170102-1.jpg", "mark-20261215-170102-2.jpg"


def _mark(**kw):
    m = {"memo": "목록이 안 보인다", "path": "/issues", "title": "이슈", "vw": 1280, "vh": 900,
         "selector": "div.rows > a:nth-child(3)", "excerpt": "누른 곳의 글", "rect": (10, 20, 300, 40),
         "pic": PIC1, "nopic": "", "masked": 0, "login": "", "when": "", "portal": 0}
    return {**m, **kw}


WHOLE = _mark(selector="", excerpt="", rect=None, memo="화면 전체가 느리다", pic=PIC2, path="/sessions", title="세션")
NOPIC = _mark(pic="", nopic="user", memo="그림은 뺀다", selector="#a", excerpt="", rect=None)
PORTAL = _mark(path="https://portal.example/builds?x=1", title="빌드", pic="", nopic="", login="carol", when="2026-12-15T17:01:02",
               portal=77, selector="#run", excerpt="", rect=None, memo="빌드 칸이 잘린다")
PORTAL_BAD = _mark(path="javascript:alert(1)", title="가짜", pic="", nopic="", login="carol", when="2026-12-15T17:01:02", portal=78,
                   selector="", excerpt="", rect=None, memo="주소가 이상하다")
SCRIPT = "<script>alert(1)</script>"


def _send(c, marks, iid=MK, by="alice", src=tracker.MARK_SEND_SRC, **kw):
    _screen_send(c, iid, by, src=src, body=markreq.body(marks), title=markreq.title(marks), **kw)
    return iid


def _card(c, iid=MK):
    """상세의 본문 자리 — 받은 카드와 본문."""
    return _detail(iid)


def _page(iid=MK):
    return issues.render_issue_detail("tok", iid, agents={})[1]


def _closable(html):
    """머리 줄에 「안 하고 닫기」 접이가 섰나 — 글자만 보면 스타일 설명에 걸린다."""
    return '<details class="rq-close">' in html


def _state(c, iid=MK):
    r = tracker.get(c, iid)
    return r["state"], r["end_kind"]


# ── 카드(판단 24·25) ───────────────────────────────────────────────────────────

def test_card_shows_each_mark_in_order(desk):
    _send(desk, [_mark(excerpt="가" * 60), WHOLE, NOPIC])
    _meta(desk, 701, PIC1, iid=MK)
    _meta(desk, 702, PIC2, iid=MK)
    html = _card(desk)
    text = _text(html)
    assert "alice 님이 찍은 곳 3" in text
    order = [text.index(x) for x in ("목록이 안 보인다", "화면 전체가 느리다", "그림은 뺀다")]
    assert order == sorted(order)
    assert [int(n) for n in re.findall(r'<span class="mk-n">(\d+)</span>', html)] == [1, 2, 3]
    assert "이슈 · /issues" in text and "세션 · /sessions" in text           # 화면 이름과 주소
    assert f"누른 곳 「{'가' * 39}…」" in text                                # 40자까지
    assert text.count("화면 전체") >= 1 and "그림 없이 보냈다" in text
    assert f'src="/issues/{MK}/file/701/img"' in html and f'data-shot="/issues/{MK}/file/702/img"' in html
    assert text.count("화면 전체 보기") >= 2 and html.count('class="tm-shot mk-crop"') == 2
    # 선택자와 좌표는 카드 끝 접이 하나에만 있다
    assert html.count("<details") == 1 and "세션이 읽는 선택자와 좌표" in text
    inside = html[html.index("<details"):]
    assert "div.rows &gt; a:nth-child(3)" in inside and "10,20 · 300×40" in inside and "창 1280×900" in inside
    assert "div.rows" not in html[:html.index("<details")] and "자리:" not in html and "### 1" not in html


def test_the_picture_is_cut_around_the_mark_and_pinned_top_left_when_wide(desk):
    _send(desk, [_mark(), WHOLE])
    _meta(desk, 701, PIC1, iid=MK)
    _meta(desk, 702, PIC2, iid=MK)
    first, second = re.findall(r'<img[^>]*class="mk-img"[^>]*style="([^"]*)"', _card(desk))
    # 둘레를 오려 크게 보인다: 폭이 100% 보다 크고 왼쪽·위는 음수 이동이다. 화면 전체(자리 없음)는 줄이지 않고 왼쪽 위에 맞춘다
    assert "left:0%" in second and "top:0%" in second and "width:100%" in second
    w = float(re.search(r"width:([\d.]+)%", first).group(1))
    assert w > 100 and re.search(r"left:-?[\d.]+%", first)
    # 같은 입력은 같은 값 — 자리가 창 바깥이어도 그림 밖으로 안 나간다
    wide = issues._mark_crop(_mark(rect=(0, 0, 5000, 4000), vw=2493, vh=1400))
    assert wide == issues._mark_crop(_mark(rect=(0, 0, 5000, 4000), vw=2493, vh=1400))
    assert all(float(v) <= 0 for v in re.findall(r"(?:left|top):(-?[\d.]+)%", wide))


def test_everything_from_the_sender_is_escaped(desk):
    evil = _mark(memo=f"{SCRIPT}\n[눌러라](https://example.com)", title=SCRIPT, selector=f"div[x='{SCRIPT}']", excerpt=SCRIPT)
    _send(desk, [evil, PORTAL_BAD], by=SCRIPT.replace(" ", ""))
    desk.execute("UPDATE issue SET created_login=? WHERE id=?", (SCRIPT.replace(" ", ""), MK))
    desk.commit()
    html = _card(desk)
    assert SCRIPT not in html and "&lt;script&gt;" in html
    assert 'href="javascript' not in html and "https://example.com\"" not in html
    portal = _send(desk, [PORTAL_BAD], iid=PORTAL_ID, by="carol", src=("web", tracker.PORTAL_MARK_HEAD + "carol"))
    html = _card(desk, portal)
    assert "javascript:alert(1)" not in re.findall(r'href="([^"]*)"', html) and "가짜" in html


def test_unreadable_body_is_shown_as_written(desk):
    body = markreq.body([_mark()]) + f"\n끼워 넣은 줄 {SCRIPT}"
    _send(desk, [_mark()])
    desk.execute("UPDATE issue SET body=? WHERE id=?", (body, MK))
    desk.commit()
    html = _card(desk)
    assert "끼워 넣은 줄 &lt;script&gt;" in html and SCRIPT not in html
    assert "### 1" in html and "mk-n" not in html and 'class="sp-text"' in html            # 마크로 못 읽은 글은 감추지 않는다
    tracker.add_session(desk, MK, "i160x1", claude_sid=SID, bg_id="b0000009")             # 띄운 뒤에는 보통 이슈의 본문이다
    after = _card(desk)
    assert 'class="sp-text"' not in after and '<div class="md">' in after


def test_picture_line_says_late_or_lost(desk):
    _send(desk, [_mark(), WHOLE])
    text = _text(_card(desk))
    assert "그림 2장이 아직 안 왔다. 오면 여기에 저절로 붙는다" in text and "못 가져왔다" not in text
    tracker.add_log(desk, MK, f"{newissue.FAIL_HEAD} 1개 — {PIC2}")
    text = _text(_card(desk))
    assert "그림 1장이 아직 안 왔다" in text and "그림 1장을 못 가져왔다" in text and "다시 가져오기" in text
    _meta(desk, 701, PIC1, iid=MK)
    _meta(desk, 702, PIC2, iid=MK)
    text = _text(_card(desk))
    assert "아직 안 왔다" not in text and "못 가져왔다" not in text
    _send(desk, [NOPIC], iid=162)
    assert "안 왔다" not in _text(_card(desk, 162)) and "그림 없이 보냈다" in _text(_card(desk, 162))     # 사람이 뺀 그림은 기다리지 않는다


def test_portal_card_has_no_picture_slot(desk):
    pid = _send(desk, [PORTAL, _mark(path="https://portal.example/ok", title="둘째", pic="", nopic="", login="carol",
                                     when="2026-12-15T17:02:00", portal=79, selector="", excerpt="", rect=None)],
                iid=PORTAL_ID, by="carol", src=("web", tracker.PORTAL_MARK_HEAD + "carol"))
    html = _card(desk, pid)
    text = _text(html)
    assert "carol 님이 팀 포털에서 찍은 곳 2" in text
    assert text.count("팀 포털 마크에는 그림이 없다. 화면 이름을 누르면 그 화면이 열린다") == 1
    assert "mk-crop" not in html and "<img" not in html and "아직 안 왔다" not in text
    assert 'href="https://portal.example/builds?x=1" target="_blank" rel="noopener"' in html
    assert "빌드" in text and "빌드 칸이 잘린다" in text and "팀 포털 마크 #77" in html


# ── 안 하고 닫기(판단 26·27·30) ───────────────────────────────────────────────

def _post(iid=MK, **kw):
    form = {"state": ["done"], "end": ["절단"], "was": ["open"], "back": [f"/issues/{iid}"], **{k: [v] for k, v in kw.items()}}
    return issues.handle_state(iid, form)


def test_close_without_doing_it(desk):
    _send(desk, [_mark()])
    code, _b, back = _post(why="  이 화면은 안 고친다\n둘째 줄  ", stay="1")
    assert code == 200 and back.startswith(f"/issues/{MK}") and _state(desk) == ("done", "절단")      # 닫고도 그 이슈에 머문다
    logs = [e["text"] for e in tracker.logs(desk, MK)]
    assert logs == ["[절단] 이 화면은 안 고친다 둘째 줄"]                          # 한 줄, 까닭은 한 줄로 접힌다
    _send(desk, [_mark()], iid=162)
    assert _post(162)[:3] == (200, "", "/issues") and [e["text"] for e in tracker.logs(desk, 162)] == ["[절단] 화면에서 닫음"]      # 까닭이 없으면 지금 글


def test_close_is_only_for_a_request_waiting_for_me(desk):
    _send(desk, [_mark()])
    _screen_send(desk, REQ + 20, "alice")                                             # 화면 보내기도 같다
    waiting = [MK, REQ + 20]
    for iid in waiting:
        html = _page(iid)
        assert html.count('data-pact="id-close"') == 1 and _closable(html) and "do_not_disturb_alt" in html
        assert 'data-fab-pact="id-close"' in html                                       # 폰의 「이 화면」 칸
    assert ("close", "안 하고 닫기", "do_not_disturb_alt", "id-close") in issues.detail_acts(MK, pinned=False, close=True)
    assert not any(a[0] == "close" for a in issues.detail_acts(MK, pinned=False))
    no = {
        "mine": _send(desk, [_mark()], iid=163, by="bob"),                            # 내가 보낸 것
        "launched": _send(desk, [_mark()], iid=164),
        "closed": _send(desk, [_mark()], iid=165),
        "held": _send(desk, [_mark()], iid=166),
        "plain": _screen_send(desk, 167, "alice", src=("web", "새 이슈 판")),
    }
    tracker.add_session(desk, no["launched"], "i164x1", claude_sid=SID, bg_id="b0000008")
    tracker.update(desk, no["closed"], state="done")
    tracker.update(desk, no["held"], state="hold")
    for why, iid in no.items():
        assert 'id-close' not in _page(iid) and not _closable(_page(iid)), why


def test_the_close_box_says_what_happens_to_the_portal(desk):
    pid = _send(desk, [PORTAL, PORTAL_BAD], iid=PORTAL_ID, by="carol", src=("web", tracker.PORTAL_MARK_HEAD + "carol"),
                source="team-mark:77")
    html = _page(pid)
    assert "닫으면 팀 포털의 마크 2개도 「처리함」이 된다" in _text(html)
    _send(desk, [_mark()])
    plain = _page(MK)
    assert "처리함" not in _text(plain)
    assert 'name="why"' in plain and 'name="end" value="절단"' in plain and 'name="was" value="open"' in plain
    assert "안 하는 까닭" in _text(plain) and "안 적어도 된다" in _text(plain) and ">취소<" in plain.replace(" ", "")


def test_stale_page_cannot_close(desk):
    _send(desk, [_mark()])
    tracker.update(desk, MK, state="hold")
    code, body, _loc = _post(fmt="json")
    assert code == 409 and _state(desk) == ("hold", "") and tracker.logs(desk, MK) == []
    assert _post()[0] == 409


# ── 보낸 사람의 콘솔(판단 19) ──────────────────────────────────────────────────

def test_the_sender_sees_the_same_card(desk):
    _send(desk, [_mark(), WHOLE], iid=163, by="bob")
    _meta(desk, 703, PIC1, iid=163)
    html = _card(desk, 163)
    text = _text(html)
    assert "내가 찍은 곳 2" in text and "alice 님이" not in text
    assert 'src="/issues/163/file/703/img"' in html and "목록이 안 보인다" in text and "화면 전체가 느리다" in text
    assert not _closable(_page(163))
    assert '<div class="md">' in html or "id-clip" in html                              # 본문은 다른 이슈와 같게 카드 아래에 선다


def test_the_close_box_hides_launch_while_open():
    css = open("web/idhead.css", encoding="utf-8").read()
    assert ".nx-line .go:has(>details.rq-close[open])>:not(details)" in css
    js = open("web/idhead.js", encoding="utf-8").read()
    assert "details.rq-close" in js and "data-rq-cancel" in js
