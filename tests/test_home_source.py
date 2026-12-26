"""저장소의 집이 작업자일 때 그 집의 워커가 남의 브랜치를 받아 착지하나(이슈 #20676) — 관제소 `hub1`, 집 `w1`, 원천 `w2`.

저장소 셋과 가짜 원격, git, 두 창구의 서버가 진짜다. 한 프로세스가 관제소와 집을 번갈아 맡고(`home.at`), 콘솔의 문은 그 자리에서 불린다."""
import contextlib
import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

import config
import console
import farside
import gather
import merge_worker
import mergehome
import owner
import repos
import tracker
from helpers import LiveConsole, fake_dev_ls
from test_far_merge import q, w2, work  # noqa: F401 — 픽스처
from test_far_merge_ref import _sh
from test_farside import commit, git
from test_gather import HEADS, PC, lab  # noqa: F401 — 픽스처
from test_merge_worker import conn  # noqa: F401 — 픽스처

PUSH = merge_worker.run_push          # conftest 가 push 를 대역으로 바꾼다


class Home:
    def __init__(self, q, lab, monkeypatch):  # noqa: F811
        self.q, self.lab, self.mp, self.asked, self.after = q, lab, monkeypatch, [], []
        self.origin = lab.root / "origin.git"
        git(lab.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        for repo in (lab.hub, lab.far):
            git(repo, "remote", "add", "origin", str(self.origin))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            git(lab.far, "config", k, v)
        monkeypatch.setattr(config, "MERGE_REPOS", {"edge": dict(config.MERGE_REPOS["edge"])})
        config.MERGE_REPOS["edge"].update(home=PC, push={"how": "direct", "after_merge": True})
        lab.home = PC
        q.conn.execute("INSERT OR REPLACE INTO repo(key, base, enabled, created, updated) VALUES ('edge', 'main', 1, '', '')")
        repos.set_home(q.conn, "edge", PC)
        q.conn.commit()
        monkeypatch.setattr(config, "_registry_rows", lambda: [
            ({"key": "edge", "base": "main", "enabled": 1, "home": lab.home}, {"local_path": str(lab.far if owner.pc_name() else lab.hub)})])
        monkeypatch.setattr(config, "cli_request", self.request)
        monkeypatch.setattr(merge_worker, "run_push", PUSH)

    @contextlib.contextmanager
    def at(self, pc):
        spec = config.MERGE_REPOS["edge"]
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(owner, "pc_name", lambda: pc)
            mp.setattr(owner, "worker", lambda: bool(pc))
            mp.setitem(spec, "path", str(self.lab.far if pc else self.lab.hub))
            yield mp

    def request(self, name, path, *, data=None, timeout=15, **_kw):
        """집의 워커가 부른 콘솔의 문."""
        assert owner.pc_name() == PC and path.startswith("api/gather/") and timeout > mergehome.HAND_SEC
        self.asked.append(data)
        with self.at(""):
            code, obj = mergehome.handle_api(path.removeprefix("api/gather/"), urllib.parse.parse_qs(urllib.parse.urlencode(data)), PC)
        for do in self.after:
            do()
        assert code == 200, obj
        return io.BytesIO(json.dumps(obj).encode())

    def drain(self):
        with self.at(PC):
            return self.q.drain()

    def tip(self, repo=None):
        return self.lab.ref(HEADS + "main", repo or self.lab.far)

    def files(self):
        return set(_sh(self.origin, "ls-tree", "--name-only", "main").split())


@pytest.fixture
def home(q, lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(merge_worker, "_resume_waiters", lambda *a, **k: None)
    return Home(q, lab, monkeypatch)


def hubs(lab, name="x", file="three"):  # noqa: F811
    """관제소의 워크트리에 커밋 하나."""
    at = lab.root / f"here-{name.replace('/', '-')}"
    git(lab.hub, "worktree", "add", "-q", "-b", name, str(at))
    return at, commit(at, file, name=file)


# ── 착지 ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("gated", [True, False])
def test_branches_of_all_three_pcs_land_at_the_home_and_are_pushed(home, q, lab, w2, gated):  # noqa: F811
    """이름이 셋 다 같다 — 하나라도 남의 것을 읽으면 파일이 빠진다."""
    mine_at, mine = work(lab, "x", "one")
    theirs = w2.tree("x", "둘째", "two")
    here, ours = hubs(lab)
    hook = lab.far / ".git" / "hooks" / "post-merge"
    hook.write_text(f'#!/bin/sh\necho "$GIT_REFLOG_ACTION" >> {lab.root}/hook\n')
    hook.chmod(0o755)
    want = {"one"}
    for i, (pc, sha, file) in enumerate(((PC, mine, "one"), ("w2", theirs, "two"), ("-", ours, "three"))):
        if gated:
            commit(lab.far, f"앞{i}", name=f"ahead{i}")
        rid = q.ask("x", pc)
        out = home.drain()
        assert out["merged"] == 1 and q.req(rid)["state"] == "merged", (q.req(rid)["detail"], out)
        want.add(file)
        assert home.files() >= want and not home.files() & ({"one", "two", "three"} - want), "원격까지 갔다"
        assert home.tip() == _sh(home.origin, "rev-parse", "main").strip()
        if gated or pc != PC:
            assert _sh(lab.far, "rev-parse", "main^2").strip() == sha
    assert not gated or len(q.gates) == 3
    assert [(a["pc"], a["branch"]) for a in home.asked] == [("w2", "x")] * 2 + [("", "x")] * 2, "제 것은 안 묻고 남의 것은 두 번 받는다"
    said = [x for x in (lab.root / "hook").read_text().split("\n") if x.endswith("x")]
    assert said == ["merge x", "merge w2:x", "merge hub1:x"]
    assert lab.ref(HEADS + "x", lab.far) == mine and lab.ref(HEADS + "x") == ours and mine_at.is_dir() and here.is_dir()
    assert "refs/pc" not in json.dumps([q.logs(), q.notes], ensure_ascii=False)


def test_a_landing_at_the_home_comes_back_to_the_hub(home, q, lab, w2):  # noqa: F811
    """목록의 지문이 바뀌면 다리가 한 번 받는다. 그 한 번에 관제소의 기준 브랜치와 `origin/*` 가 집의 것이 된다."""
    import feeder
    w2.tree("i2", "둘째", "two")
    trees = feeder.Trees.__new__(feeder.Trees)
    trees.pc = PC
    mark = lambda: trees._marks(str(lab.far))[0]  # noqa: E731
    before = mark()
    q.ask("i2", "w2")
    assert home.drain()["merged"] == 1 and mark() != before
    gather.pull("edge", PC)
    assert home.tip(lab.hub) == home.tip() == lab.ref("refs/remotes/origin/main") and (lab.hub / "two").exists()


@pytest.mark.parametrize("pc", [PC, "-"])
def test_the_home_leaves_the_worktrees_to_the_hubs_sweep(home, q, lab, pc):  # noqa: F811
    """둘 다 다 합쳐져 깨끗하다. 집의 것은 집이 스스로 안 치우고, 관제소의 것은 착지가 돌아온 뒤 관제소의 스윕이 치운다."""
    for repo in (lab.far, lab.hub):
        fake_dev_ls(repo)
    at = work(lab, "x", "one")[0] if pc == PC else lab.tree("x")        # 관제소의 행일 때 집의 `x` 는 제 커밋이 없어 지워도 되는 것으로 보인다
    here = hubs(lab)[0]
    q.ask("x", pc)
    assert home.drain()["merged"] == 1 and at.is_dir() and here.is_dir()
    if pc == "-":
        gather.pull("edge", PC)
        merge_worker.sweep_leftover_worktrees(q.conn)
        assert at.is_dir() and not here.exists()


# ── 못 받은 것 ──────────────────────────────────────────────────────────────

def _stays(home, q, lab, rid, before, says):  # noqa: F811
    row = q.req(rid)
    assert row["state"] == "approved" and says in row["detail"] and home.tip() == before, row["detail"]
    assert q.conn.execute("SELECT COUNT(*) FROM work WHERE state IN ('leased','started','uncertain')").fetchone()[0] == 0


def _refused(*_a, **_k):
    raise urllib.error.URLError("끊겼다")


@pytest.mark.parametrize("answer", [
    None, b"", b"<html>", b"[]", b"{}", b'{"ok": true}', b'{"ok": true, "ref": "refs/heads/x", "sha": "SHA"}', b'{"ok": true, "ref": "REF", "sha": "x"}',
    b'{"ok": true, "ref": "REF", "sha": "SHA"}'])
@pytest.mark.parametrize("pc", ["w2", "-"])
def test_an_answer_that_is_missing_or_odd_holds_without_counting(home, q, lab, w2, monkeypatch, pc, answer):  # noqa: F811
    """마지막 것은 꼴은 맞지만 그 커밋이 집에 안 왔다."""
    sha = w2.tree("x", "둘째", "two") if pc == "w2" else hubs(lab)[1]
    rid, before = q.ask("x", pc), home.tip()
    name = "w2" if pc == "w2" else "hub1"
    body = answer and answer.replace(b"SHA", sha.encode()).replace(b"REF", f"refs/pc/{name}/heads/x".encode())
    monkeypatch.setattr(config, "cli_request", _refused if answer is None else lambda *a, **k: io.BytesIO(body))
    for _ in range(merge_worker.HOLD_LIMIT + 2):
        home.drain()
        _stays(home, q, lab, rid, before, "에서 브랜치 x 를 못 받았다")
    assert len(q.notes) == 1 and not q.gates
    assert ("w2" if pc == "w2" else "관제소 PC") in q.notes[0][1]
    monkeypatch.setattr(config, "cli_request", home.request)
    assert home.drain()["merged"] == 1 and q.req(rid)["state"] == "merged"


def test_an_answer_about_another_pcs_branch_is_not_taken(home, lab, w2, monkeypatch):  # noqa: F811
    """이름도 커밋도 집에 있지만 물은 PC 의 것이 아니다."""
    sha = hubs(lab)[1]
    assert mergehome.handle_api("fresh", {"repo": "edge", "pc": "", "branch": "x"}, PC)[1]["sha"] == sha
    body = json.dumps({"ok": True, "ref": "refs/pc/hub1/heads/x", "sha": sha}).encode()
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: io.BytesIO(body))
    with home.at(PC):
        assert mergehome.fresh("edge", "", "x", wait=1) == sha
        with pytest.raises(farside.Failed, match="못 읽었다"):
            mergehome.fresh("edge", "w2", "x", wait=1)


def test_a_source_that_is_away_holds_and_is_named(home, q, lab, w2):  # noqa: F811
    w2.tree("x", "둘째", "two")
    rid, before = q.ask("x", "w2"), home.tip()
    os.unlink(lab.root / "run" / "far" / "w2.sock")
    home.drain()
    _stays(home, q, lab, rid, before, "w2 에 닿지 않아 브랜치 x 를 못 받았다")


@pytest.mark.parametrize("pc", ["w2", "-"])
def test_a_branch_that_is_gone_at_its_source_fails(home, q, lab, w2, pc):  # noqa: F811
    if pc == "w2":
        w2.tree("x", "둘째", "two")
        rid, repo = q.ask("x", pc), lab.root / "far2"
        git(repo, "checkout", "-q", "main")
    else:
        at, _sha = hubs(lab)
        rid, repo = q.ask("x", pc), lab.hub
        git(repo, "worktree", "remove", "--force", str(at))
    git(repo, "branch", "-D", "x")
    before = home.tip()
    home.drain()
    assert q.req(rid)["state"] == "failed" and q.req(rid)["detail"].startswith(merge_worker.BRANCH_ABSENT_HEAD) and home.tip() == before


@pytest.mark.parametrize("pc", ["w2", "-"])
def test_a_commit_at_the_source_during_the_gate_holds(home, q, lab, w2, pc):  # noqa: F811
    at = lab.root / "far2" if pc == "w2" else None
    if at:
        w2.tree("x", "둘째", "two")
    else:
        at = hubs(lab)[0]
    commit(lab.far, "앞", name="ahead")
    rid, before = q.ask("x", pc), home.tip()
    late = []
    q.todo = [lambda: late.append(commit(at, "늦게", name="late"))]
    home.drain()
    _stays(home, q, lab, rid, before, "브랜치가 움직였다")
    assert home.drain()["merged"] == 1 and _sh(lab.far, "rev-parse", "main^2").strip() == late[0]


def test_the_source_cut_before_the_upload_lands_nothing(home, q, lab, w2):  # noqa: F811
    w2.tree("x", "둘째", "two")
    commit(lab.far, "앞", name="ahead")
    rid, before = q.ask("x", "w2"), home.tip()
    q.todo = [lambda: os.unlink(lab.root / "run" / "far" / "w2.sock")]
    home.drain()
    assert len(q.gates) == 1
    _stays(home, q, lab, rid, before, "w2 에 닿지 않아")


def test_an_old_name_that_became_a_folder_does_not_block(home, q, lab, w2):  # noqa: F811
    """`a` 를 집에 받아 둔 뒤 원천이 그것을 지우고 `a/b` 를 만들었다."""
    w2.tree("a", "하나", "one")
    q.ask("a", "w2")
    assert home.drain()["merged"] == 1
    git(lab.root / "far2", "checkout", "-q", "--detach")
    git(lab.root / "far2", "branch", "-D", "a")
    w2.tree("a/b", "둘", "two")
    rid = q.ask("a/b", "w2")
    assert home.drain()["merged"] == 1, q.req(rid)["detail"]


# ── 무슨 이름으로 읽나 ──────────────────────────────────────────────────────

def test_which_ref_a_row_means_depends_on_where_the_worker_runs(home):
    ref, hub, w1, other = merge_worker._ref, {"branch": "b", "pc": ""}, {"branch": "b", "pc": PC}, {"branch": "b", "pc": "w2"}
    assert [ref(r) for r in (hub, w1, other)] == ["b", "refs/pc/w1/heads/b", "refs/pc/w2/heads/b"]
    with home.at(PC) as mp:
        assert [ref(r) for r in (hub, w1, other)] == ["refs/pc/hub1/heads/b", "b", "refs/pc/w2/heads/b"]
        assert ref(w1, True) == "refs/heads/b" and ref({"branch": "b"}) == "refs/pc/hub1/heads/b"
        mp.setattr(owner, "pc_name", lambda: "")           # 작업자인데 제 이름을 못 읽는다 — 무엇도 제 것이 아니다
        assert ref(hub) == "refs/pc/hub1/heads/b" and ref(w1) == "refs/pc/w1/heads/b"


# ── 문 ──────────────────────────────────────────────────────────────────────

def test_the_door_serves_only_the_home(home, lab, w2):  # noqa: F811
    sha = w2.tree("x", "둘째", "two")
    ask = lambda told=PC, **kw: mergehome.handle_api("fresh", {"repo": "edge", "pc": "w2", "branch": "x", **kw}, told)  # noqa: E731
    assert ask() == (200, {"ok": True, "ref": "refs/pc/w2/heads/x", "sha": sha}) and lab.ref("refs/pc/w2/heads/x", lab.far) == sha
    for told, kw in (("w2", {}), ("", {}), (PC, {"pc": PC}), (PC, {"repo": "none"}), (PC, {"branch": "x:y"}), (PC, {"pc": "../w2"})):
        code, got = ask(told, **kw)
        assert code == 200 and got["ok"] is False and got["code"] == "refused", (told, kw, got)
    assert mergehome.handle_api("other", {}, PC)[0] == 404
    lab.home = ""
    assert ask()[1]["code"] == "refused" and "관제소 PC 에서 돈다" in ask()[1]["why"]


def test_a_home_that_cannot_be_reached_is_not_a_missing_branch(home, lab, w2):  # noqa: F811
    w2.tree("x", "둘째", "two")
    os.unlink(lab.root / "run" / "far" / f"{PC}.sock")
    code, got = mergehome.handle_api("fresh", {"repo": "edge", "pc": "w2", "branch": "x"}, PC)
    assert code == 200 and got["code"] == "failed" and f"{PC} 로 못 보냈다" in got["why"]


def test_the_console_carries_the_door(home, lab, w2, monkeypatch):  # noqa: F811
    sha = w2.tree("x", "둘째", "two")
    monkeypatch.setattr(console, "_read_token", lambda: "t")
    with LiveConsole() as c:
        def post(token, pc):
            req = urllib.request.Request(c.base + "/api/gather/fresh", method="POST", data=b"repo=edge&pc=w2&branch=x",
                                         headers={"X-Watchdog-Token": token, config.PC_HEADER: pc})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                return e.code, None
        assert post("t", PC) == (200, {"ok": True, "ref": "refs/pc/w2/heads/x", "sha": sha})
        assert post("t", "")[1]["code"] == "refused" and post("bad", PC)[0] == 403


# ── 한 PC ───────────────────────────────────────────────────────────────────

def test_the_hub_asks_no_console(q, lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: pytest.fail("관제소가 저를 불렀다"))
    work(lab)
    q.ask()
    hubs(lab)
    q.ask("x", "-")
    out = q.drain()
    assert out["merged"] == 2, (out, [r["detail"] for r in q.rows()])
