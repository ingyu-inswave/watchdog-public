"""팀 콘솔 발사 준비(이슈 #1267 T5·T6) — 판정 함수(`setup_check`)·머리 띠·`/setup` 화면(`setup_page`).

- T5 판정은 사람 하나에 다섯 항목(내 실행기·기본 실행기·저장소 등록·경로 연결·무인 실행 승인)을 낸다. 띠는 팀 모드에서
  쿠키로 로그인한 사람에게, 빠진 항목이 있을 때만 선다. 개인 모드 `ui.page` 출력은 글자 하나도 안 바뀐다.
- T6 `/setup` 은 팀 모드 전용(개인 모드 404)이고, 토큰 발급(평문 한 번 + 설치 한 명령)·기본 고르기·관리자 저장소 등록을
  화면 폼(쿠키 세션 + CSRF)으로 받는다.

격리: 임시 DB 만, 진짜 세션 발사 없음.
"""
import html
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import people
import repos
import setup_check
import setup_page
import tracker
import ui
from test_pool_console import team  # noqa: F401 — 팀 모드 진짜 소켓 콘솔 픽스처를 같이 쓴다


@pytest.fixture(autouse=True)
def _clear_auth():
    yield
    auth.clear()


@pytest.fixture
def team_db(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    tracker.connect().close()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _exec(conn, uid, name="laptop", *, hello=None, beat=True):
    eid, tok = people.executor_new(conn, uid, name)
    if beat:
        conn.execute("UPDATE executor SET last_beat=?, hello=? WHERE id=?",
                     (tracker._now(), json.dumps(hello if hello is not None else {"proto": 1}), eid))
        conn.commit()
    return eid, tok


def _repo(conn, key="edge", github="inswave/edgesquare"):
    repos.add(conn, key, github=github, base="develop")


def _ready(conn, login="alice", role="member", *, skip=True):
    """다섯 항목을 다 갖춘 사람."""
    uid = people.add(conn, login, role=role)
    eid, _ = _exec(conn, uid, hello={"proto": 1, "skip_perm_prompt_ok": skip, "allow_skip_perms": True})
    people.set_default_executor(conn, uid, eid)
    if not repos.get(conn, "edge"):
        _repo(conn)
    repos.bind(conn, "edge", eid, "~/git/EdgeSquare")
    return uid, eid


def _states(st):
    return {k: v["state"] for k, v in st["items"].items()}


# ── T5 판정 ────────────────────────────────────────────────────────────────

def test_nothing_set_up(team_db, conn):
    uid = people.add(conn, "alice")
    st = setup_check.check(conn, uid)
    assert _states(st) == {"executor": "missing", "default": "missing", "repo": "missing",
                           "path": "wait", "perm": "wait"}
    assert setup_check.missing(st) == ["executor", "default", "repo"]


def test_issued_but_never_connected_executor_is_missing(team_db, conn):
    """토큰만 발급하고 설치하지 않은 실행기 — 맥박·hello 가 없으면 「내 실행기」는 아직 빠짐이다."""
    uid = people.add(conn, "alice")
    _exec(conn, uid, beat=False)
    st = setup_check.check(conn, uid)
    assert st["items"]["executor"]["state"] == "missing"
    assert "설치" in st["items"]["executor"]["detail"]


def test_all_ready_has_nothing_missing(team_db, conn):
    uid, _eid = _ready(conn)
    st = setup_check.check(conn, uid)
    assert set(_states(st).values()) == {"ok"}
    assert setup_check.missing(st) == []


def test_revoked_default_is_missing(team_db, conn):
    uid, eid = _ready(conn)
    people.executor_revoke(conn, eid, by=uid)
    st = setup_check.check(conn, uid)
    assert st["items"]["executor"]["state"] == "missing"       # 남은 실행기가 없다
    assert st["items"]["default"]["state"] == "missing"     # 폐기가 기본 칸을 비운다(`people.executor_revoke`)
    # 옛 DB 처럼 기본 칸이 폐기된 실행기를 가리키고 남은 경우
    conn.execute("UPDATE user SET default_executor=? WHERE id=?", (eid, uid))
    conn.commit()
    assert "폐기" in setup_check.check(conn, uid)["items"]["default"]["detail"]


def test_path_unbound_on_default_executor(team_db, conn):
    uid = people.add(conn, "alice")
    eid, _ = _exec(conn, uid, hello={"skip_perm_prompt_ok": True})
    people.set_default_executor(conn, uid, eid)
    _repo(conn)
    st = setup_check.check(conn, uid)
    assert st["items"]["path"]["state"] == "missing"
    assert st["unbound"] == ["edge"]
    repos.bind(conn, "edge", eid, "~/git/EdgeSquare")
    assert setup_check.check(conn, uid)["items"]["path"]["state"] == "ok"


def test_path_checks_first_enabled_repo_when_default_key_unregistered(team_db, conn):
    """기본 저장소 키(시험 자리 `edge`)가 등록에 없으면 켜진 첫 등록 키를 본다."""
    uid = people.add(conn, "alice")
    eid, _ = _exec(conn, uid)
    people.set_default_executor(conn, uid, eid)
    _repo(conn, "app", "o/app")
    assert setup_check.check(conn, uid)["repo_key"] == "app"
    repos.bind(conn, "app", eid, "~/git/app")
    assert setup_check.check(conn, uid)["items"]["path"]["state"] == "ok"


def test_disabled_repo_does_not_count(team_db, conn):
    uid, _ = _ready(conn)
    repos.set_enabled(conn, "edge", False)
    assert setup_check.check(conn, uid)["items"]["repo"]["state"] == "missing"


def test_skip_perm_false_is_missing_and_absent_is_unknown(team_db, conn):
    uid, eid = _ready(conn, skip=False)
    st = setup_check.check(conn, uid)
    assert st["items"]["perm"]["state"] == "missing" and st["perm"] is False
    # 옛 실행기 — hello 에 칸이 없다: 모름이고 빠짐으로 세지 않는다
    conn.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"proto": 1}), eid))
    conn.commit()
    st = setup_check.check(conn, uid)
    assert st["items"]["perm"]["state"] == "unknown" and st["perm"] is None
    assert setup_check.missing(st) == []


def test_executor_allow_skip_perms_off_is_missing(team_db, conn):
    """이슈 #1315 — Claude 설정은 승인했어도 실행기 설정이 무인 발사를 끄면(팀원 실행기 기본값) 권한 확인 생략 발사가
    `unattended-off` 로 거절되므로 ⑤ 는 빠짐이고, 상세가 그 칸을 말한다."""
    uid, eid = _ready(conn)
    conn.execute("UPDATE executor SET hello=? WHERE id=?",
                 (json.dumps({"proto": 1, "skip_perm_prompt_ok": True, "allow_skip_perms": False}), eid))
    conn.commit()
    st = setup_check.check(conn, uid)
    assert st["items"]["perm"]["state"] == "missing" and st["perm"] is False
    assert "allow_skip_perms = false" in st["items"]["perm"]["detail"]
    assert "승인 질문" not in st["items"]["perm"]["detail"]
    assert setup_check.missing(st) == ["perm"]
    assert "allow_skip_perms" in setup_check.next_step(st)
    # 두 칸이 다 거짓이면 둘 다 말한다
    conn.execute("UPDATE executor SET hello=? WHERE id=?",
                 (json.dumps({"skip_perm_prompt_ok": False, "allow_skip_perms": False}), eid))
    conn.commit()
    detail = setup_check.check(conn, uid)["items"]["perm"]["detail"]
    assert "승인 질문" in detail and "allow_skip_perms = false" in detail
    # 거짓이 없고 실행기 칸만 없으면(옛 실행기) 모름
    conn.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"skip_perm_prompt_ok": True}), eid))
    conn.commit()
    assert setup_check.check(conn, uid)["items"]["perm"]["state"] == "unknown"


def test_broken_hello_json_is_unknown(team_db, conn):
    uid, eid = _ready(conn)
    conn.execute("UPDATE executor SET hello='{' WHERE id=?", (eid,))
    conn.commit()
    assert setup_check.check(conn, uid)["items"]["perm"]["state"] == "unknown"


# ── T5 띠 ──────────────────────────────────────────────────────────────────

def _login(conn, uid):
    row = people.get(conn, uid)
    auth.bind(auth.Principal(uid, row["role"], "cookie", csrf="c"))


def test_band_lists_missing_with_setup_links_for_member(team_db, conn):
    uid = people.add(conn, "alice")
    _login(conn, uid)
    html = setup_check.band()
    for key in ("executor", "default", "repo"):
        assert f'href="/setup#{key}"' in html
    assert 'href="/setup#path"' not in html and 'href="/setup#perm"' not in html
    assert "관리자가 저장소를 등록해야 한다" in html and "/setup 에서 등록" not in html


def test_band_tells_admin_to_register_on_setup(team_db, conn):
    uid = people.add(conn, "boss", role="admin")
    _login(conn, uid)
    html = setup_check.band()
    assert "/setup 에서 등록" in html and "관리자가 저장소를 등록해야 한다" not in html


def test_band_follows_base_path(team_db, conn, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    uid = people.add(conn, "alice")
    _login(conn, uid)
    assert 'href="/watchdog/setup#executor"' in setup_check.band()


def test_band_empty_when_ready_anon_or_on_setup(team_db, conn):
    uid, _ = _ready(conn)
    _login(conn, uid)
    assert setup_check.band() == ""
    other = people.add(conn, "bo")
    _login(conn, other)
    assert setup_check.band(setup_page.PATH) == ""            # 그 화면 안에서는 띠를 안 그린다
    auth.bind(auth.ANON)
    assert setup_check.band() == ""


def test_band_not_for_session_token_principal(team_db, conn):
    uid = people.add(conn, "alice")
    auth.bind(auth.Principal(uid, "member", "session"))
    assert setup_check.band() == ""


def test_band_swallows_errors(team_db, monkeypatch):
    auth.bind(auth.Principal(1, "member", "cookie", csrf="c"))
    monkeypatch.setattr(setup_check, "check", lambda *a, **kw: 1 / 0)
    assert setup_check.band() == ""


def test_unknown_perm_is_not_flagged_in_band(team_db, conn):
    uid, eid = _ready(conn)
    conn.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"proto": 1}), eid))
    conn.commit()
    _login(conn, uid)
    assert setup_check.band() == ""


def test_page_carries_band_in_team_mode(team_db, conn):
    uid = people.add(conn, "alice")
    _login(conn, uid)
    body = ui.page("이슈", "<p>본문</p>", active="/issues")
    assert 'class="setupband"' in body
    assert body.index('class="setupband"') < body.index("<p>본문</p>")
    assert body.index('<div class="top"') < body.index('class="setupband"')


def test_page_band_hook_error_does_not_break_page(team_db, monkeypatch):
    def boom(active):
        raise RuntimeError("x")
    monkeypatch.setattr(ui, "_BAND_SOURCE", boom)
    assert "<p>본문</p>" in ui.page("이슈", "<p>본문</p>")


def test_personal_page_is_byte_identical(monkeypatch):
    """개인 모드 — 띠 자리를 무엇으로 바꿔 끼워도 `ui.page` 출력이 같다(호출처 205곳 계약)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(ui, "_BAND_SOURCE", None)
    plain = ui.page("이슈", "<p>본문</p>", active="/issues")
    monkeypatch.setattr(ui, "_BAND_SOURCE", lambda active: "<div>BAND</div>")
    assert ui.page("이슈", "<p>본문</p>", active="/issues") == plain


def test_console_wires_band_source():
    assert ui._BAND_SOURCE is setup_check.band


# ── T6 /setup 화면 ─────────────────────────────────────────────────────────

class Person:
    """로그인한 사람 — 쿠키와 그 세션의 CSRF. 폼은 urlencode 로 보낸다."""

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
        status, h, text = self.lc.request("GET", path, self.cookie)
        return status, h, text

    def post(self, path, fields, *, token=None):
        body = urllib.parse.urlencode({"token": self.csrf if token is None else token, **fields}).encode()
        h = {**self.cookie, "Content-Type": "application/x-www-form-urlencoded"}
        return self.lc.request("POST", path, h, body)


@pytest.fixture
def boss(team):
    return Person(team, "boss", "admin")


@pytest.fixture
def mate(team):
    return Person(team, "mate", "member")


def _db(fn):
    c = tracker.connect()
    try:
        return fn(c)
    finally:
        c.close()


def test_personal_mode_setup_is_404(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(setup_page, "page", lambda **kw: pytest.fail("개인 모드에서 팀 화면을 불렀다"))
    from helpers import LiveConsole
    with LiveConsole() as lc:
        status, _h, _t = lc.request("GET", "/setup", {})
        assert status == 404
        status, _h, _t = lc.request("POST", "/setup/token", {"Content-Type": "application/x-www-form-urlencoded"},
                                    b"name=x")
        assert status in (403, 404)


def test_setup_requires_login(team):
    status, headers, _t = team.request("GET", "/setup", {})
    assert status == 302 and "/login" in headers.get("location", "")


def test_member_setup_sections_and_no_register_form(mate):
    status, _h, text = mate.get("/setup")
    assert status == 200
    for key in ("executor", "default", "repo", "path", "perm"):
        assert f'id="{key}"' in text
    assert 'action="/setup/repo"' not in text
    assert "관리자가 등록한다" in text
    assert 'action="/setup/token"' in text
    assert 'class="setupband"' not in text                    # 이 화면 안에서는 띠를 안 그린다


def test_admin_sees_register_form(boss):
    _status, _h, text = boss.get("/setup")
    assert 'action="/setup/repo"' in text and 'name="github"' in text and 'name="base"' in text


def test_issue_token_shows_plaintext_once_with_install_line(mate):
    status, h, text = mate.post("/setup/token", {"name": "laptop"})
    assert status == 200
    assert h.get("cache-control") == "no-store"
    rows = _db(lambda c: people.list_executors(c, owner=mate.uid))
    assert [r["id"] for r in rows] == ["mate-laptop"]
    token = re.search(r"wde_[A-Za-z0-9_-]+", text).group(0)
    assert _db(lambda c: people.executor_by_token(c, token)) is not None
    # 토큰은 제 칸에 따로(복사 단추), 설치 명령에는 없다 — 명령이 셸 기록에 토큰을 남기지 않는다
    assert re.search(r'<pre id="tokenval"><code>' + re.escape(token) + "</code></pre>", text)
    assert 'data-copy="tokenval"' in text
    line = (f"<발행 체크아웃>/bin/executor install --console {config.OPS_SVC_BASE} --repo <저장소 체크아웃>"
            " --default --yes")
    assert setup_page.install_line() == line
    assert re.search(r'<pre id="installcmd"><code>' + re.escape(html.escape(line)) + "</code></pre>", text)
    assert text.count(token) == 1 and "printf" not in text
    # 다시 열면 평문은 없다
    _s, _h, again = mate.get("/setup")
    assert token not in again


def test_issue_token_rejects_bad_csrf(mate):
    status, _h, _t = mate.post("/setup/token", {"name": "laptop"}, token="nope")
    assert status == 403
    assert _db(lambda c: people.list_executors(c, owner=mate.uid)) == []


def test_issue_token_bad_name_shows_error(mate):
    status, _h, text = mate.post("/setup/token", {"name": ""})
    assert status == 400 and "실행기 이름" in text


def test_default_button_sets_default_and_redirects(mate):
    eid = _db(lambda c: _exec(c, mate.uid)[0])
    status, headers, _t = mate.post("/setup/default", {"id": eid})
    assert status == 302 and headers.get("location", "").endswith("/setup#default")
    assert _db(lambda c: people.get(c, mate.uid)["default_executor"]) == eid


def test_default_of_someone_else_is_forbidden(mate, boss):
    eid = _db(lambda c: _exec(c, boss.uid)[0])
    status, _h, _t = mate.post("/setup/default", {"id": eid})
    assert status == 403
    assert _db(lambda c: people.get(c, mate.uid)["default_executor"]) == ""


def test_member_cannot_register_repo(mate):
    status, _h, _t = mate.post("/setup/repo", {"key": "edge", "github": "o/n", "base": "develop"})
    assert status == 403
    assert _db(lambda c: repos.get(c, "edge")) is None


def test_admin_registers_repo_and_reloads(boss, monkeypatch):
    calls = []
    real = config.repos_reload
    monkeypatch.setattr(config, "repos_reload", lambda: (calls.append(1), real())[1])
    status, headers, _t = boss.post("/setup/repo", {"key": "app", "github": "https://github.com/Org/App.git",
                                                    "base": "main", "label": "앱"})
    assert status == 302 and headers.get("location", "").endswith("/setup#repo")
    row = _db(lambda c: repos.get(c, "app"))
    assert row["github"] == "org/app" and row["base"] == "main" and row["label"] == "앱"
    assert calls


def test_admin_register_bad_input_is_400(boss):
    status, _h, text = boss.post("/setup/repo", {"key": "app", "github": "not a repo", "base": "main"})
    assert status == 400 and "owner/name" in text
    status, _h, text = boss.post("/setup/repo", {"key": "-bad", "github": "o/n", "base": "main"})
    assert status == 400 and "저장소 키" in text


def test_setup_lists_paths_and_bind_commands(mate):
    def seed(c):
        eid, _ = _exec(c, mate.uid, hello={"skip_perm_prompt_ok": False})
        people.set_default_executor(c, mate.uid, eid)
        _repo(c)
        _repo(c, "app", "o/app")
        repos.bind(c, "app", eid, "~/git/app")
        return eid
    eid = _db(seed)
    _s, _h, text = mate.get("/setup")
    assert "~/git/app" in text
    assert "watchdog executor repo &lt;저장소 체크아웃&gt;" in text
    assert "inswave/edgesquare" in text
    assert '&quot;skipDangerousModePermissionPrompt&quot;: true' in text
    assert eid in text


def test_setup_perm_card_shows_only_the_off_half(mate):
    """이슈 #1315 — 실행기 설정만 꺼졌으면 ⑤ 카드는 executor.toml 고칠 길만 보인다."""
    def seed(c):
        eid, _ = _exec(c, mate.uid, hello={"skip_perm_prompt_ok": True, "allow_skip_perms": False})
        people.set_default_executor(c, mate.uid, eid)
    _db(seed)
    _s, _h, text = mate.get("/setup")
    card = text[text.index('id="perm"'):]
    assert "~/.watchdog/executor.toml" in card and "allow_skip_perms = true" in card
    assert "skipDangerousModePermissionPrompt" not in card


def test_setup_perm_unknown_says_moreum(mate):
    def seed(c):
        eid, _ = _exec(c, mate.uid, hello={"proto": 1})
        people.set_default_executor(c, mate.uid, eid)
    _db(seed)
    _s, _h, text = mate.get("/setup")
    assert "모름" in text


def test_menu_item_valid():
    ui.check_menu_items([setup_page.MENU])
    assert setup_page.MENU.path == setup_page.PATH == "/setup"


# ── 「폐기」 — 설치 안 된 내 실행기(리뷰 반영) ─────────────────────────────────

def _revoked(eid):
    return _db(lambda c: people.executor_get(c, eid))["revoked_at"] != ""


def _revoke_form(eid):
    return re.compile(r'<form class="rowform" method="post" action="/setup/revoke" onsubmit="[^"]*">[^<]*'
                      r'<input type="hidden" name="token" value="[^"]*">'
                      r'<input type="hidden" name="id" value="' + re.escape(eid) + '">')


def test_revoke_button_only_on_never_connected_own_rows(mate):
    idle = _db(lambda c: _exec(c, mate.uid, "idle", beat=False)[0])
    live = _db(lambda c: _exec(c, mate.uid, "live")[0])
    _s, _h, text = mate.get("/setup")
    rows = {eid: next(r for r in text.split('<div class="row">') if f"<code>{eid}</code>" in r) for eid in (idle, live)}
    assert "설치 안 됨" in rows[idle] and "폐기</button>" in rows[idle]
    assert "폐기</button>" not in rows[live] and "기본으로" in rows[live]
    assert len(re.findall(r'action="/setup/revoke"', text)) == 1
    assert _revoke_form(idle).search(text) and not _revoke_form(live).search(text)


def test_revoke_never_connected_own_executor(mate):
    eid = _db(lambda c: _exec(c, mate.uid, beat=False)[0])
    status, headers, _t = mate.post("/setup/revoke", {"id": eid})
    assert status == 302 and headers.get("location", "").endswith("/setup#executor")
    assert _revoked(eid)
    _s, _h, text = mate.get("/setup")
    assert "폐기됨" in text and 'action="/setup/revoke"' not in text


def test_revoke_refuses_connected_executor(mate):
    eid = _db(lambda c: _exec(c, mate.uid)[0])
    status, _h, text = mate.post("/setup/revoke", {"id": eid})
    assert status == 400 and "설치 안 된" in text
    assert not _revoked(eid)


def test_revoke_refuses_someone_elses_even_for_admin(mate, boss):
    eid = _db(lambda c: _exec(c, mate.uid, beat=False)[0])
    status, _h, _t = boss.post("/setup/revoke", {"id": eid})
    assert status == 403
    assert not _revoked(eid)
    status, _h, _t = mate.post("/setup/revoke", {"id": "nope"})
    assert status == 403


def test_revoke_rejects_bad_csrf(mate):
    eid = _db(lambda c: _exec(c, mate.uid, beat=False)[0])
    status, _h, _t = mate.post("/setup/revoke", {"id": eid}, token="nope")
    assert status == 403
    assert not _revoked(eid)


def test_setup_revoke_is_executor_own():
    assert console.post_perm("/setup/revoke") == "executor.own"
    assert console.post_perm("/setup/default") == "executor.own"
    assert console.post_perm("/setup/repo") == "repo.admin"


def test_default_button_replaces_live_connected_default(mate):
    """실행기 토큰 길(`/api/executor/default`)은 닿은 기본을 못 바꾸지만(409) 화면의 「기본으로」는 바꾼다 — 409 글이 가리키는 길."""
    def seed(c):
        a, _ = _exec(c, mate.uid, "a")
        people.set_default_executor(c, mate.uid, a)
        return _exec(c, mate.uid, "b")[0]
    b = _db(seed)
    status, _h, _t = mate.post("/setup/default", {"id": b})
    assert status == 302
    assert _db(lambda c: people.get(c, mate.uid)["default_executor"]) == b
