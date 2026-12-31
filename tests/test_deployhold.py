"""머지는 먼저, 배포는 main 전체 시험이 초록일 때(`deployhold`, 이슈 #20816).

그물의 축: ① 위험한 파일을 고친 요청도 짧은 점검만 받고 머지되며, 그 변경은 재기 전에는 배포되지 않는다 ② 막나는 그때그때 계산한다 — 바탕은 마지막
초록과 끝까지 지난 깨끗한 배포본 가운데 더 새것이고, 못 재면 막는다 ③ 막힌 머지는 어디서 죽어도 안 잃고, 풀리면 한 번에 배포한다 ④ push 와
머지 뒤 작업은 막지 않는다 ⑤ 전체 시험은 도는 것이 없을 때만, 커밋마다 세 번까지 청한다 ⑥ 설정이 `before` 이거나 다른 저장소면 그대로다 ⑦ 끝이 막혔어도 잰 커밋까지는
나간다.

저장소와 가짜 게이트는 `test_merge_quick.py` 의 것이고, 그 저장소를 관제소로 친다(`mainfix.REPO_KEY`). 유닛은 띄우지 않는다."""
import json
import os
import sqlite3
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import claude_run  # noqa: E402
import codestage  # noqa: E402
import config  # noqa: E402
import deployhold  # noqa: E402
import deploymark  # noqa: E402
import helpers  # noqa: E402
import maincheck  # noqa: E402
import mainfix  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import owner  # noqa: E402
import repohome  # noqa: E402
import timeline  # noqa: E402
import tracker  # noqa: E402
from test_merge_quick import _calls, _commit, _logs, _row, quick, seen  # noqa: E402,F401 — fixture·헬퍼 재사용
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401

QUICK = "--only precheck"
RISKY = {"core.py": "x = 1\n"}
PLAIN = {"n.txt": "1\n"}


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    helpers.take_seat(monkeypatch)


class World:
    """관제소로 친 저장소 하나 — 배포와 전체 시험은 대역이고, 배포가 지나면 배포 표를 진짜 자리에 쓴다."""

    def __init__(self, conn, repo, dst, seen, monkeypatch):         # noqa: F811
        self.conn, self.repo, self.dst, self.notes = conn, repo, dst, seen["notes"]
        self.deployed, self.launched, self.pushed, self.hooked, self.trees, self.rc = [], [], [], [], [], 0
        self.n, self.mp = 0, monkeypatch

    def tip(self):
        return _sh(self.repo, "rev-parse", "develop")

    def request(self, files):
        """기준 브랜치에서 딴 새 브랜치로 요청 하나 → (이슈, 요청)."""
        self.n += 1
        name = f"w{self.n}"
        _sh(self.repo, "branch", name, "develop")
        _commit(self.repo, name, {p: f"{t}# {self.n}\n" for p, t in files.items()}, name)
        return _row(self.conn, name)

    def merge(self, files):
        iid, rid = self.request(files)
        out = self.drain()
        assert out["merged"] == 1, out
        return iid, rid, out

    def drain(self):
        return merge_worker.drain(repo="edge")

    def deploy(self, spec):
        """진짜처럼 받은 체크아웃의 HEAD 를 놓는다 — 잰 커밋까지만 나갈 때는 main 의 체크아웃이 아니다."""
        self.deployed.append(_sh(spec["path"], "rev-parse", "HEAD") if spec["path"] != str(self.repo) else self.tip())
        self.trees.append(spec["path"])
        if self.rc == 0:
            self.mark(self.deployed[-1])
        return self.rc, "배포 완료"

    def mark(self, sha, dirty=False):
        (self.dst / deploymark.FILE).write_text(json.dumps({"sha": sha, "at": "2026-12-30T09:00:00+09:00", "dirty": dirty}))

    def record(self, **state):
        mainfix.update(mainfix.DEFAULT_STATE, lambda s: s.update(state))

    def green(self, sha=None):
        sha = sha or self.tip()
        self.record(green=sha, last={"sha": sha, "verdict": "green"})

    def red(self):
        self.record(last={"sha": self.tip(), "verdict": "red"}, fix={"tests": {"issue": 777}})

    def blamed(self, sure=True, **why):
        """끝 커밋의 빨강 — `{시험: 탓한 커밋}`, 커밋이 아니면 그 까닭(`base`·`range`)."""
        blame = {n: {"commit": c if len(c) == 40 else None, "why": "found" if len(c) == 40 else c, "range": None} for n, c in why.items()}
        self.record(last={"sha": self.tip(), "verdict": "red", "blame": blame, "sure": sure})

    def box(self):
        return json.loads(tracker.setting_get(self.conn, deployhold.KEY, "{}"))

    def tweak(self, **kw):
        tracker.setting_set(self.conn, deployhold.KEY, json.dumps({**self.box(), **kw}))

    def waits(self, iid):
        return _logs(self.conn, iid, deployhold.HEAD)

    def ships(self, iid):
        return _logs(self.conn, iid, "[배포] ")

    def alarms(self):
        return [m for t, m in self.notes if t == "배포 대기"]


@pytest.fixture
def w(conn, quick, seen, monkeypatch, tmp_path):                    # noqa: F811
    dst = tmp_path / "deployed"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    monkeypatch.setattr(mainfix, "REPO_KEY", "edge")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "deploy", {"cmd": ["true"], "cwd": "", "timeout": 60})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "push", {"how": "direct", "window": False, "after_merge": True})
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(deployhold, "_GIT", {})
    got = World(conn, quick, dst, seen, monkeypatch)
    monkeypatch.setattr(deployhold, "_launch", lambda path: got.launched.append(path) or "")
    monkeypatch.setattr(merge_worker, "run_deploy", got.deploy)
    monkeypatch.setattr(merge_worker, "_fix_after_deploy", lambda *a: None)
    monkeypatch.setattr(merge_worker, "_push_after_drain", lambda c, merged, out, *more: got.pushed.append({k: [r["id"] for r in v] for k, v in merged.items()}))
    monkeypatch.setattr(merge_worker, "_hooks_after_drain", lambda c, merged, out: got.hooked.append({k: [r["id"] for r in v] for k, v in merged.items()}))
    got.green()
    got.mark(got.tip())
    return got


# ── 머지와 배포 ───────────────────────────────────────────────────────

def test_risky_merge_gets_the_quick_check_and_is_not_deployed(w):
    iid, rid, out = w.merge(RISKY)
    assert _calls() == [QUICK] and w.deployed == []
    assert any("짧은 점검 초록 — 전체 시험은 머지 뒤에(바꾼 파일 core.py)" in t for t in _logs(w.conn, iid, ""))
    assert w.waits(iid) == ["[배포 대기] edge — main 전체 시험이 초록이거나 진 시험이 다른 머지 탓이면 배포한다 · 바꾼 파일 core.py"] and w.ships(iid) == []
    assert w.launched == [str(w.repo)] and w.box()["rows"] == [rid]
    assert out["deploy"]["edge"] == {"held": [rid], "why": "바꾼 파일 core.py", "asked": f"전체 시험을 띄웠다 · {w.tip()[:12]}"}
    assert w.pushed == [{"edge": [rid]}] and w.hooked == [{"edge": [rid]}]          # 둘은 안 막는다


def test_risky_merge_over_a_red_base_says_so_too(w):
    _commit(w.repo, "develop", {"t/a": "짧은점검=tests/test_a.py::test_a\nred\n"})
    w.green()
    w.mark(w.tip())
    iid, _rid, _ = w.merge(RISKY)
    said = [t for t in _logs(w.conn, iid, "") if "develop 에서도 진다" in t]
    assert said and "전체 시험은 머지 뒤에(바꾼 파일 core.py)" in said[0] and w.deployed == []


def test_risky_merge_does_not_stand_in_the_heavy_line(w, monkeypatch):
    stood, light = [], []
    monkeypatch.setattr(merge_worker, "_line_stand", lambda *a: stood.append(a))
    real = merge_worker.run_gate
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, *a, **kw: light.append(spec["light"]) or real(spec, *a, **kw))
    w.merge(RISKY)
    assert stood == [] and light == [True]


def test_plain_merge_is_deployed_with_a_few_git_calls(w, monkeypatch):
    git, real = [], merge_worker._git
    iid, _rid = w.request(PLAIN)
    monkeypatch.setattr(merge_worker, "_deploy_after_drain", lambda *a: git.append("끝") or [])
    monkeypatch.setattr(deployhold, "why", lambda *a, _why=deployhold.why: (git.append("앞"), _why(*a))[1])
    monkeypatch.setattr(merge_worker, "_git", lambda *a, **kw: git.append(a[1:3]) or real(*a, **kw))
    w.drain()
    assert len(git[git.index("앞") + 1:git.index("끝")]) <= 3
    assert w.box() == {} and w.launched == [] and w.waits(iid) == []


def test_plain_merge_deploys_as_before(w):
    iid, _rid, out = w.merge(PLAIN)
    assert w.deployed == [w.tip()] and out["deploy"]["edge"]["rc"] == 0 and len(w.ships(iid)) == 1 and w.box() == {}


def test_plain_merge_waits_with_the_held_one_and_both_go_at_once(w):
    a, ra, _ = w.merge(RISKY)
    b, rb, _ = w.merge(PLAIN)
    assert w.deployed == [] and w.box()["rows"] == [ra, rb] and len(w.waits(b)) == 1 and len(w.waits(a)) == 1
    w.green()
    out = w.drain()
    assert w.deployed == [w.tip()] and w.box() == {} and "error" not in out and "deploy_error" not in out
    assert len(w.ships(a)) == len(w.ships(b)) == 1
    w.drain()
    assert len(w.deployed) == 1


def test_green_below_the_tip_releases_only_when_the_rest_is_plain(w):
    w.merge(RISKY)
    first = w.tip()
    w.merge(PLAIN)
    w.green(first)
    w.drain()
    assert w.deployed == [w.tip()]
    w.merge(PLAIN)                                                  # 초록 뒤에 온 평범한 머지
    assert len(w.deployed) == 2
    w.merge(RISKY)                                                  # 초록 뒤에 또 온 위험한 머지
    assert len(w.deployed) == 2 and len(w.box()["rows"]) == 1


# ── 잰 데까지는 나간다 ─────────────────────────────────────────────────

def test_what_the_green_covers_goes_out_while_a_newer_risky_merge_waits(w):
    """전체 시험이 도는 사이 위험한 머지가 또 들어와도, 초록이 난 커밋과 그 뒤의 평범한 머지는 나간다."""
    a, ra, _ = w.merge(RISKY)
    b, rb, _ = w.merge(PLAIN)
    green = w.tip()
    c, rc, _ = w.merge(PLAIN)
    upto = w.tip()
    d, rd, _ = w.merge(RISKY)
    e, re_, _ = w.merge(PLAIN)
    assert w.deployed == [] and w.box()["rows"] == [ra, rb, rc, rd, re_]
    w.tweak(since=1, told=["late"])
    w.green(green)
    out = w.drain()
    assert w.deployed == [upto] and "deploy_error" not in out and out["deploy"]["edge"]["at"] == upto
    assert w.box()["rows"] == [rd, re_] and w.box()["since"] > 1 and w.box()["told"] == []
    for iid in (a, b, c):
        assert len(w.ships(iid)) == 1 and upto[:9] in w.ships(iid)[0] and len(w.waits(iid)) == 1
    assert w.ships(d) == w.ships(e) == [] and w.box()["asked"]["sha"] == w.tip()      # 새 끝의 전체 시험도 청했다
    assert w.trees != [str(w.repo)] and not os.path.exists(w.trees[0]) and _sh(w.repo, "worktree", "list").count("\n") == 0
    w.drain()
    assert len(w.deployed) == 1                                             # 거듭 배포하지 않는다
    w.green()
    w.drain()
    assert w.deployed == [upto, w.tip()] and w.box() == {} and len(w.ships(d)) == len(w.ships(e)) == 1


def test_plain_merge_ahead_of_a_risky_one_in_the_same_pass_goes_out(w):
    a, ra = w.request(PLAIN)
    b, rb = w.request({"core.py": "y = 1\n"})
    assert w.drain()["merged"] == 2
    assert len(w.deployed) == 1 and w.deployed[0] != w.tip() and w.box()["rows"] == [rb]
    assert len(w.ships(a)) == 1 and w.waits(a) == [] and w.ships(b) == [] and len(w.waits(b)) == 1


def test_red_on_another_merge_also_covers_up_to_there(w):
    a, _ra, _ = w.merge(RISKY)
    b, _rb, _ = w.merge(PLAIN)
    red = w.tip()
    w.blamed(t1=red)
    c, rc, _ = w.merge({"core.py": "z = 1\n"})
    assert w.deployed == [red] and w.box()["rows"] == [rc] and w.ships(c) == []


def test_nothing_goes_out_when_the_risky_merge_itself_is_red(w):
    w.merge(RISKY)
    bad = w.tip()
    w.blamed(t1=bad)
    w.merge(RISKY)
    assert w.deployed == []


@pytest.mark.parametrize("how", ["dirty", "pending", "없다"])
def test_partial_needs_a_known_live_copy(w, how):
    """떠 있는 것이 무엇인지 모르면 옛 커밋을 놓지 않는다 — 되돌리는 배포일 수 있다."""
    w.merge(RISKY)
    green = w.tip()
    w.merge(RISKY)
    w.green(green)
    if how == "없다":
        os.remove(w.dst / deploymark.FILE)
    elif how == "dirty":
        w.mark(green, dirty=True)
    else:
        (w.dst / deploymark.PENDING).write_text("{}")
    w.drain()
    assert w.deployed == [] and w.box()["rows"]


def test_failed_partial_deploy_is_not_repeated_and_the_rest_waits(w):
    a, _ra, _ = w.merge(RISKY)
    w.green()
    w.rc = 1
    _b, rb = w.request(RISKY)
    w.drain()
    w.drain()
    assert len(w.deployed) == 1 and len(_logs(w.conn, a, "[배포 실패] ")) == 1 and w.box()["rows"] == [rb]
    said = [m for t, m in w.notes if t == "배포 실패"]
    assert len(said) == 1 and "재지 않은 머지까지" in said[0]              # 손으로 치는 배포는 main 끝을 놓는다


def test_hand_deploy_past_the_green_is_never_taken_back(w):
    """사람이 main 끝을 손으로 놓았으면 그것이 바탕이다. 거기 든 행은 같은 것을 한 번 더 놓아 빼고, 새 위험한 머지만 기다린다."""
    a, _ra, _ = w.merge(RISKY)
    green = w.tip()
    b, _rb, _ = w.merge(RISKY)
    w.green(green)
    hand = w.tip()
    w.mark(hand)
    _c, rc, _ = w.merge(RISKY)
    assert w.deployed == [hand] and w.box()["rows"] == [rc] and len(w.ships(a)) == len(w.ships(b)) == 1


def test_hand_deploy_while_waiting_for_the_lock_wins(w, monkeypatch):
    _a, ra, _ = w.merge(RISKY)
    green = w.tip()
    _b, rb, _ = w.merge(RISKY)
    w.green(green)
    real = merge_worker._wait_deploy_lock
    with monkeypatch.context() as m:
        m.setattr(merge_worker, "_wait_deploy_lock", lambda *a: (w.mark(w.tip()), real(*a))[1])      # 손 배포가 막 끝났다
        out = w.drain()
    assert w.deployed == [] and w.box()["rows"] == [ra, rb] and "새것이 배포됐다" in out["deploy"]["edge"]["skipped"]
    assert not merge_worker.deploy_running() and not os.path.exists(os.path.join(w.repo, ".worktrees", deployhold.TREE))
    w.drain()
    assert w.deployed == [w.tip()] and w.box() == {}


def test_rows_already_out_leave_the_box_after_a_crash(w, monkeypatch):
    a, _ra, _ = w.merge(RISKY)
    green = w.tip()
    _b, rb, _ = w.merge(RISKY)
    w.green(green)
    with monkeypatch.context() as m:
        m.setattr(deployhold, "done", lambda *a: 1 / 0)
        assert "ZeroDivisionError" in w.drain()["deploy_error"]
    assert w.deployed == [green] and len(w.box()["rows"]) == 2
    w.drain()
    w.drain()
    assert w.deployed == [green, green] and w.box()["rows"] == [rb] and w.ships(a)


def test_a_commit_without_the_green_in_it_is_not_picked(w):
    """옆 가지가 main 을 품고 main 을 앞당긴 이력 — 첫 부모 줄에 바탕이 빠진 커밋이 선다."""
    w.merge(RISKY)
    green = w.tip()
    _sh(w.repo, "branch", "side", green + "^")
    _commit(w.repo, "side", {"side.txt": "1\n"}, "side")
    side = _sh(w.repo, "rev-parse", "side")
    _commit(w.repo, "side", {"core.py": "s = 1\n"}, "side 2")
    head = _sh(w.repo, "commit-tree", "side^{tree}", "-p", "side", "-p", green, "-m", "거꾸로 합침")
    _sh(w.repo, "update-ref", "refs/heads/develop", head)
    w.green(green)
    sha, _go = deployhold.reach(w.conn, config.merge_repo("edge"), deployhold._merged(w.conn, w.box()["rows"]))
    assert sha == green != side


def test_partial_that_cannot_be_taken_out_waits_and_calls_a_person(w, monkeypatch):
    """꺼내지 못하면 막힌 것과 같다 — 새 행에 대기 줄이 서고, 두 시간이면 알린다."""
    w.merge(RISKY)
    w.green()
    p, _rp = w.request(PLAIN)
    _b, _rb = w.request({"core.py": "b = 1\n"})
    monkeypatch.setattr(deployhold, "take", lambda spec, sha: (None, "디스크가 찼다"))
    out = w.drain()
    assert w.deployed == [] and len(w.box()["rows"]) == 3 and "디스크가 찼다" in out["deploy"]["edge"]["why"] and "디스크가 찼다" in w.waits(p)[0]
    assert w.alarms() == [] and w.box()["asked"]["sha"] == w.tip()
    w.tweak(since=1)
    w.drain()
    w.drain()
    assert len(w.alarms()) == 1 and "디스크가 찼다" in w.alarms()[0]


def test_deploy_from_the_tree_gets_the_personal_place_and_names_the_real_checkout(w, monkeypatch):
    envs = []
    monkeypatch.setattr(config, "personal_src", lambda path=None: f"{path}-개인")
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: envs.append(spec["env"]) or (1, f"고치기: {spec['path']}/bin/units install"))
    iid, _rid, _ = w.merge(RISKY)
    w.green()
    w.merge({"core.py": "q = 1\n"})
    assert envs == [{"WATCHDOG_PERSONAL_SRC": f"{w.repo}-개인"}]
    assert f"고치기: {w.repo}/bin/units install" in _logs(w.conn, iid, "[배포 실패] ")[0]


@pytest.mark.parametrize("rc", [0, 1])
def test_partial_waits_when_the_installed_units_are_newer(w, rc):
    """유닛 틀을 고친 머지가 기다리는 동안 사람이 새 유닛을 먼저 깔았으면, 옛 커밋의 배포는 유닛 대조에서 진다 — 부르지 않는다."""
    _commit(w.repo, "develop", {"bin/units": f"import sys\nsys.exit({rc})\n"})
    w.green()
    w.mark(w.tip())
    w.merge(PLAIN)
    n = len(w.deployed)
    w.merge(RISKY)
    green = w.tip()
    w.merge({"core.py": "u = 1\n", "systemd/a.service.in": "x\n"})
    w.green(green)
    out = w.drain()
    assert len(w.deployed) - n == (1 if rc == 0 else 0) and ("깔린 유닛이" in out["deploy"]["edge"].get("why", "")) is bool(rc)


def test_the_tree_holds_that_commit_and_leaves_no_mark_on_the_repo(w):
    _commit(w.repo, "develop", {"specs/big.txt": "x\n"})
    sha = w.tip()
    _commit(w.repo, "develop", {"n.txt": "뒤\n"})
    spec = config.merge_repo("edge")
    refs = _sh(w.repo, "for-each-ref")
    got, why = deployhold.take(spec, sha)
    assert why == "" and _sh(got["path"], "rev-parse", "HEAD") == sha and got["path"] != spec["path"] and got["deploy"] == spec["deploy"]
    assert not os.path.exists(os.path.join(got["path"], "n.txt")) and not os.path.exists(os.path.join(got["path"], "specs"))
    git = [_sh(got["path"], "rev-parse", "--path-format=absolute", a) for a in ("--git-dir", "--git-common-dir")]
    assert git[0] == git[1], "bin/deploy-console 은 워크트리에서 배포하지 않는다"
    assert _sh(got["path"], "status", "--porcelain") == "" and _sh(w.repo, "for-each-ref") == refs
    open(os.path.join(got["path"], "남은 것"), "w").close()                  # 죽은 배포가 남긴 자리는 다음이 치운다
    got, why = deployhold.take(spec, sha)
    assert why == "" and _sh(got["path"], "status", "--porcelain") == ""
    deployhold.drop(got)
    assert not os.path.exists(got["path"])
    assert deployhold.take(spec, "a" * 40)[0] is None


def test_release_carries_this_pass_too(w):
    a, _ra, _ = w.merge(RISKY)
    w.green()
    b, _rb, _ = w.merge(PLAIN)
    assert len(w.deployed) == 1 and len(w.ships(a)) == len(w.ships(b)) == 1 and w.box() == {}


def test_hand_deploy_to_the_tip_releases(w):
    iid, _rid, _ = w.merge(RISKY)
    w.mark(w.tip())
    w.drain()
    assert len(w.ships(iid)) == 1 and w.box() == {}


# ── 빨강의 탓(결정 20816.5) ───────────────────────────────────────────

def test_red_blamed_on_a_plain_merge_releases(w):
    a, _ra, _ = w.merge(RISKY)
    b, _rb, _ = w.merge(PLAIN)
    w.blamed(t1=w.tip(), t2="base")
    w.drain()
    assert w.deployed == [w.tip()] and len(w.ships(a)) == len(w.ships(b)) == 1 and w.box() == {}
    w.merge(PLAIN)
    assert len(w.deployed) == 2
    w.merge(RISKY)                                                  # 그 빨강 뒤에 온 위험한 머지는 아직 안 쟀다
    assert len(w.deployed) == 2 and len(w.launched) == 3


def test_red_blamed_on_the_risky_merge_holds_and_is_named(w):
    iid, _rid, _ = w.merge(RISKY)
    bad = w.tip()
    w.merge(PLAIN)
    w.blamed(t1=w.tip(), t2=bad)
    w.drain()
    assert w.deployed == []
    got = deployhold.facts(w.conn)
    assert (got["state"], got["by"]) == ("red", f"#{iid}")
    w.merge(PLAIN)                                                  # 고침이 들어오면 새 끝을 다시 잰다
    assert w.deployed == [] and len(w.launched) == 3


@pytest.mark.parametrize("how", ["range", "no-good", "이름 없는 실패가 있다", "표지 없는 옛 기록", "탓이 비었다", "모르는 커밋"])
def test_red_with_anything_unexplained_holds(w, how):
    w.merge(RISKY)
    w.merge(PLAIN)
    plain = w.tip()
    if how in ("range", "no-good"):
        w.blamed(t1=plain, t2=how)
    elif how == "모르는 커밋":
        w.blamed(t1=plain, t2="a" * 40)
    elif how == "탓이 비었다":
        w.blamed()
    else:
        w.blamed(t1=plain, sure=False if how.startswith("이름") else None)
    w.drain()
    assert w.deployed == [] and deployhold.facts(w.conn)["by"] == ""


def test_red_of_a_risky_merge_that_is_already_live_does_not_hold(w):
    w.merge(RISKY)
    bad = w.tip()
    w.mark(bad)                                                     # 사람이 손으로 배포했다
    w.merge({"core.py": "x = 2\n"})
    assert w.box()["rows"]
    assert w.deployed == [bad]                                      # 이미 나간 행만 뺀다
    w.blamed(t1=bad)
    w.drain()
    assert w.deployed == [bad, w.tip()]


def test_git_answers_are_remembered_by_commit_but_not_failures(w, monkeypatch):
    w.merge(RISKY)
    w.blamed(t1=w.tip())
    assert deployhold.facts(w.conn)["state"] == "red"
    real, calls = merge_worker._git, []
    monkeypatch.setattr(merge_worker, "_git", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert deployhold.facts(w.conn)["state"] == "red" and calls == []
    monkeypatch.setattr(deployhold, "_GIT", {})
    monkeypatch.setattr(merge_worker, "full_first_reason", lambda *a: merge_worker.FULL_UNKNOWN)
    assert deployhold.facts(w.conn)["why"] == merge_worker.FULL_UNKNOWN
    assert not [k for k in deployhold._GIT if k[0] == "risk"]


@pytest.mark.parametrize("how", ["dirty", "pending"])
def test_dirty_or_unfinished_deploy_is_not_a_base(w, how):
    w.merge(RISKY)
    w.mark(w.tip(), dirty=how == "dirty")
    if how == "pending":
        (w.dst / deploymark.PENDING).write_text("{}")
    w.drain()
    assert w.deployed == [] and w.box()["rows"]


def test_new_install_without_any_base_is_not_held(w):
    os.remove(mainfix.DEFAULT_STATE)
    os.remove(w.dst / deploymark.FILE)
    w.merge(RISKY)
    assert len(w.deployed) == 1


@pytest.mark.parametrize("how", ["기록이 깨졌다", "모르는 커밋"])
def test_unmeasured_is_held(w, how):
    os.remove(w.dst / deploymark.FILE)
    if how == "모르는 커밋":
        w.record(green="a" * 40)
    else:
        with open(mainfix.DEFAULT_STATE, "w") as f:
            f.write("{")
    _iid, _rid, out = w.merge(PLAIN)
    assert w.deployed == [] and out["deploy"]["edge"]["why"].startswith(merge_worker.FULL_UNKNOWN)


def test_base_missing_here_falls_back_to_the_other(w):
    w.record(green="a" * 40)
    assert deployhold.why(w.conn, "edge", config.merge_repo("edge")) == ""
    w.merge(RISKY)
    assert w.deployed == []


def test_taking_the_quick_check_away_keeps_what_is_held(w, monkeypatch):
    w.merge(RISKY)
    spec = dict(config.MERGE_REPOS["edge"], quick=None)
    monkeypatch.setitem(config.MERGE_REPOS, "edge", spec)
    w.drain()
    assert w.deployed == [] and w.box()["rows"]
    w.green()
    w.drain()
    assert len(w.deployed) == 1 and w.box() == {}


def test_failed_deploy_leaves_the_box(w):
    """배포가 졌어도 했으면 뺀다 — 실패 알림이 이미 갔고, 다음 머지가 다시 배포한다."""
    iid, _rid, _ = w.merge(RISKY)
    w.green()
    w.rc = 1
    w.drain()
    assert w.box() == {} and len(_logs(w.conn, iid, "[배포 실패] ")) == 1


# ── 죽거나 터져도 ─────────────────────────────────────────────────────

def test_death_while_deploying_keeps_every_row(w, monkeypatch):
    a, ra, _ = w.merge(RISKY)
    w.green()
    b, rb = w.request(PLAIN)

    def die(*a, **kw):
        raise RuntimeError("죽었다")
    with monkeypatch.context() as m:
        m.setattr(merge_worker, "_deploy_after_drain", die)
        assert "죽었다" in w.drain()["deploy_error"]
    assert w.box()["rows"] == [ra, rb]
    w.drain()
    assert len(w.deployed) == 1 and len(w.ships(a)) == len(w.ships(b)) == 1


def test_death_between_the_merge_and_the_pass_end_is_picked_up(w, monkeypatch):
    """머지하고 곧 죽은 워커의 것도 다음 패스가 막고, 말하고, 전체 시험을 청한다. 그사이 설정이 바뀌어도 그렇다."""
    iid, rid = w.request(RISKY)
    with monkeypatch.context() as m:
        m.setattr(deployhold, "pass_end", lambda *a: (_ for _ in ()).throw(RuntimeError("죽었다")))
        assert w.drain()["merged"] == 1
    assert deployhold.any_held(w.conn) and w.waits(iid) == []
    tracker.setting_set(w.conn, "gate.full_when", "before")
    w.drain()
    assert w.deployed == [] and w.box()["rows"] == [rid] and w.box()["owed"] == [] and len(w.waits(iid)) == len(w.launched) == 1


def test_a_risky_request_that_did_not_merge_is_forgotten(w, monkeypatch):
    w.request(RISKY)
    monkeypatch.setattr(merge_worker, "run_gate", lambda *a, **k: (False, "게이트 종료코드 1 — 진 것"))
    w.drain()
    assert w.box() == {} and not deployhold.any_held(w.conn)


@pytest.mark.parametrize("how", ["blocked", "못 쟀다"])
def test_an_uncertain_repo_is_not_deployed_even_when_the_hold_is_over(w, monkeypatch, how):
    """끝을 모르는 머지가 있으면 배포가 복사할 체크아웃을 못 믿는다."""
    _iid, rid, _ = w.merge(RISKY)
    w.green()

    def settle(conn, repo=None):
        if how != "blocked":
            raise RuntimeError(how)
        return {"merged": 0, "failed": 0, "blocked": {"edge": "큐 9: 모른다"}}
    with monkeypatch.context() as m:
        m.setattr(merge_worker, "settle_uncertain", settle)
        w.drain()
    assert w.deployed == [] and w.box()["rows"] == [rid]
    w.drain()
    assert len(w.deployed) == 1


def test_the_home_does_not_move_while_a_deploy_is_held(w):
    assert repohome._taken(w.conn, "edge") == ""
    w.merge(RISKY)
    assert "main 전체 시험을 기다린다" in repohome._taken(w.conn, "edge") and repohome._taken(w.conn, "claude") == ""


@pytest.mark.parametrize("where", ["배포본", "워커가 없는 배포 자리", "제자리"])
def test_the_check_wakes_the_deployed_worker(w, monkeypatch, where):
    """`main-check` 는 체크아웃의 코드다 — 제 자리의 워커를 띄우면 막아 둔 코드가 운영에서 머지하고 배포한다."""
    ran = []
    monkeypatch.setattr(merge_queue.subprocess, "run", lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    here = os.path.dirname(os.path.abspath(merge_queue.__file__))
    if where == "배포본":
        (w.dst / "merge_worker.py").write_text("")
    elif where == "제자리":
        monkeypatch.setattr(config, "DEPLOY_DIR", "")
    want = here if where == "제자리" else str(w.dst)
    if where.startswith("워커가"):
        assert merge_queue.spawn_deployed() is False and ran == []
        return
    assert merge_queue.spawn_deployed() is True
    assert ran[0][-2:] == [os.path.join(want, "merge_worker.py"), "--tick"] and f"--working-directory={want}" in ran[0]


def test_broken_judgement_does_not_deploy_and_keeps_the_rows(w, monkeypatch):
    iid, rid = w.request(PLAIN)
    with monkeypatch.context() as m:
        m.setattr(deployhold, "why", lambda *a: 1 / 0)
        out = w.drain()
    assert "ZeroDivisionError" in out["deploy_error"] and out["merged"] == 1 and w.deployed == [] and w.box()["rows"] == [rid]
    assert w.pushed == [{"edge": [rid]}] and w.hooked == [{"edge": [rid]}]
    w.drain()
    assert len(w.deployed) == 1 and len(w.ships(iid)) == 1


def test_broken_ask_keeps_the_hold(w, monkeypatch):
    monkeypatch.setattr(deployhold, "_launch", lambda path: 1 / 0)
    _iid, rid = w.request(RISKY)
    out = w.drain()
    assert "ZeroDivisionError" in out["deploy_error"] and w.deployed == [] and w.box()["rows"] == [rid] and w.pushed


def test_canceled_rows_are_dropped(w):
    a, ra, _ = w.merge(RISKY)
    b, rb, _ = w.merge(PLAIN)
    w.conn.execute("UPDATE merge_request SET state='canceled' WHERE id=?", (ra,))
    w.conn.commit()
    w.drain()
    assert w.box()["rows"] == [rb]
    w.conn.execute("UPDATE merge_request SET state='canceled' WHERE id=?", (rb,))
    w.conn.commit()
    w.drain()
    assert w.box() == {} and w.deployed == [] and w.ships(a) == w.ships(b) == []


def test_turning_the_setting_back_does_not_release_what_is_unmeasured(w):
    w.merge(RISKY)
    tracker.setting_set(w.conn, "gate.full_when", "before")
    w.drain()
    assert w.deployed == [] and w.box()["rows"]


def test_setting_turned_back_between_gate_and_pass_end(w, monkeypatch):
    real = merge_worker.run_gate

    def flip(*a, **kw):
        got = real(*a, **kw)
        tracker.setting_set(w.conn, "gate.full_when", "before")
        return got
    monkeypatch.setattr(merge_worker, "run_gate", flip)
    w.merge(RISKY)
    assert w.deployed == [] and w.box()["rows"]


# ── 하지 않는 자리 ────────────────────────────────────────────────────

def test_before_is_as_it_was(w):
    tracker.setting_set(w.conn, "gate.full_when", "before")
    iid, _rid, _ = w.merge(RISKY)
    assert _calls() == [""] and w.deployed == [w.tip()] and w.waits(iid) == [] and w.launched == [] and w.box() == {}


def test_other_repos_and_worker_pcs_are_as_they_were(w, monkeypatch):
    spec = config.merge_repo("edge")
    assert deployhold.wanted(w.conn, "edge", spec) is True
    assert deployhold.wanted(w.conn, "claude", spec) is False
    assert not deployhold.wanted(w.conn, "edge", {**spec, "quick": None}) and not deployhold.wanted(w.conn, "edge", {**spec, "gate_all": None})
    merged = {"claude": [{"id": 1, "issue_id": 1}]}
    w.tweak(rows=[5], since=1)
    assert deployhold.pass_end(w.conn, merged, {}, "claude")[0] is merged
    monkeypatch.setattr(owner, "worker", lambda: True)
    assert deployhold.wanted(w.conn, "edge", spec) is False
    assert deployhold.pass_end(w.conn, {}, {}, "edge") == ({}, {}) and w.box()["rows"] == [5]


def test_gate_falls_back_to_the_full_test_when_the_setting_is_unreadable(w, monkeypatch):
    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(deployhold, "wanted", locked)
    assert merge_worker._full_after(w.conn, {"repo": "edge"}, config.merge_repo("edge")) is False


# ── 전체 시험을 청하기 ────────────────────────────────────────────────

def _ask(w, after=0):
    return deployhold.ask(w.conn, config.merge_repo("edge"), w.box()["asked"]["at"] + after)


def test_asks_again_only_after_a_while_and_three_times(w):
    w.merge(RISKY)
    assert _ask(w, 10) == "조금 전에 청했다" and len(w.launched) == 1
    for n in (2, 3):
        assert _ask(w, deployhold.ASK_AGAIN_SEC).startswith("전체 시험을 띄웠다") and w.box()["asked"]["n"] == n
    assert "못 쟀다" in _ask(w, deployhold.ASK_AGAIN_SEC) and len(w.launched) == 3
    w.merge(PLAIN)                                                  # 새 끝은 처음부터 센다
    assert len(w.launched) == 4 and w.box()["asked"] == {"sha": w.tip(), "at": w.box()["asked"]["at"], "n": 1}


def test_red_tip_is_not_asked_again(w):
    w.merge(RISKY)
    w.red()
    assert "이미 빨강" in _ask(w, 9999) and len(w.launched) == 1


def test_running_check_is_not_doubled(w):
    lock = merge_worker._try_flock(mainfix.DEFAULT_STATE + ".run")
    _iid, _rid, out = w.merge(RISKY)
    assert out["deploy"]["edge"]["asked"] == "전체 시험이 이미 돈다" and w.launched == []
    lock.close()
    w.drain()
    assert len(w.launched) == 1


def test_run_lock_is_the_one_maincheck_takes(w):
    assert maincheck._lock_paths(str(w.repo), mainfix.DEFAULT_STATE)[0] == deployhold._state_path() + ".run"


def test_failed_launch_is_counted_and_said(w, monkeypatch):
    monkeypatch.setattr(deployhold, "_launch", lambda path: "systemd-run rc=1: 없다")
    _iid, _rid, out = w.merge(RISKY)
    assert out["deploy"]["edge"]["asked"] == "전체 시험을 못 띄웠다 — systemd-run rc=1: 없다" and w.box()["asked"]["n"] == 1


def test_machine_without_systemd_launches_nothing(w, monkeypatch):
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    _iid, _rid, out = w.merge(RISKY)
    assert "systemd" in out["deploy"]["edge"]["asked"] and w.launched == [] and w.box()["asked"] == {} and w.deployed == []


def test_launch_command(monkeypatch):
    ran = []
    monkeypatch.setattr(deployhold.subprocess, "run", lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setenv("WATCHDOG_LINE_JOB", "7")
    monkeypatch.setenv("WATCHDOG_HOME", "/tmp/h")
    assert deployhold._launch("/r") == ""
    argv = ran[0]
    assert argv[0] == "systemd-run" and f"--unit={deployhold.UNIT}" in argv and "--working-directory=/r" in argv
    assert argv[-2:] == ["/r/bin/main-check", "--no-publish"] and "--setenv=WATCHDOG_HOME=/tmp/h" in argv
    assert not any("WATCHDOG_LINE_JOB" in a for a in argv)


def test_unit_limit_covers_the_wait_and_one_measurement():
    need = maincheck.LINE_HAND_WAIT_S + maincheck.MEASURE_SEC + maincheck.BLAME_SEC + maincheck.RECORD_SEC
    assert need < deployhold.UNIT_MAX_SEC and maincheck._pcrun_argv({"all_kind": "k", "all": ["x"]}, "a" * 40)[7].startswith(deployhold.MAIN_CHECK_LABEL)


# ── 사람 부르기 ───────────────────────────────────────────────────────

def test_two_hours_is_told_once(w):
    w.merge(RISKY)
    w.tweak(since=w.box()["since"] - deployhold.LATE_SEC)
    w.drain()
    w.drain()
    assert len(w.alarms()) == 1 and "2시간" in w.alarms()[0] and "bin/deploy-console" in w.alarms()[0]
    w.green()
    w.drain()
    w.merge(RISKY)
    assert w.box()["told"] == []                                    # 다음 막힘은 새로 센다


def test_three_unmeasured_is_told_once(w):
    w.merge(RISKY)
    asked = w.box()["asked"]
    w.tweak(asked={**asked, "n": deployhold.ASK_MAX, "at": asked["at"] - deployhold.ASK_AGAIN_SEC})
    w.drain()
    w.drain()
    assert len(w.alarms()) == 1 and "3번 못 쟀다" in w.alarms()[0] and len(w.launched) == 1


# ── 5분 점검과 화면 ───────────────────────────────────────────────────

def test_tick_wakes_the_worker_while_held(w, monkeypatch):
    woke = []
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda key: woke.append(key) or True)
    monkeypatch.setattr(merge_worker, "_preload", lambda: None)
    merge_worker.main(["--tick"])
    assert woke == []
    w.merge(RISKY)
    merge_worker.main(["--tick"])
    assert woke == ["edge"]
    monkeypatch.setattr(merge_worker.mergehome, "where", lambda repo: "lg")      # noqa: F811
    merge_worker.main(["--tick"])
    assert woke == ["edge"]


def test_facts(w, monkeypatch):
    assert deployhold.facts(w.conn) is None and deployhold.any_held(w.conn) is False
    iid, rid, _ = w.merge(RISKY)
    assert deployhold.any_held(w.conn) is True
    got = deployhold.facts(w.conn)
    assert got == {"rows": [rid], "issues": [iid], "since": w.box()["since"], "why": "바꾼 파일 core.py", "state": "asked", "fix": None}
    lock = merge_worker._try_flock(mainfix.DEFAULT_STATE + ".run")
    assert deployhold.facts(w.conn)["state"] == "running"
    now = int(deployhold.time.time())
    w.conn.execute("INSERT INTO pc_run(repo, kind, caller, label, sha, queued, beat, came, state) VALUES ('edge','k','batch','main-check abc','','',?,?,'queued')", (now, now))
    w.conn.commit()
    assert deployhold.facts(w.conn)["state"] == "asked"             # 락은 쥐었지만 줄에서 기다린다
    lock.close()
    asked = w.box()["asked"]
    w.tweak(asked={**asked, "n": deployhold.ASK_MAX, "at": asked["at"] - deployhold.ASK_AGAIN_SEC})
    assert deployhold.facts(w.conn)["state"] == "stuck"
    w.red()
    assert (deployhold.facts(w.conn)["state"], deployhold.facts(w.conn)["fix"]) == ("red", 777)
    w.green()
    assert deployhold.facts(w.conn) is None


def test_broken_box_reads_as_empty(w):
    for text in ("{", "[]", "null"):
        tracker.setting_set(w.conn, deployhold.KEY, text)
        assert deployhold.any_held(w.conn) is False


# ── 로그 줄을 읽는 쪽 ─────────────────────────────────────────────────

def test_waiting_line_is_not_a_deploy_result(w):
    iid, rid, _ = w.merge(RISKY)
    req, line = tracker.merge_req(w.conn, rid), (tracker.logs(w.conn, iid)[0]["at"], w.waits(iid)[0])
    assert codestage.WAIT_HEAD == deployhold.HEAD and deployhold.HEAD in timeline.CLEANUP_TAGS
    line = (req["updated"], line[1])
    assert codestage._deploy_line_after({iid: [line]}, req, "edge") is None
    rf = {"key": "edge", "label": "관제소", "landed": {}, "deploy": {"logs": {iid: [line]}}}
    post = codestage._deploy(req, rf, "abc", None)
    assert "main 전체 시험 결과를 보고 배포" in post["det"]
    assert "이 패스 끝에 배포" in codestage._deploy(req, {**rf, "deploy": {"logs": {}}}, "abc", None)["det"]
