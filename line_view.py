"""line_view — 머지 큐 맨 위 「무거운 시험 줄」 블록 그리기(이슈 #2669). 글은 `linewords`, 자료는 `linestate` 가 낸다.

여기는 고르지 않고 그리기만 한다. 꼴의 정본은 `specs/2026-12-25-heavy-line-2669-mockups/`(`decisions.md`, `work/src/core.js`)다.

- 행 하나 = `div.mq-item#ln-…` 안의 `button.mq-row.ln-row` 와 `template.mq-sheet`(펼친 자리와 폰 시트). 단추 안에는 링크·단추·div 가
  없다. 펼침·시트·더 보기 누름은 화면 스크립트 몫이고 여기 없어도 블록은 읽힌다.
- 접기는 마크업 하나에 class 로만 한다(`top3`·`top8`, 블록의 `is-open`, 표시한 `is-mine`) — 좁은 꼴·넓은 꼴은 `web/line.css` 가 가른다.
- 펼친 자리의 모든 링크는 `ui.url` 로 접두를 붙인다. 큐 요청 링크(`#mq<id>`)만 이 화면 안 조각이다."""
import defaults
import linestate
import linewords
import merge_rows_view
import ui

FOLD = (3, 8)        # 펴 두는 기다림 — 좁은 꼴, 넓은 꼴. 하나만 남으면 접지 않는다
NAMES_MAX = 6        # 「N건 더」 줄에 번호와 이슈를 적는 수
_TITLE = "무거운 시험 줄"


def _ic(icon_html, cls=""):
    return f'<span class="mq-ic {cls}">{icon_html}</span>'


def _al(icon_html, cls, bold, sub="", *, quiet=False):
    """알림 한 칸 — `quiet` 는 한 줄(굵은 말 · 덧말), 아니면 두 줄(말, 링크)."""
    first = f"<p><b>{ui.esc(bold)}</b>{' · ' + sub if quiet and sub else ''}</p>"
    return (f'<div class="ln-al{" quiet" if quiet else ""}">{_ic(icon_html, cls)}<div>{first}'
            f'{f"<p>{sub}</p>" if sub and not quiet else ""}</div></div>')


def _section(head, body):
    return (f'<section class="mq-sec mq-line" data-sec="line" id="line" aria-label="{_TITLE}">'
            f'<div class="mq-sec-h">{_TITLE} <span class="n num">{ui.esc(head)}</span></div>{body}</section>')


def _unread(now):
    at = linestate.LAST_OK["at"]                # 콘솔이 다시 뜨면 모른다 — 그 말을 뺀다
    sub = f"마지막으로 읽은 때 {linewords.hm(at, now)}" if at else ""
    return _section("못 읽음", _al(ui.icon("sync"), "", "줄을 못 읽었다", sub, quiet=True))


# ── 글 조각 ────────────────────────────────────────────────────────────────────

def _num(iid, mine):
    return f'<span class="ln-n{" me" if iid == mine else ""}">#{int(iid)}</span>'


def _title(row, mine, here):
    """행의 이름 → `(HTML, 글, 여러 이슈인가)`. 묶음과 이슈가 다른 매인 호출은 번호를 모두 적고 첫 제목을 붙인다."""
    reqs, ids = row["reqs"], row["issue_ids"]
    if len(reqs) > 1 or len(ids) > 1:
        titles = _titles(row)
        nums = " ".join(_num(i, mine) for i in ids)
        text = " / ".join(f"#{i} {titles.get(i, '')}".strip() for i in ids)
        return f"{nums} — {ui.esc(titles.get(ids[0], '') if ids else '')}", text, True
    if row["issue_ids"]:
        iid = row["issue_ids"][0]
        return f"{_num(iid, mine)} {ui.esc(row['title'])}".strip(), f"#{iid} {row['title']}".strip(), False
    name = linewords.name(row, here)
    return ui.esc(name), name, False


def _titles(row):
    """행에 걸린 이슈의 제목 — 매인 호출의 것은 요청에 없어 `titles` 에 있다."""
    return {**{q["issue_id"]: q["title"] for q in row["reqs"]}, **row.get("titles", {})}


def _short(row, here):
    return f"#{row['issue_ids'][0]}" if row["issue_ids"] else linewords.name(row, here)


def _li(a, b=""):
    return f"<li>{a}{b}</li>"


def _issue_a(iid, title):
    text = f"#{iid} {title}".strip()
    return f'<a href="{ui.url(f"/issues/{int(iid)}")}" title="{ui.esc(text)}">{ui.esc(text)}</a>'


def _facts(row):
    """펼친 자리의 요청 줄이나 이슈 줄. 함께 도는 호출 수는 도는 행만 말한다."""
    same = f"같은 시험 {row['riders'] + 1}번을 한 번에 돈다" if row["state"] and row["riders"] else ""
    titles = _titles(row)
    if row["reqs"]:
        out = [_li(_issue_a(q["issue_id"], q["title"]) if q["issue_id"] is not None else "<span></span>",
                   f'<a class="ln-q" href="#mq{int(q["id"])}">큐 {int(q["id"])}</a>' if q["id"] else "")
               for q in row["reqs"]]
        asked = {q["issue_id"] for q in row["reqs"]}
        out += [_li(_issue_a(i, titles.get(i, ""))) for i in row["issue_ids"] if i not in asked]
        return f'<ul class="ln-li">{"".join(out)}</ul>'
    if row["issue_ids"]:
        span = f"<span>{same}</span>" if same else ""
        out = [_li(_issue_a(i, titles.get(i, row["title"] if not n else "")), "" if n else span)
               for n, i in enumerate(row["issue_ids"])]
        return f'<ul class="ln-li">{"".join(out)}</ul>'
    return f'<p class="ln-w">{same}</p>' if same else ""


def _when(row, line):
    """「때」 한 줄 — 온 때, 기다린 시간, 보통 시간. 모르는 값은 뺀다."""
    now, parts = line["now"], []
    if row["came"]:
        left = row["started"] if row["state"] == "run" else row["called"] if row["state"] == "called" else 0
        waited = left - row["came"] if left else 0
        parts.append(f"{linewords.hm(row['came'], now)} 에 " + (f"와서 {linewords.mins(waited)} 기다림" if waited >= 60 else "옴"))
    # 배치 게이트의 이 머신 몫은 보통 시간이 없다 — 같은 종류 이름으로 잰 값은 다른 일의 것이다
    usual = 0 if linewords.here_gate(row) else round(line["speed"].get((row["kind"], row["pc"]), 0))
    if usual:
        parts.append(f"보통 {usual}분")
    text = " · ".join(parts)
    if row["state"] == "called":
        text = f"{text}. " * bool(text) + "3분 안에 시작하지 못하면 줄로 돌아간다"
    return f'<p class="ln-w">{ui.esc(text)}</p>' if text else ""


def _detail(row, line, title, *, why=None, state=None):
    """펼친 자리 = 폰 시트의 내용. `state` 는 도는 행의 상태, `why` 는 기다리는 행의 까닭이다(줄이 꺼졌으면 둘 다 없이 때만)."""
    waited = linewords.ago(line["now"] - row["came"]) if row["came"] else ""
    wait = f"{waited} 기다림" if waited else ""
    h = []
    if state:
        meta = [row["pc"], linewords.who(row), state["time"]]
        h += [_facts(row), _when(row, line)]
        if row["cls"] == "batch":
            if row["sha"]:
                h.append(f'<p class="ln-w">잰 커밋 <code>{ui.esc(row["sha"][:10])}</code></p>')
            if row["label"].startswith("batch-gate"):
                h.append(f'<p class="ln-w"><a href="{ui.url("/batch")}">배치 화면 보기</a></p>')
        elif row["cls"] == "merge" and row["reqs"] and row["reqs"][0]["id"]:
            path = f"/merge/{int(row['reqs'][0]['id'])}/gate"
            h.append(f'<p class="ln-w"><a href="{ui.url(path)}">게이트 로그 보기</a></p>')
    elif not line["on"]:
        meta = [linewords.who(row), wait]
        h += [_facts(row), _when(row, line)]
    else:
        meta = [f"{row['no']}번째", linewords.who(row), wait]
        if why["long"]:
            h.append(f'<p class="ln-h">왜 기다리나</p><p class="ln-p">{ui.esc(why["long"])}</p>')
        if why["pcs"]:
            lis = "".join(_li(f'<a href="{ui.url("/infra/pc")}#pc-{ui.esc(n)}">{ui.esc(n)}</a>', f"<span>{ui.esc(t)}</span>")
                          for n, t in why["pcs"])
            h.append(f'<p class="ln-h">PC 마다</p><ul class="ln-li pc">{lis}</ul>')
        h.append(_facts(row))
    return (merge_rows_view.sheet_head(title, " · ".join(p for p in meta if p))
            + f'<div class="mq-body">{"".join(h)}</div>')


# ── 행 ─────────────────────────────────────────────────────────────────────────

def _item(row, line, mine, here, only, *, at=0, why=None, cls=(), tie=""):
    """행 하나. `at` 은 기다림의 자리(1부터, 도는 행은 0), `why` 는 그 까닭이다."""
    running = not at
    own = bool(mine) and mine in row["issue_ids"]
    title_html, title, many = _title(row, mine, here)
    classes = ["mq-item", *cls]
    if own:
        classes.insert(1, "is-mine")
    if running:
        state = linewords.state(row, line)
        said, vf, time_ = state["text"], "", state["time"]
        pc, kind = row["pc"], state["code"]
        k = f'<span class="ln-k">{_ic(ui.icon(state["icon"]), "k-run")}</span>'
    else:
        state = None
        said, vf, kind = why["text"], why["vf"], "wait"
        time_ = linewords.ago(line["now"] - row["came"]) if row["came"] else ""
        if why["phone"]:
            classes.append("stuck")
        if line["on"]:
            pc = "·".join(row["can"])
            k = f'<span class="ln-k num{tie}">{row["no"]}</span>'
        else:
            pc = row["pc"]
            k = f'<span class="ln-k">{_ic(ui.icon("schedule"), "k-queue")}</span>'
    key = ui.esc(row["key"])
    say = " ".join(p for p in ((row["pc"] if running else f"{row['no']}번째" if line["on"] else ""), title, said) if p)
    return (f'<div class="{" ".join(classes)}" id="{key}" data-mpkeep="{key}" '
            f'data-issues="{" ".join(str(int(i)) for i in row["issue_ids"])}" data-kind="{kind}"'
            + (f' data-at="{at}"' if at else "") + (' aria-current="true"' if own else "") + ">"
            f'<button type="button" class="mq-row ln-row" aria-expanded="false" aria-label="{ui.esc(say)}">{k}'
            f'<span class="ln-1"><span class="ln-pc{" go" if at else ""}">{ui.esc(pc or "—")}</span>'
            f'<span class="ln-t{" many" if many else ""}" title="{ui.esc(title)}">{title_html}</span></span>'
            f'<span class="ln-2"><span class="ln-y" title="{ui.esc(said)}">{ui.esc(said)}'
            + (f'<span class="ln-vf">{ui.esc(vf)}</span>' if vf else "")
            + f'</span><span class="ln-c">{ui.esc(linewords.who(row, bare=only == row["repo"]))}</span></span>'
            f'<span class="mq-tm num">{ui.esc(time_)}</span><span class="msr ln-ex" aria-hidden="true">expand_more</span></button>'
            f'<template class="mq-sheet">{_detail(row, line, title, why=why, state=state)}</template></div>')


def _rest(path, keep, icon_html, cls, text_html):
    """눌러 가는 한 줄. `path` 는 접두 없는 콘솔 경로다."""
    return (f'<a class="ln-rest" href="{ui.base()}{ui.esc(path)}" data-mpkeep="{ui.esc(keep)}">{_ic(icon_html, cls)}'
            f'<span>{text_html}</span></a>')


def _pc_path(name):
    return f"/infra/pc#pc-{name}"


def _other_run(row, line):
    """저장소를 골랐을 때 다른 저장소의 도는 시험 — PC 를 쥐고 있어 줄은 남지만 제목이 없고 펼치지 않는다."""
    state = linewords.state(row, line)
    said = f"{linewords.who(row)} 시험 {state['text']}"
    text = f'<b>{ui.esc(row["pc"])}</b> {ui.esc(said)}'
    return _rest(_pc_path(row["pc"]), row["key"], ui.icon(state["icon"]), "k-run", text)


def _runs(line, mine, here, only):
    """PC 차례(등록부 차례)대로 — 도는 것 한 줄씩. 도는 것이 없는 PC 는 손쓸 것만 제 줄이고 나머지는 한 줄에 모은다."""
    def draw(row):
        if only and row["repo"] != only and not (mine and mine in row["issue_ids"]):
            return _other_run(row, line)
        return _item(row, line, mine, here, only)

    out, free, names = [], {}, set()
    for p in line["pcs"]:
        names.add(p["name"])
        on = [r for r in line["running"] if r["pc"] == p["name"]]
        if on:
            out += [draw(r) for r in on]
            continue
        st = linewords.pc_state(p, line["now"], hot_wait=line["hot_wait"])
        if not st["own"]:
            free.setdefault(st["word"], []).append(p["name"])
            continue
        text = f'<b>{ui.esc(p["name"])}</b>{ui.esc(st["text"][len(p["name"]):])}'
        out.append(_rest(_pc_path(p["name"]), f"ln-pc-{p['name']}", ui.icon(st["icon"]), "k-wait", text))
    out += [draw(r) for r in line["running"] if r["pc"] not in names]        # 등록부에 없는 PC 의 시험도 빠뜨리지 않는다
    if free:
        words = ", ".join("·".join(f"<b>{ui.esc(n)}</b>" for n in ns) + f" {ui.esc(word)}" for word, ns in free.items())
        out.append(_rest("/infra/pc", "ln-rest", ui.icon("dns"), "", words))
    return "".join(out)


def _waits(line, mine, here, only):
    """기다리는 시험 — 머리, 행, 「N건 더」."""
    waiting, on = line["waiting"], line["on"]
    inside = [not only or r["repo"] == only for r in waiting]
    shown = [i for i, r in enumerate(waiting) if inside[i] or (mine and mine in r["issue_ids"])]
    if not shown:
        return ""
    count = sum(inside)
    whys = [linewords.why(r, line) for r in waiting]

    def marked(i):
        return bool(mine) and mine in waiting[i]["issue_ids"]

    def tied(i):
        """바로 이어진 번호끼리만 점선으로 잇는다 — 함께 갈 수 있는 같은 저장소 머지."""
        r = waiting[i]
        if not on or r["cls"] != "merge":
            return ""
        def joins(a, b):
            return (0 <= a and b < len(waiting) and waiting[a]["cls"] == "merge"
                    and waiting[a]["repo"] == waiting[b]["repo"] and whys[b]["code"] == "ride")
        ties = (" tie-u" if joins(i - 1, i) else "") + (" tie-d" if joins(i, i + 1) else "")
        return f" tie{ties}" if ties else ""

    vis, spot = {}, 0
    for i in shown:
        vis[i] = spot if inside[i] else 0          # 저장소 밖에서 표시한 이슈는 접기 셈에 안 든다
        spot += inside[i]
    hidden = {}                                     # 폭마다 접히는 자리 — 표시한 행을 빼고 하나뿐이면 접지 않는다
    for cap in FOLD:
        rest = [i for i in shown if vis[i] >= cap and not marked(i)]
        hidden[cap] = rest if count > cap + 1 and len(rest) > 1 else []
    rows = []
    for i in shown:
        cls = tuple(f"top{cap}" for cap in FOLD if i not in hidden[cap])
        rows.append(_item(waiting[i], line, mine, here, only, at=i + 1, why=whys[i], cls=cls, tie=tied(i)))
    more = []
    for cap in FOLD:
        rest = hidden[cap]
        if not rest:
            continue
        names = "".join(' · <span class="nb">' + (f"<b>{i + 1}</b> " if on else "") + f"{ui.esc(_short(waiting[i], here))}</span>"
                        for i in rest[:NAMES_MAX])
        if len(rest) > NAMES_MAX:
            names += f" · 외 {len(rest) - NAMES_MAX}건"
        more.append(f'<button type="button" class="ln-more m{cap}" data-mpkeep="ln-more{cap}" aria-expanded="false">'
                    f'{ui.icon("expand_more")}<span><b class="lb">{len(rest)}건 더</b><span class="ln-in">{names}</span></span></button>')
    return (f'<div class="ln-sub"><span class="b">{"기다리는 차례" if on else "기다리는 시험"}</span><span>기다린 시간</span></div>'
            + "".join(rows) + "".join(more))


# ── 알림과 블록 ────────────────────────────────────────────────────────────────

def _gone(mine, ended, now):
    link = f'<a href="{ui.url(f"/issues/{int(mine)}")}">이슈 보기</a>'
    if ended:
        return _al(ui.icon("check_circle"), "", f"#{mine} 시험 {linewords.hm(ended['at'], now)} 끝남",
                   f"{ui.esc(ended['word'])} · {link}", quiet=True)
    return _al(ui.icon("check_circle"), "", f"{linewords.josa(f'#{mine}', '는')} 지금 줄에 없다", link, quiet=True)


def _alarm(line):
    """멈춘 펌프나 못 떠나는 시험 — 접지 않고 맨 위에 선다."""
    now = line["now"]
    if line["halted"]:
        return _al(ui.icon("report_problem"), "k-halt", f"줄이 {linewords.hm(line['halted'], now)} 부터 멈춰 있다",
                   f'<a href="{ui.url("/infra/check")}">관제소 점검 보기</a>')
    row = next((r for r in line["waiting"] if r["id"] == line["stuck"]), None) if line["on"] and line["stuck"] else None
    if row is None:
        return ""
    off = [p["name"] for p in line["pcs"]
           if p["name"] in row["cands"] and p["reasons"] and p["reasons"][0]["code"] == "off"]
    links = ("".join(f'<a href="{ui.base()}{_pc_path(ui.esc(n))}">{ui.esc(n)} 다시 쓰기</a>' for n in off)
             or f'<a href="{ui.url("/infra/pc")}">PC 보기</a>')
    return _al(ui.icon("report_problem"), "k-halt", f"{row['no']}번째가 {linewords.ago(now - row['came'])} 못 떠난다", links)


def block_html(line, *, only="", mine=0, asked=False, ended=None, now):
    """블록 하나. `line` 은 `linestate.read` 의 것(None 이면 못 읽음), `only` 는 고른 저장소, `mine` 은 표시할 이슈,
    `asked` 는 그 이슈가 주소로 왔나(줄에 없으면 끝난 때를 말한다), `ended` 는 `linestate.ended` 의 것이다. `now` 는 epoch."""
    if line is None:
        return _unread(now)
    here = next((p["name"] for p in line["pcs"] if p["ssh"] == "local"), "tower")
    running, waiting = line["running"], line["waiting"]
    h = []
    if asked and mine and not any(mine in r["issue_ids"] for r in running + waiting):
        h.append(_gone(mine, ended, now))
    h.append(_alarm(line))
    if running or waiting:
        h.append(f'<div class="ln-head" aria-hidden="true"><span>{"차례" if line["on"] else ""}</span><span>PC</span>'
                 '<span>시험</span><span>부른 쪽</span><span>지금 · 까닭</span>'
                 f'<span class="r">{"돈 시간" if running else ""}</span><span></span></div>')
    h.append(_runs(line, mine, here, only))
    h.append(_waits(line, mine, here, only))
    if not line["on"]:
        h.append(f'<p class="ln-note">차례 없이 함께 돈다 · <a href="{ui.url("/settings")}#set-{defaults.form_name("line.on")}">'
                 '설정에서 줄 켜기</a></p>')
    return _section(linewords.head(line, only), "".join(h))
