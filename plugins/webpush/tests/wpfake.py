"""웹 푸시 플러그인 시험의 가짜 팀 웹 푸시 서버 — `127.0.0.1` 임의 포트에 띄워 받은 요청을 적고 정해 둔 답을 낸다.

`answers[(메서드, 경로)] = (상태, 본문 dict|None)` 로 답을 정한다. 정하지 않은 경로는 404 `{"code": "NOT_FOUND"}`.
받은 요청은 `seen` 에 `{method, path, query, headers, body}` 로 쌓인다(경로는 API 접두를 뗀 꼴).
"""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import wpapi

FAKE_TOKEN = "fake-webpush-token-for-tests"


class Fake:
    def __init__(self):
        self.answers = {}
        self.seen = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                u = urllib.parse.urlsplit(self.path)
                head = "/push" + wpapi.API_PREFIX       # 서버 주소(`…/push`) + API 접두
                path = u.path[len(head):] if u.path.startswith(head) else u.path
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                fake.seen.append({"method": self.command, "path": path,
                                  "query": dict(urllib.parse.parse_qsl(u.query)),
                                  "headers": {k.lower(): v for k, v in self.headers.items()},
                                  "body": json.loads(raw) if raw else None})
                status, obj = fake.answers.get((self.command, path), (404, {"code": "NOT_FOUND"}))
                data = b"" if obj is None else json.dumps(obj).encode()
                self.send_response(status)
                if data:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                if data:
                    self.wfile.write(data)

            do_GET = do_PUT = do_POST = do_DELETE = _do

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/push" % self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=5)


def env(monkeypatch, tmp_path, server, token=FAKE_TOKEN, prefix="wd-test"):
    """시험용 설정 — env 로 다섯 칸을 세우고 가짜 토큰 파일을 쓴다. 물려받은 `WATCHDOG_WEBPUSH_*` 는 덮는다."""
    tok = tmp_path / "webpush-token"
    tok.write_text(token + "\n" if token else "", encoding="utf-8")
    for k, v in {"SERVER": server, "EDGE_APP_ID": "Edge.Test", "WEB_APP_ID": "watchdog-web",
                 "TOKEN_FILE": str(tok), "DEVICE_PREFIX": prefix,
                 "QUEUE": str(tmp_path / "webpush-close.json"), "EVENTS": str(tmp_path / "webpush-events.log"),
                 "CARD": str(tmp_path / "webpush-card.json")}.items():
        monkeypatch.setenv(f"WATCHDOG_WEBPUSH_{k}", v)
    return tok


def no_env(monkeypatch):
    """설정 없음 — 물려받은 env 를 지운다(사이트 설정은 루트 conftest 가 없는 파일로 고정한다)."""
    for k in wpapi.KEYS:
        monkeypatch.delenv(f"WATCHDOG_WEBPUSH_{k.upper()}", raising=False)
