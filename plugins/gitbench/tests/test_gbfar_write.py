"""작업자 PC 의 저장소에 Git 작업대로 쓴다(이슈 #20676 판 5) — 쓰기 일곱이 그 PC 에서 되나, 머지가 도는 저장소를 막나, 끊긴 쓰기를 「됐는지 모른다」로
두고 저절로 다시 하지 않나, 지운 기록을 잃지 않나.

그 PC 는 진짜 `errand.py serve` 하나이고(창구도 그것이 놓는다) 다리만 시험이 갈음한다."""
import fcntl
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path[:0] = [_WD, _HERE, _PLUGIN, os.path.join(_WD, "tests")]

import config  # noqa: E402
import errand  # noqa: E402
import gbfar  # noqa: E402
import gbgit  # noqa: E402
import gblock  # noqa: E402
import gbstore  # noqa: E402
import merge_worker  # noqa: E402
import pcagent  # noqa: E402
import test_gbfar  # noqa: E402
from gbfixture import _isolated_gbstore, api_get, api_post  # noqa: E402,F401
from test_gbfar import Pc, commit, g, hub, settled, url  # noqa: E402,F401


class Writer(Pc):
    """부탁까지 받는 작업자. `cut` 이 다리를 끊는 자리다 — `sent` 는 다 받고 안 나른다, `answer` 는 나르고 답을 버린다."""
    cut = ""

    def start(self):
        self.p = subprocess.Popen([sys.executable, os.path.join(_WD, "errand.py"), "serve", "--pc", self.name], env=self.env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, bufsize=0)
        self.waits, self.lock, self.up, self.asked = {}, threading.Condition(), threading.Event(), []
        threading.Thread(target=self._read, args=(self.p,), daemon=True).start()
        assert self.up.wait(30)
        path = self.top.parent / "run/ask"
        path.mkdir(parents=True, exist_ok=True)
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(str(path / f"{self.name}.sock"))
        self.ear.listen(8)
        threading.Thread(target=self._listen, args=(self.ear,), daemon=True).start()

    def stop(self):
        if self.p:
            self.ear.shutdown(socket.SHUT_RDWR)
            self.ear.close()
            os.unlink(self.top.parent / f"run/ask/{self.name}.sock")
            self.p.stdin.close()
            self.p.wait(40)
            self.p = None

    def _read(self, p):
        frames = pcagent._Frames(cap=errand.ANSWER_MAX)
        while data := os.read(p.stdout.fileno(), 1 << 16):
            for head, tail in frames.feed(data):
                if head["errand"] == "up":
                    assert not head["far"], head
                    self.up.set()
                elif head["errand"] in ("end", "is"):
                    with self.lock:
                        self.waits[head["id"]] = (head, tail)
                        self.lock.notify_all()
        p.stdout.close()

    def _listen(self, ear):
        while True:
            try:
                conn = ear.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        with conn:
            frames, got = pcagent._Frames(cap=errand.FRAME_MAX), []
            while not got:
                got = list(frames.feed(conn.recv(1 << 16)))
            head, tail = got[0]
            self.asked.append((head["errand"], json.loads(tail) if tail else None))
            if self.cut == "sent" and head["errand"] == "do":
                return
            with self.lock:
                self.waits.pop(head["id"], None)
            self.p.stdin.write(json.dumps(head).encode() + b"\n" + tail)
            p = self.p
            with self.lock:
                assert self.lock.wait_for(lambda: head["id"] in self.waits or p.poll() is not None, 60)
                if head["id"] not in self.waits:                # 자식이 죽었다
                    return
                back, body = self.waits[head["id"]]
            if self.cut == "answer" and head["errand"] == "do":
                return
            conn.sendall(json.dumps(back).encode() + b"\n" + body)

    def did(self):
        return [a["act"] for kind, a in self.asked if kind == "do"]

    def lock_file(self, repo):
        """그 PC 의 쓰기가 쥐는 파일."""
        return self.top / "s/run/bench" / (hashlib.sha256(os.path.realpath(repo).encode()).hexdigest()[:32] + ".lock")


@pytest.fixture
def w(hub, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": {"home": ""}})
    monkeypatch.setattr(test_gbfar, "Pc", Writer)
    monkeypatch.setattr(gbfar, "_flying", set())
    one = hub("w1")
    one.more, one.hub_edge = hub, hub.top / "hub/edge"
    for repo in (one.edge, one.solo):
        g(repo, "commit", "-qam", "치운다")
        g(repo, "branch", "-q", "old")
        for k in ("name", "email"):
            g(repo, "config", f"user.{k}", "t@t")
    return one


def held(path, how=fcntl.LOCK_EX):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    fcntl.flock(f, how | fcntl.LOCK_NB)
    return f


def tip(repo, ref="HEAD"):
    return g(repo, "rev-parse", ref)


def refs(repo):
    return g(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def elsewhere(w, repo, branch="main"):
    """다른 사람이 원격에 커밋 하나를 올렸다 → 그 커밋."""
    at = w.top / f"other-{time.monotonic_ns()}"
    g(w.top, "clone", "-q", "-b", branch, str(repo) + ".git", str(at))
    sha = commit(at, "c.txt", "c\n", "남의 커밋")
    g(at, "push", "-q", "origin", branch)
    return sha


def drop(w, repo="w:solo@w1", branch="old"):
    """`branch` 지우기를 보낸다 → `(코드, 본문, 그 커밋)`."""
    sha = tip(w.solo, branch)
    return *api_post(url(repo, "delete-branch"), {"branch": f"refs/heads/{branch}", "expectSha": sha}), sha


def names(key="w:solo@w1"):
    return [(d["name"], bool(d.get("unsure"))) for d in api_get(url(key, "deleted"))[1]["deleted"]]


def look(key="w:solo@w1"):
    row = api_get(url(key, "unsure"))[1]["unsure"]
    return api_post(url(key, "look"), {"id": row["id"]})


# ── 쓰기 일곱 ───────────────────────────────────────────────────────────────

def test_the_seven_writes_happen_on_that_pc(w):
    key, here = "r:edge@w1", refs(w.hub_edge)
    code, plan = api_get(url(key, "push-preview"), branch="refs/heads/main")
    assert code == 200 and plan["canPush"] and plan["registered"] == {"base": "main", "mergeQueueBusy": False}
    code, got = api_post(url(key, "push"), {"branch": "refs/heads/main", "expectSha": plan["sha"]})
    assert (code, got["ok"]) == (200, True) and tip(str(w.edge) + ".git", "main") == plan["sha"]

    far = elsewhere(w, w.edge)
    code, got = api_post(url(key, "fetch"), {})
    assert (code, got["ok"]) == (200, True) and tip(w.edge, "origin/main") == far

    code, plan = api_get(url(key, "pull-preview"))
    assert code == 200 and plan["canMerge"], plan
    code, got = api_post(url(key, "pull"), {"expectInto": plan["into"], "expectHead": plan["head"], "expectFrom": plan["fromSha"]})
    assert (code, got["ok"]) == (200, True) and tip(w.edge) == far

    code, plan = api_get(url(key, "merge-preview"), **{"from": "refs/heads/feat"})
    assert code == 200 and plan["canMerge"], plan
    code, got = api_post(url(key, "merge"), {"from": "refs/heads/feat", "expectInto": plan["into"], "expectHead": plan["head"], "expectFrom": plan["fromSha"]})
    assert (code, got["ok"]) == (200, True) and tip(w.edge, "HEAD^2") == tip(w.edge, "feat")

    g(w.edge, "push", "-q", "-u", "origin", "old")
    far = elsewhere(w, w.edge, "old")
    code, got = api_post(url(key, "update-selected"), {"branches": ["refs/heads/old", "refs/heads/feat"]})
    assert code == 200 and [r["status"] for r in got["results"]] == ["updated", "skipped"] and tip(w.edge, "old") == far

    code, got, sha = drop(w)
    assert (code, got["ok"], got["name"], got["sha"]) == (200, True, "old", sha) and "old" not in refs(w.solo) and names() == [("old", False)]
    code, got = api_post(url("w:solo@w1", "restore-branch"), {"name": "old", "sha": sha})
    assert (code, got["ok"]) == (200, True) and tip(w.solo, "old") == sha and names() == []

    assert w.did() == ["push", "fetch", "pull", "merge", "update-selected", "delete-branch", "restore-branch"]       # 동작 하나가 부탁 하나다
    assert refs(w.hub_edge) == here and not (w.top / "s/gitbench").exists()
    assert api_get(url(key, "unsure")) == api_get(url("w:solo@w1", "unsure")) == (200, {"unsure": None})


def test_that_pc_checks_the_preview_again_and_the_record_is_taken_back(w):
    was = tip(w.solo, "old")
    g(w.solo, "branch", "-qf", "old", "feat")
    code, got = api_post(url("w:solo@w1", "delete-branch"), {"branch": "refs/heads/old", "expectSha": was})
    assert code == 409 and "바뀜" in got["error"] and got["current"] == tip(w.solo, "old") and names() == []
    code, got = drop(w)[:2]                                     # 머지 안 된 커밋이 있다
    assert code == 409 and "머지 안 된 커밋" in got["error"] and names() == [] and "old" in refs(w.solo)
    assert api_post(url("w:solo@w1", "restore-branch"), {"name": "old2", "sha": was})[0] == 409
    assert api_post(url("r:edge@w1", "delete-branch"), {"branch": "refs/heads/old", "expectSha": was})[0] == 403
    assert api_post(url("r:edge@w1", "push"), {"branch": "--all", "expectSha": was})[0] == 400
    assert api_get(url("w:solo@w1", "unsure"))[1] == {"unsure": None}


def test_a_record_of_a_branch_really_deleted_survives_a_second_press(w):
    sha = drop(w)[2]
    code, got = api_post(url("w:solo@w1", "delete-branch"), {"branch": "refs/heads/old", "expectSha": sha})
    assert code == 404 and names() == [("old", False)]


def test_values_are_checked_on_that_pc(w):
    for a in ({"act": "refs", "key": "r:edge", "form": {}}, {"act": "push", "key": "/etc", "form": {}},
              {"act": "push", "key": "r:edge", "form": {"argv": ["--force"]}}, {"act": "restore-branch", "key": "w:solo", "form": {}},
              {"act": "fetch", "key": "r:nowhere", "form": {}}):
        with pytest.raises(errand.Refused):
            errand.call("w1", "bench", a)


# ── 머지가 도는 저장소 ──────────────────────────────────────────────────────

def test_a_merge_worker_at_that_pc_stops_the_write(w):
    config.MERGE_REPOS["edge"]["home"] = "w1"
    f = held(w.top / ".watchdog/merge-worker.edge.lock")
    code, plan = api_get(url("r:edge@w1", "push-preview"), branch="refs/heads/main")
    assert (code, plan["canPush"], plan["reason"], plan["registered"]["mergeQueueBusy"]) == (200, False, gblock.MERGE_QUEUE_BUSY, True)
    assert api_post(url("r:edge@w1", "fetch"), {}) == (409, {"error": gblock.MERGE_QUEUE_BUSY})
    f.close()
    assert api_post(url("r:edge@w1", "fetch"), {})[0] == 200


def test_a_merge_worker_at_the_hub_stops_the_write_there_too(w):
    lock = merge_worker.acquire_lock("edge")
    try:
        plan = api_get(url("r:edge@w1", "push-preview"), branch="refs/heads/main")[1]
        assert (plan["canPush"], plan["reason"], plan["registered"]["mergeQueueBusy"]) == (False, gblock.MERGE_QUEUE_BUSY, True)
        assert api_post(url("r:edge@w1", "fetch"), {}) == (409, {"error": gblock.MERGE_QUEUE_BUSY}) and not w.did()
        assert api_post(url("w:solo@w1", "fetch"), {})[0] == 200         # 등록 저장소와 상관없는 폴더
    finally:
        lock.close()


def test_a_merge_worker_at_a_third_pc_and_at_a_worker_for_the_hub(w):
    third = w.more("w2")
    config.MERGE_REPOS["edge"]["home"] = "w2"
    assert api_post(url("r:edge@w1", "fetch"), {})[0] == 200
    f = held(third.top / ".watchdog/merge-worker.edge.lock")
    for key in ("r:edge@w1", "r:edge"):
        assert api_post(url(key, "fetch"), {}) == (409, {"error": gblock.MERGE_QUEUE_BUSY})
        plan = api_get(url(key, "push-preview"), branch="refs/heads/main")[1]
        assert (plan["canPush"], plan["registered"]["mergeQueueBusy"]) == (False, True)
    f.close()
    third.stop()
    for key in ("r:edge@w1", "r:edge"):                         # 못 물은 것은 「안 돈다」가 아니다
        code, got = api_post(url(key, "fetch"), {})
        assert code == 409 and "모른다" in got["error"] and "w2" in got["error"]
        plan = api_get(url(key, "push-preview"), branch="refs/heads/main")[1]
        assert (plan["canPush"], plan["registered"]["mergeQueueBusy"]) == (False, None) and "모른다" in plan["reason"]
    assert w.did() == ["fetch"]


def test_a_folder_that_shares_a_registered_repository_is_stopped_with_it(w):
    g(w.edge, "worktree", "add", "-q", str(w.top / "work/twin"), "feat")
    lock = merge_worker.acquire_lock("edge")
    try:
        assert api_post(url("w:twin@w1", "fetch"), {}) == (409, {"error": gblock.MERGE_QUEUE_BUSY}) and not w.did()
    finally:
        lock.close()
    assert drop(w, "w:twin@w1")[0] == 403 and names("w:twin@w1") == []


def test_another_write_there_is_told_as_a_write_and_not_as_a_merge(w):
    """미리보기를 답하는 창구와 쓰는 자식은 다른 프로세스다."""
    f = held(w.lock_file(w.solo))
    plan = api_get(url("w:solo@w1", "delete-preview"), branch="refs/heads/old")[1]
    assert (plan["canDelete"], plan["reason"]) == (False, gblock.WRITE_BUSY)
    code, got = drop(w)[:2]
    assert (code, got) == (409, {"error": gblock.WRITE_BUSY}) and names() == []
    f.close()


# ── 끊긴 때 셋 ──────────────────────────────────────────────────────────────

def test_cut_before_it_was_sent_is_not_done(w):
    settled()
    w.stop()
    code, got, _sha = drop(w)[:3]
    assert (code, got["far"]) == (503, "away") and "닿지 않는다" in got["error"] and names() == [] and "old" in refs(w.solo)
    assert api_get(url("w:solo@w1", "unsure"))[1] == {"unsure": None}


def test_cut_after_it_was_sent_is_not_known_and_a_look_finds_it_was_not_done(w):
    w.cut = "sent"
    code, got, sha = drop(w)
    assert (code, got["far"], got["unsure"]["act"], got["unsure"]["running"]) == (504, "unsure", "delete-branch", False)
    assert "됐는지 모른다" in got["error"] and got["unsure"]["hint"] and names() == [("old", True)]
    w.cut = ""
    for act, form in (("fetch", {}), ("delete-branch", {"branch": "refs/heads/old", "expectSha": sha})):
        code, body = api_post(url("w:solo@w1", act), form)      # 가리기 전에는 아무 쓰기도 안 보낸다
        assert (code, body["far"], body["unsure"]["id"]) == (409, "unsure", got["unsure"]["id"])
    assert w.did() == ["delete-branch"]
    assert look()[1]["state"] == "undone" and names() == [] and "old" in refs(w.solo)
    assert api_post(url("w:solo@w1", "look"), {"id": got["unsure"]["id"]}) == (200, {"state": "gone"})
    assert drop(w)[0] == 200


def test_an_answer_that_was_lost_is_read_again_and_never_done_again(w):
    w.cut = "answer"
    code, got, sha = drop(w)
    assert (code, got["far"]) == (504, "unsure") and "old" not in refs(w.solo) and names() == [("old", True)]
    code, body = look()
    assert (code, body["state"], body["status"], body["body"]["ok"], body["body"]["sha"]) == (200, "answered", 200, True, sha)
    assert names() == [("old", False)] and w.did() == ["delete-branch"]
    assert api_post(url("w:solo@w1", "restore-branch"), {"name": "old", "sha": sha})[1]["far"] == "unsure"
    assert look()[1]["state"] == "answered" and names() == [] and tip(w.solo, "old") == sha
    was = tip(w.solo, "old")
    g(w.solo, "branch", "-qf", "old", "feat")
    api_post(url("w:solo@w1", "delete-branch"), {"branch": "refs/heads/old", "expectSha": was})
    body = look()[1]                                            # 그 PC 가 거절한 것도 답이다
    assert (body["state"], body["status"]) == ("answered", 409) and "바뀜" in body["body"]["error"] and names() == []


def test_not_known_outlives_the_console_and_a_dead_pc(w, monkeypatch):
    w.cut = "answer"
    drop(w)
    monkeypatch.setattr(gbfar, "_flying", set())                # 새 콘솔
    w.stop()
    assert names() == [("old", True)] and api_get(url("w:solo@w1", "unsure"))[1]["unsure"]["say"] == "브랜치 지우기"
    code, got = look()
    assert (code, got["far"]) == (503, "away") and names() == [("old", True)]


def _halfway(w, state="started"):
    """그 PC 가 하다가 죽어 장부에 답이 없다."""
    id = gbstore.asked("w:solo@w1")["id"]
    if state:
        (w.top / f"s/run/errands/{id}.json").write_text(json.dumps({"name": "bench", "state": state, "at": 1}))
    else:
        (w.top / f"s/run/errands/{id}.json").unlink()


def _older(monkeypatch, sec):
    now = time.time
    monkeypatch.setattr(gbfar.time, "time", lambda: now() + sec)


@pytest.mark.parametrize("state,sec", [("started", gbfar.START_SEC), ("", errand.KEEP_SEC)])
@pytest.mark.parametrize("did", [True, False])
def test_what_the_book_does_not_know_is_read_from_the_branches(w, monkeypatch, did, state, sec):
    w.cut = "answer"
    sha = drop(w)[2]
    if not did:
        g(w.solo, "branch", "old", sha)
    _halfway(w, state)
    if state:
        assert look()[1] == {"state": "running"}                # 막 시작해 아직 잠금을 안 쥔 것일 수 있다
    _older(monkeypatch, sec + 1)
    f = held(w.lock_file(w.solo))
    assert look()[1] == {"state": "running"} and names() == [("old", True)]
    f.close()
    got = look()[1]
    assert (got["state"], got.get("seen")) == (("answered", True) if did else ("undone", None))
    assert names() == ([("old", False)] if did else []) and api_get(url("w:solo@w1", "unsure"))[1] == {"unsure": None}


def test_a_push_that_died_halfway_can_not_be_known_and_says_where_to_look(w, monkeypatch):
    w.cut = "answer"
    api_post(url("w:solo@w1", "push"), {"branch": "refs/heads/main", "expectSha": tip(w.solo)})
    _halfway(w)
    _older(monkeypatch, gbfar.START_SEC + 1)
    assert look()[1] == {"state": "running"}                    # 그 PC 에서 차례를 기다리다 막 시작한 것일 수 있다 — 처음 들은 때부터 센다
    _older(monkeypatch, gbfar.START_SEC + 1)
    got = look()[1]
    assert got["state"] == "lost" and got["why"] and "원격 브랜치" in got["hint"] and api_get(url("w:solo@w1", "unsure"))[1] == {"unsure": None}


def _is_free(path):
    try:
        held(path).close()
    except BlockingIOError:
        return False
    return True


def _until(ok, sec=20):
    end = time.monotonic() + sec
    while not ok():
        assert time.monotonic() < end
        time.sleep(.05)


def test_the_locks_outlive_the_killed_child_until_its_git_is_gone(w, monkeypatch):
    """부탁의 자식은 배포마다 갈린다. 남은 git 이 도는 동안 머지 워커도 새 쓰기도 못 들어온다."""
    go = w.top / "go"
    g(w.edge, "config", "remote.origin.uploadpack", f"touch {go}.on; while [ ! -e {go} ]; do sleep .05; done; git-upload-pack")
    asked = threading.Thread(target=api_post, args=(url("r:edge@w1", "fetch"), {}), daemon=True)
    asked.start()
    _until((w.top / "go.on").exists)
    bench, merge = w.lock_file(w.edge), next(w.top.rglob("merge-worker.edge.lock"))
    was = tip(w.edge, "origin/main")
    now = elsewhere(w, w.edge)
    w.p.kill()
    w.p.wait()
    with w.lock:
        w.lock.notify_all()
    asked.join(20)
    try:
        assert not _is_free(bench) and not _is_free(merge)
    finally:
        go.write_text("")
    _until(lambda: _is_free(bench) and _is_free(merge))
    assert was != now and tip(w.edge, "origin/main") == now          # 남은 git 은 제 일을 끝냈다
    w.ear.close()
    w.p = None


@pytest.fixture
def benched(tmp_path, monkeypatch):
    """`writing` 을 이 프로세스에서 작업자처럼 쓴다."""
    monkeypatch.setattr(gblock, "shared", True)
    repo = tmp_path / "solo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "main")
    g(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "하나")
    from gbrepos import Repo
    return Repo("w:solo", "solo", "w", str(repo), "")


def test_what_git_leaves_behind_does_not_keep_the_lock(benched, tmp_path):
    hook = tmp_path / "solo/.git/hooks/post-checkout"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\nsleep 30 </dev/null >/dev/null 2>&1 &\necho $! > {tmp_path}/left\n")
    hook.chmod(0o755)
    with gblock.writing(benched):
        gbgit.run(benched.path, ["checkout", "-q", "-b", "more"], write=True)
        beside = subprocess.Popen(["sleep", "30"])
        assert gblock._flock(benched, fcntl.LOCK_SH) is None
    left = int((tmp_path / "left").read_text())
    try:
        os.kill(left, 0)
        got = gblock._flock(benched, fcntl.LOCK_EX)
        assert got is not None
        got.close()
    finally:
        os.kill(left, 9)
        beside.kill()
        beside.wait()


def test_a_held_write_still_fails_and_times_out_like_before(benched):
    with gblock.writing(benched):
        assert gbgit.run(benched.path, ["branch", "main"], write=True, ok=None).rc == 128
        with pytest.raises(gbgit.GitError) as e:
            gbgit.run(benched.path, ["-c", "alias.nap=!sleep 30", "nap"], write=True, timeout=1)
        assert e.value.status == 504
    got = gblock._flock(benched, fcntl.LOCK_EX)
    assert got is not None
    got.close()


def test_a_name_standing_at_another_commit_is_not_an_undone_delete(w, monkeypatch):
    w.cut = "answer"
    drop(w)
    commit(w.solo, "z.txt", "z\n", "새 커밋")
    g(w.solo, "branch", "old")
    _halfway(w)
    assert look() == (200, {"state": "running"})
    _older(monkeypatch, gbfar.START_SEC + 1)
    assert look()[1]["state"] == "lost" and names() == [("old", False)]


def test_a_second_delete_keeps_the_record_the_first_one_left():
    """둘째 요청이 시키기를 적는 사이 첫째가 끝나 기록을 남겼다."""
    row = {"id": "a" * 32, "act": "delete-branch", "at": "", "ts": 1, "form": {}, "name": "old", "sha": "b" * 40, "fresh": True}
    gbstore.add_deleted("w:solo@w1", "old", "b" * 40)
    assert gbstore.ask_begin("w:solo@w1", row) is None and not gbstore.asked("w:solo@w1")["fresh"]
    gbfar._undone("w:solo@w1", row)
    assert [d["name"] for d in gbstore.deleted("w:solo@w1")] == ["old"]


def test_a_write_that_still_waits_for_its_answer(w, monkeypatch):
    seen = []

    def call(*a, **k):
        seen.append(api_get(url("w:solo@w1", "unsure"))[1]["unsure"]["running"])
        seen.append(api_post(url("w:solo@w1", "fetch"), {}))
        seen.append(look()[1])
        return {"status": 200, "body": {"ok": True, "output": ""}, "kept": False}
    monkeypatch.setattr(errand, "call", call)
    assert api_post(url("w:solo@w1", "fetch"), {})[0] == 200
    assert seen == [True, (409, {"error": gblock.WRITE_BUSY}), {"state": "running"}]


# ── 다른 PC 가 없을 때 ──────────────────────────────────────────────────────

def test_without_another_pc_a_write_does_nothing_more(hub, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": {}})
    for mod, name in ((errand, "call"), (errand, "ask_what"), (gbfar, "_ask"), (gbfar, "_now"), (gbstore, "ask_begin"), (gblock, "_flock")):
        monkeypatch.setattr(mod, name, lambda *a, **k: pytest.fail("다른 PC 의 길로 갔다"))
    edge = hub.top / "hub/edge"
    code, got = api_post(url("r:edge", "push"), {"branch": "refs/heads/main", "expectSha": tip(edge)})
    assert (code, got["ok"]) == (200, True) and not (hub.top / "run/bench").exists() and not gblock.shared
    assert api_post(url("r:edge", "look"), {"id": "x"}) == (404, {"error": "없는 주소"})
    assert api_post(url("r:edge@w1", "fetch"), {}) == (404, {"error": "저장소 없음"})
