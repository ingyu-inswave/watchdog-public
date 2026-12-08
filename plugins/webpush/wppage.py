"""웹 푸시 화면과 라우트(이슈 #2406 W2) — 작은 화면 `/webpush`(「이 기기에 웹 푸시 받기」)와 브라우저가 부르는 길.

브라우저는 팀 웹 푸시 서버에 닿지 않는다. 공개키·구독·해지는 이 라우트가 토큰 머리를 붙여 대신 부르고(`wpapi`), 응답에는
`{ok, code, …}` 만 싣는다 — 끝점·구독 키·토큰은 응답·로그에 없다. 쓰기(POST)는 다른 플러그인 POST 와 같이 콘솔이 폼 칸
`token` 을 먼저 잰다. 공개키(`GET /webpush/key`)는 비밀이 아니라 GET 이다.

설정 화면에는 플러그인이 줄을 꽂는 자리가 없어 이 화면 하나와 드로어 바로가기(`reg.link`)로 둔다(화면 개편은 이번 판 밖).
"""
import json

import wpapi

PATH = "/webpush"
JSON = "application/json; charset=utf-8"
NO_STORE = (("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-store"))
MAX_POST = 16 * 1024


def _one(params, name):
    return (params.get(name) or [""])[0]


def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False), JSON


def page(path, params, token=""):
    """`GET /webpush` — 상태 줄과 단추 넷(구독·해지·시험 알림·아이콘 시험). 상태와 동작은 전 화면 스크립트(`web/webpush.js`)가 이 카드를 보고 채운다."""
    import ui     # 함수 안 — 콘솔 밖(발송처만 싣는 tick·배치)에서 화면 모듈을 끌지 않는다
    c = wpapi.conf()
    miss = c.missing()
    cfg = (f'<p class="meta">사이트 설정 <code>[plugins.webpush]</code> 에 빠진 칸: {ui.esc(", ".join(miss))} — '
           '채우기 전에는 구독·발송을 하지 않는다.</p>' if miss else "")
    body = (
        f'<div class="card" id="webpush-card" data-icon="{ui.esc(ui.addr(ui.icons()[1]))}">'
        '<div class="card-head"><span class="card-title">이 기기에 웹 푸시 받기</span></div>'
        '<p class="meta" data-wp-state aria-live="polite">상태를 읽는 중</p>'
        + cfg +
        '<div class="btns">'
        '<button type="button" class="btn sm" data-wp-act="sub">구독</button>'
        '<button type="button" class="btn sm ghost" data-wp-act="unsub">해지</button>'
        '<button type="button" class="btn sm ghost" data-wp-act="test">시험 알림</button>'
        '<button type="button" class="btn sm ghost" data-wp-act="icons">아이콘 시험</button>'
        '</div>'
        '<p class="meta" data-wp-msg aria-live="polite"></p>'
        '</div>'
        '<div class="card"><div class="card-head"><span class="card-title">알아 둘 것</span></div>'
        '<p class="meta">기기마다 따로 구독한다. 알림은 관제소 알림과 같은 것이 이 기기에도 온다. '
        '알림 권한을 거절했으면 브라우저 사이트 설정에서 다시 허용해야 한다.</p>'
        '<p class="meta">평소 여는 바로가기로 들어와서 구독한다. 사내 주소와 사외 주소는 브라우저에 서로 다른 앱이라, 한쪽에서 구독하면 '
        '다른 쪽을 열 때는 끝난 일의 알림이 바로 닫히지 않고 다음 알림이 올 때 닫힌다.</p></div>')
    return 200, ui.page("웹 푸시", body, active="/settings"), None


def key(path, params, token=""):
    """`GET /webpush/key` — `{ok, publicKey}` 또는 `{ok: false, code}`."""
    r = wpapi.vapid_key()
    if r.ok and isinstance(r["data"].get("publicKey"), str) and r["data"]["publicKey"]:
        return 200, json.dumps({"ok": True, "publicKey": r["data"]["publicKey"]}), JSON, NO_STORE
    return 502, json.dumps({"ok": False, "status": r["status"], "code": r["code"] or "NO_KEY"}), JSON, NO_STORE


def _subscription(raw):
    """브라우저 `PushSubscription.toJSON()` 글 → 서버에 넘길 꼴(끝점·키 둘만) 또는 None."""
    try:
        obj = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("endpoint"), str):
        return None
    keys = obj.get("keys")
    if not isinstance(keys, dict) or not all(isinstance(keys.get(k), str) and keys[k] for k in ("p256dh", "auth")):
        return None
    return {"endpoint": obj["endpoint"], "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]}}


def subscribe(path, form, token=""):
    """`POST /webpush/subscribe` — 칸 `device`(브라우저 난수)·`sub`(구독 JSON). 같은 기기 키는 갈아 끼운다."""
    c = wpapi.conf()
    k = wpapi.device_key(c, _one(form, "device"))
    if k is None:
        return _json(400, {"ok": False, "code": "BAD_DEVICE"})
    sub = _subscription(_one(form, "sub"))
    if sub is None:
        return _json(400, {"ok": False, "code": "BAD_SUBSCRIPTION"})
    r = wpapi.put_subscription(c, k, sub)
    if r.ok:
        return _json(200, {"ok": True, "code": "", "created": bool(r["data"].get("created"))})
    return _json(502, {"ok": False, "status": r["status"], "code": r["code"] or "FAILED"})


def test(path, form, token=""):
    """`POST /webpush/test` — 발송처로 시험 알림 한 건(주소는 관제소 첫 화면 절대 주소). `{ok, code, eventId, candidateCount}`."""
    import config
    import wpsend
    r = wpsend.send({"title": "관제소 시험 알림", "body": "웹 푸시가 이 기기에 닿았다 — 누르면 관제소 첫 화면이 열린다.",
                     "url": config.OPS_SVC_BASE.rstrip("/") + "/", "prio": 3, "tags": []})
    out = {"ok": r["ok"], "code": r["code"], "eventId": r["eventId"], "candidateCount": r["candidateCount"]}
    if not r["ok"]:
        out["status"] = r["status"]
    return _json(200 if r["ok"] else 502, out)


def resolved(path, form, token=""):
    """`POST /webpush/resolved` — 칸 `tags`(쉼표 목록, 기기에 떠 있는 알림 표지). 원장에서 이미 거둔 것만 `{ok, tags}` 로 돌려준다
    — 앱을 열 때 화면 스크립트가 그 알림을 닫는다(W4)."""
    import wpsend
    tags = [t.strip() for t in _one(form, "tags").split(",") if t.strip()]
    return _json(200, {"ok": True, "tags": wpsend.resolved_tags(tags)})


def seen(path, form, token=""):
    """`POST /webpush/seen` — 관제소 화면이 앞에 올 때 화면 스크립트가 보낸다(이슈 #20072 판단 9). 본 때를 적고, 안 본 할 일이
    있던 맨 위 카드는 바로 회색으로 바꿔 쓴다. 칸 `talk`(이슈 번호)는 그 이슈 대화 화면에서 — 그 답 카드를 닫는다(판단 22)."""
    import wpsend
    wpsend.mark_seen(talk=_one(form, "talk").strip())
    return _json(200, {"ok": True})


def event(path, params, token=""):
    """`GET /webpush/event?type=…` — 서비스 워커 관측 한 줄(W1). 서비스 워커에는 콘솔 토큰이 없어 토큰 검사 POST 를 못 쓴다 —
    그래서 칸을 고정하고(`wpsend.EVENT_FIELDS`) 길이를 자르고, 긴 질의는 거절한다."""
    import wpsend
    if sum(len(k) + sum(len(v) for v in vs) for k, vs in params.items()) > wpsend.EVENT_QUERY_MAX:
        return 413, json.dumps({"ok": False, "code": "TOO_LARGE"}), JSON, NO_STORE
    ok = wpsend.record_event(params)
    return (200 if ok else 400), json.dumps({"ok": ok}), JSON, NO_STORE


def unsubscribe(path, form, token=""):
    """`POST /webpush/unsubscribe` — 칸 `device`. 서버에 그 구독이 없으면(404 `SUBSCRIPTION_NOT_FOUND`) 이미 해지된 것으로 친다."""
    c = wpapi.conf()
    k = wpapi.device_key(c, _one(form, "device"))
    if k is None:
        return _json(400, {"ok": False, "code": "BAD_DEVICE"})
    r = wpapi.delete_subscription(c, k)
    if r.ok or r["code"] == "SUBSCRIPTION_NOT_FOUND":
        return _json(200, {"ok": True, "code": r["code"]})
    return _json(502, {"ok": False, "status": r["status"], "code": r["code"] or "FAILED"})
