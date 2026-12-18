"""다시 챙길 날 입구(이슈 #20147 작업 6) — 행 메뉴, 판, 시트, 정보 면, 대화 ⋮, 보관함 행.

모두 같은 창(`recheck_view.href`)을 연다. 글은 decisions.md 4.2 그대로다. 날짜는 오늘에서 센다(절대 날짜 금지)."""
import datetime as dt
import html
import re

import pytest

import flow
import flow_view as fv
import issues
import made_view as mv
import recheck
import recheck_view
import sessionlist as sl
import talkview
import tracker
import ui
from helpers import new_issue

NOTE = "제품 담당 확인"


def _day(delta):
    return (dt.date.fromisoformat(tracker.today_str()) + dt.timedelta(days=delta)).isoformat()


def _wd(at):
    return f"{at[5:]}({'월화수목금토일'[dt.date.fromisoformat(at).weekday()]})"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda *a, **k: (([], [], 0), ""))
    monkeypatch.setattr(sl, "list_state", lambda stale: "ok")
    monkeypatch.setattr(issues, "_registry_once", lambda: ([], ""))


def _force(conn, iid, until, since="", note=""):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until or None, since, note, iid))
    conn.commit()


def _mk(conn, state="none", title="고객사 나 — 새 버전 전달"):
    iid = new_issue(conn, title)
    if state == "plain_future":
        assert tracker.archive(conn, iid, _day(6))
    elif state == "recheck":
        _force(conn, iid, _day(7), _day(-3), NOTE)
    elif state == "due":
        _force(conn, iid, _day(-8), _day(-50), NOTE)
    return iid


def _menu(conn, iid):
    return issues._row_menu(dict(tracker.get(conn, iid)), "T", "/issues")


# ── 행 메뉴 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state, first, second, right", [
    ("none", "다시 챙길 날", "그날 「내 차례」에 선다", "chevron_right"),
    ("plain_future", "다시 챙길 날로 바꾸기", "그날 「내 차례」에 선다", "chevron_right"),
    ("recheck", "날짜 다시 잡기", "그날 「내 차례」에 선다", None),
])
def test_row_menu_lines(conn, state, first, second, right):
    iid = _mk(conn, state)
    m = _menu(conn, iid)
    line = re.search(r'<a class="mi rc-mi" data-resv href="([^"]+)">(.*?)</a>', m).groups()
    assert html.unescape(line[0]) == f"/issues/{iid}/recheck?back=/issues"
    assert f'<span class="rc-g">{first}<small>{second}</small></span>' in line[1] and "flag" in line[1]
    if right:
        assert line[1].endswith(ui.icon(right))
    else:
        assert line[1].endswith(f'<span class="rc-r">{_wd(_day(7))}</span>')
    # 보관 바로 위에 선다
    if state == "none":
        assert m.index("rc-mi") < m.index('class="miarch"')
    if state == "plain_future":
        assert m.index("rc-mi") < m.index("보관 해제") and '보관 해제<span class="rc-r">지금 대기로</span>' in m


def test_row_menu_hides_archive_when_dated_and_adds_archive_second_line(conn):
    for state in ("recheck", "due"):     # 앞날이든 돌아왔든 날짜가 걸렸으면 보관이 안 선다(판단 3)
        m = _menu(conn, _mk(conn, state))
        assert "miarch" not in m and "보관 해제" not in m and "/archive" not in m and "/unarchive" not in m
    m = _menu(conn, _mk(conn, "none"))
    assert '<span class="miarch-lab">돌아올 날</span><small class="miarch-why">그날 알림 없이 「대기」로</small>' in m


def test_row_menu_has_nothing_for_closed_issue(conn):
    iid = _mk(conn)
    tracker.update(conn, iid, state="done")
    assert "rc-mi" not in _menu(conn, iid)


# ── 판(데스크톱)과 시트(폰) ──────────────────────────────────────────────────

def test_panel_two_lines_only_for_recheck_only_rows(conn):
    """판(이슈 #20145 줄 열쇠)에서 챙길 차례뿐인 행은 보관 바로 위에 무게가 같은 두 줄 「완료로」(`rcdone`)·「날짜 다시 잡기」(`recheck`)가
    서고 「완료로 닫기」(`done`)·보관 줄은 없다. 다른 행은 「다시 챙길 날」 한 줄이다."""
    due, other = _mk(conn, "due"), _mk(conn)
    _code, h = fv.render_panel("T", due)
    keys = re.findall(r'<(?:a|form) data-pl="([a-z0-9-]+)"', h)
    assert "rcdone" in keys and "recheck" in keys and "done" not in keys and "archive" not in keys
    assert keys.index("rcdone") + 1 == keys.index("recheck")
    form = re.search(r'<form data-pl="rcdone" class="rc-done"[^>]*>.*?</form>', h, re.S).group(0)
    assert f'action="/issues/{due}/state"' in form and 'data-rc-do="done"' in form and "완료로</button>" in form
    assert f'data-rc-head="#{due} 고객사 나 — 새 버전 전달"' in form
    for k, v in (("state", "done"), ("end", "완료"), ("was", "open"), ("back", "/issues")):
        assert f'name="{k}" value="{v}"' in form
    assert re.search(r'<a data-pl="recheck"[^>]* data-resv href="[^"]*">.*?날짜 다시 잡기</a>', h, re.S)
    _code, h2 = fv.render_panel("T", other)
    keys = re.findall(r'<(?:a|form) data-pl="([a-z0-9-]+)"', h2)
    assert "rcdone" not in keys and "rc-facts" not in h2 and keys.index("recheck") + 1 == keys.index("archive")
    assert '<span class="rc-g">다시 챙길 날<small>그날 「내 차례」에 선다</small></span>' in h2


def test_panel_facts_three_lines(conn):
    iid = _mk(conn, "due")
    _code, h = fv.render_panel("T", iid)
    dl = re.search(r'<dl class="rc-facts">(.*?)</dl>', h).group(1)
    assert re.findall(r"<dt>([^<]+)</dt><dd>([^<]+)</dd>", dl) == [
        ("기다리는 것", NOTE), ("기다린 지", f"50일 · {_wd(_day(-50))}부터"), ("다시 챙길 날", f"{_wd(_day(-8))} · 8일 지남")]
    _force(conn, iid, _day(0), _day(-14))
    _code, h = fv.render_panel("T", iid)
    dl = re.search(r'<dl class="rc-facts">(.*?)</dl>', h).group(1)
    assert [k for k in re.findall(r"<dt>([^<]+)</dt>", dl)] == ["기다린 지", "다시 챙길 날"] and f"{_wd(_day(0))} · 오늘" in dl
    assert recheck.facts({"archived_until": _day(7), "wait_since": _day(-1), "wait_note": ""}, _day(0))[-1][1] == f"{_wd(_day(7))} · 7일 남음"


def _flow_row(conn, iid):
    return flow.one(conn, iid)


def test_sheet_recheck_pair_and_plain_line(conn):
    due, plain = _mk(conn, "due"), _mk(conn)
    _attrs, h = fv._sheet(_flow_row(conn, due), token="T")
    acts = h[h.index('<div class="rp-acts" hidden>'):h.index('<div class="rp-info"')]
    assert '<form data-pl="rcdone"' in acts and "완료로</button>" in acts and "날짜 다시 잡기</a>" in acts
    assert 'data-pl="done"' not in acts and 'data-pl="archive"' not in acts
    info = h[h.index('<div class="rp-info"'):]
    assert '<dl class="rc-facts">' in info                                     # 사실 셋은 덧줄에
    _attrs, h = fv._sheet(_flow_row(conn, plain), token="T")
    assert '<span class="rc-g">다시 챙길 날<small>그날 「내 차례」에 선다</small></span>' in h and "rc-facts" not in h
    assert "rc-done" not in h


# ── 정보 면 ─────────────────────────────────────────────────────────────────

def _face(conn, iid):
    return issues._recheck_line(dict(tracker.get(conn, iid)), "T")


def test_info_face_lines_and_buttons(conn):
    due = _mk(conn, "due")
    h = _face(conn, due)
    assert (f'<p><span class="st-warn">챙길 차례 8일 지남</span> — {NOTE}</p>'
            f'<p class="rc-s">기다린 지 50일 · {_wd(_day(-50))}부터 · 다시 챙길 날 {_wd(_day(-8))}</p>') in h
    assert "완료로</button>" in h and "날짜 다시 잡기</a>" in h and h.count("btn sm ghost") == 2
    later = _mk(conn, "recheck")
    h = _face(conn, later)
    assert f'<span class="st-acc">{_wd(_day(7))}에 다시 챙긴다</span> — {NOTE}' in h and "· 그때까지 보관함에</p>" in h
    none = _mk(conn)
    assert _face(conn, none) == ""                    # 안 걸린 이슈는 머리 카드에 줄이 없다 — 입구는 설정 칸 줄(#20485 5-2)
    tracker.update(conn, none, state="done")
    assert _face(conn, none) == ""
    # 정보 면 화면에서 머리 줄 바로 뒤에 서고 창 스크립트가 실린다
    _code, page = issues.render_issue_detail("T", due, agents={})
    assert page.index('id="launch"') < page.index('class="rc-line"') and ui.RECHECK_JS in page
    assert page.index(ui.RESV_JS) < page.index(ui.RECHECK_JS)


def _srow(conn, iid):
    return recheck_view.settings_row(dict(tracker.get(conn, iid)), today=tracker.today_str())


def test_settings_row_only_for_open_issue_without_recheck(conn):
    """안 걸린 안 끝난 이슈의 입구는 설정 칸 줄이다(이슈 #20485 5-2). 걸린 이슈(보관·돌아옴)와 닫힌 이슈는 이 줄이 없다."""
    none = _mk(conn)
    h = _srow(conn, none)
    assert h.startswith('<div class="kvr rc-krow"><span class="k">다시 챙길 날</span>') and h.count("<a ") == 1 and "날짜 잡기</a>" in h
    assert html.unescape(re.search(r'href="([^"]+)"', h).group(1)) == f"/issues/{none}/recheck?back=/issues/{none}"
    assert 'data-resv' in h
    assert _srow(conn, _mk(conn, "recheck")) == "" and _srow(conn, _mk(conn, "due")) == ""
    tracker.update(conn, none, state="done")
    assert _srow(conn, none) == ""
    # 화면 — 안 걸린 이슈는 마감·약속일 줄 바로 뒤, 머리 카드에는 없다. 걸린 이슈는 머리 카드에 서고 설정 칸에는 없다
    fresh = _mk(conn)
    _code, page = issues.render_issue_detail("T", fresh, agents={})
    assert page.index("마감·약속일") < page.index('class="kvr rc-krow"') and 'class="rc-line"' not in page
    held = _mk(conn, "recheck")
    _code, page = issues.render_issue_detail("T", held, agents={})
    assert 'class="rc-line"' in page and "rc-krow" not in page.split("</style>")[-1]


def test_info_face_waiting_started_today():
    """오늘 걸기 시작한 이슈는 「기다린 지 0일」이 아니라 창과 같은 말로 센다(4.2 「첫날」, 실측 2026-12-09)."""
    today = _day(0)
    row = {"state": "open", "archived_until": _day(7), "wait_since": today, "wait_note": NOTE}
    first, second = recheck.face_lines(row, today)
    assert first == f"{_wd(_day(7))}에 다시 챙긴다 — {NOTE}"
    assert second == f"{recheck_view.SINCE_TODAY} · 다시 챙길 날 {_wd(_day(7))} · 그때까지 보관함에"
    assert "0일" not in second
    _first, second = recheck.face_lines(dict(row, wait_since=_day(-3)), today)
    assert second.startswith(f"기다린 지 3일 · {_wd(_day(-3))}부터 · ")


# ── 대화 ⋮ ──────────────────────────────────────────────────────────────────

def test_talk_menu_word(conn):
    base = {"state": "open", "archived_until": None, "wait_since": "", "wait_note": ""}
    today = _day(0)
    assert recheck.menu_word(base, today) == "다시 챙길 날"
    assert recheck.menu_word(dict(base, archived_until=_day(7), wait_since=_day(-1)), today) == f"{_wd(_day(7))}에 다시 챙긴다"
    assert recheck.menu_word(dict(base, archived_until=_day(-8), wait_since=_day(-50)), today) == "챙길 차례 8일 지남"
    assert recheck.menu_word(dict(base, state="done"), today) == ""
    iid = _mk(conn, "due")
    item = talkview._recheck_item(iid, recheck.menu_word(tracker.get(conn, iid), today))
    assert 'class="tk-mi" role="menuitem" data-resv' in item and "챙길 차례 8일 지남" in item
    assert html.unescape(re.search(r'href="([^"]+)"', item).group(1)) == f"/issues/{iid}/recheck?back=/issues/{iid}/talk"
    assert talkview._recheck_item(iid, "") == ""
    facts = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 0, "rc": "다시 챙길 날"}
    m = talkview._menu_html(iid, {}, token="T", facts=facts)
    assert m.index('data-act="pin"') < m.index("data-resv") < m.index('data-act="relaunch"')
    assert "data-resv" not in talkview._menu_html(iid, {}, token="T", facts=dict(facts, rc=""))


def test_recheck_window_back_keeps_issue_pages(conn):
    assert recheck_view._back("/issues/12/talk") == "/issues/12/talk" and recheck_view._back("/issues/12") == "/issues/12"
    assert recheck_view._back("//evil") == "/issues" and recheck_view._back("/issues/12/x") == "/issues"


# ── 보관함 ──────────────────────────────────────────────────────────────────

def test_archive_box_rows(conn):
    today = _day(0)
    later = {"state": "open", "archived_until": _day(5), "wait_since": _day(-14), "wait_note": "2주 동안 연락 없으면 끝"}
    plain = {"state": "open", "archived_until": _day(6), "wait_since": "", "wait_note": ""}
    assert recheck.park_text(later, today) == f"{_wd(_day(5))} 내 차례로 · 2주 동안 연락 없으면 끝 · 14일째"
    assert recheck.park_text(dict(later, wait_note=""), today) == f"{_wd(_day(5))} 내 차례로 · 14일째"
    assert recheck.park_text(plain, today) == f"{_wd(_day(6))} 대기로 · 보관"
    # 상태별 ?archived=1 — 알약 뒤 글
    a, b = _mk(conn), _mk(conn)
    _force(conn, a, _day(5), _day(-14), "2주 동안 연락 없으면 끝")
    assert tracker.archive(conn, b, _day(6))
    h = issues.issue_rows([dict(tracker.get(conn, a)), dict(tracker.get(conn, b))], "T", "/issues?archived=1")
    assert f'<span class="pill acc">{ui.icon("flag")} {_wd(_day(5))} 내 차례로</span> · 2주 동안 연락 없으면 끝 · 14일째' in h
    assert f'<span class="pill idle">{ui.icon("inventory_2")} {_wd(_day(6))} 대기로</span> · 보관' in h
    # 만든 순 — 상태 낱말 「보관」이 앞(계획 1절 마)
    assert mv.tail(dict(later, st="arch"), today) == f'<b class="mv-mut">보관</b> · {_wd(_day(5))} 내 차례로 · 2주 동안 연락 없으면 끝 · 14일째'
    assert mv.tail(dict(plain, st="arch"), today) == f'<b class="mv-mut">보관</b> · {_wd(_day(6))} 대기로'
    due = {"state": "open", "st": "open", "archived_until": _day(-8), "wait_since": _day(-50), "wait_note": NOTE}
    assert mv.tail(due, today).endswith(f" · 챙길 차례 8일 지남 · {NOTE} · 50일째")
    got = tracker.made_rows(conn, today=today)
    row = next(r for r in got["rows"] if r["id"] == a)
    assert (row["wait_since"], row["wait_note"]) == (_day(-14), "2주 동안 연락 없으면 끝")


def test_status_list_pill_for_due_recheck(conn):
    iid = _mk(conn, "due")
    h = issues.issue_rows([dict(tracker.get(conn, iid))], "T", "/issues")
    assert f'<span class="pill warn">{ui.icon("flag")} 챙길 차례 8일 지남</span>' in h
    assert ui.RESV_JS in h and ui.RECHECK_JS in h
    plain = _mk(conn)
    _force(conn, plain, _day(-3))
    assert "돌아옴" in issues.issue_rows([dict(tracker.get(conn, plain))], "T", "/issues")
