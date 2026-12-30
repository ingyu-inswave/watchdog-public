"""issuegroup — 이슈 목록의 묶음 판정(이슈 #20762). 순수 — DB·파일·html 을 모른다.

흐름 행(`flow.rows`)을 받아 어느 묶음에 서나, 맨 앞 「언제」 칸, 사실 한 토막, 묶음 안의 차례를 낸다. 목록의 세 짜임과 메뉴 수가 모두 이것만
읽는다. 판정 표의 정본은 `specs/2026-12-28-issue-list-less-20762-design.md` 2절과 그 시안의 decisions.md 3·7절이다.

판정은 행의 `grp`(`flow._row_for_issue` 가 남긴 사실)를 읽고 앞자리 표지 `lead` 는 읽지 않는다. `lead` 는 단계 재료가 있으면 달라져서
(`issuestage.finish`), 그 재료 없이 세는 메뉴 수와 목록이 갈린다. 재료가 있어야 아는 것은 배포 실패(`grp["ship"]`) 하나다."""
import datetime as dt
from typing import NamedTuple

import linewords
import resvtime

GROUPS = ("me", "run", "resv", "fresh", "done", "later", "pins", "tail")
NAMES = {"me": "내 차례", "run": "처리 중", "resv": "예약", "fresh": "시작 전", "done": "끝남",
         "later": "미뤄 둔 것", "pins": "고정한 끝난 이슈", "tail": "뒷일 남은 이슈"}
SHOW = {"resv": (3, 3), "fresh": (3, 2), "done": (5, 5)}     # 먼저 보일 줄 (데스크톱, 폰)

SOON, NO_TIME, CHECKING, UNKNOWN, JUST = "곧", "때 모름", "확인 중", "모름", "방금"
_BUSY = ("working", "sub", "job")        # 결정이 열린 채 정말 일하는 세션의 판정 — 조용하거나 턴이 끝난 세션은 답을 기다린다
_ASK = {"card": "물음에 답", "ask": "물음에 답", "perm": "권한 요청", "held": "글 승인", "acct": "계정 확인 창"}
_EVENT = {"wait:merge": "머지되면", "wait:push": "다음 push 뒤", "wait:slot": "자리가 나면", "wait:acct": "계정 여유가 돌아오면", "wait:api": "API 자리가 나면",
          "wait:pc": "다른 PC 가 이어지면"}
_NOW_TAGS = ("wait:acct", "wait:api", "wait:pc")     # 지금 막혀 맡긴 것 — 적힌 날짜는 이미 온 날이라 때를 말하지 못한다


class When(NamedTuple):
    """첫 칸. `text` 는 칸의 글 전부이고 `day`(「어제」·「내일」·「12-30」)와 `time`(「09:30」)은 그것을 가른 것이다 — 시각이 아닌 글은 둘 다
    비고, 날짜만이면 `day` 만 찬다. `at` 은 그 글이 가리키는 때(datetime), 없으면 None."""
    text: str
    day: str = ""
    time: str = ""
    at: dt.datetime | None = None


class Fact(NamedTuple):
    text: str
    tone: str = ""             # "" · "warn" · "bad"


# ── 까닭 ─────────────────────────────────────────────────────────────────────

def _grp(row):
    return row.get("grp") or {}


def _ran(row):
    return bool(row.get("sess_n") or row.get("rerun"))


def _put(row):
    """열린 결정이 있고 모두 미뤄 뒀나."""
    g = _grp(row)
    return not g.get("ask_n") and bool(g.get("put_n"))


def _session(row):
    """대표 세션의 (갈래, 종류). 열린 결정에 가린 세션은, 그 결정을 모두 미뤘거나 세션이 정말 일하는 중이면 결정이 없었다면의 판정이다."""
    g = _grp(row)
    got, under = (g.get("group"), g.get("kind") or ""), tuple(g.get("under") or ())
    if got[1] == "decision" and under and (_put(row) or (under[0] == "work" and under[1] in _BUSY)):
        return under
    return got


def _reason(row):
    """내 차례인 까닭 하나 — 아래 `_FACTS`·`_SINCE` 의 열쇠, 없으면 "". 앞의 것이 이긴다(decisions.md 3절의 차례)."""
    g = _grp(row)
    made = row.get("made")
    if made:
        return "made"
    if row.get("rc_only"):
        return "recheck"
    group, kind = _session(row)
    if row.get("free"):
        return _waits(group, kind)
    if not g.get("mine", True):
        return ""
    lost = row.get("lostpc") or {}
    if lost.get("why") and _bucket(row) == "me":
        return "late"
    asks = _waits(group, kind) if not (g.get("lim") and kind == "limit" and g["lim"].get("owner") == "console") else ""
    if asks == "decision" and not g.get("ask_n"):
        asks = ""
    if asks in ("decision", *_ASK):
        return asks
    if g.get("asked"):
        return "asked"
    if g.get("ask_n") and g.get("answer") and group not in ("work", "unknown"):
        return "decision"
    if g.get("merge") == "waiting":
        return "approve"
    if g.get("fail") and not row.get("repair_rid"):
        return "fail"
    if g.get("ship"):
        return "ship"
    if asks:                                 # 한도·막힘 — 세션이 멎었고 사람이 손대야 풀린다
        return asks
    if _put(row) or g.get("held"):           # 사람이 미룬 것은 다시 띄울 차례보다 앞이다. 까닭이 풀려야 띄운다
        return ""
    if g.get("recv"):
        return "recv"
    if g.get("turned") == "broken":
        return g.get("bcode") or "cut"
    if g.get("cut"):
        return "cut"
    if g.get("turned") in ("past", "close"):
        return g["turned"]
    if g.get("manual_me"):
        return "manual"
    return "round" if g.get("round") and _ran(row) else ""


def _waits(group, kind):
    """세션이 사람을 기다리는 종류 — 끊긴 회차는 세션의 물음이 아니다(`cut`)."""
    return kind if group == "wait" and kind != "relaunch" else ""


# 다시 띄우면 이어지는 까닭 — 이레가 넘으면 접고, 앞 이슈가 안 끝났으면 못 띄우니 예약이다. 사슬 판정이 끊김이라고 한 것(B3)은 접지 않는다
# (이슈 #20018 — 접혀서 잊혔다)
_ROUND = ("cut", "round")


def _bucket(row):
    """「일 아직」으로 옮기기 전의 bucket — 닫힌 이슈의 `bucket` 은 막는 이슈의 묶음으로 덮여 있을 수 있다."""
    return _grp(row).get("own") or row["bucket"] if row.get("closed") else row["bucket"]


def _waiting(row):
    """저절로 오는 때나 사건을 기다리나."""
    g = _grp(row)
    if _bucket(row) == "lim" or g.get("merge") == "approved":
        return True
    if row.get("closed") or g.get("held") or g.get("tk") == "held":        # 끝났거나, 사람이 세웠거나, 사람이 띄울 판이다
        return False
    return bool(g.get("resv_on")) or g.get("tk") in ("resv", "wait") or g.get("tag") in _EVENT or g.get("pc") == "wait" or (
        bool(g.get("deps")) and _ran(row))


# ── 묶음 ─────────────────────────────────────────────────────────────────────

def group_of(row):
    """행이 서는 묶음 하나 — 열린 이슈와 세션 행은 me·run·resv·fresh·later, 닫힌 이슈와 마친 세션은 done. 닫혔어도 돌거나 묻거나 머지 차례면 그
    묶음이다. 「고정한 끝난 이슈」와 「뒷일 남은 이슈」는 끝남과 겹치는 자리라 `split` 만 채운다."""
    g = _grp(row)
    if row.get("made"):
        return "me"
    if row.get("free"):
        return {"me": "me", "run": "run"}.get(row["bucket"], "done")
    if row.get("pending"):
        return "run"
    if row.get("rc_only"):
        return "me"
    if row.get("repair_rid"):
        return "run"
    lost = row.get("lostpc") or {}
    if lost.get("slot"):                     # 닿지 않는 PC 에서 돌던 것 — 옮길지 내가 고르면 내 차례, 아니면 관제소가 옮기거나 기다린다
        return "me" if lost["plan"]["kind"] == "ask" else "resv"
    why = _reason(row)
    group, kind = _session(row)
    running = group in ("work", "unknown") or g.get("merge") == "running"
    if why and not (why in _ROUND and (g.get("old") or g.get("deps") or running)):
        return "me"
    if running:
        return "resv" if g.get("quiet") and g.get("resv_on") else "run"
    if _waiting(row):
        return "resv"
    if g.get("pc") == "run":
        return "run"
    if row.get("closed"):
        return "later" if _put(row) else "done"
    if g.get("held"):
        return "later"
    if g.get("theirs"):                      # 남이 움직일 차례 — 내 손을 안 거치고 넘어가니 때 모르는 예약이다
        return "resv"
    if _put(row):
        return "later"
    if _ran(row) and (g.get("old") or g.get("stopped")):
        return "later"
    # 여기까지 안 잡힌 내 차례가 있으면 접지 않는다. 나머지는 띄운 적이 없거나, 띄웠는데 멈춘 까닭을 모르는 이슈다 — 까닭 없이 접으면 안 보인다
    return "me" if row["bucket"] == "me" else "fresh"


def kind_of(row):
    """내 차례 행의 갈래 — "dec"(결정 화면이 센다)·"mq"(머지 큐가 센다)·"issue". 메뉴의 이슈 수는 "issue" 만 센다. 다른 까닭이 함께 있어 결정·머지
    화면이 안 맡는 행(`other` 가 빈 것)은 이슈다."""
    if row.get("made"):
        return row["made"]["kind"]
    if not row.get("other"):
        return "issue"
    why = _reason(row)
    return "mq" if why in ("fail", "approve") else "dec" if why in ("decision", "card", "perm") else "issue"


# ── 언제 ─────────────────────────────────────────────────────────────────────

def _parse(at):
    try:
        got = dt.datetime.fromisoformat(str(at)) if at else None
    except ValueError:
        return None
    return got.astimezone().replace(tzinfo=None) if got is not None and got.tzinfo else got


def _elapsed(now, *ats):
    """「3일째」 — 먼저 읽히는 시각부터. 모두 모르면 「모름」."""
    at = next((d for d in map(_parse, ats) if d is not None), None)
    if at is None:
        return When(UNKNOWN)
    m = int((now - at).total_seconds() // 60)
    text = JUST if m < 1 else f"{m}분째" if m < 60 else f"{m // 60}시간째" if m < 1440 else f"{m // 1440}일째"
    return When(text, at=at)


def _clock(at, now, *, timed=True):
    """「09:30」·「내일 09:30」·「어제 20:09」·「12-30 19:00」. `timed` 가 거짓이면 오늘·내일 밖은 날짜만."""
    at = _parse(at)
    if at is None:
        return When(NO_TIME)
    n = (at.date() - now.date()).days
    day = {0: "", 1: "내일", -1: "어제"}.get(n, f"{at:%m-%d}")
    time = f"{at:%H:%M}" if timed or n in (0, 1) else ""
    return When(" ".join(p for p in (day, time) if p), day, time, at)


def _date(now, *ats):
    at = next((d for d in map(_parse, ats) if d is not None), None)
    return When(f"{at:%m-%d}", f"{at:%m-%d}", "", at) if at is not None else When(UNKNOWN)


# 까닭 → 언제부터 기다렸나(`grp["at"]` 의 열쇠, 앞의 것부터)
_SINCE = {"recheck": ("recheck",), "late": ("end", "wait"), "decision": ("decision", "wait"), "asked": ("asked",), "approve": ("merge",),
          "fail": ("fail",), "ship": ("merge",), "recv": ("created",), "manual": ("created",), "cut": ("wait", "end", "turn"),
          "round": ("end", "wait"), "past": ("turn",), "close": ("turn", "end"), "B1": ("turn",), "B2": ("turn",), "B3": ("turn", "wait"),
          "B4": ("turn",)}


def _resv_when(row, now):
    g, lost = _grp(row), row.get("lostpc") or {}
    if lost.get("slot"):
        at = (lost["plan"].get("at") or "").replace(" 에", "") if lost["plan"]["kind"] == "soon" else ""
        if at == SOON:
            return When(SOON, at=now)
        return _clock(f"{now:%Y-%m-%d}T{at}", now) if at else When(NO_TIME)
    if g.get("merge") == "approved":
        return When(SOON)
    if _bucket(row) == "lim":
        lim = g.get("lim") or {}
        if lim.get("soon"):
            return When(SOON, at=now)
        return _clock(dt.datetime.fromtimestamp(lim["wake_at"]).isoformat(), now) if lim.get("wake_at") else When(NO_TIME)
    on = g.get("resv_on") or ""
    if on and g.get("tag") not in _NOW_TAGS:
        return _clock(on, now, timed=not on.endswith(resvtime.LEGACY_AT))      # 시각을 안 적은 예약은 먼 날이면 날짜만
    return When(NO_TIME)


def _heard_at(lost, now):
    """끊긴 PC 가 마지막으로 답한 때 — 모르면 빈 글."""
    heard = (lost.get("f") or {}).get("heard")
    return "" if heard is None else (now - dt.timedelta(seconds=heard)).isoformat(timespec="seconds")


def when(row, group, now):
    """첫 칸 — 내 차례·처리 중·시작 전은 얼마나 됐나, 예약은 언제 시작하나, 끝남은 언제 끝났나, 미뤄 둔 것은 언제 미뤘나."""
    g = _grp(row)
    at = g.get("at") or {}
    if group == "me":
        if row.get("made"):
            return _elapsed(now, row["made"]["since"])
        if (row.get("lostpc") or {}).get("slot"):
            return _elapsed(now, _heard_at(row["lostpc"], now))
        keys = _SINCE.get(_reason(row), ("wait",))
        return _elapsed(now, *(at.get(k) for k in keys), at.get("changed"), at.get("created"))
    if group == "run":
        if row.get("pending"):
            return When(UNKNOWN if g.get("blind") else CHECKING)       # 못 읽은 것과 아직 받는 중인 것은 다르다
        if row.get("lost") or _session(row)[0] == "unknown":           # 등록부를 못 읽었다 — 아직 도는지도 몰라 얼마나 됐다고 말하지 않는다
            return When(UNKNOWN)
        return _elapsed(now, at.get("run"))
    if group == "resv":
        return _resv_when(row, now)
    if group == "fresh":
        got = _elapsed(now, at.get("created"))
        days = row.get("age")                # 다른 화면의 「n일째」와 같은 날짜 셈
        return got._replace(text=f"{days}일째") if days and got.at else got
    if group == "later":
        return _date(now, *((at.get("put"),) if _put(row) else (at.get("changed"),) if g.get("held") else ()), at.get("end"), at.get("wait"),
                     at.get("changed"))
    # `done_at` 은 사슬에서 마지막으로 닫힌 때다. 이 접이의 줄은 이슈 하나를 이름으로 부르니 그 이슈가 닫힌 때를 말한다(상세와 같다)
    own = at.get("closed") if group in ("pins", "tail") else ""
    return _clock(own or row.get("done_at"), now)


# ── 사실 한 토막 ─────────────────────────────────────────────────────────────

_FACTS = {"recheck": "챙길 차례", "late": "다시 띄울 차례", "asked": "물음에 답", "approve": "승인 대기", "recv": "받은 요청",
          "manual": "사람이 띄울 판", "cut": "다시 띄울 차례", "B3": "다시 띄울 차례", "round": "다시 띄울 차례", "past": "예약 시각이 지났다",
          "close": "닫을 차례", "B2": "닫을지 정할 차례", **_ASK}


def _me_fact(row):
    g, why = _grp(row), _reason(row)
    if why == "made":
        return Fact(row["made"]["fact"], row["made"].get("tone") or "bad")
    if (row.get("lostpc") or {}).get("slot"):         # PC 하나의 줄로 접지 않은 화면(거르는 중, 그 PC 의 이슈만 보는 중)
        return Fact(row["lostpc"]["plan"].get("word") or "옮길지 고를 차례", "warn")
    if why == "decision":
        return Fact(f"답할 결정 {g.get('ask_n') or 1}건", "warn")
    if why == "fail":
        return Fact("머지 실패", "bad")
    if why == "ship":
        return Fact((row.get("own_code") or {}).get("word") or "배포 실패", "bad")
    if why == "B1":
        return Fact("자동 발사가 막힘", "bad")
    if why == "B4":
        head = (g.get("short") or "").split(" · ")[0]
        return Fact("담당이 비어 안 뜸" if head.startswith("담당이 비어") else head or "기다리던 것이 안 옴", "warn")
    if why == "limit":
        return Fact("계정에 다시 로그인" if (g.get("lim") or {}).get("why") == "login" else "계정 한도", "bad")
    if why == "blocked":
        return Fact("막힘", "bad")
    return Fact(_FACTS.get(why, ""), "warn")


def step_of(row):
    """처리 중 행의 단계 글 — 머지가 돌면 그 일, 아니면 단계 이름(단계 재료가 있을 때만). 모르면 빈 글."""
    g = _grp(row)
    if row.get("repair_rid"):
        return "머지 실패를 고치는 중"
    if g.get("merge") == "running" and _session(row)[0] not in ("work", "unknown"):
        return "머지 검사 중"
    if g.get("pc") == "run" and not (row.get("session") or {}).get("live"):
        return "시험 도는 중"
    name = (row.get("stage") or {}).get("name") or ""
    return "" if name == "단계 모름" else name


def _target(t):
    kind, n, k = t
    if kind == "merge":
        return f"{linewords.josa(f'큐 {n}', '가')} 머지되면"
    return f"#{n} 판 {linewords.josa(k, '가')} 착지하면" if k else f"{linewords.josa(f'#{n}', '가')} 닫히면"


def _more(text, n):
    """「#7 이 닫히면」에 「외 n건」을 끼운다 — 「#7 외 2건이 닫히면」."""
    head, _sep, tail = text.rpartition(" ")
    return text if n < 1 else f"{head.rpartition(' ')[0]} 외 {n}건이 {tail}"


def _resv_fact(row):
    g, lost = _grp(row), row.get("lostpc") or {}
    if lost.get("slot"):
        return Fact("다른 PC 로 옮긴다" if lost["plan"]["kind"] == "soon" else f"PC {linewords.josa(lost['pc'], '가')} 이어지면")
    if g.get("merge") == "approved":
        return Fact(f"머지 차례 {g['lane']}번째" if g.get("lane") else "머지 차례")
    if _bucket(row) == "lim":
        return Fact("계정이 바뀌면" if (g.get("lim") or {}).get("why") == "login" else "계정 한도가 풀리면")
    tag, left, deps = g.get("tag") or "", g.get("left") or {}, g.get("deps") or []
    dated = bool(g.get("resv_on")) and tag not in _NOW_TAGS
    # 때가 와도 발사 문(`launchgate`)이 거절하는 것 — 무엇을 해야 뜨는지를 말한다
    if g.get("unassigned"):
        return Fact("담당이 비어 안 뜸", "warn")
    if _put(row) and (g.get("resv_on") or deps):
        return Fact(f"답 {g['put_n']}건 미룸", "warn")
    if deps and dated:                       # 앞 이슈가 먼저 닫혀도 그날까지, 그날이 와도 앞 이슈가 닫힐 때까지 안 뜬다
        return Fact(_more(_target(("issue", deps[0], 0)), len(deps) - 1).removesuffix("닫히면") + "닫혀야 뜬다")
    said = ""
    if g.get("tk") != "resv" and tag in _EVENT:
        ids = g.get("tag_ids") or []
        said = _more(f"{linewords.josa(f'#{ids[0]}', '가')} 머지되면", len(ids) - 1) if ids else _EVENT[tag]
    elif deps:
        said = _more(_target(("issue", deps[0], 0)), len(deps) - 1)
    elif g.get("resv_on") and left.get("failed"):
        return Fact(f"큐 {left['failed'][1]} 머지 실패", "warn")          # 그 조건으로는 안 깬다. 적힌 때에 뜬다
    elif g.get("resv_on") and left.get("wait"):
        said = _more(_target(left["wait"][0]), len(left["wait"]) - 1)
    elif g.get("pc") == "wait":
        said = "자리가 나면"
    if said:
        return Fact(said + (" 바로" if dated and tag != "wait:push" else ""))
    return Fact("남이 할 차례") if g.get("theirs") and not dated else Fact("")


def _fresh_fact(row):
    deps, issue = _grp(row).get("deps") or [], row.get("issue") or {}
    if deps:
        return Fact(f"#{deps[0]} 뒤에")
    if issue.get("prio") == "high":
        return Fact("급함")
    return Fact(f"마감 {issue['due'][5:10]}") if issue.get("due") else Fact("")


def _later_fact(row):
    g = _grp(row)
    if g.get("held"):
        return Fact("보류")
    if _put(row):
        return Fact(f"답 {g['put_n']}건 미룸")
    return Fact("7일 넘게 멈춤" if g.get("old") else "세워 둠")


def _tail_fact(row):
    c = row.get("cause") or {}
    if c.get("id") is None:
        return Fact(c.get("word") or "")
    n = int(c.get("n") or 1) - 1
    return Fact(f"#{c['id']} 외 {n}건이 남았다" if n else f"{linewords.josa('#' + str(c['id']), '가')} 남았다")


def fact(row, group):
    """행의 사실 한 토막 — 없으면 빈 글. 시각과 지난 시간은 첫 칸(`when`)의 몫이라 여기 안 나온다."""
    if group == "me":
        return _me_fact(row)
    if group == "run":
        n = _grp(row).get("ask_n")
        if n and not row.get("pending"):
            return Fact(f"답할 결정 {n}건", "warn")
        if row.get("lost") and not row.get("pending"):
            return Fact(f"PC {linewords.josa(row.get('pc') or '', '가')} 안 닿는다", "warn")
        return Fact(step_of(row))
    if group == "resv":
        return _resv_fact(row)
    if group == "fresh":
        return _fresh_fact(row)
    if group == "later":
        return _later_fact(row)
    if group == "tail":
        return _tail_fact(row)
    return Fact("안 본 리포트") if row.get("unseen") else Fact("")


# ── 만든 줄 — 이슈가 아닌데 내 차례에 서는 것 ───────────────────────────────

def _made(key, title, *, since, fact, kind, repo="", **more):
    return {"key": key, "iid": None, "title": title, "free": True, "bucket": "me", "closed": False, "repo": repo, "member_ids": [],
            "made": dict(more, since=since, fact=fact, kind=kind)}


def halt_row(key, label, since=""):
    """선 머지 줄 하나의 줄. `since` 는 멈춘 때."""
    return dict(_made(f"halt-{label}", "머지 큐가 멈췄다", since=since, fact="다시 돌려야 이어진다", kind="mq", repo=key), label=label)


def lost_rows(rows, now):
    """옮길지 내가 고를 끊긴 PC 마다 한 줄 — 그 PC 의 이슈 행은 `rows` 로 달려 있다. `repo` 는 첫 이슈의 것이다 — 메뉴의
    범위별 수가 이것으로 센다. 이슈마다 저장소가 다를 수 있어 화면은 저장소 칸을 비운다."""
    pcs = {}
    for r in rows:
        if (r.get("lostpc") or {}).get("slot") and group_of(r) == "me":
            pcs.setdefault(r["lostpc"]["pc"], []).append(r)
    out = []
    for pc, part in pcs.items():
        since = _heard_at(part[0]["lostpc"], now)
        out.append(dict(_made(f"pc:{pc}", f"PC {linewords.josa(pc, '가')} 안 닿는다", since=since, fact=f"이슈 {len(part)}건을 옮길지 고른다",
                              kind="issue", repo=part[0].get("repo")), pc=pc, rows=part))
    return out


# ── 가르기와 차례 ────────────────────────────────────────────────────────────

def stands(row, tab):
    """작업 탭의 묶음에 서는 행인가 — `tab` 은 `flow.tab_key`. 작업 행 모두와 닫힌 자동 수리 이슈다(끝난 차례가 참이려면 그것도 든다). 마친 세션은
    끝남 탭만 싣는다."""
    if row.get("free") and group_of(row) == "done":
        return False
    return tab == "work" or (tab == "job" and not row.get("free") and bool(row.get("closed")) and group_of(row) == "done")


def _pin(row):
    """고정한 행이 앞, 고정끼리는 `tracker.pin_key` 의 차례."""
    rank = row.get("pin_rank")
    return (0, rank is not None, rank or 0) if row.get("pin") else (1, False, 0)


def start_key(row):
    """아직 안 띄운 것의 차례 — 급함, 이른 마감, 오래된 것. 마감이나 만든 날이 없으면 있는 것의 뒤다. 흐름 행의 대기 차례(`flow.wait_key`)도 이 열쇠다."""
    issue = row.get("issue") or {}
    return (issue.get("prio") != "high", issue.get("due") or "~", issue.get("created") or "~")


def _order(row, group, now):
    """묶음 안의 차례 열쇠. 고정한 행이 맨 앞인데 예약은 시각이 차례이고 끝남은 끝난 때가 차례라 그대로 둔다."""
    w, g, iid = when(row, group, now), _grp(row), row["iid"] or 0
    late = dt.datetime.max
    if group == "resv":
        if w.text == SOON:
            return (0, dt.datetime.min, (row.get("req") or {}).get("id") or 0 if g.get("merge") == "approved" else 0)
        return (1, w.at, iid) if w.at else (2, late, iid)
    if group == "fresh":
        return (*_pin(row), bool(g.get("deps")), *start_key(row), iid)
    if group in ("done", "tail", "pins"):
        return (*(_pin(row) if group == "pins" else ()), -(w.at.timestamp() if w.at else 0), -iid)
    return (*_pin(row), w.at or late, iid)


def split(rows, now, *, by_pc=True):
    """행들 → `{묶음: [행…]}`, 여덟 묶음 모두 있고 차례까지 끝낸 것. `rows` 는 `stands` 가 거른 행과 `halt_row` 줄이다. 옮길지 고를 PC 의 이슈는
    그 PC 의 한 줄(`lost_rows`)이 대신 서고, 고정한 끝난 이슈와 뒷일 남은 이슈는 끝남과 겹쳐 선다. 줄 수로 자르지 않는다(`SHOW`).
    by_pc: 거짓이면 PC 의 한 줄로 접지 않고 이슈마다 세운다 — 거르는 화면은 찾는 이슈가 보여야 하고, 그 PC 의 이슈만 보는 화면에서는 그 한 줄이 제
    자신을 가리킨다."""
    out = {k: [] for k in GROUPS}
    lost = lost_rows(rows, now) if by_pc else []
    folded = {id(r) for x in lost for r in x["rows"]}
    for r in [*lost, *(r for r in rows if id(r) not in folded)]:
        g = group_of(r)
        out[g].append(r)
        if g == "done" and not r.get("free") and not r.get("job"):
            if r.get("pin"):
                out["pins"].append(r)
            if r.get("blocked"):
                out["tail"].append(r)
    for k, part in out.items():
        part.sort(key=lambda r: _order(r, k, now))
    return out
