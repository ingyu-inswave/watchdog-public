"""web/map.js(이슈 #20806 판 3) — 「전체 지도」 화면의 누르기, 곳으로 다가가기, 고르기와 카드, 찾기, 나중에 받는 제목, 키, 주소. 진짜 파일을 graphkit 시험의
가짜 브라우저에 싣는다. 그림의 모습은 여기서 재지 않는다(브라우저 몫). 점과 이름이 어디에 섰는지는 셈(`MapLayout`)의 답을 엿들어 안다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import test_graphkit_js as kit
import test_river_js as river
import ui

# 지어낸 지도 — 곳 1(이슈 서른, 남은 것 다섯), 곳 2(스물, 남은 것 하나), 곳 3(스물, 모두 끝남), 안 든 이슈 셋. 5000 은 그림에 없는 큰 창이다
_DATA = r"""
const n = [], e = [], m = [], block = (from, count, place, x, y, open) => {
  for (let i = 0; i < count; i++) n.push([from + i, x + i % 6 * 60, y + Math.floor(i / 6) * 60, place, i ? place === 3 ? 6 : 1 : count - 1, open[i] || 0, 1, open[i] ? null : 9]);
};
block(100, 30, 1, -1500, -300, {0: 2, 5: 1, 12: 3, 17: 2, 29: 1});
block(200, 20, 2, 600, -900, {3: 1});
block(300, 20, 3, 500, 700, {});
for (let i = 0; i < 3; i++) n.push([900 + i, 1500, 900 + i * 150, 0, 0, 1, 2, null]);
const spotOf = new Map(n.map((d, i) => [d[0], i]));
for (const [from, count] of [[100, 30], [200, 20], [300, 20]]) for (let i = 1; i < count; i++) (i % 2 ? e : m).push(spotOf.get(from), spotOf.get(from + i));
const titleOf = id => '지어낸 이슈 ' + id;
const answer = {ok: true, at: '2026-12-30T04:40:00', made: '2026-12-30T04:50:12', scope: '', day0: '2026-12-01', size: 3000, lone: [1500, 1050, 300], n, e, m,
  p: [[1, '시험과 게이트', 30], [2, '폰 앱', 20], [3, '문서', 20]], t: Object.fromEntries(n.filter(d => d[5] || d[4] > 13).map(d => [d[0], titleOf(d[0])]))};
/* 가짜 서버 — 물은 것을 적고 `wait` ms 뒤에 답한다. `slow` 는 그 번호의 답만 늦춘다 */
const asked = [], server = {wait: 0, down: false, slow: {}, gone: [], now: () => answer, run: null}, sent = [];
const nodeOf = id => ({id, t: titleOf(id), s: 'done', b: '2026-12-02T03:10:00', d: '2026-12-10T03:10:00', n: 3, hub: +(id === 5000), end: '완료', up: null, all: 0, left: 0, kids: 0, items: 0});
const nearOf = id => id === 5000 ? [[101, 1], [127, 1], [200, 0], [900, 0], [777, 0]] : id === 100 ? Array.from({length: 29}, (_, i) => [101 + i, i % 2 ? 0 : 1]) : [];
const served = q => q.has('i') ? {ok: true, node: nodeOf(+q.get('i')), near: nearOf(+q.get('i')).map(([k, own]) => [k, titleOf(k), 'done', own])}
  : q.has('titles') ? {ok: true, t: Object.fromEntries(n.filter(d => d[3] === +q.get('titles')).map(d => [d[0], titleOf(d[0])]))} : !q.has('find') ? server.now() : {ok: true, hits: [[5000, '큰 창', 'open'], [303, titleOf(303), 'done']]};
globalThis.fetch = (url, o = {}) => o.method === 'POST' ? (sent.push([url, String(o.body)]), server.run()) : new Promise((ok, no) => {
  const q = new URL(url).searchParams;
  asked.push([...q].filter(([k]) => k !== 'repo').map(p => p.join('=')).join('&'));
  if (o.signal) o.signal.addEventListener('abort', () => no(new Error('끊었다')));
  const down = server.down;
  setTimeout(() => { if (down) no(new Error('망이 없다')); else if (server.gone.includes(+q.get('i'))) ok({ok: false, status: 404}); else ok({ok: true, status: 200, json: async () => served(q)}); }, server.slow[q.get('i')] ?? server.wait);
});
"""

_PAGE = (river._PAGE.replace("rv-", "mp-").replace("/river", "/map").replace("['mp-find', 'mp-fit']", "['mp-fit', 'mp-find']")
         .replace("spyOn(globalThis, 'RiverLayout', a => { spyOn(a, 'names', f => (...x) => { const got = f(...x); names = got.names; plan = x[1]; seats = x[4].blocks; return got; }); return a; });",
                  "let model; spyOn(globalThis, 'MapLayout', a => { spyOn(a, 'layout', f => (...x) => { model = x[0]; return plan = f(...x); });"
                  " spyOn(a, 'place', f => (...x) => names = f(...x)); return a; });"))
_PAGE = _PAGE.replace("'offsetTop', {get()", "'offsetTop', {configurable: true, get()") + r"""
/* 되감기 띠와 「지금 보는 것」 한 줄은 낮다 — 첫 자리가 그 높이를 뺀다 */
for (const [name, of] of [['offsetHeight', {'imap-band': 80, 'imap-where': 20}], ['offsetTop', {'imap-where': 12}]]) {
  const {get} = Object.getOwnPropertyDescriptor(Element0.prototype, name);
  Object.defineProperty(Element0.prototype, name, {configurable: true, get() { const own = Object.keys(of).find(c => this.cls.has(c)); return own ? of[own] : get.call(this); }});
}
"""

_TOOLS = r"""
const GK = W.GK, ML = globalThis.MapLayout, card = () => GK.card.k, main = () => root.all('.gk-main')[0], cardBox = () => root.all('.gk-card')[0];
const pt = (x, y) => ({pointerId: 1, pointerType: phone ? 'touch' : 'mouse', isPrimary: true, button: 0, clientX: x, clientY: y});
const tapAt = async ([x, y], wait = 900) => { fire(S.host, 'pointerdown', pt(x, y)); await advance(30); fire(S.host, 'pointerup', pt(x, y)); await advance(wait); };
const seat = id => S.toScreen(...plan.at[id]), key = async (k, more) => { const e = fire(D.activeElement, 'keydown', {key: k, ...more}); await advance(900); return e.defaultPrevented; };
const hash = () => { const s = GK.state.get(); return [s.i ?? null, s.p ?? null]; }, middle = b => S.toScreen((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2);
const press = async name => { const b = root.all('button').find(b => (b.attrs['aria-label'] || b.textContent) === name); if (!b) return false; b.click(); await advance(900); return true; };
const toWhole = async () => { root.all('button').find(b => b.attrs['data-pact'] === 'mp-fit').click(); await advance(900); };
const back = async () => { H.back(); await advance(900); }, zoom = () => S.cam.k / plan.whole, where = () => root.all('.imap-where')[0], off = e => 'data-off' in e.attrs;
"""

PHONE = "phone = true; size = {width: 390, height: 640};"


def _run(body, pre="", at=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — map.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([kit._ENV, _DATA, _PAGE, pre, f"loc.hash = {json.dumps(at)}; H.es[1].url += {json.dumps(at)};", "first.textContent = JSON.stringify(answer);",
                       str(ui.FEEL_JS), str(ui.BACKLAYER_JS), str(ui.GRAPHKIT_JS), str(ui.MAP_LAYOUT_JS), str(ui.MAP_JS), _TOOLS,
                       "(async function(){ await advance(1000);" + body + "})().then(v => { console.log(JSON.stringify(v ?? null)); process.exit(0); },"
                       " e => { console.error(e); process.exit(1); });"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


both = pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "phone"])


# ── 누르기의 차례 ───────────────────────────────────────────────────

@both
def test_every_dot_of_a_place_answers_with_its_own_card(pre):
    """곳에 다가가 보이는 점의 한가운데를 누르면 그 점의 카드다. 끝난 점이 제목의 글자 밑에 가렸으면 눈에 보이는 그 제목의 카드다."""
    got = _run("""await press('시험과 게이트'); const bad = []; let n = 0;
      for (const id of model.placeOf(1).ids) { const [x, y] = seat(id); if (x < 2 || y < 2 || x > S.w - 2 || y > S.h - 2) continue; n++;
        const [px, py] = plan.at[id], over = names.find(({box: b}) => px >= b.x0 && px <= b.x1 && py >= b.y0 && py <= b.y1), want = over ? over.issue : id; if (over && model.get(id).open) bad.push('안 끝난 점이 가렸다');
        await tapAt([x, y]); const said = cardBox().textContent; if (card() !== want || !said.includes('#' + want)) bad.push([id, card()]); GK.card.close(); await advance(900); }
      return [n, bad];""", pre)
    assert got[0] >= 25 and got[1] == []


@both
def test_on_the_whole_map_a_name_goes_to_its_place_and_an_open_dot_is_chosen(pre):
    got = _run("""const name = names.find(n => n.place === 2); await tapAt(middle(name.box)); const a = [hash(), card(), where().textContent];
      await toWhole(); await tapAt(seat(117)); return [a, hash(), card()];""", pre)
    assert got == [[[None, "2"], -1, "폰 앱20건 가운데 1건 남음"], ["117", None], 117]


def test_a_linked_dot_and_its_name_win_over_a_dot_that_stepped_back():
    """고른 이슈가 있으면 도드라진 이웃이 먼저고, 물러난 점은 손가락이 그 위일 때만이다. 빈 데는 카드를 닫는다."""
    got = _run("""await press('폰 앱'); await tapAt(seat(200)); const label = names.find(n => n.issue === 203); await tapAt(middle(label.box)); const byName = card();
      await tapAt(seat(210)); const other = card(); await tapAt([S.w - 330, S.h - 4]); return [byName, other, card(), hash()];""")
    assert got == [203, 210, -1, [None, "2"]]


@both
def test_a_press_on_drawn_text_belongs_to_the_text_even_over_a_finished_dot(pre):
    """곳에 다가갔거나 이슈를 골랐을 때 — 사람은 눈에 보이는 글자를 누른다. 글자 밑에 가린 끝난 점이 아니다. 글자 옆의 점은 그 점이다."""
    got = _run("""const under = (label, dot) => { const [x, y] = plan.at[dot], w = 40 / S.cam.k, h = 9 / S.cam.k; label.box = {x0: x - w, x1: x + w, y0: y - h, y1: y + h}; return S.toScreen(x, y); };
      await press('폰 앱'); const a = under(names.find(n => n.issue === 203), 210); await tapAt(a); const inPlace = card(); GK.card.close(); await advance(900);
      await tapAt(seat(200)); const b = under(names.find(n => n.issue === 203), 210); await tapAt(b); const chosen = card(); await tapAt(seat(211)); return [inPlace, chosen, card()];""", pre)
    assert got == [203, 203, 211]


@both
def test_a_press_on_drawn_text_belongs_to_the_text_when_the_near_picture_has_no_place(pre):
    """카드를 닫거나 손으로 키우면 곳 없이 다가간 그림이 남는다(독립 확인 2회차). 제목은 거기서도 눈에 보이는 글자이고, 글자의 곁도 가까운 점보다 먼저다."""
    got = _run("""const put = (issue, dot, up) => { const [x, y] = plan.at[dot], w = 40 / S.cam.k, h = 9 / S.cam.k, d = up / S.cam.k;
        names.find(n => n.issue === issue).box = {x0: x - w, x1: x + w, y0: y - d - h, y1: y - d + h}; return S.toScreen(x, y); };
      S.zoomBy(5, ...seat(203)); await advance(900); const free = [hash(), card(), zoom() > 1.8]; await tapAt(put(203, 210, 0)); const text = card(); GK.card.close(); await advance(900);
      const k = S.cam.k, [x, y] = plan.at[210], low = y + (ML.radius(model, 210, k) + 5) / k; names.find(n => n.issue === 203).box = {x0: x - 40 / k, x1: x + 40 / k, y0: low + 3 / k, y1: low + 21 / k};
      await tapAt(S.toScreen(x, low)); const beside = card(); GK.card.close(); await advance(900); const again = hash(); await tapAt(seat(211)); return [free, text, beside, again, card()];""", pre)
    assert got == [[[None, None], -1, True], 203, 203, [None, None], 211]



# 겹쳐 선 두 점 — 이웃 많은 #111 은 아흐레에, 이웃 하나인 #110 은 열이틀에 끝났고 둘 다 #100 과 이어졌다. 끝난 점을 칠한 차례를 `laid` 에 적는다(나중 것이 위에 보인다. film 은 되감은 날의 판에 칠한 것 — 테두리 굵기로 안다)
_STACKED = """for (const d of answer.n) { if (d[0] === 110) { [d[1], d[2]] = answer.n[11].slice(1, 3); d[1] += 1; d[7] = 12; } if (d[0] === 111) d[4] = 8; }"""
_LAID = r"""
let laid = [];
const paintDots = GK.dots;
GK.dots = function* (ctx, v, ks, pos, o) { const film = o.lineWidth === .6; for (const k of ks) if (pos[k]) laid.push([k, v.sx(pos[k][0]) - (v.w - S.w) / 2, v.sy(pos[k][1]) - (v.h - S.h) / 2, o.r(k), film]); yield* paintDots(ctx, v, ks, pos, o); };
const onTop = ([x, y], film = false) => laid.filter(q => q[4] === film && Math.hypot(q[1] - x, q[2] - y) <= q[3]).pop()?.[0] ?? null;
"""


@both
def test_of_two_linked_dots_that_overlap_the_one_seen_on_top_answers(pre):
    """전체를 보며 이슈를 고르면 이어진 점이 덧그려진다. 겹친 점의 가운데를 누르면 거기 보이는 점의 카드다 — 밑에 깔린 점이 아니다."""
    got = _run(_LAID + """await tapAt(seat(100)); const chosen = card(), out = []; for (const id of [110, 111]) { laid = []; S.repaintOver(); await advance(50); const seen = onTop(seat(id)); await tapAt(seat(id)); out.push([seen, card()]); await tapAt(seat(100)); }
      return [chosen, Math.hypot(seat(110)[0] - seat(111)[0], 0) < 1, out];""", pre + _STACKED)
    assert got[:2] == [100, True] and got[2][0][0] in (110, 111) and all(seen == opened for seen, opened in got[2]), got



@both
@pytest.mark.parametrize("lit, other, choose", [(203, 310, "await tapAt(seat(200));"), (205, 310, "")], ids=["chosen", "place"])
def test_a_dot_right_under_the_finger_wins_over_a_lit_one_that_is_only_near(pre, lit, other, choose):
    """도드라진 점(고른 이슈와 이어졌거나 다가간 곳의 점)은 2px 비켜 눌러도 눌리지만, 손가락이 바로 다른 점 위면 그 점이다. 다른 점의 한가운데가 도드라진 점의
    둘레에서 1.5px 떨어지게 다가가 누른다."""
    near = f"for (const d of answer.n) if (d[0] === {other}) {{ const at = answer.n.find(q => q[0] === {lit}); [d[1], d[2]] = [at[1] + 8, at[2]]; }}"
    got = _run(f"""await press('폰 앱'); {choose} const lit = {lit}, other = {other}, gap = k => Math.hypot(plan.at[lit][0] - plan.at[other][0], plan.at[lit][1] - plan.at[other][1]) * k - ML.radius(model, lit, k); let lo = .05, hi = 4; for (let i = 0; i < 60; i++) {{ const k = (lo + hi) / 2; if (gap(k) < 1.5) lo = k; else hi = k; }}
      S.jump([...plan.at[lit], hi]); await advance(900); names.length = 0; const was = hash(); await tapAt(seat(other)); const [x, y] = seat(lit); const said = card(); GK.card.close(); await advance(900); return [was, said];""", pre + near)
    assert got == [["200" if choose else None, "2"], other], got


@both
def test_of_two_open_dots_that_overlap_in_a_place_the_one_seen_on_top_answers(pre):
    """곳으로 다가간 그림은 안 끝난 점을 이웃 많은 것부터 덧그린다 — 큰 점에 얹힌 작은 점이 보이고, 눌러도 그 점이다."""
    near = "{ const small = answer.n.find(q => q[0] === 105), big = answer.n.find(q => q[0] === 100); [small[1], small[2]] = [big[1] + 12, big[2]]; }"
    got = _run("""const lamps = [], paint = GK.live; GK.live = (c, x, y, r, ...rest) => { lamps.push([x, y, r]); return paint(c, x, y, r, ...rest); };
      await press('시험과 게이트'); lamps.length = 0; S.repaintOver(); await advance(50); const [x, y] = seat(105), at = id => Math.hypot(seat(id)[0] - x, seat(id)[1] - y);
      const top = lamps.filter(q => Math.hypot(q[0] - x, q[1] - y) <= q[2]).pop(), seen = [105, 100].find(id => Math.hypot(seat(id)[0] - top[0], seat(id)[1] - top[1]) < .5);
      names.length = 0; const inside = at(100) < ML.radius(model, 100, S.cam.k); await tapAt([x, y]); return [inside, seen, card()];""", pre + near)
    assert got == [True, 105, 105], got


@both
def test_a_small_linked_dot_answers_as_far_as_it_is_drawn(pre):
    """고른 이슈와 이어진 끝난 점은 작아도 2.6px 로 키워 그린다. 그 원 안을 누르면 밑에 물러난 다른 점이 있어도 이어진 점이다."""
    near = "{ const lit = answer.n.find(q => q[0] === 103), other = answer.n.find(q => q[0] === 310); [other[1], other[2]] = [lit[1] + 12, lit[2]]; }"
    got = _run("""await tapAt(seat(100)); S.jump({...S.cam, k: .15}); await advance(900); names.length = 0; const [x, y] = seat(103), [a, b] = seat(310), d = Math.hypot(a - x, b - y);
      const r = ML.radius(model, 103, S.cam.k), edge = (r + 2.6) / 2; await tapAt([x + (a - x) / d * edge, y + (b - y) / d * edge]); return [r < 2.5, Math.abs(d - edge) < r, card()];""", pre + near)
    assert got == [True, True, 103], got


# ── 곳으로 다가가기 ─────────────────────────────────────────────────

def test_a_place_pressed_in_the_sentence_by_key_leaves_the_focus_on_the_picture():
    """누른 이름은 첫 문장과 함께 걷힌다 — 초점이 몸통으로 떨어지면 안 된다."""
    got = _run("""const b = root.all('.imap-say')[0].all('button')[0]; b.focus(); fire(b, 'click', {detail: 0}); await advance(900); return [hash()[1], D.activeElement === S.host];""")
    assert got == ["1", True]


@both
def test_the_sentence_leads_to_a_place_and_whole_comes_back(pre):
    got = _run("""const first = root.all('.imap-say')[0].textContent, start = {...S.cam}, cap = root.all('.gk-cap')[0], near = () => 'data-near' in main().attrs, a = [off(cap), near()];
      await press('시험과 게이트'); const b = [off(cap), near(), zoom() > 1.3, where().textContent, hash()]; await toWhole();
      return [first, a, b, [off(cap), near(), Math.abs(S.cam.x - start.x) < 1 && Math.abs(S.cam.k / start.k - 1) < .001, hash(), GK.state.get().c ?? null]];""", pre)
    assert got == ["남은 9건은 시험과 게이트에 5건, 폰 앱에 1건 있고, 3건은 어느 곳에도 안 들었다. 흐린 1곳은 다 끝났다.", [False, False],
                   [True, True, True, "시험과 게이트30건 가운데 5건 남음", [None, "1"]], [False, False, True, [None, None], None]]


def test_dragging_far_away_lets_the_place_go_and_stays_there():
    got = _run("""await press('시험과 게이트'); S.panBy(900, 0); await advance(900); const cam = S.cam.x; await advance(900); return [hash(), S.cam.x === cam, zoom() > 1.3];""")
    assert got == [[None, None], True, True]


@both
def test_escape_and_back_take_off_the_card_and_then_the_place(pre):
    step = "await back();" if pre else "await key('Escape');"
    got = _run(f"await press('시험과 게이트'); await tapAt(seat(117)); const a = [card(), hash()]; {step} const b = [card(), hash(), zoom() > 1.3]; {step} return [a, b, [hash(), zoom() < 1.1]];", pre)
    assert got == [[117, ["117", "1"]], [-1, [None, "1"], True], [[None, None], True]]


@both
def test_an_address_with_an_issue_opens_its_card_without_moving_the_focus(pre):
    """주소로 연 카드는 아무도 누르지 않았다 — 초점이 그림으로 가면 그림 둘레에 고리가 선다."""
    got = _run("return [card(), D.activeElement === D.body];", pre, "#i=117")
    assert got == [117, True]


def test_closing_a_card_puts_the_picture_back_unless_a_hand_moved_it():
    got = _run("""const start = S.cam.y; await tapAt(seat(303)); const lifted = S.cam.y !== start; GK.card.close(); await advance(900); const home = Math.abs(S.cam.y - start) < 1;
      await tapAt(seat(303)); S.panBy(0, -60); await advance(900); const moved = S.cam.y; GK.card.close(); await advance(900); return [lifted, home, Math.abs(S.cam.y - moved) < 1];""", PHONE)
    assert got == [True, True, True]


# ── 제목을 나중에 받기 ──────────────────────────────────────────────

def test_titles_of_a_place_are_asked_once_and_again_after_a_failure_only_when_going_in():
    """모두 끝난 곳은 다가가면 끝난 이슈의 제목이 선다. 못 받으면 말없이 두고 다음에 다가갈 때 다시 청한다."""
    got = _run("""const n = () => asked.filter(a => a === 'titles=3').length, dive = async () => { S.zoomBy(2.4, S.w / 2, S.h / 2); await advance(900); };
      server.down = true; const box = names.find(n => n.place === 3).box; await tapAt(middle(box)); await dive(); S.panBy(20, 0); await advance(900); const a = [n(), root.all('.gk-card').length];
      server.down = false; await key('0'); await tapAt(middle(names.find(n => n.place === 3).box)); await dive(); const b = [n(), names.some(q => q.issue >= 301 && q.text)];
      S.panBy(20, 0); await advance(900); await key('0'); await tapAt(middle(names.find(n => n.place === 3).box)); await dive(); return [a, b, n()];""")
    assert got == [[1, 0], [2, True], 2]


# ── 카드 ────────────────────────────────────────────────────────────

def test_the_ring_comes_at_once_and_a_late_answer_is_dropped():
    """앞에 고른 이슈의 답이 늦게 와도 카드는 지금 고른 것의 번호다. 떠 있던 카드에도 앞 이슈의 번호가 남지 않는다."""
    got = _run("""server.slow = {117: 3000, 203: 1000}; await press('폰 앱'); await tapAt(seat(117), 0); const a = [hash()[0], card()];
      await toWhole(); await tapAt(seat(117), 100); await tapAt(seat(203), 100); const b = [hash()[0], card()]; await advance(1200); const c = card(); await advance(4000);
      await tapAt(seat(117), 60); const no = cardBox().textContent; return [b, c, card(), no.includes('#117') && !no.includes('#203'), cardBox().textContent.includes(titleOf(117))];""")
    assert got == [["203", -1], 203, 117, True, True]


def test_a_card_that_could_not_be_read_says_so_and_reads_again():
    got = _run("""server.down = true; await tapAt(seat(117)); const said = cardBox().textContent, a = [card(), said.includes('#117'), said.includes('못 읽었다'), 'data-rough' in root.attrs];
      server.down = false; await press('다시 읽기'); const now = cardBox().textContent; return [a, [card(), now.includes('못 읽었다'), 'data-rough' in root.attrs]];""")
    assert got == [[117, True, True, True], [117, False, False]]


def test_the_card_leads_to_the_place_and_to_the_issues_around_it():
    got = _run("""await tapAt(seat(117)); const links = cardBox().all('a').map(a => [a.textContent, a.attrs.href]); await press('시험과 게이트, 5건 남음'); return [links, card(), hash()];""")
    assert got == [[["이슈 열기", "/console/issues/117"], ["이슈 둘레", "/console/issues/117/around"]], -1, [None, "1"]]


# ── 찾기 ────────────────────────────────────────────────────────────

def test_a_window_found_lights_its_issues_and_names_the_places_it_touches():
    """큰 창은 그림에 점이 없다 — 닿은 이슈의 이름이 서고 카드가 많이 닿은 곳을 든다. 그림에 없는 이웃과 안 든 이슈는 곳으로 세지 않는다."""
    got = _run("""await key('/'); const input = root.all('input')[0]; input.value = '창'; fire(input, 'input'); await advance(900); await key('Enter'); await advance(900);
      const rows = cardBox().all('button').map(b => b.textContent), lit = names.map(n => n.issue).sort(); await press('시험과 게이트 2건'); return [card(), rows.filter(r => r.endsWith('건')), lit, hash()];""")
    assert got == [-1, ["시험과 게이트 2건", "폰 앱 1건"], [101, 127, 200, 900], [None, "1"]]


# ── 키 ──────────────────────────────────────────────────────────────

def test_number_keys_go_to_places_with_open_issues_and_nine_to_the_issues_in_no_place():
    got = _run("const out = []; for (const k of ['1', '2', '9', '0', '3']) out.push([await key(k), hash()[1]]); return out;")
    assert got == [[True, "1"], [True, "2"], [True, "0"], [True, None], [False, None]]


def test_j_and_k_go_round_the_open_issues_of_the_place():
    got = _run("await key('1'); const out = []; for (const k of ['j', 'j', 'j', 'j', 'j', 'j', 'k']) { await key(k); out.push(card()); } return [out, hash()[1]];")
    ids, place = got
    assert ids[0] == 100 and sorted(ids[:5]) == [100, 105, 112, 117, 129] and ids[5] == 100 and ids[6] == ids[4] and place == "1"


def test_an_arrow_takes_a_linked_dot_first_and_enter_opens_the_chosen_issue():
    """102 의 왼쪽에는 101 이 바로 있지만 이어진 것은 100 뿐이다 — 왼쪽은 이어진 100, 오른쪽은 이어진 것이 없어 다음 점이다."""
    got = _run("""await key('1'); await tapAt(seat(102)); await key('ArrowLeft'); const a = card(); await tapAt(seat(102)); await key('ArrowRight'); const b = card();
      let gone = 0; cardBox().all('a')[0].click = () => { gone++; }; S.host.focus(); await key('Enter'); return [a, b, gone];""")
    assert got == [100, 103, 1]


def test_escape_on_a_picture_that_was_only_enlarged_goes_back_to_the_whole():
    got = _run("S.zoomBy(3, 300, 300); await advance(900); const a = [zoom() > 1.3, 'data-near' in main().attrs]; const took = await key('Escape'); return [a, took, zoom() < 1.1, await key('Escape')];")
    assert got == [[True, True], True, True, False]


def test_the_consoles_keys_and_keys_while_typing_are_left_alone():
    got = _run("""const out = [await key('['), await key(']'), await key('ArrowLeft'), await key('1', {ctrlKey: true})]; const box = new Element0('input'); D.body.append(box); box.focus(); out.push(await key('1')); return [out, hash()];""")
    assert got == [[False] * 5, [None, None]]


# ── 주소와 크기 ─────────────────────────────────────────────────────

def test_the_address_carries_the_issue_the_place_and_the_camera():
    got = _run("""await press('시험과 게이트'); await tapAt(seat(117)); const s = GK.state.get(); return [s.i, s.p, Math.abs(s.c[2] / S.cam.k - 1) < .001];""")
    assert got == ["117", "1", True]


@both
def test_a_new_size_fits_the_whole_or_the_place_again(pre):
    turn = "size = phone ? {width: 844, height: 300} : {width: 500, height: 900}; fire(W, 'resize'); await advance(900);"
    got = _run(f"""const inside = id => {{ const [x, y] = seat(id); return x > 0 && y > 0 && x < S.w && y < S.h; }}; {turn} const all = model.ids.every(inside);
      await press('시험과 게이트'); size = {{width: 700, height: 700}}; fire(W, 'resize'); await advance(900); return [all, hash()[1], model.placeOf(1).open.every(inside), S.w];""", pre)
    assert got == [True, "1", True, 700]


def test_the_first_picture_of_a_wide_screen_keeps_open_dots_out_from_under_the_sentence():
    """글이 넓고 높으면(큰 글자) 지도가 오른쪽으로 더 비켜 선다 — 남은 점을 글이 덮지 않는다."""
    got = _run("return [model.open.every(id => { const [x, y] = seat(id); return x > 360 || y > 410; }), model.ids.every(id => seat(id)[0] < S.w)];",
               "Object.defineProperty(Element0.prototype, 'offsetWidth', {configurable: true, get() { return this.cls.has('gk-cap') ? 360 : 320; }});"
               "Object.defineProperty(Element0.prototype, 'offsetHeight', {configurable: true, get() { return this.cls.has('gk-cap') ? 360 : 40; }});")
    assert got == [True, True]


# ── 왼쪽의 ＋ 단추 ──────────────────────────────────────────────────

def _plus(rect):
    """콘솔의 ＋ 단추(.fabmain)를 `rect` 자리에 세우고, 지도가 그것 때문에 비운 폭(--mp-clear)을 적는다."""
    return ("const fab = new Element0('button'); let cleared = null; D.querySelector = s => s === '.fabmain' ? fab : null;"
            f"fab.getBoundingClientRect = () => ({rect}); root.style = {{setProperty(k, v) {{ if (k === '--mp-clear') cleared = v; }}}};")


_CORNER = "left: size.width - 70, right: size.width - 14, top: size.height - 70, bottom: size.height - 14, width: 56, height: 56"


def test_only_a_plus_button_that_lies_over_the_picture_pushes_the_map_aside():
    """데스크톱의 ＋ 는 그림 왼쪽의 레일에 있다 — 그것 때문에 지도가 밀리면 오른쪽 끝에 덩어리로 선다."""
    body = "return [cleared, S.cam.x, S.cam.k, Math.max(...model.ids.map(id => seat(id)[0]))];"
    bare = _run("return [S.cam.x, S.cam.k];")
    left = _run(body, _plus("{left: -122, right: -6, top: size.height - 70, bottom: size.height - 14, width: 116, height: 56}"))
    below = _run(body, _plus("{left: size.width - 70, right: size.width - 14, top: size.height + 10, bottom: size.height + 66, width: 56, height: 56}"))
    corner = _run(body, _plus("{" + _CORNER + "}"))
    assert [left[0], left[1:3]] == ["0px", bare] and [below[0], below[1:3]] == ["0px", bare]
    assert corner[0] == "70px" and corner[3] <= 1000 - 70


def _low_button(left, top):
    """「되감기」 단추를 그림의 (left, top) 에서 100×44 로 세운다. left, top 은 size 를 쓰는 js 식이다."""
    return ("const boxed = Element0.prototype.getBoundingClientRect; Element0.prototype.getBoundingClientRect = function () {"
            f" if (this.attrs['data-pact'] !== 'mp-rewind') return boxed.call(this); const x = {left}, y = {top};"
            " return {left: x, right: x + 100, top: y, bottom: y + 44, width: 100, height: 44}; };")


_UNDER = """const b = root.all('button').find(b => b.attrs['data-pact'] === 'mp-rewind').getBoundingClientRect(),
    under = model.open.filter(id => { const [x, y] = seat(id); return x > b.left - 4 && x < b.right + 4 && y > b.top - 4 && y < b.bottom + 4; });
  return [under, [S.cam.x, S.cam.y, S.cam.k]];"""


def test_on_a_lying_phone_the_rewind_button_covers_no_open_dot():
    """눕힌 폰은 단추 줄이 오른쪽 아래에 서는데, 그 밑에 든 안 끝난 점은 누를 수가 없었다. 첫 자리가 비켜 선다."""
    # 안 든 이슈를 오른쪽 맨 아래로 내린다
    lying = "phone = true; size = {width: 844, height: 390}; for (const d of answer.n) if (d[3] === 0) d[2] += 4000;"
    button = _low_button("size.width - 112", "size.height - 56")
    under, cam = _run(_UNDER, lying + button)
    plain = _run(_UNDER, lying)[1]
    assert under == [] and cam[2] > .8 * plain[2]   # 점이 벗어나는 만큼만 비킨다
    assert _run(_UNDER.replace("return [under,", "await press('시험과 게이트'); await toWhole(); return [under.concat(model.open.filter(id => { const [x, y] = seat(id); return x > b.left && x < b.right && y > b.top && y < b.bottom; })),"), lying + button)[0] == []


@pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "upright"])
def test_the_rewind_button_moves_the_first_picture_only_on_a_lying_phone(pre):
    assert _run("return [S.cam.x, S.cam.y, S.cam.k];", pre + _low_button("size.width - 112", "size.height - 56")) == _run("return [S.cam.x, S.cam.y, S.cam.k];", pre)


# ── 멎는다 ──────────────────────────────────────────────────────────

_FRAMES = "const raf = requestAnimationFrame; let frames = 0; set('requestAnimationFrame', f => { frames++; return raf(f); });"


@both
def test_a_screen_nobody_touches_asks_for_no_more_frames(pre):
    """물러남과 떠오름이 끝나면 판은 더 달라는 말을 하지 않는다 — 처음, 곳에 다가간 뒤, 카드를 연 뒤."""
    got = _run(_FRAMES + """const still = async () => { await advance(3000); frames = 0; await advance(3000); return frames; }; const out = [await still()];
      await press('시험과 게이트'); out.push(await still()); await tapAt(seat(117)); out.push(await still()); return [out, card()];""", pre)
    assert got == [[0, 0, 0], 117]


def test_names_stand_on_the_first_frame_after_a_flight():
    """도착한 장에서 바로 놓는다 — 한 장 뒤로 밀리면 느린 기기에서는 무거운 바탕 다시 그리기를 기다린 뒤에야 이름이 선다."""
    got = _run("""let arrived = 0, placed = 0; const was = ML.place; ML.place = (...a) => { if (!placed && !S.isMoving()) placed = clock; return was(...a); };
      const rest = S.opt.onRest; S.opt.onRest = a => { if (!arrived) arrived = clock; return rest(a); };
      await press('시험과 게이트'); return [arrived > 0, placed - arrived];""")
    assert got == [True, 0]


def test_the_ring_turns_without_placing_the_names_again():
    """답을 기다리는 동안 도는 것은 고리뿐이다 — 서 있는 이름은 그대로 그리고, 마우스 밑의 이름표도 다시 놓지 않는다."""
    got = _run(_FRAMES + """await press('시험과 게이트'); server.wait = 8000; await tapAt(seat(117), 0); fire(S.host, 'pointermove', pt(...seat(105))); await advance(900);
      let placed = 0; const was = ML.place; ML.place = (...a) => { placed++; return was(...a); }; frames = 0; await advance(1000);
      const turning = frames; return [turning > 30, placed];""")
    assert got == [True, 0]


def test_a_ring_that_does_not_turn_asks_for_no_frames():
    """움직임 줄이기에서는 고리가 서 있다 — 한 번 그리고 만다."""
    got = _run(_FRAMES + """GK.reduced = () => true; server.wait = 8000; await tapAt(seat(117), 900); frames = 0; await advance(1000); return [frames, hash()[0]];""")
    assert got == [0, "117"]


# ── 답 전에 물리기 ──────────────────────────────────────────────────

@both
def test_a_press_on_empty_ground_before_the_answer_undoes_the_choice(pre):
    """답이 오기 전에는 카드가 없다 — 그래도 빈 바닥은 고른 것을 물리고, 늦게 온 답은 버린다."""
    got = _run("""const cap = root.all('.gk-cap')[0]; server.wait = 2500; await tapAt(seat(303), 100); const a = [hash()[0], card()];
      await tapAt([4, S.h - 4], 100); const b = [hash()[0], card(), off(cap)]; await advance(4000); return [a, b, [hash()[0], card(), off(cap), 'data-rough' in root.attrs]];""", pre)
    assert got == [["303", -1], [None, -1, False], [None, -1, False, False]]


def test_escape_inside_a_place_undoes_an_unanswered_choice_before_the_place():
    got = _run("""await press('시험과 게이트'); server.wait = 2500; await tapAt(seat(117), 100); const a = [hash(), card()];
      await key('Escape'); const b = [hash(), card()]; await advance(4000); const c = [hash(), card()]; await key('Escape'); return [a, b, c, hash()];""")
    assert got == [[["117", "1"], -1], [[None, "1"], -1], [[None, "1"], -1], [None, None]]


# ── 점이 없거나 하나 ────────────────────────────────────────────────

@pytest.mark.parametrize("dots", ["[]", "[[100, 40, 60, 0, 0, 1, 1, null]]"], ids=["none", "one"])
def test_a_map_of_no_or_one_issue_still_has_a_camera(dots):
    """점이 모두 한 자리면 그림의 높이도 폭도 0이다 — 0/0 이 카메라에 들면 점이 화면 밖에 남는다."""
    got = _run("return [[S.cam.x, S.cam.y, S.cam.k].every(Number.isFinite), Number.isFinite(S.opt.min), model.ids.every(id => { const [x, y] = seat(id); return x > 0 && y > 0 && x < S.w && y < S.h; })];",
               f"answer.n = {dots}; answer.e = []; answer.m = []; answer.p = [];")
    assert got == [True, True, True]


# ── 큰 창을 연 채 크기가 바뀔 때 ────────────────────────────────────

@both
def test_a_new_size_keeps_the_issues_of_a_window_out_from_under_its_card(pre):
    turn = "size = phone ? {width: 600, height: 700} : {width: 900, height: 800}; fire(W, 'resize'); await advance(900);"
    got = _run("""root.all('button').find(b => b.attrs['data-pact'] === 'mp-find').click(); await advance(900);
      const input = D.documentElement.all('input')[0]; input.value = '창'; fire(input, 'input'); await advance(900); await key('Enter'); await advance(900);
      """ + turn + """ const room = [101, 127, 200, 900].map(id => { const [x, y] = seat(id); return phone ? y < S.h - 200 : x < S.w - 320; });
      return [cardBox().attrs['data-on'] === '', S.w, room.every(Boolean)];""", pre)
    assert got == [True, 600 if pre else 900, True]


# ── 화면의 말 ───────────────────────────────────────────────────────

def test_a_place_is_named_without_a_particle_and_read_with_breaks():
    """이름 뒤에 조사를 붙이지 않는다. 낭독 글은 이름과 수가 붙어 읽히지 않는다."""
    got = _run("""const over = async n => { fire(S.host, 'pointermove', pt(...middle(names.find(q => q.place === n).box))); await advance(900); return S.host.title; }, live = () => root.all('.gk-live')[0].textContent;
      const titles = [await over(2), await over(0)]; await press('시험과 게이트'); const said = [live()]; await tapAt(seat(117)); const way = cardBox().all('button').find(b => b.textContent.startsWith('시험과 게이트,'));
      titles.push(way.attrs.title); GK.card.close(); await toWhole(); await key('9'); said.push(live()); return [titles, said];""")
    assert got == [["폰 앱 가까이 보기", "어느 곳에도 안 든 이슈 가까이 보기", "시험과 게이트 가까이 보기"],
                   ["시험과 게이트, 30건 가운데 5건 남음", "어느 곳에도 안 든 이슈, 3건 모두 남음"]]


_CARD_ROWS = "const rows = () => cardBox().all('dt').map((dt, i) => [dt.textContent, cardBox().all('dd')[i].textContent]);\n"


@both
@pytest.mark.parametrize("issue, said", [(100, "모두 29건 (글에서 부른 것까지)"), (117, "모두 1건 (글에서 부른 것까지)"), (900, None), (5000, None)])
def test_the_card_says_how_many_issues_the_dot_is_linked_to(pre, issue, said):
    """점이 큰 까닭 — 점의 크기를 정하는 그 수다. 이어진 것이 없는 점(#900)과 점이 없는 큰 창(#5000)에는 줄이 없다."""
    got = _run(_CARD_ROWS + "return [card(), rows()];", pre, f"#i={issue}")
    names = [name for name, _ in got[1]]
    assert got[0] == issue and dict(got[1]).get("이어진 이슈") == said
    if said:
        assert names.index("이어진 이슈") + 1 == names.index("있는 곳")


def test_the_linked_count_stands_before_the_answer_and_when_it_fails():
    got = _run(_CARD_ROWS + """await press('시험과 게이트'); await tapAt(seat(117)); server.wait = 8000; await tapAt(seat(105), 500);
      const a = [card(), 'data-rough' in root.attrs, rows()]; await advance(9000);
      server.wait = 0; server.down = true; await tapAt(seat(112)); return [a, [card(), cardBox().textContent.includes('못 읽었다'), rows()]];""")
    assert got[0][:2] == [105, True] and ["이어진 이슈", "모두 1건 (글에서 부른 것까지)"] in got[0][2]
    assert got[1][:2] == [112, True] and ["이어진 이슈", "모두 1건 (글에서 부른 것까지)"] in got[1][2]


# ── 되감기 ──────────────────────────────────────────────────────────
# 지어낸 지도의 때: 하루(1.0)에 곳들의 이슈가 나고, 이틀(2.0)에 안 든 셋이 나고, 끝난 것은 아흐레(9.0)에 끝난다. 지금은 스무아흐레 새벽이다

_BAND = r"""
const turn = () => root.all('button').find(b => b.attrs['data-pact'] === 'mp-rewind'), band = () => root.all('.imap-band')[0], dayText = () => root.all('.imap-days')[0].children[0].textContent;
const t = () => GK.state.get().t ?? null, atDay = () => +t(), playing = () => band().all('button')[0].attrs['aria-label'] === '멈춤';
const RAIL = {left: 100, right: 390, top: 0, bottom: 44, width: 290, height: 44}, boxOf = Element0.prototype.getBoundingClientRect;
Element0.prototype.getBoundingClientRect = function () { return this.cls.has('imap-rail') ? RAIL : boxOf.call(this); };
const onBand = (type, x) => fire(root.all('.imap-days')[0], type, {pointerId: 7, isPrimary: true, button: 0, clientX: x});
const dragBand = async (from, to) => { onBand('pointerdown', from); onBand('pointermove', (from + to) / 2); onBand('pointermove', to); await advance(50); onBand('pointerup', to); await advance(400); };
"""


@both
def test_rewinding_runs_from_the_first_day_at_six_days_a_second_and_rests_today(pre):
    got = _run(_BAND + _FRAMES + """turn().click(); const a = dayText(); await advance(1000); const b = dayText(); await advance(2000); const c = [dayText().split(',')[0], playing(), band().parent === main()];
      await advance(3000); const d = [dayText().split(',')[0], playing(), t()]; frames = 0; await advance(3000); return [a, b.split(',')[0], c, d, frames];""", pre)
    start, second, third, end, still = got
    assert start.split(",")[0] == "12월 1일 남은 이슈 70건" and second in ("12월 6일 남은 이슈 73건", "12월 7일 남은 이슈 73건")
    assert third[1:] == [True, True] and third[0] in (f"12월 {d}일 남은 이슈 9건" for d in (17, 18, 19))
    assert end == ["12월 30일 남은 이슈 9건", False, "29"] and still == 0


def test_rewinding_does_not_run_by_itself_when_motion_is_reduced():
    got = _run(_BAND + """GK.reduced = () => true; turn().click(); await advance(2000); const a = [atDay(), playing()]; band().all('button')[0].click(); await advance(2500); const on = playing(); band().all('button')[0].click(); await advance(100); return [a, on, atDay() > 3];""")
    assert got == [[0, False], True, True]


@both
def test_a_press_on_the_band_stops_and_goes_on_and_a_drag_goes_to_that_day(pre):
    got = _run(_BAND + """turn().click(); await advance(1000); onBand('pointerdown', 300); onBand('pointerup', 300); await advance(100); const a = [playing(), atDay() < 7]; await advance(2000); const stood = atDay() < 7;
      onBand('pointerdown', 300); onBand('pointerup', 300); await advance(500); const on = playing(); await dragBand(120, 100 + 290 * 5.5 / ML.model(answer).now); return [a, stood, on, playing(), t(), dayText().split(',')[0]];""", pre)
    assert got == [[False, True], True, True, False, "5", "12월 6일 남은 이슈 73건"]


# 크롬은 단추 곁의 손가락을 단추에게 넘긴다 — 띠 끝의 손잡이를 잡은 누름은 단추에서 시작한다. 잡은 뒤의 click 은 브라우저가 단추에 안 주므로
# 여기서는 잡은 때(누를 때가 아니라 끌기가 시작할 때)를 잰다. click 이 정말 안 가는지는 `tests/live/map-back.mjs` 가 잰다
_PRESS = r"""
const taken = []; let clicks = 0;
const onButton = i => {
  const b = band().all('button')[i], at = (type, x, more = {}) => fire(b, type, {pointerId: 7, isPrimary: true, button: 0, clientX: x, ...more});
  band().setPointerCapture = () => taken.push('band');
  b.addEventListener('click', () => clicks++);
  return at;
};
"""


@both
@pytest.mark.parametrize("button", [0, 1])
def test_a_drag_that_begins_on_a_button_of_the_band_goes_to_that_day_and_leaves_the_button_alone(pre, button):
    got = _run(_BAND + _PRESS + f"""turn().click(); await advance(1000); const at = onButton({button}), x = 100 + 290 * 5.5 / ML.model(answer).now, out = [];
      at('pointerdown', 390); out.push(taken.length); at('pointermove', 374); await advance(50); out.push(taken.length, playing());
      at('pointermove', 373); out.push(taken.length); at('pointermove', x); await advance(50); at('pointerup', x); await advance(400);
      return [out, t(), dayText().split(',')[0], playing(), !!band(), clicks];""", pre)
    assert got == [[0, 0, True, 1], "5", "12월 6일 남은 이슈 73건", False, True, 0]


@both
@pytest.mark.parametrize("button, drift", [(0, 0), (0, 10), (1, 0), (1, 10), (1, 16)])
def test_a_press_on_a_button_of_the_band_that_stays_is_the_buttons_own_click_once(pre, button, drift):
    """브라우저가 낼 click 을 손으로 낸다. 띠는 그 누름에 아무것도 하지 않는다 — 멈춤 단추가 두 번 뒤집히거나 닫기가 멈추기가 되지 않는다."""
    got = _run(_BAND + _PRESS + f"""turn().click(); await advance(1000); const at = onButton({button}), day = atDay();
      at('pointerdown', 300); at('pointermove', 300 - {drift}); at('pointerup', 300 - {drift}); await advance(100); const before = [!!band() && playing(), taken.length];
      band().all('button')[{button}].click(); await advance(100); return [before, clicks, !!band(), !!band() && playing(), day < 7];""", pre)
    assert got == [[True, 0], 1, button == 0, False, True]


def test_a_mouse_let_go_off_the_band_before_a_drag_does_not_drag_by_hovering():
    got = _run(_BAND + _PRESS + """turn().click(); await advance(1000); const at = onButton(0); at('pointerdown', 120, {buttons: 1}); at('pointermove', 300, {buttons: 0}); await advance(100);
      return [playing(), atDay() < 7, taken.length];""")
    assert got == [True, True, 0]


def test_the_keys_turn_step_and_play():
    got = _run(_BAND + """await key('v'); const near = band().contains(D.activeElement); S.host.focus(); await key(' '); const a = [near, playing()]; await key('ArrowRight'); const x = atDay(); await key('ArrowRight'); const y = atDay(); await key('ArrowLeft'); const z = atDay();
      await key('v'); return [a, y - x, z - x, t(), !!band()];""")
    assert [got[0], round(got[1], 1), round(got[2], 1), *got[3:]] == [[True, False], 1, 0, None, False]


@both
def test_a_dot_pressed_while_it_runs_is_chosen_and_stops_and_one_not_born_is_not_there(pre):
    """첫날에 아직 없는 이슈(#900 은 이튿날 났다)는 점 자리를 눌러도 안 골라진다. 그날의 색은 그날의 것이다(#303 은 닷새에 아직 안 끝났다)."""
    got = _run(_BAND + """turn().click(); await tapAt(seat(900), 0); const none = card(); await advance(900); await tapAt(seat(303)); const a = [card(), playing(), atDay() >= 5]; const day = t();
      GK.card.close(); await advance(900); return [none, a, t() === day, !!band()];""", pre)
    assert got == [-1, [303, False, True], True, True]


@both
@pytest.mark.parametrize("day", [0, 8, 29], ids=["first", "middle", "today"])
def test_every_drawn_dot_of_a_day_answers_with_its_own_number(pre, day):
    """그날 낮에 난 이슈도 점이 그려지니 눌린다. 점 하나만 화면에 남게 다가가 누른다."""
    born = "for (const [i, d] of answer.n.entries()) { d[6] = [0.4, 8.6, 29.1, 29.15][i % 4]; if (d[7] !== null) d[7] = Math.max(d[6], d[7]); }"
    got = _run(f"""const day = {day}, end = Math.min(ML.model(answer).now, day + 1), drawn = answer.n.filter(d => d[6] <= end), fresh = drawn.filter(d => d[6] > day), bad = [];
      for (const [id] of drawn) {{ const [x, y] = plan.at[id]; S.jump([x, y, 4]); await advance(200); await tapAt(seat(id), 200); if (card() !== id) bad.push([id, card()]); GK.card.close(); await advance(200); }}
      return [fresh.length, t(), bad.slice(0, 5), bad.length];""".replace("t()", "GK.state.get().t"), pre + born, f"#t={day}")
    assert got[0] > 0 and got[1:] == [str(day), [], 0]



@both
@pytest.mark.parametrize("how", ["dragged", "direct"])
def test_of_two_finished_dots_that_overlap_on_a_rewound_day_the_one_seen_on_top_answers(pre, how):
    """띠를 앞으로 끌면 그새 끝난 점을 위에 덧그린다. 거기서 누르면 보이는 점이 열리고, 그날로 바로 간 그림도 위아래가 같다."""
    go = "turn().click(); await advance(100); band().all('button')[0].click(); await dragBand(110, 170); await dragBand(170, 240);" if how == "dragged" else ""
    got = _run(_BAND + _LAID + go + """if (!laid.length) { S.jump({...S.cam, x: S.cam.x + 1}); await advance(400); }
      const day = atDay(), seen = onTop(seat(110), true); await tapAt(seat(110)); return [day, playing(), seen, card()];""", pre + _STACKED, "" if how == "dragged" else "#t=14")
    assert got == [14, False, 110, 110], got


_SHEET = r"""
/* 끝난 점의 판을 그림에 붙인 네모(x, y, 폭, 높이)와, 판을 구운 때 */
const stuck = [], baked = [], getContext = Element0.prototype.getContext;
Element0.prototype.getContext = function (...a) {
  const ctx = getContext.apply(this, a), canvas = this;
  return new Proxy(ctx, {get: (o, k) => k === 'drawImage' ? (...x) => { if (x.length === 5 && x[0].tag === 'canvas') stuck.push({sheet: x[0], box: x.slice(1), at: clock}); } : k === 'clearRect' ? () => baked.push([canvas, clock]) : o[k],
    set: (o, k, v) => { o[k] = v; return true; }});
};
"""


# 다가간 그림에서 두 손가락을 빠르게 오므린다. 장마다 판이 그림을 다 덮었는지와 판의 촘촘함(화면 px 하나의 판 픽셀)을 적는다
_PINCH_OUT = """turn().click(); await advance(500); band().all('button')[0].click(); await advance(500); S.jump([S.cam.x, S.cam.y, S.cam.k * 4]); await advance(500);
const finger = (type, id, x) => fire(S.host, type, {...pt(x, 200), pointerId: id, pointerType: 'touch', isPrimary: id === 1});
const margin = Math.round(Math.max(72, Math.min(240, Math.min(S.w, S.h) * .5))), dense = () => +(stuck[stuck.length - 1].sheet.width / (S.w + 2 * margin)).toFixed(2);
const sharp = dense(), bare = [], coarse = [];
finger('pointerdown', 1, 20); finger('pointerdown', 2, 340);
for (const gap of [200, 110, 60]) { finger('pointermove', 1, 180 - gap / 2); finger('pointermove', 2, 180 + gap / 2); await advance(20);
  const [x, y, w, h] = stuck[stuck.length - 1].box; bare.push(x > .5 || y > .5 || x + w < S.w - .5 || y + h < S.h - .5); coarse.push(dense()); }
finger('pointerup', 1, 150); finger('pointerup', 2, 210); await advance(2000);
return [bare, coarse, sharp, dense()];"""


# 촘촘한 판을 굽는 데만 50ms 가 든다. 성긴 판은 싸다
_DEAR = ("let widest = 0; const got = Element0.prototype.getContext; Element0.prototype.getContext = function (...a) { const c = got.apply(this, a), canvas = this;"
         " return new Proxy(c, {get: (o, k) => k === 'clearRect' ? (...x) => { widest = Math.max(widest, canvas.width); clock += canvas.width === widest ? 50 : 5; return o[k](...x); } : o[k],"
         " set: (o, k, v) => { o[k] = v; return true; }}); };")


def test_a_coarse_sheet_stays_coarse_while_moving_and_is_baked_sharp_where_it_stops():
    """손을 떼도 그림이 안 움직이면 새 카메라가 없다. 그때도 멎은 것을 보고 다시 구워야 한다."""
    stop = _PINCH_OUT.replace("[200, 110, 60]", "[200, 150, 110]").replace("finger('pointerup', 1, 150)", "const last = {...S.cam}; finger('pointerup', 1, 150)")
    assert stop != _PINCH_OUT
    got = _run(_BAND + stop.replace("return [bare, ", "return [Math.abs(S.cam.k / last.k - 1) < 1e-9 && S.cam.x === last.x && S.cam.y === last.y, "), "W.devicePixelRatio = globalThis.devicePixelRatio = 2;" + _SHEET + _DEAR)
    still, coarse, sharp, rest = got
    assert still and sharp == rest == 2 and max(coarse) < 1.6, got


def test_a_plain_screen_is_never_baked_coarser_than_its_own_pixels():
    _, coarse, sharp, rest = _run(_BAND + _PINCH_OUT, "W.devicePixelRatio = globalThis.devicePixelRatio = 1;" + _SHEET + _DEAR)
    assert coarse == [1, 1, 1] and sharp == rest == 1


@pytest.mark.parametrize("dear", [False, True], ids=["cheap", "dear"])
def test_shrinking_fast_while_rewound_bakes_at_once_and_sharp_again_at_rest(dear):
    """빠르게 줄이면 구워 둔 판이 그림보다 작아져 끝난 점이 네모로 잘렸다. 바로 굽되, 굽기가 비싼 기기면 움직이는 동안만 성기게 굽는다."""
    slow = ("const got = Element0.prototype.getContext; Element0.prototype.getContext = function (...a) { const c = got.apply(this, a);"
            " return new Proxy(c, {get: (o, k) => k === 'clearRect' ? (...x) => { clock += 50; return o[k](...x); } : o[k], set: (o, k, v) => { o[k] = v; return true; }}); };")
    bare, coarse, sharp, rest = _run(_BAND + _PINCH_OUT, "W.devicePixelRatio = globalThis.devicePixelRatio = 3;" + _SHEET + (slow if dear else ""))
    assert bare == [False, False, False] and rest == sharp, (bare, coarse, sharp, rest)
    assert all(d < sharp * .8 for d in coarse) if dear else coarse == [sharp] * 3, (coarse, sharp)


@both
def test_dragging_while_rewound_shows_no_bare_edge_and_bakes_seldom(pre):
    """끝난 점의 판은 둘레를 넓게 구워 옮겨 붙인다. 보통 끌기에서는 그림이 늘 다 덮이고, 굽기는 0.3초에 한 번을 안 넘으며, 손을 떼면 제자리에서 다시 굽는다."""
    got = _run(_BAND + """turn().click(); await advance(1000); band().all('button')[0].click(); await advance(900); S.zoomBy(2, undefined, undefined, true); await advance(900);
      stuck.length = baked.length = 0; const from = clock, p = (type, x, y) => fire(S.host, type, pt(x, y)); p('pointerdown', 200, 300);
      for (let i = 1; i <= 60; i++) { p('pointermove', 200 + i * 6, 300 + i * 5); await advance(16); }
      const sheet = stuck[0].sheet, bakes = baked.filter(b => b[0] === sheet).length, held = clock - from, bare = stuck.filter(({box: [x, y, w, h]}) => x > .5 || y > .5 || x + w < S.w - .5 || y + h < S.h - .5).length, n = stuck.length;
      p('pointerup', 560, 600); await advance(2000); const [x, y, w, h] = stuck[stuck.length - 1].box; return [n, bare, bakes, held, Math.abs(x - (S.w - w) / 2) < .5 && Math.abs(y - (S.h - h) / 2) < .5];""", pre + _SHEET)
    moved, bare, bakes, held, centred = got
    assert moved > 20 and bare == 0 and 1 <= bakes <= held / 300 + 1 and centred, got


def test_the_picture_keeps_its_names_while_the_days_go_by():
    """이름은 하루마다 다시 놓지 않는다(1초에 한 번). 수는 그날의 것이다."""
    got = _run(_BAND + """turn().click(); await advance(500); const before = names; let kept = 0, frames = 0;
      for (let i = 0; i < 20; i++) { await advance(16); frames++; kept += names === before; } return [kept, frames];""")
    assert got[0] >= got[1] - 1


# 되감는 동안 곳 이름이 밀려난 자국 없이 다른 곁자리에 선 것처럼 고쳐 둔다(실자료의 눕힌 폰에서 23px 내려앉았다). 그런 자리는 비어 있는 한 눌러앉는다
_NAMES = """const say = () => names.map(n => [n.text, Math.round(n.tx), Math.round(n.ty)].join()).sort().join(' / ');
const settleElsewhere = () => { for (const n of names) if (n.place === 1) { n.slot = 1; n.home = -1; } };
"""


@pytest.mark.parametrize("pre", ["", PHONE, "phone = true; size = {width: 844, height: 390};"], ids=["desk", "phone", "lying_phone"])
def test_closing_the_band_puts_the_names_back_where_they_stood(pre):
    got = _run(_BAND + _NAMES + """const before = say(); turn().click(); await advance(1500); await dragBand(300, 180); settleElsewhere(); turn().click(); await advance(900); return [before, say()];""", pre)
    assert got[1] == got[0]


@both
def test_names_of_before_the_rewind_are_used_once_and_only_for_the_same_sight(pre):
    """되감기를 켤 때의 이름은 닫은 그림이 그때와 같을 때 한 번만 앞 이름이 된다. 되감는 동안 끌었거나 그 뒤로 옮겼다 돌아온 그림에는 옛 이름이다."""
    got = _run(_BAND + """const place = ML.place; let prev = null; ML.place = (want, pane, text, o) => { prev = o.prev; return place(want, pane, text, o); };
      const pan = async (x, y) => { S.panBy(x, y); await advance(900); }, rewind = async act => { const before = names; turn().click(); await advance(1200); await dragBand(300, 180); await act(); turn().click(); await advance(900); return prev === before; };
      await press('시험과 게이트'); const old = names, same = await rewind(async () => {}); await pan(24, 0); await pan(-24, 0); const later = prev !== old && prev.length > 0;
      const before = names, moved = await rewind(() => pan(24, 0)); return [same, later, moved];""", pre)
    assert got == [True, True, False]


@both
def test_names_of_another_view_do_not_hold_the_new_ones(pre):
    """이슈를 고른 그림의 이름은 처음부터 놓는다. 앞 그림(곳)의 자리를 물려받으면 「이슈 열기」에 갔다 와 새로 선 쪽과 이름이 다른 데 선다.
    같은 것을 보며 끄는 동안에는 선 이름을 물려받는다."""
    got = _run("""const place = ML.place; let prevs = []; ML.place = (want, pane, text, o) => { if (o.prev) prevs.push(o.prev.length); return place(want, pane, text, o); };
      await press('시험과 게이트'); const inPlace = names.length; prevs = []; await tapAt(seat(117)); const picked = prevs[0]; prevs = [];
      S.panBy(12, 0); await advance(900); return [inPlace > 0, picked, prevs.length > 0 && prevs.every(n => n > 0)];""", pre)
    assert got == [True, 0, True]


@both
def test_closing_the_band_inside_a_place_or_on_a_dragged_map_keeps_the_names(pre):
    got = _run(_BAND + _NAMES + """const out = [];
      for (const go of [async () => { await press('시험과 게이트'); }, async () => { await press('0'); await toWhole(); S.panBy(30, 20); await advance(900); }]) {
        await go(); const before = say(); turn().click(); await advance(1500); await dragBand(300, 180); settleElsewhere(); turn().click(); await advance(900); out.push([before, say()]); }
      return out;""", pre)
    assert [after for _, after in got] == [before for before, _ in got]


# 이슈에 갔다 오기. 떠나는 것은 껍데기가 쪽을 덮는 것(살려 둔 채 `visibilitychange`, 그 뒤 크기가 바뀌었다 돌아온다)이거나 쪽을 버리는 것(`pagehide`)이다.
# 앞의 것은 `_AWAY`, 뒤의 것은 쪽 칸(`sessionStorage`)을 다음 실행에 넘겨 다시 읽는다
_STORE = r"""
const jar = new Map();
set('sessionStorage', {getItem: k => jar.has(k) ? jar.get(k) : null, setItem: (k, v) => jar.set(k, String(v)), removeItem: k => jar.delete(k)});
"""
# 하나씩 자리를 잡아 선 이름은 한꺼번에 놓은 것과 자리가 다르다 — 고른 것 말고의 이름을 다음 자리로 밀어 그 꼴을 만든다
_SETTLED = _NAMES + """const settled = async () => { settleElsewhere(); for (const n of names) if (n.issue >= 0 && n.issue !== card()) { n.slot += 1; n.home = -1; }
  S.panBy(2, 0); await advance(900); S.panBy(-2, 0); await advance(900); return say(); };
"""
_AWAY = """const away = async () => { D.hidden = true; fire(D, 'visibilitychange'); await turnTo(size.width, was.height - 40); D.hidden = false; fire(D, 'visibilitychange'); await rise(); };
"""
_PICK = "await press('시험과 게이트'); await tapAt(seat(100), 2000);"
_VIEWS = {"place": "await press('시험과 게이트');", "issue": _PICK, "dragged": "await press('0'); await toWhole(); S.panBy(30, 20); await advance(900); S.jump(GK.state.get().c); await advance(900);"}   # 주소는 카메라를 반올림해 적는다


@both
@pytest.mark.parametrize("view", _VIEWS, ids=_VIEWS)
def test_names_stand_where_they_stood_after_the_shell_covers_and_resizes_the_page(pre, view):
    got = _run(_TURN + _SETTLED + _AWAY + _VIEWS[view] + "const before = await settled(); await away(); const once = say(); await away(); return [before, once, say()];",
               pre + _LYING + _STORE)
    assert got[1] == got[0] and got[2] == got[0]


def _left(view, pre, leave="fire(W, 'pagehide');", turning=""):
    """보고 떠난 쪽: [떠날 때의 이름, 주소, 쪽 칸]."""
    return _run(turning + _SETTLED + view + "const before = await settled(); " + leave + " return [before, loc.hash, [...jar]];", pre + _STORE)


def _again(left, pre, slow="", kept=None):
    """같은 주소를 새로 읽은 쪽의 이름. `kept` 는 쪽 칸을 갈아 넣는다."""
    jar = left[2] if kept is None else kept
    return _run(_NAMES + "await advance(2000); return say();", pre + _STORE + slow + f"for (const [k, v] of {json.dumps(jar)}) jar.set(k, v);", left[1])


@both
@pytest.mark.parametrize("view", _VIEWS, ids=_VIEWS)
def test_names_stand_where_they_stood_in_a_page_read_again(pre, view):
    left = _left(_VIEWS[view], pre)
    assert _again(left, pre) == left[0]
    assert _again(left, pre, kept=[]) != left[0], "칸이 없어도 같으면 이 장면은 아무것도 안 잰다"


@both
def test_names_wait_for_titles_that_come_late(pre):
    """이웃의 제목은 카드의 답 뒤에 온다. 적어 둔 자리는 처음 놓을 때 한 번 쓰고 버리지 않는다."""
    left = _left(_PICK, pre)
    assert _again(left, pre, slow="server.slow['100'] = 400;") == left[0]


@pytest.mark.parametrize("broken", ['x', 'null', '[]', '{"names":1}', '{"of":"p1","names":[null]}', '{"of":"p1","names":[{"issue":-1,"place":1,"slot":1.5}]}'])
def test_a_broken_entry_does_no_harm(broken):
    left = _left(_VIEWS["place"], "")
    [[key, value]] = left[2]
    if broken.startswith("{"):   # 답과 본 것은 맞고 이름만 깨진 칸
        broken = json.dumps({**json.loads(value), **json.loads(broken)})
    assert _again(left, "", kept=[[key, broken]]) == _again(left, "", kept=[])


@both
def test_names_of_another_answer_or_another_size_are_not_used(pre):
    left = _left(_VIEWS["place"], pre)
    for other in ["answer.t[100] = '다른 제목'; first.textContent = JSON.stringify(answer);", "size = {width: size.width - 20, height: size.height};"]:
        assert _again(left, pre, slow=other) == _again(left, pre, slow=other, kept=[])


@both
def test_a_covered_page_that_is_thrown_away_keeps_what_was_seen(pre):
    """껍데기가 덮은 쪽을 나중에 버리면, 덮인 채의 크기로 놓은 이름이 아니라 보던 것을 남긴다."""
    left = _left(_PICK, pre + _LYING, turning=_TURN,
                 leave="D.hidden = true; fire(D, 'visibilitychange'); await turnTo(size.width, size.height - 40); fire(W, 'pagehide'); D.hidden = false;")
    assert _again(left, pre) == left[0]


@both
def test_rewinding_inside_a_place_stays_there_and_comes_back_to_it(pre):
    got = _run(_BAND + """await press('시험과 게이트'); const cam = {...S.cam}; turn().click(); await advance(1500); const a = [hash(), S.cam.x === cam.x && S.cam.k === cam.k]; turn().click(); await advance(900);
      return [a, hash(), t(), S.cam.x === cam.x && S.cam.k === cam.k, where().textContent.includes('시험과 게이트')];""", pre)
    assert got == [[[None, "1"], True], [None, "1"], None, True, True]


@both
def test_closing_the_band_gives_the_first_picture_back(pre):
    got = _run(_BAND + """const cam = {...S.cam}; turn().click(); await advance(1500); const above = S.toScreen(0, plan.box.y1)[1] < S.h - 80; turn().click(); await advance(900);
      return [above, Math.abs(S.cam.x - cam.x) + Math.abs(S.cam.y - cam.y) < .01, Math.abs(S.cam.k / cam.k - 1) < 1e-6, off(root.all('.gk-cap')[0]), S.insets.b];""", pre)
    assert got == [True, True, True, False, 0]


@both
def test_one_date_has_one_number_however_it_was_reached(pre):
    """8일 자리(12월 9일)의 언제를 끌어도 그날이 끝난 때의 수다. 줄은 곡선의 그날 점에 선다. 첫날은 곡선의 첫 수, 오늘은 첫 문장의 수다."""
    got = _run(_BAND + """const now = ML.model(answer).now, x = d => 100 + 290 * d / now, out = [], line = () => +band().all('input')[0].value, words = () => root.all('.imap-say')[0].textContent; turn().click(); await advance(300);
      for (const d of [8.2, 8.9]) { await dragBand(120, x(d)); out.push([dayText().split(',')[0], t(), line()]); }
      await key('ArrowLeft'); out.push([dayText().split(',')[0], t(), line()]);
      await dragBand(x(8), 100); out.push(dayText().split(',')[0]); await dragBand(120, 400); return [out, dayText().split(',')[0], t(), words()];""", pre, "")
    nine = ["12월 9일 남은 이슈 9건", "8", 9]
    assert got == [[nine, nine, ["12월 8일 남은 이슈 73건", "7", 8], "12월 1일 남은 이슈 70건"], "12월 30일 남은 이슈 9건", "29",
                   "남은 9건은 시험과 게이트에 5건, 폰 앱에 1건 있고, 3건은 어느 곳에도 안 들었다. 흐린 1곳은 다 끝났다."]


@both
def test_an_issue_not_born_on_that_day_is_let_go(pre):
    """고른 이슈(#900 은 이튿날 났다)는 그 앞의 날로 끌거나, 처음부터 다시 돌리거나, 그런 주소로 열면 물러난다. 되감기는 남는다."""
    got = _run(_BAND + """const see = () => [card(), hash()[0], !!band()], x = d => 100 + 290 * d / ML.model(answer).now; turn().click(); await advance(300); await dragBand(120, x(5.5)); await tapAt(seat(900)); const a = see();
      await dragBand(x(5.5), 100); const b = see(); await dragBand(120, 400); await tapAt(seat(900)); const c = see(); band().all('button')[0].click(); await advance(100); return [a, b, c, see()];""", pre)
    if pre:     # 세운 폰의 카드는 띠를 덮는다 — 끌 수 없어 조작은 데스크톱에서 잰다
        got = got[:1]
        assert got == [[900, "900", True]]
    else:
        assert got == [[900, "900", True], [-1, None, True], [900, "900", True], [-1, None, True]]


@pytest.mark.parametrize("lifted", ["pointerup", "pointercancel"])
def test_a_card_waits_for_the_finger_before_it_goes(lifted):
    """끄는 중에 카드가 걷히면 띠가 넓어져 손가락 밑의 날짜가 건너뛴다(데스크톱). 손을 떼면 걷는다."""
    got = _run(_BAND + f"""const see = () => [card(), hash()[0]], x = d => 100 + 290 * d / ML.model(answer).now; turn().click(); await advance(300); await dragBand(120, x(5.5)); await tapAt(seat(900));
      onBand('pointerdown', x(5.5)); onBand('pointermove', 100); await advance(300); const held = see(); onBand('{lifted}', 100); await advance(400); return [held, see(), !!band(), playing()];""")
    assert got == [[900, "900"], [-1, None], True, False]


@both
def test_an_address_with_an_issue_not_born_that_day_brings_only_the_day(pre):
    got = _run(_BAND + "return [card(), GK.state.get().i ?? null, t(), asked.includes('i=900')];", pre, "#i=900&t=0")
    assert got == [-1, None, "0", False]


@both
def test_space_and_v_work_from_the_day_slider(pre):
    got = _run(_BAND + """GK.reduced = () => true; turn().click(); await advance(300); band().all('input')[0].focus(); await key(' '); const a = playing(); await key(' '); const b = playing(); await key('v'); return [a, b, !!band()];""", pre)
    assert got == [True, False, False]


# ── 뒤로 ────────────────────────────────────────────────────────────

def test_back_on_a_phone_takes_off_card_rewinding_place_and_then_the_screen():
    got = _run(_BAND + """await press('시험과 게이트'); turn().click(); await advance(1500); await tapAt(seat(117)); const see = () => [card() >= 0, t() !== null, hash()[1]], out = [see()];
      for (let i = 0; i < 3; i++) { await back(); out.push(see()); } return [out, H.i, loc.pathname, (await back(), loc.pathname)];""", PHONE)
    assert got == [[[True, True, "1"], [False, True, "1"], [False, False, "1"], [False, False, None]], 1, "/console/map", "/before"]


@pytest.mark.parametrize("inside", [False, True], ids=["whole", "place"])
def test_back_before_the_answer_undoes_the_choice_and_stays_on_the_screen(inside):
    """답을 기다리는 사이에는 카드가 없다. 그때의 뒤로가 화면을 나가지도, 곳만 걷고 고른 것을 남기지도 않는다."""
    go = "await press('시험과 게이트');" if inside else ""
    got = _run(go + """server.wait = 2500; await tapAt(seat(117), 100); const a = hash(); await back(); const b = [hash(), card(), loc.pathname]; await advance(4000); return [a, b, card(), H.i];""", PHONE)
    place = "1" if inside else None
    assert got == [["117", place], [[None, place], -1, "/console/map"], -1, 2 if inside else 1]


def test_the_card_takes_over_the_entry_of_the_waiting_choice():
    got = _run("""server.wait = 600; await tapAt(seat(117), 100); const a = urls().length; await advance(2000); const b = [card(), urls().length]; await back(); return [a, b, card(), H.i, loc.pathname];""", PHONE)
    assert got == [2, [117, 2], -1, 1, "/console/map"]


# ── 주소에서 되살리기 ───────────────────────────────────────────────

@both
def test_an_address_brings_everything_back(pre):
    """새로 고침과 이슈에 갔다 오기 — 카드, 곳, 되감은 날, 카메라가 그대로다. 되감기는 멈춘 채 선다."""
    at = "#i=117&p=1&t=5&c=-1200,-150,0.31"
    got = _run(_BAND + """return [card(), hash(), t(), playing(), [S.cam.x, S.cam.y, S.cam.k].map(v => +v.toFixed(3)), names.length > 0];""", pre, at)
    assert got[:4] == [117, ["117", "1"], "5", False] and got[5]
    assert got[4][2] == 0.31 and (pre or got[4][:2] == [-1200, -150])       # 폰의 카드는 가려진 점을 드러내느라 그림을 조금 옮길 수 있다


def test_what_is_no_longer_there_is_dropped_without_a_word():
    """없는 곳, 없는 날, 없는 이슈. 곳 없는 카메라는 선다."""
    pre = "server.gone.push(9999);"
    seen = "const see = () => [card(), GK.state.get(), root.textContent.includes('못 읽')]; return [see(), !!root.all('.imap-band')[0]];"
    assert _run(seen, pre, "#p=77&t=abc&i=9999") == [[-1, {}, False], False]
    kept = _run(seen, pre, "#p=77&i=9999&c=-1200,-150,0.3")[0]
    assert kept[0] == -1 and kept[1] == {"c": [-1200, -150, 0.3]}


@pytest.mark.parametrize("at, want", [("#t=-4", "0"), ("#t=1e9", "29"), ("#t=29.19", "29"), ("#t=5.37", "5")], ids=["before", "after", "old-today", "old-day"])
def test_a_day_out_of_the_map_or_with_a_fraction_is_read_as_a_day_of_it(at, want):
    """주소는 날을 든다. 전에 적힌 소수 있는 때는 그 때가 든 날이다."""
    assert _run(_BAND + "return t();", "", at) == want


def test_an_old_number_leads_to_the_issue_under_its_new_one():
    got = _run("return [card(), hash()];", "const nodeWas = nodeOf; server.now = () => answer; const plainFetch = fetch; globalThis.fetch = (u, o) => String(u).includes('i=8888') ? plainFetch(String(u).replace('8888', '117'), o) : plainFetch(u, o);",
               "#i=8888")
    assert got == [117, ["117", None]]


@both
def test_an_address_typed_by_hand_is_followed(pre):
    got = _run("""await press('시험과 게이트'); if (phone) { await back(); } loc.hash = '#i=303&c=700,900,0.5'; H.es[H.i] = {state: null, url: full()}; fire(W, 'hashchange'); await advance(900);
      return [card(), hash(), S.cam.k];""", pre)
    assert got == [303, ["303", None], 0.5]


def test_entries_never_pile_up_however_long_one_plays():
    got = _run(_BAND + """for (let i = 0; i < 3; i++) { await press('시험과 게이트'); await tapAt(seat(117)); turn().click(); await advance(1500); turn().click(); await advance(900); await toWhole(); } return H.es.length;""")
    assert got == 2


def test_a_reload_inherits_the_entries_and_back_leads_out_one_by_one():
    """새로 고친 쪽은 전에 쌓은 칸 셋(곳, 되감기, 카드) 위에 선다. 늦게 온 카드도 그 칸을 물려받는다."""
    at = "#i=117&p=1&t=5&c=" + ",".join(map(str, _run("await press('시험과 게이트'); return GK.state.get().c;", PHONE)))
    pre = PHONE + f"server.wait = 700; loc.hash = '{at}'; for (let i = 1; i < 4; i++) H.es.push({{url: '/console/map?repo=a{at}', state: {{bk: i}}}}); H.i = 4;"
    got = _run(_BAND + """const see = () => [card() >= 0, t() !== null, hash()[1]], out = [H.i, see()]; for (let i = 0; i < 3; i++) { await back(); out.push(see()); } return [out, H.i, loc.pathname];""", pre, at)
    assert got == [[4, [True, True, "1"], [False, True, "1"], [False, False, "1"], [False, False, None]], 1, "/console/map"]


# ── 묵은 답 ─────────────────────────────────────────────────────────

_AGAIN = r"""
const seenAgain = async (later = 40000) => { clock += later; fire(D, 'visibilitychange'); await advance(1200); }, maps = () => asked.filter(q => q === '').length;
const closed = id => ({...answer, n: answer.n.map(d => d[0] === id ? [...d.slice(0, 5), 0, d[6], 28] : d)}), without = ok => { const keep = answer.n.map((d, i) => ok(d) ? i : -1).filter(i => i >= 0), to = new Map(keep.map((i, k) => [i, k]));
  const pairs = l => { const out = []; for (let i = 0; i < l.length; i += 2) if (to.has(l[i]) && to.has(l[i + 1])) out.push(to.get(l[i]), to.get(l[i + 1])); return out; };
  return {...answer, n: keep.map(i => answer.n[i]), e: pairs(answer.e), m: pairs(answer.m)}; };
const words = () => root.all('.imap-say')[0].textContent, camera = () => [S.cam.x, S.cam.y, S.cam.k].join();
"""


@both
def test_an_old_answer_is_asked_again_and_the_picture_follows_in_place(pre):
    got = _run(_AGAIN + """await press('시험과 게이트'); await tapAt(seat(117)); const cam = camera(), was = words(); await seenAgain(10000); const early = maps(); server.now = () => closed(105); await seenAgain();
      return [early, maps(), was !== words(), words().includes('남은 8건'), camera() === cam, card(), hash()];""", pre)
    assert got == [0, 1, True, True, True, 117, ["117", "1"]]


def test_the_same_answer_changes_nothing_and_is_young_again():
    got = _run(_AGAIN + """const plan0 = plan; server.now = () => ({...answer, at: '2026-12-30T05:00:00'}); await seenAgain(); const a = [maps(), plan === plan0]; await seenAgain(10000); return [a, maps()];""")
    assert got == [[1, True], 1]


def test_a_finger_on_the_picture_holds_the_new_answer_back():
    got = _run(_AGAIN + """server.now = () => closed(105); const was = words(); fire(S.host, 'pointerdown', pt(5, 5)); await seenAgain(); const held = words() === was; fire(S.host, 'pointerup', pt(5, 5)); await advance(1500); return [held, words() !== was];""")
    assert got == [True, True]


@both
@pytest.mark.parametrize("act", ["await tapAt(seat(203)); GK.card.close(); await advance(900);", "await key('0');", "await toWhole();"], ids=["card", "zero", "whole"])
def test_a_move_that_moves_nothing_leaves_nothing_waiting(pre, act):
    """그림이 안 움직이는 비행에는 멎음이 안 온다. 그것을 기다리면 새 답이 영영 안 선다."""
    got = _run(_AGAIN + act + """ server.now = () => closed(105); const was = words(); await seenAgain(); return [maps(), words() !== was];""", pre)
    assert got == [1, True]


@both
def test_after_a_move_that_moved_nothing_a_persons_zoom_still_counts_as_theirs(pre):
    """전체에서 `0` 은 안 움직이는 비행이다. 그 뒤 키로 고르고 손을 안 대고 키웠으면, 카드를 닫아도 고르기 전 자리로 안 돌아간다."""
    got = _run("""await key('0'); await key('j'); const chosen = card(); S.zoomBy(3, undefined, undefined, true); await advance(900); const k = S.cam.k; await key('Escape'); return [chosen >= 0, card(), S.cam.k === k];""", pre)
    assert got == [True, -1, True]


@both
def test_a_card_closed_far_from_its_place_lets_the_place_go(pre):
    got = _run("""await press('시험과 게이트'); await tapAt(seat(117)); S.panBy(1400, 0); await advance(900); const cam = camera(); GK.card.close(); await advance(900);
      return [hash(), camera() === cam];""".replace("camera()", "[S.cam.x, S.cam.y, S.cam.k].join()"), pre)
    assert got[0] == [None, None] and (pre or got[1])      # 폰은 카드가 걷히며 가렸던 만큼 그림이 다시 선다


def test_nothing_changes_while_rewinding_and_closing_it_asks():
    got = _run(_AGAIN + _BAND + """server.now = () => closed(105); const was = words(); turn().click(); await advance(900); await seenAgain(); const a = [maps(), words() === was]; turn().click(); await advance(1500); return [a, maps(), words() !== was];""")
    assert got == [[0, True], 1, True]


def test_an_answer_that_comes_while_rewinding_is_dropped():
    got = _run(_AGAIN + _BAND + """server.now = () => closed(105); const was = words(); server.wait = 2000; await seenAgain(); turn().click(); await advance(3000); return [maps(), words() === was, atDay() > 5];""")
    assert got == [1, True, True]


@both
def test_a_place_that_vanished_gives_the_whole_map_back(pre):
    got = _run(_AGAIN + """const home = camera(); await press('폰 앱'); await tapAt(seat(203)); server.now = () => ({...without(d => d[3] !== 2), p: answer.p.filter(p => p[0] !== 2)}); server.gone.push(203); await seenAgain(); await advance(900);
      return [card(), hash(), GK.state.get().c ?? null, root.textContent.includes('못 읽')];""", pre)
    assert got == [-1, [None, None], None, False]


@both
def test_a_chosen_issue_that_is_gone_is_let_go_without_an_error(pre):
    got = _run(_AGAIN + """await tapAt(seat(303)); server.now = () => without(d => d[0] !== 303); server.gone.push(303); await seenAgain(); await advance(900); return [card(), hash(), GK.state.get().c ?? null, root.textContent.includes('못 읽')];""", pre)
    assert got == [-1, [None, None], None, False]


# ── 그릴 것이 없을 때 ───────────────────────────────────────────────

_NONE = r"""
const none = () => root.all('.imap-none')[0], doing = () => none().all('button')[0], submit = () => fire(none().all('form')[0], 'submit'), tools = () => root.all('.gk-tools')[0].hidden;
"""
_UNMADE = "const real = answer; server.now = () => ({ok: true, made: null, run: '/console/batch/12/run'});"


def _run_first(body, first, pre=""):
    return _run(body, pre + f" const setText = Object.getOwnPropertyDescriptor(Element0.prototype, 'textContent').set; Object.defineProperty(first, 'textContent', {{get: () => {json.dumps(json.dumps(first))}, set() {{}}}});")


def test_a_first_answer_that_could_not_be_read_is_read_again_in_place():
    got = _run_first(_NONE + """const a = [none().textContent, tools(), 'data-none' in root.attrs]; server.down = true; server.wait = 500; doing().click(); await advance(10); const busy = [doing().attrs['aria-disabled'], (doing().click(), asked.length)];
      await advance(900); const again = doing().textContent; server.down = false; doing().click(); await advance(900); return [a, busy, again, !!none(), tools(), 'data-none' in root.attrs, names.length > 0];""", None)
    assert got == [["전체 지도를 못 읽었다다시 읽기", True, True], ["true", 1], "다시 읽기", False, False, False, True]


def test_the_picture_takes_the_focus_of_the_button_it_replaces():
    """「다시 읽기」를 키로 눌렀으면 그 단추가 사라진 뒤 초점은 그림에 선다. 다른 데 있던 초점은 뺏지 않는다."""
    got = [_run_first(_NONE + where + """ doing().click(); await advance(900); return [!!none(), D.activeElement === S.host, D.activeElement === D.body];""", None)
           for where in ("doing().focus();", "D.body.focus();")]
    assert got == [[False, True, False], [False, False, True]]


def test_computing_is_sent_once_and_the_map_comes_by_itself():
    """앞의 프록시가 504 를 내도 관제소는 셈을 계속한다 — 답이 무엇이든 자료에 묻는다."""
    got = _run_first(_NONE + """const a = [none().textContent.startsWith('아직 자리를 셈하지 않았다'), doing().textContent]; server.run = async () => ({ok: false, status: 504, redirected: false, text: async () => ''});
      submit(); await advance(100); submit(); const b = [sent.length, sent[0], doing().textContent, doing().attrs['aria-disabled']]; await advance(9000); const c = [!!none(), sent.length]; server.now = () => real; await advance(4000);
      return [a, b, c, !!none(), names.length > 0];""", {"ok": True, "made": None, "run": "/console/batch/12/run"}, _UNMADE + "CFG.token = 'tk'; CFG.back = '/map'; root.setAttribute('data-cfg', JSON.stringify(CFG));")
    assert got == [[True, "지금 셈하기"], [1, ["/console/batch/12/run", "token=tk&back=%2Fmap&confirm=1"], "progress_activity셈하는 중", "true"], [True, 1], False, True]


def test_a_run_that_failed_says_why_and_can_be_pressed_again():
    got = _run_first(_NONE + """set('DOMParser', class { parseFromString() { return {querySelector: () => ({querySelectorAll: () => [], childNodes: [{textContent: ' 실행 실패'}, {textContent: '까닭'}]})}; } });
      server.run = async () => ({ok: true, status: 200, redirected: false, text: async () => 'x'}); submit(); await advance(4000); return [none().all('.imap-note')[0].textContent, doing().attrs['aria-disabled'], doing().textContent];""",
                     {"ok": True, "made": None, "run": "/r"}, _UNMADE)
    assert got == ["실행 실패, 까닭", "false", "지금 셈하기"]


def test_a_press_that_could_not_be_sent_says_so_at_once():
    got = _run_first(_NONE + """server.run = () => Promise.reject(new Error('망이 없다')); server.down = true; submit(); await advance(4000); return [none().all('.imap-note')[0].textContent, doing().attrs['aria-disabled'], doing().textContent];""",
                     {"ok": True, "made": None, "run": "/r"}, _UNMADE)
    assert got == ["보내지 못했다. 연결을 확인하고 다시 누른다", "false", "지금 셈하기"]


def test_an_empty_screen_asks_again_when_seen_again():
    """다른 데서 셈이 끝났으면 다시 볼 때 선다. 아직이면 화면도 눌러 둔 것도 그대로다."""
    got = _run_first(_NONE + """const seen = async () => { fire(D, 'visibilitychange'); await advance(900); }, form = none().all('form')[0]; await seen(); const a = [asked.length, none().all('form')[0] === form];
      server.now = () => real; await seen(); const b = [!!none(), tools(), names.length > 0], n = asked.length; await seen(); return [a, b, asked.length - n];""", {"ok": True, "made": None, "run": "/r"}, _UNMADE)
    assert got == [[1, True], [False, False, True], 0]


def test_a_failed_screen_asks_again_when_seen_again():
    got = _run_first(_NONE + """server.down = true; fire(D, 'visibilitychange'); await advance(900); const a = none().textContent; server.down = false; fire(D, 'visibilitychange'); await advance(900); return [a, !!none(), names.length > 0];""", None)
    assert got == ["전체 지도를 못 읽었다다시 읽기", False, True]


def test_the_map_is_built_once_though_two_questions_bring_it():
    """셈을 기다리며 물은 답이 오는 사이에 다시 보일 때의 답이 지도를 세웠으면, 늦은 답은 다시 안 세운다."""
    got = _run_first(_NONE + """let built = 0; const make = ML.model; ML.model = (...a) => (built++, make(...a)); server.run = () => new Promise(() => {}); submit(); server.now = () => real; server.wait = 2000; await advance(3200);
      const a = [asked.length, built]; server.wait = 0; fire(D, 'visibilitychange'); await advance(400); const b = built; await advance(5000); return [a, b, built, names.length > 0];""",
                     {"ok": True, "made": None, "run": "/r"}, _UNMADE)
    assert got == [[1, 0], 1, 1, True]


def test_waiting_for_the_layout_ends_after_two_minutes():
    got = _run_first(_NONE + """server.run = () => new Promise(() => {}); submit(); await advance(100000); const a = doing().attrs['aria-disabled']; await advance(30000); const n = asked.length; await advance(20000);
      return [a, doing().attrs['aria-disabled'], none().all('.imap-note')[0].textContent.startsWith('2분이 지나도'), asked.length - n];""", {"ok": True, "made": None, "run": "/r"}, _UNMADE)
    assert got == ["true", "false", True, 0]


def test_a_run_that_another_one_beat_waits_without_a_free_button():
    got = _run_first(_NONE + """const a = [doing().attrs['aria-disabled'], loc.search, sent.length]; submit(); server.now = () => real; await advance(4000); return [a, sent.length, !!none()];""",
                     {"ok": True, "made": None, "run": "/r"}, _UNMADE + "loc.search = '?repo=a&raced=12';")
    assert got == [["true", "?repo=a", 0], 0, False]


def test_without_the_batch_there_is_no_button_but_a_place_to_look():
    got = _run_first(_NONE + "return [none().all('button').length, none().all('a')[0].attrs.href, none().textContent];", {"ok": True, "made": None, "run": None}, "CFG.batch = '/console/batch'; root.setAttribute('data-cfg', JSON.stringify(CFG));")
    assert got[:2] == [0, "/console/batch"] and "전체 지도 자리 셈" in got[2]


def test_a_console_without_issues_has_nothing_to_rewind():
    got = _run_first(_BAND + "await key('v'); return [turn().hidden, !!band(), root.all('.imap-say')[0].textContent];",
                     {"ok": True, "at": "2026-12-30T04:40:00", "made": "2026-12-30T04:50:12", "scope": "", "day0": "2026-12-30", "size": 300, "lone": [0, 0, 0], "n": [], "e": [], "m": [], "p": [], "t": {}})
    assert got == [True, False, "남은 이슈가 없다."]


# ── 돌리기 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("state, at", [("place", "#p=1"), ("card", "#i=117"), ("rewinding", "#t=5"), ("all", "#i=117&p=1&t=5")])
def test_turning_the_phone_keeps_what_was_there_and_turning_back_gives_the_same(state, at):
    got = _run(_BAND + """const see = () => [card(), hash(), t()], a = see(), cam = {...S.cam}, turnTo = async (width, height) => { size = {width, height}; fire(W, 'resize'); await advance(900); };
      await turnTo(844, 300); const b = see(), seen = id => { const [x, y] = seat(id); return x > 0 && x < S.w && y > 0 && y < S.h; }, there = seen(117); await turnTo(390, 640); return [a, b, see(), there, Math.abs(S.cam.k / cam.k - 1) < .25];""", PHONE, at)
    assert got[0] == got[1] == got[2] and got[3:] == [True, True]


@both
def test_a_small_change_of_size_leaves_the_picture_where_it_was(pre):
    """폰 껍데기에서 돌아온 쪽은 크기가 두 번에 나눠 선다 — 되살린 카메라가 두 번째 크기에서 다시 맞춰지면 보던 자리를 잃는다."""
    got = _run("""const cam = [S.cam.x, S.cam.y, S.cam.k]; size = {width: size.width, height: size.height - 60}; fire(W, 'resize'); await advance(900); return [card(), S.cam.k === cam[2], Math.abs(S.cam.x - cam[0]) < 1];""",
               pre, "#i=117&p=1&c=-1200,-150,0.31")
    assert got == [117, True, True]


# 눕힌 폰을 묻는 미디어 질의 — 크기를 따라 바뀌고, 브라우저처럼 resize 뒤에 change 를 알린다. 맨 끝의 resize 는 ResizeObserver 몫이다
_LYING = """const turners = [], media = matchMedia, lying = () => phone && size.width > size.height && size.height <= 500;
set('matchMedia', q => q.includes('landscape') ? {get matches() { return lying(); }, addEventListener(_, f) { turners.push(f); }} : media(q)); W.matchMedia = matchMedia;"""
_TURN = _BAND + """const cam = () => [S.cam.x, S.cam.y, S.cam.k], same = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) * a[2] < .5 && Math.abs(a[2] / b[2] - 1) < 1e-4;
  const turnTo = async (width, height, ms = 900) => { const lay = lying(); size = {width, height}; fire(W, 'resize'); if (lay !== lying()) turners.forEach(f => f()); fire(W, 'resize'); await advance(ms); }, was = {...size};
  const lie = () => phone ? turnTo(844, 300) : turnTo(620, 700), rise = () => turnTo(was.width, was.height);
"""


@both
@pytest.mark.parametrize("state", [
    "", "await press('시험과 게이트');", "await press('시험과 게이트'); S.panBy(40, 30); await advance(900);",
    "await tapAt(seat(303));", "await press('시험과 게이트'); await tapAt(seat(117));", "await tapAt(seat(303)); S.panBy(0, -40); await advance(900);",
    "S.zoomBy(2, 200, 200); await advance(900); await key('v'); await key(' ');"],
    ids=["whole", "place", "place-dragged", "card", "place-card", "card-dragged", "rewinding"])
def test_turning_and_turning_back_gives_exactly_the_picture_from_before(pre, state):
    """브라우저는 돌리는 사이의 크기를 여럿 알리고, 데스크톱은 창 끝을 끄는 동안 수십을 알린다."""
    got = _run(_TURN + f"""{state} const a = cam(), s = [card(), hash()]; await lie(); await rise(); const once = same(a, cam());
      const {{width, height}} = was, to = phone ? [844, 300] : [620, 700];
      for (const t of [.1, .3, .5, .8, 1, .7, .4, .2, .05]) await turnTo(Math.round(width + (to[0] - width) * t), Math.round(height + (to[1] - height) * t), 40);
      await rise(); return [once, same(a, cam()), JSON.stringify(s) === JSON.stringify([card(), hash()])];""", pre + _LYING)
    assert got == [True, True, True]


@both
def test_closing_the_card_after_turning_back_goes_where_the_picture_stood(pre):
    got = _run(_TURN + """S.zoomBy(1.4, 200, 200); await advance(900); const a = cam(); await tapAt(seat(303)); await lie(); await rise(); const up = card(); GK.card.close(); await advance(900);
      return [up, same(a, cam())];""", pre + _LYING)
    assert got == [303, True]


@both
@pytest.mark.parametrize("state", ["", "S.zoomBy(1.4, 200, 200); await advance(900);"], ids=["whole", "moved"])
def test_closing_the_card_while_turned_goes_back_to_where_the_picture_stood(pre, state):
    """돌린 채 닫으면 전체는 새 크기의 전체로, 옮긴 그림은 새 크기의 축척에서 같은 자리로. 되돌리면 처음 그대로다."""
    got = _run(_TURN + f"""{state} const a = cam(), spot = () => [(S.cam.x - plan.box.x0) / (plan.box.x1 - plan.box.x0), (S.cam.y - plan.box.y0) / (plan.box.y1 - plan.box.y0), S.cam.k / plan.whole], was_ = spot();
      await tapAt(seat(303)); await lie(); GK.card.close(); await advance(900); const there = spot(); let gap = there.map((v, i) => Math.abs(v - was_[i]));
      if (!{int(bool(state))}) {{ const b = cam(); await toWhole(); gap = [same(b, cam()) ? 0 : 1]; }}
      await rise(); return [Math.max(...gap) < .02, same(a, cam())];""", pre + _LYING)
    assert got == [True, True]


@both
def test_a_turn_in_the_middle_of_the_flight_to_an_issue_keeps_where_it_started(pre):
    got = _run(_TURN + """const a = cam(); await tapAt(seat(303), 40); const flying = S.isMoving(); await lie(); await rise(); GK.card.close(); await advance(900);
      return [flying, same(a, cam())];""", pre + _LYING)
    assert got == [True, True]


@both
def test_a_hand_or_another_choice_while_turned_counts_after_turning_back(pre):
    """돌린 채 끌었으면 그 자리가 이긴다. 돌리기 전으로 튀지 않는다. 다른 이슈를 골랐으면 그 이슈가 보인다."""
    got = _run(_TURN + """await tapAt(seat(303)); const a = cam(); await lie(); S.panBy(-30, 0); await advance(900); const late = phone ? [500, 520] : [900, 700], spot = () => (S.toWorld((S.insets.l + S.w - S.insets.r) / 2, S.h / 2)[0] - plan.box.x0) / (plan.box.x1 - plan.box.x0), put = spot(); await turnTo(...late, 40); await rise(); const dragged = same(a, cam()), kept = Math.abs(spot() - put) < .02;
      GK.card.close(); await advance(900); await toWhole(); await tapAt(seat(303)); const b = cam(); await lie(); await press('이슈 찾기'); GK.card.close(); await advance(900); await tapAt(seat(117)); const chosen = card(); await rise();
      const [x, y] = seat(chosen), i = S.insets; return [dragged, kept, chosen > 0 && chosen !== 303, same(b, cam()), card() === chosen, x > i.l && x < S.w - i.r && y > i.t && y < S.h - i.b];""", pre + _LYING)
    assert got == [False, True, True, False, True, True]


@both
@pytest.mark.parametrize("state", ["", "await press('시험과 게이트'); "], ids=["card", "place-card"])
def test_a_hand_move_while_turned_keeps_the_middle_the_card_leaves_open(pre, state):
    """눕힌 화면의 카드는 옆을, 세운 화면의 카드는 아래를 덮는다. 판의 가운데를 옮기면 고른 점이 손이 놓은 쪽의 반대편에 선다."""
    got = _run(_TURN + state + """await tapAt(seat(117)); await lie(); S.panBy(40, 0); await advance(900);
      const see = () => { const i = S.insets, x = (i.l + S.w - i.r) / 2, y = (i.t + S.h - i.b) / 2, [wx, wy] = S.toWorld(x, y), b = plan.box;
        return [(wx - b.x0) / (b.x1 - b.x0), (wy - b.y0) / (b.y1 - b.y0)]; };
      const a = see(); await rise(); const z = see(); return [card(), Math.abs(a[0] - z[0]) < .02 && Math.abs(a[1] - z[1]) < .02];""", pre + _LYING)
    assert got == [117, True]


@both
def test_a_new_answer_while_turned_does_not_lose_the_picture(pre):
    got = _run(_TURN + """await tapAt(seat(303)); const a = cam(); await lie(); await advance(60000); server.now = () => ({...answer, at: '2026-12-31T04:40:00', t: {...answer.t, 117: '바뀐 제목'}});
      const n = asked.length; fire(D, 'visibilitychange'); await advance(2000); const again = asked.length > n; await rise(); const ok = same(a, cam()); await lie(); await rise(); return [again, card(), ok, same(a, cam())];""", pre + _LYING)
    assert got == [True, 303, True, True]


@both
def test_a_flight_to_the_whole_while_turned_counts_after_turning_back(pre):
    got = _run(_TURN + """const whole = cam(); S.zoomBy(1.4, 200, 200); await advance(900); await lie(); await toWhole(); await rise(); return same(whole, cam());""", pre + _LYING)
    assert got is True


@both
def test_a_flight_after_a_hand_move_while_turned_leaves_no_hand_mark(pre):
    """손이 옮겼다는 표가 남으면, 곳으로 날아간 뒤에 되돌려도 곳에 새로 맞추지 않고 옮긴 자리를 배율만 바꿔 둔다."""
    got = _run(_TURN + """await lie(); S.panBy(30, 0); await advance(900); await press('시험과 게이트'); await rise(); const a = cam(); await toWhole(); await press('시험과 게이트'); return same(a, cam());""", pre + _LYING)
    assert got is True


@both
def test_choosing_again_while_turned_does_not_bring_the_old_picture_back(pre):
    got = _run(_TURN + """await tapAt(seat(303)); S.panBy(0, -40); await advance(900); const a = cam(); await lie(); await tapAt(seat(117)); const other = card(); await tapAt(seat(303)); const again = card();
      await rise(); return [other, again, same(a, cam())];""", pre + _LYING)
    assert got == [117, 303, False]


def test_the_picture_never_gets_lower_than_a_hand_can_use():
    assert _run("set('innerHeight', 100); W.innerHeight = 100; fire(W, 'resize'); await advance(900); return root.style.height;", PHONE) == "160px"


def test_the_card_covers_its_new_side_after_turning():
    """눕힌 폰의 카드는 오른쪽에, 세운 폰의 카드는 아래에 선다. 되감는 중이면 띠가 덮은 몫도 남는다."""
    got = _run(_TURN + """await tapAt(seat(303)); const see = () => [S.insets.r > 0, S.insets.b > 0], out = [see()]; await lie(); out.push(see()); await rise(); out.push(see());
      GK.card.close(); await advance(900); await key('v'); await key(' '); await tapAt(seat(100)); await lie(); out.push([card(), ...see()]); return out;""", PHONE + _LYING)
    assert got == [[False, True], [True, False], [False, True], [100, True, True]]


# ── 좁은 창의 단추 줄 ───────────────────────────────────────────────

def _beside(width, height=800, where=200):
    """마우스로 보는 `width`×`height` 의 창. 단추 줄은 162 이고 다가가면 「전체 보기」가 더 서서 250 이다. 첫 문장은 392, 「지금 보는 것」은 `where` 다."""
    return f"""size = {{width: {width}, height: {height}}};
      const near = e => e.parent.hasAttribute('data-near'), row = e => size.width - 12 - (near(e) ? 250 : 162);
      for (const [name, of] of [['offsetLeft', {{'gk-tools': row, 'gk-cap': () => 16, 'imap-where': () => 16}}], ['offsetWidth', {{'gk-cap': () => 392, 'imap-where': () => {where}}}],
          ['offsetTop', {{'gk-tools': () => 8, 'gk-cap': e => parseFloat(e.style.top) || 14, 'imap-where': e => parseFloat(e.style.top) || 12}}],
          ['offsetHeight', {{'gk-tools': () => 32, 'gk-cap': () => 80, 'imap-where': () => 42}}]]) {{
        const was = Object.getOwnPropertyDescriptor(Element0.prototype, name);
        Object.defineProperty(Element0.prototype, name, {{configurable: true, get() {{ const own = Object.keys(of).find(c => this.cls.has(c)); return own ? of[own](this) : was ? was.get.call(this) : 0; }}}});
      }}"""


_TOPS = "const tops = () => [root.all('.gk-cap')[0].style.top || '', root.all('.imap-where')[0].style.top || ''], cam = () => [S.cam.x, S.cam.y, S.cam.k].map(v => +v.toFixed(4)); "


def test_the_first_sentence_steps_below_the_buttons_and_the_map_stands_under_it():
    """좁은 창이나 큰 글자에서 「되감기」와 「이슈 찾기」가 첫 문장을 덮었다. 문장이 단추 밑에 서고, 지도의 맨 위는 그 문장의 밑이다."""
    body = _TOPS + "return [tops()[0], Math.min(...model.ids.map(id => seat(id)[1])) > {}];"
    assert _run(body.format(14 + 80), _beside(600)) == ["", True]
    assert _run(body.format(48 + 80), _beside(560)) == ["48px", True]


def test_the_name_of_the_place_steps_below_the_row_that_grows_when_near():
    """다가가면 「전체 보기」가 더 서서 단추 줄이 길어진다. 긴 곳 이름이 거기 닿으면 이름도 줄 밑에 선다."""
    body = _TOPS + "const before = tops()[1]; await press('시험과 게이트'); return [before, tops()[1]];"
    assert _run(body, _beside(520, where=240)) == ["", "48px"]
    assert _run(body, _beside(520, where=200)) == ["", ""]


def test_a_window_that_changes_while_near_does_not_move_the_first_picture():
    """첫 문장의 자리는 전체를 볼 때의 단추 줄로 잰다. 다가간 채 창이 바뀌었다 돌아와도 첫 그림이 그대로다."""
    got = _run(_TOPS + """const was = [tops()[0], ...cam()]; await press('시험과 게이트'); size = {width: 640, height: 801}; fire(W, 'resize'); await advance(900);
      size = {width: 640, height: 800}; fire(W, 'resize'); await advance(900); await key('0'); return [was, [tops()[0], ...cam()], tops()[0]];""", _beside(640))
    assert got[0] == got[1] and got[2] == ""
