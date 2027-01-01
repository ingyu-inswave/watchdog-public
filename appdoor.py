"""앱 문 `/api/app/`(이슈 #20594 판 1) — 모바일 앱이 관제소에 폰을 잇고 푸시 길·치운 알림을 알리는 끝점 다섯과 알림에서 답하는 끝점 둘.

끝은 `link`(코드로 잇기)·`push`·`seen`·`marks`·`unlink`(앱 토큰) 다섯이다. 코드를 받는 `/api/app/code`·QR 을 받는 `/api/app/qr` 는 화면 토큰 머리로 재는
다른 라우트다(console.py, 답은 `applink.qr_answer`).
입구는 `handle` 하나이고 답은 늘 `(HTTP 코드, JSON 객체)` — 오류는 `{"error": <낱말>, "message": <한 줄>}`. 차례는 ① 경로(모르는 끝은 404 `path`)
② `link` 면 코드 ③ 나머지는 `X-WD-App-Token`(없거나 끊긴 토큰은 401 `token`) ④ 본문 JSON(400 `input`) ⑤ 끝점이다.

녹음 끝 다섯(`rec/new`·`rec/part`·`rec/state`·`rec/kind`·`rec/drop`, 판 3)은 앱 토큰을 잰 뒤 제공자 자리 `app_rec` 에 넘긴다
(`part` 의 본문은 바이트 그대로, 나머지는 JSON). 제공자가 없으면 409 `off`, 제공자가 낸 예외는 500 `fail` 이고 예외 글은 답에도 로그에도
싣지 않는다. 디스크가 다 차 못 쓴 것(ENOSPC·EDQUOT, DB 의 「disk is full」)은 507 `disk` 다.

사진 끝 넷(`photo/new`·`photo/part`·`photo/state`·`photo/drop`, 이슈 #20792)은 녹음 끝과 같은 꼴로 제공자 자리 `app_photo` 에 넘긴다.

알림에서 바로 답하기 끝 둘(`answer`·`answer/undo`, 이슈 #20790)은 `phoneanswer` 의 `hold`·`undo` 를 부른다. 꼴이 틀리면 400 `input`, 거절은
409 `answered`(`said` 에 무엇으로 답했나)·`changed`·`late` 다. 예외 글에 결정 글이 비칠 수 있어 500 은 녹음 끝처럼 종류와 자리만 남긴다.

지켜보기 끝 하나(`watch`, 이슈 #20791)는 `livewatch.phone_act` 를 부른다. 꼴이 틀리면 400 `input`, 이어 볼 것이 없으면 409 `gone` 이다. 보내기는
지켜보기 스레드가 하고 답은 기다리지 않는다. 옛 앱이 그 알림을 밀어 치운 것은 `seen` 으로 와 그만두기가 된다(`livewatch.swiped`).

폰 파일 끝 셋(`files/beat`·`files/list`·`files/done`, 이슈 #20704 판 1)은 `phonefiles` 를 부른다. 꼴이 틀리면 400 `input`, 지난 목록 조각이면
409 `stale` 이다. 파일 이름은 사람의 것이라 팀 서버 중계에 실을 수 없어, 사외 길로 온 셋은 토큰 꼴보다도 먼저 403 `relay` 로 갈라 본문을
읽지 않는다. 파일·폴더 이름은 로그와 예외 글에도 싣지 않는다(500 은 녹음 끝처럼 예외 종류와 자리만).

바깥 도구 문(`tooldoor`)과 달리 `files/` 셋을 뺀 끝은 사외 길(중계)로 와도 받는다 — 폰은 집 밖에서 팀 서버 중계를 거쳐 오고, 중계는
`Cookie`·`Authorization` 머리를 떼지만 `X-WD-App-Token` 은 남긴다. 그래서 `Authorization` 이 아니라 이 머리에 토큰을 싣는다. 틀린 코드·지난 코드·쓴 코드의 답은 글자까지 같다."""
import errno
import json
import re
import sys
import traceback
import urllib.parse

import applink
import config
import defaults
import phonefiles
import plugin_registry
import sitecfg
import teamapi
import tracker

PREFIX = "/api/app/"
MAX_BODY = 16 * 1024
SEEN_MAX = 100
MARKS_MAX = 20
SERVER_MAX = 300
PERMIT_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}\Z")
ADDR_RE = re.compile(r"^[A-Za-z0-9:_-]{1,512}\Z")
PART_MAX = 4 * 1024 * 1024      # 녹음 조각 하나(`rec/part` 의 413 문턱)
FILES_MAX_BODY = 256 * 1024     # `files/list`(500행)·`files/done` 의 413 문턱
FILES_BEAT_MAX_BODY = 64 * 1024  # `files/beat` — 폴더 10개의 1000자 한글 경로가 `\u` 꼴(글자당 6바이트)로 와도 든다
_REC = "rec/"
_PHOTO = "photo/"
_FILES = "files/"
_ENDS = ("link", "push", "seen", "marks", "unlink", "rec/new", "rec/part", "rec/state", "rec/kind", "rec/drop",
         "photo/new", "photo/part", "photo/state", "photo/drop", "files/beat", "files/list", "files/done", "answer", "answer/undo", "watch", "glance")
_MSG = {"code": "코드가 맞지 않거나 지났다", "token": "앱 토큰이 없거나 끊겼다", "path": "모르는 주소다",
        "input": "요청 본문이 맞지 않는다", "server": "서버 주소가 맞지 않는다", "disk": "관제소의 남은 자리가 모자랍니다",
        "off": "회의록 기능이 꺼져 있다 — 관제소 PC 의 site.toml [plugins] enabled 에 meetings 를 넣고 콘솔을 다시 띄우면 켜진다",
        "relay": "파일 목록은 관제소에 직접 닿을 때만 받는다", "stale": "목록이 그새 바뀌었다",
        "answered": "이미 답한 결정이다", "changed": "여기서는 답할 수 없는 결정이다", "late": "이미 세션이 받았다",
        "gone": "이제 지켜보지 않는 일이다"}


class _Bad(Exception):
    """꼴이 틀린 입력 — 400. `args[0]` 은 오류 낱말(기본 `input`), `args[1]` 은 한 줄(없으면 낱말의 기본 글)."""


def _err(code, word, msg=None):
    return code, {"error": word, "message": msg or _MSG[word]}


def _header(headers, name):
    """머리 하나 — `http.client.HTTPMessage`(대소문자 무관 `get`)나 dict 둘 다 받는다."""
    if headers is None:
        return ""
    if isinstance(headers, dict):
        for k, v in headers.items():
            if k.lower() == name.lower():
                return v or ""
        return ""
    return headers.get(name) or ""


def _json_body(body):
    try:
        data = json.loads((body or b"").decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):      # 깊이 겹친 본문은 3.11 에서 RecursionError
        raise _Bad("input", "요청 본문이 JSON 이 아니다") from None
    if not isinstance(data, dict):
        raise _Bad("input", "요청 본문은 JSON 객체여야 한다")
    return data


def _origin(url):
    """`scheme://host[:port][/경로]` 꼴 주소를 (scheme, host, port, 경로) 로 — 사용자 정보·질의·조각이 있거나 꼴이 틀리면 None."""
    if not isinstance(url, str) or len(url) > SERVER_MAX or not url.isascii() or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        p = urllib.parse.urlsplit(url)
        host, port = p.hostname, p.port
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not host or "@" in p.netloc or p.query or p.fragment or "?" in url or "#" in url:
        return None
    return p.scheme, host.lower(), port, p.path.rstrip("/")


def server_ok(url):
    """폰이 알려 준 팀 서버 주소를 받아도 되나 — `https://` 면 되고, `http://` 는 루프백이거나 이 관제소의 팀 서버(`teamapi.url()`)와 같을 때만.
    사용자 정보·질의·조각이 든 주소는 안 된다. 돌려주는 값은 끝 `/` 를 뗀 주소, 안 되면 None."""
    o = _origin(url)
    if o is None:
        return None
    scheme, host, port, path = o
    if scheme == "http" and not sitecfg.is_loopback(host):
        team = _origin(teamapi.url())
        if team is None or (scheme, host, port, path) != team:
            return None
    return url.rstrip("/")


def _link(conn, data):
    code, label = data.get("code"), data.get("label", "")
    if not isinstance(code, str) or not isinstance(label, str):
        raise _Bad("input")
    pub = _vapid(conn)                            # 잇기 전에 — 이은 뒤에는 질 것이 없어야 토큰을 못 받은 폰이 안 남는다
    out = applink.link(conn, code, label)
    return _err(403, "code") if out is None else (201, {**out, "own": applink.own_push(), **pub})


def _vapid(conn):
    """답에 더할 공개 키 칸 — 바로 보내기(이슈 #20775)를 안 켰으면 칸 자체가 없고, 켰는데 키를 못 읽으면 빈 글이다. 앱은 칸이 없을 때만 받은
    주소를 버린다 — 키를 잠깐 못 읽은 것으로 버리면 키가 돌아와도 알림이 안 간다."""
    return {"vapid": applink.vapid(conn)} if applink.direct_on(conn) else {}


def _push(conn, phone, data):
    """폰의 푸시 길 전부 — 본문이 길을 통째로 바꾼다(빠진 길은 지운다, `{}` 는 모두 지우기). 팀 서버 길은 `server`·`permit` 짝이라 하나만 있으면
    400 `input`. `null` 은 빠진 것과 같다. 답은 이 관제소가 직접 보낼 키를 가졌나(`own`)와,
    바로 보내기를 켰으면 앱이 웹 푸시 주소를 받을 공개 키(`vapid`), 열린 결정의 수(`dec`·`dec_at`, 못 세면 둘 다 없다)다. 옮긴 폰(`wp:` 주소를 한 번 알린 폰)은 빠진 길을 지우지 않는다(`applink.set_push`).
    `photo` 는 이 관제소가 지금 사진을 받나다(앱이 적어 두고 카메라의 단추를 고른다).
    `renew: true` 는 「새 폰 주소를 받을 줄 안다」는 앱의 말이다 — 그 앱이 죽었다고 들은 주소를 다시 알리면 답에 `gone: true` 를 더한다. 옮긴 폰이 `wp:`
    없이 알려 아무것도 안 바뀌었으면 `moved: true` 다 — 새 `wp:` 주소를 알릴 때까지 알림이 안 온다. `vapid` 는 폰이 그 `wp:` 주소를 받을 때 쓴 공개 키다."""
    server, permit, addr = (data.get(k) for k in ("server", "permit", "addr"))
    if (server is None) != (permit is None):
        raise _Bad("input")
    if server is not None:
        if not isinstance(server, str) or not isinstance(permit, str) or not PERMIT_RE.match(permit):
            raise _Bad("input")
        server = server_ok(server)
        if server is None:
            raise _Bad("server")
    if addr is not None and (not isinstance(addr, str) or not ADDR_RE.match(addr)):
        raise _Bad("input")
    key = data.get("vapid")
    if key is not None and (not isinstance(key, str) or not ADDR_RE.match(key)):
        raise _Bad("input")
    renew = data.get("renew", False)
    if not isinstance(renew, bool):
        raise _Bad("input")
    gone = applink.set_push(conn, phone["id"], server or "", permit or "", addr or "", renew, key or "")
    pub = _vapid(conn)
    kept = applink.stayed(conn, phone["id"], addr or "")
    if kept or pub.get("vapid") == "":                      # 죽은 것은 이 폰이 알린 주소가 아니거나, 새 주소를 받을 키가 없다
        gone = False
    import apppush                                          # 늦게 싣는다 — 알림 발송 쪽 모듈은 이 끝만 쓴다
    return 200, {"own": applink.own_push(), "photo": _photo_ok(), **pub, **({"gone": True} if gone else {}), **({"moved": True} if kept else {}), **apppush.dec_count(conn)}


def _seen(conn, phone, data):
    items = data.get("items")
    if not isinstance(items, list) or len(items) > SEEN_MAX:
        raise _Bad("input")
    applink.seen(conn, items)
    import livewatch                                        # 늦게 싣는다 — 이 문의 다른 끝은 안 쓴다
    livewatch.swiped(conn, phone["id"], items)
    return 200, {}


def _watch(conn, phone, data):
    import livewatch
    code, obj = livewatch.phone_act(conn, phone["id"], data)
    return _err(code, obj["error"]) if "error" in obj else (code, obj)


def _glance(conn, phone, data):
    import glance                                           # 늦게 싣는다 — 상태 표시줄의 모듈은 이 끝만 쓴다
    code, obj = glance.phone_act(conn, phone["id"], data)
    return _err(code, obj["error"]) if "error" in obj else (code, obj)


def _marks(conn, phone, data):
    items = data.get("items")
    if not isinstance(items, list) or len(items) > MARKS_MAX:
        raise _Bad("input")
    applink.marks(conn, phone["id"], items)
    return 200, {}


def _unlink(conn, phone, data):
    applink.off(conn, phone["id"])
    return 200, {}


def _failed(exc, end):
    """녹음·사진·파일·답 끝이 낸 예외 → `(코드, 객체)`. 500 은 종류와 자리만 stderr 에 남긴다 — 예외 글에 녹음·파일·폴더 이름이나 결정 글이 비칠 수
    있어 콘솔의 자취로 넘기지 않는다."""
    code, obj = error_for(exc)
    if code == 500:
        print(f"[appdoor] 500 {end} {type(exc).__name__}", file=sys.stderr)
        traceback.print_tb(exc.__traceback__, file=sys.stderr)
    return code, obj


def _rec(end, query, phone, body):
    """녹음 끝 하나를 제공자에게 넘긴다."""
    door = plugin_registry.PROVIDERS.get("app_rec")
    if door is None:
        return _err(409, "off")
    data = body if end == "part" else _json_body(body)
    try:
        return door.call(end, data, dict(urllib.parse.parse_qsl(query, keep_blank_values=True)), phone["id"])
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e, _REC + end)


def _photo(end, query, phone, body):
    """사진 끝 하나를 제공자에게 넘긴다."""
    door = plugin_registry.PROVIDERS.get("app_photo")
    if door is None:
        return _err(409, "off")
    data = body if end == "part" else _json_body(body)
    try:
        return door.call(end, data, dict(urllib.parse.parse_qsl(query, keep_blank_values=True)), phone["id"])
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e, _PHOTO + end)


def _photo_ok():
    """이 관제소가 지금 사진을 받나 — 제공자가 없거나, 못 받는다고 하거나, 묻다가 지면 False."""
    if plugin_registry.PROVIDERS.get("app_photo") is None:
        return False
    can = plugin_registry.provider_method("app_photo", "can")
    try:
        return can is None or bool(can())
    except Exception as e:  # noqa: BLE001 — 상태 보고는 그대로 간다
        print(f"[appdoor] app_photo.can {type(e).__name__}", file=sys.stderr)
        return False


def _files(conn, end, phone, body):
    """폰 파일 끝 하나."""
    data = _json_body(body)
    try:
        if end == "done":
            return 200, {"got": phonefiles.done(conn, phone["id"], data)}
        only_test = defaults.get(conn, "app.files_scope") == "test"
        if end == "beat":
            return 200, phonefiles.beat(conn, phone["id"], data, only_test=only_test)
        phonefiles.put_part(conn, phone["id"], data, only_test=only_test)
        return 200, {}
    except phonefiles.Bad as e:         # 글은 칸 이름만 말한다
        return _err(400, "input", str(e))
    except phonefiles.Stale:
        return _err(409, "stale")
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e, _FILES + end)


def _answer(conn, end, phone, body):
    """알림에서 답하기 끝 하나 — 판정은 `phoneanswer` 가 하고 여기서는 거절에 한 줄 글을 붙인다."""
    data = _json_body(body)
    try:
        import phoneanswer                                  # 늦게 싣는다 — 결정 모듈은 이 끝만 쓴다
        door = phoneanswer.hold if end == "answer" else phoneanswer.undo
        code, obj = door(conn, phone["id"], data)
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e, end)
    return code, {**obj, "message": _MSG[obj["error"]]} if "error" in obj else obj


def precheck(path, headers):
    """DB 를 열기 전에 가를 수 있는 것 — 모르는 끝(404 `path`), 사외 길로 온 `files/`(403 `relay`)와 토큰 머리가 없거나 `wdp_` 꼴이 아닌 것(401 `token`).
    걸리면 `(코드, 객체)`, 아니면 None. 콘솔 입구가 DB 를 열기 전에 부른다(`tooldoor.handle` 이 토큰 앞에서 DB 를 안 여는 것과 같다)."""
    end = (path or "").partition("?")[0]
    end = end[len(PREFIX):] if end.startswith(PREFIX) else None
    if end not in _ENDS:
        return _err(404, "path")
    if end.startswith(_FILES) and config.request_is_relay():
        return _err(403, "relay")
    if end != "link":
        raw = _header(headers, applink.TOKEN_HEADER)
        if not isinstance(raw, str) or not raw.startswith(applink.PREFIX) or not raw.isascii():
            return _err(401, "token")
    return None


def refusal(path, headers, connect):
    """본문을 읽기 **전에** 거절할 답 `(코드, 객체)`, 받아도 되면 None — 토큰이 틀린 요청의 4MB 를 읽지 않는다. `connect` 는 DB 를 여는 함수이고
    모르는 끝·토큰 꼴이 틀린 것·`link` 는 열지 않는다."""
    bad = precheck(path, headers)
    if bad is not None or path.partition("?")[0] == PREFIX + "link":
        return bad
    conn = None
    try:
        conn = connect()
        return None if applink.who(conn, _header(headers, applink.TOKEN_HEADER)) else _err(401, "token")
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        code, obj = error_for(e)
        if code == 500:
            traceback.print_exc(file=sys.stderr)
        return code, obj
    finally:
        if conn is not None:
            conn.close()


def error_for(exc):
    """문을 부르다 난 예외 → `(코드, 객체)`. 잠긴 DB 는 503 `busy`(다시 해 볼 일), 다 찬 디스크는 507 `disk`(자리가 나면 이어 보낼 일),
    그 밖은 500 `fail`. 503·507 은 여기서 stderr 에 예외 종류만 한 줄 남긴다(예외 글은 싣지 않는다) — 500 의 자취는 부르는 쪽(`console._app_door_post`)이 남긴다."""
    if isinstance(exc, tracker.sqlite3.OperationalError) and ("locked" in str(exc) or "busy" in str(exc)):
        print(f"[appdoor] 503 {type(exc).__name__}", file=sys.stderr)
        return 503, {"error": "busy", "message": "관제소 DB 가 바쁘다 — 잠시 뒤 다시"}
    if (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)
            or isinstance(exc, tracker.sqlite3.OperationalError) and "disk is full" in str(exc)):
        print(f"[appdoor] 507 {type(exc).__name__}", file=sys.stderr)
        return _err(507, "disk")
    return 500, {"error": "fail", "message": "관제소가 요청을 처리하지 못했다"}


def handle(conn, path, headers, body, query=""):
    """문 한 건 → `(HTTP 코드, JSON 객체)`. 모르는 끝이면 DB 를 만지기 전에 404, 토큰 머리가 없거나 꼴이 틀리면 DB 를 만지기 전에 401,
    토큰이 틀리면 끝점을 부르기 전에 401."""
    bad = precheck(path, headers)
    if bad is not None:
        return bad
    end = (path or "").partition("?")[0][len(PREFIX):]
    try:
        if end == "link":
            return _link(conn, _json_body(body))
        phone = applink.who(conn, _header(headers, applink.TOKEN_HEADER))
        if phone is None:
            return _err(401, "token")
        if end.startswith(_REC):
            return _rec(end[len(_REC):], query, phone, body)
        if end.startswith(_PHOTO):
            return _photo(end[len(_PHOTO):], query, phone, body)
        if end.startswith(_FILES):
            return _files(conn, end[len(_FILES):], phone, body)
        if end in ("answer", "answer/undo"):
            return _answer(conn, end, phone, body)
        data = {} if end == "unlink" else _json_body(body)
        return {"push": _push, "seen": _seen, "marks": _marks, "unlink": _unlink, "watch": _watch, "glance": _glance}[end](conn, phone, data)
    except _Bad as e:
        word = e.args[0] if e.args else "input"
        return _err(400, word, e.args[1] if len(e.args) > 1 else None)
    except tracker.sqlite3.OperationalError as e:
        code, obj = error_for(e)
        if code != 500:
            return code, obj
        raise
