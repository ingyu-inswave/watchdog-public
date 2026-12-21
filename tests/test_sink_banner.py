"""알림 경고 띠와 발송 실패 사유(이슈 #1108 판 D Task 1, 결정 1103.11).

띠 조건은 둘이다 — 동작할 발송처가 0 · 최근 24시간에 게이트를 지났는데 못 보낸 행(`sent=0 AND
gate=''`)이 1건 이상. 게이트에 막힌 행도 sent=0 이라 그것까지 세면 사용자 화면에 늘 띠가 선다
(Task 0 실측). 홈 화면(google 플러그인)의 띠는 `plugins/google/tests/test_today_sink_banner.py` 가 잰다.

루트 conftest 가 `_dispatch` 와 `sink_health` 를 막아 두므로 이 파일은 둘을 진짜로 되돌리고
발송처 표만 가짜로 바꾼다. 지연 등록은 껐다(실 플러그인을 이 프로세스에 싣지 않는다)."""
import datetime
import sqlite3

import pytest

import issues
import notify
import sinks
import tracker
import ui
from helpers import _REAL_DISPATCH, _REAL_SINK_HEALTH, LiveConsole

TOK = "tok"


@pytest.fixture(autouse=True)
def _real_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "sink_health", _REAL_SINK_HEALTH)
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    monkeypatch.setattr(sinks, "WEBHOOK_PATH", str(tmp_path / "no-webhook"))


def _sinks(monkeypatch, table, enabled=None):
    monkeypatch.setattr(notify, "_SINKS", dict(table))
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", enabled if enabled is not None else ",".join(table))


def _rows(conn):
    return [dict(r) for r in conn.execute(
        "SELECT title, sent, gate, send_error FROM notification ORDER BY id")]


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _pages(conn):
    """화면 셋(홈·맨 `/issues`·이슈 상세)과 옛 목록을 **라우트로** 잰다. 렌더 함수를 직접 부르면
    맨 `/issues` 가 다른 쪽(`flow_view`)을 그려도 초록이다 — 실제로 그렇게 띠가 빠졌었다."""
    iid = tracker.create(conn, "띠 보는 이슈", size="S")
    out = []
    with LiveConsole() as c:
        for path in ("/", "/issues", "/issues?view=list", f"/issues/{iid}"):
            code, html = c.get(path)
            assert code == 200, path
            out.append(html)
    return out


# ── 띠 세 갈래 ───────────────────────────────────────────────────────────────

def test_banner_when_no_sink(monkeypatch, conn):
    """켠 것이 discord 하나인데 웹훅 파일이 없다 — 동작할 발송처 0."""
    _sinks(monkeypatch, {"discord": sinks.discord_send})
    h = notify.sink_health(conn)
    assert h == {"why": "no_sink", "count": 0, "first": "discord: 웹훅 파일이 없다"}
    for html in _pages(conn):
        assert html.count('class="sinkband"') == 1
        assert "알림을 보낼 곳이 없다" in html and 'href="/notifications">알림 설정 보기' in html


def test_banner_when_no_sink_counts_unregistered_names(monkeypatch, conn):
    _sinks(monkeypatch, {}, enabled="mail")
    assert notify.sink_health(conn)["first"] == "등록 안 된 발송처: mail"


def test_banner_when_recent_send_failed(monkeypatch, conn):
    _sinks(monkeypatch, {"a": lambda n: False})
    # prio 5 는 조용시간을 관통한다 — 밤에 돌려도 게이트에 안 막힌다.
    assert notify.emit("batch", "못 간 것", prio=5, conn=conn) is False
    h = notify.sink_health(conn)
    assert h == {"why": "send_failed", "count": 1, "first": "a: 발송 실패"}
    for html in _pages(conn):
        assert "알림 1건 발송 실패" in html and "a: 발송 실패" in html


def test_no_banner_once_a_later_send_succeeded(monkeypatch, conn):
    """회복한 일시 실패는 띠를 세우지 않는다(이슈 #2378) — 2026-12-04 20:19:28 한 건이 못 나가고 1초 뒤부터 나갔는데
    띠가 하루 내내 화면 머리에 섰다. 못 나간 행은 원장에 그대로 남는다."""
    state = {"ok": False}
    _sinks(monkeypatch, {"a": lambda n: state["ok"]})
    assert notify.emit("batch", "못 간 것", prio=5, conn=conn) is False
    assert notify.sink_health(conn)["count"] == 1
    state["ok"] = True
    assert notify.emit("batch", "그 뒤 간 것", prio=5, conn=conn) is True
    assert notify.sink_health(conn) is None
    assert [r["sent"] for r in _rows(conn)] == [0, 1]
    for html in _pages(conn):
        assert "sinkband" not in html


def test_banner_counts_only_failures_after_the_last_success(monkeypatch, conn):
    """성공 뒤에 다시 실패하면 그 뒤의 실패만 센다 — 지금 안 나가는 것이 띠의 뜻이다."""
    state = {"ok": False}
    _sinks(monkeypatch, {"a": lambda n: state["ok"]})
    notify.emit("batch", "옛 실패", prio=5, conn=conn)
    state["ok"] = True
    notify.emit("batch", "성공", prio=5, conn=conn)
    state["ok"] = False
    notify.emit("batch", "새 실패 1", prio=5, conn=conn)
    notify.emit("batch", "새 실패 2", prio=5, conn=conn)
    assert notify.sink_health(conn)["count"] == 2


def test_banner_is_one_line_chip_that_unfolds_the_reason(monkeypatch, conn):
    """띠는 한 줄 칩이다(이슈 #2378) — 사유와 고칠 자리 링크는 펼친 안에 있다."""
    html = ui.sink_banner({"why": "send_failed", "count": 1, "first": "등록 안 된 발송처: ntfy"})
    summary = html.split("<summary>", 1)[1].split("</summary>", 1)[0]
    assert "알림 1건 발송 실패" in summary
    assert "등록 안 된 발송처" not in summary and "알림 설정 보기" not in summary
    assert html.startswith('<details class="sinkband"') and "등록 안 된 발송처: ntfy" in html


def test_no_banner_when_healthy(monkeypatch, conn):
    _sinks(monkeypatch, {"a": lambda n: True})
    assert notify.emit("batch", "간 것", prio=5, conn=conn) is True
    assert notify.sink_health(conn) is None
    for html in _pages(conn):
        assert "sinkband" not in html


def test_no_banner_when_discord_has_webhook(monkeypatch, conn, tmp_path):
    hook = tmp_path / "hook"
    hook.write_text("https://discord.example/api/webhooks/1/secret\n", encoding="utf-8")
    monkeypatch.setattr(sinks, "WEBHOOK_PATH", str(hook))
    _sinks(monkeypatch, {"discord": sinks.discord_send})
    assert notify.sink_health(conn) is None


def test_gated_rows_do_not_trigger_banner(monkeypatch, conn):
    """게이트(접힘·음소거·dedup)에 막힌 행은 sent=0 이어도 띠를 세우지 않는다."""
    _sinks(monkeypatch, {"a": lambda n: False})
    tracker.setting_set(conn, "notify.mute_kinds", "remind")
    notify.emit("batch", "접힘", prio=5, suppress="superseded", conn=conn)
    notify.emit("remind", "음소거", prio=5, conn=conn)
    rows = _rows(conn)
    assert [(r["sent"], r["gate"], r["send_error"]) for r in rows] == [
        (0, "superseded", ""), (0, "mute", "")]
    assert notify.sink_health(conn) is None


def test_old_failure_outside_24h_does_not_count(monkeypatch, conn):
    _sinks(monkeypatch, {"a": lambda n: False})
    notify.emit("batch", "어제 전", prio=5, now="2026-10-01T12:00:00", conn=conn)
    assert notify.sink_health(conn, now="2026-10-02T12:00:01") is None
    assert notify.sink_health(conn, now="2026-10-02T11:59:59")["count"] == 1


def test_banner_first_is_most_recent_reason(monkeypatch, conn):
    _sinks(monkeypatch, {"a": lambda n: False})
    notify.emit("batch", "하나", prio=5, now="2026-10-02T10:00:00", conn=conn)
    _sinks(monkeypatch, {}, enabled="b")
    notify.emit("batch", "둘", prio=5, now="2026-10-02T11:00:00", conn=conn)
    _sinks(monkeypatch, {"a": lambda n: True})
    h = notify.sink_health(conn, now="2026-10-02T12:00:00")
    assert h == {"why": "send_failed", "count": 2, "first": "등록 안 된 발송처: b"}


def test_sink_health_never_raises(monkeypatch, capsys):
    _sinks(monkeypatch, {"a": lambda n: True})
    c = tracker.connect()
    c.close()
    assert notify.sink_health(c) is None
    assert "띠 생략" in capsys.readouterr().err


def test_page_survives_sink_health_failure(monkeypatch, conn):
    """sink_health 가 진짜로 터져도 화면은 뜬다 — 띠만 없다."""
    _sinks(monkeypatch, {"a": lambda n: True})
    monkeypatch.setattr(notify, "working_sinks", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    for html in _pages(conn):
        assert "sinkband" not in html


# ── 사유 저장(emit_detail) ────────────────────────────────────────────────────

def test_failed_emit_stores_first_reason(monkeypatch, conn):
    """발송처가 여럿이면 **첫** 사유다 — 등록 안 됨이 뒤 발송처의 False 보다 앞선다."""
    _sinks(monkeypatch, {"a": lambda n: False}, enabled="ghost,a")
    notify.emit("batch", "실패", prio=5, conn=conn)
    assert _rows(conn)[0]["send_error"] == "등록 안 된 발송처: ghost"


def test_failed_emit_stores_no_sink_reason(monkeypatch, conn):
    _sinks(monkeypatch, {}, enabled="")
    notify.emit("batch", "보낼 곳 없음", prio=5, conn=conn)
    assert _rows(conn)[0]["send_error"] == notify.NO_SINK


def test_failed_emit_stores_exception_text_without_url(monkeypatch, conn):
    secret = "https://discord.example/api/webhooks/1/TOKEN"

    def boom(n):
        raise RuntimeError(f"연결 거절 {secret}\n둘째 줄")
    _sinks(monkeypatch, {"a": boom})
    notify.emit("batch", "예외", prio=5, conn=conn)
    err = _rows(conn)[0]["send_error"]
    assert err == "a: RuntimeError: 연결 거절 <주소> 둘째 줄"
    assert "TOKEN" not in err and "\n" not in err


def test_exception_reason_is_trimmed(monkeypatch, conn):
    _sinks(monkeypatch, {"a": lambda n: (_ for _ in ()).throw(ValueError("x" * 999))})
    notify.emit("batch", "긴 예외", prio=5, conn=conn)
    assert len(_rows(conn)[0]["send_error"]) == 200


def test_successful_emit_leaves_reason_empty(monkeypatch, conn):
    """한 발송처라도 성공이면 sent=1 이고 사유는 비어 있다 — 실패한 다른 발송처는 띠 몫이 아니다."""
    _sinks(monkeypatch, {"a": lambda n: False, "b": lambda n: True})
    assert notify.emit("batch", "반쯤", prio=5, conn=conn) is True
    assert _rows(conn)[0]["sent"] == 1 and _rows(conn)[0]["send_error"] == ""


def test_fake_dispatch_without_reason_still_records_failure(monkeypatch, conn):
    """테스트가 끼우는 `lambda note: False` 는 사유를 안 싣는다 — 그래도 행엔 실패가 남는다."""
    monkeypatch.setattr(notify, "_dispatch", lambda note: False)
    assert notify.emit("batch", "가짜", prio=5, conn=conn) is False
    assert _rows(conn)[0]["send_error"] == notify.NO_REASON


def test_reason_key_is_not_seen_by_sinks(monkeypatch, conn):
    """사유는 모든 발송처를 돈 뒤에만 note 에 붙는다 — 뒤 발송처가 낯선 키를 받지 않는다."""
    seen = []
    _sinks(monkeypatch, {"a": lambda n: False, "b": lambda n: seen.append(set(n)) or False})
    notify.emit("batch", "키", prio=5, conn=conn)
    assert seen == [{"kind", "title", "body", "url", "prio", "tags", "seq", "cls", "slot",   # 갈래·표지(이슈 #20072)
                     "lane", "mode", "shaped"}]                                          # 관심사 갈래·받는 방식(#20415 판 2)·꼴 손질 표시(판 3)


# ── 화면 조각 ─────────────────────────────────────────────────────────────────

def test_sink_banner_is_empty_for_healthy():
    assert ui.sink_banner(None) == ""


def test_sink_banner_escapes_reason():
    html = ui.sink_banner({"why": "send_failed", "count": 3, "first": "<b>x</b>"})
    assert "<b>x</b>" not in html and "&lt;b&gt;x&lt;/b&gt;" in html and "3건" in html


# ── 마이그레이션 ─────────────────────────────────────────────────────────────

def test_migration_adds_send_error_to_old_db(tmp_path, monkeypatch):
    """`send_error` 가 없던 옛 DB 를 connect 가 채운다 — SCHEMA 만 고치면 라이브 DB 에서 터진다."""
    db = tmp_path / "old.db"
    raw = sqlite3.connect(db)
    raw.executescript(
        "CREATE TABLE notification (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,"
        " kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',"
        " url TEXT NOT NULL DEFAULT '', prio INTEGER NOT NULL DEFAULT 3, issue_id INTEGER,"
        " dedup TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL DEFAULT 0,"
        " gate TEXT NOT NULL DEFAULT '', read_at TEXT);"
        "INSERT INTO notification(at,kind,title) VALUES('2026-10-01T00:00:00','other','옛 행');")
    raw.commit()
    raw.close()
    monkeypatch.setattr(tracker, "DB_PATH", str(db))
    c = tracker.connect()
    try:
        assert c.execute("SELECT send_error FROM notification").fetchone()[0] == ""
    finally:
        c.close()


# ── 리뷰 반영: 웹훅 주소가 사유·stderr 에 새지 않는다 · 띠 질의 ─────────────────

def test_clip_masks_schemeless_webhook_and_quoted_urlish():
    for raw in ("unknown url type: 'discord.example/api/webhooks/1/SECRET'",
                "bad path webhooks/1/SECRET here",
                "InvalidURL: \"192.0.2.9:8080/hook/SECRET\" (found at least ' ')"):
        out = notify._clip(raw)
        assert "SECRET" not in out and "<주소>" in out, out
    # 주소 꼴이 아닌 글은 그대로다
    assert notify._clip("연결 거절 [Errno 111]") == "연결 거절 [Errno 111]"


def test_discord_send_malformed_url_returns_false_without_secret(capsys):
    """꼴이 틀린 주소 — Request 가 try 밖에서 ValueError 를 내던 자리. False 이고 stderr 에 주소가 없다."""
    import http.client
    bad = "discord.example/api/webhooks/1/SECRETTOKEN"
    assert sinks.discord_send({"title": "t", "prio": 3}, webhook=bad,
                              urlopen=lambda *a, **k: pytest.fail("보내면 안 된다")) is False
    err = capsys.readouterr().err
    assert err == "[sinks] discord 발송 실패: ValueError(글에 주소가 비쳐 가렸다)\n", err

    # 보내는 쪽(http.client)이 주소를 repr 로 싣는 예외 — 같은 길로 가린다
    def invalid(req, timeout):
        raise http.client.InvalidURL(f"URL can't contain control characters. {req.full_url!r}")
    assert sinks.discord_send({"title": "t", "prio": 3}, webhook="https://disc ord.example/x/SECRETTOKEN",
                              urlopen=invalid) is False
    err = capsys.readouterr().err
    assert "SECRETTOKEN" not in err and "InvalidURL" in err, err


def test_discord_send_http_error_says_status_only(capsys):
    import urllib.error
    url = "https://discord.example/api/webhooks/1/SECRETTOKEN"

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    assert sinks.discord_send({"title": "t", "prio": 3}, webhook=url, urlopen=refuse) is False
    err = capsys.readouterr().err
    assert err == "[sinks] discord 발송 실패: HTTP 404\n"


def test_dispatch_exception_stderr_masks_url(monkeypatch, conn, capsys):
    """발송처 예외의 stderr 줄도 원장 사유와 같이 주소를 가린다."""
    def boom(n):
        raise RuntimeError("거절 discord.example/api/webhooks/1/TOKEN")
    _sinks(monkeypatch, {"a": boom})
    notify.emit("batch", "예외", prio=5, conn=conn)
    err = capsys.readouterr().err
    assert "TOKEN" not in err and "a: RuntimeError: 거절 <주소>" in err, err


def _notification_plans(conn, fn):
    """fn 동안 notification 을 읽은 질의와 그 질의 계획."""
    seen = []
    conn.set_trace_callback(lambda sql: seen.append(sql) if "FROM notification" in sql else None)
    try:
        fn()
    finally:
        conn.set_trace_callback(None)
    return [(q, " / ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + q))) for q in seen]


def test_sink_health_reads_only_the_window_through_at_index(monkeypatch, conn):
    """정상(실패 0)이면 질의 하나, 실패가 있으면 마지막 성공과 사유를 더 — 모두 idx_noti_at 로 창만 읽는다."""
    _sinks(monkeypatch, {"a": lambda n: True})
    plans = _notification_plans(conn, lambda: notify.sink_health(conn))
    assert len(plans) == 1
    _sinks(monkeypatch, {"a": lambda n: False})
    notify.emit("batch", "못 간 것", prio=5, conn=conn)
    _sinks(monkeypatch, {"a": lambda n: True})
    plans = _notification_plans(conn, lambda: notify.sink_health(conn))
    # 세기 · 마지막 성공 찾기(회복한 실패 거르기, 이슈 #2378) · 사유
    assert len(plans) == 3
    for q, plan in plans:
        assert "idx_noti_at" in plan and "SCAN notification" not in plan, (q, plan)
