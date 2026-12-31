"""합친 기록 `join.json` 읽기(이슈 #20811 설계 4.2). 표준 라이브러리만 쓴다 — 콘솔과 `spk-venv` 파이썬이 함께 싣는다.

`folder` 는 회의록 폴더들이 든 자리(`meetings.MEETINGS_DIR`)다. 화면 한 장을 그리는 동안에는 `once` 가 읽은 것을 들고 있다. 꼴은
`{"v": 1, "at": 초, "undone": bool, "into": "" 또는 합친 mid, "parts": [{"mid", "at", "offset", "length"}]}`."""
import contextlib
import contextvars
import json
import os
import re

NAME = "join.json"
_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}(-[a-z0-9-]+)?\Z")     # `meetings.ID_RE` 와 같다


_SEEN = contextvars.ContextVar("joinfile_seen", default=None)    # 지금 요청이 읽은 것 — `once` 안에서만 있다
_BROKEN = object()                                                # 못 읽었다는 표시. 예외 객체는 들고 있지 않는다


@contextlib.contextmanager
def once():
    """이 안에서는 합친 기록(과 `shared` 에 맡긴 것)을 한 번만 읽는다. 화면 한 장을 그리는 요청이 쓴다 — 나가면 버려서 낡지 않는다."""
    if _SEEN.get() is not None:
        yield
        return
    token = _SEEN.set({})
    try:
        yield
    finally:
        _SEEN.reset(token)


def shared(key, make):
    """`once` 안이면 `key` 로 한 번만 만든다. 던진 것은 적지 않는다."""
    seen = _SEEN.get()
    if seen is None:
        return make()
    if key not in seen:
        seen[key] = make()
    return seen[key]


def forget():
    """`once` 안에서 무언가를 썼으면 다시 읽는다."""
    seen = _SEEN.get()
    if seen is not None:
        seen.clear()


class Broken(Exception):
    """파일은 있는데 못 읽거나 꼴이 다르다 — 「합친 것이 아니다」와 갈라야 지우는 일이 잘못 서지 않는다."""


def _is_id(v):
    return isinstance(v, str) and bool(_ID_RE.match(v))


def _ok(rec):
    if not (isinstance(rec, dict) and rec.get("v") == 1 and type(rec.get("at")) is int and type(rec.get("undone")) is bool):
        return False
    if not (rec.get("into") == "" or _is_id(rec.get("into"))):
        return False
    parts = rec.get("parts")
    return isinstance(parts, list) and bool(parts) and all(
        isinstance(p, dict) and _is_id(p.get("mid")) and all(type(p.get(k)) is int for k in ("at", "offset", "length"))
        for p in parts)


def load(folder, mid):
    """그 회의록의 합친 기록. 없으면 None, 있는데 꼴이 다르면 `Broken`."""
    if not _is_id(mid):
        return None
    rec = shared(("join", folder, mid), lambda: _read(folder, mid))
    if rec is _BROKEN:
        raise Broken(mid)
    return rec


def _read(folder, mid):
    try:
        with open(os.path.join(folder, mid, NAME), encoding="utf-8") as f:
            rec = json.load(f)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        return _BROKEN
    return rec if _ok(rec) else _BROKEN


def records(folder):
    """`({합친 mid: 기록}, [못 읽은 합친 mid])` — 되돌린 것도 든다."""
    return shared(("records", folder), lambda: _records(folder))


def _records(folder):
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return {}, []
    recs, bad = {}, []
    for mid in names:
        try:
            rec = load(folder, mid)
        except Broken:
            bad.append(mid)
            continue
        if rec is not None:
            recs[mid] = rec
    return recs, bad


def parents(recs):
    """`{든 mid: 합친 mid}`. 되돌린 것은 뺀다. 다른 합친 회의록에 들어간 것(`into`)은 끝까지 따라가 맨 위를 부모로 준다 —
    `into` 가 가리키는 것이 없거나 되돌려졌으면 그 `into` 는 없는 것으로 친다."""
    live = {m: r for m, r in recs.items() if not r["undone"]}
    up = {m: r["into"] for m, r in live.items() if r["into"] in live}

    def top(m):
        seen = set()
        while m in up and m not in seen:
            seen.add(m)
            m = up[m]
        return m

    out = {}
    for mid, rec in live.items():
        head = top(mid)
        if head != mid:
            out[mid] = head
        for part in rec["parts"]:
            out[part["mid"]] = head
    return out


def overlap(a, b):
    """두 구간 묶음이 겹친 초. 때 순서로 나란히 훑는다 — 여섯 시간짜리를 다시 합칠 때 짝마다 재면 잠금을 쥔 채 몇 초가 든다."""
    b, first, got = sorted(b), 0, 0.0
    for s1, e1 in sorted(a):
        while first < len(b) and b[first][1] <= s1:
            first += 1
        for n in range(first, len(b)):
            s2, e2 = b[n]
            if s2 >= e1:
                break
            got += max(0.0, min(e1, e2) - max(s1, s2))
    return got


def moved(turns, old, new):
    """합친 기록 `old` 의 시계로 적힌 구간을 `new` 의 자리로 옮긴다(둘 다 `parts`). 녹음의 경계에 걸친 것은 나누고 `new` 에 없는
    녹음의 것은 뺀다."""
    now, out = {p["mid"]: p["offset"] for p in new}, []
    for s, e in turns:
        for p in old:
            lo, hi = max(s, p["offset"]), min(e, p["offset"] + p["length"])
            if hi > lo and p["mid"] in now:
                shift = now[p["mid"]] - p["offset"]
                out.append([lo + shift, hi + shift])
    return out


def index(folder):
    """`({나뉜 mid: 합친 mid}, [못 읽은 합친 mid])`."""
    recs, bad = records(folder)
    return parents(recs), bad
