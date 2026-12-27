"""플러그인 등록 막이(이슈 #20434 판 1) — 등록 중에 `sys.exit` 를 부르거나 멈춘 플러그인이 콘솔·배치·머지 워커를 못 막는다.

프로세스를 끝내는 길은 자식 프로세스에서 잰다. 이 프로세스에서 시한을 줄이는 시험은 늘 `_die` 를 기록기로 바꾼 뒤에 줄인다
(루트 conftest 도 시한을 늘리고 `_die` 를 막아 둔다 — 느린 기계에서 시험 프로세스가 꺼지지 않게).
"""
import ast
import builtins
import json
import os
import pathlib
import signal
import subprocess
import sys
import threading
import time

import pytest

import batch
import notify
import plugin_registry
import tracker
from test_plugin_registry import FakeHost, _import_state, _page_plugin, _plugin  # noqa: F401 — fixture 를 함께 쓴다

WD = pathlib.Path(plugin_registry.__file__).resolve().parent
SINK = "def register(reg):\n    reg.sink({0!r}, lambda note: True)\n"
EXIT3 = "import sys\ndef register(reg):\n    sys.exit(3)\n"
HANG = "import time\ndef register(reg):\n    time.sleep(60)\n"

CHILD = """
import json, sys
import plugin_registry as p, routes
p.REGISTER_LIMIT_SEC = float(sys.argv[3])
if sys.argv[1] == "all":
    res = p.load_all(p.Host(route=None, tables={"GET": routes.Registry(), "POST": routes.Registry()},
                            check_menu=lambda i: None, add_menu=lambda i: None, providers={}),
                     plugins_dir=sys.argv[2], configured=None)
    print(json.dumps([[r.name, r.state, r.reason] for r in res]))
else:
    print(json.dumps([p.load_headless(("sinks",), plugins_dir=sys.argv[2]),
                      [[n, why] for (n, _k), why in p.HEADLESS_FAILED.items()]]))
"""


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """상태 뿌리를 tmp 로 — 자식 프로세스도 물려받는다."""
    d = tmp_path / "home"
    d.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    return d


@pytest.fixture
def deaths(monkeypatch):
    """`_die` 대신 종료 코드를 적는다 — 시한을 줄이는 이 프로세스 시험은 반드시 이것을 먼저 쓴다."""
    got = []
    monkeypatch.setattr(plugin_registry, "_die", got.append)
    return got


@pytest.fixture
def sinks_table(monkeypatch):
    monkeypatch.setattr(notify, "_SINKS", dict(notify._SINKS))


def _load(tmp_path):
    res = plugin_registry.load_all(FakeHost().host(), plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    return {r.name: r for r in res}


ROOMY = 45     # 멀쩡한 플러그인이 실려야 하는 자리의 시한(초) — 0.5초면 바쁜 기계에서 멀쩡한 것도 넘긴다(짧은 점검에 드는 시험이다)


def _child_env():
    """켤 플러그인 목록을 안 물려준다 — 머지 큐 점검은 루트 conftest 가 그 목록을 비워 두어 자식이 시험 플러그인을 안 싣는다."""
    return {k: v for k, v in os.environ.items() if k != "WATCHDOG_PLUGINS"}


def _child(tmp_path, way, limit=0.5):
    return subprocess.run([sys.executable, "-c", CHILD, way, str(tmp_path / "plugins"), str(limit)], cwd=WD,
                          env=_child_env(), capture_output=True, text=True, timeout=60)


def _held_file(home):
    return home / "plugin-held.json"


# ------------------------------------------------------------------ sys.exit

def test_sys_exit_in_register_disables_only_that_plugin(tmp_path):
    _plugin(tmp_path / "plugins", "bad", EXIT3)
    _page_plugin(tmp_path / "plugins", "good", "/good")
    res = _load(tmp_path)
    assert [res["bad"].state, res["good"].state] == ["failed", "loaded"]
    assert "sys.exit(3)" in res["bad"].reason
    assert "wdplugin_bad" not in sys.modules and str(tmp_path / "plugins" / "bad") not in sys.path


def test_sys_exit_at_import_disables_only_that_plugin(tmp_path):
    _plugin(tmp_path / "plugins", "bad", "import sys\nsys.exit('설정이 없다')\n")
    _page_plugin(tmp_path / "plugins", "good", "/good")
    res = _load(tmp_path)
    assert [res["bad"].state, res["good"].state] == ["failed", "loaded"]
    assert "sys.exit('설정이 없다')" in res["bad"].reason


def test_sys_exit_headless_lets_the_others_load(tmp_path, sinks_table, capsys):
    _plugin(tmp_path / "plugins", "bad", EXIT3)
    _plugin(tmp_path / "plugins", "good", SINK.format("good20434"))
    done = plugin_registry.load_headless(("sinks",), env={}, plugins_dir=str(tmp_path / "plugins"))
    assert done == [("good", "sinks")] and notify.sink("good20434")
    assert "sys.exit(3)" in plugin_registry.HEADLESS_FAILED[("bad", "sinks")]
    assert "sys.exit(3)" in capsys.readouterr().err


def test_sys_exit_while_adding_one_headless_kind_fails_only_that_kind(tmp_path, sinks_table, monkeypatch):
    _plugin(tmp_path / "plugins", "aa", SINK.format("aa20434"))
    monkeypatch.setattr(plugin_registry, "_batch_check", lambda entries: sys.exit(4))
    done = plugin_registry.load_headless(("batch", "sinks"), env={}, plugins_dir=str(tmp_path / "plugins"))
    assert done == [("aa", "sinks")]
    assert "sys.exit(4)" in plugin_registry.HEADLESS_FAILED[("aa", "batch")]


@pytest.mark.parametrize("way", ["all", "headless"])
def test_keyboard_interrupt_is_not_swallowed(tmp_path, way):
    _plugin(tmp_path / "plugins", "bad", "def register(reg):\n    raise KeyboardInterrupt\n")
    with pytest.raises(KeyboardInterrupt):
        if way == "all":
            _load(tmp_path)
        else:
            plugin_registry.load_headless(("sinks",), env={}, plugins_dir=str(tmp_path / "plugins"))


# ------------------------------------------------------------------ 멈춤

def test_limit_is_a_code_constant():
    """루트 conftest 가 이 프로세스의 값을 늘려 두므로 소스에서 읽는다."""
    tree = ast.parse((WD / "plugin_registry.py").read_text(encoding="utf-8"))
    consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
              for t in n.targets if isinstance(t, ast.Name)}
    assert (consts["REGISTER_LIMIT_SEC"], consts["HELD_EXIT"], consts["HELD_FILE"]) == (20, 75, "plugin-held.json")


def test_hang_ends_the_process_and_next_start_skips(tmp_path, home):
    d = _plugin(tmp_path / "plugins", "bad", HANG)
    _page_plugin(tmp_path / "plugins", "good", "/good")
    # 라우트 함수가 없는 자식 Host 라 멀쩡한 쪽은 페이지 없는 플러그인으로 둔다
    (tmp_path / "plugins" / "good" / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    first = _child(tmp_path, "all")
    assert first.returncode == 75, first.stderr
    assert "bad" in first.stderr and "0.5초" in first.stderr
    rec = plugin_registry.held()["bad"]
    assert rec["hash"] == plugin_registry.code_hash(str(d)) and rec["dir"] == str(d) and rec["at"]
    second = _child(tmp_path, "all", ROOMY)
    assert second.returncode == 0, second.stderr
    rows = {n: (state, why) for n, state, why in json.loads(second.stdout)}
    assert rows["good"][0] == "loaded" and rows["bad"][0] == "failed"
    assert "45.0초" in rows["bad"][1] and "건너뛴다" in rows["bad"][1]      # 글은 상수에서 나온다


def test_hang_while_importing_headless_ends_and_next_process_skips(tmp_path):
    """콘솔 밖 길. 플러그인이 제 모듈을 import 하다 멈춘 경우라 멈춘 쪽이 그 import 락을 쥐고 있다."""
    d = _plugin(tmp_path / "plugins", "bad", "import slow20434\ndef register(reg):\n    pass\n")
    (d / "slow20434.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    _plugin(tmp_path / "plugins", "good", SINK.format("good20434"))
    assert _child(tmp_path, "headless").returncode == 75
    second = _child(tmp_path, "headless", ROOMY)
    assert second.returncode == 0, second.stderr
    done, failed = json.loads(second.stdout)
    assert done == [["good", "sinks"]]
    assert [n for n, _why in failed] == ["bad"] and "건너뛴다" in failed[0][1]


def test_hang_that_cannot_be_recorded_still_ends_and_says_how_to_start(tmp_path, home):
    """기록을 못 쓰면 다음 기동도 같은 자리에서 멈춘다 — 막지 못하는 경우라 빠져나갈 길을 로그에 적는다."""
    _held_file(home).mkdir()                       # 파일 자리에 디렉터리 — os.replace 가 실패한다
    _plugin(tmp_path / "plugins", "bad", HANG)
    for _ in range(2):
        out = _child(tmp_path, "all")
        assert out.returncode == 75 and "WATCHDOG_PLUGINS=" in out.stderr
    assert not list(home.glob("*.tmp"))


STUCK_CHILD = """
import sys, threading
import plugin_registry as p
p.REGISTER_LIMIT_SEC = 0.3
p.HELD_DIE_SEC = 0.5
p._hold = lambda *a: threading.Event().wait()      # 기록·출력이 막힌 파일시스템·파이프를 흉내 낸다
p.load_headless(("sinks",), plugins_dir=sys.argv[1])
"""


def test_stuck_record_write_still_ends_the_process(tmp_path):
    """기록 쓰기나 stderr 출력이 막혀도 보조 시계가 끝낸다 — 끝내는 일이 먼저다."""
    _plugin(tmp_path / "plugins", "bad", HANG)
    out = subprocess.run([sys.executable, "-c", STUCK_CHILD, str(tmp_path / "plugins")], cwd=WD,
                         env=_child_env(), capture_output=True, text=True, timeout=30)
    assert out.returncode == 75, out.stderr


def test_backup_clock_is_a_code_constant():
    assert plugin_registry.HELD_DIE_SEC == 5


def test_changed_code_loads_again(tmp_path):
    d = _plugin(tmp_path / "plugins", "fix", HANG)
    plugin_registry._hold("fix", str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    assert _load(tmp_path)["fix"].state == "failed"
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    assert _load(tmp_path)["fix"].state == "loaded"
    assert plugin_registry.held() == {}


def test_changed_code_in_another_copy_loads_but_keeps_the_record(tmp_path):
    """저장소 체크아웃과 배포 사본이 한 기록을 나눠 쓴다 — 다른 사본이 새 코드로 떠도 배포 사본의 기록을 지우지 않는다."""
    d = _plugin(tmp_path / "plugins", "fix", HANG)
    plugin_registry._hold("fix", str(tmp_path / "deployed" / "fix"), "0" * 16, plugin_registry._held_path())
    rec = plugin_registry.held()["fix"]
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    assert _load(tmp_path)["fix"].state == "loaded"
    assert plugin_registry.held() == {"fix": rec}


def test_release_loads_again(tmp_path):
    d = _plugin(tmp_path / "plugins", "ok", "def register(reg):\n    pass\n")
    for name in ("ok", "other"):
        plugin_registry._hold(name, str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    assert _load(tmp_path)["ok"].state == "failed"
    assert plugin_registry.release("ok") is True
    assert list(plugin_registry.held()) == ["other"]                 # 남의 기록은 그대로다
    assert plugin_registry.release("ok") is False
    assert _load(tmp_path)["ok"].state == "loaded"


def test_code_hash_follows_python_files_only(tmp_path):
    d = _plugin(tmp_path, "pp", "x = 1\n")
    (d / "sub").mkdir()
    (d / "sub" / "m.py").write_text("y = 1\n", encoding="utf-8")
    first = plugin_registry.code_hash(str(d))
    for skip in ("__pycache__", ".git", "tests", "node_modules", ".venv"):
        (d / skip).mkdir()
        (d / skip / "z.py").write_text("z\n", encoding="utf-8")
    (d / "note.txt").write_text("글", encoding="utf-8")
    assert plugin_registry.code_hash(str(d)) == first
    (d / "sub" / "m.py").rename(d / "sub" / "n.py")                  # 내용이 같아도 경로가 다르면 다르다
    assert plugin_registry.code_hash(str(d)) != first


def test_finishing_in_time_leaves_no_record(tmp_path, deaths, monkeypatch):
    _plugin(tmp_path / "plugins", "ok", "def register(reg):\n    pass\n")
    monkeypatch.setattr(plugin_registry, "REGISTER_LIMIT_SEC", 0.4)
    before = set(threading.enumerate())
    assert _load(tmp_path)["ok"].state == "loaded"
    time.sleep(0.7)
    assert deaths == [] and plugin_registry.held() == {}
    assert not [t for t in set(threading.enumerate()) - before if isinstance(t, threading.Timer)]


def test_a_failed_plugin_leaves_no_clock_either(tmp_path, deaths, monkeypatch):
    _plugin(tmp_path / "plugins", "bad", EXIT3)
    monkeypatch.setattr(plugin_registry, "REGISTER_LIMIT_SEC", 0.4)
    _load(tmp_path)
    time.sleep(0.7)
    assert deaths == [] and plugin_registry.held() == {}


def test_nested_load_blames_the_inner_plugin_and_rearms_the_outer(tmp_path, deaths, monkeypatch):
    """등록이 다른 플러그인을 싣게 하면(알림 하나가 발송처를 싣는다) 안쪽이 쓴 시간은 바깥 몫이 아니다."""
    monkeypatch.setattr(plugin_registry, "REGISTER_LIMIT_SEC", 0.4)
    with plugin_registry._limit("outer", str(tmp_path)):
        with plugin_registry._limit("inner", str(tmp_path)):
            time.sleep(0.8)
        assert list(plugin_registry.held()) == ["inner"] and deaths == [75]
        time.sleep(0.8)                            # 안쪽이 끝난 뒤에는 바깥 시계가 다시 돈다
    assert sorted(plugin_registry.held()) == ["inner", "outer"] and deaths == [75, 75]


def test_clock_thread_imports_nothing(tmp_path, monkeypatch):
    path = plugin_registry._held_path()

    def no_import(name, *a, **kw):
        raise AssertionError(f"시계 스레드가 {name} 을 import 했다")
    with monkeypatch.context() as mp:
        mp.setattr(builtins, "__import__", no_import)
        saved = plugin_registry._hold("bad", str(tmp_path), "h", path)
    assert saved and json.loads(pathlib.Path(path).read_text(encoding="utf-8"))["bad"]["hash"] == "h"


def test_killed_while_loading_leaves_no_record(tmp_path, home):
    """배포가 싣는 도중에 콘솔을 끈 경우 — 멀쩡한 플러그인이 꺼지면 안 된다."""
    _plugin(tmp_path / "plugins", "slow", "import time\ndef register(reg):\n    print('싣는 중', flush=True)\n    time.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-c", CHILD, "all", str(tmp_path / "plugins"), "30"], cwd=WD,
                         env=_child_env(), stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "싣는 중"
        p.send_signal(signal.SIGTERM)
        assert p.wait(20) == -signal.SIGTERM
    finally:
        p.kill()
        p.stdout.close()
        p.wait()
    assert not _held_file(home).exists()


@pytest.mark.parametrize("body", ["", "{", "[1]", '{"ok": 3}', "\udcff"])
def test_broken_held_file_reads_empty(tmp_path, home, body):
    _held_file(home).write_bytes(body.encode("utf-8", "surrogateescape"))
    assert plugin_registry.held() == {}
    _plugin(tmp_path / "plugins", "ok", "def register(reg):\n    pass\n")
    assert _load(tmp_path)["ok"].state == "loaded"


def test_writers_at_once_keep_each_others_records(tmp_path):
    path = plugin_registry._held_path()
    ts = [threading.Thread(target=plugin_registry._hold, args=(f"p{i}", str(tmp_path), "h", path)) for i in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(plugin_registry.held()) == sorted(f"p{i}" for i in range(12))


def test_tests_never_touch_the_live_record(tmp_path, monkeypatch):
    """`WATCHDOG_HOME` 을 안 준 시험(자식 프로세스 포함)은 운영 기록을 읽지도 쓰지도 않는다."""
    monkeypatch.delenv("WATCHDOG_HOME")
    live = tmp_path / "livehome"
    (live / ".watchdog").mkdir(parents=True)
    f = live / ".watchdog" / "plugin-held.json"
    f.write_text('{"ok": {"hash": "x"}}', encoding="utf-8")
    monkeypatch.setenv("HOME", str(live))
    monkeypatch.setenv("WATCHDOG_TEST_LIVE_HOME", str(live))
    assert plugin_registry.held() == {}
    assert plugin_registry._hold("n", "/d", "h", plugin_registry._held_path()) is False
    assert plugin_registry.release("ok") is False
    assert f.read_text(encoding="utf-8") == '{"ok": {"hash": "x"}}'


# ------------------------------------------------------------------ 알림과 마지막 결과

def test_batch_reports_held_plugin_once_a_day(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(root))
    for name in ("bad", "unused", "fixed"):
        d = _plugin(root, name, HANG)
        plugin_registry._hold(name, str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    monkeypatch.setenv("WATCHDOG_PLUGINS", "bad,fixed")               # 안 켠 것은 알리지 않는다
    (root / "fixed" / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(batch, "ensure_catalog_jobs", lambda *a, **kw: [])     # 잡 없이 돈다
    for _ in range(2):
        batch.run_due("2026-08-21T03:33:00")
    conn = tracker.connect()
    rows = conn.execute("SELECT title, body, url FROM notification WHERE dedup LIKE 'plugin-fail:%'").fetchall()
    conn.close()
    assert [(r["title"], r["url"]) for r in rows] == [("플러그인 꺼짐: bad", "/settings#sec-skipped")]
    assert "건너뛴다" in rows[0]["body"]


def test_held_skipped_lists_only_what_the_next_start_skips(tmp_path, monkeypatch):
    """배포가 「건너뛰는 것」을 알릴 때 읽는 길 — 켠 것 가운데 기록과 코드 해시가 같은 것만. 코드가 바뀐 것·안 켠 것은 뺀다."""
    root = tmp_path / "plugins"
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(root))
    for name in ("bad", "unused", "fixed"):
        d = _plugin(root, name, HANG)
        plugin_registry._hold(name, str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    monkeypatch.setenv("WATCHDOG_PLUGINS", "bad,fixed")
    (root / "fixed" / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    assert [(n, d) for n, _rec, d in plugin_registry.held_skipped()] == [("bad", str(root / "bad"))]
    plugin_registry.release("bad")
    assert plugin_registry.held_skipped() == []


def test_batch_runs_even_if_the_report_breaks(monkeypatch, capsys):
    def boom(*a, **kw):
        raise OSError("플러그인 폴더를 못 읽는다")
    monkeypatch.setattr(plugin_registry, "report_held", boom)
    batch.run_due("2026-08-21T03:33:00")
    assert "못 읽는다" in capsys.readouterr().err


def test_last_results_is_replaced_on_each_load(tmp_path, monkeypatch):
    monkeypatch.setattr(plugin_registry, "LAST_RESULTS", [])
    _plugin(tmp_path / "plugins", "bad", EXIT3)
    _load(tmp_path)
    assert [(r.name, r.state) for r in plugin_registry.LAST_RESULTS] == [("bad", "failed")]
    (tmp_path / "plugins" / "bad" / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    _load(tmp_path)
    assert [(r.name, r.state) for r in plugin_registry.LAST_RESULTS] == [("bad", "loaded")]


def test_skipped_rows_split_hung_again_and_failed(tmp_path, monkeypatch):
    """설정 화면 「켤 때 빠진 것」이 읽는 줄 — 멈춰서 다음에도 건너뛸 것, 「다시 켜기」를 눌렀거나 코드가 바뀌어 다음에 다시 실릴 것,
    그냥 실패한 것을 가른다."""
    monkeypatch.setattr(plugin_registry, "LAST_RESULTS", [])
    monkeypatch.setattr(plugin_registry, "_RELEASED", set())
    root = tmp_path / "plugins"
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(root))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "bad,fix,hang,late")
    _plugin(root, "bad", EXIT3)
    for name in ("fix", "hang"):
        d = _plugin(root, name, HANG)
        plugin_registry._hold(name, str(d), plugin_registry.code_hash(str(d)), plugin_registry._held_path())
    late = _plugin(root, "late", "def register(reg):\n    pass\n")
    res = {r.name: r for r in plugin_registry.load_all(FakeHost().host())}
    assert [(n, res[n].state, res[n].held) for n in ("bad", "fix", "hang", "late")] == [
        ("bad", "failed", False), ("fix", "failed", True), ("hang", "failed", True), ("late", "loaded", False)]

    def rows():
        return [(n, k) for n, k, _w in plugin_registry.skipped_rows()]
    assert rows() == [("bad", "failed"), ("fix", "hung"), ("hang", "hung")]
    assert "sys.exit(3)" in plugin_registry.skipped_rows()[0][2]
    (root / "fix" / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    assert plugin_registry.release("hang") is True                    # 기록이 지워져도 줄은 남는다 — 이 콘솔은 그대로다
    assert rows() == [("bad", "failed"), ("fix", "again"), ("hang", "again")]
    # 이 콘솔은 실었는데 다른 프로세스(배치)가 멈춰 적은 것 — 눌러도 줄이 사라지지 않는다
    plugin_registry._hold("late", str(late), plugin_registry.code_hash(str(late)), plugin_registry._held_path())
    assert ("late", "hung") in rows()
    plugin_registry.release("late")
    assert ("late", "again") in rows()
    monkeypatch.setenv("WATCHDOG_PLUGINS", "bad")                     # 끈 플러그인은 다음에 켜지지 않는다
    assert ("late", "again") not in rows()


def test_skipped_rows_name_a_nameless_failure_by_its_folder(monkeypatch):
    monkeypatch.setattr(plugin_registry, "_RELEASED", set())
    monkeypatch.setattr(plugin_registry, "LAST_RESULTS", [
        plugin_registry.Result("", "failed", "plugin.toml 을 못 읽었다", "/p/broken/"), plugin_registry.Result("x", "off")])
    assert plugin_registry.skipped_rows(env={}, plugins_dir="/nonexistent") == [("broken", "failed", "plugin.toml 을 못 읽었다")]
