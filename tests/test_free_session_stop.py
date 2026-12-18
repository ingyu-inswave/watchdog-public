"""이슈 없는 세션 — 예비 프로세스 숨기기, 마친 세션은 「끝남」, 화면에서 끄기(이슈 #20052)."""
import datetime as dt
import json
import os

import pytest
from transcript_data import answer, lines, turn_end, turn_user

import claude_run
import console
import dispatch
import flow
import flow_view
import now_model
import sessguard
import sessionlist as sl
import tracker

NOW = dt.datetime(2026, 12, 7, 18, 30, 0)          # KST naive
BG = "aaaa2005"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _pids(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")


def _live(bg=BG, *, status="idle", kind="bg", job="done", detail="초안을 보냈다", at="2026-12-07T08:30:00.000Z", pid=4242, **more):
    """산 세션 하나 — 등록부·대화 기록·잡(`job=None` 이면 잡 폴더 없음). `at` 은 마지막 상태 때(UTC)."""
    sid = f"{bg}-1111-4222-8333-444444444444"
    reg = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(reg, exist_ok=True)
    row = {"pid": pid, "sessionId": sid, "procStart": "100", "status": status, "kind": kind, **more}
    if kind == "bg":
        row["jobId"] = bg
    with open(os.path.join(reg, f"{pid}.json"), "w", encoding="utf-8") as f:
        json.dump(row, f)
    proj = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(proj, exist_ok=True)
    with open(os.path.join(proj, f"{sid}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines([turn_user("해 줘", "p1", ts=at), answer("했다.", ts=at), turn_end(ts=at)]))
    if job is not None:
        d = os.path.join(claude_run.JOBS_DIR, bg)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
            json.dump({"state": job, "tempo": "idle" if job == "done" else "active", "detail": detail, "name": "메일 초안",
                       "updatedAt": at}, f)
        with open(os.path.join(d, "timeline.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"at": at, "state": job}) + "\n")


def _rows(conn):
    return sl.list_rows(conn, now=NOW)[0]


def _flow(conn):
    got = flow.collect(conn, now=NOW, branches=False)
    return flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})


# ── 예비 프로세스 ──

def test_spare_process_is_hidden_until_it_takes_work(conn):
    _live(job=None, spare=True)
    assert _rows(conn) == [] and _flow(conn) == [] and sl.context_for(conn, BG, now=NOW) is None
    _live(job="working", status="busy", spare=True)          # 표식이 늦게 빠져도 잡이 있으면 세션이다
    assert [r["key"] for r in _rows(conn)] == [BG]
    _live(job="working", status="busy")
    assert [r["key"] for r in _flow(conn)] == ["bg-" + BG]


def test_guard_still_sees_the_spare_process():
    """산 세션 가드는 예비도 센다 — 막 일을 받은 세션을 죽은 것으로 세면 둘째 세션이 뜬다."""
    _live(job=None, spare=True)
    assert [(r["bg"], r["spare"], r["kind"]) for r in sessguard.registry_rows()] == [(BG, True, "bg")]


# ── 마친 세션 ──

def test_finished_free_session_reads_as_ended_not_running(conn):
    _live()
    [r] = _rows(conn)
    assert (r["group"], r["kind"], r["status"], r["live"]) == ("ended", "rest", "끝남 · 초안을 보냈다", True)
    assert r["ended_at"] == "2026-12-07T17:30:00"
    [f] = _flow(conn)
    assert (f["bucket"], f["status"]) == ("done", "끝남 · 1시간 전 · 초안을 보냈다")
    assert now_model.partition([f], now=NOW, last_sess={}, updated={})["free"] == []                # `free`(옛 「지금」 돌고 있음 수)에 안 든다
    html = flow_view.render_list([f], token="t", now=NOW, tab="done")              # 끝난 행은 「끝남」 탭에 선다(이슈 #20361 list_tab)
    assert "단계 모름" not in html and "wf-s-g" not in html and "메일 초안" in html and "리포트 없음" not in html


def test_finished_free_session_stays_past_the_three_day_window(conn):
    _live(at="2026-11-20T08:30:00.000Z")
    assert [r["kind"] for r in _rows(conn)] == ["rest"]


@pytest.mark.parametrize("kw", [dict(status="busy"), dict(status="shell"), dict(job="working")])
def test_not_yet_finished_free_session_keeps_running(conn, kw):
    _live(**kw)
    assert [r["bucket"] for r in _flow(conn)] == ["run"]


def test_issue_session_is_not_touched(conn):
    """이슈 있는 산 세션은 지금 규칙 그대로다 — 턴이 끝나도 `rest` 가 아니고 끄기 폼도 없다."""
    iid = tracker.create(conn, "일", size="S")
    tracker.add_session(conn, iid, "i1", claude_sid=f"{BG}-1111-4222-8333-444444444444", bg_id=BG)
    _live()
    [r] = _rows(conn)
    assert r["iid"] == iid and r["kind"] != "rest" and not r["stop"] and sl.stop_form(r, "t") == ""


# ── 끄기 단추 ──

def test_stop_form_on_sheet_and_session_screen(conn):
    _live()
    sheet = flow_view.row_html(_flow(conn)[0], token="tok", now=NOW)
    assert sheet.count('action="/sessions/stop"') == 1 and 'name="back" value="flow"' in sheet
    assert f'name="bg_id" value="{BG}"' in sheet and 'name="seen" value="rest"' in sheet and "일을 마친 세션이다" in sheet
    frag = sl.render_steps_fragment({"s": [BG]}, token="tok", now=NOW)
    assert frag.count('action="/sessions/stop"') == 1 and 'name="back"' not in frag and "초안을 보냈다" in frag


def test_interactive_session_has_no_stop(conn):
    _live(kind="interactive", job=None, status="busy")
    assert "/sessions/stop" not in flow_view.row_html(_flow(conn)[0], token="tok", now=NOW)
    assert "/sessions/stop" not in sl.render_steps_fragment({"s": [BG]}, token="tok", now=NOW)


def test_stop_ask_says_what_the_session_is_doing():
    ask = {k: sl.stop_ask({"title": "x", "group": g, "kind": k}) for g, k in
           (("work", "working"), ("work", "quiet"), ("wait", "ask"), ("ended", "rest"), ("unknown", "transcript"))}
    assert "지금 일하는 중이다" in ask["working"] and "마치지 않았고" in ask["quiet"] and "답을 기다리는" in ask["ask"]
    assert "멈춘다" not in ask["rest"] and "확인하지 못했다" in ask["transcript"]


# ── 서버 ──

def _post(monkeypatch, state="done", gone=True, agents=True, **form):
    row = {"id": BG, "sid": "", "name": "", "kind": "background", "cwd": "", "state": state, "status": ""}
    monkeypatch.setattr(console, "live_agents", lambda force=False: {BG: row} if agents else {})
    stopped, dropped = [], []
    reg = os.path.join(os.environ["WATCHDOG_CLAUDE_SESSIONS"], "4242.json")

    def stop(bg):
        stopped.append(bg)
        if gone:
            os.remove(reg)
        return gone, "stopped" if gone else "No job matching"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    monkeypatch.setattr(sl, "drop_list_cache", lambda: dropped.append(1))
    code, body, loc = console.handle_sessions_stop({"bg_id": [BG], **{k: [v] for k, v in form.items()}})
    return code, body, loc, stopped, bool(dropped)


@pytest.mark.parametrize("form,want", [(dict(back="flow"), "/issues"), ({}, "/sessions?view=rounds"),
                                       (dict(back="https://evil.example"), "/sessions?view=rounds")])
def test_stop_returns_to_the_screen_and_drops_the_list_cache(monkeypatch, form, want):
    _live()
    code, _body, loc, stopped, dropped = _post(monkeypatch, seen="rest", **form)
    assert (code, loc, stopped, dropped) == (200, want, [BG], True)


def test_stop_refuses_when_the_finished_session_started_again(monkeypatch):
    _live(status="busy", job="working")
    code, body, loc, stopped, _d = _post(monkeypatch, state="working", seen="rest", back="flow")
    assert (code, loc, stopped) == (409, "", []) and "끄지 않았다" in body
    assert _post(monkeypatch, state="working", seen="live")[3] == [BG]          # 일하는 중이라고 듣고 누른 것은 끈다


def test_stop_refuses_while_a_background_shell_runs(monkeypatch):
    """턴은 끝났고 백그라운드 셸이 도는 세션 — CLI 목록은 `done` 이라 해도 「마친 세션」으로 묻고 끄지 않는다(리뷰 지적)."""
    _live(status="shell")
    assert _post(monkeypatch, state="done", seen="rest")[0::3] == (409, [])


def test_server_refuses_an_interactive_session_missing_from_the_cli_list(monkeypatch):
    _live(kind="interactive", job=None, status="busy")
    code, body, loc, stopped, _d = _post(monkeypatch, agents=False, seen="live", back="flow")
    assert (code, loc, stopped) == (403, "", []) and "대화형" in body


def test_finished_free_rows_get_their_own_head_below_issue_layers(conn):
    _live()
    [f] = _flow(conn)
    iid = tracker.create(conn, "닫은 일", size="S")
    tracker.update(conn, iid, state="done")
    html = flow_view.render_list(_flow(conn), token="t", now=NOW, tab="done")      # 끝난 행은 「끝남」 탭에 선다(이슈 #20361 list_tab)
    assert "· 마치고 쉬는 중" in html and "· 마치고 쉬는 중" not in flow_view.render_list([f], token="t", now=NOW, tab="done")


def test_second_press_goes_back_instead_of_a_dead_end(monkeypatch):
    os.makedirs(os.environ["WATCHDOG_CLAUDE_SESSIONS"], exist_ok=True)
    assert _post(monkeypatch, agents=False, seen="rest", back="flow")[:3] == (200, "", "/issues")


def test_stop_failure_is_said(monkeypatch):
    _live()
    code, body, loc, _s, _d = _post(monkeypatch, gone=False, seen="rest", back="flow")
    assert loc == "" and "종료됐는지 알 수 없다" in body


# ── 배치 세션은 원래 이름으로 안다(이슈 #20277) ──

def test_batch_session_row_carries_its_registry_name_and_takes_the_job_lane(conn):
    """제목은 잡 state 의 이름(요약으로 바뀔 수 있다)이고, `batch-` 판정은 등록부의 원래 이름으로 한다 — 줄은 이슈 목록 갈래가 아니다."""
    _live(job="working", status="busy", name="batch-edge-push")
    [r] = _rows(conn)
    assert r["name"] == "batch-edge-push" and r["title"] == "메일 초안"
    [f] = _flow(conn)
    assert f["job"] == "batch" and flow.tab_key(f) == "job"


def test_nameless_registry_falls_back_to_the_job_name_and_hand_sessions_are_not_batch(conn):
    _live(job="working", status="busy")
    [r] = _rows(conn)
    assert r["name"] == "메일 초안"                        # 등록부 이름이 없으면 잡 state 의 이름
    [f] = _flow(conn)
    assert f["job"] == "" and flow.tab_key(f) == "work"


# ── 「대화로 열기」(이슈 #20544 판 2) ──

def test_open_form_stands_only_for_a_row_the_server_would_adopt():
    row = {"sid": "aaaa2005-1111-4222-8333-444444444444", "talk": True}
    html = sl.open_form(row, "tok", cls="btn sm")
    assert 'action="/talk/open"' in html and 'name="sid" value="aaaa2005-1111-4222-8333-444444444444"' in html
    assert 'name="token" value="tok"' in html and "대화로 열기" in html
    assert sl.open_form({"sid": "x", "talk": False}, "tok") == "" and sl.open_form({"sid": "x"}, "tok") == ""


@pytest.mark.parametrize("can", [True, False])
def test_free_session_row_carries_the_same_verdict_as_the_adopt_rule(conn, monkeypatch, can):
    import plainoutside
    asked = []
    monkeypatch.setattr(plainoutside, "can", lambda c, sid, *a, **k: asked.append(sid) or can)
    _live(kind="interactive", job=None, status="busy")
    [r] = _rows(conn)
    assert r["talk"] is can and asked and asked[0].startswith(BG)
    sheet = flow_view.row_html(_flow(conn)[0], token="tok", now=NOW)
    assert ("/talk/open" in sheet and "대화로 열기" in sheet) is can
    frag = sl.render_steps_fragment({"s": [BG]}, token="tok", now=NOW)
    assert ("/talk/open" in frag) is can
    assert "/sessions/stop" not in sheet                     # 대화형이라 끄기 폼은 어느 쪽에도 없다


def test_a_session_with_an_issue_gets_no_open_button(conn, monkeypatch):
    import plainoutside
    monkeypatch.setattr(plainoutside, "can", lambda *a, **k: True)
    iid = tracker.create(conn, "일", size="S")
    tracker.add_session(conn, iid, "i1", claude_sid=f"{BG}-1111-4222-8333-444444444444", bg_id=BG)
    _live()
    [r] = _rows(conn)
    assert r["iid"] == iid and not r.get("talk")
    assert "/talk/open" not in flow_view.row_html(_flow(conn)[0], token="tok", now=NOW)
