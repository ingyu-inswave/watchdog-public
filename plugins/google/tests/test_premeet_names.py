"""「지난번 이야기」의 기록과 고객 이름(이슈 #20789, `/assist/meet`), 비서의 일정 줄과 설정 카드에서 오는 길.

누르고 뜨는 것(탭, 시트, 이름을 더하고 빼는 단추, 키보드)은 하네스 `tests/live/` 의 몫이다."""
import json
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import assist  # noqa: E402
import console  # noqa: E402
import customer  # noqa: E402
import helpers  # noqa: E402
import plugin_registry  # noqa: E402
import premeet  # noqa: E402
import premeet_page  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_premeet import _cid, _ev  # noqa: E402
from test_premeet_page import NOW, _seen, conn, notes  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("notes")


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _post(live, path, **form):
    code, _loc, body = live.post(path, {"token": ["tok"], **{k: [v] for k, v in form.items()}})
    return code, json.loads(body)


def _log(conn, **kw):
    return premeet_page.render_log(conn, "tok", **kw)


def _row(html, title):
    """기록의 그 줄 — 요소 하나."""
    return next(r for r in re.findall(r'<(?:a|button)[^>]*data-pm-row="[^>]*>.*?</(?:a|button)>', html, re.S) if title in r)


def _made(conn, title, when="2026-12-29 10:00 ~ 11:00", eid="x"):
    premeet.make(conn, _ev(title, when, eid), NOW)


def _tpl(html, name):
    return re.search(rf'<template data-pm-tpl="{re.escape(name)}">(.*?)</template>', html, re.S).group(1)


# ── 기록 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case,said", [
    ("title", "10:00 · 붙임 가온물산 · 제목의 「가온」"), ("hand", "10:00 · 붙임 새론식품 · 직접 골랐다"),
    ("mail", "10:00 · 붙임 가온물산 · 제목의 「가온」 · 메일은 못 받았다"),
    ("only-mail", "10:00 · 붙임 새론식품 · 제목의 「새론」 · 메일은 못 받았다"),
    ("none", "10:00 · 안 붙임 · 제목에 고객 이름이 없다"), ("two", "10:00 · 안 붙임 · 고객이 둘이다. 새론식품, 가온물산"),
    ("not", "10:00 · 안 붙임 · 직접 고객 일정이 아니라고 했다"), ("empty", "10:00 · 안 붙임 · 새론식품으로 보았지만 지난 자료가 없다"),
    ("off", "10:00 · 안 붙임 · 꺼 두었다"), ("past", "10:00 · 안 붙임 · 지난 자료를 못 읽었다")])
def test_log_reasons(conn, notes, monkeypatch, case, said):
    if case in ("title", "mail", "past"):
        notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    if case in ("mail", "only-mail"):
        premeet._gmail.err = "연결이 끊겼다"
    if case == "past":
        monkeypatch.setattr(notes, "titles", lambda: 1 / 0)
    if case == "off":
        tracker.setting_set(conn, "premeet.on", "0")
    title = {"none": "주간 운영 회의", "hand": "3층 점검", "two": "새론·가온물산 합동 시연", "only-mail": "새론 방문", "empty": "새론 방문"}.get(case, "가온 점검")
    _made(conn, title)
    if case in ("hand", "not"):
        customer.fix(conn, "event", "x", _cid(conn, "새론식품") if case == "hand" else 0)
    row = _row(_log(conn), title)
    assert _seen(row) == f"{title} {said}"
    if " 안 붙임 " in said:
        assert row.startswith("<button") and 'data-pm-open="pick:x"' in row and 'data-pm-get="/fragment/premeet-pick?id=x"' in row
    else:
        assert row.startswith("<a ") and 'href="/assist/meet/x"' in row


def test_log_groups_by_day(conn):
    for n, when in enumerate(("2026-12-24 11:00 ~ 12:00", "2026-12-28 15:00 ~ 16:00", "2026-12-29 (종일)", "2026-12-29 10:00 ~ 11:00", "2026-12-30 09:00 ~ 10:00")):
        _made(conn, f"회의{n}", when, f"e{n}")
    seen = _seen(_log(conn))
    order = ["내일", "회의4", "오늘", "회의3", "회의2 종일", "어제", "회의1", "12월 24일", "회의0", "석 달 치를 남긴다"]
    at = [seen.find(t) for t in order]
    assert -1 not in at and at == sorted(at) and seen.count("오늘") == 1


def test_log_says_when_it_attaches(conn):
    assert "일정 시작 30분 전에, 종일 일정은 아침 08:30에 붙인다. 설정에서 바꾸거나 끄기" in _seen(_log(conn))
    tracker.setting_set(conn, "cal.lead_min", "45")         # 달력의 「일정 알림」이 더 크면 그 값이 실제 때다
    tracker.setting_set(conn, "premeet.allday_at", "")
    assert "일정 시작 45분 전에 붙인다. 종일 일정은 알리지 않는다. 설정에서" in _seen(_log(conn))


def test_empty_log_says_so(conn):
    with conn:
        conn.execute("DELETE FROM premeet")
    assert "아직 본 일정이 없다" in _seen(_log(conn)) and "석 달 치" not in _seen(_log(conn))


def test_picked_row_carries_its_undo(conn):
    _made(conn, "주간 운영 회의")
    customer.fix(conn, "event", "x", _cid(conn))
    html = _log(conn, undo="ev:x")
    assert "이 일정을 바꿨다 되돌리기" in _seen(html) and 'data-pm-fix="event" data-key="x" data-to=""' in html
    assert "이 일정을 바꿨다" not in _seen(_log(conn))
    customer.fix(conn, "event", "x", 0)
    assert "이 일정을 바꿨다 되돌리기" in _seen(_log(conn, undo="ev:x"))
    customer.unfix(conn, "event", "x")
    assert "이 일정을 바꿨다" not in _seen(_log(conn, undo="ev:x"))


def test_picked_repeating_row_says_it_carries_on(conn):
    """되풀이하는 일정에서 고른 고객은 다음 회차에도 이어진다(판단 16) — 기록도 한 장과 같은 말을 한다."""
    _made(conn, "주간 운영 회의", eid="wk_20261229T010000Z")
    customer.fix(conn, "event", customer.event_key("wk_20261229T010000Z"), _cid(conn))
    said = _seen(_log(conn, undo="ev:wk_20261229T010000Z"))
    assert "다음 회차에도 이어진다 되돌리기" in said and "이 일정을 바꿨다" not in said


def test_body_address_is_not_the_loader_s(conn, live):
    """`data-frag` 는 모든 화면의 `web/frag.js` 가 서자마자 받아 갈아 끼우는 이름이다. 몸이 그 이름을 쓰면 새로 읽을 때 되돌리기가 사라진다."""
    _made(conn, "주간 운영 회의")
    for path in ("/assist/meet", "/assist/meet/x"):
        page = live.get(path)[1]
        assert " data-pm-frag=" in page and " data-frag=" not in page


def test_log_page_pick_panel_and_fix(conn, live):
    _made(conn, "주간 운영 회의")
    code, page = live.get("/assist/meet")
    assert code == 200 and _seen(live.get("/fragment/premeet-log")[1]) in _seen(page) and "<h1>지난번 이야기</h1>" in page
    code, tpl = live.get("/fragment/premeet-pick?id=x")
    assert code == 200 and tpl.startswith('<template data-pm-tpl="pick:x">') and tpl.count('data-undo="ev:x"') == 3
    assert live.get("/fragment/premeet-pick?id=nope")[0] == 404
    assert _post(live, "/assist/meet/fix", kind="event", key="x", to=str(_cid(conn))) == (200, {"ok": True})
    assert "붙임 가온물산 · 직접 골랐다" in _seen(live.get("/fragment/premeet-log?undo=ev:x")[1])


# ── 고객 이름 ──────────────────────────────────────────────────────────

def test_names_rows(conn, notes, monkeypatch):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    notes.add("m2", "2026-12-04T10:00", "가온 점검")
    customer.save(conn, 0, "너울건재", [])
    seen = _seen(_log(conn, tab="names"))
    assert "가온물산 가온 · 회의록 2건" in seen and "새론식품 새론 · 회의록 0건" in seen and "너울건재 회의록 0건" in seen
    assert "고객 더하기 일정과 회의록 제목에서 이 이름을 찾는다" in seen
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_sheet")
    assert "회의록 0건" not in _seen(_log(conn))                # 볼 수 없는 것을 없다고 하지 않는다


def test_edit_panel_keeps_what_was_typed(conn):
    cid = _cid(conn)
    tpl = _tpl(_log(conn), f"edit:{cid}")
    assert f'data-draft="premeet-name:{cid}"' in tpl and 'name="name" value="가온물산"' in tpl and ">가온</textarea>" in tpl
    assert "고객 빼기" in tpl and "저장" in tpl
    new = _tpl(_log(conn), "edit:0")
    assert 'data-draft="premeet-name:0"' in new and "고객 빼기" not in new and "뺀 회의록" not in new


def test_names_save_and_clash(conn, live):
    code, got = _post(live, "/assist/meet/names", cid="0", name="마루운수", aliases="마루\n마루 물류\n\n")
    assert (code, got["ok"]) == (200, True)
    assert next(c for c in customer.book(conn).all() if c["id"] == got["id"]) == {"id": got["id"], "name": "마루운수", "aliases": ["마루", "마루 물류"]}
    assert _post(live, "/assist/meet/names", cid=str(got["id"]), name="마루운수", aliases="마루") == (200, {"ok": True, "id": got["id"]})
    assert _post(live, "/assist/meet/names", cid=str(_cid(conn)), name="가온물산", aliases="가온\n마루") == (
        400, {"ok": False, "why": "「마루」는 마루운수가 이미 쓴다"})
    assert customer.book(conn).all()[0]["aliases"] == ["가온"]                 # 거절하면 아무것도 안 바뀐다
    assert live.post("/assist/meet/names", {"name": ["몰래"]})[0] == 403


@pytest.mark.parametrize("cid,name,why", [("0", "가", "한 글자 이름은 아무 제목에나 걸려서 못 쓴다"), ("0", " ", "고객 이름을 적어야 한다"),
                                          ("999", "도담제약", "없는 고객이다"), ("x", "도담제약", "없는 고객이다")])
def test_short_name_refused(conn, live, cid, name, why):
    assert _post(live, "/assist/meet/names", cid=cid, name=name, aliases="") == (400, {"ok": False, "why": why})
    assert len(customer.book(conn).all()) == 2


def test_delete_customer(conn, live):
    assert _post(live, "/assist/meet/names/delete", cid=str(_cid(conn))) == (200, {"ok": True})
    assert [c["name"] for c in customer.book(conn).all()] == ["새론식품"]
    assert _post(live, "/assist/meet/names/delete", cid="999") == (200, {"ok": True})         # 이미 없는 것을 빼면 뺀 것이다
    assert live.post("/assist/meet/names/delete", {"cid": ["1"]})[0] == 403


def test_dropped_meeting_put_back(conn, live, notes):
    notes.add("m1", "2026-11-13T10:00", "가온동 상가 관리 회의")
    premeet.fix(conn, "ev1", "meeting", "m1", "0")
    tpl = _tpl(_log(conn), f"edit:{_cid(conn)}")
    assert "뺀 회의록 가온동 상가 관리 회의 11월 13일 다시 넣기" in _seen(tpl)
    fix = re.search(r'data-pm-fix="meeting" data-key="m1" data-to="([^"]*)"', tpl)
    assert _post(live, "/assist/meet/fix", kind="meeting", key="m1", to=fix.group(1)) == (200, {"ok": True})
    assert "뺀 회의록" not in _tpl(_log(conn), f"edit:{_cid(conn)}") and "가온 · 회의록 1건" in _seen(_log(conn))


def test_empty_book_screen(conn):
    for c in customer.book(conn).all():
        customer.remove(conn, c["id"])
    _made(conn, "가온 점검")
    seen = _seen(_log(conn))
    assert "고객 이름이 없어서 어느 일정에도 붙이지 못한다" in seen and "고객 더하기" in seen and "제목에 고객 이름이 없다" in seen


def test_off_screen_says_so(conn):
    tracker.setting_set(conn, "premeet.on", "0")
    seen = _seen(_log(conn))
    assert "꺼져 있다. 일정 알림은 제목과 시각만 간다. 설정에서 켜기" in seen and "가온물산" in seen      # 이름은 남는다


def test_tab_in_the_address(conn, live):
    assert 'data-tab="names"' in live.get("/assist/meet?tab=names")[1] and 'data-tab="log"' in live.get("/assist/meet?tab=x")[1]


def test_escapes(conn):
    bad = '<b>"x"'
    cid = customer.save(conn, 0, bad, [bad + "y"])
    _made(conn, bad + " 점검", eid=bad)
    html = _log(conn, undo=f"ev:{bad}")
    assert bad not in html and f"edit:{cid}" in html


def test_sheet_leads_to_the_names(conn, live):
    page = live.get("/assist/meet/ev1")[1]
    assert '<a class="pm-mi" href="/assist/meet?tab=names"' in _tpl(page, "pick") and "고객을 더하거나 이름 고치기" in page
    assert "고객 이름·기록" in page                                    # ＋ 의 칸


# ── 비서와 설정에서 오는 길 ────────────────────────────────────────────

@pytest.fixture
def cal(monkeypatch):
    """`cal(<줄>…)` — 그 일정들의 비서 카드."""
    def go(*rows):
        monkeypatch.setattr(assist, "fetch_calendar", lambda: list(rows))
        return assist.render_cal_fragment("TOK", fresh=True)
    return go


def _cal_row(html, eid):
    at = html.index(f'data-key="cal-{eid}"')
    end = html.find('class="rp-row', at)
    return html[at:end if end > 0 else len(html)]


def test_assist_row_goes_to_sheet(conn, notes, cal):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    html = cal(_ev())
    row = _cal_row(html, "ev1")
    assert "지난번 이야기</b>" in row and helpers.tap_dest(row) == "/assist/meet/ev1" and helpers.go_marks(row) == 1
    lines = re.findall(r'class="mi"[^>]*>(?:<span.*?</span>)([^<]+)', row)
    assert lines == ["지난번 이야기 열기", "달력에서 열기", "일정 지우기"]
    assert html.index("일정 추가") < html.index("지난번 이야기의 기록과 고객 이름") and 'href="/assist/meet"' in html


def test_assist_row_says_near_days(conn, notes, cal):
    """폰의 한 줄에 때와 장소와 「지난번 이야기」가 함께 읽히게 가까운 날은 낱말로 적는다. 못 읽은 때는 그대로 둔다."""
    html = cal(_ev(), _ev("가온 방문", "2026-12-30 (종일)", "ev2"), _ev("가온 점검", "2027-01-05 23:00 ~ 01:00", "ev3"), _ev("가온", "곧", "ev4"))
    for eid, said in (("ev1", "오늘 14:00 ~ 15:00 · 3층"), ("ev2", "내일 종일 · 3층"), ("ev3", "2027년 1월 5일 23:00 ~ 01:00 · 3층"), ("ev4", "곧 · 3층")):
        assert f'<span class="meet-tx">{said} ·&nbsp;</span>' in _cal_row(html, eid)


def test_assist_keeps_the_way_when_calendar_fails(conn, monkeypatch):
    def broken():
        raise RuntimeError("끊겼다")
    monkeypatch.setattr(assist, "fetch_calendar", broken)
    html = assist.render_cal_fragment("TOK", fresh=True)
    assert "일정을 못 가져왔다" in html and html.index("일정 추가") < html.index("지난번 이야기의 기록과 고객 이름")
    tracker.setting_set(conn, "premeet.on", "0")
    assert "지난번 이야기" not in assist.render_cal_fragment("TOK", fresh=True)


@pytest.mark.parametrize("title,said", [("주간 운영 회의", "제목에 고객 이름이 없다"), ("새론·가온 시연", "고객이 둘이다. 새론식품, 가온물산")])
def test_assist_row_without_customer_offers_pick(conn, cal, title, said):
    row = _cal_row(cal(_ev(title)), "ev1")
    assert "지난번 이야기" not in row and helpers.tap_dest(row).startswith("/plan?view=day")
    assert 'href="/assist/meet/ev1#pick"' in row and "고객 고르기" in row and said in row


def test_assist_row_of_a_customer_with_nothing_offers_pick(conn, cal):
    _made(conn, "새론 방문", eid="ev1")
    row = _cal_row(cal(_ev("새론 방문")), "ev1")
    assert "새론식품으로 보았지만 지난 자료가 없다" in row and "고객 고르기" in row and "지난번 이야기 열기" not in row


def test_assist_unchanged_when_off(conn, cal):
    tracker.setting_set(conn, "premeet.on", "0")
    rows = [_ev(), _ev("주간 운영 회의", eid="ev2")]
    want = assist._calendar_rows_with_delete(rows, "TOK", end_row=assist._event_add_row("TOK"))
    assert want in cal(*rows) and "지난번" not in cal(*rows) and "고객" not in cal(*rows)


def test_assist_survives_premeet_error(conn, cal, monkeypatch, capsys):
    monkeypatch.setattr(premeet, "links", lambda *a: 1 / 0)
    html = cal(_ev())
    assert "가온 단말 교체 점검" in html and "일정 추가" in html and "달력에서 열기" in html and "지난번" not in html
    assert "가온" not in capsys.readouterr().err


def test_assist_asks_once_for_the_whole_list(conn, cal, monkeypatch):
    real, asked = tracker.connect, []

    def connect(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(asked.append)
        return c
    monkeypatch.setattr(tracker, "connect", connect)
    counts = []
    for n in (1, 30):
        asked.clear()
        cal(*(_ev(eid=f"e{i}") for i in range(n)))
        counts.append(sum(q.startswith("SELECT") for q in asked))
    assert counts[0] == counts[1] > 0


def test_settings_card_links_to_log(conn):
    html = settings_page.render_page("T")
    card = html[html.index('id="sec-g-premeet"'):]
    card = card[:card.index(' id="sec-', 1)]
    assert '<div class="set-tail"><p><a href="/assist/meet">기록과 고객 이름</a></p></div>' in card and html.count("기록과 고객 이름") == 1
    assert html.count('class="set-tail"') == 1      # 낸 조각이 없는 카드에는 빈 칸도 없다
