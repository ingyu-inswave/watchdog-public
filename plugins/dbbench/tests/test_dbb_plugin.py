"""DB 작업대 플러그인 등록(이슈 #20183) — 등록은 디스크도 프로세스도 건드리지 않는다."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # dbb_fake
import plugin_registry  # noqa: E402


def _registered():
    spec = importlib.util.spec_from_file_location("wdplugin_dbbench_t", os.path.join(_PLUGIN, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reg = plugin_registry.Reg("dbbench")
    mod.register(reg)
    return reg


def test_register_touches_no_disk_and_spawns_nothing(tmp_path, monkeypatch):
    d = tmp_path / "dbb"
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(d))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"등록이 프로세스를 띄웠다: {a!r}"))
    _registered()
    assert not d.exists()


def test_integ_file_is_not_collected_by_the_lane():
    """엔진 통합 시험(`integ_engines.py`, 설계 10.2)은 관제소 레인이 모으지 않는다 — 실DB·JVM 이 든다.

    폴더로 돌리면 pytest 기본 꼴(`test_*.py`·`*_test.py`)만 모으므로 이름이 그 꼴이 아니고 `pytest.ini` 가 꼴을 넓히지 않아야 한다.
    부르는 길은 `bin/dbbench-integ` 하나다(파일을 명령줄로 주면 모인다).
    """
    import configparser
    tests = os.path.dirname(os.path.abspath(__file__))
    name = "integ_engines.py"
    assert os.path.isfile(os.path.join(tests, name))
    assert not name.startswith("test_") and not name.endswith("_test.py")
    ini = configparser.ConfigParser()
    ini.read(os.path.join(os.path.dirname(os.path.dirname(_PLUGIN)), "pytest.ini"), encoding="utf-8")
    assert ini.has_section("pytest")
    assert not ini.has_option("pytest", "python_files")


# ---------------------------------------------------------------- 컨테이너 레인 명령(docker 없이 순수 조각만)

def _load_bin(name):
    import importlib.machinery
    loader = importlib.machinery.SourceFileLoader("dbb_bin_" + name.replace("-", "_"), os.path.join(_PLUGIN, "bin", name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


_READY_LOGS = ("DATABASE IS READY TO USE!\n"
               "[Server] /usr/sbin/mysqld: ready for connections. Version: '8.4' socket: '/x.sock'  port: 3306  MySQL\n"
               "SQL Server is now ready for client connections. This is an informational message only.\n"
               "(*) Setup has completed.\n")


class _FakeDocker:
    """`subprocess.run` 대역 — docker 하위 명령마다 답하고, `run` 순간의 env 파일 권한·내용을 붙잡는다."""

    def __init__(self, existing=()):
        self.names = set(existing)
        self.calls = []
        self.env_seen = {}

    def __call__(self, argv, **kw):
        assert argv[0] == "docker", argv
        self.calls.append(list(argv))
        sub, out = argv[1], ""
        if sub == "ps":
            out = "\n".join(sorted(self.names)) + "\n"
        elif sub == "run":
            name = argv[argv.index("--name") + 1]
            env_file = argv[argv.index("--env-file") + 1]
            with open(env_file, encoding="utf-8") as f:
                self.env_seen[name] = (os.stat(env_file).st_mode & 0o777, f.read(), env_file)
            self.names.add(name)
            out = "c0ffee\n"
        elif sub == "logs":
            out = _READY_LOGS
        elif sub == "inspect":
            out = "true\n"
        elif sub == "rm":
            self.names.discard(argv[-1])
        return subprocess.CompletedProcess(argv, 0, out, "")


def test_testdb_parse_defaults_and_rejects():
    t = _load_bin("dbbench-testdb")
    assert t.parse(["up"]).engines == list(t.ENGINES) == ["oracle", "mariadb", "mysql", "postgresql", "mssql", "db2"]
    assert t.parse(["up", "mysql", "db2", "mysql"]).engines == ["mysql", "db2"]
    assert t.parse(["json", "--out", "/x/c.json"]).out == "/x/c.json"
    for bad in (["up", "sqlite"], ["down", "mysql"], ["nuke"]):
        with pytest.raises(SystemExit):
            t.parse(bad)
    assert t.default_out({"XDG_RUNTIME_DIR": "/run/user/7"}) == "/run/user/7/dbbench-it/conns.json"
    with pytest.raises(t.TestDbError):
        t.default_out({})
    s = t.new_secret()
    assert s.startswith("Dbb") and s.endswith("9!") and s != t.new_secret()


def test_testdb_env_file_is_0600_and_one_line_per_name(tmp_path):
    t = _load_bin("dbbench-testdb")
    p = tmp_path / "env"
    pairs = t.env_pairs("db2", "Dbbxyz9!")
    t.write_env_file(str(p), pairs)
    assert p.stat().st_mode & 0o777 == 0o600
    lines = p.read_text(encoding="utf-8").splitlines()
    assert [tuple(line.split("=", 1)) for line in lines] == pairs
    got = dict(pairs)
    assert got["LICENSE"] == "accept" and got["DBNAME"] == "DBBIT"
    assert [got[n] for n in t.SPECS["db2"]["secret_env"]] == ["Dbbxyz9!"]
    with pytest.raises(t.TestDbError):
        t.write_env_file(str(tmp_path / "bad"), [("X", "a\nb")])


def test_testdb_run_argv_binds_loopback_and_carries_no_secret():
    t = _load_bin("dbbench-testdb")
    for e in t.ENGINES:
        argv = t.run_argv(e, "/tmp/envf")
        spec = t.SPECS[e]
        assert argv[:5] == ["docker", "run", "-d", "--name", "dbbench-it-" + e]
        assert f"127.0.0.1:{spec['hport']}:{spec['cport']}" in argv
        assert "@sha256:" in argv[-1]
        assert ("--privileged" in argv) == (e == "db2")
    assert [t.SPECS[e]["hport"] for e in t.ENGINES] == [25311, 25312, 25313, 25314, 25315, 25316]


def test_testdb_mysql_ready_needs_the_real_port_line():
    t = _load_bin("dbbench-testdb")
    init = "[Server] /usr/sbin/mysqld: ready for connections. Version: '8.4'  socket: '/x.sock'  port: 0  MySQL"
    assert not t.log_ready("mysql", init)
    assert t.log_ready("mysql", init + "\n" + init.replace("port: 0", "port: 3306"))
    assert not t.log_ready("mariadb", _READY_LOGS)          # exec 판정 엔진은 로그로 준비를 말하지 않는다


def test_testdb_up_writes_0600_conns_and_skips_existing(tmp_path):
    t = _load_bin("dbbench-testdb")
    out = tmp_path / "it" / "conns.json"
    keep = t.conn_info("mssql", "Dbbold9!")
    t.write_conns(str(out), {"mssql": keep})
    fake = _FakeDocker(existing={"dbbench-it-mssql", "someone-else"})
    said = []
    rc = t.cmd_up(list(t.ENGINES), str(out), run=fake, sleep=lambda s: None, say=said.append)
    assert rc == 0, said
    assert not [c for c in fake.calls if c[1] == "run" and "dbbench-it-mssql" in c]          # 있는 것은 덮지 않는다
    assert any("mssql" in line and "이미 있다" in line for line in said)
    assert out.stat().st_mode & 0o777 == 0o600 and out.parent.stat().st_mode & 0o777 == 0o700
    data = json.loads(out.read_text(encoding="utf-8"))
    assert sorted(data) == sorted(t.ENGINES)
    assert data["mssql"] == keep
    for e in ("oracle", "mariadb", "mysql", "postgresql", "db2"):
        info = data[e]
        assert set(info) == {"engine", "host", "port", "database", "user", "secret", "schema"}
        spec = t.SPECS[e]
        assert (info["engine"], info["host"], info["port"], info["database"], info["user"], info["schema"]) == \
               (e, "127.0.0.1", spec["hport"], spec["database"], spec["user"], spec["schema"])
        mode, text, env_file = fake.env_seen["dbbench-it-" + e]
        assert mode == 0o600
        assert dict(line.split("=", 1) for line in text.splitlines())[spec["secret_env"][0]] == info["secret"]
        assert not os.path.exists(env_file)                                        # docker run 뒤 지운다
        assert not any(info["secret"] in arg for c in fake.calls for arg in c)    # 비밀번호는 argv 에 없다



def test_testdb_up_keeps_started_conns_when_one_engine_fails(tmp_path):
    t = _load_bin("dbbench-testdb")
    out = tmp_path / "it" / "conns.json"
    fake = _FakeDocker(existing={"dbbench-it-oracle"})            # 있는데 파일에 칸이 없다 — 못 쓴다

    def run(argv, **kw):
        if argv[1] == "run" and "dbbench-it-mysql" in argv:
            return subprocess.CompletedProcess(argv, 125, "", "port is already allocated")
        return fake(argv, **kw)

    said = []
    assert t.cmd_up(["oracle", "mysql", "postgresql"], str(out), run=run, sleep=lambda s: None, say=said.append) == 1
    assert sorted(json.loads(out.read_text(encoding="utf-8"))) == ["postgresql"]
    assert any("oracle" in line and "접속정보가 없다" in line for line in said)
    assert any("mysql" in line and "docker run 실패" in line for line in said)


def test_testdb_up_writes_conns_before_waiting(tmp_path):
    """준비 기다림(db2 는 15분까지) 도중 `up` 이 죽어도 띄운 컨테이너의 비밀번호가 파일에 남아 있다(리뷰 Important 1)."""
    t = _load_bin("dbbench-testdb")
    out = tmp_path / "it" / "conns.json"
    fake = _FakeDocker()

    class Died(BaseException):
        pass

    def run(argv, **kw):
        if argv[1] in ("logs", "exec", "inspect"):          # 기다림이 시작되는 순간 프로세스가 죽는다
            raise Died()
        return fake(argv, **kw)

    with pytest.raises(Died):
        t.cmd_up(["mysql", "db2"], str(out), run=run, sleep=lambda s: None, say=lambda s: None)
    assert out.stat().st_mode & 0o777 == 0o600
    data = json.loads(out.read_text(encoding="utf-8"))
    assert sorted(data) == ["db2", "mysql"]
    for e in ("mysql", "db2"):
        _mode, text, _f = fake.env_seen["dbbench-it-" + e]
        assert dict(line.split("=", 1) for line in text.splitlines())[t.SPECS[e]["secret_env"][0]] == data[e]["secret"]


def test_testdb_up_keeps_conns_of_engine_not_ready(tmp_path):
    """준비가 끝내 안 돼도 칸은 남고 rc 1 — 늦게 준비되면 그 비밀번호로 쓴다."""
    t = _load_bin("dbbench-testdb")
    out = tmp_path / "it" / "conns.json"
    fake = _FakeDocker()

    def run(argv, **kw):
        if argv[1] == "logs":
            return subprocess.CompletedProcess(argv, 0, "starting\n", "")
        return fake(argv, **kw)

    ticks = iter(range(0, 10_000, 600))
    assert t.cmd_up(["db2"], str(out), run=run, sleep=lambda s: None, clock=lambda: next(ticks),
                    say=lambda s: None) == 1
    assert sorted(json.loads(out.read_text(encoding="utf-8"))) == ["db2"]

def test_testdb_down_removes_only_the_six_names(tmp_path):
    t = _load_bin("dbbench-testdb")
    names = ["dbbench-it-mysql", "dbbench-it-mysqlx", "dbbench-it-", "dbbench-other", "pg", "dbbench-it-db2"]
    assert t.down_targets(names) == ["dbbench-it-db2", "dbbench-it-mysql"]
    out = tmp_path / "it" / "conns.json"
    t.write_conns(str(out), {"mysql": t.conn_info("mysql", "a"), "oracle": t.conn_info("oracle", "b")})
    fake = _FakeDocker(existing=names)
    assert t.cmd_down(str(out), run=fake, say=lambda s: None) == 0
    assert [c for c in fake.calls if c[1] == "rm"] == [["docker", "rm", "-f", "dbbench-it-db2"],
                                                       ["docker", "rm", "-f", "dbbench-it-mysql"]]
    assert sorted(fake.names) == sorted(set(names) - {"dbbench-it-mysql", "dbbench-it-db2"})
    assert sorted(json.loads(out.read_text(encoding="utf-8"))) == ["oracle"]


def test_integ_runs_deps_then_the_file_in_a_temp_place(tmp_path):
    i = _load_bin("dbbench-integ")
    conns = tmp_path / "conns.json"
    conns.write_text("{}", encoding="utf-8")
    conns.chmod(0o600)
    root = os.path.dirname(os.path.dirname(_PLUGIN))
    seen = []

    def run(argv, **kw):
        env = kw["env"]
        seen.append((argv, kw.get("cwd"), env["WATCHDOG_DBBENCH_DIR"], os.path.isdir(env["WATCHDOG_DBBENCH_DIR"]),
                     env["WATCHDOG_DBBENCH_TEST_DBS"], env["WATCHDOG_DBBENCH_IDLE_MS"]))
        return subprocess.CompletedProcess(argv, 0)

    assert i.main([str(conns), "--", "-k", "mysql"], run=run) == 0
    (deps, _c1, d1, made1, dbs1, idle1), (tst, cwd, d2, made2, dbs2, _i2) = seen
    assert deps[1] == os.path.join(_PLUGIN, "bin", "dbbench-deps")
    assert tst[1:] == ["-m", "pytest", "plugins/dbbench/tests/integ_engines.py", "-q", "-p", "no:cacheprovider", "-rs",
                       "-k", "mysql"]
    assert cwd == root and d1 == d2 and made1 and made2 and dbs1 == dbs2 == str(conns) and idle1 == "3000"
    assert not os.path.exists(d1)                      # 끝에 임시 자리를 지운다

    seen.clear()
    assert i.main([str(conns)], run=lambda argv, **kw: seen.append(argv) or subprocess.CompletedProcess(argv, 1)) == 1
    assert len(seen) == 1                              # 드라이버 준비가 지면 pytest 를 돌지 않는다
    assert i.main([str(tmp_path / "none.json")], run=run) == 2
