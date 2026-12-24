"""대화 기록 꼬리에서 뽑은 답의 기억(이슈 #20664).

세션 목록은 조립할 때마다 최근 14일 회차 전부(1,400여 개)의 「마지막 줄 시각」과 「계정 한도·로그인 끊김으로 끝났나」를 묻는다. 물을 때마다
꼬리 512KB 를 읽어 JSON 으로 풀면 한 번에 1.4GB 이고, 그동안 GIL 을 쥐어 화면 요청이 밀린다. 끝난 세션의 기록은 바뀌지 않으므로 파일의
(수정 시각, 크기)가 같으면 앞서 뽑은 답을 쓴다. 답은 읽은 줄만 보고 정해지는 것만 둔다 — 지금 시각이나 다른 파일을 보는 판정은 여기 넣지 않는다.

- 줄 자체는 쥐지 않는다. 기록 하나에 시각 글 하나와 작은 dict 하나다.
- 콘솔은 배포로 하루에 여러 번 다시 뜬다. 답을 캐시 폴더 `tail-facts.json` 에 남겨 다시 뜬 뒤 첫 조립도 안 바뀐 기록을 읽지 않는다(`save` —
  세션 목록 조립(`sessionlist._list_fetch`)만 부른다). 판정 코드(`transcript.py`)가 한 글자라도 바뀌면 남긴 답을 버리고 다시 뽑는다.
- 줄을 못 읽었으면(`tail_rows` 는 읽기 실패도 빈 목록으로 낸다) 기억하지 않는다. 파일 한도처럼 잠깐 막힌 것이 「한도 아님」으로 굳지 않게.
"""
import hashlib
import os
import sys
import threading
import time

import cache
import transcript

NAME = "tail-facts"
KEEP_S = 600                     # 저장할 때 이 안에 물은 기록만 남긴다 — 목록 창(14일) 밖으로 나간 회차와 지워진 기록이 쌓이지 않게


def _fingerprint():
    try:
        with open(transcript.__file__, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return ""                # 못 재면 남긴 답을 믿지 않고 남기지도 않는다


# 실릴 때 잰다 — 나중에 재면 배포가 그새 바꿔 둔 새 파일의 지문을 옛 코드의 답에 찍는다
_CODE = _fingerprint()
_LOCK = threading.Lock()         # 디스크에서 싣기와 저장. 기억을 읽고 쓰는 것은 dict 한 번이라 걸지 않는다
_FACTS = {}                      # 기록 자리 → ((mtime_ns, 크기), 마지막 줄 시각 글, `transcript.limit_case` 의 답)
_BLOCKS = {}                     # 산 세션의 기록 자리 → ((mtime_ns, 크기), `transcript.block` 의 인자, 답). 디스크에 남기지 않는다
_USED = {}                       # 기록 자리 → 마지막으로 물은 때(monotonic)
_STATE = {"loaded": False, "dirty": False}


def _load():
    if _STATE["loaded"]:
        return
    with _LOCK:
        if _STATE["loaded"]:
            return
        hit = cache.load(NAME, ttl=float("inf")) if _CODE else None
        try:
            if hit is not None and hit[0]["code"] == _CODE:
                for path, (mtime, size, last, limit) in hit[0]["facts"].items():
                    _FACTS.setdefault(path, ((mtime, size), last, limit))
        except (KeyError, TypeError, ValueError, AttributeError):
            pass                 # 깨진 파일 — 처음부터 다시 뽑는다
        _STATE["loaded"] = True


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _read(path, stamp):
    """꼬리를 읽어 `(줄, 마지막 줄 시각, 한도 답)`. 도장은 읽기 **전에** 잰 것이다 — 그새 줄이 붙으면 도장이 옛것이라 다음에 다시 읽는다."""
    rows = transcript.tail_rows(path)
    last = next((str(r["timestamp"]) for r in reversed(rows) if r.get("timestamp")), "")
    limit = transcript.limit_case(rows)
    if stamp is not None and rows:
        _FACTS[path] = (stamp, last, limit)
        _STATE["dirty"] = True
    return rows, last, limit


def _facts(path):
    _load()
    _USED[path] = time.monotonic()
    stamp = _stamp(path)
    hit = _FACTS.get(path)
    if stamp is not None and hit is not None and hit[0] == stamp:
        return hit[1], hit[2]
    return _read(path, stamp)[1:]


def last_at(path):
    """기록 꼬리의 마지막 `timestamp` 글(`Z` UTC), 없으면 빈 글."""
    return _facts(path)[0]


def limit_case(path):
    """기록이 계정 한도 글이나 로그인 끊김 글로 끝났나 — `transcript.limit_case` 의 답(고치지 마라, 기억을 함께 쓴다)."""
    return _facts(path)[1]


def block(path, **args):
    """산 세션이 막힌 까닭과 마지막 줄 시각 — `(transcript.block(줄, **args), last_at)`. 답은 줄과 `args` 로만 정해진다."""
    _load()
    _USED[path] = time.monotonic()
    stamp = _stamp(path)
    hit, facts = _BLOCKS.get(path), _FACTS.get(path)
    if stamp is not None and hit is not None and facts is not None and hit[0] == facts[0] == stamp and hit[1] == args:
        return hit[2], facts[1]
    rows, last, _limit = _read(path, stamp)
    kind = transcript.block(rows, **args)
    if stamp is not None and rows:
        _BLOCKS[path] = (stamp, args, kind)
    return kind, last


def save():
    """새로 뽑은 답이 있으면 캐시 폴더에 남긴다. 요즘(`KEEP_S`) 묻지 않은 기록은 이때 기억에서도 뺀다. 저장이 안 되면 알리고 지나간다 —
    기억은 이 프로세스에 그대로 있다."""
    if not _STATE["dirty"]:
        return
    with _LOCK:
        _STATE["dirty"] = False
        since = time.monotonic() - KEEP_S
        for path in list(_FACTS):
            if _USED.get(path, float("-inf")) < since:
                for d in (_FACTS, _BLOCKS, _USED):
                    d.pop(path, None)
        if not _CODE:
            return
        try:
            cache.save(NAME, {"code": _CODE, "facts": {p: [*f[0], f[1], f[2]] for p, f in list(_FACTS.items())}})
        except OSError as e:
            _STATE["dirty"] = True
            print(f"[tailfacts] 기록 답을 못 남겼다: {e}", file=sys.stderr, flush=True)
