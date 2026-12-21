"""하위 프로세스 팀 서버 시험 도우미(이슈 #2294 판 C) — 콘솔 사본과 DB 가 따로인 서버를 띄운다.

`tests/server_api_fixture.Running` 은 시험 프로세스 안에 뜨고 `tracker.DB_PATH` 를 콘솔과 함께 쓰므로, 콘솔 사본과 서버
DB 가 따로여야 하는 판 C 의 통합 시험에는 못 쓴다. 여기는 `tmp/srv/` 아래 DB·리포트·첨부·site.toml 을 두고
`bin/watchdog-server serve` 를 하위 프로세스로 띄운다. 네트워크는 루프백뿐이다."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_BIN = os.path.join(WD, "bin", "watchdog-server")

_SEED = """
import json, sys
sys.path[:0] = [{wd!r}, {tests!r}]
from server import db
import server_api_fixture
conn = db.connect()
tokens = server_api_fixture.seed(conn)
conn.close()
print(json.dumps(tokens))
"""

FIRST_IDS = ("issue", "issue_report", "issue_decision", "issue_file", "human_todo", "issue_log", "issue_commit")


def _hold_port():
    """빈 포트를 잡아 둔 소켓 — 닫을 때까지 커널이 그 포트를 남에게(`bind(0)`, 나가는 연결) 주지 않는다. 듣지 않고
    `SO_REUSEADDR` 만 켰으므로 같은 옵션을 켜는 서버(`HTTPServer`)는 그 위에 선다. 고르고 바로 놓으면 씨앗을 심는 1~2초
    사이에 옆 시험이 같은 포트를 집어, 서버가 못 뜨거나 남의 서버가 401 로 답한다(이슈 #20602, 200번에 한 번)."""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    return s


class ServerProc:
    """하위 프로세스 서버 — `tmp/srv/` 아래 DB·리포트·첨부·site.toml(`[console] port` 는 빈 포트를 골라 적고
    `[server.first_ids]` 일곱 표 = 101). `python3 -I -c` 로 `server_api_fixture.seed` 를 부른 뒤
    `bin/watchdog-server serve` 를 환경변수(WATCHDOG_SITE·WATCHDOG_TRACKER_DB·WATCHDOG_REPORTS_DIR·WATCHDOG_FILES_DIR)로
    띄우고 `/api/v1/health` 가 200 일 때까지 기다린다(10초).

    `.url`, `.tokens`(alice·bob 평문), `.stop()`(SIGTERM), `.start()`(같은 DB·같은 포트로 다시), `.hang()`·`.resume()`
    (SIGSTOP·SIGCONT), `.db()`(읽기 연결), `.epoch`(뜬 뒤 `GET /me` 로 읽은 세대)."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "srv"
        self.root.mkdir(parents=True, exist_ok=True)
        self._held = _hold_port()           # `close()` 까지 — 껐다 켜는 사이(`stop`·`start`)에도 같은 포트를 지킨다
        self.port = self._held.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.db_path = str(self.root / "tracker.db")
        self.site = self.root / "site.toml"
        lines = ["[console]", 'bind = "127.0.0.1"', f"port = {self.port}", "", "[server.first_ids]"]
        lines += [f"{t} = 101" for t in FIRST_IDS]
        self.site.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.proc = None
        self.epoch = ""
        try:
            self.tokens = self._seed()
            self.start()
        except BaseException:
            self.close()
            raise

    def _env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
        env.update({"HOME": str(self.root / "home"), "WATCHDOG_SITE": str(self.site),
                    "WATCHDOG_TRACKER_DB": self.db_path, "WATCHDOG_REPORTS_DIR": str(self.root / "reports"),
                    "WATCHDOG_FILES_DIR": str(self.root / "files"),
                    "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""})
        return env

    def _seed(self):
        code = _SEED.format(wd=WD, tests=os.path.join(WD, "tests"))
        p = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=self._env(),
                           timeout=60)
        if p.returncode != 0:
            raise RuntimeError(f"서버 씨앗 실패: {p.stderr}")
        return json.loads(p.stdout.strip().splitlines()[-1])

    def _get(self, path, token=None, timeout=2):
        req = urllib.request.Request(self.url + "/api/v1" + path)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())

    def start(self):
        """띄운다(이미 떠 있으면 아무것도 안 한다) — health 가 200 일 때까지 10초 기다린다."""
        if self.proc is not None and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen([sys.executable, SERVER_BIN, "serve"], env=self._env(),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=WD)
        deadline = time.time() + 10
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"서버가 떠 있지 못하다(rc={self.proc.returncode})")
            try:
                if self._get("/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            self.stop()
            raise RuntimeError("서버 health 가 10초 안에 안 선다")
        self.epoch = self._get("/me", self.tokens["alice"])[1]["epoch"]

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGCONT)      # 멈춘 채면 SIGTERM 이 안 먹는다
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        self.proc = None

    def hang(self):
        self.proc.send_signal(signal.SIGSTOP)

    def resume(self):
        self.proc.send_signal(signal.SIGCONT)

    def db(self):
        """서버 DB 읽기 연결 — 부르는 쪽이 닫는다."""
        from server import db
        return db.connect_ro(self.db_path)

    def close(self):
        self.stop()
        self._held.close()


def console_site(tmp_path, monkeypatch, srv, who="alice"):
    """콘솔 쪽 site.toml(`[team] url`·`token_file`) + 토큰 파일(600) — `WATCHDOG_SITE` 를 그리로 돌리고 사이트 캐시를
    비운다. 토큰 파일 경로를 돌려준다."""
    import sitecfg
    token = tmp_path / "team-token"
    token.write_text(srv.tokens[who] + "\n", encoding="utf-8")
    os.chmod(token, 0o600)
    site = tmp_path / "console-site.toml"
    site.write_text(f'[team]\nurl = "{srv.url}"\ntoken_file = "{token}"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    return token
