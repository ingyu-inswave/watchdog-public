"""보는 저장소 고르개의 판(이슈 #20179 판 4 작업 7, r2 판단 6·8·9·14·57·64·76·77·80).

`GET /scope/picker` 가 이 조각을 낸다 — 레일 머리·폰 이름표·「다른」 칩·메뉴 시트 줄·표시줄 첫 칸·결정 빈 상태의 「저장소 고르기」가 모두
같은 판을 연다(`web/scope.js`). 판은 열 때마다 받는다 — 줄마다의 수가 지금 값이어야 해서 미리 지은 본문에 싣지 않는다.

줄 차례는 「전체 · 등록 저장소(등록 차례) · (선) · 저장소 없음 · 안 정함」(판단 6·77). 숫자 키는 위에서부터 0,1,2… 로 9 까지다.
줄마다 열린 이슈 수(`repos.open_counts`)와 손댈 것 배지(내 차례 + 결정 — 메뉴 숫자와 같은 셈 `/menu-counts` 의 `by`), 줄 정지·문제 n
(메뉴 셈의 `halted`·`bad_by`), 「팀」(`teamsync._team_repo` — 팀 이슈 올리기와 같은 판정, 판단 76)을 단다.

「다른 저장소 n」(판단 64)은 `other_count` 하나다 — 레일·칩·표시줄(`web/menucnt.js` `pure.other`, `statusbar._scope_val`)과 결정 화면 빈
상태가 같은 셈(메뉴 셈의 이슈·결정 두 칸)에서 같은 식으로 센다. 메뉴 셈 손잡이 `MENU` 는 콘솔이 꽂는다(시험은 대역을 꽂는다)."""
import menucount
import scope
import ui

PATH = "/scope/picker"
HANDS = (menucount.ISSUES, menucount.DECISIONS)     # 손댈 것 = 내 차례 + 결정(판단 8·64)
KEYS_MAX = 9                                         # 숫자 키는 0~9 — 열째 줄부터는 키가 없다(판단 77)
FILTER_AT = 6                                        # 등록 저장소가 이만큼이면 판 맨 위에 거르기 칸(판단 77)
_FOLLOW_HEAD = "따라가는 화면: 이슈 · 결정 · 머지 큐"
_FOLLOW_TAIL = " · 메뉴 숫자 · 표시줄의 결정·내 차례·권한·머지. 그 밖의 화면과 폰 알림은 모든 저장소다."
FOLLOWS = _FOLLOW_HEAD + _FOLLOW_TAIL           # 플러그인이 따라가는 화면을 더하지 않았을 때의 글 — 판이 싣는 글은 `follows_text()`
_SESSIONS = "이슈 없는 세션은 그 세션의 작업 폴더 저장소로 센다."
DEVICE = "이 기기에만 기억한다. " + _SESSIONS
RELAY = "사외 길에서는 이 탭만 기억한다. " + _SESSIONS       # 사외 길(쿠키가 떨어진다)은 주소 `repo=` 가 탭의 기억이다(판 6, r1 판단 52)
PANES = "이 창의 칸 모두가 같은 저장소를 본다."             # 칸이 둘 이상 열린 창(판 6 작업 3, r1 판단 53) — 판이 `?panes=<n>` 으로 받는다(web/scope.js)
TITLE = "보는 저장소"

# 메뉴 셈 손잡이 — `() -> {경로: Tally | None}`(`menucount.Counter.view`). 콘솔이 꽂는다. 없으면 수 없이 판만 선다.
MENU = None


def follows_text():
    """판 아래 「따라가는 화면: …」 줄 글(HTML 조각, 판단 14) — 머지 큐 뒤에 플러그인이 더한 따라가는 화면 이름(`reg.scope_follow` →
    `scope.plugin_follow`, 이슈 #20183 판 3)을 등록 차례로 잇는다. 더한 것이 없으면 `FOLLOWS` 그대로다."""
    return _FOLLOW_HEAD + "".join(" · " + ui.esc(label) for _, label in scope.plugin_follow()) + _FOLLOW_TAIL


def _view():
    try:
        return MENU() if MENU else {}
    except Exception:  # noqa: BLE001 — 수 하나 때문에 판이 못 서면 안 된다
        return {}


def other_count(view, sc):
    """「다른 저장소 n」 — 이슈·결정 두 칸 `n - by[sc]` 의 합(판단 64, 이슈 칸은 결정 묶 행을 이미 뺀 수다). 「전체」(None)면 0, 두 칸 가운데
    못 셈(None)이나 아직 안 셈(빠짐)이 있으면 None. `web/menucnt.js` `pure.other` 와 같은 식이다."""
    if sc is None:
        return 0
    total = 0
    for path in HANDS:
        t = view.get(path)
        if t is None:
            return None
        total += t.n - t.by.get(sc, 0)
    return total


def menu_other(sc):
    """지금 메뉴 셈으로 센 「다른 저장소 n」 — 손잡이가 없거나 못 셌으면 None."""
    return other_count(_view(), sc) if MENU else None


def rows():
    """판의 줄 `[(범위 키, 낱말, 이름, 등록 키 글 | "")]` — 「전체」, 등록 저장소(등록 차례 — `config.MERGE_REPOS`, 표시줄·이름 칸과 같은 모집단),
    저장소 없음, 안 정함. 낱말이 없는 등록 키(`scope.word_of` 가 None — 낱말과 같은 이름)는 고를 수 없어 뺀다."""
    import config
    import repos
    out = [(None, scope.ALL, scope.name(None), "")]
    for key in config.MERGE_REPOS:
        if scope.word_of(key) == key:
            out.append((key, key, scope.name(key), key))
    out += [(repos.NO_REPO, scope.NONE, scope.name(repos.NO_REPO), ""), ("", scope.UNDECIDED, scope.name(""), "")]
    return out


def _hands(view, key):
    """그 범위의 손댈 것 — 두 칸 `by[key]` 합. 못 셌으면 None."""
    total = 0
    for path in HANDS:
        t = view.get(path)
        if t is None:
            return None
        total += t.by.get(key, 0)
    return total


def _team(conn, key):
    """「팀」 표지(판단 76) — 팀 이슈 올리기와 같은 판정(`teamsync._team_repo`). 팀 표를 아직 안 지은 콘솔(그 표가 없다)은 팀 저장소가 없다."""
    import sqlite3
    import teamsync
    try:
        return teamsync._team_repo(conn, key)
    except sqlite3.Error:
        return False


def _unread(view):
    """작업 폴더를 못 읽은 이슈 없는 줄(범위 키 `-`, 판단 57)의 수 — 두 칸 합."""
    import repos
    return sum((t.by.get(repos.NO_ISSUE, 0) if t is not None else 0) for t in (view.get(p) for p in HANDS))


def panes_of(query):
    """질의의 칸 수 `panes=<n>`(web/scope.js 가 그 창의 칸 수를 싣는다) — 없거나 숫자가 아니면 1."""
    import urllib.parse
    v = (urllib.parse.parse_qs(query or "").get("panes") or [""])[0]
    return int(v) if v.isascii() and v.isdigit() else 1      # `²` 도 isdigit 라 ASCII 로 좁힌다 — int 가 던지면 고르개가 500


def render(conn, current, *, view=None, keys_on=None, panes=1):
    """판 조각 HTML. `current` 는 기억한 범위 키(None = 전체) — 그 줄이 고른 줄이다. `view` 는 메뉴 셈(안 주면 `MENU`).
    `panes` 는 판을 연 창의 칸 수다 — 둘 이상이면 따라가는 화면 줄 뒤에 `PANES` 줄이 선다(한 칸에서 고르면 다른 칸도 따라간다, 판단 53).
    바닥 끝 줄은 기억하는 곳이다 — 사내는 이 기기(`DEVICE`), 사외 길은 이 탭(`RELAY`)."""
    import config
    import repos
    view = _view() if view is None else view
    keys_on = ui.hotkeys_on() if keys_on is None else keys_on
    opened = repos.open_counts(conn)
    issues, merge = view.get(menucount.ISSUES), view.get(menucount.MERGE)
    halted = set(merge.halted) if merge is not None else set()
    bad = dict(issues.bad_by) if issues is not None else {}
    lines = rows()
    registered = sum(1 for _k, _w, _n, reg in lines if reg)
    last = min(len(lines), KEYS_MAX + 1) - 1
    items = []
    for i, (key, word, name, reg) in enumerate(lines):
        on = key == current
        marks = ""
        if reg:
            marks += f'<span class="scp-kk">{ui.esc(reg)}</span>'
            if _team(conn, reg):
                marks += f'<span class="scp-tm">{ui.icon("group")}팀</span>'
        if key is not None and key in halted:
            marks += f'<span class="scp-bad">{ui.icon("report_problem")}줄 정지</span>'
        if key is not None and bad.get(key):
            marks += f'<span class="scp-bad">{ui.icon("report_problem")}문제 {int(bad[key])}</span>'
        n = sum(opened.values()) if key is None else opened.get(key, 0)
        hands = None if key is None else _hands(view, key)
        badge = ("" if key is None else
                 '<span class="mcnt unk" aria-label="손댈 것 못 셌음">?</span>' if hands is None and view else
                 f'<span class="mcnt" aria-label="손댈 것 {hands}건">{hands if hands < 100 else "99+"}</span>' if hands else "")
        kattr = f' data-scope-key="{i}" aria-keyshortcuts="{i}"' if i <= KEYS_MAX and keys_on else ""
        sep = '<div class="scp-sep" role="separator"></div>' if key == repos.NO_REPO else ""
        items.append(
            f'{sep}<button type="button" class="scp-o{" on" if on else ""}" role="option" aria-selected="{"true" if on else "false"}"'
            f' data-scope-word="{ui.esc(word)}" data-scope-name="{ui.esc(name)}"{kattr}>'
            f'<span class="scp-c">{ui.icon("check") if on else ""}</span>'
            f'<span class="scp-nm"><b>{ui.esc(name)}</b>{marks}</span>'
            f'<span class="scp-n" aria-label="열린 이슈 {n}건">{n:,}</span><span class="scp-b">{badge}</span></button>')
    head_keys = (f'<span class="scp-hk"><kbd>g</kbd> <kbd>r</kbd> · 숫자 0~{last}</span>' if keys_on else "")
    filt = (f'<div class="scp-f">{ui.icon("search")}<input type="search" class="scp-q" placeholder="저장소 거르기"'
            ' aria-label="저장소 거르기" autocomplete="off" spellcheck="false"></div>' if registered >= FILTER_AT else "")
    unread = _unread(view)
    foot = (f'<p class="scp-ft">{ui.icon("info")}<span>이슈 없는 세션 {unread}건은 작업 폴더를 못 읽어 「전체」에서만 보인다</span></p>'
            if unread else "")
    return (f'<div class="scp" data-scope-picker data-scope-current="{ui.esc(scope.word_of(current) or scope.ALL)}">'
            f'<div class="scp-h">{ui.icon("source")}<b>{TITLE}</b>{head_keys}</div>{filt}'
            '<div class="scp-cap">열린 이슈 · 손댈 것</div>'
            f'<div class="scp-l" role="listbox" aria-label="{TITLE}">{"".join(items)}</div>{foot}'
            f'<p class="scp-ft">{ui.icon("filter_list")}<span>{follows_text()}</span></p>'
            + (f'<p class="scp-ft">{ui.icon("info")}<span>{PANES}</span></p>' if panes > 1 else "") +
            f'<p class="scp-ft">{ui.icon("info")}<span>{RELAY if config.request_is_relay() else DEVICE}</span></p></div>')
