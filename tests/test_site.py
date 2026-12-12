"""사이트 설정 `site.toml`(이슈 #1050, 3단계 판 A) — `sitecfg` 와 그 값을 받는 `config` 상수.

`config` 의 상수는 import 때 정해지므로 상수 쪽 테스트는 모두 자식 프로세스에서 `config` 를
싣고 JSON 으로 받는다. 자식 env 는 관제소 설정 이름(`WATCHDOG_*`, `OPS_SVC_*`, `ESQ_CS_*`)을
지운 깨끗한 것에서 시작한다 — 루트 conftest 가 세운 값이 섞이면 「env 만, site 만」이 갈리지 않는다.

테스트 값의 IP 는 문서용 대역 192.0.2.0/24, 홈 경로는 `tmp_path`, 메일은 example 도메인만 쓴다.
"""
import json
import os
import re
import subprocess
import sys
import tomllib

import pytest

import sitecfg

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRUB_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_")


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}
    env.update(extra)
    return env


def _run(code, **extra):
    return subprocess.run([sys.executable, "-c", code], cwd=WD, env=_clean_env(**extra),
                          capture_output=True, text=True, timeout=120)


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return str(path)


# ── sitecfg 자체 ────────────────────────────────────────────────────────────

def test_site_missing_file_is_empty(tmp_path, monkeypatch):
    missing = str(tmp_path / "nope" / "site.toml")
    assert sitecfg.load(missing) == {}
    # 일반 파일이 아니면(디렉터리) 역시 빈 설정 — 기동을 막지 않는다.
    assert sitecfg.load(str(tmp_path)) == {}
    monkeypatch.setenv("WATCHDOG_SITE", missing)
    sitecfg.reset_for_tests()
    assert sitecfg.get("console.bind") is None
    assert sitecfg.get("console.bind", "x") == "x"


def test_site_get_reads_dotted_keys_and_follows_the_env_path(tmp_path, monkeypatch):
    a = _write(tmp_path / "a.toml", '[console]\nbind = "192.0.2.1"\nport = 9001\n')
    b = _write(tmp_path / "b.toml", '[console]\nbind = "192.0.2.2"\n')
    monkeypatch.setenv("WATCHDOG_SITE", a)
    sitecfg.reset_for_tests()
    assert sitecfg.get("console.bind") == "192.0.2.1"
    assert sitecfg.get("console.port") == 9001
    assert sitecfg.get("console.url") is None
    assert sitecfg.get("console.bind.deeper", "d") == "d"   # 문자열 안으로는 못 들어간다
    assert sitecfg.get("console") == {"bind": "192.0.2.1", "port": 9001}
    # 경로가 바뀌면 다시 읽는다(캐시는 경로 한 벌).
    monkeypatch.setenv("WATCHDOG_SITE", b)
    assert sitecfg.get("console.bind") == "192.0.2.2"


def test_site_broken_toml_refuses_start(tmp_path):
    bad = _write(tmp_path / "site.toml", "[console\nbind = \n")
    with pytest.raises(sitecfg.SiteError) as ei:
        sitecfg.load(bad)
    assert bad in str(ei.value)
    p = _run("import config", WATCHDOG_SITE=bad)
    assert p.returncode != 0, p.stdout
    assert bad in p.stderr, p.stderr[-2000:]


def test_is_loopback():
    for h in ("127.0.0.1", "127.1.2.3", "::1", "[::1]", "localhost", "LOCALHOST"):
        assert sitecfg.is_loopback(h), h
    for h in ("", None, "0.0.0.0", "::", "192.0.2.1", "example.com", "localhost.example.com"):
        assert not sitecfg.is_loopback(h), h


# ── 예시 파일 ──────────────────────────────────────────────────────────────

# 개인 리터럴 규칙(spec 6절, 계획 Task 9 의 여섯 규칙과 같은 뜻). 이 파일도 발행 트리라 걸리는
# 글자를 그대로 적지 않고 조각을 이어 짓는다.
_PERSONAL_RULES = {
    "home_abs": re.compile("/" + "home" + r"/[a-z_][a-z0-9_-]*/"),
    "priv_ip": re.compile(r"(?<![\d.])(?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))(?:\.\d{1,3}){2,3}(?![\d.])"),
    "email": re.compile(r"(?<![\w.+-])(?!git@)[\w.+-]+@(?!example\.(?:com|org|net)\b)[\w-]+(?:\.[\w-]+)+"),
    "self_loc": re.compile(re.escape("/".join((".claude", "tools", "watchdog")))),
    "deploy_loc": re.compile(r"(?:~|%h)/" + "watch" + r"dog\b(?!-)"),
}


def _local_identity():
    vals = [os.path.expanduser("~"), os.environ.get("USER", "")]
    try:
        import socket
        vals.append(socket.gethostname())
    except OSError:
        pass
    return [v for v in vals if v and len(v) >= 3]


def test_site_example_parses_and_has_no_personal_value():
    path = os.path.join(WD, "site.example.toml")
    with open(path, "rb") as f:
        data = tomllib.load(f)
    # 공통 계약 표의 절이 모두 있다(값이 주석뿐인 절도 머리는 둔다).
    for sect in ("me", "instance", "console", "tls", "claude", "plugins", "notify", "merge", "code",
                 "backup", "work_hours", "paths", "publish"):
        assert sect in data, sect
    assert sitecfg.load(path) == data
    text = open(path, encoding="utf-8").read()
    hits = {name: rx.findall(text) for name, rx in _PERSONAL_RULES.items()}
    assert not any(hits.values()), hits
    for v in _local_identity():
        assert v not in text, "예시 파일에 이 머신의 신원 값이 있다"


def test_neutral_dir_defaults_under_watchdog_and_takes_the_site_value(tmp_path):
    """중립 작업 폴더(이슈 #20179) — site `[repos] neutral_dir`, 없으면 `~/.watchdog/no-repo`. `~` 를 푼다."""
    code = "import json, config\nprint(json.dumps(config.NEUTRAL_DIR))\n"
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "absent.toml"))
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == str(tmp_path / ".watchdog" / "no-repo")
    site = _write(tmp_path / "site.toml", '[repos]\nneutral_dir = "~/elsewhere/plain"\n')
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == str(tmp_path / "elsewhere" / "plain")
    example = open(os.path.join(WD, "site.example.toml"), encoding="utf-8").read()
    assert '# neutral_dir = "~/.watchdog/no-repo"' in example


def test_neutral_dir_falls_back_when_blank_or_relative(tmp_path):
    """빈 값·공백뿐·상대경로면 기본값으로 두고 stderr 에 한 줄 — 상대경로는 세션 cwd 따라 다른 곳이 된다(이슈 #20179)."""
    code = "import json, config\nprint(json.dumps(config.NEUTRAL_DIR))\n"
    want = str(tmp_path / ".watchdog" / "no-repo")
    for raw in ("   ", "relative/dir", "./here"):
        site = _write(tmp_path / "site.toml", f'[repos]\nneutral_dir = "{raw}"\n')
        p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=site)
        assert p.returncode == 0, p.stderr
        assert json.loads(p.stdout) == want, raw
        assert "neutral_dir" in p.stderr and p.stderr.strip().count("\n") == 0, (raw, p.stderr)
    site = _write(tmp_path / "site.toml", '[repos]\nneutral_dir = ""\n')
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert json.loads(p.stdout) == want and p.stderr.strip() == "", p.stderr


# ── config 상수: env → site.toml → 중립 기본값(Task 3) ─────────────────────

_NAMES = ("CONSOLE_BIND", "CONSOLE_PORT", "TLS_CERT_REL", "TLS_KEY_REL", "TLS_CERT", "TLS_KEY",
          "OPS_SVC_BASE", "LEGACY_OPS_BASES", "CODE_SERVER_BASE", "CODE_OPEN_REPOS",
          "CLAUDE_RUN_SSH", "CLAUDE_BIN")


def _config_values(tmp_path, site_text=None, **env):
    """자식 프로세스에서 `config` 를 싣고 상수 값을 JSON 으로. HOME 은 tmp_path(인증서 없음)."""
    site = tmp_path / "site.toml"
    if site_text is not None:
        site.write_text(site_text, encoding="utf-8")
    elif site.exists():
        site.unlink()
    code = ("import json, config\n"
            f"print(json.dumps({{n: getattr(config, n) for n in {_NAMES!r}}}))\n")
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=str(site), **env)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# (상수, env 이름, env 값, site 절, site 값(TOML 글자), env 쪽 기대값, site 쪽 기대값, 기본값)
_ROWS = [
    ("CONSOLE_BIND", "OPS_SVC_HOST", "192.0.2.10", "console", 'bind = "192.0.2.20"',
     "192.0.2.10", "192.0.2.20", "127.0.0.1"),
    ("CONSOLE_PORT", "OPS_SVC_PORT", "9101", "console", "port = 9102", 9101, 9102, 8097),
    ("OPS_SVC_BASE", "WATCHDOG_OPS", "https://192.0.2.10:9101", "console",
     'url = "https://192.0.2.20:9102"', "https://192.0.2.10:9101", "https://192.0.2.20:9102",
     "http://127.0.0.1:8097"),
    ("CODE_SERVER_BASE", "ESQ_CS_BASE", "https://192.0.2.10:8443", "code",
     'server_url = "https://192.0.2.20:8443"', "https://192.0.2.10:8443",
     "https://192.0.2.20:8443", ""),
    ("CLAUDE_RUN_SSH", "WATCHDOG_CLAUDE_RUN_SSH", "envhost", "claude", 'run_ssh = "sitehost"',
     "envhost", "sitehost", "local"),
    ("CLAUDE_BIN", "WATCHDOG_CLAUDE_BIN", "/opt/env/claude", "claude", 'bin = "/opt/site/claude"',
     "/opt/env/claude", "/opt/site/claude", "~/.local/bin/claude"),
]


@pytest.mark.parametrize("row", _ROWS, ids=[r[0] for r in _ROWS])
def test_env_beats_site_beats_default(tmp_path, row):
    name, env_name, env_val, sect, site_line, want_env, want_site, want_default = row
    site = f"[{sect}]\n{site_line}\n"
    assert _config_values(tmp_path, None, **{env_name: env_val})[name] == want_env
    assert _config_values(tmp_path, site)[name] == want_site
    assert _config_values(tmp_path, site, **{env_name: env_val})[name] == want_env
    assert _config_values(tmp_path, None)[name] == want_default


def test_env_beats_site_beats_default_for_paths_and_lists(tmp_path):
    home = str(tmp_path)
    site = ('[tls]\ncert = "~/site/c.crt"\nkey = "~/site/c.key"\n'
            '[console]\nlegacy_urls = ["http://192.0.2.20:8097"]\n'
            '[code]\nrepos = ["~/r1", "~/r2"]\n')
    env = {"WATCHDOG_TLS_CERT": "/env/c.crt", "WATCHDOG_TLS_KEY": "/env/c.key",
           "ESQ_CS_REPOS": "~/e1:~/e2"}
    only_env = _config_values(tmp_path, None, **env)
    only_site = _config_values(tmp_path, site)
    both = _config_values(tmp_path, site, **env)
    neither = _config_values(tmp_path, None)
    assert only_env["TLS_CERT"] == both["TLS_CERT"] == "/env/c.crt"
    assert only_env["TLS_KEY"] == both["TLS_KEY"] == "/env/c.key"
    assert only_site["TLS_CERT"] == os.path.join(home, "site/c.crt")
    assert only_site["TLS_KEY"] == os.path.join(home, "site/c.key")
    assert neither["TLS_CERT"] == os.path.join(home, ".watchdog/tls/console.crt")
    assert neither["TLS_KEY"] == os.path.join(home, ".watchdog/tls/console.key")
    assert only_env["CODE_OPEN_REPOS"] == both["CODE_OPEN_REPOS"] == [
        os.path.join(home, "e1"), os.path.join(home, "e2")]
    assert only_site["CODE_OPEN_REPOS"] == [os.path.join(home, "r1"), os.path.join(home, "r2")]
    assert neither["CODE_OPEN_REPOS"] == []
    # 옛 주소는 env 가 없다 — site 만, 없으면 빈 튜플.
    assert only_site["LEGACY_OPS_BASES"] == ["http://192.0.2.20:8097"]
    assert neither["LEGACY_OPS_BASES"] == []


def test_default_base_follows_bind_and_cert(tmp_path):
    # 루프백이 아니면 https(인증서는 기동 때 따로 요구한다).
    v = _config_values(tmp_path, '[console]\nbind = "192.0.2.30"\nport = 9200\n')
    assert v["OPS_SVC_BASE"] == "https://192.0.2.30:9200"
    # 루프백이어도 인증서 파일이 있으면 https.
    cert = tmp_path / ".watchdog" / "tls" / "console.crt"
    cert.parent.mkdir(parents=True)
    cert.write_text("x", encoding="utf-8")
    assert _config_values(tmp_path, None)["OPS_SVC_BASE"] == "https://127.0.0.1:8097"
    # IPv6 루프백은 괄호로 싼다.
    cert.unlink()
    assert _config_values(tmp_path, '[console]\nbind = "::1"\n')["OPS_SVC_BASE"] == \
        "http://[::1]:8097"


def test_neutral_defaults_without_site(tmp_path):
    v = _config_values(tmp_path, None)
    assert v["OPS_SVC_BASE"] == "http://127.0.0.1:8097"
    assert v["CONSOLE_BIND"] == "127.0.0.1" and v["CONSOLE_PORT"] == 8097
    assert v["TLS_CERT_REL"] == ".watchdog/tls/console.crt"
    assert v["TLS_KEY_REL"] == ".watchdog/tls/console.key"
    assert v["CODE_SERVER_BASE"] == "" and v["CODE_OPEN_REPOS"] == []
    assert v["LEGACY_OPS_BASES"] == []
    # 대문자 상수 값 어디에도 사설 IP 가 없다.
    code = ("import json, config\n"
            "print(json.dumps({k: repr(getattr(config, k)) for k in dir(config) if k.isupper()}))\n")
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "none.toml"))
    assert p.returncode == 0, p.stderr[-3000:]
    allv = json.loads(p.stdout.strip().splitlines()[-1])
    hits = {k: _PERSONAL_RULES["priv_ip"].findall(r) for k, r in allv.items()}
    assert not any(hits.values()), {k: h for k, h in hits.items() if h}


def test_console_and_preview_bind_from_config():
    import config
    import console
    import preview
    assert console.HOST == config.CONSOLE_BIND
    assert console.PORT == config.CONSOLE_PORT
    assert preview.HOST == config.CONSOLE_BIND


def test_config_loads_by_path_without_syspath(tmp_path):
    """diff-report 꼴 — sys.path 없이 `spec_from_file_location` 으로 싣는다(`load_repo_specs`). 머지 행은 등록
    표에서만 오고 HOME 이 임시 자리라 DB 가 없으니 0 이다(등록 행을 읽는 경로 쪽은
    `test_config_repos.py::test_config_loaded_by_path_reads_registry`)."""
    code = ("import importlib.util, json, sys\n"
            f"spec = importlib.util.spec_from_file_location('wdcfg', {os.path.join(WD, 'config.py')!r})\n"
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "print(json.dumps([sorted(m.MERGE_REPOS), m.sitecfg.__file__]))\n")
    p = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(tmp_path),
                       env=_clean_env(HOME=str(tmp_path)),
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    keys, sitecfg_file = json.loads(p.stdout.strip().splitlines()[-1])
    assert keys == []
    assert os.path.realpath(sitecfg_file) == os.path.realpath(os.path.join(WD, "sitecfg.py"))


def test_code_server_links_off_without_url(monkeypatch, tmp_path):
    import codeopen
    import codeview
    import config
    import gitlog
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "")
    assert codeopen.url_for(str(tmp_path)) is None
    assert codeopen.open_url("anything", repos=[])[0] is None
    # codeview 「편집↗」 — 워크트리가 하나여도 링크가 없다.
    monkeypatch.setattr(codeview, "_branch_map", lambda _p: {"b": [str(tmp_path)]})
    assert codeview.extra_actions({"path": str(tmp_path)}, "b", "0" * 40, "a.py") == []
    # gitlog 파일 줄 — code-server 열기 링크가 없다.
    html_ = gitlog.render_files([(1, 0, "a.py")], {}, [], str(tmp_path))
    assert "code-server 열기" not in html_ and "?folder=" not in html_
    # 주소가 있으면 셋 다 링크가 있다(대조군).
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://192.0.2.40:8443")
    assert codeopen.url_for(str(tmp_path)).startswith("https://192.0.2.40:8443/?")
    if codeview.dr is not None:
        assert codeview.extra_actions({"path": str(tmp_path)}, "b", "b", "a.py")
    assert "code-server 열기" in gitlog.render_files([(1, 0, "a.py")], {}, [], str(tmp_path))


def test_open_route_says_code_server_is_not_configured(monkeypatch):
    """`/o` 선택 창과 `/o/<슬러그>` 는 code-server 주소가 없으면 404 와 한 줄 안내 — 빈 base 로
    상대 URL 302 를 내지 않는다."""
    import codeopen
    import config
    import console  # noqa: F401 — LiveConsole 이 싣는다
    from helpers import LiveConsole
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "")
    monkeypatch.setattr(codeopen, "worktree_map", lambda repos=None: {"w06": ["/wt/w06"]})
    with LiveConsole() as c:
        for path in ("/o/w06", "/o", "/o/"):
            code, loc, body = c.get_raw(path)
            assert code == 404 and not loc, path
            assert "code-server 주소가 설정돼 있지 않다" in body, path


# ── 바깥 플러그인 경로와 켤 목록(Task 5, 결정 1049.f2) ──────────────────────

def _probe_root(tmp_path):
    """`home` 꼴 바깥 플러그인 하나(빈 등록)."""
    root = tmp_path / "outside"
    d = root / "probe_home"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text("def register(reg):\n    pass\n", encoding="utf-8")
    return root, d


_PROBE_CODE = ("import json, os, config, plugin_registry\n"
               "found, want = plugin_registry._find_enabled(os.environ, None, ..., [])\n"
               "print(json.dumps([found.get('probe_home'),\n"
               "                  config.plugin_path(), sorted(config.enabled_plugin_dirs())]))\n")


def test_plugin_path_from_site_when_env_absent(tmp_path):
    """머지 워커 꼴 — 유닛에 `WATCHDOG_PLUGIN_PATH` 가 없어도 site.toml `plugins.path` 의 바깥 플러그인을
    찾는다(결정 1049.f2). env 키가 빈 값으로 있으면 그것이 이긴다(바깥 경로 없음)."""
    root, d = _probe_root(tmp_path)
    site = _write(tmp_path / "site.toml", '[plugins]\npath = ["~/outside"]\n')
    p = _run(_PROBE_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    found, path, enabled = json.loads(p.stdout.strip().splitlines()[-1])
    assert found == str(d)
    assert path == [str(root)]
    assert "probe_home" in enabled
    # env 키가 있으면(빈 값이어도) site 를 이긴다.
    p = _run(_PROBE_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site, WATCHDOG_PLUGIN_PATH="")
    assert p.returncode == 0, p.stderr[-3000:]
    found, path, enabled = json.loads(p.stdout.strip().splitlines()[-1])
    assert found is None and path == [] and "probe_home" not in enabled


def test_plugin_path_rule_in_process(tmp_path, monkeypatch):
    import config
    site = _write(tmp_path / "site.toml", '[plugins]\npath = ["/a", "~/b"]\n')
    monkeypatch.setenv("WATCHDOG_SITE", site)
    monkeypatch.setenv("HOME", str(tmp_path))
    sitecfg.reset_for_tests()
    assert config.plugin_path({}) == ["/a", os.path.join(str(tmp_path), "b")]
    assert config.plugin_path({"WATCHDOG_PLUGIN_PATH": ""}) == []
    assert config.plugin_path({"WATCHDOG_PLUGIN_PATH": os.pathsep.join(["/x", "", "/y"])}) == ["/x", "/y"]
    # 문자열 하나도 받는다(목록 한 칸).
    _write(tmp_path / "site.toml", '[plugins]\npath = "/only"\n')
    sitecfg.reset_for_tests()
    assert config.plugin_path({}) == ["/only"]


def test_plugins_enabled_from_site(tmp_path):
    site = _write(tmp_path / "site.toml", '[plugins]\nenabled = ["ntfy"]\n')
    code = "import json, config\nprint(json.dumps(config.PLUGINS_ENABLED))\n"
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["ntfy"]
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "none.toml"))
    assert json.loads(p.stdout.strip().splitlines()[-1]) is None


# ── 세션 CLI 의 알림 발송처(Task 7) ─────────────────────────────────────────

_SINKS_CODE = "import json, config, notify\nprint(json.dumps([config.NOTIFY_SINKS, notify.enabled_sinks()]))\n"


def test_cli_reads_notify_sinks_from_site(tmp_path):
    """세션 셸 꼴 — env 에 `WATCHDOG_NOTIFY_SINKS` 가 없으면 site.toml `notify.sinks` 를 따른다. 발송은
    안 한다(값만 읽는다). 우선순위는 env → site.toml → discord."""
    site = _write(tmp_path / "site.toml", '[notify]\nsinks = ["ntfy"]\n')
    p = _run(_SINKS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["ntfy", ["ntfy"]]
    # 문자열(쉼표 목록)도 받는다.
    _write(tmp_path / "site.toml", '[notify]\nsinks = "ntfy, discord"\n')
    p = _run(_SINKS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert json.loads(p.stdout.strip().splitlines()[-1])[1] == ["ntfy", "discord"]
    # env 가 이긴다.
    p = _run(_SINKS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site, WATCHDOG_NOTIFY_SINKS="discord")
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["discord", ["discord"]]
    # 둘 다 없으면 discord.
    p = _run(_SINKS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "none.toml"))
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["discord", ["discord"]]
    # 머리말의 「알려진 한계」(세션 셸은 기본 발송처로 간다)는 지웠다.
    with open(os.path.join(WD, "bin", "notify"), encoding="utf-8") as f:
        head = f.read()
    assert "알려진 한계" not in head


# ── 플러그인 절과 설정 형 검사(판 B Task 1, 이슈 #1051) ─────────────────────

def test_plugin_section_reads_own_table(tmp_path, monkeypatch):
    site = _write(tmp_path / "site.toml",
                  '[plugins]\npath = ["/a"]\n\n[plugins.ntfy]\nserver = "http://192.0.2.1:1"\n')
    monkeypatch.setenv("WATCHDOG_SITE", site)
    sitecfg.reset_for_tests()
    assert sitecfg.section("ntfy") == {"server": "http://192.0.2.1:1"}
    # 표가 아닌 키(`plugins.path`)와 없는 절은 빈 dict 다.
    assert sitecfg.section("path") == {}
    assert sitecfg.section("nope") == {}
    # 이름 규칙 밖(점, 대문자, 빈 값)은 빈 dict — 점 경로로 남의 키를 못 집는다.
    for bad in ("", "ntfy.server", "Ntfy", "1x", None):
        assert sitecfg.section(bad) == {}, bad
    # 돌려준 dict 를 고쳐도 캐시가 안 바뀐다.
    got = sitecfg.section("ntfy")
    got["server"] = "changed"
    assert sitecfg.section("ntfy") == {"server": "http://192.0.2.1:1"}
    # 파일이 없으면 빈 dict.
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "none.toml"))
    assert sitecfg.section("ntfy") == {}


_LIST_CODE = ("import json, config\n"
              "print(json.dumps([config.LEGACY_OPS_BASES, config.CODE_OPEN_REPOS, config.NOTIFY_SINKS]))\n")


def test_site_list_keys_accept_single_string(tmp_path):
    """목록 키에 문자열 하나를 주면 원소 하나짜리 목록이다 — 글자로 쪼개지 않는다."""
    site = _write(tmp_path / "site.toml",
                  '[console]\nlegacy_urls = "http://192.0.2.1:8097"\n'
                  '[code]\nrepos = "~/r1"\n'
                  '[notify]\nsinks = "ntfy"\n')
    p = _run(_LIST_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    legacy, repos, sinks = json.loads(p.stdout.strip().splitlines()[-1])
    assert legacy == ["http://192.0.2.1:8097"]
    assert repos == [os.path.join(str(tmp_path), "r1")]
    assert sinks == "ntfy"


@pytest.mark.parametrize("site_text", [
    '[code]\nrepos = 3\n',
    '[console]\nlegacy_urls = { a = 1 }\n',
    '[notify]\nsinks = 1\n',
    '[me]\nname = 3\n',
    '[me]\nemail = ["user@example.com"]\n',
], ids=["repos-int", "legacy-table", "sinks-int", "me-name-int", "me-email-list"])
def test_site_list_keys_refuse_other_types(tmp_path, site_text):
    """목록 키에 숫자나 표, `[me]` 에 문자열 아닌 값 — 기동 거부(조용한 폴백 금지), stderr 에 경로."""
    site = _write(tmp_path / "site.toml", site_text)
    p = _run("import config", HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode != 0, p.stdout
    assert site in p.stderr, p.stderr[-2000:]
    assert "SiteError" in p.stderr, p.stderr[-2000:]


def test_me_from_site(tmp_path):
    code = "import json, config\nprint(json.dumps([config.ME_NAME, config.ME_EMAIL]))\n"
    site = _write(tmp_path / "site.toml", '[me]\nname = "사용자"\nemail = "user@example.com"\n')
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["사용자", "user@example.com"]
    p = _run(code, HOME=str(tmp_path), WATCHDOG_SITE=str(tmp_path / "none.toml"))
    assert p.returncode == 0, p.stderr[-3000:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == ["", ""]


# ── 위치 상수(이슈 #1052, 3단계 판 C) ─────────────────────────────────────

_PATHS_CODE = ("import json, config\n"
               "print(json.dumps([config.WD_DIR, config.CLI_BIN, config.CLI_ROOT, config.DEPLOY_DIR]))\n")


def test_paths_from_site(tmp_path):
    """`[paths] cli_bin`·`deploy_dir` 는 펴지 않은 글자 그대로, `CLI_ROOT` 는 `CLI_BIN` 의 부모."""
    site = _write(tmp_path / "site.toml",
                  f'[paths]\ncli_bin = "{tmp_path}/b"\ndeploy_dir = "{tmp_path}/d"\n')
    p = _run(_PATHS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode == 0, p.stderr[-3000:]
    wd, cli_bin, cli_root, deploy = json.loads(p.stdout.strip().splitlines()[-1])
    assert wd == WD
    assert cli_bin == f"{tmp_path}/b"
    assert cli_root == str(tmp_path)
    assert deploy == f"{tmp_path}/d"
    # `~` 는 펴지 않는다 — 발사문에 그대로 나가는 글자다. 끝의 `/` 는 뗀다(발사문이 `{CLI_BIN}/issue-new` 로 잇는다).
    for raw in ("~/x/bin/", "~/x/bin//", "~/x/bin"):
        site = _write(tmp_path / "site.toml", f'[paths]\ncli_bin = "{raw}"\n')
        p = _run(_PATHS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=site)
        assert p.returncode == 0, p.stderr[-3000:]
        _wd, cli_bin, cli_root, _d = json.loads(p.stdout.strip().splitlines()[-1])
        assert cli_bin == "~/x/bin" and cli_root == "~/x", raw


def test_paths_default_without_site(tmp_path):
    for site_text in (None, '[paths]\ncli_bin = ""\ndeploy_dir = ""\n'):
        site = tmp_path / "site.toml"
        if site_text is None:
            site = tmp_path / "none.toml"
        else:
            _write(site, site_text)
        p = _run(_PATHS_CODE, HOME=str(tmp_path), WATCHDOG_SITE=str(site))
        assert p.returncode == 0, p.stderr[-3000:]
        wd, cli_bin, cli_root, deploy = json.loads(p.stdout.strip().splitlines()[-1])
        assert wd == WD
        assert cli_bin == WD + "/bin"
        assert cli_root == WD
        assert deploy == ""


@pytest.mark.parametrize("site_text", [
    '[paths]\ncli_bin = 3\n',
    '[paths]\ndeploy_dir = ["a"]\n',
    # cli_bin 은 발사문에 따옴표 없이 박힌다 — 빈칸이 있으면 셸이 쪼개고, 상대 경로면 세션 cwd 따라 다른 곳이다.
    '[paths]\ncli_bin = "~/my tools/bin"\n',
    '[paths]\ncli_bin = "/opt/wd/bin\\t"\n',
    '[paths]\ncli_bin = "bin"\n',
    '[paths]\ncli_bin = "./tools/watchdog/bin"\n',
    '[paths]\ncli_bin = "~nosuchuser-1052/bin"\n',
], ids=["cli-bin-int", "deploy-dir-list", "cli-bin-space", "cli-bin-tab", "cli-bin-relative",
        "cli-bin-dot", "cli-bin-unknown-user"])
def test_paths_refuse_non_string(tmp_path, site_text):
    site = _write(tmp_path / "site.toml", site_text)
    p = _run("import config", HOME=str(tmp_path), WATCHDOG_SITE=site)
    assert p.returncode != 0, p.stdout
    assert site in p.stderr, p.stderr[-2000:]
    assert "SiteError" in p.stderr, p.stderr[-2000:]
