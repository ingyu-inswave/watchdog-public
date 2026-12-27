"""계정 사용 속도 — 표본 기록을 읽어 잰다(이슈 #20511 판 1).

재는 것은 둘이다. ① 계정마다 주간 사용 %(과 5시간 창 %)가 시간당 몇 %p 오르는가 — 입력은 `acctroom.publish` 가 받을 때마다
덧붙이는 표본 기록(`config.ACCT_ROOM_LOG_PATH`, 줄마다 아홉 키)이고, 꼴 거르기는 `acctroom._clean_row` 한 벌로 한다.
② 사용량 칸(`usagecalc.Cell`)으로 잰 토큰·금액 속도.

창 규칙(코드 상수, 설정으로 빼지 않는다): 그 계정의 마지막 표본에 닻을 내리고, 3시간 이상 떨어진 점 가운데 3%p 이상 차이 나는
가장 가까운 점을 잡고, 없으면 12시간 안에서 가장 먼 점을 잡는다. %가 앞 표본보다 떨어졌으면 초기화로 보고 그 뒤 표본만 쓴다.
점이 둘보다 적거나 1시간이 안 되면 못 잰다(None).

판정(`judge`)은 스냅숏 행과 표본으로 자동 전환 풀의 남은 양·적정 속도·소진 예상을 내고
`STATES` 일곱 갈래 하나를 고른다 — 갈래의 차례가 판단 20 의 겹침 차례다.

판 2 부터 처리량 단계를 든다 — 이력 `config.PACE_LOG_PATH` 에 덧붙이고(자동 줄은 `tick`, 손 줄은 `choose`·`note_hand`) 손 단계는 설정 `launch.pace` 에 쓴다.
"""
import dataclasses
import datetime
import json
import os
import threading
import time

import acctroom
import config
import defaults
import tracker

HOUR = 3600
WIN_MIN_S = 3 * HOUR         # 창 최소 — 이만큼은 떨어진 점을 먼저 본다
WIN_MAX_S = 12 * HOUR        # 창 최대 — 이보다 먼 표본은 안 읽는다
MIN_RISE = 3                 # 최소 변화(%p)
MIN_SPAN_S = HOUR            # 이보다 짧은 간격으로는 속도를 안 잰다
SESSION_HOT = 90             # 5시간 창이 이 % 이상이면 뜨겁다
SESSION_S = 5 * HOUR
TOKEN_HOURS = 3              # 토큰 속도의 평균 시간
FULL = 100                   # 이 % 이상이면 다 썼다
STATES = ("none", "stale", "full", "measuring", "soon_session", "soon", "room")      # 판단 20 의 겹침 차례


@dataclasses.dataclass(frozen=True)
class Sample:
    at: int
    name: str
    weekly: int | None
    resets_at: str | None
    session: int | None
    session_resets_at: str | None
    active: bool
    error: bool
    no_auto: bool


@dataclasses.dataclass(frozen=True)
class Speed:
    rate: float          # %p/시
    since: int
    until: int
    rise: int
    after_reset: bool


@dataclasses.dataclass(frozen=True)
class TokenSpeed:
    tok: float           # 토큰/시
    usd: float | None    # 달러/시 — 아는 단가만 더한 값, 하나도 모르면 None
    at_least: bool       # 단가를 모르는 칸이 있어 usd 가 최소값이다
    first: datetime.datetime
    until: datetime.datetime


def _epoch(text):
    """ISO 글 → epoch 초. tz 없으면 지역 시각(`acctroom._reset_passed` 와 같은 읽기). 못 읽으면 None."""
    if not isinstance(text, str) or not text:
        return None
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return int(dt.timestamp())


def read_log(now):
    """표본 기록을 `at` 오래된 순으로 읽는다 — `now - WIN_MAX_S <= at <= now` 만. 파일이 없거나 깨진 줄은 건너뛴다.

    파일 순서를 믿지 않는다(어긋난 `at` 의 줄이 앞에 있을 수 있다) — 읽은 뒤 `at` 으로 직접 정렬한다."""
    out = []
    try:
        f = open(config.ACCT_ROOM_LOG_PATH, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        try:
            for line in f:
                try:
                    d = acctroom._clean_row(json.loads(line))
                except ValueError:
                    continue
                if d is None or d["at"] is None or not now - WIN_MAX_S <= d["at"] <= now:
                    continue
                out.append(Sample(at=d["at"], name=d["name"], weekly=d["weekly_pct"], resets_at=d["resets_at"],
                                  session=d["session_pct"], session_resets_at=d["session_resets_at"],
                                  active=d["active"], error=d["error"], no_auto=d["no_auto"]))
        except (OSError, UnicodeDecodeError):
            pass
    out.sort(key=lambda s: s.at)
    return out


def _after_reset(pts):
    """(at, pct) 오래된 순 → (마지막으로 %가 떨어진 뒤의 점들, 떨어진 적이 있나). 값 없는 점은 뺀다(D4)."""
    pts = [(a, p) for a, p in pts if p is not None]
    cut = 0
    for i in range(1, len(pts)):
        if pts[i][1] < pts[i - 1][1]:
            cut = i
    return pts[cut:], cut > 0


def slope(pts):
    """지금 속도 — 마지막 점에서 3시간 이상 떨어진 점 가운데 3%p 이상 차이 나는 가장 가까운 점, 없으면 12시간 안 가장 먼 점."""
    pts, after = _after_reset(pts)
    if len(pts) < 2:
        return None
    end_at, end_pct = pts[-1]
    pts = [x for x in pts if end_at - x[0] <= WIN_MAX_S]
    if len(pts) < 2 or end_at - pts[0][0] < MIN_SPAN_S:
        return None
    pick = pts[0]
    for at, pct in reversed(pts[:-1]):
        if end_at - at >= WIN_MIN_S and end_pct - pct >= MIN_RISE:
            pick = (at, pct)
            break
    rise = end_pct - pick[1]
    return Speed(rate=rise / ((end_at - pick[0]) / HOUR), since=pick[0], until=end_at, rise=rise, after_reset=after)


def ready_at(pts):
    """초기화 뒤 첫 표본 + 1시간 — 그때부터 속도를 잴 수 있다. 점이 없으면 None."""
    pts, _ = _after_reset(pts)
    return pts[0][0] + MIN_SPAN_S if pts else None


def points(samples, name, field="weekly", since=None):
    """한 계정의 (at, 값) 점들. `field` 는 "weekly"·"session". 값이 None 인 표본은 빼고, `since` 가 있으면 그 이후만."""
    return [(s.at, getattr(s, field)) for s in samples
            if s.name == name and getattr(s, field) is not None and (since is None or s.at >= since)]


def speeds(samples):
    """계정 이름 → 주간 사용 속도. 잴 수 있는 계정만."""
    out = {}
    for name in dict.fromkeys(s.name for s in samples):
        got = slope(points(samples, name))
        if got is not None:
            out[name] = got
    return out


def token_speed(cells, first, until):
    """칸들의 토큰·금액을 `first`~`until` 시간으로 나눠 평균 속도로. 칸이 없거나 시간이 0 이하면 None."""
    cells = list(cells)
    hours = (until - first).total_seconds() / HOUR
    if not cells or hours <= 0:
        return None
    tok = sum(sum(c.tok) for c in cells) / hours
    known = [c.usd for c in cells if c.usd is not None]
    usd = sum(known) / hours if known else None
    at_least = any(c.usd is None and any(c.tok) for c in cells)
    return TokenSpeed(tok=tok, usd=usd, at_least=at_least, first=first, until=until)


@dataclasses.dataclass(frozen=True)
class Session:
    pct: int                     # 5시간 창 사용 %(창이 지났으면 0)
    rate: float | None           # %p/시 — 못 재거나 창이 지났으면 None
    resets: int | None           # 창이 끝나는 때(epoch 초)
    eta: int | None              # 이 속도로 100% 에 닿는 때


@dataclasses.dataclass(frozen=True)
class Verdict:
    state: str
    at: int | None = None                        # 스냅숏을 적은 때
    stale_min: int | None = None
    switch: bool = False                         # 자동 전환이 켜져 있다
    pool: tuple[str, ...] = ()
    spent: tuple[str, ...] = ()
    active: str | None = None
    active_pct: int | None = None                # 초기화가 지났으면 0
    active_speed: Speed | None = None
    active_reset: int | None = None
    left: int | None = None                      # 풀 남은 %p 합
    rate: float | None = None                    # 풀 속도 합
    rates: tuple[tuple[str, float], ...] = ()    # 풀에서 0 보다 큰 속도, 큰 순
    fair: float | None = None                    # 써도 되는 속도(%p/시)
    deadline: int | None = None                  # 풀에서 가장 이른 앞으로의 초기화
    deadline_name: str | None = None
    ratio: float | None = None
    eta: int | None = None                       # 풀이 다 차는 때
    ready: int | None = None                     # 속도를 잴 수 있게 되는 때
    session: Session | None = None


def snapshot_ts():
    """계정 스냅숏을 적은 때(epoch 초). 없거나 못 읽으면 None."""
    try:
        with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
            ts = json.load(f).get("ts")
    except (OSError, ValueError, AttributeError):
        return None
    return ts if isinstance(ts, int) and not isinstance(ts, bool) else None


def _used(row, now):
    """주간 사용 % — 모르면 None, 초기화가 지났으면 0."""
    if row["weekly_pct"] is None:
        return None
    return 0 if acctroom._reset_passed(row["resets_at"], now) else row["weekly_pct"]


def _session(row, samples, now):
    """활성 계정의 5시간 창 — `(Session | None, 뜨겁다)`. 뜨겁다 = 90% 이상이고 창이 끝나기 전에 다 찬다."""
    if row["session_pct"] is None:
        return None, False
    sres = _epoch(row["session_resets_at"])
    passed = acctroom._reset_passed(row["session_resets_at"], now)
    if passed:
        return Session(pct=0, rate=None, resets=sres, eta=None), False
    got = slope(points(samples, row["name"], "session", since=sres - SESSION_S if sres else None))
    rate = got.rate if got else None
    pct = row["session_pct"]
    eta = now + int((100 - pct) / rate * HOUR) if rate else None
    hot = pct >= SESSION_HOT and eta is not None and sres is not None and eta < sres
    return Session(pct=pct, rate=rate, resets=sres, eta=eta), hot


def judge(room, samples, now, *, ts):
    """스냅숏 `room`(`acctroom.rows`)과 표본으로 판정 하나. 읽기만 한다.

    풀 = 활성 계정 + (자동 전환이 켜져 있으면) `pick_next` 가 뽑을 수 있는 다른 계정. 적정 속도 = 풀 남은 양 / 풀에서 가장 이른
    초기화까지 남은 시간. 초기화가 이미 지난 행은 쓴 양 0 으로 세고 속도도 안 쓴다(스냅숏이 옛 값을 들고 있다)."""
    rows = room["rows"] if room else None
    if not rows:
        if ts is not None and now - ts > acctroom.STALE_S:
            return Verdict("stale", at=ts, stale_min=int((now - ts) // 60))
        return Verdict("none")
    switch = room["switch_pct"] > 0
    act = next((r for r in rows if r["active"]), None)
    if act is None:
        known = [r for r in rows if _used(r, now) is not None]
        act = min(known, key=lambda r: _used(r, now)) if known else None
    if act is None:
        return Verdict("measuring", at=ts, switch=switch)
    name = act["name"]
    session, hot = _session(act, samples, now)     # 주간 % 를 몰라도 5시간 창은 싣는다(판 1 리뷰 Minor ②)
    pool = [r for r in rows if r is act or (switch and not r["error"] and not r["no_auto"] and _used(r, now) is not None)]
    base = dict(at=ts, switch=switch, pool=tuple(r["name"] for r in pool), active=name, active_pct=_used(act, now),
                active_reset=_epoch(act["resets_at"]), session=session)
    if base["active_pct"] is None:
        return Verdict("measuring", **base)
    spent = tuple(r["name"] for r in pool if (_used(r, now) or 0) >= FULL)
    future = [(e, r["name"]) for r in pool if (e := _epoch(r["resets_at"])) is not None and e > now]
    deadline, deadline_name = min(future, key=lambda x: x[0]) if future else (None, None)
    base.update(spent=spent, deadline=deadline, deadline_name=deadline_name)
    left = sum(FULL - _used(r, now) for r in pool if _used(r, now) is not None)
    sp = {n: s for n, s in speeds(samples).items()
          if not any(r["name"] == n and acctroom._reset_passed(r["resets_at"], now) for r in rows)}
    base.update(left=left, active_speed=sp.get(name))
    if len(spent) == len(pool):
        return Verdict("full", **base)
    if name not in sp:
        ready = ready_at(points(samples, name))
        return Verdict("measuring", ready=ready if ready is not None and ready > now else None, **base)
    rate = sum(sp[r["name"]].rate for r in pool if r["name"] in sp)
    rates = tuple(sorted(((r["name"], sp[r["name"]].rate) for r in pool if r["name"] in sp and sp[r["name"]].rate > 0), key=lambda x: -x[1]))
    base.update(rate=rate, rates=rates)
    if deadline is None:
        return Verdict("measuring", **base)
    fair = left / ((deadline - now) / HOUR)
    ratio = rate / fair
    eta = now + int(left / rate * HOUR) if rate > 0 else None
    state = "soon_session" if hot else "soon" if ratio >= 1.0 else "room"
    return Verdict(state, fair=fair, ratio=ratio, eta=eta, **base)


def verdict(now=None):
    """지금의 판정 — 스냅숏과 표본 기록을 읽어 `judge` 한다."""
    now = time.time() if now is None else now
    return judge(acctroom.rows(now=now), read_log(now), now, ts=snapshot_ts())


def limit_line(now=None):
    """한도 화면 맨 위 처리량 한 줄 — 개인 플러그인과의 함수 계약. HTML 한 덩이(자기 `<style>`·판·스크립트 포함) 또는 빈 글.
    스냅숏이 없으면 빈 글이다(계정 화면이 곧 받는 곳이라 「받는 곳이 없다」는 틀린 말, 판 1 D10). 판 2 — 단계 글과 판(판단 23·32·34·42)."""
    import usage_page            # usage_page 가 pace 를 import 한다 — 순환을 피해 함수 안에서
    now = time.time() if now is None else now
    v = verdict(now=now)
    if v.state == "none":
        return ""
    conn = tracker.connect()
    try:
        return usage_page.pace_line(v, usage_page.uw._naive_kst(now), conn)
    finally:
        conn.close()


# ── 처리량 단계(이슈 #20511 판 2, 설계 3절) ─────────────────────────────

LEVELS = ("stop", "low", "mid", "high")                 # 차례가 곧 크기 — 오르내림은 이 차례로 잰다
SETTINGS = ("auto",) + LEVELS                            # `launch.pace` 저장 값(판단 39)
NAMES = {"auto": "자동", "stop": "멈춤", "low": "낮음", "mid": "보통", "high": "높음"}
HIGH_CEIL = 6                # 높음을 사람이 안 정했을 때의 천장 — 기준의 두 배라도 이보다 크게 늘리지 않는다. 사람이 정하는 수의 끝은 `defaults.LEVEL_CAP_MAX`
HOLD_MIN = 30                # 자동이 올리는 쪽은 앞 변경에서 이만큼(분) 지나야 — 내리는 쪽은 바로
ROOM_MIN = 30                # 자동 높임은 풀 남은 양이 이 %p 이상일 때만
FULL_RATIO = 1.0             # r 이 이 값 이상이면 초기화 전에 다 찬다
KEEP_DAYS = acctroom.KEEP_DAYS       # 이력도 표본과 같은 8일(decisions.md 머리 결정)
KINDS = {"queue": "launch.queue_cap", "spawn": "launch.spawn_cap"}
PICK_KEYS = {"queue": {"low": "launch.queue_low", "high": "launch.queue_high"},      # 단계마다 사람이 정한 수(이슈 #20610)
             "spawn": {"low": "launch.spawn_low", "high": "launch.spawn_high"}}
UNLIMITED = 10 ** 6          # 「무제한」의 상한 값 — 셈과 견줌이 그대로 서는 큰 수다. 화면에는 `count` 로 적는다
OPEN_MEM_MIN = 0.15          # 무제한의 안전 막이 — 쓸 수 있는 메모리가 이 비율 밑이면 정한 수로 돌아온다(설계 9절)
OPEN_TICK_MAX = 4            # 무제한의 tick 몫 — 방금 뜬 세션은 아직 메모리를 안 쥐어 위 막이에 안 잡힌다. 한 tick 은 이만큼만 더 띄우고 다음 tick 이 다시 잰다
HAND_WHY = "손으로 골랐다"
UNDO_WHY = "되돌림"
SETTINGS_WHY = "설정 화면에서 골랐다"
NO_AUTO_YET = "아직 바꾼 적이 없어 설정 기준값 그대로다"
ROOM_TEXT = {0.3: "30%", 0.5: "절반", 0.7: "70%"}
# 「이 화면」 칸(판단 42) — `ui.page(acts=…)` 의 (열쇠, 이름, 아이콘, 대상) 한 줄, 대상은 본문 `[data-pact="pace"]`(폰 카드 줄).
# 아이콘 열은 문자열이라 `icon_scan._constant_icons` 가 이 표를 더한다.
LIMIT_ACTS = (("pace", "처리량 단계", "speed", "pace"),)


@dataclasses.dataclass(frozen=True)
class Change:
    at: int
    by: str              # "auto" | "hand"
    frm: str             # 앞에 돌던 단계(LEVELS)
    to: str              # 새로 도는 단계(LEVELS)
    frm_set: str         # 앞 설정 값(SETTINGS)
    to_set: str          # 새 설정 값(SETTINGS) — 자동 줄은 둘 다 "auto"
    why: str
    auto_why: str = ""   # 손으로 「자동」을 고른 줄에만 — 그때 자동이 고른 까닭(D1·D4)


def _dump(c):
    d = {"at": c.at, "by": c.by, "from": c.frm, "to": c.to, "from_set": c.frm_set, "set": c.to_set, "why": c.why}
    if c.auto_why:
        d["auto_why"] = c.auto_why
    return json.dumps(d, ensure_ascii=False) + "\n"


def read_changes():
    """처리량 단계 이력 — 오래된 순(같은 시각은 파일 차례). 파일이 없거나 깨진 줄·모르는 값은 건너뛴다."""
    out = []
    try:
        f = open(config.PACE_LOG_PATH, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        try:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                at = d.get("at")
                if (not isinstance(at, int) or isinstance(at, bool) or d.get("by") not in ("auto", "hand")
                        or d.get("from") not in LEVELS or d.get("to") not in LEVELS
                        or d.get("from_set") not in SETTINGS or d.get("set") not in SETTINGS):
                    continue
                why = d.get("why") if isinstance(d.get("why"), str) else ""
                aw = d.get("auto_why") if isinstance(d.get("auto_why"), str) else ""
                out.append(Change(at, d["by"], d["from"], d["to"], d["from_set"], d["set"], why, aw))
        except (OSError, UnicodeDecodeError):
            pass
    out.sort(key=lambda c: c.at)
    return out


def _append(c, *, now):
    """이력에 한 줄 덧붙인다. `KEEP_DAYS` 넘은 줄이 있으면 남길 줄 + 새 줄을 임시 파일에 써 `os.replace` 한다 — 걷기는 덧붙일 때만이라
    가장 새 줄은 늘 남는다(D2). 쓰기 실패는 `OSError` 로 올린다(부르는 쪽이 정한다)."""
    path = config.PACE_LOG_PATH
    cutoff = now - KEEP_DAYS * 86400
    old = read_changes()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if any(x.at < cutoff for x in old):
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"     # 한 콘솔의 두 스레드가 같은 임시 파일을 쓰지 않게
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("".join(_dump(x) for x in old if x.at >= cutoff) + _dump(c))
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return
    with open(path, "ab+") as f:           # `acctroom._record_switch` 와 같은 바이트 방식 — 줄바꿈 없이 끊긴 끝에 이어 붙이지 않는다
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write(_dump(c).encode("utf-8"))


def setting(conn):
    """설정 `launch.pace` — auto 또는 손 단계."""
    return defaults.get(conn, "launch.pace")


def auto_level(changes):
    """자동이 고른 단계 — 마지막 줄의 새 설정이 자동이면 그 줄의 새 단계, 아니면(줄 없음·손 단계 뒤) 보통(D2)."""
    return changes[-1].to if changes and changes[-1].to_set == "auto" else "mid"


def level(conn, changes=None):
    """지금 도는 단계 — 손 단계면 그것, 자동이면 이력의 자동 단계."""
    s = setting(conn)
    return s if s != "auto" else auto_level(read_changes() if changes is None else changes)


def mem_tight(pc=""):
    """`pc`(빈 글이면 이 PC, 아니면 그 PC 의 마지막 표본)에 쓸 수 있는 메모리가 `OPEN_MEM_MIN` 밑인가 — 못 읽으면 모자란 것으로 본다(무제한은 메모리를 볼 수 있을 때만 연다)."""
    if pc:
        import pcs              # 함수 안 — 다른 PC 를 볼 때만 쓴다
        return sample_tight(next((p.get("sample") for p in (pcs.read_state() or {}).get("pcs") or () if p.get("name") == pc), None))
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            kv = dict(line.split(":", 1) for line in f if ":" in line)
        return int(kv["MemAvailable"].split()[0]) < OPEN_MEM_MIN * int(kv["MemTotal"].split()[0])
    except (OSError, ValueError, KeyError, IndexError):
        return True


def sample_tight(sample):
    """PC 의 표본(`pcs.normalize`)으로 본 `mem_tight` — 못 쟀으면 모자란 것으로 본다."""
    left = (sample or {}).get("mem_avail_pct")
    return not isinstance(left, (int, float)) or left < OPEN_MEM_MIN * 100


def _all_tight(conn):
    """세션이 뜰 수 있는 PC 가 모두 메모리가 모자란가 — 이 PC 가 넉넉하면 더 안 본다."""
    if not mem_tight():
        return False
    import sessguard            # 함수 안 — sessguard 가 싣는 모듈이 많다. 이 PC 의 메모리가 모자랄 때만 쓴다
    try:
        if not sessguard.has_far():
            return True
    except sessguard.RegistryError:
        return True
    import pcpick
    return not pcpick.roomy(conn)


def opened(conn, kind):
    """높음에서 이 갈래의 수 제한을 풀어 두었나(설정 `launch.high_open`) — 메모리는 안 본다."""
    return defaults.get(conn, "launch.high_open") in (kind, "both")


def typed(conn, kind):
    """사람이 적은 단계별 수 `{단계: 수}` — 안 정한 단계(0)는 빠진다(이슈 #20610). 무제한은 안 본다."""
    got = {lv: defaults.get(conn, key) for lv, key in PICK_KEYS[kind].items()}
    return {lv: v for lv, v in got.items() if v > 0}


def picks(conn, kind):
    """단계마다 실제로 쓰는 수 — `typed` 에, 높음을 무제한으로 풀었고 메모리가 넉넉한 PC 가 있으면 높음은 `UNLIMITED` 다. `kind` 는 `KINDS` 의 열쇠.
    부를 때마다 메모리를 다시 읽는다. 여럿을 잇따라 띄우는 tick 은 건마다 `tick_cap` 으로 다시 물어야 도중에 막힌다."""
    out = typed(conn, kind)
    if opened(conn, kind) and not _all_tight(conn):
        out["high"] = UNLIMITED
    return out


def count(n, unit=""):
    """동시 수를 화면 글로 — 무제한이면 「무제한」, 아니면 수와 단위."""
    return "무제한" if n >= UNLIMITED else f"{n}{unit}"


def scale(lv, base, picked=None):
    """단계 → 동시 상한(설계 3.1·9절). 기준 0(자동 발사 끔)은 어느 단계에서도 0. `picked` 는 `picks` — 사람이 정한 수가 있으면 그 수이되,
    낮음은 기준보다 크지 않고 높음은 기준보다 작지 않다(낮음 ≤ 보통 ≤ 높음이 늘 선다)."""
    if base <= 0 or lv == "stop":
        return 0
    n = (picked or {}).get(lv)
    if n is not None:
        return min(n, base) if lv == "low" else max(n, base)
    if lv == "low":
        return (base + 1) // 2
    if lv == "high":
        return max(base, min(2 * base, HIGH_CEIL))
    return base


def cap(conn, kind, base=None, human=False, lv=None):
    """동시 상한 — `kind` 는 "queue"(승인 대기열)·"spawn"(바로 띄우기), `base` 를 안 주면 그 설정 값(D9). `lv` 는 이미 읽은 단계(안 주면 읽는다).
    사람 손 길(`human` — 조수가 부탁받은 일)은 기준값 밑으로 내려가지 않고, 단계가 기준값보다 높으면 그 값을
    받는다(설계 3.1) — 높음에서 사람 손이 기계 길보다 좁으면 사람이 「자리 없음」을 받은 이슈를 다음 tick 이 띄운다(최종 리뷰 I1)."""
    if base is None:
        base = defaults.get(conn, KINDS[kind])
    got = scale(level(conn) if lv is None else lv, base, picks(conn, kind))
    return max(base, got) if human else got


def tick_cap(conn, kind, live, human=False):
    """tick 이 여럿을 잇따라 띄울 때의 상한 — 건마다 다시 부른다. `live` 는 tick 을 시작할 때 센 산 세션 수다(띄울 때마다 늘리지 않는다).
    무제한이면 `live + OPEN_TICK_MAX` 까지다. 다만 무제한이 아닐 때의 수보다 좁아지지는 않는다(푼 쪽이 더 느리면 안 된다)."""
    got = cap(conn, kind, human=human)
    if got < UNLIMITED:
        return got
    return max(scale("high", defaults.get(conn, KINDS[kind]), typed(conn, kind)), live + OPEN_TICK_MAX)


def want(v, room):
    """자동 판정(설계 3.2 표, 위에서부터 먼저 맞는 것) — `(단계, 까닭 한 줄)`. `room` 은 `launch.pace_room`(0.3·0.5·0.7).
    「멈춤」은 고르지 않는다 — 다 찬 계정은 `launch.acct_floor` 브레이크가 막는다."""
    if v.state == "none":
        return "mid", "계정 사용률을 받는 곳이 없어 보통으로 둔다"
    if v.state == "stale":
        return "mid", f"계정 사용률을 {v.stale_min}분째 못 받아 보통으로 둔다"
    if v.state == "measuring":
        return "mid", "속도를 아직 못 재 보통으로 둔다"
    if v.state == "full":
        return "low", "자동 전환 계정이 모두 다 찼다"
    if v.state == "soon_session":
        return "low", f"5시간 창이 {v.session.pct}%이고 창이 끝나기 전에 찬다"
    if v.ratio >= FULL_RATIO:
        return "low", "지금 속도면 풀리기 전에 다 찬다"
    if v.ratio <= room and v.left >= ROOM_MIN:
        return "high", f"지금 속도가 써도 되는 속도의 {ROOM_TEXT.get(room, f'{room:.0%}')} 이하이고, 남은 양이 {v.left}%다"
    return "mid", "다 차지도 넉넉하지도 않다"


def _room(conn):
    return float(defaults.get(conn, "launch.pace_room"))


def tick(conn, now):
    """10분 배치 tick 의 자동 판정(설계 3.2) — 설정이 자동일 때만. 바뀌면 자동 줄 하나를 덧붙이고 그 `Change`, 아니면 None.
    내려가는 쪽은 바로, 오르는 쪽은 이력의 마지막 줄(자동·손)에서 `HOLD_MIN` 분이 지나야 바꾼다(D3)."""
    if setting(conn) != "auto":
        return None
    changes = read_changes()
    cur = auto_level(changes)
    to, why = want(verdict(now=now), _room(conn))
    if to == cur:
        return None
    if LEVELS.index(to) > LEVELS.index(cur) and changes and now - changes[-1].at < HOLD_MIN * 60:
        return None
    c = Change(int(now), "auto", cur, to, "auto", "auto", why)
    _append(c, now=now)
    return c


def note_hand(conn, old, value, *, now, why=HAND_WHY):
    """설정이 `old` 에서 `value` 로 바뀐 것을 손 줄로 남긴다(설정은 부르는 쪽이 이미 썼다 — 설정 카드 저장, D6). 같으면 None.
    자동을 골랐으면 새 단계는 그 자리 판정이다(D4). 이력을 못 써도 설정은 섰다 — 쓰기 실패는 삼킨다."""
    if value == old:
        return None
    changes = read_changes()
    frm = old if old != "auto" else auto_level(changes)
    aw = ""
    if value == "auto":
        to, aw = want(verdict(now=now), _room(conn))
    else:
        to = value
    c = Change(int(now), "hand", frm, to, old, value, why, aw)
    try:
        _append(c, now=now)
    except OSError:
        pass
    return c


def choose(conn, value, *, now, why=HAND_WHY):
    """사람이 단계를 고른다(설계 3.3) — 설정 `launch.pace` 를 쓰고 손 줄을 바로 남긴다. 같은 값이면 아무것도 안 하고 None.
    팀이 잠근 칸이면 `defaults.Locked` 를 올린다(설정도 손 줄도 안 바뀐다) — 부르는 화면이 「팀이 잠갔다」를 보인다."""
    if value not in SETTINGS:
        raise ValueError(f"처리량 단계 값이 아니다: {value!r}")
    old = setting(conn)
    if value == old:
        return None
    defaults.put(conn, "launch.pace", value)
    return note_hand(conn, old, value, now=now, why=why)


@dataclasses.dataclass(frozen=True)
class Current:
    setting: str                 # auto 또는 손 단계
    level: str                   # 지금 도는 단계
    why: str                     # 자동이면 자동이 고른 까닭, 손이면 ""
    since: int | None            # 손이면 그 손 줄의 시각(없으면 None)
    queue: int                   # 지금 자동 발사 동시 상한
    spawn: int                   # 지금 바로 띄우기 동시 상한
    queue_base: int
    spawn_base: int
    changes: tuple[Change, ...]  # 최근 KEEP_DAYS 일, 새 것부터
    locked: bool = False         # 팀이 `launch.pace` 를 잠갔다(이슈 #20575) — 단계 단추가 꺼지고 설정 링크가 선다
    queue_picks: dict = dataclasses.field(default_factory=dict)      # 사람이 정한 단계별 수(`picks`) — 화면이 다른 단계의 수도 말한다
    spawn_picks: dict = dataclasses.field(default_factory=dict)
    open_held: bool = False      # 높음을 무제한으로 풀었는데 메모리가 모자라 정한 수로 돈다

    def caps(self, lv):
        """단계 `lv` 의 `(자동 발사, 바로 띄우기)` 동시 수 — 실제 상한(`cap`)과 같은 셈이다."""
        return scale(lv, self.queue_base, self.queue_picks), scale(lv, self.spawn_base, self.spawn_picks)


def current(conn, now):
    """화면이 보이는 지금 값 한 벌(판단 10·21·26·32·37)."""
    changes = read_changes()
    s = setting(conn)
    last = changes[-1] if changes else None
    if s == "auto":
        lv = auto_level(changes)
        if last is not None and last.to_set == "auto":
            why = last.why if last.by == "auto" else (last.auto_why or NO_AUTO_YET)
        else:
            why = NO_AUTO_YET
        since = None
    else:
        lv, why = s, ""
        hand = next((c for c in reversed(changes) if c.by == "hand" and c.to_set == s), None)
        since = hand.at if hand else None
    qb, sb = defaults.get(conn, "launch.queue_cap"), defaults.get(conn, "launch.spawn_cap")
    recent = tuple(c for c in reversed(changes) if c.at >= now - KEEP_DAYS * 86400)
    qp, sp = picks(conn, "queue"), picks(conn, "spawn")
    return Current(s, lv, why, since, scale(lv, qb, qp), scale(lv, sb, sp), qb, sb, recent, defaults.is_locked(conn, "launch.pace"),
                   queue_picks=qp, spawn_picks=sp,
                   open_held=any(opened(conn, k) and p.get("high") != UNLIMITED for k, p in (("queue", qp), ("spawn", sp))))
