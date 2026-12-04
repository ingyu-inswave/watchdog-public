"""팀 콘솔 P5 Task 9 — 머지 실행기의 `merge_prepare`·`merge_land`·`merge_after`(이슈 #1161, 하위 설계 4 의 4.3·4.4·5.4·
6.1·7.2·7.3).

진짜 git 으로 잰다 — `tmp_path` 에 bare 저장소(`origin`)와 클론 셋(머지 실행기 체크아웃 `hub`, 제출자 PC `sub`, 남의 PC
`other`)을 만든다(네트워크 0). 잰다:
- 준비: 제출 bundle 을 받아 `refs/watchdog/team/s<n>` 로 들이고, `origin/<base>` 위에 M(`--no-ff`)을 만들어
  `refs/watchdog/team/m<n>` 에 두고, M bundle(`--not src head`)을 올린다. 충돌은 파일 목록, 끝이 `head_sha` 가 아니면
  실패, 빠진 선행 커밋은 `git fetch origin` 한 번 뒤 다시 본다.
- 착지: M 의 첫 부모가 `origin/<base>` 면 비강제 push, 거절(non-ff)이나 base 이동이면 새 끝 위의 M' 과 재게이트.
  push 인자에 강제가 없다(per ruling F15). 로컬 `<base>` 는 움직이지 않는다.
- 죽은 뒤 재기(Y14): 장부에 「시작」만 남은 `merge_land` 는 `measure_land` 의 끝 결과로 보고한다(per ruling F6).
- 팀 락 flock 을 다른 프로세스가 쥐면 「끝나지 않음」이고 콘솔은 기다렸다가 다시 고른다(per ruling F4).
- 머지 뒤 작업: 켜진 `[[on.merge]]` 의 `command` 만 실행기가 돌고 `session`·`plugin` 은 콘솔 몫으로 돌려준다(per ruling F7).

라이브 자리를 건드리지 않는다 — 팀 락 파일·bundle 자리는 이 파일의 autouse 가 `tmp_path` 로 돌리고(conftest 와 겹친다),
git 전역 설정은 빈 임시 파일로 돌려 사용자 훅·설정이 끼지 않게 한다. 콘솔이 필요한 시험은 임시 포트의 `LiveConsole` 이다.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
from test_team_queue import MANIFEST as TQ_MANIFEST, ON_MERGE as TQ_ON_MERGE  # noqa: E402
from test_team_queue import _receive, _world, c  # noqa: E402,F401
from test_team_queue_land import _green, _land_issue, ext  # noqa: E402,F401

API = merge_bundles.API


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(team_merge_exec, "TEAM_LOCK_PATH", str(tmp_path / "locks" / "merge-team.lock"))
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


def _push_from(repo, name, body=None):
    """그 클론에서 커밋 하나를 develop 에 올린다 → 그 sha."""
    _sh(repo, "pull", "-q", "--ff-only", "origin", "develop")
    sha = _commit(repo, name, body)
    _sh(repo, "push", "-q", "origin", "develop")
    return sha


@pytest.fixture
def world(tmp_path):
    """origin(bare, base develop)과 클론 셋 — `hub` 는 머지 실행기의 체크아웃, `sub` 는 제출자, `other` 는 남."""
    origin = tmp_path / "origin.git"
    _sh(tmp_path, "init", "-q", "--bare", "-b", "develop", str(origin))
    seed = tmp_path / "seed"
    _sh(tmp_path, "clone", "-q", str(origin), str(seed))
    _sh(seed, "symbolic-ref", "HEAD", "refs/heads/develop")
    _commit(seed, "base.txt")
    _sh(seed, "push", "-q", "origin", "develop")
    out = {"origin": origin, "tmp": tmp_path, "seed": seed}
    for name in ("hub", "sub", "other"):
        _sh(tmp_path, "clone", "-q", str(origin), str(tmp_path / name))
        out[name] = tmp_path / name
    out["conf"] = {"repos": {"r1": str(out["hub"])}}
    return out


def _submission(world, sid, *files):
    """제출자 PC 가 제출 bundle 을 뜬다(Task 8 의 꼴) → (head, src, bundle 경로)."""
    sub = world["sub"]
    _sh(sub, "fetch", "-q", "origin", "develop")
    _sh(sub, "merge", "-q", "--ff-only", "origin/develop")
    src = _sh(sub, "rev-parse", "origin/develop")
    head = src
    for name, body in files or (("mine.txt", None),):
        head = _commit(sub, name, body)
    path = world["tmp"] / f"s{sid}.bundle"
    _sh(sub, "bundle", "create", str(path), "refs/heads/develop", "--not", src)
    return head, src, path


def _prep(sid, head, src):
    return {"submission": sid, "repo": "r1", "base": "develop", "head_sha": head, "src_origin_sha": src}


def _land(sid, m, head, src, regate=0, reserved=False):
    return {"submission": sid, "repo": "r1", "base": "develop", "m_sha": m, "head_sha": head,
            "src_origin_sha": src, "regate_count": regate, "reserved": reserved}


class FakeClient:
    """콘솔 대역 — 제출 bundle 받기와 M bundle 올리기. 받은 경로·올린 바이트를 남긴다. `open` 은 열린 제출 목록
    (`merge_bundles.OPEN_API` 의 답) — None 이면 목록 꼴이 아닌 답이라 팀 ref 정리가 아무것도 지우지 않는다."""

    def __init__(self, bundles=None, open_ids=None):
        self.bundles = dict(bundles or {})
        self.downloads, self.uploads, self.gets = [], [], []
        self.open = open_ids

    def get(self, path):
        self.gets.append(path)
        return {"open": self.open}

    def download(self, path, file_path):
        self.downloads.append(path)
        shutil.copyfile(self.bundles[path], file_path)

    def upload(self, path, file_path):
        with open(file_path, "rb") as f:
            self.uploads.append((path, f.read()))
        return {"ok": True}


def _bundle_api(sid):
    return f"{API}/{sid}/bundle"


def _cmd(args):
    """git 인자에서 하위 명령(`-c k=v` 따위 전역 옵션을 건너뛴다)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-c", "-C") else 1
    return args[i] if i < len(args) else ""


@pytest.fixture
def gitlog(monkeypatch):
    """`merge_worker._git`(이 모듈의 git 이 모두 지나는 자리)을 감싸 인자를 남긴다. `hooks[하위 명령]` 이 있으면 진짜
    git 앞에 부른다 — 튜플을 돌려주면 진짜 git 대신 그 값을 낸다."""
    real = merge_worker._git
    log = {"calls": [], "hooks": {}}

    def spy(cwd, *args, env_extra=None):
        log["calls"].append(tuple(args))
        hook = log["hooks"].get(_cmd(args))
        if hook is not None:
            got = hook(args)
            if got is not None:
                return got
        return real(cwd, *args, env_extra=env_extra)
    monkeypatch.setattr(merge_worker, "_git", spy)
    return log


def _pushes(gitlog):
    return [a for a in gitlog["calls"] if _cmd(a) == "push"]


def _worktrees(repo):
    return [ln for ln in _sh(repo, "worktree", "list", "--porcelain").splitlines() if ln.startswith("worktree ")]


def _team_refs(repo):
    return sorted(_sh(repo, "for-each-ref", "--format=%(refname)", "refs/watchdog/team/").split())


def _prepared(world, sid=1, *files):
    """제출 하나를 준비까지(대역 클라이언트) → (M, head, src, client)."""
    head, src, path = _submission(world, sid, *files)
    client = FakeClient({_bundle_api(sid): path})
    state, result = team_merge_exec.do_prepare(_prep(sid, head, src), world["conf"], client)
    assert (state, set(result)) == ("done", {"prepared", "m_sha"}), result
    return result["m_sha"], head, src, client


# ── 준비 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def team(monkeypatch, tmp_path):
    """진짜 팀 콘솔(소켓) — 받기·올리기가 Task 7 끝점을 지나는지 잰다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "land-shared-token")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"land: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    with lc:
        yield lc


def test_prepare_makes_m_on_origin_base(world, team):
    """콘솔에서 제출 bundle 을 받아(진짜 `Client.download`) `origin/<base>` 위에 M 을 만들고 M bundle 을 올린다. 제출자는
    그 M bundle 하나로 M 을 들일 수 있다 — 제출 뒤 origin 에 들어온 남의 커밋도 실려 있다."""
    head, src, path = _submission(world, 0, ("a.txt", None), ("b.txt", None))
    theirs = _push_from(world["other"], "theirs.txt")             # 제출 뒤 남이 올렸다
    conn = tracker.connect()
    try:
        hub_uid = people.add(conn, "hub", role="admin")
        hub, hub_tok = people.executor_new(conn, hub_uid, "hub-pc")
        conn.execute("UPDATE executor SET unattended=1 WHERE id=?", (hub,))
        conn.commit()
        mia = people.add(conn, "mia", role="member")
        sub_eid, sub_tok = people.executor_new(conn, mia, "mia-pc")
        repos.add(conn, "r1", github="o/r1", base="develop")
        sid = team_queue.receive(conn, executor_id=sub_eid, user_id=mia, repo="r1", base="develop", head_sha=head,
                                 src_origin_sha=src, commits=2, requests=[], trigger="manual", bundle_name="")
        os.makedirs(merge_bundles.BUNDLE_DIR, exist_ok=True)
        shutil.copyfile(path, merge_bundles.path_for(sid))
        tracker.sub_set(conn, sid, bundle=merge_bundles.path_for(sid).name)
    finally:
        conn.close()
    hub_path = world["hub"]
    before = _sh(hub_path, "rev-parse", "refs/heads/develop")
    conf = dict(world["conf"], console=team.base, token=hub_tok)
    state, result = executor._call("merge_prepare", _prep(sid, head, src), conf)
    assert state == "done" and result["prepared"] is True, result
    m = result["m_sha"]
    assert _sh(hub_path, "rev-parse", f"{m}^1") == theirs, "M 의 첫 부모는 지금의 origin/<base> 다"
    assert _sh(hub_path, "rev-parse", f"{m}^2") == head
    assert _sh(hub_path, "rev-parse", f"refs/watchdog/team/s{sid}") == head
    assert _sh(hub_path, "rev-parse", f"refs/watchdog/team/m{sid}") == m
    assert _sh(hub_path, "rev-parse", "refs/heads/develop") == before, "팀 일은 로컬 <base> 를 움직이지 않는다"
    assert len(_worktrees(hub_path)) == 1, "임시 워크트리를 남기지 않는다"
    # 제출자 실행기가 M bundle 을 받는다(Task 7 끝점, regate 0) — 선행 커밋 src·head 는 그 PC 에 있다.
    mb = merge_bundles.path_for(sid, 0)
    assert mb.is_file()
    _sh(world["sub"], "bundle", "verify", str(mb))
    _sh(world["sub"], "fetch", "-q", str(mb), f"refs/watchdog/team/m{sid}:refs/watchdog/gate/s{sid}")
    assert _sh(world["sub"], "rev-parse", f"refs/watchdog/gate/s{sid}") == m


def test_prepare_conflict_lists_files(world, gitlog):
    head, src, path = _submission(world, 3, ("base.txt", "mine\n"))
    _push_from(world["other"], "base.txt", "theirs\n")
    client = FakeClient({_bundle_api(3): path})
    assert team_merge_exec.do_prepare(_prep(3, head, src), world["conf"], client) == \
        ("done", {"conflict": ["base.txt"]})
    assert client.uploads == []
    rc = subprocess.run(["git", "-C", str(world["hub"]), "rev-parse", "--verify", "--quiet",
                         "refs/watchdog/team/m3"], capture_output=True).returncode
    assert rc != 0, "충돌이면 M ref 를 두지 않는다"
    assert _team_refs(world["hub"]) == [], "충돌로 끝난 제출의 ref 도 지운다(4.3 4걸음)"
    assert len(_worktrees(world["hub"])) == 1
    assert _sh(world["hub"], "status", "--porcelain") == ""


def test_prepare_head_mismatch_fails(world):
    head, src, path = _submission(world, 4)
    client = FakeClient({_bundle_api(4): path})
    state, result = team_merge_exec.do_prepare(_prep(4, src, src), world["conf"], client)
    assert state == "failed" and "head_sha" in result["error"]
    assert client.uploads == []


def test_prepare_missing_prereq_fetches_once(world, gitlog):
    """선행 커밋(`src_origin_sha`)을 머지 실행기가 아직 모르면 `git fetch origin` 한 번 뒤 다시 본다(4.3 의 2)."""
    _push_from(world["sub"], "pushed-by-sub.txt")                 # hub 는 아직 fetch 하지 않았다
    head, src, path = _submission(world, 5)
    client = FakeClient({_bundle_api(5): path})
    state, result = team_merge_exec.do_prepare(_prep(5, head, src), world["conf"], client)
    assert state == "done" and result["prepared"] is True, result
    assert [a for a in gitlog["calls"] if a == ("fetch", "origin")] == [("fetch", "origin")]
    # 그래도 빠지면 실패 — 제출자의 origin/<base> 가 GitHub 에 없는 커밋을 가리킨다.
    gitlog["calls"].clear()
    sub = world["sub"]
    ghost = _commit(sub, "never-pushed.txt")
    _sh(sub, "update-ref", "refs/remotes/origin/develop", ghost)
    head2 = _commit(sub, "on-ghost.txt")
    path2 = world["tmp"] / "s6.bundle"
    _sh(sub, "bundle", "create", str(path2), "refs/heads/develop", "--not", ghost)
    client = FakeClient({_bundle_api(6): path2})
    state, result = team_merge_exec.do_prepare(_prep(6, head2, ghost), world["conf"], client)
    assert state == "failed" and result["error"].startswith("제출자의 origin/develop 가 GitHub 에 없는 커밋을 가리킨다")
    assert [a for a in gitlog["calls"] if a == ("fetch", "origin")] == [("fetch", "origin")]
    assert client.uploads == []


# ── 착지 ────────────────────────────────────────────────────────────────────

def test_land_pushes_when_parent_matches(world, gitlog):
    m, head, src, _c = _prepared(world, 7)
    client = FakeClient()
    assert _team_refs(world["hub"]) == ["refs/watchdog/team/m7", "refs/watchdog/team/s7"]
    assert team_merge_exec.do_land(_land(7, m, head, src), world["conf"], client) == ("done", {"landed": m})
    assert _team_refs(world["hub"]) == [], "착지한 제출의 팀 ref 는 지운다(4.3 4걸음)"
    assert _sh(world["origin"], "rev-parse", "refs/heads/develop") == m
    assert _sh(world["hub"], "rev-parse", "refs/remotes/origin/develop") == m
    assert _pushes(gitlog) == [("push", "origin", "refs/watchdog/team/m7:refs/heads/develop")]
    assert client.uploads == []


def test_land_push_rejected_nonff_becomes_regate(world, gitlog):
    """fetch 와 push 사이에 남이 올렸다 — GitHub(여기선 bare)이 non-ff 로 거절하면 「base 가 움직였다」로 읽고 새 끝 위에
    M' 을 만들어 올린다(재게이트). 남의 커밋은 덮지 않는다."""
    m, head, src, _c = _prepared(world, 8)
    raced = {}

    def race(_args):
        if not raced:
            raced["sha"] = _push_from(world["other"], "raced.txt")
    gitlog["hooks"]["push"] = race
    client = FakeClient()
    state, result = team_merge_exec.do_land(_land(8, m, head, src, regate=1), world["conf"], client)
    assert state == "done" and set(result) == {"regate"}, result
    m2 = result["regate"]
    assert m2 != m
    assert _sh(world["origin"], "rev-parse", "refs/heads/develop") == raced["sha"], "남의 push 를 덮지 않는다"
    assert _sh(world["hub"], "rev-parse", f"{m2}^1") == raced["sha"]
    assert _sh(world["hub"], "rev-parse", f"{m2}^2") == head
    assert _sh(world["hub"], "rev-parse", "refs/watchdog/team/m8") == m2
    [(path, body)] = client.uploads
    assert path == f"{API}/8/m?regate=2" and body.startswith(b"# v2 git bundle\n")
    assert len(_pushes(gitlog)) == 1
    assert len(_worktrees(world["hub"])) == 1
    assert _team_refs(world["hub"]) == ["refs/watchdog/team/m8", "refs/watchdog/team/s8"], "재게이트는 ref 를 남긴다"


def test_team_lock_work_prunes_refs_of_ended_submissions(world):
    """콘솔이 정한 끝(게이트 빨강·취소)은 실행기가 모른다 — 다음 팀 락 일(준비·착지)이 시작할 때 열린 제출 목록
    (`OPEN_API`)에 없는 번호의 팀 ref 를 지운다. 지금 일의 제출과 열린 제출은 남긴다. 목록을 못 받으면 지우지 않는다."""
    _prepared(world, 11, ("f11.txt", None))
    _prepared(world, 12, ("f12.txt", None))
    head, src, path = _submission(world, 13, ("f13.txt", None))
    client = FakeClient({_bundle_api(13): path})               # open=None — 목록 꼴이 아니다
    assert team_merge_exec.do_prepare(_prep(13, head, src), world["conf"], client)[0] == "done"
    assert client.gets == [f"{merge_bundles.OPEN_API}?repo=r1"]
    assert {r.rsplit("/", 1)[1] for r in _team_refs(world["hub"])} == {"s11", "m11", "s12", "m12", "s13", "m13"}
    m13 = _sh(world["hub"], "rev-parse", "refs/watchdog/team/m13")
    client = FakeClient(open_ids=[12])                         # 11 은 끝났다(빨강·취소), 13 은 지금 일
    assert team_merge_exec.do_land(_land(13, m13, head, src), world["conf"], client) == ("done", {"landed": m13})
    assert _team_refs(world["hub"]) == ["refs/watchdog/team/m12", "refs/watchdog/team/s12"]
    assert team_merge_exec.prune_team_refs(str(world["hub"]), FakeClient(open_ids=[]), "r1", 0) == [12]
    assert _team_refs(world["hub"]) == []


def test_land_base_moved_before_push_regates_without_push(world, gitlog):
    m, head, src, _c = _prepared(world, 9)
    moved = _push_from(world["other"], "moved.txt")
    client = FakeClient()
    state, result = team_merge_exec.do_land(_land(9, m, head, src, regate=2, reserved=True), world["conf"], client)
    assert state == "done" and _sh(world["hub"], "rev-parse", f"{result['regate']}^1") == moved
    assert _pushes(gitlog) == [], "첫 부모가 origin/<base> 가 아니면 push 하지 않는다"
    assert [p for p, _b in client.uploads] == [f"{API}/9/m?regate=2"], "재게이트 상한 2 — 예약 중에는 2 를 덮는다"


def test_land_conflict_on_moved_base(world):
    m, head, src, _c = _prepared(world, 10, ("base.txt", "mine\n"))
    _push_from(world["other"], "base.txt", "theirs\n")
    client = FakeClient()
    assert team_merge_exec.do_land(_land(10, m, head, src), world["conf"], client) == \
        ("done", {"conflict": ["base.txt"]})
    assert client.uploads == [] and len(_worktrees(world["hub"])) == 1


def test_land_push_auth_is_failed_push_auth(world, gitlog):
    """push 자격 거절(401·403) — 끝 상태 `failed`, 분류 `push-auth`(관리자 알림은 콘솔 기록 몫, per ruling F7)."""
    m, head, src, _c = _prepared(world, 11)
    gitlog["hooks"]["push"] = lambda _a: (128, "", "remote: Permission to o/r1.git denied to bot.\nfatal: unable to "
                                                   "access 'https://github.com/o/r1.git/': The requested URL returned "
                                                   "error: 403")
    state, result = team_merge_exec.do_land(_land(11, m, head, src), world["conf"], FakeClient())
    assert state == "failed" and result["class"] == "push-auth" and "403" in result["error"]
    assert _sh(world["origin"], "rev-parse", "refs/heads/develop") != m


def test_land_tracking_ref_lock_after_push_still_landed(world, gitlog, capsys):
    """고침 1 — push 가 성공한 뒤 `refs/remotes/origin/<base>` 옮기기가 ref 잠금으로 실패해도(개인 락 일의 fetch 와 겹침,
    7.2) 착지는 이미 GitHub 의 사실이다 — 한 번 다시 치고, 그래도 안 되면 남기기만 하고 `landed` 를 보고한다."""
    m, head, src, _c = _prepared(world, 31)
    tracked = []

    def locked(args):
        if args[1:2] == ("refs/remotes/origin/develop",):
            tracked.append(args)
            return (1, "", "fatal: cannot lock ref 'refs/remotes/origin/develop': Unable to create '.lock': File exists")
        return None
    gitlog["hooks"]["update-ref"] = locked
    assert team_merge_exec.do_land(_land(31, m, head, src), world["conf"], FakeClient()) == ("done", {"landed": m})
    assert _sh(world["origin"], "rev-parse", "refs/heads/develop") == m
    assert len(tracked) == 2, "추적 ref 옮기기는 한 번 다시 친다"
    assert "cannot lock ref" in capsys.readouterr().err


def test_land_push_unmeasured_is_uncertain(world, gitlog, monkeypatch):
    """고침 2 — push 가 모호하게 끝났고(rc 124) 다시 재는 fetch 도 실패하면 올라갔는지 모른다 — `failed` 가 아니라
    `uncertain`(실행기 `_call` 의 `TimeoutExpired` 접기). 다시 재서 M 이 있으면 `landed`, 없으면 `failed`."""
    m, head, src, _c = _prepared(world, 32)
    state = {"pushed": False}

    def push(_args):
        state["pushed"] = True
        return (124, "", "git push origin … 가 60초 안에 안 끝났다(timeout)")

    def fetch(_args):
        return (128, "", "fatal: unable to access origin: Could not resolve host") if state["pushed"] else None
    gitlog["hooks"].update(push=push, fetch=fetch)
    with pytest.raises(subprocess.TimeoutExpired) as e:
        team_merge_exec.do_land(_land(32, m, head, src), world["conf"], FakeClient())
    assert "다시 잴 수도 없다" in str(e.value)
    monkeypatch.setattr(executor, "Client", lambda conf: FakeClient())
    state["pushed"] = False
    got = executor._call("merge_land", _land(32, m, head, src), world["conf"])
    assert got[0] == "uncertain" and "다시 잴 수도 없다" in got[1]["error"]
    # 다시 재는 fetch 가 되면 그 결과대로 — push 가 실제로 올라갔으면 landed(추적 ref 를 뒤로 돌리지 않는다).
    gitlog["hooks"].pop("fetch")

    def push_landed(args):
        """원격은 받았는데 답을 기다리다 시간이 다 됐다."""
        subprocess.run(["git", "-C", str(world["hub"]), *args], check=True, capture_output=True)
        return (124, "", "git push 가 60초 안에 안 끝났다(timeout)")
    gitlog["hooks"]["push"] = push_landed
    assert team_merge_exec.do_land(_land(32, m, head, src), world["conf"], FakeClient()) == ("done", {"landed": m})
    assert _sh(world["hub"], "rev-parse", "refs/remotes/origin/develop") == m


def test_land_never_force_pushes(world, gitlog):
    """착지 push 는 비강제 하나뿐이다(per ruling F15 — `git push` 인자만 본다). 성공·거절 두 갈래 모두."""
    m, head, src, _c = _prepared(world, 12)
    assert team_merge_exec.do_land(_land(12, m, head, src), world["conf"], FakeClient())[1] == {"landed": m}
    m2, head2, src2, _c = _prepared(world, 13, ("x.txt", None))
    gitlog["hooks"]["push"] = lambda _a: _push_from(world["other"], "race.txt") and None
    assert "regate" in team_merge_exec.do_land(_land(13, m2, head2, src2), world["conf"], FakeClient())[1]
    pushes = _pushes(gitlog)
    assert len(pushes) == 2
    for argv in pushes:
        assert not any(a in ("-f", "--force") or a.startswith("--force") for a in argv), argv
        assert not any(a.startswith("+") for a in argv), argv
        assert argv[-1].endswith(":refs/heads/develop")


def test_land_does_not_touch_local_base(world):
    hub = world["hub"]
    _commit(hub, "local-only.txt")                                # 머지 실행기의 로컬 develop 은 제 갈 길이다
    before = (_sh(hub, "rev-parse", "refs/heads/develop"), _sh(hub, "symbolic-ref", "HEAD"))
    m, head, src, _c = _prepared(world, 14)
    assert team_merge_exec.do_land(_land(14, m, head, src), world["conf"], FakeClient())[1] == {"landed": m}
    m2, head2, src2, _c = _prepared(world, 15, ("y.txt", None))
    _push_from(world["other"], "moved2.txt")
    assert "regate" in team_merge_exec.do_land(_land(15, m2, head2, src2), world["conf"], FakeClient())[1]
    assert (_sh(hub, "rev-parse", "refs/heads/develop"), _sh(hub, "symbolic-ref", "HEAD")) == before
    assert _sh(hub, "status", "--porcelain") == ""
    assert not (hub / "mine.txt").exists(), "작업 트리를 건드리지 않는다"


# ── 죽은 뒤 재기(Y14) ──────────────────────────────────────────────────────────

def test_measure_land_after_crash(world):
    """push 뒤 결과를 적기 전에 죽었다 — `head_sha` 가 `origin/<base>` 조상이면 `landed`, 아니면 `failed` 의 결과."""
    m, head, src, _c = _prepared(world, 16)
    _sh(world["hub"], "push", "-q", "origin", f"refs/watchdog/team/m16:refs/heads/develop")     # 죽기 전의 push
    assert team_merge_exec.measure_land(_land(16, m, head, src), world["conf"]) == {"landed": m, "measured": True}
    m2, head2, src2, _c = _prepared(world, 17, ("z.txt", None))                               # push 전에 죽었다
    got = team_merge_exec.measure_land(_land(17, m2, head2, src2), world["conf"])
    assert "landed" not in got and got["error"].startswith(team_merge_exec.CRASHED)
    # 잴 수 없으면(origin 에 못 닿음) 예외 — 실행기는 그대로 `uncertain` 을 보고한다.
    _sh(world["hub"], "remote", "set-url", "origin", str(world["tmp"] / "gone.git"))
    with pytest.raises(team_merge_exec.GitError):
        team_merge_exec.measure_land(_land(17, m2, head2, src2), world["conf"])
    assert executor._measure("merge_land", _land(17, m2, head2, src2), world["conf"]) is None


def test_recover_measures_land(world, monkeypatch):
    """장부에 「시작」만 남은 `merge_land` 는 재기 때 `measure_land` 의 끝 결과로 적는다 — 데몬 시작 정리(`prepare`)와
    다시 받은 일(`run_one` 의 장부 갈래) 둘 다. 다른 종류는 그대로 `uncertain`."""
    m, head, src, _c = _prepared(world, 18)
    _sh(world["hub"], "push", "-q", "origin", f"refs/watchdog/team/m18:refs/heads/develop")
    m2, head2, src2, _c = _prepared(world, 19, ("w.txt", None))
    j = executor.Journal(executor.JOURNAL)
    j.start(101, "merge_land", None, payload=_land(18, m, head, src))
    j.start(102, "merge_land", None, payload=_land(19, m2, head2, src2))
    j.start(103, "launch", 7, payload={"token": "secret", "prompt": "x"})
    j.start(104, "merge_land", None)                               # 페이로드 없는 옛 줄 — 잴 수 없다
    assert j.seen(101)["payload"] == _land(18, m, head, src)
    assert "payload" not in j.seen(103), "페이로드는 잴 종류만 적는다(per ruling F6)"
    d = executor.Daemon(world["conf"], client=object(), journal=executor.Journal(executor.JOURNAL))
    d.prepare()
    got = {w: (d.journal.seen(w)["state"], d.journal.seen(w)["result"]) for w in (101, 102, 103, 104)}
    assert got[101] == ("done", {"landed": m, "measured": True})
    assert got[102][0] == "failed" and got[102][1]["error"].startswith(team_merge_exec.CRASHED)
    assert got[103][0] == "uncertain" and got[104][0] == "uncertain"
    # 다시 받은 일 — 장부에 「시작」만 있으면 실행하지 않고 잰 결과를 보고한다.
    j2 = executor.Journal(executor.JOURNAL)
    j2.start(105, "merge_land", None, payload=_land(18, m, head, src))
    sent = []

    class Rep:
        def report(self, wid, state, result, lease_sec=None):
            sent.append((wid, state, result))
            return {}
    monkeypatch.setattr(executor, "_execute", lambda item, conf, journal=None: pytest.fail("다시 실행하면 안 된다"))
    executor.run_one({"id": 105, "kind": "merge_land", "payload": _land(18, m, head, src)}, world["conf"], j2, Rep())
    assert sent == [(105, "done", {"landed": m, "measured": True})]


def test_run_one_journals_land_payload(world, monkeypatch):
    """`run_one` 이 「시작」 줄에 `merge_land` 페이로드를 적는다 — 처리기 몸통에 들어갈 때 이미 장부에 있다."""
    j = executor.Journal(executor.JOURNAL)
    seen = {}

    def body(item, conf, journal=None):
        seen["payload"] = j.seen(item["id"]).get("payload")
        return "done", {"landed": "a" * 40}

    class Rep:
        def report(self, *a, **kw):
            return {}
    monkeypatch.setattr(executor, "_execute", body)
    p = _land(20, "a" * 40, "b" * 40, "c" * 40)
    executor.run_one({"id": 201, "kind": "merge_land", "payload": p}, world["conf"], j, Rep())
    assert seen["payload"] == p


def test_measured_landing_is_picked_by_merge_after(c, ext):
    """T4b — 확인 불가 뒤 잰 착지(재기 결과)도 그 `merge_land` 일 번호를 `work_id` 로 남겨 `merge_after` 가 고른다."""
    w = _world(c, text=TQ_MANIFEST + TQ_ON_MERGE)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "uncertain", {})                 # 재기 때 장부의 「시작」만
    work.report(c, w["hub"], wid, "done", {"landed": "c" * 40, "measured": True})
    s = tracker.sub_get(c, sid)
    assert (s["state"], s["work_id"], s["uncertain"]) == ("landed", wid, None)
    assert team_queue.next_team_work(c, w["hub"]) == \
        ("merge_after", {"repo": "r1", "base": "develop", "landed": [sid], "tasks": []})


# ── ref 잠금·팀 락 ──────────────────────────────────────────────────────────────

def test_fetch_ref_lock_retry_once(world, gitlog):
    """두 락의 일이 같은 `refs/remotes/origin/*` 을 쓴다 — ref 잠금 충돌로 fetch 가 실패하면 한 번 다시 친다(7.2)."""
    m, head, src, _c = _prepared(world, 21)
    gitlog["calls"].clear()
    fails = {"n": 1}

    def locked(_args):
        if fails["n"]:
            fails["n"] -= 1
            return (1, "", "error: cannot lock ref 'refs/remotes/origin/develop': is at 0000 but expected 1111")
        return None
    gitlog["hooks"]["fetch"] = locked
    assert team_merge_exec.do_land(_land(21, m, head, src), world["conf"], FakeClient()) == ("done", {"landed": m})
    assert [a for a in gitlog["calls"] if _cmd(a) == "fetch"] == [("fetch", "origin", "develop")] * 2
    # 두 번 다 실패하면 실패로 끝낸다(무한히 치지 않는다).
    m2, head2, src2, _c = _prepared(world, 22, ("v.txt", None))
    gitlog["calls"].clear()
    fails["n"] = 2
    state, result = team_merge_exec.do_land(_land(22, m2, head2, src2), world["conf"], FakeClient())
    assert state == "failed" and "cannot lock ref" in result["error"]
    assert len([a for a in gitlog["calls"] if _cmd(a) == "fetch"]) == 2
    assert _pushes(gitlog) == []


def _hold_team_lock():
    """다른 프로세스가 팀 락 flock 을 쥔다. 돌려준 프로세스의 stdin 을 닫으면 놓는다."""
    os.makedirs(os.path.dirname(team_merge_exec.TEAM_LOCK_PATH), exist_ok=True)
    code = ("import fcntl, sys\nf = open(sys.argv[1], 'w')\nfcntl.flock(f.fileno(), fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\nsys.stdin.read()\n")
    p = subprocess.Popen([sys.executable, "-c", code, team_merge_exec.TEAM_LOCK_PATH], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


def test_team_lock_busy_requeues_later(world, gitlog, c, ext):
    """팀 락을 다른 프로세스가 쥐면 셋 다 「끝나지 않음」이고 git 을 건드리지 않는다. 콘솔은 제출 단계를 되돌리고
    `NOT_DONE_RETRY_SEC` 뒤에 같은 일을 다시 고른다(per ruling F4 — 행을 다시 넣지 않는다)."""
    head, src, path = _submission(world, 23)
    client = FakeClient({_bundle_api(23): path})
    p = _hold_team_lock()
    try:
        busy = ("done", {"not_done": team_merge_exec.TEAM_LOCK_BUSY})
        assert team_merge_exec.do_prepare(_prep(23, head, src), world["conf"], client) == busy
        assert team_merge_exec.do_land(_land(23, head, head, src), world["conf"], client) == busy
        assert team_merge_exec.do_after({"repo": "r1", "base": "develop", "landed": [23], "tasks": ["x"]},
                                        world["conf"]) == busy
        assert gitlog["calls"] == [] and client.downloads == []
    finally:
        p.stdin.close()
        p.wait(timeout=10)
        p.stdout.close()
    assert team_merge_exec.do_prepare(_prep(23, head, src), world["conf"], client)[1]["prepared"] is True
    # 콘솔 쪽 — 그 결과를 받은 기록 몫.
    w = _world(c)
    sid = _receive(c, w["a"])
    (first,) = work.lease(c, w["hub"], free=0)
    assert first["kind"] == "merge_prepare"
    work.report(c, w["hub"], first["id"], "done", {"not_done": team_merge_exec.TEAM_LOCK_BUSY})
    assert tracker.sub_get(c, sid)["work_id"] is None
    assert work.lease(c, w["hub"], free=0) == []
    again = work.lease(c, w["hub"], free=0, now=work._now(work.NOT_DONE_RETRY_SEC + 1))
    assert [(r["kind"], r["payload"]["submission"]) for r in again] == [("merge_prepare", sid)]


# ── 머지 뒤 작업 ──────────────────────────────────────────────────────────────

AFTER_MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]

[[on.merge]]
key = "first"
action = "command"
run = ["sh", "-c", "echo first >> hooks.log"]
timeout = 30

[[on.merge]]
key = "review"
action = "session"
prompt = "머지된 것을 훑어라"

[[on.merge]]
key = "broken"
action = "command"
run = ["sh", "-c", "echo nope; exit 3"]
timeout = 40

[[on.merge]]
key = "off"
action = "command"
run = ["sh", "-c", "echo off >> hooks.log"]
"""


def test_after_runs_enabled_command_tasks(world):
    """켜진 작업(페이로드 `tasks`, 콘솔의 머지 뒤 작업 행 순서)만 — `command` 는 머지 실행기 체크아웃에서 돌고,
    `session` 은 콘솔이 띄우도록 돌려준다. 선언은 `origin/<base>` 커밋본에서 읽는다. 선언을 읽은 뒤 임대를 다시 잰다."""
    seed = world["seed"]
    _sh(seed, "pull", "-q", "--ff-only", "origin", "develop")
    os.makedirs(seed / ".watchdog", exist_ok=True)
    (seed / ".watchdog" / "repo.toml").write_text(AFTER_MANIFEST)
    (seed / ".gitignore").write_text("hooks.log\n")
    _sh(seed, "add", ".watchdog/repo.toml", ".gitignore")
    _sh(seed, "commit", "-q", "-m", "manifest")
    _sh(seed, "push", "-q", "origin", "develop")
    leases = []
    payload = {"repo": "r1", "base": "develop", "landed": [1, 2], "tasks": ["first", "review", "broken", "gone"]}
    state, result = team_merge_exec.do_after(payload, world["conf"], report_lease=leases.append)
    assert state == "done"
    assert [(r["key"], r["ok"]) for r in result["ran"]] == [("first", True), ("broken", False)]
    assert "nope" in result["ran"][1]["detail"]
    assert result["launch"] == ["review"]
    assert (world["hub"] / "hooks.log").read_text() == "first\n", "꺼진 작업(off)은 돌지 않는다"
    assert leases == [[30, 40]]
    assert executor.merge_after_lease_sec(leases[0]) == 670
    # 켜진 작업이 없으면 git 도 안 친다.
    assert team_merge_exec.do_after(dict(payload, tasks=[]), world["conf"]) == ("done", {"ran": [], "launch": []})


SYNC_MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]

[[on.merge]]
key = "look"
action = "command"
run = ["sh", "-c", "cat landed.txt"]
"""


def _landed_world(world):
    """origin develop 에 선언과 착지한 내용(`landed.txt`)이 올라가 있고, 머지 실행기 체크아웃(hub)은 그 앞에 머물러
    있다(팀 일은 로컬 develop 을 움직이지 않는다) → 착지한 끝."""
    seed = world["seed"]
    _sh(seed, "pull", "-q", "--ff-only", "origin", "develop")
    os.makedirs(seed / ".watchdog", exist_ok=True)
    (seed / ".watchdog" / "repo.toml").write_text(SYNC_MANIFEST)
    _sh(seed, "add", ".watchdog/repo.toml")
    _sh(seed, "commit", "-q", "-m", "manifest")
    return _push_from(seed, "landed.txt", "착지한 내용\n")


AFTER = {"repo": "r1", "base": "develop", "landed": [1], "tasks": ["look"]}


def test_after_hooks_see_landed_content(world, gitlog):
    """고침 3(결정 T9b) — 훅 전에 체크아웃의 `<base>` 를 착지한 끝으로 fast-forward 한다(`do_submit_after` 와 같은 길,
    `GIT_REFLOG_ACTION="watchdog sync"`). 훅은 착지한 내용을 본다."""
    tip = _landed_world(world)
    hub = world["hub"]
    state, result = team_merge_exec.do_after(AFTER, world["conf"])
    assert state == "done" and "stale" not in result
    [ran] = result["ran"]
    assert ran["ok"] is True and "착지한 내용" in ran["detail"]
    assert _sh(hub, "rev-parse", "refs/heads/develop") == tip
    assert _sh(hub, "reflog", "-1", "--format=%gs", "develop").startswith("watchdog sync")
    merges = [a for a in gitlog["calls"] if _cmd(a) == "merge"]
    assert merges and all("--ff-only" in a for a in merges), "따라잡기는 fast-forward 뿐이다"


@pytest.mark.parametrize("why", ["diverged", "dirty", "other-branch"])
def test_after_stale_checkout_still_runs_hooks(world, why):
    """fast-forward 할 수 없으면(갈라짐·추적 파일 변경·다른 브랜치) 체크아웃을 그대로 두고 훅은 돌리며 `stale: true`."""
    _landed_world(world)
    hub = world["hub"]
    if why == "diverged":
        _commit(hub, "local-only.txt")
    elif why == "dirty":
        (hub / "base.txt").write_text("손대는 중\n")
    else:
        _sh(hub, "checkout", "-q", "-b", "side")
    before = _sh(hub, "rev-parse", "refs/heads/develop")
    state, result = team_merge_exec.do_after(AFTER, world["conf"])
    assert state == "done" and result["stale"] is True
    assert [r["key"] for r in result["ran"]] == ["look"], "훅은 그래도 돈다"
    assert _sh(hub, "rev-parse", "refs/heads/develop") == before


def test_after_personal_lock_busy_is_stale(world):
    """로컬 `<base>` 를 움직이는 것은 개인 락 몫이다 — 개인 큐 일이 쥐고 있으면 움직이지 않고 `stale`."""
    _landed_world(world)
    before = _sh(world["hub"], "rev-parse", "refs/heads/develop")
    held = merge_worker.lock_path("r1")      # 그 저장소 개인 락(이슈 #1538 — 저장소마다)
    os.makedirs(os.path.dirname(held), exist_ok=True)
    code = ("import fcntl, sys\nf = open(sys.argv[1], 'w')\nfcntl.flock(f.fileno(), fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\nsys.stdin.read()\n")
    p = subprocess.Popen([sys.executable, "-c", code, held], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "locked"
        state, result = team_merge_exec.do_after(AFTER, world["conf"])
    finally:
        p.stdin.close()
        p.wait(timeout=10)
        p.stdout.close()
    assert state == "done" and result["stale"] is True
    assert _sh(world["hub"], "rev-parse", "refs/heads/develop") == before


def test_executor_runs_team_lock_kinds(world, monkeypatch):
    """실행기 배선 — 세 종류를 받고(`check` 통과), `merge_after` 는 선언을 읽은 뒤 `started` 를 명령 제한 시간 합 + 600초로
    다시 보고한다(per ruling F7)."""
    for kind in ("merge_prepare", "merge_land", "merge_after"):
        assert kind in executor.DAEMON_KINDS
        assert executor.check({"kind": kind, "payload": {}}, world["conf"]) is None
    reports = []

    class Fake:
        def __init__(self, conf):
            pass

        def report(self, wid, state, result, lease_sec=None):
            reports.append((wid, state, lease_sec))
            return {}
    monkeypatch.setattr(executor, "Client", Fake)
    monkeypatch.setattr(team_merge_exec, "do_after",
                        lambda p, conf, report_lease=None: (report_lease([100, 20]), ("done", {"ran": [], "launch": []}))[1])
    j = executor.Journal(executor.JOURNAL)
    executor.run_one({"id": 301, "kind": "merge_after", "payload": {"repo": "r1", "base": "develop", "landed": [1],
                                                                  "tasks": []}}, world["conf"], j, Fake(None))
    assert reports == [(301, "started", 600), (301, "started", 720), (301, "done", None)]
    assert executor._call("merge_land", {"repo": "nope"}, world["conf"])[0] == "failed"
