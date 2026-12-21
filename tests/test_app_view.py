"""설정 화면 「폰 앱」 카드(이슈 #20594 판 1 Task 6) — 그리기와 `POST /settings/app/off`."""
import datetime as dt
import re

import pytest

import app_view
import applink
import console
import settings_page
import teamapi
import tracker
from helpers import LiveConsole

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
    assert "아직 이은 폰이 없다" in html and "GitHub 로 로그인하면 이어진다" in html
    assert "끊기" not in html and "QR" not in html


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


@pytest.mark.parametrize("err", ["permit", "gone", "limit", "push", "no_key", "net", "old_server", "size", "relink"])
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


def test_a_silent_phone_has_its_own_icon_and_the_scan_sees_it():
    import icon_scan
    assert ">notifications<" in _one() and ">notifications_off<" not in _one()
    assert ">notifications_off<" in _one(push_err="net") and ">notifications<" not in _one(push_err="net")
    assert "notifications_off" in icon_scan.scan_sources()                    # 스캔이 못 보면 폰트에서 빠져 글자로 뜬다


def test_confirm_takes_no_particle_after_the_name_and_names_the_button():
    html = _one()
    assert "<b>폰 A</b> 을" not in html and "<b>폰 A</b> — 이 폰을 끊는다." in html
    assert '<button class="app-btn dg" type="submit" aria-label="폰 A 끊기">끊기</button>' in html
