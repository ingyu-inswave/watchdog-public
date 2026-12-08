"""포털 다섯 화면과 팀 설정(이슈 #2294 판 B 작업 6, 3.8·3.9).

화면마다 GET 200 과 폼 POST, CSRF 없는 POST 403, 쓰기마다 일지 한 행(토큰은 0), 사람 목록에 씨앗 행이 안 보이는지,
`team.version_lag` 의 0~20 밖 값 거절, 가짜 GitHub 로그인으로 들어가는 길을 루프백 빈 포트의 서버에 대고 잰다.
DB 는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 다."""
import http.client
import json
import threading
import urllib.parse

import pytest

import config
import sitecfg

from server import api, app, conntoken, db, people_srv, portal, settings, webauth


class Client:
    def __init__(self, port, cookie="", csrf=""):
        self.port, self.cookie, self.csrf = port, cookie, csrf

    def req(self, method, path, form=None, *, csrf=True, headers=None):
        h = dict(headers or {})
        if self.cookie:
            h["Cookie"] = self.cookie
        body = None
        if form is not None:
            f = dict(form)
            if csrf and self.csrf:
                f.setdefault("token", self.csrf)
            body = urllib.parse.urlencode(f).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            return r.status, r, data.decode("utf-8", "replace")
        finally:
            c.close()

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, form, **kw):
        return self.req("POST", path, form, **kw)


class Running:
    def __init__(self, base=""):
        self.conn = db.connect()
        db.init(self.conn)
        self.alice = people_srv.add(self.conn, "alice", name="Alice")["id"]
        self.bob = people_srv.add(self.conn, "bob")["id"]
        self.srv = app.make_server("127.0.0.1", 0, base=base)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def login(self, uid):
        with db.tx(self.conn):
            cookie, csrf = webauth.login_start(self.conn, uid, ip="127.0.0.1", ua="t")
        return Client(self.port, f"{webauth.COOKIE}={cookie}", csrf)

    def anon(self):
        return Client(self.port)

    def journal(self):
        c = db.connect()
        try:
            return [dict(r) for r in c.execute("SELECT * FROM team_change ORDER BY seq")]
        finally:
            c.close()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.conn.close()


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


SCREENS = ("/", "/repos", "/projects", "/settings", "/people", "/token")


@pytest.mark.parametrize("path", SCREENS)
def test_each_screen_renders_for_a_logged_in_person(run, path):
    code, r, text = run.login(run.alice).get(path)
    assert code == 200, text
    assert r.getheader("Content-Type").startswith("text/html")
    assert r.getheader("Cache-Control") == "no-store"
    assert "alice" in text and "로그아웃" in text
    for p in ("/repos", "/projects", "/settings", "/people", "/token"):
        assert f'href="{p}"' in text                      # 머리의 다섯 화면


def test_portal_responses_refuse_framing(run):
    """포털 응답은 남의 페이지 안 틀에 실리지 않는다(클릭재킹) — 화면·로그인 화면·폼 거절·되돌려 보내기 모두."""
    me = run.login(run.alice)
    hits = [me.get(p)[1] for p in SCREENS] + [run.anon().get("/login")[1], run.anon().get("/")[1],
                                              me.post("/people/add", {"login": "x"}, csrf=False)[1]]
    for r in hits:
        assert r.getheader("X-Frame-Options") == "DENY", r.status
        assert r.getheader("Content-Security-Policy") == "frame-ancestors 'none'", r.status


@pytest.mark.parametrize("path", SCREENS)
def test_screens_send_strangers_to_login(run, path):
    code, r, _ = run.anon().get(path)
    assert code == 302
    assert r.getheader("Location") == "/login?next=" + urllib.parse.quote(path, safe="")


def test_root_shows_version_epoch_and_head(run):
    _, _, text = run.login(run.alice).get("/")
    assert app.version() in text and db.epoch(run.conn) in text and "순번" in text


# ── CSRF ─────────────────────────────────────────────────────────────

POSTS = (
    ("/repos/add", {"key": "edge", "github": "org/edge", "base": "develop"}),
    ("/repos/toggle", {"key": "edge", "on": "0"}),
    ("/projects/add", {"key": "team", "name": "팀"}),
    ("/projects/edit", {"key": "team", "name": "팀2", "state": "active", "brief": ""}),
    ("/settings", {"key": "team.label", "value": "응용팀"}),
    ("/people/add", {"login": "carol"}),
    ("/people/toggle", {"id": "2", "off": "1"}),
    ("/people/rename", {"id": "2", "name": "새 이름"}),
    ("/people/delete/ask", {"id": "3"}),
    ("/people/delete", {"id": "3"}),
    ("/token/new", {"label": "타워"}),
    ("/token/revoke", {"id": "1"}),
    ("/logout", {}),
)


@pytest.mark.parametrize("path,form", POSTS)
def test_post_without_csrf_is_403_and_writes_nothing(run, path, form):
    before = len(run.journal())
    me = run.login(run.alice)
    code, _, _ = me.post(path, form, csrf=False)
    assert code == 403
    code, _, _ = me.post(path, {**form, "token": "wrong"}, csrf=False)
    assert code == 403
    code, _, _ = run.anon().post(path, {**form, "token": me.csrf}, csrf=False)   # 쿠키 없는 같은 값
    assert code == 403
    assert len(run.journal()) == before
    assert run.conn.execute("SELECT COUNT(*) FROM conn_token").fetchone()[0] == 0


# ── 쓰기마다 일지 한 행 ────────────────────────────────────────────────

def _one_row(run, before, entity, entity_id):
    rows = run.journal()[before:]
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["entity"], row["op"], row["entity_id"]) == (entity, "upsert", entity_id)
    assert row["by_login"] == "alice" and row["via"] == "web"
    return json.loads(row["data"]), json.loads(row["fields"])


def test_repo_add_and_toggle_each_write_one_journal_row(run):
    me = run.login(run.alice)
    assert me.post("/projects/add", {"key": "team", "name": "팀"})[0] == 303
    n = len(run.journal())
    code, r, _ = me.post("/repos/add", {"key": "edge", "label": "엣지", "github": "https://github.com/Org/Edge.git",
                                        "base": "develop", "project": "team"})
    assert code == 303 and r.getheader("Location") == "/repos"
    data, _ = _one_row(run, n, "repo", "edge")
    assert data == {"key": "edge", "label": "엣지", "github": "org/edge", "base": "develop", "project": "team",
                    "enabled": 1}
    assert run.conn.execute("SELECT team FROM repo WHERE key='edge'").fetchone()[0] == 1
    n = len(run.journal())
    assert me.post("/repos/toggle", {"key": "edge", "on": "0"})[0] == 303
    data, fields = _one_row(run, n, "repo", "edge")
    assert data["enabled"] == 0 and fields == ["enabled"]
    n = len(run.journal())
    assert me.post("/repos/toggle", {"key": "edge", "on": "0"})[0] == 303       # 이미 꺼짐 — 쓰지 않는다
    assert len(run.journal()) == n
    _, _, text = me.get("/repos")
    assert "org/edge" in text and "꺼짐" in text


@pytest.mark.parametrize("form,needle", [
    ({"key": "x", "github": "org/x", "base": "main"}, "키 꼴"),
    ({"key": "edge", "github": "not a repo", "base": "main"}, "owner/name"),
    ({"key": "edge", "github": "org/edge", "base": "-bad"}, "base"),
    ({"key": "edge", "github": "org/edge", "base": "main", "project": "nope"}, "없는 프로젝트"),
])
def test_repo_add_rejects_bad_fields_without_writing(run, form, needle):
    me = run.login(run.alice)
    n = len(run.journal())
    code, _, text = me.post("/repos/add", form)
    assert code == 400 and needle in text
    assert len(run.journal()) == n
    assert run.conn.execute("SELECT COUNT(*) FROM repo").fetchone()[0] == 0


def test_repo_add_takes_no_executor_or_manifest_fields(run):
    """실행기·선언 칸은 받지 않는다 — 보내도 기본값이다."""
    me = run.login(run.alice)
    me.post("/repos/add", {"key": "edge", "github": "org/edge", "base": "main", "manifest_path": "/etc/passwd",
                           "maint_executor": "x"})
    row = run.conn.execute("SELECT * FROM repo WHERE key='edge'").fetchone()
    assert row["manifest_path"] == ".watchdog/repo.toml"


def test_project_add_and_edit_each_write_one_journal_row(run):
    me = run.login(run.alice)
    n = len(run.journal())
    assert me.post("/projects/add", {"key": "team", "name": "팀 일"})[0] == 303
    data, _ = _one_row(run, n, "project", "team")
    assert data == {"key": "team", "name": "팀 일", "state": "active", "brief": ""}
    assert run.conn.execute("SELECT team FROM project WHERE key='team'").fetchone()[0] == 1
    n = len(run.journal())
    assert me.post("/projects/edit", {"key": "team", "name": "팀 일2", "state": "done",
                                      "brief": "줄 하나\r\n줄 둘"})[0] == 303
    data, fields = _one_row(run, n, "project", "team")
    assert data == {"key": "team", "name": "팀 일2", "state": "done", "brief": "줄 하나\n줄 둘"}
    assert fields == ["name", "state", "brief"]
    n = len(run.journal())
    assert me.post("/projects/edit", {"key": "team", "name": "팀 일2", "state": "done",
                                      "brief": "줄 하나\n줄 둘"})[0] == 303      # 같은 값 — 쓰지 않는다
    assert len(run.journal()) == n
    # 판본 표는 서버에서 쓰지 않는다(2.4)
    assert run.conn.execute("SELECT COUNT(*) FROM project_rev").fetchone()[0] == 0
    _, _, text = me.get("/projects")
    assert "issue-new --project team" in text           # 3.10 입구 한 줄


@pytest.mark.parametrize("form,code,needle", [
    ({"key": "team", "name": "", "state": "active"}, 400, "이름"),
    ({"key": "team", "name": "a", "state": "gone"}, 400, "상태"),
    ({"key": "team", "name": "a", "state": "active", "brief": "x" * 4001}, 400, "브리프"),
    ({"key": "nope", "name": "a", "state": "active"}, 404, "없는 프로젝트"),
])
def test_project_edit_rejects(run, form, code, needle):
    me = run.login(run.alice)
    me.post("/projects/add", {"key": "team", "name": "팀"})
    n = len(run.journal())
    got, _, text = me.post("/projects/edit", form)
    assert got == code and needle in text
    assert len(run.journal()) == n


def test_project_add_rejects_dup_and_bad_key(run):
    me = run.login(run.alice)
    me.post("/projects/add", {"key": "team", "name": "팀"})
    n = len(run.journal())
    assert me.post("/projects/add", {"key": "team", "name": "또"})[0] == 400
    assert me.post("/projects/add", {"key": "-x", "name": "또"})[0] == 400
    assert me.post("/projects/add", {"key": "okay", "name": ""})[0] == 400
    assert len(run.journal()) == n


def test_no_project_delete_route(run):
    me = run.login(run.alice)
    assert me.post("/projects/delete", {"key": "team"})[0] == 404


def test_setting_save_writes_one_journal_row(run):
    me = run.login(run.alice)
    n = len(run.journal())
    assert me.post("/settings", {"key": "team.label", "value": "응용팀"})[0] == 303
    data, fields = _one_row(run, n, "setting", "team.label")
    assert data == {"key": "team.label", "value": "응용팀"} and fields == ["value"]
    n = len(run.journal())
    assert me.post("/settings", {"key": "relay.enabled", "value": "1"})[0] == 303
    data, _ = _one_row(run, n, "setting", "relay.enabled")
    assert data["value"] == "1" and settings.get(run.conn, "relay.enabled") is True
    n = len(run.journal())
    assert me.post("/settings", {"key": "team.label", "value": "응용팀"})[0] == 303   # 같은 값
    assert len(run.journal()) == n
    _, _, text = me.get("/")
    assert "응용팀 관제소 서버" in text                         # 포털 머리의 이름표


@pytest.mark.parametrize("value", ["21", "-1", "100", "x", "", "2.5"])
def test_version_lag_outside_0_20_is_rejected(run, value):
    me = run.login(run.alice)
    n = len(run.journal())
    code, _, text = me.post("/settings", {"key": "team.version_lag", "value": value})
    assert code == 400 and "0~20" in text
    assert len(run.journal()) == n
    assert settings.get(run.conn, "team.version_lag") == 2
    assert api.version_lag(run.conn) == 2


@pytest.mark.parametrize("value", ["0", "20"])
def test_version_lag_edges_are_taken_and_reach_the_api(run, value):
    me = run.login(run.alice)
    n = len(run.journal())
    assert me.post("/settings", {"key": "team.version_lag", "value": value})[0] == 303
    _one_row(run, n, "setting", "team.version_lag")
    assert api.version_lag(run.conn) == int(value)


def test_unknown_or_server_setting_key_is_rejected(run):
    me = run.login(run.alice)
    n = len(run.journal())
    for key in ("server.epoch", "notify.route", ""):
        code, _, _ = me.post("/settings", {"key": key, "value": "x"})
        assert code == 400
    assert len(run.journal()) == n
    assert db.epoch(run.conn) != "x"


def test_settings_table_and_api_list(run):
    assert [k.key for k in settings.KEYS] == ["team.label", "team.version_lag", "relay.enabled"]
    assert settings.rows(run.conn) == [{"key": "team.label", "value": "팀"},
                                       {"key": "team.version_lag", "value": "2"},
                                       {"key": "relay.enabled", "value": "0"}]
    import tracker
    tracker.setting_set(run.conn, "team.version_lag", "99")             # 손으로 고친 꼴 밖 값은 기본값으로 읽는다
    assert settings.get(run.conn, "team.version_lag") == 2


def test_people_list_hides_seed_and_toggle_writes_one_row(run):
    seed = run.conn.execute("SELECT id FROM user WHERE kind='person' AND github_login=''").fetchone()["id"]
    me = run.login(run.alice)
    _, _, text = me.get("/people")
    assert "alice" in text and "bob" in text
    assert f'name="id" value="{seed}"' not in text
    n = len(run.journal())
    assert me.post("/people/toggle", {"id": str(run.bob), "off": "1"})[0] == 303
    data, fields = _one_row(run, n, "person", "bob")
    assert data == {"login": "bob", "name": "bob", "disabled": 1} and fields == ["disabled"]
    n = len(run.journal())
    assert me.post("/people/toggle", {"id": str(seed), "off": "0"})[0] == 404       # 씨앗 행은 켤 수도 없다
    assert len(run.journal()) == n


def test_people_add_writes_one_row_and_rejects_bad(run):
    me = run.login(run.alice)
    n = len(run.journal())
    assert me.post("/people/add", {"login": "carol", "name": "캐럴"})[0] == 303
    data, _ = _one_row(run, n, "person", "carol")
    assert data == {"login": "carol", "name": "캐럴", "disabled": 0}
    n = len(run.journal())
    assert me.post("/people/add", {"login": "Carol"})[0] == 400           # 같은 아이디(대소문자 무시)
    assert me.post("/people/add", {"login": "bad login"})[0] == 400
    assert len(run.journal()) == n


def test_last_person_is_protected(run):
    me = run.login(run.alice)
    me.post("/people/toggle", {"id": str(run.bob), "off": "1"})
    n = len(run.journal())
    code, _, text = me.post("/people/toggle", {"id": str(run.alice), "off": "1"})
    assert code == 409 and "하나뿐" in text
    assert len(run.journal()) == n


# ── 이름 고치기·지우기(이슈 #20104) ───────────────────────────────────

def test_rename_writes_one_row_and_keeps_login(run):
    me = run.login(run.alice)
    n = len(run.journal())
    assert me.post("/people/rename", {"id": str(run.bob), "name": "  손  황호 "})[0] == 303
    data, fields = _one_row(run, n, "person", "bob")
    assert data == {"login": "bob", "name": "손 황호", "disabled": 0} and fields == ["name"]
    n = len(run.journal())
    assert me.post("/people/rename", {"id": str(run.bob), "name": "손 황호"})[0] == 303     # 그대로면 쓰지 않는다
    assert len(run.journal()) == n
    assert me.post("/people/rename", {"id": str(run.bob), "name": ""})[0] == 303           # 비우면 아이디로
    assert _one_row(run, n, "person", "bob")[0]["name"] == "bob"
    n = len(run.journal())
    code, _, text = me.post("/people/rename", {"id": str(run.bob), "name": "가" * (people_srv.NAME_MAX + 1)})
    assert code == 400 and "자까지" in text
    assert me.post("/people/rename", {"id": "999", "name": "x"})[0] == 404
    assert len(run.journal()) == n


def _delete_rows(run, before):
    rows = run.journal()[before:]
    assert len(rows) == 1, rows
    return rows[0]


def test_delete_asks_once_then_removes_and_journals(run):
    me = run.login(run.alice)
    n = len(run.journal())
    code, _, text = me.post("/people/delete/ask", {"id": str(run.bob)})
    assert code == 200 and "사람 지우기" in text and 'action="/people/delete"' in text
    assert len(run.journal()) == n and people_srv.get(run.conn, run.bob) is not None     # 확인 화면은 쓰지 않는다
    assert me.post("/people/delete", {"id": str(run.bob)})[0] == 303
    row = _delete_rows(run, n)
    assert (row["entity"], row["op"], row["entity_id"], row["by_login"]) == ("person", "delete", "bob", "alice")
    assert json.loads(row["data"]) == {"login": "bob", "name": "bob", "disabled": 1}     # 옛 콘솔엔 꺼진 사람으로
    assert people_srv.get(run.conn, run.bob) is None
    _, _, text = me.get("/people")
    assert "<b>bob</b>" not in text
    assert me.post("/people/add", {"login": "bob"})[0] == 303                         # 같은 아이디를 다시 넣는다
    assert me.post("/people/delete", {"id": str(run.bob)})[0] == 404


def test_delete_refuses_people_with_records(run):
    me = run.login(run.alice)
    carol = people_srv.add(run.conn, "carol")["id"]
    conntoken.issue(run.conn, carol, "carol PC")
    dave = people_srv.add(run.conn, "dave")["id"]
    with db.tx(run.conn):
        run.conn.execute("INSERT INTO issue(title, state, created, updated, assignee) VALUES('맡은 일', 'open', 'x', 'x', 'Dave')")
    n = len(run.journal())
    code, _, text = me.post("/people/delete/ask", {"id": str(carol)})
    assert code == 200 and "지울 수 없다" in text and "연결 토큰 1개" in text and "대신 끄기" in text
    code, _, text = me.post("/people/delete/ask", {"id": str(dave)})
    assert code == 200 and "이슈 1건" in text
    code, _, text = me.post("/people/delete/ask", {"id": str(run.alice)})
    assert code == 200 and "나 자신이다" in text and "대신 끄기" not in text
    for uid in (carol, dave, run.alice):
        code, _, _ = me.post("/people/delete", {"id": str(uid)})
        assert code == 409
        assert people_srv.get(run.conn, uid) is not None
    assert len(run.journal()) == n


def test_people_list_offers_rename_and_delete_but_not_self_delete(run):
    me = run.login(run.alice)
    _, _, text = me.get("/people")
    assert text.count('action="/people/rename"') == 2
    assert text.count('action="/people/delete/ask"') == 1                             # 나(alice) 줄엔 없다
    assert f'name="id" value="{run.bob}"><button type="submit">지우기' in text


def test_token_issue_shows_plain_once_and_writes_no_journal(run):
    me = run.login(run.alice)
    n = len(run.journal())
    code, _, text = me.post("/token/new", {"label": "타워"})
    assert code == 200
    rows = run.conn.execute("SELECT id, token_hash FROM conn_token").fetchall()
    assert len(rows) == 1
    plain = [w for w in text.replace("'", " ").replace("<", " ").replace(">", " ").split() if w.startswith("wdc_")][0]
    assert conntoken.token_hash(plain) == rows[0]["token_hash"]
    assert "~/.watchdog/team-token" in text and "[team]" in text and "watchdog team check" in text
    _, _, again = me.get("/token")
    assert plain not in again and rows[0]["token_hash"] not in again and "타워" in again
    assert me.post("/token/new", {"label": ""})[0] == 400
    assert me.post("/token/revoke", {"id": str(rows[0]["id"])})[0] == 303
    assert conntoken.lookup(run.conn, plain) is None
    bob = run.login(run.bob)
    assert bob.post("/token/revoke", {"id": str(rows[0]["id"])})[0] == 404       # 남의 것·이미 폐기
    assert len(run.journal()) == n


def test_logout_clears_session(run):
    me = run.login(run.alice)
    code, r, _ = me.post("/logout", {})
    assert code == 303 and r.getheader("Location") == "/login"
    assert "Max-Age=0" in r.getheader("Set-Cookie")
    assert me.get("/")[0] == 302


def test_login_page_and_error_text(run):
    code, _, text = run.anon().get("/login?err=not-allowed&next=/people")
    assert code == 200 and "사람 목록에 없다" in text and "watchdog-server user add" in text
    assert 'href="/auth/github/start?next=%2Fpeople"' in text
    code, _, text = run.anon().get("/login?err=<script>")
    assert code == 200 and "<script>" not in text


def test_api_still_needs_bearer_not_cookie(run):
    """포털 로그인 쿠키는 `/api/v1/` 을 열지 않는다(2.3)."""
    code, _, text = run.login(run.alice).get("/api/v1/me")
    assert code == 401 and json.loads(text)["error"] == "no_token"


def test_base_path_prefixes_links_and_redirects(tmp_path):
    r = Running(base="/watchdog")
    try:
        me = r.login(r.alice)
        assert me.get("/watchdog/repos")[0] == 200
        code, resp, _ = me.post("/watchdog/projects/add", {"key": "team", "name": "팀"})
        assert code == 303 and resp.getheader("Location") == "/watchdog/projects"
        code, resp, _ = r.anon().get("/watchdog/token")
        assert code == 302 and resp.getheader("Location") == "/watchdog/login?next=%2Ftoken"
    finally:
        r.close()


def test_site_base_path_reaches_every_link_and_form(tmp_path, monkeypatch):
    """화면의 href·action 은 서버 사이트의 접두(`[console] base_path`)를 단다 — `href()` 한 자리를 지난다."""
    import re
    p = tmp_path / "s.toml"
    p.write_text('[console]\nbase_path = "/watchdog"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    r = Running(base="/watchdog")
    try:
        me = r.login(r.alice)
        me.post("/watchdog/projects/add", {"key": "team", "name": "팀"})
        for path in SCREENS:
            code, _, text = me.get("/watchdog" + path)
            assert code == 200, path
            addrs = re.findall(r'(?:href|action)="([^"]*)"', text)
            assert addrs and all(a.startswith("/watchdog/") for a in addrs), (path, addrs)
        code, _, text = r.anon().get("/watchdog/login")
        assert 'href="/watchdog/auth/github/start"' in text
    finally:
        r.close()


# ── 가짜 GitHub 로그인으로 들어가는 길 ─────────────────────────────────

@pytest.fixture
def fake_site(tmp_path, monkeypatch):
    p = tmp_path / "server-site.toml"
    p.write_text('[console]\nbind = "127.0.0.1"\nurl = "http://127.0.0.1:18098"\ncookie_secure = false\n',
                 encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    monkeypatch.setenv("WATCHDOG_GITHUB_FAKE", "1")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:18098")
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    assert webauth.fake_problem() == ""


def _cookie(resp, name):
    for k, v in resp.getheaders():
        if k.lower() == "set-cookie" and v.startswith(name + "="):
            return v.split(";", 1)[0]
    return ""


def test_fake_github_login_reaches_the_portal(run, fake_site):
    people_srv.add(run.conn, webauth.FAKE_GITHUB_USER["login"])
    anon = run.anon()
    code, r, _ = anon.get("/auth/github/start?next=%2Fpeople")
    assert code == 302
    loc = r.getheader("Location")
    assert loc.startswith("/auth/github/callback?code=fake&state=")          # GitHub 를 거치지 않는다
    oauth = _cookie(r, webauth.OAUTH_COOKIE)
    code, r, _ = Client(run.port, oauth).get(loc)
    assert code == 302 and r.getheader("Location") == "/people"
    sess = _cookie(r, webauth.COOKIE)
    assert sess
    code, _, text = Client(run.port, sess).get("/people")
    assert code == 200 and "tester" in text
    # state 가 다르면 403 — 대조는 진짜 길 그대로
    code, _, _ = Client(run.port, oauth).get("/auth/github/callback?code=fake&state=WRONG")
    assert code == 403


def test_fake_login_rejects_unlisted_account(run, fake_site):
    code, r, _ = run.anon().get("/auth/github/start")
    code, r, _ = Client(run.port, _cookie(r, webauth.OAUTH_COOKIE)).get(r.getheader("Location"))
    assert code == 302 and r.getheader("Location") == "/login?err=not-allowed"


def test_without_fake_switch_start_goes_to_github(run, monkeypatch, tmp_path):
    monkeypatch.delenv("WATCHDOG_GITHUB_FAKE", raising=False)
    p = tmp_path / "s.toml"
    p.write_text('[auth.github]\nclient_id = "Iv1.abc"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    code, r, _ = run.anon().get("/auth/github/start")
    assert code == 302 and r.getheader("Location").startswith(webauth.AUTHORIZE_URL)
    p.write_text("", encoding="utf-8")
    sitecfg.reset_for_tests()
    code, r, _ = run.anon().get("/auth/github/start")
    assert code == 302 and r.getheader("Location") == "/login?err=github"


# ── 사외 길 허용(이슈 #2294 판 F 작업 6) ───────────────────────────────

import os
import re

import tracker

from relay_fixture import RelayRun, wait_until


@pytest.fixture
def rrun():
    r = RelayRun()
    yield r
    r.close()


def _relay_log():
    try:
        with open(os.path.join(os.path.dirname(tracker.DB_PATH), "relay.log"), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _hub_info(run):
    return run.relay.HUB.info(run.alice)


def test_token_rows_show_grant_button_and_confirm(rrun):
    me = rrun.login(rrun.alice)
    code, _, text = me.get("/token")
    assert code == 200 and "사외 길 허용" in text and 'action="/token/relay/ask"' in text and "거두기" not in text
    code, _, confirm = me.post("/token/relay/ask", {"token_id": str(rrun.tid_a)})
    assert code == 200
    assert "타워" in confirm and "PC 의 콘솔을 사외에서" in confirm and "/c/alice/" in confirm
    assert 'action="/token/relay/grant"' in confirm and f'name="token_id" value="{rrun.tid_a}"' in confirm
    assert rrun.grant_rows() == []                # 확인 화면은 쓰지 않는다


def test_grant_writes_row_and_log(rrun):
    me = rrun.login(rrun.alice)
    n = _relay_log().count("alice grant 타워")
    assert me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})[0] == 303
    assert rrun.grant_rows() == [{"user_id": rrun.alice, "token_id": rrun.tid_a}]
    assert _relay_log().count("alice grant 타워") == n + 1
    _, _, text = me.get("/token")
    assert "사외 길 허용됨" in text and 'action="/token/relay/revoke"' in text and "거두기" in text
    assert rrun.conn.execute("SELECT COUNT(*) FROM team_change").fetchone()[0] == 0     # 일지 행 없음


def test_grant_other_token_replaces_and_closes_old_link(rrun):
    tid2, _tok2 = conntoken.issue(rrun.conn, rrun.alice, "노트북")
    me = rrun.login(rrun.alice)
    me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    console = rrun.console(rrun.tok_a)
    assert console.status == 101 and wait_until(lambda: _hub_info(rrun))
    _, _, confirm = me.post("/token/relay/ask", {"token_id": str(tid2)})
    assert "닫힌다" in confirm
    assert me.post("/token/relay/grant", {"token_id": str(tid2)})[0] == 303
    assert rrun.grant_rows() == [{"user_id": rrun.alice, "token_id": tid2}]
    assert console.closed.wait(5) and _hub_info(rrun) is None


def test_revoke_deletes_row_closes_link_and_logs(rrun):
    me = rrun.login(rrun.alice)
    me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    console = rrun.console(rrun.tok_a)
    assert console.status == 101 and wait_until(lambda: _hub_info(rrun))
    assert me.post("/token/relay/revoke", {})[0] == 303
    assert rrun.grant_rows() == []
    assert console.closed.wait(5) and _hub_info(rrun) is None
    assert "alice revoke 타워" in _relay_log()
    assert me.post("/token/relay/revoke", {})[0] == 303        # 이미 없어도 멱등


def test_grant_rejects_bearer(rrun):
    nocookie = rrun.login(rrun.alice)
    nocookie.cookie = ""
    for path in ("/token/relay/grant", "/token/relay/ask"):
        code, _, _ = nocookie.req("POST", path, {"token_id": str(rrun.tid_a)},
                                  headers={"Authorization": f"Bearer {rrun.tok_a}"})
        assert code == 403
    assert rrun.grant_rows() == []


def test_grant_needs_csrf(rrun):
    me = rrun.login(rrun.alice)
    assert me.post("/token/relay/grant", {"token_id": str(rrun.tid_a), "token": "틀림"}, csrf=False)[0] == 403
    assert me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)}, csrf=False)[0] == 403
    assert me.post("/token/relay/ask", {"token_id": str(rrun.tid_a)}, csrf=False)[0] == 403
    assert rrun.grant_rows() == []
    rrun.grant(rrun.alice, rrun.tid_a)
    assert me.post("/token/relay/revoke", {}, csrf=False)[0] == 403
    assert len(rrun.grant_rows()) == 1


def test_grant_rejects_other_persons_token(rrun):
    bob = rrun.login(rrun.bob)
    code, _, text = bob.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    assert code == 404 and "허용할 수 있는 내 토큰이 아니다" in text
    assert bob.post("/token/relay/ask", {"token_id": str(rrun.tid_a)})[0] == 404
    assert bob.post("/token/relay/grant", {"token_id": "x"})[0] == 404
    assert rrun.grant_rows() == []
    conntoken.revoke(rrun.conn, rrun.alice, rrun.tid_a)             # 폐기된 내 토큰도 허용 못 한다
    assert rrun.login(rrun.alice).post("/token/relay/grant", {"token_id": str(rrun.tid_a)})[0] == 404
    assert rrun.grant_rows() == []


def test_root_relay_line_three_states(rrun):
    me, bob = rrun.login(rrun.alice), rrun.login(rrun.bob)
    _, _, text = me.get("/")
    assert "허용 안 함 — " in text and 'href="/token"' in text
    me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    _, _, text = me.get("/")
    assert "허용됨(타워), 콘솔이 켜지 않음" in text and "열기" not in text
    console = rrun.console(rrun.tok_a)
    assert console.status == 101 and wait_until(lambda: _hub_info(rrun))
    _, _, text = me.get(portal.ADMIN_HOME)
    assert re.search(r'이어짐\(타워, [^)]+부터\) — <a href="/c/alice/">열기</a>', text)
    _, _, other = bob.get("/")
    assert "허용 안 함" in other and "타워" not in other and "/c/alice/" not in other


# ── 서버 첫 주소 → 내 콘솔(이슈 #20046) ────────────────────────────────

def _linked(rrun):
    me = rrun.login(rrun.alice)
    me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})
    console = rrun.console(rrun.tok_a)
    assert console.status == 101 and wait_until(lambda: _hub_info(rrun))
    return me


def test_root_sends_linked_person_to_own_console_only(rrun):
    me = _linked(rrun)
    code, r, _ = me.get("/")
    assert code == 302 and r.getheader("Location") == "/c/alice/" and r.getheader("Cache-Control") == "no-store"
    assert rrun.login(rrun.bob).get("/")[0] == 200                  # 콘솔이 안 이어진 사람은 첫 화면


def test_root_stays_with_reason_after_link_is_gone(rrun):
    me = _linked(rrun)
    me.post("/token/relay/revoke", {})
    assert wait_until(lambda: _hub_info(rrun) is None)
    code, _, text = me.get("/")
    assert code == 200 and "허용 안 함" in text
    assert me.post("/settings", {"key": "relay.enabled", "value": "0"})[0] == 303
    code, _, text = me.get("/")
    assert code == 200 and "서버의 사외 길이 꺼져 있음" in text


def test_admin_home_never_bounces_and_header_points_there(rrun):
    me = _linked(rrun)
    for path in (portal.ADMIN_HOME, "/repos", "/settings"):
        code, _, text = me.get(path)
        assert code == 200 and f'class="brand" href="{portal.ADMIN_HOME}"' in text


def test_login_round_trip_keeps_root_and_admin_home_apart(run):
    for path in ("/", portal.ADMIN_HOME):
        code, r, _ = run.anon().get(path)
        assert code == 302
        nxt = urllib.parse.parse_qs(urllib.parse.urlsplit(r.getheader("Location")).query)["next"]
        assert nxt == [path] and webauth.safe_next(nxt[0]) == path


# ── 관리자만(이슈 #20049) ─────────────────────────────────────────────

ADMIN_SCREENS = ("/repos", "/projects", "/settings", "/people")
ADMIN_POSTS = tuple((p, f) for p, f in POSTS if not p.startswith(("/token", "/logout"))) + (
    ("/people/admin", {"id": "4", "on": "1"}),)                 # 4 = bob — 팀원이 스스로를 올리는 길


def _person(run, uid):
    c = db.connect()
    try:
        return people_srv.get(c, uid)
    finally:
        c.close()


def test_admin_posts_cover_every_admin_route():
    """관리 화면에 POST 길이 늘면 아래 거절 시험에도 들어야 한다."""
    want = {r.pattern for r in portal.routes() if r.method == "POST" and r.pattern.startswith(ADMIN_SCREENS)}
    assert want == {p for p, _f in ADMIN_POSTS}


def test_member_sees_only_own_token_screen(run):
    people_srv.set_admin(run.conn, run.alice, True)
    bob = run.login(run.bob)
    for path in ("/", "/?admin=1", "/token"):
        code, _, text = bob.get(path)
        assert code == 200 and 'href="/token"' in text, path
        for p in ADMIN_SCREENS:
            assert f'href="{p}"' not in text, (path, p)
    assert "관리자(alice)" in bob.get("/")[2]
    alice = run.login(run.alice).get("/")[2]
    assert all(f'href="{p}"' in alice for p in ADMIN_SCREENS + ("/token",)) and "관리자가 없어" not in alice


@pytest.mark.parametrize("path", ADMIN_SCREENS)
def test_member_get_of_admin_screen_is_403_with_reason(run, path):
    people_srv.set_admin(run.conn, run.alice, True)
    code, _, text = run.login(run.bob).get(path)
    assert code == 403 and "관리자만 쓰는 화면" in text and "alice" in text
    assert "<form" not in text.split("<main>")[1]
    assert run.login(run.alice).get(path)[0] == 200


@pytest.mark.parametrize("path,form", ADMIN_POSTS)
def test_member_post_to_admin_route_is_403_and_writes_nothing(run, path, form):
    people_srv.set_admin(run.conn, run.alice, True)
    bob = run.login(run.bob)
    before, people_before = run.journal(), people_srv.list_people(run.conn)
    code, _, text = bob.post(path, form)
    assert code == 403 and "관리자만 쓰는 화면" in text
    assert run.journal() == before and people_srv.list_people(run.conn) == people_before


def test_member_keeps_token_and_logout(run):
    people_srv.set_admin(run.conn, run.alice, True)
    bob = run.login(run.bob)
    code, _, text = bob.post("/token/new", {"label": "타워"})
    assert code == 200 and "wdc_" in text
    tid = conntoken.list_for(run.conn, run.bob)[0]["id"]
    assert bob.post("/token/relay/ask", {"token_id": tid})[0] == 200
    assert bob.post("/token/relay/grant", {"token_id": tid})[0] == 303
    assert bob.post("/token/relay/revoke", {})[0] == 303
    assert bob.post("/token/revoke", {"id": tid})[0] == 303
    assert bob.post("/logout", {})[0] == 303


def test_without_any_admin_everyone_manages_until_first_is_named(run):
    """역할을 안 쓰던 서버를 올린 직후 — 아무도 못 들어가는 순간이 없고, 첫 관리자를 정하면 그때부터 갈린다."""
    bob, _alice = run.login(run.bob), run.login(run.alice)
    assert "아직 관리자가 없어" in bob.get("/")[2] and "아직 관리자가 없어" in bob.get("/people")[2]
    before = run.journal()
    code, r, _ = bob.post("/people/admin", {"id": run.alice, "on": "1"})
    assert code == 303 and r.getheader("Location") == portal.ADMIN_HOME      # 남을 정했으니 나는 이제 팀원이다
    (row,) = run.journal()[len(before):]
    assert (row["entity"], row["op"], row["entity_id"], row["by_login"], row["via"]) == (
        "person", "upsert", "alice", "bob", "web")
    assert json.loads(row["fields"]) == ["role"] and set(json.loads(row["data"])) == {"login", "name", "disabled"}
    assert bob.get("/people")[0] == 403 and run.login(run.alice).get("/people")[0] == 200


def test_admin_names_and_drops_admins_but_not_the_last(run):
    people_srv.set_admin(run.conn, run.alice, True)
    alice = run.login(run.alice)
    for path, form in (("/people/admin", {"id": run.alice, "on": "0"}), ("/people/toggle", {"id": run.alice, "off": "1"})):
        before = run.journal()
        code, _, text = alice.post(path, form)
        assert code == 409 and "마지막 관리자" in text, path
        assert run.journal() == before
    me = _person(run, run.alice)
    assert me["admin"] and not me["disabled"]
    run.login(run.bob)
    assert alice.post("/people/admin", {"id": run.bob, "on": "1"})[0] == 303 and _person(run, run.bob)["admin"]
    before = run.journal()
    assert alice.post("/people/admin", {"id": run.bob, "on": "1"})[0] == 303 and run.journal() == before   # 이미 그 상태
    code, r, _ = alice.post("/people/admin", {"id": run.alice, "on": "0"})
    assert code == 303 and r.getheader("Location") == portal.ADMIN_HOME and not _person(run, run.alice)["admin"]
    assert alice.get("/settings")[0] == 403                                  # 산 세션도 다음 요청부터 팀원이다


def test_disabled_admin_does_not_count_as_the_other_admin(run):
    for uid in (run.alice, run.bob):
        people_srv.set_admin(run.conn, uid, True)
    people_srv.set_disabled(run.conn, run.bob, True)
    code, _, text = run.login(run.alice).post("/people/admin", {"id": run.alice, "on": "0"})
    assert code == 409 and "마지막 관리자" in text


@pytest.mark.parametrize("named", [False, True])
def test_portal_names_only_people_who_have_logged_in_and_are_on(run, named):
    """잘못 적은 아이디나 꺼진 사람을 정하면 나머지가 모두 막히고 포털에서 못 되돌린다 — 관리자가 있든 없든 거절하고 단추도 없다."""
    if named:
        people_srv.set_admin(run.conn, run.alice, True)
    alice = run.login(run.alice)
    typo = people_srv.add(run.conn, "carl-typo")["id"]
    run.login(run.bob)
    people_srv.set_disabled(run.conn, run.bob, True)
    before = run.journal()
    for uid, why in ((typo, "로그인한 적이 없다"), (run.bob, "꺼져 있다")):
        code, _, text = alice.post("/people/admin", {"id": uid, "on": "1"})
        assert code == 409 and why in text and not _person(run, uid)["admin"]
    assert run.journal() == before
    text = alice.get("/people")[2]
    assert text.count('action="/people/admin"') == 1 and text.count('action="/people/toggle"') == 3


def test_member_token_reads_the_sync_api(run):
    people_srv.set_admin(run.conn, run.alice, True)
    _tid, token = conntoken.issue(run.conn, run.bob, "타워")
    major, minor = app.version_pair()
    for p in ("me", "repos", "projects", "settings", "people", "changes?after=0"):
        code, _, text = run.anon().get(f"/api/v1/{p}", headers={"Authorization": f"Bearer {token}",
                                                                "X-Watchdog-Version": f"{major}.{minor}"})
        assert code == 200, (p, text)


@pytest.mark.parametrize("form,code", [({"id": "x", "on": "1"}, 400), ({"id": "2", "on": ""}, 400),
                                       ({"id": "999", "on": "1"}, 404)])
def test_person_admin_rejects_bad_forms(run, form, code):
    assert run.login(run.alice).post("/people/admin", form)[0] == code


def test_member_relay_line_points_at_admin_not_settings(run):
    people_srv.set_admin(run.conn, run.alice, True)
    text = run.login(run.bob).get("/")[2]
    assert "사외 길이 꺼져 있음 — 관리자(alice)가 켠다" in text


def test_member_root_still_goes_to_linked_console(rrun):
    people_srv.set_admin(rrun.conn, rrun.bob, True)
    alice = _linked(rrun)
    code, r, _ = alice.get("/")
    assert code == 302 and r.getheader("Location") == "/c/alice/"
    assert alice.get("/settings")[0] == 403
