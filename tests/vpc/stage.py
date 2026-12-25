"""콘솔이 서는 관제소 PC — 장면 시험들이 함께 쓰는 몸통이다(이슈 #20676). 콘솔을 띄우고 브라우저처럼 묻고 누른다. 부르는 쪽이 `tower` 를 둔다."""
import contextlib
import http.client
import json
import socket
import time
import urllib.parse

import vpc

GEN, TOKEN = 3, "vpc-token"
# 화면 미리보기 포트만 바꿔 끼운다. 루프백을 이 기계와 함께 써서 8100 은 남의 것일 수 있다
CONSOLE = "import runpy, sys\nimport config\nconfig.PREVIEW_PORT = int(sys.argv[1])\nrunpy.run_path({!r}, run_name='__main__')"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Office:
    """`Stage(Office)` 가 `tower`(PC)를 두고 `site` 를 부른 뒤 `start_console` 한다."""

    @staticmethod
    def own(pc, here):
        pc.py("import owner\nowner.write(sys.argv[1] == 'True', int(sys.argv[2]), 'tower')", here, GEN)

    def site(self, url="http://127.0.0.1"):
        """콘솔의 포트를 정하고 사이트 설정과 토큰을 쓴다. `url` 은 명령이 콘솔을 찾는 주소의 앞이다."""
        self.port, self.preview = free_port(), free_port()
        self.tower.write(".watchdog/token", TOKEN)
        self.tower.write(".watchdog/site.toml", f'[console]\nbind = "127.0.0.1"\nport = {self.port}\nurl = "{url}:{self.port}"\n'
                                                '[claude]\nrun_ssh = "local"\n')

    def start_console(self):
        self.console = self.tower.spawn(self.tower.py_argv(CONSOLE.format(vpc.CODE + "/console.py"), self.preview), "console", env={
            "WATCHDOG_TIMERLESS": "0", "WATCHDOG_PLUGINS": "", "PYTHONPYCACHEPREFIX": vpc.HOME + "/.cache/pyc"})
        t0 = time.monotonic()

        def up():
            assert self.console.poll() is None, f"콘솔이 죽었다\n{self.console.text()[-3000:]}"
            with contextlib.suppress(OSError, http.client.HTTPException):
                return self.get("/issues")[0] == 200
        vpc.wait(up, 90, "콘솔이 첫 화면을 내는 것")
        return time.monotonic() - t0

    def _ask(self, method, path, body=None, head=()):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            c.request(method, path, body, {"User-Agent": "HeadlessChrome vpc", **dict(head)})
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path):
        return self._ask("GET", path)

    def post(self, path, **form):
        return self._ask("POST", path, urllib.parse.urlencode({"token": TOKEN, **form}), {
            "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})

    def send(self, iid, sid, text, *files, **more):
        """대화의 보내기 한 번 → (코드, 답). `files` 는 `(이름, 바이트)`, `more` 는 폼의 다른 칸이다."""
        def part(head, data):
            return b'--vpc\r\nContent-Disposition: form-data; ' + head.encode() + b"\r\n\r\n" + data + b"\r\n"
        body = [part(f'name="{k}"', v.encode()) for k, v in (("token", TOKEN), ("sid", sid), ("text", text), *more.items())]
        body += [part(f'name="img"; filename="{n}"\r\nContent-Type: application/octet-stream', data) for n, data in files]
        code, got = self._ask("POST", f"/issues/{iid}/sessionchat", b"".join(body) + b"--vpc--\r\n", {
            "Content-Type": "multipart/form-data; boundary=vpc", "Accept": "application/json"})
        return code, json.loads(got)
