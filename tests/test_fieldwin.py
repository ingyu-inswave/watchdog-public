"""기술지원 창 묶기·상태 낱말·날짜가 지난 창(이슈 #20243 판 3 작업 15, 판단 32·33·34·36·37·50·51·53) — `fieldwin`.

자료는 시안 1절의 여섯 창을 줄인 꼴이다 — #2431(12-07, 고정)과 그 이어받은 세대 #2479(태그 기술지원, 제목에 날짜 없음), #2428(12-07, 고정,
마지막 글 12-08 11:17), #2319(12-04, 답 기다림), #2393(12-05, 끊김). 오늘은 12-11 이다."""
import datetime as dt
import pathlib
import re

import fieldwin
import tracker
from helpers import new_issue

TODAY = dt.date(2026, 12, 11)
NOW = dt.datetime(2026, 12, 11, 9, 0)


def _iss(iid, title, *, parent=None, state="doing", done=None, pinned=0, rank=None, tags="기술지원,repo:edge", notes=0):
    return {"id": iid, "title": title, "tags": tags, "state": state, "parent_id": parent, "done_at": done,
            "pinned": pinned, "pin_rank": rank, "notes": notes}


ISSUES = [
    _iss(2319, "[기술지원] 2026-12-04 고객사A", notes=4),
    _iss(2393, "[기술지원] 2026-12-05 고객사B", notes=2),
    _iss(2428, "[기술지원] 2026-12-07 고객사C", pinned=1, rank=1),
    _iss(2431, "[기술지원] 2026-12-07 고객사D", pinned=1, rank=2, state="done", done="2026-12-09T18:00:00", notes=3),
    _iss(2479, "고객사D 이어받기", parent=2431, notes=1),
]
FROWS = {2319: {"lead": "me", "asks": True}, 2393: {"lead": "bad", "asks": False},
         2428: {"lead": "", "asks": False}, 2479: {"lead": "work", "asks": False}}
CHATS = {2319: "2026-12-10T20:00:00", 2393: "2026-12-10T10:00:00", 2428: "2026-12-08T11:17:00",
         2431: "2026-12-08T09:00:00", 2479: "2026-12-10T16:30:00"}


def _wins(**kw):
    got = fieldwin.windows(kw.pop("issues", ISSUES), kw.pop("frows", FROWS), kw.pop("chats", CHATS), kw.pop("wrapped", set()),
                           today=TODAY, now=NOW, **kw)
    return {w["root"]: w for w in got}


def test_generations_fold_into_one_window_with_the_root_date():
    w = _wins()[2431]
    assert (w["gen"], w["now"], w["date"], w["site"], w["repo"]) == (2, 2479, "2026-12-07", "고객사D", "edge")
    assert w["last"] == "2026-12-10T16:30:00" and w["notes"] == 4      # 세대 전체 — 마지막 글과 `[현장]` 기록 수
    assert w["pinned"] and w["closed_at"] is None                      # 지금 세대가 열려 있으면 창은 열렸다
    assert (w["word"], w["tone"]) == ("작업 중", "ok")                  # 지금 세대(#2479)의 낱말
    assert sorted(_wins()) == [2319, 2393, 2428, 2431]


def test_child_without_the_field_tag_is_not_a_generation():
    issues = ISSUES + [_iss(2500, "딸린 작업", parent=2479, tags="repo:edge")]
    assert 2500 not in _wins(issues=issues) and _wins(issues=issues)[2431]["gen"] == 2


def test_now_is_the_newest_generation_when_all_are_closed():
    issues = [_iss(2431, "[기술지원] 2026-12-07 고객사D", state="done", done="2026-12-09T18:00:00"),
              _iss(2479, "고객사D 이어받기", parent=2431, state="done", done="2026-12-10T12:00:00")]
    w = _wins(issues=issues, frows={})[2431]
    assert (w["now"], w["closed_at"]) == (2479, "2026-12-10T12:00:00")
    assert (w["word"], w["tone"], w["icon"]) == ("닫힘 12-10", "muted", "check_circle")
    assert not fieldwin.stale(w, TODAY) and not w["stale"]             # 닫힌 창은 지난 창이 아니다


def test_closed_window_without_a_closed_date_is_still_closed():
    """세대가 다 닫혔는데 닫힌 때(`done_at`)가 비어도 닫힌 창이다(리뷰 Minor 2) — 열린 지난 창·미리 고르기가 아니고, 낱말은 날짜 없는 「닫힘」."""
    issues = [_iss(2431, "[기술지원] 2026-12-07 고객사D", state="done", done=""),
              _iss(2479, "고객사D 이어받기", parent=2431, state="done", done=None)]
    w = _wins(issues=issues, frows={})[2431]
    assert w["closed_at"] == "" and not w["stale"] and not w["pick"]
    assert (w["word"], w["tone"], w["icon"]) == ("닫힘", "muted", "check_circle")
    assert fieldwin.order([w]) == [w] and not fieldwin.hot(w)


def test_flow_row_of_an_earlier_open_generation_speaks_for_the_window():
    """열린 세대마다 흐름 행이 있다(`tracker.collapse_chains`) — 창은 그 가운데 가장 급한 행의 말을 하고, 같으면 늦은 세대다(이슈 #20653). 메뉴 수(`menucount.issue_count`)가 같은 행을 센다(리뷰 Minor 1)."""
    issues = [_iss(2431, "[기술지원] 2026-12-07 고객사D"), _iss(2479, "고객사D 이어받기", parent=2431)]
    w = _wins(issues=issues, frows={2431: {"lead": "me", "asks": True, "repo": "edge"}})[2431]
    assert (w["now"], w["word"], w["scope"]) == (2479, "답 기다림", "edge") and fieldwin.hot(w)
    w = _wins(issues=issues, frows={2431: {"lead": "me", "asks": True}, 2479: {"lead": "work", "asks": False}})[2431]
    assert w["word"] == "답 기다림" and fieldwin.hot(w)                # 앞 세대가 묻는 것이 지금 세대의 일에 가리지 않는다
    w = _wins(issues=issues, frows={2431: {"lead": "", "repo": "a"}, 2479: {"lead": "", "repo": "b"}})[2431]
    assert (w["word"], w["scope"]) == ("쉬는 중", "b")


def test_window_without_a_date_has_an_empty_date_and_is_never_stale():
    w = _wins(issues=[_iss(10, "현장 메모 창")], frows={})[10]
    assert (w["date"], w["site"]) == ("", "현장 메모 창")
    assert not fieldwin.stale(w, TODAY)


def test_stale_is_a_date_before_today_on_an_open_window():
    w = _wins()[2431]
    assert fieldwin.stale(w, TODAY) and w["stale"]
    assert not fieldwin.stale(w, dt.date(2026, 12, 7))                  # 자정 경계 — 같은 날은 지난 창이 아니다
    assert fieldwin.stale(w, dt.date(2026, 12, 8))


def test_preselect_needs_stale_and_no_human_line_for_24_hours():
    wins = _wins()
    assert fieldwin.preselect(wins[2428], NOW) and wins[2428]["pick"]  # 12-08 11:17 — 24시간 넘었다
    assert not fieldwin.preselect(wins[2431], NOW)                      # 12-10 16:30 글이 있다
    assert not wins[2319]["pick"] and not wins[2393]["pick"]
    lone = _wins(issues=[_iss(11, "[기술지원] 2026-12-01 새 고객")], frows={}, chats={})[11]
    assert lone["last"] is None and fieldwin.preselect(lone, NOW)      # 사람 글이 없으면 미리 고른다
    assert not fieldwin.preselect(lone, dt.datetime(2026, 12, 1, 23, 0))   # 지난 창이 아니면 안 고른다


def test_word_six_kinds_in_order():
    W = fieldwin.word
    assert W({"lead": "bad", "asks": True}, None, known=False) == ("상태 모름", "muted", "info")
    assert W({"lead": "bad", "asks": True}, None, known=True) == ("끊김", "danger", "warning")
    assert W({"lead": "me", "asks": True}, None, known=True) == ("답 기다림", "warn", "priority_high")
    assert W({"lead": "work", "asks": False}, None, known=True) == ("작업 중", "ok", "")
    assert W({"lead": "quiet", "asks": False}, None, known=True) == ("작업 중", "ok", "")
    assert W({"lead": "", "asks": False}, None, known=True) == ("쉬는 중", "muted", "pause_circle")
    assert W(None, None, known=True) == ("쉬는 중", "muted", "pause_circle")         # 세션도 흐름 행도 없다
    assert W({"lead": "bad", "asks": True}, "2026-12-09T18:00:00", known=True) == ("닫힘 12-09", "muted", "check_circle")


def test_pending_flow_row_is_unknown():
    w = _wins(frows={**FROWS, 2319: {"lead": "", "asks": False, "pending": True}})[2319]
    assert (w["word"], w["icon"]) == ("상태 모름", "info")


def test_wrapped_is_any_generation():
    assert not _wins()[2431]["wrapped"]
    assert _wins(wrapped={2479})[2431]["wrapped"]


def test_is_wrapped_reads_the_body_section_or_the_wrapup_log():
    assert fieldwin.is_wrapped("앞\n<!-- 현장후속:시작 -->\n목록\n<!-- 현장후속:끝 -->", [])
    assert fieldwin.is_wrapped("", ["[현장] 도착", "[현장 마무리] → #2500"])
    assert not fieldwin.is_wrapped("본문", ["[현장] 도착", "마무리 했나?"])
    assert not fieldwin.is_wrapped(None, ())


def test_start_mark_is_the_same_as_field_wrapup():
    """`bin/field-wrapup` 은 실행 파일이라 import 하지 않는다 — 같은 글을 상수로 두고 여기서 맞춘다."""
    src = (pathlib.Path(fieldwin.__file__).parent / "bin" / "field-wrapup").read_text(encoding="utf-8")
    m = re.search(r'^START, END = "([^"]*)", "([^"]*)"$', src, re.M)
    assert m and m.group(1) == fieldwin.WRAP_START


def test_order_puts_asks_and_cuts_first_then_pins_then_recent_and_five_closed():
    closed = [_iss(3000 + n, f"[기술지원] 2026-11-2{n} 닫힌 {n}", state="done", done=f"2026-11-2{n}T10:00:00") for n in range(6)]
    got = fieldwin.order(fieldwin.windows(ISSUES + closed, FROWS, CHATS, set(), today=TODAY, now=NOW))
    roots = [w["root"] for w in got]
    assert roots[:2] == [2319, 2393]                                    # 답 기다림(12-10 20:00)·끊김(12-10 10:00) — 마지막 글 최근 순
    assert roots[2:4] == [2428, 2431]                                   # 고정 차례(pin_rank)
    assert roots[4:] == [3005, 3004, 3003, 3002, 3001]                  # 닫힘은 늦게 닫힌 다섯
    plain = [_iss(40, "[기술지원] 2026-12-09 가"), _iss(41, "[기술지원] 2026-12-09 나"), _iss(42, "[기술지원] 2026-12-09 다")]
    got = fieldwin.order(fieldwin.windows(plain, {}, {40: "2026-12-09T10:00:00", 42: "2026-12-10T10:00:00"}, set(),
                                          today=TODAY, now=NOW))
    assert [w["root"] for w in got] == [42, 40, 41]                     # 글 없는 창은 끝


def test_collect_reads_the_tracker(conn):
    root = new_issue(conn, "[기술지원] 2026-12-07 고객사D", tags="기술지원,repo:edge")
    kid = new_issue(conn, "고객사D 이어받기", tags="기술지원,repo:edge", parent_id=root)
    other = new_issue(conn, "다른 일", tags="repo:edge")
    tracker.add_log(conn, root, "[현장] 도착")
    tracker.add_log(conn, kid, "[현장] 패치 적용")
    tracker.add_log(conn, kid, "[현장 메모] 담당자 연락처")
    tracker.add_log(conn, kid, "[현장 마무리] → #9")
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,updated) VALUES(?,?,?,?,?,?,?)",
                 (kid, "s", "m1", "send", "글", "2026-12-10T16:30:00", "2026-12-10T16:30:00"))
    conn.commit()
    (w,) = fieldwin.collect(conn, {}, now=NOW)
    assert (w["root"], w["now"], w["gen"], w["notes"], w["wrapped"]) == (root, kid, 2, 2, True)
    assert (w["last"], w["date"], w["stale"], w["pick"]) == ("2026-12-10T16:30:00", "2026-12-07", True, False)
    assert other not in {w["root"] for w in fieldwin.collect(conn, {}, now=NOW)}


def test_collect_keeps_open_windows_and_five_latest_closed(conn):
    ids = [new_issue(conn, f"[기술지원] 2026-11-2{n} 닫힌 {n}", tags="기술지원") for n in range(7)]
    for n, iid in enumerate(ids):
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (f"2026-11-2{n}T10:00:00", iid))
    live = new_issue(conn, "[기술지원] 2026-12-10 열린", tags="기술지원")
    conn.commit()
    got = fieldwin.collect(conn, {}, now=NOW)
    assert sorted(w["root"] for w in got) == sorted([live] + ids[2:])


def test_menu_has_done_and_pin_comes_back_to_the_list():
    """동작 판(판단 35) — 대화·이슈 정보·고정·완료. 고정은 `back=field` 로 `/field` 에 돌아온다(리뷰 M5), 완료는 스크립트 단추다(리뷰 M4)."""
    import flow
    w = dict(_wins()[2428], repo_name="EdgeSquare")
    html = fieldwin.row_html(w, "t", TODAY)
    menu = html[html.index("data-fw-menu"):]
    assert [m for m in re.findall(r'class="fw-mi"[^>]*>(?:<span[^>]*>[^<]*</span>)?<span>([^<]+)</span>', menu)] == \
        ["대화", "이슈 정보·기록", "고정 풀기", "완료"]
    assert f'name="back" value="{fieldwin.PIN_BACK}"' in menu and 'data-fw-done' in menu
    assert fieldwin.PIN_BACK == flow.FIELD_BACK and flow.back_loc({"back": [fieldwin.PIN_BACK]}) == "/field"
