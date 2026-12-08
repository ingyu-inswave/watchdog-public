"""첫 화면 「지금」 그림(이슈 #1214, spec 1213 §3.1·§3.6, 시안 ①·②).

쪽(`render_page`)은 골격만 그린다(#2349 Task 8) — `.nw-pg` 한 단에 위에서 아래로 고정 자리(`/now/pins`, 이슈 #20011 판 2) · 손댈 것 자리(`/now/next`, `now_list`) ·
방금 처리 자리 · 돌고 있음 자리(`/now/cards`) · 오늘 끝남 자리(`/now/done`) · 머지·내보내기 절 · 새로 맡기기 자리(`/delegate/card`)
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

import chain_state
import codestage
import codestage_view
import flow_view
import issues
import notify
import now_model
import rowpanel
import sessionlist as sl
import tracker
import ui

CARDS_PATH = "/now/cards"
PINS_PATH = "/now/pins"         # 고정 조각(이슈 #20011 판 2) — 쪽 맨 위, 차례별 보기 고정 구획과 같은 집합·같은 차례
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


def stall_closing(r):
    """이 멈춤 행이 띄울 것이 아니라 닫을(닫을지 정할) 차례인가(이슈 #20018, `flow.closing`)."""
    import flow
    t = r.get("turn") or {}
    return flow.closing(t.get("kind"), t.get("code"))


def stall_left(r, secs):
    """멈춤 행의 왼쪽 밀기 동작 이름 — 보조 동작의 첫 폼이다. 닫기는 밀기에 두지 않는다."""
    if not secs or secs[0][0] == "닫기":
        return ""
    return "archive" if secs[0][0] == "보관" else "park"


def _stall_meta(r):
    t = r.get("turn")
    if t:       # 사슬 갈래가 정한 멈춤 — 「회차가 끊김 · 띄울 차례」(이슈 #20018 판단 17)
        return " · ".join(_nb(ui.esc(x)) for x in (t["short"], t["word"]) if x)
    if r.get("ran"):        # 회차가 보통으로 끝났다 — 세 화면이 같은 말로 부른다(결정 20018.5)
        return " · ".join(_nb(ui.esc(x)) for x in chain_state.round_end(r["ran"]))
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


def stall_archive(iid):
    """멈춤 행의 「보관」 한 칸(라벨, 아이콘 html, 주소, 필드, 툴팁)."""
    return ("보관", ui.icon("inventory_2"), f"/issues/{iid}/archive",
            (("until", issues._archive_default()), ("back", "/")), f"{tracker.ARCHIVE_DEFAULT_DAYS}일 뒤 목록에 돌아온다")


def _stall_secondary(r, token):
    """할 일 화면과 알림함이 쓰는 멈춤 행의 보조 동작 [(라벨, 아이콘 html, 주소, 필드, 툴팁)] — 지금 화면은 진단이 정한다(`now_list._stall`). 끊긴 회차는 보관, 그 밖은 대기로, 정상 종료는 닫기 더.
    사슬 갈래가 정한 멈춤(이슈 #20018)은 상태가 대기·보류일 수도 있어 「대기로」 대신 보관이고, 머지가 들어간 뒤면 닫기 더, 판이
    다 끝난 것은 닫기 하나다."""
    iid, t = r["iid"], r.get("turn") or {}
    park = stall_archive(iid)
    close = ("닫기", ui.icon("check"), f"/issues/{iid}/state", (("state", "done"), ("back", "/")), "이슈를 완료로 닫는다")
    if t:
        return [close] if t["kind"] == "close" else [park, close] if stall_closing(r) else [park]
    if r.get("stall") == "cut":
        return [park]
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


def _run_menu_action(r, token):
    """돌고 있음 행의 흐름 동작을 판 줄 하나로. 세션 붙기 동작(terminal·reply — 웹 터미널 단추였다, 이슈 #2395 에서 걷음)은
    판의 「이슈 열기」가 같은 자리라 빈 글이다. 그 밖 동작은 흐름 그림을 그대로 싣되 `data-nav-main` 은 뗀다."""
    a = r.get("action") or {}
    if not a or a.get("kind") in ("terminal", "reply"):
        return ""
    return flow_view.action(r, token=token, compact=False).replace(" data-nav-main", "")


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


def _run_mark(rows, old):
    """돌고 있음 행의 머리 점(`sl.mark`) — 상태를 못 물어본 세션(`unknown`)은 일하는 중으로 세지 않는다."""
    ss = [r.get("session") or {} for r in rows]
    return f'<span class="nw-ic">{sl.mark([s.get("kind") for s in ss if s.get("group") == "work"], old)}</span>'


def _run_row(r, token, old=False):
    """돌고 있음 행 하나 — 공용 두 줄 행(`rowpanel.row`). 판 줄 대화 보기 · 이슈 열기, 판 덧줄은 사슬 긴 꼴."""
    lines = _line(_talk_href(r), ui.icon("forum"), "대화 보기") + _run_menu_action(r, token)
    if r.get("iid") is not None:
        lines += _line(f'/issues/{int(r["iid"])}{_info_mark()}', ui.icon("article"), "이슈 열기")
    nxt = r.get("next") or []
    attrs = f' data-next="{int(nxt[0]["id"])}"' if nxt else ""
    if r.get("iid") is not None:
        # 폰에서 밀면 왼쪽 대화·오른쪽 정보(이슈 #2376) — 「이슈」 진행 중 행과 같은 표식
        attrs = f' data-iid="{int(r["iid"])}"' + attrs + flow_view.swipe_go_attrs(r["iid"], _talk_href(r))
    key = f'run-{int(r["iid"])}' if r.get("iid") is not None else f'run-bg-{r.get("bg8") or ""}'
    info = chain_html(nxt).split('<div class="nw-next">')[0]
    return rowpanel.row(key=key, icon="", icon_html=_run_mark([r], old),
                        title_html=_run_title(r), tail_html=_run_tail(r), acts_html=rowpanel.acts(lines, ""),
                        info_html=info, attrs=attrs)


def _free_row(free, old=False):
    """이슈 없는 세션 한 줄 행 — 「이슈 없는 세션 n — 이름 · … 외 k」, 판 줄은 세션마다 세션 목록 자리."""
    if not free:
        return ""
    names = [(r.get("title") or r.get("bg8") or "")[:_TITLE_CUT] for r in free]
    shown = " · ".join(names[:_FREE_NAMES])
    more = f" 외 {len(names) - _FREE_NAMES}" if len(names) > _FREE_NAMES else ""
    lines = "".join(_line("/sessions?s=" + urllib.parse.quote(r.get("bg8") or "", safe=""), ui.icon("forum"), n)
                    for r, n in zip(free, names))
    return rowpanel.row1(key="run-free", icon_html=_run_mark(free, old),
                         title_html=ui.esc(f"이슈 없는 세션 {len(free)} — {shown}{more}"),
                         acts_html=rowpanel.acts(lines, ""))


def _resv_row(r, hidden):
    """예약 행 하나 — 누르면 판과 시트가 이 이슈의 진단을 그때 받아 세우고(멈춤 행 `now_list._stall` 과 같다) 바닥에 「예약 변경」·「지금 띄우기」가
    선다. 예약은 그냥 두는 것이 기본이라 밀기는 없다(이슈 #20018 판단 13·34)."""
    import next_view      # 함수 안 — next_view 가 이 모듈을 싣는다
    iid, t = int(r["iid"]), r["turn"]
    word, rest = flow_view.word_rest(r, "예약")
    ic = ui.icon("account_tree") if t["tag"] == "wait:merge" else ui.icon("event")
    return rowpanel.row(key=f"resv-{iid}", icon="", icon_html=f'<span class="nw-ic st-acc">{ic}</span>',
                        title_html=_run_title(r), tail_html=f'<span class="nw-k st-acc">{ui.esc(word)}</span>'
                        + (f" · {ui.esc(rest)}" if rest else ""),
                        acts_html=rowpanel.acts(_line(f"/issues/{iid}{_info_mark()}", ui.icon("article"), "이슈 열기"), ""),
                        info_html=rowpanel.late(f"/issues/{iid}/{next_view.DIAG_ACTION}?on=now", "진단을 읽는 중", iid),
                        attrs=f' data-kind="resv" data-iid="{iid}"{rowpanel.FULL}' + (" hidden" if hidden else ""))


def _resv_sect(rows):
    """「돌고 있음」 아래 예약 절 — 이른 때부터 셋, 나머지는 「더 보기」. 0건이면 절이 없다."""
    import next_action      # 함수 안 — 처음 보이는 수(`PER_KIND`)는 손댈 것의 갈래와 같은 값이다
    if not rows:
        return ""
    cap = next_action.PER_KIND
    body = "".join(_resv_row(r, i >= cap) for i, r in enumerate(rows))
    if len(rows) > cap:
        body += (f'<button type="button" class="nw-more" data-more="resv" aria-expanded="false">'
                 f'예약 {len(rows) - cap}건 더 보기</button>')
    return _sect(f'예약 <span class="nw-cnt">{len(rows)}</span>', body)


def _sect(head_html, body, *, extra=""):
    return f'<section class="nw-sect"{extra}><div class="nw-head"><h2>{head_html}</h2></div>{body}</section>'


def _pin_row(r, token):
    """고정 행 하나(이슈 #20011 판 2 D2) — 공용 두 줄 행. 아이콘은 흐름 고리, 꼬리는 구획 낱말(`flow.BUCKETS` 이름) + 흐름 상태
    글, 판 줄은 대화 보기 · (흐름 동작) · 이슈 열기. 폰에서 밀면 왼쪽 대화·오른쪽 정보(돌고 있음 행과 같은 표식)."""
    import flow
    iid = int(r["iid"])
    talk = _talk_href(r)
    lines = (_line(talk, ui.icon("forum"), "대화 보기") + _run_menu_action(r, token)
             + _line(f"/issues/{iid}{_info_mark()}", ui.icon("article"), "이슈 열기"))
    word = next((name for b, name, _m in flow.BUCKETS if b == r.get("bucket")), "")
    word, status = flow_view.word_rest(r, word)
    tail = f'<span class="nw-k st-{flow_view.tail_tone(r)}">{ui.esc(word)}</span>' if word else ""
    if status:
        tail += (" · " if tail else "") + ui.esc(status)
    attrs = f' data-iid="{iid}"' + flow_view.swipe_go_attrs(iid, talk)
    return rowpanel.row(key=f"pin-{iid}", icon="", icon_html=f'<span class="nw-ic">{flow_view.ring(r)}</span>',
                        title_html=_run_title(r), tail_html=tail, acts_html=rowpanel.acts(lines, ""), attrs=attrs)


def render_pins(rows, *, token):
    """고정 조각(`GET /now/pins`, 이슈 #20011 판 2 D2) — 뿌리 `<div class="nw-pin">`. rows 는 `flow_view.pin_rows` 가 낸 고정
    차례 그대로다. 0건이면 뿌리만 서고 절이 없다 — 고정 없는 사람에게 빈 「고정」 머리를 세우지 않는다. 손댈 것·돌고 있음·
    오늘 끝남 절은 그대로라 고정 이슈가 거기에도 설 수 있다(그 절은 답·멈춤 신호 갈래다)."""
    rows = [r for r in rows if r.get("iid") is not None]
    body = ""
    if rows:
        head = f'{flow_view.PIN_NAME} <span class="nw-cnt">{len(rows)}</span>'
        body = _sect(head, "".join(_pin_row(r, token) for r in rows))
    return f'<div class="nw-pin" data-src="{ui.addr(PINS_PATH)}">{body}</div>'


def render_pins_fragment(token, *, now=None):
    """고정 조각 — 연결을 열어 `flow_view.pin_rows` → `render_pins`. 무엇이 터져도 조각 뿌리는 서고 경고 하나로 접는다."""
    try:
        conn = tracker.connect()
        try:
            rows = flow_view.pin_rows(conn, now=now, **flow_view._viewer())
        finally:
            conn.close()
        return render_pins(rows, token=token)
    except Exception as e:                                  # noqa: BLE001
        return '<div class="nw-pin">' + ui.alert("고정 이슈를 못 읽었다", f"{type(e).__name__}: {e}") + "</div>"


def render_cards(m, *, token):
    """돌고 있음 조각 — 뿌리 `<div class="nw-c">` 안에 절 하나(#2349 Task 7)와 그 아래 예약 절(이슈 #20018). 0건이어도 「도는 세션이 없다」와 맡길 거리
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
        old = bool(m.get("old"))
        rows = "".join(_run_row(r, token, old) for r in run) + _free_row(free, old)
        body += rows or ('<p class="nw-empty">도는 세션이 없다</p>'
                         f'<a class="nw-link" href="{ui.addr("/delegate")}">{ui.icon("outbox")} 맡길 거리 고르기</a>')
    resv = _resv_sect(m.get("resv") or []) if sess == "ok" else ""
    return f'<div class="nw-c" data-src="{ui.addr(CARDS_PATH)}"{refetch}>{_sect(head, body)}{resv}</div>'


# ── 오늘 끝남(#2349 Task 7, 판단 7·문항 18~21) ───────────────────────────────────

DONE_PATH = "/now/done"
# 처음 보이는 「쓸 수 있음」·「셀 단계 없음」 행의 상한 — 그 뒤 그런 행은 `hidden`. 못 쓰는 행(도는 중·기다림·내 차례·실패)은
# 접지 않는다(#2415 판단 8). 손댈 것 이슈 빼기와 같은 셈을 `web/now.js` `nwDone` 이 다시 한다(행 `data-cs`)
DONE_SHOW = 5
DONE_MORE = "/issues?view=made&order=done"   # 「오늘 처리 전부」 — 만든 순 「처리된 순」(#2348 판단 28·79 — 글자는 그대로, 가는 곳만)
EARLIER_MORE = "/merge"     # 「전에 끝남 · 아직 못 씀」 여섯 행 뒤 「나머지 n건 — 머지 큐 줄에서」(#2415 R22)
_DONE_WORD = {"close": "닫힘", "merge": "머지", "report": "리포트"}
_CAPPED = ("ok", "none")    # 다섯 상한에 드는 상태(판단 8)


def _unknown_stage():
    """단계를 못 쟀을 때의 행 — 「단계 모름」(셀 단계 없음 갈래, 판단 16). 「요청 없음」 안내는 달지 않는다(모를 뿐이다)."""
    return {"k": "none", "word": codestage.UNKNOWN, "det": "", "items": [], "worst": None, "none": False}


def _done_row(iid, stage, titles, reports, *, key, attrs, meta, events, now):
    """오늘 끝남·전에 끝남 행 하나(#2415 판단 6·20·21) — 아이콘 = 코드 상태, 제목 `#번호 제목`, 꼬리 = 단계 낱말 · 근거 + 폰
    띠. 판 줄 = 다음 걸음 · 리포트 열기 · 이슈 열기, 덧줄 = 「코드: … · 이슈: …」 · 저장소마다 단계 목록 · 오늘 사건 줄."""
    if iid in titles:
        name = f'<span class="num rp-dim">#{iid}</span> {ui.esc(titles[iid] or "")}'
        lines = codestage_view.fix_lines(stage.get("items"), now)
        if reports.get(iid) is not None:
            lines += _line(f'/issues/{iid}/report/{int(reports[iid])}', ui.icon("description"), "리포트 열기")
        lines += _line(f"/issues/{iid}{_info_mark()}", ui.icon("article"), "이슈 열기")
    else:
        name, lines = f'<span class="num rp-dim">#{iid}(삭제됨)</span>', ""     # 지운 이슈는 링크 없이(`recent._name`)
    return rowpanel.row(key=key, icon="", icon_html=codestage_view.state_icon(stage.get("k")), title_html=name,
                        tail_html=codestage_view.tail_html(stage) + codestage_view.band_html(stage.get("worst")),
                        acts_html=rowpanel.acts(lines, ""),
                        info_html=codestage_view.issue_info(stage, meta, now, events), attrs=attrs)


def render_done(groups, counts, titles, reports, *, stages=None, earlier=(), metas=None, events=None, now=None,
                more_href=DONE_MORE):
    """오늘 끝남 절 — 뿌리 `div.nw-done`. `groups` 는 `recent.today_done`, `counts` 는 `recent.today_counts`, `titles` 는
    이슈 id → 제목(없는 id = 삭제됨), `reports` 는 이슈 id → 최신 리포트 id.

    끝남 뒤 단계(#2415): `stages` = 이슈 id → `codestage.issue_stage` 결과(없는 이슈는 「단계 모름」), `earlier` =
    `codestage_facts.earlier` 결과, `metas` = 이슈 id → `issue_info` 의 meta("state"·"end_kind"·"done_at"), `events` = 이슈
    id → [(시각, 갈래)](없으면 묶음의 `kinds` 를 그 시각으로). 행 차례는 시각 순 그대로(판단 9). 쓸 수 있음·셀 단계 없음 행만 다섯째
    뒤를 숨기고(판단 8), 머리에 「아직 못 씀 n · 손댈 것 m」(판단 10). 오늘 행 아래 「전에 끝남 · 아직 못 씀 n」 층(R22 —
    여섯 행 뒤 「나머지 n건」), 끝 줄에 오늘 처리 전부 링크(수는 접기 전 사건 수)."""
    now = now or _dt.datetime.now()
    stages, metas, events = stages or {}, metas or {}, events or {}
    rows, shown, today = [], 0, []
    for g in groups:
        if g.get("issue_id") is None:
            continue
        iid = int(g["issue_id"])
        st = stages.get(iid) or _unknown_stage()
        today.append(st)
        hidden = False
        if st.get("k") in _CAPPED:
            hidden = shown >= DONE_SHOW
            shown += 1
        evs = events.get(iid)
        if evs is None:
            evs = [(g.get("at") or "", k) for k in g.get("kinds") or ()]
        attrs = f' data-iid="{iid}" data-cs="{ui.esc(st.get("k") or "none")}"' + (" hidden" if hidden else "")
        rows.append(_done_row(iid, st, titles, reports, key=f"done-{iid}", attrs=attrs, meta=metas.get(iid),
                              events=evs, now=now))
    body = "".join(rows) or '<p class="nw-empty">오늘 끝난 일이 아직 없다. 어제까지는 최근 처리에 있다</p>'
    earlier = list(earlier or ())
    if earlier:
        # 전에 끝남 행은 오늘 끝남의 다섯 상한·손댈 것 빼기(JS)에 들지 않는다 — `data-iid`·`data-cs` 를 달지 않는다
        body += f'<div class="cd-layer">전에 끝남 · 아직 못 씀 {len(earlier)}</div>'
        body += "".join(_done_row(int(iid), st, titles, reports, key=f"early-{int(iid)}", attrs="",
                                  meta=metas.get(int(iid)), events=(), now=now)
                        for iid, st in earlier[:codestage.EARLIER_CAP])
        if len(earlier) > codestage.EARLIER_CAP:
            body += (f'<a class="nw-link" href="{ui.esc(ui.addr(EARLIER_MORE))}">{ui.icon("format_list_bulleted")} '
                     f'나머지 {len(earlier) - codestage.EARLIER_CAP}건 — 머지 큐 줄에서</a>')
    c = {k: int((counts or {}).get(k) or 0) for k in _DONE_WORD}
    body += (f'<a class="nw-link" href="{ui.esc(ui.addr(more_href))}">{ui.icon("format_list_bulleted")} '
             f'오늘 처리 전부 — 닫힘 {c["close"]} · 머지 {c["merge"]} · 리포트 {c["report"]}</a>')
    notyet, mine = codestage.tally(today)
    head = "오늘 끝남"
    if notyet:
        head += f' <span class="nw-cnt">아직 못 씀 {notyet}{f" · 손댈 것 {mine}" if mine else ""}</span>'
    return f'<div class="nw-done" data-src="{ui.addr(DONE_PATH)}">{_sect(head, body)}</div>'


def _done_metas(conn, iids):
    """이슈 id → (`codestage_view.issue_info` 의 meta, 제목) — 사슬 상태·닫힌 시각은 `chain_index`, 끝 갈래·제목은
    `issue_meta_map`(쿼리 둘)."""
    iids = sorted({int(i) for i in iids})
    if not iids:
        return {}, {}
    chain = tracker.chain_index(conn)
    meta = tracker.issue_meta_map(conn, iids)
    metas = {}
    for iid in iids:
        _root, state, done_at = chain.get(iid, (iid, "", None))
        metas[iid] = {"state": state or "", "end_kind": (meta.get(iid) or {}).get("end_kind") or "",
                      "done_at": done_at or ""}
    return metas, {iid: m["title"] for iid, m in meta.items()}


def _live_flows(iids):
    """열린 이슈의 R23 재료 `{이슈 id: {"bucket", "layer", "live"}}` — `codestage.issue_stage` 가 읽는 것은 `live`(산 세션이
    있나) 하나라 세션 목록 캐시만 본다(`flow.one` 은 행마다 워크트리 조회 git 을 친다 — 지금 쪽은 자주 열린다). 캐시만 읽는다:
    `_assembled` 에 `now` 를 주면 캐시를 건너뛰고 조각마다 목록을 통째로 모은다(실측 ~10초). 캐시가 비었거나 못 읽으면 산
    세션 없음으로 본다(「머지 요청 전」 내 차례). 잴 이슈가 없으면 부르지 않는다."""
    if not iids:
        return {}
    live = set()
    try:
        (srows, _notes, _hidden), _stale = sl._assembled(False, None, wait=False)
        live = {int(s["iid"]) for s in srows if s.get("iid") is not None and s.get("live")}
    except Exception:                                       # noqa: BLE001 — 세션 목록이 단계 그림을 막으면 안 된다
        pass
    return {int(i): {"bucket": "", "layer": "", "live": int(i) in live} for i in iids}


def render_done_fragment(token, now=None):
    """오늘 끝남 조각(`GET /now/done`) — 오늘 00:00 뒤 사건 → `today_done`·`today_counts` → `render_done`. 끝남 뒤 단계(#2415)는
    `codestage_facts.for_issues`·`earlier` 가 재고, 그 둘이 터지면 단계 없이 그린다(행은 「단계 모름」, 층은 없음). 무엇이
    터져도 조각 뿌리는 서고 `data-refetch` 로 다시 받는다."""
    import codestage_facts
    import recent       # 함수 안 — 조각을 그릴 때만 싣는다(#2348 판 2 부터 recent 는 merge_queue 를 끌지 않는다)
    now_ = now or _dt.datetime.now()
    try:
        conn = tracker.connect()
        try:
            rows = recent._rows(conn, recent.today_since(now), recent.MAX_N)
            groups = recent.today_done(rows)
            titles = recent._titles(conn, rows)
            today_ids = [int(g["issue_id"]) for g in groups if g.get("issue_id") is not None]
            reports = tracker.latest_report_ids(conn, today_ids)
            metas, _t = _done_metas(conn, today_ids)
            try:
                flows = _live_flows([i for i in today_ids if metas.get(i, {}).get("state") != "done"])
                stages = codestage_facts.for_issues(conn, today_ids, now_, flows=flows)
            except Exception:                               # noqa: BLE001 — 단계를 못 재도 행은 선다(단계 모름)
                stages = {}
            try:
                earlier = codestage_facts.earlier(conn, today_ids, now_)
            except Exception:                               # noqa: BLE001
                earlier = []
            if earlier:
                more, more_titles = _done_metas(conn, [iid for iid, _st in earlier])
                metas.update(more)
                titles = {**more_titles, **titles}
                reports = {**tracker.latest_report_ids(conn, [iid for iid, _st in earlier]), **reports}
            events = {}
            for r in rows:
                if r.get("issue_id") is not None and r.get("kind") in _DONE_WORD:
                    events.setdefault(int(r["issue_id"]), []).append((r.get("at") or "", r["kind"]))
        finally:
            conn.close()
        return render_done(groups, recent.today_counts(rows), titles, reports, stages=stages, earlier=earlier,
                           metas=metas, events=events, now=now_)
    except Exception as e:                                  # noqa: BLE001
        return (f'<div class="nw-done" data-src="{ui.addr(DONE_PATH)}" data-refetch="{ui.addr(DONE_PATH)}">'
                + ui.alert("오늘 끝남을 못 읽었다", f"{type(e).__name__}: {e}") + "</div>")


MERGE_HEAD = '머지·내보내기 <span class="nw-cnt">저장소마다 끝 단계까지</span>'   # #2415 판단 17(옛 「머지·push」)


def _repo_row(rs, *, token, now, push_keys, titles):
    """「머지·내보내기」 저장소 한 행(#2415 R15·판단 19) — 아이콘 = 저장소 상태, 제목 「이름 · 낱말」, 꼬리 = 근거(띠 없음).
    판 줄 = 다음 걸음(머지 실패) · 「지금 push — 이름」(push 저장소만, 확인 화면으로 간다) · 「머지 큐 열기 — 이름 줄」, 덧줄 =
    저장소 시트 몸통(`codestage_view.repo_info`)."""
    key, label, k = rs.get("key") or "", rs.get("label") or "", rs.get("k")
    lines = codestage_view.fix_lines(rs.get("fails"), now)
    if key in push_keys:
        lines += _form("/merge/push", token, (("repo", key), ("back", "/merge")), f"지금 push — {label}",
                       ui.icon("upload"), cls="mi")
    lines += _line(f"/merge#lane-{key}", ui.icon("format_list_bulleted"), f"머지 큐 열기 — {label} 줄")
    title = f'<span class="w">{ui.esc(label)}</span> · {codestage_view.word_html(k, rs.get("word") or "")}'
    return rowpanel.row(key=f"merge-{key}", icon="", icon_html=codestage_view.state_icon(k), title_html=title,
                        tail_html=ui.esc(rs.get("det") or ""), acts_html=rowpanel.acts(lines, ""),
                        info_html=codestage_view.repo_info(rs, now, titles))


def merge_row(s, *, token, now=None):
    """「머지·내보내기」 절(#2415 판단 17·19, R15 — 옛 「머지·push」 한 행) — 머리 + 저장소마다 한 행(등록 차례,
    `now_model.side` 의 `repos`) + 머지 요청 줄 자리(`merge_band.now_slot_html`, 이슈 #1328 결정 15 — 줄이 없어도 자리는 서서
    30초마다 새 요청을 본다). 저장소 행을 못 읽었으면(`repos` 가 예외) 「머지·내보내기를 못 읽었다」 한 줄, 요청 줄 자리는 그대로.
    push 대기 커밋 수는 저장소 시트·머지 큐 몫이다(대응표 7절). 경고 줄은 손댈 것의 경고 갈래로 옮겼다."""
    import merge_band
    import merge_queue
    now = now or _dt.datetime.now()
    mrows = s.get("mrows")
    if mrows is None:
        mrows = {"rows": [], "more": 0}
    repos = s.get("repos")
    if isinstance(repos, BaseException):
        rows = ui.alert("머지·내보내기를 못 읽었다", f"{type(repos).__name__}: {repos}")
    else:
        push_keys = set(merge_queue.push_repos())
        titles = s.get("repo_titles") or {}
        rows = "".join(_repo_row(rs, token=token, now=now, push_keys=push_keys, titles=titles) for rs in repos or ())
    return _sect(MERGE_HEAD, rows + merge_band.now_slot_html(mrows))


# 머지 실패 행의 재시도·내리기 뒤 토스트(이슈 #1327 B9) — `/?nx=` 의 고정 값만 받는다(되울리지 않는다)
NX_TOAST = {"retry": "머지 큐에 다시 올렸다 — 머지·내보내기 의 머지 차례로 센다", "dismiss": "실패한 머지 요청을 내렸다",
            # 결정 판 「제안대로」가 받지 않은 결정이 있다(리뷰 I2, `flow.NOW_REFUSED_LOC`) — JS 로 보냈으면 엔진이 같은 글을 띄운다
            "refused": "받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다"}


def _wait_slot(cls, path, head):
    """조각 자리(`data-frag`, web/frag.js 가 조각 뿌리로 바꾼다) — 그 절 머리 + 「불러오는 중…」 한 줄."""
    return (f'<div class="{cls} frag-wait" data-frag="{ui.addr(path)}">'
            + _sect(head, '<p class="nw-wait meta">불러오는 중…</p>') + "</div>")


def render_page(token, *, added=None, snap=None, now=None, nx=""):
    """「지금」 쪽 골격(#2349 Task 8) — `.nw-pg` 한 단: 고정 자리(이슈 #20011 판 2) → 손댈 것 자리 → 방금 처리 자리 → 돌고 있음 자리 → 오늘 끝남 자리 →
    머지·내보내기 절 → 새로 맡기기 자리 → 할 일 입력. 조각 자리(`data-frag`)라 첫 그림은 막히지 않는다. 알림 경로 띠는 판 밖 맨 위.
    조각 경로는 글자로만 둔다 — 그 모듈들(`next_view`·`delegate_view`)을 이 모듈이 부르지 않는다. 지금 쪽은 플러그인 조각 자리
    `now.tokens` 를 부르지 않는다(고정 결정 — 자리 등록은 그대로). 신호 띠 자리 `now.tiles` 는 오늘 화면과 함께 걷었다(#2348 판 4)."""
    band, merge_html = "", ""
    try:
        conn = tracker.connect()
    except Exception as e:                                  # noqa: BLE001
        conn = None
        merge_html = ui.alert("머지·내보내기를 못 읽었다", f"{type(e).__name__}: {e}")
    if conn is not None:
        try:
            band = ui.sink_banner(notify.sink_health(conn))
        except Exception:                                   # noqa: BLE001 — 띠 하나가 화면을 죽이면 안 된다
            band = ""
        try:
            merge_html = merge_row(now_model.side(conn, snap), token=token)
        except Exception as e:                              # noqa: BLE001
            merge_html = ui.alert("머지·내보내기를 못 읽었다", f"{type(e).__name__}: {e}")
    body = (band + '<div class="nw-pg" data-own-ptr>'
            # 고정 자리(이슈 #20011 판 2 D2) — 머리·「불러오는 중」 없는 빈 자리. 고정 없는 사람에게 「고정」 머리가 번쩍이지 않게
            + f'<div class="nw-pin" data-frag="{ui.addr(PINS_PATH)}"></div>'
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
             f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script><script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script>"
             f"<script>{ui.NEXT_JS}</script>"
             f"<script>{ui.DIAG_JS}</script><script>{ui.RESV_JS}</script>"
             f"<script>{ui.MERGE_BAND_JS}</script>")
    return ui.page(TITLE, body, active="/", fresh="issues decisions perms")


def render_cards_fragment(token, *, now=None):
    """왼쪽 카드 조각(`GET /now/cards`) — 연결을 열어 `build` → `render_cards`. 무엇이 터져도 조각 뿌리는 선다."""
    try:
        conn = tracker.connect()
        # 팀 모드는 로그인한 사람 몫만 — 차례별 보기와 같은 인자(개인 모드는 빈 인자, 머지 전 리뷰 Important 1)
        return render_cards(now_model.build(conn, now=now, **flow_view._viewer()), token=token)
    except Exception as e:                                  # noqa: BLE001
        return '<div class="nw-c">' + ui.alert("지금 카드를 만들지 못했다", f"{type(e).__name__}: {e}") + "</div>"


def _info_mark():
    """정보를 고른 링크의 표지(`talkview.INFO_MARK`, 이슈 #20090) — 산 세션 이슈의 정보 면이 대화로 넘기지 않는다.
    talkview 가 이 모듈을 싣는 쪽이라 늦게 읽는다."""
    import talkview
    return talkview.INFO_MARK
