"""권한 요청 폰 답 — 콘솔 경로 넷(이슈 #1992). 진짜 소켓(`LiveConsole`)으로 라우트 사슬을 지난다.

지키는 것: `/api/perm*` 셋은 헤더 토큰 없이 403 · `/perm/<키>` GET 과 `/perm/<키>/answer` POST 는 토큰 없이 되고 틀린 키는
404 · 답한 뒤 GET 화면에 명령 전문이 없다 · 화면·로그에 공유 토큰과 키가 새지 않는다 · 토큰 없이 열리는 POST 는
`/perm/<키>/answer` 하나뿐이다 · 팀 모드에서 네 경로는 404 다.
"""
import json
import urllib.parse

import pytest

import console
import notify
import permask
import tracker
from helpers import LiveConsole, capture_notes

TOKEN = "perm-console-token"
JSON = {"Content-Type": "application/json"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
CMD = "bash -c 'cat <<EOF\n$$(id)\nEOF'"
HOOK_INPUT = {"session_id": "0f0e0d0c-1111-4222-8333-944455556666", "session_name": "probe",
              "agent_type": "Explore", "cwd": "/tmp/w", "tool_name": "Bash",
              "tool_input": {"command": CMD, "description": "d"}, "watch": 1}


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(notify, "_now", lambda: "2026-11-22T10:00:00")
    sent = capture_notes(monkeypatch)
    with LiveConsole() as lc:
        yield lc, sent


def _tok(extra=None):
    return {"X-Watchdog-Token": TOKEN, **(extra or {})}


def _create(lc):
    s, _h, text = lc.request("POST", "/api/perm", _tok(JSON), json.dumps(HOOK_INPUT).encode())
    assert s == 200, text
    obj = json.loads(text)
    assert set(obj) == {"id", "key", "expires_at", "ttl_sec", "notified", "wait"} and obj["ttl_sec"] == permask.MAX_TTL_SEC
    assert obj["notified"] is True
    return obj


def _state(lc, rid, headers=None):
    s, _h, text = lc.request("GET", f"/api/perm/{rid}", _tok() if headers is None else headers)
    return s, json.loads(text)


def _answer(lc, key, decision, reason=""):
    body = urllib.parse.urlencode({"decision": decision, "reason": reason}).encode()
    return lc.request("POST", f"/perm/{key}/answer", dict(FORM), body)


def test_api_needs_the_header_token(live):
    lc, _sent = live
    for headers in ({}, {"X-Watchdog-Token": "wrong"}):
        s, _h, text = lc.request("POST", "/api/perm", {**JSON, **headers}, json.dumps(HOOK_INPUT).encode())
        assert (s, json.loads(text)) == (403, {"error": "토큰 불일치"})
    obj = _create(lc)
    assert _state(lc, obj["id"], {})[0] == 403
    assert _state(lc, obj["id"], {"X-Watchdog-Token": "wrong"})[0] == 403
    s, _h, _t = lc.request("POST", f"/api/perm/{obj['id']}/expire", {})
    assert s == 403
    assert _state(lc, obj["id"]) == (200, {"state": "pending", "reason": "", "answers": {}})
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM perm_ask").fetchone()[0] == 1
    finally:
        conn.close()


def test_api_rejects_non_json(live):
    lc, _sent = live
    s, _h, text = lc.request("POST", "/api/perm", _tok(JSON), b"not json")
    assert s == 400 and "error" in json.loads(text)
    s, _h, text = lc.request("POST", "/api/perm", _tok(JSON), b"[1,2]")
    assert s == 400
    assert _state(lc, 424242)[0] == 404


def test_page_and_answer_without_token(live):
    lc, sent = live
    obj = _create(lc)
    key = obj["key"]
    s, h, page = lc.request("GET", f"/perm/{key}")
    assert s == 200
    assert h["cache-control"] == "no-store" and h["referrer-policy"] == "same-origin"
    assert TOKEN not in page and "$$(id)" in page and f'action="/perm/{key}/answer"' in page
    s, _h, page = _answer(lc, key, "deny", "  위험  ")
    assert s == 200 and "거절했다" in page and TOKEN not in page
    assert _state(lc, obj["id"]) == (200, {"state": "deny", "reason": "위험", "answers": {}})
    s, _h, page = _answer(lc, key, "allow")                                    # 두 번째 답은 거절 화면
    assert s == 409 and "이미 답한 요청" in page
    assert _state(lc, obj["id"])[1]["state"] == "deny"
    s, _h, page = lc.request("GET", f"/perm/{key}")
    assert s == 200 and "거절함" in page and "$$(id)" not in page and "probe" in page
    # 알림 하나 — 주소에 키, 토큰 없음
    assert len(sent) == 1 and sent[0]["url"].endswith(f"/perm/{key}") and TOKEN not in json.dumps(sent)


def test_wrong_key_is_404_and_changes_nothing(live):
    lc, _sent = live
    obj = _create(lc)
    for path in ("/perm/" + "Z" * 32, "/perm/short", "/perm/a%20b", "/perm/"):
        s, _h, page = lc.request("GET", path)
        assert s == 404 and TOKEN not in page, path
    for path in ("/perm/" + "Z" * 32 + "/answer", f"/perm/{obj['key']}/answer/x",
                 f"/perm/{obj['key']}/answerx", f"/perm/{obj['key']}", "/perm/../op", "/perm/x/../../op"):
        s, _h, _p = lc.request("POST", path, dict(FORM), b"decision=allow&name=router-reboot&confirm=1")
        assert s == 404, path
    assert _state(lc, obj["id"])[1]["state"] == "pending"


def test_expire_route(live):
    lc, sent = live
    obj = _create(lc)
    s, _h, text = lc.request("POST", f"/api/perm/{obj['id']}/expire", _tok())
    assert (s, json.loads(text)) == (200, {"state": "expired", "reason": ""})
    assert _answer(lc, obj["key"], "allow")[0] == 409
    assert [n["title"] for n in sent][-1].startswith("답 필요 · 권한 요청 마감 지남")
    s, _h, _t = lc.request("POST", "/api/perm/999999/expire", _tok())
    assert s == 404


def test_terminal_route_needs_the_header_token(live):
    """`POST /api/perm/<id>/terminal`(이슈 #2112) — 훅이 터미널 답을 보고 부른다. 헤더 토큰이 자격이고, 닫아도 알림이 없다."""
    lc, sent = live
    obj = _create(lc)
    for headers in ({}, {"X-Watchdog-Token": "wrong"}):
        s, _h, _t = lc.request("POST", f"/api/perm/{obj['id']}/terminal", headers)
        assert s == 403
    assert _state(lc, obj["id"])[1]["state"] == "pending"
    s, _h, text = lc.request("POST", f"/api/perm/{obj['id']}/terminal", _tok())
    assert (s, json.loads(text)) == (200, {"state": "expired", "reason": "터미널에서 답함"})
    assert len(sent) == 1                                                       # 첫 알림뿐 — 닫기는 조용하다
    s, _h, _t = lc.request("POST", "/api/perm/999999/terminal", _tok())
    assert s == 404


@pytest.mark.parametrize("body,reason", [
    (b'{"why": "answered"}', permask.TERMINAL_REASON), (b'{"why": "denied"}', permask.DENIED_REASON),
    (b'{"why": "gone"}', permask.GONE_REASON),
    (b'{"why": "new-word"}', permask.TERMINAL_REASON), (b'{"why": ["denied"]}', permask.TERMINAL_REASON),
    (b"[1]", permask.TERMINAL_REASON), (b"not json", permask.TERMINAL_REASON)])
def test_terminal_route_reads_the_reason(live, body, reason):
    """본문은 JSON `{"why"}` 다(이슈 #20020). 모르는 값·못 읽는 본문은 터미널 답으로 읽는다."""
    lc, _sent = live
    obj = _create(lc)
    s, _h, text = lc.request("POST", f"/api/perm/{obj['id']}/terminal", _tok(JSON), body)
    assert (s, json.loads(text)) == (200, {"state": "expired", "reason": reason})
    s, _h, _t = lc.request("POST", f"/api/perm/{obj['id']}/terminal", _tok(JSON), b"x" * (permask.TERM_BODY_BYTES + 1))
    assert s == 413


def test_pending_polls_stay_out_of_the_ops_log(live):
    """3초마다 오는 「아직 답 없음」은 감사 로그에 안 적는다 — 요청 하나가 3일을 기다린다. 답이 실린 응답은 적는다."""
    lc, _sent = live
    obj = _create(lc)
    for _ in range(3):
        _state(lc, obj["id"])
    _answer(lc, obj["key"], "allow")
    _state(lc, obj["id"])
    with open(console.OPS_LOG, encoding="utf-8") as f:
        log = f.read()
    assert log.count("GET /api/perm/") == 1


def test_only_the_answer_route_is_open_without_a_token(live):
    """토큰 없이 받는 POST 는 `/perm/<키>/answer` 와 중계·표로 온 `/show/` 둘이다 — 표의 행은 모두 토큰을 재고(`auth` 칸),
    옛 사슬의 대표 쓰기 경로들도 토큰 없이 403 이다. 사내 `/show/` POST 는 404 다(이슈 #20059 판 2)."""
    lc, _sent = live
    assert all(r.auth != "none" for r in console.POST_ROUTES.routes())
    for path in ("/op", "/issues/new", "/settings/save", "/inbox/new", "/claude-run", "/api/notify", "/api/perm"):
        s, _h, _p = lc.request("POST", path, dict(FORM), b"name=x&title=t&decision=allow")
        assert s == 403, path
    s, _h, _p = lc.request("POST", "/show/" + "0123456789abcdef" * 2 + "/x", dict(FORM), b"a=1")
    assert s == 404


def test_key_never_reaches_the_ops_log(live):
    lc, _sent = live
    obj = _create(lc)
    lc.request("GET", f"/perm/{obj['key']}")
    _answer(lc, obj["key"], "allow")
    with open(console.OPS_LOG, encoding="utf-8") as f:
        log = f.read()
    assert obj["key"] not in log and "/perm/<key>/answer" in log
