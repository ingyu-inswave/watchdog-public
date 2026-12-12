"""예약 창(이슈 #20018 판 4) — 네 동작의 창이 무엇을 보이고, 보낸 것이 예약을 어떻게 바꾸며, 어느 화면에서 열리나.

무엇이 바뀌는지의 글은 `test_diagnose.py`, 쓰기의 규칙은 `test_resvact.py` 가 잰다. 창의 움직임은 `test_resv_js.py` 다."""
import html
import json
import re

import pytest

import batch
import flow
import issues
import next_view as nv
import preflight
import reserve
import resv_view
import resvact
import sessionlist
import tracker
from test_diag_view import snap  # noqa: F401
from test_diagnose import DONE, _at, _day, _issue, _log, _pans, _quiet, _until, _wd  # noqa: F401
from test_next_view import TOKEN, _hidden, _launch_forms, conn, lc  # noqa: F401

NASTY = '첫 <b>"굵게"</b> & 끝'


def _win(conn, iid, do, *, back="", now=None, **kw):
    got, _frag = nv._prep(conn, iid, registry=((), ""), diag=False, force_pf=do == "now", **kw)
    return resv_view.window(conn, got["issue"], got["launch"], do, token="T", back=back, today=_day(0), now=now or _at(7, 30))


def _reserved(conn, n=6, cond="이레 지켜보기", **kw):
    return _issue(conn, state="doing", body=_pans(DONE, _until(n, cond)), **kw)


def _forms(h):
    return {m.group(1): m.group(0) for m in re.finditer(r'<form class="rsv-f"[^>]*data-rs-do="(\w+)".*?</form>', h, re.S)}


def _when(h):
    return [(v, bool(on), html.unescape(d)) for v, on, d in re.findall(
        r'name="at" value="([^"]+)"( checked)?><span><span class="n">[^<]+</span> <span class="d"[^>]*>([^<]*)</span>', h)]


# ── 걸기와 변경 ─────────────────────────────────────────────────────────────

def test_book_window_offers_three_days_from_today_and_counts_the_crowded_one(conn):
    for _n in range(2):
        tracker.resv_set(conn, _issue(conn), _day(7), "")
    _reserved(conn, 7)
    iid = _issue(conn)
    h = _win(conn, iid, "book")
    said = f"{_wd(_day(7))} 08:00 · 그날 예약 3건"
    assert _when(h) == [(_day(1), True, f"{_wd(_day(1))} 08:00"), (_day(7), False, said), (_day(28), False, f"{_wd(_day(28))} 08:00"),
                        ("pick", False, "")]
    form = _forms(h)["book"]
    assert _hidden(form) == {"token": "T", "act": "book", "was": "", "back": ""} and f'action="/issues/{iid}/resv"' in form
    assert json.loads(html.unescape(re.search(r'data-busy="([^"]*)"', form).group(1))) == {_day(7): 3}
    assert f"<span data-rs-lab>{_wd(_day(1))} 08:00 예약</span>" in form and "누르면 바뀌는 것" in form and "data-was-at" not in form
    assert "disabled" not in h and list(_forms(h)) == ["book"]          # 스크립트가 없어도 눌린다


def test_today_can_be_picked_only_before_the_hour(conn):
    iid = _issue(conn)
    assert f'min="{_day(0)}"' in _win(conn, iid, "book") and f'data-min="{_day(0)}"' in _win(conn, iid, "book")
    assert f'min="{_day(1)}"' in _win(conn, iid, "book", now=_at(8))


def test_todays_held_reservation_can_keep_its_day(conn):
    """08:00 이 지나도 안 떴으면 오늘을 그대로 둘 수 있고, 창은 그때 언제 뜨는지 말한다. 앞날 예약에서는 오늘을 새로 못 고른다."""
    late = _at(9, 30)
    note = "오늘 08:00 은 지났다. 날짜를 그대로 두면 다음 08:00 차례다"
    held, ahead = _reserved(conn, 0), _reserved(conn)
    h = _win(conn, held, "edit", now=late)
    assert f'value="{_day(0)}" min="{_day(0)}"' in h and f'data-min="{_day(0)}"' in h and note in h
    h = _win(conn, ahead, "edit", now=late)
    assert f'min="{_day(1)}"' in h and f'data-min="{_day(1)}"' in h and note not in h
    assert note not in _win(conn, held, "edit")                 # 08:00 전이면 오늘 뜬다
    tracker.add_log(conn, held, f"[판 깨움] 판 2 {_day(0)} — backstop")
    h = _win(conn, held, "edit", now=late)
    assert f'data-min="{_day(1)}"' in h and note not in h


def test_edit_window_starts_from_what_it_has_and_carries_the_cancel(conn):
    iid = _reserved(conn, rounds=1, cond=NASTY)
    h = _win(conn, iid, "edit")
    assert _when(h)[-1] == ("pick", True, f"{_wd(_day(6))} 08:00") and f'name="day" aria-label="날짜" value="{_day(6)}"' in h
    f = _forms(h)
    assert list(f) == ["book", "cancel"] and h.index('data-rs-do="book"') < h.index('data-rs-do="cancel"')
    assert _hidden(f["book"])["was"] == _hidden(f["cancel"])["was"] == _day(6) and _hidden(f["cancel"])["act"] == "cancel"
    assert f'data-was-at="{_day(6)}"' in f["book"] and "예약 취소 — 그날 안 뜬다" in f["cancel"] and ">닫기</a>" in h
    # 사람이 적은 글은 글자 그대로 — 태그도 속성도 되지 않는다
    esc = "첫 &lt;b&gt;&quot;굵게&quot;&lt;/b&gt; &amp; 끝"
    assert f">{esc}</textarea>" in h and f'data-was-cond="{esc}"' in h and "<b>\"굵게" not in h


def test_blank_condition_comes_back_blank(conn):
    iid = _reserved(conn, cond=reserve.COND_BLANK)
    assert '<textarea name="cond" rows="2"></textarea>' in _win(conn, iid, "edit")


def test_booking_again_keeps_what_to_measure_first(conn):
    h = _win(conn, _reserved(conn, -3), "book")
    assert ">이레 지켜보기</textarea>" in h and _when(h)[0][:2] == (_day(1), True) and _hidden(_forms(h)["book"])["was"] == _day(-3)


def test_the_pan_that_comes_first_travels_with_the_form(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(3), _until(6)))
    assert f'data-other="{_day(6)}" data-other-k="2"' in _win(conn, iid, "edit")
    assert "data-other" not in _win(conn, _reserved(conn), "edit")


def test_book_window_warns_when_the_day_will_not_launch(conn, monkeypatch):
    iid = _issue(conn)
    tracker.add_dep(conn, iid, _issue(conn, title="앞"))
    assert "그날이 와도 안 뜬다 — 선행 #" in _win(conn, iid, "book")
    monkeypatch.setattr(batch, "catalog_off", lambda conn, key: key == "pan-wake")
    assert "그날이 와도 안 뜬다 — 판 깨우기가 꺼져 있다" in _win(conn, _issue(conn), "book")


def test_book_window_on_a_recheck_issue_says_to_clear_the_date_first(conn):
    """이슈 #20147 규칙 라 — 걸 수는 있고, 창이 안 뜬다고 먼저 말한다."""
    iid = _issue(conn)
    at = _day(7)
    assert tracker.recheck_set(conn, iid, at, _day(0), "") is not None
    h = html.unescape(_win(conn, iid, "book"))
    assert f"그날이 와도 안 뜬다 — 다시 챙길 날 {_wd(at)}이 걸려 있다. 먼저 날짜를 지운다" in h
    assert "data-rs-go" in h                                             # 걸 수는 있다
    tracker.add_dep(conn, iid, _issue(conn, title="앞"))                 # 다른 까닭이 앞서면 그 말만 한다
    tracker.recheck_clear(conn, iid)
    assert "먼저 날짜를 지운다" not in html.unescape(_win(conn, iid, "book"))


# ── 지금 띄우기와 사건 예약의 취소 ──────────────────────────────────────────

def test_now_window_is_the_head_line_launch_form(conn):
    iid = _reserved(conn, rounds=1)
    h = _win(conn, iid, "now", back="/")
    assert f"{_wd(_day(6))} 08:00 을 기다리지 않고 바로 띄운다." in h and f"{_wd(_day(6))} 08:00 그대로 — 그날 또 뜬다" in h
    assert resv_view.LEDGER_NOTE in h and "이레 지켜보기" in h
    (action, _attrs, body), = _launch_forms(h)
    assert action == f"/issues/{iid}/session" and "지금 2회차 띄우기" in body and _hidden(body)["back"] == flow.NOW_BACK
    assert (_hidden(body)["quick"], _hidden(body)["pf_seen"]) == ("1", "")
    assert _hidden(_launch_forms(_win(conn, iid, "now", back="/issues"))[0][2])["back"] == flow.BACK
    assert _hidden(_launch_forms(_win(conn, iid, "now"))[0][2])["back"] == ""


def test_now_window_of_a_row_reservation_says_it_is_used_up(conn):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, _day(6), "")
    h = _win(conn, iid, "now")
    assert "쓴 것으로 끝난다" in h and resv_view.LEDGER_NOTE not in h


def test_now_window_shows_the_warning_it_was_drawn_with(conn, monkeypatch):
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [{"kind": "path", "label": "/srv/none.sh"}])
    monkeypatch.setattr(preflight, "probe", lambda r, **kw: [{"label": "/srv/none.sh", "ok": False, "detail": "경로 없음"}])
    h = _win(conn, _reserved(conn, rounds=1), "now", measure=True)
    body = _launch_forms(h)[0][2]
    assert "warnrow" in h and h.index("warnrow") < h.index("data-launch") and _hidden(body)["pf_seen"] == "unreach"
    assert "그래도 지금 2회차 띄우기" in body


def test_event_reservation_windows(conn):
    iid = _issue(conn, tags="wait:push")
    h = _win(conn, iid, "cancel")
    assert "다음 push 뒤" in h and "없음 — 내가 띄울 때까지 안 뜬다" in h and 'class="btn sm danger"' in h and _hidden(_forms(h)["cancel"])["was"] == ""
    assert "다음 push 뒤에 돈다 — 그때를 기다리지 않고 바로 띄운다." in _win(conn, iid, "now")


def test_window_that_cannot_act_says_why_and_has_no_button(conn):
    for iid, do, why in ((_issue(conn), "edit", "지금은 예약이 없다"), (_issue(conn, state="done"), "book", "닫힌 이슈다"),
                         (_issue(conn, state="hold"), "book", "사람이 보류했다")):
        h = _win(conn, iid, do)
        assert why in h and "<form" not in h and ">닫기</a>" in h


# ── 주소 ────────────────────────────────────────────────────────────────────

def test_window_address_is_a_page_and_a_fragment(lc, conn):      # noqa: F811
    iid = _issue(conn, title="제목 <i>x</i>")
    code, page = lc.get(f"/issues/{iid}/resv?do=book")
    assert code == 200 and page.lstrip().lower().startswith("<!doctype") and 'class="card rsv-pg"' in page and "wdResv" in page
    code, frag = lc.get(f"/issues/{iid}/resv?do=book&back=/issues%3Fview%3Dlist&frag=1")
    assert code == 200 and frag.startswith('<div class="rsv-in"') and frag.split("data-rs-do")[1][:20] in page
    assert 'data-rs-x href="/issues?view=list"' in frag and "제목 &lt;i&gt;x" in frag and "<i>x" not in frag
    assert 'data-rs-x href="/issues"' in lc.get(f"/issues/{iid}/resv?do=book&back=//evil.example&frag=1")[1]      # 바깥 주소로 안 돌려보낸다
    assert lc.get("/issues/999999/resv?do=book")[0] == 404 and lc.get("/issues/999999/resv?frag=1") == (404, '<p class="dgn-fail">없는 이슈다</p>')


@pytest.mark.parametrize("kw, title", [({}, "예약 띄우기"), ({"state": "doing", "body": _pans(_until(6))}, "예약 변경"),
                                       ({"state": "doing", "body": _pans(_until(-3))}, "예약 띄우기"), ({"tags": "wait:push"}, "예약 취소")])
def test_address_without_an_action_opens_the_fitting_one(lc, conn, kw, title):      # noqa: F811
    assert f'<p class="rsv-k">{title}</p>' in lc.get(f"/issues/{_issue(conn, **kw)}/resv?do=x&frag=1")[1]


# ── 보내기 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def morning(monkeypatch):
    """오늘 07:30 — 오늘도 고를 수 있는 때."""
    monkeypatch.setattr(tracker, "_now", lambda: f"{_day(0)}T07:30:00")


def _post(lc, iid, **f):
    code, _loc, body = lc.post(f"/issues/{iid}/resv", f, token=TOKEN)
    return code, body


def test_book_change_and_cancel_by_post(lc, conn, morning, monkeypatch):      # noqa: F811
    dropped = []
    monkeypatch.setattr(sessionlist, "drop_list_cache", lambda: dropped.append(1))
    iid = _issue(conn)
    code, body = _post(lc, iid, act="book", at=_day(7), day=_day(1), cond="재기\n둘째", was="", fmt="json")
    assert (code, json.loads(body)) == (200, {"ok": True, "said": f"예약했다 — {_day(7)[5:]} 08:00 에 띄운다"}) and dropped == [1]
    row = tracker.get(conn, iid)
    assert (row["resv_at"], row["resv_cond"]) == (_day(7), "재기 둘째")
    assert _post(lc, iid, act="book", at="pick", day=_day(9), was=_day(7), fmt="json")[0] == 200
    assert (tracker.get(conn, iid)["resv_at"], tracker.get(conn, iid)["resv_cond"]) == (_day(9), "")
    # 그새 바뀐 예약 — 아무것도 안 바꾸고 지금 것을 말한다
    for act in ("book", "cancel"):
        code, body = _post(lc, iid, act=act, at=_day(1), was=_day(7), fmt="json")
        assert code == 409 and not json.loads(body)["ok"] and f"예약 {_day(9)[5:]}" in json.loads(body)["said"]
    assert tracker.get(conn, iid)["resv_at"] == _day(9) and dropped == [1, 1]
    assert json.loads(_post(lc, iid, act="cancel", was=_day(9), fmt="json")[1]) == {"ok": True, "said": "예약을 취소했다 — 내가 띄울 때까지 안 뜬다"}
    assert tracker.get(conn, iid)["resv_at"] == "" and tracker.NO_LAUNCH_TAG in tracker.get(conn, iid)["tags"]


def test_bad_posts_change_nothing(lc, conn, morning):      # noqa: F811
    iid = _issue(conn)
    for f in ({"act": "book", "at": _day(-1)}, {"act": "book", "at": "내일"}, {"act": "book", "at": "pick"}, {"act": "x"}, {}):
        code, body = _post(lc, iid, fmt="json", **f)
        assert code == 400 and json.loads(body)["said"].endswith(resvact.SAME)
    assert tracker.get(conn, iid)["resv_at"] == "" and tracker.logs(conn, iid) == []
    assert lc.post(f"/issues/{iid}/resv", {"act": "book", "at": _day(1)}, token="틀림")[0] == 403
    assert _post(lc, 999999, act="book", at=_day(1), fmt="json")[0] == 404


def test_form_without_script_goes_back_where_it_came_from(conn, morning):
    def post(iid, **f):
        return issues.handle_resv(iid, {k: [v] for k, v in f.items() if v})
    iid = _issue(conn)
    assert post(iid, act="book", at=_day(1)) == (200, "", f"/issues/{iid}#launch")
    assert post(iid, act="book", at=_day(2), was=_day(1), back="/issues?view=list") == (200, "", "/issues?view=list")
    code, page, loc = post(iid, act="cancel", was=_day(1))
    assert (code, loc) == (409, "") and "그새 바뀌었다" in page and "예약을 바꾸지 않았다" in page


# ── 손잡이 ──────────────────────────────────────────────────────────────────

def _resv_links(h):
    """예약 창 링크만 — 같은 `data-resv` 로 여는 다시 챙길 날 창(`/recheck`, 이슈 #20147)은 뺀다."""
    return [(html.unescape(a), re.sub(r"<[^>]+>", " ", t).split(maxsplit=1)[1].strip())
            for a, t in re.findall(r'<a class="[^"]*" data-resv href="([^"]+)"[^>]*>(.*?)</a>', h) if "/recheck" not in a]


def test_reserved_head_line_stays_folded_and_narrow_with_two_buttons(conn):
    iid = _reserved(conn, rounds=1)
    _log(conn, iid, "남은 일은 셋이다", 1)
    h = nv.render_head_for(conn, iid, token="T", registry=((), ""))[0]
    assert 'class="nx-line dg-own dg-q"' in h and "누르면 바뀌는 것" not in h and "남은 일은 셋이다" not in h and "<form" not in h
    assert _resv_links(h) == [(f"/issues/{iid}/resv?do=edit", "예약 변경"), (f"/issues/{iid}/resv?do=now", "지금 띄우기")]


def test_turn_to_launch_keeps_one_filled_button(conn):
    iid = _issue(conn, state="doing", rounds=1)
    h = nv.render_head_for(conn, iid, token="T", registry=((), ""))[0]
    assert _resv_links(h) == [(f"/issues/{iid}/resv?do=book", "예약 띄우기")] and len(_launch_forms(h)) == 1
    assert "<h3>누르면 바뀌는 것</h3>" in h                             # 창의 표는 창에 있어 묶음이 하나다


def test_head_taken_by_another_job_still_reaches_the_window(conn):
    iid = _reserved(conn, rounds=1)
    got, frag = nv._prep(conn, iid, registry=((), ""))
    got["next"] = {"kind": "rep", "iid": iid, "also": [], "action": {"kind": "report"},
                   "hit": {"kind": "rep", "iid": iid, "rid": 7, "rtitle": "1차", "at": "2026-12-01T10:00:00", "verdict": ""}}
    got["launch"]["branch"] = "other"
    h = nv.render_line(got, token="T", frag=frag)
    assert '<details class="dg-d" data-fresh-ok><summary' in h and len(_resv_links(h[h.index('class="dg-in"'):])) == 2


def test_reserved_diag_foot_has_both_buttons_back_to_issues(conn):
    """옛 「지금」 예약 행(`now_view._resv_row`)은 #20145 판 2 로 걷었다 — 진단 바닥의 두 단추와 돌아올 곳만 잰다."""
    iid = _reserved(conn, rounds=1)
    foot = nv.render_diag_for(conn, iid, token="T", registry=((), ""))
    # 기본 갈래(`on=flow`, `next_view.DIAG_ON`)의 돌아올 곳은 이슈 화면이다
    assert _resv_links(foot[foot.index('class="dg-foot"'):]) == [(f"/issues/{iid}/resv?do=edit&back=/issues", "예약 변경"),
                                                                 (f"/issues/{iid}/resv?do=now&back=/issues", "지금 띄우기")]


def test_row_menus_carry_the_window_only_on_reserved_rows(conn):
    dated, push, plain = _reserved(conn), _issue(conn, tags="wait:push"), _issue(conn)
    for iid, want in ((dated, ["예약 변경", "지금 띄우기"]), (push, ["예약 취소", "지금 띄우기"]), (plain, [])):
        row = flow.one(conn, iid)
        menu = issues._row_menu(row["issue"], "T", "/issues", turn=row["turn"])
        assert [t for _a, t in _resv_links(menu)] == want
    listed = issues.issue_rows(
        issues._with_turns(conn, [dict(tracker.get(conn, i)) for i in (dated, plain)], chain=False), "T", "/issues?view=list")
    assert [a for a, _t in _resv_links(listed)] == [f"/issues/{dated}/resv?do={do}&back=/issues%3Fview%3Dlist" for do in ("edit", "now")]
    assert "wdResv" in listed


def test_canceled_issue_waits_for_a_person(conn):
    iid = _reserved(conn, rounds=1)
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    row = flow.one(conn, iid)
    assert (row["bucket"], row["status"]) == ("wait", "사람이 띄울 판")


def test_every_screen_that_opens_the_window_loads_it():
    import inspect
    import flow_view
    for fn in (flow_view.render_page, issues.render_issue_detail):
        assert "ui.RESV_JS" in inspect.getsource(fn)
