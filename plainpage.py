"""plainpage — 「대화」 화면 `/talk`(이슈 #20544)의 그리기. 자료는 `plainlist`, 값과 동작은 `plainchat`, 주소를 가르는 것은 `console`.

- `render_page` — 화면 한 장: 목록 칸, 새 대화 칸, 대화 칸(iframe). `iid` 를 주면 그 대화를 고른 채 선다. 폰과 따로 창의
  `/talk/<번호>` 는 이 틀이 아니라 대화 면 자체다(`console.Handler._get_plain`).
- `render_list` — 목록 조각 `GET /talk/list`(질의 `q`·`before`·`arch=1`). 화면 첫 그림도 같은 글이다. 못 읽으면 던지고, 부르는 쪽이
  `error_html` 을 낸다.

화면 스크립트 `web/plainchat.js` 가 잡는 손잡이:

- `#pc` 뿌리 — `data-sel`(고른 번호, 없으면 0) · `data-home`(`/talk`) · `data-list`(조각 주소) · `data-open`(`POST /talk/open` 주소) · `data-item`·`data-frame`(대화 하나의 주소와
  iframe 주소 — `/0` 자리에 번호를 넣는다). 주소는 접두가 붙은 채다. 폭을 재는 컨테이너이고 칸 셋은 그 안 `.pc-two` 에 선다
- `.pc-lst` 목록 칸 — `[data-pc-filter]` 거르기 칸 자리(빈 목록이면 칸 대신 `<template>`), `[data-pc-rows]` 조각이 들어가는 구르는 자리
- 조각 `[data-pc-list]` — `data-at`(읽은 시각) · `data-empty`(대화가 하나도 없음). 안에 `section.pc-g[data-g]`(묶음) > `.pc-rw` >
  `a.pc-row[data-id][data-state]`, 끝에 `.pc-end`(`[data-before]` 더 보기, `[data-arch]` 보관 여닫기). 관제소 밖에서 연 세션 가운데 번호가 아직
  없는 행은 `data-id` 대신 `data-sid`(세션 번호)를 달고 `href` 가 `/talk?open=<sid>` 다 — 눌러야 번호가 생긴다(`POST /talk/open`, 스크립트 없이
  그 주소로 오면 「이 세션을 대화로 연다」 폼 하나가 선다. GET 은 아무것도 만들지 않는다)
- `#pc-new` 새 대화 칸 — `[data-pc-place]`·`[data-pc-model]` 판을 여는 단추, `[data-pc-norepo]` 「저장소 없이」, `[data-pc-v=…]` 값 글자,
  `form[data-pc-form]` 과 글 칸 `#pc-text`. `data-pc-last` 는 「저장소 없이」를 풀 때 돌아갈 폴더
- 판의 몸 `<template id="pc-place">`(`[data-repo]`)·`<template id="pc-model">`(모델 줄 `[data-model]`, effort 칸 `[data-effort]`,
  안내 줄 `[data-pc-note]`. 뿌리 `[data-pc-pick]` 의 `data-m0`·`data-e0` 은 처음 값, `data-raw` 는 설정에 적힌 effort),
  못 읽음 줄 `<template id="pc-stale">`, 번호를 못 만들었다는 줄 `<template id="pc-nope">`(`[data-pc-why]` 까닭),
  붙인 파일을 빼는 아이콘 `<template id="pc-x">`
- 행 메뉴의 몸 `<template id="pc-rowmenu">`(`web/plainrow.js`) — `[data-pc-op]` 동작, `[data-pc-win]` 새 창, `[data-pc-rt]`·`[data-pc-rs]`·`[data-pc-rn]`
  이름·상태·번호(`[data-pc-num]` 번호 줄), `[data-pc-why]` 보관이 쉬는 까닭. 번호 없는 행에는 `[data-pc-op=adopt]` 하나만 선다
- `#pc-talk` 대화 칸 — `[data-pc-back]`(한 칸일 때만 보인다), `iframe#pc-frame`
"""
import datetime as dt
import json
import re
import sqlite3
import sys
import urllib.parse

import acctroom
import defaults
import driver
import plainchat
import plainlist
import plainoutside
import repo_pick
import repos
import scope as scopes
import tracker
import ui

PATH = plainchat.PATH
LIST_PATH = PATH + "/list"
ITEM_RE = re.compile(re.escape(PATH) + r"/(\d{1,9})", re.ASCII)      # 대화 하나의 주소

PLACEHOLDER = "무엇이든 묻거나 시킨다"
NO_REPO_SUB = "어느 저장소도 읽지 않는다"
# 상태 → 글자색. 상태 낱말이 없는 것은 답을 마친 대화다
_TONE = {"wait": "c-warn", "work": "c-ok", "new": "c-acc", "fail": "c-dan", "hold": "c-warn"}
_HOT = ("wait", "new", "fail")                                         # 이름을 굵게 세우는 상태


def _q1(q, key):
    return ((q or {}).get(key) or [""])[0]


def _to(path=PATH, **query):
    """콘솔 안 주소(접두 없음 — 쓰는 자리가 `ui.addr` 로 잇는다). 지금 화면의 잠시 보기(`repo=`)를 잇고 빈 값은 뺀다. `repo` 를 주면 그
    값이 이긴다."""
    query = {k: v for k, v in query.items() if v}
    s = path + ("?" + urllib.parse.urlencode(query) if query else "")
    return s if "repo" in query else ui.with_peek(s)


# ── 목록 ────────────────────────────────────────────────────────────────────


def _mark(text, q):
    """거른 글을 `<mark>` 로 — 첫 자리 하나."""
    m = re.search(re.escape(q), text, re.I) if q else None
    if not m:
        return ui.esc(text)
    return f"{ui.esc(text[:m.start()])}<mark>{ui.esc(m.group(0))}</mark>{ui.esc(text[m.end():])}"


def _time(at, now, day):
    """행의 시각 — 날짜 묶음 안(`day`)과 오늘은 `HH:MM`, 그 밖은 날짜."""
    if day or at[:10] == now.strftime("%Y-%m-%d"):
        return at[11:16]
    return at[5:10] if at[:4] == now.strftime("%Y") else at[:10]


def _row(r, *, q, sel, now, day):
    tone = _TONE.get(r.state, "")
    ic = ui.icon(r.icon, fill=r.fresh) if r.icon else '<i class="pc-dot"></i>'
    sub = []
    if r.archived:
        sub.append("<b>보관</b>")
    if r.state_word:
        sub.append(f'<b class="{tone}">{ui.esc(r.state_word)}</b>')
    if r.repo:
        sub.append(_mark(r.repo, q))
    if r.issue_no:
        sub.append(f"이슈 #{r.issue_no}" + (" 닫힘" if r.issue_closed else ""))
    if r.outside:
        sub.append(plainlist.OUT_WORDS[r.outside])
    if r.sub:
        sub.append(_mark(r.sub, q))
    # 번호가 없는 행은 열쇠가 세션 번호다 — 링크는 열기 쪽지(`open_note`)로 가고, 스크립트가 누름을 `POST /talk/open` 으로 바꾼다
    href, key = (_to(PATH, open=r.sid), f'data-sid="{ui.esc(r.sid)}"') if r.sid else (_to(f"{PATH}/{r.id}"), f'data-id="{r.id}"')
    return (f'<div class="pc-rw"><a class="pc-row{" hot" if r.state in _HOT else ""}" href="{ui.esc(ui.addr(href))}" {key}'
            f' data-state="{ui.esc(r.state)}"' + (' data-pinned="1"' if r.pinned else "") + (' data-archived="1"' if r.archived else "")
            + (' data-can-archive="1"' if r.can_archive else "") + (f' data-why="{ui.esc(r.arch_note)}"' if r.arch_note else "")
            + (' data-can-place="1"' if r.can_place else "") + (f' data-issue="{r.issue_no}"' if r.issue_no else "")
            + (' data-gone="1"' if r.gone else "") + (f' data-place="{ui.esc(r.repo + ("" if r.repo == repos.NO_REPO_NAME else " 폴더"))}"' if r.repo else "") + (f' data-out="{ui.esc(plainlist.OUT_WORDS[r.outside])}"' if r.outside else "") + " data-nav-item" + f' title="{ui.esc(r.title)}"' + (' aria-current="true"' if r.id and r.id == sel else "")
            + f'><span class="pc-ic {tone}">{ic}</span><span class="pc-mid"><span class="pc-t">'
            + (f'<span class="pc-pin">{ui.icon("push_pin")}</span>' if r.pinned else "") + f'{_mark(r.title, q)}</span>'
            f'<span class="pc-u"><span class="pc-s">{" · ".join(sub)}</span><span class="pc-tm num">{ui.esc(_time(r.at, now, day))}</span>'
            "</span></span></a>" + _quick(r) + "</div>")


def _quick(r):
    """마우스를 올린 행 끝의 단추 하나 — 보관, 보관함에서는 되돌리기(이슈 #20618). 할 수 없는 행에는 없다(까닭은 행 메뉴가 말한다). 터치에서는
    CSS 가 감추고(밀기가 그 몫이다), 키보드는 행 메뉴(`.`)로 가므로 Tab 차례에 넣지 않는다."""
    op, icon, label = ("unarchive", "undo", "목록으로 되돌리기") if r.archived else ("archive", "inventory_2", "보관")
    if not (r.archived or r.can_archive):
        return ""
    return f'<button type="button" class="pc-qa" tabindex="-1" data-pc-quick="{op}" aria-label="{label}" title="{label}">{ui.icon(icon)}</button>'


def _group(name, rows, *, q, sel, now):
    wait = name == plainlist.WAIT_GROUP
    day = not q and not wait and name != plainlist.PIN_GROUP
    head = ui.esc(name) + (f' <span class="cnt num">{len(rows)}</span>' if wait else "")
    if q:
        head += f'<a class="pc-lnk" href="{ui.esc(ui.addr(_to()))}" data-pc-clear>필터 지우기</a>'
    return (f'<section class="pc-g" data-g="{ui.esc(name)}" aria-label="{ui.esc(name)}"><h2 class="pc-gh{" w" if wait else ""}">{head}</h2>'
            + "".join(_row(r, q=q, sel=sel, now=now, day=day) for r in rows) + "</section>")


def _end(page, arch, q):
    """목록 끝의 단추들 — 이어 받기(주소가 있어 스크립트 없이도 간다)와 보관 여닫기."""
    out = ""
    if page.more:
        out += (f'<a class="pc-more" href="{ui.esc(ui.addr(_to(q=q, arch="1" if arch else "", before=page.more)))}" data-before="{ui.esc(page.more)}">'
                f'{ui.icon("expand_more")}더 오래된 대화 {plainlist.PAGE}개 더 보기</a>')
    if arch:
        out += f'<a class="pc-more" href="{ui.esc(ui.addr(_to()))}" data-arch="0">{ui.icon("chevron_left")}대화 목록으로</a>'
    elif not q:
        out += f'<a class="pc-more" href="{ui.esc(ui.addr(_to(arch="1")))}" data-arch="1">{ui.icon("inventory_2")}보관한 대화 보기</a>'
    return f'<div class="pc-end">{out}</div>'


def _zero(page):
    """행이 없을 때의 글. 다른 저장소에 있으면 그리 가는 줄을 더한다(판단 33)."""
    q, arch, archived = page.zero["q"], page.zero["arch"], page.zero["archived"]
    over = (f'<a class="btn ghost" href="{ui.esc(ui.addr(_to(q=q, arch="1" if arch else "", repo=scopes.ALL)))}" data-keep-label="next">'
            f'{ui.icon("source")}전체에서 {page.elsewhere}건 보기</a>' if page.elsewhere else "")
    if q:
        return (ui.filter_zero("대화가", q) + '<div class="pc-empty"><p class="c-mut">보관한 대화와 주고받은 글까지 찾았다. '
                f'최근 10분의 답은 아직 빠질 수 있다.</p>{over}<a class="pc-lnk" href="{ui.esc(ui.addr(_to()))}" data-pc-clear>필터 지우기</a></div>')
    if arch:
        return f'<div class="pc-empty"><p>보관한 대화가 없다</p>{over}</div>' + _end(page, True, "")
    if over:
        body = f'<p>보는 저장소에는 대화가 없다</p>{over}'
    elif archived:
        body = "<p>대화를 모두 보관했다</p>"
    else:
        body = ('<p class="pc-b">여기서 첫 대화를 시작한다</p><p class="c-mut">글 칸에 묻거나 시킬 일을 쓰면 세션이 바로 뜬다. '
                "나가도 이 목록에 남아 다시 이어 간다.</p>")
    return f'<div class="pc-empty">{body}</div>' + (_end(page, False, "") if archived else "")


def _blank(page):
    """대화가 하나도 없나 — 그때만 거르기 칸이 없다(판단 22)."""
    z = page.zero
    return bool(z) and not z["q"] and not z["arch"] and not z["archived"] and not page.elsewhere


def _list(conn, q, agents, sel=0):
    """(조각 글, 대화가 하나도 없나). 기록이 새로워진 대화를 다시 적는 것은 `plainlist.build` 가 먼저 한다."""
    text, arch, now = " ".join(_q1(q, "q").split()), _q1(q, "arch") == "1", dt.datetime.now()
    page = plainlist.build(conn, scope=ui.shown_scope(), q=text, before=_q1(q, "before"), arch=arch, agents=agents, now=now)
    blank = _blank(page)
    body = _zero(page) if page.zero else (
        "".join(_group(name, rows, q=text, sel=sel, now=now) for name, rows in page.groups) + _end(page, arch, text))
    return (f'<div class="pc-list" data-pc-list data-at="{now:%H:%M}" data-room="{ui.esc(json.dumps(_room(conn), ensure_ascii=False))}"'
            + (' data-empty="1"' if blank else "") + f">{body}</div>"), blank


def render_list(conn, q, agents=None):
    """목록 조각. `q` 는 `parse_qs` 사전, `agents` 는 산 세션 행 목록(못 읽었으면 None)."""
    return _list(conn, q, agents)[0]


def open_note(conn, token, sid):
    """`/talk?open=<세션>` 위에 서는 쪽지 — 스크립트 없이 번호 없는 행(`a[data-sid]`)을 누르면 오는 주소다. GET 은 아무것도 만들지 않고, 만드는
    것은 이 폼의 POST(`/talk/open`) 하나다. 열 수 없는 세션이면 그 말만 한다. 세션 번호 꼴이 아니면 쪽지가 없다."""
    if not plainoutside.SID_RE.fullmatch(sid or ""):
        return ""
    if not plainoutside.can(conn, sid):
        return (f'<div class="pc-note" role="alert">{ui.icon("warning")}<div><b>대화로 열 수 없는 세션이다</b><p>기록이 지워졌거나 관제소나 다른 세션이 '
                "일하려고 띄운 것이다.</p></div></div>")
    return (f'<form class="pc-open" method="post" action="{ui.esc(ui.addr(plainoutside.OPEN_PATH))}" data-pc-open>'
            f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="sid" value="{ui.esc(sid)}">'
            f'<p><b>이 세션을 대화로 연다</b></p><p class="c-mut">관제소 밖에서 시작한 세션 <span class="num">{ui.esc(sid[:8])}</span> 에 번호를 주고 '
            "이 목록에 남긴다.</p>"
            f'<button type="submit" class="btn sm pri">{ui.icon("chat")}대화로 열기</button></form>')


def error_html():
    """목록을 못 읽었을 때 목록 자리에 서는 글 — 까닭은 서버 로그에 남는다."""
    return ('<div class="pc-note" role="alert" data-pc-err>' + ui.icon("warning") + '<div><b>목록을 읽지 못했다</b><p>새 대화는 시작할 수 있다.</p>'
            f'<a class="btn ghost" href="{ui.esc(ui.addr(_to()))}" data-pc-reload data-keep-label="next">{ui.icon("refresh")}다시 받기</a></div></div>')


def log_error(e):
    print(f"[plainpage] 목록을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _stale():
    """이미 그린 목록 위에 스크립트가 세우는 줄 — 다시 받기가 졌을 때."""
    return ('<template id="pc-stale"><div class="pc-note" role="alert" data-pc-err>' + ui.icon("warning")
            + '<div><b>목록을 다시 읽지 못했다</b><p><span data-pc-at></span>에 읽은 목록을 보이고 있다. 새 대화는 시작할 수 있다.</p>'
            f'<button type="button" class="btn ghost" data-pc-reload data-keep-label="next">{ui.icon("refresh")}다시 받기</button></div></div></template>'
            f'<template id="pc-x">{ui.icon("close")}</template>'
            '<template id="pc-nope"><div class="pc-note" role="alert" data-pc-open-err>' + ui.icon("warning")
            + '<div><b>이 세션을 대화로 열지 못했다</b><p data-pc-why></p></div></div></template>')


def _rowmenu():
    """행 메뉴의 몸(시안 장면 `row`) — `web/plainrow.js` 가 떠서 그 행에 맞지 않는 줄을 빼고 이름·번호를 채운다. 폰은 「새 창」 줄이 없다(CSS)."""
    def it(op, icon, label, more="", fill=False, cls=""):
        return (f'<button type="button" class="pc-mi{cls}" role="menuitem" data-pc-op="{op}">{ui.icon(icon, fill=fill)}<span class="pc-l">{label}</span>{more}</button>')
    t = "<kbd>t</kbd>" if ui.hotkeys_on() else ""
    return ('<template id="pc-rowmenu"><div class="pc-sh"><b data-pc-rt></b><span class="c-mut" data-pc-rs></span></div>'
            '<div class="pc-mis" role="menu" aria-label="이 대화">'
            + it("pin", "push_pin", "고정", t) + it("unpin", "push_pin", "고정 풀기", t, fill=True) + it("rename", "edit", "이름 바꾸기")
            + it("adopt", "chat", "대화로 열기") + it("promote", "add_task", "이슈로 바꾸기") + it("place", "source", "폴더 바꾸기")
            + f'<a class="pc-mi" role="menuitem" data-pc-win href="{ui.esc(ui.addr(PATH + "/0"))}?chrome=0">{ui.icon("open_in_new")}<span class="pc-l">새 창으로 열기</span></a>'
            + '<hr>' + it("archive", "inventory_2", "보관", '<span class="c-mut" data-pc-why></span>') + it("unarchive", "undo", "목록으로 되돌리기")
            + it("delete", "delete", "지우기", cls=" risk")
            + '<hr></div><div class="pc-sh c-mut num" data-pc-num>번호 #<span data-pc-rn></span> — 커밋과 머지 큐에 남는 번호</div></template>')


# ── 새 대화 칸 ──────────────────────────────────────────────────────────────


def _places(conn):
    """(폴더 줄 `[(키, 이름, 둘째 글, 고를 수 있나)]`, 처음 고른 키, 「저장소 없이」를 풀 때 돌아갈 키). 차례는 지금 값, 저장소 없음, 최근 쓴
    순, 나머지는 등록 차례다(판단 45)."""
    judged = {j["key"]: j for j in repo_pick.light_judged(conn)}
    cur = plainchat.pick_repo(conn, ui.shown_scope())
    recent = [repos.issue_tag_repo(conn, r["issue_id"]) for r in conn.execute(
        "SELECT issue_id FROM plain_chat ORDER BY created DESC, issue_id DESC LIMIT 50").fetchall()]
    keys = [k for k in dict.fromkeys([cur, repos.NO_REPO, *recent, *judged]) if k == repos.NO_REPO or k in judged]
    if cur not in keys:
        cur = repos.NO_REPO
    rows = []
    for k in keys:
        j = judged.get(k)
        rows.append((k, repos.NO_REPO_NAME, NO_REPO_SUB, True) if j is None else
                    (k, j["name"], j["path"] if j["can_launch"] else j["caps"]["session"]["text"] or j["word"], repo_pick.pickable(j)))
    last = next((k for k, _n, _s, ok in rows if ok and k != repos.NO_REPO), "")
    return rows, cur, last


BLANK = ("", "-")                # 모델이나 effort 를 정하지 않은 값


def _levels():
    return driver.get(driver.CLAUDE).models().efforts


def _model_label(model):
    return "기본 모델" if model in BLANK else driver.label(model)


def _model_name(model, effort):
    return _model_label(model) + (f" · {effort}" if effort not in BLANK else "")


def _unset(conn):
    """새 대화 칸에서 아무것도 안 고르면 서버가 쓸 (모델, effort) — 구동기에 맞추기 전의 설정 값이다."""
    o = plainchat._opts(conn, {"launch_model": "", "launch_effort": ""})
    return o["model"], o["effort"]


def _models(conn):
    """(모델 줄 `[driver.Row]` — 처음 모델이 들어 있다, 처음 값 `(모델, effort)`, 그 값의 출처)."""
    model, effort = _unset(conn)
    first = driver.launch_values(model, effort)      # 지금 띄우면 실제로 쓸 값
    rows = list(driver.catalog("session", conn))
    own = any(plainchat.setting_value(conn, k) for k in ("chat.model", "chat.effort"))
    src = "설정 「대화」" if own else "세션 발사 기본값"
    if first[0] != (model if own else defaults.get(conn, "launch.model")):
        src = f"「{driver.LABELS[driver.pick(conn, model or '-')]}」 구동기 기본값"      # 설정의 모델을 그 구동기가 안 받는다
    if first[0] not in [r.name for r in rows]:
        rows.insert(0, driver.Row(first[0], _model_label(first[0]), "", _levels()))
    return rows, first, src


def _radio(on, attrs, name, sub, ok=True):
    return (f'<button type="button" class="pc-mi" role="menuitemradio" aria-checked="{"true" if on else "false"}" {attrs}{"" if ok else " disabled"}>'
            f'<span class="pc-ck">{ui.icon("check")}</span><span class="pc-l">{ui.esc(name)} <span class="c-mut">{ui.esc(sub)}</span></span></button>')


def _efforts(first, models):
    """effort 칸 — Claude 의 다섯 단계 뒤에 다른 구동기의 모델만 받는 단계, 처음 값이 비었으면 「기본」이, 단계 밖의 값이면 그 값이 맨 앞. 못 고르는 단계는 스크립트가 흐린다(`wdModelPick.fit`)."""
    levels = tuple(dict.fromkeys((*_levels(), *(v for m in models for v in m.efforts))))
    cells = ([(first, "기본")] if first in BLANK else [(first, first)] if first not in levels else []) + [(v, v) for v in levels]
    return "".join(f'<button type="button" role="radio" aria-checked="{"true" if v == first else "false"}" tabindex="{0 if v == first else -1}"'
                   f' data-effort="{ui.esc(v)}">{ui.esc(label)}</button>' for v, label in cells)


def _model_sub(row, first, src):
    """모델 줄의 둘째 글 — Claude 밖 구동기의 이름, 처음 값이면 그 출처."""
    whose = driver.LABELS.get(row.driver, "") if row.driver != driver.CLAUDE else ""
    said = src if row.name == first else ""
    return " · ".join(x for x in ("" if f"「{whose}」" in said else whose, said) if x)


def _panels(places, cur, models, first, src, raw):
    """폴더 판과 모델 판의 몸 — 스크립트가 떠서 판(데스크톱)이나 시트(폰)에 넣는다."""
    place = "".join(_radio(k == cur, f'data-repo="{ui.esc(k)}" data-name="{ui.esc(n)}" data-sub="{ui.esc(s)}"', n, s, ok) for k, n, s, ok in places)
    model = "".join(_radio(m.name == first[0], f'data-model="{ui.esc(m.name)}" data-name="{ui.esc(m.label)}"', m.label, _model_sub(m, first[0], src)) for m in models)
    return ('<template id="pc-place"><div class="pc-sh"><b>어느 폴더에서 시작하나</b><span class="c-mut">시작한 뒤에는 못 바꾼다</span></div>'
            f'<div class="pc-mis" role="menu" aria-label="폴더">{place}</div><button type="button" class="pc-mi" data-pc-model aria-haspopup="dialog">'
            f'{ui.icon("memory")}<span class="pc-l">모델</span><span class="c-mut" data-pc-v="model">{ui.esc(_model_name(*first))}</span>{ui.icon("chevron_right")}</button></template>'
            f'<template id="pc-model"><div data-pc-pick data-m0="{ui.esc(first[0])}" data-e0="{ui.esc(first[1])}" data-raw="{ui.esc(raw)}">'
            f'<div class="pc-sh"><b>모델</b><span class="c-mut">고른 값은 이 대화에만 쓴다. 처음 값은 {ui.esc(src if "「" in src else f"설정 「{src}」")}이다.</span></div>'
            f'<div class="pc-mis" role="menu" aria-label="모델">{model}</div>'
            '<div class="pc-lg"><b>effort</b> <span class="c-mut">높을수록 오래 생각하고 한도를 더 쓴다</span></div>'
            f'<div class="pc-seg" role="radiogroup" aria-label="effort">{_efforts(first[1], models)}</div>'
            '<p class="pc-fitn c-mut" role="status" data-pc-note></p></div></template>')


def _room(conn):
    """새 대화 칸이 쓰는 계정 여유의 글(`plainchat.room`)과 「계정」 줄(`account`, HTML) — 목록 조각에도 실려 30초마다 맞춘다."""
    r = plainchat.room(conn)
    return {**{k: r[k] for k in ("ok", "head", "new", "label")}, "account": _account(r)}


def _account(room):
    """계정 줄의 글 — 이번 주 쓴 만큼과 잰 때. 여유가 없으면 쓴 양, 기준, 새로 채워지는 때(판단 24)."""
    if not room["ok"]:
        return f'<span class="c-warn">여유 없음 <span class="pc-sm">{ui.esc(room["fact"])}</span></span>'
    a = acctroom.active()
    if not a or a.get("weekly") is None:
        return '<span class="c-mut">이번 주 쓴 양을 아직 못 쟀다</span>'
    at = dt.datetime.fromtimestamp(a["ts"])
    return f'이번 주 {a["weekly"]}% 씀 <span class="c-mut">{at:%m-%d %H:%M} 에 잼</span>'


def _new(conn, token, hidden):
    """새 대화 칸과 판의 몸. 두 칸에서는 오른쪽 칸, 한 칸에서는 목록 밑 바닥 줄이다 — 한 칸에서는 머리·안내·세 줄을 감추고
    `.pc-opts` 한 줄을 보인다(가르는 것은 CSS, DOM 은 하나)."""
    places, cur, last = _places(conn)
    models, first, src = _models(conn)
    name, sub = next((n, s) for k, n, s, _ok in places if k == cur)
    model, none, keys = _model_name(*first), cur == repos.NO_REPO, ui.hotkeys_on()      # 글자 키와 ← 는 단축키를 켰을 때만 먹는다
    v_name, v_model = f'<b data-pc-v="repo">{ui.esc(name)}</b>', f'<span data-pc-v="model">{ui.esc(model)}</span>'
    room = _room(conn)
    tog = (f'<button type="button" class="pc-tog" data-pc-norepo aria-pressed="{"true" if none else "false"}"'
           f'{ui.tip("어느 저장소도 읽지 않고 시작한다")}><span class="pc-ck">{ui.icon("check")}</span>저장소 없이</button>')
    return (
        f'<section class="pc-face" id="pc-new" aria-label="{plainchat.NEW}" data-pc-last="{ui.esc(last)}"{" hidden" if hidden else ""}>'
        f'<header class="pc-hd">{ui.icon("add_comment")}<h2>{plainchat.NEW}</h2></header>'
        '<div class="pc-flow"><div class="pc-how"><p>세션이 고른 폴더에서 바로 일한다. 코드를 고치면 작업 폴더를 따로 만들고 머지 큐로 올린다.</p>'
        f'<p class="c-mut">이슈로 넘길 부탁이면 <a href="{ui.esc(ui.addr("/secretary"))}">조수에게</a> 쓴다.</p></div>'
        '<div class="pc-facts">'
        f'<div class="pc-frow"><button type="button" class="pc-fact" data-pc-place aria-haspopup="dialog">{ui.icon("source")}<span class="pc-k">폴더</span>'
        f'<span class="pc-v">{v_name} <span class="c-mut" data-pc-v="sub">{ui.esc(sub)}</span></span>{ui.icon("expand_more")}</button>{tog}</div>'
        f'<button type="button" class="pc-fact" data-pc-model aria-haspopup="dialog">{ui.icon("memory")}<span class="pc-k">모델</span>'
        f'<span class="pc-v">{v_model} <span class="c-mut" data-pc-v="src">{ui.esc(src)}</span></span>{ui.icon("expand_more")}</button>'
        f'<div class="pc-fact">{ui.icon("token")}<span class="pc-k">계정</span><span class="pc-v num" data-pc-acct>{room["account"]}</span></div></div></div>'
        '<div class="pc-ft"><div class="pc-opts">'
        f'<button type="button" class="pc-opt" data-pc-place aria-haspopup="dialog" aria-label="폴더와 모델 — 지금 {ui.esc(name)}, {ui.esc(model)}">{ui.icon("source")}'
        f'<span class="pc-v">{v_name} <span class="c-mut">· {v_model}</span></span>{ui.icon("expand_more")}</button>{tog}</div>'
        f'<p class="pc-room" role="status" data-pc-room{" hidden" if room["ok"] else ""}>{ui.icon("token")}<span><b>{ui.esc(room["head"])}</b> '
        f'<span data-pc-roomt>{ui.esc(room["new"])}</span></span></p>'
        f'<p class="pc-msg" role="alert" data-pc-msg hidden></p><div class="pc-files" data-pc-files hidden></div>'
        f'<form class="pc-cmp" data-pc-form action="{ui.esc(ui.addr(plainchat.NEW_PATH))}" method="post" enctype="multipart/form-data">'
        f'<input type="hidden" name="token" value="{ui.esc(token)}"><input type="hidden" name="nonce" value="">'
        f'<input type="hidden" name="repo" value="{ui.esc(cur)}"><input type="hidden" name="model" value=""><input type="hidden" name="effort" value="">'
        f'<textarea id="pc-text" name="text" rows="1" aria-label="새 대화의 첫 글" placeholder="{PLACEHOLDER}" autocomplete="off" data-wd-compose></textarea>'
        f'<label class="btn ghost pc-file">{ui.icon("attach_file")}<span>파일</span><input type="file" name="files" multiple class="sr-only"></label>'
        f'<button type="submit" class="btn pri" data-pc-send aria-label="{ui.esc(room["label"])}">{ui.icon("send" if room["ok"] else "token")}<span data-pc-sl>{ui.esc(room["label"])}</span></button></form>'
        f'<div class="pc-kb" aria-hidden="true">{"<kbd>r</kbd> 글 쓰기 " if keys else ""}<kbd>Ctrl</kbd><kbd>Enter</kbd> 보내기 <kbd>Esc</kbd> 글 칸 밖으로'
        f'{" <kbd>←</kbd> 목록으로" if keys else ""}</div></div></section>'
        + _panels(places, cur, models, first, src, _unset(conn)[1]))


# ── 화면 ────────────────────────────────────────────────────────────────────


def _talk(iid, q):
    """대화 칸 — 대화 면을 iframe 에 싣는다(판단 43, 이슈 창과 같은 `wdiw=1` 길)."""
    src = ""
    if iid:
        sess = _q1(q, "session")
        tail = "&" + urllib.parse.urlencode({"session": sess}) if sess else ""
        src = f' src="{ui.esc(ui.addr(f"/issues/{iid}/talk?{ui.IWIN_PARAM}=1{tail}"))}"'
    return (f'<section class="pc-talk" id="pc-talk" aria-label="{plainchat.NAME}"{"" if iid else " hidden"}>'
            f'<button type="button" class="pc-back" data-pc-back aria-label="뒤로 — {plainchat.NAME}">{ui.icon("chevron_left")}{plainchat.NAME}</button>'
            f'<iframe id="pc-frame" title="{plainchat.NAME}"{src}></iframe></section>')


def render_page(token, *, iid=0, q=None, agents=None):
    """`GET /talk`·`/talk/<번호>` — 목록 칸, 새 대화 칸, 대화 칸. 목록을 못 읽어도 새 대화 칸은 선다."""
    iid, conn = int(iid or 0), tracker.connect()
    try:
        try:
            body, blank = _list(conn, q, agents, iid)
        except (sqlite3.Error, OSError) as e:
            log_error(e)
            body, blank = error_html(), False
        new = _new(conn, token, bool(iid))
        pick = ui.modelpick_tags(driver.pick_data(conn))
        row = plainchat.get(conn, iid) if iid else None
        ask = open_note(conn, token, _q1(q, "open")) if _q1(q, "open") else ""
    finally:
        conn.close()
    flt = ui.filter_box("이름이나 주고받은 글로", "대화", q=_q1(q, "q"), attrs="data-pc-q")
    html = (
        f"<style>{ui.PLAINCHAT_CSS}{ui.PLAINOPS_CSS}</style>"
        f'<div id="pc" class="pc{" sel" if iid else ""}" data-sel="{iid}" data-home="{ui.esc(ui.addr(PATH))}" data-list="{ui.esc(ui.addr(LIST_PATH))}"'
        f' data-open="{ui.esc(ui.addr(plainoutside.OPEN_PATH))}" data-item="{ui.esc(ui.addr(PATH + "/0"))}" data-frame="{ui.esc(ui.addr(f"/issues/0/talk?{ui.IWIN_PARAM}=1"))}">'
        f'<div class="pc-two"><div class="pc-lst"><header class="pc-hd"><h2>{plainchat.NAME}</h2>'
        f'<button type="button" class="pc-add" data-pc-new aria-label="{plainchat.NEW}" aria-pressed="{"false" if iid else "true"}"'
        f'{ui.tip(plainchat.NEW)}>{ui.icon("add_comment")}</button></header>'
        f'<div data-pc-filter>{f"<template>{flt}</template>" if blank else flt}</div>{ask}'
        f'<div class="pc-rows" data-pc-rows>{body}</div></div>'
        + new + _talk(iid, q) + _stale() + _rowmenu() + "</div></div>"
        f"<script>{ui.FILTERBOX_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.PLAINOPS_JS}</script>{pick}<script>{ui.PLAINCHAT_JS}</script>"
        f"<script>{ui.PLAINROW_JS}</script>")
    return ui.page(plainchat.NAME, html, active=PATH, recent=(row or {}).get("title") or "")
