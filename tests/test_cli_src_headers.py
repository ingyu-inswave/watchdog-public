"""CLI 출처 헤더 그물(이슈 #619 7단계).

`bin/issue-*` 는 브라우저 폼과 **같은 라우트에 같은 토큰**으로 들어온다 — 서버가
인증으로는 못 가른다. 헤더 둘(`X-Watchdog-Src`·`X-Watchdog-Session`)이 그 유일한
구분이고, 스크립트마다 손으로 적으면 새 CLI 가 늘 때 조용히 빠진다.

**이 그물은 파일이 아니라 요청 자리를 센다.** 처음엔 "파일 어딘가에
`cli_src_headers(` 가 있으면 통과" 였는데, 그 꼴로는 헤더를 **GET 에만** 붙인
`bin/issue-answer` 가 초록으로 지나갔다 — 서버가 출처를 심는 자리는
`console.Handler.do_POST` 하나뿐이라(`_req_src()` 의 유일한 호출처) GET 에 붙인
헤더는 no-op 이다. 즉 헤더가 붙은 유일한 자리가 서버가 안 읽는 유일한 자리였다.
그래서 지금은 **POST 를 치는 함수마다** 그 함수 안에 헤더 조립이 있는지 본다.
세션 CLI 가 공용 도우미 `config.cli_request` 로 옮긴 뒤(이슈 #1159)에는 도우미가 헤더를 싣는다 — 그 자리는
첫 인자가 제 스크립트 이름인지를 본다.
"""
import ast
import glob
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")

# 출처를 실어야 하는 CLI = **이슈 행이나 이슈 로그 행을 만들 수 있는** 것.
# 아래는 관제소에 POST 를 치지만 대상이 아닌 것들과 그 사유다. 목록으로 두는
# 이유: 사유 없이 빠져 있으면 다음 사람이 "빠뜨린 것" 인지 "뺀 것" 인지 못 가른다.
EXEMPT = {
    "console": "화면 폼과 **같은 요청**을 일부러 흉내 내는 범용 드라이버다 — "
               "머리말이 그 계약이고, 여기서는 `web` 이 맞는 기록이다.",
    "project-brief": "프로젝트 브리프만 갈아 끼운다 — 이슈 로그를 안 남긴다.",
}


def _is_post(call):
    """`urllib.request.Request(…)` 한 자리가 POST 인가.

    `method="POST"` 뿐 아니라 `method=method`(변수)와 **method 를 안 주고 `data`
    만 준 꼴**도 POST 다 — urllib 은 data 가 있으면 POST 로 보낸다."""
    kw = {k.arg: k.value for k in call.keywords if k.arg}
    m = kw.get("method")
    if m is None:
        return "data" in kw
    if isinstance(m, ast.Constant):
        return str(m.value).upper() == "POST"
    return True                      # 변수 — POST 를 탈 수 있다


def _request_calls(tree):
    """`urllib.request.Request(` 호출 노드 전부."""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if isinstance(f, ast.Attribute) and f.attr == "Request":
            out.append(n)
    return out


def _helper_calls(tree):
    """`cli_request(` 호출 노드 전부(이슈 #1159 — 세션 CLI 의 공용 도우미). 도우미가 출처 헤더를 싣는다 —
    그 자리에서 볼 것은 첫 인자(스크립트 이름)다."""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        if name == "cli_request":
            out.append(n)
    return out


def _helper_name(call):
    first = call.args[0] if call.args else None
    return first.value if isinstance(first, ast.Constant) else None


def _enclosing(tree, node):
    """`node` 를 품은 최내곽 함수 노드(없으면 모듈)."""
    best = tree
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if (getattr(n, "lineno", 0) <= node.lineno
                <= getattr(n, "end_lineno", 0)):
            if best is tree or n.lineno >= best.lineno:
                best = n
    return best


def _writers():
    """이슈·로그 행을 만들 수 있는 `bin/*` CLI 전수 → [(이름, 소스, 트리)].

    `relay-guard`·`coord-launch`·`coord-handover` 는 이름이 `issue*` 가 아니어도 대상이다 — 인계 잠금
    (`lease`)과 조각 발사, 조정자 세대 교체가 이슈 로그 줄을 남긴다(이슈 #841). 조각 발사와 세대 교체는 출처
    헤더의 세션 칸이 곧 호출자 판정이라 헤더가 빠지면 어느 세션이 불러도 사람으로 읽혀 그 판정이 사라진다.
    `steward` 는 이슈 관리인(이슈 #914) — 관리인 행동이 이슈 로그 줄을 남기고, 헤더의 `cli:steward` 가 관리인
    라우트의 출처 판정 재료다. `field-start` 는 기술지원 이슈를 만들고 띄운다(이슈 #2022). `merge-bump` 는 당긴 쪽·밀린
    쪽 이슈에 로그 줄을 남기고, 헤더가 그 줄의 「누가」다(이슈 #2362). `secretary-ledger` 는 조수 이슈에
    `[조수 원장]` 줄을 남기고, `secretary-start` 는 그 이슈를 만들고 띄운다(이슈 #20111). `connect` 는 이어 붙이기 이슈를 만들고 띄우고,
    `mylink` 는 「내 링크」를 더한다(이슈 #20434 판 4). `thoughts --delete` 는 승인한 이슈에 지운 수를 남긴다(이슈 #20838)."""
    out = []
    for p in sorted(glob.glob(os.path.join(BIN, "issue*"))
                    + [os.path.join(BIN, "merge-request"), os.path.join(BIN, "merge-bump"),
                       os.path.join(BIN, "relay-guard"), os.path.join(BIN, "relay"),
                       os.path.join(BIN, "field-start"), os.path.join(BIN, "secretary-ledger"), os.path.join(BIN, "secretary-start"),
                       os.path.join(BIN, "coord-launch"), os.path.join(BIN, "coord-handover"),
                       os.path.join(BIN, "steward"), os.path.join(BIN, "tool"),
                       os.path.join(BIN, "connect"), os.path.join(BIN, "mylink"), os.path.join(BIN, "thoughts")]):
        name = os.path.basename(p)
        if name in EXEMPT:
            continue
        src = open(p, encoding="utf-8").read()
        if "urllib.request.Request(" not in src and "cli_request(" not in src:
            continue
        out.append((name, src, ast.parse(src)))
    return out


def _post_sites():
    """[(CLI 이름, POST 를 치는 함수 이름, 그 함수 안에 헤더가 있나)]."""
    sites = []
    for name, src, tree in _writers():
        for call in _request_calls(tree):
            if not _is_post(call):
                continue
            fn = _enclosing(tree, call)
            body = ast.get_source_segment(src, fn) or src
            sites.append((name, getattr(fn, "name", "<module>"),
                          "cli_src_headers(" in body))
        for call in _helper_calls(tree):
            if not _is_post(call):
                continue
            fn = _enclosing(tree, call)
            sites.append((name, getattr(fn, "name", "<module>"), _helper_name(call) == name))
    return sites


def test_there_are_writers_to_check():
    """대상이 0건이면 아래 전수 검사가 **조용히 통과**한다(grep 0건 fail-open)."""
    assert len(_writers()) >= 16, [n for n, _s, _t in _writers()]


def test_there_are_post_sites_to_check():
    """요청 자리도 마찬가지 — AST 가 아무것도 못 찾으면 fail-open 이다."""
    assert len(_post_sites()) >= 16


def test_every_post_site_sends_its_source_header():
    """**POST 를 치는 함수마다** 헤더가 있어야 한다(파일 어딘가가 아니라)."""
    bad = [f"{n}:{fn}" for n, fn, ok in _post_sites() if not ok]
    assert not bad, f"출처 헤더 없는 POST 자리: {bad}"


def test_header_name_matches_the_script():
    """`cli:issue-log` 가 다른 스크립트에 복사되면 화면이 거짓말을 한다."""
    wrong = [n for n, src, _t in _writers()
             if f'cli_src_headers("{n}")' not in src and f'cli_request("{n}"' not in src]
    wrong += [f"{n}:{c.lineno}" for n, _src, t in _writers()
              for c in _helper_calls(t) if _helper_name(c) != n]
    assert not wrong, f"자기 이름을 안 쓰는 CLI: {wrong}"


def test_headers_are_assembled_in_one_place():
    """손으로 적은 사본이 남아 있으면 헬퍼를 고쳐도 그 자리는 안 따라온다."""
    hand = [n for n, src, _t in _writers() if '"X-Watchdog-Src"' in src]
    assert not hand, f"헤더를 손으로 적은 CLI: {hand}"


def test_exemptions_name_a_real_file_and_a_reason():
    """면제 목록이 사라진 파일을 가리키면 그건 사유가 아니라 잔재다."""
    for name, why in EXEMPT.items():
        assert os.path.exists(os.path.join(BIN, name)), name
        assert len(why) > 20, name


def test_helper_shape(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0188aa9d-3acb-445c-b362")
    h = config.cli_src_headers("issue-log")
    assert h == {"X-Watchdog-Src": "cli:issue-log",
                 "X-Watchdog-Session": "0188aa9d"}


def test_helper_without_a_session(monkeypatch):
    """세션 밖(사람 터미널)에서도 kind 는 `cli` 다 — 세션 칸만 빈다."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert config.cli_src_headers("issue-new") == {
        "X-Watchdog-Src": "cli:issue-new", "X-Watchdog-Session": ""}


# ── 왕복 한 번 — 소스를 세는 그물이 못 재는 것 ────────────────────────────────
#
# 위 검사는 전부 **소스 텍스트**를 본다. `cli_src_headers` 가 빈 사전을 내도
# (`test_helper_shape` 말고는) 초록이고, urllib 이 헤더를 어떻게 싣는지도 안 잰다.
# 아래 한 건이 실제 소켓을 태워 서버가 읽는 값을 본다.

@pytest.fixture
def stub_console():
    """받은 요청의 헤더를 되돌려 주는 최소 관제소."""
    import http.server
    import threading
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            seen["path"] = self.path
            seen["src"] = self.headers.get("X-Watchdog-Src")
            seen["session"] = self.headers.get("X-Watchdog-Session")
            self.send_response(302)
            self.send_header("Location", "/")
            self.end_headers()

        def do_GET(self):                        # noqa: N802
            # urllib 은 302 를 GET 으로 따라간다 — 이 갈래가 없으면 stub 이
            # 501 을 내고 CLI 가 실패로 읽는다(실 서버는 상세 화면을 준다).
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):               # 테스트 출력 오염 방지
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_cli_actually_puts_the_headers_on_the_wire(stub_console, monkeypatch):
    base, seen = stub_console
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", "t0ken")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0188aa9d-3acb-445c-b362")
    import runpy
    sys.argv = ["issue-log", "97", "왕복 확인"]
    runpy.run_path(os.path.join(BIN, "issue-log"), run_name="__main__")
    assert seen["path"] == "/issues/97/log"
    assert seen["src"] == "cli:issue-log"
    assert seen["session"] == "0188aa9d"


# ── 짝 기록 헤더(이슈 #20161 판 2) ──────────────────────────────────────────

def test_helper_with_src_mid(monkeypatch):
    """꼴에 맞는 짝 값만 셋째 열쇠로 싣는다 — 꼴 밖이면 지금 두 열쇠 그대로다."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0188aa9d-3acb-445c-b362")
    assert config.cli_src_headers("issue-log", "c0123abcd") == {
        "X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": "0188aa9d",
        "X-Watchdog-Src-Mid": "c0123abcd"}
    assert config.cli_src_headers("issue-log", "dec-7")["X-Watchdog-Src-Mid"] == "dec-7"
    for bad in ("bad", "c0123abcde", ""):
        assert config.cli_src_headers("issue-log", bad) == {
            "X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": "0188aa9d"}


def test_worker_pc_adds_its_name(monkeypatch, tmp_path):
    """작업자 PC 에서만 넷째 열쇠가 선다(이슈 #20676) — 관제소 PC 의 머리는 이름 파일이 남아 있어도 그대로다."""
    import owner
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "pc-name").write_text("w1\n")
    plain = {"X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": ""}
    assert config.cli_src_headers("issue-log") == plain
    owner.write(False, 1, "tower")
    assert config.cli_src_headers("issue-log") == {**plain, "X-Watchdog-Pc": "w1"}


def test_worker_pc_name_goes_on_the_wire(stub_console, monkeypatch, tmp_path):
    import http.server
    import runpy
    import owner
    base, _seen = stub_console
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "pc-name").write_text("w1\n")
    owner.write(False, 1, "tower")
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", "t0ken")
    got = {}
    orig = http.server.BaseHTTPRequestHandler.parse_request

    def spy(self):
        ok = orig(self)
        if self.command == "POST":
            got["pc"] = self.headers.get("X-Watchdog-Pc")
        return ok
    monkeypatch.setattr(http.server.BaseHTTPRequestHandler, "parse_request", spy)
    monkeypatch.setattr(sys, "argv", ["issue-log", "97", "왕복 확인"])
    runpy.run_path(os.path.join(BIN, "issue-log"), run_name="__main__")
    assert got["pc"] == "w1"


def test_no_cli_writes_the_mid_header_by_hand():
    """짝 헤더 글자도 `config` 에만 있다 — 손으로 적은 CLI 는 도우미의 꼴 검사를 건너뛴다."""
    hand = [n for n, src, _t in _writers() if "X-Watchdog-Src-Mid" in src]
    assert not hand, f"짝 헤더를 손으로 적은 CLI: {hand}"


def test_issue_log_puts_src_mid_on_the_wire(stub_console, monkeypatch):
    base, seen = stub_console
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", "t0ken")
    import http.server
    got = {}
    orig = http.server.BaseHTTPRequestHandler.parse_request

    def spy(self):
        ok = orig(self)
        if self.command == "POST":
            got["mid"] = self.headers.get("X-Watchdog-Src-Mid")
        return ok
    monkeypatch.setattr(http.server.BaseHTTPRequestHandler, "parse_request", spy)
    import runpy
    monkeypatch.setattr(sys, "argv", ["issue-log", "97", "--src-mid", "c0123abcd", "같은 이슈로 묶음"])
    runpy.run_path(os.path.join(BIN, "issue-log"), run_name="__main__")
    assert seen["path"] == "/issues/97/log"
    assert got["mid"] == "c0123abcd"
