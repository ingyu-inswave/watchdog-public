"""팀 사용량 합계(이슈 #20436 판 4, `server/usage_srv.py`) — 표·팀 설정·올리기·받기·지우기.

서버는 같은 프로세스의 스레드다(`server_api_fixture.Running` — alice·bob 과 토큰, 팀 레포 `edge`). 시각은 `usage_srv._clock` 을
갈아 끼워 정한다."""
import datetime as dt

import pytest

import tracker
from server import conntoken, db, people_srv, schema, settings, usage_srv
from server_api_fixture import Running


def test_표는_스키마에_있고_두_번_만들어도_같다():
    assert "usage_day" in schema.TABLES and "CREATE TABLE IF NOT EXISTS usage_day (" in schema.SCHEMA
    c = db.connect()
    try:
        schema.ensure(c)
        cols = [r[1] for r in c.execute("PRAGMA table_info(usage_day)")]
    finally:
        c.close()
    assert cols == ["user_id", "date", "model", "sub", "repo", "issue_id", "acct", "inp", "cw", "cr", "out", "usd",
                    "n", "lost", "sent_at"]


def test_보기_설정은_세_값_가운데_하나이고_공장값은_보낸_사람끼리():
    assert settings.spec("usage.visibility").default == "senders"
    for value in ("senders", "admins", "totals"):
        assert settings.parse("usage.visibility", value) == value
    with pytest.raises(ValueError):
        settings.parse("usage.visibility", "everyone")
    c = db.connect()
    try:
        assert settings.get(c, "usage.visibility") == "senders"
        tracker.setting_set(c, "usage.visibility", "nobody")        # 손으로 고친 꼴 밖 값은 공장값으로 읽는다
        c.commit()
        assert settings.get(c, "usage.visibility") == "senders"
    finally:
        c.close()


T0 = dt.datetime(2026, 12, 16, 10, 0)
D0 = "2026-12-16"


@pytest.fixture
def run(monkeypatch):
    r = Running()
    r.now = [T0]
    monkeypatch.setattr(usage_srv, "_clock", lambda: r.now[0])
    yield r
    r.close()


def row(**kw):
    out = {"model": "claude-opus-5-5", "sub": 0, "repo": "edge", "issue": 150, "acct": "0123456789abcdef",
           "inp": 1, "cw": 2, "cr": 3, "out": 4, "usd": 1.25, "n": 2, "lost": 0}
    out.update(kw)
    return out


def put(r, date=D0, rows=(), who="alice"):
    return r.api.call("POST", "/usage", {"date": date, "rows": list(rows)}, who=who)


def read(r, who="alice", since="2026-12-01", until="2026-12-17", mid=None):
    q = f"/usage?since={since}&until={until}" + (f"&mid={mid}" if mid else "")
    return r.api.get(q, who=who)


def mine(r, login="alice"):
    c = r.db()
    try:
        return [dict(x) for x in c.execute(
            "SELECT d.* FROM usage_day d JOIN user u ON u.id=d.user_id WHERE u.github_login=? ORDER BY date, model", (login,))]
    finally:
        c.close()


def uid(r, login):
    return people_srv.by_login(r.conn, login)["id"]


def test_같은_날짜를_다시_올리면_그날_행만_통째_바뀌고_다른_날은_그대로다(run):
    assert put(run, "2026-12-15", [row(model="a", issue=None)])[0] == 200
    assert put(run, D0, [row(model="x"), row(model="y")])[0] == 200
    code, _, out = put(run, D0, [row(model="z", inp=9)])
    assert code == 200 and out["date"] == D0 and out["rows"] == 1
    got = mine(run)
    assert [(g["date"], g["model"]) for g in got] == [("2026-12-15", "a"), (D0, "z")]
    assert got[1]["inp"] == 9 and got[1]["sent_at"] == "2026-12-16T10:00:00" and got[1]["issue_id"] == 150
    assert got[0]["issue_id"] == 0


def test_빈_목록은_0_표지_한_행이다(run):
    code, _, out = put(run, D0, [])
    assert code == 200 and out["rows"] == 0
    (g,) = mine(run)
    assert g["model"] == "" and g["issue_id"] == 0 and g["usd"] == 0.0 and g["inp"] == g["out"] == g["n"] == 0


def test_사람_칸을_실으면_400이고_행은_늘_토큰_주인의_것이다(run):
    code, _, out = put(run, rows=[row(login="bob")])
    assert code == 400 and out["error"] == "bad_request"
    code, _, out = run.api.call("POST", "/usage", {"date": D0, "rows": [], "login": "bob"})
    assert code == 400
    assert put(run, rows=[row()], who="bob")[0] == 200
    assert mine(run) == [] and len(mine(run, "bob")) == 1


def test_꺼진_팀_레포와_unknown_모델은_받는다(run):
    assert put(run, rows=[row(repo="old"), row(model="unknown", repo="")])[0] == 200
    assert len(mine(run)) == 2


@pytest.mark.parametrize("bad", [
    row(repo="mine"), row(issue=20001), row(issue=0), row(issue=True), row(acct="edge03"), row(sub=2),
    row(inp=-1), row(usd=-1), row(usd=float("nan")), row(usd=float("inf")), row(usd=float("-inf")),
    row(model="한글"), row(model="x" * 65), row(usd=10**400), row(usd=1e308), row(usd=usage_srv.MAX_USD * 2),
], ids=lambda b: str({k: v for k, v in b.items() if v != row()[k]})[:60])
def test_잘못된_행은_400이다(run, bad):
    code, _, out = put(run, rows=[bad])
    assert code == 400, out
    assert mine(run) == []


def test_금액은_상한까지_받는다(run):
    assert put(run, rows=[row(usd=usage_srv.MAX_USD), row(issue=151, usd=10**9)])[0] == 200
    assert len(mine(run)) == 2


def test_칸이_빠지거나_같은_칸이_둘이거나_너무_많으면_400이다(run):
    short = row()
    del short["lost"]
    assert put(run, rows=[short])[0] == 400
    assert put(run, rows=[row(), row(inp=5)])[0] == 400
    assert put(run, rows=[row(issue=None, model=f"m{i}") for i in range(usage_srv.MAX_ROWS + 1)])[0] == 400
    assert mine(run) == []


@pytest.mark.parametrize("date", ["2026-10-14", "2026-12-18", "2026-13-01", "12-16", 5])
def test_날짜가_틀리거나_범위_밖이면_400이다(run, date):
    assert put(run, date, [row()])[0] == 400


def test_62일_전과_내일은_받는다(run):
    assert put(run, "2026-10-15", [row()])[0] == 200
    assert put(run, "2026-12-17", [row()])[0] == 200


def test_올리기와_지우기는_일지에_안_나온다(run):
    head = run.api.changes()[2]["head"]
    put(run, rows=[row()])
    run.api.call("POST", "/usage/clear", {})
    _, _, out = run.api.changes()
    assert out["head"] == head
    assert not [c for c in out["changes"] if "usage" in str(c.get("entity"))]


def test_보낸_사람끼리_안_보냈으면_받기가_403이다(run):
    put(run, rows=[row()])
    code, _, out = read(run, who="bob")
    assert code == 403 and out["error"] == "usage_hidden" and out["sent"] is False and out["visibility"] == "senders"
    code, _, out = read(run)
    assert code == 200 and out["team"] == 2 and out["counted"] == 1
    assert {p["login"]: p["state"] for p in out["people"]} == {"alice": "sent", "bob": "none"}
    assert out["rows"][0][:3] == ["alice", D0, "claude-opus-5-5"]


def test_끈_지_이틀이면_멈춤으로_보이고_행은_남는다(run):
    run.now[0] = dt.datetime(2026, 12, 13, 10, 0)
    put(run, "2026-12-13", [row()])
    run.now[0] = T0
    code, _, out = read(run)
    assert code == 403 and out["sent"] is False
    put(run, rows=[row()], who="bob")
    code, _, out = read(run, who="bob")
    assert code == 200
    st = {p["login"]: p for p in out["people"]}
    assert st["alice"]["state"] == "stopped" and st["alice"]["last"] == "2026-12-13" and st["bob"]["state"] == "sent"
    assert any(r[0] == "alice" for r in out["rows"])


def test_관리자만이면_관리자만_읽는다(run):
    tracker.setting_set(run.conn, "usage.visibility", "admins")
    run.conn.commit()
    people_srv.set_admin(run.conn, uid(run, "bob"), True)
    run.conn.commit()
    put(run, rows=[row()])
    code, _, out = read(run)
    assert code == 403 and out["visibility"] == "admins" and out["sent"] is True    # 보내는 중이어도 관리자만
    code, _, out = read(run, who="bob")
    assert code == 200 and out["visibility"] == "admins" and len(out["rows"]) == 1


def test_합계만이면_같은_칸끼리_더하고_사람을_지운다(run):
    tracker.setting_set(run.conn, "usage.visibility", "totals")
    run.conn.commit()
    put(run, rows=[row(), row(issue=151, usd=None)])
    put(run, rows=[row(acct="fedcba9876543210", usd=2.0), row(issue=151, usd=1.0)], who="bob")
    code, _, out = read(run)
    assert code == 200 and out["people"] == [] and out["counted"] == 2
    cols = out["cols"]
    got = {r[cols.index("issue")]: dict(zip(cols, r)) for r in out["rows"]}
    assert len(out["rows"]) == 2
    assert got[150]["login"] == "" and got[150]["acct"] == "" and got[150]["inp"] == 2 and got[150]["usd"] == 3.25
    assert got[151]["usd"] is None and got[151]["n"] == 4


def test_mid로_앞_기간과_이번_기간을_가른다(run):
    run.now[0] = dt.datetime(2026, 11, 20, 10, 0)
    put(run, "2026-11-20", [row()], who="bob")
    run.now[0] = dt.datetime(2026, 11, 25, 10, 0)
    put(run, "2026-11-25", [row()])
    run.now[0] = T0
    put(run, rows=[row()])
    put(run, rows=[row()], who="bob")
    code, _, out = read(run, since="2026-11-16", mid="2026-12-01", until="2026-12-17")
    assert code == 200 and out["counted"] == 2 and out["counted_before"] == 2
    code, _, out = read(run, since="2026-11-16", mid="2026-11-22", until="2026-12-17")
    assert out["counted"] == 2 and out["counted_before"] == 1                  # 가운데를 옮기면 alice 의 11-25 가 이번 기간으로
    code, _, out = read(run, since="2026-11-16", until="2026-12-17")
    assert out["counted"] == 2 and out["counted_before"] == 0 and out["partial_before"] == 0     # mid 를 빼면 since 다


def _days(r, first, last, who="alice", **kw):
    d = dt.date.fromisoformat(first)
    while d.isoformat() <= last:
        put(r, d.isoformat(), [row(**kw)] if kw.get("usd", 1) else [], who=who)
        d += dt.timedelta(days=1)


def test_사람마다_첫_날과_끝_날을_내고_덮지_못한_사람을_센다(run):
    _days(run, "2026-12-02", "2026-12-16")                                 # alice — 두 기간을 다 덮는다
    _days(run, "2026-12-12", "2026-12-16", who="bob")                      # bob — 이번 기간 앞쪽이 비었다
    code, _, out = read(run, since="2026-12-02", mid="2026-12-09", until="2026-12-17")
    assert code == 200 and out["counted"] == 2 and out["partial"] == 1
    assert out["counted_before"] == 1 and out["partial_before"] == 0
    st = {p["login"]: (p["first_day"], p["last_day"]) for p in out["people"]}
    assert st == {"alice": ("2026-12-02", "2026-12-16"), "bob": ("2026-12-12", "2026-12-16")}


def test_0_표지_행도_보낸_날로_센다_그리고_끝은_어제까지면_덮었다(run):
    put(run, "2026-12-09", [])                                             # 그날 쓴 것 없음 — 0 표지가 첫 날이다
    put(run, "2026-12-15", [row()])                                        # 오늘 몫은 아직(아침 첫 보내기 전)
    code, _, out = read(run, since="2026-12-02", mid="2026-12-09", until="2026-12-17")
    assert out["partial"] == 0 and out["people"][0]["first_day"] == "2026-12-09"
    run.conn.execute("DELETE FROM usage_day WHERE date='2026-12-15'")
    run.conn.commit()
    put(run, "2026-12-14", [row()])                                        # 그저께가 끝 — 끝을 덮지 못했다(끈 사람)
    code, _, out = read(run, since="2026-12-02", mid="2026-12-09", until="2026-12-17")
    assert out["partial"] == 1


def test_앞_기간을_중간부터_보낸_사람은_partial_before(run):
    run.now[0] = dt.datetime(2026, 12, 5, 10, 0)
    put(run, "2026-12-05", [row()])
    run.now[0] = T0
    _days(run, "2026-12-09", "2026-12-16")
    code, _, out = read(run, since="2026-12-02", mid="2026-12-09", until="2026-12-17")
    assert out["counted_before"] == 1 and out["partial_before"] == 1 and out["partial"] == 0


def test_합계만이어도_partial_을_내고_사람은_비운다(run):
    tracker.setting_set(run.conn, "usage.visibility", "totals")
    run.conn.commit()
    _days(run, "2026-12-09", "2026-12-16")
    _days(run, "2026-12-14", "2026-12-16", who="bob")
    code, _, out = read(run, since="2026-12-02", mid="2026-12-09", until="2026-12-17")
    assert code == 200 and out["people"] == [] and out["counted"] == 2 and out["partial"] == 1
    assert out["partial_before"] == 0 and "first_day" not in str(out["rows"])


@pytest.mark.parametrize("q", [
    "since=2026-12-10&mid=2026-12-05&until=2026-12-17", "since=2026-10-01&until=2026-12-17", "until=2026-12-17",
    "since=2026-12-01", "since=2026-12-17&until=2026-12-17", "since=x&until=2026-12-17",
])
def test_받기의_기간이_틀리면_400이다(run, q):
    assert run.api.get(f"/usage?{q}")[0] == 400


def test_꺼진_사람의_행은_받기에_안_든다(run):
    put(run, rows=[row()])
    put(run, rows=[row()], who="bob")
    people_srv.set_disabled(run.conn, uid(run, "bob"), True)
    run.conn.commit()
    code, _, out = read(run)
    assert code == 200 and out["team"] == 1 and {r[0] for r in out["rows"]} == {"alice"}
    assert all(p["login"] != "bob" for p in out["people"])


def test_지우기는_내_행만_지우고_받기가_닫힌다(run):
    put(run, rows=[row(), row(issue=151)])
    put(run, rows=[row()], who="bob")
    code, _, out = run.api.call("POST", "/usage/clear", {})
    assert code == 200 and out["deleted"] == 2
    code, _, out = read(run)
    assert code == 403 and out["sent"] is False
    assert len(mine(run, "bob")) == 1
    assert run.api.call("POST", "/usage/clear", {"x": 1})[0] == 400


def test_기계_토큰은_403이다(run):
    machine = conntoken.machine_issue(run.conn, "143-runner", "edge")[1]
    for method, path, body in (("POST", "/usage", {"date": D0, "rows": []}), ("GET", "/usage?since=2026-12-01&until=2026-12-17", None),
                               ("POST", "/usage/clear", {})):
        code, _, out = run.api.call(method, path, body, token=machine)
        assert code == 403 and out["error"] == "machine_not_allowed"
