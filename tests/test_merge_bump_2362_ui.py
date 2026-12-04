"""머지 큐 당기기의 화면·API·CLI(이슈 #2362 판 3·4).

그물의 축: ① 당기면 당긴 쪽·밀린 쪽 이슈에 한 줄씩(같은 이슈면 한 번), 못 당기거나 이미 다음 차례면 로그 없음
② 화면 경로 `POST /merge/<id>/bump` — 성공 302, 거절은 알림 화면, 팀 모드는 409 ③ API 경로
`POST /api/merge/<id>/bump` — JSON 계약·404·409·헤더 토큰, 「누가」는 CLI 출처 헤더 ④ `/merge` 행의 단추·「줄 n째」·
「당김」 표지 ⑤ `GET /api/merge` 의 `lane_pos`·`held`·`lane_counts`(필터 전, 팀 모드는 None) ⑥ `bin/merge-bump` 출력·종료코드
⑦ `bin/merge-status` 의 줄별 묶음.
"""
import datetime
import importlib.machinery
import importlib.util
import json
import os

import pytest

import config
import merge_queue
import tracker
from helpers import LiveConsole

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _req(conn, repo, branch, state="approved", detail="자동 처리 대기", iid=None):
    iid = iid or tracker.create(conn, f"이슈 {branch}", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, state, detail)
    return rid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _iid(conn, rid):
    return tracker.merge_req(conn, rid)["issue_id"]


def _label(key):
    return merge_queue._repo_label(key)


# ── ① 이슈 로그 두 갈래 ─────────────────────────────────────────────────────────

def test_bump_logs_on_bumped_and_passed_issues(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    e3 = _req(conn, "edge", "e3")
    res = merge_queue.bump(e3, "사람")
    assert res["ok"] and not res["already"]
    assert [p["id"] for p in res["passed"]] == [e1, e2]
    me = _iid(conn, e3)
    assert _logs(conn, me) == [
        f"[머지 큐 당김] 큐 {e3}(e3)을 {_label('edge')} 줄 다음 차례로 당겼다 — 사람 · 앞에 있던 큐 {e1}, {e2}"]
    assert _logs(conn, _iid(conn, e1)) == [f"[머지 큐 밀림] 큐 {e3}(이슈 #{me})이 큐 {e1} 앞으로 당겨졌다 — 사람"]
    assert _logs(conn, _iid(conn, e2)) == [f"[머지 큐 밀림] 큐 {e3}(이슈 #{me})이 큐 {e2} 앞으로 당겨졌다 — 사람"]


def test_one_line_per_passed_issue_and_none_for_the_same_issue(conn):
    other = tracker.create(conn, "남의 이슈", size="M")
    mine = tracker.create(conn, "내 이슈", size="M")
    a = _req(conn, "edge", "a", iid=other)
    b = _req(conn, "edge", "b", iid=other)
    own = _req(conn, "edge", "own-old", iid=mine)
    me = _req(conn, "edge", "own-new", iid=mine)
    assert merge_queue.bump(me, "사람")["ok"]
    assert _logs(conn, other) == [f"[머지 큐 밀림] 큐 {me}(이슈 #{mine})이 큐 {a}, {b} 앞으로 당겨졌다 — 사람"]
    mine_logs = _logs(conn, mine)
    assert len(mine_logs) == 1 and mine_logs[0].startswith("[머지 큐 당김]")
    assert f"앞에 있던 큐 {a}, {b}, {own}" in mine_logs[0]


def test_already_next_and_refused_write_no_logs(conn):
    e1 = _req(conn, "edge", "e1")
    w = _req(conn, "edge", "w", state="waiting")
    res = merge_queue.bump(e1, "사람")
    assert res["ok"] and res["already"]
    res = merge_queue.bump(w, "사람")
    assert not res["ok"] and res["state"] == "waiting"
    assert _logs(conn, _iid(conn, e1)) == [] and _logs(conn, _iid(conn, w)) == []


# ── ② 화면 경로 ──────────────────────────────────────────────────────────────────

def test_screen_handler_redirects_and_refuses(conn):
    _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    code, body, loc = merge_queue.handle_bump(e2, {})
    assert code == 200 and body == "" and loc.startswith("/merge")
    assert tracker.merge_req(conn, e2)["bumped_by"] == "사람"
    code, body, loc = merge_queue.handle_bump(e2, {})            # 이미 다음 차례 — 그대로 돌아간다
    assert loc.startswith("/merge")
    w = _req(conn, "edge", "w", state="waiting")
    code, body, loc = merge_queue.handle_bump(w, {})
    assert loc == "" and "당기지 못했다" in body and "waiting" in body
    code, body, loc = merge_queue.handle_bump(99999, {})
    assert loc == "" and "당기지 못했다" in body


def test_screen_handler_refuses_team_mode(conn, monkeypatch):
    _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    monkeypatch.setattr(config, "is_team", lambda: True)
    code, body, loc = merge_queue.handle_bump(e2, {})
    assert code == 409 and loc == "" and "팀 모드 당기기는 아직 없다" in body
    assert tracker.merge_req(conn, e2)["bump"] == 0


def test_team_request_permission_map_does_not_trip_on_bump():
    assert "bump" not in merge_queue._REQUEST_QUEUE_ACTION
    assert merge_queue.request_action_allowed("/merge/1/bump", object()) is True


# ── ③ API 경로 ──────────────────────────────────────────────────────────────────

def test_api_handler_contract(conn, monkeypatch):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    code, text = merge_queue.handle_bump_api(e2)
    obj = json.loads(text)
    assert code == 200
    assert obj["ok"] is True and obj["already"] is False and obj["state"] == "approved"
    assert obj["rid"] == e2 and obj["repo"] == "edge"
    assert obj["passed"] == [{"id": e1, "issue_id": _iid(conn, e1), "branch": "e1"}]
    code, text = merge_queue.handle_bump_api(e2)
    assert code == 200 and json.loads(text)["already"] is True
    code, text = merge_queue.handle_bump_api(99999)
    assert code == 404 and json.loads(text)["ok"] is False
    w = _req(conn, "edge", "w", state="waiting")
    code, text = merge_queue.handle_bump_api(w)
    obj = json.loads(text)
    assert code == 409 and obj["ok"] is False and obj["state"] == "waiting" and obj["error"]
    monkeypatch.setattr(config, "is_team", lambda: True)
    code, text = merge_queue.handle_bump_api(e1)
    assert code == 409 and json.loads(text)["error"] == "팀 모드 당기기는 아직 없다"


@pytest.fixture
def live(conn, monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        yield c


def test_api_route_uses_cli_source_as_who(conn, live):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    hdr = {"X-Watchdog-Token": "tok", "X-Watchdog-Src": "cli:merge-bump", "X-Watchdog-Session": ""}
    status, _h, body = live.request("POST", f"/api/merge/{e2}/bump", hdr)
    assert status == 200 and json.loads(body)["passed"][0]["id"] == e1
    assert tracker.merge_req(conn, e2)["bumped_by"] == "cli:merge-bump"
    rows = tracker.logs(conn, _iid(conn, e2))
    assert rows[0]["text"].endswith(f"— cli:merge-bump · 앞에 있던 큐 {e1}")
    assert rows[0]["src_kind"] == "cli" and rows[0]["src_detail"] == "merge-bump"
    e3 = _req(conn, "edge", "e3")
    status, _h, _b = live.request("POST", f"/api/merge/{e3}/bump", dict(hdr, **{"X-Watchdog-Session": "abcd1234"}))
    assert status == 200 and tracker.merge_req(conn, e3)["bumped_by"] == "세션 abcd1234"
    assert live.request("POST", f"/api/merge/{e3}/bump", {})[0] == 403
    assert live.request("POST", "/api/merge/99999/bump", hdr)[0] == 404


def test_screen_route_posts_with_form_token(conn, live):
    _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    code, loc, _body = live.post(f"/merge/{e2}/bump", {}, token="tok")
    assert code == 302 and loc.startswith("/merge")
    assert tracker.merge_req(conn, e2)["bumped_by"] == "사람"
    code, _loc, body = live.post(f"/merge/{e2}/bump", {}, token="bad")
    assert code == 403


# ── ④ /merge 행 ─────────────────────────────────────────────────────────────────

def _card(html, rid):
    card = html[html.index(f'id="mq{rid}"'):]
    nxt = card.find('<div class="card"', 10)
    return card[:nxt] if nxt > 0 else card


def test_rows_show_lane_position_button_and_bumped_mark(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: True)
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    c1 = _req(conn, "claude", "c1")
    held = _req(conn, "edge", "h", detail="보류(1/3): 경합")
    html = merge_queue.render_page("T")
    first, second = _card(html, e1), _card(html, e2)
    assert "줄 1째" in first and f"/merge/{e1}/bump" not in first
    assert "줄 2째" in second and f'action="/merge/{e2}/bump"' in second and "다음 차례로" in second
    assert "vertical_align_top" in second
    assert "줄 1째" in _card(html, c1) and f"/merge/{c1}/bump" not in _card(html, c1)
    # 보류 행도 워커 차례에 든다(틱마다 다시 집힌다) — 번호가 서고 2째부터 단추도 선다
    assert "줄 3째" in _card(html, held) and f'action="/merge/{held}/bump"' in _card(html, held)
    merge_queue.bump(e2, "사람")
    html = merge_queue.render_page("T")
    first, second = _card(html, e2), _card(html, e1)
    assert "줄 1째" in first and "당김 · 사람 · 방금" in first
    conn.execute("UPDATE merge_request SET bumped_at='2026-01-01T00:00:00' WHERE id=?", (e2,))
    conn.commit()
    html = merge_queue.render_page("T")
    assert "당김 · 사람 · " in _card(html, e2) and "분 전" in _card(html, e2)
    assert "줄 2째" in second and f'action="/merge/{e1}/bump"' in second and "당김" not in second.split("초록:")[0]


def test_team_page_has_no_bump_button(conn, monkeypatch):
    """팀 모드의 요청 카드(`_mine_card`)는 lane 재료를 안 받는다 — 단추가 안 선다."""
    r = {"id": 5, "issue_id": 1, "repo": "edge", "branch": "b", "base": "develop", "state": "approved",
         "detail": "자동 처리 대기", "green": "초록", "created": "2026-12-04T10:00:00", "updated": "2026-12-04T10:00:00"}
    assert "/bump" not in merge_queue._req_card("T", r)


# ── ⑤ GET /api/merge ────────────────────────────────────────────────────────────

def test_api_list_lane_pos_and_counts_before_filters(conn):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    held = _req(conn, "edge", "h", detail="보류(1/3): 경합")
    w = _req(conn, "edge", "w", state="waiting")
    c1 = _req(conn, "claude", "c1", state="running", detail="")
    c2 = _req(conn, "claude", "c2")
    m = _req(conn, "claude", "m", state="merged", detail="abc1234")
    merge_queue.bump(e2, "사람")
    code, text = merge_queue.handle_api_list({"repo": ["edge"], "state": ["approved"]})
    obj = json.loads(text)
    by = {r["id"]: r for r in obj["rows"]}
    assert by[e2]["lane_pos"] == 1 and by[e1]["lane_pos"] == 2 and by[held]["lane_pos"] == 3
    assert by[held]["held"] is True and by[e1]["held"] is False
    assert by[e2]["bump"] == 1 and by[e2]["bumped_by"] == "사람" and by[e2]["bumped_at"]
    assert by[e1]["bump"] == 0 and by[e1]["bumped_at"] == ""
    assert obj["lane_counts"] == {"edge": {"waiting": 1, "approved": 3, "running": 0},
                                  "claude": {"waiting": 0, "approved": 1, "running": 1}}
    allrows = {r["id"]: r for r in json.loads(merge_queue.handle_api_list({})[1])["rows"]}
    assert allrows[w]["lane_pos"] is None and allrows[c1]["lane_pos"] is None and allrows[m]["lane_pos"] is None
    assert allrows[c2]["lane_pos"] == 1
    assert json.loads(merge_queue.handle_api_show(e1)[1])["lane_pos"] == 2


def test_api_team_mode_has_no_lane_order(conn, monkeypatch):
    """팀 모드의 줄은 저장소가 아니라 실행기다 — 저장소 줄 차례를 지어내지 않는다(`lane_pos`·`lane_counts` 는 None)."""
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    monkeypatch.setattr(config, "is_team", lambda: True)
    monkeypatch.setattr(merge_queue, "_viewer_queue_keys", lambda c: (True, {}))
    obj = json.loads(merge_queue.handle_api_list({})[1])
    assert obj["lane_counts"] is None
    assert {r["id"]: r["lane_pos"] for r in obj["rows"]} == {e1: None, e2: None}
    assert json.loads(merge_queue.handle_api_show(e2)[1])["lane_pos"] is None


# ── ⑥ bin/merge-bump ────────────────────────────────────────────────────────────

def _load(name):
    path = os.path.join(BIN, name)
    mod_name = name.replace("-", "_") + "_cli"
    spec = importlib.util.spec_from_loader(mod_name, importlib.machinery.SourceFileLoader(mod_name, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_merge_bump_cli_is_executable():
    assert os.access(os.path.join(BIN, "merge-bump"), os.X_OK)


def test_merge_bump_cli_outputs_and_exit_codes(conn, live, capsys):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    e3 = _req(conn, "edge", "e3")
    w = _req(conn, "edge", "w", state="waiting")
    mod = _load("merge-bump")
    assert mod.main(["merge-bump", str(e3)]) == 0
    assert capsys.readouterr().out.strip() == (
        f"당겼다: 큐 {e3} — {_label('edge')} 줄 다음 차례(지나간 큐 {e1}, {e2})")
    assert tracker.merge_req(conn, e3)["bumped_by"] == "cli:merge-bump"
    assert mod.main(["merge-bump", f"#{e3}"]) == 0
    assert capsys.readouterr().out.strip() == f"이미 다음 차례: 큐 {e3}"
    assert mod.main(["merge-bump", str(w)]) == 1
    out = capsys.readouterr().out.strip()
    assert out.startswith("거절: ") and "waiting" in out
    assert mod.main(["merge-bump", "99999"]) == 1
    assert capsys.readouterr().out.strip().startswith("거절: ")
    with pytest.raises(SystemExit) as e:
        mod.main(["merge-bump", "abc"])
    assert e.value.code == 2
    with pytest.raises(SystemExit) as e:
        mod.main(["merge-bump"])
    assert e.value.code == 2


def test_merge_bump_cli_connection_failure_is_1(monkeypatch, capsys):
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://127.0.0.1:9")
    assert _load("merge-bump").main(["merge-bump", "5"]) == 1
    assert capsys.readouterr().out.strip().startswith("거절: 관제소에 닿지 못했다")


# ── ⑦ bin/merge-status 줄별 묶음 ────────────────────────────────────────────────

def test_merge_status_groups_open_rows_by_lane(conn, live, capsys):
    e1 = _req(conn, "edge", "e1")
    e2 = _req(conn, "edge", "e2")
    ew = _req(conn, "edge", "ew", state="waiting")
    er = _req(conn, "edge", "er", state="running", detail="")
    c1 = _req(conn, "claude", "c1")
    m = _req(conn, "edge", "m", state="merged", detail="abc1234")
    merge_queue.bump(e2, "사람")
    assert _load("merge-status").main(["merge-status"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == ("자동 처리 · 승인 대기 1 · 등록, 자동 차례 claude 1 · edge 2 · 진행 중 1")
    ids = []
    for ln in out[1:]:
        for rid in (e1, e2, ew, er, c1, m):
            if f"#{rid} " in ln:
                ids.append(rid)
    assert ids == [c1, er, e2, e1, ew, m], out
    joined = "\n".join(out)
    assert f"차례 1 #{e2} [등록, 자동 차례] edge:e2" in joined and "(당김)" in joined.split(f"#{e2} ")[1].split("\n")[0]
    assert f"차례 2 #{e1} [등록, 자동 차례] edge:e1" in joined
    assert f"#{er} [진행 중] edge:er" in joined
    assert f"#{m} [머지됨] edge:m" in joined
    # 줄 머리와 큐를 떠난 묶음 머리 — 종결 행이 마지막 줄 밑에 붙어 그 줄 것으로 읽히지 않게
    assert "[claude 줄]" in out and "[edge 줄]" in out and "[큐를 떠난 요청]" in out
    assert out.index("[claude 줄]") < out.index("[edge 줄]") < out.index("[큐를 떠난 요청]")


def test_merge_status_held_row_keeps_its_number():
    """보류 행도 워커 차례가 있다 — `보류` 표지와 함께 번호를 적는다. 번호 없는 행(팀 모드)은 `차례 ?`."""
    mod = _load("merge-status")
    base = {"repo": "edge", "branch": "b", "base": "develop", "issue_id": 1, "updated": "u", "detail": ""}
    rows = [dict(base, id=1, state="approved", lane_pos=1, held=True, detail="보류(1/3): 경합"),
            dict(base, id=2, state="approved", lane_pos=2, held=False),
            dict(base, id=3, state="approved", lane_pos=None, held=False),
            dict(base, id=4, state="approved", lane_pos=None, held=True)]
    out = mod.lane_lines(rows)
    assert out[1].startswith("차례 1 보류 #1 ")
    assert out[2].startswith("차례 2 #2 ")
    assert out[3].startswith("차례 ? #3 ")
    assert out[4].startswith("보류 #4 ")
    # 옛 서버(`held` 칸 없음)는 번호 없는 approved 를 보류로 읽던 그대로다
    old = dict(base, id=5, state="approved", lane_pos=None)
    assert mod.lane_lines([old])[1].startswith("보류 #5 ")


def test_merge_status_head_falls_back_without_lane_counts():
    """옛 서버(`lane_counts` 없음)에는 옛 머리 그대로다."""
    mod = _load("merge-status")
    assert mod.head({"auto": True, "counts": {"waiting": 0, "approved": 2, "running": 1}}) == (
        "자동 처리 · 승인 대기 0 · 등록, 자동 차례 2 · 진행 중 1")


# ── ⑧ 요약 카드의 「다음」은 워커 순서다 — 보류 행도 든다(이슈 #2366) ─────────────────────────────

_NOW = datetime.datetime(2026, 12, 4, 12, 0, 0)
_HELD = "보류(1/3): 게이트 도중 브랜치 이동"


def _row(rid, detail="", repo="edge", bump=0):
    return {"id": rid, "issue_id": 1, "repo": repo, "branch": f"b{rid}", "base": "develop", "state": "approved",
            "detail": detail, "green": "초록", "created": "2026-12-04T11:00:00", "updated": "2026-12-04T11:00:00",
            "bump": bump}


def test_sum_idle_next_matches_worker_when_head_is_held(conn):
    """재현 그대로 — 앞 행이 보류, 뒤 행이 평이. 요약 카드의 「다음」과 `merge_req_next` 가 같은 행이다."""
    a = _req(conn, "edge", "e1", detail=_HELD)
    b = _req(conn, "edge", "e2", detail="")
    assert tracker.merge_req_next(conn, "edge")["id"] == a
    out = merge_queue._sum_idle("tok", tracker.merge_reqs(conn), (), _NOW, {"edge": False})
    assert f'다음은 <a href="#mq{a}">큐 {a}</a>(보류 중' in out, out
    assert f'그 뒤 <a href="#mq{b}">큐 {b}</a>' in out, out


def test_sum_idle_held_head_keeps_kick_for_the_plain_row_behind():
    """맨 앞이 보류여도 같은 줄에 평이한 행이 있고 워커가 없으면 「지금 처리」는 그 행 몫으로 남는다."""
    rows = [_row(1, _HELD), _row(2)]
    out = merge_queue._sum_idle("tok", rows, (), _NOW, {"edge": False})
    assert "/merge/2/kick" in out and "/merge/1/kick" not in out, out
    assert "워커가 안 떠 있음" in out, out
    # 워커가 떠 있으면 단추가 없다 — 평이한 머리와 같은 규칙
    out = merge_queue._sum_idle("tok", rows, (), _NOW, {"edge": True})
    assert "/kick" not in out and "워커가 도는 중" in out, out


def test_sum_idle_all_held_names_head_without_kick():
    rows = [_row(1, _HELD), _row(2, "보류(2/3): dev-menus.json 겹침")]
    out = merge_queue._sum_idle("tok", rows, (), _NOW, {"edge": False})
    assert '다음은 <a href="#mq1">큐 1</a>(보류 중) · 자동 차례가 모두 보류 중이라 사유를 정리해야 민다' in out, out
    assert "/kick" not in out, out


def test_sum_idle_held_head_with_plain_row_only_in_other_lane():
    """평이한 행이 다른 저장소 줄에만 있으면 「모두 보류」가 아니고, 남의 줄 행을 「그 뒤」로 잇지 않는다."""
    rows = [_row(1, _HELD, repo="edge"), _row(2, repo="claude")]
    out = merge_queue._sum_idle("tok", rows, (), _NOW, {"edge": False, "claude": False})
    assert "모두 보류" not in out and "그 뒤" not in out and "/kick" not in out, out
    assert '다음은 <a href="#mq1">큐 1</a>(보류 중 — 워커가 다시 집는다' in out, out


def test_sum_idle_bumped_plain_row_ahead_of_held_is_next():
    """당긴 평이한 행이 보류 행보다 앞이면 그 행이 「다음」 — 줄 차례(`merge_lane_key`) 그대로다."""
    rows = [_row(1, _HELD), _row(2, bump=1)]
    out = merge_queue._sum_idle("tok", rows, (), _NOW, {"edge": False})
    assert '다음은 <a href="#mq2">큐 2</a> · 워커가 안 떠 있음' in out and "/merge/2/kick" in out, out
    assert "보류 중" not in out, out
