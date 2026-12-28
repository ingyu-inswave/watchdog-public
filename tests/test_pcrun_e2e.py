"""bin/pc-run 끝에서 끝까지(이슈 #20228 판 3) — 콘솔 API·스냅숏 push·pcagent submit·유닛 안 _run·log·원장."""
import importlib.machinery
import importlib.util
import io, json, os, signal, subprocess, sys, time
import urllib.error
import pytest
import config, console, lineseat, pcs, pcagent, tracker
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WD, "bin", "pc-run")
TOKEN = "pc-run-e2e"

# 가짜 ssh 는 PC 쪽 pcagent 를 강제 명령처럼 띄운다. 홈 디스크 여유만은 넉넉하다고 읽힌다 — 가짜 HOME 이 /tmp(tmpfs)
# 아래라 그 머신의 /tmp 여유가 `pcagent.DISK_FLOOR` 보다 적으면 `disk` 거절로 시험이 지기 때문이다. 하한 값과 운영 코드는 그대로다.
# tmpfs 임시 자리의 부모도 시험 자리(`FAKE_TMP_PARENT`)로 옮긴다 — 진짜 /tmp/watchdog-pc-<uid> 를 병렬 시험끼리 나눠 쓰지 않게.
FAKE_AGENT = """import os, sys
sys.path.insert(0, os.path.dirname(os.environ["FAKE_PCAGENT"]))
import pcagent
pcagent._disk_free = lambda path: pcagent.DISK_FLOOR << 4
pcagent.TMP_PARENT = os.environ["FAKE_TMP_PARENT"]
sys.exit(pcagent.main([os.environ["FAKE_PCAGENT"]], dict(os.environ)))
"""
FAKE_SSH = f"""#!{sys.executable}
import os, sys
env = dict(os.environ, HOME=os.environ["FAKE_PC_HOME"], SSH_ORIGINAL_COMMAND=sys.argv[-1], SSH_CONNECTION="x")
os.execve({sys.executable!r}, [{sys.executable!r}, "-c", {FAKE_AGENT!r}], env)
"""
FAKE_SYSTEMD_RUN = f"""#!{sys.executable}
import os, subprocess, sys
args, env, unit, i = sys.argv[1:], dict(os.environ), None, 0
while i < len(args) and args[i].startswith("--"):
    a = args[i]
    if a.startswith("--unit="): unit = a[7:]
    if a.startswith("--setenv="):
        k, _, v = a[9:].partition("="); env[k] = v
    i += 1
for k in ("SSH_ORIGINAL_COMMAND", "SSH_CONNECTION"): env.pop(k, None)
p = subprocess.Popen(args[i:], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
open(os.path.join(os.environ["FAKE_SD"], unit + ".pid"), "w").write(str(p.pid))
"""
FAKE_SYSTEMCTL = f"""#!{sys.executable}
import os, signal, sys
a, d = sys.argv[1:], os.environ["FAKE_SD"]
pidf = os.path.join(d, a[-1] + ".pid")
pid = int(open(pidf).read()) if os.path.exists(pidf) else 0
def alive():
    try:
        os.kill(pid, 0)
        return open(f"/proc/{{pid}}/stat").read().split()[2] != "Z"
    except OSError:
        return False
if a[1] == "show":
    print("ActiveState=" + ("active" if pid and alive() else "inactive")); print("Result=success")
elif a[1] == "stop" and pid and alive():
    os.killpg(pid, signal.SIGTERM)
"""
JOB = "#!/bin/sh\necho \"job ran $*\"\nexit $(cat \"$JOB_RC\" 2>/dev/null || echo 0)\n"
LIVE_JOB = "#!/bin/sh\nmkdir -p \"$WATCHDOG_PCRUN_OUT/shots\" && echo cap > \"$WATCHDOG_PCRUN_OUT/shots/a.txt\"\necho live ran\n"

def _exe(p, text):
    p.write_text(text); p.chmod(0o755); return str(p)

@pytest.fixture
def world(tmp_path, monkeypatch):
    fake = tmp_path / "fakebin"; fake.mkdir()
    _exe(fake / "ssh", FAKE_SSH); _exe(fake / "systemd-run", FAKE_SYSTEMD_RUN); _exe(fake / "systemctl", FAKE_SYSTEMCTL)
    sd = tmp_path / "sd"; sd.mkdir()
    home = tmp_path / "pchome"; home.mkdir()
    wdhome = tmp_path / "wdhome"; wdhome.mkdir()
    repo = tmp_path / "repo"
    (repo / "bin").mkdir(parents=True); (repo / ".watchdog").mkdir()
    _exe(repo / "bin" / "job", JOB); _exe(repo / "bin" / "live", LIVE_JOB)
    (repo / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
        '[pcrun.kinds.demo-test]\ncmd = ["bin/job", "--here"]\nmem_mb = 256\n'
        '[pcrun.kinds.demo-live]\ncmd = ["bin/live"]\nmem_mb = 256\nresults = true\n')
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
              ["add", "."], ["commit", "-qm", "c"]):
        subprocess.run(["git", *a], cwd=repo, check=True)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(repo)})
    key = tmp_path / "id"; key.write_text("k")
    st = {"kind": "ok", "err": "", "at": time.time(), "last_ok_at": time.time(),
          "sample": {"version": pcagent.AGENT_VERSION, "accepting": True, "mains": None, "addrs": [], "nproc": 4}}
    monkeypatch.setattr(pcs.SAMPLER, "_states", {"pc-a": st})
    c = tracker.connect()
    pcs.add(c, pcs.validate({"name": "pc-a", "ssh": "user@pc-a.example", "slots": "3", "jobs": "run",
                             "session_slots": "0", "on_mode": "always", "rank": "2", "only_on_net": "", "wd_dir": ""}),
            time.time())
    c.close()
    with LiveConsole() as lc:
        # WATCHDOG_HOME — pc-run 이 읽는 원격 끄기 표지·사이트 설정을 라이브 뿌리에서 뗀다(토큰·주소는 env 로 준다).
        env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "FAKE_SD": str(sd), "FAKE_PC_HOME": str(home),
               "FAKE_PCAGENT": os.path.join(WD, "pcagent.py"), "WATCHDOG_PC_SSH": str(fake / "ssh"),
               "WATCHDOG_PC_KEY": str(key), "WATCHDOG_OPS": lc.base, "WATCHDOG_TOKEN": TOKEN,
               "WATCHDOG_PCRUN_SLOTS": str(tmp_path / "slots"), "JOB_RC": str(tmp_path / "rc"),
               "WATCHDOG_HOME": str(wdhome), "FAKE_TMP_PARENT": str(tmp_path / "shm-%d")}
        env.pop("CLAUDECODE", None)
        # 씨앗을 먼저 심는다(판 4) — 씨앗이 없는 PC 에는 pc-run 이 push 하지 않는다
        p = subprocess.run([sys.executable, os.path.join(WD, "bin", "pc"), "seed", "pc-a"], cwd=repo, env=env,
                           capture_output=True, text=True, timeout=120)
        assert p.returncode == 0 and "pc-a: 씨앗을 심었다 — " in p.stdout, p.stdout + p.stderr
        yield {"repo": repo, "env": env, "home": home, "rc": tmp_path / "rc"}

def _pcrun(w, *args):
    return subprocess.run([sys.executable, CLI, "demo-test", *args], cwd=w["repo"],
                          env=w["env"], capture_output=True, text=True, timeout=120)

def _rows():
    c = tracker.connect()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM pc_run ORDER BY id")]
    finally:
        c.close()

@pytest.mark.parametrize("taken", [False, True])      # 부른 쪽이 자리를 집었으면(`running`) 도는 행으로 넘어온다
def test_ticket_from_the_line_runs_on_the_called_pc(world, taken):
    """자리를 받아 둔 쪽(머지 워커·배치)이 차례표를 주면 `pc-run` 은 줄을 다시 서지 않고 그 행으로 불린 PC 에서 돈다."""
    conn = tracker.connect()
    try:
        now = time.time()
        rid = lineseat.stand(conn, "merge:7", repo="demo", kind="demo-test", caller="merge", label="merge #7 feature",
                             issue_id=None, now=now, tower=False, remote=True)
        turn = pcs.run_turn(conn, rid, now=now, board=pcs.current_board(now), tower=False, remote=True, skip=[])
        if taken:
            assert lineseat.take(conn, rid, now=now) == "pc-a"
    finally:
        conn.close()
    assert turn["pc"] == "pc-a"
    env = {**world["env"], "WATCHDOG_LINE_TICKET": f"{rid}:pc-a"}
    p = _pcrun({**world, "env": env}, "--priority", "merge", "--deadline", "100")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "job ran --here" in p.stdout
    assert [(r["id"], r["pc"], r["state"], r["rc"]) for r in _rows()] == [(rid, "pc-a", "done", 0)]


def test_green_and_red_go_to_the_pc_and_land_in_the_ledger(world):
    p = _pcrun(world, "--priority", "batch", "--deadline", "100", "--", "--no-stop")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "job ran --here --no-stop" in p.stdout and "PC-RUN 끝 — pc-a rc=0" in p.stdout
    world["rc"].write_text("1")
    p = _pcrun(world, "--priority", "merge", "--wait", "--deadline", "100", "--label", "merge #7 feature")
    assert p.returncode == 1, p.stdout + p.stderr
    rows = _rows()
    assert [(r["pc"], r["caller"], r["state"], r["rc"]) for r in rows] == [("pc-a", "batch", "done", 0),
                                                                          ("pc-a", "merge", "done", 1)]
    assert rows[1]["label"] == "merge #7 feature"

def test_closed_pc_merge_is_infra_69(world):
    subprocess.run([sys.executable, os.path.join(WD, "pcagent.py"), "close"], env={**world["env"], "HOME": str(world["home"])},
                   check=True, capture_output=True)
    p = _pcrun(world, "--priority", "merge", "--deadline", "100")
    assert p.returncode == 69 and "PC-RUN 인프라 실패 — PC 자리 없음" in p.stdout
    assert _rows()[-1]["state"] == "failed" and "pc-a closed" in _rows()[-1]["note"]

def test_seed_lands_in_the_inbox_survives_runs_and_its_absence_stops_the_push(world):
    """`bin/pc seed` 가 HEAD 를 씨앗 ref 로 심었고, 실행 뒤 작업 저장소에도 씨앗이 온다. 받는 저장소의 ref 가 모두
    사라지거나 이 머신에 없는 커밋만 가리키면 push 없이 그 PC 를 뺀다(머지는 인프라 69) — 까닭에 심는 명령이 붙는다."""
    inbox = world["home"] / ".local/share/watchdog-pc/demo.git"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=world["repo"], capture_output=True, text=True).stdout.strip()
    git = lambda *a, **k: subprocess.run(["git", "-C", str(inbox), *a], capture_output=True, text=True, **k).stdout.strip()
    assert git("rev-parse", "refs/pcrun/keep/head") == head
    assert git("config", "--get", "receive.autogc") == "false"
    p = _pcrun(world, "--priority", "batch", "--deadline", "100")
    assert p.returncode == 0, p.stdout + p.stderr
    work = world["home"] / ".local/share/watchdog-pc/repo/demo"
    assert subprocess.run(["git", "-C", str(work), "rev-parse", "refs/pcrun/keep/head"], capture_output=True,
                          text=True).stdout.strip() == head
    for ref in git("for-each-ref", "--format=%(refname)", "refs/pcrun/").splitlines():
        git("update-ref", "-d", ref)
    p = _pcrun(world, "--priority", "merge", "--deadline", "100")
    assert p.returncode == 69 and "PC-RUN pc-a 씨앗 없음 — " in p.stdout and "/pc seed pc-a" in p.stdout
    assert git("for-each-ref", "refs/pcrun/run/") == ""                                  # push 하지 않았다
    assert "pc-a 씨앗 없음" in _rows()[-1]["note"]
    # 이 머신에는 없는 커밋(지운 브랜치가 prune 된 꼴)을 씨앗으로 — 씨앗은 있어도 push 가 저장소 전체라 보내지 않는다
    tree = git("hash-object", "-t", "tree", "-w", "--stdin", input="")
    gone = git("commit-tree", tree, "-m", "pruned on the tower",
               env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@t"})
    git("update-ref", "refs/pcrun/keep/head", gone)
    p = _pcrun(world, "--priority", "merge", "--deadline", "100")
    assert p.returncode == 69 and "PC-RUN pc-a 씨앗이 이 머신에 없는 커밋이다 — " in p.stdout
    assert git("for-each-ref", "refs/pcrun/run/") == ""


def test_live_kind_brings_its_captures_back(world, tmp_path):
    p = subprocess.run([sys.executable, CLI, "demo-live", "--out", str(tmp_path / "caps")], cwd=world["repo"],
                       env=world["env"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "live ran" in p.stdout and (tmp_path / "caps" / "shots" / "a.txt").read_text() == "cap\n"


def test_merge_usage_error_is_69_and_session_usage_is_2(world):
    p = subprocess.run([sys.executable, CLI, "no-such-kind", "--priority", "merge"],
                       cwd=world["repo"], env=world["env"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 69
    p = subprocess.run([sys.executable, CLI, "no-such-kind"],
                       cwd=world["repo"], env=world["env"], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2


# 묻는 간격만 줄여 진짜 `bin/pc-run` 을 띄운다 — 10초 간격이면 셋이 차례로 도는 데 1분이 든다.
FAST_CLI = """import runpy, sys
sys.path.insert(0, sys.argv.pop(1))
import pcrun
pcrun.POLL_S = 0.5
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_two_heavy_runs_never_overlap_on_one_pc(world, tmp_path):
    """한 줄(설정 `line.on`, 이슈 #20701) — 자리가 셋인 PC 하나에 함께 띄운 세 실행이 하나씩 돈다."""
    c = tracker.connect()
    tracker.setting_set(c, "line.on", "1")
    c.close()
    times = tmp_path / "times"
    _exe(world["repo"] / "bin" / "job", f"#!/bin/sh\nb=$(date +%s.%N)\nsleep 1\necho \"$b $(date +%s.%N)\" >> {times}\n")
    ps = [subprocess.Popen([sys.executable, "-c", FAST_CLI, WD, CLI, "demo-test", "--priority", who], cwd=world["repo"],
                           env=world["env"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
          for who in ("session", "batch", "merge")]
    try:
        outs = [p.communicate(timeout=100)[0] for p in ps]
    finally:
        for p in ps:
            p.kill()
    assert [p.returncode for p in ps] == [0, 0, 0], "\n----\n".join(outs)
    spans = sorted(tuple(map(float, ln.split())) for ln in times.read_text().splitlines())
    assert len(spans) == 3 and all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), spans
    assert sum("PC-RUN 줄에서 기다린다 — 앞에 " in o for o in outs) >= 2, "\n----\n".join(outs)
    rows = _rows()
    assert [(r["pc"], r["state"], r["rc"]) for r in rows] == [("pc-a", "done", 0)] * 3 and all(r["called"] for r in rows)


# ── 단위(콘솔·ssh 없이) ─────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _keep_sigterm():
    """`mod.main` 을 프로세스 안에서 부르면 pc-run 의 SIGTERM 처리기가 pytest 에 남는다 — 시험마다 되돌린다."""
    before = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, before)


def _load_cli():
    loader = importlib.machinery.SourceFileLoader("pc_run_cli", CLI)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_cli_is_executable():
    """머지 워커는 실행 비트(X_OK)로 원격 길을 켠다 — 755 로 커밋돼야 한다."""
    assert os.access(CLI, os.X_OK)


@pytest.mark.parametrize("low_prio, want", [(True, ["PREFIX", "nice", "bin/job", "a"]), (False, ["bin/job", "a"])])
def test_local_adds_the_low_prio_prefix_only_for_tower_runs(monkeypatch, low_prio, want):
    mod = _load_cli()
    seen = []

    class FakeProc:
        pid = 4242

        def __init__(self, argv, **kw):
            seen.append((argv, kw))

        def wait(self):
            return 3

    monkeypatch.setattr(mod.claude_run, "low_prio_prefix", lambda: ["PREFIX", "nice"])
    monkeypatch.setattr(mod.subprocess, "Popen", FakeProc)
    assert mod.local(["bin/job", "a"], "/w", {"K": "v"}, low_prio=low_prio) == 3
    argv, kw = seen[0]
    assert argv == want
    assert kw["cwd"] == "/w" and kw["env"] == {"K": "v"} and kw["start_new_session"] is True


def test_local_stops_the_child_group_when_interrupted(monkeypatch):
    """끊기면(SIGTERM 이 바꾼 SystemExit) 자식 프로세스 그룹에 SIGTERM 을 넘기고 다시 던진다."""
    mod = _load_cli()
    sent = []

    class FakeProc:
        pid = 4242

        def __init__(self, argv, **kw):
            self.calls = 0

        def wait(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise SystemExit(69)
            return -15

    monkeypatch.setattr(mod.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(mod.os, "killpg", lambda pgid, sig: sent.append((pgid, sig)))
    with pytest.raises(SystemExit):
        mod.local(["bin/job"], "/w", {}, low_prio=False)
    assert sent == [(4242, mod.signal.SIGTERM)]


@pytest.mark.parametrize("name", ["", "pc-b"])
def test_api_says_which_pc_it_is_and_keeps_the_name_refusal_apart(monkeypatch, name):
    mod = _load_cli()
    import owner, pcrun
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(owner, "pc_name", lambda: name)
    sent = []

    def refuse(who, path, *, headers, **kw):
        sent.append({**config.cli_src_headers(who), **headers}[config.PC_HEADER])
        raise urllib.error.HTTPError(path, 400, "x", {}, io.BytesIO(json.dumps({"error": "이름", "no_name": True}).encode()))
    monkeypatch.setattr(mod.config, "cli_request", refuse)
    with pytest.raises(pcrun.NoName, match="이름") as got:      # `ApiDown` 이면 pc-run 이 원장 없이 여기서 돌린다
        mod.make_api(("t", "http://127.0.0.1:1"))("list", {})
    assert not isinstance(got.value, pcrun.ApiDown) and sent == [name or "?"]


def test_api_looks_the_token_up_every_time(monkeypatch):
    """실행이 도는 사이에 토큰 파일이 바뀐다(이슈 #20757) — 끝난 뒤의 보고가 옛 값으로 가면 머지가 기반 실패로 읽는다."""
    mod, sent, now = _load_cli(), [], ["one"]
    monkeypatch.setattr(mod.config, "cli_token", lambda: (now[0], "http://127.0.0.1:1"))
    monkeypatch.setattr(mod.config, "cli_request", lambda *a, resolved, **kw: sent.append(resolved[0]) or io.BytesIO(b"{}"))
    api = mod.make_api()
    api("run-begin", {})
    now[0] = "two"
    api("run-update", {})
    assert sent == ["one", "two"]


def test_api_folds_every_failure_into_api_down(monkeypatch):
    mod = _load_cli()
    import pcrun
    api = mod.make_api(("", "http://127.0.0.1:1"))
    with pytest.raises(pcrun.ApiDown, match="토큰"):
        api("list", {})

    def boom(*a, **kw):
        raise OSError("refused")
    monkeypatch.setattr(mod.config, "cli_request", boom)
    with pytest.raises(pcrun.ApiDown, match="refused"):
        mod.make_api(("t", "http://127.0.0.1:1"))("list", {})


def test_args_split_at_double_dash_and_wait_is_accepted():
    mod = _load_cli()
    o = mod.parse(["demo", "--priority", "merge", "--wait", "--deadline", "100", "--pc", "pc-a", "--label", "x",
                   "--", "--deadline", "7"])
    assert (o.kind, o.priority, o.deadline, o.pick, o.label, o.extra) == ("demo", "merge", 100, "pc-a", "x",
                                                                          ["--deadline", "7"])


def test_ref_is_parsed_into_opts():
    mod = _load_cli()
    assert mod.parse(["demo", "--ref", "abc1234"]).ref == "abc1234"
    assert mod.parse(["demo"]).ref == ""


def test_late_ref_and_only_here_are_parsed_into_opts(monkeypatch, tmp_path):
    mod = _load_cli()
    monkeypatch.chdir(tmp_path)
    o = mod.parse(["demo", "--ref-late", "refs/heads/develop", "--pin", "o/pin-sha", "--only-here", "--", "--x"])
    assert (o.ref_late, o.pin, o.only_here, o.ref, o.extra) == ("refs/heads/develop", str(tmp_path / "o/pin-sha"), True, "", ["--x"])
    o = mod.parse(["demo"])
    assert (o.ref_late, o.pin, o.only_here) == ("", "", False)


@pytest.mark.parametrize("argv", [["--ref-late", "refs/heads/main"], ["--pin", "p"], ["--ref", "abc1234", "--pin", "p"],
                                  ["--ref", "abc1234", "--ref-late", "refs/heads/main", "--pin", "p"],
                                  *(["--ref-late", bad, "--pin", "p"] for bad in ("main", "refs/tags/v1", "refs/heads/", "refs/heads/a~1", "refs/heads/a b"))])
def test_late_ref_goes_only_with_a_pin_and_a_branch(argv, capsys):
    mod = _load_cli()
    assert mod.main(["pc-run", "demo", *argv]) == 2 and mod.main(["pc-run", "demo", "--priority", "merge", *argv]) == 69
    assert "PC-RUN 사용법 — --" in capsys.readouterr().out


@pytest.mark.parametrize("argv, rc", [(["--priority", "merge"], 69), (["demo", "--priority=merge", "--bogus"], 69),
                                      (["demo", "--bogus"], 2), (["demo", "--deadline", "x"], 2),
                                      (["demo", "--ref", "nothex!"], 2), (["demo", "--priority", "merge", "--ref", "ab"], 69)])
def test_bad_args_are_usage_and_merge_usage_is_69(argv, rc, capsys):
    mod = _load_cli()
    assert mod.main(["pc-run", *argv]) == rc
    assert "PC-RUN" in capsys.readouterr().out


@pytest.mark.parametrize("priority", ["merge", "batch", "session"])
def test_unexpected_exception_is_infra_69_with_traceback(monkeypatch, capsys, priority):
    """도구 안의 예외(버그·Popen 의 OSError 등)는 rc 1(머지의 빨강)이 아니라 69 기반 실패다 — 우선순위와 상관없이."""
    mod = _load_cli()

    def boom(*a, **kw):
        raise RuntimeError("bug")
    monkeypatch.setattr(mod.pcrun, "run", boom)
    assert mod.main(["pc-run", "demo", "--priority", priority]) == 69
    got = capsys.readouterr()
    assert "PC-RUN 인프라 실패 — 예기치 못한 오류 — RuntimeError: bug" in got.out
    assert "Traceback" in got.err
