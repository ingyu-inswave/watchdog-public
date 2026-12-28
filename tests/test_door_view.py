"""설정 화면 「등록한 기기」 카드와 문을 다루는 끝점(이슈 #20757 작업 5) — 문을 세운 루프백 콘솔에 진짜 요청을 보낸다.

값(토큰·쿠키·코드)을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다 — 실패 글에 값이 찍히지 않게."""
import datetime
import html
import http.client
import json
import re
import urllib.parse

import pytest

import config
import console
import devdoor
import door_view
import findlist
import relayproto
import settings_page
import tlsserve
import tracker
from helpers import relay_request
from test_door_gate import CHROME, FILE_TOKEN, _db, _oplog, door, stand  # noqa: F401 — `door`·`stand` 는 픽스처다

BACK = "/settings#sec-door"
DIRECT = "https://direct.example:8097"


def _card(text):
    """설정 화면에서 「등록한 기기」 카드만."""
    i = text.index('id="sec-door"')
    return text[text.rindex("<div", 0, i):text.index('id="sec-stage"', i)]


def _page(d, cookie="", headers=None):
    r = d.get("/settings", headers, cookie=cookie)
    assert r.code == 200
    return _card(r.text)


def _visible(card):
    """태그를 걷은 화면 글."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", card)).split())


def _setting():
    return _db(lambda c: tracker.setting_get(c, devdoor.SETTING))


def _devices():
    return _db(devdoor.devices)


def _form(d, path, fields=(), cookie="", token=None):
    return d.post(path, {"token": d.page_token if token is None else token, **dict(fields)}, cookie=cookie)


def _api(d, action, fields=(), token=None, cookie=""):
    r = d.post(f"/api/door/{action}", fields, {"X-Watchdog-Token": d.page_token if token is None else token}, cookie=cookie)
    return r, (json.loads(r.body) if "json" in (r.headers.get("Content-Type") or "") else None)


# ── 카드의 상태 셋 ───────────────────────────────────────────────────────────

def test_off_and_unregistered_offers_to_register(stand):
    card = _page(stand)
    seen = _visible(card)
    assert "문이 꺼져 있습니다. 이 주소에 닿는 사람은 누구나 관제소를 쓸 수 있습니다. 쓰는 기기를 모두 등록한 뒤 켜세요." in seen
    assert "이 기기는 아직 등록 전입니다" in seen and "이 기기 등록" in seen
    assert re.search(r'<form[^>]*method="post"[^>]*action="/device"', card)
    assert f'name="next" value="{BACK}"' in card and 'name="token"' in card
    assert re.search(r'name="label"[^>]*value="Chrome · Linux"', card)
    assert "아직 등록한 기기가 없습니다" in seen                       # 켜기 단추 자리의 까닭
    assert 'action="/settings/door/on"' not in card
    assert "새 기기 등록" not in seen                                    # 코드 칸은 켠 뒤에만


def test_registering_from_the_card_returns_to_it_and_counts_as_used(stand):
    token = re.search(r'name="token" value="([^"]+)"', _page(stand)).group(1)
    r = stand.post("/device", {"token": token, "label": "타워 Chrome", "next": BACK})
    assert r.code == 303 and r.loc == BACK
    cookie = r.headers["Set-Cookie"].split(";", 1)[0]
    card = _page(stand, cookie)                                          # 돌아온 요청이 `last_at` 을 적는다
    seen = _visible(card)
    assert "타워 Chrome · 이 기기" in seen and "방금 씀" in seen
    assert "아직 등록 전입니다" not in seen
    assert 'action="/settings/door/on"' in card                          # 그래서 바로 켤 수 있다


def test_ready_reason_stands_where_the_button_would(stand):
    _db(lambda c: devdoor.register_open(c, "안 쓴 기기"))
    card = _page(stand)
    seen = _visible(card)
    assert "접속한 기기가 아직 없습니다" in seen and "아직 안 씀" in seen
    assert 'action="/settings/door/on"' not in card


def test_turn_on_confirmation_lists_devices_and_warns_an_unregistered_browser(stand):
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)                                                 # 한 번 써서 켤 수 있게
    card = _page(stand)                                                  # 등록 안 한 브라우저가 본다
    confirm = card[card.index("<details"):card.index("</details>") + 10]
    assert "문 켜기" in _visible(confirm) and "타워 Chrome" in confirm
    assert "지금 이 브라우저는 등록되어 있지 않아" in _visible(confirm)
    mine = _page(stand, cookie)
    assert "지금 이 브라우저는 등록되어 있지 않아" not in _visible(mine)


def test_card_says_the_token_was_never_turned_until_it_is(stand):
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    card = _page(stand, cookie)
    confirm = card[card.index("<details"):card.index("</details>") + 10]
    assert devdoor.UNTURNED in _visible(confirm) and devdoor.TURN_CMD in _visible(confirm)
    assert _form(stand, "/settings/door/on", cookie=cookie).code == 303 and _setting() == "1"     # 막지는 않는다
    assert devdoor.UNTURNED in _visible(_page(stand, cookie))
    _db(devdoor.mark_turned)
    assert "토큰을 아직" not in _visible(_page(stand, cookie))
    _db(lambda c: devdoor.set_on(c, False))
    assert "토큰을 아직" not in _visible(_page(stand, cookie))


def test_on_state_shows_close_cut_and_new_device(stand):
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    assert _form(stand, "/settings/door/on", cookie=cookie).code == 303
    card = _page(stand, cookie)
    seen = _visible(card)
    assert "문이 켜져 있습니다. 직접 주소는 아래 기기에서만 열립니다." in seen and "문 끄기" in seen
    assert 'action="/settings/door/close"' in card and 'action="/settings/door/off"' in card
    assert "새 기기 등록" in seen and "폰은 카메라로 QR 을 찍고, PC 는 직접 주소를 열어 코드를 넣습니다." in seen
    assert "data-door-issue" in card and "<svg" not in card             # 코드는 누를 때만 만든다
    assert "마지막 기기입니다" in seen and "watchdog door code" in seen
    assert "지금 쓰는 이 브라우저도 바로 닫힙니다" in seen


def test_only_the_last_device_gets_the_revive_hint(door):
    first = door.register("첫 기기")
    assert "watchdog door code" in _visible(_page(door, first))
    door.register("둘째 기기")
    assert "watchdog door code" not in _visible(_page(door, first))


def test_no_revive_hint_while_the_door_is_off(stand):
    """꺼져 있으면 마지막 기기를 끊어도 화면이 열린다 — 되살릴 것이 없다."""
    seen = _visible(_page(stand, stand.register("첫 기기")))
    assert "이 기기의 등록을 끊습니다" in seen and "마지막 기기입니다" not in seen


@pytest.mark.parametrize("label", ['"><img onerror=x>', "</script><b>x"])
def test_a_hostile_label_stays_text(door, label):
    card = _page(door, door.register(label))
    assert label not in card and html.escape(label, quote=True) in card.replace("&#34;", "&quot;")
    assert "<img" not in card and "</script><b>" not in card


# ── 폼 ──────────────────────────────────────────────────────────────────────

def test_turning_on_is_refused_without_a_used_device(stand):
    for _ in range(2):                                                   # 0대, 그 다음 안 쓴 1대
        r = _form(stand, "/settings/door/on")
        assert r.code == 303 and r.loc == BACK and _setting() != "1"
        _db(lambda c: devdoor.register_open(c, "안 쓴 기기"))


def test_on_cut_and_close_go_back_to_the_card(stand):
    cookie = stand.register("타워 Chrome")
    other = stand.register("폰")
    _page(stand, cookie)
    r = _form(stand, "/settings/door/on", cookie=cookie)
    assert r.code == 303 and r.loc == BACK and _setting() == "1"
    phone = next(d for d in _devices() if d["label"] == "폰")
    r = _form(stand, "/settings/door/off", {"id": str(phone["id"])}, cookie=cookie)
    assert r.code == 303 and r.loc == BACK and [d["label"] for d in _devices()] == ["타워 Chrome"]
    assert stand.get("/issues", cookie=other).code == 401
    r = _form(stand, "/settings/door/close", cookie=cookie)
    assert r.code == 303 and r.loc == BACK and _setting() == "0"


@pytest.mark.parametrize("path", ["/settings/door/on", "/settings/door/off", "/settings/door/close"])
def test_forms_refuse_a_wrong_token(stand, path):
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    assert _form(stand, path, {"id": "1"}, cookie=cookie, token="nope").code == 403
    assert len(_devices()) == 1 and _setting() != "1"


@pytest.mark.parametrize("raw", ["", "abc", "-1", "99999999999999999999", "７"])
def test_cut_ignores_a_bad_id(stand, raw):
    stand.register("타워 Chrome")
    assert _form(stand, "/settings/door/off", {"id": raw}).code == 303 and len(_devices()) == 1


# ── JSON 끝점 ────────────────────────────────────────────────────────────────

def test_code_answer_carries_qr_and_stays_out_of_the_log(stand, monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", DIRECT)
    seen = []
    monkeypatch.setattr(door_view.qr, "svg", lambda text: seen.append(text) or "<svg></svg>")
    r, body = _api(stand, "code")
    assert r.code == 200 and r.headers["Cache-Control"] == "no-store"
    code = body["code"]
    ok = body["url"] == f"{DIRECT}/device" and seen == [f"{DIRECT}/device#{code}"] and body["svg"] == "<svg></svg>"
    assert ok and body["ttl"] == devdoor.CODE_TTL
    logged = code in _oplog()
    assert not logged
    assert stand.post("/device", {"code": code, "label": "새 폰"}).code == 303


def test_list_status_on_close_off(stand):
    cookie = stand.register("타워 Chrome")
    r, body = _api(stand, "status")
    assert r.code == 200 and body["on"] is False and body["devices"] == 1 and body["why"]
    r, body = _api(stand, "on")
    assert r.code == 409 and body["error"] and _setting() != "1"
    _page(stand, cookie)
    r, body = _api(stand, "on")
    assert r.code == 200 and body["on"] is True and _setting() == "1"
    r, body = _api(stand, "list", cookie=cookie)
    assert [d["label"] for d in body["devices"]] == ["타워 Chrome"]
    r, body = _api(stand, "off", {"id": "999"}, cookie=cookie)
    assert r.code == 404
    r, body = _api(stand, "close", cookie=cookie)
    assert r.code == 200 and body["on"] is False and _setting() == "0"
    r, body = _api(stand, "off", {"id": str(_devices()[0]["id"])})
    assert r.code == 200 and _devices() == []


def test_pass_takes_only_the_token_file_value(door):
    cookie = door.register("타워 Chrome")
    r, _body = _api(door, "pass", cookie=cookie)                        # 화면용 토큰은 등록한 기기에서도 안 된다
    assert r.code == 403 and "Set-Cookie" not in r.headers and "wds_" not in r.text
    r, body = _api(door, "pass", token=FILE_TOKEN)
    assert r.code == 200 and r.headers["Cache-Control"] == "no-store"
    ok = body["name"] == f"wd_dev_{config.CONSOLE_PORT}" and body["value"].startswith("wds_")
    assert ok and body["expires"] > datetime.datetime.now().timestamp() + devdoor.PASS_TTL - 60
    assert door.get("/issues", cookie=f"{body['name']}={body['value']}").code == 200
    logged = body["value"] in _oplog()
    assert not logged


def test_endpoints_need_a_token_and_the_door(door):
    cookie = door.register("타워 Chrome")
    assert _api(door, "close", token="nope", cookie=cookie)[0].code == 403
    assert _api(door, "close")[0].code == 401                            # 등록 안 한 브라우저는 화면용 토큰으로 못 지난다
    assert _setting() == "1"


# ── 설 수 없는 관제소 ──────────────────────────────────────────────────────────

def test_cannot_stand_means_no_card_and_no_routes(stand, monkeypatch):
    monkeypatch.delenv("WATCHDOG_DOOR")
    page = stand.get("/settings").text
    assert 'id="sec-door"' not in page and "data-door" not in page and ".door-" not in page
    for path in ("/settings/door/on", "/api/door/code"):
        got, unknown = (stand.post(p, {"token": stand.page_token}, {"X-Watchdog-Token": stand.page_token})
                        for p in (path, path.rsplit("/", 1)[0] + "/zzz"))
        assert got.code == unknown.code and got.code != 200 and _setting() != "1"


def test_search_lists_the_card_only_where_the_door_can_stand(stand, monkeypatch):
    with tracker.connect() as conn:
        assert "sec-door" in {e.at for e in findlist.SOURCES["settings"].items(conn)}
        monkeypatch.delenv("WATCHDOG_DOOR")
        assert "sec-door" not in {e.at for e in findlist.SOURCES["settings"].items(conn)}


def test_card_sits_after_the_phone_app_card(stand):
    page = stand.get("/settings").text
    assert page.index('id="sec-app"') < page.index('id="sec-door"') < page.index('id="sec-stage"')
    assert 'href="#sec-door"' in page
    title, lead = settings_page._CARD["sec-door"]
    assert title == "등록한 기기" and lead


# ── 도메인 길 ────────────────────────────────────────────────────────────────

@pytest.fixture
def relay_srv():
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield srv
    finally:
        srv.server_close()


def _relay(d, srv, method, path, fields=(), headers=None, guest=False):
    body = urllib.parse.urlencode(dict(fields)).encode()
    head = {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": CHROME,
            "X-Watchdog-Token": d.page_token, **({relayproto.H_GUEST: "1"} if guest else {}), **(headers or {})}
    return relay_request(srv, method, path, head, body)


def test_guest_reaches_none_of_it(stand, relay_srv):
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    for path in ("/settings/door/on", "/settings/door/off", "/settings/door/close"):
        assert _relay(stand, relay_srv, "POST", path, {"token": stand.page_token, "id": "1"}, guest=True)[0] == 404
    for action in ("code", "list", "status", "on", "close", "off", "pass"):
        assert _relay(stand, relay_srv, "POST", f"/api/door/{action}", {"id": "1"}, guest=True)[0] == 404
    assert _relay(stand, relay_srv, "GET", "/settings", guest=True)[0] == 404
    assert len(_devices()) == 1 and _setting() != "1"


@pytest.mark.parametrize("on", [False, True])
def test_owner_over_the_domain_links_to_the_direct_address(stand, relay_srv, monkeypatch, on):
    monkeypatch.setattr(config, "OPS_SVC_BASE", DIRECT)
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    if on:
        assert _form(stand, "/settings/door/on", cookie=cookie).code == 303
    status, _headers, body = _relay(stand, relay_srv, "GET", "/settings")
    assert status == 200
    card = _card(body.decode("utf-8"))
    links = [html.unescape(h) for h in re.findall(r'<a[^>]*href="([^"]*)"', card)]
    assert links == [f"{DIRECT}/device" if on else f"{DIRECT}{BACK}"]     # 도메인 주소로 바뀌지 않는다
    assert ("data-door-issue" in card) is on and "이 기기 등록" not in re.sub(r"<a[^>]*>.*?</a>", "", card)
    assert "아직 등록 전입니다" not in _visible(card)


def test_owner_over_the_domain_uses_the_card(stand, relay_srv, monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", DIRECT)
    cookie = stand.register("타워 Chrome")
    _page(stand, cookie)
    status, _h, body = _relay(stand, relay_srv, "POST", "/api/door/code")
    assert status == 200 and json.loads(body)["url"] == f"{DIRECT}/device"   # 주소 바꿔 쓰기에 안 걸린다
    for path, want in (("/settings/door/on", "1"), ("/settings/door/close", "0")):
        status, headers, _b = _relay(stand, relay_srv, "POST", path, {"token": stand.page_token})
        assert status == 303 and headers["location"].endswith(BACK) and _setting() == want
    status, _h, _b = _relay(stand, relay_srv, "POST", "/settings/door/off", {"token": stand.page_token, "id": str(_devices()[0]["id"])})
    assert status == 303 and _devices() == []
