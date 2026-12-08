"""`/show/` 대리 시험용 작은 앱 서버(이슈 #20059 판 2 Task 5) — 시험 파일이 아니라 도우미다.

`127.0.0.1:0` 에만 뜬다. 로그인(쿠키 둘·응답 머리 토큰), 쿠키로 답하는 끝점, 302 두 꼴, PUT·DELETE, SSE(시험이 건
`release` 를 기다렸다가 둘째 사건을 보낸다), 캐시 머리가 다른 CSS·그림을 낸다. 받은 요청은 `requests` 에
(메서드, 경로, 머리 dict) 로 쌓인다.
"""
import gzip
import http.cookies
import http.server
import json
import threading


class ShowApp:
    def __init__(self, extra_html=""):
        self.requests = []
        self.release = threading.Event()
        self.extra_html = extra_html
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def _record(self):
                app.requests.append((self.command, self.path, dict(self.headers.items())))

            def _cookies(self):
                jar = http.cookies.SimpleCookie()
                try:
                    jar.load(self.headers.get("Cookie") or "")
                except http.cookies.CookieError:
                    return {}
                return {k: m.value for k, m in jar.items()}

            def _out(self, code, body=b"", ctype="text/plain", headers=()):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, code, obj, headers=()):
                self._out(code, json.dumps(obj).encode(), "application/json", headers)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n).decode("utf-8") if n else ""

            def do_GET(self):
                self._record()
                p = self.path
                if p == "/app/":
                    page = ('<!doctype html><html><head><title>t</title>'
                            '<link href="/app/a.css" rel="stylesheet"></head><body>'
                            '<img src="/app/i.png">'
                            f'<a href="http://127.0.0.1:{app.port}/app/me">me</a>{app.extra_html}</body></html>')
                    return self._out(200, page.encode(), "text/html; charset=utf-8", (("ETag", '"v1"'),))
                if p == "/app/me":
                    sid = self._cookies().get("sid")
                    return self._json(200, {"who": sid}) if sid else self._json(401, {"who": None})
                if p == "/app/go":
                    return self._out(302, headers=(("Location", "/app/me"),))
                if p == "/app/go2":
                    return self._out(302, headers=(("Location", f"http://127.0.0.1:{app.port}/app/me"),))
                if p == "/app/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(b"data: one\n\n")
                    self.wfile.flush()
                    app.release.wait(10)
                    self.wfile.write(b"data: two\n\n")
                    return None
                if p == "/app/a.css":
                    return self._out(200, b"body{background:url(/app/bg.png)}", "text/css",
                                     (("Cache-Control", "max-age=999999"),))
                if p == "/app/i.png":
                    return self._out(200, b"\x89PNG-fixture", "image/png", (("Cache-Control", "no-cache"),))
                if p == "/app/c.png":
                    return self._out(200, b"PNG-cached", "image/png", (("Cache-Control", "max-age=60"),))
                if p == "/app/z.js":
                    return self._out(200, gzip.compress(b"1;", mtime=0), "text/javascript",
                                     (("Cache-Control", "max-age=60"), ("Content-Encoding", "gzip")))
                return self._out(404, b"nope")

            def do_HEAD(self):
                self._record()
                return self._out(200, b"x" * 10, "text/plain", (("Cache-Control", "max-age=60"),))

            def do_POST(self):
                self._record()
                if self.path == "/app/login":
                    who = self._body() or "anon"
                    return self._json(200, {"ok": True}, (("Set-Cookie", f"sid={who}-1; Path=/app; HttpOnly"),
                                                         ("Set-Cookie", "XSRF=x1; Path=/"),
                                                         ("X-Auth-Token", "t1")))
                return self._json(200, {"method": "POST", "body": self._body()})

            def _item(self):
                self._record()
                body = self._body()
                if not self._cookies():
                    return self._json(401, {})
                return self._json(200, {"method": self.command, "body": body})

            do_PUT = do_DELETE = do_PATCH = _item

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self._th = None

    def start(self):
        self._th = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._th.start()
        return self

    def stop(self):
        if self._th is None:
            return
        self.release.set()
        self.srv.shutdown()
        self.srv.server_close()
        self._th.join(5)
        self._th = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *_exc):
        self.stop()

    def seen(self, method, path):
        """받은 요청 가운데 (메서드, 경로) 가 맞는 것들의 머리 dict 목록."""
        return [h for m, p, h in self.requests if m == method and p == path]
