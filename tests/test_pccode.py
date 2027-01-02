"""pccode — 작업자 PC 에 줄 코드 묶음과 사이트 설정(이슈 #20676 판 4 과제 4)."""
import contextlib
import fcntl
import glob
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tomllib

import pytest

import config
import consolecopy
import deploymark
import errand
import helpers
import merge_worker
import pcagent
import pccode
import pclink
import runtime_paths
import sitecfg
import teamapi
import tracker
import wdhome

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok-" + "7f3a" * 8


@pytest.fixture
def home(tmp_path, monkeypatch):
    d = tmp_path / "wd"
    d.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    monkeypatch.setattr(config, "TOKEN_PATH", str(d / "token"))
    (d / "token").write_text(TOKEN + "\n")
    return d


def _put(top, rel, text="x\n", mode=0o644):
    p = os.path.join(str(top), rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, mode)
    return p


@pytest.fixture
def trees(tmp_path):
    """작은 배포 사본과 원본."""
    dep, src = tmp_path / "dep", tmp_path / "src"
    for rel in ("errand.py", "feeder.py", "config.py", "conftest.py", "CLAUDE.md", "DEPLOYED_FROM", "PUBLISHED_SHA", "web/shell.css",
                "docs/가이드.html", "docs/.status.json", "plugins/google/plugin.py", "plugins/google/tests/test_x.py",
                "claude-plugin/.claude-plugin/plugin.json", "claude-plugin/hooks/__pycache__/a.pyc", ".claude-plugin/marketplace.json",
                "web.new.123/shell.css", "bin/stale"):
        _put(dep, rel, rel + "\n")
    _put(dep, "diff-report/capture", mode=0o755)
    for rel in ("bin/watchdog", "bin/issue-log", "bin/deploy-console", "bin/__pycache__/x.pyc", "diff-report/proof", "diff-report/serve"):
        _put(src, rel, rel + "\n", 0o755)
    shutil.copy(os.path.join(HERE, "bin", "deploy-console"), src / "bin" / "deploy-console")
    return str(dep), str(src)


def _names(path):
    with tarfile.open(path) as tf:
        return {m.name for m in tf.getmembers()}


# ── 묶음과 지문 ─────────────────────────────────────────────────────────────

def test_the_bundle_holds_the_deploy_copy_and_the_commands_of_the_source(home, trees):
    code, path = pccode.bundle(*trees)
    assert _names(path) == {"code/" + n for n in (
        "errand.py", "feeder.py", "config.py", "CLAUDE.md", "web/shell.css", "docs/가이드.html", "plugins/google/plugin.py",
        "claude-plugin/.claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "diff-report/capture", "bin/watchdog", "bin/issue-log",
        "diff-report/proof", "diff-report/serve", "plugin-register.sh")}
    assert errand._mark_of("/x/code-" + code + "/errand.py") == code       # 부탁의 자식이 폴더 이름에서 읽는 꼴이다
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600 and stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode) == 0o700


def test_the_receiver_takes_every_member(home, trees, tmp_path):
    _code, path = pccode.bundle(*trees)
    with tarfile.open(path, "r:gz") as tf:
        pcagent.unpack_members(tf, str(tmp_path / "out"), pccode.TOP)
    assert os.access(tmp_path / "out/code/bin/issue-log", os.X_OK) and not os.access(tmp_path / "out/code/errand.py", os.X_OK)


def test_the_fingerprint_is_of_the_content_only(home, trees, tmp_path):
    dep, src = trees
    code, path = pccode.bundle(dep, src)
    was = os.stat(path)
    twin = shutil.copytree(dep, tmp_path / "other" / "dep")                 # 다른 자리, 다른 때, 다른 umask
    for top, _dirs, files in os.walk(twin):
        for f in files:
            p = os.path.join(top, f)
            os.utime(p, (1, 1))
            os.chmod(p, 0o700 if os.stat(p).st_mode & 0o100 else 0o600)
    _put(twin, "DEPLOYED_FROM", "딴 때\n")
    _put(twin, "__pycache__/errand.pyc")
    assert pccode.bundle(str(twin), src) == (code, path)
    now = os.stat(path)
    assert (now.st_ino, now.st_mtime_ns) == (was.st_ino, was.st_mtime_ns)   # 다시 안 지었다


@pytest.mark.parametrize("change", ["bytes", "mode", "name", "gone"])
def test_any_change_that_matters_moves_the_fingerprint(home, trees, change):
    dep, src = trees
    code, _ = pccode.bundle(dep, src)
    p, css = os.path.join(src, "bin", "issue-log"), os.path.join(dep, "web", "shell.css")
    {"bytes": lambda: _put(src, "bin/issue-log", "y\n", 0o755), "mode": lambda: os.chmod(p, 0o644),
     "name": lambda: os.rename(css, css + "2"), "gone": lambda: os.unlink(css)}[change]()
    assert pccode.bundle(dep, src)[0] != code


def test_old_bundles_go(home, trees):
    dep, src = trees
    seen = []
    for n in range(4):
        _put(dep, "errand.py", f"{n}\n")
        seen.append(pccode.bundle(dep, src)[1])
        os.utime(seen[-1], (1000 + n, 1000 + n))
    assert [os.path.exists(p) for p in seen] == [False, False, True, True]


def test_half_a_deploy_copy_is_not_bundled(home, trees):
    dep, src = trees
    os.unlink(os.path.join(dep, "claude-plugin/.claude-plugin/plugin.json"))
    with pytest.raises(pccode.Failed, match="plugin.json"):
        pccode.bundle(dep, src)
    assert not [f for f in os.listdir(home / "run" / "pc-code") if f.endswith(".tgz")]


def test_a_tree_that_moves_while_it_is_packed_is_not_named_by_the_old_print(home, trees, monkeypatch):
    dep, src = trees
    real, n = pccode._pack, []

    def moving(rows, f):
        n.append(1)
        _put(dep, "errand.py", f"{len(n)}\n")
        return real(rows, f)
    monkeypatch.setattr(pccode, "_pack", moving)
    with pytest.raises(pccode.Failed, match="바뀐다"):
        pccode.bundle(dep, src)
    assert not [f for f in os.listdir(home / "run" / "pc-code") if f != "lock"]


# ── 비밀값 ──────────────────────────────────────────────────────────────────

def _secrets(home, monkeypatch):
    """`consolecopy.secret_files` 가 드는 것 전부를 이 뿌리에 놓는다 → `[Secret]`."""
    for name, at in (("TLS_CERT", "tls/console.crt"), ("TLS_KEY", "tls/console.key"), ("FIREBASE_KEY", "firebase-key.json"),
                     ("APP_PUSH_KEY", "app-push-key.pem"),
                     ("PC_SSH_KEY", "ssh/id_watchdog_pc")):
        monkeypatch.setattr(config, name, _put(home, at, f"비밀 {name}\n", 0o600))
    _put(home, "ssh/id_watchdog_pc.pub", "비밀 pub\n")
    for n in ("webpush-token", "team-token", "service-token", "watchdog-mobile.jks", "mobile-signing.properties", "site.toml"):
        _put(home, n, "# 비밀\n" if n == "site.toml" else f"비밀 {n}\n", 0o600)
    monkeypatch.setattr(teamapi, "DEFAULT_TOKEN_FILE", str(home / "team-token"))      # 실린 때의 뿌리로 정해진다 — 이 PC 의 진짜 토큰이다
    monkeypatch.setenv("WATCHDOG_SITE", str(home / "site.toml"))
    sitecfg.reset_for_tests()
    conn = tracker.connect(str(home / "t.db"))
    try:
        got = [s for s in consolecopy.secret_files(conn) if s.text is None]
    finally:
        conn.close()
    assert len(got) == 13
    return got


def test_no_secret_enters_whatever_its_name_is(home, trees, monkeypatch):
    dep, src = trees
    code, _ = pccode.bundle(dep, src)
    planted = []
    for i, s in enumerate(_secrets(home, monkeypatch)):
        base = os.path.basename(s.path)
        for top, rel in ((dep, f"docs/{base}"), (dep, f"plugins/google/{base}"), (src, f"bin/{base}"), (dep, f"docs/note{i}.md"), (dep, base)):
            shutil.copy(s.path, os.path.join(top, rel))
            planted.append(rel)
        os.symlink(s.path, os.path.join(dep, "docs", f"link{i}.md"))
    rows, left = pccode.files(dep, src)
    names = {r.name for r in rows}
    assert not names & set(planted) and not [n for n in names if "link" in n]
    assert {f"docs/note{i}.md" for i in range(12)} | {"docs/token", "docs/console.key", "docs/site.toml"} <= set(left)
    code2, path = pccode.bundle(dep, src)
    assert code2 == code
    with tarfile.open(path) as tf:
        assert not [m.name for m in tf.getmembers() if "비밀".encode() in tf.extractfile(m).read()]


@pytest.mark.parametrize("name", [".env", "db.env", "tracker.db", "tracker.db-wal", "id_ed25519", "id_watchdog_pc", "server.pem", "x.crt",
                                  "api_token", "credentials.json", "known_hosts", "mobile-signing.properties"])
def test_a_file_named_like_a_secret_is_left(home, trees, name):
    dep, src = trees
    _put(dep, "web/" + name, "아무도 모르는 값\n")
    rows, left = pccode.files(dep, src)
    assert "web/" + name not in {r.name for r in rows}
    assert name.startswith(".") or "web/" + name in left


# ── 이 나무로 진짜 묶음 ─────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def real(tmp_path_factory):
    """이 워크트리의 진짜 묶음을 푼 자리 `(뿌리, 지문, 작업자의 상태 뿌리)`."""
    top = tmp_path_factory.mktemp("w")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("WATCHDOG_HOME", str(top / "c"))
        code, path = pccode.bundle(HERE, HERE)
        rows, left = pccode.files(HERE, HERE)
    with tarfile.open(path, "r:gz") as tf:
        pcagent.unpack_members(tf, str(top / "x"), pccode.TOP)
    os.rename(top / "x" / "code", top / f"code-{code}")
    os.symlink(f"code-{code}", top / "code")
    return top, code, rows, left


def _worker_env(top, mode="w1"):
    """작업자 PC 의 환경 — HOME 도 상태 뿌리도 빈 임시 자리이고 이 나무를 가리키는 변수가 없다."""
    h = top / f"home-{mode}"
    (h / ".watchdog").mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_", "PYTEST_", "GIT_", "PYTHONPATH", "ESQ_"))}
    env.update(HOME=str(h), WATCHDOG_HOME=str(h / ".watchdog"), WATCHDOG_PLUGIN_PATH="", XDG_RUNTIME_DIR=str(h))
    return h, env


def test_nothing_is_left_out_of_this_tree(real):
    _top, _code, rows, left = real
    assert left == []                                       # 비밀 이름과 겹치는 소스가 생기면 작업자에서만 없다
    names = {r.name for r in rows}
    assert {"errand.py", "feeder.py", "pcagent.py", "bin/issue-ask", "bin/issue-secret", "bin/secret-run", "bin/merge-request", "bin/subexec-claude-run", "claude-plugin/hooks/hooks.json",
            "claude-plugin/bin/watchdog", "web/shell.css", "secret-scrub/scrub.py", "diff-report/proof"} <= names
    assert not [n for n in names if "/tests/" in n or "__pycache__" in n or n.startswith(("specs/", "plans/", "server/", "tests/"))]


def test_the_code_finds_every_file_it_reads_by_path(real):
    """`bin/units`·`systemd`·`server` 의 것은 관제소 PC 에서만 돈다."""
    top, code, *_ = real
    gone = runtime_paths.missing(HERE, str(top / f"code-{code}"), skip=("server/systemd", "plugins/dbbench/tests/integ_engines.py", "systemd"))
    assert gone == []


def test_errand_serve_starts_from_the_bundle_and_tells_its_fingerprint(real, short_dir):
    top, code, *_ = real
    _h, env = _worker_env(top)
    env["WATCHDOG_HOME"] = str(short_dir)                   # 창구의 소켓 이름이 107바이트를 안 넘게
    p = subprocess.Popen([sys.executable, str(top / "code" / "errand.py"), "serve", "--pc", "w1"], env=env, cwd="/", stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert json.loads(p.stdout.readline()) == {"errand": "up", "code": code, "far": "", "owner": [True, 0, "", ""]}
        with socket.socket(socket.AF_UNIX) as s:            # `far` 가 비면 소켓을 놓은 것이고, 답은 묶음의 `farside.py` 가 떠야 온다
            s.settimeout(30)
            s.connect(os.path.join(str(short_dir), "run", "far.sock"))
            s.sendall(b'{"v":1,"do":"nope"}\n')
            assert json.loads(s.makefile("rb").readline())["ok"] is False
        p.stdin.close()
        assert p.wait(30) == 0
    finally:
        p.kill()
        p.wait()


def _deploy_like(top, site):
    h, env = _worker_env(top, "cmd")
    (h / ".watchdog" / "site.toml").write_text(site, encoding="utf-8")
    link = h / ".local" / "share" / "watchdog-pc"
    link.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(link / "code"):
        os.symlink(top / "code", link / "code")
    return h, env


def test_the_commands_and_the_prompts_find_the_code_from_the_worker_site(real, home, monkeypatch):
    top, code, *_ = real
    text = pccode.site_text({"url": "https://console.test:8097", "bind": "192.0.2.8", "port": 8097})
    h, env = _deploy_like(top, text)
    root = h / ".local/share/watchdog-pc/code"
    say = ("import config, prompt_pieces, json; print(json.dumps([config.OPS_SVC_BASE, config.CLAUDE_WRAPPER, config.CLAUDE_RUN_SSH, "
           "config.cli_base(), prompt_pieces.paths()]))")
    p = subprocess.run([sys.executable, "-c", say], env=env, cwd=root, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    url, wrapper, ssh, base, paths = json.loads(p.stdout)
    assert url == base == "https://console.test:8097" and ssh == "local"
    assert wrapper == str(root / "bin/subexec-claude-run") and os.access(wrapper, os.X_OK)
    assert paths["wd_bin"] == "~/.local/share/watchdog-pc/code/bin" and paths["wd_dir"] == "~/.local/share/watchdog-pc/code"
    for argv, want in (([str(root / "bin/issue-log"), "--help"], "issue-log"), ([str(root / "bin/issue-ask"), "--help"], "issue-ask"),
                       ([str(root / "bin/merge-request"), "--help"], "merge-request"), ([str(root / "bin/watchdog"), "url"], url),
                       ([str(root / "bin/watchdog"), "tree"], str(top / f"code-{code}")), ([str(root / "bin/watchdog"), "proof", "--help"], "proof")):
        p = subprocess.run(argv, env=env, cwd="/", capture_output=True, text=True, timeout=60)
        assert p.returncode == ("merge-request" in argv[0]) and want in p.stdout + p.stderr, (argv, p.returncode, p.stderr[-500:])


def test_a_command_reaches_for_the_console_with_the_token(real, home):
    """소켓 자리에 듣는 것이 없으면 「다리가 끊겼다」로 진다 — 직접 주소로 가지 않는다."""
    top, *_ = real
    h, env = _deploy_like(top, pccode.site_text({"url": "https://console.test:8097", "bind": "192.0.2.8", "port": 8097}))
    wd = h / ".watchdog"
    (wd / "token").write_text(TOKEN)
    (wd / "owner.json").write_text(json.dumps({"here": False, "gen": 1, "owner": "tower"}))
    (wd / "run").mkdir(exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.symlink("console.gone.sock", wd / "run" / "console.sock")
    p = subprocess.run([str(h / ".local/share/watchdog-pc/code/bin/issue-log"), "1", "글"], env=env, cwd="/", capture_output=True, text=True, timeout=60)
    assert p.returncode != 0 and "다리가 끊겼다" in p.stderr and TOKEN not in p.stderr + p.stdout


def test_the_hooks_find_the_tree_by_the_watchdog_link(real):
    top, code, *_ = real
    h, env = _worker_env(top, "hook")
    (h / ".local/bin").mkdir(parents=True)
    os.symlink(top / "code/bin/watchdog", h / ".local/bin/watchdog")
    env["PATH"] = "/usr/bin:/bin"
    p = subprocess.run([sys.executable, str(top / "code/claude-plugin/lib/wdtree.py")], env=env, capture_output=True, text=True, timeout=30)
    assert p.stdout.strip() == str(top / f"code-{code}")


FAKE_CLAUDE = """#!/bin/sh
echo "$@" >> "$HOME/calls"
case "$*" in
    "plugin marketplace list --json") cat "$HOME/market" 2>/dev/null || echo '[]' ;;
    "plugin list --json") cat "$HOME/plugins" 2>/dev/null || echo '[]' ;;
esac
"""


def test_the_plugin_is_registered_by_the_text_of_the_deploy(real):
    """배포 스크립트의 울타리를 작업자에서 그대로 돌린다. 마켓의 자리는 `code` 링크라 판이 바뀌어도 같다."""
    top, *_ = real
    h, env = _worker_env(top, "reg")
    _put(h, "fake/claude", FAKE_CLAUDE, 0o755)
    env["PATH"] = f"{h}/fake:/usr/bin:/bin"
    where = str(top / "code")

    def run():
        with contextlib.suppress(FileNotFoundError):
            os.unlink(h / "calls")
        p = subprocess.run(["bash", where + "/plugin-register.sh", where], env=env, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return [c for c in (h / "calls").read_text().splitlines() if "list" not in c], p.stdout + p.stderr
    assert run()[0] == [f"plugin marketplace add {where}", "plugin install watchdog@watchdog --scope user"]
    (h / "market").write_text(json.dumps([{"name": "watchdog", "path": where}]))
    (h / "plugins").write_text(json.dumps([{"id": "watchdog@watchdog", "scope": "user", "version": "0.0.1"}]))
    assert run()[0] == ["plugin marketplace update watchdog", "plugin update watchdog@watchdog --scope user"]
    (h / "market").write_text(json.dumps([{"name": "watchdog", "path": "/딴/자리"}]))
    calls, said = run()
    assert calls == [] and "손대지 않았다" in said


def test_a_moved_pc_turns_the_market_to_its_new_place(real):
    """관제소를 옮긴 PC — 마켓이 앞 역할의 자리(작업자의 코드, 관제소의 배포 사본)를 가리킨다. 남의 배포 사본처럼 보이는 자리는 작업자의 등록에서만 우리 것이다."""
    top, *_ = real
    h, env = _worker_env(top, "turn")
    _put(h, "fake/claude", FAKE_CLAUDE, 0o755)
    env["PATH"] = f"{h}/fake:/usr/bin:/bin"
    far, deploy = h / ".local/share/watchdog-pc/code", h / "watchdog"
    far.parent.mkdir(parents=True, exist_ok=True)
    if not far.exists():
        far.symlink_to(top / "code")
    deploy.mkdir()
    for n in ("claude-plugin", ".claude-plugin"):
        (deploy / n).symlink_to(top / "code" / n)
    ver = json.loads((top / "code/claude-plugin/.claude-plugin/plugin.json").read_text())["version"]
    (h / "plugins").write_text(json.dumps([{"id": "watchdog@watchdog", "scope": "user", "version": ver}]))

    def run(where, market):
        (h / "market").write_text(json.dumps([{"name": "watchdog", "path": str(market)}]))
        (h / "calls").write_text("")
        p = subprocess.run(["bash", str(top / "code/plugin-register.sh"), str(where)], env=env, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        return [c for c in (h / "calls").read_text().splitlines() if "list" not in c], p.stdout + p.stderr
    assert run(deploy, far)[0] == [f"plugin marketplace add {deploy}"]            # 새 관제소의 첫 배포
    assert "손대지 않았다" in run(far, deploy)[1]                                   # 배포 사본인지 모른다
    (deploy / "pclink.py").write_text("x")
    (deploy / ".git").mkdir()
    assert "손대지 않았다" in run(far, deploy)[1]                                   # 사람의 저장소다
    (deploy / ".git").rmdir()
    calls, said = run(far, deploy)                                                  # 작업자가 된 옛 관제소
    assert calls == [f"plugin marketplace add {far}"] and "주의" not in said
    (h / "other").mkdir()
    (h / "other/pclink.py").write_text("x")
    calls, said = run(deploy, h / "other")
    assert calls == [] and "손대지 않았다" in said


def test_a_source_without_the_fence_is_not_bundled(home, trees):
    _put(trees[1], "bin/deploy-console", "#!/bin/sh\n", 0o755)
    with pytest.raises(pccode.Failed, match="plugin-register"):
        pccode.bundle(*trees)


# ── 작업자의 site.toml ──────────────────────────────────────────────────────

FULL = '''
[me]
name = "홍\\"길동\\\\"
email = "a@example.com"
[console]
bind = "192.0.2.8"
port = 8097
legacy_urls = ["http://old:1"]
python = "/opt/py"
serve_python = "/opt/py-t"
cookie_secure = true
[auth.github]
client_id = "SECRETISH"
secret_file = "~/x"
[firebase]
key_file = "~/k.json"
[tls]
cert = "/etc/c.crt"
key = "/etc/c.key"
[claude]
run_ssh = "localhost"
wrapper = "~/bin/w"
bin = "@HOME@/tools/claude"
[plugins]
path = ["~/wd-personal"]
[plugins.google]
mail_signature = "SECRETISH"
[plugins.gitbench]
roots = ["@HOME@/work", "/srv/work"]
token = "SECRETISH"
[plugins.apirun]
enabled = true
[plugins.apirun.places.lab]
key_file = "~/SECRETISH"
[notify]
sinks = ["webpush"]
[merge]
default_repo = "edge"
[repos]
neutral_dir = "~/none"
[repos.edge.gate.remote]
config = "SECRETISH"
[code]
repos = ["@HOME@/git/a"]
server_url = "https://code.test"
[[links]]
id = "a"
label = "b"
url = "https://SECRETISH"
[backup]
dir = "/backup"
[team]
url = "https://team.test"
token_file = "~/SECRETISH"
[migrate]
personal_values = ["SECRETISH"]
[paths]
cli_bin = "~/git/watchdog/bin"
deploy_dir = "~/wd"
ctx_cmd = "ctx --json"
personal_src = "~/git/p"
[publish]
customer_names_file = "~/SECRETISH"
[pc]
loopback = true
loopback_errand = true
[pcrun.env]
java_home = "/SECRETISH"
[whatever_is_new]
token = "SECRETISH"
'''


def test_the_worker_site_keeps_what_a_worker_reads_and_nothing_else(home, monkeypatch):
    me = os.path.expanduser("~")
    monkeypatch.setenv("WATCHDOG_SITE", _put(home, "s.toml", FULL.replace("@HOME@", me)))
    sitecfg.reset_for_tests()
    text = pccode.site_text({"url": "https://console.test:8097", "bind": "192.0.2.8", "port": 8097})
    assert "SECRETISH" not in text and TOKEN not in text and me not in text
    d = tomllib.loads(text)
    plugins = d.pop("plugins")
    assert d == {
        "me": {"name": '홍"길동\\', "email": "a@example.com"},
        "console": {"bind": "192.0.2.8", "port": 8097, "url": "https://console.test:8097", "legacy_urls": ["http://old:1"]},
        "claude": {"run_ssh": "local", "bin": "~/tools/claude"}, "notify": {"sinks": ["webpush"]}, "merge": {"default_repo": "edge"},
        "repos": {"neutral_dir": "~/none"}, "code": {"repos": ["~/git/a"], "server_url": "https://code.test"}, "team": {"url": "https://team.test"},
        "paths": {"cli_bin": "~/.local/share/watchdog-pc/code/bin", "deploy_dir": "~/.local/share/watchdog-pc/code", "ctx_cmd": "ctx --json"}}
    assert os.path.expanduser(d["paths"]["deploy_dir"]) == os.path.join(pcagent.ROOT, "code")
    assert plugins.pop("gitbench") == {"roots": ["~/work", "/srv/work"]}
    assert list(plugins) == ["enabled"] and "google" in plugins["enabled"] and "apirun" not in plugins["enabled"]
    assert text.startswith(pccode.SITE_HEAD)


def test_a_console_that_turned_plugins_off_has_workers_without_them(home, monkeypatch):
    monkeypatch.delenv("WATCHDOG_PLUGINS", raising=False)       # 전체 시험이 켤 목록을 환경변수로 주고, 그것이 이긴다
    monkeypatch.setattr(config, "site_plugins", lambda: ["webpush", "내것"])
    assert tomllib.loads(pccode.site_text({"url": "u", "bind": "b", "port": 1}))["plugins"] == {"enabled": ["webpush"]}


def test_only_the_keys_a_plugin_names_go_and_only_while_it_is_on(home, tmp_path, monkeypatch):
    """`[plugins.*]` 는 통째로 안 가고, 켠 플러그인이 `FAR_SITE` 에 이름을 적은 칸만 간다."""
    monkeypatch.delenv("WATCHDOG_PLUGINS", raising=False)
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "ext"))
    monkeypatch.setattr(config, "WD_DIR", str(tmp_path / "wd"))
    monkeypatch.setattr(config, "enabled_plugin_dirs", lambda **_k: {"one": str(tmp_path / "wd/plugins/one"), "two": str(tmp_path / "wd/plugins/two"),
                                                                "ext": str(tmp_path / "ext/ext")})
    for at in ("wd/plugins/one", "wd/plugins/two", "wd/plugins/off", "ext/ext"):
        (tmp_path / at).mkdir(parents=True)
        if "two" not in at:
            (tmp_path / at / pccode.FAR_SITE).write_text("folder\nenabled.x\n../me\n")
    monkeypatch.setenv("WATCHDOG_SITE", _put(home, "s.toml", "".join(
        f'[plugins.{n}]\nfolder = "{n}"\nother = "SECRETISH"\n' for n in ("one", "two", "off", "ext"))))
    sitecfg.reset_for_tests()
    assert tomllib.loads(pccode.site_text({"url": "u", "bind": "b", "port": 1}))["plugins"] == {"enabled": ["one", "two"], "one": {"folder": "one"}}


def test_an_outer_plugin_goes_only_with_the_mark_of_a_worker_body(home, trees, tmp_path, monkeypatch):
    """개인 묶음에서는 `FAR_JOBS` 를 둔 켠 플러그인의 폴더만 간다. 설정, 비밀의 이름, 바깥으로 이은 링크, 시험은 안 간다."""
    ext = tmp_path / "ext"
    for rel in ("site.toml", "sweeper/plugin.py", "sweeper/FAR_JOBS", "sweeper/lib/a.py", "sweeper/tests/test_a.py", "sweeper/my-token", "sweeper/.env",
                "sweeper/copied.py", "quiet/plugin.py", "off/plugin.py", "off/FAR_JOBS"):
        _put(ext, rel, rel + "\n")
    (ext / "sweeper" / "copied.py").write_text((home / "token").read_text())
    (ext / "sweeper" / "link.py").symlink_to(ext / "site.toml")
    monkeypatch.setattr(config, "enabled_plugin_dirs", lambda **_k: {n: str(ext / n) for n in ("sweeper", "quiet")})
    monkeypatch.setenv("WATCHDOG_SITE", _put(home, "s.toml", '[plugins.sweeper]\nfolder = "x"\n'))
    sitecfg.reset_for_tests()
    before = pccode.placed(*trees)
    code, path = pccode.bundle(*trees)
    assert {n for n in _names(path) if "google" not in n and n.startswith("code/plugins/")} == {
        "code/plugins/sweeper/" + n for n in ("plugin.py", "FAR_JOBS", "lib/a.py")}
    assert not [n for n in _names(path) if "site.toml" in n]
    assert tomllib.loads(pccode.site_text({"url": "u", "bind": "b", "port": 1}))["plugins"] == {"enabled": ["sweeper"]}
    _put(ext, "sweeper/lib/a.py", "달라졌다\n")
    assert pccode.placed(*trees) != before and pccode.bundle(*trees)[0] != code


def test_the_git_bench_sends_its_folders_and_nothing_else():
    assert pccode._plugin_keys("gitbench") == ["roots"]
    named = {os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(HERE, "plugins", "*", pccode.FAR_SITE))}
    assert named == {"gitbench"}                    # 더하면 그 칸이 비밀값이 아닌지 본다


def test_a_port_given_only_by_the_environment_is_written(real, home):
    """`OPS_SVC_PORT` 로만 포트를 정한 관제소의 작업자가 관제소 주소를 사본으로 읽지 않는다(`config._copy_console`)."""
    env = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_OPS", "WATCHDOG_LINK")}
    env.update(WATCHDOG_HOME=str(home), WATCHDOG_SITE=str(home / "none.toml"), OPS_SVC_HOST="127.0.0.1", OPS_SVC_PORT="9123")
    p = subprocess.run([sys.executable, "-c", "import pccode; print(pccode.site_text(pccode.facts()))"], env=env, cwd=HERE, capture_output=True,
                       text=True, timeout=60)
    d = tomllib.loads(p.stdout)
    assert d["console"] == {"bind": "127.0.0.1", "port": 9123, "url": "http://127.0.0.1:9123"}, p.stderr
    h, env = _deploy_like(real[0], p.stdout)
    q = subprocess.run([sys.executable, "-c", "import config; print(config._copy_console(config.cli_base()), config._copy_console('http://127.0.0.1:8097'))"],
                       env=env, cwd=h / ".local/share/watchdog-pc/code", capture_output=True, text=True, timeout=60)
    assert q.stdout.split() == ["False", "True"], q.stderr


def _dotted(d, at=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _dotted(v, at + k + ".")
        else:
            yield at + k


def test_every_key_the_code_reads_is_sorted():
    """새 설정 칸은 작업자에 갈지(`SITE_KEEP`) 안 갈지(`SITE_DROP`) 정해야 한다 — 안 정하면 작업자에서만 조용히 기본값이다."""
    with open(os.path.join(HERE, "site.example.toml"), encoding="utf-8") as f:
        text = f.read()
    keys = set(_dotted(tomllib.loads(text)))
    call = re.compile(r"""(?:sitecfg\.get|_site(?:_str|_list)?)\(\s*["']([a-z_.]+)["']""")
    for n in os.listdir(HERE):
        if n.endswith(".py") and n != "conftest.py":
            with open(os.path.join(HERE, n), encoding="utf-8") as f:
                keys |= {k for k in call.findall(f.read()) if k != "console"}
    made = {"console.url", "console.bind", "console.port", "claude.run_ssh", "paths.cli_bin", "paths.deploy_dir", "plugins.enabled"}
    loose = [k for k in sorted(keys - made - set(pccode.SITE_KEEP)) if not any(k == d or k.startswith(d + ".") for d in pccode.SITE_DROP)]
    assert loose == []


# ── 토큰 ────────────────────────────────────────────────────────────────────

def test_the_handover_carries_the_token_only_for_stdin(home, trees, capfd):
    got = json.loads(pccode.handover({"url": "u", "bind": "b", "port": 1}))
    assert got["token"] == TOKEN and tomllib.loads(got["site"])["console"]["url"] == "u" and TOKEN not in got["site"]
    pccode.prepare(*trees)
    with open(home / "run" / "pc-code" / "want.json", encoding="utf-8") as f:
        assert TOKEN not in f.read()
    out = capfd.readouterr()
    assert TOKEN not in out.out + out.err


def test_no_token_is_said_by_name(home):
    os.unlink(home / "token")
    with pytest.raises(pccode.Failed) as e:
        pccode.handover({"url": "u", "bind": "b", "port": 1})
    assert "token" in str(e.value)


def test_the_source_alone_says_what_it_adds_to_the_bundle(home, trees):
    """관제소를 옮기기 앞에 새 PC 의 원본만으로 본다(이슈 #20911). 묶음이 그 원본에서 담은 것과 이름도 지문도 같다."""
    dep, src = trees
    assert pccode.sent() is None
    pccode.prepare(dep, src)
    got = pccode.source(src)
    assert set(got) == {"bin/watchdog", "bin/issue-log", "diff-report/proof", "diff-report/serve", "plugin-register.sh"} and pccode.sent() == got
    _put(src, "bin/issue-log", "머지만 된 것\n", 0o755)
    os.chmod(os.path.join(src, "bin", "watchdog"), 0o644)
    now = pccode.source(src)
    assert {n for n in got if got[n] != now[n]} == {"bin/issue-log", "bin/watchdog"} and pccode.sent() == got


@pytest.mark.parametrize("gone, said", [("bin", "/bin"), ("bin/deploy-console", "/bin/deploy-console"), ("bin/issue-log", "에 bin/issue-log 이 없다"), ("", "/src/bin")])
def test_a_source_that_cannot_make_the_bundle_says_what_is_missing(home, trees, gone, said):
    top = os.path.join(trees[1], gone)
    shutil.rmtree(top) if os.path.isdir(top) else os.unlink(top)
    with pytest.raises(pccode.Failed) as e:
        pccode.source(trees[1])
    assert said in str(e.value)


# ── 바라는 것과 지켜보기 ────────────────────────────────────────────────────

def test_what_the_bridge_should_send_is_the_last_prepared(home, trees):
    assert pccode.wanted() is None
    code, _left = pccode.prepare(*trees)
    got = pccode.wanted()
    assert (got.code, got.path) == (code, str(home / "run" / "pc-code" / f"{code}.tgz"))
    assert got.facts == {"url": config.cli_base(), "bind": config.CONSOLE_BIND, "port": config.CONSOLE_PORT}
    os.unlink(got.path)
    assert pccode.wanted() is None
    _put(home, "run/pc-code/want.json", "{깨진")
    assert pccode.wanted() is None
    _put(home, "run/pc-code/want.json", json.dumps({"code": code, "facts": got.facts}))       # 표를 모르던 판이 적었다
    assert pccode.wanted() is None


@pytest.fixture
def console(home, monkeypatch):
    """이 프로세스가 `home` 의 콘솔인 셈 친다 → 듣는 자리를 바꾸는 손."""
    monkeypatch.setattr(tracker, "DB_PATH", os.path.join(wdhome.root(), "tracker.db"))
    monkeypatch.setattr(pccode, "tell_console", helpers._REAL_TELL_CONSOLE)     # 루트 conftest 가 모든 시험에서 막는다(이슈 #20919)
    for n in ("OPS_SVC_HOST", "OPS_SVC_PORT"):
        monkeypatch.delenv(n, raising=False)

    def at(bind, port):
        monkeypatch.setattr(config, "CONSOLE_BIND", bind)
        monkeypatch.setattr(config, "CONSOLE_PORT", port)
    at("127.0.0.1", 8097)
    return at


def test_the_place_the_console_tells_wins_over_the_deploy(home, trees, console):
    """배포 뒤에 콘솔만 다른 자리로 다시 떴다(이슈 #20912). 다리가 스스로 지어도(콘솔의 환경변수를 모른다) 콘솔이 적은 것이 이긴다."""
    code, _ = pccode.prepare(*trees)
    assert pccode.wanted().facts["bind"] == "127.0.0.1" and pccode.console_at() is None
    was = pccode.stamp()
    console("192.0.2.7", 8100)
    assert pccode.tell_console() and pccode.stamp() != was
    got = pccode.wanted()
    assert (got.code, got.facts["bind"], got.facts["port"]) == (code, "192.0.2.7", 8100)
    console("127.0.0.1", 8097)
    pccode.prepare(*trees)
    assert pccode.wanted().facts == got.facts


def test_the_same_place_is_not_written_again(home, trees, console):
    pccode.prepare(*trees)
    assert pccode.tell_console()
    was = pccode.stamp()
    assert not pccode.tell_console() and pccode.stamp() == was


def test_a_copy_console_on_the_same_home_does_not_take_the_workers(home, console, monkeypatch):
    """사본 콘솔은 상태 뿌리를 산 콘솔과 함께 쓰며 DB 나 포트만 돌린다. 산 콘솔이 없으면 환경변수로 받은 자리도 제 자리다."""
    assert pccode.tell_console()
    console("127.0.0.1", 8197)
    with monkeypatch.context() as m:
        m.setattr(tracker, "DB_PATH", os.path.join(wdhome.root(), "copy.db"))
        assert not pccode.tell_console()
    monkeypatch.setenv("OPS_SVC_PORT", "8197")
    live = subprocess.Popen([sys.executable, "-c", "import dbdoor, sys\ndbdoor.beside('콘솔')\nprint('떴다', flush=True)\nsys.stdin.read()"], cwd=HERE,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={**os.environ, "WATCHDOG_HOME": wdhome.root()})
    with live:
        live.stdout.readline()
        assert not pccode.tell_console() and pccode.console_at()["port"] == 8097
        live.stdin.close()
    assert pccode.tell_console() and pccode.console_at()["port"] == 8197


@pytest.mark.parametrize("text", ["", "{", "[]", '{"url": "x", "bind": "y"}', '{"url": "x", "bind": "y", "port": "z"}'])
def test_a_broken_note_of_the_console_falls_back_to_the_deploy(home, trees, console, text):
    pccode.prepare(*trees)
    (home / "run" / "console-at.json").write_text(text, encoding="utf-8")
    assert pccode.console_at() is None and pccode.wanted().facts["port"] == 8097
    assert pccode.tell_console()


@pytest.mark.parametrize("change", [
    lambda dep, src: _put(dep, "errand.py", "errand.PY\n"),                                 # 크기가 같다
    lambda dep, src: _put(dep, "web/new.js"),
    lambda dep, src: os.unlink(os.path.join(dep, "docs/가이드.html")),
    lambda dep, src: _put(dep, "release.json")])
def test_what_was_packed_from_an_older_deploy_is_not_what_to_send(home, trees, change, tmp_path):
    """`prepare` 가 졌거나 안 불린 배포 뒤다. 되돌린 배포는 파일의 때까지 그대로라 앞의 것이 다시 맞다."""
    dep, src = trees
    code, _left = pccode.prepare(dep, src)
    prev = shutil.copytree(dep, tmp_path / "prev", symlinks=True)
    change(dep, src)
    assert pccode.wanted() is None
    os.rename(dep, tmp_path / "bad")
    os.rename(prev, dep)
    assert pccode.wanted().code == code


def test_a_bridge_older_than_the_plugin_list_agrees_with_a_new_process(home, trees, tmp_path, monkeypatch):
    """다리가 뜬 뒤 사이트 설정에서 몸통이 든 플러그인을 켜고 끈다. 새 프로세스의 `prepare` 뒤에는 다리의 `wanted` 가 그것을 알아본다."""
    ext = tmp_path / "ext"
    for rel in ("sweeper/plugin.py", "sweeper/FAR_JOBS", "quiet/plugin.py"):
        _put(ext, rel)

    def listed(names):
        monkeypatch.setenv("WATCHDOG_SITE", _put(home, "s.toml", f'[plugins]\npath = ["{ext}"]\nenabled = {names}\n'))

    def fresh():
        env = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
        p = subprocess.run([sys.executable, os.path.join(HERE, "pccode.py"), "prepare", "--deploy", str(trees[0]), "--src", str(trees[1])],
                           env=env, cwd=HERE, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
    for k in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH"):
        monkeypatch.delenv(k, raising=False)
    listed('["quiet"]')
    monkeypatch.setattr(config, "PLUGINS_ENABLED", ["quiet"])           # 다리가 뜰 때의 목록이다
    pccode.prepare(*trees)
    first = pccode.wanted()
    for names, on in (('["quiet", "sweeper"]', True), ('["quiet"]', False)):
        listed(names)
        assert pccode.wanted() is None
        fresh()
        got = pccode.wanted()
        assert got and (got.code != first.code) is on
        assert ("sweeper" in tomllib.loads(pccode.site_text(got.facts))["plugins"]["enabled"]) is on
    _put(home, "s.toml", "[깨진")
    assert pccode.wanted() is None
    listed('["quiet"]')
    assert pccode.wanted().code == first.code


def test_what_a_running_console_and_the_deploy_mark_write_is_not_a_new_deploy(home, trees):
    dep, src = trees
    pccode.prepare(dep, src)
    for rel in ("DEPLOYED_FROM", "docs/.status.json", "__pycache__/config.pyc", "plugins/google/__pycache__/x.pyc", "bin/stale"):
        _put(dep, rel, "바뀜\n")
    _put(src, "bin/issue-log", "머지만 됐고 배포 전이다\n", 0o755)
    assert pccode.wanted()


def test_a_team_install_has_its_commands_in_the_copy(home, trees):
    """원본이 곧 배포 사본인 설치. `bin/` 만 바뀐 업데이트도 새 배포다."""
    dep, src = trees
    shutil.copytree(src, dep, dirs_exist_ok=True)
    pccode.prepare(dep, dep)
    assert pccode.wanted()
    _put(dep, "bin/watchdog", "새 판\n", 0o755)
    assert pccode.wanted() is None


def test_a_half_moved_copy_is_not_packed(home, trees):
    """배포가 파일을 옮기는 동안 미완 표식에 글이 있다. 빈 표식은 옮기기가 끝난 것이다."""
    dep, src = trees
    mark = _put(dep, deploymark.PENDING, "옮기는 중\n")
    with pytest.raises(pccode.Failed, match="옮기"):
        pccode.prepare(dep, src)
    open(mark, "w").close()
    assert pccode.prepare(dep, src)


def test_the_deploy_lock_is_seen():
    """자리는 루트 conftest 가 머지 워커의 것에 묶었다."""
    path = merge_worker.deploy_lock_path()
    assert not pccode.deploying() and not os.path.exists(path)
    os.makedirs(os.path.dirname(path))
    with merge_worker._try_flock(path):
        assert pccode.deploying()
        with pccode.no_deploy() as free:
            assert not free
    assert not pccode.deploying()
    with pccode.no_deploy() as free:
        assert free and merge_worker._try_flock(path) is None, "그사이 배포가 못 시작한다"
        assert not merge_worker.deploy_running(), "머지 워커는 배포로 안 읽는다"
    merge_worker._try_flock(path).close()


def test_both_know_the_same_deploy_lock(home):
    """루트 conftest 밖의 자리 — 여기서는 묶여 있어 갈라져도 안 보인다."""
    env = {**os.environ, "HOME": str(home), "WATCHDOG_HOME": str(home / "other"), "WATCHDOG_PLUGIN_PATH": ""}
    got = subprocess.run([sys.executable, "-c", "import merge_worker, pccode; print(pccode.deploy_lock_path()); print(merge_worker.deploy_lock_path())"],
                         env=env, cwd=os.path.dirname(pccode.__file__), capture_output=True, text=True, timeout=60)
    assert got.stdout.split() == [str(home / ".watchdog" / "merge-deploy.lock")] * 2, got.stderr


def test_a_test_cannot_look_at_the_real_deploy_lock(monkeypatch):
    """진짜 자리로 되돌리면 배포가 돌든 안 돌든 진다."""
    import pwd
    real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".watchdog", merge_worker.DEPLOY_LOCK_NAME)
    monkeypatch.setattr(pccode, "deploy_lock_path", lambda: real)
    with pytest.raises(wdhome.LiveStateInTest):
        pccode.deploying()


def _row(name, code="", state=pclink.LINKED, alive=True, why=""):
    return {"name": name, "alive": alive, "state": state, "why": "", "code": {"at": code, "why": why}}


class _Clock:
    def __init__(self, turns):
        self.now, self.turns = 0.0, turns

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s

    def links(self):
        return next((rows for at, rows in reversed(self.turns) if self.now >= at), [])


def _watch(turns):
    c = _Clock(turns)
    return pccode.watch("ab12", links=c.links, clock=c, sleep=c.sleep), c.now


def test_watching_ends_when_every_worker_has_the_code():
    got, took = _watch([(0, [_row("w1", "old"), _row("w2", "ab12"), _row(pclink.LOOP)]), (7, [_row("w1", "ab12"), _row("w2", "ab12")])])
    assert got == ({"w1": "", "w2": ""}) and 7 <= took < 9


def test_a_worker_that_does_not_match_is_told_after_a_minute():
    got, took = _watch([(0, [_row("w1", "old", why="디스크가 찼다"), _row("w2", "ab12"), _row("w3", "old")])])
    assert 60 <= took < 62 and "디스크가 찼다" in got["w1"] and got["w2"] == "" and "옛 코드" in got["w3"]


@pytest.mark.parametrize("row", [_row("w1", state=pclink.CUT), _row("w1", state=pclink.REFUSED), _row("w1", "ab12", alive=False)])
def test_a_worker_out_of_reach_does_not_hold_the_deploy(row):
    got, took = _watch([(0, [row])])
    assert pccode.AWAY_SEC <= took < pccode.AWAY_SEC + 2 and "이어질 때" in got["w1"]


def test_a_bridge_that_does_not_know_code_yet_is_not_a_match():
    got, _ = _watch([(0, [{"name": "w1", "alive": True, "state": pclink.LINKED, "why": ""}])])
    assert got["w1"]


def test_without_workers_nothing_is_watched():
    got, took = _watch([(0, [_row(pclink.LOOP)])])
    assert got == {} and took == 0


# ── 명령 ────────────────────────────────────────────────────────────────────

def _cli(home, *argv, **env):
    e = {**os.environ, "WATCHDOG_HOME": str(home), "WATCHDOG_TOKEN_FILE": str(home / "token"), **env}
    return subprocess.run([sys.executable, os.path.join(HERE, "pccode.py"), *argv], env=e, capture_output=True, text=True, timeout=60)


@contextlib.contextmanager
def _bridge(home, name, row):
    """다리의 상태 파일과 그 프로세스가 쥔 잠금."""
    os.makedirs(home / "run", exist_ok=True)
    with open(home / "run" / f"link-{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _put(home, f"run/link-{name}.json", json.dumps(row))
        yield


def test_the_command_prepares_and_watches(home, trees):
    dep, src = trees
    _put(dep, "docs/some-token", "비밀 x\n")
    p = _cli(home, "prepare", "--deploy", dep, "--src", src)
    assert p.returncode == 0 and p.stdout == "" and "docs/some-token" in p.stderr and "비밀 x" not in p.stderr
    code = pccode.wanted().code
    with _bridge(home, "w1", _row("w1", code)):
        p = _cli(home, "watch")
    assert (p.returncode, p.stderr) == (0, "") and p.stdout == f"작업자의 코드: w1 — {code[:8]}\n"


def test_the_command_says_why_in_one_line(home, trees):
    dep, src = trees
    os.unlink(os.path.join(dep, "errand.py"))
    p = _cli(home, "prepare", "--deploy", dep, "--src", src)
    assert p.returncode == 1 and p.stderr.count("\n") == 1 and "errand.py" in p.stderr
    assert _cli(home, "watch").returncode == 1


def test_a_worker_pc_does_not_prepare(home, trees):
    (home / "owner.json").write_text(json.dumps({"here": False, "gen": 1, "owner": "tower"}))
    assert _cli(home, "prepare", "--deploy", trees[0], "--src", trees[1]).returncode == 3


# ── 배포 스크립트와 맞물리는 것 ─────────────────────────────────────────────

def _script(name):
    with open(os.path.join(HERE, "bin", name), encoding="utf-8") as f:
        return f.read()


def test_every_folder_the_deploy_places_is_in_the_bundle():
    placed = set(re.findall(r'"\$DST/([a-z.][a-z-]*)["/]', _script("deploy-console")))
    assert {"assets", "docs", "plugins", "web"} <= placed
    assert placed - set(pccode.DIRS) <= {"lib", "bin"}         # `lib` 는 지우는 옛 자리


def test_the_commands_left_out_are_those_the_install_leaves_out():
    m = re.search(r"^bin_skip=\(([^)]*)\)", _script("install"), re.M)
    assert set(m[1].split()) == pccode.BIN_SKIP - {"watchdog-server"}
