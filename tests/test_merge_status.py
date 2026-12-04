"""머지 큐 조회(이슈 #362) — `GET /api/merge` 와 `bin/merge-status`.

그물의 축: ① 판정이 화면과 같은가(해소는 **전체 행**으로 세고 필터는 그 뒤)
② 화면과 같은 잘림·잘린 수 ③ 라우트 등록과 헤더 토큰 계약(실 소켓)
④ CLI 가 그 계약을 그대로 읽어 한 줄 요약·JSON·게이트 로그를 내는가.
"""
import importlib.machinery
import importlib.util
import json
import os
import time
import urllib.error
import urllib.request

import pytest

import config
import gatelog
import merge_queue
import merge_worker
import tracker
from helpers import LiveConsole

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "merge-status")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _req(conn, iid, branch, state, repo="edge"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    assert rid
    if state != "waiting":
        tracker.merge_req_mark(conn, rid, state, f"{state} 사유")
    return rid


def _api(q=None):
    code, text = merge_queue.handle_api_list(
        {k: [v] for k, v in (q or {}).items()})
    return code, json.loads(text)


def _fixture_rows(conn):
    """failed → 같은 브랜치 merged(해소) · 다른 브랜치 approved · claude 저장소 1건."""
    old = _req(conn, 10, "i10-a", "failed")
    new = _req(conn, 10, "i10-a", "merged")
    live = _req(conn, 11, "i11-b", "approved")
    other = _req(conn, 12, "i12-c", "running", repo="claude")
    return old, new, live, other


# ------------------------------------------------------------ 목록 API

def test_list_default_matches_screen_grouping(conn):
    old, new, live, other = _fixture_rows(conn)
    code, obj = _api()
    assert code == 200
    ids = [r["id"] for r in obj["rows"]]
    # 활성(최근 순) 먼저, 그 뒤 종결 — 화면 `_split_rows` 순서 그대로.
    assert ids == [other, live, new, old]
    by = {r["id"]: r for r in obj["rows"]}
    assert by[old]["superseded"] is True and by[old]["closed"] is True
    assert by[new]["superseded"] is False and by[new]["closed"] is True
    assert by[live]["closed"] is False
    assert by[other]["repo"] == "claude"
    assert obj["counts"]["failed"] == 1 and obj["counts"]["approved"] == 1
    assert obj["auto"] is True and obj["halts"] == {} and obj["hidden"] == 0
    # 화이트리스트 밖 칸이 새지 않는다.
    # `lane_pos`·`held` 는 줄 안 차례와 보류 판정(이슈 #2362) — 칸에서 읽지 않고 센다.
    assert set(by[old]) == set(merge_queue.API_ROW_FIELDS) | {
        "superseded", "closed", "log", "lane_pos", "held"}


def test_state_filter_runs_after_superseded_judgement(conn):
    """state=failed 로 걸러도 해소 표시가 산다 — 필터한 행으로 판정하면
    merged 행이 빠져 해소가 사라진다(superseded_fn docstring)."""
    old, *_ = _fixture_rows(conn)
    code, obj = _api({"state": "failed"})
    assert code == 200
    assert [(r["id"], r["superseded"]) for r in obj["rows"]] == [(old, True)]


def test_state_open_alias_and_issue_repo_filters(conn):
    old, new, live, other = _fixture_rows(conn)
    assert [r["id"] for r in _api({"state": "open"})[1]["rows"]] == [other, live]
    assert [r["id"] for r in _api({"issue": "#10"})[1]["rows"]] == [new, old]
    assert [r["id"] for r in _api({"repo": "claude"})[1]["rows"]] == [other]


@pytest.mark.parametrize("q", [{"state": "nope"}, {"issue": "abc"},
                               {"issue": "1" * 12}, {"repo": "nope"}])
def test_bad_query_is_400(conn, q):
    code, obj = _api(q)
    assert code == 400 and obj["error"]


def test_closed_rows_are_truncated_with_hidden_count(conn):
    n = merge_queue.CLOSED_SHOWN + 2
    for i in range(n):
        _req(conn, 20, f"i20-{i}", "merged")
    code, obj = _api()
    assert len(obj["rows"]) == merge_queue.CLOSED_SHOWN and obj["hidden"] == 2
    code, obj = _api({"all": "1"})
    assert len(obj["rows"]) == n and obj["hidden"] == 0


def test_auto_and_halts_reflect_settings(conn):
    tracker.setting_set(conn, "merge.auto", "0")
    tracker.setting_set(conn, merge_worker.halt_key("claude"), "claude 정지")
    _, obj = _api()
    assert obj["auto"] is False
    assert obj["halts"] == {"claude": "claude 정지"}


def test_log_field_only_when_gate_log_exists(conn):
    a = _req(conn, 30, "i30-a", "failed")
    b = _req(conn, 30, "i30-b", "failed")
    gatelog.write(a, "BUILD FAILED\n")
    by = {r["id"]: r for r in _api()[1]["rows"]}
    assert by[a]["log"] == f"/merge/{a}/log"
    assert by[b]["log"] is None


def test_show_one_and_missing(conn):
    old, *_ = _fixture_rows(conn)
    code, text = merge_queue.handle_api_show(old)
    assert code == 200 and json.loads(text)["superseded"] is True
    code, text = merge_queue.handle_api_show(99999)
    assert code == 404


def test_screen_still_hides_superseded_failure(conn):
    """판정을 함수로 꺼낸 뒤에도 화면이 같은 말을 한다 — 해소된 실패는
    종결 묶음으로 내려간다(옛 인라인 판정과 같은 결과)."""
    old, new, live, other = _fixture_rows(conn)
    sup = merge_queue.superseded_fn(tracker.merge_reqs(conn))
    act, closed = merge_queue._split_rows(tracker.merge_reqs(conn), sup)
    assert [r["id"] for r in act] == [other, live]
    assert [r["id"] for r in closed] == [new, old]


# ------------------------------------------------------- 라우트(실 소켓)

def _get(base, path, token="tok"):
    headers = {"X-Watchdog-Token": token} if token else {}
    req = urllib.request.Request(base + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_route_reaches_handlers_with_token(conn, monkeypatch):
    import console
    old, *_ = _fixture_rows(conn)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        status, body = _get(c.base, "/api/merge?state=failed")
        assert status == 200
        assert [r["id"] for r in json.loads(body)["rows"]] == [old]
        status, body = _get(c.base, f"/api/merge/{old}")
        assert status == 200 and json.loads(body)["id"] == old
        assert _get(c.base, "/api/merge/abc")[0] == 404
        assert _get(c.base, "/api/merge/1/x")[0] == 404
        assert _get(c.base, "/api/merge", token="")[0] == 403
        assert _get(c.base, "/api/merge", token="bad")[0] == 403


# ---------------------------------------------------------------- CLI

def _cli():
    spec = importlib.util.spec_from_loader(
        "merge_status_cli",
        importlib.machinery.SourceFileLoader("merge_status_cli", CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def live(conn, monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        yield c


def test_cli_list_prints_summary_lines(conn, live, capsys):
    old, new, live_id, other = _fixture_rows(conn)
    assert _cli().main(["merge-status"]) == 0
    out = capsys.readouterr().out.splitlines()
    # 「등록, 자동 차례」는 줄마다, 열린 요청은 저장소 줄 머리 아래 줄 안 차례로(이슈 #2362)
    assert out[0].startswith("자동 처리 · 승인 대기 0 · 등록, 자동 차례 edge 1 · 진행 중 1")
    assert out[1] == "[claude 줄]"
    assert out[2].startswith(f"지금 #{other} [진행 중] claude:i12-c → main (이슈 #12)")
    assert out[3] == "[edge 줄]"
    # 고정 행의 detail 「approved 사유」는 평이한 대기 글이 아니라 보류로 읽힌다 — 보류도 워커 차례가 있어 번호와 `보류`
    assert out[4].startswith(f"차례 1 보류 #{live_id} [등록, 자동 차례] edge:i11-b")
    assert any(ln.startswith(f"#{old} [해소] edge:i10-a → develop") for ln in out)
    assert any(ln.startswith(f"#{new} [머지됨]") for ln in out)


def test_cli_json_and_filters_pass_through(conn, live, capsys):
    old, *_ = _fixture_rows(conn)
    assert _cli().main(["merge-status", "--issue", "#10", "--state",
                        "failed", "--json"]) == 0
    obj = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in obj["rows"]] == [old]


def test_cli_show_and_log(conn, live, capsys):
    old, *_ = _fixture_rows(conn)
    gatelog.write(old, "BUILD FAILED in 3s\n")
    mod = _cli()
    assert mod.main(["merge-status", "show", str(old)]) == 0
    assert json.loads(capsys.readouterr().out)["branch"] == "i10-a"
    assert mod.main(["merge-status", "log", str(old)]) == 0
    assert capsys.readouterr().out == "BUILD FAILED in 3s\n"


def test_cli_log_says_partial_while_running(conn, live, capsys):
    """도는 게이트의 로그는 받은 부분까지다(이슈 #1328 결정 20) — 본문은 그대로, 오류 출력에 한 줄."""
    *_, other = _fixture_rows(conn)                    # claude 저장소 running 행
    gatelog.write(other, "지난 실행의 로그\n")
    old = time.time() - 120
    os.utime(gatelog.path(other), (old, old))
    tracker.merge_progress_set(conn, other, gate_start_at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(old + 60)))
    conn.commit()
    mod = _cli()
    assert mod.main(["merge-status", "log", str(other)]) == 0
    assert capsys.readouterr().err == "", "보류 뒤 다시 집은 요청의 옛 로그엔 「부분」 표지가 없다(리뷰)"
    gatelog.write(other, "[claude-test] pytest : 실행됨 · 1 passed\n")   # 이번 게이트가 시작한 뒤 쓴 파일
    assert mod.main(["merge-status", "log", str(other)]) == 0
    cap = capsys.readouterr()
    assert cap.out == "[claude-test] pytest : 실행됨 · 1 passed\n"
    assert cap.err.strip() == "아직 도는 중 — 부분"
    tracker.merge_req_mark(conn, other, "merged", "abc1234")
    assert mod.main(["merge-status", "log", str(other)]) == 0
    assert capsys.readouterr().err == "", "끝난 뒤엔 알림이 없다"


def test_cli_errors_exit_nonzero(conn, live, capsys):
    mod = _cli()
    with pytest.raises(SystemExit) as e:
        mod.main(["merge-status", "show", "99999"])
    assert "실패 404" in str(e.value.code)
    with pytest.raises(SystemExit) as e:
        mod.main(["merge-status", "--state", "nope"])
    assert "실패 400" in str(e.value.code)


def test_cli_empty_and_hidden_notes(conn, live, capsys):
    mod = _cli()
    assert mod.main(["merge-status"]) == 0
    assert "(해당하는 머지 요청이 없다)" in capsys.readouterr().out
    for i in range(merge_queue.CLOSED_SHOWN + 1):
        _req(conn, 40, f"i40-{i}", "merged")
    assert mod.main(["merge-status"]) == 0
    assert "종결 1건 더 — --all" in capsys.readouterr().out


def test_halts_render_in_cli_head(conn, live, capsys):
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 3연속 실패")
    assert _cli().main(["merge-status"]) == 0
    assert capsys.readouterr().out.startswith("⛔ 정지: edge(게이트 3연속 실패)")


def test_repo_keys_cover_claude():
    """CLI 예시·테스트가 기대는 키 — 레지스트리에서 빠지면 여기서 먼저 운다."""
    assert {"edge", "claude"} <= set(config.MERGE_REPOS)
