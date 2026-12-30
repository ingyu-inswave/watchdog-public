"""web/around_layout.js(이슈 #20806) — 「이슈 둘레」 그림의 셈. 진짜 파일을 node 로 돌리고 글 폭은 고정 폭으로 잰다(한글 0.92, 그 밖 0.55 배).

지키는 것 넷: 접어도 이슈는 하나도 안 없어진다, 안 끝난 이슈는 이름이 다 서거나 「아래에 N건 더」에 든다, 이름끼리 겹치지 않는다,
가운데 이슈의 글과 이름은 떠 있는 것(단추, 범례) 밑에 안 든다.
이슈는 모두 지어낸 것이다. 그림의 모습은 여기서 재지 않는다(브라우저 몫). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_TOOLS = r"""
const AL = globalThis.AroundLayout, DAY = 864e5, T0 = 1.8e12;
const measure = (s, size) => [...s].reduce((w, c) => w + size * (c > '\u1100' ? .92 : .55), 0);
const text = AL.text(measure);
/* 이슈의 나무를 짓는다 — add(번호, 부모, 상태, 더) */
function world() {
  const all = new Map(), kids = {};
  const issues = {title: i => all.get(i).t, state: i => all.get(i).s, hub: i => !!all.get(i).hub, deg: i => all.get(i).n, born: i => T0 + i * 36e5,
    word: i => ({open: '열림', doing: '진행', hold: '보류', done: '완료'})[all.get(i).s], span: () => '3일', len: ms => Math.round(ms / DAY) + '일'};
  const add = (id, up, s = 'done', o = {}) => {
    all.set(id, {t: `화면 ${id} 에서 목록이 늦게 뜨는 까닭을 찾아 고친다`, s, n: 3, ...o});
    if (up) (kids[up] = kids[up] || []).push(id);
    return id;
  };
  const answer = (id, o = {}) => ({id, anc: [], kids, side: {}, from: [], to: [], ...o});
  return {all, issues, add, answer};
}
/* 무대 위에 떠 있는 것들의 자리(px) — 브라우저에서 잰 크기다. show 는 범례를 어디까지 보이나, back 은 「돌아가기」가 섰나 */
function floating(w, h, touch, z, show, back) {
  const big = z > 1, out = {}, put = (name, x, y, wide, high) => { out[name] = {x, y, w: wide, h: high}; };
  if (touch) {
    const open = big ? 147 : 108, lying = w > h;
    put('open', w - 68 - open, h - 56, open, 44);
    put('plus', w - 56, h - 59, 48, 48);
    if (back) put('back', 12, h - 56, Math.min(big ? 221 : 158, w - 68 - open - 20), 44);
    if (!lying && !back) put('cap', 0, 0, w, big ? 113 : 63);
    const tall = {all: big ? 216 : w < 390 ? 72 : 54, colors: big ? (w < 390 ? 81 : 54) : 18}[show];
    if (!lying && !back && tall) put('legend', 12, h - 12 - tall, w - 56 - (big ? 174 : 136), tall);
  } else {
    let x = w - 12, y = 8;
    const row = (big ? [138, 153, 134, 134] : [92, 97, 86, 86]).concat(back ? [big ? 204 : 129] : []);
    if (row.reduce((t, n) => t + n + 4, -4) > w - 24) {   /* 한 줄에 안 들면 「#번호 열기」가 다음 줄로 내려간다 */
      put('open', w - 12 - row[0], 44, row.shift(), 32);
    }
    row.forEach((n, i) => { x -= n; put('tool' + i, x, y, n, 32); x -= 4; });
    const under = Math.max(...Object.values(out).map(b => b.y + b.h)), wide = big ? 440 : 414;
    if (!back) put('cap', 16, 16 + wide + 8 > x + 4 ? under + 8 : 14, wide, big ? 67 : 23);
    const tall = {all: big ? 81 : 46, colors: big ? 27 : 15}[show];
    if (!back && tall) put('legend', 16, h - 16 - tall, big ? 280 : 150, tall);
  }
  return out;
}
/* 화면(셈의 자리)과 떠 있는 것들 — 여백은 web/around.js 의 readSeats 와 같다 */
function paneOf(w, h, touch, z, show = 'all', back = false) {
  const things = floating(w, h, touch, z, show, back), {cap, legend} = things, small = q => q / z;
  const tools = Object.entries(things).filter(([name]) => /^(tool|open)/.test(name)).map(([, b]) => b.y + b.h);
  const top = touch ? (cap ? cap.h + 4 : 12) : Math.max(cap ? 60 : 48, Math.max(...tools) + 8, cap ? cap.y + cap.h + 4 : 0);
  const foot = touch ? Math.max(44, legend ? legend.h : 0) + 20 : 16;
  const pane = {w: w / z, h: h / z, k: 1, ox: 0, oy: 0, insets: {l: 0, t: 0, r: 0, b: 0}, top: top / z, foot: foot / z, row: (touch ? 44 : 32) / z, touch};
  const real = Object.entries(things).map(([name, b]) => ({name, x: small(b.x), y: small(b.y), w: small(b.w), h: small(b.h)}));
  return {pane, real, blocks: real.map(b => ({id: -2, x: b.x - 4 / z, y: b.y - 2 / z, w: b.w + 8 / z, h: b.h + 4 / z}))};
}
const look = (pane, c) => ({...pane, k: c.k, ox: pane.w / 2 - c.x * c.k, oy: pane.h / 2 - c.y * c.k});
/* 처음 화면 — 가운데의 글이 비좁으면 범례가 먼저 물러선다 */
function draw(w, answer, size, scale = 1, opened = new Set()) {
  const read = AL.read(answer, w.issues), ctx = {issues: w.issues, text}, plan = AL.layout(read, {...ctx, space: paneOf(...size, scale).pane, opened});
  const at = show => {
    const {pane, real, blocks} = paneOf(...size, scale, show), here = look(pane, AL.aim(plan, pane));
    return {read, plan, pane: here, ctx, real, blocks, show, seen: AL.survey(ctx, plan, here, {blocks})};
  };
  return at(AL.legendShow ? AL.legendShow(show => at(show).seen.tight) : 'all');
}
/* 끌거나 다가간 뒤 — 범례와 첫 문장은 걷히고 「돌아가기」가 섰다. 카메라를 (dx, dy) 만큼 옮겨 k 배로 본다 */
function moved({read, plan, ctx, pane}, size, scale, [dx, dy, k], last = null) {
  const {pane: bare, real, blocks} = paneOf(...size, scale, 'none', true), c = AL.aim(plan, pane), here = look(bare, {x: c.x + dx / k, y: c.y + dy / k, k});
  return {read, plan, pane: here, ctx, real, blocks, seen: AL.survey(ctx, plan, here, {blocks, last})};
}
const SIZES = [[390, 760, true], [360, 640, true], [844, 268, true], [1280, 730, false], [768, 960, false]];
const meets = (a, b) => a.x < b.x + b.w - .01 && b.x < a.x + a.w - .01 && a.y < b.y + b.h - .01 && b.y < a.y + a.h - .01;
/* 가운데 이슈의 글 줄마다의 네모 */
const centreRuns = seen => seen.items.find(q => q.kind === 'me').runs;
const wordBoxes = seen => centreRuns(seen).map(q => ({s: q.s, x: q.x, y: q.y - q.font[0] * .8, w: text.wide(q.s, q.font), h: q.font[0]}));
/* 떠 있는 것이 가리는 것들 — 가운데의 글, 단추끼리, 이름 */
function covered({read, seen, real}) {
  const out = [], pills = Object.entries(seen.more).map(([name, m]) => ({name, ...m.box})), floats = [...real, ...pills];
  for (const f of floats) for (const b of wordBoxes(seen)) if (meets(f, b)) out.push(`${f.name} 밑의 가운데 글 「${b.s}」`);
  for (const f of real) for (const b of seen.boxes) if ((b.id >= 0 && b.id !== read.me || b.id === -3) && meets(f, b)) out.push(`${f.name} 밑의 이름 ${b.id}`);
  pills.forEach((a, i) => [...real, ...pills.slice(i + 1)].forEach(b => { if (meets(a, b)) out.push(`${a.name} 와 ${b.name} 이 겹침`); }));
  return out;
}
/* 그림 하나의 흠을 글로 — 비면 멀쩡하다 */
function faults(drawn) {
  const {read, plan, seen} = drawn, out = covered(drawn), want = new Set([read.me, ...read.anc, ...read.down, ...read.from.map(o => o.id), ...read.to.map(o => o.id)]);
  for (const id of want) if (!plan.dots.has(id)) out.push('점 없음 ' + id);
  if (plan.dots.size !== want.size) out.push('점 수 ' + plan.dots.size);
  const counted = new Set(Object.values(seen.more).flatMap(m => m.ids));
  for (const id of plan.lives) if (!seen.whole.has(id) && !counted.has(id)) out.push('이름도 수도 없음 ' + id);
  const boxes = seen.boxes.filter(b => b.id >= 0 || b.id === -3);   /* 이름과 묶음 글 */
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => { if (meets(a, b)) out.push(`이름 겹침 ${a.id} ${b.id}`); }));
  for (const m of Object.values(seen.more)) for (const b of boxes) if (b.id !== read.me && meets(m.box, b)) out.push('단추 밑의 이름 ' + b.id);
  return out;
}
const everywhere = make => SIZES.flatMap(size => [1, 1.5].flatMap(scale => faults(make(size, scale)).map(f => size.slice(0, 2).join('x') + '@' + scale + ' ' + f)));
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — around_layout.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([str(ui.AROUND_LAYOUT_JS), _TOOLS, "console.log(JSON.stringify((() => {" + body + "})() ?? null));"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 이름과 수 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("left", [0, 1, 5, 30])
def test_every_unfinished_issue_is_named_or_counted(left):
    """가지 여덟에 끝난 것 40, 안 끝난 것 `left` 건. 다섯 화면과 글자 크기 둘에서 흠이 없어야 한다."""
    got = _run(f"const left = {left};" + """
      const w = world(); w.add(1); w.add(2, 0, 'open', {hub: 1, t: '[조수] 묻고 답하는 창'});
      for (let i = 0; i < 8; i++) w.add(10 + i, 1);
      for (let i = 0; i < 32; i++) w.add(30 + i, 10 + i % 8);
      for (let i = 0; i < left; i++) w.add(100 + i, i % 3 ? 30 + i % 32 : 10 + i % 8, ['open', 'doing', 'hold'][i % 3]);
      return everywhere((size, scale) => draw(w, w.answer(1, {anc: [2], side: {2: 40}}), size, scale));""")
    assert got == []


def test_a_name_that_finds_no_seat_is_counted():
    """단추가 이름을 가리면 그 이슈는 말없이 빠지지 않고 가까운 쪽 수에 든다(눕힌 폰의 흠)."""
    got = _run("""
      const w = world(); w.add(1); for (let i = 0; i < 4; i++) w.add(10 + i, 1, 'open');
      const {plan, pane, ctx, seen} = draw(w, w.answer(1), [1280, 800, false]);
      const b = seen.boxes.find(b => b.id === 12), covered = AL.survey(ctx, plan, pane, {blocks: [{id: -2, x: b.x + 20, y: b.y, w: 40, h: b.h}]});
      return [Object.keys(seen.more), seen.whole.has(12), covered.whole.has(12), Object.values(covered.more).map(m => m.ids)];""")
    assert got == [[], True, False, [[12]]]


def test_counts_are_hushed_when_a_card_is_open_or_the_whole_picture_is_in_view():
    got = _run("""
      const w = world(); w.add(1); for (let i = 0; i < 30; i++) w.add(10 + i, 1, 'open');
      const {plan, pane, ctx, seen} = draw(w, w.answer(1), [390, 760, true]);
      const n = s => Object.values(s.more).reduce((t, m) => t + m.ids.length, 0);
      return [n(seen) > 0, n(AL.survey(ctx, plan, pane, {count: false})), n(AL.survey(ctx, plan, {...pane, k: .4}))];""")
    assert got == [True, 0, 0]


# ── 가운데의 글과 떠 있는 것들 ────────────────────────────────────────

# 꼴 넷: 제목이 길고 위아래로 남은 것이 많은 이슈, 큰 창, 온 길의 끝, 가지가 여러 겹인 이슈
_CENTRES = """
  const LONG = '화면 전환과 반응이 너무 느리다 — 까닭을 재고 고칠 방안을 설계한다';
  const shapes = {
    many() { const w = world(); w.add(1, 0, 'done', {t: LONG}); w.add(2, 0, 'open', {hub: 1, t: '[조수] 묻고 답하는 창'});
      for (let i = 0; i < 24; i++) w.add(10 + i, 1, i % 3 ? 'open' : 'done'); return [w, w.answer(1, {anc: [2], side: {2: 40}})]; },
    hub() { const w = world(); w.add(1, 0, 'open', {hub: 1, t: '[조수] 묻고 답하는 창'});
      for (let i = 0; i < 120; i++) w.add(10 + i, 1, i % 6 ? 'done' : 'open'); return [w, w.answer(1)]; },
    end() { const w = world(); w.add(1, 0, 'doing', {t: LONG}); for (let i = 2; i < 8; i++) w.add(i, 0, i % 2 ? 'open' : 'done');
      return [w, w.answer(1, {anc: [2, 3, 4, 5, 6, 7]})]; },
    deep() { const w = world(); w.add(1, 0, 'hold', {t: LONG}); for (let i = 0; i < 5; i++) w.add(10 + i, 1);
      for (let i = 0; i < 12; i++) w.add(30 + i, i < 8 ? 10 + i % 5 : 30 + i % 8, 'open'); return [w, w.answer(1)]; },
  };
  const each = f => Object.entries(shapes).flatMap(([name, make]) => SIZES.flatMap(size => [1, 1.5].flatMap(scale =>
    f(...make(), size, scale).map(q => `${name} ${size.slice(0, 2).join('x')}@${scale} ${q}`))));"""


def test_nothing_floats_over_the_centre_words_on_the_first_screen():
    """처음 화면에서는 글이 가리지도 줄지도 않는다 — 비켜서는 것은 단추와 범례다. 글이 첫 문장과 단추 줄 사이보다 높을 때(글자를 키우고 눕힌 폰)만 줄어든다."""
    got = _run(_CENTRES + """
      return each((w, answer, size, scale) => { const d = draw(w, answer, size, scale), {no, title, sentence, h} = d.plan.dots.get(1).centre;
        const full = [no, ...title, ...sentence.flatMap(line => line.map(q => q[0]))].join('|'), got = centreRuns(d.seen).map(q => q.s).join('|');
        return [...faults(d), ...(got === full || h > d.pane.h - d.pane.top - d.pane.foot ? [] : ['글이 줄었다 ' + got])]; });""")
    assert got == []


def test_nothing_floats_over_the_centre_words_after_moving():
    """끌고 다가가고 물러난 자리 열여섯에서도 가운데의 글은 떠 있는 것 밑에 안 든다. 아무것도 안 닿는 줄은 그대로 남는다 — 글을 지워서 피하지 않는다."""
    got = _run(_CENTRES + """
      const spots = [[0, 60, 1], [0, 130, 1], [0, 220, 1], [0, -90, 1], [0, -180, 1], [0, -300, 1], [90, 0, 1], [-120, 0, 1], [140, 120, 1], [-200, -140, 1],
        [60, -220, 1], [-60, 40, 1.4], [30, 160, 1.4], [0, -160, 1.4], [0, 0, .8], [0, 40, .6]];
      let stayed = 0;
      const out = each((w, answer, size, scale) => { const d = draw(w, answer, size, scale);
        return spots.flatMap(spot => { const m = moved(d, size, scale, spot), faults = covered(m);
          /* 떠 있는 것이 하나도 없을 때의 글이 기준이다. 줄의 이름은 y 다 */
          const bare = centreRuns(AL.survey(m.ctx, m.plan, m.pane, {blocks: [], count: false})), left = new Set(centreRuns(m.seen).map(q => JSON.stringify(q)));
          const touched = new Set(bare.filter(q => m.blocks.some(b => meets(b, {x: q.x, y: q.y - q.font[0] * .8, w: text.wide(q.s, q.font), h: q.font[0] * 1.05})))
            .map(q => q.y));
          if (!bare.length) faults.push('기준 글이 없다');
          for (const q of bare.filter(q => !touched.has(q.y))) {
            stayed++;
            if (!left.has(JSON.stringify(q))) faults.push(`안 닿는 줄이 없어졌거나 바뀌었다 「${q.s}」`);
          }
          return faults.map(q => `[${spot}] ${q}`); }); });
      return [out.slice(0, 20), stayed > 1000];""")
    assert got == [[], True]


def test_a_pill_moves_only_when_it_has_to_while_dragging():
    """끄는 동안 단추는 서 있던 자리가 비어 있으면 그대로 있다. 밀리면 한 번에 조금씩만 밀리고, 건너뛰는 일은 드물다."""
    got = _run(_CENTRES + """
      const out = [];
      let pushed = 0;
      each((w, answer, size, scale) => { const d = draw(w, answer, size, scale);
        for (const way of [[0, 1], [0, -1], [1, 0], [-1, 0]]) { let was = null, jumps = 0;
          for (let i = 0; i < 100; i++) { const now = moved(d, size, scale, [way[0] * i * 4, way[1] * i * 4, 1], was && was.seen);
            for (const [name, m] of was ? Object.entries(was.seen.more) : []) { const next = now.seen.more[name];
              if (!next) continue;   /* 수가 바뀌는 장면도 잰다 — 그때 건너뛰기 쉽다 */
              const mid = b => [b.x + b.w / 2, b.y + b.h / 2], [ax, ay] = mid(m.box), [bx, by] = mid(next.box);   /* 자릿수가 늘면 폭만 는다 */
              const step = Math.hypot(bx - ax, by - ay);
              if (step < .01) continue;   /* 가운데를 셈하며 남는 소수 오차 */
              pushed++;
              if (step > 12) jumps++;
              const others = Object.entries(now.seen.more).filter(([other]) => other !== name).map(([, q]) => q.box);
              const q = wordBoxes(now.seen), x = Math.min(...q.map(b => b.x)), y = Math.min(...q.map(b => b.y));   /* 글 전체의 네모 */
              others.push({x, y, w: Math.max(...q.map(b => b.x + b.w)) - x, h: Math.max(...q.map(b => b.y + b.h)) - y});
              const free = !others.some(b => meets({x: m.box.x - 12, y: m.box.y - 12, w: m.box.w + 24, h: m.box.h + 24}, b));
              if (free) out.push(`${size}@${scale} ${way} ${i} ${name} 이 까닭 없이 움직였다`); }
            was = now; }
          if (jumps > 4) out.push(`${size}@${scale} ${way} 건너뜀 ${jumps}`); }
        return []; });
      return [out, pushed > 50];""")
    assert got == [[], True]


def test_the_legend_gives_way_before_the_centre_words():
    """글이 넉넉하면 범례가 다 서고, 좁아지면 뜻풀이 두 줄이 먼저, 그다음 전부 물러선다."""
    got = _run(_CENTRES + """
      const show = (size, scale) => { const [w, answer] = shapes.many(); return draw(w, answer, size, scale).show; };
      return [show([390, 760, true], 1), show([1280, 730, false], 1), show([360, 640, true], 1.5), AL.legendShow(s => s === 'all' ? 2 : 0), AL.legendShow(() => 3)];""")
    assert got[:2] == ["all", "all"] and got[2] in ("colors", "none") and got[3:] == ["colors", "all"]


# ── 꼴이 다른 이슈들 ──────────────────────────────────────────────────

def test_odd_shapes_have_no_faults():
    got = _run("""
      const out = {};
      const alone = world(); alone.add(1); out.alone = everywhere((s, z) => draw(alone, alone.answer(1), s, z));
      const long = world(); long.add(1, 0, 'open', {t: '가나다라 마바사 '.repeat(14).slice(0, 110)}); for (let i = 0; i < 6; i++) long.add(10 + i, 1, i % 2 ? 'open' : 'done', {t: 'AbCdEfGhIj'.repeat(11)});
      out.long = everywhere((s, z) => draw(long, long.answer(1), s, z));
      const chain = world(); chain.add(1); for (let i = 2; i <= 13; i++) chain.add(i, i - 1, i === 13 ? 'open' : 'done');
      out.chain = everywhere((s, z) => draw(chain, chain.answer(1), s, z));
      out.chainEnd = everywhere((s, z) => draw(chain, chain.answer(13, {kids: {}, anc: [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]}), s, z));
      const hub = world(); hub.add(1, 0, 'open', {hub: 1, t: '[조수] 묻고 답하는 창', n: 300});
      for (let i = 0; i < 270; i++) hub.add(100 + i, i < 90 ? 1 : 100 + i % 90, i % 9 ? 'done' : 'open', {n: 1 + i % 20});
      out.hub = everywhere((s, z) => draw(hub, hub.answer(1), s, z));
      const said = world(); said.add(1); for (let i = 0; i < 20; i++) said.add(50 + i, 0, i % 4 ? 'done' : 'doing');
      const all = [...Array(20)].map((_, i) => [50 + i, i < 2 ? '선행' : '']);
      out.said = everywhere((s, z) => draw(said, said.answer(1, {from: all.slice(0, 12), to: all.slice(12)}), s, z));
      return out;""")
    assert got == {"alone": [], "long": [], "chain": [], "chainEnd": [], "hub": [], "said": []}


# ── 접기와 펼치기 ─────────────────────────────────────────────────────

_CHAIN = """const w = world(); w.add(1); for (let i = 2; i <= 13; i++) w.add(i, i - 1, i === 13 ? 'open' : 'done');
  const beads = p => [...p.dots.values()].filter(d => d.opens).map(d => d.id);"""


@pytest.mark.parametrize("size", ["[390, 760, true]", "[1280, 800, false]"])
def test_beads_unfold_the_path_they_sit_on(size):
    """접힌 길의 점은 「사이 N건」 글과 같은 열쇠를 든다 — 점을 눌러도 펼쳐진다."""
    got = _run(_CHAIN + f"const size = {size};" + """
      const a = draw(w, w.answer(1), size), c = a.plan.captions.find(c => c.text.startsWith('사이')), ids = beads(a.plan);
      const keys = ids.map(id => a.plan.dots.get(id).opens.join()), b = draw(w, w.answer(1), size, 1, new Set(c.keys));
      const up = draw(w, w.answer(13, {kids: {}, anc: [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]}), size);
      return [c.text, ids.length, new Set(keys).size, keys[0] === c.keys.join(), beads(b.plan).length, beads(up.plan).length, up.plan.dots.get(8).opens];""")
    assert got == ["사이 9건", 9, 1, True, 0, 9, ["a"]]


def test_pressing_a_bead_row_on_the_phone_unfolds():
    got = _run(_CHAIN + """
      const {plan, pane, seen} = draw(w, w.answer(1), [390, 760, true]);
      return beads(plan).map(id => plan.dots.get(id)).map(d => (AL.spotAt(seen, d.x + pane.ox, d.y + pane.oy) || []).join());""")
    assert got == ["r2"] * 9


def test_finished_branches_become_a_pack_and_open_again():
    got = _run("""
      const w = world(); w.add(1); w.add(9, 1, 'open'); for (let i = 0; i < 12; i++) w.add(20 + i, 1);
      const size = [1280, 800, false], a = draw(w, w.answer(1), size), pack = a.plan.captions.find(c => c.keys[0] === 'p1');
      const named = p => [...p.dots.values()].filter(d => d.label).length;
      const b = draw(w, w.answer(1), size, 1, new Set(['p1']));
      return [pack.text, pack.icon, named(a.plan), named(b.plan), b.plan.captions.find(c => c.keys[0] === 'p1').icon, a.plan.dots.size, b.plan.dots.size];""")
    assert got == ["끝난 이슈 12건", "expand_more", 1, 13, "expand_less", 14, 14]


# ── 문장 ─────────────────────────────────────────────────────────────

def test_the_first_sentence_says_what_is_left_and_where():
    got = _run("""
      const say = (make, me = 1) => { const w = world(); make(w); return AL.answer(AL.read(w.answer(me), w.issues), w.issues); };
      return [say(w => w.add(1)), say(w => { w.add(1); w.add(2, 1); }), say(w => { w.add(1); w.add(2, 1, 'open'); w.add(3, 1, 'hold'); }),
        say(w => { w.add(1, 0, 'doing'); w.add(2, 1, 'done', {t: '느린 목록 — 서버 쪽'}); w.add(3, 2, 'open'); w.add(4, 2, 'open'); w.add(5, 1, 'open'); }),
        say(w => { w.add(1, 0, 'open', {hub: 1}); w.add(2, 1, 'done', {t: '느린 목록'}); w.add(3, 2, 'open'); w.add(4, 2, 'open'); })];""")
    assert got == ["이 이슈에서 이어진 이슈는 없다", "여기서 이어진 1건은 모두 끝났다", "끝난 이슈 뒤에 2건이 남았다",
                   "이 이슈 말고도 3건이 남았다. 2건은 「느린 목록」 쪽이다", "여기서 나온 이슈가 2건이 남았다. 모두 「느린 목록」 쪽이다"]


def test_a_paused_centre_is_unfinished_and_says_so():
    got = _run("""
      const w = world(); w.add(1, 0, 'hold'); const {plan} = draw(w, w.answer(1), [1280, 800, false]), {no, sentence} = plan.dots.get(1).centre;
      return [no, sentence.flat().filter(q => q[1] === 'live').map(q => q[0]).join(' ')];""")
    assert got == ["#1 · 보류", "3일째 보류 중이다."]


# ── 화살표와 카메라 ───────────────────────────────────────────────────

def test_arrows_reach_every_named_point():
    """화살표 넷만으로 이름이 선 점에 모두 닿는다."""
    got = _run("""
      const w = world(); w.add(1); w.add(2); for (let i = 0; i < 6; i++) { w.add(10 + i, 1, i % 2 ? 'open' : 'done'); w.add(30 + i, 10 + i, 'open'); }
      return [[390, 760, true], [1280, 800, false]].map(size => { const {plan} = draw(w, w.answer(1, {anc: [2]}), size), seen = new Set([1]), todo = [1];
        while (todo.length) { const k = todo.pop(); for (const d of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { const q = AL.step(plan, k, d); if (q > 0 && !seen.has(q)) { seen.add(q); todo.push(q); } } }
        return [...plan.dots.values()].filter(d => d.label && !seen.has(d.id)).map(d => d.id); });""")
    assert got == [[], []]


def test_going_to_the_counted_side_names_more():
    """「아래에 N건 더」를 되풀이해 누르면 모든 이름을 한 번씩은 보게 된다."""
    got = _run("""
      const w = world(); w.add(1); for (let i = 0; i < 30; i++) w.add(10 + i, 1, 'open');
      return [[390, 760, true], [1280, 800, false], [844, 268, true]].map(size => { const {plan, pane, ctx, seen, blocks} = draw(w, w.answer(1), size);
        const known = new Set(seen.whole); let at = pane, now = seen, cam = AL.aim(plan, pane), n = 0;
        for (const way of ['down', 'up']) while (now.more[way] && n++ < 60) { cam = AL.toward(plan, at, cam, way, now.more[way].ids); at = look(pane, cam); now = AL.survey(ctx, plan, at, {blocks}); now.whole.forEach(id => known.add(id)); }
        return [known.size, n < 60]; });""")
    assert got == [[30, True]] * 3
