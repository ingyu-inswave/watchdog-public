"""예약 창(이슈 #20018 판 4, 계획 `specs/2026-12-07-reserve-diagnose-pan4-plan.md` 「화면」) — 예약 띄우기(`book`)·예약 변경(`edit`)·지금
띄우기(`now`)·예약 취소(`cancel`). 걸 때는 날짜와 시각 칸(비우면 설정 `resv.default_time`)이나 「계정 여유가 돌아오면」을 고른다(이슈 #20485 3-2).

`GET /issues/<N>/resv?do=<동작>[&back=<돌아갈 화면>]` 은 화면 한 장이고 `&frag=1` 은 web/resv.js 가 창에 싣는 조각이다 — 내용은 같다. 읽기만
한다. 무엇이 바뀌는지와 할 수 있는지는 `diagnose.plan` 이 정하고 여기는 그린다. 걸고 바꾸고 취소하는 것은 `POST /issues/<N>/resv`
(`resvact`), 지금 띄우기는 머리 줄과 같은 `POST /issues/<N>/session` 이다."""
import datetime as _dt
import json
import sqlite3
import sys
import time
import urllib.parse

import chain_state
import condwake
import defaults
import diagnose
import flow
import issues
import launchgate
import next_view
import recheck
import reserve
import resvact
import resvtime
import sessionlist
import timers
import tracker
import ui

# 빠른 선택 — 실제로 건 날짜의 간격(하루 안 13, 7~8일 4, 23~28일 4, 모두 23)을 따랐다(시안 판단 24). 「오늘」은 고른 시각이 지금+5분 뒤일 때만(판단 4)
QUICK = (("오늘", 0), ("내일", 1), ("한 주 뒤", 7), ("4주 뒤", 28))
WHY = "적은 것은 뜬 세션이 먼저 재고, 아직이면 때를 다시 잡는다."
LEDGER_NOTE = "뜬 세션이 판을 끝내거나 날짜를 바꾸면 그 예약도 따라 바뀐다"
ROOM_ROW = "계정 여유가 돌아오면"            # `resvact.ROOM_WORD` 와 같은 낱말(이슈 행 「예약 · 계정 여유가 돌아오면」, 판단 8)
STALE_BATCH_S = 30 * 60                     # 배치 tick(10분)이 이보다 오래 안 돌았으면 경고(설계 7절)
STALE_MW_S = 15 * 60                        # 머지 워커(5분)가 이보다 오래 안 돌았으면 「더 일찍」은 안 본다
SET_LINK = "/settings#set-" + defaults.form_name("launch.acct_floor")
EARLY_HELP = "#번호 · #번호 판 k · 큐 번호를 쉼표로 잇는다. 모두 끝나면 5분 안에 뜬다"
MW_OFF = "머지 워커가 돌지 않아 더 일찍 조건은 안 본다 — 고른 때에만 뜬다"
HELD_ACCT = "계정 여유가 없어 미뤄 둔 예약이다 — 여유가 돌아오면 뜬다"
HELD_API = "API 자리가 없어 미뤄 둔 예약이다 — 자리가 나면 뜬다"
UNKNOWN_NOTE = "사용량을 못 읽는 채 건다 — 그때도 못 읽으면 바로 띄운다"
TIME_NOTE, TIME_KEYS, TIME_ROOM = "24시간 · 1830 처럼 써도 된다", " · 위아래 키 10분", "24시간 · 고치면 날짜 줄로 옮긴다"


def _default(conn, row):
    """`do` 없이 연 주소 — 예약이 없으면 걸기, 정한 때나 「계정 여유가 돌아오면」 예약이면 변경, 사건 예약이면 취소."""
    old = reserve.of(conn, row)
    if (old and not old.past) or reserve.room(conn, row) is not None:
        return "edit"
    return "cancel" if resvact.waits_of(row) and old is None else "book"


def _booked(conn, iid):
    """날짜 → 그날 예약 수(이 이슈는 뺀다). 깨우기에 동시 상한이 없어 몰린 날을 알고 고르게 한다."""
    out = {}
    for r in conn.execute("SELECT id, state, body, resv_at FROM issue_task WHERE state IN ('open','doing') AND id<>?", (iid,)):
        at = reserve.row_date(r)
        if at:
            out[at] = out.get(at, 0) + 1
    return out


def _form(conn, iid, token, act, p, back, inner, attrs=""):
    was = resvact.now_was(conn, p.c.row, p.old)
    # 쓰던 예약은 이 기기에 남는다(이슈 #20683). 취소와 지우기 폼에는 쓸 것이 없다
    name = f"resv:{int(iid)}" + (f":{p.old.pan}" if p.old is not None and p.old.pan else "")
    return (f'<form class="rsv-f" action="{ui.addr(f"/issues/{iid}/{next_view.RESV_ACTION}")}" method="post" data-rs-do="{act}"'
            + (f' data-draft="{ui.esc(name)}"' if act == "book" else "") + f"{attrs}>"
            + ui.hidden("token", token) + ui.hidden("act", act) + ui.hidden("was", was) + ui.hidden("back", back)
            + inner + "</form>")


def _foot(btn):
    return f'<div class="rsv-foot">{btn}</div>'


def _hm(p):
    return p.old.hm if p.old is not None else resvtime.LEGACY_AT


def _keeps(p):
    """그 시각이 지났는데 안 뜬 오늘 예약의 변경 창인가 — 오늘을 새로 고를 수는 없어도 그대로 둘 수는 있다(`resvact.bad_day`)."""
    return p.fix.kind == "edit" and p.old is not None and not p.old.past and p.old.at == p.c.today and p.c.now.strftime("%H:%M") >= _hm(p)


def _now_s(p):
    return p.c.now.strftime("%Y-%m-%dT%H:%M:%S")


def _reset(st):
    """판정 계정의 초기화 때 「12-17(목) 16:00」, 모르면 ""."""
    raw = st.resets_at or ""
    try:
        dt = _dt.datetime.fromisoformat(raw)
    except ValueError:
        return ""
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return resvtime.text(dt.date().isoformat(), dt.strftime("%H:%M"))


def _set_link():
    return (f'<a class="rsv-set" href="{ui.esc(ui.addr(SET_LINK))}" target="_blank" rel="noopener"'
            f'{ui.tip("새 탭에서 설정 「세션 발사 기본값 · 계정 여유 기준」을 연다 — 이 창은 그대로 남는다")}>'
            f'설정에서 바꾸기{ui.icon("open_in_new")}<span class="sr">(새 탭)</span></a>')


def _room_state(conn, iid):
    """창이 그릴 계정 여유. 그 PC 의 계정이 관제소가 쓴 양을 모르는 것이면(`acctroom.strange`, 이슈 #20676) `unknown` 이 아니라 `strange` 다 — 읽힐
    날이 없어 서버가 예약을 받고 배치가 안 기다리고 띄운다(`resvact._write_room`)."""
    pc = launchgate.acct_pc(conn, iid)
    st = launchgate.room_state(conn, pc=pc, iid=iid, model=launchgate.model_of(conn, iid, "date"))
    return st._replace(state="strange") if st.state == "unknown" and launchgate.acctroom.strange(pc) else st


def _status(st):
    """창 맨 위 계정 여유 상태 줄(판단 34) — 수는 늘 쓴 양이다(판단 12). 둘째 줄 끝에 늘 「설정에서 바꾸기」(새 탭)."""
    rule = f"어느 때를 골라도 그때 {st.floor}% 이상 썼으면 미뤘다가 돌아오면 띄운다(모든 자동 띄우기의 기준)."
    if st.state == "unknown":
        cls, ic, head = "warn", "data_usage", "<b>계정 사용량을 못 읽는다</b>"
        rule = f"정한 때에 그래도 못 읽으면 여유를 보지 않고 띄운다. 「{ROOM_ROW}」은 읽힐 때까지 기다린다."
    elif st.state == "strange":
        cls, ic, head = "warn", "data_usage", "<b>이 PC 의 계정은 쓴 양을 알 수 없다</b>"
        rule = "어느 때를 골라도 여유를 보지 않고 띄운다."
    elif st.state == "off":
        cls, ic, head = "warn", "token", "<b>계정 여유 기준이 꺼져 있다</b>"
        rule = "정한 때에 여유를 보지 않고 띄운다."
    else:
        full, reset = st.state == "full", _reset(st)
        cls, ic = ("warn" if full else "ok"), "token"
        head = (f'<b>{"계정 여유 없음" if full else "계정 여유 있음"}</b> {ui.esc(st.name)} 이번 주 {st.pct}% 씀'
                + (f" · {reset} 초기화" if full and reset else ""))
    return (f'<div class="rsv-st {cls}" role="status">{ui.icon(ic)}<div><p>{head}</p>'
            f'<p class="d">{ui.esc(rule)} {_set_link()}</p></div></div>')


def _room_desc(st, cur, now):
    """계정 여유 줄 덧글(설계 7절) — `cur` 는 지금 예약이 이 줄인가. web/resv.js `roomDesc` 와 같은 글."""
    nxt, tick = resvtime.next_tick(now), resvtime.TICK_MIN
    if st.state == "unknown":
        return f"사용량이 읽히고 {st.floor}% 밑이면 {tick}분 안에 뜬다" if cur else "사용량을 못 읽어 고를 수 없다"
    if st.state == "strange":
        return f"쓴 양을 알 수 없는 계정이라 기다리지 않고 다음 차례 {nxt} 에 뜬다"
    if st.state == "off":
        return f"다음 차례 {nxt} 에 뜬다" if cur else "계정 여유 기준이 꺼져 있어 고를 수 없다"
    if st.state == "full":
        reset = _reset(st)
        return "시각 없이 — " + (f"늦어도 {reset} 초기화 뒤 " if reset else f"{st.floor}% 밑이 되면 ") + f"{tick}분 안에 뜬다"
    return f"시각 없이 — 지금 여유가 있어 다음 차례 {nxt} 에 뜬다"


def _say(st, room, day, hm, targets, early_off, now):
    """「결국 언제 뜨나」 한 문장(판단 35) — 때, 더 일찍, 계정 여유 막이. web/resv.js `say` 와 같은 글."""
    tick, nxt = resvtime.TICK_MIN, resvtime.next_tick(now)
    if room:
        if st.state == "unknown":
            return f"사용량이 읽히고 {st.floor}% 밑이면 {tick}분 안에 뜬다."
        if st.state == "strange":
            return f"쓴 양을 알 수 없는 계정이라 기다리지 않고 다음 차례 {nxt} 에 뜬다."
        if st.state == "off":
            return f"계정 여유 기준이 꺼져 있어 다음 차례 {nxt} 에 뜬다."
        if st.state == "full":
            reset = _reset(st)
            return f"쓴 양이 {st.floor}% 밑이 되면(초기화나 계정 전환) {tick}분 안에 뜬다" + (f" — 늦어도 {reset} 뒤" if reset else "") + "."
        return f"지금 여유가 있어 다음 차례 {nxt} 에 뜬다."
    out = f"{resvtime.text(day, hm)} 부터 {tick}분 안에 뜬다."
    if targets and not early_off:
        says = condwake.describe_all(targets)
        out += (f" 그 전이라도 {says} 뒤 {resvtime.EARLY_TICK_MIN}분 안에 뜬다." if len(targets) == 1 else
                f" 그 전이라도 다음이 모두 끝나면 {resvtime.EARLY_TICK_MIN}분 안에 뜬다: {says}.")
    if st.state == "unknown":
        out += " 그때도 사용량을 못 읽으면 여유를 보지 않고 띄운다."
    elif st.state not in ("off", "strange"):
        out += f" 그때 {st.floor}% 이상 썼으면 여유가 돌아올 때까지 미룬다."
    return out


def _engine_warns(now=None):
    """(경고 글들, 머지 워커 멈춤) — 타이머 캐시(`timers.read_cache`)만 읽는다. 캐시가 없으면 모른다(아무 말도 안 한다). 배치 tick 이
    30분 넘게 안 돌았으면 경고, 머지 워커 칸이 없거나 꺼졌거나 15분 넘게 안 돌았으면 「더 일찍」은 안 본다(설계 7절)."""
    cache = timers.read_cache()
    at = cache.get("at")
    if not at:
        return [], False
    now = time.time() if now is None else now
    warns = []
    if now - at > STALE_BATCH_S:
        warns.append(f"배치 tick 이 {time.strftime('%H:%M', time.localtime(at))} 뒤로 안 돌았다 — 정한 때도 계정 여유도 안 뜬다")
    mw = (cache.get("units") or {}).get("merge-worker")
    last = (mw or {}).get("last_at")
    off = mw is None or mw.get("state") in ("missing", "off") or not last or now - last > STALE_MW_S
    return warns, off


def _first_pick(conn, p, st):
    """처음 고른 줄 — 변경 창은 지금 예약, 걸기 창은 설정 「예약 창 처음 고를 줄」이 room 이고 여유가 없으면 계정 여유, 아니면 내일(판단 10)."""
    if p.room is not None:
        return "room"
    if p.fix.kind == "edit" and p.old is not None:
        return "pick"
    return "room" if defaults.get(conn, "resv.first_pick") == "room" and st.state == "full" else "d1"


def _when(p, conn, st, pick, hm):
    """「언제」 — 계정 여유 줄, 시각 칸, 오늘·내일·한 주 뒤·4주 뒤, 날짜 고르기(판단 2). (HTML, 고른 날짜 — 계정 여유면 "")."""
    c, now = p.c, _now_s(p)
    day = _dt.date.fromisoformat(c.today)
    busy = _booked(conn, c.row["id"])
    cur = p.old.at if p.fix.kind == "edit" and p.old is not None else (day + _dt.timedelta(days=1)).isoformat()
    keep = p.old is not None and not p.old.past

    def said(at):
        return diagnose.at_text(at, hm) + (f" · 그날 예약 {busy[at]}건" if at in busy else "")

    def label(value, name, text, on, *, off=False, attr="", cls="", icon=""):
        k = " ".join(x for x in (cls, "off" if off else "") if x)
        return (f'<label{f" class={chr(34)}{k}{chr(34)}" if k else ""}><input type="radio" name="at" value="{value}"'
                f'{" checked" if on else ""}{" disabled" if off else ""}>{ui.icon(icon) if icon else ""}<span><span class="n">{name}</span> '
                f'<span class="d"{attr}>{ui.esc(text)}</span></span></label>')
    room_cur = p.room is not None
    rows = label("room", ROOM_ROW, _room_desc(st, room_cur, now), pick == "room", off=st.state in ("unknown", "off") and not room_cur,
                 attr=" data-rs-room", cls="room", icon="token")
    rows += ('<div class="rsv-time"><label for="rsv-tm">시각</label><input type="text" id="rsv-tm" name="time" inputmode="numeric" '
             f'autocomplete="off" spellcheck="false" maxlength="5" aria-describedby="rsv-tm-d" value="{ui.esc(hm)}">'
             f'<span class="d" id="rsv-tm-d" data-rs-tmd>{TIME_ROOM if pick == "room" else TIME_NOTE}'
             f'<span class="kb">{"" if pick == "room" else TIME_KEYS}</span></span>'
             f'<p class="errrow" data-rs-err="time" hidden>{ui.icon("priority_high")}<span class="t"></span></p></div>')
    for name, n in QUICK:
        at = (day + _dt.timedelta(days=n)).isoformat()
        if n == 0:
            same = keep and (p.old.at, p.old.hm) == (at, hm)
            off = resvtime.too_early(at, hm, now, slack=False) and not same
            rows += label(at, name, f"{hm} 은 지났다 — 위 시각을 늦추면 고른다" if off else said(at), False, off=off, attr=" data-rs-d")
        else:
            rows += label(at, name, said(at), pick == "d1" and n == 1, attr=" data-rs-d")
    rows += label("pick", "날짜 고르기", said(cur) if pick == "pick" else "", pick == "pick", attr=" data-rs-day")
    rows += f'<div class="rsv-day"><input type="date" name="day" aria-label="날짜" value="{cur}" min="{day.isoformat()}"></div>'
    return (f'<fieldset class="dg-end"><legend>언제</legend><div class="opts">{rows}</div></fieldset>',
            "" if pick == "room" else cur if pick == "pick" else (day + _dt.timedelta(days=1)).isoformat())


def _early(targets, raw, hidden, early_off):
    """「더 일찍 띄울 조건」 접힘(판단 14) — 정한 때를 고를 때만 보인다."""
    v = condwake.describe_all(targets) if targets else ""
    top = next_view._warn_row(ui.esc(MW_OFF)) if early_off else ""
    return (f'<details class="rsv-early"{" hidden" if hidden else ""}><summary>{ui.icon("expand_more")}<span class="n">더 일찍 띄울 조건</span>'
            f'<span class="{"v" if v else "d"}" data-rs-ev>{ui.esc(v or "다른 이슈·머지가 끝나면")}</span></summary>'
            f'<div class="in">{top}<label for="rsv-early">끝나면 고른 때 전이라도 띄운다</label>'
            f'<input type="text" id="rsv-early" name="early" autocomplete="off" spellcheck="false" aria-describedby="rsv-early-d" value="{ui.esc(raw)}">'
            f'<p class="errrow" data-rs-err="early" hidden>{ui.icon("priority_high")}<span class="t"></span></p>'
            f'<p class="help" id="rsv-early-d">{ui.esc(EARLY_HELP)}</p></div></details>')


def _book(conn, ctx, p, token, back):
    c, iid, edit = p.c, p.c.row["id"], p.fix.kind == "edit"
    now, st = _now_s(p), _room_state(conn, iid)
    warns, early_off = _engine_warns()
    pick = _first_pick(conn, p, st)
    hm = p.old.hm if edit and p.old is not None else defaults.get(conn, "resv.default_time")
    when, at = _when(p, conn, st, pick, hm)
    old_cond = p.room.cond if p.room is not None else p.old.cond if p.old else ""
    cond = resvact.clean_cond(condwake.strip(old_cond))
    raw_early = "" if p.room is not None else condwake.mark_body(p.old.cond) if p.old else ""
    targets = condwake.parse(p.old.cond) if p.old and p.room is None else []
    was_text = next((a or b for name, a, b in p.fix.changes if name == "예약"), "")
    room = {"state": st.state, "pct": st.pct, "name": st.name, "floor": st.floor, "reset": _reset(st), "next": resvtime.next_tick(now)}
    other = f' data-other="{reserve.stamp(p.other)}" data-other-k="{p.other.pan}"' if p.other is not None else ""
    attrs = (f' data-mode="{"edit" if edit else "book"}" data-busy="{ui.esc(json.dumps(_booked(conn, iid)))}" data-min="{c.today}"{other}'
             f' data-was-text="{ui.esc(was_text)}" data-now="{now}" data-hm="{ui.esc(hm)}" data-room="{ui.esc(json.dumps(room, ensure_ascii=False))}"'
             f' data-was="{resvact.now_was(conn, c.row, p.old)}" data-was-early="{ui.esc(raw_early)}" data-was-cond="{ui.esc(cond)}"'
             f' data-keep="{1 if p.old is not None and not p.old.past else 0}" data-early-off="{1 if early_off else 0}"'
             f' data-tick="{resvtime.TICK_MIN}" data-early-tick="{resvtime.EARLY_TICK_MIN}"')
    # 「누르면 바뀌는 것」 — 예약 줄은 처음 고른 줄, 「더 일찍」은 조건이 있을 때만 보인다(판단 20), 「권한 확인 생략」은 제 줄(판단 38)
    to = ROOM_ROW if pick == "room" else None
    early_ts = condwake.fmt(targets).removeprefix(f"[{condwake.MARK}: ").removesuffix("]") if targets else raw_early
    rows, perms = [], False
    for name, a, b in p.fix.changes:
        if name == "예약":
            if to and not edit:
                b = to
            rows += [(name, a, b), ("더 일찍", "", f"{early_ts} 그대로" if early_ts else "없음")]
            continue
        if name == "뜨는 것" and b.endswith(" · 권한 확인 생략"):
            b, perms = b.removesuffix(" · 권한 확인 생략"), True
        rows.append((name, a, b))
    if edit:
        rows.append(("먼저 잴 것", "", "그대로"))
    say = _say(st, pick == "room", at, hm, targets, early_off, now)
    tails = {"예약": f'<span class="say" data-rs-say>{ui.esc(say)}</span>',
             "뜨는 것": '<span class="sub"><b>권한 확인 생략</b> · 세션 발사 기본값</span>' if perms else ""}
    chg = next_view.dg_changes(ctx, p.fix._replace(changes=tuple(rows)), False, tails=tails)
    if not early_ts:
        chg = chg.replace("<dt>더 일찍</dt><dd data-rs-early>", "<dt hidden>더 일찍</dt><dd data-rs-early hidden>", 1)
    warn = [f"그때가 와도 안 뜬다 — {p.stop}"] if p.stop else []
    if warn and recheck.on(c.row) and p.stop == recheck.held_why(c.row, c.today):      # 이슈 #20147 규칙 라
        warn[0] += ". 먼저 날짜를 지운다"
    if _keeps(p):
        warn.append(f"오늘 {_hm(p)} 은 지났다. 날짜를 그대로 두면 {reserve.NEXT}에 뜬다")
    if p.room is None and tracker.in_line(c.row):
        warn.append(HELD_API if tracker.WAIT_API_TAG in chain_state._tags(c.row) else HELD_ACCT)
    if ctx.get("live"):
        warn.append("지금 세션이 살아 있다. 그때까지 살아 있으면 새로 띄우지 않고 그 세션에 전한다")
    warn += [x for x in (diagnose._pf_block(c),) if x] + warns
    label = (diagnose.WINDOW["edit"] if edit else f"{ROOM_ROW} 예약" if pick == "room" else f"{diagnose.at_text(at, hm)} 예약")
    note = (f'<p class="rsv-fnote" data-rs-fnote{" hidden" if pick == "room" else ""}>{ui.icon("data_usage")}<span>{UNKNOWN_NOTE}</span></p>'
            if st.state == "unknown" else "")
    body = (when + _early(targets, raw_early, pick == "room", early_off)
            + '<label class="rsv-ck"><span>뜨면 먼저 잴 것(비워도 된다)</span>'
            f'<textarea name="cond" rows="2">{ui.esc(cond)}</textarea></label><p class="rsv-why">{WHY}</p>'
            + chg + "".join(next_view._warn_row(ui.esc(x)) for x in warn)
            + _foot(f'{note}<button type="submit" class="btn sm" data-rs-go>{ui.icon("event")} <span data-rs-lab>{ui.esc(label)}</span></button>'))
    out = _status(st) + _form(conn, iid, token, "book", p, back, body, attrs)
    if edit:
        href = next_view.window_href(iid, "cancel", back)
        out += (f'<a class="rsv-cx" href="{ui.esc(ui.addr(href))}" data-resv>{ui.icon("event_busy")} '
                "예약 취소 — 내가 띄울 때까지 안 뜬다</a>")
    return out


def _now(ctx, p, token, back):
    """`back` 은 화면 주소고 띄우기 폼은 그 이름을 받는다(`flow.back_loc`) — 옛 「지금」 화면과 차례별 목록은 띄운 뒤 이슈 화면에 남는다."""
    rows = list(p.fix.changes)
    if p.old is not None and p.old.pan and p.c.kind == "resv":
        at = next(i for i, x in enumerate(rows) if x[0] == "예약")
        rows.insert(at + 1, ("", "", LEDGER_NOTE))
    lead = ""
    if p.c.kind == "wait":
        lead = f"{next_view.turn_text(ctx)[0]} — 그때를 기다리지 않고 바로 띄운다"
    elif p.old is not None and not p.old.past:
        lead = f"{diagnose.at_text(p.old.at, p.old.hm)} 을 기다리지 않고 바로 띄운다"
    n = next_view._round_no(ctx)
    label = ("그래도 " if ctx.get("pf_seen") else "") + f"지금 {n}회차 띄우기"
    btn = next_view._launch_btn(ctx, token, label, back={"/": flow.NOW_BACK, "/issues": flow.BACK}.get(back, back))
    return ((f'<p class="rsv-why">{ui.esc(lead)}.</p>' if lead else "")
            + next_view.dg_changes(ctx, p.fix._replace(changes=tuple(rows)), False) + next_view._warn_rows(ctx) + next_view._fail_row(ctx)
            + _foot(btn))


def _cancel(conn, ctx, p, token, back):
    body = next_view.dg_changes(ctx, p.fix, False) + _foot(
        f'<button type="submit" class="btn sm danger" data-rs-go>{ui.icon("event_busy")} <span data-rs-lab>예약 취소</span></button>')
    return _form(conn, p.c.row["id"], token, "cancel", p, back, body)


def window(conn, row, ctx, do, *, token, back="", today=None, now=None):
    """창 하나의 HTML — 뿌리 `.rsv-in`. `back` 은 거른 화면 주소이고 비면 그 이슈로 돌아간다."""
    p = diagnose.plan(conn, row, ctx, do, today=today, now=now)
    iid = row["id"]
    if not p.fix.changes:
        text, href, icon, word = p.gone or (p.fix.hint, "", "", "")
        if href.startswith(f"/issues/{iid}/"):
            href += "&back=" + urllib.parse.quote(back, safe="/") if back else ""
        nxt = (f'<a class="rsv-next" href="{ui.esc(ui.addr(href))}"{" data-resv" if "/resv?" in href else ""} data-rs-next>'
               f'{ui.icon(icon)} {ui.esc(word)}</a>') if href else ""
        body = f'<p class="rsv-no">{ui.esc(text)}</p>{nxt}'
    elif do == "now":
        body = _now(ctx, p, token, back)
    elif do == "cancel":
        body = _cancel(conn, ctx, p, token, back)
    else:
        body = _book(conn, ctx, p, token, back)
    return (f'<div class="rsv-in" data-rs="{iid}"><div class="rsv-h"><div><p class="rsv-k">{diagnose.WINDOW[do]}</p>'
            f'<h2 id="rsv-t" tabindex="-1"><span class="num">#{iid}</span> {ui.esc(row["title"])}</h2></div>'
            f'<a class="rsv-x" data-rs-x href="{ui.esc(ui.addr(back or f"/issues/{iid}"))}">닫기</a></div>{body}</div>')


def _back(raw):
    return issues.safe_back(raw) if raw else ""


def render(token, iid, do, back, *, frag=False):
    """`GET /issues/<N>/resv` — (코드, HTML). 없는 이슈는 404, 실패는 500 이고 조각이면 한 줄 글이다."""
    def out(code, html, title="예약"):
        if frag:
            return code, html
        return code, ui.page(title, f'<div class="card rsv-pg">{html}</div><script>{ui.RESV_JS}</script>', active="/issues")
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None or row["kind"] in tracker.HIDDEN_KINDS:
                return out(404, '<p class="dgn-fail">없는 이슈다</p>')
            do = do if do in diagnose.WINDOW else _default(conn, row)
            # 지금 띄우기는 본문 자원을 지금 잰다 — 경고를 보고 누르는 자리다. 나머지는 머리 줄이 재 둔 것만 본다
            got, _frag = next_view._prep(conn, iid, measure=do == "now", force_pf=do == "now", diag=False)
            html = window(conn, got["issue"], got["launch"], do, token=token, back=_back(back))
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        print(f"[resv_view] 예약 창 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return out(500, f'<p class="dgn-fail">{ui.esc(f"예약 창을 읽지 못했다 — {type(e).__name__}")}</p>')
    return out(200, html, diagnose.WINDOW[do])


def handle_post(iid, form):
    """`POST /issues/<N>/resv` — `act`(book·cancel), `at`(날짜·`room`, `pick` 이면 `day`), `time`(시각, 정규화 전 글도 받는다), `early`(「더 일찍
    띄울 조건」 칸 — 안 보내면 지금 표지 그대로), `cond`, `was`(창을 그릴 때의 예약 — `YYYY-MM-DDTHH:MM`·`room`·""), `back`. `at=room` 이면
    `time`·`early` 는 안 본다. `fmt=json` 이면 `{"ok", "said", "field"}`(`field` 는 거절을 세울 칸 `time`·`early`), 아니면 성공은 돌아갈
    화면으로 302 이고 거절은 까닭 화면이다. 검사와 쓰기는 `resvact` 다(이슈 #20485 3-2)."""
    def f(name):
        return (form.get(name) or [""])[0]
    as_json, act = f("fmt") == "json", f("act")
    try:
        conn = tracker.connect()
        try:
            if act == "book":
                at = f("day") if f("at") == "pick" else f("at")
                early = f("early") if "early" in form else None
                code, said = resvact.book(conn, iid, at, f("cond"), was=f("was"), hm=f("time"), early=early)
            elif act == "cancel":
                code, said = resvact.cancel(conn, iid, was=f("was"))
            else:
                code, said = 400, f"모르는 동작이다. {resvact.SAME}"
        finally:
            conn.close()
    except sqlite3.Error as e:
        return issues._state_db_fail(e, as_json)
    if code == 200:
        sessionlist.drop_list_cache()
    if as_json:
        return issues._state_json(code, code == 200, said, field=getattr(said, "field", ""))
    back = _back(f("back"))
    if code == 200:
        return 200, "", back or f"/issues/{int(iid)}#launch"
    return code, ui.page("예약", ui.alert("예약을 바꾸지 않았다", said) + ("" if code == 404 else issues._back_card(iid)), active="/issues"), ""
