"""PC 마다 다른 사이트 값 `site.local.toml`(이슈 #20676 판 8) — `site.toml` 위에 덮어 읽기, 깨졌을 때, 사이트 설정을 제 손으로 읽는 자리들."""
import os
import subprocess
import sys

import pytest

import config
import instances
import sitecfg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = """[console]
bind = "192.0.2.1"
port = 8097
url = "https://192.0.2.1:8097"
[plugins]
enabled = ["a"]
[plugins.webpush]
subject = "x"
[paths]
deploy_dir = "/srv/one"
cli_bin = "/srv/one/bin"
"""


@pytest.fixture
def site(tmp_path, monkeypatch):
    p = tmp_path / "site.toml"
    p.write_text(BASE, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    return p


def over(site, text):
    p = site.with_name("site.local.toml")
    p.write_text(text, encoding="utf-8")
    sitecfg.reset_for_tests()
    return p


def ask(code, site, **env):
    """새 프로세스에서 `config` 를 싣고 묻는다 — 상수는 실을 때 한 번 정해진다."""
    e = {k: v for k, v in os.environ.items() if k not in ("OPS_SVC_HOST", "OPS_SVC_PORT", "WATCHDOG_OPS", "WATCHDOG_LINK")}
    e.update(WATCHDOG_SITE=str(site), WATCHDOG_HOME=str(site.parent), WATCHDOG_PLUGIN_PATH="", **env)
    return subprocess.run([sys.executable, "-c", "import config\n" + code], cwd=ROOT, env=e, capture_output=True, text=True, timeout=60)


def test_without_the_overlay_nothing_changes(site):
    assert sitecfg.load(str(site)) == sitecfg.load_one(str(site)) and sitecfg.get("console.bind") == "192.0.2.1"
    assert sitecfg.local_path() == str(site.with_name("site.local.toml"))


def test_the_overlay_wins_key_by_key(site):
    over(site, '[console]\nbind = "127.0.0.1"\nredirect = "https://192.0.2.1:8097"\n[plugins.webpush]\ndevice_prefix = "wd-old"\n[pc.resources]\nx = ["a"]\n')
    assert sitecfg.get("console.bind") == "127.0.0.1" and sitecfg.get("console.port") == 8097      # 안 적은 칸은 원본의 것이다
    assert sitecfg.section("webpush") == {"subject": "x", "device_prefix": "wd-old"} and sitecfg.get("plugins.enabled") == ["a"]
    assert sitecfg.get("pc.resources.x") == ["a"]
    assert "redirect" not in sitecfg.load_one(str(site))["console"]


def test_the_overlay_sits_beside_the_file_that_is_read(site, tmp_path):
    """상태 뿌리의 것이 아니라 `WATCHDOG_SITE` 곁의 것이다 — 사본 콘솔이 운영의 덮는 파일을 읽지 않는다."""
    over(site, "[console]\nport = 1\n")
    other = tmp_path / "d" / "none.toml"
    other.parent.mkdir()
    assert sitecfg.local_path(str(other)) == str(tmp_path / "d" / "none.local.toml") and sitecfg.load(str(other)) == {}
    (tmp_path / "d" / "none.local.toml").write_text("[console]\nport = 2\n", encoding="utf-8")
    assert sitecfg.load(str(other)) == {"console": {"port": 2}}


@pytest.mark.parametrize("how", ["깨진 글", "글자 꼴", "끊긴 링크", "폴더"])
def test_a_broken_overlay_refuses_to_start(site, how):
    p = site.with_name("site.local.toml")
    if how == "깨진 글":
        p.write_text("[console\n", encoding="utf-8")
    elif how == "글자 꼴":
        p.write_bytes(b'[console]\nbind = "\xff"\n')
    elif how == "끊긴 링크":
        p.symlink_to("nowhere.toml")
    else:
        p.mkdir()
    with pytest.raises(sitecfg.SiteError, match="site.local.toml"):
        sitecfg.load(str(site))
    got = ask("print(config.CONSOLE_BIND)", site)
    assert got.returncode != 0 and "site.local.toml" in got.stderr and "192.0.2.1" not in got.stdout


def test_readers_that_parse_by_themselves_agree(site):
    over(site, '[console]\nport = 9001\n[paths]\ndeploy_dir = "/srv/two"\n')
    assert instances.site_facts(str(site)) == {"name": "", "deploy_dir": "/srv/two", "port": 9001}
    got = ask("print(config.CONSOLE_PORT, config.DEPLOY_DIR)", site)
    assert got.stdout.split() == ["9001", "/srv/two"], got.stderr
    over(site, "[console\n")
    with pytest.raises(ValueError, match="site.local.toml"):
        instances.site_facts(str(site))


REDIRECT = '[console]\nbind = "127.0.0.1"\nredirect = "%s"\n'


def test_redirect_reads_as_an_origin(site):
    over(site, REDIRECT % "https://192.0.2.1:8097/")
    got = ask("print(config.CONSOLE_BIND, config.CONSOLE_REDIRECT, config.redirect_origin(8100), config.OPS_SVC_BASE)", site)
    assert got.stdout.split() == ["127.0.0.1", "https://192.0.2.1:8097", "https://192.0.2.1:8100", "https://192.0.2.1:8097"], got.stderr
    over(site, REDIRECT % "https://[2001:db8::1]:8097")
    assert ask("print(config.redirect_origin(8100))", site).stdout.strip() == "https://[2001:db8::1]:8100"


@pytest.mark.parametrize("bad", ["http://192.0.2.1:8097", "192.0.2.1:8097", "https://", "https://h/x", "https://u@h", "https://h?q", "https://h:99999", "https://h:x", "https://한글:1",
                                 "https://h\\r\\nX: 1"])
def test_a_wrong_redirect_refuses_to_start(site, bad):
    over(site, REDIRECT % bad)
    got = ask("print(config.CONSOLE_REDIRECT)", site)
    assert got.returncode != 0 and "console.redirect" in got.stderr


def test_a_console_placed_by_env_does_not_redirect_to_production(site):
    """여분 포트의 사본 콘솔이 운영의 사이트 설정을 읽어도, 평문 요청이 운영으로 새지 않는다."""
    over(site, REDIRECT % "https://192.0.2.1:8097")
    for env in ({"OPS_SVC_PORT": "8197"}, {"OPS_SVC_HOST": "127.0.0.1"}):
        got = ask("print(repr(config.CONSOLE_REDIRECT), repr(config.redirect_origin(1)), config.console_dial())", site, **env)
        assert got.stdout.split() == ["''", "''", "None"], got.stderr


def test_no_redirect_means_nothing_new(site):
    got = ask("print(repr(config.CONSOLE_REDIRECT), repr(config.redirect_origin(8100)), config.console_dial(), config.curl_cmd())", site)
    assert got.stdout.split() == ["''", "''", "None", "curl"], got.stderr
    assert config.CONSOLE_REDIRECT == ""


# ── 쓰기 ───────────────────────────────────────────────────────────────────

def test_write_local_keeps_other_cells_and_reads_back(site):
    top = site.with_name("site.local.toml")
    moved = {"console": {"bind": "127.0.0.1", "redirect": "https://192.0.2.1:8097"}, "pc": {"resources": {"net:x y": ["lg"], "display:w": []}},
             "plugins": {"webpush": {"device_prefix": 'wd-"한글"\\'}}}
    assert sitecfg.write_local(moved) and top.stat().st_mode & 0o777 == 0o600 and sitecfg.load_one(str(top)) == moved
    assert not sitecfg.write_local({"console": {"bind": "127.0.0.1"}})                                      # 같으면 안 쓴다
    assert sitecfg.write_local({"console": {"bind": None, "redirect": None}, "me": {"n": 1, "b": True}})
    left = sitecfg.load_one(str(top))
    assert "console" not in left and left["me"] == {"n": 1, "b": True} and left["pc"] == moved["pc"]
    assert sitecfg.write_local(dict.fromkeys(left)) and not top.exists() and not sitecfg.write_local({"console": {"bind": None}})
    assert sorted(p.name for p in site.parent.iterdir() if "site" in p.name) == ["site.toml"] and site.read_text(encoding="utf-8") == BASE


def test_write_local_refuses_what_it_cannot_read_back(site):
    top = over(site, "[console\n")
    with pytest.raises(sitecfg.SiteError):
        sitecfg.write_local({"console": {"bind": "127.0.0.1"}})
    assert top.read_text() == "[console\n"
    top.unlink()
    with pytest.raises(sitecfg.SiteError, match="float"):
        sitecfg.write_local({"x": {"y": 1.5}})
    top.symlink_to("nowhere")
    with pytest.raises(sitecfg.SiteError, match="일반 파일이 아니다"):
        sitecfg.write_local({"x": {"y": 1}})


def test_nothing_of_this_pc_goes_to_a_worker(site):
    """`site.local.toml` 의 `bind`·`redirect`·`pc.resources`·`device_prefix` 는 안 가고 직접 주소는 그대로 간다."""
    show = "import pccode; print(pccode.site_text(pccode.facts()))"
    before = ask(show, site)
    assert 'bind = "192.0.2.1"' in before.stdout and 'url = "https://192.0.2.1:8097"' in before.stdout, before.stderr
    sitecfg.write_local({"console": {"bind": "127.0.0.1", "redirect": "https://192.0.2.1:8097"}, "pc": {"resources": {"r": ["x"]}},
                         "plugins": {"webpush": {"device_prefix": "wd-old"}}})
    after = ask(show, site)
    assert after.stdout == before.stdout.replace('bind = "192.0.2.1"\n', ""), after.stderr
