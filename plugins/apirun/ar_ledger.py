"""API 모델 장부(이슈 #20686, 설계서 4절) — 중계나 짧은 부름이 추론 서버를 한 번 부를 때마다 표 `llm_call` 에 한 줄. 숫자와 이름뿐이고 대화 글은 없다.

금액(`price`)은 부른 때에 정해 적는다. 곳이 준 청구액(`usage.cost`)이 먼저이고(`bill`), 없으면 적어 둔 단가로 센다(`rate`).
둘 다 안 되면 `usd` 는 NULL 이고 `why` 가 까닭이다 — 모르는 금액은 0달러가 아니다.

세션 없는 짧은 부름(`ar_short`, 이슈 #20643)의 `sid` 는 `SHORT` 뒤에 무엇을 시켰는지다(`short:triage`). 세션 id 가 아니므로 이슈나 세션을
찾기 전에 `short_what` 으로 가른다.

`sid` 만 적고 이슈는 읽는 쪽이 찾는다. `side-run` 의 일꾼은 제 `sid` 로 적히고, 이슈는 부른 쪽에서 찾는다(`ar_state.payer`). 이슈 삭제 훅은 두지 않는다: 이슈를 지워도 나간 돈은 남는다.
"""
import math
import sqlite3
import threading
from typing import NamedTuple

SHORT = "short:"

SQL = """
CREATE TABLE IF NOT EXISTS llm_call (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, sid TEXT NOT NULL, place TEXT NOT NULL, model TEXT NOT NULL,
    sec REAL NOT NULL, code INTEGER NOT NULL, tok_in INTEGER, tok_cached INTEGER, tok_out INTEGER,
    usd REAL, src TEXT NOT NULL, why TEXT NOT NULL, gen TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS llm_call_at ON llm_call(at);
CREATE INDEX IF NOT EXISTS llm_call_sid ON llm_call(sid);
"""

_COLS = ("at", "sid", "place", "model", "sec", "code", "tok_in", "tok_cached", "tok_out", "usd", "src", "why", "gen")
_INSERT = f"INSERT INTO llm_call ({','.join(_COLS)}) VALUES ({','.join(':' + c for c in _COLS)})"


def load_table():
    """콘솔 밖 프로세스에서 이 표를 싣는다. 다음 `tracker.connect` 가 만든다. 콘솔에서는 이미 실려 있어 아무것도 하지 않는다."""
    import plugin_registry
    plugin_registry.load_headless(("schema",), only={"apirun"})


def short_what(sid):
    """짧은 부름이면 무엇을 시켰는지, 세션의 부름이면 빈 글."""
    return sid[len(SHORT):] if sid.startswith(SHORT) else ""


def _cost(v):
    """청구액으로 칠 수 있는 값이면 float, 아니면 None. 곳이 준 글이라 참거짓·음수·NaN·넘치는 수가 올 수 있다."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:
        return None
    return v if math.isfinite(v) and v >= 0 else None


def _bill(use):
    """곳이 준 청구액, 없으면 None. OpenRouter 에 제 키를 물려 부른 것(BYOK)은 `cost` 가 OpenRouter 의 몫뿐이고 제공자가 따로
    청구하므로 둘을 더한다. 제공자의 몫을 모르면 청구액을 모르는 것이다."""
    cost = _cost(use.get("cost"))
    if cost is None or not use.get("byok"):
        return cost
    more = _cost(use.get("upstream"))
    return None if more is None else _cost(cost + more)


def price(use, rates, end):
    """`(usd, src, why)`. `use` 는 `ar_relay.Usage.got`, `rates` 는 곳의 단가(100만 토큰당 달러), `end` 는 `""`·`"cut"`·`"fail"` 이다.
    받은 청구액은 끝난 모양과 상관없이 값이다. 끊기거나 실패한 부름은 토큰이 있어도 단가로 세지 않는다 — 청구됐는지 모른다."""
    cost = _bill(use)
    if cost is not None:
        return cost, "bill", ""
    if end:
        return None, "", end
    tin, out = use.get("in"), use.get("out")
    if tin is None or out is None:
        return None, "", "nousage"
    if "in" not in rates or "out" not in rates:
        return None, "", "norate"
    cached = min(use.get("cached") or 0, tin)
    usd = (tin - cached) * rates["in"] + cached * rates.get("cached", rates["in"]) + out * rates["out"]
    return usd / 1_000_000, "rate", ""


class Ledger:
    """장부에 적는 손. 못 적은 줄(DB 잠김)은 쥐고 있다가 다음 `flush` 에서 다시 적는다. 어느 것도 던지지 않는다.

    자물쇠가 둘이다. `_writing` 을 쥔 쪽은 잠긴 DB 를 15초(핵심의 시한) 넘게 기다릴 수 있고, 그동안에도 `hold` 와 `left` 는 바로 돌아온다."""

    def __init__(self, connect=None):
        self._connect = connect
        self._held = []
        self._lock, self._writing = threading.Lock(), threading.Lock()

    def hold(self, row):
        """`row`(`_COLS` 의 칸)를 맡는다. 적지는 않는다."""
        with self._lock:
            self._held.append(dict(row))

    def add(self, row):
        self.hold(row)
        self.flush()

    def flush(self):
        """쥔 줄을 한 거래로 적는다 → 못 적고 남은 줄 수."""
        with self._writing:
            if rows := self.left():
                try:
                    import tracker
                    conn = (self._connect or tracker.connect)()
                    try:
                        with conn:
                            conn.executemany(_INSERT, rows)
                    finally:
                        conn.close()
                except Exception:  # noqa: BLE001 — 잠김만이 아니라 무엇이든 쥔 채 둔다. 끝내 남으면 감독이 로그에 적는다
                    return len(rows)
                with self._lock:
                    del self._held[:len(rows)]          # 그사이 맡은 줄은 뒤에 붙어 있다
        return 0

    def last(self, sec):
        """끝내기 앞에 한 번 더 적는다. `sec` 초가 지나면 두고 온다 — 먼저 기다리던 스레드나 여는 일까지 한 시한에 든다 → 남은 줄 수."""
        t = threading.Thread(target=self.flush, daemon=True)
        t.start()
        t.join(sec)
        return len(self.left())

    def left(self):
        with self._lock:
            return [dict(r) for r in self._held]


class Bucket(NamedTuple):
    """`place`·`model`·`sid` 하나(또는 그 합)의 셈. `known` 은 금액을 아는 부름 수이고 `bill`+`rate` 다. `cut`·`fail`·`nousage`·
    `norate` 는 모르는 까닭별 부름 수다. `usd` 는 아는 것의 합이고 아는 것이 없으면 None 이다. 안 준 토큰은 0 으로 더한다."""
    place: str
    model: str
    sid: str
    calls: int
    known: int
    usd: float | None
    bill: int
    rate: int
    cut: int
    fail: int
    nousage: int
    norate: int
    tok_in: int
    tok_cached: int
    tok_out: int


def read(conn, since, until):
    """`since` ≤ `at` < `until`(UTC `Z` 글)의 부름을 `place`·`model`·`sid` 로 묶은 `Bucket` 목록.
    표가 없으면 빈 목록이다. 그 밖의 `sqlite3.Error` 는 던진다 — 못 읽은 것을 0원으로 보이면 안 된다."""
    counts = ",".join(f"SUM({col} = '{v}')" for col, v in (("src", "bill"), ("src", "rate"), ("why", "cut"), ("why", "fail"),
                                                           ("why", "nousage"), ("why", "norate")))
    tokens = ",".join(f"COALESCE(SUM({c}), 0)" for c in ("tok_in", "tok_cached", "tok_out"))
    try:
        rows = conn.execute(f"SELECT place, model, sid, COUNT(*), COUNT(usd), SUM(usd), {counts}, {tokens} FROM llm_call "
                            "WHERE at >= ? AND at < ? GROUP BY place, model, sid ORDER BY place, model, sid", (since, until)).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    return [Bucket(*r) for r in rows]


SPENT = "SELECT SUM(usd) FROM llm_call WHERE at >= ?"


def spent(conn, since):
    """`since`(UTC `Z` 글)부터 쓴 돈. 금액을 모르는 부름은 안 든다. 표가 없으면 0 이고, 그 밖의 `sqlite3.Error` 는 던진다."""
    try:
        return conn.execute(SPENT, (since,)).fetchone()[0] or 0.0
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return 0.0
        raise


def total(buckets):
    """묶음들의 합. `place`·`model`·`sid` 는 빈 글이다."""
    buckets = list(buckets)
    sums = {f: sum(getattr(b, f) for b in buckets) for f in Bucket._fields[3:] if f != "usd"}
    usd = sum(b.usd for b in buckets if b.usd is not None) if sums["known"] else None
    return Bucket(place="", model="", sid="", usd=usd, **sums)
