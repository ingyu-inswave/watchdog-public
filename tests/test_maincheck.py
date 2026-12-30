"""main 전체 시험(`maincheck`, `bin/main-check`, 이슈 #20121).

그물의 축: ① 탓 찾기는 잰 것만 말한다 — 못 잰 커밋을 통과로도 짐으로도 치지 않는다 ② 같은 커밋을 다시 재지 않고, 잰 그 커밋만
발행한다 ③ 「못 쟀다」와 「이름 없는 빨강」이 갈린다 ④ 도중에 죽은 실행이 남긴 것을 다음 실행이 치우고 이어 한다.

저장소는 임시 git 이고 게이트와 발행은 그 안의 가짜 스크립트다. 커밋 하나의 `t/<파일>` 이 시험 하나(첫 줄 `레인=이름`, 둘째 줄 그
커밋에서의 결과)다. 관제소 명령(`issue-new`·`issue-launch`·`issue-log`·`notify`)은 `cli` 픽스처의 가짜가 받는다.
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

import config
import deployhold
import gatefail
import maincheck
import mainfix
import merge_queue
import pcrun
import tracker

GATE = '''import os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("gate " + " ".join(args) + "\\n")


def say(s, file=None):
    print("[claude-test] " + s, file=file, flush=True)


def has(name):
    return os.path.exists(os.path.join("f", name))


tests = {}
for n in sorted(os.listdir("t")) if os.path.isdir("t") else []:
    head, state = open(os.path.join("t", n), encoding="utf-8").read().split("\\n")[:2]
    tests[head] = state
if args[:1] == ["--rerun"]:
    if has("old"):
        sys.exit(2)
    if has("rerunhang"):
        time.sleep(60)
    rc = 0
    for a in args[1:]:
        st = tests.get(a)
        if st in ("odd", "slow", "turn"):
            rc = 2
            say(f"못 잼 · {a!r} · " + {"slow": "시한 300초를 넘겼다", "turn": "시한 안에 차례가 안 와 못 쟀다",
                                       "odd": "파라미터를 못 읽었다"}[st], file=sys.stderr)
        else:
            say(f"다시 · {a} · " + ("없음" if st is None else {"red": "짐", "idle": "안 돎"}.get(st, "통과")))
    sys.exit(rc)
assert args == ["--no-stop"]
if os.environ.get("FAKE_DURING"):
    exec(os.environ["FAKE_DURING"])
ok = not has("pub")
say("pubgate : " + ("실행됨" if ok else "실패") + " · 고객사 0 in 1.00s")
bad = [h.partition("=")[2] for h, s in tests.items() if s != "green"]
if bad:
    say(f"pytest : 실패 · rc=1 · {len(bad)} failed, 9 passed in 1.00s")
    for b in bad:
        say(f"pytest 진 테스트 · FAILED {b} - AssertionErro...")
    if has("many"):
        say("pytest 진 테스트 · … 외 3건")
    if has("sub"):
        say("pytest 진 테스트 · SUBFAILED(i=1) tests/test_s.py::T::test_s")
elif has("late") or has("cut"):
    say("pytest : 실패 · pytest 타임아웃(900초)")
elif has("killed"):
    say("pytest : 실패 · rc=-9 · (출력 없음)")
elif has("oops"):
    say("pytest : 실패 · 레인 예외: OSError(28, 'No space left on device')")
elif has("skip"):
    say("pytest : 건너뜀 · x")
else:
    say("pytest : 실행됨 · 9 passed in 1.00s")
if has("hang"):
    time.sleep(60)
if has("die"):
    os.kill(os.getpid(), 15)
ok = ok and not bad and not any(map(has, ("late", "killed", "oops")))
if has("cut"):
    say("판정 : RED(시한에 끊김)")
    sys.exit(124)
say("판정 : " + ("초록" if ok else "RED"))
sys.exit(0 if ok else 1)
'''
PUBLISH = '''import os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("publish " + " ".join(sys.argv[1:]) + "\\n")
for ln in os.environ.get("FAKE_PUBLISH_SAYS", "").splitlines():
    print(ln)
sys.exit(int(os.environ.get("FAKE_PUBLISH", "0")))
'''
A, B = "pytest=tests/test_a.py::test_a[x - y]", "pytest=tests/test_b.py::test_b"
NAME_A, NAME_B = A.partition("=")[2], B.partition("=")[2]


def _toml(timeout=30, extra='all = {all}\nrerun = {rerun}\n'):
    gate = [sys.executable, "gate.py"]
    return ('schema = 1\n[repo]\nbase = "main"\n[gate]\n'
            f'cmd = {json.dumps(gate)}\nmarks = ["pytest : 실행됨", "pubgate : 실행됨", "판정 : 초록"]\ntimeout = {timeout}\n'
            + extra.format(all=json.dumps([*gate, "--no-stop"]), rerun=json.dumps([*gate, "--rerun"])))


def _sh(repo, *args):
    p = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args], capture_output=True, text=True,
                       timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


class Repo:
    """임시 저장소 — `commit` 하나가 main 커밋 하나다."""

    def __init__(self, path):
        self.path = path
        path.mkdir()
        _sh(path, "init", "-q", "-b", "main")
        _sh(path, "config", "user.email", "t@t")
        _sh(path, "config", "user.name", "t")

    def commit(self, msg="work", /, **files):
        """`files` 의 값이 None 이면 지운다. 이름의 `__` 는 `/` 다."""
        for name, text in files.items():
            p = self.path / name.replace("__", "/")
            if text is None:
                p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
        _sh(self.path, "add", "-A", "--", ".", ":(exclude).worktrees")
        _sh(self.path, "commit", "-q", "--allow-empty", "-m", msg)
        return self.tip()

    def tip(self):
        return _sh(self.path, "rev-parse", "main")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "repo")


# ── 탓 찾기 ───────────────────────────────────────────────────────────

X, Y = ("pytest", "tests/test_x.py::x"), ("plugin-personal", "tests/test_y.py::y")


@pytest.fixture
def line(repo):
    """커밋 21개 — 첫째가 좋은 커밋, 나머지 스물이 후보다."""
    return [repo.commit(f"c{i}") for i in range(21)]


def _asker(line, first_red, odd=lambda name, i: False, absent=()):
    """`first_red` 는 `{시험: 처음 지는 자리}`. 부른 자리와 이름을 `calls` 에 남긴다."""
    calls = []

    def rerun(sha, names):
        i = line.index(sha)
        calls.append((i, tuple(names)))
        got = {n: "짐" if i >= first_red[n] else "없음" if n in absent else "통과" for n in names if not odd(n, i)}
        return got or None
    return rerun, calls


def _blame(repo, line, rerun, names, good=None, seconds=60):
    return maincheck.blame(str(repo.path), good or line[0], line[-1], names, rerun, time.monotonic() + seconds)


@pytest.mark.parametrize("k", range(1, 21))
def test_blame_finds_the_first_red_commit_within_bisection(repo, line, k):
    rerun, calls = _asker(line, {X: k, Y: k})
    assert _blame(repo, line, rerun, [X, Y]) == {n: {"commit": line[k], "why": "found", "range": None} for n in (X, Y)}
    assert len(calls) <= 1 + math.ceil(math.log2(20)) and all(names == (X, Y) for _i, names in calls)


def test_blame_splits_tests_that_broke_in_different_merges(repo, line):
    rerun, calls = _asker(line, {X: 3, Y: 17})
    got = _blame(repo, line, rerun, [X, Y])
    assert got[X]["commit"] == line[3] and got[Y]["commit"] == line[17]
    assert calls[:2] == [(0, (X, Y)), (10, (X, Y))] and len(calls) <= 1 + 1 + 4 + 4
    assert len({i for i, _n in calls}) == len(calls)                 # 같은 커밋을 두 번 묻지 않는다


def test_blame_treats_a_missing_test_as_not_failing(repo, line):
    """그 시험을 더한 머지가 탓이다."""
    rerun, _calls = _asker(line, {X: 6}, absent=(X,))
    assert _blame(repo, line, rerun, [X])[X] == {"commit": line[6], "why": "found", "range": None}


def test_blame_says_base_when_the_good_commit_fails_too(repo, line):
    rerun, calls = _asker(line, {X: 0, Y: 5})
    got = _blame(repo, line, rerun, [X, Y])
    assert got[X] == {"commit": None, "why": "base", "range": None} and got[Y]["commit"] == line[5]
    assert all(names == (Y,) for _i, names in calls[1:])


def test_blame_stops_at_the_deadline_with_the_range_so_far(repo, line, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(maincheck, "_clock", lambda: now[0])
    rerun, calls = _asker(line, {X: 8})

    def slow(sha, names):
        now[0] += 4
        return rerun(sha, names)
    got = maincheck.blame(str(repo.path), line[0], line[-1], [X], slow, 10)
    assert got[X] == {"commit": None, "why": "range", "range": (line[5], line[10])} and len(calls) == 3
    assert maincheck.blame(str(repo.path), line[0], line[-1], [X], slow, 0)[X] == {
        "commit": None, "why": "range", "range": (line[0], line[-1])}
    assert len(calls) == 3


def test_blame_never_reads_an_unmeasured_commit_as_pass_or_fail(repo, line):
    """못 잰 커밋 옆을 재서 좁힌다. 탓이 못 잰 자리와 맞닿으면 하나로 못 박지 않는다."""
    rerun, _calls = _asker(line, {X: 8}, odd=lambda n, i: i in (9, 10, 11))
    assert _blame(repo, line, rerun, [X])[X]["commit"] == line[8]
    rerun, _calls = _asker(line, {X: 10}, odd=lambda n, i: i in (9, 10, 11))
    assert _blame(repo, line, rerun, [X])[X] == {"commit": None, "why": "range", "range": (line[8], line[12])}


def test_blame_does_not_accuse_when_the_good_commit_could_not_be_measured(repo, line):
    """좋은 커밋을 못 쟀으면 거기서도 졌을 수 있다 — 첫 후보가 져도 그 머지 탓이라고 못 한다. 안쪽에서 통과를 보면 탓을 안다."""
    rerun, _calls = _asker(line, {X: 1}, odd=lambda n, i: i == 0)
    assert _blame(repo, line, rerun, [X])[X] == {"commit": None, "why": "range", "range": (line[0], line[1])}
    rerun, _calls = _asker(line, {X: 4}, odd=lambda n, i: i == 0)
    assert _blame(repo, line, rerun, [X])[X]["commit"] == line[4]


def test_blame_keeps_one_unmeasurable_test_from_spoiling_the_others(repo, line):
    rerun, _calls = _asker(line, {X: 7, Y: 7}, odd=lambda n, i: n == Y)
    got = _blame(repo, line, rerun, [X, Y])
    assert got[X]["commit"] == line[7]
    assert got[Y] == {"commit": None, "why": "range", "range": (line[0], line[-1])}


def test_blame_gives_up_without_an_ancestor(repo, line):
    """첫 실행, 사라진 커밋, 이력이 바뀌어 조상이 아닌 커밋, 후보가 없는 범위 — 시험을 한 번도 안 부른다."""
    _sh(repo.path, "checkout", "-q", "--orphan", "other")
    _sh(repo.path, "commit", "-q", "--allow-empty", "-m", "다른 이력")
    other = _sh(repo.path, "rev-parse", "HEAD")
    rerun, calls = _asker(line, {X: 1})
    for good in (None, "", "f" * 40, other, line[-1]):
        got = maincheck.blame(str(repo.path), good, line[-1], [X], rerun, time.monotonic() + 60)
        assert got == {X: {"commit": None, "why": "no-good", "range": None}}
    assert calls == []


def test_blame_walks_first_parents_only(repo):
    """머지한 브랜치 안의 커밋은 후보가 아니다 — 머지 커밋이 탓이다."""
    good = repo.commit("base")
    _sh(repo.path, "checkout", "-q", "-b", "side")
    _sh(repo.path, "commit", "-q", "--allow-empty", "-m", "가지 커밋")
    _sh(repo.path, "checkout", "-q", "main")
    _sh(repo.path, "merge", "-q", "--no-ff", "-m", "[#7] 머지: side", "side")
    merge = repo.tip()
    bad = repo.commit("뒤")
    seen = []

    def rerun(sha, names):
        seen.append(sha)
        return {n: "통과" if sha == good else "짐" for n in names}
    got = maincheck.blame(str(repo.path), good, bad, [X], rerun, time.monotonic() + 60)
    assert got[X]["commit"] == merge and set(seen) == {good, merge}


# ── 한 차례 ───────────────────────────────────────────────────────────

class Cli:
    """관제소 명령 대역 — 부른 것을 남기고 `issue-new` 는 DB 에 이슈를 만든다."""

    def __init__(self):
        self.calls, self.rc = [], {}
        tracker.connect().close()

    def __call__(self, argv):
        name = os.path.basename(argv[0])
        assert os.path.dirname(argv[0]) == os.path.expanduser(config.CLI_BIN)
        self.calls.append((name, *argv[1:]))
        rc = self.rc.get(name, 0)
        out = ""
        if name == "issue-new" and rc == 0:
            c = tracker.connect()
            out = f"#{tracker.create(c, argv[1], body=argv[argv.index('--body') + 1], size='S')} http://x/issues/1\n"
            c.close()
        if name == "issue-launch" and rc == 0:
            c = tracker.connect()
            tracker.add_session(c, int(argv[1]), "t", "", "0bd1447f")
            c.close()
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="" if rc == 0 else f"{name} 거절")

    def named(self, name):
        return [c[1:] for c in self.calls if c[0] == name]


@pytest.fixture
def cli(monkeypatch):
    c = Cli()
    monkeypatch.setattr(mainfix, "_run", c)
    return c


class World:
    def __init__(self, repo, state, log):
        self.repo, self.state, self.log = repo, state, log

    def check(self, **kw):
        return maincheck.run(str(self.repo.path), str(self.state), **kw)

    def saved(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def ran(self):
        """지난번에 물은 뒤 돈 명령 — `gate --no-stop` · `gate --rerun …` · `publish …`."""
        got = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        self.log.write_text("", encoding="utf-8")
        self.within = [int(n) for ln in got for n in re.findall(r" --tests-within (\d+)$", ln)]     # 발행 시험에 준 시한들
        return [re.sub(r" --tests-within \d+$", "", ln) for ln in got]

    def full(self):
        return [ln for ln in self.ran() if not ln.startswith("gate --rerun")]


@pytest.fixture
def world(repo, cli, tmp_path, monkeypatch):
    """초록 main 하나. 가짜 발행은 실행 파일이라 파이썬 껍데기를 쓴다."""
    log = tmp_path / "calls"
    monkeypatch.setenv("FAKE_LOG", str(log))
    repo.commit("[#1] 처음", **{"gate.py": GATE, ".watchdog/repo.toml": _toml(), "t/a": f"{A}\ngreen\n"})
    (repo.path / "bin").mkdir()
    pub = repo.path / "bin" / "publish"
    pub.write_text(f"#!{sys.executable}\n{PUBLISH}", encoding="utf-8")
    pub.chmod(0o755)
    repo.commit("발행 도구")
    return World(repo, tmp_path / "state" / "main-check.json", log)


def _issue(cli):
    (title, *rest), = cli.named("issue-new")
    return title, rest[rest.index("--body") + 1]


def test_green_is_recorded_and_that_commit_is_published(world, cli, monkeypatch):
    """도는 동안 main 이 움직여도 발행하는 것은 잰 커밋이다."""
    sha = world.repo.tip()
    monkeypatch.setenv("FAKE_DURING", "import subprocess\nsubprocess.run(['git', '-C', %r, 'commit', '-q', '--allow-empty', "
                                      "'-m', '그사이 머지'], check=True)" % str(world.repo.path))
    assert world.check() == 0
    assert world.repo.tip() != sha
    assert world.ran() == ["gate --no-stop", f"publish --push --ref {sha}"]
    got = world.saved()
    assert got["green"] == got["published"] == got["last"]["sha"] == sha
    assert got["last"]["verdict"] == "green" and cli.calls == []
    log = world.state.parent / "main-check" / f"{sha[:12]}.log"
    assert "판정 : 초록" in log.read_text(encoding="utf-8")
    assert not (world.repo.path / ".worktrees" / maincheck.TEMP).exists()


PCRUN = '''import os, subprocess, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("pc-run " + " ".join(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_PCRUN_69") == ("here" if "--only-here" in sys.argv else "1") or os.environ.get("FAKE_PCRUN_69") == "all":
    print("PC-RUN 인프라 실패 — PC 자리 없음. 빨강이 아니다. (exit 69)")
    sys.exit(69)
rest = sys.argv[sys.argv.index("--") + 1:]
sys.exit(subprocess.run([sys.executable, *rest]).returncode)
'''


def _pc_world(repo, cli, tmp_path, monkeypatch):
    log = tmp_path / "calls"
    monkeypatch.setenv("FAKE_LOG", str(log))
    remote = ('all_kind = "claude-test"\n'
              '[pcrun.kinds.claude-test]\ncmd = ["bin/claude-test", "--here"]\nmem_mb = 256\n')
    repo.commit("[#1] 처음", **{"gate.py": GATE, ".watchdog/repo.toml": _toml() + remote, "t/a": f"{A}\ngreen\n"})
    (repo.path / "bin").mkdir()
    for name, body in (("publish", PUBLISH), ("pc-run", PCRUN)):
        p = repo.path / "bin" / name
        p.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
        p.chmod(0o755)
    repo.commit("도구")
    return World(repo, tmp_path / "state" / "main-check.json", log)


def test_full_check_goes_through_pc_run_as_batch(repo, cli, tmp_path, monkeypatch):
    w = _pc_world(repo, cli, tmp_path, monkeypatch)
    assert w.check() == 0
    ran = w.ran()
    assert ran[0].startswith("pc-run claude-test --priority batch --deadline 4320 ") and ran[0].endswith("-- gate.py --no-stop")
    assert ran[1] == "gate --no-stop"                                  # 가짜 pc-run 이 그 자리에서 돈 것


def test_pc_run_infra_falls_back_to_one_local_run(repo, cli, tmp_path, monkeypatch):
    w = _pc_world(repo, cli, tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_PCRUN_69", "1")
    assert w.check() == 0
    far, here, gate, *_ = w.ran()
    assert "--only-here" not in far and gate == "gate --no-stop"
    assert here.startswith("pc-run claude-test --priority batch --deadline 30 ") and " --only-here " in here and here.endswith("-- gate.py --no-stop")


def test_cut_on_the_pc_is_unsure_and_not_measured_here(repo, cli, tmp_path, monkeypatch, capsys):
    """PC 에서 시한에 끊긴 판(124)은 못 보낸 것(69)이 아니다 — 타워에서 다시 돌지 않고 다음 차례에 맡긴다."""
    w = _pc_world(repo, cli, tmp_path, monkeypatch)
    repo.commit("머지", f__cut="")
    assert w.check() == 0 and [ln.split()[0] for ln in w.ran()] == ["pc-run", "gate"]
    assert "게이트가 제 시한에 끊겼다(종료코드 124)" in capsys.readouterr().out
    assert "last" not in w.saved() and w.saved()["unsure"] == 1 and cli.calls == []


def test_short_temp_place_is_unsure_not_red(world, cli, monkeypatch, capsys):
    """이슈 #20354 — 임시 자리가 모자라면 전체 시험을 돌지 않고 못 쟀다고 적는다. 자리가 나면 다음 차례가 잰다."""
    short = ["임시 자리가 없다"]
    monkeypatch.setattr(maincheck.tmpsweep, "room_for_full", lambda: short[0])
    assert [world.check() for _ in range(3)] == [0, 0, 2]
    assert world.ran() == [] and cli.calls == [] and "last" not in world.saved()
    assert "못 쟀다(3번째 잇달아) — 임시 자리가 없다" in capsys.readouterr().out
    short[0] = ""
    assert world.check() == 0 and world.saved()["last"]["verdict"] == "green"


@pytest.mark.parametrize("infra", ["", "1"])
def test_temp_place_is_measured_only_when_the_test_runs_here(repo, cli, tmp_path, monkeypatch, infra):
    """PC 로 보낸 갈래는 재지 않고, PC 에 못 보내 여기서 돌 때는 잰다."""
    w = _pc_world(repo, cli, tmp_path, monkeypatch)
    asked = []
    monkeypatch.setattr(maincheck.tmpsweep, "room_for_full", lambda: asked.append(1) or "")
    if infra:
        monkeypatch.setenv("FAKE_PCRUN_69", infra)
    assert w.check() == 0 and w.ran()[0].startswith("pc-run") and len(asked) == bool(infra)


def test_pcrun_argv_follows_the_kind_not_gate_remote():
    gate = {"all": ["bin/claude-test", "--here", "--no-stop"], "all_kind": "claude-test"}
    assert maincheck._pcrun_argv(gate, "0123456789abcdef") == [
        "bin/pc-run", "claude-test", "--priority", "batch", "--deadline", str(maincheck.MAINCHECK_PC_DEADLINE_S),
        "--label", "main-check 01234567", "--", "--here", "--no-stop"]
    assert maincheck._pcrun_argv({"all": gate["all"]}, "0123456789abcdef") is None
    remote_only = {"all": gate["all"], "remote": {"client": "bin/pc-run", "args": ["claude-test"]}}
    assert maincheck._pcrun_argv(remote_only, "0123456789abcdef") is None


def test_same_commit_is_not_measured_again(world, capsys):
    assert world.check() == 0
    world.ran()
    before = world.state.read_text(encoding="utf-8")
    capsys.readouterr()
    assert world.check() == 0
    assert world.ran() == [] and world.state.read_text(encoding="utf-8") == before
    assert "지난번에 잰" in capsys.readouterr().out


def test_stopped_publish_is_retried_alone(world, monkeypatch):
    """초록인데 push 에서 멈췄으면 다음 차례가 시험 없이 발행만 다시 한다."""
    sha = world.repo.tip()
    monkeypatch.setenv("FAKE_PUBLISH", "3")
    assert world.check() == 3
    assert world.saved()["green"] == sha and "published" not in world.saved()
    world.ran()
    monkeypatch.setenv("FAKE_PUBLISH", "0")
    assert world.check() == 0
    assert world.ran() == [f"publish --push --ref {sha}"] and world.saved()["published"] == sha
    assert world.check() == 0 and world.ran() == []


# ── 남은 발행을 먼저(이슈 #20689) ──

class Clock:
    """`maincheck` 의 시계 — 손으로 민다."""

    def __init__(self, monkeypatch):
        self.now = 1000.0
        monkeypatch.setattr(maincheck, "_clock", lambda: self.now)


def _spend(monkeypatch, clock, **sec):
    """명령(`gate`·`publish`)이 저마다 그만큼 걸린다."""
    real = maincheck.merge_worker._run_gate_cmd

    def run(argv, **kw):
        clock.now += sec["publish" if str(argv[0]).endswith("/publish") else "gate"]
        return real(argv, **kw)
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", run)


def test_stopped_publish_goes_first_when_main_moved(world, monkeypatch):
    """발행이 멈춘 뒤 머지가 들어왔다 — 손으로 다시 부르면 새 커밋을 재기 앞에 초록이던 커밋을 발행한다."""
    old = world.repo.tip()
    monkeypatch.setenv("FAKE_PUBLISH", "1")
    monkeypatch.setenv("FAKE_PUBLISH_SAYS", "[publish] 판정 · 빨강 — 아무것도 쓰지 않았다 · 이유: pytest core 타임아웃(2700초)")
    assert world.check() == 3 and world.saved()["last"]["publish"] == "stop"
    new = world.repo.commit("그새 온 머지") or world.repo.tip()
    world.ran()
    monkeypatch.setenv("FAKE_PUBLISH", "0")
    assert world.check() == 0 and world.ran() == [f"publish --push --ref {old}", "gate --no-stop", f"publish --push --ref {new}"]
    assert world.saved()["published"] == new


def test_a_quick_publish_leaves_room_to_measure_the_new_tip(world, monkeypatch):
    """먼저 한 발행이 금세 끝났으면(바뀐 것이 없다 등) 같은 차례에 새 커밋도 잰다."""
    clock, old = Clock(monkeypatch), world.repo.tip()
    _spend(monkeypatch, clock, gate=1, publish=60)
    assert world.check(publish=False) == 0
    world.repo.commit("그새 온 머지")
    world.ran()
    new = world.repo.tip()
    assert world.check() == 0
    assert world.ran() == [f"publish --push --ref {old}", "gate --no-stop", f"publish --push --ref {new}"]


def test_a_publish_that_always_stops_holds_measuring_once(world, monkeypatch):
    old = world.repo.tip()
    monkeypatch.setenv("FAKE_PUBLISH", "3")
    assert world.check() == 3
    world.repo.commit("그새 온 머지")
    world.ran()
    assert world.check() == 3 and world.ran() == [f"publish --push --ref {old}"]
    assert world.check() == 3 and world.ran() == ["gate --no-stop", f"publish --push --ref {world.repo.tip()}"]


def test_a_dead_first_publish_does_not_hold_measuring_again(world, monkeypatch):
    """발행하다 배치의 시한(SIGKILL)에 죽어도 다음 차례는 새 커밋을 잰다."""
    assert world.check(publish=False) == 0
    world.repo.commit("그새 온 머지")
    world.ran()
    real = maincheck.merge_worker._run_gate_cmd
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        world.check()
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", real)
    assert world.check() == 0 and world.ran()[0] == "gate --no-stop"


def test_the_red_commit_leaves_nothing_owed(world, cli, monkeypatch):
    world.repo.commit("깨짐", **{"t/a": f"{A}\nred\n"})
    assert world.check() == 1
    world.repo.commit("고침", **{"t/a": f"{A}\ngreen\n"})
    world.ran()
    assert world.check() == 0 and world.full() == ["gate --no-stop", f"publish --push --ref {world.repo.tip()}"]


def test_pushed_without_its_state_file_is_published_but_calls_a_person(world, monkeypatch):
    """발행 도구의 4 — 원격에는 올랐다. 다시 발행하지 않고 0 아닌 값으로 알린다."""
    monkeypatch.setenv("FAKE_PUBLISH", "4")
    assert world.check() == 3 and world.saved()["published"] == world.repo.tip()
    world.ran()
    assert world.check() == 0 and world.ran() == []


def test_no_publish_leaves_it_for_the_next_turn(world):
    assert world.check(publish=False) == 0 and world.ran() == ["gate --no-stop"]
    assert world.check() == 0 and world.ran() == [f"publish --push --ref {world.repo.tip()}"]


def test_red_blames_the_merge_and_opens_one_issue(world, cli, monkeypatch, capsys):
    assert world.check() == 0
    good = world.repo.tip()
    world.repo.commit("[#31] 머지: 앞")
    conn = tracker.connect()
    tracker.create(conn, "이미 있는 이슈", size="S")
    conn.close()
    bad = world.repo.commit("[#32] 머지: 깬 것 — 관제소 머지 큐(초록)", t__a=f"{A}\nred\n", t__b=f"{B}\nonce\n")
    tip = world.repo.commit("[#33] 머지: 뒤")
    world.ran()
    capsys.readouterr()
    assert world.check() == 1
    assert world.full() == ["gate --no-stop"]                       # 발행은 없다
    got = world.saved()
    assert got["last"]["sha"] == tip and got["last"]["verdict"] == "red" and got["green"] == good
    assert got["last"]["blame"] == {A: {"commit": bad, "why": "found", "range": None}} and got["last"]["sure"] is True
    title, body = _issue(cli)
    assert title == f"main 전체 시험 빨강 — {NAME_A}"                # 혼자 돌려 통과한 B 는 빠진다
    assert bad[:12] in body and "#32" in body and NAME_B not in body and "gate.py --rerun" in body
    assert f"{tip[:12]}.log" in body and mainfix.revert_note() in body
    n = got["fix"]["tests"]["issue"]
    assert cli.named("issue-launch") == [(str(n),)] and got["fix"]["tests"]["tests"] == [NAME_A]
    (who, text), = cli.named("issue-log")
    assert who == "32" and f"#{n}" in text
    log = (world.state.parent / "main-check" / f"{tip[:12]}.log").read_text(encoding="utf-8")
    assert f"흔들림 · {B}" in log and "다시" not in title
    assert f"#{n}" in capsys.readouterr().out.strip().splitlines()[-1]
    assert world.check() == 0 and len(cli.named("issue-new")) == 1   # 같은 커밋은 다시 안 잰다


def test_red_is_written_before_the_job_limit(world, cli, monkeypatch):
    """작업 시한은 SIGKILL 이다 — 탓을 찾을 시간이 안 남았으면 찾지 않고 범위로 적는다."""
    assert world.check() == 0
    good = world.repo.tip()
    world.repo.commit("[#31] 머지: 앞")
    tip = world.repo.commit("[#32] 머지: 깬 것", t__a=f"{A}\nred\n")
    monkeypatch.setattr(maincheck.Turn, "left", lambda self: maincheck.RECORD_SEC)
    assert world.check() == 1
    last = world.saved()["last"]
    assert last["verdict"] == "red" and last["blame"] == {A: {"commit": None, "why": "range", "range": [good, tip]}}


def test_red_where_the_good_commit_fails_too(world, cli):
    """마지막 초록에서도 지는 시험(개인 플러그인, 날짜)은 어느 머지 탓도 아니다."""
    assert world.check() == 0
    good = world.repo.tip()
    world.repo.commit("[#40] 머지", t__a=f"{A}\nred\n")
    red = world.repo.tip()
    state = world.saved()
    state["green"] = red
    world.state.write_text(json.dumps(state), encoding="utf-8")
    world.repo.commit("[#41] 머지")
    assert good != red and world.check() == 1
    assert world.saved()["last"]["blame"][A]["why"] == "base"
    _title, body = _issue(cli)
    assert "머지 탓이 아니다" in body and cli.named("issue-log") == []


def test_red_todo_says_how_often_the_test_came_up(world, cli):
    """앞 수리 이슈에 한 번 오른 시험이 다시 지면 이번이 둘째라고 적는다."""
    world.state.parent.mkdir(parents=True)
    world.state.write_text(json.dumps({"seen": {"tests": {NAME_A: [1, mainfix._now()]}}}), encoding="utf-8")
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    _title, body = _issue(cli)
    assert "최근 7일 안에 수리 이슈 2번째" in body.split("## 다시 도는 명령")[0]


@pytest.mark.parametrize("age", [None, mainfix.SEEN_SEC + 60])
def test_red_todo_first_time_says_nothing_about_count(world, cli, age):
    """센 적이 없거나 7일이 지났으면 횟수를 적지 않는다."""
    if age:
        world.state.parent.mkdir(parents=True)
        world.state.write_text(json.dumps({"seen": {"tests": {NAME_A: [1, mainfix._now() - age]}}}), encoding="utf-8")
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    _title, body = _issue(cli)
    assert "번째" not in body.split("## 다시 도는 명령")[0]


def test_ending_asks_about_the_short_check(world, cli):
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    _title, body = _issue(cli)
    todo = body.split("## 할 일")[1]
    assert "짧은 점검" in todo and "PRECHECK" in todo and "브라우저" in todo


def _held(monkeypatch, world, held=True, wake=None):
    """배포를 멈춰 둔 것이 있나(`deployhold.any_held`)를 정하고, 깨운 워커는 게이트·발행과 같은 호출 기록에 적는다."""
    def spawn():
        with open(world.log, "a", encoding="utf-8") as f:
            f.write("wake\n")
        return True
    monkeypatch.setattr(deployhold, "any_held", lambda conn: held)
    monkeypatch.setattr(merge_queue, "spawn_deployed", wake or spawn)


@pytest.mark.parametrize("held", [True, False])
def test_green_wakes_the_worker_before_publishing_only_while_a_deploy_is_held(world, monkeypatch, held):
    """발행은 40분이 걸릴 수 있다 — 멈춰 둔 배포는 판정을 적자마자 깨운다(이슈 #20816)."""
    _held(monkeypatch, world, held)
    assert world.check() == 0
    woke = ["wake"] if held else []
    assert world.ran() == ["gate --no-stop", *woke, f"publish --push --ref {world.repo.tip()}"]


@pytest.mark.parametrize("held", [True, False])
def test_red_says_whether_the_console_deploy_is_stopped(world, cli, monkeypatch, held):
    _held(monkeypatch, world, held)
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    assert world.full() == ["gate --no-stop", *(["wake"] if held else [])]
    _title, body = _issue(cli)
    head, todo = body.split("## 진 시험")[0], body.split("## 할 일")[1]
    assert ("이 빨강은 관제소 배포를 막지 않는다" in head) is not held
    assert ("머지는 계속되지만 관제소 배포가 멈춰 있다" in head) is held
    assert ("bin/deploy-console" in head) is held and ("bin/deploy-console" in todo) is held
    assert ("다음 3시간 차례" in todo) is not held


def test_a_lane_that_did_not_run_leaves_the_red_unsure(world, cli, monkeypatch):
    """건너뛴 레인의 시험은 아무도 안 쟀다 — 초록이 못 되는 판이면 멈춰 둔 배포를 풀 빨강도 못 된다."""
    monkeypatch.setattr(maincheck.gatefail, "ran_all", lambda text, marks: False)
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1 and world.saved()["last"]["sure"] is False


def test_the_check_never_lays_its_own_schema_on_the_live_db(world, cli, monkeypatch):
    """배포 전의 코드로 도는 것이라, 표를 까는 `tracker.connect` 를 부르지 않는다."""
    tracker.connect().close()
    monkeypatch.setattr(tracker, "_PREPARED", {})
    monkeypatch.setattr(tracker, "_prepare", lambda conn: pytest.fail("스키마를 깔았다"))
    assert maincheck._deploy_held() is False
    assert maincheck._in_db("못 읽었다", lambda conn: conn.execute("UPDATE setting SET value=value").rowcount) is not None
    maincheck.lineseat._beat(1)


def test_a_probe_of_the_run_lock_does_not_end_the_turn(world, monkeypatch):
    """도는지 재 보는 쪽이 락을 잠깐 쥔 것은 도는 것이 아니다."""
    real, seen = maincheck.merge_worker._try_flock, []

    def once(path, *a):
        seen.append(path)
        return None if len(seen) == 1 else real(path, *a)
    monkeypatch.setattr(maincheck.merge_worker, "_try_flock", once)
    assert world.check() == 0 and world.saved()["last"]["verdict"] == "green"


def test_red_of_another_merge_does_not_claim_the_deploy_is_stopped(world, cli, monkeypatch):
    """멈춰 둔 배포가 있어도, 이 빨강이 배포를 막지 않으면 그 말을 적지 않는다(결정 20816.5)."""
    _held(monkeypatch, world)
    asked = []
    monkeypatch.setattr(deployhold, "red_by", lambda spec, last: asked.append(last) and None)
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    _title, body = _issue(cli)
    assert "이 빨강은 관제소 배포를 막지 않는다" in body and "bin/deploy-console" not in body
    assert asked[0]["verdict"] == "red" and set(asked[0]["blame"]) == {A} and asked[0]["sure"] is True


@pytest.mark.parametrize("broken", ["any_held", "spawn_deployed"])
def test_a_failed_wake_changes_neither_the_verdict_nor_the_exit_code(world, monkeypatch, capsys, broken):
    def boom(*_a, **_k):
        raise RuntimeError("못 깨운다")
    _held(monkeypatch, world, wake=boom)
    if broken == "any_held":
        monkeypatch.setattr(deployhold, "any_held", boom)
    assert world.check() == 0 and world.saved()["last"]["verdict"] == "green"
    assert world.ran()[-1].startswith("publish ") and "못 깨운다" in capsys.readouterr().out


def test_first_run_red_does_not_blame(world, cli):
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    assert world.saved()["last"]["blame"][A] == {"commit": None, "why": "no-good", "range": None}
    _title, body = _issue(cli)
    assert "마지막 초록" in body and cli.named("issue-log") == []


def test_last_green_outside_history_is_said_and_does_not_crash(world, cli):
    assert world.check() == 0
    _sh(world.repo.path, "commit", "-q", "--amend", "-m", "이력을 바꿨다")
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    assert world.saved()["last"]["blame"][A]["why"] == "no-good" and "조상이 아니다" in _issue(cli)[1]


def test_old_commits_without_rerun_narrow_to_a_range(world, cli):
    """`--rerun` 을 모르는 옛 커밋은 못 잰 커밋이다."""
    world.repo.commit("옛 게이트", f__old="")
    assert world.check() == 0
    good = world.repo.tip()
    world.repo.commit("[#50] 머지", t__a=f"{A}\nred\n")
    new = world.repo.commit("[#51] 새 게이트", f__old=None)
    world.repo.commit("[#52] 머지")
    assert world.check() == 1
    assert world.saved()["last"]["blame"][A] == {"commit": None, "why": "range", "range": [good, new]}
    _title, body = _issue(cli)
    assert good[:12] in body and new[:12] in body and "#50" in body and "#51" in body and "#52" not in body
    assert cli.named("issue-log") == []


def test_one_unmeasurable_test_does_not_spoil_the_others(world, cli):
    """`--rerun` 이 하나를 못 재 2 로 끝나도 줄이 나온 것은 쓴다."""
    assert world.check() == 0
    good = world.repo.tip()
    bad = world.repo.commit("[#60] 머지", t__a=f"{A}\nred\n", t__b=f"{B}\nodd\n")
    assert world.check() == 1
    got = world.saved()["last"]["blame"]
    assert got[A]["commit"] == bad and got[B] == {"commit": None, "why": "range", "range": [good, bad]}
    assert _issue(cli)[0].endswith("외 1건")


@pytest.mark.parametrize("files,word", [
    ({"f__pub": ""}, "pubgate"),                                    # 발행 게이트
    ({"f__skip": ""}, "pytest : 실행됨"),                           # 레인이 안 돌았다(종료코드는 0)
    ({"f__sub": "", "t__a": f"{A}\nonce\n"}, "pytest"),             # 하위 시험의 실패는 이름으로 못 읽는다
])
def test_red_without_names_is_still_red(world, cli, files, word):
    """되풀이되는 빨강을 「못 쟀다」로 두면 끝없이 조용하다 — 탓 없이 그사이 머지를 적어 수리 이슈를 만든다."""
    assert world.check() == 0
    world.repo.commit("[#70] 머지: 가", **files)
    world.repo.commit("[#71] 머지: 나")
    assert world.check() == 1
    title, body = _issue(cli)
    assert word in title + body and "#70" in body and "#71" in body and "gate.py --no-stop" in body
    assert len(cli.named("issue-launch")) == 1 and cli.named("issue-log") == []


@pytest.mark.parametrize("files", [
    {f"t__n{i}": f"pytest=tests/test_n.py::test_{i}\nonce\n" for i in range(maincheck.SHAKY_MAX + 1)},   # 다시 돌리면 다 통과하지만 너무 많다
    {"t__a": f"{A}\nonce\n", "f__many": ""},                        # 잘린 목록 — 읽은 것이 다 통과면 나머지도 흔들림이다
    {"f__late": ""},                                                # 레인이 시한을 넘겨 진 이름이 없다
    {"f__cut": ""},                                                 # 게이트가 시한에만 끊겼다고 124 로 알렸다
    {"f__die": ""},                                                 # 게이트가 판정 전에 죽었다
    {"f__killed": ""},                                              # 레인이 신호로 죽었다
    {"f__oops": ""},                                                # 게이트 자신의 예외(디스크가 찼다)
    {"t__a": f"{A}\nslow\n"},                                       # 다시 재다 게이트의 레인 시한을 넘겼다
    {"t__a": f"{A}\nslow\n", "t__b": f"{B}\nonce\n"},
    {"t__a": f"{A}\nturn\n"},                                       # 다시 잴 차례가 안 왔다
    {"t__a": f"{A}\nturn\n", "t__b": f"{B}\nonce\n"},
    {"t__a": f"{A}\nturn\n", "t__b": f"{B}\nslow\n"},
    {"f__hang": "", ".watchdog/repo.toml": _toml(timeout=1)},       # 게이트 시한
])
def test_unsure_keeps_the_record_and_the_third_in_a_row_speaks_up(world, cli, files):
    assert world.check() == 0
    before = world.saved()
    world.repo.commit("머지", **files)
    world.ran()
    for want in (0, 0, 2, 2):
        assert world.check() == want and world.full() == ["gate --no-stop"]
        got = world.saved()
        assert {k: got[k] for k in ("last", "green", "published")} == {k: before[k] for k in ("last", "green", "published")}
    assert cli.calls == []
    world.repo.commit("고침", **{k: None for k in files if k.startswith(("f__", "t__b", "t__n"))}, t__a=f"{A}\ngreen\n",
                      **{".watchdog/repo.toml": _toml()})
    assert world.check() == 0 and not world.saved()["unsure"]


def test_a_few_shaky_tests_that_pass_alone_are_green(world, cli, capsys):
    """상한까지는 하나씩 다시 돌아 모두 통과하면 초록이고 발행한다(결정 20723.2). 이름은 로그에 남는다."""
    names = [f"pytest=tests/test_n.py::test_{i}" for i in range(maincheck.SHAKY_MAX)]
    sha = world.repo.commit("머지", **{f"t__n{i}": f"{n}\nonce\n" for i, n in enumerate(names)}) or world.repo.tip()
    assert world.check() == 0
    assert world.full() == ["gate --no-stop", f"publish --push --ref {sha}"] and world.saved()["published"] == sha
    out = capsys.readouterr().out
    assert all(f"흔들림 · {n} — " in out for n in names) and "10개가 하나씩 다시 돌리면 모두 통과한다" in out
    assert cli.calls == []


def test_one_real_failure_among_shaky_ones_is_red(world, cli):
    world.repo.commit("머지", t__a=f"{A}\nred\n", t__b=f"{B}\nonce\n")
    assert world.check() == 1 and world.saved()["last"]["tests"] == [NAME_A] and "published" not in world.saved()


def test_a_file_that_only_collects_when_asked_again_is_red(world, cli, capsys):
    """함께 모을 때만 지는 시험 파일은 다시 불러도 안의 시험이 안 돈다 — 흔들림으로 넘기면 안 돈 채 초록으로 발행된다(이슈 #20837)."""
    assert world.check() == 0
    world.repo.commit("머지", t__a="pytest=tests/test_a.py\nidle\n")
    assert world.check() == 1
    last = world.saved()["last"]
    assert last["tests"] == ["tests/test_a.py"] and last["blame"]["pytest=tests/test_a.py"]["why"] == "range"
    # 혼자 부르면 고치기 전에도 통과한다 — 수리 세션에 그 명령을 주지 않는다
    assert f"안 돌았다 · pytest=tests/test_a.py — {maincheck.NOT_ALONE}" in capsys.readouterr().out
    rows, cmds = _issue(cli)[1].split("## 다시 도는 명령")
    assert maincheck.NOT_ALONE in rows and "--no-stop" in cmds and "--rerun" not in cmds


def test_timed_out_gate_with_names_is_judged_by_those(world, cli):
    """시한을 넘겼어도 그전에 진 이름을 읽었으면 그것으로 정한다."""
    assert world.check() == 0
    bad = world.repo.commit("머지", t__a=f"{A}\nred\n", f__hang="", **{".watchdog/repo.toml": _toml(timeout=1)})
    assert world.check() == 1 and world.saved()["last"]["blame"][A]["commit"] == bad
    assert world.saved()["last"]["sure"] is False                   # 끊긴 뒤의 시험은 안 돌았다 — 멈춰 둔 배포를 풀 근거가 아니다


def test_remeasure_that_hits_the_callers_limit_is_unsure(world, cli, monkeypatch):
    monkeypatch.setattr(maincheck.merge_worker, "BASE_RERUN_TIMEOUT_SEC", 1)
    world.repo.commit("머지", t__a=f"{A}\nred\n", f__rerunhang="")
    assert world.check() == 0 and "last" not in world.saved() and cli.calls == []
    world.repo.commit("머지", f__pub="")                              # 이름 없는 빨강은 다시 잴 것이 없어도 빨강이다
    assert world.check() == 1 and world.saved()["last"]["tests"] == ["pubgate 레인"]


def test_a_late_test_beside_a_confirmed_red_is_still_listed(world, cli):
    assert world.check() == 0
    bad = world.repo.commit("머지", t__a=f"{A}\nred\n", t__b=f"{B}\nslow\n")
    assert world.check() == 1
    got = world.saved()["last"]["blame"]
    assert got[A]["commit"] == bad and got[B]["why"] == "range"


def test_a_test_that_never_got_its_turn_is_told_apart_from_the_red_ones(world, cli, capsys):
    """이슈 #20735 — 안 돈 시험이 진 시험에 섞이면 수리 세션이 없는 결함을 찾는다."""
    assert world.check() == 0
    bad = world.repo.commit("[#60] 머지", t__a=f"{A}\nred\n", t__b=f"{B}\nturn\n")
    assert world.check() == 1
    last = world.saved()["last"]
    assert last["tests"] == [NAME_A] and list(last["blame"]) == [A] and last["blame"][A]["commit"] == bad and last["sure"] is False
    assert NAME_B not in world.saved()["seen"]["tests"]
    title, body = _issue(cli)
    red, unrun = body.split("## 다시 도는 명령")[0].split("## 못 잰 시험")
    assert "외 " not in title and NAME_A in red and NAME_B not in red and NAME_B in unrun and NAME_A not in unrun
    assert NAME_B not in body.split("## 다시 도는 명령")[1]
    assert f"차례가 안 와 못 쟀다 · {B}" in capsys.readouterr().out


def test_a_turnless_test_beside_a_red_lane_without_names_is_told_apart(world, cli):
    world.repo.commit("머지", f__pub="", t__b=f"{B}\nturn\n")
    assert world.check() == 1 and world.saved()["last"]["tests"] == ["pubgate 레인"] and world.saved()["last"]["sure"] is False
    assert NAME_B in _issue(cli)[1].split("## 못 잰 시험")[1]


def test_no_unmeasured_section_when_every_test_was_measured(world, cli):
    world.repo.commit("머지", t__a=f"{A}\nred\n", t__b=f"{B}\nslow\n")
    assert world.check() == 1 and world.saved()["last"]["tests"] == [NAME_A, NAME_B]
    assert "못 잰 시험" not in _issue(cli)[1]


def test_worktree_failure_is_unsure(world, cli, monkeypatch):
    real = maincheck.merge_worker._git
    monkeypatch.setattr(maincheck.merge_worker, "_git", lambda repo, *a, **kw: (
        (128, "", "디스크가 찼다") if a[:2] == ("worktree", "add") else real(repo, *a, **kw)))
    assert [world.check() for _ in range(3)] == [0, 0, 2]
    assert "last" not in world.saved() and cli.calls == []


PUB_RED = "[publish] pytest core · 빨강 · {}\n[publish] 판정 · 빨강 — 아무것도 쓰지 않았다 · 이유: pytest core"


@pytest.mark.parametrize("says", [
    "Traceback (most recent call last):\nOSError: [Errno 28] No space left on device",      # 잡지 못한 예외도 종료코드는 1 이다
    PUB_RED.format("타임아웃(1800초)"),
    PUB_RED.format("(출력 없음)"),                                    # 요약 없이 죽은 pytest
    "",
])
def test_publish_that_died_is_retried_without_an_issue(world, cli, monkeypatch, says):
    """코드 탓이 아닌 종료코드 1 — 수리 세션을 부르지 않고, 같은 커밋의 다음 차례가 발행만 다시 한다."""
    monkeypatch.setenv("FAKE_PUBLISH", "1")
    monkeypatch.setenv("FAKE_PUBLISH_SAYS", says)
    assert world.check() == 3 and cli.calls == [] and world.saved()["last"]["publish"] == "stop"
    world.ran()
    monkeypatch.setenv("FAKE_PUBLISH", "0")
    assert world.check() == 0 and world.ran() == [f"publish --push --ref {world.repo.tip()}"]


def test_publish_gate_red_is_red(world, cli, monkeypatch):
    monkeypatch.setenv("FAKE_PUBLISH", "1")
    monkeypatch.setenv("FAKE_PUBLISH_SAYS", "[publish] 게이트 고객사 2 · 빨강\n[publish] pytest · 건너뜀(게이트 빨강)\n"
                                            "[publish] 판정 · 빨강 — 아무것도 쓰지 않았다 · 이유: 게이트 고객사 2")
    assert world.check() == 1 and "게이트" in _issue(cli)[0]


def test_the_publish_tool_still_prints_the_lines_read_here():
    """`_published_tree_red` 가 읽는 글은 발행 도구의 것이다 — 거기서 바뀌면 빨강이 조용히 「멈춤」이 된다."""
    with open(os.path.join(os.path.dirname(os.path.abspath(maincheck.__file__)), "bin", "publish"), encoding="utf-8") as f:
        src = f.read()
    for piece in ('say(f"판정 · 빨강 — ', 'say("pytest · 건너뜀(게이트 빨강)")', '" · 첫 실패 "', 'f"pytest {name} · 빨강 · 타임아웃(',
                  """f"pytest {name} · {'초록' if ok else '빨강'} · {tail}{first}\""""):
        assert piece in src, piece


def test_publish_red_opens_an_issue_with_the_merges_since_the_last_publish(world, cli, monkeypatch):
    """발행본에서만 진 시험은 탓을 찾지 않는다. 고칠 때까지 커밋이 그대로면 다시 안 잰다."""
    assert world.check() == 0
    last = world.repo.tip()
    sha = world.repo.commit("[#80] 머지: 발행본만 깸")
    monkeypatch.setenv("FAKE_PUBLISH", "1")
    monkeypatch.setenv("FAKE_PUBLISH_SAYS", f"FAILED {NAME_A} - x\n" + PUB_RED.format(
        f"1 failed, 9 passed in 3.00s · 첫 실패 {NAME_A.split()[0]}"))
    world.ran()
    assert world.check() == 1
    assert world.full() == ["gate --no-stop", f"publish --push --ref {sha}"]
    got = world.saved()
    assert got["green"] == sha and got["published"] == last
    title, body = _issue(cli)
    assert "발행" in title and "tests/test_a.py::test_a" in title and "#80" in body and "처음" not in body
    assert world.check() == 0 and world.ran() == []
    # 다음 main 도 초록인데 발행이 또 진다 — 열린 이슈 그대로다. 발행이 되면 그 이슈에 적고 칸을 비운다
    world.repo.commit("[#81] 머지")
    assert world.check() == 1 and len(cli.named("issue-new")) == 1 and cli.named("issue-log") == []
    monkeypatch.setenv("FAKE_PUBLISH", "0")
    world.repo.commit("[#82] 머지: 고침")
    assert world.check() == 0
    (who, text), = cli.named("issue-log")
    assert who == str(got["fix"]["tests"]["issue"]) and "발행" in text and "tests" not in world.saved()["fix"]


def test_green_tells_the_open_repair_issue_and_clears_the_slot(world, cli):
    assert world.check() == 0
    world.repo.commit("[#90] 머지", t__a=f"{A}\nred\n")
    assert world.check() == 1
    n = world.saved()["fix"]["tests"]["issue"]
    sha = world.repo.commit("[#91] 고침", t__a=f"{A}\ngreen\n")
    cli.calls.clear()
    assert world.check() == 0
    (who, text), = cli.named("issue-log")
    assert who == str(n) and "main 전체 시험 초록" in text and sha[:12] in text and "tests" not in world.saved()["fix"]


def test_unopened_repair_issue_is_opened_by_the_next_turn(world, cli):
    """콘솔이 재시작하는 사이면 이슈를 못 만든다. 커밋이 그대로여도 다음 차례가 시험 없이 이슈만 만든다."""
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    cli.rc["issue-new"] = 1
    assert world.check() == 1 and len(cli.named("notify")) == 1
    world.ran()
    cli.rc.clear()
    assert world.check() == 0
    assert world.ran() == [] and len(cli.named("issue-new")) == 2 and world.saved()["fix"]["tests"]["issue"]
    assert world.check() == 0 and len(cli.named("issue-new")) == 2


def test_no_fix_leaves_the_issue_for_the_next_turn(world, cli):
    world.repo.commit("[#9] 깬 것", t__a=f"{A}\nred\n")
    assert world.check(fix=False) == 1 and cli.calls == [] and world.saved()["last"]["verdict"] == "red"
    assert world.check(fix=False) == 0 and cli.calls == []
    assert world.check() == 0 and len(cli.named("issue-new")) == 1


@pytest.mark.parametrize("text", ["{\"last\": {\"sha\"", "", "[1]", "\udcff"])
def test_leftovers_and_a_broken_record_start_over(world, cli, text):
    """지난 실행이 도중에 죽어 남긴 워크트리(잠긴 채 디렉터리만 없는 것 포함), 쓰다 만 임시 기록, 깨진 기록."""
    temp = world.repo.path / ".worktrees" / maincheck.TEMP
    _sh(world.repo.path, "worktree", "add", "-q", "--detach", str(temp), "main")
    (world.repo.path / ".git" / "worktrees" / maincheck.TEMP / "locked").write_text("initializing\n")
    (temp / "junk").write_text("x")
    world.state.parent.mkdir()
    world.state.write_bytes(text.encode("utf-8", "surrogateescape"))
    (world.state.parent / (world.state.name + ".tmp")).write_text("{")
    assert world.check() == 0
    assert world.saved()["green"] == world.repo.tip() and not temp.exists()
    assert maincheck.TEMP not in _sh(world.repo.path, "worktree", "list")


def test_killed_midway_leaves_a_whole_record_and_the_next_run_recovers(world, tmp_path):
    """SIGKILL — 정리할 틈이 없다. 기록은 그대로고 잠금은 저절로 풀린다."""
    assert world.check() == 0
    before = world.state.read_text(encoding="utf-8")
    world.repo.commit("머지", f__hang="")
    world.ran()
    p = subprocess.Popen([sys.executable, "-c", f"import sys\nsys.path.insert(0, {os.path.dirname(maincheck.__file__)!r})\n"
                          "import maincheck\nmaincheck.merge_worker._low_prio_prefix = lambda: []\n"
                          "maincheck.tmpsweep.room_for_full = lambda: ''\n"      # 자식에는 conftest 의 덮개가 안 닿는다 — 아래 ROOMY
                          "sys.exit(maincheck.run(*sys.argv[1:]))", str(world.repo.path), str(world.state)],
                         stdout=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 30
        while not (world.log.exists() and "gate --no-stop" in world.log.read_text()):
            assert time.monotonic() < end and p.poll() is None
            time.sleep(0.05)
        assert (world.repo.path / ".worktrees" / maincheck.TEMP).exists()
        assert world.check() == 0                                    # 앞의 것이 도는 동안은 아무것도 안 한다
        assert world.ran() == ["gate --no-stop"]
    finally:
        p.kill()
        p.wait()
    assert world.state.read_text(encoding="utf-8") == before
    sha = world.repo.commit("고침", f__hang=None)
    assert world.check() == 0 and world.saved()["green"] == sha
    assert not (world.repo.path / ".worktrees" / maincheck.TEMP).exists()


def test_each_turn_finishes_an_unfinished_deploy_repair(world, cli):
    assert world.check() == 0
    cli.rc["issue-new"] = 1
    mainfix.open_fix("deploy", "되돌렸다", "본문", [], world.repo.tip(), state_path=str(world.state))
    cli.rc.clear()
    assert world.check(fix=False) == 0 and not cli.named("issue-launch")
    assert world.check() == 0 and len(cli.named("issue-launch")) == 1 and world.saved()["fix"]["deploy"]["issue"]
    assert world.check() == 0 and len(cli.named("issue-launch")) == 1


class Killed(BaseException):
    """그 자리에서 프로세스가 죽었다."""


def _kill_at(mp, cli, nth, after):
    """`nth` 번째 바깥 일(기록 쓰기, 관제소 명령, 시험과 발행)의 앞이나 뒤에서 죽는다."""
    left = [nth]

    def wrap(real):
        def call(*a, **kw):
            left[0] -= 1
            now = left[0] == 0
            if now and not after:
                raise Killed
            got = real(*a, **kw)
            if now:
                raise Killed
            return got
        return call
    mp.setattr(mainfix, "update", wrap(mainfix.update))
    mp.setattr(mainfix, "_run", wrap(cli))
    mp.setattr(maincheck.merge_worker, "_run_gate_cmd", wrap(maincheck.merge_worker._run_gate_cmd))


def _die_then_recover(world, cli, after):
    """바깥 일 하나하나의 자리에서 죽여 보고 다음 차례 하나로 되살린다. 죽을 자리가 더 없으면 끝난다."""
    clean = world.state.read_bytes()
    for nth in range(1, 40):
        world.state.write_bytes(clean)
        cli.calls.clear()
        with pytest.MonkeyPatch.context() as mp:
            _kill_at(mp, cli, nth, after)
            try:
                world.check()
            except Killed:
                pass
            else:
                assert nth > 5
                return
        world.check()
        yield nth
    raise AssertionError("끝나지 않았다")


@pytest.mark.parametrize("after", [False, True])
def test_killed_anywhere_in_a_red_turn_ends_with_one_launched_issue(world, cli, after):
    assert world.check() == 0
    world.repo.commit("[#31] 깬 것", t__a=f"{A}\nred\n")
    for nth in _die_then_recover(world, cli, after):
        got = world.saved()
        issue = got["fix"]["tests"]["issue"]
        assert len(cli.named("issue-new")) == 1 and cli.named("issue-launch") == [(str(issue),)], nth
        assert got["last"]["verdict"] == "red" and not got["last"]["todo"] and not got["fix"]["tests"]["todo"], nth
        assert got["seen"]["tests"][NAME_A][0] == 1 and "31" in [c[0] for c in cli.named("issue-log")], nth
        c = tracker.connect()
        tracker.update(c, issue, state="done", title="지난 시도")
        c.close()


@pytest.mark.parametrize("after", [False, True])
def test_killed_anywhere_in_a_green_turn_still_publishes_and_frees_the_repair(world, cli, after):
    world.repo.commit("[#31] 깬 것", t__a=f"{A}\nred\n")
    assert world.check() == 1
    n = world.saved()["fix"]["tests"]["issue"]
    sha = world.repo.commit("[#32] 고침", t__a=f"{A}\ngreen\n")
    for nth in _die_then_recover(world, cli, after):
        got = world.saved()
        assert got["green"] == got["published"] == sha and got["last"]["publish"] == "ok", nth
        assert "tests" not in got["fix"] and {c[0] for c in cli.named("issue-log")} == {str(n)}, nth


@pytest.mark.parametrize("after", [False, True])
def test_killed_anywhere_after_a_publish_repair_frees_it_too(world, cli, monkeypatch, after):
    """발행본 수리가 열려 있고 이번 발행이 된다 — 발행 뒤 칸을 비우기 전에 죽어도 다음 차례가 비운다."""
    monkeypatch.setenv("FAKE_PUBLISH", "1")
    monkeypatch.setenv("FAKE_PUBLISH_SAYS", PUB_RED.format("1 failed in 1.00s"))
    assert world.check() == 1 and world.saved()["fix"]["tests"]["issue"]
    monkeypatch.setenv("FAKE_PUBLISH", "0")
    world.repo.commit("[#32] 고침")
    for nth in _die_then_recover(world, cli, after):
        got = world.saved()
        assert got["published"] == world.repo.tip() and "tests" not in got["fix"], nth


def test_second_run_steps_aside(world, capsys):
    """기록 하나, 워크트리 자리 하나에 한 벌이다. 뒤에 온 것은 0 으로 나간다."""
    paths = maincheck._lock_paths(str(world.repo.path), str(world.state))
    assert [os.path.dirname(p) for p in paths] == [str(world.state.parent), str(world.repo.path / ".git")]
    for path in paths:
        held = maincheck.merge_worker._try_flock(path)
        assert held is not None
        assert world.check() == 0 and world.ran() == [] and not world.state.exists()
        assert "이미" in capsys.readouterr().out
        held.close()
    assert world.check() == 0 and world.ran()


def test_undeclared_repo_is_refused_without_touching_the_record(world, capsys):
    for extra in ("", "all = {all}\n", "rerun = {rerun}\n"):
        world.repo.commit("선언", **{".watchdog/repo.toml": _toml(extra=extra)})
        assert world.check() == 2
        assert "gate." in capsys.readouterr().out and not world.state.exists() and world.ran() == []
    world.repo.commit("깨진 선언", **{".watchdog/repo.toml": "schema = "})
    assert world.check() == 2 and not world.state.exists()


def test_the_declaration_of_the_measured_commit_is_used(world):
    """main 이 아닌 가지를 펴 둔 체크아웃이어도 main 의 선언과 커밋이다."""
    _sh(world.repo.path, "checkout", "-q", "-b", "side")
    (world.repo.path / ".watchdog" / "repo.toml").write_text(_toml(extra=""), encoding="utf-8")
    _sh(world.repo.path, "commit", "-qam", "가지의 선언")
    assert world.check() == 0 and world.saved()["green"] == world.repo.tip()


def test_logs_are_kept_to_thirty(world):
    d = world.state.parent / "main-check"
    d.mkdir(parents=True)
    for i in range(35):
        p = d / f"{i:012x}.log"
        p.write_text("x")
        os.utime(p, (i, i))
    (d / "메모.txt").write_text("사람이 둔 것")
    assert world.check() == 0
    logs = sorted(p.name for p in d.glob("*.log"))
    assert len(logs) == maincheck.KEEP_LOGS == 30 and f"{world.repo.tip()[:12]}.log" in logs and f"{5:012x}.log" not in logs
    assert (d / "메모.txt").exists()


# 자식 프로세스가 시작할 때 싣는 `sitecustomize` — 임시 자리를 늘 넉넉하게 잰다(이슈 #20560). conftest 의 `_isolate_tmpsweep` 은 이
# 프로세스만 덮어, `/tmp` 가 작은 PC(lg, 7.5G)에서 전체 시험이 도는 동안 자식만 「못 쟀다」로 끝났다.
ROOMY = """import os
_statvfs = os.statvfs


def statvfs(path):
    got = list(_statvfs(path))
    got[2] = got[3] = got[4] = (1 << 40) // got[1]
    return os.statvfs_result(got)


os.statvfs = statvfs
"""


def test_script_runs_as_a_command(world, tmp_path):
    """진짜 실행 파일 — 인자와 종료코드."""
    script = os.path.join(os.path.dirname(os.path.abspath(maincheck.__file__)), "bin", "main-check")
    argv = [script, "--repo-dir", str(world.repo.path), "--state", str(world.state), "--no-publish", "--no-fix"]
    only = tmp_path / "path"                                         # systemd-run 이 없는 PATH — 진짜 사용자 scope 를 만들지 않는다
    only.mkdir()
    (only / "python3").symlink_to(sys.executable)
    (only / "git").symlink_to(shutil.which("git"))
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "sitecustomize.py").write_text(ROOMY, encoding="utf-8")
    env = dict(os.environ, HOME=str(tmp_path / "home"), PATH=str(only), PYTHONPATH=str(tmp_path / "site"))
    world.repo.commit("깬 것", t__a=f"{A}\nred\n")
    p = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env)
    assert p.returncode == 1, p.stdout + p.stderr
    assert world.saved()["last"]["verdict"] == "red" and p.stdout.strip().splitlines()[-1].startswith("[main-check] ")
    assert subprocess.run([script, "--bogus"], capture_output=True, timeout=60, env=env).returncode == 2


def test_gate_lines_without_names_are_told_apart():
    """`gatefail.unnamed` — 이름으로 다시 잴 수 없는 실패가 든 레인만."""
    def log(*lines):
        return "".join(f"[claude-test] {ln}\n" for ln in lines)
    named = "pytest 진 테스트 · FAILED tests/test_a.py::t - x"
    assert gatefail.unnamed(log("pytest : 실패 · rc=1 · 1 failed in 1.0s", named, "pubgate : 실행됨 · x")) == {}
    assert gatefail.unnamed(log("pytest : 실패 · rc=1 · 9 failed in 1.0s", named, "pytest 진 테스트 · … 외 8건")) == {}
    assert gatefail.unnamed(log("pytest : 실패 · pytest 타임아웃(900초)", "pubgate : 건너뜀 · x")) == {}
    assert gatefail.unnamed(log("pytest : 실패 · rc=3 · INTERNALERROR", "pubgate : 실패 · 비밀 1 in 2.0s")) == {
        "pytest": "rc=3 · INTERNALERROR", "pubgate": "비밀 1 in 2.0s"}
    sub = "pytest 진 테스트 · SUBFAILED(i=1) tests/test_s.py::T::test_s"
    assert list(gatefail.unnamed(log("pytest : 실패 · rc=1 · 2 failed in 1.0s", named, sub))) == ["pytest"]
    assert gatefail.unnamed(log("pytest : 실패 · rc=-9 · [gw3] node down", "diff-report : 실패 · rc=-15 · (출력 없음)",
                                "pubgate : 실패 · 레인 예외: OSError: [Errno 28] No space left on device")) == {}


# ── 무거운 시험 한 줄(이슈 #20701) ────────────────────────────────────────

@pytest.fixture
def lined(repo, cli, tmp_path, monkeypatch):
    """배치 작업이 불려 자리를 집은 뒤 — `w.turn(…)` 이 배치가 띄우는 한 번이다."""
    import lineseat
    import pcrun
    w = _pc_world(repo, cli, tmp_path, monkeypatch)
    conn = tracker.connect()
    job = conn.execute("INSERT INTO batch_job(key,name,repo_key,created,updated) VALUES('repo.wd.pub','p','wd','','')").lastrowid
    conn.commit()
    monkeypatch.setattr(pcrun, "LINE_LOCK_S", 0)
    monkeypatch.setattr(maincheck, "LINE_HAND_WAIT_S", 0)

    def turn(step="", *, came=None, hand=False, **kw):
        """불린 자리 하나로 `main-check` 를 돈다 → (종료코드, 그 자리의 행). 배치처럼 돌고 난 뒤의 닫기는 여기서 안 한다."""
        now = time.time()
        rid = lineseat.stand(conn, f"{step or 'job'}:{job}", repo="wd", kind=step or "claude-test", caller="batch", label="t", issue_id=None,
                             now=now, came=came, tower=True, remote=not step, hand=hand)
        conn.execute("UPDATE pc_run SET state='running', pc='tower', called=? WHERE id=?", (int(now), rid))
        conn.commit()
        with monkeypatch.context() as m:
            for k, v in ((pcrun.TICKET_ENV, f"{rid}:tower"), (pcrun.STEP_ENV, step), (pcrun.JOB_ENV, str(job))):
                m.setenv(k, v)
            rc = w.check(**kw)
        return rc, dict(conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())
    w.turn, w.conn, w.job = turn, conn, job
    w.waiting = lambda: [dict(r) for r in conn.execute("SELECT * FROM pc_run WHERE state='queued'")]
    yield w
    conn.close()


def _busy():
    """줄 밖에서 시작한 시험이 이 머신에서 돈다."""
    import pcrun
    return pcrun.heavy_slot(wait_s=0)


def test_green_in_the_line_leaves_publishing_for_its_own_turn(lined, monkeypatch):
    monkeypatch.setenv("FAKE_DURING", "open(os.environ['FAKE_LOG'], 'a').write('env ' + ' '.join("
                                      "k for k in os.environ if k.startswith('WATCHDOG_LINE')) + '\\n')")
    rc, row = lined.turn()
    ran = lined.ran()
    assert rc == 0 and ran[0].startswith("pc-run ") and not any(ln.startswith("publish") for ln in ran)
    assert "env WATCHDOG_LINE_TICKET" in ran                 # 가짜 pc-run 은 받은 환경을 그대로 넘긴다
    assert lined.saved()["last"]["publish"] == "todo"
    seat, = lined.waiting()
    assert (seat["waiter"], seat["kind"], seat["caller"], seat["repo"]) == (f"publish:{lined.job}", "publish", "batch", "wd")
    assert seat["sha"] == lined.saved()["last"]["sha"] and json.loads(seat["line"])["remote"] is False
    assert row["state"] == "running"                         # 돈 자리는 배치가 닫는다


def test_same_commit_with_publishing_left_takes_the_seat_again(lined):
    lined.turn()
    lined.conn.execute("UPDATE pc_run SET state='cancelled'")
    lined.conn.commit()
    lined.ran()
    rc, row = lined.turn()
    assert rc == 0 and lined.ran() == [] and [s["waiter"] for s in lined.waiting()] == [f"publish:{lined.job}"]
    assert row["state"] == "cancelled"                       # 시험을 안 돌았다


def test_publish_turn_publishes_what_was_measured_not_the_new_tip(lined, repo, monkeypatch):
    lined.turn()
    lined.ran()
    sha = lined.saved()["last"]["sha"]
    repo.commit("그새 온 머지", f__new="")
    lined.conn.execute("DELETE FROM pc_run")
    real, held = maincheck.merge_worker._run_gate_cmd, []

    def run(argv, cwd, env, timeout):
        held.append(_busy() is None)
        assert [k for k in env if k.startswith("WATCHDOG_LINE")] == ["WATCHDOG_LINE_TURN"]       # 이미 차례 아래다 — 발행이 또 줄에 서면 제 잠금을 기다린다
        return real(argv, cwd=cwd, env=env, timeout=timeout)
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", run)
    rc, row = lined.turn("publish")
    assert rc == 0 and lined.ran() == [f"publish --push --ref {sha}"] and held == [True]
    assert lined.saved()["published"] == sha and lined.saved()["last"]["publish"] == "ok"
    assert row["state"] == "running" and lined.waiting() == []
    _busy().close()                                          # 끝나면 놓는다


def test_publish_turn_with_nothing_left_is_quiet(lined, cli, capsys):
    assert lined.turn("publish")[0] == 0                      # 기록이 없다
    lined.state.parent.mkdir(exist_ok=True)
    for last in ({"sha": "a" * 40, "verdict": "green", "publish": "ok"}, {"sha": "a" * 40, "verdict": "red"}):
        lined.state.write_text(json.dumps({"last": last}), encoding="utf-8")
        rc, row = lined.turn("publish")
        assert rc == 0 and row["state"] == "cancelled"
    assert lined.ran() == [] and lined.waiting() == [] and cli.calls == [] and "할 일 없음" in capsys.readouterr().out


@pytest.mark.parametrize("why", ["machine", "other"])
def test_publish_waits_when_the_machine_is_taken(lined, why):
    """이 머신에서 줄 밖의 시험이 돌거나 다른 main-check 가 돌면 같은 자리로 줄에 돌아간다 — 온 때와 선 때를 잃지 않고, 막힌 PC 는 잠깐 쉰다."""
    lined.turn()
    lined.conn.execute("DELETE FROM pc_run")
    lined.ran()
    came = int(time.time()) - 500
    held = _busy() if why == "machine" else maincheck.merge_worker._try_flock(
        maincheck._lock_paths(str(lined.repo.path), str(lined.state))[0])
    rc, row = lined.turn("publish", came=came)
    held.close()
    assert rc == 0 and lined.ran() == [] and lined.saved()["last"]["publish"] == "todo"
    assert (row["state"], row["waiter"], row["came"], row["called"]) == ("queued", f"publish:{lined.job}", came, 0)
    assert list(json.loads(row["line"])["refused"]) == ["tower"] and len(lined.waiting()) == 1


def test_publish_seat_of_a_hand_run_is_a_hand_seat_too(lined):
    lined.turn(hand=True)
    assert json.loads(lined.waiting()[0]["line"])["seat"]["hand"] is True
    lined.conn.execute("DELETE FROM pc_run")
    lined.turn()
    assert "hand" not in json.loads(lined.waiting()[0]["line"]).get("seat", {})


def test_publish_that_keeps_going_back_rings_after_an_hour_once(lined):
    """막힐 때마다 새로 선 것으로 세면 한 시간이 영영 안 찬다."""
    import linepump
    import pcs
    lined.turn()
    lined.conn.execute("DELETE FROM pc_run")
    old, told = _busy(), []
    _rc, row = lined.turn("publish")
    lined.conn.execute("UPDATE pc_run SET came=came-4000, queued=? WHERE id=?", (pcs._stamp(time.time() - 4000), row["id"]))
    lined.conn.commit()
    for _ in range(2):
        lined.turn("publish")
        linepump.tick(lined.conn, time.time(), board=[{"name": "tower", "ssh": "local", "takes": True, "reasons": [],
                                                       "sample": {"version": pcs.LINE_AGENT_MIN}}],
                      spawn_merge=None, launch_job=lambda *a: True, emit=lambda *a, **kw: told.append(a) or True)
        lined.conn.execute("UPDATE pc_run SET called=0, fired=0")
        lined.conn.commit()
    old.close()
    assert len(told) == 1


def test_going_back_to_the_line_is_unsure_not_red(lined, cli, monkeypatch, capsys):
    """75 는 자리에서 못 돌아 줄로 돌아간 것이다 — 빨강도, 여기서 잴 까닭도 아니다."""
    monkeypatch.setenv("FAKE_PCRUN_69", "1")
    client = lined.repo.path / "bin" / "pc-run"
    client.write_text(client.read_text(encoding="utf-8").replace("sys.exit(69)", "sys.exit(75)"), encoding="utf-8")
    lined.repo.commit("75")
    rc, row = lined.turn()
    assert rc == 0 and [ln.split()[0] for ln in lined.ran()] == ["pc-run"] and cli.calls == []
    assert lined.saved()["unsure"] == 1 and "last" not in lined.saved() and "줄로 돌아갔다" in capsys.readouterr().out
    assert row["state"] == "cancelled"


@pytest.mark.parametrize("hand", [False, True])
def test_measuring_here_takes_a_turn_of_this_machine(lined, monkeypatch, capsys, hand):
    """PC 에서 못 재 물러난 판도 줄에서 이 머신의 차례를 받아 돈다(설계 4.3) — 줄 밖에서 돌면 원장에 안 보여 줄이 이 머신을 비었다고 본다.
    차례를 못 받으면 빨강이 아니라 못 잰 것이다."""
    monkeypatch.setattr(pcrun, "heavy_slot", lambda **kw: pytest.fail("줄 밖에서 잠금을 쥐려 했다"))

    def go():
        return lined.check(publish=False) if hand else lined.turn(publish=False)[0]
    monkeypatch.setenv("FAKE_PCRUN_69", "all")
    assert go() == 0 and ["--only-here" in ln for ln in lined.ran()] == [False, True]
    assert lined.saved()["unsure"] == 1 and "last" not in lined.saved() and "이 머신의 차례를 못 받았다" in capsys.readouterr().out
    monkeypatch.setenv("FAKE_PCRUN_69", "1")
    assert go() == 0 and [ln.split()[0] for ln in lined.ran()] == ["pc-run", "pc-run", "gate"]
    assert lined.saved()["last"]["verdict"] == "green"


def test_by_hand_publishes_itself_once_the_machine_is_free(lined):
    old = _busy()
    assert lined.check() == 0 and lined.saved()["last"]["publish"] == "todo"
    assert not any(ln.startswith("publish") for ln in lined.ran()) and lined.waiting() == []
    old.close()
    assert lined.check() == 0 and [ln.split()[0] for ln in lined.ran()] == ["publish"]


def test_second_run_gives_its_seat_back(lined, capsys):
    lock = maincheck.merge_worker._try_flock(maincheck._lock_paths(str(lined.repo.path), str(lined.state))[0])
    rc, row = lined.turn()
    lock.close()
    assert rc == 0 and row["state"] == "cancelled" and lined.ran() == [] and "이미 도는 것이 있다" in capsys.readouterr().out


@pytest.mark.parametrize("took,want", [(60, 2400), (3600, 1200)])
def test_fallback_here_gets_only_what_the_job_has_left(lined, repo, monkeypatch, took, want):
    """작업 시한은 SIGKILL 이라 넘기면 못 쟀다는 기록도 안 남는다 — PC 에서 쓴 시간과 다시 돌기 몫을 뺀 만큼만 여기서 돈다(이슈 #20631)."""
    repo.commit("시한", **{".watchdog/repo.toml": (repo.path / ".watchdog/repo.toml").read_text(encoding="utf-8")
                         .replace("timeout = 30", "timeout = 2400")})
    now, seen = [0.0], []
    monkeypatch.setattr(maincheck, "_clock", lambda: now[0])
    real = maincheck.merge_worker._run_gate_cmd

    def run(argv, cwd, env, timeout):
        if "--only-here" in argv:                       # 마감은 도는 시간, 명령의 시한은 줄에서 기다릴 몫까지다
            seen.append((int(argv[argv.index("--deadline") + 1]), timeout))
        elif any(a.endswith("pc-run") for a in argv):
            now[0] += took
            return maincheck.subprocess.CompletedProcess(argv, 69, stdout="", stderr="")
        return real(argv, cwd=cwd, env=env, timeout=timeout)
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", run)
    assert lined.turn()[0] == 0 and seen == [(want, maincheck.MAINCHECK_WALL_SEC - maincheck.merge_worker.BASE_RERUN_TIMEOUT_SEC - took)]


def test_a_fallback_that_cannot_finish_is_not_started(lined, repo, monkeypatch, capsys):
    """남은 시간이 게이트 시한의 절반이 안 되면 `heavy.lock` 도 안 쥐고 바로 못 쟀다고 적는다. 자리는 닫힌다."""
    import pcrun
    repo.commit("시한", **{".watchdog/repo.toml": (repo.path / ".watchdog/repo.toml").read_text(encoding="utf-8")
                         .replace("timeout = 30", "timeout = 2400")})
    now, ran = [0.0], []
    monkeypatch.setattr(maincheck, "_clock", lambda: now[0])
    monkeypatch.setattr(pcrun, "heavy_slot", lambda **kw: pytest.fail("잠금을 쥐려 했다"))

    def run(argv, cwd, env, timeout):
        ran.append(argv)
        now[0] += 3601
        return maincheck.subprocess.CompletedProcess(argv, 69, stdout="", stderr="")
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", run)
    rc, row = lined.turn()
    assert rc == 0 and len(ran) == 1 and row["state"] == "cancelled"
    assert lined.saved()["unsure"] == 1 and "last" not in lined.saved()
    assert "못 쟀다(1번째 잇달아) — PC 에서 못 쟀고, 남은 1199초로는" in capsys.readouterr().out


@pytest.mark.parametrize("hand", [False, True])
def test_late_pc_run_names_the_limit_it_was_given(lined, monkeypatch, capsys, hand):
    """불려서 도는 명령의 시한은 PC 마감에 여유를 더한 것이고, 손으로 부르면 줄에서 기다릴 몫이 더 든다. 못 쟀다는 줄은 게이트 시한이 아니라 그
    값을 말한다(이슈 #20687)."""
    monkeypatch.setattr(maincheck, "LINE_HAND_WAIT_S", 3600)
    limit = maincheck.MAINCHECK_PC_DEADLINE_S + maincheck.PCRUN_GRACE_S + 3600 * hand

    def run(argv, cwd, env, timeout):
        assert timeout == limit
        raise maincheck.subprocess.TimeoutExpired(argv, timeout, output="")
    monkeypatch.setattr(maincheck.merge_worker, "_run_gate_cmd", run)
    assert (lined.check() if hand else lined.turn()[0]) == 0 and f"시한 {limit}초를 넘겼다" in capsys.readouterr().out
    assert hand or limit + maincheck.merge_worker.BASE_RERUN_TIMEOUT_SEC == maincheck.MEASURE_SEC <= maincheck.MAINCHECK_WALL_SEC


def test_publish_gets_what_the_turn_has_left_or_waits(lined, monkeypatch, capsys):
    """발행 차례에 쓰고 남은 시간이 발행 시험의 시한이다. 한 번 할 만큼이 안 남았으면 시작하지 않는다."""
    import pcrun
    clock, real = Clock(monkeypatch), pcrun.heavy_slot
    spent = maincheck.MAINCHECK_WALL_SEC - maincheck.PUBLISH_MIN_SEC + 1

    def slow(**kw):
        clock.now += spent
        return real(**kw)
    lined.turn()
    monkeypatch.setattr(pcrun, "heavy_slot", slow)
    lined.ran()
    assert lined.turn("publish")[0] == 0 and lined.ran() == []
    assert "남은 2699초로는" in capsys.readouterr().out and lined.saved()["last"]["publish"] == "todo"
    spent -= 1
    assert lined.turn("publish")[0] == 0 and [ln.split()[0] for ln in lined.ran()] == ["publish"]
    assert lined.within == [maincheck.PUBLISH_MIN_SEC - maincheck.PUBLISH_TAIL_SEC]


def test_a_locked_db_leaves_publishing_to_the_next_turn(lined, monkeypatch, capsys):
    import sqlite3
    monkeypatch.setattr(maincheck.tracker, "connect_plain", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert lined.turn()[0] == 0
    assert lined.saved()["last"]["publish"] == "todo" and "발행은 다음 차례가 한다" in capsys.readouterr().out


def test_owed_publish_takes_its_seat_before_the_new_tip_is_measured(lined, repo):
    """남은 발행은 제 자리를 먼저 받는다. 그 자리가 안 불려도 재는 일은 한 차례만 밀린다."""
    lined.turn()
    old = lined.saved()["last"]["sha"]
    lined.conn.execute("DELETE FROM pc_run")
    lined.conn.commit()
    repo.commit("그새 온 머지", f__new="")
    lined.ran()
    rc, row = lined.turn()
    assert rc == 0 and lined.ran() == [] and row["state"] == "cancelled"
    assert [(s["waiter"], s["sha"]) for s in lined.waiting()] == [(f"publish:{lined.job}", old)]
    assert lined.turn()[0] == 0 and lined.ran()[0].startswith("pc-run ") and lined.saved()["last"]["sha"] == repo.tip()


def test_a_hand_run_in_the_line_has_no_job_deadline(lined, monkeypatch):
    """줄에서 오래 기다린 손 실행도 발행한다 — 배치의 시한이 없다."""
    clock = Clock(monkeypatch)
    _spend(monkeypatch, clock, gate=9000, publish=0)
    assert lined.check() == 0 and lined.ran()[-1].startswith("publish ") and lined.saved()["last"]["publish"] == "ok"
    assert lined.within == [maincheck.MAINCHECK_WALL_SEC - maincheck.PUBLISH_TAIL_SEC]
