"""web/around.js(이슈 #20806) — 「이슈 둘레」 화면의 기록과 받기. 진짜 파일을 graphkit 시험의 가짜 브라우저에 싣는다(가짜 시계, 가짜 history).

그림의 모습은 여기서 재지 않는다(브라우저 몫). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import test_graphkit_js as kit
import ui

# 쪽(#ar-root, #ar-first)과 가짜 서버. `net.hold(번호)` 는 답을 붙잡고 `net.free(번호, 상태)` 가 놓는다
_PAGE = r"""
const N = (id, o = {}) => ({id, t: '이슈 ' + id, s: 'done', b: '2026-12-23T18:02:11', d: '2026-12-23T22:27:00', n: 3, hub: 0, end: '완료', up: null, all: 0, left: 0, kids: 0, items: 0, ...o});
const reply = id => ({ok: true, id, at: '', nodes: [N(id, {n: 2, s: 'open', d: null}), N(id + 1, {s: 'open', d: null}), N(id + 2, {s: 'open', d: null})], anc: [], kids: {[id]: [id + 1, id + 2]}, side: {}, from: [], to: []});
const CFG = {id: 7, page: '/console/issues/{id}/around', data: '/console/issues/{id}/around.json', find: '/console/issues/7/around.json?find=', issue: '/console/issues/{id}',
  words: {open: '열림', doing: '진행', hold: '보류', done: '완료'}};
D.getElementById = id => D.documentElement.walk().find(e => e.id === id) || null;
D.title = '관제소 · #7 둘레'; W.innerHeight = 800; W.scrollY = 0; set('innerHeight', 800); set('scrollY', 0);
Element0.prototype.getContext = () => new Proxy({globalAlpha: 1}, {get: (o, k) => k in o ? o[k] : k === 'measureText' ? s => ({width: s.length * 8}) : () => ({data: [0, 0, 0, 255], addColorStop() {}}),
  set: (o, k, v) => { o[k] = v; return true; }});
Object.defineProperty(Element0.prototype, 'firstChild', {get() { return this.children[0]; }});
Object.defineProperty(Element0.prototype, 'lastChild', {get() { return this.children[this.children.length - 1]; }});
Element0.prototype.querySelectorAll = function (s) { return this.walk().filter(e => s === '[data-pact]' ? 'data-pact' in e.attrs : s === '.ar-msg' && e.cls.has('ar-msg')); };
Object.defineProperty(Element0.prototype, 'href', {get() { return this.attrs.href; }, set(v) { this.attrs.href = v; }});
const click = Element0.prototype.click;
Element0.prototype.click = function () { click.call(this); if (this.onclick) this.onclick({detail: 0}); };
const root = new Element0('div'), first = new Element0('script');
root.setAttribute('id', 'ar-root'); root.setAttribute('data-cfg', JSON.stringify(CFG)); first.setAttribute('id', 'ar-first');
for (const a of ['ar-find', 'ar-fit', 'ar-all']) { const b = new Element0('button'); b.setAttribute('data-pact', a); root.append(b); }
for (const e of [root, ...root.children]) e.style = {setProperty() {}};
D.body.append(root, first); first.textContent = JSON.stringify(reply(7));
const net = {asked: [], aborted: [], held: new Map(),
  hold(id) { this.held.set(id, null); },
  free(id, status = 200) { const go = this.held.get(id); this.held.delete(id); go(status); }};
set('fetch', (url, o) => new Promise((ok, no) => {
  const id = +/issues\/(\d+)\/around/.exec(url)[1], done = status => ok({ok: status < 400, status, json: async () => reply(id)});
  net.asked.push(id);
  o.signal.addEventListener('abort', () => { net.aborted.push(id); no(new Error('abort')); });
  if (net.held.has(id)) net.held.set(id, done); else done(200);
}));
loc.search = ''; H.es[1].url = '/console/issues/7/around'; H.es[1].state = {keep: 5};
"""

_TOOLS = r"""
const K = window.esqFeel.K, GK = window.GK, links = () => root.all('a'), press = id => links().find(a => a.attrs.href === `/console/issues/${id}/around`).click();
const at = () => +/issues\/(\d+)/.exec(loc.pathname)[1], centre = () => +root.all('.ar-open')[0].attrs.href.split('/').pop();
const note = () => { const n = root.all('.ar-note')[0]; return n.hidden ? '' : n.children.filter(c => !c.hidden).map(c => c.textContent).join(''); };
const state = () => H.state, back = () => root.all('.ar-back')[0], hash = () => Object.fromEntries(loc.hash.slice(1).split('&').filter(Boolean).map(p => p.split('=')));
const typed = (key, more) => fire(root.all('.gk-stage')[0], 'keydown', {key, ...more});
"""


def _run(body, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — around.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([kit._ENV, _PAGE, pre, str(ui.FEEL_JS), str(ui.BACKLAYER_JS), str(ui.GRAPHKIT_JS), str(ui.AROUND_LAYOUT_JS), str(ui.AROUND_JS),
                       _TOOLS,
                       "(async function(){ await advance(50);" + body + "})().then(v => { console.log(JSON.stringify(v ?? null)); process.exit(0); },"
                       " e => { console.error(e); process.exit(1); });"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_the_address_is_pushed_before_the_answer_and_the_picture_waits():
    got = _run("""net.hold(9); press(9); await advance(10); const a = [at(), centre(), state(), note()];
      await advance(300); const b = note(); net.free(9); await advance(50); return [a, b, [at(), centre(), note(), hash().t], net.asked];""")
    assert got[0] == [9, 7, {"ar": {"i": 9, "d": 1}}, ""]
    assert got[1] == "#9 둘레를 읽는 중"
    assert got[2:] == [[9, 9, "", "7"], [9]]


def test_a_second_press_wins_and_leaves_one_entry():
    got = _run("""net.hold(9); net.hold(8); press(9); await advance(300); press(8); await advance(300); const aborted = [...net.aborted];
      net.free(8); await advance(50); const a = [at(), centre(), state().ar, H.i, hash().t]; history.back(); await advance(400); return [aborted, a, [at(), centre()]];""")
    assert got == [[9], [8, 8, {"i": 8, "d": 1}, 2, "7"], [7, 7]]


@pytest.mark.parametrize("status,said", [(500, "#9 둘레를 못 읽었다다시 읽기"), (404, "#9 은 없는 이슈다")])
def test_a_failed_move_takes_its_entry_back(status, said):
    """실패하면 쌓은 주소를 걷고 그림은 그대로다. 그때의 popstate 는 사람의 뒤로가 아니다 — 이 화면을 떠나지도, 다시 받지도 않는다."""
    got = _run(f"net.hold(9); press(9); await advance(20); net.free(9, {status}); await advance(50);" + """
      const shown = note(), a = [at(), centre(), H.i, state().keep, [...net.asked]], retry = root.all('.ar-note')[0].children[1];
      if (!retry.hidden) { retry.click(); await advance(400); } return [shown, a, [at(), centre()]];""")
    assert got[0] == said and got[1] == [7, 7, 1, 5, [9]]
    assert got[2] == ([9, 9] if status == 500 else [7, 7])


# 실패한 칸 위에 다른 것이 같은 주소의 칸을 쌓아 둔 때. ＋ 메뉴(`{fab:1}`)는 제가 history.back() 을 부르고, 시트는 `wdBack` 이 걷는다
_ON_TOP = {
    "fab": ("history.pushState({fab: 1}, '');", "history.back();"),
    "sheet": ("phone = true; const sheet = new Element0('div'); let shown = true; D.body.append(sheet); W.wdBack.panel(sheet, () => { shown = false; }, () => shown);",
              "shown = false; W.wdBack.panel(sheet, () => {}, () => shown);"),
}


@pytest.mark.parametrize("what", list(_ON_TOP))
@pytest.mark.parametrize("closing", ["person", "itself"])
def test_a_failure_under_someone_elses_entry_is_told_at_once_and_taken_back_later(what, closing):
    """맨 위가 우리 칸이 아니면 걷지 않는다 — 못 읽었다는 말은 바로 하고, 위의 것이 닫혀 우리 칸이 다시 맨 위로 오면 걷는다."""
    push, shut = _ON_TOP[what]
    got = _run(f"net.hold(9); press(9); await advance(20); {push} const n = H.i; net.free(9, 500); await advance(50); const told = [note(), centre(), H.i === n];"
               + ("history.back();" if closing == "person" else shut) + """ await advance(400); const after = [at(), centre(), H.i, note()];
      press(8); await advance(400); const next = [at(), centre(), H.i, hash().t]; history.back(); await advance(400); return [told, after, next, [at(), centre(), H.i]];""")
    assert got[0] == ["#9 둘레를 못 읽었다다시 읽기", 7, True]
    assert got[1] == [7, 7, 1, "#9 둘레를 못 읽었다다시 읽기"]
    assert got[2:] == [[8, 8, 2, "7"], [7, 7, 1]]


def test_a_press_while_something_still_lies_on_the_failed_entry_works():
    got = _run("""net.hold(9); press(9); await advance(20); history.pushState({fab: 1}, ''); net.free(9, 500); await advance(50);
      press(8); await advance(400); const a = [at(), centre(), hash().t, back().lastChild.textContent, note()]; history.back(); await advance(20); history.back(); await advance(400);
      const b = [at(), centre(), H.i]; press(9); await advance(400); return [a, b, [at(), centre(), H.i]];""")
    assert got == [[8, 8, "7", "#7", ""], [7, 7, 1], [9, 9, 2]]


def test_what_the_menu_opened_keeps_its_entry_when_the_failed_one_should_go():
    """＋ 메뉴가 닫히며 다른 창을 연다 — 걷기가 그 창의 칸을 먹지 않게 한 틈 기다린다."""
    got = _run("""net.hold(9); press(9); await advance(20); history.pushState({fab: 1}, ''); net.free(9, 500); await advance(50); history.back();
      await advance(1); history.pushState({sw: 1}, ''); await advance(400); const open = [state(), at()]; history.back(); await advance(400); return [open, at(), centre(), H.i];""")
    assert got == [[{"sw": 1}, 9], 7, 7, 1]


def test_a_back_by_the_person_at_the_moment_of_the_failure_goes_one_step_only():
    """두 뒤로가 겹쳐도 Navigation API 가 있으면 갈 칸을 이름으로 부르니 한 칸이다. 없으면 두 칸 가지만 그 자리의 이슈를 그린다."""
    walk = """press(8); await advance(400); net.hold(9); press(9); await advance(20); net.free(9, 500); history.back(); await advance(400); const a = [at(), centre(), H.i, !!note()];
      press(centre() + 1); await advance(400); return [a, at() === centre()];"""
    by_name = """const entries = () => H.es.map((e, i) => ({key: String(i), url: 'https://x' + e.url, sameDocument: i > 0}));
      W.navigation = {get currentEntry() { return {index: H.i}; }, entries, traverseTo(key) { setTimeout(() => { if (+key !== H.i) H.go(+key - H.i); }); return {committed: Promise.resolve(), finished: Promise.resolve()}; }};"""
    assert _run(walk, pre=by_name) == [[8, 8, 2, True], True]
    assert _run(walk) == [[7, 7, 1, False], True]      # 사람이 한 번 더 간 것이라 못 읽었다는 말은 거기 것이 아니다


def test_a_lost_popstate_does_not_freeze_the_screen():
    got = _run("""const go = H.go; H.go = () => {}; net.hold(9); press(9); await advance(20); net.free(9, 500); await advance(50); press(8); await advance(2000); H.go = go;
      return [at(), centre(), H.i, state().ar];""")
    assert got == [8, 8, 2, {"i": 8, "d": 1}]


# 새로 고친 뒤 — 밑의 칸은 아직 안 받은 이슈다. 7 이 가운데고 밑에 6(온 길 5)이 있다
_RELOADED = """H.es = [H.es[0], {url: '/console/issues/6/around#t=5&c=1,2,1.5', state: {ar: {i: 6, d: 1}}}, {url: '/console/issues/7/around#t=5.6', state: {ar: {i: 7, d: 2}}}]; H.i = 2; loc.hash = '#t=5.6';"""


@pytest.mark.parametrize("answered", [True, False])
def test_a_press_while_the_issue_reached_by_back_is_not_there_yet(answered):
    """뒤로 와서 아직 받는 중이거나 못 받았으면 지금 칸은 그려진 이슈의 것이 아니다. 자취와 「돌아가기」는 칸을 따르고, 그 칸의 자리를 덮지 않는다."""
    got = _run(("" if answered else "net.hold(6);") + """ net.hold(6); history.back(); await advance(20); """ + ("" if answered else "net.free(6, 500); await advance(20); net.hold(6);") + """
      press(8); await advance(400); const under = H.es[1].url; const a = [at(), centre(), hash().t, back().lastChild.textContent, H.i]; net.held.delete(6); back().click(); await advance(400);
      return [a, under, at(), centre(), H.i];""", pre=_RELOADED)
    assert got == [[8, 8, "5.6", "#6", 2], "/console/issues/6/around#t=5&c=1,2,1.5", 6, 6, 1]


# 찾기에서 고른 것처럼 아무 이슈나 고른다(`W.pick(번호)`)
_PICK = """let kitOf; Object.defineProperty(W, 'GK', {set(v) { kitOf = v; }, get() { return new Proxy(kitOf, {get: (o, k) => k === 'frame' ? (r, x) => { W.pick = x.onFind; return o.frame(r, x); } : o[k]}); }});"""


# 새로 고친 뒤 6 으로 뒤로 와서 받는 중에 8 을 눌렀다. 그림은 아직 7 이다
_BACK_THEN_PRESS = """net.hold(6); history.back(); await advance(20); net.hold(8); press(8); await advance(20);"""


def test_a_failed_press_while_back_was_still_loading_is_told():
    """걷고 서는 칸은 그려진 이슈의 것이 아니다. 뒤로 온 것처럼 그 이슈를 그리고, 그려진 뒤에 눌렀던 이슈를 못 읽었다고 말한다."""
    got = _run(_BACK_THEN_PRESS + """ net.free(8, 500); await advance(400); const a = [note(), centre(), at(), H.i];
      net.free(6); await advance(400); const b = [note(), centre(), at(), H.i, H.es.length, hash().c, [...net.asked]];
      root.all('.ar-note')[0].children[1].click(); await advance(400); const c = [note(), centre(), at(), hash().t, H.i, H.es.length];
      history.back(); await advance(400); return [a, b, c, [centre(), at(), H.i]];""", pre=_RELOADED)
    assert got[0] == ["#6 둘레를 읽는 중", 7, 6, 1]
    assert got[1] == ["#8 둘레를 못 읽었다다시 읽기", 6, 6, 1, 3, "1,2,1.5", [6, 8, 6]]      # 자리는 그 칸에 적힌 대로다
    assert got[2:] == [["", 8, 8, "5.6", 2, 3], [6, 6, 1]]      # 다시 읽기는 그 칸에서 한 칸만 쌓는다


def test_when_the_issue_reached_by_back_fails_too_its_own_line_stands():
    got = _run(_BACK_THEN_PRESS + """ net.free(8, 500); await advance(400); net.free(6, 500); await advance(400); const a = [note(), centre(), at(), H.i];
      root.all('.ar-note')[0].children[1].click(); await advance(400); return [a, [note(), centre(), at(), H.i]];""", pre=_RELOADED)
    assert got == [["#6 둘레를 못 읽었다다시 읽기", 7, 6, 1], ["", 6, 6, 1]]      # 6 을 다시 읽어도 8 의 말은 돌아오지 않는다


@pytest.mark.parametrize("meanwhile,want", [("press(9);", ["", 9, 9]), ("history.back();", ["", 5, 5])])
def test_a_move_while_that_issue_loads_drops_the_line(meanwhile, want):
    got = _run(_BACK_THEN_PRESS + " net.free(8, 500); await advance(400); " + meanwhile + """ await advance(400);
      return [note(), centre(), at()];""", pre=_RELOADED + "H.es[0].url = '/console/issues/5/around'; H.es[0].state = {ar: {i: 5, d: 0}};")
    assert got == want


def test_a_failure_under_another_entry_keeps_its_line_when_the_late_take_back_draws():
    """맨 위가 남의 칸이면 말은 바로 하고 걷기는 뒤로 미룬다 — 그때 걷고 선 칸의 이슈를 그려도 그 말은 남는다."""
    got = _run(_BACK_THEN_PRESS + """ history.pushState({fab: 1}, ''); net.free(8, 500); await advance(50); const a = [note(), centre()];
      history.back(); await advance(400); net.free(6); await advance(400); return [a, [note(), centre(), at(), H.i]];""", pre=_RELOADED)
    assert got == [["#8 둘레를 못 읽었다다시 읽기", 7], ["#8 둘레를 못 읽었다다시 읽기", 6, 6, 1]]


def test_the_late_take_back_does_not_carry_a_reading_line_over():
    """두 칸을 한 번에 물러 남의 칸 밑에 둔 칸에 서면 받던 것이 남아 있다 — 늦게 걷어 그릴 때 그 「읽는 중」은 옮기지 않는다."""
    got = _run(_BACK_THEN_PRESS + """ history.pushState({fab: 1}, ''); net.free(8, 500); await advance(50); net.hold(9); press(9); await advance(400); const a = note();
      H.go(-2); await advance(400); net.free(6); await advance(400); return [a, note(), centre(), at()];""", pre=_RELOADED)
    assert got == ["#9 둘레를 읽는 중", "", 6, 6]


@pytest.mark.parametrize("state", ["loading", "back-loading", "back-failed", "idle"])
def test_unfolding_writes_only_into_the_drawn_issues_own_entry(state):
    """받는 중이거나 못 받은 뒤의 칸은 다른 이슈의 것이다 — 펼친 묶음과 그 자리를 거기 적으면 그 이슈로 돌아왔을 때 남의 것이 선다."""
    reach = {"loading": "net.hold(30); W.pick(30); await advance(20);",
             "back-loading": "net.hold(6); history.back(); await advance(20);",
             "back-failed": "net.hold(6); history.back(); await advance(20); net.free(6, 500); await advance(20);",
             "idle": ""}[state]
    pre = _RELOADED + _PICK + "const data = reply(7); data.nodes.push(N(20), N(21)); data.from = [[20, ''], [21, '']]; first.textContent = JSON.stringify(data);"   # 언급한 둘은 접혀 있다
    got = _run(reach + """ const was = loc.hash; root.walk().find(e => e.attrs['data-pact'] === 'ar-all').click(); await advance(20);
      return [was, loc.hash];""", pre=pre)
    was, now = got
    if state == "idle":
        assert "o=" not in was and "o=" in now      # 묶음이 정말 있다 — 없으면 위의 셋은 아무것도 재지 않는다
    else:
        assert now == was


def test_the_drawn_issue_can_be_picked_after_leaving_it_by_back():
    """뒤로 와서 받는 중에 아직 그려져 있는 이슈를 고르면 새로 간다 — 주소와 그림이 갈린 채 멈추지 않는다. 못 받은 그 이슈를 고르면 그 칸에서 다시 읽는다."""
    got = _run("""net.hold(6); history.back(); await advance(20); W.pick(7); await advance(400); const a = [at(), centre(), hash().t, H.i];
      net.hold(6); history.back(); await advance(20); net.free(6, 500); await advance(20); W.pick(6); await advance(400); return [a, [at(), centre(), hash().t, H.i]];""", pre=_RELOADED + _PICK)
    assert got == [[7, 7, "5.6", 2], [6, 6, "5", 1]]


def test_a_stage_that_rests_before_it_is_returned_does_not_stop_the_screen():
    """느린 기기에서 무대는 지어지는 도중에(`GK.Stage` 가 돌아오기 전에) 첫 멈춤을 알린다 — 거기서 던지면 뒤의 스크립트가 통째로 안 돌아 빈 그림이다."""
    pre = """let kitOf; Object.defineProperty(W, 'GK', {set(v) { kitOf = v; }, get() { return new Proxy(kitOf, {get: (o, k) => k === 'Stage' ? (host, opt) => {
      opt.over({}, {}); opt.hit(1, 1, 1); opt.onRest([0, 0, 1]); return o.Stage(host, opt); } : o[k]}); }});"""
    assert _run("press(9); await advance(400); return [centre(), at(), !!root.all('.ar-links')[0].children.length];", pre=pre) == [9, 9, True]


def test_back_while_loading_cancels_and_keeps_the_picture():
    got = _run("""net.hold(9); press(9); await advance(300); history.back(); await advance(50); return [net.aborted, at(), centre(), root.all('.ar-note')[0].hidden, H.i];""")
    assert got == [[9], 7, 7, True, 1]


def test_back_brings_the_camera_and_the_unfolded_groups_and_the_button_does_the_same():
    got = _run("""typed('o'); await advance(400); GK.state.set({c: [11, 22, 1.5], o: 'm.p7'}); press(9); await advance(400); const a = [hash().t, back().textContent, back().hidden];
      const kept = H.es[1].url; back().click(); await advance(50); return [a, kept.includes('o=m.p7'), at(), centre(), hash().o, H.i, net.asked];""",
               pre="W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false}; D.documentElement.cls.add('hkon');")
    assert got == [["7", "undo돌아가기#7", False], True, 7, 7, "m.p7", 1, [9]]


def test_a_trail_that_came_with_the_address_moves_without_leaving():
    """주소로 온 자취는 밑에 우리 칸이 없다 — 「돌아가기」는 칸을 쌓지도 떠나지도 않고 고쳐 적는다. 남의 state 열쇠는 남는다."""
    got = _run("""const a = [back().hidden, back().textContent]; back().click(); await advance(400); return [a, at(), centre(), H.i, H.es.length, state(), hash().t];""",
               pre="loc.hash = '#t=5.6'; H.es[1].url += loc.hash;")
    assert got == [[False, "undo돌아가기#6"], 6, 6, 1, 2, {"keep": 5, "ar": {"i": 6, "d": 0}}, "5"]


def test_a_young_answer_is_reused_and_an_old_one_asked_again():
    got = _run("""press(9); await advance(400); history.back(); await advance(400); press(9); await advance(400); const a = [...net.asked]; history.back(); await advance(400);
      const real = Date.now; Date.now = () => real() + 61000; press(9); await advance(400); return [a, net.asked, centre()];""")
    assert got == [[9], [9, 9], 9]


def test_every_move_tells_the_shell_what_back_does():
    """뒤로의 이름은 지금 칸에서 물러서면 서는 곳이다. 받는 동안에는 아직 그려진 이슈다. 주소로 온 자취는 이 문서의 칸이 아니라 뒤로의 이름이 아니다."""
    pre = "const told = []; W.wdStage = {restage: at => told.push([at.name, at.back, at.sub, at.parent.join()])}; const recents = []; W.wdRecentMoved = name => recents.push(name);"
    got = _run("""const last = () => told[told.length - 1], out = [last()]; net.hold(9); press(9); await advance(20); out.push(last()); net.free(9); await advance(400); out.push(last());
      net.hold(10); press(10); await advance(20); net.free(10, 500); await advance(50); out.push(last()); history.back(); await advance(400); out.push(last()); return [out, recents];""", pre=pre)
    assert got[0] == [["#7 둘레", "", "이슈 7", "/issues/7,#7 정보"], ["#7 둘레", "#7 둘레", "이슈 7", "/issues/7,#7 정보"], ["#9 둘레", "#7 둘레", "이슈 9", "/issues/9,#9 정보"],
                      ["#9 둘레", "#7 둘레", "이슈 9", "/issues/9,#9 정보"], ["#7 둘레", "", "이슈 7", "/issues/7,#7 정보"]]
    assert got[1] == ["#7 둘레", "#9 둘레", "#7 둘레"]
    assert _run("return told[told.length - 1][1];", pre=pre + "loc.hash = '#t=5.6'; H.es[1].url += loc.hash;") == ""


def test_back_is_named_again_when_a_card_entry_left_by_a_reload_goes():
    """폰(셸 없음)에서 카드를 연 채 새로 읽으면 같은 주소의 카드 칸에 선다. 그 칸이 걷히면 주소는 그대로여도 뒤로의 이름은 우리 칸의 것이다."""
    pre = """const told = []; W.wdStage = {restage: at => told.push(at.back)}; loc.hash = '#t=5.6'; const url = H.es[1].url + loc.hash;
      H.es = [H.es[0], {url, state: {ar: {i: 7, d: 1}}}, {url, state: {bk: 1}}]; H.i = 2;"""
    got = _run("const was = told[told.length - 1]; history.back(); await advance(400); return [was, told[told.length - 1], H.i];", pre=pre)
    assert got == ["", "#6 둘레", 1]


# 무대의 받는 쪽(`W.opt`)과 무대(`W.S`)를 꺼내 둔다. `spot(번호)` 는 그 점의 화면 자리
_STAGE = """let kitOf; Object.defineProperty(W, 'GK', {set(v) { kitOf = v; }, get() { return new Proxy(kitOf, {get: (o, k) => k === 'Stage' ? (host, opt) => { W.opt = opt; return W.S = o.Stage(host, opt); } : o[k]}); }});
const spot = id => { for (let x = -400; x < 400; x += 6) for (let y = -400; y < 400; y += 6) if (W.opt.hit(x, y, 4) === id) return W.S.toScreen(x, y); };
const touch = (type, id, more) => { const [x, y] = spot(id); fire(root.all('.gk-stage')[0], type, {pointerId: 1, pointerType: 'touch', isPrimary: true, clientX: x, clientY: y, button: 0, ...more}); };"""


def test_a_resting_mouse_or_a_touching_finger_fetches_ahead_once():
    got = _run("""net.hold(8); W.opt.onHover(8); await advance(60); const passing = [...net.asked]; await advance(200); const resting = [...net.asked]; W.opt.onHover(-1); W.opt.onHover(8); await advance(300);
      touch('pointerdown', 9); touch('pointerup', 9); const both = [...net.asked]; net.free(8); await advance(400); return [passing, resting, both, centre(), net.asked];""", pre=_STAGE)
    assert got == [[], [8], [8, 9], 9, [8, 9]]          # 스쳐 가면 안 받고, 받는 중이거나 받아 둔 것은 다시 묻지 않는다


def test_a_press_joins_the_answer_already_on_its_way_and_cancelling_leaves_it():
    got = _run("""net.hold(9); W.opt.onHover(9); await advance(200); press(9); await advance(20); const joined = [...net.asked]; history.back(); await advance(50); const kept = [...net.aborted];
      net.free(9); await advance(50); const still = centre(); press(9); await advance(50); return [joined, kept, still, centre(), net.asked];""", pre=_STAGE)
    assert got == [[9], [], 7, 9, [9]]


@pytest.mark.parametrize("line,asked", [("{saveData: true}", []), ("{type: 'cellular'}", []), ("{type: 'wifi'}", [8])])
def test_nothing_is_fetched_ahead_on_a_line_that_costs(line, asked):
    assert _run("W.opt.onHover(8); await advance(300); return net.asked;", pre=_STAGE + f"navigator.connection = {line};") == asked


def test_the_shell_edge_and_the_centre_are_not_fetched_ahead():
    assert _run("touch('pointerdown', 8, {wdStageEdge: true}); W.opt.onHover(7); await advance(300); return net.asked;", pre=_STAGE) == []


# 답을 갈아 둘 수 있는 서버. `later(초)` 는 시계만 민다
_CHANGES = """let said = {}; const fetch0 = globalThis.fetch; set('fetch', async (url, o) => { const r = await fetch0(url, o), json = r.json; r.json = async () => ({...await json(), at: String(Math.random()), ...said}); return r; });
const real = Date.now; let shift = 0; Date.now = () => real() + shift; const later = s => { shift += s * 1000; }; const wake = () => fire(D, 'visibilitychange');"""


def test_an_old_answer_is_fetched_again_when_the_screen_comes_back():
    """30초가 안 됐으면 묻지 않는다. 달라졌으면 그 자리에서 다시 그린다 — 카메라, 짚은 이슈, 펼친 묶음, 자취는 그대로고 말하지 않는다."""
    got = _run("""typed('ArrowDown'); await advance(400); GK.state.set({o: 'm'}); const keep = () => [W.S.cam.x, W.S.cam.y, W.S.cam.k, hash().c, hash().o, H.es.length], was = keep(), spoken = root.all('.gk-live')[0].textContent;
      later(20); wake(); await advance(50); const young = [...net.asked]; later(20); wake(); await advance(400); const same = [...net.asked, links().length];
      said = {kids: {7: [8]}, nodes: reply(7).nodes.slice(0, 2)}; later(40); wake(); await advance(400);
      return [young, same, links().length, JSON.stringify(keep()) === JSON.stringify(was), root.all('.gk-live')[0].textContent === spoken, note(), net.asked];""",
               pre=_STAGE + _CHANGES + "W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false}; D.documentElement.cls.add('hkon');")
    young, same, now, kept, quiet, said, asked = got
    assert young == [] and same[0] == 7 and now == same[1] - 1 and kept and quiet and said == "" and asked == [7, 7]


def test_a_new_answer_waits_for_the_finger_and_a_failure_is_silent():
    got = _run("""const n = () => links().length, was = n(); later(40); net.hold(7); wake(); await advance(20); net.free(7, 500); await advance(400); const failed = [n() === was, note()];
      said = {kids: {7: [8]}, nodes: reply(7).nodes.slice(0, 2)}; touch('pointerdown', 7, {clientY: 700}); wake(); await advance(600); const held = n() === was;
      fire(root.all('.gk-stage')[0], 'pointercancel', {pointerId: 1, pointerType: 'touch', isPrimary: true}); await advance(900); return [failed, held, was - n(), net.asked];""", pre=_STAGE + _CHANGES)
    assert got == [[True, ""], True, 1, [7, 7]]


def test_back_to_an_old_centre_draws_at_once_and_refreshes_behind():
    got = _run("""press(9); await advance(400); later(40); net.hold(7); history.back(); await advance(20); const now = [centre(), note(), links().length]; said = {kids: {7: [8]}, nodes: reply(7).nodes.slice(0, 2)};
      net.free(7); await advance(900); return [now, links().length, note()];""", pre=_STAGE + _CHANGES)
    assert got[0][:2] == [7, ""] and got[1] == got[0][2] - 1 and got[2] == ""


def test_a_centre_that_got_a_new_number_moves_over_to_it():
    """보는 사이에 팀 번호를 받으면 서버는 옛 번호에 새 번호의 둘레를 답한다 — 주소, 가운데, 이름이 새 번호로 간다. 칸은 늘지 않고 보던 자리도 그대로다."""
    got = _run("""await advance(400); const cam = () => [W.S.cam.x, W.S.cam.y, W.S.cam.k].join(), was = [cam(), H.es.length];
      later(40); said = reply(9); wake(); await advance(900);
      return [at(), centre(), D.title, state().ar, H.es.length - was[1], cam() === was[0], !!hash().c, note()];""", pre=_STAGE + _CHANGES)
    assert got == [9, 9, "관제소 · #9 둘레", {"i": 9, "d": 0}, 0, True, True, ""]


def test_a_card_opened_while_loading_follows_to_the_new_centre():
    """답을 기다리는 사이에 Space 로 연 카드는 아직 앞 가운데의 것이다 — 가운데가 바뀌면 카드도 새 이슈의 것이 된다."""
    got = _run("""await advance(400); net.hold(9); press(9); await advance(300); typed(' '); await advance(300); const was = [centre(), GK.card.k];
      net.free(9, 200); await advance(900); return [was, centre(), GK.card.k];""", pre="W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false}; D.documentElement.cls.add('hkon');")
    assert got == [[7, 7], 9, 9]


def test_a_new_number_keeps_the_opened_pack_of_the_centre_open():
    """펼친 송이의 열쇠에는 번호가 든다 — 옛 번호로 남으면 송이가 말없이 접히고 「모두 펼치기」만 눌린 채로 선다. 남의 송이는 그대로다."""
    got = _run("""await advance(400); H.replaceState(H.state, '', '#c=' + hash().c + '&o=p7.p8'); fire(W, 'hashchange'); await advance(400); const was = hash().o;
      later(40); said = reply(9); wake(); await advance(900); return [was, at(), hash().o.split('.').sort()];""", pre=_STAGE + _CHANGES)
    assert got == ["p7.p8", 9, ["p8", "p9"]]


def test_the_card_follows_a_new_number_and_closing_it_does_not_bring_the_old_picture_back():
    """폰(셸 없음)의 카드는 같은 주소의 칸이다 — 번호가 바뀐 뒤에 닫으면 옛 번호의 칸에 내려선다. 받아 둔 옛 답이 아니라 새 답으로 그린다."""
    pre = "phone = true; W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false}; D.documentElement.cls.add('hkon');"
    got = _run("""typed(' '); await advance(600); later(40); said = reply(9); wake(); await advance(900); const card = [GK.card.k, at(), centre(), H.i];
      net.hold(7); GK.card.close(); await advance(900); return [card, [at(), centre(), H.i]];""", pre=pre + _STAGE + _CHANGES)
    assert got == [[9, 9, 9, 2], [9, 9, 1]]


def test_keys_rest_when_shortcuts_are_off_or_someone_types():
    got = _run("""const typing = () => { typed('ArrowRight'); typed('Enter'); }; const seen = [];
      typing(); await advance(400); seen.push(centre()); D.documentElement.cls.add('hkon'); W._kb0.isEdit = () => true; typing(); await advance(400); seen.push(centre());
      W._kb0.isEdit = () => false; typed('j'); typed('Enter'); await advance(400); seen.push(centre()); typed('Backspace'); await advance(400); seen.push(centre()); return seen;""",
               pre="W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false};")
    assert got == [7, 7, 8, 7]


def test_the_head_link_to_a_separate_window_follows_the_centre():
    pre = """const pop = new Element0('a'); pop.setAttribute('href', '/console/issues/7/around?chrome=0'); pop.setAttribute('target', 'wd-pop-issues-7-around');
      D.querySelector = s => s === '.toppop' ? pop : null;"""
    got = _run("press(9); await advance(400); return [pop.attrs.href, pop.attrs.target];", pre=pre)
    assert got == ["/console/issues/9/around?chrome=0", "wd-pop-issues-9-around"]


def test_a_new_size_keeps_the_view_the_person_set():
    """옆 판이 서거나 처음 크기가 한 번 더 재일 때 배율이 1 로 돌아가면 뒤로 와도 보던 자리가 아니다."""
    pre = """const told = []; let high = 800; set('ResizeObserver', class { constructor(fn) { this.fn = fn; } observe() { told.push(this.fn); } disconnect() {} });
      Element0.prototype.getBoundingClientRect = () => ({left: 0, top: 0, width: 400, height: high, right: 400, bottom: high});
      Object.defineProperty(Element0.prototype, 'offsetTop', {get: () => 0});
      const resize = async h => { high = h; for (const fn of told) fn(); await advance(600); };"""
    pre += "D.documentElement.cls.add('hkon'); W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false};"
    got = _run("""const seen = [], zoomed = async () => { typed(']'); await advance(1200); seen.push(GK.state.get().c[2]); };
      await zoomed(); await zoomed(); await resize(790); await zoomed(); return seen;""", pre=pre)
    assert got[2] == pytest.approx(got[1] * 1.5, abs=.02)


def test_going_back_with_the_card_open_leaves_no_card_of_the_other_issue():
    """데스크톱은 카드가 기록 칸을 안 쌓아(web/backlayer.js) 뒤로가 앞 가운데로 간다 — 떠난 이슈의 카드가 남으면 안 된다."""
    got = _run("""press(9); await advance(400); typed(' '); await advance(400); const seen = [GK.card.k]; history.back(); await advance(600);
      return [...seen, GK.card.k, centre()];""", pre="W._kb0 = {...W._kb0, ch: e => e.key, isEdit: () => false}; D.documentElement.cls.add('hkon');")
    assert got == [9, -1, 7]


def test_names_are_measured_on_a_canvas_that_stands_in_the_page():
    """떼어 둔 캔버스는 문서의 `lang` 을 몰라 다른 글꼴로 잰다 — 폭이 좁게 재여 제목의 끝 글자와 번호가 겹쳤다."""
    got = _run("return root.all('canvas').map(c => [!!c.parent, 'hidden' in c.attrs]);")
    assert got[0] == [True, False] and got[-1] == [True, True]


def test_moving_is_told_and_the_links_follow():
    got = _run("""press(9); await advance(400); return [root.all('.gk-live')[0].textContent, links().filter(a => a.parent.tag === 'li').map(a => a.attrs.href),
      root.all('.ar-links')[0].children.slice(-1)[0].textContent, D.title];""")
    assert got[0].startswith("가운데 #9 이슈 9, 열림. 이 이슈 말고도 2건이 남았다. 언급한 이슈 0건")
    assert got[1] == ["/console/issues/9", "/console/issues/10/around", "/console/issues/11/around"]
    assert got[2] == "이어진 끝난 이슈 0건, 언급한 이슈 0건, 언급된 곳 0건" and got[3] == "관제소 · #9 둘레"


def test_a_new_size_keeps_the_place_a_person_chose():
    """새로 읽은 쪽은 글꼴과 머리가 선 뒤 높이가 몇 px 달라진다 — 주소로 온 자리를 처음 자리로 되돌리면 F5 와 뒤로가 자리를 잃는다."""
    got = _run("Element0.prototype.getBoundingClientRect = () => ({left: 0, top: 0, width: 400, height: 860}); fire(W, 'resize'); await advance(400); press(9); await advance(400); history.back(); await advance(400); return hash().c;",
               pre="Element0.prototype.offsetTop = Element0.prototype.offsetLeft = 0; loc.hash = '#c=30,20,2'; H.es[1].url += loc.hash;")
    assert got == "30,20,2"


@pytest.mark.parametrize("wheel", ["{deltaY: -100}", "{deltaY: -4, ctrlKey: true}"])
def test_zooming_with_a_wheel_or_a_trackpad_takes_the_legend_away(wheel):
    """범례를 남기면 다가가는 동안 그 자리를 비키느라 가운데의 글이 잘린다. 그림 밖의 휠(범례 위)은 막지 않는다 — 다른 곳의 스크롤이다."""
    got = _run(f"""const legend = root.all('.ar-key')[0], off = () => legend.hasAttribute('data-off'), before = off();
      const outside = fire(legend, 'wheel', {{deltaX: 0, deltaY: 40, deltaMode: 0}}).defaultPrevented; legend.removeAttribute('data-off');
      fire(root.all('.gk-stage')[0], 'wheel', {{deltaX: 0, deltaMode: 0, clientX: 200, clientY: 300, ...{wheel}}});
      return [before, outside, off()];""")
    assert got == [False, False, True]


@pytest.mark.parametrize("under, want", [("/issues/6/around", ["back"]), ("/issues/6", []), ("", [])])
def test_a_freshly_loaded_page_asks_the_shell_what_lies_below(under, want):
    """F5 나 이슈에 갔다 온 뒤에는 이 쪽의 깊이가 0 이다 — 셸이 바로 아래를 그 가운데라고 하면 고쳐 적지 않고 셸의 뒤로로 간다(자리와 펼친 묶음이 거기 있다)."""
    got = _run("const seen = []; history.back = () => seen.push('back'); back().click(); await advance(400); return [seen, at()];",
               pre="loc.hash = '#t=5.6'; H.es[1].url += loc.hash; set('parent', {wdDesk: {under: () => %s}});" % json.dumps(under))
    assert got == [want, 7 if want else 6]


def test_the_picture_never_gets_lower_than_a_hand_can_use():
    got = _run("set('innerHeight', 100); W.innerHeight = 100; fire(W, 'resize'); await advance(900); return root.style.height;")
    assert got == "160px"
