"""#914 Task 8 — bin/steward: 폼·출처 헤더·종료 코드."""
import http.server
import json
import os
import runpy
import sys
import threading
import time
import urllib.parse

import pytest

import console
import tracker
from helpers import LiveConsole, new_issue, open_round

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "steward")


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture(autouse=True)
def _never_the_real_console(monkeypatch, tmp_path):
    """이 파일의 어느 시험도 진짜 관제소·진짜 토큰에 닿지 않는다 — 주소는 아무도 안 듣는 포트, 토큰은
    가짜, 홈은 임시 폴더(`~/.watchdog/token` 을 못 읽는다). 시험이 필요한 값만 덮어쓴다."""
    monkeypatch.setenv("WATCHDOG_OPS", "http://127.0.0.1:9")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


@pytest.fixture
def cli(monkeypatch):
    # 스크립트가 `sys.path` 앞에 제 폴더를 꽂는다 — 테스트마다 되돌린다.
    monkeypatch.setattr(sys, "path", list(sys.path))
    return runpy.run_path(BIN, run_name="steward_cli")


@pytest.fixture
def stub(monkeypatch):
    """받은 요청을 적어 두고 정해 둔 답을 돌려주는 최소 관제소. `raw` 가 있으면 JSON 대신 그 글을
    싣고, `length` 가 있으면 그 길이를 선언한다(실제보다 크게 선언하면 본문이 도중에 끊긴다)."""
    seen = {}
    reply = {"code": 200, "obj": {"ok": True, "msg": "제안 — #12 승인"}, "raw": None, "length": None}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                                   # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            seen["path"] = self.path
            seen["src"] = self.headers.get("X-Watchdog-Src")
            seen["session"] = self.headers.get("X-Watchdog-Session")
            seen["token"] = self.headers.get("X-Watchdog-Token")
            seen["form"] = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8"),
                                                 keep_blank_values=True)
            data = (reply["raw"] if reply["raw"] is not None
                    else json.dumps(reply["obj"], ensure_ascii=False)).encode("utf-8")
            self.send_response(reply["code"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(reply["length"] or len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):                           # 테스트 출력 오염 방지
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    monkeypatch.setenv("WATCHDOG_OPS", f"http://127.0.0.1:{srv.server_port}")
    try:
        yield seen, reply
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_script_is_an_executable_python_program():
    """세션이 발사문이 알려 준 `bin/steward`(`config.CLI_BIN`)를 곧바로 부른다 — 실행 권한과 shebang 이 있어야 한다."""
    assert os.access(BIN, os.X_OK)
    with open(BIN, encoding="utf-8") as f:
        assert f.readline().strip() == "#!/usr/bin/env python3"


# ── 보내는 것 ──────────────────────────────────────────────────────────────

def test_launch_sends_the_form_with_the_source_header(cli, stub, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0188aa9d-3acb-445c-b362")
    seen, _reply = stub
    rc = cli["main"](["steward", "launch", "12", "--why", "근거", "--deps", "keep"])
    assert rc == 0
    assert seen["path"] == "/api/steward/launch" and seen["src"] == "cli:steward"
    assert seen["session"] == "0188aa9d" and seen["token"] == "tok"
    assert seen["form"] == {"iid": ["12"], "why": ["근거"], "deps": ["keep"]}
    assert capsys.readouterr().out.strip() == "제안 — #12 승인"


@pytest.mark.parametrize("argv, form", [
    (["sheet"], {}),
    (["launch", "12", "--why", "근거", "--deps", "drop", "--prio", "high"],
     {"iid": ["12"], "why": ["근거"], "deps": ["drop"], "prio": ["high"]}),
    (["close", "12", "--kind", "dup", "--ref", "#7", "--why", "같은 일"],
     {"iid": ["12"], "kind": ["dup"], "ref": ["#7"], "why": ["같은 일"]}),
    (["close", "12", "--kind", "void", "--why", "전제가 사라졌다"],
     {"iid": ["12"], "kind": ["void"], "why": ["전제가 사라졌다"]}),
    (["dep", "12", "--on", "7", "--why", "7 결과가 전제"],
     {"iid": ["12"], "on": ["7"], "why": ["7 결과가 전제"]}),
    (["defer", "12", "--why", "메모 줄"], {"iid": ["12"], "why": ["메모 줄"]}),
    (["human", "12", "--hint", "me", "--why", "고객 확인"],
     {"iid": ["12"], "hint": ["me"], "why": ["고객 확인"]}),
    (["size", "12", "M"], {"iid": ["12"], "size": ["M"]}),
    (["done"], {}),
], ids=["sheet", "launch", "close-dup", "close-void", "dep", "defer", "human", "size", "done"])
def test_every_subcommand_posts_its_own_route_and_fields(cli, stub, argv, form):
    """필드 이름은 `steward.check` 가 읽는 이름과 같아야 한다 — 하나가 빠지면 서버는 「없다」로 거절한다."""
    seen, reply = stub
    reply["obj"] = {"ok": True, "msg": "받았다", "text": "", "sheet": {}}
    assert cli["main"](["steward", *argv]) == 0
    assert seen["path"] == f"/api/steward/{argv[0]}"
    assert seen["form"] == form


def test_merge_reads_the_body_file(cli, stub, tmp_path):
    seen, _reply = stub
    body = tmp_path / "body.md"
    body.write_text("합친 본문\n", encoding="utf-8")
    rc = cli["main"](["steward", "merge", "3,4", "--title", "합침",
                      "--body-file", str(body), "--why", "같은 일"])
    assert rc == 0
    assert seen["path"] == "/api/steward/merge"
    assert seen["form"] == {"ids": ["3,4"], "title": ["합침"], "body": ["합친 본문\n"],
                            "why": ["같은 일"]}


# ── 받은 것 → 종료 코드 ─────────────────────────────────────────────────────

def test_a_refusal_exits_1_and_prints_the_reason(cli, stub, capsys):
    _seen, reply = stub
    reply.update(code=409, obj={"ok": False, "msg": "거절 — 크기 L"})
    assert cli["main"](["steward", "launch", "12", "--why", "근거"]) == 1
    out, err = capsys.readouterr()
    assert "거절 — 크기 L" in out and err == ""


def test_a_forbidden_token_is_one_line_too(cli, stub, capsys):
    """라우트 표의 403 은 `{"error": ...}` 다 — `msg` 가 없어도 사유를 찍는다."""
    _seen, reply = stub
    reply.update(code=403, obj={"error": "토큰 불일치"})
    assert cli["main"](["steward", "done"]) == 1
    assert capsys.readouterr().out.strip() == "토큰 불일치"


def test_the_message_is_one_line(cli, stub, capsys):
    """근거에 줄바꿈이 있어도 한 줄로 낸다(`bin/coord-launch` 와 같다)."""
    _seen, reply = stub
    reply["obj"] = {"ok": True, "msg": "승인 #12 —\n  launched · cafe0000"}
    assert cli["main"](["steward", "done"]) == 0
    assert capsys.readouterr().out == "승인 #12 — launched · cafe0000\n"


def test_sheet_prints_text_or_json(cli, stub, capsys):
    _seen, reply = stub
    reply["obj"] = {"ok": True, "text": "# 관리인 sheet — 모드 제안\n둘째 줄",
                    "sheet": {"mode": "suggest"}}
    assert cli["main"](["steward", "sheet"]) == 0
    assert capsys.readouterr().out == "# 관리인 sheet — 모드 제안\n둘째 줄\n"
    assert cli["main"](["steward", "sheet", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"mode": "suggest"}


@pytest.mark.parametrize("code, raw, said", [
    (500, None, "관제소 오류 500"),
    (200, "<html>옛 관제소</html>", "JSON"),
    (404, "<html>없는 경로</html>", "JSON"),
    (200, "[1, 2]", "JSON"),
], ids=["500-json", "200-not-json", "404-not-json", "200-not-an-object"])
def test_a_server_error_or_a_non_json_answer_is_3_not_a_refusal(cli, stub, capsys, code, raw, said):
    """5xx 는 거절이 아니다(정책이 안 답했다) — 1 이 아니라 3 이고 사유는 stderr 다. 2xx 인데 JSON 이 아니거나
    옛 관제소(이 라우트가 없다)의 HTML 404 도 못 물어본 것이다."""
    _seen, reply = stub
    reply.update(code=code, raw=raw, obj={"ok": False, "msg": "저장소 오류: x"})
    assert cli["main"](["steward", "launch", "12", "--why", "근거"]) == 3
    out, err = capsys.readouterr()
    assert out == "" and said in err
    if raw is None:
        assert "저장소 오류: x" in err


@pytest.mark.parametrize("code", [200, 500], ids=["ok-body-cut", "error-body-cut"])
def test_a_cut_answer_is_3_not_a_traceback(cli, stub, capsys, code):
    """선언한 길이보다 적게 오고 끊긴다(`IncompleteRead`) — 성공 본문도 오류 본문도 같다."""
    _seen, reply = stub
    reply.update(code=code, raw='{"ok": tr', length=200)
    assert cli["main"](["steward", "done"]) == 3
    out, err = capsys.readouterr()
    assert out == "" and "닿지 못했다" in err


@pytest.mark.parametrize("base", ["http://127.0.0.1:9", "not-a-url"],
                         ids=["connection-refused", "malformed-address"])
def test_an_unreachable_console_exits_3(cli, monkeypatch, capsys, base):
    monkeypatch.setenv("WATCHDOG_OPS", base)
    assert cli["main"](["steward", "done"]) == 3
    out, err = capsys.readouterr()
    assert out == "" and "닿지 못했다" in err


# ── 보내기 전에 끝나는 것 → 2 ───────────────────────────────────────────────

@pytest.mark.parametrize("argv", [
    ["launch", "12"],                                        # --why 없음
    ["launch", "12", "--why", "근거", "--deps", "maybe"],
    ["launch", "12", "--why", "근거", "--prio", "low"],
    ["close", "12", "--why", "근거"],                        # --kind 없음
    ["close", "12", "--kind", "gone", "--why", "근거"],
    ["merge", "3,4", "--title", "합침", "--why", "근거"],    # --body-file 없음
    ["dep", "12", "--why", "근거"],                          # --on 없음
    ["human", "12", "--hint", "you", "--why", "근거"],
    ["size", "12", "XL"],
    ["bogus"],
    [],
], ids=lambda a: " ".join(a) or "no-subcommand")
def test_usage_errors_exit_2_and_send_nothing(cli, stub, argv):
    seen, _reply = stub
    with pytest.raises(SystemExit) as e:
        cli["main"](["steward", *argv])
    assert e.value.code == 2 and seen == {}


def test_no_token_and_an_unreadable_body_file_exit_2_and_send_nothing(
        cli, stub, monkeypatch, tmp_path, capsys):
    seen, _reply = stub
    body = tmp_path / "없는 파일.md"
    merge = ["steward", "merge", "3,4", "--title", "합침", "--body-file", str(body), "--why", "근거"]
    assert cli["main"](merge) == 2
    assert "본문 파일" in capsys.readouterr().err
    body.write_bytes("한글".encode("utf-8")[:-1])               # UTF-8 이 잘린 파일
    assert cli["main"](merge) == 2
    assert "본문 파일" in capsys.readouterr().err
    monkeypatch.delenv("WATCHDOG_TOKEN")                         # ~/.watchdog/token 도 없다(홈이 임시 폴더다)
    assert cli["main"](["steward", "done"]) == 2
    assert "토큰" in capsys.readouterr().err
    assert seen == {}


# ── 왕복: CLI → 라우트 → act ────────────────────────────────────────────────

def test_every_subcommand_round_trips_through_the_real_route(cli, conn, monkeypatch, tmp_path, capsys):
    """위 시험들은 CLI 와 라우트를 따로 잰다 — 이 한 건이 둘 사이의 필드 이름·종료 코드를 잇는다.
    제안 모드라 효과는 기록뿐이다(발사·병합 레일을 안 탄다)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    tracker.setting_set(conn, "steward.focus", "미뤄도 됨: 매뉴얼")
    n = [new_issue(conn, f"i{k}") for k in range(9)]
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (n[8],))
    conn.commit()
    open_round(conn, time.strftime("%Y-%m-%dT%H:%M:%S"), "suggest")
    body = tmp_path / "body.md"
    body.write_text("합친 본문\n", encoding="utf-8")
    calls = [
        ["launch", n[0], "--why", "근거"],
        ["close", n[1], "--kind", "dup", "--ref", f"#{n[2]}", "--why", "같은 일"],
        ["merge", f"{n[3]},{n[4]}", "--title", "합침", "--body-file", str(body), "--why", "같은 일"],
        ["dep", n[5], "--on", n[6], "--why", "b 결과가 전제"],
        ["defer", n[7], "--why", "메모 줄"],
        ["size", n[8], "M"],
    ]
    with LiveConsole() as lc:
        monkeypatch.setenv("WATCHDOG_OPS", lc.base)
        assert cli["main"](["steward", "sheet"]) == 0
        assert "## 이번에 볼 이슈 9건" in capsys.readouterr().out
        for argv in calls:
            assert cli["main"](["steward", *map(str, argv)]) == 0, argv
            out, err = capsys.readouterr()
            assert out.strip() and err == "", argv
        # 거절은 1 이고 사유는 stdout 이다 — 방금 제안한 이슈는 더 이상 후보가 아니다.
        assert cli["main"](["steward", "size", str(n[0]), "L"]) == 1
        out, err = capsys.readouterr()
        assert out.startswith("거절 — ") and err == ""
        assert cli["main"](["steward", "done"]) == 0
        assert capsys.readouterr().out.strip()

    def logs(i):
        return [(e["text"], e["src_kind"]) for e in tracker.logs(conn, i)]
    refused, suggested = logs(n[0])
    assert refused[1] == "cli" and refused[0].startswith("[정리자 거절] 크기 — ")
    assert suggested == ("[정리자 제안] 승인 — 근거", "steward")
    assert ("[정리자 제안] 닫기(중복 #%d) — 같은 일" % n[2], "steward") in logs(n[1])
    for i in (n[3], n[4]):
        assert ("[정리자 제안] 병합 #%d,#%d — 같은 일" % (n[3], n[4]), "steward") in logs(i)
    assert ("[정리자 제안] 선행 #%d 뒤 — b 결과가 전제" % n[6], "steward") in logs(n[5])
    assert ("[정리자 미룸] 메모 줄", "steward") in logs(n[7])
    assert ("[정리자] 크기 M", "steward") in logs(n[8]) and tracker.get(conn, n[8])["size"] == "M"
