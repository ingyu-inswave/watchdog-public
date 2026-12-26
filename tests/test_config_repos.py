"""팀 콘솔 P1(이슈 #1153) Task 3 — `config.repos()`: 등록 표에서 머지 행을 조립한다(플러그인 행은 P2 #1155
Task 11 이 퇴역시켰다).

그물의 축: ① 등록이 0 이면 행도 0 이다 ② 등록 읽기는 DB 를 만들지 않는다(읽기 전용) ③ 행과 기본 저장소는
등록 순이다 ④ 깨진 선언은 그 저장소만 막고 사유가 남는다 ⑤ 지연 사전이 monkeypatch 를 받는다
⑥ `fresh=True` 만 탐침하고, 탐침은 base 가 움직이면 선언을 다시 읽는다 ⑦ 실행 경로가 `fresh=True` 로 부른다."""
import os
import subprocess
import sys
import textwrap

import pytest  # noqa: F401

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import owner  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402

MINIMAL = textwrap.dedent("""\
    schema = 1

    [repo]
    base = "develop"

    [gate]
    cmd = ["bin/t"]
    """)

FAKE_ROW = {"label": "가짜", "path": "/nonexistent/fake-k", "base": "develop",
            "gate": ["true"], "gate_cwd": "", "gate_marks": (), "slots": False}


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t",
         "-C", str(cwd), *args],
        check=True, capture_output=True, text=True)


def _remote_with_manifest(tmp_path, text, *, base="develop", path=".watchdog/repo.toml"):
    """bare 원격 + 클론. 선언을 원격 base 에 커밋해 두고 클론 경로를 돌려준다."""
    origin = tmp_path / "k-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", base, str(origin)], check=True)
    clone = tmp_path / "k-clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True,
                   capture_output=True)
    _git(clone, "checkout", "-q", "-B", base)
    f = clone / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _git(clone, "add", path)
    _git(clone, "commit", "-q", "-m", "manifest")
    _git(clone, "push", "-q", "-u", "origin", base)
    return clone


def _push_change(clone, text, *, base="develop", path=".watchdog/repo.toml"):
    (clone / path).write_text(text, encoding="utf-8")
    _git(clone, "commit", "-q", "-am", "change")
    _git(clone, "push", "-q", "origin", base)


def _register(tmp_path, text=MINIMAL, key="rk"):
    """임시 DB(conftest 가 돌린 `tracker.DB_PATH`)에 등록 + 경로 묶기 + 탐침 한 번. 클론 경로를 돌려준다."""
    clone = _remote_with_manifest(tmp_path, text)
    conn = tracker.connect()
    try:
        repos.add(conn, key, github="o/" + key, base="develop")
        repos.bind(conn, key, "local", str(clone))
        repos.probe(conn, key)
    finally:
        conn.close()
    config.repos_reload()
    return clone


def test_no_registry_is_empty():
    tracker.connect().close()                       # 표는 있고 행은 없다
    assert config.repos() == {}


def test_registry_load_never_creates_db(tmp_path, monkeypatch):
    missing = tmp_path / "nope" / "tracker.db"
    monkeypatch.setattr(tracker, "DB_PATH", str(missing))
    config.repos_reload()
    got = config.repos()
    assert got == {}
    assert not missing.exists() and not missing.parent.exists()
    # 지연 사전으로 읽어도 같다
    assert "rk" not in config.MERGE_REPOS
    assert not missing.exists()


def test_registry_load_without_tables_is_empty(tmp_path, monkeypatch):
    """표가 없는 옛 DB(이관 전) — 등록 0 으로 친다. 표를 만들지 않는다."""
    import sqlite3
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE other (x)")
    c.commit()
    c.close()
    monkeypatch.setattr(tracker, "DB_PATH", str(db))
    config.repos_reload()
    assert config.repos() == {}
    c = sqlite3.connect(db)
    names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    c.close()
    assert names == {"other"}


def test_registry_row_is_read(tmp_path):
    clone = _register(tmp_path)
    got = config.repos()
    assert got["rk"]["path"] == str(clone) and got["rk"]["base"] == "develop"
    assert config.MERGE_REPOS["rk"] == got["rk"]
    assert config.merge_repo("rk") == got["rk"]
    assert config.repo_problem("rk") == ""


def test_rows_and_default_follow_registration_order(tmp_path):
    """행은 등록 순이고(`/code` 카드·`merge-request` 키 목록 순서), 기본 저장소는 켜진 등록 행의 첫 키다."""
    for sub, key in (("b", "zb"), ("a", "za")):
        (tmp_path / sub).mkdir()
        _register(tmp_path / sub, key=key)
    assert list(config.repos()) == ["zb", "za"]
    assert config._first_registry_key() == "zb"
    conn = tracker.connect()
    try:
        repos.set_enabled(conn, "zb", False)
    finally:
        conn.close()
    assert config._first_registry_key() == "za"


def test_first_registry_key_retries_torn_read(monkeypatch, tmp_path):
    """기본 저장소 읽기가 `immutable=1` 에서 찢어지면 `mode=ro` 로 한 번 더 읽는다 — 일시 오류 하나로
    `MERGE_REPO_DEFAULT` 가 빈 값에 묶이지 않는다. 두 번 다 실패하면 ""."""
    import sqlite3
    _register(tmp_path)
    real = sqlite3.connect
    flags = []

    def torn_first(*a, **k):
        if str(a[0]).startswith("file:"):
            flags.append(str(a[0]).rsplit("?", 1)[-1])
            if len(flags) == 1:
                raise sqlite3.DatabaseError("database disk image is malformed")
        return real(*a, **k)

    monkeypatch.setattr(sqlite3, "connect", torn_first)
    assert config._first_registry_key() == "rk"
    assert len(flags) == 2 and flags[1] == "mode=ro"
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: (_ for _ in ()).throw(
        sqlite3.DatabaseError("database disk image is malformed")))
    assert config._first_registry_key() == ""


def test_broken_registry_row_problem(tmp_path):
    _register(tmp_path, MINIMAL + "\n[submit]\ngate = [\"x\"]\n")
    assert "rk" not in config.repos()
    assert "rk" not in config.MERGE_REPOS
    assert config.merge_repo("rk") is None
    assert "선언 오류" in config.repo_problem("rk")


def test_unknown_key_problem_is_empty():
    assert config.repo_problem("nope") == ""


def test_view_supports_monkeypatch(monkeypatch):
    before = dict(config.MERGE_REPOS)
    first = next(iter(before), None)
    with monkeypatch.context() as m:
        m.setitem(config.MERGE_REPOS, "zz-new", dict(FAKE_ROW))
        if first is not None:
            m.delitem(config.MERGE_REPOS, first)
        assert "zz-new" in config.MERGE_REPOS
        assert config.merge_repo("zz-new")["path"] == FAKE_ROW["path"]
        assert first is None or first not in config.MERGE_REPOS
        assert {**config.MERGE_REPOS}["zz-new"] == FAKE_ROW
        assert "zz-new" in list(config.MERGE_REPOS)
        assert len(config.MERGE_REPOS) == len(before) + (0 if first is None else -1) + 1
    assert dict(config.MERGE_REPOS) == before
    assert "zz-new" not in config.MERGE_REPOS


def test_merge_repo_fresh_rereads_on_new_sha(tmp_path):
    clone = _register(tmp_path)
    assert config.merge_repo("rk", fresh=True)["path"] == str(clone)
    _push_change(clone, MINIMAL + "\n[submit]\ngate = [\"x\"]\n")
    # 기본(fresh=False)은 조립해 둔 사본 그대로 — git 을 안 본다
    assert config.merge_repo("rk")["path"] == str(clone)
    assert config.merge_repo("rk", fresh=True) is None
    assert "선언 오류" in config.repo_problem("rk")
    # 다시 읽은 판정이 지연 사전에도 들어갔다(repos_reload)
    assert "rk" not in config.MERGE_REPOS
    # 고치면 다음 fresh 가 다시 산다
    _push_change(clone, MINIMAL)
    assert config.merge_repo("rk", fresh=True)["path"] == str(clone)
    assert config.repo_problem("rk") == ""
    assert "rk" in config.MERGE_REPOS


def test_a_worker_home_measures_into_its_own_row(tmp_path, monkeypatch):
    """집의 워커가 잰 값이 관제소의 행을 안 덮는다(이슈 #20676). 자리는 관제소의 행이 정한다."""
    clone = _register(tmp_path)
    config.merge_repo("rk", fresh=True)

    def row(who):
        conn = tracker.connect()
        try:
            return repos._er(conn, "rk", who)
        finally:
            conn.close()
    hub = row("local")
    monkeypatch.setattr(owner, "worker", lambda: True)
    monkeypatch.setattr(owner, "pc_name", lambda: "")
    assert config.merge_repo("rk", fresh=True) is None and "이름을 아직 못 받아" in config.repo_problem("rk")
    monkeypatch.setattr(owner, "pc_name", lambda: "local")              # PC 로 등록할 수 있는 이름이다
    _push_change(clone, MINIMAL.replace("bin/t", "bin/w"))
    assert config.merge_repo("rk", fresh=True)["gate"] == ["bin/w"]
    assert row("local") == hub and row("pc:local")["manifest_sha"] != hub["manifest_sha"]
    conn = tracker.connect()
    repos.bind(conn, "rk", "local", str(tmp_path / "moved"))
    conn.close()
    config.merge_repo("rk", fresh=True)
    assert row("pc:local")["local_path"] == str(tmp_path / "moved")


def test_merge_repo_fresh_returns_copy(tmp_path):
    _register(tmp_path)
    spec = config.merge_repo("rk", fresh=True)
    spec["gate"].append("--x")
    assert config.merge_repo("rk", fresh=True)["gate"] == ["bin/t"]
    assert config.MERGE_REPOS["rk"]["gate"] == ["bin/t"]


def test_merge_repo_fresh_unregistered_row_does_not_probe(monkeypatch, tmp_path):
    """등록 표 밖의 행(테스트가 `setitem` 으로 세운 것)은 `fresh` 와 무관하다 — 탐침도 DB 쓰기도 없다."""
    calls = []
    monkeypatch.setattr(repos, "probe", lambda *a, **k: calls.append(a))
    missing = tmp_path / "nope" / "tracker.db"
    monkeypatch.setattr(tracker, "DB_PATH", str(missing))
    config.repos_reload()
    monkeypatch.setitem(config.MERGE_REPOS, "pk", dict(FAKE_ROW))
    assert config.merge_repo("pk", fresh=True) == FAKE_ROW
    assert calls == [] and not missing.parent.exists()


def test_merge_repo_default_does_not_probe(monkeypatch, tmp_path):
    _register(tmp_path)
    calls = []
    monkeypatch.setattr(repos, "probe", lambda *a, **k: calls.append(a))
    for _ in range(10):
        assert config.merge_repo("rk") is not None
    assert calls == []


def test_merge_worker_uses_fresh(monkeypatch):
    calls = []

    def fake(key, **kw):
        calls.append((key, kw))
        return None

    monkeypatch.setattr(config, "merge_repo", fake)
    assert merge_worker._spec({"repo": "edge"}) is None
    ok, _out = merge_queue.push_direct("edge")
    assert ok is False
    assert calls == [("edge", {"fresh": True}), ("edge", {"fresh": True})]


def test_registry_read_leaves_no_side_files(tmp_path):
    """닫힌 WAL DB 를 읽어도 `-wal`·`-shm` 을 남기지 않는다(`bin/install --dry-run` 이 HOME 에 아무것도
    안 쓴다는 계약)."""
    conn = tracker.connect()
    repos.add(conn, "rk", github="o/rk", base="develop")
    conn.close()
    db = tracker.DB_PATH
    assert not os.path.exists(db + "-wal") and not os.path.exists(db + "-shm")
    config.repos_reload()
    assert "rk" not in config.MERGE_REPOS
    assert config.repo_problem("rk")                    # 경로 없음 — 행은 읽혔다
    assert not os.path.exists(db + "-wal") and not os.path.exists(db + "-shm")


def test_registry_read_sees_open_writer_wal(tmp_path):
    """쓰기 연결이 열려 있어 커밋이 아직 `-wal` 에만 있어도 읽힌다(그때는 `immutable` 이 아니다)."""
    conn = tracker.connect()
    try:
        repos.add(conn, "rk", github="o/rk", base="develop")
        assert os.path.exists(tracker.DB_PATH + "-wal")
        config.repos_reload()
        assert config.repo_problem("rk") == repos.NO_PATH
    finally:
        conn.close()


def test_config_loaded_by_path_reads_registry(tmp_path):
    """diff-report 꼴(sys.path 없이 config 만 경로로 싣는다)이어도 등록 행이 있으면 `repos` 를 싣고 읽는다."""
    import json
    db = tmp_path / "reg" / "tracker.db"
    conn = tracker.connect(str(db))
    repos.add(conn, "rk", github="o/rk", base="develop")
    conn.close()
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import importlib.util, json, sys\n"
            f"spec = importlib.util.spec_from_file_location('wdcfg', {os.path.join(wd, 'config.py')!r})\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "print(json.dumps([list(m.MERGE_REPOS), m.repo_problem('rk')]))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "site.toml"), WATCHDOG_PLUGIN_PATH="",
               WATCHDOG_PLUGINS="", WATCHDOG_TRACKER_DB=str(db))
    p = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(tmp_path), env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    keys, problem = json.loads(p.stdout.strip().splitlines()[-1])
    assert keys == [] and problem == repos.NO_PATH


def test_fresh_sees_row_registered_after_fill(tmp_path):
    """사전을 채운 뒤 다른 프로세스가 등록한 저장소 — 기본 읽기는 다시 조립할 때까지 모르고, 실행 경로
    (`fresh=True`)는 등록 표를 물어 바로 잰다. 키를 고르는 동안은 손으로 세운 행이 남지만, 탐침 판정이
    채운 사전과 달라 `repos_reload()` 하므로 그 뒤 접근은 다시 조립한 사전이다(세운 행은 사라진다)."""
    tracker.connect().close()
    config.repos_reload()
    config.MERGE_REPOS["zz-fake"] = dict(FAKE_ROW)        # 채운 사전에 손으로 세운 행
    clone = _remote_with_manifest(tmp_path, MINIMAL)
    conn = tracker.connect()
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "local", str(clone))
    conn.close()
    assert config.merge_repo("rk") is None
    assert "zz-fake" in config.MERGE_REPOS
    assert config.merge_repo("rk", fresh=True)["path"] == str(clone)
    assert "rk" in config.MERGE_REPOS                       # 판정이 달라 다시 조립했다
    assert "zz-fake" not in config.MERGE_REPOS              # 그래서 손으로 세운 행은 없다


def test_reload_during_assembly_is_not_lost(monkeypatch):
    """조립 도중 다른 스레드가 등록을 바꾸고 `repos_reload()` 하면, 조립하던 옛 판을 꽂지 않는다 —
    다음 접근이 다시 조립한다(콘솔은 ThreadingHTTPServer, 리뷰 Important 1a)."""
    results = [{"old-row": dict(FAKE_ROW)}, {"new-row": dict(FAKE_ROW)}]
    calls = []

    def racing():
        calls.append(1)
        out = results[len(calls) - 1]
        if len(calls) == 1:
            config.repos_reload()                  # 조립 중에 끼어든 쓰기 경로
        return dict(out), False

    config.repos_reload()
    monkeypatch.setattr(config, "_assemble", racing)
    assert list(config.MERGE_REPOS) == ["old-row"]   # 이번 호출은 제가 조립한 판을 쓴다
    assert list(config.MERGE_REPOS) == ["new-row"]   # 다음 접근은 다시 조립했다
    assert list(config.MERGE_REPOS) == ["new-row"] and len(calls) == 2


def test_problem_globals_rebound_not_cleared():
    """`repos()` 는 `_REG_KEYS`·`_PROBLEMS` 를 비웠다 채우지 않고 새 객체로 갈아 끼운다 — 그 사이에 읽는
    스레드가 빈 집합을 보지 않는다(리뷰 Important 1b)."""
    keys_before, problems_before = config._REG_KEYS, config._PROBLEMS
    config.repos()
    assert config._REG_KEYS is not keys_before and config._PROBLEMS is not problems_before


def test_blocked_registry_repo_reason_names_problem(tmp_path):
    """등록됐으나 막힌 저장소의 거절 사유는 「모르는 저장소」가 아니라 막힌 이유다."""
    _register(tmp_path, MINIMAL + "\n[submit]\ngate = [\"x\"]\n")
    reason = merge_worker._unknown_repo_reason({"repo": "rk"})
    assert "선언 오류" in reason and "모르는 저장소" not in reason
    assert "모르는 저장소" in merge_worker._unknown_repo_reason({"repo": "nope"})


def test_after_drain_loops_use_fresh(monkeypatch):
    calls = []

    def fake(key, **kw):
        calls.append((key, kw))
        return None

    monkeypatch.setattr(config, "merge_repo", fake)
    merged = {"edge": [{"issue_id": 1}]}
    out = {}
    merge_worker._deploy_after_drain(None, merged, out)
    merge_worker._push_after_drain(None, merged, out)
    assert calls == [("edge", {"fresh": True}), ("edge", {"fresh": True})]
    assert out == {}


# ------------------------------------------------------------------ 등록부 견고성(팀 콘솔 P2 Task 4)

def test_torn_read_retries_mode_ro(monkeypatch, tmp_path):
    """`immutable=1` 읽기가 찢어져 sqlite 오류가 나면 `mode=ro` 로 한 번 더 읽는다 — 등록 행이 그대로 조립된다."""
    import sqlite3
    clone = _register(tmp_path)
    flags = []
    real = sqlite3.connect

    def torn(*a, **k):
        flags.append(a[0])
        if "immutable=1" in a[0] and sum("immutable=1" in f for f in flags) == 1:
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(*a, **k)

    monkeypatch.setattr(sqlite3, "connect", torn)
    monkeypatch.setattr(config, "_DEGRADED", False)
    got = config.repos()
    assert got["rk"]["path"] == str(clone)
    assert config._DEGRADED is False
    assert sum("immutable=1" in f for f in flags) == 1 and any(f.endswith("mode=ro") for f in flags)


def test_unreadable_registry_not_cached(monkeypatch, tmp_path):
    """두 번 다 못 읽은 조립(빈 사전)은 꽂지 않는다 — 읽을 수 있게 된 다음 접근이 등록 행까지 다시 조립한다."""
    import sqlite3
    _register(tmp_path)
    assert "rk" in config.MERGE_REPOS                               # 정상 조립이 `_REG_KEYS` 를 채운다
    keys_before = set(config._REG_KEYS)
    assert keys_before == {"rk"}
    monkeypatch.setattr(config, "_DEGRADED", False)
    real = sqlite3.connect

    def broken(*a, **k):
        if str(a[0]).startswith("file:"):
            raise sqlite3.DatabaseError("database disk image is malformed")
        return real(*a, **k)

    with monkeypatch.context() as m:
        m.setattr(sqlite3, "connect", broken)
        config.repos_reload()
        assert "rk" not in config.MERGE_REPOS                       # 빈 조립
        assert config._DEGRADED is True
        assert config._REG_KEYS == keys_before                      # 앞 값을 둔다
        assert config.MERGE_REPOS._d is None                        # 꽂지 않았다
    assert "rk" in config.MERGE_REPOS                               # 다음 접근이 다시 조립한다
    assert config._DEGRADED is False and config.MERGE_REPOS._d is not None


def test_fresh_probes_registered_key_after_empty_assembly(monkeypatch, tmp_path):
    """등록 키 — `_REG_KEYS` 가 빈 조립으로 비어 있어도 `fresh=True` 는 DB 에 물어 탐침한다."""
    _register(tmp_path, key="kk")
    assert "kk" in config.MERGE_REPOS                               # 사전을 채운다
    monkeypatch.setattr(config, "_REG_KEYS", set())
    calls = []
    real = repos.probe
    monkeypatch.setattr(repos, "probe", lambda *a, **k: (calls.append(a), real(*a, **k))[1])
    assert config.merge_repo("kk", fresh=True)["gate"] == ["bin/t"]
    assert len(calls) == 1


def test_view_does_not_cache_degraded_assembly_even_if_flag_flipped(monkeypatch):
    """`_data()` 는 조립이 돌려준 degraded 로 캐시를 정한다 — 조립 뒤 다른 스레드의 성공 조립이 모듈 깃발
    `_DEGRADED` 를 False 로 뒤집어도 못 읽은 조립은 꽂히지 않는다."""
    def degraded_assembly():
        config._DEGRADED = False                   # 그 틈에 끼어든 다른 스레드의 성공 조립이 뒤집은 깃발
        return {"degraded-only": dict(FAKE_ROW)}, True

    monkeypatch.setattr(config, "_DEGRADED", False)
    config.repos_reload()
    monkeypatch.setattr(config, "_assemble", degraded_assembly)
    assert list(config.MERGE_REPOS) == ["degraded-only"]
    assert config.MERGE_REPOS._d is None


def test_adopt_repos_follows_console_mark(monkeypatch):
    """짓기 프로세스 몫(이슈 #20089 작업 6) — 판 번호가 다르면 채운 사전을 버리고, 기본 저장소 키는 콘솔 값을 그대로 쓴다."""
    calls = []
    monkeypatch.setattr(config, "REPOS_GEN", 3)
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    monkeypatch.setattr(config.MERGE_REPOS, "reload", lambda: calls.append("reload"), raising=False)
    config.adopt_repos({"gen": 3, "default": "aa"})
    assert (calls, config.REPOS_GEN, config.MERGE_REPO_DEFAULT) == ([], 3, "aa")
    config.adopt_repos({"gen": 5, "default": "bb"})
    assert (calls, config.REPOS_GEN, config.MERGE_REPO_DEFAULT) == (["reload"], 5, "bb")
    config.adopt_repos(None)                                    # 옛 콘솔의 ctx — 아무것도 안 한다
    assert (config.REPOS_GEN, config.MERGE_REPO_DEFAULT) == (5, "bb")
    assert config.repos_mark() == {"gen": 5, "default": "bb"}
