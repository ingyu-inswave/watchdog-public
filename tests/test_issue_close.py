"""세션이 스스로 이슈를 닫는 경로(이슈 #25 3항) — 서버 계약 + CLI 파서.

여기 그물은 "닫혔다고 말했는데 안 닫히는 경우가 없는가 / 정리 예약이 남의
세션을 겨냥하지 않는가"다. 라이브 HTTP 왕복은 배포 후 실증한다.
"""
import importlib.machinery
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import console
import issues
import tracker
from helpers import capture_notes, notices_to_phone

_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "bin", "issue-close")


def _load_cli():
    """확장자 없는 실행 파일이라 일반 import 로는 못 든다."""
    spec = importlib.util.spec_from_loader(
        "issue_close_cli",
        importlib.machinery.SourceFileLoader("issue_close_cli", _BIN))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _attach_report(conn, iid):
    """게이트 통과용 리포트 행. 파일까지 만드는 issue_report.save 는 안 쓴다 —
    게이트가 보는 것은 메타 행뿐이고, 테스트가 홈의 reports/ 를 건드리면 안 된다."""
    conn.execute(
        "INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
        (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    conn.commit()


def test_close_sets_done_and_logs_note(conn):
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "리팩터링 완료 · 테스트 729", end="완료")
    assert code == 200 and text.startswith(f"closed #{iid}")
    assert tracker.get(conn, iid)["state"] == "done"
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1 and logs[0]["text"].startswith("[완료] ")


def test_close_without_note_leaves_no_log(conn):
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    issues.handle_close_api(iid, "   ", end="완료")
    assert tracker.logs(conn, iid) == []


def test_close_note_newlines_do_not_forge_log_rows(conn):
    """결정 로그는 한 줄 계약이다 — 남의 텍스트의 개행이 행을 위조하면 안 된다
    (달력 초대 개행이 가짜 일정 행을 심던 사고와 같은 계열)."""
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    issues.handle_close_api(iid, "첫 줄\n둘째 줄", end="완료")
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1 and "\n" not in logs[0]["text"]


def test_close_reports_failure_when_state_did_not_change(conn, monkeypatch):
    """update 가 아무것도 안 바꿨는데 'closed' 로 답하면, 세션은 끝났다고
    보고하고 이슈는 열린 채 남는다 — 그 상태를 아무도 모른다."""
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    monkeypatch.setattr(tracker, "update", lambda *a, **kw: False)
    code, text = issues.handle_close_api(iid, "", end="완료")
    assert code == 500 and "바꾸지 못했다" in text


def test_close_note_is_logged_only_after_state_changed(conn, monkeypatch):
    """상태 전이가 실패했는데 `[완료]` 로그만 남으면 이력이 거짓말을 한다."""
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    monkeypatch.setattr(tracker, "update", lambda *a, **kw: False)
    issues.handle_close_api(iid, "끝냈다", end="완료")
    assert tracker.logs(conn, iid) == []


def test_close_missing_issue_is_404(conn):
    code, text = issues.handle_close_api(99999, "x")
    assert code == 404 and "없는 이슈" in text


def test_close_reports_session_ids_for_cleanup(conn):
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    tracker.add_session(conn, iid, "l1", "u", "0a1b2c3d")
    tracker.add_session(conn, iid, "l2", "u", "")          # 옛 tmux 행은 빠진다
    _code, text = issues.handle_close_api(iid, "", end="완료")
    assert text.splitlines()[1] == "bg: 0a1b2c3d"


def test_close_of_already_done_issue_is_idempotent(conn):
    """두 번 불러도 '못 바꿨다'로 실패하면 안 된다 — 세션이 재시도할 수 있다.
    리포트 게이트도 재시도를 막으면 안 된다 — 리포트 없이 done 이 된 이슈
    (사람이 화면에서 닫은 것 포함)의 재호출이 409 면 멱등 계약이 깨진다."""
    iid = tracker.create(conn, "할 일", state="done", size="M")
    code, _text = issues.handle_close_api(iid, "")
    assert code == 200


# ── 리포트 게이트(이슈 #37 누락 사후) ──────────────────────────────────────

def test_close_without_report_is_refused(conn):
    """#36·#37 이 리포트 없이 닫혀 결과가 사용자에게 안 닿았다 — 프롬프트
    지시는 복불복이라 통과를 기계로 정한다. 거절은 상태·로그를 안 바꾼다."""
    iid = tracker.create(conn, "할 일", size="M")
    code, text = issues.handle_close_api(iid, "다 했다")
    assert code == 409 and "issue-report" in text and "--no-report" in text
    assert tracker.get(conn, iid)["state"] != "done"
    assert tracker.logs(conn, iid) == []


def test_close_with_report_passes_gate(conn):
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    code, _text = issues.handle_close_api(iid, "", end="완료")
    assert code == 200 and tracker.get(conn, iid)["state"] == "done"


def test_close_no_report_reason_passes_and_is_logged(conn):
    """탈출구는 사유와 함께만 열리고, 사유는 `[리포트 생략]` 로 남는다 —
    로그가 없으면 게이트가 조용히 열린 것과 구분이 안 된다."""
    iid = tracker.create(conn, "할 일", size="M")
    code, _text = issues.handle_close_api(iid, "오타 수정", no_report="T1 오타 한 건", end="완료")
    assert code == 200 and tracker.get(conn, iid)["state"] == "done"
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert "[리포트 생략] T1 오타 한 건" in texts


def test_close_no_report_reason_not_logged_when_report_exists(conn):
    """리포트가 실제로 있는데 `[리포트 생략]` 이 남으면 이력이 거짓말을 한다."""
    iid = tracker.create(conn, "할 일", size="M")
    _attach_report(conn, iid)
    issues.handle_close_api(iid, "", no_report="습관성 사유", end="완료")
    assert all("[리포트 생략]" not in r["text"] for r in tracker.logs(conn, iid))


def test_close_no_report_reason_newlines_do_not_forge_log_rows(conn):
    iid = tracker.create(conn, "할 일", size="M")
    issues.handle_close_api(iid, "", no_report="첫 줄\n둘째 줄", end="완료")
    logs = tracker.logs(conn, iid)
    assert len(logs) == 1 and "\n" not in logs[0]["text"]


# ── 사슬 완주 알림(스펙 2026-08-17 D) ──────────────────────────────────────

def test_close_notifies_chain_done(conn, monkeypatch):
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, iid)
    sent = capture_notes(monkeypatch)
    code, _out = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200
    # 완주는 기록 갈래라 폰엔 안 가고 원장에 알림함만(`lane`)으로 한 건 남는다(이슈 #1231·#20415 판 2)
    assert sent == []
    rows = conn.execute("SELECT kind, title, gate FROM notification WHERE issue_id=?", (iid,)).fetchall()
    assert [(r["kind"], r["gate"]) for r in rows] == [("chain_done", "lane")]
    assert "완주" in rows[0]["title"]


def test_close_no_notify_when_chain_open(conn, monkeypatch):
    """사슬이 열려 있으면 완주 알림은 없다 — 대신 다음 판 안내(이슈 #115 D1)가
    한 건 나간다(안내와 완주는 배타)."""
    a = tracker.create(conn, "부모", size="M")
    tracker.create(conn, "후속", parent_id=a, size="M")          # 미완 후속 존재
    tracker.add_session(conn, a, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, a)
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내·완주는 기록 갈래다(#20415 판 2)
    issues.handle_close_api(a, "끝", end="완료")
    assert all("완주" not in p["title"] + p["body"] for p in sent)
    assert len(sent) == 1 and "다음 판" in sent[0]["title"] + sent[0]["body"]


def test_close_no_notify_when_not_opted(conn, monkeypatch):
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234")   # notify=0
    _attach_report(conn, iid)
    sent = capture_notes(monkeypatch)
    issues.handle_close_api(iid, "끝", end="완료")
    assert sent == []


# ── 일 층(이슈 #20134 판 B) — 일 끝남·일 아직 ────────────────────────────────

def _blocker_from(conn, a):
    """`a` 에서 이어 생긴, 띄운 이슈 — 막는 것이다(손으로 넣는 `from_id`)."""
    b = tracker.create(conn, "이어 생긴 것", size="M")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (a, b))
    conn.commit()
    tracker.add_session(conn, b, "i1x2", bg_id="bbbb2222")
    return b


def _first_by_hand(conn):
    """사람이 화면에서 만든 처음 이슈(`src_kind='web'` — 「일 끝남」 대상)."""
    a = tracker.create(conn, "처음", size="M")
    conn.execute("UPDATE issue SET src_kind='web' WHERE id=?", (a,))
    conn.commit()
    return a


def test_close_ending_work_sends_only_work_done(conn, monkeypatch):
    """마지막 막는 것을 닫기 처리기로 닫으면 원장에 「일 끝남」만 — 사슬 완주는 없다."""
    a = _first_by_hand(conn)
    b = _blocker_from(conn, a)
    tracker.update(conn, a, state="done")
    tracker.add_session(conn, b, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, b)
    sent = capture_notes(monkeypatch)
    code, _out = issues.handle_close_api(b, "끝", end="완료")
    assert code == 200
    rows = conn.execute("SELECT kind, title, issue_id FROM notification").fetchall()
    assert [(r["kind"], r["title"], r["issue_id"]) for r in rows] == [("work_done", f"#{a} 일 끝남", a)]
    assert [n["kind"] for n in sent] == ["work_done"]                  # 요구라 폰에 간다


def test_close_first_with_blocker_retitles_chain_done(conn, monkeypatch):
    """처음 이슈를 닫았는데 띄운 b 가 열려 있으면 사슬 완주 제목에 막는 것을 쓰고 본문은 따로 알린다는 말로 시작한다."""
    a = _first_by_hand(conn)
    b = _blocker_from(conn, a)
    tracker.add_session(conn, a, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, a)
    capture_notes(monkeypatch)
    code, _out = issues.handle_close_api(a, "끝", end="완료")
    assert code == 200
    rows = conn.execute("SELECT kind, title, body FROM notification").fetchall()
    assert [(r["kind"], r["title"]) for r in rows] == [("chain_done", f"#{a} 이슈 닫힘 · 일 아직 — 막는 것 #{b}")]
    assert rows[0]["body"].startswith("일이 끝나면 따로 알린다.")


def test_close_unrequested_work_keeps_chain_done_text(conn, monkeypatch):
    """사람이 청하지 않은 일(처음 이슈가 세션 CLI 로 생김)은 일 끝남이 안 오니 「따로 알린다」 약속도 없다 — 완주 그대로."""
    a = tracker.create(conn, "처음", size="M")
    conn.execute("UPDATE issue SET src_kind='cli', src_session='zzzz9999' WHERE id=?", (a,))
    conn.commit()
    _blocker_from(conn, a)
    tracker.add_session(conn, a, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, a)
    capture_notes(monkeypatch)
    code, _out = issues.handle_close_api(a, "끝", end="완료")
    assert code == 200
    rows = conn.execute("SELECT kind, title, body FROM notification").fetchall()
    assert [(r["kind"], r["title"]) for r in rows] == [("chain_done", f"🏁 사슬 완주: #{a} 처음")]
    assert rows[0]["body"] == "끝"


def test_close_survives_work_layer_failure(conn, monkeypatch):
    """일 계산이 터져도 닫힘과 사슬 완주는 지금 그대로다."""
    import workspan

    def boom(*a, **kw):
        raise RuntimeError("일 층 고장")
    monkeypatch.setattr(workspan, "work_of", boom)
    iid = tracker.create(conn, "작업", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234", notify=1)
    _attach_report(conn, iid)
    capture_notes(monkeypatch)
    code, _out = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200 and tracker.get(conn, iid)["state"] == "done"
    rows = conn.execute("SELECT kind, title FROM notification").fetchall()
    assert [r["kind"] for r in rows] == ["chain_done"] and "완주" in rows[0]["title"]


def test_close_route_requires_header_token(monkeypatch):
    """CLI 경로라 토큰이 헤더로 온다 — 폼 토큰 관례와 다르다."""
    assert console.is_close_call("/issues/7/close")
    assert not console.is_close_call("/issues/7/closed")
    assert not console.is_close_call("/issues/x/close")
    import auth
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    assert auth.header_ok({"X-Watchdog-Token": "T"})
    assert not auth.header_ok({})


# ── CLI ─────────────────────────────────────────────────────────────────────

def test_cli_parses_bg_line():
    cli = _load_cli()
    text = "closed #25 — http://x/issues/25\nbg: 0a1b2c3d ffffffff"
    assert cli.parse_bg_ids(text) == ["0a1b2c3d", "ffffffff"]
    assert cli.parse_bg_ids("closed #25 — http://x/issues/25") == []


def test_cli_asks_the_console_to_stop_only_itself(monkeypatch):
    """즉시 죽이면 마지막 보고가 사용자에게 닿기 전에 끊긴다 — 늦춘 멈춤은 콘솔이 `stop` 일로 쥔다(열린 결정 4,
    이슈 #1159). 이 명령이 하는 일은 닫기 요청에 **자기** id8 을 `stop` 으로 싣는 것뿐이다 — 한 이슈에 세션이
    여럿인 것은 상정된 경로라(회차 iNxM) 먼저 끝난 세션이 형제를 죽이면 안 된다(리뷰 C1)."""
    cli = _load_cli()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID",
                       "bbbbbbbb-0000-0000-0000-000000000000")
    assert cli.own_bg_id() == "bbbbbbbb"
    assert not hasattr(cli, "schedule_stop") and not hasattr(cli, "subprocess")   # setsid 예약은 걷었다
    ids = cli.parse_bg_ids("closed #7 — u\nbg: aaaaaaaa bbbbbbbb")
    assert ids == ["aaaaaaaa", "bbbbbbbb"]      # 서버는 전부 알려 주지만
    assert cli.parse_stop_work("closed #7\nstop-work: #42 bbbbbbbb\nbg: x") == (42, "bbbbbbbb")
    assert cli.parse_stop_work("stop-work: #42 BBBB; rm") is None


class _Resp:
    def __init__(self, text):
        self._t = text.encode()

    def read(self):
        return self._t

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _run_main(monkeypatch, cli, body, argv, env=None, keep_reply='{"ok": true, "cancelled": []}'):
    """CLI 를 **끝에서 끝까지** 돌린다 — 부품별 단언만으로는 배선이 안 잡힌다
    (`own_bg_id` 와 요청 URL 이 각각 옳은데 main 이 다른 값을 실어도
    초록이던 자리, 리뷰 C1 변이가 살아남아 실증). 돌려주는 것은 보낸 요청 URL 목록이다."""
    if env is None:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID",
                           "bbbbbbbb-0000-0000-0000-000000000000")
    monkeypatch.setenv("WATCHDOG_TOKEN", "T")
    seen = []

    def fake_urlopen(req, timeout=0):
        seen.append(req.full_url)
        return _Resp(keep_reply if "/keep-session" in req.full_url else body)
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(argv)
    return seen


def _q(url):
    return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)


def test_cli_main_stops_only_self_not_sibling(monkeypatch, capsys):
    """형제 세션(aaaaaaaa)이 아직 일하고 있어도 건드리지 않는다."""
    cli = _load_cli()
    seen = _run_main(monkeypatch, cli,
                     "closed #7 — u\nstop-work: #9 bbbbbbbb\nbg: aaaaaaaa bbbbbbbb",
                     ["issue-close", "7", "끝"])
    assert len(seen) == 1 and _q(seen[0])["stop"] == ["bbbbbbbb"]
    out = capsys.readouterr().out
    assert "aaaaaaaa" not in out and "정리 예약(일 #9)" in out


def test_cli_main_stops_nothing_when_self_unknown(monkeypatch, capsys):
    cli = _load_cli()
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    seen = _run_main(monkeypatch, cli, "closed #7 — u\nbg: aaaaaaaa",
                     ["issue-close", "7"], env=False)
    assert "stop" not in _q(seen[0])
    assert "식별하지 못했다" in capsys.readouterr().out


def test_cli_main_keep_session_stops_nothing(monkeypatch):
    cli = _load_cli()
    seen = _run_main(monkeypatch, cli, "closed #7 — u\nbg: bbbbbbbb",
                     ["issue-close", "7", "요약", "--keep-session"])
    assert "stop" not in _q(seen[0])
    assert seen[1].endswith("/api/issues/7/keep-session?bg=bbbbbbbb")


def test_cli_own_bg_id_empty_outside_a_session(monkeypatch):
    """세션 밖에서 부르면 무엇을 멈춰야 할지 모른다 — 그때는 아무것도 안 멈춘다."""
    cli = _load_cli()
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert cli.own_bg_id() == ""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "not-a-uuid")
    assert cli.own_bg_id() == ""


def test_cli_parse_bg_ids_drops_malformed_tokens():
    """이 값들은 곧 프로세스를 죽이는 명령의 인자가 된다 — 형식 밖은 버린다."""
    cli = _load_cli()
    assert cli.parse_bg_ids("bg: 0a1b2c3d ; rm -rf ~ ZZZZZZZZ ffffffff") == \
        ["0a1b2c3d", "ffffffff"]


def test_cli_no_report_flag_requires_reason():
    """빈 사유로 서버에 가면 게이트 없는 옛 동작과 구분이 안 된다 — CLI 가 막는다."""
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["7", "--no-report"])
    assert "사유" in str(e.value)
    with pytest.raises(SystemExit):
        cli.parse_args(["7", "--no-report", "   "])


def test_cli_parse_args_splits_flags_from_positionals():
    cli = _load_cli()
    keep, no_report, drop, end, rest = cli.parse_args(
        ["7", "요약", "--no-report", "T1 오타", "--keep-session",
         "--drop-decisions", "대상 폐기됨"])
    assert keep is True and no_report == "T1 오타" and rest == ["7", "요약"]
    assert drop == "대상 폐기됨"
    assert end == ""            # --end 를 안 주면 빈 값 — 서버 게이트가 문다


def test_cli_drop_decisions_requires_reason():
    """--no-report 와 같은 게이트 — 빈 사유는 CLI 가 막는다(이슈 #107 2항)."""
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["7", "--drop-decisions"])
    assert "사유" in str(e.value)


def test_cli_main_sends_no_report_param(monkeypatch):
    """main 이 사유를 실제 요청 URL 에 싣는지 — 부품(parse_args)만 재면 배선
    누락이 초록으로 남는다(_run_main 과 같은 논거)."""
    cli = _load_cli()
    monkeypatch.setenv("WATCHDOG_TOKEN", "T")
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"] = req.full_url
        return _Resp("closed #7 — u")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    cli.main(["issue-close", "7", "끝", "--no-report", "T1 오타"])
    q = urllib.parse.parse_qs(urllib.parse.urlparse(seen["url"]).query)
    assert q["note"] == ["끝"] and q["no_report"] == ["T1 오타"]


# ── 라이브 서버 왕복 — console 라우트가 no_report 를 핸들러까지 나르는지 ──────

import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402


@pytest.fixture
def live(tmp_path, monkeypatch):
    """do_POST 인라인 분기(쿼리 파싱)는 핸들러 단위 테스트가 못 닿는다 —
    projects 판 리뷰 I1 과 같은 처방(실기동 서버)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post_close(base, iid, params):
    url = f"{base}/issues/{iid}/close"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=b"", method="POST",
                                 headers={"X-Watchdog-Token": "tok"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_live_close_without_report_409_then_no_report_reason_closes(live):
    c = tracker.connect()
    iid = tracker.create(c, "라이브 게이트", size="M")
    c.close()
    code, text = _post_close(live, iid, {"note": "끝"})
    assert code == 409 and "issue-report" in text
    code, text = _post_close(live, iid,
                             {"note": "끝", "no_report": "T1 한 건",
                              "end": "완료"})
    assert code == 200 and text.startswith(f"closed #{iid}")
    c = tracker.connect()
    assert tracker.get(c, iid)["state"] == "done"
    texts = [r["text"] for r in tracker.logs(c, iid)]
    c.close()
    assert "[리포트 생략] T1 한 건" in texts


def test_cli_no_report_does_not_swallow_following_flag():
    """사유를 빠뜨리고 다음 플래그를 쓰면 그 플래그가 사유로 삼켜진다(독립
    리뷰 I1) — 게이트가 쓰레기 사유로 열리고 --keep-session 의도까지 사라져
    살려두려던 세션이 죽는다. `-` 시작 값은 사유 누락으로 거절한다."""
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["7", "요약", "--no-report", "--keep-session"])
    assert "사유" in str(e.value)


# ── 살려 둠과 늦춘 멈춤(이슈 #692 → 열린 결정 4, 이슈 #1159) ─────────────────────
#
# 늦춘 멈춤은 콘솔의 `stop` 일(`not_before`)이고, 살려 둠은 세션 행의 `keep` 칸이다. 「이미 걸린 예약도
# 끈다」(#692)는 콘솔이 대기 중인 `stop` 일을 거두는 것으로 지킨다 — `tests/test_team_dispatch.py` 의
# `test_keep_session_api_cancels_queued_stop_and_rejects_foreign`. 옛 표식 파일은 한 판 동안 자동 정리가 함께
# 읽으므로, 정지를 넣는 닫기는 남은 옛 표식을 걷는다.

def test_cli_main_clears_stale_keep_mark_before_scheduling(monkeypatch, capsys):
    """옛 `--keep-session` 표식은 래치다. 안 걷으면 자동 정리가 그 세션을 계속 비켜 가
    **정반대 회귀**가 된다."""
    cli = _load_cli()
    os.makedirs(cli.SWEEP_KEEP_DIR, exist_ok=True)
    with open(cli.keep_mark_path("bbbbbbbb"), "w", encoding="utf-8"):
        pass
    _run_main(monkeypatch, cli, "closed #7 — u\nstop-work: #3 bbbbbbbb\nbg: bbbbbbbb",
              ["issue-close", "7", "끝"])
    assert not os.path.exists(cli.keep_mark_path("bbbbbbbb"))
    assert "걷어냈다" in capsys.readouterr().out      # 조용히 뒤집지 않는다


def test_cli_main_keeps_mark_when_session_is_not_on_the_issue(monkeypatch, capsys):
    """대리·시험 닫기(#494 B6)는 예약을 안 건다 — 그러니 남의 살려 두기
    표식도 걷으면 안 된다. 걷으면 배치 sweep 이 15분 뒤 그 세션을 죽인다."""
    cli = _load_cli()
    os.makedirs(cli.SWEEP_KEEP_DIR, exist_ok=True)
    with open(cli.keep_mark_path("bbbbbbbb"), "w", encoding="utf-8"):
        pass
    _run_main(monkeypatch, cli, "closed #7 — u\nbg: aaaaaaaa", ["issue-close", "7", "끝"])
    assert os.path.exists(cli.keep_mark_path("bbbbbbbb"))
    assert "기록돼 있지 않다" in capsys.readouterr().out


def test_cli_main_keeps_mark_when_console_did_not_schedule(monkeypatch, capsys):
    """콘솔이 정지를 못 넣었으면(실행기를 모른다 등) 옛 표식도 걷지 않고 「예약했다」고도 말하지 않는다."""
    cli = _load_cli()
    os.makedirs(cli.SWEEP_KEEP_DIR, exist_ok=True)
    with open(cli.keep_mark_path("bbbbbbbb"), "w", encoding="utf-8"):
        pass
    _run_main(monkeypatch, cli, "closed #7 — u\nstop-failed: bbbbbbbb 모른다\nbg: bbbbbbbb",
              ["issue-close", "7", "끝"])
    out = capsys.readouterr().out
    assert os.path.exists(cli.keep_mark_path("bbbbbbbb"))
    assert "정리 예약을 콘솔이 받지 않았다" in out and "정리 예약(일" not in out


def test_cli_main_keep_session_turns_on_keep_and_says_so(monkeypatch, capsys):
    """출력이 사실과 같아야 한다 — 이 이슈의 더 나쁜 겹은 「그대로 둔다」고
    찍고 죽은 것이었다. 콘솔이 칸을 켠 뒤에만 그렇게 말한다. 옛 표식 파일은 더 쓰지 않는다."""
    cli = _load_cli()
    seen = _run_main(monkeypatch, cli, "closed #7 — u\nbg: bbbbbbbb",
                     ["issue-close", "7", "요약", "--keep-session"],
                     keep_reply='{"ok": true, "kept": "bbbbbbbb", "cancelled": [4, 5]}')
    assert len(seen) == 2
    assert not os.path.exists(cli.keep_mark_path("bbbbbbbb"))
    out = capsys.readouterr().out
    assert "세션은 그대로 둔다(--keep-session)" in out and "정지 예약도" in out and "2건" in out


def test_cli_main_keep_session_does_not_lie_when_keep_fails(monkeypatch, capsys):
    """칸을 못 켜면 세션은 안 지켜진다 — 그때 「그대로 둔다」고 찍으면
    안 된다(사람이 그 출력을 믿고 일을 잇다 끊긴다)."""
    cli = _load_cli()

    def _boom(req, timeout=0):
        if "/keep-session" in req.full_url:
            raise urllib.error.URLError("down")
        return _Resp("closed #7 — u\nbg: bbbbbbbb")

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "bbbbbbbb-0000-0000-0000-000000000000")
    monkeypatch.setenv("WATCHDOG_TOKEN", "T")
    monkeypatch.setattr(cli.urllib.request, "urlopen", _boom)
    cli.main(["issue-close", "7", "요약", "--keep-session"])
    out = capsys.readouterr().out
    assert "세션은 그대로 둔다(--keep-session)" not in out
    assert "못 켰다" in out


# ── 받은 이슈 기록 `--to`(이슈 #20414) ─────────────────────────────────────────

import donefacts  # noqa: E402


def _recv_logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[인계]")]


def test_close_to_records_existing_issue_as_followup(conn):
    iid, got = tracker.create(conn, "넘기는 이슈", size="S"), tracker.create(conn, "받는 이슈", size="M")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "배지 줄 빠짐은 받는 이슈 몫", end="인계", to=str(got))
    assert code == 200 and "warn: 받은 이슈를 모른다" not in text
    assert _recv_logs(conn, iid) == [f"[인계] 배지 줄 빠짐은 받는 이슈 몫 (받은 이슈 #{got})"]
    assert donefacts.followups(conn, [iid]) == {iid: [(got, donefacts.VIA_LOG)]}


def test_close_to_on_already_closed_handoff_fills_in_later(conn):
    iid, got = tracker.create(conn, "넘기는 이슈", size="S"), tracker.create(conn, "받는 이슈", size="M")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "넘김", end="인계")
    assert code == 200 and "warn: 받은 이슈를 모른다" in text and "--to <번호>" in text
    code, _ = issues.handle_close_api(iid, "", to=f"#{got}")
    assert code == 200 and donefacts.followups(conn, [iid]) == {iid: [(got, donefacts.VIA_LOG)]}


@pytest.mark.parametrize("end,to,why", [
    ("완료", "{got}", "--end 인계 와만"),
    ("인계", "{iid}", "자기 자신"),
    ("인계", "99999999", "없다"),
    ("인계", "abc", "번호다"),
])
def test_close_to_refuses_and_keeps_issue_open(conn, end, to, why):
    iid, got = tracker.create(conn, "넘기는 이슈", size="S"), tracker.create(conn, "받는 이슈", size="M")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "넘김", end=end, to=to.format(iid=iid, got=got))
    assert code == 409 and why in text
    assert tracker.get(conn, iid)["state"] != "done"


def test_close_handoff_with_child_or_named_log_does_not_warn(conn):
    iid = tracker.create(conn, "넘기는 이슈", size="S")
    got = tracker.create(conn, "받는 이슈", size="M")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, f"나머지는 #{got} 에 넘김", end="인계")
    assert code == 200 and "warn: 받은 이슈를 모른다" not in text


def test_close_complete_never_warns_about_recipient(conn):
    iid = tracker.create(conn, "할 일", size="S")
    _attach_report(conn, iid)
    assert "받은 이슈" not in issues.handle_close_api(iid, "다 했다", end="완료")[1]


def test_cli_pop_to_strips_flag_and_hash():
    cli = _load_cli()
    assert cli.pop_to(["7", "요약", "--to", "#20200", "--end", "인계"]) == ("20200", ["7", "요약", "--end", "인계"])
    assert cli.pop_to(["7", "--end", "인계"]) == ("", ["7", "--end", "인계"])
    for bad in (["7", "--to"], ["7", "--to", "x"], ["7", "--to=3"]):
        with pytest.raises(SystemExit):
            cli.pop_to(bad)


def test_live_close_route_carries_to(live, conn):
    iid, got = tracker.create(conn, "넘기는 이슈", size="S"), tracker.create(conn, "받는 이슈", size="M")
    _attach_report(conn, iid)
    code, _ = _post_close(live, iid, {"note": "넘김", "end": "인계", "to": str(got)})
    assert code == 200 and _recv_logs(conn, iid) == [f"[인계] 넘김 (받은 이슈 #{got})"]


# ── 사람 몫으로 넘긴 인계 `--to 사람`(이슈 #20416) ─────────────────────────────

def test_close_to_human_marks_receiver_and_does_not_warn(conn):
    iid = tracker.create(conn, "알림 발송", size="S")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "디스코드 게시는 사용자 몫", end="인계", to="사람")
    assert code == 200 and "warn: 받은 이슈를 모른다" not in text
    assert _recv_logs(conn, iid) == [f"[인계] 디스코드 게시는 사용자 몫 {donefacts.HUMAN_MARK}"]
    assert donefacts.receivers(conn, [iid]) == {iid: donefacts.RECV_HUMAN}


def test_close_to_human_fills_in_later_and_refuses_non_handoff(conn):
    iid = tracker.create(conn, "넘기는 이슈", size="S")
    _attach_report(conn, iid)
    code, text = issues.handle_close_api(iid, "넘김", end="인계")
    assert code == 200 and "--to 사람" in text                    # 경고가 사람 몫 길도 알려 준다
    assert issues.handle_close_api(iid, "", to="사람")[0] == 200
    assert donefacts.unknown_handoffs(conn, "2099-01-01") == []
    other = tracker.create(conn, "다 한 이슈", size="S")
    _attach_report(conn, other)
    code, text = issues.handle_close_api(other, "다 했다", end="완료", to="사람")
    assert code == 409 and "--end 인계 와만" in text


def test_cli_pop_to_accepts_human():
    cli = _load_cli()
    assert cli.pop_to(["7", "--to", "사람", "--end", "인계"]) == ("사람", ["7", "--end", "인계"])
    with pytest.raises(SystemExit):
        cli.pop_to(["7", "--to", "사용자"])
