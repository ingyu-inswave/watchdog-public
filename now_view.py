"""옛 첫 화면 「지금」의 조각 함수(이슈 #1214 → #2349). 「지금」 화면은 #20145 판 2 로 걷었다 — 남은 것은 다른 화면이 쓰는
조각 함수다.

- 「끝나면 →」 사슬(`chain_html`·`chain_short`)과 머지 띠의 「끝나면」 한 줄(`next_line`) — 흐름 판 덧줄(`flow_view`)·머지 띠
  (`merge_band`)가 쓴다.
- 멈춤 행의 그림 조각(`_stall_meta`·`_stall_secondary`·`stall_left`·`stall_closing`·`stall_archive`·`_form`)과 대화 주소
  (`_talk_href`) — `next_view`·`todos` 가 빌린다(`now_list` 는 #20192 로 걷었다).

판정은 `now_model`(그 아래 `flow`)이 했다. 여기는 그리기만 한다. 아이콘 이름은 `ui.icon("이름")` 글자 그대로 써야
`icon_scan` 이 줍는다(사전·변수로 넘기면 폰트에서 빠진다)."""
import urllib.parse

import chain_state
import issues
import now_model
import sessionlist as sl
import tracker
import ui

CHAIN_FULL_MAX = 5          # 다음 판이 이보다 많으면 첫 판·끝 판만 이름, 가운데는 번호(계획 D6)
_TITLE_CUT = 24             # 사슬 줄 판 이름 앞 글자 수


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
    """사슬 짧은 꼴 글(판단 77) — 「다음 #N 외 n판 · 자동|사람」. 빈 목록이면 빈 글. 흐름 판 덧줄(`flow_view`)이 쓴다."""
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
    """할 일 화면과 알림함이 쓰는 멈춤 행의 보조 동작 [(라벨, 아이콘 html, 주소, 필드, 툴팁)]. 끊긴 회차는 보관, 그 밖은 대기로, 정상 종료는 닫기 더.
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
