"""터미널에서 연 세션을 사람이 화면에서 끈다(이슈 #20729).

지키는 것: 확인 글이 말한 그 프로세스에만 신호가 간다(pid 재사용·다시 연 세션·그새 움직인 세션은 끄지 않는다) · Claude 만 끝나고 셸은 남는다 ·
세션이 부른 요청은 거절한다 · `termend.end` 를 부르는 자리는 화면의 끄기 하나뿐이다(#20544 의 막이는 `test_terminal_keep.py` 가 지킨다)."""
import datetime as dt
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

import pytest
from transcript_data import answer, lines, turn_end, turn_user

import auth
import console
import dispatch
import flow
import flow_view
import issues
import sessguard
import sessionlist as sl
import termend
import tracker

SID = "7e570729-1111-4222-8333-444444444444"
BG = SID[:8]
NOW = dt.datetime(2026, 12, 25, 20, 0, 0)
WD = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _ms(ago_min):
    return int((NOW - dt.timedelta(minutes=ago_min)).timestamp() * 1000)


def _reg(pid, start, *, status="idle", ago=2 * 1440 + 30, sid=SID, **more):
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{pid}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "sessionId": sid, "procStart": start, "status": status, "kind": "interactive", "name": "watchdog-cc",
                   "cwd": "/srv/app", "startedAt": _ms(ago + 5), "statusUpdatedAt": _ms(ago), **more}, f)
    return path


def _talk(*rows):
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-srv-app")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{SID}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines(rows))


def _said():
    at = "2026-12-23T10:30:00.000Z"
    _talk(turn_user("로그를 봐 줘", "p1", ts=at), answer("봤다.", ts=at), turn_end(ts=at))


@pytest.fixture
def shell():
    """셸과 그 안에서 도는 프로세스 하나 — `shell(코드)` → (셸, 안쪽 pid, 시작 시각). 안쪽이 끝나면 셸이 `back` 을 찍고 산다."""
    made = []

    def make(code="import time; time.sleep(60)"):
        sh = subprocess.Popen(["bash", "-c", '"$0" -c "$1"; echo back; exec sleep 60', sys.executable, "print('up', flush=True); " + code],
                              stdout=subprocess.PIPE, text=True, start_new_session=True)
        made.append(sh)
        assert sh.stdout.readline() == "up\n"
        pid = int(subprocess.run(["pgrep", "-P", str(sh.pid)], capture_output=True, text=True, check=True).stdout)
        return sh, pid, sessguard.proc_start(pid)
    yield make
    for sh in made:
        try:
            os.killpg(sh.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        sh.wait()
        sh.stdout.close()


# ── 신호 ──

def test_end_stops_only_the_inner_process_and_the_shell_lives(shell):
    sh, pid, start = shell()
    _reg(pid, start)
    assert termend.end(BG, SID, start) == (True, "")
    assert sh.stdout.readline() == "back\n" and sh.poll() is None and sessguard.proc_start(pid) is None


def test_end_finishes_a_process_suspended_with_ctrl_z(shell):
    """Ctrl+Z 로 멈춘 Claude 는 SIGTERM 을 받고도 다시 멈춘다(실측) — 그때만 SIGKILL 이다."""
    again = ("import os,signal,time; signal.signal(signal.SIGTERM, lambda *a: os.kill(os.getpid(), signal.SIGSTOP)); "
             "print('ready', flush=True); time.sleep(60); time.sleep(60)")
    sh, pid, start = shell(again)
    assert sh.stdout.readline() == "ready\n"
    os.kill(pid, signal.SIGSTOP)
    _reg(pid, start)
    assert termend.end(BG, SID, start) == (True, "")
    assert sh.stdout.readline() == "back\n" and sh.poll() is None


def test_end_never_kills_hard_a_running_process_that_ignores_the_signal(shell, monkeypatch):
    sh, pid, start = shell("import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(60)")
    assert sh.stdout.readline() == "ready\n"
    monkeypatch.setattr(termend, "WAIT_S", 0.3)
    _reg(pid, start)
    ok, why = termend.end(BG, SID, start)
    assert not ok and "안 끝났다" in why and sessguard.proc_start(pid) == start


def test_end_does_not_kill_hard_a_suspended_process_that_runs_again(shell, monkeypatch):
    """깨우니 다시 돈다 — 늦게 끝나는 중일 수 있어 SIGKILL 을 보내지 않는다."""
    sh, pid, start = shell("import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(60)")
    assert sh.stdout.readline() == "ready\n"
    os.kill(pid, signal.SIGSTOP)
    monkeypatch.setattr(termend, "WAIT_S", 0.3)
    _reg(pid, start)
    ok, why = termend.end(BG, SID, start)
    assert not ok and "안 끝났다" in why and sessguard.proc_start(pid) == start


def test_end_sends_nothing_when_the_pid_or_the_session_is_not_the_one_shown(shell, monkeypatch):
    _sh, pid, start = shell()
    sent = []
    monkeypatch.setattr(termend.signal, "pidfd_send_signal", lambda *a: sent.append(a))
    _reg(pid, "1")                                             # 등록부의 시작 시각이 지금 프로세스와 다르다 — pid 를 재사용한 남의 것
    assert termend.end(BG, SID, "1") == (False, termend.GONE)
    _reg(pid, start)
    assert termend.end(BG, SID, "1") == (False, termend.GONE)              # 화면이 본 것은 다른 프로세스였다
    assert termend.end(BG, SID, "") == (False, termend.GONE)               # 무엇을 봤는지 모르면 끄지 않는다
    assert termend.end(BG, SID[:-1] + "5", start) == (False, termend.MOVED)
    _reg(pid, start, kind="bg", jobId=BG)
    assert termend.end(BG, SID, start) == (False, termend.GONE)            # 백그라운드 세션은 이 길이 아니다
    assert sent == []


def test_end_rereads_the_registry_after_it_holds_the_process(shell, monkeypatch):
    """프로세스를 잡는 사이에 `/clear` 로 다른 대화가 됐다 — 보내지 않는다."""
    _sh, pid, start = shell()
    _reg(pid, start)
    sent, real = [], os.pidfd_open

    def slow(p):
        fd = real(p)
        _reg(pid, start, sid="99990729-1111-4222-8333-444444444444")
        return fd
    monkeypatch.setattr(termend.os, "pidfd_open", slow)
    monkeypatch.setattr(termend.signal, "pidfd_send_signal", lambda *a: sent.append(a))
    assert termend.end(BG, SID, start) == (False, termend.MOVED) and sent == []


def test_only_the_screen_handler_calls_end():
    """배치·정리·인계·모델 바꾸기가 이 길을 부르면 #20544 의 막이가 풀린다. 부르는 자리는 `console.py` 하나다."""
    hits = []
    for p in [*WD.glob("*.py"), *WD.glob("plugins/**/*.py"), *(x for x in (WD / "bin").iterdir() if x.is_file())]:
        text = p.read_text(encoding="utf-8", errors="replace")
        if p.name != "termend.py" and re.search(r"termend\.end\b|from termend import", text):
            hits.append(p.name)
    assert hits == ["console.py"]


# ── 목록 ──

def _rows(conn):
    return sl.list_rows(conn, now=NOW)[0]


def _flow(conn):
    got = flow.collect(conn, now=NOW, branches=False)
    return flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})


@pytest.fixture
def alive(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")


def test_an_empty_terminal_session_says_what_it_is_and_is_not_in_progress(conn, alive):
    _reg(4242, "100")
    [r] = _rows(conn)
    assert (r["title"], r["group"], r["kind"], r["status"], r["stop"]) == \
        ("watchdog-cc", "ended", "rest", "터미널에서 연 빈 세션 · 이틀째 쉼", True)
    [f] = _flow(conn)
    assert (f["bucket"], f["now"], f["status"], f["why"]) == ("done", "", *["터미널에서 연 빈 세션 · 이틀째 쉼"] * 2)
    html = flow_view.render_list([f], token="t", now=NOW, tab="done")
    assert "상태 모름" not in html and "단계 모름" not in html
    assert f["lead"] == "" and r["g"] == "unk" and "끝남" not in flow_view.row_html(f, token="t", now=NOW)      # 아직 켜져 있다


def test_an_empty_session_left_on_a_menu_is_resting_too(conn, alive):
    _reg(4242, "100", status="waiting", waitingFor="dialog open")
    assert _rows(conn)[0]["status"] == "터미널에서 연 빈 세션 · 이틀째 쉼"


@pytest.mark.parametrize("ago,said", [(0, "방금까지 씀"), (12, "12분째 쉼"), (200, "3시간째 쉼"), (1500, "하루째 쉼"), (5 * 1440, "5일째 쉼"),
                                      (40 * 1440, "40일째 쉼")])
def test_a_resting_terminal_session_with_a_conversation(conn, alive, ago, said):
    _said()
    _reg(4242, "100", ago=ago)
    [r] = _rows(conn)
    assert (r["group"], r["status"]) == ("ended", f"터미널에서 연 세션 · {said}")
    assert [f["bucket"] for f in _flow(conn)] == ["done"]


@pytest.mark.parametrize("status", ["busy", "shell"])
@pytest.mark.parametrize("talked", [True, False])
def test_a_working_terminal_session_stays_in_progress(conn, alive, status, talked):
    if talked:
        _said()
    _reg(4242, "100", status=status, ago=1)
    [r] = _rows(conn)
    assert r["group"] == "work" and r["status"].startswith("터미널에서 연 ") and r["status"].endswith("· 일하는 중")
    [f] = _flow(conn)
    assert f["bucket"] == "run" and "일하는 중" in f["status"]


def test_a_registry_without_a_status_is_not_called_resting(conn, alive):
    _reg(4242, "100", status="")
    [r] = _rows(conn)
    assert r["group"] == "unknown" and r["status"] == "터미널에서 연 빈 세션 · 일하는지 모른다"


def test_a_folder_named_like_a_batch_does_not_hide_the_session(conn, alive):
    _reg(4242, "100", name="batch-tools-cc")
    assert flow.tab_key(_flow(conn)[0]) == "work"


def test_talked_reads_the_transcript_not_its_existence(tmp_path):
    import plainoutside
    p = tmp_path / "a.jsonl"
    p.write_text(json.dumps({"type": "user", "entrypoint": "cli", "message": {"role": "user", "content": "<command-name>/model</command-name>"}}) + "\n")
    assert not plainoutside.talked(str(p))
    p.write_text(lines([turn_user("안녕", "p1", ts="2026-12-23T10:30:00.000Z")]))
    assert plainoutside.talked(str(p))
    assert plainoutside.talked(str(tmp_path / "none.jsonl"))       # 못 읽으면 있다고 한다 — 빈 세션이라고 잘못 말하지 않는다


def _peer(at="2026-12-23T10:30:00.000Z"):
    """다른 세션의 글만 받고 일한 기록 — 사람이 친 글은 없다."""
    _talk(turn_user("Another Claude session sent a message: make 를 돌려 줘", "p1", ts=at), answer("돌린다.", ts=at))


def test_a_session_that_only_worked_for_another_session_is_not_called_empty(conn, alive):
    _peer()
    _reg(4242, "100")
    assert _rows(conn)[0]["status"] == "터미널에서 연 세션 · 이틀째 쉼" and "나눈 대화: 있다. 기록은 남는다" in _ask(conn)


def test_a_permission_prompt_is_a_wait_even_without_a_transcript(conn, alive):
    _reg(4242, "100", status="waiting", waitingFor="permission prompt", ago=30)
    assert _ask(conn)[0].startswith("그 터미널에서 답을 기다리는 중이다")
    assert _rows(conn)[0]["kind"] != "rest"


@pytest.mark.parametrize("job,status,want", [("blocked", "idle", "이틀째 쉼"), ("done", "busy", "일하는 중")])
def test_an_old_job_left_by_the_background_life_does_not_speak(conn, alive, monkeypatch, job, status, want):
    """백그라운드로 돌던 세션을 터미널에서 다시 열었다 — 옛 잡의 물음이나 끝남이 지금 상태를 덮지 않는다."""
    monkeypatch.setattr(sl, "job_state", lambda bg: {"state": job, "tempo": "blocked" if job == "blocked" else "idle", "detail": "옛 물음",
                                                     "updatedAt": "2026-12-20T00:00:00.000Z"})
    monkeypatch.setattr(sl, "timeline_last", lambda bg: ("2026-12-20T00:00:00.000Z", job))
    _said()
    _reg(4242, "100", status=status)
    assert _rows(conn)[0]["status"] == f"터미널에서 연 세션 · {want}"


# ── 확인 글과 폼 ──

def _ask(conn):
    row = _rows(conn)[0]
    return sl.stop_ask(row, NOW).split("\n")


def test_ask_gives_what_a_person_needs_to_decide(conn, alive):
    _reg(4242, "100", cwd=os.path.expanduser("~/git/app"))
    got = _ask(conn)
    assert got[0] == "이틀째 쉬고 있다."
    assert got[2:7] == ["터미널에서 연 세션 「watchdog-cc」", "연 때: 12월 23일 19:25 (2일 전)", "마지막 움직임: 12월 23일 19:30 (2일 전)",
                        "폴더: ~/git/app", "나눈 대화: 없다"]
    assert "셸은 남는다" in got[-1]


@pytest.mark.parametrize("kw,first", [(dict(status="busy", ago=60), "지금 일하는 중이다"), (dict(status="shell", ago=60), "지금 일하는 중이다"),
                                      (dict(ago=3), "방금까지 쓰던 세션이다"), (dict(status="waiting", ago=60), "그 터미널에서 답을 기다리는 중이다"),
                                      (dict(status=""), "일하는 중인지 확인하지 못했다")])
def test_ask_says_busy_or_just_used_first(conn, alive, kw, first):
    _said()
    _reg(4242, "100", **kw)
    got = _ask(conn)
    assert got[0].startswith(first) and "나눈 대화: 있다. 기록은 남는다" in got


def test_the_form_stands_on_the_sheet_and_the_session_screen_and_names_the_process(conn, alive):
    _reg(4242, "100")
    sheet = flow_view.row_html(_flow(conn)[0], token="tok", now=NOW)
    frag = sl.render_steps_fragment({"s": [BG]}, token="tok", now=NOW)
    for html in (sheet, frag):
        assert html.count('action="/sessions/stop"') == 1 and 'name="start" value="100"' in html
        assert f'name="was" value="{_ms(2 * 1440 + 30)}"' in html and 'name="seen" value="rest"' in html and "나눈 대화" in html
        assert "「watchdog-cc」" in html and "이틀째 쉬고 있다" in html        # 화면의 시각으로 센다 — 오늘 날짜로 세면 날이 갈수록 어긋난다(이슈 #20747)


def test_a_terminal_session_with_an_issue_can_be_ended_from_the_session_screen(conn, alive):
    iid = tracker.create(conn, "일", size="S")
    tracker.add_session(conn, iid, "i1", claude_sid=SID, bg_id=BG)
    _said()
    _reg(4242, "100")
    frag = sl.render_steps_fragment({"s": [BG]}, token="tok", now=NOW)
    assert frag.count('action="/sessions/stop"') == 1 and "이틀째 쉬고 있다" in frag


def test_a_terminal_session_of_another_pc_has_no_form(conn, alive):
    row = dict(sessguard._read_row(dict(pid=1, sessionId=SID, kind="interactive", status="idle", statusUpdatedAt=_ms(60)))[1], pc="w1")
    sig = sl.collect(conn, sl.Round(None, 0, 0, BG, SID, "", "", ""), registry=[row], now=NOW, issue=None, issue_live=True, latest=True)
    assert not sig.stop


# ── 서버 ──

@pytest.fixture
def ended(monkeypatch):
    calls = []
    monkeypatch.setattr(termend, "end", lambda *a: calls.append(a) or (True, ""))
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("터미널 세션에 `claude stop` 을 보냈다"))
    monkeypatch.setattr(console, "live_agents", lambda force=False: {})
    return calls


def _post(**form):
    got = {"bg_id": BG, "start": "100", "was": str(_ms(2 * 1440 + 30)), "seen": "rest", "back": "flow", **form}
    return console.handle_sessions_stop({k: [v] for k, v in got.items() if v is not None})


def test_the_confirmed_press_ends_it_and_goes_back(conn, alive, ended):
    _reg(4242, "100")
    assert _post() == (200, "", "/issues") and ended == [(BG, SID, "100")]


@pytest.mark.parametrize("reg,form,why", [
    (dict(status="busy"), {}, termend.MOVED),                                  # 쉰다고 들었는데 일을 시작했다
    (dict(ago=1), {}, termend.MOVED),                                          # 쉬는 사이 누가 한 번 더 썼다
    ({}, dict(start="77"), termend.MOVED),                                     # 같은 대화를 다른 터미널에서 다시 열었다
    ({}, dict(start=None), termend.UNSEEN)])                                   # 확인 글을 안 본 폼
def test_the_press_is_refused_when_the_session_is_not_as_shown(conn, alive, ended, reg, form, why):
    _reg(4242, "100", **reg)
    code, body, loc = _post(**form)
    assert (code, loc, ended) == (409, "", []) and why in body


def test_a_busy_session_is_ended_when_the_person_was_told_so(conn, alive, ended):
    _reg(4242, "100", status="busy", ago=1)
    assert _post(seen="live", was="5")[0] == 200 and len(ended) == 1


def test_a_session_cannot_press_it(conn, alive, ended, monkeypatch):
    _reg(4242, "100")
    monkeypatch.setattr(auth, "session_caller", lambda: True)
    code, body, _loc = _post()
    assert code == 403 and termend.NOT_YOU in body and ended == []


def test_a_cli_with_a_session_mark_cannot_press_it(conn, alive, ended):
    _reg(4242, "100")
    tracker.set_src("cli", "x", "abcd1234")
    try:
        assert _post()[0] == 403 and ended == []
    finally:
        tracker.clear_src()


def test_a_failed_end_is_said(conn, alive, ended, monkeypatch):
    _reg(4242, "100")
    monkeypatch.setattr(termend, "end", lambda *a: (False, "안 끝났다"))
    code, body, loc = _post()
    assert loc == "" and "끄지 않았다" in body and "안 끝났다" in body


def test_messages_waiting_for_a_bound_session_are_withdrawn(conn, alive, ended, monkeypatch):
    """이슈에 붙은 세션이면 그 세션으로 갈 글을 거두는 길로 끈다 — 두면 관제소가 끈 세션을 다시 띄운다."""
    iid = tracker.create(conn, "일", size="S")
    tracker.add_session(conn, iid, "i1", claude_sid=SID, bg_id=BG)
    _reg(4242, "100")
    seen, real = [], issues._stop_and_withdraw
    monkeypatch.setattr(issues, "_stop_and_withdraw", lambda i, bg, stop: seen.append(i) or real(i, bg, stop))
    assert _post()[0] == 200 and seen == [iid] and ended == [(BG, SID, "100")]


def test_the_withdrawn_messages_are_those_of_the_issue_on_the_row(conn, alive, ended, monkeypatch):
    """이슈 둘에 붙은 세션 — 목록의 행이 선 이슈로 거둔다."""
    ids = [tracker.create(conn, t, size="S") for t in ("먼저", "나중")]
    for i in ids:
        tracker.add_session(conn, i, "x", claude_sid=SID, bg_id=BG)
    _reg(4242, "100")
    seen = []
    monkeypatch.setattr(issues, "_stop_and_withdraw", lambda i, bg, stop: seen.append(i) or stop(bg))
    assert _post()[0] == 200 and seen == [sl.primary_issue(conn, BG)]


def test_the_stop_path_of_everyone_else_still_refuses(alive):
    """화면의 이 길이 생겨도 `dispatch._stop_now` 의 막이는 그대로다."""
    _reg(4242, "100")
    assert dispatch._stop_now(BG) == (False, dispatch.TERMINAL_KEEP)
