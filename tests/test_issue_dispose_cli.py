"""#1963 판 2 Task 2 — `bin/issue-dispose`: 판 밖 위임 처분 CLI.

가짜 관제소(`tests/test_issue_split_cli.py` 꼴)로 잰다 — 경로·본문 키·출처 머리, 409 → 종료 코드 3 과 본문 출력,
「등록만」의 필수 인자가 빠지면 서버에 보내지 않고 1."""
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(HERE, "bin", "issue-dispose")


def _load_cli():
    loader = importlib.machinery.SourceFileLoader("issue_dispose_cli", CLI)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@pytest.fixture
def cli():
    return _load_cli()


def _fake_resp(text):
    class _R:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return text.encode("utf-8")
    return _R()


def _fake_console(monkeypatch, answer):
    seen = []

    class _Opener:
        def open(self, req, timeout=None):
            seen.append(req)
            return answer(req)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: _Opener())
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None, **kw: _Opener().open(req, timeout))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcd1234-5678")
    return seen


def _http_error(req, code, text):
    return urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(text.encode("utf-8")))


def test_register_posts_form_with_source_headers(cli, monkeypatch, capsys, tmp_path):
    body = tmp_path / "b.md"
    body.write_text("재현: 로그 한 줄\n", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("등록만 #20 — 띄우지 않는다 · 결정 7.3"))
    rc = cli.main(["issue-dispose", "7", "등록만", "로그 줄 오타", "--why", "판 밖", "--size", "S",
                   "--body-file", str(body), "--dep", "--for", "7.2"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "등록만 #20 — 띄우지 않는다 · 결정 7.3"
    req, = seen
    assert req.full_url == "http://ops.example/issues/7/dispose" and req.get_method() == "POST"
    assert dict(urllib.parse.parse_qsl(req.data.decode(), keep_blank_values=True)) == {
        "kind": "등록만", "title": "로그 줄 오타", "why": "판 밖", "size": "S", "body": "재현: 로그 한 줄\n",
        "dep": "1", "covered": "", "for": "7.2"}
    assert req.get_header("X-watchdog-src") == "cli:issue-dispose"
    assert req.get_header("X-watchdog-session") == "abcd1234"
    assert req.get_header("X-watchdog-token") == "tok"


def test_continue_defaults_to_size_s(cli, monkeypatch, capsys):
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("이어서 「y」 — 이 판에서 고친다 · 결정 7.4"))
    assert cli.main(["issue-dispose", "7", "이어서", "y", "--why", "같은 파일"]) == 0
    form = dict(urllib.parse.parse_qsl(seen[0].data.decode(), keep_blank_values=True))
    assert form["kind"] == "이어서" and form["size"] == "S" and form["dep"] == ""


def test_record_only_with_covered(cli, monkeypatch):
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("기록만 「z」 → #9 이 맡음 — … · 결정 7.5"))
    assert cli.main(["issue-dispose", "7", "기록만", "z", "--why", "같은 일", "--covered", "9"]) == 0
    form = dict(urllib.parse.parse_qsl(seen[0].data.decode(), keep_blank_values=True))
    assert form["covered"] == "9" and form["body"] == "" and form["size"] == ""


def test_refusal_409_exits_3_and_prints_body(cli, monkeypatch, capsys):
    why = "거절(위험): 발견 글에 위험 낱말 「운영」이 있다 — 결정으로 물어라"
    _fake_console(monkeypatch, lambda req: (_ for _ in ()).throw(_http_error(req, 409, why)))
    rc = cli.main(["issue-dispose", "7", "기록만", "운영 로그", "--why", "x"])
    assert rc == 3
    assert capsys.readouterr().out.strip() == why


@pytest.mark.parametrize("code", [400, 500])
def test_other_errors_exit_1(cli, monkeypatch, capsys, code):
    _fake_console(monkeypatch, lambda req: (_ for _ in ()).throw(_http_error(req, code, "일부만 됐다: #20 생성")))
    assert cli.main(["issue-dispose", "7", "기록만", "z", "--why", "x"]) == 1
    err = capsys.readouterr().err
    assert str(code) in err and "일부만 됐다" in err


@pytest.mark.parametrize("argv", [
    ["7", "등록만", "제목", "--why", "x", "--size", "S"],                      # 본문 파일 없음
    ["7", "등록만", "제목", "--why", "x", "--body-file", "/nonexistent.md"],   # 크기 없음
    ["7", "등록만", "제목", "--why", "x", "--size", "S", "--body-file", "/nonexistent/b.md"],  # 못 읽음
    ["7", "기록만", "제목"],                                                   # 근거 없음
    ["7", "모름", "제목", "--why", "x"],
    ["x7", "기록만", "제목", "--why", "x"],
    ["7", "기록만", "--why", "x"],
    ["7", "기록만", "제목", "--why", "x", "--bogus"],
    ["7", "기록만", "제목", "--why"]])
def test_bad_args_send_nothing_and_exit_1(cli, monkeypatch, argv):
    seen = _fake_console(monkeypatch, lambda req: pytest.fail("인자 실수인데 요청을 보냈다"))
    assert cli.main(["issue-dispose", *argv]) == 1
    assert seen == []


def test_help_sends_nothing_and_documents_the_address_form(cli, monkeypatch, capsys):
    seen = _fake_console(monkeypatch, lambda req: pytest.fail("help 인데 요청을 보냈다"))
    assert cli.main(["issue-dispose", "7", "기록만", "--help"]) == 0
    out = capsys.readouterr().out
    assert seen == [] and "결정 <발견처>.<번호>" in out and "종료 코드" in out


def test_real_process_exit_code_3(tmp_path):
    """진짜 프로세스 — 409 면 종료 코드 3, 거절 글은 표준 출력이다."""
    import http.server
    import threading
    why = "거절(상한): 오늘 관제소 위임 처분이 15건으로 상한 15건에 닿았다 — 결정으로 물어라"
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.path, self.headers.get("X-Watchdog-Src"), self.rfile.read(n).decode()))
            data = why.encode("utf-8")
            self.send_response(409)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = dict(os.environ, WATCHDOG_OPS=f"http://127.0.0.1:{srv.server_port}", WATCHDOG_TOKEN="tok",
               WATCHDOG_SITE="/nonexistent/site.toml", WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    try:
        p = subprocess.run([sys.executable, CLI, "7", "기록만", "관찰", "--why", "x"], env=env,
                           capture_output=True, text=True, timeout=60)
    finally:
        srv.shutdown()
        srv.server_close()
    assert p.returncode == 3, (p.stdout, p.stderr)
    assert p.stdout.strip() == why
    assert [(path, src) for path, src, _b in seen] == [("/issues/7/dispose", "cli:issue-dispose")]



def test_register_repo_is_sent_only_when_given(cli, monkeypatch, tmp_path):
    """`--repo <키>`(이슈 #2005) — 새 이슈의 저장소. 안 주면 폼에 칸이 없다(서버가 발견처의 `repo:` 를 잇는다)."""
    body = tmp_path / "b.md"
    body.write_text("재현\n", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("등록만 #20 — … · 결정 7.3"))
    assert cli.main(["issue-dispose", "7", "등록만", "제목", "--why", "x", "--size", "S",
                     "--body-file", str(body), "--repo", "edge"]) == 0
    assert cli.main(["issue-dispose", "7", "등록만", "제목", "--why", "x", "--size", "S",
                     "--body-file", str(body)]) == 0
    forms = [dict(urllib.parse.parse_qsl(r.data.decode(), keep_blank_values=True)) for r in seen]
    assert forms[0]["repo"] == "edge" and "repo" not in forms[1]


def test_repo_on_other_kinds_is_refused_before_sending(cli, monkeypatch, capsys):
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("x"))
    assert cli.main(["issue-dispose", "7", "기록만", "z", "--why", "x", "--repo", "edge"]) == 1
    assert seen == [] and "등록만" in capsys.readouterr().err


def test_settled_is_sent_only_when_given(cli, monkeypatch, capsys, tmp_path):
    body = tmp_path / "b.md"
    body.write_text("재현", encoding="utf-8")
    seen = _fake_console(monkeypatch, lambda req: _fake_resp("등록만 #20 — 지금은 띄우지 않는다 · 결정 7.3"))
    args = ["issue-dispose", "7", "등록만", "로그 줄 오타", "--why", "판 밖", "--size", "S", "--body-file", str(body)]
    assert cli.main([*args, "--settled", "7.3"]) == 0 and cli.main(args) == 0
    forms = [dict(urllib.parse.parse_qsl(r.data.decode(), keep_blank_values=True)) for r in seen]
    assert forms[0]["settled"] == "7.3" and "settled" not in forms[1]
    assert cli.main([*args, "--settled", " "]) == 1 and cli.main([*args, "--settled"]) == 1
    assert cli.main(["issue-dispose", "7", "기록만", "z", "--why", "x", "--settled", "7.3"]) == 1
    assert len(seen) == 2
