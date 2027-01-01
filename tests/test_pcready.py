"""작업자의 갖출 것(이슈 #20676 판 7) — 모르는 것을 갖췄다고 하지 않나, 복사한 로그인을 알아보나, 토큰이 어디에도 안 새나, 확인 명령은 커밋된 것만 도나."""
import json
import os
import pwd
import re
import subprocess
import time

import pytest

import config
import farside
import mirror
import owner
import pccheck
import pcready
import pcs
import wdhome
from link_fake import wait
from test_farside import Worker, git, init, registry

RT, RT2, AT = "sk-ant-ort01-" + "R" * 40, "sk-ant-ort01-" + "Q" * 40, "sk-ant-oat01-" + "A" * 40
UUID = "11111111-2222-3333-4444-555555555555"
MS = 1000
ROW = {"name": "w1", "ssh": "me@w1.example", "slots": 2, "jobs": "session", "session_slots": 2, "only_on_power": 0, "only_on_net": "", "session_up": True}
FRONT = [pcs.item("claude", "ok", "claude")]
ME = {"user": pwd.getpwuid(os.getuid()).pw_name}


def sign_in(home, rt=RT, uuid=UUID, days=30.0):
    (home / ".claude").mkdir(exist_ok=True)
    (home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": AT, "refreshToken": rt, "refreshTokenExpiresAt": int((time.time() + days * 86400) * MS)}}))
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": uuid, "emailAddress": "a@b.example"}}))


@pytest.fixture
def home(short_dir, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    monkeypatch.setenv("HOME", str(short_dir))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:9")
    return short_dir


@pytest.fixture
def edge(home, monkeypatch):
    repo = home / "edge"
    repo.mkdir()
    init(repo)
    (repo / "a").write_text("a")
    git(repo, "add", "a")
    save(repo)
    registry(home, edge=repo, off=repo, none=home / "nowhere")
    conf = home / ".gitconfig"
    conf.write_text("[user]\n\tname = t\n\temail = t@t\n")
    monkeypatch.setattr(config, "_registry_rows", lambda: [
        ({"key": k, "base": "main", "enabled": k != "off"}, {"local_path": str(p)}) for k, p in (("edge", repo), ("off", repo), ("none", home / "nowhere"))])
    return repo


def save(repo):
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")


def dev(repo, text, mode=0o755):
    at = repo / ".watchdog" / "dev-check"
    at.parent.mkdir(exist_ok=True)
    at.write_text(text)
    at.chmod(mode)
    git(repo, "add", ".watchdog")
    save(repo)
    return at


# ── 로그인 ──────────────────────────────────────────────────────────────────

def compare(tmp_path, monkeypatch, here, hub):
    got = []
    for name, how in (("w", here), ("h", hub)):
        top = tmp_path / name
        top.mkdir()
        monkeypatch.setenv("HOME", str(top))
        if how is not None:
            sign_in(top, **how)
        got.append(pcready.login())
    items = pcready._login_items("w1", *got, time.time())
    assert not any(secret in json.dumps([got, items]) for secret in (RT, RT2, AT, UUID, "a@b.example"))
    return {i["key"]: i["level"] for i in items}, items


@pytest.mark.parametrize("here,hub,want", [
    ({}, {}, {"login": "ok", "login-copy": "block"}),                                               # 복사했고 아무도 안 갱신했다
    ({"rt": RT2, "days": 30.01}, {}, {"login": "ok", "login-copy": "notice"}),                      # 한쪽이 이미 갱신한 복사, 같은 날 한 로그인
    ({"rt": RT2, "days": 27}, {}, {"login": "ok"}),                                                 # 같은 계정으로 따로 로그인
    ({"rt": RT2, "uuid": "9" * 36}, {}, {"login": "ok"}),
    ({"rt": RT2}, None, {"login": "ok"}),                                                           # 관제소 PC 는 로그인이 없다
    (None, {}, {"login": "block"}), ({"rt": ""}, {}, {"login": "block"}), ({"rt": RT2, "days": -1}, {}, {"login": "block"})])
def test_a_copied_login_is_told_from_a_separate_one(tmp_path, monkeypatch, here, hub, want):
    got, items = compare(tmp_path, monkeypatch, here, hub)
    assert got == want and all(i["cmd"] == "claude auth login" and i["on"] == "w1" for i in items if i["level"] != "ok")


def test_a_login_that_cannot_be_read_is_unknown(tmp_path, monkeypatch, home):
    sign_in(home)
    (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {"refreshToken": "' + RT)
    broken = pcready.login()
    assert broken["state"] == "unread" and RT not in json.dumps(broken)
    fine = {"state": "ok", "who": "a", "deadline": 0, "chain": "b"}
    assert [i["level"] for i in pcready._login_items("w1", broken, fine, 0)] == ["unknown"]
    assert [i["level"] for i in pcready._login_items("w1", fine, broken, 0)] == ["ok", "unknown"]


def test_a_test_never_opens_the_persons_login(monkeypatch):
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    with pytest.raises(wdhome.LiveStateInTest):
        pcready.login()
    monkeypatch.setattr(pcready, "_workers", lambda: {"w1": ROW["ssh"]})
    with pytest.raises(wdhome.LiveStateInTest):
        pcready.look(ROW, FRONT)


# ── 견주기 ──────────────────────────────────────────────────────────────────

HUB = {"own": (0, "hub"), "user": "u", "home": "/h", "login": {"state": "none", "who": "", "deadline": 0, "chain": ""}, "reads": True, "repos": {}, "rules": "claude"}
REPO = {"path": "~/x y", "trust": True, "hooks": [".githooks", True], "git": ["n", "m"], "dev": {"state": "none", "run": False}}
FAR = {"owner": [False, 0, "hub", ""], "user": "u", "home": "/h", "files": "/h/.watchdog/files", "login": {"state": "ok", "who": "0123456789abcdef", "deadline": 0, "chain": "fedcba9876543210"}, "reads": True,
       "listed": 3, "docker": "yes", "gh": "yes", "ca": "ok", "repos": {"claude": REPO, "edge": REPO}}
UP = {"errand": {"up": True, "why": ""}, "code": {"at": "1", "now": "", "why": ""}}


SAME = {k: {"hooks": (".githooks", True), "git": ["이 름", "a@b"]} for k in ("claude", "edge")}


def judge(far=(), *, hub=(), clock=(-0.1, 0.1), link=UP, mine=SAME):
    items, repos = pcready.judge("w1", {**FAR, **dict(far)}, {**HUB, **dict(hub)}, clock=clock, link=link, mine=mine, now=0, ssh="me@w1")
    return {i["key"]: i for i in items if i["level"] != "ok"}, repos


def test_a_ready_pc_has_nothing_missing():
    bad, repos = judge()
    assert bad == {} and [r["items"] for r in repos.values()] == [[], []]


@pytest.mark.parametrize("far,hub,key,level,cmd,on", [
    ({"home": "/z"}, {}, "home", "block", "", ""),
    ({"owner": [False, 0, "tower", ""]}, {}, "owner-name", "block", f"ssh me@w1 'python3 - 0 hub tower' < {config.WD_DIR}/pcown.py", pcs.HUB),
    ({"owner": [False, 3, "hub", ""]}, {"own": (2, "hub")}, "owner-name", "block", "", ""),
    ({"owner": [False, 0, "", "깨졌다"]}, {}, "owner-name", "unknown", "", ""), ({"owner": [True, 0, "", ""]}, {}, "owner-name", "unknown", "", ""),
    ({"repos": None}, {}, "repos", "unknown", "", ""),
    ({"repos": {"claude": {**REPO, "hooks": ["", False]}}}, {}, "hooks", "block", "git -C ~/'x y' config core.hooksPath .githooks", "w1"),
    ({"repos": {"claude": {**REPO, "hooks": None}}}, {}, "hooks", "unknown", "", ""),
    ({"repos": {"edge": REPO}}, {}, "rules", "block", f"{config.CLI_BIN}/pc repo claude w1", pcs.HUB),
    ({"repos": {"claude": REPO, "edge": {**REPO, "git": ["", "m"]}}}, {}, "git-name", "block", "git config --global user.name '이 름' && git config --global user.email a@b", "w1"),
    ({"repos": {"claude": REPO, "edge": {**REPO, "git": None}}}, {}, "git-name", "unknown", "", ""),
    ({"reads": False}, {}, "reads", "block", "", ""), ({"reads": False}, {"reads": False}, "reads", "notice", "", ""), ({"reads": None}, {}, "reads", "unknown", "", ""),
    ({"gh": "no"}, {}, "gh", "notice", "gh auth login", "w1"), ({"gh": "none"}, {}, "gh", "notice", "", ""),
    ({"ca": "untrusted"}, {}, "ca", "notice", "", ""), ({"docker": "no"}, {}, "docker", "notice", "sudo systemctl start docker", "w1"),
    ({"listed": 0}, {}, "listed", "notice", "", ""), ({"login": None}, {}, "login", "unknown", "", "")])
def test_each_lack_is_one_line_with_at_most_one_command(far, hub, key, level, cmd, on):
    bad, _repos = judge(far, hub=hub)
    assert list(bad) == [key]
    assert (bad[key]["level"], re.split(r" && (?:WATCHDOG_HOME=\S+ )?\S+/pc check ", bad[key]["cmd"])[0], bad[key]["on"]) == (level, cmd, on) and "\n" not in bad[key]["text"]


def test_an_older_number_of_this_console_is_fine():
    """관제소를 옮기면 번호가 오른다. 이어진 작업자는 새 번호를 받아 적었고 주인 파일만 앞 번호다."""
    assert not judge({"owner": [False, 0, "hub", ""]}, hub={"own": (2, "hub")})[0]


def test_two_names_on_the_console_pc_are_not_made_one():
    bare = {**REPO, "git": ["", ""]}
    cmd = judge({"repos": {"claude": bare, "edge": bare}}, mine={**SAME, "edge": {"hooks": None, "git": ["b", "c"]}})[0]["git-name"]["cmd"]
    assert cmd == "git -C ~/'x y' config user.name '이 름' && git -C ~/'x y' config user.email a@b"
    for mine in ({}, {"claude": {**SAME["claude"], "git": None}}, {"claude": {**SAME["claude"], "git": ["b", ""]}}):
        got = judge({"repos": {"claude": bare}}, mine=mine)[0]["git-name"]                  # 자리만 채운 명령은 그대로 쳐도 성공한다
        assert got["level"] == "block" and got["cmd"] == "" and "user.name" in got["fix"]


def test_no_repo_at_all_stops_the_pc():
    bad = judge({"repos": {}}, hub={"repos": {"claude": ("~/.claude", "main"), "edge": ("~/edge", "main")}})[0]
    assert {k: i["level"] for k, i in bad.items()} == {"repos": "block", "rules": "block"}
    assert not bad["repos"]["cmd"] and "claude, edge" in bad["repos"]["fix"]


def test_what_the_console_pc_cannot_read_is_unknown_and_not_passed():
    """관제소 PC 쪽을 못 읽은 것을 「거기 없다」로 읽으면 규칙도 훅도 없는 PC 가 갖춘 것이 된다."""
    bare = {"repos": {"edge": {**REPO, "hooks": ["", False]}, "claude": {**REPO, "hooks": ["", False]}}}
    assert {k: i["level"] for k, i in judge(bare, hub={"rules": None}, mine={})[0].items()} == {"rules": "unknown"}
    lost = {k: {**v, "hooks": None} for k, v in SAME.items()}
    bad, repos = judge(bare, mine=lost)
    assert {k: i["level"] for k, i in bad.items()} == {"hooks": "unknown"} and [(i["key"], i["level"]) for i in repos["edge"]["items"]] == [("hooks", "unknown")]
    for mine in ({}, {k: {**v, "hooks": ("", False)} for k, v in SAME.items()}):                # 거기에도 없는 것은 안 묻는다
        bad, repos = judge(bare, mine=mine)
        assert bad == {} and repos["edge"]["items"] == []
    assert judge({"reads": False}, hub={"reads": None})[0]["reads"]["level"] == "block"


def test_an_unreadable_registry_of_the_console_pc_is_told_apart_from_an_empty_one(home, monkeypatch):
    for rows, want in (([], ""), (None, None)):
        monkeypatch.setattr(config, "_registry_rows", lambda rows=rows: rows)
        assert pcready._at_hub()["rules"] == want


@pytest.mark.parametrize("clock,level", [((-0.2, 0.3), None), ((2.5, 2.9), "block"), ((-9.0, -8.9), "block"), ((1.5, 2.5), "unknown"), ((-3, 3), "unknown"), (None, "unknown")])
def test_the_clock_is_judged_by_what_the_round_trip_allows(clock, level):
    assert (judge(clock=clock)[0].get("clock") or {"level": None})["level"] == level


@pytest.mark.parametrize("link,level", [({}, "unknown"), ({"errand": {"up": False, "why": "플러그인이 등록되지 않았다"}, "code": {"now": ""}}, "block"),
                                        ({"errand": {"up": False, "why": "코드가 다르다"}, "code": {"now": "put"}}, "unknown")])
def test_the_code_comes_from_what_the_link_says(link, level):
    assert judge(link=link)[0]["code"]["level"] == level


@pytest.mark.parametrize("edge,key,level", [
    ({"trust": False}, "trust", "block"), ({"trust": None}, "trust", "unknown"), ({"hooks": ["", False]}, "hooks", "block"),
    ({"hooks": [".husky", True]}, "hooks", "block"), ({"hooks": [".githooks", False]}, "hooks", "block"),
    ({"dev": {"state": "bad", "rc": 3, "late": False, "log": "~/.watchdog/run/dev-check/edge.log"}}, "dev-check", "block"),
    ({"dev": {"state": "bad", "rc": 124, "late": True, "log": "/x"}}, "dev-check", "block"), ({"dev": {"state": "mode"}}, "dev-check", "block"),
    ({"dev": {"state": "base"}}, "base", "block"), ({"dev": {"state": "unknown", "run": True}}, "dev-check", "unknown"), ({"dev": None}, "dev-check", "unknown")])
def test_what_one_repo_lacks_stops_only_that_repo(edge, key, level):
    bad, repos = judge({"repos": {"claude": REPO, "edge": {**REPO, **edge}}})
    assert bad == {} and repos["claude"]["items"] == [] and [(i["key"], i["level"]) for i in repos["edge"]["items"]] == [(key, level)]


# ── 작업자의 몸통 ───────────────────────────────────────────────────────────

def gh_hosts(home, monkeypatch, text="github.com:\n    user: t\n"):
    for name in ("GH_CONFIG_DIR", "XDG_CONFIG_HOME", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    if text is not None:
        (home / ".config" / "gh").mkdir(parents=True)
        (home / ".config" / "gh" / "hosts.yml").write_text(text)


@pytest.mark.parametrize("hosts,env,want,asked", [
    (None, {}, "no", False), ("ghe.example.com:\n    user: t\n", {}, "no", False), ("", {}, "no", False),
    ("github.com:\n    user: t\n", {}, "yes", True), (None, {"GH_TOKEN": "x"}, "yes", True), (None, {"GITHUB_TOKEN": "x"}, "yes", True)])
def test_gh_is_not_asked_when_it_never_signed_in(home, monkeypatch, hosts, env, want, asked):
    """로그인한 적 없는 `gh` 에 물으면 `gh` 가 잠긴 키링을 풀려 들고, 그때마다 gnome-keyring-daemon 이 파일 기술자를 하나 흘린다(이슈 #20884)."""
    (home / "bin").mkdir()
    (home / "bin" / "gh").write_text(f"#!/bin/sh\ntouch {home}/asked\n")
    (home / "bin" / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/bin:{os.environ['PATH']}")
    gh_hosts(home, monkeypatch, hosts)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert (pcready.here()["gh"], (home / "asked").exists()) == (want, asked)


def test_the_body_says_what_is_here_and_no_token(edge, home, monkeypatch):
    sign_in(home)
    (home / "bin").mkdir()
    for name, body in (("gh", f"echo {AT}; exit 0"), ("docker", "echo no >&2; exit 1")):
        (home / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (home / "bin" / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/bin:{os.environ['PATH']}")
    gh_hosts(home, monkeypatch)
    (home / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": [f"Read(/{home}/files/**)"]}}))
    (home / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": UUID}, "projects": {str(edge): {"hasTrustDialogAccepted": True}}}))
    git(edge, "config", "core.hooksPath", str(edge / ".githooks"))
    (edge / ".githooks").mkdir()
    monkeypatch.setattr(config.sqlite3 if hasattr(config, "sqlite3") else __import__("sqlite3"), "connect", lambda *_a, **_k: 1 / 0)      # DB 를 안 연다
    got = pcready.here()
    assert not any(x in json.dumps(got) for x in (AT, RT, UUID))
    assert (got["gh"], got["docker"], got["reads"], got["ca"], got["home"]) == ("yes", "no", True, "", str(home))
    assert got["repos"] == {"edge": {"path": str(edge), "trust": True, "hooks": [".githooks", True], "git": ["t", "t@t"], "dev": {"state": "none", "run": False}}}


@pytest.mark.parametrize("rule,want", [("Read(/{h}/files/**)", True), ("Read(/{h}/file/**)", False), ("Read(/{h}/files-old/**)", False), ("Read(~/**)", True),
                                       ("Read(//**)", True), ("Read(/{h}/files/a/**)", False), ("Read", True), ("Edit(/{h}/files/**)", False)])
def test_the_read_rule_covers_whole_folders(home, rule, want):
    (home / ".claude").mkdir()
    (home / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": [rule.format(h=home)]}}))
    assert pcready._reads_files() is want


def test_a_hook_folder_outside_the_repo_reads_the_same_either_way(edge, home):
    (home / "hooks").mkdir()
    for value in ("~/hooks", f"{home}/hooks/"):
        git(edge, "config", "core.hooksPath", value)
        assert pcready._hooks(str(edge)) == (f"{home}/hooks", True)


def test_a_slow_program_leaves_its_cell_unknown(edge, home, monkeypatch):
    monkeypatch.setattr(pcready, "HERE_SEC", 0)
    got = pcready.here()
    assert got["repos"]["edge"]["git"] is None and got["repos"]["edge"]["hooks"] is None and got["repos"]["edge"]["dev"]["state"] == "unknown" and got["docker"] in (None, "none")


def test_an_empty_small_copy_is_not_no_repo(home, monkeypatch):
    for rows in ([], None):
        monkeypatch.setattr(config, "_registry_rows", lambda rows=rows: rows)
        assert pcready.here()["repos"] is None


def settled(key="edge"):
    """도는 확인이 끝난 뒤의 답."""
    wait(lambda: not pcready.here()["repos"][key]["dev"]["run"], 30)
    return pcready.here()["repos"][key]["dev"]


def test_only_the_committed_check_of_the_base_branch_runs(worker_edge):
    repo, mark = worker_edge, worker_edge.parent / "ran"
    script = dev(repo, f"#!/bin/sh\npwd >> {mark}\nexit 0\n")
    script.write_text(f"#!/bin/sh\necho 커밋 안 한 것 >> {mark}\nexit 1\n")
    git(repo, "checkout", "-qb", "side")
    git(repo, "add", ".watchdog")
    save(repo)
    ask = lambda **a: json.loads(farside.ask("w1", "ready", a, timeout=30)[1])["repos"]["edge"]["dev"]       # noqa: E731
    first = ask()
    assert first == {"state": "unknown", "run": True}
    wait(lambda: not ask()["run"], 30)
    assert ask()["state"] == "ok" and mark.read_text() == f"{repo}\n"
    again = ask(fresh=True)
    assert again["state"] == "ok" and again["run"] is True                     # 다시 도는 동안에도 앞의 답이다
    wait(lambda: not ask()["run"], 30)
    assert mark.read_text() == f"{repo}\n" * 2
    for bad in ({"fresh": 1}, {"cmd": "id"}, {"repo": "edge"}):
        with pytest.raises(farside.Failed) as e:
            farside.ask("w1", "ready", bad, timeout=10)
        assert e.value.code == "refused"


@pytest.fixture
def worker_edge(home):
    repo = home / "edge"
    repo.mkdir()
    init(repo)
    (repo / "a").write_text("a")
    git(repo, "add", "a")
    save(repo)
    registry(home, edge=repo)
    import sqlite3
    with sqlite3.connect(home / "tracker.db") as conn:
        conn.execute("ALTER TABLE repo ADD COLUMN base TEXT DEFAULT 'main'")
    conn.close()
    w = Worker(home)
    w.parent()
    yield repo
    w.close()


def registered(edge, monkeypatch):
    """떨어진 프로세스는 시험이 바꿔 끼운 등록 표를 모른다 — 이 프로세스에서 돌린다."""
    class Inline:
        def __init__(self, argv, **_kw):
            pcready.dev_check(argv[3], os.dup(int(argv[4])))

        def wait(self):
            return 0
    real = subprocess.Popen
    monkeypatch.setattr(pcready.subprocess, "Popen", lambda argv, **kw: Inline(argv) if "dev-check" in argv else real(argv, **kw))


def test_a_failing_check_and_one_that_never_ends(edge, monkeypatch):
    registered(edge, monkeypatch)
    monkeypatch.setattr(pcready, "DEV_SEC", 1)
    dev(edge, "#!/bin/sh\necho 까닭\nexit 7\n")
    got = settled()
    assert (got["state"], got["rc"], got["late"]) == ("bad", 7, False) and "까닭" in open(got["log"], encoding="utf-8").read()
    child = edge.parent / "child"
    dev(edge, f"#!/bin/sh\nsleep 60 &\necho $! > {child}\nwait\n")
    got = settled()
    assert (got["state"], got["rc"], got["late"]) == ("bad", 124, True)
    pid = int(child.read_text())
    wait(lambda: not os.path.exists(f"/proc/{pid}") or open(f"/proc/{pid}/stat").read().split()[2] == "Z", 10)
    assert not [n for n in os.listdir(wdhome.path("run", "dev-check")) if n.startswith(".run-")]
    dev(edge, "#!/bin/sh\nexit 0\n", mode=0o644)
    assert pcready.here()["repos"]["edge"]["dev"] == {"state": "mode", "run": False}
    git(edge, "checkout", "-qb", "side")
    git(edge, "branch", "-D", "main")
    assert pcready.here()["repos"]["edge"]["dev"] == {"state": "base", "run": False}


def test_a_check_just_launched_is_already_running(edge, monkeypatch):
    """띄운 프로세스가 아직 아무것도 못 했어도 도는 중이다 — 아니면 「다시 보기」가 앞의 결과를 새 답으로 받는다(이슈 #20900)."""
    registered(edge, monkeypatch)
    dev(edge, "#!/bin/sh\nexit 0\n")
    assert settled()["state"] == "ok"
    real, slow = subprocess.Popen, []

    def popen(argv, **kw):
        if "dev-check" not in argv:
            return real(argv, **kw)
        slow.append(real(["sleep", "60"], **kw))
        return slow[-1]
    monkeypatch.setattr(pcready.subprocess, "Popen", popen)
    try:
        ask = lambda **a: pcready.here(**a)["repos"]["edge"]["dev"]       # noqa: E731
        assert [(d["state"], d["run"]) for d in (ask(fresh=True), ask(), ask(fresh=True))] == [("ok", True)] * 3 and len(slow) == 1
    finally:
        for p in slow:
            p.kill()
            p.wait()
    assert ask()["run"] is False


# ── 적고 읽기 ───────────────────────────────────────────────────────────────

@pytest.fixture
def hub(home, edge, monkeypatch):
    """창구의 답과 거울을 손에 쥔 관제소 PC. 답은 `hub.far`, 창구가 진 것은 `hub.no` 다."""
    class Hub:
        far, no, asked = {**FAR, **ME, "owner": [False, 0, owner.mine()[1], ""], "home": str(home), "reads": False, "repos": {"edge": {**REPO, "path": str(edge)}}}, None, []
        places = (frozenset([str(edge)]), frozenset([str(edge)]))
        workers = {"w1": ROW["ssh"]}

    def ask(pc, do, args, *, timeout):
        if Hub.no:
            raise Hub.no
        Hub.asked.append((do, args))
        return ({"now": time.time()}, b"") if do == "ping" else ({}, json.dumps(Hub.far).encode())
    monkeypatch.setattr(farside, "ask", ask)
    monkeypatch.setattr(mirror, "places", lambda _pc: Hub.places)
    monkeypatch.setattr(pcready, "_workers", lambda: Hub.workers)
    os.makedirs(home / "run", exist_ok=True)
    (home / "run" / "link-w1.json").write_text(json.dumps({"state": "이어짐", "gen": 1, **UP}))
    return Hub


def test_a_ready_pc_takes_only_what_it_has(hub, edge):
    assert pcready.state("w1")["known"] is False and pcready.ok("w1") is False and pcready.takes("w1", "edge") == (False, "갖출 것을 아직 안 봤다")
    st = pcready.look(ROW, [*FRONT, pcs.item("power", "block", "전원에 안 꽂혔다")])
    assert st["known"] and st["ok"] and pcready.ok("w1") and pcready.takes("w1", "edge") == (True, "") and pcready.takes("w1", "none")[0] is False
    hub.places = (frozenset([str(edge)]), frozenset())
    assert pcready.takes("w1", "edge") == (False, "edge 의 폴더 신뢰가 없다")
    hub.places = (None, None)
    assert pcready.takes("w1", "edge")[0] is False
    text = open(pcready._file("w1"), encoding="utf-8").read()
    assert not any(FAR["login"][k] in text for k in ("who", "chain"))


def test_a_failed_dev_check_stops_that_repo_and_not_the_pc(hub, edge):
    hub.far = {**hub.far, "repos": {**hub.far["repos"], "edge": {**hub.far["repos"]["edge"], "dev": {"state": "bad", "rc": 1, "log": "/l"}}}}
    pcready.look(ROW, FRONT)
    assert pcready.ok("w1") and pcready.takes("w1", "edge") == (False, "edge 의 개발 환경 확인(.watchdog/dev-check)이 졌다(종료 코드 1)")
    told = pccheck.split(pcready.lines(pcready.state("w1")))[0]
    assert [(head, tail[-1]) for head, tail in told] == [("✘ edge 의 개발 환경 확인(.watchdog/dev-check)이 졌다(종료 코드 1)", "$ cat /l")]


def session_check(monkeypatch, row=ROW):
    import test_pccheck as t
    monkeypatch.setattr(owner, "worker", lambda: False)
    monkeypatch.setattr(pcs, "call", lambda _t, w, **_k: pcs.Reply("ok", t.STAT if w[0] == "stat" else {**t.PROBE, "claude": "/c"}, ""))
    return pccheck.check(row)


def test_what_stops_one_repo_stands_in_the_check_but_the_pc_is_ready(hub, edge, monkeypatch):
    got = session_check(monkeypatch)
    assert got["ok"] and pccheck.split(got["lines"])[0] == []                   # 등록했지만 이 PC 에 안 놓은 저장소(none)는 모자란 것이 아니다
    hub.far = {**hub.far, "repos": {"edge": {**hub.far["repos"]["edge"], "trust": False}}}
    got = session_check(monkeypatch)
    assert not got["ok"] and pcready.ok("w1")
    (head, tail), = pccheck.split(got["lines"])[0]
    assert head == "✘ edge 의 폴더를 Claude 가 아직 신뢰하지 않는다" and tail[-1] == f"$ cd {edge} && claude"
    import pc_view
    card = pc_view.check_body("T", ROW, {**got, "at": 1.0, "busy": False}, 2.0)
    assert "모자란 것 1" in card and "모자란 것이 없다" not in card


@pytest.mark.parametrize("no", [farside.Away("w1 의 창구가 30초 안에 답하지 않았다"), farside.Failed("모르는 동사다", "refused")])
def test_a_window_that_does_not_answer_is_unknown_and_not_ready(hub, no):
    assert pcready.look(ROW, FRONT)["ok"]
    hub.no = no
    st = pcready.look(ROW, FRONT)
    assert st["known"] and not st["ok"] and [(i["key"], i["level"]) for i in pcready.missing(st)] == [("window", "unknown")]
    assert pcready.lines(st)[0].startswith("✘ 나머지는 모른다") and pcready.takes("w1", "edge")[1].endswith(no.why)


@pytest.mark.parametrize("bad", [{"repos": {"edge": 3}}, {"repos": {"edge": {"path": "/x", "hooks": 3, "dev": {}}}}, {"login": {"state": "ok", "deadline": "x"}}])
def test_an_odd_answer_never_leaves_the_old_yes(hub, bad, capsys):
    assert pcready.look(ROW, FRONT)["ok"]
    hub.far = {**hub.far, **bad}
    st = pcready.look(ROW, FRONT, wait=0.5)
    assert not st["ok"] and pcready.missing(st)[0]["level"] == "unknown"


def test_the_terminal_waits_for_a_running_check(hub, monkeypatch):
    """돌고 있으면 기다렸다가 끝난 답을 적고, 다시 물을 때는 새로 돌리지 않는다."""
    edge, asks = hub.far["repos"]["edge"], []

    def ask(_pc, do, args, *, timeout):
        if do == "ping":
            return {"now": time.time()}, b""
        asks.append(args)
        dev = {"state": "unknown", "run": True} if len(asks) < 2 else {"state": "ok", "run": False}
        return {}, json.dumps({**hub.far, "repos": {"edge": {**edge, "dev": dev}}}).encode()
    monkeypatch.setattr(farside, "ask", ask)
    pcready.look(ROW, FRONT, fresh=True, wait=30)
    assert asks == [{"fresh": True}, {}] and pcready.takes("w1", "edge") == (True, "") and not pcready.due(ROW)


def test_old_broken_and_other_records_are_unknown(hub, monkeypatch):
    pcready.look(ROW, FRONT)
    now = time.time()
    for shift in (pcready.STALE_SEC + 5, -pcready.AHEAD_SEC - 5):
        monkeypatch.setattr(pcready.time, "time", lambda shift=shift: now + shift)
        st = pcready.state("w1")
        assert not st["known"] and not st["ok"] and st["back"] and "하루" in pcready.takes("w1", "edge")[1]


def test_a_broken_record_is_unknown(hub):
    pcready.look(ROW, FRONT)
    for text in ("{", "[]", '{"at": 1}', json.dumps({"at": time.time(), "ok": True, "ssh": "", "front": [], "back": [{}], "repos": {}})):
        with open(pcready._file("w1"), "w", encoding="utf-8") as f:
            f.write(text)
        assert pcready.state("w1")["known"] is False and pcready.ok("w1") is False
    for name in ("../x", "", None, "W1"):
        assert pcready.ok(name) is False


def test_when_to_look_again(hub, edge, home):
    assert pcready.due(ROW) is False                                           # 처음은 점검의 때가 부른다
    pcready.look(ROW, FRONT)
    assert not pcready.due(ROW) and not pcready.due({**ROW, "jobs": "run"}) and not pcready.due({**ROW, "ssh": "local"})
    hub.places = (hub.places[0], frozenset())
    assert pcready.due(ROW)                                                    # 신뢰가 바뀌었다
    pcready.look(ROW, FRONT)
    assert not pcready.due(ROW)
    (home / "run" / "link-w1.json").write_text(json.dumps({"state": "이어짐", "gen": 2, **UP}))
    assert pcready.due(ROW)                                                    # 새로 이어졌다
    hub.far = {**hub.far, "repos": {"edge": {**hub.far["repos"]["edge"], "dev": {"state": "unknown", "run": True}}}}
    pcready.look(ROW, FRONT)
    assert pcready.due(ROW)                                                    # 확인이 돌고 있다
    with open(pcready._file("w1"), encoding="utf-8") as f:
        old = json.load(f)
    with open(pcready._file("w1"), "w", encoding="utf-8") as f:
        json.dump({**old, "running": time.time() - pcready.DEV_SEC - 100}, f)
    pcready.look(ROW, FRONT)
    assert not pcready.due(ROW)                                                # 결과를 끝내 못 적는 확인을 끝없이 묻지 않는다


def test_another_target_does_not_inherit_the_answer(hub, monkeypatch):
    pcready.look(ROW, FRONT)
    seen = []
    monkeypatch.setattr(pcready, "_back", lambda *_a: seen.append(pcready.ok("w1")) or ([], {}, None))
    pcready.look({**ROW, "ssh": "me@other.example"}, FRONT)
    assert seen == [False]


@pytest.mark.parametrize("now", [{"w1": "me@new.example"}, {}])
def test_a_late_answer_of_the_old_target_is_not_written(hub, now):
    """묻는 동안 대상을 바꾸거나 뺐다. 늦은 답이 새 대상의 기록을 덮거나 뺀 PC 의 기록을 되살리지 않는다."""
    old = {**ROW, "ssh": "me@old.example"}
    hub.workers = now
    st = pcready.look(old, FRONT)
    assert not st["known"] and not any(os.path.exists(pcready._file("w1", ext)) for ext in ("json", "login"))
    assert pcready.lines(st)[0].startswith("✘")
    if now:
        pcready.look({**ROW, "ssh": now["w1"]}, FRONT)
        assert pcready.ok("w1")


def test_a_registry_that_cannot_be_read_neither_writes_nor_deletes(hub):
    """모르는 것은 「등록된 PC 가 없다」가 아니다. 앞의 기록은 제 때를 달고 남고, 대상이 바뀐 것을 아는 때만 지워진다."""
    was = pcready.look(ROW, FRONT)
    hub.workers = None
    assert was["ok"] and pcready.look(ROW, [pcs.item("claude", "block", "없다")]) == was and pcready.logged_in("w1")
    assert not pcready.look({**ROW, "ssh": "me@new"}, FRONT)["known"] and not pcready.logged_in("w1")


def test_a_link_that_could_not_be_set_is_told_with_the_check(hub, home):
    st = pcready.look(ROW, FRONT)
    was = pcready.lines(st)
    pcready._write(str(home / "run" / "links-failed.json"), json.dumps({"at": "2026-12-26T16:00:00", "why": "까닭"}).encode())
    got = pcready.lines(st)
    assert len(got) == len(was) + 2 and "맞추다 졌다(2026-12-26T16:00:00) — 까닭" in got[0] and pcs.items_ok(st["back"])


def test_the_workers_come_from_the_registry(home, monkeypatch):
    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(home / "tracker.db"))
    assert pcready._workers() is None                                           # DB 가 없다
    conn = tracker.connect()
    for name, ssh, jobs in (("hub", "local", "session"), ("w1", "me@w1", "session"), ("r", "me@r", "run")):
        pcs.add(conn, {"name": name, "ssh": ssh, "slots": 1, "jobs": jobs, "session_slots": 1, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}, 0)
    conn.close()
    assert pcready._workers() == {"w1": "me@w1"}


def test_a_login_copied_from_worker_to_worker_is_told(hub, home):
    """관제소 PC 의 것과는 다르고 두 작업자끼리 같다. 나중에 본 쪽부터 서고, 한쪽이 다시 로그인하면 둘 다 풀린다."""
    def login(chain, who="aaaaaaaaaaaaaaaa", deadline=9e15):
        hub.far = {**hub.far, "login": {"state": "ok", "who": who, "deadline": deadline, "chain": chain}}

    def see(name):
        st = pcready.look({**ROW, "name": name, "ssh": hub.workers[name]}, FRONT)
        return next(((i["level"], i["text"]) for i in st["back"] if i["key"] == "login-copy"), None)
    hub.workers = {n: f"me@{n}" for n in ("w1", "w2", "w3")}
    for name in ("w2", "w3"):
        (home / "run" / f"link-{name}.json").write_text((home / "run" / "link-w1.json").read_text())
    login("1" * 16)
    assert see("w1") is None
    level, text = see("w2")
    assert level == "block" and "w1 의 것과 같은 토큰" in text and not pcready.ok("w2") and see("w1")[0] == "block"
    login("2" * 16, deadline=9e15 + 60_000)
    assert see("w2")[0] == "notice" and pcready.ok("w2")                       # 한쪽이 갱신한 복사이거나 같은 날의 로그인
    login("3" * 16, who="b" * 16)
    assert see("w3") is None                                                   # 다른 계정
    login("1" * 16)
    hub.workers.pop("w1")
    level, text = see("w3")
    assert level == "notice" and "w1" not in text                              # 뺀 PC 의 것과는 안 견준다
    folder = wdhome.path("run", "pc-ready")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            text = f.read()
        assert not any(c * 16 in text for c in "123ab") and os.stat(os.path.join(folder, name)).st_mode & 0o77 == 0
    pcready.forget("w3")
    assert not [n for n in os.listdir(folder) if n.startswith("w3.")]
    hub.far = {**hub.far, "login": {"state": "none"}}
    see("w2")
    assert "w2.login" not in os.listdir(folder)


def test_the_check_of_a_session_pc_writes_the_record(hub, monkeypatch, home):
    import test_pccheck as t
    monkeypatch.setattr(owner, "worker", lambda: False)
    monkeypatch.setattr(pcs, "call", lambda _t, w, **_k: pcs.Reply("ok", t.STAT if w[0] == "stat" else {**t.PROBE, "claude": "/c"}, ""))
    got = pccheck.check(ROW, fresh=True)
    assert got["ok"] and pcready.ok("w1") and ("ready", {"fresh": True}) in hub.asked and any("Claude 로그인" in ln for ln in got["lines"])
    assert ("· 세션이 첨부를 읽을 때마다 허락을 묻고 멈춘다") in got["lines"]
    monkeypatch.setattr(pccheck, "_rows", lambda: [dict(ROW)])
    monkeypatch.setattr(pcs, "call", lambda _t, _w, **_k: pcs.Reply("conn", None, "No route to host"))
    st = pcready.refresh("w1")
    assert not st["ok"] and [i["key"] for i in pcready.missing(st)] == ["reach"]
    os.unlink(pcready._file("w1"))
    monkeypatch.setattr(owner, "worker", lambda: True)
    pccheck.check(ROW)
    pccheck.check({**ROW, "jobs": "run"})
    assert not os.path.exists(pcready._file("w1"))
