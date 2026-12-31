"""web/river.js(이슈 #20806) — 「최근 2주」 화면의 누르기, 하루 벌리기, 목록, 키, 주소. 진짜 파일을 graphkit 시험의 가짜 브라우저에 싣는다.

그림의 모습은 여기서 재지 않는다(브라우저 몫). 점과 이름이 어디에 섰는지는 셈(`RiverLayout`)의 답을 엿들어 안다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import test_graphkit_js as kit
import ui

# 열흘 치 지어낸 두 주. 18일에 조수에게서 난 큰 갈래(100 과 그 아래 열둘)가 있고, 안 끝난 것은 여섯이다
_DATA = r"""
const N = (id, day, hour, o = {}) => ({id, t: '지어낸 이슈 ' + id, s: 'done', b: `2026-12-${day}T${String(hour).padStart(2, '0')}:10:00`, d: '2026-12-29T22:27:00', n: 2, hub: 0, end: '완료',
  up: [1, '조수 창'], all: 0, left: 0, kids: 0, items: 0, side: 1, room: 1, ...o});
const OPEN = {s: 'open', d: null, end: ''}, OUT = {up: null, side: 0, room: null};
const issues = [N(100, 18, 2, {n: 13, kids: 12, all: 12}), ...Array.from({length: 12}, (_, i) => N(101 + i, 18, 3 + i, {up: [100, '지어낸 이슈 100']})),
  N(120, 20, 9, {...OPEN, ...OUT}), N(121, 20, 11, {...OPEN, s: 'doing', up: [122, '문서 모음']}), N(122, 19, 8, OUT), N(123, 20, 12, {...OPEN, up: [122, '문서 모음']}),
  N(124, 24, 9, {...OPEN, s: 'hold'}), N(125, 24, 15, OUT), N(126, 27, 9, OUT), N(127, 30, 1, OPEN), N(128, 20, 10, OPEN), N(129, 22, 10, {up: [90, '두 주 앞의 이슈'], ...{side: 0, room: null}})];
const answerOf = (list, more = {}) => {
  const days = Array.from({length: 15}, (_, i) => { const date = '2026-12-' + (16 + i), mine = list.filter(n => n.b.startsWith(date)); const talk = mine.filter(n => n.side).length;
    return [date, talk, mine.length - talk, mine.filter(n => n.s !== 'done').length]; });
  const rooms = list.some(n => n.side) ? [1] : [];
  return {ok: true, at: '2026-12-30T04:40:00', from: '2026-12-16', to: '2026-12-30', now: true, prev: '2026-12-02', next: null, scope: '', big: 12, cut: 0, main: rooms.length ? 1 : null, rooms, days,
    nodes: [...rooms.map(id => N(id, 16, 1, {t: '조수 창', hub: 1, s: 'open', d: null, up: null, side: 0, room: null, b: '2026-12-01T09:00:00'})), ...list], ...more};
};
let answer = answerOf(issues);
/* 앞의 두 주 셋(새것부터). 12-02 의 두 주에 129 가 나온 이슈 90 이 있고, 11-18 의 두 주는 비었고, 11-04 의 두 주가 맨 처음이다 */
const shiftDay = (date, by) => new Date(Date.parse(date) + by * 864e5).toISOString().slice(0, 10);
const past = (from, list, next, prev) => ({...answerOf([]), from, to: shiftDay(from, 13), now: false, prev, next, nodes: list,
  days: Array.from({length: 14}, (_, i) => { const date = shiftDay(from, i), mine = list.filter(n => n.b.startsWith(date)); return [date, 0, mine.length, mine.filter(n => n.s !== 'done').length]; })});
const P = (id, month, day, o = {}) => ({...N(id, day, 9, {...OUT, ...o}), b: `2026-${month}-${day}T09:00:00`});
const W1 = past('2026-12-02', [P(80, '12', '02'), P(90, '12', '08', {t: '두 주 앞의 이슈'}), P(91, '12', '14', OPEN), P(92, '12', '15'), P(93, '12', '15', {up: [70, '세지 않는 창']})], 'now', '2026-11-18');
const W2 = past('2026-11-18', [], '2026-12-02', '2026-11-04'), W3 = past('2026-11-04', [P(60, '11', '05'), P(61, '11', '17')], '2026-11-18', null);
/* 가짜 서버 — 물은 주소를 적고 `wait` ms 뒤에 답한다. 진짜 서버의 약속대로 from 이 없으면 지금의 두 주, 없는 이슈의 with 는 404 다 */
const asked = [], server = {wait: 0, down: false, gone: false, now: () => answer};
const served = q => q.has('with') ? [server.now(), W1, W2, W3].find(w => w && w.nodes.some(n => n.id === +q.get('with') && !w.rooms.includes(n.id))) : [W1, W2, W3].find(w => w.from === q.get('from')) || server.now();
globalThis.fetch = (url, o = {}) => new Promise((ok, no) => {
  const q = new URL(url).searchParams;
  asked.push(String(url).replace('https://x/console/river/data?repo=a', ''));
  if (o.signal) o.signal.addEventListener('abort', () => no(new Error('끊었다')));
  setTimeout(() => {
    if (server.down) { no(new Error('망이 없다')); return; }
    const got = server.gone ? null : served(q);
    ok({ok: !!got, status: got ? 200 : 404, json: async () => got ? JSON.parse(JSON.stringify(got)) : {ok: false, why: '없는 이슈'}});
  }, server.wait);
});
"""

_PAGE = r"""
const CFG = {data: '/console/river/data?repo=a', issue: '/console/issues/{id}', around: '/console/issues/{id}/around',
  words: {open: '열림', doing: '진행', hold: '보류', done: '완료'}};
D.getElementById = id => D.documentElement.walk().find(e => e.id === id) || null;
Date.now = () => Date.parse('2026-12-30T04:40:00') + clock;
W.innerHeight = 800; set('innerHeight', 800); set('scrollY', 0);
Element0.prototype.getContext = () => new Proxy({globalAlpha: 1}, {get: (o, k) => k in o ? o[k] : k === 'measureText' ? s => ({width: s.length * 8}) : () => ({data: [0, 0, 0, 255]}),
  set: (o, k, v) => { o[k] = v; return true; }});
Element0.prototype.querySelectorAll = function (s) { return this.walk().filter(e => s === '[data-pact]' ? 'data-pact' in e.attrs : s[0] === '.' ? e.cls.has(s.slice(1)) : e.tag === s); };
Element0.prototype.querySelector = function (s) { return this.querySelectorAll(s)[0] || null; };
Object.defineProperty(Element0.prototype, 'nextElementSibling', {get() { const all = this.parent.children; return all[all.indexOf(this) + 1]; }});
Object.defineProperty(Element0.prototype, 'offsetTop', {configurable: true, get() { return this.parent.children.indexOf(this) * 50; }});
/* 요소의 네모 — 무대만 화면을 채우고 떠 있는 것은 자리를 안 차지한다 */
let size = {width: 1000, height: 800};
Element0.prototype.getBoundingClientRect = function () { return this.cls.has('gk-stage') || this.id === 'rv-root' ? {left: 0, top: 0, right: size.width, bottom: size.height, ...size} : {left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0}; };
let rowHigh = 44;   /* 폰의 아래 단추 줄 */
Object.defineProperty(Element0.prototype, 'offsetHeight', {configurable: true, get() { return this.cls.has('gk-tools') ? rowHigh : 200; }});
/* 다시 채우면 진짜 브라우저처럼 굴린 자리가 처음으로 가고, 사라진 것에 있던 초점은 body 로 간다 */
const refill = Element0.prototype.replaceChildren;
Element0.prototype.replaceChildren = function (...l) {
  if (this.scrollTop) this.scrollTop = 0;
  if (this.children.some(c => c.contains(D.activeElement))) D.activeElement = D.body;
  refill.apply(this, l);
};
const click = Element0.prototype.click;
Element0.prototype.click = function () { click.call(this); if (this.onclick) this.onclick({detail: 0}); };
const root = new Element0('div'), first = new Element0('script');
root.setAttribute('id', 'rv-root'); root.setAttribute('data-cfg', JSON.stringify(CFG)); first.setAttribute('id', 'rv-first');
for (const a of ['rv-find', 'rv-fit']) { const b = new Element0('button'); b.setAttribute('data-pact', a); root.append(b); }
for (const e of [root, ...root.children]) e.style = {setProperty() {}};
D.body.append(root, first); D.documentElement.cls.add('hkon');
W._kb0.ch = e => e.key.length === 1 ? e.key : ''; W._kb0.isEdit = t => t.tag === 'input';
loc.origin = 'https://x'; Object.defineProperty(loc, 'href', {get: () => 'https://x' + full()});
loc.search = '?repo=a'; loc.pathname = '/console/river'; H.es[1].url = '/console/river?repo=a'; H.es[1].state = null;
const spyOn = (host, name, wrap) => { let v; Object.defineProperty(host, name, {configurable: true, get: () => v, set: x => { v = wrap(x); }}); };
let S, names = [], plan, seats;   /* seats 는 이름이 비켜 선 것들의 자리(RL.names 의 blocks) */
spyOn(W, 'GK', g => { spyOn(g, 'Stage', make => (h, o) => (S = make(h, o))); return g; });
spyOn(globalThis, 'RiverLayout', a => { spyOn(a, 'names', f => (...x) => { const got = f(...x); names = got.names; plan = x[1]; seats = x[4].blocks; return got; }); return a; });
"""

_TOOLS = r"""
const RL = globalThis.RiverLayout, model = answer && RL.model(answer), GK = W.GK;
const card = () => GK.card.k, mode = () => root.all('.gk-main')[0].attrs['data-mode'], hash = () => loc.hash, focusPicture = () => root.all('.gk-stage')[0].focus();
const pt = (x, y) => ({pointerId: 1, pointerType: phone ? 'touch' : 'mouse', isPrimary: true, button: 0, clientX: x, clientY: y});
const tapAt = async ([x, y]) => { fire(S.host, 'pointerdown', pt(x, y)); await advance(30); fire(S.host, 'pointerup', pt(x, y)); await advance(900); };
const seat = id => S.toScreen(...plan.at.get(id)), middleOf = i => (plan.pos(i) + plan.pos(Math.min(i + 1, model.end))) / 2;
const key = async (k, more) => { const e = fire(D.activeElement, 'keydown', {key: k, ...more}); await advance(900); return e.defaultPrevented; };
const at = () => loc.search + loc.hash.split('&c=')[0].replace(/^#c=.*/, ''), press = async (name, wait = 900) => { const b = root.all('button').find(b => (b.attrs['aria-label'] || b.textContent) === name); if (!b) return false; b.click(); await advance(wait); return true; };
const note = () => { const n = root.all('.rv-note')[0]; return n && !n.hidden ? n.children.filter(c => !c.hidden).map(c => c.textContent).join('') : ''; }, chosenSeat = () => S.toScreen(...plan.at.get(card())).map(Math.round), back = async () => { H.back(); await advance(900); };
const comeAgain = async (away, wait = 900) => { clock += away; fire(D, 'visibilitychange'); await advance(wait); };
const lines = () => root.all('.rv-rows')[0].children.map(e => (e.tag === 'button' ? '- ' : e.tag + ' ') + e.children.concat(e.children.length ? [] : e).map(c => c.textContent).filter(Boolean).join(' | '));
"""


def _run(body, pre="", at="", search=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — river.js 동작 검사를 건너뛴다")
    here = f"loc.search += {json.dumps(search)}; loc.hash = {json.dumps(at)}; H.es[1].url += {json.dumps(search + at)};"
    js = "\n;\n".join([kit._ENV, _DATA, _PAGE, pre, here, "first.textContent = JSON.stringify(answer);", str(ui.FEEL_JS), str(ui.BACKLAYER_JS), str(ui.GRAPHKIT_JS),
                       str(ui.RIVER_LAYOUT_JS), str(ui.RIVER_JS), _TOOLS,
                       "(async function(){ await advance(1000);" + body + "})().then(v => { console.log(JSON.stringify(v ?? null)); process.exit(0); },"
                       " e => { console.error(e); process.exit(1); });"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


PHONE = "phone = true; size = {width: 390, height: 640};"


# ── 누르기 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "phone"])
def test_every_dot_of_an_opened_day_answers_with_its_own_card(pre):
    got = _run("""await key('ArrowRight'); await key('ArrowRight'); await key('ArrowRight'); const ids = model.days[2].ids, wrong = [];
      for (const id of ids) { await tapAt(seat(id)); if (card() !== id) wrong.push([id, card()]); GK.card.close(); await advance(500); } return [loc.hash, ids.length, wrong];""", pre)
    assert got == ["#d=2026-12-18", 13, []]


def test_the_first_picture_on_a_phone_opens_the_day_unless_a_name_or_an_open_dot_is_pressed():
    """끝난 점을 누르면 그날이 벌어진다. 안 끝난 점은 그려진 만큼만 그 이슈이고, 한 뼘 옆은 날이다. 갈래의 이름은 그 이슈다."""
    got = _run("""const out = [], back = async () => { GK.card.close(); if (mode() !== 'whole') await key('0'); await advance(900); };
      await tapAt(seat(125)); out.push([card(), hash()]); await back();
      await tapAt(seat(124)); out.push([card(), mode()]); await back();
      const [x, y] = seat(124), away = RL.radius(plan, 124, 1) + 3.6; await tapAt([x + away + 3, y]); out.push([card(), hash()]); await back();
      const b = names.find(n => n.id === 100).box; await tapAt(S.toScreen((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2)); out.push([card(), mode()]); return out;""", PHONE)
    assert got == [[-1, "#d=2026-12-24"], [124, "whole"], [-1, "#d=2026-12-24"], [100, "whole"]]


def test_with_a_mouse_a_done_dot_of_the_first_picture_is_chosen_and_the_ground_opens_the_day():
    got = _run("""await tapAt(seat(125)); const a = [card(), mode()]; await tapAt([middleOf(11), 60]); const b = [card(), mode()]; await tapAt([middleOf(11), 60]); return [a, b, [card(), hash()]];""")
    assert got == [[125, "whole"], [-1, "whole"], [-1, "#d=2026-12-27"]]      # 카드가 떠 있으면 빈 데는 카드를 닫는다


def test_a_name_wins_over_the_dots_beside_it_and_a_dot_wins_beside_a_name():
    got = _run("""const b = names.find(n => n.id === 100).box, inside = S.opt.hit((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, 200);
      const [x, y] = plan.at.get(101); return [inside, S.opt.hit(x, y, 8), S.opt.hit(b.x1 + 1, b.y0, 8)];""")
    assert got == [100, 101, 101]      # 마지막은 이름의 1px 곁이면서 101 의 점 위다


def test_the_day_names_are_days_not_dots():
    got = _run("await tapAt([middleOf(2), 795]); return [hash(), S.opt.hit(middleOf(2), 795, 500)];")
    assert got == ["#d=2026-12-18", -1]


def test_a_press_while_the_picture_is_moving_chooses_nothing():
    got = _run("""fire(D.activeElement, 'keydown', {key: 'ArrowRight'}); await advance(100); const [x, y] = seat(125); fire(S.host, 'pointerdown', pt(x, y)); fire(S.host, 'pointerup', pt(x, y));
      await advance(40); const during = card(); await advance(900); return [during, card(), hash()];""")
    assert got == [-1, -1, "#d=2026-12-16"]


# ── 하루, 목록 ──────────────────────────────────────────────────────

def test_an_opened_day_says_its_numbers():
    got = _run("""await tapAt([middleOf(2), 60]); const said = root.all('.rv-day')[0].textContent; await tapAt([middleOf(4), 60]); const other = root.all('.rv-day')[0].textContent;
      await key('0'); const steps = root.all('.rv-steps')[0].children; await key('ArrowRight'); await key('ArrowRight'); return [said, other, steps.length, hash()];""")
    assert got[0] == "18일 금요일, 새 이슈 13개조수에게 한 말에서 13개, 조수 밖에서 0개"
    assert got[1] == "20일 일요일, 새 이슈 4개조수에게 한 말에서 3개, 조수 밖에서 1개, 안 끝난 4개"
    assert got[2:] == [2, "#d=2026-12-17"]


@pytest.mark.parametrize("gap,want", [(130, 127), (60, -1)])
def test_a_long_gap_between_frames_ends_the_movement(gap, want):
    """프레임이 100ms 넘게 비면 남은 움직임을 버리고 바로 바꾼다 — 그 뒤의 누름은 새 자리에서 듣는다. 옮기는 중에는 아무것도 안 고른다."""
    got = _run("""const at = RL.layout(model, {w: 1000, h: 800, touch: false}, {day: 14}).at.get(127), gap = %d; set('requestAnimationFrame', f => setTimeout(() => f(clock), gap));
      fire(D.activeElement, 'keydown', {key: 'ArrowLeft'}); await advance(gap + 20); return S.opt.hit(...at, 8);""" % gap)
    assert got == want


def test_the_list_stands_from_the_oldest_day_and_gathers_what_came_from_one_issue():
    got = _run("await key('a'); return [mode(), hash(), root.all('.rv-list')[0].children[0].children[0].textContent, lines()];")
    assert got[:2] == ["list", "#open=1"]
    assert got[2] == "안 끝난 6개닷새 이상 된 것 5개열림 4, 보류 1진행 1"
    assert got[3] == ["h3 20일 일요일 | 10일 전 | 4개", "- 지어낸 이슈 120", "- 지어낸 이슈 128", "p 문서 모음, 여기서 2개", "- 지어낸 이슈 121", "- 지어낸 이슈 123",
                      "h3 24일 목요일 | 6일 전 | 1개", "- 지어낸 이슈 124", "h3 30일 수요일 | 오늘 | 1개", "- 지어낸 이슈 127"]


def test_a_row_chooses_its_issue_in_the_picture_and_the_list_comes_back():
    got = _run("""await key('a'); const row = root.all('.rv-rows')[0].all('button')[3]; row.click(); await advance(900); const a = [card(), hash().replace(/&c=.*/, '')];
      await key('Escape'); const b = [card(), mode(), D.activeElement === row]; await key('Escape'); return [a, b, [mode(), hash()]];""")
    assert got == [[123, "#open=1&i=123"], [-1, "list", True], ["whole", ""]]


def test_a_day_and_the_list_are_one_step_back_on_a_phone():
    """폰의 뒤로는 카드, 벌린 하루나 편 목록 차례로 하나씩 걷는다."""
    got = _run("""await tapAt(seat(125)); root.all('.rv-open')[0].click(); await advance(900); const open = [mode(), H.i]; root.all('.rv-rows')[0].all('button')[0].click(); await advance(900);
      const deep = [card(), H.i]; history.back(); await advance(900); const one = [card(), mode(), H.i]; history.back(); await advance(900); return [open, deep, one, [mode(), H.i, hash()]];""", PHONE)
    assert got == [["list", 2], [120, 3], [-1, "list", 2], ["whole", 1, ""]]


# ── 키 ──────────────────────────────────────────────────────────────

def test_j_and_k_go_round_the_families_the_day_or_the_list():
    got = _run("""await key('j'); const big = card(); await key('0'); await tapAt([middleOf(4), 60]); const day = []; for (let i = 0; i < 5; i++) { await key('j'); day.push(card()); }
      await key('k'); const back = card(); await key('0'); await key('a'); focusPicture(); const list = []; for (let i = 0; i < 6; i++) { await key('j'); list.push(card()); } return [big, day, back, list];""")
    assert got == [100, [120, 128, 121, 123, 120], 123, [120, 128, 121, 123, 124, 127]]


def test_arrows_move_from_the_chosen_dot_and_enter_opens_it():
    got = _run("""await tapAt(seat(125)); await key('ArrowRight'); const next = card(), right = plan.at.get(next)[0] > plan.at.get(125)[0]; const opened = [];
      root.all('.gk-go')[0].addEventListener('click', e => opened.push(e.target.attrs.href)); focusPicture(); await key('Enter'); return [next !== 125, right, opened.length === 1 && opened[0] === '/console/issues/' + next];""")
    assert got == [True, True, True]


def test_keys_that_are_the_consoles_and_keys_while_typing_are_left_alone():
    got = _run("""const mine = []; for (const k of ['[', ']', 'x', 'ArrowUp', 'Enter']) mine.push(await key(k)); const box = new Element0('input'); D.body.append(box); box.focus(); mine.push(await key('a'));
      focusPicture(); mine.push(await key('a', {ctrlKey: true})); D.documentElement.cls.delete('hkon'); mine.push(await key('a')); return [mine, mode()];""")
    assert got == [[False] * 8, "whole"]


def test_the_slash_opens_the_finder_and_an_issue_of_these_weeks_is_chosen():
    got = _run("""const asked = []; set('fetch', async url => { asked.push(String(url)); return {ok: true, json: async () => ({ok: true, hits: [[125, '지어낸 이슈 125', 'done']]})}; });
      loc.assign = url => asked.push('가다 ' + url); await key('/'); const input = root.all('input')[0]; input.value = '125'; fire(input, 'input'); await advance(600); fire(input, 'keydown', {key: 'Enter'}); await advance(900);
      return [asked, card()];""")
    assert got == [["https://x/console/river/data?repo=a&find=125"], 125]


# ── 글, 주소, 빈 때 ─────────────────────────────────────────────────

@pytest.mark.parametrize("at,want", [("#d=2026-12-18&i=103", ["day", 103]), ("#open=1&i=124", ["list", 124]), ("#i=100", ["whole", 100]), ("#d=2026-11-01&i=9999", ["whole", -1])])
def test_the_address_brings_the_day_the_list_and_the_card_back(at, want):
    assert _run("return [mode(), card()];", at=at) == want


def test_the_camera_in_the_address_is_kept():
    got = _run("return [S.cam.x, S.cam.y, S.cam.k];", at="#c=300,200,3")
    assert got == [300, 200, 3]


@pytest.mark.parametrize("chosen,ways", [(103, "#100 지어낸 이슈 100"), (129, "#90 두 주 앞의 이슈")])
def test_the_card_leads_to_the_issues_around_it_and_to_where_it_came_from(chosen, ways):
    """나온 이슈가 이 그림에 없어도(129) 「어디서 나왔나」는 단추다 — 그 이슈의 두 주로 간다."""
    got = _run("return [root.all('.gk-also')[0].children.map(a => a.attrs.href), root.all('.gk-pick').length, root.all('.gk-rows')[0].children[1].textContent];", at=f"#i={chosen}")
    assert got == [[f"/console/issues/{chosen}/around"], 1, ways]


def test_weeks_without_the_assistant_say_nothing_of_the_two_sides():
    got = _run("""const cap = root.all('.gk-cap')[0].textContent; await tapAt([middleOf(4), 60]); return [cap, root.all('.rv-day')[0].textContent];""",
               "answer = answerOf(issues.map(n => ({...n, side: 0, room: null, up: n.up && n.up[0] === 1 ? null : n.up})));")
    assert "조수" not in got[0] + got[1] and got[0].startswith("18일에 가장 부풀었다(13개).") and got[1] == "20일 일요일, 새 이슈 4개안 끝난 4개"


@pytest.mark.parametrize("pre,said,done", [
    ("answer = answerOf([]);", "이 두 주에 난 이슈가 없다앞 두 주 보기", False),
    ("answer = answerOf([], {scope: '문서함', prev: null});", "이 두 주에 난 문서함 이슈가 없다", False),
    ("answer = null;", "최근 2주를 못 읽었다다시 읽기", None),
    ("answer = answerOf(issues.map(n => ({...n, s: 'done', d: '2026-12-29T22:27:00'})));", None, True),
], ids=["empty", "scope", "unread", "all-done"])
def test_nothing_to_draw_and_nothing_left(pre, said, done):
    got = _run("""const none = root.all('.rv-none')[0], shown = c => !root.all(c)[0].hidden;
      return [none.hidden ? null : none.textContent, answer ? shown('.rv-done') : [shown('.rv-done'), shown('.rv-open'), shown('.gk-tools')]];""", pre)
    assert got == [said, [False, False, False] if done is None else done]      # 못 읽었으면 단추 줄이 통째로 없다


def test_a_finger_takes_the_first_line_away_and_it_comes_back():
    got = _run("""const cap = root.all('.gk-cap')[0], off = () => 'data-off' in cap.attrs, a = off(); fire(S.host, 'pointerdown', pt(200, 300)); await advance(100); const b = off();
      fire(S.host, 'pointercancel', pt(200, 300)); fire(W, 'pointercancel', pt(200, 300)); await advance(400); return [a, b, off(), cap.all('.rv-key').length];""", PHONE)
    assert got == [False, True, False, 1]


# ── 다시 세우기 ─────────────────────────────────────────────────────

_REDRAW = """const cam = () => [S.cam.x, S.cam.y, S.cam.k];
  const fonts = async () => { fire(D.fonts, 'loadingdone'); await advance(900); return cam(); };
  const lower = async by => { size = {...size, height: size.height - by}; fire(W, 'resize'); await advance(900); return cam(); };"""


@pytest.mark.parametrize("pre,choose,want", [("", "await tapAt(seat(125));", 125), (PHONE, "await key('j');", 100)], ids=["desk", "phone"])
def test_redrawing_the_same_window_keeps_the_camera_of_a_chosen_dot(pre, choose, want):
    """두 주 전체(1배)에서 하나를 골라 카드를 띄운 채 글꼴이 오거나 창 높이가 바뀌어도 배율은 그대로고, 보던 자리는 같은 곳이다."""
    got = _run(_REDRAW + choose + """ const h = size.height, a = [card(), ...cam()], b = await fonts(), c = await lower(40); return [a, b, c, (h - 40) / h];""", pre)
    (chosen, x, y, k), after_fonts, lower, ratio = got
    assert (chosen, k) == (want, 1)
    assert after_fonts == [x, y, k]
    assert lower == pytest.approx([x, y * ratio, k])


def test_redrawing_keeps_the_camera_that_came_from_the_address():
    got = _run(_REDRAW + "const a = cam(), b = await fonts(), c = await lower(40); return [a, b, c, hash()];", at="#i=125&c=500,400,1")
    assert got[0] == got[1] and got[0][2] == 1
    assert got[2] == pytest.approx([got[0][0], got[0][1] * 760 / 800, 1])
    assert got[3].endswith("c=500,380,1")      # 주소도 같은 곳, 같은 1배를 말한다


@pytest.mark.parametrize("cam", ["c=195,320,1", "c=195,360,1", "c=100,200,2"])
def test_a_screen_that_shrinks_and_grows_back_ends_where_it_was(cam):
    """폰 껍데기는 다른 면을 여는 동안 이 면을 40px 낮췄다가 되돌린다. 무대가 제 울타리로 당긴 자리를 다시 비례로 옮기면 돌아올 때마다 밀린다."""
    got = _run(_REDRAW + "const a = cam(); await lower(40); const b = await lower(-40); return [a, b];", PHONE, at="#i=125&" + cam)
    assert got[1] == pytest.approx(got[0])


def test_the_camera_in_the_address_does_not_drift_while_the_page_takes_its_height():
    """그림의 높이는 스크립트가 잰다. 무대가 그전의 높이를 보고 서면, 곧 바뀐 높이에 맞춰 주소의 자리까지 옮긴다 — 새로 고칠 때마다 조금씩 내려간다."""
    got = _run("fire(W, 'resize'); await advance(900); return [S.h, S.cam.x, S.cam.y, S.cam.k];",
               "size = {width: 1000, get height() { return parseFloat(root.style.height) || 700; }};", at="#c=300,200,3")
    assert got == [800, 300, 200, 3]


def test_a_turned_screen_starts_over_without_diving_to_the_chosen_dot():
    got = _run("""await key('j'); const was = plan.standing; size = {width: 640, height: 390}; fire(W, 'resize'); await advance(900); return [was, plan.standing, card(), S.cam.k];""", PHONE)
    assert got == [True, False, 100, 1]


def test_closing_the_card_forgets_where_the_buttons_stood():
    """카드가 서면 단추가 왼쪽으로 비킨다. 닫은 뒤에는 이름이 돌아온 단추 자리를 비켜야 한다."""
    pre = """const rect = Element0.prototype.getBoundingClientRect;
      Element0.prototype.getBoundingClientRect = function () { if (!this.cls.has('rv-open')) return rect.call(this); const left = W.GK.card.k >= 0 ? 400 : 700; return {left, top: 12, right: left + 100, bottom: 48, width: 100, height: 36}; };"""
    got = _run("""const at = () => seats.filter(b => b.w === 108).map(b => b.x); await tapAt(seat(125)); const up = at(); GK.card.close(); await advance(900); return [up, at()];""", pre)
    assert got == [[396], [696]]


# ── 빈 때와 주소 ────────────────────────────────────────────────────

def test_an_arrow_in_an_empty_window_opens_nothing_and_writes_nothing():
    got = _run("const steps = H.i; await key('ArrowRight'); return [mode(), hash(), H.i - steps];", "answer = answerOf([]);")
    assert got == ["none", "", 0]


@pytest.mark.parametrize("at,left,pre", [
    ("#d=2026-11-01&i=9999", "", ""),
    ("#d=2026-12-18&open=1", "#open=1", ""),
    ("#d=2026-12-18&i=9999&c=300,200,3", "#d=2026-12-18&c=300,200,3", ""),
    ("#open=1", "", "answer = answerOf(issues.map(n => ({...n, s: 'done', d: '2026-12-29T22:27:00'})));"),
    ("#d=2026-12-18&i=103", "#d=2026-12-18&i=103", ""),
], ids=["gone", "list-wins", "camera-stays", "nothing-open", "all-honoured"])
def test_after_the_first_drawing_the_address_says_what_stands_on_the_screen(at, left, pre):
    got = _run("return [hash(), H.es.length];", pre, at=at)
    said = got[0] if "c=" in left else got[0].split("&c=")[0]      # 고른 이슈가 있으면 보던 자리(c)는 늘 덧적힌다
    assert said == left and got[1] == _run("return H.es.length;", pre, at=left)      # 고쳐 적을 뿐 새 칸을 쌓지 않는다


# ── 옆 판과 바닥 판 ─────────────────────────────────────────────────

@pytest.mark.parametrize("width,height,touch,sheet", [(390, 640, True, True), (844, 300, True, False), (1024, 700, True, False), (1000, 800, False, False), (700, 900, False, False)])
def test_the_list_is_a_bottom_sheet_exactly_when_the_picture_stands(width, height, touch, sheet):
    """river.css 는 #rv-root 의 data-sheet 만 보고 목록을 바닥 판으로 올린다 — 셈이 자리를 비우는 쪽과 늘 같다."""
    pre = f"phone = {str(touch).lower()}; size = {{width: {width}, height: {height}}};"
    got = _run("await key('a'); return [mode(), 'data-sheet' in root.attrs, plan.W < plan.w, plan.H < plan.h];", pre)
    assert got == ["list", sheet, not sheet, sheet]


@pytest.mark.parametrize("width,height,one,far", [(844, 185, True, 44), (844, 263, False, 70), (390, 640, False, 10)])
def test_a_low_lying_phone_puts_the_header_of_the_opened_day_in_one_line(width, height, one, far):
    """머리의 높이를 두 줄 70, 한 줄 40 으로 지어 둔다. 남는 하루가 120 이 안 되면 한 줄(data-one)이다."""
    pre = f"""phone = true; size = {{width: {width}, height: {height}}};
      Object.defineProperty(Element0.prototype, 'offsetHeight', {{configurable: true, get() {{ return this.cls.has('rv-day') ? 'data-one' in this.attrs ? 40 : 70 : 20; }}}});"""
    got = _run("await tapAt([plan.standing ? 200 : middleOf(2), plan.standing ? S.h - middleOf(2) : 100]); return [mode(), 'data-one' in root.all('.rv-day')[0].attrs, plan.margin.far];", pre)
    assert got == ["day", one, far]


# ── 누르기의 차례 ───────────────────────────────────────────────────

def test_in_an_opened_day_the_dot_under_the_finger_wins_over_a_name_lying_on_it():
    got = _run("""await key('ArrowRight'); await key('ArrowRight'); await key('ArrowRight'); const ids = model.days[2].ids, [x, y] = plan.at.get(105);
      /* 같은 이름의 글자 위이면서 어느 점의 손가락 밑도 아닌 자리 — 거기서는 이름이 이긴다 */
      const clear = Array.from({length: 300}, (_, i) => y + i).find(q => ids.every(id => Math.hypot(plan.at.get(id)[0] - x, plan.at.get(id)[1] - q) > 14));
      names.push({id: 101, box: {x0: x - 30, x1: x + 30, y0: y - 8, y1: clear + 8}}); return [ids.includes(105), S.opt.hit(x, y, 8), S.opt.hit(x, clear, 8)];""")
    assert got == [True, 105, 101]


def test_on_the_phones_first_picture_a_name_beside_a_dot_counts_only_when_no_other_dot_is_nearer():
    """이름 곁은 손가락이 그 글자에 어느 점보다 가까울 때만이다. 점이 더 가까우면 누른 것은 그 점이다 — 이름이 서 있으면 그 이슈, 아니면 날."""
    got = _run("""const k = S.cam.k, [x, y] = plan.at.get(125), r = RL.radius(plan, 125, k) / k, near = (r * k + 6) / k;   /* 점의 가장자리에서 6px */
      const name = (id, left) => ({id, box: {x0: x + left, x1: x + left + 40 / k, y0: y - 8 / k, y1: y + 8 / k}}), put = (...l) => names.splice(0, names.length, ...l);
      const others = Math.min(...[...plan.at].filter(([id]) => id !== 125).map(([, [px, py]]) => Math.hypot(px - x, py - y) * k));
      const hit = dx => S.opt.hit(x + dx, y, 8), out = [];
      put(name(100, near)); out.push(hit(0), hit(r + 2 / k));   /* 끝난 점 위와 그 2px 곁 — 남의 이름이 10px 안이어도 날이다 */
      put(name(100, near), name(125, 60 / k)); out.push(hit(0), hit(r + 2 / k));   /* 제 이름이 멀리(이음줄) 선 점 */
      put(name(125, 60 / k)); out.push(hit(0));   /* 곁에 아무 이름이 없어도 제 이름이 선 점이면 그 이슈다 */
      put(name(100, r + 12 / k)); out.push(hit(r + 9 / k));   /* 글자까지 3px, 점까지 9px */
      put(name(100, -20 / k)); out.push(hit(0));   /* 글자에 덮인 점 */
      return [mode(), others > 30, out];""", PHONE)
    assert got == ["whole", True, [-1, -1, 125, 125, 125, 100, 100]]


# ── 두 주 옮기기 ────────────────────────────────────────────────────
# 물은 주소(asked)는 미리 받기도 든다. 가짜 서버의 두 주: 지금(12-16~30) ← 12-02 ← 11-18(빔) ← 11-04(맨 처음)

def test_arrows_past_the_edge_day_open_the_edge_day_of_the_next_window_and_pile_nothing():
    got = _run("""const depth = H.es.length, out = []; for (const k of ['ArrowLeft', 'ArrowRight', 'ArrowRight']) { await key(k); out.push([at(), mode()]); } return [out, H.es.length - depth];""", at="#d=2026-12-16")
    assert got == [[["?repo=a&from=2026-12-02#d=2026-12-15", "day"], ["?repo=a#d=2026-12-16", "day"], ["?repo=a#d=2026-12-17", "day"]], 0]


def test_the_buttons_move_two_weeks_and_the_way_back_to_now_stands_only_in_the_past():
    """데스크톱의 두 단추는 하루를 벌려 두었어도 두 주다. 벌린 날은 접히고, 편 목록은 옆 두 주에서도 펴져 있다."""
    got = _run("""const now = () => !root.all('button').find(b => b.textContent === '최근 2주로').hidden, out = [[at(), now()]];
      for (const b of ['앞 두 주', '앞 두 주', '뒤 두 주', '최근 2주로']) { await press(b); out.push([at(), now()]); }
      await key('a'); await press('앞 두 주'); out.push([at(), mode()]); return out;""", at="#d=2026-12-18")
    assert got == [["?repo=a#d=2026-12-18", False], ["?repo=a&from=2026-12-02", True], ["?repo=a&from=2026-11-18", True], ["?repo=a&from=2026-12-02", True],
                   ["?repo=a", False], ["?repo=a&from=2026-12-02#open=1", "list"]]


def test_the_round_buttons_on_a_phone_are_windows_first_and_days_once_a_day_is_open():
    got = _run("""const names = () => root.all('.rv-steps')[0].children.map(b => b.attrs['aria-label']), a = names(); await press('앞 두 주'); const b = [at(), names()];
      await key('ArrowLeft'); await press('앞 날'); const c = [at(), names()]; await press('다음 날'); await press('다음 날'); return [a, b, c, at()];""", PHONE)
    assert got == [["앞 두 주", "뒤 두 주"], ["?repo=a&from=2026-12-02", ["앞 두 주", "뒤 두 주"]], ["?repo=a&from=2026-12-02#d=2026-12-14", ["앞 날", "다음 날"]], "?repo=a#d=2026-12-16"]


def test_the_buttons_say_what_they_do_after_a_fold_is_opened():
    got = _run("""const names = () => root.all('.rv-steps')[0].children.map(b => b.attrs['aria-label']), a = names(); phone = false; size = {width: 1300, height: 800}; fire(W, 'resize'); await advance(900); return [a, names()];""", PHONE, at="#d=2026-12-20")
    assert got == [["앞 날", "다음 날"], ["앞 두 주", "뒤 두 주"]]


def test_where_no_window_is_left_the_button_says_so_and_does_nothing():
    got = _run("""const off = () => root.all('.rv-steps')[0].children.map(b => b.attrs['aria-disabled'] === 'true'), n = asked.length, a = [off(), root.all('.rv-steps')[0].children[1].title || root.all('.rv-steps')[0].children[1].attrs.title];
      await press('뒤 두 주'); await key('ArrowLeft'); await key('ArrowRight'); const b = [at(), off()]; await press('최근 2주로'); return [a, b, asked.slice(n).filter(u => !u)];""")
    assert got == [[[False, True], "뒤 두 주는 없다"], ["?repo=a#d=2026-12-30", [False, True]], []]


@pytest.mark.parametrize("keys,want", [
    (["ArrowLeft", "ArrowLeft"], "?repo=a&from=2026-12-02#d=2026-12-14"),
    (["ArrowLeft", "ArrowRight"], "?repo=a#d=2026-12-16"),
    (["ArrowLeft", "ArrowLeft", "ArrowRight"], "?repo=a&from=2026-12-02#d=2026-12-15"),
    (["ArrowLeft", "ArrowRight", "ArrowRight"], "?repo=a#d=2026-12-17"),
    (["ArrowLeft"] * 15, "?repo=a&from=2026-11-18"),
], ids=["two", "there-and-back", "two-and-one-back", "one-back-and-on", "across-a-window"])
def test_days_pressed_while_the_next_window_is_read_are_all_counted(keys, want):
    got = _run("""server.wait = 1000; for (const k of %s) { fire(D.activeElement, 'keydown', {key: k}); await advance(60); } await advance(6000); return at();""" % json.dumps(keys), at="#d=2026-12-16")
    assert got == want


@pytest.mark.parametrize("presses,want", [
    (["앞 두 주", "앞 두 주"], "?repo=a&from=2026-11-18"),
    (["앞 두 주", "앞 두 주", "앞 두 주", "앞 두 주", "앞 두 주"], "?repo=a&from=2026-11-04"),
    (["앞 두 주", "뒤 두 주"], "?repo=a"),
    (["앞 두 주", "앞 두 주", "뒤 두 주"], "?repo=a&from=2026-12-02"),
], ids=["two", "no-further-than-the-first", "there-and-back", "two-and-one-back"])
def test_windows_pressed_while_one_is_read_are_all_counted(presses, want):
    got = _run("""server.wait = 1000; for (const b of %s) await press(b, 60); await advance(6000); return [at(), note()];""" % json.dumps(presses, ensure_ascii=False))
    assert got == [want, ""]


def test_an_answer_for_a_step_no_longer_wanted_is_dropped():
    """읽는 동안 다른 이슈를 고르거나 하루를 벌리면 그것이 이긴다. 늦게 온 두 주는 그림을 갈지 않는다."""
    got = _run("""server.wait = 1000; await press('앞 두 주', 400); const said = note(); await tapAt(seat(125)); const quiet = note(); await advance(3000); const a = [at(), card()];
      GK.card.close(); await advance(900); await press('앞 두 주', 100); await tapAt([middleOf(4), 60]); await advance(3000); return [said, quiet, a, at()];""", "Object.assign(navigator, {connection: {saveData: true}});")
    assert got == ["앞 두 주를 읽는 중", "", ["?repo=a#i=125", 125], "?repo=a#d=2026-12-20"]


def test_an_answer_shared_with_the_reading_ahead_is_dropped_too():
    """미리 받던 것에 올라탄 받기는 끊기지 않고 끝까지 온다. 그래도 그사이 다른 것을 골랐으면 그림을 갈지 않고, 다음 걸음은 그 답을 쓴다."""
    got = _run("""await press('앞 두 주', 100); await tapAt(seat(125)); await advance(9000); const a = [at(), card()]; server.wait = 9000; await press('앞 두 주', 30); return [asked.filter(u => u.includes('12-02')).length, a, at()];""", "server.wait = 3000;")
    assert got == [1, ["?repo=a#i=125", 125], "?repo=a&from=2026-12-02"]


def test_the_old_picture_stays_and_the_line_comes_after_a_quarter_second():
    got = _run("""server.wait = 1000; const out = []; await press('앞 두 주', 200); out.push([note(), at(), names.length > 0]); await advance(100); out.push([note(), at()]); await advance(2000); out.push([note(), at()]);
      server.wait = 100; await press('앞 두 주', 0); const seen = []; for (let i = 0; i < 30; i++) { await advance(20); seen.push(note()); } out.push(seen.filter(Boolean)); return out;""",
               "Object.assign(navigator, {connection: {saveData: true}});")
    assert got == [["", "?repo=a", True], ["앞 두 주를 읽는 중", "?repo=a"], ["", "?repo=a&from=2026-12-02"], []]


@pytest.mark.parametrize("way,said", [("await press('앞 두 주')", "앞 두 주를 못 읽었다다시 읽기"), ("await key('ArrowLeft')", "앞 두 주를 못 읽었다다시 읽기")], ids=["window", "day"])
def test_a_failure_leaves_the_picture_and_the_address_and_can_be_tried_again(way, said):
    got = _run("""server.down = true; const was = [at(), mode()]; %s; const a = [note(), JSON.stringify([at(), mode()]) === JSON.stringify(was)]; server.down = false; await press('다시 읽기'); return [a, note(), at(), mode()];""" % way,
               "Object.assign(navigator, {connection: {saveData: true}});", at="#d=2026-12-16")
    assert got == [[said, True], "", "?repo=a&from=2026-12-02" + ("#d=2026-12-15" if "key" in way else ""), "day" if "key" in way else "whole"]


def test_trying_again_goes_as_far_as_was_pressed():
    """하루를 열여섯 번 넘기다 둘째 두 주에서 못 읽었다. 다시 읽으면 처음부터 센 열여섯 걸음을 간다 — 앞에서 센 만큼 모자라지 않는다."""
    got = _run("""const go = n => { for (let i = 0; i < n; i++) fire(D.activeElement, 'keydown', {key: 'ArrowLeft'}); }; clock += 61000; server.wait = 100; go(1); await advance(20); go(15); await advance(100); server.down = true; await advance(900); const a = [at(), note()];
      server.down = false; await press('다시 읽기', 2000); return [a, at()];""", "Object.assign(navigator, {connection: {saveData: true}});", at="#d=2026-12-16")
    assert got == [["?repo=a#d=2026-12-16", "앞 두 주를 못 읽었다다시 읽기"], "?repo=a&from=2026-11-18"]


def test_the_neighbour_is_read_ahead_once_and_the_step_asks_nothing_more():
    got = _run("""const ahead = [...asked]; await advance(5000); const still = asked.length; server.wait = 5000; await press('앞 두 주', 30); return [ahead, still, at()];""")
    assert got == [["&from=2026-12-02"], 1, "?repo=a&from=2026-12-02"]


def test_moving_draws_the_new_window_whole():
    got = _run("""S.jump([300, 300, 4]); await advance(900); await press('앞 두 주'); return [S.cam.k, at(), hash()];""")
    assert got == [1, "?repo=a&from=2026-12-02", ""]


# ── 찾기와 나온 곳으로 옮기기 ───────────────────────────────────────

@pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "phone"])
def test_a_found_issue_of_another_window_is_chosen_there_and_seen(pre):
    got = _run("""const depth = H.es.length; root.all('button').find(b => b.attrs['data-pact'] === 'rv-find').click(); await advance(300); const input = D.documentElement.all('input')[0]; const real = fetch; set('fetch', (url, o) => String(url).includes('find=') ? Promise.resolve({ok: true, json: async () => ({ok: true, hits: [[90, '두 주 앞의 이슈', 'done']]})}) : real(url, o));
      input.value = '90'; fire(input, 'input'); await advance(600); fire(input, 'keydown', {key: 'Enter'}); await advance(1500); const [x, y] = chosenSeat();
      return [at(), card(), asked.includes('&with=90'), S.cam.k > 1, x > 0 && x < size.width && y > 0 && y < size.height, hash().includes('c='), H.es.length - depth - (phone ? 1 : 0)];""", pre)
    assert got == ["?repo=a&from=2026-12-02#i=90", 90, True, True, True, True, 0]


def test_the_card_goes_to_the_window_of_the_issue_it_came_from():
    got = _run("root.all('.gk-pick')[0].click(); await advance(1500); return [at(), card(), root.all('.gk-card').length];", at="#d=2026-12-22&i=129")
    assert got == ["?repo=a&from=2026-12-02#i=90", 90, 1]


def test_an_origin_that_is_not_counted_turns_into_plain_text():
    """93 이 나온 70 은 세지 않는 창이라 서버가 404 를 준다. 그림과 카드는 그대로이고 다시 눌리지 않는다."""
    got = _run("""const ways = root.all('.gk-pick').length; root.all('.gk-pick')[0].click(); await advance(1500); return [ways, note(), at(), card(), root.all('.gk-pick').length, root.all('.gk-rows')[0].textContent.includes('#70 세지 않는 창')];""",
               "server.now = () => answerOf(issues); answer = W1;", at="#i=93", search="&from=2026-12-02")
    assert got == [1, "#70 이슈는 최근 2주에서 세지 않는다", "?repo=a&from=2026-12-02#i=93", 93, 0, True]


# ── 주소와 뒤로 ─────────────────────────────────────────────────────

_PAST = "server.now = () => answerOf(issues); answer = W1;"


def test_a_past_window_comes_back_from_its_address_as_it_was():
    got = _run("return [loc.search + loc.hash, mode(), card(), [S.cam.x, S.cam.y, S.cam.k]];", _PAST, at="#i=92&d=2026-12-15&c=300,200,3", search="&from=2026-12-02")
    assert got == ["?repo=a&from=2026-12-02#i=92&d=2026-12-15&c=300,200,3", "day", 92, [300, 200, 3]]


def test_an_address_that_names_no_past_window_loses_its_from():
    assert _run("return [at(), H.es.length];", at="#i=90&d=2026-12-18", search="&from=2026-13-99&wdstage=1") == ["?repo=a&wdstage=1#d=2026-12-18", 2]


def test_an_address_typed_by_hand_is_followed():
    """같은 쪽에서 `#` 만 고친 것도, 뒤로 가서 다른 두 주의 칸에 선 것도 그 칸의 말대로 그린다."""
    got = _run("""const type = async h => { history.pushState(null, '', loc.pathname + loc.search + h); fire(W, 'popstate', {state: null}); fire(W, 'hashchange'); await advance(1500); };
      await type('#i=121&d=2026-12-20'); const a = [at(), mode(), card()]; await type('#open=1'); const b = [at(), mode(), card()]; await press('앞 두 주'); const c = at();
      await back(); const d = [at(), mode(), card()]; return [a, b, c, d];""")
    assert got[0] == ["?repo=a#i=121&d=2026-12-20", "day", 121]
    assert got[1:] == [["?repo=a#open=1", "list", -1], "?repo=a&from=2026-12-02#open=1", ["?repo=a#i=121&d=2026-12-20", "day", 121]]


def test_an_address_whose_window_cannot_be_read_goes_back_to_the_picture():
    got = _run("""server.down = true; history.pushState(null, '', loc.pathname + loc.search + '&from=2026-11-04#d=2026-11-05'); fire(W, 'popstate', {state: null}); await advance(900); const a = [at(), mode(), note()];
      server.down = false; await press('다시 읽기'); return [a, at(), mode()];""", at="#d=2026-12-20")
    assert got == [["?repo=a#d=2026-12-20", "day", "그 두 주를 못 읽었다다시 읽기"], "?repo=a&from=2026-11-04#d=2026-11-05", "day"]


def test_back_on_a_phone_takes_one_thing_off_at_a_time_after_moves():
    """날을 벌린 채 옆 두 주로 넘어가도 기록은 층 하나다: 카드, 하루, 그리고 이 화면."""
    got = _run("""await tapAt([200, S.h - 100]); await key('0'); await key('ArrowLeft'); for (let i = 0; i < 15; i++) await press('앞 날'); await key('j'); const out = [[at(), card()]];
      await back(); out.push([at(), card()]); await back(); out.push([at(), mode()]); out.push(urls()); await back(); out.push(full()); return out;""", PHONE)
    assert got == [["?repo=a&from=2026-12-02#d=2026-12-15&i=92", 92], ["?repo=a&from=2026-12-02#d=2026-12-15", -1], ["?repo=a&from=2026-12-02", "whole"],
                   ["/console/river?repo=a&from=2026-12-02"], "/before"]


def test_back_on_a_desktop_leaves_the_screen_after_many_moves_and_escape_closes_one():
    got = _run("""for (const b of ['앞 두 주', '앞 두 주', '뒤 두 주']) await press(b); await key('ArrowLeft'); await key('j'); const out = [[at(), card()]];
      await key('Escape'); out.push([at(), card()]); await key('Escape'); out.push([at(), mode()]); await key('ArrowLeft'); await back(); out.push(full()); return out;""")
    assert got == [["?repo=a&from=2026-12-02#d=2026-12-15&i=92", 92], ["?repo=a&from=2026-12-02#d=2026-12-15", -1], ["?repo=a&from=2026-12-02", "whole"], "/before"]


# ── 다시 볼 때 ──────────────────────────────────────────────────────

_NEW = "const more = answerOf([...issues, N(130, 30, 3, OPEN)], {at: '2026-12-30T05:00:00'});"


def test_an_answer_older_than_thirty_seconds_is_asked_again_only_when_the_screen_is_seen_again():
    got = _run(_NEW + """server.now = () => more; const n = () => asked.filter(u => !u).length, open = () => root.all('.rv-open')[0].textContent; const a = [n(), open()];
      await advance(60000); const b = [n(), open()]; clock -= 0; D.hidden = true; await comeAgain(1000); const c = n(); D.hidden = false; await comeAgain(0); const d = [n(), open()];
      await comeAgain(20000); const e = n(); await comeAgain(11000); return [a, b, c, d, e, n()];""")
    assert got == [[0, "안 끝난 6개"], [0, "안 끝난 6개"], 0, [1, "안 끝난 7개"], 1, 2]


def test_the_same_answer_again_redraws_nothing():
    got = _run("""let drawn = 0; server.now = () => ({...answerOf(issues), at: '2026-12-30T05:00:00'}); const row = root.all('.rv-rows')[0].children[1]; await comeAgain(31000); return [asked.filter(u => !u).length, row === root.all('.rv-rows')[0].children[1]];""")
    assert got == [1, True]


@pytest.mark.parametrize("at", ["#d=2026-12-20&i=121&c=300,250,2.5", "#open=1&i=124", "#c=400,300,3"])
def test_a_changed_answer_keeps_the_camera_the_choice_and_what_is_open(at):
    got = _run(_NEW + """const now = () => [S.cam.x, S.cam.y, S.cam.k, mode(), card(), hash()], was = now(); server.now = () => more; await comeAgain(31000); return [was, now(), root.all('.rv-open')[0].textContent];""", at=at)
    assert got[0] == got[1] and got[2] == "안 끝난 7개"


def test_the_picture_waits_for_the_finger():
    got = _run(_NEW + """server.now = () => more; const open = () => root.all('.rv-open')[0].textContent; fire(S.host, 'pointerdown', pt(200, 300)); await comeAgain(31000, 2000); const a = open();
      fire(S.host, 'pointerup', pt(200, 300)); fire(W, 'pointerup', pt(200, 300)); await advance(1500); return [a, open()];""", PHONE)
    assert got == ["안 끝난 6개", "안 끝난 7개"]


def test_a_chosen_issue_that_got_a_team_number_stays_chosen():
    """팀으로 올리면 번호만 바뀌고 난 때는 물려받는다. 고른 카드도 주소도 새 번호로 간다."""
    got = _run("""const cam = () => [S.cam.x, S.cam.y, S.cam.k], was = cam(); server.now = () => answerOf(issues.map(n => n.id === 121 ? {...n, id: 20121, t: '다듬은 제목'} : n)); await comeAgain(31000);
      return [card(), at(), was.join() === cam().join(), root.all('.gk-card').length];""", at="#i=121&d=2026-12-20")
    assert got == [20121, "?repo=a#i=20121&d=2026-12-20", True, 1]


def test_a_chosen_issue_that_is_gone_closes_its_card():
    got = _run("server.now = () => answerOf(issues.filter(n => n.id !== 121)); await comeAgain(31000); return [card(), at(), mode()];", at="#d=2026-12-20&i=121")
    assert got == [-1, "?repo=a#d=2026-12-20", "day"]


# 손 — 묵은 답이 왔을 때 무엇을 누르고 있었나
_HAND = _NEW + """server.now = () => more; const open = () => root.all('.rv-open')[0].textContent, row = () => root.all('.rv-rows')[0].all('button')[1];
  const way = () => root.all('.gk-go')[0], finger = (on, type) => fire(on, type, {changedTouches: [{identifier: 7}]});"""


@pytest.mark.parametrize("at,held", [("#open=1", "row()"), ("#d=2026-12-20&i=121", "way()")], ids=["list", "card"])
def test_the_picture_waits_for_a_pressed_mouse_on_the_list_or_the_card(at, held):
    got = _run(_HAND + f"""const on = {held}; fire(on, 'pointerdown', pt(900, 300)); await comeAgain(31000, 2000); const a = [open(), on.isConnected];
      fire(W, 'pointerup', pt(900, 300)); await advance(1500); return [a, open()];""", at=at)
    assert got == [["안 끝난 6개", True], "안 끝난 7개"]


@pytest.mark.parametrize("at,held", [("#open=1", "row()"), ("#d=2026-12-20&i=121", "way()")], ids=["list", "card"])
def test_the_picture_waits_for_a_finger_that_is_scrolling_the_list_or_the_card(at, held):
    """굴리기 시작하면 브라우저는 pointercancel 을 보내지만 손가락은 아직 닿아 있다. 뗀 바로 뒤에도 잠깐은 기다린다 — 뒤따르는 누름이 있다."""
    got = _run(_HAND + f"""const on = {held}; fire(on, 'pointerdown', pt(200, 500)); finger(on, 'touchstart'); fire(on, 'pointercancel', pt(200, 500)); fire(W, 'pointercancel', pt(200, 500));
      await comeAgain(31000, 2000); const a = open(); finger(on, 'touchend'); await advance(300); const b = [open(), on.isConnected]; await advance(1500); return [a, b, open()];""", PHONE, at=at)
    assert got == ["안 끝난 6개", ["안 끝난 6개", True], "안 끝난 7개"]


def test_a_finger_the_system_took_away_does_not_hold_the_picture():
    got = _run(_HAND + """const on = row(); finger(on, 'touchstart'); await comeAgain(31000, 2000); const a = open(); finger(on, 'touchcancel'); await advance(1500); return [a, open()];""", PHONE, at="#open=1")
    assert got == ["안 끝난 6개", "안 끝난 7개"]


@pytest.mark.parametrize("at,scroller", [("#open=1", "root.all('.rv-rows')[0]"), ("#d=2026-12-20&i=121", "root.all('.gk-card')[0]")], ids=["list", "card"])
def test_the_picture_waits_until_the_list_or_the_card_has_stopped_scrolling(at, scroller):
    got = _run(_HAND + f"""const roll = {scroller}; server.wait = 100; await comeAgain(31000, 0); for (let i = 0; i < 8; i++) {{ fire(roll, 'scroll'); await advance(250); }}
      const a = open(); await advance(150); const b = open(); await advance(700); return [a, b, open()];""", at=at)
    assert got == ["안 끝난 6개", "안 끝난 6개", "안 끝난 7개"]


@pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "phone"])
@pytest.mark.parametrize("held", ["root.all('.gk-go')[0]", "root.all('.gk-card')[0].all('button')[0]", "root.all('.gk-also')[0].all('a')[0]"], ids=["open", "close", "around"])
def test_the_card_keeps_its_scroll_and_focus_over_a_new_answer(held, pre):
    got = _run(_HAND + f"""const box = root.all('.gk-card')[0], on = {held}, name = e => [e.tag, e.getAttribute('class'), e.textContent].join(); on.focus(); box.scrollTop = 80; await comeAgain(31000, 2000);
      return [open(), on.isConnected, box.scrollTop, D.activeElement.isConnected, name(D.activeElement) === name(on)];""", pre, at="#d=2026-12-20&i=121")
    assert got == ["안 끝난 7개", False, 80, True, True]


def test_the_focus_in_the_card_follows_an_issue_that_got_a_team_number():
    got = _run("""const box = root.all('.gk-card')[0]; root.all('.gk-go')[0].focus(); box.scrollTop = 60; server.now = () => answerOf(issues.map(n => n.id === 121 ? {...n, id: 20121} : n)); await comeAgain(31000);
      return [card(), D.activeElement.attrs.href, box.scrollTop];""", at="#d=2026-12-20&i=121")
    assert got == [20121, "/console/issues/20121", 60]


def test_the_focus_stays_on_the_button_of_an_empty_window_over_a_new_answer():
    got = _run("""const b = () => root.all('.rv-none')[0].all('button')[0], was = b(); was.focus(); server.now = () => ({...answerOf([]), scope: '지어낸 저장소'}); await comeAgain(31000);
      return [was.isConnected, D.activeElement === b()];""", "answer = answerOf([]);")
    assert got == [False, True]


def test_the_list_keeps_its_seat_its_focus_and_the_line_over_a_new_answer():
    got = _run(_HAND + """clock += 61000; server.down = true; await press('앞 두 주'); server.down = false; const rows = root.all('.rv-rows')[0], was = row(), no = was.attrs['data-no']; was.focus(); rows.scrollTop = 120;
      await comeAgain(31000, 2000); const a = [open(), rows.scrollTop, D.activeElement === row(), D.activeElement.attrs['data-no'] === no, note()];
      await press('다시 읽기'); return [a, at()];""", at="#open=1")
    assert got == [["안 끝난 7개", 120, True, True, "앞 두 주를 못 읽었다다시 읽기"], "?repo=a&from=2026-12-02#open=1"]


def test_the_line_is_still_the_last_thing_said_over_a_new_answer():
    """카드를 다시 채우며 카드의 글이 읽힌다. 서 있던 한 줄은 그 뒤에 다시 말한다."""
    got = _run(_HAND + """await tapAt(seat(124)); clock += 61000; server.down = true; await press('앞 두 주'); server.down = false; await comeAgain(31000, 2000);
      return [card(), open(), root.all('.gk-live')[0].textContent];""")
    assert got == [124, "안 끝난 7개", "앞 두 주를 못 읽었다"]


# 묵은 답 갈기가 기다리거나 버리는 때
def test_a_check_that_answers_after_a_move_is_dropped():
    got = _run(_HAND + """server.wait = 2000; await comeAgain(31000, 100); server.wait = 0; await press('앞 두 주'); await advance(3000); return [at(), root.all('.gk-cap')[0].textContent.includes('안 끝난'), open()];""")
    assert got == ["?repo=a&from=2026-12-02", False, "안 끝난 1개"]


def test_no_check_is_sent_while_another_window_is_being_read():
    got = _run("""const n = () => asked.filter(u => !u).length; clock += 61000; server.wait = 3000; await press('앞 두 주', 100); const was = n(); await comeAgain(0, 100); return [note() !== '', n() - was];""")
    assert got == [False, 0]


def test_a_new_answer_waits_until_the_camera_has_come_to_rest():
    got = _run(_HAND + """server.wait = 100; await comeAgain(31000, 0); await advance(60); S.fly({x: 300, y: 300, k: 3}); await advance(80); const a = [S.isMoving(), open()];
      await advance(1500); return [a, open(), +S.cam.k.toFixed(2)];""")
    assert got == [[True, "안 끝난 6개"], "안 끝난 7개", 3]


def test_a_new_answer_waits_for_the_picture_to_be_stood_for_the_new_size():
    """무대는 새 크기를 알았고 화면은 아직 다시 세우지 않은 틈이다(둘이 따로 크기를 듣는다)."""
    pre = "const sized = []; set('ResizeObserver', class { constructor(f) { sized.push(f); } observe() {} disconnect() {} });"
    got = _run(_HAND + """size = {...size, height: size.height - 40}; sized[0](); await comeAgain(31000, 2000); const a = open(); sized[1](); await advance(1500); return [a, open()];""", pre)
    assert got == ["안 끝난 6개", "안 끝난 7개"]


def test_a_chosen_issue_is_not_taken_for_one_that_was_there_already():
    """난 때가 같은 이슈가 전부터 있으면 그것은 새 번호가 아니다."""
    twin = "issues.find(n => n.id === 120).b = issues.find(n => n.id === 121).b;"
    got = _run("""server.now = () => answerOf(issues.map(n => n.id === 121 ? {...n, id: 20121, t: '다듬은 제목'} : n)); await comeAgain(31000); return [card(), at()];""", twin, at="#d=2026-12-20&i=121")
    assert got == [20121, "?repo=a#d=2026-12-20&i=20121"]


@pytest.mark.parametrize("titles,want", [("n.t", 20121), ("'같은 제목'", -1), ("'다듬은 ' + n.id", -1)], ids=["by title", "same titles", "both retitled"])
def test_two_issues_born_in_the_same_second_are_told_apart_by_title_or_not_at_all(titles, want):
    twin = "issues.find(n => n.id === 120).b = issues.find(n => n.id === 121).b;" + ("issues.find(n => n.id === 120).t = issues.find(n => n.id === 121).t = '같은 제목';" if titles == "'같은 제목'" else "")
    got = _run(f"""server.now = () => answerOf(issues.map(n => n.id === 120 || n.id === 121 ? {{...n, id: n.id + 20000, t: {titles}}} : n)); await comeAgain(31000); return [card(), at()];""", twin, at="#d=2026-12-20&i=121")
    assert got == [want, "?repo=a#d=2026-12-20" + (f"&i={want}" if want > 0 else "")]


def test_a_page_shown_again_from_the_back_cache_asks_again():
    got = _run("""const n = () => asked.filter(u => !u).length; clock += 31000; fire(W, 'pageshow'); await advance(900); return n();""")
    assert got == 1


def test_an_address_typed_while_a_window_is_read_wins():
    got = _run("""clock += 61000; server.wait = 2000; await press('앞 두 주', 100); history.pushState(null, '', loc.pathname + loc.search + '#d=2026-12-20'); fire(W, 'popstate', {state: null}); fire(W, 'hashchange');
      await advance(3000); return [at(), mode(), note()];""")
    assert got == ["?repo=a#d=2026-12-20", "day", ""]


# 손으로 친 두 주를 읽다가 다른 것을 누르면 주소는 선 그림의 것이다
_TYPED = """const type = async () => { server.wait = 2000; history.pushState(null, '', loc.pathname + loc.search + '&from=2026-11-04#d=2026-11-05'); fire(W, 'popstate', {state: null}); await advance(100); };"""


@pytest.mark.parametrize("act,want", [
    ("await tapAt(seat(125))", ["?repo=a#i=125", "whole"]),
    ("await key('ArrowRight')", ["?repo=a#d=2026-12-16", "day"]),
    ("clock += 61000; await press('앞 두 주', 0); server.down = true; await advance(3000)", ["?repo=a", "whole"]),
], ids=["dot", "day", "another move that fails"])
def test_a_typed_window_given_up_leaves_the_address_of_the_picture(act, want):
    got = _run(_TYPED + f"""await type(); {act}; await advance(3000); return [at(), mode()];""")
    assert got == want


# 세지 않는 이슈의 한 줄
_UNCOUNTED = """await press('앞 두 주'); await key('ArrowLeft'); for (let i = 0; i < 20 && card() !== 93; i++) await key('j'); root.all('.gk-pick')[0].click(); await advance(900);"""


def test_the_line_about_an_uncounted_issue_goes_with_the_card_and_is_the_last_thing_said():
    got = _run(_UNCOUNTED + """const a = [card(), note(), root.all('.gk-live')[0].textContent]; GK.card.close(); await advance(900); return [a, note()];""")
    said = "#70 이슈는 최근 2주에서 세지 않는다"
    assert got == [[93, said, said], ""]


def test_the_line_about_an_uncounted_issue_names_the_chosen_repo():
    """저장소를 골라 보면 다른 저장소의 이슈도 404 다 — 「전체」에서는 세는 이슈를 최근 2주가 안 센다고 말하지 않게 이름을 넣는다."""
    got = _run(_UNCOUNTED + "return note();", "answer.scope = '정원'; W1.scope = '정원';")
    assert got == "#70 이슈는 정원의 최근 2주에서 세지 않는다"


def test_closing_the_card_keeps_the_line_that_has_a_button():
    got = _run("""const close = async () => { const was = card(); GK.card.close(); await advance(900); return [was, note()]; };
      await tapAt(seat(124)); clock += 61000; server.down = true; await press('앞 두 주'); const a = await close(); server.down = false;
      await tapAt(seat(124)); server.wait = 5000; await press('앞 두 주', 500); return [a, await close()];""")
    assert got == [[124, "앞 두 주를 못 읽었다다시 읽기"], [124, "앞 두 주를 읽는 중"]]


def test_a_404_for_two_weeks_is_a_failed_read_not_an_uncounted_issue():
    got = _run("""clock += 61000; server.gone = true; await press('앞 두 주'); return [at(), note()];""")
    assert got == ["?repo=a", "앞 두 주를 못 읽었다다시 읽기"]


# ── 빈 두 주와 못 읽은 첫 답 ────────────────────────────────────────

@pytest.mark.parametrize("pre", ["", PHONE], ids=["desk", "phone"])
def test_an_empty_window_is_a_window_like_any_other(pre):
    got = _run("""const depth = H.es.length, out = []; await press('앞 두 주 보기'); out.push([at(), mode()]); await press('앞 두 주'); out.push([at(), mode()]);
      await key('ArrowLeft'); out.push(at()); await key('ArrowRight'); out.push([at(), mode()]); await key('ArrowRight'); out.push(at()); return [out, H.es.length - depth];""", pre + "answer = answerOf([]);")
    assert got == [[["?repo=a&from=2026-12-02", "whole"], ["?repo=a&from=2026-11-18", "none"], "?repo=a&from=2026-11-04#d=2026-11-17", ["?repo=a&from=2026-11-18", "none"], "?repo=a&from=2026-12-02#d=2026-12-02"],
                   1 if pre else 0]


def test_the_first_answer_is_asked_for_again_without_loading_the_page():
    got = _run("""server.now = () => answerOf(issues); server.down = true; const none = root.all('.rv-none')[0], shown = () => [none.hidden ? '' : none.textContent, note(), root.all('.gk-tools')[0].hidden];
      const a = shown(); await press('다시 읽기'); const b = shown(); server.down = false; server.wait = 1000; await press('다시 읽기', 500); const c = shown(); await advance(2000); return [a, b, c, shown(), at(), mode()];""", "answer = null;", at="#d=2026-12-18")
    failed = ["최근 2주를 못 읽었다다시 읽기", "", True]
    assert got == [failed, failed, ["", "최근 2주를 읽는 중", True], ["", "", False], "?repo=a#d=2026-12-18", "day"]


def test_two_rows_of_buttons_on_a_narrow_phone_push_the_picture_up():
    """지난 두 주의 「최근 2주로」가 한 줄에 안 들면 두 줄이다. 그림의 끝이 그만큼 올라간다. 하루를 벌리면 한 줄로 돌아온다."""
    got = _run("""const foot = () => Math.round(S.h - plan.pos(0)), one = foot(); rowHigh = 96; await press('앞 두 주'); const two = foot(); await key('ArrowLeft'); const open = [mode(), foot()]; await key('0'); return [one, two, open, foot()];""", PHONE)
    assert got == [64, 116, ["day", 64], 116]


def test_a_cut_window_says_how_many_were_drawn():
    got = _run("const cap = () => root.all('.gk-cap')[0].textContent, a = cap(); await press('앞 두 주'); return [a.includes('이슈가 많아 5개만 그렸다'), cap().includes('이슈가 많아 5개만 그렸다')];", "W1.cut = 3;")
    assert got == [False, True]


def test_the_picture_never_gets_lower_than_a_hand_can_use():
    got = _run("set('innerHeight', 100); W.innerHeight = 100; fire(W, 'resize'); await advance(900); return root.style.height;")
    assert got == "160px"


# ── 좁은 창의 단추 줄 ───────────────────────────────────────────────

def _beside(width):
    """마우스로 보는 폭 `width` 의 창. 단추 줄은 350 이고 카드가 서면 320 만큼 왼쪽으로 온다. 첫 줄은 372, 벌린 날의 머리는 230 이다."""
    return f"""size = {{width: {width}, height: 800}};
      const row = e => size.width - 362 - (W.GK.card.k >= 0 && !e.parent.hasAttribute('data-bare') ? 320 : 0);
      for (const [name, of] of [['offsetLeft', {{'gk-tools': row, 'gk-cap': () => 16, 'rv-day': () => 16}}], ['offsetWidth', {{'gk-cap': () => 372, 'rv-day': () => 230}}],
          ['offsetTop', {{'gk-tools': () => 8, 'gk-cap': () => 14, 'rv-day': () => 12}}], ['offsetHeight', {{'gk-tools': () => 32}}]]) {{
        const was = Object.getOwnPropertyDescriptor(Element0.prototype, name);
        Object.defineProperty(Element0.prototype, name, {{configurable: true, get() {{ const own = Object.keys(of).find(c => this.cls.has(c)); return own ? of[own](this) : was ? was.get.call(this) : 0; }}}});
      }}"""


_TOPS = "const tops = () => [root.all('.gk-cap')[0].style.top || '', root.all('.rv-day')[0].style.top || '', plan.margin.far];"


def test_the_first_line_steps_below_the_buttons_and_the_picture_makes_room():
    """조수 창을 옆에 열면 그림 자리가 560 까지 좁아진다. 단추 줄에 닿은 첫 줄이 그 밑에 서고, 그림은 내려선 만큼 더 내려 선다."""
    wide, narrow = (_run(_TOPS + "return tops();", _beside(w)) for w in (1000, 640))
    assert wide == ["", "", 14]
    assert narrow == ["48px", "", 48]


def test_the_header_of_the_opened_day_steps_below_the_buttons_too():
    wide, narrow = (_run(_TOPS + "return tops().slice(1);", _beside(w), "#d=2026-12-18") for w in (1000, 600))
    assert wide == ["", 44]
    assert narrow == ["48px", 80]


def test_a_card_that_pushes_the_buttons_over_the_day_moves_only_the_header():
    """카드가 서면 단추 줄이 왼쪽으로 와서 벌린 날의 머리에 닿는다. 머리만 비켜 서고 그림은 그대로다. 카드가 닫히면 제자리다."""
    got = _run(_TOPS + """const out = [tops()]; await tapAt(seat(100)); out.push([card(), ...tops()]); GK.card.close(); await advance(900); out.push(tops()); return out.map(t => t.slice(-3));""",
               _beside(800), "#d=2026-12-18")
    assert got == [["", "", 44], ["", "48px", 44], ["", "", 44]]


def test_a_window_that_changes_under_a_card_stands_the_same_picture():
    """카드를 띄운 채 창이 바뀌어도, 그림의 위 여백은 카드가 없을 때의 단추 줄로 정한다."""
    got = _run(_TOPS + "await tapAt(seat(100)); size = {width: 860, height: 800}; fire(W, 'resize'); await advance(900); return [card(), plan.margin.far];", _beside(900))
    assert got == [100, 14]
