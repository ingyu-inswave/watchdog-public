"""usageshare — 팀 서버로 올리는 합계(이슈 #20436 판 4). 접기는 순수 함수라 가짜 칸으로만 잰다."""
import json

import pytest

import usagecalc as uc
import usageshare as us
import usagewin
from test_usagecalc import M, ODD, OPUS, SONNET, issue, sess, sid_of, u, use  # noqa: F401 — 가짜 DB 도우미
from test_usagewin import NOW

SPAN = ("2026-12-01T00", "2026-12-17T00")


def folded(u, conn, lost=(), team=None, holder=lambda hour: "edge03"):  # noqa: F811
    cs = uc.cells(u, *SPAN)
    return us.fold(cs, uc.owners(conn, cs), lost, team_repos={"edge"},
                   team_issue=(lambda iid: iid in team) if team else (lambda iid: False), holder=holder)


@pytest.fixture
def world(u, conn):  # noqa: F811
    """팀 이슈 하나(edge), 개인 이슈 하나(claude), 이슈 없는 세션 하나. 모두 12-14 09시."""
    t = issue(conn, "팀 일 제목-비밀", "repo:edge")
    p = issue(conn, "개인 일 제목-비밀", "repo:claude")
    sess(conn, t, "a0000001")
    sess(conn, p, "a0000002")
    use(u, "a0000001", hour="2026-12-14T09", inp=1, cw5=2, cw1h=3, cr=4, out=M)
    use(u, "a0000001", agent="agent-x", hour="2026-12-14T10", model=SONNET, out=M)
    use(u, "a0000002", hour="2026-12-14T09", out=M)
    use(u, "a0000003", hour="2026-12-14T11", out=M)
    return t, p


def test_행의_칸은_ROW_KEYS_뿐이고_금지_낱말과_겹치지_않는다(u, conn, world):  # noqa: F811
    assert not set(us.ROW_KEYS) & set(us.FORBIDDEN)
    rows = folded(u, conn, team={world[0]})["2026-12-14"]
    assert rows and all(tuple(r) == us.ROW_KEYS for r in rows)


def test_올리는_글에는_제목_sid_시각_계정_이름_개인_번호가_없다(u, conn, world):  # noqa: F811
    t, p = world
    text = json.dumps(folded(u, conn, team={t}), ensure_ascii=False)
    for word in ("제목-비밀", "a0000001", "a0000002", sid_of("a0000003"), "T09", "T10", "edge03", '"repo": "claude"',
                 "agent-x"):
        assert word not in text, word
    assert all(r["issue"] in (t, None) for r in folded(u, conn, team={t})["2026-12-14"])
    assert f'"issue": {p}' not in text


def test_팀_레포만_이름이_가고_나머지는_빈_글(u, conn, world):  # noqa: F811
    rows = folded(u, conn, team={world[0]})["2026-12-14"]
    assert {r["repo"] for r in rows} == {"edge", us.PERSONAL}


def test_토큰_넷과_주_하위와_계정_해시(u, conn, world):  # noqa: F811
    rows = folded(u, conn, team={world[0]})["2026-12-14"]
    main = next(r for r in rows if r["issue"] == world[0] and r["sub"] == 0)
    assert (main["inp"], main["cw"], main["cr"], main["out"]) == (1, 5, 4, M)
    assert next(r for r in rows if r["issue"] == world[0] and r["sub"] == 1)["model"] == SONNET
    assert main["acct"] == us.acct_hash("edge03") and len(main["acct"]) == 16 and main["acct"] != "edge03"


def test_계정을_모르는_칸은_빈_글(u, conn, world):  # noqa: F811
    rows = folded(u, conn, team={world[0]}, holder=lambda hour: None)["2026-12-14"]
    assert {r["acct"] for r in rows} == {""}


def test_단가_모름은_0이_아니라_None(u, conn):  # noqa: F811
    use(u, "b0000001", hour="2026-12-14T09", model=ODD, out=M)
    (r,) = folded(u, conn)["2026-12-14"]
    assert r["usd"] is None and r["out"] == M


def test_못_센_회차는_토큰_없는_행의_lost(u, conn, world):  # noqa: F811
    t, p = world
    rows = folded(u, conn, lost=[("2026-12-13", "edge", t), ("2026-12-13", "claude", p)], team={t})["2026-12-13"]
    assert sorted((r["repo"], r["issue"], r["lost"], r["model"]) for r in rows) == [("", None, 1, ""), ("edge", t, 1, "")]


def test_서버_꼴에_안_맞는_모델_이름은_unknown_한_칸으로_합친다(u, conn):  # noqa: F811
    use(u, "b0000001", hour="2026-12-14T09", model="모델 a/b", out=1)
    use(u, "b0000002", hour="2026-12-14T09", model="x" * 80, out=2)
    (r,) = folded(u, conn)["2026-12-14"]
    assert r["model"] == us.UNKNOWN_MODEL and r["out"] == 3 and us.MODEL_RE.match(r["model"])


def test_금지_칸_이름이_든_행은_만들지_않고_던진다():
    with pytest.raises(ValueError):
        us._guard({k: 0 for k in us.ROW_KEYS} | {"title": "x"})
    with pytest.raises(ValueError):
        us._guard({"model": "", "sub": 0, "repo": "", "issue": None, "acct": "", "inp": 0, "cw": 0, "cr": 0, "out": 0,
                   "usd": {"sid": "a"}, "n": 0, "lost": 0})
    ok = {k: 0 for k in us.ROW_KEYS}
    assert us._guard(ok) is ok


def test_상수는_서버_모듈과_같다():
    from server import usage_srv
    assert us.ROW_KEYS == usage_srv.ROW_KEYS and us.MAX_ROWS == usage_srv.MAX_ROWS
    assert us.MODEL_RE.pattern == usage_srv.MODEL_RE.pattern and us.SLACK_DAYS == usage_srv.SLACK_DAYS


def test_collect_는_오늘을_넣은_31일_날짜가_키이고_빈_날은_빈_목록(u, conn, world):  # noqa: F811
    t, _ = world
    got = us.collect(usagewin.Book(u, conn, NOW))
    assert list(got) == [f"2026-11-{d:02d}" for d in range(15, 31)] + [f"2026-12-{d:02d}" for d in range(1, 16)]
    assert len(got) == us.SEND_DAYS == 31
    assert got["2026-12-14"] and got["2026-12-02"] == []
    assert all(r["issue"] is None for r in got["2026-12-14"])           # team.ranges 가 없으면 번호는 가지 않는다
    conn.execute("INSERT INTO setting(key, value, updated) VALUES ('team.ranges', ?, '')", (json.dumps({"issue": [t, t]}),))
    conn.execute("INSERT INTO repo(key, base, created, updated, team) VALUES('edge','develop','','',1)")
    conn.commit()
    rows = us.collect(usagewin.Book(u, conn, NOW))["2026-12-14"]
    assert {r["issue"] for r in rows} == {t, None} and "edge" in {r["repo"] for r in rows}


def test_collect_는_못_센_회차를_그날_lost_로_싣는다(u, conn, world):  # noqa: F811
    t, p = world
    sess(conn, t, "d0000001", created="2026-12-12T09:00:00")            # 기록도 옛 합계도 없는 회차 — 팀 이슈
    sess(conn, p, "d0000002", created="2026-12-12T10:00:00")            # 개인 이슈
    conn.execute("INSERT INTO setting(key, value, updated) VALUES ('team.ranges', ?, '')", (json.dumps({"issue": [t, t]}),))
    conn.execute("INSERT INTO repo(key, base, created, updated, team) VALUES('edge','develop','','',1)")
    conn.commit()
    rows = us.collect(usagewin.Book(u, conn, NOW))["2026-12-12"]
    assert sorted((r["repo"], r["issue"], r["lost"], r["model"], r["usd"]) for r in rows) == [
        ("", None, 1, "", 0.0), ("edge", t, 1, "", 0.0)]


# ── 보내기 배치(이슈 #20436 판 4 작업 4) ─────────────────────────────────

import batch  # noqa: E402
import config  # noqa: E402
import sitecfg  # noqa: E402
import tracker  # noqa: E402


def _site(tmp_path, monkeypatch, url="http://127.0.0.1:9"):
    p = tmp_path / "site.toml"
    p.write_text(("[team]\n" + (f'url = "{url}"\n' if url else "")), encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


def _turn_on(conn):
    tracker.setting_set(conn, "usage.team_share", "send")
    conn.commit()


@pytest.fixture
def calls(monkeypatch):
    got = []

    def fake(method, path, **kw):
        got.append((method, path, kw))
        return 200, {"deleted": 3}, {}
    monkeypatch.setattr(us, "_call", fake)
    us._clear_cache()
    yield got
    us._clear_cache()


def test_카탈로그_행과_러너가_이어져_있다():
    row = batch.CATALOG["usage-share"]
    assert (row["action"], row["run"], row["name"]) == ("command", "usage_share", "토큰 사용량 팀에 보내기")
    assert len(row["seed"]) == 3 and all(dow == "*" for dow, _ in row["seed"])
    assert batch.RUNNERS["usage_share"] is us.run_batch


def test_설정_공장값은_보내지_않음(conn):
    assert us.is_on(conn) is False
    _turn_on(conn)
    assert us.is_on(conn) is True


def test_꺼짐이면_아무것도_안_부른다(conn, calls, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch)
    ok, line = us.run_batch()
    assert ok and "보내지 않음" in line and calls == []


def test_켬인데_팀_서버_주소가_없다(conn, calls, tmp_path, monkeypatch):
    _turn_on(conn)
    _site(tmp_path, monkeypatch, url=None)
    ok, line = us.run_batch()
    assert not ok and line.startswith("팀 서버에 잇지 않은") and calls == []


def test_켬인데_사본_콘솔이다(conn, calls, tmp_path, monkeypatch):
    _turn_on(conn)
    _site(tmp_path, monkeypatch)
    monkeypatch.setattr(us.teamapi, "is_copy", lambda db: True)
    ok, line = us.run_batch()
    assert not ok and "사본 콘솔" in line and calls == []


def test_켬인데_센_적이_없다(conn, calls, tmp_path, monkeypatch):
    _turn_on(conn)
    _site(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "없는.db"))
    ok, line = us.run_batch()
    assert ok and "센 사용량이 없어" in line and calls == []


@pytest.fixture
def armed(u, conn, world, tmp_path, monkeypatch):  # noqa: F811
    _turn_on(conn)
    _site(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "USAGE_DB_PATH", u.execute("PRAGMA database_list").fetchone()[2])
    usagewin.clear_cache()
    return conn


def test_켬이면_날짜_31개를_차례로_올리고_본문_키는_둘뿐이다(armed, calls):
    ok, line = us.run_batch()
    assert ok, line
    assert [(m, p) for m, p, _ in calls] == [("POST", "/usage")] * 31
    assert all(set(kw["json"]) == {"date", "rows"} for _, _, kw in calls)
    dates = [kw["json"]["date"] for _, _, kw in calls]
    assert dates == sorted(dates) and len(set(dates)) == 31
    assert "31일 합계 보냄" in line


def test_다섯째_날짜가_400이면_그날만_빼고_남은_날짜는_이어_보낸다(armed, monkeypatch):
    seen = []

    def fake(method, path, **kw):
        seen.append(kw["json"]["date"])
        return (400, {"error": "bad_request", "message": "rows[0].usd"}, {}) if len(seen) == 5 else (200, {}, {})
    monkeypatch.setattr(us, "_call", fake)
    ok, line = us.run_batch()
    assert not ok and len(seen) == 31
    assert "30일 합계 보냄" in line and "못 보낸 날 1일" in line and f"{seen[4]} 보내기 실패 — 팀 서버 답 400" in line


@pytest.mark.parametrize("code, body, said", [
    (0, {"error": "unset", "message": "timed out"}, "닿지 못했다(timed out)"),
    (401, {"error": "no_token"}, "연결 토큰"),
    (404, {"error": "not_found"}, "아직 사용량을 받지 않는 판"),
    (426, {"error": "too_old"}, "판이 낮아"),
])
def test_닿지_않음_토큰_끝점_판_실패는_남은_날짜를_보내지_않고_멈춘다(armed, monkeypatch, code, body, said):
    seen = []

    def fake(method, path, **kw):
        seen.append(kw["json"]["date"])
        return (code, body, {}) if len(seen) == 3 else (200, {}, {})
    monkeypatch.setattr(us, "_call", fake)
    ok, line = us.run_batch()
    assert not ok and len(seen) == 3                                     # 넷째 날짜부터는 부르지 않는다
    assert "2일 합계 보냄" in line and "못 보낸 날 29일" in line
    assert f"{seen[2]}부터 29일은 보내지 않고 멈췄다(다음 보내기가 다시 보낸다)" in line and said in line


def test_첫_날짜에서_닿지_않으면_한_번만_부른다(armed, monkeypatch):
    n = []
    monkeypatch.setattr(us, "_call", lambda m, p, **kw: (n.append(1), (0, {"message": "refused"}, {}))[1])
    ok, line = us.run_batch()
    assert not ok and n == [1] and "0일 합계 보냄" in line and "31일은 보내지 않고 멈췄다" in line


def test_멈춘_뒤에도_받기_캐시가_빈다(armed, monkeypatch):
    monkeypatch.setattr(us, "_call", lambda m, p, **kw: (200, {}, {}))
    us.fetch("2026-12-01", "2026-12-08", "2026-12-15")
    assert us._CACHE
    monkeypatch.setattr(us, "_call", lambda m, p, **kw: (0, {"message": "refused"}, {}))
    assert us.run_batch()[0] is False
    assert not us._CACHE


def test_행이_상한을_넘는_날짜는_보내지_않고_실패로_적고_나머지는_보낸다(armed, monkeypatch):
    sent = []
    big = {"2026-12-01": [{}] * (us.MAX_ROWS + 1), "2026-12-02": [], "2026-12-03": []}
    monkeypatch.setattr(us, "collect", lambda book: big)
    monkeypatch.setattr(us, "_call", lambda m, p, **kw: (sent.append(kw["json"]["date"]), (200, {}, {}))[1])
    ok, line = us.run_batch()
    assert not ok and sent == ["2026-12-02", "2026-12-03"]
    assert "2026-12-01" in line and "상한" in line and "2일 합계 보냄" in line


@pytest.mark.parametrize("code, body, want", [
    (0, {"message": "refused"}, "닿지 못했다(refused)"),
    (404, {}, "아직 사용량을 받지 않는 판"),
    (401, {}, "연결 토큰"),
    (426, {}, "판이 낮아"),
    (500, {"error": "boom", "message": "터짐"}, "답 500 boom: 터짐"),
])
def test_why(code, body, want):
    assert want in us.why(code, body)


def test_why_는_본문이_사전이_아니어도_던지지_않는다():
    assert "답 502" in us.why(502, b"<html>")


def test_fetch_는_같은_기간을_60초_안에_다시_부르지_않는다(calls, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(us.time, "monotonic", lambda: clock[0])
    assert us.fetch("2026-12-01", "2026-12-08", "2026-12-15")[0] == 200
    us.fetch("2026-12-01", "2026-12-08", "2026-12-15")
    assert len(calls) == 1 and calls[0][2]["timeout"] == us.FETCH_TIMEOUT
    clock[0] += us.CACHE_S + 1
    us.fetch("2026-12-01", "2026-12-08", "2026-12-15")
    assert len(calls) == 2
    us.fetch("2026-12-02", "2026-12-08", "2026-12-15")
    assert len(calls) == 3


def test_fetch_는_실패_답을_담지_않는다(monkeypatch):
    n = []
    monkeypatch.setattr(us, "_call", lambda *a, **k: (n.append(1), (403, {"error": "usage_hidden"}, {}))[1])
    us._clear_cache()
    assert us.fetch("a", "b", "c")[0] == 403 and us.fetch("a", "b", "c")[0] == 403
    assert len(n) == 2


def test_clear_와_run_batch_성공_뒤_캐시가_빈다(armed, calls):
    us.fetch("2026-12-01", "2026-12-08", "2026-12-15")
    assert us._CACHE
    ok, line = us.run_batch()
    assert ok, line
    assert not us._CACHE
    us.fetch("2026-12-01", "2026-12-08", "2026-12-15")
    ok, line = us.clear()
    assert ok and "3줄" in line and not us._CACHE
    assert calls[-1][:2] == ("POST", "/usage/clear")


def test_clear_는_닫힌_까닭을_그대로_낸다(conn, calls, tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, url=None)
    ok, line = us.clear()
    assert not ok and "잇지 않은" in line and calls == []


# ── summarize ──────────────────────────────────────────────────────────

COLS = ["login", "date", "model", "sub", "repo", "issue", "acct", "inp", "cw", "cr", "out", "usd", "n", "lost"]
THIS, BEFORE = ("2026-12-08", "2026-12-15"), ("2026-12-01", "2026-12-08")


def _r(login, date, usd=1.0, *, model="claude-opus-4-8", sub=0, repo="edge", issue=None, tok=1000, lost=0):
    return [login, date, model, sub, repo, issue, "", tok, 0, 0, 0, usd, 1, lost]


def _body(rows, people, vis="senders", me="na"):
    return {"visibility": vis, "me": me, "team": len(people), "counted": 2, "counted_before": 1, "cols": COLS,
            "rows": rows, "people": [{"login": k, "name": n, "state": s, "last": "2026-12-14"} for k, n, s in people]}


def test_summarize_사람은_이름순이고_me_가_선다():
    body = _body([], [("c", "다", "sent"), ("a", "가", "sent"), ("b", "나", "none")], me="b")
    team = us.summarize(body, THIS, BEFORE)
    assert [p.name for p in team.people] == ["가", "나", "다"]
    assert [p.me for p in team.people] == [False, True, False]


def test_summarize_행_없는_사람은_now_None_앞_기간만이면_before_만_찬다():
    rows = [_r("a", "2026-12-10", 4.0), _r("b", "2026-12-03", 2.0)]
    team = us.summarize(_body(rows, [("a", "가", "sent"), ("b", "나", "stopped"), ("c", "다", "none")]), THIS, BEFORE)
    a, b, c = team.people
    assert a.now.usd == 4.0 and a.before is None
    assert b.now is None and b.before.usd == 2.0
    assert c.now is None and c.before is None


def test_summarize_개인_저장소도_저장소_목록에_든다():
    rows = [_r("a", "2026-12-10", 4.0, repo="edge"), _r("a", "2026-12-10", 1.0, repo="")]
    team = us.summarize(_body(rows, [("a", "가", "sent")]), THIS, BEFORE)
    assert {k for k, _ in team.repos} == {"edge", ""}


def test_summarize_0_표지_행은_now_0_이고_목록에는_안_든다():
    rows = [_r("a", "2026-12-10", 0.0, model="", repo="", tok=0)]
    team = us.summarize(_body(rows, [("a", "가", "sent")]), THIS, BEFORE)
    assert team.people[0].now.usd == 0.0
    assert team.repos == [] and team.issues == [] and team.models == []


def test_summarize_단가_모름은_합계_at_least_와_unpriced_tok():
    rows = [_r("a", "2026-12-10", 3.0), _r("a", "2026-12-10", None, model="x-y", tok=500, repo="edge", issue=7)]
    t = us.summarize(_body(rows, [("a", "가", "sent")]), THIS, BEFORE).total
    assert t.usd == 3.0 and t.at_least and t.unpriced_tok == 500


def test_summarize_이슈가_없는_행은_팀_이슈_목록에_없고_사람마다_top_은_셋까지():
    rows = [_r("a", "2026-12-10", 1.0, issue=None)] + [_r("a", "2026-12-10", float(i), issue=100 + i) for i in range(1, 6)]
    team = us.summarize(_body(rows, [("a", "가", "sent")]), THIS, BEFORE)
    assert None not in [k for k, _ in team.issues] and len(team.issues) == 5
    assert [k for k, _ in team.people[0].top] == [105, 104, 103]


def test_summarize_합계만_본문은_people_이_빈다():
    rows = [_r("", "2026-12-10", 5.0)]
    team = us.summarize(_body(rows, [], vis="totals"), THIS, BEFORE)
    assert team.people == [] and team.total.usd == 5.0 and team.visibility == "totals"


def test_summarize_이슈_목록은_열_줄까지():
    rows = [_r("a", "2026-12-10", float(i), issue=100 + i) for i in range(1, 15)]
    assert len(us.summarize(_body(rows, [("a", "가", "sent")]), THIS, BEFORE).issues) == us.TOP_ISSUES


# ── 기간을 다 보내지 않은 사람(설계서 6.3 「모르는 값은 0 이 아니다」) ──────────────────────
# THIS 는 12-08 ~ 12-15 앞, BEFORE 는 12-01 ~ 12-08 앞. 끝 날이 12-13(= 12-15 − SLACK_DAYS) 이후면 끝을 덮었다.

def _span(body, **spans):
    for p in body["people"]:
        p["first_day"], p["last_day"] = spans.get(p["login"], ("", ""))
    return body


def test_summarize_이번_기간_앞쪽이_빈_사람은_이상과_보낸_날_수():
    rows = [_r("a", "2026-12-10", 4.0), _r("b", "2026-12-10", 2.0), _r("b", "2026-12-03", 1.0)]
    body = _span(_body(rows, [("a", "가", "sent"), ("b", "나", "sent")]),
                 a=("2026-12-10", "2026-12-14"), b=("2026-12-01", "2026-12-14"))
    team = us.summarize(body, THIS, BEFORE)
    a, b = team.people
    assert a.now.usd == 4.0 and a.now.at_least and a.covered == 5          # 12-10 ~ 12-14
    assert b.now.at_least is False and b.covered is None and b.before.at_least is False and b.covered_before is None
    assert team.partial == 1 and team.total.at_least and team.total.usd == 6.0


def test_summarize_끝이_비면_이상이고_어제까지면_덮었다():
    rows = [_r("a", "2026-12-10", 4.0), _r("b", "2026-12-10", 2.0)]
    body = _span(_body(rows, [("a", "가", "stopped"), ("b", "나", "sent")]),
                 a=("2026-12-01", "2026-12-12"), b=("2026-12-01", "2026-12-13"))
    team = us.summarize(body, THIS, BEFORE)
    a, b = team.people
    assert a.now.at_least and a.covered == 5                               # 12-08 ~ 12-12
    assert b.covered is None and not b.now.at_least and team.partial == 1


def test_summarize_앞_기간_견줌도_다_덮지_못하면_이상():
    rows = [_r("a", "2026-12-10", 4.0), _r("a", "2026-12-06", 3.0)]
    body = _span(_body(rows, [("a", "가", "sent")]), a=("2026-12-05", "2026-12-14"))
    a = us.summarize(body, THIS, BEFORE).people[0]
    assert a.now.at_least is False and a.before.at_least and a.covered_before == 3


def test_summarize_옛_서버_본문은_덮었는지_모른다고_두고_이상을_지어내지_않는다():
    rows = [_r("a", "2026-12-14", 4.0), _r("", "2026-12-14", 2.0)]
    old = _body(rows[:1], [("a", "가", "sent")])                           # first_day·last_day·partial 이 없는 본문
    team = us.summarize(old, THIS, BEFORE)
    assert team.partial == 0 and team.total.at_least is False and team.people[0].covered is None
    old_totals = _body(rows[1:], [], vis="totals")
    team = us.summarize(old_totals, THIS, BEFORE)
    assert team.partial == 0 and team.total.at_least is False


def test_summarize_합계만은_서버의_partial_로_합계에_이상():
    body = _body([_r("", "2026-12-14", 2.0)], [], vis="totals")
    body["partial"] = 2
    team = us.summarize(body, THIS, BEFORE)
    assert team.partial == 2 and team.total.at_least and team.total.usd == 2.0
