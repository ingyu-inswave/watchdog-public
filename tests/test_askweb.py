"""`askweb` — 관제소 화면이 팀 서버의 요청 끝점을 부르는 얇은 층(이슈 #20494 판 2 Task 6).

서버는 `team_fixture.FakeApi`(`teamapi.call` 대역)다. 못 닿으면 `Unreachable`(코드 0), 4xx 는 그대로 돌려주고, 쓰기 본문은 같은
입력이면 같은 바이트다(서버의 같은 `op_id` 재생이 같은 sha 를 본다)."""
import json
import re

import pytest

import askweb
import team_fixture
import teamapi
import teamsync
import tracker


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:9")      # 루프백 — 사본 DB 막이(`is_copy`)에 안 걸린다
    c = tracker.connect()
    team_fixture.joined(c, login="bob")
    yield c
    c.close()


@pytest.fixture
def api(monkeypatch):
    return team_fixture.FakeApi(monkeypatch)


def test_from_session_is_cli_or_a_session_id():
    assert askweb.from_session(("cli", "team-ask", "")) is True
    assert askweb.from_session(("web", "POST /issues/5/ask-turn", "ab12cd34")) is True
    assert askweb.from_session(("web", "POST /issues/5/ask-turn", "")) is False
    assert askweb.from_session(()) is False


def test_local_hits_names_the_place_and_never_the_value(monkeypatch):
    monkeypatch.setattr(askweb, "_rules", lambda: [("secret:github-token", re.compile(r"ghp_[A-Za-z0-9]{6,}"))])
    got = askweb.local_hits([("답 1", "첫 줄\n토큰 ghp_abcdef123 이다"), ("글", "깨끗하다")])
    assert got == [{"where": "답 1", "line": 2, "rule": "secret:github-token"}]
    assert "ghp_abcdef123" not in json.dumps(got)


def test_unreadable_rules_stop_the_send_as_runtime_error(monkeypatch):
    import teampromote

    def boom():
        raise OSError("규칙 파일 없음")
    monkeypatch.setattr(teampromote, "_secret_rules", boom)
    with pytest.raises(RuntimeError) as e:
        askweb.local_hits([("글", "아무 글")])
    assert not isinstance(e.value, askweb.Unreachable)


def test_read_returns_the_ask_or_raises_unreachable(conn, api):
    api.on("GET", "/asks/7", 200, {"ask": {"issue_id": 7, "state": "waiting"}, "answer_draft": None})
    assert askweb.read(conn, 7)["ask"]["state"] == "waiting"
    assert api.calls[-1][5] == askweb.READ_TIMEOUT
    with pytest.raises(askweb.Unreachable) as e:
        askweb.read(conn, 8)                                    # 맞는 답이 없다 — 못 닿음
    assert e.value.code == 0
    api.on("GET", "/asks/9", 404, {"error": "not_found", "message": "없다"})
    with pytest.raises(askweb.Unreachable) as e:
        askweb.read(conn, 9)
    assert e.value.code == 404


def test_turn_sends_web_src_and_the_same_bytes_for_the_same_form(conn, api, monkeypatch):
    woke = []
    monkeypatch.setattr(teamsync, "wake", lambda: woke.append(1))
    api.on("POST", "/asks/7/turn", 200, {"ask": {"issue_id": 7, "state": "answered"}})
    given = {"answers": [{"seq": 1, "answer": "있다", "opt": None, "unsure": False, "basis": ""}], "rev": None}
    a = askweb.turn(conn, 7, "answer", given, op_id="pcA0001-rf-000000000001")
    b = askweb.turn(conn, 7, "answer", given, op_id="pcA0001-rf-000000000001")
    assert a == b == (200, {"ask": {"issue_id": 7, "state": "answered"}})
    body = json.loads(api.calls[0][2])
    assert body["src"] == {"kind": "web", "detail": "POST /issues/7/ask-turn"} and body["action"] == "answer"
    assert body["op_id"] == "pcA0001-rf-000000000001"
    assert api.calls[0][2] == api.calls[1][2] and woke == [1, 1]


def test_turn_hands_back_refusals_and_raises_when_unreachable(conn, api, monkeypatch):
    woke = []
    monkeypatch.setattr(teamsync, "wake", lambda: woke.append(1))
    api.on("POST", "/asks/7/turn", 409, {"error": "bad_state", "ask": {"state": "answered"}})
    code, resp = askweb.turn(conn, 7, "ask_back", {"text": "무엇을?"}, op_id="pcA0001-rf-000000000002")
    assert (code, resp["error"], woke) == (409, "bad_state", [])
    with pytest.raises(askweb.Unreachable):
        askweb.close(conn, 7, op_id="pcA0001-rf-000000000003")          # 맞는 답이 없다 — 못 닿음
    api.on("POST", "/asks/7/close", 200, {"ask": {"state": "closed"}})
    assert askweb.close(conn, 7, op_id="pcA0001-rf-000000000004")[0] == 200
    assert json.loads(api.calls[-1][2])["src"]["kind"] == "web"
