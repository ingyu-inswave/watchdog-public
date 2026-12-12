"""「내가 할 일」 탭 판 그리기(이슈 #20152 판 1 작업 4) — 구획 차례·머리·행의 칸·펼친 메모·고정 손잡이·빈 탭·최근 끝남 끝 줄·거르기,
DB 를 한 번씩 읽어 행에 싣는 `flow_view._attach_mine`. 행은 작업 2 의 `_flow_rows` 꼴이고 `mb` 는 순수 함수(`mine_view.item_of`)에
기록·프로젝트를 손으로 넣어 짓는다. 기준일 2026-10-14(수), 이름은 모두 지어낸 것이다."""
import datetime as dt
import html as htmllib
import json
import re

import flow
import flow_view as fv
import mine
import mine_view as mv
import newissue
import tracker
import ui

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)
D = NOW.date()


def _me(iid, state="open", **kw):
    from test_flow_view import _me as me
    return me(iid, state, **kw)


def _rows(issues, sess=(), **kw):
    import test_flow
    return test_flow._rows(issues, sess, **kw)


def _with_mb(rows, extra=None, issues=()):
    """「내가 할 일」 행마다 `mb` — rec 는 그 이슈 dict(태그·고정·상태), extra: iid → item_of 덧인자(rec·project·logs·team)."""
    extra = extra or {}
    recs = {i["id"]: i for i in issues}
    for r in rows:
        if fv.tab_of(r) == mine.TAB:
            kw = {"rec": recs.get(r["iid"]), **extra.get(r["iid"], {})}
            r["mb"] = mv.item_of(r, D, **kw)
    return rows


def _mrows(issues, extra=None, sess=()):
    """`_rows` + 「내가 할 일」 행의 `mb`(rec 는 그 이슈 dict)."""
    issues = list(issues)
    return _with_mb(_rows(issues, sess), extra, issues)


def _board(rows, **kw):
    return mv.render_board([r for r in rows if fv.tab_of(r) == mine.TAB], token="T", today=D, now=NOW, **kw)


def _secs(h):
    return re.findall(r'data-mb-sec="(\w+)"', h)


def _row_of(h, iid):
    """행 하나 — 다음 행 머리나 구획 끝 앞까지."""
    s = h.index(f'data-key="issue-{iid}"')
    s = h.rindex("<div ", 0, s)
    nxt = [i for i in (h.find('<div class="wf-row', s + 1), h.find("</section>", s)) if i >= 0]
    return h[s:min(nxt)]


def _log(lid, at, text, src="web"):
    return {"id": lid, "at": at, "text": text, "src_kind": src}


# ── 구획 ──

def test_board_sections_order():
    rows = _mrows([_me(1, pinned=1, pin_rank=1), _me(2, tags=mine.TAG_WAIT), _me(3, due="2026-10-24"), _me(4),
                           _me(5, tags=mine.TAG_DECIDE), _me(6, "done", done_at="2026-10-13T10:00:00")])
    h = _board(rows)
    assert _secs(h) == ["now", "wait", "soon", "todo", "decide", "done"]
    cols = h[h.index('<div class="mb-cols">'):]
    cols = cols[:cols.index('data-mb-sec="done"')]
    assert re.findall(r'data-mb-sec="(\w+)"', cols) == ["wait", "soon", "todo", "decide"]
    assert h.startswith(f'<div class="mb" data-mine-board data-move="{ui.esc(ui.addr("/issues/0/move"))}"')
    assert f'data-log="{ui.esc(ui.addr("/issues/0/log"))}"' in h and 'data-token="T"' in h
    names = re.findall(r'<h2 class="wf-g"[^>]*><span class="mb-nm">([^<]+)</span>', h)
    assert names == [n for k, n in mine.SECTIONS]
    # 빈 구획은 없다
    h2 = _board(_mrows([_me(4), _me(2, tags=mine.TAG_WAIT)]))
    assert _secs(h2) == ["wait", "todo"]


def test_now_head_today_chip():
    rows = _mrows([_me(1, due="2026-10-12"), _me(2, due="2026-10-14"), _me(3, pinned=1, pin_rank=1)])
    h = _board(rows)
    head = h[h.index('data-mb-sec="now"'):]
    head = head[:head.index("</h2>")]
    assert '<span class="pill idle mb-n">3</span>' in head
    assert '<span class="pill warn mb-today">오늘 2</span>' in head
    assert mv.NOW_DESC == "고정과 7일 안 기한이 함께 선다" and mv.NOW_DESC in head
    assert 'data-mb-fold="now" aria-expanded="true">메모 접기</button>' in head
    # 오늘 0 이면 칩이 없고, 다른 구획 머리에는 설명·칩이 없다
    h0 = _board(_mrows([_me(3, pinned=1, pin_rank=1), _me(4)]))
    assert "mb-today" not in h0
    todo = h0[h0.index('data-mb-sec="todo"'):]
    todo = todo[:todo.index("</h2>")]
    assert mv.NOW_DESC not in todo and 'data-mb-fold="todo" aria-expanded="false">메모 펴기</button>' in todo


def test_row_parts():
    logs = [_log(10, "2026-09-01T09:00:00", "[옮김] 할 일 → 기다리는 것 · 기다림 시작"),
            _log(11, "2026-10-13T10:00:00", "회신 메일을 다시 보냈다", src="cli")]
    rec = {"id": 7, "tags": mine.TAG_WAIT, "updated": "2026-10-13T10:00:00", "pinned": 0, "pin_rank": None,
           "state": "open", "body": "첫 줄\n\n둘째 줄"}
    rows = _mrows([_me(7, title="계약서 회신", tags=mine.TAG_WAIT)],
                    {7: {"rec": rec, "project": "가나은행", "logs": logs}})
    h = _board(rows)
    r = _row_of(h, 7)
    assert '<span class="mb-when"></span>' in r                 # 기다리는 것 구획 — 때 칸은 비어 자리만
    assert '<span class="mb-tail" data-lp-m>43일째 기다림</span>' in r
    assert '<span class="mb-pj">가나은행</span>' in r
    assert '<span class="wf-t" data-lp-t data-wd-name><span class="id">#7</span> 계약서 회신</span>' in r
    assert 'data-title="가나은행 계약서 회신"' in r and 'data-mine-iid="7"' in r and 'data-gal="wait"' in r
    assert f'data-was="{mine.was_of(rec)}"' in r
    assert f'data-go-info="{ui.esc(ui.addr("/issues/7"))}' in r
    mvj = json.loads(htmllib.unescape(re.search(r"data-mv='([^']*)'", r).group(1)))
    assert list(mvj) == list(mine.TARGETS) and mvj["wait"]["here"] is True and mvj["wait"]["off"] is True
    assert mvj["todo"]["off"] is False and mvj["todo"]["preview"].startswith("놓으면")
    # 링크 밖 형제 — 메모 자리와 숨은 메모 덩이
    go = r[r.index('<a class="wf-go"'):r.index("</a>") + 4]
    assert "data-mb-own" not in go
    btn = re.search(r'<button type="button" class="mb-last" data-mb-own data-mb-toggle aria-expanded="false"'
                    r' aria-controls="mb-m-7">(.*?)</button>', r).group(1)
    assert "10/13(화)" in btn and "회신 메일을 다시 보냈다" in btn and "3줄" in btn and "expand_more" in btn
    memo = r[r.index('<div class="mb-memo" id="mb-m-7" data-mb-own hidden>'):]
    assert "앞 메모 2줄" in memo and mv.SESSION_WROTE in memo and "[옮김]" not in memo
    assert 'data-mb-write' in memo and mv.WRITE in memo


def test_memo_open_by_default_only_now():
    rows = _mrows([_me(1, pinned=1, pin_rank=1), _me(2)])
    h = _board(rows)
    assert '<div class="mb-memo" id="mb-m-1" data-mb-own>' in h
    assert '<div class="mb-memo" id="mb-m-2" data-mb-own hidden>' in h
    assert re.search(r'class="mb-last"[^>]*aria-expanded="true" aria-controls="mb-m-1"', h)


def test_done_form_rides_state_json():
    rows = _mrows([_me(4)])
    memo = _board(rows)
    memo = memo[memo.index('id="mb-m-4"'):]
    f = re.search(r'<form data-pl="done" action="([^"]+)" method="post" data-wf-was="open">(.*?)</form>', memo, re.S)
    assert f and f.group(1) == ui.esc(ui.addr("/issues/4/state"))
    assert 'name="state" value="done"' in f.group(2) and 'name="token" value="T"' in f.group(2) and mv.DONE in f.group(2)
    # 닫힌 행은 메모 단추 줄이 없다
    shut = _board(_mrows([_me(5, "done", done_at="2026-10-13T10:00:00")]))
    assert 'id="mb-m-5"' in shut and "data-mb-write" not in shut and 'data-pl="done"' not in shut[shut.index('id="mb-m-5"'):]


def test_pin_handle_two_or_more():
    one = _board(_mrows([_me(1, pinned=1, pin_rank=1), _me(2, due="2026-10-15", pinned=1, pin_rank=2)]))
    assert "wf-pin-h" not in one and "data-pinsort" not in one
    two = _board(_mrows([_me(1, pinned=1, pin_rank=2), _me(2, pinned=1, pin_rank=1),
                                 _me(3, due="2026-10-15", pinned=1, pin_rank=3)]))
    box = re.search(r'<div data-pinsort data-token="T">(.*?)</div><!--/pinsort-->', two, re.S).group(1)
    assert re.findall(r'data-pin-iid="(\d+)"', box) == ["2", "1"]          # pin_rank 차례
    assert box.count('class="drag-h wf-pin-h"') == 2 and two.count("wf-pin-h") == 2
    assert 'data-pin-iid="3"' not in two                                   # 날짜 있는 고정은 날짜가 자리를 정한다


def test_empty_board():
    h = mv.render_board([], token="T", today=D, now=NOW)
    assert mv.EMPTY == "내가 할 일이 없다" and ui.esc(mv.EMPTY) in h
    assert "data-mb-sec" not in h
    lst = fv.render_list([], token="T", now=NOW, tab="mine")
    assert ui.esc(mv.EMPTY) in lst and fv.EMPTY not in lst
    assert mv.render_board([], token="T", today=D, now=NOW, q="가나") == ""      # 거를 때 빈 것은 render_list 의 길잡이 몫


def test_empty_board_offers_oneline():
    """빈 탭의 단추는 한 줄 담기다(판 2 계획이 정한 것 3) — 「새 이슈」는 도구줄에 그대로 있다."""
    h = mv.render_board([], token="T", today=D, now=NOW)
    assert mv.EMPTY_ADD == "할 일 한 줄 담기"
    assert re.search(r'<button type="button" class="btn sm" data-mol-open>[^<]*<span[^>]*>add</span> 할 일 한 줄 담기</button>', h)
    assert "data-wd-new" not in h and newissue.button() not in h


def test_oneline_form_markup():
    import mineadd
    names = ["가나은행", "나다생명", "가나 은행 본점"]
    h = mv.oneline_form("T", names)
    form = h[:h.index("</form>")]
    m = re.search(r'<form class="mol" data-mol method="post" action="([^"]+)" data-token="T" data-mol-proj="([^"]+)">', form)
    assert m and htmllib.unescape(m.group(1)) == ui.addr(mineadd.PATH) == ui.addr("/issues/mine-add")
    assert json.loads(htmllib.unescape(m.group(2))) == names                        # 차례 그대로
    assert 'name="text" data-mol-text' in form and 'placeholder="할 일 한 줄"' in form and 'aria-label="할 일 한 줄"' in form
    assert re.findall(r'<option value="(\w+)">([^<]+)</option>', form) == [("todo", "할 일"), ("decide", "정할 것"), ("wait", "기다리는 것")]
    assert "<kbd" in form and '<button class="mol-add" type="submit">담기</button>' in form
    assert '<input type="hidden" name="token" value="T">' in form
    assert 'data-mol-pv aria-live="polite" hidden' in form and 'data-mol-err role="alert" hidden' in form
    tpl = h[h.index("<template data-mol-tpl>"):h.index("</template>")]
    assert '<b class="sd-t">할 일 담기</b>' in tpl and tpl.count("sd-pri") == 1 and "data-mol-send" in tpl
    assert re.findall(r'data-mol-gal-b="(\w+)" aria-pressed="(\w+)"', tpl) == [("todo", "true"), ("decide", "false"), ("wait", "false")]
    assert '<button type="button" data-pact="oneline" data-mol-open hidden>할 일 담기</button>' in h[h.index("</template>"):]


def test_recent_done_tail():
    rows = _mrows([_me(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 8)])
    h = _board(rows)
    sec = h[h.index('data-mb-sec="done"'):]
    assert len(re.findall(r'data-nav-item data-key="issue-\d+"', sec)) == flow.DONE_CAP == 5
    assert re.findall(r'data-key="issue-(\d+)"', sec) == ["7", "6", "5", "4", "3"]
    assert mv.DONE_MORE == "끝난 것 모두 — 만든 순 「처리된 순」"
    assert f'href="{ui.esc(ui.addr(flow.DONE_MORE_HREF))}" data-wmore>{ui.esc(mv.DONE_MORE)}</a>' in sec
    assert mv.DONE_MORE not in _board(rows, q="이슈")                   # 거르는 동안은 끝 줄이 없다


def test_filter_q_in_board():
    rows = _mrows([_me(1, title="견적 보내기"), _me(2, title="회의록 정리"), _me(3, title="가나 시스템 점검", tags="기술지원")],
                    {1: {"project": "가나은행"}, 2: {"project": "다라상사"}})
    h = fv.render_list(rows, token="T", now=NOW, q="가나", tab="mine")
    board = h[h.index("data-mine-board"):]
    board = board[:board.index('data-xtab=') if "data-xtab=" in board else len(board)]
    assert re.findall(r'data-nav-item data-key="issue-(\d+)"', board) == ["1"]
    assert re.findall(r'data-xtab="(\w+)"', h) == ["hidden"]                # 기술지원 행은 끝 층(#20243 판 3) — 탭 층이 아니다


def test_subtitle_counts_sections():
    rows = _mrows([_me(1, pinned=1, pin_rank=1), _me(2, tags=mine.TAG_WAIT), _me(4)])
    assert fv.subtitle(rows, "mine") == "지금 할 것 1 · 기다리는 것 1 · 14일 안 기한 0 · 할 일 1 · 정할 것 0 · 최근 끝남 0"


def test_page_loads_mine_scripts_only_on_mine_tab(monkeypatch):
    rows = _mrows([_me(1)])
    monkeypatch.setattr(fv, "_build", lambda now: (rows, [], "", {}, {}))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_wait_n", lambda: None)
    mine_page = fv.render_page("T", now=NOW, t="mine")
    work_page = fv.render_page("T", now=NOW, t="work")
    for js in (ui.MINEMEMO_JS, ui.MINEDRAG_JS, ui.MINELINE_JS, ui.MINEWEEK_JS):
        assert f"<script>{js}</script>" in mine_page and f"<script>{js}</script>" not in work_page
    assert (mine_page.index(ui.FLOW_JS) < mine_page.index(ui.MINEMEMO_JS) < mine_page.index(ui.MINEDRAG_JS)
            < mine_page.index(ui.MINELINE_JS) < mine_page.index(ui.MINEWEEK_JS))


# ── DB 에서 한 번씩 읽어 싣기 ──

def test_attach_reads_once():
    from helpers import new_issue
    conn = tracker.connect()
    try:
        p = tracker.project_create(conn, "ganabank", "가나은행")
        a = new_issue(conn, "견적 보내기", owner="me", body="본문 한 줄")
        b = new_issue(conn, "회의 잡기", owner="me", tags=mine.TAG_DECIDE)
        c = new_issue(conn, "계약서 회신", owner="me")
        tracker.set_issue_projects(conn, a, [p])
        for iid in (a, b, c):
            tracker.add_log(conn, iid, f"메모 {iid}")
            tracker.add_log(conn, iid, "[옮김] 고정")
        conn.commit()
        rows = _rows([_me(a), _me(b), _me(c), _me(99, owner="")])
        seen = []
        conn.set_trace_callback(seen.append)
        fv._attach_mine(conn, rows, D)
        conn.set_trace_callback(None)
        recs = {i: tracker.get(conn, i) for i in (a, b, c)}
    finally:
        conn.close()
    reads = [s for s in seen if s.lstrip().upper().startswith("SELECT") and "issue_log" in s]
    assert len(reads) == 1, reads
    by = {r["iid"]: r for r in rows}
    assert "mb" not in by[99]                                   # 「내가 할 일」 행만 싣는다
    assert by[a]["mb"]["project"] == "가나은행" and by[b]["mb"]["project"] == ""
    assert by[b]["mb"]["gal"] == "decide" and by[a]["mb"]["gal"] == "todo"
    for iid in (a, b, c):
        m = by[iid]["mb"]
        lines = [ln for ch in m["memo"]["chunks"] for ln in ch["lines"]]
        assert f"메모 {iid}" in lines and not any(ln.startswith("[") for ln in lines)
        assert m["was"] == mine.was_of(recs[iid]) and m["updated"] == recs[iid]["updated"]
        assert set(m["mv"]) == set(mine.TARGETS) and m["team"] is False
    assert by[a]["mb"]["memo"]["chunks"][0]["lines"] == ["본문 한 줄"]


def test_attach_failure_leaves_rows_drawable(monkeypatch):
    """싣기가 터지면 행에서 `mb` 를 거둬도 판은 행 값만으로 그린다 — 판 하나 때문에 목록이 죽지 않는다(`_attach_code` 와 같은 관용)."""
    rows = _rows([_me(1)])

    class Boom:
        def execute(self, *a, **kw):
            raise RuntimeError("깨짐")
    fv._attach_mine(Boom(), rows, D)
    assert "mb" not in rows[0]
    h = mv.render_board(rows, token="T", today=D, now=NOW)
    assert 'data-key="issue-1"' in h and _secs(h) == ["todo"]


def test_recent_done_capped_beyond_end_verdict():
    """`flow.rows` 의 탭별 상한은 끝(`end`) 판정 닫힌 행만 자른다 — 띄울 차례·후속 확인 판정의 닫힌 직접 이슈가 더 들어와도 최근 끝남은
    늦게 닫힌 `DONE_CAP` 개, 머리 수와 부제도 그 수다."""
    rows = _mrows([_me(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 6)])
    extra = _mrows([_me(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in (6, 7)])
    for r in extra:
        r["verdict"] = "check"                      # 끝 판정이 아니라 상한을 비껴 들어온 행
    rows += extra
    assert sum(1 for r in rows if fv.tab_of(r) == mine.TAB) == 7
    h = _board(rows)
    sec = h[h.index('data-mb-sec="done"'):]
    assert re.findall(r'data-nav-item data-key="issue-(\d+)"', sec) == ["7", "6", "5", "4", "3"]
    assert '<span class="pill idle mb-n">5</span>' in sec
    assert fv.subtitle(rows, "mine", D).endswith("최근 끝남 5")


def test_marker_comment_lines_are_not_memo():
    """본문 그림이 숨기는 기계 표지 줄(`<!-- … -->`)은 메모 글줄이 아니다 — 「n줄」에도 마지막 한 줄에도 안 든다."""
    rec = {"tags": "", "updated": "", "pinned": 0, "pin_rank": None, "state": "open",
           "body": "<!-- 합격선:시작 -->\n견적을 다시 낸다\n<!-- 합격선:끝 -->"}
    rows = _mrows([_me(4)], {4: {"rec": rec}})
    m = rows[0]["mb"]["memo"]
    assert m["n"] == 1 and m["tail"] == "견적을 다시 낸다"
    btn = re.search(r'class="mb-last".*?</button>', _board(rows), re.S).group(0)
    assert "1줄" in btn and "&lt;!--" not in btn
    assert mine._memo_lines("  <!-- 조수원장:끝 -->  \n글") == ["글"]


# ── 매주 하는 일(이슈 #20152 판 3 작업 6) ──

def _wk(st=None, days="목", **kw):
    """행에 싣는 `row["week"]` — `_attach_week` 가 짓는 꼴. st: 초안 상태 dict(없으면 작업 없음)."""
    return {"days": days, "job": "repo.rk.weekly" if st else "", "job_name": "주간보고 초안", "draft": (st or {}).get("k", ""), "st": st,
            "lead": 1, "was": "0123456789abcdef", "next": "2026-10-22", "jobs": None, "taken": {}, "home": "", **kw}


def _wrows(iid, st=None, *, due="2026-10-15", **kw):
    """매주 행 하나(기한 내일 — 오늘 2026-10-14) + 그 행의 `mb`. `week` 는 `item_of` 가 읽으니 먼저 싣는다."""
    issue = _me(iid, title="주간 보고 올리기", due=due)
    rows = _rows([issue])
    rows[0]["week"] = _wk(st, **kw)
    return _with_mb(rows, issues=[issue])


def _wrow(iid, st=None, **kw):
    return _row_of(_board(_wrows(iid, st, **kw)), iid)


def test_week_row_tail_and_mark():
    """꼬리 첫 조각 「매주 목」, 둘째 조각이 초안 말(호박·빨강·work) — 앞자리 표지는 초안이 먼저(와 있음 `person`, 못 옴 `warning` 채움, 만드는 중
    `progress_activity`)이고 못 온 행은 행 클래스 `bad`. 때는 와 있으면 내일 기한이어도 호박색."""
    ready = _wrow(7, {"k": "ready", "rid": 5, "at": "08:41", "why": ""})
    tail = re.search(r'<span class="mb-tail" data-lp-m>(.*?)</span></span>(?:<span class="mb-pj">[^<]*</span>)?</span></a>', ready, re.S).group(1)
    assert tail == '<span class="mw-t">매주 목</span> · <span class="mw-t warn">초안 확인할 차례</span>'
    assert 'class="msr wf-mk m-me" role="img" aria-label="초안 확인할 차례" title="초안 확인할 차례">person</span>' in ready
    assert '<span class="mb-when warn">' in ready and " bad" not in ready[:ready.index("data-nav-item")] and "data-mw-row" in ready
    fail = _wrow(8, {"k": "fail", "rid": None, "at": "08:30", "why": "08:30 에 띄운 세션이 초안 없이 끝났다"})
    assert re.search(r'^<div class="wf-row mb-row bad"', fail)
    assert '<span class="mw-t bad">초안이 안 왔다</span>' in fail
    assert 'class="msr wf-mk m-bad msr--fill" role="img" aria-label="초안이 안 왔다" title="초안이 안 왔다">warning</span>' in fail
    make = _wrow(9, {"k": "make", "rid": None, "at": "08:30", "why": ""})
    assert '<span class="mw-t work">초안 만드는 중</span>' in make and ">progress_activity</span>" in make
    assert re.search(r'^<div class="wf-row mb-row"', make)
    later = _wrow(10, {"k": "later", "rid": None, "at": "08:30", "why": ""})
    assert '<span class="mw-t">10/15(목) 08:30 에 초안</span>' in later
    # 작업 없는 매주 행 — 매주 말만. 반복 없는 행은 지금 그대로(글 하나, 조각 없음)
    plain = _wrow(11)
    assert '<span class="mb-tail" data-lp-m><span class="mw-t">매주 목</span></span>' in plain
    solo = _row_of(_board(_mrows([_me(12, due="2026-10-15")])), 12)
    assert "mw-t" not in solo and "data-mw-row" not in solo


def test_week_memo_actions():
    """매주 행 펼친 메모 곁 — 「메모 쓰기」와 「이번 차례 끝」(`data-mw`, `do=end`, `was`), `done` 폼이 없다. 와 있으면 맨 앞에 「초안 열기」, 못 왔으면
    「배치에서 보기」. 맨 위 초안 줄은 계획이 정한 것 8 그대로."""
    ready = _wrow(7, {"k": "ready", "rid": 5, "at": "08:41", "why": ""})
    memo = ready[ready.index('id="mb-m-7"'):]
    assert 'data-pl="done"' not in memo
    act = memo[memo.index('<div class="mb-act">'):]
    assert re.search(r'<a class="mw-go" href="/issues/7/report/5">.*?초안 열기</a><', act)
    assert act.index("초안 열기") < act.index("메모 쓰기") < act.index('data-pl="wend"')              # 곁 맨 앞이 링크(계획이 정한 것 11)
    assert act.startswith('<div class="mb-act"><a class="mw-go"')
    f = re.search(r'<form data-pl="wend" action="/issues/7/week" method="post" data-mw>(.*?)</form>', act, re.S)
    assert f and 'name="do" value="end"' in f.group(1) and 'name="was" value="0123456789abcdef"' in f.group(1) and "이번 차례 끝" in f.group(1)
    assert '<div class="mw-dl warn"><span class="msr" aria-hidden="true">person</span><span>10/15(목)치 초안이 08:41 에 왔다. 읽고 올린 뒤 「이번 차례 끝」을 누른다</span></div>' in memo
    assert memo.index("mw-dl") < memo.index("mb-none")
    make = _wrow(9, {"k": "make", "rid": None, "at": "08:30", "why": ""})
    assert '<div class="mw-dl work">' in make and "08:30 에 띄웠다. 다 되면 여기 선다" in make and "mw-go" not in make
    fail = _wrow(8, {"k": "fail", "rid": None, "at": "08:30", "why": "08:30 에 띄운 세션이 초안 없이 끝났다"}, home="/settings#merge-rk")
    assert '<div class="mw-dl bad">' in fail and "08:30 에 띄운 세션이 초안 없이 끝났다. 직접 쓰고 끝내도 된다" in fail
    assert re.search(r'<a class="mw-go" href="/settings#merge-rk">.*?배치에서 보기</a>', fail) and "초안 열기" not in fail
    fact = fail[fail.index('<div class="mb-act">'):]
    assert fact.startswith('<div class="mb-act"><a class="mw-go"') and fact.index("배치에서 보기") < fact.index("메모 쓰기") < fact.index('data-pl="wend"')
    mact = make[make.index('<div class="mb-act">'):]
    assert mact.startswith('<div class="mb-act"><button type="button" class="mb-w"')              # 링크가 없으면 「메모 쓰기」가 맨 앞
    # 닫힌 행·반복 없는 행은 곁 단추가 지금 그대로
    solo = _board(_mrows([_me(4)]))
    assert 'data-pl="done"' in solo and 'data-pl="wend"' not in solo and "mw-dl" not in solo
