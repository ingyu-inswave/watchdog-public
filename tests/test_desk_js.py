"""web/desk.js 순수 부분(이슈 #20088 판 1 작업 2) — 칸 열쇠·누름 규칙·상한·쉬는 칸 자리. node 위 최소 가짜 창으로
`window.wdDesk.pure` 만 부른다(test_fresh_js.py 와 같은 방식). DOM 연결은 작업 3 이 잰다. node 가 없으면 건너뛴다."""
import json
import re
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
    # 글은 표준 입력으로 — `-e` 한 인자는 128KiB(MAX_ARG_STRLEN)를 못 넘는데 desk.js 가 그만큼 컸다(#20156)
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var window = {};
"""


def _call(expr, base=""):
    pre = _HARNESS + f"window.WD_BASE = {json.dumps(base)};\n"
    return _node(pre + str(ui.PANE_JS) + "\n;\n" + str(ui.DESK_JS) + "\nvar P = window.wdDesk.pure;\nvar M = " + json.dumps(MENU)
                 + ";\nconsole.log(JSON.stringify(" + expr + "));")


def _many(exprs, base=""):
    """여러 식을 node 한 번으로 — 표 시험이 node 를 행마다 띄우지 않게."""
    return _call("[" + ",".join(exprs) + "]", base)


def _tab(id, key, url, seen, dirty=False, rest=None):
    return {"id": id, "key": key, "url": url, "seen": seen, "rest": rest, "dirty": dirty}


def test_desk_reuses_pane_parts():
    """판정은 공용 파일(`web/pane.js`) 하나에 산다 — 데스크톱 셸이 같은 함수를 다시 내 시험 식이 안 바뀐다(#20200 판 2 작업 2)."""
    names = ["keyOf", "apart", "labelOf", "anchorOf", "anchorEl"]
    assert _many([f"P.{n} === window.wdPane.pure.{n}" for n in names]) == [True] * 5
    assert ui.DESK_JS_URL and "function keyOf(" not in ui.DESK_JS and "function unwindCore(" in ui.PANE_JS


# ── apart ─────────────────────────────────────────────────────────────────────

def test_apart_matches_the_isolated_paths():
    """칸에 안 서는 주소 — 서버의 격리 경로(`relayproto.isolated_prefix`)와 사외 길 안내 주소(`/offsite/…`, 시안으로 넘어간다)."""
    import relayproto
    rows = ["/show/k1/p.html?x=1", "/show/k1/", "/show/k1", "/show", "/code/w/main/preview/a/b.html", "/code/w/a%2Fb/preview/x", "/code/w/main/blob/x",
            "/code/w/main/preview", "/screen/x/" + "a" * 40 + "/i.html", "/screen/x/abc/i.html", "/issues/5/report/7/a/p.html", "/issues/5/report/7",
            "/issues/5", "/", "/shows/a/b"]
    assert _many([f"P.apart({json.dumps(u)})" for u in rows]) == [relayproto.isolated_prefix(u) is not None for u in rows]
    assert _many(['P.apart("https://h/wd/show/k/p.html")', 'P.apart("/wd/offsite/http/h:8104/x")', 'P.apart("/wd/show")'], base="/wd") == [True, True, False]


# ── keyOf ─────────────────────────────────────────────────────────────────────

KEY_ROWS = [
    # 작업 1 `test_screen_key` 표 — 서버가 None 인 자리는 JS 쪽 대체 값(이슈 하위는 이슈 칸, 그 밖은 첫 마디)
    ("/issues/20060", "issue"),
    ("/issues/20060/talk", "issue"),
    ("/issues/20060/around", "issue"),
    ("/issues/20060/att/x", "issue"),
    ("/issues/20060/report/3", "issue"),
    ("/issues/20060/talk/x", "issue"),
    ("/issues", "/issues"),
    ("/", "/issues"),                    # 들머리 302 의 갈 곳(#20145 판 2) — 옛 `/` 칸이 이슈 칸과 갈리지 않게
    ("/infra/claude/x", "/infra/claude"),
    ("/infra", "/infra"),
    ("/ai/s/abc", "/ai"),
    ("/reports/5", "/reports"),
    ("/issuesx", "/issuesx"),
    # 판단 27 과 질의·조각 떼기
    ("/briefing/2026-12-08/open", "/briefing"),
    ("/search?q=x", "/search"),
    ("/?x=1", "/issues"),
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
    assert got == ["issue", "/issues", "/issues", "/merge", "/decisions"]
    # 접두가 경로 마디로만 떨어진다 — `/wd` 가 `/wdx` 를 먹지 않는다
    assert _call('P.keyOf("/wdx/a", M)', base="/wd") == "/wdx"


# ── labelOf ───────────────────────────────────────────────────────────────────

ROWS = [["/issues", "이슈", "sync"], ["/decisions", "결정", "call_split"], ["/", "지금", "radar"],
        ["/merge", "머지 큐", "account_tree"], ["/infra/claude", "Claude 계정", "person"], ["/infra", "현황", "monitoring"]]


def test_label_of_uses_menu_rows():
    r = json.dumps(ROWS, ensure_ascii=False)
    got = _many([f'P.labelOf("/issues/20060", {r})', f'P.labelOf("/issues/20060/talk", {r})', f'P.labelOf("/issues/20060/around#t=5", {r})',
                 f'P.labelOf("/issues?bucket=done", {r})', f'P.labelOf("/decisions/7", {r})',
                 f'P.labelOf("/infra/claude/x", {r})', f'P.labelOf("/?x=1", {r})', f'P.labelOf("/ai/s/abc", {r})'])
    assert got == ["#20060", "#20060", "#20060 둘레", "이슈", "결정", "Claude 계정", "이슈", "/ai/s/abc"]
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


def test_decide_menu_renews_a_stale_tab():                         # (g2) 이슈 #20515
    """메뉴로 부른 뒤 칸이 「새 변경」을 받았으면 다시 받기(renew)를 단다 — 쓰던 글이 있으면 안 단다. 메뉴 주소로 가는 링크는
    메뉴 누름이다(`isMenuPress`)."""
    stale = dict(_tab("t2", "/decisions", "/decisions", 3), news=True)
    got = _many([f"P.decide({json.dumps(t)}, 't1', {json.dumps(u)}, {json.dumps(h)}, M)" for t, u, h in [
        ([ISSUE, stale], "/decisions", "menu"),
        ([ISSUE, dict(stale, dirty=True)], "/decisions", "menu"),
        ([ISSUE, stale], "/decisions", "link"),
        ([ISSUE, dict(stale, news=False)], "/decisions", "menu")]])
    assert got == [{"act": "front", "id": "t2", "behind": False, "renew": True},
                   {"act": "front", "id": "t2", "behind": False},
                   {"act": "front", "id": "t2", "behind": False, "renew": True},
                   {"act": "front", "id": "t2", "behind": False}]


def test_decide_menu_on_front_tab_goes_to_first_screen():         # (h)
    tabs = [_tab("t1", "/merge", "/merge?x=1", 10)]
    assert _decide(tabs, "t1", "/merge", "menu") == {"act": "nav", "id": "t1", "behind": False}
    dirty = [_tab("t1", "/merge", "/merge?x=1", 10, dirty=True)]
    assert _decide(dirty, "t1", "/merge", "menu") == {"act": "new", "behind": False}


def test_decide_picks_most_recently_seen_tab_of_the_key():        # (i)
    tabs = [_tab("t0", "/merge", "/merge", 20), _tab("t1", "issue", "/issues/1", 5),
            _tab("t2", "issue", "/issues/2", 9), _tab("t3", "issue", "/issues/3", 7)]
    assert _decide(tabs, "t0", "/issues/2", "link") == {"act": "front", "id": "t2", "behind": False}
    assert _decide(tabs, "t0", "/issues/4", "link") == {"act": "new", "behind": False}   # 뒤 이슈 칸은 안 빌린다(결정 20156.14)


def test_decide_issue_screen_tabs_stay_in_front():                # (i2) 이슈 #20682
    """이슈 화면의 안쪽 탭(작업·내가 할 일·끝남·만든 순·스카이라인·최근 2주·전체 지도)은 주소의 칸 열쇠가 갈려도 앞 칸에서 바뀐다. 쓰던 글이 있으면 새 탭이다.
    그 열쇠의 다른 탭이 있어도 빌리지 않는다."""
    urls = ["/issues", "/issues?t=mine", "/issues?t=done", "/issues?view=made", "/skyline", "/river", "/map"]
    apart = ("/skyline", "/river", "/map")                                 # 칸 열쇠가 `/issues` 와 갈리는 주소
    other = _tab("t2", "/issues", "/issues?t=done", 3)
    pairs = [(a, b) for a in urls for b in urls if a != b]

    def front(url, dirty=False):
        return _tab("t1", url if url in apart else "/issues", url, 10, dirty=dirty)
    got = _many([f"P.decide({json.dumps(t)}, 't1', {json.dumps(b)}, 'link', M)"
                 for a, b in pairs for t in ([front(a)], [front(a), other], [front(a, True)])])
    for n, (a, b) in enumerate(pairs):
        stay, beside, dirty = got[n * 3:n * 3 + 3]
        assert stay["act"] in ("stay", "nav") and stay["id"] == "t1", (a, b, stay)
        assert beside["id"] == "t1", (a, b, beside)
        if a in apart or b in apart:                                  # 열쇠가 갈리는 짝
            assert dirty == {"act": "new", "behind": False}, (a, b, dirty)


PIC = _tab("t1", "issue", "/issues/20663/around#c=1,2,1&t=5", 10)


def test_decide_picture_opens_in_the_issue_tab():                 # (i5) 이슈 #20806 — 이슈에서 「그림으로 보기」
    """이슈 둘레는 이슈 탭 안에서 열린다. 같은 번호의 그림이나 이슈가 다른 탭에 있어도, 나란히 둔 묶음 안이어도 그렇다. 쓰던 글이 있으면 새 탭이다."""
    issue = _tab("t1", "issue", "/issues/20663", 10)
    stay = {"act": "stay", "id": "t1", "behind": False}
    assert _decide([issue], "t1", "/issues/20663/around", "link") == stay
    assert _decide([issue, _tab("t2", "issue", "/issues/20663/around", 3)], "t1", "/issues/20663/around", "link") == stay
    assert _decide([dict(issue, multi=True)], "t1", "/issues/20663/around", "link") == stay
    assert _decide([dict(issue, dirty=True)], "t1", "/issues/20663/around", "link") == {"act": "new", "behind": False}


def test_decide_picture_link_from_elsewhere_takes_no_issue_tab():
    """이슈 탭이 아닌 데서 부르면 뒤의 이슈 탭을 그림으로 바꾸지 않는다 — 그 이슈의 그림을 든 탭이 있으면 그것을, 없으면 새 탭이다."""
    home = _tab("t0", "/merge", "/merge", 20)
    assert _decide([home, _tab("t2", "issue", "/issues/20663", 3)], "t0", "/issues/20663/around", "link") == {"act": "new", "behind": False}
    assert _decide([home, PIC], "t0", "/issues/20663/around", "link") == {"act": "front", "id": "t1", "behind": False}


def test_decide_issue_and_its_picture_are_two_things():
    """그림 탭의 가운데를 #20195 로 옮겨도 #20195 의 이슈 탭과 섞이지 않는다. 그림에서 이슈를 열면 열어 둔 탭으로 가고, 없으면 그 자리에서 연다."""
    pic = dict(PIC, url="/issues/20195/around#c=1,2,1&t=20663")
    issue = _tab("t2", "issue", "/issues/20195", 3)
    assert _decide([pic, issue], "t1", "/issues/20195", "link") == {"act": "front", "id": "t2", "behind": False}
    assert _decide([pic], "t1", "/issues/20195", "link") == {"act": "stay", "id": "t1", "behind": False}
    assert _decide([_tab("t0", "/merge", "/merge", 20), pic], "t0", "/issues/20195", "link") == {"act": "new", "behind": False}
    # Ctrl+누름 — 이슈는 이슈끼리, 그림은 그림끼리 견준다(그림은 자리와 배율이 달라도 같은 그림이다)
    assert _decide([pic], "t1", "/issues/20195", "behind") == {"act": "new", "behind": True}
    assert _decide([issue], "t2", "/issues/20195/around", "behind") == {"act": "new", "behind": True}
    assert _decide([pic, issue], "t2", "/issues/20195/around", "behind") == {"act": "flash", "id": "t1"}


def test_top_address_keeps_the_picture():
    """위층 주소 — 그림은 자리(#)까지 그대로 적어 새로 읽어도 남는다. 셸 허용 목록 밖의 하위 주소만 그 이슈 상세다."""
    got = _many([f"P.topPath({json.dumps(u)})" for u in [
        "/issues/5/around#c=1,2,1&t=7", "/issues/5/talk", "/issues/5/report/3#x", "/issues/5#info", "/merge?x=1"]])
    assert got == ["/issues/5/around#c=1,2,1&t=7", "/issues/5/talk", "/issues/5", "/issues/5#info", "/merge?x=1"]


def test_decide_calendar_detail_stays_in_front():                  # (i3) 이슈 #20682(D17) — 일정의 「열기」
    plan = _tab("t1", "/plan", "/plan?view=week", 10)
    detail = _tab("t1", "/calendar", "/calendar/event/7", 10)
    assert _decide([plan], "t1", "/calendar/event/7", "link") == {"act": "stay", "id": "t1", "behind": False}
    assert _decide([detail], "t1", "/plan", "link") == {"act": "stay", "id": "t1", "behind": False}
    assert _decide([dict(plan, dirty=True)], "t1", "/calendar/event/7", "link") == {"act": "new", "behind": False}


def test_decide_menu_reuses_a_front_sub_screen_without_its_tab():  # (i4) 이슈 #20682 — 안쪽 화면으로 바꾼 칸에서 메뉴를 누른다
    sky = _tab("t1", "/skyline", "/skyline", 10)
    assert _decide([sky], "t1", "/issues", "menu") == {"act": "nav", "id": "t1", "behind": False}
    assert _decide([sky, _tab("t2", "/issues", "/issues?t=done", 3)], "t1", "/issues", "menu") == {"act": "front", "id": "t2", "behind": False}
    assert _decide([dict(sky, dirty=True)], "t1", "/issues", "menu") == {"act": "new", "behind": False}


def test_decide_behind_opens_new_behind_unless_open():            # (j) 판 1 판단 8 → 6.2 다시 연 판단 86: 열린 것은 깜빡이기만
    tabs = [ISSUE, _tab("t2", "/decisions", "/decisions", 3)]
    assert _decide(tabs, "t1", "/decisions/9", "behind") == {"act": "new", "behind": True}
    assert _decide(tabs, "t1", "/issues/1745", "behind") == {"act": "new", "behind": True}
    assert _decide(tabs, "t1", "/decisions", "behind") == {"act": "flash", "id": "t2"}
    assert _decide(tabs, "t1", "/issues/20060", "behind") == {"act": "flash", "id": "t1"}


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


def test_pick_rest_keeps_every_visible():
    tabs = _nine()
    got = _many([f"P.pickRest({json.dumps(tabs)}, ['t0', 't1', 't2'], P.CAP)", f"P.pickRest({json.dumps(tabs)}, 't0', P.CAP)",
                 f"P.pickRest({json.dumps(tabs)}, [], P.CAP)"])
    assert got == ["t3", "t1", "t0"]


# ── 나란히 보기(판 2) — 칸 자리 수 ─────────────────────────────────────────────────

URLS = {"a": "/issues/1/talk", "b": "/issues/2/talk", "c": "/issues/3/talk", "d": "/issues/4/talk", "m": "/merge"}


def _row(order, **seen):
    """탭 차례 글자열("mab")로 칸 목록을 짓는다. seen 을 안 주면 0 이다."""
    return [_tab(i, "/merge" if i == "m" else "issue", URLS[i], seen.get(i, 0)) for i in order]


def _pure(fn, *args):
    """부르고, 받은 값을 고치지 않았는지도 함께 본다."""
    got, same = _call("(function(){var a=" + json.dumps(args) + ", was=JSON.stringify(a), r=P." + fn
                      + ".apply(null, a);return [r, JSON.stringify(a)===was];})()")
    assert same, f"{fn} 이 받은 값을 고쳤다"
    return got


def test_fit_of_counts_whole_slots():
    assert _many([f"P.fitOf({w})" for w in (399, 400, 799, 800, 1199, 1200, 2400)]) == [1, 1, 1, 2, 2, 3, 3]
    assert _many(["P.fitOf(0)", "P.fitOf(undefined)", "P.MAX", "P.MIN_W"]) == [1, 1, 3, 400]


def test_seat_key_sees_issue_number_only_in_split():
    assert _many(['P.seatKey("/issues/12/talk?x=1", M, true)', 'P.seatKey("/issues/12#info", M, true)', 'P.seatKey("/issues/12", M, false)',
                  'P.seatKey("/issues/12", M)', 'P.seatKey("/issues?bucket=wait", M, true)', 'P.seatKey("/decisions/7", M, true)']) \
        == ["issue:12", "issue:12", "issue", "issue", "/issues", "/decisions"]
    assert _call('P.seatKey("/wd/issues/12", M, true)', base="/wd") == "issue:12"


# ── 묶음(#20156) ──────────────────────────────────────────────────────────────

def _G(*groups, away=None, cur=None):
    """_G("ab", "c") → [{"id": "g0", "ids": ["a","b"], "away": [], "cur": "a"}, {"id": "g1", ...}]"""
    away, cur = away or {}, cur or {}
    return [{"id": f"g{i}", "ids": list(s), "away": list(away.get(i, "")), "cur": cur.get(i, s[0])} for i, s in enumerate(groups)]


def _one(x):
    """gTidy 가 새로 짓는 낱탭 — id 는 'g'+탭 id."""
    return {"id": "g" + x, "ids": [x], "away": [], "cur": x}


def test_g_tidy_covers_every_tab_once():
    tabs = _row("abcd")
    assert _pure("gTidy", tabs, _G("ac")) == [{"id": "g0", "ids": ["a", "c"], "away": [], "cur": "a"}, _one("b"), _one("d")]
    assert _pure("gTidy", tabs, _G("ab", "bc")) == [{"id": "g0", "ids": ["a", "b"], "away": [], "cur": "a"},
                                                    {"id": "g1", "ids": ["c"], "away": [], "cur": "c"}, _one("d")]


def test_g_tidy_cuts_four_and_drops_unknown():
    tabs = _row("abcd")
    assert _pure("gTidy", tabs, _G("abcd")) == [{"id": "g0", "ids": ["a", "b", "c"], "away": [], "cur": "a"}, _one("d")]
    assert _pure("gTidy", tabs, _G("xa")) == [{"id": "g0", "ids": ["a"], "away": [], "cur": "a"}, _one("b"), _one("c"), _one("d")]
    assert _pure("gTidy", tabs, None) == [_one(x) for x in "abcd"]


def test_g_tidy_cleans_away_and_cur():
    G = [{"id": "g0", "ids": ["a", "b"], "away": list("aczcd"), "cur": "x"}, {"id": "g1", "ids": ["d", "m"], "away": [], "cur": "d"}]
    assert _pure("gTidy", _row("abcdm"), G) == [{"id": "g0", "ids": ["a", "b"], "away": ["c"], "cur": "a"}, _one("c"),
                                                {"id": "g1", "ids": ["d", "m"], "away": [], "cur": "d"}]


def test_g_num_counts_groups_only():
    G = _G("ab", "c", "de")
    assert _many([f"P.gNum({json.dumps(G)}, {i})" for i in range(3)]) == [1, 0, 2]
    assert _many([f"P.gAt({json.dumps(G)}, {json.dumps(x)})" for x in "acex"]) == [0, 1, 2, -1]


def test_g_step_wraps_and_returns_cur():
    G = _G("ab", "c", "de", cur={2: "e"})
    assert [_pure("gStep", G, "b", 1), _pure("gStep", G, "b", -1), _pure("gStep", G, "e", 1)] == ["c", "e", "a"]


def test_g_nth_and_nine():
    G = _G("ab", "c", "de", cur={2: "e"})
    assert [_pure("gNth", G, n) for n in (1, 2, 3, 9)] == ["a", "e", None, "e"]
    assert [_pure("gNth", _G("a", "b"), n) for n in (1, 9)] == [None, None]


def test_g_shown_narrow_keeps_front_and_recent():
    tabs, G = _row("abcd", a=1, b=3, c=2), _G("abc", "d")
    assert [_pure("gShown", tabs, G, "b", w) for w in (1600, 900, 500)] == [list("abc"), list("bc"), ["b"]]
    assert _pure("gShown", tabs, G, "d", 1600) == ["d"]


def test_g_shown_counts_the_empty_pane():
    """빈 칸(판단 116)은 G 에 없지만 셸이 '~pick' 탭으로 끼워 넘긴다 — 지금 칸이라 늘 서고, 좁을 때 셈에 든다(판단 114)."""
    tabs = _row("ab", a=1, b=3) + [{"id": "~pick", "seen": 99}]
    G = [{"id": "g0", "ids": ["a", "b", "~pick"], "away": [], "cur": "~pick"}]
    assert [_pure("gShown", tabs, G, "~pick", w) for w in (1600, 900)] == [["a", "b", "~pick"], ["b", "~pick"]]


def test_g_cands_away_then_talks_then_recent():
    tabs = _row("abcdm", a=0, b=0, c=9, d=1, m=20)
    G = _G("ab", "c", "d", "m", away={0: "d"})
    assert _pure("gCands", tabs, G, 0, "a") == ["d", "c", "m"]      # away 먼저, 그다음 대화, 그다음 누른 때
    assert _pure("gCands", tabs, G, 3, "m") == ["c", "d"]           # 지금 칸이 대화가 아니라 누른 때 차례


def test_g_open_at_right_of_current_group():
    G = _G("ab", "c")
    assert [_pure("gOpenAt", G, f) for f in ("a", "b", "c", None)] == [2, 2, 3, 3]


def _ids(G):
    return [g["ids"] for g in G]


def _multi(*a, **kw):
    """2~3칸 묶음에 든 탭 기록."""
    return {**_tab(*a, **kw), "multi": True}


# 판단 73·104·105(설계 5.3 표) — 한 자리 옮기기
def test_g_move_inside_swaps():
    got = _pure("gMove", _G("abc", "d"), "b", 1, 3)
    assert (_ids(got["G"]), got["what"], got["i"]) == ([list("acb"), ["d"]], "swap", 0)
    got = _pure("gMove", _G("abc", "d"), "b", -1, 3)
    assert (_ids(got["G"]), got["what"], got["i"]) == ([list("bac"), ["d"]], "swap", 0)


def test_g_move_past_edge_detaches_on_that_side():
    right = _pure("gMove", _G("abc", "d", cur={0: "c"}), "c", 1, 3)
    assert (_ids(right["G"]), right["what"], right["i"]) == ([["a", "b"], ["c"], ["d"]], "detach", 0)
    assert right["G"][0]["cur"] == "a" and right["G"][1] == _one("c")          # 뗀 칸이 cur 였으면 남은 첫 칸
    left = _pure("gMove", _G("abc", "d"), "a", -1, 3)
    assert (_ids(left["G"]), left["what"], left["i"]) == ([["a"], ["b", "c"], ["d"]], "detach", 1)   # i 는 뗀 뒤 자리
    assert left["G"][1]["id"] == "g0" and left["G"][1]["cur"] == "b" and left["G"][0] == _one("a")


def test_g_move_loose_attaches_to_room():
    got = _pure("gMove", _G("ab", "c", "d", away={0: "c"}), "c", -1, 3)
    assert (_ids(got["G"]), got["what"], got["i"]) == ([list("abc"), ["d"]], "attach", 0)
    assert got["G"][0]["away"] == [] and got["G"][0]["id"] == "g0"
    got = _pure("gMove", _G("c", "ab"), "c", 1, 3)
    assert (_ids(got["G"]), got["what"], got["i"]) == ([list("cab")], "attach", 0)
    assert got["G"][0]["id"] == "g1" and got["G"][0]["cur"] == "a"            # 받는 묶음의 id·cur 그대로(C11)


def test_g_move_full_and_edge_keep_g():
    G = _G("abc", "d")
    assert _pure("gMove", G, "d", -1, 3) == {"G": G, "what": "full", "i": 0}
    assert _pure("gMove", _G("ab", "c"), "c", -1, 2) == {"G": _G("ab", "c"), "what": "full", "i": 0}   # 칸 수 상한은 max
    two = _G("a", "b")
    assert _pure("gMove", two, "a", -1, 3) == {"G": two, "what": "edge", "i": -1}
    assert _pure("gMove", two, "b", 1, 3) == {"G": two, "what": "edge", "i": -1}


def test_g_move_between_loose_swaps_units():
    got = _pure("gMove", _G("a", "b", "cd", away={0: "b"}), "a", 1, 3)
    assert (_ids(got["G"]), got["what"], got["i"]) == ([["b"], ["a"], ["c", "d"]], "loose", -1)
    assert got["G"][1] == {"id": "g0", "ids": ["a"], "away": ["b"], "cur": "a"}   # 낱탭은 제 away 를 들고 간다


# 판단 102 — 메뉴 「묶음에서 떼기」·「묶음 n에 붙이기」
def test_g_detach_goes_right_of_group():
    got = _pure("gDetach", _G("abc", "d"), "a")
    assert _ids(got) == [["b", "c"], ["a"], ["d"]]
    assert got[0]["cur"] == "b" and got[1] == _one("a")
    assert _pure("gDetach", _G("abc", "d"), "d") == _G("abc", "d")
    # 그 탭 이름으로 지은 묶음(gTidy 가 'g'+첫 칸으로 짓는다)에서 떼도 묶음 id 가 겹치지 않는다 — 남는 묶음이 id 를 지킨다
    named = [{"id": "ga", "ids": ["a", "b"], "away": [], "cur": "a"}]
    assert [g["id"] for g in _pure("gDetach", named, "a")] == ["ga", "ga-1"]
    assert [g["id"] for g in _pure("gMove", named, "a", -1, 3)["G"]] == ["ga-1", "ga"]


def test_g_attach_at_end_or_slot():
    G = _G("ab", "c", "d", away={0: "cd"})
    got = _pure("gAttach", G, "d", 0)
    assert _ids(got) == [list("abd"), ["c"]] and got[0]["away"] == ["c"]
    assert _ids(_pure("gAttach", G, "d", 0, 1)) == [list("adb"), ["c"]]
    assert _ids(_pure("gAttach", _G("a", "bc"), "a", 1)) == [list("bca")]   # i 는 붙이기 전 자리
    assert _ids(_pure("gAttach", _G("a", "b"), "b", 0)) == [["a", "b"]]   # 낱탭 옆에 붙여 나란히 보기


# 판단 72(설계 5.4) — 칸 수 내리기
def test_g_shrink_oldest_out_in_tab_order():
    tabs, G = _row("abc", a=1, b=9, c=2), _G("abc")
    assert _pure("gShrink", tabs, G, 0, 2, "b") == [{"id": "g0", "ids": ["b", "c"], "away": ["a"], "cur": "b"}, _one("a")]
    assert _pure("gShrink", tabs, G, 0, 1, "b") == [{"id": "g0", "ids": ["b"], "away": ["c", "a"], "cur": "b"}, _one("a"), _one("c")]
    # 지금 칸이 그 묶음에 없으면 그 묶음의 cur 가 남는다
    assert _ids(_pure("gShrink", tabs, _G("abc", cur={0: "c"}), 0, 1, "x")) == [["c"], ["a"], ["b"]]


def test_g_shrink_then_cands_give_same_set():
    tabs = _row("abc", a=1, b=9, c=2)
    one = _pure("gShrink", tabs, _G("abc"), 0, 1, "b")
    assert set(_pure("gCands", tabs, one, 0, "b")[:2]) == {"a", "c"}


# 판단 83(설계 5.5) — 닫기
def test_g_drop_stays_in_group():
    tabs = _row("abcd", a=1, b=9, c=5, d=7)
    got = _pure("gDrop", tabs, _G("abc", "d", cur={0: "b"}), "b", "b")
    assert got["front"] == "c" and _ids(got["G"]) == [["a", "c"], ["d"]]      # d 가 더 최근이어도 같은 묶음
    assert got["G"][0]["cur"] == "c"
    got = _pure("gDrop", tabs, _G("abc", "d"), "d", "d")
    assert got["front"] == "b" and _ids(got["G"]) == [list("abc")]
    got = _pure("gDrop", tabs, _G("ab", "c", "d", away={0: "dc", 1: "d"}), "d", "a")
    assert got["front"] == "a" and [g["away"] for g in got["G"]] == [["c"], []]   # 모든 away 에서 빠진다
    assert _pure("gDrop", tabs[:1], _G("a"), "a", "a") == {"G": [], "front": None}


# 판단 74(설계 5.2, 10절 물음 1·2) — 이슈는 번호로 하나
def test_decide_issue_number_is_one_tab():
    t1 = _tab("t1", "issue", "/issues/1/talk", 10)

    def ask(url, t2):
        return _call(f'P.decide({json.dumps([t1, t2])}, "t1", {json.dumps(url)}, "link", M)')
    front, nav = ({"act": a, "id": "t2", "behind": False} for a in ("front", "nav"))
    assert ask("/issues/2/talk", _multi("t2", "issue", "/issues/2/talk", 3)) == front   # ① 먼저(시제품과 다르다, 물음 2)
    assert ask("/issues/2/talk", _multi("t2", "issue", "/issues/2", 3)) == nav
    assert ask("/issues/2/talk", _multi("t2", "issue", "/issues/2", 3, dirty=True)) == front
    assert ask("/issues/2", _multi("t2", "issue", "/issues/2/talk", 3)) == front          # 들머리는 있는 그대로
    assert ask("/issues/2#idec", _multi("t2", "issue", "/issues/2/talk", 3)) == nav


def test_decide_issue_not_open():
    def ask(*tabs):
        return _call(f'P.decide({json.dumps(list(tabs))}, "t1", "/issues/3/talk", "link", M)')
    new = {"act": "new", "behind": False}
    assert ask(_tab("t1", "issue", "/issues/1/talk", 10)) == {"act": "stay", "id": "t1", "behind": False}
    assert ask(_tab("t1", "issue", "/issues/1/talk", 10, dirty=True)) == new
    inner = _multi("t1", "issue", "/issues/1/talk", 10)
    assert ask(inner) == new
    other = _multi("t4", "issue", "/issues/6", 9)                              # 묶음 안 칸은 빌리지 않는다
    # 뒤의 깨끗한 낱탭 이슈 칸도 빌리지 않는다(결정 20156.14 — 열어 둔 이슈가 말없이 빠지지 않는다)
    assert ask(inner, _tab("t3", "issue", "/issues/5", 4), other) == new
    assert ask(inner, _tab("t3", "issue", "/issues/5", 4, dirty=True), other) == new
    listing = _tab("t1", "/issues", "/issues", 10)                             # 이슈 목록에서 안 연 이슈를 연다(독립 확인 회차 2 재현)
    assert ask(listing, _tab("t3", "issue", "/issues/20080", 4)) == new


def test_decide_front_dirty_same_number_stays_put():
    def ask(t1):
        return _call(f'P.decide({json.dumps([t1])}, "t1", "/issues/1#idec", "link", M)')
    assert ask(_tab("t1", "issue", "/issues/1/talk", 10, dirty=True)) == {"act": "front", "id": "t1", "behind": False}
    assert ask(_tab("t1", "issue", "/issues/1/talk", 10)) == {"act": "stay", "id": "t1", "behind": False}
    assert ask(_multi("t1", "issue", "/issues/1/talk", 10)) == {"act": "stay", "id": "t1", "behind": False}


# 판단 86(설계 5.2 1항) — 뒤에 열기
def test_decide_behind_flashes_open_one():
    tabs = [_tab("t1", "issue", "/issues/1/talk", 10), _multi("t2", "issue", "/issues/2", 3), _tab("t3", "/merge", "/merge", 2)]

    def ask(url):
        return f'P.decide({json.dumps(tabs)}, "t1", {json.dumps(url)}, "behind", M)'
    behind = {"act": "new", "behind": True}
    assert _many([ask(u) for u in ("/issues/2/talk", "/issues/1", "/issues/9", "/merge", "/merge?x=1")]) \
        == [{"act": "flash", "id": "t2"}, {"act": "flash", "id": "t1"}, behind, {"act": "flash", "id": "t3"}, behind]


# 판단 77(설계 5.6) — 쉬게 할 칸: 본 때(뒤에 막 연 칸은 연 때), 누른 때, 탭 줄 오른쪽 차례
def test_pick_rest_uses_seen_time_then_press_then_right():
    tabs = _nine(**{f"t{i}": {"saw": 9} for i in range(9)})
    tabs[5]["saw"] = 1
    assert _call(f"P.pickRest({json.dumps(tabs)}, 't0', P.CAP)") == "t5"
    same = _nine(**{f"t{i}": {"saw": 9, "seen": 5} for i in range(9)})
    assert _call(f"P.pickRest({json.dumps(same)}, 't0', P.CAP)") == "t8"
    same[8]["dirty"] = True
    assert _call(f"P.pickRest({json.dumps(same)}, 't0', P.CAP)") == "t7"
    born = _nine(**{f"t{i}": {"saw": 9} for i in range(9)})
    born[1].update(saw=0, born=20)                     # 본 적 없어도 막 연 칸은 늦게 고른다
    assert _call(f"P.pickRest({json.dumps(born)}, 't0', P.CAP)") == "t2"


# 판단 82(설계 3.4) — 판 번호 1 기록의 고른 칸은 한 묶음이다. 좁은 창에서는 고른 칸이 away 앞에 물러나 있다
def test_g_from_old_wide_and_narrow():
    tabs = _row("abcd")
    wide = _pure("gFromOld", tabs, {"want": 3, "vis": list("abc"), "away": []})
    assert _ids(wide) == [list("abc"), ["d"]] and wide[0]["away"] == []
    narrow = _pure("gFromOld", tabs, {"want": 3, "vis": ["b"], "away": list("cad")})
    assert _ids(narrow) == [list("abc"), ["d"]] and narrow[0]["away"] == ["d"]
    apart = _pure("gFromOld", _row("adbc"), {"want": 3, "vis": list("abc"), "away": []})   # 떨어진 칸은 첫 칸 자리에 모인다
    assert _ids(apart) == [list("abc"), ["d"]]
    lone = _pure("gFromOld", tabs, {"want": 2, "vis": ["a"], "away": []})        # 고른 칸이 하나뿐 — 모두 낱탭
    assert _ids(lone) == [[x] for x in "abcd"]
    assert _ids(_pure("gFromOld", tabs, {"want": 1, "vis": ["b"], "away": ["c"]})) == [[x] for x in "abcd"]
    assert _pure("gFromOld", tabs, {"want": 1, "vis": ["b"], "away": ["c"]})[1]["away"] == ["c"]   # 지금 칸 낱탭의 away
    for bad in ({"want": "x", "vis": 3, "away": "y"}, None):
        assert _pure("gFromOld", tabs, bad) == [_one(x) for x in "abcd"], bad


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


def test_shell_names_are_declared_once():
    """셸 스크립트는 한 함수 안이라 같은 이름을 두 번 선언하면 뒤엣것이 조용히 덮는다 — `var shut` 하나가 칸 닫기 `shut(id)` 를 죽였다(#20148)."""
    import collections
    import re
    names = []
    for ln in ui.DESK_JS.splitlines():
        if m := re.match(r"  function (\w+)\(", ln):
            names.append(m[1])
        elif ln.startswith("  var "):
            names += re.findall(r"(?:^  var |, )(\w+)(?==|,|;)", re.sub(r"/\*.*?\*/|'[^']*'|\{.*?\}|\[.*?\]|\(.*?\)", "0", ln))
    assert len(names) > 100
    assert [n for n, c in collections.Counter(names).items() if c > 1] == []


# ── 저장된 칸 목록 되살리기(#20145 판 2 Review Focus 1) ──────────────────────────────────────────────────────────
# 옛 「지금」(`/`) 칸은 열쇠가 '/issues' 다(keyOf). 저장 목록에 `/` 와 `/issues` 가 함께 있으면 이슈 칸 하나만 되살린다 — 먼저 온 쪽의
# 자리·상태를 둔다. 같은 열쇠라도 옛 `/` 가 끼지 않은 칸들(이슈 칸 여럿·쓰던 글 때문에 둘로 연 같은 화면)은 그대로 둔다.

def _restored_ids(expr):
    return [t["id"] for t in _call(expr)]


def test_restorable_merges_retired_root_into_the_issues_tab():
    root, issues = _tab("t1", "/", "/", 1), _tab("t2", "/issues", "/issues?view=made", 2)
    assert _restored_ids(f"P.restorable({json.dumps([root, issues])}, M)") == ["t1"]
    assert _restored_ids(f"P.restorable({json.dumps([issues, root])}, M)") == ["t2"]


def test_restorable_keeps_a_lone_retired_root():
    assert _restored_ids(f"P.restorable({json.dumps([_tab('t1', '/', '/', 1), _tab('t2', '/plan', '/plan', 2)])}, M)") == ["t1", "t2"]


def test_restorable_keeps_same_key_tabs_without_the_root():
    tabs = [_tab("t1", "issue", "/issues/7", 1), _tab("t2", "issue", "/issues/8/talk", 2),
            _tab("t3", "/plan", "/plan", 3), _tab("t4", "/plan", "/plan?view=week", 4, dirty=True)]
    assert _restored_ids(f"P.restorable({json.dumps(tabs)}, M)") == ["t1", "t2", "t3", "t4"]


def test_restorable_drops_bad_records_and_duplicate_ids():
    tabs = [None, {"id": "t1"}, _tab("t2", "/plan", "/plan", 1), _tab("t2", "/plan", "/plan?x=1", 2)]
    assert _restored_ids(f"P.restorable({json.dumps(tabs)}, M)") == ["t2"]


# ── 조수 칸 걷기(이슈 #20243 판단 14) — 지금 칸을 덮던 조수 칸(#20111 판 3)은 걷혔다. 조수는 창(web/secwin.js)이 맡는다 ──────────────

def test_no_sec_row_in_the_tab_list():
    """탭 목록·칸 기록에 조수 칸 행(`sec: true`)이 없다 — 덮개(`L.cover`)·조수 칸을 뺀 셈(`bare`·`lead`·`secCover`·`gDropSec`·`gTidySec`·
    `tabsAt`)이 순수 판정에서도 셸에서도 빠졌다. 칸 기록(`wdDesk.tabs`)과 저장 꼴에 `sec` 칸이 없다."""
    names = _call("Object.keys(P)")
    for gone in ("bare", "lead", "secCover", "gDropSec", "gTidySec", "tabsAt", "secBack", "isSecPath", "SEC"):
        assert gone not in names, gone
    src = re.sub(r"/\*.*?\*/", "", ui.DESK_JS, flags=re.S)
    assert not re.search(r"bare\(|secCover|gDropSec|gTidySec|L\.cover|\bSEC\b|sec:!!t\.sec|cover:L\.cover", src)


def test_restorable_drops_an_old_sec_row():
    """옛 셸이 적은 조수 칸 행(id `sec`, 덮던 칸)은 읽을 때 버린다 — 되살리면 이름 없는 보통 칸이 하나 선다."""
    old = _tab("sec", "/secretary", "/secretary/5", 9)
    marked = {**_tab("t3", "/merge", "/merge", 4), "sec": True}
    tabs = [_tab("t1", "/issues", "/issues", 1), old, _tab("t2", "/plan", "/plan", 2), marked]
    assert _restored_ids(f"P.restorable({json.dumps(tabs)}, M)") == ["t1", "t2"]


def test_layout_is_the_group_without_a_cover():
    """지금 묶음의 배치(gLay)는 묶음과 폭만으로 선다 — 앞 배치의 덮개를 물려받지 않는다."""
    tabs = _row("abc", a=1, b=5, c=2)
    G = _G("abc")
    assert _pure("gLay", tabs, G, "b", {"want": 3, "vis": ["a", "b", "c"], "away": [], "cover": "b"}, 2400) == \
        {"want": 3, "vis": ["a", "b", "c"], "away": []}
    assert _call('P.spotOf({"vis":["a","b"]}, {id:"b"})') == 1 and _call('P.spotOf({"vis":["a"]}, {id:"z"})') == -1


def test_secretary_address_reads_as_an_issue_talk():
    """`/secretary/<n>` 은 이슈 대화와 같은 화면이다(결정 12) — 탭 이름·대화 판정이 이슈 대화로 알아본다. 조수 대화는 보통 칸에 선다."""
    r = json.dumps(ROWS, ensure_ascii=False)
    got = _many([f'P.labelOf("/secretary/9", {r})', 'P.isTalk({url:"/secretary/9"})', 'P.isTalk({url:"/secretary/9?x=1"})',
                 'P.isTalk({url:"/secretary/start"})', 'P.isTalk({url:"/secretary"})'])
    assert got == ["#9", True, True, False, False]


# ── turnWhy(#20156 판 2) ──────────────────────────────────────────────────────

def test_turn_why_table():
    """뒤 대화 칸의 까닭 — 회차 바뀜, 끝남, 멈춤, 새 줄 차례. 적어 둔 값이 없으면 말하지 않고, 답에 없는 이슈(null)는 끝난 것이다."""
    a = {"sid": "aaaaaaaa", "state": "run", "n": 5}
    rows = [
        (a, {**a, "sid": "bbbbbbbb", "state": "end", "n": 9}, "새 회차가 떴다"),
        (a, {**a, "state": "end", "n": 9}, "세션이 끝났다"),
        (a, {**a, "state": "halt", "n": 9}, "멈췄다"),
        (a, {**a, "n": 7}, "새 줄 2개"),
        (a, {**a, "state": "wait"}, ""),
        (None, a, ""),
        (a, None, "세션이 끝났다"),
    ]
    assert _many([f"P.turnWhy({json.dumps(w)},{json.dumps(n)})" for w, n, _ in rows]) == [r for _, _, r in rows]
    # 이미 끝났거나 멈춘 채면 같은 낱말을 다시 말하지 않는다 — 줄이 늘었으면 그것을
    e, h = {**a, "state": "end"}, {**a, "state": "halt"}
    assert _many([f"P.turnWhy({json.dumps(e)},null)", f"P.turnWhy({json.dumps(h)},{json.dumps(h)})",
                  f"P.turnWhy({json.dumps(h)},{json.dumps({**h, 'n': 6})})"]) == ["", "", "새 줄 1개"]


def test_turn_step_takes_a_baseline_when_nothing_is_marked():
    """뒤 대화 칸의 한 걸음 — 적어 둔 값이 없으면(셸이 새로 읽혔거나 뒤에서 열린 칸) 이번 지도 값을 기준으로 적고 말하지 않는다.
    다음 지도에서 n 이 2 늘면 「새 줄 2개」. 기준 지도에 없는 이슈는 끝난 값(END)을 기준으로 적는다 — 그 뒤 끝났다고 다시 말하지 않는다."""
    a = {"sid": "aaaaaaaa", "state": "wait", "n": 5}
    end = {"sid": "", "state": "end", "n": 0}
    got = _many([f"P.turnStep(null,{json.dumps(a)})",
                 f"P.turnStep(P.turnStep(null,{json.dumps(a)}).mark,{json.dumps({**a, 'n': 7})})",
                 "P.turnStep(null,null)",
                 "P.turnStep(P.turnStep(null,null).mark,null)",
                 f"P.turnStep({json.dumps(a)},{json.dumps(a)})"])
    assert got == [{"mark": a, "why": ""}, {"mark": a, "why": "새 줄 2개"}, {"mark": end, "why": ""}, {"mark": end, "why": ""},
                   {"mark": a, "why": ""}]


def test_downloading_reads_empty_download_request_as_download():
    """값 없는 `<a download>` 의 navigate 는 downloadRequest 가 빈 글이다(#20273) — 참거짓으로 읽으면 「내려받기 아님」이 되어
    칸 이동으로 막히고 파일이 안 받아진다. null·undefined 만 내려받기 아님이다(`web/stage.js` 와 같은 판정)."""
    got = _many(['P.downloading({downloadRequest:""})', 'P.downloading({downloadRequest:"a.txt"})',
                 'P.downloading({downloadRequest:null})', 'P.downloading({})'])
    assert got == [True, True, False, False]


def test_navigate_handler_uses_downloading_not_truthiness():
    """칸 문서의 navigate 처리기가 downloadRequest 를 참거짓으로 읽지 않는다(#20273) — 두 자리 모두 downloading(e) 로 가른다."""
    src = str(ui.DESK_JS)
    assert "!e.downloadRequest" not in src and "||e.downloadRequest" not in src
    assert src.count("downloading(e)") >= 2


# ── 따로 창(이슈 #20297 작업 8) — 한꺼번에 닫기 후보·창 이름 열쇠 ─────────────────────

def test_bulk_pick():
    tabs = [_tab("a", "issue", "/issues/1", 1), _tab("b", "/inbox", "/inbox", 2), _tab("c", "/infra", "/infra", 3), _tab("d", "/docs", "/docs", 4)]
    G = [{"id": "g1", "ids": ["a"], "cur": "a", "away": []}, {"id": "g2", "ids": ["b", "c"], "cur": "b", "away": []},
         {"id": "g3", "ids": ["d"], "cur": "d", "away": []}]
    r = _many([f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'b', 'others', ['c'])",
               f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'b', 'right', [])",
               f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'd', 'right', [])",
               f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'b', 'group', [])"])
    assert r == [{"ids": ["a", "d"], "kept": 1}, {"ids": ["c", "d"], "kept": 0}, {"ids": [], "kept": 0}, {"ids": ["c", "b"], "kept": 0}]


def test_bulk_pick_keeps_last_tab():          # 살필 곳 3
    tabs = [_tab("a", "/inbox", "/inbox", 1), _tab("b", "/infra", "/infra", 2)]
    G = [{"id": "g1", "ids": ["a", "b"], "cur": "a", "away": []}]
    assert _call(f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'a', 'group', [])") == {"ids": ["b"], "kept": 0}
    assert _call(f"P.bulkPick({json.dumps(tabs)}, {json.dumps(G)}, 'a', 'group', ['b'])") == {"ids": ["a"], "kept": 1}
    assert _call(f"P.bulkPick({json.dumps(tabs[:1])}, {json.dumps([G[0] | {'ids': ['a']}])}, 'a', 'others', [])") == {"ids": [], "kept": 0}


def test_pop_key_matches_server_screen_key():
    """창으로 떼기의 창 이름 열쇠 — 서버 `desk.screen_key` 와 같아야 머리 「따로 열기」와 같은 이름 창을 다시 잡는다."""
    menu = [m[0] if isinstance(m, (list, tuple)) else m for m in MENU]
    paths = ["/issues/20060", "/issues/20060/talk", "/issues/20060/around", "/issues/20060/around.json", "/issues/7/report/3", "/inbox",
             "/river", "/map", "/skyline", "/map.json", "/river/x",
             "/secretary/9"] + [p for p in menu if p != "/"][:4]
    got = _many([f"P.popKey({json.dumps(p)}, M)" for p in paths])
    assert got == [desk.screen_key(p, menu) for p in paths]


def test_rail_lights_the_issue_row_for_every_issue_tab():
    """주소가 다른 이슈 탭(최근 2주·전체 지도·스카이라인)이 앞이면 레일의 「이슈」 줄이 켜진다(#20906) — 표는 서버와 같다."""
    keys = ["issue", "/issues", *desk._ISSUE_TABS]
    got = _many([f"P.railKey(P.keyOf({json.dumps(k if k != 'issue' else '/issues/7')}, M))" for k in keys] + ["P.railKey('/merge')", "P.railKey('/mapx')"])
    assert got == ["/issues"] * len(keys) + ["/merge", "/mapx"]


def test_tab_menu_has_detach_and_bulk_close():
    js = ui.DESK_JS
    body = js[js.index("function menuItems(id){"):js.index("function unjoin(id){")]
    order = ["'창으로 떼기'", "'닫기'", "'다른 칸 모두 닫기'", "'오른쪽 칸 모두 닫기'", "'이 묶음 닫기'", "'따로 창 모두 닫기'"]
    at = [body.index(x) for x in order]
    assert at == sorted(at)
    for why in ("'칸이 하나뿐이다 — 머리의 따로 열기를 쓴다'", "'다른 칸이 없다'", "'오른쪽에 칸이 없다'", "'열린 따로 창이 없다'"):
        assert why in body
    assert "'쓰던 글이 있는 칸이다 — 창으로 떼면 그 글은 따로 창으로 옮겨지지 않는다'" in js and "'창을 띄우지 못했다 — 브라우저가 팝업을 막았다'" in js
    assert "{type:'close-all', base:base()}" in js and "{type:'pop-ask', base:base()}" in js


def test_close_pops_counts_blocked_windows_apart():
    """「따로 창 모두 닫기」 — 쓰던 글로 남은 창(`why:'typing'`)과 스크립트가 닫지 못한 창(`why:'blocked'`)을 따로 센다(머지 전 리뷰 4)."""
    js = ui.DESK_JS
    body = js[js.index("function closePops(){"):js.index("function unjoin(id){")]
    assert "m.why==='blocked'" in body and "'닫을 수 없는 창 '" in body


def test_detach_closes_tab_only_when_window_shows_it():
    """창으로 떼기 — 같은 이름 따로 창이 다른 화면을 들고 쓰던 글이 있으면(`wdPopout.open` 의 how 가 `kept`) 칸을 두고 알린다(이슈 #20297 리뷰 1)."""
    js = ui.DESK_JS
    body = js[js.index("function detach(id){"):js.index("function closeMany(id, which){")]
    assert "r.how!=='kept'" in body and "close(id)" in body
    assert "'같은 화면의 따로 창에 쓰던 글이 있어 떼지 않았다'" in body


def test_count_key_reads_alt_shift_digit():
    """이슈 #20485 1-4 — Alt+Shift+1·2·3 은 지금 묶음의 칸 수다. 글쇠 자리로 읽고(Shift 면 `key` 는 `!`·`@`·`#`), Alt+숫자(묶음 오가기)·
    Ctrl+숫자(칸 고르기)·4 이상은 아니다."""
    def e(code, **kw):
        return {"code": code, "altKey": False, "shiftKey": False, "ctrlKey": False, "metaKey": False, **kw}
    alt = {"altKey": True, "shiftKey": True}
    rows = [(e("Digit1", **alt), 1), (e("Digit2", **alt), 2), (e("Digit3", **alt), 3), (e("Digit4", **alt), 0), (e("Digit1", altKey=True), 0),
            (e("Digit1", ctrlKey=True), 0), (e("Digit1", ctrlKey=True, **alt), 0), (e("Digit1", metaKey=True, **alt), 0), (e("KeyA", **alt), 0)]
    assert _many([f"P.countKey({json.dumps(x)})" for x, _ in rows]) == [n for _, n in rows]


def test_shell_layer_esc_turn():
    """이슈 #20485 1-2 — 초점이 칸 안에 있는 Esc 의 차례. 셸 층이 열려 있고 칸 안에 열린 층이 없으면 화면보다 먼저(capture) 셸 층을 닫는다.
    칸 안에 층이 있으면 그 층에 맡기고, 그 층이 Esc 를 안 받고 흘렸으면(bubble) 그때 닫는다."""
    rows = [({"shell": 1, "pane": 0}, True), ({"shell": 1, "pane": 1}, False), ({"shell": 0, "pane": 0}, False),
            ({"shell": 1, "pane": 1, "late": 1}, True), ({"shell": 1, "pane": 1, "late": 1, "eaten": 1}, False),
            ({"shell": 1, "pane": 0, "eaten": 1}, False), ({"shell": 0, "pane": 1, "late": 1}, False)]
    assert _many([f"P.escTurn({json.dumps(x)})" for x, _ in rows]) == [w for _, w in rows]


# ── 보던 차례(이슈 #20682) — note·seek ─────────────────────────────────────────

def _pl(id, d, u):
    return {"id": id, "d": d, "u": u}


NAV = [_pl("t1", 0, "/issues"), _pl("t2", 0, "/decisions"), _pl("t2", 1, "/decisions?y=1"), _pl("t3", 0, "/merge")]


def _note(V, at, place, how):
    return f"P.note({json.dumps(V)}, {at}, {json.dumps(place)}, {json.dumps(how)})"


def _seek(V, i, dir, here, live):
    return f"P.seek({json.dumps(V)}, {i}, {dir}, {json.dumps(here)}, function(p){{ return {json.dumps(live)}.indexOf(p.id) >= 0; }})"


def test_note_pushes_swaps_and_keeps():
    new = _pl("t4", 0, "/plan")
    go, cut, swap, same, first = _many([
        _note(NAV, 3, new, "go"), _note(NAV, 1, new, "go"), _note(NAV, 1, new, "swap"), _note(NAV, 3, dict(NAV[3]), "go"), _note([], 0, new, "swap")])
    assert go == {"V": NAV + [new], "at": 4, "push": True}
    assert cut == {"V": NAV[:2] + [new], "at": 2, "push": True}, "뒤로 온 뒤 새로 가면 앞쪽이 잘린다"
    assert swap == {"V": [NAV[0], new] + NAV[2:], "at": 1, "push": False}, "바꿔 적으면 앞쪽이 남는다"
    assert same == {"V": NAV, "at": 3, "push": False}, "같은 자리는 쌓지 않는다"
    assert first == {"V": [new], "at": 0, "push": False}


def test_note_depth_is_part_of_the_place():
    """같은 탭·같은 주소라도 겹침이 하나 더 서 있으면 다른 자리다."""
    assert _call(_note(NAV, 3, _pl("t3", 1, "/merge"), "go"))["push"] is True


def test_seek_skips_closed_tabs_and_the_same_place():
    every = ["t1", "t2", "t3"]
    assert _many([
        _seek(NAV, 2, -1, NAV[3], every),                       # 바로 앞
        _seek(NAV, 2, -1, NAV[3], ["t1", "t3"]),                # 닫힌 t2 두 자리를 건너뛴다
        _seek(NAV, 1, -1, NAV[1], every),                       # 지금과 같은 자리는 건너뛴다
        _seek(NAV, 2, -1, NAV[3], ["t3"]),                      # 뒤로 갈 산 자리가 없다
        _seek(NAV, 1, 1, NAV[0], every),                        # 앞으로
        _seek(NAV, 1, 1, NAV[0], ["t1", "t3"]),
        _seek(NAV, 1, 1, NAV[0], ["t1"]),                       # 앞으로 없으면 V.length
        _seek(NAV, -1, -1, NAV[0], every),
    ]) == [2, 0, 0, -1, 1, 3, 4, -1]


# ── 글 칸(이슈 #20680) ─────────────────────────────────────────────────────────

def test_shell_never_takes_letters_typed_into_a_field():
    """셸 문서의 글 칸(새 이슈 창)에 친 글자가 단축키로 먹히던 것 — 판정은 키 바탕(`_kb0.isEdit`)과 같은 답이고, 글자를 받는 자리들보다 먼저 선다."""
    els = [("INPUT", "text"), ("INPUT", "checkbox"), ("INPUT", "radio"), ("TEXTAREA", ""), ("SELECT", ""), ("DIV", "edit"), ("BUTTON", "")]
    js = "[" + ",".join(
        f"P.writes({{tagName: {json.dumps(t)}, type: {json.dumps(k)}, closest: function(){{ return "
        f"{'null' if t == 'BUTTON' else 'this'}; }}}})" for t, k in els) + ", P.writes(null)]"
    assert _call(js) == [True, False, False, True, True, True, False, False]
    # 셸 문서는 키 바탕을 안 실어 규칙이 두 벌이다 — 고르는 글자와 뺄 종류가 같아야 한다
    for bit in ("input,textarea,select,[contenteditable]", "/^(checkbox|radio)$/i"):
        assert bit in ui.DESK_JS and bit in ui.KBDBASE_JS
    keys = ui.DESK_JS[ui.DESK_JS.index("function shellKeys("):]
    guard = keys.index("if(!mod&&!e.altKey&&writes(e.target))return;")
    assert guard < keys.index("if(c==='s'") < keys.index("var fwd=")


def test_icon_rail_has_no_rename_button():
    """아이콘만인 레일 두 폭 모두 이름 바꾸기 단추를 안 그린다 — 그리면 아이콘을 통째로 덮어 그 화면을 누를 수 없다(이슈 #20680)."""
    mid = ui.DESK_CSS[ui.DESK_CSS.index("@media (min-width:768px) and (max-width:1179px)"):]
    assert "body.desk:where(:not([data-desk-solo])) .dren{display:none}" in mid
    assert "html.navfold .dren{display:none}" in ui.SHELL_CSS


def test_the_picture_writing_its_own_place_is_not_a_step():
    """그림은 서기 전에 제 주소에 자리를 적는다 — 그 주소 바뀜을 떠난 것으로 세면 뒤로 한 번이 같은 그림에서 헛돈다(#20806)."""
    got = _many([f"P.sameAround({json.dumps(a)}, {json.dumps(b)})" for a, b in [
        ("/issues/5/around", "/issues/5/around#c=1,2,1"), ("/issues/5/around", "/issues/6/around"), ("/issues/5", "/issues/5/around"),
        ("/issues/5", "/issues/5#info"), ("/merge", "/merge")]])
    assert got == [True, False, False, False, False]
