"""팀 설치 `bin/install`(이슈 #1108, 5단계 판 D) — 임시 HOME 에서 실제로 돌린다.

install 은 원본 트리(이 워크트리)를 그대로 원본으로 쓰고, 쓰는 자리는 모두 임시 HOME 아래다(`~/.watchdog`,
배포 사본, `~/.local/bin`, `~/.config/systemd/user`). 바깥과 닿는 셋은 가짜로 막는다.

- `claude` — PATH 앞의 가짜가 argv 를 로그에 적고 마켓·플러그인 목록을 상태 파일에서 답한다.
- `systemctl` — PATH 앞의 가짜. 기본은 무엇이든 실패(불리면 안 되는 자리에서 불렸는지 드러난다),
  systemd 시험에서는 상태를 파일에 들고 답한다.
- Discord — 웹훅을 127.0.0.1 의 작은 HTTP 서버로 돌린다. 같은 서버가 관제소 주소(`WATCHDOG_OPS`)로도 서서
  `/` → `/issues` 302 와 200 을 낸다.

물려받은 `WATCHDOG_*`·`OPS_SVC_*` 는 지운다(루트 conftest 가 세운 값 포함) — install 이 쓴 site.toml 을 읽어야 한다.
"""
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import tomllib

import pytest
import release
import runtime_paths
from team_server import ServerProc

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(HERE, "bin", "install")
DEPLOY = os.path.join(HERE, "bin", "deploy-console")
DEPLOY_NAME = "watch" + "dog"          # 배포 사본 자리(초안의 deploy_dir) — 리터럴 그물 때문에 이어 짓는다

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
if args == ["--version"]:          # 1단계의 판 읽기 — 로그에 적지 않는다(로그는 등록 호출만 센다)
    print("2.1.999 (Claude Code)")
    sys.exit(0)
with open(os.path.join(state, "claude.log"), "a") as f:
    f.write(" ".join(args) + "\n")
mk = os.path.join(state, "marketplaces.json")
pl = os.path.join(state, "plugins.json")
def load(p):
    return json.load(open(p)) if os.path.exists(p) else []
def save(p, v):
    json.dump(v, open(p, "w"))
if args[:3] == ["plugin", "marketplace", "list"]:
    print(json.dumps(load(mk)))
elif args[:2] == ["plugin", "list"]:
    print(json.dumps(load(pl)))
elif args[:3] == ["plugin", "marketplace", "add"]:
    save(mk, [{"name": "watchdog", "source": "directory", "path": args[3]}])
elif args[:3] == ["plugin", "marketplace", "update"]:
    pass
elif args[:2] in (["plugin", "install"], ["plugin", "update"]):
    root = load(mk)[0]["path"]
    v = json.load(open(os.path.join(root, "claude-plugin", ".claude-plugin", "plugin.json")))["version"]
    save(pl, [{"id": "watchdog@watchdog", "scope": "user", "version": v}])
else:
    sys.exit(3)
'''

# 기본 가짜 systemctl — 불리면 적고 실패한다. --no-systemd 실행에서 불렸으면 로그로 드러난다.
FAKE_SYSTEMCTL_DEAD = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE_STATE/systemctl.log"
[ "$2" = is-system-running ] && { echo offline; exit 1; }
exit 1
'''

# 상태를 들고 답하는 가짜 systemctl(--user 만).
FAKE_SYSTEMCTL_LIVE = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE_STATE/systemctl.log"
[ "$1" = --user ] && shift
st="$FAKE_STATE/units"; mkdir -p "$st"
verb="$1"; shift
case "$verb" in
  is-system-running) echo running ;;
  daemon-reload) ;;
  is-enabled) if [ -e "$st/$1.enabled" ]; then echo enabled; else echo disabled; exit 1; fi ;;
  enable|reenable) touch "$st/$1.enabled" ;;
  is-active) [ "$1" = --quiet ] && shift; [ -e "$st/$1.active" ] || exit 3 ;;
  restart|start) for u in "$@"; do touch "$st/$u.active"; done ;;
  *) echo "모르는 동사: $verb" >&2; exit 1 ;;
esac
'''


class _Stub(http.server.BaseHTTPRequestHandler):
    posts = []

    def do_POST(self):  # noqa: N802 — 웹훅
        n = int(self.headers.get("Content-Length") or 0)
        type(self).posts.append(json.loads(self.rfile.read(n) or b"{}"))
        self.send_response(204)
        self.end_headers()

    def do_GET(self):  # noqa: N802 — 관제소 흉내: google 을 끈 설치의 `/` → `/issues`
        if self.path == "/":
            self.send_response(302)
            self.send_header("Location", "/issues")
            self.end_headers()
            return
        self.send_response(200 if self.path == "/issues" else 404)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def stub():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _path_without(name):
    return os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep)
                           if d and not os.access(os.path.join(d, name), os.X_OK))


class World:
    """임시 HOME 하나와 가짜 bin·상태 자리, 웹훅 파일(HOME 밖)."""

    def __init__(self, root, stub, claude=True, systemctl=FAKE_SYSTEMCTL_DEAD):
        self.root = root
        self.home = root / "home"
        self.home.mkdir()
        self.state = root / "state"
        self.state.mkdir()
        fbin = root / "fakebin"
        fbin.mkdir()
        if claude:
            (fbin / "claude").write_text(FAKE_CLAUDE, encoding="utf-8")
            (fbin / "claude").chmod(0o755)
        (fbin / "systemctl").write_text(systemctl, encoding="utf-8")
        (fbin / "systemctl").chmod(0o755)
        self.path = str(fbin) + os.pathsep + _path_without("claude")
        self.hook_url = f"{stub}/api/webhooks/192.0.2.1/secret-{os.urandom(4).hex()}"
        self.hook_file = root / "hook.txt"
        self.hook_file.write_text(self.hook_url + "\n", encoding="utf-8")
        self.stub = stub
        self.outputs = []

    @property
    def dst(self):
        return self.home / DEPLOY_NAME

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("WATCHDOG_", "OPS_SVC_", "XDG_", "CLAUDE_", "PLAYWRIGHT_"))}
        env.update(HOME=str(self.home), PATH=self.path, FAKE_STATE=str(self.state))
        env.update(extra)
        return env

    def run(self, *args, stdin="", env=None, install=INSTALL):
        r = subprocess.run(["bash", str(install), *args], input=stdin, env=env or self.env(),
                           cwd=str(self.root), capture_output=True, text=True, timeout=240)
        self.outputs.append(r.stdout + r.stderr)
        return r

    def run_ok(self, *args, **kw):
        r = self.run(*args, **kw)
        assert r.returncode == 0, r.stdout + r.stderr
        return r

    def log(self, name):
        p = self.state / name
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


BASIC = ("--no-systemd", "--yes", "--name", "시험", "--email", "t@example.com")


def _snapshot(home, skip=re.compile(r"^\.watchdog/tracker\.db")):
    """{상대경로: (종류, 권한, 내용 md5 또는 링크 대상)} — 디렉터리도 센다."""
    out = {}
    for d, dirs, files in os.walk(home):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, home)
            if skip and skip.match(rel):
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("link", None, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("dir", oct(st.st_mode & 0o777), None)
            else:
                with open(p, "rb") as f:
                    out[rel] = ("file", oct(st.st_mode & 0o777), hashlib.md5(f.read()).hexdigest())
    return out


@pytest.fixture(scope="module")
def installed(tmp_path_factory, stub):
    """같은 HOME 에 두 번 깐다(--no-systemd --yes). 판정은 아래 테스트들이 나눠 한다."""
    _Stub.posts.clear()
    w = World(tmp_path_factory.mktemp("install"), stub)
    w.first = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    w.snap1 = _snapshot(w.home)
    w.posts1 = len(_Stub.posts)
    w.second = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    w.snap2 = _snapshot(w.home)
    w.posts2 = len(_Stub.posts)
    return w


# ── 계약의 일곱 ──────────────────────────────────────────────────────

def test_install_twice_is_identical(installed):
    w = installed
    assert w.snap1 == w.snap2, sorted(set(w.snap1.items()) ^ set(w.snap2.items()))[:10]
    out2 = w.second.stdout
    assert "배포 사본" in out2 and "  이미 같다 — 건드리지 않았다" in out2
    assert "이미 있다(600) — 그대로 둔다" in out2              # 토큰
    assert "이미 있다(초안과 같다)" in out2                     # site.toml
    assert "이미 같은 웹훅이다" in out2
    # 시험 알림은 실행마다 한 건(원장에 한 줄 — 그래서 tracker.db 는 비교에서 뺐다)
    assert (w.posts1, w.posts2) == (1, 2)
    # 두 번째 실행은 등록을 다시 하지 않는다(목록 조회만)
    calls = w.log("claude.log")
    assert sum(c.startswith("plugin marketplace add") for c in calls) == 1
    assert sum(c.startswith("plugin install") for c in calls) == 1
    assert not any(c.startswith("plugin update") for c in calls)
    assert w.log("systemctl.log") == [], "--no-systemd 인데 systemctl 을 불렀다"


def test_install_copies_cli_bin(installed):
    w = installed
    dst = w.dst
    for rel in ("bin/watchdog", "bin/issue-new", "bin/notify", "bin/units",
                "diff-report/proof", "diff-report/capture", "diff-report/serve"):
        assert os.access(dst / rel, os.X_OK), rel
    for rel in ("diff-report/capture.mjs", "diff-report/proof.py", "console.py", "CLAUDE.md",
                "claude-plugin/.claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                "systemd/console.service.in", "web/shell.css", "docs/deploy.md", "prompts",
                "secret-scrub/scrub.py"):
        assert (dst / rel).exists(), rel
    # 코드가 경로로 읽는 파일이 설치본에 다 있다(이슈 #20019) — 비밀 거름 규칙이 빠지면 「팀으로 올리기」 카드가 안 선다
    # `server/` 는 뺀다 — 팀 서버는 배포 사본을 거치지 않고 저장소 트리에서 돈다(docs/deploy.md 「서버 모듈」).
    # `dbbench-integ` 의 통합 시험 파일도 뺀다 — 플러그인 tests/ 는 사본에 안 실리고, 그 명령은 저장소 트리에서만 돌며
    # 사본에서 부르면 파일이 없다고 말하고 rc=2 로 선다(이슈 #20183).
    assert runtime_paths.missing(HERE, str(dst), skip=("server/systemd", "plugins/dbbench/tests/integ_engines.py")) == []
    # 저장소 트리를 원본으로 삼는 둘은 배포 사본에 가지 않는다. 개인 플러그인 사본·lib 도 없다.
    for name in ("deploy-console", "install", "publish", "claude-test", "regen-msr-subset", "uninstall"):
        assert not (dst / "bin" / name).exists(), name
    assert not (w.home / (DEPLOY_NAME + "-personal")).exists() and not (dst / "lib").exists()
    assert not list(dst.rglob("__pycache__")) and not (dst / "plugins" / "google" / "tests").exists()
    # PATH 명령은 배포 사본을 가리키고, proof·url 이 배포 사본에서 풀린다
    link = w.home / ".local" / "bin" / "watchdog"
    assert os.readlink(link) == str(dst / "bin" / "watchdog")
    env = w.env()
    r = subprocess.run([str(link), "url"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "http://127.0.0.1:8097", r.stderr
    r = subprocess.run([str(link), "proof", "--help"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "usage" in r.stdout, r.stderr
    # 세션 쪽 플러그인 마켓은 배포 사본 자리, 설치본 버전은 배포 사본의 찍힌 버전
    mk = json.loads((w.state / "marketplaces.json").read_text())
    assert mk[0]["path"] == str(dst)
    ver = json.loads((dst / "claude-plugin" / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert ver.startswith("0.") and ver != "0.0.0-dev"
    assert json.loads((w.state / "plugins.json").read_text())[0]["version"] == ver
    # 초안 site.toml — 이름·메일, 플러그인 없음, discord, 배포 자리
    import tomllib
    site = tomllib.loads((w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8"))
    assert site["me"] == {"name": "시험", "email": "t@example.com"}
    assert site["plugins"]["enabled"] == [] and site["notify"]["sinks"] == ["discord"]
    assert site["paths"]["deploy_dir"] == "~/" + DEPLOY_NAME
    # [console] 은 주석으로만 싣는다 — 기본은 루프백. 주석을 풀면 그대로 맞는 설정이 된다(README 「다른 기기에서 열기」)
    assert "console" not in site
    text = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    # 뒤따르는 주석 [team] 절(판 D)은 그대로 둔다 — 그 절의 `# url =` 은 팀 서버 주소다
    head, sep, tail = text.partition("\n# [team]\n")
    assert sep and "# url = " in tail
    opened = re.sub(r"(?m)^# (\[console\]|bind =|port =|url =)", r"\1", head) + sep + tail
    assert opened != text
    on_path = w.home / "site-opened.toml"
    on_path.write_text(opened, encoding="utf-8")
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import config; "
             "print(config.CONSOLE_BIND, config.CONSOLE_PORT, config.OPS_SVC_BASE, sep=chr(10))")
    env = {k: v for k, v in os.environ.items() if k not in ("OPS_SVC_HOST", "OPS_SVC_PORT", "WATCHDOG_OPS")}
    r = subprocess.run(["python3", "-c", probe, HERE], capture_output=True, text=True,
                       env={**env, "HOME": str(w.home), "WATCHDOG_SITE": str(on_path)})
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["0.0.0.0", "8097", "https://<이 머신의 주소>:8097"]


def test_install_never_prints_token(installed):
    w = installed
    token = (w.home / ".watchdog" / "token").read_text().strip()
    assert len(token) >= 32
    for out in w.outputs:
        assert token not in out
        assert w.hook_url not in out and "secret-" not in out, "웹훅 URL 이 출력에 나왔다"
    assert stat.S_IMODE(os.stat(w.home / ".watchdog").st_mode) == 0o700
    for name in ("token", "site.toml", "discord-webhook"):
        assert stat.S_IMODE(os.stat(w.home / ".watchdog" / name).st_mode) == 0o600, name
    assert (w.home / ".watchdog" / "discord-webhook").read_text().strip() == w.hook_url


def test_install_refuses_without_webhook(tmp_path, stub):
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    for args, stdin in ((BASIC, ""),                                  # --yes: 묻지 않는다
                        (("--no-systemd", "--name", "x"), "\n")):     # 물었는데 빈 답
        r = w.run(*args, stdin=stdin)
        assert r.returncode != 0
        assert "웹훅" in r.stderr and "--webhook-file" in r.stderr, r.stderr
        assert not w.dst.exists(), "웹훅 없이 배포 사본을 깔았다"
        assert not (w.home / ".local").exists()
    assert w.log("claude.log") == [] and _Stub.posts == []


def test_install_keeps_existing_site_toml(tmp_path, stub):
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir(mode=0o700)
    mine = ('[me]\nname = "기존"\nemail = ""\n\n[plugins]\nenabled = []\n\n'
            '[notify]\nsinks = ["discord"]\n\n[paths]\ndeploy_dir = "~/wd-deploy"\n')
    site = w.home / ".watchdog" / "site.toml"
    site.write_text(mine, encoding="utf-8")
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    assert site.read_text(encoding="utf-8") == mine
    assert "덮지 않는다" in r.stdout and '+name = "시험"' in r.stdout and '-name = "기존"' in r.stdout
    # 배포 자리는 있는 파일의 값을 따른다
    assert (w.home / "wd-deploy" / "bin" / "watchdog").exists() and not w.dst.exists()


def test_install_warns_about_dropped_links_but_goes_on(tmp_path, stub):
    """있는 site.toml 의 틀린 `[[links]]` 줄은 설치를 막지 않는다 — 메뉴에서만 빠지니 한 줄로 알린다(이슈 #20434)."""
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir(mode=0o700)
    mine = ('[me]\nname = "기존"\nemail = ""\n\n[plugins]\nenabled = []\n\n'
            '[notify]\nsinks = ["discord"]\n\n[paths]\ndeploy_dir = "~/wd-deploy"\n\n[[links]]\nid = "ok"\nlabel = "멀쩡"\nurl = "https://192.0.2.1/"\n'
            '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)?token=abc"\n')
    site = w.home / ".watchdog" / "site.toml"
    site.write_text(mine, encoding="utf-8")
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    assert site.read_text(encoding="utf-8") == mine
    [note] = [s for s in r.stderr.splitlines() if s.startswith("주의: 사이트 설정의 메뉴 링크")]
    assert "1줄이 틀려" in note and "2번째 줄 엑스:" in note and "abc" not in note


def test_install_dry_run_writes_nothing(tmp_path, stub):
    _Stub.posts.clear()
    # 빈 HOME — 무엇을 할지만 찍는다
    w = World(tmp_path, stub)
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert _snapshot(w.home, skip=None) == {}, "dry-run 이 HOME 에 썼다"
    assert "(dry-run)" in r.stdout and "아무것도 쓰지 않았다" in r.stdout
    assert "deploy_dir" in r.stdout                       # 초안을 보여 준다
    assert w.log("claude.log") == [] and _Stub.posts == []
    # 깐 HOME — 그대로다(tracker.db 포함)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    (w.state / "claude.log").unlink()
    posts = len(_Stub.posts)
    before = _snapshot(w.home, skip=None)
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert _snapshot(w.home, skip=None) == before
    assert w.log("claude.log") == [] and len(_Stub.posts) == posts
    assert "  이미 같다 — 건드리지 않았다" in r.stdout


def test_install_without_systemd_says_how(tmp_path, stub):
    w = World(tmp_path, stub)
    r = w.run("--yes", "--webhook-file", str(w.hook_file))
    assert r.returncode != 0
    for s in ("/etc/wsl.conf", "[boot]", "systemd=true", "--no-systemd"):
        assert s in r.stderr, s
    assert _snapshot(w.home, skip=None) == {}, "전제에서 멈췄는데 HOME 에 썼다"


# ── 그 밖의 갈래 ─────────────────────────────────────────────────────

def test_install_with_systemd_starts_console_and_asks(tmp_path, stub):
    _Stub.posts.clear()
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env = w.env(WATCHDOG_OPS=stub)            # `watchdog url` → 흉내 관제소
    args = ("--name", "시험", "--webhook-file", str(w.hook_file))
    r = w.run(*args, stdin="\ny\n", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    unit_dir = w.home / ".config" / "systemd" / "user"
    unit = (unit_dir / "console.service").read_text(encoding="utf-8")
    assert "ExecStart=/usr/bin/python3 %h/" + DEPLOY_NAME + "/console.py" in unit
    calls = w.log("systemctl.log")
    assert "--user daemon-reload" in calls and "--user enable console.service" in calls
    assert "--user restart console.service" in calls
    assert any(c.startswith("--user start ") and c.endswith(".timer") for c in calls)
    assert f"{stub}/ 200" in r.stdout and "도착 확인" in r.stdout and len(_Stub.posts) == 1
    # 다시 — 바뀐 것이 없으니 재기동하지 않는다. 도착을 아니라고 답하면 0 이 아니다
    n = len(calls)
    r = w.run(*args, stdin="\nn\n", env=env)
    assert r.returncode != 0 and "도착하지 않았다" in r.stderr
    assert "재기동하지 않았다" in r.stdout
    assert not any("restart" in c for c in w.log("systemctl.log")[n:])
    # 답이 없으면(입력 끝) 역시 0 이 아니다
    r = w.run(*args, stdin="", env=env)
    assert r.returncode != 0


def test_install_waits_for_console_by_time_not_by_tries(tmp_path, stub):
    """등록 막이가 멈춘 플러그인에 프로세스를 끝내면(20초) 재시작 5초 뒤 둘째 기동이 선다 — 기다림이 30초 어림에서 접히면 안 된다.
    횟수가 아니라 시한(`INSTALL_UP_SEC`, 기본 90초)으로 묶는다(이슈 #20434)."""
    text = open(INSTALL, encoding="utf-8").read()
    assert "seq 1 30" not in text and '${INSTALL_UP_SEC:-90}' in text
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    curl = w.root / "fakebin" / "curl"
    curl.write_text('#!/usr/bin/env bash\necho "$*" >> "$FAKE_STATE/curl.log"\nprintf 503\n', encoding="utf-8")
    curl.chmod(0o755)
    env = w.env(WATCHDOG_OPS=stub, INSTALL_UP_SEC="4")
    r = w.run("--name", "시험", "--webhook-file", str(w.hook_file), stdin="\ny\n", env=env)
    assert r.returncode != 0 and "200 으로 답하지 않는다" in r.stderr and "503" in r.stderr
    assert 2 <= len(w.log("curl.log")) <= 6              # 옛 고리는 30번 물었다


def test_install_update_does_not_restart_a_timer_turned_off_on_screen(tmp_path, stub):
    """8단계 스스로 고침 시작이 끈 기록(`~/.watchdog/timers-off.json`)을 지킨다 — 「지금 업데이트」가 화면에서 끈 타이머를 되살리지 않는다."""
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env = w.env(WATCHDOG_OPS=stub)
    args = ("--name", "시험", "--webhook-file", str(w.hook_file))
    w.run_ok(*args, stdin="\ny\n", env=env)
    active = w.state / "units"
    for t in ("issue-remind.timer", "backup-state.timer", "watchdog.timer"):
        assert (active / f"{t}.active").exists(), t
        (active / f"{t}.active").unlink()                       # 셋 다 멈춘 것으로
    off = w.home / ".watchdog" / "timers-off.json"
    off.write_text(json.dumps({"off": ["issue-remind", "watchdog"]}), encoding="utf-8")   # 엔진은 기록에 있어도 무시된다
    n = len(w.log("systemctl.log"))
    r = w.run(*args, stdin="\ny\n", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    started = [c for c in w.log("systemctl.log")[n:] if c.startswith("--user start ")]
    assert "--user start issue-remind.timer" not in started
    assert "--user start backup-state.timer" in started and "--user start watchdog.timer" in started
    assert "issue-remind.timer — 화면에서 꺼 둔 타이머라 시작하지 않았다" in r.stdout


def test_install_no_claude_plugin_copies_without_registering(tmp_path, stub):
    w = World(tmp_path, stub, claude=False)
    r = w.run(*BASIC, "--webhook-file", str(w.hook_file))
    assert r.returncode != 0 and "--no-claude-plugin" in r.stderr     # claude 가 없으면 전제에서 멈춘다
    r = w.run_ok(*BASIC, "--no-claude-plugin", "--webhook-file", str(w.hook_file))
    assert (w.dst / "claude-plugin" / ".claude-plugin" / "plugin.json").exists()
    assert "claude 명령이 없다" not in r.stdout + r.stderr           # 등록 갈래를 걷어 냈다


def test_install_loads_existing_deploy_fences():
    """install 이 싣는 울타리 이름마다 deploy-console 에 표식이 한 쌍 있다(이름이 바뀌면 여기서 선다)."""
    src = open(INSTALL, encoding="utf-8").read()
    names = set(re.findall(r"\b(?:load_fence|run_fence) ([a-z][a-z-]*)", src))
    names |= set(re.findall(r"run_fence claude-plugin ([a-z-]+)", src))
    assert {"deploy-files", "static-assets", "diff-report-list", "residue-scan", "web-swap", "plugins-copy",
            "diff-report-copy", "path-files-list", "path-files-copy", "core-copy", "residue-rm", "watchdog-link", "claude-plugin",
            "plugin-register"} <= names
    lines = [s.strip() for s in open(DEPLOY, encoding="utf-8").read().splitlines()]
    for n in names:
        for kind in (">>>", "<<<"):
            hits = [s for s in lines if s == f"# {kind} {n}" or s.startswith(f"# {kind} {n} ")]
            assert len(hits) == 1, (n, kind, hits)
    # 사용자 전용 울타리는 싣지 않는다
    for n in ("site-install", "deploy-dst", "unit-check", "unit-reload", "root-gate", "shell-assets-gate"):
        assert n not in names


def test_install_core_copy_fence_has_no_docs_status():
    """팀 설치는 `docs/.status.json` 을 안 만든다(이슈 #1621 결정) — 상태 파일 쓰기는 core-copy 울타리 밖이다.
    install 이 싣는 울타리 안에 `docs-status` 가 끼면 팀 설치에도 파일이 생긴다."""
    depth, inside = 0, []
    for ln in open(DEPLOY, encoding="utf-8").read().splitlines():
        s = ln.strip()
        if s.startswith("# >>> "):
            depth += 1
        elif s.startswith("# <<< "):
            depth -= 1
        elif depth and ("docs-status" in ln or ".status.json" in ln):
            inside.append(ln)
    assert depth == 0 and inside == []
    assert "docs-status" not in open(INSTALL, encoding="utf-8").read()


# ── 리뷰 반영(머지 전 리뷰) ──────────────────────────────────────────

# 발행 트리에서 테스트·계획·증적은 install 이 쓰지 않는다 — 클론 흉내에서 뺀다(복사 시간만 든다).
_CLONE_SKIP = shutil.ignore_patterns("evidence", "plans", "specs", "tests", "__pycache__", ".pytest_cache",
                                     "node_modules", "served", ".run",
                                     ".claude", ".worktrees")      # 원래 체크아웃 안 다른 세션의 워크트리(이슈 #20536)


def test_install_clone_at_default_deploy_dir_drafts_elsewhere(tmp_path, stub):
    """발행 레포 이름이 배포 자리 이름과 같다 — 홈에서 그냥 clone 하면 클론이 초안의 배포 자리다.
    초안은 ~/.local/share/ 아래로 잡고 한 줄로 말하며, 클론은 그대로 남는다."""
    w = World(tmp_path, stub)
    clone = w.home / DEPLOY_NAME
    shutil.copytree(HERE, clone, symlinks=True, ignore=_CLONE_SKIP)
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), install=clone / "bin" / "install")
    alt = "~/.local/share/" + DEPLOY_NAME
    assert f"이 클론({clone})과 겹쳐 {alt} 로 잡았다" in r.stdout, r.stdout
    import tomllib
    site = tomllib.loads((w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8"))
    assert site["paths"]["deploy_dir"] == alt
    dst = w.home / ".local" / "share" / DEPLOY_NAME
    assert os.access(dst / "bin" / "watchdog", os.X_OK)
    assert os.readlink(w.home / ".local" / "bin" / "watchdog") == str(dst / "bin" / "watchdog")
    # 클론은 원본 그대로다(배포가 지우지 않았다)
    assert (clone / "bin" / "install").exists() and (clone / "bin" / "deploy-console").exists()
    # 다시 돌려도 같은 초안 — 덮지 않고 「초안과 같다」
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), install=clone / "bin" / "install")
    assert "이미 있다(초안과 같다)" in r.stdout and "  이미 같다 — 건드리지 않았다" in r.stdout


def test_install_refuses_colliding_site_deploy_dir_before_writing(tmp_path, stub):
    """있는 site.toml 의 배포 자리가 클론 자체면 토큰·웹훅을 쓰기 전에 멈춘다(HOME 이 그대로다)."""
    w = World(tmp_path, stub)
    os.symlink(HERE, w.home / DEPLOY_NAME)          # 홈 아래 그 자리 = 이 원본(실제 자리로 잰다)
    (w.home / ".watchdog").mkdir(mode=0o755)        # 권한도 고치지 않아야 한다
    site = w.home / ".watchdog" / "site.toml"
    site.write_text('[notify]\nsinks = ["discord"]\n\n[paths]\ndeploy_dir = "~/' + DEPLOY_NAME + '"\n',
                    encoding="utf-8")
    before = _snapshot(w.home, skip=None)
    for extra in ((), ("--dry-run",)):
        r = w.run(*extra, *BASIC, "--webhook-file", str(w.hook_file))
        assert r.returncode != 0
        assert "자체다" in r.stderr and "아무것도 쓰지 않았다" in r.stderr and "deploy_dir" in r.stderr, r.stderr
        assert _snapshot(w.home, skip=None) == before
    assert w.log("claude.log") == []


def test_install_dry_run_without_webhook_prints_every_step(tmp_path, stub):
    """빈 HOME·웹훅 없음 — dry-run 은 「여기서 묻거나 멈춘다」를 찍고 5~8단계를 이어 찍는다. 아무것도 안 쓴다."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    for args, says in ((("--dry-run", *BASIC), "--yes 라 묻지 않는다"),
                       (("--dry-run", "--no-systemd", "--name", "x"), "URL 을 묻고")):
        r = w.run_ok(*args)
        assert "웹훅이 없다" in r.stdout and says in r.stdout, r.stdout
        for step in ("5 배포 사본", "6 유닛", "7 watchdog 명령", "8 확인", "아무것도 쓰지 않았다"):
            assert step in r.stdout, step
        assert _snapshot(w.home, skip=None) == {}
    assert w.log("claude.log") == [] and _Stub.posts == []


def test_install_restarts_console_after_site_edit(tmp_path, stub):
    """site.toml 만 고치고 다시 돌려도 콘솔을 다시 띄운다 — 플러그인·발송처는 콘솔이 뜰 때 읽는다."""
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env = w.env(WATCHDOG_OPS=stub)
    args = ("--name", "시험", "--webhook-file", str(w.hook_file))
    w.run_ok(*args, stdin="\ny\n", env=env)
    site = w.home / ".watchdog" / "site.toml"
    stamp = w.home / ".watchdog" / ".site.installed"
    digest = lambda: hashlib.sha256(site.read_bytes()).hexdigest()   # noqa: E731
    assert stamp.read_text() == digest() + "\n" and stat.S_IMODE(os.stat(stamp).st_mode) == 0o600
    # 고치지 않고 다시 — 재기동하지 않는다
    n = len(w.log("systemctl.log"))
    r = w.run_ok(*args, stdin="\ny\n", env=env)
    assert "재기동하지 않았다" in r.stdout and not any("restart" in c for c in w.log("systemctl.log")[n:])
    # site.toml 만 고치고 다시 — 재기동한다, 기록은 새 해시로
    with open(site, "a", encoding="utf-8") as f:
        f.write("# 손으로 고쳤다\n")
    n = len(w.log("systemctl.log"))
    r = w.run_ok(*args, stdin="\ny\n", env=env)
    assert "지난 설치가 남긴 기록과 다르다" in r.stdout
    assert "--user restart console.service" in w.log("systemctl.log")[n:]
    assert stamp.read_text() == digest() + "\n"


def test_install_refuses_on_user_machine(tmp_path, stub):
    """[paths] cli_bin 을 적은 site.toml 은 사용자 머신의 것이다 — 아무것도 쓰지 않고 deploy-console 로 보낸다."""
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir(mode=0o700)
    (w.home / ".watchdog" / "site.toml").write_text(
        '[paths]\ndeploy_dir = "~/wd-deploy"\ncli_bin = "~/somewhere/bin"\n', encoding="utf-8")
    before = _snapshot(w.home, skip=None)
    for extra in ((), ("--dry-run",)):
        r = w.run(*extra, *BASIC, "--webhook-file", str(w.hook_file))
        assert r.returncode != 0
        assert "사용자 머신 — bin/deploy-console 을 써라" in r.stderr, r.stderr
        assert _snapshot(w.home, skip=None) == before
    assert w.log("claude.log") == []


def test_install_rejects_malformed_existing_webhook_without_printing_it(tmp_path, stub):
    """이미 있는 웹훅 파일도 --webhook-file·입력과 같은 꼴 검사를 거친다. 틀리면 멈추고 값을 찍지 않는다."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir(mode=0o700)
    hook = w.home / ".watchdog" / "discord-webhook"
    hook.write_text("discord.example/api/webhooks/1/SECRET-xyz\n", encoding="utf-8")
    hook.chmod(0o600)
    for extra in ((), ("--dry-run",)):
        r = w.run(*extra, *BASIC)
        assert r.returncode != 0 and "http(s) 주소가 아니다" in r.stderr, r.stderr
        assert "SECRET-xyz" not in r.stdout + r.stderr
    assert not w.dst.exists() and _Stub.posts == []


def test_install_webhook_from_input(tmp_path, stub):
    """입력으로 받은 웹훅 — 꼴이 틀리면 값을 찍지 않고 멈추고, 맞으면 「깔았다(600)」."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    args = ("--no-systemd", "--name", "시험")
    r = w.run(*args, stdin="\nnot-a-url-SECRET-abc\n")
    assert r.returncode != 0 and "http(s) 주소 한 줄이 아니다(입력" in r.stderr, r.stderr
    assert "SECRET-abc" not in r.stdout + r.stderr and not w.dst.exists()
    r = w.run_ok(*args, stdin="\n" + w.hook_url + "\ny\n")
    assert "  깔았다(600)" in r.stdout and "도착 확인" in r.stdout and len(_Stub.posts) == 1
    assert (w.home / ".watchdog" / "discord-webhook").read_text().strip() == w.hook_url
    assert w.hook_url not in r.stdout + r.stderr


def test_install_warns_until_skip_permissions_accepted(tmp_path, stub):
    """관제소는 세션을 `--dangerously-skip-permissions` 로 띄운다. 그 경고를 수락하지 않은 claude 는 발사를 거절해
    배치가 10분마다 실패 알림을 냈다(#1123 파일럿 VM). 설치는 수락 여부를 1단계에서 보고 안내만 한다(대신 켜지 않는다)."""
    w = World(tmp_path, stub)
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert "claude --dangerously-skip-permissions" in r.stdout
    settings = w.home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert "claude --dangerously-skip-permissions" in r.stdout
    settings.write_text(json.dumps({"skipDangerousModePermissionPrompt": True}), encoding="utf-8")
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert "dangerously-skip-permissions" not in r.stdout
    assert json.loads(settings.read_text("utf-8")) == {"skipDangerousModePermissionPrompt": True}


def test_install_points_launch_at_registered_repo(tmp_path, stub):
    """세션은 등록한 저장소에서 뜬다(이슈 #1155 Task 10) — 설치는 폴백 폴더(옛 `dispatch.UNATTENDED_CWD`)를 재지 않고
    등록·묶기 안내 한 줄만 낸다. 폴더 신뢰는 `watchdog repo bind <체크아웃>` 이 묶을 때 잰다(`repos.trusted`)."""
    w = World(tmp_path, stub)
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    lines = [ln for ln in r.stdout.splitlines() if "세션은 등록한 저장소에서 뜬다" in ln]
    assert len(lines) == 1, r.stdout
    assert "watchdog repo add" in lines[0] and "watchdog repo bind <체크아웃>" in lines[0]
    assert "폴더 신뢰" in lines[0]
    assert "를 아직 신뢰하지 않는다" not in r.stdout and "가 없다 — 이대로는 세션 발사가" not in r.stdout
    src = open(INSTALL, encoding="utf-8").read()
    assert "dispatch.py" not in src and "UNATTENDED_CWD" not in src, "설치가 폴백 상수를 다시 읽는다"


# ── 판 D(이슈 #2294) — 판·팀 서버·연결 토큰·개인 번호대·team check→join·install.json ──────────

TEAM_TOKEN = "wdc_" + "A" * 43       # 판 B 의 꼴 — `wdc_` + token_urlsafe(32)(43자)


def _closed_port():
    """아무도 듣지 않는 루프백 포트 — 연결이 곧바로 거절된다(`team_fixture.closed_port` 와 같다)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _team_args(w, url, token=TEAM_TOKEN):
    tok = w.root / "team-token.txt"           # HOME 밖 — 설치가 ~/.watchdog/team-token 으로 옮긴다
    tok.write_text(token + "\n", encoding="utf-8")
    return (*BASIC, "--webhook-file", str(w.hook_file), "--team-url", url, "--team-token-file", str(tok))


def _db(home):
    return sqlite3.connect(str(home / ".watchdog" / "tracker.db"))


def _next_issue(home):
    c = _db(home)
    try:
        r = c.execute("SELECT seq FROM sqlite_sequence WHERE name='issue'").fetchone()
    finally:
        c.close()
    return (r[0] if r else 0) + 1


@pytest.fixture(scope="module")
def team_installed(tmp_path_factory, stub):
    """팀 서버 주소(닫힌 루프백 포트)와 연결 토큰 파일로 같은 HOME 에 두 번 깐다."""
    w = World(tmp_path_factory.mktemp("team"), stub)
    w.url = f"http://127.0.0.1:{_closed_port()}"
    args = _team_args(w, w.url + "/")         # 끝 `/` 는 걷는다
    w.first = w.run_ok(*args)
    w.snap1 = _snapshot(w.home)
    w.second = w.run_ok(*args)
    w.snap2 = _snapshot(w.home)
    return w


def test_install_team_url_and_token_file(team_installed):
    w = team_installed
    site = tomllib.loads((w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8"))
    assert site["team"]["url"] == w.url
    tok = w.home / ".watchdog" / "team-token"
    assert stat.S_IMODE(os.stat(tok).st_mode) == 0o600
    assert tok.read_text(encoding="utf-8") == TEAM_TOKEN + "\n"
    assert f"4-1 팀 서버 {w.url}\n" in w.first.stdout
    assert "  --team-token-file 에서 깔았다(600)" in w.first.stdout.split("4-2 연결 토큰")[1].split("4-3")[0]
    for out in w.outputs:
        assert TEAM_TOKEN not in out


def test_install_team_twice_is_identical(team_installed):
    w = team_installed
    assert w.snap1 == w.snap2, sorted(set(w.snap1.items()) ^ set(w.snap2.items()))[:10]
    assert ".watchdog/install.json" in w.snap2 and ".watchdog/team-token" in w.snap2
    step42 = w.second.stdout.split("4-2 연결 토큰")[1].split("4-3")[0]
    assert "이미 같은 토큰이다 — 그대로 둔다" in step42         # --team-token-file 을 다시 줬다 — 같으면 그대로
    assert "다음 번호를 올렸다(다음 이슈 번호 20001, 옛 행은 그대로)" in w.first.stdout
    assert "이미 올라가 있다(다음 이슈 번호 20001)" in w.second.stdout
    assert "— 이미 같다" in w.second.stdout.split("9 기록")[1]


def test_install_team_unreachable_ends_zero_without_join(team_installed):
    w = team_installed
    out = w.first.stdout
    assert "8 팀 서버 확인" in out and "서버에 닿지 못했다" in out
    assert "  주소와 망을 확인하고 watchdog team check\n" in out
    assert "  고친 뒤: watchdog team check && watchdog team join\n" in out
    assert "합류:" not in out and "이미 합류" not in out
    c = _db(w.home)
    try:
        assert c.execute("SELECT COUNT(*) FROM setting WHERE key='team.ranges'").fetchone()[0] == 0
    finally:
        c.close()


def test_install_rejects_malformed_team_token_without_printing(tmp_path, stub):
    w = World(tmp_path, stub)
    r = w.run(*_team_args(w, f"http://127.0.0.1:{_closed_port()}", token="wdc_short"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "연결 토큰 꼴이 아니다(--team-token-file, 값은 찍지 않는다)" in r.stderr
    assert "wdc_short" not in r.stdout + r.stderr
    assert not (w.home / ".watchdog" / "team-token").exists()


def test_install_team_token_file_replaces_existing_token(tmp_path, stub):
    """토큰 파일이 이미 있어도 --team-token-file 을 주면 바꾼다(같은 꼴 검사·600·값은 찍지 않는다). 주지 않으면
    있는 파일을 그대로 둔다."""
    w = World(tmp_path, stub)
    url = f"http://127.0.0.1:{_closed_port()}"
    w.run_ok(*_team_args(w, url))
    tok = w.home / ".watchdog" / "team-token"
    new_token = "wdc_" + "B" * 43
    r = w.run_ok(*_team_args(w, url, token=new_token))
    step42 = r.stdout.split("4-2 연결 토큰")[1].split("4-3")[0]
    assert "  이미 있었다 — --team-token-file 의 토큰으로 바꿨다(600)\n" in step42, step42
    assert tok.read_text(encoding="utf-8") == new_token + "\n"
    assert stat.S_IMODE(os.stat(tok).st_mode) == 0o600
    r = w.run(*_team_args(w, url, token="wdc_short"))                 # 꼴이 틀리면 멈추고 있는 토큰은 그대로
    assert r.returncode == 1 and "연결 토큰 꼴이 아니다(--team-token-file, 값은 찍지 않는다)" in r.stderr
    assert tok.read_text(encoding="utf-8") == new_token + "\n"
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--team-url", url)
    assert "  이미 있다(600) — 그대로 둔다" in r.stdout.split("4-2 연결 토큰")[1].split("4-3")[0]
    assert tok.read_text(encoding="utf-8") == new_token + "\n"
    for out in w.outputs:
        assert TEAM_TOKEN not in out and new_token not in out


def test_install_rejects_bad_team_url(tmp_path, stub):
    w = World(tmp_path, stub)
    for bad in ("http://team.example", "ftp://x", "team.example", "https://"):
        r = w.run(*_team_args(w, bad))
        assert r.returncode == 1 and "https:// 로 시작한다" in r.stderr, (bad, r.stderr)
        assert not (w.home / ".watchdog" / "team-token").exists()


def test_install_no_team_skips_team_steps(tmp_path, stub):
    w = World(tmp_path, stub)
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--no-team")
    assert "4-1 팀 서버 — 건너뜀(개인으로만 쓴다)" in r.stdout
    assert "4-2 연결 토큰" not in r.stdout and "8 팀 서버 확인" not in r.stdout
    assert "4-3 개인 번호대" in r.stdout and _next_issue(w.home) == 20001
    assert not (w.home / ".watchdog" / "team-token").exists()
    text = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    assert "\n# [team]\n" in text and "team" not in tomllib.loads(text)


def test_install_existing_site_without_team_appends_url(tmp_path, stub):
    """개인으로 깔았다가 --team-url 로 합류 — [team] 절이 없으면 끝에 두 줄을 덧붙이고 나머지 줄은 그대로다(이슈 #20187)."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--no-team")
    site = w.home / ".watchdog" / "site.toml"
    before = site.read_text(encoding="utf-8")
    url = f"http://127.0.0.1:{_closed_port()}"
    r = w.run_ok(*_team_args(w, url), "--dry-run")
    assert f"  (dry-run) [team] url 을 덧붙인다: {url}\n" in r.stdout, r.stdout
    assert site.read_text(encoding="utf-8") == before
    r = w.run_ok(*_team_args(w, url))
    assert f"  [team] url 을 덧붙였다: {url}\n" in r.stdout, r.stdout
    assert "덧붙이지 못했다" not in r.stdout
    after = site.read_text(encoding="utf-8")
    assert after.startswith(before) and after[len(before):] == f'\n[team]\nurl = "{url}"\n'
    assert tomllib.loads(after)["team"] == {"url": url}
    r = w.run_ok(*_team_args(w, url))   # 두 번째는 덧붙이지 않는다
    assert "덧붙" not in r.stdout and site.read_text(encoding="utf-8") == after


def test_install_existing_empty_team_table_prints_lines(tmp_path, stub):
    """[team] 절은 있는데 url 이 없으면 사람이 고친 자리라 손대지 않고 넣을 두 줄만 찍는다."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--no-team")
    site = w.home / ".watchdog" / "site.toml"
    site.write_text(site.read_text(encoding="utf-8") + "\n[team]\n", encoding="utf-8")
    before = site.read_text(encoding="utf-8")
    url = f"http://127.0.0.1:{_closed_port()}"
    r = w.run_ok(*_team_args(w, url))
    assert "[team] url 이 없다 — 덧붙이지 못했다" in r.stdout, r.stdout
    assert "    [team]\n" in r.stdout and f'    url = "{url}"\n' in r.stdout
    assert site.read_text(encoding="utf-8") == before


def test_install_team_url_changes_existing_site_url_with_notice(tmp_path, stub):
    """있는 site.toml 의 [team] url 과 다른 --team-url — 그 한 줄을 바꾸고 「팀 서버 주소를 바꾼다: <옛> → <새>」 를
    찍는다(판 5 결함 8). `--team-token-file` 이 있는 토큰을 바꾸는 것과 같은 꼴이다 — 전에는 4-1 만 새 주소를 찍고
    파일은 옛 주소라 8단계 `team check` 가 옛 서버로 갔다. 같은 주소면 아무 줄도 없고, dry-run 은 쓰지 않는다."""
    w = World(tmp_path, stub)
    a = f"http://127.0.0.1:{_closed_port()}"
    b = f"http://127.0.0.1:{_closed_port()}"
    w.run_ok(*_team_args(w, a))
    site = w.home / ".watchdog" / "site.toml"
    before = site.read_text(encoding="utf-8")

    r = w.run_ok("--dry-run", *_team_args(w, b))
    assert f"  (dry-run) 팀 서버 주소를 바꾼다: {a} → {b}\n" in r.stdout, r.stdout
    assert site.read_text(encoding="utf-8") == before

    r = w.run_ok(*_team_args(w, b + "/"))                              # 끝 `/` 는 걷고 견준다
    assert f"  팀 서버 주소를 바꾼다: {a} → {b}\n" in r.stdout, r.stdout
    after = site.read_text(encoding="utf-8")
    assert after == before.replace(f'url = "{a}"', f'url = "{b}"')      # 그 한 줄만 바뀐다
    assert stat.S_IMODE(os.stat(site).st_mode) == 0o600
    step8 = r.stdout.split("8 팀 서버 확인")[1]
    assert b in step8 and a not in step8                               # team check 가 새 주소로 간다

    r = w.run_ok(*_team_args(w, b))
    assert "팀 서버 주소를 바꾼다" not in r.stdout
    assert site.read_text(encoding="utf-8") == after


def _set_team(home, key, value):
    c = _db(home)
    try:
        c.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, '2026-12-05T10:00:00')"
                  " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        c.commit()
    finally:
        c.close()


def test_install_team_url_keeps_url_while_joined(tmp_path, stub):
    """합류한 콘솔(떠나지 않은)은 다른 --team-url 로 [team] url 을 바꾸지 않는다 — 한 줄 안내만 찍고 옛 주소로 이어
    간다(판 5 리뷰). 다른 팀 서버로 바꾸면 번호대·커서가 옛 서버 것이라 사본이 엉킨다. 떠난 뒤(`team.state='left'`)면
    바꾼다."""
    w = World(tmp_path, stub)
    a = f"http://127.0.0.1:{_closed_port()}"
    b = f"http://127.0.0.1:{_closed_port()}"
    w.run_ok(*_team_args(w, a))
    _set_team(w.home, "team.ranges", json.dumps({"issue": [101, 20000]}))
    site = w.home / ".watchdog" / "site.toml"
    before = site.read_text(encoding="utf-8")
    refuse = f"  합류한 팀이 있다 — 주소를 바꾸려면 watchdog team leave 뒤 다시 설치하라(지금 {a}, 받은 {b})\n"

    r = w.run_ok("--dry-run", *_team_args(w, b))
    assert refuse in r.stdout and "팀 서버 주소를 바꾼다" not in r.stdout, r.stdout
    r = w.run_ok(*_team_args(w, b))
    assert refuse in r.stdout and "팀 서버 주소를 바꾼다" not in r.stdout, r.stdout
    assert site.read_text(encoding="utf-8") == before
    step8 = r.stdout.split("8 팀 서버 확인")[1]
    assert a in step8 and b not in step8                               # team check 는 옛 주소로 간다

    _set_team(w.home, "team.state", "left")
    r = w.run_ok(*_team_args(w, b))
    assert f"  팀 서버 주소를 바꾼다: {a} → {b}\n" in r.stdout and "합류한 팀이 있다" not in r.stdout, r.stdout
    assert site.read_text(encoding="utf-8") == before.replace(f'url = "{a}"', f'url = "{b}"')


def test_install_asks_team_url_and_token_then_update_does_not_ask(tmp_path, stub):
    """--yes 없이 — 주소와 토큰을 묻는다(토큰은 화면에 안 보이고 찍지 않는다). 다시 돌릴 때(갱신) 주소는 있는
    site.toml 의 [team] url 이라 묻지 않는다 — 물었다면 「y」를 주소로 받아 멈췄을 것이다."""
    w = World(tmp_path, stub)
    url = f"http://127.0.0.1:{_closed_port()}"
    args = ("--no-systemd", "--name", "시험")
    r = w.run_ok(*args, stdin=f"{url}\n{w.hook_url}\n{TEAM_TOKEN}\ny\n")
    assert f"4-1 팀 서버 {url}\n" in r.stdout and "  깔았다(600)" in r.stdout.split("4-2 연결 토큰")[1]
    assert (w.home / ".watchdog" / "team-token").read_text(encoding="utf-8") == TEAM_TOKEN + "\n"
    assert TEAM_TOKEN not in r.stdout + r.stderr
    r = w.run_ok(*args, stdin="y\n")
    assert f"4-1 팀 서버 {url}\n" in r.stdout and "8 팀 서버 확인" in r.stdout


def test_install_reserves_personal_ids_new_db(installed):
    assert _next_issue(installed.home) == 20001
    assert "이미 올라가 있다(다음 이슈 번호 20001)" in installed.second.stdout


def test_install_reserves_personal_ids_old_db(tmp_path, stub):
    w = World(tmp_path, stub)
    (w.home / ".watchdog").mkdir(mode=0o700)
    db = w.home / ".watchdog" / "tracker.db"
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import tracker; c = tracker.connect()\n"
            "for _ in range(3): tracker.create(c, '옛 일', size='S')\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    subprocess.run([sys.executable, "-c", code, HERE], check=True, timeout=60,
                   env={**env, "HOME": str(w.home), "WATCHDOG_TRACKER_DB": str(db)})
    assert _next_issue(w.home) == 4
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    assert "다음 번호를 올렸다(다음 이슈 번호 20001, 옛 행은 그대로)" in r.stdout
    assert _next_issue(w.home) == 20001
    c = _db(w.home)
    try:
        rows = c.execute("SELECT id, title FROM issue ORDER BY id").fetchall()
    finally:
        c.close()
    assert rows == [(1, "옛 일"), (2, "옛 일"), (3, "옛 일")]


def test_install_dry_run_prints_new_steps_writes_nothing(tmp_path, stub):
    w = World(tmp_path, stub)
    tok = w.root / "team-token.txt"
    tok.write_text(TEAM_TOKEN + "\n", encoding="utf-8")
    r = w.run_ok("--dry-run", "--yes", "--no-systemd", "--webhook-file", str(w.hook_file),
                 "--team-url", "https://t.example", "--team-token-file", str(tok))
    for s in ("0 버전 ", "4-1 팀 서버 https://t.example", "4-2 연결 토큰", "4-3 개인 번호대", "9 기록",
              "watchdog team check → 통과하면 watchdog team join(이미 합류면 건너뛴다)",
              'url = "https://t.example"'):
        assert s in r.stdout, s
    assert TEAM_TOKEN not in r.stdout + r.stderr
    assert _snapshot(w.home, skip=None) == {}, "dry-run 이 HOME 에 썼다"


def test_install_release_line_reads_clone_and_deploy(tmp_path, stub):
    w = World(tmp_path, stub)
    clone = tmp_path / "clone"
    shutil.copytree(HERE, clone, symlinks=True, ignore=_CLONE_SKIP)
    rel = {"number": 5, "compat": 1, "source": "0" * 40, "published": "2026-12-05"}
    (clone / "release.json").write_text(json.dumps(rel), encoding="utf-8")
    args = (*BASIC, "--webhook-file", str(w.hook_file))
    r = w.run_ok(*args, install=clone / "bin" / "install")
    assert "0 버전 r5(호환 1) (처음 설치)" in r.stdout, r.stdout
    assert "옛 판으로 내린다" not in r.stdout
    data = json.loads((w.home / ".watchdog" / "install.json").read_text(encoding="utf-8"))
    assert data["src"] == str(clone) and data["release"] == "1.5"
    (clone / "release.json").write_text(json.dumps({**rel, "number": 3}), encoding="utf-8")
    r = w.run_ok(*args, install=clone / "bin" / "install")
    assert "0 버전 r3(호환 1) (지난 설치 r5)" in r.stdout and "  옛 버전으로 내린다 — 이어 간다" in r.stdout
    assert json.loads((w.home / ".watchdog" / "install.json").read_text(encoding="utf-8"))["release"] == "1.3"


def test_install_finishes_when_test_notification_fails(tmp_path, stub):
    """웹훅에 닿지 못해도(사내망·잘못 친 주소) 설치는 끝까지 가 `install.json` 을 쓰고 0 으로 끝난다 — 옛 판은
    8단계 `notify --test` 에서 죽었다(이슈 #20089 발견 #1). 무엇을 확인하고 어떤 명령으로 다시 보낼지 경고 한 줄,
    도착 질문은 건너뛴다. 웹훅 **파일이 없을 때** 4단계에서 멈추는 것은 그대로다(`test_install_refuses_without_webhook`)."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    w.hook_file.write_text("http://127.0.0.1:9/api/webhooks/192.0.2.1/secret-dead\n", encoding="utf-8")
    r = w.run("--no-systemd", "--name", "시험", "--email", "t@example.com",
              "--webhook-file", str(w.hook_file), stdin="")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (w.home / ".watchdog" / "install.json").exists(), "웹훅 실패로 9단계 기록을 안 썼다"
    out = r.stdout + r.stderr
    assert "경고: 시험 알림을 못 보냈다" in out and "설치는 이어 간다" in out and "watchdog notify --test" in out, out
    assert "도착했나요" not in out, "보내지 못했는데 도착을 물었다"
    assert "secret-dead" not in out, "웹훅 URL 이 출력에 나왔다"
    assert _Stub.posts == []


def test_install_json_written_once(installed):
    p = installed.home / ".watchdog" / "install.json"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["src"] == HERE and data["release"] == f"1.{release.number(HERE)}"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", data["at"])
    assert f"9 기록 {p}\n" in installed.first.stdout and f"9 기록 {p} — 이미 같다" in installed.second.stdout


def test_install_prints_claude_version(installed):
    line = [ln for ln in installed.first.stdout.splitlines() if ln.startswith("  python3 ")]
    assert len(line) == 1 and "claude 버전 2.1.999 (Claude Code)" in line[0], line


def test_install_hints_cross_session_inbound(tmp_path, stub):
    w = World(tmp_path, stub)
    hint = '"crossSessionInbound": "accept" 를 넣어라'
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert hint in r.stdout
    settings = w.home / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"crossSessionInbound": "accept"}), encoding="utf-8")
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert hint not in r.stdout
    assert json.loads(settings.read_text("utf-8")) == {"crossSessionInbound": "accept"}


def test_install_joins_live_server_then_already_joined(tmp_path, stub):
    srv = ServerProc(tmp_path / "s")
    try:
        root = tmp_path / "w"
        root.mkdir()
        w = World(root, stub)
        args = _team_args(w, srv.url, token=srv.tokens["alice"])
        r = w.run_ok(*args)
        assert f"합류: 서버 {srv.url}, 나 alice" in r.stdout, r.stdout
        assert "이미 합류" not in r.stdout
        r = w.run_ok(*args)
        assert "  이미 합류 — watchdog team status 로 본다" in r.stdout, r.stdout
        assert "합류: 서버" not in r.stdout
        assert srv.tokens["alice"] not in "".join(w.outputs)
    finally:
        srv.close()


class _UpgradeMe(http.server.BaseHTTPRequestHandler):
    """`GET /api/v1/me` 에 판 폭 밖(`version.ok` 거짓)으로 답하는 팀 서버 흉내 — `me` 는 판 문 밖이라 200 이다."""

    def do_GET(self):  # noqa: N802
        if self.path != "/api/v1/me":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps({"login": "alice", "name": "Alice", "epoch": "e0", "head": 0, "ranges": [],
                           "version": {"ok": False, "server": "5.40", "min": 3, "console": "1.0"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Watchdog-Server-Version", "5.40")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_install_team_upgrade_hint_names_server_version(tmp_path, stub):
    """team check 가 「갱신 필요」면 8단계 안내가 서버 판을 채운다 — `?` 가 아니라 teamver 가 남긴 `team.link` 에서."""
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _UpgradeMe)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        w = World(tmp_path, stub)
        r = w.run_ok(*_team_args(w, f"http://127.0.0.1:{srv.server_address[1]}"))
    finally:
        srv.shutdown()
    out = r.stdout.split("8 팀 서버 확인")[1]
    assert "갱신 필요" in out, out
    assert f"  이 클론이 호환 1(r{release.number(HERE)}), 서버가 호환 5(r40)다 — git pull 뒤 다시\n" in out, out
    assert "?" not in out.split("갱신 필요")[1], out
    assert "  고친 뒤: watchdog team check && watchdog team join\n" in out
    assert "합류:" not in out


# ── 갱신 `--update`(이슈 #20311) — 「지금 업데이트」가 공개 클론에서 `git pull --ff-only && bin/install --update` ──────

UPDATE_REFUSE = "지난 설치(install.json)가 없다 — 처음 설치는 bin/install 로"


def test_install_update_refuses_without_install_json(tmp_path, stub):
    """지난 설치가 없으면 아무것도 쓰기 전에 거절한다 — 묻지 않는 채로 처음 설치를 반쯤 까지 않게."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    for extra in ((), ("--dry-run",), ("--no-systemd", "--webhook-file", str(w.hook_file))):
        r = w.run("--update", *extra, stdin="y\n")
        assert r.returncode == 2, r.stdout + r.stderr
        assert r.stderr.strip() == UPDATE_REFUSE, r.stderr
        assert r.stdout == "", r.stdout                       # 1단계도 찍지 않았다
        assert _snapshot(w.home, skip=None) == {}, "거절했는데 HOME 에 썼다"
    assert w.log("claude.log") == [] and w.log("systemctl.log") == [] and _Stub.posts == []


def test_install_update_asks_nothing_and_sends_no_test_notification(tmp_path, stub):
    """`--update` 는 묻지 않는다 — 표준입력의 「n」을 하나라도 읽었다면(팀 주소·연결 토큰·도착 질문) 0 이 아니게 끝났을
    것이다. 시험 알림을 보내지 않고, 사이트 설정·웹훅·팀 주소·연결 토큰을 그대로 둔다(HOME 이 첫 설치 뒤와 같다)."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    url = f"http://127.0.0.1:{_closed_port()}"
    w.run_ok(*_team_args(w, url))
    assert len(_Stub.posts) == 1
    before = _snapshot(w.home)
    site_before = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    r = w.run_ok("--update", "--no-systemd", stdin="n\nn\nn\nn\n")
    assert len(_Stub.posts) == 1, "--update 가 시험 알림을 보냈다"
    assert "  --update — 시험 알림은 보내지 않는다\n" in r.stdout and "도착 확인" not in r.stdout
    assert "--yes — 도착 질문은 건너뛴다" not in r.stdout
    assert f"4-1 팀 서버 {url}\n" in r.stdout                                # 팀 주소는 site.toml 의 것
    assert "이미 있다(600) — 그대로 둔다" in r.stdout.split("4-2 연결 토큰")[1].split("4-3")[0]
    assert "  이미 있다(600)\n" in r.stdout.split("4 웹훅")[1].split("4-1")[0]
    assert (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8") == site_before
    assert (w.home / ".watchdog" / "discord-webhook").read_text(encoding="utf-8").strip() == w.hook_url
    assert (w.home / ".watchdog" / "team-token").read_text(encoding="utf-8") == TEAM_TOKEN + "\n"
    assert _snapshot(w.home) == before, sorted(set(before.items()) ^ set(_snapshot(w.home).items()))[:10]
    assert "  이미 같다 — 건드리지 않았다" in r.stdout                          # 바뀐 단계만 쓴다
    assert r.stdout.splitlines()[-2] == "설치 끝 — 갱신은 git pull --ff-only 뒤 bin/install --update"
    # 설치 끝 안내(이슈 #20434 판 4) — 설치 중에는 세션을 띄우지 않고 한 줄로 알려 주기만 한다
    assert r.stdout.splitlines()[-1] == "이미 쓰는 내 도구가 있으면 watchdog connect <도구 폴더> 로 잇는다(설정 화면 「내 도구 잇기」도 같다)"
    # dry-run 도 시험 알림을 보내겠다고 적지 않는다
    r = w.run_ok("--update", "--dry-run", "--no-systemd", stdin="n\n")
    assert "  (dry-run) 시험 알림은 보내지 않는다(--update)\n" in r.stdout and "notify --test" not in r.stdout


def test_install_update_without_webhook_stops_without_asking(tmp_path, stub):
    """지난 설치가 있어도 웹훅 파일이 없으면 묻지 않고 멈춘다 — 빈 값으로 채우지 않는다."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    (w.home / ".watchdog" / "discord-webhook").unlink()
    r = w.run("--update", "--no-systemd", stdin=w.hook_url + "\n")
    assert r.returncode == 1 and "웹훅이 없다" in r.stderr, r.stderr
    assert not (w.home / ".watchdog" / "discord-webhook").exists(), "--update 가 웹훅을 입력으로 받았다"


def test_install_update_reuses_first_install_flags(tmp_path, stub):
    """`--update` 는 처음 설치의 `--no-systemd`·`--no-claude-plugin` 을 install.json 의 flags 에서 다시 쓴다 — 「지금 업데이트」
    실행기는 깃발 없이 `bin/install --update` 만 부른다(#20311 리뷰). 깃발 없이 다시 깔면 flags 가 빠진다."""
    _Stub.posts.clear()
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--no-claude-plugin", "--webhook-file", str(w.hook_file))
    rec = json.loads((w.home / ".watchdog" / "install.json").read_text(encoding="utf-8"))
    assert rec["flags"] == ["no-systemd", "no-claude-plugin"]
    before = _snapshot(w.home)
    r = w.run_ok("--update", stdin="n\n")
    assert "복사만 한다(--no-claude-plugin" in r.stdout, r.stdout
    assert w.log("systemctl.log") == [] and w.log("claude.log") == []
    assert _snapshot(w.home) == before                       # flags 가 같으니 install.json 도 그대로
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))     # --no-claude-plugin 없이 다시 깐다
    rec = json.loads((w.home / ".watchdog" / "install.json").read_text(encoding="utf-8"))
    assert rec["flags"] == ["no-systemd"]


def test_install_update_marker_only_before_console_restart(tmp_path, stub):
    """콘솔을 다시 켤 때만, 재시작 바로 앞에 `UPDATE-STEP restart` 한 줄 — 바뀐 것이 없어 재기동하지 않으면 찍지 않는다."""
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env = w.env(WATCHDOG_OPS=stub)
    r = w.run_ok("--name", "시험", "--webhook-file", str(w.hook_file), stdin="\ny\n", env=env)
    lines = r.stdout.splitlines()
    assert lines.count("UPDATE-STEP restart") == 1
    assert lines[lines.index("UPDATE-STEP restart") + 1] == "  console.service 를 (재)기동했다"
    # 바뀐 것이 없다 — 재기동도 표식도 없다
    n = len(w.log("systemctl.log"))
    r = w.run_ok("--update", stdin="n\n", env=env)
    assert "재기동하지 않았다" in r.stdout and "UPDATE-STEP" not in r.stdout
    assert not any("restart" in c for c in w.log("systemctl.log")[n:])
    # site.toml 을 고쳤다 — 재기동하고 그 앞에 표식
    with open(w.home / ".watchdog" / "site.toml", "a", encoding="utf-8") as f:
        f.write("# 손으로 고쳤다\n")
    n = len(w.log("systemctl.log"))
    r = w.run_ok("--update", stdin="n\n", env=env)
    lines = r.stdout.splitlines()
    assert lines.count("UPDATE-STEP restart") == 1
    assert lines[lines.index("UPDATE-STEP restart") + 1] == "  console.service 를 (재)기동했다"
    assert "--user restart console.service" in w.log("systemctl.log")[n:]


def test_install_and_deploy_marker_sits_right_before_first_console_restart():
    """정적 그물 — 두 명령 모두 표식 줄이 한 번뿐이고 콘솔 재시작 줄 바로 윗줄이다(되돌리기의 재시작 앞에는 없다)."""
    for path, restart in ((INSTALL, 'systemctl --user restart "$console_unit"'),
                          (DEPLOY, 'systemctl --user restart "${SERVICES[@]}"')):
        lines = [ln.strip() for ln in open(path, encoding="utf-8").read().splitlines()]
        marks = [i for i, ln in enumerate(lines) if ln.startswith('echo "UPDATE-STEP restart"')]
        assert len(marks) == 1, (path, marks)
        first_restart = next(i for i, ln in enumerate(lines) if ln == restart)
        assert marks[0] == first_restart - 1, (path, marks[0], first_restart)


def test_install_help_lists_update():
    r = subprocess.run(["bash", INSTALL, "--help"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "[--update]" in r.stdout, r.stdout
