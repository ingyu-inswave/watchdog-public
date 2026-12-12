"""예약 창(이슈 #20018 판 4, 계획 `specs/2026-12-07-reserve-diagnose-pan4-plan.md` 「화면」) — 예약 띄우기(`book`)·예약 변경(`edit`)·지금
띄우기(`now`)·예약 취소(`cancel`).

`GET /issues/<N>/resv?do=<동작>[&back=<돌아갈 화면>]` 은 화면 한 장이고 `&frag=1` 은 web/resv.js 가 창에 싣는 조각이다 — 내용은 같다. 읽기만
한다. 무엇이 바뀌는지와 할 수 있는지는 `diagnose.plan` 이 정하고 여기는 그린다. 걸고 바꾸고 취소하는 것은 `POST /issues/<N>/resv`
(`resvact`), 지금 띄우기는 머리 줄과 같은 `POST /issues/<N>/session` 이다."""
import datetime as _dt
import json
import sqlite3
import sys

import diagnose
import flow
import issues
import next_view
import recheck
import reserve
import resvact
import sessionlist
import tracker
import ui

# 빠른 선택 — 실제로 건 날짜의 간격(하루 안 13, 7~8일 4, 23~28일 4, 모두 23)을 따랐다(시안 판단 24)
QUICK = (("내일", 1), ("한 주 뒤", 7), ("4주 뒤", 28))
WHY = f"관제소는 날짜만 보고 아침 {reserve.WAKE_AT} 에 띄운다. 적은 것은 뜬 세션이 먼저 재고, 아직이면 날짜를 다시 잡는다."
LEDGER_NOTE = "뜬 세션이 판을 끝내거나 날짜를 바꾸면 그 예약도 따라 바뀐다"


def _default(conn, row):
    """`do` 없이 연 주소 — 예약이 없으면 걸기, 날짜 예약이면 변경, 사건 예약이면 취소."""
    old = reserve.of(conn, row)
    return "edit" if old and not old.past else "cancel" if resvact.waits_of(row) and old is None else "book"


def _booked(conn, iid):
    """날짜 → 그날 예약 수(이 이슈는 뺀다). 깨우기에 동시 상한이 없어 몰린 날을 알고 고르게 한다."""
    out = {}
    for r in conn.execute("SELECT id, state, body, resv_at FROM issue_task WHERE state IN ('open','doing') AND id<>?", (iid,)):
        at = reserve.row_date(r)
        if at:
            out[at] = out.get(at, 0) + 1
    return out


def _form(iid, token, act, p, back, inner, attrs=""):
    return (f'<form class="rsv-f" action="{ui.addr(f"/issues/{iid}/{next_view.RESV_ACTION}")}" method="post" data-rs-do="{act}"{attrs}>'
            + ui.hidden("token", token) + ui.hidden("act", act) + ui.hidden("was", p.old.at if p.old else "") + ui.hidden("back", back)
            + inner + "</form>")


def _foot(btn):
    return f'<div class="rsv-foot">{btn}</div>'


def _keeps(p):
    """08:00 이 지났는데 안 뜬 오늘 예약의 변경 창인가 — 오늘을 새로 고를 수는 없어도 그대로 둘 수는 있다(`resvact.bad_day`)."""
    return p.fix.kind == "edit" and not p.old.past and p.old.at == p.c.today and p.c.now.strftime("%H:%M") >= reserve.WAKE_AT


def _when(p, conn):
    """「언제」 — 빠른 선택 셋과 날짜 고르기. 걸기는 내일이, 변경은 지금 날짜가 골라진 채다. (HTML, 폼 속성, 골라 둔 날짜)."""
    c, edit = p.c, p.fix.kind == "edit"
    day = _dt.date.fromisoformat(c.today)
    first = day if _keeps(p) else day + _dt.timedelta(days=1 if c.now.strftime("%H:%M") >= reserve.WAKE_AT else 0)
    busy = _booked(conn, c.row["id"])

    def said(at):
        return diagnose.at_text(at) + (f" · 그날 예약 {busy[at]}건" if at in busy else "")

    def label(value, name, text, on, attr=""):
        return (f'<label><input type="radio" name="at" value="{value}"{" checked" if on else ""}><span><span class="n">{name}</span> '
                f'<span class="d"{attr}>{ui.esc(text)}</span></span></label>')
    rows = ""
    for name, n in QUICK:
        at = (day + _dt.timedelta(days=n)).isoformat()
        rows += label(at, name, said(at), not edit and n == 1)
    cur = p.old.at if edit else (day + _dt.timedelta(days=1)).isoformat()
    rows += label("pick", "날짜 고르기", said(cur) if edit else "", edit, " data-rs-day")
    rows += f'<div class="rsv-day"><input type="date" name="day" aria-label="날짜" value="{cur}" min="{first.isoformat()}"></div>'
    attrs = f' data-busy="{ui.esc(json.dumps(busy))}" data-min="{first.isoformat()}"'
    if p.other is not None:
        attrs += f' data-other="{p.other.at}" data-other-k="{p.other.pan}"'
    return f'<fieldset class="dg-end"><legend>언제</legend><div class="opts">{rows}</div></fieldset>', attrs, cur


def _book(conn, ctx, p, token, back):
    c, iid, edit = p.c, p.c.row["id"], p.fix.kind == "edit"
    when, attrs, at = _when(p, conn)
    cond = resvact.clean_cond(p.old.cond) if p.old else ""
    was = next((a or b for name, a, b in p.fix.changes if name == "예약"), "")
    attrs += f' data-was-text="{ui.esc(was)}"' + (f' data-was-at="{p.old.at}" data-was-cond="{ui.esc(cond)}"' if edit else "")
    fix = p.fix._replace(changes=(*p.fix.changes, ("먼저 잴 것", "", "고치면 바뀐다"))) if edit else p.fix
    warn = [f"그날이 와도 안 뜬다 — {p.stop}"] if p.stop else []
    if warn and recheck.on(c.row) and p.stop == recheck.held_why(c.row, c.today):      # 이슈 #20147 규칙 라
        warn[0] += ". 먼저 날짜를 지운다"
    if _keeps(p):
        warn.append(f"오늘 {reserve.WAKE_AT} 은 지났다. 날짜를 그대로 두면 다음 {reserve.WAKE_AT} 차례다")
    if ctx.get("live"):
        warn.append("지금 세션이 살아 있다. 그날까지 살아 있으면 새로 띄우지 않고 그 세션에 전한다")
    warn += [x for x in (diagnose._pf_block(c),) if x]
    label = diagnose.WINDOW["edit"] if edit else f"{diagnose.at_text(at)} 예약"
    body = (when + '<label class="rsv-ck"><span>뜨면 먼저 잴 것(비워도 된다)</span>'
            f'<textarea name="cond" rows="2">{ui.esc(cond)}</textarea></label><p class="rsv-why">{WHY}</p>'
            + next_view.dg_changes(ctx, fix, False) + "".join(next_view._warn_row(ui.esc(x)) for x in warn)
            + _foot(f'<button type="submit" class="btn sm" data-rs-go>{ui.icon("event")} <span data-rs-lab>{ui.esc(label)}</span></button>'))
    out = _form(iid, token, "book", p, back, body, attrs)
    if edit:
        out += _form(iid, token, "cancel", p, back, f'<button type="submit" class="rsv-cx" data-rs-go>{ui.icon("event_busy")} '
                                                    "예약 취소 — 그날 안 뜬다</button>")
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
        lead = f"{diagnose.at_text(p.old.at)} 을 기다리지 않고 바로 띄운다"
    n = next_view._round_no(ctx)
    label = ("그래도 " if ctx.get("pf_seen") else "") + f"지금 {n}회차 띄우기"
    btn = next_view._launch_btn(ctx, token, label, back={"/": flow.NOW_BACK, "/issues": flow.BACK}.get(back, back))
    return ((f'<p class="rsv-why">{ui.esc(lead)}.</p>' if lead else "")
            + next_view.dg_changes(ctx, p.fix._replace(changes=tuple(rows)), False) + next_view._warn_rows(ctx) + next_view._fail_row(ctx)
            + _foot(btn))


def _cancel(ctx, p, token, back):
    body = next_view.dg_changes(ctx, p.fix, False) + _foot(
        f'<button type="submit" class="btn sm danger" data-rs-go>{ui.icon("event_busy")} 예약 취소</button>')
    return _form(p.c.row["id"], token, "cancel", p, back, body)


def window(conn, row, ctx, do, *, token, back="", today=None, now=None):
    """창 하나의 HTML — 뿌리 `.rsv-in`. `back` 은 거른 화면 주소이고 비면 그 이슈로 돌아간다."""
    p = diagnose.plan(conn, row, ctx, do, today=today, now=now)
    iid = row["id"]
    if not p.fix.changes:
        body = f'<p class="rsv-no">{ui.esc(p.fix.hint)}</p>'
    elif do == "now":
        body = _now(ctx, p, token, back)
    elif do == "cancel":
        body = _cancel(ctx, p, token, back)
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
            if row is None or row["kind"] == "idea":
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
    """`POST /issues/<N>/resv` — `act`(book·cancel), `at`(날짜, `pick` 이면 `day`), `cond`, `was`(창을 그릴 때의 예약 날짜), `back`. `fmt=json` 이면
    `{"ok", "said"}`, 아니면 성공은 돌아갈 화면으로 302 이고 거절은 까닭 화면이다. 검사와 쓰기는 `resvact` 다."""
    def f(name):
        return (form.get(name) or [""])[0]
    as_json, act = f("fmt") == "json", f("act")
    try:
        conn = tracker.connect()
        try:
            if act == "book":
                code, said = resvact.book(conn, iid, f("day") if f("at") == "pick" else f("at"), f("cond"), was=f("was"))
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
        return issues._state_json(code, code == 200, said)
    back = _back(f("back"))
    if code == 200:
        return 200, "", back or f"/issues/{int(iid)}#launch"
    return code, ui.page("예약", ui.alert("예약을 바꾸지 않았다", said) + ("" if code == 404 else issues._back_card(iid)), active="/issues"), ""
