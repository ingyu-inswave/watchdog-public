"""usagewin — 토큰 사용량 화면(`usage_page`)이 읽는 셈(이슈 #20436 판 3 작업 2, 결정은 시안 `decisions.md`).

`usagecalc` 의 함수만 부르고 대화 기록은 열지 않는다. 사용량 DB 와 이슈 DB 는 읽기 전용으로 열고, 쓰지 않으며
모으기를 띄우지도 않는다.

- **기간**: `window(now, 일수)` 가 오늘을 넣은 N일의 0시부터 지금 시각 칸까지와, 똑같이 N일 앞의 앞 기간을 낸다.
- **`Win`**: 한 기간의 칸·이슈 합·못 센 회차를 한 번 셈해 쥔다. `iid` 를 주면 그 이슈가 주 이슈인 세션만 읽는다.
  셈이 무거워서(7일 1~2초) 모듈 캐시에 12개까지 둔다 — 열쇠에 마지막으로 센 때와 60초 칸이 든다. 그래서 새로 센 뒤에는
  옛 캐시가 안 나오고, 이슈 DB 쪽 변화는 늦어도 1분 뒤에 읽는다. 기간이 달라도 같은 이슈 세션 표와 대화 기록 목록은
  그 분에 한 번만 읽어 기간들이 나눠 쓴다(`uc.Shared`) — 요약 화면은 기간 일곱 벌을 세고, 분마다 첫 열기가 그 셈을 기다린다.
  칸(`uc.cells`)은 사용량 DB 에서만 나와 그 DB 파일이 바뀔 때까지(보통 매시 한 번) 쥔다. 사이트 단가는 프로세스가 뜰 때
  한 번 읽는 값이라 열쇠에 안 든다.
- **모르는 값은 0 으로 내지 않는다**: 계정의 풀리는 때를 모르면 `reset` 이 None, 값을 못 가르면 `usd` 가 None.
- 계정 몫(`accounts`)은 전환 기록(`acctroom.switches`)으로 시간 칸마다 더 오래 쥔 계정에 준다.
"""
import collections
import datetime as dt
import fcntl
import os
import re
import sqlite3
import statistics
import threading
import time

import acctroom
import dash_collect
import defaults
import pace
import plainchat
import tracker
import usagecalc as uc
import usagescan

KST = dt.timezone(dt.timedelta(hours=9))
HOUR = dt.timedelta(hours=1)
EVER = "2000-01-01T00"           # 「처음부터」의 시작 — 어떤 칸보다 앞이다

# 기준값은 설정이 아니라 코드 상수다(계획 「설정 항목」) — 풀면 화면의 말이 사람마다 달라진다.
LOSSY = 0.10                     # 못 센 회차가 이 몫을 넘는 기간과는 견주지 않는다
SIMILAR = 0.03                   # 앞 기간과의 차이가 이 몫 밑이면 「비슷하다」
WORTH = 0.02                     # 전체의 이 몫을 넘는 줄만 「줄일 곳」에 선다
MANY = 10                        # 이 회차 이상 돈 이슈가 「많이 도는 이슈」
QUIET_HOURS = 3                  # 마지막으로 센 지 이 시간이 넘으면 묵은 자료다

ORDER = ("누구 몫", "모델", "effort", "저장소", "띄운 쪽", "맥락 길이", "날짜")        # 가르기 축의 차례
AXIS_KEY = {"누구 몫": "role", "모델": "model", "effort": "effort", "저장소": "repo", "띄운 쪽": "who",
            "맥락 길이": "ctx", "날짜": "day"}                                     # 축 이름 → 주소의 `by` 값
TAIL = ("이슈 없이", "저장소 표시 없음", "모름")                                     # 늘 아래에 서는 줄
_NO_ISSUE_WHO = (uc.WHO_BATCH, uc.WHO_CALL, uc.WHO_PERSON)                       # 이슈 없이 돈 세션의 띄운 쪽 셋

CACHE_MAX = 12
_CACHE = collections.OrderedDict()
_CELLS = collections.OrderedDict()   # (사용량 DB 지문, 시작, 끝) → 칸 — 사용량 DB 가 안 바뀌면 분이 바뀌어도 같다(#20543)
_SHARED = {}                     # (DB 둘, 센 때, 분) → `uc.Shared` — 그 분에 세는 기간들이 나눠 쓴다(#20543)
_LOCK = threading.Lock()


def clear_cache():
    with _LOCK:
        _CACHE.clear()
        _CELLS.clear()
        _SHARED.clear()


def _minute():
    """이슈 DB 쪽 변화를 읽는 60초 칸의 번호."""
    return int(time.time() // 60)


def _hour_text(when):
    return when.strftime("%Y-%m-%dT%H")


def _naive_kst(epoch_seconds):
    return dt.datetime.fromtimestamp(epoch_seconds, KST).replace(tzinfo=None)


def window(now, days):
    """(시작, 끝, 앞 시작, 앞 끝) — 시간 칸 글자(`2026-12-15T09`).

    오늘을 넣어 N일이라 시작은 N-1일 전 0시이고, 끝은 지금 시각 칸까지(그 칸을 든다). 앞 기간은 똑같이 N일 앞이다.
    `days` 가 None 이면 처음부터 지금까지이고 앞 기간이 없다(이슈 상세의 「전체」)."""
    end = now.replace(minute=0, second=0, microsecond=0) + HOUR
    if days is None:
        return EVER, _hour_text(end), None, None
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - dt.timedelta(days=days - 1)
    back = dt.timedelta(days=days)
    return _hour_text(start), _hour_text(end), _hour_text(start - back), _hour_text(end - back)


def _stamp(path):
    """DB 파일의 지문 — 본 파일과 WAL 의 크기·고친 때. 어떤 쓰기든 커밋하면 달라진다. 파일이 없는(메모리) DB 면 None."""
    if not path:
        return None
    out = [path]
    for name in (path, path + "-wal"):
        try:
            st = os.stat(name)
        except OSError:
            out.append(None)
        else:
            out.append((st.st_size, st.st_mtime_ns))
    return tuple(out)


def _cells(uconn, path, since, until):
    """`uc.cells` 와 같은 칸(모든 세션). 사용량 DB 가 안 바뀌었으면 앞에서 읽은 것을 낸다 — 부르는 쪽은 고치지 않는다."""
    stamp = _stamp(path)                  # 읽기 앞에 잰다 — 그 사이 쓰기가 끼면 다음 번에 지문이 달라 다시 읽는다
    if stamp is None:
        return uc.cells(uconn, since, until)
    key = (stamp, since, until)
    with _LOCK:
        hit = _CELLS.get(key)
        if hit is not None:
            _CELLS.move_to_end(key)
            return hit
    made = uc.cells(uconn, since, until)
    with _LOCK:
        for old in [k for k in _CELLS if k[0] != stamp]:
            del _CELLS[old]
        _CELLS[key] = made
        while len(_CELLS) > CACHE_MAX:
            _CELLS.popitem(last=False)
    return made


def _sessions_of(uconn, tconn, iid):
    """이슈에 붙은 세션의 전체 sid — 센 것(`file`)과 옛 합계(`old`) 둘에서. 이슈 장부에는 bg 앞 8자만 있다."""
    bgs = [r[0] for r in tconn.execute(
        "SELECT DISTINCT substr(bg_id, 1, 8) FROM issue_session WHERE issue_id = ? AND bg_id <> ''", (iid,))]
    sids = set()
    for bg in bgs:
        for table in ("file", "old"):
            for row in uconn.execute(f"SELECT DISTINCT sid FROM {table} WHERE sid >= ? AND sid < ?",
                                     (bg, bg + "\U0010ffff")):         # `sid` 색인을 탄다
                sids.add(row[0])
    return sids


class Win:
    """한 기간의 셈 — 만들 때 한 번 세고 그 뒤로는 바뀌지 않는다(그래서 캐시에 두고 스레드가 함께 읽는다).

    cells 칸 · own sid → 주인 · missing 못 센 회차 · sum 전체 합 · uses 이슈마다 합(금액 큰 순) ·
    none 이슈 없는 칸 · usd 전체 금액(모르면 0) · rounds 이슈 회차 수 · cut 합에 모르는 몫이 들었나."""

    def __init__(self, uconn, tconn, since, until, iid=None, shared=None, path=None):
        self.since, self.until, self.iid = since, until, iid
        cells = (_cells(uconn, path, since, until) if iid is None
                 else uc.cells(uconn, since, until, sids=_sessions_of(uconn, tconn, iid)))
        shared = shared or uc.Shared()
        own = uc.owners(tconn, cells, shared)
        missing = uc.missing(uconn, tconn, since, until, shared=shared)
        if iid is not None:               # 다른 이슈가 주 이슈인 세션과 그 이슈의 못 센 회차는 이 이슈 몫이 아니다
            cells = [c for c in cells if own[c.sid].iid == iid]
            missing = [m for m in missing if m.iid == iid]
        self.cells = cells
        self.own = own
        self.missing = missing
        self.sum = uc.add(cells, len(missing))
        self.uses = [x if x.title else x._replace(**dict(zip(("title", "repo"), shared.name(tconn, x.iid))))
                     for x in uc.issue_uses(cells, own, missing)]
        self.none = [c for c in cells if own[c.sid].iid is None]
        self.usd = self.sum.usd or 0
        self.rounds = sum(x.rounds for x in self.uses)
        self.cut = self.sum.at_least

    def lossy(self):
        """못 센 회차가 너무 많아 앞 기간과 견줄 수 없나."""
        counted = self.rounds + len(self.missing)
        return bool(counted) and len(self.missing) / counted > LOSSY

    def normal(self):
        """보통 이슈 — 다 센 이슈(진행 중도 든다)의 중앙값. `usagecalc.FEW` 개 밑이면 없다."""
        whole = [x for x in self.uses if x.rounds and not x.total.at_least]
        if len(whole) < uc.FEW:
            return None
        return {"rounds": statistics.median(x.rounds for x in whole),
                "per": statistics.median(x.rounds_sum.usd / x.rounds for x in whole),
                "usd": statistics.median(x.total.usd for x in whole),
                "n": len(whole)}

    def axis(self, name):
        """가르기 축 `name`(`ORDER` 의 하나)의 키 함수 — 칸 → 줄 이름. 이슈 없는 칸은 띄운 쪽까지 이름에 붙인다."""
        key = uc.axes(self.own)["역할" if name == "누구 몫" else name]

        def keyed(cell):
            value = key(cell)
            if value == uc.NO_ISSUE:
                return "이슈 없이"
            if value in _NO_ISSUE_WHO:
                return f"이슈 없이 · {value}"
            return value
        return keyed


def change(before, this):
    """늘고 준 몫을 차례로 나눈다 — [("n", 앞, 이번, 몫), ("r", …), ("v", …), ("o", …)].

    이슈 수 → 이슈마다 회차 → 회차 하나의 값 → 그 밖(이슈 없는 몫과 머지 수리). 넷을 더하면 두 기간의 차이와 같다.
    어느 쪽이든 회차가 있는 이슈가 없으면 None(견줄 것이 없다)."""
    def shape(win):
        issues = [x for x in win.uses if x.rounds]
        rounds = sum(x.rounds for x in issues)
        cost = sum(x.rounds_sum.usd or 0 for x in issues)
        return len(issues), rounds, cost, win.usd - cost

    n0, r0, c0, o0 = shape(before)
    n1, r1, c1, o1 = shape(this)
    if not (n0 and n1):
        return None
    per0, per1 = c0 / r0, c1 / r1
    return [("n", n0, n1, (n1 - n0) * r0 / n0 * per0),
            ("r", r0 / n0, r1 / n1, n1 * (r1 / n1 - r0 / n0) * per0),
            ("v", per0, per1, r1 * (per1 - per0)),
            ("o", o0, o1, o1 - o0)]


def _usd_of(cells):
    return sum(c.usd for c in cells if c.usd is not None)


def _reset_time(text):
    """풀리는 때 → 한국 시간 naive, 분까지(초는 올려 맞춘다 — 서버가 14:59:59.9 로 준다). 못 읽으면 None."""
    if text is None:
        return None
    try:
        when = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=KST)
    when = when.astimezone(KST).replace(tzinfo=None)
    return (when + dt.timedelta(seconds=30)).replace(second=0, microsecond=0)


def holder(log, slot, until):
    """시간 칸 `slot`(그 칸의 시작 시각)을 더 오래 쥔 계정. 전환 기록이 칸의 반도 못 덮으면 None(모른다).

    기록 `log` 의 마지막 계정은 `until` 까지 쥔 것으로 본다."""
    held = collections.Counter()
    for i, (start, name) in enumerate(log):
        stop = log[i + 1][0] if i + 1 < len(log) else until
        seconds = (min(stop, slot + HOUR) - max(start, slot)).total_seconds()
        if seconds > 0:
            held[name] += seconds
    if not held or sum(held.values()) <= 1800:
        return None
    return held.most_common(1)[0][0]


class Book:
    """연 DB 두 개와 「지금」을 쥔 읽기 한 벌. 요청마다 하나 열어 `with` 로 닫는다.

    `now` 는 한국 시간 naive 다 — 시험이 고정 시각을 줄 수 있다."""

    def __init__(self, uconn, tconn, now):
        self.usage = uconn
        self.tracker = tconn
        self.now = now
        self._ident = tuple(self._path(c) or id(c) for c in (uconn, tconn))   # 메모리 DB 는 파일이 없어 연결로 가른다

    @staticmethod
    def _path(conn):
        return conn.execute("PRAGMA database_list").fetchone()[2]

    def close(self):
        self.usage.close()
        self.tracker.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # ── 기간 ──

    def win(self, since, until, iid=None):
        """기간(`since` 부터 `until` 앞까지)의 `Win`. 캐시에 있으면 그것을 낸다."""
        key = (self._ident, since, until, iid, uc.scanned_at(self.usage), _minute())
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                return hit
            for old in [k for k in _SHARED if k[1:] != key[4:]]:
                del _SHARED[old]
            shared = _SHARED.setdefault((self._ident, *key[4:]), uc.Shared())
        made = Win(self.usage, self.tracker, since, until, iid, shared, self._path(self.usage))       # 무거운 셈은 잠금 밖에서 한다(같은 열쇠를 둘이 세도 같은 값)
        with _LOCK:
            for old in [k for k in _CACHE if k[4:] != key[4:]]:
                del _CACHE[old]                                       # 센 때나 분이 지난 칸은 다시 맞지 않는다 — 상한까지 메모리만 쥔다
            _CACHE[key] = made
            _CACHE.move_to_end(key)
            while len(_CACHE) > CACHE_MAX:
                _CACHE.popitem(last=False)
        return made

    # ── 계정 ──

    def accounts(self):
        """계정마다 이번 한도 창의 몫. 스냅숏이 없으면 None, `STALE_S` 넘게 낡았으면 `{"stale": 분}`.

        `{"at": 스냅숏 시각, "rows": [...]}` 이고 행은 활성이 먼저, 풀리는 때가 이른 차례다. 행의 키:
        name · pct(None=모름) · reset(None=모름) · active · usd(그 창에서 이 계정이 쥔 칸의 금액, None=모름) ·
        top([(이슈 번호, 금액)] 셋) · blind(창 안에 누구 몫인지 모르는 칸이 있다) · known(전환 기록의 첫 때) ·
        any(이 계정 몫의 칸이 있다) · passed(스냅숏 뒤 창이 이미 풀렸다) ·
        eta(이 속도면 가득 차는 때) · proj(풀리기 앞에 못 찰 때의 한 주 어림 %)."""
        now_epoch = self.now.replace(tzinfo=KST).timestamp()
        snapshot = acctroom.rows(now=now_epoch)
        ts = pace.snapshot_ts()
        if snapshot is None:
            if ts is not None and now_epoch - ts > acctroom.STALE_S:
                return {"stale": int((now_epoch - ts) // 60)}
            return None
        at = _naive_kst(ts)
        log = acctroom.switches()
        active = next((r["name"] for r in snapshot["rows"] if r["active"]), None)
        if not log and active and snapshot["switched_at"]:
            log = [(_naive_kst(snapshot["switched_at"]), active)]          # 기록 앞이면 스냅숏의 「지금 계정, 바꾼 때」 하나만 안다
        until = self.now + HOUR
        holders = {}                                                       # 시간 칸 → 계정(여러 계정이 함께 쓴다)

        def who(hour):
            if hour not in holders:
                holders[hour] = holder(log, dt.datetime.fromisoformat(hour + ":00"), until)
            return holders[hour]

        speeds = pace.speeds(pace.read_log(now_epoch))                     # 표본 기록은 한 번만 읽는다
        rows = [self._account_row(r, at, log, who, speeds.get(r["name"])) for r in snapshot["rows"]]
        rows.sort(key=lambda r: (not r["active"], r["reset"] or dt.datetime.max))
        return {"at": at, "rows": rows}

    def _account_row(self, row, at, log, who, speed=None):
        reset = _reset_time(row["resets_at"])
        out = {"name": row["name"], "pct": row["weekly_pct"], "reset": reset, "active": row["active"], "usd": None,
               "top": [], "blind": False, "known": log[0][0] if log else None, "any": False,
               "passed": reset is not None and reset <= self.now, "eta": None, "proj": None}
        if reset is None or out["passed"]:
            return out
        start = reset - dt.timedelta(days=7)
        win = self.win(_hour_text(start), _hour_text(self.now + HOUR))
        mine = [c for c in win.cells if who(c.hour) == row["name"]]
        by_issue = collections.Counter()
        for cell in mine:
            iid = win.own[cell.sid].iid
            if iid and cell.usd:
                by_issue[iid] += cell.usd
        out.update(usd=_usd_of(mine), sum=uc.add(mine), top=by_issue.most_common(3), any=bool(mine),
                   blind=any(who(c.hour) is None for c in win.cells))
        pct = row["weekly_pct"]
        if pct is not None and pct < 100 and speed is not None:
            # 지금 속도(pace) — 표본이 짧아 못 재면 speed 가 없어 아래 평균으로 간다
            if speed.rate > 0:
                full = at + dt.timedelta(hours=(100 - pct) / speed.rate)
                if full < reset:
                    out["eta"] = full
                else:
                    out["proj"] = pct + speed.rate * (reset - at).total_seconds() / 3600
            else:
                out["proj"] = pct
            return out
        elapsed = (at - start).total_seconds() / 3600
        if pct is not None and elapsed >= 6 and 5 <= pct < 100:
            full = at + dt.timedelta(hours=(100 - pct) / (pct / elapsed))
            if full < reset:
                out["eta"] = full
            else:
                out["proj"] = pct / elapsed * 168
        return out

    def token_speed(self):
        """이 PC 의 최근 `pace.TOKEN_HOURS` 칸(마지막으로 센 칸까지)의 시간당 토큰·금액. 센 적이 없으면 None.
        마지막 칸은 센 때(`scanned_at`, 매시 :50)까지만 들었으니 그 시각까지의 시간으로 나눈다(판 1 리뷰 Minor ③)."""
        at = uc.scanned_at(self.usage)
        if not at:
            return None
        scanned = dt.datetime.fromisoformat(at)
        last = scanned.replace(minute=0, second=0, microsecond=0)
        first = last - (pace.TOKEN_HOURS - 1) * HOUR
        return pace.token_speed(uc.cells(self.usage, _hour_text(first), _hour_text(last + HOUR)), first, scanned)

    # ── 이슈 하나 ──

    def rounds(self, iid, win):
        """이 이슈의 세션(회차)마다 한 줄 — 번호는 이슈 장부의 차례(머지 수리도 한 차례를 쓴다), 금액은 `win` 기간 안의 것.

        키: n(번호, 장부에 없으면 0) · repair · title · pan("판 1/7" 또는 빈 글) · at · who · usd · main(주 세션 몫) ·
        subs(하위 에이전트 수, 합계만 남은 옛 회차는 몇이었는지 몰라 0) · ctx(가장 길었던 맥락 토큰) · blind(단가 모르는 칸이 있다). 오래된 순."""
        ledger = self.tracker.execute(
            "SELECT * FROM issue_session WHERE issue_id = ? AND bg_id <> '' ORDER BY created, id", (iid,)).fetchall()
        numbered = {}
        for number, row in enumerate(ledger, 1):
            numbered.setdefault(row["bg_id"][:8], (number, row))
        mine = (c for c in win.cells if win.own[c.sid].iid == iid)
        out = []
        for sid, cells in uc.by(mine, lambda c: c.sid).items():
            number, row = numbered.get(sid[:8], (0, None))
            pan, pan_count, title = _round_name(row["tmux"] if row else "")
            files = {c.file for c in cells if c.file}
            out.append({
                "n": number, "repair": win.own[sid].repair,
                "title": title, "pan": f"판 {pan}/{pan_count}" if pan else "",
                "at": row["created"] if row else min(c.hour for c in cells), "who": win.own[sid].who,
                "usd": _usd_of(cells), "main": _usd_of(c for c in cells if not c.agent),
                "subs": len({c.file for c in cells if c.agent and c.file}), "ctx": self._max_ctx(files),
                "blind": any(c.usd is None for c in cells)})
        return sorted(out, key=lambda r: (r["at"], r["n"]))

    def _max_ctx(self, files):
        if not files:
            return 0
        marks = ",".join("?" * len(files))
        found = self.usage.execute(
            f"SELECT max(max_ctx) FROM file WHERE agent = '' AND id IN ({marks})", sorted(files)).fetchone()[0]
        return found or 0

    def dear(self, iid, win, k=5):
        """비싼 하위 에이전트 — 파일 하나가 한 건이다. `([(금액, 역할, 모델, effort, 요청 수, 가장 긴 맥락)…], 전체 건수)`."""
        mine = (c for c in win.cells if c.agent and c.file and win.own[c.sid].iid == iid)
        found = []
        for file_id, cells in uc.by(mine, lambda c: c.file).items():
            split = uc.by(cells, lambda c: (c.family, c.effort))
            family, effort = max(split, key=lambda key: _usd_of(split[key]))
            longest = self.usage.execute("SELECT max_ctx FROM file WHERE id = ?", (file_id,)).fetchone()[0]
            found.append((_usd_of(cells), cells[0].role, family, effort, sum(c.n for c in cells), longest))
        return sorted(found, reverse=True)[:k], len(found)

    def chat(self, iid):
        """일반 대화의 번호면 그 이름, 이슈면 빈 글(이슈 #20544) — 화면은 대화를 `#번호` 가 아니라 이름으로 부른다."""
        row = tracker.get(self.tracker, iid)
        return (row["title"] or plainchat.NAME) if tracker.is_chat(row) else ""

    def state(self, iid):
        """이슈 상태 글자. 없는 번호면 빈 글."""
        row = tracker.get(self.tracker, iid)
        return row["state"] if row else ""

    # ── 설정과 모으기 ──

    def setting(self, key):
        """`(지금 값을 화면 글자로, 설정 이름)` — 저장값이 없으면 공장값."""
        spec = defaults.spec(key)
        value = str(defaults.get(self.tracker, key))
        names = {str(option): label for option, label in spec.options}
        return names.get(value, value), spec.label

    def scan_state(self):
        """모으기 상태 `{"at": 마지막으로 센 때(없으면 빈 글), "errors", "partial", "running"}`."""
        meta = {r["k"]: r["v"] for r in self.usage.execute("SELECT k, v FROM meta")}
        return {"at": meta.get("scanned_at", ""), "errors": int(meta.get("errors") or 0),
                "partial": meta.get("partial") == "1", "running": scan_running()}


_ROUND_NAME = re.compile(r"#\d+ (?:판?(\S+?)/(\d+) )?(?:(\d+)회 )?(.*)")


def _round_name(text):
    """세션 이름 `#2481 판1/7 2회 합치기` → (판 번호, 판 수, 제목). 판이 없으면 앞 둘이 None, 꼴이 아니면 모두 빈 값."""
    found = _ROUND_NAME.match(text or "")
    if not found:
        return None, None, ""
    return found[1], found[2], found[4]


def scan_running():
    """모으기가 도는 중인가 — 잠금 파일을 읽기로 열어 공유 잠금을 시도한다(도는 쪽의 배타 잠금과 부딪히면 도는 중).

    파일이 없으면 한 번도 안 돈 것이다. 파일을 만들지도 쓰지도 않는다."""
    try:
        handle = open(usagescan.lock_path(), "rb")
    except OSError:
        return False
    with handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
    return False


def _now():
    return dt.datetime.now(KST).replace(tzinfo=None)


def open_book(now=None):
    """읽기 한 벌을 연다. 한 번도 안 모았으면 None, 못 열면 `sqlite3.Error`(두 DB 모두 읽기 전용)."""
    uconn = usagescan.open_ro()
    if uconn is None:
        return None
    try:
        tconn = dash_collect.open_ro()
        tconn.row_factory = sqlite3.Row
    except sqlite3.Error:
        uconn.close()
        raise
    return Book(uconn, tconn, now or _now())
