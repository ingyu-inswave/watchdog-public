"""팀 콘솔 P4 Task 4 — 세션 토큰·서비스 토큰과 요청 판정(이슈 #1159).

`sesstoken` 모듈 단독 계약(발급·수명·맥박·issue-close·서비스 토큰)과 `auth` 의 판정 갈래(`via="session"`·
`"service"`, `path_allowed`, `header_ok`)를 잰다. 콘솔 진입 배선은 Task 5 가 잰다.
"""
import os
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import sesstoken
import tracker

SHARED = "shared-token-for-tests"
T0 = 1_800_000_000.0          # 고정 시각(에포크 초)
MIN = 60
DAY = 86400


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "wd" / "service-token"))
    c = tracker.connect(str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: SHARED)
    yield c
    c.close()
    auth.clear()


@pytest.fixture
def team(conn, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    return conn


def _hdr(token=None, cookie=None):
    h = {}
    if token is not None:
        h["X-Watchdog-Token"] = token
    if cookie is not None:
        h["Cookie"] = f"{auth.COOKIE}={cookie}"
    return h


def _issue(conn, *, uid, eid="laptop", work_id=1, issue_id=7, now=T0):
    return sesstoken.issue(conn, work_id=work_id, issue_id=issue_id, user_id=uid, executor_id=eid, now=now)


# ── sesstoken: 발급·수명 ────────────────────────────────────────────────────

def test_issue_stores_hash_only(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid)
    assert tok.startswith(sesstoken.PREFIX) and len(tok) > len(sesstoken.PREFIX) + 30
    rows = team.execute("SELECT * FROM session_token").fetchall()
    assert len(rows) == 1
    dump = " ".join(str(v) for r in rows for v in tuple(r))
    assert tok not in dump and tok.removeprefix(sesstoken.PREFIX) not in dump
    assert rows[0]["hash"] == sesstoken._hash(tok) and len(rows[0]["hash"]) == 64
    assert (rows[0]["work_id"], rows[0]["issue_id"], rows[0]["user_id"], rows[0]["executor_id"],
            rows[0]["id8"], rows[0]["dies_at"], rows[0]["revoked"]) == (1, 7, uid, "laptop", "", "", 0)
    assert _issue(team, uid=uid) != tok                    # 매번 새 무작위


def test_lookup_rejects_bad_tokens(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid)
    got = sesstoken.lookup(team, tok, now=T0 + 1)
    assert got is not None and (got["user_id"], got["issue_id"], got["executor_id"]) == (uid, 7, "laptop")
    for bad in ("", sesstoken.PREFIX, tok + "x", "wde_" + tok[4:], None):
        assert sesstoken.lookup(team, bad, now=T0 + 1) is None, bad
    team.execute("UPDATE session_token SET revoked=1")
    assert sesstoken.lookup(team, tok, now=T0 + 1) is None


def test_lifetime(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid)
    sesstoken.bind_id8(team, 1, "abcd1234")
    assert sesstoken.lookup(team, tok, now=T0 + 7 * DAY - 1) is not None
    assert sesstoken.lookup(team, tok, now=T0 + 7 * DAY) is None          # 발급 7일 뒤

    # 맥박에서 빠진 지 9분이면 살고 11분이면 죽는다
    gone = T0 + 100
    sesstoken.mark_live(team, set(), "laptop", now=gone)
    assert sesstoken.lookup(team, tok, now=gone + 9 * MIN) is not None
    assert sesstoken.lookup(team, tok, now=gone + 11 * MIN) is None

    # 그 사이 다시 live 로 보고되면 dies_at 이 풀린다
    tok2 = _issue(team, uid=uid, work_id=2)
    sesstoken.bind_id8(team, 2, "beef0002")
    sesstoken.mark_live(team, set(), "laptop", now=gone)
    sesstoken.mark_live(team, {"beef0002"}, "laptop", now=gone + 5 * MIN)
    row = team.execute("SELECT dies_at FROM session_token WHERE work_id=2").fetchone()
    assert row["dies_at"] == ""
    assert sesstoken.lookup(team, tok2, now=gone + 30 * MIN) is not None


def test_mark_live_keeps_dead_tokens_dead_and_other_executors_alone(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid, work_id=1)
    sesstoken.bind_id8(team, 1, "aaaa0001")
    other = _issue(team, uid=uid, work_id=2, eid="desk")
    sesstoken.bind_id8(team, 2, "bbbb0002")
    sesstoken.mark_live(team, set(), "laptop", now=T0)                    # laptop 맥박에서 aaaa0001 이 빠졌다
    assert team.execute("SELECT dies_at FROM session_token WHERE work_id=2").fetchone()["dies_at"] == ""
    sesstoken.mark_live(team, {"aaaa0001"}, "laptop", now=T0 + 11 * MIN)  # 이미 죽은 뒤 다시 보여도
    assert sesstoken.lookup(team, tok, now=T0 + 12 * MIN) is None
    sesstoken.mark_live(team, {"bbbb0002"}, "laptop", now=T0)             # 남의 실행기는 desk 것을 못 건드린다
    sesstoken.mark_live(team, set(), "laptop", now=T0)
    assert sesstoken.lookup(team, other, now=T0 + 20 * MIN) is not None


def test_token_survives_executor_offline(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid)
    sesstoken.bind_id8(team, 1, "abcd1234")
    sesstoken.mark_live(team, {"abcd1234"}, "laptop", now=T0 + 15)
    # 실행기가 꺼졌다 — 맥박이 안 오니 mark_live 도 안 불린다. 꺼짐은 「사라짐」이 아니다.
    assert team.execute("SELECT dies_at FROM session_token").fetchone()["dies_at"] == ""
    assert sesstoken.lookup(team, tok, now=T0 + 3 * DAY) is not None


def test_closing_grace(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid, issue_id=7)
    keep = _issue(team, uid=uid, work_id=2, issue_id=8)
    sesstoken.bind_id8(team, 1, "abcd1234")
    sesstoken.closing(team, 7, now=T0 + 100)
    assert sesstoken.lookup(team, tok, now=T0 + 100 + 9 * MIN) is not None
    assert sesstoken.lookup(team, tok, now=T0 + 100 + 11 * MIN) is None
    assert sesstoken.lookup(team, keep, now=T0 + 100 + 11 * MIN) is not None


def test_closing_is_not_undone_by_a_live_beat(team):
    """issue-close 뒤에도 세션은 잠시 살아 맥박에 보인다 — 그 맥박이 닫힘의 10분을 풀면 안 된다."""
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid, issue_id=7)
    sesstoken.bind_id8(team, 1, "abcd1234")
    sesstoken.closing(team, 7, now=T0)
    sesstoken.mark_live(team, {"abcd1234"}, "laptop", now=T0 + 5 * MIN)
    assert sesstoken.lookup(team, tok, now=T0 + 9 * MIN) is not None
    assert sesstoken.lookup(team, tok, now=T0 + 11 * MIN) is None


def test_closing_never_extends_an_earlier_death(team):
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid, issue_id=7)
    sesstoken.bind_id8(team, 1, "abcd1234")
    sesstoken.mark_live(team, set(), "laptop", now=T0)                    # T0+10분에 죽는다
    sesstoken.closing(team, 7, now=T0 + 5 * MIN)                          # 늦은 닫힘이 수명을 늘리지 않는다
    assert sesstoken.lookup(team, tok, now=T0 + 11 * MIN) is None


def test_closing_and_drop_use_grace_sec(team, monkeypatch):
    """유예는 `GRACE_SEC` 하나를 쓴다 — 끝에서 끝 시험이 env 로 줄이는 값(`WATCHDOG_SESSION_TOKEN_GRACE_SEC`)."""
    monkeypatch.setattr(sesstoken, "GRACE_SEC", 5)
    uid = people.add(team, "alice")
    tok = _issue(team, uid=uid, issue_id=7)
    gone = _issue(team, uid=uid, work_id=2, issue_id=8)
    sesstoken.bind_id8(team, 1, "abcd1234")
    sesstoken.bind_id8(team, 2, "beef5678")
    sesstoken.closing(team, 7, now=T0)
    sesstoken.mark_live(team, {"abcd1234"}, "laptop", now=T0)              # beef5678 은 맥박에서 빠졌다
    assert sesstoken.lookup(team, tok, now=T0 + 4) is not None
    assert sesstoken.lookup(team, tok, now=T0 + 6) is None
    assert sesstoken.lookup(team, gone, now=T0 + 6) is None


# ── 서비스 토큰 ─────────────────────────────────────────────────────────────

def test_service_token_file(conn):
    path = sesstoken.SERVICE_TOKEN_PATH
    assert sesstoken.service_token() == ""
    assert not os.path.exists(path)
    tok = sesstoken.service_token(create=True)
    assert tok.startswith(sesstoken.SERVICE_PREFIX) and len(tok) > len(sesstoken.SERVICE_PREFIX) + 30
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert sesstoken.service_token() == tok
    assert sesstoken.service_token(create=True) == tok                    # 있으면 그대로


def test_service_token_path_is_isolated_without_any_fixture(tmp_path):
    """뿌리 conftest 가 테스트마다 서비스 토큰 자리를 임시 경로로 돌린다(이슈 #1159 Task 14 D2) — 팀 모드 `console.main()`
    을 부르는 시험이 제 fixture 없이도 진짜 `~/.watchdog/service-token` 을 만들지 않게."""
    real = os.path.expanduser("~/.watchdog/service-token")
    assert sesstoken.SERVICE_TOKEN_PATH != real
    assert sesstoken.SERVICE_TOKEN_PATH.startswith(str(tmp_path) + os.sep)


# ── auth: 세션·서비스 주체 ──────────────────────────────────────────────────

def _live_issue(conn, uid, **kw):
    """실제 실행기 행(주인 `uid`)에 묶인 토큰 — auth 는 그 실행기가 살아 있어야 토큰을 연다."""
    eid, _ = people.executor_new(conn, uid, "laptop")
    return _issue(conn, uid=uid, eid=eid, now=auth._now(), **kw), eid


def test_session_token_resolves_to_requester(team):
    uid = people.add(team, "alice")
    tok, eid = _live_issue(team, uid, issue_id=7)
    sesstoken.bind_id8(team, 1, "abcd1234")
    p = auth.resolve(_hdr(tok), conn=team)
    assert (p.user_id, p.role, p.via, p.executor_id, p.issue_id, p.id8, p.csrf) == \
        (uid, "member", "session", eid, 7, "abcd1234", "")
    team.execute("UPDATE session_token SET revoked=1")
    assert auth.resolve(_hdr(tok), conn=team) == auth.ANON


def test_session_token_dies_with_requester(team):
    uid = people.add(team, "alice")
    tok, _ = _live_issue(team, uid)
    people.set_disabled(team, uid, True)
    assert auth.resolve(_hdr(tok), conn=team) == auth.ANON


def test_session_token_dies_with_revoked_executor(team):
    """실행기 폐기는 새어 나간 머신을 끊는 스위치다 — 그 실행기의 세션 토큰도 다음 요청부터 ANON/거절."""
    uid = people.add(team, "alice")
    tok, eid = _live_issue(team, uid)
    assert auth.resolve(_hdr(tok), conn=team).via == "session"
    people.executor_revoke(team, eid, by=uid)
    assert auth.resolve(_hdr(tok), conn=team) == auth.ANON
    assert auth.header_ok(_hdr(tok), conn=team) is False


def test_session_token_dies_with_missing_or_ownerless_executor(team):
    uid, owner = people.add(team, "alice"), people.add(team, "bob")
    ghost = _issue(team, uid=uid, eid="no-such-executor", now=auth._now())
    assert auth.resolve(_hdr(ghost), conn=team) == auth.ANON
    eid, _ = people.executor_new(team, owner, "desk")
    tok = _issue(team, uid=uid, work_id=2, eid=eid, now=auth._now())
    assert auth.resolve(_hdr(tok), conn=team).via == "session"
    people.set_disabled(team, owner, True)                                 # 실행기 주인이 꺼졌다
    assert auth.resolve(_hdr(tok), conn=team) == auth.ANON


def test_issue_with_non_person_requester(team):
    """`requested_by` 가 사람 id 가 아닌 출처 글이어도 발급은 실패하지 않고, 그 토큰은 아무도 아니다."""
    uid = people.add(team, "alice")
    eid, _ = people.executor_new(team, uid, "laptop")
    for n, src in enumerate(("merge-queue", "batch:nightly", "cli:repo", "", None, " 12x"), start=1):
        tok = sesstoken.issue(team, work_id=n, issue_id=7, user_id=src, executor_id=eid, now=auth._now())
        row = team.execute("SELECT user_id FROM session_token WHERE work_id=?", (n,)).fetchone()
        assert row["user_id"] is None, src
        assert auth.resolve(_hdr(tok), conn=team) == auth.ANON, src
    tok = sesstoken.issue(team, work_id=99, issue_id=7, user_id=str(uid), executor_id=eid, now=auth._now())
    assert team.execute("SELECT user_id FROM session_token WHERE work_id=99").fetchone()["user_id"] == uid
    assert auth.resolve(_hdr(tok), conn=team).user_id == uid


def test_session_token_capped_at_member(team):
    boss = people.add(team, "boss", role="admin")
    tok, _ = _live_issue(team, boss)
    p = auth.resolve(_hdr(tok), conn=team)
    assert p.user_id == boss and p.role == "member" and p.via == "session"
    auth.bind(p)
    try:
        auth.require("view")
        with pytest.raises(auth.Forbidden):
            auth.require("people.admin")
    finally:
        auth.clear()


def test_service_token_resolves_to_claude_row(team):
    tok = sesstoken.service_token(create=True)
    claude = people.claude_user(team)["id"]
    p = auth.resolve(_hdr(tok), conn=team)
    assert (p.user_id, p.role, p.via) == (claude, "member", "service")
    assert auth.resolve(_hdr(tok + "x"), conn=team) == auth.ANON
    assert auth.resolve(_hdr(sesstoken.SERVICE_PREFIX), conn=team) == auth.ANON


def test_service_token_missing_file_opens_nothing(team):
    assert sesstoken.service_token() == ""
    assert auth.resolve(_hdr(sesstoken.SERVICE_PREFIX), conn=team) == auth.ANON
    assert auth.resolve(_hdr(""), conn=team) == auth.ANON


# ── auth: 닿는 경로 ─────────────────────────────────────────────────────────

def _p(via, **kw):
    return auth.Principal(5, "member", via, **kw)


def test_session_token_cannot_reach_executor_api():
    p = _p("session", executor_id="laptop", issue_id=7, id8="abcd1234")
    assert auth.path_allowed(p, "/api/executor/work") is False
    assert auth.path_allowed(p, "/api/executor/beat") is False
    assert auth.path_allowed(p, "/api/issues/7/log") is True
    assert auth.path_allowed(p, "/api/notify") is True
    for via in ("cookie", "none", "shared"):                              # 실행기 끝점은 실행기만
        assert auth.path_allowed(_p(via), "/api/executor/hello") is False, via
        assert auth.path_allowed(_p(via), "/issues") is True, via


def test_executor_token_only_executor_paths():
    p = _p("executor", executor_id="laptop")
    assert auth.path_allowed(p, "/api/executor/beat") is True
    assert auth.path_allowed(p, "/api/executor/work/12") is True
    for path in ("/issues", "/api/notify", "/api/executor", "/api/executorx/beat", "/",
                 "/api/executor/../issues", "/api/executor/%2e%2e/issues"):
        assert auth.path_allowed(p, path) is False, path


def test_service_token_only_coord():
    p = _p("service")
    assert auth.path_allowed(p, "/api/coord/deliver") is True
    for path in ("/issues", "/api/notify", "/api/executor/beat", "/api/coord", "/api/coord/../notify"):
        assert auth.path_allowed(p, path) is False, path


def test_header_ok_session_and_service(team):
    uid = people.add(team, "alice")
    stok, _ = _live_issue(team, uid)
    vtok = sesstoken.service_token(create=True)
    assert auth.header_ok(_hdr(stok), conn=team) is True
    assert auth.header_ok(_hdr(vtok), conn=team) is True
    # 쿠키 없는 CSRF 값·공유 토큰은 거절
    _cookie, csrf = auth.login_start(team, uid, ip="", ua="")
    assert auth.header_ok(_hdr(csrf), conn=team) is False
    assert auth.header_ok(_hdr(SHARED), conn=team) is False
    assert auth.header_ok(_hdr(stok + "x"), conn=team) is False


def test_personal_mode_ignores_session_tokens(conn):
    uid = people.personal_user(conn)["id"]
    tok = _issue(conn, uid=uid, now=auth._now())
    vtok = sesstoken.service_token(create=True)
    me = people.personal_user(conn)["id"]
    for t in (tok, vtok):
        p = auth.resolve(_hdr(t), conn=conn)
        assert (p.user_id, p.role, p.via) == (me, "admin", "none")
        assert auth.header_ok(_hdr(t), conn=conn) is False
    assert auth.header_ok(_hdr(SHARED), conn=conn) is True
