"""머지 큐 행·줄·절 그리기(이슈 #2413 판 1·2) — `merge_rows` 의 item·lane 사전을 HTML 로.

값을 모으거나 고르지 않는다 — 낱말·꼬리·시각은 `merge_rows` 가 골랐고, 몸통 HTML 은 부르는 쪽(`merge_queue`)이
준다. 이 모듈은 `merge_queue` 를 import 하지 않는다(계획 Global Constraints — 순환과 층 섞임을 피한다).

꼴(시안 `specs/2026-12-05-merge-queue-mockups/work/core.js` `rowBtn`·`laneBtn`·`deskRow`·`deskHtml`·`head`):

- 행 하나 = `<div class="mq-item" id="mq<id>" tabindex="-1" data-mpkeep="mq<id>" data-mpsig="…">` 안의
  `<button type="button" class="mq-row">`(시안의 행 — 아이콘 · 제목 · 꼬리 · 오른쪽 시각, **안에 링크·단추·폼·div 가
  없다**, 판단 3·4)와 `<template class="mq-sheet">`(시트·판 머리 + 지금 카드 몸통). 누르면 `web/mq.js` 가 template 을
  복제해 데스크톱 오른쪽 판이나 폰 셸 상세 시트에 싣는다(판 2 — 판 1 의 행 아래 임시 펼침을 갈음).
- 몸통이 없으면(조각 — 4초·30초 받기) 빈 자리 `data-mpbody="0"` 를 싣는다. `web/merge_band.js` 가 같은 `data-mpkeep` 의
  옛 몸통을 **상태 서명(`data-mpsig`)이 같을 때만** 옮겨 심고(판 1 리뷰 Minor ③ — 상태가 바뀐 행에 옛 단추를 남기지
  않는다), 처음 나타났거나 서명이 바뀐 행이면 이 안내가 그대로 선다.
- 줄 행도 같은 꼴(`id="lane-<키>"`)이다. 한 DOM 이 두 배치를 쓴다 — 컨테이너 860 이상은 칸 일곱(`.mq-cells`)이 표처럼
  서고 꼬리·「대기 N」이 숨는다. 그 아래는 칸이 숨고 꼬리(세 줄까지)가 선다(`web/mq.css`).
- j/k 는 목록 행만(판단 41) — 절마다 `<div class="mq-list" data-rows>`, 줄 절에는 `data-rows` 가 없다.

아이콘 이름은 `ui.icon("이름")` 글자 그대로 쓴다(`icon_scan` 이 줍는다)."""
import merge_band
import pcmark
import ui

# 상태 여섯(판단 6) + 머지 뒤 작업(줄, 판단 34 — 차례 기다림과 같은 아이콘) + 전부 보기의 취소 행.
ICON = {"run": "progress_activity", "queue": "schedule", "post": "schedule", "wait": "priority_high",
        "halt": "pause_circle", "fail": "warning", "ok": "check_circle", "off": "delete_outline",
        "unc": "warning", "fix": "progress_activity", "fixw": "schedule", "fixh": "schedule",
        "stop": "report_problem", "call": "play_arrow", "lost": "priority_high"}
# 딕트 룩업이라 소스 스캔이 못 본다 — `icon_scan._constant_icons` 가 이 표를 읽는다.
# 색 클래스 — 머지 뒤 작업은 차례 기다림과 같은 흐림이다. 그 밖은 kind 이름 그대로(`k-<kind>`).
# 확인 불가(판 2)는 실패와 같은 색 — 손댈 것이다. 수리 중은 도는 중 색, 기다리는 수리는 차례 색이다(이슈 #20030·#20040).
# 도는 중·수리 중 아이콘은 `ui.icon` 이 돌린다(이슈 #20252) — 수리 중도 「수리 중」 알약과 같은 도는 아이콘이다.
# 지금 선 줄의 도는 행(`stop`, 이슈 #20179 판단 84)은 정지 색이다.
KCLASS = {"post": "queue", "unc": "fail", "call": "run", "fix": "run", "fixw": "queue", "fixh": "queue", "stop": "halt", "lost": "queue"}
CELL_HEAD = ("저장소", "지금", "대기", "머지 게이트", "배치 게이트", "내보내기", "오늘 머지", "오늘 정지")
_HEAD_RIGHT = ("대기", "오늘 머지")   # 수 칸 — 머리도 오른쪽(`.r`)
# 머리 풍선 글(시안 r1 — 「오늘 정지」는 지난 정지라 지금 상태와 헷갈리지 않게)
_HEAD_TITLE = {"오늘 정지": "오늘 서 있었던 횟수와 시간 — 지금 상태는 「지금」 칸"}


def _k(kind):
    return "k-" + KCLASS.get(kind, kind)


def _ic(kind):
    return f'<span class="mq-ic {_k(kind)}">{ui.icon(ICON.get(kind, "schedule"))}</span>'


def _body(key, body):
    if body is not None:
        return f'<div class="mq-body" data-mpbody="1">{body}</div>'
    return ('<div class="mq-body" data-mpbody="0"><p class="meta">이 행의 단추·링크는 화면이 새로 고쳐지면(30초 안) '
            f'실린다 — <a href="{ui.base()}/merge#{ui.esc(key)}">지금 새로 고침</a></p></div>')


def sheet_head(title, meta):
    """시트·판 머리(시안 `head`) — 제목 16/600 · 닫기 단추 · 메타 12. `data-close` 는 셸 시트가 누름을 닫기로 받는
    표지다(`web/sheet.js`). 데스크톱 판에서는 닫기 단추를 CSS 가 숨긴다(판은 늘 무언가를 고른다, 판단 21)."""
    return (f'<div class="mq-sh-top"><h3 class="mq-sh-t" title="{ui.esc(title)}">{ui.esc(title)}</h3>'
            f'<button type="button" class="mq-x" data-close="1" aria-label="닫기" title="닫기">{ui.icon("close")}</button>'
            f'</div><p class="mq-sh-m">{ui.esc(meta)}</p>')


def _sig(x):
    return f' data-mpsig="{ui.esc(x.get("sig", ""))}"' if x.get("sig") is not None else ""


def item_html(item, body=None, find=""):
    """목록 행 하나. `body` 가 str 이면 몸통, None 이면 빈 자리(조각). 행 머리 단추 안에는 링크·단추·폼이 없고
    몸통은 `template.mq-sheet` 안이라 렌더되지 않는다 — 판·시트가 복제해 싣는다. `find` 는 필터 칸의 행 속성
    (`ui.find_attrs`, 전부 보기만 — 이슈 #20485 판단 4)이다."""
    rid = int(item["id"])
    key = f"mq{rid}"
    title = item.get("title") or ""
    word, tail, rl = item.get("word", ""), item.get("tail", ""), item.get("repo_label", "")
    track = ""
    if item.get("kind") == "run" and item.get("band"):
        track = merge_band._track(item["band"], f"{word} 단계", "mp-track mq-track", tag="span")
    l2 = " · ".join(p for p in (f"큐 {rid}", rl, tail) if p)
    fold = item.get("tail_fold") or ""
    if fold and fold in l2:       # 폰 목록 행이 접는 토막(도는 행의 「 / 보통 …」) — 글은 그대로, 감싸기만
        a, _, b = l2.partition(fold)
        l2_html = f'{ui.esc(a)}<span class="mq-pn">{ui.esc(fold)}</span>{ui.esc(b)}'
    else:
        l2_html = ui.esc(l2)
    if (pc := item.get("pc")) and f"{pc} 에" not in tail and not item.get("lost"):         # 브랜치가 있는 다른 PC(이슈 #20676). 까닭이 이미 대면 한 번만 적는다
        l2_html = f"{pcmark.label(pc)} {l2_html}"
    return (f'<div class="mq-item" id="{key}" tabindex="-1" data-kind="{ui.esc(item.get("kind", ""))}" '
            f'data-mpkeep="{key}"{_sig(item)}{find}>'
            f'<button type="button" class="mq-row{" two" if item.get("two") else ""}" '
            f'aria-label="{ui.esc(word)} {ui.esc(title)}">'
            + _ic("lost" if item.get("lost") else item.get("kind", ""))
            + f'<span class="mq-main"><span class="mq-l1" title="{ui.esc(title)}">{ui.esc(title)}</span>'
              f'<span class="mq-l2" title="{ui.esc(l2)}">{l2_html}</span>{track}</span>'
              f'<span class="mq-tm num">{ui.esc(item.get("time", ""))}</span></button>'
            + '<template class="mq-sheet">' + sheet_head(title, " · ".join(p for p in (f"큐 {rid}", rl, word, tail) if p))
            + _body(key, body) + '</template></div>')


def halt_html(item):
    """손댈 것 맨 위 정지 행(이슈 #20115 결정 4) — 몸통이 없다. 누르면 `data-mqlane` 이 가리키는 줄(`lane-<키>`)의 판·시트가
    열린다(`web/mq.js`). `data-mpkeep` 는 문서에서 유일한 열쇠라 줄 것을 겹쳐 달지 않고 제 것(`halt-<키>`)을 단다 — 없으면
    이 행에 초점이 있는 동안 4초 조각이 자리를 안 바꾼다(`merge_band.js` `focusAt`)."""
    key, title, tail = f'halt-{item["lane"]}', item["title"], item["tail"]
    return (f'<div class="mq-item" id="{ui.esc(key)}" tabindex="-1" data-kind="halt" data-mpkeep="{ui.esc(key)}" '
            f'data-mqlane="lane-{ui.esc(item["lane"])}">'
            f'<button type="button" class="mq-row two" aria-label="{ui.esc(item["word"])} {ui.esc(title)}">' + _ic(item.get("ic") or "halt")
            + f'<span class="mq-main"><span class="mq-l1" title="{ui.esc(title)}">{ui.esc(title)}</span>'
              f'<span class="mq-l2" title="{ui.esc(tail)}">{ui.esc(tail)}</span></span>'
              '<span class="mq-tm num"></span></button></div>')


def _cell_now(cell):
    kind, text = cell if cell else ("", "")
    ic = _ic(kind) if kind else ""
    return f'<span class="mq-c mq-c-now" title="{ui.esc(text)}">{ic}<span class="tx">{ui.esc(text)}</span></span>'


def lane_html(lane, body=None):
    """줄 행 하나 — 같은 단추 + template 꼴, `id="lane-<키>"`. 칸 일곱은 860 이상에서, 꼬리·「대기 N」은 그 아래에서
    선다."""
    key = f'lane-{lane["key"]}'
    cells = lane.get("cells") or {}
    halt = " halt" if lane.get("kind") == "halt" else ""
    tail = " · ".join(lane.get("tail") or [])
    label, word = lane.get("label", ""), lane.get("word", "")
    q = int(lane.get("q") or 0)
    return (f'<div class="mq-item mq-lane{halt}" id="{ui.esc(key)}" tabindex="-1" '
            f'data-kind="{ui.esc(lane.get("kind", ""))}" data-mpkeep="{ui.esc(key)}"{_sig(lane)}>'
            f'<button type="button" class="mq-row" aria-label="{ui.esc(label)} 머지 {ui.esc(word)}">'
            + _ic(cells["now"][0] if lane.get("lost") else "lost" if (cells.get("now") or ("",))[0] == "lost" else lane.get("kind", ""))
            + f'<span class="mq-main"><span class="mq-l1"><span class="w">{ui.esc(label)}</span>'
              f'<span class="mq-lw"> · <span class="w">{ui.esc(word)}</span></span></span>'
              f'<span class="mq-l2" title="{ui.esc(tail)}">{ui.esc(tail)}</span></span>'
            + '<span class="mq-cells">' + _cell_now(cells.get("now"))
            + f'<span class="mq-c r num">{q}</span>'
            + (f'<span class="mq-c mq-c-home" title="{ui.esc(lane["lost"])}"><span class="tx">{ui.esc(lane["lost"])}</span></span>' if lane.get("lost") else "")
            + ''.join(f'<span class="mq-c{cls}" title="{ui.esc(cells.get(k, "—"))}">'
                      f'<span class="tx">{ui.esc(cells.get(k, "—"))}</span></span>'
                      for k, cls in (("gate", " num"), ("batch", ""), ("out", " num"), ("today_merged", " r num"),
                                     ("today_halts", " num")) if not (lane.get("lost") and k in ("gate", "batch")))
            + '</span>'
            + f'<span class="mq-tm num">대기 {q}</span></button>'
            + '<template class="mq-sheet">' + sheet_head(f"{label} 머지 · {word}", tail)
            + _body(key, body) + '</template></div>')


def lanes_section(lanes, bodies=None, title="저장소별 머지", doc="", foot=""):
    """줄 절 — 저장소마다 한 행. `data-rows` 를 달지 않는다(판단 41 — j/k 는 목록 행만). 보는 저장소를 고르면 `title` 이
    「<이름> 머지」이고 `doc` 은 머리 오른쪽 「머지·배포 정본」 링크 주소(접두 없는 콘솔 경로 — 빈 글이면 링크가 없다, 이슈 #20179 판단 63).
    `foot` 은 줄 행들 아래 같은 카드 안에 서는 조각(`hold_line`)이다."""
    bodies = bodies or {}
    right = ' class="r"'
    tip = {h: ' title="' + ui.esc(t) + '"' for h, t in _HEAD_TITLE.items()}
    head = "".join(f'<span{right if h in _HEAD_RIGHT else ""}{tip.get(h, "")}>{h}</span>' for h in CELL_HEAD)
    link = (f'<a class="mq-doc" href="{ui.esc(ui.url(doc))}"{ui.tip("이 저장소의 머지 게이트·배포·시점 정본 절로 간다")}>'
            f'{ui.icon("description")}머지·배포 정본</a>') if doc else ""
    return (f'<section class="mq-sec" data-sec="lanes"><div class="mq-sec-h" data-app-name-room>{ui.esc(title)}{link}</div>'
            f'<div class="mq-lanehead" aria-hidden="true">{head}</div>'
            + "".join(lane_html(ln, bodies.get(f'lane-{ln["key"]}')) for ln in lanes)
            + foot + '</section>')


# 멈춰 둔 배포의 전체 시험 처지(`deployhold.facts` 의 `state`) → (아이콘 갈래, 끝말)
_HOLD = {"running": ("wait", "main 전체 시험이나 발행이 도는 중"), "asked": ("wait", "전체 시험이 줄에서 기다린다"),
         "red": ("fail", "전체 시험이 빨강"), "stuck": ("fail", "전체 시험을 못 쟀다, 급하면 <code>bin/deploy-console</code>")}


def hold_line(held):
    """「관제소 배포를 멈춰 두었다」 한 자리(이슈 #20816) — 멈춘 머지 수와 그 이슈, 전체 시험의 처지, 둘째 줄에 멈춘 까닭. `held` 는
    `deployhold.facts` 가 낸 것이다."""
    def link(n):
        return f'<a href="{ui.base()}/issues/{int(n)}">#{int(n)}</a>'
    kind, word = _HOLD[held["state"]]
    if held["state"] == "red":
        by = held.get("by") or ""
        word += (f", {link(by[1:]) if by.startswith('#') else ui.esc(by)} 의 탓이다" if by else ", 탓한 머지를 못 찾았다")
        word += f" · 수리 이슈 {link(held['fix'])}" if held.get("fix") else ""
    return (f'<div class="mq-hold">{_ic(kind)}<span class="t"><b>관제소 배포를 멈춰 두었다</b> · 머지 {len(held["rows"])}건'
            f'({", ".join(map(link, held["issues"]))}) · {word}<span class="mq-hold-why">{ui.esc(held["why"])}</span></span></div>')


def list_html(items, bodies=None, find=None):
    """목록 행 묶음 `div.mq-list` — `find` 는 행 → 필터 속성 글(전부 보기만, 이슈 #20485)을 내는 함수다."""
    bodies = bodies or {}
    return ('<div class="mq-list" data-rows>'
            + "".join(halt_html(it) if it.get("lane") else
                      item_html(it, bodies.get(f'mq{int(it["id"])}'), find(it) if find else "")
                      for it in items)
            + '</div>')


def list_section(key, title, head, items, bodies=None, more_html="", sub_html=""):
    """목록 절 하나 — 행이 없으면 빈 글(절째 빠진다, 점검표 12). `bodies` 는 `{"mq<id>": html}`.
    `sub_html` 은 절 머리 바로 아래 한 줄(오늘 끝남의 정지 집계, 이슈 #20102).
    `lane` 이 있는 item 은 정지 행이다(`merge_rows.halt_items`)."""
    if not items:
        return ""
    return (f'<section class="mq-sec" data-sec="{ui.esc(key)}">'
            f'<div class="mq-sec-h">{ui.esc(title)} <span class="n num">{ui.esc(head)}</span></div>'
            + sub_html + list_html(items, bodies) + more_html + '</section>')


def check_top(stuck):
    """맨 위 「main 점검 막힘 n」 한 줄 — 누르면 막힌 첫 자리로 내려간다. `stuck` 은 `[(저장소 키, 이름, 막힌 줄 수)]`, 비면 빈 글이다."""
    if not stuck:
        return ""
    where = " · ".join(f"{ui.esc(label)} {n}" for _key, label, n in stuck)
    return (f'<a class="mq-ck-top" href="#main-{ui.esc(stuck[0][0])}">{_ic("stop")}<span class="t"><b>main 점검 막힘</b> · {where}</span>'
            f'{ui.icon("expand_more")}</a>')


def check_section(key, label, result, lines, *, now, note=""):
    """「main 점검」 자리 하나(이슈 #20277) — 머리 한 줄에 마지막 전체 시험 결과, 그 아래 자동 수리 이슈 줄. 줄이 없으면 머리 한 줄뿐이라
    조용하다. `result` 는 `{"kind", "word", "at", "tail"}` 또는 None, `lines` 는 그려진 줄(`autorepair.line_html`)이다.
    누르면 판이 열리는 행이 아니라 링크가 든 글이라 `data-rows`(j/k)와 `data-mpkeep` 을 달지 않는다."""
    said = ""
    if result:
        bits = [f"<b>{ui.esc(result['word'])}</b>", ui.ts(result["at"], now=now) if result["at"] else "", *map(ui.esc, result["tail"])]
        said = f'<span class="mq-ck-r">{_ic(result["kind"])}<span>{" · ".join(b for b in bits if b)}</span></span>'
    return (f'<section class="mq-sec mq-ck" data-sec="check" id="main-{ui.esc(key)}">'
            f'<div class="mq-sec-h">{ui.esc(label)} main 점검{said}</div>'
            + (f'<p class="mq-more">{ui.esc(note)}</p>' if note else "")
            + (f'<div class="mq-ck-l">{"".join(lines)}</div>' if lines else "") + '</section>')


def stale_line():
    """갱신 끊김 줄(판단 28) — 회색. 보임은 CSS 가 `.mq-live.is-stale` 에서만(`web/merge_band.js` 가 class 를 단다)."""
    return (f'<p class="mq-stale">{ui.icon("sync")} 갱신 끊김 · <span class="mp-seen num"></span> 에 본 값 · '
            '4초마다 다시 받는 중</p>')


def fold_html(key, title, body):
    """맨 아래 접힌 줄 하나(판단 26·27) — 펼치면 지금 카드 그대로."""
    return (f'<details class="mq-fold" data-fold="{ui.esc(key)}"><summary>{ui.icon("expand_more")}'
            f'<span class="t">{ui.esc(title)}</span></summary><div class="mq-fold-b">{body}</div></details>')
