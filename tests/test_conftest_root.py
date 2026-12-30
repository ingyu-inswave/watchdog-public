"""루트 conftest 승격(판 B)의 계약 — conftest 는 import 되는 모듈이 아니다."""
import pathlib
import re

import pytest

WD = pathlib.Path(__file__).resolve().parent.parent
_FROM = re.compile(r'^\s*from conftest import|__import__\("conftest"\)|^\s*import conftest\b', re.M)


def test_no_conftest_import_left():
    files = (sorted(WD.glob("tests/*.py")) + sorted(WD.glob("plugins/*/tests/*.py"))
             + sorted(WD.parent.glob("watchdog-personal/*/tests/*.py")))
    hits = [str(p.relative_to(WD.parent)) for p in files
            if _FROM.search(p.read_text(encoding="utf-8"))]
    assert hits == [], f"conftest 를 모듈로 import 한다 — tests/helpers.py 로: {hits}"


def test_conftest_lives_at_rootdir_only():
    assert (WD / "conftest.py").is_file() and not (WD / "tests" / "conftest.py").exists()


def test_root_conftest_imports_no_plugin_module():
    """플러그인 격리는 플러그인의 `tests/isolate.py` 가 갖는다(루트 `_plugin_isolation` 이 부른다).
    루트 conftest 가 플러그인 모듈을 import 하면 그 플러그인을 끈 실행에서 conftest 째 죽고(판 B 이사 때
    `import ai_sessions` 가 그랬다), 핵심이 플러그인 이름을 다시 알게 된다."""
    import ast
    plugin_mods = {p.stem for p in [*WD.glob("plugins/*/*.py"),
                                    *WD.parent.glob("watchdog-personal/*/*.py")]
                   if p.name != "plugin.py"}
    names = set()
    for node in ast.walk(ast.parse((WD / "conftest.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert not (names & plugin_mods), f"루트 conftest 가 플러그인 모듈을 import 한다: {sorted(names & plugin_mods)}"


# ── 되돌리기가 운영 자리의 가림을 못 푼다(이슈 #20755) ───────────────────────

def test_undo_fails_the_test_and_keeps_the_masks(tmp_path, monkeypatch):
    import issue_report
    import tracker
    masked = (tracker.DB_PATH, issue_report.REPORTS_DIR)
    assert all(str(p).startswith(str(tmp_path)) for p in masked)
    monkeypatch.setenv("WD_20755", "1")
    with pytest.raises(pytest.fail.Exception, match=r"monkeypatch\.context\(\)"):
        getattr(monkeypatch, "undo")()              # 아래 소스 검사에 안 걸리는 꼴 — 부르면 지는지를 잰다
    assert (tracker.DB_PATH, issue_report.REPORTS_DIR) == masked


def test_context_puts_back_only_its_own(monkeypatch):
    import os
    import issue_report
    masked = issue_report.REPORTS_DIR
    assert "WD_20755" not in os.environ             # 앞 시험이 건 것은 끝에서 되돌아갔다
    monkeypatch.setenv("WD_20755", "밖")
    with monkeypatch.context() as mp:
        mp.setenv("WD_20755", "안")
        mp.setattr(issue_report, "REPORTS_DIR", "/없음")
        mp.undo()                                   # 제 것만 푸는 객체라 막지 않는다
        assert os.environ["WD_20755"] == "밖" and issue_report.REPORTS_DIR == masked
        mp.setenv("WD_20755", "안")
    assert os.environ["WD_20755"] == "밖" and issue_report.REPORTS_DIR == masked


def test_no_test_calls_undo_on_the_shared_monkeypatch():
    """부르면 그 시험이 지지만(`_MaskedPatch`), 머지 게이트의 짧은 점검은 시험 대부분을 안 돈다 — 소스에서도 본다."""
    import ast
    hits = []
    for p in [WD / "conftest.py", *sorted(WD.glob("tests/**/*.py")), *sorted(WD.glob("plugins/**/tests/**/*.py"))]:
        text = p.read_text(encoding="utf-8")
        if "monkeypatch.undo(" not in text:
            continue
        hits += [f"{p.relative_to(WD)}:{n.lineno}" for n in ast.walk(ast.parse(text))
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "undo"
                 and isinstance(n.func.value, ast.Name) and n.func.value.id == "monkeypatch"]
    assert hits == [], f"conftest 의 가림까지 푼다 — `with monkeypatch.context() as mp:` 로: {hits}"


# ── 시험마다 도는 준비는 고정물 하나다(이슈 #20770) ─────────────────────────

def _root_module(config):
    return next(p for p in config.pluginmanager.get_plugins()
                if getattr(p, "__file__", None) and pathlib.Path(p.__file__).resolve() == WD / "conftest.py")


def test_only_one_fixture_runs_by_itself_from_the_root_conftest():
    """저절로 도는 고정물은 시험 하나하나의 이름표에 따로 적힌다 — 84개일 때 xdist 워커마다 1.2GB 와 CPU 2분이었다. `@every_test` 로 써라."""
    import ast
    tree = ast.parse((WD / "conftest.py").read_text(encoding="utf-8"))
    own = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
           for d in n.decorator_list if "autouse=True" in ast.unparse(d)]
    assert own == ["_every_test"], f"루트 conftest 에서 저절로 도는 고정물은 하나다 — `@every_test` 로 바꿔라: {own}"


def test_every_test_functions_all_run_and_their_names_still_give_values(request, _every_test, _no_coord_poke):
    root = _root_module(request.config)
    assert len(root._EVERY) > 80 and set(root._EVERY) <= set(_every_test)
    assert _no_coord_poke is _every_test["_no_coord_poke"]        # 이름을 인자로 받는 시험은 그 함수가 낸 값을 받는다


def test_every_test_runs_needs_first_and_cleans_up_backwards_even_after_a_failure(request, monkeypatch):
    root, said = _root_module(request.config), []

    def b(a):
        said.append(f"b({a})")
        yield "B"
        said.append("b 치움")
        raise ValueError("치우다 짐")

    def c(tmp_path):
        said.append(tmp_path)
        yield
        said.append("c 치움")

    def z():
        said.append("z")
        return "Z"
    monkeypatch.setattr(root, "_EVERY", {})
    for fn, needs, gen in ((b, ("z",), True), (c, ("tmp_path",), True), (z, (), False)):
        root._EVERY[fn.__name__] = (lambda f: lambda **kw: f(*kw.values()))(fn), needs, gen
    it = root._every_test.__wrapped__(None, "자리", None, None)
    got = next(it)
    assert (got["b"], got["z"], said) == ("B", "Z", ["z", "b(Z)", "자리"])
    with pytest.raises(ValueError, match="치우다 짐"):
        next(it)
    assert said[3:] == ["c 치움", "b 치움"]


def test_a_step_that_fails_midway_leaves_nothing_open(request, monkeypatch):
    root, said = _root_module(request.config), []

    def a():
        yield
        said.append("a 치움")

    def b():
        raise RuntimeError("준비하다 짐")
    monkeypatch.setattr(root, "_EVERY", {"a": (a, (), True), "b": (b, (), False)})
    with pytest.raises(RuntimeError, match="준비하다 짐"):
        next(root._every_test.__wrapped__(None, None, None, None))
    assert said == ["a 치움"]


def test_masking_the_console_repo_starts_no_git(monkeypatch, request):
    """옛 값을 읽어 가면 `config.__getattr__` 이 git 을 세 번 띄운다 — 시험 5만 건에 15만 번이었다."""
    import config
    root = _root_module(request.config)
    monkeypatch.setattr(config, "_git_rev_parse", lambda *a: pytest.fail("git 을 띄웠다"))
    monkeypatch.delitem(vars(config), "SELF_REPO")
    with monkeypatch.context() as mp:
        root._EVERY["_fake_merge_repos"][0](mp)
        assert config.SELF_REPO == ("claude", "tools/watchdog")
    assert "SELF_REPO" not in vars(config)


# ── 설정에 기댄 ui 캐시는 다음 시험으로 안 샌다(이슈 #20847) ────────────────

def test_a_full_settings_save_leaves_no_ui_cache_behind(request, monkeypatch):
    """전체 폼 저장은 안 실린 확인 칸을 끔으로 적고 `ui` 캐시를 데운다. 준비 함수가 건 되돌리기만으로 앞 값이 서야 한다."""
    import settings_page
    import ui
    root = _root_module(request.config)

    def now():
        return {n: getattr(ui, n) for n in root._SETTING_CACHES}
    was = now()
    with monkeypatch.context() as mp:
        root._EVERY["_keep_setting_caches"][0](mp, None)
        settings_page.handle_save({"token": ["T"], "_form": ["settings"]})
        ui.set_hotkeys({}, False, False)
        changed = {n for n, v in now().items() if v != was[n]}
        assert {"_POP", "_FAB", "_HK"} <= changed and not ui.popout_btn_on()
    assert now() == was


# ── 안 닫은 연결 거두기(이슈 #20552) ─────────────────────────────────────────

def test_unclosed_connections_are_collected_before_the_fd_limit(request, tmp_path):
    """안 닫은 sqlite 연결은 제 문장 캐시와 서로 가리켜 순환 gc 때만 닫힌다 — 시험이 끝날 때 열린 파일이 많으면 루트 conftest 가 거둔다."""
    import gc
    import os
    import sqlite3
    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("/proc 이 없다")
    root = next(p for p in request.config.pluginmanager.get_plugins()
                if getattr(p, "__file__", None) and pathlib.Path(p.__file__).resolve() == WD / "conftest.py")
    path = str(tmp_path / "a.db")
    sqlite3.connect(path).close()

    def held():
        return sum(1 for o in gc.get_objects() if isinstance(o, _Leaky))

    class _Leaky(sqlite3.Connection):
        pass
    was = root._FD["next"]
    gc.disable()
    try:
        for _ in range(40):
            sqlite3.connect(path, factory=_Leaky)
        root._FD["next"] = 10 ** 6
        root.pytest_runtest_logfinish("n", None)
        assert held() == 40                       # 파일이 적으면 gc 를 안 부른다 — 시험마다 부르면 전체 시험이 느려진다
        root._FD["next"] = 1
        root.pytest_runtest_logfinish("n", None)
        assert held() == 0
        assert root._FD["next"] > root._open_files()          # 거두고도 많이 남으면 문턱을 올린다 — 시험마다 되풀이하지 않는다
    finally:
        gc.enable()
        root._FD["next"] = was


# ── 플러그인 환경 고정(판 B 머지 전 리뷰 Critical) ─────────────────────────
# 배포 뒤 콘솔 프로세스는 `WATCHDOG_PLUGIN_PATH`(개인 플러그인 배포 사본)를 갖고, 머지 워커와 게이트가
# 그 값을 물려받는다. 루트 conftest 가 그 값을 존중하면 스위트는 배포 사본(tests/ 없음 → isolate.py
# 없음)을 싣는다 — 격리 훅이 빈손이 되고 mangru 테스트가 브랜치 대신 배포본을 잰다.
_PLUGIN_ENV = ("WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS",
               "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_TEST_PLUGINS")


def _clean_env(tmp_path, **extra):
    import os
    env = {k: v for k, v in os.environ.items()
           if k not in _PLUGIN_ENV and not k.startswith("PYTEST_")}
    env["WATCHDOG_TRACKER_DB"] = str(tmp_path / "t.db")
    env.update(extra)
    return env


def _deployed_copy(tmp_path):
    """배포 사본 꼴 — `bin/deploy-console` 이 하듯 tests/·__pycache__·conftest.py 를 뺀 mangru."""
    import shutil
    from helpers import skip_without_personal
    ext = tmp_path / "deployed"
    shutil.copytree(skip_without_personal("mangru"), ext / "mangru",
                    ignore=shutil.ignore_patterns("tests", "__pycache__", "conftest.py"))
    assert not (ext / "mangru" / "tests").exists()
    return str(ext)


def _probe_run(tmp_path, **extra):
    """개인 mangru 의 프로브를 자식 pytest 로 돌린다. 개인 묶음(`config.PERSONAL_SRC`)이 없는 사본(공개 레포)에서는 잴
    것이 없어 건너뛴다 — 프로브가 개인 쪽에 산다(4단계 판 A · 이슈 #2294 판 A, `helpers.needs_personal` 규칙)."""
    import subprocess
    import sys
    from helpers import skip_without_personal
    probe = skip_without_personal("mangru", "tests", "test_mangru_probe_isolation.py")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "--color=no", str(probe)],
                          cwd=WD, env=_clean_env(tmp_path, **extra),
                          capture_output=True, text=True, timeout=300)


def test_inherited_plugin_path_does_not_reach_the_suite(tmp_path):
    """pytest 가 뜨기 전에 환경에 배포 사본 경로가 있어도 개인 프로브는 초록이다."""
    from helpers import skip_without_personal
    skip_without_personal("mangru")
    p = _probe_run(tmp_path, WATCHDOG_PLUGIN_PATH=_deployed_copy(tmp_path))
    assert p.returncode == 0 and "2 passed" in p.stdout, p.stdout[-3000:] + p.stderr[-2000:]


def test_inherited_enable_list_does_not_reach_the_suite(tmp_path):
    """켤 목록(`WATCHDOG_PLUGINS`)이 물려 들어와 mangru 를 꺼도 스위트는 기본값(찾은 것 전부)으로 돈다."""
    p = _probe_run(tmp_path, WATCHDOG_PLUGINS="ntfy")
    assert p.returncode == 0 and "2 passed" in p.stdout, p.stdout[-3000:] + p.stderr[-2000:]


def _conftest_env(tmp_path, **extra):
    """자식에서 루트 conftest 를 실은 뒤의 (WATCHDOG_PLUGIN_PATH, WATCHDOG_PLUGINS)."""
    import json
    import subprocess
    import sys
    code = ("import json, os, conftest\n"
            "print(json.dumps([os.environ.get('WATCHDOG_PLUGIN_PATH'),"
            " os.environ.get('WATCHDOG_PLUGINS')]))\n")
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, env=_clean_env(tmp_path, **extra),
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_conftest_pins_plugin_env_and_honours_only_the_test_opt_ins(tmp_path):
    assert _conftest_env(tmp_path) == ["", None]
    assert _conftest_env(tmp_path, WATCHDOG_PLUGIN_PATH="/elsewhere",
                         WATCHDOG_PLUGINS="ntfy") == ["", None]
    # 다른 값으로 돌리고 싶으면 이름이 다른 변수로 명시한다.
    assert _conftest_env(tmp_path, WATCHDOG_PLUGIN_PATH="/elsewhere",
                         WATCHDOG_TEST_PLUGIN_PATH="/other",
                         WATCHDOG_TEST_PLUGINS="ntfy") == ["/other", "ntfy"]


def test_core_suite_needs_no_external_plugin(tmp_path):
    """관제소 스위트의 바깥 플러그인 경로 기본값은 **빈 값**이다(4단계 판 A, 결정 1083.12) — 발행본에는 형제
    개인 디렉터리가 없고, 핵심 테스트는 개인 플러그인 없이 초록이어야 한다. 루트 conftest 의 코드(독스트링·
    주석 밖)에는 개인 디렉터리 이름이 없다 — 개인 쪽은 제 conftest 가 켠다."""
    import ast
    assert _conftest_env(tmp_path)[0] == ""
    tree = ast.parse((WD / "conftest.py").read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    lits = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
            and isinstance(n.value, str) and id(n) not in docs]
    assert not [v for v in lits if "watchdog-personal" in v], "루트 conftest 가 개인 디렉터리를 가리킨다"


def test_personal_conftest_turns_on_its_own_path():
    """개인 쪽 conftest 는 루트 conftest 를 싣기 **전에** 제 디렉터리를 바깥 경로로 켠다 — 안 켜면 개인
    테스트가 제 플러그인 없는 콘솔을 잰다. 부르는 쪽이 명시한 값이 이긴다(`setdefault`)."""
    from helpers import skip_without_personal
    src = skip_without_personal("conftest.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("WATCHDOG_TEST_PLUGIN_PATH", _HERE)' in src
    assert src.index("WATCHDOG_TEST_PLUGIN_PATH") < src.index("exec_module(_root)")


# ── 사이트 설정 고정(이슈 #1050, 3단계 판 A) ───────────────────────────────
# `config` 의 상수는 import 때 site.toml 에서 값을 받는다. 스위트가 사용자의 `~/.watchdog/site.toml`
# 이나 물려받은 `WATCHDOG_SITE` 를 읽으면 기본값 테스트가 머신마다 갈린다 — 그래서 없는 파일로 고정한다.

def _conftest_site(tmp_path, **extra):
    import json
    import subprocess
    import sys
    code = ("import json, os, conftest\n"
            "print(json.dumps(os.environ.get('WATCHDOG_SITE')))\n")
    env = _clean_env(tmp_path, **extra)
    for k in ("WATCHDOG_SITE", "WATCHDOG_TEST_SITE"):
        if k not in extra:
            env.pop(k, None)
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_root_conftest_pins_site_to_missing_file(tmp_path):
    import os
    real = tmp_path / "inherited-site.toml"
    real.write_text('[console]\nbind = "192.0.2.1"\n', encoding="utf-8")
    for extra in ({}, {"WATCHDOG_SITE": str(real)}):
        got = _conftest_site(tmp_path, **extra)
        assert got and got != str(real), got           # 물려받은 값은 안 쓴다
        assert not os.path.exists(got), got             # 없는 파일 — 사이트 설정 없음
    # 다른 값으로 돌리고 싶으면 이름이 다른 변수로 명시한다.
    assert _conftest_site(tmp_path, WATCHDOG_SITE="/elsewhere",
                          WATCHDOG_TEST_SITE=str(real)) == str(real)


# ── 셸의 콘솔 주소·토큰 자리 지우기(이슈 #20296) ──────────────────────────
# `config` 는 import 때 이 env 로 콘솔 주소(`OPS_SVC_BASE`)와 토큰 파일 자리를 정한다. 사본 콘솔을 가리키려 그 값을 준
# 셸에서 시험을 돌리면 셸의 값이 시험 속 콘솔이 되어, 평문 기본 주소를 전제한 시험이 거짓으로 졌다(12-11 실측 39건).
_SHELL_CONSOLE_ENV = ("WATCHDOG_OPS", "OPS_SVC_HOST", "OPS_SVC_PORT", "WATCHDOG_TLS_CERT", "WATCHDOG_TOKEN_FILE")


def _conftest_console(tmp_path, **extra):
    """자식에서 루트 conftest 를 실은 뒤의 ({이름: env 값}, `config.OPS_SVC_BASE`, `config.TOKEN_PATH`)."""
    import json
    import subprocess
    import sys
    code = ("import json, os, sys, conftest, config\n"
            "print(json.dumps([{k: os.environ.get(k) for k in sys.argv[1:]}, config.OPS_SVC_BASE,"
            " config.TOKEN_PATH]))\n")
    p = subprocess.run([sys.executable, "-c", code, *_SHELL_CONSOLE_ENV], cwd=WD,
                       env=_clean_env(tmp_path, **extra), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_shell_console_env_does_not_reach_the_suite(tmp_path):
    """셸이 콘솔 주소(`WATCHDOG_OPS`)·바인드(`OPS_SVC_HOST`·`OPS_SVC_PORT`)·인증서(`WATCHDOG_TLS_CERT`)·토큰 파일
    (`WATCHDOG_TOKEN_FILE`)을 줘도 conftest 를 실은 뒤에는 값이 없고, 콘솔 주소는 사이트 설정 없는 기본값이다. 값마다
    주소나 토큰 자리를 바꾸는 꼴로 준다 — 인증서와 토큰 파일은 있어야 먹는다. 값이 필요한 시험은 제 몸에서 monkeypatch 로 준다."""
    cert, tok = tmp_path / "shell.crt", tmp_path / "shell-token"
    cert.write_text("x", encoding="utf-8")
    tok.write_text("shell-token\n", encoding="utf-8")
    got, base, token_path = _conftest_console(
        tmp_path, WATCHDOG_OPS="https://127.0.0.1:9", OPS_SVC_HOST="192.0.2.10", OPS_SVC_PORT="8191",
        WATCHDOG_TLS_CERT=str(cert), WATCHDOG_TOKEN_FILE=str(tok))
    assert got == {k: None for k in _SHELL_CONSOLE_ENV}
    assert base == "http://127.0.0.1:8097"
    assert token_path != str(tok)


# ── 운영의 「부탁을 보낸 적 있다」 표시(이슈 #20739) ─────────────────────────
def test_the_errand_mark_of_this_machine_does_not_reach_the_suite(tmp_path):
    """진짜 홈에 표시(`errand.used`)가 있어도 시험은 「보낸 적 없다」에서 시작하고, 시험이 표시해도 진짜 홈에는 안 선다. 제 뿌리를 둔 시험은
    제 자리를 본다. 12-26 에 시험 하나가 만든 그 파일 때문에 다른 PC 가 없는 목록이 등록부를 읽어 두 시험이 졌다."""
    import os

    import errand
    import wdhome
    live = os.path.join(wdhome.root(), "run", errand._LOCK)
    was = os.path.exists(live) and os.stat(live).st_ctime_ns
    assert not errand.used()
    errand._mark_used()
    assert errand.used() and wdhome.path("run", errand._LOCK) != live
    assert (os.path.exists(live) and os.stat(live).st_ctime_ns) == was
    with pytest.MonkeyPatch.context() as m:
        m.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
        assert not errand.used() and wdhome.path("run", errand._LOCK) == str(tmp_path / "home" / "run" / errand._LOCK)


def test_the_first_list_mark_of_this_machine_is_never_written_by_the_suite(monkeypatch):
    """작업자의 잡이 남기는 「첫 목록을 냈다」 표시는 진짜 홈에 안 선다(이슈 #20676) — 남으면 그 PC 를 처음 이은 날 정리가 목록 없이 지운다.
    conftest 를 빼고 돌리면 쓰는 함수가 던진다."""
    import os

    import farjobs
    import wdhome
    live = os.path.join(wdhome.root(), "run", "far-jobs")
    seen = os.path.exists(live) and sorted(os.listdir(live))
    assert farjobs.listed("zz-conftest", [])[0]
    assert not farjobs.first("zz-conftest")
    assert (os.path.exists(live) and sorted(os.listdir(live))) == seen
    import mirror
    miss = os.path.join(wdhome.root(), "run", "mirror-miss.jsonl")
    was = os.path.exists(miss) and os.stat(miss).st_size
    mirror.miss("zz-conftest")
    assert os.path.exists(wdhome.path("run", "mirror-miss.jsonl")) and (os.path.exists(miss) and os.stat(miss).st_size) == was
    monkeypatch.setattr(wdhome, "path", lambda *parts: os.path.join(wdhome.default_root(), *parts))
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: pytest.fail("막이보다 먼저 폴더를 만들었다"))
    for write in (lambda: farjobs._write(farjobs._listed("zz-conftest"), {}), lambda: farjobs._hold("zz-conftest")):
        with pytest.raises(wdhome.LiveStateInTest):
            write()
