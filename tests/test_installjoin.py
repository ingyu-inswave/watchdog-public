"""합류 준비 `installjoin.py`(이슈 #20573 Task 2) — 가짜 팀 서버(루프백 스레드)와 작은 임시 git 저장소로 잰다.

`prepare` 는 실제로 불리는 꼴(하위 프로세스, 코드는 환경변수, 결과는 fd 3)로 돌린다. 모든 실행의 출력에 토큰과 코드가
없는지를 `World.run` 이 함께 본다."""
import http.server
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WD)
import installjoin  # noqa: E402

SCRIPT = os.path.join(WD, "installjoin.py")
CODE = "wdi_" + "C" * 43
OLD_TOKEN = "wdc_" + "o" * 43
NEW_TOKEN = "wdc_" + "n" * 43
NEW_CMD = "포털에서 명령을 새로 받는다"


# ── 가짜 팀 서버 ──────────────────────────────────────────────────────

class _Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self):
        s = self.server
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        path = self.path.removeprefix("/watchdog/api/v1")
        auth = self.headers.get("Authorization")
        s.seen.append((self.command, path, auth, json.loads(raw) if raw else None))
        code, body = s.reply(path, auth, raw)
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if s.version:
            self.send_header("X-Watchdog-Server-Version", s.version)
        if s.location:
            self.send_header("Location", s.location)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = _answer  # noqa: N815

    def log_message(self, *a):
        pass


class Server(http.server.ThreadingHTTPServer):
    """설치 코드 하나와 산 토큰 묶음을 든 팀 서버 흉내 — 답의 꼴은 `server/api.py` 와 같다."""

    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_address[1]}/watchdog"
        self.version, self.location = "1.2", ""
        self.install = {"release": 2, "commit": None, "own": 2}
        self.tokens = {}                 # 토큰 → 아이디
        self.code_live, self.full = True, False
        self.override = {}               # 경로 → (코드, 본문)
        self.seen = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def reply(self, path, auth, raw):
        if path in self.override:
            return self.override[path]
        login = self.tokens.get((auth or "").removeprefix("Bearer "))
        if path == "/health":
            return 200, {"ok": True, "server": "watchdog-server", "version": self.version, "epoch": "e1", "seq": None}
        if path == "/me":
            if login is None:
                return 401, {"error": "bad_token", "message": "토큰이 맞지 않다"}
            return 200, {"login": login, "epoch": "e1", "head": 0, "token": {"label": "이 PC"},
                         "install": self.install}
        if path == "/install-code":
            if json.loads(raw)["code"] != CODE or not self.code_live:
                return 403, {"error": "code_invalid", "message": "설치 코드가 맞지 않다"}
            if login is None and self.full:
                return 409, {"error": "token_full", "message": "연결 토큰이 10개다"}
            self.code_live = False
            if login is not None:
                return 200, {"login": login, "install": self.install}
            self.tokens[NEW_TOKEN] = "alice"
            return 200, {"token": NEW_TOKEN, "login": "alice", "install": self.install}
        return 404, {"error": "not_found"}

    def paths(self):
        return [p for _m, p, _a, _b in self.seen]


@pytest.fixture
def server():
    s = Server()
    yield s
    s.shutdown()
    s.server_close()


# ── 임시 git 저장소 ───────────────────────────────────────────────────

_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env={**env, **_GIT_ENV})
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def publish(repo, n, *, joinable=True):
    """발행 r<n> 하나를 커밋하고 태그를 단다 → 커밋."""
    (repo / "bin").mkdir(exist_ok=True)
    (repo / "bin" / "install").write_text(f"#!/bin/bash\n# r{n}\n" + ("case x in --join) ;; esac\n" if joinable else ""))
    (repo / "release.json").write_text(json.dumps({"number": n, "compat": 1}))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"r{n}")
    git(repo, "tag", "-a", f"r{n}", "-m", f"r{n}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """공개 저장소(r1·r2)와 r1 에 선 클론."""
    pub = tmp_path / "public"
    pub.mkdir()
    git(pub, "init", "-q", "-b", "main")
    c1 = publish(pub, 1)
    c2 = publish(pub, 2)
    src = tmp_path / "clone"
    git(tmp_path, "-c", "advice.detachedHead=false", "clone", "-q", "--branch", "r1", str(pub), str(src))
    return SimpleNamespace(pub=pub, src=src, c1=c1, c2=c2)


# ── 한 번 돌리기 ──────────────────────────────────────────────────────

class World:
    def __init__(self, tmp_path, server):
        self.tmp, self.server = tmp_path, server
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.root = self.home / ".watchdog"
        self.site, self.token = self.root / "site.toml", self.root / "team-token"
        self.src = tmp_path / "plain"
        self.src.mkdir()
        (self.src / "release.json").write_text('{"number": 2, "compat": 1}')     # git 클론이 아닌 r2 폴더

    def put_token(self, tok, url=None):
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.token.write_text(tok + "\n")
        self.token.chmod(0o600)
        if url is not None:
            self.site.write_text(f'[team]\nurl = "{url}"\n')

    def join_db(self, state="ok"):
        self.root.mkdir(mode=0o700, exist_ok=True)
        c = sqlite3.connect(self.root / "tracker.db")
        c.execute("CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT)")
        c.executemany("INSERT INTO setting VALUES (?, ?)", [
            ("team.ranges", json.dumps({"issue": [101, 20000]})), ("team.state", state)])
        c.commit()
        c.close()

    def run(self, *extra, url=None, code=CODE, installed=-1, src=None, env=None):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "GIT_"))
             and k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
        e.update({"HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                  "GIT_CONFIG_NOSYSTEM": "1", **(env or {})})
        if code is not None:
            e["WD_INSTALL_CODE"] = code
        fd3 = self.tmp / "fd3"
        cmd = [sys.executable, SCRIPT, "prepare", "--url", url or self.server.url, "--root", str(self.root),
               "--site", str(self.site), "--src", str(src or self.src), "--installed", str(installed), *extra]
        r = subprocess.run(["bash", "-c", 'out="$1"; shift; exec "$@" 3>"$out"', "x", str(fd3), *cmd],
                           capture_output=True, text=True, env=e, timeout=60)
        r.fd3 = fd3.read_text()
        for secret in (CODE, OLD_TOKEN, NEW_TOKEN):
            assert secret not in r.stdout + r.stderr + r.fd3
        assert "Traceback" not in r.stderr, r.stderr
        if r.returncode:
            assert r.fd3 == ""
        r.last = r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ""
        return r

    def ok(self, *a, **kw):
        r = self.run(*a, **kw)
        assert r.returncode == 0, r.stdout + r.stderr
        return r

    def fail(self, *a, rc=1, **kw):
        r = self.run(*a, **kw)
        assert r.returncode == rc, r.stdout + r.stderr
        return r


@pytest.fixture
def w(tmp_path, server):
    return World(tmp_path, server)


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def line(name, **kw):
    return "실패: " + installjoin.LINES[name].format(**kw)


# ── 주소와 서버 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("url", ["http://team.example/watchdog", "team.example", "https://", "ftp://127.0.0.1/x",
                                 "https://a b/x", "https://u@team.example/x", "https://t.example/x?y=1",
                                 "http://127.0.0.1.evil.example/x", "https://t.example:abc/x"])
def test_bad_url_is_rc_2(w, url):
    r = w.fail(url=url, rc=2)
    assert "https://" in r.last and w.server.seen == [] and not w.root.exists()


def test_check_url_strips_trailing_slash():
    assert installjoin.check_url("https://t.example/watchdog//") == "https://t.example/watchdog"
    assert installjoin.check_url("http://[::1]:80/x/") == "http://[::1]:80/x"
    assert installjoin.check_url("http://localhost:8097") == "http://localhost:8097"


def test_url_error_does_not_print_a_pasted_code(w):
    w.fail(url=CODE, rc=2)               # run 이 출력에 코드가 없는지 본다


@pytest.mark.parametrize("break_it, why", [
    (lambda s: s.override.update({"/health": (503, {"error": "busy"})}), "HTTP 503"),
    (lambda s: s.override.update({"/health": (200, b"<html>hi</html>")}), "팀 서버의 답이 아니다"),
    (lambda s: setattr(s, "version", ""), "팀 서버의 답이 아니다"),
])
def test_health_failures_leave_code_alive(w, server, break_it, why):
    break_it(server)
    r = w.fail()
    assert r.last == line("unreachable", url=server.url, why=why)
    assert server.paths() == ["/health"] and not w.root.exists()


def test_unreachable_server(w, server):
    url = server.url
    server.shutdown()
    server.server_close()
    r = w.fail(url=url)
    assert r.last.startswith(f"실패: 팀 서버에 닿지 못했다 — {url}(")


# ── 코드 → 토큰 ───────────────────────────────────────────────────────

def test_code_becomes_token(w, server):
    r = w.ok(url=server.url + "/")
    assert w.token.read_text() == NEW_TOKEN + "\n" and mode(w.token) == 0o600 and mode(w.root) == 0o700
    assert r.fd3 == "alice\t2\t0\n"
    assert os.listdir(w.root) == ["team-token"]          # 임시 파일도, 없던 site.toml 도 안 만든다
    m, p, auth, body = server.seen[-1]
    assert (m, p, auth) == ("POST", "/install-code", None) and set(body) == {"code", "host"}


def test_code_invalid(w, server):
    server.code_live = False
    assert w.fail().last == line("code_invalid", url=server.url)
    assert not w.root.exists()


def test_other_403_is_not_called_a_bad_code(w, server):
    server.override["/install-code"] = (403, b"<html>blocked</html>")
    assert w.fail().last == line("unreachable", url=server.url, why="HTTP 403")


def test_no_token_and_no_code(w, server):
    assert w.fail(code=None).last == line("no_token", url=server.url)
    assert not w.root.exists()


def test_token_full_then_same_command(w, server):
    server.full = True
    assert w.fail().last == line("token_full")
    assert not w.root.exists() and server.code_live
    server.full = False
    w.ok()
    assert w.token.read_text() == NEW_TOKEN + "\n"


def test_malformed_token_from_server_is_not_stored_or_printed(w, server):
    server.override["/install-code"] = (200, {"token": "wdc_short!", "login": "alice", "install": None})
    r = w.fail()
    assert "wdc_short" not in r.stdout + r.stderr and not w.root.exists()


def test_unwritable_token_place_stops_before_the_code(w, server):
    w.root.mkdir()
    w.token.mkdir()
    r = w.fail()
    assert str(w.token) in r.last and server.code_live


_MAKE_CODE = """
import sys
sys.path.insert(0, sys.argv[1])
from server import db, install_srv
c = db.connect()
uid = c.execute("SELECT id FROM user WHERE github_login='alice'").fetchone()[0]
print(install_srv.create(c, uid, "새 PC"))
"""


def test_against_the_real_server(tmp_path):
    """흉내가 아닌 `bin/watchdog-server` 와 — 코드를 토큰으로 바꾸고, 같은 명령을 다시 치고, 새 코드를 그 토큰에 잇는다."""
    from team_server import ServerProc
    srv = ServerProc(tmp_path)
    try:
        def code():
            p = subprocess.run([sys.executable, "-I", "-c", _MAKE_CODE, WD], capture_output=True, text=True,
                               env=srv._env(), timeout=60)
            assert p.returncode == 0, p.stderr
            return p.stdout.strip()

        w = World(tmp_path, srv)
        first = code()
        r = w.ok(code=first)
        tok = w.token.read_text().strip()
        again = w.ok(code=first)
        assert "저장된 연결 토큰으로 이어 간다" in again.stdout
        second = code()
        tied = w.ok(code=second)
        assert w.token.read_text().strip() == tok
        for x in (r, again, tied):
            assert x.fd3 == "alice\t2\t0\n"
            assert not any(v in x.stdout + x.stderr for v in (tok, first, second))
        w.token.unlink()
        assert w.fail(code=second).last == line("code_invalid", url=srv.url)
    finally:
        srv.stop()


# ── 저장된 토큰 ───────────────────────────────────────────────────────

def test_stored_token_without_code(w, server):
    w.put_token(OLD_TOKEN, server.url)
    server.tokens[OLD_TOKEN] = "bob"
    assert w.ok(code=None).fd3 == "bob\t2\t0\n"
    assert server.paths() == ["/health", "/me"] and w.token.read_text() == OLD_TOKEN + "\n"


def test_stored_token_ties_the_code(w, server):
    w.put_token(OLD_TOKEN, server.url)
    server.tokens[OLD_TOKEN] = "bob"
    w.ok()
    assert server.seen[-1][:3] == ("POST", "/install-code", "Bearer " + OLD_TOKEN)
    assert not server.code_live and w.token.read_text() == OLD_TOKEN + "\n"


def test_burnt_code_with_stored_token_goes_on(w, server):
    w.put_token(OLD_TOKEN, server.url)
    server.tokens[OLD_TOKEN] = "bob"
    server.code_live = False
    r = w.ok()
    assert "저장된 연결 토큰으로 이어 간다" in r.stdout and NEW_CMD not in r.stdout


def test_revoked_token_is_replaced_by_code(w, server):
    w.put_token(OLD_TOKEN, server.url)
    w.ok()
    assert w.token.read_text() == NEW_TOKEN + "\n"
    assert server.seen[-1][2] is None                    # 거절된 토큰은 코드와 함께 싣지 않는다


def test_revoked_token_without_code(w, server):
    w.put_token(OLD_TOKEN, server.url)
    assert w.fail(code=None).last == line("no_token", url=server.url)


def test_me_failure_is_unreachable_and_keeps_code(w, server):
    w.put_token(OLD_TOKEN, server.url)
    server.override["/me"] = (500, {"error": "boom"})
    assert w.fail().last == line("unreachable", url=server.url, why="HTTP 500")
    assert server.code_live and w.token.read_text() == OLD_TOKEN + "\n"


def test_token_of_another_team_is_never_sent(w, server):
    w.put_token(OLD_TOKEN, "https://old.example/watchdog")
    server.tokens[OLD_TOKEN] = "bob"
    w.ok()
    assert all(auth is None for _m, _p, auth, _b in server.seen)
    assert w.token.read_text() == NEW_TOKEN + "\n"
    assert w.site.read_text() == f'[team]\nurl = "{server.url}"\n' and mode(w.site) == 0o600
    server.seen.clear()
    w.ok(code=None)                                      # 바로 뒤에 멈췄어도 같은 서버의 토큰으로 읽힌다
    assert server.seen[-1][2] == "Bearer " + NEW_TOKEN


def test_redirect_does_not_carry_the_token(w, server):
    other = Server()
    try:
        w.put_token(OLD_TOKEN, server.url)
        server.override["/me"] = (302, {})
        server.location = other.url + "/api/v1/me"
        assert w.fail().last == line("unreachable", url=server.url, why="HTTP 302")
        assert other.seen == []
    finally:
        other.shutdown()
        other.server_close()


def test_token_file_from_site(w, server):
    w.root.mkdir()
    place = w.tmp / "keys" / "tok"
    w.site.write_text(f'[team]\nurl = "{server.url}"\ntoken_file = "{place}"\n')
    w.ok()
    assert place.read_text() == NEW_TOKEN + "\n" and mode(place) == 0o600 and not w.token.exists()


# ── 다른 팀에 합류한 콘솔 ─────────────────────────────────────────────

def test_joined_elsewhere_stops_before_any_request(w, server):
    w.put_token(OLD_TOKEN, "https://old.example/watchdog/")
    w.join_db()
    r = w.fail()
    assert r.last == (f"실패: 다른 팀에 합류한 관제소다(지금 https://old.example/watchdog, 받은 {server.url}) — "
                      "watchdog team leave 를 치고 같은 명령을 다시 친다")
    assert server.seen == []


def test_left_console_may_move_and_same_url_may_rejoin(w, server):
    w.put_token(OLD_TOKEN, "https://old.example/watchdog")
    w.join_db("left")
    w.ok()
    c = sqlite3.connect(w.root / "tracker.db")
    c.execute("UPDATE setting SET value='ok' WHERE key='team.state'")
    c.commit()
    c.close()
    w.ok(code=None)


# ── 멈춤 → 같은 명령 ──────────────────────────────────────────────────

def test_stop_after_token_then_same_command(w, server, repos):
    """토큰을 저장한 뒤(버전 맞추기)에서 멈춘 설치 — 탄 코드가 든 같은 명령이 저장된 토큰으로 이어 간다."""
    server.install = {"release": 2, "commit": "0" * 40, "own": 2}
    w.root.mkdir()
    w.site.write_text('[team]\nurl = "https://old.example"\n')
    w.fail(src=repos.src)
    assert w.token.read_text() == NEW_TOKEN + "\n" and not server.code_live
    server.install["commit"] = repos.c2
    r = w.ok(src=repos.src)
    assert r.fd3 == "alice\t2\t1\n"


# ── 버전 맞추기 ───────────────────────────────────────────────────────

def test_moves_clone_to_team_release(w, server, repos):
    server.install["commit"] = repos.c2
    r = w.ok(src=repos.src)
    assert r.fd3 == "alice\t2\t1\n" and git(repos.src, "rev-parse", "HEAD") == repos.c2
    assert w.ok(src=repos.src).fd3 == "alice\t2\t0\n"


def test_fetches_missing_tag(w, server, repos):
    c3 = publish(repos.pub, 3)
    server.version = "1.2"
    server.install = {"release": 3, "commit": c3, "own": 2}
    assert w.ok(src=repos.src).fd3 == "alice\t3\t1\n"
    assert git(repos.src, "rev-parse", "HEAD") == c3


def test_missing_release_after_fetch(w, server, repos):
    server.install = {"release": 9, "commit": None, "own": 2}
    r = w.fail(src=repos.src)
    assert "r9" in r.last and git(repos.src, "rev-parse", "HEAD") == repos.c1


def test_unreachable_public_repo(w, server, repos):
    git(repos.src, "remote", "set-url", "origin", str(w.tmp / "nowhere"))
    server.install = {"release": 9, "commit": None, "own": 2}
    assert "공개 저장소에 닿지 못했다" in w.fail(src=repos.src).last


def test_tag_commit_mismatch_does_not_move(w, server, repos):
    server.install["commit"] = "a" * 40
    r = w.fail(src=repos.src)
    assert "커밋이" in r.last and git(repos.src, "rev-parse", "HEAD") == repos.c1


def test_release_without_join_is_refused(w, server, repos):
    c3 = publish(repos.pub, 3, joinable=False)
    server.install = {"release": 3, "commit": c3, "own": 2}
    r = w.fail(src=repos.src)
    assert "--join" in r.last and git(repos.src, "rev-parse", "HEAD") == repos.c1


def test_installed_newer_is_kept(w, server, repos):
    c3 = publish(repos.pub, 3)
    server.install["commit"] = repos.c2
    r = w.ok(src=repos.src, installed=3)
    assert "깔려 있는 r3 이 팀 버전 r2 보다 새것이라 지킨다" in r.stdout
    assert r.fd3 == "alice\t3\t1\n" and git(repos.src, "rev-parse", "HEAD") == c3


def test_dirty_clone_stops_before_the_code(w, server, repos):
    (repos.src / "bin" / "install").write_text("고침\n")
    r = w.fail(src=repos.src)
    assert "bin/install" in r.last and "같은 명령을 다시 친다" in r.last
    assert server.paths() == ["/health"] and server.code_live and not w.root.exists()


def test_dirty_clone_found_only_after_me(w, server, repos):
    """서버가 도는 버전과 클론이 같아 앞에서는 옮길 줄 몰랐다 — 팀 버전이 더 높으면 옮기기 직전에 멈춘다."""
    publish(repos.pub, 3)
    git(repos.src, "checkout", "-q", "--detach", "r2")
    (repos.src / "bin" / "install").write_text("고침\n")
    server.install = {"release": 3, "commit": None, "own": 2}
    assert "bin/install" in w.fail(src=repos.src).last
    assert (repos.src / "bin" / "install").read_text() == "고침\n"


def test_commit_on_detached_head_stops_before_the_code(w, server, repos):
    """팀 클론은 태그 위의 떨어진 HEAD 다 — 거기서 한 커밋은 옮기면 어느 가지에도 안 남으므로 멈춘다. 가지에 남기면 이어진다."""
    git(repos.src, "checkout", "-q", "--detach")
    (repos.src / "bin" / "install").write_text("내 고침\n")
    git(repos.src, "commit", "-q", "-am", "내 커밋")
    mine = git(repos.src, "rev-parse", "HEAD")
    r = w.fail(src=repos.src)
    assert "커밋 1개" in r.last and "git switch -c" in r.last
    assert server.paths() == ["/health"] and server.code_live and git(repos.src, "rev-parse", "HEAD") == mine
    git(repos.src, "switch", "-q", "-c", "mine")
    assert w.ok(src=repos.src).fd3 == "alice\t2\t1\n"
    assert git(repos.src, "rev-parse", "mine") == mine


def test_untracked_files_do_not_stop(w, server, repos):
    (repos.src / "memo.txt").write_text("x")
    assert w.ok(src=repos.src).fd3 == "alice\t2\t1\n"


def test_unpublished_server_does_not_move(w, server, repos):
    server.version, server.install = "1.0", None
    assert w.ok(src=repos.src, installed=2).fd3 == "alice\t1\t0\n"
    assert git(repos.src, "rev-parse", "HEAD") == repos.c1


@pytest.mark.parametrize("on_branch", [True, False])
def test_head_mismatch_goes_back(w, server, repos, on_branch):
    """옮긴 뒤 HEAD 가 다르면(여기서는 checkout 훅이 한 번 흔든다) 옮기기 전 자리 — 브랜치였으면 그 브랜치 — 로 되돌린다."""
    if on_branch:
        git(repos.src, "checkout", "-q", "-b", "mine", "r1")
    hook = repos.src / ".git" / "hooks" / "post-checkout"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ -e "{w.tmp}/shook" ] && exit 0\n: > "{w.tmp}/shook"\n'
                    f"git update-ref --no-deref HEAD {repos.c1}\n")
    hook.chmod(0o755)
    r = w.fail(src=repos.src)
    assert "되돌렸다" in r.last
    assert git(repos.src, "rev-parse", "HEAD") == repos.c1 and git(repos.src, "status", "--porcelain") == ""
    assert git(repos.src, "rev-parse", "--abbrev-ref", "HEAD") == ("mine" if on_branch else "HEAD")


def test_checkout_blocked_by_untracked_file(w, server, repos):
    c3 = publish(repos.pub, 3)
    (repos.pub / "extra.txt").write_text("새 파일")
    c4 = publish(repos.pub, 4)
    server.install = {"release": 4, "commit": c4, "own": 2}
    (repos.src / "extra.txt").write_text("내 메모")
    r = w.fail(src=repos.src)
    assert "r4" in r.last and git(repos.src, "rev-parse", "HEAD") == repos.c1 != c3
    assert (repos.src / "extra.txt").read_text() == "내 메모"


def test_plain_folder_is_left_alone(w, server):
    (w.src / "release.json").write_text('{"number": 1, "compat": 1}')
    r = w.ok()
    assert "git 클론이 아니라" in r.stdout and r.fd3 == "alice\t1\t0\n"


# ── dry-run ───────────────────────────────────────────────────────────

def _tree(p):
    return {str(f.relative_to(p)): (f.stat().st_mtime_ns, f.read_bytes()) for f in sorted(p.rglob("*")) if f.is_file()}


def test_dry_run_writes_nothing(w, server, repos):
    before = _tree(repos.src)
    r = w.ok("--dry-run", src=repos.src)
    assert "(dry-run)" in r.stdout and r.fd3 == "-\t2\t0\n"
    assert server.paths() == ["/health"] and server.code_live and not w.root.exists() and _tree(repos.src) == before


def test_dry_run_with_stored_token_reads_me_only(w, server, repos):
    w.put_token(OLD_TOKEN, "")
    w.site.write_text("[console]\nport = 8097\n")
    server.tokens[OLD_TOKEN] = "bob"
    before = _tree(w.root)
    r = w.ok("--dry-run", src=repos.src)
    assert r.fd3 == "bob\t2\t0\n" and server.paths() == ["/health", "/me"] and _tree(w.root) == before
    assert git(repos.src, "rev-parse", "HEAD") == repos.c1


# ── set_team_url ──────────────────────────────────────────────────────

NEW = "https://new.example/watchdog"


@pytest.mark.parametrize("text, want", [
    ('[a]\nurl = "x"\n[team]  # 팀\nurl = "https://old"  # 주소\nk = 1\n[[links]]\nurl = "https://l"\n',
     f'[a]\nurl = "x"\n[team]  # 팀\nurl = "{NEW}"  # 주소\nk = 1\n[[links]]\nurl = "https://l"\n'),
    ('[team]\ntoken_file = "~/t"\n', f'[team]\nurl = "{NEW}"\ntoken_file = "~/t"\n'),
    ("[team]", f'[team]\nurl = "{NEW}"\n'),
    ("[a]\nk = 1", f'[a]\nk = 1\n\n[team]\nurl = "{NEW}"\n'),
    ('[team]\r\nurl = ""\r\n', f'[team]\r\nurl = "{NEW}"\r\n'),
])
def test_set_team_url_edits_one_value(tmp_path, text, want):
    d = tmp_path / "d"                                   # 루트 conftest 가 tmp_path 에 제 폴더를 둔다
    d.mkdir()
    site = d / "site.toml"
    site.write_bytes(text.encode())
    assert installjoin.set_team_url(str(site), NEW) is True
    assert site.read_bytes().decode() == want and mode(site) == 0o600 and os.listdir(d) == ["site.toml"]
    assert installjoin.set_team_url(str(site), NEW) is False


def test_set_team_url_without_file(tmp_path):
    site = tmp_path / "none.toml"
    assert installjoin.set_team_url(str(site), NEW) is False and not site.exists()


@pytest.mark.parametrize("text", ['team = { url = "https://old" }\n', 'note = """\n[team]\n"""\nteam.url = "https://old"\n'])
def test_uneditable_site_prints_two_lines_before_the_code(w, server, text):
    w.root.mkdir()
    w.site.write_text(text)
    r = w.fail()
    assert "    [team]\n" in r.stdout and f'    url = "{server.url}"\n' in r.stdout
    assert str(w.site) in r.last and w.site.read_text() == text and server.code_live and not w.token.exists()


# ── 줄과 고칠 것 ──────────────────────────────────────────────────────

def test_new_command_phrase_is_in_two_lines_only():
    assert [k for k, v in installjoin.LINES.items() if NEW_CMD in v] == ["code_invalid", "no_token"]
    with open(SCRIPT, encoding="utf-8") as f:
        assert f.read().count(NEW_CMD) == 2


def _cli(*args, stdin=""):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, input=stdin, timeout=60)


def test_line_command():
    r = _cli("line", "joined", "login=alice", "release=95")
    assert (r.returncode, r.stdout) == (0, "팀에 이어졌다 — alice, r95\n")
    r = _cli("line", "no_token", "url=https://t.example/a=b")
    assert r.stdout == f"저장된 연결 토큰이 없다 — {NEW_CMD}: https://t.example/a=b/install\n"
    assert _cli("line", "nope").returncode == 2 and _cli("line", "joined").returncode == 2


@pytest.mark.parametrize("out, want", [
    ("팀 서버에 닿지 못했다(https://t): refused — [team] url 이 맞는지", "주소와 망을 확인하고 같은 명령을 다시 친다"),
    ("서버가 이 토큰을 받지 않는다(bad_token — 폐기됐거나", "서버가 이 연결 토큰을 받지 않는다. 같은 명령을 다시 친다"),
    ("합류하지 않았다 — 서버가 401(bad_token) 로 답했다.", "서버가 이 연결 토큰을 받지 않는다. 같은 명령을 다시 친다"),
    ("버전: 이 콘솔 r1(호환 1), 서버 r40(호환 5), 허용 호환 3 이상 — 갱신 필요",
     "이 버전을 팀 서버가 받지 않는다. 팀 관리자에게 알린다"),
    ("이 콘솔의 버전(1.0)이 서버가 받는 폭 밖이다", "이 버전을 팀 서버가 받지 않는다. 팀 관리자에게 알린다"),
    ("버전: … — 맞음\n합류하지 않았다 — 아무것도 바꾸지 않았다. 어긋난 것:\nissue 에 …",
     "위에 적힌 어긋난 것을 고치고 같은 명령을 다시 친다"),
    ("뭔가 다른 일", "위에 적힌 까닭을 고치고 같은 명령을 다시 친다"),
])
def test_fix_five_ways(out, want):
    assert installjoin.fix(out) == want
    r = _cli("fix", stdin=out)
    assert (r.returncode, r.stdout) == (0, want + "\n")


def test_fix_reads_what_team_check_really_prints(monkeypatch):
    """갈래를 가르는 글자가 `teamapi.check`·`teamsync` 의 실제 글과 어긋나면 여기서 진다."""
    import teamsync
    assert installjoin.fix(teamsync._join_fail(0, {"message": "x"})) == installjoin.FIX["net"]
    assert installjoin.fix(teamsync._join_fail(401, {"error": "bad_token"})) == installjoin.FIX["token"]
    assert installjoin.fix(teamsync._join_fail(426, {"error": "version"})) == installjoin.FIX["version"]
    with open(os.path.join(WD, "teamapi.py"), encoding="utf-8") as f:
        src = f.read()
    for mark in ("서버에 닿지 못했다", "이 토큰을 받지 않는다", "받는 폭 밖", "갱신 필요"):
        assert mark in src
    with open(os.path.join(WD, "teamsync.py"), encoding="utf-8") as f:
        assert "어긋난 것:" in f.read()


def test_hide_masks_secrets():
    assert not re.search("[Cno]{43}", installjoin.hide(f"a {CODE} b {OLD_TOKEN}, {NEW_TOKEN}"))
