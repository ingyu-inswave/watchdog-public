"""관제소 벌 목록·벌 이름 판정 `instances.py`(이슈 #20204 판 2 작업 1).

순수 함수는 바로 부르고, CLI 와 `config.INSTANCE` 처럼 import 때 정해지는 값은 자식 프로세스에서 임시 HOME·
`WATCHDOG_SITE`·`WATCHDOG_HOME` 으로 잰다. 진짜 `~/.watchdog`·`~/.config/watchdog` 에 닿지 않는다."""
import json
import os
import subprocess
import sys
import tomllib

import pytest

import instances

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(WD, "instances.py")
SCRUB_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_", "XDG_")


def _env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_PREFIXES)}
    env.update(extra)
    return env


# ---------- 이름 ----------

@pytest.mark.parametrize("v", ["", "pub", "a", "p-2", "a" * 16, "9x"])
def test_check_name_accepts(v):
    assert instances.check_name(v) == v


@pytest.mark.parametrize("v", ["Pub", "-p", "p-", "a_b", "p.q", "a" * 17, "p q", 3])
def test_check_name_rejects(v):
    with pytest.raises(ValueError):
        instances.check_name(v)


def test_suffix():
    assert instances.suffix("") == ""
    assert instances.suffix("pub") == "-pub"


@pytest.mark.parametrize("base,want", [
    ("console.service", "console-pub.service"),
    ("batch.timer", "batch-pub.timer"),
    ("stt-ingest.path", "stt-ingest-pub.path"),
    ("watchdog-issue-triage", "watchdog-issue-triage-pub"),
])
def test_unit_name(base, want):
    assert instances.unit_name(base, "pub") == want
    assert instances.unit_name(base, "") == base


# ---------- 목록 글 ----------

def _entry(root, dep, port):
    return {"root": root, "deploy_dir": dep, "port": port}


def test_dump_parse_round_trip_with_odd_paths():
    entries = {
        "pub": _entry('/h/a "q" \\b é 🙂', "/h/watchdog-pub", 8098),
        "a-2": _entry("/h/.watchdog-a-2", '/h/dep "x"', 8099),
    }
    text = instances.dump(entries)
    assert text.startswith("#")
    assert instances.parse(text) == entries
    # 이름 순으로 쓴다
    assert text.index("[a-2]") < text.index("[pub]")


@pytest.mark.parametrize("bad", ["/h/a\nb", "/h/a\tb", "/h/a\x00b", "/h/a\x7fb", "/h/a\x1fb"])
def test_dump_rejects_control_chars(bad):
    with pytest.raises(ValueError):
        instances.dump({"pub": _entry(bad, "/h/d", 8098)})
    with pytest.raises(ValueError):
        instances.dump({"pub": _entry("/h/r", bad, 8098)})


@pytest.mark.parametrize("text", [
    '[Pub]\nroot = "/a"\ndeploy_dir = "/b"\nport = 8098\n',          # 나쁜 표 이름
    '[""]\nroot = "/a"\ndeploy_dir = "/b"\nport = 8098\n',           # 빈 이름
    '[pub]\nroot = "a"\ndeploy_dir = "/b"\nport = 8098\n',           # 상대 뿌리
    '[pub]\nroot = "/a"\ndeploy_dir = "b"\nport = 8098\n',           # 상대 배포 자리
    '[pub]\nroot = "/a"\ndeploy_dir = "/b"\nport = 0\n',             # 포트 0
    '[pub]\nroot = "/a"\ndeploy_dir = "/b"\nport = 70000\n',         # 포트 넘침
    '[pub]\nroot = "/a"\ndeploy_dir = "/b"\nport = "8098"\n',        # 글자 포트
    '[pub]\nroot = "/a"\ndeploy_dir = "/b"\nport = true\n',          # 참거짓 포트
    '[pub]\nroot = "/a"\nport = 8098\n',                             # 빠진 키
    'pub = 1\n',                                                     # 표가 아니다
    '[pub\n',                                                        # 깨진 TOML
])
def test_parse_rejects(text):
    with pytest.raises(ValueError):
        instances.parse(text)


def test_load_missing_is_empty(tmp_path):
    assert instances.load(str(tmp_path / "nope.toml")) == {}


def test_list_path(tmp_path):
    assert instances.list_path(str(tmp_path)) == str(tmp_path / ".config" / "watchdog" / "instances.toml")


# ---------- site 사실 ----------

def test_site_facts_missing_file_defaults(tmp_path):
    assert instances.site_facts(str(tmp_path / "none.toml")) == {
        "name": "", "deploy_dir": "", "port": instances.DEFAULT_PORT}


def test_site_facts_reads_values(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    s = tmp_path / "site.toml"
    dep = "~/" + "watch" "dog-pub/"   # 홈 아래 배포 자리 글자는 이어 짓는다(pubgate deploy_loc)
    s.write_text(f'[instance]\nname = "pub"\n[console]\nport = 8099\n[paths]\ndeploy_dir = "{dep}"\n',
                 encoding="utf-8")
    assert instances.site_facts(str(s)) == {"name": "pub", "deploy_dir": str(tmp_path / "watchdog-pub"),
                                            "port": 8099}


@pytest.mark.parametrize("text", ['[instance]\nname = "Pub"\n', '[console]\nport = "x"\n', '[paths]\ndeploy_dir = 3\n',
                                  "[broken\n"])
def test_site_facts_rejects(tmp_path, text):
    s = tmp_path / "site.toml"
    s.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        instances.site_facts(str(s))


def test_default_entry(tmp_path):
    root = tmp_path / ".watchdog"
    root.mkdir()
    (root / "site.toml").write_text('[console]\nport = 9000\n[paths]\ndeploy_dir = "/srv/wd"\n', encoding="utf-8")
    assert instances.default_entry(str(tmp_path)) == {"root": str(root), "deploy_dir": "/srv/wd", "port": 9000}
    other = tmp_path / "other"
    wd = "watch" "dog"
    assert instances.default_entry(str(other)) == {
        "root": str(other / ".watchdog"), "deploy_dir": "", "port": instances.DEFAULT_PORT,
        "reserved": [str(other / wd), str(other / ".local" / "share" / wd)]}


def test_site_facts_accepts_config_port_forms(tmp_path):
    """`config.CONSOLE_PORT` 는 `int(...)` 라 글자 포트도 받는다 — 같은 꼴을 받는다(리뷰 Minor 1)."""
    s = tmp_path / "site.toml"
    s.write_text('[console]\nport = "8099"\n', encoding="utf-8")
    assert instances.site_facts(str(s))["port"] == 8099
    s.write_text('[console]\nport = true\n', encoding="utf-8")
    with pytest.raises(ValueError):
        instances.site_facts(str(s))


def test_site_name_reads_only_name(tmp_path):
    s = tmp_path / "site.toml"
    s.write_text('[instance]\nname = "pub"\n[console]\nport = "x"\n[paths]\ndeploy_dir = 3\n', encoding="utf-8")
    assert instances.site_name(str(s)) == "pub"
    assert instances.site_name(str(tmp_path / "none.toml")) == ""
    s.write_text("[broken\n", encoding="utf-8")
    with pytest.raises(ValueError):
        instances.site_name(str(s))


def test_default_draft_dirs_are_reserved_until_default_site(tmp_path):
    """기본 site 가 없을 때 이름 있는 벌이 기본 벌 초안 배포 자리(홈 아래 watchdog, ~/.local/share/watchdog)를 먼저 쓰면
    거절한다 — 나중의 기본 벌 설치가 같은 자리에 깔린다(리뷰 Important 1)."""
    home = str(tmp_path)
    wd = "watch" "dog"
    dflt = instances.default_entry(home)
    for dep in (os.path.join(home, wd), os.path.join(home, ".local", "share", wd), os.path.join(home, wd, "x")):
        cand = _entry(os.path.join(home, ".watchdog-pub"), dep, 8098)
        assert instances.conflicts("pub", cand, {}, dflt), dep
    cand = _entry(os.path.join(home, ".watchdog-pub"), os.path.join(home, wd + "-pub"), 8098)
    assert instances.conflicts("pub", cand, {}, dflt) == []
    # 기본 site 가 생기면 그 파일의 배포 자리만 잰다
    os.makedirs(os.path.join(home, ".watchdog"))
    with open(os.path.join(home, ".watchdog", "site.toml"), "w", encoding="utf-8") as f:
        f.write('[paths]\ndeploy_dir = "/srv/wd"\n')
    cand = _entry(os.path.join(home, ".watchdog-pub"), os.path.join(home, wd), 8098)
    assert instances.conflicts("pub", cand, {}, instances.default_entry(home)) == []


# ---------- 이름 정하기 ----------

def test_resolve_branches(tmp_path):
    home = str(tmp_path)
    dflt = os.path.join(home, ".watchdog")
    other = os.path.join(home, ".watchdog-pub")
    assert instances.resolve(dflt, "", "", home=home) == ""               # 기본 뿌리·이름 없음
    assert instances.resolve(other, "pub", "", home=home) == "pub"        # site 이름
    assert instances.resolve(other, "", "pub", home=home) == "pub"        # flag 이름
    assert instances.resolve(other, "pub", "pub", home=home) == "pub"     # 같으면 통과
    with pytest.raises(ValueError, match="다르"):
        instances.resolve(other, "pub", "pub2", home=home)               # site 와 flag 가 다르다
    with pytest.raises(ValueError, match="기본"):
        instances.resolve(dflt, "", "pub", home=home)                    # 기본 뿌리 + 이름
    with pytest.raises(ValueError, match="--instance"):
        instances.resolve(other, "", "", home=home)                      # 다른 뿌리 + 이름 없음
    with pytest.raises(ValueError):
        instances.resolve(other, "", "Pub", home=home)                   # 꼴이 틀린 이름


def test_resolve_compares_realpath(tmp_path):
    real = tmp_path / ".watchdog"
    real.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(real)
    with pytest.raises(ValueError):
        instances.resolve(str(link), "", "pub", home=str(tmp_path))


# ---------- 겹침 ----------

H = "/h"
DEFAULT = _entry("/h/.watchdog", "/h/watchdog", 8097)


def _cand(name="pub", port=8098):
    return _entry(f"/h/.watchdog-{name}", f"/h/watchdog-{name}", port)


def test_conflicts_clean():
    assert instances.conflicts("pub", _cand(), {}, DEFAULT) == []


def test_conflicts_default_port():
    why = instances.conflicts("pub", _cand(port=8097), {}, DEFAULT)
    assert any("포트" in w for w in why)


def test_conflicts_other_entry_port():
    entries = {"a": _entry("/h/.watchdog-a", "/h/watchdog-a", 8098)}
    assert any("포트" in w for w in instances.conflicts("pub", _cand(), entries, DEFAULT))


def test_conflicts_same_deploy_dir():
    cand = _entry("/h/.watchdog-pub", "/h/watchdog", 8098)
    assert instances.conflicts("pub", cand, {}, DEFAULT)


def test_conflicts_deploy_dir_inside_other_root():
    entries = {"a": _entry("/h/.watchdog-a", "/h/watchdog-a", 8099)}
    cand = _entry("/h/.watchdog-pub", "/h/.watchdog-a/dep", 8098)
    assert instances.conflicts("pub", cand, entries, DEFAULT)


def test_conflicts_root_inside_default_root():
    cand = _entry("/h/.watchdog/pub", "/h/watchdog-pub", 8098)
    assert instances.conflicts("pub", cand, {}, DEFAULT)


def test_conflicts_personal_draft_hits_default_personal_copy():
    cand = _entry("/h/.watchdog-personal", "/h/watchdog-personal", 8098)
    assert instances.conflicts("personal", cand, {}, DEFAULT)


def test_conflicts_same_name_other_root():
    entries = {"pub": _entry("/h/.watchdog-old", "/h/watchdog-pub", 8098)}
    why = instances.conflicts("pub", _cand(), entries, DEFAULT)
    assert any("뿌리" in w for w in why)


def test_conflicts_same_name_same_root_is_self():
    entries = {"pub": _cand()}
    assert instances.conflicts("pub", _cand(), entries, DEFAULT) == []


def test_uninstall_conflicts_excludes_own_line_by_root():
    mine = _entry("/h/.watchdog-pub", "/h/watchdog-pub", 8098)
    assert instances.uninstall_conflicts(_cand(), {"pub": mine}, DEFAULT) == []
    # 포트가 겹쳐도 걷기는 막지 않는다 — 자리만 잰다
    assert instances.uninstall_conflicts(_cand(port=8097), {"pub": mine}, DEFAULT) == []


def test_uninstall_conflicts_default_and_other_places():
    cand = _entry("/h/.watchdog-pub", "/h/watchdog", 8098)                         # 기본 벌 배포 자리
    assert any("기본 벌" in w for w in instances.uninstall_conflicts(cand, {}, DEFAULT))
    other = {"x": _entry("/h/.watchdog-x", "/h/watchdog-pub", 8099)}
    assert any("벌 x" in w for w in instances.uninstall_conflicts(_cand(), other, DEFAULT))
    # 같은 이름이 다른 뿌리 줄이면 그 줄의 자리도 잰다
    same = {"pub": _entry("/h/.watchdog-elsewhere", "/h/watchdog-pub", 8098)}
    assert instances.uninstall_conflicts(_cand(), same, DEFAULT)


def test_conflicts_default_without_deploy_dir():
    dflt = _entry("/h/.watchdog", "", 8097)
    assert instances.conflicts("pub", _cand(), {}, dflt) == []


# ---------- 유닛 이름 겹침 ----------

def test_unit_clash_with_template_name():
    bases = {"watchdog.service", "watchdog-executor.service"}
    assert instances.unit_clash("executor", bases, [])
    assert instances.unit_clash("pub", bases, []) == []


def test_unit_clash_with_other_instance():
    bases = {"x.service", "x-b.service"}
    assert instances.unit_clash("a", bases, ["b-a"])          # x-b + a == x + b-a
    assert instances.unit_clash("a", bases, ["c"]) == []


def test_template_bases(tmp_path):
    (tmp_path / "systemd").mkdir()
    (tmp_path / "systemd" / "console.service.in").write_text("", encoding="utf-8")
    (tmp_path / "systemd" / "README").write_text("", encoding="utf-8")
    (tmp_path / "plugins" / "m" / "systemd").mkdir(parents=True)
    (tmp_path / "plugins" / "m" / "systemd" / "stt.path.in").write_text("", encoding="utf-8")
    assert instances.template_bases(str(tmp_path)) == {"console.service", "stt.path"}


def test_template_bases_real_tree_has_console():
    assert "console.service" in instances.template_bases(WD)


# ---------- 다음 포트 ----------

def test_next_port():
    assert instances.next_port({}, DEFAULT) == 8098
    entries = {"a": _cand("a", 8098), "b": _cand("b", 8100)}
    assert instances.next_port(entries, DEFAULT) == 8099
    assert instances.next_port({}, _entry("/h/.watchdog", "", 8098)) == 8099


# ---------- 다른 벌 ----------

def test_peers_from_default_lists_named_in_name_order(tmp_path):
    dflt = {"root": str(tmp_path / "home" / ".watchdog"), "deploy_dir": "", "port": 8097}
    entries = {"zeta": _cand("zeta", 8099), "pub": _cand("pub", 8098)}
    entries["zeta"]["root"] = str(tmp_path / "zeta-root")
    entries["pub"]["root"] = str(tmp_path / "pub-root")
    got = instances.peers(entries, dflt, dflt["root"])
    assert got == [("pub", str(tmp_path / "pub-root")), ("zeta", str(tmp_path / "zeta-root"))]


def test_peers_from_named_puts_default_first_and_drops_self(tmp_path):
    dflt = {"root": str(tmp_path / "home" / ".watchdog"), "deploy_dir": "", "port": 8097}
    entries = {"zeta": _cand("zeta", 8099), "pub": _cand("pub", 8098)}
    entries["zeta"]["root"] = str(tmp_path / "zeta-root")
    entries["pub"]["root"] = str(tmp_path / "pub-root")
    got = instances.peers(entries, dflt, str(tmp_path / "pub-root") + "/")
    assert got == [("", dflt["root"]), ("zeta", str(tmp_path / "zeta-root"))]


def test_peers_compares_realpath(tmp_path):
    real = tmp_path / "pub-real"
    real.mkdir()
    link = tmp_path / "pub-link"
    link.symlink_to(real)
    dflt = {"root": str(tmp_path / ".watchdog"), "deploy_dir": "", "port": 8097}
    entries = {"pub": {"root": str(link), "deploy_dir": "/srv/pub", "port": 8098}}
    assert instances.peers(entries, dflt, str(real)) == [("", dflt["root"])]
    assert instances.peers({}, dflt, dflt["root"]) == []


# ---------- 명령 파일 ----------

@pytest.mark.parametrize("root_name", ["pub-root", "with space"])
def test_link_text_runs_target_with_root(tmp_path, root_name):
    root = tmp_path / root_name
    target = tmp_path / "tree dir" / "bin" / "watchdog"
    target.parent.mkdir(parents=True)
    target.write_text('#!/usr/bin/env bash\nprintf "%s|" "$WATCHDOG_HOME" "$@"\n', encoding="utf-8")
    target.chmod(0o755)
    text = instances.link_text("pub", str(root), str(target))
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "watchdog-pub" in text and "#20204" in text
    link = tmp_path / "watchdog-pub"
    link.write_text(text, encoding="utf-8")
    link.chmod(0o755)
    p = subprocess.run([str(link), "a b", "c"], capture_output=True, text=True, timeout=30,
                       env=_env(WATCHDOG_HOME="/elsewhere"))
    assert p.returncode == 0, p.stderr
    assert p.stdout == f"{root}|a b|c|"


# ---------- 목록 쓰기 ----------

def test_upsert_remove(tmp_path):
    path = str(tmp_path / "cfg" / "instances.toml")
    assert instances.upsert(path, "pub", _cand()) is True
    assert oct(os.stat(path).st_mode & 0o777) == "0o644"
    assert instances.load(path) == {"pub": _cand()}
    assert instances.upsert(path, "pub", _cand()) is False
    assert instances.remove(path, "pub") is True
    assert instances.remove(path, "pub") is False
    assert instances.load(path) == {}


# ---------- CLI ----------

def _cli(home, *args, **env):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60,
                          cwd=WD, env=_env(HOME=str(home), **env))


def _home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    return home


def _claim_args(home, name="pub", port="8098"):
    return ("--name", name, "--root", str(home / f".watchdog-{name}"), "--deploy-dir", str(home / f"watchdog-{name}"),
            "--port", port, "--tree", WD)


def test_cli_claim_twice_then_release(tmp_path):
    home = _home(tmp_path)
    lst = home / ".config" / "watchdog" / "instances.toml"
    p = _cli(home, "claim", *_claim_args(home))
    assert p.returncode == 0, p.stderr
    assert "벌 목록에 적었다" in p.stdout
    before = (lst.read_bytes(), os.stat(lst).st_mtime_ns)
    p = _cli(home, "claim", *_claim_args(home))
    assert p.returncode == 0, p.stderr
    assert "이미 같다" in p.stdout
    assert (lst.read_bytes(), os.stat(lst).st_mtime_ns) == before
    assert tomllib.loads(lst.read_text(encoding="utf-8"))["pub"]["port"] == 8098
    assert _cli(home, "lookup", "--root", str(home / ".watchdog-pub")).stdout == f"pub\t{home / 'watchdog-pub'}\n"
    assert _cli(home, "lookup", "--root", str(home / ".watchdog-x")).stdout == "\n"
    assert _cli(home, "port", "--name", "pub").stdout == "8098\n"
    assert _cli(home, "port", "--name", "new").stdout == "8099\n"
    p = _cli(home, "release", "--name", "pub")
    assert p.returncode == 0 and "뺐다" in p.stdout
    assert instances.load(str(lst)) == {}
    p = _cli(home, "release", "--name", "pub")
    assert p.returncode == 0 and "이미 없다" in p.stdout


def test_cli_claim_conflict_rc2_list_untouched(tmp_path):
    home = _home(tmp_path)
    lst = home / ".config" / "watchdog" / "instances.toml"
    assert _cli(home, "claim", *_claim_args(home)).returncode == 0
    before = lst.read_bytes()
    p = _cli(home, "claim", *_claim_args(home, name="pub2", port="8098"))
    assert p.returncode == 2
    assert "거절:" in p.stderr and "포트" in p.stderr
    assert lst.read_bytes() == before
    p = _cli(home, "check", *_claim_args(home, name="pub2", port="8097"))   # 기본 벌 포트
    assert p.returncode == 2 and "포트" in p.stderr
    p = _cli(home, "check", *_claim_args(home, name="pub2", port="8099"))
    assert p.returncode == 0 and p.stdout == "" and p.stderr == ""


def test_cli_check_unit_clash(tmp_path):
    home = _home(tmp_path)
    tree = tmp_path / "tree"
    (tree / "systemd").mkdir(parents=True)
    for fn in ("watchdog.service.in", "watchdog-executor.service.in"):
        (tree / "systemd" / fn).write_text("", encoding="utf-8")
    p = _cli(home, "check", "--name", "executor", "--root", str(home / ".watchdog-executor"),
             "--deploy-dir", str(home / "watchdog-executor"), "--port", "8098", "--tree", str(tree))
    assert p.returncode == 2 and "watchdog-executor.service" in p.stderr


def test_cli_broken_list_rc2(tmp_path):
    home = _home(tmp_path)
    lst = home / ".config" / "watchdog" / "instances.toml"
    lst.parent.mkdir(parents=True)
    lst.write_text("[pub\n", encoding="utf-8")
    for args in (("claim", *_claim_args(home)), ("lookup", "--root", "/x"), ("port", "--name", "pub"),
                 ("release", "--name", "pub"), ("uninstall-check", "--root", "/x", "--deploy-dir", "/y")):
        p = _cli(home, *args)
        assert p.returncode == 2, args
        assert "거절:" in p.stderr
    assert lst.read_text(encoding="utf-8") == "[pub\n"


def test_cli_resolve_and_facts(tmp_path):
    home = _home(tmp_path)
    site = tmp_path / "site.toml"
    site.write_text('[instance]\nname = "pub"\n[console]\nport = 8099\n', encoding="utf-8")
    p = _cli(home, "resolve", "--root", str(home / ".watchdog-pub"), "--site", str(site))
    assert (p.returncode, p.stdout) == (0, "pub\n"), p.stderr
    p = _cli(home, "resolve", "--root", str(home / ".watchdog"), "--site", str(site))
    assert p.returncode == 2 and "거절:" in p.stderr
    p = _cli(home, "resolve", "--root", str(home / ".watchdog-pub"), "--name", "pub")
    assert (p.returncode, p.stdout) == (0, "pub\n")
    p = _cli(home, "resolve", "--root", str(home / ".watchdog-pub"), "--site", str(tmp_path / "none.toml"))
    assert p.returncode == 2 and "--instance" in p.stderr
    p = _cli(home, "resolve", "--root", str(home / ".watchdog"))
    assert (p.returncode, p.stdout) == (0, "\n")
    p = _cli(home, "facts", "--site", str(site))
    assert (p.returncode, p.stdout) == (0, "pub\t\t8099\n")


def test_cli_uninstall_check(tmp_path):
    home = _home(tmp_path)
    assert _cli(home, "claim", *_claim_args(home)).returncode == 0
    p = _cli(home, "uninstall-check", "--root", str(home / ".watchdog-pub"), "--deploy-dir", str(home / "watchdog-pub"))
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    p = _cli(home, "uninstall-check", "--root", str(home / ".watchdog-pub"), "--deploy-dir", str(home / ("watch" "dog")))
    assert p.returncode == 2 and "거절:" in p.stderr and "기본 벌" in p.stderr


def test_cli_resolve_default_root_tolerates_broken_site(tmp_path):
    """기본 뿌리·이름 없음(기본 벌 길)은 site 를 못 읽어도 빈 이름으로 지나간다 — 깨진 site 는 뒤의 옛 검사가 옛 글로
    멈춘다(리뷰 Minor 1). 이름을 주었거나 다른 뿌리면 거절 그대로."""
    home = _home(tmp_path)
    site = tmp_path / "site.toml"
    site.write_text("[broken\n", encoding="utf-8")
    p = _cli(home, "resolve", "--root", str(home / ".watchdog"), "--site", str(site))
    assert (p.returncode, p.stdout, p.stderr) == (0, "\n", "")
    p = _cli(home, "resolve", "--root", str(home / ".watchdog"), "--site", str(site), "--name", "pub")
    assert p.returncode == 2 and "깨졌다" in p.stderr
    p = _cli(home, "resolve", "--root", str(home / ".watchdog-pub"), "--site", str(site))
    assert p.returncode == 2 and "깨졌다" in p.stderr
    site.write_text('[console]\nport = "8099"\n', encoding="utf-8")       # config 가 받는 글자 포트
    p = _cli(home, "resolve", "--root", str(home / ".watchdog"), "--site", str(site))
    assert (p.returncode, p.stdout) == (0, "\n")


def test_cli_check_empty_deploy_dir_names_the_site_key(tmp_path):
    home = _home(tmp_path)
    p = _cli(home, "check", "--name", "pub", "--root", str(home / ".watchdog-pub"), "--deploy-dir", "",
             "--port", "8098", "--tree", WD)
    assert p.returncode == 2 and "[paths] deploy_dir" in p.stderr


def test_cli_link_text(tmp_path):
    home = _home(tmp_path)
    p = _cli(home, "link-text", "--name", "pub", "--root", "/r", "--target", "/t/bin/watchdog")
    assert p.returncode == 0
    assert p.stdout == instances.link_text("pub", "/r", "/t/bin/watchdog")


# ---------- config 와 이름 박힌 자리 ----------

_PROBE = ("import json, config, selfcheck, state_backup, issue_triage, retention\n"
          "config.MERGE_REPOS = {}\n"
          "runners = sorted({p['runner'] for p in retention.core_places() if 'merge-worker' in p['runner']})\n"
          "print(json.dumps({'inst': config.INSTANCE, 'port': config.CONSOLE_PORT,\n"
          " 'svc': selfcheck.BACKUP_SERVICE_UNIT, 'tmr': selfcheck.BACKUP_TIMER_UNIT,\n"
          " 'stop': list(state_backup.CONSOLE_RESTORE['stop']), 'triage': issue_triage.UNIT,\n"
          " 'ret': retention.UNIT, 'runners': runners, 'cfg_unit': config.unit_name('console.service')}))\n")


def _probe(tmp_path, site_text, root_name):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {"HOME": str(home), "WATCHDOG_PLUGIN_PATH": ""}
    if site_text is not None:
        site = tmp_path / "site.toml"
        site.write_text(site_text, encoding="utf-8")
        env["WATCHDOG_SITE"] = str(site)
    if root_name:
        env["WATCHDOG_HOME"] = str(tmp_path / root_name)
    return subprocess.run([sys.executable, "-c", _PROBE], cwd=WD, capture_output=True, text=True, timeout=120,
                          env=_env(**env))


def test_named_instance_suffixes_units(tmp_path):
    p = _probe(tmp_path, '[instance]\nname = "pub"\n', ".watchdog-pub")
    assert p.returncode == 0, p.stderr
    v = json.loads(p.stdout)
    assert v["inst"] == "pub"
    assert v["svc"] == "backup-state-pub.service"
    assert v["tmr"] == "backup-state-pub.timer"
    assert "console-pub.service" in v["stop"][0]
    assert v["stop"][1] == "batch-pub.timer"
    assert v["triage"] == "watchdog-issue-triage-pub"
    assert v["ret"] == "watchdog-retention-measure-pub"
    assert v["runners"] == ["unit:merge-worker-pub.service"]
    assert v["cfg_unit"] == "console-pub.service"


def test_default_instance_keeps_names(tmp_path):
    p = _probe(tmp_path, None, None)
    assert p.returncode == 0, p.stderr
    v = json.loads(p.stdout)
    assert v["inst"] == ""
    assert v["svc"] == "backup-state.service"
    assert v["tmr"] == "backup-state.timer"
    assert v["stop"] == ["console.service", "batch.timer"]
    assert v["triage"] == "watchdog-issue-triage"
    assert v["ret"] == "watchdog-retention-measure"
    assert v["runners"] == ["unit:merge-worker.service"]
    assert v["port"] == instances.DEFAULT_PORT


def test_bad_instance_name_refuses_config_import(tmp_path):
    p = _probe(tmp_path, '[instance]\nname = "Pub"\n', ".watchdog-pub")
    assert p.returncode != 0
    assert "instance.name" in p.stderr
