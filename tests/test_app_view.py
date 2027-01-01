"""설정 화면 「폰 앱」 카드(이슈 #20594 판 1 Task 6) — 그리기와 `POST /settings/app/off`."""
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

import app_view
import applink
import console
import config
import docsections
import hotkeys
import settings_page
import teamapi
import tracker
import ui
import wppush
from helpers import LiveConsole, relay_request

NOW = dt.datetime(2026, 12, 21, 18, 0, 0)
TOKEN = "app-view-token"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(teamapi, "url", lambda: "")
    yield
    applink._CODES.clear()


def _phone(conn, label="Galaxy S25", permit="", err=""):
    out = applink.link(conn, applink.new_code(), label)
    pid = applink.who(conn, out["token"])["id"]
    conn.execute("UPDATE app_phone SET last_at='' WHERE id=?", (pid,))             # `who` 가 적은 때를 지워 「아직 안 썼다」에서 시작한다
    conn.commit()
    if permit:
        applink.set_push(conn, pid, "https://team.example/watchdog", permit)
    if err:
        conn.execute("UPDATE app_phone SET push_err=? WHERE id=?", (err, pid))
        conn.commit()
    return pid


def _card(conn, **kw):
    return app_view.settings_card(TOKEN, applink.phones(conn), now=NOW, **kw)


def test_empty_says_no_phone_and_how(conn):
    html = _card(conn)
    assert html.startswith('<div class="card" id="sec-app">')
    assert "아직 이은 폰이 없다" in html and "GitHub 로 로그인하거나" in html and "QR 을 앱으로 찍으면 이어진다" in html
    assert "끊기" not in html and "WDAPP1" not in html            # 그림과 코드는 카드를 그릴 때 안 싣는다 — 펼칠 때 부른다


def test_row_shows_name_dates_and_receiving(conn):
    _phone(conn, "Galaxy S25", permit="wdn_a")
    html = _card(conn)
    assert "Galaxy S25" in html and "알림이 온다" in html and "알림이 안 온다" not in html
    assert "끊기" in html and 'action="/settings/app/off"' in html
    assert 'name="token" value="app-view-token"' in html
    assert re.search(r'name="id" value="\d+"', html)
    assert "아직 안 썼다" in html                                   # last_at 이 빈 폰


def test_last_used_is_relative(conn):
    pid = _phone(conn, permit="wdn_a")
    conn.execute("UPDATE app_phone SET last_at=? WHERE id=?", ((NOW - dt.timedelta(hours=3)).isoformat(timespec="seconds"), pid))
    conn.commit()
    assert "3시간 전" in _card(conn)


@pytest.mark.parametrize("err", ["permit", "gone", "limit", "push", "no_key", "key", "net", "old_server", "size", "relink", "held"])
def test_every_push_word_has_its_own_plain_reason(conn, err):
    _phone(conn, permit="wdn_a", err=err)
    html = _card(conn)
    assert "알림이 안 온다" in html and "알림이 온다" not in html
    assert 'class="app-why"' in html and app_view.WHY[err] in html
    assert f">{err}<" not in html                                    # 낱말 자체를 화면에 싣지 않는다


def test_relink_reason_tells_the_person_to_open_the_app(conn):
    """DB 만 옮겨 와 표지 파일이 없는 관제소(`relink`) — 낱말 대신 까닭과 할 일(폰에서 앱 열기)을 말한다."""
    _phone(conn, permit="wdn_a", err="relink")
    html = _card(conn)
    assert "앱을 열면 돌아온다" in app_view.WHY["relink"] and "표지" in app_view.WHY["relink"]
    assert app_view.WHY["relink"] in html and ">relink<" not in html


def test_words_have_distinct_reasons():
    assert len(set(app_view.WHY.values())) == len(app_view.WHY)


def test_unknown_word_gets_a_generic_reason_and_is_not_echoed(conn):
    _phone(conn, permit="wdn_a", err="zzqq<b>")
    html = _card(conn)
    assert app_view.WHY_OTHER in html and "zzqq" not in html


def test_no_permit_says_why_no_notification(conn):
    _phone(conn)
    html = _card(conn)
    assert "알림이 안 온다" in html and app_view.WHY_NONE in html


def test_dead_phone_shows_gone_reason(conn):
    _phone(conn, permit="wdn_a", err="gone")
    assert app_view.WHY["gone"] in _card(conn)


def test_label_is_escaped(conn):
    _phone(conn, label='<img src=x onerror=alert(1)>"&', permit="wdn_a")
    html = _card(conn)
    assert "<img" not in html and "&lt;img" in html


def test_no_secret_columns_reach_the_html(conn):
    pid = _phone(conn, permit="wdn_secret_permit")
    row = conn.execute("SELECT * FROM app_phone WHERE id=?", (pid,)).fetchone()
    html = _card(conn)
    for col in ("token_hash", "token", "permit", "seal_key", "server"):
        if col in row.keys() and row[col] and col != "server":
            assert str(row[col]) not in html, col
    assert "wdn_secret_permit" not in html and "wdn_" not in html


def test_ended_phone_is_not_listed(conn):
    pid = _phone(conn, "끊긴 폰", permit="wdn_a")
    applink.off(conn, pid)
    html = _card(conn)
    assert "끊긴 폰" not in html and "아직 이은 폰이 없다" in html


# ── 설정 화면 배선 ────────────────────────────────────────────

def test_card_is_listed_in_settings_cards():
    assert [c for c in settings_page.CARDS if c[0] == "sec-app"]


def test_settings_page_has_app_card_after_pc_and_a_jump(conn, monkeypatch):
    _phone(conn, "시험 폰", permit="wdn_a")
    page = settings_page.render_page(TOKEN)
    assert page.index('id="sec-pc"') < page.index('id="sec-app"') < page.index('id="sec-stage"')
    assert 'data-at="sec-app"' in page and "시험 폰" in page
    assert 'href="#sec-app"' in page


def test_card_failure_only_changes_the_card(conn, monkeypatch):
    def boom(_conn):
        raise RuntimeError("secret detail wdn_x")
    monkeypatch.setattr(applink, "phones", boom)
    html = settings_page._app_card(TOKEN)
    assert 'id="sec-app"' in html and "못 읽었다" in html and "RuntimeError" in html and "wdn_x" not in html


# ── 끊기 ──────────────────────────────────────────────────────

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def _alive():
    conn = tracker.connect()
    try:
        return [p["id"] for p in applink.phones(conn)]
    finally:
        conn.close()


def _new_phone(permit="wdn_a"):
    conn = tracker.connect()
    try:
        return _phone(conn, permit=permit)
    finally:
        conn.close()


def test_off_needs_the_token(live):
    pid = _new_phone()
    assert live.post("/settings/app/off", {"id": str(pid)}, token="wrong")[0] == 403
    assert live.post("/settings/app/off", {"id": str(pid)})[0] == 403
    assert _alive() == [pid]


def test_off_cuts_and_returns_to_the_card(live):
    pid = _new_phone()
    code, loc, _ = live.post("/settings/app/off", {"id": str(pid)}, token=TOKEN)
    assert code == 303 and loc == "/settings#sec-app"
    assert _alive() == []
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT permit, seal_key FROM app_phone WHERE id=?", (pid,)).fetchone()[:] == ("", "")
    finally:
        conn.close()


def test_off_of_an_already_cut_phone_is_the_same(live):
    pid = _new_phone()
    assert live.post("/settings/app/off", {"id": str(pid)}, token=TOKEN)[0] == 303
    code, loc, _ = live.post("/settings/app/off", {"id": str(pid)}, token=TOKEN)
    assert code == 303 and loc == "/settings#sec-app"


@pytest.mark.parametrize("bad", ["", "x", "-1", "99999", "1;2"])
def test_off_with_a_bad_id_is_still_the_same_answer(live, bad):
    pid = _new_phone()
    code, loc, _ = live.post("/settings/app/off", {"id": bad}, token=TOKEN)
    assert code == 303 and loc == "/settings#sec-app"
    assert _alive() == [pid]


def test_off_leaves_the_other_phone(live):
    a, b = _new_phone(), _new_phone("wdn_b")
    live.post("/settings/app/off", {"id": str(a)}, token=TOKEN)
    assert _alive() == [b]


# 리뷰 1 고침 — 재전송을 약속하지 않고, 이름에 조사가 안 붙고, 안 오는 폰은 다른 그림이다

def test_reasons_do_not_promise_a_resend():
    for word in ("push", "limit", "net"):
        assert "다음 알림 때" in app_view.WHY[word]
    assert "다음 알림 때" in app_view.WHY_OTHER
    for text in [*app_view.WHY.values(), app_view.WHY_OTHER]:
        assert "다시 보낸다" not in text and "다시 간다" not in text


def test_gone_is_a_dead_address_not_a_switched_off_notification():
    assert "껐" not in app_view.WHY["gone"] and "앱 데이터를 지운" in app_view.WHY["gone"]


def _one(**kw):
    return app_view.settings_card("tk", [{"id": 1, "label": "폰 A", "created": None, "last_at": None, "push": "on", "push_err": "", **kw}])


def _li(html):
    """폰 줄 하나만 — 카드의 「폰 알림」 줄(이 관제소의 길)은 폰 줄의 알림 표지와 따로다."""
    return re.search(r"<li .*?</li>", html, re.S).group(0)


def test_a_silent_phone_has_its_own_icon_and_the_scan_sees_it():
    import icon_scan
    assert ">notifications<" in _li(_one()) and ">notifications_off<" not in _li(_one())
    assert ">notifications_off<" in _li(_one(push_err="net")) and ">notifications<" not in _li(_one(push_err="net"))
    assert "notifications_off" in icon_scan.scan_sources()                    # 스캔이 못 보면 폰트에서 빠져 글자로 뜬다


def test_confirm_takes_no_particle_after_the_name_and_names_the_button():
    html = _one()
    assert "<b>폰 A</b> 을" not in html and "<b>폰 A</b> — 이 폰을 끊는다." in html
    assert '<button class="app-btn dg" type="submit" aria-label="폰 A 끊기"><span class="msr" aria-hidden="true">link_off</span>끊기</button>' in html


# 직접 보내기의 키(판 2 Task 3) — 팀 서버의 키가 없는 것과 가른다

@pytest.mark.parametrize("row,want", [
    (dict(push="none", push_err="no_key"), "WHY_OWN_KEY"),               # 폰 주소만 있고 이 PC 에 키가 없다
    (dict(push="none", push_err="push"), "WHY_OWN_KEY"),                 # 앞서 다른 까닭으로 졌고 그 뒤 키가 없어졌다
    (dict(push="on", way="own", push_err="no_key"), "WHY_KEY_BACK"),     # 키가 돌아왔고 다음 알림이 아직이다
    (dict(push="none", push_err=""), "WHY_NONE")])
def test_own_key_reasons(row, want):
    assert app_view.push_text(row) == ("알림이 안 온다", getattr(app_view, want))
    assert app_view.push_text(dict(push="none", push_err="key"))[1] == app_view.WHY["key"]
    for word in ("relink", "held"):
        assert app_view.push_text(dict(push="none", push_err=word))[1] == app_view.WHY[word]
    assert app_view.push_text(dict(push="on", way="server", push_err="no_key"))[1] == app_view.WHY["no_key"]
    assert "이 PC 의 Firebase 키가 없어졌다" in app_view.WHY_OWN_KEY and "팀 서버" not in app_view.WHY_OWN_KEY + app_view.WHY["net"]


# ── 폰 잇기(판 2 Task 4) — 장면 12 ────────────────────────────────

OK_JOIN = {"url": "https://192.0.2.5:8097", "mark": "m" * 43, "print": "A3F2 91C0"}


def _join(conn, join=OK_JOIN, **kw):
    return _card(conn, join=join, **kw)


def test_join_row_has_a_button_and_a_closed_panel_with_the_scene_12_texts(conn):
    html = _join(conn)
    assert "폰 잇기" in html and "QR 띄우기" in html and 'data-app-open' in html
    assert 'aria-expanded="false"' in html and 'aria-controls="app-panel"' in html
    assert re.search(r'<div class="app-panel" id="app-panel" data-app-panel hidden>', html)
    assert "「PC 의 QR 찍기」" in html and "이 그림을 찍는다" in html
    assert 'role="timer"' in html and "카메라를 못 쓰면 앱에 이것을 적는다" in html
    for label in ("주소", "코드", "확인 글자"):
        assert f"<dt>{label}</dt>" in html
    assert "팀에서 쓰는 관제소는 앱에서 로그인하면 이어진다. 「옮긴 파일 지우기」를 쓰려면 이 QR 도 한 번 찍는다" in html
    assert ">qr_code_2<" in html and "새 그림 띄우기" in html and ">그만<" in html
    assert 'data-token="app-view-token"' in html                       # 펼칠 때 부르는 `POST /api/app/qr` 의 머리값


def test_join_panel_is_empty_until_opened(conn):
    html = _join(conn)
    assert "WDAPP1" not in html and "<svg" not in html and "https://192.0.2.5:8097" not in html


@pytest.mark.parametrize("why,text", [
    ("long", "관제소 주소가 길어 그림에 다 안 들어간다"),
    ("loopback", "이 관제소는 이 PC 안에서만 열린다"),
    ("http", "https 가 아니라 폰이 이을 수 없다"),
    ("cert", "인증서를 못 읽었다"),
])
def test_cannot_link_says_why_and_links_to_the_fixing_section(conn, why, text):
    html = _join(conn, join={"why": why})
    assert text in html and ">link_off<" in html
    assert "data-app-open" not in html and "data-app-panel" not in html          # 못 잇는데 단추를 세우지 않는다
    m = re.search(r'<a class="app-fix" href="([^"]+)">', html)
    assert m
    href = m.group(1)
    assert href.startswith("/docs/console/deploy.md#")
    import urllib.parse
    anchor = urllib.parse.unquote(href.split("#", 1)[1])
    import docs_page
    info = docsections.doc_info(os.path.join(docs_page.CONSOLE_DIR, "deploy.md"))
    assert anchor in {sec.anchor for sec in info.sections}                       # 링크가 가리키는 절이 실제로 있다


def test_every_cannot_link_reason_matches_the_server_words():
    assert set(app_view.JOIN_WHY) == set(applink._WHY) == {"long", "loopback", "http", "cert"}


def _push_line(html):
    return re.search(r'<div class="app-push"[^>]*>(.*?)</div>', html, re.S).group(1)


def test_push_line_own_key(conn):
    _phone(conn, permit="wdn_a")
    html = _join(conn, own=True)
    assert "이 PC 가 직접 보낸다" in _push_line(html) and "놓는 방법" not in html


def test_push_line_team_server(conn):
    _phone(conn, permit="wdn_a")
    line = _push_line(_join(conn, own=False))
    assert "팀 서버가 보낸다" in line and "놓는 방법" not in line


def test_no_text_asks_people_to_get_a_key(conn):
    """키 파일은 나눠 주지 않는다(설계 5절) — 키가 없는 사람에게는 팀 서버 로그인을 말하고, 키를 구하라는 글이 카드·안내서 어디에도 없다."""
    note = app_view.push_line([], False)[2]
    assert "팀 서버에 한 번 로그인" in note and "만든 사람만" in note
    assert "팀 서버에 로그인" in app_view.WHY_ADDR_ONLY and "만든 사람만" in app_view.WHY_ADDR_ONLY
    guide = (pathlib.Path(app_view.__file__).parent / "docs" / app_view.KEY_DOC).read_text(encoding="utf-8")
    assert "나눠 주지 않습니다" in guide and "받은 키" not in guide and "받아" not in guide
    for text in (note, app_view.WHY["key"], app_view.WHY_OWN_KEY, app_view.WHY_ADDR_ONLY, guide):
        assert "키를 받" not in text and "키 파일을 받" not in text and "구해" not in text.replace("구하지", "")


def test_push_line_neither_says_not_coming_and_links_to_the_key_doc(conn):
    _phone(conn)
    html = _join(conn, own=False)
    line = _push_line(html)
    assert "알림이 안 온다" in line and ">notifications_off<" in line
    assert '<a class="app-fix" href="/docs/console/phone-app-key.md">놓는 방법</a>' in line


def test_push_line_never_shows_key_content_project_or_account(conn, monkeypatch):
    _phone(conn, permit="wdn_a")
    for own in (True, False):
        html = _join(conn, own=own)
        for word in ("private_key", "client_email", "project_id", "BEGIN PRIVATE", "firebase-key", "service account", ".iam.gserviceaccount"):
            assert word not in html
        assert config.FIREBASE_KEY not in html


def test_address_only_phone_without_a_key_says_why_and_what_to_do(conn):
    """폰 주소만 있고 이 PC 에 키가 없다 — 「주소를 아직 안 알렸다」가 아니라 키를 놓으라고 말한다."""
    pid = _phone(conn)
    applink.set_push(conn, pid, "", "", "addr-a")
    p = applink.phones(conn)[0]
    assert p["push"] == "none" and p["push_err"] == "" and p["has_addr"] is True
    assert app_view.push_text(p) == ("알림이 안 온다", app_view.WHY_ADDR_ONLY)
    assert "키" in app_view.WHY_ADDR_ONLY and app_view.WHY_ADDR_ONLY != app_view.WHY_NONE
    html = _join(conn, own=False)
    assert app_view.WHY_ADDR_ONLY in html and "addr-a" not in html
    assert re.search(r'class="app-why">.*?놓는 방법</a>', html, re.S)             # 할 일 옆에 놓는 방법이 선다


def test_phone_without_any_address_keeps_the_old_words(conn):
    _phone(conn)
    p = applink.phones(conn)[0]
    assert p["has_addr"] is False and app_view.push_text(p) == ("알림이 안 온다", app_view.WHY_NONE)


def test_phones_do_not_expose_the_address(conn):
    pid = _phone(conn)
    applink.set_push(conn, pid, "", "", "addr-secret")
    assert "addr-secret" not in repr(applink.phones(conn))


def test_disconnect_button_has_the_link_off_icon(conn):
    _phone(conn, permit="wdn_a")
    assert ">link_off<" in _join(conn)


# ── 앱 받기(판 5) ─────────────────────────────────────────────────────

TEAM = "https://team.example/watchdog"


def _get_row(html):
    return re.search(r'<div class="app-get" data-app-get>.*?</div>', html, re.S)[0]


def test_get_row_with_a_team_server(conn):
    html = _card(conn, team=TEAM)
    row = _get_row(html)
    assert f'<a class="app-btn" href="{TEAM}/app" target="_blank" rel="noopener">' in row and "받는 화면 열기</a>" in row and "open_in_new" in row
    assert "팀 서버의 「모바일 앱」 화면이다. PC 에서 열면 폰으로 찍을 그림이 나온다" in row
    assert html.index("data-app-get") < html.index("폰 잇기") and "부탁한다" not in row                # 깔아야 잇는다


@pytest.mark.parametrize("team", ["", "team.example", "javascript:alert(1)"])
def test_get_row_without_a_team_server(conn, team):
    row = _get_row(_card(conn, team=team))
    assert "앱을 준 사람에게 받는 링크를 부탁한다. 링크는 만든 날부터 7일 동안 열린다" in row and "<a" not in row and "javascript" not in row


def test_get_row_escapes_the_address(conn):
    row = _get_row(_card(conn, team='https://a"><script>'))
    assert "<script>" not in row and "&quot;&gt;&lt;script&gt;/app" in row


def test_get_row_says_the_same_days_as_the_server():
    from server import applink_srv
    assert f"{applink_srv.LIFE_DAYS}일 동안 열린다" in app_view.GET_NONE


def test_settings_page_passes_the_team_server(conn, monkeypatch):
    assert "받는 화면 열기" not in settings_page._app_card(TOKEN)
    monkeypatch.setattr(teamapi, "url", lambda: TEAM)
    assert f'href="{TEAM}/app"' in settings_page._app_card(TOKEN)


def test_settings_page_passes_the_join_state_and_the_key(conn, monkeypatch):
    monkeypatch.setattr(applink, "join_info", lambda: {"why": "http"})
    monkeypatch.setattr(applink, "own_push", lambda: True)
    html = settings_page._app_card(TOKEN)
    assert "https 가 아니라 폰이 이을 수 없다" in html and "이 PC 가 직접 보낸다" in html
    monkeypatch.setattr(applink, "join_info", lambda: dict(OK_JOIN))
    monkeypatch.setattr(applink, "own_push", lambda: False)
    html = settings_page._app_card(TOKEN)
    assert "data-app-open" in html and "알림이 안 온다" in html


def test_settings_page_loads_the_script(conn):
    import ui
    page = settings_page.render_page(TOKEN)
    assert ui.APPQR_JS in page


def test_the_script_hooks_exist_in_the_card_html(conn):
    """`web/appqr.js` 가 집는 이름이 카드 꼴에 그대로 있다 — 한쪽만 이름이 바뀌면 이은 폰을 알아보지 못하는데 다른 시험은 초록이다."""
    import ui
    pid = _phone(conn)
    html = _join(conn, own=True)
    for hook in ("data-app-join", "data-app-open", "data-app-panel", "data-app-qr", "data-app-clock", "data-app-url", "data-app-code", "data-app-print",
                 "data-app-msg", "data-app-fix", "data-app-again", "data-app-close", "data-app-phones", "data-app-push", "data-app-done", "data-app-done-text"):
        assert f"[{hook}]" in ui.APPQR_JS, hook                                 # 스크립트가 이 이름을 집는다
        assert re.search(rf'<[^>]*\b{hook}[\s>=]', html), hook                    # 카드가 이 이름을 단다
    assert "[data-app-phone]" in ui.APPQR_JS and f'<li class="app-row" data-app-phone="{pid}"' in html.replace("\n", " ")
    assert "'.app-nm'" in ui.APPQR_JS and re.search(r'data-app-phone="%d".*?class="app-nm"' % pid, html, re.S)


def test_open_button_waits_for_the_script_and_a_noscript_line_says_why(conn):
    """스크립트가 안 돌면 「QR 띄우기」는 아무것도 안 한다 — 단추는 `hidden` 으로 두고 스크립트가 보인다."""
    import ui
    html = _join(conn)
    assert re.search(r'<button [^>]*data-app-open[^>]*\bhidden\b', html)
    assert "openBtn.hidden = false" in ui.APPQR_JS
    assert re.search(r'<noscript>.*?QR.*?</noscript>', html)


def test_address_only_reason_is_true_for_a_key_that_exists_but_cannot_be_used():
    assert "없거나" in app_view.WHY_ADDR_ONLY and "쓸 수 없" in app_view.WHY_ADDR_ONLY


# ── 쓰면서 확인된 것 ─────────────────────────────────────────────────────────────────────────

MARK_TEXTS = ("알림을 누르면 그 화면이 열린다", "답했거나 본 알림이 폰에서 저절로 사라진다", "하루 뒤에도 로그인이 남아 있다",
              "QR 로 잇는다", "접힌 알림이 어느 관제소 것인지 말한다",
              "이름 붙인 녹음이 관제소에서 글이 된다", "밤을 넘긴 뒤에도 통화녹음을 바로 알아챈다", "폰을 다시 켠 뒤에도 통화녹음을 바로 알아챈다")
LATE_TEXT = "늦게 알아챈 통화녹음이 있었다"


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _mark(conn, pid, k, ago):
    applink.marks(conn, pid, [{"k": k, "at": (NOW - ago).isoformat(timespec="seconds")}])


def test_phone_without_marks_says_one_line(conn):
    _phone(conn, permit="wdn_a")
    html = _card(conn)
    assert "쓰면서 확인된 것 — 앱 0.3.1 부터 저절로 적힌다" in _text(html)
    assert "app-marks" not in html and not any(t in html for t in MARK_TEXTS)


def test_marks_fold_counts_and_five_lines(conn):
    pid = _phone(conn, permit="wdn_a")
    _mark(conn, pid, "open", dt.timedelta(hours=3))
    _mark(conn, pid, "stay", dt.timedelta(days=2))
    _mark(conn, pid, "qr", dt.timedelta(minutes=5))
    html = _card(conn)
    box = re.search(r'<details class="app-marks">.*?</details>', html, re.S).group(0)
    assert _text(re.search(r"<summary[^>]*>.*?</summary>", box, re.S).group(0)) == "쓰면서 확인된 것 3/8"
    lines = [_text(li) for li in re.findall(r"<li.*?</li>", box, re.S)]
    assert [line.startswith(t) for line, t in zip(lines, MARK_TEXTS)] == [True] * 8 and len(lines) == 8
    assert lines[0].endswith("3시간 전") and lines[1].endswith("아직") and lines[4].endswith("아직")
    assert "저절로 적힌다" not in html and " open" not in box.split(">", 1)[0]


def test_marks_and_the_door_know_the_same_words_in_the_same_order():
    assert tuple(k for k, _text in app_view.MARKS) + ("late", "got") == applink.MARK_KINDS   # `late` 는 셈 밖의 한 줄, `got` 은 폰 줄의 때다


def test_mark_from_a_fast_phone_clock_reads_as_now(conn):
    """폰 시계가 5분 안으로 앞서면 앞날이 그대로 적힌다(`applink._seen_at`) — 「4분 후」 가 아니라 「방금」 이다."""
    pid = _phone(conn, permit="wdn_a")
    conn.executemany("INSERT INTO app_mark(phone_id,k,first_at,last_at) VALUES(?,?,?,?)",
                     [(pid, k, at, at) for k, at in (("open", (NOW + dt.timedelta(minutes=4)).isoformat(timespec="seconds")),
                                                     ("drop", (NOW - dt.timedelta(minutes=4)).isoformat(timespec="seconds")))])
    lines = [_text(li) for li in re.findall(r"<li.*?</li>", re.search(r'<details class="app-marks">.*?</details>', _card(conn), re.S).group(0), re.S)]
    assert lines[0].endswith("방금") and lines[1].endswith("4분 전")


def test_marks_are_the_phones_own_and_unlinked_phone_leaves(conn):
    a = _phone(conn, "폰 가", permit="wdn_a")
    b = _phone(conn, "폰 나", permit="wdn_b")
    _mark(conn, a, "open", dt.timedelta(hours=1))
    got = {p["id"]: p["marks"] for p in applink.phones(conn)}
    assert list(got[a]) == ["open"] and set(got[a]["open"]) == {"first", "last"} and got[b] == {}
    applink.off(conn, a)
    assert [p["id"] for p in applink.phones(conn)] == [b] and "app-marks" not in _card(conn)
    assert conn.execute("SELECT COUNT(*) FROM app_mark").fetchone()[0] == 1          # 행은 남긴다


def test_late_is_one_line_outside_the_count_only_when_it_happened(conn):
    pid = _phone(conn, permit="wdn_a")
    _mark(conn, pid, "rec", dt.timedelta(hours=1))
    assert LATE_TEXT not in _card(conn)
    _mark(conn, pid, "late", dt.timedelta(hours=2))
    html = _card(conn)
    box = re.search(r'<details class="app-marks">.*?</details>', html, re.S).group(0)
    assert _text(re.search(r"<summary[^>]*>.*?</summary>", box, re.S).group(0)) == "쓰면서 확인된 것 1/8"
    assert len(re.findall(r"<li", box)) == 8 and LATE_TEXT not in "".join(re.findall(r"<li.*?</li>", box, re.S))
    assert _text(re.search(r'<p class="app-mk-late">.*?</p>', box, re.S).group(0)) == f"{LATE_TEXT} 2시간 전"


def test_late_alone_still_shows(conn):
    pid = _phone(conn, permit="wdn_a")
    _mark(conn, pid, "late", dt.timedelta(minutes=1))
    html = _card(conn)
    assert LATE_TEXT in html and "0/8" in html


# ── 「폰 녹음」 화면과 메뉴(판 4 Task 5) — 메뉴 칸은 이은 폰이 하나라도 있는 관제소에만 선다 ──────────────────────────


def _rec_links(html):
    return re.findall(r'<a[^>]*href="/app/rec"[^>]*>', html)


def test_rec_page_opens_in_a_browser_with_one_line_and_the_settings_link(live):
    status, body = live.get("/app/rec")
    assert status == 200
    main = body[body.index('class="card apprec"'):]
    assert "폰 녹음은 관제소 앱에서 연다" in main
    assert re.search(r'<a[^>]* href="/settings#sec-app"[^>]*>.*?폰 앱.*?</a>', main)


def test_menu_has_no_rec_entry_until_a_phone_is_linked(conn):
    assert _rec_links(ui.drawer("")) == []
    assert "/app/rec" not in [p for p, _l, _g in hotkeys.screens()]
    before = ui.menu_ver()
    pid = _phone(conn)
    assert len(_rec_links(ui.drawer(""))) == 1
    assert ("/app/rec", "폰 녹음", "기록") in hotkeys.screens()
    assert ui.menu_ver() != before                                          # 살려 둔 폰 메뉴 시트가 새 메뉴를 받는다
    applink.off(conn, pid)
    assert _rec_links(ui.drawer("")) == [] and ui.menu_ver() == before


def test_menu_rec_entry_stays_while_one_phone_is_left(conn):
    a, _b = _phone(conn, "폰 가"), _phone(conn, "폰 나")
    applink.off(conn, a)
    assert len(_rec_links(ui.drawer(""))) == 1


def test_menu_rec_entry_comes_back_on_boot(conn, monkeypatch):
    _phone(conn)
    monkeypatch.setattr(ui, "_APP_PHONE", False)                              # 새로 뜬 콘솔
    applink.warm_menu()
    assert ui.app_phone() is True


def test_prebuild_process_follows_the_linked_phone(conn, monkeypatch):
    _phone(conn)
    key = ("/issues", None, True, None)
    ctx = console.target_ctx(key)
    assert ctx["shell"]["phone"] is True
    monkeypatch.setattr(ui, "_APP_PHONE", False)                              # 짓기 프로세스는 제 캐시가 비어 있다
    console.render_target(key, ctx, adopt_shell=True)
    assert ui.app_phone() is True


# ── 「옮긴 파일 지우기」 한 줄(이슈 #20704 판 1 Task 4, 시안 D1~D7) ────────────────────────────

def _off(at):
    """`phonefiles.summary` 의 때 꼴 — 오프셋이 붙은 ISO 초."""
    return None if at is None else at.astimezone().isoformat(timespec="seconds")


def _files(**kw):
    """`phonefiles.summary` 의 값 — 도는 폰(폴더 둘, 파일 37개, 기다리는 부탁 1건, 16:10 에 보냄)."""
    base = {"on": True, "off_at": None, "beat_at": _off(NOW.replace(hour=16, minute=10)), "noaccess": False,
            "n_folders": 2, "n_files": 37, "wait": 1,
            "folders": [{"path": "DCIM/Camera", "types": ["mp4"], "keep": True, "state": "ok", "n": 12},
                        {"path": "Documents/Scans", "types": ["pdf"], "keep": False, "state": "ok", "n": 25}],
            "last": []}
    return {**base, **kw}


def _ask(**kw):
    base = {"rid": "r1", "tool": "video-mover", "key": "k", "folder": "DCIM/Camera", "name": "a.mp4", "size": 2_100_000_000,
            "place": "", "state": "deleted", "why": None, "asked_at": _off(NOW), "done_at": _off(NOW.replace(hour=15, minute=55)),
            "keep_until": None, "restored_at": None}
    return {**base, **kw}


def _line(got, direct=True):
    return app_view.files_line(got, direct, NOW)


def _summary_text(html):
    return _text(re.search(r"<summary[^>]*>(.*?)</summary>", html, re.S).group(1))


def test_line_running():
    html = _line(_files())
    assert html.startswith('<details class="app-marks app-files">')
    assert _summary_text(html) == "옮긴 파일 지우기 · 폴더 2개 · 파일 37개 · 폰이 16:10 에 보냄 · 부탁 1건 기다림"
    body = _text(html)
    for word in ("DCIM/Camera", "mp4 · 7일 보관", "12개", "Documents/Scans", "pdf · 바로 지움", "25개"):
        assert word in body, word
    assert "최근 결과" not in body and 'class="wn"' not in html


def test_line_without_wait_has_no_last_piece():
    assert _summary_text(_line(_files(wait=0))).endswith("폰이 16:10 에 보냄")


@pytest.mark.parametrize("beat,want", [(NOW - dt.timedelta(hours=19, minutes=50), "폰이 어제 22:10 에 보냄"),
                                       (dt.datetime(2026, 12, 19, 9, 30), "폰이 12-19 09:30 에 보냄")])
def test_line_time_of_an_earlier_day(beat, want):
    assert want in _summary_text(_line(_files(beat_at=_off(beat))))


def test_line_late_after_72h():
    at = NOW - dt.timedelta(hours=72)
    plain = _line(_files(beat_at=_off(at)))
    assert "폰이 마지막으로" not in plain and 'class="wn"' not in plain
    late = _line(_files(beat_at=_off(at - dt.timedelta(seconds=1))))
    assert '<span class="wn">폰이 마지막으로 보낸 때 3일 전(12-18 17:59)</span>' in late
    long = _line(_files(beat_at=_off(NOW - dt.timedelta(days=20))))
    assert "20일 전(12-01 18:00)" in long


def test_line_noaccess():
    got = _files(noaccess=True, wait=0, folders=[{"path": "DCIM/Camera", "types": ["mp4"], "keep": True, "state": "noaccess", "n": 12}])
    html = _line(got)
    assert _summary_text(html) == "옮긴 파일 지우기 · 폰의 파일 접근이 꺼져 멈춤 · 폴더 2개 · 폰이 16:10 에 보냄"
    assert '<span class="wn">폰의 파일 접근이 꺼져 멈춤</span>' in html
    assert "12개" not in html and "37개" not in html and "mp4 · 7일 보관" in _text(html)


@pytest.mark.parametrize("state,want", [("missing", "폰에 이 폴더가 없다"), ("unreadable", "폰이 이 폴더를 못 읽었다")])
def test_folder_that_cannot_be_read_says_so_instead_of_a_count(state, want):
    got = _files(folders=[{"path": "Documents/Scans", "types": ["pdf"], "keep": False, "state": state, "n": 25}])
    html = _line(got)
    assert f'<span class="wn">{want}</span>' in html and "25개" not in html and "바로 지움" not in html


def test_line_off_is_flat():
    got = _files(on=False, off_at=_off(dt.datetime(2026, 12, 20, 11, 5)), n_folders=0, n_files=0, wait=0, folders=[], last=[_ask()])
    html = _line(got)
    assert "<details" not in html and "a.mp4" not in html
    assert html.startswith('<span class="app-fl-off num">')
    assert _text(html) == "옮긴 파일 지우기 · 폰에서 껐거나 보낼 곳을 바꿨다(12-20 11:05)"
    assert _text(_line(got, direct=False)) == _text(html)


def test_never_on_has_no_line(conn):
    assert _line(None) == "" and _line(None, direct=False) == ""
    _phone(conn, permit="wdn_a")
    card = _card(conn, direct=True)
    assert "app-files" not in card and "app-fl-off" not in card


def test_results_words_icons_and_order():
    last = [_ask(name="new.mp4", place="D:\\영상\\new.mp4"),
            _ask(name="d.mp4", state="differs", size=1_400_000_000, done_at=_off(NOW - dt.timedelta(days=1))),
            _ask(name="f.pdf", state="failed", why="io", size=18_000_000, tool="scan-box"),
            _ask(name="g.mp4", state="gone", size=410_000_000),
            _ask(name="s.pdf", size=3_200_000)]
    html = _line(_files(last=last))
    text = _text(html)
    assert "최근 결과 5건" in text and "PC 사본 D:\\영상\\new.mp4" in text
    assert "지움 · video-mover" in text and "이미 없음 · video-mover" in text
    assert '<span class="wn"><span class="msr" aria-hidden="true">info</span>달라서 남김</span> · video-mover' in html
    assert "warning</span>못 지움</span> · 폰이 지우기를 받아 주지 않았다 · scan-box" in html
    assert "2.1GB" in text and "3.2MB" in text and "18MB" in text and "410MB" in text and "1.4GB" in text
    assert "15:55" in text and "12-20 18:00" in text and "어제" not in text
    assert text.index("new.mp4") < text.index("d.mp4") < text.index("f.pdf")


def test_restored_word():
    html = _line(_files(last=[_ask(restored_at=_off(NOW))]))
    assert "지움 · 폰에서 되살림 · video-mover" in _text(html) and "delete</span>지움 · 폰에서 되살림" in html


def test_results_twenty_newest(conn):
    import phonefiles as pf
    pid = _phone(conn, permit="wdn_a")
    epoch, fid = "e1" * 8, "f1" * 8
    pf.beat(conn, pid, {"epoch": epoch, "folders": [{"id": fid, "path": "DCIM/Camera", "types": ["mp4"], "keep": True, "state": "ok",
                                                   "n": 0, "fp": "0" * 64}]}, now=NOW)
    ids = [pf.ask(conn, "mover", {"key": f"k{i}", "folder": "DCIM/Camera", "name": f"v{i:02}.mp4", "size": 10, "sha256": "b" * 64},
                  now=NOW)[0]["rid"] for i in range(25)]
    pf.done(conn, pid, {"items": [{"id": rid, "result": "deleted", "at": _off(NOW - dt.timedelta(minutes=30 - i))}
                                  for i, rid in enumerate(ids)]}, now=NOW)
    html = app_view.files_line(pf.summary(conn, pid, now=NOW), True, NOW)
    text = _text(html)
    assert "최근 결과 20건" in text and "v24.mp4" in text and "v05.mp4" in text and "v04.mp4" not in text
    assert text.index("v24.mp4") < text.index("v05.mp4")


_SECRETS = ("DCIM/Camera", "Documents/Scans", "mp4", "secret-name", "video-mover", "secret-place", "최근 결과", "PC 사본")


def test_relay_has_counts_only(conn):
    got = _files(last=[_ask(name="secret-name.mp4", place="secret-place")])
    html = _line(got, direct=False)
    assert "<details" not in html and html.startswith('<span class="app-fl-off num">')
    assert _text(html).startswith("옮긴 파일 지우기 · 폴더 2개 · 파일 37개 · 폰이 16:10 에 보냄 · 부탁 1건 기다림")
    assert "폴더와 파일 이름은 관제소를 도메인이 아닌 직접 주소로 열어야 보인다" in html
    for word in _SECRETS:
        assert word not in html, word
    pid = _phone(conn, permit="wdn_a")
    phones = applink.phones(conn)
    phones[0]["files"] = got
    card = app_view.settings_card(TOKEN, phones, now=NOW)                      # `direct` 를 안 주면 이름을 안 싣는다
    assert pid and "폴더 2개" in card
    for word in _SECRETS:
        assert word not in card, word


def test_escape():
    got = _files(folders=[{"path": "a<b>", "types": ["mp4"], "keep": True, "state": "ok", "n": 1}],
                 last=[_ask(name="<img src=x>.mp4", place="<b>x</b>", tool="t<i>")])
    html = _line(got)
    assert "<img" not in html and "<b>" not in html and "<i>" not in html
    assert "&lt;img src=x&gt;.mp4" in html and "&lt;b&gt;x&lt;/b&gt;" in html and "a&lt;b&gt;" in html and "t&lt;i&gt;" in html
    assert "<a " not in html                                                    # `place` 는 링크가 아니다


def test_live_settings_page_direct_and_relay(conn, monkeypatch, relay_srv):
    import phonefiles as pf
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    pid = _phone(conn, permit="wdn_a")
    epoch, fid, sha = "e1" * 8, "f1" * 8, "b" * 64
    out = pf.beat(conn, pid, {"epoch": epoch, "folders": [{"id": fid, "path": "Secret/Folder", "types": ["mp4"], "keep": True,
                                                          "state": "ok", "n": 1, "fp": sha}]})
    assert out["want"] == [fid]
    pf.put_part(conn, pid, {"epoch": epoch, "folder": fid, "fp": sha, "part": 0, "last": True, "files": [["secret-file.mp4", 10, 0]]})
    rid = pf.ask(conn, "secret-tool", {"key": "k", "folder": "Secret/Folder", "name": "secret-file.mp4", "size": 10, "sha256": sha,
                                       "place": "secret-place"})[0]["rid"]
    pf.done(conn, pid, {"items": [{"id": rid, "result": "differs", "at": dt.datetime.now().astimezone().isoformat()}]})
    with LiveConsole() as c:
        status, page = c.get("/settings")
    assert status == 200
    for word in ("Secret/Folder", "secret-file.mp4", "secret-tool", "secret-place"):
        assert word in page, word
    status, _h, raw = relay_request(relay_srv, "GET", "/settings")
    relayed = raw.decode()
    assert status == 200 and "옮긴 파일 지우기" in relayed and "직접 주소로 열어야 보인다" in relayed
    for word in ("Secret/Folder", "secret-file", "secret-tool", "secret-place"):
        assert word not in relayed, word


def test_settings_card_follows_the_test_folder_scope(conn):
    import defaults
    import phonefiles as pf
    pid = _phone(conn, permit="wdn_a")
    folders = [{"id": fid, "path": path, "types": ["mp4"], "keep": True, "state": "ok", "n": 0, "fp": "0" * 64}
               for fid, path in (("f1" * 8, "Secret/Folder"), ("f2" * 8, "Download/watchdog-test"))]
    pf.beat(conn, pid, {"epoch": "e1" * 8, "folders": folders})
    for key, folder in (("a", "Secret/Folder"), ("b", "Download/watchdog-test")):
        rid = pf.ask(conn, "mover", {"key": key, "folder": folder, "name": f"file-{key}.mp4", "size": 10, "sha256": "b" * 64})[0]["rid"]
        pf.done(conn, pid, {"items": [{"id": rid, "result": "deleted", "at": dt.datetime.now().astimezone().isoformat()}]})
    card = settings_page._app_card(TOKEN)
    assert "폴더 2개" in card and "Secret/Folder" in card and "file-a.mp4" in card
    defaults.put(conn, "app.files_scope", "test")
    card = settings_page._app_card(TOKEN)
    assert "폴더 1개" in card and "Download/watchdog-test" in card and "file-b.mp4" in card
    assert "Secret" not in card and "file-a.mp4" not in card


def test_app_lead_names_the_files_feature(conn):
    assert "「옮긴 파일 지우기」를 쓰려면 이 QR 도 한 번 찍는다" in _card(conn)


def test_a_failing_summary_only_costs_that_phones_line(conn, monkeypatch, capsys):
    import phonefiles as pf
    bad, good = _phone(conn, "지는 폰", permit="wdn_a"), _phone(conn, "되는 폰", permit="wdn_b")
    pf.beat(conn, good, {"epoch": "e1" * 8, "folders": []})

    real = pf.summary

    def summary(c, phone_id, **kw):
        if phone_id == bad:
            raise RuntimeError("secret-file.mp4")
        return real(c, phone_id, **kw)

    monkeypatch.setattr(pf, "summary", summary)
    card = settings_page._app_card(TOKEN)
    assert "못 읽었다: " not in card and "지는 폰" in card and "되는 폰" in card
    assert card.count('action="/settings/app/off"') == 2 and "폰 잇기" in card and "data-app-push" in card
    assert card.count("옮긴 파일 지우기 · 지금 못 읽었다") == 1 and "폴더 0개" in card
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "secret-file" not in err and "secret-file" not in card


# ── 바로 보내기(이슈 #20775) ────────────────────────────────────────────────────────────────

WP_OFF = {"on": False, "key": False, "fallback": False, "copy": False}
WP_ON = {"on": True, "key": True, "fallback": False, "copy": False}


def _p(**kw):
    base = {"id": 7, "label": "폰7", "created": "2026-12-01T10:00:00", "last_at": "", "push": "on", "way": "wp",
            "has_addr": True, "push_at": "", "push_err": "", "moved": True, "sent_at": "", "got_at": "", "marks": {}}
    base.update(kw)
    return base


def _wcard(phones, wp, **kw):
    return app_view.settings_card(TOKEN, phones, now=NOW, wp=wp, **kw)


def _push_part(html):
    return html.split("data-app-push>", 1)[1]


def test_card_unchanged_words_when_off():
    server = _p(way="server", moved=False)
    for own in (False, True):
        before = _push_part(_wcard([server], None, own=own))
        after = _push_part(_wcard([server], WP_OFF, own=own))
        status, ok, note, _ = app_view.push_line([server], own)
        for part in (before, after):
            assert status in part and note in part
        assert "이 관제소가 폰으로 바로 보내기" in after and "팀 서버를 거치지 않는다. 폰에서 앱을 한 번 열면 바뀐다" in after
        assert 'name="act" value="on"' in after and 'action="/settings/app/direct"' in after
        assert "바로 보내기" not in before and "폰에서 앱을 열면 바로 보내기로 바뀐다" not in _wcard([server], WP_OFF, own=own)


def test_card_on_has_status_confirms_and_the_switch():
    html = _push_part(_wcard([_p()], WP_ON))
    assert "이 관제소가 바로 보낸다" in html and "팀 서버가 보낸다" not in html and "이 PC 가 직접 보낸다" not in html
    assert html.count('<details class="app-off">') == 2
    for act in ("new-key", "off", "fallback-on"):
        assert f'name="act" value="{act}"' in html
    assert "키 새로 만들기" in html and "끄고 키 지우기" in html and "바로 보내기가 지면 팀 서버로" in html
    assert 'role="switch" aria-checked="false"' in html
    assert html.count(f'name="token" value="{TOKEN}"') == 3
    on = _push_part(_wcard([_p()], dict(WP_ON, fallback=True)))
    assert 'role="switch" aria-checked="true"' in on and 'value="fallback-off"' in on


def test_card_on_without_a_key_file_says_so():
    html = _push_part(_wcard([_p(way="", push="none", push_err="no_key", has_addr=True)], dict(WP_ON, key=False)))
    assert "알림 키 파일이 없다. 키를 새로 만들면 폰이 앱을 열 때 돌아온다" in html
    assert 'name="act" value="new-key"' in html and 'name="act" value="off"' in html
    assert "이 관제소가 바로 보낸다" not in html


@pytest.mark.parametrize("on", [False, True])
def test_card_in_a_copy_has_no_buttons(on):
    html = _push_part(_wcard([_p()], dict(WP_ON, on=on, copy=True)))
    assert "사본 관제소에서는 켤 수 없다" in html and "<button" not in html and "<form" not in html


@pytest.mark.parametrize("sent,got,said", [(1, 9, True), (1, 1, False), (9, 1, False), (1, None, False), (None, 1, False)])
def test_late_receipt_does_not_read_as_missed(sent, got, said):
    at = lambda m: "" if m is None else (NOW - dt.timedelta(minutes=m)).isoformat(timespec="seconds")      # noqa: E731
    assert ("(앱을 열면 새로 적힌다)" in _wcard([_p(way="wp", moved=True, sent_at=at(sent), got_at=at(got))], WP_ON)) is said


@pytest.mark.parametrize("way,label", [("wp", "이 관제소가 바로"), ("own", "이 PC 의 Firebase 키로 바로"), ("server", "팀 서버를 거쳐")])
def test_row_says_the_way_and_the_times(way, label):
    ago = (NOW - dt.timedelta(minutes=3)).isoformat(timespec="seconds")
    row = _wcard([_p(way=way, moved=way == "wp", sent_at=ago)], WP_ON)
    assert label in row and re.search(r'보낸 때 <span class="num">3분 전</span>', row)
    assert re.search(r'폰이 받은 때 <span class="num">아직</span>', row)
    hint = "폰에서 앱을 열면 바로 보내기로 바뀐다. 안 바뀌면 앱을 업데이트한다"
    assert (hint in row) == (way != "wp")
    assert hint not in _wcard([_p(way=way, moved=False)], WP_OFF)


def test_row_has_the_test_button_and_a_status_place():
    html = _wcard([_p()], WP_ON)
    assert re.search(r'<button type="button" class="app-btn" data-app-test aria-label="폰7 시험 알림">', html)
    assert re.search(r'<span class="app-test-out" role="status" data-app-test-out></span>', html)
    assert f'data-app-tests data-token="{TOKEN}"' in html


def test_row_without_a_route_has_no_way_word():
    html = _wcard([_p(way="", push="none", moved=False, has_addr=False)], WP_OFF)
    assert "이 관제소가 바로" not in html and "팀 서버를 거쳐" not in html and "Firebase 키로 바로" not in html
    assert "시험 알림" in html


@pytest.mark.parametrize("word,head", [
    ("key", "구글이 이 관제소의 알림 키를 거절했다. 키를 새로 만들고 폰에서 앱을 연다"),
    ("no_key", "이 관제소의 알림 키 파일이 없다. 키를 새로 만든다"),
    ("push", "구글 푸시 서버가 받지 않았다. 다음 알림 때 다시 해 본다"),
    ("limit", "구글 푸시 서버"), ("net", "구글 푸시 서버"), ("size", "구글 푸시 서버"),
    ("gone", None),
])
def test_why_splits_by_way(word, head):
    push = "dead" if word == "gone" else "on"
    p = _p(push=push, push_err=word)
    status, why = app_view.push_text(p, fallback=True)
    assert status == "알림이 안 온다" and why == app_view.why_text("wp", word, True, True)
    assert why == app_view.WHY["gone"] if word == "gone" else head in why
    assert "팀 서버로 돌리지 않았다" not in why
    assert app_view.push_text(p)[1] == why + ". 팀 서버로 돌리지 않았다"
    assert "Firebase" not in why
    old = app_view.push_text(_p(push=push, push_err=word, moved=False, way="server"))[1]
    assert old == app_view.WHY[word]                                     # 팀 서버·Firebase 길의 글은 그대로


def test_moved_phone_with_no_key_reads_as_this_console():
    p = _p(way="", push="none", push_err="no_key")
    html = _wcard([p], dict(WP_ON, key=False))
    assert "이 관제소의 알림 키 파일이 없다" in html and app_view.WHY_OWN_KEY not in html and "놓는 방법" not in html


def test_card_never_shows_secret(conn, monkeypatch):
    public = wppush.make_key(config.APP_PUSH_KEY)
    monkeypatch.setattr(applink, "WP_SENDER", wppush.Sender(config.APP_PUSH_KEY))
    tracker.setting_set(conn, applink.DIRECT_KEY, "1")
    pid = _phone(conn)
    applink.set_push(conn, pid, "", "", "wp:SECRETADDR")
    pem = pathlib.Path(config.APP_PUSH_KEY).read_text()
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)
    card = settings_page._app_card(TOKEN)
    assert "이 관제소가 바로 보낸다" in card and "이 관제소가 바로" in card
    for secret in (public, "SECRETADDR", "PRIVATE KEY", pem.splitlines()[1]):
        assert secret not in card


def test_settings_page_passes_the_state_and_the_script(live, conn):
    page = live.get("/settings")[1]
    assert "이 관제소가 폰으로 바로 보내기" in page or "사본 관제소에서는 켤 수 없다" in page
    assert ui.APPTEST_JS in page


def test_direct_route(live, conn, monkeypatch):
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)
    assert live.post("/settings/app/direct", {"act": "on"}, token="wrong")[0] == 403
    assert live.post("/settings/app/direct", {"act": "on"})[0] == 403
    assert not os.path.exists(config.APP_PUSH_KEY)
    for act, direct, back in (("on", "1", ""), ("fallback-on", "1", "1"), ("fallback-off", "1", ""), ("new-key", "1", ""), ("zz", "1", ""), ("off", "", "")):
        code, loc, _ = live.post("/settings/app/direct", {"act": act}, token=TOKEN)
        assert (code, loc) == (303, "/settings#sec-app"), act
        assert (tracker.setting_get(conn, applink.DIRECT_KEY), tracker.setting_get(conn, applink.FALLBACK_KEY)) == (direct, back), act
    assert not os.path.exists(config.APP_PUSH_KEY)


def test_a_press_that_failed_says_why_until_one_works(live, conn, monkeypatch):
    monkeypatch.setattr(teamapi, "LIVE_DB", tracker.DB_PATH)
    said = "방금 누른 것이 안 됐다. 알림 키를 만들지 못했다"
    with monkeypatch.context() as m:
        m.setattr(wppush, "make_key", lambda path: (_ for _ in ()).throw(OSError("disk")))
        assert live.post("/settings/app/direct", {"act": "on"}, token=TOKEN)[0] == 303
        assert said in live.get("/settings")[1]
    live.post("/settings/app/direct", {"act": "on"}, token=TOKEN)
    assert said not in live.get("/settings")[1] and applink.direct_on(conn)


def test_direct_route_in_a_copy_goes_back_without_a_key(live, conn, monkeypatch, tmp_path):
    monkeypatch.setattr(teamapi, "LIVE_DB", str(tmp_path / "root" / "tracker.db"))
    code, loc, _ = live.post("/settings/app/direct", {"act": "on"}, token=TOKEN)
    assert (code, loc) == (303, "/settings#sec-app") and not os.path.exists(config.APP_PUSH_KEY)


def _api(live, path, body, token=TOKEN):
    hdr = {"Content-Type": "application/json"}
    if token:
        hdr["X-Watchdog-Token"] = token
    code, _, text = live.request("POST", path, hdr, body.encode() if isinstance(body, str) else json.dumps(body).encode())
    return code, text


def test_test_routes(live, conn):
    pid = _new_phone(permit="")
    code, text = _api(live, "/api/app/test", {"id": pid})
    got = json.loads(text)
    assert code == 200 and got["ok"] is False and got["why"] and got["got"] == "" and got["way"] == ""
    assert _api(live, "/api/app/test/got", {"id": pid}) == (200, '{"got": ""}')
    for path in ("/api/app/test", "/api/app/test/got"):
        assert _api(live, path, {"id": 999})[0] == 404
        for bad in ({}, {"id": "1"}, {"id": True}, "[", "[1]"):
            assert _api(live, path, bad)[0] == 400, (path, bad)
        assert _api(live, path, {"id": pid}, token="")[0] == 403
        assert _api(live, path, {"id": pid}, token="wrong")[0] == 403


def test_test_routes_work_through_the_domain_relay(conn, monkeypatch, relay_srv):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    pid = _new_phone(permit="")
    hdr = {"X-Watchdog-Token": TOKEN, "Content-Type": "application/json"}
    for path in ("/api/app/test", "/api/app/test/got"):
        code, _, body = relay_request(relay_srv, "POST", path, hdr, json.dumps({"id": pid}).encode())
        assert code == 200, (path, body)


def test_got_poll_is_not_a_human_press():
    """1초마다 묻는 `test/got` 가 「사람이 눌렀다」로 세지면 지어 둔 화면이 모두 버려진다."""
    assert console._human_press("/api/app/test/got", {"X-Watchdog-Token": "t", "Sec-Fetch-Site": "same-origin"}) is False


# ── 확인 칸을 편 모양을 진짜 브라우저로 — 「그만」이 확인 단추를 덮으면 가운데를 눌러도 취소된다 ──────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")

_OPEN_CONFIRMS = r"""
const { chromium } = require(__PW__);
(async () => {
  const b = await chromium.launch(), out = [];
  for (const width of [1280, 390]) {
    const p = await b.newPage({ viewport: { width, height: 900 } });
    await p.setContent(__HTML__);
    out.push(...await p.evaluate((width) => [...document.querySelectorAll('.app-off')].map((d) => {
      document.querySelectorAll('.app-off').forEach((x) => { x.open = x === d; });
      const s = d.querySelector('summary').getBoundingClientRect(), t = d.querySelector('button[type=submit]').getBoundingClientRect();
      const name = d.querySelector('button[type=submit]').textContent.trim();
      return { width, name, shown: t.width > 40 && s.width > 40, over: s.left < t.right && t.left < s.right && s.top < t.bottom && t.top < s.bottom };
    }), width));
  }
  console.log(JSON.stringify(out)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_cancel_does_not_cover_the_confirm_button(tmp_path):
    phone = {"id": 1, "label": "폰 A", "created": None, "last_at": None, "push": "on", "push_err": ""}
    card = app_view.settings_card(TOKEN, [phone], now=NOW, wp={"on": True, "key": True, "fallback": False, "copy": False})
    css = (pathlib.Path(app_view.__file__).parent / "web" / "settings.css").read_text(encoding="utf-8")
    html = f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>{css}</style><body>{card}</body>'
    js = tmp_path / "t.js"
    js.write_text(_OPEN_CONFIRMS.replace("__PW__", json.dumps(PW)).replace("__HTML__", json.dumps(html).replace("</", "<\\/")), encoding="utf-8")
    r = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert len(rows) == 6 and all(x["shown"] for x in rows), rows                       # 끊기·키 새로 만들기·끄고 키 지우기 × 두 폭
    assert [x for x in rows if x["over"]] == []
