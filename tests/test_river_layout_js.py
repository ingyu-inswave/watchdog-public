"""web/river_layout.js(이슈 #20806) — 「최근 2주」 그림의 셈. 진짜 파일을 node 로 돌리고 글 폭은 고정 폭으로 잰다(한글 0.92, 그 밖 0.55 배).

지키는 것: 그날의 점은 그날 칸 안에, 제 쪽 물에 선다. 이름은 안 끝난 점을 덮지 않고 서로 겹치지 않는다. 물의 넓이는 이슈 수에 비례한다.
날의 수와 첫 줄은 서버가 센 값을 말한다.
이슈는 모두 지어낸 것이다. 그림의 모습은 여기서 재지 않는다(브라우저 몫). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_TOOLS = r"""
const RL = globalThis.RiverLayout, HUB = 9000;
const measure = (s, size) => [...s].reduce((w, c) => w + size * (c > '\u1100' ? .92 : .55), 0);
const text = RL.text(measure);
const two = v => String(v).padStart(2, '0');
/* 두 주를 짓는다. add({day, hour, up, talk, s, n, t, hub}) → 번호. up 은 번호나 [그림 밖의 번호, 제목] 이다 */
function world({first = '2026-03-02', length = 14, now = false, at = 17} = {}) {
  const [y, m, d] = first.split('-').map(Number), dates = Array.from({length}, (_, i) => new Date(y, m - 1, d + i));
  const names = dates.map(q => `${q.getFullYear()}-${two(q.getMonth() + 1)}-${two(q.getDate())}`), nodes = [];
  /* room 을 안 주면 그림 안의 부모에게서 물려받고, 그 밖의 조수 쪽은 HUB 다 */
  const add = ({day = 0, hour = 9, up = null, talk = 0, s = 'done', n = 2, t, hub = 0, room} = {}) => {
    const id = 100 + nodes.length, minutes = Math.round(hour * 60), parent = Array.isArray(up) ? up : up && [up, up >= HUB ? '[조수] 묻고 답하는 창' : nodes.find(q => q.id === up).t];
    const from = talk ? room ?? (up >= HUB ? up : nodes.find(q => q.id === up)?.room ?? HUB) : null;
    nodes.push({id, t: t || `목록 ${id} 화면이 늦게 뜨는 까닭 찾기`, s, b: `${names[day]}T${two(minutes / 60 | 0)}:${two(minutes % 60)}:00`, n, hub, up: parent, side: talk, room: from, day});
    return id;
  };
  const answer = (more = {}) => {
    const count = (i, f) => nodes.filter(q => q.day === i && f(q)).length;
    const rooms = [...new Set(nodes.map(q => q.room).filter(Boolean))].sort((a, b) => a - b);
    const windows = rooms.map(id => ({id, t: '[조수] 묻고 답하는 창', s: 'open', b: '2026-01-05T09:00:00', n: 50, hub: 1, up: null, side: 1, room: null}));
    return {ok: true, at: `${names[length - 1]}T${two(at)}:00:00`, now, scope: '', big: 12, cut: 0, main: rooms[0] ?? null, rooms,
      days: names.map((name, i) => [name, count(i, q => q.side), count(i, q => !q.side), count(i, q => q.s !== 'done')]),
      nodes: [...nodes, ...windows], ...more};
  };
  return {add, answer, nodes};
}
/* 되풀이해도 같은 난수 */
const dice = seed => () => (seed = seed * 16807 % 2147483647) / 2147483647;
/* 이슈 count 개를 흩는다. 둘에 하나는 앞의 이슈에서 이어지고, share 만큼은 조수에게서 난다 */
function crowd(count, {share = .4, open = .12, seed = 7, ...rest} = {}) {
  const w = world(rest), roll = dice(seed), length = rest.length || 14, born = Array.from({length: count}, () => roll() * length).sort((a, b) => a - b), made = [];
  for (const t of born) {
    const from = made.length && roll() < .5 ? made[Math.floor(Math.max(0, made.length - 40 * roll()))] || null : null, talk = from ? from.talk : +(roll() < share);
    const s = roll() < open ? (roll() < .5 ? 'doing' : 'open') : 'done', n = Math.floor(roll() * roll() * 14);
    const q = {day: Math.floor(t), hour: 5 + (t % 1) * 18, talk, up: from ? from.id : talk ? HUB : null, s, n};
    made.push({...q, id: w.add(q)});
  }
  return w;
}
/* 오늘이 막 시작했고 0시에 이슈 하나가 났다 */
function midnight() {
  const w = crowd(200), last = world({length: 15, now: true, at: 0});
  last.nodes.push(...w.nodes);
  last.add({day: 14, hour: 0, s: 'open', n: 0});
  return last;
}
const SIZES = [[1280, 800, false], [768, 900, false], [390, 844, true], [360, 640, true], [844, 390, true]];
const paneOf = (plan, k = 1, cx = plan.w / 2, cy = plan.h / 2) => ({w: plan.w, h: plan.h, k, ox: plan.w / 2 - cx * k, oy: plan.h / 2 - cy * k, insets: {l: 0, t: 0, r: 0, b: 0},
  top: plan.standing && plan.day >= 0 ? 66 : 4, foot: plan.standing ? 64 : 0});
const build = (answer, [w, h, touch], opt) => { const model = RL.model(answer), plan = RL.layout(model, {w, h, touch}, opt); return {model, plan}; };
const along = (plan, [x, y]) => plan.standing ? y : x, across = (plan, [x, y]) => plan.standing ? x : y;
/* 벌린 날 없음, 하루하루, 목록 */
const everyView = (model, f) => SIZES.flatMap(([w, h, touch]) => [{}, {list: true}, ...model.days.map(d => ({day: d.i}))].flatMap(opt =>
  f(RL.layout(model, {w, h, touch}, opt)).map(q => `${w}x${h} ${JSON.stringify(opt)} ${q}`)));
/* 그림의 흠 — 칸을 벗어난 점, 물의 반대쪽에 선 점, 숫자가 아닌 자리 */
function strays(model, plan) {
  const out = [];
  for (const id of model.ids) {
    const q = model.get(id), p = plan.at.get(id), edges = [plan.pos(q.day), plan.pos(Math.min(q.day + 1, model.end))], a = along(plan, p);
    if (!p.every(Number.isFinite)) out.push('자리 없음 ' + id);
    if (a < Math.min(...edges) - .01 || a > Math.max(...edges) + .01) out.push('날을 벗어남 ' + id);
    if (across(plan, p) < plan.mid !== q.talk) out.push('반대쪽 물 ' + id);
    if (across(plan, p) < 0 || across(plan, p) > (plan.standing ? plan.W : plan.H)) out.push('그림 밖 ' + id);
  }
  for (const l of [...plan.links, ...plan.water]) if (!l.pts.every(Number.isFinite)) out.push('꼴이 깨짐');
  return out;
}
/* 이름의 흠 — 안 끝난 점을 덮음, 서로 겹침, 화면 밖 */
function clashes(model, plan, pane, opt = {}) {
  const {names, sides} = RL.names(model, plan, pane, text, opt), boxes = [...names, ...sides], out = [];
  const meets = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => { if (meets(a, b)) out.push(`이름 겹침 ${a.id} ${b.id}`); }));
  for (const b of boxes) {
    if (b.x < 0 || b.y < 0 || b.x + b.w > pane.w || b.y + b.h > pane.h) out.push('화면 밖 ' + b.id);
    for (const id of model.main === null ? model.ids : [...model.ids, model.main]) {
      const [x, y] = plan.at.get(id), r = RL.radius(plan, id, pane.k), px = x * pane.k + pane.ox, py = y * pane.k + pane.oy;
      const away = Math.hypot(Math.max(b.x - px, 0, px - b.x - b.w), Math.max(b.y - py, 0, py - b.y - b.h));
      if ((id === model.main || model.get(id).open) && away < r && !(opt.lit && !opt.lit.has(id))) out.push(`안 끝난 점을 덮음 ${b.id} ${id}`);
    }
  }
  return out;
}
/* 닫힌 꼴의 넓이 */
function area(pts) {
  let sum = 0;
  for (let i = 0; i < pts.length; i += 2) {
    const j = (i + 2) % pts.length;
    sum += pts[i] * pts[j + 1] - pts[j] * pts[i + 1];
  }
  return Math.abs(sum) / 2;
}
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — river_layout.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([str(ui.RIVER_LAYOUT_JS), _TOOLS, "console.log(JSON.stringify((() => {" + body + "})() ?? null));"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 점과 물 ──────────────────────────────────────────────────────────

_WINDOWS = {
    "없음": "world()", "하나": "(() => { const w = world(); w.add({day: 5}); return w; })()",
    "684건": "crowd(684)", "조수만": "crowd(120, {share: 1})", "조수 없음": "crowd(120, {share: 0})",
    "하루에 85건": "(() => { const w = crowd(60); for (let i = 0; i < 85; i++) w.add({day: 6, hour: 10 + i % 8, n: i % 9, s: i % 7 ? 'done' : 'open'}); return w; })()",
    "67건짜리 갈래": "(() => { const w = crowd(60); let up = w.add({day: 3});"
                " for (let i = 1; i < 67; i++) { const id = w.add({day: 3 + (i / 12 | 0), hour: i % 24, up}); if (i % 5 === 0) up = id; } return w; })()",
    "자정을 막 넘긴 지금": "midnight()",
}


@pytest.mark.parametrize("name", _WINDOWS)
def test_points_stand_inside_their_own_day_and_side(name):
    """화면 다섯에서 전체, 목록, 날마다 벌린 그림을 모두 본다. 숫자가 아닌 자리도 여기서 잡힌다."""
    got = _run(f"const model = RL.model({_WINDOWS[name]}.answer()); return [model.ids.length, everyView(model, plan => strays(model, plan)).slice(0, 5)];")
    assert got[1] == []
    assert got[0] == {"없음": 0, "하나": 1, "684건": 684, "조수만": 120, "조수 없음": 120, "하루에 85건": 145, "67건짜리 갈래": 127, "자정을 막 넘긴 지금": 201}[name]


@pytest.mark.parametrize("name", _WINDOWS)
def test_names_never_cover_an_unfinished_point_or_each_other(name):
    """전체와 벌린 하루, 다가간 화면 넷(가운데와 귀퉁이)에서 잰다. 이슈가 하나도 없는 두 주만 이름이 없다."""
    got = _run(f"const model = RL.model({_WINDOWS[name]}.answer()); let names = 0;" + """
      const faults = everyView(model, plan => [[1], [2, plan.w * .3, plan.h * .3], [2, plan.w * .7, plan.h * .6], [3.5]].flatMap(view => {
        const pane = paneOf(plan, ...view); names += RL.names(model, plan, pane, text).names.length;
        return clashes(model, plan, pane).map(q => view.join() + ' ' + q); }));
      return [names, faults.slice(0, 5)];""")
    assert got[1] == []
    assert (got[0] > 0) == (name != "없음")


def test_names_of_the_two_waters_cover_no_unfinished_point():
    """점은 물 가장자리 밖으로 조금 나갈 수 있다 — 물의 두께만 보고 이름을 놓으면 그 점을 덮는 두 주."""
    got = _run("""
      const w = crowd(684, {seed: 231, share: .9, open: .12, length: 15, now: true, at: 15});
      const {model, plan} = build(w.answer(), SIZES[4]), pane = paneOf(plan);
      return [RL.names(model, plan, pane, text).sides.length, clashes(model, plan, pane)];""")
    assert got == [2, []]


def test_names_of_the_chosen_issue_belong_to_its_way():
    got = _run("""
      const model = RL.model(crowd(300).answer()), out = []; let names = 0;
      for (const size of SIZES) for (const id of model.ids.filter((_, i) => i % 9 === 0)) {
        const plan = RL.layout(model, {w: size[0], h: size[1], touch: size[2]}), trail = RL.trail(model, id), pane = paneOf(plan), put = RL.names(model, plan, pane, text, {chosen: id});
        names += put.names.length;
        if (put.sides.length || put.names.some(n => n.id === id || !trail.ids.has(n.id))) out.push('길 밖의 이름 ' + id);
        out.push(...clashes(model, plan, pane, {chosen: id, lit: trail.ids}));
      }
      return [names > 20, out.slice(0, 5)];""")
    assert got == [True, []]


def test_names_keep_clear_of_what_floats_on_the_picture():
    """단추를 이름이 선 자리에 얹으면 이름이 비킨다."""
    got = _run("""
      const w = crowd(200), {model, plan} = build(w.answer(), SIZES[2]), pane = paneOf(plan), first = RL.names(model, plan, pane, text);
      const on = [...first.names, ...first.sides].map(({x, y, w, h}) => ({x: x + 4, y: y + 2, w: Math.min(w, 40), h: 12}));
      const again = RL.names(model, plan, pane, text, {blocks: on});
      const hit = [...again.names, ...again.sides].filter(b => on.some(q => b.x < q.x + q.w && q.x < b.x + b.w && b.y < q.y + q.h && q.y < b.y + b.h));
      return [on.length > 2, hit.length];""")
    assert got == [True, 0]


def test_water_area_is_proportional_to_the_number_of_issues():
    """양쪽 물의 넓이의 비와, 이슈 하나가 차지하는 넓이가 수를 따른다. 큰 갈래의 띠도 제 이슈 수만큼이다."""
    got = _run("""
      return SIZES.map(size => {
        const w = crowd(400, {share: .3}); let up = w.add({day: 4}); for (let i = 0; i < 29; i++) w.add({day: 4 + i % 3, hour: i % 24, up});
        const {model, plan} = build(w.answer(), size), one = plan.water.map(s => area(s.pts));
        const per = [one[0] / model.nTalk, one[1] / model.nOut, ...plan.water.slice(2).map((s, i) => one[i + 2] / s.family.ids.length)];
        return [plan.water.length - 2 === model.big.length && model.big.length > 1, Math.max(...per) / Math.min(...per)];
      });""")
    assert all(named for named, _ in got)
    assert max(ratio for _, ratio in got) < 1.02


def test_a_lone_issue_does_not_fill_the_screen_and_an_empty_side_has_no_water():
    got = _run("""
      const w = world(); w.add({day: 5}); const {plan, model} = build(w.answer(), SIZES[0]);
      const span = pts => { const y = [...pts].filter((_, i) => i % 2); return Math.max(...y) - Math.min(...y); };
      return [span(plan.water[1].pts), area(plan.water[0].pts), plan.trunk.thin, RL.names(model, plan, paneOf(plan), text).sides.length];""")
    assert 30 < got[0] < 60
    assert got[1:] == [0, True, 0]


def test_points_of_an_opened_day_are_a_finger_apart_on_phones():
    """한때에 몰려 난 40건과 하루에 흩어진 85건. 마우스로 보는 화면은 22px 이면 된다."""
    got = _run("""
      const apart = ([x, y], [u, v]) => Math.hypot(x - u, y - v);
      const least = (plan, ids) => Math.min(...ids.flatMap((a, i) => ids.slice(i + 1).map(b => apart(plan.at.get(a), plan.at.get(b)))));
      return [[40, () => 12], [85, i => 8 + i % 14]].flatMap(([count, hour]) => {
        const w = crowd(150); for (let i = 0; i < count; i++) w.add({day: 6, hour: hour(i), n: i % 9, talk: i % 2, up: i % 2 ? HUB : null});
        const model = RL.model(w.answer());
        return [SIZES[2], SIZES[4], SIZES[0]].map(([w, h, touch]) => least(RL.layout(model, {w, h, touch}, {day: 6}), model.days[6].ids) - (touch ? 30 : 22)); });""")
    assert min(got) > -0.5


def test_today_keeps_half_a_day_of_room_after_midnight():
    got = _run("""
      const model = RL.model(midnight().answer());
      return SIZES.map(([w, h, touch]) => {
        const {pos} = RL.layout(model, {w, h, touch});
        return Math.abs(pos(model.end) - pos(14)) / Math.abs(pos(1) - pos(0)); });""")
    assert got == pytest.approx([.5] * 5)


def test_two_pictures_of_one_window_can_be_mixed():
    """하루를 벌릴 때 화면이 두 그림을 섞어 옮긴다 — 점, 물, 줄의 차례와 길이가 같아야 한다."""
    got = _run("""
      const model = RL.model(crowd(200).answer()), shape = p => JSON.stringify([[...p.at.keys()], p.water.map(s => s.pts.length), p.links.map(l => [l.id, l.pts.length])]);
      return SIZES.map(([w, h, touch]) => new Set([{}, {day: 0}, {day: 9}, {list: true}].map(o => shape(RL.layout(model, {w, h, touch}, o)))).size);""")
    assert got == [1] * 5


def test_same_input_same_output_whatever_the_order_of_the_nodes():
    got = _run("""
      const answer = crowd(250).answer(), turned = {...answer, nodes: [...answer.nodes].reverse()};
      const all = a => SIZES.map(size => { const {model, plan} = build(a, size, {day: 4});
        return JSON.stringify([[...plan.at].sort((p, q) => p[0] - q[0]), RL.names(model, plan, paneOf(plan), text), model.sentence, model.opens]); }).join();
      return [all(answer) === all(answer), all(answer) === all(turned)];""")
    assert got == [True, True]


# ── 갈래와 길 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("sizes, named", [
    ([13, 12, 11, 6], [13, 12]),
    ([11, 9, 7, 6, 5, 3], [11, 9, 7]),          # 열둘 이상이 없으면 다섯 이상 가운데 셋까지
    ([5, 4], [5]),
    ([4, 4, 2], []),
    ([20, 19, 18, 17, 16, 15, 14, 13], [20, 19, 18, 17, 16, 15, 14]),
])
def test_big_families_and_the_fallback(sizes, named):
    got = _run(f"const w = world(); for (const size of {sizes})" + """ { const up = w.add({day: 2}); for (let i = 1; i < size; i++) w.add({day: 3, hour: i, up}); }
      const {model, plan} = build(w.answer(), SIZES[0]); return [model.big.map(f => f.ids.length), plan.water.length - 2, model.families.filter(f => f.big).length];""")
    assert got == [named, len(named), len(named)]


def test_what_joins_a_family_and_where_the_first_issue_came_from():
    """그림 안의 이슈에서 나면 이어지고, 큰 창에서 나면 새 갈래다. 그림 밖에서 온 갈래만 점선이 처음 쪽 끝에 닿는다."""
    got = _run("""
      const w = world(), a = w.add({day: 1, up: [40, '지난달에 난 이슈']}), b = w.add({day: 2, up: a}), c = w.add({day: 3, up: b}), side = w.add({day: 3, up: a});
      const support = w.add({day: 2, hub: 1, t: '[기술지원] 현장'}), d = w.add({day: 4, up: support}), e = w.add({day: 4, talk: 1, up: HUB}), f = w.add({day: 5, talk: 1, up: e});
      const {model, plan} = build(w.answer(), SIZES[0]), show = id => { const t = RL.trail(model, id); return [[...t.ids].sort(), t.back, t.root, t.trunk, t.outside, t.whole]; };
      const start = plan.origin(a);
      return {b: show(b), d: show(d), f: show(f), room: show(HUB), none: RL.trail(model, 40), links: plan.links.map(l => [l.id, l.from, l.stem]).sort(),
        origin: [start[0] - plan.pos(0), start[start.length - 2] - plan.at.get(a)[0]].map(v => Math.abs(v) < .01), ids: [a, b, c, side, support, d, e, f]};""")
    a, b, c, side, support, d, e, f = got["ids"]
    assert got["b"] == [[a, b, c], [a], a, False, True, False]
    assert got["d"] == [[d], [], d, False, False, False]
    assert got["f"] == [[e, f], [e], e, True, False, False]
    assert got["room"] == [[e, f, 9000], [], None, True, False, True]
    assert got["none"] is None
    assert got["links"] == [[b, a, False], [c, b, False], [side, a, False], [e, 9000, True], [f, e, False]]
    assert got["origin"] == [True, True]


# 부모가 돌고 도는 꼴 — (처음 이슈부터 난 차례의 (날, 부모 차례), 끊기는 것의 차례, 한 갈래가 되는 차례)
_LOOPS = {
    "둘": ([(2, 1), (3, 0)], 0, [0, 1]),
    "셋": ([(2, 2), (3, 0), (4, 1)], 0, [0, 1, 2]),
    "꼬리": ([(2, 2), (3, 0), (4, 1), (5, 2), (6, 3)], 0, [0, 1, 2, 3, 4]),
    "고리보다 먼저 난 꼬리": ([(1, 1), (2, 2), (3, 1)], 1, [0, 1, 2]),
}


@pytest.mark.parametrize("name", _LOOPS)
def test_a_loop_of_parents_is_cut_at_its_earliest_issue(name):
    """서버는 돌고 도는 부모를 그대로 보낸다. 고리에서 가장 먼저 난 이슈를 처음으로 삼고 그 위를 끊는다. 옆의 갈래는 그대로다."""
    rows, cut, members = _LOOPS[name]
    got = _run(f"const rows = {json.dumps(rows)};" + """
      const w = world(), a = w.add({day: 1, hour: 1, s: 'open'}), b = w.add({day: 8, up: a});
      const ids = rows.map(([day]) => w.add({day, s: 'open'}));
      rows.forEach(([, up], i) => { w.nodes.find(q => q.id === ids[i]).up = [ids[up], '돌고 도는 이슈']; });
      const {model, plan} = build(w.answer(), SIZES[0]), family = model.get(ids[0]).family;
      const trail = RL.trail(model, ids[ids.length - 1]), side = model.get(a).family;
      RL.names(model, plan, paneOf(plan), text, {chosen: ids[0]});
      return {ids, root: family.root, outside: family.outside, direct: family.direct, members: [...family.ids].sort(),
        ups: ids.map(id => model.get(id).up), links: plan.links.map(l => l.id).filter(id => ids.includes(id)).sort(),
        trail: [trail.ids.has(family.root), trail.root], strays: strays(model, plan), side: [side.root === a, side.ids.length === 2, model.get(b).up === a],
        listed: model.list.flatMap(s => s.groups.filter(g => g.from === family.root && g.ids.includes(family.root))).length,
        opens: ids.every(id => model.opens.includes(id))};""")
    ids = got["ids"]
    assert (got["root"], got["outside"], got["direct"]) == (ids[cut], False, False)
    assert got["members"] == [ids[i] for i in members]
    assert got["ups"] == [None if i == cut else ids[up] for i, (_, up) in enumerate(rows)]
    assert got["links"] == [ids[i] for i in members if i != cut]
    assert got["trail"] == [True, ids[cut]] and got["strays"] == [] and got["side"] == [True, True, True]
    assert got["listed"] == 0 and got["opens"] is True


def test_days_ago_are_counted_from_the_day_the_answer_was_read():
    """안 끝난 것은 언제나 지금의 상태다 — 지난 두 주를 석 달 뒤에 보면 그만큼 전이다."""
    got = _run("""
      const w = world(); w.add({day: 0, s: 'open'}); w.add({day: 13, s: 'open'});
      return RL.model(w.answer({at: '2026-06-30T09:00:00'})).list.map(s => [s.day, s.ago]);""")
    assert got == [[0, 120], [13, 107]]


def test_choosing_one_of_two_windows_lights_everything_that_came_from_it():
    """두 주보다 앞선 이슈를 거쳐 온 것(부모가 그림에 없다)도 창이 여럿일 때 제 창에 든다."""
    got = _run("""
      const w = world(), a = w.add({day: 1, talk: 1, up: HUB}), b = w.add({day: 2, talk: 1, up: a});
      const c = w.add({day: 3, talk: 1, up: [40, '지난달에 난 이슈'], room: HUB + 1}), d = w.add({day: 4, talk: 1, up: c});
      const e = w.add({day: 4, talk: 1, up: [41, '더 앞의 이슈']}), out = w.add({day: 5});
      const model = RL.model(w.answer()), lit = id => [...RL.trail(model, id).ids].sort((x, y) => x - y);
      return {one: lit(HUB), two: lit(HUB + 1), ids: [a, b, c, d, e, out]};""")
    a, b, c, d, e, _ = got["ids"]
    assert got["one"] == [a, b, e, 9000]
    assert got["two"] == [c, d, 9001]


def test_unfinished_list_is_oldest_first_and_gathers_siblings():
    got = _run("""
      const w = world({length: 15, now: true}), root = w.add({day: 1, t: '알림이 두 번 오는 까닭 — 재현부터'});
      const late = w.add({day: 14, s: 'open'}), one = w.add({day: 3, hour: 8, up: root, s: 'doing'});
      const lone = w.add({day: 3, hour: 9, s: 'hold'}), other = w.add({day: 3, hour: 10, up: root, s: 'open'});
      const m = RL.model(w.answer()); return [m.opens, m.list.map(s => [s.day, s.ago, s.groups.map(g => [g.from, g.title, g.ids])]), [late, one, lone, other, root], m.nOpen];""")
    late, one, lone, other, root = got[2]
    assert got[0] == [lone, one, other, late]
    assert got[1] == [[3, 11, [[None, "", [lone]], [root, "알림이 두 번 오는 까닭", [one, other]]]], [14, 0, [[None, "", [late]]]]]
    assert got[3] == 4


# ── 첫 줄과 날 이름 ──────────────────────────────────────────────────

_FAMILY = "const grow = (day, size, t, talk = 0) => { let up = w.add({day, t, talk, up: talk ? HUB : null}); for (let i = 1; i < size; i++) w.add({day, hour: 10 + i, up, talk}); return up; };"


def test_sentence_has_three_pieces():
    got = _run("const w = world({length: 15, now: true});" + _FAMILY + """
      grow(4, 4, '검색 창이 느리다', 1); grow(4, 3, '알림 소리 고치기'); grow(4, 2, '표 정렬이 풀린다'); grow(9, 5, '하루 전의 다른 갈래');
      const m = RL.model(w.answer()); return [Object.values(m.sentence), m.heading, m.peak];""")
    assert got == [["6일에 가장 부풀었다(9개).", "5개가 조수 밖에서 났고", "검색 창이, 알림 소리 갈래가 컸다."], "", 4]


def test_sentence_leaves_out_what_is_not_there():
    """갈라진 갈래가 없으면 뒤 토막이, 조수에게서 난 것이 없으면 가운데 토막이 빠지고 남은 토막이 스스로 끝맺는다."""
    got = _run(_FAMILY.replace("w.add", "W.add") + """
      let W; const say = (make, more) => { W = world(more); make(); return Object.values(RL.model(W.answer()).sentence); };
      return [say(() => { for (let i = 0; i < 3; i++) W.add({day: 2, talk: 1, up: HUB}); W.add({day: 2}); }),
        say(() => grow(2, 3, '[1/7] Re: 검색 창이 느리다')), say(() => { W.add({day: 2}); W.add({day: 3}); }), say(() => {})];""")
    assert got == [["3월 4일에 가장 부풀었다(4개).", "3개가 조수에게 한 말에서 났다.", ""],
                   ["3월 4일에 가장 부풀었다(3개).", "", "검색 창이 갈래가 컸다."],
                   ["3월 5일에 가장 부풀었다(1개).", "", ""],         # 같은 수면 나중 날
                   ["", "", ""]]


def test_counts_come_from_the_server_when_the_answer_was_cut():
    got = _run("""
      const w = world(); w.add({day: 2}); w.add({day: 3}); const a = w.answer({cut: 70}); a.days[2] = ['2026-03-04', 30, 42, 9];
      const m = RL.model(a); return [m.sentence.peak, m.total, m.nTalk, m.nOut, m.nOpen, m.cut, m.days[2].count, m.ids.length];""")
    assert got == ["3월 4일에 가장 부풀었다(72개).", 73, 30, 43, 9, 70, "72개", 2]


@pytest.mark.parametrize("first, heading, short, long", [
    ("2026-12-02", "12월 2일 ~ 15일", "12/2 수", "12월 2일 수요일"),
    ("2026-11-18", "11월 18일 ~ 12월 1일", "11/18 수", "11월 18일 수요일"),
    ("2026-12-30", "12월 30일 ~ 1월 12일", "12/30 수", "12월 30일 수요일"),
])
def test_past_weeks_are_called_with_their_month(first, heading, short, long):
    got = _run(f"const w = world({{first: '{first}'}}); w.add(); const m = RL.model(w.answer()); return [m.heading, m.days[0].short, m.days[0].long];")
    assert got == [heading, short, long]


def test_day_labels_get_shorter_in_narrow_cells_and_do_not_overlap():
    got = _run("""
      const w = crowd(300, {first: '2026-11-18'}), model = RL.model(w.answer()), out = {};
      for (const [w, h, touch, day] of [[1280, 800, false, -1], [1280, 800, false, 5], [844, 390, true, 5], [390, 844, true, 5]]) {
        const plan = RL.layout(model, {w, h, touch}, {day}), marks = RL.axis(model, plan, paneOf(plan), text);
        const wide = m => plan.standing ? 14 : Math.max(text.wide(m.name, [12, 600]), text.wide(m.count, [12, 400]));
        const crossing = marks.some((m, i) => marks.slice(i + 1).some(q => Math.abs(m.at - q.at) < (wide(m) + wide(q)) / 2));
        out[w + ' ' + day] = [marks[0].name, marks[0].count.endsWith('개'), (marks[5] || {}).name, crossing, marks.length];
      }
      return out;""")
    assert got == {"1280 -1": ["11/18 수", True, "11/23 월", False, 14], "1280 5": ["18 수", True, "11/23 월", False, 14],
                   "844 5": ["18", False, "11/23 월", False, 14], "390 5": ["11/18 수", True, "11/23 월", False, 14]}


def test_hours_stop_at_now_and_the_list_shows_unfinished_counts():
    got = _run("""
      const w = crowd(200, {length: 15, now: true, at: 9}), model = RL.model(w.answer());
      const marks = (opt, more) => { const plan = RL.layout(model, {w: 390, h: 844, touch: true}, opt); return RL.axis(model, plan, paneOf(plan), text, more); };
      const today = marks({day: 14}).pop(), list = marks({list: true}, {spot: 3});
      const right = (m, {open}) => m.count === (open ? String(open) : '') && m.quiet === !open;
      return [today.hours.map(h => h.text), today.on, list.filter(m => m.on).map(m => m.i), list.every((m, i) => right(m, model.days[i]))];""")
    assert got[0] and max(got[0]) <= "09시"
    assert got[1:] == [True, [3], True]


def test_the_day_under_a_finger():
    got = _run("""
      const model = RL.model(crowd(200).answer());
      return SIZES.flatMap(([w, h, touch]) => [-1, 6].map(day => {
        const {pos, dayAt, standing} = RL.layout(model, {w, h, touch}, {day}), at = p => standing ? dayAt(9, p) : dayAt(p, 9), out = standing ? 500 : -500;
        return model.days.every(d => at((pos(d.i) + pos(d.i + 1)) / 2) === d.i) && at(pos(0) + out) === 0 && at(pos(14) - out) === 13; }));""")
    assert got == [True] * 10


def test_speed_of_the_busiest_window():
    """684건의 모형과 자리. 넉넉한 선만 막고 잰 값은 찍는다(시안은 70~180ms)."""
    got = _run("""
      const answer = crowd(684).answer(), out = {};
      for (const [w, h, touch] of [SIZES[0], SIZES[2]]) for (const day of [-1, 6]) {
        const runs = Array.from({length: 5}, () => { const t = performance.now(); RL.layout(RL.model(answer), {w, h, touch}, {day}); return performance.now() - t; });
        out[`${w} ${day}`] = runs.sort((a, b) => a - b)[2];
      }
      return out;""")
    print({k: f"{v:.0f}ms" for k, v in got.items()})
    assert max(got.values()) < 1500


def test_a_standing_picture_starts_under_the_words_and_ends_above_the_buttons():
    """아래 단추 줄의 자리(foot)는 화면이 56/uz 로 보낸다 — 글자를 줄여 쓰면(.714) 기본 64 로는 모자란다."""
    got = _run("""
      const model = RL.model(crowd(200, {}).answer()), of = (more, state = {}) => { const p = RL.layout(model, {w: 390, h: 844, touch: true, ...more}, state); return [Math.round(p.pos(model.end)), Math.round(844 - p.pos(0))]; };
      return [of({}), of({top: 120, foot: 56 / .714}), of({top: 40, foot: 56}), of({top: 40, foot: 56 / 1.3}), of({top: 120, foot: 56 / .714}, {day: 3})];""")
    assert got == [[78, 64], [134, 86], [78, 64], [78, 64], [68, 86]]


def test_a_lying_phone_picture_ends_left_of_the_plus_button():
    """＋ 단추는 눕힌 폰의 오른쪽 아래를 덮는다. 오늘의 끝이 그 폭(right)의 왼쪽이다. 목록이 옆에 서거나 데스크톱이거나 선 그림이면 그대로다."""
    got = _run("""
      const model = RL.model(crowd(200, {}).answer()), of = (more, state = {}) => { const p = RL.layout(model, {w: 792, h: 330, touch: true, ...more}, state); return Math.round(792 - p.pos(model.end)); };
      const stand = right => Math.round(RL.layout(model, {w: 390, h: 844, touch: true, right}, {}).pos(model.end));
      return [of({}), of({right: 70}), of({right: 70}, {day: 3}), of({right: 70, touch: false}), of({right: 70}, {list: true}) === of({}, {list: true}), stand(70) === stand(0)];""")
    assert got == [34, 78, 78, 34, True, True]


def test_the_names_of_the_two_sides_never_lie_on_the_day_names():
    """날 이름의 띠는 그림보다 나중에 그려진다 — 그 위에 걸친 이름은 앞이 지워진다. 자리가 없으면 이름을 안 세운다."""
    got = _run("""
      const out = []; for (const uz of [1, 1.3]) for (let seed = 1; seed < 13; seed++) { const model = RL.model(crowd(140, {seed, share: .8}).answer()), plan = RL.layout(model, {w: 360 / uz, h: 621 / uz, touch: true, top: 150, foot: 108}, {});
        for (const s of RL.names(model, plan, paneOf(plan), text).sides) if (s.x < plan.near - 6) out.push([uz, seed, Math.round(s.x), plan.near]); } return out;""")
    assert got == []


def test_a_low_lying_screen_keeps_the_header_of_the_opened_day_clear_of_the_picture():
    """눕힌 폰에서 낮은 무대만 머리의 높이를 위에 남긴다. 남기고 나면 그날이 120 도 안 될 때는 `squeezed` 로 알린다(화면이 머리를 한 줄로 적는다)."""
    got = _run("""
      const model = RL.model(crowd(300).answer()), of = (h, top, day = 5, touch = true) => { const p = RL.layout(model, {w: 792, h, touch, top}, {day}); return [p.margin.far, !!p.squeezed]; };
      const plan = RL.layout(model, {w: 792, h: 263, touch: true, top: 56}, {day: 5});
      return [of(263, 56), of(368, 60.6), of(263, 56, -1), of(185, 53), of(185, 33), of(263, 56, 5, false), model.days[5].ids.every(id => plan.at.get(id)[1] >= 56)];""")
    assert got == [[56, False], [44, False], [44, False], [53, True], [44, True], [44, False], True]


def test_day_labels_of_a_row_keep_six_apart_with_any_day_open():
    got = _run("""
      const out = [], gap = (a, b, k) => b.at - a.at - (text.wide(a[k], [12, 400]) + text.wide(b[k], [12, 400])) / 2;
      for (const at of [0, 9, 17]) {
        const model = RL.model(crowd(684, {length: 15, now: true, at}).answer());
        for (const px of [582, 768, 1014]) for (const uz of [.714, .857, 1, 1.3]) for (const day of [-1, ...model.days.map(d => d.i)]) {
          const plan = RL.layout(model, {w: px / uz, h: 730 / uz, touch: false}, {day}), marks = RL.axis(model, plan, paneOf(plan), text), where = `${at}시 ${px}/${uz} 벌린 날 ${day}`;
          for (const k of ['name', 'count']) {
            const row = marks.filter(m => m[k]);
            row.slice(1).forEach((b, i) => { if (gap(row[i], b, k) < 6 - 1e-6) out.push(`${where}: ${row[i][k]}|${b[k]} ${gap(row[i], b, k).toFixed(1)}`); });
          }
          if (day >= 0 && !marks.find(m => m.i === day).name) out.push(where + ': 벌린 날의 글이 없다');
          const today = marks[marks.length - 1];
          if (!today.name || today.at + text.wide(today.name, [12, 400]) / 2 > plan.w) out.push(where + ': 오늘의 글');
        }
      }
      return [out.length, out.slice(0, 5)];""")
    assert got == [0, []]


def test_todays_label_moves_only_as_far_as_it_must_and_yesterdays_stays_whole():
    """아침의 오늘 칸은 반 날이라 글이 어제의 글에 닿는다 — 빈 오른쪽으로 닿지 않을 만큼만 비켜 서고, 어제의 글은 다른 날과 같은 꼴 그대로다."""
    got = _run("""
      const answer = crowd(300, {length: 15, now: true, at: 0}).answer(), model = RL.model(answer), out = [];
      for (const w of [500, 582]) {
        const plan = RL.layout(model, {w, h: 800, touch: false}, {}), marks = RL.axis(model, plan, paneOf(plan), text), [other, before, today] = marks.slice(-3);
        const widest = m => Math.max(text.wide(m.name, [12, 400]), text.wide(m.count, [12, 400]));
        out.push([before.name.includes(' ') === other.name.includes(' '), before.count.endsWith('개') === other.count.endsWith('개'),
          today.at > (today.from + today.to) / 2 + .5, Math.round(today.at - before.at - (widest(before) + widest(today)) / 2)]);
      }
      return out;""")
    assert got == [[True, True, True, 6]] * 2


def test_a_cut_title_never_splits_a_character():
    """이모지는 UTF-16 두 칸이라 칸으로 자르면 반이 남는다. 글자(code point)로 자른다."""
    got = _run("""
      const out = [], titles = ['🎉🚀🔥✨🎈🎊🧨🎁'.repeat(3), ('a' + '🚀').repeat(20), '한\u0301글\u0301 제\u0301목\u0301'.repeat(6), '한글 제목'.normalize('NFD').repeat(6)];
      for (const s of titles) for (let width = 14; width < 160; width += 3) {
        const [line] = text.wrap(s, [12, 600], width, 1), body = line.replace(/…$/, '');
        if (!s.startsWith(body) || /[\\ud800-\\udbff](?![\\udc00-\\udfff])/.test(line) || !body) out.push([width, line]);
      }
      return out.slice(0, 3);""")
    assert got == []
