"""감독과 구동기(`ar_super`·`ar_driver`·`ar_state`, 이슈 #20637) — 진짜 감독 프로세스에 가짜 OpenCode 를 물려 잰다.

계약의 성질(핵심이 기대는 것)은 핵심의 `tests/test_driver_contract.py` 가 잰다. 여기는 이 구동기만의 것이다."""
import contextlib
import fcntl
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ar_helpers  # noqa: E402
from ar_helpers import until  # noqa: E402

import claude_run  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import permask  # noqa: E402
import tracker  # noqa: E402
import transcript  # noqa: E402

import ar_box  # noqa: E402
import ar_conf  # noqa: E402
import ar_driver  # noqa: E402
import ar_set  # noqa: E402
import ar_state  # noqa: E402
import ar_super  # noqa: E402


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (True, ""))
    ar_helpers.api_specs()
    yield ar_helpers.api_driver(monkeypatch, tmp_path)
    ar_helpers.reap()


def start(d, text="안녕", **kw):
    got = d.start(text, "i1x1", **{"cwd": "/tmp", "skip_perms": True, **kw})
    assert got.rc == 0, got.out
    return got.id8, ar_state.sid_of(got.id8)


def rest(d, id8, status="idle"):
    return until(lambda: (r := d.session_row(id8)) and r["status"] == status and r, why=status)


def says(d, sid):
    return [t["last_say"] for t in transcript.turns(transcript.tail_rows(d.rows(sid)))]


def asks():
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM perm_ask ORDER BY id")]
    finally:
        conn.close()


def set_state(rid, state):
    conn = tracker.connect()
    conn.execute("UPDATE perm_ask SET state=? WHERE id=?", (state, rid))
    conn.commit()
    conn.close()


def dead(pid):
    return not ar_state.proc_start(pid)


# ------------------------------------------------- 쉼 끄기와 이어 띄우기

def test_idle_session_goes_down_and_resumes_from_the_same_store(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, idle=0.3)
    id8, sid = start(api)
    pid = ar_state.read(sid)["pid"]
    row = until(lambda: (r := api.session_row(id8)) and r["pid"] == 0 and r)
    until(lambda: dead(pid))
    assert row["state"] == "done" and not os.path.exists(ar_state.sock_path(sid)) and api.live() == []
    ar_helpers.set_knobs(monkeypatch)
    got = api.resume(sid, "둘째", "/tmp")
    assert got == (True, "이어 띄웠다", id8, "")
    rest(api, id8)
    assert len(says(api, sid)) == 2
    again = api.session_row(id8)
    assert again["pid"] not in (0, pid) and again["started_at"] >= row["started_at"]


def test_decision_answer_brings_a_rested_session_back(api, monkeypatch):
    """핵심의 답 길이 진짜 구동기로 이어진다 — 쉬어 내려간 세션이 앞 대화 그대로 떠서 사람 답을 읽는다."""
    import batch
    import dispatch
    import helpers
    monkeypatch.setattr(dispatch, "resume_claude", helpers._REAL_RESUME_CLAUDE)
    ar_helpers.set_knobs(monkeypatch, idle=0.3)
    id8, sid = start(api)
    until(lambda: (r := api.session_row(id8)) and r["pid"] == 0 and r["state"] == "done")
    ar_helpers.set_knobs(monkeypatch)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "답을 기다리는 이슈", size="S")
        tracker.add_session(conn, iid, "i1x1", claude_sid=sid, bg_id=id8)
        did = tracker.add_decision(conn, iid, title="어느 쪽", body="본문", options=["가", "나"])
        tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
        assert batch.resume_on_decision(conn, iid, by="user", source="answer")[0] == "delivered"
    finally:
        conn.close()
    rest(api, id8)
    first, answer = [str(r["message"]["content"]) for r in transcript.tail_rows(api.rows(sid)) if r["type"] == "user"]
    assert "안녕" in first and f"{iid}.1 어느 쪽 → 1) 가" in answer


def test_once_runs_one_turn_and_ends(api):
    got = api.start("안녕", "i1x1", cwd="/tmp", once=True)
    assert got.rc == 0 and got.id8 == ""
    sid, = until(ar_state.recorded)
    row = until(lambda: (r := api.session_row(sid[:8])) and r["pid"] == 0 and r)
    assert row["state"] == "done" and len(says(api, sid)) == 1
    assert row["resumable"] is False            # 답을 받으려고 다시 뜨지 않는다


def test_a_text_that_arrives_while_resting_keeps_it_up(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, idle=1.0)
    id8, sid = start(api)
    for i in range(4):
        rest(api, id8)
        time.sleep(0.4)
        api.send(ar_state.sock_path(sid), f"글 {i}")
    rest(api, id8)
    assert len(says(api, sid)) == 5


# ------------------------------------------------- 끝내기와 죽기

def test_stop_cuts_the_turn_and_takes_everything_down(api):
    id8, sid = start(api, "SLOW")
    rest(api, id8, "busy")
    pid = ar_state.read(sid)["pid"]
    box = until(lambda: subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split())
    t0 = time.monotonic()
    assert api.stop(id8) == (True, f"멈췄다: {id8}")
    assert time.monotonic() - t0 < 10 and dead(pid) and all(dead(p) for p in box)
    row = api.session_row(id8)
    assert (row["pid"], row["state"], row["sock"]) == (0, "stopped", "")
    turn, = transcript.turns(transcript.tail_rows(api.rows(sid)))
    assert turn["end"]["why"] == "interrupt"
    assert api.stop(id8)[0] is True and api.session_row(id8)["state"] == "stopped"


def test_killed_supervisor_takes_the_box_and_reads_as_cut_off(api):
    id8, sid = start(api, "SLOW")
    rest(api, id8, "busy")
    pid = ar_state.read(sid)["pid"]
    box = until(lambda: subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split())
    os.kill(pid, signal.SIGKILL)
    until(lambda: dead(pid) and all(dead(p) for p in box))
    assert api.live() == [] and not os.path.exists(ar_state.sock_path(sid))
    row = api.session_row(id8)
    assert (row["pid"], row["state"]) == (0, "working")
    with pytest.raises(driver.DriverError, match="끝났다"):
        api.send(ar_state.sock_path(sid), "글")
    assert api.resume(sid, "이어서", "/tmp").ok
    rest(api, id8)
    got = transcript.turns(transcript.tail_rows(api.rows(sid)))
    assert len(got) == 2 and got[0]["superseded"] and got[1]["end"]


def test_stop_on_a_cut_off_session_closes_it(api):
    id8, sid = start(api, "ASK", skip_perms=False)
    rest(api, id8, "waiting")
    os.kill(ar_state.read(sid)["pid"], signal.SIGKILL)
    until(lambda: api.live() == [])
    assert api.stop(id8)[0] is True
    assert api.session_row(id8)["state"] == "stopped" and [a["state"] for a in asks()] == ["expired"]


def test_supervisor_that_does_not_answer_is_killed(api, monkeypatch):
    id8, sid = start(api)
    rest(api, id8)
    pid = ar_state.read(sid)["pid"]
    os.kill(pid, signal.SIGSTOP)
    monkeypatch.setattr(ar_driver, "STOP_SEC", 0.3)
    monkeypatch.setattr(ar_driver, "KILL_SEC", 5)
    try:
        assert api.stop(id8)[0] is True and dead(pid) and api.session_row(id8)["state"] == "stopped"
    finally:
        if not dead(pid):
            os.kill(pid, signal.SIGCONT)


def test_box_that_dies_alone_ends_the_session(api):
    id8, sid = start(api, "SLOW")
    rest(api, id8, "busy")
    kid, = subprocess.run(["pgrep", "-P", str(ar_state.read(sid)["pid"])], capture_output=True, text=True).stdout.split()
    os.kill(int(kid), signal.SIGKILL)
    until(lambda: api.live() == [])
    assert api.session_row(id8)["state"] == "working"
    assert "상자가 스스로 끝났다" in open(ar_state.path(sid, ".log")).read()


def test_only_one_supervisor_per_store(api):
    """동시에 이어 띄우면 하나만 서고, 진 쪽의 글도 잃지 않거나 못 넣었다고 말한다."""
    id8, sid = start(api)
    rest(api, id8)
    api.stop(id8)
    got = []
    ts = [threading.Thread(target=lambda i=i: got.append((i, api.resume(sid, f"동시 {i}", "/tmp")))) for i in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rest(api, id8)
    assert len(subprocess.run(["pgrep", "-f", f"fake_super.py {sid}"], capture_output=True, text=True).stdout.split()) == 1
    rows = [r["message"]["content"] for r in transcript.tail_rows(api.rows(sid)) if r["type"] == "user"]
    assert sorted(rows[1:]) == sorted(f"동시 {i}" for i, r in got if r.ok) and any(r.ok for _i, r in got)


# ------------------------------------------------- 띄우기 실패

def test_failed_boot_leaves_nothing(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, boot_fail=True)
    got = api.start("안녕", "i1x1", cwd="/tmp")
    assert got.rc == 1 and got.id8 == "" and "가짜 상자가 뜨다 죽는다" in got.out
    assert api.live(ended=True) == [] and os.listdir(ar_state.folder()) == [".lock"]
    assert os.listdir(ar_box.ar_conf.root("box")) == []


def test_failed_resume_keeps_how_it_ended(api, monkeypatch):
    id8, sid = start(api)
    rest(api, id8)
    os.kill(ar_state.read(sid)["pid"], signal.SIGKILL)
    until(lambda: api.live() == [])
    ar_helpers.set_knobs(monkeypatch, boot_fail=True)
    got = api.resume(sid, "이어서", "/tmp")
    assert not got.ok and "뜨다 죽는다" in got.out and api.session_row(id8)["state"] == "working"


def test_places_that_are_off_say_why(api, monkeypatch, tmp_path):
    site = tmp_path / "off.toml"
    site.write_text(ar_helpers.SITE + 'key_file = "/nowhere/key"\n')
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    assert api.models()[:4] == ((), (), "", {}) and "키 파일이 없다" in api.models().why
    got = api.start("안녕", "i1x1", cwd="/tmp")
    assert got.rc == 1 and "키 파일이 없다" in got.out


def test_start_says_why_the_machine_cannot(api, monkeypatch):
    monkeypatch.setattr(ar_driver, "why_not", lambda: "bwrap 이 없다")
    assert "bwrap 이 없다" in api.start("안녕", "i1x1").out and ar_state.sids() == []


def test_start_tells_what_the_box_lacks(api, tmp_path):
    got = api.start("안녕", "i1x1", cwd=str(tmp_path))
    assert "git 저장소가 아니다" in got.out


def test_model_and_effort_reach_the_supervisor(api):
    _id8, sid = start(api, model="lab/big", effort="high")
    s = ar_state.read(sid)
    assert (s["model"], s["effort"], s["cwd"]) == ("lab/big", "high", "/tmp")
    assert api.models()[:4] == (("lab/small", "lab/big"), ("low", "high"), "lab/small",
                            {"lab/small": ("low", "high"), "lab/big": ("low", "high")})


def test_models_say_what_each_model_accepts(api, monkeypatch, tmp_path):
    site = tmp_path / "each.toml"
    site.write_text(ar_helpers.SITE + 'model_efforts = { small = ["medium"], big = [] }\n'
                    '[plugins.apirun.places.free]\nbase_url = "http://127.0.0.1:9/v1"\nmodels = ["any"]\n')
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    got = api.models()
    assert got.efforts == ("low", "high", "medium")        # 모델 표에만 있는 단계도 고를 수 있다
    assert got.by_model == {"lab/small": ("medium",), "lab/big": (), "free/any": ()}
    # 안 적은 곳의 모델에 다른 곳의 합집합을 얹지 않는다 — effort 를 싣지 않는다
    assert driver.accepts(got, "free/any") == () and driver.accepts(got, "lab/big") == ()
    assert driver.step_down("max", driver.accepts(got, "free/any")) is None


# ------------------------------------------------- 권한

def test_asks_only_when_a_person_is_present(api):
    for kw in ({"skip_perms": True}, {"skip_perms": False, "once": True}, {"skip_perms": False, "perm_mode": "bypassPermissions"}):
        assert ar_super.rules({"once": False, "perm_mode": None, **kw}) == []
    talk = {"once": False, "skip_perms": False}
    assert [r["action"] for r in ar_super.rules({**talk, "perm_mode": None})] == ["shell", "edit"]
    assert [r["action"] for r in ar_super.rules({**talk, "perm_mode": "acceptEdits"})] == ["shell"]
    id8, sid = start(api, "SHELL")
    rest(api, id8)
    assert asks() == []
    assert api.stop(id8)[0] and start(api, "SHELL", skip_perms=False)
    until(asks)


@pytest.mark.parametrize("decision, reason", [("allow", ""), ("deny", "그건 하지 마라"), ("deny", "")])
def test_answer_reaches_opencode(api, decision, reason):
    id8, sid = start(api, "SHELL", skip_perms=False)
    row = rest(api, id8, "waiting")
    assert (row["state"], row["waiting_for"]) == ("blocked", "permission prompt")
    ask, = asks()
    assert ask["session_id"] == sid and ask["tool_name"] == "Bash" and ask["command"]
    assert api.answer(sid, ask["id"], decision, reason, None) is True
    rest(api, id8)
    result = next(b for r in transcript.tail_rows(api.rows(sid)) if r["type"] == "user" and isinstance(r["message"]["content"], list)
                  for b in r["message"]["content"] if b.get("type") == "tool_result")
    assert result["is_error"] is (decision == "deny")
    if decision == "deny":
        assert (reason or ar_super.DENY_WHY) in result["content"]
    turn, = transcript.turns(transcript.tail_rows(api.rows(sid)))
    assert turn["end"].get("why") != "interrupt"            # 까닭 없는 거절은 턴을 끊는다
    assert api.answer(sid, ask["id"], decision, "", None) is True       # 같은 답을 또 전해도 됐다고 한다
    with pytest.raises(driver.DriverError):
        api.answer(sid, 999, "allow", "", None)


def test_auto_approval_does_not_wait(api):
    import defaults
    conn = tracker.connect()
    defaults.put(conn, "launch.perm_answer", "auto")
    conn.close()
    id8, sid = start(api, "SHELL", skip_perms=False)
    rest(api, id8)
    assert [a["state"] for a in asks()] == ["allow"]


def test_subagent_asks_through_the_same_door(api):
    id8, sid = start(api, "SUB ASK", skip_perms=False)
    rest(api, id8, "waiting")
    ask, = asks()
    assert ask["agent_type"] == "subagent" and api.answer(sid, ask["id"], "allow", "", None)
    rest(api, id8)


def test_expired_request_is_answered_and_lost_answer_is_found(api, monkeypatch):
    """표가 스스로 닫히면 턴이 이어지고, 콘솔이 답을 적은 뒤 죽었으면 감독이 찾아 전한다."""
    ar_helpers.set_knobs(monkeypatch, HEART_SEC=0.1, ORPHAN_SEC=0.5)
    id8, sid = start(api, "SHELL", skip_perms=False)
    rest(api, id8, "waiting")
    set_state(asks()[0]["id"], "expired")
    rest(api, id8)
    api.send(ar_state.sock_path(sid), "SHELL")
    rest(api, id8, "waiting")
    t0 = time.monotonic()
    set_state(asks()[1]["id"], "allow")
    rest(api, id8)
    assert time.monotonic() - t0 > 0.4                  # 전하는 중인 콘솔을 앞지르지 않는다


def test_interrupt_closes_the_request(api):
    id8, sid = start(api, "SHELL", skip_perms=False)
    rest(api, id8, "waiting")
    assert api.interrupt(id8)[0] is True
    row = api.session_row(id8)
    assert (row["status"], row["state"]) == ("idle", "working") and [a["state"] for a in asks()] == ["expired"]


# ------------------------------------------------- 늦은 부탁, 긴 경로, 치우기

def test_late_requests_are_not_done(api):
    id8, sid = start(api)
    rest(api, id8)
    with ar_state.dial(ar_state.sock_path(sid)) as s:
        s.sendall(json.dumps({"op": "send", "text": "늦은 글", "until": time.monotonic() - 1}).encode() + b"\n")
        got = json.loads(s.recv(4096))
    assert got["ok"] is False
    time.sleep(0.2)
    assert len(says(api, sid)) == 1


def test_deep_state_folder(api, monkeypatch, tmp_path):
    """유닉스 소켓 경로의 107바이트를 넘는 상태 뿌리."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / ("깊" * 40) / ("d" * 60)))
    id8, sid = start(api)
    row = rest(api, id8)
    assert len(row["sock"].encode()) > 107
    api.send(row["sock"], "둘째")
    until(lambda: len(says(api, sid)) == 2)
    api.stop(id8)


def test_sweep_keeps_what_would_be_lost(api, monkeypatch, capsys):
    made = {}
    live8, live = start(api)         # 감독은 뜰 때 스스로 한 번 치운다. 묵은 것을 만들기 앞에 띄운다
    rest(api, live8)
    with ar_state.edit(live) as s:
        s["status_at"] -= 4 * 86400 * 1000
    for name in ("young", "clean", "dirty"):
        id8, sid = start(api, name)
        rest(api, id8)
        api.stop(id8)
        made[name] = sid
    for name in ("clean", "dirty"):
        with ar_state.edit(made[name]) as s:
            s["status_at"] -= 4 * 86400 * 1000
    monkeypatch.setattr(ar_box, "fetch_back", lambda b: [])
    monkeypatch.setattr(ar_box, "leftover", lambda b: "커밋하지 않은 것이 1개 있다" if b.sid == made["dirty"] else "")
    ar_super.sweep()
    assert {n: ar_box.exists(s) for n, s in made.items()} == {"clean": False, "dirty": True, "young": True} and ar_box.exists(live)
    assert "커밋하지 않은" in ar_state.read(made["dirty"])["kept"] and "두었다" in capsys.readouterr().err
    assert api.rows(made["clean"]) and api.owns(made["clean"])          # 기록은 남는다
    assert {n: api.session_row(s[:8])["resumable"] for n, s in made.items()} == {"clean": False, "dirty": True, "young": True}
    half = os.path.dirname(ar_box.load(made["dirty"]).work)
    os.unlink(os.path.join(half, "box.json"))                           # 지우다 죽은 꼴
    ar_super.sweep()
    assert not os.path.exists(half)
    got = api.resume(made["clean"], "이어서", "/tmp")
    assert not got.ok and "치운 세션" in got.out


HOUR = 3600 * 1000
GB = 10 ** 9
ERASE = ar_box.discard


def ended(api, monkeypatch, *hours, kept=()):
    """끝난 상자를 `hours` 시간 전에 끝난 것으로 만든다 → sid 들. `kept` 는 남길 것이 있다고 할 순번이다."""
    sids = []
    for n in range(len(hours)):
        id8, sid = start(api, f"box{n}")
        rest(api, id8)
        api.stop(id8)
        sids.append(sid)
    for sid, h in zip(sids, hours):          # 감독은 뜰 때 스스로 한 번 치운다. 다 띄운 뒤에 묵힌다
        with ar_state.edit(sid) as s:
            s["status_at"] = ar_state.now_ms() - int(h * HOUR)
    monkeypatch.setattr(ar_box, "fetch_back", lambda b: [])
    monkeypatch.setattr(ar_box, "leftover", lambda b: "커밋하지 않은 것이 1개 있다" if b.sid in [sids[n] for n in kept] else "")
    return sids


def knob(key, value):
    conn = tracker.connect()
    try:
        defaults.put(conn, key, value)
    finally:
        conn.close()


def left(sids):
    return [ar_box.exists(s) for s in sids]


def test_sweep_uses_the_days_setting(api, monkeypatch):
    sids = ended(api, monkeypatch, 25, 23)
    with open(os.path.join(ar_box.load(sids[0]).work, "big"), "wb") as f:
        f.write(os.urandom(1 << 20))
    knob("api.box_days", "2")
    assert ar_super.sweep() == (0, 0) and left(sids) == [True, True]
    knob("api.box_days", "1")
    n, freed = ar_super.sweep()
    assert n == 1 and freed >= 1 << 20 and left(sids) == [False, True]


def test_cap_removes_oldest_first(api, monkeypatch):
    sids = ended(api, monkeypatch, 8, 10, 7, 9)
    knob("api.box_gb", "5")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    assert ar_super.sweep() == (2, 4 * GB) and left(sids) == [True, False, True, False]


def test_cap_never_takes_the_last_six_hours(api, monkeypatch):
    sids = ended(api, monkeypatch, 7, 5)
    knob("api.box_gb", "5")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 10 * GB)
    assert ar_super.sweep() == (1, 10 * GB) and left(sids) == [False, True]


def test_cap_keeps_a_box_with_leftovers(api, monkeypatch, capsys):
    sids = ended(api, monkeypatch, 30, 10, 9, 8, kept=(0, 1))      # 첫째는 날 패스가, 둘째는 상한 패스가 남긴다
    knob("api.box_gb", "5")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    assert ar_super.sweep() == (2, 4 * GB) and left(sids) == [True, True, False, False]
    assert "커밋하지 않은" in ar_state.read(sids[1])["kept"]
    assert capsys.readouterr().err.count(f"끝난 상자 {sids[0][:8]} 을 두었다") == 1      # 한 번 본 것을 다시 보지 않는다


def test_cap_counts_a_box_another_sweep_removed(api, monkeypatch):
    sids = ended(api, monkeypatch, 10, 9, 8)
    knob("api.box_gb", "5")
    erase = ar_box.discard

    def size(sid):                       # 크기를 다 잰 뒤에 다른 치우기가 가장 오래된 것을 가져갔다
        if sid == last:
            erase(sids[0])
        return 2 * GB
    last = sorted(sids)[-1]
    monkeypatch.setattr(ar_super, "box_size", size)
    ar_super.sweep()
    assert left(sids) == [False, True, True]


def test_cap_does_not_count_a_box_whose_seat_is_held(api, monkeypatch):
    sids = ended(api, monkeypatch, 10, 9, 8, 7)
    knob("api.box_gb", "5")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    with ar_state.life(sids[3]) as mine:          # 가장 새것의 감독 자리를 누가 쥐고 있다
        assert mine
        assert ar_super.sweep() == (1, 2 * GB)
    assert left(sids) == [False, True, True, True]


def test_cap_does_not_count_a_box_taken_after_it_was_measured(api, monkeypatch):
    sids = ended(api, monkeypatch, 10, 9, 8, 7)
    knob("api.box_gb", "5")
    held, taken = ar_state.life(sids[0]), []

    def size(sid):                       # 가장 오래된 것은 크기를 잰 뒤에 잡혔다
        if sid == max(sids) and not taken:
            taken.append(held.__enter__())
        return 2 * GB
    monkeypatch.setattr(ar_super, "box_size", size)
    try:
        assert ar_super.sweep() == (1, 2 * GB) and taken == [True] and left(sids) == [True, False, True, True]
    finally:
        held.__exit__(None, None, None)


def test_only_one_sweep_runs_at_a_time(api, monkeypatch):
    sids = ended(api, monkeypatch, 30)
    with open(ar_conf.root("sweep.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert ar_super.sweep() == (0, 0) and left(sids) == [True]
        assert ar_super.sweep_job() == (True, "다른 회차가 치우는 중이라 건너뛴다")
    assert ar_super.sweep()[0] == 1 and left(sids) == [False]


def test_sweep_does_not_run_without_its_lock(api, monkeypatch, capsys):
    sids = ended(api, monkeypatch, 30)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(ar_conf.root("sweep.lock"))
    os.mkdir(ar_conf.root("sweep.lock"))          # 파일로 못 연다
    assert ar_super.sweep() == (0, 0) and left(sids) == [True] and "자물쇠를 못 열" in capsys.readouterr().err
    ok, said = ar_super.sweep_job()
    assert not ok and "자물쇠를 못 열" in said and left(sids) == [True]


def test_a_box_being_woken_is_left_alone(api, monkeypatch):
    sids = ended(api, monkeypatch, 30, 29)
    me = os.getpid()
    for sid, who in zip(sids, ([me, ar_state.proc_start(me), "x"], [me, "0", "x"])):     # 산 표지와 묵은 표지
        with ar_state.edit(sid) as s:
            s["waking"] = who
    knob("api.box_gb", "1")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    assert ar_super.sweep() == (1, 2 * GB) and left(sids) == [True, False]


def test_box_size_counts_the_rest_when_one_entry_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(ar_conf, "root", lambda *p: str(tmp_path))
    for name in ("a", "gone", "z"):
        (tmp_path / name).write_bytes(os.urandom(1 << 20))
    scan = os.scandir

    class Gone:
        name = "gone"

        def stat(self, **kw):
            raise FileNotFoundError("gone")

    @contextlib.contextmanager
    def first_fails(top):
        with scan(top) as it:
            yield [Gone(), *(e for e in it if e.name != "gone")]
    monkeypatch.setattr(os, "scandir", first_fails)
    assert ar_super.box_size("sid") >= 2 << 20


def test_sweep_job_says_when_the_cap_is_not_met(api, monkeypatch):
    ended(api, monkeypatch, 10, kept=(0,))
    knob("api.box_gb", "1")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    ok, said = ar_super.sweep_job()
    assert ok and said.endswith(". 남긴 상자 때문에 상한을 못 맞췄다")


def test_cap_leaves_live_sessions_and_the_caller(api, monkeypatch):
    sids = ended(api, monkeypatch, 10, 9)
    live8, live = start(api)
    rest(api, live8)
    with ar_state.edit(live) as s:
        s["status_at"] -= 30 * HOUR
    knob("api.box_gb", "5")
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 10 * GB)
    assert ar_super.sweep(me=sids[0]) == (1, 10 * GB) and left([*sids, live]) == [True, False, True]


def test_unreadable_setting_uses_last_or_factory(api, monkeypatch):
    sids = ended(api, monkeypatch, 25)

    def locked(**kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect_ro", locked)
    monkeypatch.setattr(ar_set, "_LAST", {"api.box_days": 7, "api.box_gb": 20})
    assert ar_super.sweep() == (0, 0) and left(sids) == [True]
    monkeypatch.setattr(ar_set, "_LAST", {})                       # 읽은 적이 없으면 공장값 1일
    assert ar_super.sweep()[0] == 1 and left(sids) == [False]


def test_sweep_job_says_what_it_did_and_fails_when_a_box_cannot_be_looked_at(api, monkeypatch):
    sids = ended(api, monkeypatch, 30)
    monkeypatch.setattr(ar_super, "box_size", lambda sid: 2 * GB)
    monkeypatch.setattr(ar_box, "discard", lambda sid: (_ for _ in ()).throw(OSError(39, "Directory not empty")))
    ok, said = ar_super.sweep_job()
    assert not ok and "1개를 못 살폈다" in said and left(sids) == [True]
    monkeypatch.setattr(ar_box, "discard", ERASE)
    assert ar_super.sweep_job() == (True, "끝난 API 상자 1개를 치워 2.0GB 를 비웠다") and left(sids) == [False]


FAKE_GIT = """#!/bin/sh
case " $* " in *" clone "*) ;; *) exec /usr/bin/git "$@";; esac
cat /proc/self/cgroup > "$OUT/cgroup"; env > "$OUT/env"
sleep 300 & echo "$$ $!" > "$OUT/pids.new"; mv "$OUT/pids.new" "$OUT/pids"; wait
"""
LAUNCH = """import sys
sys.path[:0] = {path!r}
import ar_driver, ar_box, claude_run
ar_driver.why_not = lambda: ""
if not {own}:
    claude_run.systemd_user_ok = lambda: False
ar_driver.ApiDriver().start("안녕", "i1x1", cwd={repo!r}, display="클론하다 죽는다")
"""


@pytest.mark.real_systemd("클론이 부른 쪽의 cgroup 밖에서 도는지는 진짜 scope 로만 잰다 — git 은 가짜다")
@pytest.mark.parametrize("own", [True, False], ids=["unit", "no-systemd"])
def test_clone_runs_apart_and_dies_with_the_launcher(api, tmp_path, monkeypatch, own):
    """클론은 부른 쪽의 cgroup 밖에서 돌고, 부른 쪽이 죽으면 함께 죽는다. 만들다 만 상자는 다음 감독이 치운다."""
    if own and not claude_run.systemd_user_ok():
        pytest.skip("사용자 systemd 가 없다")
    repo, bin_ = tmp_path / "proj", tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "git").write_text(FAKE_GIT.replace("$OUT", str(tmp_path)))
    (bin_ / "git").chmod(0o755)
    subprocess.run(["/usr/bin/git", "init", "-q", str(repo)], check=True)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    monkeypatch.setenv("LEAK", "부른 쪽의 비밀")
    code = LAUNCH.format(path=[os.path.dirname(ar_driver.__file__), os.path.dirname(claude_run.__file__)], own=own, repo=str(repo))
    p = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
    try:
        until(lambda: (tmp_path / "pids").exists(), 20)
        pids = [int(x) for x in (tmp_path / "pids").read_text().split()]
        sid, = ar_state.sids()
        cg = (tmp_path / "cgroup").read_text()
        assert (f"watchdog-api-{sid[:8]}-clone-" in cg) is own
        assert "LEAK" not in (tmp_path / "env").read_text() and "XDG_RUNTIME_DIR" not in (tmp_path / "env").read_text()
        ar_super.sweep()
        assert ar_state.read(sid) and os.path.isdir(ar_conf.root("box", sid))       # 아직 만드는 중이다
    finally:
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
    until(lambda: not any(ar_state.proc_start(x) for x in pids), 10)
    assert os.path.isdir(ar_conf.root("box", sid)) and ar_state.abandoned(ar_state.read(sid))
    assert api.live(ended=True) == []
    ar_super.sweep()
    assert ar_state.read(sid) is None and not os.path.exists(ar_conf.root("box", sid))


OWNER = """import pathlib, sys
sys.path[:0] = {path!r}
import pytest, ar_helpers
got = ar_helpers.api_driver(pytest.MonkeyPatch(), pathlib.Path({tmp!r})).start("SHELL", "i1x1", cwd="/tmp", skip_perms=False)
print(got.id8, got.out, flush=True)
sys.stdin.read()
"""


def test_fake_supervisor_dies_with_the_test_that_started_it(api, tmp_path):
    """시험이 `reap()` 을 못 부르고 죽으면 시험용 감독과 상자도 끝난다(이슈 #20736). 권한 물음이 걸린 세션은 쉼 끄기를 안 타 끝없이 돌았다."""
    code = OWNER.format(path=[HERE, os.path.dirname(HERE), os.path.dirname(claude_run.__file__)], tmp=str(tmp_path))
    p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        id8 = p.stdout.readline().split()[0]
        rest(api, id8, "waiting")
        pid = ar_state.read(ar_state.sid_of(id8))["pid"]
        box, = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
        assert ar_state.proc_start(pid) and ar_state.proc_start(box)
    finally:
        p.kill()
        p.communicate()
    until(lambda: not ar_state.proc_start(pid) and not ar_state.proc_start(box), 10, "감독과 상자가 남았다")


def test_running_while_a_session_boots_shows_nothing(api):
    ar_state.create({"sid": "0a1b2c3d-0000-4000-8000-000000000000", "phase": "boot", "pid": 0})
    assert api.live(ended=True) == [] and not api.owns("0a1b2c3d") and api.session_row("0a1b2c3d") is None


def test_scope_detaches_only_where_there_is_a_user_manager(monkeypatch):
    import claude_run
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    assert ar_driver.scope("0a1b2c3d-0000") == []
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    got = ar_driver.scope("0a1b2c3d-0000")
    assert got[:3] == ["systemd-run", "--user", "--scope"] and "--property=MemoryMax=8G" in got and got[-1] == "--"
