"""bin/notify — 발송처와 무관하게 사람에게 알리는 CLI(이슈 #949 판 A Task 7)."""
import os
import sqlite3
import subprocess
import sys

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin", "notify")


def _run(tmp_path, *args, sinks=""):
    db = str(tmp_path / "t.db")
    # 라이브 콘솔(8097)에 닿으면 안 된다 — 닫힌 포트·빈 토큰으로 폴백 갈래를 잰다. 토큰이 비면
    # `~/.watchdog/token` 으로 넘어가므로 HOME 도 임시 폴더로 바꿔 진짜 토큰을 못 줍게 한다.
    env = dict(os.environ, WATCHDOG_TRACKER_DB=db, WATCHDOG_NOTIFY_SINKS=sinks,
               WATCHDOG_OPS="https://127.0.0.1:9", WATCHDOG_TOKEN="", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, BIN, *args], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    return r, db


def test_no_sinks_writes_one_unsent_ledger_row(tmp_path):
    r, db = _run(tmp_path, "제목", "--url", "https://x", "--body", "b")
    assert r.returncode == 0, r.stderr
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT kind,title,body,url,prio,sent FROM notification").fetchall()
    conn.close()
    assert rows == [("other", "제목", "b", "https://x", 3, 0)]


def test_prio_option_is_recorded(tmp_path):
    r, db = _run(tmp_path, "급함", "--prio", "5")
    assert r.returncode == 0, r.stderr
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT prio FROM notification").fetchone() == (5,)
    conn.close()


def test_exit_zero_even_when_usage_is_wrong(tmp_path):
    # 알림 실패가 세션을 막으면 안 된다 — 인자가 틀려도 rc 0.
    r, db = _run(tmp_path)
    assert r.returncode == 0
    r2, _ = _run(tmp_path, "x", "--prio", "abc")
    assert r2.returncode == 0
    assert not os.path.exists(db) or sqlite3.connect(db).execute(
        "SELECT COUNT(*) FROM notification").fetchone()[0] == 0


# ── --test(이슈 #1108 판 D Task 2) ──────────────────────────────────────────

def _cli():
    import importlib.machinery
    import importlib.util
    spec = importlib.util.spec_from_loader(
        "notify_cli", importlib.machinery.SourceFileLoader("notify_cli", BIN))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_test_mode_fails_with_reason_and_exit_one_when_no_sink(tmp_path):
    """발송처가 없으면 1 과 사유 한 줄 — 원장엔 실패 사유가 남는다."""
    r, db = _run(tmp_path, "--test")
    assert r.returncode == 1
    assert r.stderr.strip().splitlines() == ["[notify] 시험 알림을 못 보냈다: 켠 발송처가 없다"]
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT kind,title,sent,gate,send_error FROM notification").fetchall()
    conn.close()
    assert rows == [("other", "관제소 시험 알림", 0, "", "켠 발송처가 없다")]


def test_test_mode_exit_zero_and_marks_sent(monkeypatch):
    """보냈으면 0 이고 원장 행이 sent=1 이다. 발송은 가짜(conftest 스텁을 기록기로 바꾼다)."""
    import notify
    import tracker
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    assert _cli().main(["notify", "--test"]) == 0
    assert [n["title"] for n in sent] == ["관제소 시험 알림"]
    conn = tracker.connect()
    try:
        row = conn.execute("SELECT sent,gate,send_error FROM notification").fetchone()
    finally:
        conn.close()
    assert tuple(row) == (1, "", "")
    assert notify.TEST_TITLE == "관제소 시험 알림"


def test_test_mode_bypasses_gates(monkeypatch):
    """조용시간 한가운데·종류 음소거·최소 중요도 5·같은 시험을 방금 보냈어도 나간다."""
    import notify
    import tracker
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "other")
        tracker.setting_set(conn, "notify.min_prio", "5")
        for _ in range(2):
            assert notify.send_test(now="2026-10-15T03:00:00", conn=conn) == (True, "")
    finally:
        conn.close()
    assert len(sent) == 2


def test_test_mode_reports_sink_false_without_secret(monkeypatch, capsys, tmp_path):
    """발송처가 False 를 내면 1 — 사유는 발송처 이름뿐이고 웹훅 주소는 찍히지 않는다."""
    import notify
    import sinks
    from helpers import _REAL_DISPATCH
    hook = tmp_path / "hook"
    hook.write_text("https://discord.example/api/webhooks/1/SECRET\n", encoding="utf-8")
    monkeypatch.setattr(sinks, "WEBHOOK_PATH", str(hook))
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    monkeypatch.setattr(notify, "_SINKS", {"discord": lambda n: False})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "discord")
    assert _cli().main(["notify", "--test"]) == 1
    err = capsys.readouterr().err
    assert err == "[notify] 시험 알림을 못 보냈다: discord: 발송 실패\n"
    assert "SECRET" not in err and "discord.example" not in err


def test_plain_notify_without_title_still_exit_zero(tmp_path):
    """제목이 선택 인자가 됐어도 `notify` 만 치면 여전히 0 이고 원장엔 아무것도 없다."""
    r, db = _run(tmp_path)
    assert r.returncode == 0
    assert not os.path.exists(db) or sqlite3.connect(db).execute(
        "SELECT COUNT(*) FROM notification").fetchone()[0] == 0


# ── POST /api/notify 로 먼저 보낸다(이슈 #1153 Task 8) ─────────────────────────

class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok": true}'


def _http_env(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok-abc")
    monkeypatch.setenv("WATCHDOG_OPS", "https://console.example:8097/")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcdef0123456789")


def _rows(db):
    """subprocess 가 쓴 임시 DB 의 제목들."""
    if not os.path.exists(db):
        return []
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT title FROM notification").fetchall()
    finally:
        conn.close()


def _local_rows():
    """같은 프로세스(conftest 가 격리한 DB)에 남은 제목들."""
    import tracker
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute("SELECT title FROM notification")]
    finally:
        conn.close()


def test_bin_notify_posts_over_http(monkeypatch, tmp_path):
    import urllib.parse
    import urllib.request
    _http_env(monkeypatch, tmp_path)
    seen = {}

    def fake(req, timeout=None, **_kw):       # https 주소라 도우미가 TLS 문맥(context=)을 싣는다
        seen["req"], seen["timeout"] = req, timeout
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert _cli().main(["notify", "제목", "--body", "본문", "--url", "https://x", "--prio", "4"]) == 0
    req = seen["req"]
    assert req.full_url == "https://console.example:8097/api/notify"
    assert req.get_method() == "POST"
    h = {k.lower(): v for k, v in req.header_items()}
    assert h["x-watchdog-token"] == "tok-abc"
    assert h["x-watchdog-src"] == "cli:notify"
    assert seen["timeout"] == 10
    assert urllib.parse.parse_qs(req.data.decode("utf-8")) == {
        "title": ["제목"], "body": ["본문"], "url": ["https://x"], "prio": ["4"]}
    assert _local_rows() == []  # 같은 프로세스 원장엔 안 쓴다


def test_bin_notify_falls_back_when_unreachable(tmp_path):
    # `_run` 의 env — 닫힌 포트 + 빈 토큰 + 임시 HOME. 토큰이 없어도 같은 프로세스로 나간다.
    r, db = _run(tmp_path, "제목")
    assert r.returncode == 0, r.stderr
    assert _rows(db) == [("제목",)]


def test_bin_notify_falls_back_when_connection_refused(monkeypatch, tmp_path):
    """토큰은 있는데 콘솔이 꺼져 있다 — 닿지 못했으니 같은 프로세스."""
    import urllib.error
    import urllib.request
    from helpers import capture_notes
    capture_notes(monkeypatch)
    _http_env(monkeypatch, tmp_path)

    def boom(req, timeout=None, **_kw):
        raise urllib.error.URLError(ConnectionRefusedError(111, "refused"))

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert _cli().main(["notify", "제목"]) == 0
    assert _local_rows() == [("제목",)]


def test_bin_notify_http_error_no_fallback(monkeypatch, tmp_path, capsys):
    import io
    import urllib.error
    import urllib.request
    _http_env(monkeypatch, tmp_path)

    def err(req, timeout=None, **_kw):
        raise urllib.error.HTTPError(req.full_url, 500, "boom", {},
                                     io.BytesIO('{"error": "내부 오류"}'.encode("utf-8")))

    monkeypatch.setattr(urllib.request, "urlopen", err)
    assert _cli().main(["notify", "제목"]) == 0
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1 and "500" in lines[0]
    assert _local_rows() == []


def test_bin_notify_test_mode_stays_in_process(monkeypatch, tmp_path):
    """--test 는 HTTP 를 거치지 않는다(이슈 #1108 그대로)."""
    import urllib.request
    from helpers import capture_notes
    capture_notes(monkeypatch)
    _http_env(monkeypatch, tmp_path)

    def nope(req, timeout=None, **_kw):
        raise AssertionError("--test 가 HTTP 를 쳤다")

    monkeypatch.setattr(urllib.request, "urlopen", nope)
    assert _cli().main(["notify", "--test"]) == 0


# ── 보낸 뒤 응답을 못 받으면 폴백하지 않는다(최종 리뷰 Important 1) ────────────────
# 두 상태를 같이 잰다 — 콘솔이 받고 늦게 답하면(보낸 뒤) 폴백 없이 stderr 한 줄, 포트가 닫혀
# 있으면(보내기 전) 같은 프로세스로 폴백. 한쪽만 재면 고친 것이 반대쪽을 깨도 모른다.

def _late_console(delay):
    """요청을 끝까지 읽고 `delay` 초 뒤에야 200 을 내는 가짜 콘솔(평문 http). (주소, 스레드, 받은 것)."""
    import re
    import socket
    import threading
    import time
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = {}

    def run():
        c, _ = srv.accept()
        try:
            c.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                data += c.recv(65536)
            head, _, rest = data.partition(b"\r\n\r\n")
            n = int(re.search(rb"(?i)content-length:\s*(\d+)", head).group(1))
            while len(rest) < n:
                rest += c.recv(65536)
            got["head"], got["body"] = head, rest
            time.sleep(delay)
            try:
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\n{\"ok\": true}")
            except OSError:
                pass
        finally:
            c.close()
            srv.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return f"http://127.0.0.1:{srv.getsockname()[1]}", t, got


def _spy_cli(monkeypatch, timeout):
    m = _cli()
    monkeypatch.setattr(m, "_TIMEOUT", timeout)
    calls = []
    monkeypatch.setattr(m, "_emit_local", lambda a: calls.append(a.title))
    return m, calls


def test_bin_notify_late_reply_does_not_fall_back(monkeypatch, tmp_path, capsys):
    """콘솔이 요청을 다 받고 클라이언트 시간 초과 뒤에 답한다 — 콘솔이 이미 보냈을 수 있으니
    같은 프로세스로 다시 보내지 않는다(원장 두 줄·알림 두 번 방지)."""
    _http_env(monkeypatch, tmp_path)
    base, t, got = _late_console(delay=1.5)
    monkeypatch.setenv("WATCHDOG_OPS", base)
    m, calls = _spy_cli(monkeypatch, timeout=0.3)
    assert m.main(["notify", "늦은 답"]) == 0
    t.join(5)
    assert b"POST /api/notify" in got["head"]   # 콘솔은 요청을 받았다
    assert calls == []                          # 폴백하지 않았다
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("[notify] 관제소 응답 없음(전달 여부 모름): ")


def test_bin_notify_closed_port_falls_back(monkeypatch, tmp_path, capsys):
    """같은 시간 초과 설정에서 포트가 닫혀 있다 — 보내기 전이라 같은 프로세스로 폴백한다."""
    import socket
    _http_env(monkeypatch, tmp_path)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("WATCHDOG_OPS", f"http://127.0.0.1:{port}")
    m, calls = _spy_cli(monkeypatch, timeout=0.3)
    assert m.main(["notify", "닫힌 포트"]) == 0
    assert calls == ["닫힌 포트"]
    assert capsys.readouterr().err == ""


# ── --kind·--issue(이슈 #1236) ──────────────────────────────────────────────

def _kind_rows(db):
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT kind,issue_id FROM notification ORDER BY id").fetchall()
    finally:
        conn.close()


def test_local_fallback_kind_and_issue(tmp_path):
    r, db = _run(tmp_path, "#1226 리포트", "--kind", "done")
    assert r.returncode == 0, r.stderr
    r, _ = _run(tmp_path, "봐 달라", "--kind", "ask", "--issue", "7")
    assert r.returncode == 0, r.stderr
    r, _ = _run(tmp_path, "#3 기타", "--issue", "0")          # 0 이하는 없는 것 — 제목 머리로 읽는다
    assert r.returncode == 0, r.stderr
    assert _kind_rows(db) == [("report_done", 1226), ("report_ask", 7), ("other", 3)]


def test_bad_kind_still_notifies_as_other(tmp_path):
    """갈래를 틀렸다고 알림을 잃지 않는다 — 이슈 번호를 틀렸을 때와 같은 정책."""
    r, db = _run(tmp_path, "#5 x", "--kind", "other")
    assert r.returncode == 0
    assert "모르는 --kind" in r.stderr
    assert _kind_rows(db) == [("other", 5)]


def test_http_carries_kind_and_issue_only_when_given(monkeypatch, tmp_path):
    import urllib.parse
    import urllib.request
    _http_env(monkeypatch, tmp_path)
    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None, **_kw: seen.append(req) or _Resp())
    assert _cli().main(["notify", "#4 제목", "--kind", "ask", "--issue", "9"]) == 0
    assert _cli().main(["notify", "#4 제목"]) == 0
    first = urllib.parse.parse_qs(seen[0].data.decode("utf-8"))
    second = urllib.parse.parse_qs(seen[1].data.decode("utf-8"))
    assert first["kind"] == ["ask"] and first["issue"] == ["9"]
    assert "kind" not in second and "issue" not in second     # 콘솔이 제목 머리로 읽는다


def test_local_fallback_kind_alert_is_other_with_alert_lane(tmp_path):
    """`--kind alert` — 종류는 기타 그대로, 원장 `refs.lane` 만 `alert`(결정 20415.6). 모르는 값은 갈래 없이 보낸다."""
    r, db = _run(tmp_path, "#9 멈췄다", "--kind", "alert")
    assert r.returncode == 0, r.stderr
    r, _ = _run(tmp_path, "#9 모름", "--kind", "장난")
    assert r.returncode == 0
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT kind, refs FROM notification ORDER BY id").fetchall()
    finally:
        conn.close()
    import json
    lanes = [(k, (json.loads(r) if r and r.startswith("{") else {}).get("lane")) for k, r in rows]
    assert lanes == [("other", "alert"), ("other", None)]
