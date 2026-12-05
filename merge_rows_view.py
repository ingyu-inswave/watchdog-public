"""머지 큐 행·줄·절 그리기(이슈 #2413 판 1) — `merge_rows` 의 item·lane 사전을 HTML 로.

값을 모으거나 고르지 않는다 — 낱말·꼬리·시각은 `merge_rows` 가 골랐고, 펼침 몸통 HTML 은 부르는 쪽(`merge_queue`)이
준다. 이 모듈은 `merge_queue` 를 import 하지 않는다(계획 Global Constraints — 순환과 층 섞임을 피한다).

꼴(시안 `specs/2026-12-05-merge-queue-mockups/work/core.js` `rowBtn`·`laneBtn`·`deskRow`·`deskHtml`):

- 행 하나 = `<div class="mq-item" id="mq<id>" tabindex="-1">` 안의 `<details class="mq-det" data-mpkeep="mq<id>">`.
  `<summary class="mq-row">` 가 시안의 행(아이콘 · 제목 · 꼬리 · 오른쪽 시각)이고 **안에 링크·단추·폼이 없다**(판단 3·4).
  펼치면 `.mq-body` 에 지금 카드 몸통이 그대로 선다 — 시트·판(판 2)이 오기 전까지의 임시 펼침(계획 「결정」).
- 몸통이 없으면(조각 — 4초·30초 받기) 빈 자리 `data-mpbody="0"` 를 싣는다. `web/merge_band.js` 가 같은 `data-mpkeep` 의
  옛 몸통을 옮겨 심고, 처음 나타난 행이면 이 안내가 그대로 선다.
- 줄 행도 같은 꼴(`id="lane-<키>"`)이다. 한 DOM 이 두 배치를 쓴다 — 컨테이너 860 이상은 칸 다섯(`.mq-cells`)이 표처럼
  서고 꼬리·「차례 N」이 숨는다. 그 아래는 칸이 숨고 꼬리(세 줄까지)가 선다(`web/mq.css`).
- j/k 는 목록 행만(판단 41) — 절마다 `<div class="mq-list" data-rows>`, 줄 절에는 `data-rows` 가 없다.

아이콘 이름은 `ui.icon("이름")` 글자 그대로 쓴다(`icon_scan` 이 줍는다)."""
import merge_band
import ui

# 상태 여섯(판단 6) + 머지 뒤 작업(줄, 판단 34 — 차례 기다림과 같은 아이콘) + 전부 보기의 취소 행.
ICON = {"run": "progress_activity", "queue": "schedule", "post": "schedule", "wait": "priority_high",
        "halt": "pause_circle", "fail": "warning", "ok": "check_circle", "off": "delete_outline"}
# 딕트 룩업이라 소스 스캔이 못 본다 — `icon_scan._constant_icons` 가 이 표를 읽는다.
# 색 클래스 — 머지 뒤 작업은 차례 기다림과 같은 흐림이다. 그 밖은 kind 이름 그대로(`k-<kind>`).
KCLASS = {"post": "queue"}
CELL_HEAD = ("줄", "지금", "차례", "머지 게이트", "배치 게이트", "내보내기")


def _k(kind):
    return "k-" + KCLASS.get(kind, kind)


def _ic(kind):
    return f'<span class="mq-ic {_k(kind)}">{ui.icon(ICON.get(kind, "schedule"))}</span>'


def _body(key, body):
    if body is not None:
        return f'<div class="mq-body" data-mpbody="1">{body}</div>'
    return ('<div class="mq-body" data-mpbody="0"><p class="meta">이 행의 단추·링크는 화면이 새로 고쳐지면(30초 안) '
            f'실린다 — <a href="{ui.base()}/merge#{ui.esc(key)}">지금 새로 고침</a></p></div>')


def item_html(item, body=None):
    """목록 행 하나. `body` 가 str 이면 펼침 몸통, None 이면 빈 자리(조각). summary 안에는 링크·단추·폼이 없다."""
    rid = int(item["id"])
    key = f"mq{rid}"
    title = item.get("title") or ""
    track = ""
    if item.get("kind") == "run" and item.get("band"):
        track = merge_band._track(item["band"], f"{item.get('word', '')} 단계", "mp-track mq-track")
    l2 = f'큐 {rid} · {item.get("repo_label", "")} · {item.get("tail", "")}'
    return (f'<div class="mq-item" id="{key}" tabindex="-1" data-kind="{ui.esc(item.get("kind", ""))}">'
            f'<details class="mq-det" data-mpkeep="{key}">'
            f'<summary class="mq-row{" two" if item.get("two") else ""}" '
            f'aria-label="{ui.esc(item.get("word", ""))} {ui.esc(title)}">'
            + _ic(item.get("kind", ""))
            + f'<span class="mq-main"><span class="mq-l1" title="{ui.esc(title)}">{ui.esc(title)}</span>'
              f'<span class="mq-l2" title="{ui.esc(l2)}">{ui.esc(l2)}</span>{track}</span>'
              f'<span class="mq-tm num">{ui.esc(item.get("time", ""))}</span></summary>'
            + _body(key, body) + '</details></div>')


def _cell_now(cell):
    kind, text = cell if cell else ("", "")
    ic = _ic(kind) if kind else ""
    return f'<span class="mq-c mq-c-now" title="{ui.esc(text)}">{ic}<span class="tx">{ui.esc(text)}</span></span>'


def lane_html(lane, body=None):
    """줄 행 하나 — 같은 접이 꼴, `id="lane-<키>"`. 칸 다섯은 860 이상에서, 꼬리·「차례 N」은 그 아래에서 선다."""
    key = f'lane-{lane["key"]}'
    cells = lane.get("cells") or {}
    halt = " halt" if lane.get("kind") == "halt" else ""
    tail = " · ".join(lane.get("tail") or [])
    label, word = lane.get("label", ""), lane.get("word", "")
    q = int(lane.get("q") or 0)
    return (f'<div class="mq-item mq-lane{halt}" id="{ui.esc(key)}" tabindex="-1" '
            f'data-kind="{ui.esc(lane.get("kind", ""))}">'
            f'<details class="mq-det" data-mpkeep="{ui.esc(key)}">'
            f'<summary class="mq-row" aria-label="{ui.esc(label)} 줄 {ui.esc(word)}">'
            + _ic(lane.get("kind", ""))
            + f'<span class="mq-main"><span class="mq-l1"><span class="w">{ui.esc(label)}</span>'
              f'<span class="mq-lw"> · <span class="w">{ui.esc(word)}</span></span></span>'
              f'<span class="mq-l2" title="{ui.esc(tail)}">{ui.esc(tail)}</span></span>'
            + '<span class="mq-cells">' + _cell_now(cells.get("now"))
            + f'<span class="mq-c r num">{q}</span>'
            + f'<span class="mq-c num" title="{ui.esc(cells.get("gate", "—"))}">{ui.esc(cells.get("gate", "—"))}</span>'
            + f'<span class="mq-c" title="{ui.esc(cells.get("batch", "—"))}">{ui.esc(cells.get("batch", "—"))}</span>'
            + f'<span class="mq-c num" title="{ui.esc(cells.get("out", "—"))}">{ui.esc(cells.get("out", "—"))}</span>'
            + '</span>'
            + f'<span class="mq-tm num">차례 {q}</span></summary>'
            + _body(key, body) + '</details></div>')


def lanes_section(lanes, bodies=None):
    """줄 절 — 저장소마다 한 행. `data-rows` 를 달지 않는다(판단 41 — j/k 는 목록 행만)."""
    bodies = bodies or {}
    head = "".join(f'<span{" class=\"r\"" if h == "차례" else ""}>{h}</span>' for h in CELL_HEAD)
    return ('<section class="mq-sec" data-sec="lanes"><div class="mq-sec-h">줄</div>'
            f'<div class="mq-lanehead" aria-hidden="true">{head}</div>'
            + "".join(lane_html(ln, bodies.get(f'lane-{ln["key"]}')) for ln in lanes)
            + '</section>')


def list_section(key, title, head, items, bodies=None, more_html=""):
    """목록 절 하나 — 행이 없으면 빈 글(절째 빠진다, 점검표 12). `bodies` 는 `{"mq<id>": html}`."""
    if not items:
        return ""
    bodies = bodies or {}
    return (f'<section class="mq-sec" data-sec="{ui.esc(key)}">'
            f'<div class="mq-sec-h">{ui.esc(title)} <span class="n num">{ui.esc(head)}</span></div>'
            '<div class="mq-list" data-rows>'
            + "".join(item_html(it, bodies.get(f'mq{int(it["id"])}')) for it in items)
            + '</div>' + more_html + '</section>')


def stale_line():
    """갱신 끊김 줄(판단 28) — 회색. 보임은 CSS 가 `.mq-live.is-stale` 에서만(`web/merge_band.js` 가 class 를 단다)."""
    return (f'<p class="mq-stale">{ui.icon("sync")} 갱신 끊김 · <span class="mp-seen num"></span> 에 본 값 · '
            '4초마다 다시 받는 중</p>')


def fold_html(key, title, body):
    """맨 아래 접힌 줄 하나(판단 26·27) — 펼치면 지금 카드 그대로."""
    return (f'<details class="mq-fold" data-fold="{ui.esc(key)}"><summary>{ui.icon("expand_more")}'
            f'<span class="t">{ui.esc(title)}</span></summary><div class="mq-fold-b">{body}</div></details>')
