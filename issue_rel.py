"""이슈 상세 옆 칸의 「관계」(이슈 #20621 판 3 작업 7, 결정 12·답 15·17·18·19) — 다른 이슈와의 사이를 한 칸에서 읽고 고친다.

옛 네 카드(요건·계보·선행·병합)를 모았다. 위는 갈래마다 한 줄(`rows`), 아래는 접이 셋이다: 「이 일 전체」(`whole`), 「병합 원본」(`merged`),
「관계 고치기」(`edit`). 재료는 모두 부르는 쪽(`issues.render_issue_detail`)이 읽어 넘기고 여기서는 그리기만 한다. 폼의 주소와 칸은 옛 카드의
것 그대로다(그물 `tests/test_issue_rel.py`).

주소 조각 — 섹션이 `#lineage`, 요건 줄이 `#req`(요건이 없으면 「관계 고치기」)다. 착지는 `web/lineage.js` 가 접이를 펴며 받는다."""
import coord
import req_card
import reserve
import tracker
import ui
import workspan

SHOWN = 3                                   # 갈래마다 접이 밖에 서는 줄 수(답 17)
CHEV = ui.icon("expand_more").replace('class="msr"', 'class="msr x"', 1)      # 펴면 뒤집히는 꺾쇠(`web/idinfo.css` `.ifo`)
OPEN_SRC = "모두 열려 있던 이슈"


def _fold(title, body, *, cls="", attrs="", opened=False):
    return (f'<details class="ifo{" " + cls if cls else ""}"{attrs}{" open" if opened else ""}><summary>{CHEV}{ui.esc(title)}</summary>'
            f'{body}</details>')


# ── 갈래 줄 ─────────────────────────────────────────────────────────────────────────────

def line(kind, iid, title, word, *, tip="", frag="", bad=False, attrs=""):
    """줄 하나 — 갈래, 번호와 제목(한 줄 말줄임), 오른쪽 상태. 줄 전체가 링크 하나이고 제목 전체는 툴팁이다."""
    n = int(iid)
    return (f'<a class="rl"{attrs} data-rel="{ui.esc(kind)}" href="{ui.base()}/issues/{n}{frag}"'
            + ui.tip(f"#{n} {title}" + (f" — {tip}" if tip else ""))
            + f'><span class="k">{ui.esc(kind)}</span><span class="t"><span class="no">#{n}</span> {ui.esc(title)}</span>'
              f'<span class="w{" bad" if bad else ""}">{ui.esc(word)}</span></a>')


def _group(kind, items):
    """한 갈래의 줄들 — 셋까지 펴고 나머지는 「선행 2건 더」 접이."""
    rest = items[SHOWN:]
    return "".join(items[:SHOWN]) + (_fold(f"{kind} {len(rest)}건 더", "".join(rest), attrs=" data-fresh-ok") if rest else "")


def _word(state, work, m):
    """구성원의 오른쪽 글 — 「이 일 전체」 나무의 알약과 같은 낱말이다."""
    import issues
    if m["state"] != "done":
        if work and m["id"] in work["left"]:
            return issues.WORK_LEFT_WORD
        o = next((x for x in issues._open_all(state) if x["id"] == m["id"]), None)
        if o:
            return o["word"]
    return (workspan.pill_word(work, m["id"]) if work else "") or tracker.STATE_LABEL.get(m["state"], m["state"])


def _proposed(d):
    """자동 분류가 제안만 한 선행인가 — 확정해야 미완 선행으로 센다(`tracker.confirm_dep`, 이슈 #20619)."""
    return "proposed" in d.keys() and bool(d["proposed"])


def _req_line(iid, d):
    """달린 이슈의 요건 줄 — 요건 이슈의 상세 `#req` 로 간다. 사람과 점검은 툴팁이 적고 자세한 글은 그 화면이 든다."""
    word, warn = req_card.word(d)
    return line("요건", d["req_id"], d["req_title"], word, tip=req_card.about(d), frag="#req", bad=warn, attrs=' id="req"')


def _req_self(token, d, back):
    """요건 이슈 자신의 요건 줄 — 갈 화면이 여기라 링크가 아니라 접이다. 옛 요건 카드의 속이 그대로 든다."""
    word, warn = req_card.word(d)
    return ('<details class="ifo rl-req" id="req" data-keep-tab="rel-req" data-fresh-ok><summary class="rl" data-rel="요건">'
            f'<span class="k">요건</span><span class="t">이 이슈가 요건이다 · 단 이슈 {len(d["issues"])}건</span>'
            f'<span class="w{" bad" if warn else ""}">{ui.esc(word)}</span>{CHEV}</summary>{req_card.requirement_body(token, d, back)}</details>')


def rows(token, row, back, *, state, work, chain, deps, pcands, req, said):
    """갈래 줄 전부. 차례는 막는 것 → 요건 → 선행 → 부모 → 하위 → 처음 이슈(답 17).

    said: 「지금 할 일」 줄이 이름을 댄 이슈 번호 — 막는 것과 하위에서 뺀다(답 15, 결정 4). 같은 이슈를 여러 갈래로 되풀이하지 않게 하위와
    처음 이슈는 위에 이미 선 이슈를 건너뛴다. 하위는 열린 것과 부모 칸으로 이은 후속이다 — 이 일에서 생겨 끝난 이슈는 「이 일 전체」에만 있다."""
    import issues
    iid, out, shown = row["id"], "", set(said)
    members = work["members"] if work else chain
    by = {m["id"]: m for m in members}
    if work:
        block = [o for o in issues._work_blockers(state, work) if o["id"] != iid and o["id"] not in said]
        out += _group("막는 것", [line("막는 것", o["id"], by[o["id"]]["title"], o["word"], tip=o.get("why") or "",
                                    bad=issues.chain_pill(o)[0] == "bad") for o in block])
        shown |= {o["id"] for o in block}
    if req and req["kind"] == "requirement":
        out += _req_self(token, req, back)
    elif req and req["kind"] == "attached":
        out += _req_line(iid, req)
        shown.add(req["req_id"])
    out += _group("선행", [line("선행", d["id"], d["title"], ("제안 · " if _proposed(d) else "") + reserve.state_word(d),
                                tip="자동 분류의 제안이라 아직 막지 않는다. 「관계 고치기」에서 확정하거나 해제한다" if _proposed(d) else "")
                           for d in deps])
    shown |= {d["id"] for d in deps}
    up = row["parent_id"]
    if up:
        m = by.get(up) or next((r for r in pcands or () if r["id"] == up), None)
        if m:
            out += line("부모", up, m["title"], _word(state, work, m))
            shown.add(up)
    kids = [m for m in members if m["id"] not in shown and m["id"] != iid
            and (m["up"] == iid and (m["link"] == "parent" or m["state"] != "done") if work else m["parent_id"] == iid)]
    kids.sort(key=lambda m: m["state"] == "done")
    out += _group("하위", [line("하위", m["id"], m["title"], _word(state, work, m)) for m in kids])
    first = work["first"]["id"] if work else next((m["id"] for m in chain), iid)
    if first != iid and first not in shown:
        out += line("처음 이슈", first, by[first]["title"], _word(state, work, by[first]))
    return out


# ── 접이 셋 ─────────────────────────────────────────────────────────────────────────────

def whole(row, chain, *, state, work, raw=None, state_err="", known=None, left_at=None):
    """접이 「이 일 전체 N건」 — 사슬 상태 줄, 남겨 둔 것, 전체 나무. 이슈 하나뿐이고 못 읽은 것도 없으면 빈 글이다. 못 읽었으면 펴진 채로 선다."""
    import issues
    iid = row["id"]
    act = not coord.is_coord(row)
    w = (state or {}).get("work")
    err = w["error"] if w and "error" in w else ""
    if work:
        n = work["size"]
        body = issues._work_layer(state, work, row, raw=raw, known=known, act=act, left_at=left_at)
    elif len(chain) > 1 or state_err or err:
        n = len(chain)
        body = ((issues._work_fail_box(err, iid) if err else "")
                + issues._chain_state_lines(state, iid=iid, raw=raw, err=state_err, act=act, known=known)
                + issues._chain_rows(state, chain, iid))
    else:
        return ""
    return _fold(f"이 일 전체 {n}건", f'<div class="rl-all">{body}</div>', attrs=' data-keep-tab="rel-all" data-fresh-ok',
                 opened=bool(state_err or err))


def merged(token, iid, info, locked):
    """접이 「병합 원본 N건」(이슈 #70 3항) — 원본 줄과 롤백. 병합 전 상태가 모두 「열림」이면 제목이 한 번 말하고, 섞였으면 줄마다 적는다(답 19).
    롤백은 원본을 병합 전 상태로 되돌리고 **이 이슈를 지운다** — 그래서 확인 창을 거친다. `locked`(팀 이슈)면 거절되므로 그리지 않는다."""
    if not info:
        return ""
    plain = all(s["prev_state"] == "open" for s in info["srcs"])
    body = ""
    for s in info["srcs"]:
        n = int(s["issue_id"])
        word = "" if plain else f'<span class="w">{ui.esc(tracker.STATE_LABEL.get(s["prev_state"], s["prev_state"]))}</span>'
        if s["title"] is None:
            body += f'<p class="rl rl-m"><span class="t"><span class="no">#{n}</span> (지워진 이슈)</span>{word}</p>'
        else:
            body += (f'<a class="rl rl-m" href="{ui.base()}/issues/{n}"{ui.tip(s["title"])}><span class="t"><span class="no">#{n}</span> '
                     f'{ui.esc(s["title"])}</span>{word}</a>')
    if not locked:
        body += (f'<form action="{ui.base()}/issues/{iid}/merge-rollback" method="post" '
                 'onsubmit="return confirm(\'병합을 롤백할까요? 원본 이슈들이 이전 상태로 되돌아가고, 이 병합 이슈는 지워집니다\')">'
                 + ui.hidden("token", token)
                 + '<div class="btns end"><button type="submit" class="btn sm danger"'
                 + ui.tip("원본 이슈들을 병합 전 상태로 되돌리고 이 병합 이슈를 지운다")
                 + f'>{ui.icon("undo")} 병합 롤백 — 이 이슈는 지워진다</button></div></form>')
    title = " · ".join(x for x in (f'병합 원본 {len(info["srcs"])}건', ui.ago(info["at"]), OPEN_SRC if plain else "") if x)
    return _fold(title, body, attrs=' data-keep-tab="rel-merge" data-fresh-ok')


def _tool(icon, title, body, cls=""):
    """「관계 고치기」 안의 한 가지 — 이름을 누르면 폼이 그 자리에 펴진다."""
    return (f'<details class="rle{" " + cls if cls else ""}"><summary>{ui.icon(icon)}<span class="t">{ui.esc(title)}</span>{CHEV}</summary>'
            f'<div class="rle-b">{body}</div></details>')


def _parent_form(token, row, pcands):
    import issues
    opts = [("", "(부모 없음)")] + [(str(r["id"]), f'#{r["id"]} {r["title"]}'[:60]) for r in pcands or ()]
    return (f'<form action="{ui.base()}/issues/{row["id"]}/parent" method="post">' + ui.hidden("token", token)
            + issues._select("parent_id", opts, str(row["parent_id"]) if row["parent_id"] else "")
            + '<p class="meta">이 이슈를 선택한 이슈의 후속으로 잇는다 — 자손을 고르면 순환이라 거절된다</p>'
            + '<div class="btns end"><button type="submit" class="btn sm"' + ui.tip("이 이슈를 고른 이슈의 후속으로 잇는다")
            + '>저장</button></div></form>')


def _dep_forms(token, iid, deps, cands):
    """선행(이슈 #192) — 줄마다의 해제와 추가, 제안된 선행의 확정(이슈 #20619). 폼 칸(op·dep_id·back·token)의 정본은 `issues.handle_dep` 이다."""
    import issues
    dest = ui.hidden("back", f"/issues/{iid}")
    form = f'<form action="{ui.base()}/issues/{iid}/dep" method="post">' + ui.hidden("token", token)

    def confirm(d):
        if not _proposed(d):
            return ""
        return (form + ui.hidden("op", "confirm") + ui.hidden("dep_id", str(d["id"])) + dest
                + f'<button type="submit" class="btn sm" aria-label="선행 #{int(d["id"])} 확정"'
                + ui.tip("자동 분류가 제안한 선행을 확정한다 — 그 이슈가 끝날 때까지 이 이슈는 기다린다") + '>확정</button></form>')

    have = "".join(
        f'<div class="rle-d"><a href="{ui.base()}/issues/{int(d["id"])}">#{int(d["id"])} {ui.esc(d["title"])}</a>' + confirm(d)
        + form + ui.hidden("op", "del") + ui.hidden("dep_id", str(d["id"])) + dest
        + f'<button type="submit" class="btn sm ghost" aria-label="선행 #{int(d["id"])} 해제">해제</button></form></div>' for d in deps)
    opts = [("", "(선택)")] + [(str(c["id"]), f'#{c["id"]} {c["title"]}'[:60]) for c in cands]
    return (have + form + ui.hidden("op", "add") + dest + issues._select("dep_id", opts, "")
            + '<div class="btns end"><button type="submit" class="btn sm"'
            + ui.tip("이 이슈가 끝나기 전에 먼저 끝나야 하는 이슈를 고른다 — 순환·완료 이슈는 목록에서 이미 빠져 있다")
            + f'>{ui.icon("link")} 선행 추가</button></div></form>')


def _reinterpret_form(token, iid):
    return ('<p class="meta">AI 세션이 이 이슈를 재해석해 명확한 새 이슈로 계보에 등록하고, 이 이슈를 닫는다(원문은 이 이슈에 남는다). '
            '불명확하거나, 맥락 파악 비용이 크거나, 액션 아이템이 여럿 섞인 이슈에 쓴다.</p>'
            f'<form action="{ui.base()}/issues/{iid}/reinterpret" method="post">' + ui.hidden("token", token)
            + '<div class="btns end"><button type="submit" class="btn sm ghost"'
            + ui.tip("AI 세션이 이 이슈를 다시 써 새 이슈로 등록하고 이 이슈를 닫는다 — 원문은 여기 남는다")
            + f'>{ui.icon("edit_note")} 재해석 등록 — 이 이슈는 닫힌다</button></div></form>')


def edit(token, row, back, title, *, deps, dep_cands, pcands, req, open_reqs, tail=""):
    """접이 「관계 고치기」 — 부모, 선행, 요건, 재해석. 요건 줄이 없는 이슈는 `#req` 가 여기다(답 18). 요건 이슈 자신의 고치기와 내리기는
    요건 줄의 접이 안이다. tail: 이슈 하나뿐인 일의 사슬 상태(「이 일 전체」가 없는 이슈)."""
    iid, kind = row["id"], (req or {}).get("kind", "")
    out = (_tool("subdirectory_arrow_right", "부모 이슈 지정", _parent_form(token, row, pcands))
           + _tool("link", "선행 추가 · 해제", _dep_forms(token, iid, deps, dep_cands)))
    if kind == "attached":
        out += _tool("assignment", "요건 변경 · 해제", req_card.move_forms(token, iid, req, back, open_reqs), cls="rq-entry")
    elif kind != "requirement":      # 제안 줄이 섰으면 지정 단추는 그 줄에 있다 — 여기는 달기만
        out += _tool("assignment", "요건에 달기" if kind == "suggest" else "요건으로 지정 · 요건에 달기",
                     req_card.entry_forms(token, iid, back, open_reqs, promote=kind != "suggest"), cls="rq-entry")
    if row["state"] != "done":
        out += _tool("edit_note", "재해석 등록 — 이 이슈는 닫힌다", _reinterpret_form(token, iid))
    return _fold(title, out + tail, cls="rl-ed", attrs="" if kind in ("requirement", "attached") else ' id="req"')


# ── 칸 ─────────────────────────────────────────────────────────────────────────────────

def _count(work, chain):
    """머리의 「이 일 11건 · 열린 4」 — 이슈 하나뿐이면 빈 글."""
    ms = work["members"] if work else chain
    if len(ms) < 2:
        return ""
    n = sum(1 for m in ms if m["state"] != "done")
    return f"이 일 {len(ms)}건" + (f" · 열린 {n}" if n else "")


def _around_link(iid):
    """머리 오른쪽 끝의 「그림으로 보기」(이슈 #20806) — 단추가 아니라 글 링크다."""
    return (f'<span class="r"><a class="ar-go" href="{ui.base()}/issues/{iid}/around"'
            f'{ui.tip("이 이슈가 어디서 나왔고 무엇이 남았는지 그림으로 본다")}>그림으로 보기</a></span>')


def render(token, row, back, *, state=None, raw=None, state_err="", known=None, left_at=None, chain=(), deps=(), dep_cands=(),
           pcands=(), req=None, open_reqs=(), minfo=None, locked=False, said=(), around=False):
    """관계 칸. 관계가 하나도 없으면 머리를 눈에서만 감추고 「관계 만들기」 한 줄이다.

    state·raw·state_err·known·left_at: 사슬 판정과 그 보조(`issues.render_issue_detail` 이 읽는다). req: `requirement.card_data`.
    said: 「지금 할 일」 줄이 이름을 댄 이슈 번호(`next_view.render_head_for`). around: 「그림으로 보기」를 세운다 — 관계가 하나도 없어도
    머리가 보인다."""
    import issues
    iid, work = row["id"], issues._work_of(state)
    lines = rows(token, row, back, state=state, work=work, chain=chain, deps=deps, pcands=pcands, req=req, said=said)
    every = whole(row, chain, state=state, work=work, raw=raw, state_err=state_err, known=known, left_at=left_at)
    folds = every + merged(token, iid, minfo, locked)
    hint = req_card.suggest_line(token, iid, req, back) if req and req["kind"] == "suggest" else ""
    bare = not (lines or folds or hint)
    tail = "" if every else issues._chain_state_lines(state, iid=iid, raw=raw, act=not coord.is_coord(row), known=known)
    count = _count(work, chain)
    hidden = " vh" if bare and not around else ""
    head = (f'<div class="ish{hidden}"><h2 class="card-title">관계</h2>' + (f'<span class="c">{count}</span>' if count else "")
            + (_around_link(iid) if around else "") + '</div>')
    return ('<section class="card isec rel" id="lineage" aria-label="관계">' + head + hint + lines + folds
            + edit(token, row, back, "관계 만들기" if bare else "관계 고치기", deps=deps, dep_cands=dep_cands, pcands=pcands, req=req,
                   open_reqs=open_reqs, tail=tail)
            + '</section><!--/rel-->')
