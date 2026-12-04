"""결정 판(이슈 #2349 Task 4, 설계 #2280 판단 37·38·39·52·53·57·58·65·76·80·81·82, 문항 28·29, 빈칸 10) — 손댈 것 결정 행의
판 HTML 을 짓는 서버 함수 하나(`render`)와 그 행의 꼬리(`tail`)·판 줄(`acts`)·앞 기록 두 줄(`prior_lines`)·첫 주소(`first_url`).

판은 복제본이다 — 원본은 행의 숨은 `.rp-info` 안에 있고 `web/rowpanel.js`·`web/swipe.js` 가 판·시트로 복제한다(복제 때 `id`
를 뗀다). 그래서 이 HTML 에는 `id`·`for` 를 쓰지 않고 라벨은 감싸는 `<label>` 로 단다. 서버는 제안을 미리 골라(`checked`) 두고
주 단추의 첫 글을 정한다 — 고른 값을 POST 로 바꾸고 글을 다시 정하는 것은 `web/decpanel.js` 다(Task 5).

이슈 화면(#2344)이 같은 함수를 부른다 — 이름·인자를 바꾸지 마라. HTML 은 이스케이프한 글만 낸다."""
import re
import urllib.parse

import decisions
import rowpanel
import tracker
import ui

# 결정 앞 기록에서 건너뛰는 기계 줄 머리(판단 52 「바로 앞 두 줄」은 사람이 읽을 요약이다)
MACHINE_HEADS = ("[인계 잠금]", "[결정 재개", "[머지 훅", "[잔여", "[위임 처분]")
PRE_LINES = 3            # 배경이 이 줄 수를 넘으면 앞 줄만 보이고 전문은 접는다(판단 52 ①)
_SCAN = 60               # 앞 기록을 거슬러 읽는 줄 수 상한 — 건너뛰는 기계 줄 몫까지
# 날 글 속 http(s) 주소 — `todos._URL_IN_ESC_RE` 와 같은 끊기(따옴표·꺾쇠·괄호·낫표·。·한글), 끝 `.,;:` 는 뗀다
_URL_RE = re.compile(r"https?://[^\s<>\"'()「」。가-힣ㄱ-ㆎ]+")
_NAME_STRIP = " \t:—·-,.()「」[]"
SQ_NOTE = "위에서 고른 것 대신 이것만 보낸다"


def _g(row, k, default=None):
    """dict·sqlite3.Row 둘 다에서 칸 하나 — 없거나 None 이면 default."""
    try:
        v = row[k]
    except (KeyError, IndexError):
        return default
    return default if v is None else v


# ── 재료 ───────────────────────────────────────────────────────────────────

def prior_lines(conn, row, n=2):
    """결정 바로 앞 로그 `n` 줄 [(HH:MM, 글)] — 오래된 것 먼저. 기계 줄(`MACHINE_HEADS`)과 다른 결정 줄
    (`tracker.DECISION_PREFIX`)은 건너뛴다. 결정에 `log_id` 가 없으면 []. (`decisions.context_lines` 는 같은 세션 줄
    12줄까지라 판단 52 의 「바로 앞 두 줄」과 다르다.)"""
    lid, iid = _g(row, "log_id"), _g(row, "issue_id")
    if not lid or iid is None:
        return []
    out = []
    for at, text in conn.execute("SELECT at, text FROM issue_log WHERE issue_id=? AND id<? ORDER BY id DESC LIMIT ?",
                                 (int(iid), int(lid), _SCAN)):
        t = (text or "").strip()
        if not t or t.startswith(MACHINE_HEADS) or t.startswith(tracker.DECISION_PREFIX):
            continue
        out.append(((at or "")[11:16], t))
        if len(out) >= n:
            break
    return out[::-1]


def first_url(texts):
    """글들에서 첫 http(s) 주소 → (이름, 주소) 또는 None. 이름은 주소 바로 앞 낱말, 없으면 호스트."""
    for t in texts or ():
        t = str(t or "")
        for m in _URL_RE.finditer(t):
            url = m.group(0).rstrip(".,;:")
            if len(url) <= url.index("//") + 2:      # 스킴만 남았다
                continue
            before = t[:m.start()].split()
            name = before[-1].strip(_NAME_STRIP) if before else ""
            return (name or urllib.parse.urlsplit(url).hostname or url), url
    return None


def session_word(live, wait_tag):
    """답한 뒤 세션이 어떻게 되나(판단 76). live: 흐름 행 세션이 산 갈래(`wait`·`work`·`unknown`), wait_tag: 이슈 꼬리표에
    `tracker.WAIT_DECISION_TAG` 가 있다 — 둘 다 부르는 쪽이 정한다."""
    if live:
        return "세션이 답을 기다린다"
    if wait_tag:
        return "답하면 세션이 이어 뜬다"
    return "답은 다음 회차가 읽는다"


def model(row):
    """`decisions.decision_model(row)` 위에 물음 목록을 더한 dict.

    더한 칸: `qs` — 물음마다 `{"name", "field", "opts": [{"value", "head", "detail", "rec", "rec_note", "prop"}]}`(묶음은 물음
    이름·`b{i}`·0부터 번호, 한 물음은 빈 이름·`opt`·1부터의 원래 번호이고 현 상태 유지 보기는 뺀다) · `free`(보기 없는 자유 글
    결정) · `has_prop`(제안이 있다) · `sq_prop`(제안이 현 상태 유지 보기다 — 그 상자를 미리 켠다, 리뷰 I1) · `sq_head`(현 상태
    유지 보기 머리, 없으면 "")."""
    m = decisions.decision_model(row)
    prop = m["proposal"] or {}
    qs = []
    sq_prop = False
    if m["bundle"]:
        picks = prop.get("picks") if prop.get("kind") == "bundle" else None
        for i, s in enumerate(m["bundle"]["subs"]):
            opts = []
            for oi, o in enumerate(s["opts"]):
                sp = decisions.split_label(o["text"])
                opts.append({"value": oi, "head": sp["head"], "detail": sp["detail"],
                             "rec": bool(o.get("rec") or sp["rec"]), "rec_note": sp["rec_note"] or o.get("note") or "",
                             "prop": picks is not None and picks[i] == oi})
            qs.append({"name": s["label"], "field": f"b{i}", "opts": opts})
        has_prop = picks is not None
    else:
        chosen = prop.get("opt") if prop.get("kind") == "opt" else None
        opts = []
        for v, o in enumerate(m["opts"], 1):
            if o.startswith(tracker.STATUS_QUO_PREFIX):
                continue
            sp = decisions.split_label(o)
            opts.append({"value": v, "head": sp["head"], "detail": sp["detail"], "rec": sp["rec"],
                         "rec_note": sp["rec_note"], "prop": chosen == v})
        if opts:
            qs.append({"name": "", "field": "opt", "opts": opts})
        sq_prop = chosen is not None and chosen == m["sq"]
        has_prop = sq_prop or (bool(opts) and chosen is not None)
    m["sq_prop"] = sq_prop
    m["qs"] = qs
    m["free"] = not qs
    m["has_prop"] = has_prop
    m["sq_head"] = decisions.split_label(m["opts"][m["sq"] - 1])["head"] if m["sq"] else ""
    return m


def _kind(m):
    return "bundle" if m["bundle"] else ("free" if m["free"] else "opt")


def _nq(m):
    """물음 수 — 자유 글 결정은 물음 하나다."""
    return len(m["qs"]) or 1


def go_label(models):
    """주 단추 첫 글과 잠김 — `web/decpanel.js` 의 `label` 과 같은 규칙으로 서버가 미리 고른 상태(제안 그대로)를 센다.
    결정 하나: 제안이 현 상태 유지면 「현 상태 유지로 답하기」, 자유 글이면 잠긴 「답 보내기」, 제안이 없으면 잠긴 「물음 n개 중 0개 골랐다」, 있으면 「제안대로 답하기」
    (물음이 둘 이상이면 「 (물음 n)」). 결정 여럿: 제안 있는 결정 수 m 이 0 이면 잠긴 「답하기 (결정 n 중 0)」, 일부면
    「답하기 (결정 n 중 m)」, 모두면 「제안대로 답하기 (결정 n)」(판단 81·82, 빈칸 10)."""
    if len(models) == 1:
        m = models[0]
        if m["sq_prop"]:
            return "현 상태 유지로 답하기", False
        if m["free"]:
            return "답 보내기", True
        if not m["has_prop"]:
            return f"물음 {_nq(m)}개 중 0개 골랐다", True
        return "제안대로 답하기" + (f" (물음 {_nq(m)})" if _nq(m) > 1 else ""), False
    n, done = len(models), sum(1 for m in models if m["has_prop"])
    if done == n:
        return f"제안대로 답하기 (결정 {n})", False
    return f"답하기 (결정 {n} 중 {done})", done == 0


# ── 그림 ───────────────────────────────────────────────────────────────────

def _lines_html(lines):
    return "<br>".join(ui.esc(x) for x in lines)


def _what(row, m, iid, prior):
    pre = (m["pre"] or "").strip()
    out = ""
    if m.get("metrics"):
        # 판 밖 등록 수치 칸 — `decision_model` 이 배경에서 떼어 냈으니 여기서 다시 그린다(#2373 리뷰)
        out += f'<p class="dp-pre">{ui.esc(decisions.metric_text(m["metrics"]))}</p>'
    if pre:
        lines = pre.splitlines()
        if len(lines) > PRE_LINES:
            out += (f'<p class="dp-pre">{_lines_html(lines[:PRE_LINES])}</p>'
                    f'<details class="dp-more"><summary>전문 펼치기</summary><p>{_lines_html(lines)}</p></details>')
        else:
            out += f'<p class="dp-pre">{_lines_html(lines)}</p>'
    for hm, t in prior:
        out += f'<p class="dp-l"><span class="num">{ui.esc(hm)}</span> {ui.esc(t)}</p>'
    got = first_url([pre] + [t for _hm, t in prior] + [_g(row, "body", "")])
    if got:
        name, url = got
        out += (f'<a class="dp-act" href="{ui.addr(ui.esc(url))}" target="_blank" rel="noopener">{ui.icon("open_in_new")} '
                f'{ui.esc(name)} 열기 — 새 탭</a>')
    lid = _g(row, "log_id")
    anchor = f"#log{int(lid)}" if lid else ""
    out += (f'<a class="dp-act" href="{ui.base()}/issues/{iid}{anchor}">{ui.icon("format_list_bulleted")} '
            f'결정 앞 기록 전부 보기 — 이슈 기록</a>')
    return f'<div class="dp-what">{out}</div>'


def _opt_html(name, o):
    sug = '<span class="dp-sug">제안</span>' if o["prop"] else ""
    tail = [o["detail"]] if o["detail"] else []
    if o["rec"]:
        tail.append(f'권하는 이유: {o["rec_note"]}' if o["rec_note"] else "세션 권장")
    ot = f'<span class="dp-ot">{ui.esc(" · ".join(tail))}</span>' if tail else ""
    return (f'<label class="dp-opt"><input type="radio" name="{name}" value="{o["value"]}" data-head="{ui.esc(o["head"])}"'
            f'{" checked" if o["prop"] else ""}><span><span class="dp-oh">{ui.esc(o["head"])}{sug}</span>{ot}</span></label>')


def _block(row, m, iid, prior, many):
    did = int(_g(row, "id"))
    prop = "b" if m["bundle"] and m["has_prop"] else (str(m["proposal"]["opt"]) if m["has_prop"] else "")
    head = f'<legend class="dp-dt">{ui.esc(_g(row, "title", ""))}</legend>' if many else ""
    qs = ""
    off = " off" if m["sq_prop"] else ""     # 현 상태 유지를 켠 결정의 다른 물음은 흐린다(decpanel.js `touched` 와 같은 꼴)
    for q in m["qs"]:
        qs += (f'<fieldset class="dp-q{off}"><legend>{ui.esc(q["name"] or "답")}</legend>'
               + "".join(_opt_html(f"d{did}_{q['field']}", o) for o in q["opts"]) + "</fieldset>")
    if m["free"]:
        qs += f'<fieldset class="dp-q{off}"><legend>답</legend><textarea name="d{did}_text" aria-label="답"></textarea></fieldset>'
    if m["sq"]:
        qs += (f'<fieldset class="dp-q dp-or"><legend>또는</legend><label class="dp-opt"><input type="checkbox" '
               f'name="d{did}_sq" value="{int(m["sq"])}" data-head="{ui.esc(m["sq_head"])}"{" checked" if m["sq_prop"] else ""}><span><span class="dp-oh">'
               f'{ui.esc(m["sq_head"])}</span><span class="dp-ot">{SQ_NOTE}</span></span></label></fieldset>')
    return (f'<fieldset class="dp-d" data-did="{did}" data-kind="{_kind(m)}" data-prop="{prop}" '
            f'data-sq="{int(m["sq"]) if m["sq"] else ""}" data-seq="{int(_g(row, "seq", 0))}" data-nq="{_nq(m)}">'
            f'{head}{_what(row, m, iid, prior)}{qs}</fieldset>')


def _send(rows, models):
    """「보낼 답」 줄 — 물음마다 고른 보기 머리를 굵게, 결정이 여럿이면 결정마다 한 줄(판단 53·82)."""
    many = len(rows) > 1
    parts = []
    for row, m in zip(rows, models):
        heads = ([f'<b>{ui.esc(m["sq_head"])}</b>'] if m["sq_prop"]
                 else [f'<b>{ui.esc(o["head"])}</b>' for q in m["qs"] for o in q["opts"] if o["prop"]])
        got = " · ".join(heads) or "고른 보기 없음"
        parts.append(f'{ui.esc(_g(row, "title", ""))}: {got}' if many else got)
    return f'<p class="dp-send" data-send>보낼 답 — {"<br>".join(parts)}</p>'


def render(token, issue, rows, *, prior, live=False, wait_tag=False, deferred=False, back="now"):
    """판 덧줄(`.rp-info` 안) — 한 이슈의 열린 결정들을 폼 하나로. issue: 이슈 행(`id`·`title`), rows: 그 이슈의 결정 행들
    (`seq` 순), prior: {결정 id: `prior_lines` 결과}. 폼은 `POST /decisions` 꼴이지만 실제 보내기는 `web/decpanel.js` 가
    값을 읽어 POST 목록으로 바꾼다(묶음은 `note`, 한 물음은 `text` 로 — 판단 80). `data-word` 는 토스트가 읽는 세션 낱말이다."""
    iid = int(_g(issue, "id"))
    rows = list(rows)
    models = [model(r) for r in rows]
    snz = ('<p class="dp-snz">밀어 둔 결정 — 답하지 않으면 결정 화면 맨 아래 접힌 구역에 남는다</p>' if deferred else "")
    blocks = "".join(_block(r, m, iid, (prior or {}).get(int(_g(r, "id")), ()), len(rows) > 1)
                     for r, m in zip(rows, models))
    note = ('<details class="dp-note"><summary>' + ui.icon("edit_note") + ' 글 덧붙이기</summary>'
            '<textarea name="note" aria-label="덧붙일 글"></textarea></details>')
    return (f'<form class="dp" data-dkey="dec-{iid}" data-iid="{iid}" data-word="{ui.esc(session_word(live, wait_tag))}" '
            f'action="{ui.base()}/decisions" method="post">' + ui.hidden("token", token) + ui.hidden("back", back)
            + snz + f'<p class="dp-it">#{iid} {ui.esc(_g(issue, "title", ""))}</p>' + blocks + note
            + _send(rows, models) + "</form>")


def tail(rows, *, live, wait_tag, age):
    """결정 행 꼬리 HTML — 「결정 · 물음 n · N분째 · 세션 낱말」(판단 34·76). 결정이 여럿이면 「결정 n건」, 모두 밀어 둔
    결정이면 머리 낱말이 「밀어 둔 결정」(흐린 색)."""
    rows = list(rows)
    deferred = bool(rows) and all(_g(r, "deferred_at") for r in rows)
    head = ('<span class="nw-k st-mute">밀어 둔 결정</span>' if deferred else '<span class="nw-k st-warn">결정</span>')
    cnt = f"결정 {len(rows)}건" if len(rows) > 1 else f"물음 {_nq(model(rows[0]))}" if rows else ""
    bits = [head] + [x for x in (cnt,) if x]
    if age:
        bits.append(f'<span class="num">{ui.esc(age)}</span>')
    bits.append(ui.esc(session_word(live, wait_tag)))
    return " · ".join(bits)


def lines(token, issue_id, rows, *, deferred=False, back="now", issue_link=True):
    """판 줄 HTML — 밀어 두기(밀어 둔 결정이면 되올리기 — 결정이 여럿이면 첫 결정 것, 그 밖은 결정 화면에서) · 결정 화면에서
    보기 · 이슈 열기(`issue_link`). 자식 하나가 줄 하나다. 이슈 화면 패널(#2344)은 「전체 화면」이 이미 있어 이슈 열기를 뺀다."""
    rows = list(rows)
    did = int(_g(rows[0], "id"))
    on, word = ("0", "되올리기") if deferred else ("1", "밀어 두기")
    ic = ui.icon("undo") if deferred else ui.icon("snooze")
    out = (f'<form method="post" action="{ui.base()}/decisions/{did}/defer">' + ui.hidden("token", token)
           + ui.hidden("back", back) + ui.hidden("on", on) + f'<button type="submit">{ic} {word}</button></form>'
           + f'<a href="{ui.base()}/decisions?d={did}">{ui.icon("call_split")} 결정 화면에서 보기</a>')
    if issue_link:
        out += f'<a href="{ui.base()}/issues/{int(issue_id)}">{ui.icon("article")} 이슈 열기</a>'
    return out


def go(issue_id, rows):
    """주 동작 단추 `[data-dp-go]`(글은 `go_label`) — 누르면 `web/decpanel.js` 가 판 폼의 값으로 보낸다."""
    label, locked = go_label([model(r) for r in rows])
    return (f'<button type="button" class="dp-go" data-dp-go data-dkey="dec-{int(issue_id)}"'
            f'{" disabled" if locked else ""}>{ui.esc(label)}</button>')


def acts(token, issue_id, rows, *, deferred=False, back="now"):
    """판 줄과 주 동작 — `rowpanel.acts(lines(...), go(...))`(숨은 묶음, 행 → 판 부품)."""
    rows = list(rows)
    return rowpanel.acts(lines(token, issue_id, rows, deferred=deferred, back=back), go(issue_id, rows))
