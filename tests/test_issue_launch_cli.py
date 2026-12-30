"""bin/issue-launch — 이미 있는 이슈를 화면 「발사」와 같게 지금 띄운다(이슈 #1284).

세션이 `bin/console post /issues/<N>/session skip_perms=1 notify=1 … pf_force=1` 의 숨은 칸을 외워야만
막힘 없이 띄울 수 있었다 — #1216·#1270·#1282 가 「판 짜기가 안 됐다」 권고에 멈춰 사용자에게 되물었다.
가짜 관제소는 진짜 HTTP 서버이고, 안내 화면은 `issues._preflight_page` 가 실제로 그린 글이다."""
import http.server
import importlib.machinery
import importlib.util
import os
import sys
import threading
import urllib.parse

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import issues  # noqa: E402
import preflight  # noqa: E402
import tracker  # noqa: E402


def _load():
    path = os.path.join(ROOT, "bin", "issue-launch")
    spec = importlib.util.spec_from_loader(
        "issue_launch_cli", importlib.machinery.SourceFileLoader("issue_launch_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = _load()


class _Stub:
    """응답을 차례로 내는 가짜 관제소 — (상태, 본문) 목록. 받은 폼과 출처 헤더를 기록한다."""

    def __init__(self, replies):
        self.seen = []
        stub = self
        replies = list(replies)

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                stub.seen.append({"path": self.path,
                                  "form": dict(urllib.parse.parse_qsl(self.rfile.read(n).decode())),
                                  "src": self.headers.get("X-Watchdog-Src")})
                status, body = replies.pop(0)
                payload = body.encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", body or "/issues/7")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever,
                                  kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()


def _run(monkeypatch, replies, *args):
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    with _Stub(replies) as s:
        monkeypatch.setenv("WATCHDOG_OPS", s.base)
        code = cli.main(["issue-launch", *args])
    return code, s


def _preflight(conn, monkeypatch, body, fail=False):
    monkeypatch.setattr(preflight, "check_body", lambda b: (
        ([{"label": "ssh 192.0.2.99 (22)", "ok": False, "detail": "timed out"}], "timed out")
        if fail else ([], "")))
    iid = tracker.create(conn, "이슈", body=body, size="M")
    return issues._preflight_page(iid, tracker.get(conn, iid), {"token": ["t"]})


def test_launches_with_screen_defaults_in_one_post(monkeypatch, capsys):
    """302 면 떴다 — 권한 생략·알림은 화면 발사 카드의 초기 체크처럼 켜서 보내고, 출처는 CLI 로 남는다."""
    code, s = _run(monkeypatch, [(302, "")], "7", "--model", "opus", "--effort", "high")
    assert code == 0
    assert capsys.readouterr().out.strip() == f"launched #7 {s.base}/issues/7"
    (req,) = s.seen
    assert req["path"] == "/issues/7/session" and req["src"] == "cli:issue-launch"
    assert req["form"] == {"token": "t", "skip_perms": "1", "notify": "1",
                           "model": "opus", "effort": "high"}


def test_a_launch_that_waits_for_a_slot_says_queued(monkeypatch, capsys):
    """API 자리를 기다리는 것은 뜬 것도 실패도 아니다 — 다시 보내지 않게 0 이다(이슈 #20731)."""
    code, s = _run(monkeypatch, [(302, "/issues/7?look=queued#launch")], "7")
    assert code == 0 and len(s.seen) == 1
    assert capsys.readouterr().out.strip() == f"queued #7 {s.base}/issues/7 — API 자리가 나면 관제소가 띄운다"


def test_advice_only_card_is_passed_without_asking(conn, monkeypatch, capsys):
    """「판 짜기가 안 됐다」만 돌아오면 권고다 — pf_force=1 로 스스로 한 번 더 보내 띄운다."""
    page = _preflight(conn, monkeypatch, "본문 한 줄")
    code, s = _run(monkeypatch, [(200, page), (302, "")], "#7")
    assert code == 0 and "launched #7" in capsys.readouterr().out
    assert [r["form"].get("pf_force") for r in s.seen] == [None, "1"]


def test_unreachable_resource_stops_and_points_to_force(conn, monkeypatch, capsys):
    """닿지 않는 자원은 권고가 아니다 — 다시 보내지 않고 화면 글과 --force 를 낸다(종료코드 3)."""
    page = _preflight(conn, monkeypatch, "ssh 192.0.2.99 확인", fail=True)
    code, s = _run(monkeypatch, [(200, page)], "7")
    err = capsys.readouterr().err
    assert code == cli.NOT_LAUNCHED == 3 and len(s.seen) == 1
    assert "도달성 검사 실패" in err and "issue-launch 7 --force" in err


def test_force_sends_pf_force_first(monkeypatch):
    code, s = _run(monkeypatch, [(302, "")], "7", "--force")
    assert code == 0 and s.seen[0]["form"]["pf_force"] == "1"


def test_live_session_refusal_is_failure_with_reason(monkeypatch, capsys):
    """산 세션 가드(409)는 --force 로도 못 넘는 거절이다 — 사유를 내고 다시 보내지 않는다."""
    import ui
    page = ui.page("이슈 #7 발사 거절", '<div class="card"><div class="card-head">'
                   '<span class="card-title">이 이슈에 도는 세션이 있다</span></div>'
                   '<p class="meta">한 이슈에 세션은 하나다</p></div>')
    code, s = _run(monkeypatch, [(409, page)], "7")
    err = capsys.readouterr().err
    assert code == 1 and len(s.seen) == 1
    assert "발사하지 못했다(409): 이 이슈에 도는 세션이 있다 — 한 이슈에 세션은 하나다" in err


def test_maybe_started_500_says_do_not_resend(monkeypatch, capsys):
    import ui
    page = ui.page("이슈", ui.alert("발사를 확정하지 못했다", "boom", "세션이 떠 있을 수도 있다"))
    code, s = _run(monkeypatch, [(500, page)], "7")
    err = capsys.readouterr().err
    assert code == 1 and len(s.seen) == 1 and "다시 보내지 말고" in err


def test_opt_outs_drop_the_checkboxes(monkeypatch):
    code, s = _run(monkeypatch, [(302, "")], "7", "--no-skip-perms", "--no-notify")
    assert code == 0 and s.seen[0]["form"] == {"token": "t"}


@pytest.mark.parametrize("argv", [[], ["x"], ["7", "--model"], ["7", "--bogus"], ["7", "8"]])
def test_bad_args_exit_2_with_usage(argv, capsys):
    assert cli.main(["issue-launch", *argv]) == 2
    assert "usage: issue-launch <이슈번호>" in capsys.readouterr().err


@pytest.mark.parametrize("on_path", [True, False])
def test_issue_new_points_to_issue_launch(monkeypatch, capsys, on_path):
    """등록한 세션이 띄우는 길을 바로 본다 — stdout 1행은 그대로, 안내는 stderr(이슈 #1284).
    `watchdog` 이 PATH 에 있으면 사람이 치는 꼴, 없으면 절대경로다(이슈 #20089)."""
    loader = importlib.machinery.SourceFileLoader("issue_new_cli2", os.path.join(ROOT, "bin", "issue-new"))
    spec = importlib.util.spec_from_loader("issue_new_cli2", loader)
    new = importlib.util.module_from_spec(spec)
    loader.exec_module(new)

    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    monkeypatch.setattr(new.urllib.request, "build_opener", lambda *a: _Opener())
    monkeypatch.setattr(new.shutil, "which", lambda name: "/usr/local/bin/watchdog" if on_path else None)
    new.main(["issue-new", "제목", "--size", "M"])
    cap = capsys.readouterr()
    assert cap.out.strip() == "#42 http://ops.example/issues/42"
    want = "watchdog issue-launch 42" if on_path else f"{os.path.join(ROOT, 'bin', 'issue-launch')} 42"
    assert cap.err.strip() == f"띄우려면: {want}"
    assert "issue-launch <번호>" in new.now_error("M", "", [])
