"""받는 사람 점검의 입력 만들기와 결과 판정(이슈 #1556 10단계) — `bin/req-check`, 에이전트 `recipient-checker`.

`prepare` 는 요건 맥락(`GET /api/issues/<번호>/req-context`)과 세션이 준 결과물로 `<폴더>/input/` 을 만들고 에이전트에
넘길 글을 찍는다. 일한 세션의 판정과 증거는 입력에 없다(그런 인자가 없다). `validate` 는 `requirement.check_result`
를 그대로 돌린다."""
import http.server
import json
import runpy
import sys
import threading
from pathlib import Path

import pytest

import issue_file
import issues
import requirement
import tracker

WD = Path(__file__).resolve().parent.parent
BIN = WD / "bin" / "req-check"


@pytest.fixture
def token_console(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    from helpers import LiveConsole
    with LiveConsole() as lc:
        yield lc


def _run(monkeypatch, base, argv):
    """bin/req-check 를 이 프로세스에서 돌린다 → 종료코드(정상 끝은 0)."""
    monkeypatch.delenv("CLAUDE_JOB_DIR", raising=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setattr(sys, "argv", ["req-check", *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    try:
        runpy.run_path(str(BIN), run_name="__main__")
    except SystemExit as e:
        return e.code or 0
    return 0


def _material(tmp_path):
    """매뉴얼 폴더(하위 폴더 포함), 대본, 캡처 폴더, 변경 목록."""
    man = tmp_path / "man"
    (man / "img").mkdir(parents=True)
    (man / "guide.html").write_text("<h1>가이드</h1>", "utf-8")
    (man / "img" / "a.png").write_bytes(b"\x89PNG")
    cap = tmp_path / "demo.captions.tsv"
    cap.write_text("0:00\t0:05\t시작\n0:05\t0:10\t끝\n", "utf-8")
    fr = tmp_path / "frames"
    fr.mkdir()
    (fr / "0-00.png").write_bytes(b"\x89PNG")
    (fr / "0-05.png").write_bytes(b"\x89PNG")
    ch = tmp_path / "changes.txt"
    ch.write_text("호출 한 번으로 줄였다\n", "utf-8")
    return man, cap, fr, ch


def _req(conn, recipient="은행 IT 팀 개발자"):
    """요건 하나와 거기 달린 이슈 하나 → (요건, 달린 이슈)."""
    r = tracker.create(conn, "원격지 단말의 디바이스 사용", size="S", is_req=1, recipient=recipient)
    c = tracker.create(conn, "회차 1", size="S", req_id=r)
    return r, c


def test_prepare_writes_request_and_files_list(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    man, cap, fr, ch = _material(tmp_path)
    out = tmp_path / "out"
    rc = _run(monkeypatch, token_console.base,
              ["prepare", str(c), "--out", str(out), "--manual", str(man), "--captions", str(cap),
               "--frames", str(fr), "--changes", str(ch), "--demo-url", "https://demo.example/x"])
    assert rc == 0, capsys.readouterr().err
    inp = out / "input"
    req = json.loads((inp / "request.json").read_text("utf-8"))
    assert req["requirement"] == "원격지 단말의 디바이스 사용"
    assert req["recipient"] == "은행 IT 팀 개발자"
    assert req["demo_url"] == "https://demo.example/x"
    assert "brief" not in req                       # 브리프가 비면 키를 안 싣는다("있으면" 이 정의의 말이다)
    # 일한 세션의 판정·증거·커밋은 입력에 없다.
    assert set(req) <= {"requirement", "recipient", "brief", "demo_url"}
    assert (inp / "captions.tsv").read_text("utf-8") == cap.read_text("utf-8")
    assert (inp / "changes.txt").read_text("utf-8") == ch.read_text("utf-8")
    assert (inp / "manual" / "img" / "a.png").is_file() and (inp / "frames" / "0-05.png").is_file()
    listed = (inp / "files.txt").read_text("utf-8").split("\n")
    listed = [x for x in listed if x]
    actual = sorted(p.relative_to(inp).as_posix() for p in inp.rglob("*") if p.is_file())
    assert sorted(listed) == sorted(x for x in actual if x != "files.txt")
    assert "manual/img/a.png" in listed and "request.json" in listed
    assert not (inp / "answered.txt").exists()      # 앞서 답한 물음이 없으면 파일을 안 만든다


def test_prepare_carries_brief_when_present(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    tracker.project_create(conn, "kb", "KB")
    pid = tracker.project_get(conn, "kb")["id"]
    tracker.brief_set(conn, pid, "은행 차세대 사업", note="")
    tracker.set_issue_projects(conn, c, [pid])
    _man, cap, _fr, _ch = _material(tmp_path)
    assert _run(monkeypatch, token_console.base,
                ["prepare", str(c), "--out", str(tmp_path / "o"), "--captions", str(cap)]) == 0
    req = json.loads((tmp_path / "o" / "input" / "request.json").read_text("utf-8"))
    assert req["brief"] == "은행 차세대 사업"


def test_prepare_stops_without_recipient(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn, recipient="")
    _man, cap, _fr, _ch = _material(tmp_path)
    out = tmp_path / "out"
    rc = _run(monkeypatch, token_console.base, ["prepare", str(c), "--out", str(out), "--captions", str(cap)])
    err = capsys.readouterr().err
    assert rc == 1
    assert f"issue-req set {r} --recipient" in err
    assert not (out / "input").exists()


def test_prepare_stops_without_material(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    _man, _cap, _fr, ch = _material(tmp_path)
    out = tmp_path / "out"
    # 아무것도 안 준 것, 그리고 받는 사람이 읽을 것이 없는 것(변경 목록·데모 주소만)은 멈춘다.
    for extra in ([], ["--changes", str(ch)], ["--demo-url", "https://demo.example/x"]):
        rc = _run(monkeypatch, token_console.base, ["prepare", str(c), "--out", str(out), *extra])
        err = capsys.readouterr().err
        assert rc == 1, extra
        assert "--manual" in err and "--captions" in err and "--frames" in err
        assert not out.exists()


def test_prepare_refuses_missing_path_and_used_out(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    _man, cap, _fr, _ch = _material(tmp_path)
    assert _run(monkeypatch, token_console.base,
                ["prepare", str(c), "--out", str(tmp_path / "o"), "--captions", str(tmp_path / "없음.tsv")]) == 2
    assert "없음.tsv" in capsys.readouterr().err
    used = tmp_path / "used"
    used.mkdir()
    (used / requirement.CHECK_FILE).write_text("{}", "utf-8")   # 앞 회차 결과가 남은 폴더
    assert _run(monkeypatch, token_console.base,
                ["prepare", str(c), "--out", str(used), "--captions", str(cap)]) == 2
    assert "새 폴더" in capsys.readouterr().err


def test_prepare_stops_when_issue_not_in_requirement(conn, token_console, monkeypatch, capsys, tmp_path):
    plain = tracker.create(conn, "요건 밖", size="S")
    _man, cap, _fr, _ch = _material(tmp_path)
    rc = _run(monkeypatch, token_console.base,
              ["prepare", str(plain), "--out", str(tmp_path / "o"), "--captions", str(cap)])
    err = capsys.readouterr().err
    assert rc == 1 and "요건" in err and "Traceback" not in err
    assert not (tmp_path / "o").exists()


class _OldServer(http.server.BaseHTTPRequestHandler):
    """req-context 를 모르는 옛 관제소 — 모르는 주소에 HTML 404 를 낸다."""
    def do_GET(self):
        body = "<html><body>없는 주소</body></html>".encode()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, *a):
        pass


@pytest.fixture
def old_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _OldServer)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


# ── 꼬리를 물지 않게: 회차 상한과 기능 지적 처리 (이슈 #1819) ─────────────────────────

_GOOD = '{"questions": [{"text": "q", "kind": "기능", "evidence": "e"}]}'.encode()


def _prepare_err(monkeypatch, base, c, tmp_path, name):
    _man, cap, _fr, _ch = _material(tmp_path)
    out = tmp_path / name
    rc = _run(monkeypatch, base, ["prepare", str(c), "--out", str(out), "--captions", str(cap)])
    return rc, out


def test_first_check_of_plain_issue_raises_feature_decision(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    rc, _out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o1")
    err = capsys.readouterr().err
    assert rc == 0
    last = err.strip().splitlines()[-1]
    assert last.startswith(f"점검 1/{requirement.CHECK_ROUND_CAP}회차")
    assert "합격선 승인 결정의 갈림길" in last and "그대로 둠" in last


def test_last_round_keeps_feature_findings_on_card(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    issue_file.save(conn, c, requirement.CHECK_FILE, _GOOD, note=requirement.CHECK_NOTE_BEFORE)
    rc, _out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o2")
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert rc == 0 and last.startswith("점검 2/2회차") and "결정으로 올리지 않는다" in last and "마지막" in last


def test_issue_born_from_check_never_raises_feature_decision(conn, token_console, monkeypatch, capsys, tmp_path):
    r, _c = _req(conn)
    child = tracker.create(conn, "지적에서 연 이슈", size="S", req_id=r, tags=requirement.CHECK_ORIGIN_TAG)
    rc, _out = _prepare_err(monkeypatch, token_console.base, child, tmp_path, "o3")
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert rc == 0 and last.startswith("점검 1/2회차") and "결정으로 올리지 않는다" in last and "태어났다" in last


def test_prepare_stops_at_round_cap_and_names_skip_command(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    for _n in range(requirement.CHECK_ROUND_CAP):
        issue_file.save(conn, c, requirement.CHECK_FILE, _GOOD, note=requirement.CHECK_NOTE_BEFORE)
    rc, out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o4")
    err = capsys.readouterr().err
    assert rc == 1 and not out.exists()               # 입력을 만들지 않는다 — 에이전트를 띄울 거리가 없다
    assert f"issue-report {c} <파일> --commit" in err and "--no-visible-change" not in err
    assert "Traceback" not in err


def test_prepare_stops_when_server_lacks_round_fields(conn, token_console, monkeypatch, capsys, tmp_path):
    # 서버가 회차 칸을 모르는 옛 코드면 브레이크가 말없이 꺼진다 — 멈추고 서버를 올리라고 한다.
    r, c = _req(conn)
    real = requirement.context

    def old_shape(conn_, iid):
        ctx = real(conn_, iid)
        return ctx and {k: v for k, v in ctx.items() if k not in ("check_rounds", "check_round_cap", "from_check")}
    monkeypatch.setattr(requirement, "context", old_shape)
    rc, out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o5")
    err = capsys.readouterr().err
    assert rc == 1 and not out.exists() and "check_rounds" in err and "새 코드" in err and "Traceback" not in err


def test_prepare_on_old_server_says_upgrade(old_server, monkeypatch, capsys, tmp_path):
    _man, cap, _fr, _ch = _material(tmp_path)
    rc = _run(monkeypatch, old_server, ["prepare", "5", "--out", str(tmp_path / "o"), "--captions", str(cap)])
    err = capsys.readouterr().err
    assert rc == 1 and "새 코드" in err and "Traceback" not in err


def test_prepare_output_names_input_and_result_paths(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    _man, cap, _fr, _ch = _material(tmp_path)
    out = tmp_path / "out"
    assert _run(monkeypatch, token_console.base, ["prepare", str(c), "--out", str(out), "--captions", str(cap)]) == 0
    got = capsys.readouterr()
    inp, res = str((out / "input").resolve()), str((out / requirement.CHECK_FILE).resolve())
    assert inp in got.out and res in got.out
    # 판정·증거를 싣지 않는다 — 요건 한 줄과 받는 사람은 입력 파일에만 있다.
    assert "은행 IT 팀 개발자" not in got.out
    # 세션에게: 그대로 넘길 에이전트, 결과를 둘 자리(리포트 --assets 뿌리), 형식 판정.
    assert "watchdog:recipient-checker" in got.err
    assert f"req-check record {c}" in got.err and "--assets" not in got.err


def test_validate_exit_codes(monkeypatch, capsys, tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"questions": [{"text": "한 번에 안 되나요?", "kind": "기능", "evidence": "3:29"}]},
                               ensure_ascii=False), "utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text('{"questions": []}', "utf-8")
    assert _run(monkeypatch, "http://127.0.0.1:9", ["validate", str(good)]) == 0
    assert "기능 1" in capsys.readouterr().out
    assert _run(monkeypatch, "http://127.0.0.1:9", ["validate", str(bad)]) == 1
    assert capsys.readouterr().err.strip() == requirement.check_result(bad.read_bytes())
    assert _run(monkeypatch, "http://127.0.0.1:9", ["validate", str(tmp_path / "없음.json")]) == 1
    assert _run(monkeypatch, "http://127.0.0.1:9", ["validate"]) == 2
    assert _run(monkeypatch, "http://127.0.0.1:9", []) == 2


def test_validate_uses_check_result(monkeypatch, capsys, tmp_path):
    """형식 판정을 다시 짜지 않는다 — `requirement.check_result` 가 바뀌면 validate 도 같이 바뀐다."""
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"questions": [{"text": "q", "kind": "문서", "evidence": "e"}]}, ensure_ascii=False),
                 "utf-8")
    seen = []
    monkeypatch.setattr(requirement, "check_result", lambda data: seen.append(data) or "바꾼 판정이 거절했다")
    assert _run(monkeypatch, "http://127.0.0.1:9", ["validate", str(f)]) == 1
    assert seen == [f.read_bytes()] and capsys.readouterr().err.strip() == "바꾼 판정이 거절했다"


def test_agent_definition_has_no_bash():
    head = (WD / "claude-plugin" / "agents" / "recipient-checker.md").read_text("utf-8").split("---")[1]
    assert "Bash" not in head and "recipient-checker" in head
    assert 'tools: ["Read", "Glob", "Write"]' in head


def test_no_flag_for_session_verdicts():
    """`prepare` 에는 일한 세션의 판정·증거를 받는 인자가 없다 — 있으면 점검이 세션 눈으로 읽는다."""
    src = BIN.read_text("utf-8")
    for flag in ("--proof", "--verdict", "--evidence", "--report"):
        assert f'"{flag}"' not in src


# ── 합격선 전 점검: 계획 입력·앞서 답한 물음·네 갈래 처리 규칙·record (이슈 #1975) ─────────────

def _rule():
    return runpy.run_path(str(BIN), run_name="req_check")["feature_rule"]


def test_feature_rule_four_ways():
    fr = _rule()
    first = fr(1, 2, False, False)
    assert "합격선 할 일" in first and "그대로 둠" in first and "결정으로 올리지 않는다" not in first
    scoped = fr(1, 2, False, True)
    assert "결정으로 올리지 않는다" in scoped and "승인됐다" in scoped and "이 판에서 반영한다" in scoped
    last = fr(2, 2, False, False)
    assert "마지막" in last and "합격선 할 일로 넣는다" in last
    assert "태어났다" in fr(1, 2, True, True)              # 점검 출신이 합격선보다 먼저다


def test_prepare_takes_plan_and_writes_answered(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    tracker.add_log(conn, r, "[받는 사람 점검 — 그대로 둠] 경고 문구")
    plan = tmp_path / "plan.md"
    plan.write_text("## 합격선 초안\n매뉴얼 3절\n", "utf-8")
    out = tmp_path / "out"
    assert _run(monkeypatch, token_console.base, ["prepare", str(c), "--out", str(out), "--plan", str(plan)]) == 0
    inp = out / "input"
    assert (inp / "plan.md").read_text("utf-8") == "## 합격선 초안\n매뉴얼 3절\n"
    assert (inp / "answered.txt").read_text("utf-8").splitlines() == requirement.answered(conn, r)
    names = (inp / "files.txt").read_text("utf-8").split()
    assert "plan.md" in names and "answered.txt" in names


def test_prepare_on_scoped_issue_says_no_decision(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    tracker.update(conn, c, body=issues.apply_scope("", "A 를 한다\n- 밖: B"))
    rc, _out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o6")
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert rc == 0 and "승인됐다" in last and "결정으로 올리지 않는다" in last


def test_prepare_stops_when_server_lacks_answered(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    real = requirement.context
    monkeypatch.setattr(requirement, "context",
                        lambda conn_, iid: {k: v for k, v in real(conn_, iid).items() if k != "answered"})
    rc, out = _prepare_err(monkeypatch, token_console.base, c, tmp_path, "o7")
    err = capsys.readouterr().err
    assert rc == 1 and not out.exists() and "answered" in err and "새 코드" in err


def test_record_posts_result_and_prints_server_line(conn, token_console, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    f = tmp_path / "recipient-check.json"
    f.write_bytes(_GOOD)
    assert _run(monkeypatch, token_console.base, ["record", str(c), str(f)]) == 0
    assert requirement.CHECK_NOTE_BEFORE in capsys.readouterr().out
    assert len(requirement.check_records(conn, c)) == 1


def test_record_failures(conn, token_console, old_server, monkeypatch, capsys, tmp_path):
    r, c = _req(conn)
    good = tmp_path / "good.json"
    good.write_bytes(_GOOD)
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{broken")
    plain = tracker.create(conn, "요건 밖", size="S")
    cases = [(token_console.base, ["record", str(plain), str(good)], "요건에 달리지 않았다"),
             (token_console.base, ["record", str(c), str(tmp_path / "none.json")], "못 읽었다"),
             (token_console.base, ["record", str(c), str(bad)], requirement.CHECK_FILE),
             (old_server, ["record", str(c), str(good)], "새 코드")]
    for base, argv, want in cases:
        assert _run(monkeypatch, base, argv) == 1, argv
        err = capsys.readouterr().err
        assert want in err and "Traceback" not in err, (argv, err)
    assert _run(monkeypatch, token_console.base, ["record", str(c)]) == 2
    assert requirement.check_records(conn, c) == []


# ── base: 비교본 기준 커밋 ─────────────────────────────────────────────────────────

def test_base_prints_last_commit(conn, token_console, monkeypatch, capsys):
    r, c = _req(conn)
    tracker.add_report(conn, c, "1회차", 1, commit_sha="abc1234def")
    assert _run(monkeypatch, token_console.base, ["base", str(c)]) == 0
    assert capsys.readouterr().out == "abc1234def\n"
    assert _run(monkeypatch, token_console.base, ["base", f"#{c}"]) == 0
    assert capsys.readouterr().out == "abc1234def\n"


def test_base_prints_empty_line_on_first_round(conn, token_console, monkeypatch, capsys):
    r, c = _req(conn)
    assert _run(monkeypatch, token_console.base, ["base", str(c)]) == 0
    assert capsys.readouterr().out == "\n"


def test_base_failures(conn, token_console, old_server, monkeypatch, capsys):
    assert _run(monkeypatch, old_server, ["base", "5"]) == 1
    err = capsys.readouterr().err
    assert "새 코드" in err and "Traceback" not in err
    plain = tracker.create(conn, "요건 밖", size="S")
    assert _run(monkeypatch, token_console.base, ["base", str(plain)]) == 1
    err = capsys.readouterr()
    assert "요건에 달리지 않았다" in err.err and err.out == ""
    assert _run(monkeypatch, token_console.base, ["base"]) == 2
    assert _run(monkeypatch, token_console.base, ["base", "abc"]) == 2
