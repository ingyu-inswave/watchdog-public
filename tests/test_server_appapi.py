"""팀 서버의 폰 앱 끝점(`server/appapi.py`, 이슈 #20594) — 머리 문, 허가증 한 바퀴, 한도, Firebase 오류 갈래, 비밀이 안 새는지.

서버는 루프백 빈 포트에 띄우고 `fcm.Sender` 자리(`appapi.SENDER`)에는 가짜를 끼운다 — 진짜 Firebase 는 부르지 않는다.
DB 는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 다."""
import http.client
import json
import sqlite3
import threading
import time

import pytest

import fcm
import tracker

from server import app, appapi, conf, db, people_srv, relay, schema, webauth

APP = {"Sec-Fetch-Site": "none", "X-WD-App": "1"}
ADDR = "fcm_addr:APA91b-secret_value_0123456789"
C = "0123456789abcdef"
S = "U2FsdGVkX19zZWFsZWRfdGV4dA=="


class FakeSender:
    def __init__(self):
        self.calls, self.fail, self.is_ready = [], None, True

    def ready(self):
        return self.is_ready

    def send(self, addr, data, *, high, **kept):
        self.calls.append((addr, dict(data), high))
        self.kept = kept
        if self.fail:
            raise fcm.FcmError(self.fail)


def _wait_log(capsys, needle, *, tries=200):
    """서버 스레드의 한 줄 로그(표준 오류)가 찍힐 때까지 기다린다 → 그때까지 모인 글."""
    got = ""
    for _ in range(tries):
        cap = capsys.readouterr()
        got += cap.out + cap.err
        if needle in got:
            return got
        time.sleep(0.01)
    return got


class Running:
    def __init__(self):
        self.conn = db.connect()
        db.init(self.conn)
        self.alice = people_srv.add(self.conn, "alice")["id"]
        self.bob = people_srv.add(self.conn, "bob")["id"]
        self.srv = app.make_server("127.0.0.1", 0, base="")
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cookie(self, uid):
        with db.tx(self.conn):
            cookie, _csrf = webauth.login_start(self.conn, uid, ip="127.0.0.1", ua="t")
        return f"{webauth.COOKIE}={cookie}"

    def req(self, method, path, obj=None, *, headers=None, raw=None):
        h = dict(headers or {})
        body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else None)
        if body is not None:
            h["Content-Type"] = "application/json"
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(data) if data.startswith("{") else data)
        finally:
            c.close()

    def permit(self, uid=None, addr=ADDR, label="폰"):
        code, out = self.req("POST", "/api/app/permit", {"addr": addr, "label": label},
                             headers={**APP, "Cookie": self.cookie(uid or self.alice)})
        assert code == 201, out
        return out["permit"]

    def send(self, *permit, **kw):
        body = {"permit": permit[0] if permit else None, "c": C, "s": S, "high": True}
        body.update(kw)
        return self.req("POST", "/api/app/send", body)

    def rows(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM app_permit ORDER BY id")]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


@pytest.fixture
def run(monkeypatch):
    fake = FakeSender()
    monkeypatch.setattr(appapi, "SENDER", fake)
    monkeypatch.setattr(appapi, "_minute", {})
    r = Running()
    r.fake = fake
    yield r
    r.close()


# ── me ────────────────────────────────────────────────────────────────

def test_me_needs_login_and_app_headers(run):
    assert run.req("GET", "/api/app/me", headers=APP) == (401, {"error": "login", "message": "로그인이 필요하다"})
    ck = {"Cookie": run.cookie(run.alice)}
    for h in ({}, {"X-WD-App": "1"}, {"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Site": "same-origin", "X-WD-App": "1"},
              {"Sec-Fetch-Site": "none", "X-WD-App": "0"}):
        code, out = run.req("GET", "/api/app/me", headers={**ck, **h})
        assert (code, out["error"]) == (403, "app_only"), h
    code, out = run.req("GET", "/api/app/me", headers=h)     # 쿠키도 머리도 없다 — 로그인 여부와 무관하게 403
    assert (code, out["error"]) == (403, "app_only")


def test_me_duplicate_headers_are_refused(run):
    c = http.client.HTTPConnection("127.0.0.1", run.port, timeout=30)
    try:
        c.putrequest("GET", "/api/app/me")
        for k, v in (("Sec-Fetch-Site", "none"), ("Sec-Fetch-Site", "none"), ("X-WD-App", "1"),
                     ("Cookie", run.cookie(run.alice))):
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        assert (r.status, json.loads(r.read())["error"]) == (403, "app_only")
    finally:
        c.close()


def test_me_answers(run):
    code, out = run.req("GET", "/api/app/me", headers={**APP, "Cookie": run.cookie(run.alice)})
    assert code == 200
    assert out["login"] == "alice" and out["base"] == conf.public_url() + "/c/alice"
    assert out == {"login": "alice", "base": out["base"], "online": False, "known": False, "push": True}
    run.fake.is_ready = False
    assert run.req("GET", "/api/app/me", headers={**APP, "Cookie": run.cookie(run.alice)})[1]["push"] is False


def test_me_known_follows_grant(run):
    _tid, _tok = __import__("server.conntoken", fromlist=["x"]).issue(run.conn, run.alice, "타워")
    relay.grant(run.conn, run.alice, _tid)
    out = run.req("GET", "/api/app/me", headers={**APP, "Cookie": run.cookie(run.alice)})[1]
    assert out["known"] is True and out["online"] is False


def test_me_base_is_lowercase(run):
    with db.tx(run.conn):
        run.conn.execute("UPDATE user SET github_login='Alice' WHERE id=?", (run.alice,))
    out = run.req("GET", "/api/app/me", headers={**APP, "Cookie": run.cookie(run.alice)})[1]
    assert out["login"] == "Alice" and out["base"].endswith("/c/alice")


def test_permit_issue_needs_app_headers_and_login(run):
    body = {"addr": ADDR, "label": "폰"}
    assert run.req("POST", "/api/app/permit", body, headers={"Cookie": run.cookie(run.alice)})[0] == 403
    assert run.req("POST", "/api/app/permit", body, headers=APP)[0] == 401
    assert run.rows() == []


# ── 허가증 한 바퀴 ────────────────────────────────────────────────────

def test_permit_roundtrip(run):
    permit = run.permit()
    assert permit.startswith("wdn_")
    assert run.send(permit) == (200, {})
    assert run.fake.calls == [(ADDR, {"c": C, "s": S}, True)]
    assert run.send(permit, high=False)[0] == 200 and run.fake.calls[-1][2] is False
    row = run.rows()[0]
    assert row["hash"] != permit and permit not in json.dumps(row) and row["label"] == "폰" and row["n"] == 2
    assert not any(permit in str(v) for r in run.rows() for v in r.values())
    _assert_no_text_in_any_table(run.conn, permit)


def _assert_no_text_in_any_table(conn, text):
    """DB 의 모든 표의 모든 칸에서 그 글(과 접두를 뗀 몸통)이 안 나온다."""
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
        for r in conn.execute(f'SELECT * FROM "{name}"').fetchall():
            for v in tuple(r):
                if isinstance(v, bytes):
                    v = v.decode("utf-8", "replace")
                assert text not in str(v) and text[4:] not in str(v), name


def test_unknown_permit_is_401(run):
    for bad in ("wdn_nope", "xxx", "", "wdc_" + "a" * 40):
        assert run.send(bad)[0] == 401, bad
    assert run.fake.calls == []


def test_permit_survives_logout_but_not_a_disabled_person(run):
    permit = run.permit()
    with db.tx(run.conn):
        run.conn.execute("DELETE FROM login_session")
    assert run.send(permit)[0] == 200
    with db.tx(run.conn):
        run.conn.execute("UPDATE user SET disabled=1 WHERE id=?", (run.alice,))
    code, out = run.send(permit)
    assert (code, out["error"]) == (401, "permit")
    assert run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "x"})[0] == 401
    assert len(run.fake.calls) == 1


def test_disabling_a_person_turns_off_the_permit_and_enabling_does_not_revive_it(run, monkeypatch):
    """사람을 끄면(`people_srv.set_disabled`) 그 사람의 허가증 행도 꺼진다(로그인·허용·공유와 같이) — 다시 켜도 옛 허가증은 안 산다.
    남의 허가증은 그대로다."""
    monkeypatch.setattr(relay, "on_person_off", lambda uid: None)
    mine, other = run.permit(run.alice), run.permit(run.bob)
    people_srv.set_disabled(run.conn, run.alice, True)
    rows = {r["user_id"]: r for r in run.rows()}
    assert rows[run.alice]["off_at"] and rows[run.alice]["addr"] == ""      # 폰 주소도 비운다
    assert rows[run.bob]["off_at"] == "" and rows[run.bob]["addr"]
    people_srv.set_disabled(run.conn, run.alice, False)
    code, out = run.send(mine)
    assert (code, out["error"]) == (401, "permit")
    assert run.send(other)[0] == 200


def test_removed_person_closes_the_permit(run):
    permit = run.permit(run.bob)
    with db.tx(run.conn):
        run.conn.execute("DELETE FROM user WHERE id=?", (run.bob,))
    assert run.send(permit)[0] == 401


def test_deleting_a_person_removes_their_permits(run):
    with db.tx(run.conn):                              # 로그인 없이 든 행 — 로그인한 사람은 못 지우니 행을 바로 넣는다
        run.conn.execute("INSERT INTO app_permit(user_id, hash, addr, created) VALUES (?, 'h', 'a', 't')", (run.bob,))
    people_srv.delete(run.conn, run.bob, me=run.alice)
    assert run.rows() == []


def test_addr_change_and_off(run):
    permit = run.permit()
    assert run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "new-addr_1"}) == (200, {})
    run.send(permit)
    assert run.fake.calls[-1][0] == "new-addr_1"
    assert run.req("POST", "/api/app/permit/off", {"permit": permit}) == (200, {})
    assert run.send(permit)[0] == 401
    assert run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "z"})[0] == 401
    assert run.req("POST", "/api/app/permit/off", {"permit": permit}) == (200, {})      # 이미 꺼진 것도
    assert run.req("POST", "/api/app/permit/off", {"permit": "wdn_never"}) == (200, {})  # 없는 것도


def test_token_endpoints_ignore_origin_and_referer(run, capsys):
    permit = run.permit()
    h = {"Origin": "https://evil.example", "Referer": "https://evil.example/x", "Sec-Fetch-Site": "cross-site"}
    c = http.client.HTTPConnection("127.0.0.1", run.port, timeout=30)
    try:
        c.request("POST", "/api/app/send", json.dumps({"permit": permit, "c": C, "s": S}),
                  {**h, "Content-Type": "application/json"})
        assert c.getresponse().status == 200
    finally:
        c.close()
    _wait_log(capsys, "/api/app/send")             # 요청 한 줄 로그는 답보다 늦게 찍힌다 — 기다려 캡처 안에서 끝낸다


def test_gone_marks_dead(run):
    permit = run.permit()
    run.fake.fail = "gone"
    code, out = run.send(permit)
    assert (code, out["error"]) == (410, "gone")
    n = len(run.fake.calls)
    run.fake.fail = None
    assert run.send(permit)[0] == 410 and len(run.fake.calls) == n          # Firebase 를 안 부른다
    assert run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "fresh-addr"}) == (200, {})
    assert run.send(permit)[0] == 200 and run.fake.calls[-1][0] == "fresh-addr"


def _dead(run):
    """주소가 죽은 허가증 하나 — Firebase 가 `gone` 을 알린 뒤다."""
    permit = run.permit()
    run.fake.fail = "gone"
    assert run.send(permit)[0] == 410
    run.fake.fail = None
    return permit


def _addr(run, permit, addr, **kw):
    return run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": addr, **kw})


def test_dead_addr_offered_again_is_told_and_stays_dead(run):
    """새 주소를 받을 줄 아는 앱(`renew`)이 방금 죽은 그 주소를 다시 알리면 그렇다고 답하고 살리지 않는다. 다른 주소는 받는다."""
    permit = _dead(run)
    assert _addr(run, permit, ADDR, renew=True) == (200, {"gone": True})
    assert _addr(run, permit, ADDR, renew=True) == (200, {"gone": True})             # 앱이 새 주소를 못 받았으면 다음에 또 듣는다
    n = len(run.fake.calls)
    assert run.send(permit)[0] == 410 and len(run.fake.calls) == n
    assert _addr(run, permit, "fresh-addr", renew=True) == (200, {})
    assert run.send(permit)[0] == 200 and run.fake.calls[-1][0] == "fresh-addr"


def test_dead_addr_from_an_app_that_cannot_renew_is_taken_as_before(run):
    """옛 앱은 `renew` 를 안 싣는다 — 답을 못 알아듣는 앱의 주소를 거절하면 한때의 `gone` 이 영영 남는다. 한 번 더 보내 보는 지금 그대로다."""
    permit = _dead(run)
    assert _addr(run, permit, ADDR) == (200, {})
    assert run.send(permit)[0] == 200 and run.fake.calls[-1][0] == ADDR
    assert _addr(run, permit, ADDR, renew=True) == (200, {})                         # 산 주소는 `renew` 여도 산 주소다
    assert _addr(run, permit, ADDR, renew="yes")[0] == 400


def test_dead_addr_is_kept_only_as_a_hash(run):
    _dead(run)
    _assert_no_text_in_any_table(run.conn, ADDR)
    got = run.rows()[0]["addr"]
    assert got == fcm.dead_mark(ADDR) and fcm.is_dead(got) and not appapi.ADDR_RE.fullmatch(got)      # 산 주소와 섞일 수 없는 꼴


def test_a_row_dead_before_the_mark_takes_any_addr(run):
    """앞 판이 빈 글로 죽여 둔 행 — 어느 주소였는지 모르니 받는다."""
    permit = run.permit()
    run.conn.execute("UPDATE app_permit SET addr=''")
    run.conn.commit()
    assert run.send(permit)[0] == 410 and _addr(run, permit, ADDR, renew=True) == (200, {}) and run.send(permit)[0] == 200


@pytest.mark.parametrize("word", ["push", "key", "no_key", "limit"])
def test_other_failures_never_mark_the_addr_dead(run, word):
    """다른 프로젝트의 키(403)·한때의 오류는 `gone` 이 아니다 — 산 주소를 버리지 않는다."""
    permit = run.permit()
    run.fake.fail = word
    run.send(permit)
    run.fake.fail = None
    assert _addr(run, permit, ADDR, renew=True) == (200, {}) and run.rows()[0]["addr"] == ADDR


def test_gone_does_not_clobber_a_newer_addr(run):
    run.permit()
    appapi._mark_gone(run.rows()[0]["id"], "an-older-addr")
    assert run.rows()[0]["addr"] == ADDR


# ── 한도·꼴 ───────────────────────────────────────────────────────────

def test_minute_limit(run):
    permit = run.permit()
    for _ in range(60):
        assert run.send(permit)[0] == 200
    code, out = run.send(permit)
    assert (code, out["error"]) == (429, "limit") and len(run.fake.calls) == 60


def test_minute_limit_frees_after_a_minute(run, monkeypatch):
    permit = run.permit()
    now = [1000.0]
    monkeypatch.setattr(appapi, "_clock", lambda: now[0])
    for _ in range(60):
        run.send(permit)
    assert run.send(permit)[0] == 429
    now[0] += 61
    assert run.send(permit)[0] == 200


def test_day_limit(run):
    permit = run.permit()
    with db.tx(run.conn):
        run.conn.execute("UPDATE app_permit SET day=?, n=1999", (appapi._today(),))
    assert run.send(permit)[0] == 200
    code, out = run.send(permit)
    assert (code, out["error"]) == (429, "limit") and len(run.fake.calls) == 1
    with db.tx(run.conn):
        run.conn.execute("UPDATE app_permit SET day='2000-01-01'")
    assert run.send(permit)[0] == 200 and run.rows()[0]["n"] == 1


def test_limits_are_per_permit(run):
    a, b = run.permit(), run.permit()
    for _ in range(60):
        run.send(a)
    assert run.send(a)[0] == 429 and run.send(b)[0] == 200


def test_eleventh_permit_turns_off_the_oldest(run):
    permits = [run.permit() for _ in range(11)]
    assert run.send(permits[0])[0] == 401
    assert all(run.send(p)[0] == 200 for p in permits[1:])
    other = run.permit(run.bob)                       # 사람마다 센다
    assert run.send(other)[0] == 200 and run.send(permits[1])[0] == 200


def test_ttl_and_fold_are_handed_on(run):
    permit = run.permit()
    assert run.send(permit)[0] == 200 and run.fake.kept == {}
    assert run.send(permit, ttl=3600, fold="wd-watch-0123")[0] == 200 and run.fake.kept == {"ttl": 3600, "fold": "wd-watch-0123"}


def test_shapes(run):
    permit = run.permit()
    big = {"permit": permit, "c": C, "s": "A" * 9000}
    assert run.req("POST", "/api/app/send", big)[0] == 413
    assert run.req("POST", "/api/app/permit/off", raw=b"x" * 9000)[0] == 413
    for patch in ({"c": "xyz"}, {"c": C + "0"}, {"c": None}, {"s": ""}, {"s": "A" * 4001}, {"s": "not base64!"},
                  {"high": "yes"}, {"permit": 5}, {"ttl": "60"}, {"ttl": True}, {"ttl": 0}, {"ttl": 86401}, {"fold": ""}, {"fold": 3},
                  {"fold": "a" * 33}, {"fold": "wd.watch"}):
        code, out = run.send(permit, **patch)
        assert (code, out["error"]) == (400, "bad_request"), patch
    assert run.send(permit, s="A" * 4000)[0] == 200
    for raw in (b"", b"[]", b"nope", b'{"permit": "x"}'):
        assert run.req("POST", "/api/app/send", raw=raw)[0] == 400, raw
    cookie = {**APP, "Cookie": run.cookie(run.alice)}
    for body in ({"addr": ""}, {"addr": "a" * 513}, {"addr": "bad addr!"}, {"addr": ADDR, "label": "x" * 41},
                 {"addr": ADDR, "label": 5}, {}):
        assert run.req("POST", "/api/app/permit", body, headers=cookie)[0] == 400, body
    assert run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "a b"})[0] == 400
    assert run.req("POST", "/api/app/permit", {"addr": "a" * 512, "label": "x" * 40}, headers=cookie)[0] == 201


# ── 허가증 글 꼴 ──────────────────────────────────────────────────────

LONE = '"wdn_\\ud800abc"'                 # JSON 이스케이프로 온 외톨이 대리 문자 — 글자로는 UTF-8 로 못 쓴다


def test_lone_surrogate_permit_is_401_not_500(run):
    permit = run.permit()
    body = b'{"permit": ' + LONE.encode() + b', "c": "' + C.encode() + b'", "s": "' + S.encode() + b'"}'
    code, out = run.req("POST", "/api/app/send", raw=body)
    assert (code, out["error"]) == (401, "permit")
    assert run.req("POST", "/api/app/permit/addr", raw=b'{"permit": ' + LONE.encode() + b', "addr": "x"}')[0] == 401
    assert run.req("POST", "/api/app/permit/off", raw=b'{"permit": ' + LONE.encode() + b'}') == (200, {})
    assert run.send(permit)[0] == 200 and len(run.fake.calls) == 1


def test_permit_text_must_be_ascii_token_shaped(run):
    permit = run.permit()
    for bad in ("wdn_" + "a" * 125, "wdn_가나", "wdn_a b", "wdn_a\n", "wdn_", permit + "\n", " " + permit):
        assert run.send(bad)[0] == 401, bad
        assert run.req("POST", "/api/app/permit/off", {"permit": bad}) == (200, {}), bad
    assert run.send(permit)[0] == 200                       # 모두 헛손질이라 진짜 허가증은 산다


def test_lone_surrogate_label_is_400(run):
    h = {**APP, "Cookie": run.cookie(run.alice)}
    code, out = run.req("POST", "/api/app/permit", raw=b'{"addr": "a", "label": "\\ud800"}', headers=h)
    assert (code, out["error"]) == (400, "bad_request")
    assert run.rows() == []


# ── 쓰기 잠금 · 문 차례 ───────────────────────────────────────────────

def test_permit_off_for_a_stranger_opens_no_write_transaction(run, monkeypatch):
    permit = run.permit()
    opened = []
    real = db.tx

    def spy(conn, *a, **kw):
        opened.append(1)
        return real(conn, *a, **kw)
    monkeypatch.setattr(db, "tx", spy)
    for stranger in ("wdn_never", "wdn_" + "x" * 43, permit + "x"):
        assert run.req("POST", "/api/app/permit/off", {"permit": stranger}) == (200, {})
    assert opened == []
    assert run.req("POST", "/api/app/permit/off", {"permit": permit}) == (200, {})
    assert opened == [1]
    assert run.req("POST", "/api/app/permit/off", {"permit": permit}) == (200, {})     # 이미 꺼진 것도 잠금을 안 연다
    assert opened == [1]


@pytest.fixture
def no_db(monkeypatch):
    """DB 연결을 여는 순간 터지게 한다 — 그 앞에서 끝나야 하는 답을 가른다."""
    def boom(*a, **kw):
        raise AssertionError("DB 를 열었다")
    monkeypatch.setattr(db, "connect", boom)


def test_header_gate_and_body_shape_come_before_the_db(run, no_db):
    ck = {"Cookie": "x"}
    assert run.req("GET", "/api/app/me", headers=ck)[0] == 403
    assert run.req("POST", "/api/app/permit", {"addr": ADDR}, headers=ck)[0] == 403
    assert run.req("POST", "/api/app/permit", {"addr": "bad addr!"}, headers={**APP, **ck})[0] == 400
    assert run.req("POST", "/api/app/permit", raw=b"nope", headers={**APP, **ck})[0] == 400
    assert run.req("POST", "/api/app/permit/addr", {"permit": "wdn_x", "addr": "a b"})[0] == 400
    assert run.req("POST", "/api/app/permit/off", raw=b"[]")[0] == 400
    assert run.req("POST", "/api/app/send", {"permit": "wdn_x", "c": "no", "s": S})[0] == 400


def test_permit_switched_off_between_lookup_and_count_is_401(run, monkeypatch):
    permit = run.permit()
    real = appapi._take_minute

    def off_then_take(pid):
        other = db.connect()                       # 요청 스레드라 시험의 연결을 못 쓴다
        try:
            with db.tx(other):
                other.execute("UPDATE app_permit SET off_at='2026-12-21T00:00:00' WHERE id=?", (pid,))
        finally:
            other.close()
        return real(pid)
    monkeypatch.setattr(appapi, "_take_minute", off_then_take)
    code, out = run.send(permit)
    assert (code, out["error"]) == (401, "permit")
    assert run.fake.calls == []


def test_db_is_closed_while_firebase_is_called(run, monkeypatch):
    permit = run.permit()
    opened = []
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **kw: opened.append(real(*a, **kw)) or opened[-1])
    seen = []
    send = run.fake.send

    def spy(addr, data, **kw):
        for c in opened:
            try:
                c.execute("SELECT 1")
            except sqlite3.ProgrammingError:
                seen.append("closed")
            else:
                seen.append("open")
        return send(addr, data, **kw)
    run.fake.send = spy
    assert run.send(permit)[0] == 200
    assert seen and set(seen) == {"closed"}


# ── 정리 ──────────────────────────────────────────────────────────────

def test_eleventh_permit_evicts_a_dead_addr_row_before_the_oldest_live(run):
    permits = [run.permit() for _ in range(10)]
    run.fake.fail = "gone"
    assert run.send(permits[3])[0] == 410                 # 넷째의 주소가 죽었다
    run.fake.fail = None
    newest = run.permit()
    assert run.send(permits[3])[0] == 401                 # 죽은 것이 먼저 꺼진다
    assert all(run.send(p)[0] == 200 for p in permits[:3] + permits[4:] + [newest])


def test_off_clears_the_phone_addr(run):
    permit = run.permit()
    other = run.permit()
    assert run.req("POST", "/api/app/permit/off", {"permit": permit}) == (200, {})
    assert [r["addr"] for r in run.rows()] == ["", ADDR]
    for _ in range(10):                                   # 열한 번째가 other 를 끈다
        run.permit()
    assert run.send(other)[0] == 401
    assert [r["addr"] for r in run.rows() if r["off_at"]] == [""] * 2


def test_old_off_rows_are_pruned_when_issuing(run):
    old, recent = run.permit(), run.permit()
    with db.tx(run.conn):
        run.conn.execute("UPDATE app_permit SET off_at='2026-01-01T00:00:00' WHERE id=?", (run.rows()[0]["id"],))
        run.conn.execute("UPDATE app_permit SET off_at=? WHERE id=?",
                         (tracker._now(), run.rows()[1]["id"]))
    run.permit()
    ids = [r["id"] for r in run.rows()]
    assert len(ids) == 2 and 1 not in ids and 2 in ids
    assert run.send(old)[0] == 401 and run.send(recent)[0] == 401


def test_s_total_length_is_exactly_4000(run):
    permit = run.permit()
    assert run.send(permit, s="A" * 3998 + "==")[0] == 200            # 정확히 4,000자
    assert run.send(permit, s="A" * 3999 + "==")[0] == 400            # 4,001자
    assert run.send(permit, s="A" * 4000 + "=")[0] == 400


@pytest.mark.parametrize("fcm_code, status, word", [("no_key", 503, "no_key"), ("key", 503, "no_key"),
                                                    ("limit", 429, "limit"), ("push", 502, "push")])
def test_errors(run, fcm_code, status, word):
    permit = run.permit()
    run.fake.fail = fcm_code
    code, out = run.send(permit)
    assert (code, out["error"]) == (status, word)
    run.fake.fail = None
    assert run.send(permit)[0] == 200                   # 죽은 표지는 gone 만 박는다


def test_sender_is_built_lazily_from_the_key_file(monkeypatch, tmp_path):
    made = []
    monkeypatch.setattr(appapi, "SENDER", None)
    monkeypatch.setattr(fcm, "Sender", lambda path: made.append(path) or "S")
    monkeypatch.setattr(conf, "firebase_key_file", lambda: str(tmp_path / "k.json"))
    assert appapi._sender() == "S" and appapi._sender() == "S"
    assert made == [str(tmp_path / "k.json")]


def test_key_file_path(monkeypatch, tmp_path):
    import sitecfg
    site = tmp_path / "site.toml"
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    assert conf.firebase_key_file() == str(conf.state_dir() + "/firebase-key.json")
    site.write_text('[firebase]\nkey_file = "/srv/keys/fb.json"\n', encoding="utf-8")
    sitecfg.reset_for_tests()
    assert conf.firebase_key_file() == "/srv/keys/fb.json"
    site.write_text("[firebase]\nkey_file = 3\n", encoding="utf-8")
    sitecfg.reset_for_tests()
    with pytest.raises(sitecfg.SiteError):
        conf.firebase_key_file()
    sitecfg.reset_for_tests()


def test_schema_has_the_table():
    assert "app_permit" in schema.TABLES and "CREATE TABLE IF NOT EXISTS app_permit (" in schema.SCHEMA


# ── 비밀 ──────────────────────────────────────────────────────────────

def test_log_has_no_secret(run, capsys):
    permit = run.permit()
    run.send(permit)
    run.fake.fail = "gone"
    run.send(permit)
    run.fake.fail = "push"
    run.req("POST", "/api/app/permit/addr", {"permit": permit, "addr": "other-addr_9"})
    run.send(permit)
    run.req("POST", "/api/app/permit/off", {"permit": permit})
    run.send(permit)
    cap = capsys.readouterr()
    text = cap.out + cap.err
    assert "/api/app/send" in text                       # 한 줄 로그는 있다
    for secret in (permit, permit[4:], ADDR, "other-addr_9", S):
        assert secret not in text, secret[:6]
