"""다음 할 일 그림(이슈 #1327) — 카드 조각(갈래 수 줄·행·「N건 더 보기」·빈·불러옴·읽기 실패)과 이슈 상세 머리 한 줄,
「봤음」 손잡이, 라우트(열람으로 세는 GET 과 세지 않는 요청)."""
import json
import re

import pytest

import config
import console
import merge_queue
import next_action as na
import next_view as nv
import sessionlist
import tracker
from helpers import LiveConsole

TOKEN = "next-view-token"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _ok_sessions(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    # 등록된 저장소가 없는 임시 DB 라 띄우기가 모두 잠긴다 — 저장소 줄과 잠금은 `tests/test_issue_repo.py` 가 잰다
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))


def _mk(c, title, **kw):
    kw.setdefault("size", "S")
    return tracker.create(c, title, **kw)


def _rows_html(rows, **kw):
    """행 html 을 갈래 차례로 잇는다 — 옛 「지금」 카드(`render_card`, #2349 로 지움)의 행 시험이 알림함 묶음 머리가 쓰는
    `row_html` 을 그대로 잰다. 옛 손댈 것 카드 꼴의 시험(`tests/test_now_list.py`)은 그 모듈과 함께 걷었다(#20192)."""
    return "".join(nv.row_html(d, **kw) for k in na.ORDER for d in (rows or {}).get(k, ()))


def _d(hit):
    d = na.decide([hit])
    d["iid"] = hit.get("iid")
    return d


def _rep(iid, rid=50, **kw):
    h = {"kind": "rep", "iid": iid, "title": f"이슈 {iid}", "rid": rid, "rtitle": "1차 구현", "verdict": "판정 한 문장",
         "at": "2026-10-14T13:10:00", "closed": False}
    h.update(kw)
    return h


def _fail(iid, **kw):
    h = {"kind": "fail", "iid": iid, "title": f"이슈 {iid}", "rid": 1074, "repo": "claude", "repo_label": "claude",
         "base": "main", "branch": "worktree-i1318-ux-r4", "at": "2026-10-14T13:21:00", "detail": "게이트 종료코드 1",
         "closed": True, "wait_min": 99, "in_base": False}
    h.update(kw)
    return h


def _ask(iid, act="answer", **kw):
    h = {"kind": "ask", "iid": iid, "title": f"이슈 {iid}", "free": False, "bg": "abcd1234", "bg8": "abcd1234",
         "act": act, "dec_iid": iid, "word": "결정 1건" if act == "answer" else "세션 물음", "wait_min": 16,
         "q": "4회차 감사 표의 제안 75건 등록 여부", "also": []}
    h.update(kw)
    return h


def _stall(iid, stall="cut", stall_min=12 * 1440):
    r = {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": "abcd1234",
         "stall_min": stall_min, "stall_src": "round", "stall_at": "2026-10-02T09:00:00", "member_ids": [iid]}
    return {"kind": "stall", "iid": iid, "title": r["title"], "wait_min": stall_min, "row": r}


# ── 카드 ─────────────────────────────────────────────────────────────────

def test_rows_have_no_filled_buttons():
    rows = {"ask": [_d(_ask(1)), _d(_ask(2, "reply"))], "fail": [_d(_fail(3))], "stall": [_d(_stall(4))],
            "acct": [_d({"kind": "acct", "iid": None, "name": "claude_fin_02", "href": "/infra/claude"})],
            "rep": [_d(_rep(5))]}
    h = _rows_html(rows, token="T")
    classes = re.findall(r'class="(btn[^"]*)"', h)
    assert classes and all("ghost" in c for c in classes), classes


def test_ask_rows_answer_and_reply():
    h = _rows_html({"ask": [_d(_ask(1318)), _d(_ask(1261, "reply", q="어느 쪽?"))]}, token="T")
    assert 'href="/issues/1318#idec"' in h and "call_split" in h and "「4회차 감사 표의 제안 75건 등록 여부」" in h
    # 세션 물음 행은 웹 터미널 「답하기」가 아니라 세션을 보는 화면 「열기」다(이슈 #2395)
    assert "세션 물음</span> · 16분째<" in h and "terminal" not in h and 'target="_blank"' not in h
    assert 'href="/issues/1261"' in h and "열기" in h
    assert "결정 1건</span> · 16분째<" in h


def test_fail_row_retry_confirm_log_and_dismiss_in_menu(monkeypatch):
    monkeypatch.setattr(nv.gatelog, "exists", lambda rid: True)
    h = _rows_html({"fail": [_d(_fail(1318, also=["안 본 리포트"]))]}, token="T")
    assert 'action="/merge/1074/retry"' in h and 'name="back" value="now-retry"' in h
    assert "worktree-i1318-ux-r4 를 머지 큐에 다시 올린다. 같은 브랜치의 뒤 요청은 없고 main 에는 아직 들지 않았다." in h
    assert 'href="/merge/1074/log"' in h and "history" in h
    menu = h[h.index('class="rmenu"'):]
    assert 'action="/merge/1074/dismiss"' in menu and 'value="now-dismiss"' in menu and "내리기" in menu
    assert "claude · main ← worktree-i1318-ux-r4 · 큐 1074 · 이슈는 닫혔지만 머지는 안 됐다" in h
    assert "그 밖에 안 본 리포트" in h and "머지 게이트 실패</span> · " in h


def test_reply_row_opens_the_session_screen():
    h = _rows_html({"ask": [_d(_ask(1261, "reply"))]}, token="T")
    assert "터미널에서 답한다" not in h and "열기" in h


def test_retry_confirm_when_base_unknown():
    assert "확인하지 못했다" in nv.retry_confirm(_fail(1, in_base=None))


def test_rep_row_report_seen_and_swipe():
    h = _rows_html({"rep": [_d(_rep(1315, rid=1207))]}, token="T")
    assert 'href="/issues/1315/report/1207"' in h and "리포트 열기" in h and 'data-swipe-l="seen"' in h
    assert 'action="/issues/1315/seen"' in h and 'data-seen="1315"' in h and "visibility" in h and "봤음" in h
    assert "판정 한 문장" in h


def test_stall_row_keeps_old_actions():
    h = _rows_html({"stall": [_d(_stall(890, "cut"))]}, token="T")
    assert 'action="/sessions/launch"' in h and 'name="back" value="now"' in h and 'name="s" value="abcd1234"' in h
    assert "/issues/890/archive" in h and "12일째 멈춤" in h and 'class="bad"' in h and "다시 띄우기" in h
    h = _rows_html({"stall": [_d(_stall(893, "next", 3 * 60))]}, token="T")
    assert 'name="state" value="open"' in h and 'name="state" value="done"' in h and "3시간째 멈춤" in h
    h = _rows_html({"stall": [_d(_stall(1139, "none"))]}, token="T")
    assert 'href="/issues/1139#launch"' in h      # 띄우기 뜻 — 상세 발사 폼(이슈 #2245)


def _row_of(h):
    """첫 `.nx-row` 의 여는 태그와 그 행 html(다음 `.nx-row` 앞까지)."""
    m = re.search(r'<div class="nx-row"[^>]*>', h)
    assert m, h
    end = h.find('<div class="nx-row"', m.end())
    return m.group(0), h[m.start(): end if end > 0 else len(h)]


def _marks(d, **kw):
    tag, row = _row_of(nv.row_html(d, token="T", **kw))
    left = re.search(r'data-swipe-l="([^"]*)"', tag)
    right = re.search(r'data-swipe-r="([^"]*)"', tag)
    return (left.group(1) if left else None, right.group(1) if right else None), row


def test_swipe_marks_follow_the_direction_table():
    """이슈 #1229 방향 표 — 표식은 표에 있는 것뿐이다(없으면 그 방향 밀기 없음)."""
    ask_answer, ask_reply = _d(_ask(1)), _d(_ask(2, "reply"))
    acct = _d({"kind": "acct", "iid": None, "name": "claude_fin_02", "href": "/infra/claude"})
    cases = [
        (ask_answer, (None, None)), (ask_reply, (None, None)), (_d(_fail(3)), (None, None)), (acct, (None, None)),
        (_d(_rep(5)), ("seen", None)),
        (_d(_stall(6, "cut")), ("archive", "resume")),
        (_d(_stall(7, "next")), ("park", "resume")),
        (_d(_stall(8, "stopped")), ("park", "resume")),
        (_d(_stall(9, "none")), ("park", None)),
    ]
    for d, want in cases:
        got, row = _marks(d)
        assert got == want, (d["kind"], d["hit"].get("row", {}).get("stall"), got)
        for name in want:
            if name:                               # 표식마다 그 행 안에 같은 동작 폼이 정확히 하나
                assert row.count(f'data-sw="{name}"') == 1, (name, row)
        assert row.count("data-sw=") == sum(1 for n in want if n), row   # 표식 없는 폼에는 data-sw 도 없다


def test_stall_cut_archive_form_is_the_menu_one_not_the_desktop_sec():
    _, row = _marks(_d(_stall(6, "cut")))
    menu = row[row.index('class="rmenu"'):]
    sec = row[:row.index('class="rowmenu"')]
    assert '/issues/6/archive' in menu and 'data-sw="archive"' in menu and 'data-sw=' not in sec.replace('data-sw="resume"', "")
    assert 'action="/sessions/launch"' in row and row.count('data-sw="resume"') == 1


def test_stall_next_close_form_has_no_swipe_mark():
    _, row = _marks(_d(_stall(7, "next")))
    done = re.search(r'<form[^>]*>(?:(?!</form>).)*name="state" value="done"(?:(?!</form>).)*</form>', row, re.S)
    assert done and "data-sw=" not in done.group(0)         # 닫기는 되돌릴 수 없는 쪽이라 밀기에 두지 않는다


def test_notification_head_carries_no_secondary_swipe():
    got, row = _marks(_d(_stall(6, "cut")), back=nv.flow.NOTIF_BACK)
    assert got == (None, "resume") and 'data-sw="archive"' not in row and "/issues/6/archive" not in row
    got, row = _marks(_d(_stall(9, "none")), back=nv.flow.NOTIF_BACK)
    assert got == (None, None) and "data-sw=" not in row


def test_rep_seen_form_is_marked_and_old_marker_is_gone():
    _, row = _marks(_d(_rep(1315, rid=1207)))
    assert row.count('data-sw="seen"') == 1 and 'data-seen="1315"' in row and 'data-swipe="' not in row


def test_stall_icon_not_filled():
    h = _rows_html({"stall": [_d(_stall(1))]}, token="T")
    assert '<span class="msr" aria-hidden="true">pause_circle</span>' in h and "msr--fill" not in h


def test_base_path_prefix(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    h = _rows_html({"rep": [_d(_rep(7, rid=8))]}, token="T")
    assert 'href="/watchdog/issues/7/report/8"' in h and 'action="/watchdog/issues/7/seen"' in h


# ── 이슈 상세 머리 한 줄 ─────────────────────────────────────────────────

def _got(d=None, *, sess="ok", state="open", run=None, iid=1318):
    return {"next": d, "sess": sess, "issue": {"id": iid, "state": state, "updated": "2026-10-14T13:20:00",
                                               "done_at": None}, "run": run, "seen": None}


OPTS = {"model": "opus", "effort": "high", "ctx_max": 30, "notify": 1, "skip_perms": 1, "perm_mode": "", "mode": "do",
        "src_text": "설정 기본값", "round": 1}


def _txt(h):
    return re.sub(r"<[^>]+>", "", h)


def _errrow(line):
    """머리의 실패 줄 글 — 진단의 「마지막 기록」은 뺀다."""
    return _txt(re.search(r'<p class="errrow">.*?</p>', line, re.S)[0])


def _rnd(n, bg, created="2026-10-02T08:00:00"):
    return {"n": n, "bg": bg, "sid": "", "created": created}


def _lctx(got, **kw):
    """머리 줄 재료(`launch_ctx`)를 손으로 — 등록부·DB 없이 갈래 하나를 그린다."""
    ctx = nv._blank_ctx(got)
    ctx.update(kw)
    ctx["branch"] = kw.get("branch") or nv._branch(ctx, got)
    return dict(got, launch=ctx)


def test_line_answer_filled_with_question():
    h = nv.render_line(_got(_d(_ask(1318, wait_min=1))), token="T")
    assert '<span class="lab">지금 할 일</span>' in h and "결정 1건이 답을 기다린다 · 1분째" in h
    assert re.findall(r'class="(btn[^"]*)"', h) == ["btn sm"] and 'href="/issues/1318#idec"' in h
    assert "「4회차 감사 표의 제안 75건 등록 여부」" in h


def test_line_fail_closed_issue_and_also():
    d = na.decide([_fail(1318), _rep(1318)])
    h = nv.render_line(_got(d, state="done"), token="T")
    assert "머지 게이트 실패 · " in h and "게이트 종료코드 1" in h and "이슈는 닫혔지만 머지는 안 됐다" in h
    assert "그 밖에 안 본 리포트" in h and 'action="/merge/1074/retry"' in h


def test_line_report_has_open_and_seen():
    h = nv.render_line(_got(_d(_rep(1315, rid=1207))), token="T")
    assert "안 본 리포트 · 13:10 「1차 구현」" in h or "안 본 리포트 · 10-14 13:10 「1차 구현」" in h
    assert 'href="/issues/1315/report/1207"' in h and 'data-seen="1315"' in h and 'data-src="/issues/1318/todoline"' in h


def test_line_without_a_diagnosis_keeps_the_launch_button():
    """진단을 못 만들어도(재료 없음·예외) 줄과 띄우기는 선다 — 근거 자리는 못 읽었다고 말한다."""
    h = nv.render_line(_got(), token="T")
    assert "진단을 읽지 못했다" in h and "근거를 읽지 못했다" in h and "1회차를 띄울 차례" in h and "> 띄우기</button>" in h
    h = nv.render_line(_got(state="done"), token="T")
    assert "진단을 읽지 못했다" in h and "data-launch" not in h and 'id="launch" tabindex="-1"' in h


def test_line_pending_sessions():
    h = nv.render_line(_got(sess="pending"), token="T", frag=nv.line_frag_path(1318, None))
    assert "지금 할 일 확인 중 — 세션 상태를 모으는 중" in h and 'data-frag="/issues/1318/todoline?seen=none"' in h
    h = nv.render_line(_got(_d(_rep(1318)), sess="pending"), token="T", frag="/x")
    assert "세션 물음은 확인 중" in h and "리포트 열기" in h


def test_detail_page_shows_line_instead_of_decision_pill(conn):
    import issues
    a = _mk(conn, "결정 이슈")
    tracker.add_decision(conn, a, title="고를 것", body="b")
    code, h = issues.render_issue_detail("T", a)
    assert code == 200 and 'class="nx-line dg-tk"' in h and "결정 1건이 답을 기다린다" in h and "「고를 것」" in h
    head = h[h.index('class="card id-head"'):h.index('<div class="id-grid">')]
    assert "결정 1</span>" not in head
    assert head.index('class="id-tail"') < head.index('class="nx-line')


def _failed_req(c, iid, branch="b1327"):
    cur = c.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                    " VALUES (?,?,?,?,?,?,?,?,?)", (iid, "edge", branch, "develop", "초록", "failed", "게이트 종료코드 1",
                                                    "2026-10-14T14:00:00", "2026-10-14T14:00:00"))
    c.commit()
    return cur.lastrowid


def test_detail_page_has_one_retry_form_for_a_failed_merge(conn):
    """상세 머리 한 줄과 #1328 머지 띠가 같은 실패에 재시도 폼을 하나씩 달던 결함(리뷰) — 띠가 실패를 그리면 머리 줄은
    단추 없이 실패와 띠를 가리키는 말만 낸다."""
    import issues
    a = _mk(conn, "실패만")
    rid = _failed_req(conn, a)
    code, h = issues.render_issue_detail("T", a)
    assert code == 200 and h.count(f'action="/merge/{rid}/retry"') == 1
    line = h[h.index('class="nx-line'):h.index(f'data-mpk="head:{a}"')]         # 줄부터 머지 띠까지 — 접이는 ⋯ 안이다(#2309)
    assert "lfold" not in line
    assert "머지 실패 · " in line and "아래 머지 띠에서 게이트 로그·재시도" in line and f"큐 {rid}" in line
    assert "/merge/" not in line and "<form" not in line
    assert h.index('class="nx-line') < h.index(f'data-mpk="head:{a}"')


def test_line_keeps_retry_when_band_does_not_draw_that_failure():
    # 띠가 그 실패를 안 그리면(못 읽음·같은 저장소의 다른 요청이 뒤에 섰다) 머리 줄이 재시도를 그대로 든다
    d = _d(_fail(1318))
    assert 'action="/merge/1074/retry"' in nv.render_line(dict(_got(d), band_fail={9}), token="T")
    h = nv.render_line(dict(_got(d), band_fail={1074}), token="T")
    assert "/merge/1074" not in h and "아래 머지 띠에서 게이트 로그·재시도" in h


# ── 「봤음」 손잡이 ─────────────────────────────────────────────────────────

def test_handle_seen_json_and_undo(conn):
    a = _mk(conn, "a")
    me = na.reader(conn)
    tracker.seen_set(conn, a, me, "2026-10-01T00:00:00")
    code, body, loc = nv.handle_seen(a, {"fmt": ["json"]})
    assert code == 200 and loc == "" and json.loads(body) == {"ok": True, "prev": "2026-10-01T00:00:00", "said": "봤음으로 적었다",
                                                              "undo": {"undo": "1", "prev": "2026-10-01T00:00:00"}}
    assert tracker.seen_get(conn, a, me) > "2026-10-01T00:00:00"
    code, body, _ = nv.handle_seen(a, {"fmt": ["json"], "undo": ["1"], "prev": ["2026-10-01T00:00:00"]})
    assert json.loads(body) == {"ok": True, "said": "안 본 것으로 되돌렸다"} and tracker.seen_get(conn, a, me) == "2026-10-01T00:00:00"


def test_handle_seen_plain_form_goes_back(conn):
    a = _mk(conn, "a")
    assert nv.handle_seen(a, {"back": ["now"]}) == (200, "", "/issues")
    code, _b, loc = nv.handle_seen(a, {})
    assert code == 200 and loc.startswith(f"/issues/{a}")
    assert nv.handle_seen(999999, {})[0] == 404


# ── 라우트 ───────────────────────────────────────────────────────────────

@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def _seen(iid):
    c = tracker.connect()
    try:
        return tracker.seen_get(c, iid, na.reader(c))
    finally:
        c.close()


def test_next_fragment_route(lc):
    """옛 「지금」 손댈 것 조각 — 이슈 화면으로 합쳐(#20145 판 2) 빈 조각 한 줄이다(다시 받기 표식 없음)."""
    code, body = lc.get("/now/next")
    assert code == 200 and body.lstrip().startswith('<div class="nw-gone"') and "data-refetch" not in body


def test_detail_get_records_view_after_drawing_line(lc, conn):
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "1차 구현", 1)
    code, body = lc.get(f"/issues/{a}")
    assert code == 200 and "리포트 열기" in body                           # 착지한 그 화면에는 선다(B5)
    assert _seen(a) is not None
    code, body = lc.get(f"/issues/{a}")
    assert "리포트 열기" not in body[body.index('class="card id-head"'):body.index('<div class="id-grid">')]


def test_token_header_and_headless_and_fragments_do_not_count(lc, conn):
    a = _mk(conn, "a")
    rid = tracker.add_report(conn, a, "판", 1)
    lc.request("GET", f"/issues/{a}", headers={"X-Watchdog-Token": TOKEN})
    lc.request("GET", f"/issues/{a}/report/{rid}", headers={"User-Agent": "Mozilla/5.0 HeadlessChrome/120"})
    lc.get(f"/issues/{a}/todoline")
    lc.get("/now/next")
    assert _seen(a) is None


def test_script_fetch_following_a_redirect_does_not_count_as_a_view(lc, conn):
    """이슈 #1229 최종 리뷰 I3 — 밀기 지연 실행(web/swipe.js)의 fetch 는 다시 띄우기 거절 302 를 따라 이슈 상세를 GET 한다.
    fetch 는 리다이렉트를 따라가도 `Sec-Fetch-Dest: empty` 라 열람이 아니다. 주소창·링크 이동(`document`)과 패널 틀(`iframe`)은
    열람이고, 머리가 없는 요청(Fetch Metadata 가 안 붙는 주소)도 종전대로 열람이다."""
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "판", 1)
    phone = "Mozilla/5.0 (Linux; Android 14) Mobile Safari/537.36"
    lc.request("GET", f"/issues/{a}?back=now&look=notnext", headers={"User-Agent": phone, "Sec-Fetch-Dest": "empty",
                                                                       "Sec-Fetch-Mode": "cors"})
    rid = tracker.add_report(conn, a, "판 2", 2)
    lc.request("GET", f"/issues/{a}/report/{rid}", headers={"User-Agent": phone, "Sec-Fetch-Dest": "empty"})
    assert _seen(a) is None
    lc.request("GET", f"/issues/{a}", headers={"User-Agent": phone, "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"})
    assert _seen(a) is not None
    b = _mk(conn, "b")
    lc.request("GET", f"/issues/{b}", headers={"User-Agent": phone, "Sec-Fetch-Dest": "iframe"})
    assert _seen(b) is not None
    c = _mk(conn, "c")
    lc.request("GET", f"/issues/{c}", headers={"User-Agent": phone})
    assert _seen(c) is not None


def test_nextline_fragment_route_keeps_landing_report(lc, conn):
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "판", 1)
    na.record_view(conn, a)
    code, body = lc.get(f"/issues/{a}/todoline?seen=none")
    assert code == 200 and "리포트 열기" in body
    code, body = lc.get(f"/issues/{a}/todoline")
    assert "리포트 열기" not in body
    assert lc.get("/issues/999999/todoline")[0] == 404


def test_seen_post_route(lc, conn):
    a = _mk(conn, "a")
    code, loc, body = lc.post(f"/issues/{a}/seen", {"fmt": "json"}, TOKEN)
    j = json.loads(body)
    assert code == 200 and j["ok"] is True and _seen(a) is not None
    # 판의 10초 「되돌리기」가 그대로 보낼 칸과 알림 글(이슈 #20145 판 2 작업 7) — 연 적 없던 이슈라 그 전 값은 빈 글
    assert j["said"] == "봤음으로 적었다" and j["prev"] == "" and j["undo"] == {"undo": "1", "prev": ""}
    code, loc, body = lc.post(f"/issues/{a}/seen", {"fmt": "json", **j["undo"]}, TOKEN)
    assert code == 200 and json.loads(body) == {"ok": True, "said": "안 본 것으로 되돌렸다"} and _seen(a) is None
    lc.post(f"/issues/{a}/seen", {"fmt": "json"}, TOKEN)
    first = _seen(a)
    j = json.loads(lc.post(f"/issues/{a}/seen", {"fmt": "json"}, TOKEN)[2])
    assert j["prev"] == first and j["undo"] == {"undo": "1", "prev": first}     # 되돌리면 그 전 열람 시각으로
    code, loc, _ = lc.post(f"/issues/{a}/seen", {"back": "now"}, TOKEN)
    assert code == 302 and loc == "/issues"
    code, loc, _ = lc.post(f"/issues/{a}/seen", {"back": "flow", "undo": "1", "prev": ""}, TOKEN)     # 판의 폼 길(JS 없음)
    assert code == 302 and loc == "/issues" and _seen(a) is None
    assert lc.post(f"/issues/{a}/seen", {"fmt": "json"}, "wrong")[0] == 403


# ── 열람 조사 결과(이슈 #20145 판 2 작업 7) — 대화 면 GET 은 열람을 적으러 간다. 안 적히는 것은 `tracker.seen_mark` 의 문턱이고
#    의도다(#20060 작업 1 — 새 리포트·확인 요청이 없으면 쓰지 않아 미리 지은 본문을 무효로 만들지 않는다) ──────────────

def test_talk_open_records_view_when_report_is_newer(lc, conn):
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "1차 구현", 1)
    assert lc.get(f"/issues/{a}/talk")[0] == 200
    assert _seen(a) is not None


def test_talk_open_keeps_old_seen_without_newer_report(lc, conn):
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "1차 구현", 1, at="2026-10-14T09:00:00")
    old = "2026-10-14T10:00:00"                              # 리포트 뒤에 본 적이 있다
    tracker.seen_set(conn, a, na.reader(conn), old)
    assert lc.get(f"/issues/{a}/talk")[0] == 200
    assert _seen(a) == old                                   # 문턱 — 그 뒤 새 리포트가 없으면 안 쓴다
    tracker.add_report(conn, a, "2차 구현", 1, at="2026-10-14T11:00:00")
    lc.get(f"/issues/{a}/talk")
    assert _seen(a) > old                                    # 새 리포트가 나오면 대화를 연 것이 열람이다


def test_talk_flow_fragment_does_not_record_view(lc, conn):
    a = _mk(conn, "a")
    tracker.add_report(conn, a, "1차 구현", 1)
    assert lc.get(f"/issues/{a}/talk/flow")[0] == 200
    assert _seen(a) is None


def test_root_toast_after_retry(lc):
    """머지 실패 행의 재시도 뒤 착지는 이슈 화면(차례별)의 토스트다(#20145 판 2 — 옛 `/?nx=` 도 302 로 그리 간다)."""
    code, body = lc.get("/issues?nx=retry")
    assert code == 200 and '<div class="toast">머지 큐에 다시 올렸다</div>' in body and 'data-pane="list"' in body
    assert '<div class="toast">머지 큐에 다시 올렸다</div>' in lc.get("/?nx=retry")[1]     # 302 를 따라간 착지
    # 리뷰 I2(b) — 「제안대로」가 받아지지 않은 표식(JS 없이 폼으로 보냈을 때 보이는 토스트)
    code, body = lc.get("/issues?nx=refused")
    assert code == 200 and '<div class="toast">받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다</div>' in body
    code, body = lc.get("/issues?nx=%3Cscript%3E")
    assert code == 200 and '<div class="toast">' not in body and "%3Cscript" not in body


# ── 이슈 #1487 덩이 2 — 머리 줄 「띄울 차례」·산 세션·경고 줄·실패 줄·한 번 설명·옵션 접이 ─────────────────────

import time as _time  # noqa: E402

import issues  # noqa: E402
import preflight  # noqa: E402
import sessguard  # noqa: E402
from helpers import write_session  # noqa: E402

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture
def alive(monkeypatch):
    """산 pid 표 — `sessguard.proc_start` 가 읽는다. 닿지 않는 자원은 기본으로 「자원 없음」(재지 않는다)."""
    table = {}
    monkeypatch.setattr(sessguard, "proc_start", table.get)
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [])
    monkeypatch.setattr(preflight, "probe", lambda res, **kw: pytest.fail("그릴 때 재지 않는다"))
    nv._UNREACH.clear()
    return table


def _live(conn, alive, iid, *, status="idle", mins=12, sid=SID_A, pid=4242, add_row=True):
    if add_row:
        tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    path = write_session(sessguard.root(), sid, pid=pid, status=status)
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    d["statusUpdatedAt"] = int(_time.time() * 1000) - mins * 60000 - 5000
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f)
    alive[pid] = "100"


def _head(conn, iid, **kw):
    line, fold, _out = nv.render_head_for(conn, iid, token="T", **kw)
    return line, fold


def _forms(h):
    return re.findall(r'<form class="nw-f" action="([^"]+)" method="post"([^>]*)>(.*?)</form>', h, re.S)


def _hidden(form_html):
    return dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', form_html))


def _first(h):
    """결론 첫 문장."""
    return re.search(r'<span class="dg-f">(.*?)</span>', h).group(1)


def _second(h):
    m = re.search(r'<span class="dg-s">(.*?)</span>', h)
    return m.group(1) if m else ""


def _launch_forms(h):
    return [(a, at, body) for a, at, body in _forms(h) if "data-launch" in at]


def test_first_launch_line_option_line_and_hidden_fields_equal_manual_opts(conn, alive):
    """회차 없음·산 세션 없음·열림 — 「대기 — 아직 안 띄웠다」 + 까닭(출처) + 옵션 줄, 채운 「띄우기」.
    단추 숨은 칸은 `manual_launch_opts` 그대로다(결정 3·18)."""
    tracker.setting_set(conn, "launch.effort", "high")
    tracker.setting_set(conn, "launch.ctx_max", "30")
    tracker.setting_set(conn, "launch.skip_perms", "1")
    tracker.setting_set(conn, "launch.notify", "1")
    a = tracker.create(conn, "첫 이슈", size="M", src=("cli", "issue-new", "808bf4c3"))
    line, fold = _head(conn, a)
    assert 'id="launch" tabindex="-1"' in line and 'data-kind="launch"' in line
    assert _first(line) == "대기 — 아직 안 띄웠다"
    assert _second(line).startswith("대화 세션 808bf4c3 이 ") and _second(line).endswith("에 등록했다") and 'class="why"' not in line
    assert ('<span class="when-closed">opus · high · 컨텍스트 30% · 머지 전 확인 · 폰 알림 · <b class="danger">권한 확인 생략</b> — '
            '설정 기본값</span><span class="when-open" hidden>아래 칸의 값으로 띄운다</span>') in line
    (action, attrs, body), = _launch_forms(line)
    o = issues.manual_launch_opts(conn, a)
    assert action == f"/issues/{a}/session" and 'data-round="1"' in attrs
    assert _hidden(body) == {"token": "T", "model": o["model"], "effort": o["effort"], "ctx_max": str(o["ctx_max"]),
                             "skip_perms": "1", "notify": "1", "perm_mode": "-", "mode": o["mode"], "prompt": "",
                             "prompt_base": "", "quick": "1", "pf_seen": "", "back": ""}
    assert re.findall(r'class="(btn[^"]*)"', line) == ["btn sm", "btn sm ghost nx-b"] and "> 띄우기</button>" in line
    assert "restart_alt" not in line and "stop_first" not in line
    # 접이 — 같은 옵션이 처음 값, 한 번 누름(quick)과 그린 경고 종류, 판부터 짜기
    assert fold.startswith('<details class="lfold">') and "옵션 바꿔 띄우기" in fold and "expand_more" in fold
    assert '<option value="high" selected>' in fold and '<option value="30" selected>' in fold
    assert 'name="skip_perms" value="1" checked' in fold and 'name="notify" value="1" checked' in fold
    assert 'name="quick" value="1"' in fold and "이 옵션으로 띄우기" in fold and "멈추고" not in fold
    assert f'action="/issues/{a}/milestone-launch"' in fold and "판부터 짜기(지금은 안 띄움)" in fold


def test_first_launch_new_number_follow_up_mark_reason(conn, alive):
    """위 + 사람이 띄울 판(새 번호 후속) — 표식 줄이 까닭 자리에 선다(결정 22)."""
    p = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, p, "s", "", "0d544bc7")
    k = tracker.create(conn, "후속", size="M", parent_id=p, tags=tracker.NO_LAUNCH_TAG,
                       src=("child", f"#{p} 인계 후속", "0d544bc7"))
    line, _fold = _head(conn, k)
    assert _first(line) == "사람이 띄울 판 — 넘긴 세션이 띄우지 말라고 했다"
    why = _second(line)
    assert why.startswith(f"#{p} 의 1회차 세션(0d544bc7)이 ")
    assert why.endswith("에 인계 후속으로 등록하며 자동으로 띄우지 말라고 했다. 띄우면 이 표시는 떨어진다")
    assert "> 띄우기</button>" in line


@pytest.mark.parametrize("later", ["", "잔여"])
def test_mark_reason_tells_a_failed_launch_from_a_session_that_said_no(conn, alive, monkeypatch, later):
    """승인 대기열이 띄우다 실패해도 같은 표식이 선다(이슈 #20018) — 그때 「넘긴 세션이 띄우지 말라고 했다」는 거짓이다.
    나중에 세션이 `--no-launch` 로 넘겼으면 그 세션 말이다."""
    tracker.set_src("web", "판정 칸")
    a = tracker.create(conn, "승인됨", size="S", owner="claude")
    tracker.clear_src()
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launch-blocked: 프리플라이트 실패 — 파일이 없다")
    issues.launch_ready_now(conn, a, "t")
    if later:
        tracker.add_log(conn, a, "[잔여] 회신 초안", src=("cli", "issue-followup", "aaaaaaaa"))
    line = _head(conn, a)[0]
    if later:
        assert "남은 일 「회신 초안」을 넘기며 자동으로 띄우지 말라고 했다" in line and "띄우다 실패" not in line
    else:
        # 까닭은 마지막 기록의 원문이 말한다 — 줄 글이 같은 말을 또 하지 않는다
        assert _first(line) == "띄울 차례 — 자동 발사가 막혀 한 번도 안 돌았다" and "말라고" not in line and 'class="why"' not in line
        assert "launch-blocked: 프리플라이트 실패 — 파일이 없다" in line[line.index('class="dg-rec"'):line.index('class="dg-chg"')]


def test_unreach_pending_then_measured_by_the_fragment_and_cached(conn, alive, monkeypatch):
    """위 + 자원 확인 중 → 조각이 늦게 재 경고 줄, 120초 캐시, 「다시 재기」는 캐시를 건너뛴다(결정 6·28)."""
    res = [{"kind": "tcp", "label": "code.claude.com:443", "host": "code.claude.com", "port": 443}]
    monkeypatch.setattr(preflight, "extract_resources", lambda body: res if body else [])
    a = tracker.create(conn, "자원 있음", size="M", body="code.claude.com:443 에 닿아야 한다")
    line, fold = _head(conn, a)
    assert '<p class="pend">본문 자원 1건 확인 중</p>' in line and "> 띄우기</button>" in line
    assert f'data-frag="/issues/{a}/todoline?seen=none"' in line
    assert _hidden(_launch_forms(line)[0][2])["pf_seen"] == ""
    calls = []

    def probe(r, **kw):
        calls.append(1)
        return [{"label": "code.claude.com:443", "ok": False, "detail": "연결 거부"}]
    monkeypatch.setattr(preflight, "probe", probe)
    frag = nv.render_line_for(conn, a, token="T", measure=True)
    assert calls == [1] and "data-frag" not in frag and "확인 중" not in frag
    assert ("본문 자원 1건에 지금 닿지 않는다 — code.claude.com:443: 연결 거부. 이대로 띄우면 세션이 같은 벽에서 멈출 수 "
            "있다") in frag and '<p class="warnrow">' in frag and ">경고</b>" in frag
    assert "> 그래도 띄우기</button>" in frag and _hidden(_launch_forms(frag)[0][2])["pf_seen"] == "unreach"
    assert f'href="/issues/{a}?fresh=1#launch"' in frag and f'data-remeasure="/issues/{a}/todoline?seen=none&amp;fresh=1"' in frag
    # 캐시 안에서는 그릴 때 바로 선다(재지 않는다) — 접이 칸도 그린 종류를 싣는다
    line, fold = _head(conn, a)
    assert calls == [1] and "그래도 띄우기" in line and "data-frag" not in line and 'value="unreach"' in fold
    # 「다시 재기」(fresh) — 캐시를 건너뛰어 다시 「확인 중」이고 조각 주소가 fresh 를 싣는다
    line, _fold = _head(conn, a, fresh=True)
    assert "본문 자원 1건 확인 중" in line and f'data-frag="/issues/{a}/todoline?seen=none&amp;fresh=1"' in line
    nv.render_line_for(conn, a, token="T", measure=True, fresh=True)
    assert calls == [1, 1]
    # 120초가 지나면 캐시는 없는 것이다
    k = nv._key(a, tracker.get(conn, a)["body"])
    nv._UNREACH[k] = (nv._UNREACH[k][0] - nv.UNREACH_TTL_S - 1, nv._UNREACH[k][1])
    assert "확인 중" in _head(conn, a)[0]


def test_issue_without_resources_has_no_pending_line(conn, alive):
    a = tracker.create(conn, "자원 없음", size="M", body="그냥 글")
    line, _f = _head(conn, a)
    assert "확인 중" not in line and "data-frag" not in line


def test_blocked_warning_line_links_the_blocker_and_says_anyway(conn, alive):
    """위 + 경고(선행 미완) — 「그래도 띄우기」, 선행 번호는 링크, `pf_seen` 은 그린 종류."""
    b = tracker.create(conn, "선행", size="M")
    a = tracker.create(conn, "뒤", size="M")
    tracker.add_dep(conn, a, b)
    line, fold = _head(conn, a)
    assert (f'선행 <a href="/issues/{b}">#{b}</a> 이 아직 안 끝났다(열림) — 띄우면 세션이 걸린 부분을 건너뛰고 보고한다'
            in line)
    assert "> 그래도 띄우기</button>" in line and re.findall(r'class="(btn[^"]*)"', line) == ["btn sm"]
    assert _hidden(_launch_forms(line)[0][2])["pf_seen"] == "blocked" and 'name="pf_seen" value="blocked"' in fold
    assert "다시 재기" not in line


def test_no_unsplit_warning_for_a_multi_pan_milestone_issue(conn, alive):
    """판수 3·자식 없는 이정표 이슈 — 판 장부는 한 이슈에서 판마다 머지로 잇는다(이슈 #1779). 분할 권유 경고 행도,
    「분할 실행」 링크도, `/split` 링크도 없고 `pf_seen` 은 비었다."""
    a = tracker.create(conn, "판 셋", size="L",
                       body=issues.apply_milestone("본문", "크기: L\n판수: 3\n\n### 판 1/3 — 가\n### 판 2/3 — 나\n### 판 3/3 — 다"))
    tracker.update(conn, a, sessions=3)
    line, fold = _head(conn, a)
    assert "분할" not in line and f"/issues/{a}/split" not in line and 'class="warnrow"' not in line
    assert _hidden(_launch_forms(line)[0][2])["pf_seen"] == "" and 'name="pf_seen" value=""' in fold


def test_in_progress_issue_whose_round_ended_is_due_not_stalled(conn, alive):
    """회차가 보통으로 끝난 진행 이슈 — 「멈춤」이 아니라 「띄울 차례 · N회차 끝남」이다(결정 20018.5). 단추는 「다시 띄우기」 한 번 누름이고
    상세에서 누른 것은 이슈 목록(`now`)으로 가지 않는다(이슈 #1487 대응표)."""
    a = tracker.create(conn, "끝난 회차", size="M")
    tracker.add_session(conn, a, "s1", "", "a0000001")
    tracker.update(conn, a, state="doing")
    line, fold = _head(conn, a)
    assert _first(line) == "띄울 차례 · 1회차 끝남" and _second(line) == "2회차를 띄울 차례다" and "멈춤" not in line
    (action, _at, body), = _launch_forms(line)
    assert action == f"/issues/{a}/session" and _hidden(body)["back"] == "" and _hidden(body)["quick"] == "1"
    assert re.findall(r'class="(btn[^"]*)"', line) == ["btn sm", "btn sm ghost nx-b"] and "> 다시 띄우기</button>" in line and fold


def test_ended_round_with_the_mark_uses_the_mark_reason(conn, alive):
    """끝난 회차 + 사람이 띄울 판 — 둘째 문장이 표식의 까닭이고 채운 「다시 띄우기」(결정 11·22). 같은 말이 줄 글에 또 서지 않는다."""
    a = tracker.create(conn, "넘긴 판", size="M", tags=tracker.NO_LAUNCH_TAG)
    tracker.add_session(conn, a, "s1", "", "abcd1234")
    tracker.update(conn, a, state="doing")
    tracker.add_log(conn, a, "[잔여] 회신 초안", src=("cli", "issue-followup", "abcd1234"))
    line, _f = _head(conn, a)
    assert _first(line) == "사람이 띄울 판 — 넘긴 세션이 띄우지 말라고 했다"
    assert _second(line).startswith("1회차 세션이 ") and "남은 일 「회신 초안」을 넘기며" in _second(line)
    assert 'class="why"' not in line and "> 다시 띄우기</button>" in line


def test_ended_open_round_with_sessions_and_auto_miss_reason(conn, alive):
    """열림 · 회차 있음 · 산 세션 없음인데 자동 길이 못 띄웠다 — 「띄울 차례 · N회차 끝남」, 채운 「다시 띄우기」.
    까닭은 막힌 기록의 원문이다(시안 판단 22)."""
    a = tracker.create(conn, "끝난 회차", size="M")
    tracker.add_session(conn, a, "s1", "", "a0000001")
    conn.execute("UPDATE issue_session SET created='2026-10-12T09:00:00' WHERE issue_id=?", (a,))
    conn.commit()
    tracker.add_log(conn, a, "[프리플라이트 차단] x: no route — 원인을 고친 뒤 관제소에서 발사")
    line, fold = _head(conn, a)
    assert _first(line) == "띄울 차례 · 1회차 끝남" and "1회차 세션(a0000001) · 10-12 09:00 시작" in line and "멈춤" not in line
    assert "[프리플라이트 차단] x: no route" in line[line.index('class="dg-rec"'):line.index('class="dg-chg"')] and line.count('class="why"') == 0
    assert "> 다시 띄우기</button>" in line and 'data-round="2"' in line and fold
    # 그보다 오래된 로그는 까닭이 아니다
    b = tracker.create(conn, "로그가 먼저", size="M")
    tracker.add_log(conn, b, "[프리플라이트 차단] 옛 일")
    conn.execute("UPDATE issue_log SET at='2026-10-01T00:00:00' WHERE issue_id=?", (b,))
    tracker.add_session(conn, b, "s1", "", "b0000001")
    conn.commit()
    assert '<p class="why">' not in _head(conn, b)[0]


def test_hold_line_offers_to_release_it(conn, alive):
    a = tracker.create(conn, "보류", size="M")
    tracker.update(conn, a, state="hold")
    line, fold = _head(conn, a)
    assert _first(line).startswith("보류 — ") and not _launch_forms(line) and fold.startswith('<details class="lfold"')
    (action, attrs, body), = _forms(line)
    assert action == f"/issues/{a}/state" and 'data-dg-do="unhold"' in attrs and "보류 풀기" in body
    assert _hidden(body) == {"token": "T", "state": "open", "was": "hold", "back": "/issues"}
    assert 'class="btn sm ghost nx-b"' in body                     # 일부러 한 일이라 테두리 단추다(시안 5절)


def test_doing_with_a_resume_wait_tag_says_it_comes_back_by_itself(conn, alive):
    a = tracker.create(conn, "머지 기다림", size="M")
    tracker.add_session(conn, a, "s1", "", "a0000001")
    tracker.update(conn, a, state="doing", tags="wait:merge")
    line, fold = _head(conn, a)
    assert "머지가 들어가는 대로" in line and "<form" not in line and fold


def test_idle_live_session_line_stop_button_and_stop_fold(conn, alive):
    """쉬는 중(물음 없음) — 「쉬는 중 — N회차 세션(bg)이 턴을 끝내고 기다린다」와 마지막 움직임 + 「다시 띄우면 N+1회차: …」, 「대화 열기」와
    테두리 빨강 「멈추고 다시 띄우기」(`stop_first=1`), 접이는 「멈추고 이 옵션으로 띄우기」(결정 7)."""
    a = tracker.create(conn, "쉬는 세션", size="M")
    _live(conn, alive, a, status="idle", mins=12)
    line, fold = _head(conn, a)
    assert _first(line) == "쉬는 중 — 1회차 세션(aaaaaaaa)이 턴을 끝내고 기다린다" and _second(line) == "마지막 움직임 12분 전"
    assert 'data-kind="run"' in line
    assert '<span class="when-closed">다시 띄우면 2회차: ' in line and "대화 열기" in line
    (action, attrs, body), = _launch_forms(line)
    assert _hidden(body)["stop_first"] == "1" and _hidden(body)["quick"] == "1"
    assert 'data-stop-first="1"' in attrs and 'data-bg8="aaaaaaaa"' in attrs and 'data-cur-round="1"' in attrs
    assert 'data-round="2"' in attrs and 'data-nolaunch="0"' in attrs and "data-next-opts=" in attrs
    assert "onsubmit=\"return confirm(" in attrs and "1회차 세션(aaaaaaaa)을 멈추고 2회차를 띄울까?" in attrs
    assert "지금 쉬는 중이고 남긴 물음이 없다" in attrs
    assert 'class="btn sm ghost nx-b risk"' in line and "restart_alt" in line and "멈추고 다시 띄우기" in line
    assert 'name="stop_first" value="1"' in fold and "멈추고 이 옵션으로 띄우기" in fold and "risk" in fold
    assert "이 옵션으로 띄우기</button>" in fold and "play_arrow</span> 이 옵션으로" not in fold


def test_idle_live_session_with_the_mark_shows_the_mark(conn, alive):
    """쉬는 중 + 사람이 띄울 판(같은 이슈 이어붙이기) — 표식 까닭 줄이 서고 확인 첫 문장이 바뀐다."""
    a = tracker.create(conn, "이어붙이기", size="M", tags=tracker.NO_LAUNCH_TAG)
    _live(conn, alive, a, status="idle", mins=4)
    tracker.add_log(conn, a, "[잔여] 회신 초안 고치기", src=("cli", "issue-followup", "aaaaaaaa"))
    line, _fold = _head(conn, a)
    assert _first(line).startswith("쉬는 중 — ")
    why = re.search(r'<p class="why">(.*?)</p>', line).group(1)
    assert why.startswith("사람이 띄울 판 — 1회차 세션이 ") and "에 남은 일 「회신 초안 고치기」을 넘기며" in why
    assert why.endswith("자동으로 띄우지 말라고 했다. 띄우면 이 표시는 떨어진다")
    attrs = _launch_forms(line)[0][1]
    assert 'data-nolaunch="1"' in attrs and "이 세션은 남은 일을 넘기고 쉬는 중이다." in attrs


def test_busy_live_session_line_has_only_the_talk_button_and_no_fold(conn, alive):
    a = tracker.create(conn, "일하는 세션", size="M")
    _live(conn, alive, a, status="busy", mins=1)
    line, fold = _head(conn, a)
    assert _first(line) == "도는 중 — 1회차 세션(aaaaaaaa)이 일한다" and _second(line) == "마지막 움직임 1분 전" and "대화 열기" in line
    assert "<form" not in line and fold == "" and "세션이 돌고 있다" not in line
    # `shell`·`waiting` 도 일하는 중이다(계획 빈칸 2)
    for st in ("shell", "waiting", ""):
        b = tracker.create(conn, f"상태 {st}", size="M")
        sid = f"cccccc{len(st):02d}-1111-4222-8333-944455556666"
        _live(conn, alive, b, status=st, mins=0, sid=sid, pid=5000 + len(st))
        h = _head(conn, b)[0]
        assert _first(h).startswith("도는 중 — ") and _second(h) == "마지막 움직임 방금"


def test_look_busy_says_restarted_and_the_cannot_row(conn, alive):
    a = tracker.create(conn, "다시 시작", size="M")
    _live(conn, alive, a, status="busy", mins=3)
    line, fold = _head(conn, a, look="busy")
    assert _first(line).startswith("도는 중 — ") and 'role="alert"' in line
    assert ('<p class="errrow"><span class="msr" aria-hidden="true">report_problem</span><span><b>못 함</b> '
            '<span class="t">멈추고 다시 띄우기를 하지 못했다 — 누르는 사이 일을 다시 시작해 멈추지 않았고, 아무것도 띄우지 '
            '않았다</span></span></p>') in line and fold == ""


def test_registry_failure_says_unknown_with_the_fold(conn, alive):
    a = tracker.create(conn, "등록부 못 읽음", size="M")
    line, fold = _head(conn, a, registry=(None, "/x: 없음"))
    assert _first(line) == "모른다 — 세션이 살았는지 못 읽었다" and "<form" not in line and fold
    assert '<details class="dg-d" data-fresh-ok open>' in line and "data-dg-again" in line and "/x: 없음" in line


@pytest.mark.parametrize("text", [
    "[띄우기 실패] 띄우기를 확정하지 못했다 — ssh 20초 · 떠 있을 수도 있다",
    "[띄웠는지 모름] w1: 보낸 뒤에 끊겼다. 됐는지 모른다",
    "[띄웠는지 모름] w1: 답이 없다 — 그 PC 에 이 이슈의 세션이 있는지 본 뒤 다시 띄워라",
])
def test_fail_line_says_unknown_launch_once(conn, alive, text):
    """띄웠는지 모르는 줄은 「그래도 띄우기」로 낮추고 「확정하지 못했다」를 한 번만 말한다 — 머리 「띄웠는지 모름」(첫 누름과 정산)도 읽는다."""
    a = tracker.create(conn, "모름", size="M")
    tracker.add_log(conn, a, text)
    line, _f = _head(conn, a)
    assert _errrow(line).count("확정하지 못했다") == 1 and "> 그래도 띄우기</button>" in line
    assert (">모름</b>" if text.startswith(issues.LAUNCH_UNSURE_HEAD) else ">실패</b>") in line
    assert 'href="/sessions?view=rounds">세션 목록</a>에서 먼저 본다' in line


@pytest.mark.parametrize("said", ["[안 떴음 확인] w1 에 물어보니 띄우지 않았다 — 다시 띄우면 된다", "[늦게 확인] 떴는지 모르던 세션 a 이 w1 에 떴다"])
def test_settled_unknown_leaves_the_head_and_a_new_one_returns(conn, alive, said):
    a = tracker.create(conn, "모름", size="M")
    tracker.add_log(conn, a, "[띄웠는지 모름] w1: 보낸 뒤에 끊겼다. 됐는지 모른다")
    tracker.add_log(conn, a, said)
    line, _f = _head(conn, a)
    assert "확정하지 못했다" not in line and "그래도" not in line
    tracker.add_log(conn, a, "[띄웠는지 모름] w1: 또 끊겼다")
    line, _f = _head(conn, a)
    assert "확정하지 못했다" in line and "그래도 띄우기" in line


def test_fail_line_says_not_launched_once(conn, alive):
    a = tracker.create(conn, "실패", size="M")
    tracker.add_log(conn, a, f"{issues.LAUNCH_FAIL_HEAD} 띄우지 못했다(rc=1) — ssh: refused")
    line, _f = _head(conn, a)
    assert _errrow(line).count("띄우지 못했다") == 1 and "rc=1" in _errrow(line)


@pytest.mark.parametrize("tail,maybe", [(" · 떠 있을 수도 있다", True), ("", False)])
def test_fail_line_after_the_last_session_row(conn, alive, tail, maybe):
    """띄우기 실패 기록 — 「띄울 차례」 줄 + 실패 줄. 떠 있을 수도 있으면 테두리 「그래도 띄우기」(결정 19)."""
    a = tracker.create(conn, "실패", size="M")
    tracker.add_log(conn, a, f"{issues.LAUNCH_FAIL_HEAD} 실행기 응답이 20초를 넘었다{tail}")
    line, _f = _head(conn, a)
    assert _first(line) == "대기 — 아직 안 띄웠다" and '<p class="errrow">' in line and ">실패</b>" in line
    assert 'role="alert"' in line and "실행기 응답이 20초를 넘었다" in line
    if maybe:
        assert "띄우기를 확정하지 못했다" in line and 'href="/sessions?view=rounds">세션 목록</a>에서 먼저 본다' in line
        assert "> 그래도 띄우기</button>" in line and 'class="btn sm ghost nx-b"' in line
        assert "떠 있을 수도 있다" not in _txt(line).split("확정하지 못했다")[1].split("세션이")[0]
    else:
        assert "띄우지 못했다" in line and "세션 목록" not in line
        assert "> 띄우기</button>" in line and re.findall(r'class="(btn[^"]*)"', line) == ["btn sm", "btn sm ghost nx-b"]


def test_fail_line_disappears_after_a_newer_session_row(conn, alive):
    a = tracker.create(conn, "실패 뒤 성공", size="M")
    tracker.add_log(conn, a, f"{issues.LAUNCH_FAIL_HEAD} 옛 실패")
    conn.execute("UPDATE issue_log SET at='2026-10-01T00:00:00' WHERE issue_id=?", (a,))
    conn.commit()
    tracker.add_session(conn, a, "s1", "", "a0000001")
    assert "errrow" not in _head(conn, a)[0]


@pytest.mark.parametrize("look,text", [
    ("notnext", "다른 화면에서 누른 띄우기는 이 판이 그 자리에서 띄울 판이 아니라 띄우지 않았다 — 아래 단추로 띄운다"),
    ("lease", "앞 세대에서 다음 세대로 넘기는 중이라 띄우지 않았다 — 넘김이 끝나면 다시 누른다"),
    ("pf", "아래 경고를 먼저 보이려고 띄우지 않았다 — 보고 다시 누른다"),
    ("live", "이 이슈에 산 세션이 있어 띄우지 않았다"),
    ("stopfail", "쉬는 세션을 멈추지 못해 띄우지 않았다"),
])
def test_look_line_once(conn, alive, look, text):
    """한 번 설명(결정 19 첫째) — 그 상태의 줄 + 한 줄. 쿼리에서만 오고 저장하지 않는다(새로 그리면 없다)."""
    a = tracker.create(conn, "돌아온 띄우기", size="M")
    line, _f = _head(conn, a, look=look)
    assert f'<p class="why look">{text}</p>' in line and _first(line) == "대기 — 아직 안 띄웠다"
    assert "why look" not in _head(conn, a)[0]
    assert "why look" not in _head(conn, a, look="bogus")[0]


def test_look_regerr_and_stopfail_re_read_the_reason(conn, alive):
    a = tracker.create(conn, "사유 다시 읽기", size="M")
    line, _f = _head(conn, a, look="regerr", registry=(None, "/x/sessions: 권한 없음"))
    assert "세션이 살았는지 못 물어봐 띄우지 않았다 — /x/sessions: 권한 없음" in line
    b = tracker.create(conn, "못 멈춤", size="M")
    _live(conn, alive, b, status="idle", mins=2)
    line, _f = _head(conn, b, look="stopfail")
    assert "쉬는 세션을 멈추지 못해 띄우지 않았다 — 1회차 세션(aaaaaaaa)이 아직 쉬는 중" in line


def test_look_pf_draws_warnings_even_under_another_branch(conn, alive):
    """접이만 있는 갈래(닫힌 이슈)는 평소 경고 줄을 안 그리고, `look=pf` 로 돌아오면 그린다 — 접이 칸이 그 종류를 싣는다."""
    b = tracker.create(conn, "선행", size="M")
    a = tracker.create(conn, "닫힌 뒤", size="M")
    tracker.add_dep(conn, a, b)
    tracker.update(conn, a, state="done")
    line, fold = _head(conn, a)
    assert _first(line).startswith("끝남 · ") and "warnrow" not in line and 'name="pf_seen" value=""' in fold
    line, fold = _head(conn, a, look="pf")
    assert "warnrow" in line and 'name="pf_seen" value="blocked"' in fold


def test_closed_issue_has_the_fold_only(conn, alive):
    a = tracker.create(conn, "닫힘", size="M")
    tracker.update(conn, a, state="done")
    line, fold = _head(conn, a)
    assert _first(line).startswith("끝남 · ") and "<form" not in line and "이 옵션으로 띄우기" in fold


def test_coordinator_issue_has_no_launch_and_its_form_in_the_fold(conn, alive):
    a = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    line, fold = _head(conn, a)
    assert "data-launch" not in line and "띄우기" not in line and "지금 할 일 없음" in line
    assert fold.startswith('<details class="lfold" data-coord>') and "이슈 조정자 부르기" in fold
    assert 'name="quick"' not in fold and 'name="mode"' not in fold


def test_ask_branch_keeps_its_main_action_and_the_fold_stops_a_resting_session(conn, alive):
    """답 기다림 등 #1327 갈래는 주 동작 그대로이고, 접이는 산 세션이 쉬는 중이면 멈추고 띄운다."""
    a = tracker.create(conn, "결정 이슈", size="M")
    tracker.add_decision(conn, a, title="고를 것", body="b")
    _live(conn, alive, a, status="idle", mins=3)
    line, fold = _head(conn, a)
    assert "결정 1건이 답을 기다린다" in line and "답하기" in line and "data-launch" not in line
    assert 'name="stop_first" value="1"' in fold and "멈추고 이 옵션으로 띄우기" in fold


def test_detail_page_places_the_fold_outside_the_line_and_names_rounds(conn, alive):
    """쉬는 세션이 있으면 접이는 `nx-line` 밖, 머리 카드 안, 줄 바로 다음(조각 다시 받기가 줄을 통째 바꾼다). 세션 칸: 「N회차 · 」 이름,
    산 세션 알약은 등록부 말(결정 21). 작성칸에는 발사 폼이 없고, 세션이 있으면 그 위에 대화 면 줄(이슈 #2245 — 「산 세션이
    없다」 안내는 대화 면 바닥 칸 잠금이 맡는다)."""
    a = tracker.create(conn, "상세", size="M")
    tracker.add_session(conn, a, "옛 회차", "", "a0000001", skip_perms=1)
    conn.execute("UPDATE issue_session SET created='2026-10-01T09:00:00' WHERE issue_id=?", (a,))
    conn.commit()
    _live(conn, alive, a, status="idle", mins=5)
    code, h = issues.render_issue_detail("T", a)
    assert code == 200
    head = h[h.index('class="card id-head"'):h.index('<div class="id-grid">')]
    ls, fs = head.index('<div class="nx-line'), head.index('<details class="lfold"')
    line = head[ls:fs]
    assert ls < fs and "lfold" not in line and line.endswith('</div><div data-rk-part="rc"></div>')
    assert h.count('id="launch"') == 1 and h.count('<details class="lfold"') == 1
    assert _first(line).startswith("쉬는 중 — 2회차 세션(aaaaaaaa)이")
    assert ">2회차 · lbl<" in h and ">1회차 · 옛 회차<" in h
    assert '<span class="pill idle">쉬는 중</span>' in h
    assert '· <b class="danger">권한 확인 생략</b>' in h and "⚠권한생략" not in h
    assert "새 세션 발사" not in h and "산 세션이 없다 — 위 「띄우기」" not in h and "대화 열기" in h


def test_detail_page_look_query_is_drawn_once(conn, alive):
    a = tracker.create(conn, "look", size="M")
    _c, h = issues.render_issue_detail("T", a, look="notnext")
    assert "이 판이 그 자리에서 띄울 판이 아니라 띄우지 않았다" in h
    _c, h = issues.render_issue_detail("T", a, look="<script>")
    assert "why look" not in h and "&lt;script" not in h


def test_line_fragment_route_measures_and_honours_fresh(lc, conn, monkeypatch):
    """조각 길 `GET /issues/N/todoline?fresh=1&look=pf` — 닿지 않는 자원을 재고(캐시 건너뜀) 한 번 설명을 잇는다."""
    res = [{"kind": "tcp", "label": "h:1", "host": "h", "port": 1}]
    monkeypatch.setattr(preflight, "extract_resources", lambda body: res if body else [])
    calls = []
    monkeypatch.setattr(preflight, "probe", lambda r, **kw: calls.append(1) or [{"label": "h:1", "ok": True,
                                                                                 "detail": ""}])
    nv._UNREACH.clear()
    a = _mk(conn, "조각", body="h:1")
    for q in ("", "&fresh=1"):
        code, body = lc.get(f"/issues/{a}/todoline?seen=none{q}&look=pf")
        assert code == 200 and 'id="launch"' in body and "확인 중" not in body
        assert "아래 경고를 먼저 보이려고 띄우지 않았다" in body
    assert calls == [1, 1]


# ── 이슈 #1537 — 계획 승인 뒤 턴을 끝낸 설계 회차 ─────────────────────────────────────────────────────

import sessionlist  # noqa: E402
import transcript  # noqa: E402

_PLAN_ID = "toolu_plan1"


def _plan_rows(result=None, *, is_error=False, tail_text="설계까지 마쳤고, 계획은 승인을 받았습니다."):
    """설계 회차의 대화 기록 꼬리 — ExitPlanMode 호출, (있으면) 그 결과, 턴 끝 보고."""
    rows = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": _PLAN_ID, "name": "ExitPlanMode", "input": {"plan": "p"}}]}}]
    if result is not None:
        rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": _PLAN_ID, "content": result, "is_error": is_error}]}})
        rows.append({"type": "assistant", "message": {"content": [{"type": "text", "text": tail_text}]}})
    return rows


APPROVED = "User has approved your plan. You can now start coding."


def test_plan_approved_reads_the_last_exit_plan_mode_result():
    assert transcript.plan_approved(_plan_rows(APPROVED)) is True
    assert transcript.plan_approved(_plan_rows([{"type": "text", "text": APPROVED}])) is True    # 목록 꼴 결과
    assert transcript.plan_approved(_plan_rows("The user doesn't want to proceed", is_error=True)) is False
    assert transcript.plan_approved(_plan_rows(None)) is False                                    # 승인 대기
    assert transcript.plan_approved([]) is False
    # 승인 뒤 다시 계획을 내 답을 기다리면 그 마지막 호출이 기준이다
    again = _plan_rows(APPROVED) + [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "toolu_plan2", "name": "ExitPlanMode", "input": {}}]}}]
    assert transcript.plan_approved(again) is False
    # 승인 뒤 다른 도구를 불렀으면(구현 시작·질문 카드·권한 요청) 설계 끝이 아니다(머지 전 리뷰 Important 1)
    card = _plan_rows(APPROVED) + [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "toolu_q", "name": "AskUserQuestion", "input": {}}]}}]
    assert transcript.plan_approved(card) is False
    # 같은 호출을 다시 싣는 api-request-blob 행은 대화 행이 아니라 세지 않는다(#1217 실측)
    blob = _plan_rows(APPROVED) + [{"type": "api-request-blob", "message": {"content": [
        {"type": "tool_use", "id": _PLAN_ID, "name": "ExitPlanMode", "input": {}}]}}]
    assert transcript.plan_approved(blob) is True


@pytest.fixture
def design(conn, alive, monkeypatch):
    """plan 모드 1회차가 산 채 있는 이슈 — 잡 상태와 대화 기록을 고칠 수 있는 표를 돌려준다."""
    st = {"job": "blocked", "rows": _plan_rows(APPROVED)}
    monkeypatch.setattr(sessionlist, "job_state", lambda bg: {"state": st["job"]} if st["job"] else None)
    monkeypatch.setattr(transcript, "path_for", lambda sid: "/x.jsonl" if sid else None)
    monkeypatch.setattr(transcript, "tail_rows", lambda path, *a, **k: st["rows"])
    a = tracker.create(conn, "설계 판", size="M")
    tracker.add_session(conn, a, "lbl", SID_A, SID_A[:8], perm_mode="plan")
    st["iid"] = a
    return st


def test_design_round_done_line_offers_the_implementation_round(conn, alive, design):
    """승인 뒤 턴을 끝낸 설계 회차(등록부는 쉬는 중이 아님) — 「설계 끝」과 까닭, 「구현 회차 띄우기」(멈추고 띄운다)."""
    _live(conn, alive, design["iid"], status="waiting", mins=4, add_row=False)
    line, fold = _head(conn, design["iid"])
    assert _first(line) == "설계 끝 — 1회차 세션(aaaaaaaa)이 계획 승인을 받고 멈췄다" and _second(line) == "마지막 움직임 4분 전"
    assert "아래 단추가 설계 세션을 멈추고 구현 회차를 띄운다" in line and "일하는 중" not in line
    assert '<span class="when-closed">구현 회차로 2회차: ' in line
    (action, attrs, body), = _launch_forms(line)
    assert _hidden(body)["stop_first"] == "1" and _hidden(body)["quick"] == "1"
    assert "구현 회차 띄우기" in line and 'data-first="설계를 마치고 계획 승인을 받은 채 멈춰 있다."' in attrs
    assert 'name="stop_first" value="1"' in fold and "멈추고 이 옵션으로 띄우기" in fold


def test_design_round_idle_registry_also_reads_as_design_done(conn, alive, design):
    _live(conn, alive, design["iid"], status="idle", mins=2, add_row=False)
    line, _fold = _head(conn, design["iid"])
    assert _first(line).startswith("설계 끝 — ")


@pytest.mark.parametrize("change", ["pending", "rejected", "working", "busy", "not_plan", "older_round", "card_after"])
def test_design_round_line_needs_every_condition(conn, alive, design, change):
    """승인 전·거절·턴 진행 중·등록부 일하는 중·plan 아닌 회차·최신 회차가 아닌 세션이면 지금 갈래 그대로다."""
    a, status = design["iid"], "waiting"
    if change == "pending":
        design["rows"] = _plan_rows(None)
    elif change == "rejected":
        design["rows"] = _plan_rows("no", is_error=True)
    elif change == "working":
        design["job"] = "working"
    elif change == "busy":
        status = "busy"
    elif change == "not_plan":
        conn.execute("UPDATE issue_session SET perm_mode='' WHERE issue_id=?", (a,))
        conn.commit()
    elif change == "card_after":
        design["rows"] = _plan_rows(APPROVED) + [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "toolu_q", "name": "AskUserQuestion", "input": {"questions": []}}]}}]
    elif change == "older_round":
        tracker.add_session(conn, a, "lbl2", "", "bbbbbbbb")
        conn.execute("UPDATE issue_session SET created='2099-01-01T00:00:00' WHERE bg_id='bbbbbbbb'")
        conn.commit()
    _live(conn, alive, a, status=status, mins=3, add_row=False)
    line, fold = _head(conn, a)
    assert "설계 끝" not in line and "구현 회차 띄우기" not in line
    if status != "idle":
        assert not _launch_forms(line) and 'name="stop_first"' not in fold


def test_open_decision_still_wins_over_design_done(conn, alive, design):
    tracker.add_decision(conn, design["iid"], title="고를 것", body="b")
    _live(conn, alive, design["iid"], status="waiting", mins=3, add_row=False)
    line, fold = _head(conn, design["iid"])
    assert "결정 1건이 답을 기다린다" in line and "설계 끝" not in line
    assert 'name="stop_first" value="1"' in fold      # 접이는 그래도 멈추고 띄울 수 있다
    assert "설계를 마치고 계획 승인을 받은 채 멈춰 있다." in fold and "남긴 물음이 없다" not in fold


def test_stop_with_look_stops_a_design_done_session_but_not_a_working_one(conn, alive, design, monkeypatch):
    """한 번 누름의 정지 단계 — 승인 뒤 멈춘 설계 회차는 등록부가 쉬는 중이 아니어도 멈춘다. 판정은 서버가 다시 잰다."""
    a = design["iid"]
    _live(conn, alive, a, status="waiting", mins=3, add_row=False)
    stopped = []

    def fake_stop(bg, **kw):
        stopped.append(bg)
        alive.clear()                       # 레지스트리에서 사라졌다
        return True, "정지 확인"
    monkeypatch.setattr(sessguard, "stop_confirm", fake_stop)
    assert issues._stop_with_look(conn, a) == (True, "", "stopped") and stopped == ["aaaaaaaa"]
    assert any("[정지 후 발사]" in (lg.get("text") or "") for lg in tracker.logs(conn, a))
    # 같은 상태에서 계획이 아직 승인 전이거나, 승인 뒤 질문 카드가 열렸으면 일하는 세션으로 보고 멈추지 않는다
    for rows in (_plan_rows(None), _plan_rows(APPROVED) + [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "toolu_q", "name": "AskUserQuestion", "input": {}}]}}]):
        stopped.clear()
        design["rows"] = rows
        alive[4242] = "100"
        ok, _why, look = issues._stop_with_look(conn, a)
        assert (ok, look, stopped) == (False, "busy", [])


# ── 계보 카드 띄우기 자리 `GET /issues/N/chainact`(이슈 #1964 판단 1·3·4·6·7·8·29·30) ──────────────────────────

import datetime as dt  # noqa: E402

B1_LINE = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음 (자원 복구 후 발사는 관제소에서)"


def _b1(conn, iid):
    """B1 끊김 — 1회차가 사흘 전, 그 뒤 하루 전 발사 막힘 줄, 그 뒤 세션 없음."""
    now = dt.datetime.now()
    tracker.add_session(conn, iid, "t", "", "b0000001")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?",
                 ((now - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S"), iid))
    lid = tracker.add_log(conn, iid, B1_LINE)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", ((now - dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S"), lid))
    conn.commit()


def _unreach(monkeypatch):
    res = [{"kind": "path", "label": "~/.local/state/esqdash/state.json", "path": "/nope"}]
    monkeypatch.setattr(preflight, "extract_resources", lambda body: res if body else [])
    monkeypatch.setattr(preflight, "probe", lambda r, **kw: [{"label": "~/.local/state/esqdash/state.json", "ok": False,
                                                            "detail": "경로 없음"}])


def test_chainact_broken_wait_issue_measures_warnings_and_says_anyway(conn, alive, monkeypatch):
    """#1653 꼴 — 진행·`wait:merge` 인데 B1 끊김. 머리 줄은 wait 갈래라 경고를 안 재지만 카드 조각은 잰다(판단 3).
    경고 줄은 머리 줄과 같은 글에 아이콘이 없고(판단 30), 단추는 「그래도 2회차 띄우기」 테두리 단추 하나, `pf_seen=unreach`."""
    _unreach(monkeypatch)
    a = tracker.create(conn, "esqdash 확장 구현", size="M", body="~/.local/state/esqdash/state.json 을 읽는다")
    tracker.update(conn, a, state="doing", tags="wait:merge")
    _b1(conn, a)
    nv._UNREACH.clear()
    h = nv.render_chainact(conn, a, token="T")
    assert h.startswith('<div class="cs-act">') and h.endswith("</div>")
    assert ('<p class="warnrow"><span><b>경고</b> <span class="t">본문 자원 1건에 지금 닿지 않는다 — '
            '~/.local/state/esqdash/state.json: 경로 없음. 이대로 띄우면 세션이 같은 벽에서 멈출 수 있다</span></span></p>') in h
    assert "msr" not in h.split("<form")[0]                                     # 카드 안 경고 줄에 아이콘 0(판단 30)
    (action, attrs, body), = _launch_forms(h)
    assert action == f"/issues/{a}/session" and 'data-round="2"' in attrs and 'data-pf-seen="unreach"' in attrs
    hid = _hidden(body)
    assert hid["pf_seen"] == "unreach" and hid["quick"] == "1" and hid["back"] == "" and hid["token"] == "T"
    o = issues.manual_launch_opts(conn, a)
    assert {k: hid[k] for k in ("model", "effort", "mode")} == {"model": o["model"], "effort": o["effort"], "mode": o["mode"]}
    assert "stop_first" not in hid                                              # 확인 창 없음(판단 9)
    assert re.findall(r'class="(btn[^"]*)"', h) == ["btn sm ghost nx-b"]        # 테두리 단추 하나(판단 6)
    assert "> 그래도 2회차 띄우기</button>" in h and "play_arrow" in h
    assert "띄우면 보류가 풀린다" not in h
    # 머리 줄도 같은 사슬 판정을 읽어 띄우기 갈래다(이슈 #1969) — 「저절로 이어 뜬다」고 말하지 않는다
    line, _f = _head(conn, a)
    assert "저절로" not in line and _launch_forms(line)


def test_chainact_idle_without_warnings_says_round(conn, alive):
    """대기(첫 회차) — 경고가 없으면 「1회차 띄우기」, `pf_seen` 빈 값(판단 4)."""
    a = tracker.create(conn, "아직 안 띄움", size="M", body="그냥 글")
    h = nv.render_chainact(conn, a, token="T")
    (_a, attrs, body), = _launch_forms(h)
    assert "> 1회차 띄우기</button>" in h and "그래도" not in h and "warnrow" not in h
    assert _hidden(body)["pf_seen"] == "" and 'data-pf-seen=""' in attrs


def test_chainact_hold_shows_visible_note(conn, alive, monkeypatch):
    """보류 중 끊김 — 단추 위 보이는 글 「띄우면 보류가 풀린다」(판단 29). 사람 보류는 끊김보다 앞이라(이슈 #20018) 카드에 띄우기
    자리가 없고, 옛 기계 보류만 여기 선다."""
    _unreach(monkeypatch)
    a = tracker.create(conn, "보류 끊김", size="M", body="~/.local/state/esqdash/state.json")
    tracker.update(conn, a, state="hold")
    _b1(conn, a)
    nv._UNREACH.clear()
    assert nv.render_chainact(conn, a, token="T") == ""
    tracker.add_event(conn, "pan_wait_block", issue_id=a)
    h = nv.render_chainact(conn, a, token="T")
    assert '<p class="cs-note">띄우면 보류가 풀린다</p>' in h
    assert h.index("warnrow") < h.index("cs-note") < h.index("<form")
    assert "> 그래도 2회차 띄우기</button>" in h


def test_chainact_hidden_cases(conn, alive, monkeypatch):
    """판단 2·8 — 끊김·띄울 차례·대기가 아닌 갈래, 산 세션, 조정 이슈, 세션 등록부를 못 읽음, 닫힘이면 빈 글(자리를 걷는다)."""
    run = tracker.create(conn, "도는 중", size="M")
    _live(conn, alive, run, status="busy")
    assert nv.render_chainact(conn, run, token="T") == ""
    waiting = tracker.create(conn, "머지 기다림", size="M")
    tracker.update(conn, waiting, state="doing", tags="wait:merge")
    tracker.add_session(conn, waiting, "t", "", "c0000001")
    assert nv.render_chainact(conn, waiting, token="T") == ""
    done = tracker.create(conn, "닫힘", size="M")
    tracker.update(conn, done, state="done")
    assert nv.render_chainact(conn, done, token="T") == ""
    co = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    assert nv.render_chainact(conn, co, token="T") == ""
    idle = tracker.create(conn, "아직 안 띄움", size="M")
    assert _launch_forms(nv.render_chainact(conn, idle, token="T"))
    assert nv.render_chainact(conn, idle, token="T", registry=(None, "등록부 깨짐")) == ""    # live_unknown
    assert nv.render_chainact(conn, 999999, token="T") is None


def test_chainact_route_and_failure(lc, conn, monkeypatch):
    """조각 길 — 200 + 폼, 없는 이슈 404, 판정이 터지면 500(`web/frag.js` 가 머리 줄 링크를 그린다). POST 는 받지 않는다."""
    a = tracker.create(conn, "아직 안 띄움", size="M", body="그냥 글")
    code, body = lc.get(f"/issues/{a}/chainact")
    assert code == 200 and body.startswith('<div class="cs-act">') and "> 1회차 띄우기</button>" in body
    assert _seen(a) is None                                                      # 조각은 열람으로 세지 않는다
    assert lc.get("/issues/999999/chainact")[0] == 404
    assert lc.post(f"/issues/{a}/chainact", {}, token=TOKEN)[0] == 404
    import chain_state
    monkeypatch.setattr(chain_state, "kind_of", lambda *a_, **k: (_ for _ in ()).throw(RuntimeError("터짐")))
    code, body = nv.render_chainact_fragment("T", a)
    assert code == 500 and "RuntimeError" in body


def test_frag_js_draws_own_fail_link():
    """자리가 `data-fail` 글을 들면 실패 때 경고 상자 대신 그 글을 링크로 그린다(판단 3 「확인하지 못했다 — 머리 줄에서 띄우기」)."""
    import ui
    assert "getAttribute('data-fail')" in ui.FRAG_JS and "data-fail-href" in ui.FRAG_JS


def test_wait_tag_with_b1_broken_head_line_is_launch_not_by_itself(conn, alive):
    """#1653 꼴(이슈 #1969) — 진행·`wait:merge` 인데 사슬 판정이 B1 끊김이면 머리 줄은 「끝나면 저절로 이어 뜬다」가 아니라
    띄우기 갈래다: 「N회차 종료됨 — N+1회차를 띄울 차례」 + 자동 길이 띄우지 못한 까닭 줄 + 단추. 뒤에 세션이 뜨면(끊김이
    풀리면) wait 갈래로 돌아간다."""
    a = tracker.create(conn, "esqdash 확장 구현", size="M")
    tracker.update(conn, a, state="doing", tags="wait:merge,wait:decision")
    _b1(conn, a)
    line, fold = _head(conn, a)
    assert "저절로" not in line and "종료됨 — 2회차를 띄울 차례" in line
    assert "[결정 재개 실패] launch-blocked" in line[line.index('class="dg-rec"'):line.index('class="dg-chg"')]
    (action, _attrs, _body), = _launch_forms(line)
    assert action == f"/issues/{a}/session" and fold
    # 대기 꼬리표만 있고 끊김이 아니면(막힘 줄 뒤 세션이 떴다) 머지를 기다리는 예약이다(이슈 #20018)
    tracker.add_session(conn, a, "t2", "", "b0000002")
    line, _f = _head(conn, a)
    assert "머지가 들어가는 대로" in line and not _launch_forms(line)


def test_wait_tag_with_b1_but_unread_registry_stays_wait(conn, alive):
    """등록부를 못 읽으면 사슬 판정이 끊김을 말하지 않는다(거짓 끊김 방지) — 머리 줄은 갈래를 바꾸지 않는다."""
    a = tracker.create(conn, "등록부 모름", size="M")
    tracker.update(conn, a, state="doing", tags="wait:merge")
    _b1(conn, a)
    line, _f = _head(conn, a, registry=(None, "등록부 깨짐"))
    assert "종료됨 —" not in line and not _launch_forms(line)


def test_dg_first_links_only_the_awaited_issue():
    """이슈 #20094 — 「기다리던 머지가 안 옴 · #N …」의 기다린 이슈 번호만 링크하고, 다른 번호는 글자로 둔다."""
    import diagnose
    d = diagnose.Diag("띄울 차례 — 기다리던 머지가 안 옴 · #2442 머지됨", "", False, (), None, (), "", "broken", "B4", (2442,))
    assert '/issues/2442">#2442</a>' in nv._dg_first(d)
    assert "<a" not in nv._dg_first(d._replace(first="띄울 차례 — #99 와 같다", refs=()))


def test_answer_on_a_request_goes_to_the_ask_card():
    """팀원 요청 이슈(`ask_card`)의 「답하기」는 요청 카드(`#ask-card`)로 바로 간다 — 일반 결정 길 `#idec` 은 한 줄짜리 안내라 한 번 더
    눌러야 했다(최종 리뷰 I-2, 판정 T8-a). 일반 이슈는 그대로 `#idec`."""
    h = _rows_html({"ask": [_d(_ask(5001, ask_card=True))]}, token="T")
    assert 'href="/issues/5001#ask-card"' in h and "요청 카드에서 답하기" in h and "#idec" not in h
    h = _rows_html({"ask": [_d(_ask(1318, ask_card=False))]}, token="T")
    assert 'href="/issues/1318#idec"' in h and "요청 카드" not in h


@pytest.mark.parametrize("end,word", [("절단", "절단"), ("", "닫힘")])
def test_closed_coordinator_issue_names_how_it_ended(conn, alive, monkeypatch, end, word):
    """이슈 #20621 — 절단으로 닫은 조정 이슈를 「완료」라고 말하지 않는다."""
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    monkeypatch.setattr(issues, "_registry_once", lambda: ([], ""))
    a = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    tracker.update(conn, a, state="done", end_kind=end)
    line, _fold = _head(conn, a)
    assert f"지금 할 일 없음 — {word} · " in line and "— 완료" not in line
    tracker.add_report(conn, a, "안 본 결과", 10)
    line, _fold = _head(conn, a)
    assert "안 본 결과" in line and f'<p class="also">{word} · ' in line      # 안 본 리포트가 머리를 차지해도 끝난 방식이 선다


def test_closed_issue_line_says_the_result_above_what_is_left(conn):
    """닫힌 이슈의 결과 한 문장(이슈 #20621 결정 16) — 결론 바로 아래, 「남은 일」 줄 위. 쪽과 조각이 같은 줄을 낸다."""
    import issues
    a = _mk(conn, "끝난 이슈")
    left = _mk(conn, "남은 이슈")
    tracker.add_log(conn, a, "[완료] <작은> 고침을 끝냈다")
    tracker.update(conn, a, state="done", end_kind="완료")
    tracker.add_dep(conn, left, a)
    frag = nv.render_line_for(conn, a, token="T")
    _, h = issues.render_issue_detail("T", a)
    row = '<p class="nx-res">&lt;작은&gt; 고침을 끝냈다</p>'
    assert row in frag and row in h
    if 'class="nx-left"' in frag:
        assert frag.index("nx-res") < frag.index("nx-left")
    assert "nx-res" not in nv.render_line_for(conn, left, token="T")
