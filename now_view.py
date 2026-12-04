"""첫 화면 「지금」 그림(이슈 #1214, spec 1213 §3.1·§3.6, 시안 ①·②).

쪽(`render_page`)은 골격만 그린다 — 머리 토큰 칩 줄(조각 자리 `now.tokens`), 왼쪽 단의 두 조각 자리(다음 할 일
`/now/next` — 이슈 #1327 `next_view`, 돌고 있음 `/now/cards`), 폰 토큰 카드, 오른쪽 단(머지·push 한 줄 → 경고 줄 → 할
일 입력). 왼쪽 조각은 세션 목록 캐시를 읽어 첫 기동에도 쪽이 막히지 않는다. 세션 상태를 아직 못 모았으면 「모으는 중」
한 줄과 `data-refetch`(4·8·16·32초 백오프, `web/frag.js`)로 선다. 자동 갱신은 없다 — 할 일 입력이 날아가면 안 된다
(`ui.page` 규칙, 계획 D16). 폰은 당겨서 두 조각만 다시 받는다(이슈 #1327 결정 20, `web/next.js`).

옛 「답 기다림」·「멈춤」 카드는 다음 할 일 카드의 갈래로 옮겼다(이슈 #1327 결정 3·4) — 멈춤 행의 그림 조각
(`_stall_meta`·`_stall_secondary`·`_form`)은 `next_view` 가 그대로 빌린다.

판정은 `now_model`(그 아래 `flow`)이 했다. 여기는 그리기만 한다. 아이콘 이름은 `ui.icon("이름")` 글자 그대로 써야
`icon_scan` 이 줍는다(사전·변수로 넘기면 폰트에서 빠진다)."""
import urllib.parse

import flow_view
import issues
import notify
import now_model
import plugin_registry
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
    auto = bool(pans[0].get("auto") or pans[0].get("follow"))
    tail = _tail(pans[0]) + _launch_tail(pans[0])
    if len(pans) == 1:
        tail += " · 마지막 판"
    more = f" 외 {len(pans) - 1}판" if len(pans) > 1 else ""
    return (f'<div class="nw-chain">끝나면 → {" → ".join(spans)} · {ui.esc(tail)}</div>'
            f'<div class="nw-next">다음 #{pans[0]["id"]}{more} · {"자동" if auto else "사람"}</div>')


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


def _menu(items_html):
    return ('<details class="rowmenu"><summary aria-label="더 보기"' + ui.tip("이 행의 다른 동작")
            + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">{items_html}</div></details>')


def _open_item(href):
    return f'<a class="mi" href="{ui.addr(href)}">{ui.icon("open_in_new")} 이슈 열기</a>'


def _row(r, main, sec_html, menu_html, meta, *, extra_attrs="", chain=""):
    key = f'now-{r["iid"]}' if r.get("iid") is not None else f'now-bg-{r.get("bg8") or ""}'
    # 폰은 제목을 두 줄로 자른다(CSS `.nw-t` line-clamp) — 전체 제목은 링크의 title 에 둔다(눈 확인 라운드 1)
    if r.get("iid") is not None:
        text = f'#{r["iid"]} {r.get("title") or ""}'
        href = f'/issues/{r["iid"]}'
    else:
        text = r.get("title") or r.get("bg8") or ""
        href = "/sessions?s=" + ui.esc(r.get("bg8") or "")
    link = f'<a class="nw-t" href="{ui.addr(href)}" title="{ui.esc(text)}">{ui.esc(text)}</a>'
    return (f'<div class="nw-row" data-nav-item data-key="{ui.esc(key)}"{extra_attrs}>'
            f'<div class="nw-main">{link}<div class="nw-m meta">{meta}</div>{chain}</div>'
            f'<div class="nw-a">{main}{sec_html}{menu_html}</div></div>')


def _talk_href(r):
    # 대화는 그 이슈 대화 면(이슈 #2245) — bg 를 알면 그 회차 자리(`#s-<bg8>`)로 간다
    if r.get("iid") is not None:
        bg8 = (r.get("bg8") or "")[:8]
        return f'/issues/{r["iid"]}/talk' + (f'#s-{urllib.parse.quote(bg8, safe="")}' if bg8 else "")
    return "/sessions?s=" + ui.esc(r.get("bg8") or "")


def _run_meta(r):
    # 조용한 세션은 멈춘 회색 점 — 클래스 이름 `q` 는 셸의 인용 상자(`.q`)와 겹쳐 점이 크게 부풀었다(눈 확인 라운드 1)
    dot = '<span class="dot still"></span>' if r.get("kind") == "quiet" else '<span class="dot"></span>'
    parts = []
    if r.get("n") is not None:
        rnd = f'{r["n"]}회차'
        if (r.get("gen") or 1) > 1:
            rnd += f'·{r["gen"]}세대'
        parts.append(rnd)
    parts += [x for x in (r.get("sstatus"), r.get("cost"), r.get("run")) if x]
    return dot + " " + " · ".join(_nb(ui.esc(p)) for p in parts)


def _run_menu_action(r, token, ttyd_base):
    """돌고 있음 행의 흐름 동작(대개 「터미널」)을 ⋯ 메뉴 한 줄로 — 주 동작은 「대화 보기」다(시안 ①, 눈 확인 라운드 1).
    터미널 주소가 없으면 메뉴의 「이슈 열기」가 같은 자리라 빈 글이다. 그 밖 동작은 흐름 그림을 메뉴에 그대로 싣되
    `data-nav-main` 은 뗀다(행의 Enter 는 「대화 보기」를 누른다)."""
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


def _run_row(r, token, ttyd_base):
    talk = _talk_href(r)
    # 테두리 단추(이슈 #1327 결정 11) — 「지금」 행에는 채운 단추를 두지 않는다
    main = (f'<a class="btn sm ghost nx-b" data-nav-main href="{ui.addr(talk)}"' + ui.tip("세션과 주고받은 대화를 본다")
            + f'>{ui.icon("forum")} 대화 보기</a>')
    sec = ""
    items = _run_menu_action(r, token, ttyd_base)
    if r.get("iid") is not None:
        items += _open_item(f'/issues/{r["iid"]}')
    nxt = r.get("next") or []
    attrs = f' data-next="{nxt[0]["id"]}"' if nxt else ""
    return _row(r, main, sec, _menu(items) if items else "", _run_meta(r), extra_attrs=attrs, chain=chain_html(nxt))


def _card(cls, icon_html, name, n, body):
    return (f'<div class="card nw-card {cls}"><div class="card-head"><span class="card-title">{icon_html} '
            f'{ui.esc(name)} <span class="n">{n}</span></span></div>{body}</div>')


def _free_line(free):
    if not free:
        return ""
    names = [(r.get("title") or r.get("bg8") or "")[:_TITLE_CUT] for r in free]
    shown = " · ".join(names[:_FREE_NAMES])
    more = f" 외 {len(names) - _FREE_NAMES}" if len(names) > _FREE_NAMES else ""
    return f'<p class="meta nw-free">이슈 없는 세션 {len(free)} — {ui.esc(shown + more)}</p>'


def render_cards(m, *, token, ttyd_base=""):
    """돌고 있음 조각 — 뿌리 `<div class="nw-c">`. 돌고 있음은 0건이어도 「도는 세션이 없다」로 남는다(계획 D7). 답
    기다림·멈춤은 다음 할 일 카드(`/now/next`)의 갈래다(이슈 #1327). 세션 상태가 `pending` 이면 카드 대신 한 줄 +
    `data-refetch`."""
    sess = m.get("sess") or "ok"
    refetch = f' data-refetch="{ui.addr(CARDS_PATH)}"' if sess == "pending" else ""
    out = [m.get("note") or ""]
    if sess == "pending":
        out.append('<div class="card nw-card"><p class="meta">세션 상태를 모으는 중 — 몇 초 뒤 채워진다</p></div>')
    elif sess == "ok":
        run, free = m.get("run") or [], m.get("free") or []
        body = "".join(_run_row(r, token, ttyd_base) for r in run) + _free_line(free)
        out.append(_card("nw-run", ui.icon("progress_activity"), "돌고 있음", len(run) + len(free),
                         body or ui.empty("도는 세션이 없다")))
    at = m.get("at")
    if at is not None:
        out.append(f'<p class="meta nw-at">{at.strftime("%H:%M")} 기준 · <a href="{ui.addr("/")}">새로고침</a></p>')
    return f'<div class="nw-c" data-src="{ui.addr(CARDS_PATH)}"{refetch}>{"".join(out)}</div>'


def render_side(s):
    """머지·push 카드 + 경고 줄들(이슈 #1327 결정 12 — 「결정 대기 N」은 타일 「결정」과 같은 수라 걷었다. 열린 결정
    행은 다음 할 일에, `/decisions` 길은 타일과 레일에 남는다). 둘 다 0 이고 요청 줄도 없으면 「비어 있음」. 카드 첫 줄
    아래에 머지 요청 줄 자리(이슈 #1328 결정 15, `merge_band.now_slot_html` — 줄이 없어도 자리는 서서 30초마다 새 요청을
    본다)."""
    import merge_band
    push, perr = s.get("push"), s.get("push_err") or ""
    mrows = s.get("mrows")
    if mrows is None:
        mrows = {"rows": [], "more": 0}
    has_rows = isinstance(mrows, BaseException) or bool(mrows.get("rows"))
    if not s.get("merges") and push == 0 and not perr and not has_rows:
        line = '<p class="meta">비어 있음</p>'
    else:
        if perr:
            ptxt = f'<a href="{ui.addr("/merge")}" title="{ui.esc(perr)}">push 확인 못 함</a>'
        elif push is None:
            ptxt = f'<a href="{ui.addr("/merge")}">push 확인 중</a>'
        else:
            ptxt = f'<a href="{ui.addr("/merge")}">push 대기 {push}커밋</a>'
        line = f'<p class="nw-dm"><a href="{ui.addr("/merge")}">머지 대기 {int(s.get("merges") or 0)}</a> · {ptxt}</p>'
    card = (f'<div class="card nw-card nw-side"><div class="card-head"><span class="card-title">'
            f'{ui.icon("account_tree")} 머지·push</span></div>{line}{merge_band.now_slot_html(mrows)}</div>')
    warns = "".join(f'<p class="nw-warn"><a href="{ui.addr(h)}">{ui.icon("warning")} {ui.esc(w)}</a></p>'
                    for w, h in s.get("problems") or ())
    return card + warns


# 머지 실패 행의 재시도·내리기 뒤 토스트(이슈 #1327 B9) — `/?nx=` 의 고정 값만 받는다(되울리지 않는다)
NX_TOAST = {"retry": "머지 큐에 다시 올렸다 — 머지·push 의 머지 대기로 센다", "dismiss": "실패한 머지 요청을 내렸다"}


def render_page(token, *, added=None, snap=None, now=None, nx=""):
    """「지금」 쪽 골격. 왼쪽 카드는 조각 자리(`data-frag`)라 첫 그림은 막히지 않는다."""
    band, side_html = "", ""
    try:
        conn = tracker.connect()
    except Exception as e:                                  # noqa: BLE001
        conn = None
        side_html = ui.alert("머지·push 수를 못 읽었다", f"{type(e).__name__}: {e}")
    if conn is not None:
        try:
            band = ui.sink_banner(notify.sink_health(conn))
        except Exception:                                   # noqa: BLE001 — 띠 하나가 화면을 죽이면 안 된다
            band = ""
        try:
            side_html = render_side(now_model.side(conn, snap))
        except Exception as e:                              # noqa: BLE001
            side_html = ui.alert("머지·push 수를 못 읽었다", f"{type(e).__name__}: {e}")
    head = plugin_registry.render_fragments("now.tokens", place="head")
    chips = f'<div class="nw-chips">{head}</div>' if head.strip() else ""
    card = plugin_registry.render_fragments("now.tokens", place="card")
    tok = f'<div class="nw-tok">{card}</div>' if card.strip() else ""
    # 신호 띠(결정 1214.2) — 오늘 화면의 여섯 칸을 작게. 플러그인이 없거나 빈 글이면 줄째 없다
    tl = plugin_registry.render_fragments("now.tiles")
    tiles = f'<div class="nw-tiles">{tl}</div>' if tl.strip() else ""
    # 왼쪽 단 = 다음 할 일(`/now/next`, 이슈 #1327) + 돌고 있음(`/now/cards`). 경로 글자만 둔다(코어 모듈을 부르지 않는다)
    body = (band + chips + tiles + '<div class="nw-grid" data-own-ptr><div class="nw-l">'
            f'<div class="nx frag-wait" data-frag="{ui.addr(NEXT_PATH)}"><div class="card nx-card"><div class="card-head">'
            '<span class="card-title">다음 할 일</span></div><p class="meta">불러오는 중…</p></div></div>'
            # 「방금 처리」 줄 자리(이슈 #1229 D2) — 다음 할 일 조각 밖이라 조각을 다시 받아도 산다. 맡길 거리와 같은 꼴(코어
            # 모듈을 부르지 않으려 글자로 둔다 — `delegate_view.recent_slot` 과 같은 글)
            f'<div class="dlg-recent" data-issues="{ui.esc(ui.addr("/issues/"))}" data-back="{ui.esc("/")}" aria-live="polite" hidden></div>'
            f'<div class="nw-c frag-wait" data-frag="{ui.addr(CARDS_PATH)}"><div class="card"><p class="meta">불러오는 중…</p>'
            '</div></div></div>'
            # 맡길 거리 카드(이슈 #1228 D14) — 조각은 HTTP 로 오므로 코어 모듈을 import 하지 않고 경로 글자만 둔다
            + f'<div class="nw-dlg frag-wait" data-frag="{ui.addr("/delegate/card")}"><div class="card">'
              '<p class="meta">맡길 거리 불러오는 중…</p></div></div>'
            + tok
            + f'<div class="nw-r">{side_html}{issues.quick_form(token, "/", outline=True)}</div></div>')
    if added:
        body += ui.toast(f"#{added} 담김 — 보기", f"/issues/{added}")
    elif nx in NX_TOAST:
        body += ui.toast(NX_TOAST[nx])
    body += (f"<script>{ui.ROWMENU_JS}</script><script>{ui.NOW_JS}</script>"
             f"<script>{ui.RECENT_DONE_JS}</script>"                          # 「방금 처리」 목록(이슈 #1229)
             f"<script>{ui.SWIPE_JS}</script><script>{ui.NEXT_JS}</script>"   # 엔진이 먼저(이슈 #1229)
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
