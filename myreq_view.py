"""내 요청(`/requests`, 이슈 #20161) — 쪽·조각·판 HTML. 자료는 `myreq`(두 보기·찾기·판 하나)가 짓고 이 모듈은 옮기기만 한다.

**아무것도 쓰지 않는다.** 유일한 쓰기는 이미 있는 「봤음」 길(`POST /issues/<n>/seen`)이고 그것은 화면 스크립트가 부른다.

손잡이(화면 스크립트 `web/myreq.js` 가 잡는 것):
- 뿌리 `[data-rq]` — `data-view`(서버가 켠 보기), `data-token`, `data-rq-rows`(조각 주소), `data-rq-item`(판 주소). 주소는 접두가 붙은 채다.
  (`data-rows` 가 아니다 — 셸 키 바탕 `web/kbdbase.js` 가 `[data-rows] > *` 를 목록 행으로 세어 j/k 가 머리·판까지 걷는다.)
- 나눔 `.rq-seg button[data-v="sent|res"]`(role=radio), 섹션 `section[data-rq-view="sent|res"]`(안 켠 쪽은 `hidden`), 판
  `aside[data-rq-pane]`.
- 줄 `a.rq-row[data-key]` — `href`(그 글 자리), `data-talk`(오른쪽 밀기), 결과 기준 줄은 `data-o`(`o` 가 갈 곳)·`data-seen`(봤음 길,
  없으면 빈 값)도 싣는다. 결과 기준 줄은 `div.rq-it[data-band]` 로 싼다.
- 띠 `section.rq-band[data-band][data-total]`, 「더 보기」 `button[data-more="<띠>"]`(폭마다 `.l3`·`.l5`·`.l8`), 「끝난 것」 접이
  `button.rq-fold[data-more="done"]`, 보낸 순서 「더 앞」 `button[data-before="<날>"]`, 판 안 [이 일 보기] `button[data-goto="<열쇠>"]`,
  판 안 [봤음] `button[data-seen]`.

정본 꼴은 `specs/2026-12-09-my-requests-mockups/r3/work/tpl3.html`(렌더 339~470행)이고, 계획은
`specs/2026-12-09-my-requests-20161-pan1-plan.md` Task 5 다."""
import datetime as _dt

import chatsched_view
import myreq
import tracker
import ui

PATH = "/requests"
ROWS_PATH = "/requests/rows"
ITEM_PATH = "/requests/item"
PREVIEW = (3, 5, 8)                                  # 띠 미리보기 줄 수 — 폰·좁은 창·넓은 창
VIEWS = ("sent", "res")
STATE_ICON = {"me": "priority_high", "run": "progress_activity", "wait": "schedule", "new": "check_circle",
              "done": "check_circle"}
# 띠 이름과 뜻(tpl3.html 339~344행). 「끝난 것」은 접힌 한 줄이라 뜻이 없다
BAND_NAME = {"me": ("손 필요", "내가 움직여야 간다"), "new": ("새 결과", "나왔는데 아직 안 봤다"),
             "run": ("진행 중", "세션이나 머지가 하는 중"), "done": ("끝난 것", "")}
EMPTY = "맡긴 일이 아직 없다 — 이슈 대화 면에서 세션에 보낸 글이 여기 모인다"
_ORDER = ("me", "new", "run", "done")


def _now():
    """지금(초 단위) — 시험이 갈아 끼운다."""
    return _dt.datetime.now().replace(microsecond=0)


def _q1(q, name):
    return ((q or {}).get(name) or [""])[0]


# ------------------------------------------------------------ 작은 조각

def _when(at, now):
    """오늘이면 `HH:MM`, 그 앞은 `MM-DD`."""
    return at[11:16] if at[:10] == now.strftime("%Y-%m-%d") else at[5:10]


def _md_hm(at):
    return f"{at[5:10]} {at[11:16]}"


def state_of(u):
    """줄의 상태 — 손 필요 `me`, 진행 중이면 기다림 `wait`·하는 중 `run`, 새 결과 `new`, 끝난 것 `done`."""
    b = u["band"]
    if b == "run":
        return "wait" if u.get("word") == "기다리는 중" else "run"
    return b if b in STATE_ICON else "done"


def _icon(st, small=False):
    return f'<span class="rq-ic{" s" if small else ""} k-{st}">{ui.icon(STATE_ICON[st])}</span>'


def _word_rest(u):
    """줄 둘째 칸 — (굵은 낱말, 그 뒤 글). 답이면 「답」 + 답 한 줄, 그 밖은 단계 낱말 + 줄 글(같으면 낱말만)."""
    res = u.get("result") or {}
    if res.get("src") == "answer":
        return "답", res.get("text") or ""
    word, line = u.get("word") or "", u.get("line") or ""
    return word, ("" if line == word else line)


def _title(u):
    no = f'<span class="rq-no">#{int(u["no"])}</span> ' if u.get("no") else ""
    return no + ui.esc(u.get("title") or "")


def unit_row(u, now):
    """결과 기준 줄 하나 — `div.rq-it` 로 싼 `a.rq-row`."""
    st = state_of(u)
    word, rest = _word_rest(u)
    unseen = " unseen" if u["band"] == "new" else ""
    return (f'<div class="rq-it" data-band="{ui.esc(u["band"])}">'
            f'<a class="rq-row{unseen}" href="{ui.esc(ui.addr(u["go"]))}" data-nav-item data-key="{ui.esc(u["key"])}"'
            f' data-o="{ui.esc(ui.addr(u.get("open") or ""))}" data-talk="{ui.esc(ui.addr(u.get("talk") or ""))}"'
            f' data-seen="{ui.esc(ui.addr(u.get("seen_url") or ""))}"'
            f' data-swipe-l data-swipe-r>'
            f'{_icon(st)}<span class="rq-t">{_title(u)}</span>'
            f'<span class="rq-r"><b>{ui.esc(word)}</b> {ui.esc(rest)}</span>'
            f'<span class="rq-a">{ui.esc(_when(u["changed"], now))}</span>'
            f'<span class="sr">{ui.esc(u.get("word") or "")}</span></a></div>')


def _worst(dests):
    """간 곳 가운데 가장 앞 띠의 줄(차례 me·new·run·done). 없으면 None."""
    for b in _ORDER:
        for u in dests:
            if u["band"] == b:
                return u
    return None


def _dst(u):
    """보낸 순서 줄의 간 곳 하나 — `#N 단계 낱말`, 번호 없는 답 덩이는 「답 · 답 한 줄」."""
    st = state_of(u)
    if u.get("no"):
        body = f'<b>#{int(u["no"])}</b> {ui.esc(u.get("word") or "")}'
    else:
        word, rest = _word_rest(u)
        body = f'<b>{ui.esc(word)}</b>' + (f" · {ui.esc(rest)}" if rest else "")
    return f'<span class="rq-dst k-{st}">{_icon(st, small=True)}{body}</span>'


def sent_row(s):
    """보낸 순서 줄 하나 — 아이콘은 간 곳 가운데 가장 앞 띠."""
    dests = s.get("dests") or []
    w = _worst(dests)
    st = state_of(w) if w else "done"
    talk = dests[0]["talk"] if dests else s["msgs"][0]["href"]
    return (f'<a class="rq-row rq-srow" href="{ui.esc(ui.addr(s["msgs"][0]["href"]))}" data-nav-item data-key="{ui.esc(s["key"])}"'
            f' data-talk="{ui.esc(ui.addr(talk))}" data-swipe-l data-swipe-r>'
            f'{_icon(st)}<span class="rq-t">{ui.esc(s.get("title") or "")}</span>'
            f'<span class="rq-r">{"".join(_dst(u) for u in dests)}</span>'
            f'<span class="rq-a">{ui.esc(s["at"][11:16])}</span>'
            f'<span class="sr">{ui.esc(w.get("word") if w else "")}</span></a>')


def _none():
    return f'<p class="rq-none">{ui.icon("forum")}{ui.esc(EMPTY)}</p>'


# ------------------------------------------------------------ 결과 기준

def _more_buttons(band, total):
    return "".join(f'<button type="button" class="rq-more l{lim}" data-more="{band}">{total - lim}건 더 보기</button>'
                   for lim in PREVIEW if total > lim)


def band_html(band, rows, total, now, *, all_rows=False):
    """띠 하나. `all_rows` 면 줄을 모두 싣고 「더 보기」가 없다(`rq-all` — 폭마다 숨기기도 안 한다)."""
    name, why = BAND_NAME[band]
    shown = rows if all_rows else rows[:max(PREVIEW)]
    cls = "rq-band rq-all" if all_rows else "rq-band"
    return (f'<section class="{cls}" data-band="{band}" data-total="{int(total)}">'
            f'<h2 class="rq-bh">{ui.esc(name)} <span class="n">{int(total)}</span><span class="why">{ui.esc(why)}</span></h2>'
            + "".join(unit_row(u, now) for u in shown)
            + ("" if all_rows else _more_buttons(band, total)) + "</section>")


def done_html(v, now, *, open_rows=None):
    """「끝난 것」 — 접힌 한 줄. `open_rows` 를 주면 펼친 꼴(날 머리 + 줄 모두)."""
    total = v["counts"]["done"]
    unseen = v.get("done_unseen") or 0
    label = (f'끝난 것 <span class="n">오늘 {int(v.get("done_today") or 0)} · 이번 주 {int(total)}'
             + (f" · 안 본 결과 {int(unseen)}" if unseen else "") + "</span>")
    op = open_rows is not None
    head = (f'<button type="button" class="rq-fold" data-more="done" aria-expanded="{"true" if op else "false"}">'
            f'{ui.icon("expand_less" if op else "expand_more")}{label}</button>')
    body = ""
    if op:
        cur = ""
        for u in open_rows:
            d = u["changed"][:10]
            if d != cur:
                cur = d
                today = "오늘 · " if d == now.strftime("%Y-%m-%d") else ""
                body += f'<h3 class="rq-dh">{today}{ui.esc(u["changed"][5:10])}</h3>'
            body += unit_row(u, now)
    cls = "rq-band rq-done rq-all" if op else "rq-band rq-done"
    return f'<section class="{cls}" data-band="done" data-total="{int(total)}">{head}{body}</section>'


def result_body(v, now, *, open_all=False):
    """결과 기준 몸 — 빈 띠는 머리도 없다. `open_all`(찾기)이면 모든 띠가 펴진다."""
    out = ""
    for b in ("me", "new", "run"):
        rows = v["bands"].get(b) or []
        if rows:
            out += band_html(b, rows, v["counts"][b], now, all_rows=open_all)
    if v["counts"]["done"]:
        out += done_html(v, now, open_rows=v["bands"].get("done") if open_all else None)
    return out


# ------------------------------------------------------------ 보낸 순서

def days_html(days, now):
    out = ""
    for day, sents in days:
        today = "오늘 · " if day == now.date() else ""
        out += (f'<div class="rq-dh">{today}{day.strftime("%m-%d")} · 보낸 요청 {len(sents)}</div>'
                + "".join(sent_row(s) for s in sents))
    return out


def _before_button(v):
    if not v.get("more") or not v.get("next_before"):
        return ""
    return (f'<button type="button" class="rq-more rq-before" data-before="{v["next_before"].isoformat()}">'
            f'더 앞 보낸 요청 {int(v["more"])}건 보기</button>')


def sent_body(v, now):
    return days_html(v["days"], now) + _before_button(v)


# ------------------------------------------------------------ 쪽

def _section(view, body, on):
    return f'<section data-rq-view="{view}"{"" if on else " hidden"}>{body}</section>'


def unsent_html(conn, now):
    """맨 위 「보내기 전」 묶음(이슈 #20289 판단 16) — 모든 이슈의 임시저장·예약 글(`myreq.unsent`). 0건이면 빈 글(안 그린다)."""
    return chatsched_view.unsent_html(myreq.unsent(conn), now)


def _views(conn, now, text):
    """(보낸 순서 몸, 결과 기준 몸, 찾기 수). `text` 가 있으면 두 보기 모두 찾기 결과다."""
    if text:
        sv = myreq.search(conn, now, text, "sent")
        rv = myreq.search(conn, now, text, "res")
        n_sent = sum(len(ss) for _d, ss in sv["days"])
        n_res = sum(rv["counts"].values())
        sent = (days_html(sv["days"], now) + _capped(sv)) if n_sent else ui.filter_zero("맡긴 일", text)
        res = (result_body(rv, now, open_all=True) + _capped(rv)) if n_res else ui.filter_zero("맡긴 일", text)
        return sent, res
    sv = myreq.sent_view(conn, now)
    rv = myreq.result_view(conn, now)
    sent = sent_body(sv, now) if sv["days"] else ""
    res = result_body(rv, now)
    if not sent:
        # 첫 쪽(사흘)이 비어도 앞에 글이 있으면 「더 앞」 단추만 선다 — 둘 다 없을 때만 빈 줄
        sent = _before_button(sv) or _none()
    return sent, (res or _none())


def _capped(v):
    return (f'<p class="rq-cap">{ui.icon("warning")}{myreq.SEARCH_MAX}줄까지 보였다 — 낱말을 더 친다</p>'
            if v.get("capped") else "")


# 폰 떠 있는 메뉴 「이 화면」 칸(`ui.page(acts=…)`) — 아이콘만인 거르기 단추의 글자 이름. 본문의 `[data-pact="rq-find"]` 를 대신 누른다
ACTS = (("find", "필터", "filter_list", "rq-find"),)


def render_page(token, q):
    """`GET /requests` — 두 보기를 함께 그리고(0절 8) `view`(없으면 `sent`)가 아닌 쪽을 숨긴다. `q` 의 `q` 는 찾기 글이다."""
    q = q or {}
    view = _q1(q, "view")
    view = view if view in VIEWS else "sent"
    text = _q1(q, "q").strip()
    now = _now()
    conn = tracker.connect()
    try:
        sent, res = _views(conn, now, text)
        pre = "" if text else unsent_html(conn, now)       # 찾기 중에는 안 그린다 — 찾기 결과만 보인다
    finally:
        conn.close()
    not_tab = ' tabindex="-1"'                            # 3.11 f-string 은 바깥과 같은 따옴표를 안쪽에 못 쓴다
    seg = "".join(f'<button type="button" role="radio" data-v="{v}" aria-checked="{"true" if v == view else "false"}"'
                  f'{"" if v == view else not_tab}>{ui.icon("check")}{label}</button>'
                  for v, label in (("sent", "보낸 순서"), ("res", "결과 기준")))
    body = (f"<style>{ui.MYREQ_CSS}</style><style>{ui.UNSENT_CSS}</style><style>{ui.TALKSCHED_CSS}</style>"
            f'<div class="rq" data-rq data-view="{view}" data-token="{ui.esc(token)}" data-rq-rows="{ui.esc(ui.url(ROWS_PATH))}"'
            f' data-rq-item="{ui.esc(ui.url(ITEM_PATH))}">'
            # 제목은 셸 머리(`ui.page`)의 h1 하나 — 쪽 안에 또 두면 두 줄로 겹친다(작업 10 하네스 그림). 찾기 아이콘(좁은 폭만)은 나눔 옆
            f'<div class="rq-tools">{ui.filter_box("맡긴 일·결과·이슈 번호", "줄", q=text, keys=("f",))}'
            f'<div class="rq-seg" role="radiogroup" aria-label="보는 차례"{ui.tip("보는 차례 바꾸기 (v)")}>{seg}</div>'
            f'<button type="button" class="rq-find" data-rq-find data-pact="rq-find" data-kbd="f" aria-label="필터"{ui.tip("필터")}>{ui.icon("filter_list")}</button>'
            f'</div>'
            f'<div class="rq-cols"><div class="rq-list" data-rq-list>'
            # 「보내기 전」 묶음(이슈 #20289) — 두 보기 위에 늘 같은 자리. 줄·판·시트는 `web/talksched.js` 가 받는다
            + pre
            + _section("sent", sent, view == "sent") + _section("res", res, view == "res")
            # 거르기 0건 줄은 쪽에 하나(숨은 채) — 거르기 칸(web/filterbox.js)이 쥔다. 찾기 몸 안의 0건 줄(스크립트 없이 읽는 몫)은
            # 부트가 걷는다
            + ui.filter_zero("맡긴 일")
            + '</div><aside class="rq-pane" data-rq-pane aria-live="polite" aria-label="읽기 판">'
            f'<p class="rq-pempty">줄을 고르면 여기 보인다</p></aside></div></div>'
            # 화면 스크립트를 먼저 싣고 그다음 부트 — 부트가 `WDReq.boot` 를 찾는다(0절 8, 첫 그림 깜빡임)
            f"<script>{ui.SWIPE_JS}</script><script>{ui.FILTERBOX_JS}</script><script>{ui.MYREQ_JS}</script>"
            + (f"<script>{ui.TALKSCHED_JS}</script>" if pre else "")
            + "<script>window.WDReq&&WDReq.boot&&WDReq.boot(document.querySelector('[data-rq]'))</script>")
    return ui.page("내 요청", body, active=PATH, fresh="issues decisions perms", acts=ACTS)


# ------------------------------------------------------------ 조각

def _bad(why):
    return 400, f'<p class="rq-none">{ui.esc(why)}</p>'


def render_rows(q):
    """`GET /requests/rows` 조각 → (코드, HTML). `view`(`sent`|`res`, 비면 `sent`), `band`+`all=1`(그 띠 줄 전부),
    `before`(보낸 순서 다음 쪽, `YYYY-MM-DD`), `q`(찾기 — 그 보기 몸 통째, 맨 앞에 수 표지). 잘못된 값은 400."""
    view = _q1(q, "view") or "sent"
    band, all_, before, text = _q1(q, "band"), _q1(q, "all"), _q1(q, "before"), _q1(q, "q").strip()
    if view not in VIEWS:
        return _bad("보기는 sent·res 가운데 하나다")
    if band and (band not in myreq.BANDS or view != "res"):
        return _bad("띠는 결과 기준의 me·new·run·done 가운데 하나다")
    if all_ not in ("", "1"):
        return _bad("all 은 1 이다")
    day = None
    if before:
        try:
            day = _dt.date.fromisoformat(before)
        except ValueError:
            return _bad("before 는 YYYY-MM-DD 다")
        if view != "sent":
            return _bad("before 는 보낸 순서에만 쓴다")
    now = _now()
    try:
        conn = tracker.connect()
        try:
            return 200, _rows_html(conn, now, view, band, all_ == "1", day, text)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다(스크립트가 「못 받았다」로 읽는다)
        return 500, ui.alert("내 요청을 읽지 못했다", str(e) or e.__class__.__name__)


def _rows_html(conn, now, view, band, all_, day, text):
    if text:
        v = myreq.search(conn, now, text, view)
        if view == "sent":
            n = sum(len(ss) for _d, ss in v["days"])
            body = days_html(v["days"], now) if n else ui.filter_zero("맡긴 일", text)
        else:
            n = sum(v["counts"].values())
            body = result_body(v, now, open_all=True) if n else ui.filter_zero("맡긴 일", text)
        return f'<i hidden data-wd-total="{n}" data-q="{ui.esc(text)}"></i>' + body + _capped(v)
    if view == "sent":
        v = myreq.sent_view(conn, now, before=day)
        return sent_body(v, now) or ("" if day else _none())
    if band:
        v = myreq.result_view(conn, now, band=band)
        rows = v["bands"].get(band) or []
        if band == "done":
            return done_html(v, now, open_rows=rows if all_ else None)
        return band_html(band, rows, v["counts"][band], now, all_rows=all_) if rows else ""
    return result_body(myreq.result_view(conn, now), now) or _none()


# ------------------------------------------------------------ 판

def _btn(label, ic, *, href="", pri=False, kbd="", attrs=""):
    cls = "rq-btn pri" if pri else "rq-btn"
    k = f" <kbd>{ui.esc(kbd)}</kbd>" if kbd and ui.hotkeys_on() else ""
    if href:
        return f'<a class="{cls}" href="{ui.esc(ui.addr(href or ""))}"{attrs}>{ui.icon(ic)}{ui.esc(label)}{k}</a>'
    return f'<button type="button" class="{cls}"{attrs}>{ui.icon(ic)}{ui.esc(label)}{k}</button>'


def _msg_tag(m):
    if m["k"] == "d":
        return f" · 결정 {int(m['iid'])}.{int(m['dseq'] or 0)} 답"
    return f" · {int(m['rn'])}회차" if m.get("rn") else ""


def _msgs_html(msgs):
    return "".join(f'<li><a href="{ui.esc(ui.addr(m["href"]))}"><span class="tm">{ui.esc(_md_hm(m["at"]))}{ui.esc(_msg_tag(m))}</span>'
                   f'{ui.esc(m["tx"] or "(그림만)")}</a></li>' for m in msgs)


def _chain(u):
    """사슬 — 내 글 → 맡김 → 인계 → 결과 → 머지·배포 → 지금."""
    li = []
    m0 = u["msgs"][0]
    many = f" {len(u['msgs'])}개" if len(u["msgs"]) > 1 else ""
    via = f"기술지원 창 #{int(u['via'])} 경유" if u.get("field") else f"#{int(u['via'])} 대화"
    li.append(f'<li><span class="tm">{ui.esc(_md_hm(m0["at"]))}</span><a href="{ui.esc(ui.addr(m0["href"]))}">내 글{many} — {via}</a></li>')
    if u["kind"] == "hand" and u.get("hand_at"):
        what = f"#{int(u['iid'])} 새 이슈로 맡김" if u.get("how") == "새 이슈" else f"#{int(u['iid'])} 에 전함"
        talk = f"/issues/{int(u['iid'])}/talk"
        li.append(f'<li><span class="tm">{ui.esc(u["hand_at"][11:16])}</span>'
                  f'<a href="{ui.esc(ui.url(talk))}">{what}</a></li>')
    for p in (u.get("path") or [])[1:]:
        li.append(f'<li><span class="tm">인계</span><a href="{ui.esc(ui.url(f"/issues/{int(p)}/talk"))}">나머지는 #{int(p)} 로</a></li>')
    res = u.get("result")
    if res:
        now_cls = ' class="now"' if u["band"] != "run" else ""
        li.append(f'<li{now_cls}><span class="tm">{ui.esc(_md_hm(res["at"]))}</span>'
                  f'{"답 알림" if res["src"] == "answer" else "결과 리포트"}</li>')
    marks = u.get("marks") or []
    li += [f"<li>{ui.esc(x)}</li>" for x in marks if x in ("머지됨", "배포됨")]
    if "사람 확인 남음" in marks:
        li.append('<li class="now">사람 확인 남음 — 리포트 「당신이 할 일」</li>')
    if u["band"] in ("me", "run"):
        li.append(f'<li class="now">{ui.esc(u.get("line") or "")}</li>')
    return '<ul class="rq-chain">' + "".join(li) + "</ul>"


def unit_panel(u):
    """결과 단위 판(r2 판단 8) — 제목 → 상태 → 결과 블록과 단추(주 단추 하나) → 사슬 → 내 글."""
    st = state_of(u)
    chips = "".join(f'<span class="rq-chip">{ui.esc(x)}</span>' for x in u.get("marks") or [])
    h = (f'<div class="rq-ph" data-key="{ui.esc(u["key"])}"><h2>{_title(u)}</h2><div class="rq-st">'
         f'<span class="w k-{st}">{ui.icon(STATE_ICON[st])}{ui.esc(u.get("word") or "")}</span>{chips}</div></div>'
         '<div class="rq-pb">')
    msg = _btn("대화의 그 글로", "forum", href=u["go"], kbd="Enter")
    res = u.get("result")
    if u["band"] == "me":
        dec = u.get("why") == "dec"
        main = _btn("결정 열기" if dec else (f"#{int(u['no'])} 대화 열기" if u.get("no") else "대화 열기"),
                    "call_split" if dec else "forum", href=u["open"] if dec else u["talk"], pri=True, kbd="o")
        h += (f'<h3>내 손이 필요한 것</h3><p class="rq-res">{ui.esc(u.get("line") or "")}</p>'
              f'<div class="rq-acts">{main}{msg}</div>')
    elif res:
        answer = res["src"] == "answer"
        h += f'<h3>{"답" if answer else "결과"} · {ui.esc(_md_hm(res["at"]))}</h3>'
        if answer and u.get("question"):
            h += f'<p class="rq-resq">물음: {ui.esc(u["question"])}</p>'
        h += f'<p class="rq-res">{ui.esc(res.get("text") or "")}</p>'
        if u.get("est"):
            h += '<p class="rq-note">짝 어림 — 보낸 시각으로 맞춘 짝이다</p>'
        if answer:
            acts = _btn("대화의 그 글로", "forum", href=u["go"], pri=True, kbd="Enter")
        else:
            acts = _btn("결과 보기", "description", href=u["open"], pri=True, kbd="o") + msg
        if u.get("seen_url"):
            acts += _btn("봤음", "visibility", kbd="e", attrs=f' data-seen="{ui.esc(ui.addr(u["seen_url"]))}"')
        h += f'<div class="rq-acts">{acts}</div>'
    else:
        acts = _btn("대화의 그 글로", "forum", href=u["go"], pri=True, kbd="Enter")
        if u["kind"] == "hand" and u.get("no"):
            acts += _btn(f"#{int(u['no'])} 대화", "forum", href=u["talk"], kbd="o")
        h += f'<h3>지금</h3><p class="rq-res">{ui.esc(u.get("line") or "")}</p><div class="rq-acts">{acts}</div>'
    h += "<h3>사슬</h3>" + _chain(u)
    h += f'<h3>내 글 {len(u["msgs"])}</h3><ul class="rq-mine">{_msgs_html(u["msgs"])}</ul>'
    return h + "</div>"


def sent_panel(s):
    """보낸 요청 판(R3-2) — 제목 → 보낸 때·자리 → [대화의 그 글로] → 간 곳 → 보낸 글."""
    where = f"기술지원 창 #{int(s['iid'])}" if s.get("field") else f"#{int(s['iid'])} 대화"
    dests = s.get("dests") or []
    h = (f'<div class="rq-ph" data-key="{ui.esc(s["key"])}"><h2>{ui.esc(s.get("title") or "")}</h2>'
         f'<div class="rq-st"><span class="rq-mut">보냄 {ui.esc(_md_hm(s["at"]))} · {where}</span></div></div>'
         '<div class="rq-pb">'
         f'<div class="rq-acts">{_btn("대화의 그 글로", "forum", href=s["msgs"][0]["href"], pri=True, kbd="Enter")}</div>'
         f'<h3>간 곳 {len(dests)}</h3><ul class="rq-dests">')
    for u in dests:
        st = state_of(u)
        line = " · ".join(x for x in (u.get("line") or "", "짝 어림" if u.get("est") else "") if x)
        acts = _btn("이 일 보기", "check_circle", attrs=f' data-goto="{ui.esc(u["key"])}"')
        if u.get("no"):
            acts += _btn(f"#{int(u['no'])} 대화", "forum", href=u["talk"])
        h += (f'<li><div class="rq-dt">{_title(u)}</div>'
              f'<div class="rq-dl"><b class="k-{st}">{ui.esc(u.get("word") or "")}</b>{" · " + ui.esc(line) if line else ""}</div>'
              f'<div class="rq-acts">{acts}</div></li>')
    h += f'</ul><h3>보낸 글 {len(s["msgs"])}</h3><ul class="rq-mine">{_msgs_html(s["msgs"])}</ul>'
    return h + "</div>"


def render_item(q):
    """`GET /requests/item?key=` 판 → (코드, HTML). 없는 열쇠는 404 와 한 줄."""
    key = _q1(q, "key")
    now = _now()
    try:
        conn = tracker.connect()
        try:
            hit = myreq.item(conn, now, key)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        return 500, ui.alert("내 요청을 읽지 못했다", str(e) or e.__class__.__name__)
    if hit is None:
        return 404, '<p class="rq-none">이 줄을 찾지 못했다 — 목록을 새로 받는다</p>'
    return 200, (sent_panel(hit) if key.startswith("s:") else unit_panel(hit))

