"""만든 순 보기 쪽·조각(이슈 #2344 판 2, 판단 9~17·32·33·36·38, r1 점검 문항 3·6·13·14·30) — `made_view`.

- 도구줄: 나눔 단추 셋(차례별 · 만든 순 · 상태별, 만든 순이 가운데), ⋯ 에 차례 뒤집기, 「행 읽는 법」 없음.
- 거르기 줄: 상태 칩 여덟(수 포함)과 같은 수의 고르기 칸, 「리포트 있음」(`report=1`), 「날짜로 가기」(`from=`).
- 몸통: 만든 날 머리(거른 결과 전체의 그날 수), 행(판 1 화면 거르기 재료 `data-ids`·`data-title`, 판 3 이 붙을 `data-id`),
  「다음 100건 보기 — 남은 n건」, 0건 줄. 조각 `/issues/made/rows` 는 offset 0 이면 몸통째, 그 뒤는 덧붙일 덩이.
"""
import html
import json
import re
import sqlite3
import urllib.parse

import pytest

from helpers import LiveConsole, index_docs, new_issue

import chain_state
import flow
import flow_view as fv
import made_view as mv
import mineweekact
import pan_ledger
import tracker
from test_flow_turn import _day, _ledger

TODAY = "2026-12-04"


def _seed(conn, specs):
    """specs: [(제목, 만든 날, 상태, 리포트 수)] → 번호 목록."""
    ids = []
    for title, day, state, reps in specs:
        iid = new_issue(conn, title)
        conn.execute("UPDATE issue SET created=?, state=? WHERE id=?", (day + "T09:00:00", state, iid))
        if state == "done":
            conn.execute("UPDATE issue SET done_at=? WHERE id=?", (day + "T10:30:00", iid))
        for k in range(reps):
            conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?,?,?)", (iid, f"r{k}", day))
        ids.append(iid)
    conn.commit()
    return ids


@pytest.fixture
def seeded():
    conn = tracker.connect()
    ids = _seed(conn, [("대화 면 고치기", "2026-12-03", "done", 1), ("머지 큐 손보기", "2026-12-03", "open", 0),
                       ("대화 기록 <정리>", "2026-12-04", "doing", 0)])
    conn.close()
    return ids


def _page(**qs):
    return mv.render_page({k: [v] for k, v in {"view": "made", **qs}.items()}, today=TODAY)


def _rows(h):
    return re.findall(r'<a class="mv-row"[^>]*>', h)


# ── 도구줄 ───────────────────────────────────────────────────────────────────

def test_made_is_a_title_tab_not_a_chip_in_the_toolbar():
    """「만든 순」은 제목 줄 탭이다(이슈 #20619) — 도구줄에는 보기를 고르는 칸이 없고, 탭이 거르기 글을 싣고 켜진다."""
    h = fv.toolbar("made", q="대화")
    assert "wf-seg" not in h and "view=made" not in h.split("<script", 1)[0].replace('data-view="made"', "") and 'data-view="made"' in h
    tabs = fv.tabs_html({}, fv.MADE_TAB, q="대화")
    made = re.search(r'<a role="tab" aria-selected="true" href="([^"]+)"([^>]*)>만든 순</a>', tabs)
    assert made.group(1) == "/issues?view=made&amp;q=%EB%8C%80%ED%99%94"
    assert " data-view-tab" in made.group(2) and " data-keepq" in made.group(2)
    assert tabs.count('aria-selected="true"') == 1


def _menu(h):
    """⋯ 판 — 거르기 칸 뒤, 「새 이슈」 앞에 선다(이슈 #20619)."""
    a = h.index('class="rowmenu wf-tools"')
    return h[a:h.index("ni-new", a)]


def test_menu_has_order_flip_and_no_legend(seeded):
    h = _page(q="대화")
    menu = _menu(h)
    first = re.search(r'<a class="mi" href="([^"]+)" data-keepq>([^<]+)</a>', menu)
    assert first.group(2) == "만든 순을 오래된 번호부터"
    assert html.unescape(first.group(1)) == "/issues?view=made&order=asc&q=%EB%8C%80%ED%99%94"
    assert "행 읽는 법" not in menu and "사슬 보기" in menu
    flip = _page(order="asc")
    assert "만든 순을 최신 번호부터" in flip and "오래된 번호부터 · 만든 날로 묶음" in flip


# ── 거르기 줄 ─────────────────────────────────────────────────────────────────

def test_state_chips_with_counts_and_select(seeded):
    h = _page(state="done")
    chips = re.findall(r'<a class="chip( on)?"(?: aria-current="true")? href="([^"]+)" data-keepq[^>]*>(?:<span class="msr" aria-hidden="true">check</span>)?([^<]+) <span class="mv-n">([\d,]+)</span>', h)
    assert [(c[2], c[3]) for c in chips[:8]] == [("전체", "3"), ("진행", "1"), ("예약", "0"), ("대기", "1"),
                                                ("보류", "0"), ("닫힘 · 일 아직", "0"), ("끝남", "1"), ("보관", "0")]
    assert [bool(c[0]) for c in chips[:8]] == [False, False, False, False, False, False, True, False]
    assert html.unescape(chips[7][1]) == "/issues?view=made&archived=1"
    assert chips[8][2] == "리포트 있음" and chips[8][3] == "1"
    assert html.unescape(chips[8][1]) == "/issues?view=made&state=done&report=1"
    opts = re.findall(r'<option value="[^"]+" data-keepq( selected)?>([^<]+)</option>', h)
    assert [o[1] for o in opts] == ["전체 3", "진행 1", "예약 0", "대기 1", "보류 0", "닫힘 · 일 아직 0", "끝남 1", "보관 0"]
    assert [bool(o[0]) for o in opts] == [False, False, False, False, False, False, True, False]
    assert "select data-mv-state" in h


def test_date_go_and_from_head_line(seeded):
    h = _page()
    form = re.search(r'<form class="mv-date"[^>]*>.*?</form>', h).group(0)
    assert 'action="/issues"' in form and 'name="view" value="made"' in form and 'type="date" name="from"' in form
    assert "날짜로 가기" in form and '>event<' in form and f'max="{TODAY}"' in form
    assert "이전 · " not in h
    h = _page(**{"from": "2026-12-03"})
    head = re.search(r'<p class="mv-head" data-app-name-room>(.*?)</p>', h).group(1)
    assert head.startswith("12-03 이전 · <a href=\"/issues?view=made\" data-keepq>최신으로</a> · 2건 · 최신 번호부터")
    assert "12-03 이전부터" in h
    assert "대화 기록" not in h                                    # 12-04 행은 빠진다


# ── 몸통 ─────────────────────────────────────────────────────────────────────

def test_rows_day_headers_and_shapes(seeded):
    a, b, c = seeded
    h = _page()
    assert re.findall(r'data-mv-day="([^"]+)">([^<]+) <span class="mv-dn">([^<]+)</span>', h) == [
        ("2026-12-04", "12-04 금 · 오늘", "1건"), ("2026-12-03", "12-03 목", "2건")]
    rows = _rows(h)
    assert [re.search(r'data-id="(\d+)"', r).group(1) for r in rows] == [str(c), str(b), str(a)]
    first = rows[0]
    assert f'href="/issues/{c}"' in first and f'data-key="issue-{c}"' in first and f'data-ids="{c}"' in first
    assert 'data-title="대화 기록 &lt;정리&gt;"' in first and f'title="#{c} 대화 기록 &lt;정리&gt;"' in first
    assert "data-nav-item" in first
    done = h[h.index(f'data-id="{a}"'):]
    done = done[:done.index("</a>")]
    assert '<span class="mv-ic mv-ok"><span class="msr" aria-hidden="true">check_circle</span></span>' in done
    assert '<span class="mv-st mv-ok">끝남</span>' in done and '<span class="mv-rp">1</span>' in done
    assert '<span class="mv-dt">12-03 10:30</span>' in done
    assert '<span class="mv-t2"><b class="mv-ok">끝남</b> · 12-03 10:30 · 리포트 1</span>' in done
    run = h[h.index(f'data-id="{c}"'):]
    assert 'progress_activity' in run[:run.index("</a>")] and 'mv-acc' in run[:run.index("</a>")]
    assert ' spin"' not in run[:run.index("</a>")], "「진행」은 이슈 상태 칸이라 돌지 않는다(이슈 #20252)"
    assert '<span class="mv-dt">끝난 때</span>' in h                       # 열 머리
    assert '<div class="mv" data-pane="made" data-mv-src="/issues/made/rows"' in h        # 거르지 않으면 data-q 없음
    assert "window._mvl" in h and "window._wfind" in h                  # 두 스크립트가 실린다


def test_tail_words():
    r = {"id": 5, "title": "t", "st": "done", "state": "done", "done_at": "2026-12-04T09:04:00", "end_kind": "인계",
         "reports": 2, "parent_id": 3, "created": "2026-12-04T08:00:00"}
    assert mv.tail(r, TODAY) == '<b class="mv-ok">끝남</b> · 09:04 인계 · 리포트 2 · 앞 #3'
    assert mv.tail({**r, "end_kind": "완료", "reports": 0, "parent_id": None}, TODAY) == '<b class="mv-ok">끝남</b> · 09:04'
    assert mv.tail({**r, "done_at": "2025-11-02T09:04:00", "end_kind": ""}, TODAY).startswith(
        '<b class="mv-ok">끝남</b> · 25-11-02 · ')
    assert mv.tail({"st": "doing", "started_at": "2026-12-04T09:28:00"}, TODAY) == '<b class="mv-acc">진행</b> · 09:28 시작'
    assert mv.tail({"st": "arch", "archived_until": "2026-12-20"}, TODAY) == '<b class="mv-mut">보관</b> · 12-20(일) 대기로'
    assert mv.day_label("2025-12-31", TODAY) == "2025-12-31 수"


def test_state_icons_are_the_decided_ones():
    assert {k: v[1] for k, v in mv.STATE.items()} == {"doing": "progress_activity", "resv": "event", "open": "schedule",
                                                      "hold": "pause_circle", "pend": "schedule", "done": "check_circle",
                                                      "arch": "inventory_2"}
    assert {k: v[2] for k, v in mv.STATE.items()} == {"doing": "mv-acc", "resv": "mv-acc", "open": "mv-mut", "hold": "mv-mut", "pend": "mv-mut",
                                                      "done": "mv-ok", "arch": "mv-mut"}


def test_next_100_line_and_chunk(monkeypatch):
    monkeypatch.setattr(mv, "PAGE", 2)
    conn = tracker.connect()
    ids = _seed(conn, [(f"일 {i}", "2026-12-0" + str(1 + i // 3), "open", 0) for i in range(5)])
    conn.close()
    h = _page()
    assert len(_rows(h)) == 2
    more = re.search(r'<a class="mv-more" href="([^"]+)" data-mv-more="(\d+)">(.*?)</a>', h)
    assert html.unescape(more.group(1)) == "/issues?view=made&offset=2" and more.group(2) == "2"
    assert "다음 2건 보기 — 남은 3건" in more.group(3)
    s, chunk = mv.render_rows({"offset": ["2"]}, today=TODAY)
    assert s == 200 and chunk.startswith("<div data-mv-chunk>") and 'data-pane' not in chunk
    assert [int(x) for x in re.findall(r'class="mv-row"[^>]*data-id="(\d+)"', chunk)] == [ids[2], ids[1]]
    # 덩이의 첫 날 머리는 그대로 싣는다(화면이 앞 덩이의 마지막 날과 같으면 버린다)
    assert chunk.index("data-mv-day") < chunk.index("mv-row")
    assert "다음 1건 보기 — 남은 1건" in chunk and 'data-mv-more="4"' in chunk
    s, last = mv.render_rows({"offset": ["4"]}, today=TODAY)
    assert 'class="mv-more"' not in last and len(_rows(last)) == 1


def test_empty_lines(seeded):
    # 본문 색인이 있어야 길잡이 상자가 비어 선다 — 색인을 못 읽으면 `data-bodyoff` 한 줄이 선다(이슈 #20525)
    index_docs([dict(kind="issue", key="i:999", body="다른 글", label="x", href="/issues/999")])
    h = _page(q="회의실 예약")
    assert 'class="mv-tbl"' not in h and 'class="mv-row"' not in h
    # 0건 줄은 공용 `ui.filter_zero`(이슈 #20007 판 3) — 「통합 검색에서 「q」 찾기」 단추가 「통합 검색에서 더 찾기」 일을 한다
    assert '<p data-wd-fzt>「회의실 예약」에 맞는 이슈가 없다</p>' in h and "<span data-gt>" not in h
    assert 'data-sw-q="회의실 예약"' in h and "통합 검색에서 「회의실 예약」 찾기" in h
    assert 'data-q="회의실 예약" data-wd-total="0"' in h
    assert '<div class="wf-guides" data-guides hidden></div>' in h          # 줄이 없으면 빈 길잡이 상자를 안 세운다
    h = _page(state="hold")
    assert "이 필터에 맞는 이슈가 없다" in h and 'class="mv-tbl"' not in h
    assert '<div class="wf-guides" data-guides hidden>' in h


def test_params_parse_and_query_roundtrip():
    p = mv.params({"q": [" 대화 면 "], "state": ["done"], "report": ["1"], "from": ["2026-11-20"], "order": ["asc"],
                   "offset": ["100"], "sel": ["12"]})
    assert p == {"q": "대화 면", "st": "done", "report": True, "from": "2026-11-20", "order": "asc", "offset": 100,
                 "sel": "12", "asked": False}
    assert mv.query(p) == "view=made&state=done&report=1&from=2026-11-20&order=asc&offset=100&q=%EB%8C%80%ED%99%94%20%EB%A9%B4"
    assert mv.params({"archived": ["1"], "state": ["done"]})["st"] == "arch"
    bad = mv.params({"state": ["x"], "from": ["11-20"], "order": ["up"], "offset": ["-1"], "sel": ["a"]})
    assert bad == {"q": "", "st": "", "report": False, "from": "", "order": "desc", "offset": 0, "sel": "", "asked": False}
    # 「²」·「٣」 은 isdigit 이 받아 int() 가 터지거나 엉뚱한 수가 된다 — ASCII 숫자만 받는다(리뷰 Minor)
    for odd in ("²", "١٢", "1²"):
        assert mv.params({"offset": [odd], "sel": [odd]})["offset"] == 0
        assert mv.params({"offset": [odd], "sel": [odd]})["sel"] == ""
    s, _ = mv.render_rows({"offset": ["²"]}, today=TODAY)
    assert s == 200


def test_pane_root_is_not_a_row_list():
    """몸통 뿌리에 `data-rows` 가 서면 셸 j/k(web/keys.js `ROWSEL` 의 `[data-rows] > *`)가 뿌리의 자식(거르기 줄·머리 줄·표·
    다음 100건)을 행으로 잡아 표 하나가 모든 행을 삼킨다 — 판이 닫힌 채 j 가 첫 행에 갇혔다(리뷰 1). 조각 주소는 `data-mv-src`.
    행은 셸 행 계약(`[data-nav-item]`)으로 걷힌다."""
    root = mv.pane(mv.params({}), {"rows": [], "days": {}, "chips": {"all": 0, "report": 0, **{k: 0 for k in tracker.MADE_STATES}},
                                    "total": 0, "remaining": 0}, TODAY)
    head = root[:root.index(">")]
    assert "data-rows" not in head and 'data-mv-src="/issues/made/rows"' in head
    r = {"id": 7, "title": "t", "st": "open", "state": "open", "created": "2026-12-04T08:00:00", "reports": 0}
    assert "data-nav-item" in mv.row_html(r, TODAY)


# ── 주소 ─────────────────────────────────────────────────────────────────────

def test_routes(seeded):
    a, b, c = seeded
    with LiveConsole() as con:
        s, body = con.get("/issues?view=made")
        assert s == 200 and 'data-pane="made"' in body and 'data-pane="list"' not in body
        s, body = con.get("/issues?view=made&state=done&q=" + urllib.parse.quote("대화"))
        assert s == 200 and len(_rows(body)) == 1 and f'data-id="{a}"' in body
        s, body = con.get("/issues/made/rows?view=made&q=" + urllib.parse.quote("머지"))
        assert s == 200 and body.startswith('<div class="mv" data-pane="made" data-q="머지"') and len(_rows(body)) == 1
        s, body = con.get("/issues/made/rows?offset=1")
        assert s == 200 and body.startswith("<div data-mv-chunk>") and len(_rows(body)) == 2
        # 번호 주소 꼴: 쪽은 그 대상으로 가고, 조각은 가지 않는다
        assert con.get_raw(f"/issues?view=made&q=%23{a}")[:2] == (302, f"/issues/{a}")
        s, loc, body = con.get_raw(f"/issues/made/rows?q=%23{a}")
        assert (s, loc) == (200, "") and body.startswith('<div class="mv" data-pane="made"')
        # 맨 `/issues`·`?q=` 는 그대로 차례별, 없앤 상태별의 옛 주소는 새 자리(이슈 #20619)
        s, body = con.get("/issues?q=" + urllib.parse.quote("대화"))
        assert 'data-pane="list"' in body and 'data-pane="made"' not in body
        assert con.get_raw("/issues?state=hold&q=x")[:2] == (302, "/issues?view=made&state=hold&q=x")


def test_rows_upto_gives_the_whole_loaded_range(monkeypatch):
    """행 하나를 바꾼 뒤의 다시 받기(이슈 #20619) — 「다음 100건」으로 편 끝까지 몸통 뿌리 하나로 온다. 다음 줄은 그 끝부터 잇고 쪽 주소에는 안 남는다."""
    monkeypatch.setattr(mv, "PAGE", 2)
    conn = tracker.connect()
    ids = _seed(conn, [(f"이슈 {k}", "2026-12-04", "open", 0) for k in range(7)])[::-1]
    conn.close()

    def got(**qs):
        code, h = mv.render_rows({k: [str(v)] for k, v in qs.items()}, today=TODAY)
        assert code == 200 and h.startswith('<div class="mv" data-pane="made"')
        more = re.search(r'href="([^"]*)" data-mv-more="(\d+)"', h)
        return [int(re.search(r'data-id="(\d+)"', r).group(1)) for r in _rows(h)], more and (html.unescape(more.group(1)), more.group(2))
    assert got() == (ids[:2], ("/issues?view=made&offset=2", "2"))
    assert got(upto=4) == (ids[:4], ("/issues?view=made&offset=4", "4"))
    assert got(offset=2, upto=6) == (ids[2:6], ("/issues?view=made&offset=6", "6"))       # 스크립트 없이 연 다음 쪽에서 시작한 목록
    assert got(upto=7) == (ids, None)


def test_madelist_js_states_and_hooks():
    """받는 중·못 받음(판단 33)·덧붙임(문항 13·14)의 글과 자리 — 스크립트 글 그물. 행동은 사본 콘솔에서 진짜 브라우저로 쟀다."""
    import ui
    js = ui.MADELIST_JS
    assert "window._mvRefresh = refresh" in js and "window._mvAgain = again" in js and "'data-mv-chunk'" in js
    assert "ic('hourglass_top')" in js and "받는 중" in js
    assert "ic('warning')" in js and " 에 받은 목록을 그대로 둔다" in js and "다시 받기" in js and "data-at" in js
    assert "first.getAttribute('data-mv-day') === last" in js                # 같은 날 머리를 다시 세우지 않는다
    assert "window._wfindApply" in js and "showPicker" in js


# ── 처리된 순(`order=done`, #2348 판단 79) ────────────────────────────────────────────────────────────────────────

@pytest.fixture
def processed(seeded):
    """seeded(a 12-03 끝남 리포트 1, b 12-03 대기, c 12-04 진행) 위에 처리 사건 — a: 12-03 10:30 닫힘. c: 12-04 09:05 리포트, 12-04
    11:20 머지. b 는 12-02 리포트(열린 채). 그 밖에 12-04 지운 이슈의 닫힘 하나(날 머리 수에만 든다)."""
    a, b, c = seeded
    conn = tracker.connect()
    ev = [("close", a, "2026-12-03T10:30:00"), ("report", c, "2026-12-04T09:05:00"), ("report", b, "2026-12-02T16:00:00"),
          ("close", 9999, "2026-12-04T08:00:00")]
    for k, iid, at in ev:
        conn.execute("INSERT INTO session_event(at, kind, issue_id) VALUES (?,?,?)", (at, k, iid))
    conn.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES (?,?,?,?,?)",
                 (c, "feat-c", "merged", "2026-12-04T10:00:00", "2026-12-04T11:20:00"))
    conn.commit()
    conn.close()
    return seeded


def test_done_order_rows_day_heads_and_tails(processed):
    a, b, c = processed
    h = _page(order="done")
    # 날 머리는 마지막 처리 날, 꼬리는 그날 전체 사건 수(closed_daily 정의 — 지운 이슈의 닫힘도 센다)
    assert re.findall(r'data-mv-day="([^"]+)">([^<]+) <span class="mv-dn">([^<]+)</span>', h) == [
        ("2026-12-04", "12-04 금 · 오늘", "닫힘 1 · 리포트 1 · 머지 1"), ("2026-12-03", "12-03 목", "닫힘 1 · 리포트 0 · 머지 0"),
        ("2026-12-02", "12-02 수", "닫힘 0 · 리포트 1 · 머지 0")]
    assert [re.search(r'data-id="(\d+)"', r).group(1) for r in _rows(h)] == [str(c), str(a), str(b)]
    run = h[h.index(f'data-id="{c}"'):]
    run = run[:run.index("</a>")]
    assert '<span class="mv-dt">머지 11:20</span>' in run and 'data-day="2026-12-04"' in run
    assert '<span class="mv-t2"><b class="mv-acc">진행</b> · 머지 11:20</span>' in run
    done = h[h.index(f'data-id="{a}"'):]
    done = done[:done.index("</a>")]
    assert '<span class="mv-t2"><b class="mv-ok">끝남</b> · 닫힘 10:30 · 리포트 1</span>' in done
    assert '<span class="mv-dt">닫힘 10:30</span>' in done
    assert '<span class="mv-dt">마지막 처리</span>' in h and "3건 · 처리 날로 묶음" in h
    assert "날짜로 가기 — 그날 처리한 이슈부터" in h


def test_done_order_on_line_and_menu(processed):
    h = _page(order="done", state="done", q="대화")
    line = re.search(r'<p class="mv-ord"[^>]*>(.*?)</p>', h).group(1)
    assert ">history<" in line and "<b>처리된 순</b>" in line and "마지막 처리 때부터" in line
    back = re.search(r'<a href="([^"]+)" data-keepq>만든 순으로</a>', line)
    assert html.unescape(back.group(1)) == "/issues?view=made&state=done&q=%EB%8C%80%ED%99%94"
    assert h.index('class="mv-f"') < h.index('class="mv-ord"') < h.index('class="mv-head"')       # 거르기 줄 아래
    menu = _menu(h)
    items = re.findall(r'<a class="mi" href="([^"]+)" data-keepq>([^<]+)</a>', menu)
    assert [i[1] for i in items] == ["만든 순으로"]
    # 만든 순에서는 번호 차례 뒤집기 옆에 「처리된 순으로」 — 날짜는 처리 날과 뜻이 달라 뺀다
    h = _page(q="대화", **{"from": "2026-12-03"})
    menu = _menu(h)
    items = [(html.unescape(u), n) for u, n in re.findall(r'<a class="mi" href="([^"]+)" data-keepq>([^<]+)</a>', menu)]
    assert items == [("/issues?view=made&from=2026-12-03&order=asc&q=%EB%8C%80%ED%99%94", "만든 순을 오래된 번호부터"),
                     ("/issues?view=made&order=done&q=%EB%8C%80%ED%99%94", "처리된 순으로")]
    assert 'class="mv-ord"' not in h
    # 몸통 끝 `<template data-mv-order>` 에 같은 항목이 한 벌 더 있다 — 조각이 갈리면 스크립트가 ⋯ 로 옮긴다(이슈 #20525 판 2)
    h = _page(order="asc")
    for part in (_menu(h), h[h.index("<template data-mv-order>"):]):
        assert [n for _u, n in re.findall(r'<a class="mi" href="([^"]+)" data-keepq>([^<]+)</a>', part)] == ["만든 순을 최신 번호부터", "처리된 순으로"]


def test_done_order_from_chips_and_more_keep_the_order(processed, monkeypatch):
    a, b, c = processed
    h = _page(order="done", **{"from": "2026-12-03"})
    assert [re.search(r'data-id="(\d+)"', r).group(1) for r in _rows(h)] == [str(a), str(b)]      # 처리 날 12-03 과 그 앞
    assert "12-03 이전 · " in h
    chips = re.findall(r'<a class="chip( on)?"(?: aria-current="true")? href="([^"]+)" data-keepq[^>]*>(?:<span class="msr" aria-hidden="true">check</span>)?([^<]+) <span class="mv-n">([\d,]+)</span>',
                       _page(order="done"))
    assert [(x[2], x[3]) for x in chips[:8]] == [("전체", "3"), ("진행", "1"), ("예약", "0"), ("대기", "1"),
                                                ("보류", "0"), ("닫힘 · 일 아직", "0"), ("끝남", "1"), ("보관", "0")]
    assert html.unescape(chips[6][1]) == "/issues?view=made&state=done&order=done"
    monkeypatch.setattr(mv, "PAGE", 1)
    h = _page(order="done")
    more = re.search(r'<a class="mv-more" href="([^"]+)" data-mv-more="(\d+)">', h)
    assert html.unescape(more.group(1)) == "/issues?view=made&order=done&offset=1"
    s, chunk = mv.render_rows({"order": ["done"], "offset": ["1"]}, today=TODAY)
    assert s == 200 and re.findall(r'class="mv-row"[^>]*data-id="(\d+)"', chunk) == [str(a)]
    assert "닫힘 1 · 리포트 0 · 머지 0" in chunk
    assert mv.params({"order": ["done"]})["order"] == "done" and mv.query(mv.params({"order": ["done"]})) == "view=made&order=done"


def test_done_order_routes_and_done_more_href(processed):
    a, b, c = processed
    import flow
    with LiveConsole() as con:
        s, body = con.get(flow.DONE_MORE_HREF)
        assert s == 200 and 'class="mv-ord"' in body and len(_rows(body)) == 3
        s, body = con.get("/issues/made/rows?view=made&order=done&q=" + urllib.parse.quote("대화"))
        assert s == 200 and re.findall(r'class="mv-row"[^>]*data-id="(\d+)"', body) == [str(c), str(a)]
        assert 'class="mv-ord"' in body


# ── 예약(이슈 #20018) — 저장된 상태가 아니라 사슬 판정이 말한다 ─────────────────────────────────────────────────────────

@pytest.fixture
def reserved():
    """예약 넷(대기·진행·기계 보류, push 를 기다리는 대기)과 예약이 아닌 짝(대기·진행·내 보류), 닫힌 것 하나 — {이름: 번호}."""
    conn = tracker.connect()
    wait = _ledger(f"상태: 기다림 {_day(6)} — 재기")
    ids = {}
    for name, state, body in (("예약 대기", "open", wait), ("예약 진행", "doing", wait), ("예약 보류", "hold", wait),
                              ("그냥 대기", "open", ""), ("그냥 진행", "doing", ""), ("내 보류", "hold", wait),
                              ("닫힌 예약", "done", wait), ("push 대기", "open", "")):
        ids[name] = tracker.create(conn, name, size="M", body=body)
        tracker.update(conn, ids[name], state=state)
        tracker.add_event(conn, "report", issue_id=ids[name])                  # 처리된 순에도 선다
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=ids["예약 보류"], detail="1:x")
    tracker.update(conn, ids["push 대기"], tags="wait:push")
    conn.close()
    return ids


def _opens(**qs):
    """상태 칸마다 {이름: (칸의 수, 그 주소가 여는 행 번호)} — 머리 줄 수와 조각의 행도 같은지 함께 본다."""
    out = {}
    for val, name, n in re.findall(r'<option value="([^"]+)" data-keepq(?: selected)?>([^<]+) ([\d,]+)</option>',
                                   mv.render_page({k: [v] for k, v in qs.items()})):
        link = urllib.parse.parse_qs(urllib.parse.urlsplit(html.unescape(val)).query)
        page, frag = mv.render_page(link), mv.render_rows(link)[1]
        ids = [int(re.search(r'data-id="(\d+)"', r).group(1)) for r in _rows(page)]
        assert _rows(frag) == _rows(page)
        assert int(re.search(r'<p class="mv-head" data-app-name-room>(\d+)건', page).group(1)) == len(ids)
        out[name] = (int(n), ids)
    return out


def _row(h, iid):
    part = h[h.index(f'data-id="{iid}"'):]
    return part[:part.index("</a>")]


def test_row_menu_says_what_the_issue_is_now(seeded):
    """행 끝 ⋯(이슈 #20619)가 읽는 사실 — 고정됨 · 리포트 · 닫힘. 행 조회가 `pinned` 을 안 실으면 고정한 뒤에도 메뉴가 「고정」으로 남는다."""
    conn = tracker.connect()
    tracker.set_pinned(conn, seeded[1], 1)
    conn.commit()
    conn.close()
    h = _page()
    got = {int(i): (k, "data-pin" in rest, "data-rep" in rest)
           for k, i, rest in re.findall(r'<details class="rowmenu ra" data-ra="(\w+)[^"]*" data-iid="(\d+)"([^>]*)>', h)}
    assert got == {seeded[0]: ("reopen", False, True), seeded[1]: ("done", True, False), seeded[2]: ("done", False, False)}


def _wwas(h, iid):
    m = re.search(rf'<details class="rowmenu ra" data-ra="wend[^"]*" data-iid="{iid}"[^>]* data-wwas="(\w+)"', h)
    return m and m.group(1)


def test_weekly_row_carries_the_mark_the_server_accepts(monkeypatch):
    """기한이 있는 매주 하는 일의 「이번 차례 끝」 — 쪽이 그린 `data-wwas` 를 그대로 보내면 받는다. 행 조회가 `due` 를 안 실으면 지문이 늘 어긋나
    누를 때마다 409 였다(이슈 #20619). 그사이 바뀐 것은 여전히 409 다."""
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)
    conn = tracker.connect()
    iid = new_issue(conn, "주간 보고 올리기", owner="me", due="2026-12-10")
    tracker.repeat_put(conn, iid, days="목")
    conn.commit()
    old = _wwas(_page(), iid)

    def end(was):
        code, body, _loc = mineweekact.handle_week(iid, {"do": ["end"], "was": [was], "fmt": ["json"]})
        return code, json.loads(body)
    code, got = end(old)
    assert (code, got["ok"], got["due"]) == (200, True, "2026-12-17")
    code, got = end(old)                                      # 끝낸 뒤 옛 쪽에서 한 번 더
    assert (code, got["stale"]) == (409, True) and tracker.get(conn, iid)["due"] == "2026-12-17"
    assert _wwas(_page(), iid) not in (None, old)
    conn.close()


def _peek_t2(iid):
    code, h = mv.render_peek(iid)
    assert code == 200
    return re.search(r'<div class="pk-t2">(.*?)</div>', h).group(1)


def test_reserved_rows_say_the_date_whatever_the_stored_state(reserved):
    h, word = mv.render_page({}), f"예약 {_day(6)[5:]}"
    for name in ("예약 대기", "예약 진행", "예약 보류"):
        row = _row(h, reserved[name])
        assert '<span class="mv-ic mv-acc"><span class="msr" aria-hidden="true">event</span></span>' in row
        assert re.search(rf'<span class="mv-st mv-acc"[^>]*>{word}</span>', row)
        assert f'<span class="mv-t2"><b class="mv-acc">{word}</b></span>' in row          # 시작 시각은 안 잇는다
        assert _peek_t2(reserved[name]).startswith(f'<b class="mv-acc">{word}</b> · ')
    for name, want in (("그냥 대기", "대기"), ("그냥 진행", "진행"), ("내 보류", "보류"), ("닫힌 예약", "끝남")):
        assert f">{want}</b>" in _row(h, reserved[name]) and f">{want}</b>" in _peek_t2(reserved[name])
    assert f'<b class="mv-acc">{chain_state.WAIT_WORD["wait:push"]}</b>' in _row(h, reserved["push 대기"])


@pytest.mark.parametrize("qs", [{}, {"order": "done"}, {"q": "예약"}])
def test_every_state_chip_counts_the_rows_it_opens(reserved, qs):
    got = _opens(**qs)
    assert list(got) == ["전체", "진행", "예약", "대기", "보류", "닫힘 · 일 아직", "끝남", "보관"]
    assert all(n == len(ids) for n, ids in got.values())
    want = {"예약": ("예약 대기", "예약 진행", "예약 보류", "push 대기"), "진행": ("그냥 진행",), "대기": ("그냥 대기",),
            "보류": ("내 보류",), "끝남": ("닫힌 예약",)}
    for chip, names in want.items():
        assert set(got[chip][1]) == {reserved[k] for k in names if qs.get("q", "") in k}


def test_reserved_state_word_and_query():
    assert mv.STATE["resv"][0] == "예약"
    assert mv.params({"state": ["resv"]})["st"] == "resv"


def test_reserved_filter_pages_through_the_rows_endpoint(reserved, monkeypatch):
    monkeypatch.setattr(mv, "PAGE", 3)
    h = mv.render_page({"state": ["resv"]})
    more = re.search(r'<a class="mv-more" href="([^"]+)" data-mv-more="3">(.*?)</a>', h)
    assert html.unescape(more.group(1)) == "/issues?view=made&state=resv&offset=3" and "남은 1건" in more.group(2)
    _s, chunk = mv.render_rows({"state": ["resv"], "offset": ["3"]})
    assert len(_rows(chunk)) == 1 and f"예약 {_day(6)[5:]}</b>" in _row(chunk, reserved["예약 대기"])


def test_flow_wait_line_counts_the_made_open_rows_without_reservations(reserved):
    assert fv._wait_n() == 1 == len(_rows(mv.render_page({"state": ["open"]})))


def test_only_open_issues_are_judged_and_once(reserved, monkeypatch):
    seen, real = [], chain_state.kind_of
    monkeypatch.setattr(chain_state, "kind_of", lambda conn, row, **kw: seen.append(row["id"]) or real(conn, row, **kw))
    mv.render_rows({})
    assert sorted(seen) == sorted(v for k, v in reserved.items() if k != "닫힌 예약")
    seen.clear()
    mv.render_peek(reserved["예약 진행"])
    assert seen == [reserved["예약 진행"]]


def test_stored_states_stand_when_judging_fails(reserved, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(flow, "mark_reserved", boom)
    assert {k: (n, len(ids)) for k, (n, ids) in _opens().items()} == {
        "전체": (8, 8), "진행": (2, 2), "예약": (0, 0), "대기": (3, 3), "보류": (2, 2), "닫힘 · 일 아직": (0, 0), "끝남": (1, 1), "보관": (0, 0)}
    assert '<b class="mv-acc">진행</b>' in _peek_t2(reserved["예약 진행"])


def test_filtered_empty_list_offers_one_way_out(seeded):
    """상태·리포트·날짜로 걸러 비면 「필터 지우기」 하나가 모두 푼다(이슈 #20609·#20619) — 글이 걸린 0건은 0건 줄이 맡는다."""
    def body(**kw):
        return mv.render_rows({k: [v] for k, v in kw.items()}, today="2026-12-04")[1]
    h = body(state="hold", report="1", asked="0", order="asc")
    assert "이 필터에 맞는 이슈가 없다" in h
    a = re.search(r'<p class="empty-act"><a class="btn ghost sm" href="([^"]+)" data-keep-label="next">.*?filter_list_off.*?필터 지우기</a>', h)
    assert a and a.group(1) == "/issues?view=made&amp;order=asc"
    assert "empty-act" not in body(state="hold", q="없는글") and "empty-act" not in body()


def test_archived_row_says_when_it_comes_back(seeded):
    conn = tracker.connect()
    iid = new_issue(conn, "치워 둔 일")
    tracker.archive(conn, iid, "2999-01-21")
    conn.close()
    h = mv.render_rows({"archived": ["1"]}, today="2026-12-04")[1]
    row = h[h.index(f'data-id="{iid}"'):]
    assert '<span class="mv-dt">01-21 돌아옴</span>' in row[:row.index("</a>")]
