"""「지난번 이야기」 한 장의 화면(이슈 #20789, `premeet_page.py`) — 장면마다 선 글과 자리, 고치기와 되돌리기.

장면은 `premeet.view` 의 값을 대역으로 주고 잰다(모으는 일은 `test_premeet.py` 몫이다). 고치기는 콘솔 HTTP 로 한 바퀴 돈다.
누르고 뜨는 것(판, 시트, 키보드)은 하네스 `tests/live/` 의 몫이다."""
import copy
import json
import re
from html.parser import HTMLParser

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import console  # noqa: E402
import customer  # noqa: E402
import draftbox  # noqa: E402
import plugin_registry  # noqa: E402
import premeet  # noqa: E402
import premeet_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_premeet import Box, Notes, _cid, _ev, _item  # noqa: E402

NOW = "2026-12-29T13:30:00"


def _todo(text, who="내 몫", note="", state="", at="2026-12-18T10:00", url="/meetings/m1#pick"):
    return {"text": text, "who": who, "note": note, "state": state, "at": at, "url": url}


def _mail(title, who="배 과장", mine=False, at="2026-12-28T16:20:00", n=1, url="https://mail.google.com/x"):
    return {"title": title, "who": who, "mine": mine, "at": at, "n": n, "url": url}


LAST = {"id": "m1", "at": "2026-12-18T10:00", "title": "가온물산 단말 교체 일정 통화", "who": "배 과장 외 2", "topic": "교체 일정을 맞췄다",
        "decisions": ["첫째", "둘째", "셋째", "넷째"], "items": [], "left": 0}
MAIN = {
    "ev": {"id": "ev1", "title": "가온 단말 교체 점검", "start": "2026-12-29T14:00:00", "until": "2026-12-29T15:00:00", "allday": False,
           "place": "가온물산 본관 3층", "past": False, "repeats": False},
    "customer": {"id": 1, "name": "가온물산"}, "why": "title", "word": "가온", "names": [], "off": False,
    "meetings": [{k: LAST[k] for k in ("id", "at", "title", "who")}, {"id": "m0", "at": "2026-12-04T10:00", "title": "라벨 인쇄기 점검", "who": "배 과장"}],
    "last": LAST, "pending": None,
    "open": [_todo("까닭을 찾아 알려 준다", note="이슈 #4120", state="doing", url="/issues/4120"),
             _todo("라벨 인쇄기를 다시 본다", note="이슈 #4098", state="open", at="2026-12-04T10:00", url="/issues/4098")],
    "unknown": [_todo("음영 구역을 다시 잰다", who="담당 미정"), _todo("교대표를 보내 준다", who="배 과장")],
    "done": [_todo("도면을 받는다", note="이슈 #4075 닫음", state="done", url="/issues/4075")],
    "issues": [{"id": 4087, "title": "수량표를 고친다", "state": "doing", "at": "2026-12-23T09:00:00"}], "issues_above": True,
    "mail": {"state": "ok", "at": "2026-12-29T13:20:00", "err": "", "days": 30,
             "rows": [_mail("단말 목록 보내 드립니다", n=3), _mail("시험 단말 기록 요청", mine=True, at="2026-12-26T09:00:00", n=5)]},
    "after": None}


@pytest.fixture
def conn():
    c = tracker.connect()
    customer.save(c, 0, "가온물산", ["가온"])
    customer.save(c, 0, "새론식품", ["새론"])
    premeet._see(c, _ev(), NOW)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def notes(monkeypatch):
    box = Notes()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_sheet", box)
    monkeypatch.setattr(draftbox, "available", lambda: True)
    monkeypatch.setattr(draftbox, "address", lambda: "seo@example.com")
    monkeypatch.setattr(premeet, "_gmail", Box())
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    return box


@pytest.fixture
def draw(conn, monkeypatch):
    """`draw(<고칠 값>…)` — 그 값의 장이 낸 글. `ev` 와 `mail` 은 준 칸만 바꾼다."""
    def go(undo="", fresh=False, **over):
        v = copy.deepcopy(MAIN)
        for k, val in over.items():
            v[k] = {**v[k], **val} if k in ("ev", "mail") else val
        monkeypatch.setattr(premeet, "view", lambda c, eid, now=None: v)
        return premeet_page.render(conn, "ev1", "tok", undo, fresh)
    return go


class _Seen(HTMLParser):
    """접힌 자리(`hidden`), 판의 틀, 아이콘을 뺀 글."""

    def __init__(self):
        super().__init__()
        self.off, self.out = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("input", "br"):
            return
        self.off.append(bool(self.off and self.off[-1]) or tag in ("template", "style", "script") or "hidden" in a or "msr" in (a.get("class") or ""))

    def handle_endtag(self, tag):
        self.off.pop()

    def handle_data(self, data):
        if not (self.off and self.off[-1]):
            self.out.append(data)


def _seen(html):
    """열자마자 보이는 글."""
    p = _Seen()
    p.feed(html)
    return " ".join(" ".join(p.out).split())


# ── 장면 ───────────────────────────────────────────────────────────────

def test_main(draw):
    html, seen = draw(), _seen(draw())
    order = ["가온 단말 교체 점검", "오늘 14:00 ~ 15:00 · 가온물산 본관 3층", "가온물산 제목의 「가온」을 보고 골랐다", "지난 회의", "12월 18일 · 11일 전 · 배 과장 외 2",
             "가온물산 단말 교체 일정 통화", "교체 일정을 맞췄다", "정한 것", "넷째", "그때 하기로 한 것", "안 끝났다 2", "까닭을 찾아 알려 준다",
             "내 몫 · 이슈 #4120 · 진행 중", "내 몫 · 이슈 #4098 · 대기 · 12월 4일 회의", "끝났는지 적히지 않았다 2", "담당 미정", "끝난 것 1건",
             "열린 이슈", "수량표를 고친다", "#4087 · 진행 중 · 12월 23일에 움직임", "최근 메일", "13:20에 받아 둔 것", "배 과장이 보냄 · 어제 16:20 · 3통",
             "내가 보냄 · 12월 26일 · 5통", "앞 회의록 1건"]
    at = [seen.find(t) for t in order]
    assert -1 not in at and at == sorted(at), [t for t, i in zip(order, at) if i < 0]
    assert "도면을 받는다" not in seen and "라벨 인쇄기 점검" not in seen and "개 더" not in seen
    assert 'href="/issues/4120"' in html and 'href="/meetings/m1#pick"' in html and 'href="/meetings/m1"' in html


def test_long_shows_three_and_folds_the_rest(draw):
    seen = _seen(draw(last={**LAST, "decisions": [f"정한 것 {n}번" for n in range(1, 9)]}))
    assert "정한 것 3번" in seen and "정한 것 4번" not in seen and "정한 것 5개 더" in seen


def test_many_unknown_shows_four_and_never_folds_open(draw):
    seen = _seen(draw(unknown=[_todo(f"모름{n}") for n in range(6)], open=[_todo(f"안끝{n}") for n in range(9)]))
    assert "모름3" in seen and "모름4" not in seen and "2개 더" in seen and "안끝8" in seen


def test_nodec(draw):
    assert "정한 것은 따로 적혀 있지 않다" in _seen(draw(last={**LAST, "decisions": []}))


def test_topic_same_as_title_is_left_out_and_a_missing_one_is_said(draw):
    assert "주제가" not in _seen(draw(last={**LAST, "topic": LAST["title"]})) and 'class="pm-tp"' not in draw(last={**LAST, "topic": LAST["title"]})
    assert "주제가 적히지 않았다" in _seen(draw(last={**LAST, "topic": ""}))


@pytest.mark.parametrize("word,said", [("가온", "「가온」을"), ("마루운수", "「마루운수」를"), ("MRI", "「MRI」를"), ("KM", "「KM」을")])
def test_particle_follows_the_word(draw, word, said):
    assert f"제목의 {said} 보고 골랐다" in _seen(draw(word=word))


@pytest.mark.parametrize("at,said", [("2026-12-29T09:00:00", "진행 중 · 오늘 움직임"), ("2026-12-28T09:00:00", "진행 중 · 어제 움직임"), ("2026-12-23T09:00:00", "12월 23일에 움직임")])
def test_issue_moved_day_reads_naturally(draw, at, said):
    assert said in _seen(draw(issues=[{"id": 4087, "title": "수량표를 고친다", "state": "doing", "at": at}]))


def test_first(draw):
    seen = _seen(draw(last=None, meetings=[], open=[], unknown=[], done=[], issues=[], issues_above=False))
    assert "지난 회의 가온물산 회의록은 아직 없다" in seen and "그때 하기로 한 것" not in seen and "열린 이슈 없다" in seen and "앞 회의록" not in seen


def test_without_the_meetings_plugin_says_nothing_about_notes(draw, monkeypatch):
    """회의록이 없는 것이 아니라 볼 수 없는 것이다 — 없다고 말하지 않는다."""
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_sheet")
    seen = _seen(draw(last=None, meetings=[], open=[], unknown=[], done=[]))
    assert "지난 회의" not in seen and "열린 이슈" in seen


def test_nothing_was_promised(draw):
    assert "그때 하기로 한 것 적힌 것이 없다" in _seen(draw(open=[], unknown=[], done=[]))


def test_issues_already_above(draw):
    assert "열린 이슈 위의 것 말고는 없다" in _seen(draw(issues=[]))


def test_mfail_keeps_what_was_received(draw):
    html = draw(mail={"state": "fail", "err": "Gmail 이 20초 안에 답하지 않았다"})
    assert "메일을 못 받았다. Gmail 이 20초 안에 답하지 않았다" in _seen(html) and "다시 받기" in _seen(html) and "단말 목록" in _seen(html)
    assert "받아 둔 것" not in _seen(draw(mail={"state": "fail", "err": premeet.MAIL_BROKE, "at": "", "rows": []}))


def test_mload_waits_for_the_fragment(draw):
    html = draw(mail={"state": "none", "at": "", "rows": []})
    assert "메일을 받는 중이다" in _seen(html) and 'data-pm-mail="load"' in re.sub(r"<template.*?</template>", "", html, flags=re.S)


def test_pull_to_refresh_receives_mail_again(draw):
    assert 'data-pm-mail="load"' in re.sub(r"<template.*?</template>", "", draw(fresh=True), flags=re.S)
    assert 'data-ptr-go="/assist/meet/ev1?fresh=1"' in draw() and 'data-ptr-go="/assist/meet/ev1?fresh=1&amp;undo=cust"' in draw(undo="cust")


def test_fresh_on_a_finished_event_still_says_it_is_over(draw):
    seen = _seen(draw(fresh=True, ev={"past": True}))
    assert "· 끝났다 ·" in seen and "메일을 받는 중이다" in seen


def test_no_auto_fetch_after_end(draw):
    html = draw(ev={"past": True}, mail={"state": "none", "at": "", "rows": []})
    assert "받는 중" not in _seen(html) and "다시 받기" in _seen(html)


def test_mnone(draw):
    assert "최근 메일 30일 동안 온 것이 없다" in _seen(draw(mail={"rows": []}))


def test_moff_has_no_mail(draw):
    html = draw(mail={"state": "off", "at": "", "rows": []})
    assert "메일" not in _seen(html) and "data-pm-mail" not in html


def test_mail_rows_go_to_gmail(draw):
    html = draw(mail={"rows": [_mail("하나"), _mail("둘", url="")]})
    assert html.count('href="https://mail.google.com/x" target="_blank" rel="noopener"') == 1 and "둘" in _seen(html)


def test_mail_folds_from_five(draw):
    seen = _seen(draw(mail={"rows": [_mail(f"메일{n}") for n in range(5)]}))
    assert "메일2" in seen and "메일3" not in seen and "2건 더" in seen


def test_hand_and_undo_line(draw):
    seen = _seen(draw(undo="cust", why="hand", word=""))
    assert "가온물산 직접 골랐다" in seen and "이 일정을 바꿨다" in seen and "되돌리기" in seen
    assert "이 일정을 바꿨다" not in _seen(draw(why="hand")) and "이 일정을 바꿨다" not in _seen(draw(undo="cust"))


def test_repeating_event_says_so(draw):
    html = draw(undo="cust", why="hand", ev={"repeats": True})
    assert "다음 회차에도 이어진다" in _seen(html) and "고르면 다음 회차에도 이어진다" in html
    assert "고르면 이 일정에만 걸린다" in draw()


def _undecided(**over):
    return {"customer": None, "word": "", "meetings": [], "last": None, "open": [], "unknown": [], "done": [], "issues": [], **over}


def test_not(draw):
    seen = _seen(draw(**_undecided(why="not"), ev={"repeats": True}))
    assert "고객 일정이 아니다 직접 골랐다" in seen and "다음 회차도 알림에는 제목과 시각만 간다" in seen and "되돌리기" in seen
    assert "지난 회의" not in seen and "최근 메일" not in seen


@pytest.mark.parametrize("why,names,said", [("none", [], "제목에 고객 이름이 없다"), ("two", ["가온물산", "새론식품"], "고객이 둘이다. 가온물산, 새론식품")])
def test_undecided_says_why_and_offers_the_panel(draw, why, names, said):
    html = draw(**_undecided(why=why, names=names))
    assert f"고객 고르기 {said}" in _seen(html) and "지난 회의" not in _seen(html) and "최근 메일" not in _seen(html)
    assert 'data-pm-tpl="pick"' in html and "제목으로 알아본 대로" not in html


def test_after(draw):
    html = draw(ev={"past": True}, after={"id": "m9", "title": "오늘 회의", "left": 3})
    assert "· 끝났다 ·" in _seen(html) and "이번 회의록이 정리됐다 고를 것 3건" in _seen(html) and 'href="/meetings/m9#pick"' in html
    assert "고를 것" not in _seen(draw(ev={"past": True}, after={"id": "m9", "title": "오늘 회의", "left": 0}))


def test_pending(draw):
    seen = _seen(draw(pending={"at": "2026-12-26T10:00"}))
    assert seen.index("12월 26일 회의록은 정리 중이다") < seen.index("지난 회의")
    seen = _seen(draw(pending={"at": "2026-12-26T10:00"}, last=None, meetings=[], open=[], unknown=[], done=[]))
    assert "정리 중이다" in seen and "아직 없다" not in seen


def test_dberr_keeps_the_event(conn, monkeypatch, capsys):
    def broken(*a, **k):
        raise OSError("/tmp/x/가온")
    monkeypatch.setattr(premeet, "view", broken)
    html = premeet_page.render(conn, "ev1", "tok")
    assert "가온 단말 교체 점검 오늘 14:00 ~ 15:00 · 3층" in _seen(html) and "지난 자료를 못 읽었다" in _seen(html) and "다시 읽기" in _seen(html)
    assert "/tmp/x" not in html and "제목의" not in html and "가온" not in capsys.readouterr().err


def test_allday_and_other_years(draw):
    seen = _seen(draw(ev={"allday": True, "start": "2026-12-30T00:00:00", "until": "2026-12-31T00:00:00", "place": ""},
                      last={**LAST, "at": "2025-12-18T10:00"}))
    assert "가온 단말 교체 점검 내일 종일 가온물산" in seen and "2025년 12월 18일" in seen


def test_escapes_titles(draw):
    bad = '<b>"x"'
    html = draw(ev={"title": bad, "place": bad}, customer={"id": 1, "name": bad}, word=bad, last={**LAST, "title": bad, "topic": bad, "who": bad,
                "decisions": [bad]}, meetings=[{"id": bad, "at": "2026-12-18T10:00", "title": bad, "who": bad}] * 2,
                open=[_todo(bad, who=bad, note=bad, url=f"/x{bad}")], unknown=[_todo(bad, who=bad)], done=[_todo(bad, note=bad)],
                issues=[{"id": 1, "title": bad, "state": "open", "at": "2026-12-23T09:00:00"}],
                mail={"rows": [_mail(bad, who=bad, url=f"https://x/{bad}")]}, pending={"at": bad}, after={"id": bad, "title": bad, "left": 1})
    assert bad not in html and "&lt;b&gt;&quot;x&quot;" in html


def test_pick_panel(draw, conn, notes):
    notes.add("m2", "2026-12-22T10:00", "새론식품 통화")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    customer.save(conn, 0, "너울건재", [])
    html = draw(customer={"id": _cid(conn), "name": "가온물산"})
    panel = re.search(r'<template data-pm-tpl="pick">(.*?)</template>', html, re.S).group(1)
    assert re.findall(r'data-find="([^"]*)"', panel) == ["가온물산 가온", "새론식품 새론", "너울건재"]      # 지금 고객이 맨 위, 다음은 최근에 만난 차례
    assert "지난 회의 12월 22일" in panel and "회의록 없음" in panel and panel.count('aria-pressed="true"') == 1
    assert "고객 일정이 아니다" in panel and "제목으로 알아본 대로 되돌리기" not in panel


# ── 콘솔 HTTP ──────────────────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _fix(live, **form):
    code, _loc, body = live.post("/assist/meet/fix", {"token": ["tok"], "id": ["ev1"], **{k: [v] for k, v in form.items()}})
    return code, json.loads(body)


def _sheet(live, undo=""):
    return live.get("/fragment/premeet?id=ev1" + (f"&undo={undo}" if undo else ""))[1]


def test_page_and_fragment_share_one_body(conn, live):
    premeet.fetch_mail(conn, "ev1")
    code, page = live.get("/assist/meet/ev1")
    assert code == 200 and _sheet(live) in page and '<h1>지난번 이야기</h1>' in page
    for name, target in (("고객 바꾸기", "cust"), ("메일 다시 받기", "mail")):
        assert name in page and page.count(f'data-pact="{target}"') == 1
    assert "/plan?view=day" in page and "달력에서 열기" in page


def test_phone_stage_header_carries_the_time(conn, live):
    """껍데기의 머리는 부제가 비면 제목이 위로 붙어 선다."""
    page = live.get("/assist/meet/ev1?wdstage=1")[1]
    assert 'data-stage-title="지난번 이야기" data-stage-sub="오늘 14:00 ~ 15:00"' in page


def test_unknown_id_is_404(conn, live):
    code, page = live.get("/assist/meet/nope")
    assert code == 404 and "이 일정의 지난번 이야기가 없다" in page
    assert live.get("/fragment/premeet?id=nope")[0] == 404 and live.get("/assist/meet/")[0] == 404


def test_recurring_id_with_escapes_opens(conn, live):
    premeet._see(conn, _ev(eid="a/b?c_20261229T050000Z"), NOW)
    assert live.get(premeet.url_of("a/b?c_20261229T050000Z"))[0] == 200


def test_fix_and_undo_roundtrip(conn, live, notes):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("보낸다"))
    notes.add("m2", "2026-12-04T10:00", "가온물산 점검")
    assert _fix(live, kind="event", key="ev1", to=str(_cid(conn, "새론식품"))) == (200, {"ok": True})
    assert "새론식품 직접 골랐다" in _seen(_sheet(live, "cust")) and "제목으로 알아본 대로 되돌리기" in _sheet(live)
    assert _fix(live, kind="event", key="ev1", to="0")[0] == 200 and "고객 일정이 아니다 직접 골랐다" in _seen(_sheet(live))
    assert _fix(live, kind="event", key="ev1", to="")[0] == 200 and "제목의 「가온」을 보고 골랐다" in _seen(_sheet(live, "cust"))
    assert _fix(live, kind="meeting", key="m1", to="0")[0] == 200
    seen = _seen(_sheet(live, "mt:m1"))
    assert "12월 18일 회의록을 뺐다 되돌리기" in seen and "가온물산 점검" in seen and "보낸다" not in seen
    assert _fix(live, kind="meeting", key="m1", to="")[0] == 200
    assert "뺐다" not in _seen(_sheet(live, "mt:m1")) and "가온물산 통화" in _seen(_sheet(live))


def test_undo_survives_reload(conn, live):
    _fix(live, kind="event", key="ev1", to=str(_cid(conn, "새론식품")))
    assert "이 일정을 바꿨다" in live.get("/assist/meet/ev1?undo=cust")[1] and "이 일정을 바꿨다" not in live.get("/assist/meet/ev1")[1]


def test_fix_unknown_customer_400(conn, live):
    code, got = _fix(live, kind="event", key="ev1", to="999")
    assert code == 400 and got == {"ok": False, "error": "없는 고객이다. 화면을 다시 읽고 고른다"}
    assert live.post("/assist/meet/fix", {"kind": ["event"], "key": ["ev1"], "to": ["0"]})[0] == 403


def test_mail_fragment_fetches_and_draws_the_card(conn, live):
    premeet._gmail.add("가온물산 단말 목록")
    assert "받는 중" in _seen(_sheet(live))
    code, card = live.get("/fragment/premeet-mail?id=ev1")
    assert code == 200 and card.startswith("<section") and "가온물산 단말 목록" in card and "13:30에 받아 둔 것" in card
    assert "13:30에 받아 둔 것" in _seen(_sheet(live))
    assert live.get("/fragment/premeet-mail?id=nope")[0] == 404


def test_opens_without_meetings_and_mail(conn, live, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_sheet")
    monkeypatch.setattr(draftbox, "available", lambda: False)
    code, page = live.get("/assist/meet/ev1")
    assert code == 200 and "가온물산" in page and "메일 다시 받기" not in page


def test_long_press_engine_comes_before_the_script():
    """`premeet.js` 는 서자마자 `esqSwipe.detail` 을 부른다 — 엔진이 없으면 길게 누르기가 말없이 죽고 제목 링크로 옮겨 간다."""
    html = premeet_page.shell("지난번 이야기", "<div id=pm></div>")
    assert -1 < html.find(ui.SWIPE_JS_URL) < html.find("esqSwipe.detail('#pm'")


def test_the_sheet_ends_with_the_way_to_the_customer_page(draw):
    """「지난번 이야기」 맨 아래 「가온물산 기록 모두 보기」(이슈 #20796) — 고객을 못 정한 장에는 없다."""
    html = draw()
    got = re.search(r'<a class="pm-row" href="(/customers/\d+)">([^<]*)<span class="pm-meta">회의록, 이슈, 메일, 납품</span></a>', html)
    assert got and got[2].endswith(" 기록 모두 보기") and got.start() > html.index('class="pm-two"')
    assert "기록 모두 보기" not in draw(customer=None, why="none")
