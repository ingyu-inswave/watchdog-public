"""web/desk.js 순수 부분(이슈 #20088 판 1 작업 2) — 칸 열쇠·누름 규칙·상한·쉬는 칸 자리. node 위 최소 가짜 창으로
`window.wdDesk.pure` 만 부른다(test_fresh_js.py 와 같은 방식). DOM 연결은 작업 3 이 잰다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import desk
import ui
from tests.test_desk import MENU


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — desk.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var window = {};
"""


def _call(expr, base=""):
    pre = _HARNESS + f"window.WD_BASE = {json.dumps(base)};\n"
    return _node(pre + str(ui.DESK_JS) + "\nvar P = window.wdDesk.pure;\nvar M = " + json.dumps(MENU)
                 + ";\nconsole.log(JSON.stringify(" + expr + "));")


def _many(exprs, base=""):
    """여러 식을 node 한 번으로 — 표 시험이 node 를 행마다 띄우지 않게."""
    return _call("[" + ",".join(exprs) + "]", base)


def _tab(id, key, url, seen, dirty=False, rest=None):
    return {"id": id, "key": key, "url": url, "seen": seen, "rest": rest, "dirty": dirty}


# ── keyOf ─────────────────────────────────────────────────────────────────────

KEY_ROWS = [
    # 작업 1 `test_screen_key` 표 — 서버가 None 인 자리는 JS 쪽 대체 값(이슈 하위는 이슈 칸, 그 밖은 첫 마디)
    ("/issues/20060", "issue"),
    ("/issues/20060/talk", "issue"),
    ("/issues/20060/att/x", "issue"),
    ("/issues/20060/report/3", "issue"),
    ("/issues/20060/talk/x", "issue"),
    ("/issues", "/issues"),
    ("/", "/"),
    ("/infra/claude/x", "/infra/claude"),
    ("/infra", "/infra"),
    ("/ai/s/abc", "/ai"),
    ("/reports/5", "/reports"),
    ("/issuesx", "/issuesx"),
    # 판단 27 과 질의·조각 떼기
    ("/briefing/2026-12-08/open", "/briefing"),
    ("/search?q=x", "/search"),
    ("/?x=1", "/"),
    ("/issues?bucket=wait", "/issues"),
    ("/merge#mq3", "/merge"),
    ("/decisions/7", "/decisions"),
]


def test_key_of_table():
    got = _many([f"P.keyOf({json.dumps(u)}, M)" for u, _ in KEY_ROWS])
    assert dict(zip([u for u, _ in KEY_ROWS], got)) == dict(KEY_ROWS)


def test_key_of_agrees_with_server_where_server_has_a_key():
    paths = [u for u, _ in KEY_ROWS if "?" not in u and "#" not in u]
    got = _many([f"P.keyOf({json.dumps(u)}, M)" for u in paths])
    for u, k in zip(paths, got):
        sk = desk.screen_key(u, MENU)
        if sk is not None:
            assert k == sk, u


def test_key_of_strips_base_prefix_and_origin():
    got = _many(['P.keyOf("/wd/issues/5", M)', 'P.keyOf("/wd", M)', 'P.keyOf("/wd/", M)',
                 'P.keyOf("/wd/merge?x=1", M)', 'P.keyOf("https://h:8097/wd/decisions/3", M)'], base="/wd")
    assert got == ["issue", "/", "/", "/merge", "/decisions"]
    # 접두가 경로 마디로만 떨어진다 — `/wd` 가 `/wdx` 를 먹지 않는다
    assert _call('P.keyOf("/wdx/a", M)', base="/wd") == "/wdx"


# ── labelOf ───────────────────────────────────────────────────────────────────

ROWS = [["/issues", "이슈", "sync"], ["/decisions", "결정", "call_split"], ["/", "지금", "radar"],
        ["/merge", "머지 큐", "account_tree"], ["/infra/claude", "Claude 계정", "person"], ["/infra", "현황", "monitoring"]]


def test_label_of_uses_menu_rows():
    r = json.dumps(ROWS, ensure_ascii=False)
    got = _many([f'P.labelOf("/issues/20060", {r})', f'P.labelOf("/issues/20060/talk", {r})',
                 f'P.labelOf("/issues?bucket=done", {r})', f'P.labelOf("/decisions/7", {r})',
                 f'P.labelOf("/infra/claude/x", {r})', f'P.labelOf("/?x=1", {r})', f'P.labelOf("/ai/s/abc", {r})'])
    assert got == ["#20060", "#20060", "이슈", "결정", "Claude 계정", "지금", "/ai/s/abc"]
    assert _call(f'P.labelOf("/wd/merge", {r})', base="/wd") == "머지 큐"


# ── decide ────────────────────────────────────────────────────────────────────

def _decide(tabs, front, url, how):
    return _call(f"P.decide({json.dumps(tabs)}, {json.dumps(front)}, {json.dumps(url)}, {json.dumps(how)}, M)")


ISSUE = _tab("t1", "issue", "/issues/20060", 10)


def test_decide_link_to_other_key_without_a_tab_opens_new():      # (a)
    assert _decide([ISSUE], "t1", "/decisions?x=1", "link") == {"act": "new", "behind": False}


def test_decide_link_to_existing_same_address_fronts():           # (b)
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions", 3)]
    assert _decide(tabs, "t1", "/decisions", "link") == {"act": "front", "id": "t2", "behind": False}


def test_decide_link_to_clean_other_tab_navigates_it():           # (c)
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions/7", 3)]
    assert _decide(tabs, "t1", "/decisions/9", "link") == {"act": "nav", "id": "t2", "behind": False}


def test_decide_link_to_dirty_other_tab_opens_new():              # (d)
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions/7", 3, dirty=True)]
    assert _decide(tabs, "t1", "/decisions/9", "link") == {"act": "new", "behind": False}


def test_decide_link_same_key_clean_stays():                      # (e)
    tabs = [_tab("t1", "/issues", "/issues", 10)]
    assert _decide(tabs, "t1", "/issues?bucket=wait", "link") == {"act": "stay", "id": "t1", "behind": False}


def test_decide_link_same_key_dirty_opens_new():                  # (f)
    tabs = [_tab("t1", "issue", "/issues/20060", 10, dirty=True)]
    assert _decide(tabs, "t1", "/issues/1745", "link") == {"act": "new", "behind": False}


def test_decide_menu_fronts_existing_tab_as_is():                 # (g)
    tabs = [ISSUE, _tab("t2", "/issues", "/issues?bucket=done", 3)]
    assert _decide(tabs, "t1", "/issues", "menu") == {"act": "front", "id": "t2", "behind": False}


def test_decide_menu_on_front_tab_goes_to_first_screen():         # (h)
    tabs = [_tab("t1", "/merge", "/merge?x=1", 10)]
    assert _decide(tabs, "t1", "/merge", "menu") == {"act": "nav", "id": "t1", "behind": False}
    dirty = [_tab("t1", "/merge", "/merge?x=1", 10, dirty=True)]
    assert _decide(dirty, "t1", "/merge", "menu") == {"act": "new", "behind": False}


def test_decide_picks_most_recently_seen_tab_of_the_key():        # (i)
    tabs = [_tab("t0", "/merge", "/merge", 20), _tab("t1", "issue", "/issues/1", 5),
            _tab("t2", "issue", "/issues/2", 9), _tab("t3", "issue", "/issues/3", 7)]
    assert _decide(tabs, "t0", "/issues/2", "link") == {"act": "front", "id": "t2", "behind": False}
    assert _decide(tabs, "t0", "/issues/4", "link") == {"act": "nav", "id": "t2", "behind": False}


def test_decide_behind_always_opens_new_behind():                 # (j)
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions", 3)]
    assert _decide(tabs, "t1", "/decisions", "behind") == {"act": "new", "behind": True}
    assert _decide(tabs, "t1", "/issues/20060", "behind") == {"act": "new", "behind": True}


def test_decide_link_equal_to_menu_path_is_a_menu_press():        # (k) 갈림길 3
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions/7", 3)]
    assert _decide(tabs, "t1", "/decisions", "link") == {"act": "front", "id": "t2", "behind": False}
    # 질의가 붙으면 그냥 링크다
    assert _decide(tabs, "t1", "/decisions?x=1", "link") == {"act": "nav", "id": "t2", "behind": False}


def test_decide_with_no_tabs_opens_new():
    assert _decide([], None, "/issues", "menu") == {"act": "new", "behind": False}


def test_decide_compares_addresses_under_base_prefix():
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions/7", 3)]
    got = _call(f'P.decide({json.dumps(tabs)}, "t1", "/wd/decisions/7", "link", M)', base="/wd")
    assert got == {"act": "front", "id": "t2", "behind": False}


# ── insertAt · nextFront · pickRest ───────────────────────────────────────────

def test_insert_at_right_of_front():
    tabs = [_tab("a", "/", "/", 1), _tab("b", "/merge", "/merge", 2), _tab("c", "/code", "/code", 3)]
    assert _many([f"P.insertAt({json.dumps(tabs)}, 'a')", f"P.insertAt({json.dumps(tabs)}, 'c')",
                  f"P.insertAt({json.dumps(tabs)}, null)", "P.insertAt([], null)"]) == [1, 3, 3, 0]


def test_next_front_is_most_recently_seen_remaining():
    tabs = [_tab("a", "/", "/", 4), _tab("b", "/merge", "/merge", 9), _tab("c", "/code", "/code", 7)]
    one = [_tab("a", "/", "/", 4), _tab("b", "/merge", "/merge", 9)]
    assert _many([f"P.nextFront({json.dumps(tabs)}, 'b')", f"P.nextFront({json.dumps(tabs)}, 'a')",
                  f"P.nextFront({json.dumps(one)}, 'b')", f"P.nextFront({json.dumps(one[:1])}, 'a')"]) \
        == ["c", "b", "a", None]


def _nine(**over):
    tabs = [_tab(f"t{i}", f"/k{i}", f"/k{i}", 10 + i) for i in range(9)]
    for i, kw in over.items():
        tabs[int(i[1:])].update(kw)
    return tabs


def test_pick_rest_takes_oldest_clean_background_tab():
    tabs = _nine(t0={"dirty": True})                 # 가장 오래된 t0 은 쓰는 중, 앞 칸은 t1
    assert _call(f"P.pickRest({json.dumps(tabs)}, 't1', P.CAP)") == "t2"
    assert _call("P.CAP") == 8


def test_pick_rest_counts_only_live_tabs():
    eight = _nine()[:8]
    assert _call(f"P.pickRest({json.dumps(eight)}, 't7', P.CAP)") is None
    resting = _nine(t0={"rest": {"url": "/k0", "anchor": {"y": 0}, "open": []}})   # 살아 있는 칸은 8
    assert _call(f"P.pickRest({json.dumps(resting)}, 't8', P.CAP)") is None


def test_pick_rest_returns_null_when_every_other_tab_is_dirty():
    tabs = _nine(**{f"t{i}": {"dirty": True} for i in range(1, 9)})
    assert _call(f"P.pickRest({json.dumps(tabs)}, 't0', P.CAP)") is None


# ── anchorOf ──────────────────────────────────────────────────────────────────

_FAKE_DOC = r"""
/* 원소 하나 — attrs, 창 위에서 잰 머리(top), 부모, position. anchorOf 가 쓰는 만큼만 흉내 낸다 */
function mk(attrs, top, parent, pos) {
  return {attrs: attrs, parentElement: parent || null, top: top, pos: pos || 'static',
    getAttribute: function(k){ return this.attrs[k] == null ? null : this.attrs[k]; },
    getBoundingClientRect: function(){ return {top: this.top}; }};
}
/* hit(body, y) — 그 높이에서 맞은 원소 */
function doc(hit) {
  var body = mk({id: 'body-id'}, -500, null);
  return {body: body, documentElement: {clientWidth: 800},
          defaultView: {getComputedStyle: function(e){ return {position: e.pos}; }},
          elementFromPoint: function(x, y){ return hit(body, y); }};
}
"""


def _anchor(*cases):
    """`cases` — (hit 함수 몸, scrollY). 자리마다 `P.anchorOf` 값을 모은다."""
    js = ",".join("P.anchorOf(doc(function(b, y){" + body + "}), " + str(sy) + ")" for body, sy in cases)
    return _call("(function(){" + _FAKE_DOC + "return [" + js + "];})()")


def test_anchor_of_finds_id_then_iid_ancestor():
    assert _anchor(
        ("return mk({}, -4, mk({id: 'd7'}, -12, b));", 300),
        ("return mk({}, 0, mk({'data-iid': '20060'}, -30.4, b));", 640),
        ("return mk({id: 'a', 'data-iid': '3'}, -2, b);", 9),          # 한 원소에 둘 다면 id
        ("return mk({}, -8, b);", 120),                                # 표지 없음 — body 의 id 는 안 쓴다
        ("return null;", 50),
    ) == [{"id": "d7", "dy": 12, "y": 300}, {"iid": "20060", "dy": 30, "y": 640}, {"id": "a", "dy": 2, "y": 9},
          {"y": 120}, {"y": 50}]


def test_anchor_of_skips_empty_marks():
    """`id=""`·`data-iid=""` 는 돌려놓을 때 못 찾는다 — 그 위 조상의 표지를 쓴다."""
    assert _anchor(
        ("return mk({id: ''}, -3, mk({id: 'd7'}, -12, b));", 1),
        ("return mk({'data-iid': ''}, -3, mk({'data-iid': '5'}, -20, b));", 2),
        ("return mk({id: '', 'data-iid': '8'}, -6, b);", 3),
        ("return mk({id: '', 'data-iid': ''}, -6, b);", 4),
    ) == [{"id": "d7", "dy": 12, "y": 1}, {"iid": "5", "dy": 20, "y": 2}, {"iid": "8", "dy": 6, "y": 3}, {"y": 4}]


@pytest.mark.parametrize("pos", ["fixed", "sticky"])
def test_anchor_of_probes_below_pinned_heads(pos):
    """맨 위를 덮은 붙박이 원소는 건너뛰고 더 아래 줄을 본다. 붙박인지는 맞은 원소부터 본다 — 표지(바깥 절)는 안 붙박여도 맞은 것이
    그 안의 붙박이 머리면 그 높이에 놓인 행은 다른 것이다."""
    head = f"var s = mk({{id: 'sec'}}, -900, b); if (y < 48) return mk({{}}, 0, mk({{}}, 0, s, '{pos}'));"
    assert _anchor(
        (head + "return mk({}, 40, mk({id: 'row'}, 36, s));", 900),                                # 절 안 붙박이 머리 → 그 밑 행
        (f"return y < 160 ? mk({{}}, 0, mk({{id: 'bar'}}, 0, b, '{pos}')) : mk({{id: 'r9'}}, 150, b);", 70),   # 넷째 높이(160)까지 내려간다
        (f"return mk({{}}, 0, mk({{id: 'app'}}, 0, b, '{pos}'));", 70),                            # 온통 붙박이면 픽셀만
    ) == [{"id": "row", "dy": -36, "y": 900}, {"id": "r9", "dy": -150, "y": 70}, {"y": 70}]


def test_anchor_of_goes_down_past_gaps():
    """첫 높이가 빈 틈(바탕)이면 다음 높이를 본다 — 보는 높이는 1·48·96·160 이다."""
    assert _anchor(("return y < 96 ? b : mk({id: 'r'}, 90, b);", 10)) \
        == [{"id": "r", "dy": -90, "y": 10}]
    assert _call("(function(){" + _FAKE_DOC + "var ys = []; P.anchorOf(doc(function(b, y){ ys.push(y); return null; }), 0);"
                 "return ys;})()") == [1, 48, 96, 160]


def test_anchor_of_row_beats_its_group():
    """이슈 목록의 행은 `data-key` 만 든다 — 묶음(`wf-g-*`)이 아니라 행이 표지다. 묶음 머리를 맞혔어도 그 묶음 안 행이 아래 높이에 있으면 그 행이다."""
    # 높이마다 같은 원소여야 「그 묶음 안의 행」을 가른다 — 문서(body)에 한 번만 짓는다
    grp = "var g = b.g = b.g || mk({id: 'wf-g-wait'}, -400, b), row = g.row = g.row || mk({'data-key': 'issue-20071'}, -7, g);"
    assert _anchor(
        (grp + "return mk({}, -2, row);", 5),                                                    # 행 안을 맞힘
        (grp + "return y < 96 ? mk({}, -5, g) : mk({}, 80, row);", 6),                           # 묶음 머리·틈 → 셋째 높이의 행
        (grp + "return y < 96 ? mk({}, -5, g) : null;", 7),                                      # 행이 안 보이면 묶음
        ("return y < 48 ? mk({id: 'log3'}, -7, b) : mk({'data-key': 'other'}, 30, b);", 8),      # 남의 행은 앞 표지를 못 밀어낸다
        ("return mk({id: 'x', 'data-key': 'k', 'data-iid': '3'}, -2, b);", 9),                   # 한 원소에 셋이면 id
        ("return mk({'data-key': 'k', 'data-iid': '3'}, -2, b);", 10),
        ("return mk({'data-key': ''}, -2, mk({'data-key': 'k2'}, -9, b));", 11),
    ) == [{"key": "issue-20071", "dy": 7, "y": 5}, {"key": "issue-20071", "dy": 7, "y": 6}, {"id": "wf-g-wait", "dy": 400, "y": 7},
          {"id": "log3", "dy": 7, "y": 8}, {"id": "x", "dy": 2, "y": 9}, {"key": "k", "dy": 2, "y": 10}, {"key": "k2", "dy": 9, "y": 11}]


def test_anchor_el_finds_by_same_mark_without_building_selectors():
    """돌려놓을 원소는 적은 표지 그대로 찾는다 — 값을 선택자에 끼우지 않으므로 따옴표·대괄호·역슬래시가 든 값도 그 행이다."""
    odd = '"] , [data-key="issue-1\\'
    js = r"""
    var asked = [], rows = [mk({'data-key': 'issue-1'}, 0), mk({'data-key': ODD}, 0), mk({'data-iid': 'issue-1'}, 0), mk({'data-iid': '7'}, 0)];
    var d = {getElementById: function(id){ return id === 'log3' ? {attrs: {id: 'log3'}} : null; },
             querySelectorAll: function(sel){ asked.push(sel); var k = sel.slice(1, -1); return rows.filter(function(e){ return e.attrs[k] != null; }); }};
    function f(a){ var e = P.anchorEl(d, a); return e ? e.attrs : null; }
    return [[f({key: ODD, y: 1}), f({key: 'issue-1', y: 1}), f({iid: '7', y: 1}), f({id: 'log3', y: 1}), f({key: 'gone', y: 1}), f({y: 1}), f(null)],
            asked.filter(function(x, i){ return asked.indexOf(x) === i; }).sort()];
    """.replace("ODD", json.dumps(odd))
    got, asked = _call("(function(){" + _FAKE_DOC + js + "})()")
    assert got == [{"data-key": odd}, {"data-key": "issue-1"}, {"data-iid": "7"}, {"id": "log3"}, None, None, None]
    assert asked == ["[data-iid]", "[data-key]"]


# ── slot.js 폭 문턱 ────────────────────────────────────────────────────────────

def test_slot_js_moves_media_like_server():
    """칸 문서의 CSS(서버가 옮긴다)와 `matchMedia`(slot.js 가 옮긴다)가 다른 폭에서 갈리면 꼴과 동작이 어긋난다."""
    qs = [f"({k}-width:{w}px)" for w in (480, 560, 599, 700, 701, 767, 768, 899.98, 900, 1000, 1023, 1100, 1179, 1180, 1280, 1400, 1600, 2000)
          for k in ("min", "max")] + ["(max-width:1179px) and (pointer:coarse)", "(prefers-reduced-motion: reduce)"]
    got = _node("var asked=[],document={addEventListener:function(){},readyState:'loading'},location={href:'https://x/'};"
                "var window={matchMedia:function(q){asked.push(q);return {};}};" + str(ui.SLOT_JS)
                + f";{json.dumps(qs)}.forEach(function(q){{window.matchMedia(q);}});console.log(JSON.stringify(asked));")
    assert got == [ui.slot_css("@media " + q + "{")[len("@media "):-1] for q in qs]
