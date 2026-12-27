"""계정 한도·로그인 끊김으로 선 세션의 판정 하나(이슈 #20290, 매트릭스 `specs/2026-12-12-20290-limit-realign.md`).

이슈 목록 구획·세션 목록 줄·대화 지금 줄·폰 알림 거르기·알림 카드가 이 판정 하나를 같이 읽는다. 가르는 한 줄:
**관제소 몫(`console`) = `limitwake.run` 이 사람 손 없이 깨울 수 있는 행, 사람 몫(`human`) = 그 밖 전부.**
관제소 몫과 사람 몫은 `claude.autoswitch` 가 아니라 깨우기 설정(`launch.limit_wake`)으로 가르고, 깨울 시각은 활성 계정이
정한다(세션은 이 머신 로그인을 따라간다). 로그인 끊김(`why == "login"`)은 시각이 없고 계정이 바뀌어야 깨운다(설계서 4.3).

`case` 는 순수하다 — 파일도 DB 도 안 읽고 던지지 않는다(스냅숏이 없거나 낡으면 사람 몫 「풀릴 때 모름」). 설정·스냅숏·상태 파일을
읽어 `case` 를 부르는 것은 `of_row` 다. 핵심 모듈이라 개인 플러그인을 import 하지 않는다.
"""
import datetime
import re
import time
from typing import NamedTuple, Optional

import acctroom
import config
import defaults
import limitwake

MARGIN = 5                         # 「성한 계정」 — 두 창 모두 기준 −5%p 이하(#20275 5.4)
SOON = "10분 안에 관제소가 깨운다"
_SEND = "지금 보내는 글은 계정 여유가 생기면 보낸다"


class Case(NamedTuple):
    owner: str                     # "console"(관제소가 깨운다) · "human"(사람 몫)
    why: str                       # "limit"(계정 한도) · "login"(로그인 끊김)
    wake_at: Optional[float]       # 깨울 때(epoch 초). 사람 몫이면 활성 계정이 풀리는 때(아는 때만). 모르거나 「곧」이면 None
    soon: bool                     # 다음 깨우기 tick 에 깨운다(「곧 깨움」)
    reason: str                    # auto·off·no_switch·cap·failed·marked·interactive·unknown — 그 몫인 까닭
    tail: str                      # 행 꼬리 글
    head: str                      # 구획 머리 꼬리 글(「<n> · 」 뒤). 사람 몫은 ""
    now_text: str                  # 대화 지금 줄 글(계정 화면 링크는 붙이는 쪽 몫)


# ---- 글 도우미 -----------------------------------------------------------------

def when_text(epoch, now):
    """깨울 때 글 — 오늘 「00:00」, 내일 「내일 00:00」, 그 뒤 「12-13 15:00」(시안 판단 24)."""
    t = datetime.datetime.fromtimestamp(epoch)
    day = (t.date() - datetime.datetime.fromtimestamp(now).date()).days
    hm = t.strftime("%H:%M")
    if day <= 0:
        return hm
    return f"내일 {hm}" if day == 1 else f"{t.strftime('%m-%d')} {hm}"


def _josa(word, a, b):
    """이름 뒤 조사 — 받침이 있으면 `a`, 없으면 `b`. 끝이 영문·숫자면 소리로 가르고 한 칸 띈다(`repo_state.josa` 와 같은 규칙,
    그쪽은 무거워서 여기 따로 둔다). 「로」는 ㄹ 받침 뒤에도 그대로다."""
    c, ro = re.sub(r"(?<=[lmn])e$", "", word.lower())[-1:] or " ", b == "로"
    if "가" <= c <= "힣":
        tail = (ord(c) - 0xAC00) % 28
        return word + (b if not tail or ro and tail == 8 else a)
    return f"{word} " + (a if c in ("mn036" if ro else "lmnr013678") else b)


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# 구획 머리 덧말 — 한도 카드 제목(`limitcard._wait_title`)이 이 글로 가른다
ALL_LIMITED = "모든 계정 한도"
AUTO_LIMITED = "자동 전환 계정 모두 한도"      # 자동 전환에서 뺀 계정에는 여유가 있다(이슈 #20486)

# 재설정 글 두 꼴(transcript.py 「LIMIT_RE」 주석) — 「7:20pm (Asia/Seoul)」·「Oct 5, 2pm (Asia/Seoul)」
_RESETS_RE = re.compile(r"^(?:(?P<mon>[A-Z][a-z]{2}) (?P<day>\d{1,2}), )?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?"
                        r"(?P<ap>am|pm)(?: \((?P<tz>[^)]+)\))?$")


def resets_epoch(text, base):
    """한도 글의 재설정 글 → 풀리는 때(epoch 초). `base`(한도 줄 시각, 모르면 지금) 뒤 처음 오는 그 시각이다. 못 읽으면 None."""
    m = _RESETS_RE.match((text or "").strip())
    if not m or base is None:
        return None
    try:
        import zoneinfo
        try:
            tz = zoneinfo.ZoneInfo(m["tz"]) if m["tz"] else None
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            tz = None
        tz = tz or datetime.datetime.now().astimezone().tzinfo
        hour = int(m["h"]) % 12 + (12 if m["ap"] == "pm" else 0)
        b = datetime.datetime.fromtimestamp(base, tz)
        if m["mon"]:
            if m["mon"] not in _MONTHS:
                return None
            t = datetime.datetime(b.year, _MONTHS.index(m["mon"]) + 1, int(m["day"]), hour, int(m["m"] or 0), tzinfo=tz)
            if t < b - datetime.timedelta(days=1):
                t = t.replace(year=b.year + 1)
        else:
            t = b.replace(hour=hour, minute=int(m["m"] or 0), second=0, microsecond=0)
            if t <= b:
                t += datetime.timedelta(days=1)
        return t.timestamp()
    except (ValueError, OverflowError):
        return None


# ---- 스냅숏 읽기 ---------------------------------------------------------------

def _epoch(iso):
    """스냅숏 시각 글 → epoch 초. 못 읽으면 None(tz 없으면 지역 시각, `acctroom._reset_passed` 와 같다)."""
    if not iso:
        return None
    try:
        dt = datetime.datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    return (dt.astimezone() if dt.tzinfo is None else dt).timestamp()


def _used(pct, resets_at, now):
    """그 창의 쓴 % — 초기화가 지났으면 0, 모르면 None."""
    if pct is None:
        return None
    return 0 if acctroom._reset_passed(resets_at, now) else pct


def _windows(row, now):
    return ((_used(row.get("weekly_pct"), row.get("resets_at"), now), row.get("resets_at"), True),
            (_used(row.get("session_pct"), row.get("session_resets_at"), now), row.get("session_resets_at"), False))


def _has_room(row, thr, now):
    """활성 계정이 깨울 만한가 — `limitwake.has_room` 과 같은 판정(주간 모르면 거짓, 5시간 모르면 주간만)."""
    weekly, session = _windows(row, now)[0][0], _windows(row, now)[1][0]
    return limitwake.has_room({"weekly": weekly, "session": session}, thr)


def _healthy(row, thr, now):
    """바꿀 성한 계정인가(#20275 5.4) — 오류·재로그인 표시가 없고 두 창 모두 기준 −5%p 이하(5시간을 모르면 주간만)."""
    if row.get("error") or thr <= 0:
        return False
    weekly, session = _windows(row, now)[0][0], _windows(row, now)[1][0]
    lim = thr - MARGIN
    return weekly is not None and weekly <= lim and (session is None or session <= lim)


def _free_at(row, over, now):
    """그 계정이 풀리는 때 — 쓴 %가 `over` 를 넘는 창(주간은 %를 몰라도) 가운데 늦은 초기화. 모르면 None."""
    times = []
    for used, resets_at, weekly in _windows(row, now):
        if used is None and not weekly:
            continue
        if used is None or used > over:
            t = _epoch(resets_at)
            if t is None:
                return None
            times.append(t)
    return max(times) if times else None


def _tries(state, sid, now):
    """오늘 이 세션을 깨운 시도 `(수, 셋 다 실패인가, 마지막이 실패인가)` — 상한 셈은 `limitwake.pick` 과 같다(상한 표지 줄도 센다)."""
    today = limitwake._day(now)
    mine = [w for w in (state or {}).get("woken") or [] if w.get("sid") == sid and limitwake._day(w["at"]) == today]
    real = [w for w in mine if not w.get("cap")]
    return len(mine), bool(real) and all(w.get("ok") is False for w in real), bool(real) and real[-1].get("ok") is False


# ---- 판정 ----------------------------------------------------------------------

def _human(why, reason, tail, now_text, wake_at=None):
    return Case("human", why, wake_at, False, reason, tail, "", now_text)


def case(*, why, hit_at, resets_text, window, acct, mode, state, sid, marked=False, interactive=False, floor=0, now, pc=""):
    """세션 하나의 판정 — 순수. `why`: `"limit"`·`"login"`. `hit_at`: 한도·끊김 줄 시각(epoch 초, 모르면 None).
    `resets_text`: 한도 글의 재설정 글(그대로, 없으면 ""). `window`: `"session"`·`"weekly"`(모르면 ""). `acct`: `acctroom.rows()`
    값(없음·낡음이면 None). `mode`: `launch.limit_wake`. `state`: `limitwake.load_state` 값. `marked`: 관제소가 일부러 안 깨우는
    세션(잡 표지 `limit_wake: False`·배치 깨우기 끔). `interactive`: 사람 터미널 세션. `floor`: `launch.acct_floor`(자동 전환이 꺼진
    때의 깨우기 기준). `now`: epoch 초. `pc`: 세션이 있는 작업자, 관제소 PC 면 빈 글(`acct` 도 그 PC 의 것이다)."""
    login = why == "login"
    why = "login" if login else "limit"
    rows = (acct or {}).get("rows") or []
    act = next((r for r in rows if r.get("active")), None)
    actname = act["name"] if act else ""
    win = {"weekly": "이번 주 한도", "session": "5시간 한도"}.get(window, "한도")
    lead = f"{actname} {win}" if actname else win
    switched_at = (acct or {}).get("switched_at") or 0
    thr = limitwake.threshold({"switch_pct": (acct or {}).get("switch_pct") or 0}, floor)
    n_tries, all_failed, last_failed = _tries(state, sid, now)
    capped = n_tries >= limitwake.DAILY_WAKE_CAP
    old = hit_at is not None and now - hit_at > limitwake.MAX_AGE_S
    off = mode == "off" or (not login and thr <= 0)
    pre = "로그인 끊김" if login else "계정 한도"

    # 활성 계정이 풀리는 때 — 스냅숏이 비면 한도 글의 재설정 글(아직 로그인이 안 바뀐 때만 그 계정의 글이다)
    act_t = _free_at(act, thr - 1, now) if act else None
    if act_t is None and not login and hit_at is not None and switched_at <= hit_at:
        t = resets_epoch(resets_text, hit_at)
        act_t = t if t is not None and t > now else None

    def human_with_time(reason, why_clause):
        """사람 몫 — 꼬리는 「계정 한도 · 00:00 풀림」(때를 모르면 「풀릴 때 모름」), 지금 줄은 `why_clause` 를 단다."""
        if act_t is None:
            return _human(why, reason, f"{pre} · 풀릴 때 모름", f"{lead} — {why_clause}")
        w = when_text(act_t, now)
        return _human(why, reason, f"{pre} · {w} 풀림", f"{lead}, {w} 풀림 — {why_clause}", act_t)

    # ---- 로그인 끊김(설계서 4.3, 행렬 16~19) ----
    if login:
        tail = f"{pre} · 자동으로 안 깨움"
        if interactive:                  # 사람 터미널 세션이 표지보다 먼저다 — 카드가 세지 않는다(행렬 13번)
            return _human(why, "interactive", tail, "로그인이 끊겨 섰다 — 터미널에서 직접 연 세션이라 관제소가 깨우지 않는다. 계정을 바꾸고 보낸다")
        if marked or old:
            return _human(why, "marked", tail, "로그인이 끊겨 섰다 — 이 세션은 관제소가 자동으로 깨우지 않는다. 계정을 바꾸고 대화에서 보낸다")
        if off:
            return _human(why, "off", tail, "로그인이 끊겨 섰다 — 자동 깨우기가 꺼져 있다. 계정을 바꾸고 대화에서 보낸다")
        if capped:
            tail = f"{pre} · " + ("깨우기 3번 실패" if all_failed else f"오늘 {limitwake.DAILY_WAKE_CAP}번 깨움")
            return _human(why, "cap", tail, "로그인이 끊겨 섰다 — 관제소가 오늘 3번 깨웠지만 다시 섰다. 계정을 확인하고 보내면 이어 간다")
        if act is None:
            return _human(why, "unknown", tail, "로그인이 끊겨 섰다 — 계정 상태를 읽지 못해 관제소가 깨우지 못한다. 계정을 바꾸고 대화에서 보낸다")
        if hit_at is not None and switched_at > hit_at and not act.get("error"):
            return Case("console", why, None, True, "failed" if last_failed else "auto", "곧 깨움", SOON,
                        f"로그인이 끊겨 섰다 — {pc or '이 머신'} 로그인이 바뀌었다. 관제소가 10분 안에 깨운다")
        return Case("console", why, None, False, "auto", "계정 바뀌면 깨움", "계정이 바뀌면 관제소가 깨운다",
                    f"로그인이 끊겨 섰다 — {pc or '이 머신'} 로그인이 다른 계정으로 바뀌면 관제소가 깨운다")

    # ---- 계정 한도 ----
    if interactive:                                                                 # 13 — 표지보다 먼저(카드가 세지 않는다)
        return human_with_time("interactive", "터미널에서 직접 연 세션이라 관제소가 깨우지 않는다. 풀리면 보내면 이어 간다")
    if marked or old:                                                               # 12
        why_clause = ("한도 글이 7일을 넘어 관제소가 깨우지 않는다" if old and not marked
                      else "이 세션은 관제소가 자동으로 깨우지 않는다")
        return _human(why, "marked", f"{pre} · 자동으로 안 깨움", f"{lead} — {why_clause}. 계정 여유가 생기면 보내면 이어 간다")
    if act is None:                                                                 # 14
        return _human(why, "unknown", f"{pre} · 풀릴 때 모름",
                      f"{win} — 계정 상태를 읽지 못해 풀릴 때를 모른다. 관제소는 깨우지 않는다. 풀린 걸 보면 대화에서 보내면 이어 간다")
    room = _has_room(act, thr, now)
    if off:                                                                         # 7·9(off)
        if room:
            return _human(why, "off", f"{pre} · 지금 보내면 이어 감", "계정 여유가 생겼다 — 자동 깨우기가 꺼져 있다. 지금 보내면 이어 간다")
        return human_with_time("off", "자동 깨우기가 꺼져 있다. 계정을 바꾸면 들고 있던 글부터 보낸다")
    if capped:                                                                      # 11
        tail = f"{pre} · " + ("깨우기 3번 실패" if all_failed else f"오늘 {limitwake.DAILY_WAKE_CAP}번 깨움")
        clause = ("관제소가 오늘 3번 깨우려 했지만 되지 않았다. 보내면 이어 간다" if all_failed
                  else "관제소가 오늘 3번 깨웠지만 다시 섰다. 보내면 이어 간다")
        return _human(why, "cap", tail, f"{lead} — {clause}", act_t)
    if window == "session" and act.get("session_pct") is None:                      # 14(옛 꼴 스냅숏의 5시간 한도)
        return _human(why, "unknown", f"{pre} · 풀릴 때 모름",
                      f"{lead} — 5시간 사용을 몰라 풀릴 때를 모른다. 관제소는 깨우지 않는다. 풀린 걸 보면 대화에서 보내면 이어 간다")
    why_not = "자동 전환 뒤에만 깨우게 되어 있다" if mode == "after_switch" else "자동 깨우기가 꺼져 있다"
    reason = "failed" if last_failed else "auto"

    def soon_case(now_text):                                                        # 1·8·10
        return Case("console", why, None, True, reason, "곧 깨움", SOON, now_text)

    retry = "깨우기가 한 번 실패해 " if last_failed else ""
    if room:
        if mode == "after_switch" and not (hit_at is not None and switched_at and hit_at < switched_at):   # 9
            return _human(why, "no_switch", f"{pre} · 지금 보내면 이어 감", f"계정 여유가 생겼다 — {why_not}. 지금 보내면 이어 간다")
        return soon_case(f"계정 여유가 생겼다 — {retry}관제소가 10분 안에 {'다시 ' if retry else ''}깨운다")
    # 활성 계정이 한도 — 바꿀 계정과 자동 전환 형편으로 가른다
    switch_on = ((acct or {}).get("switch_pct") or 0) > 0
    # 스냅숏 `next` 는 그 계정이 지금 성하다는 뜻이 아니다 — 행에 있고 오류가 없고 두 창이 기준 −5%p 밑이어야 바꿀 계정이다(M4)
    nxt = next((r for r in rows if r["name"] == (acct or {}).get("next") and _healthy(r, thr, now)), None) if switch_on else None
    if nxt is not None:                                                             # 1
        return soon_case(f"{lead} — {retry}관제소가 {_josa(nxt['name'], '으로', '로')} 바꿔 10분 안에 {'다시 ' if retry else ''}깨운다")
    # 자동 전환에서 뺀 계정(`no_auto`, 이슈 #20486)은 풀려도 관제소가 그리로 바꾸지 않는다 — 깨울 때 셈에서 뺀다
    others = [r for r in rows if not r.get("active") and not r.get("error") and not r.get("no_auto")]
    # 뺀 계정에 여유가 있으면 「모든 계정」은 거짓이다
    spared = any(r.get("no_auto") and not r.get("active") and _healthy(r, thr, now) for r in rows)
    all_limited = switch_on and not any(_healthy(r, thr, now) for r in others)

    def waits(t, head_tail, now_head):
        w = when_text(t, now)
        return Case("console", why, t, False, "auto", f"{w} 깨움", f"{w} 에 관제소가 깨운다{head_tail}",
                    f"{now_head(w)} {_SEND}")

    def unknown_time():                                                             # 15
        return Case("console", why, None, False, "auto", "풀리면 깨움", "풀리면 관제소가 깨운다",
                    f"{lead} — 풀리면 관제소가 깨운다. {_SEND}")

    if all_limited:                                                                 # 2·3·4
        others_t = [(t, r["name"]) for r in others if (t := _free_at(r, thr - MARGIN, now)) is not None]
        if mode == "after_switch":
            first = min(others_t, default=None)
            if first is not None and (act_t is None or first[0] < act_t):          # 3
                pool = [first]
            elif act_t is None:                                                     # 15
                return unknown_time()
            else:                                                                   # 4
                return human_with_time("no_switch", f"{why_not}. 계정을 바꾸면 들고 있던 글부터 보낸다")
        else:
            pool = others_t + ([(act_t, actname)] if act_t is not None else [])
        if not pool:                                                                # 15
            return unknown_time()
        t, name = min(pool)
        whose = "자동 전환 계정" if spared else "모든 계정"
        return waits(t, f" · {AUTO_LIMITED if spared else ALL_LIMITED} · {_josa(name, '이', '가')} 먼저 풀린다",
                     lambda w: f"{whose}이 {'모두 ' if spared else ''}한도 — {w} 에 {_josa(name, '이', '가')} 풀리면 관제소가 깨운다.")
    # 자동 전환이 안 일어난다(꺼짐·하루 6번·바꿀 계정 없음) — 깨우는 때는 활성 계정이 풀릴 때다
    if mode == "after_switch":                                                      # 6
        return human_with_time("no_switch", f"{why_not}. 계정을 바꾸면 들고 있던 글부터 보낸다")
    if act_t is None:                                                               # 15
        return unknown_time()
    return waits(act_t, f" · {_josa(actname, '이', '가')} 풀린다", lambda w: f"{lead} — {w} 에 풀리면 관제소가 깨운다.")


# ---- 세션 목록 행 → 판정 --------------------------------------------------------

_MEMO = {}


def clear_cache():
    """`of_row` 의 읽기 캐시를 비운다(시험이 파일을 다시 쓸 때)."""
    _MEMO.clear()


def _stat(path):
    import os
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def files_key():
    """판정이 읽는 두 파일(계정 스냅숏·깨우기 상태)의 `(mtime_ns, 크기)` — 대화 흐름 도장(`talkview.flow_stamp`)이 섞는다. stat 둘이다."""
    return _stat(config.ACCT_ROOM_PATH), _stat(config.LIMIT_WAKE_PATH)


def _memo(name, key, make):
    got = _MEMO.get(name)
    if got is not None and got[0] == key:
        return got[1]
    val = make()
    _MEMO[name] = (key, val)
    return val


def marked_of(conn, *, bg="", sid="", iid=None, issue=None):
    """관제소가 이 세션을 일부러 안 깨우나 — `limitwake.collect_live` 가 거르는 것과 같다: 잡 표지 `limit_wake: False` 인 잡이 띄운
    세션, 자동 발사 문(`launchgate.block(by="own")` — 사람 보류·보관·「사람이 띄울 판」·기한 넘긴 결정)이 막는 이슈, 배치 깨우기
    (`launch.limit_wake_batch`)가 꺼졌을 때 이슈에 안 묶인 세션. `bg` 를 모르면 `sid` 로 세션 행의 bg 를 찾고, `issue` 를 안 주면
    `iid` 로 읽는다. 한도 행에만 부른다 — 질의 몇 개다. 다른 PC 로 옮겨 간 세션(이슈 #20676)도 안 깨운다."""
    import batch                 # 늦은 import — batch 는 무겁고 세션 목록을 돌아 싣는다
    import launchgate
    import movedrow
    import sessguard
    import tracker
    if not bg and sid:
        bg = (tracker.session_of_sid(conn, sid) or {}).get("bg_id") or ""
    if bg and any(bg in tracker.catalog_launch_ids(conn, k, limit=20) for k in sorted(limitwake.skip_jobs_of(batch.CATALOG))):
        return True
    try:
        if movedrow.is_gone(bg):
            return True
    except sessguard.RegistryError:
        pass                     # 모르면 안 옮긴 세션처럼 말한다 — 깨우는 쪽(`check_wake`)이 스스로 거절한다
    if iid is None:
        return defaults.get(conn, "launch.limit_wake_batch") != "1"
    issue = tracker.get(conn, iid) if issue is None else issue
    return bool(issue) and launchgate.block(conn, issue, by="own", skip=("room",)) is not None       # 자리와 빼 두기는 안 깨우기가 아니라 기다림이다


def of_row(conn, srow, *, now=None, marked=None, interactive=None, issue=None):
    """세션 목록 행(`limit_why` 가 빈 글이면 None)에서 설정·스냅숏·상태 파일을 읽어 `case` 를 부른다.

    행 칸: `limit_why`·`limit_at`(한도·끊김 줄 시각, UTC 글)·`limit_resets`(재설정 글)·`sid`·`iid`. 있으면 `bg`(발사 id)·`limit_window`
    (`session`·`weekly`, 없으면 재설정 글에 날짜가 있나로 가른다)·`limit_marked`(부르는 쪽이 이미 아는 표지)·`limit_human`(사람 터미널
    세션)을 읽는다 — `marked`·`interactive` 인자가 이긴다. 표지는 `marked_of` 가 행에서 스스로 센다(`issue` 는 이미 읽은 이슈 행) —
    목록·대화·카드가 같은 판정을 읽게 부르는 쪽은 표지를 따로 세지 않는다(I2).
    스냅숏·상태 파일은 파일 변화(mtime·크기)와 30초 칸으로 되풀이 읽기를 막는다."""
    get = srow.get if hasattr(srow, "get") else (lambda k, d=None: getattr(srow, k, d))
    why = get("limit_why") or ""
    if not why:
        return None
    now = time.time() if now is None else now
    resets_text = get("limit_resets") or ""
    window = get("limit_window") or ("" if not resets_text else "weekly" if re.match(r"[A-Z][a-z]{2} \d", resets_text) else "session")
    pc = get("pc") or ""
    acct = _memo(f"acct{pc}", (_stat(config.ACCT_ROOM_PATH), int(now // 30)), lambda: acctroom.rows(now=now, pc=pc))
    state = _memo("state", (_stat(config.LIMIT_WAKE_PATH), limitwake._day(now)),
                  lambda: limitwake.load_state(config.LIMIT_WAKE_PATH, now))
    if interactive is None:
        interactive = bool(get("limit_human"))
    if marked is None:                   # 사람 터미널 세션은 표지를 셀 까닭이 없다(판정이 `interactive` 를 먼저 본다)
        marked = not interactive and (bool(get("limit_marked")) or marked_of(conn, bg=get("bg") or "", sid=get("sid") or "",
                                                                              iid=get("iid"), issue=issue))
    return case(why=why, hit_at=limitwake._hit_epoch({"at": get("limit_at") or ""}), resets_text=resets_text, window=window,
                acct=acct, mode=defaults.get(conn, "launch.limit_wake"), state=state, sid=get("sid") or "",
                marked=marked, interactive=interactive, floor=defaults.get(conn, "launch.acct_floor") or 0, now=now, pc=pc)
