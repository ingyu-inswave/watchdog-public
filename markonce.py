"""화면 마킹의 「담기」·「세션에 보내기」가 한 번만 되게 한다(이슈 #20568).

브라우저는 답을 받기 전에 화면을 떠날 수 있다. 서버는 이미 받았는데 떠난 쪽은 모르니 다음 화면에서 같은 마크를 또 보낸다. 그래서
브라우저가 마크의 `id` 를 폼 칸으로 따로 보내고(payload 에는 넣지 않는다), 이 모듈이 받은 `id` 와 그 답을 잠깐 기억한다.

- `run` 은 같은 `id`·같은 내용이 또 오면 앞의 답을 그대로 돌려준다. 앞의 것이 처리 중이면 끝나기를 기다린다. 내용이 다르면(그새 자리를
  더했다) 새로 처리한다 — 사람이 더한 것을 삼키지 않는다. 실패한 답은 기억하지 않는다.
- `state` 는 다음 화면의 물음(`GET /inbox/mark?id=`)에 답한다. 받은 payload 도 돌려주어 브라우저가 그 뒤 더한 것을 가려낸다.
- `up` 은 이 기억이 몇 초째 이어졌나다. 모르는 마크라도 보낸 때가 그보다 앞이면 안 받은 것이 아니라 잊은 것이다.

프로세스 메모리에만 둔다. 콘솔이 다시 뜨면 잊고, 그때는 브라우저가 마크를 그대로 들고 있다."""
import collections
import hashlib
import re
import threading
import time

ID_RE = re.compile(r"[0-9a-z]{8,64}")
KEEP = 100                        # 기억하는 마크 수
AGE_S = 24 * 3600                 # 버린 마크가 브라우저에 남는 하루와 같다
WAIT_S = 25                       # 처리 중인 앞 요청을 기다리는 상한 — 세션 갈래의 캡처(`sessionchat.CAPTURE_TIMEOUT_S` 20초)보다 길고 중계의 30초보다 짧다
TEXT_KEEP = 64 * 1024             # 이보다 긴 payload 는 기억에 글을 안 남긴다(state 가 빈 글을 준다)
BUSY = "같은 마크를 담는 중이다 — 끝난 뒤 다시 눌러라"

_born = time.monotonic()
_cond = threading.Condition()
_seen = collections.OrderedDict()      # (보낸 주소, id) → {"busy": bool, "sum": 내용 지문, "ans": 답, "text": payload, "at": 받은 때}


def _sum(payload, pics):
    h = hashlib.sha256(payload.encode("utf-8", "surrogatepass"))
    for name in sorted(pics):
        h.update(f"\0{name}\0{len(pics[name])}\0".encode("utf-8", "surrogatepass"))
        h.update(pics[name])
    return h.digest()


def _sweep(now):
    for k in [k for k, e in _seen.items() if not e["busy"] and now - e["at"] > AGE_S]:
        del _seen[k]
    for k in [k for k, e in _seen.items() if not e["busy"]][:max(0, len(_seen) - KEEP)]:
        del _seen[k]


def run(where, mid, payload, pics, fn, *, clock=time.monotonic, wait=WAIT_S):
    """`fn()` → (코드, 응답)을 `(where, mid)` 마다 한 번만 부른다. `where` 는 보낸 주소라 담기와 세션 갈래가 안 섞인다.
    `mid` 가 없거나 꼴이 틀리면(옛 브라우저) 그냥 부른다."""
    if not ID_RE.fullmatch(mid or ""):
        return fn()
    key, s = (where, mid), _sum(payload, pics)
    with _cond:
        if not _cond.wait_for(lambda: not (_seen.get(key) or {}).get("busy"), wait):
            return 409, {"error": BUSY}
        e = _seen.get(key)
        if e and e["sum"] == s and clock() - e["at"] <= AGE_S:
            return 200, dict(e["ans"])
        if e is None:
            e = _seen[key] = {"busy": True, "sum": None, "ans": None, "text": "", "at": clock()}
        e["busy"] = True
    code = 0
    try:
        code, obj = fn()
        return code, obj
    finally:
        with _cond:
            e["busy"] = False
            if code == 200:
                e.update(sum=s, ans=dict(obj), text=payload if len(payload) <= TEXT_KEEP else "", at=clock())
                _seen.move_to_end(key)
            elif e["sum"] is None:     # 받은 적이 없다 — 다시 눌러 보낼 수 있게 잊는다
                _seen.pop(key, None)
            _sweep(clock())
            _cond.notify_all()


def state(where, mid, *, clock=time.monotonic):
    """그 마크를 받았나 → {"state": "none"|"busy"} 또는 {"state": "done", "answer": 그때의 답, "payload": 받은 글}. 처리 중이면 앞서
    받은 것이 있어도 busy 다 — 지금 것이 될지는 끝나야 안다."""
    with _cond:
        e = _seen.get((where, mid))
        if e and e["busy"]:
            return {"state": "busy"}
        if not e or clock() - e["at"] > AGE_S:
            return {"state": "none"}
        return {"state": "done", "answer": dict(e["ans"]), "payload": e["text"]}


def up(*, clock=time.monotonic):
    """이 기억이 이어진 초."""
    return round(clock() - _born, 1)


def reset():
    """시험용 — 기억을 비운다."""
    with _cond:
        _seen.clear()
