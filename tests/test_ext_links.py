"""드로어 바로가기(이슈 #1051, 결정 1049.11) — site.toml `[[links]]` 와 플러그인 `reg.link`.

바로가기는 세 곳에서 온다. 사람이 설정 화면에서 더한 「내 링크」가 맨 앞이고(이슈 #20434, `tests/test_my_links.py` 가 잰다),
사이트 설정의 `[[links]]`(사용자 code-server 링크)가 다음, 켠 플러그인이 `reg.link` 로 낸 것이 등록 순서대로 뒤에 선다(edgesquare 의 팀 포털 PORTAL — 이슈 #20008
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


_BAD_CODE = ("import json, console, ui\n"
             "print(json.dumps({'links': [r[0] for r in ui.EXT_LINKS], 'bad': [list(r) for r in ui.SITE_LINK_BAD],"
             " 'drawer': ui.drawer('/')}))\n")
_OK = '[[links]]\nid = "ok"\nlabel = "멀쩡"\nurl = "https://192.0.2.1/"\n'


@pytest.mark.parametrize("row, word", [
    ('id = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)"', "http://"),
    ('id = "x"\nlabel = "엑스"\nurl = "127.0.0.1:9999"', "http://"),
    ('id = "x"\nlabel = "엑스"\nurl = "/a\\u0001b"', "쓸 수 없는 글자"),
    ('id = "x"\nlabel = "엑스"\nurl = "http://[bad/"', "주소"),
    ('id = "Bad Id"\nlabel = "x"\nurl = "/x"', "id"),
    ('id = "x"\nlabel = ""\nurl = "/x"', "라벨"),
    ('id = "x"\nlabel = "x"\nurl = "/x"\nhotkey = "kk"', "hotkey"),
    ('id = "x"\nlabel = "x"\nurl = "/x"\nhotkey = "i"', "단축키"),      # i = /issues — ui 가 잰다
    ('id = "ok"\nlabel = "겹침"\nurl = "/x"', "id 가 이미 있다"),          # ui 가 잰다
])
def test_bad_site_link_drops_only_that_line(tmp_path, row, word):
    """틀린 줄만 빠지고 콘솔은 뜬다(이슈 #20434 판 1) — 멀쩡한 줄은 드로어에 남는다."""
    p = _run(_BAD_CODE, tmp_path, _OK + "[[links]]\n" + row + "\n", WATCHDOG_PLUGINS="")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["links"] == ["ok"] and ">멀쩡<" in got["drawer"]
    [(no, _name, _url, why)] = got["bad"]
    assert no == 2 and word in why


def test_bad_row_between_two_good_rows_keeps_both_in_order(tmp_path):
    rows = (_OK + '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)"\n'
            '[[links]]\nid = "ok2"\nlabel = "둘째"\nurl = "https://192.0.2.2/"\n')
    p = _run(_BAD_CODE, tmp_path, rows, WATCHDOG_PLUGINS="")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["links"] == ["ok", "ok2"] and got["drawer"].index(">멀쩡<") < got["drawer"].index(">둘째<")
    assert [b[0] for b in got["bad"]] == [2]


def test_site_rows_with_the_same_hotkey_drop_the_second(tmp_path):
    rows = (_OK.replace('url = "https://192.0.2.1/"\n', 'url = "https://192.0.2.1/"\nhotkey = "j"\n')
            + '[[links]]\nid = "dup"\nlabel = "겹침 단축키"\nurl = "https://192.0.2.2/"\nhotkey = "j"\n')
    p = _run(_BAD_CODE, tmp_path, rows, WATCHDOG_PLUGINS="")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["links"] == ["ok"]
    [(no, _name, _url, why)] = got["bad"]
    assert no == 2 and "단축키" in why


def test_bad_site_link_reports_name_and_written_url(tmp_path):
    row = '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)"\n'
    p = _run(_BAD_CODE, tmp_path, row, WATCHDOG_PLUGINS="")
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["bad"][0][:3] == [1, "엑스", "javascript:alert(1)"]


def test_links_that_is_not_a_table_list_is_dropped_whole(tmp_path):      # links = "/x"
    p = _run(_BAD_CODE, tmp_path, 'links = "/x"\n', WATCHDOG_PLUGINS="")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["links"] == []
    [(no, _name, _url, why)] = got["bad"]
    assert no == 0 and "[[links]]" in why


def test_broken_toml_still_refuses_start(tmp_path):                      # '[[links]\n' → returncode != 0
    p = _run("import config", tmp_path, "[[links]\n")
    assert p.returncode != 0
    assert str(tmp_path / "site.toml") in p.stderr


def test_cli_import_survives_bad_link(tmp_path):                         # config 는 모든 CLI 가 싣는다 — 말 없이 든다
    row = '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "/a\\u0001b"\n'
    p = _run("import config; print(len(config.SITE_LINKS), len(config.SITE_LINK_BAD))", tmp_path, row)
    assert p.returncode == 0 and p.stderr == ""
    assert p.stdout.strip() == "0 1"


def test_bad_team_admin_link_is_dropped_with_no_zero(tmp_path):
    """팀 서버 관리 줄이 걸려도 뜬다 — 번호 0. 바깥 글자 하나로 모든 화면이 500 이 되지 않게(주소 검사는 공유)."""
    p = _run(_BAD_CODE, tmp_path, '[team]\nurl = "https://192.0.2.2/a\\u0001b/"\n', WATCHDOG_PLUGINS="")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "team-admin" not in got["links"]
    [(no, name, _url, why)] = got["bad"]
    assert no == 0 and name == "팀 서버 관리" and "쓸 수 없는 글자" in why


def test_link_problem_is_shared_with_plugin_rows(ext_state):
    """`reg.link` 줄도 같은 주소 검사를 받는다 — 제어 문자는 `ui.addr` 를 터뜨린다."""
    with pytest.raises(ValueError, match="쓸 수 없는 글자"):
        ui.check_ext_links([_link("t2", url="/a\x01b", hotkey="")])
    with pytest.raises(ValueError, match="주소"):
        ui.check_ext_links([_link("t2", url="http://[bad/", hotkey="")])


def test_report_site_links_emits_once_with_a_line_per_row(monkeypatch):
    import console
    import notify
    calls = []
    monkeypatch.setattr(ui, "SITE_LINK_BAD", [(2, "엑스", "javascript:x", "URL 이 틀렸다"), (3, "", "", "id 가 이미 있다")])
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: calls.append((kind, title, kw)))
    console._report_site_links()
    [(kind, title, kw)] = calls
    assert kind == "other" and "2줄" in title
    assert kw["body"].splitlines() == ["2번째 줄 엑스 — URL 이 틀렸다", "3번째 줄  — id 가 이미 있다"]
    assert kw["url"] == "/settings#sec-skipped" and kw["lane"] == "alert" and kw["prio"] == 4
    assert kw["dedup"].startswith("site-links:")


@pytest.mark.parametrize("url", [
    "javascript:alert(1)?token=abc",
    "/a\x01b?token=abc",
    "http://[bad/?token=abc",
])
def test_refusal_reason_and_notification_carry_no_address(monkeypatch, url):
    """까닭은 알림으로 Discord·폰에 나간다 — 주소의 `?token=` 이 따라가면 안 된다(이슈 #20434)."""
    import config
    import console
    import notify
    why = config.link_problem("x", "엑스", url, "")
    assert why and "abc" not in why and "token" not in why
    calls = []
    monkeypatch.setattr(ui, "SITE_LINK_BAD", [(2, "엑스", url, why)])
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: calls.append(kw))
    console._report_site_links()
    assert "abc" not in calls[0]["body"] and "엑스" in calls[0]["body"]


def test_report_site_links_number_zero_is_not_a_line_of_the_file(monkeypatch):
    """번호 0 은 파일 속 줄이 아니다(팀 서버 관리 줄·`links` 가 표 목록이 아님) — 「0번째 줄」을 적지 않는다."""
    import console
    import notify
    calls = []
    monkeypatch.setattr(ui, "SITE_LINK_BAD", [(0, "팀 서버 관리", "", "주소 꼴이 아니다"), (0, "", "", "links 는 표 목록이어야 한다")])
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: calls.append((title, kw)))
    console._report_site_links()
    [(title, kw)] = calls
    assert "2줄" in title and "0번째" not in kw["body"]
    assert kw["body"].splitlines() == ["팀 서버 관리 — 주소 꼴이 아니다", "links 는 표 목록이어야 한다"]


def test_report_site_links_is_silent_when_clean_and_survives_emit_error(monkeypatch, capsys):
    import console
    import notify
    calls = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(ui, "SITE_LINK_BAD", [])
    console._report_site_links()
    assert calls == []
    monkeypatch.setattr(ui, "SITE_LINK_BAD", [(1, "a", "/a", "틀렸다")])

    def boom(*a, **k):
        raise RuntimeError("알림 죽음")
    monkeypatch.setattr(notify, "emit", boom)
    console._report_site_links()                   # 던지지 않는다
    assert "알림 죽음" in capsys.readouterr().err


@pytest.fixture
def ext_state(monkeypatch):
    """바로가기 표를 테스트마다 사본으로 — 넣기 테스트가 뒤 테스트를 더럽히지 않게."""
    monkeypatch.setattr(ui, "EXT_LINKS", list(ui.EXT_LINKS))
    monkeypatch.setattr(ui, "EXT_HOTKEY_DEFAULTS", dict(ui.EXT_HOTKEY_DEFAULTS))
    monkeypatch.setattr(ui, "_HK", copy.deepcopy(ui._HK))
    monkeypatch.setattr(ui, "SUBNAV", copy.deepcopy(ui.SUBNAV))
    monkeypatch.setattr(ui, "HOTKEY_DEFAULTS", dict(ui.HOTKEY_DEFAULTS))


def _link(lid="t1051", label="티", url="/t1051", hotkey="7"):
    return plugin_registry.LinkItem(lid, label, url, hotkey)


def test_link_hotkey_clash_refused(ext_state):
    ui.add_ext_links([_link()])
    assert ui.EXT_LINKS[-1] == ("t1051", "티", "/t1051")
    assert ui.EXT_HOTKEY_DEFAULTS["ext:t1051"] == "7"
    assert ui.hotkeys()["ext:t1051"] == "7"
    ui.add_ext_links([_link()])                     # 같은 것을 다시 넣으면 건너뛴다(콘솔 두 번 import)
    assert [r[0] for r in ui.EXT_LINKS].count("t1051") == 1
    for bad in ({"lid": "t2", "hotkey": "7"},        # 이미 든 바로가기 글자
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
    item = plugin_registry.MenuItem("/issues", "/x1051", "엑스", "label", "/live", "7")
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
