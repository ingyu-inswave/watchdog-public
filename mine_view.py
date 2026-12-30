"""「내가 할 일」 탭 그리기(이슈 #20152 판 1 작업 4).

차례별 목록(`flow_view.render_list`)이 탭 `mine` 이면 이 모듈의 `render_board` 를 부른다. 행마다 실린 item(`row["mb"]`, DB 는
`flow_view._attach_mine` 이 한 번씩 읽어 `item_of` 로 짓는다)을 구획(`mine.SECTIONS`)·차례(`mine.order`)로 세우고, 행은 때·프로젝트·
번호와 제목·제목 뒤의 말과 마지막 메모 한 줄, 그 아래 숨은 메모 덩이(펴는 일은 `web/minememo.js`)다.

뒤 작업(브라우저)이 기대는 표식 — 이름을 바꾸면 `web/minememo.js`·`web/minedrag.js` 가 함께 바뀐다:
- 판 뿌리 `div.mb[data-mine-board]` — `data-move`·`data-log`(번호 자리 `0` 을 JS 가 바꾼다), `data-token`.
- 구획 `section.mb-s[data-mb-sec=<열쇠>]`, 머리 `h2.wf-g` 의 `[data-mb-fold=<열쇠>]`(구획 메모 펴기). 갈래 칸이 되는 구획 넷
  (wait·soon·todo·decide)은 `div.mb-cols` 하나 안에 세로 차례로 선다 — 가로 꼴은 CSS grid 영역이 맡는다.
- 행 `.wf-row.mb-row[data-mine-iid]` — `data-was`(옮기기 지문), `data-gal`, `data-mv`(칸 넷의 꺼짐·여기·놓기 전 글, `mine.move_table`),
  `data-go-info`(폰 오른쪽 밀기의 정보 주소). 링크 밖 형제 `button.mb-last[data-mb-own][data-mb-toggle]`(행 메모 펴기)와
  `div.mb-memo[data-mb-own]`(펼친 메모 — 「앞 메모」 `[data-mb-prev]`, 「메모 쓰기」 `[data-mb-write]`, 「완료」 `form[data-pl=done]`).
- 매주 하는 일(판 3) — 행에 `data-mw-row`(폰 왼쪽 밀기가 읽는다), 꼬리 `.mb-tail` 안에 `span.mw-t[.warn|.bad|.work]` 조각, 초안이 안 온 행은 행 클래스 `bad`.
  펼친 메모 맨 위 `div.mw-dl`(초안 한 줄), 곁은 「메모 쓰기」와 `form[data-mw][data-pl=wend]`(「이번 차례 끝」) — `form[data-pl=done]` 은 없다 —
  그리고 초안이 왔으면 맨 앞에 링크 `a.mw-go`(「초안 열기」), 안 왔으면 「배치에서 보기」.

한 줄 담기(판 2, `oneline_form`) — 이름을 바꾸면 `web/mineline.js` 가 함께 바뀐다:
- 칸 `form.mol[data-mol]` — 목록 조각(`[data-pane=list]`) **밖**(목록·판 두 칸 틀 앞)에 서서 30초 갱신이 칸을 갈지 않는다. `action`(쓰기 주소),
  `data-token`, `data-mol-proj`(열린 프로젝트 이름 JSON, `mineadd.project_names` 차례). 안에 글 칸 `[data-mol-text]`, 갈래 `select[data-mol-gal]`,
  미리 보기 자리 `[data-mol-pv]`, 빨간 줄 `[data-mol-err]`.
- 폰 시트 틀 `template[data-mol-tpl]`(갈래 단추 `[data-mol-gal-b]`, 보내기 `[data-mol-send]`), 빠른 액션 「할 일 담기」가 누르는 숨은 단추와
  빈 탭 단추는 `[data-mol-open]`.
"""
import datetime as dt
import json

import flow_view
import mine
import mineweek
import ui

NOW_DESC = "고정과 7일 안 기한이 함께 선다"     # 「지금 할 것」 머리 설명
EMPTY = "내가 할 일이 없다"                     # 직접 이슈가 하나도 없을 때(계획이 정한 것 9)
EMPTY_ADD = "할 일 한 줄 담기"                 # 빈 탭의 단추 — 데스크톱은 칸에 포커스, 폰은 시트(판 2 계획이 정한 것 3)
OL_PLACE = "할 일 한 줄"                        # 한 줄 담기 칸 자리표시(판 2)
OL_SHEET = "할 일 담기"                         # 폰 칸·시트 제목(`ui.ACT_NAME_MAX` 8자, 판 2 계획이 정한 것 2)
DONE_MORE = "끝난 것 모두 — 만든 순 「처리된 순」"   # 최근 끝남 끝 줄(1회차 판단 51)
FOLD_OPEN, FOLD_CLOSE = "메모 펴기", "메모 접기"   # 구획 메모 펴기 단추 글(지금 할 일을 말한다)
SESSION_WROTE = "세션이 씀"                    # 세션이 쓴 토막 표시(1회차 판단 20)
WRITE, DONE = "메모 쓰기", "완료"               # 펼친 메모 곁 단추 둘(1회차 판단 46)
WEEK_BATCH = "배치에서 보기"                    # 초안이 안 온 매주 행의 곁 링크(판 3)
NO_MEMO = "메모 없음"
MORE_INFO = "{n}줄 더 — 정보에서"
BEFORE = "앞 메모 {n}줄"
COLS = ("wait", "soon", "todo", "decide")       # `div.mb-cols` 안 구획(세로 차례 그대로)
NO_WHEN = ("todo", "decide")                    # 「때」 열이 없는 구획(1회차 판단 14)
# 매주 하는 일의 초안 표지(판 3 계획이 정한 것 8) — 초안 상태 열쇠 → (아이콘, 읽는 이름, 색 클래스). 판 1 차례 표지보다 먼저 본다
MARK_DRAFT = {"ready": ("person", mineweek.WORD_READY, "m-me"), "fail": ("warning", mineweek.WORD_FAIL, "m-bad"),
              "make": ("progress_activity", mineweek.WORD_MAKE, "m-work")}
# 앞자리 표지(1회차 8절 표) — (아이콘, 읽는 이름, 색 클래스)
MARK = {"over": ("event_busy", "기한 지남", "m-me"), "today": ("today", "오늘까지", "m-me"),
        "rc": ("person", "챙길 날이 옴", "m-me"), "pin": ("push_pin", "고정", "mb-pin"), "wait": ("schedule", "기다림", "m-wait")}


def _due_n(it, today):
    """기한까지 남은 날 수(지났으면 음수), 기한이 없거나 꼴이 틀리면 None."""
    try:
        return (dt.date.fromisoformat(str(it.get("due") or "")[:10]) - today).days
    except ValueError:
        return None


def item_of(row, today, *, rec=None, project="", logs=(), team=False):
    """행 하나 → 판이 쓰는 item(순수) — `mine.item_of_row` 위에 DB 값을 덮는다.

    rec: `issue_task` 행(태그·본문·`updated`·고정 — 갈래와 지문 `was`, 메모의 본문). 없으면 행에 실린 값(`row["issue"]`)으로 지문을 짓고
    갈래는 할 일이다(`item_of_row` 의 꼴). project: 첫 프로젝트 이름. logs: 그 이슈의 기록 `{id, at, text, src_kind}` 오래된 차례. team: 팀
    번호대 이슈. 더하는 키: `title`·`project`·`updated`·`team`·`wait_from`·`was`·`memo`(`mine.memo_view` 결과 + `chunks`)·`mv`·`sec`."""
    it = mine.item_of_row(row)
    src = rec if rec is not None else (row.get("issue") or {})
    if rec is not None:
        it["gal"] = mine.gallery(rec.get("tags"))
    chunks = mine.memo(src.get("body") or "", list(logs))
    it.update(title=row.get("title") or "", project=project or "", updated=src.get("updated") or "", team=bool(team),
              wait_from=mine.wait_from(list(logs)), was=mine.was_of(src),
              memo={**mine.memo_view(chunks), "chunks": chunks})
    it["mv"] = mine.move_table(it, today)
    it["sec"] = mine.section_of(it, today)
    return it


def _item(row, today):
    """행의 item — 실린 것(`_attach_mine`)이 없으면(싣기가 터졌다) 행 값만으로 짓는다."""
    return row.get("mb") or item_of(row, today)


def _mark(it, today):
    """앞자리 표지 — 매주 하는 일의 초안 표지(와 있음·못 옴·만드는 중)가 먼저, 그 뒤 지난 기한, 오늘, 챙길 날 옴, 고정, 기다림 차례로 처음 맞는 것.
    닫힌 일과 그 밖은 빈 자리."""
    if it.get("closed"):
        return ""
    if it.get("draft") in MARK_DRAFT:
        ic, name, tone = MARK_DRAFT[it["draft"]]
        return (f'<span class="msr wf-mk {tone}{" msr--fill" if it["draft"] == "fail" else ""}" role="img" aria-label="{name}"'
                f' title="{name}">{ic}</span>')
    n = _due_n(it, today)
    k = ("over" if n is not None and n < 0 else "today" if n == 0 else "rc" if it.get("rc") else "pin" if it.get("pin")
         else "wait" if it.get("gal") == "wait" else "")
    if not k:
        return ""
    ic, name, tone = MARK[k]
    fill = " msr--fill" if k == "pin" else ""
    return f'<span class="msr wf-mk {tone}{fill}" role="img" aria-label="{name}" title="{name}">{ic}</span>'


def _tail_html(it, today):
    """제목 뒤 말 — 매주 하는 일은 조각마다 `span.mw-t`(색은 조각의 색: 호박 `warn`·빨강 `bad`·`work`), 그 밖은 글 하나."""
    parts = mine.tail_parts(it, today)
    if not it.get("rec"):
        return ui.esc(" · ".join(t for t, _tone in parts))
    return " · ".join(f'<span class="mw-t{" " + tone if tone else ""}">{ui.esc(t)}</span>' for t, tone in parts)


def _day_word(day):
    try:
        return mine.md(dt.date.fromisoformat(day[:10])) if day else ""
    except ValueError:
        return ""


def _last(it, open_):
    """행 오른쪽 메모 자리 — 마지막 메모 날짜와 한 줄, 「n줄」, 펴기 아이콘. 누르면 그 행 메모가 펴진다(작업 5)."""
    m, iid = it["memo"], int(it["iid"])
    day = _day_word((m["last"][-1] if m["last"] else {}).get("day") or "")
    body = (f'<span class="mb-ld">{ui.esc(day)}</span>' if day else "") + \
           (f'<span class="mb-lt">{ui.esc(m["tail"])}</span><span class="mb-ln">{int(m["n"])}줄</span>' if m["n"]
            else f'<span class="mb-lt mb-none">{NO_MEMO}</span>')
    return (f'<button type="button" class="mb-last" data-mb-own data-mb-toggle aria-expanded="{"true" if open_ else "false"}"'
            f' aria-controls="mb-m-{iid}">{body}{ui.icon("expand_more")}</button>')


def _chunk(c):
    """토막 하나 — 날짜(본문 토막은 없다)와 「세션이 씀」, 글줄(주소는 링크)."""
    head = " · ".join(x for x in (_day_word(c["day"]), SESSION_WROTE if c["by"] == "session" else "") if x)
    lines = "".join(f'<p class="mb-l">{ui.esc_links(ln)}</p>' for ln in c["lines"])
    return (f'<div class="mb-c{" s" if c["by"] == "session" else ""}">'
            + (f'<p class="mb-d">{ui.esc(head)}</p>' if head else "") + lines + "</div>")


def _memo(it, token, open_, st):
    """숨은 메모 덩이(1회차 판단 19·20·46·52) — 앞 토막은 「앞 메모 n줄」 뒤에 숨기고, 마지막 날 토막은 여덟 줄까지(넘으면 「n줄 더 — 정보에서」).
    닫히지 않은 행은 곁에 「메모 쓰기」와 「완료」 폼(`/issues/<id>/state` — #20145 의 완료 길, flow.js 가 JSON 으로 낸다)."""
    m, iid = it["memo"], int(it["iid"])
    chunks, last = m["chunks"], m["last"]
    early = chunks[:len(chunks) - len(last)]
    body = ""
    if early:
        body += (f'<button type="button" class="mb-prev" data-mb-prev aria-expanded="false">{ui.icon("expand_more")}'
                 f'{ui.esc(BEFORE.format(n=m["before_n"]))}</button>'
                 f'<div class="mb-old" hidden>{"".join(_chunk(c) for c in early)}</div>')
    left = mine.MEMO_LINES
    for c in last:
        if left <= 0:
            break
        body += _chunk({**c, "lines": c["lines"][:left]})
        left -= len(c["lines"])
    if m["more_n"]:
        body += (f'<a class="mb-more" href="{ui.esc(ui.addr(f"/issues/{iid}"))}">'
                 f'{ui.esc(MORE_INFO.format(n=m["more_n"]))}</a>')
    if not chunks:
        body += f'<p class="mb-l mb-none">{NO_MEMO}</p>'
    acts = ""
    if not it.get("closed"):
        wk = it.get("week") if it.get("rec") else None
        lead = ""
        if wk:                       # 매주 하는 일 — 「완료」 대신 「이번 차례 끝」(이슈는 안 닫는다), 링크(「초안 열기」·「배치에서 보기」)는 곁 맨 앞
            body = _draft_line(it) + body
            lead = _week_lead(iid, wk)
            done = flow_view._week_end(iid, token, wk, flow_view.WEEK_END)
        else:
            done = flow_view._lf("done", f"/issues/{iid}/state", token, ui.icon("check"), DONE, fields=(("state", "done"),),
                                 attrs=flow_view._was(st))
        acts = (f'<div class="mb-act">{lead}<button type="button" class="mb-w" data-mb-write>{ui.icon("edit_note")} {WRITE}</button>'
                f'{done}</div>')
    return (f'<div class="mb-memo" id="mb-m-{iid}" data-mb-own{"" if open_ else " hidden"}>'
            f'<div class="mb-mt">{body}</div>{acts}</div>')


def _draft_line(it):
    """펼친 메모 맨 위 초안 한 줄(`div.mw-dl`, 판 3 계획이 정한 것 8) — 와 있음·만드는 중·못 옴만, 그 밖은 빈 글."""
    ic, text, tone = mineweek.draft_line((it.get("week") or {}).get("st"), it.get("due"))
    return f'<div class="mw-dl {tone}">{ui.icon(ic)}<span>{ui.esc(text)}</span></div>' if text else ""


def _week_lead(iid, wk):
    """곁 맨 앞 링크(판 3 계획이 정한 것 11) — 초안이 왔으면 「초안 열기」(그 리포트), 못 왔으면 「배치에서 보기」(`batch.job_homes` 자리, 없으면 `/batch?q=<작업 이름>`)."""
    st = wk.get("st") or {}
    if st.get("k") == "ready" and st.get("rid"):
        href, ic, text = f'/issues/{iid}/report/{int(st["rid"])}', "description", flow_view.WEEK_OPEN
    elif st.get("k") == "fail" and wk.get("home"):
        href, ic, text = wk["home"], "history", WEEK_BATCH
    else:
        return ""
    return f'<a class="mw-go" href="{ui.esc(ui.addr(href))}">{ui.icon(ic)} {ui.esc(text)}</a>'


def row_html(row, *, token="", today=None, now=None, sec=None, pin=False):
    """행 하나 — `.wf-row.mb-row[data-nav-item][data-key]`(작업 탭 행과 같은 열쇠·거르기 재료·폰 시트 재료). 본문 링크(`a.wf-go`, 가는 곳은
    `flow_view.row_href`)가 앞자리 표지·번호와 제목·둘째 줄 덩이(`span.mb-l2` — 때와 제목 뒤의 말 묶음 `span.mb-wt`·프로젝트, 시안 r2
    둘째 줄 차례)를 감싸고, 링크 밖 형제로 메모 자리와 숨은 메모 덩이가 선다. 넓은 꼴은 덩이와 묶음을 `display:contents` 로 풀고 `order` 로
    때 · 프로젝트 · 제목 · 뒤 말 차례로 세운다(web/shell.css). 좁은 꼴은 덩이가 둘째 줄 한 칸이고, 묶음 뒤에 프로젝트가 설 폭이 없으면
    프로젝트가 감춘 줄로 빠지고 묶음 안에서 뒤 말이 준다(이슈 #20152 판 3 고침 2·5회차).
    내 글로 맞은 행(`row["said"]`, 이슈 #20525)은 둘째 줄 덩이 뒤, 링크 안에 맞은 내 글 한 줄(`flow_view.said_html`)이 선다.
    sec: 그 행이 선 구획(없으면 item 의 것). pin: 날짜 없는 고정끼리 끄는 손잡이(`flow_view.row_html(pin=True)` 와 같은 꼴)."""
    now = now or dt.datetime.now()
    today = today or now.date()
    it = _item(row, today)
    sec = sec or it.get("sec") or mine.section_of(it, today)
    iid = int(row["iid"])
    open_ = sec == "now"
    when = ""
    if sec not in NO_WHEN:
        w, tone = mine.when_word(it.get("due"), today) if not it.get("closed") else ("", "")
        if it.get("draft") == "ready" and not tone:
            tone = "warn"                                   # 초안이 와 있으면 내일 기한이어도 때가 호박색(판 3 판단 5, 선행 점검 F15)
        when = f'<span class="mb-when{" warn" if tone == "warn" else ""}">{ui.esc(w)}</span>'
    pj = f'<span class="mb-pj">{ui.esc(it["project"])}</span>' if it.get("project") else ""
    tail = _tail_html(it, today)
    weekly = bool(it.get("rec")) and not it.get("closed")
    full = f'#{iid} {row["title"]}'
    lp, sheet = flow_view._sheet(row, token=token, now=now)
    mv = ui.esc(json.dumps(it["mv"], ensure_ascii=False, separators=(",", ":")))
    hdl = pin_attr = ""
    if pin:
        pin_attr = f' data-pin-iid="{iid}"'
        hdl = (f'<span class="drag-h wf-pin-h" role="button" tabindex="-1" aria-label="차례 바꾸기 — 끌기"'
               f' data-iid="{iid}">{ui.icon("drag_indicator")}</span>')
    acts = flow_view.acts_cell(row, "mine")
    info = ui.esc(ui.addr(f"/issues/{iid}")) + flow_view._info_mark()
    return (f'<div class="wf-row mb-row{" rc" if it.get("rc") else ""}{" bad" if it.get("draft") == "fail" and not it.get("closed") else ""}"'
            f' data-nav-item data-key="{ui.esc(row["key"])}"'
            f'{flow_view.filter_attrs(row)} data-mine-iid="{iid}" data-was="{ui.esc(it["was"])}" data-gal="{ui.esc(it["gal"])}"'
            f"{' data-mw-row' if weekly else ''} data-mv='{mv}' data-go-info=\"{info}\"{lp}{pin_attr}>"
            f'{hdl}<a class="wf-go" href="{ui.esc(ui.addr(flow_view.row_href(row)))}" data-nav-main title="{ui.esc(full)}">'
            f'<span class="wf-ic">{_mark(it, today)}</span>'
            f'<span class="wf-t" data-lp-t data-wd-name><span class="id">#{iid}</span> {ui.driver_mark(row.get("drv"))}{ui.esc(row["title"])}</span>'
            f'<span class="mb-l2"><span class="mb-wt">{when}<span class="mb-tail" data-lp-m>{tail}</span></span>{pj}</span>'
            f'{flow_view.said_html(row.get("said"))}</a>'
            f'{_last(it, open_)}{acts}{_memo(it, token, open_, flow_view._iss_state(row) or "open")}{sheet}</div>')


def _dateless_pin(it, today):
    """「지금 할 것」 차례에서 날짜 없는 고정 자리(`mine._now_key` 의 넷째 갈래)인가 — 끄는 손잡이가 서는 행."""
    return bool(it.get("pin")) and not it.get("closed") and _due_n(it, today) is None and not it.get("rc")


def _head(key, n, items, today):
    """구획 머리 — 이름, 회색 수, 「지금 할 것」은 호박 「오늘 n」(0 이면 없음)과 설명, 구획 메모 펴기 단추(「지금 할 것」만 편 채)."""
    name = mine.SEC_NAME[key]
    extra = ""
    if key == "now":
        t = mine.today_n(items, today)
        extra = (f'<span class="pill warn mb-today">오늘 {t}</span>' if t else "") + f'<span class="mb-desc">{ui.esc(NOW_DESC)}</span>'
    open_ = key == "now"
    return (f'<h2 class="wf-g"><span class="mb-nm">{ui.esc(name)}</span><span class="pill idle mb-n">{n}</span>{extra}'
            f'<button type="button" class="mb-fold" data-mb-fold="{key}" aria-expanded="{"true" if open_ else "false"}">'
            f'{FOLD_CLOSE if open_ else FOLD_OPEN}</button></h2>')


def _done_tail(filtering):
    if filtering:
        return ""
    import flow
    return (f'<div class="wf-ends"><a class="wf-more" href="{ui.esc(ui.addr(flow.DONE_MORE_HREF))}" data-wmore>'
            f'{ui.esc(DONE_MORE)}</a></div>')


def sections(rows, today):
    """행 → [(구획 열쇠, [(행, item)…])] — 세로 차례, 빈 구획은 없다. 구획 안 차례는 `mine.order`, 최근 끝남은 `flow.DONE_CAP` 개까지."""
    pairs = [(r, _item(r, today)) for r in rows]
    by = {}
    for r, it in pairs:
        by.setdefault(it.get("sec") or mine.section_of(it, today), []).append((r, it))
    out = []
    for key, _name in mine.SECTIONS:
        got = by.get(key) or []
        if not got:
            continue
        rank = {id(it): r for r, it in got}
        ordered = mine.order([it for _r, it in got], key, today)
        if key == "done":
            # 최근 끝남은 늦게 닫힌 `flow.DONE_CAP` 개(1회차 판단 51) — `flow.rows` 의 탭별 상한은 끝(`end`) 판정 닫힌 행만 자르니
            # 띄울 차례·후속 확인 판정의 닫힌 직접 이슈가 그 밖으로 더 들어온다. 여기서 한 번 더 자른다(머리 수·부제도 이 수다)
            import flow
            ordered = ordered[:flow.DONE_CAP]
        out.append((key, [(rank[id(it)], it) for it in ordered]))
    return out


def render_board(rows, *, token="", today=None, now=None, q="", filtering=None):
    """「내가 할 일」 탭 행(`flow_view.tab_of(r) == "mine"`, 거르기를 지난 것) → 목록 본문 html. 행이 없으면 거르지 않을 때는 「내가 할 일이
    없다」 한 줄과 「할 일 한 줄 담기」 단추 하나(판 1 계획이 정한 것 9 → 판 2 계획이 정한 것 3 — 구획 머리 없음), 거를 때는 빈 글
    (`render_list` 가 길잡이를 세운다). filtering: 거르는 중인가(글이나 「내 요청」 칩, 이슈 #20525 판 2) — 안 주면 글 `q` 로 정한다."""
    filtering = bool(q) if filtering is None else filtering
    now = now or dt.datetime.now()
    today = today or now.date()
    if not rows:
        if filtering:
            return ""
        # 이 탭의 담는 문은 한 줄 담기다(판 2 계획이 정한 것 3) — 「새 이슈」는 도구줄에 그대로 있다
        return (f'<div class="wf-empty">{ui.empty(EMPTY)}'
                f'<button type="button" class="btn sm" data-mol-open>{ui.icon("add")} {ui.esc(EMPTY_ADD)}</button></div>')
    secs = []
    for key, pairs in sections(rows, today):
        items = [it for _r, it in pairs]
        body = ""
        if key == "now":
            # 날짜 없는 고정은 `mine.order` 에서 이어 선다 — 둘 이상이면 `web/pinsort.js` 가 끄는 상자 하나로 묶는다
            at = [i for i, (_r, it) in enumerate(pairs) if _dateless_pin(it, today)]
            sort = len(at) >= 2
            for i, (r, _it) in enumerate(pairs):
                if sort and i == at[0]:
                    body += f'<div data-pinsort data-token="{ui.esc(token)}">'
                body += row_html(r, token=token, today=today, now=now, sec=key, pin=sort and i in at)
                if sort and i == at[-1]:
                    body += "</div><!--/pinsort-->"
        else:
            body = "".join(row_html(r, token=token, today=today, now=now, sec=key) for r, _it in pairs)
        secs.append((key, f'<section class="wf-b mb-s" data-mb-sec="{key}" aria-label="{ui.esc(mine.SEC_NAME[key])}">'
                          f'<div class="wf-bl">{_head(key, len(pairs), items, today)}{body}</div>'
                          f'{_done_tail(filtering) if key == "done" else ""}</section>'))
    html, cols = "", ""
    for key, s in secs:
        if key in COLS:
            cols += s
            continue
        if cols:
            html += f'<div class="mb-cols">{cols}</div>'
            cols = ""
        html += s
    if cols:
        html += f'<div class="mb-cols">{cols}</div>'
    return (f'<div class="mb" data-mine-board data-move="{ui.esc(ui.addr("/issues/0/move"))}"'
            f' data-log="{ui.esc(ui.addr("/issues/0/log"))}" data-token="{ui.esc(token)}">{html}</div>')


# 보기 단추와 처음 한 번 안내(이슈 #20152 r2 판단 22·31, 작업 6) — 도구줄 거르기 칸 앞(`flow_view.toolbar(lead=…)`)과 도구줄 뒤에 「내가 할 일」
# 탭에서만 선다. 누름·기억(`wd.mine.view`)·「가로」 끄기(목록 폭 900px 밑)·안내 펴기(`wd:mine-drag-hint`)는 web/minedrag.js 다. 폰은 CSS 가 둘 다 숨긴다
VIEWS = (("v", "세로"), ("h", "가로"))
DRAG_HINT = ("일을 끌어 다른 구획에 놓으면 옮겨진다. 드는 동안 아래에 놓을 칸 넷이 서고 무엇이 바뀌는지 말한다. "
             "끌지 않고는 동작 판(.)의 「옮기기」. 이 안내는 「?」에서 다시 본다")


def view_toggle():
    """도구줄 「세로 · 가로」 글 단추 둘(아이콘 없음 — `ui.view_bar` 꼴이 아니다). 처음 그림은 세로가 눌린 채이고 JS 가 기억대로 고친다."""
    return ('<span class="mb-vw" role="group" aria-label="보기">'
            + "".join(f'<button type="button" data-mb-vw="{k}" aria-pressed="{"true" if k == "v" else "false"}">{name}</button>'
                      for k, name in VIEWS) + "</span>")


def drag_hint():
    """데스크톱 처음 한 번 안내 줄 — 숨긴 채 그리고 JS 가 기억이 없을 때만 편다."""
    return (f'<div class="wf-hint mb-dh" data-mb-drag-hint hidden><span>{ui.esc(DRAG_HINT)}</span>'
            '<button type="button" data-mb-drag-hint-x>알았다</button></div>')


# ── 한 줄 담기(판 2) ──

def _ol_input():
    return (f'<input type="text" name="text" data-mol-text autocomplete="off" enterkeyhint="done" maxlength="400"'
            f' aria-label="{ui.esc(OL_PLACE)}" placeholder="{ui.esc(OL_PLACE)}">')


def oneline_form(token, names):
    """「내가 할 일」 한 줄 담기 칸 한 벌(데스크톱 칸·폰 시트 틀·빠른 액션 칸이 누를 숨은 단추) — 표식은 머리 주석. 칸은 진짜 폼이라
    JS 가 없어도 담긴다(`text`·`gal`·`token` → `mineadd.handle_add` 가 읽은 값으로 담고 302). names: 열린 프로젝트 이름(차례 그대로)."""
    import mineadd           # 늦은 import — mineadd 가 tracker 를 싣는다
    tok = ui.esc(token)
    gal_opts = "".join(f'<option value="{k}">{ui.esc(w)}</option>' for k, w in mine.GAL_WORD.items())
    gal_btns = "".join(f'<button type="button" class="mol-gb" data-mol-gal-b="{k}" aria-pressed="{"true" if k == "todo" else "false"}">'
                       f'{ui.esc(w)}</button>' for k, w in mine.GAL_WORD.items())
    kbd = '<kbd title="글쇠 n 으로 여기에 온다">n</kbd>' if ui.hotkeys_on() else ""
    form = (f'<form class="mol" data-mol method="post" action="{ui.esc(ui.addr(mineadd.PATH))}" data-token="{tok}"'
            f' data-mol-proj="{ui.esc(json.dumps(list(names), ensure_ascii=False))}">'
            f'<div class="mol-bar">{ui.icon("add")}{_ol_input()}'
            f'<select name="gal" data-mol-gal aria-label="갈래">{gal_opts}</select>{kbd}'
            f'<button class="mol-add" type="submit">담기</button>'
            f'<input type="hidden" name="token" value="{tok}"></div>'
            '<div class="mol-pv" data-mol-pv aria-live="polite" hidden></div>'
            '<p class="mol-err" data-mol-err role="alert" hidden></p></form>')
    tpl = ('<template data-mol-tpl>'
           f'<div class="shead sd-head"><b class="sd-t">{ui.esc(OL_SHEET)}</b>'
           '<button type="button" class="sclose" aria-label="닫기">×</button></div>'
           f'<div class="sd-body mol-sh" data-mol-sheet><div class="mol-sbar">{_ol_input()}</div>'
           # 실패 줄은 글 칸 바로 아래 — 시트가 넘치면 맨 아래 줄은 「담기」 칸 뒤로 숨는다(판단 55)
           '<p class="mol-err" data-mol-err role="alert" hidden></p>'
           f'<div class="mol-gbs" role="group" aria-label="갈래">{gal_btns}</div>'
           '<div class="mol-pv" data-mol-pv aria-live="polite"></div>'
           f'<div class="sd-foot"><button type="button" class="sd-b sd-pri" data-mol-send>{ui.icon("add")} 담기</button></div></div>'
           '</template>')
    opener = f'<button type="button" data-pact="oneline" data-mol-open hidden>{ui.esc(OL_SHEET)}</button>'
    return form + tpl + opener
