"""web/desk.js 의 칸 하나 꼴(solo, 이슈 #20445 판 2 작업 2) 순수 부분 — 지나온 화면의 차례에서 무엇을 걷나(`soloStep`), 누름이 새 화면인가
제자리인가 조각인가(`soloAct`), 어느 칸을 쉬게 하나(`soloRest`). `test_desk_js.py` 와 같은 방식으로 node 위에서 `window.wdDesk.pure` 만 부른다."""
import json

from tests.test_desk_js import _call, _many


def _t(id, inner=0, **kw):
    return {"id": id, "rest": None, "dirty": False, "inner": inner, **kw}


def _rest(tabs, front, cap=4):
    return f"P.soloRest({json.dumps(tabs)}, {json.dumps(front)}, {cap})"


# ── soloStep ──────────────────────────────────────────────────────────────────

def test_step_push_drops_what_was_ahead():
    """새 화면으로 가면 앞 칸 오른쪽(앞으로 갈 화면)을 걷는다 — 브라우저가 앞으로 기록을 지우는 것과 같다."""
    assert _many(['P.soloStep(["a","b","c","d"], "b", "push")', 'P.soloStep(["a","b"], "b", "push")', 'P.soloStep(["a"], "a", "push")']) == [
        {"keep": ["a", "b"], "drop": ["c", "d"]}, {"keep": ["a", "b"], "drop": []}, {"keep": ["a"], "drop": []}]


def test_step_swap_keeps_everything():
    """제자리에서 바꿔 싣기는 기록을 안 쌓는다 — 앞으로 갈 화면도 남는다."""
    assert _call('P.soloStep(["a","b","c"], "a", "swap")') == {"keep": ["a", "b", "c"], "drop": []}


def test_step_unknown_front_drops_nothing():
    """앞 칸을 모르면 아무것도 걷지 않는다 — 살아 있는 칸을 잘못 지우지 않게."""
    assert _many(['P.soloStep(["a","b"], "x", "push")', 'P.soloStep([], null, "push")']) == [
        {"keep": ["a", "b"], "drop": []}, {"keep": [], "drop": []}]


def test_step_does_not_touch_the_list():
    assert _call('(function(){ var a=["a","b","c"]; P.soloStep(a, "a", "push"); return a; })()') == ["a", "b", "c"]


# ── soloAct ───────────────────────────────────────────────────────────────────

def test_act_table():
    """같은 주소는 제자리, 조각만 다르면 칸 안 이동, 화면이 부른 `location.replace` 는 제자리, 그 밖은 새 화면."""
    rows = [("/issues", "/issues", "", "swap"), ("/issues?x=1", "/issues?x=1", "push", "swap"), ("/issues#a", "/issues#a", "", "swap"),
            ("/issues", "/issues#a", "", "hash"), ("/issues#a", "/issues#b", "push", "hash"), ("/d?x=1", "/d?x=1#L3", "", "hash"),
            ("/issues", "/decisions", "", "push"), ("/issues", "/issues?x=1", "", "push"), ("/issues?x=1", "/issues#a", "", "push"),
            ("/issues", "/decisions", "replace", "swap"), ("/issues/5", "/issues/5/talk", "", "push")]
    assert _many([f"P.soloAct({json.dumps(c)}, {json.dumps(u)}, {json.dumps(n)})" for c, u, n, _ in rows]) == [w for *_, w in rows]


def test_act_dropping_the_fragment_is_a_new_screen():
    """조각을 뗀 주소는 브라우저도 문서를 새로 받는다 — 제자리로 하면 `#iw=`·`#new` 를 띄운 채 쓰던 글이 사라지므로 새 화면으로 간다."""
    assert _call('P.soloAct("/issues#iw=5", "/issues", "")') == "push"


# ── soloRest ──────────────────────────────────────────────────────────────────

def test_rest_under_cap_is_null():
    tabs = [_t(c) for c in "abcd"]
    assert _many([_rest(tabs, "d"), _rest(tabs + [_t("e", rest={"url": "/"})], "d")]) == [None, None]


def test_rest_farthest_from_front_first():
    """앞 칸에서 먼 칸 먼저. 거리가 같으면 앞으로 갈 쪽(오른쪽) — 뒤로 가기가 더 잦다."""
    tabs = [_t(c) for c in "abcde"]
    assert _many([_rest(tabs, "e"), _rest(tabs, "a"), _rest(tabs, "b"), _rest(tabs, "c")]) == ["a", "e", "e", "e"]


def test_rest_prefers_panes_without_inner_history():
    """칸 안에서 쌓은 기록이 있는 칸은 걷으면 그 기록이 헛돈다 — 없는 칸이 먼저다. 모두 있으면 먼 것부터."""
    tabs = [_t("a", 2), _t("b"), _t("c", 1), _t("d"), _t("e")]
    assert _call(_rest(tabs, "e")) == "b"
    assert _call(_rest([_t(c, 1) for c in "abcde"], "e")) == "a"


def test_rest_skips_front_drafts_loading_and_sending():
    """앞 칸, 쓰던 글이 있는 칸, 싣는 중인 칸, 보내는 중인 칸은 쉬게 하지 않는다 — 모두 걸리면 상한을 넘긴 채 둔다."""
    tabs = [_t("a", dirty=True), _t("b", loading=True), _t("c", posts=1), _t("d", 3), _t("e")]
    assert _call(_rest(tabs, "e")) == "d"
    tabs[3]["dirty"] = True
    assert _call(_rest(tabs, "e")) is None


def test_caps():
    """살려 두는 칸은 앞 칸까지 넷이고, 탭 꼴의 여덟은 그대로다."""
    assert _many(["P.SOLO_CAP", "P.CAP"]) == [4, 8]


# ── soloDepth ─────────────────────────────────────────────────────────────────

def _win(index, *kids):
    """칸 창 대역 — `navigation.currentEntry.index` 와 안쪽 창(`w[0]`…·`length`)만 갖는다."""
    inner = "".join(f", {i}: {k}" for i, k in enumerate(kids))
    return f"{{navigation: {{currentEntry: {{index: {index}}}}}, length: {len(kids)}{inner}}}"


def test_depth_adds_up_the_frames_inside():
    """칸이 선 자리는 그 창과 안쪽 iframe(이슈 창)이 저마다 쌓고 선 자리의 합이다 — 안쪽의 안쪽도 센다."""
    assert _many([f"P.soloDepth({w})" for w in (
        _win(0), _win(2), _win(0, _win(2)), _win(1, _win(2), _win(0)), _win(1, _win(1, _win(3))))]) == [0, 2, 2, 3, 5]


def test_depth_counts_unreadable_windows_as_zero():
    """아직 문서가 없는 창(자리 없음·-1)과 다른 출처의 창은 0 이다 — 많이 세면 관제소 밖으로 나간다."""
    other = "{get navigation(){ throw new Error('cross-origin'); }, get length(){ throw new Error('cross-origin'); }}"
    assert _many([f"P.soloDepth({w})" for w in (
        "null", "{}", "{navigation: {currentEntry: null}, length: 0}", _win(-1), _win(1, other), _win(1, _win(-1), _win(2)))]) == [0, 0, 0, 0, 1, 3]
