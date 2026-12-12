"""#914 Task 8 — 관리인 라우트: 토큰·행동 이름·출처(검사 뒤에만 steward)·본문 읽기."""
import json
import socket
import sqlite3
import time
import urllib.parse

import pytest

import console
import issues
import steward
import tracker
from helpers import LiveConsole, new_issue, open_round


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _round(conn, mode=None):
    """지금 열린 실행권 — 라우트는 `now` 를 못 받아 벽시계를 읽는다."""
    return open_round(conn, time.strftime("%Y-%m-%dT%H:%M:%S"), mode)


def _post(c, action, form=None, token="tok", src="cli:steward"):
    body = urllib.parse.urlencode(form or {}).encode("utf-8")
    headers = {"Content-Type": "application/x-www-form-urlencoded",
               "X-Watchdog-Src": src}
    if token:
        headers["X-Watchdog-Token"] = token
    status, _headers, text = c.request("POST", f"/api/steward/{action}", headers, body)
    return status, json.loads(text)


# ── 토큰·행동 이름 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("token", ["", "wrong"], ids=["no-header", "wrong-token"])
def test_the_route_needs_the_token(live, token):
    assert _post(live, "sheet", token=token) == (403, {"error": "토큰 불일치"})


def test_an_empty_server_token_fails_closed(live, monkeypatch):
    """서버 토큰이 비어 있으면(파일이 없다) 빈 헤더도 통과하지 못한다."""
    monkeypatch.setattr(console, "_read_token", lambda: "")
    status, _headers, text = live.request(
        "POST", "/api/steward/sheet", {"X-Watchdog-Token": "", "X-Watchdog-Src": "cli:steward"}, b"")
    assert (status, json.loads(text)) == (403, {"error": "토큰 불일치"})


@pytest.mark.parametrize("name", ["bogus", "Launch", "launch/", "", "launch,size"])
def test_an_unknown_action_is_404_and_never_reaches_act(live, conn, name):
    """`act` 까지 가면 날 이름이 거절 줄로 이슈 로그에 남는다 — 라우트가 먼저 거른다."""
    _round(conn)
    iid = new_issue(conn, "x")
    status, obj = _post(live, name, {"iid": iid, "why": "근거"})
    assert status == 404 and obj["ok"] is False and "모르는 동작" in obj["msg"]
    assert tracker.logs(conn, iid) == []


# ── sheet ──────────────────────────────────────────────────────────────────

def test_sheet_comes_back_with_text_and_the_sheet(live, conn):
    new_issue(conn, "a")
    status, obj = _post(live, "sheet")
    assert status == 200 and obj["ok"] is True
    assert "## 이번에 볼 이슈 1건" in obj["text"]
    assert obj["sheet"]["mode"] == "suggest" and len(obj["sheet"]["issues"]) == 1


def test_sheet_asks_for_the_live_sessions_and_only_sheet_does(live, conn, monkeypatch):
    """`agents=issues._launch_agents()` 배선 — 안 넘기면 지도의 「세션 살아 있음」 칸이 늘 비어 sheet 가
    진행 중인 일을 못 알린다. 조회는 sheet 한 행동만 한다(`claude agents` 는 ssh 라 15초까지 걸린다)."""
    d = new_issue(conn, "진행", state="doing")
    tracker.add_session(conn, d, "batch-x", bg_id="aaaa1111")
    asked = []

    def agents():
        asked.append(1)
        return {"aaaa1111": {"id": "aaaa1111", "state": "working", "pid": "1"}}
    monkeypatch.setattr(issues, "_launch_agents", agents)
    status, obj = _post(live, "sheet")
    assert status == 200 and asked == [1]
    line = next(x for x in obj["sheet"]["board"] if x.startswith(f"#{d} "))
    assert "세션 살아 있음" in line and "세션 살아 있음" in obj["text"]
    _round(conn)
    h = new_issue(conn, "사람 몫")
    assert _post(live, "human", {"iid": h, "hint": "me", "why": "고객 확인"})[0] == 200
    assert asked == [1]


# ── 출처: 검사 뒤에만 steward ───────────────────────────────────────────────

def test_refusals_stay_cli_and_passes_become_steward(live, conn):
    _round(conn)
    small = new_issue(conn, "작은 것")
    big = new_issue(conn, "큰 것", size="L")
    assert _post(live, "launch", {"iid": big, "why": "근거"})[0] == 409
    assert _post(live, "launch", {"iid": small, "why": "근거"})[0] == 200
    big_log, small_log = tracker.logs(conn, big)[0], tracker.logs(conn, small)[0]
    assert big_log["src_kind"] == "cli" and big_log["text"].startswith("[정리자 거절] 승인")
    assert small_log["src_kind"] == "steward"
    assert small_log["text"].startswith("[정리자 제안] 승인")


@pytest.mark.parametrize("raw, kind", [("steward", "web"), ("steward:launch", "web"),
                                       ("batch:x", "web"), ("cli:steward", "cli")])
def test_a_header_cannot_turn_a_refusal_line_into_a_steward_one(live, conn, raw, kind):
    iid = new_issue(conn, "x")                  # 잡이 없다 — 어떤 행동이든 거절이다
    status, obj = _post(live, "launch", {"iid": iid, "why": "근거"}, src=raw)
    assert status == 409 and obj["ok"] is False
    line = tracker.logs(conn, iid)[0]
    assert line["text"].startswith("[정리자 거절]") and line["src_kind"] == kind


# ── 새 세션 캐시 ────────────────────────────────────────────────────────────

def test_a_launch_drops_the_live_session_cache_and_the_other_actions_do_not(
        live, conn, monkeypatch):
    """발사가 세션을 띄웠을 수 있다 — 캐시가 새 세션을 가리면 화면이 한 번 더 낡는다(`_post_api_coord`)."""
    dropped = []
    monkeypatch.setattr(console, "invalidate_agents", lambda: dropped.append(1))
    _round(conn)
    a, b = new_issue(conn, "a"), new_issue(conn, "b")
    assert _post(live, "human", {"iid": a, "hint": "me", "why": "고객 확인"})[0] == 200
    assert _post(live, "sheet")[0] == 200
    assert dropped == []
    assert _post(live, "launch", {"iid": b, "why": "근거"})[0] == 200
    assert dropped == [1]


# ── 오류 ───────────────────────────────────────────────────────────────────

def test_a_partial_merge_failure_is_a_500_json_that_says_so(live, conn, monkeypatch):
    """`merge_register` 는 새 이슈를 만든 뒤 원본을 닫는다 — 그 사이에 죽으면 반만 반영된다.
    `issues.handle_merge_api` 처럼 「일부만 반영됐을 수 있다」고 말하는 JSON 500 이다."""
    _round(conn, "run")
    a, b = new_issue(conn, "a"), new_issue(conn, "b")

    def half_done(c, ids, title, body):
        tracker.create(c, title, body=body, size="S")        # 새 이슈는 이미 섰다 — 원본은 안 닫혔다
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "merge_register", half_done)
    status, obj = _post(live, "merge", {"ids": f"{a},{b}", "title": "합침",
                                        "body": "본문", "why": "같은 일"})
    assert status == 500 and obj["ok"] is False
    assert "OperationalError" in obj["msg"] and "database is locked" in obj["msg"]
    assert "일부만 반영됐을 수 있다" in obj["msg"] and "이슈 목록" in obj["msg"]
    assert tracker.get(conn, a)["state"] == "open" and tracker.get(conn, b)["state"] == "open"
    with open(console.OPS_LOG, encoding="utf-8") as f:
        assert "POST /api/steward/merge hdr_token=Y -> 500" in f.read()


def test_a_failing_sheet_is_a_500_json_without_the_partial_apply_warning(live, monkeypatch):
    """sheet 는 읽기라 「일부만 반영」이 거짓이다."""
    def boom(*a, **kw):
        raise RuntimeError("지도가 죽었다")
    monkeypatch.setattr(steward, "sheet", boom)
    status, obj = _post(live, "sheet")
    assert status == 500 and obj["ok"] is False
    assert "RuntimeError" in obj["msg"] and "지도가 죽었다" in obj["msg"]
    assert "일부만" not in obj["msg"]


# ── 본문 읽기: /api/issues/ 와 한 도우미 ────────────────────────────────────

def _cut_post(c, path, declared, sent):
    """선언한 Content-Length 보다 적게 보내고 끊는다(test_ledger 의 SHUT_WR 와 같은 방법) — (상태줄, 본문)."""
    host, port = c.base.replace("http://", "").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    s.sendall((f"POST {path} HTTP/1.1\r\nHost: x\r\nX-Watchdog-Token: tok\r\n"
               "Content-Type: application/x-www-form-urlencoded\r\n"
               f"Content-Length: {declared}\r\n\r\n").encode() + sent)
    s.shutdown(socket.SHUT_WR)
    chunks = []
    while True:
        b = s.recv(65536)
        if not b:
            break
        chunks.append(b)
    s.close()
    head, _sep, body = b"".join(chunks).decode("utf-8", "replace").partition("\r\n\r\n")
    return head.splitlines()[0], body


def test_a_cut_body_is_a_400_and_writes_nothing(live, conn):
    _round(conn)
    iid = new_issue(conn, "x")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))        # 크기 빈칸 — size 행동의 대상
    conn.commit()
    line, body = _cut_post(live, "/api/steward/size", 400, f"iid={iid}&size=M".encode())
    assert " 400 " in line and json.loads(body) == {"ok": False, "msg": "본문이 끊겼다"}
    assert tracker.get(conn, iid)["size"] in (None, "") and tracker.logs(conn, iid) == []


def test_the_issues_api_keeps_its_own_cut_body_answer_and_blank_values(live, conn):
    """같은 도우미로 옮긴 `/api/issues/<id>` — 400 의 JSON 모양과 빈 값(`tags=` 가 태그를 비운다)이 그대로다."""
    iid = new_issue(conn, "원래 제목", tags="a,b")
    line, body = _cut_post(live, f"/api/issues/{iid}", 400, b"title=%EC%9E%98")
    assert " 400 " in line and json.loads(body) == {"error": "본문이 끊겼다"}
    assert tracker.get(conn, iid)["title"] == "원래 제목"
    status, _h, text = live.request(
        "POST", f"/api/issues/{iid}",
        {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": "tok"},
        b"tags=")
    assert status == 200 and json.loads(text)["tags"] == ""
