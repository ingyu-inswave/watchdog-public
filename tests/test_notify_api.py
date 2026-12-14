"""POST /api/notify — 세션 CLI(`bin/notify`)가 콘솔 프로세스에 알림을 부탁하는 길(이슈 #1153 Task 8)."""
import json
import urllib.parse

import pytest

import console
import tracker
from helpers import LiveConsole


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _post(c, form, token="tok"):
    body = urllib.parse.urlencode(form).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded",
               "X-Watchdog-Src": "cli:notify"}
    if token:
        headers["X-Watchdog-Token"] = token
    status, _h, text = c.request("POST", "/api/notify", headers, body)
    return status, json.loads(text)


def _rows():
    conn = tracker.connect()
    try:
        return conn.execute(
            "SELECT kind,title,body,url,prio FROM notification ORDER BY id").fetchall()
    finally:
        conn.close()


def test_api_notify_emits(live):
    status, obj = _post(live, {"title": "제목", "body": "본문", "url": "https://x", "prio": "4"})
    assert (status, obj) == (200, {"ok": True})
    assert [tuple(r) for r in _rows()] == [("other", "제목", "본문", "https://x", 4)]


def test_api_notify_prio_defaults_to_three(live):
    assert _post(live, {"title": "t"})[0] == 200
    assert [r[4] for r in _rows()] == [3]


def test_api_notify_requires_title(live):
    status, obj = _post(live, {"body": "본문만"})
    assert status == 400 and "error" in obj
    assert _post(live, {"title": "   "})[0] == 400
    assert _rows() == []


@pytest.mark.parametrize("prio", ["abc", "3.5", "", "-", "+", "１"])
def test_api_notify_rejects_non_integer_prio(live, prio):
    status, obj = _post(live, {"title": "t", "prio": prio})
    assert status == 400 and "error" in obj
    assert _rows() == []


@pytest.mark.parametrize("prio,stored", [("0", 1), ("-1", 1), ("6", 5), ("99", 5), ("+2", 2)])
def test_api_notify_clamps_out_of_range_prio(live, prio, stored):
    """1~5 밖 정수는 거절하지 않고 가까운 끝으로 붙인다 — 옛 `bin/notify` 는 정수를 그대로 넘겼고,
    400 이면 CLI 는 폴백하지 않으니 알림이 사라진다(최종 리뷰 Minor 5)."""
    assert _post(live, {"title": "t", "prio": prio}) == (200, {"ok": True})
    assert [r[4] for r in _rows()] == [stored]


def test_api_notify_needs_token(live):
    assert _post(live, {"title": "t"}, token="") == (403, {"error": "토큰 불일치"})
    assert _post(live, {"title": "t"}, token="wrong")[0] == 403
    assert _rows() == []


# ── 세션 리포트 갈래·이슈(이슈 #1236) ──────────────────────────────────────────

def _kind_issue():
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute("SELECT kind,issue_id FROM notification ORDER BY id")]
    finally:
        conn.close()


@pytest.mark.parametrize("kind,stored", [("done", "report_done"), ("ask", "report_ask"), ("", "other")])
def test_api_notify_kind(live, kind, stored):
    assert _post(live, {"title": "t", "kind": kind, "issue": "12"}) == (200, {"ok": True})
    assert _kind_issue() == [(stored, 12)]


@pytest.mark.parametrize("form", [{"kind": "other"}, {"kind": "report_done"}, {"kind": "장난"},
                                  {"issue": "0"}, {"issue": "-3"}, {"issue": "x"}, {"issue": "1.5"},
                                  {"issue": "１"}])
def test_api_notify_rejects_bad_kind_or_issue(live, form):
    status, obj = _post(live, dict(form, title="t"))
    assert status == 400 and "error" in obj
    assert _rows() == []


def test_api_notify_reads_issue_from_title_when_absent(live):
    assert _post(live, {"title": "#1226 단말 리포트", "kind": "done"})[0] == 200
    assert _post(live, {"title": "머리에 번호 없음 #9"})[0] == 200
    assert _post(live, {"title": "#5 명시가 이긴다", "issue": "6"})[0] == 200
    assert _kind_issue() == [("report_done", 1226), ("other", None), ("other", 6)]


# ── 세션 길 꼴 손질·경보 종류(이슈 #20415 판 3, 결정 20415.6) ─────────────────────

def _make_issue(title):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="S")
    finally:
        conn.close()


def test_api_notify_ask_is_shaped_from_issue(live, monkeypatch):
    """제목 머리 `#N` 과 이슈 제목에서 about 을, 나머지에서 요지를 짓는다 — 호출부가 about·gist 를 안 줘도."""
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    iid = _make_issue("검색 꼴 손질")
    form = {"title": f"#{iid} 시안이 나왔다 — 보고 골라 주세요", "issue": str(iid), "kind": "ask"}
    assert _post(live, form) == (200, {"ok": True})
    assert len(sent) == 1
    assert sent[0]["title"] == f"답 필요 · #{iid} 검색 꼴 손질"
    assert sent[0]["body"].splitlines()[0] == "시안이 나왔다 — 보고 골라 주세요"


def test_api_notify_alert_is_other_with_alert_lane(live, monkeypatch):
    import json as _json
    import notify
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    assert _post(live, {"title": "#7 세션이 멈췄다", "kind": "alert"}) == (200, {"ok": True})
    conn = tracker.connect()
    try:
        row = conn.execute("SELECT kind, refs FROM notification").fetchone()
    finally:
        conn.close()
    assert row["kind"] == "other"
    assert _json.loads(row["refs"])["lane"] == "alert"
    assert len(sent) == 1 and sent[0]["lane"] == "alert"
    assert sent[0]["mode"] == notify.LANE_DEFAULT["alert"] == "sound"      # 이상 갈래 공장값(소리)
    assert sent[0]["title"].startswith("이상 · ")


@pytest.mark.parametrize("kind", ["", "done", "ask"])
def test_api_notify_other_kinds_carry_no_lane_override(live, kind):
    import json as _json
    assert _post(live, {"title": "t", "kind": kind})[0] == 200
    conn = tracker.connect()
    try:
        refs = conn.execute("SELECT refs FROM notification").fetchone()["refs"]
    finally:
        conn.close()
    assert "lane" not in (_json.loads(refs) if refs else {})


def test_api_notify_bad_kind_message_names_alert(live):
    status, obj = _post(live, {"title": "t", "kind": "장난"})
    assert status == 400 and "alert" in obj["error"]
