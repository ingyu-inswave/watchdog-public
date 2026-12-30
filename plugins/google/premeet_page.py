"""「지난번 이야기」 한 장, 기록과 고객 이름의 화면과 그 HTTP 자리(이슈 #20789) — 화면의 정본은
`specs/2026-12-29-premeet-20789-mockups/decisions.md` 이고 자료는 `premeet` 가 모은다.

글은 모두 서버가 그린다. `web/premeet.js` 는 접고 펴기, 판 열기, 치는 대로 거르기, 보내기, 몸(`#pm`) 갈아 끼우기만 한다. 고치면
`#pm` 의 `data-pm-frag` 가 가리키는 조각이 낸 같은 몸으로 갈아서, 고친 뒤와 새로 읽은 뒤가 어긋날 수 없다. 뜨는 판의 속은 `<template data-pm-tpl>` 에
들어 있고 데스크톱은 누른 자리 아래, 폰은 셸의 상세 시트에 뜬다.

회의록 제공자는 콘솔에만 실려 있어 장은 콘솔의 요청 스레드에서 만든다. 화면 밖 프로세스도 `plugin.py` 를 싣으므로
무거운 import 는 함수 안에 둔다. 토큰 검사는 콘솔의 플러그인 POST 어댑터가 한다."""
import contextlib
import datetime
import itertools
import json
import os
import sys
import urllib.parse

import customer_page
import plugin_registry
import repo_state
import ui

TITLE = "지난번 이야기"
LOG = "/assist/meet"
_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
_STATE = {"open": "대기", "doing": "진행 중", "hold": "보류"}
# 접기의 문턱 `(이만큼까지는 모두, 넘으면 이만큼만)` — 시안 판단 4·8·11. 하나를 감추려고 줄 하나를 더 세우지 않게 둘이 다르다
DECISIONS, UNKNOWN, MAILS = (4, 3), (5, 4), (4, 3)


def _web(name):
    with open(os.path.join(_WEB, name), encoding="utf-8", newline="") as f:
        return f.read()


CSS = _web("premeet.css")
JS = _web("premeet.js")


# ── 글 조각 ────────────────────────────────────────────────────────────

def _jo(*bits):
    return " · ".join(b for b in bits if b)


def _particle(word, a, b):
    """조사만 — 낱말이 「」 안에 있으면 닫는 괄호가 조사 앞에 선다."""
    return repo_state.josa(word, a, b)[len(word):].strip()


def _at(iso):
    try:
        return datetime.datetime.fromisoformat(iso)
    except ValueError:
        return None


def _date(iso, now):
    """「12월 18일」, 해가 다르면 해까지. 못 읽으면 원문."""
    at = _at(iso)
    if at is None:
        return iso
    return ("" if at.year == _at(now).year else f"{at.year}년 ") + f"{at.month}월 {at.day}일"


def _day(iso, now):
    """가까운 날은 어제·오늘·내일로."""
    at = _at(iso)
    near = at and {-1: "어제", 0: "오늘", 1: "내일"}.get((at.date() - _at(now).date()).days)
    return near or _date(iso, now)


def _when(ev, now):
    if ev["allday"]:
        return f"{_day(ev['start'], now)} 종일"
    return f"{_day(ev['start'], now)} {ev['start'][11:16]} ~ {ev['until'][11:16]}"


def near(when, now):
    """`gcal.py list` 의 때 글을 이 화면의 말로(「오늘 14:00 ~ 15:00」). 모르는 꼴이면 그대로 둔다."""
    import premeet
    try:
        start, until, allday = premeet.parse_when(when)
    except ValueError:
        return when
    return _when({"start": start, "until": until, "allday": allday}, now)


def _mail_when(iso, now):
    day = _day(iso, now)
    return iso[11:16] if day == "오늘" else f"{day} {iso[11:16]}" if day == "어제" else day


def _row(url, text, meta, *, out=False, mark=""):
    """누르면 가는 한 줄. 갈 곳이 없으면 글만 선다."""
    inner = f'{ui.esc(text)}<span class="pm-meta">{mark}{ui.esc(meta)}</span>'
    if not url:
        return f'<div class="pm-row">{inner}</div>'
    tab = ' target="_blank" rel="noopener"' if out else ""
    return f'<a class="pm-row" href="{ui.esc(ui.addr(url))}"{tab}>{inner}</a>'


def _card(title, meta="", body="", *, end="", attrs=""):
    return (f'<section class="card pm-card"{attrs}><div class="pm-sh"><h3>{title}</h3>'
            f'<span class="pm-meta">{ui.esc(meta)}</span>{end}</div>{body}</section>')


def _flat(title, said, *, end="", attrs=""):
    """빈 절 — 없는 것이 자리를 차지하지 않게 한 줄이다."""
    return f'<section class="card pm-card pm-flat"{attrs}><h3>{title}</h3><span class="pm-mut">{ui.esc(said)}</span>{end}</section>'


def _fold(key, more, less, inner, *, tag="div", under=False):
    """접힌 자리와 그 단추. 목록의 나머지는 단추 위에 펴지고(단추가 끝에 남는다), 통째로 접힌 것(`under`)은 단추 아래에 펴진다."""
    btn = (f'<button type="button" class="pm-fold" data-pm-fold aria-expanded="false" aria-controls="pm-f-{key}" data-less="{less}">'
           f'<span>{more}</span>{ui.icon("expand_more")}</button>')
    box = f'<{tag} class="pm-more" id="pm-f-{key}" hidden>{inner}</{tag}>'
    return btn + box if under else box + btn


def _cut(rows, limit):
    """`(보일 것, 접을 것)`."""
    whole, some = limit
    return (rows, []) if len(rows) <= whole else (rows[:some], rows[some:])


def _undo(kind, key, cls="pm-txb"):
    return (f'<button type="button" class="{cls}" data-pm-fix="{kind}" data-key="{ui.esc(key)}" data-to="" data-undo="">'
            f'{ui.icon("undo")}되돌리기</button>')


def _changed(repeats):
    return "다음 회차에도 이어진다" if repeats else "이 일정을 바꿨다"


def _done_line(said, undo):
    return f'<div class="card pm-card pm-line" role="status">{ui.icon("check_circle")}<span>{ui.esc(said)}</span>{undo}</div>'


# ── 뜨는 판 ────────────────────────────────────────────────────────────

def _tpl(name, label, inner):
    return f'<template data-pm-tpl="{ui.esc(name)}"><div class="pm-pan" data-label="{ui.esc(label)}">{inner}</div></template>'


def _panel_head(title, meta):
    return f'<div class="pm-shd shead"><h2>{ui.esc(title)}</h2><p class="pm-meta">{ui.esc(meta)}</p></div>'


def _pick(icon, text, meta="", attrs=""):
    small = f'<span class="pm-meta">{ui.esc(meta)}</span>' if meta else ""
    return f'<button type="button" class="pm-mi"{attrs}>{icon or "<span></span>"}<span>{ui.esc(text)}{small}</span></button>'


def pick_panel(ev, cid, why, customers, now, name="pick", undo=("cust", "")):
    """고객을 고르는 판의 틀(`data-pm-tpl="<name>"`). `cid` 는 지금 고객(0 이면 없음), `customers` 는 `premeet.choices` 의 줄이다. `undo` 는
    되돌리기를 세울 자리 둘이다 — 고객을 골랐을 때와 고객 일정이 아니라고 했을 때."""
    key = f' data-pm-fix="event" data-key="{ui.esc(ev["id"])}"'
    rows = ""
    for c in sorted(customers, key=lambda c: c["id"] != cid):
        on = c["id"] == cid
        rows += _pick(ui.icon("check") if on else "", c["name"], f"지난 회의 {_date(c['last'], now)}" if c["last"] else "회의록 없음",
                      f' data-find="{ui.esc(" ".join((c["name"], *c["aliases"])))}" aria-pressed="{"true" if on else "false"}"'
                      + (" data-pm-shut" if on else f'{key} data-to="{c["id"]}" data-undo="{ui.esc(undo[0])}"'))
    foot = ""
    if why in ("hand", "not"):
        foot += _pick(ui.icon("undo"), "제목으로 알아본 대로 되돌리기", attrs=f'{key} data-to="" data-undo=""')
    if why != "not":
        foot += _pick(ui.icon("event_busy"), "고객 일정이 아니다", "지난번 이야기를 붙이지 않는다", f'{key} data-to="0" data-undo="{ui.esc(undo[1])}"')
    foot += f'<a class="pm-mi" href="{ui.addr(LOG)}?tab=names" data-pm-names>{ui.icon("edit")}<span>고객을 더하거나 이름 고치기</span></a>'
    said = "되풀이하는 일정이라 고르면 다음 회차에도 이어진다" if ev["repeats"] else "고르면 이 일정에만 걸린다"
    return _tpl(name, "어느 고객의 일정인가", _panel_head("어느 고객의 일정인가", said)
                + f'<div class="pm-fi">{ui.icon("filter_list")}<input type="search" data-pm-q placeholder="고객 이름 찾기" '
                  'aria-label="고객 이름 찾기" autocomplete="off" enterkeyhint="done"></div>'
                + f'<div class="pm-lst">{rows}<p class="pm-none"{" hidden" if rows else ""}>맞는 고객이 없다. 아래에서 고객을 더할 수 있다.</p></div>'
                + f'<div class="pm-pf">{foot}</div>')


def _more(m, name, now):
    """회의록 줄 끝의 「더 보기」와 그 판."""
    label = "더 보기 — 이 회의록"
    return (f'<div class="pm-at"><button type="button" class="pm-ib" data-pm-open="mt:{ui.esc(m["id"])}" aria-haspopup="dialog" '
            f'aria-expanded="false" aria-label="{label}"{ui.tip(label)}>{ui.icon("more_horiz")}</button></div>'
            + _tpl(f"mt:{m['id']}", "이 회의록", _panel_head(m["title"], _jo(_date(m["at"], now), m["who"]))
                   + f'<div class="pm-pf"><a class="pm-mi" href="{ui.esc(ui.addr("/meetings/" + m["id"]))}">{ui.icon("description")}<span>회의록 열기</span></a>'
                   + _pick(ui.icon("delete_outline"), f"{name} 회의록이 아니다", "이 고객에게서 뺀다. 회의록은 지워지지 않는다",
                           f' data-pm-fix="meeting" data-key="{ui.esc(m["id"])}" data-to="0" data-undo="mt:{ui.esc(m["id"])}"') + "</div>"))


# ── 절 ─────────────────────────────────────────────────────────────────

def _head(ev, now):
    return (f'<header class="pm-head"><h2>{ui.esc(ev["title"])}</h2>'
            f'<p>{ui.esc(_jo(_when(ev, now), "끝났다" if ev["past"] else "", ev["place"]))}</p></header>')


def _undecided(v):
    """고객을 못 정한 까닭 — 이름이 없거나 둘 이상이다."""
    names = v["names"]
    return f"고객이 {'둘' if len(names) == 2 else f'{len(names)}곳'}이다. {', '.join(names)}" if names else "제목에 고객 이름이 없다"


def _why(v):
    """왜 이 고객으로 보았나 — 표지이면서 바꾸는 자리다."""
    name, said = v["customer"]["name"] if v["customer"] else "고객 고르기", "직접 골랐다"
    if v["why"] == "title":
        said = f"제목의 「{v['word']}」{_particle(v['word'], '을', '를')} 보고 골랐다"
    elif v["why"] in ("none", "two"):
        said = _undecided(v)
    elif v["why"] == "not":
        name = "고객 일정이 아니다"
    return ('<div class="pm-at pm-whyat"><button type="button" class="pm-why" data-pm-open="pick" data-pact="cust" aria-haspopup="dialog" '
            f'aria-expanded="false"><span><b>{ui.esc(name)}</b> <span class="pm-meta">{ui.esc(said)}</span></span>{ui.icon("expand_more")}'
            '</button></div>')


def _not(ev):
    more = " 다음 회차도 알림에는 제목과 시각만 간다." if ev["repeats"] else ""
    return ('<section class="card pm-card pm-empty"><p>이 일정에는 지난번 이야기를 붙이지 않는다.' + more + '</p>'
            + _undo("event", ev["id"], "pm-out") + "</section>")


def _after(a):
    left = f'<b class="pm-need">고를 것 {a["left"]}건</b>' if a["left"] else ""
    return (f'<section class="card pm-card"><a class="pm-row pm-ic" href="{ui.esc(ui.addr("/meetings/" + a["id"] + ("#pick" if a["left"] else "")))}">'
            f'{ui.icon("description")}<span>이번 회의록이 정리됐다<span class="pm-meta">{left}</span></span>{ui.icon("chevron_right")}</a></section>')


def _last(v, now):
    m, name = v["last"], v["customer"]["name"]
    wait = f'<p class="card pm-card pm-flat pm-mut">{ui.esc(_date(v["pending"]["at"], now))} 회의록은 정리 중이다</p>' if v["pending"] else ""
    if m is None:
        # 회의록을 볼 수 없는 관제소에서는 「없다」고 말하지 않는다
        return wait or ("" if plugin_registry.PROVIDERS.get("meeting_sheet") is None else _flat("지난 회의", f"{name} 회의록은 아직 없다"))
    topic = m["topic"] or "주제가 적히지 않았다"
    shown, rest = _cut(m["decisions"], DECISIONS)
    li = ["".join(f"<li>{ui.esc(d)}</li>" for d in part) for part in (shown, rest)]
    body = f'<div class="pm-mt"><a href="{ui.esc(ui.addr("/meetings/" + m["id"]))}">{ui.esc(m["title"])}</a>'
    body += (f'<p class="pm-tp">{ui.esc(topic)}</p>' if topic != m["title"] else "") + "</div>"
    body += (f'<div class="pm-dec"><h4>정한 것</h4><ul>{li[0]}</ul></div>' if shown
             else '<p class="pm-dec pm-mut">정한 것은 따로 적혀 있지 않다</p>')
    if rest:
        body += _fold("dec", f"정한 것 {len(rest)}개 더", "정한 것 접기", li[1], tag="ul")
    return wait + _card("지난 회의", _jo(_date(m["at"], now), ui.ago(m["at"][:10], now=_at(now)), m["who"]), body,
                        end=_more(m, name, now), attrs=f' data-pm-long="mt:{ui.esc(m["id"])}"')


def _todo(t, last_at, now):
    old = f"{_date(t['at'], now)} 회의" if t["at"] != last_at else ""
    return _row(t["url"], t["text"], _jo(t["who"], t["note"], _STATE.get(t["state"], ""), old))


def _todos(v, now):
    if not v["last"]:
        return ""
    if not (v["open"] or v["unknown"] or v["done"]):
        return _flat("그때 하기로 한 것", "적힌 것이 없다")
    at, body = v["last"]["at"], ""
    if v["open"]:
        body += (f'<div class="pm-sub"><h4 class="pm-gh pm-need">{ui.icon("priority_high")}안 끝났다 {len(v["open"])}</h4>'
                 + "".join(_todo(t, at, now) for t in v["open"]) + "</div>")
    if v["unknown"]:
        shown, rest = ("".join(_todo(t, at, now) for t in part) for part in _cut(v["unknown"], UNKNOWN))
        body += f'<div class="pm-sub"><h4 class="pm-gh">끝났는지 적히지 않았다 {len(v["unknown"])}</h4>{shown}'
        body += (_fold("un", f"{len(v['unknown']) - UNKNOWN[1]}개 더", "접기", rest) if rest else "") + "</div>"
    if v["done"]:
        rows = "".join(_row(t["url"], t["text"], t["note"], mark=ui.icon("check_circle")) for t in v["done"])
        body += _fold("done", f"끝난 것 {len(v['done'])}건", "끝난 것 접기", rows, under=True)
    return _card("그때 하기로 한 것", body=body)


def _moved(at, now):
    day = _day(at, now)
    return f"{day} 움직임" if day in ("오늘", "어제") else f"{day}에 움직임"


def _issues(v, now):
    if not v["issues"]:
        return _flat("열린 이슈", "위의 것 말고는 없다" if v["issues_above"] else "없다")
    return _card("열린 이슈", body="".join(
        _row(f"/issues/{i['id']}", i["title"], _jo(f"#{i['id']}", _STATE.get(i["state"], ""), _moved(i["at"], now)))
        for i in v["issues"]))


def _again(attrs=' data-pact="mail"'):
    return f'<button type="button" class="pm-out" data-pm-mailgo{attrs}>{ui.icon("refresh")}다시 받기</button>'


def _mail_wait():
    """받는 중인 카드 — 스크립트가 `/fragment/premeet-mail` 의 카드로 갈아 끼우고, 관제소가 답하지 않으면 숨은 줄을 편다."""
    return _card("최근 메일", body=f'<p class="pm-fail pm-mut" role="status">{ui.icon("progress_activity")}메일을 받는 중이다. 몇 초 걸린다</p>'
                 f'<div class="pm-fail" hidden><p class="pm-bad" role="alert">{ui.icon("warning")}메일을 못 받았다. 관제소가 답하지 않았다</p>'
                 f'{_again("")}</div>', attrs=' data-pm-mail="load"')


def _mail(m, auto, now):
    """메일 카드. `auto` 는 받아 둔 것이 없을 때 저절로 받나다 — 끝난 일정은 받지 않는다. 옛 알림을 누를 때마다 바깥 망에 다녀올 까닭이 없다."""
    import premeet
    if m["state"] == "off":
        return ""
    if m["state"] == "none":
        return _mail_wait() if auto else _card("최근 메일", body=f'<div class="pm-fail">{_again()}</div>', attrs=" data-pm-mail")
    label = "다시 받기 — 최근 메일"          # 폰은 ＋ 의 칸이 이 단추를 대신 누른다
    icon = (f'<button type="button" class="pm-ib pm-pc" data-pm-mailgo data-pact="mail" aria-label="{label}"{ui.tip(label)}>'
            f'{ui.icon("refresh")}</button>')
    shown, rest = ("".join(_row(r["url"], r["title"], _jo("내가 보냄" if r["mine"] else f"{repo_state.josa(r['who'], '이', '가')} 보냄",
                                                        _mail_when(r["at"], now), f"{r['n']}통" if r["n"] > 1 else ""), out=True) for r in part)
                   for part in _cut(m["rows"], MAILS))
    if m["state"] == "ok" and not shown:
        return _flat("최근 메일", f"{m['days']}일 동안 온 것이 없다", end=icon, attrs=" data-pm-mail")
    body = shown + (_fold("mail", f"{len(m['rows']) - MAILS[1]}건 더", "접기", rest) if rest else "")
    if m["state"] == "fail":
        why = "" if m["err"] == premeet.MAIL_BROKE else f". {m['err']}"
        body = f'<div class="pm-fail"><p class="pm-bad">{ui.icon("warning")}메일을 못 받았다{ui.esc(why)}</p>{_again()}</div>' + body
    day = _day(m["at"], now) if m["at"] else ""
    return _card("최근 메일", f"{'' if day == '오늘' else day + ' '}{m['at'][11:16]}에 받아 둔 것" if day else "", body,
                 end=icon if m["state"] == "ok" else "", attrs=" data-pm-mail")


def _olds(v, now):
    rest = v["meetings"][1:]
    if not rest:
        return ""
    rows = "".join(f'<div class="pm-mrow" data-pm-long="mt:{ui.esc(m["id"])}">'
                   + _row("/meetings/" + m["id"], m["title"], _jo(_date(m["at"], now), m["who"])) + _more(m, v["customer"]["name"], now)
                   + "</div>" for m in rest)
    return f'<section class="card pm-card">{_fold("old", f"앞 회의록 {len(rest)}건", "앞 회의록 접기", rows, under=True)}</section>'


# ── 한 장 ──────────────────────────────────────────────────────────────

def _broken():
    notes = "" if plugin_registry.PROVIDERS.get("meeting_sheet") is None else " 회의록은 회의록 화면에서 볼 수 있다."
    return (f'<section class="card pm-card pm-empty"><p class="pm-bad" role="alert">{ui.icon("warning")}지난 자료를 못 읽었다</p>'
            f'<p>일정은 그대로다.{notes}</p><button type="button" class="pm-out" data-pm-reload>{ui.icon("refresh")}다시 읽기</button></section>')


def _story(v, undo, dropped, fresh, now):
    out = _why(v)
    if v["why"] == "not":
        return out + _not(v["ev"])
    if v["customer"] is None:
        return out
    if undo == "cust" and v["why"] == "hand":
        out += _done_line(_changed(v["ev"]["repeats"]), _undo("event", v["ev"]["id"]))
    if v["after"]:
        out += _after(v["after"])
    if dropped:
        out += _done_line(f"{_date(dropped['at'], now)} 회의록을 뺐다", _undo("meeting", undo[3:]))
    got = {**v["mail"], "state": "none"} if fresh and v["mail"]["state"] != "off" else v["mail"]
    mail = _mail(got, fresh or not v["ev"]["past"], now)
    wait = f"<template data-pm-wait>{_mail_wait()}</template>" if mail else ""
    return (out + f'<div class="pm-two"><div>{_last(v, now)}{_todos(v, now)}</div><div>{_issues(v, now)}{mail}{_olds(v, now)}</div></div>' + wait)


def render(conn, event_id, token, undo="", fresh=False):
    """장의 몸 `<div id="pm" …>`, 모르는 일정이면 None. `undo` 는 되돌리기 줄을 세울 자리(`cust`, `mt:<회의록 id>`)이고 `fresh` 면 메일을
    다시 받는다. 자료를 못 읽어도 일정은 남는다 — 알림을 누른 사람이 어디로 몇 시에 가는지는 볼 수 있어야 한다."""
    import premeet
    import tracker
    row, now = premeet.ensure(conn, event_id), tracker._now()
    if row is None:
        return None
    ev = premeet.event(row, now)
    try:
        v = premeet.view(conn, event_id, now)
        ev = v["ev"]
        body = _story(v, undo, premeet.gone(conn, event_id, undo[3:]) if undo.startswith("mt:") else None, fresh, now)
        if c := v["customer"]:          # 맨 아래 — 그 고객의 기록 화면(이슈 #20796)
            body += ('<section class="card pm-card">'
                     + _row(f"{customer_page.PREFIX}{c['id']}", f"{c['name']} 기록 모두 보기",
                            "회의록, 이슈, 납품" if v["mail"]["state"] == "off" else "회의록, 이슈, 메일, 납품") + "</section>")
        body += pick_panel(ev, v["customer"]["id"] if v["customer"] else 0, v["why"], premeet.choices(conn), now)
    except Exception as e:  # noqa: BLE001 — 오류의 글에는 고객 이름이 들 수 있어 종류만 적는다
        print(f"[premeet] 장을 못 그렸다: {type(e).__name__}", file=sys.stderr)
        body = _broken()
    url = premeet.url_of(event_id)
    pull = url + "?fresh=1" + (f"&undo={urllib.parse.quote(undo)}" if undo else "")
    frag = "/fragment/premeet?id=" + urllib.parse.quote(event_id, safe="")
    return (f'<div id="pm" class="pm-body" data-id="{ui.esc(event_id)}" data-url="{ui.esc(ui.addr(url))}" data-pm-frag="{ui.esc(ui.addr(frag))}" '
            f'data-token="{ui.esc(token)}">{_head(ev, now)}{body}'
            f'<div data-ptr-go="{ui.esc(ui.addr(pull))}" hidden></div></div>')


# ── 기록과 고객 이름 ───────────────────────────────────────────────────

def reason(r):
    """안 붙인 까닭 한 줄 — `premeet.history` 의 줄과 `premeet.links` 의 값이 함께 쓴다."""
    if r["state"] == "off":
        return "꺼 두었다"
    if r["why"] == "not":
        return "직접 고객 일정이 아니라고 했다"
    if not r["customer"]:
        return _undecided(r)
    if r["state"] == "empty":
        return f"{repo_state.josa(r['customer'], '으로', '로')} 보았지만 지난 자료가 없다"
    return "지난 자료를 못 읽었다"


def _log_row(r, undo):
    """기록 한 줄 — 붙인 것은 장으로 가고, 안 붙인 것은 고객을 고르는 판(`/fragment/premeet-pick`)을 연다."""
    import premeet
    on = r["state"] == "made" or r["fail"] == "mail"       # 메일만 못 받은 것도 장은 섰다
    said = ("직접 골랐다" if r["why"] == "hand" else f"제목의 「{r['word']}」") if on else reason(r)
    tail = _jo("종일" if r["allday"] else r["start"][11:16], "{}", said, "메일은 못 받았다" if on and r["mail_err"] else "")
    mark = f"<b>{'붙임 ' + ui.esc(r['customer']) if on else '안 붙임'}</b>"
    inner = (ui.icon("check_circle" if on else "event") + f'<span>{ui.esc(r["title"])}<span class="pm-meta">'
             + mark.join(ui.esc(t) for t in tail.split("{}", 1)) + f'</span></span>{ui.icon("chevron_right")}')
    eid, cls = ui.esc(r["id"]), f'class="pm-row pm-ic{" pm-on" if on else ""}" data-pm-row="{ui.esc(r["id"])}"'
    if on:
        row = f'<a {cls} href="{ui.esc(ui.addr(premeet.url_of(r["id"])))}">{inner}</a>'
    else:
        src = ui.addr("/fragment/premeet-pick?id=" + urllib.parse.quote(r["id"], safe=""))
        row = (f'<button type="button" {cls} data-pm-open="pick:{eid}" data-pm-get="{ui.esc(src)}" aria-haspopup="dialog" '
               f'aria-expanded="false">{inner}</button>')
    done = ""
    if undo == "ev:" + r["id"] and r["why"] in ("hand", "not"):
        done = f'<div class="pm-line" role="status">{ui.icon("check_circle")}<span>{_changed(r["repeats"])}</span>{_undo("event", r["id"])}</div>'
    return f'<div class="pm-at pm-log">{row}{done}</div>'


def _log(rows, undo, now):
    if not rows:
        return _flat("기록", "아직 본 일정이 없다")
    return "".join(f'<section class="card pm-card"><h3 class="pm-gh">{ui.esc(_day(day, now))}</h3>{"".join(_log_row(r, undo) for r in got)}</section>'
                   for day, got in itertools.groupby(rows, lambda r: r["start"][:10])) + '<p class="pm-meta pm-end">석 달 치를 남긴다.</p>'


def _name_row(key, name, meta, icon, attrs=""):
    return (f'<button type="button" class="pm-row pm-ic pm-nm" data-pm-open="edit:{key}" aria-haspopup="dialog" aria-expanded="false"{attrs}>'
            f'<span>{ui.esc(name)}<span class="pm-meta">{ui.esc(meta)}</span></span>{ui.icon(icon)}</button>')


def _edit(c, token):
    """고객 하나를 고치는 판."""
    return _tpl(f"edit:{c['id']}", c["name"] or "고객 더하기", customer_page.name_form(c, token, LOG + "/names"))


def _names(rows, token):
    out = "" if rows else '<p class="pm-row pm-mut">고객 이름이 없어서 어느 일정에도 붙이지 못한다</p>'
    for c in rows:
        out += _name_row(c["id"], c["name"], _jo(", ".join(c["aliases"]), "" if c["n"] is None else f"회의록 {c['n']}건"), "chevron_right")
    out += _name_row(0, "고객 더하기", "일정과 회의록 제목에서 이 이름을 찾는다", "add", ' data-pact="pm-new"')
    return (f'<div data-pm-seat></div><section class="card pm-card"><div class="pm-sh"><h3>고객 이름</h3></div>{out}</section>'
            + "".join(_edit(c, token) for c in (*rows, {"id": 0, "name": "", "aliases": [], "dropped": []})))


def _lead(conn):
    """언제 붙이나와 설정으로 가는 길."""
    import premeet
    on, (mins, allday) = premeet.is_on(conn), premeet.timing(conn)
    said = ("꺼져 있다. 일정 알림은 제목과 시각만 간다." if not on else f"일정 시작 {mins}분 전에, 종일 일정은 아침 {allday}에 붙인다." if allday
            else f"일정 시작 {mins}분 전에 붙인다. 종일 일정은 알리지 않는다.")
    return (f'<header class="pm-head pm-lead"><p>{said}</p><a href="{ui.esc(ui.addr("/settings?at=premeet.on"))}">'
            f'설정에서 {"바꾸거나 끄기" if on else "켜기"}</a></header>')


def settings_link():
    """설정 카드 「지난번 이야기」의 끝 줄."""
    return f'<p><a href="{ui.addr(LOG)}">기록과 고객 이름</a></p>'


def render_log(conn, token, tab="log", undo=""):
    """`/assist/meet` 의 몸. 데스크톱은 두 칸이고 좁은 화면은 탭 둘이다(`data-tab`). `undo` 는 되돌리기 줄을 세울 일정(`ev:<일정 id>`)이다."""
    import premeet
    import tracker
    now, tab = tracker._now(), "names" if tab == "names" else "log"
    tabs = "".join(f'<button type="button" role="tab" id="pm-t-{k}" data-pm-tab="{k}" aria-controls="pm-{k}" aria-selected="{"true" if k == tab else "false"}">'
                   f'{name}</button>' for k, name in (("log", "기록"), ("names", "고객 이름")))
    panel = '<div id="pm-{0}" role="tabpanel" aria-labelledby="pm-t-{0}">{1}</div>'
    return (f'<div id="pm" class="pm-body" data-id="" data-tab="{tab}" data-url="{ui.addr(LOG)}?tab={tab}" data-pm-frag="{ui.addr("/fragment/premeet-log")}?tab={tab}" '
            f'data-token="{ui.esc(token)}">{_lead(conn)}<div class="pm-seg" role="tablist" aria-label="지난번 이야기">{tabs}</div><div class="pm-two">'
            + panel.format("log", _log(premeet.history(conn), undo, now)) + panel.format("names", _names(premeet.names(conn), token)) + "</div></div>")


def shell(title, body, *, sub="", acts=(), recent=""):
    """이 화면들의 틀 — 꼴과 스크립트, 폰 ＋ 의 「이 화면」 칸. 길게 누르기 엔진(`swipe.js`)이 먼저다 — `premeet.js` 는 서자마자 쓴다.
    `sub` 는 폰 껍데기 머리의 둘째 줄이다. 비면 껍데기의 제목이 가운데가 아니라 위에 붙는다."""
    scripts = f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script><script>{ui.NAMEFORM_JS}</script><script>{JS}</script>'
    return ui.page(title, f"<style>{ui.NAMEFORM_CSS}{CSS}</style>{body}{scripts}", active="/assist", acts=acts, recent=recent, head=(None, sub, None))


def _acts(row, body):
    """폰 ＋ 의 칸 — 이 장에 있는 일만 세운다."""
    import assist
    out = [("cust", "고객 바꾸기", "swap_horiz", "cust")] if 'data-pact="cust"' in body else []
    if "data-pm-wait" in body:
        out.append(("mail", "메일 다시 받기", "refresh", "mail"))
    return (*out, ("day", "달력에서 열기", "event", assist._cal_day_href(row["start"])), ("names", "고객 이름·기록", "edit", LOG + "?tab=names"))


# ── HTTP ───────────────────────────────────────────────────────────────

def _field(form, name):
    return (form.get(name) or [""])[0]


def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8"


_GONE = "이 일정의 지난번 이야기가 없다.\n일정이 지워졌거나, 석 달이 지나 기록을 지웠다."


def _missing():
    return 404, ui.message_page(_GONE, title=TITLE, active="/assist"), None


def sheet_page(path, q, token=""):
    """`GET /assist/meet/<일정 id>`(접두 행)."""
    import premeet
    import tracker
    event_id = urllib.parse.unquote(path[len("/assist/meet/"):])
    with contextlib.closing(tracker.connect()) as conn:
        body = render(conn, event_id, token, _field(q, "undo"), _field(q, "fresh") == "1")
        if body is None:
            return _missing()
        row, now = premeet.ensure(conn, event_id), tracker._now()
    return 200, shell(TITLE, body, sub=_when(premeet.event(row, now), now), acts=_acts(row, body), recent=row["title"]), None


def sheet_fragment(path, q, token=""):
    """`GET /fragment/premeet?id=&undo=` — 장의 몸."""
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        body = render(conn, _field(q, "id"), token, _field(q, "undo"))
    return _missing() if body is None else (200, body, None)


def mail_fragment(path, q, token=""):
    """`GET /fragment/premeet-mail?id=` — 메일을 받아 그 카드만."""
    import premeet
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        row = premeet.ensure(conn, _field(q, "id"))
        if row is None:
            return _missing()
        return 200, _mail(premeet.fetch_mail(conn, row["event_id"]), False, tracker._now()), None


def log_page(path, q, token=""):
    """`GET /assist/meet?tab=log|names&undo=`"""
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        body = render_log(conn, token, _field(q, "tab"), _field(q, "undo"))
    return 200, shell(TITLE, body, sub="기록과 고객 이름", acts=(("new", "고객 더하기", "add", "pm-new"),)), None


def log_fragment(path, q, token=""):
    """`GET /fragment/premeet-log?tab=&undo=` — 기록과 고객 이름의 몸."""
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        return 200, render_log(conn, token, _field(q, "tab"), _field(q, "undo")), None


def pick_fragment(path, q, token=""):
    """`GET /fragment/premeet-pick?id=` — 기록의 한 줄에서 여는 고객 판. 줄마다 싣지 않는다 — 석 달 치 줄에 고객 목록이 하나씩 든다."""
    import premeet
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        now, event_id = tracker._now(), _field(q, "id")
        row = premeet.ensure(conn, event_id)
        if row is None:
            return _missing()
        cid, why = premeet.judged(conn, row)
        return 200, pick_panel(premeet.event(row, now), cid, why, premeet.choices(conn), now, f"pick:{event_id}", (f"ev:{event_id}",) * 2), None


def names_post(path, form, token=""):
    """`POST /assist/meet/names`(폼 `cid`·`name`·`aliases` — 줄마다 하나) — 고객 하나를 적는다. `cid` 0 은 새 고객이다."""
    import customer_edit
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        try:
            got = customer_edit.save_name(conn, form)
        except ValueError as e:
            return _json(400, {"ok": False, "why": str(e)})
    return _json(200, {"ok": True, "id": got})


def drop_post(path, form, token=""):
    """`POST /assist/meet/names/delete`(폼 `cid`) — 고객을 뺀다. 이미 없으면 뺀 것이다."""
    import customer
    import tracker
    cid = _field(form, "cid")
    with contextlib.closing(tracker.connect()) as conn:
        customer.remove(conn, int(cid) if cid.isdecimal() else -1)
    return _json(200, {"ok": True})


def fix_post(path, form, token=""):
    """`POST /assist/meet/fix`(폼 `kind`·`key`·`to`·`id`) — 고친 연결을 적거나 되돌린다. 알림은 5분 일이 다음에 볼 때 새 고객을 따른다."""
    import premeet
    import tracker
    with contextlib.closing(tracker.connect()) as conn:
        try:
            premeet.fix(conn, _field(form, "id"), _field(form, "kind"), _field(form, "key"), _field(form, "to"))
        except ValueError as e:
            return _json(400, {"ok": False, "error": str(e)})
    return _json(200, {"ok": True})


def make_post(path, form, token=""):
    """`POST /assist/meet/make` — 고객을 정하고 메일을 받아 둔 뒤 `{"ok","state","url","told"}`."""
    import premeet
    import tracker
    ev = {k: _field(form, k) for k in ("id", "title", "when", "place")}
    try:
        premeet.parse_when(ev["when"])      # 만들기 속의 다른 `ValueError` 를 때 탓으로 돌리지 않게 여기서 가른다
    except ValueError:
        return _json(400, {"ok": False, "error": "일정의 때를 못 읽었다"})
    conn = tracker.connect()
    try:
        return _json(200, {"ok": True, **premeet.make(conn, ev)})
    finally:
        conn.close()


def told_post(path, form, token=""):
    """`POST /assist/meet/told` — 장 알림을 보낸 때를 적는다."""
    import premeet
    import tracker
    conn = tracker.connect()
    try:
        return _json(200, {"ok": True, "told": premeet.told(conn, _field(form, "id"), _field(form, "start"))})
    finally:
        conn.close()
