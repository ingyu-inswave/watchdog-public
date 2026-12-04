"""팀 콘솔 P5 Task 8 — 실행기의 `submit`·`submit_after`(이슈 #1161, 하위 설계 4 의 4.2·7.1·9.2).

진짜 git 으로 잰다 — `tmp_path` 에 bare 저장소(`origin`)와 클론(이 실행기의 체크아웃 `me`, 남의 PC `other`)을 만든다
(네트워크 0). 잰다:
- 제출: 앞선 커밋이 없으면 `empty`, 있으면 bundle 을 떠 Task 7 의 쿼리 꼴로 올린다. 올린 bundle 은 새 클론에서
  `git bundle verify` 가 통과하고 끝이 `head_sha` 다(진짜 팀 콘솔 끝점까지 간다).
- 묶음에 든 개인 큐 요청만 `requests` 에 싣는다(`git merge-base --is-ancestor`).
- 50MB(`merge_bundles.BUNDLE_MAX`)를 넘으면 올리지 않고 `too_big`·커밋 수, 콘솔 기록 몫이 제출자에게 알린다.
- 따라잡기: 개인 develop 이 제출한 끝 그대로면 fast-forward(`GIT_REFLOG_ACTION="watchdog sync"`), 움직였으면 둔다.
- 개인 락을 다른 프로세스가 쥐면 「끝나지 않음」이고, 콘솔이 같은 일을 `not_before` 를 붙여 다시 넣는다.

라이브 자리를 건드리지 않는다 — 개인 락 파일·bundle 자리는 이 파일의 autouse 가 `tmp_path` 로 돌리고(conftest 와 겹친다),
git 전역 설정은 빈 임시 파일로 돌려 사용자 훅·설정이 끼지 않게 한다.
"""
import json
import os
import socket
import stat
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import console
import executor
import merge_bundles
import merge_worker
import people
import repos
import sesstoken
import team_merge_exec
import team_queue
import tracker
import work
from helpers import LiveConsole

PAYLOAD = {"repo": "r1", "base": "develop", "trigger": "schedule"}


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "locks" / "merge-worker.lock"))
    monkeypatch.setattr(merge_bundles, "BUNDLE_DIR", str(tmp_path / "bundles"))
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)


def _sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo, name, body=None):
    (repo / name).write_text(body or f"{name}\n")
    _sh(repo, "add", name)
    _sh(repo, "commit", "-q", "-m", name)
    return _sh(repo, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path):
    """origin(bare, base develop)과 클론 둘 — `me` 는 이 실행기의 체크아웃, `other` 는 남의 PC."""
    origin = tmp_path / "origin.git"
    _sh(tmp_path, "init", "-q", "--bare", "-b", "develop", str(origin))
    seed = tmp_path / "seed"
    _sh(tmp_path, "clone", "-q", str(origin), str(seed))
    _sh(seed, "symbolic-ref", "HEAD", "refs/heads/develop")
    _commit(seed, "base.txt")
    _sh(seed, "push", "-q", "origin", "develop")
    out = {"origin": origin, "tmp": tmp_path}
    for name in ("me", "other"):
        _sh(tmp_path, "clone", "-q", str(origin), str(tmp_path / name))
        out[name] = tmp_path / name
    out["conf"] = {"repos": {"r1": str(out["me"])}}
    return out


class FakeClient:
    """콘솔 대역 — 제출 후보 받기(`get`)와 올리기. 받은 경로·올린 bundle 바이트를 남긴다."""

    def __init__(self, submission=42, merged=()):
        self.calls = []
        self.gets = []
        self.submission = submission
        self.merged = [{"id": rid, "sha": sha} for rid, sha in merged]

    def get(self, path):
        self.gets.append(path)
        return {"merged": self.merged}

    def upload(self, path, file_path):
        with open(file_path, "rb") as f:
            self.calls.append((path, f.read()))
        return {"submission": self.submission}


def _query(path):
    head, _, q = path.partition("?")
    assert head == merge_bundles.API
    return {k: v[0] if v else "" for k, v in urllib.parse.parse_qs(q, keep_blank_values=True).items()}


def _hold_personal_lock():
    """다른 프로세스가 개인 락 flock 을 쥔다(게이트나 야간 실행의 자리). 돌려준 프로세스의 stdin 을 닫으면 놓는다."""
    held = merge_worker.lock_path("r1")      # 그 저장소 개인 락(이슈 #1538 — 저장소마다)
    os.makedirs(os.path.dirname(held), exist_ok=True)
    code = ("import fcntl, sys\nf = open(sys.argv[1], 'w')\nfcntl.flock(f.fileno(), fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\nsys.stdin.read()\n")
    p = subprocess.Popen([sys.executable, "-c", code, held], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


def _release(p):
    p.stdin.close()
    p.wait(timeout=10)
    p.stdout.close()


# ── 콘솔 쪽(기록 몫) ──────────────────────────────────────────────────────────

@pytest.fixture
def c(monkeypatch):
    """팀 모드 콘솔 DB. 기록 몫 등록은 이 시험 안에서만 산다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    team_queue.register_records()
    conn = tracker.connect()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def notes(monkeypatch):
    calls = []
    monkeypatch.setattr(team_queue, "_notify",
                        lambda conn, event, sub, **kw: calls.append((event, sub["id"] if sub else None, kw)))
    return calls


def _member(c, login="mia"):
    uid = people.add(c, login, role="member")
    eid, tok = people.executor_new(c, uid, f"{login}-pc")
    return uid, eid, tok


def _leased(c, eid, kind, payload, uid):
    wid = work.enqueue(c, kind, payload, executor_id=eid, requested_by=uid)
    assert [r["id"] for r in work.lease(c, eid, free=0)] == [wid]
    work.report(c, eid, wid, "started", {}, lease_sec=600)
    return wid


def _rows(c, kind):
    return [dict(r) for r in c.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


# ── 제출 ────────────────────────────────────────────────────────────────────

def test_submit_empty_when_nothing_ahead(world):
    client = FakeClient()
    assert team_merge_exec.do_submit(PAYLOAD, world["conf"], client) == ("done", {"empty": True})
    # 남이 origin 을 앞으로 밀었어도 내 develop 이 앞서지 않았으면 올릴 것이 없다.
    _commit(world["other"], "theirs.txt")
    _sh(world["other"], "push", "-q", "origin", "develop")
    assert team_merge_exec.do_submit(PAYLOAD, world["conf"], client) == ("done", {"empty": True})
    assert client.calls == []
    assert _sh(world["me"], "rev-parse", "origin/develop") == _sh(world["other"], "rev-parse", "HEAD"), \
        "제출은 먼저 git fetch origin <base> 를 한다"


def test_submit_uploads_task7_query(world):
    me = world["me"]
    src = _sh(me, "rev-parse", "origin/develop")
    _commit(me, "a.txt")
    head = _commit(me, "b.txt")
    client = FakeClient(submission=7)
    assert team_merge_exec.do_submit(dict(PAYLOAD, trigger="manual"), world["conf"], client) == \
        ("done", {"submitted": 7})
    [(path, body)] = client.calls
    assert _query(path) == {"repo": "r1", "base": "develop", "head": head, "src": src, "commits": "2",
                            "requests": "", "trigger": "manual"}
    assert body.startswith(b"# v2 git bundle\n")


@pytest.fixture
def team(monkeypatch, tmp_path):
    """진짜 팀 콘솔(소켓) — 올리기가 Task 7 끝점을 지나 제출 줄과 bundle 파일을 만드는지 잰다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "submit-shared-token")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"submit: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    with lc:
        yield lc


def test_submit_bundle_verifies_on_fresh_clone(world, team):
    conn = tracker.connect()
    try:
        uid, eid, tok = _member(conn)
        repos.add(conn, "r1", github="o/r1", base="develop")
    finally:
        conn.close()
    me = world["me"]
    src = _sh(me, "rev-parse", "origin/develop")
    _commit(me, "a.txt")
    head = _commit(me, "b.txt")
    conf = dict(world["conf"], console=team.base, token=tok)
    state, result = team_merge_exec.do_submit(PAYLOAD, conf, executor.Client(conf))
    assert state == "done" and set(result) == {"submitted"}
    sid = result["submitted"]
    conn = tracker.connect()
    try:
        sub = dict(tracker.sub_get(conn, sid))
    finally:
        conn.close()
    assert (sub["executor"], sub["requested_by"], sub["repo"], sub["base"], sub["head_sha"],
            sub["src_origin_sha"], sub["commits"], sub["trigger"]) == \
        (eid, uid, "r1", "develop", head, src, 2, "schedule")
    assert json.loads(sub["requests"] or "[]") == []
    bundle = merge_bundles.path_for(sid)
    assert sub["bundle"] == bundle.name and bundle.is_file()
    # 새 클론(제출자 develop 을 모르는 머지 실행기의 자리)에서 bundle 이 선다 — 선행 커밋은 origin 에 있다.
    fresh = world["tmp"] / "fresh"
    _sh(world["tmp"], "clone", "-q", str(world["origin"]), str(fresh))
    _sh(fresh, "bundle", "verify", str(bundle))
    _sh(fresh, "fetch", "-q", str(bundle), "develop:refs/watchdog/team/s%d" % sid)
    assert _sh(fresh, "rev-parse", f"refs/watchdog/team/s{sid}") == head
    assert _sh(fresh, "rev-list", "--count", f"{src}..refs/watchdog/team/s{sid}") == "2"


# `merge_worker` 가 `merged` 줄에 적는 detail 꼴 그대로(줄인 sha 뒤) — merge_worker.py 의 `_mark(…, "merged", sha)`,
# 타임아웃 갈래 `done`, 확인 불가 뒤 잼 `detail`. 그 글을 바꾸면 여기도 바꾼다.
TIMEOUT_TAIL = "merge 명령은 타임아웃했지만 커밋은 남았다(post-merge 훅이 늦은 것으로 보인다)"
MEASURED_TAIL = "확인 불가 뒤 잼: 실행기가 머지 도중 멈췄고 머지는 develop 에 있다"


def _mr(conn, eid, repo, state, detail, submission=None):
    """개인 큐 요청 한 줄(콘솔 DB) — 머지 sha 는 `detail` 의 첫 토큰이다."""
    cur = conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,"
                       "executor,submission) VALUES(1,?,?,'develop','g',?,?,'t','t',?,?)",
                       (repo, f"b{conn.execute('SELECT COUNT(*) FROM merge_request').fetchone()[0]}", state,
                        detail, eid, submission))
    conn.commit()
    return cur.lastrowid


def _get(lc, path, tok):
    status, _h, text = lc.request("GET", path, {"X-Watchdog-Token": tok}, b"")
    return status, json.loads(text)


def test_merged_endpoint_lists_own_unsubmitted(team):
    """`GET /api/merge/submissions/merged?repo=` — 부른 실행기의 `merged` 이고 제출에 안 실린 요청만(결정 T8a)."""
    conn = tracker.connect()
    try:
        _u, mia, mia_tok = _member(conn, "mia")
        _u, bob, bob_tok = _member(conn, "bob")
        a, b, d = "a" * 40, "b" * 40, "d" * 40
        mine = _mr(conn, mia, "r1", "merged", f"{a} 3-way")
        short = _mr(conn, mia, "r1", "merged", f"abcdef1 — {TIMEOUT_TAIL}")   # merge_worker 의 줄인 꼴
        _mr(conn, mia, "r1", "merged", f"? — {TIMEOUT_TAIL}")  # sha 를 못 읽은 줄
        _mr(conn, mia, "r1", "merged", "abc12")               # 7자보다 짧다
        _mr(conn, mia, "r1", "merged", b, submission=4)        # 이미 제출에 실렸다
        _mr(conn, mia, "r1", "approved", "")                  # 아직 머지 전
        _mr(conn, mia, "r2", "merged", d)                     # 다른 저장소
        _mr(conn, mia, "r1", "merged", "실패 뒤 손으로 고침")   # sha 가 아니다
        bobs = _mr(conn, bob, "r1", "merged", d)              # 남의 실행기
    finally:
        conn.close()
    api = merge_bundles.MERGED_API
    assert _get(team, api + "?repo=r1", mia_tok) == \
        (200, {"merged": [{"id": mine, "sha": a}, {"id": short, "sha": "abcdef1"}]})
    assert _get(team, api + "?repo=r1", bob_tok) == (200, {"merged": [{"id": bobs, "sha": d}]})
    assert _get(team, api, mia_tok)[0] == 400
    status, _h, _text = team.request("POST", api + "?repo=r1", {"X-Watchdog-Token": mia_tok,
                                                               "Content-Type": "application/octet-stream"}, b"x")
    assert status == 405


def test_submit_wired_requests_through_console(world, team):
    """실행기 배선 그대로(`executor._call` → `do_submit` → 진짜 `Client`) — 콘솔이 낸 후보 가운데 묶음 안의 것만 실린다."""
    me = world["me"]
    _sh(me, "checkout", "-q", "-b", "req-old")
    _commit(me, "old.txt")
    _sh(me, "checkout", "-q", "develop")
    _sh(me, "merge", "-q", "--no-ff", "req-old", "-m", "merge old")
    old = _sh(me, "rev-parse", "HEAD")
    _sh(me, "push", "-q", "origin", "develop")
    new = _commit(me, "new.txt")
    late = _commit(me, "late.txt")
    measured = _commit(me, "measured.txt")

    def short(sha):
        return _sh(me, "rev-parse", "--short", sha)
    conn = tracker.connect()
    try:
        _uid, eid, tok = _member(conn)
        repos.add(conn, "r1", github="o/r1", base="develop")
        # merge_worker 가 적는 그대로 — 줄인 sha 하나, 또는 그 뒤 「 — 」 와 사유.
        r_old = _mr(conn, eid, "r1", "merged", short(old))     # 지난 묶음(이미 origin)인데 아직 연결이 안 된 줄
        r_new = _mr(conn, eid, "r1", "merged", short(new))
        r_late = _mr(conn, eid, "r1", "merged", f"{short(late)} — {TIMEOUT_TAIL}")
        r_measured = _mr(conn, eid, "r1", "merged", f"{short(measured)} — {MEASURED_TAIL}")
        _mr(conn, eid, "r1", "merged", f"? — {TIMEOUT_TAIL}")
    finally:
        conn.close()
    conf = dict(world["conf"], console=team.base, token=tok)
    state, result = executor._call("submit", PAYLOAD, conf)
    assert state == "done", result
    conn = tracker.connect()
    try:
        sub = dict(tracker.sub_get(conn, result["submitted"]))
    finally:
        conn.close()
    assert json.loads(sub["requests"]) == [r_new, r_late, r_measured] and r_old not in json.loads(sub["requests"])


def test_submit_lists_requests_in_bundle(world):
    me = world["me"]

    def merged(branch, name):
        _sh(me, "checkout", "-q", "-b", branch)
        _commit(me, name)
        _sh(me, "checkout", "-q", "develop")
        _sh(me, "merge", "-q", "--no-ff", branch, "-m", f"merge {branch}")
        return _sh(me, "rev-parse", "HEAD")

    old = merged("req5", "five.txt")
    _sh(me, "push", "-q", "origin", "develop")           # 요청 5 는 이미 origin 에 있다 — 지난 제출의 몫
    in_bundle = merged("req3", "three.txt")
    ff_tip = _commit(me, "direct.txt")                    # fast-forward 머지의 머지 sha 는 브랜치 끝 자체다
    _sh(me, "checkout", "-q", "-b", "req7")
    stray = _commit(me, "seven.txt")                      # 요청 7 의 sha 는 개인 develop 에 없다
    _sh(me, "checkout", "-q", "develop")
    short3 = _sh(me, "rev-parse", "--short", in_bundle)
    # 줄인 sha(merge_worker 꼴)도 풀어 잰다. 못 푸는 것(없는 커밋)·16진이 아닌 것은 뺀다.
    cands = [(5, old), (3, in_bundle), (7, stray), (9, ""), (4, ff_tip), (3, in_bundle), (6, short3),
             (8, "deadbee"), (10, "-x"), (11, "?")]
    client = FakeClient(merged=cands)
    assert team_merge_exec.do_submit(PAYLOAD, world["conf"], client) == ("done", {"submitted": 42})
    assert client.gets == [merge_bundles.MERGED_API + "?repo=r1"], "후보는 콘솔에 묻는다(결정 T8a)"
    q = _query(client.calls[0][0])
    assert q["requests"] == "3,4,6"
    assert q["commits"] == "3"                             # 요청 3 의 커밋과 그 머지 커밋, direct — 요청 7 은 밖
    assert team_merge_exec.requests_in_bundle(str(me), cands, q["src"], q["head"]) == [3, 4, 6]


def test_submit_too_big_reports(world, monkeypatch, c, notes):
    me = world["me"]
    _commit(me, "big.txt", "x" * 4000)
    client = FakeClient()
    monkeypatch.setattr(merge_bundles, "BUNDLE_MAX", 100)
    state, result = team_merge_exec.do_submit(PAYLOAD, world["conf"], client)
    assert state == "done" and result["too_big"] is True and result["commits"] == 1 and result["bytes"] > 100
    assert client.calls == [], "50MB 를 넘는 bundle 은 올리지 않는다"
    # 경계 — 상한과 같은 크기는 올린다.
    monkeypatch.setattr(merge_bundles, "BUNDLE_MAX", result["bytes"])
    assert team_merge_exec.do_submit(PAYLOAD, world["conf"], client) == ("done", {"submitted": 42})
    # 콘솔 기록 몫 — 제출 줄은 생기지 않고, 제출자에게 커밋 수와 함께 알린다.
    uid, eid, _tok = _member(c)
    wid = _leased(c, eid, "submit", PAYLOAD, uid)
    work.report(c, eid, wid, "done", result)
    assert c.execute("SELECT COUNT(*) FROM merge_submission").fetchone()[0] == 0
    [(event, sub, kw)] = notes
    assert (event, sub, kw["executor"], kw["user"], kw["repo"], kw["commits"], kw["bytes"]) == \
        ("submit_too_big", None, eid, str(uid), "r1", 1, result["bytes"])
    assert kw["text"] == "묶음이 50MB 를 넘는다(커밋 1개) — 개인 develop 이 오래 안 올라갔다"
    assert [r["state"] for r in _rows(c, "submit")] == ["done"], "too_big 은 다시 넣지 않는다"


def test_submitted_record_notifies_submitter(c, notes):
    uid, eid, _tok = _member(c)
    sid = team_queue.receive(c, executor_id=eid, user_id=uid, repo="r1", base="develop", head_sha="a" * 40,
                             src_origin_sha="b" * 40, commits=1, requests=[], trigger="schedule",
                             bundle_name="s.bundle")
    wid = _leased(c, eid, "submit", PAYLOAD, uid)
    work.report(c, eid, wid, "done", {"submitted": sid})
    assert [(e, s) for e, s, _kw in notes] == [("submitted", sid)]
    wid = _leased(c, eid, "submit", PAYLOAD, uid)
    work.report(c, eid, wid, "done", {"empty": True})
    assert len(notes) == 1, "빈 묶음은 알리지 않는다"


# ── 따라잡기 ──────────────────────────────────────────────────────────────────

def _landed(world):
    """제출(내 develop 끝 H)이 착지해 origin/develop 이 H 의 자손이 된 꼴 — 착지 M 자리에 남의 커밋을 얹는다."""
    me, other = world["me"], world["other"]
    head = _commit(me, "mine.txt")
    _sh(me, "push", "-q", "origin", "develop")
    _sh(other, "pull", "-q", "--ff-only", "origin", "develop")
    landed = _commit(other, "theirs.txt")
    _sh(other, "push", "-q", "origin", "develop")
    return head, landed


def _after_payload(head):
    return {"submission": 5, "repo": "r1", "base": "develop", "head_sha": head, "landed_sha": "f" * 40}


def test_submit_after_fast_forwards(world):
    head, landed = _landed(world)
    assert team_merge_exec.do_submit_after(_after_payload(head), world["conf"]) == \
        ("done", {"fast_forwarded": landed})
    me = world["me"]
    assert _sh(me, "rev-parse", "develop") == landed
    assert _sh(me, "status", "--porcelain") == "", "체크아웃된 develop 의 작업 트리도 따라온다"
    assert _sh(me, "rev-list", "--merges", "--count", f"{head}..develop") == "0", "따로 머지 커밋을 만들지 않는다"


def test_submit_after_kept_when_moved(world):
    head, _landed_sha = _landed(world)
    moved = _commit(world["me"], "later.txt")              # 그새 개인 큐가 더 머지했다
    assert team_merge_exec.do_submit_after(_after_payload(head), world["conf"]) == ("done", {"kept": moved})
    assert _sh(world["me"], "rev-parse", "develop") == moved


def test_submit_after_reflog_action(world):
    head, landed = _landed(world)
    me = world["me"]
    seen = world["tmp"] / "post-merge.txt"
    hook = me / ".git" / "hooks" / "post-merge"
    hook.write_text(f'#!/bin/sh\nprintf "%s" "$GIT_REFLOG_ACTION" > "{seen}"\n')
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    assert team_merge_exec.do_submit_after(_after_payload(head), world["conf"])[1] == {"fast_forwarded": landed}
    assert seen.read_text() == "watchdog sync", "post-merge 훅이 소스 브랜치 이름으로 읽는 글자"
    assert _sh(me, "reflog", "-1", "--format=%gs", "develop").startswith("watchdog sync")


def test_submit_after_needs_base_checked_out(world):
    head, _landed_sha = _landed(world)
    _sh(world["me"], "checkout", "-q", "-b", "elsewhere")
    state, result = executor._call("submit_after", _after_payload(head), world["conf"])
    assert state == "failed" and "develop" in result["error"]
    assert _sh(world["me"], "rev-parse", "develop") == head


# ── 개인 락 ──────────────────────────────────────────────────────────────────

def test_personal_lock_busy_requeues_later(world, c):
    me = world["me"]
    _commit(me, "a.txt")
    client = FakeClient()
    holder = _hold_personal_lock()
    try:
        got = team_merge_exec.do_submit(PAYLOAD, world["conf"], client)
        got_after = team_merge_exec.do_submit_after(_after_payload("0" * 40), world["conf"])
    finally:
        _release(holder)
    assert got == ("done", {"not_done": team_merge_exec.LOCK_BUSY}) and got_after == got
    assert client.calls == []
    # 콘솔 — 실패로 치지 않고 같은 일을 `not_before` 를 붙여 다시 넣는다.
    uid, eid, _tok = _member(c)
    for kind, payload in (("submit", PAYLOAD), ("submit_after", _after_payload("0" * 40))):
        wid = _leased(c, eid, kind, payload, uid)
        work.report(c, eid, wid, *got)
        old, new = _rows(c, kind)[-2:]
        assert old["id"] == wid and old["state"] == "done"
        assert (new["state"], new["executor_id"], json.loads(new["payload"]), new["priority"]) == \
            ("queued", eid, payload, 1)
        assert new["not_before"] > work._now(work.NOT_DONE_RETRY_SEC - 5)
        assert work.lease(c, eid, free=0) == []
        assert [r["id"] for r in work.lease(c, eid, free=0, now=work._now(work.NOT_DONE_RETRY_SEC + 1))] == \
            [new["id"]]
        work.report(c, eid, new["id"], "done", {"empty": True} if kind == "submit" else {"kept": "0" * 40})
    # 락이 풀리면 같은 일이 돈다.
    assert team_merge_exec.do_submit(PAYLOAD, world["conf"], client) == ("done", {"submitted": 42})


# ── 실행기 배선 ──────────────────────────────────────────────────────────────

def test_executor_runs_submit_kinds(world, monkeypatch):
    conf = dict(world["conf"], console="http://127.0.0.1:9", token="t")
    for kind in ("submit", "submit_after"):
        assert kind in executor.DAEMON_KINDS
        assert executor.check({"id": 1, "kind": kind, "payload": {}}, conf) is None
    seen = []
    monkeypatch.setattr(team_merge_exec, "do_submit",
                        lambda p, cf, cl: seen.append((p, cf, type(cl))) or ("done", {"empty": True}))
    assert executor._call("submit", PAYLOAD, conf) == ("done", {"empty": True})
    assert seen == [(PAYLOAD, conf, executor.Client)]
    # 이 실행기의 체크아웃이 없는 저장소는 콘솔이 넣은 경로를 믿지 않고 실패한다.
    state, result = executor._call("submit_after", dict(_after_payload("0" * 40), repo="nope"), conf)
    assert state == "failed" and "nope" in result["error"]
