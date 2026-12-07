"""웹 푸시 플러그인 — 팀 웹 푸시 서버 호출(`wpapi`)과 구독 라우트(`wppage`)를 가짜 서버에 대고 잰다(이슈 #2406 W2)."""
import json
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심(sitecfg)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # wpfake
import wpapi  # noqa: E402
import wpfake  # noqa: E402
import wppage  # noqa: E402

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "expirationTime": None,
       "keys": {"p256dh": "BPkey", "auth": "authkey"}}


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def test_conf_env_beats_site_and_prefix_default(monkeypatch):
    wpfake.no_env(monkeypatch)
    c = wpapi.conf()
    assert c.missing() == ["server", "edge_app_id", "web_app_id"]
    assert c.token_file.endswith(os.path.join(".watchdog", "webpush-token"))
    assert wpapi.DEVICE_KEY_RE.fullmatch(c.device_prefix + "-abcd1234") and c.device_prefix.startswith("wd-")
    monkeypatch.setenv("WATCHDOG_WEBPUSH_SERVER", "http://x/push/")
    assert wpapi.conf().server == "http://x/push"


def test_device_key_shape(monkeypatch, tmp_path):
    c = wpapi.Conf(device_prefix="wd-tower")
    assert wpapi.device_key(c, "abcd1234") == "wd-tower-abcd1234"
    for bad in ("", "ab", "abc$1234", "a" * 17, None, "../x"):
        assert wpapi.device_key(c, bad) is None
    assert wpapi.device_key(wpapi.Conf(device_prefix="p" * 45), "abcd1234") is None     # 50자 넘음


def test_no_config_or_token_does_not_call(monkeypatch, tmp_path):
    wpfake.no_env(monkeypatch)
    assert wpapi.vapid_key()["code"] == "NO_CONFIG"
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url, token="")
        r = wpapi.vapid_key()
        assert (r["status"], r["code"], f.seen) == (0, "NO_TOKEN", [])


def test_unreachable_is_status_zero(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        url = f.url
    wpfake.env(monkeypatch, tmp_path, url)       # 닫힌 포트
    r = wpapi.vapid_key()
    assert (r["status"], r["code"]) == (0, "UNREACHABLE")


def test_vapid_key_path_query_header(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("GET", "/vapid-key")] = (200, {"publicKey": "PUBKEY", "profileId": "p"})
        r = wpapi.vapid_key()
        code, body, ctype, headers = wppage.key("/webpush/key", {})
    assert r.ok and r["data"]["publicKey"] == "PUBKEY"
    s = f.seen[0]
    assert (s["method"], s["path"]) == ("GET", "/vapid-key")
    assert s["query"] == {"edgeAppId": "Edge.Test", "webAppId": "watchdog-web"}
    assert s["headers"]["x-esq-api-token"] == wpfake.FAKE_TOKEN
    assert (code, json.loads(body)) == (200, {"ok": True, "publicKey": "PUBKEY"})
    assert ("Cache-Control", "no-store") in headers and ctype.startswith("application/json")


def test_subscribe_route_puts_device_key_and_subscription(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("PUT", "/subscriptions")] = (200, {"deviceKey": "wd-test-abcd1234", "created": True})
        code, body, _ct = wppage.subscribe("/webpush/subscribe", _form(device="abcd1234", sub=json.dumps(SUB)))
    assert (code, json.loads(body)) == (200, {"ok": True, "code": "", "created": True})
    s = f.seen[0]
    assert (s["method"], s["path"]) == ("PUT", "/subscriptions")
    assert s["body"] == {"edgeAppId": "Edge.Test", "webAppId": "watchdog-web", "deviceKey": "wd-test-abcd1234",
                         "subscription": {"endpoint": SUB["endpoint"], "keys": SUB["keys"]}}
    assert s["headers"]["content-type"] == "application/json"
    # 응답에 끝점·구독 키·토큰이 없다
    for secret in (SUB["endpoint"], "BPkey", "authkey", wpfake.FAKE_TOKEN):
        assert secret not in body


def test_subscribe_rejects_bad_device_and_subscription(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        assert wppage.subscribe("", _form(device="a$", sub=json.dumps(SUB)))[0] == 400
        for bad in ("{", "[]", json.dumps({"endpoint": "x"}), json.dumps({"endpoint": "x", "keys": {"p256dh": "a"}})):
            code, body, _ = wppage.subscribe("", _form(device="abcd1234", sub=bad))
            assert (code, json.loads(body)["code"]) == (400, "BAD_SUBSCRIPTION")
        assert f.seen == []


def test_subscribe_passes_conflict_code(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("PUT", "/subscriptions")] = (409, {"code": "DEVICE_KEY_TAKEN"})
        code, body, _ = wppage.subscribe("", _form(device="abcd1234", sub=json.dumps(SUB)))
    assert code == 502 and json.loads(body) == {"ok": False, "status": 409, "code": "DEVICE_KEY_TAKEN"}


def test_unsubscribe_route_and_missing_is_ok(monkeypatch, tmp_path):
    with wpfake.Fake() as f:
        wpfake.env(monkeypatch, tmp_path, f.url)
        f.answers[("DELETE", "/subscriptions")] = (204, None)
        code, body, _ = wppage.unsubscribe("", _form(device="abcd1234"))
        assert (code, json.loads(body)["ok"]) == (200, True)
        assert f.seen[0]["query"] == {"edgeAppId": "Edge.Test", "webAppId": "watchdog-web", "deviceKey": "wd-test-abcd1234"}
        f.answers[("DELETE", "/subscriptions")] = (404, {"code": "SUBSCRIPTION_NOT_FOUND"})
        assert json.loads(wppage.unsubscribe("", _form(device="abcd1234"))[1])["ok"] is True
        f.answers[("DELETE", "/subscriptions")] = (503, {"code": "MESSAGING_STORE_UNAVAILABLE"})
        code, body, _ = wppage.unsubscribe("", _form(device="abcd1234"))
    assert code == 502 and json.loads(body)["code"] == "MESSAGING_STORE_UNAVAILABLE"


def test_token_never_in_stderr(monkeypatch, tmp_path, capsys):
    with wpfake.Fake() as f:
        url = f.url
    wpfake.env(monkeypatch, tmp_path, url)
    wpapi.vapid_key()
    wppage.subscribe("", _form(device="abcd1234", sub=json.dumps(SUB)))
    out = capsys.readouterr()
    assert wpfake.FAKE_TOKEN not in out.err + out.out
    assert "127.0.0.1" not in out.err          # 연결 실패 글에 주소를 싣지 않는다


def test_page_renders_card_without_token_or_server(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://192.0.2.9:1/push")
    code, html, ctype = wppage.page("/webpush", {})
    assert code == 200 and ctype is None
    assert 'id="webpush-card"' in html and "data-wp-act=\"sub\"" in html and "data-icon=" in html
    assert wpfake.FAKE_TOKEN not in html and "192.0.2.9" not in html
    wpfake.no_env(monkeypatch)
    assert "빠진 칸" in wppage.page("/webpush", {})[1]
