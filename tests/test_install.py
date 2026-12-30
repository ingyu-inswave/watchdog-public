"""팀 설치 `bin/install`(이슈 #1108, 5단계 판 D) — 임시 HOME 에서 실제로 돌린다.

install 은 원본 트리(이 워크트리)를 그대로 원본으로 쓰고, 쓰는 자리는 모두 임시 HOME 아래다(`~/.watchdog`,
배포 사본, `~/.local/bin`, `~/.config/systemd/user`). 바깥과 닿는 셋은 가짜로 막는다.

- `claude` — PATH 앞의 가짜가 argv 를 로그에 적고 마켓·플러그인 목록을 상태 파일에서 답한다.
- `systemctl` — PATH 앞의 가짜. 기본은 무엇이든 실패(불리면 안 되는 자리에서 불렸는지 드러난다),
  systemd 시험에서는 상태를 파일에 들고 답한다.
- `sudo`·`tc` — PATH 앞의 가짜(8-1 최대 속도). 가짜 sudo 는 아무것도 실행하지 않고 argv 를 적은 뒤, 상태 자리에 `sudo.ok` 가
  있을 때만 0 이다. 관리자 유닛을 찾는 자리는 `WD_NETMAX_ROOT` 로 임시 자리에 둔다(이 머신에 깔린 유닛을 읽지 않게).
- Discord — 웹훅을 127.0.0.1 의 작은 HTTP 서버로 돌린다. 같은 서버가 관제소 주소(`WATCHDOG_OPS`)로도 서서
  `/` → `/issues` 302 와 200 을 낸다.

물려받은 `WATCHDOG_*`·`OPS_SVC_*` 는 지운다(루트 conftest 가 세운 값 포함) — install 이 쓴 site.toml 을 읽어야 한다.
"""
import hashlib
import http.server
import json
import os
import pty
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import tomllib

import installjoin
import pytest
import release
import runtime_paths
import team_server
from team_server import ServerProc

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(HERE, "bin", "install")
DEPLOY = os.path.join(HERE, "bin", "deploy-console")
DEPLOY_NAME = "watch" + "dog"          # 배포 사본 자리(초안의 deploy_dir) — 리터럴 그물 때문에 이어 짓는다

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "claude.env"), "a") as f:      # 설치가 자식에게 물려준 환경변수 — 비밀값이 없어야 한다
    f.write(json.dumps(dict(os.environ)) + "\n")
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


# 가짜 sudo — 진짜 sudo 를 부르는 일이 없게 모든 세계에 놓는다.
FAKE_SUDO = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE_STATE/sudo.log"
[ -e "$FAKE_STATE/sudo.ok" ] && exit 0
echo "sudo: a password is required" >&2
exit 1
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
        for name, body in (("sudo", FAKE_SUDO), ("tc", "#!/bin/sh\nexit 1\n")):
            (fbin / name).write_text(body, encoding="utf-8")
            (fbin / name).chmod(0o755)
        self.netroot = root / "netroot"
        self.path = str(fbin) + os.pathsep + _path_without("claude")
        self.hook_url = f"{stub}/api/webhooks/192.0.2.1/secret-{os.urandom(4).hex()}"
        self.hook_file = root / "hook.txt"
        self.hook_file.write_text(self.hook_url + "\n", encoding="utf-8")
        self.stub = stub
        self.install = INSTALL            # 이 세계가 돌리는 설치 파일 — 공개 클론에서 도는 시험은 그 클론의 것으로 바꾼다
        self.outputs = []
        self.secrets = []                 # 어떤 실행의 출력에도 나오면 안 되는 값(설치 코드·연결 토큰) — `run` 이 본다

    @property
    def dst(self):
        return self.home / DEPLOY_NAME

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("WATCHDOG_", "OPS_SVC_", "XDG_", "CLAUDE_", "PLAYWRIGHT_"))}
        env.update(HOME=str(self.home), PATH=self.path, FAKE_STATE=str(self.state), WD_NETMAX_ROOT=str(self.netroot))
        env.update(extra)
        return env

    def run(self, *args, stdin="", env=None, install=None, tty=False):
        """`tty` 면 표준 입력을 가짜 터미널로 주고 `stdin` 의 줄을 미리 쳐 둔다."""
        install = install or self.install
        env = dict(env or self.env())
        if str(install) == INSTALL:
            # 이 트리가 클론인 자리에서는 팀 갈래의 갱신이 `git fetch origin` 을 부른다 — 진짜 공개 저장소에 닿지 않게 origin 을 없는 자리로
            env.setdefault("GIT_CONFIG_COUNT", "1")
            env.setdefault("GIT_CONFIG_KEY_0", "remote.origin.url")
            env.setdefault("GIT_CONFIG_VALUE_0", str(self.root / "no-origin"))
        fds = pty.openpty() if tty else ()
        try:
            if fds:
                os.write(fds[0], stdin.encode())
            r = subprocess.run(["bash", str(install), *args], env=env, cwd=str(self.root), capture_output=True,
                               text=True, timeout=240, **({"stdin": fds[1]} if fds else {"input": stdin}))
        finally:
            for fd in fds:
                os.close(fd)
        self.outputs.append(r.stdout + r.stderr)
        for v in self.secrets:
            assert v not in r.stdout + r.stderr, "비밀값이 출력에 나왔다"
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


def _site_with_issue_start(w, value):
    root = w.home / ".watchdog"
    root.mkdir(mode=0o700)
    (root / "site.toml").write_text(f'[instance]\nissue_start = {value}\n[paths]\ndeploy_dir = "~/{DEPLOY_NAME}"\n',
                                    encoding="utf-8")


@pytest.mark.parametrize("value", ["100", '"40001"', "true"])
@pytest.mark.parametrize("dry", [(), ("--dry-run",)])
def test_install_refuses_a_bad_issue_start_before_writing(tmp_path, stub, value, dry):
    """틀린 `[instance] issue_start` 는 까닭 한 줄로 거절하고 아무것도 안 쓴다 — 파이썬 역추적을 보이지 않는다(이슈 #20637)."""
    w = World(tmp_path, stub)
    _site_with_issue_start(w, value)
    before = _snapshot(w.home, skip=None)
    r = w.run(*dry, *BASIC, "--webhook-file", str(w.hook_file))
    assert r.returncode != 0
    assert "issue_start 는 20001 이상의 정수여야 한다" in r.stderr and "아무것도 쓰지 않았다" in r.stderr
    assert "Traceback" not in r.stdout + r.stderr
    assert _snapshot(w.home, skip=None) == before


def test_install_dry_run_says_the_issue_start_it_will_use(tmp_path, stub):
    w = World(tmp_path, stub)
    _site_with_issue_start(w, 40001)
    r = w.run_ok("--dry-run", *BASIC, "--webhook-file", str(w.hook_file))
    assert "다음 이슈 번호 40001" in r.stdout and "20001" not in r.stdout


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
    r = w.run(*args, stdin="y\n", env=env)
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
    r = w.run(*args, stdin="n\n", env=env)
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
    r = w.run("--name", "시험", "--webhook-file", str(w.hook_file), stdin="y\n", env=env)
    assert r.returncode != 0 and "200 으로 답하지 않는다" in r.stderr and "503" in r.stderr
    assert 2 <= len(w.log("curl.log")) <= 6              # 옛 고리는 30번 물었다


def test_install_update_does_not_restart_a_timer_turned_off_on_screen(tmp_path, stub):
    """8단계 스스로 고침 시작이 끈 기록(`~/.watchdog/timers-off.json`)을 지킨다 — 「지금 업데이트」가 화면에서 끈 타이머를 되살리지 않는다."""
    w = World(tmp_path, stub, systemctl=FAKE_SYSTEMCTL_LIVE)
    env = w.env(WATCHDOG_OPS=stub)
    args = ("--name", "시험", "--webhook-file", str(w.hook_file))
    w.run_ok(*args, stdin="y\n", env=env)
    active = w.state / "units"
    for t in ("issue-remind.timer", "backup-state.timer", "watchdog.timer"):
        assert (active / f"{t}.active").exists(), t
        (active / f"{t}.active").unlink()                       # 셋 다 멈춘 것으로
    off = w.home / ".watchdog" / "timers-off.json"
    off.write_text(json.dumps({"off": ["issue-remind", "watchdog"]}), encoding="utf-8")   # 엔진은 기록에 있어도 무시된다
    n = len(w.log("systemctl.log"))
    r = w.run(*args, stdin="y\n", env=env)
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
            "diff-report-copy", "path-files-list", "path-files-copy", "core-copy", "residue-rm", "pycache-rm", "watchdog-link", "claude-plugin",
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
    w.run_ok(*args, stdin="y\n", env=env)
    site = w.home / ".watchdog" / "site.toml"
    stamp = w.home / ".watchdog" / ".site.installed"
    digest = lambda: hashlib.sha256(site.read_bytes()).hexdigest()   # noqa: E731
    assert stamp.read_text() == digest() + "\n" and stat.S_IMODE(os.stat(stamp).st_mode) == 0o600
    # 고치지 않고 다시 — 재기동하지 않는다
    n = len(w.log("systemctl.log"))
    r = w.run_ok(*args, stdin="y\n", env=env)
    assert "재기동하지 않았다" in r.stdout and not any("restart" in c for c in w.log("systemctl.log")[n:])
    # site.toml 만 고치고 다시 — 재기동한다, 기록은 새 해시로
    with open(site, "a", encoding="utf-8") as f:
        f.write("# 손으로 고쳤다\n")
    n = len(w.log("systemctl.log"))
    r = w.run_ok(*args, stdin="y\n", env=env)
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
    r = w.run(*args, stdin="not-a-url-SECRET-abc\n")
    assert r.returncode != 0 and "http(s) 주소 한 줄이 아니다(입력" in r.stderr, r.stderr
    assert "SECRET-abc" not in r.stdout + r.stderr and not w.dst.exists()
    r = w.run_ok(*args, stdin=w.hook_url + "\ny\n")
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


# ── 팀 연결 `--join`(이슈 #20573)과 개인 번호대·install.json(이슈 #2294 판 D) ──────────

TEAM_TOKEN = "wdc_" + "A" * 43       # 연결 토큰의 꼴 — `wdc_` + token_urlsafe(32)(43자)
BAD_FLAG = "팀에 들려면 포털의 「관제소 설치」에서 명령을 받는다"
_MAKE_CODE = """
import sys
sys.path.insert(0, sys.argv[1])
from server import db, install_srv
conn = db.connect()
uid = conn.execute("SELECT id FROM user WHERE github_login='alice'").fetchone()[0]
print(install_srv.create(conn, uid, "이 PC"))
"""


def _closed_port():
    """아무도 듣지 않는 루프백 포트 — 연결이 곧바로 거절된다(`team_fixture.closed_port` 와 같다)."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _code(srv):
    """포털이 alice 에게 만들어 주는 설치 코드 하나."""
    p = subprocess.run([sys.executable, "-I", "-c", _MAKE_CODE, HERE], capture_output=True, text=True, env=srv._env(),
                       timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _last(r):
    """터미널의 마지막 줄 — 실패는 표준오류, 성공은 표준출력."""
    return (r.stderr if r.returncode else r.stdout).rstrip("\n").splitlines()[-1]


def _line(name, **kw):
    return installjoin.LINES[name].format(**kw)


def _record(w):
    return json.loads((w.home / ".watchdog" / "install.json").read_text(encoding="utf-8"))


def _site(w):
    return tomllib.loads((w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8"))


def _setting(home, key):
    c = _db(home)
    try:
        r = c.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    finally:
        c.close()
    return r[0] if r else None


def _set_team(home, key, value):
    c = _db(home)
    try:
        c.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, '2026-12-05T10:00:00')"
                  " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        c.commit()
    finally:
        c.close()


def _as_team(w, url, joined=True, channel="team"):
    """깔린 관제소를 서버 없이 팀 설치로 꾸민다 — 주소·토큰·갈래·합류 표식. `channel=None` 이면 칸이 없는 옛 기록이다."""
    root = w.home / ".watchdog"
    with open(root / "site.toml", "a", encoding="utf-8") as f:
        f.write(f'\n[team]\nurl = "{url}"\n')
    (root / "team-token").write_text(TEAM_TOKEN + "\n", encoding="utf-8")
    (root / "team-token").chmod(0o600)
    rec = _record(w)
    rec.pop("channel")
    if channel:
        rec["channel"] = channel
    (root / "install.json").write_text(json.dumps(rec), encoding="utf-8")
    if joined:
        _set_team(w.home, "team.ranges", json.dumps({"issue": [101, 20000]}))
    w.secrets.append(TEAM_TOKEN)


# 팀 갈래의 갱신이 만들고 고쳐 쓰는 업데이트 화면의 확인 기록(`update/` — 확인 시각이 매번 바뀐다) — 같은 HOME 비교에서 빼는 것은 이것과 추적 DB 뿐이다
_CHECK_SKIP = re.compile(r"^\.watchdog/(tracker\.db|update($|/))")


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
def team_srv(tmp_path_factory):
    srv = ServerProc(tmp_path_factory.mktemp("srv"))
    yield srv
    srv.close()


@pytest.fixture(scope="module")
def team_installed(tmp_path_factory, stub, team_srv):
    """포털이 준 명령을 같은 HOME 에 두 번 친다 — 둘째는 코드가 이미 탔고 이미 합류한 콘솔이다."""
    w = World(tmp_path_factory.mktemp("team"), stub)
    code = _code(team_srv)
    w.secrets.append(code)
    args = (*BASIC, "--webhook-file", str(w.hook_file), "--join", team_srv.url + "/", "--code", code)   # 끝 `/` 는 걷는다
    # 부모 셸이 같은 이름을 내보내 둔 자리에서도 코드가 자식에게 새지 않아야 한다
    env = w.env(JOIN_CODE="x", WD_INSTALL_CODE="x")
    w.first = w.run_ok(*args, env=env)
    w.token = (w.home / ".watchdog" / "team-token").read_text(encoding="utf-8").strip()
    assert w.token not in w.outputs[0]
    w.secrets.append(w.token)
    w.snap1 = _snapshot(w.home)
    w.second = w.run_ok(*args, env=env)
    w.snap2 = _snapshot(w.home)
    return w


def test_install_join_ends_joined(team_installed, team_srv):
    w = team_installed
    assert _site(w)["team"] == {"url": team_srv.url}
    assert stat.S_IMODE(os.stat(w.home / ".watchdog" / "team-token").st_mode) == 0o600
    out = w.first.stdout
    assert out.index("1 전제\n") < out.index("\n0 버전") < out.index("\n0-1 팀 연결\n") < out.index("\n2 ")
    assert f"4-1 팀 서버 {team_srv.url}\n" in out
    assert "  이미 있다(600) — 그대로 둔다" in out.split("4-2 연결 토큰")[1].split("\n4-3 ")[0]
    assert f"합류: 서버 {team_srv.url}, 나 alice" in out.split("8 팀 서버 확인")[1]
    assert _last(w.first) == _line("joined", login="alice", release=release.number(HERE))
    assert _record(w)["channel"] == "team"
    assert _setting(w.home, "team.state") == "ok"
    c = team_srv.db()                                       # 포털의 「이어짐」 — 새 토큰의 첫 받기가 닿았다
    try:
        assert c.execute("SELECT COUNT(*) FROM install_code WHERE joined_at<>''").fetchone()[0] == 1
    finally:
        c.close()


def test_install_join_twice_is_identical(team_installed):
    w = team_installed
    assert w.snap1 == w.snap2, sorted(set(w.snap1.items()) ^ set(w.snap2.items()))[:10]
    out = w.second.stdout
    assert "저장된 연결 토큰으로 이어 간다" in out              # 탄 코드가 남아 있어도 같은 명령이 통한다
    step8 = out.split("8 팀 서버 확인")[1]
    assert "순번" in step8 and "다시 합류" in step8              # 이미 합류여도 check 와 join 을 둘 다 부른다
    assert "— 이미 같다" in out.split("9 기록")[1]
    assert _last(w.second) == _last(w.first)


def test_install_join_code_never_reaches_other_children(team_installed):
    """설치 코드는 `installjoin.py` 에게만 환경변수로 간다 — 뒤 단계의 자식(여기서는 claude)은 못 본다."""
    w = team_installed
    envs = [json.loads(x) for x in (w.state / "claude.env").read_text(encoding="utf-8").splitlines()]
    assert len(envs) > 2
    for e in envs:
        assert not {"JOIN_CODE", "WD_INSTALL_CODE", "WD_INSTALL_RESTARTED"} & set(e)
        assert not any(v in x for v in w.secrets for x in e.values())


def test_install_update_after_leave_does_not_rejoin(tmp_path, stub, team_srv):
    """떠난 관제소를 갱신해도 다시 합류하지 않는다 — 옛 8단계는 갱신마다 `team join` 을 불렀다(이슈 #20573). 갈래는 공개다."""
    w = World(tmp_path, stub)
    code = _code(team_srv)
    w.secrets.append(code)
    args = (*BASIC, "--webhook-file", str(w.hook_file), "--join", team_srv.url, "--code", code)
    w.run_ok(*args)
    p = subprocess.run([str(w.dst / "bin" / "watchdog"), "team", "leave", "--yes"], env=w.env(), capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    assert _setting(w.home, "team.state") == "left" and _record(w)["channel"] == "public"
    before = _snapshot(w.home)
    for args2 in (("--update", "--no-systemd"), (*BASIC,)):
        r = w.run_ok(*args2)
        assert "4-1 팀 서버 — 건너뜀(개인으로만 쓴다)" in r.stdout and "8 팀 서버 확인" not in r.stdout
        assert "합류" not in r.stdout
        assert _setting(w.home, "team.state") == "left" and _record(w)["channel"] == "public"
    assert _snapshot(w.home) == before
    r = w.run_ok(*args)                                      # 다시 들어오는 길은 --join 뿐이다
    assert _last(r).startswith("팀에 이어졌다 — alice")
    assert _setting(w.home, "team.state") == "ok" and _record(w)["channel"] == "team"


def test_install_join_failure_keeps_record_and_same_command_goes_on(tmp_path, stub, team_srv):
    """합류만 실패 — 콘솔은 깔리고 9 기록(갈래 team)까지 남긴 뒤 마지막 줄 「실패: 깔렸지만 …」과 1. 고치고 같은 명령이면 이어진다."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    assert _record(w)["channel"] == "public"
    site = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    c = _db(w.home)                                          # 서버 번호대(101~)에 든 개인 이슈 — 합류 검사가 거절한다
    c.execute("INSERT INTO issue(id, title, state, created, updated) VALUES(150, '옛 일', 'done', '2026-12-01T00:00:00',"
              " '2026-12-01T00:00:00')")
    c.commit()
    c.close()
    code = _code(team_srv)
    w.secrets.append(code)
    args = (*BASIC, "--join", team_srv.url, "--code", code)
    r = w.run(*args)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "어긋난 것:" in r.stdout and "9 기록" in r.stdout and "설치 끝" not in r.stdout
    assert _last(r) == "실패: " + _line("not_joined", fix=installjoin.FIX["refused"])
    assert _record(w)["channel"] == "team" and _setting(w.home, "team.ranges") is None
    # 개인 설정의 다른 줄은 그대로고 주소 두 줄만 붙었다
    assert (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8") == site + f'\n[team]\nurl = "{team_srv.url}"\n'
    # `--join` 이 아닌 실행은 합류를 부르지 않고 길만 말하며 0 으로 끝난다
    r = w.run_ok("--update", "--no-systemd")
    assert f"  아직 팀에 이어지지 않았다 — bin/install --join {team_srv.url}\n" in r.stdout
    assert "합류하지 않았다" not in r.stdout and _record(w)["channel"] == "team"
    c = _db(w.home)
    c.execute("DELETE FROM issue WHERE id=150")
    c.commit()
    c.close()
    assert _last(w.run_ok(*args)).startswith("팀에 이어졌다 — alice")


def test_install_join_stops_before_writing(tmp_path, stub):
    """서버에 안 닿거나 주소 꼴이 틀리면 아무것도 쓰지 않는다 — 마지막 줄은 `installjoin` 이 찍은 하나뿐이다."""
    w = World(tmp_path, stub)
    code = "wdi_" + "C" * 43
    w.secrets.append(code)
    url = f"http://127.0.0.1:{_closed_port()}"
    r = w.run(*BASIC, "--webhook-file", str(w.hook_file), "--join", url, "--code", code)
    assert r.returncode == 1 and _last(r).startswith(f"실패: 팀 서버에 닿지 못했다 — {url}("), r.stderr
    assert r.stderr.count("실패:") == 1 and "\n2 " not in r.stdout
    for bad in ("http://team.example", "team.example", "https://"):
        r = w.run(*BASIC, "--webhook-file", str(w.hook_file), "--join", bad, "--code", code)
        assert r.returncode == 2 and "https:// 로 시작한다" in _last(r), (bad, r.stderr)
    assert _snapshot(w.home, skip=None) == {}


def test_install_join_refuses_while_joined_elsewhere(tmp_path, stub, team_srv):
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    old = f"http://127.0.0.1:{_closed_port()}"
    _as_team(w, old)
    before = _snapshot(w.home, skip=None)
    r = w.run(*BASIC, "--join", team_srv.url)
    assert r.returncode == 1 and "다른 팀에 합류한 관제소다" in _last(r) and old in _last(r), r.stderr
    assert _snapshot(w.home, skip=None) == before


def test_install_team_flags(tmp_path, stub):
    """걷은 깃발은 값이 있든 없든 2 와 포털 안내, `--code` 는 `--join` 과만, `--join` 은 `--update` 와 못 쓴다. 값은 안 찍는다."""
    w = World(tmp_path, stub)
    code = "wdi_" + "C" * 43
    w.secrets += [code, TEAM_TOKEN]
    for args in (("--team-url",), ("--team-url", "https://t.example"), ("--team-url=https://t.example",),
                 ("--team-token-file",), ("--team-token-file", "/x"), ("--yes", "--team-token-file=/x")):
        r = w.run(*args)
        assert r.returncode == 2 and BAD_FLAG in r.stderr and r.stdout == "", (args, r.stderr)
    for args, why in ((("--code", code), "--join <팀 서버 주소> 와 함께"),
                      (("--join", "https://t.example", "--update"), "함께 못 쓴다"),
                      (("--join",), "--join <팀 서버 주소>"), (("--join", ""), "--join <팀 서버 주소>"),
                      (("--join", "https://t.example", "--code"), "--join <팀 서버 주소>"),
                      (("--join", "https://t.example", f"--code={code}"), "모르는 인자: --code\n"),
                      (("--join", "https://t.example", code), "모르는 인자: wdi_…\n")):
        r = w.run(*args)
        assert r.returncode == 2 and why in r.stderr and r.stdout == "", (args, r.stderr)
    assert _snapshot(w.home, skip=None) == {}


def test_install_no_team_is_accepted_and_does_nothing(tmp_path, stub):
    w = World(tmp_path, stub)
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), "--no-team")
    assert "4-1 팀 서버 — 건너뜀(개인으로만 쓴다)" in r.stdout
    assert "0-1 팀 연결" not in r.stdout and "4-2 연결 토큰" not in r.stdout and "8 팀 서버 확인" not in r.stdout
    assert "4-3 개인 번호대" in r.stdout and _next_issue(w.home) == 20001
    assert not (w.home / ".watchdog" / "team-token").exists() and _record(w)["channel"] == "public"
    text = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    assert "\n# [team]\n" in text and "「관제소 설치」" in text.split("\n# [team]\n")[1] and "team" not in tomllib.loads(text)
    snap = _snapshot(w.home)
    r = w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))      # 깃발이 없어도 같은 결과다
    assert _snapshot(w.home) == snap


def test_install_does_not_ask_for_team(tmp_path, stub):
    """--yes 없이 — 묻는 것은 웹훅과 도착 여부 둘뿐이다. 팀 주소나 토큰을 물었다면 답이 밀려 웹훅 꼴 검사에서 멈췄다."""
    w = World(tmp_path, stub)
    r = w.run_ok("--no-systemd", "--name", "시험", stdin=f"{w.hook_url}\ny\n")
    assert "도착 확인" in r.stdout and "team" not in _site(w)


def test_install_join_asks_webhook_like_the_portal_command(tmp_path, stub, team_srv):
    """포털 명령에는 --yes 도 --webhook-file 도 없다 — 웹훅을 비우면 멈추고, 같은 명령을 다시 쳐 붙여 넣으면 이어진다."""
    w = World(tmp_path, stub)
    code = _code(team_srv)
    w.secrets.append(code)
    args = ("--no-systemd", "--join", team_srv.url, "--code", code)
    r = w.run(*args, stdin="\n")
    assert r.returncode == 1 and _last(r).startswith("실패: 웹훅을 받지 못했다 — "), r.stderr
    assert not w.dst.exists() and (w.home / ".watchdog" / "team-token").exists()
    r = w.run_ok(*args, stdin=f"{w.hook_url}\ny\n")
    assert _last(r).startswith("팀에 이어졌다 — alice")


def test_install_team_channel_from_old_record_and_server_down(tmp_path, stub):
    """갈래 칸이 없는 옛 기록 + 합류한 콘솔 = 팀 갈래. 서버가 멈춘 날의 갱신은 0 으로 끝나고 칸이 채워진다."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    url = f"http://127.0.0.1:{_closed_port()}"
    _as_team(w, url, channel=None)
    r = w.run_ok("--update", "--no-systemd")
    step8 = r.stdout.split("8 팀 서버 확인")[1]
    assert "서버에 닿지 못했다" in step8 and "  주소와 망을 확인하고 watchdog team check\n" in step8
    assert "아직 팀에 이어지지" not in step8 and "합류" not in step8
    assert _record(w)["channel"] == "team"
    assert "설치 끝 — 갱신은 bin/install --update(클론을 팀 버전으로 맞춘다)\n" in r.stdout      # #20574: 팀 갈래의 갱신도 --update 하나다
    assert "0-1 팀 버전" in r.stdout and "팀 서버에 닿지 못했다" in r.stdout.split("0-1 팀 버전")[1].split("\n2 ")[0]


def test_install_refuses_clone_shared_with_other_channel(tmp_path, stub):
    """같은 클론을 쓰는 다른 갈래의 벌이 있으면 쓰기 전에 거절한다(rc 2)."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))                      # 기본 벌 — 공개 갈래
    before = _snapshot(w.home, skip=None)
    root = w.home / ".watchdog-two"
    args = ("--no-systemd", "--yes", "--webhook-file", str(w.hook_file), "--instance", "two")
    env = w.env(WATCHDOG_HOME=str(root))
    r = w.run(*args, "--join", f"http://127.0.0.1:{_closed_port()}", env=env)
    assert r.returncode == 2 and "클론을 나눠 쓰지 않는다" in r.stderr and "0-1 팀" not in r.stdout, r.stdout + r.stderr
    assert _snapshot(w.home, skip=None) == before and not root.exists()
    w.run_ok("--dry-run", *args, env=env)                                      # 같은 갈래(공개)끼리는 나눠 써도 된다


def test_install_update_continues_for_installs_already_sharing_a_clone(tmp_path, stub):
    """갈래를 적기 전부터 한 클론을 나눠 쓰던 두 벌(하나만 팀에 합류) — 거절하면 둘 다 갱신이 끊기므로 알리고 잇는다."""
    w = World(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    root = w.home / ".watchdog-two"
    env = w.env(WATCHDOG_HOME=str(root))
    w.run_ok("--no-systemd", "--yes", "--webhook-file", str(w.hook_file), "--instance", "two", env=env)
    _as_team(w, f"http://127.0.0.1:{_closed_port()}", channel=None)
    for e in (w.env(), env):
        r = w.run_ok("--update", "--no-systemd", env=e)
        assert "주의: 같은 클론" in r.stderr


def test_install_join_reuses_first_install_flags(tmp_path, stub, team_srv):
    """설치 끝이 안내하는 갱신 명령(`--join <주소>`)에는 깃발이 없다 — 지난 설치의 깃발을 다시 쓴다."""
    w = World(tmp_path, stub)
    code = _code(team_srv)
    w.secrets.append(code)
    w.run_ok(*BASIC, "--no-claude-plugin", "--webhook-file", str(w.hook_file), "--join", team_srv.url, "--code", code)
    r = w.run_ok("--yes", "--join", team_srv.url)
    assert "복사만 한다(--no-claude-plugin" in r.stdout, r.stdout
    assert w.log("systemctl.log") == [] and _record(w)["flags"] == ["no-systemd", "no-claude-plugin"]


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


def test_install_dry_run_prints_new_steps_writes_nothing(tmp_path, stub, team_srv):
    w = World(tmp_path, stub)
    code = _code(team_srv)
    w.secrets.append(code)
    args = ("--yes", "--no-systemd", "--webhook-file", str(w.hook_file), "--join", team_srv.url, "--code", code)
    r = w.run_ok("--dry-run", *args)
    for s in ("0 버전 ", "0-1 팀 연결", "(dry-run) 설치 코드를 연결 토큰으로 바꿔", f"4-1 팀 서버 {team_srv.url}", "4-2 연결 토큰",
              "4-3 개인 번호대", "9 기록", '"channel": "team"', "watchdog team check → watchdog team join",
              f'url = "{team_srv.url}"'):
        assert s in r.stdout, s
    assert _snapshot(w.home, skip=None) == {}, "dry-run 이 HOME 에 썼다"
    r = w.run_ok(*args)                                       # 코드가 안 탔다 — 그대로 통한다
    assert "설치 코드를 연결 토큰으로 바꿔" in r.stdout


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
    assert data["src"] == HERE and data["release"] == f"1.{release.number(HERE)}" and data["channel"] == "public"
    assert installed.second.stdout.splitlines()[-2] == "설치 끝 — 갱신은 git pull --ff-only 뒤 bin/install --update"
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


class _UpgradeMe(http.server.BaseHTTPRequestHandler):
    """`GET /api/v1/me` 에 판 폭 밖(`version.ok` 거짓)으로 답하는 팀 서버 흉내 — `me` 는 판 문 밖이라 200 이다."""
    VERSION = "5.40"

    def do_GET(self):  # noqa: N802
        if self.path != "/api/v1/me":
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps({"login": "alice", "name": "Alice", "epoch": "e0", "head": 0, "ranges": [],
                           "version": {"ok": False, "server": self.VERSION, "min": 3, "console": "1.0"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Watchdog-Server-Version", self.VERSION)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_install_team_upgrade_hint_names_server_version(tmp_path, stub, public_repo):
    """team check 가 「갱신 필요」면 8단계 안내가 서버 버전을 채운다 — `?` 가 아니라 teamver 가 남긴 `team.link` 에서.
    서버가 말한 팀 버전(r2)이 이 클론과 같아 0-1 은 옮길 것이 없다(#20574 — 클론은 로컬 공개 저장소의 것이다)."""
    _UpgradeMe.VERSION = "5.2"
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _UpgradeMe)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        w, _clone = _clone_world(tmp_path, stub, public_repo, 2)
        _as_team(w, url)
        r = w.run_ok("--update", "--no-systemd")
    finally:
        srv.shutdown()
        srv.server_close()
        _UpgradeMe.VERSION = "5.40"
    out = r.stdout.split("8 팀 서버 확인")[1]
    assert "갱신 필요" in out, out
    assert (f"  이 클론이 호환 1(r2), 서버가 호환 5(r2)다 — 팀 버전으로 맞추려면: bin/install --join {url}\n"
            in out), out
    assert "?" not in out.split("갱신 필요")[1], out
    assert "합류:" not in out


# ── 클론을 옮긴 뒤 새 파일로 다시 시작(이슈 #20573) ───────────────────

_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}

# r3 의 bin/install — 다른 버전임이 분명한 짧은 파일. 받은 인자와 환경변수를 그대로 찍고 7 로 끝난다.
FAKE_R3 = r'''#!/usr/bin/env bash
# r3 의 설치(--join 을 안다)
echo "R3 인자 $#개"
printf 'R3 인자=[%s]\n' "$@"
env | sed 's/^/R3 환경 /'
read -r line && echo "R3 입력=$line"
exit 7
'''


def _git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env={**env, **_GIT_ENV}, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope="module")
def public_repo(tmp_path_factory):
    """이 트리를 r1·r2 로, 설치만 `FAKE_R3` 로 바꾼 것을 r3 으로 발행한 공개 저장소."""
    pub = tmp_path_factory.mktemp("pub") / "public"
    shutil.copytree(HERE, pub, symlinks=True, ignore=lambda d, names: {*_CLONE_SKIP(d, names), *({".git"} & set(names))})
    _git(pub, "init", "-q", "-b", "main")
    for n in (1, 2, 3):
        (pub / "release.json").write_text(json.dumps({"number": n, "compat": release.compat(), "source": "0" * 40,
                                                      "published": "2026-12-21"}), encoding="utf-8")
        if n == 3:
            (pub / "bin" / "install").write_text(FAKE_R3, encoding="utf-8")
        _git(pub, "add", "-A", "-f")
        _git(pub, "commit", "-q", "-m", f"r{n}")
        _git(pub, "tag", f"r{n}")
    return pub


def _moving(tmp_path, stub, pub, monkeypatch, release_no):
    """r1 에 선 클론과, 발행본 r<release_no> 클론에서 도는 진짜 팀 서버 → `(World, 클론, 서버, 코드)`."""
    for name, n in (("clone", 1), ("server", release_no)):
        _git(tmp_path, "-c", "advice.detachedHead=false", "clone", "-q", "--branch", f"r{n}", str(pub), str(tmp_path / name))
    monkeypatch.setattr(team_server, "SERVER_BIN", str(tmp_path / "server" / "bin" / "watchdog-server"))
    srv = ServerProc(tmp_path / "s")
    try:
        w = World(tmp_path, stub)
        code = _code(srv)
    except BaseException:
        srv.close()
        raise
    w.secrets.append(code)
    return w, tmp_path / "clone", srv, code


def test_install_restarts_from_the_moved_file(tmp_path, stub, public_repo, monkeypatch):
    """옮긴 뒤에는 옛 파일에서 한 줄도 더 돌지 않고 새 파일이 이어받는다 — 인자는 `--code` 만 빼고 그대로, 입력도 그대로다."""
    w, clone, srv, code = _moving(tmp_path, stub, public_repo, monkeypatch, 3)
    try:
        env = w.env(WATCHDOG_HOME=str(w.home / ".watchdog-two"), TMPDIR=str(tmp_path / "t"))
        (tmp_path / "t").mkdir()
        # 이름 값이 `--code` 여도 그 이름은 남아야 한다(인자 자리로 가르지 글자로 지우지 않는다)
        r = w.run("--no-systemd", "--name", "--code", "--join", srv.url, "--code", code, "--email", "a b@example.com",
                  "--instance", "two", install=clone / "bin" / "install", env=env, stdin="남은 입력\n")
    finally:
        srv.close()
    assert r.returncode == 7, r.stdout + r.stderr
    head, tail = r.stdout.split("  옮긴 버전의 설치로 다시 시작한다\n")
    assert "0 버전 r1(" in head and "클론을 r3 으로 옮겼다(전: r1)" in head
    lines = tail.splitlines()
    assert all(x.startswith("R3 ") for x in lines), "새 파일 뒤에 옛 파일이 더 돌았다: " + tail
    got = [x[len("R3 인자=["):-1] for x in lines if x.startswith("R3 인자=[")]
    assert got == ["--no-systemd", "--name", "--code", "--join", srv.url, "--email", "a b@example.com", "--instance", "two"]
    assert "R3 환경 WD_INSTALL_RESTARTED=1" in lines and "R3 입력=남은 입력" in lines
    assert f"R3 환경 WATCHDOG_HOME={w.home / '.watchdog-two'}" in lines
    assert not any("WD_INSTALL_CODE" in x or "JOIN_CODE" in x for x in lines)
    assert _git(clone, "rev-parse", "HEAD") == _git(public_repo, "rev-parse", "r3")
    assert list((tmp_path / "t").iterdir()) == [], "다시 시작하며 임시 출력 파일을 남겼다"


def test_install_moves_to_team_release_and_joins(tmp_path, stub, public_repo, monkeypatch):
    """공개로 깐 관제소가 다른 클론에서 팀 명령을 친다 — 클론을 팀 버전으로 옮기고 새 파일로 끝까지 돌아 이어진다."""
    w, clone, srv, code = _moving(tmp_path, stub, public_repo, monkeypatch, 2)
    try:
        # 옛 클론(r1)으로 공개 설치 — 이 트리로 깔면 발행 트리에서는 그 발행 번호(r102 따위)가 깔려 팀 버전 r2 가 「내리기」가 된다
        old = tmp_path / "old"
        _git(tmp_path, "-c", "advice.detachedHead=false", "clone", "-q", "--branch", "r1", str(public_repo), str(old))
        w.run_ok(*BASIC, "--webhook-file", str(w.hook_file), install=old / "bin" / "install")
        args = (*BASIC, "--join", srv.url, "--code", code)
        r = w.run_ok(*args, install=clone / "bin" / "install")
        assert "0 버전 r1(" in r.stdout and "0 버전 r2(" in r.stdout
        assert r.stdout.count("\n2 ") == 1 and r.stdout.count("다시 시작한다") == 1
        assert f"  옛 클론 {old} 은 이제 안 쓴다 — 지우지 않았다\n" in r.stdout
        assert _last(r) == "팀에 이어졌다 — alice, r2"
        rec = _record(w)
        assert (rec["src"], rec["release"], rec["channel"]) == (str(clone), f"{release.compat()}.2", "team")
        snap = _snapshot(w.home)
        r = w.run_ok(*args, install=clone / "bin" / "install")                 # 다시 — 옮길 것도 바뀔 것도 없다
        assert "다시 시작" not in r.stdout and "옛 클론" not in r.stdout and _last(r) == "팀에 이어졌다 — alice, r2"
        assert _snapshot(w.home) == snap
        _git(clone, "checkout", "-q", "--detach", "r1")                        # 깔린 r2 보다 낮은 클론에서 쳐도 낮추지 않는다
        r = w.run_ok(*args, install=clone / "bin" / "install")
        assert "클론을 r2 으로 옮겼다(전: r1)" in r.stdout and "옛 버전으로 내린다" not in r.stdout
        assert _last(r) == "팀에 이어졌다 — alice, r2" and _snapshot(w.home) == snap
    finally:
        srv.close()


def test_install_restarts_only_once(tmp_path, stub, public_repo, monkeypatch):
    """다시 시작한 설치가 또 옮기게 되면(그 사이 팀 버전이 바뀜) 돌지 않고 멈춘다."""
    w, clone, srv, code = _moving(tmp_path, stub, public_repo, monkeypatch, 2)
    try:
        r = w.run(*BASIC, "--webhook-file", str(w.hook_file), "--join", srv.url, "--code", code,
                  install=clone / "bin" / "install", env=w.env(WD_INSTALL_RESTARTED="1"))
    finally:
        srv.close()
    assert r.returncode == 1 and "또 바뀌었다 — 같은 명령을 다시 친다" in _last(r), r.stderr
    assert "\n2 " not in r.stdout and not (w.home / ".watchdog" / "site.toml").exists()


def _clone_world(tmp_path, stub, pub, n):
    """공개 저장소 r<n> 의 클론에서 공개로 깐 관제소 → `(World, 클론)`. 이 세계의 설치 파일은 그 클론의 것이다 — 클론의 origin 은
    로컬 공개 저장소라 팀 갈래의 갱신이 부르는 fetch 가 바깥 망에 닿지 않는다."""
    clone = tmp_path / "clone"
    _git(tmp_path, "-c", "advice.detachedHead=false", "clone", "-q", "--branch", f"r{n}", str(pub), str(clone))
    w = World(tmp_path, stub)
    w.install = clone / "bin" / "install"
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    return w, clone


class _FakeTeam:
    """`GET /api/v1/me` 에 팀 버전(`install`)을 말하는 팀 서버 흉내(루프백) — 말하는 값을 바꿔 끼울 수 있고 불린 횟수를 센다.
    `release` 가 None 이면 서버가 발행본이 아니다(`install: null`)."""

    def __init__(self, release=None, commit=""):
        self.release, self.commit, self.calls = release, commit, 0
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.calls += 1
                if self.path != "/api/v1/me":
                    self.send_response(404)
                    self.end_headers()
                    return
                n = outer.release or 0
                body = json.dumps({"login": "alice", "name": "Alice", "epoch": "e0", "head": 0, "ranges": [],
                                   "version": {"ok": True, "server": f"1.{n}", "min": 1, "console": "1.0"},
                                   "install": ({"release": n, "commit": outer.commit, "own": n} if n else None)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-Watchdog-Server-Version", f"1.{n}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fake_team():
    made = []

    def make(*a, **kw):
        made.append(_FakeTeam(*a, **kw))
        return made[-1]
    yield make
    for t in made:
        t.close()


def _tag(pub, n):
    return _git(pub, "rev-parse", f"r{n}^{{commit}}")


def _release_in(d):
    return json.loads((d / "release.json").read_text(encoding="utf-8"))["number"]


# ── 팀 갈래의 갱신 — `--update` 가 클론을 팀 버전으로 맞춘다(이슈 #20574) ───────────────────

def test_install_update_follows_the_team_version(tmp_path, stub, public_repo, fake_team):
    """팀 서버가 r2 를 말하면 r1 클론을 r2 로 옮기고 새 파일로 다시 시작해 배포 사본까지 r2 로 깐다. 다시 치면 옮길 것이 없다."""
    w, clone = _clone_world(tmp_path, stub, public_repo, 1)
    team = fake_team(2, _tag(public_repo, 2))
    _as_team(w, team.url)
    assert _release_in(w.dst) == 1
    r = w.run_ok("--update", "--no-systemd")
    assert "0-1 팀 버전" in r.stdout and "클론을 r2 으로 옮겼다(전: r1)" in r.stdout
    assert r.stdout.count("옮긴 버전의 설치로 다시 시작한다") == 1
    assert "0 버전 r1(" in r.stdout and "0 버전 r2(" in r.stdout and "(지난 설치 r1)" in r.stdout
    assert "이미 r2 으로 맞춰져 있다 — 팀 서버에 다시 묻지 않는다" in r.stdout          # 다시 시작한 쪽은 서버에 안 묻는다
    assert _git(clone, "rev-parse", "HEAD") == _tag(public_repo, 2)
    assert _release_in(w.dst) == 2 and _record(w)["release"] == f"{release.compat()}.2" and _record(w)["channel"] == "team"
    assert r.stdout.splitlines()[-2] == "설치 끝 — 갱신은 bin/install --update(클론을 팀 버전으로 맞춘다)"
    r = w.run_ok("--update", "--no-systemd")                                          # 다시 — 옮길 것이 없다
    assert "클론이 이미 r2 이다" in r.stdout and "다시 시작" not in r.stdout


def test_install_update_stops_when_the_public_commit_differs(tmp_path, stub, public_repo, fake_team):
    """공개 저장소의 r2 가 팀 서버가 말한 커밋이 아니면 클론도 배포 사본도 그대로 두고 멈춘다 — 뒤 단계는 돌지 않는다."""
    w, clone = _clone_world(tmp_path, stub, public_repo, 1)
    team = fake_team(2, "f" * 40)
    _as_team(w, team.url)
    head, before = _git(clone, "rev-parse", "HEAD"), _snapshot(w.home, skip=_CHECK_SKIP)
    r = w.run("--update", "--no-systemd")
    assert r.returncode == 1 and "팀 버전 r2 을 받지 않는다" in _last(r) and "팀 관리자에게 알린다" in _last(r), r.stdout + r.stderr
    assert "\n2 " not in r.stdout and "다시 시작" not in r.stdout
    assert _git(clone, "rev-parse", "HEAD") == head and _release_in(w.dst) == 1
    assert _snapshot(w.home, skip=_CHECK_SKIP) == before


def test_install_update_reinstalls_the_installed_version_when_server_is_off(tmp_path, stub, public_repo):
    """팀 서버가 꺼졌고 앞서 안 팀 버전도 없으면 멈추지 않는다 — 손 명령은 멈춘 관제소를 되살리는 길이라 깔린 버전을 다시 깐다."""
    w, clone = _clone_world(tmp_path, stub, public_repo, 1)
    _as_team(w, f"http://127.0.0.1:{_closed_port()}")
    head = _git(clone, "rev-parse", "HEAD")
    r = w.run_ok("--update", "--no-systemd")
    zero = r.stdout.split("0-1 팀 버전")[1].split("\n2 ")[0]
    assert "팀 서버에 닿지 못했다" in zero and "팀 버전을 모른다 — 깔린 버전 그대로 이어 간다" in zero
    assert _git(clone, "rev-parse", "HEAD") == head and "다시 시작" not in r.stdout
    assert "\n8 확인" in r.stdout and r.stdout.splitlines()[-2].startswith("설치 끝 — 갱신은 bin/install --update")


def test_install_update_with_taken_number_does_not_ask_the_server(tmp_path, stub, public_repo, fake_team):
    """실행기가 클론을 옮겨 두고 `WD_UPDATE_TAKEN` 으로 알리면 서버를 부르지 않는다. 클론 번호와 다르면 아무것도 쓰기 전에 멈춘다."""
    w, clone = _clone_world(tmp_path, stub, public_repo, 1)
    team = fake_team(2, _tag(public_repo, 2))
    _as_team(w, team.url)
    before = _snapshot(w.home)
    r = w.run_ok("--update", "--dry-run", "--no-systemd", env=w.env(WD_UPDATE_TAKEN="1"))
    assert "이미 r1 으로 맞춰져 있다 — 팀 서버에 다시 묻지 않는다" in r.stdout and team.calls == 0
    for bad in ("2", "x1"):
        r = w.run("--update", "--dry-run", "--no-systemd", env=w.env(WD_UPDATE_TAKEN=bad))
        assert r.returncode == 1 and f"실행기가 받은 팀 버전(r{bad})과 클론(r1)이 다르다" in _last(r), r.stdout + r.stderr
    assert team.calls == 0 and _snapshot(w.home) == before
    # 알리지 않은 dry-run 은 서버에 묻기만 하고 아무것도 옮기거나 쓰지 않는다
    r = w.run_ok("--update", "--dry-run", "--no-systemd")
    assert team.calls == 1 and "(dry-run) 클론을 r2 으로 옮기고 설치를 다시 시작한다(지금 r1)" in r.stdout
    assert _git(clone, "rev-parse", "HEAD") == _tag(public_repo, 1) and _snapshot(w.home) == before


def test_install_update_restarts_from_the_moved_file_once(tmp_path, stub, public_repo, fake_team):
    """옮긴 뒤에는 옛 파일에서 한 줄도 더 돌지 않고 새 파일이 이어받는다 — 인자는 그대로, `WD_UPDATE_TAKEN` 이 붙는다. 또 옮기게 되면 멈춘다."""
    w, clone = _clone_world(tmp_path, stub, public_repo, 1)
    team = fake_team(3, _tag(public_repo, 3))
    _as_team(w, team.url)
    r = w.run("--update", "--no-systemd", stdin="남은 입력\n")
    assert r.returncode == 7, r.stdout + r.stderr                                # r3 의 가짜 설치가 7 로 끝난다
    head, tail = r.stdout.split("  옮긴 버전의 설치로 다시 시작한다\n")
    assert "클론을 r3 으로 옮겼다(전: r1)" in head
    lines = tail.splitlines()
    assert lines and all(x.startswith("R3 ") for x in lines), "새 파일 뒤에 옛 파일이 더 돌았다: " + tail
    assert [x[len("R3 인자=["):-1] for x in lines if x.startswith("R3 인자=[")] == ["--update", "--no-systemd"]
    assert "R3 환경 WD_INSTALL_RESTARTED=1" in lines and "R3 환경 WD_UPDATE_TAKEN=3" in lines and "R3 입력=남은 입력" in lines
    _git(clone, "checkout", "-q", "--detach", "r1")
    r = w.run("--update", "--no-systemd", env=w.env(WD_INSTALL_RESTARTED="1"))
    assert r.returncode == 1 and "설치하는 사이 팀 버전이 또 바뀌었다" in _last(r), r.stdout + r.stderr


def test_install_update_public_channel_does_not_ask_the_team(tmp_path, stub, public_repo, fake_team):
    """공개 갈래의 `--update` 는 0-1 을 돌지 않고 팀 서버도 부르지 않는다(떠난 관제소는 팀 주소가 남아 있어도 그렇다)."""
    w, _clone = _clone_world(tmp_path, stub, public_repo, 2)
    team = fake_team(3, _tag(public_repo, 3))
    _as_team(w, team.url, joined=False, channel="public")
    r = w.run_ok("--update", "--dry-run", "--no-systemd", env=w.env(WD_UPDATE_TAKEN="9"))
    assert "0-1 팀" not in r.stdout and team.calls == 0 and "다시 시작" not in r.stdout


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
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    _as_team(w, url)
    w.run_ok("--update", "--no-systemd")                      # 고친 site.toml 의 해시를 새로 남긴다
    assert len(_Stub.posts) == 1
    before = _snapshot(w.home, skip=None)
    site_before = (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8")
    r = w.run_ok("--update", "--no-systemd", stdin="n\nn\nn\nn\n")
    assert len(_Stub.posts) == 1, "--update 가 시험 알림을 보냈다"
    assert "  --update — 시험 알림은 보내지 않는다\n" in r.stdout and "도착 확인" not in r.stdout
    assert "--yes — 도착 질문은 건너뛴다" not in r.stdout
    assert f"4-1 팀 서버 {url}\n" in r.stdout                                # 팀 주소는 site.toml 의 것
    assert "이미 있다(600) — 그대로 둔다" in r.stdout.split("4-2 연결 토큰")[1].split("\n4-3 ")[0]
    assert "\n  이미 있다(600)" in r.stdout.split("4 웹훅")[1].split("\n4-1 ")[0]    # 줄 머리로 자른다 — PC 실행 번호(r261224-1…)가 든 경로에도 「4-1」이 있다
    assert (w.home / ".watchdog" / "site.toml").read_text(encoding="utf-8") == site_before
    assert (w.home / ".watchdog" / "discord-webhook").read_text(encoding="utf-8").strip() == w.hook_url
    assert (w.home / ".watchdog" / "team-token").read_text(encoding="utf-8") == TEAM_TOKEN + "\n"
    assert _record(w)["channel"] == "team"                                    # 갈래도 그대로다
    # 0-1 팀 버전(#20574)이 업데이트 화면의 확인 기록(`update/check.json`, 확인 시각이 매번 바뀐다)을 고쳐 쓴다 — 그 밖은 같다
    now = _snapshot(w.home, skip=_CHECK_SKIP)
    assert now == {k: v for k, v in before.items() if not _CHECK_SKIP.match(k)}, sorted(set(before.items()) ^ set(now.items()))[:10]
    assert "  이미 같다 — 건드리지 않았다" in r.stdout                          # 바뀐 단계만 쓴다
    assert r.stdout.splitlines()[-2] == "설치 끝 — 갱신은 bin/install --update(클론을 팀 버전으로 맞춘다)"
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
    r = w.run_ok("--name", "시험", "--webhook-file", str(w.hook_file), stdin="y\n", env=env)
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
    assert "[--join <팀 서버 주소> [--code <설치 코드>]]" in r.stdout and "--team-" not in r.stdout, r.stdout
