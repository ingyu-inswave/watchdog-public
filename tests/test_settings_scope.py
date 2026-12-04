"""팀 콘솔 P3 Task 9 — 설정의 범위: 팀 설정과 사람 설정(이슈 #1157).

- `defaults.Spec.scope` 전수 표 대조와 사람 키 목록(`people.PERSON_KEYS`)이 소스와 맞는지.
- 팀 모드 저장: 사람 설정은 그 사람의 `user_setting` 에만, 팀 설정은 바뀐 칸이 있을 때만 관리자(룰링 R21).
- 개인 모드 저장은 지금처럼 `setting` 표.
- 403 이 진짜 콘솔을 거쳐 클라이언트에 닿는다(예외 삼킴 함정).
"""
import ast
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import defaults
import hotkeys
import mymenu
import people
import settings_page
import tracker
import ui
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "scope-shared-token"
FORM_CT = "application/x-www-form-urlencoded"
HOOK = "https://discord.com/api/webhooks/123456/abcdEFGH_ij-KL0123"

FREE = next(ch for ch in "abcdefhijklmnopqrstuvwxyz0123456789" if ch not in hotkeys.factory().values())

# 설정 키 전수 표 — (키, scope). `defaults.SPECS` 와 글자 그대로 같아야 한다(한쪽만 늘면 여기서 선다).
SCOPES = {
    "merge.auto": "team",
    "team_merge.auto": "team", "merge.submit_mode_default": "team", "merge.submit_schedule_default": "team",
    "launch.mode": "team", "launch.model": "team", "launch.effort": "team", "launch.perm_mode": "team",
    "launch.ctx_max": "team", "launch.skip_perms": "team", "launch.notify": "team",
    "launch.spawn_model": "team", "launch.spawn_effort": "team", "launch.spawn_ctx_max": "team",
    "launch.spawn_cap": "team", "launch.queue_cap": "team",
    "issue.prio": "team", "issue.kind": "team", "issue.owner": "team", "issue.size": "team",
    "issue.tags": "team", "issue.channel": "team",
    "steward.mode": "team", "steward.daily_cap": "team", "steward.focus": "team",
    "dispose.on": "team", "dispose.daily_cap": "team", "dispose.issue_cap": "team", "dispose.sample_k": "team",
    "notify.route": "team",
    "notify.discord_webhook": "person",
    "code.server_url": "person",
}


# ── 표 대조 ─────────────────────────────────────────────────────────────────

def test_every_spec_has_the_expected_scope():
    core = {s.key: s.scope for s in defaults.SPECS if not s.key.startswith("cal.")}
    assert core == SCOPES


def test_scope_person_is_exactly_the_person_keys_that_have_a_spec():
    person_specs = {s.key for s in defaults.SPECS if s.scope == "person"}
    assert person_specs <= set(people.PERSON_KEYS)
    # 사람 키 가운데 화면(SPECS)에 안 오르는 것은 각자 전용 화면이 정본이다 — 단축키 /keys, 알림 거르기 /notifications,
    # 제출 방법·시각은 /merge(팀 모드, evolving-ui 몫 — 이슈 #1161 Task 13)
    assert set(people.PERSON_KEYS) - person_specs == {
        "hk.map", "hk.enabled", "notify.quiet_from", "notify.quiet_to", "notify.quiet_last",
        "notify.mute_kinds", "notify.min_prio", "notify.phone_notice", "notify.digest_at", "notify.deliver",
        "merge.submit_mode", "merge.submit_schedule",
        "menu.mine"}  # 설계 #1647 8절 「일부러 고치는 시험」
    assert {s.key for s in defaults.SPECS if s.team_only} == {
        "notify.route", "notify.discord_webhook", "code.server_url",
        "team_merge.auto", "merge.submit_mode_default", "merge.submit_schedule_default"}


def test_plugin_settings_default_to_team_scope():
    """플러그인이 옛 여덟 칸 꼴로 낸 `Spec` 도 늘 팀 설정이다(`cal.*`)."""
    s = defaults.Spec("x.y", "ui", "라벨", "", "bool", (), "1", lambda raw: raw == "1")
    assert s.scope == "team" and s.team_only is False


def _py_files():
    for dirpath, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {"tests", "__pycache__", ".git", "evidence", "docs", "plans", "specs"}]
        for fn in files:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def test_every_literal_pref_key_in_the_source_is_a_person_key():
    """`people.pref_get/pref_set` 에 글자로 넘기는 키는 전부 사람 키다 — 새 사람 키를 `PERSON_KEYS` 에 안 올리고
    쓰면 여기서 선다. 거꾸로 `PERSON_KEYS` 의 모든 키는 소스 어딘가에 독자가 있다."""
    used = set()
    text = ""
    for path in _py_files():
        src = open(path, encoding="utf-8").read()
        if os.path.basename(path) != "people.py":             # 키 목록을 정의한 곳은 독자가 아니다
            text += src
        for node in ast.walk(ast.parse(src)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("pref_get", "pref_set") and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                used.add(node.args[1].value)
    assert used <= set(people.PERSON_KEYS), used - set(people.PERSON_KEYS)
    assert {hotkeys.KEY_MAP, hotkeys.KEY_ON, mymenu.KEY} <= set(people.PERSON_KEYS)  # 상수로 넘기는 셋 — 설계 #1647 8절 「일부러 고치는 시험」
    for key in people.PERSON_KEYS:
        assert f'"{key}"' in text, key


# ── 팀 모드 저장(핸들러 직접) ───────────────────────────────────────────────

@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    yield c
    c.close()
    auth.clear()


def _as(conn, role, login):
    uid = people.add(conn, login, role=role)
    auth.bind(auth.Principal(uid, role, "cookie", csrf="c"))
    return uid


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _full_form(conn, user, **override):
    """화면 폼이 싣는 모양 — 보이는 모든 칸의 현재 값 + 표식. bool 은 켜진 것만(풀린 박스는 안 실린다)."""
    vals = defaults.load(conn, user=user)
    form = {"_form": ["settings"], "token": ["c"]}
    for s in defaults.SPECS:
        name = defaults.form_name(s.key)
        if s.kind == "bool":
            if vals[s.key]:
                form[name] = ["1"]
        elif s.kind != "secret":
            form[name] = [str(vals[s.key])]
    for k, v in override.items():
        form[k] = [v]
    return form


def test_member_saves_a_person_key_into_their_own_user_setting_only(conn):
    mia = _as(conn, "member", "mia")
    other = people.add(conn, "bob")
    code, _b, loc = settings_page.handle_save(_f(notify_discord_webhook=HOOK))
    assert (code, loc) == (200, "/settings")
    assert people.pref_get(conn, "notify.discord_webhook", mia) == HOOK
    assert people.pref_get(conn, "notify.discord_webhook", other) == ""
    assert tracker.setting_get(conn, "notify.discord_webhook") == ""           # 공용 표에는 안 간다
    assert conn.execute("SELECT user_id FROM user_setting").fetchall()[0][0] == mia


def test_member_changing_a_team_key_is_forbidden_and_nothing_is_written(conn):
    mia = _as(conn, "member", "mia")
    with pytest.raises(auth.Forbidden):
        settings_page.handle_save(_f(launch_model="sonnet", notify_discord_webhook=HOOK))   # 사람 설정이 같이 와도
    assert tracker.setting_get(conn, "launch.model") == ""
    assert people.pref_get(conn, "notify.discord_webhook", mia) == ""          # 한 줄도 안 쓴다
    assert conn.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0


@pytest.mark.parametrize("name,value", [
    ("notify_route", "all"),                  # 팀 설정 notify.route — 멤버가 못 바꾼다
    ("merge_auto", "0"), ("steward_mode", "run"), ("launch_queue_cap", "5"), ("issue_tags", "x"),
])
def test_member_cannot_change_any_team_key(conn, name, value):
    _as(conn, "member", "mia")
    with pytest.raises(auth.Forbidden):
        settings_page.handle_save(_f(**{name: value}))
    assert conn.execute("SELECT COUNT(*) FROM setting WHERE key NOT LIKE '%.migrated'").fetchone()[0] == 0


def test_member_unchanged_full_form_passes_and_writes_no_team_key(conn):
    """화면 폼은 모든 칸을 싣는다 — 멤버가 자기 웹훅만 고치고 저장해도 팀 설정은 안 바뀌었으니 막히지 않는다."""
    mia = _as(conn, "member", "mia")
    form = _full_form(conn, mia)
    form["notify_discord_webhook"] = [HOOK]
    before = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM setting")}
    code, _b, loc = settings_page.handle_save(form)
    assert (code, loc) == (200, "/settings")
    assert {r[0]: r[1] for r in conn.execute("SELECT key, value FROM setting")} == before   # 팀 설정 행 변화 0
    assert people.pref_get(conn, "notify.discord_webhook", mia) == HOOK


def test_member_full_form_with_a_changed_team_value_is_forbidden(conn):
    mia = _as(conn, "member", "mia")
    form = _full_form(conn, mia, launch_model="sonnet")
    with pytest.raises(auth.Forbidden):
        settings_page.handle_save(form)
    assert tracker.setting_get(conn, "launch.model") == ""


def test_member_unchecking_a_team_bool_counts_as_a_change(conn):
    mia = _as(conn, "member", "mia")
    form = _full_form(conn, mia)
    del form["merge_auto"]                                  # 켜져 있던 박스를 풀면 폼에서 사라진다 = "0"
    with pytest.raises(auth.Forbidden):
        settings_page.handle_save(form)


def test_admin_changes_team_keys_and_notify_route(conn):
    ada = _as(conn, "admin", "ada")
    form = _full_form(conn, ada, launch_model="sonnet", notify_route="all", issue_size="L")
    form["notify_discord_webhook"] = [HOOK]
    settings_page.handle_save(form)
    assert tracker.setting_get(conn, "launch.model") == "sonnet"
    assert tracker.setting_get(conn, "notify.route") == "all"
    assert tracker.setting_get(conn, "issue.size") == "L"
    assert people.pref_get(conn, "notify.discord_webhook", ada) == HOOK
    assert tracker.setting_get(conn, "notify.discord_webhook") == ""
    # 안 바뀐 팀 설정은 다시 쓰지 않는다
    assert tracker.setting_get(conn, "merge.auto") == ""


def test_webhook_blank_keeps_and_bad_value_is_dropped(conn):
    mia = _as(conn, "member", "mia")
    settings_page.handle_save(_f(notify_discord_webhook=HOOK))
    form = _full_form(conn, mia)                                                    # 화면 폼 — 웹훅 칸은 빈 채로 온다
    form["notify_discord_webhook"] = [""]
    settings_page.handle_save(form)                                                 # 빈 제출 = 그대로
    assert people.pref_get(conn, "notify.discord_webhook", mia) == HOOK
    for bad in ("http://discord.com/api/webhooks/1/a", "https://evil.example/api/webhooks/1/a", "not a url",
                "https://discord.com/api/webhooks/1/a b"):
        settings_page.handle_save(_f(notify_discord_webhook=bad))
        assert people.pref_get(conn, "notify.discord_webhook", mia) == HOOK, bad


def test_webhook_is_never_echoed_only_the_last_four(conn, monkeypatch):
    mia = _as(conn, "member", "mia")
    people.pref_set(conn, "notify.discord_webhook", mia, HOOK)
    page = settings_page.render_page("c")
    assert HOOK not in page and "webhooks/123456" not in page
    assert "…" + HOOK[-4:] in page
    assert 'name="notify_discord_webhook"' in page and 'type="password"' in page
    assert 'value="https' not in page


def test_page_shows_each_person_their_own_values(conn):
    mia = _as(conn, "member", "mia")
    people.pref_set(conn, "notify.discord_webhook", mia, HOOK)
    assert "…" + HOOK[-4:] in settings_page.render_page("c")
    _as(conn, "member", "bob")                               # 다른 사람 화면
    page = settings_page.render_page("c")
    assert "…" + HOOK[-4:] not in page and "아직 없다" in page


def test_team_page_has_the_notify_card_and_route_select(conn):
    _as(conn, "admin", "ada")
    page = settings_page.render_page("c")
    assert "알림 받는 사람" in page and 'name="notify_route"' in page and "내 Discord 웹훅" in page


# ── 개인 모드는 지금 그대로 ─────────────────────────────────────────────────

@pytest.fixture
def personal(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")


def test_personal_save_goes_to_the_setting_table_and_ignores_team_only_keys(personal):
    settings_page.handle_save(_f(launch_model="sonnet", notify_route="all", notify_discord_webhook=HOOK))
    c = tracker.connect()
    try:
        assert tracker.setting_get(c, "launch.model") == "sonnet"
        assert tracker.setting_get(c, "notify.route") == ""                    # 개인 모드에는 없는 칸
        assert tracker.setting_get(c, "notify.discord_webhook") == ""
        assert c.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0
    finally:
        c.close()


def test_personal_page_has_no_team_only_card(personal):
    page = settings_page.render_page("T")
    assert "알림 받는 사람" not in page and "Discord 웹훅" not in page and 'name="notify_route"' not in page
    assert ">알림</span>" not in page                                          # 그룹 카드째 없다


def test_personal_full_form_writes_every_visible_key_like_before(personal):
    c = tracker.connect()
    form = _full_form(c, None)
    c.close()
    settings_page.handle_save(form)
    c = tracker.connect()
    try:
        have = {r[0] for r in c.execute("SELECT key FROM setting")}
        assert {s.key for s in defaults.SPECS if not s.team_only} <= have
        assert not ({s.key for s in defaults.SPECS if s.team_only} & have)
    finally:
        c.close()


# ── 단축키는 사람 몫 ────────────────────────────────────────────────────────

def test_hotkeys_are_per_person_in_team_mode(conn):
    a, b = people.add(conn, "ann"), people.add(conn, "bob")
    mapping = dict(hotkeys.factory())
    mapping["/issues"] = FREE
    hotkeys.save(conn, mapping, False, a)
    assert hotkeys.load(conn, a) == (mapping, False)
    assert hotkeys.load(conn, b) == (hotkeys.factory(), True)               # 남의 저장이 안 번진다
    assert tracker.setting_get(conn, hotkeys.KEY_MAP) == ""
    assert hotkeys.warm(conn) is True and ui.hotkeys()["/issues"] != FREE     # 프로세스 캐시는 안 건드린다


def test_hotkeys_bind_request_overrides_only_this_request(conn):
    a = people.add(conn, "ann")
    mapping = dict(hotkeys.factory())
    mapping["/issues"] = FREE
    hotkeys.save(conn, mapping, True, a)
    try:
        hotkeys.bind_request(a)
        assert ui.hotkeys()["/issues"] == FREE and ui.hotkeys_on() is True
    finally:
        ui.clear_request_hotkeys()
    assert ui.hotkeys()["/issues"] != FREE


def test_hotkeys_personal_mode_keeps_the_process_cache(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    c = tracker.connect()
    try:
        mapping = dict(hotkeys.factory())
        mapping["/issues"] = FREE
        hotkeys.save(c, mapping, True)
        assert tracker.setting_get(c, hotkeys.KEY_MAP) != ""                # 개인 모드는 setting 표
        assert ui.hotkeys()["/issues"] == FREE                               # 저장 직후 캐시 warm — 종전 그대로
        hotkeys.bind_request(1)
        assert getattr(ui._REQ, "hk", None) is None                         # 개인 모드는 요청 덮기가 없다
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)
        c.close()


# ── 진짜 콘솔을 지나서 ──────────────────────────────────────────────────────

@pytest.fixture
def team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    c = tracker.connect()
    c.close()
    with LiveConsole() as lc:
        yield lc
    ui.set_hotkeys(hotkeys.factory(), True)


def _login(role, login):
    c = tracker.connect()
    try:
        uid = people.add(c, login, role=role)
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    return {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf, uid


def _post(lc, path, headers, **fields):
    body = urllib.parse.urlencode(fields).encode()
    return lc.request("POST", path, {**headers, "Content-Type": FORM_CT}, body)


def _settings(sql, *args):
    c = tracker.connect()
    try:
        return [tuple(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()


def test_console_member_team_key_gets_a_real_403_and_nothing_is_written(team_console):
    h, csrf, _ = _login("member", "mia")
    status, _hd, body = _post(team_console, "/settings/save", h, token=csrf, launch_model="sonnet",
                              notify_discord_webhook=HOOK)
    assert status == 403, (status, body[:200])
    assert _settings("SELECT 1 FROM setting WHERE key='launch.model'") == []
    assert _settings("SELECT 1 FROM user_setting") == []


def test_console_member_notify_route_is_403_admin_is_302(team_console):
    h, csrf, _ = _login("member", "mia")
    status, _hd, _b = _post(team_console, "/settings/save", h, token=csrf, notify_route="all")
    assert status == 403
    assert _settings("SELECT 1 FROM setting WHERE key='notify.route'") == []
    ha, csrf_a, _ = _login("admin", "ada")
    status, hd, _b = _post(team_console, "/settings/save", ha, token=csrf_a, notify_route="all")
    assert status == 302 and hd["location"].endswith("/settings")
    assert _settings("SELECT value FROM setting WHERE key='notify.route'")[0][0] == "all"


def test_console_member_person_key_is_302_and_lands_in_their_user_setting(team_console):
    h, csrf, uid = _login("member", "mia")
    status, hd, _b = _post(team_console, "/settings/save", h, token=csrf, notify_discord_webhook=HOOK)
    assert status == 302, status
    assert _settings("SELECT user_id, value FROM user_setting WHERE key='notify.discord_webhook'") == [(uid, HOOK)]
    assert _settings("SELECT 1 FROM setting WHERE key='notify.discord_webhook'") == []


def test_console_member_saves_notification_gate_and_hotkeys_as_themselves(team_console):
    h, csrf, uid = _login("member", "mia")
    status, _hd, _b = _post(team_console, "/notifications/pref", h, token=csrf, quiet_from="23:30",
                            quiet_to="06:00", min_prio="4")
    assert status == 302
    got = dict(_settings("SELECT key, value FROM user_setting WHERE user_id=?", uid))
    assert got["notify.quiet_from"] == "23:30" and got["notify.min_prio"] == "4"
    assert _settings("SELECT 1 FROM setting WHERE key LIKE 'notify.quiet%'") == []
    mapping = hotkeys.factory()
    form = {"token": csrf, "_form": "keys", "hk_enabled": "1"}
    form.update({hotkeys.form_name(p): (FREE if p == "/issues" else ch) for p, ch in mapping.items() if ch})
    status, _hd, _b = _post(team_console, "/keys/save", h, **form)
    assert status == 302
    assert _settings("SELECT 1 FROM setting WHERE key IN ('hk.map','hk.enabled')") == []
    assert len(_settings("SELECT 1 FROM user_setting WHERE user_id=? AND key='hk.map'", uid)) == 1


def test_console_pages_show_the_requesting_persons_hotkeys(team_console):
    h_a, csrf_a, _ = _login("member", "ann")
    h_b, _csrf_b, _ = _login("member", "bob")
    mapping = hotkeys.factory()
    form = {"token": csrf_a, "_form": "keys", "hk_enabled": "1"}
    form.update({hotkeys.form_name(p): (FREE if p == "/issues" else ch) for p, ch in mapping.items() if ch})
    assert _post(team_console, "/keys/save", h_a, **form)[0] == 302
    _s, _h, page_a = team_console.request("GET", "/settings", h_a)
    _s, _h, page_b = team_console.request("GET", "/settings", h_b)
    assert f'data-hk="{FREE}"' in page_a                  # 저장한 사람의 화면엔 그 글자가 배지로 선다
    assert f'data-hk="{FREE}"' not in page_b                  # 다른 사람 화면은 그대로(프로세스 캐시도 안 바뀐다)
    assert ui.hotkeys()["/issues"] != FREE
