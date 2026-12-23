"""포털 아홉 화면과 팀 설정(이슈 #2294 판 B 작업 6, 3.8·3.9).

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


SCREENS = ("/", "/asks", "/repos", "/projects", "/settings", "/people", "/install", "/app", "/token", "/share")


@pytest.mark.parametrize("path", SCREENS)
def test_each_screen_renders_for_a_logged_in_person(run, path):
    code, r, text = run.login(run.alice).get(path)
    assert code == 200, text
    assert r.getheader("Content-Type").startswith("text/html")
    assert r.getheader("Cache-Control") == "no-store"
    assert "alice" in text and "로그아웃" in text
    for p in ("/asks", "/repos", "/projects", "/settings", "/people", "/install", "/app", "/token", "/share"):
        assert f'href="{p}"' in text                      # 머리의 아홉 화면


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
    ("/settings/console/clear", {"key": "launch.effort"}),
    ("/settings/console/restore", {"key": "launch.effort"}),
    ("/people/add", {"login": "carol"}),
    ("/people/toggle", {"id": "2", "off": "1"}),
    ("/people/rename", {"id": "2", "name": "새 이름"}),
    ("/people/delete/ask", {"id": "3"}),
    ("/people/delete", {"id": "3"}),
    ("/asks/new", {"op_id": "op-1"}),
    ("/install/new", {"label": "타워"}),
    ("/app/link", {"label": "외주"}),
    ("/app/link/off", {"id": "1"}),
    ("/token/new", {"label": "타워"}),
    ("/token/revoke", {"id": "1"}),
    ("/share/add", {"key": "ab" * 16, "path": "", "name": "표", "to": "team", "days": "7"}),
    ("/share/off", {"id": "1"}),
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
    for table in ("conn_token", "relay_share", "app_link"):
        assert run.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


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
    assert [k.key for k in settings.KEYS] == ["team.label", "team.version_lag", "team.console_keeper", "relay.enabled",
                                             "usage.visibility", "install.release"]
    assert settings.rows(run.conn) == [{"key": "team.label", "value": "팀"},
                                       {"key": "team.version_lag", "value": "2"},
                                       {"key": "team.console_keeper", "value": ""},
                                       {"key": "relay.enabled", "value": "0"},
                                       {"key": "usage.visibility", "value": "senders"},
                                       {"key": "install.release", "value": "0"}]
    import tracker
    tracker.setting_set(run.conn, "team.version_lag", "99")             # 손으로 고친 꼴 밖 값은 기본값으로 읽는다
    assert settings.get(run.conn, "team.version_lag") == 2


def test_usage_visibility_is_a_choice_line_with_three_options(run):
    me = run.login(run.alice)
    text = me.get("/settings")[2]
    row = next(r for r in text.split('<div class="row">') if "<code>usage.visibility</code>" in r)
    assert "팀 사용량 보기" in row and "지금 값: 보낸 사람끼리" in row
    assert re.findall(r'<option value="([^"]*)"( selected)?>', row) == [("senders", " selected"), ("admins", ""),
                                                                       ("totals", "")]
    n = len(run.journal())
    assert me.post("/settings", {"key": "usage.visibility", "value": "admins"})[0] == 303
    assert _one_row(run, n, "setting", "usage.visibility")[0] == {"key": "usage.visibility", "value": "admins"}
    assert "지금 값: 관리자만" in me.get("/settings")[2]
    n = len(run.journal())
    assert me.post("/settings", {"key": "usage.visibility", "value": "everyone"})[0] == 400
    assert len(run.journal()) == n


# ── 관제소 담당자(이슈 #20110 판단 51) ─────────────────────────────────

KEEPER = "team.console_keeper"


def _keeper_row(me):
    """팀 설정 화면의 「관제소 담당자」 줄 → (글 전체, [(값, 골라졌나)])."""
    text = me.get("/settings")[2]
    row = next(r for r in text.split('<div class="row">') if f"<code>{KEEPER}</code>" in r)
    return row, [(v, bool(on)) for v, on in re.findall(r'<option value="([^"]*)"( selected)?>', row)]


def test_keeper_is_picked_among_people_turned_on(run):
    people_srv.add(run.conn, "carol", name="캐럴")
    people_srv.set_disabled(run.conn, run.bob, True)
    me = run.login(run.alice)
    row, opts = _keeper_row(me)
    assert "관제소 담당자" in row and "지금 값: 정하지 않음" in row
    assert opts == [("", True), ("alice", False), ("carol", False)]
    n = len(run.journal())
    assert me.post("/settings", {"key": KEEPER, "value": "Carol"})[0] == 303       # 저장은 사람 목록의 꼴로
    data, _ = _one_row(run, n, "setting", KEEPER)
    assert data == {"key": KEEPER, "value": "carol"}
    row, opts = _keeper_row(me)
    assert "지금 값: carol" in row and opts == [("", False), ("alice", False), ("carol", True)]
    n = len(run.journal())
    assert me.post("/settings", {"key": KEEPER, "value": ""})[0] == 303             # 비울 수 있다
    assert _one_row(run, n, "setting", KEEPER)[0] == {"key": KEEPER, "value": ""}


def test_keeper_rejects_anyone_not_turned_on(run):
    people_srv.set_disabled(run.conn, run.bob, True)
    me = run.login(run.alice)
    n = len(run.journal())
    for value in ("bob", "nobody", "a b", "x" * 60):
        code, _, text = me.post("/settings", {"key": KEEPER, "value": value})
        assert code == 400 and "관제소 담당자" in text and 'class="card err"' in text, value
    assert len(run.journal()) == n and settings.get(run.conn, KEEPER) == ""


def test_keeper_turned_off_later_is_shown_as_off_and_not_pickable(run):
    """끄기와 지우기는 설정을 안 고친다(한 쓰기 = 일지 한 행) — 값은 남고 콘솔이 없는 것으로 본다. 화면은 그렇다고 말한다."""
    me = run.login(run.alice)
    assert me.post("/settings", {"key": KEEPER, "value": "bob"})[0] == 303
    n = len(run.journal())
    people_srv.set_disabled(run.conn, run.bob, True)
    row, opts = _keeper_row(me)
    assert "bob(켜진 사람이 아님" in row and opts == [("", True), ("alice", False)]
    assert settings.get(run.conn, KEEPER) == "bob" and len(run.journal()) == n


def test_only_the_keeper_key_takes_an_empty_value():
    assert [k.key for k in settings.KEYS if k.allow_empty] == [KEEPER]
    assert settings.parse(KEEPER, "  ") == ""
    with pytest.raises(ValueError):
        settings.parse("team.label", "  ")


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


def test_token_form_offers_a_kind_and_an_ask_token_shows_the_login_lines(run, monkeypatch):
    """발급 폼에 갈래(연결 토큰·요청 토큰)가 있다. 요청 토큰의 발급 응답은 site.toml 안내 대신 서버 주소가 든 로그인 두 줄(파이썬, 윈도우)이고,
    목록 줄에는 알약 「요청 토큰」이 서며 「도메인으로 열기 허용」 단추는 없다. 요청 토큰으로는 허용 확인도 못 연다."""
    monkeypatch.setenv("WATCHDOG_OPS", 'https://team.example/wd?a=1&b="2')
    me = run.login(run.alice)
    _, _, form_page = me.get("/token")
    assert 'name="scope"' in form_page and "연결 토큰" in form_page and "요청 토큰" in form_page
    code, _, text = me.post("/token/new", {"label": "터미널", "scope": "ask"})
    assert code == 200 and "새 요청 토큰" in text and "team-ask login" not in text
    tail = ".claude-shared/skills/team-ask/team_ask.py login --url https://team.example/wd?a=1&amp;b=&quot;2"     # 주소는 이스케이프한다
    boxes = re.findall(r'<div class="copy"><textarea readonly[^>]*>\n([^<]*)</textarea><button type="button" onclick="[^"]+">복사</button>', text)
    assert boxes == ["python3 " + tail, "py " + tail]
    assert "윈도우" in text and "EdgeSquare 저장소 폴더" in text
    assert "site.toml" not in text and "watchdog team check" not in text and "team-token" not in text
    row = run.conn.execute("SELECT id, scope FROM conn_token").fetchone()
    assert row["scope"] == "ask"
    _, _, again = me.get("/token")
    assert "요청 토큰</span>" in again and "도메인으로 열기 허용" not in again and 'action="/token/relay/ask"' not in again
    assert me.post("/token/relay/ask", {"token_id": str(row["id"])})[0] == 404
    assert me.post("/token/relay/grant", {"token_id": str(row["id"])})[0] == 404
    assert me.post("/token/new", {"label": "x", "scope": "admin"})[0] == 400
    code, _, plain = me.post("/token/new", {"label": "타워", "scope": ""})                 # 갈래 없이 낸 것은 연결 토큰
    assert code == 200 and "새 연결 토큰" in plain and "watchdog team check" in plain and "team_ask.py" not in plain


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


# ── 도메인으로 열기 허용(이슈 #2294 판 F 작업 6) ───────────────────────────────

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
    assert code == 200 and "도메인으로 열기 허용" in text and 'action="/token/relay/ask"' in text and "거두기" not in text
    code, _, confirm = me.post("/token/relay/ask", {"token_id": str(rrun.tid_a)})
    assert code == 200
    assert "타워" in confirm and "PC 의 콘솔을 <code>" in confirm and "/c/alice/" in confirm
    assert 'action="/token/relay/grant"' in confirm and f'name="token_id" value="{rrun.tid_a}"' in confirm
    assert rrun.grant_rows() == []                # 확인 화면은 쓰지 않는다


def test_grant_writes_row_and_log(rrun):
    me = rrun.login(rrun.alice)
    n = _relay_log().count("alice grant 타워")
    assert me.post("/token/relay/grant", {"token_id": str(rrun.tid_a)})[0] == 303
    assert rrun.grant_rows() == [{"user_id": rrun.alice, "token_id": rrun.tid_a}]
    assert _relay_log().count("alice grant 타워") == n + 1
    _, _, text = me.get("/token")
    assert "도메인으로 열기 허용됨" in text and 'action="/token/relay/revoke"' in text and "거두기" in text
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
    assert "허용됨(타워), 콘솔이 켜지 않음" in text and "열기</a>" not in text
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
    assert code == 200 and "팀 서버의 「도메인으로 열기」가 꺼져 있음" in text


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
ADMIN_POSTS = tuple((p, f) for p, f in POSTS if not p.startswith(("/asks", "/install", "/app", "/token", "/share", "/logout"))) + (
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


def test_member_sees_only_the_open_screens(run):
    people_srv.set_admin(run.conn, run.alice, True)
    bob = run.login(run.bob)
    for path in ("/", "/?admin=1", "/token"):
        code, _, text = bob.get(path)
        assert code == 200 and all(f'href="{p}"' in text for p in ("/asks", "/install", "/app", "/token", "/share")), path
        for p in ADMIN_SCREENS:
            assert f'href="{p}"' not in text, (path, p)
    assert "관리자(alice)" in bob.get("/")[2]
    alice = run.login(run.alice).get("/")[2]
    assert all(f'href="{p}"' in alice for p in ADMIN_SCREENS + ("/install", "/app", "/token", "/share")) and "관리자가 없어" not in alice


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
    assert "「도메인으로 열기」가 꺼져 있음 — 관리자(alice)가 켠다" in text


def test_member_root_still_goes_to_linked_console(rrun):
    people_srv.set_admin(rrun.conn, rrun.bob, True)
    alice = _linked(rrun)
    code, r, _ = alice.get("/")
    assert code == 302 and r.getheader("Location") == "/c/alice/"
    assert alice.get("/settings")[0] == 403


# ── 보여 주는 중 `/share`(이슈 #20059 판 4) ────────────────────────────

import html
import time

from server import relay, relayticket, share

KEY = "ab" * 16
ASK = "/share?key=" + KEY + "&path=a%2Fb.html&name=%ED%91%9C"
SHARE_FORM = {"key": KEY, "path": "a/b.html", "name": "표", "to": "team", "days": "7"}


def _shares():
    c = db.connect()
    try:
        return [dict(r) for r in c.execute("SELECT * FROM relay_share ORDER BY id")]
    finally:
        c.close()


def _add_share(client, **form):
    """확인 화면의 폼을 낸다 → 새 공유 번호."""
    code, r, text = client.post("/share/add", {**SHARE_FORM, **form})
    assert code == 303, text
    return int(re.fullmatch(r"/share\?new=(\d+)", r.getheader("Location")).group(1))


def _main(text):
    return text.split("<main>", 1)[1]


def test_share_login_round_trip_keeps_the_query(run, fake_site):
    people_srv.add(run.conn, webauth.FAKE_GITHUB_USER["login"])
    anon = run.anon()
    code, r, _ = anon.get(ASK)
    assert code == 302
    nxt = urllib.parse.parse_qs(urllib.parse.urlsplit(r.getheader("Location")).query)["next"]
    assert nxt == [ASK]
    _, _, text = anon.get(r.getheader("Location"))                      # 로그인 화면 → GitHub → 되돌아온 곳
    start = html.unescape(re.search(r'href="(/auth/github/start[^"]*)"', text).group(1))
    _, r, _ = anon.get(start)
    code, r, _ = Client(run.port, _cookie(r, webauth.OAUTH_COOKIE)).get(r.getheader("Location"))
    assert code == 302 and r.getheader("Location") == ASK
    assert anon.get("/token")[1].getheader("Location") == "/login?next=%2Ftoken"


def test_member_opens_and_uses_the_share_screen(run):
    people_srv.set_admin(run.conn, run.alice, True)
    bob = run.login(run.bob)
    code, _, text = bob.get("/share")
    assert code == 200 and re.search(r'<a href="/share" class=on aria-current="page">보여 주는 중</a>', text)
    assert "내 콘솔의 「보여 주는 화면」에서 고른다" in text and 'action="/share/add"' not in text
    _add_share(bob, to=str(run.alice))
    assert [(s["owner_id"], s["to_user"]) for s in _shares()] == [(run.bob, run.alice)]


def test_share_confirm_writes_nothing_and_has_two_forms(run):
    off = people_srv.add(run.conn, "carol", name="Carol")["id"]
    people_srv.set_disabled(run.conn, off, True)
    code, _, text = run.login(run.alice).get(ASK)
    body = _main(text)
    assert code == 200 and _shares() == []
    assert re.search(rf'<a [^>]*href="/c/alice/show/{KEY}/a/b\.html"[^>]*target="_blank"[^>]*>먼저 열어 본다</a>', body)
    assert "이름은 링크를 만든 쪽이 적은 글이다. 무엇이 열리는지 먼저 열어 확인한다" in body
    team, link = re.findall(r'<form [^>]*action="/share/add">(.*?)</form>', body, re.S)
    for f in (team, link):
        assert f'name="key" value="{KEY}"' in f and 'name="path" value="a/b.html"' in f and 'name="name" value="표"' in f
    people_opts = re.findall(r'<option value="([^"]*)"', re.search(r'<select name="to".*?</select>', team, re.S).group(0))
    assert people_opts == ["", "team", str(run.bob)]                    # 나와 꺼진 사람은 없다
    assert re.findall(r'<option value="(\d+)"( selected)?>', team.split('name="days"')[1]) == [
        ("1", ""), ("7", " selected"), ("30", "")]
    assert re.findall(r'<option value="(\d+)"( selected)?>', link.split('name="days"')[1]) == [("1", " selected"), ("7", "")]
    assert '<input type="checkbox" name="write" value="1">' in team and "로그인과 저장도 허용" in team
    assert "개발 슬롯처럼 로그인해야 보이는 서버에만 켠다. 켜면 받는 사람이 그 서버에 쓸 수 있다" in team
    assert 'name="write"' not in link and 'name="to" value="link"' in link
    assert "주소를 가진 사람은 누구나 기한까지 연다. 보기만 된다" in body
    assert "새로 만들면 전에 보낸 링크는 열리지 않는다" in body


def test_share_add_lists_the_new_row_first_with_its_address(run, monkeypatch):
    monkeypatch.setenv("WATCHDOG_OPS", "https://ops.example.test/wd")
    me = run.login(run.alice)
    before, now = run.journal(), time.time()
    person = _add_share(me, to=str(run.bob), write="1", days="30")
    team = _add_share(me, name="둘째")
    link = _add_share(me, to="link", days="1")
    rows = {s["id"]: s for s in _shares()}
    assert [(rows[i]["kind"], rows[i]["can_write"]) for i in (person, team, link)] == [("person", 1), ("team", 0), ("link", 0)]
    assert abs(rows[person]["expires"] - now - 30 * 86400) < 60
    assert run.journal() == before                                      # 변경 일지에는 안 남는다
    share.touch(team, now)
    items = _main(me.get(f"/share?new={person}")[2]).split('<div class="row share">')[1:]
    assert [re.search(r'name="id" value="(\d+)"', i).group(1) for i in items] == [str(i) for i in (person, link, team)]
    assert "허용했다 — 이 주소를 보낸다" in items[0] and all("허용했다" not in i for i in items[1:])
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[person]["expires"]))
    assert "bob" in items[0] and stamp in items[0] and "아직 안 엶" in items[0] and "로그인과 저장 허용" in items[0]
    assert "링크를 가진 사람" in items[1] and "로그인과 저장 허용" not in items[1]
    assert "팀 모두" in items[2] and "아직 안 엶" not in items[2] and "둘째" in items[2]
    assert f'value="https://ops.example.test/wd/c/alice/show/{KEY}/a/b.html"' in items[0]
    assert f'value="https://ops.example.test/wd/s/{rows[link]["link"]}/"' in items[1]
    for i in items:
        assert "readonly" in i and ">복사</button>" in i and ">끄기</button>" in i
        assert f'href="/c/alice/show/{KEY}/a/b.html"' in i              # 이름은 내 길로 연다 — 「마지막으로 연 때」를 내가 안 바꾼다
    assert "허용했다" not in me.get("/share?new=x")[2] and me.get("/share?new=" + "9" * 40)[0] == 200
    assert 'class="row share"' not in run.login(run.bob).get(f"/share?new={person}")[2]          # 남의 목록에는 없다


def test_share_shows_the_person_as_name_and_login(run):
    people_srv.rename(run.conn, run.bob, "Bob")
    me = run.login(run.alice)
    _add_share(me, to=str(run.bob))
    assert "Bob(bob)" in me.get("/share")[2] and f'<option value="{run.bob}">Bob(bob)</option>' in me.get(ASK)[2]


def test_share_writes_need_the_cookie_session_and_the_form_token(rrun):
    me = rrun.login(rrun.alice)
    sid = _add_share(me)
    before = _shares()
    bearer = {"Authorization": f"Bearer {rrun.tok_a}"}
    nocookie = rrun.login(rrun.alice)
    nocookie.cookie = ""
    for path, form in (("/share/add", {**SHARE_FORM, "to": str(rrun.bob)}), ("/share/off", {"id": str(sid)})):
        assert nocookie.req("POST", path, form, headers=bearer)[0] == 403
        assert me.post(path, {**form, "token": "틀림"}, csrf=False)[0] == 403
        assert me.post(path, form, csrf=False)[0] == 403
        assert _shares() == before


@pytest.mark.parametrize("form,why", [
    ({"to": "link", "days": "30"}, "기한은 1일·7일"),
    ({"to": "link", "days": "1", "write": "1"}, "쓰기를 허용할 수 없다"),
    ({"to": ""}, "받는 사람을 골라야 한다"),
    ({"to": "x"}, "받는 사람을 골라야 한다"),
    ({"to": "9" * 40}, "받는 사람을 골라야 한다"),
    ({"to": "carol"}, "받는 사람이 없거나 꺼져 있다"),
    ({"to": "me"}, "나 자신에게는"),
    ({"days": "2"}, "기한은 1일·7일·30일"),
    ({"days": ""}, "기한은 1일·7일·30일"),
    ({"key": "XYZ"}, "열쇠 꼴이 아니다"),
    ({"path": "../x"}, "앞부분을 벗어난다"),
    ({"path": "a/%2e%2e/x"}, "앞부분을 벗어난다"),
    ({"path": "a\x01b"}, "제어 문자"),
    ({"path": "a\r\n"}, "제어 문자"),
])
def test_share_add_refusal_keeps_the_card(run, form, why):
    off = people_srv.add(run.conn, "carol")["id"]
    people_srv.set_disabled(run.conn, off, True)
    to = {"carol": str(off), "me": str(run.alice)}.get(form.get("to"))
    sent = {**SHARE_FORM, "name": "넣은 이름", **form, **({"to": to} if to else {})}
    code, _, text = run.login(run.alice).post("/share/add", sent)
    assert code == 400 and why in text and _shares() == []
    body = _main(text)
    assert body.count('action="/share/add"') == 2 and 'name="name" value="넣은 이름"' in body
    assert body.count(f'name="key" value="{sent["key"]}"') == 2
    assert ("먼저 열어 본다</a>" in body) == (not {"key", "path"} & set(form))    # 꼴이 틀린 주소로는 링크를 안 낸다


def test_share_add_refusal_keeps_chosen_values(run):
    _, _, text = run.login(run.alice).post("/share/add", {**SHARE_FORM, "to": "", "days": "30", "write": "1"})
    assert '<option value="30" selected>' in text and 'name="write" value="1" checked' in text


def test_share_confirm_link_cannot_choose_for_the_owner(run):
    """받는 사람, 기한, 쓰기는 사람이 고른다 — 링크를 만든 쪽이 주소로 미리 골라 두지 못한다."""
    me = run.login(run.alice)
    csrf = re.compile(r'name="token" value="[^"]*"')
    plain, loaded = (csrf.sub("", _main(me.get(ASK + q)[2])) for q in ("", "&to=team&days=30&write=1"))
    assert plain == loaded and " checked" not in loaded
    assert _main(me.get(ASK + "&to=link&days=7")[2]).count('<option value="1" selected>') == 1


@pytest.mark.parametrize("query", [
    {"key": KEY, "path": "../x"}, {"key": KEY, "path": "../../issues"}, {"key": KEY, "path": "a\x01b"},
    {"key": KEY, "path": "a\n"}, {"key": "zz", "path": "a"}])
def test_share_confirm_refuses_a_bad_target(run, query):
    code, _, text = run.login(run.alice).get("/share?" + urllib.parse.urlencode(query))
    assert code == 400 and "/c/alice/show/" not in text and 'class="card err"' in text


def test_share_name_is_escaped_everywhere(run):
    me, bad = run.login(run.alice), '"><script>alert(1)</script>'
    _, _, ask = me.get("/share?" + urllib.parse.urlencode({"key": KEY, "path": "", "name": bad}))
    _, _, refused = me.post("/share/add", {**SHARE_FORM, "name": bad, "to": ""})
    _add_share(me, name=bad, path='a"><script>x')
    for text in (ask, refused, me.get("/share")[2]):
        assert "<script" not in text and "&lt;script&gt;" in text


def test_share_off_is_only_mine_and_kills(rrun, monkeypatch):
    killed, real = [], relay.kill_shares
    monkeypatch.setattr(relay, "kill_shares", lambda ids: (killed.append(list(ids)), real(ids)))
    me, bob = rrun.login(rrun.alice), rrun.login(rrun.bob)
    sid = _add_share(me, to=str(rrun.bob))
    killed.clear()
    for bad in (str(sid), "", "x", "9" * 40):
        assert bob.post("/share/off", {"id": bad})[0] == 404
    assert len(_shares()) == 1 and killed == []
    code, r, _ = me.post("/share/off", {"id": str(sid)})
    assert code == 303 and r.getheader("Location") == "/share"
    assert _shares() == [] and killed == [[sid]]
    assert me.post("/share/off", {"id": str(sid)})[0] == 404


NAV = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


def _ticket_of(client):
    code, r, _ = client.get(f"/c/alice/show/{KEY}/a/b.html", headers=NAV)
    assert code == 302
    return re.search(r"/~([0-9a-f]{32})/", r.getheader("Location")).group(1)


def test_allowing_again_leaves_one_row_and_kills_the_old_ticket(rrun, capfd):
    """쓰기를 보기로 낮추면 옛 쓰기 표가 그 자리에서 죽는다 — 안 죽이면 다음 확인까지 저장이 된다."""
    me, bob = rrun.login(rrun.alice), rrun.login(rrun.bob)
    first_id = _add_share(me, to=str(rrun.bob), write="1")
    old = _ticket_of(bob)
    assert relayticket.BOOK.get(old, time.time()).write is True
    again = _add_share(me, to=str(rrun.bob), days="1")
    assert again != first_id and [s["id"] for s in _shares()] == [again]
    assert relayticket.BOOK.get(old, time.time()) is None
    new = _ticket_of(bob)
    assert relayticket.BOOK.get(new, time.time()).write is False
    me.get(ASK)
    log, err = _relay_log(), capfd.readouterr().err
    assert [ln.split(" ", 1)[1] for ln in log.splitlines() if " share " in ln] == ["alice share person 표"] * 2
    assert "POST /share/add" in err
    for secret in (KEY, old, new):                                       # 열쇠와 표는 어느 로그에도 없다
        assert secret not in log and secret not in err


def test_start_share_kills_after_the_commit_and_refuses_an_open_transaction(rrun, monkeypatch):
    fields = dict(key=KEY, path="", name="표", kind="team", to_user=None, days=7, write=False)
    old = relay.start_share(rrun.conn, rrun.alice, **fields)
    seen = []
    monkeypatch.setattr(relay, "kill_shares", lambda ids: seen.append((list(ids), [s["id"] for s in _shares()])))
    new = relay.start_share(rrun.conn, rrun.alice, **fields)
    assert seen == [([old["id"]], [new["id"]])]                          # 끊을 때 다른 연결은 이미 새 행만 본다
    with pytest.raises(RuntimeError, match="tx"), db.tx(rrun.conn):
        relay.start_share(rrun.conn, rrun.alice, **fields)
    assert [s["id"] for s in _shares()] == [new["id"]]


def test_native_controls_follow_the_dark_screen():
    """`color-scheme` 이 없으면 어두운 화면에서 안 고른 라디오와 체크 칸이 하얗게 서고 날짜 칸 그림이 안 보인다(이슈 #20494)."""
    light, dark = portal._CSS.split("@media (prefers-color-scheme: dark)")[:2]
    assert ":root{color-scheme:light;" in light
    assert '{:root:not([data-theme="light"]){color-scheme:dark;' in dark
