"""flow_view — 작업 흐름의 그림(이슈 #1082, spec 1055 §3.3 「고리 계열」 9·§5.4 태스크 4).

`flow.rows` 가 낸 행 dict 를 HTML 로만 옮긴다 — 판정은 여기서 다시 하지 않는다. 글은 모두 `ui.esc`.

- `ring(row)` — 20px 고리 시계. 안 원판 다섯 조각(r 6.7)이 세션 진행, 바깥 네 호(r 8.9)가 머지 진행, 가운데
  원이 표식(! 내 차례, ✓ 머지됨, ✕ 실패). 조각과 호마다 `<title>`(단계 · 상태)이 툴팁이다.
- `ring(row)` 은 옛 「지금」 화면의 고정 행만 썼다(그 화면은 판 2 에서 걷혔다). 차례별 행은 앞자리 표지(`lead_mark`)와 단계 열(`stage_col`)이고, 세션 다섯·머지 넷 칸은
  동작 판 끝 「이번 회차가 한 일」(`big_cells`)에만 선다(이슈 #20145 — 행에 올리면 펴지던 아홉 칸은 걷었다).
- `render_list(rows, *, token)` — 묶음 넷과 행(`.wf-row[data-nav-item]`, 행 본문 링크 `a.wf-go` 에
  `data-nav-main` — #2280 꼴, `row_html`). 폰 길게 누름 시트의 재료는 행 끝 숨은 덩이다(`_sheet`).
  묶음 머리(색 점, 이름, 개수 알약, 「문제 n」)는 구획 틀 안 첫 줄이다(이슈 #20145 판단 11).
- `render_panel` — 부를 때만 받는 동작 판(이슈 #20145). 판과 폰 시트가 같은 줄(`panel_lines`)과 채운 단추(`panel_primary`)를 쓴다.
  폼은 `back` 을 실어 흐름으로 돌아온다(`flow.back_loc`).
- `toolbar(view, q)` — 이슈 화면 본문 맨 위의 도구줄(이슈 #2344 → #20619): 짜임 단추(작업 탭), 거르기 칸, ⋯ 메뉴(사슬 보기·
  기술지원 시작·조수 시작·머지 큐 열기·행 읽는 법), 「새 이슈」. 목록을 고르는 자리는 제목 줄 탭(`tabs_html`)이다.
  `render_page` — 맨 `/issues`(와 `/issues?q=`) 쪽.
- `view_acts(view, q)` — 이슈 화면의 떠 있는 메뉴 「이 화면」 칸(작업·만든 순·맡길 거리·필터 칸·목록 짜임·더 보기, 이슈 #20111 판 4 결정 48 → #20619).

상태 기호는 SVG 선과 CSS 로 그린다. 아이콘 글꼴은 97개만 담은 subset 이라 새 이름을 쓰면 글자가 그대로
드러난다(`docs/icons.md`). 칸 상태 키는 `flow` 모듈 머리의 표와 같고, class 는 `wf-s-<키>` 다. CSS 는
`web/shell.css` 「작업 흐름 단계 표시」 절."""
import datetime as dt
import json
import math
import re
import urllib.parse
from typing import NamedTuple

import issuestage
import pcmark
import pcwait
import mine
import oldissues
import outpulse
import pulse_view
import rowacts
import ui
import workspan

R_SLICE, R_ARC = 6.7, 8.9


def _pt(r, deg):
    a = math.radians(deg)
    return f"{10 + r * math.sin(a):.2f} {10 - r * math.cos(a):.2f}"


# 12시에서 시계 방향. 조각은 72도씩, 호는 90도 칸 안에서 양끝 9도씩 띄운다(시안 work-unified.html 과 같은 좌표)
SLICE_D = tuple(f"M10 10L{_pt(R_SLICE, 72 * i)}A{R_SLICE} {R_SLICE} 0 0 1 {_pt(R_SLICE, 72 * (i + 1))}Z"
                for i in range(5))
ARC_D = tuple(f"M{_pt(R_ARC, 90 * i + 9)}A{R_ARC} {R_ARC} 0 0 1 {_pt(R_ARC, 90 * i + 81)}" for i in range(4))
# 가운데 표식 — 글자가 아니라 선이다(5px 글자는 기기마다 글꼴이 갈린다)
CENTER_D = {"w": "M10 8.1V10.4M10 11.8V11.85", "ok": "M8.5 10.1L9.6 11.2L11.6 8.9",
            "f": "M8.9 8.9L11.1 11.1M11.1 8.9L8.9 11.1", "t": "M10 8.1V10.1L11.4 11.1", "r": ""}
CENTER_WORD = {"w": "내 차례", "ok": "머지됨", "f": "머지 실패"}
# 끝남 뒤 단계(이슈 #2415 R25) — 행에 `code`(`codestage.issue_stage`)가 붙으면 가운데 표식은 코드 상태를 따른다: 체크는
# 쓸 수 있음만, 기다림 시계 바늘(t), 도는 중 경로 없는 채운 점(r), 셀 단계 없음은 표식 없음. `code` 가 없는 행(단계 셈이
# 못 붙었다)은 흐름의 `center` 그대로 「머지됨」이다 — 재지 못한 것을 「쓸 수 있음」이라 말하지 않는다(판단 16)
CODE_CENTER = {"ok": "ok", "wait": "t", "run": "r", "fail": "f", "me": "w"}
CODE_WORD = {"ok": "쓸 수 있음", "t": "기다림", "r": "도는 중", "f": "실패", "w": "내 차례"}   # ok 는 단계 낱말이 먼저


def center_of(row):
    """고리 가운데 표식 (키, 낱말) — 없으면 ("", "")."""
    code = row.get("code")
    if code:
        c = CODE_CENTER.get(code.get("k"), "")
        if c == "ok":            # 체크는 「쓸 수 있음」과 「코드 변경 없음」이 나눠 쓴다 — 낱말은 단계 자신의 것
            return c, code.get("word") or CODE_WORD["ok"]
        return c, CODE_WORD.get(c, "")
    c = row.get("center") or ""
    return (c, CENTER_WORD[c]) if c in CENTER_WORD else ("", "")


def _title(c, extra=""):
    return f'{c["name"]} · {c["word"]}{extra}'


def _fail_note(row, c):
    n = row.get("prior_fails") or 0
    return f" · 앞선 실패 {n}" if n and c["name"] == "진행" else ""


def label(row):
    """고리와 칸의 글 요약 — 화면 읽기 프로그램용(`aria-label`)."""
    parts = ["세션 " + ", ".join(f'{c["name"]} {c["word"]}' for c in row["slices"])]
    if row.get("arcs"):
        parts.append("머지 " + ", ".join(_title(c, _fail_note(row, c)).replace(" · ", " ", 1) for c in row["arcs"]))
    else:
        parts.append(row.get("arcs_none") or "머지 축 없음")
    word = center_of(row)[1]
    if word:
        parts.append(word)
    return " / ".join(parts)


def ring(row):
    """20px 고리 시계 SVG."""
    out = [f'<svg class="wf-ring" viewBox="0 0 20 20" width="20" height="20" role="img"'
           f' aria-label="{ui.esc(label(row))}">']
    for d, c in zip(SLICE_D, row["slices"]):
        out.append(f'<path class="wf-sl wf-s-{ui.esc(c["state"])}" d="{d}"><title>{ui.esc(_title(c))}</title></path>')
    if row.get("arcs"):
        for d, c in zip(ARC_D, row["arcs"]):
            out.append(f'<path class="wf-ar wf-s-{ui.esc(c["state"])}" d="{d}">'
                       f'<title>{ui.esc(_title(c, _fail_note(row, c)))}</title></path>')
    else:
        out.append(f'<circle class="wf-no" cx="10" cy="10" r="{R_ARC}">'
                   f'<title>{ui.esc(row.get("arcs_none") or "")}</title></circle>')
    ctr, word = center_of(row)
    if ctr in CENTER_D:
        d = CENTER_D[ctr]
        out.append(f'<g class="wf-ctr wf-s-{ctr}"><circle cx="10" cy="10" r="3.2"/>'
                   + (f'<path d="{d}"/>' if d else "") + f'<title>{ui.esc(word)}</title></g>')
    out.append("</svg>")
    return "".join(out)


# ── 이슈의 단계와 앞자리 표지(이슈 #20145 r2 4·6·12절) ─────────────────────────
# 판정은 `issuestage` 가 하고 `flow.rows` 가 행에 싣는다(`stage`·`lead`·`why`·`note`). 여기는 그리기만 한다.

def stage_bar(stage, *, big=False):
    """칸 네 개(설계·구현·머지·내보내기) — 채운 만큼이 끝난 만큼, 지금 칸은 파란 테두리, 구현 칸 속은 착지한 판만큼 찬다. 칸이 없는
    단계(시작 전·단계 모름·끝남)는 같은 폭의 빈 자리라 낱말이 세로로 맞는다."""
    cls = "wf-sb" + (" big" if big else "")
    if not stage or (stage["d"] < 0 and stage["c"] < 0):
        return f'<span class="{cls} no" aria-hidden="true"></span>'
    out = []
    for i in range(len(issuestage.STEPS)):
        if i == stage["c"]:
            p = stage.get("p")
            fill = f' style="--a:{100 * p[0] / p[1]:.1f}%"' if p and p[0] else ""
            out.append(f'<i class="c"{fill}></i>')
        else:
            out.append('<i class="d"></i>' if i < stage["d"] else "<i></i>")
    return f'<span class="{cls}" aria-hidden="true">{"".join(out)}</span>'


def stage_col(row):
    """제목 앞 단계 열 — 칸 막대와 낱말. 단계가 없는 행(기술지원·조수·이슈 없는 세션)은 빈 열로 제목 자리만 맞춘다. 낱말 「시작 전」·
    「단계 모름」·「끝남」과 다 끝난 행(`fully_done`, 이슈 #20284 S5)은 흐리다 — 닫혔어도 지금 칸이 있으면(코드가 나가는 중) 흐리지 않는다.
    분모가 두 자리 이상인 구현 낱말은 「판」을 뗀다(판단 23 — 「구현 10/12」, 단계 열 136px). 수는 올림 글(`tip`)에 그대로 있다."""
    stg = row.get("stage")
    if row.get("blocked"):
        # 막힌 행(이슈 #20361) — 막대 없이 「막힘」. 오늘 「일 아직」 행이 쓰던 「닫힘」(`WAIT_STAGE`)을 갈음한다. 칸은 이 이슈 제 몫의 진행이
        # 끝났다는 뜻이라 안 그린다
        return f'<span class="wf-sg">{stage_bar(None)}<b class="wf-sw blk">{BLOCK_WORD}</b></span>'
    if not stg:
        return '<span class="wf-sg"></span>'
    if row.get("work_wait"):
        # 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134 판단 45) — 「끝남」은 끝난 일로 읽혀 「닫힘」, 흐리지 않는다. 칸은 그리지 않는다
        # (이슈 #20284 S2 — 칸은 이 이슈 제 몫의 진행이고 그 몫은 끝났다). 단계 dict 는 그대로다(동작 판 `issue_ladder(pending=)` 가
        # 같은 행의 「끝남」을 따로 바꾼다)
        return (f'<span class="wf-sg" title="{ui.esc(workspan.PILL_CLOSED_PENDING)}">{stage_bar(None)}'
                f'<b class="wf-sw">{WAIT_STAGE}</b></span>')
    dim = " m" if stg.get("dim") or fully_done(row) else ""
    word = _PAN_UNIT.sub(r"\1", stg["w"])
    # 낱말 끝 「판」은 `span.pan` — 폰 꼴(A3)이 숨긴다. 분모 두 자리 이상은 위에서 이미 뗐다(판단 9가 판단 23 을 넓힘)
    word = _PAN_TAIL.sub(lambda m: f'{m.group(1)}<span class="pan">판</span>', ui.esc(word))
    return (f'<span class="wf-sg" title="{ui.esc(stg["tip"])}">{stage_bar(stg)}'
            f'<b class="wf-sw{dim}">{word}</b></span>')


_PAN_UNIT = re.compile(r"(\d+/\d{2,})판$")    # 판단 23 — 분모 두 자리 이상인 「구현 n/N판」의 「판」
_PAN_TAIL = re.compile(r"(\d+/\d+)판$")        # 판단 9 — 남은 「구현 5/7판」의 「판」을 `span.pan` 으로 싼다


def fully_done(row):
    """이슈와 그 일, 제 코드가 다 끝난 행인가(이슈 #20284 S5) — 이슈가 닫혔고 일이 안 남았고(`work_wait` 아님) 단계 지금 칸이 없다.
    흐림(`stage_col`)과 꼬리의 닫힌 때(`tail_values` 「closed」)가 이 행에만 선다. 판정은 다시 하지 않고 흐름 행 값만 읽는다."""
    stg = row.get("stage")
    return bool(row.get("closed")) and not row.get("work_wait") and not (stg and stg.get("c", -1) >= 0)


BLOCK_WORD = "막힘"                    # 막힌 행 단계 열 낱말(이슈 #20361 — `issuestage.MARKS["block"]` 이름과 같다)
WAIT_STAGE = "닫힘"                    # 「일 아직」 행 단계 열 낱말(판단 45 — 닫힌 때는 행 꼬리에 없다, 이슈 #20284 S5)


def mark_name(row):
    """앞자리 표지의 읽는 이름 — `issuestage.MARKS` 의 이름 그대로(「일 아직」 행은 막힘 표지라 「막힘」, 이슈 #20361). 표지가 없는 행은 ''."""
    k = row.get("lead") or ""
    return issuestage.MARKS[k][1] if k in issuestage.MARKS else ""


def lead_mark(row, *, named=True):
    """앞자리 표지 하나 — 문제(채운 경고) · 내 차례 · 진행 중(회색이면 조용함) · 기다림 · 막힘 · 끝남, 그 밖은 빈 자리. 아이콘마다 읽는 이름과
    올림 글이 뜻을 말한다. named=False 는 이름을 글자로 곁에 적는 자리(값 표 「지금」 줄)라 아이콘을 읽지 않게 숨긴다."""
    k = row.get("lead") or ""
    if k not in issuestage.MARKS:
        return ""
    ic, name = issuestage.MARKS[k][0], mark_name(row)
    fill = " msr--fill" if k == "bad" else ""
    fill += " spin" if k == "work" else ""     # 「조용함」은 같은 글리프여도 안 돈다(이슈 #20252)
    say = f'role="img" aria-label="{name}" title="{name}"' if named else 'aria-hidden="true"'
    return f'<span class="msr wf-mk m-{k}{fill}" {say}>{ic}</span>'


def lead_tone(row):
    return issuestage.MARKS.get(row.get("lead") or "", ("", "", "mute"))[2]


def bad_count(rows):
    """구획 머리 「문제 n」의 n — 그 구획에서 빨간 행 수(세션 상태를 모으는 동안의 행은 빼고)."""
    return sum(1 for r in rows if r.get("lead") == "bad" and not r.get("pending"))


def bad_head(n):
    return f'<span class="wf-gbad">{ui.icon("warning", fill=True)}문제 {n}</span>' if n else ""


# ── 목록(태스크 5) ──────────────────────────────────────────────────────────

TITLE = "이슈"                            # 보기들이 같은 화면이라 제목도 같다(spec 1113 §4.6, D4)
CHAINS_HREF = "/issues?view=chains"      # 사슬 보기(이슈 #1956 — `chain_view.CHAINS_HREF` 와 같은 값)
MADE_HREF = "/issues?view=made"         # 만든 순 보기(이슈 #2344 판 2 — `made_view`)
# 탭 줄의 만든 순·사슬 칸(이슈 #20619 §8) — 목록 탭(`TABS`)·「스카이라인」과 한 줄이다. 사슬은 사슬 보기를 연 동안만 끝에 선다
MADE_TAB, MADE_NAME = "made", "만든 순"
CHAINS_TAB, CHAINS_NAME = "chains", "사슬"
TURN_HREF = "/issues?t=work"            # 다른 보기에서 작업 탭으로 — `t` 가 없으면 탭 맞춤이 기억한 탭(내가 할 일·끝남)으로 되돌린다
# 하단 「이슈」 칸의 보기(이슈 #20564 → #20619) — 다시 누르면 작업 ↔ 만든 순만 돈다. 화면의 보기 줄은 탭 줄이다(`tabs_html` 의 `data-view-tab`)
NAV_VIEWS = ((TURN_HREF, "작업"), (MADE_HREF, MADE_NAME))
ui.set_nav_views("/issues", NAV_VIEWS)
# 폰 떠 있는 메뉴 「이 화면」 칸(이슈 #20111 판 4, 시안 결정 48) — (열쇠, 이름, 아이콘). 작업·만든 순·맡길 거리에 ⋯ 「더 보기」다
# (상태별 칸은 이슈 #20619 가 「맡길 거리」로 갈았다). ⋯ 는 폰 위에서 걷어(`data-pc`) 이 칸이 그 손잡이(`data-pact`)를 대신 누른다 —
# 판은 지금 것 그대로이고 칸에 이미 있는 「맡길 거리」 줄만 폰에서 숨긴다. 아이콘 열은 `icon_scan._constant_icons` 가 읽는다. 「더 보기」
# 대상 이름은 `wf-more` 가 아니다 — 그 이름은 최근 끝남 「최근 처리에서 더 보기」 링크의 것이다(`test_toolbar_menu_button_is_an_icon_button_not_the_done_more_link`).
VIEW_ICONS = {"turn": "flag", "made": "format_list_numbered", "delegate": "outbox"}
MORE_ACT = ("more", "더 보기", "more_horiz", "viewmore")
# 「내가 할 일」 탭의 한 줄 담기 칸(이슈 #20152 판 2 계획이 정한 것 2) — 이 탭에서만 맨 앞(`ui.seat` 의 아랫줄 오른쪽 끝, 엄지 자리).
# 본문의 숨은 `[data-pact="oneline"]`(`mine_view.oneline_form`)을 누르고 `web/mineline.js` 가 시트를 연다
ONELINE_ACT = ("oneline", "할 일 담기", "add", "oneline")
# 모두 펼치기 · 모두 접기(이슈 #20681) — 폰은 도구줄 단추를 걷고 이 칸이 대신 누른다. 이름과 아이콘은 web/foldall.js 가 지금 상태로 바꾼다
FOLDALL_ACT = ("foldall", ui.FOLDALL_NAME, "unfold_more", "foldall")
LAYOUT_ACT = ("layout", "목록 짜임", "sort", "layout")      # 폰은 짜임 단추를 걷고 이 칸이 그 메뉴를 연다(이슈 #20645)
_ACT_VIEWS = ("turn", "made")                  # 「이 화면」 칸을 갖는 화면 — 사슬 보기는 이 판 밖이라 ⋯ 를 위에 그대로 둔다
# 「행 읽는 법」(r2 판단 42·9절) — 앞자리 표지 다섯과 단계 칸 넷
BLOCK_ICON = "block"                     # 막힘 표지(이슈 #20361 판단 1) — `issuestage.MARKS["block"]` 과 같은 이름
LEGEND = "앞자리: 빨간 경고 문제 · 사람 내 차례 · 도는 고리 진행 중(회색이면 조용함) · 시계 기다림 · 금지 막힘 · 체크 끝남"
LEGEND_CELLS = ("칸 넷은 설계 · 구현 · 머지 · 내보내기다. 채운 만큼이 끝난 만큼이고 파란 테두리가 지금 단계다. "
                "넷을 다 지나면 「쓸 수 있음」, 판이 여럿이면 「구현 2/4판」처럼 착지한 판을 센다")
# 행 누르는 법(이슈 #20145 판단 1·2 → #20255) — 폰은 한 번 누르면 행이 가는 곳(`row_href`)이고 동작은 길게 누름 시트다. 데스크톱은
# 한 번 누르면 동작 판, 두 번 누르면 행이 가는 곳이다(web/flow.js)
# 숨은 값 가는 길과 관련 이슈 펼침(이슈 #20284) — 잘린 값은 폰 시트·데스크톱 판의 값 표에 다 서고, 펼침 칸은 폰 행 끝(고정 행도 같다, 이슈 #20681)·데스크톱 행 왼쪽이다
LEGEND_TOUCH = ("폰: 누르면 대화(세션을 띄운 적 없거나 닫힌 이슈는 정보, 답할 결정이 있으면 결정 카드) · 오른쪽으로 밀면 정보 · "
                "길게 누르면 잘린 값까지 이 행의 값이 다 보인다 · 끝 칸을 누르면 관련 이슈가 펼쳐진다 · 접힌 것은 ＋ 의 「모두 펼치기」가 한꺼번에 편다 · 고정·완료 같은 동작도 그 시트에 있다")
LEGEND_DESK = ("데스크톱: 한 번 누르면 오른쪽 판에 이 행의 값이 다 보인다 · 왼쪽 칸이나 → 로 관련 이슈를 펼치고, 위의 「모두 펼치기」가 접힌 것을 한꺼번에 편다 · "
               "고정·완료·기록 같은 동작도 그 판에 있다 · 두 번 누르면 폰에서 누를 때와 같은 곳")
# 구획 색 — 머리 점과 개수 알약이 같이 쓴다(spec 1113 §4.3). 내 차례 호박, 진행 중 강조색, 최근 끝남 초록, 대기 회색.
# 머리 아이콘은 없다(§4.5 규칙 4 — 같은 아이콘이 행 동작과 뜻을 다퉜다)
_BUCKET_TONE = {"pc": "idle", "me": "warn", "run": "acc", "lim": "idle", "resv": "acc", "done": "ok", "wait": "idle", "block": "idle", "pin": "idle", "auto": "idle"}   # pin: 고정 구획(이슈 #20011)
_FOLD_IDS = 5                            # 접이 손잡이에 미리 보여 줄 번호 수
EMPTY = "열린 이슈도 도는 세션도 닫힌 이슈도 없다"
EMPTY_OPEN = "열린 이슈도 도는 세션도 없다"       # 작업 탭이 비었는데 끝남 탭에 행이 있을 때(이슈 #20361 4절 6번)
EMPTY_DONE = "끝난 것은 「끝남」 탭에"
DONE_NONE = "최근 7일 동안 끝난 이슈 없음"       # 끝남 탭에 7일 안 행이 0일 때 본문 앞 한 줄(이슈 #20361 4절 4번)
EMPTY_HOW = "세션을 띄우기 전에는 정보가, 띄운 뒤에는 대화가 열린다"   # 1회차 판단 30 — 꼬리·안내 줄과 같은 말


def _with_q(href, q, asked=False):
    """보기 주소에 거르기 글과 「내 요청」 칩(`asked=1`, 이슈 #20525 판 2)을 싣는다 — 보기를 바꿔도 남는다(판단 4). 공백은 `%20`(`+` 면 `issues.safe_back` 의 문자 집합을 못 지난다). 칩이 꺼졌으면 주소는 종전 그대로다."""
    if asked:
        href += ("&" if "?" in href else "?") + "asked=1"
    if not q:
        return href
    return href + ("&" if "?" in href else "?") + "q=" + urllib.parse.quote(q, safe="")


# ── 「내 요청」 칩(이슈 #20525 판 2) ─────────────────────────────────────────────────────────────────────────
# 칩은 거르기 글 `q` 와 같은 급의 필터다 — 주소 `asked=1` 에만 있고 기억하지 않는다. 켜면 내 글이 간 이슈(`widefind.load_asked`)만 남는다.
ASKED_NAME = "내 요청"
ASKED_NONE = "내 요청이 간 이슈가 없다"
ASKED_OFF = "내 요청을 못 읽었다"


def asked_param(qs):
    """쿼리(`parse_qs` 꼴) → 칩이 켜졌나. `1` 밖의 값은 꺼짐이다."""
    return ((qs or {}).get("asked") or [""])[0] == "1"


class Asked(NamedTuple):
    """켜진 칩이 읽은 것 — `at` 은 {이슈 번호: 내가 마지막으로 보낸 때}, `ok` 가 거짓이면 못 읽었다(빈 목록으로 속이지 않고 `ASKED_OFF` 를 세운다)."""
    at: dict
    ok: bool = True

    def within(self, ids):
        """보는 저장소의 이슈 집합(None 이면 전체)과의 교집합."""
        return set(self.at) if ids is None else set(self.at) & set(ids)


def read_asked(on, conn=None):
    """칩이 켜졌으면 `Asked`, 꺼졌으면 None(`load_asked` 를 부르지 않는다). `conn` 이 없으면 연결을 스스로 열고 닫는다."""
    if not on:
        return None
    import tracker
    import widefind
    try:
        c = conn or tracker.connect()
        try:
            return Asked(widefind.load_asked(c))
        finally:
            if conn is None:
                c.close()
    except Exception:  # noqa: BLE001 — 칩 하나 때문에 쪽이 죽으면 안 된다
        return Asked({}, False)


def asked_line(asked, off_href):
    """칩이 켜진 목록에 맞는 이슈가 없을 때의 한 줄과 「내 요청 필터 끄기」(세 보기 공통). 못 읽었으면 `ASKED_OFF` 한 줄과 「다시 읽기」다."""
    if not asked.ok:
        return f'<p class="empty" data-asked-fail>{ui.esc(ASKED_OFF)}</p>{ui.empty_act(ui.reread())}'
    return (f'<p class="empty" data-asked-none>{ui.esc(ASKED_NONE)}</p>'
            + ui.empty_act(ui.next_link("filter_list_off", "내 요청 필터 끄기", off_href, " data-asked-off")))


def asked_attr(asked):
    """목록 뿌리의 `data-asked="1"` — 이 조각이 칩을 켠 채 걸렀다(web/issuefind.js 가 바란 상태와 견준다). 꺼졌으면 빈 글.
    못 읽었으면 `data-wd-nozero` 도 — 「「q」에 맞는 이슈가 없다」 줄이 못 읽음 줄과 함께 서지 않게."""
    if asked is None:
        return ""
    return ' data-asked="1"' + ("" if asked.ok else " data-wd-nozero")


def unsent_box(token, q, asked):
    """칩이 켜진 목록 맨 위의 보내기 전 묶음(모든 이슈의 임시저장·예약 글 — 자료 `myreq.unsent`, 꼴 `chatsched_view.unsent_html`) — 세 보기 뿌리의
    첫 자식이다. 글 `q` 가 있거나 칩이 꺼졌거나 0건이면 빈 글. 보는 저장소와 탭을 가리지 않는다. 세는 행이 아니다(`data-title` 없음)."""
    if asked is None or q:
        return ""
    import chatsched_view
    import myreq
    import tracker
    try:
        conn = tracker.connect()
        try:
            inner = chatsched_view.unsent_html(myreq.unsent(conn), dt.datetime.now())
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 묶음 하나 때문에 목록이 죽으면 안 된다
        return ""
    return f'<div data-unsent-box data-token="{ui.esc(token)}">{inner}</div>' if inner else ""


def asked_css():
    """보내기 전 묶음의 꼴 — 묶음은 조각으로 나중에 오니 세 쪽이 칩과 상관없이 늘 싣는다."""
    return f"<style>{ui.TALKSCHED_CSS}</style><style>{ui.UNSENT_CSS}</style>"


def _jump_re():
    """번호 주소 꼴 정규식 — `jump.PATTERNS` 원문(결정 `1.2`, 이슈 `#12`, 리포트 `r 3`, 큐 `q 5`, 회의록 `m 1`)을 `|` 로 이었다.
    맨숫자(`jump.BARE`)는 PATTERNS 에 없어 들지 않는다 — 맨숫자는 거르기 글이다. `issuefind.js` 가 대소문자 무시로 컴파일해
    (`jump._RX` 와 같다) 이 꼴의 글은 주소에 싣지도 몸통을 받지도 않고, Enter 만 서버의 번호 바로 가기(302)에 맡긴다. 원문은
    파이썬과 JS 가 같이 읽는 꼴이다(`jump` 머리말)."""
    import jump
    return "|".join(f"(?:{src})" for _k, src, _lab in jump.PATTERNS)


def jump_card(q):
    """거르기 글이 번호면 목록 몸통 맨 위에 서는 「바로 가기」 후보 카드(이슈 #835) — 작업·만든 순이 함께 쓴다. 몸통 안이라 치는 대로 받는 조각과 함께
    갈리고, 글이 바뀐 동안은 `web/issuefind.js` 가 숨긴다. 번호가 아니거나 대상이 없으면 빈 글."""
    import jump
    try:
        return jump.card_html(jump.lookup(q)[0])
    except Exception:  # noqa: BLE001 — 카드 하나 때문에 목록이 죽으면 안 된다
        return ""


def _team_item():
    """⋯ 의 「팀 서버 — 맞춤 14:02 · 보낼 것 0」 줄(이슈 #20145 판 2 작업 5, 설계 1절) — 차례별 쪽은 팀 서버 머리 줄을 싣지 않고
    (`_sink_band`), 맞춤 시각과 탈은 여기다(이슈 밖 줄은 이슈 #20256 에서 걷었다). 누르면 `/team`. 합류하지 않았으면
    빈 글이고 `teamsync` 를 싣지 않는다(값싼 합류 판정이 먼저). 연결이나 상태 읽기가 터지면 줄 대신 「상태를 못 읽었다」다 —
    도구줄은 선다."""
    import sqlite3
    import issues
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 도구줄이 연결 하나로 죽지 않는다
        return ""
    try:
        try:
            ts = tracker._teamsync(conn)
        except sqlite3.Error:
            return ""
        if ts is None:
            return ""
        try:
            text = "팀 서버 — " + issues.team_text(ts.status(conn))
        except sqlite3.Error:
            text = "팀 서버 — 상태를 못 읽었다"
    finally:
        conn.close()
    return f'<a class="mi" href="{ui.addr("/team")}">{ui.esc(text)}</a>'


def menu_links(extra):
    """⋯ 맨 앞에 설 그 보기만의 항목 [(이름, 주소)] → 링크들. 도구줄(`_more_menu`)과 만든 순 몸통의 `<template data-mv-order>`(`made_view.pane`)가
    같이 쓴다 — ⋯ 는 몸통 밖이라 `web/madelist.js` 가 새 몸통의 것으로 갈아 끼운다(이슈 #20525 판 2)."""
    return "".join(f'<a class="mi" href="{ui.esc(ui.addr(u))}" data-keepq>{ui.esc(n)}</a>' for n, u in extra)


def _more_menu(view, extra=None):
    """도구줄 ⋯ — 하루 한 번도 안 쓰는 것을 접는다(#2280 판단 88). 데스크톱·폰 모두 행 메뉴와 같은 펼침 메뉴
    (`details.rowmenu` — 바깥 누름 닫기·화살표는 `rowmenu.js`). 「행 읽는 법」(옛 「칸 읽는 법」, 이슈 #20145)은 옛 범례 자리의 접이(키와 행 누르는 법도 —
    판단 88)이고 차례별에서만 뜻이 있다(r1 점검 문항 30). 「사슬 보기」는 사슬 보기 자신에서는 뺀다(지금 쪽을 가리킨다).
    extra: 그 보기만의 맨 앞 항목 [(이름, 주소)] — 만든 순의 차례 바꾸기(판단 11: 번호 차례 뒤집기, #2348 판단 79: 「처리된
    순으로」·「만든 순으로」). (이름, 주소) 하나만 줘도 된다. 주소는 거르기 글을 실은 채라 `data-keepq` 를 달아 치는 동안
    `issuefind.js` 가 글을 고쳐 단다."""
    import fieldstart   # 「기술지원 시작」 주소(이슈 #2022) — fieldstart 가 issues 를 싣는다, 그릴 때만
    import secretary    # 「조수 시작」 주소(이슈 #20111) — 같은 까닭
    extra = [extra] if extra and isinstance(extra[0], str) else list(extra or ())
    items = menu_links(extra)
    items += (f'<a class="mi" href="{ui.addr(CHAINS_HREF)}">사슬 보기</a>' if view != "chains" else "")
    items += (f'<a class="mi" href="{ui.addr(fieldstart.PATH)}">기술지원 시작</a>'
              # 값 없는 `data-sec` — 누르면 조수 창이 열린다(조수가 없으면 빈 꼴의 시작 단추, 이슈 #20243 판단 20). 스크립트가 없으면 시작 화면
              f'<a class="mi" href="{ui.addr(secretary.PAGE_PATH)}" data-sec>조수 시작</a>'
              # 맡길 거리는 「지금」 묶음에서 이슈 묶음으로 왔다(#20145 판 2 판단 20·21) — 도구줄에서도 닿는다
              f'<a class="mi" href="{ui.addr("/delegate")}"{" data-in-acts" if view in _ACT_VIEWS else ""}>맡길 거리</a>'
              f'<a class="mi" href="{ui.addr("/merge")}">머지 큐 열기</a>')
    team = _team_item() if view == "turn" else ""
    items += team
    if view == "turn":
        items += ('<details class="wf-legend"><summary class="mi">행 읽는 법</summary>'
                  f'<div class="wf-legend-b"><p>{ui.esc(LEGEND)}</p><p>{ui.esc(LEGEND_CELLS)}</p>'
                  '<p><kbd>n</kbd> 새 이슈 · <kbd>f</kbd> 필터 칸 · <kbd>j</kbd>/<kbd>k</kbd> 행 이동 · '
                  '<kbd>Enter</kbd> 들어가기 · <kbd>→</kbd> 동작 판 · <kbd>.</kbd> 행 메뉴 · <kbd>r</kbd> 판의 기록 쓰기</p>'
                  f'<p>{ui.esc(LEGEND_TOUCH)}</p><p>{ui.esc(LEGEND_DESK)}</p></div></details>')
    tip = " · ".join(x for x in (*(n for n, _u in extra), "사슬 보기" if view != "chains" else "", "기술지원 시작",
                                    "조수 시작", "맡길 거리", "머지 큐 열기", "팀 서버" if team else "",
                                    "행 읽는 법" if view == "turn" else "") if x)
    # `wf-tools` — `wf-more` 는 최근 끝남 「최근 처리에서 더 보기」 링크(12px 글)의 이름이라 겹치면 ⋯ 가 작은 글자로 선다.
    # 세 보기의 ⋯ 는 폰에서 걷고(`data-pc`) 「이 화면」의 「더 보기」가 대신 누른다(`data-pact`, 이슈 #20111 판 4 결정 48)
    pc = f' data-pc data-pact="{MORE_ACT[3]}"' if view in _ACT_VIEWS else ""
    return (f'<details class="rowmenu wf-tools"><summary aria-label="{MORE_NAME}"' + pc + ui.tip(f"{MORE_NAME} · {tip}")
            + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">{items}</div></details>')


# 도구줄 ⋯ 의 글 이름(뜻 사전 「더 보기 — <무엇>」, 단추 규칙 #20278 어긋남 32) — `plan.py` 의 간트 ⋯ 도 같은 이름이다
MORE_NAME = "더 보기 — 보기"
# 짜임 단추(이슈 #20619) — 선택지 이름은 설정 `issues.layout` 의 것이고 여기는 메뉴의 한 줄 설명만 든다
LAYOUT_BTN = "이슈 목록 짜임"
LAYOUT_NOTE = {"state": "고정은 제 칸 맨 위, 막힘은 막힘 칸",
               "under": "막힌 이슈를 막는 이슈 바로 밑에 한 줄로",
               "pins": "고정한 이슈를 맨 위 「고정」 칸에 따로"}


def layout_button(token, current, locked=False):
    """도구 줄의 짜임 단추(이슈 #20619) — 데스크톱은 아이콘과 지금 이름이고 폰은 걷는다(`data-pc`) — 「이 화면」의
    「목록 짜임」(`LAYOUT_ACT`)이 메뉴를 연다. 메뉴는 행 메뉴와 같은
    `details.rowmenu`(`web/rowmenu.js`)다. 고르기는 평범한 폼 하나라 스크립트가 없어도 `/settings/save` 부분 POST 로 저장한다 —
    바로 남기기 표식(`_live`)은 `web/flow.js` 가 낼 때만 싣는다(표식을 폼에 두면 답이 빈 204 라 화면이 그대로다).
    지금 값의 정본은 목록 뿌리 `data-layout` 이라 갱신 뒤에는 flow.js 가 거기서 글과 체크를 맞춘다. locked: 팀이 잠근 칸."""
    import defaults
    import view
    names = dict(defaults.spec("issues.layout").options)
    off = " disabled" if locked else ""
    items = "".join(
        f'<button type="submit" class="mi" role="menuitemradio" name="issues_layout" value="{k}"'
        f' data-name="{ui.esc(names[k])}" aria-checked="{"true" if k == current else "false"}"{off}>'
        f'{ui.icon("check")}<span class="wf-lay-t"><b>{ui.esc(names[k])}</b>'
        f'<small>{ui.esc(LAYOUT_NOTE[k])}</small></span></button>' for k in LAYOUTS)
    said = f"{LAYOUT_BTN} — {names[current]}"
    return (f'<details class="rowmenu wf-lay" data-wf-lay="{ui.esc(LAYOUT_BTN)}"><summary class="wf-lay-sum" data-pc data-pact="{LAYOUT_ACT[3]}" aria-label="{ui.esc(said)}"'
            + ui.tip(said) + f'>{ui.icon("sort")}<span class="wf-lay-name" data-wf-lay-name>{ui.esc(names[current])}</span></summary>'
            f'<div class="rmenu"><form method="post" action="{ui.url("/settings/save")}" role="menu" aria-label="{LAYOUT_BTN}">'
            + ui.hidden("token", token) + items + "</form>"
            + (view.lock_link("issues.layout", "mi") if locked else "") + "</div></details>")


def toolbar(view, q="", asked=False, *, find=True, menu_extra=None, lead="", layout_btn="", foldall=False):
    """이슈 화면 도구줄(이슈 #2344 → #20619) — 짜임 단추 · 거르기 칸 · ⋯ · 「새 이슈」. 목록을 고르는 자리는 제목 줄 탭(`tabs_html`)이고
    여기는 지금 목록을 어떻게 세우고 거를지다. `view` 는 `turn`(작업·내가 할 일·끝남)·`made`(만든 순)·`chains`(사슬). menu_extra: ⋯ 맨 앞에 설 그 보기만의 항목 [(이름, 주소)](`_more_menu`). lead: 거르기 칸 앞에 설 html —
    「내가 할 일」 탭의 「세로 · 가로」(`mine_view.view_toggle`, 이슈 #20152 판 1 작업 6). layout_btn: 맨 앞에 설 짜임 단추 html
    (`layout_button`) — 작업 탭만 싣는다. foldall: 모두 펼치기 단추(`ui.foldall_btn`, 이슈 #20681) — 펼칠 것이 있는 작업·끝남 탭만 ⋯ 왼쪽에 싣는다.

    ⋯ 는 「새 이슈」 바로 왼쪽이다(탭마다 같은 자리). 폰은 ⋯ 와 짜임 단추를 걷고 필터 줄을 접어(`filter_box(fold=)`) 이 줄이 자리를
    안 차지한다(이슈 #20645). 필터 줄은 하단 「검색」 첫 누름과 「이 화면」의 「필터 칸」이 편다. 글이 있거나 「내 요청」이 켜졌으면 편 채로 그린다.
    사슬 보기에는 거르기 칸이 없다 — 사슬 보기는 거르기를 모른다(판단 47).
    `.wf-bar` 로 감싸는 까닭: 칩 줄이 `.top` 바로 뒤에 서면 셸의 서브탭 규칙(`body > .top + .chips`)이 잡는다.

    find=False 면 거르기 칸을 그리지 않는다 — 거르기 스크립트가 안 실리는 쪽(작업 목록을 못 만든 경고 쪽)의 칸은 죽은 칸이다.

    거르기 칸은 공용 칸(`ui.filter_box`, 이슈 #20007 판 3)이다 — 키 층 `f` 가 이 칸으로 오고(판단 49), 이름이 없고
    `data-wd-find` 가 아니어서 `/` 는 그대로 관제소 검색 창이다. 서버로 내는 폼이 아니다(치는 대로 거른다 — 판단 4).
    「본문은 검색 창」 안내는 0건 줄(`ui.filter_zero`)의 단추가 맡는다(판단 26). 화면 엔진(`issuefind.js`)이 읽는 `data-view`·
    `data-jump` 를 꼬리로 단다.

    asked: 「내 요청」 칩(이슈 #20525 판 2)이 켜졌나 — 칸의 필터 메뉴 항목 `asked` 의 상태다."""
    q = (q or "").strip() if view != "chains" else ""
    out = layout_btn + lead
    if view != "chains" and find:
        out += ui.filter_box("번호·제목", "이슈", q=q, keys=("f",),
                             menu=(("필터", (ui.FMenuItem("asked", ASKED_NAME, "", None, bool(asked)),)),),
                             attrs=f'data-view="{ui.esc(view)}" data-jump="{ui.esc(_jump_re())}"', pact=True,
                             fold="open" if q or asked else "closed")
    if foldall:
        out += ui.foldall_btn("rows", attrs=f' data-pc data-pact="{FOLDALL_ACT[3]}"')
    out += _more_menu(view, menu_extra)
    if view != "chains":
        # 「새 이슈」(이슈 #2344 판 3, 판단 22) — 도구줄 오른쪽 테두리 단추. 판은 세 쪽이 도구줄 뒤에 싣는 `newissue.block` 이다.
        # 1180px 아래는 CSS 가 숨긴다 — 폰·좁은 창은 FAB 「새 이슈」(r1 점검 문항 28)
        import newissue          # 늦은 import — newissue 가 issues 를 싣는다
        out += newissue.button()
    # ⋯ 판의 바깥 누름 닫기·화살표(`rowmenu.js`) — 폰은 ⋯ 를 걷어 판이 아래 엄지 자리에 떠 바깥을 눌러
    # 닫혀야 하므로 두 화면 모두 싣는다(이슈 #20111 판 4, 두 번 실려도 `window._rowmenu` 가 한 번만 돈다). 작업 탭이 아닌 쪽은
    # `flow.js` 가 없어 탭 줄 맞춤·← →(`tabrow.js`)을 여기서 싣는다
    return (f'<div class="wf-bar">{out}</div>'
            + (_TOOLS_NOSCRIPT + f"<script>{ui.ROWMENU_JS}</script>" if view in _ACT_VIEWS else "")
            + (f"<script>{ui.TABROW_JS}</script>" if view != "turn" else ""))


# 폰은 ⋯ 를 위에서 감추고 「이 화면」의 「더 보기」가 대신 누른다 — 스크립트가 없으면 칸이 못 누르므로 위에 되살리고 「이 화면」 절을
# 걷는다(파일 머리 `codeview._FILEHEAD_NOSCRIPT` 와 같은 꼴). 제목 줄 탭은 위에 늘 남아 보기 바꾸기 길은 끊기지 않는다.
_TOOLS_NOSCRIPT = ('<noscript><style>@media (max-width:1179px) and (pointer:coarse){'
                   'body:not(.nochrome,.slot) .wf-tools>summary[data-pc]{display:flex}'
                   'body:not(.nochrome,.slot) .wf-bar>.wf-tools[open]>summary[data-pc]+.rmenu{position:absolute;top:100%;bottom:auto;right:0;'
                   'max-height:none}.fabhere{display:none}'
                   # 접힌 필터 줄과 걷은 짜임 단추(이슈 #20645)도 펼 스크립트가 없으니 늘 세운다. 닫기 단추는 할 일이 없어 걷는다
                   'body:not(.nochrome,.slot) .wf-bar>.fbox-line[data-wf-fold]{display:flex}body .wf-bar .fbox>[data-wf-fclose]{display:none!important}'
                   'body:not(.nochrome,.slot) .wf-bar>.wf-lay{position:relative}body:not(.nochrome,.slot) .wf-bar>.wf-lay>summary[data-pc]{display:flex}'
                   'body .wf-bar>.wf-tools:has(>summary[data-pc]){position:static;margin-left:auto}'
                   'body .wf-tools .rmenu>a[data-in-acts]{display:flex}'
                   '}</style></noscript>')


def view_acts(view, q="", asked=False, *, tab="work", tools=True):
    """이슈 화면의 「이 화면」 칸(`ui.page(acts=…)`, 이슈 #20111 판 4 결정 48 → #20619) — 작업·만든 순·맡길 거리·필터 칸·목록 짜임(작업 탭만)·모두 펼치기(작업·끝남 탭)·더 보기. 작업·만든 순
    주소는 거르기 글 `q` 와 켜진 「내 요청」 칩을 싣고, 「더 보기」는 도구줄 ⋯(`data-pact`)를 대신 누른다. 지금 보기는
    `ui.page(act_on=view)` 로 켜진 칸이 된다. 끝 칸 「보는 저장소」는 폰 머리 이름표를 대신
    누른다(`ui.SCOPE_ACT`, 이슈 #20179 판 4 판단 58). tools=False 면 필터 칸과 짜임 단추가 없는 쪽(목록을 못 만든 경고 쪽)이라 그 칸들을 뺀다."""
    q = (q or "").strip()
    lead = (ONELINE_ACT,) if tab == mine.TAB else ()        # 「내가 할 일」 탭은 한 줄 담기가 맨 앞(이슈 #20152 판 2)
    cells = (("turn", "작업", _with_q(TURN_HREF, q, asked)), (MADE_TAB, MADE_NAME, _with_q(MADE_HREF, q, asked)),
             ("delegate", "맡길 거리", "/delegate"))
    if ui.nav_cell_views("/issues"):      # 하단 「이슈」 칸이 보기를 싣는 콘솔은 작업·만든 순을 또 세우지 않는다(이슈 #20679)
        cells = cells[2:]
    return (lead + tuple((key, name, VIEW_ICONS[key], href) for key, name, href in cells)
            + ((ui.FIND_ACT,) if tools else ()) + ((LAYOUT_ACT,) if tools and view == "turn" and tab == "work" else ())
            + ((FOLDALL_ACT,) if tools and view == "turn" and tab != mine.TAB else ())
            + (MORE_ACT, ui.SCOPE_ACT))


def view_on(view, acts):
    """`ui.page(act_on=…)` 의 값 — 지금 보기 칸이 `acts` 에서 빠졌으면(`view_acts`) 켤 칸이 없다."""
    return view if any(a[0] == view for a in acts) else ""


def _pill(b, text):
    """구획 색 알약(`_BUCKET_TONE`)."""
    return f'<span class="pill {_BUCKET_TONE[b]}">{ui.esc(text)}</span>'


def _confirm(text):
    return ' onsubmit="return confirm(' + ui.esc(json.dumps(text, ensure_ascii=False)) + ')"' if text else ""


def _branch(row, rid):
    req = row.get("req") or {}
    return req.get("branch") if req.get("id") == rid and req.get("branch") else f"요청 #{rid}"


def _ask_iid(row):
    """답할 결정을 품은 이슈 — 밀어 두지 않은 결정이 있는 이슈(`ask_iid`)가 먼저고, 밀어 둔 것뿐이면 행 동작이 가리키는 이슈다. 없으면 None."""
    a = row.get("action") or {}
    return row.get("ask_iid") or ((a.get("dec_iid") or a.get("iid")) if a.get("kind") == "answer" else None)


def _approve_ask(row, rid):
    return f"{_branch(row, rid)} 을 큐에 올린다. 승인하면 워커가 순서대로 민다. 승인할까?"


def _retry_ask(row, rid):
    return f"{_branch(row, rid)} 을 큐에 다시 올린다. 이미 다른 요청으로 머지됐다면 빈 머지 커밋이 생긴다 — 재시도할까?"


def _cost(row):
    """꼬리 끝 비용 칸 — 「3회차 · 합 $80.7 · 합 5시간」(이슈 #20485 5-1). 회차가 하나면 회차 수도 「합」도 없다. 풀이(`cost_tip`)는
    합이 어떤 회차를 빼고 셌는지 말한다. 출력 칸(`_out_cell`)이 선 행은 시간을 뺀다 — 그 칸이 말한다."""
    n = int(row.get("rounds") or 1)
    txt = " · ".join(p for p in ((f"{n}회차" if n > 1 else ""), row.get("cost") or "", "" if row.get("tk") else row.get("run") or "") if p)
    tip = f' title="{ui.esc(row["cost_tip"])}"' if row.get("cost_tip") else ""
    return f'<span class="wf-cost"{tip}>{ui.esc(txt)}</span>' if txt else ""


def _epoch(now):
    return (now or dt.datetime.now()).timestamp()


def _out_cell(row, now):
    """진행 중 행의 출력 칸(`pulse_view.cell`, 이슈 #20699) — 값은 `outpulse.attach` 가 단 `row["tk"]` 다. 없는 행은 빈 글."""
    return pulse_view.cell(row["tk"], _epoch(now)) if row.get("tk") else ""


def swipe_go_attrs(iid, talk_href=""):
    """도는 이슈 행의 밀어 가기 표식(이슈 #2376) — 폰에서 왼쪽 밀기는 대화 탭, 오른쪽은 정보 탭(`web/swipe.js` 「밀어 가기」가
    띠 글과 함께 읽는다). 「이슈」 진행 중 행이 쓴다. talk_href 는 그 회차 자리(`#s-<bg8>`)까지
    든 대화 주소 — 비면 그 이슈 대화 면이다."""
    talk = talk_href or f"/issues/{int(iid)}/talk"
    return (f' data-swipe-go data-swipe-l="talk" data-swipe-r="info"'
            f' data-go-talk="{ui.esc(ui.addr(talk))}" data-go-info="{ui.esc(ui.addr(f"/issues/{int(iid)}"))}{_info_mark()}"')


# 꼬리 앞 낱말 색(#2280 판단 87) — 구획 → 낱말 색 클래스(`.nw-k` + `.st-*`)
_TAIL_TONE = {"me": "warn", "run": "ok", "lim": "mute", "resv": "acc", "done": "ok", "wait": "mute"}


def tail_tone(row):
    """꼬리 앞 낱말의 색 — 판정은 다시 하지 않고 흐름 행이 이미 낸 값만 읽는다. 「답하기」 행의 열린 결정이 모두 밀어 둔
    것(`deferred`)이면 흐린 색, 그 밖은 구획 색. 실패는 앞 낱말이 아니라 「실패」 낱말 자체가 칠해진다(`tail`)."""
    if row["bucket"] == "me" and row.get("deferred"):
        return "mute"
    if row.get("pending"):                 # 세션 목록 첫 수집 중 — 「세션 상태 받는 중」은 아직 모르는 값이다(판단 30)
        return "mute"
    return _TAIL_TONE[row["bucket"]]


def word_rest(row, word):
    """구획 낱말을 앞에 세우는 줄(옛 「지금」 화면의 고정 행이 썼다)의 (낱말, 나머지 글) — 흐름 상태 글에서 겹치는 앞 낱말을 한 번만
    낸다. 예약 행은 「예약 12-13」이 곧 낱말이고, 사슬 판정이 낸 내 차례 행(「띄울 차례 · …」)은 글을 자르지 않는다(이슈 #20018)."""
    status = row.get("status") or ""
    if row.get("turn") and row["bucket"] == "resv":
        head, _sep, rest = status.partition(" · ")
        return head, rest
    if row.get("round_said"):                          # 「띄울 차례 · 4회차 끝남 · …」 — 어느 구획이든 낱말은 띄울 차례다
        head, _sep, rest = status.partition(" · ")
        return head, rest
    if status.startswith("보류 · "):                  # 「보류 · 12-09 예약 멈춤」 — 대기 묶음이어도 낱말은 보류다
        return "보류", status[5:]
    if status == word or status.startswith(word + " · "):
        return word, status[len(word) + 3:]          # 「대기 · 대기」 막기
    return word, status


def _failed(row):
    """흐름이 이미 낸 실패 신호 — 열린 실패 요청(`fail_rid`) 또는 고리 가운데 ✕(`center == "f"`). 새 판정이 아니다."""
    return bool(row.get("fail_rid")) or row.get("center") == "f"


def tail(row):
    """까닭과 덧말을 「 · 」로 이은 한 줄 html(이슈 #20145 r2 7절) — 닫힌 때 글까지 옛 꼴 그대로 잇는다. 판 머리(`.wf-dm`)는 값 표로 바뀌어(이슈 #20284
    S4) 화면에서는 더 쓰지 않고, 시험이 `_why_notes` 그리기(받은 요청·다시 챙길 날·이스케이프)를 이 한 줄로 잰다."""
    return " · ".join(h for _k, h, _t in _why_notes(row, keep_closed=True))


def tail_text(row):
    """꼬리의 글만(올림 글) — `row_tail` 과 같은 차례(안 본 리포트 표지가 있으면 그 낱말이 맨 앞)."""
    return " · ".join(x for x in (UNSEEN_WORD if row.get("unseen") else "", row.get("why") or "", *(row.get("note") or ()))
                      if x)


def _drop_closed(why, notes, ct):
    """(까닭, 덧말) — 닫힌 때 글(`closed_text`, 「닫힘 n시간 전」)을 뺀 것(이슈 #20284 S5, 고친 사실 5). 닫힌 done 행은 까닭 자체가 그 글이고
    (`issuestage` 앞 낱말에 코드 근거가 붙으면 「<근거> · <닫힌 때>」), 내보내기 중인 닫힌 행은 까닭 끝에 붙는다 — 어느 쪽이든 늘 뺀다."""
    if not ct:
        return why, notes
    why = "" if why == ct else (why[:-len(ct) - 3] if why.endswith(" · " + ct) else why)
    return why, [n for n in notes if n != ct]


def _why_notes(row, *, keep_closed=False):
    """까닭 값 하나와 덧말 값들 — [(열쇠, html, 글)…](이슈 #20145 r2 7절 — 판정은 `flow.rows`(`issuestage.lead`·`finish`)가 했고 여기는
    그리기만 한다). 받은 요청(`recv`)의 보낸 사람(`.wf-who`)은 폰에서 숨는다(이슈 #20110 판단 48). 다시 챙길 날(이슈 #20147 판단 7·19) —
    까닭이 챙길 차례뿐인 행(`rc_only`)은 「챙길 차례 n일 지남」(호박) · 기다리는 것(`.rc-n`) · 며칠째가 까닭 값 안의 html 이고, 다른 까닭
    뒤의 「챙길 차례 …」(`recheck.tail_suffix`)는 덧말 맨 뒤 값이다. 닫힌 때 글은 빼고(S5, `keep_closed=True` 는 `tail` 만) — 행 꼬리(`_values`)와
    값 표(`value_table`)가 이 한 곳을 함께 쓴다."""
    import flow
    import recheck
    why, notes = row.get("why") or "", [n for n in (row.get("note") or ()) if n]
    rc = row.get("rc")
    rc_only = bool(rc and row.get("rc_only"))
    if rc_only:
        notes = notes[1:]                                # 첫 덧말은 챙길 차례 글 자체라 까닭 값이 대신 말한다 — 닫힌 때 빼기 전에 뗀다
    if not keep_closed:
        why, notes = _drop_closed(why, notes, row.get("closed_text") or "")
    out = []
    if rc_only:
        if rc["note"]:
            mid = f' · <span class="rc-n">{ui.esc(rc["note"])}</span> · {rc["days"]}일째'
            mid_t = f' · {rc["note"]} · {rc["days"]}일째'
        else:
            mid = mid_t = f' · 기다린 지 {rc["days"]}일'
        out.append(("why", f'<span class="nw-k st-warn">{ui.esc(why)}</span>{mid}', why + mid_t))
        return out + [("note", ui.esc(n), n) for n in notes]
    rc_tail = recheck.tail_suffix(rc) if rc else ""
    late_note = None
    if rc_tail in notes:
        late, _sep, what = rc_tail.partition(" · ")
        notes.remove(rc_tail)
        late_note = ("note", f'<span class="nw-k st-warn">{ui.esc(late)}</span> · {ui.esc(what)}', rc_tail)
    tone = issuestage.MARKS["me"][2] if own_ask(row) and row.get("lead") != "bad" else lead_tone(row)     # 답할 결정은 막힘 행에서도 내 차례 색
    head = flow.RECV_WORD + " · "
    if row.get("recv") and why.startswith(head):
        out.append(("why", f'<span class="nw-k st-{tone}">{flow.RECV_WORD}</span><span class="wf-who"> · {ui.esc(why[len(head):])}</span>',
                    why))
    elif why:
        # 한도 행의 까닭(「00:00 깨움」·「계정 한도 · 00:00 풀림」)은 14px 굵게 맨 앞(이슈 #20290 시안 판단 21) — `.wf-lim`
        lim = " wf-lim" if row.get("lim") else ""
        out.append(("why", f'<span class="nw-k st-{tone}{lim}">{ui.esc(why)}</span>', why))
    out += [("note", ui.esc(n), n) for n in notes]
    return out + ([late_note] if late_note else [])


def own_ask(row):
    """막힌 행이 제 열린 결정을 졌나(이슈 #20657) — 사람이 답할 것이라 막힘 칸에서도 접지 않고, 꼬리 맨 앞이 그 까닭이다."""
    return bool(row.get("blocked")) and row.get("ask_iid") is not None


def _values(row):
    """꼬리 값 [(열쇠, html, 글)…] — 차례는 (대기 행) 사람 몫 · N일째 › 까닭 › 일 아직 › 막는 것 › 안 본 리포트 › 덧말 › 처음 이슈 › 남겨 둠 › 일 끝남 › 닫힌 때(이슈 #20284
    S1·S3·S5, #20421). 까닭이 없으면 일 아직·막는 것이 맨 앞이다. 일 조각은 `workspan.row_parts`, 닫힌 때는 다 끝난 행(`fully_done`)에만 선다."""
    w = row.get("work")
    parts = workspan.row_parts(w, row["iid"]) if w and row.get("iid") is not None else None
    vals = _why_notes(row)
    why, rest = [v for v in vals if v[0] == "why"], [v for v in vals if v[0] != "why"]
    out = []
    if row.get("bucket") == "wait" and not row.get("blocked") and row.get("iid") is not None:
        # 「사람 몫 · N일째」는 대기 칸 차례 자체라 꼬리 맨 앞에 선다 — 까닭(「제목은 …」 표지 등)·덧말·사슬 조각 뒤면 폰 한 줄 꼬리에서
        # 넘침에 가려진다(이슈 #20421 독립 확인 1회차, #2007·#2008)
        if row.get("dg") == "tidy":
            out.append(("human", HUMAN_WORD, HUMAN_WORD))
        if row.get("age") is not None:
            t = age_word(row["age"])
            out.append(("age", ui.esc(t), t))
    first = list(why) if own_ask(row) else []       # 막힌 행 자신의 결정은 막는 이슈보다 앞이다 — 폰 한 줄 꼬리에서 잘리지 않게
    out += (first + _cause_value(row) + ([] if row.get("lost") else _pc_value(row)) + ([] if first else list(why))
            + (_pc_value(row) if row.get("lost") else []))
    # 형편을 아는 막힌 행은 첫 값(「막는 이슈 #N …」)이 이미 막는 것을 말한다 — 「일 아직」·「막는 것 #N」은 형편을 모를 때만
    if parts and parts["wait"] and not row.get("cause"):
        out.append(("wait", WAIT_WORD, WAIT_WORD))
        if parts["block"]:
            t = f"{BLOCKED_BY} {parts['block']}"
            out.append(("block", ui.esc(t), t))
    if row.get("unseen"):
        out.append(("unseen", unseen_mark(row), UNSEEN_WORD))
    out += rest
    holds = row.get("holds") or ()
    if holds:
        t = HOLDS_WORD + "".join(f" #{int(n)}" for n in holds[:2]) + (f" 외 {len(holds) - 2}" if len(holds) > 2 else "")
        out.append(("holds", t, t))
    if parts:
        # 이 행을 기다리는 이슈가 처음 이슈면 한 번만 말한다 — 값으로든(`holds`) 바로 밑 줄로든(`under`)
        if parts["first"] is not None and parts["first"] not in {*holds, *(u["iid"] for u in row.get("under") or ())}:
            t = f"{FIRST_WORD} #{int(parts['first'])}"
            out.append(("first", t, t))
        if parts["left_n"] or parts["left_mark"]:
            t = f"남겨 둠 {parts['left_n']}건" if parts["left_n"] else "남겨 둠"
            out.append(("left", t, t))
        if parts["end"]:
            out.append(("end", ui.esc(parts["end"]), parts["end"]))
    ct = row.get("closed_text") or ""
    if row.get("blocked"):
        ct = _closed_day(row)                  # 막힌 행은 「닫힘 MM-DD」 — 며칠째 막혔나가 읽힌다(이슈 #20361)
        if ct:
            out.append(("closed", ui.esc(ct), ct))
    elif ct and fully_done(row):
        out.append(("closed", ui.esc(ct), ct))
    return out


def _pc_value(row):
    """앞의 띄우기가 됐는지 모르면 그 말(`flow.attach_launch`), 아니면 세션이 있는 다른 PC(이슈 #20676) — 닿으면 이름 표지, 안 닿으면 「모름 · w1 이 3분째 닿지 않는다 · 마지막 값」(까닭이 「모름」이면 그 낱말은
    빼고). 이 PC 의 세션이면 []."""
    if row.get("launch_unsure"):
        t = row["launch_shut"]
        return [("pc", ui.esc(t), t)]
    pc = row.get("pc")
    if not pc:
        return []
    if not row.get("lost"):
        return [("pc", f'<span class="pc-n" title="{ui.esc(pc)}">{ui.esc(pc)}</span>', pc)]
    t = row["pc_note"] if row.get("why") == pcmark.UNKNOWN else f'{pcmark.UNKNOWN} · {row["pc_note"]}'
    return [("pc", f'<span title="{ui.esc(t)}">{ui.esc(t)}</span>', t)]


def _closed_day(row):
    """막힌 행의 닫힌 날 「닫힘 MM-DD」 — `done_at` 앞 10자의 월·일. 못 읽으면 빈 글."""
    m = re.match(r"\d{4}-(\d{2})-(\d{2})", row.get("done_at") or "")
    return f"닫힘 {m.group(1)}-{m.group(2)}" if m else ""


WAIT_WORD = "일 아직"                  # 꼬리 「일 아직」 값(GLOSSARY, 이슈 #20284 S1 — 굵기는 CSS `.wf-v[data-v=wait]`)
HOLDS_WORD = "기다리는 이슈"           # 막는 쪽 행의 꼬리 「기다리는 이슈 #N」 — 이 이슈가 끝나야 끝나는 막힌 이슈(`_place` 가 단 `holds`)
CAUSE_WORD = "막는 이슈"
FIRST_WORD, BLOCKED_BY = "처음 이슈", "막는 것"      # 꼬리 「처음 이슈 #N」·「막는 것 #N」과 하위 줄의 관계 낱말(`REL_WORD`)
HANDOFF_WORD = "인계로 닫힘"           # 인계로 막힌 행 꼬리 「받은 이슈 모름 · 인계로 닫힘」(이슈 #20361)


def _cause_value(row):
    """막힌 행의 첫 꼬리 값 — 「막는 이슈 #N <b>형편</b> 외 n <제목>」(`cause`, 이슈 #20361 6절). 번호는 글이다 — 행 본문이 링크
    하나라 안에 링크를 두지 않는다. 형편 낱말 색은 형편 차례(`data-rank`)를 CSS 가 읽는다(시안 `tone` — 문제 빨강 · 내 차례·멈춤 호박 · 막힘 본문색 ·
    기다림·진행 중·안 띄움 흐림). 인계로 막힌 행(`cause["id"]` 없음)은 「받은 이슈 모름 · 인계로 닫힘」(본문색, 차례 없음). 재료가 없으면 빈 목록.
    막는 이슈 바로 밑에 선 줄(`beneath`)은 위 행이 그 이슈라 되풀이하지 않고, 막는 이슈가 더 있으면 「막는 이슈 외 n」만 단다."""
    c = row.get("cause")
    if not row.get("blocked") or not c:
        return []
    if c.get("id") is None:
        return [("cause", f'<b class="k">{ui.esc(c["word"])}</b> · {HANDOFF_WORD}', f'{c["word"]} · {HANDOFF_WORD}')]
    more = f' 외 {int(c["n"]) - 1}' if int(c.get("n") or 1) > 1 else ""
    if row.get("beneath"):
        return [("cause", CAUSE_WORD + more, CAUSE_WORD + more)] if more else []
    rank = f' data-rank="{int(c["rank"])}"' if c.get("rank") is not None else ""
    num, title = f'#{int(c["id"])}', c.get("title") or ""
    return [("cause", f'{CAUSE_WORD} <b class="n">{num}</b> <b class="k"{rank}>{ui.esc(c["word"])}</b>{more}'
             + (f' <span class="bt">{ui.esc(title)}</span>' if title else ""),
             f'{CAUSE_WORD} {num} {c["word"]}{more} {title}'.rstrip())]


def tail_values(row):
    """꼬리 값 차례 목록 [(`data-v` 열쇠, 값 html)…](이슈 #20284) — 열쇠는 why·cause·wait·block·unseen·note(덧말마다)·holds·first·left·end·human·age(대기 행만, 이슈 #20421)·closed."""
    return [(k, h) for k, h, _t in _values(row)]


def st_title(row):
    """꼬리 칸 `title` — 꼬리 값 차례 그대로의 글 뒤에 줄을 바꿔 막는 것·남겨 둔 것 번호 전부(판단 57)."""
    w = row.get("work")
    more = workspan.list_title(w, row["iid"]) if w and row.get("iid") is not None else ""
    head = " · ".join(t for _k, _h, t in _values(row))
    return "\n".join(x for x in (head, more) if x)


# 안 본 리포트 표지(이슈 #20145 1회차 판단 17·43) — 행 iid 나 사슬 구성원의 최신 리포트를 안 봤으면(`_attach_unseen` 이 단
# `row["unseen"]`, 할 일과 같은 24시간 창) 꼬리 맨 앞에 선다. 색은 강조색이다(1회차 토큰 계획). `data-unseen` 은 안 본 이슈
# 번호(공백 구분, 오름차순) — 판의 「봤음」이 이 번호로 보낸다(작업 7). 목록 30초 갱신이 서버에서 다시 그려 갈아 끼운다
UNSEEN_WORD = "안 본 리포트"


def unseen_mark(row):
    """꼬리 맨 앞 표지 html — 안 본 것이 없으면 빈 글."""
    ids = row.get("unseen") or ()
    if not ids:
        return ""
    return (f'<span class="wf-unseen" data-unseen="{" ".join(str(int(i)) for i in ids)}">'
            f'{ui.icon("description")}{UNSEEN_WORD}</span>')


_AGE = re.compile(r"^닫힘 (\d+(?:일|시간|분))(?: .+)? 전$")     # 끝남 행 나이 — 폰은 「1일 전」(시안 `ageShort`)


def _phone(row, k, text):
    """꼬리 값의 폰 몫 `(폰 html 또는 None, 폰에서 뺄까)`(이슈 #20361 판단 9) — None 이면 데스크톱과 같은 글. 뺄 값: 처음 이슈·일 끝남·까닭
    「일하는 중」(표지 「진행 중」이 같은 말)·「뜨면 먼저」·「안 닫힘」, 막는 이슈 형편을 아는 막힌 행의 「일 아직」·「막는 것」(그 형편이 이미
    첫 값이다). 시험 줄의 글은 `line_words["phone"]` 이다(이슈 #2669). 배치 게이트의 자리 기다림은 저장소 이름과 게이트 이름을 뗀다 — 폰 한 줄에서 기다리는 까닭이 잘린다(이슈 #20631). 빠진 값은
    시트 값 표에 다 있다."""
    if k in ("first", "end"):
        return None, True
    if k in ("wait", "block"):
        shaped = bool(row.get("blocked") and row.get("cause"))        # 형편(첫 값)이 있으면 그 값이 막는 것을 말한다
        return None, shaped or (k == "wait" and not row.get("blocked"))
    if k == "why":
        line = row.get("line_words")
        if line and text == line["text"]:           # 시험 줄의 폰 글(이슈 #2669)
            return f'<span class="nw-k st-{lead_tone(row)}">{ui.esc(line["phone"])}</span>', False
        w = pcwait.gate_words(text)
        return (f'<span class="nw-k st-{lead_tone(row)}">{ui.esc(w)}</span>' if w else None), text == issuestage.WORKING
    if k == "pc" and row.get("lost"):          # 폰 한 줄에는 전체 글이 안 선다 — 어느 PC 가 얼마나 안 닿았나만
        return ("" if row.get("why") == pcmark.UNKNOWN else f"{pcmark.UNKNOWN} · ") + ui.esc(row["pc_short"]), False
    if k == "note":
        return None, text.startswith("뜨면 먼저") or text == issuestage.NOT_CLOSED
    if k == "closed":
        m = _AGE.match(text)
        return (f"{m.group(1)} 전" if m else None), False
    if k == "cause" and (row.get("cause") or {}).get("id") is None:
        return f'<b class="k">{ui.esc(row["cause"]["word"])}</b>', False
    return None, False


def _echoes(k, text, parent):
    """값이 바로 위 상위 줄의 번호만 되풀이하나 — 「처음 이슈 #N」·「기다리는 이슈 #N」·「막는 것 #N」에서 N 이 그 상위 하나뿐일 때. 번호가 더 있으면
    새 사실이 있는 값이다."""
    word = {"first": FIRST_WORD, "holds": HOLDS_WORD, "block": BLOCKED_BY}.get(k)
    return bool(word) and text == f"{word} #{int(parent)}"


def _cells(row, skip=None):
    """꼬리 값 칸 목록 `[{"k", "vf", "vm", "xm", "xf"}]` — 데스크톱 글 `vf`, 폰 글 `vm`(None 이면 같은 글), 폰에서 뺄까 `xm`, 데스크톱에서 뺄까
    `xf`. 차례는 정리 칸 글(`repo_note`) › 값(`_values`)이고, 모델 값(`xf`)은 폰 첫 보이는
    값 바로 뒤다(판단 17). skip: 하위 줄이면 상위 이슈 번호 — 그 번호만 되풀이하는 값은 뺀다(`_echoes`)."""
    cells = []
    for k, h, t in _values(row):
        if skip is not None and _echoes(k, t, skip):
            continue
        vm, xm = _phone(row, k, t)
        cells.append({"k": k, "vf": h, "vm": vm, "xm": xm, "xf": False})
    if row.get("repo_note"):
        # 대기 행의 「사람 몫 · N일째」(차례 자체) 뒤에 선다 — 앞이면 폰 한 줄 꼬리에서 그 둘이 가려진다(이슈 #20421). 그 밖은 맨 앞
        at = next((i for i, c in enumerate(cells) if c["k"] not in ("human", "age")), len(cells))
        cells.insert(at, {"k": "repo", "vf": row["repo_note"], "vm": None, "xm": False, "xf": False})
    md = row.get("model")
    if md and not row.get("model_dflt") and not row.get("lost"):          # 폰에서 모델 뒤 값은 숨는다 — 닿지 않는 PC 의 글이 먼저다
        at = next((i + 1 for i, c in enumerate(cells) if not c["xm"]), 0)
        cells.insert(at, {"k": "model", "vf": "", "vm": f"<b>{ui.esc(model_text(md))}</b>", "xm": False, "xf": True})
    return cells


def model_text(md):
    """모델 칸 글 「Opus high」 — 제품 낱말 `talkacts.label`(대화 모델 시트와 같다). effort 가 없으면 「Opus」다(「Opus -」를 안 쓴다).
    `talkacts` 는 `sessionchat` 을 실어 늦게 import 한다."""
    import talkacts
    return talkacts.label(md["m"], md.get("e") or "")


def model_cell(row):
    """데스크톱 모델 열(`span.wf-md`, 행 오른쪽 끝) — 기본이면 `d`(흐림). 모델을 모르면 빈 칸(열 자리를 지킨다)."""
    md = row.get("model")
    if not md:
        return '<span class="wf-md"></span>'
    w = model_text(md)
    tip = f"이 이슈에 맞춘 값 — 띄우면 {w}" if md.get("src") == "preset" else f"마지막 회차 {w}"
    return f'<span class="wf-md{" d" if row.get("model_dflt") else ""}" title="{ui.esc(tip)}">{ui.esc(w)}</span>'


def row_tail(row, skip=None):
    """행 꼬리 html — 값마다 `<span class="wf-v{ xm}{ xf}{ m1}" data-v="<열쇠>">` 를 붙여 늘어놓는다. 값 사이 가운뎃점은 글이 아니라 CSS
    `::before` 다(이슈 #20361 판단 8 — 줄을 바꿔도 점이 줄 끝에 안 남는다). 폰 글이 다른 값은 안에 `span.vf`(데스크톱)·`span.vm`(폰) 둘,
    `xm` 은 폰에서 빼는 값, `xf` 는 데스크톱에서 빼는 폰 모델 값, `m1` 은 폰 첫 보이는 값. 맨 앞은 좁은 꼴의 표지 둘째 자리(`.wf-mk2`, 좁은
    꼴은 `.wf-ic` 를 숨기고 데스크톱은 이것을 숨긴다) — 값이 없어도 표지는 서고, 빈 표지면 없다. 정리 칸 글(`repo_note` — 「제목은 X」·「제안 X ·
    까닭」, 이슈 #20179 판 5, 값 열쇠 `repo`)도 값 span
    에 싼다. 값 표에 없는 글이라 `tail_values` 에는 안 든다. skip: 하위 줄이 딸린 상위 이슈 번호(`_cells`)."""
    mk = lead_mark(row)
    cells = _cells(row, skip)
    m1 = next((i for i, c in enumerate(cells) if not c["xm"]), -1)
    vals = []
    for i, c in enumerate(cells):
        cls = "wf-v" + (" xm" if c["xm"] else "") + (" xf" if c["xf"] else "") + (" m1" if i == m1 else "")
        if c["vm"] is not None and c["vf"]:
            inner = f'<span class="vf">{c["vf"]}</span><span class="vm">{c["vm"]}</span>'
        else:
            inner = c["vf"] or c["vm"] or ""
        vals.append(f'<span class="{cls}" data-v="{c["k"]}">{inner}</span>')
    return (f'<span class="wf-mk2">{mk}</span>' if mk else "") + "".join(vals)


# ── 값 표(이슈 #20284 S4) ─────────────────────────────────────────────────────
# 길게 누른 시트(`_sheet` 덧줄 맨 앞)와 데스크톱 판 머리(제목 다음)에 행의 값을 한 줄에 하나씩, 줄 제한 없이 적는다. 차례는 단계 · 지금 ·
# 그다음 꼬리와 같은 차례(점검 A-13). 행 안에는 링크를 두지 않지만 시트·판 안은 되므로 번호는 그 이슈로 가는 링크다. 판정은 다시 하지 않는다.

VT_NAMES = (("stage", "단계"), ("now", "지금"), ("pc", "PC"), ("out", "출력 토큰"), ("outlast", "마지막 응답"), ("acct", "계정"), ("halt", "멈춘 때"), ("wake", "깨울 때"), ("autowake", "자동 깨우기"),
            ("block", "막는 것"), ("report", "리포트"), ("merge", "머지"), ("first", "처음 이슈"),
            ("left", "남겨 둔 것"), ("closed", "닫힌 때"), ("model", "모델"), ("repo", "저장소"), ("note", "덧말"))
BLOCK_GLOSS = "이것들이 닫혀야 일이 끝난다"
_QUEUE = re.compile(r"큐 \d+")         # 까닭 안의 머지 큐 번호(고친 사실 4 — 「머지 차례 · 큐 N」, 「<저장소> 큐 N 차례 기다림」)


def _issue_link(n):
    return f'<a href="{ui.esc(ui.addr(f"/issues/{int(n)}"))}">#{int(n)}</a>'


def _gloss(text):
    return f' <span class="wf-vn">{ui.esc(text)}</span>'


def cut_queue(why):
    """(큐 마디, 그것을 뺀 까닭) — 「머지 차례 · 큐 2630」은 마디째 떼고, 「관제소 큐 12 차례 기다림」은 그 낱말만 뗀다. 큐가 없으면 ('', why)."""
    m = _QUEUE.search(why or "")
    if not m:
        return "", why or ""
    q = m.group(0)
    segs = [" ".join(x.replace(q, "").split()) for x in why.split(" · ")]
    return q, " · ".join(x for x in segs if x)


WAKE_MODE = {"any": "켜짐", "after_switch": "자동 전환 뒤에만", "off": "꺼짐"}     # `launch.limit_wake` 선택지의 판 글


def _lim_values(lim):
    """한도 행의 값 표 줄(이슈 #20290 시안 판단 32) — 계정 · 멈춘 때(흐른 시간) · 깨울 때 · 자동 깨우기(켜짐 · 오늘 n번 깨움). 판정은
    세션 목록이 했고(`flow._lim_cell`) 여기는 글만 잇는다. 한도 행이 아니면 빈 dict."""
    if not lim:
        return {}
    if lim.get("owner") == "console":
        wake = lim.get("head") or lim.get("tail") or ""
    else:                                   # 사람 몫 — 관제소가 안 깨운다. 아는 풀림은 꼬리가 말한다(「계정 한도 · 00:00 풀림」)
        wake = "관제소가 깨우지 않는다"
    mode = WAKE_MODE.get(lim.get("mode") or "", "")
    auto = " · ".join(x for x in (mode, f"오늘 {int(lim.get('tries') or 0)}번 깨움" if mode and mode != "꺼짐" else "") if x)
    return {k: ui.esc(v) for k, v in (("acct", lim.get("acct") or ""), ("halt", lim.get("halt") or ""), ("wake", wake),
                                       ("autowake", auto)) if v}


def lim_head(rows):
    """「계정 한도」 구획 머리 꼬리(매트릭스 「구획 머리」 표) — 한도 행은 깨울 때가 하나라(활성 계정 하나의 성질, M1) 그 머리를 한 번
    말하고, 로그인 끊김 행이 섞이면 「· 로그인 끊김 k개는 계정이 바뀌면」을 붙인다. 행마다 머리가 갈리면(판정 사이 스냅숏이 바뀐 때)
    가장 많은 머리, 같으면 앞 행의 것이다. 로그인 끊김 행뿐이면 그 머리(「계정이 바뀌면 관제소가 깨운다」)."""
    cases = [r["lim"] for r in rows if r.get("bucket") == "lim" and r.get("lim")]
    limits = [c.get("head") or "" for c in cases if c.get("why") != "login"]
    logins = [c for c in cases if c.get("why") == "login"]
    if limits:
        head = max(limits, key=limits.count)
        waiting = [c for c in logins if not c.get("soon")]          # 이미 바뀌어 곧 깨울 로그인 끊김은 한도 행과 같은 때다
        return head + (f" · 로그인 끊김 {len(waiting)}개는 계정이 바뀌면" if waiting else "")
    heads = [c.get("head") or "" for c in logins]
    return max(heads, key=heads.count) if heads else ""


def _lim_head_html(rows):
    """구획 머리 꼬리 html — 깨울 때(첫 「 · 」 앞)는 굵게 늘, 덧말(「모든 계정 한도 · edge01 이 먼저 풀린다」)은 폰에서 숨는다(시안 나3)."""
    head = lim_head(rows)
    if not head:
        return ""
    when, sep, rest = head.partition(" · ")
    return (f'<span class="wf-gw">{ui.esc(when)}</span>'
            + (f'<span class="wf-gx">{ui.esc(sep + rest)}</span>' if rest else ""))


def value_table(row, *, names=False, now=None):
    """값 표 html — `<dl class="wf-vt">` 안 `<div data-vt="<열쇠>"><dt>이름</dt><dd>값</dd></div>` 줄(`VT_NAMES` 차례), 빈 줄은 안 그린다.
    줄이 하나도 없으면 ''. 「지금」 줄과 덧말의 이슈 참조는 판 머리가 하던 대로 회차가 아는 번호만 링크한다(`ui.link_refs`).

    시각 글(닫힌 때·까닭)은 흐름 행이 이미 지었고, 「마지막 응답」만 now 로 짓는다. names: 「전체」 목록이면 「저장소」 줄(`repo_cell` 과 같은 이름)."""
    w, iid = row.get("work"), row.get("iid")
    parts = workspan.row_parts(w, iid) if w and iid is not None else None
    first = workspan.brief_first(w) if parts else None
    q, rest = cut_queue(row.get("why") or "")
    vals = _why_notes(dict(row, why=rest))
    known = (row.get("turn") or {}).get("ids") or ()
    got = {}
    stg = row.get("stage")
    blocked = bool(row.get("blocked"))
    if stg or blocked:
        # 막힌 행은 행의 단계 열(`stage_col`)처럼 「막힘」이다 — 같은 행이 한 곳에서 「닫힘」, 다른 곳에서 「막힘」이면 안 된다(이슈 #20361)
        wait = bool(row.get("work_wait"))
        bar = "" if blocked or wait or (stg["d"] < 0 and stg["c"] < 0) else stage_bar(stg)
        tip = workspan.PILL_CLOSED_PENDING if wait else (stg or {}).get("tip") or ""
        word = BLOCK_WORD if blocked else WAIT_STAGE if wait else stg["w"]
        got["stage"] = (f'{bar}<b>{ui.esc(word)}</b>' + (f'<span class="wf-vn">{ui.esc(tip)}</span>' if tip else ""))
    why = next((h for k, h, _t in vals if k == "why"), "") if row.get("lead") != "lost" else ""      # 표지의 이름과 같은 낱말이다
    mk = lead_mark(row, named=False)
    head = f"{mk}{ui.esc(mark_name(row))}" if mk else ""
    got["now"] = ui.link_refs(" · ".join(x for x in (head, why) if x), known)
    if row.get("line_words"):       # 행에는 안 넣는다 — 행을 누르면 이슈로 간다(이슈 #2669)
        to = f'<a href="{ui.esc(ui.addr("/merge#line-%d" % row["line_words"]["iid"]))}">줄에서 보기</a>'
        got["now"] = " · ".join(x for x in (got["now"], to) if x)
    got["pc"] = next((ui.esc(t) for _k, _h, t in _pc_value(row)), "")
    if row.get("tk"):
        got.update(pulse_view.table(row["tk"], _epoch(now)))
    got.update(_lim_values(row.get("lim")))
    if parts and parts["wait"]:
        items = (["이 이슈"] if iid in w["blocking"] else []) + [_issue_link(n) for n in sorted(set(w["blocking"]) - {iid})]
        got["block"] = f"<b>{WAIT_WORD}</b>" + (" — " + " · ".join(items) + _gloss(BLOCK_GLOSS) if items else "")
    ids = row.get("unseen") or ()
    if ids:
        more = [_issue_link(n) for n in ids if n != iid]
        # `.wf-unseen` 가 아니다 — 행 꼬리의 표지(「봤음」 뒤 web/flow.js `unmark` 가 지우는 것)는 행 안에 하나뿐이어야 한다. 색은 같다
        got["report"] = (f'<span class="wf-vu">{ui.icon("description")}{UNSEEN_WORD}</span>'
                         + (" · " + " · ".join(more) if more else ""))
    got["merge"] = ui.esc(q)
    if parts:
        if parts["first"] is not None:
            title = workspan.first_title(w)
            got["first"] = _issue_link(parts["first"]) + (f" {ui.esc(title)}" if title else "")
        left_tail = workspan.LEFT_TITLE_TAIL.removeprefix(" — ")
        if iid == first and w["left"]:
            got["left"] = " · ".join(_issue_link(n) for n in sorted(w["left"])) + _gloss(left_tail)
        elif parts["left_mark"]:
            got["left"] = "이 이슈" + _gloss(left_tail)
    ct = row.get("closed_text") or ""
    fc = workspan.first_closed(w) if parts and iid == first else ""
    if not ct and fc:
        ct = f"이슈 닫힘 {fc}"
    got["closed"] = ui.esc(ct)
    md = row.get("model")
    if md:
        # 폰 행은 기본과 다른 모델만 말하니 시트·판 값 표가 늘 말한다(판단 17). 기본이면 「(기본)」, 이슈에 맞춘 값(세션 없음)이면 그 말
        got["model"] = ui.esc(model_text(md)) + (_gloss("(기본)") if row.get("model_dflt") else
                                                 _gloss("이 이슈에 맞춘 값") if md.get("src") == "preset" else "")
    if names:
        got["repo"] = ui.esc(_repo_text(row))
    got["note"] = ui.link_refs(" · ".join(h for k, h, _t in vals if k != "why"), known)
    out = "".join(f'<div data-vt="{k}"><dt>{name}</dt><dd>{got[k]}</dd></div>' for k, name in VT_NAMES if got.get(k))
    return f'<dl class="wf-vt">{out}</dl>' if out else ""


# ── 최근 끝남 행의 사실 칸(이슈 #2417 판단 12·19~23·34) ─────────────────────

FU_MISSING = "후속 못 찾음 · 인계로 닫힘"
# 받은 이슈 없이 받은 곳이 있는 인계의 후속 줄(이슈 #20416, `donefacts.receivers`) — 막힘이 아니라 끝남 행에 선다
RECV_WORDS = {"human": "사람 몫으로 넘김", "merge": "머지 큐로 넘김"}
DASH = "—"


def _recent_done(row):
    """최근 끝남 판정 행인가 — 판정(`verdict`)은 흐름 행이 최근 끝남 구획에만 단다."""
    return row.get("bucket") == "done" and bool(row.get("verdict"))


def _team_dark(row):
    """팀 번호대 행이라 리포트·첨부를 「—」로 덮는가(판단 34 — 리포트는 팀 서버가 든다). 팀으로 올린 행(`promoted_from`, 이슈 #20404)은
    올리기가 리포트·첨부를 이 번호로 옮겨 이 콘솔에 사본이 있으니 개인 이슈 때처럼 보인다."""
    return bool(row.get("team")) and not row.get("promoted_from")


def promoted_line(row):
    """팀으로 올린 행의 옛 개인 번호 한 줄 「개인 이슈 #N 에서 팀으로 올림」(이슈 #20404) — 아니면 빈 글."""
    old = row.get("promoted_from")
    return f"개인 이슈 #{int(old)} 에서 팀으로 올림" if old else ""


def _has_fu(row):
    return _recent_done(row) and not row.get("team") and bool(row.get("fups") or row.get("fu_missing"))


def rep_cell(row):
    """리포트 칸 — 폰 「리포트 n」/「리포트 없음」(`.wf-rep-k` 는 폰에서만 보인다), 데스크톱 「n」/「없음」. 팀 번호대 행은
    데스크톱 「—」·폰 숨김(판단 34 — 리포트는 팀 서버가 든다). 최근 끝남 판정 행이 아니면 빈 글."""
    if not _recent_done(row):
        return ""
    if _team_dark(row):
        return f'<span class="wf-rep team">{DASH}</span>'
    n = int(row.get("rep_n") or 0)
    if not n:
        return '<span class="wf-rep none"><span class="wf-rep-k">리포트 </span>없음</span>'
    return f'<span class="wf-rep"><span class="wf-rep-k">리포트 </span>{n:,}</span>'


def fu_line(row):
    """후속 줄(판단 20·21) — 「후속 n · 열림 k · #첫번호 상태 외 m」. 「열림 k」는 둘 이상이고 열린 것이 있을 때만, 「외 m」은
    둘 이상일 때만. 첫 후속은 흐름이 이미 정렬한 `fups[0]`(가장 급한 것)이고 낱말 색이 판정 색을 다시 말한다. 후속이 없으면
    빈 칸(`none` — 데스크톱 CSS 가 「없음」, 폰은 줄째 숨김), 「인계」로 닫혔는데 못 찾으면 그 한 줄, 팀 번호대 행은 「—」.
    최근 끝남 판정 행이 아니면 빈 글."""
    if not _recent_done(row):
        return ""
    if row.get("team"):
        return f'<span class="wf-fl team">{DASH}</span>'
    fups = row.get("fups") or []
    if not fups:
        if row.get("fu_missing") and not row.get("handoff_block"):     # 인계로 막힌 행은 꼬리가 「받은 이슈 모름 · 인계로 닫힘」을 이미 말한다
            return f'<span class="wf-fl miss">{ui.esc(FU_MISSING)}</span>'
        if row.get("handed_to") in RECV_WORDS:       # 받은 이슈 없이 사람 몫·머지 큐로 넘긴 인계(이슈 #20416)
            return f'<span class="wf-fl recv">{ui.esc(RECV_WORDS[row["handed_to"]])}</span>'
        return '<span class="wf-fl none"></span>'
    n, k, f = len(fups), int(row.get("fu_open") or 0), fups[0]
    head = f"후속 {n}" + (f" · 열림 {k}" if n >= 2 and k > 0 else "")
    more = f' <span class="wf-fl-x">외 {n - 1}</span>' if n >= 2 else ""
    return (f'<span class="wf-fl"><span class="wf-fl-n">{ui.esc(head)}</span> · <b class="wf-fu-n">#{int(f["id"])}</b>'
            f' <span class="nw-k st-{ui.esc(f["tone"])}">{ui.esc(f["word"])}</span>{more}</span>')


def layer_head(v):
    """최근 끝남 판정 층 머리(판단 12·22·23) — `v` 는 `flow.VERDICTS` 한 줄. 아이콘 + 이름(층 색) + 짧은 뜻, 긴 뜻은 `title`.
    칸 이름(리포트 · 후속 · 단계 · 닫힘)은 걷었다(이슈 #20284) — 행이 두 줄로 칸을 나눠 한 줄 머리가 그 칸 위에 설 수 없다."""
    key, name, short, ic, _tone, title = v
    return (f'<div class="wf-layer l-{ui.esc(key)}" role="heading" aria-level="3" title="{ui.esc(title)}">{ui.icon(ic)}'
            f'<span class="nm"><b>{ui.esc(name)}</b> <span>· {ui.esc(short)}</span></span></div>')


# 작업 탭의 칸(이슈 #20619 설계 2절) — 화면 차례. 칸을 정하는 함수는 `slot_of` 하나이고 칸 그리기(`_sections`), 칸 수(`bucket_counts`), 부제(`subtitle`)가
# 모두 `_place` 가 가른 것을 읽는다. `pin` 은 짜임 `pins` 에만 선다. 목록 뿌리 `data-layout` 이 지금 짜임이다
SLOTS = ("pc", "pin", "run", "me", "lim", "resv", "block", "wait", "done")
LAYOUTS = ("state", "under", "pins")      # 상태마다 칸 · 막는 이슈 밑에 · 고정 칸 따로
UNDER_SLOTS = ("run", "me", "lim", "resv")     # 막는 이슈가 이 칸에 접이 밖으로 서 있어야 막힌 이슈가 그 밑에 선다


def slot_of(row):
    """행이 서는 칸 — 막힌 행은 막힘(`block`), 정한 때나 남의 차례를 기다리는 행(예약이거나, 진행 중·내 차례인데 앞자리 표지가 시계)은
    기다림(`resv`), 그 밖은 bucket 그대로. 고정 칸(`pin`)은 상태가 아니라 짜임이라 `_place` 가 가른다."""
    b = row["bucket"]
    if row.get("blocked"):
        return "block"
    if (row.get("lostpc") or {}).get("slot"):       # 끊긴 PC 에서 돌던 것(이슈 #20676) — 관제소가 옮기거나 돌아오길 기다린다
        return "pc"
    return "resv" if b in ("run", "me") and row.get("lead") == "wait" else b


def _find_holder(rows):
    """이슈 번호 → 그 번호를 든 행을 찾는 함수 — 제 번호인 행이 먼저, 없으면 사슬 구성원으로 든 행. 없으면 None."""
    own, member = {}, {}
    for r in rows:
        if r["free"] or r["iid"] is None:
            continue
        own.setdefault(r["iid"], r)
        for m in r.get("member_ids") or ():
            member.setdefault(m, r)
    return lambda n: own.get(n) or member.get(n)


def _holds(rows):
    """행 열쇠 → 그 행을 기다리는 막힌 이슈 번호들. 막힌 행의 막는 이슈 모두(`work["blocking"]`)를 본다 — 꼬리의 「외 n」에 든 쪽 행도 막는 쪽이다."""
    find, out = _find_holder(rows), {}
    for r in rows:
        cid = (r.get("cause") or {}).get("id")
        if not r.get("blocked") or cid is None:
            continue
        for n in {cid, *((r.get("work") or {}).get("blocking") or ())}:
            b = find(n)
            if b is not None and b["key"] != r["key"] and r["iid"] not in out.setdefault(b["key"], []):
                out[b["key"]].append(r["iid"])
    return out


def _place(rows, layout="state", *, filtering=False, every=None):
    """행을 칸으로 가른다 — `{칸: [행 사본…]}`(빈 칸은 없다). 칸마다 고정 행이 맨 앞(`tracker.pin_key` 차례), 그 뒤는 받은 차례이고 막힘 칸만
    `_blocked_sorted` 다. 받은 행은 고치지 않는다 — 사본에 `slot`(선 칸), `holds`(이 행을 기다리는 막힌 이슈 번호), `under`(바로 밑에 설 막힌 행
    사본들)를 단다. 한 행은 한 칸에, 또는 한 행의 `under` 에 한 번만 든다.

    layout(`LAYOUTS`): `pins` 는 고정 행이 모두 `pin` 칸이고, `under` 는 막힌 행이 막는 이슈(`cause["id"]`) 행 바로 밑에 선다 — 그 행이
    `UNDER_SLOTS` 에 접이 밖으로 서 있을 때만이다. 목록에 없거나, 막혔거나, 대기·최근 끝남에 있거나, 내 차례의 접이에 든 행 밑이면 안 보이거나
    한참 아래라 막힘 칸에 남는다. every: `holds` 를 읽을 행 전부(거르기·탭 가르기 앞) — 거른다고 막는 쪽 행의 값이 사라지지 않게."""
    import tracker
    holds = _holds(list(rows if every is None else every))
    out = {}
    for r in sorted((r for r in rows if r.get("pin")), key=tracker.pin_key) + [r for r in rows if not r.get("pin")]:
        slot = "pin" if layout == "pins" and r.get("pin") else slot_of(r)
        out.setdefault(slot, []).append(dict(r, slot=slot, holds=list(holds.get(r["key"], ())), under=[]))
    if "block" in out:
        out["block"] = [r for r in out["block"] if r.get("pin")] + _blocked_sorted([r for r in out["block"] if not r.get("pin")])
    if layout != "under" or "block" not in out:
        return out
    _head, _opened, folded, _today, said, cut = _me_parts(out.get("me", ()), filtering=filtering)
    shut = {r["key"] for r in (*folded, *said, *cut)}
    find, stay = _find_holder([r for part in out.values() for r in part]), []
    for r in out.pop("block"):
        b = find((r.get("cause") or {}).get("id"))
        if b is None or b["slot"] not in UNDER_SLOTS or b["key"] in shut:
            stay.append(r)
            continue
        b["under"].append(dict(r, beneath=True))
        b["holds"] = [n for n in b["holds"] if n != r["iid"]]
    if stay:
        out["block"] = stay
    return out


def _counts_in(row, *, filtering=False):
    """제 칸 수에 드나 — 내 차례 칸의 「결정 몫·머지 큐 몫」 행(`other`)은 그 칸들이 세고, 끝남 탭의 7일 넘은 행(`old`)은 접이 줄이 센다(거르는 동안은
    접이를 펴니 센다). 작업 탭의 최근 끝남에는 접이가 없어 오래된 행도 센다."""
    slot = row.get("slot") or slot_of(row)
    if slot == "me" and row.get("other"):
        return False
    return not (slot == "done" and row.get("old") and not filtering and list_tab(row) == "done")


def _slot_counts(placed, *, filtering=False):
    """`_place` 가 가른 칸마다의 수 — 빈 칸은 0. 막는 이슈 밑 줄(`under`)은 안 든다."""
    return {k: sum(1 for r in placed.get(k, ()) if _counts_in(r, filtering=filtering)) for k in SLOTS if k != "pc" or k in placed}


def bucket_counts(rows, *, filtering=False, layout="state"):
    """칸 수(판단 29, 이슈 #20619) — 칸 알약과 쪽 머리 줄(`subtitle`)이 이 하나를 쓴다(메뉴의 이슈 수는 `tab_counts` 의 작업 수다). 그 칸에 선 행의
    수에서 `_counts_in` 이 빼는 것만 뺀다 — 화면 거르기(`issuefind.js`)가 보이는 행을 세는 셈(`data-other`·`data-under` 만 뺀다)과 같아야 치는 순간과
    서버 조각이 갈리지 않는다."""
    return _slot_counts(_place(rows, layout, filtering=filtering), filtering=filtering)


def count_slot(r, *, layout="state", filtering=False):
    """행 하나가 칸 수의 어느 칸에 세이나 — 칸 이름, 안 세면 None(`nextcard.asks` 가 쓴다). 고정 행은 `pins` 짜임이면 「고정」 칸(`_place` 와 같은
    가름)이고, 다른 짜임은 제 상태의 칸이다."""
    if not _counts_in(r, filtering=filtering):
        return None
    return "pin" if layout == "pins" and r.get("pin") else slot_of(r)


# 세션이 연 이슈(이슈 #20259 → #20413) — 사람 말 없이 세션·배치가 스스로 연 이슈(`flow.rows` 의 `auto`). 따로 접힌 구획에 모으던 것을
# 걷고(#20413 — 펴 두면 그 구획의 대기 행이 대기 칸 접이 없이 서서 목록 높이가 두 배가 됐다) 제 구획에 서며 제목 앞 작은 아이콘
# (`AUTO_ICON`, 글로 풀지 않는다 — 결정 20413.1)으로 가린다. 행 div 에는 `au` 가 붙는다
AUTO_NAME = "세션이 연 이슈"
AUTO_ICON = "auto_awesome"              # 제목 앞 표지(폰·데스크톱 둘 다) — 뜻은 docs/icons.md 뜻 사전
TO_ME, TO_AUTO = "내 목록으로", "세션이 연 이슈로"     # 판·시트·상세 ⋯ 의 옮기기 줄(#20259 판단 9) — 표기를 떼고 붙인다


# 막힘·대기 칸의 접이(이슈 #20361 설계 7.3·S3)의 기억 — 기기마다 `localStorage[열쇠 + WD_BASE]`. 값은 연 접이 열쇠를 공백으로 이은
# 글(`block`·`stall`·`new`). 거르는 동안 서버가 편 채 그린 접이(`data-sfq`)는 안 건드린다.
SF_KEY = "wd.sfold"
SF_KEYS = ("block", "stall", "new", "next", "stall-more", "new-more")      # 접이 이름 전부 — 모두 펼치기가 한꺼번에 적는다(web/foldall.js `SF_ALL`)
SF_HOT_RANK = 3                     # 막는 것이 문제·내 차례·막힘·멈춤(rank 3 이하)인 막힌 행만 펼친 채 선다 — 기다림·한도·진행 중·안 띄움은 「막힘 k건 더」
# 첫 그림 스크립트 — 목록 바로 뒤 인라인이라 접힌 채 한 번 그려졌다 펴지는 깜박임이 없다. 갈이·누름은 web/flow.js `_wfFolds`·누름 받기 몫
FOLD_OPEN_JS = ("<script>try{var m=localStorage.getItem('" + SF_KEY + "'+(window.WD_BASE||''))||'';m=' '+m+' ';"
                "document.querySelectorAll('[data-pane=list] .wf-sf[data-sf]:not([data-sfq])').forEach(function(b){"
                "if(m.indexOf(' '+b.getAttribute('data-sf')+' ')<0)return;b.setAttribute('aria-expanded','true');"
                "var x=document.getElementById(b.getAttribute('aria-controls'));if(x)x.hidden=false})}catch(x){}</script>")


def auto_from(row):
    """세션이 연 행의 「#N 에서」 번호 — 만든 세션이 일하던 이슈(`from_id`), 없으면 사슬 부모(`parent_id`, 판단 5). 없으면 None."""
    n = row.get("auto_from")
    return int(n) if n else None


def auto_mark(row, *, link=False):
    """판·시트 머리와 상세의 「세션이 연 이슈 · #N 에서」 조각(판단 11·12) — 세션이 연 행이 아니면 빈 글. link: #N 을 그 이슈 링크로."""
    if not row.get("auto"):
        return ""
    n = auto_from(row)
    if n is None:
        return f'<span class="wf-am">{AUTO_NAME}</span>'
    num = f'<a href="{ui.esc(ui.addr(f"/issues/{n}"))}">#{n}</a>' if link else f"#{n}"
    return f'<span class="wf-am">{AUTO_NAME} · {num} 에서</span>'


# 차례별 보기의 목록 탭 셋(이슈 #20145 r2 8절 → #20243 판 3 → #20152 판 1 → #20361 셋째 「끝남」) — (쿼리 `t` 값, 이름), 그리는 차례. 작업은 맨 `/issues`, 내가 할
# 일은 `/issues?t=mine`, 끝남은 `/issues?t=done`. 기술지원 탭은 걷었다(이슈 #20243 판 3 작업 13) — 기술지원 창 목록은 `/field`(`fieldstart.PATH`)이고 옛 탭 주소
# `/issues?t=field` 는 `console` 이 `/field` 로 302 한다. 행이 어느 탭인지는 `flow.tab_key` 한 곳이 정한다(조수·기술지원 행은 탭 밖)
TABS = (("work", "작업"), (mine.TAB, "내가 할 일"), ("done", "끝남"))
TAB_NAME = dict(TABS)
SAME_NAME = "번호가 같은 이슈"                 # 거를 때 맨 앞 층(판단 28)


def _tab(v):
    """탭 이름 하나 → `TABS` 의 열쇠. 모르는 값(없음·빈 값)은 `"work"`."""
    return v if v in TAB_NAME else "work"


def tab_param(q):
    """쿼리(`parse_qs` 꼴 dict, 값은 목록이나 글) → 탭. `t` 가 `TABS` 의 열쇠(`"mine"`·`"done"`)면 그 값, 그 밖(없음·빈 값·모르는 값)은 `"work"`."""
    v = (q or {}).get("t")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return _tab(v)


# 이슈 목록이 빼는 행(조수·임시 조수·기술지원, 이슈 #20243 판단 1·3)이 거를 때만 서는 끝 층의 머리
HIDDEN_HEAD = "조수·기술지원에서 {n}"
# 같은 끝 층에 배치 세션과 자동 수리 이슈(`job`, 이슈 #20277)도 든다 — 머리는 든 갈래로만 짓는다(`hidden_head`)
HIDDEN_JOB_HEAD = "배치·수리에서 {n}"
HIDDEN_BOTH_HEAD = "조수·기술지원·배치·수리에서 {n}"
WINDOW_TABS = ("sec", "field")          # 그 창 대화로 가는 갈래 — 끝 층의 `hide` 행. `job` 은 보통 행과 같이 누른다


def hidden_head(rows):
    """거르기 끝 층의 머리 — 든 행의 갈래(`tab_of`)에 따라 조수·기술지원만이면 `HIDDEN_HEAD`(종전 글), 배치 세션·자동 수리 이슈만이면
    `HIDDEN_JOB_HEAD`, 둘 다면 `HIDDEN_BOTH_HEAD`."""
    win = any(tab_of(r) in WINDOW_TABS for r in rows)
    job = any(tab_of(r) == "job" for r in rows)
    return (HIDDEN_BOTH_HEAD if win and job else HIDDEN_JOB_HEAD if job else HIDDEN_HEAD).format(n=len(rows))


def tab_of(row):
    """행이 서는 자리(이슈 #20145 r2 8절 → #20243 판단 1·7 → #20152 판 1) — 조수·임시 조수 태그(`sec`)면 `"sec"`, 태그 「기술지원」
    (`field`)이면 `"field"`, 「내가 할 일」에 서는 직접 이슈(`mine.on_tab`)면 `"mine"`, 그 밖(제목만 「[기술지원]」, 이슈 없는 세션)은
    `"work"`. 판정은 `flow.tab_key` 한 곳이다(갈래마다 `DONE_CAP` 자르기와 같은 잣대). 이슈 목록은 `"work"`·`"mine"` 행을 그 탭에 그리고
    나머지(`sec`·`field`)는 거를 때의 끝 층(`HIDDEN_HEAD`)에만 세운다."""
    import flow
    return flow.tab_key(row)


def list_tab(row):
    """행이 그려지는 목록 탭(이슈 #20361 판단 31·32) — 작업 갈래의 최근 끝남 행 가운데 고정이 아니고 안 본 리포트가 없고 막히지 않은
    것은 셋째 탭 「끝남」(`"done"`), 그 밖은 `tab_of`. 갈래 판정(`flow.tab_key`)은 그대로다 — `DONE_CAP`·메뉴 수·기술지원이 그것을 쓴다."""
    tab = tab_of(row)
    if (tab == "work" and row.get("bucket") == "done" and not row.get("pin") and not row.get("unseen")
            and not row.get("blocked")):
        return "done"
    return tab


def _counted(r):
    """`tab_counts` 가 세는 행인가. 「일 아직」 행(이슈 #20134 판단 45)은 안 센다 — 그 일은 막는 것 행이 센다."""
    if r.get("work_wait") or tab_of(r) == "sec":       # 조수는 메뉴 수에 안 든다 — 조수 단추가 볼 것으로 센다(이슈 #20243 판단 6)
        return False
    if tab_of(r) == "job":                              # 배치 세션·자동 수리 이슈는 그 잡 줄이 보인다 — 이슈 수에 안 든다(이슈 #20277)
        return False
    tab = tab_of(r)
    if tab == mine.TAB:                 # 「내가 할 일」은 오늘 할 것으로 센다(`tab_counts`) — 메뉴 수(작업 탭)에 안 든다
        return False
    asks_or_bad = not r.get("closed") and (bool(r.get("asks")) or r.get("lead") == "bad")
    if tab == "field":
        return asks_or_bad
    if r.get("other"):
        return False
    return asks_or_bad if r.get("pin") else r["bucket"] == "me"


def counted_rows(rows):
    """`tab_counts` 가 세는 행 — 받은 차례 그대로."""
    return [r for r in rows if _counted(r)]


def lost_asks(rows):
    """끊긴 PC(이슈 #20676) 가운데 옮길지 내가 고를 차례인 것 → `{PC: 그 PC 의 첫 행}`. 관제소가 저절로 옮기거나 기다리게 고른 PC 는 안 든다."""
    out = {}
    for r in rows:
        got = r.get("lostpc") or {}
        if got.get("slot") and got["plan"]["kind"] == "ask":
            out.setdefault(got["pc"], r)
    return out


def tab_counts(rows, today=None):
    """작업·내가 할 일·끝남 탭과 기술지원 갈래의 수와 그 가운데 문제 수(r2 8.2) — 탭 머리와 메뉴의 이슈 수(`menucount.issue_count`, `work`)가
    이 하나를 쓴다. 기술지원은 탭이 아니지만 메뉴 서브탭 「기술지원」 수의 재료다(`field`). 조수는 안 센다.

    - 작업: 고정 아닌 「내 차례」 행 + 고정한 행 가운데 안 닫혔고 묻거나(`asks`) 막힌(`lead == "bad"`) 행. 둘 다 결정 칸·머지 큐 칸이 세는
      행(`other`)은 뺀다 — 고정한 행의 띄울 차례·닫을지 정할 차례는 안 센다.
      끊긴 PC 를 옮길지 내가 고를 차례면(`lost_asks`) PC 하나를 1로 센다. 거기의 이슈 수로 세지 않는다.
    - 내가 할 일(이슈 #20152 판 1): 그 탭 행 가운데 오늘 할 것(기한이 지났거나 오늘이거나 챙길 날이 옴, `mine.today_n` 에 `mine.item_of_row`)
      — 「오늘 n」. `today`(date)가 없으면 0 이다(R3 — 부르는 쪽이 기준일을 넘긴다). 문제 수는 늘 0 이다.
    - 끝남(이슈 #20361): `list_tab == "done"` 인 행 수(접이·세션이 연 행 포함). 문제 수는 늘 0 이다.
    - 기술지원: 안 닫혔고 묻거나 막힌 창. 고정·`other` 와 상관없다 — 며칠씩 열어 두는 창이라 구획으로 세지 않는다.
    `bad` 는 센 행 가운데 `lead == "bad"` 수다."""
    out = {k: {"n": 0, "bad": 0} for k in ("work", mine.TAB, "done", "field")}
    out["work"]["n"] = len(lost_asks(rows))
    for r in counted_rows(rows):
        c = out[tab_of(r)]
        c["n"] += 1
        c["bad"] += r.get("lead") == "bad"
    out[mine.TAB]["n"] = mine.today_n([mine.item_of_row(r) for r in rows if tab_of(r) == mine.TAB], today)
    out["done"]["n"] = sum(1 for r in rows if list_tab(r) == "done")      # 끝남 탭에 서는 행 수(이슈 #20361 4절 2번) — 메뉴 수(`work`)는 그대로
    return out


# 만든 순·사슬의 탭 수는 새로 세지 않고 메뉴 숫자 셈이 마지막으로 든 값을 읽는다(이슈 #20619) — 콘솔이 여기 꽂는다
ISSUE_TALLY = lambda: None


def cached_counts():
    """메뉴 숫자 셈(`menucount.issue_count`)의 마지막 값 → `tabs_html` 의 `counts`(작업·끝남, 보는 저장소 몫). 아직 못 셌거나 못 읽으면
    빈 dict 라 탭은 수 없이 선다. 「내가 할 일」의 「오늘 n」은 그 셈에 없다."""
    try:
        got = ISSUE_TALLY()
        if got is None:
            return {}
        sc = ui.shown_scope()

        def of(total, by):
            return total if sc is None else by.get(sc, 0)
        return {"work": {"n": of(got.n, got.by), "bad": of(got.bad, got.bad_by)},
                "done": {"n": of(sum(got.done_by.values()), got.done_by), "bad": 0}}
    except Exception:  # noqa: BLE001 — 수 하나 때문에 화면이 죽지 않는다
        return {}


TAB_HREF = {"work": "/issues", mine.TAB: "/issues?t=mine", "done": "/issues?t=done"}   # 주소가 기억보다 이긴다(8.3) — 기억은 작업 5
TAB_BAD_TIP = "문제 {n} — 탭을 누르면 빨간 행"                  # 수 앞 경고의 올림 글. web/flow.js 는 nav 의 `data-badtip` 으로 받는다
TODAY_WORD = "오늘 "         # 「내가 할 일」 수 앞 낱말(폰은 CSS 가 `.wf-tnw` 를 숨긴다). web/flow.js 는 nav 의 `data-todayword` 로 받는다


def tab_num(c, *, today=False):
    """탭 옆 수 칸 — 0 이면 빈 글(8.2 끝 줄), 문제가 있으면 수 앞에 채운 경고와 올림 글. `web/flow.js` `tabNums` 가 같은 꼴을 짓고
    `data-tn` 으로 찾는다(스크립트는 클래스 이름에 기대지 않는다). today: 「내가 할 일」 탭 — 수 앞에 「오늘 」(`.wf-tnw`)."""
    if not c["n"]:
        return ""
    if today:
        return f'<span class="wf-tn" data-tn><span class="wf-tnw">{ui.esc(TODAY_WORD)}</span>{int(c["n"])}</span>'
    if c["bad"]:
        tip = ui.esc(TAB_BAD_TIP.format(n=c["bad"]))
        return f'<span class="wf-tn" data-tn title="{tip}">{ui.icon("warning", fill=True)}{int(c["n"])}</span>'
    return f'<span class="wf-tn" data-tn>{int(c["n"])}</span>'


# 단계 칸 문서의 탭 면(이슈 #20200 판 2 최종 리뷰 Important 3) — 껍데기는 칸의 `.top` 을 감춰 제목 줄 탭(`tabs_html`)이 안 보인다. 목록 탭을
# 면 줄 맨 앞에 싣는다. 작업 탭 주소에 `t=work` 를 다는 까닭: 껍데기 면 누름은 칸 문서의 `a[data-wtab]` click 을 거치지 않아 기억(`wd.itab`)이
# 안 바뀌고, 맨 `/issues` 는 탭 맞춤이 기억(mine)으로 되돌려 보낸다 — `t` 가 있으면 탭 맞춤이 기억을 그 탭으로 덮는다.
STAGE_TAB_HREF = {"work": TURN_HREF, mine.TAB: "/issues?t=mine", "done": "/issues?t=done"}


def _face_href(k, tab, q, asked):
    """탭 `k` 가 `tab` 화면에서 가리키는 주소. 목록 탭 화면(`TABS`)의 목록 탭은 맨 주소(`TAB_HREF`)이고 글을 싣지 않는다. 그 밖의
    화면(만든 순·사슬·스카이라인)에는 탭 맞춤이 없어 `t` 를 단 주소이고, 작업 탭은 거르기 글 `q` 를 싣는다(이슈 #20619)."""
    listing = tab in TAB_NAME
    return _with_q(TAB_HREF[k] if listing else STAGE_TAB_HREF[k], q if k == "work" and not listing else "", asked)


def stage_head(tab, asked=False, q=""):
    """`ui.page(head=…)` 의 칸 문서 머리 — 제목·부제는 기본값(None), 면 줄은 목록 탭 셋·만든 순·스카이라인(사슬 보기에는 끝에
    「사슬」) 뒤에 서브탭 칩 가운데 `/issues` 아닌 것(「이슈」 칩 자리를 탭이 맡는다). 칸 문서가 아니면 `ui.page` 가 `head` 를 보지
    않는다(스위치 끔 바이트 그대로). tab: 켜진 칸(`TABS` 의 열쇠·`MADE_TAB`·`CHAINS_TAB`, 그 밖의 값은 아무것도 안 켠다).
    asked: 「내 요청」 칩이 켜졌으면 주소도 `asked=1` 을 싣는다(`tabs_html` 과 같다, 이슈 #20525 판 2). q: 거르기 글 — 만든 순과,
    목록 탭 화면이 아닌 데서의 작업 면이 싣는다. 치는 동안의 글은 `issuefind.js` 가 `data-faces` 를 고친다."""
    faces = [(name, _with_q(STAGE_TAB_HREF[k], q if k == "work" and tab not in TAB_NAME else "", asked), k == tab)
             for k, name in TABS]
    faces += [(MADE_NAME, _with_q(MADE_HREF, q, asked), tab == MADE_TAB), (SKY_NAME, SKY_HREF, False)]
    if tab == CHAINS_TAB:
        faces.append((CHAINS_NAME, CHAINS_HREF, True))
    faces += [(n, p, False) for n, p, _on in ui.subnav_items("/issues") if p.split("?")[0] != "/issues"]
    return (None, None, faces)


def mine_ids(rows):
    """「내가 할 일」 탭에 서는 이슈 번호(차례대로) — 탭 줄 `data-mineids` 의 재료(이슈 #20152 판 1). 탭 맞춤이 `#sel=issue-N` 의 탭을 고른다.
    이슈 없는 세션 행은 늘 작업 탭이라 안 든다."""
    return sorted({r["iid"] for r in rows if not r.get("free") and tab_of(r) == mine.TAB})


def done_ids(rows):
    """「끝남」 탭에 서는 이슈 번호(차례대로) — 탭 줄 `data-doneids` 의 재료(이슈 #20361). `mine_ids` 와 같은 꼴이다. 이슈 없는 세션 행은 안 든다."""
    return sorted({r["iid"] for r in rows if not r.get("free") and list_tab(r) == "done"})


# 셋째 탭 「스카이라인」(이슈 #20328 판 2 눈 점검 — 사용자 답 「이슈 화면 안에 탭으로」) — 목록이 아니라 다른 쪽(`/skyline`)으로 가는 링크다.
# `data-wtab` 을 달지 않는다: 탭 맞춤 기억(`wd.itab`)과 30초 수 갱신은 두 목록 탭의 일이고, 적히면 「내가 할 일」 기억을 덮는다.
# 스카이라인 쪽에서 그릴 때(`tab == SKY`)는 두 목록 탭이 `t` 를 단 주소다 — 그 쪽에는 탭 맞춤이 없어 맨 `/issues` 면 기억(mine)이 되돌려 보낸다.
SKY, SKY_NAME, SKY_HREF = "sky", "스카이라인", "/skyline"


def tabs_html(counts, tab, *, mines=None, dones=None, asked=False, q=""):
    """제목 줄의 이슈 탭 — 작업 · 내가 할 일 · 끝남 · 만든 순 · 스카이라인, 사슬 보기를 연 동안만 끝에 「사슬」(이슈 #20145 r2 판단
    24·8.3 → #20152 판 1 → #20619). `ui.page(head_tabs=…)` 가 `<h1>` 바로 뒤에 세운다. 누름은 링크 이동이라 스크립트 없이도 산다.
    ← → 와 Enter(판단 30), 30초 조각의 수 갱신은 `web/flow.js` 다. `data-wtab` 은 탭 맞춤
    스크립트(`tab_fit`)가 읽는 이름과 주소다. counts: `tab_counts` 꼴(빠진 탭은 0). mines: 「내가 할 일」 행의 이슈 번호(`mine_ids`) —
    `data-mineids` 로 실어 `#sel=issue-N` 이 든 탭을 목록이 그려지기 전에 고르게 한다(판단 29). 그 행이 0이어도 빈 값으로 싣는다 — 빼면
    탭 맞춤이 `#sel` 을 못 건네 「내가 할 일」 탭 주소에 선 작업 이슈가 그 탭에 남는다(#20145 판 3 리뷰). None(행을 못 셌다)만 뺀다.
    「내가 할 일」 수 칸은 「오늘 n」이고 그 낱말을 `data-todayword` 로도 실어 30초 갱신(`web/flow.js` `tabNums`)이 같은 꼴을 짓는다.
    dones: 「끝남」 탭 행의 이슈 번호(`done_ids`) — `data-doneids` 로 같은 일을 한다(이슈 #20361).
    넷째 「만든 순」, 다섯째 「스카이라인」(`SKY` — 위 주석). 켜진 칸은 `tab`(`TABS` 의 열쇠·`MADE_TAB`·`SKY`·`CHAINS_TAB`)이다. 「만든 순」·「사슬」에는 `data-wtab` 을 달지 않는다 — 기억하는 탭은 목록 탭 셋뿐이다.
    `data-view-tab` 둘(작업·만든 순)은 폰 하단 「이슈」 칸을 다시 누를 때 도는 보기다(`web/navviews.js`, nav 의 `data-viewbar`).
    q: 거르기 글. 만든 순 탭과(어느 화면에서든), 목록 탭 화면이 아닌 데서의 작업 탭이 싣고 `data-keepq` 라 치는 동안 거르기
    모듈이 글을 고친다. asked: 「내 요청」 칩이 켜졌으면 주소가 `asked=1` 을 싣는다(이슈 #20525 판 2). 켜고 끄는 스크립트는
    `a[data-wtab]`·`[data-keepq]` 로 찾는다."""
    q = (q or "").strip()

    def link(name, href, on, attrs, num=""):
        return (f'<a role="tab" aria-selected="{"true" if on else "false"}" href="{ui.esc(ui.addr(href))}"{attrs}>'
                f'{ui.esc(name)}{" " + num if num else ""}</a>')
    out = []
    for k, name in TABS:
        num = tab_num(counts.get(k) or {"n": 0, "bad": 0}, today=k == mine.TAB)
        attrs = f' data-wtab="{k}"'
        if k == "work":
            attrs += " data-view-tab" + ("" if tab in TAB_NAME else " data-keepq")
        out.append(link(name, _face_href(k, tab, q, asked), k == tab, attrs, num))
    out.append(link(MADE_NAME, _with_q(MADE_HREF, q, asked), tab == MADE_TAB, " data-view-tab data-keepq"))
    out.append(link(SKY_NAME, SKY_HREF, tab == SKY, " data-sky-tab"))
    if tab == CHAINS_TAB:
        out.append(link(CHAINS_NAME, CHAINS_HREF, True, ""))
    ids = f' data-mineids="{" ".join(str(int(i)) for i in mines)}"' if mines is not None else ""
    ids += f' data-doneids="{" ".join(str(int(i)) for i in dones)}"' if dones is not None else ""
    return (f'<nav class="wf-tabs" role="tablist" aria-label="이슈 탭" data-viewbar="issues" data-badtip="{ui.esc(TAB_BAD_TIP)}"'
            f' data-todayword="{ui.esc(TODAY_WORD)}"{ids}>' + "".join(out) + "</nav>")


# 탭 맞춤(이슈 #20145 판 3 작업 5, r2 8.3·16절 → #20152 판 1 → #20361 탭 셋) — 본문 첫 조각에 서는 작은 스크립트. 서버가 처음 그리는 쪽은 주소만
# 보므로 기억한 탭이 다르면 목록이 그려지기 전에 주소를 바꿔 받는다(깜박임 없음 — 바꾸는 동안 목록을 숨긴다). 차례:
#  1. `#sel=issue-N` 이 있으면 그 이슈가 든 탭(탭 줄 `data-mineids` 에 있으면 내가 할 일, `data-doneids` 에 있으면 끝남, 없으면 작업 — 서버 판정 `tab_of`·`list_tab`)이다 — 기억보다
#     앞선다. 쪽마다 번호가 어긋나도(미리 지은 맨 `/issues` 는 낡을 수 있다) 같은 해시로는 한 번만 건너간다(sessionStorage `wd.itab.hop`).
#  2. 주소에 `t` 가 없고, 새로 연 쪽이고(뒤로 가기·새로 고침은 떠난 주소 그대로다), 기억이 `mine`·`done` 이면 그 탭(`?t=mine`·`?t=done`, 다른 쿼리·해시는 지킨다).
#     맨 `/issues#wf-g-done`(쿼리 `t` 없음 — 옛 최근 끝남 구획 이음)은 기억과 상관없이 `?t=done` 이고 해시는 지운다(이슈 #20361).
#     한 창 여러 칸의 칸 되돌리기(Alt+←)는 셸이 `location.replace` 로 옮겨 브라우저에는 새로 연 꼴이다 — 셸에 물어(`wdDesk.how`) 뒤로
#     가기로 친다. 안 그러면 작업 탭 → 다른 탭 누름 → Alt+← 가 기억에 붙들려 그 탭에 그대로 선다(#20145 판 3 리뷰 실측).
#     폰 단계 껍데기의 칸(이슈 #20200 판 3)도 같다 — 껍데기에 물어(`wdStage.how`) 'open'(새 칸·칸 안 이동)이 아니면(쉬던 칸 깨우기·다시
#     불러오기·뒤로로 다시 선 칸) 새로 연 쪽으로 치지 않는다. 안 그러면 깨운 `/issues` 칸이 기억한 탭으로 튄다.
#  3. 그 밖은 주소대로 서고, 주소에 `t` 가 있거나 해시·뒤로 가기·새로 고침으로 선 쪽이면 기억을 지금 탭으로 덮는다. 기억이 없거나 `work`
#     인 맨 `/issues` 는 아무것도 안 한다. 걷은 탭의 옛 기억(`field`, #20243 판 3)은 따르지 않고 `web/flow.js` 가 지운다.
# 탭 링크를 누르면(가운데 단추 포함) 떠나기 전에 그 탭을 적는다 — 작업 탭 주소는 맨 `/issues` 라 안 적으면 기억이 되돌려 보낸다.
# 작업 탭 구획을 가리키는 해시(`#wf-g-me`·`#wf-g-lim`·`#wf-g-resv` — 알림 링크, limitcard·recheck)는 기억을 따르지 않고 작업 탭에 선다 — 따르면
# 그 구획이 없는 끝남·「내가 할 일」 탭으로 떨어진다(이슈 #20361 머지 리뷰).
# 주소는 서버가 그린 탭 링크(`a[data-wtab]`, `ui.addr`)에서 읽는다. 열쇠는 menucnt.js `key()` 와 같은 꼴(사외 길은 한 출처에 콘솔이 여럿).
TAB_KEY = "wd.itab"
_TAB_FIT_JS = (r"""(function(){var K='@KEY@'+(window.WD_BASE||''),H='@KEY@.hop',L=null,S=null;"""
               r"""try{L=window.localStorage;S=window.sessionStorage}catch(x){}"""
               r"""function g(o,k){try{return o?o.getItem(k):null}catch(x){return null}}"""
               r"""function s(o,k,v){try{if(o){if(v)o.setItem(k,v);else o.removeItem(k)}}catch(x){}}"""
               r"""var u=new URL(location.href),p=u.searchParams,t=p.get('t'),cur=t==='mine'?'mine':t==='done'?'done':'work',want=cur,"""
               r"""m=/^#sel=issue-(\d+)$/.exec(location.hash),hd,n=document.querySelector('[data-mineids]'),"""
               r"""e=performance.getEntriesByType?performance.getEntriesByType('navigation')[0]:null,fresh=!e||e.type==='navigate';"""
               r"""if(fresh)try{var D=parent!==window&&parent.wdDesk;if(D&&D.how&&D.how(window)==='back')fresh=false}catch(x){}"""
               r"""if(fresh)try{var G=parent!==window&&parent.wdStage;if(G&&G.how&&G.how(window)!=='open')fresh=false}catch(x){}"""
               r"""hd=t===null&&location.hash==='#wf-g-done';"""
               r"""function has(a,i){return(' '+(n.getAttribute(a)||'')+' ').indexOf(' '+i+' ')>=0}"""
               r"""if(m&&n)want=has('data-mineids',m[1])?'mine':has('data-doneids',m[1])?'done':'work';"""
               r"""else if(hd)want='done';"""
               r"""else if(!m&&t===null&&fresh&&!/^#wf-g-/.test(location.hash)&&(g(L,K)==='mine'||g(L,K)==='done'))want=g(L,K);"""
               r"""var a=want!==cur&&!(m&&g(S,H)===location.hash)&&document.querySelector('a[data-wtab="'+want+'"]');"""
               r"""if(a){var v=new URL(a.href);p.forEach(function(x,k){if(k!=='t')v.searchParams.set(k,x)});v.hash=hd?'':u.hash;"""
               r"""if(m)s(S,H,location.hash);s(L,K,want);var y=document.createElement('style');"""
               r"""y.textContent='[data-pane=list]{visibility:hidden}';document.head.appendChild(y);location.replace(v.href);return}"""
               r"""s(S,H,'');if(t!==null||m||!fresh)s(L,K,cur);"""
               r"""addEventListener('pageshow',function(ev){if(ev.persisted)s(L,K,cur)});"""
               r"""['click','auxclick'].forEach(function(nm){document.addEventListener(nm,function(ev){"""
               r"""var b=ev.target&&ev.target.closest&&ev.target.closest('a[data-wtab]');if(b)s(L,K,b.getAttribute('data-wtab'))},true)})})();""")


def tab_fit():
    """탭 맞춤 스크립트(위 `_TAB_FIT_JS` 설명) — `render_page` 본문 맨 앞. 탭 링크는 머리 줄(`ui.page` 의 `head_tabs`)에 먼저 선다."""
    return "<script>" + _TAB_FIT_JS.replace("@KEY@", TAB_KEY) + "</script>"


# 고정(이슈 #20011 → #20619) — 제 칸 맨 위에 서고 제목 앞 핀이 말한다. 짜임 `pins` 면 맨 위 「고정」 칸이다. 행의 bucket 은 그대로다
PIN_NAME = "고정"
PIN_MEAN = "놓아줄 때까지 이 차례에 선다 — 손잡이를 끌어 차례를 바꾼다. 묻거나 막힌 행은 메뉴의 이슈 수에 든다"
SHEET_PIN = "고정"
SHEET_UNPIN = "고정 해제"


def row_href(row):
    """행 본문 링크의 경로(접두 없음, 이슈 #20145 판단 3·4) — 답할 결정이 있으면 그 결정을 품은 이슈(`ask_iid`, 사슬의 다른 이슈일 수
    있다)의 대화에서 카드가 펴진 채, 그 밖은 `taps_talk` 면 대화, 아니면 정보다. 권한 요청 행은 결정이 있어도 대화다 — 세션이 먼저 그
    답을 기다린다. 이슈 없는 세션은 세션 목록. 상태 표시줄의 「내 차례」 목록(`menucount.issue_count`, 이슈 #20109)도 이 함수를 쓴다."""
    if row["free"]:
        return f'/sessions?s={row.get("bg8") or row["key"][3:]}'
    perm = (row.get("action") or {}).get("kind") == "perm"
    if row.get("ask_iid") and not perm:
        return f'/issues/{row["ask_iid"]}/talk#dec'
    return _talk(row) if perm or taps_talk(row) else f'/issues/{row["iid"]}'


def row_html(row, *, token="", now=None, pin=False, hide=False, names=False, by_iid=None):
    """행 하나 — `.wf-row[data-nav-item][data-key]`(#2280 꼴, 이슈 #2344 판 4). 행 본문은 링크 하나(`a.wf-go`, 가는
    곳은 `row_href`)가 앞자리 표지(`.wf-ic`, 이슈 #20145 r2 판단 13) · 단계 열(`.wf-sg`, 칸 넷과 낱말) · 제목(`.wf-t`, 번호 흐림) ·
    꼬리(`.wf-st`, 까닭은 표지 색) · 출력 칸(`.wf-tk`, 진행 중만) · 비용(`.wf-cost`)을 감싼다. 문제 행은 `.bad`(바탕과 왼쪽 선). 폰은 두 줄 64px, 목록 폭 900px 밑은
    두 줄 48px, 그 위는 한 줄 40px 로 CSS 가 세운다(판단 10). Enter 는 이 링크(`data-nav-main`)를 누른다. 주소는 폭과 상관없이 하나다 —
    누름·Enter·새 탭이 같은 곳으로 간다(이슈 #20145 판단 2). `data-tap="talk"` 는 `taps_talk` 표식이다. 데스크톱은 한 번 누름이 동작 판을
    열고 두 번 누름이 이 주소로 간다(이슈 #20255, `web/flow.js`) — 판을 여는 점 셋은 그때 걷었다.

    행에 실리는 숨은 덩이는 폰 시트의 재료(`_sheet`) 하나다 — 데스크톱 판은 부를 때 받는다(`render_panel`).
    pin: 고정 묶음(`_pin_box`)의 행(이슈 #20011) — 본문 링크 **밖**(앞 형제)에 정렬 손잡이(`.drag-h.wf-pin-h`, `web/pinsort.js` 가 끈다)를
    달고 행에 `data-pin-iid` 를 단다. 손잡이가 링크 안이면 끌기 끝의 손 떼기가 이슈 열기가 된다. `.drag-h` 라 시트·밀기
    엔진은 거기서 시작하지 않는다(`web/sheet.js` OWNED).
    hide: 거르기 끝 층(`HIDDEN_HEAD`, 이슈 #20243 판단 3)의 조수·기술지원 행 — 링크는 그 창의 대화(답할 결정이 있으면 그 카드)다. 조수·임시
    조수 행은 `data-sec-open="<번호>"` 를 달고, 조수 행은 열쇠(`data-sec-repo`)도 단다 — `web/flow.js` 가 누름을 받아 조수 창을 그
    저장소로 연다(창이 없는 문서면 링크대로 대화). 임시 조수는 열쇠가 없어 그 대화로 간다.
    names: 「전체」의 저장소 이름 칸(`repo_cell`, 이슈 #20179 판 4) — 단계 열 다음, 제목 앞.
    by_iid: 이슈 id → 목록 행(`render_list` 가 넘긴다, 이슈 #20284 2회차) — 관련 이슈(`rel_items`)가 있으면 본문 링크 **다음** 형제로 펼침 칸
    (`_rel_cell`), 행 div 에 `data-rel`, 행 div **뒤** 형제로 숨긴 펼친 자리(`rel_html`)가 서고 시트 값 표 뒤에 「관련 이슈」 묶음이 든다.
    관련 이슈가 없는 행은 칸이 없다(데스크톱 왼쪽 32px 자리는 CSS 가 비워 맞춘다).
    `_place` 가 단 `under` 의 막힌 행은 이 행 바로 뒤(펼친 자리 다음) 줄로 선다(`under_html`).
    세션이 연 행(`row["auto"]`, 이슈 #20259 판단 5·8 → #20413) — 번호 바로 뒤에 작은 아이콘(`auto_icon`, 폰·데스크톱 둘 다), 꼬리 툴팁
    머리에 「세션이 연 이슈 · #N 에서」(`auto_from`), 행 div 에 `au`."""

    title, href = row["title"], row_href(row)
    rel = rel_items(row, by_iid or {})
    sec_at = ""
    if hide and not row["free"]:
        href = href if href.startswith(f'/issues/{row["iid"]}/talk') else _talk(row)
        sec_at = " data-direct"   # 데스크톱 한 번 누름도 동작 판이 아니라 그 대화로 간다(작업 12, 판 3 리뷰 Minor 1)
        if row.get("sec"):
            key = row.get("sec_key")
            sec_at += f' data-sec-open="{int(row["iid"])}"' + (f' data-sec-repo="{ui.esc(key)}"' if key is not None else "")
    if row["free"]:
        head = f'<span class="free">이슈 없음</span> {ui.esc(title)}'   # 띄움은 글자로 — 시트 머리(복제)엔 행 CSS 여백이 없다
        full = title
    else:
        head = _head(row, row["iid"], title)
        full = f'#{row["iid"]} {title}'
    # 끝난 행(최근 끝남이고 산 세션이 없다)은 초록 고리를 회색으로 내린다(이슈 #1139 마크 6) — 끝난 일의 초록이
    # 내 차례의 호박·진행 중의 파랑보다 먼저 눈에 걸렸다. 산 세션이 붙은 회차 끝 행은 아직 움직일 수 있어 그대로 둔다
    # 이슈 없는 끝난 행은 프로세스가 남아 있어도 마친 일이다(이슈 #20052)
    done = row["bucket"] == "done" and (row["free"] or not (row.get("session") or {}).get("live"))
    # 최근 끝남 판정 행(`d`)은 제목 뒤에 리포트 칸·후속 줄이 서고(이슈 #2417 판단 19), 후속 줄이 서는 행(`has-fu`)은 폰에서
    # 셋째 줄만큼 높다. 꼬리는 `tail` 그대로다(#2415 꼬리를 다시 그리지 않는다)
    cls = ("wf-row" + (" done" if done else "") + (" d" if _recent_done(row) else "") + (" has-fu" if _has_fu(row) else "")
           + (" bad" if row.get("lead") == "bad" and not row.get("pending") else "") + (" au" if row.get("auto") and not row["free"] else ""))
    # 다시 챙길 날이 돌아온 행(이슈 #20147 판단 25) — 제목이 진하다
    cls += " rc" if row.get("rc") else ""
    cls += " lost" if row.get("lost") else ""              # 닿지 않는 PC 의 세션 — 흐린 글(이슈 #20676)
    cls += " wwait" if row.get("work_wait") else ""        # 「일 아직」 행 — 앞자리 시계를 흐리지 않는다(판단 45)
    # 내 차례·진행 중·최근 끝남 이슈 행은 폰에서 밀어 대화·정보 탭으로 간다(이슈 #2376 → #2417 판단 11·25). 대화 주소는 가장
    # 나중 세션 자리까지(`talk_href`). 세션을 띄운 적이 있는 행은 대기 행이어도 민다 — 누르면 대화인 행은 정보로, 누르면
    # 정보인 행(끝난 이슈)은 대화로 한 번에 가는 길이 밀기다(#20027 → #20145). 세션이 없던 대기 행·이슈 없는 행·정지 행은 안 민다
    go = (swipe_go_attrs(row["iid"], row.get("talk_href") or "")
          if not row["free"] and (row["bucket"] in GO_BUCKETS or had_session(row) or row.get("work_wait")) else "")
    tap = ' data-tap="talk"' if taps_talk(row) else ""
    lp, sheet = _sheet(row, token=token, now=now, names=names, rel=rel)
    # 열린 결정이 있는 행은 그 결정을 품은 이슈 번호를 싣는다 — 다른 탭의 「답함 · 보내는 중」 알약 자리(#20004 2.6)
    ask_n = None if row["free"] else _ask_iid(row)
    ask = f' data-ask-iid="{int(ask_n)}"' if ask_n is not None else ""
    hdl = pin_attr = ""
    if pin and not row["free"]:
        iid = int(row["iid"])
        pin_attr = f' data-pin-iid="{iid}"'
        hdl = (f'<span class="drag-h wf-pin-h" role="button" tabindex="-1" aria-label="차례 바꾸기 — 끌기"'
               f' data-iid="{iid}">{ui.icon("drag_indicator")}</span>')
    # 정리 칸의 행(이슈 #20179 판 5 작업 2) — 이슈 번호와 어느 칸의 행인지가 붙는다(고르는 판이 이 속성으로 행을 잡는다). 꼬리 앞에 제안·어긋남 글
    pick = (f' data-repo-iid="{int(row["iid"])}" data-repo-pick="{ui.esc(row["repo_pick"])}"' if row.get("repo_pick") else "")
    st = row_tail(row)
    tip = " · ".join(x for x in (_auto_plain(row), st_title(row)) if x)
    # 옆 칸 차례(이슈 #20361 판단 5) — 고정 행은 [펼침 칸 또는 빈 자리][본문 링크][손잡이][⋯], 그 밖은 [본문 링크][펼침 칸][⋯](⋯ 는 이슈 #20619). 손잡이가 링크 뒤로 가도
    # 링크 **밖** 형제라 끌기 끝의 손 떼기가 이슈 열기가 되지 않는다(`.drag-h` 라 시트·밀기 엔진도 거기서 시작하지 않는다)
    # 막는 이슈 밑 줄(`under`)로 이미 선 이슈는 펼친 자리에 또 싣지 않는다 — 펼치면 같은 이슈가 위아래로 두 번 선다. 시트의 「관련 이슈」는 그대로 다 싣는다
    beneath = {u["iid"] for u in row.get("under") or ()}
    opens = [it for it in rel if it["id"] not in beneath]
    side = _rel_cell(row, opens)
    lead_cell = (side or '<span class="wf-xs" aria-hidden="true"></span>') if hdl else ""
    cls += " pin" if hdl else ""
    return (f'<div class="{cls}"'
            f' data-nav-item data-key="{ui.esc(row["key"])}"{filter_attrs(row)}{" data-other" if _takes_other(row) else ""}'
            f'{go}{lp}{ask}{pin_attr}{sec_at}{pick}{" data-rel" if opens else ""}>'
            f'{lead_cell}<a class="wf-go" href="{ui.esc(ui.addr(href))}"{tap} data-nav-main title="{ui.esc(full)}">'
            f'<span class="wf-ic">{lead_mark(row)}</span>{stage_col(row)}{repo_cell(row) if names else ""}<span class="wf-t" data-lp-t data-wd-name>{head}</span>'
            f'{rep_cell(row)}{fu_line(row)}{said_html(row.get("said"))}'
            f'<span class="wf-st{" rc-fx" if row.get("rc_only") else ""}" data-lp-m title="{ui.esc(tip)}">{st}</span>{_out_cell(row, now)}{_cost(row)}{model_cell(row)}</a>'
            f'{hdl or side}{acts_cell(row, drag=bool(hdl))}{sheet}</div>{rel_html(row, opens)}'
            + "".join(under_html(u, token=token, now=now, names=names, by_iid=by_iid, parent=row["iid"]) for u in row.get("under") or ()))


def report_href(row):
    """그 행의 최신 리포트 주소 — 판의 「리포트」 줄과 같은 조건이다. 없으면 빈 글. 팀 이슈의 리포트는 팀 서버가 들어 주소가 없다."""
    a = row.get("action") or {}
    if row["free"]:
        return ""
    if not _team_dark(row) and int(row.get("rep_n") or 0):
        return f'/issues/{int(row["iid"])}/report/{int(row["rep_last"])}'
    return f'/issues/{a["report_iid"]}/report/{a["report"]}' if a.get("kind") == "report" else ""     # 사슬의 다른 구성원이 낸 리포트


def acts_cell(row, place="work", *, drag=False):
    """행 끝 ⋯(`rowacts.cell`, 이슈 #20619) — 이슈 번호가 없는 세션 행에는 없다. 「맡기기」 줄은 `row["give"]`(맡길 거리 모집단이고 세션을
    띄울 수 있음)가 선 행에만 선다."""
    if row["free"]:
        return ""
    import recheck
    st, iss = _iss_state(row) or "open", row.get("issue") or {}
    return rowacts.cell(row["iid"], place, was=st, closed=st == "done", give=bool(row.get("give")),
                        report=report_href(row), pinned=bool(row.get("pin")), wwas=row.get("wwas") or "",
                        day=recheck.day(iss["archived_until"]) if iss.get("archived_until") and recheck.on(iss) else "", drag=drag)


def _takes_other(row):
    """행 표식 `data-other` — 내 차례 칸에 섰지만 다른 칸이 세는 행(`_counts_in`). 화면 거르기가 이 표식으로 같은 셈을 한다."""
    return bool(row.get("other")) and (row.get("slot") or slot_of(row)) == "me"


def _head(row, n, title):
    """제목 칸의 글 — 번호 · 고정과 세션이 연 표지 · 제목. 표지가 번호 뒤라 번호가 모든 줄에서 한 자리에 선다."""
    return f'<span class="id">#{int(n)}</span> {pin_icon(row)}{auto_icon(row)}{ui.esc(title)}'


def pin_icon(row):
    """번호 바로 뒤 고정 표지 — 고정 행이 제 상태의 칸에 서니 행이 말한다. 「고정」 칸(짜임 `pins`)에 선 행은 칸 이름이 말하니 없다."""
    if not row.get("pin") or row.get("slot") == "pin":
        return ""
    return f'<span class="wf-pi" title="{PIN_NAME}" role="img" aria-label="{PIN_NAME}">{ui.icon("push_pin")}</span>'


def auto_icon(row):
    """번호 바로 뒤 세션이 연 표지(이슈 #20413) — 아이콘 하나, 뜻은 툴팁과 읽기 이름(「세션이 연 이슈 · #N 에서」). 세션이 연 행이 아니면
    빈 글. 꼬리에 글로 달던 「세션이 연」은 폰에서 빠지고 데스크톱에서는 꼬리 칸을 먹어 걷었다(결정 20413.1 — 글로 풀지 말고 아이콘으로)."""
    if row["free"] or not row.get("auto"):
        return ""
    tip = ui.esc(_auto_plain(row))
    return f'<span class="wf-au" title="{tip}" role="img" aria-label="{tip}">{ui.icon(AUTO_ICON)}</span>'


def _auto_si(row):
    """세션이 연 이슈 덧줄 — 「세션이 연 이슈 · #N 에서」(이슈 #20259 판단 11). 시트·오른쪽 판 머리는 행 꼬리를 싣지 않고 값 표가
    값을 들므로(이슈 #20284 S4) 값 표 바로 뒤에 한 줄로 둔다. 세션이 연 행이 아니면 빈 글."""
    am = auto_mark(row, link=True)
    return f'<p class="wf-si">{am}</p>' if am else ""


def _auto_plain(row):
    """꼬리 툴팁 머리 — 「세션이 연 이슈 · #N 에서」(`auto_mark` 의 글). 세션이 연 행이 아니면 빈 글."""
    return "" if row["free"] else re.sub(r"<[^>]+>", "", auto_mark(row))


GO_BUCKETS = ("me", "run", "done")       # 밀어 가기 행의 구획(이슈 #2417 판단 11)


# ── 관련 이슈 펼친 자리(이슈 #20284 2회차 R1 · R2-2~8·13·15) ──────────────────
# 관련 이슈 = 꼬리의 번호 뒤 이슈(막는 것·처음 이슈·남겨 둔 것)와 하위 이슈(`flow.kids_of` — 부모 칸 후속 + 부모 칸 없는 이어 생긴 이슈).
# 행 끝 펼침 칸(`.wf-xp`, 본문 링크 밖 형제 — 겹친 링크 금지)이 숨긴 펼친 자리(`.wf-rel`, 행 div 뒤 형제)를 편다. 펴고 접는 것은
# web/flow.js 몫이다. 자식 행은 그 이슈의 목록 행이 있으면 그 재료(표지·단계·꼬리·가는 곳)를 그대로 쓴다.

REL_WORD = {"block": BLOCKED_BY, "first": FIRST_WORD, "kid": "하위 이슈", "left": "남겨 둔 것", "kid_done": "끝난 하위 이슈"}
REL_HEAD = "관련 이슈 {n}건"
REL_LEFT = "남겨 둔 것 {n}건"
REL_DONE = "끝난 하위 이슈 {n}건"


def rel_items(row, by_iid):
    """행의 관련 이슈 [{"id", "kind", "row", "title", "state", "sess_n"}] — 차례는 막는 것 › 처음 이슈 › 하위 이슈(열린 것) › 남겨 둔 것 ›
    끝난 하위 이슈(R2-3). 같은 번호는 한 번(앞 갈래가 이긴다), 자기 자신은 뺀다. 막는 것·남겨 둔 것은 처음 이슈 행의 몫이고 구성원 행은
    처음 이슈를 싣는다(꼬리 `workspan.row_parts` 와 같은 갈래). by_iid: 이슈 id → 목록 행 — 있으면 `row` 와 제목·상태가 그 행 것이다.
    목록 행이 없는 막는 것·남겨 둔 것은 열린 이슈이고 제목은 하위 이슈 재료에 있을 때만 안다. sess_n 은 하위 이슈만 안다(그 밖은 None)."""
    iid = row.get("iid")
    if iid is None or row.get("free"):
        return []
    w, kids = row.get("work"), row.get("kids") or ()
    known = {k["id"]: k for k in kids}
    cands = []
    first = workspan.brief_first(w) if w else None
    if w and iid == first:
        cands += [("block", n, "open") for n in sorted(set(w["blocking"]))]
    elif w:
        cands.append(("first", first, workspan.first_state(w)))
    cands += [("kid", k["id"], k["state"]) for k in kids if k["state"] != "done"]
    if w and iid == first:
        cands += [("left", n, "open") for n in sorted(set(w["left"]))]
    cands += [("kid_done", k["id"], k["state"]) for k in kids if k["state"] == "done"]
    seen, out = {iid}, []
    for kind, n, state in cands:
        if n in seen:
            continue
        seen.add(n)
        r, k = by_iid.get(n), known.get(n) or {}
        title = r["title"] if r else k.get("title") or (workspan.first_title(w) if kind == "first" else "")
        out.append({"id": n, "kind": kind, "row": r, "title": title or "",
                    "state": (r.get("state") if r else "") or state or "", "sess_n": k.get("sess_n")})
    return out


def rel_count(items):
    """펼침 칸의 수 — 열린 관련 이슈 + 끝난 하위 이슈(R2-8), 곧 펼치면 서는 이슈 수."""
    return len(items)


def _kid_word(item):
    """목록 행이 없는 관련 이슈의 단계 낱말(고친 사실 3) — 닫혔으면 「닫힘」, 띄운 세션이 없으면 「시작 전」, 그 밖은 「단계 모름」."""
    if item.get("state") == "done":
        return WAIT_STAGE
    return issuestage.NOT_YET if item.get("sess_n") == 0 else issuestage.UNKNOWN


def _kid_href(item):
    """관련 이슈로 가는 곳 — 목록 행이 있으면 그 행을 누른 것과 같은 곳(`row_href`, R2-6), 없으면 그 이슈 정보."""
    return row_href(item["row"]) if item.get("row") is not None else f'/issues/{int(item["id"])}'


def kid_html(parent_iid, item):
    """펼친 자리의 자식 행 — `.wf-row.kid`(열쇠 `kid-<부모>-<번호>`, 판 주소는 `data-panel-iid` — 같은 이슈의 목록 행과 열쇠가 겹치지
    않게, 고친 사실 2) 안 본문 링크 하나(`_kid_row`). 부모 번호만 되풀이하는 꼬리 값은 뺀다. 목록 행이 있으면 그 행의 표지·단계·꼬리, 없으면 단계
    낱말(`_kid_word`)만이다. 길게 누름 시트는 늘 짧다 — 「대화 열기」·「정보 열기」 두 줄(채운 단추는 누름이 가는 쪽). 목록 행의 시트
    (`_sheet`)를 복제하면 같은 이슈의 결정 뿌리(`data-dp-root`)·폼이 문서에 둘 선다 — 결정 답·고정은 그 이슈의 목록 행이나 판에서 한다."""
    import rowpanel
    n, p, r = int(item["id"]), int(parent_iid), item.get("row")
    title, href = item.get("title") or "", _kid_href(item)
    if r is not None:
        mark, stage, tail = lead_mark(r), stage_col(r), row_tail(r, skip=p)
        talk, tap = _talk(r), ' data-tap="talk"' if taps_talk(r) else ""
    else:
        mark, tail, tap, talk = "", "", "", f"/issues/{n}/talk"
        stage = f'<span class="wf-sg">{stage_bar(None)}<b class="wf-sw m">{ui.esc(_kid_word(item))}</b></span>'
    head = f'<span class="id">#{n}</span> {ui.esc(title)}'.rstrip()
    word = "" if item["kind"] in ("left", "kid_done") else REL_WORD[item["kind"]]      # 접이 머리 밑 줄은 머리가 이미 말한다
    to_talk = "/talk" in href
    talk_line = _la("talk", talk, ui.icon("forum"), TALK_OPEN, attrs=" data-wf-pri" if to_talk else "")
    info_line = _la("info", f"/issues/{n}{_info_mark()}", ui.icon("article"), INFO_OPEN, attrs="" if to_talk else " data-wf-pri")
    lines, pri = (info_line, talk_line) if to_talk else (talk_line, info_line)
    return _kid_row(f'<div class="wf-row kid" data-nav-item data-key="kid-{p}-{n}" data-panel-iid="{n}" data-lp>', href, f"#{n} {title}".rstrip(),
                    mark, stage, head, tail, rowpanel.acts(lines, pri), word=word, tap=tap)


def _kid_row(open_div, href, full, mark, stage, head, tail, sheet, *, word="", tap="", tip="", said="", acts=""):
    """하위 줄의 몸 — 표지 · 번호와 제목 · 관계 낱말 · 단계 · 꼬리. 펼친 자리(`kid_html`)와 막는 이슈 밑 줄(`under_html`)이 같이 쓴다. 관계 낱말
    (`.wf-kr`)은 제목 글에 안 섞는다 — 낱말 길이가 번호의 자리를 민다. 「처음 이슈」만 진하다(`up`) — 하위가 아니라 이 이슈가 갈라져 나온 곳이다."""
    rel = f'<span class="wf-kr{" up" if word == FIRST_WORD else ""}">{word}</span>' if word else ""
    return (f'{open_div}<a class="wf-go" href="{ui.esc(ui.addr(href))}"{tap} data-nav-main title="{ui.esc(full)}">'
            f'<span class="wf-ic">{mark}</span><span class="wf-t" data-lp-t data-wd-name>{head}</span>{rel}{stage}{said}'
            f'<span class="wf-st" data-lp-m{tip}>{tail}</span></a>{acts}{sheet}</div>')


UNDER_WORD = "기다림"                   # 막는 이슈 밑 줄의 관계 이름 — 위 이슈가 끝나기를 기다린다


def under_html(row, *, token="", now=None, names=False, by_iid=None, parent=None):
    """막는 이슈 바로 밑 줄(짜임 `under`, 이슈 #20619) — 자식 행 꼴(`_kid_row`)이고 `data-under` 를 단다. 화면 거르기는 이 표식이 있는 행을 거르되 칸
    수에는 안 센다. 펼친 자리의 자식 행과 달리 이 이슈가 목록에 서는 하나뿐인 자리라 열쇠가 제 것(`issue-<번호>`)이고(판, `#sel=`, 갱신 뒤 고른 행이
    그대로 산다) 시트와 ⋯ 도 목록 행과 같다(펼친 자리의 자식 행에는 ⋯ 가 없다). 고정한 이슈는 핀이 서지만 손잡이는 없다 — 자리를 막는 이슈가 정한다.
    parent: 바로 위 줄의 이슈 번호 — 꼬리에서 그 번호만 되풀이하는 값을 뺀다."""
    n, title = int(row["iid"]), row["title"]
    cls = ("wf-row kid wf-under" + (" done" if row["bucket"] == "done" and not (row.get("session") or {}).get("live") else "")
           + (" wwait" if row.get("work_wait") else "") + (" bad" if row.get("lead") == "bad" and not row.get("pending") else "")
           + (" lost" if row.get("lost") else ""))
    lp, sheet = _sheet(row, token=token, now=now, names=names, rel=rel_items(row, by_iid or {}))
    ask_n = _ask_iid(row)
    ask = f' data-ask-iid="{int(ask_n)}"' if ask_n is not None else ""
    tip = " · ".join(x for x in (_auto_plain(row), st_title(row)) if x)
    return _kid_row(f'<div class="{cls}" data-nav-item data-key="{ui.esc(row["key"])}" data-under{filter_attrs(row)}{lp}{ask}>',
                    row_href(row), f"#{n} {title}", lead_mark(row), stage_col(row), _head(row, n, title), row_tail(row, skip=parent), sheet,
                    word=UNDER_WORD, tap=' data-tap="talk"' if taps_talk(row) else "", tip=f' title="{ui.esc(tip)}"' if tip else "",
                    said=said_html(row.get("said")), acts=acts_cell(row))


def _rel_fold(iid, kind, word, its, open_=False):
    """펼친 자리의 둘째 층 — 접이 줄 단추(`.wf-rel-fold`, 이름 `data-fold`)와 바로 뒤 자식 행 묶음(`.wf-rel-l`). 여닫기는 web/flow.js `foldSet`."""
    if not its:
        return ""
    return (f'<button type="button" class="wf-rel-fold" data-fold="{kind}" aria-expanded="{"true" if open_ else "false"}">{ui.icon("expand_more")}'
            f'<span>{word.format(n=len(its))}</span></button>'
            f'<div class="wf-rel-l"{"" if open_ else " hidden"}>{"".join(kid_html(iid, it) for it in its)}</div>')


def rel_html(row, items):
    """숨긴 펼친 자리 — `<div class="wf-rel" id="rel-<iid>" hidden data-rel-of="<iid>">`. 열린 관련 이슈는 자식 행, 「남겨 둔 것 n건」과
    「끝난 하위 이슈 n건」은 한 줄 뒤 숨긴 둘째 층(R2-4 — 접기는 두 층까지)이고 둘 다 제자리에서 펴진다(이슈 #20564 — 전에는 끝난 쪽이 계보
    카드로 가는 링크라 목록에서 펼 길이 없었다). 끝난 하위 이슈뿐이면 처음부터 펴 둔다 — 펼쳤는데 접힌 줄 하나만 서지 않게. 관련 이슈가 없으면 ''."""
    if not items:
        return ""
    iid = int(row["iid"])
    opens = "".join(kid_html(iid, it) for it in items if it["kind"] in ("block", "first", "kid"))
    lefts, dones = ([it for it in items if it["kind"] == k] for k in ("left", "kid_done"))
    h = opens + _rel_fold(iid, "left", REL_LEFT, lefts) + _rel_fold(iid, "done", REL_DONE, dones, open_=not opens and not lefts)
    return f'<div class="wf-rel" id="rel-{iid}" hidden data-rel-of="{iid}">{h}</div>'


def _rel_cell(row, items):
    """행 끝 펼침 칸(R1) — 본문 링크 다음 형제 단추. 관련 이슈가 없으면 ''."""
    if not items:
        return ""
    n, iid = rel_count(items), int(row["iid"])
    say = ui.esc(f"{REL_HEAD.format(n=n)} 펼치기")
    return (f'<button type="button" class="wf-xp" aria-expanded="false" aria-controls="rel-{iid}" aria-label="{say}"'
            f' title="{say}">{ui.icon("expand_more")}<span>{n}</span></button>')


def rel_group(row, items):
    """시트·판 값 표 뒤 「관련 이슈 n건」 묶음(R2-13) — 행에서 접어도 같은 목록을 본다. 줄마다 번호(그 이슈로 가는 링크, 자식 행과 같은
    곳) · 제목 · 갈래 이름, 끝난 하위 이슈도 줄로 선다(이슈 #20564). 접지 않는다 — 목록 안에 열린 `<details>` 가 있으면
    30초 갱신이 바쁨으로 읽고 물러선다(web/flow.js `busy`). 시트는 이 덩이를 복제하므로 자식 행(열쇠·시트 재료)은 싣지 않는다."""
    if not items:
        return ""
    lines = "".join(f'<a class="wf-vrl" href="{ui.esc(ui.addr(_kid_href(it)))}"><span class="id">#{int(it["id"])}</span>'
                    f' {ui.esc(it["title"])}{_gloss(REL_WORD[it["kind"]])}</a>' for it in items)
    return f'<div class="wf-vrel"><h3 class="wf-vrh">{REL_HEAD.format(n=rel_count(items))}</h3>{lines}</div>'


def repo_cell(row):
    """「전체」 목록의 저장소 이름 칸(이슈 #20179 판 4 — r1 판단 15·16, r2 판단 56·59). 데스크톱은 단계 낱말 다음 112px 칸, 좁은 꼴(목록 900 밑)은
    1줄 제목 앞 짧은 글자다(CSS, 결정 20284.7). 이름은 `scope.name`(표시줄·고르개와 같은 이름). 「안 정함」은 경고색 굵게(`.un`) — 상태가 아니라 소속
    이름이라 아이콘은 없다. 이슈 없는 줄은 이슈의 꼬리표 판정이 아니라 폴더 판정이라 「<저장소> 폴더」(판단 56), 폴더를 못 읽었으면
    「폴더 모름」이다. 범위를 모르는 이슈 행(재료에 `repo_of` 가 없던 행)은 빈 칸 — 「전체」라고 적지 않는다."""
    un = " un" if not row["free"] and row.get("repo") == "" else ""
    return f'<span class="wf-rp{un}">{ui.esc(_repo_text(row))}</span>'


def _repo_text(row):
    """저장소 이름 칸과 값 표 「저장소」 줄의 글(`repo_cell`) — 범위를 모르는 이슈 행은 ''."""
    import repos
    import scope
    key = row.get("repo")
    if row["free"]:
        return scope.name(key or repos.NO_ISSUE) + ("" if key in (None, repos.NO_ISSUE) else " 폴더")
    return "" if key is None else scope.name(key)


def taps_talk(row):
    """대화가 먼저인 이슈 행인가(이슈 #20145 판단 3) — 산 세션이 있거나, 안 끝났고 세션을 띄운 적이 있다. 끝난 이슈는 산 세션이 있을 때만
    대화다(이슈 #20090, 사람 말 「끝난 이슈는 정보」). 산 판정은 행 세션의 `live`(대화 탭의 산 점과 같은 `agents` 조회)다. 답할 결정은 보지
    않는다 — 그것은 `row_href` 가 먼저 본다."""
    return not row["free"] and (bool((row.get("session") or {}).get("live"))
                                or (row.get("state") != "done" and had_session(row)))


def had_session(row):
    """세션을 한 번이라도 띄운 이슈 행 — 폰에서 밀어 대화·정보로 가는 행(이슈 #20027). `sess_n` 은 이 관제소가 띄운 것만
    센다 — 다른 사람의 관제소에서만 돈 팀 이슈는 여기서 열 대화가 없다(이슈 #20145 판단 38)."""
    return not row["free"] and int(row.get("sess_n") or 0) > 0


def _info_mark():
    """정보를 고른 링크의 표지(`talkview.INFO_MARK`, 이슈 #20090) — 산 세션 이슈의 정보 면이 대화로 넘기지 않는다."""
    import talkview
    return talkview.INFO_MARK


def _talk(row):
    return row.get("talk_href") or f'/issues/{row["iid"]}/talk'


# ── 동작 판과 폰 시트의 줄(이슈 #20145 1회차 4.3절) ───────────────────────────
# 줄 하나가 요소 하나(`<a>`·`<form>`·`<details>`)이고 `data-pl` 이 그 열쇠다. 열쇠 하나가 줄 둘을 낼 수도 있다(예약 변경과 지금 띄우기).
# 폰 시트는 공통 엔진이 줄마다 복제한다(web/swipe.js — 단추와 링크의 class 는 엔진 것으로 바뀐다).

LINE_GROUP = {"talk": 2, "open": 2, "info": 2, "perm": 2, "rep": 2, "seen": 2, "unseen": 2, "diag": 3, "resv": 3, "launch": 3, "merge": 3, "mqrepair": 3, "code": 3, "lower": 3, "restore": 3,
              "move": 4, "pin": 4, "asker": 4, "next": 4, "recheck": 4, "archive": 4, "state": 4, "edit": 4, "log": 4, "done": 5, "rcdone": 4, "stop": 5,
              "wend": 4, "wdays": 4, "wjob": 4, "wskip": 4, "wstop": 5}
MQ_REPAIR_LINE = "머지 큐 수리 보기"      # 머지 큐 수리 중인 이슈 행의 줄(이슈 #20277) — 그 요청 행 `/merge#mq<큐 번호>` 로 간다
TALK_OPEN, INFO_OPEN = "대화 열기", "정보 열기"
DONE_LINE = "완료로 — 이슈를 닫는다"
MINE_DONE, REOPEN = "완료", "다시 열기"     # 「내가 할 일」 행 판의 채운 단추(이슈 #20152 판 1 — 1회차 판단 39·51)
MOVE_LINE = "옮기기"                       # 「내가 할 일」 행의 갈래·고정 옮기기 줄(r2 판단 20)
WEEK_END, WEEK_SKIP, WEEK_DAYS, WEEK_JOB = "이번 차례 끝", "이번은 건너뛰기", "매주", "초안"   # 「내가 할 일」 매주 하는 일의 줄(이슈 #20152 판 3)
WEEK_OPEN, WEEK_STOP = "초안 열기", "반복 그만두기 — 이슈를 닫는다"
SEEN_LINE, UNSEEN_LINE = "봤음", "안 봄으로"     # 안 본 리포트 표지를 지우고 되돌리는 줄(1회차 4.2·4.3절)
LOG_LINE = "기록 쓰기"
LOG_LIVE = "세션에는 안 간다"
BRANCH_CODE = "브랜치 코드"                # 줄 이름 — 묶음(`links.branch_entries`)의 「코드」는 글만 보면 무엇의 코드인지 모른다
_NAV = ' data-nav-item tabindex="0"'      # 판의 줄은 j·k 가 걷는 항목이다. 폰 시트와 목록 행의 숨은 줄에는 안 단다


def _small(text):
    return f"<small>{ui.esc(text)}</small>" if text else ""


def _la(key, href, icon_html, label, *, nav="", right="", attrs=""):
    """링크 줄. right: 오른쪽 흐린 덧글 — 자리가 모자라면 덧글이 먼저 준다."""
    return (f'<a data-pl="{key}"{attrs}{nav} href="{ui.esc(ui.addr(href))}">{icon_html} '
            f'<span class="g">{ui.esc(label)}</span>{_small(right)}</a>')


def _lf_name(label, right):
    """폼 줄 이름 — 덧글이 있으면 `<span class="g">` 로 싼다. 명령 팔레트(web/palette.js)가 시트 줄의 `.g` 만 이름으로 읽어
    덧글(「「세션이 연」 표기를 뗀다」 등)이 이름에 붙지 않는다(`_la` 와 같은 꼴, 이슈 #20259 판 C)."""
    return f'<span class="g">{ui.esc(label)}</span>' if right else ui.esc(label)


def _lf(key, path, token, icon_html, label, *, nav="", fields=(), confirm="", back="/issues", attrs="", right=""):
    """폼 줄 — 폼 하나에 단추 하나. attrs: 폼에 더 다는 속성(web/flow.js 가 판에서 JSON 으로 낼 때 읽는다). right: 단추 안 오른쪽 흐린 덧글."""
    return (f'<form data-pl="{key}" action="{ui.esc(ui.addr(path))}" method="post"{attrs}{_confirm(confirm)}>'
            + ui.hidden("token", token) + ui.hidden("back", back) + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<button type="submit"{nav}>{icon_html} {_lf_name(label, right)}{_small(right)}</button></form>')


def _lk(key, icon, label, why):
    """잠근 줄 — 누를 수 없는 단추와 그 까닭."""
    return (f'<div data-pl="{key}" class="wf-lk"><button type="button" disabled title="{ui.esc(why)}">{ui.icon(icon)} {_lf_name(label, why)}{_small(why)}</button></div>')


def _ls(key, path, token, icon_html, label, name, options, go, *, nav="", attrs="", fields=(), tail=""):
    """고르는 줄 — 이름, 고르는 칸, 실행 단추. 단추를 눌러야 바뀐다. 폼의 `aria-label` 은 검색 창의 「이 행」 동작 이름 앞에도 선다(web/palette.js).
    fields: 더 싣는 숨은 칸 `(이름, 값)`(매주 줄의 `do`·`was`). tail: 단추 뒤에 폼 안으로 들이는 덧줄 HTML(매주 「초안」 어긋남 줄)."""
    return (f'<form data-pl="{key}" class="wf-ls2" aria-label="{label}" action="{ui.esc(ui.addr(path))}" method="post"{attrs}>'
            + ui.hidden("token", token) + ui.hidden("back", "/issues") + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<span class="nm">{icon_html} {label}</span><select name="{name}" aria-label="{label}">{options}</select>'
              f'<button type="submit"{nav}>{go}</button>{tail}</form>')


def _iss_state(row):
    return (row.get("issue") or {}).get("state") or ""


def _live_sess(row):
    return bool((row.get("session") or {}).get("live"))


def wants_diag(row):
    """판이 진단(`next_view.render_diag_for`)을 싣는 행인가 — 멈춤, 띄울 차례, 닫을 차례, 예약. 흐름이 이미 아는 갈래로만 정하고, 세션 목록을
    모으는 중인 행은 아직 모른다."""
    return (not row["free"] and not row.get("pending") and _iss_state(row) != "done"
            and bool(row.get("now") in ("stall", "resv") or row.get("turn") or row.get("round_said")))


ACCT_HREF = "/infra/claude"                 # 계정 화면(`statusbar` 계정 칸과 같은 자리)


def _lim_lines(row, nav):
    """한도 행의 이동 줄 둘(이슈 #20290 시안 판단 32) — 「계정 화면」과 「자동 깨우기 설정」(설정 화면의 `launch.limit_wake` 칸). 「지금 깨우기」·
    판 안 켬끔은 없다 — 여유 없이 깨우면 곧 다시 서고, 끄기는 이 머신 모든 세션에 닿는 설정이다. [대화]는 공통 줄(`talk`)이다."""
    if not row.get("lim"):
        return
    import defaults
    yield "acct", _la("acct", ACCT_HREF, ui.icon("swap_horiz"), "계정 화면", nav=nav)
    yield "wakeset", _la("wakeset", f"/settings#set-{defaults.form_name('launch.limit_wake')}", ui.icon("tune"),
                         "자동 깨우기 설정", nav=nav)


def _talk_line(key_attrs, row, nav):
    return _la("talk", _talk(row), ui.icon("forum"), TALK_OPEN, nav=nav, attrs=key_attrs)


def _info_line(key_attrs, row, nav):
    return _la("info", f'/issues/{row["iid"]}{_info_mark()}', ui.icon("article"), INFO_OPEN, nav=nav, attrs=key_attrs)


def panel_primary(row, *, token=""):
    """맨 아래 채운 단추 (열쇠, HTML) — 밀어 두지 않은 결정이 있으면 「답하기」(`answer`), 「내가 할 일」 행이면 「완료」(`done`, 닫힌 행은
    「다시 열기」 `reopen`, 매주 하는 일은 「이번 차례 끝 · 다음 …」 `wend`, 초안이 왔으면 「초안 열기」 `wdraft` — 판 3), 그 밖은 행이 가는 곳(`talk`·`info`, 이슈 없는 세션은 세션 목록 `sess`). 진단의 첫 단추나 편 밀어 둔 결정이 그 자리를 이어받는 것은 web/flow.js `prim` 이 정한다. 결정 재료는 `row["board"]`
    (`_attach_boards`)다."""
    if row["free"]:
        return "sess", _la("sess", row_href(row), ui.icon("format_list_bulleted"), "세션 목록에서 보기", attrs=" data-wf-pri")
    if row.get("ask_iid") and row.get("board"):
        import decision_panel
        d = row["board"]
        return "answer", decision_panel.go(int(d["issue"]["id"]), d["rows"])
    if tab_of(row) == mine.TAB:
        # 「내가 할 일」 행(이슈 #20152 판 1) — 다음에 할 일은 끝내기다. 닫힌 행은 「다시 열기」(`data-pl="state"` 라 web/flow.js 가
        # `undo_any` 로 보내 10초 되돌리기가 선다, 1회차 판단 51). 둘 다 #20145 의 `/issues/<id>/state` JSON 길을 그대로 탄다
        iid, st = int(row["iid"]), _iss_state(row) or "open"
        if st == "done":
            return "reopen", _lf("state", f"/issues/{iid}/state", token, ui.icon("undo"), REOPEN, fields=(("state", "open"),),
                                 attrs=_was(st) + " data-wf-pri")
        wk = row.get("week") if _weekly_ok(row) else None
        if wk:                                              # 매주 하는 일(판 3) — 바닥은 초안 열기(`ready`) 또는 이번 차례 끝, 이슈는 안 닫는다
            s = wk.get("st") or {}
            if s.get("k") == "ready" and s.get("rid"):
                return "wdraft", _la("wdraft", f'/issues/{iid}/report/{int(s["rid"])}', ui.icon("description"), WEEK_OPEN, attrs=" data-wf-pri")
            nxt = _week_next(wk)
            return "wend", _week_end(iid, token, wk, WEEK_END + (f" · 다음 {nxt}" if nxt else ""), attrs=" data-mw data-wf-pri")
        return "done", _lf("done", f"/issues/{iid}/state", token, ui.icon("check"), MINE_DONE, fields=(("state", "done"),),
                           attrs=_was(st) + " data-wf-pri")
    if taps_talk(row) or (row.get("action") or {}).get("kind") == "perm":
        return "talk", _talk_line(" data-wf-pri", row, "")
    return "info", _info_line(" data-wf-pri", row, "")


def panel_lines(row, *, token="", phone=False, now=None):
    """판과 폰 시트가 함께 쓰는 줄 [(열쇠, HTML)] — 4.3절의 차례. 조건이 안 맞는 줄과 채운 단추가 된 줄(`panel_primary`)은 없다.
    phone: 폰 시트 몫 — 「기록 쓰기」를 뺀다(판단 39). 팀 이슈의 리포트는 팀 서버가 들어 줄이 없다."""
    nav = "" if phone else _NAV
    a, pri = row.get("action") or {}, panel_primary(row, token=token)[0]
    out = []

    def add(key, html):
        if html:
            out.append((key, html))

    if not row["free"] and pri != "talk" and (had_session(row) or _live_sess(row)):
        add("talk", _talk_line("", row, nav))
    if not row["free"] and pri != "info":
        add("info", _info_line("", row, nav))
    for key, html in _lim_lines(row, nav):
        add(key, html)
    if a.get("kind") == "perm":
        import sessionlist as sl
        add("perm", _la("perm", a["href"], ui.icon(sl.PERM_ICON), sl.PERM_LABEL, nav=nav))
    if row["free"]:
        import flow
        import sessionlist as sl
        sess = {**(row.get("session") or {}), "title": row["title"]}
        add("open", sl.open_form(sess, token, attrs=' data-pl="open"').replace('<button type="submit"', f'<button type="submit"{nav}', 1))
        form = sl.stop_form(sess, token, back=flow.BACK, now=now)
        add("stop", form.replace("<form ", '<form data-pl="stop" ', 1).replace('<button type="submit"', f'<button type="submit"{nav}', 1))
        return out
    iid, iss, st = int(row["iid"]), row.get("issue") or {}, _iss_state(row)
    n_rep = 0 if _team_dark(row) else int(row.get("rep_n") or 0)
    if n_rep:
        add("rep", _la("rep", f'/issues/{iid}/report/{int(row["rep_last"])}', ui.icon("description"), row.get("rep_title") or "리포트",
                       nav=nav, right=f"리포트 {n_rep:,}개 중 최신" if n_rep > 1 else "리포트"))
    elif a.get("kind") == "report":                          # 사슬의 다른 구성원이 낸 리포트 — 주소는 그 이슈 아래다
        add("rep", _la("rep", f'/issues/{a["report_iid"]}/report/{a["report"]}', ui.icon("description"), "최신 결과 리포트", nav=nav))
    if row.get("promoted_from"):                              # 팀으로 올리기 전 개인 이슈(이슈 #20404) — 목록에는 행이 없다
        old = int(row["promoted_from"])
        add("promoted", _la("promoted", f"/issues/{old}", ui.icon("history"), f"올리기 전 개인 이슈 #{old}", nav=nav))
    for key, html in _seen_lines(row, token, nav, has_rep=any(k == "rep" for k, _h in out)):
        add(key, html)
    for f in () if row.get("team") else row.get("fups") or ():
        add(f'fu-{int(f["id"])}', _fu_line(f, nav))
    for key, html in _session_lines(row, token, nav, now or dt.datetime.now()):
        add(key, html)
    for key, html in _low_lines(row, iid, st, token, nav):
        add(key, html)
    weekly = pri in ("wend", "wdraft")                       # 「내가 할 일」 매주 하는 일(판 3) — 이슈를 닫는 길은 `wstop` 하나
    wl = _week_lines(row, token, nav, pri) if _weekly_ok(row) else {}
    add("wend", wl.get("wend"))                              # 초안이 왔을 때만(바닥이 「초안 열기」라 「이번 차례 끝」이 줄로 선다)
    add("move", _move_line(row, nav))
    for k in ("wdays", "wjob", "wskip"):
        add(k, wl.get(k))
    add("pin", _pin_form(row, token, nav))
    add("asker", _asker_form(row, token, nav))
    if st in ("open", "doing"):                              # 보류·완료는 서버(`issues.handle_next`)가 안 받는다
        add("next", _lf("next", f"/issues/{iid}/next", token, ui.icon("skip_next"), "다음으로", nav=nav))
    import recheck
    rc_on = recheck.on(iss)
    for key, html in _rc_lines(row, iid, iss, st, token, nav):
        if key == "rcdone" and (pri == "done" or weekly):    # 「내가 할 일」은 바닥 「완료」 하나(매주는 `wstop` 하나)가 닫는 길이다(이슈 #20152 판 1·3)
            continue
        add(key, html)
    if st != "done" and not rc_on:                           # 날짜가 걸린 이슈에는 보관이 안 선다(이슈 #20147 판단 3·14)
        add("archive", _archive_line(iid, iss, token, nav))
    add("state", _state_line(iid, st, token, nav))
    add("edit", _edit_line(iid, iss, nav))
    if not phone:
        add("log", _log_line(token, iid, _live_sess(row), nav))
    if weekly:
        add("wstop", wl.get("wstop"))
    elif st != "done" and not row.get("rc_only") and pri != "done":   # 챙길 차례뿐인 행은 「완료로」(`rcdone`), 「내가 할 일」은 바닥이 그 자리다
        add("done", _lf("done", f"/issues/{iid}/state", token, ui.icon("check"), DONE_LINE, nav=nav, fields=(("state", "done"),),
                        attrs=_was(st)))
    return out


LOWER_LINE, RESTORE_LINE = "낮추기", "되돌리기"


def _low_lines(row, iid, st, token, nav):
    """이슈 낮추기·되돌리기 줄(이슈 #20268) — 낮춘 이슈(`row["low"]`)는 「되돌리기」, 세션이 돈 적 있는 열린 이슈는 「낮추기」(브라우저 확인을
    거친다). 닫힌 이슈·「내가 할 일」 행·세션이 한 번도 안 돈 이슈는 낮추기가 없다 — 낮출 실행이 없다(닫힌 이슈의 낮춤은 지키는 스레드가
    스스로 푼다). 둘 다 보통 폼 POST + 302 다(web/flow.js `ACTS` 밖)."""
    import issuelow
    lower = not row.get("low")
    pcs = [row["pc"]] if lower and row.get("pc") and _live_sess(row) else row.get("low_pcs") or []      # 끝난 세션의 PC 는 막지 않는다 — 다음에 뜨는 것을 낮춘다
    whys = [pcmark.talk_why(pc) for pc in pcs]
    if whys and all(whys):                                   # 닿지 않는 PC 에는 부탁할 수 없다 — 한 일로 적히지 않게 줄을 잠근다
        if not lower or st != "done" and tab_of(row) != mine.TAB:
            yield ("lower", _lk("lower", "trending_down", LOWER_LINE, whys[0])) if lower else ("restore", _lk("restore", "undo", RESTORE_LINE, whys[0]))
        return
    if not lower:
        yield "restore", _lf("restore", f"/issues/{iid}/restore", token, ui.icon("undo"), RESTORE_LINE, nav=nav,
                             right="낮춘 이슈 — CPU 를 원래대로")
    elif st != "done" and tab_of(row) != mine.TAB and (had_session(row) or _live_sess(row)):
        yield "lower", _lf("lower", f"/issues/{iid}/lower", token, ui.icon("trending_down"), LOWER_LINE, nav=nav,
                           confirm=issuelow.LOWER_CONFIRM)


def _weekly_ok(row):
    """매주 묶음(`wdays`·`wjob`·`wskip`·`wstop`)이 서는 행인가 — 「내가 할 일」 탭의 열린 직접 이슈. 팀 이슈·닫힌 이슈·그 밖 탭 행·item(`mb`)이 안 실린 행은
    아니다(싣기가 터졌으면 판은 지금처럼 「완료」 하나다)."""
    mb = row.get("mb")
    return (bool(mb) and not row["free"] and not mb.get("closed") and not mb.get("team") and not row.get("team")
            and _iss_state(row) != "done" and tab_of(row) == mine.TAB)


def _week_next(wk):
    """다음 차례 글 「12/17(목)」, 못 셌으면 빈 글 — 날짜는 그릴 때 실어 둔 `wk["next"]`(`YYYY-MM-DD`)."""
    try:
        return mine.md(dt.date.fromisoformat(str(wk.get("next") or "")[:10]))
    except ValueError:
        return ""


def _week_form(key, iid, token, do, was, inner, *, cls, label):
    """매주 요일 줄의 폼 — `POST /issues/<번호>/week`, 숨은 칸 `do`·`was`, 표식 `data-mw`(web/mineweek.js 가 제출을 가로챈다)."""
    return (f'<form data-pl="{key}" class="{cls}" role="group" aria-label="{label}" action="{ui.esc(ui.addr(f"/issues/{iid}/week"))}"'
            f' method="post" data-mw>' + ui.hidden("token", token) + ui.hidden("back", "/issues") + ui.hidden("do", do)
            + ui.hidden("was", was) + inner + "</form>")


def _week_end(iid, token, wk, label, *, nav="", attrs=" data-mw"):
    """「이번 차례 끝」 폼 하나(`do=end`) — 바닥 단추·줄·펼친 메모 곁이 같은 꼴을 쓴다."""
    return _lf("wend", f"/issues/{iid}/week", token, ui.icon("check"), label, nav=nav, fields=(("do", "end"), ("was", wk.get("was") or "")),
               attrs=attrs)


def _week_jobs_options(wk, iid):
    """초안 작업 고르개의 선택지(판 3 계획이 정한 것 9) — 「없음 — 직접 쓴다」, 켜진 작업, 꺼진 작업(`disabled`), 열린 다른 이슈가 쥔 작업(`disabled`).
    이 이슈가 쥔 작업이 목록에 없으면(선언에서 사라짐) 꺼진 것으로 끼운다."""
    import mineweek
    cur, taken = wk.get("job") or "", wk.get("taken") or {}
    jobs = list(wk.get("jobs") or ())
    if cur and all(j["key"] != cur for j in jobs):
        jobs.append({"key": cur, "name": wk.get("job_name") or cur, "on": False, "when": ""})
    out = f'<option value=""{"" if cur else " selected"}>{ui.esc(mineweek.JOB_NONE)}</option>'
    for j in jobs:
        held = taken.get(j["key"])
        if not j["on"]:
            text, dis = f'{j["name"]} · {mineweek.JOB_OFF}', " disabled"
        elif held is not None and held != iid:
            text, dis = f'{j["name"]} · {mineweek.JOB_TAKEN.format(iid=held)}', " disabled"
        else:
            text, dis = j["name"] + (f' · {j["when"]}' if j.get("when") else ""), ""
        out += f'<option value="{ui.esc(j["key"])}"{" selected" if j["key"] == cur else ""}{dis}>{ui.esc(text)}</option>'
    return out


def _week_lines(row, token, nav, pri):
    """매주 하는 일의 줄 {열쇠: HTML}(판 3 계획이 정한 것 9, 선행 점검 F13) — `wend`(초안이 왔을 때만)·`wdays`·`wjob`·`wskip`·`wstop`.
    반복이 없는 행(`row["week"]` 없음)에는 `wdays`(켜는 줄)만 선다. `wjob` 은 반복이 걸렸고 켜진 저장소가 있을 때(`wk["jobs"]` 가 None 아님).
    폼마다 `data-mw` 와 `do`·`was` 숨은 칸이고 JS 가 없어도 낸다."""
    import mineweek
    iid, st, wk = int(row["iid"]), _iss_state(row), row.get("week")
    was = (wk or {}).get("was") or mineweek.was_of((row.get("issue") or {}).get("due"), st, None)
    days = (wk or {}).get("days") or ""
    btns = "".join(f'<button type="submit" name="day" value="{c}" aria-pressed="{"true" if c in days else "false"}"{nav}>{c}</button>'
                   for c in mineweek.buttons(days))
    out = {"wdays": _week_form("wdays", iid, token, "day", was,
                               f'<span class="nm">{ui.icon("repeat")} {WEEK_DAYS}</span><span class="mb-to">{btns}</span>',
                               cls="mb-mvl mw-days", label=WEEK_DAYS)}
    if not wk:
        return out
    if pri == "wdraft":
        out["wend"] = _week_end(iid, token, wk, WEEK_END, nav=nav)
    if wk.get("jobs") is not None:
        found = next((j for j in wk["jobs"] if j["key"] == wk.get("job")), None)
        why = mineweek.mismatch(days, found["scheds"]) if found else ""
        out["wjob"] = _ls("wjob", f"/issues/{iid}/week", token, ui.icon("description"), WEEK_JOB, "job", _week_jobs_options(wk, iid), "바꾸기",
                          nav=nav, attrs=" data-mw", fields=(("do", "job"), ("was", was)),
                          tail=f'<small class="mw-note">{ui.esc(why)}</small>' if why else "")
    out["wskip"] = _lf("wskip", f"/issues/{iid}/week", token, ui.icon("arrow_right_alt"), WEEK_SKIP, nav=nav,
                       fields=(("do", "skip"), ("was", was)), attrs=" data-mw")
    out["wstop"] = _lf("wstop", f"/issues/{iid}/state", token, ui.icon("stop_circle"), WEEK_STOP, nav=nav, fields=(("state", "done"),),
                       attrs=_was(st))
    return out


def _seen_lines(row, token, nav, *, has_rep):
    """「봤음」·「안 봄으로」(1회차 4.2·4.3절) — 안 본 리포트가 있는 행(`row["unseen"]`, `_attach_unseen`)은 「봤음」 하나(첫 안 본 이슈에
    `POST /issues/<번호>/seen`). 팀 행이 아닌 이슈 행에는 숨긴 「안 봄으로」(`undo=1`, 빈 `prev`)가 늘 그 뒤에 선다 — 사슬에서 앞
    구성원을 본 뒤 다음 구성원의 「봤음」이 서도, 앞 구성원만 리포트를 내 대표 행에는 리포트 줄도 「봤음」도 없게 돼도 앞 구성원을
    되돌릴 자리가 남는다(머지 전 리뷰 — 사슬 A(리포트)→B(리포트 없음)에서 「봤음」 뒤 판을 다시 받으면 줄이 사라졌다). 그 탭에서 「봤음」을
    누른 적이 있으면 web/flow.js 가 판·시트를 채울 때 펴고 `prev` 와 보낼 곳을 채운다(`wd:seen:<행 번호>`). 다른 탭과 그 기록이 없는
    탭에서는 숨은 채다. `data-wf-off` 는 폰 시트 엔진이 복제본의 `hidden` 을 떼도 숨게 하는 표식이다(web/shell.css).
    판정을 달지 않은 행(`unseen` 칸 없음)에는 둘 다 없다."""
    import flow
    if "unseen" not in row:
        return
    unseen = row["unseen"] or ()
    if unseen:
        yield "seen", _lf("seen", f"/issues/{int(unseen[0])}/seen", token, ui.icon("visibility"), SEEN_LINE, nav=nav, back=flow.BACK)
    if unseen or has_rep or not row.get("team"):             # 사슬은 「봤음」(다음 구성원) 옆에도, 대표에 리포트가 없어도 선다
        yield "unseen", _lf("unseen", f'/issues/{int(row["iid"])}/seen', token, ui.icon("undo"), UNSEEN_LINE, nav=nav, back=flow.BACK,
                            fields=(("undo", "1"), ("prev", "")), attrs=" hidden data-wf-off")


def _rc_facts(row, now):
    """돌아온 다시 챙길 날의 사실 셋(이슈 #20147 판단 13) — 판 머리와 폰 시트 덧줄 맨 앞. 안 돌아온 행·닫힌 이슈는 빈 글."""
    iss = row.get("issue") or {}
    if not row.get("rc") or not iss or iss.get("state") == "done":
        return ""
    import recheck_view
    return recheck_view.facts_html(iss, now.strftime("%Y-%m-%d"))


def _rc_lines(row, iid, iss, st, token, nav):
    """다시 챙길 날 줄(이슈 #20147 판단 13·14) — 보관 바로 위. 까닭이 챙길 차례뿐인 행은 무게가 같은 두 줄 「완료로」(`rcdone`, 닫기 취소가
    세 칸을 되살리는 web/recheck.js 길)·「날짜 다시 잡기」(`recheck`), 그 밖의 닫히지 않은 이슈는 창을 여는 한 줄(`recheck`)이다."""
    if not iss or st == "done":
        return
    import recheck_view
    if row.get("rc_only"):
        two = recheck_view.two_buttons(iid, st, token=token, back="/issues", cls="", title=row["title"])
        form, _sep, link = two.partition("</form>")
        yield "rcdone", form.replace("<form ", '<form data-pl="rcdone" ', 1).replace(' class=""', nav, 1) + "</form>"
        yield "recheck", link.replace('<a class=""', f'<a data-pl="recheck"{nav}', 1)
        return
    yield "recheck", recheck_view.menu_items(iss, back="/issues", cls="").replace("<a ", f'<a data-pl="recheck"{nav} ', 1)


def launch_target(row):
    """행의 띄우기 길(이슈 #20421) — 띄울 세션 id 가 있으면 POST `("/sessions/launch", fields)`, 없으면 상세 발사 칸 링크 `(경로, ())`.
    `_session_lines` 의 띄우기 줄과 `nextcard` 단추가 같이 쓴다 — 두 벌을 두지 않는다. 다른 PC 에 뜰 이슈면 그 PC 를 함께 보내고, 못 띄우는
    동안(`launch_shut`)은 까닭이 있는 상세로 간다(이슈 #20676, `flow.attach_launch`)."""
    a = row.get("action") or {}
    bg = (a.get("bg") or "")[:8] if a.get("kind") == "relaunch" else row.get("next_bg") or ""
    iid, pc = int(row["iid"]), row.get("launch_pc") or ""
    if not bg or row.get("launch_shut"):
        return f"/issues/{iid}#launch", ()
    return "/sessions/launch", (("iid", str(iid)), ("s", bg), *((("pc", pc),) if pc else ()))


def can_launch(row):
    """행이 띄우기 단추를 들 수 있나 — 안 끝난 이슈에 산 세션이 없고 세션 목록을 모으는 중이 아니다. `_session_lines` 의 띄우기 줄과
    「다음 처리」 카드(`nextcard`)가 같이 쓴다(이슈 #20421) — 두 벌을 두지 않는다."""
    return _iss_state(row) != "done" and not _live_sess(row) and not row.get("pending")


def launch_word(row):
    """띄우기 단추 이름 — 세션을 띄운 적 있거나 돈 회차가 있으면 「다시 띄우기」, 아니면 「띄우기」(`can_launch` 와 같이 쓴다). 다른 PC 에 뜰
    이슈면 「w1 에 다시 띄우기」이고, 못 띄우면 그 말이다(`flow.attach_launch`)."""
    import issues
    return row.get("launch_shut") or issues.at_pc("다시 띄우기" if had_session(row) or row.get("rerun") else "띄우기", row.get("launch_pc") or "")


def _session_lines(row, token, nav, now):
    """세션·머지·코드 묶음 — 예약 창 둘, 띄우기, 머지, 브랜치 바로가기. 진단의 단추로 이미 서는 예약·띄우기 줄은 CSS 가 감춘다."""
    import flow
    iid, a, turn = int(row["iid"]), row.get("action") or {}, row.get("turn") or {}
    resv = turn.get("kind") in flow.TURN_RESV
    locked = bool(row.get("launch_shut")) and turn.get("kind") in ("resv", "wait")      # 「지금 띄우기」 대신 잠긴 띄우기 줄
    if resv:
        import next_view
        links = next_view.resv_links(iid, turn["kind"], back="/issues", cls="wf-l", now=not locked)
        yield "resv", links.replace("<a ", f'<a data-pl="resv"{nav} ')
    if (not resv or locked) and can_launch(row):
        word = launch_word(row)
        path, fields = launch_target(row)
        if row.get("launch_shut"):              # 못 띄우는 행(이슈 #20676) — 누르는 줄이 아니라 까닭으로 가는 흐린 줄
            yield "launch", _la("launch", path, ui.icon("lock"), word, nav=nav, attrs=' class="wf-shut"')
        else:
            yield "launch", (_lf("launch", path, token, ui.icon("play_circle"), word, nav=nav, back=flow.BACK, fields=fields) if fields
                             else _la("launch", path, ui.icon("play_circle"), word, nav=nav))
    code, req, fail = row.get("code"), row.get("req") or {}, row.get("fail_rid")
    if code and row["bucket"] == "done":                     # 끝남 뒤 단계(이슈 #2415) — 다음 걸음이 어느 머지 줄인지는 단계가 안다
        import codestage_view
        yield "merge", codestage_view.fix_lines(code.get("items"), now).replace("<a ", f'<a data-pl="merge"{nav} ')
    elif req.get("state") == "waiting":
        yield "merge", _lf("merge", f'/merge/{req["id"]}/approve', token, ui.icon("check"), "머지 승인", nav=nav, back=flow.BACK,
                           confirm=_approve_ask(row, req["id"]))
    elif fail or req.get("state") in ("approved", "running"):
        retry = _lf("merge", f"/merge/{fail}/retry", token, ui.icon("replay"), "머지 재시도", nav=nav, back=flow.BACK,
                    confirm=_retry_ask(row, fail)) if fail else ""
        yield "merge", retry + _la("merge", f'/merge/{fail or req["id"]}/gate', ui.icon("history"), "게이트 로그", nav=nav)
    if row.get("repair_rid"):           # 머지 큐 수리 세션이 일하는 중 — 꼬리 까닭 「머지 큐 수리 중」이 가리키는 요청 행으로 잇는다(이슈 #20277)
        yield "mqrepair", _la("mqrepair", f'/merge#mq{int(row["repair_rid"])}', ui.icon("account_tree"), MQ_REPAIR_LINE, nav=nav)
    if row.get("shortcuts"):
        import links
        yield "code", "".join(_la("code", href, ui.icon(ic), BRANCH_CODE if label == links.CHANGES_LABEL else label, nav=nav,
                                  attrs=links.new_tab(label)) for label, href, ic in row["shortcuts"])


def _fu_line(f, nav=""):
    """후속 줄 하나(이슈 #2417 판단 24) — 띄워야 할 대기면 「후속 #N 띄우러 가기」(상세 발사 폼), 그 밖은 「후속 #N 열기 (낱말)」. 오른쪽에 제목."""
    n = int(f["id"])
    launch = f["give"] == "launch" and f["k"] == "wait_launch"
    return _la(f"fu-{n}", f"/issues/{n}" + ("#launch" if launch else ""), ui.icon("launch" if launch else "arrow_right_alt"),
               f"후속 #{n} 띄우러 가기" if launch else f'후속 #{n} 열기 ({f["word"]})', nav=nav, right=f.get("title") or "")


def _move_line(row, nav=""):
    """「옮기기」 줄(이슈 #20152 r2 판단 20) — 「내가 할 일」 행(`row["mb"]`, `_attach_mine`)의 설정 묶음 맨 앞. 단추 넷은 놓는 칸과 같은 이름·
    차례(`mine.TARGETS`)이고 지금 칸이 눌려 있다(`aria-pressed`, 포커스가 서게 꺼지지 않는다). 꺼진 칸은 `disabled` 와 까닭(`title`), 그 밖은
    놓으면 생길 일이 `title` 이다 — 규칙은 서버 하나(`mine.move_table`, 계획이 정한 것 11). 누르면 web/minedrag.js 가 `data-was` 를 실어
    `/issues/<id>/move` 로 보낸다(작업 6). 닫힌 일·그 밖 탭 행은 줄이 없다."""
    it = row.get("mb")
    if row["free"] or not it or it.get("closed"):
        return ""
    iid, out = int(row["iid"]), ""
    for to in mine.TARGETS:
        c = it["mv"][to]
        off = c["off"] and not c["here"]
        out += (f'<button type="button" data-mine-to="{to}" data-iid="{iid}" data-was="{ui.esc(it["was"])}"'
                f' aria-pressed="{"true" if c["here"] else "false"}"{" disabled" if off else nav} title="{ui.esc(c["preview"])}">'
                f'{ui.esc(mine.SEC_NAME[to])}</button>')
    return (f'<div data-pl="move" class="mb-mvl" role="group" aria-label="{MOVE_LINE}">'
            f'<span class="nm">{ui.icon("swap_horiz")} {MOVE_LINE}</span><span class="mb-to">{out}</span></div>')


def _pin_form(row, token, nav=""):
    """고정·고정 해제 줄(이슈 #20011) — `POST /issues/<번호>/pin`. 고정 여부는 표시 이슈의 `_pinned`(접힌 구성원 any)나 `pinned`.
    토글이 아니라 뜻(`on=0|1`)을 보낸다 — 「고정 해제」는 행 단위로 보였으니 해제도 그 행 전체여야 한다(`issues.handle_pin`).
    판에서는 web/flow.js 가 같은 칸을 차례를 주고받는 JSON 길(`data-wf-json` — `talkacts.pin`)로 낸다. 폼 길은 해제 때 차례를 지워
    되돌리기가 모자란다(이슈 #20145 판단 42)."""
    import flow
    iss = row.get("issue") or {}
    if row["free"] or not iss:
        return ""
    on = bool(iss.get("_pinned") or iss.get("pinned"))
    iid = int(row["iid"])
    return _lf("pin", f"/issues/{iid}/pin", token, ui.icon("push_pin", fill=on), SHEET_UNPIN if on else SHEET_PIN, nav=nav,
               back=flow.BACK, fields=(("on", "0" if on else "1"),), attrs=f' data-wf-json="{ui.esc(ui.addr(f"/issues/{iid}/talk/pin"))}"')


def _asker_where(row):
    """옮긴 뒤 행의 모습(이슈 #20259 판단 9 → #20413) — 옮기기 줄 오른쪽 덧글. 행은 제 구획에 그대로 서고 「세션이 연」 표기만 떼거나 붙는다."""
    return "목록 제목 앞 표지를 뗀다" if row.get("auto") else "목록 제목 앞에 표지를 붙인다"


def _asker_form(row, token, nav=""):
    """「내 목록으로」·「세션이 연 이슈로」 줄(이슈 #20259 판 C 판단 9·10) — `POST /issues/<번호>/asker` 에 `to=me|auto` 와 `chain=1`.
    행은 구성원이 모두 세션이 연 것일 때만 세션이 연 쪽이니(`tracker.collapse_chains` 의 `_auto`) 옮기기도 그 행 전체다(`issues.handle_asker`).
    판·시트에서는 web/flow.js 가 JSON 으로 내고 10초 되돌리기 알림을 세운다(고정 줄과 같은 길). 이슈 없는 행과 작업 탭 밖
    행(「내가 할 일」은 표기를 안 그려 옮겨도 화면이 그대로다), 팀 번호 이슈(`row["team"]`, 상세 `issues._asker_slot` 과 같은 잣대 —
    판 C 리뷰 Minor 1)는 줄이 없다."""
    import flow
    if row["free"] or not row.get("issue") or row.get("team") or tab_of(row) != "work":
        return ""
    auto = bool(row.get("auto"))
    return _lf("asker", f'/issues/{int(row["iid"])}/asker', token, ui.icon("shortcut"), TO_ME if auto else TO_AUTO, nav=nav,
               back=flow.BACK, fields=(("to", "me" if auto else "auto"), ("chain", "1")), right=_asker_where(row))


def _archive_line(iid, iss, token, nav):
    import issues
    import tracker
    if (iss.get("archived_until") or "") > tracker.today_str():
        return _lf("archive", f"/issues/{iid}/unarchive", token, ui.icon("inventory_2"), "보관 해제", nav=nav)
    return _ls("archive", f"/issues/{iid}/archive", token, ui.icon("inventory_2"), "보관", "until", issues._archive_options(), "넣기", nav=nav)


def _was(st):
    """그릴 때의 상태(`data-wf-was`) — 판에서 낼 때 web/flow.js 가 `was` 로 실어, 그새 바뀐 상태를 덮지 않고(409) 되돌릴 칸(`undo`)을 받는다
    (`issues.handle_state`). 스크립트 없이 낸 폼은 종전 그대로다."""
    return f' data-wf-was="{ui.esc(st)}"'


def _state_line(iid, st, token, nav):
    import tracker
    opts = "".join(f'<option value="{s}">{"보류 풀기" if st == "hold" and s == "open" else tracker.STATE_LABEL[s]}</option>'
                   for s in tracker.STATES if s not in ("done", st))
    return _ls("state", f"/issues/{iid}/state", token, ui.icon("swap_horiz"), "상태", "state", opts, "바꾸기", nav=nav, attrs=_was(st))


def _edit_line(iid, iss, nav):
    """값 고치기 — 저장된 상태 · 우선순위 · 크기, 마감이 있으면 끝에. 고치는 곳은 정보 면의 꼬리 줄이다(이슈 #20621)."""
    import tracker
    vals = [tracker.STATE_LABEL.get(iss.get("state"), ""), tracker.PRIO_LABEL.get(iss.get("prio") or "normal", ""),
            f'크기 {iss.get("size") or "미지정"}', f'마감 {str(iss["due"])[5:]}' if iss.get("due") else ""]
    return _la("edit", f"/issues/{iid}#ival", ui.icon("tune"), "값 고치기", nav=nav, right=" · ".join(v for v in vals if v))


def _log_line(token, iid, live, nav):
    """기록 쓰기(판단 35) — 접힌 한 줄, 펴면 글 칸. 상세의 「댓글·결정 기록」과 같은 `/issues/<id>/log` 이고 복귀는 흐름이다. 글 칸은 `r` 이 가는
    칸 셋 가운데 하나(`data-wd-compose`, #2345 판단 24)라 아래에 안내 줄이 선다. `data-wf-fold` — 펴 둔 채 30초 갱신이 돌아도 편 채다."""
    import flow
    note = "도는 세션에는 안 간다. 말하려면 대화" if live else "다음에 뜨는 세션이 읽는다"
    return (f'<details data-pl="log" data-wf-fold="log"><summary{nav}>{ui.icon("edit_note")} <span class="g">{LOG_LINE}</span>'
            f'{_small(LOG_LIVE if live else "")}</summary><form class="wf-plog" action="{ui.base()}/issues/{iid}/log" method="post" data-draft="issue-log:{int(iid)}">'
            + ui.hidden("token", token) + ui.hidden("back", flow.BACK)
            + '<textarea name="text" rows="3" placeholder="기록에 남길 글 — 여러 줄 가능" aria-label="기록"'
              ' autocomplete="off" data-wd-compose></textarea>'
            + f'<div class="wf-plogb"><span class="meta">{note}</span><button type="submit" class="btn sm ghost">{ui.icon("edit_note")} 기록</button></div>'
            + ui.compose_hint("기록") + "</form></details>")


def _lines_html(row, *, token, phone, now=None):
    """줄 묶음 HTML — 묶음 사이에 빈 자리(`hr.wf-gap`, 「완료로」 앞은 `end`)를 둔다. 채운 단추가 밀려날 수 있는 행(진단, 접힌 밀어 둔 결정)은
    그 단추가 설 숨은 줄(`data-wf-alt`)을 제 차례에 싣고, 진단 행은 진단의 단추가 설 빈 자리(`data-wf-dgl`)를 세션 묶음 맨 앞에 싣는다."""
    lines = panel_lines(row, token=token, phone=phone, now=now)
    pri, nav = panel_primary(row, token=token)[0], "" if phone else _NAV
    if pri in ("talk", "info") and (wants_diag(row) or row.get("board")):
        alt = (_talk_line if pri == "talk" else _info_line)(" data-wf-alt", row, nav)
        lines.insert(1 if pri == "info" and lines and lines[0][0] == "talk" else 0, (pri, alt))
    if wants_diag(row):
        at = next((i for i, (k, _h) in enumerate(lines) if LINE_GROUP.get(k, 2) >= 3), len(lines))
        lines.insert(at, ("diag", "<div data-wf-dgl></div>"))
    out, last = "", 0
    for k, html in lines:
        g = LINE_GROUP.get(k, 2)                             # 후속(`fu-<n>`)은 들어가기와 보기 묶음이다
        if last and g != last:
            out += '<hr class="wf-gap end">' if g == 5 else '<hr class="wf-gap">'
        out, last = out + html, g
    return out


def _diag_slot(row):
    """진단 자리 — 판이나 시트가 열린 뒤 web/flow.js `diag` 가 받아 채운다. `rp-late` 는 진단 조각의 꼴(셸 CSS)을 옛 「지금」 화면의 진단 자리(`rowpanel.late`)와 같게 했던 이름이다."""
    if not wants_diag(row):
        return ""
    import next_view
    path = f'/issues/{int(row["iid"])}/{next_view.DIAG_ACTION}?on=flow'
    return (f'<div class="rp-late wf-diag" data-wf-diag="{ui.esc(ui.addr(path))}" data-iid="{int(row["iid"])}" aria-live="polite">'
            '<p class="dgn-fail">진단을 읽는 중</p></div>')


def _sheet(row, *, token="", now=None, names=False, rel=()):
    """폰 길게 누름 시트의 숨은 재료(#2280 판단 41 → #20145 판단 39) — (행 표식, HTML). 데스크톱 판과 같은 줄(`panel_lines`)에서 기록 쓰기·최근
    기록·단계만 뺀다. `web/flow.js` 가 공통 밀기 엔진의 상세 시트(`esqSwipe.detail`)에 `[data-lp]` 행을 알리고, 엔진이 이 숨은 덩이를 복제해
    시트를 짓는다 — `.rp-info` 덧줄, `.rp-acts` 의 자식 하나가 줄 하나, `[data-rp-primary]` 가 맨 아래 채운 단추.

    - 덧줄: 맨 앞 값 표(`value_table`, 이슈 #20284 S4 — 시트 머리의 꼬리 복제를 대신한다, names 는 「전체」 목록의 저장소 줄)와 그 뒤 「관련 이슈
      n건」 묶음(`rel_group`, rel 은 `rel_items` 값 — R2-13), 일 시작·일 끝 두 줄
      (`_work_info`), 세션 줄과 「끝나면 →」(`_head_info`), 끝남 뒤 단계(이슈 #2415 pC2 — 최근 끝남 행), 열린 결정(`_dec_html`), 진단 자리.
    - 열린 결정이 있는 행은 판의 원본 뿌리라 `data-dp-root` 와 `rowpanel.KEEP` 를 단다 — web/decpanel.js 가 시트의 단추 누름을 원본에서 받는다.
    - 이슈 행의 시트는 92% 로 연다(`rowpanel.FULL`) — 줄이 열 안팎이라 반 높이면 늘 굴려야 한다."""
    import rowpanel
    d, code, at = row.get("board"), row.get("code"), now or dt.datetime.now()
    key, pri = panel_primary(row, token=token)
    info = value_table(row, names=names, now=now) + _auto_si(row) + rel_group(row, rel) + _work_info(row) + _rc_facts(row, at) + _head_info(row)
    if code and not d and row["bucket"] == "done":
        import codestage_view
        info += codestage_view.issue_info(code, row.get("code_meta"), at)
    lines = _lines_html(row, token=token, phone=True, now=at)
    if d:
        info += _dec_html(token, row, d)
        if key != "answer":                                  # 접힌 밀어 둔 결정을 펴면 바닥으로 가는 「답하기」
            import decision_panel
            lines += f'<div data-wf-dgo>{decision_panel.go(int(d["issue"]["id"]), d["rows"])}</div>'
    return (" data-lp" + (" data-dp-root" if d else "") + ("" if row["free"] else rowpanel.FULL) + (rowpanel.KEEP if d else ""),
            rowpanel.acts(lines, pri) + rowpanel.info(info + _diag_slot(row)))


def _find_ids(row):
    """거르기가 보는 행 번호 — 사슬 구성원과 팀으로 올리기 전 개인 번호(이슈 #20404 — 옛 번호로 찾아도 팀 행이 걸린다)."""
    return [*(row.get("member_ids") or ()), *([row["promoted_from"]] if row.get("promoted_from") else [])]


def filter_attrs(row):
    """거르기 칸이 화면에서 곧바로 거를 재료(이슈 #2344) — `data-ids`(행 번호와 사슬 구성원 번호, 띄어 씀 — 서버의
    `render_list(q=)` 가 보는 번호와 같다)와 `data-title`(제목). 이슈 없는 행은 번호가 없다. 서버 조각이 올 때까지
    `issuefind.js` 가 같은 규칙(`tracker.filter_match`)으로 이 두 값만 본다 — 본문은 안 싣는다. 내 글로 맞은 행(`row["said"]`, 이슈 #20525)은
    맞은 문장 한 줄을 `data-said` 로 함께 싣는다(`said_attr`). 걸린 낱말을 칠할 자리는 행의
    `data-wd-name`(차례별은 `.wf-t`, 만든 순은 `.mv-t1` — 이슈 #20007 판 3, web/filterbox.js 칠하기)."""
    ids = [] if row["free"] else [row["iid"], *(m for m in _find_ids(row) if m != row["iid"])]
    return (f' data-ids="{" ".join(str(i) for i in ids)}"{workspan.first_attr(row.get("work"))} data-title="{ui.esc(filter_title(row))}"'
            + said_attr(row.get("said")))


def work_filter(q, briefs, conn_works=None):
    """거르기 칸 아래 한 줄의 재료(판단 46·56) — `(목록 머리 data-works 속성, 한 줄 글)`.

    briefs: 목록에 선 행마다의 일 요약(`workspan.index` 값, 없으면 None). 속성은 `{처음 이슈 id: [한 줄 앞부분, 일 크기]}` JSON 이다 —
    목록에 그 일의 행이 선 일만 싣고, 화면 거르기(`issuefind.js`)가 서버 조각을 기다리지 않고 같은 줄(앞부분 + 센 수)을 낸다. 글은 칸 글이
    이슈 둘 이상인 일의 처음 이슈 번호일 때만 있다(`workspan.filter_work`) — 목록에 그 일의 행이 하나도 없어도(`k` 가 0) 선다.
    그 일의 요약은 목록 행에서 찾고, 없으면 `conn_works()`(일 색인을 읽는 부름)로 읽는다. 일 하나 읽다 죽지 않는다."""
    got = {workspan.brief_first(b): b for b in briefs if b}
    attr = ""
    if got:
        attr = " data-works='" + ui.esc(json.dumps({str(f): [workspan.filter_head(b), int(b["size"])] for f, b in got.items()},
                                                    ensure_ascii=False)).replace("'", "&#39;") + "'"
    line = ""
    if workspan.lone_number(q) is not None:
        b = workspan.filter_work(got, q)
        if b is None and conn_works is not None:
            try:
                b = workspan.filter_work(conn_works(), q)
            except Exception:  # noqa: BLE001 — 줄 하나 때문에 목록이 죽으면 안 된다
                b = None
        if b is not None:
            line = workspan.filter_line(b, sum(1 for x in briefs if x and workspan.brief_first(x) == workspan.brief_first(b)))
    return attr, line


def _work_index():
    """일 색인(`workspan.index`) 한 번 — 칸 글이 처음 이슈 번호일 때 목록에 그 일의 행이 하나도 없는 경우의 줄 재료."""
    import tracker
    conn = tracker.connect()
    try:
        return workspan.index(conn)
    finally:
        conn.close()


def filter_title(row):
    """거르기가 보는 글 — 제목(「내가 할 일」 행은 앞에 프로젝트 이름), 돌아온 다시 챙길 날이면 뒤에 빈칸 하나와 기다리는 것(이슈 #20147 5절
    「기다리는 것의 글도 거르기에 걸린다」)."""
    note = (row.get("rc") or {}).get("note") or ""
    # 「내가 할 일」 행은 프로젝트 이름도 걸린다(이슈 #20152 1회차 판단 42) — 「프로젝트 제목」
    pj = (row.get("mb") or {}).get("project") or ""
    title = f'{pj} {row["title"]}' if pj else row["title"]
    return f'{title} {note}' if note else title


def _fold(rows, keep, label, *, token, now=None, open=False, names=False, by_iid=None):
    """접이 — 손잡이(summary)도 키 층 항목이라 j/k 가 닿고 Enter·Space 가 연다. 편 상태는 제출 뒤에도
    `data-keep` 으로 되살아나고(`scroll_keep.js`), 사람이 편 것은 `data-keep-tab` 으로 이 기기에 기억한다(`web/foldall.js`). open: 편 채로 — 거를 때 맞는 행을 보인다(이슈 #2417 판단 35).
    names: 안의 행에 저장소 이름 칸(`row_html`). by_iid: 관련 이슈 자식 행의 목록 행 지도(`row_html`)."""
    if not rows:
        return ""
    ids = [f'#{r["iid"]}' if r["iid"] is not None else r["key"] for r in rows]
    more = " · ".join(ids[:_FOLD_IDS]) + (" …" if len(ids) > _FOLD_IDS else "")
    return (f'<details class="fold-inline wf-fold" data-keep="{keep}" data-keep-tab="{keep}"{" open" if open else ""}>'
            f'<summary data-nav-item data-key="fold-{keep}" tabindex="0">{ui.esc(label)}'
            f'<span class="ids"> — {ui.esc(more)}</span></summary>'
            + "".join(row_html(r, token=token, now=now, names=names, by_iid=by_iid) for r in rows) + "</details>")


def halt_title(label, why, now):
    """정지 행 첫 줄 「머지 큐가 멈췄다 · 관제소 · 18:16 부터」 — 이 화면과 머지 큐 「손댈 것」(`merge_rows.halt_items`)이 같이
    쓴다(이슈 #20115). 시각은 정지 사유 머리(`merge_worker._set_halt` 가 `YYYY-MM-DDTHH:MM:SS · …` 로 적는다)에서 읽고,
    없으면(손으로 세운 정지) 뺀다."""
    m = re.match(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2})", why or "")
    since = _hm_or_day(m.group(1), now) if m else ""
    return " · ".join(p for p in ("머지 큐가 멈췄다", label, f"{since} 부터" if since else "") if p)


# 「내 차례」 끝의 세지 않는 층(이슈 #20141) — (행의 `other`, 이름, 아이콘, 그 행을 세는 화면 칸). 같은 일을 그 칸이 세므로 여기서 또 세지
# 않고, 이슈 화면만 보는 때에도 알게 행은 남긴다. 아이콘은 메뉴 칸과 같다
OTHER_CELLS = (("dec", "결정 몫", "call_split", "결정"), ("mq", "머지 큐 몫", "account_tree", "머지 큐"))


def _other_head(name, ic, cell):
    return (f'<div class="wf-layer l-end" role="heading" aria-level="3" title="메뉴의 {cell} 칸이 맡는다 — 내 차례 수에는 들지 않는다">{ui.icon(ic)}'
            f'<span class="nm"><b>{name}</b> <span>· 내 차례 수에 안 든다</span></span></div>')


def _halt_row(label, why, now, *, names=False):
    """머지 큐 정지 행(이슈 #2344 판단 48) — 「내 차례」 끝 「머지 큐 몫」 층의 첫 행이고 세지 않는다(이슈 #20141). 누르면 재개 단추가 있는 머지 큐 화면이다. 글은 `halt_title`.
    `data-key` 가 `halt-` 라 흐름 패널·첫 행 고르기(`flow.js` rowOf)는 이 행을 건너뛴다. 꼴은 이슈 행과 같다(`row_html` —
    앞자리에 문제 표지, 단계 열은 비고, 꼬리는 「머지 큐에서 다시 돌린다」 — r2 7절 마지막 줄). names: 「전체」의 이름 칸에 그 줄 이름."""
    head = halt_title(label, why, now)
    rp = f'<span class="wf-rp">{ui.esc(label)}</span>' if names else ""
    return (f'<div class="wf-row wf-stop bad" data-nav-item data-key="halt-{ui.esc(label)}">'
            f'<a class="wf-go" href="{ui.addr("/merge")}" data-nav-main{ui.tip(why)}>'
            f'<span class="wf-ic wf-danger">{lead_mark({"lead": "bad"})}</span><span class="wf-sg"></span>{rp}<span class="wf-t">{ui.esc(head)}</span>'
            '<span class="wf-st"><span class="nw-k st-bad">머지 큐에서 다시 돌린다</span></span></a></div>')


# 칸 낱말 넓히기(이슈 #20525 판 1) — 내 글 줄과 목록 끝 층의 화면 글
BODY_HEAD = "본문·대화·결정에서 맞은 이슈 {n}건"
BODY_TIP = "제목과 내 글 밖 — 이슈 본문·기록·결정·리포트·세션 대화에서 맞은 이슈"
BODY_OFF = "본문 색인을 못 읽어 본문·대화·결정에서는 못 찾았다"
GUIDE_MORE = "통합 검색에서 더 찾기 — 「{q}」"
SAID_TIP = {"chat": "내가 보낸 글", "dec": "결정에 쓴 답"}


def said_html(line):
    """내 글로 맞은 행 아래 한 줄(`widefind.SaidLine`, 이슈 #20525) — 행 본문 링크 안이라 누름은 행과 같다. 툴팁은 「내가 보낸 글 · MM-DD HH:MM」
    (결정 답이면 「결정에 쓴 답」). 폰에는 툴팁이 없어 결정 답은 글 앞에 낱말 「결정 답」을 보인다. 글은 이스케이프해서 싣는다(내 글에 든 태그는 글자 그대로). 줄이 없으면 빈 글."""
    if line is None:
        return ""
    when = (line.at or "")[5:16].replace("T", " ")
    tip = f'{SAID_TIP.get(line.kind, SAID_TIP["chat"])} · {when}'
    mark = '<b class="wf-said-k">결정 답</b>' if line.kind == "dec" else ""
    return (f'<span class="wf-said" data-said-line title="{ui.esc(tip)}">{ui.icon("chat")}{mark}'
            f'<span class="wf-said-t" data-wd-name>{ui.esc(line.text)}</span></span>')


def said_attr(line):
    """행 div 의 `data-said` — 치는 동안 화면 거르기가 제목과 함께 보는 줄 글(이슈 #20525). 줄이 없으면 빈 글."""
    return "" if line is None else f' data-said="{ui.esc(line.text)}"'


def body_section(body, *, shown=()):
    """목록 끝 층 「본문·대화·결정에서 맞은 이슈 n건」(`data-xbody`, 이슈 #20525) — `widefind.Body` 의 행 가운데 `shown`(화면에 행으로 선 번호와
    사슬 구성원) 번호를 뺀 것. 남은 행이 없으면 빈 글. 잘렸으면(`more`) 머리가 `n건+`. 행 링크는 `data-nav-main` 을 달지 않는다 —
    `web/flow.js` 의 한 번 누름 판·조수 창 가로채기는 `a[data-nav-main]` 만 받으니 층 행은 누르면 곧장 그 이슈(대화·결정 맞음이면 대화)로 간다."""
    import widefind          # 늦은 import — 이 모듈은 트래커 쪽 모듈을 부를 때 싣는다
    if not body:
        return ""
    rows = [b for b in body.rows if b.iid not in shown]
    if not rows:
        return ""
    head = BODY_HEAD.format(n=len(rows)) + ("+" if body.more else "")
    items = "".join(
        f'<a class="wf-xb" href="{ui.esc(ui.addr(b.href))}" data-nav-item data-key="xbody-{int(b.iid)}" data-ids="{int(b.iid)}"'
        f' data-title="{ui.esc(b.title)}"><span class="wf-xb-t" data-wd-name><span class="id">#{int(b.iid)}</span> {ui.esc(b.title)}</span>'
        f'<span class="wf-xb-st">{ui.esc(b.state)}</span>'
        f'<span class="wf-xb-s"><b>{ui.esc(widefind.KIND_WORD.get(b.kind, b.kind))}</b> {ui.esc(b.snip)}</span></a>'
        for b in rows)
    return (f'<section class="wf-b wf-xbody" id="wf-g-xbody" aria-label="{ui.esc(head)}" data-xbody><div class="wf-bl">'
            f'<h2 class="wf-g" title="{ui.esc(BODY_TIP)}">{ui.icon("manage_search")}{ui.esc(head)}</h2>{items}</div></section>')


NEAR_HEAD = "제목이 맞는 다른 이슈 {n}건"
NEAR_SAID_HEAD = "제목·내 글이 맞는 다른 이슈 {n}건"          # 내 글로만 맞은 이슈가 들었을 때 — 그 행에는 맞은 문장이 선다
NEAR_TIP = "위 목록에 행이 없는 이슈 — 끝난 이슈와, 띄어쓰기나 조사가 다른 이슈. 친 그대로 맞은 것이 먼저다"
NEAR_CAP = 20                # 작업 목록의 층 행 수 상한 — 나머지는 만든 순이 싣는다
NEAR_MADE_CAP = 100          # 만든 순의 상한(한 쪽과 같다)
NEAR_REST = "{n:,}건 더 — 만든 순에서 모두 보기"
NEAR_REST_MADE = "{n:,}건 더 있다 — 낱말을 더 치면 좁혀진다"
PART_HEAD = "낱말 일부만 맞는 이슈 {n}건"
PART_TIP = "친 낱말이 제목에 모두 든 이슈가 없어, 낱말이 많이 맞은 차례로 보인다"


def _xrow(kind, iid, title, state, line="", href=None):
    """목록 밖 층의 행 한 줄(`a.wf-xb`) — 본문 층(`body_section`)과 같은 꼴. `line` 은 이미 이스케이프한 둘째 줄(없으면 한 줄 행)."""
    return (f'<a class="wf-xb" href="{ui.esc(ui.addr(href or f"/issues/{int(iid)}"))}" data-nav-item data-key="{kind}-{int(iid)}"'
            f' data-ids="{int(iid)}" data-title="{ui.esc(title)}"><span class="wf-xb-t" data-wd-name><span class="id">#{int(iid)}</span>'
            f' {ui.esc(title)}</span><span class="wf-xb-st">{ui.esc(state)}</span>'
            + (f'<span class="wf-xb-s">{line}</span>' if line else "") + "</a>")


def _xsection(kind, attr, head, tip, items):
    return (f'<section class="wf-b wf-xbody" id="wf-g-{kind}" aria-label="{ui.esc(head)}" {attr}><div class="wf-bl">'
            f'<h2 class="wf-g" title="{ui.esc(tip)}">{ui.icon("manage_search")}{ui.esc(head)}</h2>{items}</div></section>')


def near_rows(near, shown, *, made=False):
    """제목 층(`near_section`)에 설 행 — 화면에 행으로 선 번호(`shown`)를 뺀 것. 만든 순은 규칙 그대로 맞은 이슈를 표가 (다음 쪽까지) 싣으니
    느슨하게 맞은 것만이다."""
    return [r for r in near.rows if r.iid not in shown and not (made and r.grade < 2)] if near else []


def near_section(near, q, *, shown=(), made=False):
    """목록 행 바로 아래 층 「제목이 맞는 다른 이슈 n건」(`data-xname`, 이슈 #20645) — `nearfind.Near` 의 행. 남은 것이 없으면 빈 글.
    `data-xname` 값은 이 층에 맞은 전체 수다 — 화면이 칸 안 수에 더한다(`issuefind.js` `count`). 상한을 넘으면 끝 줄이 남은 수를 말한다."""
    rows = near_rows(near, shown, made=made)
    if not rows:
        return ""
    cap = NEAR_MADE_CAP if made else NEAR_CAP
    head = (NEAR_SAID_HEAD if any(r.said is not None for r in rows) else NEAR_HEAD).format(n=f"{len(rows):,}")
    items = "".join(_xrow("xname", r.iid, r.title, r.state,
                          f'<b>{"결정 답" if r.said.kind == "dec" else "내 글"}</b> {ui.esc(r.said.text)}' if r.said is not None else "")
                    for r in rows[:cap])
    if len(rows) > cap:
        n = len(rows) - cap
        items += (f'<p class="wf-xb-more">{NEAR_REST_MADE.format(n=n)}</p>' if made else
                  f'<a class="wf-xb-more" href="{ui.esc(ui.addr(_with_q(MADE_HREF, q)))}" data-keepq>{NEAR_REST.format(n=n)}</a>')
    return _xsection("xname", f'data-xname="{len(rows)}"', head, NEAR_TIP, items)


def part_section(near, *, shown=()):
    """맨 끝 층 「낱말 일부만 맞는 이슈 n건」(`data-xpart`, 이슈 #20645) — `nearfind.Near.part`. 둘째 줄이 맞은 낱말이다. 칸 안 수에는 안 든다."""
    rows = [r for r in near.part if r.iid not in shown] if near else []
    if not rows:
        return ""
    items = "".join(_xrow("xpart", r.iid, r.title, r.state, f'<b>맞은 낱말</b> {ui.esc(" · ".join(r.words))}') for r in rows)
    return _xsection("xpart", "data-xpart", PART_HEAD.format(n=len(rows)), PART_TIP, items)


def near_attr(near):
    """목록 뿌리의 `data-qw` — 느슨한 글(`nearfind.relax`)이 칸 글과 다르면 그 글. 화면이 이 낱말들도 칠한다."""
    return f' data-qw="{ui.esc(near.words)}"' if near and near.words else ""


def guide(q, nomatch=False, *, made=False, made_n=None, wline="", note="", asked=False):
    """거를 때 맨 앞 길잡이 줄(판단 41)과 0건 줄(이슈 #20007 판 3 — 공용 `ui.filter_zero("이슈가")`) — 거르기 칸은 번호·제목만
    보니 본문은 관제소 검색 창으로 넘긴다. 링크는 검색 쪽 주소라 스크립트가 없어도 가고, 그 자리에서 검색 창을 그 글로 연다
    (`data-sw-q` — 길잡이 줄은 `issuefind.js`, 0건 줄은 web/filterbox.js). 줄 글은 `GUIDE_MORE`(「통합 검색에서 더 찾기 — 「q」」, 이슈 #20525 —
    이슈 본문은 목록 끝 층이 맡고 검색 창은 코드·회의록·문서까지 본다). 0건이면 이 줄은 안 선다 — 0건 줄의
    「통합 검색에서 「q」 찾기」 단추가 같은 일이다(결정 이력 4: 결과가 있을 때만 맨 앞 줄).

    made: 차례별만 — 검색 줄 앞에 「끝난 이슈까지 만든 순에서 보기 — n건」 줄(판단 7·41, 링크 `data-made`)을 세운다.
    차례별 최근 끝남은 `flow.DONE_CAP` 건뿐이라 거른 결과가 적어도 끝난 이슈에 더 있을 수 있다. 링크는 `data-keepq` 라 치는
    동안 스크립트가 글을 고친다. made_n: 만든 순 「전체」에서 `q` 에 맞는 수(`tracker.made_count`). 수 자리(`data-mn`)는 어느
    글의 수인지 `data-mq` 로 들고, 화면 거르기가 글을 바꾸면 서버 맞춤이 새 수를 채울 때까지 숨는다 — 낡은 수를 보이지 않는다.
    None(못 셈)이나 0(제목 층만 맞았다 — 만든 순도 그 층을 세운다, 이슈 #20645)이면 수 자리 없이 줄만 선다.

    거르지 않을 때(`q` 빔)도 숨긴 채(`hidden`) 선다 — 서버 조각이 오기 전에 스크립트가 치는 대로 켜고 글을 고친다. 자리는
    data 속성(`data-guides`·`data-wd-fzero`·`data-search` — 검색 주소의 앞부분, 경로 접두 포함 — ·`data-gt` 글 자리)으로 찾는다.
    글 자리를 `span` 으로 찾으면 앞의 아이콘 span 이 잡혀 글이 아이콘 글꼴로 커다랗게 섰다.

    차례별 0건(`made` 이고 `nomatch`, 이슈 #2417 판단 32)은 다음 걸음을 하나 더 둔다 — 만든 순 전체에도 없으면(`made_n == 0`)
    길잡이 자리에 「끝난 이슈까지 찾아봤다」 한 줄(`data-gnote`), 있거나 못 셌으면(None) 「끝난 이슈까지 만든 순에서 보기」.
    빠진 줄은 다음 서버 조각(치는 대로 150ms 뒤)이 다시 세운다. 0건 줄 글은 web/filterbox.js 가 치는 대로 쓰는 글과 같다.

    wline: 칸 바로 아래 일 상태 한 줄(이슈 #20134 판단 46·56, `work_filter` 의 글) — 맨 위, 0건 줄과 길잡이 앞에 선다(`wline_html`). None 이면
    부른 쪽이 따로 둔다(만든 순 — 길잡이가 표 아래라 줄은 몸통 머리에).

    note: 길잡이 상자 첫 줄(`data-bodyoff`, 이슈 #20525) — 본문 색인을 못 읽어 목록 끝 층을 못 세웠을 때의 `BODY_OFF`.

    asked: 「내 요청」 칩으로 거르는 중(이슈 #20525 판 2, 차례별만) — 글이 비어도 만든 순 줄이 선다(주소에 `asked=1`). 검색 창 줄은 글이 있어야
    뜻이 있어 숨긴 채(`hidden`) 싣고, 만든 순에도 없으면(`made_n == 0`) 상자를 세우지 않는다."""
    q = q or ""
    show_made = show_search = True
    line = f'<p class="wf-gnote" data-bodyoff>{ui.icon("info")}<span>{ui.esc(note)}</span></p>' if note else ""
    if nomatch:
        show_search = False
        if made and made_n == 0:
            show_made = False
            line += f'<p class="wf-gnote" data-gnote>{ui.icon("check")}<span>끝난 이슈까지 찾아봤다</span></p>'
    if made and show_made:
        n = f'<span data-mn data-mq="{ui.esc(q)}"> — {made_n:,}건</span>' if made_n and (q or asked) else ""
        line += (f'<a class="wf-guide" href="{ui.esc(ui.addr(_with_q(MADE_HREF, q, asked)))}" data-keepq data-made>'
                f'{ui.icon("format_list_bulleted")}<span>끝난 이슈까지 만든 순에서 보기{n}</span></a>')
    if show_search:
        line += (f'<a class="wf-guide" href="{ui.esc(ui.addr("/search?q=" + urllib.parse.quote(q, safe="")))}"'
                 f' data-sw-q="{ui.esc(q)}" data-search="{ui.esc(ui.addr("/search?q="))}"{" hidden" if asked and not q else ""}>'
                 f'{ui.icon("search")}<span data-gt>{GUIDE_MORE.format(q=ui.esc(q))}</span></a>')
    wl = "" if wline is None else wline_html(q, wline)
    return (wl + ui.filter_zero("이슈가", q=q if nomatch else "")
            # 줄이 하나도 없으면(만든 순 0건) 빈 상자를 세우지 않는다
            + f'<div class="wf-guides" data-guides{"" if (q and line) or (asked and made and made_n != 0) else " hidden"}>{line}</div>')


def wline_html(q, wline=""):
    """칸 아래 일 상태 한 줄 자리(`data-wline`, 판단 46·56). 글이 없어도 숨긴 채 서서 화면 거르기가 채운다. `data-wq` 는 서버가 그 줄을 지은
    칸 글(번호) — 화면이 그 글일 때만 서버 줄을 둔다. `guide` 가 맨 위에 두고, 만든 순은 줄이 표 아래가 아니라 위에 서게 몸통 머리에 직접 둔다."""
    wq = workspan.lone_number(q)
    return (f'<p class="wf-wline" data-wline{"" if wline else " hidden"}'
            + (f' data-wq="{wq}"' if wline and wq is not None else "") + f'>{ui.esc(wline)}</p>')


def _me_parts(rows, *, filtering=False):
    """내 차례 행(고정·다른 칸 몫 `other` 을 뺀 것)을 화면의 자리별로 — (다른 까닭 행, 펴는 지난 챙길 차례, 접는 지난 챙길 차례, 오늘
    챙길 차례, 「n일 넘은 띄울 차례」 접이, 「오래 끊긴 회차」 접이)(이슈 #20147 5절 「내 차례 안의 순서」). 행 차례는 받은 차례 그대로다."""
    import recheck
    every = [r for r in rows if r["bucket"] == "me" and not r.get("pin")]
    # 「일 아직」 행(이슈 #20134 판단 45)은 `flow.rows` 가 막는 것 줄 바로 위에 세웠다 — 그 줄이 접이에 들면 같은 접이 안 그 줄 위로
    # 따라간다. 막는 것 줄이 이 자리 밖(다른 칸 몫)이거나 없으면 다른 까닭 행 끝
    above, run = {}, []
    for r in every:
        if r.get("work_wait"):
            run.append(r)
        elif run:
            above[id(r)], run = run, []
    waits = [r for r in every if r.get("work_wait")]
    mine = [r for r in every if not r.get("other") and not r.get("work_wait")]
    old = [r for r in mine if r.get("old_relaunch")]
    head = [r for r in mine if not r.get("old_relaunch") and not r.get("rc_only")]
    opened, folded, today = recheck.layout([r for r in mine if r.get("rc_only")], filtering=filtering)
    said, cut = [r for r in old if r.get("round_said")], [r for r in old if not r.get("round_said")]
    parts = [head, opened, folded, today, said, cut]
    if waits:
        placed = set()
        for n, part in enumerate(parts):
            out = []
            for r in part:
                for w in above.get(id(r), ()):
                    out.append(w)
                    placed.add(id(w))
                out.append(r)
            parts[n] = out
        parts[0] += [w for w in waits if id(w) not in placed]
    return tuple(parts)


def me_order(rows):
    """내 차례 행을 화면 차례로 — 다른 까닭 행 → 지난 챙길 차례(접힌 것까지) → 오늘 챙길 차례 → 「n일 넘은 띄울 차례」 접이 → 「오래 끊긴
    회차」 접이. 고정 행과 다른 칸이 세는 행(`other`)은 빠진다. `render_list` 와 메뉴의 다섯 줄(`menucount.issue_count`)이 함께 쓴다."""
    return [r for part in _me_parts(rows) for r in part if not r.get("work_wait")]     # 「일 아직」 행은 내 차례 일이 아니다


def _same_number(rows, q):
    """거르기 글이 번호 하나(`12`·`#12`)일 때 그 번호와 똑같은 이슈 행 하나(판단 28) — 행 번호가 먼저, 없으면 그 번호를 구성원으로 든
    사슬 행. 없거나 번호꼴이 아니면 None."""
    m = re.fullmatch(r"#?(\d+)", q)
    if not m:
        return None
    n = int(m.group(1))
    issue = [r for r in rows if not r["free"]]
    return (next((r for r in issue if r["iid"] == n), None)
            or next((r for r in issue if n in _find_ids(r)), None))


def _tabs_attr(tab, counts):
    """목록 뿌리의 탭 속성 — `data-tab`(지금 탭)과 `data-tabcount`(탭마다 [수, 문제 수], `tab_counts` — 「내가 할 일」은 오늘 할 것 수). 제목 줄 탭(작업 3)과 탭 맞춤
    스크립트(작업 5)가 읽는다. JSON 은 숫자와 고정 키뿐이라 홑따옴표 속성에 그대로 싣는다. 이름을 `data-tabs` 로 하지 않는다 —
    keys.js `viewTab` 이 보이는 첫 `[data-tabs]` 를 보기 칩 줄로 고른다(칩 줄이 숨거나 뒤에 서면 목록 뿌리가 잡힌다)."""
    js = json.dumps({k: [counts[k]["n"], counts[k]["bad"]] for k, _n in TABS}, separators=(",", ":"))   # 키는 TABS 차례
    return f' data-tab="{tab}" data-tabcount=\'{js}\''


# 칸 머리(이슈 #20619 설계 2절) — 이름과 툴팁은 `flow.BUCKETS` 를 쓰고 여기 있는 칸만 갈음한다. `SLOT_SAY` 는 이름 옆 흐린 한 줄(폰은 숨긴다)
SLOT_HEAD = {
    "pc": ("PC 닿지 않음", "끊긴 PC 에서 돌던 이슈 — 때가 되면 관제소가 다른 PC 로 옮긴다"),
    "pin": (PIN_NAME, PIN_MEAN),
    "resv": ("기다림", "정한 때, 머지 차례, 미뤄 둔 답을 기다립니다 — 때가 되면 관제소가 잇는다"),
    "block": ("막힘", "닫혔지만 일이 안 끝났거나 인계로 받은 이슈를 못 찾은 이슈"),
    "done": ("최근 끝남", "닫혔지만 리포트를 아직 안 봤거나 고정해 둔 이슈 — 보고 나면 끝남 탭으로 간다")}
SLOT_SAY = {"pc": "끊긴 PC 에서 돌던 이슈", "pin": "놓아줄 때까지 맨 위에 서는 이슈", "run": "세션이나 머지 게이트가 지금 일하는 이슈", "me": "내가 답하거나 띄워야 넘어가는 이슈",
            "lim": "계정 여유가 생기면 관제소가 깨울 이슈", "resv": "정한 때, 머지 차례, 미뤄 둔 답을 기다리는 이슈",
            "block": "막는 이슈가 끝나야 끝나는 이슈", "wait": "아직 시작 전이거나 멈춘 이슈", "done": "리포트를 아직 안 봤거나 고정해 둔 이슈"}
SLOT_ID = {"done": "unseen"}              # 칸 id `wf-g-<칸>` 가운데 다른 것 — `wf-g-done` 은 끝남 탭의 구획이다
UNDER_MORE = "막는 이슈 밑에 {n}건 더"      # 짜임 `under` 의 막힘 칸 머리 덧말


def _blocked_sorted(rows):
    """막힌 행 차례(설계 7.3) — 제 열린 결정이 있는 행(`own_ask`) → 형편 차례(`cause.rank`, 작은 쪽이 앞) → 닫힌 때 늦은 순. 정렬이 안정적이라
    같으면 받은 차례다."""
    late = sorted(rows, key=lambda r: r.get("done_at") or "", reverse=True)
    return sorted(late, key=lambda r: (not own_ask(r), (r.get("cause") or {}).get("rank", 99)))


def _slot_section(key, cnt, body, *, bad=0, end="", right="", more="", tab="work"):
    """칸 카드 하나 — 점·이름·알약 n·문제 수·(end)·한 줄 설명·(right, 오른쪽 끝) 머리와 본문. more: 카드 밖 끝 줄(`_done_ends`). 끝남 탭의 최근 끝남은 id 가
    `wf-g-done` 이고 이름과 뜻이 `flow.BUCKETS` 그대로다."""
    import flow
    name, mean = next(((n, m) for k, n, m in flow.BUCKETS if k == key), ("", ""))
    sid, say = key, ""
    if tab == "work":
        name, mean = SLOT_HEAD.get(key, (name, mean))
        sid, say = SLOT_ID.get(key, key), SLOT_SAY[key]
    # 덧말이 제 흐린 줄을 달면(계정 한도의 깨울 때) 설명은 서지 않는다 — 흐린 글 둘이 이어지면 한 문장으로 읽힌다
    gx = f'<span class="wf-gx">{ui.esc(say)}</span>' if say and "wf-gx" not in end else ""
    return (f'<section class="wf-b" id="wf-g-{sid}" aria-label="{ui.esc(name)}">'
            f'<div class="wf-bl"><h2 class="wf-g" title="{ui.esc(mean)}"><i class="wf-dot {key}" aria-hidden="true"></i>'
            f'{ui.esc(name)} {_pill(key, str(cnt))}{bad_head(bad)}{end}{gx}{right}</h2>'
            f'{body}</div>{more}</section>')


def _pin_box(pins, *, token, kw):
    """칸 맨 위 고정 묶음 — 끌기 상자(`data-pinsort`, `web/pinsort.js`)는 칸마다 하나다. 상자 안에서만 옮기고, 서버(`tracker.pin_order`)는 보낸
    번호들의 자리만 되나눠 다른 칸 고정의 차례는 안 바뀐다. 고정이 없으면 빈 글."""
    if not pins:
        return ""
    return (f'<div class="wf-pins" data-pinsort data-token="{ui.esc(token)}">' + "".join(row_html(r, pin=True, **kw) for r in pins) + "</div>")


def _me_body(mine, *, stops, filtering, kw):
    """내 차례 본문 — 다른 까닭 행 → 지난 챙길 차례(접힌 것까지) → 오늘 챙길 차례 → 「n일 넘은 띄울 차례」 접이 → 「오래 끊긴 회차」 접이 → 다른 칸 몫 층."""
    import chain_state
    import recheck
    import sessionlist as sl
    others = [r for r in mine if r.get("other")]
    head, opened, folded, today, said, cut = _me_parts(mine, filtering=filtering)
    body = "".join(row_html(r, **kw) for r in head + opened)
    # 챙길 차례(이슈 #20147 5절) — 지난 것 셋 뒤 접이, 그 뒤 오늘 것. 거르는 동안은 접지 않는다(`recheck.layout`)
    body += (_fold(folded, "wf-rc", recheck.fold_label([r for r in folded if not r.get("work_wait")]), open=filtering, **kw)
             if folded else "")
    body += "".join(row_html(r, **kw) for r in today)
    # 접이 이름도 안의 행과 같은 낱말이다 — 「띄울 차례 · N회차 끝남」인 행을 「끊긴 회차」로 묶지 않는다(결정 20018.5)
    days = sl.OLD_RELAUNCH_MIN // 1440
    n_said, n_cut = (sum(1 for r in x if not r.get("work_wait")) for x in (said, cut))
    body += _fold(said, "wf-old-said", f"{days}일 넘은 {chain_state.LAUNCH_WORD} {n_said}건", **kw)
    body += _fold(cut, "wf-old", f"오래 끊긴 회차 {n_cut}건({days}일 넘게)", **kw)
    for key, oname, ic, cell in OTHER_CELLS:
        part = (stops if key == "mq" else "") + "".join(row_html(r, **kw) for r in others if r["other"] == key)
        body += _other_head(oname, ic, cell) + part if part else ""
    return body


def _sfold(key, label, rows, *, filtering, cap=None, kw):
    """막힘·대기 칸 접이 하나(설계 7.3 S3) — 손잡이 단추 `.wf-sf[data-sf=키]`(`aria-controls` 가 상자 `#wf-sf-키`)와 숨은 상자 `[data-sfbox]`. 거르는 동안은
    편 채(`aria-expanded="true"`, 상자 `hidden` 없음)로 그리고 손잡이에 `data-sfq` 를 달아 기억이 닫지 않게 한다. cap: 이 수를 넘는 행은
    상자 안 끝의 둘째 접이 「n건 더」(키 `<키>-more`)에 든다 — 머리의 수와 다 폈을 때 서는 줄 수가 같다(이슈 #20681). 거르는 동안은 나누지 않는다."""
    if not rows:
        return ""
    on = filtering
    n = len(rows) if cap is None or filtering else cap
    boxed = "".join(row_html(r, **kw) for r in rows[:n]) + _sfold(f"{key}-more", f"{len(rows) - n}건 더", rows[n:], filtering=filtering, kw=kw)
    return (f'<button type="button" class="wf-sf" data-nav-item data-key="fold-sf-{key}" data-sf="{key}"{" data-sfq" if on else ""}'
            f' aria-expanded="{"true" if on else "false"}" aria-controls="wf-sf-{key}">{ui.icon("expand_more")}<span>{ui.esc(label)}</span></button>'
            f'<div id="wf-sf-{key}" data-sfbox{"" if on else " hidden"}>{boxed}</div>')


def _blocked_body(blocked, *, filtering, kw):
    """막힘 칸 행(설계 7.3) — 막는 것이 급한 행(`cause.rank` 3 이하, 형편 없는 「일 아직」 행도 3 으로 친다)과 제 표지가 문제(`lead=="bad"`, 머지 실패
    따위)이거나 제 열린 결정이 있는(`own_ask`) 행은 펼친 채, 나머지는 접이 「막힘 k건 더」 — 문제 행을 접으면 칸 머리 「문제 1」은 서는데 빨간 행은 숨는다(이슈 #20361 머지 리뷰)."""
    hot, calm = [], []
    for r in blocked:
        hot_r = r.get("lead") == "bad" or own_ask(r) or (r.get("cause") or {}).get("rank", SF_HOT_RANK) <= SF_HOT_RANK   # 제가 문제인 행은 막는 것이 느긋해도 편다
        (hot if hot_r else calm).append(r)
    return "".join(row_html(r, **kw) for r in hot) + _sfold("block", f"막힘 {len(calm)}건 더", calm, filtering=filtering, kw=kw)


ORDER_HREF = "/settings#set-issues_order_stall"
HUMAN_WORD = "사람 몫"                # 꼬리 「사람 몫」(이슈 정리자가 사람 몫으로 넘긴 이슈, 이슈 #20421)


def order_line(order):
    """대기 칸 머리 기준 한 줄(이슈 #20421 §3.1) — 켠 열쇠만 차례대로. 「바꾸기」는 설정 화면의 첫 항목으로 간다."""
    parts = ["멈춘 것" if order["stall"] == "stall" else "새로 시작할 것"]
    parts += (["급함"] if order["urgent"] else []) + ([HUMAN_WORD] if order["human"] else [])
    parts.append("오래된 것" if order["age"] == "old" else "최근 것")
    return (f'<p class="wf-order">차례: {" → ".join(parts)} · '
            f'<a href="{ui.esc(ui.addr(ORDER_HREF))}">바꾸기</a></p>')


def age_word(n):
    """꼬리 나이 낱말 — 오늘 만든 이슈는 「오늘 등록」, 그 밖은 「N일째」."""
    return "오늘 등록" if n == 0 else f"{n}일째"


def _wait_body(mine, *, filtering, wait_n, kw, order=None):
    """대기 칸 본문(고정 밖) — 맨 위 기준 한 줄(`order_line`, 이슈 #20421 — 거르는 동안은 없다), 멈춤(띄운 적 있는 행)·시작 전(그 밖) 접이 둘, 접이마다 20건 뒤는 둘째 접이 「n건 더」에 들고(이슈 #20681) 대기가 20건을 넘으면 「대기 n건 모두」 줄이 선다(판단 40). 거를 때는
    맞는 행을 다 싣고 접이를 편다."""
    import issues
    if not mine:
        return ""
    n = issues.WAIT_FOLD_AFTER
    stall = [r for r in mine if had_session(r)]
    fresh = [r for r in mine if not had_session(r)]
    cut = len(mine) > n and not filtering
    # 대기 「모두」 줄(판단 40)은 만든 순 「대기」로 넘긴다(날짜 머리·거르기·날짜로 가기가 있는 곳). 제자리에서 다 보는 길은 접이마다의
    # 「n건 더」다. 거르는 동안은 줄도 나눔도 없다 — 맞는 행이 다 선다(판단 7). 접이 차례는 설정을 따른다
    # (공장값 멈춤 → 시작 전, 「새로 시작할 것 먼저」면 거꾸로)
    folds = [("stall", f"멈춤 {len(stall)}", stall), ("new", f"시작 전 {len(fresh)}", fresh)]
    if order is not None and order["stall"] == "fresh":
        folds.reverse()
    body = order_line(order) if order is not None and not filtering else ""
    for key, label, part in folds:
        body += _sfold(key, label, part, filtering=filtering, cap=n, kw=kw)
    if not cut:
        return body
    cnt_w = f"대기 {wait_n:,}건 모두" if wait_n is not None else "대기 모두"
    return body + (f'<a class="wf-guide" href="{ui.esc(ui.addr(MADE_HREF + "&state=open"))}"'
                   f' data-keepq data-wmore>{ui.icon("format_list_bulleted")}'
                   f'<span>{cnt_w} — 만든 순 「대기」</span></a>')


def _done_body(mine, *, filtering, kw):
    """최근 끝남(끝남 탭) 본문 — 판정 층 셋(이슈 #2417 판단 12·14) — 한 카드 안에 층 머리, 층마다 7일 넘은 행은 끝 접이(거를 때는 편다)."""
    import flow
    body = ""
    for v in flow.VERDICTS:
        key, vname = v[0], v[1]
        part = [r for r in mine if r.get("verdict") == key]
        if not part:
            continue
        old = [r for r in part if r.get("old")]
        body += (layer_head(v) + "".join(row_html(r, **kw) for r in part if not r.get("old"))
                 + _fold(old, f"wf-old-{key}", f"7일 넘은 {vname} {len(old)}건", open=filtering, **kw))
    # 판정 없는 행은 마치고 쉬는 이슈 없는 세션이다(이슈 #20052) — 층이 있으면 제 머리를 세워 앞 층의 것으로 읽히지 않게 한다
    keys = {v[0] for v in flow.VERDICTS}
    rest = [r for r in mine if r.get("verdict") not in keys]
    if rest and body:
        body += (f'<div class="wf-layer l-end" role="heading" aria-level="3">{ui.icon("check_circle")}'
                 '<span class="nm"><b>이슈 없는 세션</b> <span>· 마치고 쉬는 중</span></span></div>')
    return body + "".join(row_html(r, **kw) for r in rest)


def _slot_body(key, rows, *, stops, filtering, wait_n, order, kw):
    """칸의 고정 밖 행 본문 — 칸마다의 층과 접이. 그 밖의 칸은 행만 잇는다."""
    if key == "me":
        return _me_body(rows, stops=stops, filtering=filtering, kw=kw)
    if key == "block":
        return _blocked_body(rows, filtering=filtering, kw=kw)
    if key == "wait":
        return _wait_body(rows, filtering=filtering, wait_n=wait_n, kw=kw, order=order)
    return "".join(row_html(r, **kw) for r in rows)


def _sections(rows, *, token="", now=None, filtering=False, stops="", halts=(), ends=None, wait_n=None, names=False, by_iid=None, tab="work", order=None,
              layout="state", pick=None):
    """차례별 칸들 — `render_list` 가 목록 탭 본문으로 쓴다. 인자 뜻은 `render_list` 와 같다(stops: 정지 행 html, 작업 탭만,
    by_iid: 이슈 id → 목록 행 — 관련 이슈 자식 행(`row_html`)과 `holds` 의 재료). filtering: 글이나 「내 요청」 칩으로 거르는 중. tab: `"work"` 는 작업 탭
    짜임, `"done"` 은 끝남 탭(최근 끝남 구획 하나). html 조각 목록을 돌려준다(빈 칸은 안 그린다).

    작업 탭은 `_place` 가 가른 칸을 `SLOTS` 차례로 세운다. 칸 안은 고정 묶음(`_pin_box`)이 맨 앞이고 그 뒤가 칸마다의 층과 접이(`_slot_body`)다.
    세션이 연 행(`auto`)은 따로 모으지 않고 제 칸에 선다(이슈 #20413 — 가리는 일은 행의 아이콘이 한다)."""
    out = []
    kw = {"token": token, "now": now, "names": names, "by_iid": by_iid}
    card = ""
    if tab == "work" and not filtering and order is not None:   # 「다음 처리」 카드(이슈 #20421 §3.2) — 후보는 칸으로 가르기 전 행으로 고른다
        import nextcard
        card = nextcard.render(rows, order, token=token, layout=layout)
        if card and order.get("next_at") == "top":             # 맨 위 설정 — 아니면 대기 칸 앞(아래 칸 세우기, 이슈 #20619)
            out.append(card)
            card = ""
    placed = _place(rows, layout, filtering=filtering, every=by_iid.values() if by_iid else None)
    counts = _slot_counts(placed, filtering=filtering)
    if tab == "done":
        mine = placed.get("done", [])
        more = _done_ends(mine, ends, filtering)         # 행이 0이어도 끝 줄이 있으면 구획이 선다(1회차 판단 44)
        if mine or more:
            out.append(_slot_section("done", counts["done"], _done_body(mine, filtering=filtering, kw=kw), bad=bad_count(mine), more=more, tab=tab))
        return out
    n_under = sum(len(r["under"]) for part in placed.values() for r in part)
    for key in SLOTS:
        part = placed.get(key, [])
        more = _done_ends(part, ends, filtering, unseen_only=True) if key == "done" else ""
        halted = stops if key == "me" else ""
        if not part and not more and not halted:
            continue
        if card and key in ("wait", "done"):     # 대기 칸 바로 앞, 대기가 없으면 최근 끝남 앞
            out.append(card)
            card = ""
        # 「문제 n」(r2 판단 40) — 그 칸에 보이는 빨간 행 수. 다른 칸이 세는 행, 접이 안 행, 막는 이슈 밑 줄, 머지 큐 정지 행도 든다
        bad = bad_count(part) + sum(bad_count(r["under"]) for r in part) + (len(halts) if halted else 0)
        end = _lim_head_html(part) if key == "lim" else ""
        if key == "block" and n_under:
            end = f'<span class="wf-gu" data-under-n>{ui.esc(UNDER_MORE.format(n=n_under))}</span>'
        body = (_pin_box([r for r in part if r.get("pin")], token=token, kw=kw)
                + _slot_body(key, [r for r in part if not r.get("pin")], stops=halted, filtering=filtering, wait_n=wait_n, order=order, kw=kw))
        if key == "pc" and pick is None:           # 거른 화면은 맨 위의 띠가 같은 말을 한다
            import pclost_view
            body = pclost_view.lines(part, _epoch(now)) + body
        right = pulse_view.total(part, _epoch(now)) if key == "run" else ""
        out.append(_slot_section(key, counts[key], body, bad=bad, end=end, right=right, more=more))
    if card:                                     # 대기도 최근 끝남도 없으면 맨 끝
        out.append(card)
    return out


def render_list(rows, *, token="", notes="", sub="", q="", halts=(), now=None, made_n=None, wait_n=None, ends=None,
                names=False, scope=None, unpicked=None, works=None, tab="work", title_lines=None, repo_view=None, fresh=None, order=None, open_in=None,
                said=None, body=None, near=None, asked=None, asked_ok=True, layout="state", pick=None):
    """작업 흐름 목록 — 상태마다 칸(`SLOTS`, 빈 칸은 안 그림). 묶음마다 카드(`.wf-bl`) 하나에
    머리(`h2.wf-g`, 첫 줄 — 이슈 #20145 판단 11)와 행이 든다. 내 차례의 오래된 다시 띄우기(`sessionlist.OLD_RELAUNCH_MIN` 넘김)는 띄울 차례와 끊긴 회차로 나눠 접고, 대기의
    `issues.WAIT_FOLD_AFTER` 를 넘으면 접이마다 뒤 행을 「n건 더」에 접고 「대기 n건 모두 — 만든 순 「대기」」 줄로 넘긴다(판단 40). 최근 끝남은 판정 층
    셋(`flow.VERDICTS` — 띄울 차례 · 후속 확인 · 끝, 이슈 #2417 판단 12)으로 가르고 층이 하나뿐이어도 머리를 세운다. 7일
    넘은 띄울 차례·후속 확인(`old`)은 그 층 끝 접이에 들고, 구획 끝 줄은 `_done_ends`(목록 밖 안 본 리포트 · 오늘 처리 전부)다
    — 행이 0이어도 끝 줄이 있으면 구획이 선다(1회차 판단 44). 구획 알약은 `bucket_counts`(접이 행과 다른 칸이 세는 행을 빼고)다. 조각 갱신(태스크 8)이 이 함수의 출력을 통째로 바꿔 낀다. notes: 목록 머리 아래 알림 html(세션 목록의 낡음·조회 알림 — 조각이 함께
    갈아 끼우게 뿌리 안에 둔다). sub: 쪽 부제 글(묶음 수) — 조각을 받은 flow.js 가 `data-sub` 로 부제를 고친다.

    q: 거르기 칸 글(이슈 #2344 판단 5·7·41) — 행마다 `tracker.filter_match`(번호는 사슬 구성원 번호까지)로 묶음 안에서 거르고,
    빈 묶음은 숨고, 대기는 맞는 행을 다 싣는다(「모두」 줄 없음). 맨 앞에 「끝난 이슈까지 만든 순에서 보기 — n건」·「검색 창에서
    더 찾기」 두 줄(`guide`, made_n 이 그 n), 맞는 것이 없으면 한 줄 + 그 두 줄(판단 33). 뿌리에 `data-q` 를 달아 스크립트가 지금
    목록이 어느 글로 걸렀는지 안다.
    halts: 정지한 머지 큐 [(저장소 이름, 사유)](`merge_queue.halt_rows`) — 「내 차례」 끝 「머지 큐 몫」 층(`OTHER_CELLS`)의 정지 행. 이슈가 아니라
    거르는 동안은 숨는다. now: 정지 시각을 오늘이면 `HH:MM`, 아니면 날짜까지 쓰는 기준.
    wait_n: 대기 「모두」 줄의 n — 누르면 서는 만든 순 「대기」의 수(`tracker.made_count(state="open")`, `_wait_n`). 구획 알약의 수와
    다르다 — 대기 구획에는 세션 없는 진행·보류 이슈도 들고, 줄은 누른 뒤 보일 수를 말한다. None(못 셈)이면 수 없이 「대기 모두」.
    ends: 최근 끝남 끝 줄 재료 `{"unseen_more": 목록에 행이 없는 안 본 리포트 이슈 수, "today": recent.today_counts 또는 None}`(`_build`).
    None 이면 끝 줄은 늦게 닫힌 것이 잘렸을 때의 옛 「최근 처리에서 더 보기」뿐이다.
    works: `_build` 가 지은 일 색인 — 칸 글이 처음 이슈 번호인데 목록에 그 일의 행이 없을 때의 줄 재료. None 이면 그때 한 번 읽는다(`_work_index`).
    title_lines: 좁은 꼴 제목 줄 수(`title_lines`) — 뿌리 `style="--row-title-lines:N"`. None 이면 싣지 않고 CSS 공장값(1)이다.
    open_in: 이슈 여는 꼴(`open_in`, 이슈 #20445) — 뿌리 `data-open-in="pane|window|page"`(`web/issuewin.js` 가 읽는다). None 이면 싣지 않는다.
    order: 대기 칸 차례 설정(`flow.wait_prefs` 꼴, `_wait_prefs`, 이슈 #20421) — 접이 순서와 칸 머리 기준 한 줄, 작업 탭 맨 위 「다음 처리」
    카드(`nextcard.render`, 거르는 동안은 없다). None 이면 기준 줄도 카드도 없이 옛 그림이다.
    said: 칸 낱말이 든 내 글(`widefind.Said`, 이슈 #20525, `_find_more`) — 낱말이 제목에 없어도 그 낱말이 든 내 글이 행 번호(사슬 구성원 포함)로
    갔으면 맞는다. 제목만으로는 안 맞는 행은 그 글의 맞은 문장 한 줄(`row["said"]` → `said_html`)을 싣는다. None 이면 제목·번호만 본다.
    body: 본문 색인에서 맞은 이슈(`widefind.Body`) — 맨 끝 층 「본문·대화·결정에서 맞은 이슈 n건」(`body_section`, 화면에 행으로 선 번호는
    뺀다). 색인을 못 읽었으면(`state == "off"`) 길잡이에 `BODY_OFF` 한 줄. 0건 줄은 목록 행과 이 층 행이 모두 0일 때만 선다.

    asked: 「내 요청」 칩(이슈 #20525 판 2)이 켜졌으면 내 글이 간 이슈 번호 집합, None 이면 꺼짐 — 행 번호나 사슬 구성원이 그 집합에 드는 행만 남고
    (이슈 없는 세션 행은 빠진다) 글과 함께면 교집합이다. 켜진 동안은 글이 비어도 「거르는 중」이라 다른 탭 층·끝 층이 서고 접이는 펴지며, 정지 행·
    「다음 처리」 카드·대기 「모두」 줄·최근 끝남 끝 줄·정리 칸은 서지 않는다. 탭 수와 부제(`sub`)는 거르기 전 그대로다. 뿌리에 `data-asked="1"`, 첫
    자식에 보내기 전 묶음(`unsent_box` — 글이 비었을 때만). 맞는 행이 없으면 `ASKED_NONE` 과 「내 요청 필터 끄기」(글이 있으면 0건 줄). asked_ok 가 거짓이면
    내 요청을 못 읽었다 — 행 없이 `ASKED_OFF` 한 줄.

    빈 목록(거르지 않는데 구획이 하나도 없다)은 `EMPTY` 와 `EMPTY_HOW`(1회차 판단 30), 「새 이슈」 단추 하나다(4.2 빈 화면).
    맡길 거리는 도구줄 ⋯ 에 있다.

    tab: 그리는 탭(`TABS` — 작업·내가 할 일, 이슈 #20145 r2 8절 → #20243 판 3 → #20152 판 1) — 거르지 않을 때는 그 탭 행(`tab_of`)만
    그린다. 머지 큐 정지 행은 작업 탭에만 선다. 「내가 할 일」 탭 본문은 `mine_view.render_board` 가 그리고(작업 탭은 `_sections`), 최근
    끝남 끝 줄 재료(`ends` — 작업 일의 수다)를 안 쓴다. 조수·임시 조수·기술지원 행(`sec`·`field`)은 어느 탭에도 안 서고(이슈 #20243
    판단 1 — 기술지원 창 목록은 `/field`) 거를 때(`q`)만 끝 층 「조수·기술지원에서 n」(`HIDDEN_HEAD`, `data-xtab="hidden"`)에 선다.
    거를 때 차례는 맨 앞 「번호가 같은 이슈」 층(`data-same`, `_same_number` — 어느 행이든) → 지금 탭 구획들 → 다른 탭 층 「<탭 이름>
    탭에서 n」(`data-xtab="<탭>"`) → 끝 층이다(판단 28·3). 한 행은 이 층들 가운데 한 곳에만 선다(`list_tab` 으로 가른다). 뿌리의
    layout: 작업 탭 짜임(`LAYOUTS`, 이슈 #20619 — `_place`). 뿌리 `data-layout` 이 지금 짜임이다. 모르는 값은 `state`.
    `data-tab`·`data-tabcount` 는 `_tabs_attr` — 수는 거르기 전 전체 행의 `tab_counts` 다.

    보는 저장소(이슈 #20179 판 4 작업 5)는 부르는 쪽이 행을 거른 뒤 넘긴다(`scoped` — 고정 구획도 걸러진 행의 고정만 싣고, 0건이면 서지
    않는다, 판단 89). names: 「전체」의 저장소 이름 칸(`repo_cell`·정지 행의 줄 이름). scope: 거른 범위 키(「전체」 None) — 거르지
    않는데 그 범위에 열린 줄이 (숨긴 조수·기술지원 행까지) 어디에도 없으면 작업 탭 맨 앞에 r2 5절 빈 상태(`scope_empty`)가 서고, 끝난 행만 있으면 그 뒤에 최근 끝남이
    선다. 범위가 서면 최근 끝남 끝 줄 재료(`ends` — 저장소를 가리지 않는 수)는 쓰지 않는다. unpicked: 「안 정함」 열린 이슈 수(`repos.unpicked_open`) — 「저장소 없음」 빈 상태의 「안 정함 n건 보기」.

    정리 칸(이슈 #20179 판 5 작업 2): repo_view 는 `_repo_view` 의 값 — 보는 저장소가 「안 정함」이면 머리 글·행 꼬리의 「제안 X · 까닭」·그 아래
    어긋남 절이 서고, 어느 범위에서든 어긋나 보이는 행의 꼬리에 노란 「제목은 X」가 선다. 「저장소 없음」 빈 상태에는 제안이 그것인 이슈가
    선다. 머리 글(`sort_lead`)과 어긋남 절은 작업 탭에만 선다(「내가 할 일」 판은 제 행 꼴이다). 목록 뿌리의 `data-unpicked`·`data-mis` 는
    탭과 상관없이 30초 조각이 머리 링크를 고치는 재료다(`web/flow.js`) — 못 센 쪽은 속성이 없다."""
    import tracker
    tab = _tab(tab)
    layout = layout if layout in LAYOUTS else LAYOUTS[0]
    counts = tab_counts(rows, today=(now or dt.datetime.now()).date())
    tabs = _tabs_attr(tab, counts)
    q = (q or "").strip()
    # 관련 이슈 자식 행의 재료(이슈 #20284 2회차 R2-6) — 거르기·탭 가르기 전의 행 전부에서 찾는다(그 이슈가 화면에 안 서도 같은 행 재료)
    by_iid = {}
    for r in rows:
        if r["iid"] is not None:
            by_iid.setdefault(r["iid"], r)
    rows = _repo_decorate(rows, repo_view, scope)
    same, xtab = None, []
    chip = None if asked is None else Asked(dict.fromkeys(asked, "") if asked_ok else {}, asked_ok)
    # 글이나 「내 요청」 칩, 끊긴 PC(`pick` — 남길 이슈 번호들, 이슈 #20676)로 거르는 중 — 글이 있어야만 뜻이 있는 자리만 `q` 를 본다
    filtering = bool(q) or chip is not None or pick is not None
    if pick is not None:
        rows = [r for r in rows if not r["free"] and any(i in pick for i in (r["iid"], *_find_ids(r)))]
    if chip is not None:
        rows = [r for r in rows if not r["free"] and any(i in chip.at for i in (r["iid"], *_find_ids(r)))]
    if q:
        got = []
        for r in rows:
            ids = () if r["free"] else [r["iid"], *_find_ids(r)]
            first = workspan.brief_first(r["work"]) if r.get("work") else None
            if not tracker.filter_match(q, filter_title(r), ids, first, said=said.words_for(ids) if said else ()):
                continue
            line = said.line_for(q, ids, filter_title(r), first) if said and ids else None
            got.append(dict(r, said=line) if line is not None else r)   # 공유 행은 고치지 않는다
        rows = got
        same = _same_number(rows, q)
        rows = [r for r in rows if r is not same]
    if filtering:
        xtab = [r for r in rows if list_tab(r) != tab]
    # 본문 층에서 뺄 번호 — 화면에 행으로 서는 것(지금 탭 구획·「번호가 같은 이슈」·다른 탭 층·끝 층)의 번호와 사슬 구성원
    shown = {i for r in ([same] if same else []) + rows if not r["free"] for i in (r["iid"], *_find_ids(r))} if q else set()
    # 빈 상태 「<이름>에 열린 이슈 0건」은 숨긴 조수·기술지원 행까지 본다 — 그 범위에 열린 창이 있으면 이슈 목록은 그냥 빈 목록이다
    opened = any(r["bucket"] != "done" for r in rows)
    # 이슈 목록은 그 탭 행만(이슈 #20243 판단 1 → #20152 판 1) — 조수·기술지원 행은 거를 때 끝 층에만 선다
    rows = [r for r in rows if list_tab(r) == tab]
    if scope is not None or tab not in ("work", "done"):
        # 끝 줄 재료(안 본 리포트·오늘 처리)는 작업 일의 수이고 저장소를 가리지 않는다 — 잘렸을 때의 「더 보기」만 남는다
        ends = None
    # 일 한 줄의 재료는 거른 뒤 보이는 행 모두(「번호가 같은 이슈」·다른 탭 층·끝 층도 화면에 선다) — 「목록에 k건」은 보이는 행을 센다
    works_attr, wline = work_filter(q, [r.get("work") for r in ([same] if same else []) + rows + xtab],
                                    (lambda: works) if works is not None else _work_index)
    stops = ("" if filtering or tab != "work"
             else "".join(_halt_row(lab, why, now or dt.datetime.now(), names=names) for lab, why in halts))
    halts = halts if stops else ()
    lead = (scope_empty(scope, unpicked, token, (repo_view or {}).get("sug_none") or ()) if scope is not None and tab == "work"
            and not filtering and not stops and not opened else "")
    n_sort = sum(1 for r in rows if r.get("repo_pick") == "sort")
    if scope == "" and tab == "work" and not filtering and n_sort:
        lead = sort_lead(n_sort)
    if tab == mine.TAB:
        import mine_view         # 늦은 import — mine_view 가 이 모듈을 싣는다
        notes = notes.replace(FLOW_PENDING, FLOW_PENDING_QUIET)
        board = mine_view.render_board(rows, token=token, today=(now or dt.datetime.now()).date(), now=now, filtering=filtering)
        out = [board] if board else []
    else:
        out = _sections(rows, token=token, now=now, filtering=filtering, stops=stops, halts=halts, ends=ends, wait_n=wait_n, names=names, by_iid=by_iid, tab=tab, order=order,
                        layout=layout, pick=pick)
    # 거를 때 서는 층(판단 28·이슈 #20243 판단 3) — 친 번호와 똑같은 이슈는 어느 행이든 맨 앞, 다른 탭에서 맞은 행은 그 탭 층,
    # 맞은 조수·기술지원 행은 끝 층. 한 행은 `list_tab` 으로 한 층에만 든다. `data-same` 의 값 `tab` 은 이 탭의 행이라는 뜻이다 — 화면이 칸 안
    # 수를 셀 때 본다(`issuefind.js`, 이슈 #20659)
    if same is not None:
        out.insert(0, f'<section class="wf-b" id="wf-g-same" aria-label="{SAME_NAME}" data-same="{"tab" if list_tab(same) == tab else ""}">'
                      f'<div class="wf-bl"><h2 class="wf-g" title="친 번호와 똑같은 이슈 — 어느 탭이나 조수·기술지원 이슈여도 맨 앞에 선다">{SAME_NAME}</h2>'
                      # 조수·기술지원 행이면 끝 층과 같은 꼴(그 창 대화 링크, 조수는 창 표지) — 친 글에 따라 누름 결과가 갈리지 않게(판 3 리뷰 M1)
                      f'{row_html(same, token=token, now=now, hide=tab_of(same) in WINDOW_TABS, names=names, by_iid=by_iid)}</div></section>')
    for other in (k for k, _n in TABS if k != tab):
        part = [r for r in xtab if list_tab(r) == other]
        if not part:
            continue
        head = f"{TAB_NAME[other]} 탭에서 {len(part)}"
        out.append(f'<section class="wf-b" id="wf-g-xtab-{other}" aria-label="{ui.esc(head)}" data-xtab="{other}">'
                   f'<div class="wf-bl"><h2 class="wf-g" title="필터는 탭을 가로지른다 — {TAB_NAME[other]} 탭에서 맞은 이슈">'
                   f'{ui.esc(head)}</h2>{"".join(row_html(r, token=token, now=now, names=names, by_iid=by_iid) for r in part)}</div></section>')
    hidden = [r for r in xtab if list_tab(r) not in TAB_NAME]
    if hidden:
        head = hidden_head(hidden)
        tip = ("이슈 목록에 안 서는 조수·기술지원 이슈 가운데 맞은 것 — 누르면 그 창" if all(tab_of(r) in WINDOW_TABS for r in hidden)
               else "이슈 목록에 안 서는 조수·기술지원 이슈와 배치 세션·자동 수리 이슈 가운데 맞은 것")
        out.append(f'<section class="wf-b" id="wf-g-xtab" aria-label="{ui.esc(head)}" data-xtab="hidden">'
                   f'<div class="wf-bl"><h2 class="wf-g" title="{tip}">'
                   f'{ui.esc(head)}</h2>{"".join(row_html(r, token=token, now=now, hide=tab_of(r) in WINDOW_TABS, names=names, by_iid=by_iid) for r in hidden)}</div></section>')
    # 끝 층 셋 — 제목이 맞는 다른 이슈(이슈 #20645) → 「본문·대화·결정에서 맞은 이슈 n건」(이슈 #20525) → 낱말 일부만 맞는 이슈. 위 층들에 선
    # 번호는 빼고, 남은 것이 없으면 서지 않는다
    if q:
        out += [x for x in (near_section(near, q, shown=shown), body_section(body, shown=shown), part_section(near, shown=shown)) if x]
    # 어긋남 절(이슈 #20179 판 5 작업 2)은 「안 정함」 범위의 작업 탭 아래 — 「내가 할 일」 판에는 세우지 않는다
    mis_rows = None if repo_view is None else repo_view.get("mis_rows")
    if scope == "" and tab == "work" and not filtering and mis_rows:
        out.append(mis_section(mis_rows, repo_view, token=token, now=now))
    # 범례는 도구줄 ⋯ 「행 읽는 법」에 있다(#2280 판단 88, 이슈 #20145)
    dsub = f' data-sub="{ui.esc(sub)}"' if sub else ""
    dq = (f' data-q="{ui.esc(q)}"' + near_attr(near) if q else "") + asked_attr(chip)
    # 제목 줄 수(이슈 #20284 판단 25) — 쪽과 30초 조각이 이 뿌리를 통째로 갈아 끼우니 설정을 바꾸면 다음 조각부터 함께 바뀐다
    # 따로 창이면 그 창 크기(「따로 창 크기」 설정)를 함께 싣는다 — `web/popout.js` `features` 가 읽는다(머리 「따로 열기」 단추를 끈 콘솔에도 선다)
    dopen = (f' data-open-in="{ui.esc(open_in)}"' if open_in else "") + (
        f' data-popout-size="{ui.esc(ui.popout_size())}"' if open_in == "window" else "")
    dtl = f' style="--row-title-lines:{int(title_lines)}"' if title_lines is not None else ""
    # 접이의 이 기기 기억과 모두 펼치기의 범위(이슈 #20681, web/foldall.js) — 「내가 할 일」 보드에는 펼칠 행이 없다
    keep = f' data-foldmem="issues/{tab}" data-foldbox="rows"' if tab != mine.TAB else ""
    heads = (f' data-unpicked="{int(unpicked)}"' if unpicked is not None else "") + (f' data-mis="{len(mis_rows)}"' if mis_rows is not None else "")
    # 조각의 변경 번호(이슈 #20326) — 작업 탭 쓰기 뒤 다시 받은 이 조각을 web/flow.js 가 `wdFresh.adopt` 에 돌려준다. 전체 쪽은 <body> 가 싣는다
    if fresh is not None:
        heads += f' data-fresh-seq="{int(fresh[1])}" data-fresh-boot="{ui.esc(fresh[0])}"'
    if chip is not None and not out and (not q or not chip.ok):
        page = asked_line(chip, TAB_HREF[tab])
    elif pick is not None and not out and not q:
        page = '<p class="empty">이 PC 의 열린 이슈가 없다</p>'
    elif tab == "done" and not filtering:
        # 끝남 탭에 7일 안 행이 없으면 본문 앞에 한 줄(이슈 #20361 4절 4번) — 7일 넘은 접이는 그 아래에 그대로 선다
        none = "" if any(not r.get("old") for r in rows) else f'<p class="wf-none">{ui.esc(DONE_NONE)}</p>'
        page = lead + none + "".join(out)
    elif out or filtering or lead:
        page = lead + "".join(out)
    else:
        page = empty_list(done_aside=tab == "work" and bool(counts["done"]["n"]))
    return (f'<div class="wf-list lite" data-pane="list" aria-label="작업 목록" data-layout="{layout}"{keep}{dsub}{dq}{tabs}{works_attr}{heads}{dopen}{dtl}>'
            + unsent_box(token, q, chip) + jump_card(q)
            + guide(q if asked_ok else "", nomatch=bool(q) and asked_ok and not out, made=True, made_n=made_n, wline=wline,
                    asked=chip is not None and asked_ok,
                    note=BODY_OFF if q and body is not None and body.state == "off" else "") + notes + page + "</div>")


def empty_list(done_aside=False):
    """이슈가 0건일 때(4.2 「빈 화면의 맡길 거리 고르기」) — 한 줄, 누르면 어디가 열리는지(1회차 판단 30), 「새 이슈」 단추 하나.
    단추는 도구줄의 것과 같은 꼴이다 — `web/newissue.js` 가 위임으로 받아 같은 쪽에서 판을 연다. done_aside: 작업 탭이 비었는데 끝남 탭에
    행이 있다(이슈 #20361 4절 6번) — 「닫힌 이슈도 없다」 대신 「열린 이슈도 도는 세션도 없다」 + 「끝난 것은 「끝남」 탭에」."""
    import newissue              # 늦은 import — newissue 가 issues 를 싣는다
    head = f"{ui.empty(EMPTY_OPEN)}<p class=\"wf-empty-how\">{ui.esc(EMPTY_DONE)}</p>" if done_aside else ui.empty(EMPTY)
    return (f'<div class="wf-empty">{head}<p class="wf-empty-how">{ui.esc(EMPTY_HOW)}</p>'
            f'{newissue.button(empty=True)}</div>')


UNSEEN_MORE = "안 본 리포트 {n:,}건 더 — 할 일에서"
TODAY_ALL = "오늘 처리 전부 — 닫힘 {close:,} · 머지 {merge:,} · 리포트 {report:,}"
TODOS_HREF = "/todos"


def _todos_on():
    """할 일 화면(`/todos`)이 메뉴 모집단(`hotkeys.screens()`)에 있나 — 없으면 「할 일에서」 줄을 세우지 않는다(갈 곳 없는 링크)."""
    import hotkeys
    try:
        return any(p == TODOS_HREF for p, _l, _g in hotkeys.screens())
    except Exception:  # noqa: BLE001 — 메뉴 모집단 하나 때문에 목록이 죽으면 안 된다
        return False


def _done_ends(mine, ends, filtering, *, unseen_only=False):
    """최근 끝남 구획 끝 줄(1회차 판단 17·18·44) — 위에서부터 「안 본 리포트 n건 더 — 할 일에서」(목록에 행이 없는 안 본 리포트 이슈가
    있고 할 일 화면이 있을 때), 「오늘 처리 전부 — 닫힘 a · 머지 b · 리포트 c」(오늘 셋 가운데 하나라도 있을 때, 만든 순 「처리된 순」).
    오늘 수를 못 읽었거나 모두 0인데 늦게 닫힌 것이 잘렸으면(`closed_more`) 옛 「최근 처리에서 더 보기」가 그 자리에 선다.
    거르는 동안은 둘 다 없다(서버) — 화면 거르기(`web/issuefind.js`)는 `data-wmore` 로 숨긴다. 줄이 없으면 빈 글.
    unseen_only: 작업 탭의 「안 본 리포트」 구획(이슈 #20361 설계 7.1) — 안 본 리포트 줄만 선다. 오늘 처리·잘림 줄은 끝남 탭 몫이다."""
    import flow
    if filtering:
        return ""
    ends = ends or {}
    lines = []
    n = int(ends.get("unseen_more") or 0)
    if n > 0 and _todos_on():
        lines.append(f'<a class="wf-more wf-more-un" href="{ui.esc(ui.addr(TODOS_HREF))}" data-wmore'
                     + ui.tip("최근 24시간 리포트 가운데 그 뒤로 이슈를 안 연 것 — 이 목록에 행이 없는 이슈만 센다")
                     + f'>{ui.icon("description")}{ui.esc(UNSEEN_MORE.format(n=n))}</a>')
    if unseen_only:
        return f'<div class="wf-ends">{"".join(lines)}</div>' if lines else ""
    today = ends.get("today") or {}
    if any(int(today.get(k) or 0) for k in ("close", "merge", "report")):
        text = TODAY_ALL.format(**{k: int(today.get(k) or 0) for k in ("close", "merge", "report")})
        lines.append(f'<a class="wf-more" href="{ui.esc(ui.addr(flow.DONE_MORE_HREF))}" data-wmore'
                     + ui.tip("오늘 닫힘·머지·리포트 수 — 누르면 만든 순 「처리된 순」") + f'>{ui.esc(text)}</a>')
    elif max((r.get("closed_more") or 0 for r in mine), default=0):
        lines.append(f'<a class="wf-more" href="{ui.esc(ui.addr(flow.DONE_MORE_HREF))}" data-wmore'
                     + ui.tip(f"최근 끝남은 늦게 닫힌 {flow.DONE_CAP}개만 싣는다 — 그 앞은 만든 순 「처리된 순」에")
                     + '>최근 처리에서 더 보기</a>')
    return f'<div class="wf-ends">{"".join(lines)}</div>' if lines else ""


def subtitle(rows, tab="work", today=None, layout="state"):
    """쪽 머리 줄 — 칸 알약과 같은 셈(`bucket_counts`, 판단 29). 작업 탭은 그 탭에 서는 행(`list_tab`)만 센다 — 조수·기술지원 행과 끝남 탭 행은 안
    센다(이슈 #20243 판단 1, #20619). 탭 수는 제목 줄 탭(`data-tabcount`)이 말한다. 「내가 할 일」 탭은 그 탭의 구획 여섯(`mine.SECTIONS`)의 행
    수다(이슈 #20152 판 1). 「끝남」 탭은 작업 갈래 전부(`tab_of`)를 센다(이슈 #20361 4절 2번) — 최근 끝남에 그 탭 행이 든다."""
    if tab == mine.TAB:
        import mine_view
        n = {k: 0 for k, _name in mine.SECTIONS}
        for key, pairs in mine_view.sections([r for r in rows if tab_of(r) == mine.TAB], today or dt.date.today()):
            n[key] = len(pairs)
        return " · ".join(f"{name} {n[k]}" for k, name in mine.SECTIONS)
    n = bucket_counts([r for r in rows if (tab_of(r) if tab == "done" else list_tab(r)) == "work"], layout=layout)
    # 고정(짜임 `pins`)·계정 한도(이슈 #20290)·막힘은 있을 때만
    some = {k: f"{name} {n[k]} · " if n.get(k) else "" for k, name in (("pc", "PC 닿지 않음"), ("pin", PIN_NAME), ("lim", "계정 한도"), ("block", "막힘"))}
    return (f'{some["pc"]}{some["pin"]}내 차례 {n["me"]} · 진행 중 {n["run"]} · {some["lim"]}기다림 {n["resv"]} · {some["block"]}'
            f'최근 끝남 {n["done"]} · 대기 {n["wait"]}')


def pin_rows(conn, *, now=None, viewer=None, stages=False):
    """고정 행(이슈 #20011 판 2 D1) — 대화 목록 맨 위 고정 자리의 재료(옛 「지금」 화면도 썼다). 차례별 보기 고정 구획(`render_list`)과 같은
    집합·같은 차례가 되게 흐름 행에서 뽑는다 — `flow.collect(pins=True)` 가 목록 상한·최근 끝남 밖의 고정 이슈까지 모집단에
    더하고(보관·조각은 거기서 빠진다), `r.get("pin")` 인 행을 `tracker.pin_key` 로 안정 정렬한다. 고정한 닫힌 이슈도 실린다.
    stages: 단계 재료도 모은다(이슈 #20145 — 대화 목록 고정 절의 「단계 낱말 · 까닭」). 옛 「지금」은 단계를 안 그려 껐다."""
    import flow
    kw = {} if viewer is None else {"viewer": viewer}
    got = flow.collect(conn, now=now, branches=False, pins=True, stages=stages, **kw)
    got.pop("notes", None)
    got.pop("stale", None)
    return _pins_of(flow.rows(**got))


def _pins_of(rows):
    """흐름 행 → 고정 행(`r.get("pin")`)만 `tracker.pin_key` 로 안정 정렬(이슈 #20011 판 2) — `pin_rows` 와 `talk_top` 이 같이 쓴다.
    자동 수리 이슈(`job`, 이슈 #20277)는 고정해도 고정 자리에 안 선다 — 그 잡 줄이 보인다."""
    import tracker
    return sorted((r for r in rows if r.get("pin") and not r.get("job")), key=tracker.pin_key)


def title_lines(conn):
    """보는 사람의 이슈 목록 제목 줄 수(`issues.row_title_lines`, 이슈 #20284). 못 읽으면 한 줄이다 — 설정 하나 때문에 목록이 서면 안 된다."""
    import auth
    import defaults
    try:
        return int(defaults.get(conn, "issues.row_title_lines", auth.acting_user()))
    except Exception:  # noqa: BLE001
        return 1


def open_in(conn):
    """보는 사람의 이슈 여는 꼴(`issues.open_in`, 이슈 #20445) — `pane`·`window`·`page`. 못 읽거나 선택지 밖이면 공장값 `pane`."""
    import auth
    import defaults
    try:
        v = defaults.get(conn, "issues.open_in", auth.acting_user())
    except Exception:  # noqa: BLE001
        return "pane"
    return v if v in ("pane", "window", "page") else "pane"


def _open_in():
    """`open_in` 을 제 연결로 — 쪽과 조각이 `render_list(open_in=)` 에 싣는다."""
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return "pane"
    try:
        return open_in(conn)
    finally:
        conn.close()


def issuewin_doc_tags():
    """이슈 정보·대화 면의 이슈 창 자산 태그(이슈 #20445 판 1) — 표지 문서(`ui.iwin_on()`)이거나 설정이 `page` 가 아닐 때만.
    설정이 `page` 인 보통 문서에는 한 글자도 안 더해 「화면째」 바이트가 그대로다."""
    return ui.issuewin_tags() if ui.iwin_on() or _open_in() != "page" else ""


def layout_of(conn):
    """보는 사람의 이슈 목록 짜임(`issues.layout`, 이슈 #20619) — `LAYOUTS`. 못 읽거나 선택지 밖이면 공장값."""
    import auth
    import defaults
    try:
        v = defaults.get(conn, "issues.layout", auth.acting_user())
    except Exception:  # noqa: BLE001
        return LAYOUTS[0]
    return v if v in LAYOUTS else LAYOUTS[0]


def _layout():
    """`layout_of` 를 제 연결로 — 쪽과 조각이 부제·`render_list(layout=)`·짜임 단추에 같은 값을 싣는다."""
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return LAYOUTS[0]
    try:
        return layout_of(conn)
    finally:
        conn.close()


def _layout_locked():
    """팀이 짜임 칸을 잠갔나 — 못 읽으면 안 잠긴 것으로(저장은 서버가 다시 거절한다)."""
    import defaults
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return False
    try:
        return defaults.is_locked(conn, "issues.layout")
    except Exception:  # noqa: BLE001
        return False
    finally:
        conn.close()


def _title_lines():
    """`title_lines` 를 제 연결로 — 쪽과 조각이 `render_list(title_lines=)` 에 싣는다."""
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return 1
    try:
        return title_lines(conn)
    finally:
        conn.close()


def _wait_prefs():
    """대기 칸 차례 설정을 제 연결로 — 쪽과 조각이 `render_list(order=)` 에 싣는다(`_title_lines` 와 같은 관용: 못 읽으면 공장값)."""
    import auth
    import flow
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return dict(flow.WAIT_DEFAULT)
    try:
        return flow.wait_prefs(conn, auth.acting_user())
    finally:
        conn.close()


def _viewer():
    """조립 함수에 넘길 인자 — 팀 모드의 로그인한 사람만 `viewer` 로 싣는다(「내 차례」가 남의 몫을 뺀다).
    개인 모드는 빈 인자라 조립 함수를 지금과 똑같이 부른다."""
    import auth
    who = auth.acting_user()
    return {} if who is None else {"viewer": who}


# 세션 목록 첫 수집 중 알림(이슈 #2417 판단 30) — 세션 목록의 「모으는 중」(`sessionlist.PENDING`) 대신 이 화면의 말로.
# `data-pending` 은 `web/flow.js` 의 5초 재조회 표식이라 꼭 남긴다
FLOW_PENDING = ('<div data-pending>' + ui.alert("세션 상태를 받는 중",
                                                "진행 중 이슈의 꼬리가 잠시 비어 있다. 끝난 이슈의 리포트·후속은 이미 맞다")
                + '</div>')
# 「내가 할 일」 탭의 같은 표식(이슈 #20152 판 1 최종 리뷰 3) — 판 위에 알림을 세우면 완료(`/issues/<id>/state` 가 세션 목록 캐시를
# 비운다) 뒤 목록에서 판이 64~72px 밀린다. 이 탭은 세션 꼬리를 그리지 않으니 알림 없이 5초 재조회 표식만 숨겨 둔다
FLOW_PENDING_QUIET = '<div data-pending hidden></div>'


LAST_STAGE = {}      # 이슈 id → 목록이 마지막으로 낸 단계 낱말(이슈 #20145 r2 16절 — 상태 표시줄 「내 차례」 줄이 빌린다)


def _build(now):
    """(행, 알림, 낡음 html, 끝 줄 재료, 일 색인) — 끝 줄 재료는 `render_list(ends=)` 가 받는 `{"unseen_more", "today"}` 다. 한 연결로 모은다.
    일 색인(`workspan.index`)은 여기서 한 번 짓고 행(`flow.build`)·거르기 길잡이 수(`_made_n`)·칸 아래 한 줄(`render_list(works=)`)이
    나눠 쓴다 — 번호를 칠 때마다 오는 조각이 색인을 세 번 짓지 않게(이슈 #20134 머지 전 리뷰 Important 2)."""
    import flow
    import sessionlist as sl
    import tracker
    conn = tracker.connect()
    try:
        kw = _viewer()
        works = workspan.safe_index(conn, "flow_view._build")
        rows, notes, stale = flow.build(conn, now=now, works=works, **kw)
        global LAST_STAGE      # 새 dict 를 지어 한 번에 바꿔 끼운다 — 비웠다 채우는 사이에 상태 표시줄이 읽으면 단계가 빠진다
        LAST_STAGE = {r["iid"]: r["stage"]["w"] for r in rows if r.get("iid") is not None and r.get("stage")}
        _attach_code(conn, rows, now)
        _attach_mine(conn, rows, (now or dt.datetime.now()).date(), now=now)
        _attach_give(conn, rows)
        _attach_wend(conn, rows)
        outpulse.attach(conn, rows, (now or dt.datetime.now()).timestamp())
        _attach_lostpc(conn, rows, _epoch(now))
        ends = {"unseen_more": _attach_unseen(conn, rows, now, viewer=kw.get("viewer")), "today": _today_counts(conn, now)}
        return (_attach_next(conn, _attach_boards(conn, rows)), notes, (FLOW_PENDING if stale == sl.PENDING else stale),
                ends, works)
    finally:
        conn.close()


def _attach_lostpc(conn, rows, at):
    """끊긴 PC 의 이슈에 앞일(`row["lostpc"]`, 이슈 #20676)을 단다. 세션을 받는 다른 PC 가 없으면 아무것도 안 읽는다."""
    import pclost_view
    pclost_view.attach(conn, rows, at)


def pc_param(qs):
    """쿼리 `pc=<PC>` 의 이름, 없으면 빈 글 — 그 PC 의 이슈만 남기고 맨 위에 띠를 세운다(알림이 여기로 온다)."""
    return ((qs or {}).get("pc") or [""])[0][:64]


def _pc_pick(token, pc, now):
    """`render_list` 에 넘길 `(알림 자리 앞에 설 띠, pick 인자)`. PC 로 안 거르면 빈 글과 빈 인자다."""
    if not pc:
        return "", {}
    import pclost_view
    head, ids = pclost_view.picked(token, pc, _epoch(now))
    return head, {"pick": frozenset(ids)}


def _attach_unseen(conn, rows, now, *, viewer=None, only=False):
    """안 본 리포트(1회차 판단 17·43)를 행에 단다 — 할 일과 같은 판정(`next_action.report_hits`, 24시간 창, 이슈마다 최신 리포트 하나)을
    한 번 불러 이슈 집합을 짓고, 이슈 행마다 `row["unseen"] = sorted(집합 & ({iid} | member_ids))`. 이슈 없는 행은 빈 목록.
    돌려주는 값은 목록에 행이 없는(어느 행의 iid 도 구성원도 아닌) 안 본 이슈 수 — 「안 본 리포트 n건 더」의 n.
    판정이 터지면 표지 없이(모두 빈 목록) 0 — 표지 하나 때문에 목록이 죽으면 안 된다.

    열람 문턱(`tracker.seen_mark` 는 앞 열람 뒤에 새 리포트·확인 요청이 없으면 일부러 안 쓴다)은 판정이 아니라 쓰기 쪽 규칙이라
    여기서 건드리지 않는다(계획 「코드 대조로 고친 사실」 첫 줄).

    only: 행들의 번호와 구성원만 이슈마다 조회한다(`report_hits(iid=)`) — 판 하나(`render_panel`)가 24시간 창 전체를 읽지 않게. 이때
    돌려주는 수는 늘 0 이다(목록 밖을 세지 않는다)."""
    for r in rows:
        r["unseen"] = []
    try:
        import next_action
        at, who = now or dt.datetime.now(), next_action.reader(conn, viewer)
        if only:
            want = {int(i) for r in rows if not r["free"] for i in (r["iid"], *(r.get("member_ids") or ()))}
            hits = [h for i in sorted(want) for h in next_action.report_hits(conn, at, who, iid=i)]
        else:
            hits = next_action.report_hits(conn, at, who)
        hit = {int(h["iid"]) for h in hits if h.get("iid") is not None}
    except Exception:  # noqa: BLE001
        return 0
    covered = set()
    for r in rows:
        if r["free"]:
            continue
        mine = {int(r["iid"]), *(int(i) for i in (r.get("member_ids") or ()))}
        covered |= mine
        r["unseen"] = sorted(hit & mine)
    return len(hit - covered)


def _today_counts(conn, now):
    """오늘 처리 수 `{"close", "merge", "report"}`(`recent.today_counts`, 접기 전 사건 수 — 이슈 없는 행도 센다). 못 읽으면 None."""
    try:
        import recent
        return recent.today_counts(recent._rows(conn, recent.today_since(now), recent.MAX_N))
    except Exception:  # noqa: BLE001
        return None


def _attach_code(conn, rows, now):
    """끝남 뒤 단계(이슈 #2415 R25·판단 22)를 행에 단다 — 최근 끝남 행과 가운데 체크(`center == "ok"`, 머지됨)가 서는 행만
    `codestage_facts.for_rows` 에 한 번에 넘긴다(요청 읽기·git 판정 한 벌, git 은 `deploymark` 기억). 셈이 터지면 단 것을
    거둬 지금 꼴로 그린다 — 단계 셈 하나로 목록이 죽지 않는다."""
    pick = [r for r in rows if not r.get("free") and (r.get("bucket") == "done" or r.get("center") == "ok")]
    if not pick:
        return
    try:
        import codestage_facts
        codestage_facts.for_rows(conn, pick, now or dt.datetime.now())
    except Exception:  # noqa: BLE001
        for r in pick:
            r.pop("code", None)
            r.pop("code_meta", None)


def _attach_give(conn, rows):
    """맡길 수 있는 행에 `row["give"]` 를 단다(이슈 #20619) — ⋯ 의 「맡기기」 줄이 읽는다. 맡길 거리 화면과 같은 규칙이고 세션 상태는 이 목록이 이미
    든 `now` 를 쓴다. 읽다 터지면 그 줄만 안 선다."""
    try:
        import delegate_model
        import delegate_view
        iids = [r for r in rows if not r.get("free") and r.get("iid") is not None]
        busy = {r["iid"] for r in iids if r.get("now") in delegate_model.BUSY}
        got = delegate_view.givable(conn, {r["iid"] for r in iids if _iss_state(r) == "open"}, busy=busy)
        for r in iids:
            r["give"] = r["iid"] in got
    except Exception:  # noqa: BLE001 — 줄 하나 때문에 목록이 죽지 않는다
        for r in rows:
            r.pop("give", None)


def _attach_wend(conn, rows):
    """매주 하는 일의 행에 `row["wwas"]`(「이번 차례 끝」의 확인 칸)를 단다 — 어느 탭의 누구 일이든 ⋯ 가 이슈째 닫는 「완료로」 대신 차례만 끝낸다
    (이슈 #20619). 읽다 터지면 지금처럼 「완료로」다."""
    try:
        import mineweekact
        recs = [{**r["issue"], "id": r["iid"]} for r in rows if not r.get("free") and r.get("iid") is not None and r.get("issue")]
        got = mineweekact.was_map(conn, recs)
    except Exception:  # noqa: BLE001 — 줄 하나 때문에 목록이 죽지 않는다
        got = {}
    for r in rows:
        r["wwas"] = got.get(r.get("iid"), "")


def _attach_mine(conn, rows, today, now=None):
    """「내가 할 일」 행(`tab_of == "mine"`, 이슈 #20152 판 1)마다 판 재료 `row["mb"]`(`mine_view.item_of`)를 싣는다 — DB 를 읽는 유일한 자리다.
    한 번씩 읽는다: 본문·태그·기한·`updated`·고정(`issue_task`), 첫 프로젝트 이름(`project` JOIN `issue_project`), 기록(`issue_log`,
    `issue_id IN (…)` 한 번), 팀 번호대(`teamrange` 범위 한 번). 읽다 터지면 실은 것을 거둔다 — 판은 행 값만으로 그린다(`_attach_code`
    와 같은 관용, 싣기 하나로 목록이 죽지 않는다).

    매주 하는 일(판 3)은 그 앞에 `_attach_week` 가 `row["week"]` 를 먼저 싣는다 — `mb`(`item_of_row`)가 그것을 읽는다. now: 그 때(초안 상태·
    다음 차례) — 안 주면 지금."""
    pick = [r for r in rows if not r.get("free") and r.get("iid") is not None and tab_of(r) == mine.TAB]
    if not pick:
        return
    try:
        import mine_view
        import teamrange
        _attach_week(conn, pick, now or dt.datetime.combine(today, dt.datetime.now().time()))
        ids = sorted({int(r["iid"]) for r in pick})
        marks = ",".join("?" * len(ids))
        recs = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, body, tags, due, updated, assignee, pinned, pin_rank, state, done_at FROM issue_task"
            f" WHERE id IN ({marks})", ids)}
        proj = {}
        for r in conn.execute("SELECT ip.issue_id, p.name FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                              f" WHERE ip.issue_id IN ({marks}) ORDER BY ip.issue_id, p.id", ids):
            proj.setdefault(r["issue_id"], r["name"])
        logs = {}
        for r in conn.execute(f"SELECT id, issue_id, at, text, src_kind FROM issue_log WHERE issue_id IN ({marks}) ORDER BY id", ids):
            logs.setdefault(r["issue_id"], []).append(dict(r))
        ranges = teamrange.ranges_of(conn)
        for r in pick:
            i = int(r["iid"])
            r["mb"] = mine_view.item_of(r, today, rec=recs.get(i), project=proj.get(i, ""), logs=logs.get(i, ()),
                                        team=ranges is not None and teamrange.in_range(ranges, "issue", i))
    except Exception:  # noqa: BLE001
        for r in pick:
            r.pop("mb", None)
            r.pop("week", None)


def _week_live():
    """산 세션 번호 앞 8자 집합(예비 세션은 뺀다), 등록부를 못 읽었으면 None(→ 초안 상태는 `make`, 선행 점검 F16). `launch_bg_id` 가 낸 8자와 견준다."""
    import sessguard
    try:
        return {str(x["bg"])[:8] for x in sessguard.shown_rows() if not x.get("spare")}
    except sessguard.RegistryError:
        return None


def _fresh_report(reports, draft_at):
    """띄운 때(`draft_at`) 이후에 붙은 리포트가 있나 — `mineweek.draft_state` 의 `ready` 판정과 같은 잣대."""
    import mineweek
    since = mineweek._stamp(draft_at)
    return any(c is not None and (since is None or c >= since) for c in (mineweek._stamp(x[1]) for x in reports))


def _attach_week(conn, pick, now):
    """「내가 할 일」 행 가운데 반복 줄(`issue_repeat`)이 있는 행에 `row["week"]` 를 싣는다(이슈 #20152 판 3 계획이 정한 것 6·9) —
    `{"days", "job", "job_name", "draft"(상태 열쇠), "st"(`mineweek.draft_state` 결과), "lead", "was", "next"(다음 차례 `YYYY-MM-DD`),
    "jobs"(`batch.draft_jobs`), "taken"({작업 키: 쥔 열린 이슈 번호}), "home"(실패일 때 「배치에서 보기」 주소)}`.
    팀 행·닫힌 행에는 안 싣는다. 요청에 한 번씩 읽는다: 반복 줄(`tracker.repeat_map`), 작업 목록과 쥔 이슈(반복 줄이 있으면), 작업 키가 있는 행의
    리포트(한 번)·산 세션 등록부(한 번, 띄운 차례만)·작업 이력(키마다 `batch.draft_runs`). 터지면 부르는 쪽(`_attach_mine`)이 거둔다.
    `jobs`·`taken` 은 폰 시트(목록 행에서 지어진다)도 「초안」 줄을 세워야 해서 목록에서도 싣는다."""
    import mineweek
    import mineweekact
    import teamrange
    import tracker
    for r in pick:
        r.pop("week", None)
    rows = [r for r in pick if not r.get("team") and not r.get("closed") and _iss_state(r) != "done"]
    reps = tracker.repeat_map(conn, [int(r["iid"]) for r in rows])
    if not reps:
        return
    ranges = teamrange.ranges_of(conn)
    rows = [r for r in rows if int(r["iid"]) in reps and not (ranges is not None and teamrange.in_range(ranges, "issue", int(r["iid"])))]
    if not rows:
        return
    import batch
    today, lead = now.date(), mineweekact.lead(conn)
    jobs = batch.draft_jobs(conn)
    by_key = {j["key"]: j for j in jobs or ()}
    taken = {r["job"]: r["issue_id"] for r in conn.execute(
        "SELECT r.issue_id, r.job FROM issue_repeat r JOIN issue_task i ON i.id=r.issue_id WHERE r.job<>'' AND i.state<>'done'")}
    keyed = [r for r in rows if reps[int(r["iid"])]["job"]]
    reports = {}
    if keyed:
        ids = sorted({int(r["iid"]) for r in keyed})
        for x in conn.execute(f"SELECT id, issue_id, created FROM issue_report WHERE issue_id IN ({','.join('?' * len(ids))})", ids):
            reports.setdefault(x["issue_id"], []).append((x["id"], x["created"]))
    live, live_read, homes = None, False, None
    for r in rows:
        iid = int(r["iid"])
        rep, st = reps[iid], None
        due = str((r.get("issue") or {}).get("due") or "")[:10]
        key = rep["job"]
        job = by_key.get(key)
        if key and due:
            try:
                eve = f"{dt.date.fromisoformat(due) - dt.timedelta(days=1)}T00:00:00"
            except ValueError:
                eve = ""
            since = rep["draft_at"] if rep["draft_due"] == due and rep["draft_at"] else eve
            if rep["draft_due"] == due and not live_read and not _fresh_report(reports.get(iid, ()), rep["draft_at"]):
                live, live_read = _week_live(), True            # 리포트가 와 있으면 등록부는 안 본다(`ready` 가 먼저다)
            st = mineweek.draft_state(job=key, on=bool(job and job["on"]), due=due, today=today, now=now, draft_due=rep["draft_due"],
                                      draft_at=rep["draft_at"], reports=reports.get(iid, ()),
                                      runs=batch.draft_runs(conn, key, since) if job else (), live=live,
                                      scheds=job["scheds"] if job else (), days=rep["days"])
        home = ""
        if st and st["k"] == "fail" and job:
            homes = batch.job_homes(conn) if homes is None else homes
            home = homes.get(job["jid"]) or f'/batch?q={urllib.parse.quote(job["name"])}'
        try:
            nxt = mineweek.next_due(rep["days"], due, today).isoformat() if due else ""
        except ValueError:
            nxt = ""
        r["week"] = {"days": rep["days"], "job": key, "job_name": job["name"] if job else key, "draft": st["k"] if st else "", "st": st,
                     "lead": lead, "was": mineweek.was_of((r.get("issue") or {}).get("due"), _iss_state(r), rep), "next": nxt, "jobs": jobs, "taken": taken, "home": home}


def _halts():
    """정지한 머지 큐 [(저장소 이름, 사유)] — 「내 차례」 정지 행 재료(`merge_queue.halt_lanes`, `halt_rows` 와 같은 출처에 줄 키가 붙은 것).
    보는 저장소를 고르면 그 줄의 정지만 남는다(이슈 #20179 판 4 — 다른 줄 정지는 레일·표시줄의 빨간 줄이 말한다). 못 읽으면 빈 목록이다
    — 정지 행 하나 때문에 목록이 죽으면 안 된다(머지 큐 화면이 정지를 따로 말한다)."""
    import merge_queue  # 함수 안 — merge_queue 가 이 모듈을 import 한다
    import tracker
    sc = ui.shown_scope()
    try:
        conn = tracker.connect()
        try:
            return [(name, why) for key, name, why in merge_queue.halt_lanes(conn) if sc is None or key == sc]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []


def scoped(rows):
    """흐름 행 → 지금 화면이 보는 저장소(`ui.shown_scope()` — 잠시 보기가 이긴다)의 행(이슈 #20179 판 4 작업 5). 「전체」면 그대로다. 행의
    범위는 `flow.rows` 가 단 `repo`(이슈 행은 이슈의 범위, 이슈 없는 줄은 세션 작업 폴더의 저장소 — 판단 55)라 DB 를 다시 읽지 않는다.
    머리 요약·탭 수·구획 알약·고정 구획이 모두 거른 행에서 나온다 — 고정은 행의 표지라 다른 저장소 고정은 함께 빠진다(판단 89)."""
    sc = ui.shown_scope()
    return rows if sc is None else [r for r in rows if r.get("repo") == sc]


def _scope_ids(conn):
    """만든 순 수(`_made_n`·`_wait_n`)를 보는 저장소로 좁히는 이슈 집합(`repos.scope_ids`) — 「전체」면 None. 누르면 서는 만든 순이 같은
    집합으로 거르므로(작업 4) 줄의 수와 그 화면의 수가 같다. 이슈 전부를 훑으므로(라이브 사본 15ms 안팎) 범위가 설 때만 읽는다."""
    import repos
    sc = ui.shown_scope()
    return None if sc is None else repos.scope_ids(conn, sc)


def _both_ids(conn, asked):
    """세는 이슈 집합 — 보는 저장소(`_scope_ids`)와 켜진 「내 요청」 칩(`Asked`, 꺼졌으면 None)의 교집합."""
    ids = _scope_ids(conn)
    return ids if asked is None else asked.within(ids)


def _find_more(q, asked=None):
    """칸 글로 목록 행 밖을 한 번 읽는다(이슈 #20525·#20645) — `(said, near, body)`: 내 글 맞춤(`widefind.load_said`), 제목 층과 본문 층 재료
    (`nearfind.look`, 보는 저장소의 이슈만). 글이 비면 셋 다 None. 내 글을 못 읽어도 셋 다 None — 목록은 제목·번호로만 선다. 층만 못 읽으면
    `near` 가 None, `body` 가 `Body((), False, "off")` — 길잡이가 `BODY_OFF` 한 줄을 세운다. 목록 하나 때문에 쪽이 죽으면 안 된다. asked: 켜진 「내 요청」 칩의 `Asked` —
    본문 층은 보는 저장소와 그 이슈들의 교집합에서만 찾는다."""
    import nearfind
    import tracker
    import widefind
    q = (q or "").strip()
    if not q:
        return None, None, None
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return None, None, None
    try:
        try:
            said = widefind.load_said(conn, q)
        except Exception:  # noqa: BLE001
            return None, None, None
        try:
            near, body = nearfind.look(conn, q, said, ids=_both_ids(conn, asked))
        except Exception:  # noqa: BLE001
            near, body = None, widefind.Body((), False, "off")
        return said, near, body
    finally:
        conn.close()


def _made_n(q, works=None, said=None, asked=None, near=None):
    """거르기 길잡이의 n — 만든 순 「전체」에서 `q` 에 맞는 수(`tracker.made_count`, COUNT 한 번). 거르지 않으면 안 센다(줄이
    숨는다). 못 세면 None — 수 없이 줄만 선다(길잡이 하나 때문에 목록이 죽으면 안 된다). works: `_build` 가 지은 일 색인(다시 짓지 않는다).
    said: `_find_more` 의 내 글 맞춤(`widefind.Said`) — 낱말이 내 글로 맞은 이슈도 센다(이슈 #20525). None 이면 제목·번호만. near: 느슨하게 맞은
    이슈(만든 순 끝 층에 선다, 이슈 #20645)도 더한다 — 누르면 서는 칸 안 수와 같게. asked:
    켜진 「내 요청」 칩의 `Asked` — 글이 비어도 그 이슈들만 센다(줄을 누르면 서는 만든 순과 같은 수)."""
    import tracker
    q = (q or "").strip()
    if not q and asked is None or asked is not None and not asked.ok:
        return None
    try:
        conn = tracker.connect()
        try:
            return tracker.made_count(conn, q, ids=_both_ids(conn, asked), works=works, said=said.words if said else None) \
                + len(near_rows(near, (), made=True))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None


def _wait_n():
    """대기 「모두」 줄의 n — 만든 순 「대기」(`open` 이고 보관도 예약도 아님)의 수(`tracker.made_count(state="open")`). 줄은 거르지
    않을 때만 서니 거르기 글은 없다. 못 세면 None — 수 없이 줄만 선다."""
    import issues
    import tracker
    try:
        conn = tracker.connect()
        try:
            return tracker.made_count(conn, state="open", resv=issues.reserved_turns(conn, state="open"), ids=_scope_ids(conn))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None


def _asked_kw(chip):
    """`Asked` → `render_list` 인자 — 꺼졌으면 싣지 않는다."""
    return {} if chip is None else {"asked": frozenset(chip.at), "asked_ok": chip.ok}


def render_list_fragment(token, *, now=None, q="", t="work", asked=False, pc=""):
    """`GET /issues/flow[?q=][&asked=1][&t=mine]` — 30초 재조회 조각(`web/flow.js`)이자 거르기 칸이 치는 대로 받는 조각(이슈 #2344). 뿌리는
    목록(`[data-pane=list]`) 하나다. 실패는 조각 모양의 경고 상자 하나 — flow.js 는 뿌리가 목록이 아니면 갈아 끼우지 않고
    「새로 받지 못했다」만 알린다(세션 목록 `sessionlist.render_list_fragment` 와 같은 관용)."""
    import changes
    stamp = changes.stamp()   # 요청 들머리에 잡은 번호(`changes.begin`) — 그리기 전 번호라 이 조각은 적어도 그 번호까지를 싣는다
    try:
        rows, notes, stale, ends, works = _build(now)
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("작업 목록을 새로 받지 못했다", str(e) or e.__class__.__name__)
    all_rows = rows
    rows, sc = (rows, None) if pc else (scoped(rows), ui.shown_scope())      # 끊긴 PC 의 이슈는 저장소를 안 가린다
    pband, pick = _pc_pick(token, pc, now)
    halts = _halts()
    view = _repo_view(all_rows)
    chip = read_asked(asked)
    said, near, body = _find_more(q, chip)
    layout = _layout()
    return render_list(rows, token=token, layout=layout,
                       notes=pband + "".join(ui.alert(*x) for x in notes) + stale,
                       sub=subtitle(rows, t, (now or dt.datetime.now()).date(), layout=layout),
                       q=q, halts=halts, now=now, made_n=_made_n(q, works, said, chip, near), wait_n=None if q or asked else _wait_n(), ends=ends,
                       names=sc is None, scope=sc, unpicked=_unpicked_n(), works=works, tab=t, repo_view=view,
                       fresh=stamp, title_lines=_title_lines(), order=_wait_prefs(), open_in=_open_in(), said=said, body=body, near=near, **_asked_kw(chip), **pick)


# ── 「안 정함 n」 요약 줄 끝(이슈 #20179 판 4 — r2 판단 65·85) ─────────────────────
UNPICKED_TIP = "어느 저장소 일인지 아직 안 정한 이슈 — 보는 저장소와 상관없이 센다"
# 누름(`data-scope-to` 의 낱말로 `POST /scope`)은 셸의 보는 저장소 스크립트 하나가 받는다(`ui.SCOPE_JS` — `web/scope.js`, 이슈 #20179 판 4 작업 7).
# 되면 주소의 잠시 보기(`repo=`)를 빼고 다시 싣고, 못 바꾸면(사외 길의 409 포함) 링크 주소(그 범위의 잠시 보기)로 간다.


def _unpicked_n():
    """「안 정함」 열린 이슈 수(`repos.unpicked_open`) — 못 세면 None(줄이 안 선다)."""
    import repos
    import tracker
    try:
        conn = tracker.connect()
        try:
            return repos.unpicked_open(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 줄 하나 때문에 목록이 죽으면 안 된다
        return None


def scope_to(word, token):
    """누르면 보는 저장소를 `word` 로 바꾸는 링크의 속성(받는 스크립트는 `web/scope.js`). 사외 길에서도 같은 글이다 — 쪽은 접두 밖에서 사내 길과 바이트가
    같아야 한다(`test_base_path`). 사외 길은 쿠키가 안 남아(중계가 뗀다) `POST /scope` 가 409 이고, 스크립트는 링크 주소(잠시 보기)로 간다
    (갈림길 3). 토큰 칸 이름이 `data-token` 이 아닌 것은 쪽의 첫 `[data-token]` 을 토큰 자리로 읽는 스크립트(웹 푸시 `tok()` 등)가
    머리 줄의 이 링크를 집어 제 일을 시작하지 않게 해서다.

    잠시 보기 동안(`ui.peek()`)은 빈 글이다 — 링크는 href 의 잠시 보기 주소(`?repo=<낱말>`)로 가는 맨 링크가 되고 기억한 범위는 그대로다(판단 24 —
    기억은 띠의 「X로 바꾸기」와 고르개로만 바뀐다, 이슈 #20179 판 4 작업 8). 차례별 「안 정함 n」, 빈 상태 「안 정함 n건 보기」, 머지 큐 줄 없는
    범위의 「전체 줄 보기」가 모두 이 한 자리를 지난다. 띠와 범위 밖 머리의 바꾸기는 `ui.scope_to_attrs` 라 여기에 안 걸린다."""
    if ui.peek() is not None:
        return ""
    return ui.scope_to_attrs(word, token)


def unpicked_link(sc, n, token, mis=None):
    """데스크톱 요약 줄 끝 「안 정함 n · 어긋남 m」(판단 10·65) — `ui.page(head_end=)` 로 부제 바로 뒤에 선다. 누르면 보는 저장소가 「안 정함」이 된다
    (`POST /scope`). 어긋남 m(꼬리표와 제목이 어긋나 보이는 열린 이슈)은 0이거나 못 셌으면 빠진다. 범위를 고른 동안(잠시 보기 포함)은 「전체 안 정함 n」
    (판단 85 — 안 정함은 어느 저장소에도 안 드는 칸이라 범위 안 수는 늘 0 이다). 「안 정함」을 보는 동안과 못 셈(None)은 빈 글. 둘 다 0이면
    숨은 채(`hidden`) 서서 30초 조각(`web/flow.js`)이 수가 생기는 때 켠다 — 글은 `data-unl-t` 칸, 앞 낱말 「전체」는 `data-unl` 로 넘긴다.
    폰 머리에서는 걷는다(`data-pc`, 판단 65 「데스크톱」). 아이콘은 `label`."""
    import repos
    import scope
    if n is None or sc == "":
        return ""
    pre = "" if sc is None else "전체 "
    text = pre + f"{repos.UNDECIDED_NAME} {int(n):,}" + (f" · 어긋남 {int(mis):,}" if mis else "")
    hidden = " hidden" if not n and not mis else ""
    return (f'<a class="wf-unl" href="{ui.esc(ui.addr(f"/issues?repo={scope.UNDECIDED}"))}"{scope_to(scope.UNDECIDED, token)} data-pc'
            f' data-unl="{pre}"{hidden}{ui.tip(UNPICKED_TIP)}>{ui.icon("label")}<span data-unl-t>{ui.esc(text)}</span></a>')


def scope_empty(sc, unpicked=None, token="", sug_none=()):
    """보는 저장소에 열린 줄이 0건일 때의 빈 상태(r2 index 5절) — 저장소는 「<이름>에 열린 이슈 0건」과 머지 큐로 잇는 길, 「저장소 없음」은
    그 칸의 뜻과 제안이 「저장소 없음」인 안 정함 이슈(`sug_none` — 이슈 번호들, 판단 22)와 「안 정함 n건 보기」,
    「안 정함」은 한 줄이다(그 칸에는 머지 줄이 없다). 고정 접힌 줄은 없다(판단 89). 꼴은 빈 목록(`empty_list`)과 같은 `.wf-empty` 다."""
    import repos
    import scope
    if sc == repos.NO_REPO:
        go = ""
        if sug_none:
            links = ", ".join(f'<a href="{ui.esc(ui.addr(f"/issues/{int(i)}"))}">#{int(i)}</a>' for i in sug_none)
            go += (f'<p class="wf-empty-how">제안이 「{repos.NO_REPO_NAME}」인 {repos.UNDECIDED_NAME} 이슈 {len(sug_none)}건 — {links}</p>')
        if unpicked:
            go += (f'<a class="ni-new" href="{ui.esc(ui.addr(f"/issues?repo={scope.UNDECIDED}"))}" data-keep-label="next"{scope_to(scope.UNDECIDED, token)}>'
                  f'{ui.icon("source")}{repos.UNDECIDED_NAME} {int(unpicked):,}건 보기</a>')      # 빈 자리 다음 동작 — 아이콘+글자(1-8)
        return (f'<div class="wf-empty wf-sempty"><h3>{ui.icon("source")}{repos.NO_REPO_NAME} — 코드와 무관한 일을 모으는 자리</h3>'
                f'<p class="wf-empty-how">고객 문의·업무처럼 저장소가 없는 일을 「{repos.NO_REPO_NAME}」으로 정하면 여기에 모인다. 지금 열린 이슈 0건.</p>'
                f'{go}</div>')
    head = f'<h3>{ui.icon("check_circle")}{ui.esc(scope.name(sc))}에 열린 이슈 0건</h3>'
    if sc == "":
        return f'<div class="wf-empty wf-sempty">{head}</div>'
    return (f'<div class="wf-empty wf-sempty">{head}<p class="wf-empty-how">이 저장소의 머지 줄은 머지 큐에서 본다.</p>'
            f'<a class="ni-new" href="{ui.esc(ui.addr("/merge"))}" data-keep-label="next">{ui.icon("account_tree")}머지 큐 보기</a></div>')


# ── 「안 정함」 정리 칸(이슈 #20179 판 5 작업 2 — r1 판단 18·19·22·37, 아이콘은 r1 6절) ──────────────────────
SORT_HEAD = "눌러서 저장소를 고른다"
SORT_HOW = "제안은 꼬리표와 제목 낱말로 짐작한 것이다 — 고르는 것은 사람이다."
MIS_NAME = "저장소와 제목이 어긋나 보이는 것"
MIS_HOW = ("꼬리표로는 정해졌지만 제목에 다른 저장소 이름이 있다. 눌러서 맞는 저장소를 고르거나 지금 저장소를 다시 골라 「맞다」로 닫는다 — "
           "꼬리표가 정본이라 화면이 의심만 드러낸다.")


def _repo_view(rows):
    """정리 칸이 읽는 사실 한 벌 — `{"facts": {이슈 번호: `repo_suggest.facts` 한 칸}, "names": 꼬리에 쓰는 저장소 이름(`repos.names` — 이슈 정보의 다시 고르기와 같은 이름), "mis_rows": 어긋나 보이는 열린 이슈 행(범위로 거르지 않은 행),
    "sug_none": 제안이 「저장소 없음」인 안 정함 열린 이슈 번호}`. 이슈 정보의 다시 고르기와 같은 규칙(`repo_suggest`)이라 목록이 짚은 것을 판이
    같이 짚는다. 질의는 이슈 덩이당 한 번 + 「맞다」 로그 한 번이다. 못 읽으면 None — 꼬리·절만 빠지고 목록은 선다(제안 하나로 목록이
    죽으면 안 된다). `rows` 는 보는 저장소로 거르기 **전** 행이다 — 어긋남은 다른 저장소의 이슈다."""
    import repo_suggest
    import repos
    import tracker
    open_rows = [r for r in rows if _open_row(r)]
    try:
        conn = tracker.connect()
        try:
            names = repos.names(conn)
            facts = repo_suggest.facts(conn, [r["iid"] for r in open_rows], labels=names)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None
    return {"facts": facts, "names": {**names, repos.NO_REPO: repos.NO_REPO_NAME},
            "mis_rows": [r for r in open_rows if (facts.get(r["iid"]) or {}).get("mis")],
            "sug_none": sorted(r["iid"] for r in open_rows if r.get("repo") == ""
                               and ((facts.get(r["iid"]) or {}).get("sug") or ("",))[0] == "none")}


def _repo_label(names, key):
    import scope as scopes
    return (names or {}).get(key) or scopes.name(key)


def repo_note(f, names, scope, *, sec=False):
    """행 꼬리 앞에 서는 정리 칸 글(html) — `f` 는 `repo_suggest.facts` 한 칸. 어긋나 보이면 노란 「제목은 X」(`.wf-mis`, 절 안에서는 「지금 X · 제목은 Y」),
    아니고 「안 정함」 범위에서 제안이 있으면 「제안 X · 까닭」. 아무것도 없으면 빈 글. 두 보기(차례별·만든 순)가 이 한 곳에서 같은 글을 단다."""
    if not f:
        return ""
    if f.get("mis"):
        now_at = f"지금 {ui.esc(_repo_label(names, f['tag']))} · " if sec else ""
        return f'<span class="wf-mis">{ui.icon("difference")}{now_at}제목은 {ui.esc(_repo_label(names, f["mis"]))}</span>'
    if f.get("sug") and scope == "" and not sec:
        key, why = f["sug"]
        return f'제안 <b class="wf-sug">{ui.esc(_repo_label(names, key))}</b> · {ui.esc(why)}'
    return ""


def _open_row(r):
    """정리 칸이 셀 열린 이슈 행인가 — 이슈 없는 줄, 최근 끝남 묶음, 「일 아직」 행(`work_wait` — 닫힌 이슈를 기다림 묶음으로 옮긴 행)은 아니다."""
    return not r["free"] and r.get("iid") is not None and r["bucket"] != "done" and not r.get("work_wait")


def _repo_decorate(rows, view, scope, *, sec=False):
    """행 사본에 정리 칸 재료를 단다 — `repo_pick`(「안 정함」 범위의 열린 이슈 행은 `sort`, 어긋남 절의 행은 `mis` — 다음 작업의 고르는 판이 이슈 번호와 함께
    읽는 표지)과 `repo_note`(꼬리 앞 html, `repo_note`). 행 사본이라 `flow.rows` 의 행은 안 바뀐다. 아무것도 안 달 행은 그대로 낸다."""
    facts = (view or {}).get("facts") or {}
    names = (view or {}).get("names") or {}
    out = []
    for r in rows:
        iid = r.get("iid")
        f = None if r["free"] else facts.get(iid)
        extra = {}
        if sec:
            extra["repo_pick"] = "mis"
        elif scope == "" and _open_row(r):
            extra["repo_pick"] = "sort"
        note = repo_note(f, names, scope, sec=sec)
        if note:
            extra["repo_note"] = note
        out.append(dict(r, **extra) if extra else r)
    return out


# ── 만든 순 보기도 같은 정리 칸을 그린다(이슈 #20179 판 5 작업 2 수정 1 — 「/issues 의 모든 보기」) ───────────────
def repo_ctx(conn):
    """차례별 아닌 보기(만든 순)가 읽는 정리 칸 사실 한 벌 — 열린 이슈 전체(`repos.open_scopes`)에서
    `{"facts", "names", "mis_ids": 어긋나 보이는 열린 이슈 번호(오름), "unpicked": 안 정함 열린 이슈 수, "sug_none": 제안이 「저장소 없음」인 안 정함 이슈 번호}`.
    못 읽으면 None — 꼬리·절·머리 링크만 빠지고 목록은 선다. 이름은 `_repo_view` 와 같다(`repos.names`)."""
    import repo_suggest
    import repos
    try:
        scopes = repos.open_scopes(conn)
        names = repos.names(conn)
        facts = repo_suggest.facts(conn, scopes, labels=names)
    except Exception:  # noqa: BLE001
        return None
    return {"facts": facts, "names": {**names, repos.NO_REPO: repos.NO_REPO_NAME},
            "mis_ids": sorted(i for i, f in facts.items() if f["mis"]),
            "unpicked": sum(1 for k in scopes.values() if k == ""),
            "sug_none": sorted(i for i, k in scopes.items() if k == "" and ((facts.get(i) or {}).get("sug") or ("",))[0] == "none")}


def repo_mark(r, ctx, scope, *, sec=False):
    """만든 순 행(`id` 가 이슈 번호인 DB 행)의 사본에 `_repo_note`·`_repo_pick` 을 단다 — 차례별 `_repo_decorate` 와 같은 규칙이다.
    「안 정함」 범위의 열린 행(`ctx` 의 `facts` 에 든 이슈)만 `sort`, 절의 행은 `mis`. 닫힌 이슈는 `facts` 에 없어 아무것도 안 붙는다."""
    f = (ctx or {}).get("facts", {}).get(r["id"])
    if f is None:
        return r
    extra = {}
    if sec:
        extra["_repo_pick"] = "mis"
    elif scope == "" and f["tag"] == "":
        extra["_repo_pick"] = "sort"
    note = repo_note(f, ctx["names"], scope, sec=sec)
    if note:
        extra["_repo_note"] = note
    return dict(r, **extra) if extra else r


def panel_scripts(*, swipe=True):
    """정리 칸 고르는 판의 스크립트(이슈 #20179 판 5 작업 3) — 이슈 목록 세 보기가 같이 싣는다. 저장·답 읽기 길(`REPOPICK_JS`)이 먼저, 그 길을 쓰는 판
    (`REPOPANEL_JS`)이 뒤다. 알림 엔진(`SWIPE_JS`)은 차례별 보기에 이미 인라인으로 서 있고(`swipe=False`), 다른 보기는 내용주소 자산으로 잇는다."""
    return ((f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script>' if swipe else "")
            + f"<script>{ui.REPOPICK_JS}</script><script>{ui.REPOPANEL_JS}</script>")


def repo_attrs(r, iid):
    """행 뿌리 속성 — 다음 작업의 고르는 판이 잡는 `data-repo-iid`·`data-repo-pick`(`repo_mark` 가 단 표지가 있을 때만)."""
    pick = r.get("_repo_pick")
    return f' data-repo-iid="{int(iid)}" data-repo-pick="{ui.esc(pick)}"' if pick else ""


def mis_head(n):
    """어긋남 절 머리 글(차례별 `mis_section` 과 같은 글)."""
    return f'{ui.icon("difference")}{MIS_NAME} {int(n)}건'


def sort_lead(n):
    """「안 정함」 범위 목록 맨 앞의 머리 글(판단 18) — 아이콘 `label_outline`, 「눌러서 저장소를 고른다」. 행 안에는 단추를 두지 않는다 —
    행을 누르는 것이 고르기의 시작이다(고르는 판은 다음 작업)."""
    import repos
    return (f'<div class="wf-sort" data-repo-sort>{ui.icon("label_outline")}<div><b>{repos.UNDECIDED_NAME} {int(n):,}건</b> — {SORT_HEAD}'
            f'<span class="wf-sort-how">{SORT_HOW}</span></div></div>')


def mis_block(n, inner):
    """어긋남 절의 틀(`.wf-b` 카드 + 머리 글) — 안에 든 `inner` 는 보기마다 다르다(차례별은 행, 만든 순은 표). `wf-` 이름은 이 파일의 몫이라 다른 보기는 이 함수로 부른다."""
    return (f'<section class="wf-b wf-mis-sec" id="wf-g-mis" aria-label="{MIS_NAME}" data-repo-mis>'
            f'<div class="wf-bl"><h2 class="wf-g" title="{ui.esc(MIS_HOW)}">{mis_head(n)}</h2>{inner}</div></section>')


def mis_section(rows, view, *, token="", now=None):
    """「저장소와 제목이 어긋나 보이는 것 n건」 절(판단 37) — 「안 정함」 범위 목록 아래. 행은 다른 저장소에 이미 정해진 이슈이고 꼬리는
    「지금 X · 제목은 Y」다. 0건이면 부르는 쪽이 세우지 않는다."""
    rows = _repo_decorate(rows, view, "", sec=True)
    return mis_block(len(rows), "".join(row_html(r, token=token, now=now) for r in rows))


# ── 메뉴 시트 「이어 가는 대화」(이슈 #2417 판단 6·26) ──────────────────────────
# 대화 판정(`talklist.verdicts_of`)이 아니라 이 목록의 행에서 고른다 — 「내 차례」가 두 곳에서 갈리지 않게 한 원천에서 그린다.
# 구획 → (줄 클래스 꼬리, 낱말, 낱말 색). 「나를 기다림」·「일하는 중」 낱말은 이 꼴에서 쓰지 않는다. 예약·최근 끝남·대기는 고정 행
# (이슈 #20011 판 2 D3)만 싣는다 — 대기의 꼬리는 `hold` 다(`tl-g-wait` 는 대화 목록 「나를 기다림」 색이라 겹치지 않게)
TALK_TOP_WORD = {"me": ("me", "내 차례", "warn"), "run": ("run", "진행 중", "acc"), "lim": ("hold", "계정 한도", "mute"),
                 "resv": ("resv", "예약", "acc"), "done": ("done", "최근 끝남", "ok"), "wait": ("hold", "대기", "mute")}


def _talk_top_row(row, fact, *, pin=False):
    """대화 목록 한 줄(메뉴 시트 꼴·펼침 판 고정 절이 같이 쓴다). pin: 고정 행(이슈 #20011 판 2) — `tl-pin` 클래스와 꼬리 앞
    채운 고정 아이콘."""
    iid = int(row["iid"])
    g = TALK_TOP_WORD[row["bucket"]][0]
    sid8 = (fact or {}).get("sid8") or ""
    # 읽어 온 사실의 sid8 이 먼저다(보낸 글과 같은 때에 읽었다) — 없으면 흐름 행의 주소
    href = _flow().talk_href(iid, sid8) if sid8 else (row.get("talk_href") or _flow().talk_href(iid, ""))
    # 글은 「단계 낱말 · 까닭」(이슈 #20145 r2 9절) — 좁은 줄이라 칸 막대는 없다. 까닭은 앞자리 표지의 색이다
    stage = (row.get("stage") or {}).get("w") or ""
    why = tail_text(row)
    mine = (fact or {}).get("mine") or ""
    cls = f"tl-row tl-g-{g}" + (" tl-pin" if pin else "")
    mark = (ui.icon("push_pin", fill=True) + " ") if pin else ""
    return (f'<a class="{cls}" href="{ui.esc(ui.addr(href))}" data-iid="{iid}"'
            f' data-tl-info="{ui.base()}/issues/{iid}{_info_mark()}">'
            f'<span class="tl-ic">{lead_mark(row)}</span>'
            f'<span class="tl-t"><b class="tl-id">#{iid}</b> {ui.esc(row.get("title") or "")}</span>'
            f'<span class="tl-m">{mark}' + (f'<b class="tl-sw">{ui.esc(stage)}</b>' if stage else "")
            + (" · " if stage and why else "")
            + (f'<span class="tl-k nw-k st-{lead_tone(row)}">{ui.esc(why)}</span>' if why else "") + '</span>'
            + (f'<span class="tl-s">나: {ui.esc(mine)}</span>' if mine else "") + '</a>')


def _flow():
    import flow
    return flow


def talk_top(top, *, now=None):
    """`/sessions/talk?top=N` 조각 — 이 목록의 「내 차례」 다음 「진행 중」 행(목록 차례 그대로)에서 이슈 있는 앞 `top` 줄 +
    「이슈에서 모두 보기」(`talklist._all_link`). 행은 `flow.collect(done_facts=False)` 로 지어 보낸 글이 비어
    있으니, 고른 행 id 로 `donefacts.facts` 를 한 번 읽어 채운다. 실패는 조각 모양 alert 하나다.

    고정(이슈 #20011 판 2 D3): 고정 행(`pin_rows`) 전부를 고정 차례로 맨 앞에 세우고 `top` 상한에 세지 않는다 — 그 뒤 내 차례
    → 진행 중은 고정이 아닌 행에서 앞 `top` 줄. 재료는 `collect(pins=True)` 한 번이고 고정 행·뒤 줄을 같은 `flow.rows` 에서
    고른다(머지 전 리뷰 — 두 번 모으지 않는다). 고정 행 고르기·정렬이 터지면 고정 없이 종전 줄만 낸다."""
    import donefacts
    import talklist  # 함수 안 — talklist.render_list 가 이 함수를 부른다
    import tracker
    flow = _flow()
    try:
        conn = tracker.connect()
        try:
            got = flow.collect(conn, now=now, branches=False, pins=True, stages=True)
            got.pop("notes", None)
            got.pop("stale", None)
            out = flow.rows(**got)
            try:
                pins = [r for r in _pins_of(out) if r.get("iid") is not None and r.get("bucket") in TALK_TOP_WORD]
            except Exception:  # noqa: BLE001 — 고정 재료 하나로 대화 줄이 죽지 않게
                pins = []
            pinned = {id(r) for r in pins}
            rs = [r for r in out if r.get("iid") is not None and r.get("bucket") in ("me", "run")
                  and id(r) not in pinned and not r.get("job")]
            pick = ([r for r in rs if r["bucket"] == "me"] + [r for r in rs if r["bucket"] == "run"])[:top]
            ff = donefacts.facts(conn, [r["iid"] for r in pins + pick])
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("대화 목록을 만들 수 없다", str(e) or e.__class__.__name__)
    return ("".join(_talk_top_row(r, ff.get(r["iid"]), pin=True) for r in pins)
            + "".join(_talk_top_row(r, ff.get(r["iid"])) for r in pick) + talklist._all_link())


# ── 쪽(태스크 6) ────────────────────────────────────────────────────────────

# 동작 판(`GET /issues/<id>/panel`, 이슈 #20145)의 자리 — 닫힌 동안 숨고 비어 있다. `web/flow.js` 가 부른 행의 조각을 끼우고 CSS 가 화면
# 오른쪽 끝에서 목록을 덮는다(목록은 안 움직인다). 폰 판정이면 쓰지 않는다 — 길게 누름 시트다. 머지 큐 띠(`GET /merge/strip`)는 이
# 쪽에서 뺐다(이슈 #2344 판단 3) — 사람이 움직일
# 머지는 「내 차례」 행(승인 대기·실패는 그 이슈 행, 정지는 정지 행)이고 머지 큐 화면은 ⋯ 「머지 큐 열기」로 간다.
DETAIL_SLOT = '<aside class="wf-detail" data-pane="detail" aria-label="동작 판" hidden></aside>'
# 판 머리의 닫기 — 스크립트가 짓는 조각(이슈 없는 세션, 받기 실패)은 `web/flow.js` 의 같은 글을 쓴다
PANEL_X = ('<button type="button" data-wf-close aria-label="판 닫기 (Esc)" title="판 닫기 (Esc)">' + ui.icon("close") + "</button>")
# 바뀐 누름을 한 번 알리는 안내 줄(이슈 #20145 판단 28, r2 판단 42 → #20255) — 칸 읽는 법(작은 그림과 두 문장) 뒤 누르는 법. 폰과
# 데스크톱에 다 서고, 누르는 법만 폭에 따라 하나가 보인다(CSS `.wf-hp`·`.wf-hd` — 폰 판정은 flow.js PHONE 과 같다). `web/flow.js` 가
# `hidden` 을 떼고 「알았다」가 그 폭의 열쇠에 '1' 을 적는다(JS 와 같은 글 — 시험이 둘을 맞춰 본다). 30초 조각 밖에 서서 갱신이 다시
# 그리지 않는다. 열쇠는 폭마다 하나다 — 글이 바뀌면 열쇠를 새로 받아 닫은 사람에게 한 번 더 뜬다(#20255 가 데스크톱 열쇠를 새로 받은
# 선례). 이슈 #20284 가 숨은 값 가는 길과 관련 이슈 펼침을 더해 둘 다 새 열쇠다(옛 열쇠 `wd:one-list-hint`·`wd:row-press-hint`).
# 흐린 낱말로 가르지 않는다 — 「단계 모름」도 흐리지만 세션이 있으면 대화로 간다(작업 5 뒤 확정).
TALK_HINT = "세션을 띄운 이슈는 누르면 대화가, 아직 안 띄웠거나 닫힌 이슈는 정보가 열린다."
HINT_PHONE = ("길게 누르면 잘린 값까지 이 행의 값이 다 보인다 · 끝 칸을 누르면 관련 이슈가 펼쳐진다. 접힌 것을 한꺼번에 "
              "펴려면 ＋ 의 「모두 펼치기」를 누른다. 고정·완료 같은 동작도 그 시트에 있다.")
HINT_DESK = ("한 번 누르면 오른쪽 판에 이 행의 값이 다 보인다 · 왼쪽 칸이나 → 로 관련 이슈를 펼치고, 위의 「모두 펼치기」가 접힌 것을 한꺼번에 편다. 고정·완료·기록 같은 동작도 "
             "그 판에 있다. 두 번 누르면 세션을 띄운 이슈는 대화가, 아직 안 띄웠거나 닫힌 이슈는 정보가 열린다.")
HINT_KEY = "wd:row-values-hint3"
HINT_KEY_DESK = "wd:row-values-hint-desk2"


HINT_CELLS = "칸 넷은 설계, 구현, 머지, 내보내기다. 채운 만큼이 끝난 만큼이고 파란 테두리가 지금 단계다."
HINT_PIC = {"d": 1, "c": 1, "p": (1, 2)}     # 안내 그림 — 설계를 지나 구현 하는 중, 판 둘 가운데 하나 착지


def talk_hint():
    return (f'<div class="wf-hint" data-talk-hint hidden><span>'
            f'<span class="wf-how">{stage_bar(HINT_PIC)}<span>{ui.esc(HINT_CELLS)}</span></span>'
            f'<span class="wf-hp">{ui.esc(TALK_HINT)} {ui.esc(HINT_PHONE)}</span><span class="wf-hd">{ui.esc(HINT_DESK)}</span></span>'
            '<button type="button" data-hint-x>알았다</button></div>')


def _sink_band(team=False):
    """알림 경고 띠(이슈 #1108) — 맨 `/issues` 가 이 쪽이라 옛 목록과 같은 띠를 여기서도 싣는다. `team` 이면 팀 서버 머리
    한 줄(`issues.team_line`, 이슈 #2294 판 C 3.8 — 합류하지 않았으면 빈 글)도 그 뒤에 선다 — 만든 순·사슬
    보기 몫이다. 차례별(인자 없음)은 싣지 않는다(이슈 #20145 판 2 작업 5) — 맞춤 시각과 탈은 ⋯ 의 「팀 서버」(`_team_item`)다. `sink_health` 는 안 터지지만 연결은 터질 수 있다 — 띠만 접는다.
    맨 앞은 「새 발사를 멈춰 두었다」(`confline.hold_band`, 이슈 #20676) — DB 를 못 열어도 선다."""
    import confline
    import issues
    import notify
    import tracker
    held = confline.hold_band()
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return held
    try:
        return held + ui.sink_banner(notify.sink_health(conn)) + (issues.team_line(conn) if team else "")
    finally:
        conn.close()


def _new_block(token):
    """새 이슈 판(이슈 #2344 판 3) — 폼과 스크립트. 담기만 뒤 돌아올 자리는 맨 `/issues`(차례별)다."""
    import newissue              # 늦은 import — newissue 가 issues 를 싣는다
    return newissue.block(token, "/issues")


# 차례별 쪽의 `?nx=` 토스트(이슈 #1327 B9 → #20145 판 2, 옛 「지금」에서 옮겼다) — 고정 값만 받는다(되울리지 않는다).
# `retry`·`dismiss` 는 머지 실패 행의 재시도·내리기(`flow.NOW_RETRY_BACK`·`NOW_DISMISS_BACK`), `refused` 는 결정 판 「제안대로」가
# 받지 않은 결정이 있다(리뷰 I2, `flow.FLOW_REFUSED_LOC`) — JS 로 보냈으면 엔진이 같은 글을 띄운다
NX_TOAST = {"retry": "머지 큐에 다시 올렸다", "dismiss": "실패한 머지 요청을 내렸다",
            "refused": "받지 않은 답이 있다 — 제안이 바뀌었거나 이미 답했다",
            # 상태별 목록과 함께 없앤 거르기의 옛 주소가 온다(이슈 #20619 작업 7, `oldissues.GONE`)
            **{word: text for _key, word, text in oldissues.GONE}}


def _oneline_names():
    """한 줄 담기 아래 프로젝트 단추의 이름(`mineadd.project_names`) — 연결을 스스로 열고 닫는다. 못 읽으면 빈 목록(칸은 그대로 선다)."""
    import mineadd           # 늦은 import — 이 탭에서만 쓴다
    import tracker
    try:
        conn = tracker.connect()
        try:
            return mineadd.project_names(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 이름을 못 읽어도 칸은 선다(단추만 빈다)
        return []


def render_page(token, *, now=None, q="", added=None, nx="", t="work", asked=False, pc=""):
    """`GET /issues`(쿼리 없음, 또는 거르기 `q`·「내 요청」 칩 `asked`·표식 `nx`·`added`·탭 `t` 만) — 작업 흐름 쪽. `t` 는 탭(`tab_param` 이 고른 값 —
    `"mine"` 이면 「내가 할 일」 탭, 이슈 #20152 판 1). 도구줄, 알림, 목록, (상세 패널 자리). 그 밖의
    쿼리(없앤 상태별 목록의 옛 주소)는 `console` 이 `oldissues` 표로 302 한다. meta 새로고침은 없다 — 갱신은 조각(태스크 8)이
    맡고, 조각도 거르기 글을 싣는다. `added`(숫자)면 「담김」 토스트, `nx` 가 `NX_TOAST` 의 낱말이면 그 글 토스트다."""
    band = _sink_band()
    try:
        rows, notes, stale, ends, works = _build(now)
    except Exception as e:  # noqa: BLE001 — 행을 못 만들면 화면 전체 대신 경고 하나(세션 목록과 같은 관용)
        return ui.page(TITLE, tab_fit() + band + toolbar("turn", q, asked, find=False) + _new_block(token)
                       + ui.alert("작업 목록을 만들 수 없다", str(e) or e.__class__.__name__,
                                  "만든 순은 그대로 열린다")
                       + f'<p class="meta"><a href="{ui.addr(MADE_HREF)}">만든 순</a></p>', active="/issues",
                       acts=(acts := view_acts("turn", q, asked, tab=t, tools=False)), act_on=view_on("turn", acts),
                       head_tabs=tabs_html({}, t, asked=asked, q=q), head=stage_head(t, asked, q))   # 셀 수 없어도 탭은 남는다(판단 34) — 수 없이
    # 보는 저장소로 거른 행이 머리 요약·목록의 재료다(이슈 #20179 판 4 작업 5). 「전체」면 이름 칸, 요약 줄 끝에 「안 정함 n」
    all_rows = rows
    rows, sc = (rows, None) if pc else (scoped(rows), ui.shown_scope())      # 끊긴 PC 의 이슈는 저장소를 안 가린다
    pband, pick = _pc_pick(token, pc, now)
    unpicked = _unpicked_n()
    view = _repo_view(all_rows)
    halts = _halts()
    today = (now or dt.datetime.now()).date()
    layout = _layout()
    sub = subtitle(rows, t, today, layout=layout)
    # 탭 맞춤(`tab_fit`)이 본문 첫 조각이다 — 목록이 그려지기 전에 기억한 탭·`#sel` 의 탭으로 주소를 바꿔 받는다(작업 5)
    lead, hint, line = "", "", ""
    if t == mine.TAB:            # 「내가 할 일」 탭 — 보기 단추와 처음 한 번 끌기 안내(이슈 #20152 판 1 작업 6)
        import mine_view         # 늦은 import — mine_view 가 이 모듈을 싣는다
        lead, hint = mine_view.view_toggle(), mine_view.drag_hint()
        # 한 줄 담기 칸(판 2) — 목록 조각 밖(`.wf-cols` 앞)이라 30초 갱신이 칸을 갈지 않는다
        line = mine_view.oneline_form(token, _oneline_names())
    chip = read_asked(asked)
    said, near, xbody = _find_more(q, chip)
    lay_btn = layout_button(token, layout, _layout_locked()) if _tab(t) == "work" else ""
    body = (tab_fit() + band + toolbar("turn", q, asked, lead=lead, layout_btn=lay_btn, foldall=_tab(t) != mine.TAB) + _new_block(token) + talk_hint() + hint + line
            + asked_css() + '<div class="wf-cols">'
            + render_list(rows, token=token, layout=layout,
                          notes=pband + "".join(ui.alert(*x) for x in notes) + stale, sub=sub,
                          q=q, halts=halts, now=now, made_n=_made_n(q, works, said, chip, near), wait_n=None if q or asked else _wait_n(), ends=ends,
                          names=sc is None, scope=sc, unpicked=unpicked, works=works, tab=t, repo_view=view,
                          title_lines=_title_lines(), order=_wait_prefs(), open_in=_open_in(), said=said, body=xbody, near=near, **_asked_kw(chip), **pick)
            + FOLD_OPEN_JS + f"<script>{ui.FOLDALL_JS}</script>" + DETAIL_SLOT + "</div>"
            + f"<script>{ui.FLOW_JS}</script><script>{ui.ISSUELOAD_JS}</script><script>{ui.OUTPULSE_JS}</script><script>{ui.RESV_JS}</script><script>{ui.RECHECK_JS}</script><script>{ui.PINSORT_JS}</script><script>{ui.DECIDE_JS}</script>"
            # 진행 중 행 밀어 가기(이슈 #2376) — 공통 밀기 엔진. 폰 판정에서만 민다
            + f"<script>{ui.SWIPE_JS}</script>"
            # 이슈 창·따로 창(이슈 #20445 판 1) — 따로 자산. 설정이 `page` 면 싣지 않아 「화면째」 바이트가 그대로다
            + (ui.issuewin_tags() if _open_in() != "page" else "")
            # 「안 정함」 정리 칸의 고르는 판(이슈 #20179 판 5 작업 3) — 알림 엔진 뒤
            + panel_scripts(swipe=False)
            # 패널의 결정 판(이슈 #2344 판 4, #2280 판단 64) — 엔진(swipe) 뒤. 「방금 처리」 기록(recent_done)은 이 화면에 자리가
            # 없고 같은 탭 기록에만 넣는다
            + f"<script>{ui.RECENT_DONE_JS}</script><script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script>"
            # 패널 기록의 답 그림 줄(이슈 #2403 판단 25) — 누르면 같은 화면 덮개. 패널은 innerHTML 로 끼니 쪽에 미리 싣는다
            + f"<script>{ui.TALKMEDIA_JS}</script>"
            # 판과 시트의 진단(이슈 #20145) — 조각은 부를 때 받고 닫기·취소·이어 받기는 이 스크립트가 한다. 예약 창(resv)은 있으면 이것에 한 일을 남긴다
            + f"<script>{ui.DIAG_JS}</script>"
            # 패널의 머지 진행 띠(이슈 #1328) — 패널은 innerHTML 로 끼니 받는 스크립트를 쪽에 미리 싣는다
            + f"<script>{ui.MERGE_BAND_JS}</script><script>{ui.FILTERBOX_JS}</script><script>{ui.FBOXMENU_JS}</script><script>{ui.ISSUEFIND_JS}</script>"
            # 보내기 전 묶음의 「보내는 때」(이슈 #20525 판 2) — 묶음이 조각으로 나중에 오니 늘 싣는다
            f"<script>{ui.TALKSCHED_JS}</script>"
            # 「내가 할 일」 탭(이슈 #20152 판 1) — 메모 펴기·쓰기(작업 5)와 가로 보기·끌어 옮기기(작업 6). 엔진들 뒤에 싣는다
            # 한 줄 담기(판 2)와 매주 하는 일의 손(판 3)은 그 둘의 보내기·알림·짚기를 빌리니 뒤에 싣는다
            + (f"<script>{ui.MINEMEMO_JS}</script><script>{ui.MINEDRAG_JS}</script><script>{ui.MINELINE_JS}</script>"
               f"<script>{ui.MINEWEEK_JS}</script>" if t == mine.TAB else "")
            # 행의 ⋯ 메뉴(이슈 #20619) — 폼을 받는 스크립트(flow.js·mineweek.js) 뒤에 싣는다
            + rowacts.template(token, f"/issues?t={_tab(t)}") + f"<script>{ui.ROWACTS_JS}</script>")
            # 「안 정함 n」·빈 상태 「안 정함 n건 보기」 누름(이슈 #20179 판 4)은 셸의 `web/scope.js` 가 받는다
    if added:
        body += ui.toast(f"#{added} 담김 — 보기", f"/issues/{added}")
    elif nx in NX_TOAST:
        body += ui.toast(NX_TOAST[nx])
    return ui.page(TITLE, body, active="/issues", subtitle=sub, fresh="issues decisions perms",
                   acts=(acts := view_acts("turn", q, asked, tab=t)), act_on=view_on("turn", acts),
                   head_end=unpicked_link(sc, unpicked, token, None if view is None else len(view["mis_rows"])),
                   head_tabs=tabs_html(tab_counts(rows, today=today), t, mines=mine_ids(rows), dones=done_ids(rows), asked=asked, q=q),
                   head=stage_head(t, asked, q))


# ── 동작 판(태스크 7 → 이슈 #20145) ───────────────────────────────────────────

ANSWER = ' data-pri="answer"'             # 채운 단추가 「답하기」인 판 — 단추는 결정 뿌리 안에 남고 CSS 가 바닥에 붙인다
PANEL_EVENTS = 5                         # 최근 기록 몇 건(타임라인 꼬리)
_MERGE_AT = {"등록": ("created", None), "진행": ("updated", ("running", "failed", "merged")),
             "완료": ("updated", ("merged",))}


def _hm_or_day(at, now):
    """칸 밑 시각 — 오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`. 못 읽으면 빈 글."""
    a = str(at or "").replace(" ", "T")
    if len(a) < 16:
        return ""
    return a[11:16] if now is not None and a[:10] == now.strftime("%Y-%m-%d") else f"{a[5:10]} {a[11:16]}"


def _cell_at(row, c, *, merge, now):
    if not merge:
        return _hm_or_day((row.get("evidence") or {}).get(c["name"]), now)
    req = row.get("req") or {}
    key, states = _MERGE_AT.get(c["name"], (None, None))
    if not key or (states and req.get("state") not in states):
        return ""
    return _hm_or_day(req.get(key), now)


def big_cells(row, *, now=None):
    """판 끝의 단계 — 세션 다섯 칸과 머지 네 칸이 한 줄씩이고 칸 밑에 단계 이름, 올림 글에 상태와 처음 시각(세션 단계는 `sessionsteps` 의 첫
    근거, 머지는 요청의 등록·갱신 시각)이 든다. 칸 모양은 목록 아홉 칸과 같은 상태 class(`wf-s-<키>`)다."""
    def one(c, merge):
        at = _cell_at(row, c, merge=merge, now=now)
        note = _fail_note(row, c) if merge else ""
        badge = f'<b class="wf-n">{int(row["prior_fails"])}</b>' if note else ""
        return (f'<span class="wf-bc" title="{ui.esc(_title(c, note + (" · " + at if at else "")))}">'
                f'<i class="wf-cx{" wf-mg" if merge else ""} wf-s-{ui.esc(c["state"])}">{badge}</i>{ui.esc(c["name"])}</span>')
    sess = "".join(one(c, False) for c in row["slices"])
    merge = ("".join(one(c, True) for c in row["arcs"]) if row.get("arcs")
             else f'<span class="wf-bnone">{ui.esc(row.get("arcs_none") or "")}</span>')
    return (f'<div class="wf-big" role="img" aria-label="{ui.esc(label(row))}">'
            f'<span class="wf-bg"><b>세션</b>{sess}</span><span class="wf-bg"><b>머지</b>{merge}</span></div>')


LADDER = "이 이슈의 단계"
RUN_DID = "이번 회차가 한 일"


PENDING_LADDER = "닫힘 — 이슈는 닫혔고 일은 아직이다"      # 닫혔는데 일이 안 끝난 처음 이슈의 「끝남」 줄(이슈 #20134 판단 44)


def issue_ladder(row, pending=False):
    """판 끝 「이 이슈의 단계」(이슈 #20145 r2 9절·10절 4.3) — 이름 붙은 네 칸(지금 칸 이름이 진하다)과 판 장부(판마다 번호·제목·상태).
    단계가 없거나 칸이 없는 단계(시작 전·단계 모름·끝남)는 낱말과 까닭 한 줄이다. 판 장부는 판이 둘 이상일 때만.
    pending: 닫혔는데 일이 안 끝난 처음 이슈 — 「끝남」 줄은 끝난 것으로 읽히므로 `PENDING_LADDER` 로 바꾼다(다른 낱말은 그대로)."""
    import pan_ledger
    stg = row.get("stage")
    if not stg:
        return ""
    if stg["d"] < 0 and stg["c"] < 0:
        tip = PENDING_LADDER if pending and stg["w"] == issuestage.ENDED else stg["tip"]
        body = f'<p class="wf-lad-w">{ui.esc(tip)}</p>'
    else:
        on = ' class="on"'
        names = "".join(f'<span{on if i == stg["c"] else ""}>{n}</span>' for i, n in enumerate(issuestage.STEPS))
        body = (f'<div class="wf-lad" role="img" aria-label="{ui.esc(stg["tip"])}">{stage_bar(stg, big=True)}'
                f'<div class="wf-lad-n">{names}</div></div>')
    pans = row.get("ledger") or []
    if len(pans) > 1:
        body += "".join(f'<div class="wf-pn"><span>판 {p.k}</span><span title="{ui.esc(p.title)}">{ui.esc(p.title)}</span>'
                        f'<span>{ui.esc(pan_ledger.describe(p))}</span></div>' for p in pans)
    return f'<h3 class="wf-sub">{LADDER}</h3>{body}'


def _recent_events(conn, token, iid):
    """최근 기록 — 상세 타임라인(`timeline.events`)의 꼬리 `PANEL_EVENTS` 건을 같은 렌더로, 읽기만. 고치고 지우고 다시 여는 것은 정보 면의 같은
    기록이 맡는다. 회차 끝(세션 조회)과 커밋 자동 수집(git)은 빼고 DB 만 읽는다."""
    import issues
    import timeline
    import tracker
    evs = timeline.events(conn, iid)[-PANEL_EVENTS:]
    if not evs:
        return ""
    logs = {e["id"]: e for e in tracker.logs(conn, iid)}
    detail = f"/issues/{iid}"

    def log_item(e):
        return issues._log_item(token, iid, "/issues", detail, e, 0, locked=True)

    def dec_log(lid):
        e = logs.get(lid)
        return issues._log_body(e, detail, locked=True) if e is not None else ""
    return timeline.render(token, iid, evs, log_item=log_item, dec_log=dec_log, lock=lambda *_a: True)


def _lostpc_box(row, token, now):
    if not row.get("lostpc"):
        return ""
    import pclost_view
    return pclost_view.row_box(row, token, now.timestamp())


def render_panel(token, iid, *, agents=None, now=None, own=False):
    """`GET /issues/<id>/panel` — 동작 판 `[data-pane=detail]` 에 끼는 조각(`web/flow.js`).
    (상태 코드, html). 뿌리는 `.wf-panel[data-panel=<표시 행 id>]` 하나, 실패는 같은 꼴의 경고 상자(`data-fail`)다.

    판은 굴리는 몸(`.wf-pb`)과 붙박이 바닥(`.wf-pf`)이다. 몸의 차례는 1회차 4.3절 — 머리(번호 · 단계 낱말 · 꼬리 글 · 닫기, 제목, 세션 줄과
    「끝나면 →」), 결정, 진단 자리, 줄 묶음(`panel_lines`), 최근 기록, 「이 이슈의 단계」(`issue_ladder`)와 「이번 회차가 한 일」(`big_cells`, r2 9절). 바닥에는 채운 단추 하나가 선다(`panel_primary`). 채운 것이 「답하기」면
    바닥은 비고 단추는 그 결정의 뿌리 안에 남는다(`_panel_decisions`). 사슬 구성원의 열린 결정도 함께 낸다(행의 결정 수가 구성원 합이다).

    agents: 살아 있는 세션 목록(`console.peek_agents(PANEL_AGENTS_AGE)` 의 캐시 값, 비었으면 `_agents_or_none`, None 은 조회 실패) — 화면
    마킹이 읽는 산 표지(`talkview.live_mark`)가 쓴다.
    own: 참이면 자식 행이 연 판이다 — 목록에 행이 없는 이슈(보관 중)여도 대표 행 대신 그 이슈 자신의 행을 낸다(이슈 #20284, `flow.one`)."""
    import flow
    import talkview
    import tracker
    shown_now = now or dt.datetime.now()
    try:
        conn = tracker.connect()
        try:
            # now 는 그대로 넘긴다 — 시각을 준 호출은 세션 목록 10초 캐시를 건너뛴다(시험 전용, `sessionlist._assembled`)
            # exc: 닫힌 사슬 접기 예외 구성원이면 그 이슈 자신의 행(이슈 #2417 판단 13) — 목록의 예외 행을 눌렀을 때
            vw = _viewer()
            row = flow.one(conn, iid, now=now, exc=True, own=own, **vw)
            if row is None:
                return 404, _panel_fail(iid, "없는 이슈", f"#{iid} 를 찾지 못했다 — 지워졌거나 번호가 틀렸다")
            _attach_code(conn, [row], now)
            _attach_mine(conn, [row], shown_now.date(), now=shown_now)
            outpulse.attach(conn, [row], shown_now.timestamp())
            _attach_lostpc(conn, [row], shown_now.timestamp())
            _attach_unseen(conn, [row], now, viewer=vw.get("viewer"), only=True)  # 판의 「봤음」 재료 — 목록과 같은 판정을 이 행 구성원만
            _attach_next(conn, _attach_boards(conn, [row]))
            rid = row["iid"]
            tl = _recent_events(conn, token, rid)
            key, pri = panel_primary(row, token=token)
            decs = _panel_decisions(conn, token, row, answer=key == "answer")
            # 열린 결정이 정말 없나 — 폼이 없는 것만으로는 모른다(남의 요청의 물음은 열려 있어도 안 그린다). web/decpanel.js `swept` 가 읽는다
            none = "" if tracker.decisions(conn, rid, state="open") else " data-dec-none"
            mark = talkview.live_mark(rid, tracker.sessions_for(conn, rid), agents)
            band = _panel_band(conn, token, row, now)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 판 하나만 접는다(목록은 산다)
        return 200, _panel_fail(iid, "상세를 만들 수 없다", str(e) or e.__class__.__name__)
    wait = bool(row.get("work_wait"))          # 닫혔는데 일이 안 끝난 처음 이슈 — 단계 차례의 「끝남」을 바꾼다(이슈 #20134 판단 45)
    # 머리는 번호와 닫기뿐 — 단계 낱말·까닭·일 조각은 제목 아래 값 표(이슈 #20284 S4)가 줄 제한 없이 싣는다(같은 값이 두 번 서지 않게)
    head = (f'<div class="wf-dh"><p class="wf-dm"><span class="id">#{rid}</span></p>{PANEL_X}</div>'
            f'<h2 class="wf-dt">{ui.esc(row["title"])}</h2>{value_table(row, names=ui.shown_scope() is None, now=now)}'
            f'{_lostpc_box(row, token, shown_now)}'
            f'{_auto_si(row)}{rel_group(row, rel_items(row, {}))}'
            f'{_work_info(row)}{_rc_facts(row, shown_now)}{_head_info(row)}')
    body = (head + mark + decs + _diag_slot(row)
            + f'<div class="wf-ls">{_lines_html(row, token=token, phone=False, now=shown_now)}</div>'
            + (f'<h3 class="wf-sub">최근 기록</h3>{tl}' if tl else "")
            + issue_ladder(row, wait)
            + f'<h3 class="wf-sub">{RUN_DID}</h3>{big_cells(row, now=shown_now)}{band}'
            + usage_link(rid))
    ask = key == "answer"
    return 200, (f'<div class="wf-panel" data-panel="{rid}"{ANSWER if ask else ""}{none}><div class="wf-pb" data-wf-body>{body}</div>'
                 f'<div class="wf-pf" data-wf-foot>{"" if ask else pri}</div></div>')


USAGE_GO = "이 이슈의 토큰 사용량"


def usage_link(iid):
    """상세 끝의 토큰 사용량 화면 이 이슈 상세로(이슈 #20436) — 처음부터의 합(`days=all`). 번호가 아니면 빈 글."""
    iid = str(iid or "")
    if not (iid.isascii() and iid.isdigit()):
        return ""
    return (f'<p class="wf-usp"><a class="wf-us" href="{ui.esc(ui.addr(f"/usage?issue={int(iid)}&days=all"))}">'
            f'{ui.icon("data_usage")}{USAGE_GO}</a></p>')


def _sess_line(row):
    """「세션 n번 띄움 · n회차 · 나: …」(판단 8·9) — 앞의 n 은 그 이슈의 `issue_session` 행 수, 회차는 행이 쥔 세션이 이 이슈 것일 때만(사슬의
    다른 구성원 회차를 이 이슈의 회차로 말하지 않는다), 「나: …」는 마지막 보낸 글(사람 글, 이스케이프). 세션을 띄운 적이 없으면 빈 글."""
    n, s, mine = int(row.get("sess_n") or 0), row.get("session") or {}, (row.get("mine") or "").strip()
    if not n:
        return ""
    rnd = f' · {int(row["n"])}회차' if row.get("n") and s.get("iid") == row["iid"] else ""
    return f"세션 {n:,}번 띄움{rnd}" + (f" · 나: {mine}" if mine else "")


def _work_info(row, work=None):
    """행 시트·오른쪽 판 값 표 아래의 일 두 줄 — 계보 카드 맨 위와 같은 `issues._work_span` 의 일 시작·일 끝(이슈 #20134 판단 36). 처음 이슈 줄과
    옛 일 알약 줄(`workspan.head_work`)은 값 표(「처음 이슈」·「막는 것」 줄)가 대신한다(이슈 #20284 S4). 이슈 하나뿐인 일·이슈 없는 행·읽기 실패는
    ''(`head_work` 가 None 인 행 — 지금 시트 그대로).

    work: 시트는 목록 행의 요약(`row["work"]` — 목록 한 번에 읽은 `workspan.index` 값이라 행마다 DB 를 읽지 않는다). 판도 행의 `work` 다 — `flow.one(exc=True)` 가 행 이슈의
    `work_of` 를 이슈 둘 이상인 일이면 늘 싣는다(`flow._panel_works`). 안 주면 행의 것."""
    w = work if work is not None else row.get("work")
    if not (w and row.get("iid") is not None and workspan.head_work(w, row["iid"])):
        return ""
    import issues
    return issues._work_span(w, row["iid"], skip_first=True)


def _head_info(row):
    """제목 아래 덧줄 — 세션 줄, 다음 판이 있으면 「끝나면 → 다음 #N 외 n판 · 자동」(`row["pans"]`, `_attach_next`), 최근 끝남 행의 못 찾은
    후속과 첨부 파일 수. 이슈 없는 세션은 없다."""
    if row["free"]:
        return ""
    out = [promoted_line(row), _sess_line(row)]
    if row.get("pans"):
        import now_view
        out.append("끝나면 → " + now_view.chain_short(row["pans"]))
    if _recent_done(row) and not _team_dark(row):
        out += [FU_MISSING if row.get("fu_missing") and not row.get("fups") else "",
                f'첨부 파일 {int(row["files_n"]):,}개 · 이슈 정보 면에서' if row.get("files_n") else ""]
    return "".join(f'<p class="wf-si">{ui.esc(x)}</p>' for x in out if x)


def _dec_html(token, row, d, go=None):
    """이슈 하나의 열린 결정 — 흐름 꼴 결정 판(`decision_panel.render(flow=True)`)과 그 줄(밀어 두기·글·파일로 답하기·결정 화면). 모두 밀어 둔
    것이면 한 줄로 접는다(판단 36). go: 데스크톱 판이 주는 「답하기」 칸의 class — 주면 폼·줄·단추를 결정 뿌리 `[data-dp-root]` 에 담는다.
    폰 시트는 행이 뿌리이고 단추는 시트 바닥이라 주지 않는다."""
    import decision_panel
    import flow
    iid, rows = int(d["issue"]["id"]), d["rows"]
    html = (decision_panel.render(token, d["issue"], rows, prior=d["prior"], live=d["live"], wait_tag=d["wait_tag"], deferred=d["deferred"],
                                  back=flow.BACK, flow=True, own=iid == row["iid"])
            + '<div class="wf-dl">' + decision_panel.lines(token, iid, sorted(rows, key=lambda r: bool(r["deferred_at"])),
                                                           deferred=d["deferred"], back=flow.BACK, issue_link=False) + "</div>")
    if go is not None:
        html = (f'<section class="wf-dec" data-dp-root data-ask-iid="{iid}" aria-label="열린 결정">{html}'
                f'<div class="wf-dgo{go}">{decision_panel.go(iid, rows)}</div></section>')
    if not d["deferred"]:
        return html
    nav = _NAV if go is not None else ""
    return (f'<details class="dp-dfr" data-wf-fold="dfr-{iid}" name="dp-dfr"><summary{nav}>'
            f'{decision_panel.parked_line(rows[0]["title"], len(rows))}</summary>{html}</details>')


def _panel_decisions(conn, token, row, *, answer=False):
    """판의 열린 결정 자리(#2280 판단 42·64, 이슈 #2344 판 4) — 옛 「지금」 화면과 함께 쓰던 공유 결정 판(`decision_panel`). 그 행의 구성원(`member_ids`, 행의 결정 수와 같은 몫 — 형제의 결정은 형제 행의 판에 선다)마다 열린 결정이 있는 이슈 하나에 판
    하나다(`.wf-dec[data-dp-root]` — 폼 · 줄 · 「답하기」 `[data-dp-go]`). 보내기 단위(`/issues/<id>/decisions/answers`)가 이슈 하나라 구성원 이슈를
    한 폼에 섞지 않는다. 판은 패널이 원본이라 `web/decpanel.js` 가 `[data-dp-root]` 를 뿌리로 받아 보낸다(10초 유예, 판단 83). 답의 복귀는 `back=flow`.
    answer: 채운 단추가 「답하기」다 — 답할 결정을 품은 이슈(`ask_iid`)의 판이 맨 위이고 그 단추만 채운다(`.pri`, CSS 가 바닥에 붙인다)."""
    ask = row.get("ask_iid")
    ids = row.get("member_ids") or [row["iid"]]
    got = [_dec_data(conn, m, _live(row)) for m in sorted(ids, key=lambda m: (m != ask, m))]
    return "".join(_dec_html(token, row, d, go=" pri" if answer and d["issue"]["id"] == ask else "") for d in got if d)


LIVE_GROUPS = ("wait", "work", "unknown")       # 흐름 행 세션이 산 갈래(`flow._sess` 의 group, `decision_panel.session_word`)


def _live(row):
    """흐름 행 세션이 산 갈래인가 — 결정 판의 세션 낱말(`decision_panel.session_word`) 재료."""
    return (row.get("session") or {}).get("group") in LIVE_GROUPS


def _dec_data(conn, iid, live):
    """이슈 하나의 열린 결정 판 재료 `{"issue", "rows", "prior", "live", "wait_tag", "deferred"}` — 열린 결정이 없으면 None.
    패널의 결정 자리(`_panel_decisions`)와 폰 시트(`_attach_boards`)가 같이 쓴다. 밀어 둔 결정도 싣는다 — 모두 밀어 둔
    것이면 `deferred`(판 머리 표지)."""
    import askcopy
    import decision_panel
    import tracker
    rows = [] if askcopy.not_to_answer(conn, [iid]) else tracker.decisions(conn, iid, state="open")     # 남의 요청의 물음은 판에 안 선다(M-3)
    issue = tracker.get(conn, iid) if rows else None
    if issue is None:
        return None
    return {"issue": issue, "rows": rows, "live": live,
            "prior": {int(r["id"]): decision_panel.prior_lines(conn, r) for r in rows},
            "wait_tag": tracker.WAIT_DECISION_TAG in [t for t in (issue.get("tags") or "").split(",") if t],
            "deferred": all(r["deferred_at"] for r in rows)}


def _attach_boards(conn, rows):
    """폰 시트의 결정 판 재료(#2280 판단 41)를 행에 단다 — 답할 결정을 품은 이슈(`ask_iid`, 행이 가는 곳과 같다), 밀어 둔 것뿐이면 그 가운데 가장
    늦은 이슈 하나의 판을 `row["board"]` 로. 행 하나에 판 하나다 — 시트의 채운 단추는 하나이고 결정 판의 보내기 단위가 이슈 하나다. 사슬 구성원
    여럿이 결정을 품으면 나머지는 데스크톱 판과 이슈 상세에서 답한다. 이슈 없는 행은 건너뛴다."""
    import tracker
    counts = tracker.open_decision_counts(conn)
    for r in rows:
        if r["free"]:
            continue
        dec = r.get("ask_iid") or max((i for i in {r["iid"], *(r.get("member_ids") or ())} if counts.get(i, 0) > 0), default=None)
        if dec is not None:
            r["board"] = _dec_data(conn, dec, _live(r))
    return rows


def _attach_next(conn, rows):
    """「끝나면 →」 재료 — 이어지는 열린 판이 있는 행에만 `row["pans"]`(`now_model.next_pans`)를 단다. 앞 판이 되는 이슈를 먼저 한 번에 읽어, 이어질
    것이 없는 행마다 묻지 않는다."""
    import now_model
    heads = {r[0] for r in conn.execute("SELECT parent_id FROM issue_task WHERE state<>'done' AND parent_id IS NOT NULL UNION "
                                        "SELECT d.dep_id FROM issue_dep d JOIN issue_task t ON t.id=d.issue_id WHERE t.state<>'done' AND d.proposed=0")}
    for r in rows:
        if not r["free"] and r["iid"] in heads:
            r["pans"] = now_model.next_pans(conn, r["iid"])
    return rows


def _panel_band(conn, token, row, now):
    """단계 아래 머지 진행 띠(이슈 #1328 결정 3·17) — 상세 머리와 같은 그리는 함수, 단추는 없다(머지 줄이 이미 「게이트 로그」·
    「머지 재시도」다). 띠는 아홉 칸의 머지 요청을 낸 이슈(사슬이면 그 구성원)의 것이다."""
    import merge_band
    import tracker
    req = row.get("req") or {}
    mr = tracker.merge_req(conn, req["id"]) if req.get("id") else None
    iid = mr["issue_id"] if mr else row["iid"]
    return merge_band.issue_slot(conn, iid, place="panel", token=token, now=now)


def _panel_fail(iid, title, detail):
    return (f'<div class="wf-panel" data-panel="{int(iid)}" data-fail><div class="wf-pb" data-wf-body><div class="wf-dh"><p class="wf-dm">'
            f'<span class="id">#{int(iid)}</span></p>{PANEL_X}</div>{ui.alert(title, detail, "목록은 그대로다")}</div>'
            f'<div class="wf-pf" data-wf-foot>{_la("info", f"/issues/{int(iid)}{_info_mark()}", ui.icon("article"), INFO_OPEN, attrs=" data-wf-pri")}'
            "</div></div>")


# ── 머지 큐 띠(태스크 8) ─────────────────────────────────────────────────────

def strip(token, *, auto, halts=(), counts=(0, 0, 0), pushes=(), lock=""):
    """머지 큐 띠 — `merge_queue.render_strip` 이 재료를 넘긴다. 뿌리 `.wf-strip[data-slot=merge-strip]` 하나.

    halts: [(저장소 이름, 사유)], counts: (승인 대기, 등록 자동 차례, 진행), pushes: [(키, 이름, 대기 커밋 수|None,
    사유, 콘솔이 직접 미는가)]. 토글은 `back=flow` 로 흐름에 돌아오고, 「지금 push」는 머지 큐의 확인 단계로 간다.
    lock: 팀이 자동 처리 칸을 잠갔으면(이슈 #20575) 「팀이 잠갔다 — 설정에서 보기」 링크 HTML — 토글 단추가 꺼지고 링크가 곁에 선다."""
    import flow
    out = [f'<a class="wf-halt" href="{ui.base()}/merge"{ui.tip(why)}>{ui.icon("warning")} {ui.esc(lab)} 큐 정지 — '
           '아무것도 안 민다</a>' for lab, why in halts]
    to = "0" if auto else "1"
    out.append(f'<span class="wf-sg"><span class="wf-lab">{ui.icon("account_tree")} 머지 큐</span>'
               + ui.pill("ok" if auto else "warn", "자동 처리 켜짐" if auto else "승인 대기")
               + f'<form class="wf-af" action="{ui.base()}/merge/auto" method="post">'
               + ui.hidden("token", token) + ui.hidden("to", to) + ui.hidden("back", flow.BACK)
               + '<button type="submit" class="btn ghost sm"' + (" disabled" if lock else "")
               + ui.tip("등록이 곧 승인이던 것을 사람 승인으로 바꾼다" if auto else "등록되면 큐가 순서대로 민다")
               + f'>{"승인 대기로" if auto else "자동 처리로"}</button></form>{lock}</span>')
    w, a, r = counts
    out.append(f'<span class="wf-sg wf-cnt">승인 대기 <b>{int(w)}</b> · 등록, 자동 차례 <b>{int(a)}</b>'
               f' · 진행 <b>{int(r)}</b></span>')
    for key, lab, n, err, direct in pushes:
        cnt = "?" if n is None else str(int(n))
        tip = (f"대기 커밋 확인 못 함 — {err}" if n is None else "밀 커밋 수(origin 보다 앞선 커밋)")
        btn = ""
        if n is None or n > 0:
            btn = (f'<form class="wf-af" action="{ui.base()}/merge/push" method="post">'
                   + ui.hidden("token", token) + ui.hidden("repo", key)
                   + '<button type="submit" class="btn ghost sm"'
                   + ui.tip("콘솔이 직접 민다 — 확인 한 번" if direct else
                            "배치 push 세션을 당긴다 — 확인 화면에서 근무 창을 본다")
                   + '>지금 push</button></form>')
        out.append(f'<span class="wf-sg"><span class="wf-lab">{ui.esc(lab)}</span>'
                   f'<span{ui.tip(tip)}>대기 커밋 <b>{ui.esc(cnt)}</b></span>{btn}</span>')
    out.append(f'<a class="wf-sg wf-tomq" href="{ui.base()}/merge">머지 큐</a>')
    return ('<div class="wf-strip" data-slot="merge-strip" role="region" aria-label="머지 큐">'
            + "".join(out) + "</div>")


def strip_fail(detail):
    return ('<div class="wf-strip" data-slot="merge-strip" role="region" aria-label="머지 큐">'
            + ui.alert("머지 큐를 못 읽었다", detail, "머지 큐 화면에서 다시 본다")
            + f'<a class="wf-sg wf-tomq" href="{ui.base()}/merge">머지 큐</a></div>')
