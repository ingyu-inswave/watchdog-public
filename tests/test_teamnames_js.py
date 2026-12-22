"""web/mymenu.js 의 팀 이름 몫(이슈 #20622 작업 5) — node 로 순수 함수를 재고, 서버 `mymenu`·`mymenu_page`·`teamnames_view` 와 같은 입력에 같은 답을 내는지 짝을 잰다.

판정을 두 벌 두는 까닭은 화면이 저장 전에 막고 말해야 하기 때문이다. 어긋나면 화면은 받아 주고 서버가 거절하거나, 저장되는 것을 화면이 막는다.
그래서 겹침은 손으로 고른 표에 더해 이름 다섯 개를 섞은 조합으로 견준다. DOM 동작은 `tests/live/` 의 하네스가 본다."""
import html as H
import itertools
import json
import random
import re
import urllib.parse

import pytest

import mymenu
import mymenu_page
import teamnames
import teamnames_view
import ui
from test_mymenu_factory import _MM, _run
from test_mymenu_js import _node
from test_teamnames_page import _own, _page, _team, admin, conn, member  # noqa: F401 — 픽스처

FAC = {"/issues": "이슈", "/decisions": "결정", "/merge": "머지 큐", "/acct": "Claude 계정", "/code": "코드"}
NAV = [("/issues", "챙기기", "a"), ("/infra", "시스템", "b"), ("/docs", "기록", "c")]
SLOTS = ["/issues", "/merge", "/acct", "/decisions"]
BY = "팀 관리자 team-admin · 12-22 10:05"


@pytest.fixture
def menu(monkeypatch):
    monkeypatch.setattr(ui, "factory_names", lambda: dict(FAC))
    monkeypatch.setattr(ui, "factory_name", FAC.get)
    monkeypatch.setattr(ui, "TAB_LABELS", {"/acct": "계정"})
    monkeypatch.setattr(ui, "NAV", list(NAV))


def _js(expr):
    return _node(f"console.log(JSON.stringify({expr}))")


def _j(x):
    return json.dumps(x, ensure_ascii=False)


def _t(value, mode="default"):
    return {"value": value, "mode": mode, "by": "team-admin", "at": "2026-12-22T10:05:00"}


def _rows(name, tab, team):
    """화면 스크립트가 행에서 읽는 재료 — `clashList` 와 `toolsClashes` 의 화면 몫."""
    return [{"p": p, "fl": f, "name": name.get(p, ""), "tab": tab.get(p, ""), "tl": ui.TAB_LABELS.get(p, ""),
             "tn": team.get(p, {}).get("value", ""), "tmode": team.get(p, {}).get("mode", "")} for p, f in FAC.items()]


def _groups(names, team, order=(), gone=()):
    fac = {g: lb for g, lb, _ic in ui.NAV}
    return [{"k": g, "fac": fac.get(g, ""), "own": names.get(g, ""), "tn": team.get(g, {}).get("value", ""),
             "tmode": team.get(g, {}).get("mode", "")}
            for g, _lb, _ic, _own in ui.standing_groups(list(order), names, list(gone))]


# ── 서는 이름 ─────────────────────────────────────────────────────────

HEARD = [("", None, "머지 큐"), ("합치는 곳", None, "합치는 곳"), ("", _t("머지"), "머지"), ("합치는 곳", _t("머지"), "합치는 곳"),
         ("머지 큐", _t("머지"), "머지 큐"), ("합치는 곳", _t("머지", "lock"), "머지"), ("", _t("머지", "lock"), "머지")]


def test_stand_keeps_the_order_of_the_server():
    args = [[own, (row or {}).get("value", ""), (row or {}).get("mode", ""), "머지 큐"] for own, row, _want in HEARD]
    got = _js(f"{_j(args)}.map(function(a){{ return M.stand(a[0], a[1], a[2], a[3]); }})")
    assert got == [want for *_x, want in HEARD] == [mymenu.heard(own, row, "머지 큐") for own, row, _want in HEARD]


def test_typed_text_becomes_my_name_only_when_it_differs_from_what_would_stand():
    """비우거나 팀 이름을 새로 적으면 따르는 것이고, 이미 담긴 글을 그대로 두면 그대로다."""
    cases = [["", "정할 것", "결정함"], ["결정함", "정할 것", "결정함"], ["결정함", "", "결정함"], ["결정함", "결정함", "결정함"],
             ["정할 것", "정할 것", "결정함"], ["결정", "", "결정함"], ["결정", "", "결정"], ["모아 둘 것", "", ""]]
    assert _js(f"{_j(cases)}.map(function(a){{ return M.ownText(a[0], a[1], a[2]); }})") == [
        "", "", "", "결정함", "정할 것", "결정", "", "모아 둘 것"]


# ── 겹침 ──────────────────────────────────────────────────────────────

def test_screen_clashes_match_the_server(menu):
    words = ["머지", "결정", "계정", "머지 큐", "검색"]
    rng, cases = random.Random(20622), []
    for _ in range(400):
        ps = list(FAC)
        name = {p: rng.choice(words) for p in rng.sample(ps, rng.randint(0, 3))}
        tab = {p: rng.choice(words) for p in rng.sample(ps, rng.randint(0, 2))}
        team = {p: _t(rng.choice(words[:4]), rng.choice(["default", "lock"])) for p in rng.sample(ps, rng.randint(0, 3))}
        cases.append((name, tab, team))
    cases.append(({"/merge": "머지 큐"}, {}, {"/merge": _t("머지"), "/code": _t("머지 큐")}))        # 고른 공장 이름과 팀 이름
    data = [_rows(*c) for c in cases]
    got = _js(f"{_j(data)}.map(function(r){{ return M.clashList(r, {_j(SLOTS)}); }})")
    seen = 0
    for (name, tab, team), g in zip(cases, got, strict=True):
        want = [list(x) for x in mymenu.clashes(name, tab, SLOTS, team)]
        assert g == want, (name, tab, team)
        seen += len(want)
    assert seen > 200


def _tool_cases():
    words = ["머지", "결정", "챙기기", "시스템", "계정"]
    rng = random.Random(5)
    for _ in range(400):
        gs = [g for g, *_ in NAV]
        order = [(g, []) for g in [*gs, "+1"]]
        names = {g: rng.choice(words) for g in rng.sample(gs, rng.randint(0, 2))} | {"+1": rng.choice(words)}
        name = {p: rng.choice(words) for p in rng.sample(list(FAC), rng.randint(0, 3))}
        team = {"group": {g: _t(rng.choice(words), rng.choice(["default", "lock"])) for g in rng.sample(gs, rng.randint(0, 2))},
                "name": {p: _t(rng.choice(words), rng.choice(["default", "lock"])) for p in rng.sample(list(FAC), rng.randint(0, 2))}}
        yield (order, [], names, []), name, team


def test_group_clashes_and_their_team_side_match_the_server(menu):
    cases = list(_tool_cases())
    data = [[_groups(t[2], team["group"], [g for g, _ps in t[0]]), _rows(name, {}, team["name"])] for t, name, team in cases]
    got = _js(f"{_j(data)}.map(function(x){{ return M.toolsClashes(x[0], x[1]).map(function(c){{ "
              "return [c, M.toolsTeamSide(c, x[0], x[1])]; }); })")
    seen = 0
    for (tools, name, team), g in zip(cases, got, strict=True):
        want = [[list(c), (s := mymenu._tools_team_side(c, tools[2], name, team)) and [list(x) for x in s]]
                for c in mymenu._tools_clashes(tools, name, team)]
        assert sorted(g, key=_j) == sorted(want, key=_j), (tools, name, team)
        seen += sum(1 for _c, s in want if s)
    assert seen > 100


def test_team_hits_match_the_bands_of_the_server(menu):
    """띠의 표지(`data-tclash`)와 글 — 화면이 걷고 새로 세우는 판정과 글이 서버와 같다."""
    held = {"name": {"/merge": _t("머지"), "/acct": _t("결정", "lock")}, "group": {"/issues": _t("할 일")}}
    name, tools = {"/code": "머지", "/decisions": "할 일"}, ([("+1", [])], [], {"+1": "머지", "/infra": "결정"}, [])
    want = mymenu_page._team_mine(name, {}, SLOTS, tools, held)
    ctx = {"admin": False, **held}
    html, _dup = teamnames_view.bands(ctx, want, set())
    gs = _groups(tools[2], held["group"], [g for g, _ps in tools[0]])
    hits = _js(f"M.teamHits({_j(_rows(name, {}, held['name']))}, {_j(SLOTS)}, {_j(gs)})")
    assert sorted(hits) == sorted([v, *a, *b] for v, a, b in want) and len(hits) >= 4
    bands = [(json.loads(H.unescape(ids)), re.sub(r"<[^>]+>", "", text))
             for ids, text in re.findall(r'data-tclash="([^"]*)".*?<span class="txt">(.*?)</span>', html)]
    fac = {"name": FAC, "group": {g: lb for g, lb, _ic in NAV}}
    for (_low, tk, tkey, mk, mkey), text in bands:
        v = next(h[0] for h in hits if h[1:] == [tk, tkey, mk, mkey])
        assert _js(f"M.teamBand({_j(v)}, [{_j(tk)}, {_j(fac[tk][tkey])}], [{_j(mk)}, {_j(fac[mk].get(mkey, ''))}])") == H.unescape(text)
    assert len(bands) == len(hits)


def test_admin_band_is_judged_as_team_members_see_the_menu():
    """팀과 공장, 팀과 팀의 띠 — 내 이름은 이 판정에 안 든다."""
    seat = {"own": "내 것", "tn": "머지", "tmode": "default", "fac": "머지 큐"}
    git = {"own": "다른 것", "tn": "", "tmode": "", "fac": "머지"}
    cases = [[seat, git], [seat, dict(git, tn="머지", tmode="lock")], [dict(seat, tmode="", tn=""), git], [dict(seat, tn="합치기"), git],
             [seat, dict(git, tn="깃", tmode="default")], [dict(seat, fac="머지"), git]]
    assert _js(f"{_j(cases)}.map(function(c){{ return M.memberClash('머지', c[0], c[1]); }})") == [True, True, False, False, False, False]


def test_group_problem_takes_the_team_view_of_the_draft():
    """묶음 이름 칸 — 비우면 설 이름은 팀 이름이고, 겹침은 건네받은 판정으로 잰다. 팀 이름이 내 화면 이름과 부딪치면 화면 이름을 말한다."""
    got = _js("""[
      M.groupProblem('', '/infra', '시스템', [], {}, {}, 12, false, {base: '기반', teamed: true, hits: [['기반', '/infra', 'screen', '/ops']]}).err,
      M.groupProblem('할 일', '/infra', '시스템', [], {}, {}, 12, false, {base: '기반', teamed: false, hits: [['할 일', '/infra', 'group', '/issues']]}).err,
      M.groupProblem('', '/infra', '시스템', [], {}, {}, 12, false, {base: '기반', teamed: true, hits: [['기반', '+1', 'group', '/infra']]}).err,
      M.groupProblem('기반', '/infra', '시스템', [], {}, {}, 12, false, {base: '기반', teamed: true, hits: []}).err]""")
    assert got == ["「기반」이 이미 메뉴에 있다 — 다른 이름을 적는다", "「할 일」 묶음이 이미 있다 — 다른 이름을 적는다", "「기반」 묶음이 이미 있다 — 다른 이름을 적는다", ""]


# ── 표지와 ⋯ ─────────────────────────────────────────────────────────

STATES = [(own, row, admin) for (own, row), admin in itertools.product(
    [("", None), ("합치는 곳", None), ("", _t("머지")), ("합치는 곳", _t("머지")), ("머지", _t("머지")), ("머지 큐", _t("머지")),
     ("합치는 곳", _t("머지 큐")), ("", _t("머지 큐")), ("합치는 곳", _t("머지", "lock")), ("", _t("머지", "lock"))], [False, True])]


def test_mark_and_menu_match_the_server(menu, monkeypatch):
    monkeypatch.setattr(teamnames_view, "by_text", lambda row: BY)
    args = [[own, (row or {}).get("value", ""), (row or {}).get("mode", ""), "머지 큐", admin] for own, row, admin in STATES]
    got = _js(f"{_j(args)}.map(function(a){{ return [M.markOf(a[0], a[1], a[2]), M.nameMenu(a[0], a[1], a[2], a[3], a[4])]; }})")
    for (own, row, admin), (mark, m) in zip(STATES, got, strict=True):
        s = teamnames_view.Seat({"admin": admin, "name": {"/merge": row} if row else {}, "group": {}}, "name", "/merge", own)
        html, said = s.mark()
        assert (mark is None) == (not html)
        if mark:
            assert f'<span class="mm-tm {mark[0]}"' in html and f">{mark[1]}</span>" in html and mark[2] == said
        mi = mymenu_page._name_mi(mymenu.heard(own, row, "머지 큐"), "머지 큐", s, "")

        def shown(act, mi=mi):
            tag = re.search(rf'<button[^>]*data-act="{act}"[^>]*>', mi)
            return bool(tag) and " hidden" not in tag.group(0)
        head = re.search(r'<span class="mi-head"( hidden)?>(.*?)</span>', mi)
        where = (own, row, admin)
        assert m["head"] == ("" if head.group(1) else head.group(2)), where
        assert (m["tname"], m["unname"]) == (shown("tname"), shown("unname")), where
        assert m["locked"] == ('data-act="rename" aria-disabled="true"' in mi), where
        if admin:
            sec = s.section()
            assert m["st"] == re.search(r'<span class="tm-st"[^>]*>(.*?)</span>', sec).group(1)
            assert f'>{m["set"]}</button>' in sec


def test_lock_reason_tells_the_resting_names():
    got = _js("[M.keepText('내 계정', 'AI 계정', ''), M.keepText('내 계정', 'AI 계정', '계정'), M.keepText('', 'AI 계정', '계정'),"
              "M.keepText('AI 계정', 'AI 계정', ''), M.keepText('', 'AI 계정', '')]")
    assert got == ["내 이름 「내 계정」 — 풀리면 돌아온다", "내 이름 「내 계정」, 짧은 이름 「계정」 — 풀리면 돌아온다", "짧은 이름 「계정」 — 풀리면 돌아온다", "", ""]


# ── 바꾼 것과 저장 ────────────────────────────────────────────────────

BASE = {"mine": ["/issues"], "home": "", "name": {"/decisions": "정할 것"}, "tab": {}, "hide": [], "order": [], "label": {}, "fl": FAC, "slots": [],
        "groups": {"keys": ["/issues", "/infra"], "names": {"/issues": "챙길 것", "/infra": "기반"}, "own": {"/issues": "챙길 것", "/infra": "기반"},
                   "tn": {"/issues": "할 일", "/infra": "기반"}}}


def _draft(**kw):
    return dict(BASE, tn={"/decisions": "결정함", "/merge": "머지"}, gfac={"/issues": "챙기기", "/infra": "시스템"}, **kw)


def test_changes_say_the_team_name():
    a, g = BASE, BASE["groups"]
    cases = [_draft(name={}), _draft(name={"/decisions": "결정"}), _draft(name={"/decisions": "정할 것", "/merge": "합치는 곳"}),
             _draft(groups=dict(g, names={"/issues": "할 일", "/infra": "기반"}, own={"/issues": "", "/infra": "기반"})),
             _draft(groups=dict(g, own={"/issues": "챙길 것", "/infra": ""})),            # 서는 글은 그대로여도 따르는 것으로 바뀌었다
             _draft(groups=dict(g, names={"/issues": "챙기기", "/infra": "기반"}, own={"/issues": "챙기기", "/infra": "기반"})), _draft()]
    assert _js(f"{_j(cases)}.map(function(b){{ return M.changes({_j(a)}, b); }})") == [
        ["이름 「정할 것」을 팀 이름으로"], ["이름 「정할 것」을 「결정」으로"], ["이름 「머지」를 「합치는 곳」으로"],
        ["묶음 「챙길 것」을 팀 이름으로"], ["묶음 「기반」을 팀 이름으로"], ["묶음 「챙길 것」을 「챙기기」로"], []]


def test_skipped_answer_is_a_save():
    """서버 `handle_save` 의 두 답 — 뺀 이름이 있는 200 은 성공이고, 그 밖의 200 은 전처럼 거절로 읽는다."""
    body = json.dumps({"skipped": [["name", "/merge", "합치는 곳"]]}, ensure_ascii=False)
    got = _js(f"[M.skippedOf(200, {_j(body)}), M.skippedOf(400, {_j(body)}), M.skippedOf(200, 'ok'), M.skippedOf(200, '<!doctype html>'),"
              "M.skippedOf(200, '{\"skipped\": 1}'), M.skippedOf(200, 'null')]")
    assert got == [[["name", "/merge", "합치는 곳"]], None, None, None, None, None]


def test_saved_count_leaves_the_skipped_names_out():
    b = _draft(name={"/decisions": "정할 것", "/merge": "합치는 곳"}, tab={"/merge": "합침"}, mine=["/issues", "/code"],
               groups=dict(BASE["groups"], names={"/issues": "모음", "/infra": "기반"}, own={"/issues": "모음", "/infra": "기반"}))
    got = _js(f"[[], [['name', '/merge', '합치는 곳']], [['name', '/merge', '합치는 곳'], ['group', '/issues', '모음']]]"
              f".map(function(s){{ return M.savedCount({_j(BASE)}, {_j(b)}, s); }})")
    assert got == [4, 2, 1]
    assert _js("[M.doneText(1), M.doneText(0), M.lostText(['합치는 곳']), M.lostText(['머지', '내 계정', '코드']),"
               " M.lostText(['머지'], true), M.lostText(['머지', '코드'], true)]") == [
        "저장했다 1건", "저장한 것이 없다", "「합치는 곳」은 저장하지 않았다", "「머지」 외 2개는 저장하지 않았다",
        "「머지」 이름 비우기는 저장하지 않았다", "「머지」 외 1개는 이름 비우기를 저장하지 않았다"]


def test_words_shared_with_the_server():
    js = ui.MYMENU_JS
    for word in (teamnames_view.LOCKED, "팀 기본값", "팀 이름과 같다", "까닭 보기", "내 이름 바꾸기", "팀 값 바꾸기", "팀에 걸기"):
        assert f"'{word}'" in js or f" — {word}'" in js, word


# ── 화면 스크립트 — 서버가 그린 화면을 가짜 DOM 으로 옮겨 진짜를 돌린다(`tests/test_mymenu_factory.py` 의 틀) ─────

_OPEN = r"""
var STORE = {}, POSTED = [], REPLY = null, WENT = [];
function txt(sel, el){ var x = (el || D).querySelector(sel); return x ? x.textContent : null; }
function sorted(j){ return typeof j === 'string' ? j : [j[0], Object.keys(j[1]).sort().filter(function(k){ return j[1][k] !== ''; }).map(function(k){ return [k, j[1][k]]; }), j[2].map(sorted)]; }
/* 이름 단추·⋯·묶음 머리의 이름 자리·겹침 표지와 왼쪽 선 */
function face(){
  var out = {};
  D.querySelectorAll('li.mm-row, .mm-ghead').forEach(function(s){
    if (!s.hasAttribute('data-p') && !s.closest('.mm-grp')) return;
    var b = s.querySelector('.mm-gnm') || s.querySelector('button.mm-lb');
    out[(s.getAttribute('data-p') ? 'n:' : 'g:') + (s.getAttribute('data-p') || s.getAttribute('data-g'))] = JSON.stringify([b ? sorted(json(b)) : '', sorted(json(s.querySelector('.rmenu'))),
      s.classList.contains('mm-dup')]);
  });
  D.querySelectorAll('.mm-warn').forEach(function(x, i){ out['w' + i] = JSON.stringify([x.textContent, x.hidden]); });
  return out;
}
function row(p){ return D.querySelectorAll('li.mm-row').filter(function(r){ return r.getAttribute('data-p') === p; })[0]; }
function name(s){ return [s.getAttribute('data-own'), s.querySelector('.t').textContent, txt('.mm-tm', s)]; }
function act(s, a){ s.querySelector('[data-act=' + a + ']').click(); }
function under(s){ var x = s.nextElementSibling; return x && (x.classList.contains('mm-tmli') || x.classList.contains('tmn')) ? x.textContent : null; }
function stat(){ return [txt('.mm-stat'), D.querySelector('[data-act=save]').disabled]; }
function save(){ fire(D.querySelector('form.mm-save'), 'submit'); return new Promise(function(ok){ setImmediate(function(){ setImmediate(ok); }); }).then(function(){
  return POSTED.length ? Object.fromEntries(new URLSearchParams(POSTED[POSTED.length - 1])) : null; }); }
"""


def _dom(html, scenario, raw="null", query="", store=None, reply=(200, "ok")):
    mm = _MM
    for a, b in (("href: 'https://x/settings/menu'", f"href: 'https://x/settings/menu{query}'"), ("replaceState: function(){}", "replaceState: function(a, b, u){ WENT.push(u); }"),
                 ("search: ''}", "search: '', replace: function(u){ WENT.push(u); }}"),
                 ("getItem: function(){ return null; }", "getItem: function(k){ return k in STORE ? STORE[k] : null; }"),
                 ("setItem: function(){}", "setItem: function(k, v){ STORE[k] = v; }"),
                 ("    SENT.push([url, Object", "    if (typeof x.body === 'string') { POSTED.push(x.body); return Promise.resolve({status: REPLY[0], "
                  "headers: {get: function(){ return 'text/plain'; }}, text: function(){ return Promise.resolve(REPLY[1]); }}); }\n    SENT.push([url, Object")):
        assert a in mm, a
        mm = mm.replace(a, b)
    return _run(html, [], scenario, raw, mm=mm + _OPEN + f"\nREPLY = {_j(list(reply))}; STORE = {_j(store or {})};")


def _seed(conn, **kw):
    """팀 이름 넷(따르기, 내 이름이 이김, 잠금, 묶음)과 내 이름이 섞인 저장값."""
    _team(conn, "name", "/merge", "머지")
    _team(conn, "name", "/decisions", "결정함")
    _team(conn, "name", "/batch", "돌리기", "lock")
    _team(conn, "group", "/infra", "기반")
    _team(conn, "group", "/inbox", "받은 것", "lock")
    _own(conn, {"/decisions": "정할 것", "/batch": "내 계정", "/code": "코드 방"}, {"/batch": "계정"}, **kw)


def test_script_start_keeps_the_marks_of_the_server(admin):
    """팀 표지, 꺼진 「이름 바꾸기」, 팀 구획, 겹침 띠와 왼쪽 선 — 첫 그리기가 서버 글을 바꾸지 않는다."""
    _seed(admin, groups={"/inbox": "내 것", "+1": "머지"}, order=[("+1", ["/batch"])])
    _team(admin, "name", "/plan", "코드 방")
    html = _page(admin)
    was, now = _dom(html, "return [WAS, face()];", raw="function(){ WAS = face(); }")
    assert set(was) == set(now) and sum(k.startswith("w") for k in was) >= 2
    for k in was:
        assert was[k] == now[k], k


def test_draft_moves_my_name_and_leaves_the_team_name(member):
    _seed(member)
    got = _dom(_page(member), """
      var m = row('/merge'), d = row('/decisions'), out = [name(m), name(d)], i;
      i = rename(m, ''); out.push([i.placeholder, txt('.how'), txt('.tby')]); enter(i); out.push(name(m), stat());
      enter(rename(m, '머지')); out.push(name(m));                  // 팀 이름을 새로 적으면 따른다
      act(m, 'unname'); out.push(name(m), stat());                   // 공장 이름은 담긴다
      act(m, 'tname'); out.push(name(m), stat());
      act(d, 'tname'); out.push(name(d), stat(), (await save()).names);
      return out;""")
    assert got[0] == ["", "머지", "group팀 기본값"] and got[1] == ["정할 것", "정할 것", "group팀 이름 결정함"]
    assert got[2] == ["머지", "Enter 적용 · Esc 취소 · 비우면 팀 이름(머지)", "group" + BY]
    assert got[3:6] == [got[0], ["저장한 그대로", True], got[0]]
    assert got[6:8] == [["머지 큐", "머지 큐", "group팀 이름 머지"], ["바꾼 것 1 — 이름 「머지」를 「머지 큐」로", False]]
    assert got[8:10] == [got[0], ["저장한 그대로", True]]
    assert got[10:12] == [["", "결정함", "group팀 기본값"], ["바꾼 것 1 — 이름 「정할 것」을 팀 이름으로", False]]
    assert json.loads(got[12]) == {"name": {"/code": "코드 방", "/batch": "내 계정"}, "tab": {"/batch": "계정"}}


def test_group_head_follows_the_same_rules(member):
    _seed(member, groups={"/inbox": "내 것"})
    got = _dom(_page(member), """
      var g = grp('/infra'), l = grp('/inbox'), out = [name(g), name(l), txt('.mm-tloss')];
      act(g, 'gunname'); out.push(name(g), stat()[0], JSON.parse((await save()).tools).names, txt('.mm-tloss'));
      return out;""")
    assert got[0] == ["", "기반", "group팀 기본값"] and got[1] == ["내 것", "받은 것", "lock팀이 잠갔다"] and got[2] == ""
    assert got[3:5] == [["시스템", "시스템", "group팀 이름 기반"], "바꾼 것 1 — 묶음 「기반」을 「시스템」으로"]
    assert got[5] == {"/infra": "시스템", "/inbox": "내 것"} and got[6].startswith("바꾼 이름 1")


def test_saved_names_reset_leaves_the_locked_one(member):
    _seed(member, groups={"/infra": "바탕", "/inbox": "내 것"})
    got = _dom(_page(member), """
      D.querySelector('[data-act=tools-reset]').click();
      var out = [name(grp('/infra')), name(grp('/inbox')), stat()[0]];
      D.querySelector('[data-act=revert]').click();
      return out.concat([name(grp('/infra')), stat()]);""")
    assert got == [["", "기반", "group팀 기본값"], ["내 것", "받은 것", "lock팀이 잠갔다"], "바꾼 것 1 — 묶음 「바탕」을 팀 이름으로",
                   ["바탕", "바탕", "group팀 이름 기반"], ["저장한 그대로", True]]


def test_locked_name_opens_the_reason_instead_of_the_field(admin):
    _seed(admin)
    got = _dom(_page(admin), """
      var s = row('/batch'), b = s.querySelector('button.mm-lb'), out = [];
      function see(){ out.push([under(s), b.getAttribute('aria-expanded'), !!D.querySelector('.mm-in')]); }
      b.click(); see(); b.click(); see(); b.click(); fire(b, 'keydown', {key: 'Escape'}); see();
      act(grp('/inbox'), 'grename'); out.push([under(grp('/inbox')), !!grp('/inbox').nextElementSibling.querySelector('[data-ts=set]')]);
      return out;""")
    assert got == [[f"lock팀이 잠갔다 · {BY} · 내 이름 「내 계정」, 짧은 이름 「계정」 — 풀리면 돌아온다팀 값 바꾸기", "true", False], [None, "false", False],
                   [None, "false", False], [f"lock팀이 잠갔다 · {BY}팀 값 바꾸기", True]]


def test_rename_and_at_links_land_on_the_row(member):
    _seed(member)
    html = _page(member)
    locked = _dom(html, "return [under(row('/batch')), !!D.querySelector('.mm-in'), WENT[0]];", query="?rename=/batch")
    assert locked[0].startswith("lock팀이 잠갔다") and locked[1:] == [False, "/settings/menu"]
    assert _dom(html, "return [D.activeElement === row('/merge').querySelector('.mm-lb'), WENT[0]];", query="?at=" + urllib.parse.quote(teamnames.key_of("name", "/merge"))) == [True, "/settings/menu"]


def test_old_team_clash_lets_other_edits_through_and_a_new_one_stops(member):
    """저장된 내 이름이 팀 이름과 같다 — 다른 것은 고쳐 저장되고 그 칸을 그대로 닫아도 된다. 새로 같게 지은 이름은 막는다."""
    _team(member, "name", "/merge", "머지")
    _team(member, "group", "/infra", "기반")
    _own(member, {"/code": "머지", "/docs": "기반"})
    got = _dom(_page(member), """
      var c = row('/code'), p = row('/plan'), out = [D.querySelectorAll('.mm-warn').map(function(x){ return x.hidden; })], i;
      function bandsNow(){ return D.querySelectorAll('.mm-warn').map(function(x){ return x.hidden; }); }
      D.querySelector('a[data-act=tfix]').click(); i = c.querySelector('.mm-in'); out.push(i && i.value);
      enter(i); out.push(!!c.querySelector('.mm-in'), stat());
      enter(rename(p, '할 것')); out.push(stat());
      i = rename(p, '머지'); enter(i); out.push([txt('.how'), i.getAttribute('aria-invalid')]); fire(i, 'keydown', {key: 'Escape'});
      i = rename(p, '기반'); enter(i); out.push(txt('.how')); fire(i, 'keydown', {key: 'Escape'});
      enter(rename(c, '코드함')); out.push(bandsNow(), c.classList.contains('mm-dup'));
      enter(rename(c, '머지')); out.push(bandsNow(), stat()[1]);
      return out;""")
    assert got[:4] == [[False, False], "머지", False, ["저장한 그대로", True]]
    assert got[4] == ["바꾼 것 1 — 이름 「일정」을 「할 것」으로", False]
    assert got[5] == ["report_problem「머지」가 이미 메뉴에 있다 — 다른 이름을 적는다", "true"]
    assert got[6] == "report_problem「기반」이 이미 메뉴에 있다 — 다른 이름을 적는다"
    assert got[7:] == [[True, False], False, [False, False], False]


def test_admin_band_stays_whatever_my_draft_says(admin):
    _team(admin, "name", "/merge", "일정")                                        # 업데이트가 들인 공장 이름과 같아진 꼴
    got = _dom(_page(admin), """
      var p = row('/plan'), out = [D.querySelectorAll('.mm-warn').map(function(x){ return [x.hidden, x.querySelector('a').getAttribute('data-ts')]; })];
      enter(rename(p, '할 것')); out.push(D.querySelector('.mm-warn').hidden);
      WIN.wdMyMenu.setTeam('name', '/merge', {value: '머지', mode: 'default', by: '나'}); out.push(D.querySelector('.mm-warn').hidden);
      return out;""")
    assert got == [[[False, "set"]], False, True]


def test_save_with_a_name_locked_meanwhile(member):
    """잠긴 것을 모르는 화면이 이름과 차례를 함께 보냈다 — 저장으로 읽고, 뺀 이름과 저장한 건수를 다시 연 화면에 넘긴다."""
    _own(member, {})
    skipped = json.dumps({"skipped": [["name", "/merge", "합치는 곳"]]}, ensure_ascii=False)
    body = """
      enter(rename(row('/merge'), '합치는 곳')); %s
      await save(); return [WENT, STORE['wd.mymenu.skipped'], D.querySelector('.mm-err').hidden];"""
    html = _page(member)
    both = _dom(html, body % "act(row('/plan'), 'out');", reply=(200, skipped))
    assert both[0] == ["/settings/menu?saved=1"] and json.loads(both[1]) == {"skipped": [["name", "/merge", "합치는 곳"]], "n": 1} and both[2] is True
    alone = _dom(html, body % "", reply=(200, skipped))
    assert alone[0] == ["/settings/menu?saved=0"] and json.loads(alone[1])["n"] == 0

    _team(member, "name", "/merge", "머지", "lock")
    got = _dom(_page(member), """
      var m = row('/merge'), out = [under(m), txt('.mm-err.lk'), stat(), D.activeElement.textContent, D.querySelector('.mm-bar').hasAttribute('data-idle')];
      D.activeElement.click(); out.push(D.activeElement === m.querySelector('.mm-lb'));
      act(row('/plan'), 'out'); out.push(txt('.mm-err.lk'), stat()[0], 'wd.mymenu.skipped' in STORE);
      return out;""", store={"wd.mymenu.skipped": both[1]})
    assert got[0] == f"lock「합치는 곳」은 저장하지 않았다 — 팀이 잠갔다 · {BY}"
    assert got[1:6] == ["lock「합치는 곳」은 저장하지 않았다 — 팀이 잠갔다그 행 보기", ["저장했다 1건", True], "그 행 보기", False, True]
    assert got[6:8] == [None, "바꾼 것 1 — 「일정」 내 메뉴에서 뺌"]


def test_set_team_touches_only_its_seat(admin):
    """걸고 푼 뒤 — 그 자리의 이름만 다시 서고 다른 행의 초안과 차례는 남는다. 건 값과 같은 저장 전 이름은 걷고, 잠그면 저장된 내 이름으로 돌린다."""
    _own(admin, {"/code": "코드 방"})
    got = _dom(_page(admin), """
      var M = WIN.wdMyMenu, m = row('/merge'), c = row('/code'), g = grp('/infra'), out = [];
      function sec(s){ return s.querySelectorAll('.tm-mi .mi, .tm-st').filter(function(x){ return !x.hidden; }).map(function(x){ return x.textContent; }); }
      enter(rename(row('/plan'), '할 것')); enter(rename(m, '머지'));
      M.setTeam('name', '/merge', {value: '머지', mode: 'default', by: '%(by)s'}); out.push(name(m), sec(m), stat(), M.team('name', '/merge'), M.now(m));
      M.setTeam('name', '/code', {value: '저장소', mode: 'default', by: 'x'}); out.push(name(c), stat()[0]);
      enter(rename(c, '코드함'));
      M.setTeam('name', '/code', {value: '저장소', mode: 'lock', by: 'x'}); out.push(name(c), stat()[0], M.now(c));
      M.setTeam('name', '/code', null); out.push(name(c), sec(c), stat()[0]);
      M.setTeam('group', '/infra', {value: '기반', mode: 'default', by: 'x'}); out.push(name(g), stat()[0]);
      act(g, 'gunname'); M.setTeam('group', '/infra', null); out.push(name(g), stat()[0], M.team('group', '/infra'), M.team('name', '/nope'), (await save()).tools === undefined);
      return out;""" % {"by": BY})
    plan = "바꾼 것 1 — 이름 「일정」을 「할 것」으로"
    assert got[:3] == [["", "머지", "group팀 기본값"], ["팀 기본값 「머지」", "팀 값 바꾸기", "팀에서 풀기"], [plan, False]]
    assert got[3] == {"own": "", "label": "머지", "tn": "머지", "tmode": "default", "by": BY, "fac": "머지 큐", "savedOwn": ""} and got[4] == "머지 큐"
    assert got[5:7] == [["코드 방", "코드 방", "group팀 이름 저장소"], plan]
    assert got[7:10] == [["코드 방", "저장소", "lock팀이 잠갔다"], plan, "코드 방"]
    assert got[10:13] == [["코드 방", "코드 방", None], ["팀에 걸기"], plan]
    assert got[13:15] == [["", "기반", "group팀 기본값"], plan]
    assert got[15:] == [["", "시스템", None], plan, {"own": "", "label": "시스템", "tn": "", "tmode": "", "by": "", "fac": "시스템", "savedOwn": ""}, None, True]


def test_set_team_over_a_name_of_mine_raises_the_band(admin):
    _own(admin, {"/code": "머지"})
    got = _dom(_page(admin), """
      var out = [D.querySelectorAll('.mm-warn').length];
      for (var i = 0; i < 2; i++) WIN.wdMyMenu.setTeam('name', '/merge', {value: '머지', mode: 'default', by: 'x'});
      var w = D.querySelectorAll('.mm-warn');
      return out.concat([w.length, w[0].textContent, w[0].hidden, row('/code').classList.contains('mm-dup'), stat()[0]]);""")
    assert got == [0, 1, "warning이름 「머지」가 둘이다 — 팀이 「머지 큐」에, 내가 「코드」에 붙였다내 이름 바꾸기", False, True, "저장한 그대로"]


def test_line_follows_its_row(admin):
    _own(admin, {})
    got = _dom(_page(admin), """
      function node(t){ var n = D.createElement('div'); n.className = 'mm-hint tmn ok'; n.textContent = t; return n; }
      var M = WIN.wdMyMenu, m = row('/merge'), out = [];
      M.line('name', '/merge', node('걸었다')); out.push(under(m));
      m.querySelector('[data-mv=top]').click(); out.push(under(m), order()[0]);
      M.line('name', '/merge', node('풀었다')); out.push(under(m), D.querySelectorAll('.mm-tmli').length);
      M.line('group', '/infra', node('걸었다')); out.push(under(grp('/infra')));
      M.line('name', '/merge', null); M.line('group', '/infra', null); out.push(under(m), under(grp('/infra')));
      return out;""")
    assert got == ["걸었다", "걸었다", "/merge", "풀었다", 1, "걸었다", None, None]


# ── 걸고 푸는 스크립트 `web/teamnames.js`(작업 6) — 셈만 하는 함수 ───────

def test_emptying_my_only_name_sends_a_body_on_a_joined_console(member):
    """빈 글은 서버에게 「행을 지운다」라 그 사이 잠긴 칸을 말하지 않는다 — 팀 콘솔은 빈 몸을 보내 서버가 잠긴 칸을 견주게 한다."""
    _own(member, {"/batch": "내 계정"}, groups={"/infra": "기계"})
    got = _dom(_page(member), """
      enter(rename(row('/batch'), '')); act(grp('/infra'), 'gunname');
      var f = await save(); return [f.names, f.tools];""")
    assert got == ['{"name":{},"tab":{}}', '{"order":[],"hide":[]}']


def test_emptying_my_only_name_outside_a_team_is_sent_as_before(conn):
    _own(conn, {"/batch": "내 계정"}, groups={"/infra": "기계"})
    got = _dom(_page(conn), """
      enter(rename(row('/batch'), '')); act(grp('/infra'), 'gunname');
      var f = await save(); return [f.names, f.tools];""")
    assert got == ["", ""]


def test_a_skipped_emptying_says_the_emptying_was_not_saved(member):
    """적은 글이 빈 `skipped` 칸 — 「이름 「」」 이 아니라 비우기를 저장하지 않았다고 말한다."""
    _own(member, {"/batch": "내 계정"})
    _team(member, "name", "/batch", "돌리기", "lock")
    skipped = json.dumps({"skipped": [["name", "/batch", ""]], "n": 0}, ensure_ascii=False)
    got = _dom(_page(member), "return [under(row('/batch')), txt('.mm-err.lk')];", store={"wd.mymenu.skipped": skipped})
    assert got == [f"lock「내 계정」 이름 비우기는 저장하지 않았다 — 팀이 잠갔다 · {BY}",
                   "lock「내 계정」 이름 비우기는 저장하지 않았다 — 팀이 잠갔다그 행 보기"]


def test_a_deleted_group_brought_back_stands_under_the_team_name(member):
    """열 때 이미 지운 공장 묶음을 「기본 차례로」가 되살린다 — 저장 전에도 서는 이름·표지·팀 속성이 팀 행 그대로다(상자가 없어 행으로는 못 싣는다)."""
    _team(member, "group", "/infra", "기반")
    _team(member, "group", "/inbox", "받은 것", "lock")
    _own(member, gone=["/infra", "/inbox"])
    got = _dom(_page(member), """
      D.querySelector('[data-act=tools-reset]').click();
      return ['/infra', '/inbox'].map(function(k){ var h = grp(k);
        return name(h).concat(h.getAttribute('data-tn'), h.getAttribute('data-tmode'), h.getAttribute('data-tby'), h.getAttribute('data-tk')); });""")
    assert got == [["", "기반", "group팀 기본값", "기반", "default", BY, teamnames.key_of("group", "/infra")],
                   ["", "받은 것", f"lock{teamnames_view.LOCKED}", "받은 것", "lock", BY, teamnames.key_of("group", "/inbox")]]


def test_team_of_deleted_groups_rides_only_on_a_joined_page(conn):
    _own(conn, gone=["/infra"])
    assert 'data-gteam="' not in _page(conn)                  # 화면 스크립트에는 속성 이름이 적혀 있다


def _names(expr):
    """`wdTeamNames` 를 `F` 로 두고 식 하나 — 고치기 화면이 아닌 문서라 듣개는 안 선다."""
    from test_sessionchat_js import _node as run
    return run("var window = {}, document = {querySelector: function(){ return null; }};\n" + ui.TEAMNAMES_JS
               + f"\nvar F = window.wdTeamNames;\nconsole.log(JSON.stringify({expr}));")


def test_facts_line_under_the_name_field():
    t = {"own": "", "tn": "", "tmode": "", "fac": "머지 큐"}
    cases = [t, {**t, "own": "합치기"}, {**t, "tn": "머지", "tmode": "default"}, {**t, "tn": "머지", "tmode": "lock", "own": "합치기"},
             {**t, "tn": "머지", "tmode": "default", "own": "머지"}]
    assert _names(f"{_j(cases)}.map(function(t){{ return F.facts(t, 12); }})") == [
        "12자까지 · 공장 이름 머지 큐", "12자까지 · 공장 이름 머지 큐", "12자까지 · 지금 팀 이름 머지 · 공장 이름 머지 큐",
        "12자까지 · 지금 팀 이름 머지 · 내 이름 합치기 · 공장 이름 머지 큐", "12자까지 · 지금 팀 이름 머지 · 공장 이름 머지 큐"]


def test_width_line_warns_only_from_three_lines():
    assert _names("[0, 1, 2, 3].map(F.under)") == [None, None, {"text": "폰 하단 탭에 들면 두 줄로 선다", "warn": False},
                                                   {"text": "폰 하단 탭에 들면 뒤가 잘린다", "warn": True}]


def test_name_button_compares_with_the_team_row():
    t = {"tn": "머지", "tmode": "default"}
    assert _names(f"[F.button({_j(t)}, '머지', 'default'), F.button({_j(t)}, '머지', 'lock'), F.button({_j(t)}, '합침', 'default'),"
                  " F.button({tn: '', tmode: ''}, '', 'default'), F.button({tn: '', tmode: ''}, '가', 'lock', true)]") == [
        {"text": "지금 팀 값과 같다", "off": True}, {"text": "잠금으로 걸기", "off": False}, {"text": "팀 기본값으로 걸기", "off": False},
        {"text": "팀 기본값으로 걸기", "off": False}, {"text": "거는 중", "off": True}]


def test_name_undo_sets_the_previous_name_or_clears():
    assert _names("[F.undoBody({value: '머지함', mode: 'lock', by: 'a'}), F.undoBody(null), F.undoBody({value: '머지', mode: null})]") == [
        {"act": "set", "value": "머지함", "mode": "lock", "undo": "1"}, {"act": "clear", "undo": "1"}, {"act": "clear", "undo": "1"}]


def test_done_line_words():
    old = {"value": "머지함", "mode": "default"}
    assert _names(f"[F.done('default', null, false), F.done('lock', {_j(old)}, false), F.done('default', {_j(old)}, true), F.done('', {_j(old)}, false)]") == [
        ["팀 기본값으로 걸었다", ""], ["잠금으로 걸었다", " · 전 팀 이름 「머지함」"],
        ["팀 기본값으로 걸었다", " · 전 팀 이름 「머지함」 · 여기는 내 이름이 선다"], ["팀에서 풀었다", " · 전 팀 이름 「머지함」"]]


def test_failed_line_offers_retry_only_when_it_can_help():
    clash = "공장 이름 「머지 큐」는 팀이 「코드」 화면에 건 이름이다"
    assert _names(f"[F.failed(false, {{ok: false}}), F.failed(true, {{ok: false, msg: '이제 팀 관리자가 아니다'}}), F.failed(false, {{ok: false, clash: true, msg: {_j(clash)}}}),"
                  " F.failed(true, {ok: false, bad: '12자까지 적는다', msg: '12자까지 적는다'})]") == [
        ["풀지 못했다", "팀 서버가 답하지 않는다", True], ["되돌리지 못했다", "이제 팀 관리자가 아니다", True], ["풀지 못했다", clash, False],
        ["되돌리지 못했다", "12자까지 적는다", False]]


# ── 걸고 푸는 스크립트 — 화면 위에서(판은 가짜로 받는다) ──────────────

def _flow(html, answers, scenario, query=""):
    """고치기 화면에 `web/teamnames.js` 를 얹고 `ts(원소)` 로 누른다. `OPENED` 는 판에 준 것, `SENT` 는 보낸 폼, `TOLD` 는 껍데기에 알린 수다."""
    mark = "  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'CustomEvent', FAC)(WIN, D, loc, fetch, T, function(){}, CE);\n"
    assert mark in _MM
    mm = _MM.replace(mark, mark + """
  WIN.wdTeamPanel = {open: function(o){ OPENED.push(o); return true; }};
  WIN._kb0 = {giveBack: function(){}};
  var tell = WIN.wdMyMenu.tell; WIN.wdMyMenu.tell = function(){ TOLD++; };
  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', NAMES)(WIN, D, loc, fetch, T, function(){});
""") + r"""
var OPENED = [], TOLD = 0;
function ts(box, a){ return press(box.querySelector('[data-ts=' + a + ']')); }
function lineOf(s){ var x = s.nextElementSibling, n = x && (x.classList.contains('tmn') ? x : x.querySelector('.tmn')); return n || null; }
function said(s){ var n = lineOf(s), b = n && n.querySelector('button'); return n ? [n.className, n.querySelector('.txt').textContent, n.querySelector('.txt').getAttribute('role'), b ? b.textContent : null] : null; }
"""
    scenario = scenario.replace("\\n", "\n")
    return _run(html, answers, scenario, "null", mm=f"var NAMES = {json.dumps(ui.TEAMNAMES_JS)};\n" + mm + _OPEN)


def _s(value, mode="default"):
    return {"value": value, "mode": mode, "by": BY}


def test_panel_gets_the_names_of_the_row_and_the_group(admin):
    _seed(admin)
    got = _flow(_page(admin), [], """
      var m = row('/merge'), c = row('/plan'), g = grp('/inbox'), out = [];
      function see(o){ return [o.title, o.value, o.mode, o.facts, o.def, o.lock, !!o.under, o.button({value: o.value + ' ', mode: o.mode}).text]; }
      ts(m, 'set'); out.push(see(OPENED[0]), OPENED[0].field);
      rename(c, '할 것'); ts(c, 'set'); out.push(see(OPENED[1]), !!D.querySelector('.mm-in'));
      ts(g, 'set'); out.push(see(OPENED[2]), SENT.length);
      return out;""")
    opts = ["팀원이 지은 이름이 먼저다", "나까지 모두 이 이름만 쓴다"]
    assert got[0][:3] == ["팀 값 바꾸기 — 머지 큐 이름", "머지", "default"] and got[0][4:] == [*opts, True, "지금 팀 값과 같다"]
    assert 'aria-label="팀에 걸 이름"' in got[1] and 'value="머지"' in got[1] and 'id="tp-v"' in got[1]
    assert got[2] == ["팀에 걸기 — 일정 이름", "할 것", "default", "12자까지 · 공장 이름 일정", *opts, True, "팀 기본값으로 걸기"] and got[3] is False
    assert got[4][0].endswith(" 묶음 이름") and got[4][6] is False and got[5] == 0
    # 묶음 이름의 글자 상한은 화면 이름과 같다 — `data-group-max` 는 묶음 수의 상한이다
    assert got[4][3].startswith("12자까지 · ")


def test_setting_a_name_changes_its_row_and_offers_undo(admin):
    _own(admin, {"/code": "코드 방"})
    got = _flow(_page(admin), [{"ok": True, "prev": None, "seat": _s("저장소")}, {"ok": True, "prev": _s("저장소"), "seat": None}], """
      var c = row('/code'), out = [], o;
      ts(c, 'set'); o = OPENED[0];
      var st = {value: ' 저장소 ', mode: 'default'}, r = await o.send(st); o.landed(r, st);
      out.push(SENT[0], name(c), said(c), TOLD, D.activeElement === lineOf(c).querySelector('button'));
      var p = ts(lineOf(c), 'undo'); out.push(said(c)); await p;
      out.push(SENT[1][1], name(c), said(c), TOLD, D.activeElement === c.querySelector('button.mm-lb'));
      return out;""")
    assert got[0][0].endswith("/settings/team")
    sent = {k: v for k, v in got[0][1].items() if k != "token"}
    assert sent == {"kind": "name", "key": "/code", "act": "set", "value": "저장소", "mode": "default"} and "token" in got[0][1]
    assert got[1] == ["코드 방", "코드 방", "group팀 이름 저장소"]
    assert got[2:5] == [["mm-hint tmn ok", "팀 기본값으로 걸었다 · 여기는 내 이름이 선다", "status", "되돌리기"], 1, True]
    assert got[5] == ["mm-hint tmn", "되돌리는 중", "status", None]
    assert got[6]["act"] == "clear" and got[6]["undo"] == "1"
    assert got[7:] == [["코드 방", "코드 방", None], None, 2, True]


def test_clearing_a_group_name_and_the_ways_it_fails(admin):
    _seed(admin)
    clash = "공장 이름 「시스템」은 팀이 「코드」 화면에 건 이름이다"
    got = _flow(_page(admin), [None, {"ok": False, "clash": True, "msg": clash, "prev": None, "seat": _s("기반")}, {"ok": True, "prev": _s("기반"), "seat": None},
                               {"ok": True, "prev": None, "seat": _s("기반")}], """
      var g = grp('/infra'), out = [];
      var p = ts(g, 'clear'); out.push(said(g)); ts(g, 'clear'); await p; out.push(said(g), SENT.length, name(g)[1]);
      await ts(lineOf(g), 'retry'); out.push(said(g), TOLD);
      await ts(g, 'clear'); out.push(said(g), name(g), TOLD);
      await ts(lineOf(g), 'undo'); out.push(SENT[3][1], said(g), name(g)[1]);
      return out;""")
    assert got[0] == ["mm-hint tmn g", "푸는 중", "status", None]
    assert got[1:4] == [["mm-hint tmn bad g", "풀지 못했다 — 팀 서버가 답하지 않는다", "alert", "다시 하기"], 1, "기반"]
    assert got[4:6] == [["mm-hint tmn bad g", f"풀지 못했다 — {clash}", "alert", None], 0]
    assert got[6:9] == [["mm-hint tmn ok g", "팀에서 풀었다 · 전 팀 이름 「기반」", "status", "되돌리기"], ["", "시스템", None], 1]
    assert {k: got[9][k] for k in ("kind", "key", "act", "value", "mode", "undo")} == {
        "kind": "group", "key": "/infra", "act": "set", "value": "기반", "mode": "default", "undo": "1"}
    assert got[10:] == [None, "기반"]


def test_done_line_goes_away_when_the_name_is_edited(admin):
    _own(admin, {})
    got = _flow(_page(admin), [{"ok": True, "prev": None, "seat": _s("저장소")}], """
      var c = row('/code'), out = [], o, st = {value: '저장소', mode: 'default'};
      ts(c, 'set'); o = OPENED[0]; o.landed(await o.send(st), st); out.push(!!lineOf(c));
      act(c, 'unname'); out.push(said(c), name(c));
      return out;""")
    assert got == [True, None, ["코드", "코드", "group팀 이름 저장소"]]


def test_lock_line_and_band_open_the_panel_and_a_dead_item_does_not(admin):
    """잠긴 까닭 줄의 단추, 관리자 겹침 띠의 링크, 너무 긴 열쇠라 꺼진 「팀에 걸기」."""
    _own(admin, {})
    _team(admin, "name", "/code", "돌리기", "lock")
    _team(admin, "name", "/merge", "코드")
    _team(admin, "name", "/docs", "결정")
    got = _flow(_page(admin), [], """
      var c = row('/code'), out = [], a = D.querySelectorAll('.mm-warn[data-tclash] a[data-ts=set]')[0];
      c.querySelector('button.mm-lb').click(); ts(c.nextElementSibling, 'set'); out.push(OPENED.map(function(o){ return o.title; }), OPENED[0].mode);
      await press(a); out.push(OPENED.length, OPENED[1].title.indexOf('팀 값 바꾸기 — ') === 0, OPENED[1].from() === a);
      var b = row('/plan').querySelector('[data-ts=set]'); b.setAttribute('aria-disabled', 'true'); await press(b); out.push(OPENED.length);
      return out;""")
    assert got == [["팀 값 바꾸기 — 코드 이름"], "lock", 2, True, True, 2]


# ── 싣는 자리 ─────────────────────────────────────────────────────────

def test_panel_assets_only_on_the_admin_page(admin):
    html = _page(admin)
    order = [html.index(f"<script>{x}</script>") for x in (ui.MYMENU_JS, ui.TEAMPANEL_JS, ui.TEAMNAMES_JS)]
    assert order == sorted(order) and f"<style>{ui.TEAMPANEL_CSS}</style>" in html and ui.TEAMSET_JS not in html


def test_member_page_has_no_panel_assets(member):
    html = _page(member)
    assert ui.TEAMPANEL_JS not in html and ui.TEAMNAMES_JS not in html and ui.TEAMPANEL_CSS not in html
