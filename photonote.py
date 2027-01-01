"""사진을 올리는 브라우저의 길(이슈 #20792) — 「어디에 넣을까」와 회의록 화면이 쓰는 주소의 몸통. 토큰을 재고 응답을 쓰는 것은
`console.Handler` 다.

`POST /app/share/photo/<묶음>/<n>?at=`(날 바이트) · `POST /app/share/photo/<묶음>`(`{"to","src"}`) · `GET /app/share/meets?at=`(「회의」
묶음 조각). 뒤는 제공자 `photo_note` 다 — `rows(at)`·`find(q)` 는 `{"to","ic","t","sub","tm"}` 줄, `put(pid, n, data, at)`,
`commit(pid, to, src) -> {"ok","go","line"}`. 거절은 `code`·`word`·`message`(·`extra`)를 가진 예외로 올린다(여기서는 그 플러그인을
못 가리켜 칸으로 알아본다). 제공자가 없으면 올리기는 409 `off` 이고 조각은 빈 글이다. 사진의 글과 파일 이름, 회의 제목은 로그에 싣지 않는다."""
import json
import re
import sys
import traceback

import appdoor
import plugin_registry
import share_page

SHOT_RE = re.compile(share_page.PATH + r"/photo/([0-9a-f]{32})/([0-9]{1,4})")
COMMIT_RE = re.compile(share_page.PATH + r"/photo/([0-9a-f]{32})")
MEETS_PATH = share_page.PATH + "/meets"
SHOT_MAX = 20 * 1024 * 1024         # 한 장(HEIC 원본)의 413 문턱
COMMIT_MAX = 1024

OFF = (409, {"error": "off", "message": "회의록 기능이 꺼져 있다"})


def _provider():
    return plugin_registry.PROVIDERS.get("photo_note")


def _trace(e):
    """예외 글에 파일 이름이나 회의 제목이 비칠 수 있어 종류와 자리만 남긴다."""
    print(f"[photonote] {type(e).__name__}", file=sys.stderr, flush=True)
    traceback.print_tb(e.__traceback__, file=sys.stderr)


def _failed(e):
    """제공자가 낸 예외 → `(코드, 객체)`. 거절은 그 칸대로, 그 밖은 앱 문과 같은 갈래다(디스크 507, 바쁜 DB 503, 나머지 500)."""
    code, word, message = (getattr(e, k, None) for k in ("code", "word", "message"))
    if isinstance(code, int) and isinstance(word, str) and isinstance(message, str):
        return code, {"error": word, "message": message, **getattr(e, "extra", {})}
    code, obj = appdoor.error_for(e)
    if code == 500:
        _trace(e)
    return code, obj


def on():
    """사진을 받는 제공자가 있나 — 없으면 「어디에 넣을까」는 회의도 「새 메모」도 모른다."""
    return _provider() is not None


def shot(path, at, data):
    """사진 한 장 → `(코드, 객체)`. `path` 는 `SHOT_RE` 에 맞은 것이다."""
    p = _provider()
    if p is None:
        return OFF
    pid, n = SHOT_RE.fullmatch(path).groups()
    try:
        p.put(pid, int(n), data, at)
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e)
    return 200, {"ok": True}


def commit(path, data):
    """올린 것을 넣을 자리에 세운다 → `(코드, 객체)`. `path` 는 `COMMIT_RE` 에 맞은 것이다."""
    p = _provider()
    if p is None:
        return OFF
    try:
        body = json.loads(data or b"")
    except (ValueError, RecursionError):
        body = None
    to, src = (body.get("to"), body.get("src")) if isinstance(body, dict) else (None, None)
    if not isinstance(to, str) or not isinstance(src, str):
        return 400, {"error": "input", "message": "보낸 값이 맞지 않는다"}
    try:
        return 200, p.commit(COMMIT_RE.fullmatch(path)[1], to, src)
    except Exception as e:  # noqa: BLE001 — 문은 늘 JSON 으로 답한다
        return _failed(e)


def meets(at):
    """「회의」 묶음 조각 → `(코드, HTML)`. 제공자가 없으면 빈 글, 못 읽으면 500 과 빈 글이다(화면은 묶음 없이 그대로다)."""
    p = _provider()
    if p is None:
        return 200, ""
    try:
        return 200, share_page.meet_group(p.rows(at))
    except Exception as e:  # noqa: BLE001
        _trace(e)
        return 500, ""


def find(q):
    """찾기에 섞을 회의록 줄. 제공자가 없거나 못 읽으면 빈 목록이다."""
    p = _provider()
    if p is None:
        return []
    try:
        return p.find(q)
    except Exception as e:  # noqa: BLE001
        _trace(e)
        return []
