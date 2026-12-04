"""팀 콘솔 P5 Task 3 — 머지 큐 권한 8.1(이슈 #1161, 하위 설계 4 의 8.1).

- `people.PERMS` 의 두 동작: `merge.own`(멤버 — 자기 개인 큐·자기 제출), `team_merge.admin`(관리자 — 팀 큐).
- 대상 검사 둘: `can_personal_queue`(누구 실행기의 큐인가), `can_cancel_submission`(누구 제출인가).
- 진입 검사: 개인 모드는 `/merge/auto`·`/merge/resume` 이 지금처럼 `merge.halt` 이고, 팀 모드만 `merge.own` +
  대상 실행기의 `can_personal_queue` 로 간다.
- 실행기 토큰은 `/api/merge/submissions`(올리기)와 그 아래만 닿는다. 지금 있는 `/api/merge/<id>` 는 못 읽는다.
"""
import hashlib
import json
import os
import pathlib
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import merge_queue
import people
import tracker
from helpers import LiveConsole

TOKEN = "merge-perms-shared-token"
FORM_CT = "application/x-www-form-urlencoded"
SENTINEL = "SENTINEL-HANDLER-RAN"


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _who(uid, role, via="cookie", executor_id=""):
    return auth.Principal(uid, role, via, executor_id=executor_id)


def _sub(conn, by, executor, state="waiting"):
    sid = tracker.sub_insert(conn, repo="r", base="develop", requested_by=by, executor=executor,
                             trigger="manual", head_sha="h", src_origin_sha="o", commits=1, requests=[],
                             bundle="", state=state)
    return tracker.sub_get(conn, sid)


@pytest.fixture
def cast(conn, team):
    """관리자 ada, 멤버 mia·bob, 실행기는 셋 다 하나씩."""
    ada = people.add(conn, "ada", role="admin")
    mia = people.add(conn, "mia")
    bob = people.add(conn, "bob")
    ex = {name: people.executor_get(conn, people.executor_new(conn, uid, f"{name}-pc")[0])
          for name, uid in (("ada", ada), ("mia", mia), ("bob", bob))}
    return {"ada": ada, "mia": mia, "bob": bob, "ex": ex}


# ── 권한 표 ─────────────────────────────────────────────────────────────────

def test_perms_rows():
    assert people.PERMS["merge.own"] == "member"
    assert people.PERMS["team_merge.admin"] == "admin"


def test_member_cannot_halt_team_queue(cast):
    """팀 큐 동작(`team_merge.admin`)은 관리자만 — 멤버도, 멤버 상한인 세션 토큰도 안 된다."""
    mia, ada = cast["mia"], cast["ada"]
    assert people.can(_who(mia, "member"), "team_merge.admin") is False
    assert people.can(_who(mia, "member", "session", cast["ex"]["mia"]["id"]), "team_merge.admin") is False
    assert people.can(_who(ada, "admin"), "team_merge.admin") is True
    assert people.can(_who(mia, "member"), "merge.own") is True


# ── 개인 큐 대상 검사 ────────────────────────────────────────────────────────

def test_owner_unhalts_own_queue(cast):
    mine = cast["ex"]["mia"]
    for action in sorted(people.PERSONAL_QUEUE_ACTIONS):
        assert people.can_personal_queue(_who(cast["mia"], "member"), mine, action) is True, action
    assert people.can_personal_queue(_who(cast["ada"], "admin"), cast["ex"]["ada"], "unhalt") is True


def test_admin_can_halt_others_personal_queue(cast):
    assert people.can_personal_queue(_who(cast["ada"], "admin"), cast["ex"]["mia"], "halt") is True
    # 멤버는 남의 큐를 못 세운다
    assert people.can_personal_queue(_who(cast["bob"], "member"), cast["ex"]["mia"], "halt") is False


def test_admin_cannot_unhalt_others_personal_queue(cast):
    """관리자가 남의 큐에 할 수 있는 것은 정지 하나다 — 푸는 것과 나머지는 주인 몫."""
    admin, theirs = _who(cast["ada"], "admin"), cast["ex"]["mia"]
    others = people.PERSONAL_QUEUE_ACTIONS - {"halt"}
    assert others == {"request", "cancel", "retry", "dismiss", "unhalt", "auto", "uncertain_clear",
                      "submit", "submit_cancel"}
    for action in sorted(others):
        assert people.can_personal_queue(admin, theirs, action) is False, action


def test_session_token_can_submit_own_executor_only(cast):
    mine = cast["ex"]["mia"]
    sess = _who(cast["mia"], "member", "session", mine["id"])
    assert people.can_personal_queue(sess, mine, "submit") is True
    assert people.can_personal_queue(sess, mine, "request") is True
    # 다른 실행기 — 남의 것도, 같은 주인의 다른 실행기도 아니다
    assert people.can_personal_queue(sess, cast["ex"]["bob"], "submit") is False
    assert people.can_personal_queue(sess, cast["ex"]["bob"], "request") is False
    # 세션은 요청과 지금 제출까지 — 정지 해제·자동 승인·취소는 주인이 직접
    for action in sorted(people.PERSONAL_QUEUE_ACTIONS - people.SESSION_QUEUE_ACTIONS):
        assert people.can_personal_queue(sess, mine, action) is False, action


def test_session_token_other_executor_of_same_owner(conn, cast):
    """세션을 띄운 실행기가 아니면 같은 주인의 다른 실행기라도 안 된다."""
    second = people.executor_get(conn, people.executor_new(conn, cast["mia"], "mia-laptop")[0])
    sess = _who(cast["mia"], "member", "session", cast["ex"]["mia"]["id"])
    assert people.can_personal_queue(sess, second, "submit") is False
    assert people.can_personal_queue(_who(cast["mia"], "member"), second, "submit") is True


def test_executor_and_service_tokens_take_no_queue_action(cast):
    mine = cast["ex"]["mia"]
    for via in ("executor", "service", "none"):
        p = _who(cast["mia"] if via != "none" else None, "member" if via != "none" else "", via, mine["id"])
        for action in sorted(people.PERSONAL_QUEUE_ACTIONS):
            assert people.can_personal_queue(p, mine, action) is False, (via, action)


def test_revoked_executor_takes_no_new_work(conn, cast):
    people.executor_revoke(conn, cast["ex"]["mia"]["id"], by=cast["mia"])
    gone = people.executor_get(conn, cast["ex"]["mia"]["id"])
    owner = _who(cast["mia"], "member")
    assert people.can_personal_queue(owner, gone, "request") is False
    assert people.can_personal_queue(owner, gone, "submit") is False
    assert people.can_personal_queue(owner, gone, "cancel") is True          # 남은 요청은 치울 수 있다
    assert people.can_personal_queue(owner, None, "halt") is False


def test_unknown_action_is_keyerror_in_both_modes(conn, monkeypatch):
    with pytest.raises(KeyError):
        people.can_personal_queue(_who(1, "admin"), None, "resume")
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    with pytest.raises(KeyError):
        people.can_personal_queue(_who(1, "admin"), None, "resume")


def test_personal_mode_is_always_allowed(conn):
    me = people.personal_user(conn)
    assert people.can_personal_queue(_who(me["id"], "admin", "shared"), None, "unhalt") is True
    assert people.can_cancel_submission(_who(me["id"], "admin", "shared"), None) is True


# ── 제출 취소 ────────────────────────────────────────────────────────────────

def test_member_cancels_own_submission_not_others(conn, cast):
    mine = _sub(conn, cast["mia"], cast["ex"]["mia"]["id"])
    theirs = _sub(conn, cast["bob"], cast["ex"]["bob"]["id"])
    mia = _who(cast["mia"], "member")
    assert people.can_cancel_submission(mia, mine) is True
    assert people.can_cancel_submission(mia, theirs) is False
    assert people.can_cancel_submission(_who(cast["ada"], "admin"), theirs) is True     # 관리자는 남의 것도
    # 착지 전만 — 끝난 제출은 아무도 취소하지 않는다
    for state in ("landed", "failed", "canceled"):
        done = _sub(conn, cast["mia"], cast["ex"]["mia"]["id"], state=state)
        assert people.can_cancel_submission(mia, done) is False, state
        assert people.can_cancel_submission(_who(cast["ada"], "admin"), done) is False, state
    for state in tracker.SUB_OPEN_STATES:
        assert people.can_cancel_submission(mia, _sub(conn, cast["mia"], "x", state=state)) is True, state
    # 세션 토큰은 요청과 지금 제출까지 — 취소는 사람이 한다
    sess = _who(cast["mia"], "member", "session", cast["ex"]["mia"]["id"])
    assert people.can_cancel_submission(sess, mine) is False


# ── 진입 검사(post_perm) ─────────────────────────────────────────────────────

# 개인 골든(`fixtures/route_golden.json`)의 `/merge/*` 줄 — 이 해시가 바뀌면 개인 모드 응답이 바뀐 것이다.
_GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "route_golden.json"
_MERGE_ROWS_SHA = "f9ab27c88abf8a1a4cdeb3dea0ca4eef4b7d8775dbd21fad68af4ed860b1fdfa"   # 47줄, Task 3 착수 때 값


def _merge_rows():
    cases = json.loads(_GOLDEN.read_text())["cases"]
    rows = {k: v for k, v in cases.items() if k.split(" ", 2)[1].startswith(("/merge", "/api/merge"))}
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest(), len(rows)


def test_personal_mode_merge_routes_unchanged(monkeypatch):
    """개인 모드는 지금 매핑 그대로(`merge.halt`), 팀 모드만 `merge.own` 으로 내려 대상 검사로 간다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert console.post_perm("/merge/auto") == "merge.halt"
    assert console.post_perm("/merge/resume") == "merge.halt"
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert console.post_perm("/merge/auto") == "merge.own"
    assert console.post_perm("/merge/resume") == "merge.own"
    assert console.post_perm("/merge/push") == ""                      # 이웃은 그대로
    sha, n = _merge_rows()
    assert n > 0 and sha == _MERGE_ROWS_SHA, (n, sha)


# ── 실행기 토큰의 경로 ───────────────────────────────────────────────────────

def test_executor_path_allows_submissions_upload_and_below():
    ex = _who(1, "member", "executor", "e1")
    assert auth.path_allowed(ex, "/api/merge/submissions") is True              # 올리기(끝 슬래시 없음, F1)
    assert auth.path_allowed(ex, "/api/merge/submissions?executor=e1&repo=r") is True
    assert auth.path_allowed(ex, "/api/merge/submissions/3/m") is True
    for bad in ("/api/merge", "/api/merge/", "/api/merge/1", "/api/merge/submissionsx",
                "/api/merge/submissions/../1", "/api/merge/submissions/%2e%2e/1", "/api/merge/state"):
        assert auth.path_allowed(ex, bad) is False, bad
    assert auth.path_allowed(ex, "/api/executor/poll") is True                  # 실행기 끝점은 그대로
    assert auth.path_allowed(_who(1, "member", "cookie"), "/api/merge/1") is True


# ── 실제 콘솔(팀 모드) ──────────────────────────────────────────────────────

@pytest.fixture
def team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("merge perms: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"merge perms: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    c = tracker.connect()
    c.close()
    with lc:
        yield lc


@pytest.fixture
def handlers(monkeypatch):
    ran = []

    def _stub(name):
        def fn(*a, **kw):
            ran.append(name)
            return 200, SENTINEL, ""
        return fn
    monkeypatch.setattr(merge_queue, "handle_auto_toggle", _stub("auto"))
    monkeypatch.setattr(merge_queue, "handle_resume", _stub("resume"))
    return ran


def _person(login, role="member", *, executor=None):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        eid = ""
        if executor:
            eid = people.executor_new(c, uid, executor)[0]
            people.set_default_executor(c, uid, eid)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, eid


def _post(lc, path, headers, token):
    return lc.request("POST", path, {**headers, "Content-Type": FORM_CT}, f"token={token}&x=1".encode())


@pytest.mark.parametrize("path", ["/merge/auto", "/merge/resume"])
def test_team_personal_queue_routes_go_to_target_check(team_console, handlers, path):
    """주인은 자기 기본 실행기의 큐에 닿고, 실행기가 없는 사람·남의 큐를 가리킨 관리자는 403 이다."""
    mia, mia_csrf, mia_ex = _person("mia", executor="mia-pc")
    status, _h, body = _post(team_console, path, mia, mia_csrf)
    assert status == 200 and SENTINEL in body, (status, body[:200])
    status, _h, body = _post(team_console, f"{path}?executor={mia_ex}", mia, mia_csrf)
    assert status == 200 and SENTINEL in body, (status, body[:200])
    assert len(handlers) == 2

    bob, bob_csrf, _ = _person("bob")                                  # 실행기 없는 멤버
    status, _h, _b = _post(team_console, path, bob, bob_csrf)
    assert status == 403
    status, _h, _b = _post(team_console, f"{path}?executor={mia_ex}", bob, bob_csrf)
    assert status == 403
    ada, ada_csrf, _ = _person("ada", role="admin", executor="ada-pc")
    status, _h, _b = _post(team_console, f"{path}?executor={mia_ex}", ada, ada_csrf)
    assert status == 403                                                # 남의 큐의 해제·자동 승인은 주인 몫
    status, _h, _b = _post(team_console, f"{path}?executor=nope", ada, ada_csrf)
    assert status == 403
    assert len(handlers) == 2


def test_executor_token_cannot_read_merge_rows(team_console):
    """지키는 그물 — 이 태스크 전에도 초록이다(실행기 토큰은 `/api/executor/` 만 닿았다). 접두를
    `/api/merge/` 전체로 넓히면 여기서 선다(팀 모드 `header_ok` 가 실행기 토큰에 참이라 남의 머지 요청이 읽힌다)."""
    c = tracker.connect()
    try:
        uid = people.add(c, "mia")
        token = people.executor_new(c, uid, "tower")[1]
    finally:
        c.close()
    for path in ("/api/merge/1", "/api/merge"):
        status, _h, _b = team_console.request("GET", path, {"X-Watchdog-Token": token})
        assert status == 401, (path, status)
