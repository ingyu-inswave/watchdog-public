"""통화 주소의 몸통(이슈 #20871) — 화면과 `call` 제공자(plugins/call) 사이의 문. 토큰을 재고 응답을 쓰는 것은 `console.Handler` 다.

`POST /call/start`(json) · `POST /call/up/<cid>/<seq>`(raw, 조각) · `GET /call/down/<cid>?after=<n>`(NDJSON 긴 응답) ·
`POST /call/act/<cid>`(json) · `GET /call/now` · `GET /call/words`. 제공자가 없으면 404, 모르는 통화는 410 이다. 조각은 초에 다섯 번 오므로 요청 기록에
남기지 않고, 소리와 오간 말은 로그에도 예외 글에도 싣지 않는다."""
import contextlib
import json
import re

import plugin_registry

PART_MAX = 64 * 1024                       # 조각 하나(0.2초)의 상한
DEVICE_MAX = 40
SEED_RE = re.compile(r"[A-Za-z0-9-]{1,100}")      # 이어 갈 것의 이름 — 길이와 글자만 잰다. 무엇의 이름인지는 제공자가 푼다
ACTS = ("mute", "unmute", "stop", "heard", "drop", "give", "edit", "shut", "write", "send", "end",
        "ask", "back", "leaving")          # 마지막 줄은 아이디어 통화의 것이다(이슈 #20896). 이슈 통화는 제공자가 거절한다
CTYPE = "application/x-ndjson; charset=utf-8"
# 마디의 꼴은 여기서 재지 않는다 — 모르는 `cid` 는 제공자가 410 으로, 숫자가 아닌 `seq` 는 400 으로 답한다
UP_RE = re.compile(r"/call/up/([^/]+)/([^/]+)")
DOWN_RE = re.compile(r"/call/down/([^/]+)")
ACT_RE = re.compile(r"/call/act/([^/]+)")

OFF = (404, {"error": "통화 플러그인이 꺼져 있다"})
GONE = (410, {"error": "gone"})


def _provider():
    return plugin_registry.PROVIDERS.get("call")


def _body(data):
    """JSON 객체 본문, 아니면 None."""
    try:
        got = json.loads(data or b"")
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def start(data, who):
    """`POST /call/start {iid, device, take, mic}` → (코드, 응답). 못 걸면 409 에 제공자의 `error`·`why`·`other` 그대로다.
    `{idea: true}` 면 이슈 없이 거는 아이디어 통화다(이슈 #20896). 그때 `iid` 는 안 보고, `from` 이
    있으면 그 글에 이어 말하는 통화다 — 못 이으면 `error` 가 `seed` 다.
    `{app: true}` 면 폰 앱이 쥐는 통화다(망을 더 기다리고, 멎은 동안은 말 없는 시간을 안 센다)."""
    p = _provider()
    if p is None:
        return OFF
    body = _body(data) or {}
    idea = body.get("idea") is True
    iid = "0" if idea else str(body.get("iid", ""))
    if not idea and not (iid.isascii() and iid.isdigit() and int(iid) > 0):
        return 400, {"error": "이슈 번호가 없다"}
    seed = body.get("from") or "" if idea else ""
    if seed and not (isinstance(seed, str) and SEED_RE.fullmatch(seed)):
        return 400, {"error": "이어 갈 글의 이름이 틀렸다"}
    device = " ".join(str(body.get("device") or "").split())[:DEVICE_MAX]
    got = p.start(int(iid), who, device, take=body.get("take") is True, mic=body.get("mic"), **({"idea": True} if idea else {}), **({"seed": seed} if seed else {}),
                  **({"app": True} if body.get("app") is True else {}))
    return (200 if got.get("call") else 409), got


def up(path, data):
    """`POST /call/up/<cid>/<seq>` → (코드, 응답). 본문 바이트는 손대지 않고 넘긴다."""
    p = _provider()
    if p is None:
        return OFF
    cid, seq = UP_RE.fullmatch(path).groups()
    if not (seq.isascii() and seq.isdigit()):
        return 400, {"error": "차례 번호가 숫자가 아니다"}
    return GONE if p.up(cid, int(seq), data) == "gone" else (200, {"ok": True})


def down(path, after):
    """`GET /call/down/<cid>?after=<n>` → (200, 줄 이터레이터) 또는 (코드, 오류 객체)."""
    p = _provider()
    if p is None:
        return OFF
    after = after if after.isascii() and after.isdigit() else "0"
    lines = p.down(DOWN_RE.fullmatch(path)[1], int(after))
    return GONE if lines is None else (200, lines)


def act(path, data):
    """`POST /call/act/<cid> {name, …}` → (코드, `{"ok","why"}`). 제공자가 `why="gone"` 으로 거절하면 410 이다."""
    p = _provider()
    if p is None:
        return OFF
    body = _body(data) or {}
    name = body.pop("name", None)
    if name not in ACTS:
        return 400, {"error": "모르는 동작이다"}
    got = p.act(ACT_RE.fullmatch(path)[1], name, body)
    return GONE if not got.get("ok") and got.get("why") == "gone" else (200, got)


def words(who):
    """`GET /call/words` → (200, 앱이 미리 받는 마디 `{"mute","unmute","cut","back","card"}` — base64 Ogg Opus). 엔진이 없으면 404, 못 만들었으면 503."""
    p = _provider()
    if p is None:
        return OFF
    got = p.words(who)
    if "error" in got:
        return (404 if got["error"] == "off" else 503), got
    return 200, got


def _secretary(iid):
    """그 이슈가 조수(임시 조수 포함)인가. 못 읽으면 거짓 — 띠가 번호로 적는다."""
    import secretary_ledger             # 늦게 — 통화가 없는 콘솔이 DB 모듈을 더 안 싣는다
    import tracker
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return secretary_ledger.is_any(tracker.get(conn, iid))
    except Exception:  # noqa: BLE001
        return False


def now():
    """`GET /call/now` → (200, 지금 통화 또는 `{}`). 조수의 통화에는 `sec` 를 붙인다(띠와 상태 칸이 「조수와 통화 중」이라 적는다)."""
    p = _provider()
    if p is None:
        return OFF
    got = p.now() or {}
    if got.get("iid") and _secretary(got["iid"]):
        got = {**got, "sec": True}
    return 200, got
