"""고객 하나의 화면 `/customers/<번호>`(이슈 #20796, 시안 `specs/2026-12-30-customer-20796-mockups/`) — 자료는 `customer_log.gather` 가 모으고 여기서는
그리기만 한다. 주소에도 로그에도 고객 이름을 싣지 않는다.

메일만 바깥 망에 기댄다. 화면은 받아 둔 것으로 먼저 서고, 낡았으면 스크립트(`web/customer.js`)가 `/customers/<번호>/mail` 을 불러 몸 `#cu` 를 통째로
갈아 끼운다. 그동안의 말은 세 형편으로 갈린다 — `wait` 받는 중, `lost` 관제소가 답하지 않았다, `still` 받는 중이 아니다. 서버가 셋을 모두 그려
`data-cu-on` 에 제 형편을 적어 두고, 뿌리의 `data-mail` 하나로 고른다(`web/customer.css`). 그래서 스크립트에는 화면 글이 없다.

모르는 것을 없다고 하지 않는다 — 못 읽은 종류는 「없다」 문장에서 빠지고 「모른다」 줄로 선다."""
import collections
import datetime
import re
import sys
import urllib.parse

import customer
import customer_log
import defaults
import plugin_registry
import repo_state
import tracker
import ui

PREFIX = "/customers/"
LIST = ("/projects", "고객과 프로젝트")     # 목록 화면과 그 이름
MORE = 30                                   # 「더 보기」 한 번에 펴는 줄
KINDS = {"meeting": ("회의록", "mic"), "issue": ("이슈", "tag"), "mail": ("메일", "mail"), "site": ("납품", "deployed_code"),
         "event": ("일정", "event"), "project": ("프로젝트", "folder_open")}
ICONS = {"todo": "circle", "name": "label"}     # 종류가 아닌 줄의 아이콘
PANES = ("meeting", "issue", "mail", "site")
_WHY = {"hand": "사람이 이 고객으로 이었다", "project": "달린 프로젝트를 보고 모았다", "meeting": "나온 회의록을 보고 모았다"}
_STATE = {"open": "대기", "doing": "진행 중", "hold": "보류"}
_jo = customer_log._jo


# ── 때의 글 ─────────────────────────────────────────────────────────────

def _at(iso):
    """못 읽는 때(`2026-13-45`)와 빈 때는 None — 아래 글은 모두 비고 줄은 선다."""
    return datetime.datetime.fromisoformat(iso) if customer_log.readable(iso) else None


def _date(iso, now):
    """「12월 18일」, 해가 다르면 해까지."""
    at = _at(iso)
    if not at:
        return ""
    return ("" if at.year == _at(now).year else f"{at.year}년 ") + f"{at.month}월 {at.day}일"


def _day(iso, now):
    """가까운 날은 어제·오늘·내일로."""
    at = _at(iso)
    if not at:
        return ""
    return {-1: "어제", 0: "오늘", 1: "내일"}.get((at.date() - _at(now).date()).days) or _date(iso, now)


def _got(iso, now):
    """메일을 받은 때 — 오늘이면 시각만."""
    day = _day(iso, now)
    return day and ("" if day == "오늘" else day + " ") + iso[11:16]


def _month(iso, now):
    at = _at(iso)
    if not at:
        return ""
    return ("" if at.year == _at(now).year else f"{at.year}년 ") + f"{at.month}월"


# ── 부품 ───────────────────────────────────────────────────────────────

def link(cid, name, cls=""):
    """다른 화면이 쓰는 고객 이름 링크."""
    mark = f' class="{cls}"' if cls else ""
    return f'<a{mark} href="{ui.url(f"{PREFIX}{cid}")}">{ui.esc(name)}</a>'


def _by_mode(modes, draw, tag="div"):
    """형편마다 `draw(형편)` 을 그려 같은 글끼리 묶는다. 모두 같으면 표지 없이 낸다."""
    same = {}
    for m in modes:
        same.setdefault(draw(m), []).append(m)
    if len(same) == 1:
        return next(iter(same))
    return "".join(f'<{tag} data-cu-on="{" ".join(on)}">{body}</{tag}>' for body, on in same.items() if body)


def _tab(url):
    return "" if url.startswith("/") else ' target="_blank" rel="noopener"'


def _data(**kw):
    """줄의 판이 읽는 값 — `data-<이름>`. 빈 값은 싣지 않는다."""
    return "".join(f' data-{k}="{ui.esc(v)}"' for k, v in kw.items() if v)


def _more(what="기록"):
    """줄 끝의 「더 보기」 — 폰은 CSS 가 감춘다(길게 누르는 것이 같은 시트다)."""
    said = f"더 보기 — 이 {what}"
    return (f'<button type="button" class="cu-ib" data-cu-open="row" aria-haspopup="dialog" aria-expanded="false" aria-label="{said}" title="{said}">'
            f'{ui.icon("more_horiz")}</button>')


def _press(name, key, icon, title, meta, *, end="", pact="", data=""):
    """누르면 판 `name` 이 서는 줄. `meta` 는 이미 가린 html 이다."""
    act = f' data-pact="{pact}"' if pact else ""
    return (f'<div class="cu-w" data-cu-id="{ui.esc(key)}"{data}><button type="button" class="cu-row" data-nav-item data-cu-open="{name}"{act} '
            f'aria-haspopup="dialog" aria-expanded="false">{ui.icon(icon)}<span>{ui.esc(title)}'
            + (f'<span class="cu-meta">{meta}</span>' if meta else "") + f"</span>{ui.icon(end) if end else ''}</button></div>")


def _line(key, icon, title, meta, url="", end="", data="", what=""):
    """아이콘과 두 줄. `meta` 는 이미 가린 html 이다. 갈 곳이 없으면 링크가 아니다. `what` 을 주면 줄 끝에 「더 보기」가 선다."""
    inner = (f'{ui.icon(icon)}<span>{ui.esc(title)}' + (f'<span class="cu-meta">{meta}</span>' if meta else "") + f"</span>{end}")
    row = (f'<a class="cu-row" data-nav-item href="{ui.esc(ui.addr(url))}"{_tab(url)}>{inner}</a>' if url
           else f'<div class="cu-row">{inner}</div>')
    return f'<div class="cu-w{" cu-has" if what else ""}" data-cu-id="{ui.esc(key)}"{data}>{row}{_more(what) if what else ""}</div>' if key else row


def _fold(key, more, inner, *, less="접기", under=False):
    """접힌 자리와 그 단추. 목록의 나머지는 단추 위에, 통째로 접힌 것(`under`)은 단추 아래에 펴진다."""
    btn = (f'<button type="button" class="cu-fold" data-cu-fold aria-expanded="false" aria-controls="cu-f-{key}" data-less="{less}">'
           f'<span>{more}</span>{ui.icon("expand_more")}</button>')
    box = f'<div class="cu-in" id="cu-f-{key}" hidden>{inner}</div>'
    return btn + box if under else box + btn


def _again(cid, mail=False):
    """다시 하기 — 스크립트가 없어도 되는 링크다. 스크립트는 누름을 받아 조각만 간다."""
    url, mark, text = (f"{cid}?fresh=1", "data-cu-mailgo", "다시 받기") if mail else (cid, "data-cu-again", "다시 읽기")
    return f'<a class="cu-txb" {mark} href="{ui.url(f"{PREFIX}{url}")}">{ui.icon("refresh")}{text}</a>'


def _miss(title, why, again):
    return (f'<div class="cu-miss">{ui.icon("warning")}<span>{title}<span class="cu-meta">{ui.esc(why)}</span></span>{again}</div>')


def _note(text, again=""):
    return f'<div class="cu-note">{ui.icon("warning")}<span>{ui.esc(text)}</span>{again}</div>'


def _spin(text, cls="cu-st"):
    return f'<span class="{cls}">{ui.icon("progress_activity")}{text}</span>'


def _card(title, body, *, head="", cls="", attrs=""):
    return (f'<section class="card cu-card{cls}"{attrs}><div class="cu-sh"><h2>{title}</h2>{head}</div>{body}</section>')


# ── 메일의 형편 ────────────────────────────────────────────────────────

def _mail_miss(v, mode):
    """메일을 어디까지 모르는지 `(무엇을, 왜)`. 받는 중이거나 다 받았으면 None."""
    mail, broke = v["mail"], "mail" in v["fails"]
    if mail["state"] == "off" or mode == "wait" or mode == "still" and mail["state"] == "ok":
        return None
    what = ("그 뒤에 온 메일은 모른다" if mail["at"] else
            f"답하지 않은 메일이 {'더 ' if v['reply'] else ''}있는지 모른다")
    if mode == "still" and mail["state"] == "none":
        return what, "메일을 아직 안 받았다"
    if mode == "still" and broke:
        return what, mail["err"]
    return what, f"메일을 {'새로 ' if mail['at'] else ''}못 받았다. {'관제소가 답하지 않았다' if mode == 'lost' else mail['err']}"


def _mail_when(v, mode, now):
    """「지난 기록」 머리의 때."""
    mail = v["mail"]
    if mail["state"] == "off":
        return ""
    if mode == "wait":
        return _spin(f"메일 {'새로 ' if mail['at'] else ''}받는 중", "cu-st cu-meta")
    at = _got(mail["at"], now)
    if not at:
        return ""
    fresh = mode == "still" and mail["state"] == "ok"
    return f'<span class="cu-meta">{f"메일 {at}에 받음" if fresh else f"메일은 {at}에 받은 것까지"}</span>'


# ── 안 끝난 것 ─────────────────────────────────────────────────────────

def _none(names):
    """「열린 이슈와 답하지 않은 메일이 없다」."""
    head = ", ".join(names[:-1]) + ", " if len(names) > 2 else repo_state.josa(names[0], "과", "와") + " " if len(names) == 2 else ""
    return head + repo_state.josa(names[-1], "이", "가") + " 없다"


def _whose(t):
    return "<b>내 몫</b>" if t["g"] == "me" else "담당 미정" if t["g"] == "un" else ui.esc(f"{t['who'] or '상대'} 몫")


def _todo(box, t, n, now):
    """할 일 한 줄. `box` 는 `open`·`unknown` — 두 목록이 저마다 차례를 세니 열쇠에 싣는다. 회의 날짜는 `open` 의 줄만 든다."""
    day = box == "open" and _day(t["at"], now)
    meta = _jo(_whose(t), ui.esc(t["note"]), day and f"{day} 회의")
    if not t["k"] and not t["url"]:                      # 할 수 있는 일이 하나도 없는 줄은 단추가 아니다
        return _line(f"todo:{box}:{t['mid']}:~{n}", ICONS["todo"], t["text"], meta)
    said = _jo(f"{_day(t['at'], now)} 회의" if _day(t["at"], now) else "회의", re.sub("<[^>]*>", "", _whose(t)) if t["g"] != "ot" else f"{t['who'] or '상대'} 몫")
    return _press("todo", f"todo:{box}:{t['mid']}:{t['k'] or f'~{n}'}", ICONS["todo"], t["text"], meta,
                  data=_data(k="todo", mid=t["mid"], key=t["k"], m=said, go=t["url"] and ui.addr(t["url"])))


def _open(o, n, now):
    if o["kind"] == "todo":
        return _todo("open", o, n, now)
    day = _day(o["at"], now)
    meta = _jo(f"이슈 #{o['id']}", _STATE.get(o["state"], ""), o["owner"] and f"담당 {o['owner']}",
               day and day + (" 움직임" if day in ("오늘", "어제") else "에 움직임"))
    return _line(f"issue:{o['id']}", KINDS["issue"][1], o["title"], ui.esc(meta), o["url"],
                 data=_data(k="issue", key=o["id"], m=_jo(day, "이슈")), what="이슈")


def _event(ev, now):
    day = _day(ev["start"], now)
    when = day and f"{day} " + ("종일" if ev["allday"] else ev["start"][11:16])
    return _line("event", KINDS["event"][1], ev["title"], ui.esc(_jo(when, ev["place"], ev["url"] and "지난번 이야기 열기")), ev["url"],
                 ui.icon("chevron_right"))


def _sub(name, title, body, *, light="", cls="", icon=""):
    return f'<div class="cu-sub" data-cu-sub="{name}"><h3 class="cu-gh{cls}">{icon}<span>{title}{light}</span></h3>{body}</div>'


def _unknown(rows, now):
    show, rest = (rows[:3], rows[3:]) if len(rows) > 4 else (rows, [])
    mine = sum(t["g"] == "me" for t in rows)
    day = _day(rows[0]["at"], now)
    said = _jo(0 < mine < len(rows) and f"내 몫 {mine}", day and f"{day} 회의")
    body = "".join(_todo("unknown", t, n, now) for n, t in enumerate(show))
    if rest:
        body += _fold("un", ("상대 몫 " if all(t["g"] == "ot" for t in rest) else "") + f"{len(rest)}개 더",
                      "".join(_todo("unknown", t, n, now) for n, t in enumerate(rest, len(show))))
    return _sub("unknown", f"끝났는지 적히지 않았다 {len(rows)}", body, light=f'<span class="cu-lt"> · {said}</span>' if said else "")


def _reply(v, rows, modes, days, now):
    def row(r):
        meta = _jo(f"{repo_state.josa(r['who'] or '상대', '이', '가')} 보냄", r["n"] > 1 and f"{r['n']}통", _day(r["at"], now))
        return _line(f"ask:{r['key']}", KINDS["mail"][1], r["title"], ui.esc(meta), r["url"],
                     data=_data(k="mail", key=r["key"], last=r["at"], m=_jo(_day(r["at"], now), "메일")), what="메일")

    def light(mode):
        at = _got(v["mail"]["at"], now)
        known = at and not (mode == "still" and v["mail"]["state"] == "ok")
        return (f'<span class="cu-lt"> · {f"{at}에 받은 것까지" if known else f"{days}일 안"}</span>'
                + (_spin("새로 받는 중") if mode == "wait" else ""))
    show, rest = (rows[:2], rows[2:]) if len(rows) > 3 else (rows, [])
    body = "".join(map(row, show)) + (_fold("re", f"{len(rest)}개 더", "".join(map(row, rest))) if rest else "")
    return _sub("reply", f"답하지 않은 메일 {len(rows)}", body, light=_by_mode(modes, light, "span"))


def _left(v, cid, modes, days, now):
    fails = v["fails"]
    rows = sorted(v["reply"], key=lambda r: customer_log.readable(r["at"]), reverse=True)
    top = _event(v["event"], now) if v["event"] else ""
    new = (f'<button type="button" class="cu-ib cu-new" data-cu-new data-pact="new" aria-label="새 이슈 — {ui.esc(v["customer"]["name"])}" title="새 이슈">'
           f'{ui.icon("note_add")}</button>')
    done = ""
    if v["open"]:
        done += _sub("open", f"안 끝났다 {len(v['open'])}", "".join(_open(o, n, now) for n, o in enumerate(v["open"])),
                     cls=" cu-need", icon=ui.icon("priority_high"))
    if v["unknown"]:
        done += _unknown(v["unknown"], now)
    if rows:
        done += _reply(v, rows, modes, days, now)
    lost = "".join(_miss(what, fails[k], _again(cid)) for k, what in (
        ("meeting", "회의에서 하기로 한 것이 남았는지 모른다"), ("issue", "열린 이슈가 있는지 모른다"), ("event", "다가오는 일정이 있는지 모른다"))
        if k in fails)

    def clear(mode):
        names = [] if "issue" in fails or "meeting" in fails else ["열린 이슈"]     # 회의록으로만 고객이 정해지는 이슈가 있다
        if plugin_registry.PROVIDERS.get("meeting_sheet") and "meeting" not in fails:
            names.append("적힌 할 일")
        if days and mode == "still" and v["mail"]["state"] == "ok":
            names.append("답하지 않은 메일")
        return f'<p class="cu-clr">{ui.icon("check_circle")}<span>{_none(names)}</span></p>' if names and not done else ""

    def mail(mode):
        if not days or v["mail"]["state"] == "off":
            return ""
        if mode == "wait":
            return "" if rows or v["mail"]["at"] else f'<div class="cu-sub"><p class="cu-gh">답하지 않은 메일 {_spin("받는 중")}</p></div>'
        miss = _mail_miss(v, mode)
        return _miss(*miss, _again(cid, mail=True)) if miss else ""
    if top or done or lost:
        return _card("안 끝난 것", top + _by_mode(modes, clear) + done + _by_mode(modes, mail) + lost, head=new)
    # 메일 말고는 아무것도 없는 고객 — 한 줄 카드인지가 형편마다 다르다
    return _by_mode(modes, lambda m: _card("안 끝난 것", clear(m) + mail(m), head=new, cls="" if mail(m) else " cu-flat"))


# ── 지난 기록 ──────────────────────────────────────────────────────────

def _record(r, now, seen, sites):
    """지난 기록 한 줄. 납품은 `key` 가 사이트 이름이라 때를 더하고, 그래도 같으면 몇째인지로 가른다."""
    key = f"{r['kind']}:{r['key']}" + (f":{r['at']}" if r["kind"] == "site" else "")
    seen[key] += 1
    key += f":{seen[key]}" if seen[key] > 1 else ""
    day, (name, icon) = _day(r["at"], now), KINDS[r["kind"]]
    head, dot, rest = r["meta"].partition(" · ")
    head = f"<b>{ui.esc(head)}</b>" if r["kind"] == "site" and head == customer_log.WITHDRAWN else ui.esc(head)
    inner = (f'<span class="cu-dc">{day}</span>{ui.icon(icon)}<span><span class="cu-t">{ui.esc(r["title"])}</span><span class="cu-meta">'
             + (f'<span class="cu-dm">{day} · </span>' if day else "") + _jo(name, head) + dot + ui.esc(rest) + "</span></span>")
    row = (f'<a class="cu-row cu-tl" data-nav-item href="{ui.esc(ui.addr(r["url"]))}"{_tab(r["url"])} title="{ui.esc(r["title"])}">{inner}</a>'
           if r["url"] else f'<div class="cu-row cu-tl">{inner}</div>')
    site = r["kind"] == "site"
    hit = r["hit"]
    why = f"제목의 「{hit}」{repo_state.josa(hit, '을', '를')[len(hit):]} 보고 모았다" if hit and not site else _WHY.get(r["why"], "") if not site else f"사이트 {r['key']}의 납품이라 모았다"
    data = _data(k=r["kind"], key=r["key"], m=_jo(day, name) + (f". {why}" if why else ""), site=site and repo_state.josa(r["key"], "은", "는"),
                 t=site and r["key"], said=site and f"이 사이트를 뺐다. 납품 {sites.get(r['key'], 1)}건이 함께 빠졌다")
    return f'<div class="cu-w cu-has" data-cu-id="{ui.esc(key)}"{data}>{row}{_more()}</div>'


def _run(e, now, seen, sites):
    """잇달아 닫은 이슈 한 묶음과 그 속."""
    new, old, first = _day(e["at"], now), _day(e["until"], now), e["rows"][0]
    if new and old and new != old:
        span = f"{old} ~ {new} · "
    else:
        span = f'<span class="cu-dm">{new or old} · </span>' if new or old else ""
    return (f'<div class="cu-w" data-cu-id="run:{ui.esc(first["key"])}"><button type="button" class="cu-row cu-tl" data-nav-item data-cu-fold data-cu-run '
            f'aria-expanded="false" aria-controls="cu-r-{ui.esc(first["key"])}"><span class="cu-dc">{new}</span>{ui.icon("tag")}<span>'
            f'<span class="cu-t">닫은 이슈 {e["n"]}건{ui.icon("expand_more")}</span><span class="cu-meta">{span}{ui.esc(first["title"])} 외</span>'
            f'</span></button></div><div class="cu-in cu-runin" id="cu-r-{ui.esc(first["key"])}" hidden>'
            + "".join(_record(r, now, seen, sites) for r in e["rows"]) + "</div>")


def _chunks(rows, first, end, now, sites):
    """달 머리와 줄들 — 처음 `first` 줄, 그 뒤 `MORE` 줄씩 접힌 덩이. 앞 덩이의 끝에 다음 덩이를 펴는 단추가, 맨 끝에 `end` 가 든다."""
    cuts = [0, *range(first, len(rows), MORE), len(rows)]
    seen, month, out = collections.Counter(), "", []
    for a, b in zip(cuts, cuts[1:]):
        body = ""
        for r in rows[a:b]:
            of = _month(r["at"], now)
            if of and of != month:
                month = of
                body += f'<h3 class="cu-mon">{month}</h3>'
            body += (_run if r["kind"] == "run" else _record)(r, now, seen, sites)
        rest = rows[b:]
        if rest:
            n, day = sum(r.get("n", 1) if r["kind"] == "run" else 1 for r in rest), _day(rest[0]["at"], now)
            body += (f'<button type="button" class="cu-fold cu-more" data-cu-more><span>더 보기</span>'
                     f'<span class="cu-meta">{f"{day}부터 " if day else ""}{n}건</span></button>')
        else:
            body += end
        out.append(f'<div data-cu-chunk{" hidden" if a else ""}>{body}</div>')
    return "".join(out)


def _past(v, cid, modes, days, open_kind, now):
    log, first, fails = v["log"], v["rows"], v["fails"]
    whole, sites = customer_log.fold_runs(log, v["run_min"]), {s["site"]: s["n"] for s in v["sites"]}

    def notes(mode):
        names = [KINDS[k][0] for k in ("meeting", "issue") if k in fails]
        miss, out = _mail_miss(v, mode), ""
        if miss and not days:                            # 위 카드에 메일 자리가 없다 — 까닭과 다시 받기가 여기 선다
            out = _note(miss[1], _again(cid, mail=True))
        elif miss and not v["mail"]["at"]:
            why = f"메일을 {'아직 안' if mode == 'still' and v['mail']['state'] == 'none' else '못'} 받아"
            if any(r["kind"] == "mail" for r in log):    # 이름을 바꾼 뒤 — 받은 때는 모르는데 줄은 서 있다
                out = _note(f"{why} 여기 더 있는지 모른다")
            elif names or "mail" in fails:
                names.append("메일")
            else:
                out = _note(f"{why} 여기 빠져 있다")
        return (_note(f"{', '.join(names[:-1] + [repo_state.josa(names[-1], '을', '를')])} 못 읽어 여기 빠져 있다") if names else "") + out
    body = _by_mode(modes, notes) + (_note(fails["site"], _again(cid)) if "site" in fails else "")
    head = _by_mode(modes, lambda m: _mail_when(v, m, now), "span")
    if not log:
        def none(mode):                                  # 이 목록에 드는 종류를 다 읽었고 메일이 더 올 것이 없을 때만 말한다
            unread = any(k in fails for k in PANES) or v["mail"]["state"] != "off" and (mode != "still" or v["mail"]["state"] != "ok")
            return "" if unread else '<p class="cu-none">아직 모인 기록이 없다.</p>'
        return _card("지난 기록", body + _by_mode(modes, none), head=head, attrs=' id="cu-past"')
    since = _date(v["more_from"], now)
    cap = f'<p class="cu-cap cu-meta">메일은 {since}부터 보인다</p>' if since else ""
    count = collections.Counter(r["kind"] for r in log)
    panes = [k for k in PANES if count[k]] if len(whole) > first else []
    now_on = open_kind if open_kind in panes else "all"
    if panes:
        body += '<div class="cu-kinds" role="group" aria-label="종류">' + "".join(
            f'<button type="button" data-cu-kind="{k}" aria-pressed="{"true" if k == now_on else "false"}">{text}</button>'
            for k, text in [("all", "전체"), *((k, f"{KINDS[k][0]} {count[k]}") for k in panes)]) + "</div>"
    for k in ("all", *panes):
        rows = whole if k == "all" else [r for r in log if r["kind"] == k]
        lead = ('<div class="cu-w cu-note" data-cu-id="lead"><span>제목에 이름이 없는 회의록은 빠져 있다</span><button type="button" class="cu-txb" '
                'data-cu-open="notes" aria-haspopup="dialog" aria-expanded="false" aria-label="빠진 회의록 잇기">잇기</button></div>') if k == "meeting" else ""
        body += (f'<div data-cu-pane="{k}"{"" if k == now_on else " hidden"}>{lead}'
                 f'{_chunks(rows, first, cap if k in ("all", "mail") else "", now, sites)}</div>')
    return _card("지난 기록", body, head=head, attrs=' id="cu-past"')


# ── 오른쪽 ─────────────────────────────────────────────────────────────

def _projects(v, cid, now):
    if "project" in v["fails"]:
        return _card("프로젝트", _note(v["fails"]["project"], _again(cid)))
    if not v["projects"]:
        return ""
    out = ""
    for p in v["projects"]:
        due, at = p["next"], p["next"] and _at(p["next"]["due"])
        left = at and (at.date() - _at(now).date()).days
        meta = _jo(tracker.PROJECT_STATE_LABEL.get(p["state"], p["state"]),
                   due and (f"{_date(due['due'], now)} {due['label']} {f'D-{left}' if left else 'D-day'}" if at else due["label"]))
        out += (f'<a class="cu-row cu-plain" data-nav-item href="{ui.esc(ui.url("/projects/" + urllib.parse.quote(p["key"], safe="")))}">'
                f'<span>{ui.esc(p["name"])}<span class="cu-meta">{ui.esc(meta)}</span></span></a>')
    return _card("프로젝트", out, attrs=' data-cu-id="card:projects"')


def _basis(v, now):
    """모은 기준 — 이름, 빠진 회의록, 사이트, 뺀 기록. 잘못 모인 것을 빼는 법도 여기서 말한다."""
    has, fails = plugin_registry.PROVIDERS.get, v["fails"]
    body = ('<p class="cu-src cu-meta">잘못 모인 기록은 <span class="cu-ph">그 줄을 길게 눌러 뺀다</span><span class="cu-pc">줄 끝의 「더 보기」에서 뺀다</span></p>'
            + _press("names", "basis:names", ICONS["name"], ", ".join(v["names"]), "제목에 이 이름이 있으면 모은다", end="edit", pact="names"))
    if has("meeting_sheet") and "meeting" not in fails:
        body += _press("notes", "basis:notes", KINDS["meeting"][1], "빠진 회의록 잇기", "제목에 이름이 없는 회의록은 안 모인다", end="add", pact="notes")
    if has("deliveries") and "site" not in fails:
        names = ", ".join(s["site"] for s in v["sites"])
        body += _press("sites", "basis:sites", KINDS["site"][1], names or "이은 납품 사이트가 없다",
                       "이 사이트의 납품을 모은다" if names else "고르면 그 사이트의 납품이 함께 선다", end="edit", pact="sites")
    if v["dropped"]:
        def row(d):
            kind, icon = KINDS[d["kind"]]
            return (f'<div class="cu-w" data-cu-id="out:{d["kind"]}:{ui.esc(d["key"])}"{_data(k=d["kind"], key=d["key"])}>'
                    f'<button type="button" class="cu-row" data-nav-item data-cu-back>{ui.icon(icon)}<span><span class="cu-t">{ui.esc(d["title"])}</span>'
                    f'<span class="cu-meta"><b class="cu-ud">되돌리기</b> · {ui.esc(_jo(_day(d["at"], now), kind))}</span></span></button></div>')
        rows = "".join(map(row, v["dropped"]))
        body += _fold("out", f"뺀 기록 {len(v['dropped'])}건", rows, less="뺀 기록 접기", under=True)
    return _card("모은 기준", body, attrs=' id="cu-basis" data-cu-id="card:basis"')


# ── 줄의 판 ── 한 벌씩만 싣고 스크립트가 누른 줄의 값(`_data`)을 채운다

def _item(icon, text, meta="", *, act="", said="", attrs=""):
    """판의 한 줄. `act` 는 보낼 일이고 `said` 는 적힌 뒤 그 줄에 서는 말이다(`{n}` 은 만든 이슈 번호와 조사)."""
    inner = f'{ui.icon(icon)}<span>{text}' + (f'<span class="cu-meta">{meta}</span>' if meta else "") + "</span>"
    return f'<button type="button" class="cu-mi" data-nav-item data-cu-do="{act}"{_data(said=said)}{attrs}>{inner}</button>'


def _go(icon, text):
    return f'<a class="cu-mi" data-nav-item data-cu-go>{ui.icon(icon)}<span>{text}</span></a>'


def _plates(v, token):
    """누른 줄의 판 — 할 일, 종류마다의 기록, 이름 폼, 그리고 되돌리기 줄의 꼴."""
    name = ui.esc(v["customer"]["name"])

    def plate(key, items):
        return (f'<template data-cu-tpl="{key}"><div class="cu-pan"><div class="cu-shd"><h2 data-cu-t></h2><p class="cu-meta" data-cu-m></p></div>'
                f'<div class="cu-lst">{items}</div></div></template>')

    def gone(kind):
        said = f"{repo_state.josa(KINDS[kind][0], '은', '는')} 그대로다"
        return _item("delete_outline", f"{name} 것이 아니다", f"어느 고객에도 안 선다. {said}", act="drop0", said=f"뺐다. {said}")
    has = plugin_registry.PROVIDERS.get                  # 꺼 둔 종류는 줄이 없으니 판도 싣지 않는다
    out = "" if not has("meeting_sheet") else plate("todo", _item("check_circle", "끝났다", act="done", said="끝났다고 적었다")
                + _item("add_task", "이슈로", "맡길 일. 이슈가 생기고 세션은 뜨지 않는다", act="issue", said="이슈 #{n} 만들었다")
                + _item("assignment", "내 할 일로", "내가 직접 할 일. 「내가 할 일」에 선다", act="todo", said="내 할 일 #{n} 만들었다")
                + _item("do_not_disturb_alt", "버림", "안 하기로 한 것. 다시 묻지 않는다", act="drop", said="안 하기로 했다고 적었다")
                + _go(KINDS["meeting"][1], "회의록의 그 자리 열기"))
    for kind in ("meeting", "issue") if has("meeting_sheet") else ("issue",):
        out += plate(kind, _go(KINDS[kind][1], f"{KINDS[kind][0]} 열기") + _item("swap_horiz", "다른 고객의 것이다", act="pick") + gone(kind))
    if v["mail"]["state"] != "off":
        out += plate("mail", _go("open_in_new", "Gmail 에서 열기")
                 + _item("check_circle", "답할 것이 없다", "상대가 또 쓰면 다시 선다", act="quiet", said="답할 것이 없다고 적었다") + gone("mail"))
    if has("deliveries"):
        out += plate("site", _go(KINDS["site"][1], "납품 기록 열기") + _item("swap_horiz", "다른 고객의 것이다", act="pick")
                 + _item("delete_outline", f"<span data-cu-site></span> {name} 사이트가 아니다", "이 사이트의 납품이 모두 빠진다. 기록은 그대로다", act="drop0"))
    out += (f'<template data-cu-tpl="names"><div class="cu-pan pm-pan">{name_form(v["customer"], token, "/customers/save")}</div></template>'
            '<template data-cu-tpl="gone"><div class="cu-w cu-gone" data-cu-keep><button type="button" class="cu-row" data-nav-item data-cu-undo>'
            f'{ui.icon("check_circle")}<span><span class="cu-t"></span><span class="cu-meta"><b class="cu-ud">되돌리기</b> · <span data-cu-m></span></span></span></button></div></template>')
    return out


# ── 고치는 판의 조각 ───────────────────────────────────────────────────
# 고르는 줄은 모두 `button[data-cu-fix]` 이고 `POST /customers/<data-of>/fix` 에 `kind`·`key`·`to` 를 보낸다. `data-of` 는 판이 본 고객(없었으면 0)이다.

def _choose(of, kind, key, to, icon, title, meta="", *, on=None, said="", moved=""):
    """고르는 줄 하나. `of` 는 판이 본 고객 번호, `on` 은 켜고 끄는 줄의 지금 값이다. `said` 는 적힌 뒤 되돌리기 줄에 서는 말, `moved` 는 옮겨 온
    뒤 이 줄에 서는 말이다."""
    mark = "" if on is None else f' aria-pressed="{"true" if on else "false"}"'
    return (f'<button type="button" class="cu-mi{" cu-on" if on else ""}" data-nav-item data-cu-fix="{kind}" data-of="{of}" data-key="{ui.esc(key)}" '
            f'data-to="{to}"{_data(said=said, moved=moved)}{mark}>{ui.icon(icon) if icon else "<span></span>"}<span>{ui.esc(title)}'
            + (f'<span class="cu-meta">{ui.esc(meta)}</span>' if meta else "") + "</span></button>")


def _panel_head(title, meta):
    return f'<div class="cu-shd"><h2>{ui.esc(title)}</h2><p class="cu-meta">{ui.esc(meta)}</p></div>'


def _find(name, value, hint):
    return (f'<div class="cu-fi">{ui.icon("filter_list")}<input type="text" data-cu-find="{name}" placeholder="{hint}" aria-label="{hint}" '
            f'value="{ui.esc(value)}" autocomplete="off"></div>')


def pick_panel(kind, key, held, customers):
    """어느 고객의 것인지 고르는 판 — 「고객 정하기」와 「고객 고치기」가 함께 쓴다. 지금 고객이 맨 위이고, 빼는 줄이 맨 끝이다. 고객 둘에 선
    이슈는 빼는 줄도 고객마다 선다 — 하나를 빼면 다른 쪽에 남는다."""
    name = KINDS[kind][0]
    head = _panel_head(f"{repo_state.josa(key, '은', '는')} 어느 고객인가" if kind == "site" else f"어느 고객의 {name}인가",
                       "한 번 고르면 다음 납품도 그 고객에 선다" if kind == "site" else "고른 고객이 제목보다 먼저다")
    if not customers:
        return (f'{head}<p class="cu-none">고객 이름이 아직 없다.</p>'
                f'<a class="cu-txb" data-nav-item href="{ui.url(LIST[0])}">{ui.icon("add")}고객 더하기</a>')
    of = held[0] if held else 0
    rows = "".join(_choose(of, kind, key, c["id"], "check" if c["id"] in held else "", c["name"], ", ".join(c["aliases"]), on=c["id"] in held,
                           said=repo_state.josa(c["name"], "으로", "로") + " 옮겼다") for c in sorted(customers, key=lambda c: c["id"] not in held))
    said = {c["id"]: c["name"] for c in customers}
    stay = f"{repo_state.josa(name, '은', '는')} 그대로다"
    drop = "".join(_choose(c, kind, key, 0, "delete_outline", f"{said.get(c, '')} 것이 아니다", stay, said=f"뺐다. {stay}") for c in held) if len(held) > 1 else (
        _choose(of, kind, key, 0, "delete_outline", "고객 일이 아니다", f"어느 고객에도 안 선다. {stay}", said=f"뺐다. {stay}") if held else "")
    return (f'{head}{_find("name", "", "고객 이름 찾기")}<div class="cu-lst">{rows}</div><p class="cu-none" data-cu-nohit hidden>맞는 이름이 없다.</p>'
            + (f'<div class="cu-pf">{drop}</div>' if drop else ""))


def notes_panel(cid, rows, more, find, now):
    """빠진 회의록 잇기 — `rows` 는 `titles()` 의 줄에 `two`(제목에 고객이 둘)를 더한 것이다."""
    out = "".join(_choose(0, "meeting", m["id"], cid, KINDS["meeting"][1], m["title"],
                          _jo(_day(m["at"], now), m["who"], m["two"] and "제목에 고객이 둘이다"), said="이 고객으로 이었다") for m in rows)
    return (_panel_head("빠진 회의록 잇기", "제목에 고객 이름이 없거나 둘이면 저절로 안 모인다") + _find("notes", find, "제목, 사람, 날짜로 찾기")
            + f'<div class="cu-lst" data-cu-hits>{out or "<p class=cu-none>맞는 회의록이 없다.</p>"}'
            + ('<p class="cu-meta cu-cap">더 옛것은 찾으면 나온다</p>' if more else "") + "</div>")


def sites_panel(cid, book, rows, now):
    """이 고객의 납품 사이트 — 이은 것, 아무도 안 이은 것, 다른 고객의 것 차례. 이은 줄을 누르면 빠진다."""
    out = ""
    for s in sorted(rows, key=lambda s: (s["cid"] != cid, bool(s["cid"]))):
        on = s["cid"] == cid
        meta = (f"지금 {book.name(s['cid'])}의 것. 누르면 옮겨 온다 · {s['n']}건" if s["cid"] and not on
                else _jo(f"납품 {s['n']}건", (day := _day(s["last"], now)) and f"마지막 {day}"))
        out += _choose(s["cid"], "site", s["site"], 0 if on else cid, "check" if on else "", s["site"], meta, on=on,
                       moved=f"{book.name(s['cid'])}에서 옮겨 왔다. 다시 누르면 돌려놓는다" if s["cid"] and not on else "")
    return (_panel_head(f"{book.name(cid)}의 납품 사이트", "누르면 바로 잇거나 뺀다. 다시 누르면 돌아온다. 다음 납품도 따라온다")
            + f'<div class="cu-lst">{out or "<p class=cu-none>납품 사이트가 없다.</p>"}</div>')


def name_form(c, token, action):
    """고객 하나의 이름을 고치는 폼 — 이 화면과 `/assist/meet` 이 함께 쓴다. `c` 는 `{"id","name","aliases"}` 이고 `id` 0 은 새 고객, `dropped`
    (`{"key","title","at"}`)를 주면 뺀 회의록이 선다. 표지와 꼴의 이름은 먼저 쓰던 `/assist/meet` 의 것이고, 꼴과 칩은 `web/nameform.{css,js}` 가 두 화면 몫을 함께 든다.

    달리 부르는 이름의 정본은 숨은 글 칸(줄마다 하나)이고, 스크립트가 그것을 이름마다의 단추로 그린다 — 쓰던 글을 남기는 `web/keep.js` 는 이름이
    있는 글 칸을 적는다."""
    cid, now = c["id"], tracker._now()
    back = "".join(f'<div class="pm-line"><span>{ui.esc(d["title"])} <span class="pm-meta">{ui.esc(_date(d["at"], now))}</span></span>'
                   f'<button type="button" class="pm-txb" data-pm-fix="meeting" data-key="{ui.esc(d["key"])}" data-to="" data-undo="">'
                   f'{ui.icon("undo")}다시 넣기</button></div>' for d in c.get("dropped", ()))
    drop = (f'<button type="button" class="pm-txb pm-dg" data-pm-drop>{ui.icon("delete_outline")}<span>고객 빼기</span></button>' if cid else "<span></span>")
    return (
        f'<form class="pm-ed" method="post" action="{ui.esc(ui.addr(action))}" data-pm-name data-draft="premeet-name:{cid}" novalidate>'
        f'{ui.hidden("token", token)}{ui.hidden("cid", cid)}<div class="pm-shd shead"><h2>{ui.esc(c["name"] or "고객 더하기")}</h2></div>'
        '<div class="pm-edb"><label for="pm-name">고객 이름</label>'
        f'<div class="pm-fi"><input type="text" id="pm-name" name="name" value="{ui.esc(c["name"])}"></div>'
        '<p class="pm-lb" id="pm-aka">달리 부르는 이름. 일정과 회의록 제목에서 찾는다</p>'
        f'<textarea name="aliases" hidden>{ui.esc(chr(10).join(c["aliases"]))}</textarea>'
        '<div class="pm-chips" role="group" aria-labelledby="pm-aka"></div>'
        '<label for="pm-add">이름 더하기</label><div class="pm-fi"><input type="text" id="pm-add" name="add" placeholder="줄임말, 옛 이름">'
        '<button type="button" class="pm-txb" data-pm-add>더하기</button></div><p class="pm-bad" role="alert" data-pm-no hidden>' + ui.icon("warning") + '<span></span></p>'
        + (f'<p class="pm-lb">뺀 회의록</p>{back}' if back else "")
        + f'</div><div class="pm-btns">{drop}<button type="submit" class="pm-cta">저장</button></div></form>')


# ── 몸 ─────────────────────────────────────────────────────────────────

def _root(cid, token, mode, inner, name=""):
    """`data-name` 은 지금 이름이다 — 이름을 고치면 스크립트가 몸 밖의 머리와 문서 제목도 이것으로 맞춘다."""
    return (f'<div id="cu" tabindex="-1" data-mail="{mode}" data-cu-url="{ui.url(f"{PREFIX}{cid}")}" data-token="{ui.esc(token)}" data-new-issue="customer={cid}"{_data(name=name)}>{inner}</div>')


def render(conn, cid, token, open_kind="", fetch=""):
    """화면의 몸 `<div id="cu" …>`. 없는 고객이면 None. 바깥 망에 가지 않는다. `open_kind` 는 처음에 고른 종류, `fetch` 는 이 몸이 선 뒤
    스크립트가 메일을 받을지다 — `"stale"` 은 낡았을 때만, `"always"` 는 메일을 켠 관제소면 늘, 빈 글은 받지 않는다."""
    now = tracker._now()
    try:
        v = customer_log.gather(conn, cid, now)
    except Exception as e:  # noqa: BLE001 — 이름표를 못 읽는 때다. 화면은 서고, 글에는 고객 이름이 들 수 있어 종류만 적는다
        print(f"[customer_page] {type(e).__name__}", file=sys.stderr)
        return _root(cid, token, "still", '<section class="card cu-card cu-empty">'
                     f'<p class="cu-bad">{ui.icon("warning")}기록을 못 읽었다</p><p>회의록과 이슈는 제 화면에서 볼 수 있다.</p>{_again(cid)}</section>')
    if v is None:
        return None
    on = v["mail"]["state"] != "off"
    wait = on and (fetch == "always" or fetch == "stale" and v["mail"]["stale"])
    modes, days = ("wait", "lost", "still") if on else ("still",), defaults.get(conn, "customer.reply_days")
    return _root(cid, token, "wait" if wait else "still",
                 f'<div class="cu-two"><div>{_left(v, cid, modes, days, now)}{_past(v, cid, modes, days, open_kind, now)}</div>'
                 f"<div>{_projects(v, cid, now)}{_basis(v, now)}</div></div>{_plates(v, token)}", v["customer"]["name"])


# ── HTTP ───────────────────────────────────────────────────────────────

def _id(path, tail=""):
    m = re.fullmatch(re.escape(PREFIX) + "([0-9]{1,18})" + tail, path)
    return int(m[1]) if m else 0


def _gone():
    return (f'<section class="card cu-card cu-empty"><p>없는 고객이다</p><p class="cu-meta">뺐거나 주소가 다르다.</p>'
            f'<a class="cu-txb" href="{ui.url(LIST[0])}">{LIST[1]}</a></section>')


def _shell(title, body, **more):
    return ui.page(title, f'<style>{ui.NAMEFORM_CSS}{ui.CUPAN_CSS}{ui.CUSTOMER_CSS}</style><div class="cu-back">{ui.stage_back_html(*LIST)}</div>{body}',
                   active="/customers", head=(None, "고객 기록", None), **more)


def page(path, q, token):
    """`GET /customers/<번호>` → `(코드, html)`. `?kind=` 는 처음에 고를 종류, `?fresh=1` 은 메일을 늘 새로 받는다(당겨 읽기와 「다시 받기」)."""
    cid = _id(path)
    conn = tracker.connect()
    try:
        try:
            who = cid and next((c for c in customer.book(conn).all() if c["id"] == cid), None)
        except Exception as e:  # noqa: BLE001 — 이름표를 못 읽는 때다. 몸의 「기록을 못 읽었다」가 서게 둔다(이름이 들 수 있어 종류만 적는다)
            print(f"[customer_page] {type(e).__name__}", file=sys.stderr)
            who = {"name": "고객"}
        body = who and render(conn, cid, token, (q.get("kind") or [""])[0], "always" if (q.get("fresh") or [""])[0] == "1" else "stale")
    finally:
        conn.close()
    if not body:
        return 404, _shell("고객", _gone())
    again = f"{PREFIX}{cid}?fresh=1"
    acts = [("new", "이 고객 이슈", "note_add", "new")]
    acts += [(k, text, icon, k) for k, text, icon in (("notes", "회의록 잇기", "mic"), ("names", "이름 고치기", "edit"),
                                                      ("sites", "납품 사이트", "deployed_code")) if f'data-pact="{k}"' in body]
    if customer_log.has_mail():
        body += f'<a data-cu-mailgo data-pact="mail" href="{ui.url(again)}" hidden>메일 다시 받기</a>'
        acts.append(("mail", "메일 다시 받기", "refresh", "mail"))
    acts.append(("list", LIST[1], KINDS["project"][1], LIST[0]))
    return 200, _shell(who["name"], f'{body}<div data-ptr-go="{ui.esc(ui.url(again))}" hidden></div>'
                       f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script><script>{ui.NAMEFORM_JS}</script><script>{ui.CUPAN_JS}</script><script>{ui.CUSTOMER_JS}</script>', acts=tuple(acts))


def _part(path, q, token, tail, mail):
    cid = _id(path, tail)
    conn = tracker.connect()
    try:
        if cid and mail:
            customer_log.mail_fetch(conn, cid)
        body = cid and render(conn, cid, token, (q.get("kind") or [""])[0])
    finally:
        conn.close()
    return (200, body) if body else (404, _gone())


def fragment(path, q, token):
    """`GET /customers/<번호>/body` → 지금 값으로 다시 그린 몸 `#cu`. 바깥 망에 가지 않는다."""
    return _part(path, q, token, "/body", False)


def mail_fragment(path, q, token):
    """`GET /customers/<번호>/mail` → 메일을 받은 뒤의 몸 `#cu`. 몇 초 걸린다. 못 받아도 200 이고 까닭이 그 몸에 선다."""
    return _part(path, q, token, "/mail", True)


def delete_page(path, _q, token):
    """`GET /customers/<번호>/delete` — 스크립트 없이 고객을 뺄 때 한 번 더 묻는 화면."""
    cid = _id(path, "/delete")
    conn = tracker.connect()
    try:
        name = customer.book(conn).name(cid)
    finally:
        conn.close()
    if not name:
        return 404, _shell("고객", _gone())
    here = f"{PREFIX}{cid}"
    return 200, _shell(name, f'<form class="card cu-card cu-empty" method="post" action="{ui.url(here)}/delete">{ui.hidden("token", token)}{ui.hidden("sure", 1)}'
                       f'{ui.hidden("page", 1)}<p>{ui.esc(repo_state.josa(name, "을", "를"))} 뺄까</p><p class="cu-meta">이름과 고친 것, 뺀 기록이 함께 지워져 되돌릴 수 없다. '
                       f'회의록과 이슈는 그대로다.</p><button type="submit" class="cu-txb">{ui.icon("delete_outline")}고객 빼기</button>'
                       f'<a class="cu-txb" href="{ui.url(here)}">그만</a></form>')


def answer(path, q, token):
    """콘솔이 `/customers/` 아래 GET 을 넘기는 문. 고치는 판의 조각은 `customer_edit.panel` 이 먼저 받는다."""
    return (delete_page if path.endswith("/delete") else mail_fragment if path.endswith("/mail") else fragment if path.endswith("/body") else page)(path, q, token)
