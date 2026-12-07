"""맡길 거리(`/delegate`)의 그림과 POST 손잡이(이슈 #1228, 시안 #1224 r2 `index.html` 을 `dlg-` 이름으로 옮겼다).

- 쪽 `/delegate` 는 목록을 바로 그린다(SQLite 질의라 막히지 않는다). 세션 상태를 아직 모으는 중이면 목록 뿌리만
  `data-frag`·`data-refetch` 로 백오프해 다시 받는다(계획 D18).
- 데스크톱 표(`.dlg-desk`)와 폰 목록(`.dlg-phone`)을 함께 그리고 1180px 에서 갈아 보인다(계획 D12). 키보드 항목
  (`data-nav-item`)은 데스크톱 표에만 단다.
- 채운 단추는 화면에 하나(결정 18, 계획 D13): 첫 덩어리 머리 → 없으면 바로 첫 행 「맡기기」 → 바로가 비면 「#N 정리하러」.
- 맡기기·묶어 맡기기의 발사는 `issues.handle_session_launch` 한 길이고 도달성 실패만 막는다(계획 D2·D5).
- 맡기는 단추가 있는 판과 확인 줄은 어느 저장소 폴더에서 뜨는지 말한다(이슈 #20028 pan2 결정 76·78·79). 거기서 세션을 못 띄우면
  맡기기 대신 「발사 준비 화면」이고, 저장소가 갈린 묶음은 잠근다. 서버도 이슈를 만들거나 띄우기 전에 거절한다.
"""
import datetime as dt
import html as _html
import re
import sqlite3
import threading
import urllib.parse

import delegate_model as dm
import issues
import preflight
import repo_pick
import repos
import rowpanel
import tracker
import ui

PATH = "/delegate"
LIST_PATH = "/delegate/list"
CARD_PATH = "/delegate/card"
TITLE = "맡길 거리"

_HINT_ABBR = ("자동 분류가 붙인 제안 — 클로드: 클로드에게 맡길 일 · 내가: 내가 직접 할 일 · "
              "안 함: 할 필요가 없어 보이는 일 · 제안 없음: 아직 분류 전")
_DESC_READY = ("크기 S, 「정리자:사람」 꼬리표 없음, 분류 제안 「내가」 아님. "
               "위임 큐에 넣은 이슈가 있으면 맨 앞에 선다(지금 {n}건)")
_DESC_TIDY = "「정리자:사람」 꼬리표가 붙은 것 — 범위·크기를 사람이 정한 뒤 맡긴다"
_DESC_OTHER = "크기가 M·L 이거나 아직 없는 것, 내가 직접 하기로 한 것(담당 「직접」 또는 분류 제안 「내가」)"
_PENDING = "세션 상태를 모으는 중 — 끊긴 회차가 섞여 있을 수 있다"
_TIP_GIVE = "세션 하나를 띄워 클로드에게 맡긴다"
_TIP_TIDY = "이슈 상세의 편집 칸을 열어 범위·크기를 정한다"
_TIP_OPEN = "이슈 상세에서 크기·범위를 본다"
_TIP_READY = "이슈 상세의 띄우기 줄에서 저장소를 바꾸거나 고칠 것을 본다"
SPLIT = "저장소가 갈린다"
_SPLIT_WHY = "한 세션은 한 폴더에서 돈다. 한 저장소 것만 남기면 맡길 수 있다."


def bundle_href(head):
    """덩어리 확인 줄을 편 채 그리는 주소(계획 D9) — 접두 없는 경로라 그리는 자리가 `ui.addr` 을 씌운다."""
    return PATH + "?bundle=" + urllib.parse.quote(head or "", safe="")


def _issue_href(iid):
    return f"/issues/{iid}?back={PATH}"


def _talk_href(iid):
    return f"/issues/{iid}/talk"


def _size(r):
    return r.get("size") or "없음"


def _age(r):
    a = r.get("age")
    return "—" if a is None else f"{a}일"


def _prio(r):
    if r.get("prio") != "high":
        return ""
    return f'<span class="dlg-prio">{ui.icon("priority_high")}높음</span>'


def _shown_title(r, head):
    """덩어리 안 행은 머리를 뗀 나머지만 보인다(결정 2) — 원 제목은 `title` 속성."""
    if head:
        h, rest = dm.split_head(r.get("title"))
        if h == head:
            return rest
    return r.get("title") or ""


# ── 동작 부품 ────────────────────────────────────────────────────────────────
# 행 안에는 단추가 없다(이슈 #2308 판단 4·5) — 동작은 숨은 `.rp-acts` 에 두고 판(폰 시트·데스크톱 오른쪽 판, 공용 부품
# `rowpanel`)이 줄로 보인다. 주 동작은 그 행이 지금껏 가진 단추 그대로다: 바로 → 맡기기, 정리 → 정리하러, 그 밖 → 열기.

GIVE_LABEL = "맡기기 — 10초 안에 되돌릴 수 있다"
_ICON = {"ready": "outbox", "tidy": "edit_note", "other": "description"}


def _stopped(r):
    """이 이슈의 저장소에서 세션을 못 띄우나 — 저장소를 안 잰 행은 아니다."""
    return bool(r.get("place")) and bool(repo_pick.blocked(r["place"]))


def _ready_href(iid):
    return _issue_href(iid) + "#launch"


def _ready_item(r):
    return f'<a class="mi" href="{ui.addr(_ready_href(r["id"]))}"{ui.tip(_TIP_READY)}>{ui.icon("launch")}발사 준비 화면</a>'


def _place_info(r, kind):
    """판의 띄우기 줄(pan2 결정 78) — 맡기는 단추가 있는 행에만 선다. 바꾸는 길은 같은 판의 「이슈 열기」다."""
    return f'<div class="rk-card">{repo_pick.launch_line(r["place"])}</div>' if kind != "tidy" and r.get("place") else ""


def _give_form(r, token, *, label=GIVE_LABEL):
    """맡기기 폼 — 평범한 POST 라 스크립트 없이도 선다. 스크립트(`web/delegate.js`)는 제출을 막고 10초 유예
    (`esqSwipe.defer`)로 보낸다(판단 14). `data-open` 은 「방금 처리」 줄의 대화 보기 주소다."""
    iid = r["id"]
    return (f'<form class="dlg-give" method="post" action="{ui.addr(f"/delegate/give/{iid}")}"'
            f' data-open="{ui.addr(_talk_href(iid))}" data-id="{iid}">'
            f'{ui.hidden("token", token)}<button type="submit" class="mi"{ui.tip(_TIP_GIVE)}>'
            f'{ui.icon("outbox")}{ui.esc(label)}</button></form>')


def _later_form(r, token, *, sw=False):
    """나중에 — 보관 기한까지 맡길 거리에서 빠진다(기한이 지나면 돌아오고, 그 전에는 보관 목록에서 되살린다).
    폰 왼쪽 밀기가 이 폼을 누른다(`data-sw="later"`, 행의 `data-swipe-l="later"`)."""
    day = issues._archive_default()
    mark = ' data-sw="later"' if sw else ""
    return (f'<form class="dlg-later" method="post" action="{ui.addr("/issues/%s/archive" % r["id"])}"{mark}>'
            + ui.hidden("token", token) + ui.hidden("until", day) + ui.hidden("back", PATH)
            + f'<button type="submit" class="mi">{ui.icon("snooze")}나중에 — {ui.esc(day[5:])} 까지 보관</button></form>')


def _open_item(r, label="이슈 열기"):
    return (f'<a class="mi" href="{ui.addr(_issue_href(r["id"]))}"{ui.tip(_TIP_OPEN)}>'
            f'{ui.icon("open_in_new")}{ui.esc(label)}</a>')


def _tidy_item(r):
    loc = issues.detail_loc(r["id"], PATH, edit=True)
    return f'<a class="mi" href="{ui.esc(ui.addr(loc))}"{ui.tip(_TIP_TIDY)}>{ui.icon("edit_note")}정리하러</a>'


def _tidy_btn(r, *, fill=False, label="정리하러"):
    """바로가 비었을 때 빈 칸 안의 「#N 정리하러」 — 행 밖 단추라 화면의 채운 단추 하나가 될 수 있다."""
    cls = "btn sm dlg-fill" if fill else "btn sm ghost"
    loc = issues.detail_loc(r["id"], PATH, edit=True)
    return (f'<a class="{cls}" href="{ui.esc(ui.addr(loc))}"{ui.tip(_TIP_TIDY)}>'
            f'{ui.icon("edit_note")}{ui.esc(label)}</a>')


def _acts(r, kind, token, *, sw=False):
    """판의 줄과 주 동작(시안 대응표 「맡길 거리」 줄) — 숨은 `.rp-acts` 하나. 줄 순서는 시안 판 그대로다."""
    if kind == "ready":
        return rowpanel.acts(_tidy_item(r) + _later_form(r, token, sw=sw) + _open_item(r),
                             _ready_item(r) if _stopped(r) else _give_form(r, token))
    if kind == "tidy":
        return rowpanel.acts(_later_form(r, token, sw=sw) + _open_item(r), _tidy_item(r))
    # 「그 밖」의 맡기기는 크기가 어긋난 일을 밀어 넣는 쪽이라 주 동작이 아니라 줄이다(결정 64 — 위험이 다른 동작은 다르게 보인다)
    anyway = (_ready_item(r) if _stopped(r) else
              _give_form(r, token, label=f"그래도 맡기기 — 크기 {_size(r)} · 10초 안에 되돌릴 수 있다"))
    return rowpanel.acts(anyway + _later_form(r, token, sw=sw), _open_item(r, "열기"))


# ── 행 ───────────────────────────────────────────────────────────────────────

def _desk_row(r, kind, token, *, head="", more=False):
    """데스크톱 표 한 행(40px) — 번호·제목·크기·대기·분류 제안은 글이고 끝 칸은 `chevron_right` 뿐이다. 행을 누르면 오른쪽
    판(`web/rowpanel.js`)이 열린다. 판이 읽는 꼬리 줄(`.rp-tail`)은 숨겨 둔다 — 표에서는 칸들이 같은 것을 보인다."""
    cls = "dlg-row rp-row" + (" dlg-more" if more else "")
    title = r.get("title") or ""
    return (f'<tr class="{cls}" data-nav-item data-key="dlg-d-{r["id"]}" data-id="{r["id"]}"{rowpanel.ARIA}>'
            f'<td class="num">#{r["id"]}</td>'
            f'<td class="ttl"><span class="rp-t" title="{ui.esc(title)}">{_prio(r)}{ui.esc(_shown_title(r, head))}</span>'
            f'<span class="rp-tail" hidden>{ui.esc(_phone_meta(r))}</span>{_acts(r, kind, token)}'
            f'{rowpanel.info(_place_info(r, kind))}</td>'
            f'<td>{ui.esc(_size(r))}</td><td class="num">{_age(r)}</td>'
            f'<td class="hintc">{ui.esc(dm.hint_label(r))}</td>'
            f'<td class="cue"><span class="msr rp-cue" aria-hidden="true">{rowpanel.CUE}</span></td></tr>')


def _phone_meta(r):
    parts = [f"#{r['id']}", f"크기 {_size(r)}"]
    if r.get("age") is not None:
        parts.append(f"{r['age']}일 대기")
    parts.append(f"분류 제안 {dm.hint_label(r)}")
    return " · ".join(parts)


def _phone_row(r, kind, token, *, head="", more=False):
    """폰 두 줄 행 — 행을 누르면 아래 시트, 왼쪽 밀기는 세 묶음 모두 나중에(판단 13). 오른쪽 밀기는 없다 — 맡기기는 세션을
    띄우는 바깥 영향이라 밀기에 두지 않는다."""
    title = r.get("title") or ""
    return rowpanel.row(key=f"dlg-p-{r['id']}", icon=_ICON[kind],
                        title_html=f'<span title="{ui.esc(title)}">{_prio(r)}{ui.esc(_shown_title(r, head))}</span>',
                        tail_html=ui.esc(_phone_meta(r)), acts_html=_acts(r, kind, token, sw=True),
                        info_html=_place_info(r, kind),
                        cls="dlg-prow" + (" dlg-more" if more else ""),
                        attrs=f' data-id="{r["id"]}" data-swipe-l="later"')


def _thead():
    return ('<colgroup><col class="c-num"><col><col class="c-size"><col class="c-age"><col class="c-hint">'
            '<col class="c-cue"></colgroup><thead><tr><th class="num" scope="col">번호</th><th scope="col">제목</th>'
            '<th scope="col">크기</th><th class="num" scope="col">대기</th>'
            f'<th scope="col"><abbr title="{ui.esc(_HINT_ABBR)}">분류 제안</abbr></th>'
            '<th class="cue" scope="col"><span class="sr">동작은 판에서</span></th></tr></thead>')


# ── 덩어리와 확인 줄 ──────────────────────────────────────────────────────────

def _chunk_head_text(c):
    return (f'<b>제목이 「{ui.esc(c["head"])}」로 시작하는 {len(c["rows"])}건</b>'
            f'<span class="muted">분류 제안 {ui.esc(dm.hint_summary(c["rows"]))}</span>')


def _chunk_btn(c, *, fill, nav, wide=False):
    cls = "btn sm dlg-fill" if fill else "btn sm ghost"
    if wide:
        cls += " dlg-wide"
    main = " data-nav-main" if nav else ""
    return (f'<a class="{cls}"{main} href="{ui.esc(ui.addr(bundle_href(c["head"])))}">'
            f'{ui.icon("outbox")}<span>{len(c["rows"])}건을 한 세션에 묶어 맡기기</span></a>')


def _split_text(rows):
    return " · ".join(f"{name} {n}건" for name, n in dm.repo_counts(rows))


# 묶음 본문에 원래 이슈의 번호와 제목이 실린다 — 개인 이슈가 섞였어도 간다(결정 65·72 「바깥에 닿는지 말한다」)
_TO_TEAM = '<p class="rk-tail">팀 이슈로 만든다. 고른 이슈의 번호와 제목이 팀 서버로 간다.</p>'


def _bundle_place(rows):
    """`(확인 줄의 저장소 칸, 단추를 잠그나)`(pan2 결정 79) — 체크마다 달라질 칸을 모두 싣고 지금 맞는 하나만 보인다: 저장소마다 띄우기 줄
    (`data-dlg-at`, 모두 안 고른 것이면 `data-none` 쪽)과 「저장소가 갈린다」 칸(`data-dlg-split`). 체크를 바꾸면 `web/delegate.js` 의
    `count` 가 같은 규칙으로 다시 고른다."""
    if not all(r.get("place") for r in rows):
        return "", False
    split = len(dm.repo_counts(rows)) > 1
    none = not any(r["place"]["picked"] for r in rows)
    lines, lock = "", split
    for (key, unpicked), st in {(r["place"]["key"], not r["place"]["picked"]): r["place"] for r in rows}.items():
        on, stop = not split and unpicked == none, bool(repo_pick.blocked(st))
        lock = lock or (on and stop)
        lines += (f'<div class="rk-card" data-dlg-at="{ui.esc(key)}"{" data-none" if unpicked else ""}{" data-stop" if stop else ""}'
                  f'{"" if on else " hidden"}>{repo_pick.launch_line(st)}{_TO_TEAM if st["to_team"] else ""}</div>')
    return (f'<div class="rk-at" role="status">{lines}<div class="rk-note rk-warn" data-dlg-split{"" if split else " hidden"}>'
            f'<h3>{ui.icon("priority_high")}{SPLIT}</h3><p><span>{ui.esc(_split_text(rows))}</span>. {_SPLIT_WHY}</p></div></div>'), lock


def _repo_marks(r):
    """체크 칸이 싣는 저장소 — 스크립트가 세는 재료."""
    st = r.get("place")
    return (f' data-repo="{ui.esc(st["key"])}" data-name="{ui.esc(dm.place_name(st))}"{" data-picked" if st["picked"] else ""}'
            if st else "")


def _confirm(c, token, *, phone=False):
    """확인 줄(결정 16·58, 계획 D9) — 넣을 이슈 체크(기본 모두), 두 건 미만이면 스크립트가 단추를 끈다."""
    n, head = len(c["rows"]), c["head"]
    where, lock = _bundle_place(c["rows"])
    lis = "".join(f'<li><label><input type="checkbox" name="ids" value="{r["id"]}"{_repo_marks(r)} checked> '
                  f'#{r["id"]} {ui.esc(_shown_title(r, head))}</label></li>' for r in c["rows"])
    title = f'<p><b>{ui.esc(head)} {n}건 묶어 맡기기</b></p>' if phone else ""
    return (f'<form class="dlg-cf{" card" if phone else ""}" method="post" action="{ui.addr("/delegate/bundle")}">'
            f'{title}<p>새 이슈 「{ui.esc(head)} {n}건 묶음」을 만들고 그 이슈로 세션 하나를 띄운다. 원래 이슈 {n}건은 '
            '그대로 남고, 묶음이 도는 동안 이 화면에서 빠진다. 세션은 고친 이슈를 하나씩 닫고, 끝나면 묶음 이슈도 닫는다.</p>'
            f'<ul>{lis}</ul>{where}{ui.hidden("head", head)}{ui.hidden("token", token)}'
            f'<div class="dlg-cfbtns"><button type="submit" class="btn sm dlg-fill" data-min="{dm.PICK_MIN}"{" disabled" if lock else ""}>'
            f'{ui.icon("outbox")}<span>{n}건 묶어 맡기기</span></button>'
            f'<a class="btn sm ghost" data-act="cancel" href="{ui.addr(PATH)}">그만두기</a></div></form>')


# ── 묶음 도는 중 줄(결정 47, 계획 D15) ─────────────────────────────────────────

def _at_text(at):
    d = None
    try:
        d = dt.datetime.fromisoformat(at) if at else None
    except ValueError:
        d = None
    return d.strftime("%m-%d %H:%M") if d else ""


def _run_line(b):
    k = b.get("kind")
    if k == "run":
        st = f'<span class="st run">{ui.icon("progress_activity")}묶음 도는 중</span>'
    elif k == "stall":
        st = (f'<a class="st bad" href="{ui.addr("/")}">{ui.icon("warning")}묶음 멈춤 — 지금 화면에서 다시 띄우기</a>')
    elif k == "pending":
        st = '<span class="st">묶음 — 세션 상태 모으는 중</span>'
    else:
        st = '<span class="st">묶음 대기</span>'
    at = _at_text(b.get("at") or "")
    bits = [f'#{b["id"]} {ui.esc(b.get("title") or "")}' + (f" — {at} 띄움" if at else ""), f'남은 {int(b.get("left") or 0)}건']
    return (f'<div class="dlg-run">{st}<span>{" · ".join(bits)}</span>'
            f'<a class="btn sm ghost" href="{ui.addr(_talk_href(b["id"]))}">{ui.icon("forum")}대화 보기</a></div>')


# ── 묶음 셋 ──────────────────────────────────────────────────────────────────

def _fill_target(m):
    """채운 단추 자리 하나 — `("chunk", 0)` · `(None, None)`. 행 안에는 단추가 없어서(이슈 #2308 판단 4) 채운 단추가 설
    자리는 첫 덩어리 머리의 「묶어 맡기기」와, 바로가 비었을 때 빈 칸 안의 「#N 정리하러」(`_ready` 가 직접 채운다)뿐이다.
    판 안의 채운 단추(주 동작)는 판마다 하나라 화면 단추 수에 들지 않는다."""
    if m.get("chunks"):
        return "chunk", 0
    return None, None


_HINT_PHONE = "행을 누르면 동작 · 왼쪽으로 밀면 나중에"


def _section(sid, title, n, desc, inner, *, hint=False):
    """묶음 하나 — `hint` 면 절 머리 아래 한 줄 안내(판단 16)를 단다(행이 있는 첫 묶음 하나에만)."""
    return (f'<section class="dlg-sec" id="{sid}" aria-labelledby="{sid}-h"><h2 id="{sid}-h">{ui.esc(title)} '
            f'<span class="cnt">{int(n)}</span></h2><p class="dlg-desc">{ui.esc(desc)}</p>'
            f'{rowpanel.hint(_HINT_PHONE, rowpanel.DESK_HINT) if hint else ""}{inner}</section>')


def _ready(m, token, bundle, fill):
    queue, chunks, singles = m.get("queue") or [], m.get("chunks") or [], m.get("singles") or []
    runs = "".join(_run_line(b) for b in m.get("bundles") or ())
    if not (queue or chunks or singles):
        tidy = m.get("tidy") or []
        if tidy:
            n = (m.get("counts") or {}).get("tidy", len(tidy))
            body = (f'<div class="dlg-empty"><p>지금 바로 맡길 이슈가 없다. 사람이 먼저 정리할 것 {int(n)}건 가운데 맨 위부터 '
                    f'정리하면 여기로 온다.</p>{_tidy_btn(tidy[0], fill=True, label="#%s 정리하러" % tidy[0]["id"])}</div>')
        else:
            body = '<div class="dlg-empty"><p>지금 바로 맡길 이슈가 없다</p></div>'
        return runs + body
    kind, at = fill
    desk, phone = [], []
    if queue:
        desk.append("<tbody>" + "".join(_desk_row(r, "ready", token) for r in queue) + "</tbody>")
        phone.extend(_phone_row(r, "ready", token) for r in queue)
    for i, c in enumerate(chunks):
        open_ = bundle == c["head"]
        cf = kind == "chunk" and at == i
        btn = "" if open_ else _chunk_btn(c, fill=cf, nav=True)
        rows_d = "".join(_desk_row(r, "ready", token, head=c["head"]) for r in c["rows"])
        conf = f'<tr class="dlg-cfrow"><td colspan="6" class="dlg-cfcell">{_confirm(c, token)}</td></tr>' if open_ else ""
        desk.append(f'<tbody class="dlg-bundle" data-bundle="{ui.esc(c["head"])}"><tr class="dlg-bhead" data-nav-item>'
                    f'<th colspan="6" scope="rowgroup"><div class="dlg-bh"><div class="dlg-bh-t">{_chunk_head_text(c)}</div>'
                    f'{btn}</div></th></tr>{conf}{rows_d}</tbody>')
        pbtn = "" if open_ else _chunk_btn(c, fill=cf, nav=False, wide=True)
        pconf = _confirm(c, token, phone=True) if open_ else ""
        phone.append(f'<div class="dlg-pbundle" data-bundle="{ui.esc(c["head"])}"><div class="dlg-pbh">'
                     f'{_chunk_head_text(c)}{pbtn}</div>{pconf}'
                     + "".join(_phone_row(r, "ready", token, head=c["head"]) for r in c["rows"]) + "</div>")
    if singles:
        desk.append('<tbody class="dlg-rest">' + "".join(_desk_row(r, "ready", token) for r in singles) + "</tbody>")
        phone.extend(_phone_row(r, "ready", token) for r in singles)
    return (runs + f'<div class="dlg-desk"><table class="dlg-t">{_thead()}{"".join(desk)}</table></div>'
            f'<div class="dlg-phone"><div class="dlg-plist">{"".join(phone)}</div></div>')


def _ready_foot(m):
    return (f'<p class="dlg-foot">위임 큐 {int(m.get("queue_n") or 0)}건 · '
            f'<a href="{ui.addr("/issues?owner=claude")}">클로드가 진행 중·보류 {int(m.get("active_n") or 0)}건</a> · '
            f'<a href="{ui.addr("/issues?owner=none")}">분류 제안만 붙은 이슈 {int(m.get("hint_n") or 0)}건 — 미정 목록에서</a></p>')


def _rows_block(rows, kind, token, *, sid, more, cap=None, empty=""):
    if not rows:
        return f'<div class="dlg-empty"><p>{ui.esc(empty)}</p></div>'
    limit = len(rows) if (more or cap is None) else cap
    hidden_n = len(rows) - limit
    desk = "".join(_desk_row(r, kind, token, more=(i >= limit)) for i, r in enumerate(rows))
    phone = "".join(_phone_row(r, kind, token, more=(i >= limit)) for i, r in enumerate(rows))
    bar = pbar = ""
    if hidden_n > 0:
        more_loc = f"{PATH}?more=1#{sid}"
        word = f"나머지 {hidden_n}건 보기"
        bar = (f'<tbody class="dlg-morebar"><tr><td colspan="6"><a class="btn sm ghost" data-act="more"'
               f' href="{ui.esc(ui.addr(more_loc))}">{word}</a></td></tr></tbody>')
        pbar = (f'<a class="btn sm ghost dlg-wide dlg-morebtn" data-act="more" href="{ui.esc(ui.addr(more_loc))}">'
                f'{word}</a>')
    return (f'<div class="dlg-desk"><table class="dlg-t">{_thead()}<tbody>{desk}</tbody>{bar}</table></div>'
            f'<div class="dlg-phone"><div class="dlg-plist">{phone}</div>{pbar}</div>')


# 0건(점검표 12, 구현자 몫) — 표 머리 없이 다음에 할 일 한 줄. 새 이슈는 셸의 빠른 액션 「새 이슈」로 만든다.
EMPTY_ALL = "맡길 거리가 없다 — 새 일은 빠른 액션 「새 이슈」로 담는다"


def render_list(m, *, token, more=False, bundle=None):
    """목록 뿌리 — 머리 줄·세 묶음·끝 줄. 조각 `/delegate/list` 도 같은 글이다."""
    counts = m.get("counts") or {}
    q = ([("more", "1")] if more else []) + ([("bundle", bundle)] if bundle else [])
    src = LIST_PATH + ("?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote) if q else "")
    sess = m.get("sess") or "ok"
    attrs = f' data-src="{ui.esc(ui.addr(src))}"'
    # 확인 줄이 열려 있으면 목록을 다시 받지 않는다(리뷰 반영 4b) — 받으면 고르던 체크가 백오프마다 지워진다.
    # 그 대신 묶기 POST 가 세션 상태를 모르면 거절한다(아래 `handle_bundle`)
    confirm_open = bool(bundle) and any(c["head"] == bundle for c in m.get("chunks") or ())
    if sess == "pending" and not confirm_open:
        attrs += f' data-frag="{ui.esc(ui.addr(src))}" data-refetch="{ui.esc(ui.addr(src))}"'
    at = m.get("at")
    stamp = f' · <span class="nb">{at.strftime("%H:%M")} 기준</span>' if at is not None else ""
    lead = (f'<p class="dlg-lead">다른 일에 묶이지 않은 대기 이슈 — <span class="nb">바로 <b>{int(counts.get("ready") or 0)}</b></span>'
            f' · <span class="nb">정리 <b>{int(counts.get("tidy") or 0)}</b></span>'
            f' · <span class="nb">그 밖 <b>{int(counts.get("other") or 0)}</b></span>{stamp}</p>')
    refresh = (f'<a class="btn sm ghost" data-act="refresh" href="{ui.addr(PATH)}"{ui.tip("목록을 다시 읽는다")}>'
               f'{ui.icon("refresh")}새로고침</a>')
    head = f'<div class="dlg-head">{lead}{refresh}</div>'
    pending = ""
    if sess == "pending":
        hint = " · 묶기는 상태가 모인 뒤에 된다 — 잠시 뒤 새로고침" if confirm_open else ""
        pending = f'<p class="dlg-pending">{_PENDING}{hint}</p>'
    foot = (f'<p class="dlg-foot">보관 중 {int(m.get("archived_n") or 0)}건 — 기한이 지나면 여기로 돌아온다 · '
            f'<a href="{ui.addr("/issues?archived=1")}">보관 목록</a> · 분류 제안은 자동 분류가 붙인 것이다'
            '(클로드: 클로드에게 · 내가: 내가 직접 · 안 함: 할 필요가 없어 보임)</p>')
    ready_rows = (m.get("queue") or []) + (m.get("singles") or []) + [r for c in m.get("chunks") or () for r in c["rows"]]
    tidy_rows, other_rows = m.get("tidy") or [], m.get("other") or []
    if not (ready_rows or tidy_rows or other_rows or m.get("bundles")):
        empty = f'<div class="dlg-empty dlg-none"><p>{ui.esc(EMPTY_ALL)}</p></div>'
        return f'<div class="dlg dlg-l"{attrs}>{head}{pending}{m.get("note") or ""}{empty}{foot}</div>'

    fill = _fill_target(m)
    hint_at = "ready" if ready_rows else "tidy" if tidy_rows else "other"
    ready = _section("dlg-ready", "바로 맡길 수 있음", counts.get("ready") or 0,
                     _DESC_READY.format(n=len(m.get("queue") or [])), _ready(m, token, bundle, fill) + _ready_foot(m),
                     hint=hint_at == "ready")
    # 바로가 비면 채운 단추는 바로 묶음의 빈 칸 안 「#N 정리하러」 하나다
    tidy = _section("dlg-tidy", "사람이 먼저 정리할 것", counts.get("tidy") or 0, _DESC_TIDY,
                    _rows_block(tidy_rows, "tidy", token, sid="dlg-tidy", more=more,
                                cap=dm.TIDY_SHOW, empty="사람이 먼저 정리할 이슈가 없다"), hint=hint_at == "tidy")
    other = _section("dlg-other", "그 밖", counts.get("other") or 0, _DESC_OTHER,
                     _rows_block(other_rows, "other", token, sid="dlg-other", more=True,
                                 empty="그 밖 이슈가 없다"), hint=hint_at == "other")
    return f'<div class="dlg dlg-l"{attrs}>{head}{pending}{m.get("note") or ""}{ready}{tidy}{other}{foot}</div>'


def _viewer():
    import flow_view
    return flow_view._viewer()


def _build(conn):
    """목록 화면의 재료 — 맡기는 단추가 설 행에 저장소를 단다(지금 화면 카드는 안 쓴다)."""
    m = dm.build(conn, **_viewer())
    dm.place(conn, m["queue"] + m["singles"] + [r for c in m["chunks"] for r in c["rows"]] + m["other"])
    return m


def render_list_fragment(token, *, more=False, bundle=None):
    """목록 조각(`GET /delegate/list`) — 무엇이 터져도 뿌리는 선다. `bundle` 을 이어 받아 확인 줄을 연 채 그린다."""
    try:
        conn = tracker.connect()
        try:
            return render_list(_build(conn), token=token, more=more, bundle=bundle)
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        return ('<div class="dlg dlg-l">' + ui.alert("맡길 거리를 읽지 못했다", f"{type(e).__name__}: {e}",
                                                     "잠시 뒤 다시 읽으면 대개 풀린다") + "</div>")


def recent_slot(back):
    """「방금 처리」 줄 자리(이슈 #1229 D2, 결정 32) — 숨긴 빈 칸. 밀어서 보낸 동작을 스크립트가 같은 탭 sessionStorage 에서
    그린다(맡길 거리 `web/delegate.js`, 「지금」 `web/next.js`). 목록 조각 밖에 둬야 목록을 다시 받아도 산다.
    data-issues: 이슈 주소 머리(접두 포함), data-back: 「되살리기」 뒤 돌아올 곳."""
    return (f'<div class="dlg-recent" data-issues="{ui.esc(ui.addr("/issues/"))}" data-back="{ui.esc(back)}"'
            ' aria-live="polite" hidden></div>')


def render_page(token, *, m=None, more=False, bundle=None, gave=None, bundled=None):
    """쪽 `/delegate`. 머리에는 제목만 선다 — h1 옆 총수(셸 `subtitle`)는 걷었다(이슈 #2308 판단 1·2): 목록 머리 줄이 이미
    「바로 N · 정리 N · 그 밖 N · 시각 기준」으로 같은 수를 나눠 싣고, 목록을 다시 받으면 그 줄째 바뀐다."""
    if m is None:
        try:
            conn = tracker.connect()
            try:
                m = _build(conn)
            finally:
                conn.close()
        except Exception as e:                              # noqa: BLE001
            body = '<div class="dlg dlg-l">' + ui.alert("맡길 거리를 읽지 못했다", f"{type(e).__name__}: {e}",
                                                        "잠시 뒤 다시 읽으면 대개 풀린다") + "</div>"
            return ui.page(TITLE, body, active=PATH)
    body = f"<style>{ui.REPOPICK_CSS}</style>" + recent_slot(PATH) + render_list(m, token=token, more=more, bundle=bundle)
    if gave:
        body += ui.toast(f"#{int(gave)} 세션을 띄웠다 — 대화 보기", _talk_href(int(gave)))
    elif bundled:
        body += ui.toast(f"묶음 #{int(bundled)} 세션을 띄웠다 — 대화 보기", _talk_href(int(bundled)))
    # 「방금 처리」 목록·밀기 엔진이 먼저(이슈 #1229) — delegate.js 가 읽자마자 둘을 쓴다. 행 → 판(이슈 #2308)은 엔진 뒤
    body += (f"<script>{ui.ROWMENU_JS}</script><script>{ui.RECENT_DONE_JS}</script>"
             f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script><script>{ui.DELEGATE_JS}</script>")
    return ui.page(TITLE, body, active=PATH)


# ── 지금 화면 「새로 맡기기」 절(#1228 Task 8 → #2349 Task 8, 판단 60·79·빈칸 18) ────────────────────────────

_CARD_NAMES = 2             # 판 덧줄 한 줄에 이름을 이만큼 잇고 넘치면 「외 K」


def _ref(r):
    return f'#{r["id"]} {r.get("title") or ""}'


def _info_line(word, n, names=""):
    return f'<p>{ui.esc(word)} <span class="num">{int(n)}</span>{(" — " + ui.esc(names)) if names else ""}</p>'


def render_card(m):
    """지금 화면 「새로 맡기기」 절 — 뿌리 `div.nw-dlg`. 공용 두 줄 행 하나(「맡길 거리 N」 · 꼬리 「바로 n · 정리 n · 그 밖 n」)와
    목록 줄 「맡길 거리 모두 보기」. 행의 판: 덧줄(N · HH:MM 기준 + 세 줄 「바로 맡길 수 있음 n — 이름 … 외 k」·「사람이 먼저
    정리할 것 n — 높음 #a · 최근 #b」·「그 밖 n」) · 판 줄(덩어리가 있으면 「묶어 맡기기」, 「맡길 거리 모두 보기」). 행 안 보이는
    단추는 0 이다."""
    counts = m.get("counts") or {}
    total = int(counts.get("total") or 0)
    sess = m.get("sess") or "ok"
    refetch = f' data-refetch="{ui.esc(ui.addr(CARD_PATH))}"' if sess == "pending" else ""
    at = m.get("at")
    stamp = f' · {at.strftime("%H:%M")} 기준' if at is not None else ""
    info = f'<p class="rp-dim">맡길 거리 <span class="num">{total}</span>{stamp}</p>'
    lines = ""
    if not total:
        tail = "묶이지 않은 대기 이슈가 없다"
    else:
        chunks = m.get("chunks") or []
        items = [f'{c["head"]} {len(c["rows"])}건' for c in chunks]
        items += [_ref(r) for r in (m.get("queue") or []) + (m.get("singles") or [])]
        names = " · ".join(items[:_CARD_NAMES]) + (f" 외 {len(items) - _CARD_NAMES}" if len(items) > _CARD_NAMES else "")
        if chunks:
            lines += (f'<a class="mi" href="{ui.esc(ui.addr(bundle_href(chunks[0]["head"])))}">{ui.icon("outbox")} '
                      '묶어 맡기기</a>')
        info += _info_line("바로 맡길 수 있음", counts.get("ready") or 0, names)
        tidy = m.get("tidy") or []
        high = next((r for r in tidy if r.get("prio") == "high"), None)
        rest = [r for r in tidy if r is not high]
        recent = max(rest, key=lambda r: (r.get("created") or "", r.get("id") or 0)) if rest else None
        bits = ([f"높음 {_ref(high)}"] if high else []) + ([f"최근 {_ref(recent)}"] if recent else [])
        info += _info_line("사람이 먼저 정리할 것", counts.get("tidy") or 0, " · ".join(bits))
        other = m.get("other") or []
        info += _info_line("그 밖", counts.get("other") or 0, " · ".join(_ref(r) for r in other[:_CARD_NAMES]))
        tail = (f'바로 {int(counts.get("ready") or 0)} · 정리 {int(counts.get("tidy") or 0)}'
                f' · 그 밖 {int(counts.get("other") or 0)}')
    lines += f'<a class="mi" href="{ui.addr(PATH)}">{ui.icon("format_list_bulleted")} 맡길 거리 모두 보기</a>'
    row = rowpanel.row(key="dlg", icon="outbox", title_html=f'맡길 거리 <span class="num">{total}</span>',
                       tail_html=ui.esc(tail), acts_html=rowpanel.acts(lines, ""), info_html=info)
    wait = f'<p class="nw-wait meta">{_PENDING}</p>' if sess == "pending" else ""
    link = f'<a class="nw-link" href="{ui.addr(PATH)}">{ui.icon("format_list_bulleted")} 맡길 거리 모두 보기</a>'
    return (f'<div class="nw-dlg"{refetch}><section class="nw-sect"><div class="nw-head"><h2>새로 맡기기</h2></div>'
            f'{wait}{row}{link}</section></div>')


def render_card_fragment(token):
    """지금 화면 카드 조각(`GET /delegate/card`) — 무엇이 터져도 뿌리는 선다."""
    try:
        conn = tracker.connect()
        try:
            return render_card(dm.build(conn, **_viewer()))
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        return '<div class="nw-dlg">' + ui.alert("맡길 거리를 읽지 못했다", f"{type(e).__name__}: {e}") + "</div>"


# ── POST 손잡이(Task 6) ───────────────────────────────────────────────────────

_GIVE_RE = re.compile(r"^/delegate/give/(\d+)$")
_RELAUNCH_RE = re.compile(r"^/delegate/bundle/(\d+)/launch$")


def parse_post_path(path):
    """`("give", id)` · `("bundle", None)` · `("relaunch", id)` · 그 밖 `("", None)`."""
    m = _GIVE_RE.match(path or "")
    if m:
        return "give", int(m.group(1))
    if path == "/delegate/bundle":
        return "bundle", None
    m = _RELAUNCH_RE.match(path or "")
    if m:
        return "relaunch", int(m.group(1))
    return "", None


def _fail_page(code, title, detail, why, extra=""):
    back = f'<p><a class="btn sm ghost" href="{ui.addr(PATH)}">맡길 거리로</a></p>'
    return code, ui.page(TITLE, f'<div class="dlg">{ui.alert(title, detail, why)}{extra}{back}</div>', active=PATH), ""


def _reach_fail(body):
    """도달성 실패 요약(없으면 ''). 검사 자체의 예외는 통과로 접는다 — 자동 발사와 같은 규칙(계획 D2)."""
    try:
        _res, fail = preflight.check_body(body or "")
    except Exception:                                       # noqa: BLE001
        return ""
    return fail or ""


def _first(form, key):
    return ((form.get(key) or [""])[0] or "").strip()


def _population_now(conn):
    """`(모집단 id 집합, 세션 상태)` — 화면이 쓰는 같은 규칙(멈춤 경계 포함)으로 지금 다시 잰다. 세션 상태를 모르면
    아무것도 빼지 않는다(계획 D6)."""
    st = dm.session_state(conn, **_viewer())
    busy = {i for i, k in st["now_of"].items() if k in dm.BUSY}
    return {r["id"] for r in dm.population(conn, busy=busy)}, st["sess"]


def _give_stale():
    return _fail_page(409, "목록이 바뀌었다", "그 사이 맡겨졌거나 묶음에 들어갔거나 다른 일에 묶인 이슈다",
                      "아무것도 띄우지 않았다 — 맡길 거리를 다시 열어 확인해라")


def _place_refusal(conn, iid, after):
    """이 이슈의 저장소에서 세션을 못 띄우면 거절 글, 띄울 수 있으면 빈 글."""
    try:
        repos.check_launch(conn, iid)
    except repos.PickRefused as e:
        return repo_pick.refusal_text(e, after)
    return ""


def handle_give(iid, form):
    """맡기기(계획 D2) — 도달성 실패와 세션을 못 띄우는 저장소만 막고 `handle_session_launch` 로 띄운다. 성공은 `/delegate?gave=<id>`.

    띄우기 전에 그 이슈가 아직 맡길 거리 모집단인지 다시 잰다(리뷰 반영 1) — 낡은 탭이 묶음에 든 이슈를 맡기면 산 세션
    가드는 못 막는다(묶음 세션은 묶음 이슈 번호에 붙는다). 어긋나면 409 로 아무것도 띄우지 않는다."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            live = _population_now(conn)[0] if row is not None else set()
            stop = _place_refusal(conn, iid, "아무것도 띄우지 않았다") if iid in live else ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _fail_page(200, "맡기지 않았다", f"{type(e).__name__}: {e}", "아무것도 바뀌지 않았다")
    if row is None:
        return 404, ui.page(TITLE, ui.empty("없는 이슈다"), active=PATH), ""
    if iid not in live:
        return _give_stale()
    if stop:
        return _fail_page(409, "맡기지 않았다", stop, "", f'<p><a class="btn sm ghost" href="{ui.addr(_ready_href(iid))}">'
                          f'{ui.icon("launch")}발사 준비 화면</a></p>')
    fail = _reach_fail(row.get("body"))
    if fail:
        return _fail_page(200, "맡기지 않았다", fail, "본문이 가리키는 자원에 지금 닿지 않는다 — 이슈에서 확인하고 띄워라")
    f = {k: v for k, v in form.items() if k != "prompt"}
    f.update(notify=["1"], back=[PATH], pf_force=["1"])
    code, html, loc = issues.handle_session_launch(iid, f)
    if loc:
        return 200, "", f"{PATH}?gave={iid}"
    return code, html, ""


_ALERT_RE = re.compile(r'<div class="alert[^"]*"><b>(.*?)</b>(.*?)(?:<div class="why">(.*?)</div>)?</div>', re.S)
_CARD_TITLE_RE = re.compile(r'<span class="card-title">(.*?)</span>', re.S)
_ICON_RE = re.compile(r'<span class="msr[^"]*"[^>]*>.*?</span>', re.S)
# `handle_session_launch` 의 실패 가운데 「세션이 떴을 수도 있다」 셋(issues.py 발사 꼬리) — 다시 띄우면 중복 세션이 된다
MAYBE_STARTED = ("발사를 확정하지 못했다", "세션 id 를 못 읽었다", "세션은 떴는데 기록하지 못했다")


def _text(fragment):
    """HTML 조각 → 글. 아이콘 글자를 떼고 태그를 벗긴 뒤 한 번만 되돌린다(다시 `ui.alert` 가 이스케이프한다)."""
    return _html.unescape(re.sub(r"<[^>]+>", "", _ICON_RE.sub("", fragment or ""))).strip()


def _alert_parts(page):
    """발사 실패 화면 → `(제목, 까닭, 할 일)`. 경고 상자가 없으면 카드 제목(산 세션 가드·프리플라이트 화면)을 쓴다."""
    m = _ALERT_RE.search(page or "")
    if m:
        return _text(m.group(1)) or "발사가 거절됐다", _text(m.group(2)), _text(m.group(3))
    c = _CARD_TITLE_RE.search(page or "")
    return (_text(c.group(1)) if c else "") or "발사가 거절됐다", "", ""


def _alert_title(page):
    return _alert_parts(page)[0]


def _chunk_state(bid):
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, bid)
        finally:
            conn.close()
    except sqlite3.Error:
        return ""
    return (row or {}).get("state") or ""


def _attach(bid, ids, *, promoted=False):
    """걸기 — 성공 None, 아니면 사유 글. `promoted` 는 `dm.attach_bundle` 의 같은 인자."""
    try:
        conn = tracker.connect()
        try:
            return dm.attach_bundle(conn, bid, ids, promoted=promoted)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return f"{type(e).__name__}: {e}"


def _not_started(code, bid, ids, form, why):
    """묶음이 확실히 안 떴다 — 조각은 남았고 「다시 띄우기」가 같은 조각을 띄운다."""
    token = (form.get("token") or [""])[0]
    extra = (f'<div class="dlg-cfbtns"><form method="post" action="{ui.addr(f"/delegate/bundle/{bid}/launch")}">'
             f'{ui.hidden("token", token)}<button type="submit" class="btn sm dlg-fill">{ui.icon("outbox")}다시 띄우기'
             f'</button></form><a class="btn sm ghost" href="{ui.addr(f"/inbox/{bid}")}">{ui.icon("open_in_new")}'
             '인박스에서 보기</a></div>'
             '<p class="dlg-foot">인박스에서 띄우면 승격만 하고 원래 이슈를 묶음에 걸지 않는다 — 원래 이슈가 맡길 거리에 남아'
             ' 두 번 맡길 수 있으니 「다시 띄우기」를 써라.</p>')
    return _fail_page(code, "묶음 세션을 못 띄웠다", why,
                      f"원래 {len(ids)}건은 아무것도 바뀌지 않아 맡길 거리에 그대로 있다. "
                      f"만들던 묶음은 인박스 조각 #{bid} 으로 남았다.", extra)


def _launch_bundle(bid, ids, form):
    """묶음 조각 발사 → `loc` 이면 걸기(결정 44·49, 계획 D4·D5). 실패 갈래마다 화면 말이 사실과 같다(리뷰 반영 2).

    - 확실히 안 떴다(발사 실패 rc≠0·거절·산 세션 가드·프리플라이트): 원래 이슈는 그대로, 「다시 띄우기」를 준다.
    - 떴다(조각이 `doing` — 발사가 진행으로 옮긴 뒤 기록만 실패): 묶음을 걸고 원래 말 그대로 알린다.
    - 떴는지 모른다(`MAYBE_STARTED`): 「다시 띄우기」 없이 원래 말을 그대로 싣고 세션 목록을 보라, 다시 맡기지 말라고 한다."""
    f = {"token": form.get("token", [""]), "notify": ["1"], "back": [PATH], "pf_force": ["1"]}
    conn = tracker.connect()
    try:
        stop = _place_refusal(conn, bid, "아무것도 띄우지 않았다")
    finally:
        conn.close()
    if stop:                                                # 팀 조건 묶음은 아래에서 띄우기 전에 올라간다 — 그 앞에서 멈춘다
        return _not_started(409, bid, ids, form, stop)
    run = _promote_first(bid)
    if run is not None:
        return _launch_team_bundle(run, ids, f)
    code, page, loc = issues.handle_session_launch(
        bid, f, preflight_origin=(f"/delegate/bundle/{bid}/launch", PATH, "맡길 거리로", PATH, "묶음"))
    why_attach = f"원래 이슈가 아직 맡길 거리에 보이니 다시 맡기지 마라 — 묶음 이슈 #{bid} 상세에서 세션이 도는지 확인해라"
    if not loc:
        title, detail, why = _alert_parts(page)
        sessions = f' <a href="{ui.addr("/sessions?view=rounds")}">세션 목록</a>'
        if _chunk_state(bid) == "doing":
            reason = _attach(bid, ids)
            if reason is not None:
                return _fail_page(200, "세션은 떴는데 묶음을 걸지 못했다", reason, why_attach)
            return _fail_page(200, title, detail or "발사가 끝까지 확인되지 않았다",
                              f"{why} · 묶음 #{bid} 은 걸었다 — 원래 {len(ids)}건은 맡길 거리에서 빠졌다. 다시 맡기지 마라",
                              f'<p class="dlg-foot">{sessions}에서 그 세션을 확인해라.</p>')
        if title in MAYBE_STARTED:
            return _fail_page(200, title, detail or "발사가 끝까지 확인되지 않았다",
                              f"{why} · 묶음 세션이 떠 있을 수도 있다 — 원래 {len(ids)}건이 맡길 거리에 보여도 다시 맡기지 마라. "
                              f"만들던 묶음은 인박스 조각 #{bid} 으로 남았다",
                              f'<p class="dlg-foot">{sessions}에서 먼저 확인해라.</p>')
        return _not_started(200, bid, ids, form, title)
    reason = _attach(bid, ids)
    if reason is not None:
        return _fail_page(200, "세션은 떴는데 묶음을 걸지 못했다", reason, why_attach)
    return 200, "", f"{PATH}?bundled={bid}"


def _promote_first(bid):
    """`dm.promote_first` — 연결을 열고 닫는다. 팀 조건이 아니면 None."""
    conn = tracker.connect()
    try:
        return dm.promote_first(conn, bid)
    finally:
        conn.close()


def _launch_team_bundle(run, ids, f):
    """팀 조건 묶음(이슈 #2294 판 C 3.6) — `promote_first` 가 이미 승격하고 올렸다. `run`(새 팀 번호, 못 닿았으면 옛
    번호)으로 띄우고, 뜨든 안 뜨든 그 번호에 묶음을 건다 — 묶음은 이미 이슈라 되돌릴 수 없고, 「다시 띄우기」(조각 꼴을
    요구한다) 대신 그 이슈 화면에서 다시 띄운다. 걸지 않으면 원래 이슈가 맡길 거리에 남아 두 번 맡길 수 있다."""
    code, page, loc = issues.handle_session_launch(run, f)
    reason = _attach(run, ids, promoted=True)
    if reason is not None:
        return _fail_page(200, "묶음을 걸지 못했다", reason,
                          f"묶음 이슈 #{run} 은 팀 이슈로 올라갔다 — 그 이슈 상세에서 세션이 도는지 확인해라. 다시 맡기지 마라")
    if not loc:
        title, detail, why = _alert_parts(page)
        link = f' <a href="{ui.addr(f"/issues/{run}")}">묶음 이슈 #{run}</a>'
        return _fail_page(200, "묶음 세션을 못 띄웠을 수 있다", title,
                          f"{why} · 묶음 #{run} 은 팀 이슈로 올라가 원래 {len(ids)}건을 걸어 두었다 — 다시 맡기지 말고 "
                          "그 이슈 화면에서 띄워라", f'<p class="dlg-foot">{link}에서 확인해라.</p>')
    return 200, "", f"{PATH}?bundled={run}"            # 옛 조각 번호는 올렸으면 안내 행이다(`migrate.seal_one`)


# 묶기 POST 를 한 줄로 세운다(머지 전 리뷰 Minor) — 확인 → 조각 → 발사 → 걸기 사이에 거의 동시에 온 둘째 POST 가 같은
# 원래 이슈로 둘째 묶음을 만들지 않게. 기다리지 않고 409 로 돌려보낸다(기다리면 두 번째도 결국 같은 일을 한다).
_BUNDLE_LOCK = threading.Lock()


def _serialized(fn):
    def run(*a, **k):
        if not _BUNDLE_LOCK.acquire(blocking=False):
            return _fail_page(409, "묶지 않았다", "다른 묶기가 도는 중이다", "아무것도 바꾸지 않았다 — 맡길 거리를 다시 열어 확인해라")
        try:
            return fn(*a, **k)
        finally:
            _BUNDLE_LOCK.release()
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


def _launch_bundle_safe(bid, ids, form):
    """조각을 만든 뒤 뜻밖의 예외가 나도 조각을 조용히 남기지 않는다 — 세션이 떴는지 모르니 지우지 않고 사실대로 알린다."""
    try:
        return _launch_bundle(bid, ids, form)
    except Exception as e:                                  # noqa: BLE001
        return _fail_page(200, "묶음 처리가 도중에 멈췄다", f"{type(e).__name__}: {e}",
                          f"묶음 조각 #{bid} 을 만든 뒤였다 — 세션이 떴는지 모른다. 세션 목록에서 확인하고 원래 이슈를 "
                          f"다시 맡기지 마라. 조각 #{bid} 은 인박스에 남았다")


def _sess_unknown():
    return _fail_page(409, "묶지 않았다", "세션 상태를 모으는 중 — 끊긴 회차가 섞여 있을 수 있어 묶을 이슈를 가리지 못했다",
                      "아무것도 바꾸지 않았다 — 잠시 뒤 다시 눌러라")


def _stale():
    return _fail_page(409, "묶지 않았다", "목록이 바뀌었다 — 그 사이 맡겨졌거나 덩어리가 바뀐 이슈가 있다",
                      "맡길 거리를 다시 열어 확인해라")


@_serialized
def handle_bundle(form):
    """묶어 맡기기 — 받은 머리·번호가 지금 그 덩어리와 맞아야 하고(낡은 탭 거절, Review Focus 3) 두 건 이상이어야
    한다. 저장소가 갈리거나 거기서 세션을 못 띄워도 거절한다. 거절이면 아무것도 쓰지 않는다. 맞으면 도달성 → 조각 → 발사 → 걸기."""
    head = _first(form, "head")
    ids = []
    for v in form.get("ids") or ():
        v = (v or "").strip()
        if v.isdecimal() and int(v) not in ids:
            ids.append(int(v))
    try:
        conn = tracker.connect()
        try:
            m = dm.build(conn, **_viewer())
            # 세션 상태를 모르면 멈춘 이슈를 못 뺀다 — 묶기는 거절한다(리뷰 반영 4a). `sessguard.check_start` 는 잠금 정리·
            # 정지·알림을 부수효과로 내는 발사 입구라 여기서 판정용으로 부르지 않는다
            if m["sess"] != "ok":
                return _sess_unknown()
            chunk = next((c for c in m["chunks"] if c["head"] == head), None)
            rows = {r["id"]: r for r in (chunk or {}).get("rows", ())}
            if chunk is None or len(ids) < dm.PICK_MIN or any(i not in rows for i in ids):
                return _stale()
            picked = [rows[i] for i in ids]
            dm.place(conn, picked)
            if len(dm.repo_counts(picked)) > 1:
                return _fail_page(409, SPLIT, f"{_split_text(picked)}. {_SPLIT_WHY}", "아무것도 만들지 않았다")
            stop = _place_refusal(conn, ids[0], "아무것도 만들지 않았다")
            if stop:
                return _fail_page(409, "묶지 않았다", stop, "")
            fail = _reach_fail(dm.bundle_fields(head, picked)["body"])
            if fail:
                return _fail_page(200, "맡기지 않았다", fail,
                                  "본문이 가리키는 자원에 지금 닿지 않는다 — 이슈에서 확인하고 띄워라")
            bid = dm.create_bundle_idea(conn, head, picked)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _fail_page(200, "묶음을 만들지 못했다", f"{type(e).__name__}: {e}", "아무것도 바뀌지 않았다")
    if bid is None:
        return _fail_page(200, "묶음을 만들지 못했다", "조각을 만들지 못했다", "아무것도 바뀌지 않았다")
    return _launch_bundle_safe(bid, ids, form)


@_serialized
@tracker.manual_entry
def handle_bundle_launch(bid, form):
    """다시 띄우기(계획 D4) — 묶음 조각의 본문에서 원래 번호를 다시 읽어 같은 성공 길(선행 걸기)을 탄다."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, bid)
            if row is None or row.get("kind") != "idea" or dm.BUNDLE_TAG not in dm.tags_of(row):
                return 404, ui.page(TITLE, ui.empty("묶음 조각이 아니다"), active=PATH), ""
            started = row.get("state") == "doing"      # 그 사이 떴다고 확인된 조각 — 띄우지 않고 걸기만 한다
            # 원래 이슈가 아직 맡길 거리 모집단인 것만 싣는다(리뷰 반영 3) — 그 사이 다른 묶음에 들었거나 따로 맡겨진
            # 이슈를 이 조각으로 다시 맡기면 두 세션이 같은 일을 한다
            live, sess = _population_now(conn)
            if sess != "ok" and not started:
                return _sess_unknown()
            ids = [i for i in dm.parse_bundle_ids(row.get("body")) if i in live]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _fail_page(200, "묶음 세션을 못 띄웠다", f"{type(e).__name__}: {e}", "아무것도 바뀌지 않았다")
    if not started and len(ids) < dm.PICK_MIN:
        return _fail_page(409, "목록이 바뀌었다",
                          f"묶음 조각 #{bid} 의 원래 이슈 가운데 아직 맡길 수 있는 것이 {len(ids)}건이다 — 그 사이 다른 묶음에"
                          " 들었거나 따로 맡겨졌다", f"아무것도 띄우지 않았다 — 인박스에서 조각 #{bid} 을 정리하고(버리거나 고쳐서)"
                          " 맡길 거리에서 다시 묶어라")
    if started:
        reason = _attach(bid, ids)
        if reason is not None:
            return _fail_page(200, "세션은 떴는데 묶음을 걸지 못했다", reason,
                              f"묶음 이슈 #{bid} 상세에서 세션이 도는지 확인해라 — 다시 맡기지 마라")
        return 200, "", f"{PATH}?bundled={bid}"
    return _launch_bundle_safe(bid, ids, form)


def handle_post(path, form):
    """`(code, html, loc)` — 토큰은 부르는 쪽이 쟀다."""
    kind, iid = parse_post_path(path)
    if kind == "give":
        return handle_give(iid, form)
    if kind == "bundle":
        return handle_bundle(form)
    if kind == "relaunch":
        return handle_bundle_launch(iid, form)
    return 404, ui.page(TITLE, ui.empty("없는 경로"), active=PATH), ""
