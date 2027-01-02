"""group_view — 이슈 목록 작업 탭의 묶음 그림(이슈 #20762, 설계 `specs/2026-12-28-issue-list-less-20762-design.md` 3~5절).

어디에 서고 언제이고 무엇이 사실인가는 `issuegroup` 이 정하고 여기는 그리기만 한다. `sections` 가 `{묶음: section html}` 을 내고 짜임 셋
(`draw` — 위에서 아래로 `_board`, 세 열 `_cols`, 시간 순 한 줄 `_timeline`)은 그것을 늘어놓기만 한다. 행의 껍데기(열쇠, 시트, 밀기, ⋯)는 `flow_view.row_html(group=)` 이 그리고 속만 `row_body` 다. 이슈가 아닌 줄(멈춘 머지
큐, 안 닿는 PC)은 `made_row` 가 통째로 그린다.

접이의 단추는 `button[data-sf=<열쇠>]` 이고 편 것은 이 기기가 기억한다(`flow_view.SF_KEY`). 상자는 `aria-controls` 에 띄어 적은 id 모두다 — 고정한
행은 접히지 않아 접힌 구간이 끊긴다. 상자를 안 가리키는 단추도 있다: 폰만 줄이 넘칠 때이고, 그 줄(`.wf-po`)은 CSS 가 폰에서만 감춘다."""
import collections
import datetime as dt
import re
from typing import NamedTuple

import flow_view
import issuegroup
import linewords
import pcmark
import pulse_view
import scope
import ui

BY = {"resv": "빠른 것부터", "fresh": "오래된 것부터"}          # 머리에 남긴 차례의 기준
KINDS = (("dec", "결정"), ("mq", "머지"), ("issue", "이슈"))     # 왼쪽 메뉴의 숫자와 같은 이름, 같은 차례
FOLDED = ("later", "pins", "tail")                             # 머리가 곧 접이인 묶음
MIRROR = ("done", "pins", "tail")                              # 끝남 탭의 행을 비춘 묶음 — 거르기가 이 탭의 수에 안 센다
NONE, MORE, SHUT, ALL = "없음", "{n}건 더", "접기", "모두 보기"
AFTER = "앞 이슈가 끝나야 시작할 수 있는 것 {n}"
OPEN_ALL = "대기 모두 — 만든 순 「대기」"
# 짜임마다 먼저 보일 줄 {묶음: (데스크톱, 폰)}. 시간 순의 예약은 다 편다 — 앞으로의 차례가 그 짜임의 몫이다
SHOWS = {"list": issuegroup.SHOW, "cols": {"resv": (7, 7), "fresh": (5, 5), "done": (14, 14)},
         "time": {"resv": (10 ** 6, 10 ** 6), "fresh": (5, 5), "done": (4, 2)}}
COLS = (("now", "지금", ("me", "run")), ("next", "다음", ("resv", "fresh", "later")), ("end", "끝남", ("done", "pins", "tail")))
PENDING, UNREAD, REREAD = "세션 상태를 받는 중", "못 읽었다", "다시 읽기"


class Sess(NamedTuple):
    """세션 목록을 아직 모르는 형편 — `state` 는 「pending」(받는 중)이나 「failed」(못 읽음), `why` 는 못 읽은 까닭의 글. 알면 `Sess()` 다.
    `old` 는 아는 값이 낡았을 때의 한마디(「세션 목록 1분 전 값 · 새로고침 중」)다."""
    state: str = ""
    why: str = ""
    old: str = ""


# ── 행의 속 ──────────────────────────────────────────────────────────────────

def _when(w):
    """첫 칸 — 날짜와 시각이 함께면 날짜를 따로 싼다. 폰은 그 사이에서 줄이 갈린다."""
    text = f'<span class="wf-wd">{ui.esc(w.day)}</span> {ui.esc(w.time)}' if w.day and w.time else ui.esc(w.text)
    return f'<span class="wf-when">{text}</span>'


def _fact(row, group, fact):
    """사실 한 토막 — 고장은 표지를 달고, 안 본 리포트는 「봤음」이 지우는 표지(`flow_view.unseen_mark`)와 같은 이름이다."""
    if not fact.text:
        return ""
    if group in ("done", "pins") and row.get("unseen"):
        ids = " ".join(str(int(i)) for i in row["unseen"])
        return f'<span class="wf-fact rep wf-unseen" data-unseen="{ids}">{ui.icon("description")}{ui.esc(fact.text)}</span>'
    return (f'<span class="wf-fact{" " + fact.tone if fact.tone else ""}">{ui.icon("warning") if fact.tone == "bad" else ""}'
            f'{ui.esc(fact.text)}</span>')


def _seat(row, where):
    """처리 중 행의 세션이 도는 PC(이슈 #20908) — 산 세션이 없거나 관제소 PC 의 이름을 모르면 빈 글이다."""
    return (row.get("pc") or where.hub) if (row.get("session") or {}).get("live") else ""


def _facts(row, group, now, where=None):
    """둘째 덩이의 조각들 — 처리 중만 단계 글과 출력 칸이 함께 서고 나머지는 한 토막이다. 「안 정함」을 정리하는 범위에서는 그 이슈의 제안도 선다.

    `where`(`pcmark.Where`)가 있으면 처리 중은 다른 PC 에서 도는 세션의 이름을 앞에 세우고, 세션이 다른 PC 에 보낸 시험이 있으면 단계 글 대신 그것을 말한다.
    닿지 않는 PC 의 행은 사실 글이 그 이름을 이미 말한다."""
    fact, out = issuegroup.fact(row, group), []
    if group == "run":
        step, pc, sent = issuegroup.step_of(row), "", ""
        if where is not None:
            pc = "" if row.get("lost") else _seat(row, where) if where.list == "all" else row.get("pc") or ""
            sent = linewords.sent_text(row.get("sent_runs"), _seat(row, where), "row") if where.sent else ""
        out.append(f'<span class="pc-n" title="{ui.esc(pc)}">{ui.esc(pc)}</span>' if pc else "")
        out.append(f'<span class="wf-step sent" title="{ui.esc(sent)}">{ui.esc(sent)}</span>' if sent
                   else f'<span class="wf-step">{ui.esc(step)}</span>' if step else "")
        out.append(pulse_view.cell(row["tk"], now.timestamp(), slim=True) if row.get("tk") else "")
        fact = fact if fact.text != step else issuegroup.Fact("")
    out.append(_fact(row, group, fact))
    if row.get("repo_pick") == "sort" and row.get("repo_note"):
        out.append(f'<span class="wf-fact note">{row["repo_note"]}</span>')
    return "".join(out)


def _body(when, title, facts, repo, said=""):
    """링크 안의 속. 저장소 이름과 사실은 폰에서 둘째 줄 하나로 선다(`.wf-mt`). 둘 다 없는 줄에는 그 줄이 없다."""
    mt = (f'<span class="wf-mt"><span class="wf-fx" data-lp-m>{facts}</span>{repo}</span>' if facts or repo else "")
    return f'{_when(when)}<span class="wf-t" data-lp-t data-wd-name>{title}</span>{mt}{said}'


def row_body(row, group, *, now, names=False, where=None):
    """이슈와 세션 행의 속 — 언제 · 번호와 제목 · 사실 · 저장소. 이슈 없는 세션은 번호 자리 없이 제목이 앞에 선다."""
    mark = ui.driver_mark(row.get("drv"))
    title = mark + ui.esc(row["title"]) if row["free"] else f'<span class="id">#{int(row["iid"])}</span> {flow_view.pin_icon(row)}{mark}{ui.esc(row["title"])}'
    return _body(issuegroup.when(row, group, now), title, _facts(row, group, now, where), flow_view.repo_cell(row) if names else "",
                 flow_view.said_html(row.get("said")))


def halt_rows(halts):
    """정지한 머지 큐 `[(이름, 사유)]` → 줄의 재료. 멈춘 때는 사유 머리의 시각이고 손으로 세운 정지에는 없다."""
    out = []
    for label, why in halts:
        m = re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?", why or "")
        out.append(dict(issuegroup.halt_row("", label, m.group(0).replace(" ", "T") if m else ""), why=why))
    return out


def made_row(row, *, now, names=False):
    """이슈가 아닌 줄 — 멈춘 머지 큐는 머지 큐 화면으로, 안 닿는 PC 는 그 PC 의 이슈만 보는 목록으로 간다. 번호도 ⋯ 도 시트도 없다."""
    if row.get("pc"):                        # 그 PC 의 이슈마다 저장소가 다를 수 있어 저장소 칸은 비운다
        import pclost_view
        href, tip, name = pclost_view.href(row["pc"]), row["title"], ""
    else:
        href, tip = "/merge", row.get("why") or row["title"]
        name = row.get("label") or ("" if row.get("repo") is None else scope.name(row["repo"]))
    repo = f'<span class="wf-rp">{ui.esc(name)}</span>' if names and name else ""
    return (f'<div class="wf-row" data-nav-item data-key="{ui.esc(row["key"])}" data-g="me" data-noiid>'
            f'<a class="wf-gl" href="{ui.esc(ui.addr(href))}" data-nav-main{ui.tip(tip)}>'
            + _body(issuegroup.when(row, "me", now), ui.esc(row["title"]), _fact(row, "me", issuegroup.fact(row, "me")), repo) + "</a></div>")


# ── 묶음 ─────────────────────────────────────────────────────────────────────

def _head(group, *, n=None, by="", end="", icon="", warn=False, counted=False):
    """묶음의 머리. 내 차례와 끝남의 `by`, 처리 중의 PC 별 수(`counted`)는 센 수라 `data-gby` 를 달아 치는 동안 화면이 숨긴다(web/issuefind.js)."""
    num = f'<span class="wf-gn" data-gn>{n}</span>' if n else ""
    say = f'<span class="wf-by"{" data-gby" if counted or group in ("me", "done") else ""}>{by}</span>' if by else ""
    return f'<div class="wf-gh{" warn" if warn else ""}">{icon}<h2>{issuegroup.NAMES[group]}</h2>{num}{say}{end}</div>'


def _section(group, inner):
    return (f'<section class="wf-gp{" low" if group in FOLDED else ""}" id="wf-g-{group}" data-g="{group}" aria-label="{issuegroup.NAMES[group]}"'
            f'{" data-mirror" if group in MIRROR else ""}>{inner}</section>')


def _split_folds(rows, show):
    """행 → `[(자리, [행…])]` 이어진 것끼리. 자리는 「on」(늘 보임) · 「po」(폰에서만 접힘) · 「box」(접힘). 고정한 행은 접히지 않고, 앞 이슈에 막힌 행은
    몇째든 접힌다."""
    desk, phone = show
    out = []
    for i, r in enumerate(rows):
        at = "on" if r.get("pin") else "box" if _after(r) or i >= desk else "po" if i >= phone else "on"
        if not out or out[-1][0] != at:
            out.append((at, []))
        out[-1][1].append(r)
    return out


def _after(row):
    return issuegroup.group_of(row) == "fresh" and bool((row.get("grp") or {}).get("deps"))


def _more(group, desk, phone, ids):
    """「n건 더」 — 폰이 더 많이 접으면 두 글을 싣고 폭이 고른다. 펴면 「접기」인데 그것도 `aria-expanded` 를 보고 CSS 가 고른다."""
    if not phone:
        return ""
    say = (f"<span>{MORE.format(n=desk)}</span>" if desk == phone
           else (f'<span class="wf-gm-d">{MORE.format(n=desk)}</span>' if desk else "") + f'<span class="wf-gm-p">{MORE.format(n=phone)}</span>')
    ctl = f' aria-controls="{" ".join(ids)}"' if ids else ""
    return (f'<button type="button" class="wf-gm{"" if desk else " po"}" data-sf="{group}" aria-expanded="false"{ctl}>'
            f'<span class="wf-gm-n">{say}</span><span class="wf-gm-x">{SHUT}</span>{ui.icon("expand_more")}</button>')


def _folding(group, rows, show, draw, last=""):
    """먼저 보일 줄만 펴고 나머지를 접은 묶음(예약, 시작 전). last: 접힌 것의 맨 끝에 설 html."""
    parts = _split_folds(rows, show)
    ids, body = [], ""
    desk = sum(len(p) for at, p in parts if at == "box")
    phone = desk + sum(len(p) for at, p in parts if at == "po")
    waits = sum(_after(r) for at, p in parts if at == "box" for r in p)
    end = max((i for i, (at, _p) in enumerate(parts) if at == "box"), default=-1)
    for i, (at, part) in enumerate(parts):
        free = [r for r in part if not _after(r)] if at == "box" else part
        html = "".join(map(draw, free))                    # 행마다 한 번만 그린다 — 두 번 그리면 둘째가 겹친 자리의 열쇠를 받는다
        if len(free) < len(part):                          # 막힌 행은 차례의 끝이라 마지막 상자에만 든다
            html += f'<div class="wf-gsub" data-gsub>{AFTER.format(n=waits)}</div>' + "".join(map(draw, part[len(free):]))
        if at == "po":
            html = f'<div class="wf-po">{html}</div>'
        elif at == "box":
            ids.append(f"wf-sf-{group}" + (f"-{len(ids) + 1}" if ids else ""))
            html = f'<div id="{ids[-1]}" data-sfbox hidden>{html}{last if i == end else ""}</div>'
        body += html
    return _section(group, _head(group, n=len(rows), by=BY[group], end=_more(group, desk, phone, ids)) + body)


def _folded(group, rows, draw, *, filtering, token=""):
    """머리 한 줄로 접힌 묶음 — 이름과 수가 곧 단추다. 고정한 행은 「미뤄 둔 것」에서도 접이 밖에 선다. 「고정한 끝난 이슈」만 끌어서 차례를 바꾼다."""
    out = [r for r in rows if group == "later" and r.get("pin")]
    rest = [r for r in rows if not any(r is x for x in out)]
    top, body = "".join(map(draw, out)), "".join(map(draw, rest))
    if not rest:
        return _section(group, _head(group, n=len(rows)) + top)
    if group == "pins":
        body = f'<div class="wf-pins" data-pinsort data-token="{ui.esc(token)}">{body}</div>'
    box, on = f"wf-sf-{group}", filtering
    return _section(group, (f'<h2 class="wf-gh"><button type="button" data-sf="{group}" data-sfhead{" data-sfq disabled" if on else ""}'
                            f' aria-expanded="{"true" if on else "false"}" aria-controls="{box}"><span class="wf-gt">{issuegroup.NAMES[group]}</span>'
                            f'<span class="wf-gn" data-gn>{len(rows)}</span>{ui.icon("expand_more")}</button></h2>{top}'
                            f'<div id="{box}" data-sfbox{"" if on else " hidden"}>{body}</div>'))


def _seats_by(rows, where):
    """처리 중의 세션이 어느 PC 에서 도나 한 줄(이슈 #20908) — 「모두 tower」, 「tower 3 · w1 1 · 모름 2」. 관제소 PC 가 앞이고 나머지는 많은 차례다. 산 세션이 없거나
    설정이 머리를 안 고르면 빈 글이다."""
    if where is None or where.list != "head" or not where.hub:
        return ""
    n = collections.Counter(pcmark.UNKNOWN if r.get("lost") else _seat(r, where) for r in rows if (r.get("session") or {}).get("live"))
    if len(n) == 1 and pcmark.UNKNOWN not in n:
        return f"모두 {ui.esc(next(iter(n)))}"
    order = sorted(n, key=lambda pc: (pc == pcmark.UNKNOWN, pc != where.hub, -n[pc], pc))
    return " · ".join(f"{ui.esc(pc)} {n[pc]}" for pc in order)


def _run_head(n, sess, seats=""):
    """처리 중의 머리 — 세션 상태를 모르면 까닭을 한마디로 말하고, 못 읽었으면 다시 읽는 길을 둔다(스크립트가 없어도 가는 링크다). `seats` 는 `_seats_by` 의 글이다."""
    if sess.state == "failed":
        tip = f' title="{ui.esc(sess.why)}"' if sess.why else ""
        return _head("run", n=n, by=f'<span class="wf-fact bad"{tip}>{ui.icon("warning")}{UNREAD}</span>',
                     end=f'<a class="wf-gm" data-reread href="{ui.esc(ui.addr("/issues"))}">{REREAD}</a>')
    if sess.state:
        return _head("run", n=n, by=PENDING)
    old = f'<span title="{ui.esc(sess.why)}">{ui.esc(sess.old)}</span>' if sess.old else ""
    return _head("run", n=n, by=" · ".join(x for x in (old, seats) if x) or ("" if n else NONE), icon=ui.icon("progress_activity") if n else "", counted=bool(seats))


def _me_by(rows):
    n = {k: sum(issuegroup.kind_of(r) == k for r in rows) for k, _name in KINDS}
    return " · ".join(f"{name} {n[k]}" for k, name in KINDS if n[k]) or NONE


def sections(parts, *, now=None, token="", names=False, by_iid=None, mirror=None, sess=Sess(), filtering=False, empties=True, layout="list", where=None):
    """묶음마다의 html `{묶음: section}` — 화면에 설 것만, `issuegroup.GROUPS` 차례다. 짜임은 이것을 늘어놓기만 한다.

    parts: `issuegroup.split` 의 답. mirror: 끝남 줄의 재료(`flow_view.DoneMirror`) — None 이면 끝남 묶음이 안 선다. filtering: 거르는 중이면 접지 않고
    빈 묶음도 안 세운다. empties: 내 차례와 처리 중이 비었을 때 「없음」으로 세우나. layout: 먼저 보일 줄 수(`SHOWS`)가 짜임마다 다르고, 시간 순은
    내 차례와 처리 중의 머리를 「지금」 띠(`_now_band`)가 대신하며 끝남의 줄이 오래된 것부터다.

    닫힌 이슈는 끝남 줄과 접이 둘에 겹쳐 설 수 있다. 먼저 서는 자리가 제 열쇠(`issue-<번호>`)를 갖고 뒤의 자리는 `pins-<번호>`·`tail-<번호>` 다 —
    같은 열쇠가 둘이면 고른 행과 `#sel=` 이 엉뚱한 자리로 간다."""
    now, show, timed = now or dt.datetime.now(), SHOWS[layout], layout == "time"
    parts = dict(parts, done=list(mirror.rows)[:show["done"][0]] if mirror is not None else [])
    seen, out = set(), {}

    def drawer(group):
        def draw(row):
            if row.get("made"):
                return made_row(row, now=now, names=names)
            again, key = row["key"] in seen, row["key"]
            seen.add(key)
            return flow_view.row_html(row, token=token, now=now, names=names, by_iid=by_iid, group=group, pin=group == "pins",
                                      again=again, where=where)
        return draw
    for group in issuegroup.GROUPS:
        rows, draw = parts[group], drawer(group)
        if group in ("me", "run") and timed:
            if rows:
                out[group] = _section(group, "".join(map(draw, rows)))
        elif group in ("me", "run"):
            if rows or (empties and not filtering) or (group == "run" and sess.state and not filtering):
                head = (_head("me", n=len(rows), by=_me_by(rows), warn=bool(rows)) if group == "me" else _run_head(len(rows), sess, _seats_by(rows, where)))
                out[group] = _section(group, head + "".join(map(draw, rows)))
        elif not rows:
            continue
        elif group in FOLDED:
            out[group] = _folded(group, rows, draw, filtering=filtering, token=token)
        elif group == "done":
            by = f"오늘 {mirror.today}건" + (f" · 안 본 리포트 {mirror.unseen}" if mirror.unseen else "")
            end = f'<a class="wf-gm" href="{ui.esc(ui.addr(flow_view.TAB_HREF["done"]))}">{ALL}</a>'
            body = [draw(r) for r in rows]
            if timed:                                      # 폰은 늦게 끝난 것만 — 그 위의 줄은 폰에서만 감춘다
                late, early = body[:show["done"][1]][::-1], body[show["done"][1]:][::-1]
                body = [f'<div class="wf-po">{"".join(early)}</div>' if early else "", *late]
            out[group] = _section(group, _head(group, by=by, end=end) + "".join(body))
        elif filtering:
            out[group] = _section(group, _head(group, n=len(rows), by=BY[group]) + "".join(map(draw, rows)))
        else:
            last = (f'<a class="wf-gall" href="{ui.esc(ui.addr(flow_view.MADE_HREF + "&state=open"))}" data-keepq data-wmore>{OPEN_ALL}</a>'
                    if group == "fresh" else "")
            out[group] = _folding(group, rows, show[group], draw, last)
    return out


# ── 짜임 ─────────────────────────────────────────────────────────────────────

def draw(parts, *, layout="list", now=None, mirror=None, sess=Sess(), filtering=False, where=None, **kw):
    """작업 탭의 묶음들 — `parts` 와 나머지 인자는 `sections` 의 것이다. 세울 것이 없으면 빈 글. 거르는 중에는 어느 짜임이든 위에서 아래로다: 맞는
    이슈가 안 고른 탭에 숨으면 안 되고, 비춘 끝남 줄도 없다."""
    layout, now = "list" if filtering else layout, now or dt.datetime.now()
    secs = sections(parts, layout=layout, now=now, mirror=mirror, sess=sess, filtering=filtering, where=where, **kw)
    if layout == "cols":
        return _cols(secs, parts, unread=mirror is None)
    if layout == "time":
        return _timeline(secs, _now_band(now, len(parts["me"]), len(parts["run"]), sess, _seats_by(parts["run"], where)))
    return _board(secs)


def _named(html):
    """첫 줄에 `data-app-name-room` 을 단다 — 관제소가 여럿인 폰 앱은 그 줄의 남는 자리에 관제소 이름을 놓는다(web/appbridge.js). 탭 줄은 폭을 다 쓰고
    부제는 없다."""
    return re.sub(r'<(div|p) class="wf-(gh|now|nil)', r'<\1 data-app-name-room class="wf-\2', html, count=1)


def _board(secs):
    """「위에서 아래로」 — 묶음을 한 면에 차례로."""
    return f'<div class="wf-gs" data-groups>{_named("".join(secs[k] for k in issuegroup.GROUPS if k in secs))}</div>' if secs else ""


def _cols(secs, parts, *, unread):
    """「세 열」 — 지금, 다음, 끝남이 나란히 선다. 목록이 좁으면 CSS 가 열 하나만 세우고 그 위에 탭 셋을 보인다(고른 탭은 `flow_view.COL_KEY`). 탭의 수는
    접힌 「미뤄 둔 것」을 안 센다. 이름표 자리는 열마다 있다 — 보이는 열의 것을 쓴다."""
    n = {"now": len(parts["me"]) + len(parts["run"]), "next": len(parts["resv"]) + len(parts["fresh"])}
    tabs = panels = ""
    for i, (key, name, groups) in enumerate(COLS):
        num = f' <span class="wf-gn">{n[key]}</span>' if key in n else ""
        off = ' tabindex="-1"' if i else ""
        tabs += (f'<button type="button" role="tab" id="wf-ct-{key}" aria-controls="wf-c-{key}" aria-selected="{"false" if i else "true"}"'
                 f'{off} data-ct="{key}">{name}{num}</button>')
        body = "".join(secs[g] for g in groups if g in secs)
        body = body or f'<p class="wf-nil">{UNREAD if key == "end" and unread else NONE}</p>'
        panels += f'<div class="wf-gs" id="wf-c-{key}" role="tabpanel" aria-labelledby="wf-ct-{key}" data-groups data-c="{key}">{_named(body)}</div>'
    return f'<div class="wf-tri"><div class="wf-ct" role="tablist" aria-label="지금 · 다음 · 끝남">{tabs}</div>{panels}</div>'


def _timeline(secs, band):
    """「시간 순 한 줄」 — 위가 끝난 것(오래된 것부터), 「지금」 띠, 아래가 할 것이다."""
    rest = "".join(secs[k] for k in issuegroup.GROUPS if k in secs and k != "done")
    return f'<div class="wf-gs" data-groups>{_named(secs.get("done", "") + band + rest)}</div>'


def _now_band(now, me, run, sess, seats=""):
    """「지금 16:36」 띠 — 내 차례와 처리 중의 머리를 대신하므로 두 수와, 세션 목록을 모르거나 낡았다는 말도 여기 선다. 둘 다 비어도 선다."""
    count = lambda name, n, unknown=False: f"{name} {n}" if n else name if unknown else f"{name} {NONE}"      # noqa: E731
    say = f'<span class="wf-by" data-gby>{count("내 차례", me)} · {count("처리 중", run, bool(sess.state))}{f" ({seats})" if seats and not sess.state else ""}</span>'
    tip = f' title="{ui.esc(sess.why)}"' if sess.why else ""
    if sess.state == "failed":
        say += (f'<span class="wf-fact bad"{tip}>{ui.icon("warning")}{UNREAD}</span>'
                f'<a class="wf-gm" data-reread href="{ui.esc(ui.addr("/issues"))}">{REREAD}</a>')
    elif sess.state or sess.old:
        say += f'<span class="wf-by"{tip}>{PENDING if sess.state else ui.esc(sess.old)}</span>'
    return f'<div class="wf-now"><h2>지금 {now:%H:%M}</h2>{say}</div>'
