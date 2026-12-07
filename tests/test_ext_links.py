"""드로어 바로가기(이슈 #1051, 결정 1049.11) — site.toml `[[links]]` 와 플러그인 `reg.link`.

바로가기는 두 곳에서 온다. 사이트 설정의 `[[links]]`(사용자 code-server 링크)가 먼저 서고, 켠
플러그인이 `reg.link` 로 낸 것이 등록 순서대로 뒤에 선다(edgesquare 의 팀 포털 PORTAL — 이슈 #20008
전에는 빌드 실행 서비스와 사이트 대장 둘이었다). 아무것도 없으면 드로어에 「바로가기」 머리도 없다.

`config.SITE_LINKS` 와 `ui.EXT_LINKS` 는 import 때 정해지므로 site 쪽 테스트는 자식 프로세스에서 잰다.
테스트 값의 IP 는 문서용 대역 192.0.2.0/24, 홈은 `tmp_path` 다.
"""
import copy
import json
import os
import subprocess
import sys

import pytest

import plugin_registry
import ui

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRUB_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_")

_DRAWER_CODE = (
    "import json, console, ui\n"
    "print(json.dumps({'links': [list(r) for r in ui.EXT_LINKS],"
    " 'keys': ui.EXT_HOTKEY_DEFAULTS, 'drawer': ui.drawer('/')}))\n")


def _run(code, tmp_path, site_text=None, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}
    site = tmp_path / "site.toml"
    if site_text is not None:
        site.write_text(site_text, encoding="utf-8")
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), **extra)
    return subprocess.run([sys.executable, "-c", code], cwd=WD, env=env,
                          capture_output=True, text=True, timeout=120)


def _drawer(tmp_path, site_text=None, **extra):
    p = _run(_DRAWER_CODE, tmp_path, site_text, **extra)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_CODE_LINK = '[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n'


def test_ext_links_empty_without_site(tmp_path):
    got = _drawer(tmp_path, WATCHDOG_PLUGINS="")
    assert got["links"] == [] and got["keys"] == {}
    assert "바로가기" not in got["drawer"]
    assert 'target="_blank"' not in got["drawer"]


_LINK_PLUGIN = (
    "def register(reg):\n"
    "    reg.link('aa', '에이 서비스', 'https://example.com/a/', hotkey='j')\n"
    "    reg.link('bb', '비 대장', 'https://example.com/b', hotkey='x')\n")


def test_site_links_then_plugin_links_keep_order(tmp_path):
    """사이트 줄이 먼저, 플러그인 `reg.link` 가 등록 순서대로 뒤다. 플러그인은 바깥 경로의 가짜(4단계 판 A —
    실제 프로젝트 플러그인의 두 바로가기는 그 플러그인 테스트가 잰다)."""
    d = tmp_path / "ext" / "zz_links"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(_LINK_PLUGIN, encoding="utf-8")
    got = _drawer(tmp_path, _CODE_LINK, WATCHDOG_PLUGIN_PATH=str(tmp_path / "ext"),
                  WATCHDOG_PLUGINS="zz_links")
    assert [r[0] for r in got["links"]] == ["code", "aa", "bb"]
    assert got["keys"] == {"ext:code": "k", "ext:aa": "j", "ext:bb": "x"}
    html = got["drawer"]
    assert "바로가기" in html
    assert html.index('href="/o"') < html.index(">에이 서비스<") < html.index(">비 대장<")


def test_site_links_refuse_bad_url(tmp_path):
    bad = '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)"\n'
    p = _run("import config", tmp_path, bad)
    assert p.returncode != 0
    assert str(tmp_path / "site.toml") in p.stderr
    for row in ('[[links]]\nid = "Bad Id"\nlabel = "x"\nurl = "/x"\n',
                '[[links]]\nid = "x"\nlabel = ""\nurl = "/x"\n',
                '[[links]]\nid = "x"\nlabel = "x"\nurl = "/x"\nhotkey = "kk"\n',
                'links = "/x"\n'):
        p = _run("import config", tmp_path, row)
        assert p.returncode != 0, row


def test_site_link_taking_a_screen_letter_refuses_start(tmp_path):
    clash = '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "/x"\nhotkey = "i"\n'   # i = /issues
    p = _run("import ui", tmp_path, clash)
    assert p.returncode != 0
    assert "단축키" in p.stderr


@pytest.fixture
def ext_state(monkeypatch):
    """바로가기 표를 테스트마다 사본으로 — 넣기 테스트가 뒤 테스트를 더럽히지 않게."""
    monkeypatch.setattr(ui, "EXT_LINKS", list(ui.EXT_LINKS))
    monkeypatch.setattr(ui, "EXT_HOTKEY_DEFAULTS", dict(ui.EXT_HOTKEY_DEFAULTS))
    monkeypatch.setattr(ui, "_HK", copy.deepcopy(ui._HK))
    monkeypatch.setattr(ui, "SUBNAV", copy.deepcopy(ui.SUBNAV))
    monkeypatch.setattr(ui, "HOTKEY_DEFAULTS", dict(ui.HOTKEY_DEFAULTS))


def _link(lid="t1051", label="티", url="/t1051", hotkey="9"):
    return plugin_registry.LinkItem(lid, label, url, hotkey)


def test_link_hotkey_clash_refused(ext_state):
    ui.add_ext_links([_link()])
    assert ui.EXT_LINKS[-1] == ("t1051", "티", "/t1051")
    assert ui.EXT_HOTKEY_DEFAULTS["ext:t1051"] == "9"
    assert ui.hotkeys()["ext:t1051"] == "9"
    ui.add_ext_links([_link()])                     # 같은 것을 다시 넣으면 건너뛴다(콘솔 두 번 import)
    assert [r[0] for r in ui.EXT_LINKS].count("t1051") == 1
    for bad in ({"lid": "t2", "hotkey": "9"},        # 이미 든 바로가기 글자
                {"lid": "t2", "hotkey": "i"},        # 화면 글자(/issues)
                {"lid": "t1051", "hotkey": ""},      # id 겹침
                {"lid": "t2", "hotkey": "G"},        # 허용 밖 글자
                {"lid": "t2", "url": "ftp://192.0.2.1/"}):
        with pytest.raises(ValueError):
            ui.check_ext_links([_link(**bad)])
    # 한 묶음 안의 겹침도 잰다
    with pytest.raises(ValueError, match="단축키"):
        ui.check_ext_links([_link(lid="t3", hotkey="8"), _link(lid="t4", hotkey="8")])
    # 바로가기가 쥔 글자는 플러그인 메뉴가 못 쓴다
    item = plugin_registry.MenuItem("/issues", "/x1051", "엑스", "label", "/live", "9")
    with pytest.raises(ValueError, match="단축키"):
        ui.check_menu_items([item])


@pytest.fixture
def plugin_import_state(monkeypatch):
    """가짜 플러그인 `lk` 가 sys.path·sys.modules·등록부에 남긴 것을 걷는다."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield
    sys.modules.pop("wdplugin_lk", None)
    plugin_registry._FAILED.discard("lk")
    plugin_registry._APPLIED.difference_update({x for x in plugin_registry._APPLIED if x[0] == "lk"})


def test_reg_link_goes_through_host(tmp_path, plugin_import_state):
    """`reg.link` 는 메뉴와 같은 자리에서 host 의 검사와 적용을 거친다. 검사에 걸리면 그 플러그인을 끈다."""
    root = tmp_path / "plugins" / "lk"
    root.mkdir(parents=True)
    (root / "plugin.py").write_text(
        "def register(reg):\n"
        "    reg.link('a1', '에이', 'https://192.0.2.1/', hotkey='9')\n"
        "    reg.link('a2', '비', '/b')\n", encoding="utf-8")
    seen = {"check": [], "add": []}

    def check(items):
        seen["check"].append(list(items))

    def add(items):
        seen["add"].append(list(items))

    host = plugin_registry.Host(route=lambda p, n: None, tables={},
                                check_menu=lambda items: None, add_menu=lambda items: None,
                                check_links=check, add_links=add)
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "plugins"),
                                   env={"WATCHDOG_PLUGIN_PATH": ""}, configured=None)
    assert [r.state for r in res] == ["loaded"]
    want = [plugin_registry.LinkItem("a1", "에이", "https://192.0.2.1/", "9"),
            plugin_registry.LinkItem("a2", "비", "/b", "")]
    assert seen == {"check": [want], "add": [want]}

    def refuse(items):
        raise ValueError("단축키 겹침")
    host = plugin_registry.Host(route=lambda p, n: None, tables={},
                                check_menu=lambda items: None, add_menu=lambda items: None,
                                check_links=refuse, add_links=add)
    res = plugin_registry.load_all(host, plugins_dir=str(tmp_path / "plugins"),
                                   env={"WATCHDOG_PLUGIN_PATH": ""}, configured=None)
    assert [r.state for r in res] == ["failed"] and "단축키" in res[0].reason


def test_team_url_adds_admin_link_after_site_links(tmp_path):
    """`[team] url` 이 있으면 「팀 서버 관리」가 사이트 바로가기 뒤에 글자 없이 선다(이슈 #20046)."""
    got = _drawer(tmp_path, '[[links]]\nid = "docs"\nlabel = "문서"\nurl = "https://192.0.2.1/"\n\n'
                            '[team]\nurl = "https://192.0.2.2/watchdog/"\n')
    assert got["links"][:2] == [["docs", "문서", "https://192.0.2.1/"],
                                ["team-admin", "팀 서버 관리", "https://192.0.2.2/watchdog/?admin=1"]]
    assert "ext:team-admin" not in got["keys"]
    assert 'href="https://192.0.2.2/watchdog/?admin=1" target="_blank"' in got["drawer"]


@pytest.mark.parametrize("url", ["", "team.example.com"])
def test_no_admin_link_without_usable_team_url(tmp_path, url):
    got = _drawer(tmp_path, f'[team]\nurl = "{url}"\n')
    assert "team-admin" not in [r[0] for r in got["links"]]


def test_admin_path_is_the_same_on_console_and_server():
    from server import portal
    assert ui.TEAM_ADMIN_PATH == portal.ADMIN_HOME
