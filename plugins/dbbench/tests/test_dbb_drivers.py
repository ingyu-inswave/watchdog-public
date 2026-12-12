"""드라이버 찾기·받기와 설치 명령(이슈 #20183 설계 7절) — 네트워크도 JVM 도 쓰지 않는다. 가짜 캐시 트리와 가짜 urlopen 으로 잰다."""
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심

import dbb_drivers  # noqa: E402
import dbb_sql  # noqa: E402


def _bytes(name: str) -> bytes:
    return b"jar-" + name.encode()


def _jar(engine, artifact, version="1.0", group="g.x") -> "dbb_drivers.Jar":
    j = dbb_drivers.Jar(engine, group, artifact, version, "")
    return dbb_drivers.Jar(engine, group, artifact, version, hashlib.sha256(_bytes(j.file)).hexdigest())


def _roots(tmp_path) -> "dbb_drivers.Roots":
    return dbb_drivers.Roots(own_lib=str(tmp_path / "own"), edge_lib=str(tmp_path / "edge"), gradle=str(tmp_path / "gradle"),
                             m2=str(tmp_path / "m2"), jetbrains=str(tmp_path / "jb"))


def _put(path, data: bytes) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def _gradle_path(roots, jar, hashdir="h1") -> str:
    return os.path.join(roots.gradle, jar.group, jar.artifact, jar.version, hashdir, jar.file)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def _urlopen(data: bytes, seen: list):
    def op(url, timeout=None):
        seen.append(url)
        return _Resp(data)
    return op


def test_jar_table_pins_seven_with_real_hashes():
    assert len(dbb_drivers.JARS) == 7
    assert {j.engine for j in dbb_drivers.JARS} == set(dbb_sql.ENGINES)
    assert sum(1 for j in dbb_drivers.JARS if j.engine == "oracle") == 2
    for j in dbb_drivers.JARS:
        assert len(j.sha256) == 64 and j.sha256 == j.sha256.lower() and set(j.sha256) <= set("0123456789abcdef"), j.file
    by = {j.artifact: j for j in dbb_drivers.JARS}
    assert by["orai18n"].sha256 == "ceca47d5a2c72395a7d7966775600a66b42d6a8093a719909d2880ba0c4353ca"
    assert by["mysql-connector-j"].sha256 == "d77962877d010777cff997015da90ee689f0f4bb76848340e1488f2b83332af5"
    assert by["mysql-connector-j"].maven_path == "com/mysql/mysql-connector-j/8.4.0/mysql-connector-j-8.4.0.jar"


def test_cache_order_and_hash_gate(tmp_path):
    roots, jar = _roots(tmp_path), _jar("mysql", "drv")
    _put(os.path.join(roots.edge_lib, jar.file), b"wrong bytes")      # ② 는 해시가 달라 버린다
    good = _put(_gradle_path(roots, jar), _bytes(jar.file))
    assert dbb_drivers.find_cached(jar, roots) == (good, "gradle")
    own = _put(os.path.join(roots.own_lib, jar.file), _bytes(jar.file))    # ① 이 맞으면 ① 이 먼저
    assert dbb_drivers.find_cached(jar, roots) == (own, "dbbench")


def test_other_version_in_cache_is_ignored(tmp_path):
    roots, jar = _roots(tmp_path), _jar("mysql", "drv", "2.0")
    other = _jar("mysql", "drv", "1.0")
    _put(_gradle_path(roots, other), _bytes(other.file))
    assert dbb_drivers.find_cached(jar, roots) is None


def test_m2_and_edge_lib_are_searched(tmp_path):
    roots, jar = _roots(tmp_path), _jar("pg", "drv")
    m2 = _put(os.path.join(roots.m2, "g", "x", jar.artifact, jar.version, jar.file), _bytes(jar.file))
    assert dbb_drivers.find_cached(jar, roots) == (m2, "maven")
    edge = _put(os.path.join(roots.edge_lib, jar.file), _bytes(jar.file))
    assert dbb_drivers.find_cached(jar, roots) == (edge, "jdbc")


def test_jetbrains_tree_is_searched(tmp_path):
    roots, jar = _roots(tmp_path), _jar("mysql", "mysql-connector-j", "8.4.0", "com.mysql")
    p = _put(os.path.join(roots.jetbrains, "IntelliJIdea2025.2", "jdbc-drivers", "MySQL", "8.4.0", jar.file), _bytes(jar.file))
    assert dbb_drivers.find_cached(jar, roots) == (p, "intellij")


def test_fetch_hash_mismatch_leaves_nothing(tmp_path):
    jar, lib, seen = _jar("mysql", "drv"), tmp_path / "lib", []
    lib.mkdir()
    with pytest.raises(dbb_drivers.DriverError):
        dbb_drivers.fetch(jar, str(lib), urlopen=_urlopen(b"tampered", seen))
    assert os.listdir(lib) == []


def test_fetch_writes_only_matching_bytes(tmp_path):
    jar, lib, seen = _jar("mysql", "drv"), tmp_path / "lib", []
    lib.mkdir()
    dbb_drivers.fetch(jar, str(lib), urlopen=_urlopen(_bytes(jar.file), seen))
    assert os.listdir(lib) == [jar.file]
    assert (lib / jar.file).read_bytes() == _bytes(jar.file)
    assert seen == [f"{dbb_drivers.MAVEN_BASE}/{jar.maven_path}"]


def test_fetch_network_failure_is_driver_error(tmp_path):
    def boom(url, timeout=None):
        raise OSError("down")
    lib = tmp_path / "lib"
    lib.mkdir()
    with pytest.raises(dbb_drivers.DriverError):
        dbb_drivers.fetch(_jar("mysql", "drv"), str(lib), urlopen=boom)
    assert os.listdir(lib) == []


def test_install_offline_reports_missing_and_writes_sources(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    monkeypatch.setattr(dbb_drivers, "JARS", (a, b))
    roots = _roots(tmp_path)
    _put(_gradle_path(roots, a), _bytes(a.file))
    lib = str(tmp_path / "lib")
    res = dbb_drivers.install_jars(lib, roots, offline=True)
    assert [r for _j, r in res] == ["복사(gradle)", "없음"]
    assert os.path.isfile(os.path.join(lib, a.file)) and not os.path.exists(os.path.join(lib, b.file))
    assert json.loads(open(os.path.join(lib, "SOURCES.json"), encoding="utf-8").read()) == {a.file: "gradle"}
    # 두 번째 돌림 — 이미 맞게 있으면 「있음」이고 출처는 그대로
    res = dbb_drivers.install_jars(lib, roots, offline=True)
    assert [r for _j, r in res] == ["있음", "없음"]
    assert json.loads(open(os.path.join(lib, "SOURCES.json"), encoding="utf-8").read()) == {a.file: "gradle"}


def test_install_downloads_when_no_cache(tmp_path, monkeypatch):
    a = _jar("mysql", "a")
    monkeypatch.setattr(dbb_drivers, "JARS", (a,))
    seen = []
    lib = str(tmp_path / "lib")
    res = dbb_drivers.install_jars(lib, _roots(tmp_path), urlopen=_urlopen(_bytes(a.file), seen))
    assert [r for _j, r in res] == ["받음"] and len(seen) == 1
    assert json.loads(open(os.path.join(lib, "SOURCES.json"), encoding="utf-8").read()) == {a.file: "maven-central"}


def test_install_replaces_wrong_bytes_in_lib(tmp_path, monkeypatch):
    a = _jar("mysql", "a")
    monkeypatch.setattr(dbb_drivers, "JARS", (a,))
    roots = _roots(tmp_path)
    lib = str(tmp_path / "lib")
    _put(os.path.join(lib, a.file), b"corrupt")
    _put(_gradle_path(roots, a), _bytes(a.file))
    res = dbb_drivers.install_jars(lib, roots, offline=True)
    assert [r for _j, r in res] == ["복사(gradle)"]
    assert open(os.path.join(lib, a.file), "rb").read() == _bytes(a.file)


def test_fetch_incomplete_read_is_driver_error_and_leaves_nothing(tmp_path):
    class Cut(_Resp):
        def read(self, n=-1):
            raise http.client.IncompleteRead(b"ab", 10)
    lib = tmp_path / "lib"
    lib.mkdir()
    with pytest.raises(dbb_drivers.DriverError):
        dbb_drivers.fetch(_jar("mysql", "drv"), str(lib), urlopen=lambda url, timeout=None: Cut())
    assert os.listdir(lib) == []


def test_install_continues_past_one_failure_and_keeps_sources(tmp_path, monkeypatch):
    a, b, c = _jar("mysql", "a"), _jar("oracle", "b"), _jar("postgresql", "c")
    monkeypatch.setattr(dbb_drivers, "JARS", (a, b, c))
    roots = _roots(tmp_path)
    _put(_gradle_path(roots, a), _bytes(a.file))
    _put(_gradle_path(roots, c), _bytes(c.file))

    def down(url, timeout=None):
        raise OSError("network down")
    lib = str(tmp_path / "lib")
    res = dbb_drivers.install_jars(lib, roots, urlopen=down)
    assert [r.split(":")[0] for _j, r in res] == ["복사(gradle)", "실패", "복사(gradle)"]
    assert "network down" in res[1][1]
    assert os.path.isfile(os.path.join(lib, c.file)) and not os.path.exists(os.path.join(lib, b.file))
    assert json.loads(open(os.path.join(lib, "SOURCES.json"), encoding="utf-8").read()) == {a.file: "gradle", c.file: "gradle"}


def test_install_unreadable_existing_jar_is_per_jar_failure(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    monkeypatch.setattr(dbb_drivers, "JARS", (a, b))
    roots = _roots(tmp_path)
    lib = str(tmp_path / "lib")
    _put(os.path.join(lib, a.file), _bytes(a.file))
    _put(_gradle_path(roots, b), _bytes(b.file))
    real = dbb_drivers.sha256_file

    def flaky(path):
        if path == os.path.join(lib, a.file):
            raise PermissionError("denied")
        return real(path)
    monkeypatch.setattr(dbb_drivers, "sha256_file", flaky)
    res = dbb_drivers.install_jars(lib, roots, offline=True)
    assert res[0][1].startswith("실패") and res[1][1] == "복사(gradle)"


def test_verify_jars_good_and_flipped(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    monkeypatch.setattr(dbb_drivers, "JARS", (a, b))
    lib = str(tmp_path / "lib")
    assert dbb_drivers.verify_jars(lib) == [a.file, b.file]      # 없으면 필요한데 빠진 것이다
    _put(os.path.join(lib, a.file), _bytes(a.file))
    _put(os.path.join(lib, b.file), _bytes(b.file))
    assert dbb_drivers.verify_jars(lib) == []
    flipped = bytearray(_bytes(b.file))
    flipped[-1] ^= 1
    _put(os.path.join(lib, b.file), bytes(flipped))
    assert dbb_drivers.verify_jars(lib) == [b.file]
    assert dbb_drivers.verify_jars(lib, engines=("mysql",)) == []


def test_verify_jars_defaults_to_lib_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "dbb"))
    assert dbb_drivers.verify_jars() == [j.file for j in dbb_drivers.JARS]


def test_engine_status_ready_and_hint(tmp_path, monkeypatch):
    env = {"WATCHDOG_DBBENCH_DIR": str(tmp_path / "dbb")}
    lib = dbb_drivers.lib_dir(env)
    assert lib == os.path.join(str(tmp_path / "dbb"), "jdbc", "lib")
    mysql = next(j for j in dbb_drivers.JARS if j.engine == "mysql")
    _put(os.path.join(lib, mysql.file), b"x")
    _put(os.path.join(lib, "SOURCES.json"), json.dumps({mysql.file: "gradle"}).encode())
    st = dbb_drivers.engine_status(env)
    assert set(st) == set(dbb_sql.ENGINES)
    assert st["mysql"]["ready"] is True and st["mysql"]["version"] == "8.4.0" and st["mysql"]["source"] == "gradle"
    assert st["mysql"]["hint"] == ""
    assert st["oracle"]["ready"] is False
    assert "orai18n-21.7.0.0.jar" in st["oracle"]["hint"] and "dbbench-deps" in st["oracle"]["hint"]
    assert "ojdbc8-21.7.0.0.jar" in st["oracle"]["hint"]


def test_deps_command_and_hint_use_running_plugin_dir():
    cmd = dbb_drivers.deps_command()
    assert cmd == os.path.join(_PLUGIN, "bin", "dbbench-deps")
    assert cmd in dbb_drivers.install_hint()


def _fake_jdk(root, name, release, java=True):
    d = root / name
    (d / "bin").mkdir(parents=True)
    (d / "release").write_text(f'JAVA_VERSION="{release}"\n', encoding="utf-8")
    if java:
        p = d / "bin" / "java"
        p.write_text("#!/bin/sh\n", encoding="utf-8")
        p.chmod(0o755)
    return str(d / "bin" / "java")


def test_find_java_prefers_env_then_site_then_highest_jdk(tmp_path):
    jdks = tmp_path / "jdks"
    _fake_jdk(jdks, "jdk-17", "17.0.9")
    j21 = _fake_jdk(jdks, "jdk-21", "21.0.2")
    _fake_jdk(jdks, "jdk-11", "11.0.1")
    _fake_jdk(jdks, "jdk-23-nojava", "23.0.1", java=False)      # 실행 파일이 없으면 뒤로 간다
    assert dbb_drivers.find_java({}, str(jdks)) == j21
    assert dbb_drivers.find_java({}, str(jdks), site_java="/opt/site/java") == "/opt/site/java"
    assert dbb_drivers.find_java({"WATCHDOG_JAVA": "/env/java"}, str(jdks), site_java="/opt/site/java") == "/env/java"
    assert dbb_drivers.find_java({}, str(tmp_path / "none")) is None
    assert dbb_drivers.release_version('JAVA_VERSION="1.8.0_502"') == (8, 0, 502)
    assert dbb_drivers.release_version("x") is None


def test_deps_command_offline_prints_table_and_check_fails_without_jars(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "WATCHDOG_DBBENCH_DIR": str(tmp_path / "dbb")}
    script = os.path.join(_PLUGIN, "bin", "dbbench-deps")
    r = subprocess.run([sys.executable, script, "--offline"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1, r.stderr
    assert r.stdout.count("없음: ") == 7 and "sha256=" in r.stdout
    c = subprocess.run([sys.executable, script, "--check"], env=env, capture_output=True, text=True, timeout=60)
    assert c.returncode == 1 and "Oracle" in c.stdout and "MySQL" in c.stdout


# ---------------------------------------------------------------- 다리 준비 검사(Task 5)

def _ready_bridge(tmp_path, monkeypatch, jars):
    """가짜 JDK·classes·VERSION·jar 를 다 갖춘 env 를 돌려준다(JVM 은 띄우지 않는다)."""
    import dbb_bridge
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(dbb_drivers, "JARS", jars)
    env = {"WATCHDOG_DBBENCH_DIR": str(tmp_path / "dbb")}
    _fake_jdk(home / ".jdks", "jdk-21", "21.0.2")
    classes = os.path.join(dbb_drivers.jdbc_dir(env), "classes")
    _put(os.path.join(classes, "DbBridge.class"), b"\xca\xfe\xba\xbe")
    _put(os.path.join(classes, "VERSION"), (dbb_bridge.BRIDGE_VERSION + "\n").encode())
    for j in jars:
        _put(os.path.join(dbb_drivers.lib_dir(env), j.file), _bytes(j.file))
    return env, classes


def test_bridge_version_matches_java_constant():
    import dbb_bridge
    with open(os.path.join(_PLUGIN, "jdbc", "DbBridge.java"), encoding="utf-8") as f:
        m = re.search(r'static final String VERSION = "(\d+)"', f.read())
    assert m and m.group(1) == dbb_bridge.BRIDGE_VERSION == "2"


def test_bridge_problem_reports_missing_and_stamp_mismatch(tmp_path, monkeypatch):
    import dbb_bridge
    v = dbb_bridge.BRIDGE_VERSION
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))            # ~/.jdks 가 없다
    a = _jar("mysql", "a")
    monkeypatch.setattr(dbb_drivers, "JARS", (a,))
    env = {"WATCHDOG_DBBENCH_DIR": str(tmp_path / "dbb")}
    msg = dbb_drivers.bridge_problem(env)
    assert "JDK 17" in msg and "dbbench-deps" in msg
    assert "JDK" in dbb_drivers.bridge_problem({**env, "WATCHDOG_JAVA": str(tmp_path / "no-java")})   # 실행할 수 없는 자리
    _fake_jdk(home / ".jdks", "jdk-21", "21.0.2")
    msg = dbb_drivers.bridge_problem(env)
    assert "JDK 17" not in msg and "dbbench-deps" in msg and "DbBridge" in msg
    classes = os.path.join(dbb_drivers.jdbc_dir(env), "classes")
    _put(os.path.join(classes, "DbBridge.class"), b"\xca\xfe\xba\xbe")
    assert "dbbench-deps" in dbb_drivers.bridge_problem(env)             # VERSION 이 없다
    _put(os.path.join(classes, "VERSION"), b"0\n")
    msg = dbb_drivers.bridge_problem(env)
    assert "'0'" in msg and f"'{v}'" in msg and "dbbench-deps" in msg
    _put(os.path.join(classes, "VERSION"), (v + "\n").encode())
    _put(os.path.join(dbb_drivers.lib_dir(env), a.file), _bytes(a.file))
    assert dbb_drivers.bridge_problem(env) is None


def test_bridge_problem_rejects_jar_with_wrong_hash(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    env, _ = _ready_bridge(tmp_path, monkeypatch, (a, b))
    assert dbb_drivers.bridge_problem(env) is None
    flipped = bytearray(_bytes(b.file))
    flipped[0] ^= 1
    _put(os.path.join(dbb_drivers.lib_dir(env), b.file), bytes(flipped))
    msg = dbb_drivers.bridge_problem(env)
    assert b.file in msg and "sha256" in msg and "dbbench-deps" in msg and a.file not in msg
    # 쓰지 않는 엔진의 jar 라도 classpath 에 실리므로 해시가 다르면 막는다
    msg = dbb_drivers.bridge_problem(env, engines=("mysql",))
    assert msg and b.file in msg


def test_bridge_problem_rejects_missing_pinned_jar(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    env, _ = _ready_bridge(tmp_path, monkeypatch, (a, b))
    os.unlink(os.path.join(dbb_drivers.lib_dir(env), b.file))
    msg = dbb_drivers.bridge_problem(env)                   # 기본은 엔진 전부
    assert b.file in msg and "없다" in msg and "dbbench-deps" in msg
    assert b.file in dbb_drivers.bridge_problem(env, engines=("postgresql",))
    assert dbb_drivers.bridge_problem(env, engines=("mysql",)) is None     # 쓰는 엔진의 jar 가 다 맞으면 띄운다


def test_classpath_lists_classes_then_jars(tmp_path, monkeypatch):
    a, b = _jar("mysql", "a"), _jar("postgresql", "b")
    monkeypatch.setattr(dbb_drivers, "JARS", (b, a))
    env = {"WATCHDOG_DBBENCH_DIR": str(tmp_path / "dbb")}
    lib = dbb_drivers.lib_dir(env)
    for name in (b.file, a.file, "stray.jar", a.file + ".part"):
        _put(os.path.join(lib, name), b"x")
    cp = dbb_drivers.classpath(env).split(os.pathsep)
    assert cp == [os.path.join(dbb_drivers.jdbc_dir(env), "classes"), os.path.join(lib, a.file), os.path.join(lib, b.file)]


def _load_deps():
    import importlib.machinery
    import importlib.util
    path = os.path.join(_PLUGIN, "bin", "dbbench-deps")
    loader = importlib.machinery.SourceFileLoader("dbbench_deps_under_test", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_deps_compile_swaps_only_when_version_matches(tmp_path, monkeypatch):
    deps = _load_deps()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "dbb"))
    java = _fake_jdk(home / ".jdks", "jdk-21", "21.0.2")
    javac = os.path.join(os.path.dirname(java), "javac")
    d = dbb_drivers.jdbc_dir()
    _put(os.path.join(d, "classes", "OLD"), b"old")
    said = {"v": "9"}
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[0] == javac:
            out = argv[argv.index("-d") + 1]
            _put(os.path.join(out, "DbBridge.class"), b"\xca\xfe")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, said["v"] + "\n", "")
    err = deps.compile_bridge(d, run=run)
    assert "javac" in err                                     # 가짜 JDK 에 javac 가 없다 — 「JRE 다」
    _put(javac, b"#!/bin/sh\n")
    os.chmod(javac, 0o755)
    err = deps.compile_bridge(d, run=run)
    assert err and "'9'" in err
    assert os.path.isfile(os.path.join(d, "classes", "OLD")) and not os.path.exists(os.path.join(d, "classes.new"))
    import dbb_bridge
    said["v"] = dbb_bridge.BRIDGE_VERSION
    assert deps.compile_bridge(d, run=run) is None
    with open(os.path.join(d, "classes", "VERSION"), encoding="utf-8") as f:
        assert f.read().strip() == dbb_bridge.BRIDGE_VERSION
    assert os.path.isfile(os.path.join(d, "classes", "DbBridge.class")) and not os.path.exists(os.path.join(d, "classes", "OLD"))
    jc = next(c for c in calls if c[0] == javac)
    assert jc[1:5] == ["--release", "17", "-encoding", "UTF-8"]
    assert [os.path.basename(p) for p in jc[-2:]] == ["DbBridge.java", "DbItSetup.java"]
