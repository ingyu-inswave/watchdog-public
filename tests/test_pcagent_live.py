"""PC 쪽 라이브 하네스 준비 감지(`pcagent.live_tools`, 이슈 #20228 판 4)와 `needs` 판 낱말."""
import json
import pcagent


def _pw(root, version="1.59.1", rev="1217"):
    nm = root / "node" / "node_modules"
    (nm / "playwright").mkdir(parents=True)
    (nm / "playwright" / "package.json").write_text(json.dumps({"name": "playwright", "version": version}))
    (nm / "playwright-core").mkdir()
    (nm / "playwright-core" / "browsers.json").write_text(json.dumps({"browsers": [
        {"name": "chromium", "revision": rev}, {"name": "chromium-headless-shell", "revision": rev}]}))
    return nm / "playwright"


def _node(argv, timeout=60, input=None):
    return (0, "v22.22.1\n", "") if argv[-1] == "--version" else (1, "", "")


def test_live_tools_finds_node_playwright_and_the_shell(tmp_path):
    mod = _pw(tmp_path)
    cache = tmp_path / "ms"
    (cache / "chromium_headless_shell-1217").mkdir(parents=True)
    got = pcagent.live_tools(env={"PLAYWRIGHT_BROWSERS_PATH": str(cache)}, home=str(tmp_path), root=str(tmp_path),
                             which=lambda w: "/usr/bin/" + w if w in ("node", "openssl") else None, runner=_node)
    assert got["node"] == {"path": "/usr/bin/node", "version": "22.22.1"}
    pw = got["playwright"]
    assert (pw["path"], pw["version"], pw["shell_rev"], pw["shell"], pw["full"]) == (str(mod), "1.59.1", "1217", True, False)
    assert got["openssl"] == "/usr/bin/openssl" and got["chrome"] == ""


def test_env_module_wins_and_missing_reads_as_none(tmp_path):
    other = _pw(tmp_path / "o", version="1.60.0")
    got = pcagent.live_tools(env={"PLAYWRIGHT_MODULE": str(other)}, home=str(tmp_path), root=str(tmp_path / "none"),
                             which=lambda w: None, runner=_node)
    assert got["playwright"]["version"] == "1.60.0" and got["node"] is None
    got = pcagent.live_tools(env={}, home=str(tmp_path), root=str(tmp_path / "none"), which=lambda w: None,
                             runner=lambda *a, **k: (127, "", ""))
    assert got == {"node": None, "playwright": None, "openssl": "", "chrome": ""}


def test_needs_versions_and_browser_never_use_which():
    tools = {"node": {"path": "/usr/bin/node", "version": "22.22.1"},
             "playwright": {"path": "/opt/pw", "version": "1.59.1", "shell_rev": "1217", "shell": True,
                            "full_rev": "1217", "full": False}}
    got = pcagent.needs_missing(["node>=22.0", "node>=23.0", "playwright>=1.59", "playwright>=1.60",
                                 "playwright-chromium"], tools=tools, which=lambda w: None)
    assert got == ["node>=23.0", "playwright>=1.60"]
    none = {"node": None, "playwright": None, "openssl": "", "chrome": ""}
    assert pcagent.needs_missing(["playwright-chromium", "playwright>=1.0", "node>=1.0"], tools=none,
                                 which=lambda w: "/usr/bin/x") == ["playwright-chromium", "playwright>=1.0", "node>=1.0"]


def test_probe_carries_the_live_tools(monkeypatch):
    monkeypatch.setattr(pcagent, "live_tools", lambda **kw: {"node": None, "playwright": None, "openssl": "", "chrome": ""})
    assert pcagent.probe(env={}, bus="/nonexistent")["live"]["node"] is None
