"""flow_view — 작업 흐름의 그림(이슈 #1082, spec 1055 §3.3 「고리 계열」 9·§5.4 태스크 4).

`flow.rows` 가 낸 행 dict 를 HTML 로만 옮긴다 — 판정은 여기서 다시 하지 않는다. 글은 모두 `ui.esc`.

- `ring(row)` — 20px 고리 시계. 안 원판 다섯 조각(r 6.7)이 세션 진행, 바깥 네 호(r 8.9)가 머지 진행, 가운데
  원이 표식(! 내 차례, ✓ 머지됨, ✕ 실패). 조각과 호마다 `<title>`(단계 · 상태)이 툴팁이다.
- `cells(row)` — 압축 1 의 12×8px 아홉 칸(세션 다섯, 틈 하나, 머지 넷). 평소 숨고 행(`.wf-row`)에 올려 놓거나
  포커스하거나 고른 행(`.sel`)에서만 펼친다(결정 D8 9 고리와 포커스 펼침).
- `mark(row)` — 둘을 한 자리에.
- `render_list(rows, *, token, ttyd_base)` — 묶음 넷과 행(`.wf-row[data-nav-item]`, 행 동작 하나에 `data-nav-main`,
  `.` 행 메뉴는 `issues._row_menu`). 행 동작 폼은 `back=flow` 를 싣는다(`flow.back_loc`). 묶음마다 카드 하나이고
  머리(색 점, 이름, 개수 알약)는 카드 위에 선다 — 세션 목록과 같은 꼴(이슈 #1116, spec 1113 §4.3).
- 단추 꼴(spec 1113 §4.5) — 내 차례 행만 아이콘+글 채운 단추, 나머지 구획과 이슈 없는 행은 아이콘만 유령 단추
  (`aria-label` 이 이름, 툴팁이 누르면 일어나는 일). 한 번뿐인 머리 동작(접기, 지금 push, 머지 큐, 전체 화면)은
  글만 쓴다.
- `view_chips(active)` — 차례별, 상태별, 사슬 보기 칩(이슈 화면 세 보기 본문 맨 위 — 사슬은 이슈 #1956, `chain_view`).
  `render_page` — 맨 `/issues` 쪽.

상태 기호는 SVG 선과 CSS 로 그린다. 아이콘 글꼴은 97개만 담은 subset 이라 새 이름을 쓰면 글자가 그대로
드러난다(`docs/icons.md`). 칸 상태 키는 `flow` 모듈 머리의 표와 같고, class 는 `wf-s-<키>` 다. CSS 는
`web/shell.css` 「작업 흐름 단계 표시」 절."""
import json
import math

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
            "f": "M8.9 8.9L11.1 11.1M11.1 8.9L8.9 11.1"}
CENTER_WORD = {"w": "내 차례", "ok": "머지됨", "f": "머지 실패"}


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
    if row.get("center"):
        parts.append(CENTER_WORD[row["center"]])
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
    ctr = row.get("center") or ""
    if ctr in CENTER_D:
        out.append(f'<g class="wf-ctr wf-s-{ctr}"><circle cx="10" cy="10" r="3.2"/>'
                   f'<path d="{CENTER_D[ctr]}"/><title>{CENTER_WORD[ctr]}</title></g>')
    out.append("</svg>")
    return "".join(out)


def cells(row):
    """압축 1 의 아홉 칸 — 세션 다섯, 틈, 머지 넷. 이슈 없는 세션은 단계 모름 띠 하나, 머지 축이 없으면 「—」 칸."""
    out = ['<span class="wf-cells" aria-hidden="true">']
    if row.get("free"):
        out.append('<i class="wf-cx wf-band wf-s-g" title="단계 모름 · 이슈도 원장도 없는 세션"></i>')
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
# 한 화면 세 보기(spec 1113 §4.6, D4 · 이슈 #1956 D1) — 차례별은 다음에 누가 움직이나로, 상태별은 저장된 이슈 상태로,
# 사슬은 열린 사슬의 사슬 상태 갈래로 묶는다. 세션·머지 큐는 칩에 두지 않는다 — 데스크톱은 레일과 subnav, 폰은 서랍에 있다
VIEWS = (("/issues", "차례별"), (LIST_HREF, "상태별"), (CHAINS_HREF, "사슬"))
# 구획 색 — 머리 점과 개수 알약이 같이 쓴다(spec 1113 §4.3). 내 차례 호박, 진행 중 강조색, 최근 끝남 초록, 대기 회색.
# 머리 아이콘은 없다(§4.5 규칙 4 — 같은 아이콘이 행 동작과 뜻을 다퉜다)
_BUCKET_TONE = {"me": "warn", "run": "acc", "done": "ok", "wait": "idle"}
TERMINAL_TIP = "터미널에서 이 세션에 붙는다. 창을 열어 두는 동안 자동 정리가 이 세션을 건너뛴다"
_FOLD_IDS = 5                            # 접이 손잡이에 미리 보여 줄 번호 수
EMPTY = "열린 이슈도 도는 세션도 닫힌 이슈도 없다"


def view_chips(active):
    """보기 칩 셋(차례별, 상태별, 사슬) — 이슈 화면 세 보기의 본문 맨 위(spec 1113 §4.6, 이슈 #1956). `active` 는 `VIEWS` 의 주소다.
    칩 줄(`.chips`)이라 키 층의 ← → 가 칩 사이를 걷는다. `data-tabs` 는 본문 포커스의 ← → 를 앞·뒤 보기로 보낸다(#1179)."""
    out = "".join(f'<a class="chip{" on" if p == active else ""}" href="{ui.addr(p)}"'
                  + (' aria-current="page"' if p == active else "") + f'>{ui.esc(n)}</a>'
                  for p, n in VIEWS)
    return f'<div class="chips wf-views" data-tabs role="navigation" aria-label="보기">{out}</div>'


def _pill(b, text):
    """구획 색 알약 — `ui.pill` 은 ok·warn·bad·idle 넷뿐이라 진행 중의 강조색(`acc`)을 못 낸다."""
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


def action(row, *, token="", ttyd_base="", compact=True):
    """행 동작 하나(spec §5.4 판단 2) — `data-nav-main` 을 단 링크나 폼 단추 하나. 행의 Enter 가 이것을 누른다.
    compact: 목록 행(구획 규칙대로 아이콘만일 수 있다). 상세 패널은 False 로 늘 아이콘+글이다.

    답하기는 상세의 결정 카드(`#idec`)로 간다. 1180px 이상의 상세 패널이 서면(태스크 7) `flow.js` 가 이 링크를
    가로채 패널의 결정 행에 포커스를 준다 — 숫자 키가 거기서 답한다. 좁은 화면과 패널 전에는 상세가 그 자리다.
    질문 카드·권한 창 행의 「답하기」(reply)는 터미널에 붙는다 — 결정 답하기(`call_split`)와 아이콘(`terminal`)으로 갈린다."""
    import issues
    a = row["action"]
    k, iid, bg = a["kind"], a["iid"], a.get("bg") or ""
    kw = {"compact": compact}
    if k == "answer":
        # 열린 결정이 사슬의 다른 구성원에 있으면 그 이슈의 결정 카드로(`dec_iid`)
        return _link(row, f'/issues/{a.get("dec_iid") or iid}#idec', a["label"], "call_split", "열린 결정에 답한다",
                     **kw)
    if k in ("terminal", "reply"):
        href = issues.resume_href(ttyd_base, bg)
        if href:
            tip = TERMINAL_TIP if k == "terminal" else "터미널에서 이 세션에 붙어 물음에 답한다. 창을 열어 두는 동안 자동 정리가 이 세션을 건너뛴다"
            return _link(row, href, a["label"], "terminal", tip, blank=True, **kw)
        # 터미널 주소가 없으면(설정 없음) 붙을 길이 없다 — 그 세션을 보는 화면을 연다
        href = f"/issues/{iid}" if iid is not None else f"/sessions?s={bg[:8]}"
        return _link(row, href, "열기", "open_in_new", "웹 터미널 주소가 설정돼 있지 않다 — 세션을 보는 화면을 연다",
                     **kw)
    if k == "relaunch":
        return _post(row, "/sessions/launch", token, a["label"], "play_circle",
                     "끊긴 회차의 다음 회차를 띄운다 — 세션 목록의 「띄우기」와 같다",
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


def row_html(row, *, token="", ttyd_base=""):
    """행 하나 — `.wf-row[data-nav-item][data-key]`. 제목 줄(번호와 제목은 상세 링크), 단계 표시와 상태 글과
    비용·걸린 시간(폰은 숨김), 오른쪽에 행 동작 하나와 `.` 행 메뉴."""
    import issues
    title = row["title"]
    if row["free"]:
        head = f'<span class="free">이슈 없음</span>{ui.esc(title)}'
    else:
        head = (f'<a href="{ui.base()}/issues/{row["iid"]}"><span class="id">#{row["iid"]}</span>'
                f'{ui.esc(title)}</a>')
    hot = row["bucket"] == "me"
    st = f'<span class="wf-st{" hot" if hot else ""}" title="{ui.esc(row["status"])}">{ui.esc(row["status"])}</span>'
    # 흐름 전용 인자(이슈 #1117·#1119) — 회차 끝 행에만 「다음 회차 띄우기」, 브랜치가 있는 행엔 바로가기 묶음(§4.7).
    # 상태별 보기(`?view=list`)의 행 메뉴는 이 인자를 안 받는다(f3)
    menu = (issues._row_menu(row["issue"], token, "/issues", round_bg=row.get("next_bg"),
                             shortcuts=row.get("shortcuts"))
            if row.get("issue") else "")
    # 끝난 행(최근 끝남이고 산 세션이 없다)은 초록 고리를 회색으로 내린다(이슈 #1139 마크 6) — 끝난 일의 초록이
    # 내 차례의 호박·진행 중의 파랑보다 먼저 눈에 걸렸다. 산 세션이 붙은 회차 끝 행은 아직 움직일 수 있어 그대로 둔다
    done = row["bucket"] == "done" and not (row.get("session") or {}).get("live")
    return (f'<div class="wf-row{" done" if done else ""}" data-nav-item data-key="{ui.esc(row["key"])}">'
            f'<div class="wf-t" title="{ui.esc(title)}">{head}</div>'
            f'<div class="wf-m">{mark(row)}{st}{_cost(row)}</div>'
            f'<div class="wf-a">{action(row, token=token, ttyd_base=ttyd_base)}{menu}</div></div>')


def _fold(rows, keep, label, *, token, ttyd_base):
    """접이 — 손잡이(summary)도 키 층 항목이라 j/k 가 닿고 Enter·Space 가 연다. 편 상태는 제출 뒤에도
    `data-keep` 으로 되살아난다(`scroll_keep.js`)."""
    if not rows:
        return ""
    ids = [f'#{r["iid"]}' if r["iid"] is not None else r["key"] for r in rows]
    more = " · ".join(ids[:_FOLD_IDS]) + (" …" if len(ids) > _FOLD_IDS else "")
    return (f'<details class="fold-inline wf-fold" data-keep="{keep}">'
            f'<summary data-nav-item data-key="fold-{keep}" tabindex="0">{ui.esc(label)}'
            f'<span class="ids"> — {ui.esc(more)}</span></summary>'
            + "".join(row_html(r, token=token, ttyd_base=ttyd_base) for r in rows) + "</details>")


def render_list(rows, *, token="", ttyd_base="", notes="", sub=""):
    """작업 흐름 목록 — 묶음 넷(빈 묶음은 안 그림, 설명은 묶음 머리의 툴팁). 묶음마다 머리(`h2.wf-g`) 아래 카드
    (`.wf-bl`) 하나에 행이 든다. 내 차례의 오래 끊긴 다시 띄우기(`sessionlist.OLD_RELAUNCH_MIN` 넘김)와 대기의
    `issues.WAIT_FOLD_AFTER` 뒤는 접는다. 최근 끝남은 위층 「회차 끝」이 있으면 층 머리 둘(`flow.LAYERS`)로 가르고,
    닫힘이 `flow.DONE_CAP` 개를 넘으면 끝에 「최근 처리에서 더 보기」를 단다. 조각 갱신(태스크 8)이
    이 함수의 출력을 통째로 바꿔 낀다. notes: 목록 머리 아래 알림 html(세션 목록의 낡음·조회 알림 — 조각이 함께
    갈아 끼우게 뿌리 안에 둔다). sub: 쪽 부제 글(묶음 수) — 조각을 받은 flow.js 가 `data-sub` 로 부제를 고친다."""
    import flow
    import issues
    import sessionlist as sl
    out = []
    for b, name, mean in flow.BUCKETS:
        mine = [r for r in rows if r["bucket"] == b]
        if not mine:
            continue
        kw = {"token": token, "ttyd_base": ttyd_base}
        if b == "me":
            old = [r for r in mine if r.get("old_relaunch")]
            body = "".join(row_html(r, **kw) for r in mine if not r.get("old_relaunch"))
            body += _fold(old, "wf-old", f"오래 끊긴 회차 {len(old)}건({sl.OLD_RELAUNCH_MIN // 1440}일 넘게)", **kw)
        elif b == "wait" and len(mine) > issues.WAIT_FOLD_AFTER:
            n = issues.WAIT_FOLD_AFTER
            body = "".join(row_html(r, **kw) for r in mine[:n])
            body += _fold(mine[n:], "wf-wait", f"나머지 {len(mine) - n}건", **kw)
        elif b == "done" and any(r.get("layer") == "round" for r in mine):
            # 두 층(이슈 #1117, spec 1113 §4.4) — 한 카드 안에 층 머리를 둔다. 위층이 비면 머리 없이 판 1 모양 그대로
            body = ""
            for lay, lname, lmean in flow.LAYERS:
                part = [r for r in mine if r.get("layer") == lay]
                if part:
                    body += (f'<div class="wf-layer">{ui.esc(lname)} <span>· {ui.esc(lmean)}</span></div>'
                             + "".join(row_html(r, **kw) for r in part))
        else:
            body = "".join(row_html(r, **kw) for r in mine)
        more = ""
        if b == "done" and max((r.get("closed_more") or 0 for r in mine), default=0):
            more = (f'<a class="wf-more" href="{ui.addr(flow.DONE_MORE_HREF)}"'
                    + ui.tip(f"최근 끝남은 늦게 닫힌 {flow.DONE_CAP}개만 싣는다 — 그 앞은 최근 처리 화면에")
                    + '>최근 처리에서 더 보기</a>')
        out.append(f'<section class="wf-b" id="wf-g-{b}" aria-label="{ui.esc(name)}">'
                   f'<h2 class="wf-g" title="{ui.esc(mean)}"><i class="wf-dot {b}" aria-hidden="true"></i>'
                   f'{ui.esc(name)} {_pill(b, str(len(mine)))}</h2><div class="wf-bl">{body}</div>{more}</section>')
    # 「이슈 목록」 링크는 없앴다 — 머리의 상태별 칩이 같은 곳으로 간다(spec 1113 §4.6)
    head = '<div class="wf-lhead"><span class="wf-legend">원판 세션 · 고리 머지 · 칸에 대면 단계 이름</span></div>'
    dsub = f' data-sub="{ui.esc(sub)}"' if sub else ""
    return (f'<div class="wf-list lite" data-pane="list" aria-label="작업 목록"{dsub}>{head}{notes}'
            + ("".join(out) if out else ui.empty(EMPTY)) + "</div>")


def subtitle(rows):
    import flow
    n = {b: sum(1 for r in rows if r["bucket"] == b) for b, _l, _m in flow.BUCKETS}
    return f'내 차례 {n["me"]} · 진행 중 {n["run"]} · 최근 끝남 {n["done"]} · 대기 {n["wait"]}'


def _viewer():
    """조립 함수에 넘길 인자 — 팀 모드의 로그인한 사람만 `viewer` 로 싣는다(「내 차례」가 남의 몫을 뺀다).
    개인 모드는 빈 인자라 조립 함수를 지금과 똑같이 부른다."""
    import auth
    who = auth.acting_user()
    return {} if who is None else {"viewer": who}


def _build(now):
    import flow
    import tracker
    conn = tracker.connect()
    try:
        return flow.build(conn, now=now, **_viewer())
    finally:
        conn.close()


def render_list_fragment(token, *, ttyd_base="", now=None):
    """`GET /issues/flow` — 30초 재조회 조각(`web/flow.js`). 뿌리는 목록(`[data-pane=list]`) 하나다. 실패는 조각 모양의
    경고 상자 하나 — flow.js 는 뿌리가 목록이 아니면 갈아 끼우지 않고 「새로 받지 못했다」만 알린다(세션 목록
    `sessionlist.render_list_fragment` 와 같은 관용)."""
    try:
        rows, notes, stale = _build(now)
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("차례별 보기를 새로 받지 못했다", str(e) or e.__class__.__name__)
    return render_list(rows, token=token, ttyd_base=ttyd_base,
                       notes="".join(ui.alert(*x) for x in notes) + stale, sub=subtitle(rows))



# ── 쪽(태스크 6) ────────────────────────────────────────────────────────────

# 자리 둘. 머지 큐 띠(태스크 8 `GET /merge/strip`)는 칩 아래의 비동기 조각(`ui.frag` — push 대기 수가 `git fetch` 를
# 부를 수 있어 쪽 응답을 붙들지 않는다), 상세 패널(태스크 7 `GET /issues/<id>/panel`)은 목록 오른쪽 `[data-pane=detail]`
# 이다. 패널은 숨은 채로 서고, 1180px 이상에서 `web/flow.js` 가 고른 행의 조각을 끼우며 `.wf-cols` 를 두 단(시안
# 55:45)으로 연다(`data-two`). 더 좁으면 패널은 계속 숨고 행 Enter 가 상세로 간다.
def strip_slot():
    """머지 큐 띠 자리 — 조각 주소가 경로 접두를 품으므로 부를 때 만든다."""
    return ui.frag("/merge/strip", "머지 큐", "account_tree")


DETAIL_SLOT = '<aside class="wf-detail" data-pane="detail" aria-label="선택한 이슈" hidden></aside>'


def _sink_band():
    """알림 경고 띠(이슈 #1108) — 맨 `/issues` 가 이 쪽이라 옛 목록과 같은 띠를 여기서도 싣는다.
    `sink_health` 는 안 터지지만 연결은 터질 수 있다 — 띠만 접는다."""
    import notify
    import tracker
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001
        return ""
    try:
        return ui.sink_banner(notify.sink_health(conn))
    finally:
        conn.close()


def render_page(token, *, ttyd_base="", now=None):
    """`GET /issues`(쿼리 없음) — 작업 흐름 쪽. 보기 칩, (머지 큐 띠 자리), 알림, 목록, (상세 패널 자리).
    쿼리가 하나라도 있으면 `console` 이 옛 목록(`issues.render_issues_page`)을 그린다. meta 새로고침은 없다 —
    갱신은 조각(태스크 8)이 맡는다."""
    band = _sink_band()
    try:
        rows, notes, stale = _build(now)
    except Exception as e:  # noqa: BLE001 — 행을 못 만들면 화면 전체 대신 경고 하나(세션 목록과 같은 관용)
        return ui.page(TITLE, band + view_chips("/issues")
                       + ui.alert("차례별 보기를 만들 수 없다", str(e) or e.__class__.__name__,
                                  "상태별 보기는 그대로 열린다")
                       + f'<p class="meta"><a href="{ui.addr(LIST_HREF)}">상태별 보기</a></p>', active="/issues")
    sub = subtitle(rows)
    import fieldstart   # 「기술지원 시작」 단추(이슈 #2022) — fieldstart 가 issues 를 싣는다, 쪽 그릴 때만
    body = (band + view_chips("/issues") + fieldstart.head_link() + strip_slot()
            + '<div class="wf-cols">'
            + render_list(rows, token=token, ttyd_base=ttyd_base,
                          notes="".join(ui.alert(*x) for x in notes) + stale, sub=sub)
            + DETAIL_SLOT + "</div>"
            + f"<script>{ui.FLOW_JS}</script><script>{ui.DECIDE_JS}</script>"
            # 패널의 머지 진행 띠(이슈 #1328) — 패널은 innerHTML 로 끼니 받는 스크립트를 쪽에 미리 싣는다
            + f"<script>{ui.MERGE_BAND_JS}</script>")
    return ui.page(TITLE, body, active="/issues", subtitle=sub)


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
    """짧은 작성칸 — 상세의 「댓글·결정 기록」 탭과 같은 `/issues/<id>/log`, 복귀는 흐름(`back=flow`)."""
    import flow
    return (f'<form class="wf-plog" action="{ui.base()}/issues/{iid}/log" method="post">'
            + ui.hidden("token", token) + ui.hidden("back", flow.BACK)
            + '<textarea name="text" rows="2" placeholder="댓글·결정 — 여러 줄 가능" aria-label="댓글·결정"'
              ' autocomplete="off"></textarea>'
            + '<div class="wf-plogb"><span class="meta">발사되는 세션의 프롬프트에 처리 지침으로 실린다 · '
              '<kbd>Ctrl</kbd>+<kbd>Enter</kbd></span>'
            + f'<button type="submit" class="btn sm">{ui.icon("send")} 기록</button></div></form>')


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

    def log_item(e):
        return issues._log_item(token, iid, "/issues", detail, e, 0)

    def dec_log(lid):
        e = logs.get(lid)
        return issues._log_body(e, detail) if e is not None else ""
    return timeline.render(token, iid, evs, log_item=log_item, dec_log=dec_log, keep=(("back", flow.BACK),))


def render_panel(token, iid, *, ttyd_base="", agents=None, now=None):
    """`GET /issues/<id>/panel` — 1180px 이상에서 목록 오른쪽 `[data-pane=detail]` 에 끼는 조각(`web/flow.js`).
    (상태 코드, html). 뿌리는 `.wf-panel[data-panel=<표시 행 id>]` 하나, 실패는 같은 꼴의 경고 상자다.

    머리(번호, 전체 화면), 제목, 칩 줄(상세 `#iset` 으로), 큰 아홉 칸, 상태 글과 행 동작, 열린 결정(`issues.decision_card` —
    숫자·d·u 키가 그대로 먹는다, 답하면 `back=flow` 로 `/issues` 에 돌아와 같은 행에 포커스), 최근 기록 다섯, 짧은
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
            row = flow.one(conn, iid, now=now, **_viewer())
            issue = tracker.get(conn, row["iid"]) if row else None
            tl = _recent_events(conn, token, row["iid"]) if row else ""
            dec_ids = sorted(_member_ids(conn, row["iid"])) if row else []
            sessions = tracker.sessions_for(conn, row["iid"]) if row else []
            mslot = _panel_band(conn, token, row, now) if row else ""
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 패널 하나만 접는다(목록은 산다)
        return 200, _panel_fail(iid, "상세를 만들 수 없다", str(e) or e.__class__.__name__)
    if row is None or issue is None:
        return 404, _panel_fail(iid, "없는 이슈", f"#{iid} 를 찾지 못했다 — 지워졌거나 번호가 틀렸다")
    rid = row["iid"]
    # 패널 안 결정 카드는 `#idec` 을 안 단다 — 사슬 구성원마다 카드가 여럿일 수 있고, 행의 「답하기」는 flow.js 가
    # 패널의 첫 결정 행으로 받는다
    decs = "".join(issues.decision_card(token, m, "/issues", keep=(("back", flow.BACK),), data_key=row["key"],
                                        anchor=False)
                   for m in dec_ids)
    hot = " hot" if row["bucket"] == "me" else ""
    head = (f'<div class="wf-dh"><span class="id">#{rid}</span>'
            f'{_pill(row["bucket"], dict((b, n) for b, n, _m in flow.BUCKETS)[row["bucket"]])}'
            f'<a class="wf-full" href="{ui.base()}/issues/{rid}">전체 화면</a></div>'
            f'<h2 class="wf-dt"><a href="{ui.base()}/issues/{rid}">{ui.esc(row["title"])}</a></h2>')
    stage = (f'<div class="wf-stage{hot}" data-nav-item>'
             f'<span class="wf-what">{ui.esc(row["status"])}</span>'
             f'{action(row, token=token, ttyd_base=ttyd_base, compact=False)}</div>')
    # 칩 줄과 바로가기 셋은 한 줄에 서되 영역은 따로다 — 칩 줄은 「설정 요약」 길잡이, 바로가기는 제 이름의 묶음(리뷰 반영)
    body = (head + f'<div class="wf-chipline">{issues._chip_row(issue, href=f"/issues/{rid}#iset")}'
            f'{shortcut_icons(row)}</div>' + big_cells(row, now=shown_now) + mslot + stage + decs
            + (f'<h3 class="wf-sub">최근 기록</h3>{tl}' if tl else "")
            + _panel_composer(token, rid, sessions, agents))
    return 200, f'<div class="wf-panel" data-panel="{rid}">{body}</div>'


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
            + f'<p class="meta"><a href="{ui.base()}/issues/{int(iid)}">전체 화면</a></p></div>')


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
