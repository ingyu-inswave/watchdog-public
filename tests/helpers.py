"""테스트 공용 헬퍼."""
import ast
import contextvars
import json
import os
import pathlib
import re
import socket
import time
from urllib.parse import urlsplit


def close_listener(sock, thread, timeout=5.0):
    """다른 스레드가 `accept()` 에 막혀 있는 듣는 소켓을 닫는다 — 깨우고, 끝나기를 기다린 뒤 fd 를 놓는다.

    `close()` 만 하면 막힌 `accept(fd)` 가 남는다. 그 번호를 다음 시험의 콘솔 소켓이 다시 받고 커널이 시그널 뒤
    시스템 콜을 되풀이하면, 남은 스레드가 **남의 소켓**에서 연결을 가로채 그 시험이 응답을 못 받는다(이슈 #20122)."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    thread.join(timeout)
    sock.close()
    assert not thread.is_alive(), "듣는 스레드가 안 끝났다"


def log_lines(path, n, timeout=10.0):
    """감사 로그(`console.OPS_LOG`)에 다 적힌 줄이 `n` 개 설 때까지 기다려 줄 목록을 낸다.

    여러 길(`/fresh`·플러그인 GET·`_send_bytes` 뒤 `_log`)은 응답을 **보낸 뒤** 처리 스레드가 줄을 적는다. 응답을 받자마자
    파일을 읽으면 줄이 아직 없거나, 요청마다 스레드가 따로라 앞 요청의 줄이 뒤 요청보다 늦게 선다. 차례를 재는 시험은
    요청마다 이것으로 그 줄을 기다린 뒤 다음 요청을 보낸다(이슈 #20143 — 머지 게이트에서 세 번 흔들렸다). 기한이 지나면
    그때까지 선 줄을 내고, 판정은 부르는 쪽 assert 가 한다. 쓰다 만 끝 줄(줄바꿈 전)은 세지 않는다."""
    import os
    import time
    end = time.monotonic() + timeout
    while True:
        text = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                text = f.read()
        lines = text.split("\n")[:-1]
        if len(lines) >= n or time.monotonic() >= end:
            return lines
        time.sleep(0.01)


def this_thread_only(fn):
    """`fn` 을 이 시험의 스레드가 부를 때만 돌리는 대역. 다른 스레드가 부르면 아무것도 하지 않는다.

    `console._log` 처럼 모듈 전역을 `monkeypatch` 로 갈아 끼우면 같은 프로세스의 **모든 스레드**가 그 대역을 부른다.
    `LiveConsole` 은 끌 때 처리 스레드를 기다리지 않고(`ThreadingHTTPServer` 의 daemon 스레드), 여러 길은 응답을 보낸
    **뒤에** `_log` 를 부른다. 부하 때 앞 시험의 처리 스레드가 늦게 깨면 그 줄이 다음 시험의 목록에 섞인다 —
    `logged == [206]` 이 `[200, 206]` 이 되어 공개 발행이 빨갰다(이슈 #20081). 소켓 없이 `do_GET` 을 직접 태우는 시험은
    대역을 이것으로 감싼다."""
    import threading
    me = threading.get_ident()

    def stand_in(*a, **k):
        if threading.get_ident() == me:
            return fn(*a, **k)
        return None
    return stand_in


class ThisThreadStderr:
    """이 시험의 스레드가 쓴 stderr 만 모으고, 다른 스레드가 쓴 글은 원래 stderr 로 흘려 보낸다.

    `capsys` 는 모든 스레드의 `sys.stderr` 쓰기를 모은다 — 앞 시험의 늦은 처리 스레드가 남긴 traceback 이 이 시험의
    「traceback 없음」 단언을 깨뜨린다(이슈 #20081). `monkeypatch.setattr(sys, "stderr", ThisThreadStderr(sys.stderr))`
    로 끼우고 `.text()` 로 읽는다. **시험 본체 안에서 끼운다** — 고정구(fixture)에서 끼우면 pytest 가 본체에 들어갈 때
    `sys.stderr` 를 자기 포획으로 되돌려 대역이 아무것도 못 받고, 「traceback 없음」 단언이 늘 초록이 된다."""

    def __init__(self, real):
        import threading
        self._real, self._me, self._parts = real, threading.get_ident(), []

    def write(self, s):
        import threading
        if threading.get_ident() == self._me:
            self._parts.append(s)
            return len(s)
        return self._real.write(s)

    def flush(self):
        self._real.flush()

    def text(self):
        return "".join(self._parts)


# payload 안의 시각 문구를 찾는 한 벌(이슈 #146 D4, 독립 리뷰 W8). 옛 그물은
# `09:00`·`18:00` **글자 두 개**만 봤다 — 야간 3종이 들어오며 `00:00`·`06:00`
# 이 그 밖으로 떨어졌고, 앞으로 어떤 시각이 들어와도 같은 사각이 생긴다.
# 그래서 `HH:MM` 이라는 **모양**으로 본다.
#
# 앞뒤 lookaround 는 숫자·점을 배제한다 — `192.0.2.8:8097` 같은 주소가
# 시각으로 잡히면 그물이 거짓말을 시작하고, 거짓말하는 그물은 곧 지워진다.
CLOCK_RE = re.compile(r"(?<![\d.])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d.])")


def clocks_in(text):
    """그 글에 든 시각 문구 전부(없으면 빈 목록)."""
    return [m.group(0) for m in CLOCK_RE.finditer(text or "")]


def css_rule(css, sel):
    """CSS 에서 `sel{…}` 한 덩어리만 떼어 온다.

    통짜 문자열 검사로는 **다른 규칙이 같은 글자를 들고 있으면 통과한다** —
    실제로 `.glabel` 의 고정을 지운 변이가 `.seclab .sk` 의 같은 선언 덕에
    초록이었다(2026-08-18 변이 주입 실측). 선행 개행으로 앞이 더 긴 선택자
    (`.gscale .glabel`)도 배제한다."""
    i = css.index("\n" + sel + "{")
    return css[i:css.index("}", i)]


def media_block(css, head):
    """`head`(예: `"@media (min-width:1180px){"`)로 여는 블록의 **본문만** 괄호
    짝을 맞춰 잘라 온다 — `css.split(head, 1)[1]` 처럼 "그 뒤부터 파일 끝까지"
    로 자르면 "그 블록 **안**에 있다" 와 "그 블록이 열린 **뒤** 어딘가에 있다"
    가 안 갈린다(이슈 #746 판 2 fix round 1, I4 — 켬 규칙을 그 블록 밖 CSS 끝
    덩이로 옮기는 변이가 꼬리-비교 그물에서 초록이었다). test_keys.py 의
    `test_rail_badge_rule_lives_in_the_1180_block` 과 test_codeview.py 의 P9
    CSS 순서 그물이 함께 쓴다 — 복사본을 두지 않는다."""
    i = css.index(head) + len(head)
    depth, j = 1, i
    while depth:
        depth += {"{": 1, "}": -1}.get(css[j], 0)
        j += 1
    return css[i:j]


# 셸 자산 참조 — `page()` 가 내는 두 형태(이슈 #356). 이름은 내용 해시라
# 본문이 한 글자만 달라져도 같이 갈린다.
_ASSET_REF_RE = re.compile(
    r'<link rel="stylesheet" href="/assets/([^"]+)">'
    # 키 스크립트는 `data-*` 속성(`data-promo`·`data-hk-old`, #20145 판 2)을 단다 — 그런 참조도 본문으로 되돌린다
    r'|<script src="/assets/([^"]+)"(?: data-[a-z-]+="[^"]*")*></script>')


def inline_assets(html):
    """셸 자산 참조를 **본문으로 되돌린** HTML.

    CSS·JS 가 `/assets/<해시>.<ext>` 로 빠지면서(이슈 #356) `X_JS in html` 로
    재던 그물이 통째로 거짓 음성이 됐다 — 실리는데 글자가 없다. 그렇다고
    단언을 "URL 이 있나"로 낮추면 **번들에서 조각이 빠져도 초록**이라 그물이
    죽는다. 그래서 참조를 따라가 실제 본문을 제자리에 끼운다: 무엇이 실리는지도,
    어떤 순서로 실리는지도 종전 그대로 잴 수 있다.

    이름을 못 찾으면 참조를 **그대로 둔다** — 단언이 빨개지는 쪽이 맞다."""
    import ui

    def sub(m):
        name = m.group(1) or m.group(2)
        got = ui.shell_asset(name)
        if got is None:
            return m.group(0)
        text = got[0].decode()
        return (f"<style>{text}</style>" if m.group(1)
                else f"<script>{text}</script>")

    return _ASSET_REF_RE.sub(sub, html)


# web/*.js — ui.py 에서 파일로 옮긴 셸 스크립트(이슈 #735). 소스 글자를 훑는 그물이
# `*.py` 만 읽으면 옮겨 온 블록이 그 그물 밖으로 **조용히** 빠진다. 그물은 초록인
# 채로 그 블록을 한 글자도 안 잰다. 그래서 목록을 한 곳에서 낸다.
WEB_DIR = pathlib.Path(__file__).resolve().parent.parent / "web"


_PLUGIN_ROOTS = (WEB_DIR.parent / "plugins",
                 WEB_DIR.parent.parent / "watchdog-personal")


def plugin_web_dirs(roots=_PLUGIN_ROOTS):
    """플러그인 `<root>/<이름>/web/` 디렉터리 목록(팀 `plugins/`, 개인 `watchdog-personal/`).
    아직 하나도 없어도 빈 목록이다 — 첫 `web/` 은 판 G 의 `caldrag.js`."""
    return [d for r in roots for d in sorted(pathlib.Path(r).glob("*/web"))
            if d.is_dir()]


def web_js_files():
    """`web/` 아래 .js 전부(플러그인 `web/` 포함), 이름순 `pathlib.Path` 목록.
    루트 `web/` 의 메시지 이름은 `"web/" + p.name` 이다."""
    return sorted(WEB_DIR.glob("*.js")) + [
        p for d in plugin_web_dirs() for p in sorted(d.glob("*.js"))]


def web_css_files():
    """`web/` 아래 .css 전부(이슈 #738 — `ui.CSS` 가 `web/shell.css` 로 옮겨 왔다).
    `*.py` 만 훑는 CSS 그물이 이 목록을 같이 봐야 공통 CSS 가 그물 밖으로 안 빠진다."""
    return sorted(WEB_DIR.glob("*.css")) + [
        p for d in plugin_web_dirs() for p in sorted(d.glob("*.css"))]


def login_gate(monkeypatch):
    """팀 서버의 문지기 흉내(이슈 #20683) — 로그인이 끊긴 동안(`gate["off"]`) 모든 요청을 `302 /login?next=` 로 돌려보내고 로그인 화면은
    200 이다(`server/relay.py` `_gate`). 브라우저 쪽에서는 `/__gate?off=1`·`?off=0` 으로 끊고 잇는다. 막은 POST 는 `gate["posts"]` 에 적는다."""
    import urllib.parse

    import console
    import ui
    gate = {"off": False, "posts": []}
    get, post = console.Handler.do_GET, console.Handler.do_POST

    def away(self):
        self.send_response(302)
        self.send_header("Location", "/login?next=" + urllib.parse.quote(self.path, safe=""))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_get(self):
        if self.path.startswith("/__gate"):
            gate["off"] = self.path.endswith("=1")
            return self._send(200, "ok")
        if self.path.startswith("/login"):
            return self._send(200, ui.page("로그인", "<h1>로그인</h1>"))
        return away(self) if gate["off"] and not self.path.startswith("/assets/") else get(self)

    def do_post(self):
        if not gate["off"]:
            return post(self)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        gate["posts"].append(self.path)
        return away(self)

    monkeypatch.setattr(console.Handler, "do_GET", do_get)
    monkeypatch.setattr(console.Handler, "do_POST", do_post)
    return gate


class LiveConsole:
    """콘솔을 진짜 소켓에 띄워 라우트를 **지나가며** 재는 그물.

    렌더 함수를 직접 부르는 테스트는 `do_GET` 의 분기(경로 허용목록·쿼리
    전달)를 한 줄도 안 지난다 — 라우트가 인자를 빠뜨려도 초록이다.
    """

    def __init__(self):
        import http.server
        import threading

        import console
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   console.Handler)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever,
                                       kwargs={"poll_interval": 0.05},
                                       daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=5)

    def get(self, path):
        """(status, 본문 텍스트). 4xx/5xx 도 예외 없이 그대로 돌려준다."""
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def ready_list(self, timeout=60.0):
        """세션 목록을 다 모을 때까지 기다린다 — 브라우저를 열기 전에 부른다(이슈 #20641).

        갓 뜬 콘솔의 첫 이슈 목록에는 「모으는 중」 표식(`data-pending`)이 있고, 화면은 그것을 보고 5초 뒤 목록을 스스로 한 번
        더 간다(web/flow.js `chase`). 그 갈기가 느린 기계에서 시험의 누름과 겹치면 누름이 먹히거나 편 줄이 접힌다."""
        import time
        end = time.monotonic() + timeout
        while "data-pending" in self.get("/issues/flow")[1]:
            assert time.monotonic() < end, "세션 목록을 못 모았다"
            time.sleep(0.05)

    def get_raw(self, path, headers=None):
        """(status, Location, 본문) — **302 를 따라가지 않는다.**

        `get()` 은 urlopen 이 리다이렉트를 자동으로 따라가므로 "302 를 냈는지"
        를 못 잰다. 상태를 바꾸고 돌려보내는 GET(알림함 읽음 링크 등)은 이걸 쓴다.
        `headers` 는 요청 머리(브라우저가 싣는 `Sec-Fetch-*` 를 흉내 낼 때)."""
        import urllib.error
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(self.base + path, headers=dict(headers or {}))
        try:
            with opener.open(req, timeout=10) as r:
                return r.status, r.headers.get("Location", ""), \
                    r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location", ""), \
                e.read().decode("utf-8", "replace")

    def post(self, path, fields, token=""):
        import urllib.error
        import urllib.parse
        import urllib.request
        data = dict(fields)
        if token:
            data.setdefault("token", token)
        req = urllib.request.Request(
            self.base + path, method="POST",
            data=urllib.parse.urlencode(data, doseq=True).encode())
        req.add_header("Content-Type", "application/x-www-form-urlencoded")

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw):
                return None                     # 302 를 그대로 보고 싶다

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(req, timeout=10) as r:
                return r.status, r.headers.get("Location", ""), \
                    r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Location", ""), \
                e.read().decode("utf-8", "replace")

    def request(self, method, path, headers=None, body=b""):
        """(status, 헤더 dict — 이름 소문자, 본문 텍스트). 리다이렉트를 안 따라간다.

        `get`·`post` 는 urllib 라 헤더를 반만 돌려주고 본문을 폼으로 싸 버린다 —
        라우트 표(이슈 #737)의 골든은 **아무 메서드·아무 본문·아무 헤더**로 찔러
        상태·형식·Location 을 재야 한다. 그래서 http.client 를 직접 쓴다.
        `Content-Length` 를 헤더로 주면 그 값이 이긴다(본문 없이 상한 초과를
        선언해 413 을 재는 용도 — 서버는 본문을 안 읽고 끊는다)."""
        import http.client
        import urllib.parse
        port = urllib.parse.urlparse(self.base).port
        hdrs = dict(headers or {})
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            if any(k.lower() == "content-length" for k in hdrs):
                conn.putrequest(method, path)
                for k, v in hdrs.items():
                    conn.putheader(k, v)
                conn.endheaders()
                if body:
                    conn.send(body)
            else:
                conn.request(method, path, body=body if method != "GET" else None,
                             headers=hdrs)
            r = conn.getresponse()
            data = r.read()
            return (r.status, {k.lower(): v for k, v in r.getheaders()},
                    data.decode("utf-8", "replace"))
        finally:
            conn.close()


def issue_action_dispatch(action):
    """동작 표(이슈 #737)가 `/issues/7/<action>` 폼 POST 를 어느 issues 핸들러로
    보내는지 **실제로 불러** 잰다 — 부른 핸들러 이름 목록을 돌려준다.

    옛 그물은 `elif action == "X":` 소스 글자를 쟀다. 표로 바뀐 뒤엔 글자가 없고,
    글자가 있어도 배선이 맞다는 증거는 아니었다. 표의 핸들러를 전부 기록기로
    바꿔 끼우고 `console.issue_form_action` 을 지나가게 한다 — handle_update 가
    불리면 목록에 그 이름이 찍혀 "catch-all 로 샜다" 가 그대로 보인다."""
    import console
    import issues
    called = []
    saved = {}

    def _rec(name):
        def _f(iid, form):
            called.append(name)
            return 200, "", ""
        return _f
    try:
        for name in set(console.ISSUE_FORM_ACTIONS.values()):
            saved[name] = getattr(issues, name)
            setattr(issues, name, _rec(name))
        iid, act = console.parse_issue_path(f"/issues/7/{action}")
        console.issue_form_action(iid, act, {})
    finally:
        for name, fn in saved.items():
            setattr(issues, name, fn)
    return called


def issue_actions_after_token_check():
    """`_do_post` 의 `/issues/` 버킷에서 동작 표 호출이 폼 토큰 검사 **뒤**에
    있는지 — 앞이면 무토큰 요청이 동작을 실행한다. 주석 줄은 뺀다."""
    import inspect
    import re

    import console
    body = inspect.getsource(console).split("def do_POST", 1)[1]
    blocks = re.split(r"\n            elif |\n            if ", body)
    # `/issues/new` 는 라우트 표로 옮겼다(이슈 #2344 판 3) — 버킷 표지는 이웃 컬렉션 경로 `/issues/reorder` 다
    issue_blocks = [b for b in blocks if 'u.path == "/issues/reorder"' in b]
    assert len(issue_blocks) == 1, len(issue_blocks)
    blk = "\n".join(l for l in issue_blocks[0].splitlines()
                    if not l.strip().startswith("#"))
    i_tok = blk.find("auth.form_ok(provided)")
    i_call = blk.find("issue_form_action(")
    return 0 <= i_tok < i_call


DEVLS_HEADER = "구분  slot  포트  HZ    상태    PID  최종사용    소유        worktree"


def fake_dev_ls(repo, *rows):
    """임시 저장소에 `bin/dev-ls` 대역을 심는다 — 실제 표 형식 그대로 낸다.

    `worktree_archive.safe_to_remove` 는 spec §4.2 대로 dev 슬롯을 확인하고,
    확인이 안 되면 **거절**한다(fail-closed). 임시 저장소엔 `bin/dev-ls` 가
    없어 제거 경로를 도는 테스트는 이 대역이 필요하다. 행 형식은 2026-08-21
    실측 출력 그대로다(오른쪽부터 `상태 PID 최종사용 소유 worktree`):

        fake_dev_ls(repo)                          # 슬롯 없음
        fake_dev_ls(repo, "  0  8180  5800  실행중  1234  2026-08-21  -  wt")
    """
    import os
    import stat

    bin_dir = os.path.join(str(repo), "bin")
    os.makedirs(bin_dir, exist_ok=True)
    path = os.path.join(bin_dir, "dev-ls")
    body = "\n".join(["[dev-ls] registry: fake", DEVLS_HEADER, *rows])
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\ncat <<'EOF'\n" + body + "\nEOF\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP
             | stat.S_IXOTH)
    return path


def dev_ls_row(worktree_path, state="실행중", owner="-", slot="0"):
    """`bin/dev-ls` 한 줄 — worktree 칸은 실제 출력과 같게 basename 이다."""
    import os

    name = os.path.basename(os.path.normpath(str(worktree_path)))
    return (f"      {slot}     8180  5800  {state}    4242  2026-08-21  "
            f"{owner}           {name}")


def fake_job(monkeypatch, key, item=None):
    """`batch.CATALOG` 에 가짜 잡 한 줄을 넣는다(판 D, 결정 947.21) — 테스트가 끝나면 빠진다.

    핵심 테스트가 「아무 session 잡이면 되는 자리」에 플러그인 잡 키(`edge-push` 등)를 쓰면
    그 플러그인을 끈 설치에서 깨지고, 플러그인 잡의 내용이 바뀔 때 무관한 핵심 테스트가 따라
    흔들린다. 기본 `item` 은 게이트·발사 후 훅이 없는 평범한 session 잡이다. 돌려주는 것은
    넣은 `item` 이다."""
    import batch
    item = dict(item) if item is not None else {
        "name": f"가짜 잡 {key}", "action": "session",
        "seed": [("0,1,2,3,4", "09:00")], "payload": f"가짜 잡 {key} 의 지시문."}
    monkeypatch.setitem(batch.CATALOG, key, item)
    return item


def mark_catalog_registered(conn):
    """이 DB 에서 **카탈로그 등록을 이미 마쳤다**고 표시한다(이슈 #164).

    `batch.ensure_catalog_jobs` 는 tick·화면 조회 양쪽에서 도는 자동 등록이라,
    잡을 손으로 두 개만 만들어 두고 재는 테스트는 그 둘 옆에 카탈로그 전
    항목이 함께 서 버린다 — 재려던 성질("고아 잡은 `_fire` 까지 안 간다",
    "카드는 두 장이다")이 그 소음에 묻힌다.

    단언을 느슨하게 푸는 대신 **전제를 명시**한다: 등록은 이미 끝났고 이
    테스트가 만든 잡이 이 DB 의 전부다."""
    import batch
    import tracker
    for key in batch.CATALOG:
        tracker.setting_set(conn, batch.register_marker_key(key), "1")


# ── 모듈 소스 훑기(이슈 #715 그물 공용) ────────────────────────────────
#
# `tests/test_link_refs.py` 와 `tests/test_issue_link_net.py` 가 같은 목록·같은
# AST 훑기를 쓴다. 한 벌만 둔다 — 두 벌이면 한쪽만 넓히는 날 다른 쪽이 조용히
# 옛 시야로 남는다.

# 저장소를 통째로 걸을 때 내려가지 않는 디렉터리 — 원래 체크아웃에는 다른 세션의 워크트리(`.claude/worktrees`·
# `.worktrees`)가 들어 있어, 걸으면 남의 판 코드로 시험이 갈리고 몇 분씩 걸린다(이슈 #20536).
TREE_SKIP = frozenset({".git", ".claude", ".worktrees", "node_modules", "__pycache__"})


def tree_py(root):
    """`root` 아래 `.py` 경로(`pathlib.Path`) 전부, 이름 순 — `sorted(root.rglob("*.py"))` 자리에 쓴다.

    `TREE_SKIP` 은 `root` **아래** 디렉터리 이름으로만 가른다. 절대 경로로 가르면 이 트리 자체가 `.claude/worktrees/`
    아래일 때 모든 파일이 빠져 시험이 헛돈다. `rglob` 은 거르더라도 다 걸으니 `os.walk` 로 아예 안 내려간다."""
    import os
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in TREE_SKIP]
        out += [pathlib.Path(dirpath, f) for f in filenames if f.endswith(".py")]
    return sorted(out)


def module_sources():
    """모듈 루트의 생산 코드 `*.py` 전부 — 최상위와 플러그인(`plugins/<이름>/*.py`, 이슈 #929), 개인 묶음
    (`config.PERSONAL_SRC` 의 `<이름>/*.py` — 이슈 #2294 판 A, 지금 자리에서는 형제 `watchdog-personal` 이다).
    `tests/` 는 밖이다(플러그인의 `plugins/<이름>/tests/` 도).

    한 파일만 재는 그물은 **그 파일 밖의 호출부를 못 본다**. 목록을 여기 둬서
    새 파일이 생기면 그물들이 함께 본다 — 플러그인으로 옮긴 모듈도."""
    import glob
    import os
    import config
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    personal = glob.glob(os.path.join(config.PERSONAL_SRC, "*", "*.py")) if config.PERSONAL_SRC else []
    return sorted([p for p in glob.glob(os.path.join(root, "*.py"))
                   if os.path.basename(p) != "conftest.py"]
                  + glob.glob(os.path.join(root, "plugins", "*", "*.py"))
                  + personal)


def calls_in(path, names, module=None, bare_ok=False):
    """그 파일에서 `names` 를 부르는 자리 [(파일, 이름, 줄, 위치인자, 키워드)].

    정규식이 아니라 AST 다 — 이 저장소는 함수 이름을 **주석**에 적는 일이
    잦아, 글자로 세면 그물이 주석에 걸려 거짓 빨강을 낸다.

    `module` 을 주면 `<module>.<이름>(…)` 꼴만 센다 — 이름만 같은 남의 함수를
    빼기 위해서다(`codeview._commit_rows`·`calendar_page._head_card` 는 커밋
    링크와 무관한 제 함수라, 안 좁히면 그 넷이 그대로 빨강이 된다). `bare_ok`
    는 맨 이름 호출도 셀지 — 그 모듈 제 몸 안에서만 참이다.

    `위치인자`·`키워드` 는 값까지 준다: `link_refs(글, None)` 처럼 **확인 결과
    자리에 None 을 박은** 호출을 통과시키지 않으려면 값이 필요하다."""
    import ast
    import os

    tree = ast.parse(open(path, encoding="utf-8").read())
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute):
            if module is not None and getattr(f.value, "id", "") != module:
                continue
            name = f.attr
        else:
            name = getattr(f, "id", "")
            if module is not None and not bare_ok:
                continue
        if name not in names:
            continue
        out.append((os.path.basename(path), name, node.lineno,
                    list(node.args),
                    {k.arg: k.value for k in node.keywords if k.arg}))
    return out


def is_none_literal(node):
    """그 AST 노드가 글자 그대로의 `None` 인가 — `known_ids=None` 은 "확인
    안 함" 이라 생산 경로에선 확인을 안 넘긴 것과 같다."""
    import ast
    return isinstance(node, ast.Constant) and node.value is None


def make_test_pki(d):
    """임시 디렉터리 `d` 에 CA·leaf·짝 안 맞는 키를 굽고 경로를 준다(이슈 #732).

    mkcert 와 같은 모양(루트가 leaf 를 서명)이다. leaf 는 `-days 2` — 만료 점검
    테스트가 '곧 만료'를 이 값으로 재므로 바꾸면 그쪽 기대도 같이 바뀐다."""
    import subprocess
    ec = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]

    def run(*args):
        subprocess.run(["openssl", *args], cwd=d, check=True, capture_output=True)

    run("req", "-x509", *ec, "-keyout", "ca.key", "-out", "ca.crt", "-days", "2",
        "-subj", "/CN=i732-test-ca", "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("req", *ec, "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", "/CN=127.0.0.1")
    (d / "leaf.ext").write_text(
        "subjectAltName=IP:127.0.0.1,DNS:localhost\nbasicConstraints=CA:FALSE\n"
        "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
        "authorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n")
    run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
        "-set_serial", "1", "-out", "leaf.crt", "-days", "2", "-extfile", "leaf.ext")
    run("req", *ec, "-keyout", "other.key", "-out", "other.csr", "-subj", "/CN=other")
    return {"ca": str(d / "ca.crt"), "cert": str(d / "leaf.crt"),
            "key": str(d / "leaf.key"), "other_key": str(d / "other.key")}


# ── JS 함수 스코프(이슈 #738) ───────────────────────────────────────────
# 중복 함수 이름 그물(test_keys)이 **블록 단위**로 세면, 한 파일에 즉시 실행 함수를
# 여럿 둔 블록(web/blob.js 는 넷이다)에서 서로 다른 스코프의 같은 이름을 겹침으로
# 센다. 겹침이 결함인 것은 같은 스코프 안에서뿐이다(호이스팅이 앞 선언을 덮는다).
# 그래서 주석·문자열·정규식 글자를 지운 뒤 괄호를 맞춰 함수 본문의 범위를 잡는다.
# 파서가 아니라 글자 걷기다 — 대신 괄호가 안 맞으면 `JsScanError` 를 던져, 걷기가
# 틀린 채로 초록을 내지 않게 한다.

class JsScanError(ValueError):
    pass


_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_KEYWORDS = ("return", "typeof", "case", "do", "else", "in", "of", "void", "delete")


def _js_mask(js, strings=True):
    """주석·문자열·템플릿 글자·정규식 본문을 공백으로 바꾼 같은 길이의 글. 템플릿의
    `${…}` 안은 코드라 남긴다. `strings=False` 면 주석만 지우고 문자열·템플릿·정규식 글자는
    남긴다(키 표 대조 `tests/keyscan.py` 가 `'n'` 같은 키 글자를 읽는다, 이슈 #20292)."""
    out = list(js)
    n = len(js)
    i = 0
    tpl = []            # 템플릿 `${` 안에서 센 중괄호 깊이의 더미

    def blank(a, b, lit=True):
        if lit and not strings:
            return
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    def prev_sig(k):
        k -= 1
        while k >= 0 and out[k] in " \t\r\n":
            k -= 1
        return k

    def template(k):
        """k 는 여는 backtick 다음. 닫는 backtick 다음 자리나, `${` 로 코드에 들어가면
        그 `{` 다음 자리(더미에 0 을 얹는다)를 돌려준다."""
        a = k
        while k < n:
            c = js[k]
            if c == "\\":
                k += 2
                continue
            if c == "`":
                blank(a, k)
                return k + 1
            if c == "$" and k + 1 < n and js[k + 1] == "{":
                blank(a, k)
                tpl.append(0)
                return k + 2
            k += 1
        raise JsScanError("닫히지 않은 템플릿 글자")

    while i < n:
        c = js[i]
        if js.startswith("//", i):
            j = js.find("\n", i)
            j = n if j < 0 else j
            blank(i, j, lit=False)
            i = j
        elif js.startswith("/*", i):
            j = js.find("*/", i + 2)
            if j < 0:
                raise JsScanError("닫히지 않은 주석")
            blank(i, j + 2, lit=False)
            i = j + 2
        elif c in "'\"":
            j = i + 1
            while j < n and js[j] != c:
                if js[j] == "\n":
                    raise JsScanError("줄을 넘는 문자열")
                j += 2 if js[j] == "\\" else 1
            blank(i + 1, j)
            i = j + 1
        elif c == "`":
            i = template(i + 1)
        elif c == "{" and tpl:
            tpl[-1] += 1
            i += 1
        elif c == "}" and tpl and tpl[-1] == 0:
            tpl.pop()
            i = template(i + 1)
        elif c == "}" and tpl:
            tpl[-1] -= 1
            i += 1
        elif c == "/":
            p = prev_sig(i)
            word = re.search(r"(\w+)$", "".join(out[max(0, p - 8):p + 1])) if p >= 0 else None
            # `i++/2`·`i--/2` 의 `/` 는 나눗셈이다 — `+`·`-` 한 글자는 정규식 앞자리지만
            # 둘 겹친 후위 증감 뒤는 값이다.
            postfix = p >= 1 and out[p] in "+-" and out[p - 1] == out[p]
            if p < 0 or (out[p] in _REGEX_AFTER and not postfix) \
                    or (word and word.group(1) in _REGEX_KEYWORDS):
                j, cls = i + 1, False
                while j < n:
                    if js[j] == "\\":
                        j += 2
                        continue
                    if js[j] == "\n":
                        raise JsScanError("줄을 넘는 정규식")
                    if js[j] == "[":
                        cls = True
                    elif js[j] == "]":
                        cls = False
                    elif js[j] == "/" and not cls:
                        break
                    j += 1
                if j >= n:
                    raise JsScanError("닫히지 않은 정규식")
                blank(i + 1, j)
                i = j + 1
            else:
                i += 1
        else:
            i += 1
    if tpl:
        raise JsScanError("닫히지 않은 템플릿 `${`")
    return "".join(out)


def js_function_decls(js):
    """`function 이름(` 선언마다 (이름, 스코프) — 스코프는 그 선언을 감싼 가장 안쪽
    함수 본문의 시작 자리(맨 바깥은 -1). 블록(`if{}`)은 스코프로 치지 않는다 —
    느슨한 모드의 블록 안 함수 선언은 함수 스코프로 끌어올려진다."""
    m = _js_mask(js)
    close, stack = {}, []
    for k, c in enumerate(m):
        if c in "({[":
            stack.append((c, k))
        elif c in ")}]":
            if not stack or "({[".index(stack[-1][0]) != ")}]".index(c):
                raise JsScanError(f"괄호가 안 맞는다: {k}번째 글자 {c!r}")
            close[stack.pop()[1]] = k
    if stack:
        raise JsScanError(f"안 닫힌 괄호 {len(stack)}개")
    bodies, decls = [], []
    for f in re.finditer(r"\bfunction\b\s*\*?\s*(\w*)\s*\(", m):
        paren = f.end() - 1
        body = m.index("{", close[paren])
        bodies.append((body, close[body]))
        if f.group(1):
            decls.append((f.group(1), f.start()))
    out = []
    for name, at in decls:
        inner = [b for b in bodies if b[0] < at < b[1]]
        out.append((name, max(inner)[0] if inner else -1))
    return out


def write_session(root, sid, *, pid=4242, status="idle", proc_start="100", sock="", waiting_for="", status_at=0, cwd="",
                  started_at=0, name=""):
    """가짜 CLI 세션 레지스트리 파일(`<root>/<pid>.json`) — sessguard·coord 테스트용(이슈 #841).

    산 판정은 `/proc` 를 읽으므로 테스트는 `sessguard.proc_start` 도 함께 바꾼다
    (예: `monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)`). `waiting_for`(무엇을 기다리나), `status_at`(그 상태가
    된 때, epoch 밀리초), `cwd`(세션의 폴더), `started_at`(이 프로세스에서 세션이 선 때, epoch 밀리초), `name`(세션 이름)은 줄 때만 싣는다."""
    import json
    import os
    extra = {k: v for k, v in (("waitingFor", waiting_for), ("statusUpdatedAt", status_at), ("cwd", cwd),
                                 ("startedAt", started_at), ("name", name)) if v}
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, f"{pid}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "sessionId": sid, "procStart": proc_start,
                   "status": status, "kind": "bg", "jobId": sid[:8],
                   "messagingSocketPath": sock, **extra}, f)
    return path


def age_coord_slot(conn):
    """칸의 조정자를 오래전에 띄운 것으로 한다 — 방금 띄운 유예(`sessionchat.RESUME_GRACE_S`) 밖(이슈 #841).

    칸을 쓰면(`tracker.coord_slot_set`) `since` 가 지금이라, 칸을 쓰고 곧바로 깨우기·새 세대를 기대하는
    테스트는 `coord` 의 「방금 띄웠다」 유예에 걸린다(그 유예를 재는 테스트는 이 도우미를 안 부른다)."""
    conn.execute("UPDATE coord_slot SET since=?", ("2026-01-01T00:00:00",))
    conn.commit()


def new_issue(conn, title, **kw):
    """사람이 웹에서 클릭해 만든 이슈 한 건 — 담당 게이트가 `web` 출처는 통과시킨다."""
    import tracker
    tracker.set_src("web", "t")
    try:
        kw.setdefault("size", "S")
        return tracker.create(conn, title, **kw)
    finally:
        tracker.clear_src()


OLD_AT = "2020-01-02T03:04:05"      # 묵은 이슈 조회(정리·보류 재고)가 집을 만큼 오래된 시각


def hidden_row_reads():
    """이슈 화면 쪽 목록형 조회 `[(이름, 그 조회가 집을 행 값, fn(conn) → 번호들)]` — 이슈가 아닌 행(`tracker.HIDDEN_KINDS`)이
    어디에도 안 나오는지 `test_inbox_leak`(조각)와 `test_plain_leak`(일반 대화)가 이 한 표로 잰다."""
    import delegate_model
    import hold_review
    import issue_triage
    import stalesweep
    import todos_model
    import tracker

    def ids(rows):
        return [r["id"] for r in rows]
    return [
        ("list_issues", {}, lambda c: ids(tracker.list_issues(c))),
        ("collapse_chains", {}, lambda c: ids(tracker.collapse_chains(c, tracker.list_issues(c)))),
        ("만든 순", {}, lambda c: ids(tracker.made_rows(c)["rows"])),
        ("맡길 거리", {}, lambda c: ids(delegate_model.population(c))),
        ("undated_open_issues", {}, lambda c: ids(tracker.undated_open_issues(c))),
        ("dated_issues_between", {"due": tracker.today_str()},
         lambda c: ids(tracker.dated_issues_between(c, "2000-01-01", "2999-12-31"))),
        ("할 일 — 내 차례", {"owner": "me", "tags": "조수"},
         lambda c: [r["iid"] for r in todos_model.mine_issues(c)["rows"]]),
        ("자동 발사 후보", {"owner": "claude"}, lambda c: ids(tracker.claude_queue(c))),
        ("분류 후보", {}, lambda c: ids(issue_triage.candidates(c))),
        ("정리 후보", {"updated": OLD_AT}, lambda c: ids(stalesweep.candidates(c))),
        ("보류 재고 후보", {"state": "hold", "updated": OLD_AT},
         lambda c: [row["id"] for row, _days, _at in hold_review.candidates(c)]),
    ]


def hidden_row_leaks(conn, kind):
    """`hidden_row_reads` 마다 같은 값의 보통 이슈와 `kind` 행을 나란히 두고 잰다 → `(새는 조회, 보통 이슈도 못 집은 조회)`.
    둘째가 비지 않으면 그 조회는 아무것도 안 잰 것이라 시험이 진다."""
    import tracker
    leaks, blind = [], []
    for name, cols, read in hidden_row_reads():
        plain = tracker.create(conn, f"보통 {name}", size="S")
        hidden = tracker.create(conn, f"가림 {name}", kind=kind)
        assert hidden, f"kind={kind!r} 가 KINDS 에 없거나 크기를 묻는다"
        for col, val in cols.items():
            conn.execute(f"UPDATE issue SET {col}=? WHERE id IN (?,?)", (val, plain, hidden))
        conn.commit()
        got = list(read(conn))
        if hidden in got:
            leaks.append(name)
        if plain not in got:
            blind.append(name)
    return leaks, blind


def open_round(conn, now, mode=None):
    """관리인 회차 하나 — 잡 행(켜짐)을 세우고 `now` 에 실행권을 연다(이슈 #914)."""
    import steward
    import tracker
    tracker.batch_job_create(conn, steward.JOB_KEY, steward.JOB_KEY, "이슈 정리")
    if mode is not None:
        tracker.setting_set(conn, "steward.mode", mode)
    ok, line = steward.open_lease(conn, now)
    if not ok:
        raise AssertionError(line)
    return conn


def capture_notes(monkeypatch, ok=True):
    """`notify._dispatch` 를 기록기로 바꾼다. 돌려준 목록에 note 가 쌓인다."""
    import notify
    sent = []
    monkeypatch.setattr(notify, "_dispatch", lambda n: sent.append(n) or ok)
    return sent


def notices_to_phone():
    """기록 갈래도 폰에 보내기로 둔다(`notify.lane.log=quiet`, 계정 종류 몫으로 옛 `notify.phone_notice=send` 도) — 기록 갈래
    공장값은 알림함만이라(이슈 #20415 판 2) 기록 종류 note 의 **내용**(제목·태그·단추)을 재는 테스트는 이것 없이는 note 를
    못 받는다. 알림함만·보류 자체를 재는 테스트는 부르지 마라."""
    import tracker
    c = tracker.connect()
    try:
        tracker.setting_set(c, "notify.phone_notice", "send")
        tracker.setting_set(c, "notify.lane.log", "quiet")
    finally:
        c.close()


OTHER_GH_SLUG = "example-org/other"
OTHER_REPO_KEY = "other"


def known_other_repo(monkeypatch):
    """두 번째 **아는** 저장소 — `gitlog.GH_TO_KEY`/`KEY_TO_GH` 에 중립 슬러그 하나를 더한다(이슈 #1054).

    「두 저장소가 섞였다」를 재는 테스트가 개인 플러그인의 머지 행(claude-home 슬러그)에 기대지
    않게 한다. 슬러그를 **아는** 쪽으로 넣어야 결과가 「모르는 저장소」 갈래가 아니라 섞임 때문에
    비는 것을 잰다. 돌려주는 값은 슬러그."""
    import gitlog
    monkeypatch.setitem(gitlog.GH_TO_KEY, OTHER_GH_SLUG, OTHER_REPO_KEY)
    monkeypatch.setitem(gitlog.KEY_TO_GH, OTHER_REPO_KEY, OTHER_GH_SLUG)
    return OTHER_GH_SLUG


# ── 관제소 트리 밖 자리(4단계 판 A 이슈 #1084 · 이슈 #2294 판 A 작업 4, spec 3.4) ───────────────────
# 관제소 시험 가운데 claude-home 자리(`notes/`, `settings.json`, 형제 도구 등)나 개인 묶음(`config.PERSONAL_SRC`)을
# 재는 것이 있다. 공개 레포 클론에는 둘 다 없다. 판정은 `in_work_checkout()` 이다 — **작업 체크아웃에서 그 자리가
# 없으면 빨강**(옮기거나 이름을 바꾼 그물이 조용히 건너뛰기로 바뀌지 않게), 밖이면 건너뛴다. 경로는 자리 뿌리 기준
# 조각으로 준다. claude-home 자리만은 `claude_home_here()` 로 가른다 — 등록 PC 의 스냅숏 체크아웃(이슈 #20228)은 작업
# 체크아웃이지만 그 머신에 claude-home 이 없다. 개인 묶음은 PC 에도 실려 가므로 `in_work_checkout()` 그대로다.
WD_DIR = pathlib.Path(__file__).resolve().parents[1]


def repo_root_of(wd):
    """관제소 디렉터리 `wd` 가 든 저장소의 뿌리 — `wd` 가 git 뿌리(`.git` 이 있다 — 워크트리면 파일)면 그 자리, 아니면
    두 단 위(1단계 꼴: claude-home 안 `tools/watchdog`)."""
    wd = pathlib.Path(wd)
    return wd if (wd / ".git").exists() else wd.parents[1]


REPO_ROOT = repo_root_of(WD_DIR)
_IN_WORK_CHECKOUT = []


def is_work_checkout(wd):
    """관제소 디렉터리 `wd` 가 작업 체크아웃(워크트리 포함)인가 — 셋 다 참이어야 한다.

    ① `repo_root_of(wd)` 가 git 작업 트리의 **뿌리**다(`git rev-parse --show-toplevel`) — 관제소가 제 레포면 그 자리, 1단계
    (claude-home 안)면 두 단 위다. 다른 저장소 안 엉뚱한 깊이에 푼 사본은 거짓이다. ② `config.py` 가 그 저장소에 추적된다 —
    추적 안 된 채 놓인 사본은 거짓이다. ③ 관제소의 선언 `.watchdog/repo.toml` 이 있다 — 공개 레포 클론에는 없다
    (`pubgate.PUBLISH_EXCLUDE`). git 이 없으면 거짓."""
    import subprocess
    wd = pathlib.Path(wd)
    root = repo_root_of(wd)
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=str(wd),
                             capture_output=True, text=True, timeout=30)
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", "config.py"], cwd=str(wd),
                                 capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return (top.returncode == 0 and pathlib.Path(top.stdout.strip()).resolve() == root.resolve()
            and tracked.returncode == 0 and (wd / ".watchdog" / "repo.toml").is_file())


def in_work_checkout():
    """이 관제소 트리가 작업 체크아웃인가(`is_work_checkout`) — 프로세스에서 한 번만 잰다."""
    if not _IN_WORK_CHECKOUT:
        _IN_WORK_CHECKOUT.append(is_work_checkout(WD_DIR))
    return _IN_WORK_CHECKOUT[0]


def claude_home_root():
    """claude-home 자리 — 관제소가 저장소 뿌리가 아니면(1단계) 그 저장소(`REPO_ROOT`)가 claude-home 이다. 워크트리
    게이트가 브랜치의 파일을 재야 해서다(`config.CLAUDE_HOME_PATH` 는 메인 체크아웃이다). 관제소가 제 레포면
    `config.CLAUDE_HOME_PATH`."""
    if REPO_ROOT != WD_DIR:
        return REPO_ROOT
    import os
    import config
    return pathlib.Path(os.path.expanduser(config.CLAUDE_HOME_PATH))


def claude_home_here():
    """작업 체크아웃이고 이 머신에 claude-home 저장소가 있나 — `claude_home_root()` 에 `.git`(워크트리면 파일)이 있어야
    한다. 등록 PC 에서 도는 `bin/claude-test` 는 스냅숏 체크아웃이라 작업 체크아웃이지만 claude-home 이 없다(이슈 #20228
    판 4 — 한 PC 는 `~/.claude` 가 git 이 아니고, 다른 PC 는 그 자리가 없다). 실행 표지(`WATCHDOG_PCRUN_INSIDE`)로 가르지
    않는다 — 타워에서 부른 자리로 돌 때도 그 표지가 붙어 타워의 그물이 풀린다."""
    return in_work_checkout() and (claude_home_root() / ".git").exists()


def personal_root():
    """개인 묶음 자리 — `config.PERSONAL_SRC`, 빈 값이면 None(개인 묶음이 없는 체크아웃)."""
    import config
    return pathlib.Path(config.PERSONAL_SRC) if config.PERSONAL_SRC else None


def report_name(path):
    """시험이 적는 파일 이름 — 관제소 트리 안은 그 상대경로, 개인 묶음(`personal_root()`) 안은
    `watchdog-personal/<이름>/…`. 개인 묶음은 관제소의 형제가 아니다(이슈 #2294 판 A — claude-home 에 산다) —
    관제소 부모 기준으로 `relative_to` 를 걸면 ValueError 로 스캔 전체가 죽는다."""
    p = pathlib.Path(path)
    root = pathlib.Path(WD_DIR)
    if p.is_relative_to(root):
        return p.relative_to(root).as_posix()
    personal = personal_root()
    if personal is not None and p.is_relative_to(personal):
        return (pathlib.Path("watchdog-personal") / p.relative_to(personal)).as_posix()
    return p.as_posix()


def _require(base, parts, what, strict=None, outside="작업 체크아웃 밖 사본"):
    """`base` 아래 `parts` 자리가 있으면 그 Path. 없으면(또는 `base` 가 None) `strict`(기본 작업 체크아웃인가)면 **실패**
    (옮기거나 이름을 바꾼 것이다 — 그물을 따라 고쳐라), 아니면(공개 레포 클론 등) 건너뛴다 — 건너뛰는 글의 괄호가 `outside`."""
    import pytest
    p = base.joinpath(*parts) if base is not None else None
    if p is None or not p.exists():
        where = "/".join(parts)
        if in_work_checkout() if strict is None else strict:
            pytest.fail(f"작업 체크아웃인데 {what} 자리가 없다: {base if base is not None else '(빈 값)'} 아래 {where}"
                        " — 옮겼거나 이름을 바꿨으면 이 그물의 경로를 함께 고쳐라", pytrace=False)
        pytest.skip(f"{what} 자리가 없다({outside}): {where}")
    return p


def skip_without_claude_home(*parts):
    """claude-home 자리(`claude_home_root()`) 아래 `parts` — `_require` 규칙이되 실패는 `claude_home_here()` 일 때만이다.
    작업 체크아웃이어도 이 머신에 claude-home 이 없으면(등록 PC) 건너뛴다 — 같은 이름의 파일이 있어도 그렇다(이슈 #20547 —
    노트북의 `~/.claude/settings.json` 은 그 노트북의 것이지 claude-home 의 설정이 아니라, 재면 늘 진다)."""
    import pytest
    here = claude_home_here()
    if in_work_checkout() and not here:
        pytest.skip(f"claude-home 자리가 없다(이 머신에 claude-home 이 없다): {'/'.join(parts)}")
    outside = "작업 체크아웃 밖 사본" if not in_work_checkout() else "이 머신에 claude-home 이 없다"
    return _require(claude_home_root(), parts, "claude-home", strict=here, outside=outside)


def skip_without_personal(*parts):
    """개인 묶음 자리(`config.PERSONAL_SRC`) 아래 `parts` — `_require` 규칙."""
    return _require(personal_root(), parts, "개인 묶음")


def needs_claude_home(*parts):
    """claude-home 자리 아래 `parts` 가 있어야 도는 테스트의 표지 — 모듈 `pytestmark` 나 데코레이터로 쓴다. 루트
    conftest 의 `_needs_places` 가 테스트 직전에 `skip_without_claude_home(*parts)` 를 부른다."""
    import pytest
    return pytest.mark.needs_claude_home(*parts)


def needs_personal(*parts):
    """개인 묶음 자리 아래 `parts` 가 있어야 도는 테스트의 표지 — `needs_claude_home` 과 같은 꼴."""
    import pytest
    return pytest.mark.needs_personal(*parts)


# ── 가짜 머지 저장소 행(4단계 판 A, 이슈 #1084) ──────────────────────────────
# 머지 저장소 행은 등록 표에서만 온다(P2 #1155 Task 11 — 플러그인 `merge_repos.py` 퇴역). 테스트의 등록 표는
# 빈 임시 DB 라 머지 큐·워커·코드 뷰어를 재는 테스트는 행이 0 이다. 루트 conftest 의 `_fake_merge_repos` 가
# 테스트마다 아래 두 행만 세운다. 모양(키 셋·게이트 꼴·push 성질·deploy·remote)은 두 실제 저장소(EdgeSquare·
# claude-home)의 선언(`.watchdog/repo.toml`)을 본떴지만 **값의 정본이 아니다** — 정본은 각 저장소에 커밋된
# 선언이다. 경로는 conftest 가 없는 자리로 덮는다(`_isolate_merge_worker_repo_and_lock`).
FAKE_MERGE_REPOS = {
    "edge": {
        "label": "EdgeSquare",
        "path": "/nonexistent/fake-edge",
        "github": "inswave/EdgeSquare",
        "base": "develop",
        "gate": ["bin/esq-test"],
        "remote": {"client": "bin/pc-run",
                   "args": ["esq-test", "--priority", "merge", "--wait", "--deadline", "2100"]},
        "gate_timeout": 3390,
        "gate_cwd": "",
        "gate_marks": ("test task : 실행됨", "jsTest task : 실행됨", "warInitBuild : 실행됨"),
        "slots": True,
        "push": {"how": "batch", "job": "edge-push", "window": True},
    },
    "claude": {
        "label": "claude-home",
        "path": "/nonexistent/fake-claude-home",
        "github": "example-org/claude-home",
        "base": "main",
        "gate": ["bin/claude-test"],
        "gate_cwd": "tools/watchdog",
        "gate_marks": ("pytest : 실행됨", "hooks : 실행됨", "diff-report : 실행됨",
                       "laptop-run : 실행됨", "plugin-edgesquare : 실행됨",
                       "plugin-personal : 실행됨", "pubgate : 실행됨", "판정 : 초록"),
        "remote": {"client": "tools/laptop-run/bin/laptop-run",
                   "args": ["claude-test", "--priority", "merge", "--wait", "--deadline", "720"]},
        "slots": False,
        "push": {"how": "direct", "window": False, "after_merge": True},
        "deploy": {"cmd": ["bin/deploy-console"], "cwd": "tools/watchdog", "timeout": 300},
    },
}
FAKE_MERGE_REPO_DEFAULT = "edge"


_IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def stray_ipv4(argv, *allowed):
    """argv 토큰 중 IPv4 글자를 든 것 — `allowed` 와 같은 토큰은 뺀다. 「설정한 대상 말고 다른
    주소(옛 노트북 주소 같은)를 손으로 박지 않았다」를 특정 주소 글자 없이 재는 데 쓴다."""
    return [a for a in argv if _IPV4_RE.search(str(a)) and str(a) not in allowed]


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def remote_guard_hosts(remote_run_config, laptop_configs=()):
    """원격 실행기가 실제로 닿는 호스트 — 덮기 전의 진짜 설정 파일에서 읽는다(이슈 #1054).

    `remote_run_config` 는 remote-run 설정(`{"hosts": [{"host": …}, …]}`, 옛 꼴은 최상위
    `host` 하나 — 관제소가 그 파일을 더 읽지 않아(판 6) 루트 conftest 는 None 을 넘기고 이 인자는 시험만 쓴다), `laptop_configs` 는 laptop-run 설정 경로들(최상위 `host`). 없거나 깨진
    파일은 건너뛴다 — 설정이 없는 머신에선 막을 주소도 없다."""
    hosts = set()

    def add(v):
        if isinstance(v, str) and v.strip():
            hosts.add(v.strip())

    d = _read_json(remote_run_config) if remote_run_config else None
    if isinstance(d, dict):
        add(d.get("host"))
        for h in d.get("hosts") or ():
            if isinstance(h, dict):
                add(h.get("host"))
    for path in laptop_configs:
        d = _read_json(path)
        if isinstance(d, dict):
            add(d.get("host"))
    return frozenset(hosts)


_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_HOSTNAME_RE = re.compile(_LABEL + r"(?:\." + _LABEL + r")*")


def _host_like(value):
    """팀 리터럴 하나에서 호스트를 꺼낸다 — URL 이면 그 호스트, IPv4·호스트명이면 그대로, 아니면
    None(메일·캘린더 ID 처럼 `@` 가 든 값, 경로, 공백 든 값)."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if "://" in v:
        v = urlsplit(v).hostname or ""
    if not v or "@" in v or not _HOSTNAME_RE.fullmatch(v):
        return None
    return v


def team_guard_hosts(root=None):
    """관제소 트리 안 플러그인이 `TEAM_LITERALS` 로 선언한 팀 공용 값 중 호스트 꼴인 것(이슈 #1054).

    선언을 읽는 것은 개인 리터럴 그물과 같은 AST 리더(`test_personal_literals.team_literals`)다 —
    import 하지 않으니 플러그인 코드가 돌지 않는다. 설정 파일이 없는 머신에서도 플러그인 코드는 팀
    서버로 가는 argv 를 만들 수 있으므로(edgesquare `dbconn.VIA_143` 같은), 가드는 이 값도 막는다."""
    import test_personal_literals as net
    lits = net.team_literals() if root is None else net.team_literals(root)
    return frozenset(h for vals in lits.values() for h in map(_host_like, vals) if h)


def _host_rx(hosts):
    """토큰 경계에서만 호스트를 잡는 정규식 — 왼쪽은 글자 처음·`@`·`=`·공백·`//`(URL 의 `scheme://`),
    오른쪽은 글자 끝·`:`·`/`·공백·따옴표·`,`·`;`·`]`. 그래서 `user@HOST`, `HOST:22`, `ssh://HOST/`,
    `"ssh HOST true"` 는 잡고, 호스트 `dev` 가 `/dev/null`(왼쪽이 홑 `/`)이나 `develop`(오른쪽이 글자)은
    안 잡는다. 점도 경계가 아니다 — `192.0.2.14` 가 `192.0.2.143` 안에서 잡히지 않는다."""
    if not hosts:
        return None
    alts = "|".join(re.escape(h) for h in sorted(hosts, key=len, reverse=True))
    return re.compile(r"(?:^|(?<=[@=\s])|(?<=//))(?:" + alts + r")(?=$|[:/\s'\",;\]])")


def argv_hosts(argv, hosts):
    """argv(목록이나 한 문자열) 안에서 토큰 경계로 잡힌 `hosts` 의 값들."""
    rx = _host_rx(tuple(hosts))
    if rx is None:
        return []
    items = argv if isinstance(argv, (list, tuple)) else [argv]
    return [m.group(0) for x in items for m in rx.finditer(str(x))]


def guard_popen(real_popen, hosts):
    """`hosts` 중 하나라도 argv 에 토큰 경계로 든 Popen 을 막는 대역 — 루트 conftest 의
    `_isolate_remote_run` 이 `subprocess.Popen` 자리에 꽂는다. 경계 규칙은 `_host_rx`.
    `hosts` 가 비면 감싸지 않고 `real_popen` 을 그대로 돌려준다."""
    hosts = tuple(hosts)
    if not hosts:
        return real_popen

    def guarded(args, *a, **kw):
        if argv_hosts(args, hosts):
            raise AssertionError(f"테스트가 실제 원격 호스트에 닿으려 했다: {args!r}")
        return real_popen(args, *a, **kw)

    return guarded


# ── 패치 전 진짜 구현(루트 conftest 에서 옮김, 판 B) ─────────────────────────
import coord  # noqa: E402
import dispatch  # noqa: E402
import issue_summary  # noqa: E402
import issue_triage  # noqa: E402
import links  # noqa: E402
import merge_worker  # noqa: E402
import notify  # noqa: E402
import repos  # noqa: E402

# 패치 전 진짜 구현을 붙잡아 둔다 — dispatch.run_claude 자체를 검증하는
# 파일(test_dispatch.py)이 아래 전역 스텁을 우회해 진짜 함수를 되돌릴 때 쓴다.
_REAL_RUN_CLAUDE = dispatch.run_claude
_REAL_RESUME_CLAUDE = dispatch.resume_claude
_REAL_AGENTS = dispatch.agents
_REAL_AGENTS_ALL = dispatch.agents_all
_REAL_STOP_SESSION = dispatch.stop_session
_REAL_TMUX_SESSIONS = dispatch.tmux_sessions
# 다른 벌 원장 읽기(이슈 #20204) — 루트 conftest 가 빈 집합으로 막고, 벌 가르기 시험이 임시 HOME 을 둔 뒤 되돌린다.
import instowner  # noqa: E402


def take_seat(monkeypatch, pc="tower", here=True):
    """머지 요청의 게이트가 줄에서 이미 불린 채로 돈다 — 줄을 재지 않는 시험이 게이트까지 간다(`merge_worker.run_gate`). `here=False` 면
    다른 PC 로 불린 것이고 `pc` 가 None 이면 자리가 없다. 잠금은 안 쥔다. 진짜로 불린 요청(`_run_in_seat`)은 제 자리를 덮어쓴다."""
    seat = merge_worker.Seat(0, pc, here) if pc else None
    monkeypatch.setattr(merge_worker, "_SEAT", contextvars.ContextVar("test_seat", default=seat))
    return seat
_REAL_FOREIGN_OWNED = instowner.foreign_owned
# 요약설명(이슈 #552) 데몬 스레드 발사 — 진짜 스레드를 재는 테스트가 되돌릴 때 쓴다.
_REAL_SUMMARY_SPAWN = issue_summary._spawn
# 이슈 분류기(이슈 #703) 자식 프로세스 발사 — 진짜 setsid+Popen 모양을 재는
# 테스트가 되돌릴 때 쓴다(위와 같은 이유 — autouse 가 이미 _spawn 을 스텁으로
# 덮어써서 issue_triage._spawn 을 직접 부르면 그 스텁만 부른다).
_REAL_ISSUE_TRIAGE_SPAWN = issue_triage._spawn
# 화면 입구 빌더의 진짜 맵 조회(이슈 #715) — `_no_live_worktree_probe` 를
# 자기 파일에서 되돌리는 테스트가 쓴다.
_REAL_BRANCH_MAP_FOR = links.branch_map_for
_REAL_WORKTREE_INDEX = links.worktree_index
_REAL_FOLDER_MAP_FOR = links.folder_map_for
# 머지 뒤 자동 push(이슈 #777)의 진짜 `git push` — 임시 원격으로 실제 밀어 보는
# 테스트가 되돌릴 때 쓴다(autouse `_isolate_merge_push` 가 이미 덮어썼다).
_REAL_RUN_PUSH = merge_worker.run_push
# 타워 로컬 게이트의 낮은 우선순위 접두(이슈 #1527 C4) — autouse `_no_low_prio_prefix` 가 `[]` 로 덮었다.
_REAL_LOW_PRIO_PREFIX = merge_worker._low_prio_prefix
# 조정자(이슈 #841)가 운영 콘솔로 나가는 길 둘과 배달 스레드의 진짜 구현 — 그 함수 자체를 재는
# 테스트가 되돌릴 때 쓴다(autouse 스텁이 이미 덮어썼다). 전송은 `urlopen=` 으로 주입한다.
_REAL_COORD_POKE = coord.poke
_REAL_COORD_CALL_VIA_CONSOLE = coord.call_via_console
# 발사 자리(이슈 #1155 Task 10) — 등록 저장소를 못 풀면 거절하는 진짜 판정. autouse `_fake_launch_cwd` 가
# 덮어쓴 것을 그 판정 자체·거절 갈래를 재는 테스트가 되돌릴 때 쓴다(`launch_from_registry`).
_REAL_LAUNCH_CWD = repos.launch_cwd
# autouse 대역이 돌려주는 발사 자리 — 없는 경로다(세션은 대역 `run_claude` 가 받는다).
FAKE_LAUNCH_CWD = "/nonexistent/fake-launch-cwd"
_REAL_COORD_DELIVER_ASYNC = coord.deliver_async
# 콘솔이 뜰 때 띄우는 데몬 스레드 둘(이슈 #1159) — autouse `_no_console_threads` 가 덮었다. 고리를 재는 시험이 되돌린다.
import console  # noqa: E402
_REAL_LOCAL_QUEUE = console._local_queue
# 콘솔이 제 자리를 적는 진짜 구현(이슈 #20919) — `_no_console_threads` 가 덮었고 test_pccode 가 임시 뿌리에서 되돌린다.
_REAL_TELL_CONSOLE = console.pccode.tell_console
_REAL_TEAM_SYNC = console._team_sync
_REAL_SEARCH_INDEXER = console._search_indexer
_REAL_FRESH_WATCHER = console._fresh_watcher
_REAL_BOX_STAT = console._box_stat
_REAL_STAGE_LOG = console._stage_log
_REAL_LIVE_WATCH = console._live_watch
_REAL_GLANCE_NOTE = console._glance_note
_REAL_PC_SAMPLER = console._pc_sampler
_REAL_ASK_DRAFT = console._ask_draft
_REAL_GC_TUNE = console._gc_tune
# 알림 발송(`notify._dispatch`)의 진짜 구현(이슈 #949) — 켠 발송처 표를 도는 그 함수를 재는
# 테스트가 되돌릴 때 쓴다(autouse `_isolate_sinks` 가 이미 덮어썼다).
_REAL_DISPATCH = notify._dispatch
# 경고 띠 판정(`notify.sink_health`, 이슈 #1108)의 진짜 구현 — autouse `_isolate_sinks` 가 「정상」으로 덮었다.
_REAL_SINK_HEALTH = notify.sink_health


class FakeSessions:
    """세션 제공자(`sessionref` 계약) 대역 — 핵심 테스트가 플러그인 모듈(ai_sessions)을 import
    하지 않고 세션 링크·대화 검색을 잰다. 플러그인을 끈 실행에서도 수집 오류가 안 난다.

    refs  : 색인에 있는 전체 세션 id(`exists`·`resolve_ref(s)` 의 모집단). `rows` 의 id 도 든다.
    rows  : 세션 행(dict, `session_id` 필수) — `by_id` 가 돌려준다.
    hits  : `search` 가 돌려줄 행(dict) 또는 세션 id. id 면 `rows` 의 그 행(없으면 id 만 든 행).
    seen  : `index_seen` 값.
    `calls` 에 (메서드, 인자) 를 쌓는다 — 화면 한 장에 몇 번 묻는지 재는 테스트용."""

    def __init__(self, refs=(), rows=(), hits=(), seen=""):
        self.rows = {str(r["session_id"]): dict(r) for r in rows}
        self.refs = list(dict.fromkeys([*refs, *self.rows]))
        self.hits = list(hits)
        self.seen = seen
        self.calls = []

    def href(self, sid):
        import urllib.parse
        return f"/ai/s/claude-code/{urllib.parse.quote(sid)}" if sid else ""

    def _one(self, prefix):
        found = [s for s in self.refs if prefix and s.startswith(prefix)]
        return found[0] if len(found) == 1 else ""

    def resolve_refs(self, prefixes):
        prefixes = list(prefixes)
        self.calls.append(("resolve_refs", prefixes))
        return {p: self._one(p) for p in prefixes if self._one(p)}

    def resolve_ref(self, prefix):
        self.calls.append(("resolve_ref", prefix))
        return self._one(prefix)

    def exists(self, sid):
        self.calls.append(("exists", sid))
        return sid in self.refs

    def search(self, text):
        self.calls.append(("search", text))
        return [dict(h) if isinstance(h, dict)
                else dict(self.rows.get(h) or {"session_id": h}) for h in self.hits]

    def by_id(self, ids):
        ids = list(ids)
        self.calls.append(("by_id", ids))
        return {i: dict(self.rows[i]) for i in ids if i in self.rows}

    def label(self, row):
        if row.get("custom_title"):
            return str(row["custom_title"])
        proj = str(row.get("project") or "").rstrip("/")
        return proj.rsplit("/", 1)[-1] if proj else str(row.get("session_id") or "")[:8]

    def index_seen(self):
        return self.seen


def fake_sessions(monkeypatch, refs=(), rows=(), hits=(), seen=""):
    """세션 제공자 자리에 `FakeSessions` 를 꽂고(테스트가 끝나면 되돌린다) 그 대역을 돌려준다."""
    import plugin_registry
    import sessionref
    fake = FakeSessions(refs, rows, hits, seen)
    monkeypatch.setitem(plugin_registry.PROVIDERS, sessionref.NAME, fake)
    return fake


def fake_infra(monkeypatch, snap=None):
    """현황 제공자 자리(`PROVIDERS["infra"]`)에 대역을 꽂는다(4단계 판 A) — 실제 제공자는 개인 home 플러그인이라
    관제소 레인에는 없다. 제공자가 있어야 서는 핵심 갈래(`/infra` 점검 카드, 첫 화면 점검 칸)를 재는 테스트가
    쓴다. `snapshot()` 은 `snap` 을 돌려준다(화면 함수에 스냅숏을 직접 넘기는 테스트는 기본값 None 그대로)."""
    import plugin_registry

    class _Infra:
        def snapshot(self):
            return snap
    provider = _Infra()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", provider)
    return provider


def fake_ops(monkeypatch):
    """동작 목록(`ops.CATALOG`, ⑧)에 대역 넷을 넣는다(4단계 판 A). 실제 동작은 개인 플러그인(home 의 ntfy 재시작·
    zombie-kill·slot-down, claude_accounts 의 claude-switch)이 넣어 관제소 레인에는 없다. 핵심의 확인 화면·
    `/op` 갈래(티어, 파라미터 검증, 돌아갈 자리 `back`)를 재는 테스트가 쓴다 — 이름과 티어·파라미터 꼴은
    그 실제 동작을 본떴고, 실행은 `argv` 를 띄우지 않는다(테스트는 `dispatch.run_op` 를 덮는다)."""
    import ops
    fake = {
        "ntfy-restart": {"tier": "soft", "argv": ["true"]},
        "zombie-kill": {"tier": "hard", "argv_fn": lambda pid: ["true", str(pid)],
                        "params": {"pid": "pid"}},
        "slot-down": {"tier": "hard", "argv_fn": lambda slot: ["true", str(slot)],
                      "params": {"slot": "int"}, "back": "/infra"},
        "claude-switch": {"tier": "hard", "argv_fn": lambda acct: ["true", acct],
                          "params": {"acct": "track"}, "back": "/infra/claude"},
    }
    for name, spec in fake.items():
        monkeypatch.setitem(ops.CATALOG, name, spec)
    return fake


def no_sessions(monkeypatch):
    """세션 제공자 자리를 비운다(테스트가 끝나면 되돌린다) — 「제공자 없음」 갈래를 재는 테스트용."""
    import plugin_registry
    import sessionref
    monkeypatch.delitem(plugin_registry.PROVIDERS, sessionref.NAME, raising=False)


def write_job_state(bg, state):
    """잡 폴더(`claude_run.JOBS_DIR/<bg>/state.json`)를 쓴다 — 세션 묶음이 agents `state`
    가 아니라 잡 `tempo`·대화 기록으로 갈린 뒤(이슈 #1024 spec 5.3), 「입력 기다림」 근거를 세우는 시험용.
    JOBS_DIR 은 conftest 가 임시 폴더로 돌린다."""
    import json
    import os
    import claude_run
    d = os.path.join(claude_run.JOBS_DIR, bg)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f)


def launch_from_registry(monkeypatch, conn, path, key=FAKE_MERGE_REPO_DEFAULT):
    """발사 자리를 진짜 판정(`repos.launch_cwd`)으로 되돌리고 기본 저장소 키를 등록해 이 실행기(`local`)에
    `path` 를 묶는다 — 「등록·묶기를 세운 임시 DB」(이슈 #1155 Task 10). `path` 는 있는 디렉터리여야 한다. 폴더 신뢰는
    있는 것으로 둔다(이 사용자의 `.claude.json` 을 읽지 않게)."""
    import repos as _repos
    monkeypatch.setattr(_repos, "launch_cwd", _REAL_LAUNCH_CWD)
    monkeypatch.setattr(_repos, "trusted", lambda path, claude_json=None: True)
    _repos.add(conn, key, github=f"example-org/{key}", base="develop")
    _repos.bind(conn, key, "local", str(path))
    return str(path)


# ── 임시 origin 과 복제본 둘(이슈 #1374 결정 86) ───────────────────────────────
# 원격 브랜치·받기·원격 보기 시험은 실제 저장소·네트워크를 건드리지 않는다 — bare `origin` 하나와
# 그 복제본 둘(`mine` = 나, `mate` = 팀원)로 잰다. 작성자 이름이 팀원 판정(결정 28)의 입력이라
# 커밋마다 이름을 env 로 못 박는다(사용자 전역 설정이 끼어들지 않게 전역·시스템 설정도 끈다).
import collections as _collections  # noqa: E402
import os as _os  # noqa: E402
import subprocess as _subprocess  # noqa: E402

RemotePair = _collections.namedtuple("RemotePair", "origin mine mate")


def git(path, *args, author="나", when=None):
    """`git -C <path> <args>` 의 stdout(앞뒤 공백 뺌). 작성자·커미터를 `author` 로, `when` 이 있으면
    두 시각을 그 값으로. rc≠0 이면 예외(stderr 를 싣는다)."""
    env = {**_os.environ, "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    p = _subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, env=env)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} rc={p.returncode}: {p.stderr.strip()}")
    return p.stdout.strip()


def remote_pair(tmp_path, base="develop", me="나", mate="팀원"):
    """bare `origin`(첫 커밋 `README` 하나가 든 `base`) + 복제본 `mine`(user.name=me)·`mate`(user.name=mate)."""
    root = pathlib.Path(tmp_path)
    origin, mine, mate_dir = root / "origin.git", root / "mine", root / "mate"
    git(root, "init", "-q", "--bare", "-b", base, str(origin))
    git(root, "clone", "-q", str(origin), str(mine))
    git(mine, "config", "user.name", me)
    git(mine, "config", "user.email", "me@example.com")
    git(mine, "checkout", "-q", "-b", base)
    (mine / "README").write_text("readme\n")
    git(mine, "add", "README", author=me)
    git(mine, "commit", "-q", "-m", "첫 커밋", author=me)
    git(mine, "push", "-q", "-u", "origin", base, author=me)
    git(root, "clone", "-q", str(origin), str(mate_dir))
    git(mate_dir, "config", "user.name", mate)
    git(mate_dir, "config", "user.email", "mate@example.com")
    return RemotePair(origin, mine, mate_dir)


def mate_push(pair, branch, files, msg, *, start="origin/develop", force=False):
    """`mate` 에서 `branch` 를 세워(이미 있으면 그 위, origin 에만 있으면 그것에서) `files` 를 쓰고(`None` 은
    지움) 커밋해 push 한 sha. 작성자는 `mate` 의 user.name."""
    who = git(pair.mate, "config", "user.name")
    git(pair.mate, "fetch", "-q", "origin", author=who)
    local = git(pair.mate, "branch", "--list", branch)
    if local:
        git(pair.mate, "checkout", "-q", branch, author=who)
    elif git(pair.mate, "branch", "-r", "--list", f"origin/{branch}"):
        git(pair.mate, "checkout", "-q", "-b", branch, f"origin/{branch}", author=who)
    else:
        git(pair.mate, "checkout", "-q", "-b", branch, start, author=who)
    for name, text in files.items():
        p = pathlib.Path(pair.mate) / name
        if text is None:
            git(pair.mate, "rm", "-q", "--", name, author=who)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git(pair.mate, "add", "--", name, author=who)
    git(pair.mate, "commit", "-q", "-m", msg, author=who)
    git(pair.mate, "push", "-q", *(["--force"] if force else []), "origin", f"{branch}:{branch}", author=who)
    return git(pair.mate, "rev-parse", "HEAD")


def use_repo(monkeypatch, key, path, base="develop"):
    """머지 저장소 행 `key` 의 `path`·`base` 를 바꾸고 code-server 저장소를 그 경로 하나로, 저장소 경로별
    메모(`codeview._BRANCH_MAP_CACHE`·`remotebranch`)를 비운다."""
    import codeview as _codeview
    import config as _config
    import remotebranch as _remotebranch
    monkeypatch.setitem(_config.MERGE_REPOS[key], "path", str(path))
    monkeypatch.setitem(_config.MERGE_REPOS[key], "base", base)
    monkeypatch.setattr(_config, "CODE_OPEN_REPOS", (str(path),))
    _codeview._BRANCH_MAP_CACHE.clear()
    _remotebranch.invalidate()


# ── 본문 색인(이슈 #1382) ─────────────────────────────────────────────────────
import indexer as _indexer  # noqa: E402
import textindex as _textindex  # noqa: E402


def index_docs(rows, asof=True):
    """시험이 색인기 기본 연산(`indexer.upsert_doc`)으로 문서를 넣는다. `rows` 원소는 `upsert_doc` 의 인자
    사전(`kind`·`key` 필수). `asof` 면 넣은 종류의 원천에 「끝까지 돌았다」 를 찍는다 — 안 찍으면 그
    원천은 「짓는 중」 이다."""
    conn = _indexer.connect_rw()
    try:
        for r in rows:
            _indexer.upsert_doc(conn, **r)
        if asof:
            for name in sorted({_textindex.source_of(r["kind"]) for r in rows}):
                _indexer.mark_source(conn, name)
        conn.commit()
    finally:
        conn.close()


def sync_index(names=None):
    """색인기 한 회차(`indexer.sync_once`) — 원천(tracker·리포트·플러그인)에 넣은 뒤 부른다."""
    return _indexer.sync_once(names)


def mq_item(html, key):
    """머지 큐 화면(`/merge`)의 행 하나 — `id="<key>"` 부터 다음 행(`class="mq-item`)이나 절 끝(`</section>`)까지(이슈
    #2413 판 1 — 옛 요청 카드 `<div class="card" id="mq…">` 자르기를 갈음). `key` 가 정수면 요청 행 `mq<key>`, 글이면
    그대로(줄 행 `lane-<저장소>`)."""
    key = key if isinstance(key, str) else f"mq{int(key)}"
    i = html.index(f'id="{key}"')
    ends = [j for j in (html.find('class="mq-item', i + 1), html.find("</section>", i)) if j > 0]
    return html[i:min(ends)] if ends else html[i:]


# 관제소 주소 대역(이슈 #1050) — 루트 conftest 의 fixture(`legacy_console_base`·`code_server_base`·
# `https_console_base`)가 세우는 값. 테스트가 값 자체를 쓸 땐 conftest 가 아니라 여기서 가져온다
# (conftest 는 import 되는 모듈이 아니다 — `tests/test_conftest_root.py`).
LEGACY_TEST_BASE = "http://192.0.2.8:8097"
TEST_CODE_SERVER_BASE = "https://192.0.2.9:8443"
TEST_OPS_BASE = "https://192.0.2.8:8097"


# ── git 시험 저장소(test_codecache 에서 옮김, 이슈 #20059 — 시험 모듈끼리 import 하지 않게) ─────────────────
import os as _os2  # noqa: E402
import socket as _socket  # noqa: E402

GIT_TEST_ENV = {**_os2.environ, "GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "t@example.com",
                "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def git_tester(cwd, *args):
    """작성자 `tester`·rc≠0 이면 CalledProcessError — 위 `git`(작성자 인자) 과 다른 부품이라 이름을 가른다."""
    return _subprocess.run(["git", "-C", str(cwd), *args], check=True,
                           capture_output=True, text=True, env=GIT_TEST_ENV).stdout.strip()


def git_commit(path, msg, **files):
    for name, text in files.items():
        p = path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            p.write_bytes(text)
        else:
            p.write_text(text)
    git_tester(path, "add", "-A")
    git_tester(path, "commit", "-q", "-m", msg)
    return git_tester(path, "rev-parse", "HEAD")


# ── 중계(사외 길) 요청을 실제 `console.Handler` 로(test_base_path 에서 옮김, 이슈 #20059) ─────────────────
RELAY_PREFIX = "/watchdog/c/alice"


def relay_request(srv, method, path, headers=None, body=b"", prefix=RELAY_PREFIX, origin=""):
    """`serve_inproc` 로 요청 하나를 실제 콘솔 핸들러에 넣고 (상태, 헤더 dict(소문자), 본문 bytes)."""
    import http.client
    import tlsserve
    a, b = _socket.socketpair()
    hdrs = {"Host": "relay", "Connection": "close", **(headers or {})}
    if body:
        hdrs.setdefault("Content-Length", str(len(body)))     # 머리로 주면 그 값이 이긴다(끊긴 본문 시험)
    raw = (f"{method} {path} HTTP/1.1\r\n".encode() + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()).encode()
           + b"\r\n" + body)
    th = srv.serve_inproc(a, tlsserve.RelayAddr(3, prefix, origin))
    try:
        b.settimeout(10)
        b.sendall(raw)
        b.shutdown(_socket.SHUT_WR)
        resp = http.client.HTTPResponse(b, method=method)
        resp.begin()
        data = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data
    finally:
        th.join(10)
        b.close()


# ── 화면 미리보기 스냅샷(test_preview 에서 옮김, 이슈 #20059) — 고정물 `preview_snap`(루트 conftest)이 짓는다 ──────
PREVIEW_DOC = "webapp-manager/src/main/resources/ui/WebContent"
PREVIEW_SECRET = "s3cr3t-fixture"
# 화면 호스트 HTML 은 **jar 안 서블릿**을 부른다 — 스냅샷엔 그 파일이 없다.
PREVIEW_SCREEN_HTML = ('<html><head><meta charset="utf-8">'
                       '<script src="_websquare_/javascriptLoader.wq?ts=1"></script>'
                       '</head><body></body></html>\n')
PREVIEW_CONFIG_JS_SRC = "var wq = {'img':'/cm/images/a.png', 'msg':'/lang/en.js'};\n"
PREVIEW_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"bg-code01-fixture-pixels"
PREVIEW_SCREEN_XML_SRC = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                          '<html xmlns:w2="http://www.inswave.com/websquare">'
                          '<body><w2:textbox id="t"/></body></html>\n')


def make_preview_snapshot(tmp_path, monkeypatch):
    """doc root **안팎**을 다 갖춘 진짜 스냅샷(저장소 키 `edge`).

    밖에 두는 것: `config/SiteA/` — 실 저장소에서 고객사 접속정보가 사는 자리다
    (`application*.yml`·`env.sh` 11개가 `password:`/`secret:` 을 담는다, 실측).
    `.yml` 말고 `logback-spring-prod.xml` 도 함께 두는 이유는 **타입 표에 기대지
    않기 위해서**다 — `.yml` 은 `codeview.PREVIEW_TYPES` 에 없어 doc root 를 지워도
    타입 검사가 대신 404 를 내 그물이 거짓 초록이 된다. `.xml` 은 표 안이라
    doc root 만이 막는다.
    """
    import codecache
    import config
    doc = PREVIEW_DOC
    path = tmp_path / "repo"
    path.mkdir()
    git_tester(path, "init", "-q", "-b", "main")
    git_commit(path, "[#380] 미리보기 픽스처", **{
        f"{doc}/websquare/app.js": "console.log('app');\n",
        f"{doc}/index.html": "<h1>화면</h1>\n",
        f"{doc}/cm/css/base.css": "body{margin:0}\n",
        # Task 14 — 화면 한 장이 실제로 부르는 자산의 최소 모형.
        f"{doc}/websquare/config.js": PREVIEW_CONFIG_JS_SRC,
        f"{doc}/websquare/websquare.html": PREVIEW_SCREEN_HTML,
        f"{doc}/setting/auditLog.xml": PREVIEW_SCREEN_XML_SRC,
        f"{doc}/websquare/_websquare_/wbd_R1564_babel_main.js": "/* engine */\n",
        # 제외 확장자 — `.files` 엔 오르지만 스냅샷 트리엔 안 풀린다(git archive `:!*.png`).
        f"{doc}/cm/images/bg_code01.png": PREVIEW_PNG_BYTES,
        # **doc root 밖의 제외 확장자.** git 갈래가 봉쇄 앞으로 새면 이게 새어 나간다.
        "webapp-manager/src/main/resources/config/SiteA/topology.png":
            b"\x89PNG\r\n\x1a\n" + PREVIEW_SECRET.encode(),
        "webapp-manager/src/main/resources/config/SiteA/application.yml":
            f"datasource:\n  password: {PREVIEW_SECRET}\n",
        "webapp-manager/src/main/resources/config/SiteA/logback-spring-prod.xml":
            f"<configuration><property name='pw' value='{PREVIEW_SECRET}'/></configuration>\n",
    })
    # 저장소가 루트 밖을 가리키는 심링크를 담고 있는 경우 — `git archive | tar` 가
    # 심링크를 그대로 풀고 `.files` 에도 올라온다. 즉 `.files` 멤버십 검사는
    # 이걸 통과시킨다. 막는 것은 realpath 하나뿐이다.
    _os2.symlink("/etc/passwd", str(path / doc / "link.js"))
    sha = git_commit(path, "[#380] 루트 밖 심링크")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return codecache.snapshot("edge", sha)


# ── 폰 행 누름의 도착지(이슈 #20169) ─────────────────────────────────────────

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _tree(html):
    """HTML → 가벼운 요소 나무(`{"tag", "attrs", "kids", "up"}`). 도착지 셈에만 쓴다 — 닫는 태그가 어긋나면 가장 가까운 같은 태그까지 올린다."""
    from html.parser import HTMLParser
    root = {"tag": "#root", "attrs": {}, "kids": [], "up": None}

    class P(HTMLParser):
        cur = root

        def handle_starttag(self, tag, attrs):
            el = {"tag": tag, "attrs": {k: (v if v is not None else "") for k, v in attrs}, "kids": [], "up": self.cur}
            self.cur["kids"].append(el)
            if tag not in _VOID:
                self.cur = el

        def handle_endtag(self, tag):
            n = self.cur
            while n is not root and n["tag"] != tag:
                n = n["up"]
            if n is not root:
                self.cur = n["up"]

    P(convert_charrefs=True).feed(html)
    return root


def _walk(el):
    for k in el["kids"]:
        yield k
        yield from _walk(k)


def _hit(el):
    t = el["tag"]
    return t in ("button", "a") or (t == "input" and el["attrs"].get("type") == "submit")


def _plain_link(el):
    """`web/rowpanel.js` `plainLink` 와 같은 판정 — 폼·확인 한 번 줄 밖의 `a[href]`."""
    if el is None or el["tag"] != "a" or "href" not in el["attrs"]:
        return False
    n = el
    while n is not None:
        if n["tag"] == "form" or "data-rp-confirm" in n["attrs"]:
            return False
        n = n["up"]
    return True


def tap_dest(row_html):
    """폰에서 `.rp-row` 행을 누르면 가는 곳 — `web/rowpanel.js` `dest` 를 서버 HTML 로 그대로 셈한다. 도착지 링크의 href, 없으면
    None(시트). ① `.rp-acts` 안 `[data-rp-go]` 의 링크 ② 아니면 `[data-rp-primary]` 의 누를 것이 폼 밖 링크 하나뿐일 때 그 링크.
    행 html 은 행 하나만 넘긴다(첫 `.rp-acts` 가 그 행의 것이다)."""
    root = _tree(row_html)
    acts = next((e for e in _walk(root) if "rp-acts" in e["attrs"].get("class", "").split()), None)
    if acts is None:
        return None
    inside = list(_walk(acts))
    g = next((e for e in inside if "data-rp-go" in e["attrs"]), None)
    if g is not None:
        a = g if g["tag"] == "a" and "href" in g["attrs"] else next(
            (e for e in _walk(g) if e["tag"] == "a" and "href" in e["attrs"]), None)
        if _plain_link(a):
            return a["attrs"]["href"]
    p = next((e for e in inside if "data-rp-primary" in e["attrs"]), None)
    if p is not None:
        hs = [e for e in [p, *_walk(p)] if _hit(e)]
        if len(hs) == 1 and _plain_link(hs[0]):
            return hs[0]["attrs"]["href"]
    return None


def go_marks(row_html):
    """행 html 안 `data-rp-go` 표식 수 — 한 행에 하나를 넘지 않아야 한다."""
    return len(re.findall(r"\sdata-rp-go\b", row_html))


def imports_of(tree):
    """`ast` 한 그루의 import 줄 → `(줄 번호, 맨 위 패키지 이름)`. 상대 import 는 안 센다(`test_no_team_mode`·`test_pcs_boundary` 공용)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield node.lineno, a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module.split(".")[0]


def pw_stage_off(pw):
    """시험이 짓는 스크립트의 `__PW__` 에 넣을 주소 — 터치 창을 폰 단계 이동을 끈 화면(`wd_stage=0`)으로 여는 Playwright(`pw_stage_off.mjs`).
    단계 이동이 기본 켬이라(이슈 #20200 판 3) 콘솔에 붙는 폰 시험은 `<PW>/index.mjs` 를 바로 싣지 않고 이것을 쓴다."""
    from urllib.parse import quote
    here = pathlib.Path(__file__).resolve().with_name("pw_stage_off.mjs")
    return f"{here}?pw={quote(pw, safe='/')}"


def swap_js():
    """목록이 갈리기를 기다리는 시험용 JS — `swapWatch(ctx)`·`afterSwap(page, act, times)`(이슈 #20641).

    web/flow.js 는 목록을 간 뒤 `EAT_MS` 동안 목록의 누름을 일부러 먹는다(막 바뀐 차례의 다른 이슈가 열리지 않게). 목록을 가는
    동작 뒤에 고정 시간만 쉬고 목록을 누르면, 느린 기계에서는 그 누름이 먹히거나 늦게 온 목록이 편 줄을 접어 시험이 30초를
    기다리다 진다. `afterSwap` 은 `act` 를 부르고, 그 뒤로 목록이 한 번 갈리고 먹는 시간이 지날 때까지 기다린다. 창은 `swapWatch` 를
    건 뒤에 연다. 거르기 글을 지우는 동작은 목록을 두 번 간다 — 거르기 전 목록을 바로 되돌리고(이슈 #20685) 서버에서 받은 것으로 또 간다.
    느린 기계에서는 둘이 벌어지니 그 동작은 `times` 를 2 로 준다(이슈 #20816). 갈기를 부르는 동작마다 하나씩 감싼다 — 안 감싼 동작이 부른 늦은 갈기를 다음 것이 제 것으로 센다. 진짜 콘솔에
    붙는 시험은 `LiveConsole.ready_list()` 를 먼저 부른다 — 갓 뜬 콘솔의 화면은 5초 뒤 스스로 한 번 더 간다."""
    src = (pathlib.Path(__file__).resolve().parent.parent / "web" / "flow.js").read_text(encoding="utf-8")
    eat = int(re.search(r"var EAT_MS = (\d+)", src).group(1))
    return r"""
const swapWatch = (ctx) => ctx.addInitScript(() => { const s = window.__swap = { n: 0, at: 0 };
  for (const n of ['wf:swapped', 'mv:rows']) document.addEventListener(n, () => { s.n++; s.at = Date.now(); }); });
const afterSwap = async (page, act, times = 1) => { const n = await page.evaluate(() => window.__swap.n);
  await act();
  await page.waitForFunction(([to, eat]) => window.__swap.n >= to && Date.now() - window.__swap.at > eat, [n + times, __EAT__]); };
""".replace("__EAT__", str(eat + 20))


FAKE_DRIVER_ROOT = pathlib.Path(__file__).resolve().parent / "fake_driver"


def fake_driver(monkeypatch, tmp_path):
    """가짜 구동기(`tests/fake_driver/fakedrv`, 이슈 #20632)를 이 시험의 상태 뿌리에서 싣고 그 객체를 돌려준다.
    띄운 `sleep` 은 루트 conftest 의 `_fresh_drivers` 가 거둔다."""
    import driver
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.syspath_prepend(str(FAKE_DRIVER_ROOT / "fakedrv"))
    import fakedrv_core
    obj = fakedrv_core.FakeDriver()
    driver.add([("fakedrv", obj)])
    return obj

def broken_driver(monkeypatch, tmp_path):
    """켰는데 등록이 지는 **진짜** 구동기 플러그인(표식 `DRIVER`)을 콘솔 밖 싣기 길에 둔다 — 실패 기록을 대역 없이 만든다
    (이슈 #20632). 실린 것이 없는 상태로 돌려놓으므로 다음에 `driver` 를 물으면 싣다가 진다."""
    import sys
    import driver
    import plugin_registry
    d = tmp_path / "broken-ext" / "brokendrv"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text('def register(reg):\n    raise RuntimeError("부서짐")\n', encoding="utf-8")
    (d / "DRIVER").write_text("")
    for name, value in (("_HEADLESS", {}), ("_APPLIED", set()), ("HEADLESS_FAILED", {}), ("LAST_RESULTS", []),
                        ("_ALL_RAN", False)):
        monkeypatch.setattr(plugin_registry, name, value)
    monkeypatch.setattr(driver, "_ready", False)
    monkeypatch.setattr(driver, "_failed", None)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "broken-ext"))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "brokendrv")


# ── 같은 화면을 두 길로 그려 견주기(이슈 #20719) ──────────────────────────────────────────────────────────

def still(body):
    """머지 띠의 지금 시각(`data-mpnow`, epoch 초)만 지운 본문 — 바쁜 기계에서는 그리기 한 번이 1초를 넘어 판마다 달라진다."""
    return re.sub(r'data-mpnow="\d+"', 'data-mpnow="0"', body)


def other_lines(a, b, names=("앞", "뒤"), most=12):
    """두 본문의 다른 줄(태그마다 한 줄로 끊는다) — 진 시험의 글에 실어, 다시 재현하지 않아도 무엇이 바뀌었는지 보이게."""
    import difflib
    rows = [f"{names[r[0] == '+']} {r[1:].strip()[:200]}"
            for r in difflib.unified_diff(*(re.sub(">", ">\n", x).splitlines() for x in (a, b)), n=0, lineterm="")
            if r[0] in "+-" and r[:3] not in ("---", "+++") and r[1:].strip()]
    return "\n".join(rows[:most] + [f"… 외 {len(rows) - most}줄"] * (len(rows) > most)) or "(줄 끊음만 다르다)"


def same_body(want, got, what):
    """(코드, 본문) 둘이 같은가 — 다르면 다른 줄을 싣고 진다."""
    assert got[0] == want[0], (what, got[0], want[0])
    if got[1] != want[1]:
        raise AssertionError(f"{what}: 두 길의 본문이 다르다\n" + other_lines(want[1], got[1], ("직접", "다른 길")))


def drawn_between(draw, other, what):
    """직접 그리기 A → 다른 길 B → 직접 A′. A 와 A′ 가 같을 때만 (A, B) 를 준다 — `draw`·`other` 는 (코드, 본문)을 낸다. 상대 시각
    (「방금」 → 「1분 전」)이 그 사이 넘어가면 다시 그린다(세 번까지). 세 번 다 다르면 때마다 바뀌는 값이 있다는 뜻이라, 그 줄을 싣고 진다."""
    for _ in range(3):
        a, b, a2 = draw(), other(), draw()
        if a == a2:
            return a, b
    raise AssertionError(f"직접 그리기가 세 번 다 흔들렸다: {what} (코드 {a[0]} → {a2[0]})\n" + other_lines(a[1], a2[1]))


def freeze_ages(monkeypatch):
    """화면이 읽는 두 캐시가 시험 동안 나이를 먹지 않게 한다(이슈 #20719) → 세운 시각(epoch 초). 세션 목록 캐시(`sl-list-0`)의 신선 기한은
    10초라, 바쁜 기계에서는 두 길로 그리는 사이에 지나 한쪽만 「낡았다」고 하고 뒤 갱신이 돈다. `cache` 가 보는 시계만 세운다 — 다른 모듈의
    시각은 그대로다. 산 목록(`console._agents_cache`)은 기한을 한 시간으로 늘린다(60초를 넘으면 빈 목록으로 그린다)."""
    import types
    import cache
    import console
    at = time.time()
    monkeypatch.setattr(cache, "time", types.SimpleNamespace(time=lambda: at, sleep=time.sleep, monotonic=time.monotonic))
    monkeypatch.setattr(console, "PANEL_AGENTS_AGE", 3600)
    return at


def settle_caches(timeout=60.0):
    """뒤에서 도는 캐시 갱신(`cache-swr-<키>`)이 끝나 파일이 찬 상태로 만든다 — 첫 방문은 「모으는 중」을 내고 뒤에서 채우므로, 안 기다리면
    그 갱신이 두 판 사이에 끼어든다. 못 끝나면 그 이름을 적고 진다."""
    import threading
    end = time.monotonic() + timeout
    ran = [t for t in threading.enumerate() if t.name.startswith("cache-swr-")]
    for t in ran:
        t.join(max(0.0, end - time.monotonic()))
    left = [t.name for t in ran if t.is_alive()]
    assert not left, f"캐시 갱신이 {timeout:.0f}초 안에 안 끝났다: {left}"


# 상태 뿌리를 다루는 그물(`test_wdhome_literals`·`test_homefiles`)이 함께 훑는 자리 — 생산 코드의 파이썬·셸·유닛 틀.
SCAN_DIRS = ("", "bin", "plugins", "claude-plugin", "diff-report", "secret-scrub", "systemd")
SKIP_DIRS = {".git", "node_modules", "tests", "specs", "plans", "docs", "evidence", "server", "web", "assets",
             "__pycache__", ".claude", "live-copy"}
SKIP_FILES = {"wdhome.py", "conftest.py"}


def _shebang(path):
    """확장자 없는 파일의 첫 줄(`#!` 일 때만). 못 읽으면 빈 글."""
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline()
    except (UnicodeDecodeError, OSError):
        return ""
    return first if first.startswith("#!") else ""


def is_python(path):
    if path.endswith(".py"):
        return True
    return "." not in os.path.basename(path) and "python" in _shebang(path)


def is_shell(path):
    if path.endswith(".sh"):
        return True
    if "." in os.path.basename(path):
        return False
    first = _shebang(path)
    return "sh" in first.split("/")[-1] and "python" not in first


def scan_files(wd):
    """`wd` 아래 `SCAN_DIRS` 의 파일 — 뿌리는 그 층만, 나머지는 `SKIP_DIRS` 를 건너뛰며 걷고 `test_` 는 뺀다."""
    for top in SCAN_DIRS:
        base = os.path.join(wd, top)
        if top == "":
            for fn in sorted(os.listdir(base)):
                p = os.path.join(base, fn)
                if os.path.isfile(p) and fn not in SKIP_FILES:
                    yield p
            continue
        for dp, dns, fns in os.walk(base):
            dns[:] = sorted(d for d in dns if d not in SKIP_DIRS)
            for fn in sorted(fns):
                if fn in SKIP_FILES or fn.startswith("test_"):
                    continue
                yield os.path.join(dp, fn)
