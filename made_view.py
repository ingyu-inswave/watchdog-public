"""made_view — 이슈 화면 「만든 순」 보기(이슈 #2344 판 2, spec `specs/2026-12-04-issues-find-design.md`).

모든 이슈(조각 뺌, `issue_task`)를 번호 차례로 훑는 자리다(판단 8·11). 쪽 `GET /issues?view=made` 가 첫 100건을 그리고(r1 점검
문항 3), 조각 `GET /issues/made/rows`(같은 쿼리 + `offset`)가 「다음 100건」과 거르기 칸의 서버 맞춤·「다시 받기」를 준다. 캐시와
30초 자동 갱신은 없다 — 훑는 중 행이 밀리지 않게(상태별 「자동 갱신 없음」과 같은 관용).

주소(문항 5·6·10): `q`(번호 앞자리·제목 낱말) · `state=open|doing|resv|hold|pend|done` · `archived=1`(보관 — 상태가 아니라 기한 칸) ·
`report=1` · `from=YYYY-MM-DD` · `order=asc|done` · `asked=1`(「내 요청」 칩) · `offset` · `sel`(가벼운 판 자리 — 뿌리 `data-sel` 로 건넨다).

차례는 셋이다: 최신 번호부터(기본), 오래된 번호부터(`order=asc`), 처리된 순(`order=done`, #2348 판단 79 — 옛 「최근 처리」
화면을 흡수한 둘째 차례). 처리된 순은 처리(닫힘 · 리포트 · 머지 완료, `tracker.closed_daily` 정의)가 있은 이슈만 마지막 처리
때 내림으로 세우고, 날 머리는 그 처리 날, 머리 꼬리는 그날 「닫힘 n · 리포트 n · 머지 n」(그날 전체 사건 수), `from` 도 처리 날
기준이다. 거르기 줄 아래 「처리된 순 · 마지막 처리 때부터」 줄과 「만든 순으로」.

「내 요청」 칩(`asked=1`, 이슈 #20525 판 2)이 켜지면 내 글이 간 이슈만 남고, 주소에 `order` 가 없으면 차례는 보낸 순(`sent`)이다 — 내가 마지막으로
보낸 때 내림, 날 머리와 `from` 은 보낸 날, 둘째 줄 꼬리에 「보냄 HH:MM」. 주소에 `order` 를 준 차례(`desc` 도)는 칩이 켜져도 그대로 따른다.

예약(`state=resv`, 이슈 #20018)은 저장된 상태가 아니라 사슬 판정이다. 열린 이슈만 한 번 재어(`issues.reserved_turns`) 번호 묶음을
조회에 넘기고, 행과 가벼운 판은 그 갈래의 낱말(「예약 12-13」)을 상태 자리에 쓴다. 진행·대기·보류 칸에는 예약 이슈가 안 선다.

「닫힘 · 일 아직」(`state=pend`, 이슈 #20270)도 저장된 상태가 아니다. 닫혔는데 이어 생긴 이슈가 열려 일이 안 끝난 처음 이슈를 일 색인에서
골라(`workspan.pending_ids`) 조회에 넘기고, 「끝남」 칸에는 그 이슈가 안 선다.

- `render_page(qs)` — 쪽. 도구줄(`flow_view.toolbar("made")`) 아래 몸통 뿌리 `[data-pane=made]`.
- `render_rows(qs)` — 조각. `offset` 이 0 이면 몸통 뿌리째(거르기 칸 맞춤·다시 받기), 0 보다 크면 덧붙일 행 덩이
  `[data-mv-chunk]`(「다음 100건」 — 같은 날이 이어지면 화면이 앞 머리를 다시 세우지 않는다, 문항 13·14).

행(`a.mv-row`)은 `/issues/<번호>` 링크이고 `data-id`·`data-key`·`data-ids`·`data-title` 을 단다 — 판 1 거르기 칸의 화면
거르기(`issuefind.js` `localFilter`)가 그대로 거르고, 판 3 의 가벼운 판이 이 행에 붙는다. 화면 동작(상태 고르기 칸·날짜로 가기·
다음 100건·받는 중·못 받음)은 `web/madelist.js`. CSS 는 `web/shell.css` 「만든 순」 절."""
import datetime as dt
import re
import time
import urllib.parse

import flow_view
import nearfind
import recheck
import rowacts
import tracker
import ui
import widefind
import workspan

VIEW = "made"
HREF = flow_view.MADE_HREF
ROWS_PATH = "/issues/made/rows"
PAGE = tracker.MADE_PAGE
# 상태 칸 열쇠 → (낱말, 아이콘, 색 class) — 판단 14. 진행과 예약은 강조색, 끝남은 초록, 나머지는 흐린 글.
# 「진행」 아이콘은 돌리지 않는다(이슈 #20252) — 이슈 상태 칸이지 지금 도는 일이 아니라, 진행 이슈 수십 줄이 다 돈다.
STATE = {"doing": ("진행", "progress_activity", "mv-acc"),
         "resv": ("예약", "event", "mv-acc"),
         "open": ("대기", "schedule", "mv-mut"),
         "hold": ("보류", "pause_circle", "mv-mut"),
         "pend": (workspan.PILL_CLOSED_PENDING, "schedule", "mv-mut"),     # 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134 판단 44·50)
         "done": ("끝남", "check_circle", "mv-ok"),
         "arch": ("보관", "inventory_2", "mv-mut")}
CHIPS = (("", "전체"), *((k, STATE[k][0]) for k in tracker.MADE_STATES))
_WEEK = "월화수목금토일"                 # `date.weekday()` 차례
_END_QUIET = ("", "완료")                 # 꼬리에 안 쓰는 끝난 까닭(문항 12)
ORDERS = ("desc", "asc", "done")          # 차례 셋 — `done` 은 처리된 순(#2348 판단 79)
SENT = "sent"                             # 보낸 순 — 「내 요청」 칩이 켜졌을 때의 기본 차례라 주소에는 안 적는다(이슈 #20525 판 2)
_NUM = re.compile(r"[0-9]+")              # `isdigit` 은 「²」 도 받아 `int` 가 터진다 — ASCII 숫자만
PROC_WORD = {"close": "닫힘", "report": "리포트", "merge": "머지", SENT: "보냄"}    # 처리 갈래 낱말(보낸 순은 「보냄」)


def params(qs):
    """쿼리(`parse_qs` 꼴 {이름: [값]}) → 만든 순 거르기 dict. 모르는 값은 끈 것으로 본다."""
    def g(k):
        return ((qs.get(k) or [""])[0] or "").strip()
    st = "arch" if g("archived") == "1" else (g("state") if g("state") in tracker.MADE_STATES[:-1] else "")
    frm = g("from")
    asked = flow_view.asked_param(qs)
    return {"asked": asked,
            "q": g("q"), "st": st, "report": g("report") == "1",
            "from": frm if tracker._MADE_DAY.fullmatch(frm) else "",
            "order": g("order") if g("order") in ORDERS else SENT if asked else "desc",
            "offset": int(g("offset")) if _NUM.fullmatch(g("offset")) else 0,
            "sel": g("sel") if _NUM.fullmatch(g("sel")) else ""}


def query(p, **over):
    """거르기 dict → 쿼리 글(`?` 없이). 값이 빈 칸은 싣지 않는다. 공백은 `%20`(`flow_view._with_q` 와 같다)."""
    p = {**p, **over}
    st = p.get("st") or ""
    # 주소에 적는 차례 — 기본 차례는 안 적는다. 칩이 켜진 동안 기본은 보낸 순이라 번호 차례(`desc`)도 적어야 산다
    order = p.get("order") if p.get("order") in (ORDERS if p.get("asked") else ORDERS[1:]) else ""
    pairs = [("view", VIEW),
             ("state", st if st and st != "arch" else ""), ("archived", "1" if st == "arch" else ""),
             ("report", "1" if p.get("report") else ""), ("from", p.get("from") or ""),
             ("order", order), ("asked", "1" if p.get("asked") else ""),
             ("offset", str(p["offset"]) if p.get("offset") else ""), ("q", p.get("q") or "")]
    return "&".join(f"{k}={urllib.parse.quote(v, safe='')}" for k, v in pairs if v)


def href(p, **over):
    """쪽 주소 — 칩·⋯·「최신으로」가 쓴다. 고른 행(`sel`)과 덧붙임 자리(`offset`)는 싣지 않는다(거르기가 바뀌면 목록이 바뀐다)."""
    return "/issues?" + query(p, offset=0, **over)


def fetch(p, *, today=None):
    """`tracker.made_rows` 를 거르기 dict 로 부른다. 예약 행에는 상태 자리에 설 낱말 `word` 를 싣는다. 행·칩 수·날짜별 수는 지금 화면이
    보는 저장소(`ui.shown_scope()`, 이슈 #20179 판 4 — 잠시 보기가 이긴다) 안에서만 센다."""
    import issues                # 늦은 import — 보기 모듈은 issues 를 함수 안에서만 싣는다(`flow_view` 와 같다, 순환)
    import repos
    conn = tracker.connect()
    sc = ui.shown_scope()
    try:
        turns = issues.reserved_turns(conn)
        # 일 요약(이슈 #20134 판단 46) — 행의 `data-first`·거르기 칸 아래 한 줄·거르기 SQL 의 처음 번호 맞춤이 같은 색인 하나(한 요청에 한 번).
        # 이슈 둘 이상인 일만 든다. 못 읽으면 일 없이 그린다
        works = workspan.safe_index(conn, "made_view.fetch")
        pend = workspan.pending_ids(works)
        # 칸 낱말이 든 내 글(이슈 #20525) — 제목에 없어도 내 글이 간 이슈가 맞고, 그 행 아래에 맞은 문장 한 줄이 선다. 못 읽으면 제목·번호만
        said = None
        if p["q"]:
            try:
                said = widefind.load_said(conn, p["q"])
            except Exception:  # noqa: BLE001 — 내 글 하나 때문에 목록이 죽으면 안 된다
                said = None
        scoped = repos.scope_ids(conn, sc)
        # 「내 요청」 칩(이슈 #20525 판 2) — 켜졌을 때만 읽고, 보는 저장소와의 교집합으로 모두(행·수·본문 층) 좁힌다
        chip = flow_view.read_asked(p["asked"], conn)
        if chip is not None:
            scoped = chip.within(scoped)
        got = tracker.made_rows(conn, q=p["q"], state=p["st"] if p["st"] != "arch" else None,
                                archived=p["st"] == "arch", report=p["report"], frm=p["from"] or None,
                                order=p["order"], offset=p["offset"], limit=max(PAGE, p.get("upto", 0) - p["offset"]), today=today, resv=turns,
                                pend=pend, works=works,
                                ids=scoped, said=said.words if said else None,
                                sent=chip.at if chip is not None else None)
        got["asked"] = chip
        # 목록 끝 층 재료 — 첫 쪽만(덧붙임 덩이에는 층이 없다). 색인을 못 읽으면 길잡이가 한 줄 말한다
        got["said"], got["near"], got["body"] = said, None, None
        # 상태·리포트·날짜 거르기가 켜져 있거나 처리된 순(처리 사건 있는 이슈로 좁아진다)이면 층을 싣지 않는다 — 층은 그 거르기를 모르는 색인 맞음이다
        if said is not None and not p["offset"] and not (p["st"] or p["report"] or p["from"] or p["order"] == "done"):
            try:
                got["near"], got["body"] = nearfind.look(conn, p["q"], said, ids=scoped)
            except Exception:  # noqa: BLE001
                got["body"] = widefind.Body((), False, "off")
        # 정리 칸(이슈 #20179 판 5 작업 2) — 꼬리의 제안·어긋남 글, 「안 정함」 범위의 어긋남 절 행. 못 읽으면 빠진다
        got["repo"] = flow_view.repo_ctx(conn)
        mis = []
        if sc == "" and got["repo"] and got["repo"]["mis_ids"] and not p["offset"] and not p["q"] \
                and not (p["st"] or p["report"] or p["from"] or p["asked"]):
            mis = tracker.made_rows(conn, order="desc", limit=PAGE, today=today, resv=turns, pend=pend, works=works,
                                    ids=set(got["repo"]["mis_ids"]))["rows"]
        _attach_acts(conn, got["rows"] + mis)
    finally:
        conn.close()
    for r in got["rows"] + mis:
        r["work"] = works.get(r["id"])
        if said is not None:        # 정리 칸 어긋남 행(`mis`)은 칸 글이 비었을 때만 서니 여기 들지 않는다
            r["said"] = said.line_for(p["q"], [r["id"]], r["title"], workspan.brief_first(r["work"]) if r["work"] else None)
        if r["st"] == "resv":
            r["word"] = turns[r["id"]]["word"]
    got["mis_rows"] = mis
    got["works"] = works
    return got


def _attach_acts(conn, rows):
    """행 끝 ⋯ 가 읽을 사실 셋(이슈 #20619) — 최신 리포트 번호 `rep_last`, 맡길 수 있나 `give`, 매주 하는 일의 확인 칸 `wwas`. 한 번씩만 읽는다.
    세션 상태는 묻지 않는다 — 목록 한 쪽을 그리려고 흐름을 다시 세지 않는다. 그 사이 뜬 이슈는 맡기기를 받는 쪽이 409 로 막는다."""
    import delegate_view         # 늦은 import — 화면 모듈끼리 서로 싣는다
    import mineweekact
    reps = [r["id"] for r in rows if r.get("reports")]
    last = {}
    if reps:
        last = {x[0]: x[1] for x in conn.execute(
            f"SELECT issue_id, MAX(id) FROM issue_report WHERE issue_id IN ({','.join('?' * len(reps))}) GROUP BY issue_id", reps)}
    give = delegate_view.givable(conn, {r["id"] for r in rows if r["state"] == "open"})
    weeks = mineweekact.was_map(conn, rows)
    for r in rows:
        r.update(rep_last=last.get(r["id"]), give=r["id"] in give, wwas=weeks.get(r["id"], ""))


def state_of(r):
    """행이나 판 dict → (낱말, 아이콘, 색 class). 예약은 사슬 판정의 낱말(`word` — 「예약 12-13」)이 이름을 대신한다."""
    word, icon, cls = STATE[r["st"]]
    return r.get("word") or word, icon, cls


# ── 글 꼴 ───────────────────────────────────────────────────────────────────

def when(ts, today):
    """시각 한 칸 — 오늘이면 `HH:MM`, 올해면 `MM-DD HH:MM`, 그 앞이면 `YY-MM-DD`(시안 `fmt`)."""
    s = str(ts or "").replace(" ", "T")
    if len(s) < 10:
        return ""
    d, t = s[:10], s[11:16]
    if d == today:
        return t
    if d[:4] == today[:4]:
        return d[5:] + (" " + t if t else "")
    return d[2:]


def day_label(d, today):
    """만든 날 머리 글 — 「12-04 금 · 오늘」, 올해가 아니면 해를 앞에 붙인다(판단 12)."""
    try:
        wd = _WEEK[dt.date.fromisoformat(d).weekday()]
    except ValueError:
        return d
    return (d[5:] if d[:4] == today[:4] else d) + f" {wd}" + (" · 오늘" if d == today else "")


def proc_at(r):
    """처리된 순 행의 마지막 처리 한 칸 — 「닫힘 14:02」(갈래 낱말 + 시각). 날은 날 머리가 말하니 시각만 쓴다(#2348 판단 79)."""
    word = PROC_WORD.get(r.get("pkind") or "", "")
    t = str(r.get("pat") or "").replace(" ", "T")[11:16]
    return " ".join(x for x in (word, t) if x)


def came_back(r, today):
    """「나중에」로 날짜만 걸어 보관했다가 기한이 지나 돌아온 대기 이슈 — 왜 다시 섰는지를 말한다(걷은 상태별 목록이 들던 표식, 이슈 #20619)."""
    until = str(r.get("archived_until") or "")[:10]
    return r["st"] == "open" and bool(until) and until <= today[:10] and not recheck.due(r, today[:10])


def tail(r, today, *, done=False):
    """두 줄 행의 둘째 줄(판단 17) — 「상태 · 끝난 때 · 리포트 n · 앞 #n」. 끝난 까닭은 빈 값·「완료」면 안 쓴다(문항 12).
    진행은 시작 시각(예약은 날짜가 이미 서서 안 쓴다), 보관은 돌아오는 날을 끝난 때 자리에 쓴다(시안 `tail`).
    done: 처리된 순 — 「상태 · 처리 낱말 HH:MM · 리포트 n」(#2348 판단 79 의 줄 꼬리). 보낸 순도 같은 꼴이고 낱말이 「보냄」이다."""
    word, _ic, cls = state_of(r)
    parts = [f'<b class="{cls}">{ui.esc(word)}</b>']
    if done:
        w = proc_at(r)
        if w:
            parts.append(ui.esc(w))
        if r.get("reports"):
            parts.append(f'리포트 {int(r["reports"])}')
        return " · ".join(parts)
    if r["st"] in ("done", "pend"):
        end = r.get("end_kind") or ""
        w = " ".join(x for x in (when(r.get("done_at"), today), "" if end in _END_QUIET else end) if x)
        if w:
            parts.append(ui.esc(w))
    elif r["st"] == "doing" and r.get("started_at"):
        parts.append(ui.esc(when(r["started_at"], today) + " 시작"))
    elif r["st"] == "arch" and r.get("archived_until"):
        # 그날 일어날 일(이슈 #20147 계획 1절 마) — 「보관 · 12-15(화) 대기로」·「보관 · 12-14(월) 내 차례로 · 글 · 14일째」
        parts.append(ui.esc(recheck.park_tail(r, today[:10])))
    elif r["st"] == "open" and (rc := recheck.due(r, today[:10])):
        parts.append(ui.esc(recheck.row_text(rc)))      # 돌아온 다시 챙길 날 — 차례별과 같은 글(규칙 바)
    elif came_back(r, today):
        parts.append(ui.esc(f'{str(r["archived_until"])[5:10]} 돌아옴'))
    if r.get("reports"):
        parts.append(f'리포트 {int(r["reports"])}')
    if r.get("parent_id"):
        parts.append(f'앞 #{int(r["parent_id"])}')
    return " · ".join(parts)


def row_day(r, done=False):
    """행이 서는 날 — 만든 날, 처리된 순이면 마지막 처리 날, 보낸 순이면 마지막으로 보낸 날."""
    return str((r.get("pat") if done else r.get("created")) or "")[:10]


def row_html(r, today, *, done=False):
    """한 행 — 데스크톱은 표 한 줄(아이콘 · 번호 · 제목 · 상태 · 리포트 · 끝난 때, 판단 15), 1180px 아래는 두 줄(판단 17).
    한 벌의 표식을 CSS 가 두 꼴로 세운다. 행이 링크라 ⋯(`rowacts.cell`)는 감싸는 칸(`.mv-line`) 안의 형제다(이슈 #20619). `title` 에 온 제목(판단 36). done: 처리된 순·보낸 순 — 끝난 때 칸에 그 때(「닫힘 14:02」·
    「보냄 14:02」), 둘째 줄은 `tail(done=True)`."""
    iid = int(r["id"])
    word, icon, cls = state_of(r)
    end = r.get("end_kind") or ""
    done_at = when(r.get("done_at"), today) if r["st"] in ("done", "pend") else ""
    dtip = ui.tip(end) if done_at and end not in _END_QUIET else ""
    if done:
        done_at, dtip = proc_at(r), ""
    elif done_at and r["st"] == "pend":
        done_at = f'{PROC_WORD["close"]} {done_at}'       # 열 머리가 「끝난 때」라 이슈가 닫힌 시각임을 말한다(이슈 #20270)
    elif (r["st"] == "arch" and r.get("archived_until")) or came_back(r, today):
        done_at = f'{str(r["archived_until"])[5:10]} 돌아옴'       # 보관은 돌아오는 날(이슈 #20619) — 둘째 줄이 없는 데스크톱에서도 그날이 보인다
    day = row_day(r, done)
    note = r.get("_repo_note")
    t2 = " · ".join(x for x in (note, tail(r, today, done=done)) if x)         # 정리 칸 글이 둘째 줄 앞에 선다(이슈 #20179 판 5)
    acts = rowacts.cell(iid, "made", was=r.get("state") or "open", closed=r.get("state") == "done", give=bool(r.get("give")),
                        report=f'/issues/{iid}/report/{int(r["rep_last"])}' if r.get("rep_last") else "", pinned=bool(r.get("pinned")),
                        wwas=r.get("wwas") or "", day=recheck.day(r["archived_until"]) if r.get("archived_until") and recheck.on(r) else "")
    return (f'<div class="mv-line"><a class="mv-row" href="{ui.base()}/issues/{iid}" data-nav-item data-key="issue-{iid}" data-id="{iid}"'
            f' data-ids="{iid}"{workspan.first_attr(r.get("work"))} data-title="{ui.esc(r["title"])}"{flow_view.said_attr(r.get("said"))} data-day="{ui.esc(day)}"'
            f'{flow_view.repo_attrs(r, iid)} title="#{iid} {ui.esc(r["title"])}">'
            f'<span class="mv-ic {cls}">{ui.icon(icon, spin=False)}</span>'
            f'<span class="mv-no">{iid}</span>'
            f'<span class="mv-ti"><span class="mv-t1" data-wd-name><span class="mv-hn">#{iid}</span> {ui.esc(r["title"])}</span>'
            f'<span class="mv-t2{" mv-rn" if note else ""}">{t2}</span>{flow_view.said_html(r.get("said"))}</span>'
            f'<span class="mv-st {cls}"{ui.tip(r.get("word"))}>{ui.esc(word)}</span>'
            f'<span class="mv-rp">{int(r["reports"]) if r.get("reports") else ""}</span>'
            f'<span class="mv-dt"{dtip}>{ui.esc(done_at)}</span></a>{acts}</div>')


def day_tail(ev):
    """처리된 순 날 머리 꼬리 — 「닫힘 n · 리포트 n · 머지 n」(그날 전체 사건 수, `tracker.processed_by_kind`)."""
    return " · ".join(f"{PROC_WORD[k]} {int(ev.get(k, 0)):,}" for k in tracker.PROC_KINDS)


def rows_html(rows, days, today, dayev=None, repo=None, *, sent=False):
    """행 덩이 — 만든 날이 바뀌는 자리마다 머리(「12-04 금 · 오늘 15건」, 수는 거른 결과 전체의 그날 수 — 문항 13). 덧붙이는
    덩이의 첫 머리는 앞 덩이의 마지막 날과 같을 수 있다 — 조각은 앞 덩이를 몰라 그대로 싣고 `madelist.js` 가 그 머리를 버린다.
    dayev: 처리된 순이면 {처리 날: 갈래별 수} — 날은 마지막 처리 날이고 머리 꼬리가 「닫힘 n · 리포트 n · 머지 n」이다.
    repo: 정리 칸 사실(`flow_view.repo_ctx`) — 있으면 행 사본에 제안·어긋남 글과 고르는 판의 표지를 단다(이슈 #20179 판 5 작업 2).
    sent: 보낸 순(이슈 #20525 판 2) — 날은 보낸 날이고 머리 꼬리는 그날 건수다."""
    done = dayev is not None or sent
    out, cur = [], ""
    sc = ui.shown_scope()
    for r in rows:
        r = flow_view.repo_mark(r, repo, sc) if repo else r
        d = row_day(r, done)
        if d != cur:
            cur = d
            n = day_tail(dayev.get(d) or {}) if dayev is not None else f"{int(days.get(d, 0)):,}건"
            out.append(f'<div class="mv-day" data-mv-day="{ui.esc(d)}">{ui.esc(day_label(d, today))}'
                       f' <span class="mv-dn">{ui.esc(n)}</span></div>')
        out.append(row_html(r, today, done=done))
    return "".join(out)


def more_html(p, got):
    """「다음 100건 보기 — 남은 n건」(판단 32). 링크는 스크립트 없이도 다음 쪽(`offset`)이고, `madelist.js` 가 그 자리에서
    조각을 받아 덧붙인다(`data-mv-more` = 다음 offset). 남은 것이 없으면 빈 글."""
    left = got["remaining"]
    if left <= 0:
        return ""
    nxt = p["offset"] + len(got["rows"])
    return (f'<a class="mv-more" href="{ui.esc(ui.addr("/issues?" + query(p, offset=nxt)))}" data-mv-more="{nxt}">'
            f'{ui.icon("expand_more")}<span>다음 {min(PAGE, left):,}건 보기 — 남은 {left:,}건</span></a>')


def _chip(p, key, name, n):
    return ui.filter_chip(name, href(p, st=key), p["st"] == key, n=n, keepq=True)


def filters_html(p, chips, today):
    """거르기 줄(판단 13·38) — 1180px 이상은 상태 칩 여덟(수 포함), 그 아래는 고르기 칸(`select`) 하나. 옆에 「리포트 있음」,
    끝에 「날짜로 가기」(기기 날짜 고르기 → `from=`). 칩 수는 `q`·`from` 만 건 수다(`tracker.made_rows`). 링크와 칸 값은
    거르기 글을 싣고 `data-keepq` 를 달아 치는 동안 `issuefind.js` 가 글을 고친다."""
    count = {"": chips["all"], **{k: chips[k] for k in tracker.MADE_STATES}}
    chip_row = "".join(_chip(p, k, name, count[k]) for k, name in CHIPS)
    opts = "".join(f'<option value="{ui.esc(ui.addr(href(p, st=k)))}" data-keepq'
                   + (" selected" if p["st"] == k else "") + f'>{ui.esc(name)} {int(count[k]):,}</option>'
                   for k, name in CHIPS)
    rep = ui.filter_chip("리포트 있음", href(p, report=not p["report"]), p["report"], n=chips["report"], keepq=True,
                         attrs=f'aria-pressed="{"true" if p["report"] else "false"}"')
    keep = "".join(ui.hidden(k, v) for k, v in urllib.parse.parse_qsl(query(p, offset=0, **{"from": ""}))
                   if k != "q")
    since = f'{p["from"][5:]} {"이후" if p["order"] == "asc" else "이전"}부터' if p["from"] else "날짜로 가기"
    go = "날짜로 가기 — 그날 " + ({"done": "처리한", SENT: "보낸"}.get(p["order"], "만든")) + " 이슈부터"
    date = (f'<form class="mv-date" method="get" action="{ui.base()}/issues" data-mv-date>{keep}'
            + f'<input type="hidden" name="q" value="{ui.esc(p["q"])}" data-keepq>'
            + f'<label class="chip{" on" if p["from"] else ""}"{ui.tip(go)}>'
            + f'{ui.icon("event")}<span>{ui.esc(since)}</span>'
            + f'<input type="date" name="from" value="{ui.esc(p["from"])}" max="{ui.esc(today)}"'
            + f' aria-label="{ui.esc(go)}"></label></form>')
    return (f'<div class="mv-f"><div class="mv-chips" role="group" aria-label="상태">{chip_row}</div>'
            f'<label class="chip mv-pick"><span class="mv-vh">상태</span>'
            f'<select data-mv-state aria-label="상태">{opts}</select></label>{rep}{date}</div>')


def head_html(p, total):
    """목록 머리 줄 — 「46건 · 최신 번호부터 · 만든 날로 묶음」. `from` 이 서 있으면 맨 앞에 「11-20 이전 · 최신으로」(판단 38).
    `data-app-name-room` 은 관제소 앱의 이름표가 이 줄 오른쪽 남는 자리에 서는 표지다(이슈 #20594, `web/appbridge.js`)."""
    lead = ""
    if p["from"]:
        back = "맨 처음으로" if p["order"] == "asc" else "최신으로"
        lead = (f'{ui.esc(p["from"][5:])} {"이후" if p["order"] == "asc" else "이전"} · '
                f'<a href="{ui.esc(ui.addr(href(p, **{"from": ""})))}" data-keepq>{back}</a> · ')
    if p["order"] == "done":
        return f'<p class="mv-head" data-app-name-room>{lead}{int(total):,}건 · 처리 날로 묶음</p>'
    if p["order"] == SENT:
        return f'<p class="mv-head" data-app-name-room>{lead}{int(total):,}건 · 보낸 날로 묶음</p>'
    order = "오래된 번호부터" if p["order"] == "asc" else "최신 번호부터"
    return f'<p class="mv-head" data-app-name-room>{lead}{int(total):,}건 · {order} · 만든 날로 묶음</p>'


def order_line(p):
    """처리된 순이 켜져 있을 때 거르기 줄 아래 한 줄 — 「처리된 순 · 마지막 처리 때부터」 + 「만든 순으로」(#2348 판단 79).
    「만든 순으로」는 거르기 글·상태 칩·리포트 있음을 그대로 두고 차례만 되돌린다(날짜는 만든 날과 처리 날이 뜻이 달라 뺀다)."""
    if p["order"] != "done":
        return ""
    return (f'<p class="mv-ord"{ui.tip("닫힘 · 리포트 · 머지 완료가 마지막으로 있은 때부터")}>{ui.icon("history")}'
            '<b>처리된 순</b><span class="mv-mut">· 마지막 처리 때부터</span>'
            f'<a href="{ui.esc(ui.addr(href(p, order="desc", **{"from": ""})))}" data-keepq>만든 순으로</a></p>')


def _stamp():
    return time.strftime("%m-%d %H:%M")


def _mis_section(rows, repo, today):
    """「저장소와 제목이 어긋나 보이는 것 n건」 절(이슈 #20179 판 5 작업 2, 판단 37) — 「안 정함」 범위의 표 아래. 차례별의 절과 같은 머리 글이고 행은 이 보기의 행이다
    (꼬리는 「지금 X · 제목은 Y」). 표 뿌리·행 칸 표지(`data-mv-*`)는 안 단다 — 다음 100건·거르기 스크립트가 이 표를 목록으로 읽지 않게."""
    sc = ""
    body = "".join(row_html(flow_view.repo_mark(r, repo, sc, sec=True), today) for r in rows)
    return flow_view.mis_block(len(rows), f'<div class="mv-tbl"><div class="mv-rows">{body}</div></div>')


def pane(p, got, today, token=""):
    """몸통 뿌리 `[data-pane=made]` — 거르기 줄, 머리 줄, 표(열 머리 · 날짜 머리 · 행), 다음 100건, 0건 줄과 「통합 검색에서 더 찾기」, 끝 층.
    뿌리에 `data-q`(서버가 거른 글 — 판 1 Enter 가 본다)·`data-mv-src`(조각 주소 — `data-rows` 가 아니다: 그 이름은 셸 j/k 의
    「자식 하나하나가 행」 표식이라 뿌리의 자식(거르기 줄·표)이 행으로 잡혀 j 가 첫 행에 갇힌다)·`data-at`(받은 시각 — 「못 받음」 줄)·
    `data-sel`(판 3) 을 단다.

    정리 칸(이슈 #20179 판 5 작업 2): 보는 저장소가 「안 정함」이고 거르기가 없으면 머리 줄 아래에 머리 글(`flow_view.sort_lead`), 표 아래에 어긋남 절. 「저장소 없음」이
    아무 거르기 없이 0건이면 그 칸의 빈 상태(`flow_view.scope_empty` — 제안이 그것인 안 정함 이슈 포함). token: 빈 상태의 「안 정함 n건 보기」 누름용 쓰기 토큰.

    「내 요청」 칩(이슈 #20525 판 2): 켜졌으면 뿌리에 `data-asked="1"` 과 (글이 비어도) `data-wd-total`, 맨 앞에
    켜졌다는 줄(`flow_view.asked_on`)과 보내기 전 묶음(`flow_view.unsent_box`).
    칩만으로 0건이거나 내 요청을 못 읽었으면 `flow_view.asked_line` 이 선다.

    끝의 `<template data-mv-order>` 는 지금 거르기의 ⋯ 차례 항목(`order_items`)이다 — ⋯ 는 뿌리 밖 도구줄에 있어 조각으로 안 갈린다. 칩을 켜고 끄면 고를
    차례가 바뀌니 `web/madelist.js` 가 갈아 낀 뒤 이것을 ⋯ 로 옮긴다."""
    import repos
    q, chip = p["q"], got.get("asked")
    rows = got["rows"]
    repo, sc = got.get("repo"), ui.shown_scope()
    lead = ""
    # 머리 글의 수는 거르기와 상관없는 「안 정함」 전체다 — 상태·리포트·날짜로 거른 일부 목록에는 어긋남 절(`fetch`)처럼 세우지 않는다(이슈 #20332)
    if sc == "" and repo and not (q or p["st"] or p["report"] or p["from"] or p["asked"]) \
            and any(flow_view.repo_mark(r, repo, sc).get("_repo_pick") == "sort" for r in rows):
        lead = flow_view.sort_lead(repo["unpicked"])
    if rows:
        last = {"done": "마지막 처리", SENT: "보낸 때"}.get(p["order"], "끝난 때")
        body = ('<div class="mv-tbl" data-mv-tbl><div class="mv-th" aria-hidden="true"><span></span>'
                '<span class="mv-no">번호</span><span>제목</span><span>상태</span><span class="mv-rp">리포트</span>'
                f'<span class="mv-dt">{last}</span></div>'
                f'<div class="mv-rows" data-mv-rows>{rows_html(rows, got["days"], today, got.get("dayev"), got.get("repo"), sent=p["order"] == SENT)}</div></div>'
                + more_html(p, got))
    elif chip is not None and (not chip.ok or not (q or p["st"] or p["report"] or p["from"])):
        body = flow_view.asked_line(chip, href(p, asked=False))
    elif sc == repos.NO_REPO and repo and not (q or p["st"] or p["report"] or p["from"]):
        body = flow_view.scope_empty(sc, repo["unpicked"], token, repo["sug_none"])
    elif not (q or p["st"] or p["report"] or p["from"] or p["asked"]):
        body = f'<p class="empty">{"아직 이슈가 없다" if sc is None else "보는 저장소에 이슈가 없다"}</p>'      # 푼 것이 없으니 「필터 지우기」도 없다(이슈 #20619)
    else:
        # 다음 동작은 상태·리포트·날짜와 「내 요청」 칩을 모두 푸는 것 하나다(이슈 #20609) — 글이 걸렸으면 0건 줄이 맡는다
        body = "" if q else ('<p class="empty">이 필터에 맞는 이슈가 없다</p>' + ui.empty_act(
            ui.next_link("filter_list_off", "필터 지우기", href(p, st="", report=False, asked=False, **{"from": ""}))))
    if got.get("mis_rows") and sc == "":
        body += _mis_section(got["mis_rows"], repo, today)
    # data-wd-total — 이 글(`data-q`)로 센 전체 수(판단 45, 머리 줄 수와 같다). 거르기 칸 「이슈 n건」이 서버 수를 쓴다
    # data-works·일 상태 한 줄(이슈 #20134 판단 46·56) — 이 쪽에 선 행의 일만(「목록에 k건」은 이 쪽 행 수다)
    works_attr, wline = flow_view.work_filter(q, [r.get("work") for r in rows], lambda: got["works"])
    # 목록 끝 층(이슈 #20525·#20645) — 쪽에 선 행은 뺀다. 본문·일부 낱말 층의 행은 수에 안 들고, 층만 선 0건은 0건 줄이 안 선다. 제목 층은
    # 느슨하게 맞은 이슈만이다(규칙 그대로 맞은 이슈는 표가 다음 쪽까지 싣는다)
    xb, near, shown = got.get("body"), got.get("near"), {r["id"] for r in rows}
    layer = (flow_view.near_section(near, q, shown=shown, made=True) + flow_view.body_section(xb, shown=shown)
             + flow_view.part_section(near, shown=shown)) if q else ""
    total = f' data-wd-total="{int(got["total"])}"' if (q or chip is not None) and (chip is None or chip.ok) else ""
    return (f'<div class="mv" data-pane="made"' + (f' data-q="{ui.esc(q)}"' + flow_view.near_attr(near) if q else "") + total + flow_view.asked_attr(chip)
            + works_attr + f' data-mv-src="{ui.esc(ui.addr(ROWS_PATH))}" data-at="{ui.esc(_stamp())}" data-sel="{ui.esc(p["sel"])}">'
            + (flow_view.asked_on(chip, href(p, asked=False)) if rows or q else "")
            + flow_view.unsent_box(token, q, chip) + flow_view.jump_card(q) + flow_view.wline_html(q, wline) + filters_html(p, got["chips"], today) + order_line(p) + head_html(p, got["total"]) + lead + body
            + layer + flow_view.guide(q, nomatch=bool(q) and not rows and not layer and (chip is None or chip.ok), wline=None,
                                      note=flow_view.BODY_OFF if q and xb is not None and xb.state == "off" else "")
            + f'<template data-mv-order>{flow_view.menu_links(order_items(p))}</template></div>')


def render_rows(qs, *, today=None):
    """`GET /issues/made/rows` — `offset` 0 이면 몸통 뿌리째, 아니면 덧붙일 덩이 `[data-mv-chunk]`(행 + 다음 줄).
    `upto` 가 오면 `offset` 부터 그 자리까지 한 번에 담은 몸통 뿌리다 — 행 하나를 바꾼 뒤 「다음 100건」으로 편 만큼을 그대로 다시 받는다(이슈 #20619).
    (상태 코드, html). 조회 실패는 200 이 아니다 — 화면은 옛 목록을 두고 「못 받음」 줄을 세운다(판단 33)."""
    p = params(qs)
    upto = (qs.get("upto") or [""])[0]
    p["upto"] = int(upto) if _NUM.fullmatch(upto) else 0
    today = today or tracker.today_str()
    try:
        got = fetch(p, today=today)
    except Exception as e:  # noqa: BLE001 — 실패는 화면의 「못 받음」 몫이다
        return 500, ui.esc(str(e) or e.__class__.__name__)
    if p["upto"] or not p["offset"]:
        import auth                  # 늦은 import — 빈 상태의 누름용 토큰(조각도 쪽과 같은 토큰을 낸다)
        return 200, pane(p, got, today, auth.page_token())
    if got["asked"] is not None and not got["asked"].ok:
        return 500, ui.esc(flow_view.ASKED_OFF)      # 덧붙일 덩이가 빈 채 「끝」으로 읽히지 않게 — 화면은 「못 받음」 줄을 세운다
    return 200, (f'<div data-mv-chunk>{rows_html(got["rows"], got["days"], today, got.get("dayev"), got.get("repo"), sent=p["order"] == SENT)}'
                 f'{more_html(p, got)}</div>')


# ── 가벼운 판(판단 18·20·42, r1 점검 문항 8) ─────────────────────────────────────

PEEK_PATH = "peek"                        # `/issues/<id>/peek` 의 동작 칸


def _line(path, icon, text, tm="", plain=True):
    """판의 한 줄 링크(콘솔 안 경로 `path`, 접두는 여기서) — 아이콘 · 글(한 줄 줄임) · 오른쪽 작은 글(시각·「답하기」). plain 이
    아니면 강조색 줄(「모두」 줄)."""
    return (f'<a class="pk-line{"" if plain else " pk-acc"}" href="{ui.esc(ui.url(path))}">{ui.icon(icon)}'
            f'<span class="pk-lt">{ui.esc(text)}</span>' + (f'<span class="pk-tm">{ui.esc(tm)}</span>' if tm else "")
            + "</a>")


def reports_block(iid, reports, count, state, end_kind, today):
    """리포트 덩이(판단 19·20) — 가벼운 판과 차례별 패널(`flow_view.render_panel`, 상태 글 아래)이 같이 쓴다.
    최근 셋 「아이콘 · 제목 · 시각」, 넷 이상이면 「리포트 n개 모두 — 이슈 상세」(상세의 리포트 카드 `#docs`), 리포트 없이 끝났으면
    「리포트 없이 끝났다 — 끝난 까닭 「…」」 한 줄. 리포트도 없고 끝나지도 않았으면 빈 글."""
    iid = int(iid)
    if count:
        lines = "".join(_line(f'/issues/{iid}/report/{int(r["id"])}', "description", r["title"],
                              when(r.get("created"), today)) for r in reports)
        if count > len(reports):
            lines += _line(f"/issues/{iid}#docs", "format_list_bulleted", f"리포트 {int(count):,}개 모두 — 이슈 상세",
                           plain=False)
        return f'<div class="pk-rb"><h3 class="pk-sh">리포트 <span class="pk-c">{int(count):,}</span></h3>{lines}</div>'
    if state != "done":
        return ""
    why = f" — 끝난 까닭 「{end_kind}」" if end_kind else ""
    return f'<div class="pk-rb"><h3 class="pk-sh">리포트</h3><p class="pk-note">{ui.esc("리포트 없이 끝났다" + why)}</p></div>'


def _peek_status(d, today):
    """판 머리 둘째 줄 — 「진행 · 밀어 둔 결정 1 · 결정 답 기다림 1 · 12-03 10:30 시작 · 12-01 09:00 만듦」(판단 18·42)."""
    word, _ic, cls = state_of(d)
    parts = [f'<b class="{cls}">{ui.esc(word)}</b>']
    held = sum(1 for x in d["decisions"] if x["deferred"])
    wait = len(d["decisions"]) - held
    if held:
        parts.append(f'<b class="mv-mut">밀어 둔 결정 {held}</b>')
    if wait:
        parts.append(f'<b class="mv-wrn">결정 답 기다림 {wait}</b>')
    end = d.get("end_kind") or ""
    if d["st"] in ("done", "pend") and d.get("done_at"):
        parts.append(ui.esc(when(d["done_at"], today) + (" 닫힘" if d["st"] == "pend" else " 끝남") + ("" if end in _END_QUIET else " · " + end)))
    elif d["st"] == "doing" and d.get("started_at"):
        parts.append(ui.esc(when(d["started_at"], today) + " 시작"))
    elif d["st"] == "arch" and d.get("archived_until"):
        parts.append(ui.esc(recheck.park_tail(d, today[:10])))       # 이슈 #20147 — 그날 일어날 일
    elif d["st"] == "open" and (rc := recheck.due(d, today[:10])):
        parts.append(ui.esc(recheck.row_text(rc)))
    if d.get("created"):
        parts.append(ui.esc(when(d["created"], today) + " 만듦"))
    return " · ".join(parts)


def _peek_head(iid, icon_html, title_html, t2):
    """판 머리 — 상태 아이콘 · 「#번호 제목」/둘째 줄 · 단추 자리(`data-pk-navs` — 꺾쇠·닫기는 `web/made.js` 가 지금 거른 목록
    차례로 채운다. 데스크톱은 이전·다음 꺾쇠와 닫기, 시트는 닫기)."""
    return (f'<div class="pk-h">{icon_html}<div class="pk-hx"><h2 class="pk-t"><span class="pk-no">#{int(iid)}</span> {title_html}</h2>'
            f'<div class="pk-t2">{t2}</div></div><div class="pk-navs" data-pk-navs></div></div>')


def peek_html(d, today):
    """가벼운 판 한 장 — 뿌리 `.pk[data-pk=<번호>]`. 머리(상태 줄), 결정 덩이(줄마다 `snooze`/`contact_support` · 제목 ·
    「밀어 둠 · 답하기」, 상세의 결정 `#idec`), 리포트 덩이(`reports_block`), 이슈 덩이(대화 보기 · 이슈 열기 · 앞 이슈)."""
    iid = int(d["id"])
    word, icon, cls = state_of(d)
    body = ""
    if d["decisions"]:
        dec = f"/issues/{iid}#idec"
        if d.get("ask"):                # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 3 정한 것 10)
            import askcard              # 늦은 import — `issues` 와 같다
            dec = askcard.card_loc(iid)
        body += f'<h3 class="pk-sh">결정 <span class="pk-c">{len(d["decisions"])}</span></h3>' + "".join(
            _line(dec, "snooze" if x["deferred"] else "contact_support", x["title"],
                  "밀어 둠 · 답하기" if x["deferred"] else "답하기") for x in d["decisions"])
    body += reports_block(iid, d["reports"], d["report_count"], d["state"], d.get("end_kind") or "", today)
    body += ('<h3 class="pk-sh">이슈</h3>' + _line(f"/issues/{iid}/talk", "forum", "대화 보기")
             + _line(f"/issues/{iid}{_info_mark()}", "article", "이슈 열기"))
    par = d.get("parent")
    if par:
        body += _line(f'/issues/{int(par["id"])}', "article", f'앞 이슈 #{int(par["id"])} {par["title"]}')
    return (f'<div class="pk" data-pk="{iid}" data-title="{ui.esc(d["title"])}">'
            + _peek_head(iid, f'<span class="mv-ic {cls}"{ui.tip(word)}>{ui.icon(icon, spin=False)}</span>', ui.esc(d["title"]),
                         _peek_status(d, today))
            + f'<div class="pk-b">{body}</div></div>')


def render_peek(iid, *, today=None):
    """`GET /issues/<id>/peek` — (상태 코드, html). 없는 이슈는 404 에 같은 뿌리의 한 줄, 조회 실패는 500 글(화면은 판 자리에
    「받지 못했다」 줄을 세운다). 캐시 없음."""
    import issues                # 늦은 import — `fetch` 와 같다
    today = today or tracker.today_str()
    try:
        conn = tracker.connect()
        try:
            d = tracker.peek(conn, iid, today=today)
            if d:
                d["ask"] = tracker.is_ask(conn, iid)
            turn = issues.reserved_turns(conn, iid=int(iid)).get(int(iid)) if d else None
            if turn:
                d.update(st="resv", word=turn["word"])
            elif d and d["st"] == "done" and workspan.pending_word(conn, int(iid)):
                d["st"] = "pend"      # 이슈 한 건 — 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134 판단 44·50)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 판 하나만 접는다(목록은 산다)
        return 500, ui.esc(str(e) or e.__class__.__name__)
    if d is None:
        return 404, (f'<div class="pk" data-pk="{int(iid)}" data-missing>'
                     + _peek_head(iid, "", "", "없는 이슈")
                     + f'<div class="pk-b"><p class="pk-note">#{int(iid)} 를 찾지 못했다 — 지워졌거나 번호가 틀렸다</p></div></div>')
    return 200, peek_html(d, today)


def order_items(p):
    """⋯ 맨 앞 차례 항목(판단 11, #2348 판단 79) — 번호 차례 뒤집기 옆에 「처리된 순으로」, 처리된 순에서는 「만든 순으로」.
    처리된 순과 만든 순 사이를 옮길 때는 `from` 을 뺀다(만든 날과 처리 날은 다른 날이다). 번호 차례 둘 사이에서는 둔다.
    「내 요청」 칩이 켜진 동안(이슈 #20525 판 2)은 보낸 순이 기본이라 다른 차례에서 「보낸 순으로」(`order` 를 뺀 주소)가 맨 앞에 서고, 보낸 순에서는
    번호 차례 둘과 처리된 순이 선다(보낸 날도 다른 날이라 `from` 을 뺀다)."""
    if p["order"] == SENT:
        return [("만든 순을 최신 번호부터", href(p, order="desc", **{"from": ""})), ("만든 순을 오래된 번호부터", href(p, order="asc", **{"from": ""})),
                ("처리된 순으로", href(p, order="done", **{"from": ""}))]
    back = [("보낸 순으로", href(p, order=SENT, **{"from": ""}))] if p["asked"] else []
    if p["order"] == "done":
        return back + [("만든 순으로", href(p, order="desc", **{"from": ""}))]
    flip = (("만든 순을 최신 번호부터", href(p, order="desc")) if p["order"] == "asc"
            else ("만든 순을 오래된 번호부터", href(p, order="asc")))
    return back + [flip, ("처리된 순으로", href(p, order="done", **{"from": ""}))]


def render_page(qs, *, today=None, token=""):
    """`GET /issues?view=made` — 도구줄(⋯ 차례 바꾸기, 제목 줄 탭은 「만든 순」) 아래 몸통. 첫 100건을 서버가 그린다(문항 3).
    `token` 은 새 이슈 판(이슈 #2344 판 3) 폼의 쓰기 토큰 — 판은 도구줄 바로 뒤에 선다."""
    import newissue              # 늦은 import — newissue 가 issues 를 싣는다
    p = params(qs)
    today = today or tracker.today_str()
    def bar(unpicked=""):
        return flow_view.toolbar(VIEW, p["q"], p["asked"], menu_extra=order_items(p), unpicked=unpicked)
    tools = flow_view.toolbar_js(VIEW) + newissue.block(token, "/issues?view=made")
    # 제목 줄 탭(이슈 #20619) — 「만든 순」이 켜진다. 이 쪽은 흐름 행을 세지 않아 「내가 할 일」의 「오늘 n」도 없다
    tabs = flow_view.tabs_html({}, flow_view.MADE_TAB, q=p["q"], asked=p["asked"])
    head = flow_view.stage_head(flow_view.MADE_TAB, p["asked"], p["q"])
    try:
        got = fetch(p, today=today)
    except Exception as e:  # noqa: BLE001 — 목록을 못 만들면 경고 하나(차례별과 같은 관용)
        return ui.page(flow_view.TITLE, tools + ui.alert("만든 순 목록을 만들 수 없다", str(e) or e.__class__.__name__,
                                                       "작업 탭은 그대로 열린다"), active="/issues", head_tabs=tabs, head=head, head_bar=bar(),
                       acts=(acts := flow_view.view_acts(VIEW, p["q"], p["asked"])), act_on=flow_view.view_on(VIEW, acts))
    # 목록과 가벼운 판(판단 18·36) — 판 자리(`aside[data-mv-side]`)는 몸통 뿌리 밖 형제다: 거르기 칸의 서버 맞춤(`_mvRefresh`)이
    # 뿌리째 갈아 끼워도 판은 남는다. 처음엔 숨어 목록이 폭 전부를 쓰고, 1180px 이상에서 행을 고르면 400px 로 선다(`web/made.js`)
    body = (flow_view._sink_band(team=True) + tools
            + flow_view.asked_css() + f'<div class="mv-cols" data-mv-cols>{pane(p, got, today, token)}'
              '<aside class="mv-side" data-mv-side hidden tabindex="-1" aria-label="고른 이슈"></aside></div>'
            + f"<script>{ui.MADELIST_JS}</script><script>{ui.FILTERBOX_JS}</script><script>{ui.ISSUEFIND_JS}</script><script>{ui.MADE_JS}</script>"
            + f"<script>{ui.TALKSCHED_JS}</script>"      # 보내기 전 묶음의 「보내는 때」 — 묶음이 조각으로 나중에 온다(이슈 #20525 판 2)
            + f"<script>{ui.RESV_JS}</script><script>{ui.RECHECK_JS}</script>"      # 행 메뉴의 「다시 챙길 날」 창
            + flow_view.panel_scripts()
            + rowacts.template(token, "/issues?view=made") + f"<script>{ui.ROWACTS_JS}</script>")      # 「안 정함」 정리 칸의 고르는 판(이슈 #20179 판 5 작업 3)
    # 폰 떠 있는 메뉴 「이 화면」 — 보기 셋과 ⋯ 「더 보기」(이슈 #20111 판 4 결정 48)
    # ⋯ 의 「안 정함 n · 어긋남 m」 — 차례별과 같은 링크다(이 보기는 갱신 조각이 없어 쪽을 열 때의 수다)
    repo = got.get("repo")
    return ui.page(flow_view.TITLE, body, active="/issues", acts=(acts := flow_view.view_acts(VIEW, p["q"], p["asked"])), act_on=flow_view.view_on(VIEW, acts),
                   head_tabs=tabs, head=head,
                   head_bar=bar(flow_view.unpicked_link(ui.shown_scope(), repo["unpicked"], token, len(repo["mis_ids"])) if repo else ""))


def _info_mark():
    """정보를 고른 링크의 표지(`talkview.INFO_MARK`, 이슈 #20090) — 산 세션 이슈의 정보 면이 대화로 넘기지 않는다.
    talkview 가 이 모듈을 싣는 쪽이라 늦게 읽는다."""
    import talkview
    return talkview.INFO_MARK
