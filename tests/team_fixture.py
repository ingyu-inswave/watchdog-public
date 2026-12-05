"""팀 동기화 시험 도우미(이슈 #2294 판 C) — 합류한 콘솔 DB 꾸리기, `FakeApi`, 망 흉내 셋.

뒤 Task 의 시험이 가져다 쓴다. DB 격리는 루트 conftest 가 한다(`tracker.DB_PATH`·`issue_report.REPORTS_DIR`·
`issue_file.FILES_DIR` 를 시험마다 `tmp_path` 로) — 시험은 `tracker.connect()` 만 부르면 된다."""
import http.server
import json
import socket
import threading

import teamapi
import teamrange
import teamschema
import tracker

RANGES = {"issue": [101, 20_000], "issue_report": [101, 2_000_000], "issue_decision": [101, 1_000_000],
          "issue_file": [101, 1_000_000], "human_todo": [101, 1_000_000],
          "issue_log": [101, 10_000_000], "issue_commit": [101, 10_000_000]}


def joined(conn, *, login="alice", pc="pcA0001", ranges=RANGES, epoch="e0"):
    """합류를 흉내 낸다 — `reserve`, 설정 다섯(`team.login`·`team.pc`·`team.ranges`·`team.epoch`·`team.cursor=0`).
    서버는 부르지 않는다. `ServerProc` 와 함께 쓰는 시험은 `epoch=srv.epoch` 를 넘긴다(아니면 모든 요청이 410
    `epoch_changed` 로 resync 부터 시작한다). 끝으로 판 C 의 표를 만들고 트리거를 깐다(`teamschema`)."""
    teamrange.reserve(conn)
    for key, value in (("team.login", login), ("team.pc", pc), (teamrange.RANGES_KEY, json.dumps(ranges)),
                       ("team.epoch", epoch), ("team.cursor", "0")):
        tracker.setting_set(conn, key, value)
    teamschema.ensure_tables(conn)
    teamschema.install(conn, ranges)
    return conn


class FakeApi:
    """`teamapi.call` 을 가짜로 바꾼다(`monkeypatch` 를 받는다). `observe=True` 면 그 아래 `teamapi._send` 만 바꿔 진짜
    `call` 이 가짜 답에 `teamver.observe` 를 돌린다(판 D — 판 상태 `team.link` 까지 재는 시험).

    `.on(method, path_prefix, code, body, headers=None)` 로 답을 쌓는다 — 요청은 방법이 같고 경로가 `path_prefix` 로
    시작하는 답 가운데 가장 긴 접두의 것에 닿는다. 같은 키에 여럿이면 차례로 나가고 마지막 하나는 되풀이한다.
    `.calls` 에 `(method, path, json_or_bytes, query, headers, timeout)` 을 남긴다. 맞는 답이 없으면
    `(0, {"error": "net"}, {})` — 못 닿음과 같다."""

    def __init__(self, monkeypatch, *, observe=False):
        self.calls = []
        self._answers = {}
        monkeypatch.setattr(teamapi, "_send" if observe else "call", self._call)

    def on(self, method, path_prefix, code, body, headers=None):
        self._answers.setdefault((method, path_prefix), []).append(
            (code, body, {k.lower(): v for k, v in (headers or {}).items()}))
        return self

    def _call(self, method, path, *, json=None, data=None, ctype=None, query=None, headers=None,
              timeout=teamapi.TIMEOUT):
        self.calls.append((method, path, json if json is not None else data, query, headers, timeout))
        best = None
        for (m, prefix), queue in self._answers.items():
            if m == method and path.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
                best = (prefix, queue)
        if best is None:
            return 0, {"error": "net", "message": "FakeApi: 맞는 답이 없다"}, {}
        queue = best[1]
        return queue.pop(0) if len(queue) > 1 else queue[0]


def leave_during(monkeypatch, method, path, code, body):
    """`method path` 요청이 날아가는 사이 다른 연결에서 `leave --purge --drop-unsent` 가 끝나고 `(code, body)` 가 온다
    (판 5 리뷰 — 그 응답이 지운 팀 행을 되살리지 않는지 잰다). 그 밖의 요청은 못 닿음. 부른 요청 목록을 돌려준다."""
    import teamsync  # 함수 안 — 이 도우미는 판 C 표만 깔고 동기화 모듈은 쓰는 시험만 싣는다
    calls = []

    def call(m, p, **_kw):
        calls.append((m, p))
        if (m, p) != (method, path):
            return 0, {"error": "net", "message": "leave_during: 맞는 답이 없다"}, {}
        other = tracker.connect()
        try:
            assert teamsync.leave(other, purge=True, drop_unsent=True)[0] == 0
        finally:
            other.close()
        return code, body, {}

    monkeypatch.setattr(teamapi, "call", call)
    return calls


def team_rows(conn):
    """팀 번호대에 매인 행 수 — `{표: 수}`(이슈·로그·결정·리포트·첨부·할 일)."""
    a, b = RANGES["issue"]
    out = {"issue": conn.execute("SELECT COUNT(*) FROM issue WHERE id BETWEEN ? AND ?", (a, b)).fetchone()[0]}
    for t in ("issue_log", "issue_decision", "issue_report", "issue_file", "human_todo"):
        out[t] = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE issue_id BETWEEN ? AND ?", (a, b)).fetchone()[0]
    return out


NO_TEAM_ROWS = {"issue": 0, "issue_log": 0, "issue_decision": 0, "issue_report": 0, "issue_file": 0, "human_todo": 0}


def team_issue(conn, iid, **cols):
    """서버에서 받은 것처럼 팀 번호대 이슈 한 행을 넣는다 — 보낼 칸에는 줄을 남기지 않는다. `sync_applying` 표가 있으면
    (`joined` 뒤) 그 한 행을 끼워 트리거를 막는다."""
    now = "2026-12-05T00:00:00"
    row = {"id": iid, "title": f"팀 이슈 {iid}", "created": now, "updated": now, **cols}
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    has_marker = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_applying'").fetchone()
    if has_marker:
        conn.execute("INSERT INTO sync_applying(tx) VALUES('fixture')")
    try:
        conn.execute(f"INSERT INTO issue({names}) VALUES({marks})", tuple(row.values()))
    finally:
        if has_marker:
            conn.execute("DELETE FROM sync_applying WHERE tx='fixture'")
    conn.commit()
    return iid


# ── 망 흉내 셋 ────────────────────────────────────────────────────────

def closed_port():
    """아무도 듣지 않는 포트 — 연결이 즉시 거절된다."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class HangServer:
    """받기만 하고 답하지 않는 서버 — 컨텍스트 관리자, `.url`. 매달림(읽기 시간 초과)을 흉내 낸다."""

    def __init__(self):
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self._conns = []
        self._stop = False
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}"
        self._thread = threading.Thread(target=self._accept, daemon=True)

    def _accept(self):
        self._sock.settimeout(0.2)
        while not self._stop:
            try:
                c, _ = self._sock.accept()
            except OSError:
                continue
            self._conns.append(c)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop = True
        self._thread.join(2)
        for c in self._conns:
            c.close()
        self._sock.close()


class Busy503Server:
    """모든 요청에 `503 {"error":"db_busy"}` + `Retry-After: 5` — 컨텍스트 관리자, `.url`."""

    def __init__(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def _busy(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                body = json.dumps({"error": "db_busy", "message": "busy"}).encode("utf-8")
                self.send_response(503)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Retry-After", "5")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _busy

            def log_message(self, *a):
                pass

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._srv.shutdown()
        self._srv.server_close()
