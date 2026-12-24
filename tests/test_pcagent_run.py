"""PC 쪽 실행 동사(`pcagent`, 이슈 #20228 판 3) — 명령 풀기·요청 검증·입장·유닛 인자(순수)와 흐름(Task 7)."""
import base64, hashlib, io, json, os, subprocess, tarfile, time
import pytest
import pcagent

SHA, TREE = "a" * 40, "b" * 40
REQ = {"proto": 1, "id": "r261211-101010-abcdef", "repo": "demo", "kind": "claude-test", "priority": "session",
       "sha": SHA, "tree": TREE, "cmd": ["bin/claude-test", "--here"], "args": [], "env": {"A": "sync:p"},
       "mem_mb": 1024, "slots": 2, "needs": [], "sync": ["p"], "cond": {"power": False, "net": ""}, "label": "t",
       "deadline_s": 600, "pc_name": "pc-a"}


@pytest.fixture(autouse=True)
def _tmpfs_parent_in_tmp_path(tmp_path, monkeypatch):
    """tmpfs 임시 자리를 `tmp_path` 안에 둔다 — 진짜 `/tmp/watchdog-pc-<uid>` 를 쓰면 같은 `REQ["id"]` 를 보내는
    병렬 워커끼리 한 자리를 나눠 쓰고, 한 시험의 닫기가 남의 자리를 지운다."""
    monkeypatch.setattr(pcagent, "TMP_PARENT", str(tmp_path / "shm-%d"))

@pytest.mark.parametrize("cmd,want", [
    ("version", ("version", [])),
    ("poll r261211-101010-abcdef", ("poll", ["r261211-101010-abcdef"])),
    ("log r261211-101010-abcdef 1024", ("log", ["r261211-101010-abcdef", "1024"])),
    ("sync-has demo personal_plugins " + "0" * 64, ("sync-has", ["demo", "personal_plugins", "0" * 64])),
    ("git-receive-pack '.local/share/watchdog-pc/demo.git'", ("receive-pack", ["demo"])),
    ("seed-has demo", ("seed-has", ["demo"])),
])
def test_parse_ssh_accepts(cmd, want):
    assert pcagent.parse_ssh(cmd) == want

@pytest.mark.parametrize("cmd", ["open", "close", "_run r261211-101010-abcdef", "poll r1", "log r261211-101010-abcdef -1",
                                 "git-receive-pack '.local/share/watchdog-pc/../x.git'",
                                 "git-receive-pack '/tmp/demo.git'", "sync-put demo Bad " + "0" * 64, "submit", "",
                                 "seed-has", "seed-has Demo", "seed-has ../x", "seed-has demo extra"])
def test_parse_ssh_refuses(cmd):
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.parse_ssh(cmd)
    assert e.value.code == "bad-request"

@pytest.mark.parametrize("field,bad", [
    ("cmd", ["../x"]), ("cmd", ["/bin/sh"]), ("cmd", []), ("cmd", ["bin/x\x00"]), ("env", {"A": "x\ny"}),
    ("env", {"a-b": "x"}), ("sync", ["Bad"]), ("priority", "now"), ("sha", "zz"), ("mem_mb", 10), ("slots", 0),
    ("deadline_s", 10), ("cond", {"power": "yes", "net": ""}), ("cond", {"power": False, "net": "300.0.0.0/8"}),
    ("pc_name", ""), ("pc_name", "a b"), ("pc_name", "a/b"), ("pc_name", "x" * 33), ("pc_name", "한글"), ("pc_name", 3),
    ("pc_name", None),
])
def test_validate_submit_refuses(field, bad):
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.validate_submit({**REQ, field: bad})
    assert e.value.code == "bad-request"
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.validate_submit({**REQ, "proto": 9})
    assert e.value.code == "proto"

def test_validate_submit_requires_the_pc_name():
    req = {k: v for k, v in REQ.items() if k != "pc_name"}
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.validate_submit(req)
    assert e.value.code == "bad-request"
    assert pcagent.validate_submit({**REQ, "pc_name": "A_b-9" + "x" * 27})["pc_name"] == "A_b-9" + "x" * 27

def test_validate_submit_normalizes():
    assert pcagent.validate_submit(dict(REQ))["cmd"] == ["bin/claude-test", "--here"]

def test_admit_keeps_one_merge_place():
    m, s = {"priority": "merge"}, {"priority": "session"}
    assert pcagent.admit([], "session", 1) == "busy"                 # 자리 1 이면 머지 몫만
    assert pcagent.admit([], "merge", 1) is None
    assert pcagent.admit([s], "batch", 3) is None and pcagent.admit([s, s], "batch", 3) == "busy"
    assert pcagent.admit([s, s], "merge", 3) is None and pcagent.admit([m], "merge", 3) == "busy"
    assert pcagent.admit([m, s, s], "merge", 3) == "busy"


def test_line_runs_take_the_whole_pc():
    """한 줄의 실행은 PC 를 통째로 쓴다(이슈 #20701) — 급도 자리 수도 안 본다."""
    for prio in pcagent.PRIORITIES:
        assert pcagent.admit([], prio, 3, line=True) is None
        for other in pcagent.PRIORITIES:
            assert pcagent.admit([{"priority": other}], prio, 3, line=True) == "busy"
            assert pcagent.admit([{"priority": other, "line": True}], prio, 3) == "busy"


def test_submit_line_is_a_bool_and_optional():
    assert pcagent.validate_submit(dict(REQ))["line"] is False
    assert pcagent.validate_submit({**REQ, "line": True})["line"] is True
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.validate_submit({**REQ, "line": "1"})
    assert e.value.code == "bad-request"

def test_needs_and_conditions():
    got = pcagent.needs_missing(["python>=3.11", "python>=9.0", "git", "nosuchtool", "json"], version=(3, 12),
                                which=lambda w: "/usr/bin/git" if w == "git" else None)
    assert got == ["python>=9.0", "nosuchtool"]
    assert pcagent.cond_refusal({"power": True, "net": ""}, None, []) == "power"
    assert pcagent.cond_refusal({"power": False, "net": "192.0.2.0/24"}, True, ["198.51.100.1"]) == "net"
    assert pcagent.cond_refusal({"power": True, "net": "192.0.2.0/24"}, True, ["192.0.2.9"]) is None

def _java(out, rc=0, path="/usr/bin/java"):
    """`java -version` 대역 — 표준 오류에 버전 줄을 쓴다."""
    return lambda argv, timeout=60, input=None: (rc, "", out) if argv[1:] == ["-version"] else (1, "", "")

@pytest.mark.parametrize("text,want", [
    ('openjdk version "17.0.9" 2023-10-17\nOpenJDK Runtime', "17.0"), ('java version "1.8.0_392"\n', "8.0"),
    ('openjdk version "21" 2023-09-19\n', "21.0"), ('openjdk version "11.0.21" 2023-10-17 LTS\n', "11.0"),
    ('openjdk version "21-ea" 2023-09-19\n', "21.0"), ('garbage\n', None), ('', None)])
def test_java_version_reads_the_major(text, want):
    got = pcagent.java_tool({}, which=lambda w: "/usr/bin/java", runner=_java(text))
    assert (got or {}).get("version") == want
    if want:
        assert got["path"] == "/usr/bin/java"

def test_java_tool_prefers_java_home_and_reads_none_without_java(tmp_path):
    home = tmp_path / "jdk"
    (home / "bin").mkdir(parents=True)
    exe = home / "bin" / "java"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    seen = []
    def run(argv, timeout=60, input=None):
        seen.append(argv[0])
        return 0, "", 'openjdk version "21.0.1"\n'
    got = pcagent.java_tool({"JAVA_HOME": str(home)}, which=lambda w: "/usr/bin/java", runner=run)
    assert got == {"path": str(exe), "version": "21.0"} and seen == [str(exe)]
    for bad in (str(tmp_path / "none"), "sync:jdk17", "jdk/relative", str(tmp_path)):      # 깨진 JAVA_HOME 은 PATH 로 가지 않는다
        assert pcagent.java_tool({"JAVA_HOME": bad}, which=lambda w: "/usr/bin/java",
                                 runner=_java('openjdk version "17.0.9"\n')) is None
    nonexec = tmp_path / "jdk2"
    (nonexec / "bin").mkdir(parents=True)
    (nonexec / "bin" / "java").write_text("#!/bin/sh\n")
    assert pcagent.java_tool({"JAVA_HOME": str(nonexec)}, which=lambda w: "/usr/bin/java",
                             runner=_java('openjdk version "17.0.9"\n')) is None
    assert pcagent.java_tool({}, which=lambda w: "/usr/bin/java",
                             runner=_java('openjdk version "17.0.9"\n'))["path"] == "/usr/bin/java"   # env 에 JAVA_HOME 이 없으면 PATH
    assert pcagent.java_tool({}, which=lambda w: None, runner=_java("")) is None
    assert pcagent.java_tool({}, which=lambda w: "/usr/bin/java", runner=lambda *a, **k: (127, "", "")) is None

def test_needs_java_compares_the_major_and_never_calls_live_tools(monkeypatch):
    monkeypatch.setattr(pcagent, "live_tools", lambda **kw: pytest.fail("java 는 live_tools 를 부르지 않는다"))
    kw = dict(which=lambda w: "/usr/bin/java", runner=_java('openjdk version "17.0.9"\n'), env={})
    assert pcagent.needs_missing(["java>=17.0", "java>=11.0"], **kw) == []
    assert pcagent.needs_missing(["java>=21.0", "java>=17.1"], **kw) == ["java>=21.0", "java>=17.1"]
    assert pcagent.needs_missing(["java>=8.0"], which=lambda w: None, runner=_java(""), env={}) == ["java>=8.0"]
    assert pcagent.needs_missing(["java>=17.0"], tools={"java": {"path": "/x", "version": "21.0"}}) == []
    assert pcagent.needs_missing(["java>=17.0"], tools={"java": None}) == ["java>=17.0"]
    assert pcagent.needs_missing(["java>=17.0"], tools={"java": {"path": "/x", "version": None}}) == ["java>=17.0"]

def test_submit_judges_java_with_the_request_env(pc, monkeypatch):
    """종류 env 의 `JAVA_HOME` 으로 `$JAVA_HOME/bin/java` 를 먼저 본다 — 요청 env 를 `needs_missing` 에 넘긴다."""
    seen = {}
    monkeypatch.setattr(pcagent, "needs_missing", lambda needs, **kw: seen.update(kw) or [])
    root, sha, tree, _ = pc
    _submit(root, sha, tree, Sd(), env={"JAVA_HOME": "/opt/jdk21"}, needs=["java>=17.0"])
    assert seen.get("env") == {"JAVA_HOME": "/opt/jdk21"}

def test_unit_argv_shape():
    a = pcagent.unit_argv(REQ["id"], "/opt/r", pcagent.validate_submit(dict(REQ)), {"B": "2", "A": "1"},
                          "/opt/pcagent.py", "/usr/bin/python3")
    assert a[:3] == ["systemd-run", "--user", "--unit=watchdog-pc-r261211-101010-abcdef"]
    assert "--property=MemoryMax=1024M" in a and "--property=RuntimeMaxSec=600" in a and "--collect" not in a
    assert [x for x in a if x.startswith("--setenv=")] == ["--setenv=A=1", "--setenv=B=2"]
    assert a[-4:] == ["/usr/bin/python3", "/opt/pcagent.py", "_run", REQ["id"]]


# ── 흐름(Task 7): git 은 진짜(임시 저장소), systemd 는 가짜 runner ─────────────────

def _git(cwd, *a):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *a], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def pc(tmp_path):
    """PC 뿌리 + 한 커밋을 inbox 에 push 한 저장소. 돌려주는 값: (root, sha, tree, src)."""
    root = tmp_path / "pc"
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-q", "-b", "main")
    _git(src, "config", "user.email", "t@t"); _git(src, "config", "user.name", "t")
    (src / "bin").mkdir()
    (src / "bin" / "job").write_text("#!/bin/sh\necho job-out \"$@\" \"$A\"\nexit 3\n")
    (src / "bin" / "job").chmod(0o755)
    _git(src, "add", "."); _git(src, "commit", "-qm", "c")
    inbox = pcagent.receive_pack_argv(str(root), "demo")[-1]
    sha, tree = _git(src, "rev-parse", "HEAD"), _git(src, "rev-parse", "HEAD^{tree}")
    _git(src, "push", "-q", inbox, f"{sha}:refs/pcrun/run/{REQ['id']}")
    return root, sha, tree, src


class Sd:
    """가짜 systemctl·systemd-run — 띄운 유닛은 `active`, `stop` 하면 `inactive`."""
    def __init__(self):
        self.calls, self.units = [], {}

    def __call__(self, argv, timeout=60, input=None):
        if argv[0] == "systemd-run":
            self.calls.append(argv); self.units[argv[2].split("=", 1)[1]] = "active"; return 0, "", ""
        if argv[:3] == ["systemctl", "--user", "show"]:
            return 0, f"ActiveState={self.units.get(argv[-1], 'inactive')}\nResult=success\n", ""
        if argv[:3] == ["systemctl", "--user", "stop"]:
            self.units[argv[-1]] = "inactive"; return 0, "", ""
        if argv[:3] == ["systemctl", "--user", "reset-failed"]:
            return 0, "", ""
        return pcagent.default_runner(argv, timeout=timeout, input=input)


STAT = {"mains": None, "addrs": [], "accepting": True}
MEM_PLENTY = lambda: 64 << 10                                                         # MB — 호스트 /proc 을 안 읽는다


def _submit(root, sha, tree, sd, **over):
    req = {**REQ, "sha": sha, "tree": tree, "cmd": ["bin/job"], "sync": [], "env": {}, **over}
    return pcagent.submit(str(root), req, runner=sd, now=1.0, stat_fn=lambda: STAT, disk_free=lambda p: 100 << 30,
                          mem_fn=MEM_PLENTY)


def test_submit_requires_the_pushed_sha(pc):
    root, sha, tree, _ = pc
    got = _submit(root, "c" * 40, tree, Sd())
    assert got["ok"] is False and got["code"] == "bad-request" and "push" in got["reason"]
    assert not (root / "runs" / REQ["id"]).exists()


def test_submit_launches_one_unit_and_poll_closes_it(pc):
    root, sha, tree, _ = pc
    sd = Sd()
    got = _submit(root, sha, tree, sd, slots=2)
    assert got == {"ok": True, "id": REQ["id"], "state": "running"}
    assert len(sd.calls) == 1 and sd.calls[0][-2:] == ["_run", REQ["id"]]
    assert _submit(root, sha, tree, sd)["state"] == "running" and len(sd.calls) == 1     # 같은 id 는 poll 처럼
    rid2 = "r261211-101010-000002"
    assert _submit(root, sha, tree, sd, id=rid2)["code"] == "busy"                         # 자리 2 = 머지 몫 + 하나
    assert pcagent.run_unit(str(root), REQ["id"], runner=sd) == 0
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    p = pcagent.poll(str(root), REQ["id"], runner=sd)
    assert (p["state"], p["rc"]) == ("done", 3)
    out = io.BytesIO()
    pcagent.log_bytes(str(root), REQ["id"], 0, out)
    assert out.getvalue().startswith(b"job-out")
    assert not (root / "runs" / REQ["id"] / "wt").exists()                                # 워크트리는 치운다


def test_refusals_in_order(pc):
    root, sha, tree, _ = pc
    pcagent.set_accepting(str(root), False)
    assert _submit(root, sha, tree, Sd())["code"] == "closed"
    pcagent.set_accepting(str(root), True)
    assert _submit(root, sha, tree, Sd(), cond={"power": True, "net": ""})["code"] == "power"
    assert _submit(root, sha, tree, Sd(), needs=["nosuchtool-xyz"])["code"] == "needs"
    assert _submit(root, sha, tree, Sd(), sync=["p"])["code"] == "bad-request"            # 받은 sync 가 없다
    base = {**REQ, "sha": sha, "tree": tree, "cmd": ["bin/job"], "sync": [], "env": {}}
    got = pcagent.submit(str(root), base, runner=Sd(), now=1.0, stat_fn=lambda: STAT, disk_free=lambda p: 1,
                         mem_fn=MEM_PLENTY)
    assert got["code"] == "disk"
    got = pcagent.submit(str(root), base, runner=Sd(), now=1.0, stat_fn=lambda: STAT, disk_free=lambda p: 100 << 30,
                         mem_fn=lambda: pcagent.MEM_FLOOR_MB + REQ["mem_mb"] - 1)
    assert got["code"] == "memory"
    assert not (root / "runs").exists() or not any((root / "runs").iterdir())             # 거절은 상태를 안 남긴다


def test_launch_failure_is_lost_and_error(pc):
    root, sha, tree, _ = pc

    def broken(argv, timeout=60, input=None):
        if argv[0] == "systemd-run":
            return 1, "", "Failed to connect to bus: No medium found\nmore\n"
        return Sd()(argv, timeout=timeout, input=input)
    got = _submit(root, sha, tree, broken)
    assert got["ok"] is False and got["code"] == "error"
    st = json.loads((root / "runs" / REQ["id"] / "state.json").read_text())
    assert st["state"] == "lost" and st["end_reason"] == "launch-failed: Failed to connect to bus: No medium found"


def test_cancel_marks_and_poll_closes_as_cancelled(pc):
    root, sha, tree, _ = pc
    sd = Sd()
    _submit(root, sha, tree, sd)
    assert pcagent.cancel(str(root), REQ["id"], runner=sd)["ok"] is True
    assert pcagent.poll(str(root), REQ["id"], runner=sd)["state"] == "cancelled"


def test_poll_unknown_id_is_bad_request(tmp_path):
    got = pcagent.poll(str(tmp_path), REQ["id"], runner=Sd())
    assert got["ok"] is False and got["code"] == "bad-request"


def test_tree_mismatch_runs_nothing(pc):
    root, sha, _tree, _ = pc
    sd = Sd()
    _submit(root, sha, "d" * 40, sd)
    pcagent.run_unit(str(root), REQ["id"], runner=sd)
    end = json.loads((root / "runs" / REQ["id"] / "end.json").read_text())
    assert end == {"rc": None, "end_reason": "tree-mismatch"}
    assert not (root / "runs" / REQ["id"] / "out.log").exists()
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    assert pcagent.poll(str(root), REQ["id"], runner=sd)["state"] == "lost"


def test_tmp_place_prefers_roomy_tmpfs(tmp_path, monkeypatch):
    monkeypatch.setattr(pcagent, "TMP_PARENT", str(tmp_path / "shm-%d"))     # 진짜 /tmp 에 안 만든다
    mounts = tmp_path / "mounts"
    mounts.write_text("tmpfs /tmp tmpfs rw,nosuid 0 0\n/dev/nvme0n1p2 / ext4 rw 0 0\n")
    assert pcagent.tmpfs_free("/tmp", mounts=str(mounts), statvfs=lambda p: os.statvfs(str(tmp_path))) is not None
    mounts.write_text("/dev/nvme0n1p2 / ext4 rw 0 0\n")
    assert pcagent.tmpfs_free("/tmp", mounts=str(mounts)) is None
    rid = REQ["id"]
    got = pcagent.tmp_place(str(tmp_path / "pc"), rid, 1024, free=8 << 30)
    assert got == str(tmp_path / ("shm-%d" % os.getuid()) / rid)
    assert pcagent.tmp_place(str(tmp_path / "pc"), rid, 6144, free=5 << 30) == str(tmp_path / "pc" / "runs" / rid / "tmp")
    assert pcagent.tmp_place(str(tmp_path / "pc"), rid, 1024, free=None) == str(tmp_path / "pc" / "runs" / rid / "tmp")


def test_tmpfs_place_goes_away_when_the_run_closes(pc, monkeypatch, tmp_path):
    root, sha, tree, _ = pc
    monkeypatch.setattr(pcagent, "TMP_PARENT", str(tmp_path / "shm-%d"))
    monkeypatch.setattr(pcagent, "tmpfs_free", lambda *a, **k: 64 << 30)
    sd = Sd()
    _submit(root, sha, tree, sd)
    tmp = tmp_path / ("shm-%d" % os.getuid()) / REQ["id"]
    assert tmp.is_dir() and any(a == "--setenv=TMPDIR=" + str(tmp) for a in sd.calls[0])
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    pcagent.poll(str(root), REQ["id"], runner=sd)
    assert not tmp.exists()


def test_finished_runs_older_than_three_days_are_cleared(pc):
    root, sha, tree, _ = pc
    sd = Sd()
    _submit(root, sha, tree, sd)
    pcagent.cancel(str(root), REQ["id"], runner=sd)
    assert pcagent.poll(str(root), REQ["id"], runner=sd)["state"] == "cancelled"
    inbox = str(root / "demo.git")
    rid2 = "r261211-101010-000002"
    later = {**REQ, "id": rid2, "sha": sha, "tree": tree, "cmd": ["bin/job"], "sync": [], "env": {}}
    _git(inbox, "update-ref", f"refs/pcrun/run/{rid2}", sha)
    pcagent.submit(str(root), later, runner=sd, now=time.time() + 3.5 * 86400, stat_fn=lambda: STAT,
                   disk_free=lambda p: 100 << 30, mem_fn=MEM_PLENTY)
    assert not (root / "runs" / REQ["id"]).exists() and (root / "runs" / rid2).exists()
    assert _git(inbox, "for-each-ref", "refs/pcrun/run/").count("refs/pcrun/run/") == 1


def test_sync_put_has_and_env(tmp_path, pc):
    root = pc[0]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        data = b"Zqxvortex\n"
        info = tarfile.TarInfo("names"); info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    raw = buf.getvalue(); dig = hashlib.sha256(raw).hexdigest()
    assert pcagent.sync_has(str(root), "demo", "names", dig) == {"ok": True, "same": False}
    assert pcagent.sync_put(str(root), "demo", "names", dig, io.BytesIO(raw))["ok"] is True
    assert pcagent.sync_has(str(root), "demo", "names", dig)["same"] is True
    assert (root / "sync" / "demo" / "names").read_bytes() == b"Zqxvortex\n"
    env = pcagent.run_env(str(root), {**REQ, "env": {"X": "sync:names"}}, {"PATH": "/usr/bin", "HOME": "/opt/h"})
    assert env["X"] == str(root / "sync" / "demo" / "names") and env["WATCHDOG_PCRUN_INSIDE"] == "1"
    assert env["WATCHDOG_PCRUN_PC"] == "1"                     # PC 에서 돈다는 표지 — 레인 시한 1800 이 이것을 본다
    assert env["WATCHDOG_PCRUN_PC_NAME"] == "pc-a"             # 등록 이름 — 「실행 위치」 줄이 쓴다(PC 표지와 값이 다른 새 이름)
    env = pcagent.run_env(str(root), {**REQ, "env": {"WATCHDOG_PCRUN_PC_NAME": "evil"}}, {"PATH": "/usr/bin"})
    assert env["WATCHDOG_PCRUN_PC_NAME"] == "pc-a"             # 요청 env 가 덮지 못한다
    assert env["LANG"] == "C.UTF-8" and env["TMPDIR"] == str(root / "runs" / REQ["id"] / "tmp")


def test_sync_put_wrong_digest_keeps_the_old_copy(pc):
    root = pc[0]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        d = tarfile.TarInfo("names"); d.type = tarfile.DIRTYPE
        tf.addfile(d)
        info = tarfile.TarInfo("names/a"); info.size = 1
        tf.addfile(info, io.BytesIO(b"1"))
    raw = buf.getvalue()
    assert pcagent.sync_put(str(root), "demo", "names", hashlib.sha256(raw).hexdigest(), io.BytesIO(raw))["ok"]
    got = pcagent.sync_put(str(root), "demo", "names", "0" * 64, io.BytesIO(raw))
    assert got["ok"] is False and got["code"] == "bad-request"
    assert (root / "sync" / "demo" / "names" / "a").read_bytes() == b"1"


def _evil_tar(member, kind=tarfile.REGTYPE):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        ok = tarfile.TarInfo("names/ok"); ok.size = 1
        tf.addfile(ok, io.BytesIO(b"1"))
        info = tarfile.TarInfo(member); info.type = kind
        if kind == tarfile.SYMTYPE:
            info.linkname = "/etc"
        tf.addfile(info, io.BytesIO(b""))
    return buf.getvalue()


@pytest.mark.parametrize("member,kind", [
    ("../evil", tarfile.REGTYPE), ("names/../../evil", tarfile.REGTYPE), ("/tmp/evil", tarfile.REGTYPE),
    ("other", tarfile.REGTYPE), ("names/link", tarfile.SYMTYPE),
])
def test_sync_put_refuses_escaping_members(pc, member, kind):
    root = pc[0]
    raw = _evil_tar(member, kind)
    dig = hashlib.sha256(raw).hexdigest()
    got = pcagent.sync_put(str(root), "demo", "names", dig, io.BytesIO(raw))
    assert got["ok"] is False and got["code"] == "bad-request"
    assert not (root / "evil").exists() and not (root / "sync" / "evil").exists()
    assert not (root / "sync" / "demo" / "names").exists()                               # 하나라도 어긋나면 통째로 안 받는다
    assert pcagent.sync_has(str(root), "demo", "names", dig)["same"] is False            # 받은 것으로 적히지 않는다


def test_main_streams_log_without_json(pc, monkeypatch, capsysbinary):
    root, sha, tree, _ = pc
    monkeypatch.setattr(pcagent, "ROOT", str(root))
    (root / "runs" / REQ["id"]).mkdir(parents=True)
    (root / "runs" / REQ["id"] / "out.log").write_bytes(b"abc\xffdef")
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "log %s 2" % REQ["id"]}) == 0
    assert capsysbinary.readouterr().out == b"c\xffdef"


def test_main_submit_decodes_base64url(pc, monkeypatch, capsys):
    root = pc[0]
    monkeypatch.setattr(pcagent, "ROOT", str(root))
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/0")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/0/bus")
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "submit not*base64"}) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "bad-request"
    bad = base64.urlsafe_b64encode(json.dumps({**REQ, "proto": 9}).encode()).decode().rstrip("=")
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "submit " + bad}) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "proto"


def test_receive_pack_argv_makes_a_bare_inbox(tmp_path):
    argv = pcagent.receive_pack_argv(str(tmp_path / "pc"), "demo")
    assert argv == ["git", "receive-pack", str(tmp_path / "pc" / "demo.git")]
    assert _git(argv[-1], "rev-parse", "--is-bare-repository") == "true"


# ── 씨앗(판 4) ──────────────────────────────────────────────────────────────

def test_seed_has_lists_keep_then_newest_run_commits(pc):
    """씨앗이 먼저, 실행 ref 는 이름 역순(새것 먼저), 겹침 없이 — 관제소가 제게 있는 커밋이 하나라도 있는지 본다."""
    root, sha, _tree, src = pc
    run = pcagent.default_runner
    assert pcagent.seed_has(str(root), "demo", runner=run) == {"ok": True, "has": False, "shas": [sha]}   # 실행 ref 만
    assert pcagent.seed_has(str(root), "nope", runner=run) == {"ok": True, "has": False, "shas": []}     # inbox 가 없다
    assert not (root / "nope.git").exists()                                                  # 묻기가 만들지 않는다
    _git(src, "commit", "-q", "--allow-empty", "-m", "d")
    newer = _git(src, "rev-parse", "HEAD")
    _git(src, "push", "-q", str(root / "demo.git"), f"{newer}:refs/pcrun/run/r261212-101010-abcdef")
    assert pcagent.seed_has(str(root), "demo", runner=run)["shas"] == [newer, sha]
    _git(str(root / "demo.git"), "update-ref", "refs/pcrun/keep/head", sha)
    assert pcagent.seed_has(str(root), "demo", runner=run) == {"ok": True, "has": True, "shas": [sha, newer]}
    got = pcagent.seed_has(str(root), "demo", runner=lambda argv, timeout=60, input=None: (128, "", "fatal: bad\n"))
    assert got == {"ok": False, "code": "error", "reason": "씨앗 ref 를 못 읽었다: fatal: bad"}


def test_main_seed_has_over_ssh(pc, monkeypatch, capsys):
    root, sha, _tree, _ = pc
    monkeypatch.setattr(pcagent, "ROOT", str(root))
    _git(str(root / "demo.git"), "update-ref", "refs/pcrun/keep/head", sha)
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "seed-has demo"}) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "has": True, "shas": [sha]}
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "seed-has Bad"}) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "bad-request"


def test_run_fetches_keep_refs_into_the_work_repo_and_gc_keeps_them(pc):
    """실행 ref 는 3일 뒤 inbox·작업 저장소 둘 다에서 지우지만 씨앗은 남는다 — 남은 ref 가 없으면 다음 push 가 저장소
    전체를 다시 보낸다(판 4 실측 535 MiB)."""
    root, sha, tree, _ = pc
    inbox = str(root / "demo.git")
    _git(inbox, "update-ref", "refs/pcrun/keep/head", sha)
    sd = Sd()
    _submit(root, sha, tree, sd)
    pcagent.run_unit(str(root), REQ["id"], runner=sd)
    work = str(root / "repo" / "demo")
    assert _git(work, "rev-parse", "refs/pcrun/keep/head") == sha
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    assert pcagent.poll(str(root), REQ["id"], runner=sd)["state"] == "done"
    pcagent._gc(str(root), sd, time.time() + 3.5 * 86400)
    assert not (root / "runs" / REQ["id"]).exists()
    for repo in (inbox, work):
        assert _git(repo, "for-each-ref", "--format=%(refname)", "refs/pcrun/") == "refs/pcrun/keep/head"
    assert pcagent.maintain(str(root), "demo", runner=pcagent.default_runner) == 0      # 손질도 씨앗을 건드리지 않는다
    assert _git(inbox, "rev-parse", "refs/pcrun/keep/head") == sha
    assert _git(inbox, "cat-file", "-t", sha) == "commit"


def test_run_without_any_keep_ref_still_fetches(pc):
    """맞는 씨앗이 없는 glob refspec 도 git 이 받는다 — 씨앗 없는 inbox 의 실행이 막히지 않는다."""
    root, sha, tree, _ = pc
    sd = Sd()
    _submit(root, sha, tree, sd)
    pcagent.run_unit(str(root), REQ["id"], runner=sd)
    end = json.loads((root / "runs" / REQ["id"] / "end.json").read_text())
    assert end == {"rc": 3, "end_reason": None}


def test_receive_pack_argv_turns_off_autogc_on_new_and_existing_inboxes(tmp_path):
    root = tmp_path / "pc"
    inbox = pcagent.receive_pack_argv(str(root), "demo")[-1]
    assert _git(inbox, "config", "--get", "receive.autogc") == "false"
    old = root / "old.git"
    _git(str(tmp_path), "init", "-q", "--bare", str(old))                   # 판 4 앞에 만든 inbox
    assert pcagent.receive_pack_argv(str(root), "old")[-1] == str(old)
    assert _git(str(old), "config", "--get", "receive.autogc") == "false"
    before = (old / "config").stat().st_mtime_ns
    pcagent.receive_pack_argv(str(root), "old")
    assert (old / "config").stat().st_mtime_ns == before                    # 이미 그 값이면 쓰지 않는다


# ── 받는 저장소 손질(판 4) ─────────────────────────────────────────────────

class Rec:
    """부른 argv 만 적는 가짜 runner."""
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, argv, timeout=60, input=None):
        self.calls.append((argv, timeout))
        return self.rc, "", "boom" if self.rc else ""


def test_maintenance_launches_once_per_period_per_inbox(tmp_path):
    """하루 한 번 inbox 마다 손질 유닛을 띄운다 — 새 inbox 는 만든 때가 표지라 하루 뒤가 처음이다. 띄우기만 하고
    repack 은 dispatch 잠금 밖의 유닛에서 돈다."""
    root = tmp_path / "pc"
    pcagent.receive_pack_argv(str(root), "demo")
    t0 = os.stat(root / "demo.git" / pcagent.MAINT_STAMP).st_mtime
    rec = Rec()
    pcagent._gc(str(root), rec, t0 + 60, "/opt/pcagent.py", "/usr/bin/python3")
    assert rec.calls == []                                                   # 새 inbox — 아직 하루가 안 됐다
    later = t0 + pcagent.MAINT_EVERY_S + 1
    pcagent._gc(str(root), rec, later, "/opt/pcagent.py", "/usr/bin/python3")
    assert [a for a, _ in rec.calls] == [pcagent.maint_argv(str(root), "demo", "/opt/pcagent.py", "/usr/bin/python3")]
    argv = rec.calls[0][0]
    assert argv[:3] == ["systemd-run", "--user", "--unit=watchdog-pc-maint-demo"] and argv[-2:] == ["_maint", "demo"]
    pcagent._gc(str(root), rec, later + 3600, "/opt/pcagent.py", "/usr/bin/python3")
    assert len(rec.calls) == 1                                               # 같은 하루 안 — 다시 안 띄운다
    failing = Rec(rc=1)
    pcagent._gc(str(root), failing, later + pcagent.MAINT_EVERY_S + 1, "/opt/pcagent.py", "/usr/bin/python3")
    assert len(failing.calls) == 1                                           # 띄우기가 실패해도 _gc 는 지나간다
    pcagent._gc(str(root), failing, later + pcagent.MAINT_EVERY_S + 2, "/opt/pcagent.py", "/usr/bin/python3")
    assert len(failing.calls) == 1                                           # 실패해도 표지는 바뀌었다


def test_inbox_from_before_pan4_without_a_stamp_is_due_at_once(tmp_path):
    root = tmp_path / "pc"
    root.mkdir()
    _git(str(tmp_path), "init", "-q", "--bare", str(root / "old.git"))
    (root / "not-a-repo.txt").write_text("")
    rec = Rec()
    pcagent._gc(str(root), rec, time.time(), "/a", "/p")
    assert [a[-1] for a, _ in rec.calls] == ["old"]


def test_maintain_runs_geometric_repack_then_prune_and_ignores_failures(tmp_path, capsys):
    root = tmp_path / "pc"
    pcagent.receive_pack_argv(str(root), "demo")
    rec = Rec(rc=1)
    assert pcagent.maintain(str(root), "demo", runner=rec) == 0
    inbox = str(root / "demo.git")
    assert rec.calls == [(["git", "-C", inbox, "repack", "-d", "-l", "--geometric=2", "-q"], pcagent.GIT_TIMEOUT_S),
                         (["git", "-C", inbox, "prune", "--expire=2.weeks.ago"], pcagent.GIT_TIMEOUT_S)]
    assert "repack rc=1 — boom" in capsys.readouterr().out
    assert pcagent.maintain(str(root), "nope", runner=rec) == 0 and len(rec.calls) == 2      # 없는 inbox 는 건너뛴다


def test_maint_verb_is_local_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "_maint demo"}) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "bad-request"
    assert pcagent.main(["pcagent", "_maint", "Bad"], {}) == 1
    capsys.readouterr()
    assert pcagent.main(["pcagent", "_maint", "demo"], {}) == 0                              # inbox 가 없으면 할 일 없음


def _members(raw):
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        return sorted((m.name, m.type) for m in tf.getmembers())

def test_results_streams_only_plain_files_after_the_run_ends(pc):
    root, sha, tree, _ = pc
    sd = Sd()
    _submit(root, sha, tree, sd)
    out_dir = root / "runs" / REQ["id"] / "out"
    assert out_dir.is_dir()                                                    # submit 이 만든다
    assert pcagent.results(str(root), REQ["id"], io.BytesIO())["code"] == "bad-request"     # 아직 돈다
    (out_dir / "shots").mkdir()
    (out_dir / "shots" / "a.png").write_bytes(b"png")
    os.symlink("/etc/hostname", out_dir / "link")
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    pcagent.poll(str(root), REQ["id"], runner=sd)                              # 닫힌다(lost — end.json 없음)
    buf = io.BytesIO()
    assert pcagent.results(str(root), REQ["id"], buf) is None
    assert _members(buf.getvalue()) == [("out", tarfile.DIRTYPE), ("out/shots", tarfile.DIRTYPE),
                                        ("out/shots/a.png", tarfile.REGTYPE)]

def test_results_refuses_unknown_and_too_big(pc, monkeypatch):
    root, sha, tree, _ = pc
    assert pcagent.results(str(root), "r261211-101010-ffffff", io.BytesIO())["code"] == "bad-request"
    sd = Sd()
    _submit(root, sha, tree, sd)
    (root / "runs" / REQ["id"] / "out" / "big").write_bytes(b"x" * 2048)
    sd.units["watchdog-pc-" + REQ["id"]] = "inactive"
    pcagent.poll(str(root), REQ["id"], runner=sd)
    monkeypatch.setattr(pcagent, "RESULTS_MAX", 1024)
    buf = io.BytesIO()
    assert pcagent.results(str(root), REQ["id"], buf)["code"] == "too-big" and buf.getvalue() == b""

def test_run_env_points_the_capture_place_into_the_run(pc):
    root = pc[0]
    env = pcagent.run_env(str(root), {**REQ, "env": {"WATCHDOG_PCRUN_OUT": "/tmp/x"}}, {"PATH": "/usr/bin"})
    assert env["WATCHDOG_PCRUN_OUT"] == str(root / "runs" / REQ["id"] / "out")              # 요청이 못 덮는다

def test_unpack_members_allows_an_empty_bundle_only_when_asked(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz"):
        pass
    with tarfile.open(fileobj=io.BytesIO(buf.getvalue()), mode="r:gz") as tf:
        pcagent.unpack_members(tf, str(tmp_path), "out", allow_empty=True)
    with tarfile.open(fileobj=io.BytesIO(buf.getvalue()), mode="r:gz") as tf:
        with pytest.raises(pcagent.Refusal):
            pcagent.unpack_members(tf, str(tmp_path), "out")
