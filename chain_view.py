"""chain_view — 이슈 화면 셋째 보기 「사슬」(이슈 #1956, 시안 판단 `specs/2026-11-19-chain-list-mockups/decisions.md`).

열린 이슈 사슬 전부를 한 줄씩 세운다. 판정·갈래·순서는 `chain_state.open_chains` 그대로이고, 줄 머리 구성원·사슬 칸·
줄 글은 `chain_cli` 의 `head_item`·`chain_span`·`list_line` 을 함께 부른다 — `watchdog chain`(번호 없이)과 다른 말을 할
길이 없다. 줄마다 `data-line` 에 CLI 줄 글을 그대로 실어 시험이 줄마다 대조한다.

- `render_page(token)` — `GET /issues?view=chains` 쪽. 도구줄과 조각 자리(`ui.frag`)만 그린다(D12 — 첫 글자 빨리).
- `render_fragment()` — `GET /issues/chains` 조각. 캐시·자동 갱신 없음 — 부를 때마다 `open_chains` 를 돈다(캐시가 있으면
  다시 띄운 사슬이 끊김으로 남아 CLI 와 어긋난다). 판정이 실패해도 200 + 실패 상자다(`web/frag.js` 는 200 이 아니면
  자리를 바꾸지 않는다). 루트 원소는 하나다(`frag.js` 는 첫 원소만 끼운다).
- `render_list(chains, at=…)` — 판정 결과를 HTML 로만 옮기는 순수 함수.

묶음은 넷 — 멈춤(끊김·지난 예약·닫을 차례, 이슈 #20018), 결정 기다림, 띄울 차례·대기, 그 밖(`chain_state.KIND_RANK` 0·1·2·나머지).
갈래가 하나뿐인 둘은 줄에 알약을 되풀이하지 않고, 갈래가 섞인 「멈춤」과 「그 밖」은 줄마다 계보 카드와 같은
알약(`issues.chain_pill`)을 단다. CSS 는
`web/shell.css` 「사슬 보기」 절."""
import datetime as _dt
import sqlite3

import chain_cli
import chain_state
import tracker
import ui

CHAINS_HREF = "/issues?view=chains"     # ⋯ 「사슬 보기」(flow_view 의 `CHAINS_HREF` 와 같은 값 — 시험이 잰다)
FRAG_PATH = "/issues/chains"            # 목록 조각
FRAG_TITLE = "열린 사슬"
# (KIND_RANK 값, 묶음 이름, 머리 점·개수 알약 색). 3 은 「그 밖」 — KIND_RANK 에 없는 갈래 전부다.
# 멈춤은 「사람이 손대야 하는 실패」라 bad(--danger) — 계보 카드의 끊김 알약과 같은 색(이슈 #1964 판단 21·22).
BUCKETS = ((0, "멈춤", "bad"), (1, "결정 기다림", "warn"), (2, "띄울 차례·대기", "idle"), (3, "그 밖", "idle"))
REST_RANK = 3
MIXED_RANKS = (0, REST_RANK)            # 갈래가 섞여 줄마다 알약을 다는 묶음
GUIDE = "터미널 watchdog chain 과 같은 판정, 같은 순서다. 줄을 누르면 그 이슈의 관계 칸으로 간다."
FAIL_TITLE = "사슬을 읽지 못했다"
FAIL_WHY = "GET /api/chains 와 같은 함수(chain_state.open_chains)가 실패했다"
TO_FLOW = "작업으로 가기"
_UNSET = chain_state._UNSET


def _rank(item):
    return chain_state.KIND_RANK.get(item["kind"], REST_RANK)


def rows(chains):
    """`open_chains` 결과 → 화면 줄 dict 목록(순서 그대로). 대표 구성원이 없는 사슬은 CLI 처럼 건너뛴다."""
    out = []
    for c in chains:
        line = chain_cli.list_line(c)
        if line is None:
            continue
        it = chain_cli.head_item(c)
        span = chain_cli.chain_span(c)
        out.append({"id": it["id"], "title": it.get("title") or "", "kind": it["kind"], "word": it["word"],
                    "why": it["why"], "when": chain_state.clock_text(it.get("at")), "rank": _rank(it),
                    "span": span, "multi": span != f"#{it['id']}", "line": line})
    return out


def _pill(r):
    import issues                         # 지연 import — issues 는 무겁고, 알약 색 표는 계보 카드와 한 벌이다
    kind, ic = issues.chain_pill(r)
    return ui.pill(kind, r["word"], ic=ic)


def _row(r, *, with_pill):
    """줄 하나 — `a.row.chainrow`(j/k 가 걷는다, `web/keys.js` ROWSEL). 넓은 폭은 「(알약) #번호 제목 까닭(시각) 사슬」 한 줄,
    좁은 폭은 「#번호 제목 / 까닭(시각) · 사슬」 두 줄(CSS 가 가른다 — 좁은 폭 사슬은 까닭 칸 안의 `.cl-sp`)."""
    when = f'<span class="cl-when"> ({ui.esc(r["when"])})</span>' if r["when"] else ""
    span = f'사슬 {ui.esc(r["span"])}' if r["multi"] else ""
    sp = f'<span class="cl-sp"> · {span}</span>' if span else ""
    return (f'<a class="row chainrow" href="{ui.base()}/issues/{r["id"]}#lineage" data-line="{ui.esc(r["line"])}">'
            + (_pill(r) if with_pill else "")
            + f'<span class="cl-id">#{r["id"]}</span>'
            + f'<span class="cl-t"{ui.tip(r["line"])}>{ui.esc(r["title"])}</span>'
            + f'<span class="cl-why">{ui.esc(r["why"])}{when}{sp}</span>'
            + f'<span class="cl-span">{span}</span></a>')


def _at_line(at):
    return (f'<span class="cl-at">{at.strftime("%H:%M")} 기준 · '
            f'<a href="{ui.addr(CHAINS_HREF)}">새로고침</a></span>')


def render_list(chains, *, at, live_unknown=False):
    """판정 결과 → 조각 HTML(루트 `div.cl` 하나). `at` 은 판정을 마친 시각(datetime) — 「HH:MM 기준」.
    빈 상태(I8)는 기준 시각·세션 모름 줄·`EMPTY_LIST`·「작업으로 가기」만 — 요약 줄·안내 줄·묶음 머리는 없다."""
    rs = rows(chains)
    unknown = f'<p class="meta cl-unknown">{ui.esc(chain_state.UNKNOWN_LINE)}</p>' if live_unknown else ""
    if not rs:
        return (f'<div class="cl" aria-label="{FRAG_TITLE}"><p class="cl-sum cl-only-at">{_at_line(at)}</p>{unknown}'
                f'<div class="card cl-empty"><p>{ui.esc(chain_cli.EMPTY_LIST)}</p>'
                f'<a class="btn sm ghost" href="{ui.addr("/issues?t=work")}">{TO_FLOW}</a></div></div>')
    count = {b: sum(1 for r in rs if r["rank"] == b) for b, _n, _t in BUCKETS}
    items = [f'<span class="it">열린 사슬 <span class="n">{len(rs)}</span></span>']
    # 멈춤은 0 이어도 싣는다(「멈춘 것 없음」이 답이다), 나머지 0 묶음은 요약·머리 모두 뺀다(I7)
    items += [f'<span class="it">{ui.esc(name)} <span class="n">{count[b]}</span></span>'
              for b, name, _t in BUCKETS if b == 0 or count[b]]
    out = [f'<p class="cl-sum">{"".join(items)}{_at_line(at)}</p>', f'<p class="meta cl-guide">{GUIDE}</p>', unknown]
    for b, name, tone in BUCKETS:
        mine = [r for r in rs if r["rank"] == b]
        if not mine:
            continue
        mixed = b in MIXED_RANKS
        ic = ui.icon("warning") + " " if b == 0 else ""
        out.append(f'<section class="cl-b" aria-label="{ui.esc(name)}">'
                   f'<h2 class="cl-g"><i class="cl-dot {tone}" aria-hidden="true"></i>{ic}{ui.esc(name)} '
                   f'{ui.pill(tone, str(len(mine)))}</h2>'
                   f'<div class="cl-card{" cl-p" if mixed else ""}">'
                   + "".join(_row(r, with_pill=mixed) for r in mine) + '</div></section>')
    return f'<div class="cl" aria-label="{FRAG_TITLE}">{"".join(out)}</div>'


def _fail(detail):
    return (f'<div class="cl">{ui.alert(FAIL_TITLE, detail, FAIL_WHY)}'
            f'<p class="cl-retry"><a class="btn sm ghost" href="{ui.addr(CHAINS_HREF)}">다시 받기</a></p></div>')


def render_fragment(*, conn=None, live=_UNSET, now=None):
    """`GET /issues/chains` — 조각 HTML. `conn` 을 주면 그 연결로 읽고 닫지 않는다(렌더 확인 스크립트·시험). `live` 를 생략하면
    세션 레지스트리를 한 번 읽는다(`chain_state.open_chains_live` — `open_chains` 와 한 계산이다. 못 읽으면 None, 그때 목록 위에
    `UNKNOWN_LINE`).
    `now` 는 「HH:MM 기준」 시각(콘솔 서버 지역 시각, 판정을 마친 뒤).
    보는 저장소(`ui.shown_scope()`, 이슈 #20179 판 4 작업 4 — 잠시 보기가 이긴다)로 거른다 — 줄 머리(`chain_cli.head_item`, 줄이 가리키는
    이슈)가 그 범위에 드는 사슬만 남는다. 판정과 순서는 그대로다."""
    import repos
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            live, chains = chain_state.open_chains_live(conn, live=live)
            scoped = repos.scope_ids(conn, ui.shown_scope())
            if scoped is not None:
                chains = [c for c in chains if (chain_cli.head_item(c) or {}).get("id") in scoped]
        finally:
            if own:
                conn.close()
    except sqlite3.Error as e:
        return _fail(f"DB 오류: {e}")
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다(실패를 실패로 보인다, ui.alert)
        return _fail(str(e) or e.__class__.__name__)
    return render_list(chains, at=now or _dt.datetime.now(), live_unknown=live is None)


def render_page():
    """`GET /issues?view=chains` — 골격(알림 띠, 도구줄, 조각 자리). 목록은 조각이 채운다. 행 동작이 없는 읽기 전용
    보기라 폼 토큰을 받지 않는다. 다른 거르기 쿼리는 부르는 쪽이 넘기지 않는다(I15 — 판정이 거르기를 모른다). 도구줄에는
    거르기 칸이 없고(이슈 #2344 판단 47 — 들어온 길은 ⋯ 「사슬 보기」), 제목 줄 탭 끝에 「사슬」이 켜진 채 선다(이슈 #20619)."""
    import flow_view
    body = (flow_view._sink_band(team=True) + flow_view.toolbar_js("chains")
            + ui.frag(ui.with_peek(FRAG_PATH), FRAG_TITLE, "subdirectory_arrow_right"))     # 조각이 잠시 보기를 잇는다(이슈 #20179 판 4)
    return ui.page(flow_view.TITLE, body, active="/issues",
                   head_tabs=flow_view.tabs_html({}, flow_view.CHAINS_TAB), head_bar=flow_view.toolbar("chains"),
                   head=flow_view.stage_head(flow_view.CHAINS_TAB))
