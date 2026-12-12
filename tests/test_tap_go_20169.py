"""폰 목록 누름은 도착지, 길게 누르기는 시트(이슈 #20169).

서버가 행마다 도착지를 어떻게 알리는지(`rowpanel.GO` = `data-rp-go`, 또는 링크 하나뿐인 주 동작)를 `helpers.tap_dest` — `web/rowpanel.js`
`dest` 와 같은 셈 — 로 잰다. 규칙: 도착지는 그냥 가는 링크뿐이고, 바꾸는 동작(했다·맡기기·push 폼)은 누름에 걸리지 않는다. 도착지가
없는 행(결정·머지 실패·승인 대기 등)은 누름도 시트다. 엔진 쪽(`c.go`·`tap:'hold'`)은 소스 계약으로 본다 — 실제 손가락은
`tests/live/tap-go.mjs` 하네스가 사본 콘솔에서 잰다."""
import json
import html as _html

import delegate_view as dv
import issue_report
import next_action as na
import rowpanel
import todos
import tracker
import ui
from helpers import go_marks, tap_dest


# ── 엔진·부품 계약 ──────────────────────────────────────────────────────────

def test_go_marker_constant():
    assert rowpanel.GO == " data-rp-go"


def test_engine_takes_go_and_hold():
    js = ui.SWIPE_JS
    assert "c.go" in js and "tap 이 'hold'" in js
    tap = js[js.index("/* 탭 — 누른 그 행에서"):]
    tap = tap[:tap.index("});")]
    # 'hold' 는 탭에서 엔진이 빠지고, go 가 낸 요소는 click(), 주소 글은 location.assign, 없으면 종전대로 시트
    assert "if(p.d.c.tap==='hold')return;" in tap
    assert "to.click()" in tap and "location.assign(to)" in tap and tap.rindex("openFor(") > tap.index("to.click()")
    assert "if(!p||!p.up||p.moved||p.long||!phone())return;" in tap    # 8px·길게 누르기 거름은 그대로
    assert "if(hit.d.c.tap===false)return;" in js                       # false 는 둘 다 끈다(머리 「더 보기」)


def test_rowpanel_passes_dest_and_screens_switch():
    rp = ui.ROWPANEL_JS
    assert "go:dest" in rp and "'.rp-acts [data-rp-go]'" in rp and "closest('form,[data-rp-confirm]')" in rp
    import pathlib
    web = pathlib.Path(__file__).resolve().parent.parent / "web"
    assert "tap:'hold'" in (web / "batch.js").read_text(encoding="utf-8")
    assert not (web / "topmore.js").exists()    # tap:false 를 쓰던 머리 「더 보기」는 #20111 판 3 이 걷었다(엔진 갈래는 남는다)
    land = (web / "codeland.js").read_text(encoding="utf-8")
    assert "go:function(row){return row.querySelector(':scope>a.row-main');}" in land and "openRow" not in land


# ── 할 일 ────────────────────────────────────────────────────────────────

def _report(nexts):
    meta = '<meta name="dr-verdict" content="판정">'
    meta += '<meta name="dr-next" content="%s">' % _html.escape(json.dumps([list(p) for p in nexts], ensure_ascii=False), quote=True)
    return ('<!doctype html><html><head><meta name="generator" content="diff-report">' + meta + '</head><body>본문</body></html>').encode()


def _row_of(page, key):
    at = page.index(f'data-key="{key}"')
    start = page.rindex("<div", 0, at)
    ends = [i for i in (page.find('<div class="rp-row', at + 1), page.find("<script", at)) if i >= 0]
    return page[start:min(ends) if ends else len(page)]


def _mk(conn, title, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size="M", **kw)
    finally:
        tracker.clear_src()


def test_todo_row_tap_goes_to_its_report_not_done(conn):
    """주 동작 「했다」는 폼이라 누름이 아니다 — 누름은 그 할 일이 나온 리포트로 간다."""
    iid = _mk(conn, "리포트 있는 이슈")
    rid = issue_report.save(conn, iid, "리포트", _report([["메일", "보내기"]]))
    page = todos.render_page("tok")
    tid = tracker.open_todos(conn)[0]["id"]
    row = _row_of(page, f"todo-{tid}")
    assert tap_dest(row) == f"/issues/{iid}/report/{rid}" and go_marks(row) == 1
    form = row[row.index('action="/todos/done"'):]
    assert "data-rp-go" not in form[:form.index("</form>")]


def test_todo_row_without_report_opens_the_sheet(conn):
    iid = _mk(conn, "리포트 없는 이슈")
    tracker.add_todos(conn, iid, 1, [("", "할 것")])
    page = todos.render_page("tok")
    tid = tracker.open_todos(conn)[0]["id"]
    assert tap_dest(_row_of(page, f"todo-{tid}")) is None


def test_mine_row_goes_where_its_link_goes(conn):
    iid = _mk(conn, "내가 함", owner="me", tags="기술지원")    # 기술지원 아닌 「내가 함」은 이슈 목록 몫이라 걷힌다(#20152)
    page = todos.render_page("tok")
    row = _row_of(page, f"mine-{iid}")
    assert tap_dest(row) == f"/issues/{iid}?back=/todos" and go_marks(row) == 0


def _stall_hit(iid, stall):
    r = {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": "abcd1234",
         "stall_min": 12 * 1440, "stall_src": "round", "stall_at": "2026-10-02T09:00:00", "member_ids": [iid]}
    return {"kind": "stall", "iid": iid, "title": r["title"], "wait_min": 12 * 1440, "row": r}


def test_todos_stall_row_goes_to_the_issue_when_main_is_relaunch():
    d = dict(na.decide([_stall_hit(41, "cut")]), iid=41)
    h = todos._stall_row(d, "T")
    assert 'action="/sessions/launch"' in h and tap_dest(h) == "/issues/41" and go_marks(h) == 1


# ── 머지 실패 행 — 링크가 여럿이라 세션이 정한 도착지 ────────────────────────────
# 옛 「지금」의 끝남·돌고 있음·고정·예약·머지 저장소 행과 「새로 맡기기」 요약 행은 #20145 판 2 로 화면과 함께 걷었다.

def test_merge_fail_row_goes_to_the_issue():
    import inspect
    assert "_open_item(iid, go=True)" in inspect.getsource(todos._fail_row)


# ── 맡길 거리 ────────────────────────────────────────────────────────────

def _drow(iid, **kw):
    r = {"id": iid, "title": "제목", "size": "S", "owner_hint": "", "prio": "normal", "age": 0, "owner": "", "tags": "",
         "created": "2026-10-20T00:00:00"}
    r.update(kw)
    return r


def test_delegate_rows_tap_opens_the_issue_never_gives():
    ready = dv._phone_row(_drow(1222), "ready", "T")
    assert 'action="/delegate/give/1222"' in ready and tap_dest(ready) == "/issues/1222?back=/delegate"
    assert go_marks(ready) == 1
    tidy = dv._phone_row(_drow(877), "tidy", "T")
    assert tap_dest(tidy).startswith("/issues/877?back=/delegate") and go_marks(tidy) == 0      # 주 동작 「정리하러」 링크
    other = dv._phone_row(_drow(900, size="L"), "other", "T")
    assert tap_dest(other) == "/issues/900?back=/delegate" and go_marks(other) == 0             # 주 동작 「열기」 링크


def test_delegate_stopped_ready_row_goes_to_the_launch_screen(monkeypatch):
    monkeypatch.setattr(dv.repo_pick, "blocked", lambda place: ["막힘"])
    monkeypatch.setattr(dv.repo_pick, "launch_line", lambda place, change="": "")
    h = dv._phone_row(_drow(1300, place="edge"), "ready", "T")
    assert go_marks(h) == 0 and tap_dest(h) == "/issues/1300?back=/delegate#launch"
