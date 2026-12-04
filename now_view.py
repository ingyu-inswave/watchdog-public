"""첫 화면 「지금」 그림(이슈 #1214, spec 1213 §3.1·§3.6, 시안 ①·②).

쪽(`render_page`)은 골격만 그린다(#2349 Task 8) — `.nw-pg` 한 단에 위에서 아래로 손댈 것 자리(`/now/next`, `now_list`) ·
방금 처리 자리 · 돌고 있음 자리(`/now/cards`) · 오늘 끝남 자리(`/now/done`) · 머지·push 절 · 새로 맡기기 자리(`/delegate/card`)
· 할 일 입력. 행은 모두 공용 행 → 판 부품(`rowpanel`)이다. 조각은 세션 목록 캐시를 읽어 첫 기동에도 쪽이 막히지 않는다.
세션 상태를 아직 못 모았으면 「모으는 중」 한 줄과 `data-refetch`(4·8·16·32초 백오프, `web/frag.js`)로 선다. 자동 갱신은
없다 — 할 일 입력이 날아가면 안 된다(`ui.page` 규칙, 계획 D16). 새로고침 단추·폰 당기기는 세 조각만 다시 받는다(`web/now.js`·
`web/next.js`).

옛 「답 기다림」·「멈춤」 카드는 다음 할 일 카드의 갈래로 옮겼다(이슈 #1327 결정 3·4) — 멈춤 행의 그림 조각
(`_stall_meta`·`_stall_secondary`·`_form`)은 `next_view` 가 그대로 빌린다.

판정은 `now_model`(그 아래 `flow`)이 했다. 여기는 그리기만 한다. 아이콘 이름은 `ui.icon("이름")` 글자 그대로 써야
`icon_scan` 이 줍는다(사전·변수로 넘기면 폰트에서 빠진다)."""
import datetime as _dt
import urllib.parse

import flow_view
import issues
import notify
import now_model
import rowpanel
import sessionlist as sl
import tracker
import ui

CARDS_PATH = "/now/cards"
NEXT_PATH = "/now/next"         # 다음 할 일 조각(이슈 #1327) — `next_view.PATH` 와 같은 값(그 모듈을 부르지 않으려 글자로 둔다)
TITLE = "지금"
CHAIN_FULL_MAX = 5          # 다음 판이 이보다 많으면 첫 판·끝 판만 이름, 가운데는 번호(계획 D6)
_TITLE_CUT = 24             # 사슬 줄 판 이름 앞 글자 수
_FREE_NAMES = 6             # 이슈 없는 세션 이름을 이만큼만 잇고 나머지는 「외 K」


# ── 「끝나면 →」 사슬 줄 ──────────────────────────────────────────────────────

def chain_html(pans):
    """다음 판 목록 → 데스크톱 사슬 줄(`.nw-chain`) + 폰 한 줄(`.nw-next`). 빈 목록이면 빈 글.
    꼬리는 첫 다음 판이 `wait:merge` 면 「머지되면 자동 이어 실행」, 기계가 이어 띄우는 판(`follow`)이면 「닫히면 자동
    이어 실행」·「push 뒤 자동 이어 실행」, 아니면 「사람이 띄워야 함」(`_tail`)."""
    if not pans:
        return ""
    full = len(pans) <= CHAIN_FULL_MAX
    spans = []
    for i, p in enumerate(pans):
        named = full or i in (0, len(pans) - 1)
        text = f'#{p["id"]} {(p.get("title") or "")[:_TITLE_CUT]}' if named else f'#{p["id"]}'
        spans.append(f'<span class="s">{ui.esc(text)}</span>')
    tail = _tail(pans[0]) + _launch_tail(pans[0])
    if len(pans) == 1:
        tail += " · 마지막 판"
    return (f'<div class="nw-chain">끝나면 → {" → ".join(spans)} · {ui.esc(tail)}</div>'
            f'<div class="nw-next">{ui.esc(chain_short(pans))}</div>')


def chain_short(pans):
    """사슬 짧은 꼴 글(판단 77) — 「다음 #N 외 n판 · 자동|사람」. 빈 목록이면 빈 글. 돌고 있음 행 꼬리가 쓴다."""
    if not pans:
        return ""
    auto = bool(pans[0].get("auto") or pans[0].get("follow"))
    more = f" 외 {len(pans) - 1}판" if len(pans) > 1 else ""
    return f'다음 #{pans[0]["id"]}{more} · {"자동" if auto else "사람"}'


_FOLLOW_TAIL = {"close": "닫히면 자동 이어 실행", "push": "push 뒤 자동 이어 실행"}


def _tail(pan, merged=False):
    """다음 판이 어떻게 뜨나 — `next_pans` 의 `auto`(wait:merge)·`follow` 로 가른다. 머지 뒤면 머지 갈래는 「자동 이어 실행」."""
    if pan.get("auto"):
        return "자동 이어 실행" if merged else "머지되면 자동 이어 실행"
    return _FOLLOW_TAIL.get(pan.get("follow") or "", "사람이 띄워야 함")


def _launch_tail(pan):
    """다음 판에 정해 둔 발사 옵션의 꼬리(이슈 #1400) — ` · opus·high`, 없으면 ''(종전 글자 그대로)."""
    return f' · {pan["launch"]}' if pan.get("launch") else ""


NEXT_TITLE_CUT = 28         # 머지 띠 「끝나면」 줄의 판 이름 앞 글자 수(시안 band.js)


def next_line(pans, *, merged=False, auto_hm=""):
    """머지 띠의 「끝나면」 한 줄(이슈 #1328 결정 12) — `chain_html` 과 같은 재료(`next_pans`)를 글리프 없이 낱말로 쓴다.
    머지 전: 「끝나면 #N 제목 · 머지되면 자동 이어 실행 / 사람이 띄워야 함 · 외 n판」, 없으면 「끝나면 이어지는 판 없음」.
    머지 뒤: 「다음 판 #N 제목 · 자동으로 떴다 HH:MM / 사람이 띄워야 함 · 외 n판」, 없으면 「다음 판 없음」.
    머지 뒤에는 `wait:merge` 꼬리표가 지워져 `auto` 로 못 가리므로 부르는 쪽이 「[머지 재개]」 기록 시각(`auto_hm`)을 준다."""
    if not pans:
        return f'<p class="mp-next">{"다음 판 없음" if merged else "끝나면 이어지는 판 없음"}</p>'
    p = pans[0]
    title = p.get("title") or ""
    if len(title) > NEXT_TITLE_CUT:
        title = title[:NEXT_TITLE_CUT] + "…"
    link = (f'<a href="{ui.addr("/issues/%d" % int(p["id"]))}"><b>#{int(p["id"])}</b> {ui.esc(title)}</a>')
    more = f" · 외 {len(pans) - 1}판" if len(pans) > 1 else ""
    if merged:
        if auto_hm:
            tail = f'자동으로 떴다 <span class="num">{ui.esc(auto_hm)}</span>'
        else:
            tail = _tail(p, merged=True)
        return f'<p class="mp-next">다음 판 {link} · {tail}{ui.esc(_launch_tail(p))}{more}</p>'
    tail = _tail(p)
    return f'<p class="mp-next">끝나면 {link} · {tail}{ui.esc(_launch_tail(p))}{more}</p>'


# ── 행 조각 ────────────────────────────────────────────────────────────────

def _stall_age(m):
    if m is None:
        return "멈춘 시각 모름"
    if m >= 1440:
        return f"{m // 1440}일째 멈춤"
    h, mi = divmod(m, 60)
    if h and mi:
        return f"{h}시간 {mi}분째 멈춤"
    return f"{h}시간째 멈춤" if h else f"{mi}분째 멈춤"


def _stall_meta(r):
    m = r.get("stall_min")
    age = ui.esc(_stall_age(m))
    if m is not None and m >= now_model.STALL_RED_DAYS * 1440:
        age = f'<b class="bad">{age}</b>'
    if r.get("stall_src") == "issue":
        head = "세션 기록 없음"
    else:
        d = sl.kst(r.get("stall_at"))
        head = f"마지막 세션 {d.strftime('%m-%d %H:%M')}" if d is not None else "마지막 세션 시각 모름"
    return f"{_nb(ui.esc(head))} · {_nb(age)}"


def _nb(html):
    """짧은 메타 낱말(「N일째 멈춤」·시각)이 폰에서 낱말 가운데서 꺾이지 않게 한 덩이로 묶는다(눈 확인 라운드 1)."""
    return f'<span class="nw-nb">{html}</span>'


def _form(action, token, fields, label, ic_html, *, cls, attrs="", sw=""):
    """sw: 밀기가 실행할 동작 이름(`data-sw`, 이슈 #1229) — 행의 `data-swipe-l|r` 가 가리키는 폼에만 단다."""
    sw_attr = f' data-sw="{sw}"' if sw else ""
    return (f'<form class="nw-f" action="{ui.addr(action)}" method="post"{sw_attr}>' + ui.hidden("token", token)
            + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<button type="submit" class="{cls}"{attrs}>{ic_html} {ui.esc(label)}</button></form>')


def _stall_secondary(r, token):
    """멈춤 행의 보조 동작 [(라벨, 아이콘 html, 주소, 필드, 툴팁)] — 끊긴 회차는 보관, 그 밖은 대기로, 정상 종료는 닫기 더."""
    iid = r["iid"]
    if r.get("stall") == "cut":
        tip = f"{tracker.ARCHIVE_DEFAULT_DAYS}일 뒤 목록에 돌아온다"
        return [("보관", ui.icon("inventory_2"), f"/issues/{iid}/archive",
                 (("until", issues._archive_default()), ("back", "/")), tip)]
    out = [("대기로", ui.icon("pause"), f"/issues/{iid}/state", (("state", "open"), ("back", "/")),
            "진행을 내리고 대기로 둔다")]
    if r.get("stall") == "next":
        out.append(("닫기", ui.icon("check"), f"/issues/{iid}/state", (("state", "done"), ("back", "/")),
                    "회차가 정상으로 끝났다 — 이슈를 완료로 닫는다"))
    return out


def _talk_href(r):
    # 대화는 그 이슈 대화 면(이슈 #2245) — bg 를 알면 그 회차 자리(`#s-<bg8>`)로 간다
    if r.get("iid") is not None:
        bg8 = (r.get("bg8") or "")[:8]
        return f'/issues/{r["iid"]}/talk' + (f'#s-{urllib.parse.quote(bg8, safe="")}' if bg8 else "")
    return "/sessions?s=" + ui.esc(r.get("bg8") or "")


def _run_menu_action(r, token, ttyd_base):
    """돌고 있음 행의 흐름 동작(대개 「터미널」)을 판 줄 하나로. 터미널 주소가 없으면 판의 「이슈 열기」가 같은 자리라 빈
    글이다. 그 밖 동작은 흐름 그림을 그대로 싣되 `data-nav-main` 은 뗀다."""
    a = r.get("action") or {}
    if a.get("kind") in ("terminal", "reply"):
        href = issues.resume_href(ttyd_base, a.get("bg") or "")
        if not href:
            return ""
        return (f'<a class="mi" href="{ui.addr(ui.esc(href))}" target="_blank" rel="noopener">'
                f'{ui.icon("terminal")} {ui.esc(a.get("label") or "터미널")}</a>')
    if not a:
        return ""
    return flow_view.action(r, token=token, ttyd_base=ttyd_base, compact=False).replace(" data-nav-main", "")


def _line(href, icon_html, label):
    """판 줄 링크 하나 — 콘솔 안 경로면 `ui.addr` 가 접두를 붙인다."""
    return f'<a class="mi" href="{ui.addr(href)}">{icon_html} {ui.esc(label)}</a>'


def _run_title(r):
    if r.get("iid") is None:
        return ui.esc(r.get("title") or r.get("bg8") or "")
    text = r.get("title") or ""
    # 폰은 제목을 한 줄로 자른다 — 전체 제목은 title 에 둔다(눈 확인 라운드 1)
    return (f'<span title="{ui.esc("#%d %s" % (int(r["iid"]), text))}"><span class="num rp-dim">#{int(r["iid"])}</span> '
            f'{ui.esc(text)}</span>')


def _run_tail(r):
    """「세션 돎 · 회차 · 상태 한 마디 · 사슬 짧은 꼴」(판단 23·77)."""
    parts = ['<span class="nw-k st-ok">세션 돎</span>']
    if r.get("n") is not None:
        rnd = f'{r["n"]}회차'
        if (r.get("gen") or 1) > 1:
            rnd += f'·{r["gen"]}세대'
        parts.append(ui.esc(rnd))
    if r.get("sstatus"):
        parts.append(ui.esc(r["sstatus"]))
    short = chain_short(r.get("next") or [])
    if short:
        parts.append(f'<span class="nw-next">{ui.esc(short)}</span>')
    return " · ".join(parts)


def _run_row(r, token, ttyd_base):
    """돌고 있음 행 하나 — 공용 두 줄 행(`rowpanel.row`). 판 줄 대화 보기 · 터미널 · 이슈 열기, 판 덧줄은 사슬 긴 꼴."""
    lines = _line(_talk_href(r), ui.icon("forum"), "대화 보기") + _run_menu_action(r, token, ttyd_base)
    if r.get("iid") is not None:
        lines += _line(f'/issues/{int(r["iid"])}', ui.icon("article"), "이슈 열기")
    nxt = r.get("next") or []
    attrs = f' data-next="{int(nxt[0]["id"])}"' if nxt else ""
    if r.get("iid") is not None:
        # 폰에서 밀면 왼쪽 대화·오른쪽 정보(이슈 #2376) — 「이슈」 진행 중 행과 같은 표식
        attrs = f' data-iid="{int(r["iid"])}"' + attrs + flow_view.swipe_go_attrs(r["iid"], _talk_href(r))
    key = f'run-{int(r["iid"])}' if r.get("iid") is not None else f'run-bg-{r.get("bg8") or ""}'
    info = chain_html(nxt).split('<div class="nw-next">')[0]
    return rowpanel.row(key=key, icon="", icon_html=f'<span class="nw-ic st-ok">{ui.icon("progress_activity")}</span>',
                        title_html=_run_title(r), tail_html=_run_tail(r), acts_html=rowpanel.acts(lines, ""),
                        info_html=info, attrs=attrs)


def _free_row(free):
    """이슈 없는 세션 한 줄 행 — 「이슈 없는 세션 n — 이름 · … 외 k」, 판 줄은 세션마다 세션 목록 자리."""
    if not free:
        return ""
    names = [(r.get("title") or r.get("bg8") or "")[:_TITLE_CUT] for r in free]
    shown = " · ".join(names[:_FREE_NAMES])
    more = f" 외 {len(names) - _FREE_NAMES}" if len(names) > _FREE_NAMES else ""
    lines = "".join(_line("/sessions?s=" + urllib.parse.quote(r.get("bg8") or "", safe=""), ui.icon("forum"), n)
                    for r, n in zip(free, names))
    return rowpanel.row1(key="run-free", icon_html=f'<span class="nw-ic st-ok">{ui.icon("progress_activity")}</span>',
                         title_html=ui.esc(f"이슈 없는 세션 {len(free)} — {shown}{more}"),
                         acts_html=rowpanel.acts(lines, ""))


def _sect(head_html, body, *, extra=""):
    return f'<section class="nw-sect"{extra}><div class="nw-head"><h2>{head_html}</h2></div>{body}</section>'


def render_cards(m, *, token, ttyd_base=""):
    """돌고 있음 조각 — 뿌리 `<div class="nw-c">` 안에 절 하나(#2349 Task 7). 0건이어도 「도는 세션이 없다」와 맡길 거리
    고르기 줄로 남는다(빈칸 13). 답 기다림·멈춤은 손댈 것(`/now/next`)의 갈래다. 세션 상태가 `pending` 이면 행 대신 한 줄 +
    `data-refetch`."""
    sess = m.get("sess") or "ok"
    refetch = f' data-refetch="{ui.addr(CARDS_PATH)}"' if sess == "pending" else ""
    body = m.get("note") or ""
    head = "돌고 있음"
    if sess == "pending":
        body += '<p class="nw-wait meta">세션 상태를 모으는 중 — 몇 초 뒤 채워진다</p>'
    elif sess == "ok":
        run, free = m.get("run") or [], m.get("free") or []
        head += f' <span class="nw-cnt">{len(run) + len(free)}</span>'
        rows = "".join(_run_row(r, token, ttyd_base) for r in run) + _free_row(free)
        body += rows or ('<p class="nw-empty">도는 세션이 없다</p>'
                         f'<a class="nw-link" href="{ui.addr("/delegate")}">{ui.icon("outbox")} 맡길 거리 고르기</a>')
    return f'<div class="nw-c" data-src="{ui.addr(CARDS_PATH)}"{refetch}>{_sect(head, body)}</div>'


# ── 오늘 끝남(#2349 Task 7, 판단 7·문항 18~21) ───────────────────────────────────

DONE_PATH = "/now/done"
DONE_SHOW = 5               # 처음 보이는 행 — 그 뒤는 `hidden`(손댈 것 이슈를 빼고 앞에서 다섯, `web/now.js` `nwDone`)
DONE_MORE = "/issues?view=made&order=done"   # 「오늘 처리 전부」 — 만든 순 「처리된 순」(#2348 판단 28·79 — 글자는 그대로, 가는 곳만)
_DONE_WORD = {"close": "닫힘", "merge": "머지", "report": "리포트"}


def _done_icon(kind):
    if kind == "report":
        return f'<span class="nw-ic st-acc">{ui.icon("description")}</span>', "acc"
    if kind == "merge":
        return f'<span class="nw-ic st-ok">{ui.icon("account_tree")}</span>', "ok"
    return f'<span class="nw-ic st-ok">{ui.icon("check_circle")}</span>', "ok"


def _done_row(g, titles, reports, hidden):
    iid = int(g["issue_id"])
    ic, st = _done_icon(g.get("last"))
    words = " · ".join(_DONE_WORD.get(k, k) for k in g.get("kinds") or ())
    hm = (g.get("at") or "")[11:16]
    if iid in titles:
        name = f'<span class="num rp-dim">#{iid}</span> {ui.esc(titles[iid] or "")}'
        lines = ""
        if reports.get(iid) is not None:
            lines += _line(f'/issues/{iid}/report/{int(reports[iid])}', ui.icon("description"), "리포트 열기")
        lines += _line(f"/issues/{iid}", ui.icon("article"), "이슈 열기")
    else:
        name, lines = f'<span class="num rp-dim">#{iid}(삭제됨)</span>', ""     # 지운 이슈는 링크 없이(`recent._name`)
    attrs = f' data-iid="{iid}"' + (" hidden" if hidden else "")
    return rowpanel.row1(key=f"done-{iid}", icon_html=ic,
                         title_html=f'<span class="nw-k st-{st}">{ui.esc(words)}</span> {name}',
                         side_html=f'<span class="num">{ui.esc(hm)}</span>', acts_html=rowpanel.acts(lines, ""),
                         attrs=attrs)


def render_done(groups, counts, titles, reports, *, more_href=DONE_MORE):
    """오늘 끝남 절 — 뿌리 `div.nw-done`. `groups` 는 `recent.today_done`, `counts` 는 `recent.today_counts`, `titles` 는
    `recent._titles`(없는 id = 삭제됨), `reports` 는 `{이슈 id: 최신 리포트 id}`. 다섯째 뒤 행은 숨기고 끝 줄에 오늘 처리 전부
    링크(수는 접기 전 사건 수)."""
    rows = "".join(_done_row(g, titles, reports, i >= DONE_SHOW) for i, g in enumerate(groups)
                   if g.get("issue_id") is not None)
    c = {k: int((counts or {}).get(k) or 0) for k in _DONE_WORD}
    link = (f'<a class="nw-link" href="{ui.esc(ui.addr(more_href))}">{ui.icon("format_list_bulleted")} '
            f'오늘 처리 전부 — 닫힘 {c["close"]} · 머지 {c["merge"]} · 리포트 {c["report"]}</a>')
    if not rows:
        rows = '<p class="nw-empty">오늘 끝난 일이 아직 없다. 어제까지는 최근 처리에 있다</p>'
    return f'<div class="nw-done" data-src="{ui.addr(DONE_PATH)}">{_sect("오늘 끝남", rows + link)}</div>'


def render_done_fragment(token, now=None):
    """오늘 끝남 조각(`GET /now/done`) — 오늘 00:00 뒤 사건 → `today_done`·`today_counts` → `render_done`. 무엇이 터져도
    조각 뿌리는 서고 `data-refetch` 로 다시 받는다."""
    import recent       # 함수 안 — 조각을 그릴 때만 싣는다(#2348 판 2 부터 recent 는 merge_queue 를 끌지 않는다)
    try:
        conn = tracker.connect()
        try:
            rows = recent._rows(conn, recent.today_since(now), recent.MAX_N)
            groups = recent.today_done(rows)
            titles = recent._titles(conn, rows)
            reports = tracker.latest_report_ids(conn, [g["issue_id"] for g in groups])
        finally:
            conn.close()
        return render_done(groups, recent.today_counts(rows), titles, reports)
    except Exception as e:                                  # noqa: BLE001
        return (f'<div class="nw-done" data-src="{ui.addr(DONE_PATH)}" data-refetch="{ui.addr(DONE_PATH)}">'
                + ui.alert("오늘 끝남을 못 읽었다", f"{type(e).__name__}: {e}") + "</div>")


def _merge_tail(s, now=None):
    """머지·push 행 꼬리 — push 를 못 읽으면 「push 확인 못 함」, 아니면 「마지막 머지 HH:MM」(오늘이 아니면 앞에 MM-DD)."""
    if s.get("push_err"):
        return f'<span title="{ui.esc(s["push_err"])}">push 확인 못 함</span>'
    last = s.get("last_merge") or ""
    if len(last) < 16:
        return ""
    today = (now or _dt.datetime.now()).strftime("%Y-%m-%d")
    when = last[11:16] if last[:10] == today else f"{last[5:10]} {last[11:16]}"
    return f'마지막 머지 <span class="num">{ui.esc(when)}</span>'


def merge_row(s, *, token, now=None):
    """머지·push 절(판단 9·75) — 머리 「머지·push」 + 공용 두 줄 행 하나 + 머지 요청 줄 자리(`merge_band.now_slot_html`, 이슈
    #1328 결정 15 — 줄이 없어도 자리는 서서 30초마다 새 요청을 본다). 행 제목은 (「실패 n」)·(「승인 대기 n」) + 「머지 대기 n ·
    push 대기 n커밋」, 모두 0 이고 요청 줄도 없으면 「머지 큐 비어 있음」. 판 줄은 저장소마다 「지금 push — 이름」(확인 화면으로
    간다)과 「머지 큐 열기」. 경고 줄은 손댈 것의 경고 갈래로 옮겼다."""
    import merge_band
    import merge_queue
    push, perr = s.get("push"), s.get("push_err") or ""
    mrows = s.get("mrows")
    if mrows is None:
        mrows = {"rows": [], "more": 0}
    has_rows = isinstance(mrows, BaseException) or bool(mrows.get("rows"))
    fails, appr, merges = int(s.get("fails") or 0), int(s.get("approvals") or 0), int(s.get("merges") or 0)
    bits = []
    if fails:
        bits.append(f'<span class="nw-k st-bad">실패 {fails}</span>')
    if appr:
        bits.append(f'<span class="nw-k st-warn">승인 대기 {appr}</span>')
    if not (fails or appr or merges or push or perr or has_rows):
        bits.append("머지 큐 비어 있음")
    else:
        ptxt = f"push 대기 {push}커밋" if push is not None else ("push 확인 못 함" if perr else "push 확인 중")
        bits.append(f"머지 대기 {merges} · {ui.esc(ptxt)}")
    lines = "".join(_form("/merge/push", token, (("repo", k), ("back", "/merge")),
                          f"지금 push — {merge_queue._repo_label(k)}", ui.icon("upload"), cls="mi")
                    for k in merge_queue.push_repos())
    lines += _line("/merge", ui.icon("format_list_bulleted"), "머지 큐 열기")
    ic = f'<span class="nw-ic st-{"bad" if fails else "ok"}">{ui.icon("account_tree")}</span>'
    row = rowpanel.row(key="merge", icon="", icon_html=ic, title_html=" · ".join(bits), tail_html=_merge_tail(s, now),
                       acts_html=rowpanel.acts(lines, ""))
    return _sect("머지·push", row + merge_band.now_slot_html(mrows))


# 머지 실패 행의 재시도·내리기 뒤 토스트(이슈 #1327 B9) — `/?nx=` 의 고정 값만 받는다(되울리지 않는다)
NX_TOAST = {"retry": "머지 큐에 다시 올렸다 — 머지·push 의 머지 대기로 센다", "dismiss": "실패한 머지 요청을 내렸다",
            # 결정 판 「제안대로」가 받지 않은 결정이 있다(리뷰 I2, `flow.NOW_REFUSED_LOC`) — JS 로 보냈으면 엔진이 같은 글을 띄운다
            "refused": "받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다"}


def _wait_slot(cls, path, head):
    """조각 자리(`data-frag`, web/frag.js 가 조각 뿌리로 바꾼다) — 그 절 머리 + 「불러오는 중…」 한 줄."""
    return (f'<div class="{cls} frag-wait" data-frag="{ui.addr(path)}">'
            + _sect(head, '<p class="nw-wait meta">불러오는 중…</p>') + "</div>")


def render_page(token, *, added=None, snap=None, now=None, nx=""):
    """「지금」 쪽 골격(#2349 Task 8) — `.nw-pg` 한 단: 손댈 것 자리 → 방금 처리 자리 → 돌고 있음 자리 → 오늘 끝남 자리 →
    머지·push 절 → 새로 맡기기 자리 → 할 일 입력. 조각 자리(`data-frag`)라 첫 그림은 막히지 않는다. 알림 경로 띠는 판 밖 맨 위.
    조각 경로는 글자로만 둔다 — 그 모듈들(`next_view`·`delegate_view`)을 이 모듈이 부르지 않는다. 지금 쪽은 플러그인 조각 자리
    `now.tokens`·`now.tiles` 를 부르지 않는다(고정 결정 — 자리 등록과 `/today` 는 그대로)."""
    band, merge_html = "", ""
    try:
        conn = tracker.connect()
    except Exception as e:                                  # noqa: BLE001
        conn = None
        merge_html = ui.alert("머지·push 수를 못 읽었다", f"{type(e).__name__}: {e}")
    if conn is not None:
        try:
            band = ui.sink_banner(notify.sink_health(conn))
        except Exception:                                   # noqa: BLE001 — 띠 하나가 화면을 죽이면 안 된다
            band = ""
        try:
            merge_html = merge_row(now_model.side(conn, snap), token=token)
        except Exception as e:                              # noqa: BLE001
            merge_html = ui.alert("머지·push 수를 못 읽었다", f"{type(e).__name__}: {e}")
    body = (band + '<div class="nw-pg" data-own-ptr>'
            + _wait_slot("nw-todo", NEXT_PATH, "손댈 것")
            # 「방금 처리」 자리(이슈 #1229 D2 → #2349 판단 54·56) — 조각 밖이라 조각을 다시 받아도 산다. `data-rp="1"` 이면
            # web/recent_done.js 가 한 줄 행으로 그린다. `delegate_view.recent_slot` 과 같은 글에 표식 하나를 더했다(그 모듈은 부르지 않는다)
            + f'<div class="dlg-recent" data-issues="{ui.esc(ui.addr("/issues/"))}" data-back="{ui.esc("/")}" data-rp="1"'
              ' aria-live="polite" hidden></div>'
            + _wait_slot("nw-c", CARDS_PATH, "돌고 있음")
            + _wait_slot("nw-done", DONE_PATH, "오늘 끝남")
            + merge_html
            + _wait_slot("nw-dlg", "/delegate/card", "새로 맡기기")
            + issues.quick_form(token, "/", outline=True, placeholder="할 일 한 줄 담기")
            + "</div>")
    if added:
        body += ui.toast(f"#{added} 담김 — 보기", f"/issues/{added}")
    elif nx in NX_TOAST:
        body += ui.toast(NX_TOAST[nx])
    # 엔진(swipe) → 행·판(rowpanel) → 결정 판(decpanel) → 지금 손짓(next) 차례 — 뒤가 앞을 읽자마자 쓴다
    # ⋯ 메뉴 닫기(ROWMENU_JS)는 싣지 않는다 — 지금 쪽은 `details.rowmenu` 를 내지 않는다(행 동작은 판 줄)
    body += (f"<script>{ui.NOW_JS}</script>"
             f"<script>{ui.RECENT_DONE_JS}</script>"
             f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script><script>{ui.DECPANEL_JS}</script>"
             f"<script>{ui.NEXT_JS}</script>"
             f"<script>{ui.MERGE_BAND_JS}</script>")
    return ui.page(TITLE, body, active="/")


def render_cards_fragment(token, *, ttyd_base="", now=None):
    """왼쪽 카드 조각(`GET /now/cards`) — 연결을 열어 `build` → `render_cards`. 무엇이 터져도 조각 뿌리는 선다."""
    try:
        conn = tracker.connect()
        # 팀 모드는 로그인한 사람 몫만 — 차례별 보기와 같은 인자(개인 모드는 빈 인자, 머지 전 리뷰 Important 1)
        return render_cards(now_model.build(conn, now=now, **flow_view._viewer()), token=token, ttyd_base=ttyd_base)
    except Exception as e:                                  # noqa: BLE001
        return '<div class="nw-c">' + ui.alert("지금 카드를 만들지 못했다", f"{type(e).__name__}: {e}") + "</div>"
