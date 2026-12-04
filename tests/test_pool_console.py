"""무인 계정 풀 Task 8 — 콘솔이 맥박의 계정 줄을 받아 두고(`executor_account`), 팀 멤버에게 내주고(`GET /api/team/pool`),
켜고 끄기·문턱을 관리자 몫으로 받는다(이슈 #1163).

진짜 소켓의 콘솔을 팀 모드로 띄워 요청을 지나가며 잰다. 맥박은 실행기 토큰으로, 화면 끝점은 쿠키 세션으로 부른다.
"""
import json
import os
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import executor_api
import people
import sesstoken
import tracker
from helpers import LiveConsole

TOKEN = "pool-console-token"


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))

    def _no_proc(*a, **kw):
        raise OSError("pool console: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    tracker.connect().close()
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"pool console: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    with lc:
        yield lc


class Who:
    """로그인한 사람 — 쿠키와 그 세션의 CSRF."""

    def __init__(self, lc, login, role):
        c = tracker.connect()
        try:
            self.uid = people.add(c, login, role=role)
            cookie, self.csrf = auth.login_start(c, self.uid, ip="127.0.0.1", ua="t")
        finally:
            c.close()
        self.lc = lc
        self.cookie = {"Cookie": f"{auth.COOKIE}={cookie}"}

    def get(self, path):
        status, _h, text = self.lc.request("GET", path, self.cookie)
        return status, json.loads(text)

    def post(self, path, body):
        h = {**self.cookie, "Content-Type": "application/json", "X-Watchdog-Src": "web",
             "X-Watchdog-Token": self.csrf}
        status, _h, text = self.lc.request("POST", path, h, json.dumps(body).encode())
        return status, json.loads(text)


@pytest.fixture
def ada(team):
    return Who(team, "ada", "admin")


@pytest.fixture
def bo(team):
    return Who(team, "bo", "member")


def _executor(login="alice", name="shared", unattended=True):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role="member")
        eid, tok = people.executor_new(c, uid, name)
        if unattended:
            c.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
            c.commit()
    finally:
        c.close()
    return eid, tok


def _beat(lc, tok, body):
    status, _h, text = lc.request("POST", "/api/executor/beat",
                                  {"X-Watchdog-Token": tok, "Content-Type": "application/json"},
                                  json.dumps(body).encode())
    return status, json.loads(text)


def _line(name, five=10.0, seven=20.0, **kw):
    row = {"name": name, "five_hour": five, "seven_day": seven, "resets": None, "read_at": "2026-10-21T10:00:00+00:00",
           "running": 0, "last_pick_at": None, "state": "ok"}
    row.update(kw)
    return row


def _stored(eid):
    c = tracker.connect()
    try:
        return {r["name"]: json.loads(r["data"])
                for r in c.execute("SELECT name, data FROM executor_account WHERE executor_id=?", (eid,))}
    finally:
        c.close()


def _setting(key):
    c = tracker.connect()
    try:
        return tracker.setting_get(c, key, "")
    finally:
        c.close()


def test_beat_accounts_stored_and_replaced(team):
    eid, tok = _executor()
    status, _ = _beat(team, tok, {"accounts": [_line("edge01"), _line("edge03", five=55.0)]})
    assert status == 200
    stored = _stored(eid)
    assert set(stored) == {"edge01", "edge03"} and stored["edge03"]["five_hour"] == 55.0
    # 같은 이름은 덮고, 빠진 이름은 지운다
    _beat(team, tok, {"accounts": [_line("edge03", five=70.0)]})
    stored = _stored(eid)
    assert set(stored) == {"edge03"} and stored["edge03"]["five_hour"] == 70.0
    # 빈 목록은 「계정 없음」 — 그 실행기 몫을 지운다
    _beat(team, tok, {"accounts": []})
    assert _stored(eid) == {}


def test_beat_accounts_are_per_executor(team):
    e1, t1 = _executor("alice")
    e2, t2 = _executor("carol")
    _beat(team, t1, {"accounts": [_line("edge01")]})
    _beat(team, t2, {"accounts": [_line("edge01", five=33.0)]})
    _beat(team, t1, {"accounts": []})
    assert _stored(e1) == {} and _stored(e2)["edge01"]["five_hour"] == 33.0


def test_beat_without_accounts_keeps_rows(team):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    status, _ = _beat(team, tok, {"sessions": []})
    assert status == 200 and set(_stored(eid)) == {"edge01"}


def test_beat_accounts_bad_shape_is_400_and_keeps_rows(team):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    assert _beat(team, tok, {"accounts": "x"})[0] == 400
    assert _beat(team, tok, {"accounts": ["edge01"]})[0] == 400
    assert set(_stored(eid)) == {"edge01"}
    # 이름이 없는 줄은 그 줄만 건너뛴다(한 줄 때문에 맥박 전체가 막히지 않는다)
    assert _beat(team, tok, {"accounts": [{"five_hour": 1}, _line("edge03")]})[0] == 200
    assert set(_stored(eid)) == {"edge03"}


def test_beat_accounts_skips_unsafe_names(team):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01"), _line("../x"), _line("a/b"), _line("edge01\n")]})
    assert set(_stored(eid)) == {"edge01"}


def test_beat_accounts_rejects_secret_keys(team):
    """줄에 정해진 여덟 밖 키가 있으면 그 키를 버리고 저장한다 — 자격증명이 콘솔 DB 에 앉지 않게."""
    eid, tok = _executor()
    secret = "fake-secret-value-for-test"
    status, _ = _beat(team, tok, {"accounts": [_line("edge01", accessToken=secret, email="x@example.com",
                                                    credentials={"refreshToken": secret})]})
    assert status == 200
    stored = _stored(eid)["edge01"]
    assert set(stored) == {"name", "five_hour", "seven_day", "resets", "read_at", "running", "last_pick_at", "state"}
    c = tracker.connect()
    try:
        dump = " ".join(r["data"] for r in c.execute("SELECT data FROM executor_account"))
    finally:
        c.close()
    assert secret not in dump and "example.com" not in dump


def test_get_pool_lists_executors_for_member(team, bo):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01"), _line("edge03")]})
    _executor("carol", "plain", unattended=False)                      # 공용도 아니고 계정 줄도 없다 — 안 나온다
    status, obj = bo.get("/api/team/pool")
    assert status == 200
    assert obj["five_hour_max"] == 80.0 and obj["seven_day_max"] == 90.0
    assert [e["id"] for e in obj["executors"]] == [eid]
    ex = obj["executors"][0]
    assert ex["name"] == "shared" and ex["online"] is True
    assert [a["name"] for a in ex["accounts"]] == ["edge01", "edge03"]
    assert all(a["received"] for a in ex["accounts"]) and ex["accounts"][0]["state"] == "ok"


def test_get_pool_marks_off_state(team, ada):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    ada.post(f"/api/team/pool/{eid}/edge01", {"on": False})
    ex = ada.get("/api/team/pool")[1]["executors"][0]
    assert ex["accounts"][0]["off"] is True


def test_get_pool_needs_login(team):
    status, _h, _text = team.request("GET", "/api/team/pool", {})
    assert status in (401, 403)


def test_toggle_admin_only(team, ada, bo):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    path = f"/api/team/pool/{eid}/edge01"
    assert bo.post(path, {"on": False})[0] == 403
    assert _setting(f"pool.off.{eid}") == ""
    status, obj = ada.post(path, {"on": False})
    assert status == 200 and obj["off"] == ["edge01"]
    assert json.loads(_setting(f"pool.off.{eid}")) == ["edge01"]
    status, obj = ada.post(path, {"on": True})
    assert status == 200 and obj["off"] == []
    assert json.loads(_setting(f"pool.off.{eid}")) == []


def test_toggle_without_csrf_header_is_403(team, ada):
    """관리자 쿠키만 있고 헤더 토큰(CSRF)이 없는 POST — 교차 사이트 폼(`text/plain` 본문도 `_json` 이 받는다)이 이
    꼴이다. 403 이고 아무것도 안 쓴다."""
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    for extra in ({}, {"X-Watchdog-Token": "wrong"}):
        h = {**ada.cookie, "Content-Type": "text/plain", **extra}
        status, _h, _text = team.request("POST", f"/api/team/pool/{eid}/edge01", h, b'{"on": false}')
        assert status == 403, extra
        status, _h, _text = team.request("POST", "/api/team/pool/limits", h, b'{"five_hour_max": 50, "seven_day_max": 60}')
        assert status == 403, extra
    assert _setting(f"pool.off.{eid}") == ""
    assert _setting(executor_api.POOL_FIVE_KEY) == ""


def test_toggle_with_session_token_is_403(team, ada):
    """실행기가 띄운 세션의 토큰은 관리자가 낸 일의 것이어도 member 로 묶인다 — 풀 켜고 끄기에 닿지 않는다."""
    import work
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    c = tracker.connect()
    try:
        wid = work.enqueue(c, "launch", {"prompt": "p"}, executor_id=eid, requested_by=str(ada.uid))
        stok = sesstoken.issue(c, work_id=wid, issue_id=7, user_id=ada.uid, executor_id=eid)
    finally:
        c.close()
    h = {"X-Watchdog-Token": stok, "Content-Type": "application/json"}
    status, _h, _text = team.request("POST", f"/api/team/pool/{eid}/edge01", h, b'{"on": false}')
    assert status == 403
    status, _h, _text = team.request("POST", "/api/team/pool/limits", h, b'{"five_hour_max": 50, "seven_day_max": 60}')
    assert status == 403
    assert _setting(f"pool.off.{eid}") == ""
    assert _setting(executor_api.POOL_FIVE_KEY) == ""


def test_toggle_validates(team, ada):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01")]})
    assert ada.post(f"/api/team/pool/{eid}/edge01", {"on": "yes"})[0] == 400
    assert ada.post(f"/api/team/pool/{eid}/edge01", {})[0] == 400
    assert ada.post("/api/team/pool/nope/edge01", {"on": False})[0] == 404
    assert ada.post(f"/api/team/pool/{eid}/ghost", {"on": False})[0] == 404       # 이 실행기가 보고한 적 없는 계정
    assert ada.post(f"/api/team/pool/{eid}/bad%20name", {"on": False})[0] in (400, 404)
    assert _setting(f"pool.off.{eid}") == ""


def test_off_list_in_beat_reply(team, ada):
    eid, tok = _executor()
    _beat(team, tok, {"accounts": [_line("edge01"), _line("edge03")]})
    ada.post(f"/api/team/pool/{eid}/edge03", {"on": False})
    status, obj = _beat(team, tok, {})
    assert status == 200 and obj["pool"]["off"] == ["edge03"]
    # 계정이 목록에서 사라져도 끈 표시는 남아 있어 다시 켤 수 있다
    _beat(team, tok, {"accounts": []})
    assert ada.post(f"/api/team/pool/{eid}/edge03", {"on": True})[1]["off"] == []


def test_limits_bounds(team, ada, bo):
    path = "/api/team/pool/limits"
    assert bo.post(path, {"five_hour_max": 70, "seven_day_max": 85})[0] == 403
    assert _setting("pool.five_hour_max") == ""
    status, obj = ada.post(path, {"five_hour_max": 70, "seven_day_max": 85})
    assert status == 200 and obj == {"five_hour_max": 70.0, "seven_day_max": 85.0}
    eid, tok = _executor()
    pool = _beat(team, tok, {})[1]["pool"]
    assert pool["five_hour_max"] == 70.0 and pool["seven_day_max"] == 85.0
    for bad in ({"five_hour_max": 0, "seven_day_max": 85}, {"five_hour_max": 70, "seven_day_max": 101},
                {"five_hour_max": "70", "seven_day_max": 85}, {"five_hour_max": True, "seven_day_max": 85},
                {"five_hour_max": 70}, {"five_hour_max": 70, "seven_day_max": float("nan")}):
        assert ada.post(path, bad)[0] == 400, bad
    assert ada.get("/api/team/pool")[1]["five_hour_max"] == 70.0                       # 거절은 아무것도 안 바꾼다
    assert ada.post(path, {"five_hour_max": 1, "seven_day_max": 100})[0] == 200


def test_personal_mode_has_no_pool_endpoint(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.connect().close()
    with LiveConsole() as lc:
        status, _h, _t = lc.request("GET", "/api/team/pool", {})
        assert status == 404
        c = tracker.connect()
        try:
            assert c.execute("SELECT COUNT(*) FROM executor_account").fetchone()[0] == 0
        finally:
            c.close()


def test_perm_table_lists_pool_admin():
    assert people.PERMS["pool.admin"] == "admin"
    assert console.post_perm("/api/team/pool/limits") == "pool.admin"
    assert console.post_perm("/api/team/pool/e-1/edge01") == "pool.admin"
    assert executor_api.owns_pool_get("/api/team/pool") and not executor_api.owns_pool_get("/api/team/pools")


def test_resets_round_trip_through_beat_and_get(team, bo):
    """`pool.rows()` 가 싣는 모양 그대로(resets 는 두 키의 사전)가 맥박 → 표 → GET 으로 살아서 나온다."""
    eid, tok = _executor()
    resets = {"five_hour": "2026-10-21T15:00:00+00:00", "seven_day": "2026-10-25T09:00:00+00:00"}
    _beat(team, tok, {"accounts": [_line("edge01", resets=resets)]})
    assert _stored(eid)["edge01"]["resets"] == resets
    assert bo.get("/api/team/pool")[1]["executors"][0]["accounts"][0]["resets"] == resets


def test_resets_keeps_only_two_bounded_string_keys(team):
    eid, tok = _executor()
    long = "x" * 500
    bad = {"five_hour": long, "seven_day": 5, "token": "fake-secret-value-for-test", "extra": {"a": 1}}
    _beat(team, tok, {"accounts": [_line("edge01", resets=bad), _line("edge03", resets="2026"),
                                   _line("edge04", resets={})]})
    stored = _stored(eid)
    assert stored["edge01"]["resets"] == {"five_hour": "x" * executor_api.ACCOUNT_STR_MAX}
    assert stored["edge03"]["resets"] is None and stored["edge04"]["resets"] == {}
