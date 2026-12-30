"""`side-run` 의 일꾼(`ApiDriver.work`, 이슈 #20731) — 진짜 감독과 진짜 git 에 가짜 OpenCode 를 물린다.

일꾼이 상자에서 한 일은 시험이 그 클론에 직접 커밋해 흉내 낸다. `STEP` 은 가짜 모델이 도구 하나를 도는 초이고, 그사이에 커밋한다."""
import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import types
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WD = os.path.dirname(os.path.dirname(PLUGIN))
sys.path[:0] = [HERE, PLUGIN, WD]

import ar_helpers  # noqa: E402
from ar_helpers import until  # noqa: E402
from test_ar_relay import Fake, say  # noqa: E402

import ar_box  # noqa: E402
import ar_day  # noqa: E402
import ar_driver  # noqa: E402
import ar_ledger  # noqa: E402
import ar_record  # noqa: E402
import ar_rest  # noqa: E402
import ar_rules  # noqa: E402
import ar_set  # noqa: E402
import ar_state  # noqa: E402
import ar_super  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402

pytestmark = pytest.mark.skipif(bool(ar_box.why_not()), reason=f"상자를 못 쓰는 머신 — {ar_box.why_not()}")
STEP = 1.5
CALLER = "0c0c0c0c-1111-4222-8333-444455556666"


def git(cwd, *a):
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.example", *a], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_box, "scope", lambda *a: [])
    monkeypatch.setattr(ar_set, "_LAST", {})
    monkeypatch.setattr(ar_day, "_SEEN", ("", 0.0))
    got = ar_helpers.api_driver(monkeypatch, tmp_path, real_fetch=True)
    ar_helpers.api_specs()
    yield got
    ar_helpers.reap()


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "home" / "proj"
    d.mkdir(parents=True)
    git(d, "init", "-q", "-b", "main")
    (d / "a.txt").write_text("one\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "처음")
    return d


def work(d, repo, text="안녕", role="impl", **kw):
    return d.work(role, text, **{"cwd": str(repo), "model": "lab/small", "sec": 60, "caller": CALLER, **kw})


class Aside:
    """딴 스레드에서 도는 `work`. `sid` 는 뜬 일꾼, `end()` 는 결과다."""

    def __init__(self, d, repo, text="SHELL", **kw):
        self.got = []
        self.t = threading.Thread(target=lambda: self.got.append(work(d, repo, text, **kw)), daemon=True)
        self.t.start()
        self.sid = until(lambda: next((x for x in ar_state.sids() if ar_state.read(x)["phase"] == "up"), ""), 20)

    @property
    def clone(self):
        return ar_box.load(self.sid).work

    def end(self, sec=40):
        self.t.join(sec)
        got, = self.got
        return got


def query(sql, *args):
    conn = tracker.connect()
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def quiet():
    """사람에게 간 것이 없다."""
    assert query("SELECT * FROM notification") == query("SELECT * FROM issue_decision") == query("SELECT * FROM perm_ask") == []


def box_pids(pid):
    """감독이 띄운 상자 자리의 프로세스."""
    out = []
    for t in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{t}/children") as f:
            out += [int(x) for x in f.read().split()]
    return out


# ── 끝까지 간 일꾼 ──────────────────────────────────────

def test_an_impl_worker_gives_its_answer_and_branches_and_leaves_no_box(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    (repo / "loose.txt").write_text("커밋 전")
    w = Aside(api, repo)
    git(w.clone, "checkout", "-q", "-b", "feat")
    git(w.clone, "commit", "-q", "--allow-empty", "-m", "한 일")
    head = git(w.clone, "rev-parse", "HEAD")
    got = w.end()
    name = f"api/{w.sid[:8]}/feat"
    assert got == driver.Worked(0, "끝났다", [name], "커밋하지 않은 것 1개는 상자에 없다", w.sid)
    assert git(repo, "rev-parse", name) == head and not ar_box.remains(w.sid) and not ar_state.alive(ar_state.read(w.sid))
    quiet()


def test_what_was_not_committed_keeps_the_box_and_says_where(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    w = Aside(api, repo)
    with open(os.path.join(w.clone, "new.txt"), "w") as f:
        f.write("x")
    got = w.end()
    assert got.rc == 0 and got.branches == [] and "커밋하지 않은 것이 1개 있다" in got.note and ar_box._dir(w.sid) in got.note
    assert ar_box.exists(w.sid) and ar_state.read(w.sid)["kept"]


def test_a_box_that_cannot_be_put_away_is_said(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    w = Aside(api, repo)
    os.rename(os.path.join(os.path.dirname(w.clone), "box.json"), os.path.join(os.path.dirname(w.clone), "x.json"))
    got = w.end()
    assert got.rc == 0 and "치우지 못했다" in got.note and ar_box._dir(w.sid) in got.note


def test_a_review_workers_branches_are_thrown_away(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    w = Aside(api, repo, role="review")
    git(w.clone, "commit", "-q", "--allow-empty", "-m", "하지 말라는 커밋")
    with open(os.path.join(w.clone, "new.txt"), "w") as f:
        f.write("x")
    got = w.end()
    assert got == driver.Worked(0, "끝났다", [], "", w.sid)
    assert git(repo, "for-each-ref", "--format=%(refname)") == "refs/heads/main" and not ar_box.remains(w.sid)


def test_a_worker_starts_from_the_given_commit(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    git(repo, "checkout", "-q", "-b", "api/0c0c0c0c/feat")
    git(repo, "commit", "-q", "--allow-empty", "-m", "부른 상자의 커밋")
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    w = Aside(api, repo, base=("feat", head))
    assert git(w.clone, "symbolic-ref", "HEAD") == "refs/heads/feat" and git(w.clone, "rev-parse", "HEAD") == head
    assert not os.path.exists(os.path.join(w.clone, "HANDOFF.md"))
    git(w.clone, "commit", "-q", "--allow-empty", "-m", "더")
    got = w.end()
    assert (got.rc, got.branches) == (0, [f"api/{w.sid[:8]}/feat"]) and git(repo, "rev-parse", got.branches[0] + "~1") == head


@pytest.mark.parametrize("branch, head, why", [("feat", "a" * 40, "원래 저장소에 없다"), ("../x", None, "꼴이 아니다"), ("feat", "main", "꼴이 아니다")])
def test_a_base_that_is_not_there_starts_nothing(api, repo, branch, head, why):
    got = work(api, repo, base=(branch, head or git(repo, "rev-parse", "HEAD")))
    assert (got.rc, got.sid) == (3, "") and why in got.note and ar_state.sids() == []


def test_box_questions_are_answered_without_a_person(api, repo):
    got = work(api, repo, "ASK")
    assert got.rc == 0 and got.report == "끝났다"
    quiet()


# ── 진 일꾼 ─────────────────────────────────────────────

def test_a_looping_worker_is_cut_and_only_the_caller_hears(api, repo):
    got = work(api, repo, "LOOP 500")
    assert (got.rc, got.report) == (1, "") and "「Bash」 도구를 같은 인자로 5번" in got.note and driver.SERVER_HEAD not in got.note
    quiet()


@pytest.mark.parametrize("text, why", [("FAIL", "bad model"), ("CROWD", "Compaction summary")])
def test_a_failed_turn_says_why(api, repo, text, why):
    got = work(api, repo, text)
    assert (got.rc, got.report) == (1, "") and why in got.note and driver.SERVER_HEAD not in got.note
    quiet()


def test_time_is_up(api, repo):
    began = time.monotonic()
    got = work(api, repo, "SLOW", sec=4)
    assert (got.rc, got.report) == (4, "") and got.note.startswith("4초 안에") and time.monotonic() - began < 30
    assert not ar_state.alive(ar_state.read(got.sid)) and not ar_box.remains(got.sid)


def test_a_killed_supervisor_is_a_failure_and_its_branches_still_come(api, repo):
    w = Aside(api, repo, "SLOW")
    git(w.clone, "commit", "-q", "--allow-empty", "-m", "한 일")
    os.kill(ar_state.read(w.sid)["pid"], signal.SIGKILL)
    got = w.end()
    assert (got.rc, got.report) == (1, "") and "감독이 도중에 죽었다" in got.note
    assert got.branches == [f"api/{w.sid[:8]}/main"] and not ar_box.remains(w.sid)


def test_a_box_that_dies_alone_is_a_failure(api, repo):
    w = Aside(api, repo, "SLOW")
    [os.kill(p, signal.SIGKILL) for p in box_pids(ar_state.read(w.sid)["pid"])]
    got = w.end()
    assert got.rc == 1 and "상자가 스스로 끝났다" in got.note


def judged(how, fault="", quit="idle", **cells):
    me = types.SimpleNamespace(recorder=types.SimpleNamespace(last_outcome=how), messages=[{"type": "idle", "error": {"message": "a\n b"}}],
                               looped="", job_seen=False, quit=quit, relay=types.SimpleNamespace(fault=fault), **cells)
    v = ar_super.Supervisor.judge(me)
    return v["ok"], v["why"], v["server"]


def test_only_a_failed_turn_is_blamed_on_the_server():
    assert judged("succeeded", "추론 서버가 HTTP 500 으로 답했다") == (True, "", False)
    assert judged("failed", "추론 서버가 HTTP 500 으로 답했다") == (False, "추론 서버가 HTTP 500 으로 답했다", True)
    assert judged("failed") == (False, "턴이 실패했다: a b", False)
    assert judged("interrupted", "x")[2] is False and judged("", quit="dead")[1] == "도는 중에 상자가 스스로 끝났다"


def test_the_note_begins_with_the_server_head(api, repo, monkeypatch):
    sid = str(uuid.uuid4())
    ar_state.create({"sid": sid, "phase": "up", "pid": 0, "proc_start": "", "work": {"role": "impl", "caller": ""}, "kept": "", "note": "",
                     "branches": [], "verdict": {"ok": False, "why": "추론 서버가 HTTP 500 으로 답했다", "server": True}})
    got = ar_driver.ApiDriver._worked(sid, 60, False, lambda p: "거의 다")
    assert (got.rc, got.report, got.note) == (1, "", f"{driver.SERVER_HEAD} — 추론 서버가 HTTP 500 으로 답했다")


# ── 못 띄운 것 ──────────────────────────────────────────

def test_a_refusal_starts_nothing_and_never_waits(api, repo, monkeypatch):
    conn = tracker.connect()
    conn.executescript(ar_ledger.SQL)
    defaults.put(conn, "api.slots", "1")
    conn.commit()
    w = Aside(api, repo, "SLOW")
    began = time.monotonic()
    got = work(api, repo)
    assert got.rc == 3 and got.sid == "" and time.monotonic() - began < 5
    assert f"{driver.FULL_HEAD}(살아 있는 세션 0개, 세션이 시킨 일꾼 1개, 동시 세션 수 1개)" in got.note and api.full() in got.note
    ar_driver._ask(w.sid, "stop", 20)
    assert w.end().rc == 1 and api.full() == ""
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **k: True)
    ar_rest.start("lab", "추론 서버가 HTTP 500 으로 답했다")
    assert "까지 쉰다" in work(api, repo).note and work(api, repo).rc == 3
    assert work(api, repo, model="lab/없다").rc == work(api, repo, role="chat").rc == 3 and ar_state.sids() == [w.sid]
    conn.close()


def test_a_clone_that_eats_the_time_is_out_of_time(api, repo):
    got = work(api, repo, sec=0.5)
    assert (got.rc, got.sid) == (4, "") and ar_state.sids() == []


# ── 부른 쪽이 죽으면 ────────────────────────────────────

RUN = """import sys
sys.path[:0] = {path!r}
import ar_box, ar_driver
ar_driver.SUPER, ar_driver.scope, ar_driver.why_not, ar_box.scope = {super!r}, lambda sid: [], lambda: "", lambda *a: []
ar_driver.ApiDriver().work("impl", {text!r}, cwd={cwd!r}, model="lab/small", sec=600)
"""


def caller(repo, text):
    return subprocess.Popen([sys.executable, "-c", RUN.format(path=[PLUGIN, WD], super=os.path.join(HERE, "fake_super.py"), text=text, cwd=str(repo))],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.mark.parametrize("stalled", [False, True])
def test_a_worker_ends_when_its_caller_is_killed(api, repo, stalled):
    p = caller(repo, "SLOW")
    sid = until(lambda: next((x for x in ar_state.sids() if ar_state.read(x)["phase"] == "up"), ""), 30)
    s = ar_state.read(sid)
    boxes = box_pids(s["pid"])
    if stalled:                             # 멎은 상자는 표준입력이 닫혀도 안 끝난다
        [os.kill(b, signal.SIGSTOP) for b in boxes]
    p.kill()
    p.wait()
    began = time.monotonic()
    until(lambda: not any(ar_state.proc_start(b) for b in boxes) and not ar_state.alive(s), 10, why="감독과 상자가 끝난다")
    assert boxes and time.monotonic() - began < 10 and ar_state.taken() == set() and ar_state.read(sid)["verdict"]["ok"] is False
    until(lambda: not ar_box.remains(sid), 10)


# ── 세션이 아니다 ───────────────────────────────────────

def test_a_running_worker_is_no_session(api, repo):
    w = Aside(api, repo, "SLOW")
    try:
        id8, sock = w.sid[:8], ar_state.sock_path(w.sid)
        assert api.live() == api.live(ended=True) == [] and api.session_row(id8) is None and api.rows(w.sid) is None
        assert w.sid not in api.row_names() and not any(map(api.owns, (w.sid, id8, sock))) and api.stop(id8)[0] is False
        assert not api.resume(w.sid, "이어서", str(repo)).ok and api.interrupt(id8)[0] is False
        with pytest.raises(driver.DriverError):
            api.send(sock, "안녕")
        assert ar_state.taken() == {w.sid} and ar_state.alive(ar_state.read(w.sid))
        assert os.path.isfile(ar_state.record_path(ar_state.read(w.sid)))
    finally:
        ar_driver._ask(w.sid, "stop", 20)
        w.end()
    assert api.live(ended=True) == [] and not api.resume(w.sid, "이어서", str(repo)).ok


def test_the_text_a_worker_reads_is_the_workers(api):
    impl, review, main = (ar_rules.texts([], r)[ar_rules.MAIN] for r in ("impl", "review", ""))
    assert "Only commits are brought back" in impl and "read and report only" in review and "one bounded job" not in main
    assert ar_rules.texts([], "impl")[ar_rules.SUB] == ar_rules.texts([])[ar_rules.SUB]


def test_money_belongs_to_the_callers_issue(api):
    sid, alone = str(uuid.uuid4()), str(uuid.uuid4())
    for x, who in ((sid, CALLER), (alone, "")):
        ar_state.create({"sid": x, "phase": "up", "pid": 0, "work": {"role": "impl", "caller": who}})
    assert [ar_state.payer(x) for x in (sid, alone, CALLER, "short:triage", "aaaaaaaa-0000")] == [CALLER, alone, CALLER, "short:triage", "aaaaaaaa-0000"]


def test_given_files_stand_in_the_box_before_the_worker_starts(api, repo, tmp_path, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP)
    given = tmp_path / "given"
    given.mkdir()
    (given / "file-3.txt").write_text("첨부")
    w = Aside(api, repo, role="review", files=str(given))
    at = os.path.join(ar_box.load(w.sid).run, os.path.relpath(driver.WORK_FILES, ar_box.RUN))
    assert os.listdir(at) == ["file-3.txt"] and str(given) not in json.dumps(ar_state.read(w.sid))
    assert w.end().rc == 0 and not ar_box.remains(w.sid) and (given / "file-3.txt").exists()
    got = work(api, repo, files=str(tmp_path / "none"))
    assert got.rc == 3 and "첨부" in got.note and got.sid == "" and ar_state.sids() == [w.sid]


def test_a_draft_reads_a_linked_worktree_and_its_history(api, repo, tmp_path):
    """답 초안의 자리는 사람의 클론에서 낸 분리 워크트리다. 상자에는 그것의 온전한 클론이 선다."""
    wt = tmp_path / "home" / "wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
    got = work(api, wt, role="review", caller=driver.for_issue(7))
    assert (got.rc, got.report, got.branches) == (0, "끝났다", []) and ar_state.payer(got.sid) == driver.for_issue(7)


def ask_model(sid, name):
    """상자가 하듯 중계의 소켓에 모델을 부른다 → HTTP 코드."""
    body = json.dumps({"model": name, "messages": [{"role": "user", "content": "팀원의 글"}]}).encode()
    with ar_state.dial(os.path.join(ar_box.load(sid).run, "relay.sock"), 10) as s:
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        return int(s.recv(65536).split()[1])


@pytest.mark.parametrize("caller,far_gets", [(driver.for_issue(7), 0), (CALLER, 1)])
def test_a_worker_for_an_issue_never_reaches_the_helper_models_server(api, repo, tmp_path, monkeypatch, caller, far_gets):
    """답 초안에는 팀원의 글이 실린다. 그 일꾼의 하위 일꾼도 고른 초안 모델의 서버만 부른다. 세션이 시킨 일꾼은 설정대로다."""
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=STEP * 2)
    near, far = (Fake(lambda h, r: say(h, 200, '{"choices": []}', "application/json")) for _ in range(2))
    try:
        (tmp_path / "site.toml").write_text("".join(
            f'[plugins.apirun.places.{n}]\nbase_url = "{f.base}/v1"\nmodels = ["small", "big"]\n' for n, f in (("lab", near), ("far", far))))
        with contextlib.closing(tracker.connect()) as conn:
            defaults.put(conn, "api.helper_model", "far/big")
        w = Aside(api, repo, role="review", caller=caller)
        assert ask_model(w.sid, "lab/small") == 200 and ask_model(w.sid, "far/big") == (200 if far_gets else 403)
        with open(os.path.join(ar_box.load(w.sid).run, ar_box.CONFIG), encoding="utf-8") as f:
            assert ("far/big" in f.read()) is bool(far_gets)
        assert w.end().rc == 0
        assert (len(near.seen), len(far.seen)) == (1, far_gets)
    finally:
        near.close()
        far.close()


# ── 기록에서 답 읽기 ────────────────────────────────────

def record(tmp_path, *messages):
    p = tmp_path / "r.jsonl"
    rows = ar_record.lines([{"id": f"m{i}", "time": {"created": 1000 + i, "completed": 1000 + i}, **m} for i, m in enumerate(messages)],
                           sid=CALLER, cwd="/", model_name="lab/small")
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return ar_record.final_answer(str(p))


def says(*texts, tool=False):
    call = [{"type": "tool", "id": "c", "name": "shell", "state": {"status": "completed", "input": {"command": "x"}}}] if tool else []
    return {"type": "assistant", "finish": "tool-calls" if tool else "stop", "content": [{"type": "text", "text": t} for t in texts] + call}


ASKED, DONE = {"type": "user", "text": "해라"}, {"type": "idle", "outcome": "succeeded"}


def test_the_answer_is_the_last_words_of_a_finished_last_turn(tmp_path):
    assert record(tmp_path, ASKED, says("먼저", tool=True), says("첫 줄\n", "둘째  "), DONE) == "첫 줄\n\n둘째  "
    assert record(tmp_path, ASKED, says("돌려 본다", tool=True), DONE) == ""                    # 도구만 부르고 만 턴
    assert record(tmp_path, ASKED, says("앞 턴의 답"), DONE, ASKED, DONE) == ""
    assert record(tmp_path, ASKED, says("다 했다")) is None                                      # 끝 줄이 없다
    assert record(tmp_path, ASKED, says("다 했다"), {"type": "idle", "outcome": "interrupted"}) is None
    assert record(tmp_path, ASKED, {"type": "idle", "outcome": "failed", "error": {"message": "졌다"}}) == ""
    assert ar_record.final_answer(str(tmp_path / "없다")) is None
