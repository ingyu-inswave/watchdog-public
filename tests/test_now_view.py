"""첫 화면 「지금」 그림(이슈 #1214, 판 1 Task 4) — 카드 셋, 멈춤 행 동작, 「끝나면 →」 사슬 줄, 결정·머지 한 줄과
경고, 쪽 골격, 경로 접두(Review Focus 5)."""
import datetime as _dt

import codestage
import config
import now_view
import sessionlist
from test_flow import NOW


def _m(**kw):
    base = {"ask": [], "stall": [], "run": [], "free": [], "sess": "ok", "note": "", "at": NOW}
    base.update(kw); return base


def _stall_row(iid, stall, *, bg8, stall_min, stall_src="round"):
    return {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": bg8,
            "stall_min": stall_min, "stall_src": stall_src, "stall_at": "2026-10-02T09:00:00",
            "member_ids": [iid], "bucket": "me" if stall == "cut" else "wait",
            "action": {"kind": "relaunch" if stall == "cut" else "launch", "label": "띄우기", "iid": iid,
                       "bg": bg8, "rid": None, "report": None, "report_iid": None, "dec_iid": None}}


def test_cards_fragment_is_only_the_run_card():
    # 답 기다림·멈춤은 손댈 것 절의 갈래다(이슈 #1327 결정 3·4 → #2349) — 이 조각은 돌고 있음만 그린다
    h = now_view.render_cards(_m(ask=[{"iid": 1}], stall=[{"iid": 2}]), token="T")
    assert "nw-ask" not in h and "nw-stop" not in h and "<h2>돌고 있음" in h and "도는 세션이 없다" in h
    assert h.startswith('<div class="nw-c" data-src="/now/cards"')
    assert "기준 · " not in h          # 옛 「HH:MM 기준 · 새로고침」 줄은 뺐다(손댈 것 머리 단추 하나, 판단 60)


def test_pending_shows_one_line_and_refetch():
    h = now_view.render_cards(_m(sess="pending", note=sessionlist.PENDING), token="T")
    assert 'data-refetch="/now/cards"' in h and "모으는 중" in h and "nw-stop" not in h


def test_failed_has_no_refetch():
    h = now_view.render_cards(_m(sess="failed", note=sessionlist.pending_failed(2, "x")), token="T")
    assert "data-refetch" not in h and sessionlist.PENDING_FAIL_TITLE in h


def test_chain_line_compresses_over_five():
    pans = [{"id": 1160 + i, "title": f"[{8 + i}/14] 판 {i}", "auto": True} for i in range(6)]
    h = now_view.chain_html(pans)
    assert h.count('class="s"') == 6 and ">#1161<" in h and "판 0" in h and "판 5" in h and "판 2" not in h
    assert "머지되면 자동 이어 실행" in h and "다음 #1160 외 5판" in h


def test_chain_tail_human_and_last():
    h = now_view.chain_html([{"id": 1150, "title": "[7/7] P5", "auto": False}])
    assert "사람이 띄워야 함" in h and "마지막 판" in h


def test_chain_empty():
    assert now_view.chain_html([]) == ""


def _side(**kw):
    base = {"merges": 0, "push": 0, "push_err": "", "mrows": {"rows": [], "more": 0}, "fails": 0, "approvals": 0,
            "last_merge": "", "problems": [], "repos": []}
    base.update(kw)
    return base


# ── 머지·내보내기 저장소 행(이슈 #2415 Task 6, 판단 17·19·R15) — RepoStage 는 `codestage.repo_stage` 로 짓는다 ──

_NOW = _dt.datetime(2026, 12, 5, 21, 18)
_HEAD = '<h2>머지·내보내기 <span class="nw-cnt">저장소마다 끝 단계까지</span></h2>'
_LBL = {"watchdog": "관제소", "edge": "EdgeSquare", "claude": "claude-home"}
_STEPS = {"watchdog": ("머지 게이트", "배포", "배포 확인"), "edge": ("머지 게이트", "배치 게이트", "push"),
          "claude": ("머지 게이트", "push")}


def _rf(key, **over):
    rf = {"key": key, "label": _LBL[key], "base": "main", "steps": _STEPS[key], "push_how": "", "err": "",
          "landed": {}, "pre": frozenset(),
          "deploy": {"running": False, "pending": False, "logs": {}} if key == "watchdog" else None,
          "gate": None, "push_next": "", "progress": {}}
    rf.update(over)
    return rf


def _rq(id, iid, repo, state, sha="", updated="2026-12-05T21:00:00", detail=None):
    if detail is None:
        detail = f"{sha} 머지 완료" if state == "merged" and sha else ""
    return {"id": id, "issue_id": iid, "repo": repo, "branch": f"b{id}", "base": "main", "state": state,
            "detail": detail, "created": "2026-12-05T20:00:00", "updated": updated}


def _rs(rf, reqs):
    return codestage.repo_stage(rf, reqs, _NOW, lambda r: False)


def _three():
    edge = _rs(_rf("edge", gate={"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "",
                                 "next": "2026-12-07T06:20:00", "repair_next": ""},
                   pre=frozenset({"eeeeee1"}), push_next="2026-12-07T07:00:00"),
               [_rq(2114, 2401, "edge", "merged", "eeeeee1")])
    claude = _rs(_rf("claude", push_how="direct", pre=frozenset({"ccccccc"})),
                 [_rq(2120, 2402, "claude", "merged", "ccccccc")])
    wd = _rs(_rf("watchdog", landed={"aaaaaaa": "2026-12-05T21:08:00"}),
             [_rq(2191, 2386, "watchdog", "merged", "aaaaaaa")])
    return [edge, claude, wd]


def _push_repos(monkeypatch, keys=("edge", "claude")):
    import merge_queue
    monkeypatch.setattr(merge_queue, "push_repos", lambda: list(keys))


def test_merge_rows_per_repo_r15(monkeypatch):
    _push_repos(monkeypatch)
    h = now_view.merge_row(_side(repos=_three()), token="T", now=_NOW)
    assert _HEAD in h and "머지 큐 비어 있음" not in h and "<h2>머지·push</h2>" not in h
    keys = [h.index(f'data-key="merge-{k}"') for k in ("edge", "claude", "watchdog")]
    assert keys == sorted(keys)                                   # 등록 차례 그대로(「판단이 갈리는 곳」 8)
    wd = h[keys[2]:]
    vis = wd.split('<div class="rp-acts"')[0]
    assert '<span class="w">관제소</span> · <span class="nw-k st-ok">쓸 수 있음</span>' in vis
    assert "21:08 배포 · 큐 2191(#2386)까지" in vis and "check_circle" in vis
    edge = h[keys[0]:keys[1]].split('<div class="rp-acts"')[0]
    assert '<span class="nw-k st-mute">배치 게이트 대기 1건</span>' in edge and "schedule" in edge
    assert "<a " not in vis and "<form" not in vis and "<button" not in vis   # 행 안 보이는 단추 0
    assert "cd-band" not in h.split('data-mpk="now"')[0]          # 저장소 행엔 띠 없음
    # 옛 한 행 제목·꼬리(「머지 대기 n · push 대기 n커밋」·「마지막 머지」)는 없다
    assert "push 대기 0커밋" not in h and "마지막 머지" not in h


def test_repo_sheet_lines_r19(monkeypatch):
    _push_repos(monkeypatch)
    edge = _rs(_rf("edge"), [_rq(2191, 2401, "edge", "failed", detail="게이트 종료코드 1")])
    wd = _three()[2]
    h = now_view.merge_row(_side(repos=[edge, wd], repo_titles={2401: "배치 이슈"}), token="T", now=_NOW)
    er = h[h.index('data-key="merge-edge"'):h.index('data-key="merge-watchdog"')]
    acts = er[er.index('<div class="rp-acts" hidden>'):er.index('<div class="rp-info"')]
    order = ['href="/merge/2191/gate"', "머지 큐 EdgeSquare 줄 — 다시 올리기는 거기서", 'action="/merge/push"',
             "지금 push — EdgeSquare", "머지 큐 열기 — EdgeSquare 줄"]
    idx = [acts.index(x) for x in order]
    assert idx == sorted(idx)
    assert ('<a class="mi" href="/merge#lane-edge"><span class="msr" aria-hidden="true">format_list_bulleted</span> '
            '머지 큐 열기 — EdgeSquare 줄</a>') in acts
    assert 'name="repo" value="edge"' in acts and 'name="back" value="/merge"' in acts
    assert 'name="token" value="T"' in acts
    info = er[er.index('<div class="rp-info" hidden>'):]
    assert "쓸 수 있다 = 머지 게이트, 배치 게이트, push 를 모두 지남(끝 단계 push)" in info
    wr = h[h.index('data-key="merge-watchdog"'):h.index('data-mpk="now"')]
    assert "지금 push" not in wr and 'action="/merge/push"' not in wr
    assert 'href="/merge#lane-watchdog"' in wr and "머지 큐 열기 — 관제소 줄" in wr
    assert "마지막 착지 · 큐 2191(#2386)" in wr


def test_repo_sheet_titles_for_notyet(monkeypatch):
    _push_repos(monkeypatch)
    h = now_view.merge_row(_side(repos=_three()[:1], repo_titles={2401: "배치 이슈"}), token="T", now=_NOW)
    info = h[h.index('<div class="rp-info" hidden>'):]
    assert "끝 단계 전 머지 1건" in info and "#2401 배치 이슈" in info


def test_unknown_repo_row(monkeypatch):
    _push_repos(monkeypatch)
    rs = _rs(_rf("claude", err="원격 ref 를 못 읽었다 — 다음 갱신에 다시 잰다"),
             [_rq(2120, 2402, "claude", "merged", "ccccccc")])
    h = now_view.merge_row(_side(repos=[rs]), token="T", now=_NOW)
    vis = h[h.index('data-key="merge-claude"'):].split('<div class="rp-acts"')[0]
    assert '<span class="nw-ic st-mute"><span class="msr" aria-hidden="true">remove</span></span>' in vis
    assert "단계 모름" in vis and "원격 ref 를 못 읽었다" in vis and "쓸 수 있음" not in vis


def test_merge_band_slot_stays_below_rows(monkeypatch):
    _push_repos(monkeypatch)
    h = now_view.merge_row(_side(repos=_three()), token="T", now=_NOW)
    assert h.index('data-key="merge-watchdog"') < h.index('data-mpk="now"')
    assert h.index('<div class="rp-info"', h.index('data-key="merge-watchdog"')) < h.index('data-mpk="now"')


def test_repos_failure_alert(monkeypatch):
    _push_repos(monkeypatch)
    h = now_view.merge_row(_side(repos=RuntimeError("git 터짐")), token="T", now=_NOW)
    assert _HEAD in h and "머지·내보내기를 못 읽었다" in h and "git 터짐" in h
    assert 'data-mpk="now"' in h and 'data-key="merge-' not in h


def test_retry_toast_names_the_new_section():
    assert now_view.NX_TOAST["retry"] == "머지 큐에 다시 올렸다 — 머지·내보내기 의 머지 차례로 센다"


def test_page_and_forms_carry_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    page = now_view.render_page("T")
    assert 'data-frag="/watchdog/now/cards"' in page and 'data-frag="/watchdog/now/next"' in page
    assert 'data-frag="/watchdog/now/done"' in page and 'data-issues="/watchdog/issues/"' in page
    assert 'data-frag="/watchdog/now/pins"' in page


def test_page_order_and_slots():
    """골격(#2349 Task 8) — `.nw-pg` 한 단(당기기 주인 표식 `data-own-ptr`) 안에 고정(이슈 #20011 판 2) → 손댈 것 → 방금 처리 → 돌고 있음 → 오늘 끝남 →
    머지·내보내기 → 새로 맡기기 → 할 일 입력."""
    h = now_view.render_page("T", added=7)
    assert "<title>관제소 · 지금</title>" in h and '<div class="nw-pg" data-own-ptr>' in h
    order = ['data-frag="/now/pins"', 'data-frag="/now/next"', 'class="dlg-recent"', 'data-frag="/now/cards"', 'data-frag="/now/done"',
             "<h2>머지·내보내기 ", 'data-frag="/delegate/card"', 'action="/issues/new"']
    idx = [h.index(x) for x in order]
    assert idx == sorted(idx) and h.index('class="nw-pg"') < idx[0]
    assert 'name="back" value="/"' in h and "#7 담김" in h
    tag = h[h.rindex("<", 0, h.index('class="dlg-recent"')):h.index(">", h.index('class="dlg-recent"'))]
    assert 'data-rp="1"' in tag and " hidden" in tag
    for slot in ("nw-todo", "nw-c", "nw-done", "nw-dlg"):
        assert f'<div class="{slot} frag-wait" data-frag=' in h, slot
    for old in ('class="nw-grid"', 'class="nw-l"', 'class="nw-r"', 'class="nx frag-wait"', "nw-side"):
        assert old not in h, old


def test_page_calls_no_token_slot(monkeypatch):
    """지금 쪽은 플러그인 조각 자리 `now.tokens` 를 부르지 않는다(고정 결정) — 자리를 채운 플러그인이 있어도 글 0."""
    import plugin_registry
    called = []

    def tok(place):
        called.append(place)
        return '<a class="nchip me">TOKCHIP</a>'

    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS},
                                                       "now.tokens": [("p", tok)]})
    h = now_view.render_page("T")
    assert called == [] and "TOKCHIP" not in h
    assert "nw-chips" not in h and "nw-tiles" not in h and "nw-tok" not in h


def test_now_js_pick_skips_blocked_rows():
    """오늘 끝남 다섯 상한(#2415 판단 8) — JS 가 행의 `data-cs` 를 읽어 `ok`·`none` 행만 센다(동작은 live `now.mjs`·
    `test_recent_done_js` 가 잰다)."""
    import ui
    js = ui.NOW_JS
    assert "data-cs" in js and "'ok'" in js and "'none'" in js
    body = js[js.index("function pick("):js.index("function filter(")]
    assert "cs" in body and "'ok'" in body and "'none'" in body


def test_quick_form_placeholder():
    h = now_view.render_page("T")
    assert 'placeholder="할 일 한 줄 담기"' in h
    import issues
    assert 'placeholder="할 일 한 줄 — 나머지는 나중에"' in issues.quick_form("T", "/issues")      # 다른 화면은 그대로


def test_page_has_no_filled_buttons():
    # 「담기」도 테두리 단추다(이슈 #1327 결정 11) — 채운 단추는 결정 판 주 단추 하나뿐이고 그것은 판(조각)에 선다. 쪽 HTML 에는 0
    import re
    h = now_view.render_page("T")
    body = h[h.index('class="nw-pg"'):]
    assert not [c for c in re.findall(r'class="(btn(?: [^"]*)?)"', body) if "ghost" not in c]


def test_page_toast_after_merge_actions():
    assert "머지 큐에 다시 올렸다" in now_view.render_page("T", nx="retry")
    assert "실패한 머지 요청을 내렸다" in now_view.render_page("T", nx="dismiss")
    assert 'class="toast"' not in now_view.render_page("T", nx="<b>")


def test_script_order():
    """엔진 → 행·판 → 결정 판 → 지금 손짓 차례(#2349 Task 8) — 뒤가 앞을 읽자마자 쓴다."""
    import ui
    h = now_view.render_page("T")
    seq = [ui.NOW_JS, ui.RECENT_DONE_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.DECSEND_JS, ui.DECPANEL_JS, ui.NEXT_JS,
           ui.DIAG_JS, ui.RESV_JS, ui.MERGE_BAND_JS]
    assert "".join(f"<script>{s}</script>" for s in seq) in h
    # 지금 쪽은 `details.rowmenu` 를 내지 않는다(행 동작은 판 줄) — ⋯ 메뉴 닫기 스크립트를 싣지 않는다(리뷰 Minor)
    assert ui.ROWMENU_JS not in h and 'class="rowmenu"' not in h


def _css():
    return open(now_view.__file__.replace("now_view.py", "web/shell.css"), encoding="utf-8").read()


def test_now_css_scoped_14px():
    """본문 14px/1.5 는 지금 쪽(`.nw-pg`) 안에만 — 셸 body 15px 는 그대로. 옛 지금 규칙은 지웠고 상태 낱말 색 다섯은 토큰."""
    import re
    css = _css()
    assert ".nw-pg{font-size:14px;line-height:1.5}" in css
    body = re.search(r"(?m)^body\{[^}]*\}", css).group(0)
    assert "font:15px/1.45" in body and "14px" not in body
    assert not re.search(r"(?<![\w.-])(html|body|:root)\{[^}]*font-size:14px", css)
    for old in (".nw-grid{", ".nw-tiles .tiles.sig", ".nw-chips{", ".nw-row{", ".nw-a{", ".nw-tok", ".dlg-nowrow{",
                ".dlg-card "):
        assert old not in css, old
    for rule in (".st-warn{color:var(--warn)}", ".st-acc{color:var(--accent)}", ".st-ok{color:var(--ok)}",
                 ".st-mute{color:var(--muted)}", ".st-bad{color:var(--danger)}"):
        assert rule in css, rule
    # 고른 행 바탕은 셸 그대로(결정 2349.2 의 1) — 지금 쪽이 바탕을 덮지 않는다
    assert not re.search(r"\.nw-pg[^{]*rp-sel[^{]*\{[^}]*background", css)


def test_now_pull_refresh_off_while_sheet_open():
    """당겨서 새로고침은 시트가 닫혀 있을 때만(손짓 명세 「당겨서 새로고침」, Task 9 라이브 ㉗ 실측 — 시트를 연 채 당기면 세 조각을
    다시 받았다)."""
    import re
    import ui
    body = re.search(r"function plStart\(x,y,target\)\{(.*?)\n  \}", ui.NEXT_JS, re.S).group(1)
    assert "esqSheet.isOpen()" in body


def test_now_selected_status_words_darkened():
    """고른 행(`--sel-bg`) 위 상태 낱말 가운데 화소 대비가 4.5 를 못 넘은 둘만 지금 쪽 규칙으로 글자색 쪽에 섞는다(답 2349.2 의 1,
    Task 9 실측 — 초록 밝음 4.36·파랑 어두움 4.24). 색은 토큰만이고 바탕은 그대로다."""
    import re
    css = _css()
    for rule in (".nw-pg .rp-row.rp-sel .st-ok{color:color-mix(in srgb, var(--ok) 97%, var(--text))}",
                 ".nw-pg .rp-row.rp-sel .st-acc{color:color-mix(in srgb, var(--accent) 93%, var(--text))}"):
        assert rule in css, rule
    for m in re.finditer(r"\.nw-pg \.rp-row\.rp-sel \.st-\w+\{([^}]*)\}", css):
        assert "#" not in m.group(1) and "background" not in m.group(1), m.group(0)


def test_now_css_rules_for_emitted_classes():
    """지금 쪽 조각이 내는 클래스마다 규칙이 있다(조각 뿌리·데이터 표식은 일부러 꼴이 없다)."""
    css = _css()
    for c in ("nw-sect", "nw-head", "nw-cnt", "nw-rf", "nw-more", "nw-fold", "nw-empty", "nw-link", "nw-wait", "nw-k",
              "nw-ic", "nw-chain", "nw-next", "st-acc", "st-bad", "st-warn", "st-mute", "st-ok", "rp-dim"):
        assert f".{c}" in css, c


def test_now_js_desktop_first_row():
    import ui
    js = ui.NOW_JS
    for needle in ("esqRowPanel.open(", "(min-width:1180px)", "손댈 것이 없다 — 돌고 있음·오늘 끝남 행을 고르면 여기 선다",
                   "data-nw-refresh", "nwDone", "window.nxRefetch", ".nw-done[data-src]"):
        assert needle in js, needle
    assert ".nw-row" not in js           # 옛 좁은 창 ⋯ 펼침은 지웠다
    nx = ui.NEXT_JS
    # 당기기·bfcache 조각(빈칸 14) — 고정 자리(이슈 #20011 판 2)가 맨 앞
    assert "'.nw-pin[data-src]','.nw-todo[data-src]','.nw-c[data-src]','.nw-done[data-src]'" in nx


_NOW_HARNESS = r"""
var calls = [], obs = null, open = false;
function Node(sel, rows, wait){ this.sel = sel; this.rows = rows; this.wait = wait; this.nodeType = 1; }
Node.prototype.matches = function(s){ return s === '.nw-todo[data-src]' || s === '.nw-done,.nw-todo'; };
Node.prototype.querySelector = function(){ return null; };
Node.prototype.querySelectorAll = function(s){ return s === '.rp-row' ? this.rows : []; };
Node.prototype.hasAttribute = function(k){ return k === 'data-refetch' && this.wait; };
function Row(k){ this.k = k; }
Row.prototype.getClientRects = function(){ return [1]; };
var document = {addEventListener: function(){}, documentElement: {}, querySelectorAll: function(){ return []; },
                querySelector: function(){ return null; }};
var window = {esqRowPanel: {isOpen: function(){ return open; },
                            open: function(r, keep, auto){ calls.push(['open', r.k, keep, auto]); open = true; return true; },
                            note: function(t){ calls.push(['note', t]); }}};
function matchMedia(q){ return {matches: q.indexOf('min-width') >= 0}; }
window.matchMedia = matchMedia;
function MutationObserver(cb){ obs = cb; }
MutationObserver.prototype.observe = function(){};
window.MutationObserver = MutationObserver;
function swap(n){ obs([{addedNodes: [n]}]); }
"""


def _now_js(scenario):
    import json
    import shutil
    import subprocess

    import pytest
    import ui
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — now.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", _NOW_HARNESS + ui.NOW_JS + "\n" + scenario + "\nconsole.log(JSON.stringify(calls));"],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_now_js_first_row_waits_past_empty_or_waiting_fragment():
    """리뷰 Minor — 첫 손댈 것 조각이 모으는 중(`data-refetch`, 0행)이면 빈 판 글을 띄우지 않고 다음 조각에서 첫 행을 고른다.
    스스로 연 판은 `open(row,true,true)`(리뷰 I3). 한 번 세운 뒤의 조각은 판을 건드리지 않는다."""
    got = _now_js("swap(new Node('t', [], true)); swap(new Node('t', [new Row('a'), new Row('b')], false));"
                  "swap(new Node('t', [new Row('c')], false));")
    assert got == [["open", "a", True, True]]
    # 다 모은 0건이면 빈 판 글, 그 뒤 행이 생기면 연다
    got = _now_js("swap(new Node('t', [], false)); swap(new Node('t', [new Row('a')], false));")
    assert got == [["note", "손댈 것이 없다 — 돌고 있음·오늘 끝남 행을 고르면 여기 선다"], ["open", "a", True, True]]
    # 사람이 먼저 판을 열었으면(다른 절 행) 고르지 않는다
    assert _now_js("open = true; swap(new Node('t', [new Row('a')], false));") == []


# ── 눈 확인 라운드 1(시안 ①·proto 대조) ─────────────────────────────────────────

def _run_row(iid, *, kind="work", bg="abcd1234"):
    return {"iid": iid, "title": f"아주 긴 제목 {iid} " * 6, "free": False, "now": "run", "kind": kind, "bg8": bg[:8],
            "n": 1, "gen": 1, "sstatus": "조용함 18분째" if kind == "quiet" else "일하는 중", "cost": "$1.0", "run": "5분째",
            "member_ids": [iid], "bucket": "run", "next": [], "session": {"group": "work", "kind": kind},
            "action": {"kind": "terminal", "label": "터미널", "iid": iid, "bg": bg, "rid": None, "report": None,
                       "report_iid": None, "dec_iid": None}}


def test_pending_line_is_quiet_not_alert():
    h = now_view.render_cards(_m(sess="pending", note=""), token="T")
    assert h.count("모으는 중") == 1 and "alert" not in h


def test_quiet_dot_does_not_borrow_global_q_class():
    h = now_view.render_cards(_m(run=[_run_row(1149, kind="quiet")]), token="T")
    assert 'class="dot q"' not in h and "조용함 18분째" in h


def test_stall_age_and_stamps_do_not_break():
    h = now_view._stall_meta(_stall_row(890, "cut", bg8="abcd1234", stall_min=11 * 1440))
    assert '<span class="nw-nb"><b class="bad">11일째 멈춤</b></span>' in h
    assert '<span class="nw-nb">마지막 세션 ' in h


def _rows(h):
    import re
    return re.split(r'(?=<div class="rp-row)', h)[1:]


def test_run_rows_are_rowpanel_rows():
    """돌고 있음 행은 공용 행 → 판(#2349 Task 7) — 판 줄 「대화 보기」·「이슈 열기」(웹 터미널 줄은 #2395 에서 걷었다), 행 안 보이는 단추 0."""
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T")
    assert 'class="rp-row rp-2"' in h and 'data-key="run-1214"' in h and "<h2>돌고 있음" in h
    (row,) = _rows(h)
    vis, acts = row.split('<div class="rp-acts" hidden>')
    assert "<a " not in vis and "<button" not in vis and "<form" not in vis
    assert "대화 보기" in acts and "터미널" not in acts and "이슈 열기" in acts
    assert '<span class="nw-k st-ok">세션 돎</span>' in vis and "1회차" in vis and "일하는 중" in vis
    assert _mark(vis) == "mk ok" and "progress_activity" not in vis


def _mark(h):
    import re
    (cls,) = re.findall(r'<span class="nw-ic"><i class="([^"]*)" aria-hidden="true"></i></span>', h)
    return cls


def test_run_row_mark_tells_alive_quiet_and_old():
    """머리 아이콘은 움직이지 않는 상태 점(이슈 #20026 판단 16) — 도는 고리 그림이 선 채면 고장으로 읽힌다. 글은 그대로다."""
    def one(row, **kw):
        return now_view.render_cards(_m(run=[row], **kw), token="T").split('<div class="rp-acts" hidden>')[0]
    assert _mark(one(_run_row(1))) == "mk ok"
    assert _mark(one(_run_row(1, kind="quiet"))) == "mk ink open" and "세션 돎" in one(_run_row(1, kind="quiet"))
    for kind in ("work", "quiet"):
        assert _mark(one(_run_row(1, kind=kind), old=True)) == "mk open"
    unknown = {**_run_row(1), "session": {"group": "unknown", "kind": "registry"}}
    assert _mark(one(unknown)) == "mk open"                         # 살았는지 못 물어본 행에 초록을 달지 않는다


def test_free_row_mark_is_quiet_only_when_all_are():
    def free(*kinds, **kw):
        rows = [{"bg8": f"aaaa111{i}", "title": "물음", "session": {"group": "work", "kind": k}} for i, k in enumerate(kinds)]
        return _mark(now_view.render_cards(_m(free=rows, **kw), token="T"))
    assert free("quiet", "working") == "mk ok" and free("quiet", "quiet") == "mk ink open"
    assert free("working", old=True) == "mk open"


def test_free_sessions_one_line_row():
    free = [{"bg8": "aaaa1111", "title": "물음 하나"}, {"bg8": "bbbb2222", "title": ""}]
    h = now_view.render_cards(_m(free=free), token="T")
    assert 'class="rp-row rp-1"' in h and "이슈 없는 세션 2 — 물음 하나 · bbbb2222" in h
    assert 'href="/sessions?s=aaaa1111"' in h and 'href="/sessions?s=bbbb2222"' in h
    assert '<h2>돌고 있음 <span class="nw-cnt">2</span></h2>' in h


def test_chain_short_in_tail_long_in_info():
    r = _run_row(1214)
    r["next"] = [{"id": 1300, "title": "다음 판", "auto": True}, {"id": 1301, "title": "끝 판", "auto": False}]
    h = now_view.render_cards(_m(run=[r]), token="T")
    vis = h.split('<div class="rp-acts" hidden>')[0]
    assert "다음 #1300 외 1판 · 자동" in vis and "끝나면 →" not in vis
    info = h[h.index('<div class="rp-info" hidden>'):]
    assert "끝나면 →" in info and "#1300 다음 판" in info


def test_run_empty_has_delegate_link():
    h = now_view.render_cards(_m(), token="T")
    assert '<p class="nw-empty">도는 세션이 없다</p>' in h and 'class="nw-link" href="/delegate"' in h
    assert "맡길 거리 고르기" in h


def test_run_row_talk_goes_to_the_talk_face_round():
    """「대화 보기」는 이슈 대화 면(이슈 #2245) — bg 를 알면 그 회차 자리(`#s-<bg8>`), 모르면 면만."""
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T")
    assert 'href="/issues/1214/talk#s-abcd1234"' in h and "#sessionchat" not in h
    h = now_view.render_cards(_m(run=[_run_row(1214, bg="")]), token="T")
    assert 'href="/issues/1214/talk"' in h


def test_row_title_has_full_title_attribute():
    r = _run_row(1214)
    h = now_view.render_cards(_m(run=[r]), token="T")
    assert f'title="#1214 {r["title"].strip()}"' in h or f'title="#1214 {r["title"]}"' in h


def test_cards_fragment_passes_team_viewer(monkeypatch):
    """팀 모드의 지금 카드는 로그인한 사람 몫만 — 차례별 보기와 같은 `flow_view._viewer()` 를 싣는다(머지 전 리뷰 Important 1)."""
    import flow_view
    import now_model
    seen = {}

    def fake_build(conn, *, now=None, viewer=None):
        seen["viewer"] = viewer
        return _m()
    monkeypatch.setattr(now_model, "build", fake_build)
    monkeypatch.setattr(flow_view, "_viewer", lambda: {"viewer": 11})
    now_view.render_cards_fragment("T")
    assert seen == {"viewer": 11}
    monkeypatch.setattr(flow_view, "_viewer", lambda: {})
    now_view.render_cards_fragment("T")
    assert seen == {"viewer": None}


def test_free_session_href_escapes_bg8():
    import next_action as na
    import next_view as nv
    hit = {"kind": "ask", "iid": None, "title": "", "free": True, "bg": 'ab"<x', "bg8": 'ab"<x', "act": "reply",
           "word": "세션 물음", "wait_min": 1, "q": "", "also": []}
    d = na.decide([hit])
    d["iid"] = None
    h = nv.row_html(d, token="T")
    assert 'ab"<x' not in h and "ab&quot;&lt;x" in h


def test_first_row_border_selector_matches_markup():
    """절 머리 바로 뒤 첫 행에 묶음 위 선(폰, 판단 32) — 선택자가 실제 꼴(`.nw-head` 다음 `.rp-row`)을 가리킨다."""
    css = _css()
    assert ".nw-row" not in css and ".nw-sect>.nw-head+.rp-row" in css
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T")
    assert '</h2></div><div class="rp-row' in h


def test_now_page_owns_pull_to_refresh_so_sheet_does_not_reload():
    """폰 「지금」 당기기가 두 번 돌던 결함(리뷰) — sheet.js 의 전체 reload 가 next.js 의 조각 다시 읽기를 이겨
    할 일 입력 값이 날아갔다(결정 20). 화면 뿌리의 표식 하나를 두 스크립트가 같이 본다."""
    import os
    import re
    import ui
    h = now_view.render_page("T")
    assert h.count(" data-own-ptr>") == 1 and '<div class="nw-pg" data-own-ptr>' in h
    # sheet.js — 표식이 있으면 ptr 대기 손짓을 시작하지 않는다(다른 화면은 그대로)
    m = re.search(r"\} else if \((.*?)\) \{\s*(?:/\*.*?\*/\s*)?pend = \{ kind: 'ptr'", ui.SHEET_JS, re.S)
    assert m and "!document.querySelector('[data-own-ptr]')" in m.group(1)
    # next.js — 같은 표식으로 제 당기기를 켠다(표식이 빠지면 둘이 함께 넘어간다)
    assert "function nowPage(){return !!document.querySelector('[data-own-ptr]');}" in ui.NEXT_JS
    # 표식을 내는 화면은 「지금」 하나다
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    owners = [f for f in os.listdir(here) if f.endswith(".py")
              and "data-own-ptr" in open(os.path.join(here, f), encoding="utf-8").read()]
    assert owners == ["now_view.py"]


def test_run_row_swipes_only_to_go_not_to_act():
    """돌고 있음 행의 밀기는 탭으로 가기뿐이다(이슈 #2376 — #1229 방향 표의 「밀기 없음」을 사용자 요청으로 바꿨다). 바깥 영향
    동작 폼(`data-sw`)은 여전히 없다."""
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T")
    assert 'data-swipe-l="talk" data-swipe-r="info"' in h and "data-sw=" not in h


def test_subnav_row_names_its_group_for_screen_paging():
    """「지금」 서브탭 넘기기(이슈 #1229 Task 5) — 서브탭 칩 줄에 그 묶음 경로 `data-subnav`. 넘기기는 `"/"` 줄만 걷는다
    (web/swipe.js). 다른 묶음 줄은 제 경로라 넘기기가 켜지지 않는다."""
    import ui
    assert ui.subnav("/").startswith('<div class="chips" data-subnav="/">')
    assert ui.subnav("/issues").startswith('<div class="chips" data-subnav="/issues">')
    # 지금 화면은 첫 행 힌트를 손댈 것의 리포트 행(봤음 밀기)에 건다(이슈 #2349 판단 27)
    assert "S.hint('.nw-todo .rp-row[data-swipe-l=\"seen\"]')" in ui.NEXT_JS


# ── 고정 조각(이슈 #20011 판 2 D2) ─────────────────────────────────────────────

def _pin_rows(*issues_):
    import tracker
    from test_flow_page import _rows
    return sorted((r for r in _rows(list(issues_)) if r.get("pin")), key=tracker.pin_key)


def _pinned(iid, rank, state="open", **kw):
    from test_flow_page import _issue
    return _issue(iid, state, pinned=1, pin_rank=rank, **kw)


def test_pins_fragment_empty_is_a_bare_root():
    """고정 0 — 뿌리만 서고 절·머리가 없다(고정 없는 사람에게 「고정」 머리가 번쩍이지 않게)."""
    assert now_view.render_pins([], token="T") == '<div class="nw-pin" data-src="/now/pins"></div>'


def test_page_pin_slot_is_an_empty_div_first():
    """쪽 골격의 고정 자리는 머리·「불러오는 중」 없는 빈 div 이고 손댈 것 자리 앞에 선다."""
    h = now_view.render_page("T")
    assert '<div class="nw-pin" data-frag="/now/pins"></div>' in h
    assert h.index('data-frag="/now/pins"') < h.index('data-frag="/now/next"')


def test_pins_fragment_rows_in_pin_order():
    import re
    from test_flow_page import TODAY, _issue
    rows = _pin_rows(_issue(1), _pinned(2, 2), _pinned(3, 1), _pinned(4, 3, "done", done_at=TODAY + "T09:00:00"))
    h = now_view.render_pins(rows, token="T")
    assert h.startswith('<div class="nw-pin" data-src="/now/pins">')
    assert '<h2>고정 <span class="nw-cnt">3</span></h2>' in h
    assert re.findall(r'data-key="(pin-\d+)"', h) == ["pin-3", "pin-2", "pin-4"]
    assert 'data-key="pin-1"' not in h
    assert h.count('class="rp-row rp-2"') == 3
    # 꼬리 — 구획 낱말 + 흐름 상태 글, 고리 아이콘, 판 줄(대화 보기 · 이슈 열기), 밀기 표식
    assert ">대기</span>" in h and ">최근 끝남</span>" in h
    assert h.count('class="wf-ring"') == 3
    assert 'href="/issues/2/talk"' in h and 'href="/issues/2#info"' in h
    assert 'data-iid="2" data-swipe-go' in h
    assert "대기</span> · 대기" not in h                                  # 같은 낱말은 한 번만


def test_pins_fragment_passes_viewer_and_folds_failure(monkeypatch):
    import flow_view
    seen = {}

    def fake(conn, *, now=None, viewer=None):
        seen["viewer"] = viewer
        return []
    monkeypatch.setattr(flow_view, "pin_rows", fake)
    monkeypatch.setattr(flow_view, "_viewer", lambda: {"viewer": 11})
    assert now_view.render_pins_fragment("T") == '<div class="nw-pin" data-src="/now/pins"></div>'
    assert seen == {"viewer": 11}

    def boom(conn, **kw):
        raise RuntimeError("x")
    monkeypatch.setattr(flow_view, "pin_rows", boom)
    h = now_view.render_pins_fragment("T")
    assert h.startswith('<div class="nw-pin">') and "고정 이슈를 못 읽었다" in h


def test_now_js_refresh_parts_include_pins():
    import ui
    assert "'.nw-pin[data-src]','.nw-todo[data-src]'" in ui.NOW_JS


def test_empty_pin_root_keeps_the_first_section_flush():
    """고정이 없으면 맨 앞 자리는 빈 뿌리(`:empty` — 공백도 없다)이고 그다음 절(손댈 것)이 맨 위 간격 0 을 이어받는다(머지 전 리뷰)."""
    css = _css()
    assert ".nw-pg>.nw-pin:empty+* .nw-sect" in css
    rule = css[css.index(".nw-pg>:first-child .nw-sect"):]
    assert rule[:rule.index("}")].endswith("{margin-top:0")
    h = now_view.render_page("T")
    assert '<div class="nw-pin" data-frag="/now/pins"></div><div class="nw-todo' in h      # 자리 — 공백 없이 바로 다음 절
    assert now_view.render_pins([], token="T").endswith('"></div>')                     # 조각 뿌리도 비었다
