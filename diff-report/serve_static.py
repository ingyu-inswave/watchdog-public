#!/usr/bin/env python3
"""`watchdog serve` 의 임시 파일 서버(이슈 #20757) — 주소 하나에 묶이고, 목록을 내지 않고, 하루 뒤 끝난다.

`python -m http.server` 는 모든 망에 묶여 서빙 자리의 리포트 목록까지 내주고 끝나지 않았다.

    serve_static.py <포트> --bind <IPv4> --directory <자리> --pidfile <경로> [--ttl <초>]

묶인 뒤에 pidfile 을 적는다(부르는 쪽이 이것으로 떴음을 안다). 시한은 pidfile 의 mtime 에서 세므로 `serve` 를
다시 부를 때 만지면 늘어난다. pidfile 이 없어지거나 다른 pid 를 가리켜도 끝난다.
"""
import argparse
import ipaddress
import os
import socketserver
import threading
import time
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

TTL_SEC = 24 * 60 * 60
CHECK_SEC = 30.0


class Handler(SimpleHTTPRequestHandler):
    """GET·HEAD 만 — 서빙 자리 안의 파일만 낸다. 폴더, 점 파일, 자리 밖으로 나가는 심링크는 404 다."""

    def send_head(self):
        if not self._is_served(self.translate_path(self.path)):
            self.send_error(HTTPStatus.NOT_FOUND)
            return None
        return super().send_head()

    def _is_served(self, path):
        base = os.path.realpath(self.directory)
        try:
            real = os.path.realpath(path)
            if not real.startswith(base + os.sep) or not os.path.isfile(real):
                return False
        except ValueError:      # 경로에 NUL
            return False
        # 물은 이름과 심링크를 푼 이름 둘 다 본다 — 점 파일을 가리키는 링크도 점 파일이다.
        parts = os.path.relpath(path, self.directory).split(os.sep) + os.path.relpath(real, base).split(os.sep)
        return not any(p.startswith(".") for p in parts)

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # `HTTPServer` 는 묶은 주소를 역방향으로 찾는다 — DNS 가 느리면 pidfile 이 늦어 `serve` 가 못 띄웠다고 본다.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def _current(pidfile, ttl):
    """pidfile 이 아직 나를 가리키고 시한이 남았나."""
    try:
        with open(pidfile, encoding="ascii") as f:
            mine = f.read().strip() == str(os.getpid())
        return mine and time.time() < os.stat(pidfile).st_mtime + ttl
    except (OSError, ValueError):
        return False


def _watch(server, pidfile, ttl):
    while _current(pidfile, ttl):
        time.sleep(max(0.1, min(CHECK_SEC, ttl / 10)))
    server.shutdown()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port", type=int)
    ap.add_argument("--bind", required=True)
    ap.add_argument("--directory", required=True)
    ap.add_argument("--pidfile", required=True)
    ap.add_argument("--ttl", type=float, default=TTL_SEC)
    a = ap.parse_args()
    # 빈 글은 모든 망이다 — 주소 글자만 받고 0.0.0.0 은 거절한다.
    try:
        wildcard = ipaddress.IPv4Address(a.bind).is_unspecified
    except ValueError:
        wildcard = True
    if wildcard:
        ap.error("--bind 는 모든 망이 아닌 IPv4 주소 하나여야 한다")
    directory = os.path.abspath(a.directory)
    server = Server((a.bind, a.port), partial(Handler, directory=directory))
    tmp = f"{a.pidfile}.{os.getpid()}"
    with open(tmp, "w", encoding="ascii") as f:
        f.write(f"{os.getpid()}\n")
    os.replace(tmp, a.pidfile)
    threading.Thread(target=_watch, args=(server, a.pidfile, a.ttl), daemon=True).start()
    server.serve_forever(poll_interval=0.2)
    server.server_close()
    # 시한으로 끝날 때만 제 pidfile 을 치운다 — 남의 것이 됐으면 둔다.
    try:
        with open(a.pidfile, encoding="ascii") as f:
            if f.read().strip() == str(os.getpid()):
                os.remove(a.pidfile)
    except OSError:
        pass


if __name__ == "__main__":
    main()
