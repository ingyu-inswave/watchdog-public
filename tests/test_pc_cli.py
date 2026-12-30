import json, os, subprocess, sys
import pytest
import config, console, pcs, pcagent
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "pc-cli-token"
FORM = {"name": "pc-a", "ssh": "user@pc-a.example", "slots": "2", "jobs": "run", "session_slots": "0",
        "on_mode": "always", "rank": "2", "only_on_net": "", "wd_dir": ""}
STAT = {"ok": True, "version": pcagent.AGENT_VERSION, "at": 1.0, "nproc": 8, "load": [0.1, 0.2, 0.3],
        "mem": {"total": 16 << 30, "avail": 8 << 30}, "psi": {"cpu": None, "memory": None},
        "home": {"path": "/h", "free": 100 << 30, "size": 200 << 30}, "mains": None, "addrs": [], "accepting": True, "python": "3.14.4"}
PROBE = {"ok": True, "version": pcagent.AGENT_VERSION, "python": "3.14.4", "python_ok": True, "git": "/usr/bin/git",
         "claude": "", "token": {"exists": False, "mode": ""}, "api_key_env": False, "console": None,
         "user_manager": True}

@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(pcs.SAMPLER, "kick", lambda name=None: None)
    with LiveConsole() as c:
        assert c.post("/settings/pc/add", FORM, token=TOKEN)[0] == 303
        yield c

def fake_ssh(tmp_path, answers):
    """마지막 인자(원격 명령) 첫 낱말로 답을 고른다."""
    p = tmp_path / "ssh"
    p.write_text("#!/usr/bin/env python3\nimport json, sys\nA = json.loads(" + repr(json.dumps(answers))
                 + ")\nw = sys.argv[-1].split()[0]\na = A.get(w)\nif a is None:\n"
                 "    sys.stderr.write('user@pc-a.example: Permission denied (publickey).\\n'); sys.exit(255)\n"
                 "print(json.dumps(a))\n")
    p.chmod(0o755)
    key = tmp_path / "id"; key.write_text("k"); (tmp_path / "id.pub").write_text("ssh-ed25519 AAAAtest watchdog-pc\n")
    return {"WATCHDOG_PC_SSH": str(p), "WATCHDOG_PC_KEY": str(key)}

def run_pc(lc, *args, env=None, cwd=WD):
    e = {**os.environ, "WATCHDOG_OPS": lc.base, "WATCHDOG_TOKEN": TOKEN, **(env or {})}
    return subprocess.run([sys.executable, os.path.join(WD, "bin", "pc"), *args], env=e, cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)

def test_list_prints_reason(lc):
    p = run_pc(lc)
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines()[0] == "PC 1대 — 일을 받는 PC 0 · 비어 있는 PC 0"
    assert "pc-a  안 받는다 — 아직 안 쟀다" in p.stdout

def test_off_on(lc):
    p = run_pc(lc, "off", "pc-a", "--for", "until_on")
    assert p.returncode == 0 and "다시 켤 때까지" in p.stdout
    assert "빼 둠" in run_pc(lc).stdout
    assert run_pc(lc, "on", "pc-a").returncode == 0 and "빼 둠" not in run_pc(lc).stdout
    assert run_pc(lc, "off", "nope", "--for", "3h").returncode == 1
    assert run_pc(lc, "off", "pc-a", "--for", "8d").returncode == 1

def test_check_green(lc, tmp_path):
    p = run_pc(lc, "check", "pc-a", env=fake_ssh(tmp_path, {"stat": STAT, "probe": PROBE}))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "✘" not in p.stdout and "✔ 사용자 매니저" in p.stdout

def test_check_auth_failure_prints_install_commands(lc, tmp_path):
    p = run_pc(lc, "check", "pc-a", env=fake_ssh(tmp_path, {}))
    assert p.returncode == 1
    assert 'command="python3 ~/.local/share/watchdog-pc/pcagent.py",restrict,port-forwarding,permitlisten="127.0.0.1:1" ssh-ed25519 AAAAtest watchdog-pc' in p.stdout
    assert "&& scp " in p.stdout and "pcagent.py user@pc-a.example:.local/share/watchdog-pc/pcagent.py" in p.stdout

def _session(probe=None, stat=None, **row):
    row = {**FORM, "jobs": "session", "slots": 2, "session_slots": 2, "only_on_power": 0, "rank": 2, **row}
    return pcs.check_items(row, pcs.Reply("ok", dict(STAT, **(stat or {})), ""), {**PROBE, "claude": "/opt/x/bin/claude", **(probe or {})}, key_path="/k", pub_key="PUB", wd_dir="/wd")

def test_a_session_pc_is_not_asked_for_what_no_session_reads():
    """토큰 파일, API 열쇠, 관제소의 곧은 주소는 세션이 안 쓴다(이슈 #20676)."""
    items = _session({"token": {"exists": False, "mode": ""}, "api_key_env": True, "console": {"ok": False, "err": "CERTIFICATE_VERIFY_FAILED"}})
    assert {i["level"] for i in items} == {"ok"} and not any(w in "\n".join(pcs.item_lines(items)) for w in ("claude-token", "ANTHROPIC", "CERTIFICATE"))

def test_front_items_carry_a_key_and_at_most_one_command():
    items = _session({"claude": "", "python": "3.12.3", "user_manager": False}, {"mains": False}, only_on_power=1)
    got = {i["key"]: (i["level"], i["cmd"], i["on"]) for i in items if i["level"] != "ok"}
    assert got == {"power": ("block", "", ""), "claude": ("block", "", ""), "python-old": ("notice", "", ""),
                   "user-manager": ("block", "sudo loginctl enable-linger user", "pc-a")}
    assert len({i["key"] for i in items}) == len(items)
    assert not any(i["key"] == "python-old" for i in _session())                 # 3.14.4
    lines, ok = _check(dict(PROBE, python="3.12.3"))
    assert ok and not any("3.14" in x for x in lines)                            # 무거운 실행만 받는 PC 의 일이 아니다

def test_a_key_the_pc_refuses_is_one_command_to_copy():
    row = {**FORM, "slots": 2}
    for kind, key in (("auth", "key-line"), ("agent", "agent"), ("nokey", "hub-key"), ("conn", "reach"), ("hostkey", "host-key")):
        bad = [i for i in pcs.check_items(row, pcs.Reply(kind, None, "x"), None, key_path="/k", pub_key="ssh-ed25519 AAAA c", wd_dir="/wd") if i["level"] == "block"]
        assert [i["key"] for i in bad] == [key] and (kind == "conn") == (not bad[0]["cmd"]) and "\n" not in bad[0]["cmd"]
        assert not bad[0]["cmd"] or bad[0]["on"] == pcs.HUB
    bad = pcs.check_items(row, pcs.Reply("auth", None, ""), None, key_path="/k", pub_key="<공개 키>", wd_dir="/wd")[-1]
    assert bad["key"] == "hub-key" and bad["cmd"] == "ssh-keygen -y -f /k > /k.pub"


@pytest.mark.parametrize("there", [None, "", "one", "one\n", "bare", "bare\n"])
def test_the_key_line_goes_in_whole_and_once(tmp_path, there):
    """사람이 그대로 치는 명령이다. 끝에 줄바꿈이 없는 파일의 마지막 열쇠를 깨뜨리거나, 두 번 쳐서 두 줄이 되면 안 된다."""
    home, bin_ = tmp_path / "far", tmp_path / "bin"
    home.mkdir()
    bin_.mkdir()

    def key(name, note):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", note, "-f", str(tmp_path / name)], check=True)
        return (tmp_path / f"{name}.pub").read_text().strip()
    hub, mine = key("hub", "hub"), key("mine", "me")
    at = home / ".ssh" / "authorized_keys"
    if there is not None:
        at.parent.mkdir(mode=0o755)
        at.write_text(there.replace("one", mine).replace("bare", mine.rsplit(" ", 1)[0]))
        at.chmod(0o664)
    (bin_ / "ssh").write_text(f'#!/bin/sh\nshift\nHOME={home} exec sh -c "$*"\n')          # 원격 셸이 받은 글을 그대로 푼다
    (bin_ / "scp").write_text("#!/bin/sh\nexit 0\n")
    for p in bin_.iterdir():
        p.chmod(0o755)
    cmd = pcs.check_items({**FORM, "slots": 2}, pcs.Reply("auth", None, ""), None, key_path="/k", pub_key=hub, wd_dir="/wd")[-1]["cmd"]
    assert "\n" not in cmd
    for _ in range(2):
        subprocess.run(["bash", "-c", cmd], env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}, check=True, timeout=20)
    seen = subprocess.run(["ssh-keygen", "-l", "-f", str(at)], capture_output=True, text=True, check=True).stdout.splitlines()
    prints = [subprocess.run(["ssh-keygen", "-l", "-f", str(tmp_path / f"{n}.pub")], capture_output=True, text=True, check=True).stdout.split()[1] for n in ("mine", "hub")]
    assert [ln.split()[1] for ln in seen] == (prints if there else prints[1:])
    assert at.read_text().splitlines().count(pcs._key_line(hub)) == 1
    assert (at.stat().st_mode & 0o777, at.parent.stat().st_mode & 0o777) == (0o600, 0o700)

def test_integer_stat_stays_integer():
    s = pcs.normalize(STAT)
    assert type(s["nproc"]) is int and type(s["mem_total"]) is int

@pytest.mark.parametrize("slots, said", [(0, True), (1, False), (3, False)])
def test_check_says_when_the_pc_does_not_take_heavy_tests(slots, said):
    row = {**FORM, "slots": slots, "session_slots": 0, "only_on_power": 0, "rank": 2}
    lines, ok = pcs.check_report(row, pcs.Reply("ok", STAT, ""), dict(PROBE), key_path="/k", pub_key="PUB", wd_dir="/wd")
    assert ok and any(x.startswith("· 무거운 시험을 안 받게 두었다") for x in lines) == said and not any("자리" in x for x in lines)

def test_unreachable_console_is_rc2(tmp_path):
    e = {**os.environ, "WATCHDOG_OPS": "https://127.0.0.1:9", "WATCHDOG_TOKEN": TOKEN}
    p = subprocess.run([sys.executable, os.path.join(WD, "bin", "pc")], env=e, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2

def test_list_lines_taking_and_empty():
    assert pcs.list_lines([], 0.0) == ["등록한 PC 가 없다 — 설정 화면 「PC」 카드에서 더한다"]
    sample = pcs.normalize(dict(STAT, load=[0.1, 0.2, 1.6]))
    board = [{"name": "pc-a", "jobs": "run", "slots": 2, "free": 1, "takes": True, "reasons": [], "sample": sample},
             {"name": "pc-b", "jobs": "session", "slots": 2, "free": 0, "takes": False, "sample": None,
              "reasons": [{"code": "off", "text": "빼 둠 — 다시 켤 때까지"}, {"code": "unseen", "text": "아직 안 쟀다"}]}]
    assert pcs.list_lines(board, 0.0) == [
        "PC 2대 — 일을 받는 PC 1 · 비어 있는 PC 1",
        "pc-a  받는다  비었다 · 부하 0.20/코어 · 메모리 50%  무거운 실행만",
        "pc-b  안 받는다 — 빼 둠 — 다시 켤 때까지 · 아직 안 쟀다  무거운 실행만(「세션까지」는 아직 안 된다)"]
    board[1]["session_up"] = True                                     # 작업자로 이어진 PC 면 저절로 풀린다
    assert pcs.list_lines(board, 0.0)[2].endswith("아직 안 쟀다  세션까지")

def test_list_lines_say_running_and_not_taking_heavy_tests():
    sample = pcs.normalize(dict(STAT, load=[0.1, 0.2, 1.6]))
    board = [{"name": "pc-a", "jobs": "run", "slots": 2, "free": 0, "takes": True, "reasons": [], "sample": sample,
              "runs": [{"id": 1}]}]
    assert pcs.list_lines(board, 0.0)[1] == "pc-a  받는다  도는 중 · 부하 0.20/코어 · 메모리 50%  무거운 실행만"
    board[0].update(slots=0, runs=[])
    assert pcs.list_lines(board, 0.0)[1].startswith("pc-a  받는다  무거운 시험은 안 받는다 · ")

def _rep(row, reply):
    return pcs.check_report(row, reply, None, key_path="/opt/k", pub_key="ssh-ed25519 AAAA", wd_dir="/opt/wd")[0]


def test_check_failures_carry_a_next_step():
    row = {"name": "pc-a", "ssh": "user@pc-a.example", "slots": 2, "jobs": "run", "only_on_power": 1,
           "only_on_net": "192.0.2.0/24"}
    lines = _rep(row, pcs.Reply("conn", None, "No route to host"))
    assert lines[-1] == "  → PC 가 켜졌는지와 망을 본다 — 켠 뒤 bin/pc check pc-a"
    lines = _rep(row, pcs.Reply("resolve", None, "ssh: Could not resolve hostname pc-a.example: Name or service not known"))
    assert "getent hosts pc-a.example" in lines[-1] and lines[-1].endswith("bin/pc check pc-a")      # 이름 문제면 PC 를 켜라고 하지 않는다
    st = {**STAT, "mains": False, "addrs": ["198.51.100.7"]}
    lines = _rep(row, pcs.Reply("ok", st, ""))
    i = next(i for i, ln in enumerate(lines) if ln.startswith("✘ 전원에 안 꽂혔다"))
    assert lines[i + 1] == "  → 전원을 꽂는다 — 늘 받게 하려면 설정 › PC 에서 「전원에 꽂혔을 때만」을 끈다"
    j = next(i for i, ln in enumerate(lines) if ln.startswith("✘ 사내망 밖이다"))
    assert lines[j + 1] == "  → 사내망에 붙인다 — 늘 받게 하려면 설정 › PC 에서 사내망 대역을 비운다"


@pytest.mark.parametrize("ssh, user", [("user@pc-a.example", "user"), ("pc-a.example", "$USER")])
def test_check_without_user_manager_prints_linger(ssh, user):
    row = {**FORM, "ssh": ssh, "slots": 2, "session_slots": 0, "only_on_power": 0, "rank": 2}
    lines, ok = pcs.check_report(row, pcs.Reply("ok", STAT, ""), dict(PROBE, user_manager=False), key_path="/k",
                                 pub_key="PUB", wd_dir="/wd")
    i = lines.index("✘ 이 PC 의 사용자 매니저가 없다 — 로그아웃한 뒤에도 돌게 한다")
    assert lines[i + 1] == f"  $ sudo loginctl enable-linger {user}" and not ok


# ── 씨앗(판 4) ──────────────────────────────────────────────────────────────

@pytest.fixture
def demo_repo(tmp_path, monkeypatch):
    """등록 저장소 `demo` 의 체크아웃 — 콘솔이 `list` 의 `root` 로 그 키를 돌려준다."""
    r = tmp_path / "demo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(r)})
    return r


@pytest.mark.parametrize("seed,rc,want", [
    ({"ok": True, "has": True}, 0, ["✔ 씨앗 demo"]),
    ({"ok": True, "has": False}, 1, ["✘ 씨앗이 없다(demo)", "/pc seed pc-a"]),
    ({"ok": False, "code": "bad-request", "reason": "모르는 동사: seed-has"}, 1,
     ["✘ PC 쪽 프로그램이 씨앗 묻기(seed-has)를 모른다", "$ scp "]),
])
def test_check_reports_the_seed_of_the_repo_it_is_called_in(lc, tmp_path, demo_repo, seed, rc, want):
    p = run_pc(lc, "check", "pc-a", env=fake_ssh(tmp_path, {"stat": STAT, "probe": PROBE, "seed-has": seed}),
               cwd=demo_repo)
    assert p.returncode == rc, p.stdout + p.stderr
    assert all(w in p.stdout for w in want), p.stdout


def test_check_seed_line_uses_the_commits_this_machine_has(lc, tmp_path, demo_repo):
    """`pc-run` 과 같은 잣대 — 받은 커밋 가운데 이 저장소에 있는 것이 없으면 ✘ 와 심는 명령이다."""
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "c"], cwd=demo_repo, env={**os.environ, **env}, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=demo_repo, capture_output=True, text=True).stdout.strip()
    p = run_pc(lc, "check", "pc-a", cwd=demo_repo, env=fake_ssh(tmp_path, {
        "stat": STAT, "probe": PROBE, "seed-has": {"ok": True, "has": False, "shas": ["9" * 40, head]}}))
    assert p.returncode == 0 and "✔ 씨앗 demo — 실행 ref 로" in p.stdout, p.stdout + p.stderr
    p = run_pc(lc, "check", "pc-a", cwd=demo_repo, env=fake_ssh(tmp_path, {
        "stat": STAT, "probe": PROBE, "seed-has": {"ok": True, "has": True, "shas": ["9" * 40]}}))
    assert p.returncode == 1 and f"✘ {pcs.SEED_FOREIGN}(demo)" in p.stdout and "/pc seed pc-a" in p.stdout


def test_check_outside_a_registered_repo_does_not_ask_for_the_seed(lc, tmp_path):
    p = run_pc(lc, "check", "pc-a", env=fake_ssh(tmp_path, {"stat": STAT, "probe": PROBE}), cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "씨앗 — 지금 자리가 등록 저장소가 아니라 안 봤다" in p.stdout


def test_seed_refuses_outside_a_checkout_an_unknown_pc_and_an_unregistered_repo(lc, tmp_path, demo_repo):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert run_pc(lc, "seed", "pc-a", cwd=plain).returncode == 2
    assert run_pc(lc, "seed", "nope", cwd=demo_repo).returncode == 1
    other = tmp_path / "other"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    p = run_pc(lc, "seed", "pc-a", cwd=other)
    assert p.returncode == 1 and "등록 안 된 저장소다" in p.stderr


def test_seed_report_is_pure_and_skips_this_machine():
    row = {"name": "pc-a", "ssh": "user@pc-a.example"}
    rep = lambda reply, repo="demo", present=None: pcs.seed_report(row, repo, reply, present=present, wd_dir="/wd",
                                                                    cli_bin="/b")
    assert pcs.seed_report({"name": "t", "ssh": "local"}, "demo", None, wd_dir="/wd", cli_bin="/b") == ([], True)
    assert rep(None, repo="")[1] is True
    assert rep(pcs.Reply("ok", {"ok": True, "has": False}, "")) == (
        ["✘ 씨앗이 없다(demo) — 심기 전에는 pc-run 이 이 PC 로 보내지 않는다", "  $ /b/pc seed pc-a"], False)
    assert rep(pcs.Reply("conn", None, "No route to host")) == (["✘ 씨앗을 못 물었다 — conn No route to host"], False)
    assert rep(pcs.Reply("agent", {"ok": False, "code": "error", "reason": "씨앗 ref 를 못 읽었다: x"}, "")) == (
        ["✘ 씨앗을 못 물었다 — error 씨앗 ref 를 못 읽었다: x"], False)
    shas = {"ok": True, "has": True, "shas": ["a" * 40]}
    assert rep(pcs.Reply("ok", shas, ""), present={"a" * 40}) == (["✔ 씨앗 demo"], True)
    assert rep(pcs.Reply("ok", shas, ""), present=set())[0][0].startswith(f"✘ {pcs.SEED_FOREIGN}(demo)")
    assert rep(pcs.Reply("ok", shas, ""), present=None) == (["✘ 씨앗을 이 머신의 저장소와 못 대조했다(demo)"], False)


LIVE_OK = {"node": {"path": "/usr/bin/node", "version": "22.22.1"},
           "playwright": {"path": "/opt/pw", "version": "1.59.1", "shell_rev": "1217", "shell": True,
                          "full_rev": "1217", "full": False}, "openssl": "/usr/bin/openssl", "chrome": ""}

def _check(probe, stat=STAT, ssh="user@pc-a.example"):
    row = {**FORM, "ssh": ssh, "slots": 2, "session_slots": 0, "only_on_power": 0, "rank": 2}
    return pcs.check_report(row, pcs.Reply("ok", stat, ""), probe, key_path="/k", pub_key="PUB", wd_dir="/wd")

def test_live_lines_are_informational():
    lines, ok = _check(dict(PROBE, live=LIVE_OK))
    assert ok and "✔ Playwright 1.59.1 (/opt/pw)" in lines and "✔ Chromium headless shell 1217" in lines
    assert "· Google Chrome 이 없다 — channel chrome 하네스(8개)는 타워에서" in lines
    none = {"node": None, "playwright": None, "openssl": "", "chrome": ""}
    lines, ok = _check(dict(PROBE, live=none))
    assert ok and "· Playwright 가 없다 — live 와 전체 시험은 이 PC 로 안 간다" in lines
    assert any("npm install --prefix ~/.local/share/watchdog-pc/node playwright@1.59.1" in x for x in lines)
    assert not any("install --only-shell" in x for x in lines)
    assert not any("Playwright" in x for x in _check(dict(PROBE, live=none), ssh="local")[0])

def test_live_lines_name_the_missing_full_chromium():
    """headless shell 만 있으면 전체 시험의 되살아난 화면 시험이 그 PC 에서 진다(이슈 #20785, lg)."""
    said = lambda full, shell=True: [x for x in _check(dict(PROBE, live=dict(LIVE_OK, playwright=dict(LIVE_OK["playwright"], full=full, shell=shell))))[0]
                                     if "전체 Chromium" in x or "--no-shell chromium" in x]
    assert len(said(False)) == 2 and said(True) == [] and said(False, shell=False) == []      # headless shell 이 없으면 그 줄이 먼저다


def test_version_two_copy_asks_for_a_new_copy():
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=2))
    assert not ok and f"✘ PC 쪽 프로그램 판이 낮다(2 < {pcs.AGENT_MIN}) — 다시 복사한다" in lines and any("$ scp " in x for x in lines)

def test_agent_version_four_carries_java_and_the_pc_name():
    assert pcs.AGENT_MIN == 4                  # java 낱말과 PC 이름 표지는 판 4 부터 — 3 이하 PC 는 복사부터

def test_version_four_copy_works_but_says_the_perf_values_need_five():
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=4))
    assert ok and not any(x.startswith("✘") for x in lines)
    note = "✔ PC 쪽 프로그램 판 4 — 성능 탭의 CPU·프로세스 값은 판 5 부터다. 다시 복사하면 나온다"
    assert note in lines and any("$ scp " in x for x in lines)
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=pcagent.AGENT_VERSION))
    assert ok and f"✔ PC 쪽 프로그램 판 {pcagent.AGENT_VERSION}" in lines and not any("판 5 부터다" in x for x in lines)

def test_version_five_copy_works_but_says_the_console_copy_needs_six():
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=5))
    assert ok and "✔ PC 쪽 프로그램 판 5 — 관제소의 사본은 판 6 부터 받는다. 사본을 둘 PC 면 다시 복사한다" in lines
    assert any("$ scp " in x for x in lines) and not any("성능 탭" in x for x in lines)

@pytest.mark.parametrize("version", [4, 5, 6])
def test_old_copy_is_not_stopped_but_says_heavy_tests_need_eight(version):
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=version))
    assert ok and not any(x.startswith("✘") for x in lines)
    assert "· 무거운 시험은 판 8 부터 받는다 — 다시 복사할 때까지 이 PC 로 안 간다" in lines
    assert sum("$ scp " in x for x in lines) == 1


def test_current_copy_says_nothing_about_the_line():
    lines, ok = _check(dict(PROBE), stat=dict(STAT, version=pcagent.AGENT_VERSION))
    assert ok and not any("줄로" in x for x in lines) and not any("$ scp " in x for x in lines)


def test_java_line_is_informational_and_names_what_it_gates():
    ok_java = {"path": "/usr/bin/java", "version": "17.0"}
    lines, ok = _check(dict(PROBE, java=ok_java))
    assert ok and "✔ Java 17.0 (/usr/bin/java)" in lines
    lines, ok = _check(dict(PROBE, java=None))
    assert ok and "· PATH 에 Java 가 없다 — java>=N 을 요구하면서 JAVA_HOME 을 안 주는 종류는 이 PC 로 안 간다" in lines
    lines, ok = _check(dict(PROBE, java={"path": "/usr/bin/java", "version": None}))
    assert ok and "· PATH 의 Java 판을 못 읽었다(/usr/bin/java) — java>=N 을 요구하면서 JAVA_HOME 을 안 주는 종류는 이 PC 로 안 간다" in lines
    assert not any("None" in x for x in lines)
    assert not any("Java" in x for x in _check(dict(PROBE))[0])                  # 옛 프로그램은 칸이 없다
    assert not any("Java" in x for x in _check(dict(PROBE, java=ok_java), ssh="local")[0])


def test_check_says_which_kinds_the_site_values_let_through():
    kinds = {"fast": {"env": {"JAVA_HOME": "site:java", "D": "sync:d"}}, "night": {"env": {"JAVA_HOME": "site:java", "S": "site:sock"}},
             "plain": {"env": {"A": "sync:a"}}}
    table = {"java": "/opt/jdk", "sock": "unix:///s", "pc-a": {"java": "/srv/jdk", "sock": ""}}
    assert pcs.kind_lines(kinds, table, "pc-a") == [
        "✔ 종류 fast 의 사이트 값이 있다 — JAVA_HOME /srv/jdk",
        "· 종류 night 는 이 PC 로 안 보낸다 — 사이트 설정 [pcrun.env.pc-a] 에 쓸 값이 없다: sock"]
    assert pcs.kind_lines(kinds, table, "pc-b")[1] == "✔ 종류 night 의 사이트 값이 있다 — JAVA_HOME /opt/jdk"


def test_live_node_line_needs_version_22_or_newer():
    for node in ({"path": "/usr/bin/node", "version": "18.19.0"}, {"path": "/usr/bin/node", "version": None}, None):
        lines, ok = _check(dict(PROBE, live=dict(LIVE_OK, node=node)))
        assert ok and "· Node 22 이상이 없다 — live 와 전체 시험은 이 PC 로 안 간다" in lines
        assert not any(x.startswith("✔ Node") for x in lines)
    assert "✔ Node 22.22.1" in _check(dict(PROBE, live=LIVE_OK))[0]

def test_live_lines_never_print_none_for_unknown_versions():
    pw = {"path": "/opt/pw", "version": None, "shell_rev": None, "shell": False, "full_rev": None, "full": False}
    lines, ok = _check(dict(PROBE, live=dict(LIVE_OK, playwright=pw)))
    assert ok and not any("None" in x for x in lines)
    assert "· Playwright 판을 못 읽었다(/opt/pw) — live 와 전체 시험은 이 PC 로 안 간다" in lines     # PC 쪽도 판 없음은 거절한다
    assert "· Chromium headless shell 가 없다 — live 와 전체 시험은 이 PC 로 안 간다" in lines
    assert any("install --only-shell chromium" in x for x in lines)
    assert any("PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64" in x for x in lines)   # Ubuntu 26.04 PC 의 길
    assert not any(x.startswith("✔ Playwright") for x in lines)

@pytest.mark.parametrize("ver, takes", [("1.40.0", False), ("1.58.9", False), ("1.59.0", True), ("1.59.1", True),
                                        ("1.60.2", True), ("2.0.0", True)])
def test_live_playwright_line_agrees_with_the_pc_side_refusal(ver, takes):
    live = dict(LIVE_OK, playwright=dict(LIVE_OK["playwright"], version=ver))
    lines, ok = _check(dict(PROBE, live=live))
    refused = bool(pcagent.needs_missing([pcs.LIVE_PLAYWRIGHT_NEED], tools=live))
    hint = any("npm install --prefix ~/.local/share/watchdog-pc/node playwright@1.59.1" in x for x in lines)
    assert ok and refused is (not takes)                                  # 알림 줄이라 판정(`bad`)엔 안 든다
    if takes:
        assert f"✔ Playwright {ver} (/opt/pw)" in lines and not hint
    else:
        assert f"· Playwright {ver} 은 1.59 보다 낮다 — live 와 전체 시험은 이 PC 로 안 간다" in lines and hint
        assert not any(x.startswith("✔ Playwright") for x in lines)

def test_live_playwright_floor_matches_the_live_kind():
    """`bin/pc check` 가 견주는 낱말과 `live` 종류가 PC 에 요구하는 낱말이 같다 — 갈리면 점검이 「됐다」인데 PC 는 거절한다."""
    import tomllib
    assert pcs.LIVE_PLAYWRIGHT_NEED == "playwright>=1.59"
    decl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".watchdog", "repo.toml")
    if not os.path.isfile(decl):    # 발행 트리는 `.watchdog/` 를 뺀다(`pubgate.PUBLISH_EXCLUDE`, 이슈 #20359)
        pytest.skip("작업 레포 선언이 없는 사본(발행본)")
    with open(decl, "rb") as f:
        live = tomllib.load(f).get("pcrun", {}).get("kinds", {}).get("live")
    if live is None:        # 머지 A 의 꾸림 커밋은 선언을 base 로 되돌린다(계획서 결정 이력 R6) — 견줄 낱말이 없다
        pytest.skip("선언에 live 종류가 없다 — 그 선언은 머지 B 에서 들어온다")
    assert pcs.LIVE_PLAYWRIGHT_NEED in live["needs"]


def test_idle_names_the_free_pc_only_when_this_machine_is_busy(lc, tmp_path, demo_repo, monkeypatch):
    """`pc idle <종류>`(이슈 #20545) — 이름은 표준 출력과 0, 없으면 까닭은 표준 오류와 1. 없는 종류·저장소 밖은 2."""
    (demo_repo / ".watchdog").mkdir()
    (demo_repo / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n[pcrun.kinds.small]\ncmd = ["bin/t"]\nmem_mb = 1024\n')
    assert lc.post("/settings/pc/add", {**FORM, "name": "tower", "ssh": "local", "rank": "1"}, token=TOKEN)[0] == 303

    def sample(load):
        return {"kind": "ok", "err": "", "at": 1.0, "last_ok_at": 1.0,
                "sample": pcs.normalize({**STAT, "load": [load, load, load]})}
    monkeypatch.setattr(pcs.SAMPLER, "view", lambda: {"tower": sample(4.0), "pc-a": sample(0.1)})
    p = run_pc(lc, "idle", "small", cwd=demo_repo)
    assert (p.returncode, p.stdout) == (0, "pc-a\n"), p.stderr
    assert "바쁨(5분 0.50)" in run_pc(lc).stdout
    monkeypatch.setattr(pcs.SAMPLER, "view", lambda: {"tower": sample(0.1), "pc-a": sample(0.1)})
    p = run_pc(lc, "idle", "small", cwd=demo_repo)
    assert p.returncode == 1 and not p.stdout and "바쁘지 않다" in p.stderr
    assert run_pc(lc, "idle", "nope", cwd=demo_repo).returncode == 2 and run_pc(lc, "idle", "small", cwd=tmp_path).returncode == 2

def test_leave(lc, monkeypatch):
    import pcleave
    kicked = []
    monkeypatch.setattr(pcleave, "kick", lambda: kicked.append(1))
    p = run_pc(lc, "leave", "pc-a")
    assert p.returncode == 1 and "세션을 받는 PC 가 아니다" in p.stderr
    assert lc.post("/settings/pc/update", {**FORM, "jobs": "session", "session_slots": "1"}, token=TOKEN)[0] == 303
    for yes in ((), ("--yes", "pc-b")):
        p = run_pc(lc, "leave", "pc-a", "--delete", *yes)
        assert p.returncode == 1 and "도는 세션" in p.stdout and "claude auth logout" in p.stdout and "--delete --yes pc-a" in p.stderr and kicked == []
    p = run_pc(lc, "leave", "pc-a", "--force")
    assert p.returncode == 1 and "아무것도 안 하고" in p.stdout and "--force --yes pc-a" in p.stderr and "정리 중" not in run_pc(lc).stdout
    p = run_pc(lc, "leave", "nope", "--force", "--yes", "nope")
    assert p.returncode == 1 and "그런 PC 가 없다" in p.stderr
    p = run_pc(lc, "leave", "pc-a", "--delete", "--yes", "pc-a")
    assert p.returncode == 0 and "등록에서 지운다" in p.stdout and kicked == [1]
    assert "  세션 정리 중 3/5" in run_pc(lc).stdout.splitlines()
    assert "다시 세션을 받는다" in run_pc(lc, "leave", "pc-a", "--cancel").stdout and "정리 중" not in run_pc(lc).stdout
    assert run_pc(lc, "leave", "nope").returncode == 1 and run_pc(lc, "leave", "pc-a", "--permit-gone").returncode == 1


def test_list_lines_show_the_traffic_of_a_taking_pc():
    """`bin/pc` 목록의 트래픽 조각(이슈 #20768) — 한도가 없으면 양만, 못 쟀으면 싣지 않는다."""
    gb = 1 << 30
    got = {"day": int(21.3 * gb), "hour": int(0.8 * gb), "since": None, "at": 0}

    def line(**over):
        p = {"name": "pc-a", "jobs": "run", "slots": 2, "free": 2, "takes": True, "reasons": [], "sample": None, **over}
        return pcs.list_lines([p], 0.0)[1]
    assert line(traffic=got, net_cap_gb=20, net_hour_gb=5) == "pc-a  받는다  비었다 · 트래픽 오늘 21.3/20GB · 1시간 0.8/5GB  무거운 실행만"
    assert line(traffic=got, net_cap_gb=0, net_hour_gb=0) == "pc-a  받는다  비었다 · 트래픽 오늘 21.3GB · 1시간 0.8GB  무거운 실행만"
    assert line(traffic=None, net_cap_gb=20) == "pc-a  받는다  비었다  무거운 실행만"
