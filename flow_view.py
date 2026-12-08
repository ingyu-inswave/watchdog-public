"""flow_view — 작업 흐름의 그림(이슈 #1082, spec 1055 §3.3 「고리 계열」 9·§5.4 태스크 4).

`flow.rows` 가 낸 행 dict 를 HTML 로만 옮긴다 — 판정은 여기서 다시 하지 않는다. 글은 모두 `ui.esc`.

- `ring(row)` — 20px 고리 시계. 안 원판 다섯 조각(r 6.7)이 세션 진행, 바깥 네 호(r 8.9)가 머지 진행, 가운데
  원이 표식(! 내 차례, ✓ 머지됨, ✕ 실패). 조각과 호마다 `<title>`(단계 · 상태)이 툴팁이다.
- `cells(row)` — 압축 1 의 12×8px 아홉 칸(세션 다섯, 틈 하나, 머지 넷). 평소 숨고 행(`.wf-row`)에 올려 놓거나
  포커스하거나 고른 행(`.sel`)에서만 펼친다(결정 D8 9 고리와 포커스 펼침).
- `mark(row)` — 둘을 한 자리에.
- `render_list(rows, *, token)` — 묶음 넷과 행(`.wf-row[data-nav-item]`, 행 본문 링크 `a.wf-go` 에
  `data-nav-main` — #2280 꼴, `row_html`). 행 동작과 `.` 행 메뉴(`issues._row_menu`)는 숨은 `.wf-a` 에 남는다. 행 동작 폼은
  `back=flow` 를 싣는다(`flow.back_loc`). 폰 길게 누름 시트의 재료(열린 결정 판·동작 줄)는 행 끝 숨은 덩이다(`_sheet`).
  묶음 머리(색 점, 이름, 개수 알약)는 목록 위에 선다(이슈 #1116, spec 1113 §4.3).
- 단추 꼴(spec 1113 §4.5) — 내 차례 행만 아이콘+글 채운 단추, 나머지 구획과 이슈 없는 행은 아이콘만 유령 단추
  (`aria-label` 이 이름, 툴팁이 누르면 일어나는 일). 한 번뿐인 머리 동작(접기, 지금 push, 머지 큐, 전체 화면)은
  글만 쓴다.
- `toolbar(view, q)` — 이슈 화면 세 보기 본문 맨 위의 도구줄(이슈 #2344): 나눔 단추(차례별·만든 순·상태별), ⋯ 메뉴(사슬 보기·
  기술지원 시작·상시 비서 시작·머지 큐 열기·칸 읽는 법), 거르기 칸. `render_page` — 맨 `/issues`(와 `/issues?q=`) 쪽.

상태 기호는 SVG 선과 CSS 로 그린다. 아이콘 글꼴은 97개만 담은 subset 이라 새 이름을 쓰면 글자가 그대로
드러난다(`docs/icons.md`). 칸 상태 키는 `flow` 모듈 머리의 표와 같고, class 는 `wf-s-<키>` 다. CSS 는
`web/shell.css` 「작업 흐름 단계 표시」 절."""
import datetime as dt
import json
import math
import re
import urllib.parse

import ui

R_SLICE, R_ARC = 6.7, 8.9
_SEL_OPEN = (".wf-row:hover .wf-cells", ".wf-row:focus-within .wf-cells", ".wf-row.sel .wf-cells")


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


def cells(row):
    """압축 1 의 아홉 칸 — 세션 다섯, 틈, 머지 넷. 이슈 없는 세션은 단계 모름 띠 하나, 머지 축이 없으면 「—」 칸."""
    out = ['<span class="wf-cells" aria-hidden="true">']
    if row.get("free"):
        st, tip = ("d", "끝남") if row["bucket"] == "done" else ("g", "단계 모름")
        out.append(f'<i class="wf-cx wf-band wf-s-{st}" title="{tip} · 이슈도 원장도 없는 세션"></i>')
    else:
        out += [f'<i class="wf-cx wf-s-{ui.esc(c["state"])}" title="{ui.esc(_title(c))}"></i>' for c in row["slices"]]
    out.append('<i class="wf-zg"></i>')
    if row.get("arcs"):
        for c in row["arcs"]:
            note = _fail_note(row, c)
            badge = f'<b class="wf-n">{int(row["prior_fails"])}</b>' if note else ""
            out.append(f'<i class="wf-cx wf-mg wf-s-{ui.esc(c["state"])}" title="{ui.esc(_title(c, note))}">'
                       f'{badge}</i>')
    else:
        out.append(f'<span class="wf-none" title="{ui.esc(row.get("arcs_none") or "")}">—</span>')
    out.append("</span>")
    return "".join(out)


def mark(row):
    """행의 단계 표시 한 자리 — 고리 + (펼칠 때만 보이는) 아홉 칸."""
    return f'<span class="wf-mark">{ring(row)}{cells(row)}</span>'


# ── 목록(태스크 5) ──────────────────────────────────────────────────────────

TITLE = "이슈"                            # 보기들이 같은 화면이라 제목도 같다(spec 1113 §4.6, D4)
LIST_HREF = "/issues?view=list"          # 상태별 보기(필터·빠른 등록·드래그 순서·병합·보관함)
CHAINS_HREF = "/issues?view=chains"      # 사슬 보기(이슈 #1956 — `chain_view.CHAINS_HREF` 와 같은 값)
MADE_HREF = "/issues?view=made"         # 만든 순 보기(이슈 #2344 판 2 — `made_view`)
# 나눔 단추(이슈 #2344 판단 9·10, #2280 판단 10·48) — (보기 이름, 주소, 이름, 묶은 기준 툴팁). 세 보기가 한 화면이고(spec 1113
# §4.6) 사슬은 ⋯ 「사슬 보기」로 간다. 「만든 순」은 판 2 가 가운데에 넣었다
SEGMENTS = (("turn", "/issues", "차례별", "차례별 — 다음에 누가 움직이나로 묶음"),
            ("made", MADE_HREF, "만든 순", "만든 순 — 이슈 번호(만든 차례)대로"),
            ("list", LIST_HREF, "상태별", "상태별 — 저장된 상태로 묶음"))
LEGEND = "원판 세션 · 고리 머지 · 칸에 대면 단계 이름"
# 행 누르는 법(#2280 판단 88, 이슈 #20027) — 폰은 탭이 대화·길게 누름이 시트, 1180px 이상은 누름이 패널·두 번 누름이 상세(flow.js)
LEGEND_TOUCH = "폰: 누르면 대화(세션이 없던 이슈는 정보) · 오른쪽으로 밀면 정보 · 길게 누르면 동작 시트"
LEGEND_DESK = "데스크톱: 누르면 오른쪽 패널 · 두 번 누르면 이슈 열기"
# 구획 색 — 머리 점과 개수 알약이 같이 쓴다(spec 1113 §4.3). 내 차례 호박, 진행 중 강조색, 최근 끝남 초록, 대기 회색.
# 머리 아이콘은 없다(§4.5 규칙 4 — 같은 아이콘이 행 동작과 뜻을 다퉜다)
_BUCKET_TONE = {"me": "warn", "run": "acc", "resv": "acc", "done": "ok", "wait": "idle", "pin": "idle"}   # pin: 고정 구획(이슈 #20011)
_FOLD_IDS = 5                            # 접이 손잡이에 미리 보여 줄 번호 수
EMPTY = "열린 이슈도 도는 세션도 닫힌 이슈도 없다"


def _with_q(href, q):
    """보기 주소에 거르기 글을 싣는다 — 보기를 바꿔도 글이 남는다(판단 4). 공백은 `%20`(`issues.list_back` 과 같다)."""
    if not q:
        return href
    return href + ("&" if "?" in href else "?") + "q=" + urllib.parse.quote(q, safe="")


def _jump_re():
    """번호 주소 꼴 정규식 — `jump.PATTERNS` 원문(결정 `1.2`, 이슈 `#12`, 리포트 `r 3`, 큐 `q 5`, 회의록 `m 1`)을 `|` 로 이었다.
    맨숫자(`jump.BARE`)는 PATTERNS 에 없어 들지 않는다 — 맨숫자는 거르기 글이다. `issuefind.js` 가 대소문자 무시로 컴파일해
    (`jump._RX` 와 같다) 이 꼴의 글은 주소에 싣지도 몸통을 받지도 않고, Enter 만 서버의 번호 바로 가기(302)에 맡긴다. 원문은
    파이썬과 JS 가 같이 읽는 꼴이다(`jump` 머리말)."""
    import jump
    return "|".join(f"(?:{src})" for _k, src, _lab in jump.PATTERNS)


def _more_menu(view, extra=None):
    """도구줄 ⋯ — 하루 한 번도 안 쓰는 것을 접는다(#2280 판단 88). 데스크톱·폰 모두 행 메뉴와 같은 펼침 메뉴
    (`details.rowmenu` — 바깥 누름 닫기·화살표는 `rowmenu.js`). 「칸 읽는 법」은 옛 범례 글을 옮긴 접이(키와 행 누르는 법도 —
    판단 88)이고 차례별에서만 뜻이 있다(r1 점검 문항 30). 「사슬 보기」는 사슬 보기 자신에서는 뺀다(지금 쪽을 가리킨다).
    extra: 그 보기만의 맨 앞 항목 [(이름, 주소)] — 만든 순의 차례 바꾸기(판단 11: 번호 차례 뒤집기, #2348 판단 79: 「처리된
    순으로」·「만든 순으로」). (이름, 주소) 하나만 줘도 된다. 주소는 거르기 글을 실은 채라 `data-keepq` 를 달아 치는 동안
    `issuefind.js` 가 글을 고쳐 단다."""
    import fieldstart   # 「기술지원 시작」 주소(이슈 #2022) — fieldstart 가 issues 를 싣는다, 그릴 때만
    import secretary    # 「상시 비서 시작」 주소(이슈 #20111) — 같은 까닭
    extra = [extra] if extra and isinstance(extra[0], str) else list(extra or ())
    items = "".join(f'<a class="mi" href="{ui.esc(ui.addr(u))}" data-keepq>{ui.esc(n)}</a>' for n, u in extra)
    items += (f'<a class="mi" href="{ui.addr(CHAINS_HREF)}">사슬 보기</a>' if view != "chains" else "")
    items += (f'<a class="mi" href="{ui.addr(fieldstart.PATH)}">기술지원 시작</a>'
              f'<a class="mi" href="{ui.addr(secretary.PAGE_PATH)}">상시 비서 시작</a>'
              f'<a class="mi" href="{ui.addr("/merge")}">머지 큐 열기</a>')
    if view == "turn":
        items += ('<details class="wf-legend"><summary class="mi">칸 읽는 법</summary>'
                  f'<div class="wf-legend-b"><p>{ui.esc(LEGEND)}</p>'
                  '<p><kbd>n</kbd> 새 이슈 · <kbd>f</kbd> 거르기 칸 · <kbd>j</kbd>/<kbd>k</kbd> 행 이동 · '
                  '<kbd>Enter</kbd> 이슈 열기 · <kbd>.</kbd> 행 메뉴</p>'
                  f'<p>{ui.esc(LEGEND_TOUCH)}</p><p>{ui.esc(LEGEND_DESK)}</p></div></details>')
    tip = " · ".join(x for x in (*(n for n, _u in extra), "사슬 보기" if view != "chains" else "", "기술지원 시작",
                                    "상시 비서 시작", "머지 큐 열기", "칸 읽는 법" if view == "turn" else "") if x)
    # `wf-tools` — `wf-more` 는 최근 끝남 「최근 처리에서 더 보기」 링크(12px 글)의 이름이라 겹치면 ⋯ 가 작은 글자로 선다
    return ('<details class="rowmenu wf-tools"><summary aria-label="보기 더"' + ui.tip(tip)
            + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">{items}</div></details>')


def toolbar(view, q="", *, find=True, menu_extra=None):
    """이슈 화면 도구줄(이슈 #2344) — 나눔 단추 · ⋯ · 거르기 칸. `view` 는 `turn`(차례별)·`made`(만든 순)·`list`(상태별)·
    `chains`(사슬). menu_extra: ⋯ 맨 앞에 설 그 보기만의 항목 [(이름, 주소)](`_more_menu`).

    나눔 단추는 보기 바꾸기 줄(`ui.view_bar`)이라 키 층의 ← → 가 칸 사이를 걷고 본문 ← → 가 앞·뒤 보기로 간다
    (#1179). 칸 주소는 거르기 글 `q` 를 싣고 `data-keepq` 라 치는 동안 거르기 모듈(web/filterbox.js)이 글을 고쳐 단다.
    `data-base` 는 글을 뺀 주소다(그대로 둔다).
    사슬 보기에서는 아무 칸도 눌린 채가 아니고(나가는 길) 거르기 칸이 없다 — 사슬 보기는 거르기를 모른다(판단 47).
    `.wf-bar` 로 감싸는 까닭: 칩 줄이 `.top` 바로 뒤에 서면 셸의 서브탭 규칙(`body > .top + .chips`)이 잡는다.

    find=False 면 거르기 칸을 그리지 않는다 — 거르기 스크립트가 안 실리는 쪽(차례별을 못 만든 경고 쪽)의 칸은 죽은 칸이다.

    거르기 칸은 공용 칸(`ui.filter_box`, 이슈 #20007 판 3)이다 — 키 층 `f` 가 이 칸으로 오고(판단 49), 이름이 없고
    `data-wd-find` 가 아니어서 `/` 는 그대로 관제소 검색 창이다. 서버로 내는 폼이 아니다(치는 대로 거른다 — 판단 4).
    「본문은 검색 창」 안내는 0건 줄(`ui.filter_zero`)의 단추가 맡는다(판단 26). 화면 엔진(`issuefind.js`)이 읽는 `data-view`·
    `data-jump` 를 꼬리로 단다."""
    q = (q or "").strip() if view != "chains" else ""
    keep = " data-keepq" if view != "chains" else ""
    out = (ui.view_bar([(_with_q(href, q), name, key == view,
                         f'data-base="{ui.esc(ui.addr(href))}"{keep}' + ui.tip(tip))
                        for key, href, name, tip in SEGMENTS])
           + _more_menu(view, menu_extra))
    if view != "chains" and find:
        out += ui.filter_box("번호·제목", "이슈", q=q, keys=("f",),
                             attrs=f'data-view="{ui.esc(view)}" data-jump="{ui.esc(_jump_re())}"')
    if view != "chains":
        # 「새 이슈」(이슈 #2344 판 3, 판단 22) — 도구줄 오른쪽 테두리 단추. 판은 세 쪽이 도구줄 뒤에 싣는 `newissue.block` 이다.
        # 1180px 아래는 CSS 가 숨긴다 — 폰·좁은 창은 FAB 「새 이슈」(r1 점검 문항 28)
        import newissue          # 늦은 import — newissue 가 issues 를 싣는다
        out += newissue.button()
    return f'<div class="wf-bar">{out}</div>'


def _pill(b, text):
    """구획 색 알약(`_BUCKET_TONE`)."""
    return f'<span class="pill {_BUCKET_TONE[b]}">{ui.esc(text)}</span>'


def _icon_only(row, compact):
    """아이콘만 단추인가(spec 1113 §4.5 규칙 1·2). 같은 동작이 되풀이되는 구획(진행 중, 최근 끝남, 대기)의 행은 이슈
    없는 행까지 아이콘만, 사람이 움직일 내 차례 행은 이슈가 없어도(물음에 걸린 bg 세션) 이름을 읽어야 하니 아이콘+글이다
    (독립 확인 지적 — 내 차례 이슈 없는 행이 아이콘만으로 섰다). 상세 패널(compact=False)은 자리가 넉넉하고 동작 하나만
    서서 늘 아이콘+글이다."""
    return compact and row["bucket"] != "me"


def _btn_cls(row, compact):
    # 채운 단추는 「내 차례」 행만 — 나머지는 테두리 단추(글자 규칙 2: 굵기와 색은 내 차례에만)
    cls = "btn sm" if row["bucket"] == "me" else "btn sm ghost"
    return cls + " icon" if _icon_only(row, compact) else cls


def _face(row, compact, label, ic):
    """단추 속 — 아이콘만이면 이름을 `aria-label` 로(아이콘은 `ui.icon` 이 스크린리더에서 숨긴다)."""
    if _icon_only(row, compact):
        return f' aria-label="{ui.esc(label)}"', ui.icon(ic)
    return "", f"{ui.icon(ic)} {ui.esc(label)}"


def _link(row, href, label, ic, tip, *, blank=False, compact=True):
    tgt = ' target="_blank" rel="noopener"' if blank else ""
    aria, face = _face(row, compact, label, ic)
    return (f'<a class="{_btn_cls(row, compact)}" data-nav-main href="{ui.addr(ui.esc(href))}"{tgt}{aria}{ui.tip(tip)}>'
            f'{face}</a>')


def _post(row, action, token, label, ic, tip, *, fields=(), confirm="", compact=True):
    """행 동작 POST 폼 — 토큰은 다른 화면 폼과 같은 숨은 칸 `token`, 복귀는 `back=flow`(`flow.back_loc`)."""
    import flow
    onsubmit = (' onsubmit="return confirm(' + ui.esc(json.dumps(confirm, ensure_ascii=False)) + ')"'
                if confirm else "")
    aria, face = _face(row, compact, label, ic)
    return (f'<form class="wf-af" action="{ui.addr(ui.esc(action))}" method="post"{onsubmit}>'
            + ui.hidden("token", token) + ui.hidden("back", flow.BACK)
            + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<button type="submit" class="{_btn_cls(row, compact)}" data-nav-main{aria}{ui.tip(tip)}>'
              f'{face}</button></form>')


def _branch(row, rid):
    req = row.get("req") or {}
    return req.get("branch") if req.get("id") == rid and req.get("branch") else f"요청 #{rid}"


def action(row, *, token="", compact=True):
    """행 동작 하나(spec §5.4 판단 2) — `data-nav-main` 을 단 링크나 폼 단추 하나. 행의 Enter 가 이것을 누른다.
    compact: 목록 행(구획 규칙대로 아이콘만일 수 있다). 상세 패널은 False 로 늘 아이콘+글이다.

    답하기는 상세의 결정 카드(`#idec`)로 간다. 1180px 이상에서 패널이 서면 `flow.js` 가 이 링크(목록 행의 숨은 원본이든
    패널 상태 줄의 것이든)를 가로채 패널의 결정 판(첫 보기 줄)에 포커스를 준다. 좁은 화면과 패널 전에는 상세가 그 자리다.
    권한 요청 행(perm)은 승인 화면으로 바로 간다 — 승인·거절은 그 화면에서만 한다(이슈 #20020).
    질문 카드·물음 행(reply)과 도는 세션 행(terminal)은 웹 터미널에 붙던 자리다 — 터미널 단추를 걷어(이슈 #2395) 그 세션을
    보는 화면을 여는 「열기」다."""
    a = row["action"]
    k, iid, bg = a["kind"], a["iid"], a.get("bg") or ""
    kw = {"compact": compact}
    if k == "answer":
        # 열린 결정이 사슬의 다른 구성원에 있으면 그 이슈의 결정 카드로(`dec_iid`)
        return _link(row, f'/issues/{a.get("dec_iid") or iid}#idec', a["label"], "call_split", "열린 결정에 답한다",
                     **kw)
    if k == "perm":
        import sessionlist as sl
        return _link(row, a["href"], a["label"], sl.PERM_ICON, sl.PERM_TIP, **kw)
    if k in ("terminal", "reply"):
        href = f"/issues/{iid}" if iid is not None else f"/sessions?s={bg[:8]}"
        return _link(row, href, "열기", "open_in_new", "세션을 보는 화면을 연다", **kw)
    if k == "relaunch":
        return _post(row, "/sessions/launch", token, a["label"], "play_circle",
                     ("" if row.get("round_said") else "끊긴 회차의 ") + "다음 회차를 띄운다 — 세션 목록의 「띄우기」와 같다",
                     fields=(("iid", str(iid)), ("s", bg[:8])), **kw)
    if k == "launch":
        return _link(row, f"/issues/{iid}#launch", a["label"], "play_circle",
                     "세션을 띄워 이 이슈를 맡긴다 — 상세의 발사 폼", **kw)
    if k == "approve":
        rid = a["rid"]
        return _post(row, f"/merge/{rid}/approve", token, a["label"], "check", "머지 요청을 큐에 올린다",
                     confirm=f"{_branch(row, rid)} 을 큐에 올린다. 승인하면 워커가 순서대로 민다. 승인할까?", **kw)
    if k == "retry":
        rid = a["rid"]
        return _post(row, f"/merge/{rid}/retry", token, a["label"], "replay", "실패한 머지 요청을 큐에 다시 올린다",
                     confirm=f"{_branch(row, rid)} 을 큐에 다시 올린다. 이미 다른 요청으로 머지됐다면 빈 머지 "
                             "커밋이 생긴다 — 재시도할까?", **kw)
    # 목록 본문 안에서 아이콘 하나는 뜻 하나다(spec 1113 §4.5 규칙 4) — 리포트 description, 로그 history
    if k == "log":
        return _link(row, f'/merge/{a["rid"]}/gate', a["label"], "history", "머지 게이트 로그", **kw)
    if k == "report":
        return _link(row, f'/issues/{a["report_iid"]}/report/{a["report"]}', a["label"], "description",
                     "최신 결과 리포트", **kw)
    return _link(row, f"/issues/{iid}", a["label"], "open_in_new", "상세를 연다", **kw)


def _cost(row):
    txt = " · ".join(p for p in (row.get("cost") or "", row.get("run") or "") if p)
    return f'<span class="wf-cost">{ui.esc(txt)}</span>' if txt else ""


def swipe_go_attrs(iid, talk_href=""):
    """도는 이슈 행의 밀어 가기 표식(이슈 #2376) — 폰에서 왼쪽 밀기는 대화 탭, 오른쪽은 정보 탭(`web/swipe.js` 「밀어 가기」가
    띠 글과 함께 읽는다). 「지금」 돌고 있음 행과 「이슈」 진행 중 행이 같이 쓴다. talk_href 는 그 회차 자리(`#s-<bg8>`)까지
    든 대화 주소 — 비면 그 이슈 대화 면이다."""
    talk = talk_href or f"/issues/{int(iid)}/talk"
    return (f' data-swipe-go data-swipe-l="talk" data-swipe-r="info"'
            f' data-go-talk="{ui.esc(ui.addr(talk))}" data-go-info="{ui.esc(ui.addr(f"/issues/{int(iid)}"))}{_info_mark()}"')


# 꼬리 앞 낱말 색(#2280 판단 87) — 구획 → 지금 쪽 낱말 색 클래스(`.nw-k` + `.st-*`, `now_list._k` 와 같은 꼴)
_TAIL_TONE = {"me": "warn", "run": "ok", "resv": "acc", "done": "ok", "wait": "mute"}


def tail_tone(row):
    """꼬리 앞 낱말의 색 — 판정은 다시 하지 않고 흐름 행이 이미 낸 값만 읽는다. 「답하기」 행의 열린 결정이 모두 밀어 둔
    것(`deferred`)이면 흐린 색, 그 밖은 구획 색. 실패는 앞 낱말이 아니라 「실패」 낱말 자체가 칠해진다(`tail`)."""
    if row["bucket"] == "me" and row.get("deferred"):
        return "mute"
    if row.get("pending"):                 # 세션 목록 첫 수집 중 — 「세션 상태 받는 중」은 아직 모르는 값이다(판단 30)
        return "mute"
    return _TAIL_TONE[row["bucket"]]


def word_rest(row, word):
    """구획 낱말을 앞에 세우는 줄(대화 목록·지금 화면의 고정 행)의 (낱말, 나머지 글) — 흐름 상태 글에서 겹치는 앞 낱말을 한 번만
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
    """행 꼬리 — 흐름 상태 글(`row["status"]`, 「단계 · 나머지」) 그대로, 앞 낱말(첫 「 · 」 앞) 하나만 구획 색을 입힌다.
    실패 행(`_failed`)은 나머지 글 안 「실패」로 시작하는 첫 낱말(「실패」·「실패한」)을 위험 색으로 따로 칠한다(#2280 판단 87
    「실패 낱말은 --danger」) — 앞 낱말은 구획 색 그대로다.

    최근 끝남 행에 `code` 가 붙으면(이슈 #2415 판단 22·R17) 「단계 낱말(상태 색) · 근거 · 닫힘 n시간 전」·「… · 회차 끝 n시간
    전 · 세션 글」 — 흐름 상태 글의 첫 「 · 」 를 띄어쓰기로 붙여 꼬리 끝에 둔다.

    받은 요청은 「받은 요청 · <보낸 사람>」이고 폰은 보낸 사람(`.wf-who`)을 안 보인다(이슈 #20110 판단 48)."""
    code = row.get("code")
    if code and row.get("bucket") == "done":
        import codestage_view
        if row.get("round_said"):
            # 「띄울 차례 · 4회차 끝남」이 먼저다 — 좁은 칸은 앞 낱말만 남는다. 단계는 그 뒤이고, 까닭 「닫거나 다음 회차를 정할 차례」는 같은 말이라 뺀다
            word, ran, *rest = row["status"].split(" · ", 2)
            return (f'<span class="nw-k st-warn">{ui.esc(word)}</span> · {ui.esc(ran)} · '
                    + codestage_view.tail_html(dict(code, det="") if code.get("none") else code)
                    + "".join(f" · {ui.esc(x)}" for x in rest))
        head, sep, rest = (row["status"] or "").partition(" · ")
        end = head + (" " + rest if sep else "")
        return codestage_view.tail_html(code) + (f" · {ui.esc(end)}" if end else "")
    head, sep, rest = (row["status"] or "").partition(" · ")
    out = f'<span class="nw-k st-{tail_tone(row)}">{ui.esc(head)}</span>'
    if not sep:
        return out
    if row.get("recv"):
        return f'{out}<span class="wf-who"> · {ui.esc(rest)}</span>'
    words = rest.split(" ")
    hit = next((i for i, w in enumerate(words) if w.startswith("실패")), None) if _failed(row) else None
    return out + " · " + " ".join(f'<span class="nw-k st-bad">{ui.esc(w)}</span>' if i == hit else ui.esc(w)
                                  for i, w in enumerate(words))


# ── 최근 끝남 행의 사실 칸(이슈 #2417 판단 12·19~23·34) ─────────────────────

FU_MISSING = "후속 못 찾음 · 인계로 닫힘"
DASH = "—"


def _recent_done(row):
    """최근 끝남 판정 행인가 — 판정(`verdict`)은 흐름 행이 최근 끝남 구획에만 단다."""
    return row.get("bucket") == "done" and bool(row.get("verdict"))


def _has_fu(row):
    return _recent_done(row) and not row.get("team") and bool(row.get("fups") or row.get("fu_missing"))


def rep_cell(row):
    """리포트 칸 — 폰 「리포트 n」/「리포트 없음」(`.wf-rep-k` 는 폰에서만 보인다), 데스크톱 「n」/「없음」. 팀 번호대 행은
    데스크톱 「—」·폰 숨김(판단 34 — 리포트는 팀 서버가 든다). 최근 끝남 판정 행이 아니면 빈 글."""
    if not _recent_done(row):
        return ""
    if row.get("team"):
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
        if row.get("fu_missing"):
            return f'<span class="wf-fl miss">{ui.esc(FU_MISSING)}</span>'
        return '<span class="wf-fl none"></span>'
    n, k, f = len(fups), int(row.get("fu_open") or 0), fups[0]
    head = f"후속 {n}" + (f" · 열림 {k}" if n >= 2 and k > 0 else "")
    more = f' <span class="wf-fl-x">외 {n - 1}</span>' if n >= 2 else ""
    return (f'<span class="wf-fl"><span class="wf-fl-n">{ui.esc(head)}</span> · <b class="wf-fu-n">#{int(f["id"])}</b>'
            f' <span class="nw-k st-{ui.esc(f["tone"])}">{ui.esc(f["word"])}</span>{more}</span>')


def layer_head(v):
    """최근 끝남 판정 층 머리(판단 12·22·23) — `v` 는 `flow.VERDICTS` 한 줄. 아이콘 + 이름(층 색) + 짧은 뜻, 긴 뜻은 `title`.
    데스크톱은 아래 행 칸 이름 셋(리포트 · 후속 · 단계 · 닫힘)이 같은 기준폭으로 선다(정렬은 근사 — 계획 「손이 많이 드는 것」 1).
    폰은 칸 이름을 숨긴다."""
    key, name, short, ic, _tone, title = v
    return (f'<div class="wf-layer l-{ui.esc(key)}" role="heading" aria-level="3" title="{ui.esc(title)}">{ui.icon(ic)}'
            f'<span class="nm"><b>{ui.esc(name)}</b> <span>· {ui.esc(short)}</span></span>'
            '<span class="ch n">리포트</span><span class="ch">후속</span><span class="ch">단계 · 닫힘</span></div>')


def bucket_counts(rows, halts_n=0, *, filtering=False):
    """구획 수(판단 29) — 구획 알약과 쪽 머리 줄(`subtitle`)이 이 하나를 쓴다. 내 차례는 정지 행까지, 최근 끝남은 7일 넘어
    접이에 든 행(`old`)을 뺀다(접이 줄이 따로 센다). 거르는 동안(filtering)은 접이를 펴고 맞는 행을 보이므로(판단 35)
    접이 행도 센다 — 화면 거르기(`issuefind.js`)가 보이는 행을 세는 셈과 같아야 치는 순간과 서버 조각이 갈리지 않는다."""
    import flow
    n = {b: 0 for b, _l, _m in flow.BUCKETS}
    n["pin"] = 0
    for r in rows:
        if r.get("pin"):
            # 고정 행은 원래 구획에서 빼고 고정 구획에 센다(이슈 #20011) — 고정 구획은 접이가 없어 7일 넘은 행도 센다
            n["pin"] += 1
            continue
        if r["bucket"] == "done" and r.get("old") and not filtering:
            continue
        n[r["bucket"]] += 1
    n["me"] += int(halts_n or 0)
    return n


# 고정 구획(이슈 #20011) — 차례별 보기 맨 위. 행의 bucket 은 그대로고 그리는 층(`render_list`)만 뽑아 세운다
PIN_NAME = "고정"
PIN_MEAN = "놓아줄 때까지 이 차례에 선다 — 손잡이를 끌어 차례를 바꾼다. 내 차례 수에는 들지 않는다"
SHEET_PIN = "고정"
SHEET_UNPIN = "고정 해제"



def row_href(row):
    """행 본문 링크의 경로(접두 없음) — 산 세션이 있는 이슈는 대화, 없는 이슈는 상세, 이슈 없는 세션은 세션 목록. 상태 표시줄의 「내 차례」
    목록(`menucount.issue_count`, 이슈 #20109)도 이 함수를 쓴다. 대화 주소의 회차 자리 `#s-<sid8>` 는 행이 `talk_href` 를 실었을 때만
    붙는다 — `flow.collect` 에 끝난 행 재료(`done_facts`)가 없으면 같은 행도 자리 없는 대화 주소다."""
    if row["free"]:
        return f'/sessions?s={row.get("bg8") or row["key"][3:]}'
    return _talk(row) if taps_talk(row) else f'/issues/{row["iid"]}'


def row_html(row, *, token="", over=False, now=None, pin=False):
    """행 하나 — `.wf-row[data-nav-item][data-key]`(#2280 꼴, 이슈 #2344 판 4). 행 본문은 링크 하나(`a.wf-go`, 산 세션이
    있는 이슈는 대화 면 — `taps_talk`, 없는 이슈는 이슈 상세, 이슈 없는 세션 행은 세션 목록)가 원판(`.wf-ic`) · 제목(`.wf-t`, 번호 흐림) · 아홉 칸(`.wf-cells`, 올리거나 고를 때만) ·
    꼬리(`.wf-st`, 앞 낱말 색) · 비용(`.wf-cost`)을 감싼다. 폰은 두 줄 64px, 좁은 마우스 창 두 줄 48px, 1180px 이상 한 줄
    40px 로 CSS 가 세운다. Enter 는 이 링크(`data-nav-main`)를 누른다. 대화 주소를 실은 링크(`data-tap="talk"`)는 폭과 상관없이
    대화다 — 폰 누름, 넓은 화면의 두 번 누름·Enter·새 탭이 같은 곳으로 간다(이슈 #20090. 그 전에는 넓은 화면에서 상세로 돌렸다).

    행 동작과 `.` 행 메뉴(`.wf-a`)는 DOM 에만 남고 CSS 가 숨긴다 — `.` 키가 연 메뉴만 보인다. 행 동작은 `data-nav-main` 을
    떼고 싣는다. over: 대기 「모두」 줄 뒤에 숨은 채 서는 행(`render_list`).
    pin: 고정 구획 행(이슈 #20011) — 본문 링크 **밖**(앞 형제)에 정렬 손잡이(`.drag-h.wf-pin-h`, `web/pinsort.js` 가 끈다)를
    달고 행에 `data-pin-iid` 를 단다. 손잡이가 링크 안이면 끌기 끝의 손 떼기가 이슈 열기가 된다. `.drag-h` 라 시트·밀기
    엔진은 거기서 시작하지 않는다(`web/sheet.js` OWNED)."""
    import issues
    title, href = row["title"], row_href(row)
    if row["free"]:
        head = f'<span class="free">이슈 없음</span> {ui.esc(title)}'   # 띄움은 글자로 — 시트 머리(복제)엔 행 CSS 여백이 없다
        full = title
    else:
        head = f'<span class="id">#{row["iid"]}</span> {ui.esc(title)}'
        full = f'#{row["iid"]} {title}'
    # 흐름 전용 인자(이슈 #1117·#1119) — 회차 끝 행에만 「다음 회차 띄우기」, 브랜치가 있는 행엔 바로가기 묶음(§4.7).
    # 상태별 보기(`?view=list`)의 행 메뉴는 이 인자를 안 받는다(f3)
    menu = (issues._row_menu(row["issue"], token, "/issues", round_bg=row.get("next_bg"),
                             shortcuts=row.get("shortcuts"), turn=row.get("turn"))
            if row.get("issue") else "")
    # 끝난 행(최근 끝남이고 산 세션이 없다)은 초록 고리를 회색으로 내린다(이슈 #1139 마크 6) — 끝난 일의 초록이
    # 내 차례의 호박·진행 중의 파랑보다 먼저 눈에 걸렸다. 산 세션이 붙은 회차 끝 행은 아직 움직일 수 있어 그대로 둔다
    # 이슈 없는 끝난 행은 프로세스가 남아 있어도 마친 일이다(이슈 #20052)
    done = row["bucket"] == "done" and (row["free"] or not (row.get("session") or {}).get("live"))
    # 최근 끝남 판정 행(`d`)은 제목 뒤에 리포트 칸·후속 줄이 서고(이슈 #2417 판단 19), 후속 줄이 서는 행(`has-fu`)은 폰에서
    # 셋째 줄만큼 높다. 꼬리는 `tail` 그대로다(#2415 꼬리를 다시 그리지 않는다)
    cls = "wf-row" + (" done" if done else "") + (" d" if _recent_done(row) else "") + (" has-fu" if _has_fu(row) else "")
    # 내 차례·진행 중·최근 끝남 이슈 행은 폰에서 밀어 대화·정보 탭으로 간다(이슈 #2376 → #2417 판단 11·25). 대화 주소는 가장
    # 나중 세션 자리까지(`talk_href`). 세션을 띄운 적이 있는 행은 대기 행이어도 민다 — 누르면 대화인 행(산 세션)은 정보로, 누르면
    # 정보인 행(끝난 세션)은 대화로 한 번에 가는 길이 밀기다(#20027 → #20090). 세션이 없던 대기 행·이슈 없는 행·정지 행은 안 민다
    go = (swipe_go_attrs(row["iid"], row.get("talk_href") or "")
          if not row["free"] and (row["bucket"] in GO_BUCKETS or had_session(row)) else "")
    tap = ' data-tap="talk"' if taps_talk(row) else ""
    act = action(row, token=token).replace(" data-nav-main", "")
    lp, sheet = _sheet(row, token=token, now=now)
    # 답하기 행은 결정을 기다리는 이슈 번호를 싣는다 — 다른 탭의 「답함 · 보내는 중」 알약 자리(#20004 2.6)
    a = row.get("action") or {}
    ask_n = a.get("dec_iid") or a.get("iid")
    ask = f' data-ask-iid="{int(ask_n)}"' if a.get("kind") == "answer" and ask_n is not None else ""
    hdl = pin_attr = ""
    if pin and not row["free"]:
        iid = int(row["iid"])
        pin_attr = f' data-pin-iid="{iid}"'
        hdl = (f'<span class="drag-h wf-pin-h" role="button" tabindex="-1" aria-label="차례 바꾸기 — 끌기"'
               f' data-iid="{iid}">{ui.icon("drag_indicator")}</span>')
    return (f'<div class="{cls}"{" hidden data-wover" if over else ""}'
            f' data-nav-item data-key="{ui.esc(row["key"])}"{filter_attrs(row)}{go}{lp}{ask}{pin_attr}>'
            f'{hdl}<a class="wf-go" href="{ui.esc(ui.addr(href))}"{tap} data-nav-main title="{ui.esc(full)}">'
            f'<span class="wf-ic">{ring(row)}</span><span class="wf-t" data-lp-t data-wd-name>{head}</span>'
            f'{rep_cell(row)}{fu_line(row)}{cells(row)}'
            f'<span class="wf-st" data-lp-m title="{ui.esc(row["status"])}">{tail(row)}</span>{_cost(row)}</a>'
            f'<div class="wf-a">{act}{menu}</div>{sheet}</div>')


# 폰 길게 누름 시트의 줄 이름(#2280 판단 41)
SHEET_TALK = "세션에 보내기"
SHEET_OPEN = "이슈 열기"
SHEET_ROUND = "다음 회차 띄우기"
SHEET_REPORT = "리포트 열기"
GO_BUCKETS = ("me", "run", "done")       # 밀어 가기 행의 구획(이슈 #2417 판단 11)


def taps_talk(row):
    """누르면(폰 누름, 넓은 화면 두 번 누름·Enter) 대화 면이 열리는 행인가 — 산 세션이 있는 이슈 행(이슈 #20090, 사람 말 「살아 있는
    세션이 있으면 첫 화면이 대화, 끝난 이슈는 정보」). 산 판정은 행 세션의 `live`(세션 목록 판정 `sig.live` — 대화 탭의 산 점과 같은
    `agents` 조회)이고, 세션 상태를 못 읽은 행(세션 없음·조회 실패)은 정보다. 그 전(#20027 결정 2)에는 세션을 한 번이라도 띄웠으면
    대화였다 — 그 판정은 밀기 대상(`had_session`)에 남는다."""
    return not row["free"] and bool((row.get("session") or {}).get("live"))


def had_session(row):
    """세션을 한 번이라도 띄운 이슈 행 — 폰에서 밀어 대화·정보로 가는 행(이슈 #20027). `sess_n` 은 끝난 행 재료
    (`flow.collect(done_facts=True)`)를 실은 행에만 있다."""
    return not row["free"] and int(row.get("sess_n") or 0) > 0


def _info_mark():
    """정보를 고른 링크의 표지(`talkview.INFO_MARK`, 이슈 #20090) — 산 세션 이슈의 정보 면이 대화로 넘기지 않는다."""
    import talkview
    return talkview.INFO_MARK


def _talk(row):
    return row.get("talk_href") or f'/issues/{row["iid"]}/talk'


def _a(href, ic, label):
    return f'<a href="{ui.esc(ui.addr(href))}">{ui.icon(ic)} {ui.esc(label)}</a>'


def _round_form(row, token):
    import flow
    return (f'<form action="{ui.base()}/sessions/launch" method="post">' + ui.hidden("token", token)
            + ui.hidden("iid", str(row["iid"])) + ui.hidden("s", row["next_bg"]) + ui.hidden("back", flow.BACK)
            + f'<button type="submit">{ui.icon("play_circle")} {SHEET_ROUND}</button></form>')


def _pin_form(row, token):
    """시트의 고정·고정 해제 줄(이슈 #20011) — `POST /issues/<번호>/pin`, `back=flow` 라 흐름 목록으로 돌아온다
    (`issues.handle_pin`). 고정 여부는 표시 이슈의 `_pinned`(사슬 구성원 any)나 `pinned`. 이슈 없는 행은 줄이 없다.
    토글이 아니라 뜻(`on=0|1`)을 보낸다 — 「고정 해제」는 사슬 단위로 보였으니 해제도 사슬 전체여야 한다(handle_pin)."""
    import flow
    iss = row.get("issue") or {}
    if row["free"] or not iss:
        return ""
    on = bool(iss.get("_pinned") or iss.get("pinned"))
    return (f'<form action="{ui.base()}/issues/{int(row["iid"])}/pin" method="post">' + ui.hidden("token", token)
            + ui.hidden("back", flow.BACK) + ui.hidden("on", "0" if on else "1")
            + f'<button type="submit">{ui.icon("push_pin", fill=on)} {SHEET_UNPIN if on else SHEET_PIN}</button></form>')


def _fu_sheet_line(f, *, primary=False):
    """시트의 후속 줄 하나(판단 24) — 띄워야 할 대기면 「후속 #N 띄우러 가기」(상세 발사 폼), 그 밖은 「후속 #N 열기 (낱말)」.
    주 단추 자리(primary)의 열기는 낱말을 뺀다."""
    n = int(f["id"])
    if f["give"] == "launch" and (primary or f["k"] == "wait_launch"):
        return _a(f"/issues/{n}#launch", "launch", f"후속 #{n} 띄우러 가기")
    return _a(f"/issues/{n}", "arrow_right_alt", f"후속 #{n} 열기" + ("" if primary else f' ({f["word"]})'))


def _done_sheet(row, token):
    """최근 끝남 판정 행의 시트 (줄 목록 [(열쇠, HTML)], 주 단추 HTML, 덧줄 HTML) — 판단 24. 줄 차례는 후속 → 리포트 → 다음
    회차(회차 끝) → 세션에 보내기 → 이슈 열기, 주 단추는 판정에서 하나, 주 단추가 된 줄은 위 줄에서 빠진다. 행 동작 줄은 없다
    (리포트 열기·이슈 열기가 그 몫)."""
    iid, fups, v = row["iid"], row.get("fups") or [], row.get("verdict")
    n_rep = 0 if row.get("team") else int(row.get("rep_n") or 0)
    lines = [(("fu", int(f["id"])), _fu_sheet_line(f)) for f in fups]
    if n_rep:
        label = SHEET_REPORT if n_rep == 1 else f"최신 {SHEET_REPORT} ({n_rep:,}개 중)"
        lines.append((("rep",), _a(f'/issues/{iid}/report/{int(row["rep_last"])}', "description", label)))
    if row.get("next_bg"):
        lines.append((("round",), _round_form(row, token)))
    pin = _pin_form(row, token)
    if pin:
        lines.append((("pin",), pin))           # 고정·고정 해제(이슈 #20011) — 세션에 보내기 앞
    lines += [(("talk",), _a(_talk(row), "forum", SHEET_TALK)),
              (("open",), _a(f"/issues/{iid}{_info_mark()}", "article", SHEET_OPEN))]
    by = dict(lines)
    launch = next((f for f in fups if f["give"] == "launch"), None)
    check = next((f for f in fups if f["give"] == "check"), None)
    if v == "launch" and launch:
        pk, pri = ("fu", int(launch["id"])), _fu_sheet_line(launch, primary=True)
    elif v == "launch" and row.get("next_bg"):
        pk = ("round",)
    elif v == "check" and check:
        pk, pri = ("fu", int(check["id"])), _fu_sheet_line(check, primary=True)
    elif v == "end" and n_rep:
        pk = ("rep",)
    else:
        pk = ("open",)
    if pk in (("round",), ("rep",), ("open",)):
        pri = by[pk]
    return [h for k, h in lines if k != pk], pri, _done_info(row, fups, n_rep)


def _done_info(row, fups, n_rep):
    """최근 끝남 시트 덧줄(판단 8·9·24) — 후속마다 「후속 #N 낱말 · 제목 (via)」, 「리포트 n개 · 최신: 제목」/「리포트 없음」(팀 행은
    줄 없음 — 팀 서버가 든다), 「첨부 파일 n개 · 이슈 정보 면에서」(있을 때), 「세션 n번 띄움 · 나: …」."""
    out = [f'<p class="wf-si"><b>후속 #{int(f["id"])}</b> <span class="nw-k st-{ui.esc(f["tone"])}">{ui.esc(f["word"])}</span>'
           f' · {ui.esc(f.get("title") or "")} ({ui.esc(f.get("via") or "")})</p>' for f in fups]
    if not row.get("team"):
        out.append(f'<p class="wf-si">리포트 {n_rep:,}개 · 최신: {ui.esc(row.get("rep_title") or "")}</p>' if n_rep
                   else '<p class="wf-si">리포트 없음</p>')
    if row.get("files_n"):
        out.append(f'<p class="wf-si">첨부 파일 {int(row["files_n"]):,}개 · 이슈 정보 면에서</p>')
    out.append(f'<p class="wf-si">{ui.esc(_sess_line(row))}</p>')
    return "".join(out)


def _sheet(row, *, token="", now=None):
    """폰 길게 누름 시트의 숨은 재료(#2280 판단 41, 이슈 #2344 판 4) — (행 표식, HTML). `web/flow.js` 가 공통 밀기 엔진의 상세
    시트(`esqSwipe.detail`)에 `[data-lp]` 행을 알리고, 엔진이 이 숨은 덩이를 복제해 시트를 짓는다(행 → 판 공용 부품 `rowpanel`
    의 숨은 덩이 꼴 그대로 — `.rp-info` 덧줄, `.rp-acts` 의 자식 하나가 줄 하나, `[data-rp-primary]` 가 맨 아래 채운 주 단추).

    - 덧줄: 그 행에 열린 결정이 있으면(`row["board"]`, `_attach_boards`) 공유 결정 판(`decision_panel.render`, 복귀 `back=flow`).
      그 행은 판의 원본 뿌리라 `data-dp-root`(web/decpanel.js 가 시트 주 단추 → 원본 누름을 받아 10초 유예로 보낸다)와
      `rowpanel.FULL`(시트 92%)·`rowpanel.KEEP` 표식을 단다. 주 단추는 `decision_panel.go`.
    - 줄: 행 동작(흐름 동작 차례 그대로 — 패널처럼 늘 아이콘+글), 「다음 회차 띄우기」(회차 끝 행), 「세션에 보내기」(이슈 대화 면,
      가장 나중 세션 자리 `talk_href`), 「이슈 열기」. 이슈 없는 세션 행은 행 동작과, 백그라운드 세션이면 「세션 끄기」(이슈 #20052). 이슈 행 덧줄 끝에 「세션 n번 띄움 · 나: …」
      (이슈 #2417 판단 8·9, 결정 판이 있으면 판 뒤). 최근 기록·작성칸은 싣지 않는다(상세의 몫).
    - 최근 끝남 판정 행(이슈 #2417 판단 24, 결정 판이 없을 때): `_done_sheet` — 후속 → 리포트 → (다음 회차) → 세션에 보내기 →
      이슈 열기, 판정에서 나온 주 단추 하나, 덧줄은 후속·리포트·첨부·세션 줄.
    - 끝남 뒤 단계(이슈 #2415 pC2): 결정 판이 없는 최근 끝남 행에 `code` 가 붙었으면 덧줄은 「코드: … · 이슈: …」와 저장소마다
      단계 목록(`codestage_view.issue_info`, 이슈 쪽 재료는 `code_meta`), 줄 맨 앞에 다음 걸음(`fix_lines`). 결정 판이 이긴다.
    행 동작은 `data-nav-main` 을 뗀다 — 행의 Enter 표적은 본문 링크 하나다."""
    import decision_panel
    import rowpanel
    d = row.get("board")
    code = row.get("code")
    at = now or dt.datetime.now()
    if not d and _recent_done(row):
        # 최근 끝남 판정 행(이슈 #2417 판단 24) — 줄 차례·주 단추. 끝남 뒤 단계(#2415 pC2)가 붙었으면 그 다음 걸음이 줄 맨 앞,
        # 그 판이 덧줄 맨 앞이다(그 덩이는 고치지 않는다)
        lines, pri, info = _done_sheet(row, token)
        fix, head = "", ""
        if code:
            import codestage_view
            fix = codestage_view.fix_lines(code.get("items"), at)
            head = codestage_view.issue_info(code, row.get("code_meta"), at)
        return " data-lp", rowpanel.acts(fix + "".join(lines), pri) + rowpanel.info(head + info)
    # 예약·닫을 차례 행의 동작은 「열기」라 아래 「이슈 열기」와 같은 줄이다 — 하나만 싣는다(이슈 #20018)
    lines = ("" if row.get("turn") and row["action"]["kind"] == "open"
             else action(row, token=token, compact=False).replace(" data-nav-main", ""))
    sess = ""
    if row["free"]:
        import flow
        import sessionlist as sl
        lines += sl.stop_form({**(row.get("session") or {}), "title": row["title"]}, token, back=flow.BACK)
    else:
        iid = row["iid"]
        if row.get("next_bg"):
            lines += _round_form(row, token)
        if row.get("turn"):                     # 예약 행 — 행 메뉴와 같은 창 둘(이슈 #20018). 폰은 이 시트가 행 메뉴 자리다
            import next_view
            lines += next_view.resv_links(iid, row["turn"]["kind"], back="/issues", cls="mi")
        lines += _pin_form(row, token)          # 고정·고정 해제(이슈 #20011)
        lines += _a(_talk(row), "forum", SHEET_TALK) + _a(f"/issues/{iid}{_info_mark()}", "article", SHEET_OPEN)
        sess = f'<p class="wf-si">{ui.esc(_sess_line(row))}</p>'     # 「세션 n번 띄움 · 나: …」(판단 8·9)
    if not d and code and row["bucket"] == "done":
        # 끝남 뒤 단계 판(이슈 #2415 pC2) — 판정이 없는 최근 끝남 행(흐름이 늘 판정을 달아 지금은 닿지 않는다)
        import codestage_view
        return " data-lp", (rowpanel.acts(codestage_view.fix_lines(code.get("items"), at) + lines, "")
                            + rowpanel.info(codestage_view.issue_info(code, row.get("code_meta"), at) + sess))
    if not d:
        return " data-lp", rowpanel.acts(lines, "") + rowpanel.info(sess)
    return (" data-lp data-dp-root" + rowpanel.FULL + rowpanel.KEEP,
            rowpanel.acts(lines, decision_panel.go(int(d["issue"]["id"]), d["rows"])) + rowpanel.info(_board(token, d) + sess))


def filter_attrs(row):
    """거르기 칸이 화면에서 곧바로 거를 재료(이슈 #2344) — `data-ids`(행 번호와 사슬 구성원 번호, 띄어 씀 — 서버의
    `render_list(q=)` 가 보는 번호와 같다)와 `data-title`(제목). 이슈 없는 행은 번호가 없다. 서버 조각이 올 때까지
    `issuefind.js` 가 같은 규칙(`tracker.filter_match`)으로 이 두 값만 본다 — 본문은 안 싣는다. 걸린 낱말을 칠할 자리는 행의
    `data-wd-name`(차례별은 `.wf-t`, 만든 순은 `.mv-t1`, 상태별은 이름 링크와 └ 줄 링크 — 이슈 #20007 판 3, web/filterbox.js 칠하기)."""
    ids = [] if row["free"] else [row["iid"], *(m for m in (row.get("member_ids") or ()) if m != row["iid"])]
    return f' data-ids="{" ".join(str(i) for i in ids)}" data-title="{ui.esc(row["title"])}"'


def _fold(rows, keep, label, *, token, now=None, open=False):
    """접이 — 손잡이(summary)도 키 층 항목이라 j/k 가 닿고 Enter·Space 가 연다. 편 상태는 제출 뒤에도
    `data-keep` 으로 되살아난다(`scroll_keep.js`). open: 편 채로 — 거를 때 맞는 행을 보인다(이슈 #2417 판단 35)."""
    if not rows:
        return ""
    ids = [f'#{r["iid"]}' if r["iid"] is not None else r["key"] for r in rows]
    more = " · ".join(ids[:_FOLD_IDS]) + (" …" if len(ids) > _FOLD_IDS else "")
    return (f'<details class="fold-inline wf-fold" data-keep="{keep}"{" open" if open else ""}>'
            f'<summary data-nav-item data-key="fold-{keep}" tabindex="0">{ui.esc(label)}'
            f'<span class="ids"> — {ui.esc(more)}</span></summary>'
            + "".join(row_html(r, token=token, now=now) for r in rows) + "</details>")


def halt_title(label, why, now):
    """정지 행 첫 줄 「머지 큐가 멈췄다 · 관제소 · 18:16 부터」 — 이 화면과 머지 큐 「손댈 것」(`merge_rows.halt_items`)이 같이
    쓴다(이슈 #20115). 시각은 정지 사유 머리(`merge_worker._set_halt` 가 `YYYY-MM-DDTHH:MM:SS · …` 로 적는다)에서 읽고,
    없으면(손으로 세운 정지) 뺀다."""
    m = re.match(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2})", why or "")
    since = _hm_or_day(m.group(1), now) if m else ""
    return " · ".join(p for p in ("머지 큐가 멈췄다", label, f"{since} 부터" if since else "") if p)


def _halt_row(label, why, now):
    """머지 큐 정지 행(이슈 #2344 판단 48) — 「내 차례」 맨 위 한 행. 누르면 재개 단추가 있는 머지 큐 화면이다. 글은 `halt_title`.
    `data-key` 가 `halt-` 라 흐름 패널·첫 행 고르기(`flow.js` rowOf)는 이 행을 건너뛴다. 꼴은 이슈 행과 같다(`row_html` —
    원판 자리에 경고 아이콘, 꼬리는 「머지 큐에서 다시 돌린다」)."""
    head = halt_title(label, why, now)
    return (f'<div class="wf-row wf-stop" data-nav-item data-key="halt-{ui.esc(label)}">'
            f'<a class="wf-go" href="{ui.addr("/merge")}" data-nav-main{ui.tip(why)}>'
            f'<span class="wf-ic wf-danger">{ui.icon("warning")}</span><span class="wf-t">{ui.esc(head)}</span>'
            '<span class="wf-st">머지 큐에서 다시 돌린다</span></a></div>')


def guide(q, nomatch=False, *, made=False, made_n=None):
    """거를 때 맨 앞 길잡이 줄(판단 41)과 0건 줄(이슈 #20007 판 3 — 공용 `ui.filter_zero("이슈가")`) — 거르기 칸은 번호·제목만
    보니 본문은 관제소 검색 창으로 넘긴다. 링크는 검색 쪽 주소라 스크립트가 없어도 가고, 그 자리에서 검색 창을 그 글로 연다
    (`data-sw-q` — 길잡이 줄은 `issuefind.js`, 0건 줄은 web/filterbox.js). 0건이면 「본문까지 찾기」 줄은 안 선다 — 0건 줄의
    「검색 창에서 「q」 찾기」 단추가 같은 일이다(결정 이력 4: 결과가 있을 때만 맨 앞 줄).

    made: 차례별만 — 「본문까지 찾기」 앞에 「끝난 이슈까지 만든 순에서 보기 — n건」 줄(판단 7·41, 링크 `data-made`)을 세운다.
    차례별 최근 끝남은 `flow.DONE_CAP` 건뿐이라 거른 결과가 적어도 끝난 이슈에 더 있을 수 있다. 링크는 `data-keepq` 라 치는
    동안 스크립트가 글을 고친다. made_n: 만든 순 「전체」에서 `q` 에 맞는 수(`tracker.made_count`). 수 자리(`data-mn`)는 어느
    글의 수인지 `data-mq` 로 들고, 화면 거르기가 글을 바꾸면 서버 맞춤이 새 수를 채울 때까지 숨는다 — 낡은 수를 보이지 않는다.
    None(못 셈)이면 수 자리 없이 줄만 선다.

    거르지 않을 때(`q` 빔)도 숨긴 채(`hidden`) 선다 — 서버 조각이 오기 전에 스크립트가 치는 대로 켜고 글을 고친다. 자리는
    data 속성(`data-guides`·`data-wd-fzero`·`data-search` — 검색 주소의 앞부분, 경로 접두 포함 — ·`data-gt` 글 자리)으로 찾는다.
    글 자리를 `span` 으로 찾으면 앞의 아이콘 span 이 잡혀 글이 아이콘 글꼴로 커다랗게 섰다.

    차례별 0건(`made` 이고 `nomatch`, 이슈 #2417 판단 32)은 다음 걸음을 하나 더 둔다 — 만든 순 전체에도 없으면(`made_n == 0`)
    길잡이 자리에 「끝난 이슈까지 찾아봤다」 한 줄(`data-gnote`), 있거나 못 셌으면(None) 「끝난 이슈까지 만든 순에서 보기」.
    빠진 줄은 다음 서버 조각(치는 대로 150ms 뒤)이 다시 세운다. 0건 줄 글은 web/filterbox.js 가 치는 대로 쓰는 글과 같다."""
    q = q or ""
    show_made = show_search = True
    note = ""
    if nomatch:
        show_search = False
        if made and made_n == 0:
            show_made = False
            note = f'<p class="wf-gnote" data-gnote>{ui.icon("check")}<span>끝난 이슈까지 찾아봤다</span></p>'
    line = note
    if made and show_made:
        n = f'<span data-mn data-mq="{ui.esc(q)}"> — {made_n:,}건</span>' if made_n is not None and q else ""
        line = (f'<a class="wf-guide" href="{ui.esc(ui.addr(_with_q(MADE_HREF, q)))}" data-keepq data-made>'
                f'{ui.icon("format_list_bulleted")}<span>끝난 이슈까지 만든 순에서 보기{n}</span></a>')
    if show_search:
        line += (f'<a class="wf-guide" href="{ui.esc(ui.addr("/search?q=" + urllib.parse.quote(q, safe="")))}"'
                 f' data-sw-q="{ui.esc(q)}" data-search="{ui.esc(ui.addr("/search?q="))}">'
                 f'{ui.icon("search")}<span data-gt>본문까지 찾기 — 검색 창에서 「{ui.esc(q)}」</span></a>')
    return (ui.filter_zero("이슈가", q=q if nomatch else "")
            # 줄이 하나도 없으면(만든 순·상태별 0건) 빈 상자를 세우지 않는다
            + f'<div class="wf-guides" data-guides{"" if q and line else " hidden"}>{line}</div>')


def render_list(rows, *, token="", notes="", sub="", q="", halts=(), now=None, made_n=None, wait_n=None):
    """작업 흐름 목록 — 묶음 다섯(빈 묶음은 안 그림, 설명은 묶음 머리의 툴팁). 묶음마다 머리(`h2.wf-g`) 아래 카드
    (`.wf-bl`) 하나에 행이 든다. 내 차례의 오래된 다시 띄우기(`sessionlist.OLD_RELAUNCH_MIN` 넘김)는 띄울 차례와 끊긴 회차로 나눠 접고, 대기의
    `issues.WAIT_FOLD_AFTER` 뒤는 숨기고 「대기 n건 모두 — 만든 순 「대기」」 줄로 넘긴다(판단 40). 최근 끝남은 판정 층
    셋(`flow.VERDICTS` — 띄울 차례 · 후속 확인 · 끝, 이슈 #2417 판단 12)으로 가르고 층이 하나뿐이어도 머리를 세운다. 7일
    넘은 띄울 차례·후속 확인(`old`)은 그 층 끝 접이에 들고, 끝 판정 닫힘이 `flow.DONE_CAP` 개를 넘으면 끝에 「최근 처리에서
    더 보기」를 단다. 구획 알약은 `bucket_counts`(접이 행 빼고, 정지 행 더해)다. 조각 갱신(태스크 8)이 이 함수의 출력을 통째로 바꿔 낀다. notes: 목록 머리 아래 알림 html(세션 목록의 낡음·조회 알림 — 조각이 함께
    갈아 끼우게 뿌리 안에 둔다). sub: 쪽 부제 글(묶음 수) — 조각을 받은 flow.js 가 `data-sub` 로 부제를 고친다.

    q: 거르기 칸 글(이슈 #2344 판단 5·7·41) — 행마다 `tracker.filter_match`(번호는 사슬 구성원 번호까지)로 묶음 안에서 거르고,
    빈 묶음은 숨고, 대기는 맞는 행을 다 싣는다(「모두」 줄 없음). 맨 앞에 「끝난 이슈까지 만든 순에서 보기 — n건」·「본문까지
    찾기」 두 줄(`guide`, made_n 이 그 n), 맞는 것이 없으면 한 줄 + 그 두 줄(판단 33). 뿌리에 `data-q` 를 달아 스크립트가 지금
    목록이 어느 글로 걸렀는지 안다.
    halts: 정지한 머지 큐 [(저장소 이름, 사유)](`merge_queue.halt_rows`) — 「내 차례」 맨 위 정지 행(판단 48). 이슈가 아니라
    거르는 동안은 숨는다. now: 정지 시각을 오늘이면 `HH:MM`, 아니면 날짜까지 쓰는 기준.
    wait_n: 대기 「모두」 줄의 n — 누르면 서는 만든 순 「대기」의 수(`tracker.made_count(state="open")`, `_wait_n`). 구획 알약의 수와
    다르다 — 대기 구획에는 세션 없는 진행·보류 이슈도 들고, 줄은 누른 뒤 보일 수를 말한다. None(못 셈)이면 수 없이 「대기 모두」."""
    import chain_state
    import flow
    import issues
    import sessionlist as sl
    import tracker
    q = (q or "").strip()
    if q:
        rows = [r for r in rows
                if tracker.filter_match(q, r["title"], () if r["free"] else [r["iid"], *(r.get("member_ids") or ())])]
    stops = "" if q else "".join(_halt_row(lab, why, now or dt.datetime.now()) for lab, why in halts)
    out = []
    counts = bucket_counts(rows, halts_n=len(halts) if stops else 0, filtering=bool(q))      # 묶음 알약 — 정지 행도 센다, 접이 행은 뺀다
    # 고정 구획(이슈 #20011) — 거른 뒤의 고정 행을 구획 **앞**에 `pin_rank` 차례로 세우고 원래 구획에서는 뺀다. 행의
    # bucket 은 그대로라 꼬리 낱말·행 동작이 산다(`flow.rows` 는 지금 화면도 쓰는 재료라 거기서 옮기지 않는다)
    # 차례 자는 상태별 목록과 같은 `tracker.pin_key`(행의 `pin_rank`, NULL 인 옛 고정은 앞) — 안정 정렬이라 같으면 흐름 차례
    pins = sorted((r for r in rows if r.get("pin")), key=tracker.pin_key)
    if pins:
        rows = [r for r in rows if not r.get("pin")]
        body = "".join(row_html(r, token=token, now=now, pin=True) for r in pins)
        out.append(f'<section class="wf-b" id="wf-g-pin" aria-label="{PIN_NAME}" data-pinsort'
                   f' data-token="{ui.esc(token)}">'
                   f'<h2 class="wf-g" title="{ui.esc(PIN_MEAN)}"><i class="wf-dot pin" aria-hidden="true"></i>'
                   f'{PIN_NAME} {_pill("pin", str(counts["pin"]))}</h2><div class="wf-bl">{body}</div></section>')
    for b, name, mean in flow.BUCKETS:
        mine = [r for r in rows if r["bucket"] == b]
        cnt = counts[b]
        if not mine and not (b == "me" and stops):
            continue
        kw = {"token": token, "now": now}
        if b == "me":
            old = [r for r in mine if r.get("old_relaunch")]
            body = stops + "".join(row_html(r, **kw) for r in mine if not r.get("old_relaunch"))
            # 접이 이름도 안의 행과 같은 낱말이다 — 「띄울 차례 · N회차 끝남」인 행을 「끊긴 회차」로 묶지 않는다(결정 20018.5)
            days = sl.OLD_RELAUNCH_MIN // 1440
            said, cut = [r for r in old if r.get("round_said")], [r for r in old if not r.get("round_said")]
            body += _fold(said, "wf-old-said", f"{days}일 넘은 {chain_state.LAUNCH_WORD} {len(said)}건", **kw)
            body += _fold(cut, "wf-old", f"오래 끊긴 회차 {len(cut)}건({days}일 넘게)", **kw)
        elif b == "wait" and len(mine) > issues.WAIT_FOLD_AFTER and not q:
            # 대기 「모두」 줄(판단 40) — 제자리에서 펴지 않고 만든 순 「대기」로 넘긴다(날짜 머리·거르기·날짜로 가기가 있는 곳).
            # 뒤 행은 숨긴 채(`data-wover`) 싣는다 — 치는 순간 화면 거르기(`issuefind.js`)가 서버 조각을 기다리지 않고 맞는 행을
            # 켠다. 거르는 동안은 맞는 행이 다 서니 줄은 숨는다(서버도 거를 때는 줄 없이 다 싣는다, 판단 7)
            n = issues.WAIT_FOLD_AFTER
            body = "".join(row_html(r, **kw) for r in mine[:n])
            body += "".join(row_html(r, over=True, **kw) for r in mine[n:])
            cnt_w = f"대기 {wait_n:,}건 모두" if wait_n is not None else "대기 모두"
            body += (f'<a class="wf-guide" href="{ui.esc(ui.addr(_with_q(MADE_HREF + "&state=open", q)))}"'
                     f' data-keepq data-wmore>{ui.icon("format_list_bulleted")}'
                     f'<span>{cnt_w} — 만든 순 「대기」</span></a>')
        elif b == "done":
            # 판정 층 셋(이슈 #2417 판단 12·14) — 한 카드 안에 층 머리, 층마다 7일 넘은 행은 끝 접이(거를 때는 편다)
            body = ""
            for v in flow.VERDICTS:
                key, vname = v[0], v[1]
                part = [r for r in mine if r.get("verdict") == key]
                if not part:
                    continue
                old = [r for r in part if r.get("old")]
                body += (layer_head(v) + "".join(row_html(r, **kw) for r in part if not r.get("old"))
                         + _fold(old, f"wf-old-{key}", f"7일 넘은 {vname} {len(old)}건", open=bool(q), **kw))
            # 판정 없는 행은 마치고 쉬는 이슈 없는 세션이다(이슈 #20052) — 층이 있으면 제 머리를 세워 앞 층의 것으로 읽히지 않게 한다
            keys = {v[0] for v in flow.VERDICTS}
            rest = [r for r in mine if r.get("verdict") not in keys]
            if rest and body:
                body += (f'<div class="wf-layer l-end" role="heading" aria-level="3">{ui.icon("check_circle")}'
                         '<span class="nm"><b>이슈 없는 세션</b> <span>· 마치고 쉬는 중</span></span></div>')
            body += "".join(row_html(r, **kw) for r in rest)
        else:
            body = "".join(row_html(r, **kw) for r in mine)
        more = ""
        if b == "done" and max((r.get("closed_more") or 0 for r in mine), default=0):
            more = (f'<a class="wf-more" href="{ui.esc(ui.addr(flow.DONE_MORE_HREF))}"'
                    + ui.tip(f"최근 끝남은 늦게 닫힌 {flow.DONE_CAP}개만 싣는다 — 그 앞은 만든 순 「처리된 순」에")
                    + '>최근 처리에서 더 보기</a>')
        out.append(f'<section class="wf-b" id="wf-g-{b}" aria-label="{ui.esc(name)}">'
                   f'<h2 class="wf-g" title="{ui.esc(mean)}"><i class="wf-dot {b}" aria-hidden="true"></i>'
                   f'{ui.esc(name)} {_pill(b, str(cnt))}</h2><div class="wf-bl">{body}</div>{more}</section>')
    # 범례(「원판 세션 · 고리 머지 …」)는 도구줄 ⋯ 「칸 읽는 법」으로 옮겼다(#2280 판단 88)
    dsub = f' data-sub="{ui.esc(sub)}"' if sub else ""
    dq = f' data-q="{ui.esc(q)}"' if q else ""
    body = "".join(out) if out or q else ui.empty(EMPTY)
    return (f'<div class="wf-list lite" data-pane="list" aria-label="작업 목록"{dsub}{dq}>'
            + guide(q, nomatch=bool(q) and not out, made=True, made_n=made_n) + notes + body + "</div>")


def subtitle(rows, halts_n=0):
    """쪽 머리 줄 — 구획 알약과 같은 셈(`bucket_counts`, 판단 29)."""
    n = bucket_counts(rows, halts_n)
    pin = f'고정 {n["pin"]} · ' if n["pin"] else ""         # 고정 구획(이슈 #20011)이 있을 때만 앞에
    return pin + f'내 차례 {n["me"]} · 진행 중 {n["run"]} · 예약 {n["resv"]} · 최근 끝남 {n["done"]} · 대기 {n["wait"]}'


def pin_rows(conn, *, now=None, viewer=None):
    """고정 행(이슈 #20011 판 2 D1) — 지금 화면·대화 목록 맨 위 고정 자리의 재료. 차례별 보기 고정 구획(`render_list`)과 같은
    집합·같은 차례가 되게 흐름 행에서 뽑는다 — `flow.collect(pins=True)` 가 목록 상한·최근 끝남 밖의 고정 이슈까지 모집단에
    더하고(보관·조각은 거기서 빠진다), `r.get("pin")` 인 행을 `tracker.pin_key` 로 안정 정렬한다. 고정한 닫힌 이슈도 실린다."""
    import flow
    kw = {} if viewer is None else {"viewer": viewer}
    got = flow.collect(conn, now=now, branches=False, pins=True, **kw)
    got.pop("notes", None)
    got.pop("stale", None)
    return _pins_of(flow.rows(**got))


def _pins_of(rows):
    """흐름 행 → 고정 행(`r.get("pin")`)만 `tracker.pin_key` 로 안정 정렬(이슈 #20011 판 2) — `pin_rows` 와 `talk_top` 이 같이 쓴다."""
    import tracker
    return sorted((r for r in rows if r.get("pin")), key=tracker.pin_key)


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


def _build(now):
    import flow
    import sessionlist as sl
    import tracker
    conn = tracker.connect()
    try:
        rows, notes, stale = flow.build(conn, now=now, **_viewer())
        _attach_code(conn, rows, now)
        return _attach_boards(conn, rows), notes, (FLOW_PENDING if stale == sl.PENDING else stale)
    finally:
        conn.close()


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


def _halts():
    """정지한 머지 큐 [(저장소 이름, 사유)] — 「내 차례」 정지 행 재료(판단 48, `merge_queue.halt_rows`). 못 읽으면 빈 목록이다
    — 정지 행 하나 때문에 목록이 죽으면 안 된다(머지 큐 화면이 정지를 따로 말한다)."""
    import merge_queue  # 함수 안 — merge_queue 가 이 모듈을 import 한다
    import tracker
    try:
        conn = tracker.connect()
        try:
            return merge_queue.halt_rows(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []


def _made_n(q):
    """거르기 길잡이의 n — 만든 순 「전체」에서 `q` 에 맞는 수(`tracker.made_count`, COUNT 한 번). 거르지 않으면 안 센다(줄이
    숨는다). 못 세면 None — 수 없이 줄만 선다(길잡이 하나 때문에 목록이 죽으면 안 된다)."""
    import tracker
    q = (q or "").strip()
    if not q:
        return None
    try:
        conn = tracker.connect()
        try:
            return tracker.made_count(conn, q)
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
            return tracker.made_count(conn, state="open", resv=issues.reserved_turns(conn, state="open"))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None


def render_list_fragment(token, *, now=None, q=""):
    """`GET /issues/flow[?q=]` — 30초 재조회 조각(`web/flow.js`)이자 거르기 칸이 치는 대로 받는 조각(이슈 #2344). 뿌리는
    목록(`[data-pane=list]`) 하나다. 실패는 조각 모양의 경고 상자 하나 — flow.js 는 뿌리가 목록이 아니면 갈아 끼우지 않고
    「새로 받지 못했다」만 알린다(세션 목록 `sessionlist.render_list_fragment` 와 같은 관용)."""
    try:
        rows, notes, stale = _build(now)
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("차례별 보기를 새로 받지 못했다", str(e) or e.__class__.__name__)
    halts = _halts()
    return render_list(rows, token=token,
                       notes="".join(ui.alert(*x) for x in notes) + stale, sub=subtitle(rows, halts_n=len(halts)),
                       q=q, halts=halts, now=now, made_n=_made_n(q), wait_n=None if q else _wait_n())


# ── 메뉴 시트 「이어 가는 대화」(이슈 #2417 판단 6·26) ──────────────────────────
# 대화 판정(`talklist.verdicts_of`)이 아니라 이 목록의 행에서 고른다 — 「내 차례」가 두 곳에서 갈리지 않게 한 원천에서 그린다.
# 구획 → (줄 클래스 꼬리, 낱말, 낱말 색). 「나를 기다림」·「일하는 중」 낱말은 이 꼴에서 쓰지 않는다. 예약·최근 끝남·대기는 고정 행
# (이슈 #20011 판 2 D3)만 싣는다 — 대기의 꼬리는 `hold` 다(`tl-g-wait` 는 대화 목록 「나를 기다림」 색이라 겹치지 않게)
TALK_TOP_WORD = {"me": ("me", "내 차례", "warn"), "run": ("run", "진행 중", "acc"),
                 "resv": ("resv", "예약", "acc"), "done": ("done", "최근 끝남", "ok"), "wait": ("hold", "대기", "mute")}


def _talk_top_row(row, fact, *, pin=False):
    """대화 목록 한 줄(메뉴 시트 꼴·펼침 판 고정 절이 같이 쓴다). pin: 고정 행(이슈 #20011 판 2) — `tl-pin` 클래스와 꼬리 앞
    채운 고정 아이콘."""
    iid = int(row["iid"])
    g, word, tone = TALK_TOP_WORD[row["bucket"]]
    sid8 = (fact or {}).get("sid8") or ""
    # 흐름 행의 talk_href 는 재료 없이 지은 행(`done_facts=False`)이면 회차 자리(#s-)가 없다 — 읽어 온 사실의 sid8 이 먼저다
    href = _flow().talk_href(iid, sid8) if sid8 else (row.get("talk_href") or _flow().talk_href(iid, ""))
    status = row.get("status") or ""
    if row["bucket"] in ("me", "run") and not row.get("turn") and not row.get("round_said"):
        # 내 차례·진행 중은 단계 뒤 글만(「구현 · 도는 중」 → 「도는 중」, 이슈 #2417 판단 6 그대로)
        rest = status.split(" · ", 1)[1] if " · " in status else status
    else:
        word, rest = word_rest(row, word)      # 고정 행 — 「닫힘 · 2시간 전」·「회차 끝 · …」은 통째로 둔다
    mine = (fact or {}).get("mine") or ""
    cls = f"tl-row tl-g-{g}" + (" tl-pin" if pin else "")
    mark = (ui.icon("push_pin", fill=True) + " ") if pin else ""
    return (f'<a class="{cls}" href="{ui.esc(ui.addr(href))}" data-iid="{iid}"'
            f' data-tl-info="{ui.base()}/issues/{iid}{_info_mark()}">'
            f'<span class="tl-ic">{ring(row)}</span>'
            f'<span class="tl-t"><b class="tl-id">#{iid}</b> {ui.esc(row.get("title") or "")}</span>'
            f'<span class="tl-m">{mark}<span class="tl-k nw-k st-{tone}">{ui.esc(word)}</span>'
            + (f' · {ui.esc(rest)}' if rest else "") + '</span>'
            + (f'<span class="tl-s">나: {ui.esc(mine)}</span>' if mine else "") + '</a>')


def _flow():
    import flow
    return flow


def talk_top(top, *, now=None):
    """`/sessions/talk?top=N` 조각 — 이 목록의 「내 차례」 다음 「진행 중」 행(목록 차례 그대로)에서 이슈 있는 앞 `top` 줄 +
    「이슈에서 모두 보기」(`talklist._all_link`). 행은 `flow.collect(done_facts=False)` 로 지어 대화 주소·보낸 글이 비어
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
            got = flow.collect(conn, now=now, branches=False, pins=True)
            got.pop("notes", None)
            got.pop("stale", None)
            out = flow.rows(**got)
            try:
                pins = [r for r in _pins_of(out) if r.get("iid") is not None and r.get("bucket") in TALK_TOP_WORD]
            except Exception:  # noqa: BLE001 — 고정 재료 하나로 대화 줄이 죽지 않게
                pins = []
            pinned = {id(r) for r in pins}
            rs = [r for r in out if r.get("iid") is not None and r.get("bucket") in ("me", "run")
                  and id(r) not in pinned]
            pick = ([r for r in rs if r["bucket"] == "me"] + [r for r in rs if r["bucket"] == "run"])[:top]
            ff = donefacts.facts(conn, [r["iid"] for r in pins + pick])
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("대화 목록을 만들 수 없다", str(e) or e.__class__.__name__)
    return ("".join(_talk_top_row(r, ff.get(r["iid"]), pin=True) for r in pins)
            + "".join(_talk_top_row(r, ff.get(r["iid"])) for r in pick) + talklist._all_link())


# ── 쪽(태스크 6) ────────────────────────────────────────────────────────────

# 상세 패널(태스크 7 `GET /issues/<id>/panel`)은 목록 오른쪽 `[data-pane=detail]` 이다. 패널은 숨은 채로 서고, 1180px
# 이상에서 `web/flow.js` 가 고른 행의 조각을 끼우며 `.wf-cols` 를 두 단(시안 55:45)으로 연다(`data-two`). 더 좁으면 패널은
# 계속 숨고 행 Enter 가 상세로 간다. 머지 큐 띠(`GET /merge/strip`)는 이 쪽에서 뺐다(이슈 #2344 판단 3) — 사람이 움직일
# 머지는 「내 차례」 행(승인 대기·실패는 그 이슈 행, 정지는 정지 행)이고 머지 큐 화면은 ⋯ 「머지 큐 열기」로 간다.
DETAIL_SLOT = '<aside class="wf-detail" data-pane="detail" aria-label="선택한 이슈" hidden></aside>'
# 행을 누르면 대화로 바뀌었다는 한 번 알림(이슈 #20027 — 앞의 「대화 탭이 빠졌다」 #2417 판단 11 자리) — 폰 판정에서만 `web/flow.js` 가 `hidden` 을 떼고, 「알았다」가 열쇠
# `HINT_KEY` 에 '1' 을 적는다(JS 와 같은 글 — 시험이 둘을 맞춰 본다). 30초 조각 밖에 서서 갱신이 다시 그리지 않는다
# 앞 알림을 닫은 사람에게도 한 번 보이게 열쇠가 다르다
TALK_HINT = "세션이 살아 있는 이슈는 누르면 대화가 열린다 — 정보는 대화 머리를 누르거나 행을 오른쪽으로 민다"
HINT_KEY = "wd:tap-talk-hint2"           # #20090 — 누름 규칙이 「산 세션만 대화」로 바뀌어 새 글을 한 번 더 보인다


def talk_hint():
    return (f'<div class="wf-hint" data-talk-hint hidden>{ui.icon("forum")}<span>{ui.esc(TALK_HINT)}</span>'
            '<button type="button" data-hint-x>알았다</button></div>')


def _sink_band():
    """알림 경고 띠(이슈 #1108) — 맨 `/issues` 가 이 쪽이라 옛 목록과 같은 띠를 여기서도 싣는다. 팀 서버 머리 한 줄
    (`issues.team_line`, 이슈 #2294 판 C 3.8 — 합류하지 않았으면 빈 글)도 상태별 목록처럼 그 뒤에 선다.
    `sink_health` 는 안 터지지만 연결은 터질 수 있다 — 띠만 접는다."""
    import issues
    import notify
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return ""
    try:
        return ui.sink_banner(notify.sink_health(conn)) + issues.team_line(conn)
    finally:
        conn.close()


def _new_block(token):
    """새 이슈 판(이슈 #2344 판 3) — 폼과 스크립트. 담기만 뒤 돌아올 자리는 맨 `/issues`(차례별)다."""
    import newissue              # 늦은 import — newissue 가 issues 를 싣는다
    return newissue.block(token, "/issues")


def render_page(token, *, now=None, q=""):
    """`GET /issues`(쿼리 없음, 또는 거르기 `q` 하나) — 작업 흐름 쪽. 도구줄, 알림, 목록, (상세 패널 자리). 그 밖의 쿼리가
    있으면 `console` 이 상태별 목록(`issues.render_issues_page`)을 그린다. meta 새로고침은 없다 — 갱신은 조각(태스크 8)이
    맡고, 조각도 거르기 글을 싣는다."""
    band = _sink_band()
    try:
        rows, notes, stale = _build(now)
    except Exception as e:  # noqa: BLE001 — 행을 못 만들면 화면 전체 대신 경고 하나(세션 목록과 같은 관용)
        return ui.page(TITLE, band + toolbar("turn", q, find=False) + _new_block(token)
                       + ui.alert("차례별 보기를 만들 수 없다", str(e) or e.__class__.__name__,
                                  "상태별 보기는 그대로 열린다")
                       + f'<p class="meta"><a href="{ui.addr(LIST_HREF)}">상태별 보기</a></p>', active="/issues")
    halts = _halts()                     # 정지 행 재료는 한 번만 — 머리 줄과 알약이 같이 센다(판단 29)
    sub = subtitle(rows, halts_n=len(halts))
    body = (band + toolbar("turn", q) + _new_block(token) + talk_hint()
            + '<div class="wf-cols">'
            + render_list(rows, token=token,
                          notes="".join(ui.alert(*x) for x in notes) + stale, sub=sub,
                          q=q, halts=halts, now=now, made_n=_made_n(q), wait_n=None if q else _wait_n())
            + DETAIL_SLOT + "</div>"
            + f"<script>{ui.FLOW_JS}</script><script>{ui.RESV_JS}</script><script>{ui.PINSORT_JS}</script><script>{ui.DECIDE_JS}</script>"
            # 진행 중 행 밀어 가기(이슈 #2376) — 공통 밀기 엔진. 폰 판정에서만 민다
            + f"<script>{ui.SWIPE_JS}</script>"
            # 패널의 결정 판(이슈 #2344 판 4, #2280 판단 64) — 엔진(swipe) 뒤. 「방금 처리」 기록(recent_done)은 이 화면에 자리가
            # 없고 같은 탭 기록에만 넣는다 — 「지금」으로 가면 「결정 다시 열기」가 거기 있다(답한 토스트가 가리키는 곳)
            + f"<script>{ui.RECENT_DONE_JS}</script><script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script>"
            # 패널 기록의 답 그림 줄(이슈 #2403 판단 25) — 누르면 같은 화면 덮개. 패널은 innerHTML 로 끼니 쪽에 미리 싣는다
            + f"<script>{ui.TALKMEDIA_JS}</script>"
            # 패널의 머지 진행 띠(이슈 #1328) — 패널은 innerHTML 로 끼니 받는 스크립트를 쪽에 미리 싣는다
            + f"<script>{ui.MERGE_BAND_JS}</script><script>{ui.FILTERBOX_JS}</script><script>{ui.ISSUEFIND_JS}</script>")
    return ui.page(TITLE, body, active="/issues", subtitle=sub, fresh="issues decisions perms")


# ── 상세 패널(태스크 7) ─────────────────────────────────────────────────────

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
    """패널의 큰 아홉 칸 — 칸 밑에 단계 이름과 처음 시각(세션 단계는 `sessionsteps` 의 첫 근거, 머지는 요청의
    등록·갱신 시각). 칸 모양은 목록 아홉 칸과 같은 상태 class(`wf-s-<키>`)다."""
    def one(c, merge):
        at = _cell_at(row, c, merge=merge, now=now)
        badge = (f'<b class="wf-n">{int(row["prior_fails"])}</b>'
                 if merge and _fail_note(row, c) else "")
        return (f'<span class="wf-bc" title="{ui.esc(_title(c, _fail_note(row, c) if merge else ""))}">'
                f'<i class="wf-cx{" wf-mg" if merge else ""} wf-s-{ui.esc(c["state"])}">{badge}</i>'
                f'<b>{ui.esc(c["name"])}</b><small>{ui.esc(at or c["word"])}</small></span>')
    if row.get("free"):
        sess = ('<span class="wf-bc"><i class="wf-cx wf-band wf-s-g"></i><b>단계 모름</b>'
                '<small>이슈도 원장도 없는 세션</small></span>')
    else:
        sess = "".join(one(c, False) for c in row["slices"])
    merge = ("".join(one(c, True) for c in row["arcs"]) if row.get("arcs")
             else f'<span class="wf-bc wf-bnone"><small>{ui.esc(row.get("arcs_none") or "")}</small></span>')
    return (f'<div class="wf-big" role="img" aria-label="{ui.esc(label(row))}">'
            f'<span class="wf-bg">{sess}</span><span class="wf-bg">{merge}</span></div>')


def _panel_log_form(token, iid):
    """짧은 작성칸 — 상세의 「댓글·결정 기록」 탭과 같은 `/issues/<id>/log`, 복귀는 흐름(`back=flow`). 글 칸은 `r` 이
    가는 칸 셋 가운데 하나(`data-wd-compose`, #2345 판단 24)라 아래에 안내 줄(`ui.compose_hint`)이 선다."""
    import flow
    return (f'<form class="wf-plog" action="{ui.base()}/issues/{iid}/log" method="post">'
            + ui.hidden("token", token) + ui.hidden("back", flow.BACK)
            + '<textarea name="text" rows="2" placeholder="댓글·결정 — 여러 줄 가능" aria-label="댓글·결정"'
              ' autocomplete="off" data-wd-compose></textarea>'
            + '<div class="wf-plogb"><span class="meta">발사되는 세션의 프롬프트에 처리 지침으로 실린다</span>'
            + f'<button type="submit" class="btn sm">{ui.icon("send")} 기록</button></div>'
            + ui.compose_hint("기록") + '</form>')


def _panel_composer(token, iid, sessions, agents):
    """패널 작성칸 — 기록 칸 하나. 이슈에 대화할 세션이 있으면 그 위에 「대화 면에서 보내기」 한 줄(`talkview.talk_go`,
    이슈 #2245 — 세션에 보내기는 대화 면이 맡는다, 탭 없음). 발사는 행 동작의 「띄우기」가 맡는다."""
    import talkview
    return talkview.talk_go(iid, sessions, agents) + _panel_log_form(token, iid)


def _recent_events(conn, token, iid):
    """최근 기록 — 상세 타임라인(`timeline.events`)의 꼬리 `PANEL_EVENTS` 건을 같은 렌더로. 회차 끝(세션 조회)과
    커밋 자동 수집(git)은 빼고 DB 만 읽는다. 로그 고치기 연필은 상세로 간다."""
    import flow
    import issues
    import timeline
    import tracker
    evs = timeline.events(conn, iid)[-PANEL_EVENTS:]
    if not evs:
        return ""
    logs = {e["id"]: e for e in tracker.logs(conn, iid)}
    detail = f"/issues/{iid}"
    lock = tracker.team_lock_check(conn, iid)   # 팀 이슈의 서버에 간 기록은 고치기·지우기 단추가 없다(이슈 #2294 판 C 3.3)

    def log_item(e):
        return issues._log_item(token, iid, "/issues", detail, e, 0, locked=lock("issue_log", e["id"]))

    def dec_log(lid):
        e = logs.get(lid)
        return issues._log_body(e, detail, locked=lock("issue_log", lid)) if e is not None else ""
    return timeline.render(token, iid, evs, log_item=log_item, dec_log=dec_log, keep=(("back", flow.BACK),),
                           lock=lock)


# 판 머리 「전체 화면」 곁 대화 바로 가기(이슈 #20090) — 세션이 없는 이슈에도 선다(전체 화면 머리의 정보·대화 탭이 늘 서는 것과 같다.
# 대화 면이 「보낼 세션이 없다」와 띄우기 길을 보인다). 주소는 행과 같은 가장 나중 세션 자리(`_talk`)
PANEL_TALK = "대화"
PANEL_TALK_TIP = "이 이슈의 대화 면으로"


def render_panel(token, iid, *, agents=None, now=None):
    """`GET /issues/<id>/panel` — 1180px 이상에서 목록 오른쪽 `[data-pane=detail]` 에 끼는 조각(`web/flow.js`).
    (상태 코드, html). 뿌리는 `.wf-panel[data-panel=<표시 행 id>]` 하나, 실패는 같은 꼴의 경고 상자다.

    머리(번호, 전체 화면), 제목, 칩 줄(상세 `#iset` 으로, 「저장소」는 `#irepo` 로), 큰 아홉 칸, 상태 글과 행 동작·행 메뉴(⋯), 리포트 덩이(최근 셋 —
    이슈 #2344 판 2, `made_view.reports_block`), 열린 결정(공유 결정 판 — `_panel_decisions`), 최근 기록 다섯, 짧은
    작성칸. 사슬 구성원의 열린 결정도 함께 낸다(행의 결정 수가 구성원 합이다).

    agents: 살아 있는 세션 목록(`console.peek_agents(PANEL_AGENTS_AGE)` 의 캐시 값, 비었으면 `_agents_or_none`, None 은 조회 실패) — 작성칸 위 「대화 면에서
    보내기」 줄의 산 표시(`_panel_composer`, 이슈 #2245)가 쓴다."""
    import datetime as dt

    import flow
    import issues
    import tracker
    shown_now = now or dt.datetime.now()
    try:
        conn = tracker.connect()
        try:
            # now 는 그대로 넘긴다 — 시각을 준 호출은 세션 목록 10초 캐시를 건너뛴다(시험 전용, `sessionlist._assembled`)
            # exc: 닫힌 사슬 접기 예외 구성원이면 그 이슈 자신의 행(이슈 #2417 판단 13) — 목록의 예외 행을 눌렀을 때
            row = flow.one(conn, iid, now=now, exc=True, **_viewer())
            issue = tracker.get(conn, row["iid"]) if row else None
            tl = _recent_events(conn, token, row["iid"]) if row else ""
            decs = _panel_decisions(conn, token, row) if row else ""
            sessions = tracker.sessions_for(conn, row["iid"]) if row else []
            mslot = _panel_band(conn, token, row, now) if row else ""
            reps, rcount = tracker.recent_reports(conn, row["iid"]) if row else ([], 0)
            repo = issues.repo_facts(conn, issue)[0] if issue else None
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 패널 하나만 접는다(목록은 산다)
        return 200, _panel_fail(iid, "상세를 만들 수 없다", str(e) or e.__class__.__name__)
    if row is None or issue is None:
        return 404, _panel_fail(iid, "없는 이슈", f"#{iid} 를 찾지 못했다 — 지워졌거나 번호가 틀렸다")
    rid = row["iid"]
    hot = " hot" if row["bucket"] == "me" else ""
    head = (f'<div class="wf-dh"><span class="id">#{rid}</span>'
            f'{_pill(row["bucket"], dict((b, n) for b, n, _m in flow.BUCKETS)[row["bucket"]])}'
            f'<a class="wf-talk" href="{ui.esc(ui.addr(_talk(row)))}" title="{PANEL_TALK_TIP}">{ui.icon("forum")} {PANEL_TALK}</a>'
            f'<a class="wf-full" href="{ui.base()}/issues/{rid}{_info_mark()}">전체 화면</a></div>'
            f'<h2 class="wf-dt"><a href="{ui.base()}/issues/{rid}">{ui.esc(row["title"])}</a></h2>')
    # 행 메뉴(⋯) — 목록 행의 ⋯ 이 보이지 않게 되어(#2280 꼴, 판 4) 같은 메뉴를 패널 행 동작 옆에 단다(기능을 잃지 않는 덧붙임)
    menu = (issues._row_menu(row["issue"], token, "/issues", round_bg=row.get("next_bg"),
                             shortcuts=row.get("shortcuts"), turn=row.get("turn"))
            if row.get("issue") else "")
    stage = (f'<div class="wf-stage{hot}" data-nav-item>'
             f'<span class="wf-what">{ui.link_refs(ui.esc(row["status"]), (row.get("turn") or {}).get("ids") or ())}</span>'
             f'{action(row, token=token, compact=False)}{menu}</div>')
    # 칩 줄과 바로가기 셋은 한 줄에 서되 영역은 따로다 — 칩 줄은 「설정 요약」 길잡이, 바로가기는 제 이름의 묶음(리뷰 반영)
    # 리포트 덩이(이슈 #2344 판 2, 판단 19·20, r1 점검 문항 9) — 상태 글 아래, 만든 순 가벼운 판과 같은 그리는 함수
    import made_view
    rblock = made_view.reports_block(rid, reps, rcount, issue["state"], issue.get("end_kind") or "",
                                     shown_now.strftime("%Y-%m-%d"))
    chips = issues._chip_row(issue, href=f"/issues/{rid}#iset", word=(row["turn"] or {}).get("word") or row.get("ended_word"),
                             repo=repo, repo_href=f"/issues/{rid}#irepo")
    body = (head + f'<div class="wf-chipline">{chips}{shortcut_icons(row)}</div>' + big_cells(row, now=shown_now) + mslot + stage + rblock
            + fu_block(row) + decs
            + (f'<h3 class="wf-sub">최근 기록</h3>{tl}' if tl else "")
            + _panel_composer(token, rid, sessions, agents))
    return 200, f'<div class="wf-panel" data-panel="{rid}">{body}</div>'


def _sess_line(row):
    """「세션 n번 띄움 · 나: …」(판단 8·9) — n 은 그 이슈의 `issue_session` 행 수, 「나: …」는 마지막 보낸 글(사람 글, 이스케이프)."""
    mine = (row.get("mine") or "").strip()
    return f"세션 {int(row.get('sess_n') or 0):,}번 띄움" + (f" · 나: {mine}" if mine else "")


def fu_block(row):
    """패널의 후속 덩이(이슈 #2417 판단 36·8) — 리포트 덩이 바로 뒤. 최근 끝남 행에 후속이 있거나 「인계」로 닫혔는데 못 찾았으면
    「후속 n」 머리 + 후속마다 그 이슈 링크(번호 · 낱말 색 · 제목) + 「세션 n번 띄움 · 나: …」. 그 밖 이슈 행은 덩이 없이 그 한 줄.
    이슈 없는 행은 빈 글."""
    if row.get("free") or row.get("iid") is None:
        return ""
    note = ui.esc(_sess_line(row))
    if not _has_fu(row):
        return f'<p class="pk-note wf-sess">{note}</p>'
    fups = row.get("fups") or []
    lines = "".join(
        f'<a class="pk-line" href="{ui.esc(ui.url("/issues/%d" % int(f["id"])))}"><span class="pk-lt">'
        f'<b>#{int(f["id"])}</b> <span class="nw-k st-{ui.esc(f["tone"])}">{ui.esc(f["word"])}</span>'
        f' · {ui.esc(f.get("title") or "")}</span></a>' for f in fups)
    if not fups:
        lines = f'<p class="pk-note">{ui.esc(FU_MISSING)}</p>'
    return (f'<div class="pk-rb wf-fub"><h3 class="pk-sh">후속 <span class="pk-c">{len(fups)}</span></h3>{lines}'
            f'<p class="pk-note">{note}</p></div>')


def _panel_decisions(conn, token, row):
    """패널의 열린 결정 자리(#2280 판단 42·64, 이슈 #2344 판 4) — 지금 화면과 같은 공유 결정 판(`decision_panel.render`).
    사슬 구성원마다 열린 결정이 있는 이슈 하나에 판 하나(`.wf-dec[data-dp-root]` — 폼 · 판 줄 · 주 단추 `[data-dp-go]`).
    결정 판의 보내기 단위(`/issues/<id>/decisions/answers`)가 이슈 하나라 구성원 이슈를 한 폼에 섞지 않는다 — 한 이슈의 결정 여럿은 한 판에
    결정마다 덩이다(판단 82). 판은 패널이 원본이라 `web/decpanel.js` 가 `[data-dp-root]` 를 뿌리로 받아 보낸다(10초 유예,
    판단 83). 답의 복귀는 `back=flow`. 밀어 둔 결정도 싣는다 — 모두 밀어 둔 것이면 판 머리에 그 표지와 「되올리기」 줄."""
    import decision_panel
    import flow
    live = _live(row)
    out = ""
    for m in sorted(_member_ids(conn, row["iid"])):
        d = _dec_data(conn, m, live)
        if d is None:
            continue
        lines = decision_panel.lines(token, m, d["rows"], deferred=d["deferred"], back=flow.BACK, issue_link=False)
        out += (f'<section class="wf-dec" data-dp-root data-ask-iid="{int(m)}" aria-label="열린 결정">' + _board(token, d)
                + f'<div class="wf-dl">{lines}</div><div class="wf-dgo">{decision_panel.go(m, d["rows"])}</div></section>')
    return out


def _live(row):
    """흐름 행 세션이 산 갈래인가 — 결정 판의 세션 낱말(`decision_panel.session_word`) 재료."""
    import now_list
    return (row.get("session") or {}).get("group") in now_list.LIVE_GROUPS


def _dec_data(conn, iid, live):
    """이슈 하나의 열린 결정 판 재료 `{"issue", "rows", "prior", "live", "wait_tag", "deferred"}` — 열린 결정이 없으면 None.
    패널의 결정 자리(`_panel_decisions`)와 폰 시트(`_attach_boards`)가 같이 쓴다. 밀어 둔 결정도 싣는다 — 모두 밀어 둔
    것이면 `deferred`(판 머리 표지)."""
    import decision_panel
    import tracker
    rows = tracker.decisions(conn, iid, state="open")
    issue = tracker.get(conn, iid) if rows else None
    if issue is None:
        return None
    return {"issue": issue, "rows": rows, "live": live,
            "prior": {int(r["id"]): decision_panel.prior_lines(conn, r) for r in rows},
            "wait_tag": tracker.WAIT_DECISION_TAG in [t for t in (issue.get("tags") or "").split(",") if t],
            "deferred": all(r["deferred_at"] for r in rows)}


def _board(token, d):
    """공유 결정 판 폼(`decision_panel.render`, 복귀 `back=flow`) — `_dec_data` 재료로."""
    import decision_panel
    import flow
    return decision_panel.render(token, d["issue"], d["rows"], prior=d["prior"], live=d["live"], wait_tag=d["wait_tag"],
                                 deferred=d["deferred"], back=flow.BACK)


def _attach_boards(conn, rows):
    """폰 길게 누름 시트의 결정 판 재료(#2280 판단 41)를 행에 단다 — 사슬 구성원 가운데 열린 결정이 있는 가장 늦은 이슈
    (`flow.rows` 의 「답하기」 `dec_iid` 와 같은 규칙) 하나의 판을 `row["board"]` 로. 행 하나에 판 하나다 — 시트의 주 단추는
    하나이고 결정 판의 보내기 단위가 이슈 하나다. 사슬 구성원 여럿이 결정을 품으면 나머지는 데스크톱 패널·이슈 상세에서 답한다.
    이슈 없는 행은 건너뛴다."""
    import tracker
    counts = tracker.open_decision_counts(conn)
    for r in rows:
        if r["free"]:
            continue
        dec = max((i for i in {r["iid"], *(r.get("member_ids") or ())} if counts.get(i, 0) > 0), default=None)
        if dec is not None:
            r["board"] = _dec_data(conn, dec, _live(r))
    return rows


def _panel_band(conn, token, row, now):
    """큰 아홉 칸 아래 머지 진행 띠(이슈 #1328 결정 3·17) — 상세 머리와 같은 그리는 함수, 단추는 없다(행 동작이 이미
    「로그」·「재시도」다). 띠는 아홉 칸의 머지 요청을 낸 이슈(사슬이면 그 구성원)의 것이다."""
    import merge_band
    import tracker
    req = row.get("req") or {}
    mr = tracker.merge_req(conn, req["id"]) if req.get("id") else None
    iid = mr["issue_id"] if mr else row["iid"]
    return merge_band.issue_slot(conn, iid, place="panel", token=token, now=now)


def shortcut_icons(row):
    """상세 패널 칩 줄 끝의 브랜치 바로가기(이슈 #1119, spec 1113 §4.7) — 아이콘만 유령 단추(§4.5 규칙 1). 이름은
    `aria-label`, 툴팁도 같은 이름이다(아이콘은 `ui.icon` 이 스크린리더에서 숨긴다). 묶음이 비면 빈 글."""
    import links
    out = "".join(f'<a class="btn sm ghost icon" href="{ui.addr(ui.esc(href))}"{links.new_tab(label)}'
                  f' aria-label="{ui.esc(label)}"{ui.tip(label)}>{ui.icon(ic)}</a>'
                  for label, href, ic in row.get("shortcuts") or ())
    return f'<span class="wf-sc" role="group" aria-label="바로가기">{out}</span>' if out else ""


def _member_ids(conn, iid):
    import tracker
    idx = tracker.chain_index(conn)
    root = idx.get(iid, (iid,))[0]
    return [i for i, v in idx.items() if v[0] == root] or [iid]


def _panel_fail(iid, title, detail):
    return (f'<div class="wf-panel" data-panel="{int(iid)}">'
            + ui.alert(title, detail, "목록은 그대로다 — 전체 화면에서 다시 본다")
            + f'<p class="meta"><a href="{ui.base()}/issues/{int(iid)}{_info_mark()}">전체 화면</a></p></div>')


# ── 머지 큐 띠(태스크 8) ─────────────────────────────────────────────────────

def strip(token, *, auto, halts=(), counts=(0, 0, 0), pushes=()):
    """머지 큐 띠 — `merge_queue.render_strip` 이 재료를 넘긴다. 뿌리 `.wf-strip[data-slot=merge-strip]` 하나.

    halts: [(저장소 이름, 사유)], counts: (승인 대기, 등록 자동 차례, 진행), pushes: [(키, 이름, 대기 커밋 수|None,
    사유, 콘솔이 직접 미는가)]. 토글은 `back=flow` 로 흐름에 돌아오고, 「지금 push」는 머지 큐의 확인 단계로 간다."""
    import flow
    out = [f'<a class="wf-halt" href="{ui.base()}/merge"{ui.tip(why)}>{ui.icon("warning")} {ui.esc(lab)} 큐 정지 — '
           '아무것도 안 민다</a>' for lab, why in halts]
    to = "0" if auto else "1"
    out.append(f'<span class="wf-sg"><span class="wf-lab">{ui.icon("account_tree")} 머지 큐</span>'
               + ui.pill("ok" if auto else "warn", "자동 처리 켜짐" if auto else "승인 대기")
               + f'<form class="wf-af" action="{ui.base()}/merge/auto" method="post">'
               + ui.hidden("token", token) + ui.hidden("to", to) + ui.hidden("back", flow.BACK)
               + '<button type="submit" class="btn ghost sm"'
               + ui.tip("등록이 곧 승인이던 것을 사람 승인으로 바꾼다" if auto else "등록되면 큐가 순서대로 민다")
               + f'>{"승인 대기로" if auto else "자동 처리로"}</button></form></span>')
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
