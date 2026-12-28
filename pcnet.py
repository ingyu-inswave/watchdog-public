"""PC 마다 주고받은 양 세기(이슈 #20768) — `/proc/net/dev` 의 누적 바이트에서 하루와 최근 1시간의 합을 낸다.

커널은 켜진 뒤의 누적만 들고 있어 표본 사이의 차이를 더한다. 그래서 차이로 셀 수 없는 때(첫 표본, 재부팅, 다시 선 장치, 기계 바뀜,
긴 끊김)마다 무엇을 더하고 무엇을 버리는지가 이 모듈의 몫이고, 표본을 먹이고 `save` 를 부르는 것은 `pcs.Sampler` 의 온 회차다.
`pcs` 를 import 하지 않는다(`pcs` 가 이것을 부른다). 다른 PC 가 보낸 값과 파일에서 읽은 값은 형을 믿지 않는다 — 어긋나면 안 잰 것이다.
"""
import datetime
import json
import os
import sys
import threading
import time

import boxstat

GB = 1 << 30
GAP_S = 600                         # 표본 사이가 이보다 길면 그 양이 언제 오갔는지 모른다
DAYS = 14                           # 날 합을 드는 날 수(오늘 포함)
HOUR_MIN = 60                       # 1시간 합의 분 칸 수
TOP_DAYS = 7
CODES = ("cap_day", "cap_hour")
NET_DEV = "/proc/net/dev"
FILE = "pcs-net.json"               # `pcs.json` 곁에 둔다 — 자리는 부르는 쪽이 `Meter(path_fn)` 으로 정한다


def phys(text, exists):
    """`/proc/net/dev` 의 글 → 실물 장치의 `{장치: (받음, 보냄)}`. `wg0`·`docker0`·`veth*` 를 더하면 같은 바이트를 두 번 센다
    (`boxstat.Sampler._net_rows` 와 같은 규칙). 못 읽는 글은 `{}` 이고 `Meter.feed` 가 안 잰 것으로 친다."""
    try:
        return {d: v for d, v in boxstat.net(text).items() if exists(f"/sys/class/net/{d}/device")}
    except (AttributeError, IndexError, TypeError, ValueError):
        return {}


def local_counts():
    """이 머신의 지금 누적. 못 읽으면 None."""
    try:
        with open(NET_DEV, encoding="utf-8") as f:
            return phys(f.read(), os.path.exists) or None
    except (OSError, ValueError):
        return None


def _num(v, top):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < top         # NaN 은 비교가 거짓이다


def _bytes(v, top=1 << 64):
    return isinstance(v, int) and _num(v, top)


def _counts(raw):
    """장치의 누적에서 형이 맞는 것만 `{장치: (받음, 보냄)}`. 커널의 수는 64비트를 넘지 않는다."""
    if not isinstance(raw, dict):
        return {}
    return {d: tuple(v) for d, v in raw.items()
            if isinstance(d, str) and isinstance(v, (tuple, list)) and len(v) == 2 and all(_bytes(x) for x in v)}


def _need(ok):
    if not ok:
        raise ValueError("칸의 형이 어긋났다")


def _entry(raw):
    """파일의 PC 하나 → 쓰는 꼴. 칸 하나라도 어긋나면 `ValueError` — 반만 믿으면 틀린 바탕에서 차이를 낸다."""
    _need(isinstance(raw, dict))
    host, mono, at, counts, mins, days = (raw.get(k) for k in ("host", "mono", "at", "counts", "mins", "days"))
    _need(isinstance(host, str) and _num(mono, 1 << 63) and _num(at, 1 << 36) and all(isinstance(x, dict) for x in (counts, mins, days)))
    clean = _counts(counts)
    _need(len(clean) == len(counts) and all(_bytes(v, 1 << 80) for v in mins.values()))
    for day, d in days.items():
        _need(datetime.date.fromisoformat(day).isoformat() == day and isinstance(d, dict))      # `20261228` 꼴도 읽혀 되짚어 본다
        _need(_bytes(d.get("sum"), 1 << 80) and _bytes(d.get("hour"), 1 << 80) and (d.get("since") is None or _num(d["since"], 1 << 36)))
    return {"host": host, "mono": mono, "at": at, "counts": clean, "mins": {int(m): v for m, v in mins.items()},
            "days": {day: {k: d.get(k) for k in ("sum", "hour", "since")} for day, d in days.items()}}


def _date(wall):
    return datetime.date(*time.localtime(wall)[:3])


def _hour(mins, wall):
    now = int(wall // 60)
    return sum(v for m, v in mins.items() if now - HOUR_MIN < m <= now)


def _grown(was, mono, counts):
    """앞 표본 `was` 뒤로 오간 바이트. 재부팅했거나 처음 보는 장치는 지금 수 전부가 그 사이에 오간 것이다.
    받음과 보냄은 따로 본다 — 한쪽 수만 줄었는데 둘 다 다시 센 것으로 치면 다른 쪽의 켜진 뒤 누적이 통째로 더해진다."""
    total = 0
    for dev, now in counts.items():
        last = (0, 0) if mono < was["mono"] else was["counts"].get(dev, (0, 0))
        total += sum(n - a if n >= a else n for n, a in zip(now, last))
    return total


class Meter:
    """PC 이름마다 마지막 누적, 1분 칸, 날 합을 든다. `path_fn()` 이 파일 자리이고 첫 사용 때 한 번 읽는다."""

    def __init__(self, path_fn):
        self._path_fn = path_fn
        self._lock = threading.Lock()
        self._pcs = None

    def _load(self):
        """잠금을 쥐고 부른다. 파일이 없거나 깨졌으면 빈 값이고, PC 하나만 어긋났으면 그 PC 만 버린다."""
        if self._pcs is None:
            self._pcs = {}
            try:
                with open(self._path_fn(), encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError, RecursionError):
                raw = None
            pcs = raw.get("pcs") if isinstance(raw, dict) else None
            for name, e in (pcs.items() if isinstance(pcs, dict) else ()):
                try:
                    self._pcs[name] = _entry(e)
                except ValueError:
                    pass
        return self._pcs

    def feed(self, name, host, mono, counts, wall):
        """표본 하나를 먹는다. `mono` 는 그 PC 의 켜진 뒤 시간, `wall` 은 관제소의 벽시계다.
        `host` 는 어느 기계의 누적인지 가르는 글이다(`pcs._box_id`) — 바뀌면 다른 기계로 본다.

        못 잰 표본(`counts` 가 None 이거나 비었거나 형이 어긋남)은 없던 것으로 친다 — 바탕이 그대로라 다음 차이에 그 몫이 든다."""
        counts = _counts(counts)
        if not counts or not _num(mono, 1 << 63):
            return
        host = host if isinstance(host, str) else ""
        with self._lock:
            pcs = self._load()
            was = pcs.get(name)
            e = was or {"mins": {}, "days": {}}
            today, minute = _date(wall), int(wall // 60)
            same = was is not None and was["host"] == host      # 다른 기계의 누적과는 차이를 낼 수 없다 — 바탕만 다시 잡는다
            near = same and abs(wall - was["at"]) <= GAP_S      # 시계가 크게 되돌아간 것도 언제 오갔는지 모르는 사이다
            grown = _grown(was, mono, counts) if same else 0
            # `since` 는 날 칸을 새로 만들 때만 정한다. 이미 세던 날에 기계가 바뀌었다고 옮기면 그 앞의 합이 뒤의 양으로 읽힌다
            day = e["days"].setdefault(today.isoformat(), {"sum": 0, "hour": 0, "since": None if near else wall})
            if near or (same and _date(was["at"]) == today):
                day["sum"] += grown
            if near:
                e["mins"][minute] = e["mins"].get(minute, 0) + grown
            e["mins"] = {m: v for m, v in e["mins"].items() if abs(minute - m) < HOUR_MIN}
            day["hour"] = max(day["hour"], _hour(e["mins"], wall))
            oldest = (today - datetime.timedelta(days=DAYS - 1)).isoformat()
            e["days"] = {d: v for d, v in e["days"].items() if d >= oldest}
            # 이번에 안 보인 장치의 수도 든다. 버리면 돌아왔을 때 처음 보는 장치가 되어 켜진 뒤의 누적이 통째로 더해진다
            kept = was["counts"] if same and mono >= was["mono"] else {}
            pcs[name] = {**e, "host": host, "mono": mono, "at": wall, "counts": {**kept, **counts}}

    def look(self, name, wall):
        """읽는 때의 날과 분으로 센 값. 한 번도 못 쟀으면 None. `top_*` 는 오늘을 뺀 최근 7일 가운데 가장 큰 `[날, 바이트]` 다."""
        with self._lock:
            e = self._load().get(name)
            if e is None:
                return None
            today = _date(wall)
            day = e["days"].get(today.isoformat()) or {"sum": 0, "since": None}
            first = (today - datetime.timedelta(days=TOP_DAYS)).isoformat()
            week = sorted((d, v) for d, v in e["days"].items() if first <= d < today.isoformat())
            tops = {}
            for key in ("sum", "hour"):
                best = max(week, key=lambda dv: dv[1][key], default=None)
                tops[key] = [best[0], best[1][key]] if best and best[1][key] else None
            return {"day": day["sum"], "hour": _hour(e["mins"], wall), "since": day["since"], "at": e["at"],
                    "top_day": tops["sum"], "top_hour": tops["hour"]}

    def keep(self, names):
        """등록에서 빠진 이름을 버린다 — 같은 이름을 다시 등록하면 처음부터 센다."""
        names = set(names)
        with self._lock:
            self._pcs = {n: e for n, e in self._load().items() if n in names}

    def save(self):
        """통째로 바꿔 쓴다(임시 파일 + `os.replace`). 디스크가 느려도 화면이 안 서게 쓰기는 잠금 밖이다 — 부르는 스레드는 하나다."""
        with self._lock:
            text = json.dumps({"pcs": self._load()})      # ASCII 로 — 호스트 이름의 짝 없는 서로게이트가 UTF-8 쓰기를 터뜨린다
        path = self._path_fn()
        tmp = f"{path}.tmp{os.getpid()}"
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
        except OSError as ex:
            print(f"pcnet: {path} 를 못 썼다 — {ex.strerror or ex}", file=sys.stderr)


def gb(v):
    """바이트 → 화면의 GB 수. 100 미만은 소수 한 자리, 그 위는 정수."""
    x = v / GB
    return f"{x:.1f}" if x < 99.95 else f"{x:.0f}"


def over(row, traffic):
    """넘은 한도마다 하나씩, 하루가 먼저다. 한도 0 은 제한이 없고, 못 잰 PC(`traffic` 이 None)는 넘지 않은 것이다."""
    out = []
    for code, col, key, word in ((CODES[0], "net_cap_gb", "day", "오늘"), (CODES[1], "net_hour_gb", "hour", "1시간")):
        cap = row.get(col, 0) or 0
        if traffic and cap and traffic[key] >= cap * GB:
            out.append({"code": code, "used": traffic[key], "cap": cap, "text": f"{word} 트래픽 한도를 넘었다 — {gb(traffic[key])} / {cap} GB"})
    return out
