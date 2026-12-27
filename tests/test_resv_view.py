"""예약 창(이슈 #20018 판 4) — 네 동작의 창이 무엇을 보이고, 보낸 것이 예약을 어떻게 바꾸며, 어느 화면에서 열리나.

무엇이 바뀌는지의 글은 `test_diagnose.py`, 쓰기의 규칙은 `test_resvact.py` 가 잰다. 창의 움직임은 `test_resv_js.py` 다."""
import html
import json
import re

import pytest

import acctroom
import batch
import chain_state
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
    """[(값, 골랐나, 덧글)] — 잠긴 줄은 값 앞에 「off:」."""
    return [(("off:" if off else "") + v, bool(on), html.unescape(d)) for v, on, off, d in re.findall(
        r'name="at" value="([^"]+)"( checked)?( disabled)?>(?:<span class="msr"[^>]*>\w+</span>)?<span><span class="n">[^<]+</span> '
        r'<span class="d"[^>]*>([^<]*)</span>', h)]


def _attr(form, name):
    return html.unescape(re.search(rf' {name}="([^"]*)"', form).group(1))


ROOM_NO = "계정 여유 기준이 꺼져 있어 고를 수 없다"


# ── 걸기와 변경 ─────────────────────────────────────────────────────────────

def test_book_window_offers_room_time_and_four_days_and_counts_the_crowded_one(conn):
    """줄 차례 — 계정 여유, 시각 칸, 오늘·내일·한 주 뒤·4주 뒤, 날짜 고르기(판단 2). 스냅숏 없는 시험 관제소는 「못 읽음」이라 계정 여유 줄이 잠긴다."""
    for _n in range(2):
        tracker.resv_set(conn, _issue(conn), _day(7), "")
    _reserved(conn, 7)
    iid = _issue(conn)
    h = _win(conn, iid, "book")
    said = f"{_wd(_day(7))} 08:00 · 그날 예약 3건"
    assert _when(h) == [("off:room", False, "사용량을 못 읽어 고를 수 없다"), (_day(0), False, f"{_wd(_day(0))} 08:00"),
                        (_day(1), True, f"{_wd(_day(1))} 08:00"), (_day(7), False, said),
                        (_day(28), False, f"{_wd(_day(28))} 08:00"), ("pick", False, "")]
    assert h.index('value="room"') < h.index('name="time"') < h.index(f'value="{_day(0)}"')
    form = _forms(h)["book"]
    assert _hidden(form) == {"token": "T", "act": "book", "was": "", "back": ""} and f'action="/issues/{iid}/resv"' in form
    assert json.loads(_attr(form, "data-busy")) == {_day(7): 3} and _attr(form, "data-mode") == "book"
    assert f"<span data-rs-lab>{_wd(_day(1))} 08:00 예약</span>" in form and "누르면 바뀌는 것" in form
    assert (_attr(form, "data-hm"), _attr(form, "data-was"), _attr(form, "data-tick"), _attr(form, "data-early-tick")) == ("08:00", "", "10", "5")
    assert json.loads(_attr(form, "data-room"))["state"] == "unknown" and _attr(form, "data-now") == f"{_day(0)}T07:30:00"
    assert 'name="time" inputmode="numeric"' in form and 'value="08:00"' in form
    assert list(_forms(h)) == ["book"] and "rsv-cx" not in h                    # 걸기 창에는 취소가 없다


def test_today_opens_only_while_the_time_is_five_minutes_ahead(conn):
    iid = _issue(conn)
    assert _when(_win(conn, iid, "book"))[1] == (_day(0), False, f"{_wd(_day(0))} 08:00")                 # 07:30, 08:00 — 열림
    assert _when(_win(conn, iid, "book", now=_at(7, 58)))[1] == (f"off:{_day(0)}", False, "08:00 은 지났다 — 위 시각을 늦추면 고른다")
    tracker.setting_set(conn, "resv.default_time", "18:30")                   # 기본 시각을 늦추면 낮에도 오늘이 열린다
    h = _win(conn, iid, "book", now=_at(9))
    assert _when(h)[1] == (_day(0), False, f"{_wd(_day(0))} 18:30") and 'value="18:30"' in h
    assert f'min="{_day(0)}"' in h and f'data-min="{_day(0)}"' in h


def test_todays_held_reservation_can_keep_its_day(conn):
    """08:00 이 지나도 안 떴으면 오늘을 그대로 둘 수 있고, 창은 그때 언제 뜨는지 말한다. 앞날 예약에서는 오늘이 잠긴다."""
    late = _at(9, 30)
    note = "오늘 08:00 은 지났다. 날짜를 그대로 두면 다음 차례(10분 안)에 뜬다"  # 10분 tick 이 깨운다 — 「다음 08:00」은 「다음 차례(10분 안)」(이슈 #20485 3-2)
    held, ahead = _reserved(conn, 0), _reserved(conn)
    h = _win(conn, held, "edit", now=late)
    assert f'value="{_day(0)}" min="{_day(0)}"' in h and _attr(_forms(h)["book"], "data-keep") == "1" and note in h
    assert _when(h)[1][0] == _day(0)                                          # 그대로 두는 오늘은 잠그지 않는다
    h = _win(conn, ahead, "edit", now=late)
    assert _when(h)[1][0] == f"off:{_day(0)}" and note not in h
    assert note not in _win(conn, held, "edit")                 # 08:00 전이면 오늘 뜬다
    tracker.add_log(conn, held, f"[판 깨움] 판 2 {_day(0)} — backstop")
    h = _win(conn, held, "edit", now=late)
    assert _attr(_forms(h)["book"], "data-keep") == "0" and note not in h


def test_edit_window_starts_from_what_it_has_and_links_the_cancel_window(conn):
    iid = _reserved(conn, rounds=1, cond=NASTY)
    h = _win(conn, iid, "edit", back="/issues")
    assert _when(h)[-1] == ("pick", True, f"{_wd(_day(6))} 08:00") and f'name="day" aria-label="날짜" value="{_day(6)}"' in h
    f = _forms(h)
    assert list(f) == ["book"] and _hidden(f["book"])["was"] == f"{_day(6)}T08:00" == _attr(f["book"], "data-was")
    # 취소는 바로 보내지 않고 취소 창으로 간다(판단 37)
    cx = re.search(r'<a class="rsv-cx" href="([^"]+)" data-resv>.*?</a>', h).group(0)
    assert f"/issues/{iid}/resv?do=cancel&amp;back=/issues" in cx and "예약 취소 — 내가 띄울 때까지 안 뜬다" in cx and ">닫기</a>" in h
    # 사람이 적은 글은 글자 그대로 — 태그도 속성도 되지 않는다
    esc = "첫 &lt;b&gt;&quot;굵게&quot;&lt;/b&gt; &amp; 끝"
    assert f">{esc}</textarea>" in h and f'data-was-cond="{esc}"' in h and "<b>\"굵게" not in h
    assert "<dt>먼저 잴 것</dt><dd data-rs-cond><span>그대로</span>" in h


def test_blank_condition_comes_back_blank(conn):
    iid = _reserved(conn, cond=reserve.COND_BLANK)
    assert '<textarea name="cond" rows="2"></textarea>' in _win(conn, iid, "edit")


def test_booking_again_keeps_what_to_measure_first(conn):
    h = _win(conn, _reserved(conn, -3), "book")
    assert ">이레 지켜보기</textarea>" in h and _when(h)[2][:2] == (_day(1), True) and _hidden(_forms(h)["book"])["was"] == f"{_day(-3)}T08:00"


def test_the_pan_that_comes_first_travels_with_the_form(conn):
    iid = _issue(conn, state="doing", body=_pans(_until(3), _until(6)))
    assert f'data-other="{_day(6)}T08:00" data-other-k="2"' in _win(conn, iid, "edit")
    assert "data-other" not in _win(conn, _reserved(conn), "edit")


def test_book_window_warns_when_the_time_will_not_launch(conn, monkeypatch):
    iid = _issue(conn)
    tracker.add_dep(conn, iid, _issue(conn, title="앞"))
    assert "그때가 와도 안 뜬다 — 선행 #" in _win(conn, iid, "book")
    monkeypatch.setattr(batch, "catalog_off", lambda conn, key: key == "pan-wake")
    assert "그때가 와도 안 뜬다 — 판 깨우기가 꺼져 있다" in _win(conn, _issue(conn), "book")


def test_book_window_on_a_recheck_issue_says_to_clear_the_date_first(conn):
    """이슈 #20147 규칙 라 — 걸 수는 있고, 창이 안 뜬다고 먼저 말한다."""
    iid = _issue(conn)
    at = _day(7)
    assert tracker.recheck_set(conn, iid, at, _day(0), "") is not None
    h = html.unescape(_win(conn, iid, "book"))
    assert f"그때가 와도 안 뜬다 — 다시 챙길 날 {_wd(at)}이 걸려 있다. 먼저 날짜를 지운다" in h
    assert "data-rs-go" in h                                             # 걸 수는 있다
    tracker.add_dep(conn, iid, _issue(conn, title="앞"))                 # 다른 까닭이 앞서면 그 말만 한다
    tracker.recheck_clear(conn, iid)
    assert "먼저 날짜를 지운다" not in html.unescape(_win(conn, iid, "book"))


# ── 계정 여유(이슈 #20485 3-2) ──────────────────────────────────────────────

def _snap(pct, name="fin03", reset=None):
    acctroom.publish([{"name": name, "weekly_pct": pct, "resets_at": reset, "active": True}])


def _status(h):
    m = re.search(r'<div class="rsv-st (\w+)" role="status">(.*?)</div></div>', h, re.S)
    return m.group(1), re.sub(r"<[^>]+>", "", m.group(2).split('<a class="rsv-set"')[0]).replace("data_usage", "").replace("token", "", 1).strip()


def test_status_line_says_room_full_unknown_and_off(conn):
    iid = _issue(conn)
    assert _status(_win(conn, iid, "book")) == ("warn", "계정 사용량을 못 읽는다정한 때에 그래도 못 읽으면 여유를 보지 않고 띄운다. "
                                                        "「계정 여유가 돌아오면」은 읽힐 때까지 기다린다.")
    _snap(4, "whbaek76")
    st, text = _status(_win(conn, iid, "book"))
    assert st == "ok" and text.startswith("계정 여유 있음 whbaek76 이번 주 4% 씀어느 때를 골라도 그때 90% 이상 썼으면")
    _snap(97, reset=f"{_day(1)}T16:00:00")
    h = _win(conn, iid, "book")
    st, text = _status(h)
    assert st == "warn" and text.startswith(f"계정 여유 없음 fin03 이번 주 97% 씀 · {_wd(_day(1))} 16:00 초기화")
    link = re.search(r'<a class="rsv-set"[^>]*>', h).group(0)
    assert 'href="/settings#set-launch_acct_floor"' in link and 'target="_blank"' in link and "(새 탭)" in h
    tracker.setting_set(conn, "launch.acct_floor", "0")
    assert _status(_win(conn, iid, "book"))[1].startswith("계정 여유 기준이 꺼져 있다정한 때에 여유를 보지 않고 띄운다.")


@pytest.mark.parametrize("pct, pick, room", [(97, "room", "room"), (97, "d1", "d1"), (4, "room", "d1"), (None, "room", "d1")])
def test_first_pick_follows_the_setting_and_the_room(conn, pct, pick, room):
    if pct is not None:
        _snap(pct)
    tracker.setting_set(conn, "resv.first_pick", pick)
    h = _win(conn, _issue(conn), "book")
    on = [v for v, c, _d in _when(h) if c]
    assert on == (["room"] if room == "room" else [_day(1)])
    if room == "room":
        assert "<span data-rs-lab>계정 여유가 돌아오면 예약</span>" in h and '<details class="rsv-early" hidden>' in h
        assert "24시간 · 고치면 날짜 줄로 옮긴다" in h


def test_room_row_locks_while_unknown_or_off_unless_it_is_the_booking(conn):
    _snap(4, "whbaek76")
    iid = _issue(conn)
    assert resvact.book(conn, iid, "room", "먼저", was="")[0] == 200
    acctroom.publish([])                                                       # 이제 못 읽는다
    h = _win(conn, iid, "edit")
    assert _when(h)[0] == ("room", True, "사용량이 읽히고 90% 밑이면 10분 안에 뜬다") and ">먼저</textarea>" in h
    assert _hidden(_forms(h)["book"])["was"] == "room" and "data-rs-to><span>계정 여유가 돌아오면</span>" in h
    tracker.setting_set(conn, "launch.acct_floor", "0")
    assert _when(_win(conn, iid, "edit"))[0][0] == "room" and _when(_win(conn, _issue(conn), "book"))[0] == ("off:room", False, ROOM_NO)


def test_room_row_opens_for_an_account_the_hub_cannot_read(conn, monkeypatch):
    """그 PC 의 계정이 관제소가 모르는 것이면 서버가 받는다(이슈 #20676) — 창도 고르게 한다."""
    monkeypatch.setattr(acctroom, "strange", lambda pc: True)
    h = _win(conn, _issue(conn), "book")
    v, on, text = _when(h)[0]
    assert (v, on) == ("room", False) and text.startswith("쓴 양을 알 수 없는 계정이라 기다리지 않고 다음 차례 ")
    assert _status(h) == ("warn", "이 PC 의 계정은 쓴 양을 알 수 없다어느 때를 골라도 여유를 보지 않고 띄운다.")
    assert json.loads(_attr(_forms(h)["book"], "data-room"))["state"] == "strange" and "까지 미룬다" not in h


def test_room_booking_opens_the_edit_window(lc, conn):      # noqa: F811
    _snap(97)
    iid = _issue(conn)
    assert resvact.book(conn, iid, "room", "", was="")[0] == 200
    assert '<p class="rsv-k">예약 변경</p>' in lc.get(f"/issues/{iid}/resv?frag=1")[1]
    assert "지금은 예약이 없다" not in _win(conn, iid, "edit")


def test_condition_field_carries_the_session_mark(conn):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, f"{_day(3)}T18:30", "재기 [깨울 대상: #5 판 2 · 큐 7]")
    h = _win(conn, iid, "edit")
    form = _forms(h)["book"]
    assert 'name="early" autocomplete="off" spellcheck="false" aria-describedby="rsv-early-d" value="#5 판 2 · 큐 7"' in form
    assert _attr(form, "data-was-early") == "#5 판 2 · 큐 7" and ">재기</textarea>" in form and 'value="18:30"' in form
    assert "<dt>더 일찍</dt><dd data-rs-early><span>#5 판 2 · 큐 7 그대로</span>" in h
    say = html.unescape(re.search(r"data-rs-say>([^<]*)<", h).group(1))
    assert say == (f"{_wd(_day(3))} 18:30 부터 10분 안에 뜬다. 그 전이라도 다음이 모두 끝나면 5분 안에 뜬다: #5 판 2 착지 · 큐 7 머지. "
                   "그때도 사용량을 못 읽으면 여유를 보지 않고 띄운다.")
    tracker.resv_set(conn, iid, f"{_day(3)}T18:30", "재기 [깨울 대상: 아무 글]")      # 문법 밖 표지는 그대로 싣는다
    assert _attr(_forms(_win(conn, iid, "edit"))["book"], "data-was-early") == "아무 글"
    assert '<dt hidden>더 일찍</dt>' in _win(conn, _issue(conn), "book")


def test_engine_warnings_read_the_timer_cache(conn, monkeypatch):
    import time as _time
    iid = _issue(conn)
    h = _win(conn, iid, "book")
    assert "배치 tick" not in h and "머지 워커" not in h                       # 캐시가 없으면 모른다
    now = _time.time()
    cache = {"at": now - 3600, "units": {"merge-worker": {"state": "on", "last_at": now - 60}}}
    monkeypatch.setattr(resv_view.timers, "read_cache", lambda: cache)
    h = _win(conn, iid, "book")
    assert "정한 때도 계정 여유도 안 뜬다" in h and resv_view.MW_OFF not in h and _attr(_forms(h)["book"], "data-early-off") == "0"
    cache.update(at=now - 60, units={"merge-worker": {"state": "missing", "last_at": None}})
    h = _win(conn, iid, "book")
    assert "정한 때도 계정 여유도 안 뜬다" not in h and resv_view.MW_OFF in h and _attr(_forms(h)["book"], "data-early-off") == "1"
    assert h.index(resv_view.MW_OFF) > h.index('<details class="rsv-early"')


def test_engine_held_reservation_says_it_waits_for_room(conn):
    iid = _reserved(conn, 2)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    assert resv_view.HELD_ACCT in _win(conn, iid, "edit")


def test_skip_perms_stands_on_its_own_line(conn):
    tracker.setting_set(conn, "launch.skip_perms", "1")
    h = _win(conn, _issue(conn), "book")
    assert '<span class="sub"><b>권한 확인 생략</b> · 세션 발사 기본값</span>' in h and " · 권한 확인 생략</span>" not in h


def test_nothing_to_do_says_why_the_booking_went(conn):
    iid = _issue(conn)
    h = _win(conn, iid, "edit")
    assert "지금은 예약이 없다" in h and f'href="/issues/{iid}/resv?do=book" data-resv data-rs-next>' in h and "새로 예약하기" in h
    tracker.resv_set(conn, iid, _day(3), "")
    tracker.add_event(conn, "resv_on", issue_id=iid, detail=f"0:{_day(3)}T08:00")
    conn.execute("UPDATE session_event SET at=? WHERE issue_id=?", (f"{_day(0)}T07:00:00", iid))
    conn.commit()
    assert resvact.cancel(conn, iid, was=f"{_day(3)}T08:00")[0] == 200
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (f"{_day(0)}T07:10:00", iid))
    conn.commit()
    h = _win(conn, iid, "edit")
    assert "에 예약을 취소했다 — 내가 띄울 때까지 안 뜬다" in h and "새로 예약하기" in h
    tracker.add_session(conn, iid, "t1")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (f"{_day(0)}T07:20:00", iid))
    conn.commit()
    h = _win(conn, iid, "edit")
    assert re.search(r"1회차가 \d\d-\d\d \d\d:\d\d 에 떠서 예약은 쓰였다", h) and f'href="/issues/{iid}#launch" data-rs-next>' in h
    assert "1회차 보기" in h and "play_circle" in h


# ── 지금 띄우기와 사건 예약의 취소 ──────────────────────────────────────────

def test_now_window_is_the_head_line_launch_form(conn):
    iid = _reserved(conn, rounds=1)
    h = _win(conn, iid, "now", back="/")
    assert f"{_wd(_day(6))} 08:00 을 기다리지 않고 바로 띄운다." in h and f"{_wd(_day(6))} 08:00 그대로 — 그때 또 뜬다" in h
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
    code, frag = lc.get(f"/issues/{iid}/resv?do=book&back=/issues%3Fview%3Dmade&frag=1")
    assert code == 200 and frag.startswith('<div class="rsv-in"') and frag.split("data-rs-do")[1][:20] in page
    assert 'data-rs-x href="/issues?view=made"' in frag and "제목 &lt;i&gt;x" in frag and "<i>x" not in frag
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
    assert (code, json.loads(body)) == (200, {"ok": True, "said": f"예약했다 — {_day(7)[5:]} 08:00 에 띄운다", "field": ""}) and dropped == [1]
    row = tracker.get(conn, iid)
    assert (row["resv_at"], row["resv_cond"]) == (f"{_day(7)}T08:00", "재기 둘째")     # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)
    assert _post(lc, iid, act="book", at="pick", day=_day(9), was=_day(7), fmt="json")[0] == 200
    assert (tracker.get(conn, iid)["resv_at"], tracker.get(conn, iid)["resv_cond"]) == (f"{_day(9)}T08:00", "")
    # 그새 바뀐 예약 — 아무것도 안 바꾸고 지금 것을 말한다
    for act in ("book", "cancel"):
        code, body = _post(lc, iid, act=act, at=_day(1), was=_day(7), fmt="json")
        assert code == 409 and not json.loads(body)["ok"] and f"예약 {_day(9)[5:]}" in json.loads(body)["said"]
    assert tracker.get(conn, iid)["resv_at"] == f"{_day(9)}T08:00" and dropped == [1, 1]     # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)
    assert json.loads(_post(lc, iid, act="cancel", was=_day(9), fmt="json")[1]) == {"ok": True, "said": "예약을 취소했다 — 내가 띄울 때까지 안 뜬다", "field": ""}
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
    assert post(iid, act="book", at=_day(2), was=_day(1), back="/issues?view=made") == (200, "", "/issues?view=made")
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


def test_work_tab_carries_the_window_only_on_reserved_rows(conn, monkeypatch):
    import flow_view
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))   # `snap` 의 낡음 칸 None 은 목록 화면이 못 받는다
    dated, push, plain = _reserved(conn), _issue(conn, tags="wait:push"), _issue(conn)
    h = flow_view.render_page("T")
    hrefs = [html.unescape(a) for a in re.findall(r' data-resv href="([^"]+)"', h) if "/recheck" not in a]   # 판의 줄은 `data-pl` 이 앞선다
    for iid, dos in ((dated, ("edit", "now")), (push, ("cancel", "now")), (plain, ())):
        assert [a for a in hrefs if a.startswith(f"/issues/{iid}/")] == [f"/issues/{iid}/resv?do={do}&back=/issues" for do in dos]
    assert "wdResv" in h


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


def test_post_refusal_names_the_field(lc, conn, morning):      # noqa: F811
    """거절을 세울 칸(이슈 #20485 3-2) — 시각 꼴은 `time`, 조건 꼴은 `early`, 낡은 창은 빈 칸(거절 띠)."""
    iid = _issue(conn)
    code, body = _post(lc, iid, act="book", at=_day(2), time="25:00", was="", fmt="json")
    assert code == 400 and json.loads(body)["field"] == "time"
    code, body = _post(lc, iid, act="book", at=_day(2), time="18:30", early="#5 판", was="", fmt="json")
    assert code == 400 and json.loads(body)["field"] == "early"
    code, body = _post(lc, iid, act="book", at=_day(2), time="1830", was="", fmt="json")
    assert code == 200 and tracker.get(conn, iid)["resv_at"] == f"{_day(2)}T18:30"
    code, body = _post(lc, iid, act="book", at=_day(3), time="18:30", was="", fmt="json")
    assert code == 409 and json.loads(body)["field"] == ""


# ── 사람이 띄울 판의 자리(이슈 #20579, 결정 20579.1) ─────────────────────────

def test_manual_issue_is_my_turn_with_a_launch_button(conn):
    """안 돈 이슈, 막 끝난 회차, 진행으로 남은 이슈가 모두 내 차례에 까닭과 띄우기로 서고 멈춤이라고는 안 한다."""
    for iid in (_issue(conn, tags=tracker.NO_LAUNCH_TAG), _issue(conn, state="doing", tags=tracker.NO_LAUNCH_TAG + ",wait:decision"),
                _issue(conn, tags=tracker.NO_LAUNCH_TAG, rounds=1)):
        row = flow.one(conn, iid)
        assert (row["bucket"], row["status"], row["why"], row["lead"]) == ("me", "사람이 띄울 판", "사람이 띄울 판", "me"), iid
        assert row["action"]["kind"] in ("launch", "relaunch") and row["other"] == "" and row["turn"]["kind"] == "held"
    never = flow.one(conn, _issue(conn, tags=tracker.NO_LAUNCH_TAG))
    assert never["action"]["kind"] == "launch" and never["now"] != "stall"


def test_put_off_manual_issues_stay_waiting(conn):
    """등록만 해 둔 것, 이슈 조정자의 조각, 예약을 취소한 것, 선행이 남은 것은 대기다."""
    hold = f"{tracker.NO_LAUNCH_TAG},{tracker.DISPOSE_HOLD_TAG}"
    listed = _issue(conn, tags=hold)
    first, blocked = _issue(conn), _issue(conn, tags=tracker.NO_LAUNCH_TAG)
    tracker.add_dep(conn, blocked, first)
    canceled = _reserved(conn)
    assert resvact.cancel(conn, canceled, was=_day(6))[0] == 200
    for iid in (listed, blocked, canceled):
        assert flow.one(conn, iid)["bucket"] == "wait", iid
    assert flow.one(conn, blocked)["why"] == f"선행 #{first} 기다림"
    tracker.update(conn, first, state="done")                 # 선행이 풀리면 그때 내 차례다
    assert flow.one(conn, blocked)["bucket"] == "me"


def test_a_mark_after_a_later_round_is_not_the_cancel(conn):
    """취소한 뒤 사람이 띄웠고 그 세션이 다시 사람에게 넘겼으면, 지금 표식은 취소가 아니라 내 차례다."""
    iid = _reserved(conn)
    assert resvact.cancel(conn, iid, was=_day(6))[0] == 200
    assert not chain_state.manual_mine(conn, dict(tracker.get(conn, iid)))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (_day(-2) + "T09:00:00", iid))
    tracker.add_session(conn, iid, "tmux", bg_id="c0ffee01")
    assert chain_state.manual_mine(conn, dict(tracker.get(conn, iid)))
