"""보내기 전 글 화면 조각(`chatsched_view`, 이슈 #20289 판 2) — 「보내는 때」 메뉴(쉬는 세션·일하는 중·계정 한도, 「오늘 18:00」 시각
문턱), 흐름 끝 보내기 전 말풍선(상태별 뜻 줄·셋부터 접힘·고아 실패·`m-<mid>` 자리), 보낸 뒤 표지(`via == "sched"`), 「내 요청」 「보내기
전」 묶음(0건이면 없음), 대화 면 조각 뿌리 `data-lim`·말풍선 자리, 콘솔 보내기 라우트의 `hold_on_limit` 배선.
정본: specs/2026-12-11-20253-pan2-mockups/decisions.md 판단 1~20·35~41."""
import datetime as dt
import re

import chatsched
import chatsched_view as cv
import sessionchat
import talkview
import tracker
import ui

AM = dt.datetime(2026, 12, 11, 8, 20, 30)      # 쉬는 세션 상황 시각(decisions 0절 M6)
PM = dt.datetime(2026, 12, 11, 17, 0, 0)


def _rows(html):
    """보이는 메뉴 줄의 (when, 이름) — `hidden` 줄은 뺀다."""
    out = []
    for m in re.finditer(r'<button type="button" class="tk-lpi[^"]*" role="menuitem" data-when="(\w+)"([^>]*)>.*?<b>([^<]+)</b>', html):
        if " hidden" not in m[2]:
            out.append((m[1], m[3]))
    return out


# ── 프리셋·메뉴 ─────────────────────────────────────────────────────────────────────────────────────────────

def test_presets_read_the_clock_and_today18_only_before_17():
    am = cv.presets(AM)
    assert [(k, due, right, on) for k, _n, due, right, on in am] == [
        ("tom9", "2026-12-12T09:00", "12-12 09:00", True), ("today18", "2026-12-11T18:00", "12-11 18:00", True),
        ("hour", "2026-12-11T09:20", "12-11 09:20", True)]
    pm = {k: on for k, _n, _d, _r, on in cv.presets(PM)}
    assert pm == {"tom9": True, "today18": False, "hour": True}
    assert {k: on for k, _n, _d, _r, on in cv.presets(PM - dt.timedelta(minutes=1))}["today18"] is True


def test_compose_menu_idle_order():
    """판단 6·35 — 쉬는 세션: 지금 보내기 / 예약 발송(시각 고르기·내일 09:00·오늘 18:00·1시간 뒤) / 임시저장. 오른쪽 칸은 「MM-DD HH:MM」."""
    h = cv.menu_html("compose", now=AM, mode="idle")
    assert _rows(h) == [("now", "지금 보내기"), ("pick", "시각 고르기"), ("sched", "내일 09:00"), ("sched", "오늘 18:00"),
                        ("sched", "1시간 뒤"), ("kept", "임시저장")]
    assert '<span class="r">12-12 09:00</span>' in h and '<span class="r">12-11 09:20</span>' in h
    assert 'data-due="2026-12-12T09:00"' in h and 'data-due="room"' in h        # 「계정 여유가 생기면」 줄은 있되 숨는다
    assert '<p class="tk-lpband" data-in="lim" hidden>' in h
    assert 'role="menu" aria-label="보내는 때" data-kind="compose" data-mode="idle" hidden' in h
    # 시각 고르개 범위는 서버 상수에서(판단 8)
    assert f'data-min="{chatsched.DUE_MIN_SEC}" data-max="{chatsched.DUE_MAX_SEC}"' in h and 'type="datetime-local"' in h


def test_compose_menu_busy_order_stop_on_top_in_its_own_group():
    """판단 6 — 일하는 중: 「세션을 세우고」 멈추고 보내기(빨강) / 「세션이 일하는 중」 지금 끼워 넣기·끝난 뒤 보내기 / 예약 발송 / 임시저장.
    17시가 넘으면 「오늘 18:00」은 숨는다(판단 7)."""
    h = cv.menu_html("compose", now=PM, mode="busy")
    assert _rows(h) == [("stop", "멈추고 보내기"), ("now", "지금 끼워 넣기"), ("after", "끝난 뒤 보내기"), ("pick", "시각 고르기"),
                        ("sched", "내일 09:00"), ("sched", "1시간 뒤"), ("kept", "임시저장")]
    assert h.index("세션을 세우고") < h.index("멈추고 보내기") < h.index("세션이 일하는 중") < h.index("지금 끼워 넣기")
    assert re.search(r'class="tk-lpi tk-lpr risk" role="menuitem" data-when="stop"', h)


def test_limit_held_menu_shows_band_and_room_preset():
    """판단 37·빈칸 8 — 받는 세션이 계정 한도면 머리 아래 노랑 띠와 예약 묶음 끝 「계정 여유가 생기면」."""
    h = cv.menu_html("compose", now=AM, mode="idle", lim=True)
    assert f'<p class="tk-lpband" data-in="lim">{cv.LIMIT_BAND}</p>' in h
    assert ("sched", "계정 여유가 생기면") in _rows(h)
    assert _rows(h).index(("sched", "계정 여유가 생기면")) == _rows(h).index(("kept", "임시저장")) - 1


def test_pre_menu_ends_with_red_delete():
    h = cv.menu_html("pre", now=AM, cls=" tk-lpb")
    assert _rows(h) == [("now", "지금 보내기"), ("pick", "시각 고르기"), ("sched", "내일 09:00"), ("sched", "오늘 18:00"),
                        ("sched", "1시간 뒤"), ("kept", "임시저장"), ("delete", "지우기")]
    assert 'class="tk-lp tk-lpw tk-lpb"' in h and 'tk-lpr risk" role="menuitem" data-when="delete"' in h


def test_menu_icons_are_aria_hidden():
    """판단 40 — 메뉴 접근 이름에 아이콘 글자가 안 섞인다."""
    h = cv.menu_html("compose", now=AM, mode="busy", lim=True)
    assert h.count('class="msr"') == h.count('class="msr" aria-hidden="true"') > 0


def test_chevron_is_icon_only_and_starts_disabled():
    h = cv.chevron_html()
    assert 'aria-label="보내는 때"' in h and 'aria-disabled="true"' in h and 'aria-haspopup="menu"' in h
    assert f'data-empty="{cv.EMPTY}"' in h and "Ctrl+Shift+Enter" in h and ui.icon("expand_less") in h


# ── 보내기 전 말풍선 ────────────────────────────────────────────────────────────────────────────────────────

def _r(i, state, *, due="", reason="", created="2026-12-11T08:16:02", sid="s" * 36, text="부하테스트는 언제끝나?", fids=""):
    return {"id": i, "mid": f"m{i:04d}", "sid": sid, "text": text, "fids": fids, "state": state, "reason": reason, "due": due,
            "created": created, "updated": created, "via": ""}


def _lines(rows, lim=False):
    return cv.pre_lines(7, rows, keys=sessionchat._Keys(), now=AM, lim=lim, files={})


def test_pre_bubble_states_and_meta_lines():
    sched = _r(1, "sched", due="2026-12-12T09:00:00")
    kept = _r(2, "kept", created="2026-12-11T08:18:40")
    held = _r(3, "sched", due="2026-12-11T08:00:00", reason=chatsched.LIMIT)
    out = _lines([sched, kept])
    assert len(out) == 2
    a, b = out
    assert 'id="m-m0001"' in a and 'data-pre="1"' in a and 'data-k="m:m0001"' in a and 'class="ln mine pre"' in a
    assert "12-12 09:00 에 보낸다" in a and ui.icon("schedule_send") in a and "그때 계정 여유가 없으면" not in a
    assert 'data-pact="when"' in a and 'data-pact="edit"' in a and "고치기" in a and ui.icon("edit") in a
    assert "임시저장 · 08:18 씀" in b and ui.icon("draft") in b
    # 한도로 미룸·한도 중 예약의 덧말(판단 37)
    (h,) = _lines([held])
    assert chatsched.LIMIT_HELD in h and ui.icon("token") in h
    (s2,) = _lines([sched], lim=True)
    assert "12-12 09:00 에 보낸다 · 그때 계정 여유가 없으면 미룬다" in s2


def test_failed_orphan_bubble_offers_resend_only_with_a_sid():
    f1 = _r(4, "failed", due="2026-12-11T08:00:00", reason=chatsched.CLOSED)
    f2 = _r(5, "failed", due="2026-12-11T08:00:00", reason=chatsched.NO_SESSION, sid="")
    a, b = _lines([f1, f2])
    assert 'class="ln mine pre bad"' in a and ui.icon("warning") in a and "08:00 에 못 보냈다 — 이슈가 닫혔다" in a
    assert 'data-pact="resend"' in a and f'data-sid="{"s" * 36}"' in a and 'data-mid="m0004"' in a and 'data-pact="when"' not in a
    assert 'data-pact="resend"' not in b and 'data-pact="edit"' in b and 'id="m-m0005"' in b


def test_three_or_more_fold_into_one_line():
    rows = [_r(1, "sched", due="2026-12-12T09:00:00"), _r(2, "kept"), _r(3, "kept")]
    assert len(_lines(rows[:2])) == 2 and "tk-prefold" not in "".join(_lines(rows[:2]))
    out = _lines(rows)
    assert len(out) == 4 and 'class="ln tk-prefold"' in out[0] and 'data-k="pre:fold"' in out[0]
    assert "보내기 전 3" in out[0] and "예약 1 · 임시저장 2 — 가장 이른 것 12-12 09:00" in out[0]
    assert all('class="ln mine pre tk-pf"' in x for x in out[1:])
    assert cv.FOLD_MIN == 3


def test_empty_pre_draws_nothing():
    assert _lines([]) == []


def test_via_marker_only_for_scheduler_sent_rows():
    c = {"via": "sched", "due": "2026-12-12T09:00:00", "created": "2026-12-12T09:00:14"}
    h = cv.via_html(c)
    assert "09:00 예약 발송" in h and "실제로 보낸 때 2026-12-12 09:00:14" in h
    assert cv.via_html({**c, "created": "2026-12-13T00:10:00"}).count("12-12 09:00 예약 발송") == 1
    assert cv.via_html({**c, "via": ""}) == ""
    html = sessionchat._mine_html(7, {**c, "mid": "x1", "text": "글", "fids": "", "sid": "s"}, {"st": "drop"}, {}, key="m:x1")
    assert "09:00 예약 발송" in html


# ── 「내 요청」 ─────────────────────────────────────────────────────────────────────────────────────────────

def test_unsent_group_absent_with_no_rows_and_lists_rows():
    assert cv.unsent_html([], AM) == ""
    rows = [{**_r(1, "sched", due="2026-12-12T09:00:00"), "issue_id": 42, "title": "SKT NOVA"},
            {**_r(2, "kept"), "issue_id": 43, "title": "둘째", "text": "첫 줄\n둘째 줄"}]
    h = cv.unsent_html(rows, AM)
    assert '<section class="rq-pres" aria-label="보내기 전"><div class="rq-dh">보내기 전 2</div>' in h
    assert h.count('<button type="button" class="rq-pre"') == 2 and "12-12 09:00 예약 발송" in h and "#42 에 보낼 글" in h
    assert '<span class="rq-pl">첫 줄</span>' in h and cv.RECV_LINE in h
    assert f'href="{ui.base()}/issues/42/talk?edit=1"' in h and "대화에서 고치기" in h
    assert 'data-kind="pre"' in h and "tk-lpb" in h


def test_requests_page_draws_the_group_only_with_rows(monkeypatch):
    import myreq_view
    monkeypatch.setattr(myreq_view, "_views", lambda conn, now, text: ("", ""))
    page = myreq_view.render_page("tok", {})
    assert '<section class="rq-pres"' not in page and ui.TALKSCHED_JS not in page
    conn = tracker.connect()
    iid = tracker.create(conn, "보낼 글 있는 이슈", size="S")
    tracker.add_session_chat(conn, iid, "", "mm1", "socket", "아침에 볼 글", "", state="kept")
    conn.commit()
    conn.close()
    page = myreq_view.render_page("tok", {})
    assert '<section class="rq-pres"' in page and f"#{iid} 에 보낼 글" in page and ui.TALKSCHED_JS in page
    assert page.index("rq-pres") < page.index('data-rq-view="sent"')
    assert '<section class="rq-pres"' not in myreq_view.render_page("tok", {"q": ["아침"]})     # 찾기 중에는 안 그린다


# ── 대화 면 조각·페이지 ──────────────────────────────────────────────────────────────────────────────────────

def test_flow_fragment_draws_pre_at_the_end_and_carries_limit(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "예약 글", size="S")
    tracker.add_session_chat(conn, iid, "", "pm1", "socket", "내일 아침에 볼 것", "", state="sched", due="2026-12-12T09:00:00")
    conn.commit()
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert 'data-lim="0" data-pre="1"' in h and 'id="m-pm1"' in h and "12-12 09:00 에 보낸다" in h
    log = h[h.index('<div class="sc-log"'):]
    assert log.rstrip().endswith("</div></div>") and log.index('id="m-pm1"') > 0
    monkeypatch.setattr(talkview, "_limit_held", lambda conn, recv, now, memo: True)
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert 'data-lim="1"' in h and "그때 계정 여유가 없으면 미룬다" in h


def test_limit_held_is_false_without_a_receiving_session():
    assert talkview._limit_held(None, "", 0, {}) is False


def test_page_wires_menu_chevron_drawer_tile_and_placeholders(monkeypatch):
    import commits
    import sessionchat_data as sd
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "보내는 때", size="S")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sd.SID, bg_id=sd.BG)
    conn.commit()
    _c, page = talkview.render_page("tok", iid, agents={}, registry=None)
    assert 'data-d="when" data-lpo' in page
    # 펼침 칸은 보내기 옆 — 잠긴 폼(보낼 세션 없음)에는 없다
    assert 'class="btn icon tk-lpchev"' in talkview._form_html("tok", iid, "s", "")
    assert 'tk-lpchev' not in talkview._form_html("tok", iid, "", "none")
    assert f'data-ph-hold="{cv.PH_HOLD}" data-ph-lim="{cv.PH_LIMIT}"' in page
    assert 'class="tk-lp tk-lpw tk-lpb" role="menu"' in page and ui.TALKSCHED_JS in page and ui.TALKSCHED_CSS in page
    assert "<kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Enter</kbd> 보내는 때" in page


# ── 콘솔 배선 ───────────────────────────────────────────────────────────────────────────────────────────────

def test_console_send_route_holds_on_limit(monkeypatch):
    """판 1 넘김 — 화면이 한도 응답을 그리게 된 판 2 에서 콘솔 보내기 라우트가 `hold_on_limit=True` 로 부른다(판단 27)."""
    import console
    got = {}

    def fake_send(conn, iid, fields, files, **kw):
        got.update(kw)
        return 200, {"ok": True}
    monkeypatch.setattr(sessionchat, "send", fake_send)
    monkeypatch.setattr(console, "_agents_or_none", lambda: ([], ""))
    assert console.sessionchat_send(1, {}, []) == (200, {"ok": True})
    assert got.get("hold_on_limit") is True
