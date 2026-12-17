"""서버의 로그인·사람·연결 토큰(이슈 #2294 판 B 작업 3).

`tests/test_auth.py`·`tests/test_github_login.py`·`tests/test_people*.py` 의 팀 모드 경우 가운데 서버로 옮긴 몫 —
쿠키 세션(만료·사람 꺼짐·갱신 간격·해시만 저장), GitHub 로그인 흐름(state 대조·첫 로그인 묶기·사람 목록 밖 거절·
GitHub 실패·토큰 글이 어디에도 안 남음), 사람 끄기와 마지막 사람 보호 — 를 서버 모듈(`server/webauth.py`·
`server/people_srv.py`·`server/conntoken.py`)에 대고 다시 쓴다. 관리자·팀원 갈래는 포털만 가른다(`tests/test_server_portal.py`, 이슈 #20049).
GitHub 는 가짜 `urlopen` 이다 — 네트워크 0."""
import hashlib
import io
import json
import os
import urllib.error
import urllib.parse

import pytest

import config
import people
import sitecfg
import tracker

from server import conntoken, db, people_srv, relay, webauth

TOKEN_TEXT = "gh" + "o_" + "SUPERSECRETACCESSTOKEN0123456789"     # 비밀값 스캐너가 가리지 않게 잘라 쓴다
APP_SECRET = "app-secret-from-0600-file"


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "server-site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    return p


@pytest.fixture
def conn():
    c = db.connect()
    db.init(c)
    yield c
    c.close()


@pytest.fixture
def two(conn):
    a = people_srv.add(conn, "alice")["id"]
    b = people_srv.add(conn, "bob")["id"]
    return a, b


@pytest.fixture
def hooks(monkeypatch):
    calls = []
    monkeypatch.setattr(relay, "on_token_revoked", lambda tid: calls.append(("token", tid)))
    monkeypatch.setattr(relay, "on_person_off", lambda uid: calls.append(("person", uid)))
    monkeypatch.setattr(relay, "on_logout", lambda uid, sess="": calls.append(("logout", uid, sess)))
    return calls


# ── 연결 토큰 ─────────────────────────────────────────────────────────

def test_issue_lookup_and_hash(conn, two):
    a, _b = two
    tid, token = conntoken.issue(conn, a, "타워")
    assert token.startswith("wdc_") and len(token) > 40
    row = conntoken.lookup(conn, token)
    assert row == {"id": tid, "user_id": a, "login": "alice", "label": "타워", "kind": "person",
                   "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(), "repo": "", "scope": ""}
    assert conntoken.token_hash(token) == row["token_hash"]
    for bad in ("", "wdc_", "wdc_nope", "wde_" + token[4:], token + "x", None):
        assert conntoken.lookup(conn, bad) is None


def test_plaintext_and_hash_never_listed(conn, two):
    a, _b = two
    _tid, token = conntoken.issue(conn, a, "노트북")
    rows = conntoken.list_for(conn, a)
    assert [r["label"] for r in rows] == ["노트북"]
    dumped = json.dumps(rows, ensure_ascii=False)
    assert token not in dumped and conntoken.token_hash(token) not in dumped
    assert set(rows[0]) == {"id", "label", "created", "last_used", "last_version", "revoked_at", "scope"}
    # DB 에도 평문은 없다
    assert token not in "\n".join(conn.iterdump())


def test_revoke_closes_token_and_calls_hook_once(conn, two, hooks):
    a, b = two
    tid, token = conntoken.issue(conn, a, "타워")
    assert conntoken.revoke(conn, b, tid) is False          # 남의 토큰은 못 거둔다
    assert conntoken.lookup(conn, token) is not None and hooks == []
    assert conntoken.revoke(conn, a, tid) is True
    assert conntoken.lookup(conn, token) is None
    assert conntoken.revoke(conn, a, tid) is False          # 두 번째는 아무 일 없다
    assert hooks == [("token", tid)]
    assert conntoken.list_for(conn, a) == []
    assert conntoken.list_for(conn, a, include_revoked=True)[0]["revoked_at"]


def test_ten_live_tokens_per_person(conn, two):
    a, _b = two
    ids = [conntoken.issue(conn, a, f"pc{i}")[0] for i in range(conntoken.MAX_PER_PERSON)]
    with pytest.raises(conntoken.TooMany):
        conntoken.issue(conn, a, "열한째")
    conntoken.revoke(conn, a, ids[0])
    conntoken.issue(conn, a, "자리 났다")


def test_ask_scope_token_and_its_cap(conn, two):
    """요청 토큰(이슈 #20494) — 같은 표에 `scope='ask'` 로 들고 한 사람 열 개 상한을 연결 토큰과 같이 쓴다."""
    a, _b = two
    tid, token = conntoken.issue(conn, a, "터미널", scope=conntoken.ASK)
    assert conntoken.lookup(conn, token)["scope"] == "ask" and conntoken.list_for(conn, a)[0]["scope"] == "ask"
    for i in range(conntoken.MAX_PER_PERSON - 1):
        conntoken.issue(conn, a, f"pc{i}")
    with pytest.raises(conntoken.TooMany):
        conntoken.issue(conn, a, "열한째", scope=conntoken.ASK)
    with pytest.raises(ValueError):
        conntoken.issue(conn, a, "이상한 갈래", scope="admin")
    assert conntoken.revoke(conn, a, tid) is True and conntoken.lookup(conn, token) is None


@pytest.mark.parametrize("label", ["", "   ", "x" * 41])
def test_label_is_required_and_short(conn, two, label):
    with pytest.raises(ValueError):
        conntoken.issue(conn, two[0], label)


def test_touch_records_version_and_last_used(conn, two, monkeypatch):
    tid, _token = conntoken.issue(conn, two[0], "타워")
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-04T10:00:00")
    conntoken.touch(conn, tid, "1.412")
    row = conntoken.list_for(conn, two[0])[0]
    assert (row["last_used"], row["last_version"]) == ("2026-12-04T10:00:00", "1.412")
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-04T10:00:30")
    conntoken.touch(conn, tid, "1.412")                       # 1분 안 — 그대로
    assert conntoken.list_for(conn, two[0])[0]["last_used"] == "2026-12-04T10:00:00"
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-04T10:01:01")
    conntoken.touch(conn, tid, "1.413")
    row = conntoken.list_for(conn, two[0])[0]
    assert (row["last_used"], row["last_version"]) == ("2026-12-04T10:01:01", "1.413")


# ── 사람 ──────────────────────────────────────────────────────────────

def test_people_list_hides_seed_and_claude(conn, two):
    logins = [p["login"] for p in people_srv.list_people(conn)]
    assert logins == ["alice", "bob"]
    kinds = {r["kind"] for r in conn.execute("SELECT kind FROM user")}
    assert kinds == {"person", "claude"}                    # 씨앗·클로드 행은 있지만 목록에 안 보인다


def test_add_rejects_bad_and_duplicate(conn, two):
    with pytest.raises(people.DuplicateError):
        people_srv.add(conn, "ALICE")
    with pytest.raises(ValueError):
        people_srv.add(conn, "-nope")
    assert len(people_srv.list_people(conn)) == 2


def test_person_off_closes_tokens_and_sessions_and_calls_hook(conn, two, hooks):
    a, _b = two
    _tid, token = conntoken.issue(conn, a, "타워")
    with db.tx(conn):
        cookie, _csrf = webauth.login_start(conn, a, ip="127.0.0.1", ua="t")
    assert webauth.session(conn, {"Cookie": f"wd_session={cookie}"}) is not None
    row = people_srv.set_disabled(conn, a, True)
    assert row["disabled"] == 1
    assert conntoken.lookup(conn, token) is None
    assert webauth.session(conn, {"Cookie": f"wd_session={cookie}"}) is None
    assert conn.execute("SELECT COUNT(*) FROM login_session WHERE user_id=?", (a,)).fetchone()[0] == 0
    assert hooks == [("person", a)]
    # 다시 켜면 토큰은 다시 산다(조회가 사람 켜짐을 잰다), 옛 쿠키는 안 산다
    people_srv.set_disabled(conn, a, False)
    assert conntoken.lookup(conn, token) is not None
    assert webauth.session(conn, {"Cookie": f"wd_session={cookie}"}) is None
    assert hooks == [("person", a)]                          # 켜기는 훅을 안 부른다
    people_srv.set_disabled(conn, a, False)                  # 이미 켜짐 — 아무것도 안 한다
    assert hooks == [("person", a)]


def test_last_person_cannot_be_turned_off(conn, two, hooks):
    a, b = two
    people_srv.set_disabled(conn, a, True)
    with pytest.raises(people_srv.LastPersonError):
        people_srv.set_disabled(conn, b, True)
    assert people_srv.get(conn, b)["disabled"] == 0
    assert hooks == [("person", a)]


def test_delete_guards_last_person_last_admin_and_self(conn, two):
    """지우기(이슈 #20104) — 포털에선 지우는 사람이 켜진 관리자라 닿지 않는 두 문턱을 함수에서 잰다."""
    a, b = two
    with pytest.raises(people_srv.SelfError):
        people_srv.delete(conn, a, me=a)
    people_srv.set_disabled(conn, a, True)                   # 켜진 사람은 b 하나
    with pytest.raises(people_srv.LastPersonError):
        people_srv.delete(conn, b, me=a)
    people_srv.set_disabled(conn, a, False)
    people_srv.set_admin(conn, b, True)                      # 로그인할 수 있는 관리자는 b 하나
    with pytest.raises(people.LastAdminError):
        people_srv.delete(conn, b, me=a)
    assert people_srv.get(conn, b) is not None
    people_srv.set_admin(conn, a, True)
    seen = []
    gone = people_srv.delete(conn, b, me=a, also=lambda c, row: seen.append(row["login"]))
    assert gone["login"] == "bob" and seen == ["bob"] and people_srv.get(conn, b) is None


def test_delete_blockers_name_each_record(conn, two):
    a, b = two
    assert people_srv.delete_blockers(conn, b) == []
    conn.execute("UPDATE user SET last_login='2026-12-08T10:00:00' WHERE id=?", (b,))
    conntoken.issue(conn, b, "PC")
    with db.tx(conn):
        conn.execute("INSERT INTO team_change(tx, at, by_user, by_login, entity, op, entity_id, data)"
                     " VALUES(1, 'x', ?, 'bob', 'issue', 'create', '1', '{}')", (b,))
        conn.execute("INSERT INTO human_todo(issue_id, report_id, label, text, created, done_login) VALUES(1, 1, 'l', 't', 'x', 'BOB')")
    got = people_srv.delete_blockers(conn, b)
    assert [r.split(" ")[0] for r in got] == ["로그인한", "연결", "서버에", "결정·할"]
    with pytest.raises(people_srv.InUseError) as e:
        people_srv.delete(conn, b, me=a)
    assert e.value.reasons == got and "대신 끈다" in str(e.value)


def test_delete_blockers_count_idea_fragments(conn, two):
    """조각(kind='idea') 이슈만 이 아이디를 가리켜도 막는다 — 막음 검사는 `issue_task` 뷰가 아니라 표를 센다."""
    a, b = two
    iid = tracker.create(conn, "조각", kind="idea")
    conn.execute("UPDATE issue SET assignee='bob' WHERE id=?", (iid,))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM issue_task WHERE id=?", (iid,)).fetchone()[0] == 0
    got = people_srv.delete_blockers(conn, b)
    assert got == ["이슈 1건이 이 아이디를 담당·작성자로 가리킨다"]
    with pytest.raises(people_srv.InUseError):
        people_srv.delete(conn, b, me=a)


def test_rename_cleans_and_skips_same(conn, two):
    _a, b = two
    seen = []
    assert people_srv.rename(conn, b, " 손   황호 ", also=lambda c, row: seen.append(row["name"]))["name"] == "손 황호"
    people_srv.rename(conn, b, "손 황호", also=lambda c, row: seen.append(row["name"]))
    assert seen == ["손 황호"]
    with pytest.raises(ValueError):
        people_srv.rename(conn, b, "x" * (people_srv.NAME_MAX + 1))
    with pytest.raises(people_srv.NotFound):
        people_srv.rename(conn, 999, "x")


def test_seed_row_is_not_a_person_here(conn, two):
    seed = conn.execute("SELECT id FROM user WHERE kind='person' AND github_login=''").fetchone()["id"]
    with pytest.raises(people_srv.NotFound):
        people_srv.set_disabled(conn, seed, False)


def test_set_disabled_runs_inside_one_tx(conn, two):
    """마지막 사람 검사와 쓰기가 한 쓰기 트랜잭션이다 — `also` 가 던지면 끄기도 되돌아간다."""
    a, _b = two

    def boom(c, row):
        raise RuntimeError("일지 쓰기 실패")

    with pytest.raises(RuntimeError):
        people_srv.set_disabled(conn, a, True, also=boom)
    assert people_srv.get(conn, a)["disabled"] == 0


# ── 쿠키 세션 ─────────────────────────────────────────────────────────

def _login(conn, uid):
    with db.tx(conn):
        return webauth.login_start(conn, uid, ip="192.0.2.1", ua="ua")


def test_cookie_session_and_session_user(conn, two):
    a, _b = two
    cookie, csrf = _login(conn, a)
    s = webauth.session(conn, {"Cookie": f"x=1; wd_session={cookie}"})
    assert (s.user_id, s.login, s.csrf) == (a, "alice", csrf)
    assert webauth.session_user({"Cookie": f"wd_session={cookie}"}) == (a, "alice")
    assert webauth.session_user({"Cookie": "wd_session=wds_nope"}) is None
    assert webauth.session_user({}) is None
    assert webauth.form_ok(s, csrf) and not webauth.form_ok(s, csrf + "x") and not webauth.form_ok(None, csrf)


def test_db_keeps_only_hash(conn, two):
    cookie, _csrf = _login(conn, two[0])
    dump = "\n".join(conn.iterdump())
    assert cookie not in dump and hashlib.sha256(cookie.encode()).hexdigest() in dump


def test_session_expiry_and_touch(conn, two, monkeypatch):
    a, _b = two
    t0 = 1_800_000_000
    monkeypatch.setattr(webauth, "_now", lambda: t0)
    cookie, _ = _login(conn, a)
    h = {"Cookie": f"wd_session={cookie}"}

    def last_seen():
        return conn.execute("SELECT last_seen FROM login_session").fetchone()[0]

    first = last_seen()
    monkeypatch.setattr(webauth, "_now", lambda: t0 + 30)
    assert webauth.session(conn, h) is not None and last_seen() == first      # 60초 안 — 안 고친다
    monkeypatch.setattr(webauth, "_now", lambda: t0 + 61)
    assert webauth.session(conn, h) is not None and last_seen() > first
    monkeypatch.setattr(webauth, "_now", lambda: t0 + 61 + webauth.IDLE_SECONDS + 1)
    assert webauth.session(conn, h) is None                                     # 14일 안 썼다
    monkeypatch.setattr(webauth, "_now", lambda: t0 + webauth.ABSOLUTE_SECONDS + 1)
    conn.execute("UPDATE login_session SET last_seen=?", (webauth._stamp(t0 + webauth.ABSOLUTE_SECONDS),))
    conn.commit()
    assert webauth.session(conn, h) is None                                     # 30일 절대
    assert webauth.expire(conn) == 1


def test_logout_deletes_session_and_calls_hook(conn, two, hooks):
    a, _b = two
    cookie, _ = _login(conn, a)
    assert webauth.logout(conn, cookie) == a
    assert webauth.session(conn, {"Cookie": f"wd_session={cookie}"}) is None
    assert webauth.logout(conn, cookie) is None                                 # 없는 세션 — 훅 없음
    # 훅은 그 로그인 세션의 해시를 받는다 — 표 장부가 그 세션의 표만 죽인다(이슈 #20059 리뷰 초점 3)
    assert hooks == [("logout", a, webauth._hash(cookie))]


def test_cookie_flags_follow_server_site(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "")
    assert webauth.set_cookie_header("v") == "wd_session=v; Path=/; HttpOnly; SameSite=Lax; Secure"
    _site(tmp_path, monkeypatch, '[console]\nbase_path = "/watchdog"\ncookie_secure = false\n')
    assert webauth.set_cookie_header("v", clear=True) == "wd_session=v; Path=/watchdog/; HttpOnly; SameSite=Lax; Max-Age=0"
    assert webauth.oauth_cookie_header("s").endswith("; Max-Age=600")


# ── safe_next ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["/c/someone-x/x", "/c/alice/issues/12?tab=log", "/people", "/token#new"])
def test_safe_next_keeps_app_paths_including_c(raw):
    assert webauth.safe_next(raw) == raw


@pytest.mark.parametrize("raw", ["//evil.example", "https://evil", "/\\evil", "/x\r\nSet-Cookie: a=b", "/a b",
                                 "", None, "issues", "/c/../x", "/%2e%2e/x", "/é"])
def test_safe_next_falls_back_to_root(raw):
    assert webauth.safe_next(raw) == "/"


# ── GitHub 로그인 흐름 ────────────────────────────────────────────────

class _Resp:
    def __init__(self, obj):
        self._b = json.dumps(obj).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    def __init__(self):
        self.user = {"id": 101, "login": "alice", "name": "Alice A"}
        self.fail_status = None
        self.token_reply = {"access_token": TOKEN_TEXT, "token_type": "bearer"}
        self.calls = []

    def urlopen(self, req, timeout=None):
        url = req.full_url
        self.calls.append((req.get_method(), url, dict(req.header_items()), (req.data or b"").decode()))
        if self.fail_status:
            raise urllib.error.HTTPError(url, self.fail_status, "boom", {}, io.BytesIO(b"{}"))
        if url.startswith(webauth.TOKEN_URL):
            return _Resp(self.token_reply)
        if url == webauth.USER_URL:
            return _Resp(self.user)
        raise AssertionError(url)


REAL_EXCHANGE = webauth.github_exchange


@pytest.fixture
def gh(tmp_path, monkeypatch):
    secret = tmp_path / "secret"
    secret.write_text(APP_SECRET + "\n")
    _site(tmp_path, monkeypatch, f'[console]\nurl = "https://ops.example.test/watchdog"\nbase_path = "/watchdog"\n'
                                 f'[auth.github]\nclient_id = "cid-123"\nsecret_file = "{secret}"\n')
    fake = FakeGitHub()
    monkeypatch.setattr(webauth, "github_exchange",
                        lambda code, redirect: REAL_EXCHANGE(code, redirect, urlopen=fake.urlopen))
    return fake


def _begin(next_="/"):
    url, cookie = webauth.oauth_begin(next_)
    val = cookie.split(";", 1)[0].split("=", 1)[1]
    state = urllib.parse.unquote(val).split("|", 1)[0]
    return url, val, state


def _finish(conn, val, state, code="the-code"):
    return webauth.oauth_finish(conn, code=code, state=state, oauth_cookie=val, ip="1.2.3.4", ua="ua")


def test_next_takes_a_share_screen_with_a_long_korean_name(gh):
    """공유 확인 화면(이슈 #20059)의 주소 — 열쇠, 한글 파일 이름, 한글 40자 이름이 로그인을 다녀와도 남는다."""
    raw = "/share?" + urllib.parse.urlencode(
        {"key": "a" * 32, "path": urllib.parse.quote("시" * 33), "name": "가" * 40})
    assert 512 < len(raw) <= 1024 and webauth.safe_next(raw) == raw
    _url, val, _state = _begin(raw)
    assert urllib.parse.unquote(val).endswith("|" + raw) and len(val) < 3800       # 브라우저가 쿠키 하나에 받는 크기(4096) 안
    assert webauth.safe_next("/" + "a" * 1023) != "/" and webauth.safe_next("/" + "a" * 1024) == "/"


def test_authorize_url_and_redirect_uri(gh):
    url, val, state = _begin("/token")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q == {"client_id": ["cid-123"], "state": [state],
                 "redirect_uri": ["https://ops.example.test/watchdog/auth/github/callback"]}
    assert urllib.parse.unquote(val).endswith("|/token")


def test_happy_path_binds_numeric_id_and_starts_session(gh, conn, two):
    _url, val, state = _begin("/c/alice/x")
    res = _finish(conn, val, state)
    assert res.status == 302 and res.location == "/c/alice/x"
    session_cookie = res.cookies[0].split(";", 1)[0].split("=", 1)[1]
    assert webauth.session(conn, {"Cookie": f"wd_session={session_cookie}"}).login == "alice"
    assert people.get(conn, two[0])["github_id"] == 101
    assert "Max-Age=0" in res.cookies[1] and res.cookies[1].startswith("wd_oauth=")


def _person_changes(conn):
    return [dict(r) for r in conn.execute(
        "SELECT by_user, by_login, via, op, entity_id, fields, data FROM team_change WHERE entity='person' ORDER BY seq")]


def test_renamed_login_is_refreshed(gh, conn, two):
    _finish(conn, *_begin()[1:])
    assert _person_changes(conn) == []                      # 숫자 id 만 묶였다 — 일지에 실을 칸은 안 바뀌었다
    gh.user = {"id": 101, "login": "alice-new", "name": ""}
    res = _finish(conn, *_begin()[1:])
    assert res.status == 302 and res.location == "/"
    assert people_srv.get(conn, two[0])["login"] == "alice-new"
    rows = _person_changes(conn)                             # 아이디가 바뀌면 일지 한 행(2.4 — 일지 없는 변경 없음)
    assert rows == [{"by_user": two[0], "by_login": "alice-new", "via": "web", "op": "upsert",
                     "entity_id": "alice-new", "fields": '["login"]',
                     "data": json.dumps({"login": "alice-new", "name": "alice", "disabled": 0})}]
    _finish(conn, *_begin()[1:])                             # 같은 아이디로 다시 로그인 — 새 행 없음
    assert len(_person_changes(conn)) == 1


def test_first_login_canonical_casing_is_journaled(gh, conn):
    uid = people_srv.add(conn, "ALICE")["id"]
    res = _finish(conn, *_begin()[1:])                       # GitHub 의 정본 꼴은 "alice"
    assert res.status == 302
    assert people_srv.get(conn, uid)["login"] == "alice"
    rows = _person_changes(conn)
    assert [(r["op"], r["entity_id"], json.loads(r["data"])["login"]) for r in rows] == [("upsert", "alice", "alice")]


def test_state_mismatch_and_missing_cookie_are_403(gh, conn, two):
    _url, val, _state = _begin()
    assert _finish(conn, val, "wrong").status == 403
    assert _finish(conn, "", "").status == 403
    assert gh.calls == []                                    # state 대조 전에는 GitHub 를 안 부른다
    assert conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 0


def test_unlisted_and_disabled_are_not_allowed(gh, conn, two):
    gh.user = {"id": 7, "login": "mallory", "name": ""}
    before = conn.execute("SELECT COUNT(*) FROM user").fetchone()[0]
    res = _finish(conn, *_begin()[1:])
    assert (res.status, res.location, res.rejected_login) == (302, "/login?err=not-allowed", "mallory")
    assert conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == before
    people_srv.set_disabled(conn, two[1], True)
    gh.user = {"id": 8, "login": "bob", "name": ""}
    assert _finish(conn, *_begin()[1:]).location == "/login?err=not-allowed"


def test_bound_login_is_not_handed_to_another_id(gh, conn, two):
    _finish(conn, *_begin()[1:])                              # alice ↔ 101
    gh.user = {"id": 999, "login": "alice", "name": ""}
    res = _finish(conn, *_begin()[1:])
    assert res.location == "/login?err=not-allowed"
    assert people.get(conn, two[0])["github_id"] == 101
    assert conn.execute("SELECT COUNT(*) FROM login_session").fetchone()[0] == 1


def test_github_failures_go_back_to_login(gh, conn, two):
    gh.fail_status = 500
    assert _finish(conn, *_begin()[1:]).location == "/login?err=github"
    gh.fail_status = None
    gh.token_reply = {"error": "bad_verification_code"}
    assert _finish(conn, *_begin()[1:]).location == "/login?err=github"
    gh.token_reply = {"access_token": TOKEN_TEXT}
    gh.user = {"login": "alice"}
    assert _finish(conn, *_begin()[1:]).location == "/login?err=github"
    _url, val, state = _begin()
    assert _finish(conn, val, state, code="").location == "/login?err=github"


def test_missing_secret_file_is_github_error(gh, conn, two, monkeypatch, tmp_path):
    monkeypatch.setattr(webauth, "secret_file", lambda: str(tmp_path / "nope"))
    assert _finish(conn, *_begin()[1:]).location == "/login?err=github"


def test_access_token_text_is_nowhere(gh, conn, two, capfd):
    _finish(conn, *_begin()[1:])
    out, err = capfd.readouterr()
    assert TOKEN_TEXT not in out + err
    assert TOKEN_TEXT not in "\n".join(conn.iterdump())
    secret_sent = [c for c in gh.calls if c[1].startswith(webauth.TOKEN_URL)][0][3]
    assert "client_secret=" + APP_SECRET in secret_sent


def test_begin_without_client_id_is_github_error(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "")
    with pytest.raises(webauth.GithubError):
        webauth.oauth_begin("/")


# ── 가짜 GitHub 로그인 스위치 ─────────────────────────────────────────

def _fake_site(tmp_path, monkeypatch, extra=""):
    _site(tmp_path, monkeypatch, '[console]\nbind = "127.0.0.1"\nurl = "http://127.0.0.1:18098"\n'
                                 'cookie_secure = false\n' + extra)
    monkeypatch.setenv("WATCHDOG_GITHUB_FAKE", "1")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:18098")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "copy.db"))


def test_fake_login_allowed_on_a_loopback_copy(tmp_path, monkeypatch):
    _fake_site(tmp_path, monkeypatch)
    assert webauth.fake_problem() == ""
    assert webauth.github_exchange("x", "y") == webauth.FAKE_GITHUB_USER


def test_fake_login_refused_on_server_operating_place(tmp_path, monkeypatch):
    home = tmp_path / "home"
    srv = home / ".watchdog-server"
    srv.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    _fake_site(tmp_path, monkeypatch)
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(srv / "tracker.db"))
    assert "서버 운영 DB" in config.github_fake_problem()
    assert "서버 운영 DB" in webauth.fake_problem()
    with pytest.raises(webauth.GithubError):
        webauth.github_exchange("x", "y")
    # 사이트 파일이 서버 운영 자리여도 거절
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "copy.db"))
    site = srv / "site.toml"
    site.write_text('[console]\nbind = "127.0.0.1"\nurl = "http://127.0.0.1:18098"\ncookie_secure = false\n')
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    assert "서버 운영 site.toml" in webauth.fake_problem()


def test_fake_login_refused_when_server_cookie_is_secure_by_default(tmp_path, monkeypatch):
    _fake_site(tmp_path, monkeypatch)
    _site(tmp_path, monkeypatch, '[console]\nbind = "127.0.0.1"\nurl = "http://127.0.0.1:18098"\n')
    assert config.github_fake_problem() == ""                # 콘솔 값으로는 통과하지만
    assert "Secure" in webauth.fake_problem()                 # 서버의 기본(Secure)이 막는다


def test_fake_login_refused_on_public_server_url(tmp_path, monkeypatch):
    _fake_site(tmp_path, monkeypatch)
    _site(tmp_path, monkeypatch, '[console]\nbind = "127.0.0.1"\nurl = "https://team.example/watchdog"\n'
                                 'cookie_secure = false\n')
    assert "공개 주소" in webauth.fake_problem()


def test_fake_switch_off_means_no_problem(tmp_path, monkeypatch):
    monkeypatch.delenv("WATCHDOG_GITHUB_FAKE", raising=False)
    assert webauth.fake_problem() == ""
    assert os.environ.get("WATCHDOG_GITHUB_FAKE") is None


def test_serve_refuses_fake_login_on_secure_default(tmp_path, monkeypatch):
    from server import app
    _fake_site(tmp_path, monkeypatch)
    assert app.start_problem() == ""
    _site(tmp_path, monkeypatch, '[console]\nbind = "127.0.0.1"\nurl = "http://127.0.0.1:18098"\n')
    assert "WATCHDOG_GITHUB_FAKE" in app.start_problem()
    with pytest.raises(SystemExit):
        app.serve()


def test_cli_user_add_uses_people_srv(tmp_path):
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["HOME"] = str(tmp_path)
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "watchdog-server")

    def run(*args):
        return subprocess.run([sys.executable, bin_, *args], capture_output=True, text=True, env=env, timeout=120)

    assert run("init").returncode == 0
    p = run("user", "add", "carol", "--name", "캐롤")
    assert p.returncode == 0 and "carol" in p.stdout, p.stderr
    p = run("user", "add", "CAROL")
    assert p.returncode == 1 and "이미" in p.stderr
    assert "\tperson\tcarol\t0\tmember" in run("status").stdout
    # 사람 넣기는 포털과 같은 일지 한 행을 남긴다(작업 6) — 셸이라 by_login 은 비고 via 는 cli
    c = db.connect_ro(str(tmp_path / ".watchdog-server" / "tracker.db"))
    try:
        rows = [dict(r) for r in c.execute("SELECT entity, op, entity_id, by_login, via, data FROM team_change")]
    finally:
        c.close()
    assert [(r["entity"], r["op"], r["entity_id"], r["by_login"], r["via"]) for r in rows] == [
        ("person", "upsert", "carol", "", "cli")]
    assert json.loads(rows[0]["data"]) == {"login": "carol", "name": "캐롤", "disabled": 0}


def test_cli_user_admin_names_and_drops(tmp_path):
    """첫 관리자를 정하는 셸 길(이슈 #20049) — 서버를 띄우기 전에 DB 에 쓴다. 쓰기마다 일지 한 행."""
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["HOME"] = str(tmp_path)
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "watchdog-server")

    def run(*args):
        return subprocess.run([sys.executable, bin_, *args], capture_output=True, text=True, env=env, timeout=120)

    def rows():
        c = db.connect_ro(str(tmp_path / ".watchdog-server" / "tracker.db"))
        try:
            return [tuple(r) for r in c.execute("SELECT entity_id, via, fields FROM team_change ORDER BY seq")]
        finally:
            c.close()

    assert run("init").returncode == 0
    assert run("user", "add", "carol").returncode == 0
    assert run("user", "add", "dave", "--admin").returncode == 0
    out = run("status").stdout
    assert "\tcarol\t0\tmember" in out and "\tdave\t0\tadmin" in out
    p = run("user", "admin", "CAROL")
    assert p.returncode == 0 and "carol — 관리자" in p.stdout and "carol, dave" in p.stdout, p.stderr
    assert rows()[-1] == ("carol", "cli", '["role"]')
    n = len(rows())
    assert run("user", "admin", "carol").returncode == 0 and len(rows()) == n       # 이미 관리자 — 안 쓴다
    assert run("user", "admin", "dave", "--off").returncode == 0
    p = run("user", "admin", "carol", "--off")
    assert p.returncode == 1 and "마지막 관리자" in p.stderr
    p = run("user", "admin", "nobody")
    assert p.returncode == 1 and "사람 목록에 없는" in p.stderr
