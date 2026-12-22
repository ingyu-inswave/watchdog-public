"""repo_panel — 「안 정함」 정리 칸의 고르는 판 조각(이슈 #20179 판 5 작업 3).

정리 칸 행(`data-repo-iid`·`data-repo-pick` — 차례별·만든 순·상태별 세 보기가 같다)을 누르면 `web/repopanel.js` 가 이 조각을 받아
데스크톱은 그 행 아래 판에, 폰은 `esqSheet` 아래 시트에 싣는다. 판 하나가 이슈 하나다 — 이슈 제목, 제안과 까닭, 라디오(저장소들 +
「저장소 없음」), 「이슈 열기」, 「방금 정한 것」 자리(스크립트가 채운다), 판 아래 「고르면 다음 이슈로」 끄개.

- 라디오는 `repo_pick.options` 하나다 — 이슈 정보의 다시 고르기와 같은 잠금(팀 이슈의 팀 밖 줄, 머지 요청이 선 줄)·팀 꼬리를 쓴다.
- 제안(`repo_suggest.suggest`)은 짚기만 한다 — 줄에 「제안」 표지를 달고 스크립트가 그 줄에 포커스를 줄 뿐 고르지 않는다. 꼬리표가 이미
  있는 이슈(어긋남 절의 행)는 제목 쪽 저장소(`repo_suggest.mismatch`)를 짚고, 지금 저장소 줄을 다시 고르는 것이 「맞다」다.
- 저장은 이 조각이 하지 않는다 — `POST /issues/<N>/repo`(`repo_pick.handle_post`)가 한다. 이 조각의 폼은 그 주소와 토큰만 든다.
- 「고르면 다음 이슈로」는 사람 설정 `repo.pick_advance`(`defaults.SPECS`)다 — 판 뿌리의 `data-rp-adv` 로 스크립트에 넘기고, 끄개가 같은 값을
  바꾼다(`/settings/save`). 팀이 잠근 칸이면(이슈 #20575) 끄개가 꺼지고 곁에 「팀이 잠갔다 — 설정에서 보기」가 선다.
"""
import auth
import defaults
import repo_pick
import repo_suggest
import repos
import tracker
import ui
import view

ACTION = "repopanel"                                    # GET /issues/<N>/repopanel
GONE = "없는 이슈다"
NO_SUGGEST = "제안 없음 — 제목을 보고 고른다"
CHIP_SUGGEST = "제안"
CHIP_NOW = "지금 · 맞다로 닫기"
CHIP_TITLE = "제목 쪽"
MAX_KEY = 9                                             # 숫자 키로 닿는 줄 — 위에서부터 1~9(r1 판단 77 의 번호 규칙)


def _name(names, key):
    return repos.NO_REPO_NAME if key == repos.NO_REPO else names.get(key, key)


def _reason(names, st, kind, row):
    """`(포커스를 줄 저장소 키, 머리 글, 줄 표지 {키: 글})` — 짚이는 줄이 없으면 키는 빈 글이다."""
    if kind == "sort":
        hit = repo_suggest.suggest(row["tags"], row["title"], repo_suggest.table(names))
        if hit and (hit[0] == repos.NO_REPO or hit[0] in names):
            return hit[0], f"제안 {_name(names, hit[0])} — {hit[1]}", {hit[0]: CHIP_SUGGEST}
        return "", NO_SUGGEST, {}
    now, mis = st["picked"], st["mismatch"]
    chips = {now: CHIP_NOW}
    if mis:
        chips[mis] = CHIP_TITLE
        return mis, f"지금 {_name(names, now)} — 제목은 {_name(names, mis)}", chips
    return "", f"지금 {_name(names, now)}", chips


def render(conn, iid, token):
    """판 조각 하나(`.rp` 뿌리) — 없는 이슈면 None. 뿌리의 `data-` 속성이 스크립트에 넘기는 값이다: `data-rp-kind`(`sort` 이슈에 저장소 꼬리표가
    아직 없다 — 안 정함 칸 · `mis` 꼬리표가 있다 — 어긋남 절), `data-rp-sug`(짚은 줄), `data-rp-cur`(`mis` 의 지금 저장소 — 다시 고르면
    「맞다」), `data-rp-adv`(고르면 다음 이슈로 — 사람 설정), `data-rp-team`(팀 저장소 키들 — 「방금 정한 것」의 「(팀)」), `data-rp-set`(끄개가 사람 설정을 바꾸는 주소)."""
    row = tracker.get(conn, iid)
    if row is None:
        return None
    judged = repo_pick.light_judged(conn)
    st = repo_pick.state(conn, row, judged)
    names = repos.names(conn)
    kind = "mis" if st["picked"] else "sort"
    focus, why, chips = _reason(names, st, kind, row)
    adv = defaults.get(conn, "repo.pick_advance", auth.acting_user())
    lock = view.lock_link("repo.pick_advance") if defaults.is_locked(conn, "repo.pick_advance") else ""
    n = min(len(judged) + 1, MAX_KEY)                   # 등록 저장소들 + 「저장소 없음」
    team = ",".join(j["key"] for j in judged if j["team"])
    form = (f'<form class="rk-form rk-slim rp-form" method="post" action="{ui.url("/issues/%s/repo" % iid)}">'
            + ui.hidden("token", token) + repo_pick.merge_note(st)
            + repo_pick.options(judged, st["picked"] if kind == "mis" else None, tails=st["tails"], locks=st["locks"], none=None,
                                name="key", box=True, chips=chips)
            + "</form>")
    return (f'<div class="rp" data-rp data-rp-iid="{iid}" data-rp-kind="{kind}" data-rp-sug="{ui.esc(focus)}"'
            f' data-rp-cur="{ui.esc(st["picked"])}" data-rp-adv="{"1" if adv else "0"}" data-rp-team="{ui.esc(team)}"'
            f' data-rp-set="{ui.url("/settings/save")}">'
            f'<div class="rp-head"><span class="rp-t"><span class="rp-id">#{iid}</span> {ui.esc(row["title"])}</span>'
            f'<span class="rp-why">{ui.esc(why)} · <a class="rp-open" href="{ui.url(f"/issues/{iid}")}" data-rp-open>이슈 열기<kbd>o</kbd></a></span></div>'
            + form
            + '<p class="rp-say" role="status" aria-live="polite" hidden></p>'
            '<div class="rp-recent" aria-label="방금 정한 것" hidden></div>'
            '<div class="rp-foot"><label class="rp-adv"><input type="checkbox" data-rp-box'
            f'{" checked" if adv else ""}{" disabled" if lock else ""}>고르면 다음 이슈로</label>{lock}<span class="rp-left" data-rp-left></span>'
            f'<span class="rp-hint">1~{n} · Enter 는 짚인 줄</span></div></div>')


def render_fragment(token, iid):
    """`GET /issues/<N>/repopanel` → `(HTTP 코드, HTML)`. 읽기만 한다 — 열람으로 세지 않는다. 없는 이슈는 404 에 같은 뿌리의 한 줄."""
    conn = tracker.connect()
    try:
        html = render(conn, iid, token)
    finally:
        conn.close()
    if html is None:
        return 404, f'<div class="rp rp-gone" data-rp>{ui.esc(GONE)}</div>'
    return 200, html
