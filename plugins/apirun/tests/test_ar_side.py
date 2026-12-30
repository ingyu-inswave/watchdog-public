"""상자 안에서 부르는 `side-run`(`ar_side`, 이슈 #20731) — 부른 세션도 일꾼도 진짜 감독과 진짜 git 이고 OpenCode 만 가짜다. 부르는 쪽은 상자 대신
시험이 중계 소켓에 직접 말한다. 다시 하기처럼 차례만 보는 것은 `driver.work` 를 대역으로 둔다."""
import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WD = os.path.dirname(os.path.dirname(PLUGIN))
sys.path[:0] = [HERE, PLUGIN, WD]

import ar_helpers  # noqa: E402
from ar_helpers import until  # noqa: E402

import ar_box  # noqa: E402
import ar_day  # noqa: E402
import ar_relay  # noqa: E402
import ar_set  # noqa: E402
import ar_side  # noqa: E402
import ar_state  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402

needs_box = pytest.mark.skipif(bool(ar_box.why_not()), reason=f"상자를 못 쓰는 머신 — {ar_box.why_not()}")
STEP = 1.5
SID = "0c0c0c0c-1111-4222-8333-444455556666"


def git(cwd, *a):
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.example", *a], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_box, "scope", lambda *a: [])
    monkeypatch.setattr(ar_set, "_LAST", {})
    monkeypatch.setattr(ar_day, "_SEEN", ("", 0.0))
    got = ar_helpers.api_driver(monkeypatch, tmp_path, real_fetch=True, step=STEP)
    ar_helpers.api_specs()
    put("driver.on", "both")
    yield got
    ar_helpers.reap()


def put(key, value):
    conn = tracker.connect()
    defaults.put(conn, key, value)
    conn.commit()
    conn.close()


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "home" / "proj"
    d.mkdir(parents=True)
    git(d, "init", "-q", "-b", "main")
    (d / "a.txt").write_text("one\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "처음")
    return d


class Caller:
    """떠 있는 세션 하나. `ask` 는 그 상자가 중계에 하는 말이다."""

    def __init__(self, api, repo, text="인사해", **kw):
        got = api.start(text, "부른 세션", cwd=str(repo), model="lab/small", **kw)
        assert got.rc == 0, got.out
        self.sid = ar_state.sid_of(got.id8)
        self.box = ar_box.load(self.sid)

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection("x")
        c.sock = ar_state.dial(os.path.join(self.box.run, "relay.sock"), 30)
        c.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"} if body is not None else {})
        r = c.getresponse()
        text = r.read().decode()
        return r.status, json.loads(text) if r.status == 200 else text

    def side(self, prompt="안녕", role="impl", **more):
        code, got = self.ask("POST", "/side-run", {"role": role, "prompt": prompt, **more})
        assert code == 200, got
        return got["id"]

    def wait(self, jid, sec=60):
        return until(lambda: (g := self.ask("GET", f"/side-run/{jid}")[1])["state"] == "done" and g, sec)

    def commit(self, text):
        git(self.box.work, "commit", "-q", "--allow-empty", "-m", text)
        return git(self.box.work, "rev-parse", "HEAD")


def worker_of(caller, sec=40, asking=""):
    """뜬 일꾼의 sid. `asking` 은 그사이 결과를 묻는 번호다."""
    return until(lambda: (not asking or caller.ask("GET", f"/side-run/{asking}")) and next((x for x in ar_state.sids() if (s := ar_state.read(x)) and s.get("work", {}).get("caller") == caller.sid
                               and s["phase"] == "up" and ar_state.alive(s)), ""), sec, "일꾼이 뜬다")


def there(caller, path):
    """`/run/wd` 의 자리 → 바깥의 자리."""
    assert path.startswith(ar_box.RUN + "/")
    return os.path.join(caller.box.run, os.path.relpath(path, ar_box.RUN))


# ── 끝까지 ──────────────────────────────────────────────

@needs_box
def test_a_worker_starts_from_the_callers_commit_and_comes_back_as_a_bundle(api, repo):
    me = Caller(api, repo)
    git(me.box.work, "checkout", "-q", "-b", "feat")
    head = me.commit("부른 쪽의 커밋")
    jid = me.side("SHELL")
    w = worker_of(me)
    clone = ar_box.load(w).work
    assert git(clone, "rev-parse", "HEAD") == head and git(clone, "symbolic-ref", "--short", "HEAD") == "feat"
    assert git(repo, "rev-parse", f"api/{me.sid[:8]}/feat") == head
    code, why = me.ask("POST", "/side-run", {"role": "impl", "prompt": "하나 더"})
    assert code == 409 and "아직 돈다" in why and me.ask("GET", f"/side-run/{jid}") == (200, {"id": jid, "state": "running"})
    git(clone, "commit", "-q", "--allow-empty", "-m", "일꾼의 커밋")
    top = git(clone, "rev-parse", "HEAD")
    got = me.wait(jid)
    name = f"api/{w[:8]}/feat"
    assert got == {"id": jid, "state": "done", "rc": 0, "driver": "api", "model": "lab/small", "branches": [name], "note": "", "tried": [],
                   "text": "끝났다", "bundle": f"{ar_box.RUN}/side/{jid}.bundle"}
    git(me.box.work, "fetch", "-q", there(me, got["bundle"]), "refs/heads/api/*:refs/remotes/side/*")
    assert git(me.box.work, "rev-parse", f"side/{w[:8]}/feat") == top and git(me.box.work, "rev-parse", f"side/{w[:8]}/feat~1") == head
    assert not ar_box.remains(w) and ar_state.payer(w) == me.sid
    # 받아 온 것은 부른 상자의 브랜치가 아니다. 원래 저장소에 또 서지 않는다
    assert ar_box.fetch_back(me.box) == [] and me.side("다음")


@needs_box
def test_a_review_brings_no_bundle(api, repo):
    me = Caller(api, repo)
    jid = me.side("SHELL", role="review", sec=60)
    git(ar_box.load(worker_of(me)).work, "commit", "-q", "--allow-empty", "-m", "하지 말라는 커밋")
    got = me.wait(jid)
    assert (got["rc"], got["branches"], got["bundle"], got["text"]) == (0, [], "", "끝났다") and not os.path.exists(os.path.join(me.box.run, "side"))


@needs_box
def test_the_end_of_the_calling_session_ends_its_worker(api, repo):
    for end in (lambda s: api.stop(s[:8]), lambda s: os.kill(ar_state.read(s)["pid"], signal.SIGKILL)):
        me = Caller(api, repo)
        me.side("SLOW")
        w = worker_of(me)
        end(me.sid)
        until(lambda: not ar_state.alive(ar_state.read(w)) and not ar_box.remains(w), 15, "일꾼이 끝난다")
        api.stop(me.sid[:8])
        ar_state.drop(me.sid)


@needs_box
def test_a_waiting_call_keeps_the_box_up(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, idle=0.5, JOB_MAX_SEC=1, JOB_GAP_SEC=0.3)
    me = Caller(api, repo)
    jid = me.side("SLOW", sec=6)                      # 클론까지 합쳐 6초다. 쉼도, 뒤로 보낸 명령을 기다리는 시한도 그보다 짧다
    got = me.wait(jid, 40)
    assert got["rc"] == 4 and got["text"] == ""
    until(lambda: not ar_state.alive(ar_state.read(me.sid)), 15, "일꾼이 끝난 뒤에는 내려간다")


@needs_box
def test_a_worker_nobody_waits_for_is_ended(api, repo, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, SIDE_LOST_SEC=5)
    me = Caller(api, repo)
    jid = me.side("SLOW", sec=600)
    w = worker_of(me, asking=jid)
    for _ in range(14):                               # 묻는 동안은 산다
        time.sleep(0.5)
        assert me.ask("GET", f"/side-run/{jid}")[1]["state"] == "running"
    until(lambda: not ar_state.alive(ar_state.read(w)), 30, "아무도 안 묻는다")
    assert me.wait(jid)["rc"] == 1


@needs_box
def test_only_a_committed_branch_of_the_callers_repository(api, repo, tmp_path):
    me = Caller(api, repo)
    git(me.box.work, "checkout", "-q", "--detach")
    got = me.wait(me.side())
    assert got["rc"] == 3 and "브랜치" in got["note"] and got["text"] == got["bundle"] == ""
    (tmp_path / "home" / "plain").mkdir()
    api.stop(me.sid[:8])
    ar_state.drop(me.sid)
    code, why = Caller(api, tmp_path / "home" / "plain").ask("POST", "/side-run", {"role": "impl", "prompt": "해라"})
    assert code == 403 and "저장소" in why


@needs_box
def test_a_branch_someone_else_moved_is_not_a_start(api, repo):
    me = Caller(api, repo)
    git(me.box.work, "checkout", "-q", "-b", "feat")
    me.commit("하나")
    got = me.wait(me.side())
    assert got["rc"] == 0, got["note"]
    git(repo, "checkout", "-q", f"api/{me.sid[:8]}/feat")
    git(repo, "commit", "-q", "--allow-empty", "-m", "사람의 커밋")
    git(repo, "checkout", "-q", "main")
    me.commit("둘")
    got = me.wait(me.side())
    assert got["rc"] == 3 and "덮지 않았다" in got["note"] and [s for s in ar_state.sids() if ar_state.alive(ar_state.read(s))] == [me.sid]


# ── 부탁의 꼴 ───────────────────────────────────────────

@pytest.fixture
def side(monkeypatch, tmp_path):
    """감독 대신 이름만 든 것에 붙인 `Side`. `works` 는 `driver.work` 가 차례로 줄 답, `seen` 은 받은 것."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    ar_helpers.api_driver(monkeypatch, tmp_path)
    ar_helpers.api_specs()
    put("driver.on", "both")
    box = ar_box.Box(SID, str(tmp_path / "home"), str(tmp_path / "work"), str(tmp_path / "run"), "/repo", "b" * 40, "")
    sup = types.SimpleNamespace(sid=SID, box=box, closing=False, quit="", on_fetch=lambda q: (True, "가져왔다"))
    got = ar_side.Side(sup, 120)
    got.sup, got.works, got.seen = sup, [], []
    monkeypatch.setattr(ar_box, "standing", lambda b: ("feat", "a" * 40))
    monkeypatch.setattr(ar_box, "not_brought", lambda *a, **k: "")
    monkeypatch.setattr(ar_box, "bundle", lambda b, name, base, branches: got.seen.append(("bundle", base, list(branches))) or "/run/wd/side/x.bundle")

    def work(name, role, prompt, **kw):
        got.seen.append((name, role, prompt, kw))
        x = got.works.pop(0)
        return x() if callable(x) else x
    monkeypatch.setattr(driver, "work", work)
    return got


def done(side, **q):
    jid = side.start({"role": "impl", "prompt": "해라", **q})["id"]
    return until(lambda: (g := side.look(jid))["state"] == "done" and g)


@pytest.mark.parametrize("bad", [
    {"cwd": "/etc"}, {"role": "chat"}, {"role": ["impl"]}, {"prompt": " \n"}, {"prompt": 3}, {"prompt": "\ud800"}, {"sec": 0}, {"sec": 7201}, {"sec": True},
    {"sec": "60"}, {"sec": 1.5}, {"model": "opus"}, {"model": "lab/없다"}, {"model": 1}, {"effort": "아주"}, {"effort": {}}, {"caller": SID},
    {"base": ["main", "a" * 40]}])
def test_a_request_out_of_shape_is_refused(side, bad):
    with pytest.raises(ar_relay.Refuse) as e:
        side.start({"role": "impl", "prompt": "해라", **bad})
    assert e.value.code == 400 and side.seen == [] and not side.busy()


def test_what_the_worker_gets(side):
    put("subagent.effort_default", "high")
    side.works += [driver.Worked(0, "됐다", [], "", "s1"), driver.Worked(0, "됐다", [], "", "s2")]
    assert done(side)["model"] == "lab/small"
    assert side.seen == [("api", "impl", "해라", {"cwd": "/repo", "model": "lab/small", "effort": "high", "sec": 3600, "caller": SID, "base": ("feat", "a" * 40)})]
    assert done(side, model="lab/big", effort="low", sec=7200, role="review")["model"] == "lab/big"
    assert side.seen[1] == ("api", "review", "해라", {"cwd": "/repo", "model": "lab/big", "effort": "low", "sec": 7200, "caller": SID, "base": ("feat", "a" * 40)})


def test_the_role_setting_does_not_move_it_and_that_is_said(side):
    put("driver.role.impl", "claude")
    side.works += [driver.Worked(0, "됐다", [], "", "s1")] * 2
    got = done(side)
    assert side.seen[0][0] == got["driver"] == "api" and "Claude" in got["note"] and "API 일꾼" in got["note"]
    assert done(side, role="review")["note"] == ""


def test_a_console_that_turned_the_api_off_starts_nothing(side):
    put("driver.on", "claude")
    got = done(side)
    assert got["rc"] == 3 and got["note"] and side.seen == []


LOST = driver.Worked(1, "", ["api/11111111/feat"], f"{driver.SERVER_HEAD} — 추론 서버가 HTTP 500 으로 답했다", "s1")


def test_a_server_fault_is_tried_once_more_and_never_on_claude(side):
    side.works += [LOST, driver.Worked(0, "됐다", ["api/22222222/feat"], "", "s2")]
    got = done(side)
    assert (got["rc"], got["text"], got["driver"], got["tried"]) == (0, "됐다", "api", [{"driver": "api", "why": LOST.note}])
    assert got["branches"] == ["api/11111111/feat", "api/22222222/feat"] and "api/11111111/feat" in got["note"]
    assert [x[0] for x in side.seen] == ["api", "api", "bundle"] and side.seen[0] == side.seen[1] and side.seen[2][1:] == ("a" * 40, got["branches"])
    side.works += [LOST, LOST]
    got = done(side)
    assert got["rc"] == 1 and got["note"].startswith(driver.SERVER_HEAD) and len(got["tried"]) == 1 and side.works == []


def test_a_second_try_that_cannot_start_keeps_the_first_result(side):
    side.works += [LOST, driver.Worked(3, "", [], "API 일꾼을 못 띄웠다 — 쉰다", "")]
    got = done(side)
    assert got["rc"] == 1 and got["branches"] == LOST.branches and "못 띄웠다 — 쉰다" in got["note"] and got["tried"] == [{"driver": "api", "why": LOST.note}]


@pytest.mark.parametrize("got", [driver.Worked(1, "", [], "턴이 실패했다", "s"), driver.Worked(3, "", [], "자리가 없다", ""),
                                 driver.Worked(4, "", [], "시한", "s")])
def test_other_losses_are_final(side, got):
    side.works += [got]
    end = done(side)
    assert (end["rc"], end["note"], end["tried"]) == (got.rc, got.note, []) and len(side.seen) == 1


def test_a_bundle_that_cannot_be_made_is_said(side, monkeypatch):
    def bundle(*a):
        raise ar_box.BoxError("꾸러미를 못 만들었다")
    monkeypatch.setattr(ar_box, "bundle", bundle)
    side.works += [driver.Worked(0, "됐다", ["api/22222222/feat"], "", "s2")]
    got = done(side)
    assert (got["rc"], got["bundle"]) == (0, "") and "꾸러미를 못 만들었다" in got["note"]


def test_whatever_breaks_the_job_still_ends(side):
    side.works += [lambda: 1 / 0]
    got = done(side)
    assert got["rc"] == 1 and "ZeroDivisionError" in got["note"] and not side.busy()


def test_the_report_is_text_that_can_be_sent(side, monkeypatch):
    monkeypatch.setattr(ar_side, "REPORT_MAX", 10)
    side.works += [driver.Worked(0, "\ud800" + "가" * 20, [], "", "s")]
    got = done(side)
    assert got["text"] == "?" + "가" * 9 and "잘랐다" in got["note"] and json.dumps(got, ensure_ascii=False).encode()


def test_old_results_are_forgotten_and_an_ending_session_takes_nothing(side):
    side.works += [driver.Worked(0, "됐다", [], "", "s")] * (ar_side.KEEP + 1)
    ids = [done(side)["id"] for _ in range(ar_side.KEEP + 1)]
    with pytest.raises(ar_relay.Refuse) as e:
        side.look(ids[0])
    assert e.value.code == 404 and side.look(ids[1]) and len(set(ids)) == len(ids)
    side.sup.closing = True
    with pytest.raises(ar_relay.Refuse) as e:
        side.start({"role": "impl", "prompt": "해라"})
    assert e.value.code == 503


def test_two_calls_at_once_start_one(side):
    go = threading.Event()
    side.works += [lambda: go.wait(10) and driver.Worked(0, "됐다", [], "", "s")]
    got = []

    def call():
        try:
            got.append(side.start({"role": "impl", "prompt": "해라"})["id"])
        except ar_relay.Refuse as e:
            got.append(e.code)
    ts = [threading.Thread(target=call) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert got.count(409) == 5 and side.busy()
    go.set()
    until(lambda: not side.busy())


def test_a_worker_without_a_model_takes_the_helper_model(side):
    put("api.helper_model", "lab/big")
    side.works += [driver.Worked(0, "됐다", [], "", "s1")] * 2
    assert done(side)["model"] == "lab/big" and side.seen[0][3]["model"] == "lab/big"
    assert done(side, model="lab/small")["model"] == "lab/small"


def test_an_unusable_helper_model_leaves_the_default_and_is_said(side):
    put("api.helper_model", "lab/없다")
    side.works += [driver.Worked(0, "됐다", [], "", "s1")]
    got = done(side)
    assert got["model"] == "lab/small" and "lab/없다" in got["note"] and "기본 모델" in got["note"]
