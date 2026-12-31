/* river — 「최근 2주」 화면(이슈 #20806). 두 주 동안 난 이슈를 물줄기로 그리고, 하루를 누르면 그날이 벌어지고, 점을 누르면 카드가 선다.
   갈래와 자리와 이름의 셈은 web/river_layout.js(`RiverLayout`), 무대와 손짓과 카드와 층과 찾기는 web/graphkit.js(`GK`) 가 맡는다. 여기는 그 둘을 잇는다:
   그리기, 하루 벌리기, 안 끝난 목록, 누르기의 차례, 키, 두 주 옮기기, 주소의 `from` 과 `i d open c`. 쪽은 river_page.py 가 짓는다(#rv-root 의 data-cfg,
   #rv-first 의 첫 두 주).

   셈의 자리는 「글자 크기 1배일 때의 px」다. 무대의 세계 = 셈의 자리 × uz 이고, 그릴 때는 캔버스를 uz 배로 키워 셈의 자리로 그린다.
   그림은 두 판에 나눠 선다: 물, 줄, 점, 이름은 바탕(draw), 고른 이슈의 길과 날 이름과 마우스를 올린 점은 얇은 판(over).
   주소의 c 도 셈의 자리로 적는다. d 는 벌린 날(2026-12-18)이다.
   두 주를 옮겨도 기록에 쌓지 않고 지금 칸의 주소만 고친다 — 몇 번을 옮겼든 뒤로 한 번이면 이 화면을 나간다(설계 4.4). */
(() => {
'use strict';
const D = document, root = D.getElementById('rv-root');
if (!root) return;
const GK = window.GK, RL = globalThis.RiverLayout, G = GK.G, K = window.esqFeel.K, CFG = JSON.parse(root.getAttribute('data-cfg'));
const el = GK.el, {NAME, SIDE, SMALL, LINE} = RL, BOLD = [12, 600];
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v, mix = (a, b, e) => a + (b - a) * e;
G.words = CFG.words;
GK.href = id => CFG.issue.replace('{id}', id);

const WHOLE = 1.3;          /* 이보다 다가가면 「두 주 전체」를 보는 것이 아니다 — 글을 걷고 「전체 보기」를 세운다 */
const CLOSE = 1.9;          /* 폰에서 이만큼 다가가야 손가락으로 점을 하나씩 고를 수 있다. river_layout.js 가 이슈의 이름을 세우는 배율과 같다 */
const GAP = 100;            /* 벌어지는 동안 프레임이 이만큼 비면 움직임을 그만두고 바로 바꾼다(ms) */
const BOTTOM_ROW = 56;      /* 폰의 아래 단추 줄(44px)과 그 밑의 틈(BELOW). river.css 와 같다 */
const BELOW = 12;
const AXIS = 34;            /* 눕힌 그림의 날 이름 띠의 높이 */
const OLD_DAYS = 5;         /* 목록 머리의 「닷새 이상 된 것」 */
const SLOW = 250;           /* 이만큼 답이 없으면 읽는 중이라고 말한다(ms) */
const GIVE_UP = 20000;      /* 이만큼 답이 없으면 못 읽은 것이다(ms) */
const OLD = 30000;          /* 보고 있는 답이 이보다 묵었으면 화면이 다시 보일 때 새로 받는다(ms) */
const REST = 600;           /* 그림이 서고 이만큼 가만히 있으면 옆 두 주를 미리 받는다(ms) */
const CALM = 400;           /* 손가락이 떨어지고 목록, 카드의 굴림이 이만큼 멎어야 묵은 답을 간다(ms) */

/* ── 지금 그림 ────────────────────────────────────────────────────── */
let shownAnswer = null;               /* 지금 그린 답. 첫 답을 못 읽었으면 null */
let model = null, plan = null;        /* plan 은 다 옮긴 뒤의 자리다 */
let flow = null;                      /* 벌어지는 동안의 자리 {…plan, moving}, 멎어 있으면 null */
let day = -1, listOn = false;         /* 벌린 날의 차례, 안 끝난 목록을 폈나. 둘이 함께 켜지지 않는다 */
let me = -1, lit = null;              /* 고른 이슈와 그 길(RL.trail) */
let hot = -1, spot = -1;              /* 마우스를 올린 이슈, 목록이 가리키는 날 */
let spots = {}, near = null;          /* 번호 → 자리(누름과 화살표가 읽는다), 가까운 점 찾기 */
let named = [], litNamed = [];        /* 지금 그려진 이름 — 누르면 그 이슈다 */
let wanted = null;                    /* 무대의 크기를 알기 전에 정해진 볼 자리 */
let pending = null;                   /* 받는 중인 두 주 {how, stop, timer, slow} */
let swapping = false;                 /* 다른 답으로 가느라 카드와 층을 닫는 중 — 닫힘이 옛 그림을 다시 그리지 않는다 */
const shown = () => flow || plan;

/* ── 틀과 단추 ────────────────────────────────────────────────────── */
root.querySelectorAll('.rv-msg').forEach(e => e.remove());
fillDown();   /* 무대가 서기 전에 — 뒤에 키우면 주소에서 온 자리가 그만큼 밀린다 */
const F = GK.frame(root, {label: '최근 2주 그림', find: askFind, onFind: found});
/* 마우스로 눌렀으면 초점을 그림에 돌려준다 — 이어서 화살표로 옮길 수 있게 */
const thenPicture = act => e => {
  act();
  if (e.detail) F.host.focus({preventScroll: true});
};
const mark = state => el('i', {class: 'rv-mark', 'data-s': state, 'aria-hidden': 'true'});
const actions = Object.fromEntries([...root.querySelectorAll('[data-pact]')].map(b => [b.getAttribute('data-pact'), b]));
actions['rv-find'].onclick = () => F.find();
actions['rv-fit'].onclick = thenPicture(whole);
/* 둘은 읽은 답이 정한다(dress) — 그전에는, 그리고 못 읽었으면 안 보인다 */
const openButton = el('button', {type: 'button', class: 'gk-tool rv-open', title: '안 끝난 이슈 목록', onclick: toggleList, hidden: true});
const allDone = el('span', {class: 'gk-tool rv-done', hidden: true}, GK.icon('check_circle'), '모두 끝남');
/* 폰에서 하루를 벌렸거나 다가갔을 때 「안 끝난」 자리에 선다. 데스크톱은 늘 서 있는 `rv-fit` 이 있다 */
const backButton = el('button', {type: 'button', class: 'gk-tool rv-all', onclick: whole}, GK.icon('crop_original'), '전체 보기');
/* 지난 두 주에서만 선다 */
const nowButton = el('button', {type: 'button', class: 'gk-tool rv-now', hidden: true, onclick: thenPicture(() => go({name: '최근 2주', from: 'now', values: kept}))}, '최근 2주로');
/* 앞뒤로 가는 단추 둘. 두 주를 옮기고, 폰에서 하루를 벌렸으면 하루를 옮긴다(dressSteps 가 이름을 바꾼다). 아이콘은 선 그림의 것이고 누운 그림에서는 river.css 가 돌린다 */
const stepButton = (by, icon) => el('button', {type: 'button', class: 'gk-tool', onclick: thenPicture(() => { if (byDay()) step(by); else weeks(by); }),
  onpointerenter: () => expect(by), onfocus: () => expect(by)}, GK.icon(icon));
const sooner = stepButton(-1, 'expand_more'), later = stepButton(1, 'expand_less');
F.tools.append(openButton, allDone, backButton, nowButton, el('div', {class: 'rv-steps'}, sooner, later), ...Object.values(actions));

const legend = el('p', {class: 'rv-key'},
  el('span', {}, el('i', {class: 'rv-band'}), '두께는 새 이슈 수, 짙은 띠는 큰 갈래'),
  el('span', {}, el('i', {class: 'rv-big'}), '큰 점은 이어진 이슈가 많은 것'),
  el('span', {}, mark('open'), `${CFG.words.open}, ${CFG.words.hold}`, mark('doing'), CFG.words.doing));
const dayBox = el('p', {class: 'rv-day'}), empty = el('div', {class: 'rv-none', hidden: true});
const rows = el('div', {class: 'rv-rows'}), listHead = el('div');
const listBox = el('section', {class: 'rv-list', 'aria-label': '안 끝난 이슈'},
  el('header', {}, listHead, el('button', {type: 'button', class: 'gk-tool', 'aria-label': '목록 닫기', title: '목록 닫기 (Esc)', onclick: () => fold.close()},
    GK.icon('close'))), rows);
const noteText = el('span'), retryButton = el('button', {type: 'button', class: 'gk-tool'}, '다시 읽기');
const noteBox = el('div', {class: 'rv-note', hidden: true}, noteText, retryButton);
F.main.append(dayBox, listBox, empty, noteBox);
/* 그림 위 한 줄. retry 를 주면 「다시 읽기」가 선다. 글이 비면 걷는다 */
function tell(s, retry) {
  noteBox.hidden = !s;
  noteText.textContent = s || '';
  retryButton.hidden = !retry;
  retryButton.onclick = retry || null;
  forgetSeats();
  if (s) F.say(s);
}

/* 벌린 하루와 편 목록은 같은 층이다 — 하나를 켜면 하나가 꺼지고, 뒤로나 Esc 한 번에 두 주 전체로 온다 */
const fold = GK.layer({stay: true, el: listBox, onClose() { if (!swapping) turn(-1, false); }});

async function askFind(q) {
  const url = new URL(CFG.data, location.href);
  url.searchParams.set('find', q);
  const r = await fetch(url, {cache: 'no-store'}), got = r.ok ? await r.json() : null;
  if (!got || !got.ok) throw new Error('이슈를 못 찾았다');
  return got.hits;
}
/* 찾기에서 고른 이슈, 카드의 「어디서 나왔나」. 이 그림에 없으면 그 이슈가 난 두 주로 옮겨 가서 고른다 */
function found(id) {
  if (model && model.get(id)) pick(id, true); else go({name: `#${id} 이슈가 난 두 주`, holding: id, values: () => ({i: id})});
}

/* ── 글자 ─────────────────────────────────────────────────────────── */
/* 재는 캔버스도 문서에 붙인다. 떼어 둔 캔버스는 문서의 언어(`lang`)를 몰라 그리는 것과 다른 글꼴로 잰다 */
const ruler = el('canvas', {hidden: true}), pencil = ruler.getContext('2d');
root.append(ruler);
let text = null, ink = null;
function sharpen() {   /* 글꼴, 글자 크기, 색이 바뀌면 재 둔 폭과 읽어 둔 물빛을 버린다 */
  text = RL.text((s, px, weight) => {
    pencil.font = GK.font(px, weight);
    return pencil.measureText(s).width;
  });
  const css = getComputedStyle(root), read = name => css.getPropertyValue(name).trim();
  ink = {water: read('--rv-water'), stem: read('--rv-stem')};
}
sharpen();

/* ── 자리 ─────────────────────────────────────────────────────────── */
const plans = new Map();   /* 한 두 주와 한 화면 크기에서 하루마다 한 번만 셈한다 */
/* 두 주 전체에서 아래 단추가 차지하는 높이(px). 지난 두 주는 「최근 2주로」가 더 서서, 좁은 폰이나 큰 글자에서는 두 줄이 된다 */
function bottomRows() {
  const near = F.main.hasAttribute('data-near');
  F.main.toggleAttribute('data-near', false);   /* 다가갔을 때의 단추 줄은 짧다 */
  const high = F.tools.offsetHeight + BELOW;
  F.main.toggleAttribute('data-near', near);
  return Math.max(BOTTOM_ROW, high);
}
function planOf(dayAt, list) {
  const key = [dayAt, list].join(), touch = GK.phone(), head = dayAt >= 0 ? dayBox : F.cap;   /* 그림 위의 글: 벌린 날이면 그날의 머리, 아니면 첫 줄 */
  const drop = list ? 0 : F.below(head, true);   /* 단추 줄 밑으로 내려선 만큼 그림도 내려 선다. 머리의 글은 날마다 다르니, 셈해 둔 짜임이 있어도 글은 다시 세운다 */
  const oneLine = on => dayBox.toggleAttribute('data-one', on);
  if (!plans.has(key)) {
    const uz = GK.uz();
    const foot = !touch ? 0 : dayAt >= 0 ? BOTTOM_ROW : bottomRows();
    const make = () => RL.layout(model, {w: S.w / uz, h: S.h / uz, touch, top: touch ? head.offsetHeight / uz : 0, drop: drop / uz, foot: foot / uz, right: covered / uz},
      {day: dayAt, list});
    oneLine(false);
    let made = make();
    if (made.squeezed) {   /* 머리를 두 줄로 두면 그날이 너무 낮다 — 한 줄로 적고 다시 잰다 */
      oneLine(true);
      made = {...make(), oneLine: true};
    }
    plans.set(key, made);
  }
  const made = plans.get(key);
  oneLine(!!made.oneLine);
  forgetSeats();
  return made;
}
function settle(next) {
  flow = null;
  plan = next;
  root.toggleAttribute('data-sheet', plan.standing);   /* 목록이 바닥 판인가 옆 판인가 — 셈이 자리를 비운 쪽을 river.css 가 따른다 */
  spots = Object.fromEntries(plan.at);
  near = GK.index(spots, model.main === null ? model.ids : [...model.ids, model.main]);
}
/* 화면에 선 그림에서 새 그림으로 — 모든 점과 물길이 옛 자리에서 새 자리로 흐른다 */
function flowTo(next, ms) {
  const from = shown();
  if (!from || ms <= 0 || GK.reduced() || from.standing !== next.standing || from.w !== next.w || from.h !== next.h || !model.ids.length) {
    settle(next);
    S.repaint();
    return;
  }
  const copy = list => list.map(one => ({...one, pts: new Float32Array(one.pts)}));
  const mine = {...next, links: copy(next.links), water: copy(next.water), at: new Map(), r: new Map()}, started = performance.now();
  let last = started;
  plan = next;
  flow = mine;
  named = [];
  litNamed = [];
  const point = (a, b, e) => [mix(a[0], b[0], e), mix(a[1], b[1], e)];
  const blend = e => {
    mine.pos = t => mix(from.pos(t), next.pos(t), e);
    mine.near = mix(from.near, next.near, e);
    mine.trunk = {...next.trunk, from: point(from.trunk.from, next.trunk.from, e), to: point(from.trunk.to, next.trunk.to, e)};
    for (const [id, to] of next.at) {
      mine.at.set(id, point(from.at.get(id), to, e));
      mine.r.set(id, mix(from.r.get(id), next.r.get(id), e));
    }
    for (const part of ['links', 'water']) {
      mine[part].forEach(({pts}, i) => {
        const a = from[part][i].pts, b = next[part][i].pts;
        for (let j = 0; j < pts.length; j++) pts[j] = mix(a[j], b[j], e);
      });
    }
  };
  const move = () => {
    if (flow !== mine) return;
    const now = performance.now(), x = (now - started) / ms;
    if (x >= 1 || now - last > GAP) settle(next);
    else {
      last = now;
      blend(GK.ease(x));
      requestAnimationFrame(move);
    }
    S.repaint();
  };
  move();
}

const toStage = ([x, y, k]) => ({x: x * GK.uz(), y: y * GK.uz(), k});
const isWhole = () => day < 0 && !listOn && S.cam.k < WHOLE;
/* 이름이 비켜 설 것들의 화면 자리(셈의 단위). 첫 줄은 걷혀 있어도 센다 — 손을 떼면 그 자리에 돌아온다 */
let seats = null;
const forgetSeats = () => { seats = null; };
function readSeats() {
  if (seats) return seats;
  const uz = GK.uz(), base = F.host.getBoundingClientRect(), blocks = [], tools = [...F.tools.children];
  for (const e of [...tools, F.cap, legend, dayBox, noteBox, D.querySelector('.fabmain')]) {
    if (!e) continue;
    const r = e.getBoundingClientRect();
    if (r.width && r.height) blocks.push({cap: e === F.cap || e === legend, x: (r.left - base.left - 4) / uz, y: (r.top - base.top - 2) / uz, w: (r.width + 8) / uz, h: (r.height + 4) / uz});
  }
  seats = {blocks, top: day >= 0 && GK.phone() ? dayBox.offsetHeight / uz : 0, foot: plan && plan.standing ? (BOTTOM_ROW + 8) / uz : 0};
  return seats;
}
/* 바탕은 화면보다 넓게 그린다. `margin` 은 그 판에서 화면이 시작하는 자리다 */
function paneOf(v) {
  const uz = GK.uz(), i = S.insets, dx = v.clip.x0 - i.l, dy = v.clip.y0 - i.t, {blocks, top, foot} = readSeats();
  const insets = Object.fromEntries(Object.entries(i).map(([side, px]) => [side, px / uz]));
  return {w: S.w / uz, h: S.h / uz, k: v.k, ox: (v.ox - dx) / uz, oy: (v.oy - dy) / uz, insets, top, foot,
    margin: [dx / uz, dy / uz], blocks: isWhole() ? blocks : blocks.filter(b => !b.cap)};
}

/* ── 무대 ─────────────────────────────────────────────────────────── */
const S = GK.Stage(F.host, {
  bounds: {x0: 0, y0: 0, x1: 400, y1: 400}, pad: 0, min: 1, max: 12, clamp: 'edge', draw, over,
  hit: pointUnder,
  onTap: tapped,
  onHover: hover,
  onCamera() {
    remember();
    sync();
  },
  onRest() {
    if (!plan) return;   /* 무대를 짓는 도중에도 온다 — S 도 아직 없다 */
    keep();
    sync();
  },
});

/* ── 그리기 ── 캔버스를 uz 배로 키우고 셈의 자리로 그린다 ─────────── */
function brush(ctx, v) {
  const uz = GK.uz(), ox = v.ox / uz, oy = v.oy / uz;
  ctx.scale(uz, uz);
  ctx.lineCap = ctx.lineJoin = 'round';
  return {ctx, T: v.T, k: v.k, w: v.w / uz, h: v.h / uz, x: at => at * v.k + ox, y: at => at * v.k + oy, see: shown()};
}
function trace({ctx, x, y}, pts) {
  ctx.beginPath();
  ctx.moveTo(x(pts[0]), y(pts[1]));
  for (let i = 2; i < pts.length; i += 2) ctx.lineTo(x(pts[i]), y(pts[i + 1]));
}
function disc(ctx, x, y, r) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 7);
}
/* 시간 축의 a~b 를 화면 끝에서 끝까지 채운다 */
function fillSpan({ctx, w, h, see}, a, b) {
  if (b <= a) return;
  if (see.standing) ctx.fillRect(0, a, w, b - a); else ctx.fillRect(a, 0, b - a, h);
}
/* 하루의 칸이 화면에서 시작하고 끝나는 자리 */
function spanOf(g, i) {
  const place = g.see.standing ? g.y : g.x, ends = [i, Math.min(i + 1, model.end)].map(t => place(g.see.pos(t)));
  return [Math.min(...ends), Math.max(...ends)];
}

function* draw(ctx, v) {
  if (!model || !plan || !model.ids.length) return;
  const g = brush(ctx, v), calm = !flow;
  drawDays(g);
  if (g.see.day >= 0) drawBand(g, g.see.day);
  drawWater(g);
  if (calm) yield;
  drawLinks(g);
  if (calm) yield;
  drawTrunk(g, ink.stem);
  let count = 0;
  for (const id of g.see.order) {
    const [px, py] = g.see.at.get(id), x = g.x(px), y = g.y(py);
    if (x < -24 || y < -24 || x > g.w + 24 || y > g.h + 24) continue;
    ctx.globalAlpha = g.see.list && !model.get(id).open ? .2 : 1;
    drawDot(g, id);
    if (calm && ++count % 280 === 0) yield;
  }
  ctx.globalAlpha = 1;
  if (g.see.day >= 0) {   /* 벌리지 않은 날은 물 밑으로 */
    const [lo, hi] = spanOf(g, g.see.day);
    ctx.globalAlpha = g.T.dark ? .58 : .62;
    ctx.fillStyle = g.T.bg;
    fillSpan(g, 0, lo);
    fillSpan(g, hi, g.see.standing ? g.h : g.w);
    ctx.globalAlpha = 1;
  }
  if (!calm || v.under) return;
  yield;
  if (me >= 0) {   /* 고른 이슈가 있으면 이름은 위의 판이 적는다 */
    named = [];
    return;
  }
  const pane = paneOf(v), got = RL.names(model, plan, pane, text, {blocks: pane.blocks});
  named = got.names;
  ctx.translate(...pane.margin);
  got.sides.forEach(side => drawSide(g, side));
  drawNames(g, named);
}
function drawDays(g) {
  const {ctx, see} = g;
  ctx.strokeStyle = g.T.border;
  ctx.lineWidth = 1;
  ctx.globalAlpha = .7;
  ctx.beginPath();
  for (const {i} of model.days) {
    const line = Math.round((see.standing ? g.y : g.x)(see.pos(i))) + .5;
    if (see.standing) {
      ctx.moveTo(0, line);
      ctx.lineTo(g.w, line);
    } else {
      ctx.moveTo(line, 0);
      ctx.lineTo(line, g.h);
    }
  }
  ctx.stroke();
  ctx.globalAlpha = 1;
}
/* 벌린 날이나 목록이 가리키는 날의 띠 */
function drawBand(g, i) {
  const {ctx, T} = g, [lo, hi] = spanOf(g, i);
  ctx.fillStyle = T.accent;
  ctx.globalAlpha = T.dark ? .13 : .07;
  fillSpan(g, lo, hi);
  ctx.globalAlpha = .55;
  for (const edge of [lo, hi]) fillSpan(g, edge - .5, edge + .5);
  ctx.globalAlpha = 1;
}
function drawWater(g) {
  const {ctx, T, see} = g;
  ctx.fillStyle = ink.water;
  for (const {pts, family} of see.water) {
    ctx.globalAlpha = (family ? .2 : T.dark ? .15 : .13) * (see.list ? .6 : 1);
    trace(g, pts);
    ctx.closePath();
    ctx.fill();
  }
  ctx.globalAlpha = 1;
}
function drawLinks(g) {
  const {ctx, T, see} = g, strength = ({big, stem}) => big ? .6 : stem ? T.dark ? .26 : .24 : T.dark ? .4 : .36;
  ctx.strokeStyle = ink.stem;
  for (const link of see.links) {
    ctx.globalAlpha = strength(link) * (see.list ? .35 : 1);
    ctx.lineWidth = (link.big ? 1.6 : 1.1) * Math.pow(g.k, .4);
    trace(g, link.pts);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}
/* 가운데 줄 — 이 줄에서 뻗은 것이 조수에게 한 말에서 난 이슈다. 그런 이슈가 없는 두 주에서는 물가를 그은 가는 줄일 뿐이다 */
function drawTrunk({ctx, T, k, x, y, see}, color) {
  const {from, to, thin} = see.trunk;
  ctx.strokeStyle = thin ? T.controlBorder : color;
  ctx.lineWidth = thin ? 1 : (see.standing ? 3 : 4) * Math.pow(k, .4);
  ctx.beginPath();
  ctx.moveTo(x(from[0]), y(from[1]));
  ctx.lineTo(x(to[0]), y(to[1]));
  ctx.stroke();
  if (thin) return;
  disc(ctx, x(to[0]), y(to[1]), see.r.get(model.main) || 6);
  ctx.fillStyle = T.surface;
  ctx.fill();
  ctx.lineWidth = 2.4;
  ctx.stroke();
}
const radius = (g, id) => RL.radius(g.see, id, g.k);
function drawDot(g, id) {
  const {ctx, T, see} = g, r = radius(g, id), [px, py] = see.at.get(id), x = g.x(px), y = g.y(py), {open, deg} = model.get(id);
  if (open) {   /* 무리와 점 사이에 바탕색 한 겹 — 짙은 띠 위에서도 주황이 선다 */
    const alpha = ctx.globalAlpha;
    ctx.globalAlpha = alpha * .24;
    ctx.fillStyle = T.live;
    disc(ctx, x, y, r + halo(see));
    ctx.fill();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = T.bg;
    disc(ctx, x, y, r + 1.8);
    ctx.fill();
    GK.live(ctx, x, y, r, G.state(id) === 'doing', {halo: 0, width: clamp(r * .36, 1.5, 3)});
    return;
  }
  disc(ctx, x, y, r);
  ctx.fillStyle = GK.ramp(Math.max(T.dark ? .16 : 0, Math.sqrt(Math.min(42, deg) / 42)));
  ctx.fill();
  ctx.lineWidth = r > 3.4 ? .9 : .6;
  ctx.strokeStyle = T.rim;
  ctx.stroke();
}
const halo = see => see.standing ? 3.6 : 4.6;   /* 안 끝난 점을 두른 무리의 너비 */

/* 줄 위에서도 읽히게 바탕색을 두른다 */
function write({ctx, T}, s, x, y, font, color) {
  ctx.font = GK.font(...font);
  ctx.textBaseline = 'middle';
  ctx.strokeStyle = T.bg;
  ctx.lineWidth = 4;
  ctx.strokeText(s, x, y);
  ctx.fillStyle = color;
  ctx.fillText(s, x, y);
}
function drawSide(g, {rows: lines, count, x, y, w, right}) {
  const edge = right ? x + w : x;
  g.ctx.textAlign = right ? 'right' : 'left';
  lines.forEach((s, i) => write(g, s, edge, y + 10 + 20 * i, SIDE, g.T.text));
  write(g, count, edge, y + 8 + 20 * lines.length, SMALL, g.T.muted);
}
function drawNames(g, names) {
  const {ctx, T, see} = g;
  for (const {id, tie} of names) {
    if (!tie) continue;
    const [[x, y], [ex, ey]] = tie, angle = Math.atan2(ey - y, ex - x), r = radius(g, id) + (model.get(id).open ? halo(see) : 0);
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(angle) * r, y + Math.sin(angle) * r);
    ctx.lineTo(ex, ey);
    for (const [color, width] of [[T.bg, 3], [T.muted, 1]]) {
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.stroke();
    }
  }
  ctx.textAlign = 'left';
  for (const {lines, x, y} of names) lines.forEach((s, i) => write(g, s, x, y + LINE * (i + .5), NAME, T.text));
}

function over(ctx, v) {
  if (!model || !plan || !model.ids.length) return false;
  ctx.save();
  const g = brush(ctx, v), pane = paneOf(v);
  if (listOn && spot >= 0 && !flow) drawBand(g, spot);
  if (me >= 0) drawTrail(g, pane);
  drawAxis(g, pane);
  if (hot >= 0 && hot !== me && !flow && spots[hot]) drawTag(g, hot);
  ctx.restore();
  return undefined;   /* false 는 판을 치운다는 뜻이다 */
}
/* 고른 이슈의 줄기 — 나머지를 물 밑으로 가라앉히고 온 길과 간 길만 띄운다 */
function drawTrail(g, pane) {
  const {ctx, T, see} = g, {family} = model.get(me);
  ctx.globalAlpha = T.dark ? .76 : .8;
  ctx.fillStyle = T.bg;
  ctx.fillRect(0, 0, g.w, g.h);
  const own = family && see.water.find(w => w.family === family);
  if (own) {
    ctx.globalAlpha = .14;
    ctx.fillStyle = ink.water;
    trace(g, own.pts);
    ctx.closePath();
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (lit.trunk) drawTrunk(g, T.accent);
  ctx.strokeStyle = T.accent;
  if (lit.outside && !flow) {   /* 그림 밖의 이슈에서 난 갈래 — 처음 쪽 끝에서 이어져 온다 */
    ctx.globalAlpha = .9;
    ctx.setLineDash([2, 6]);
    ctx.lineWidth = 2;
    trace(g, plan.origin(lit.root));
    ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.globalAlpha = lit.whole ? .42 : .85;
  ctx.lineWidth = lit.whole ? 1.2 : 1.8;
  for (const link of see.links) {
    if (!lit.ids.has(link.id) || !(link.stem || lit.ids.has(link.from))) continue;
    trace(g, link.pts);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  for (const id of see.order) if (lit.ids.has(id)) drawDot(g, id);
  const [x, y] = see.at.get(me);
  disc(ctx, g.x(x), g.y(y), radius(g, me) + 4);
  ctx.strokeStyle = T.accent;
  ctx.lineWidth = 2.5;
  ctx.stroke();
  if (flow) return;
  litNamed = RL.names(model, plan, pane, text, {chosen: me, blocks: pane.blocks}).names;
  drawNames(g, litNamed);
}
function drawAxis(g, pane) {
  const {ctx, T, see} = g, {standing, list} = see, band = standing ? see.near - 6 : AXIS;
  ctx.globalAlpha = .92;
  ctx.fillStyle = T.bg;
  if (standing) ctx.fillRect(0, 0, band, g.h); else ctx.fillRect(0, g.h - band, g.w, band);
  ctx.globalAlpha = 1;
  ctx.textBaseline = 'middle';
  const say = (s, x, y, color, weight, align) => {
    ctx.font = GK.font(12, weight);
    ctx.textAlign = align;
    ctx.fillStyle = color;
    ctx.fillText(s, x, y);
  };
  for (const m of RL.axis(model, see, pane, text, {spot: list ? spot : -1})) {
    const two = m.tall && !list;
    if (m.on) {
      ctx.fillStyle = T.accent;
      ctx.beginPath();
      if (standing) ctx.roundRect(4, m.at - (two ? 17 : 9), band - 2, two ? 34 : 18, 8); else ctx.roundRect(m.at - m.wide / 2, g.h - 33, m.wide, 32, 8);
      ctx.fill();
    }
    const nameInk = m.on ? T.accentInk : m.quiet ? T.muted : T.text, countInk = m.on ? T.accentInk : list ? T.liveInk : T.muted, weight = m.strong ? 600 : 400;
    if (!standing) {
      say(m.name, m.at, g.h - 24, nameInk, weight, 'center');
      say(m.count, m.at, g.h - 9, countInk, weight, 'center');
    } else if (list) {
      say(m.name, 8, m.at, nameInk, weight, 'left');
      say(m.count, band - 2, m.at, countInk, 600, 'right');
    } else {
      say(m.name, 9, two ? m.at - 7 : m.at, nameInk, weight, 'left');
      if (two) say(m.count, 9, m.at + 8, countInk, weight, 'left');
    }
    for (const hour of m.hours) say(hour.text, standing ? 9 : hour.at, standing ? hour.at : g.h - 16, T.muted, 400, standing ? 'left' : 'center');
  }
}
/* 마우스를 올린 점의 이름 */
function drawTag(g, id) {
  const {ctx, T} = g, [px, py] = spots[id], x = g.x(px), y = g.y(py), r = radius(g, id), edge = g.w - S.insets.r / GK.uz();
  const lines = text.wrap(id === model.main ? '조수' : model.get(id).name, BOLD, 240, 2);
  const w = Math.max(...lines.map(s => text.wide(s, BOLD))) + 16, h = lines.length * LINE + 8, away = r + 8;
  const from = g.see.standing ? g.see.near : 4;   /* 날 이름을 덮지 않는다 */
  const left = clamp(x + away + w > edge ? x - away - w : x + away, from, Math.max(from, edge - w - 4)), top = clamp(y - h / 2, 4, g.h - h - AXIS - 4);
  disc(ctx, x, y, r + 3);
  ctx.strokeStyle = T.accent;
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.fillStyle = T.surface;
  ctx.strokeStyle = T.border;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.roundRect(left, top, w, h, 8);
  ctx.fill();
  ctx.stroke();
  ctx.font = GK.font(...BOLD);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = T.text;
  lines.forEach((s, i) => ctx.fillText(s, left + 8, top + 12 + i * LINE));
}

/* ── 누르기 ───────────────────────────────────────────────────────── */
/* 날 이름의 띠(화면 px). 거기서는 점이 아니라 날이다 */
const inAxis = (px, py) => {
  const uz = GK.uz();
  return plan.standing ? px < (plan.near - 4) * uz : py > S.h - AXIS * uz;
};
/* 폰의 첫 그림. 점이 손가락보다 작고 촘촘해 짐작해 고르지 않는다 */
const isCrowded = () => GK.phone() && me < 0 && day < 0 && S.cam.k < CLOSE;
/* 셈의 자리 (x, y) 에서 reach 안에 있는 이름 가운데 가장 가까운 것 */
const awayFrom = (box, x, y) => Math.hypot(Math.max(box.x0 - x, 0, x - box.x1), Math.max(box.y0 - y, 0, y - box.y1));
function nameAt(x, y, reach) {
  let best = -1, least = Infinity;
  for (const {id, box} of me >= 0 ? litNamed : named) {
    const away = awayFrom(box, x, y);
    if (away <= reach && away < least) {
      least = away;
      best = id;
    }
  }
  return best;
}
/* 폰의 첫 그림에서 손가락 밑의 것. 점이 이름 글자보다 가까우면 누른 것은 그 점이라, 이름이 서 있는 점만 그 이슈고(이름이 줄로 이어져 멀리 서도) 아니면 날이다.
   글자가 어느 점보다 가까우면 그 이름이다 */
function underFinger(x, y, reach) {
  const id = nameAt(x, y, reach), k = S.cam.k, text = id < 0 ? Infinity : awayFrom(named.find(n => n.id === id).box, x, y);
  const has = other => named.some(n => n.id === other);
  let dot = -1, least = Infinity;
  for (const [other, [px, py]] of plan.at) {
    const r = RL.radius(plan, other, k), away = Math.hypot(px - x, py - y) - (has(other) ? 1 / k : 0);   /* 겹쳐 선 점끼리는 이름이 선 쪽이다 */
    const edge = Math.max(away - (r + (model.get(other).open ? halo(plan) : 0)) / k, 0);   /* 그려진 점의 가장자리까지 */
    if (r && away < least && edge < text && edge <= reach) {
      least = away;
      dot = other;
    }
  }
  return dot < 0 ? id : has(dot) ? dot : -1;
}
/* 누른 자리의 이슈, 없으면 -1. 차례가 약속이다(설계 4.5): 벌린 하루의 손가락 밑 점, 이름 글자 위, 손가락 밑의 점, 이름 곁, 가까운 점.
   이름 곁을 점보다 먼저 보면 곁에 선 점을 눌러도 그 이름의 이슈가 열린다 */
function pointUnder(wx, wy, tol) {
  if (!plan || flow || !model.ids.length || inAxis(...S.toScreen(wx, wy))) return -1;
  const uz = GK.uz(), k = S.cam.k, x = wx / uz, y = wy / uz, reach = tol / uz, slop = GK.phone() ? 10 : 2;
  const isLit = id => lit.ids.has(id), inDay = id => model.get(id).day === day, isOpen = id => id !== model.main && model.get(id).open;
  const mine = me >= 0 ? isLit : day >= 0 ? inDay : listOn ? isOpen : () => true;
  const first = ways => {
    for (const way of ways) {
      const id = way();
      if (id >= 0) return id;
    }
    return -1;
  };
  if (isCrowded()) {   /* 이름과, 안 끝난 점의 제 자리만 그 이슈다. 나머지는 날이다 */
    const own = () => {
      const id = near.nearest(x, y, 14 / k, isOpen);
      return id >= 0 && Math.hypot(spots[id][0] - x, spots[id][1] - y) * k <= RL.radius(plan, id, k) + halo(plan) ? id : -1;
    };
    return first([() => nameAt(x, y, 0), own, () => underFinger(x, y, slop / k)]);
  }
  return first([
    () => day >= 0 ? near.nearest(x, y, 10 / k, id => inDay(id) && (me < 0 || isLit(id))) : -1,
    () => nameAt(x, y, 0),
    () => near.nearest(x, y, (GK.phone() ? 10 : 8) / k, mine),
    () => nameAt(x, y, slop / k),
    () => near.nearest(x, y, reach, mine),
    () => me < 0 && day >= 0 && day === model.days.length - 1 ? near.nearest(x, y, reach, id => id === model.main) : -1,
  ]);
}
function tapped(id, p) {
  if (!plan || flow || !model.ids.length) return;
  if (id >= 0) {
    pick(id);
    return;
  }
  if (me >= 0) {
    GK.card.close();
    return;
  }
  const uz = GK.uz(), at = plan.dayAt(p.wx / uz, p.wy / uz);
  if (listOn) showDay(at);
  else if (at !== day && (isCrowded() || S.cam.k < WHOLE || inAxis(p.x, p.y))) turn(at, false);
}
function hover(id) {
  if (hot === id) return;
  hot = id;
  S.repaintOver();
}

/* ── 하루, 목록, 전체 ─────────────────────────────────────────────── */
/* 하루를 벌리거나(nextDay) 안 끝난 목록을 펴거나(nextList) 둘 다 접는다 */
function turn(nextDay, nextList) {
  abandon();   /* 나중에 한 일이 이긴다 */
  if (GK.card.k >= 0) GK.card.close();
  day = nextDay;
  listOn = nextList;
  hot = -1;
  if (day >= 0 || listOn) fold.open();
  GK.state.set({d: day >= 0 ? model.days[day].date : null, open: listOn ? 1 : null});
  face();
  if (!S.w || !S.h) return;   /* 가려진 면에서 접혔다 — 크기가 서면 stand 가 그린다 */
  S.fit(null, 0, K.gkMove);
  flowTo(planOf(day, listOn), K.gkMove);
  sync();
  F.say(listOn ? `안 끝난 이슈 ${model.nOpen}개, 오래된 것부터` : day >= 0 ? dayBox.textContent : '두 주 전체');
  if (listOn && !GK.phone()) {
    const row = rows.querySelector('button');
    if (row) row.focus({preventScroll: true});
  }
}
function toggleList() {
  if (listOn) fold.close(); else if (model && model.opens.length) turn(-1, true);
}
function whole() {
  if (!plan) return;
  if (fold.isOpen()) fold.close();
  else {
    GK.card.close();
    S.fit();
  }
}
/* 하루씩 옮긴다. 벌린 날이 없으면 끝에서 시작하고, 끝 날을 넘으면 옆 두 주의 끝 날이 벌어진다. 빈 두 주는 벌릴 날이 없으니 바로 넘어간다 */
function step(by) {
  if (pending && pending.how.days) {   /* 넘어가는 중이다 — 더 누른 만큼 더 가고, 되돌아온 만큼 덜 간다 */
    crossDays(pending.how.days + by);
    return;
  }
  const last = model.days.length - 1, next = day < 0 ? by > 0 ? 0 : last : day + by;
  if (model.ids.length && next >= 0 && next <= last) {
    turn(next, false);
    if (next === (by < 0 ? 0 : last)) expect(by);
  } else crossDays(by);
}
const byDay = () => day >= 0 && GK.phone();   /* 둥근 단추가 하루를 옮기나. 데스크톱의 하루는 화살표 키가 옮긴다 */
/* 앞뒤 단추의 이름과, 더 갈 데가 있나. `disabled` 를 걸지 않는다 — 누른 단추가 꺼지면 초점이 사라지고 화면 낭독기가 까닭을 못 읽는다 */
function dressSteps() {
  if (!model) return;
  const daily = byDay();
  for (const [button, by, side, name] of [[sooner, -1, 'prev', daily ? '앞 날' : '앞 두 주'], [later, 1, 'next', daily ? '다음 날' : '뒤 두 주']]) {
    const inside = daily && day + by >= 0 && day + by < model.days.length, can = inside || !!shownAnswer[side];
    button.setAttribute('aria-label', name);
    button.setAttribute('aria-disabled', String(!can));
    button.title = can ? name : NO_MORE[side];
  }
}
/* 짜임이 바뀌면 그림 둘레의 글과 단추도 바뀐다 */
function face() {
  F.main.setAttribute('data-mode', !model || !model.ids.length ? 'none' : listOn ? 'list' : day >= 0 ? 'day' : 'whole');
  openButton.setAttribute('aria-pressed', String(listOn));
  if (day >= 0) {
    const d = model.days[day], left = d.open ? [el('em', {}, `안 끝난 ${d.open}개`)] : [];
    const parts = model.nTalk ? [`조수에게 한 말에서 ${d.talk}개, 조수 밖에서 ${d.out}개`, ...left] : left;
    dayBox.replaceChildren(el('b', {}, `${d.long}, 새 이슈 ${d.n}개`), ...parts.flatMap((part, i) => i ? [', ', part] : [part]));
  }
  dressSteps();
  if (listOn && spot < 0) spot = model.list.length ? model.list[0].day : -1;
  forgetSeats();
}
/* 다가가거나 고르면 첫 줄과 범례를 걷고, 두 주 전체로 돌아오면 다시 세운다 */
let closeUp = null;
function sync() {
  if (!plan) return;
  const c = S.cam, uz = GK.uz(), centred = Math.abs(c.x - plan.w * uz / 2) + Math.abs(c.y - plan.h * uz / 2) < 2;
  F.hint(isWhole() && me < 0 && c.k < 1.02 && centred && !fingers);
  if (closeUp !== !isWhole()) {   /* 매 프레임 불린다 */
    closeUp = !isWhole();
    F.main.toggleAttribute('data-near', closeUp);
    forgetSeats();
  }
}
/* 손 — 그림, 목록, 카드 어디든 닿아 있거나 누르고 있으면 묵은 답을 갈지 않는다(swapIn) */
let fingers = 0;   /* 누르고 있는 pointer 의 수 */
F.main.addEventListener('pointerdown', e => { fingers = e.isPrimary ? 1 : fingers + 1; }, true);
for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, () => {
  fingers = Math.max(0, fingers - 1);
  if (!fingers) setTimeout(sync, 60);   /* 떼면서 한 일(날이 벌어졌다)을 보고 정한다 */
}, true);
/* 목록과 카드는 굴리기 시작하면 브라우저가 pointercancel 을 보낸다 — 아직 닿아 있는 손가락은 touch 사건으로 센다 */
const touching = new Set();
let stirredAt = -1e9;   /* 손가락이 떨어졌거나 목록, 카드가 마지막으로 구른 때 */
const stir = () => { stirredAt = performance.now(); };
const lift = e => {
  for (const t of e.changedTouches) touching.delete(t.identifier);
  stir();   /* 뒤따르는 누름과 미끄러져 가는 굴림이 있다 */
};
F.main.addEventListener('touchstart', e => {
  for (const t of e.changedTouches) touching.add(t.identifier);
  /* 닿아 있는 사이에 그 요소가 갈려도 떼는 것은 그 요소가 받는다 */
  for (const type of ['touchend', 'touchcancel']) e.target.addEventListener(type, lift, {passive: true});
}, {capture: true, passive: true});
F.main.addEventListener('scroll', stir, {capture: true, passive: true});
const handsOn = () => fingers > 0 || touching.size > 0 || performance.now() - stirredAt < CALM;

/* ── 고르기 ───────────────────────────────────────────────────────── */
/* 보던 자리를 주소에 남긴다. 고른 이슈가 있으면 1배여도 남긴다(카드만큼 비켜 선 자리다) — 이슈를 열었다가 오면 그 자리다 */
function keep() {
  const c = S.cam, uz = GK.uz();
  GK.state.set({c: me >= 0 || c.k > 1.001 ? [+(c.x / uz).toFixed(1), +(c.y / uz).toFixed(1), +c.k.toPrecision(5)] : null});
}
/* far 면 멀리서 온 것이라(찾기, 카드의 「어디서 나왔나」) 그 점으로 다가간다 */
function pick(id, far) {
  if (!model.get(id)) return;
  abandon();
  if (flow) settle(plan);
  choose(id);
  S.repaint();
  GK.state.set({i: id});
  putCard();
  const row = listOn && rowOf.get(id);
  if (row) rows.scrollTop = row.offsetTop - (rows.clientHeight - row.offsetHeight) / 2;   /* scrollIntoView 는 그림의 틀까지 굴린다 */
  bringIn(!!far, K.gkMove);
  keep();
  sync();
}
function choose(id) {
  me = id;
  lit = id >= 0 ? RL.trail(model, id) : null;
  litNamed = [];
  if (hot === id) hot = -1;
}
function putCard() {
  const up = G.up(me), born = lit.whole ? lit.ids.size - 1 : 0;
  /* 나온 창은 세지 않는 이슈라 갈 두 주가 없다. 그림에 선 창이면 answer.rooms 가 알고, 아니면 한 번 물어 404 를 받고 안다(uncounted) */
  const canGo = up && (model.get(up[0]) || !uncounted.has(up[0]) && !model.rooms.includes(up[0]));
  GK.card(me, {
    stage: S, stay: true, rows: born ? [['이 두 주에 난 이슈', born + '건']] : [],
    links: [{label: '이슈 둘레', href: CFG.around.replace('{id}', me)}],
    onPick: canGo ? found : null,
    onClose() {
      const row = rowOf.get(me);
      choose(-1);
      if (swapping) return;
      if (!pending && retryButton.hidden) tell('');   /* 카드의 이슈를 말하던 한 줄은 카드와 함께 간다. 읽는 중, 못 읽었다는 남는다 */
      clearDay();   /* 비켜 섰던 단추가 돌아온다 */
      GK.state.set({i: null});
      if (!plan) return;
      S.repaint();
      S.fly({...S.cam});   /* 카드만큼 비켜 있던 그림을 울타리 안으로 */
      if (row && listOn && !GK.phone()) row.focus({preventScroll: true});
      keep();
      sync();
    },
  });
  clearDay();
}
/* 카드가 서면 단추 줄이 왼쪽으로 와서 벌린 날의 머리에 닿기도 한다. 그림은 그대로 두고 머리만 비켜 선다 */
function clearDay() {
  if (day >= 0) F.below(dayBox);
  forgetSeats();
}
/* 카드에 안 가린 곳에 온 길과 간 길을 되도록 다 넣는다. 다 안 들어가면 고른 점이 먼저다. 셈은 무대의 px 로 한다 */
function bringIn(far, ms) {
  const uz = GK.uz(), i = S.insets, own = spots[me].map(v => v * uz), {standing} = plan;
  const around = lit.whole ? {x0: own[0], x1: own[0], y0: own[1], y1: own[1]}
    : Object.fromEntries(Object.entries(GK.bounds(spots, [...lit.ids].filter(id => id !== model.main))).map(([side, v]) => [side, v * uz]));
  const room = {x0: i.l + (standing ? plan.near + 12 : 24) * uz, x1: S.w - i.r - 24 * uz,
    y0: i.t + (day >= 0 && standing ? 92 : 28) * uz, y1: S.h - i.b - (standing ? 24 : 58) * uz};
  const fits = Math.min((room.x1 - room.x0) / Math.max(1, around.x1 - around.x0), (room.y1 - room.y0) / Math.max(1, around.y1 - around.y0));
  const k = far && isWhole() ? clamp(fits, 1, 2.4) : S.cam.k;
  const along = (centre, a, z, at, lo, hi, full) => {
    const place = v => (v - centre) * k + full / 2, [from, to] = (z - a) * k <= hi - lo ? [a, z] : [at, at];
    const off = place(from) < lo ? place(from) - lo : place(to) > hi ? place(to) - hi : 0;
    return centre + off / k;
  };
  const x = along(far ? own[0] : S.cam.x, around.x0, around.x1, own[0], room.x0, room.x1, S.w);
  const y = along(far ? own[1] : S.cam.y, around.y0, around.y1, own[1], room.y0, room.y1, S.h);
  if (x !== S.cam.x || y !== S.cam.y || k !== S.cam.k) S.fly({x: x + (i.l - i.r) / 2 / k, y: y + (i.t - i.b) / 2 / k, k}, ms);
}

/* ── 안 끝난 이슈 목록 ────────────────────────────────────────────── */
const rowOf = new Map(), headOf = new Map();   /* 이슈 → 줄, 날 → 그날의 머리 */
function rowFor(id) {
  const point = on => () => hover(on ? id : -1);
  const row = el('button', {type: 'button', 'data-no': id, onclick: () => pick(id), onfocus: point(true), onblur: point(false),
    onpointerenter: e => { if (e.pointerType === 'mouse') hover(id); }, onpointerleave: point(false)}, mark(G.state(id)), el('span', {}, G.title(id)));
  rowOf.set(id, row);
  return row;
}
function fillList() {
  rowOf.clear();
  headOf.clear();
  spot = -1;
  const states = model.opens.map(id => G.state(id)), n = state => states.filter(s => s === state).length;
  const old = model.list.filter(d => d.ago >= OLD_DAYS).reduce((sum, d) => sum + model.days[d.day].open, 0), hold = n('hold');
  listHead.replaceChildren(el('h2', {}, `안 끝난 ${model.nOpen}개`),
    el('p', {}, old ? el('em', {}, `닷새 이상 된 것 ${old}개`) : null,
      el('span', {}, mark('open'), `${CFG.words.open} ${n('open')}` + (hold ? `, ${CFG.words.hold} ${hold}` : '')), el('span', {}, mark('doing'), `${CFG.words.doing} ${n('doing')}`)));
  rows.replaceChildren(...model.list.flatMap(({day: i, ago, groups}) => {
    const d = model.days[i], head = el('h3', {}, d.long, el('span', {}, ago ? ago + '일 전' : '오늘'), el('span', {}, d.open + '개'));
    headOf.set(i, head);
    return [head, ...groups.flatMap(({from, title, ids}) => [...(from === null ? [] : [el('p', {}, `${title}, 여기서 ${ids.length}개`)]), ...ids.map(rowFor)])];
  }));
}
/* 목록이 구르면 맨 위에 걸린 날이 그림에서 밝아진다. 머리는 붙어 서니 그 다음 줄의 자리로 잰다 */
const startOf = head => head.nextElementSibling.offsetTop - head.offsetHeight;
rows.addEventListener('scroll', () => {
  const days = [...headOf.keys()], end = rows.scrollTop + rows.clientHeight >= rows.scrollHeight - 2;
  const passed = days.filter(i => startOf(headOf.get(i)) - 8 <= rows.scrollTop), now = end ? days[days.length - 1] : passed.length ? passed[passed.length - 1] : days[0];
  if (now === undefined || now === spot) return;
  spot = now;
  S.repaintOver();
}, {passive: true});
/* 그림에서 날을 누르면 목록이 그날로 간다. 그날에 안 끝난 것이 없으면 가까운 날이다 */
function showDay(i) {
  const [nearest] = [...headOf.keys()].sort((a, b) => Math.abs(a - i) - Math.abs(b - i));
  if (nearest !== undefined) rows.scrollTo({top: startOf(headOf.get(nearest)), behavior: GK.reduced() ? 'auto' : 'smooth'});
}

/* ── 두 주 받기 ── 두 주의 이름은 주소의 `from`(그 첫날)이고 지금의 두 주는 'now' 다 ──────── */
const nameOf = answer => answer.now ? 'now' : answer.from;
const windows = (() => {
  const FRESH = 6e4, KEEP = 8, held = new Map(), heard = new WeakMap(), asking = new Map();
  const put = answer => {
    const name = nameOf(answer);
    heard.set(answer, Date.now());
    held.delete(name);
    held.set(name, answer);
    if (held.size > KEEP) held.delete(held.keys().next().value);
    return answer;
  };
  const age = answer => Date.now() - heard.get(answer);
  /* 받은 지 1분 안의 답, 없으면 null */
  const get = from => held.has(from) && age(held.get(from)) < FRESH ? held.get(from) : null;
  const ask = async ({from, holding}, signal) => {
    const url = new URL(CFG.data, location.href);
    if (holding) url.searchParams.set('with', holding); else if (from !== 'now') url.searchParams.set('from', from);
    const r = await fetch(url, {signal, cache: 'no-store'});
    if (r.status === 404 && holding) throw Object.assign(new Error('세지 않는 이슈'), {missing: true});
    const answer = r.ok ? await r.json() : null;
    if (!answer || !answer.ok) throw new Error('두 주를 못 읽었다');
    return put(answer);
  };
  /* -> {promise, stop}. 같은 것을 함께 물으면 한 번만 받는다. stop 은 다른 물은 쪽이 없을 때만 받기를 끊는다 */
  const load = want => {
    const key = want.holding ? '#' + want.holding : want.from;
    let one = asking.get(key);
    if (!one) {
      const abort = new AbortController(), timer = setTimeout(() => abort.abort(), GIVE_UP);
      one = {abort, askers: 0};
      one.promise = ask(want, abort.signal).finally(() => {
        clearTimeout(timer);
        if (asking.get(key) === one) asking.delete(key);
      });
      asking.set(key, one);
    }
    one.askers++;
    let left = false;
    return {promise: one.promise, stop() {
      if (left) return;
      left = true;
      if (--one.askers) return;
      if (asking.get(key) === one) asking.delete(key);
      one.abort.abort();
    }};
  };
  return {put, age, get, load, isAsking: from => asking.has(from)};
})();

/* 갈 것 같은 옆 두 주를 미리 받는다. 데이터를 아끼는 회선에서는 안 받고, 실패해도 말하지 않는다 */
function expect(by) {
  const from = shownAnswer && shownAnswer[by < 0 ? 'prev' : 'next'], line = navigator.connection;
  if (!from || D.hidden || windows.get(from) || windows.isAsking(from) || (line && (line.saveData || line.type === 'cellular'))) return;
  windows.load({from}).promise.catch(() => {});
}
let resting = 0;
/* 그림이 서고 가만히 있을 때 — 사람은 앞으로 가는 일이 잦으니 앞이 먼저다 */
function expectBoth() {
  clearTimeout(resting);
  resting = setTimeout(() => {
    if (pending) return;
    expect(-1);
    expect(1);
  }, REST);
}

/* ── 두 주 옮기기 ─────────────────────────────────────────────────── */
const NO_MORE = {prev: '더 앞의 두 주는 없다', next: '뒤 두 주는 없다'};
const uncounted = new Set();   /* 세지 않는 이슈로 답을 받은 번호 — 카드가 다시 권하지 않는다 */
const kept = () => ({open: listOn ? 1 : null});   /* 두 주를 옮겨도 편 목록은 편 채다. 벌린 날과 고른 이슈는 앞 그림의 것이라 놓는다 */

/* 두 주를 n 번 옮긴다(앞이 음수). 읽는 동안 더 누르면 처음 그림에서 센 수로 다시 간다 — 잃지도 두 번 가지도 않는다 */
function weeks(by) {
  cross('weeks', (pending && pending.how.weeks || 0) + by, () => 1, kept);
}
/* 하루를 n 번 옮겨 끝 날을 넘는다. 이르른 두 주에서 그만큼 들어간 날을 벌린다 */
function crossDays(n) {
  cross('days', n, answer => answer.days.length, (answer, left) => {
    const last = answer.days.length - 1, at = clamp(left - 1, 0, last);
    return {d: answer.days[n < 0 ? last - at : at][0]};
  });
}
/* n 걸음을 간다. lengthOf(답) 은 그 두 주를 지나는 데 드는 걸음, valuesOf(답, 남은 걸음) 은 거기서 볼 것이다. 갈 두 주가 다하면 거기서 멈춘다 */
function cross(unit, n, lengthOf, valuesOf) {
  const side = n < 0 ? 'prev' : 'next';
  if (!n) {   /* 떠나기 전에 되돌아왔다 */
    abandon();
    return;
  }
  if (!shownAnswer[side]) {
    F.say(NO_MORE[side]);
    return;
  }
  let left = Math.abs(n);
  go({[unit]: n, name: n < 0 ? '앞 두 주' : '뒤 두 주', from: shownAnswer[side], values: answer => valuesOf(answer, left), onward(answer) {
    if (left <= lengthOf(answer) || !answer[side]) return null;
    left -= lengthOf(answer);
    return answer[side];
  }, retry: () => cross(unit, n, lengthOf, valuesOf)});
}
/* 다른 두 주로 간다. 새 그림이 올 때까지 앞 그림과 주소는 그대로다. how: {name: 말에 적을 이름, from | holding: 두 주의 이름이나 그 안의 이슈,
   values(답): 거기서 볼 `i d open c`, onward(답): 더 가야 하면 다음 두 주의 이름, failed(): 못 갔을 때 먼저 할 일,
   dropped(): 답이 오기 전에 사람이 다른 것을 해서 그만둘 때 할 일, retry(): 다시 읽기(안 주면 그대로 한 번 더)} */
function go(how) {
  if (pending && pending.how.dropped) pending.how.dropped();
  const before = pending, mine = pending = {how, stop() {}, timer: 0, slow: false};
  const reading = () => {
    mine.slow = true;
    if (!model) empty.hidden = true;   /* 첫 답을 다시 읽는다 — 「못 읽었다」와 「읽는 중」이 함께 서지 않게 */
    tell(how.name + '를 읽는 중');
  };
  const arrived = answer => {
    const further = how.onward && how.onward(answer);
    if (further) {
      ask({from: further});
      return;
    }
    stopLoading();
    show(answer, how.values(answer));
    if (me < 0) F.say(day >= 0 ? dayBox.textContent : `${model.heading || '최근 2주'}, 새 이슈 ${model.total}개`);
    if (how.holding && me < 0) tell(`#${how.holding} 이슈는 이 그림에 들지 않았다`);   /* 상한에 걸려 안 온 이슈다 */
  };
  const failed = error => {
    stopLoading();
    if (how.failed) how.failed();
    if (error.missing) {
      uncounted.add(how.holding);
      if (me >= 0) putCard();   /* 카드를 먼저 — 화면 낭독기가 마지막에 까닭을 듣는다 */
      /* 저장소를 골랐으면 그 이름을 넣는다 — 「전체」에서는 세는 이슈일 수 있다 */
      tell(`#${how.holding} 이슈는 ${model && model.scope ? model.scope + '의 ' : ''}최근 2주에서 세지 않는다`);
    } else if (!model) {
      empty.hidden = false;
      F.say(empty.firstChild.textContent);
    } else tell(how.name + '를 못 읽었다', how.retry || (() => go(how)));
  };
  const ask = want => {
    const answer = want.from && windows.get(want.from);
    if (answer) {
      arrived(answer);
      return;
    }
    const {promise, stop} = windows.load(want);
    mine.stop = stop;
    promise.then(got => { if (pending === mine) arrived(got); }, error => { if (pending === mine) failed(error); });
  };
  tell('');
  if (before && before.slow) reading(); else mine.timer = setTimeout(reading, SLOW);
  ask(how);
  if (before) letGo(before);   /* 새로 묻고 나서 놓는다 — 같은 두 주를 기다리던 것이면 이어받는다 */
}
function letGo({stop, timer}) {
  clearTimeout(timer);
  stop();
}
/* 받는 중인 것을 그만둔다. 늦게 온 답은 버린다. 그림 위의 한 줄도 걷는다 */
function stopLoading() {
  if (!noteBox.hidden) tell('');
  if (!pending) return;
  const mine = pending;
  pending = null;
  letGo(mine);
}
/* 사람이 다른 것을 해서 받기를 그만둔다 */
function abandon() {
  const how = pending && pending.how;
  stopLoading();
  if (how && how.dropped) how.dropped();
}

/* ── 두 주를 세우기 ───────────────────────────────────────────────── */
/* 두 주가 바뀌면 함께 바뀌는 글 */
function dress() {
  const {sentence, heading, nOpen, cut, scope, total} = model, said = Object.values(sentence).filter(Boolean).join(' ');
  F.cap.replaceChildren(...[heading && el('p', {class: 'rv-when'}, heading), said && el('p', {}, said),
    cut && el('p', {class: 'rv-cut'}, `이슈가 많아 ${model.ids.length.toLocaleString('ko-KR')}개만 그렸다`)].filter(Boolean));
  openButton.replaceChildren(mark('open'), `안 끝난 ${nOpen}개`);
  openButton.hidden = !nOpen;
  allDone.hidden = !!nOpen || !total;
  empty.hidden = !!total;
  empty.replaceChildren(el('p', {}, `이 두 주에 난 ${scope ? scope + ' ' : ''}이슈가 없다`),
    shownAnswer.prev ? el('button', {type: 'button', class: 'gk-tool', onclick: thenPicture(() => weeks(-1))}, '앞 두 주 보기') : '');
  nowButton.hidden = shownAnswer.now;
  fillList();
}
/* 답 하나를 세운다. values 는 주소의 `i d open c` 다. view 는 stand 에 넘길 볼 자리이고, 안 주면 values 의 c 다 */
function show(answer, values, view) {
  shownAnswer = answer;
  G.put(answer);
  model = RL.model(answer);
  plans.clear();
  flow = null;
  hot = -1;
  F.tools.hidden = false;
  dress();
  listOn = !!values.open && model.opens.length > 0;
  day = listOn || !model.ids.length ? -1 : model.days.findIndex(d => d.date === values.d);
  const next = values.i && model.get(+values.i) ? +values.i : -1;
  /* 앞 그림에서 뜬 것 가운데 새 그림에 없는 것만 닫는다. 남는 것은 기록 칸도 그대로 쓴다 */
  swapping = true;
  if (next < 0) GK.card.close();
  if (day < 0 && !listOn) fold.close();
  swapping = false;
  choose(next);
  /* 주소는 화면에 선 것을 말한다 — 못 들어준 `i d open` 과 `from` 은 지운다. 층이 칸을 쌓기 전에, 지금 칸을 고쳐 적는다 */
  writeShown(values.c || null);
  /* 층과 카드는 쪽이 실리는 동안 선다 — 그래야 새로 고침 전에 쌓인 기록 칸을 물려받는다. 무대의 크기는 아직 모를 수 있다 */
  if (day >= 0 || listOn) fold.open();
  if (me >= 0) putCard();
  face();
  stand(view || {camera: values.c});
  expectBoth();
}
/* 그 두 주의 주소. `?` 뒤의 다른 것(잠시 보는 저장소, 껍데기의 표지)은 그대로 둔다 */
function pageOf(answer) {
  const url = new URL(location.href), q = url.searchParams;
  if (!answer.now) q.set('from', answer.from); else if (q.has('from')) q.delete('from');
  return url.pathname + url.search;
}
/* 화면에 선 것을 지금 칸의 주소에 고쳐 적는다. 칸은 늘지 않는다 */
function writeShown(camera) {
  const page = pageOf(shownAnswer), values = {i: me >= 0 ? me : null, d: day >= 0 ? model.days[day].date : null, open: listOn ? 1 : null, c: camera};
  if (page === location.pathname + location.search) GK.state.set(values); else GK.state.replace(page, values);
}

/* ── 묵은 답 갈기 ── 화면이 다시 보일 때(다른 앱에서 돌아옴, 껍데기가 이 면을 다시 보임) 조용히 다시 받는다. 보고 있는 동안에는 안 바뀐다 ── */
let checking = false;
function freshen() {
  if (!shownAnswer || pending || checking || D.hidden || windows.age(shownAnswer) < OLD) return;
  const was = shownAnswer;
  checking = true;
  windows.load({from: nameOf(was)}).promise.then(answer => swapIn(was, answer), () => {}).finally(() => { checking = false; });   /* 못 받았으면 다음에 보일 때 다시 묻는다 */
}
const contentOf = answer => JSON.stringify({...answer, at: ''});   /* at 은 서버가 읽은 때라 늘 다르다 */
/* 같은 두 주의 새 답 — 달라졌을 때만, 손이 떨어지고 움직임이 멎은 뒤에 다시 그린다. 카메라, 고른 이슈, 벌린 날, 목록의 자리는 그대로다 */
function swapIn(was, answer) {
  if (shownAnswer !== was || pending) return;
  if (contentOf(answer) === contentOf(was)) {
    shownAnswer = answer;
    return;
  }
  if (handsOn() || flow || S.isMoving() || (plan && S.w && (S.w !== stood.w || S.h !== stood.h))) {   /* 끝은 크기가 막 바뀌었고 아직 다시 세우지 않은 때다 */
    setTimeout(() => swapIn(was, answer), 200);
    return;
  }
  const uz = GK.uz(), c = S.cam, top = rows.scrollTop, card = F.main.querySelector('.gk-card'), cardTop = card ? card.scrollTop : 0, focused = focusSeat(was, answer);
  const view = plan ? {camera: [c.x / uz, c.y / uz, c.k], stood: plan.standing} : wanted || {}, said = noteText.textContent, retry = retryButton.onclick;
  show(answer, {i: me >= 0 ? successor(me, was, answer) : null, d: day >= 0 ? model.days[day].date : null, open: listOn, c: GK.state.get().c}, view);
  if (said) tell(said, retry);
  rows.scrollTop = top;
  if (card && me >= 0) card.scrollTop = cardTop;   /* 고른 이슈가 그대로다 */
  const at = focused();
  if (at) at.focus({preventScroll: true});
}
/* 다시 채우면 사라지는 것(목록의 줄, 카드와 빈 두 주의 단추)에 초점이 있었으면, 채운 뒤에 같은 자리를 찾는 함수를 돌려준다 */
function focusSeat(was, answer) {
  const at = D.activeElement;
  if (rows.contains(at)) {
    const no = +at.getAttribute('data-no');
    return () => rowOf.get(successor(no, was, answer));
  }
  const box = [F.main.querySelector('.gk-card'), empty].find(b => b && b.contains(at));
  const name = e => e.getAttribute('class') || e.textContent, sought = box && name(at);
  return () => box && [...box.querySelectorAll('button'), ...box.querySelectorAll('a')].find(e => name(e) === sought);
}
/* 새 답에서 그 이슈의 번호. 보는 사이에 팀 번호를 받았으면 옛 번호는 없고, 난 때를 물려받은 새 번호가 있다(issuegraph.py `_merge`) */
function successor(id, was, answer) {
  if (answer.nodes.some(n => n.id === id)) return id;
  const old = was.nodes.find(n => n.id === id), known = new Set(was.nodes.map(n => n.id));
  let born = old ? answer.nodes.filter(n => n.b === old.b && !known.has(n.id)) : [];
  if (born.length > 1) born = born.filter(n => n.t === old.t);   /* 같은 초에 난 것들은 제목으로 가른다. 못 가르면 놓는다 — 남의 이슈로 가지 않는다 */
  return born.length === 1 ? born[0].id : null;
}
D.addEventListener('visibilitychange', freshen);
window.addEventListener('pageshow', freshen);
/* 사람이 `#` 을 고쳤거나, 고친 칸에서 뒤로·앞으로 갔다. 그 칸의 두 주가 다르면 받아서 간다. 못 받으면 주소를 그림에 맞춘다 */
GK.state.on(values => {
  if (!shownAnswer) return;
  const from = new URL(location.href).searchParams.get('from') || 'now';
  stopLoading();
  if (from === nameOf(shownAnswer)) show(shownAnswer, values);
  else {
    const there = {name: '그 두 주', from, values: () => values}, back = () => {
      writeShown(null);
      keep();
    };
    go({...there, retry: () => go(there), failed: back, dropped: back});
  }
});

/* ── 세우기 ───────────────────────────────────────────────────────── */
/* 지금 크기에 맞춰 움직임 없이 세운다. view.camera 는 볼 자리(셈의 단위)이고, 없으면 고른 이슈나 전체다.
   다시 세우는 것이면 view.stood 가 전에 선 그림이 서 있었나다 — 눕거나 섰으면 전체부터이고, 다시 세우면서 점으로 다가가지는 않는다 */
function stand(view) {
  if (!S.w || !S.h) {   /* 폰 껍데기에 덮인 면은 0×0 이다 — 크기가 서면 다시 온다 */
    wanted = view;
    return;
  }
  wanted = null;
  placeLegend();
  dressSteps();   /* 폰 꼴이 바뀌면 둥근 단추가 하는 일도 바뀐다 */
  forgetSeats();
  settle(planOf(day, listOn));
  S.setBounds({x0: 0, y0: 0, x1: S.w, y1: S.h});
  if (me >= 0) putCard();   /* 가린 폭은 크기가 선 뒤에야 잰다. 울타리는 그만큼 넓어진다 */
  S.fit(null, 0, 0);
  const again = view.stood !== undefined;
  if (view.camera && !(again && view.stood !== plan.standing)) S.jump(toStage(view.camera)); else if (me >= 0) bringIn(!again && day < 0 && !listOn, 0);
  sync();
  S.repaintOver();
}
/* 범례는 폰에서는 첫 줄 밑에, 데스크톱에서는 그림의 왼쪽 아래에 선다 */
function placeLegend() { (GK.phone() ? F.cap : F.main).append(legend); }
/* 크기나 글꼴이 바뀌었다 — 1배여도 같은 배율로 같은 곳을 본다(주소에서 온 자리도). 배율은 사람이 고를 때만 바뀐다 */
function standAgain(was) {
  const c = seen || S.cam, old = plan, uz = was.uz;
  plans.clear();
  stand({camera: [c.x / uz / old.w * (S.w / GK.uz()), c.y / uz / old.h * (S.h / GK.uz()), c.k], stood: old.standing});
}

/* ── 자판 ── 창 잡기 단계에서 받는다. 키 층(web/keys.js)이 `/` 를 먼저 먹기 때문이다. Esc 는 바탕이 받는다 ──────── */
const ARROWS = {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down'};
/* j·k 가 도는 이슈: 편 목록, 벌린 하루의 이슈, 큰 갈래의 처음 이슈 */
const ring = () => listOn ? model.opens : day >= 0 ? model.days[day].ids : model.big.map(f => f.root);
function pickNext(by) {
  const ids = ring(), focused = rows.contains(D.activeElement) ? +D.activeElement.getAttribute('data-no') : -1;
  if (!ids.length) return;
  let at = ids.indexOf(me);
  if (at < 0 && me >= 0 && !listOn && day < 0) at = model.big.indexOf(model.get(me).family);
  if (at < 0 && ids.includes(focused)) {   /* 초점이 선 줄이 처음이다 */
    pick(focused);
    return;
  }
  pick(ids[at < 0 ? by > 0 ? 0 : ids.length - 1 : (at + by + ids.length) % ids.length]);
}
function pickBeside(way) {
  const next = GK.step(me, way, spots, listOn ? model.opens : day >= 0 ? model.days[day].ids : model.ids);
  if (next >= 0) pick(next);
}
function focusRow(by) {
  const all = [...rowOf.values()], next = all[clamp(all.indexOf(D.activeElement) + by, 0, all.length - 1)];
  next.focus({preventScroll: true});
  const head = rows.querySelector('h3').offsetHeight, foot = next.offsetTop + next.offsetHeight - rows.clientHeight;   /* 날 머리가 위에 붙어 서 있다 */
  rows.scrollTop = clamp(rows.scrollTop, foot, next.offsetTop - head);
}
/* 이 키가 할 일, 우리 키가 아니면 null. inside: 초점이 단추나 링크에 있지 않다 — 화살표와 Enter 는 거기서는 그 단추의 것이다 */
function keyAct(e, inside) {
  const c = window._kb0.ch(e), way = ARROWS[e.key];
  if (way && rows.contains(D.activeElement)) return way === 'up' ? () => focusRow(-1) : way === 'down' ? () => focusRow(1) : null;
  if (way && inside && me >= 0) return () => pickBeside(way);
  if (way && inside && !listOn && (way === 'left' || way === 'right')) return () => step(way === 'right' ? 1 : -1);
  if (e.key === 'Enter' && inside && me >= 0) return () => F.main.querySelector('.gk-go').click();
  if (c === 'j') return () => pickNext(1);
  if (c === 'k') return () => pickNext(-1);
  if (c === 'a') return model.opens.length ? toggleList : null;
  if (c === '0') return whole;
  if (c === '/') return () => F.find();
  return null;
}
window.addEventListener('keydown', e => {
  const kb = window._kb0, body = D.body.classList, page = D.documentElement.classList;
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented || !kb || !plan) return;
  if (body.contains('hk-g') || body.contains('hinting') || !page.contains('hkon') || page.contains('sw-open') || kb.isEdit(e.target)) return;
  if (D.querySelector('dialog[open],.sheet.on') || (window.esqRowPanel && window.esqRowPanel.isOpen())) return;
  const focus = D.activeElement, act = keyAct(e, !focus || focus === D.body || focus === F.host);
  if (!act) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.repeat && e.key === 'Enter') return;   /* 누르고 있어도 한 번만 연다 */
  F.hint(false);
  act();
}, true);

/* ── 크기와 색이 바뀔 때 ──────────────────────────────────────────── */
/* 머리 밑에서 하단 탭 위까지를 채운다 */
function fillDown() {
  const nav = D.querySelector('body > nav:not(.wf-tabs)'), r = nav && nav.getBoundingClientRect();
  const bottom = r && r.height > 0 && r.top < innerHeight && getComputedStyle(nav).position === 'fixed' ? r.top : innerHeight;
  root.style.height = Math.max(160, Math.floor(bottom - root.getBoundingClientRect().top - scrollY)) + 'px';
}
let covered = 0;   /* ＋ 단추가 그림의 오른쪽 아래를 덮는 폭(px) */
/* ＋ 단추가 그림을 덮으면 아래 단추 줄이 비켜선다 */
function fit() {
  fillDown();
  const box = root.getBoundingClientRect(), plus = D.querySelector('.fabmain'), p = plus && plus.getBoundingClientRect();
  const over = p && p.width > 0 && p.left < box.right && p.bottom > box.bottom - 70 && p.top < box.bottom;
  covered = over ? Math.ceil(box.right - p.left) : 0;
  root.style.setProperty('--rv-clear', covered + 'px');
  forgetSeats();
}
let seen = null;   /* 지금 그림을 세운 크기에서 마지막으로 본 자리. 크기가 바뀌면 무대가 먼저 제 울타리로 카메라를 당기니, 다시 세울 때는 이것에서 옮긴다 */
function remember() { if (plan && S.w === stood.w && S.h === stood.h) seen = {x: S.cam.x, y: S.cam.y, k: S.cam.k}; }
let stood = {w: 0, h: 0, uz: 1, covered: 0};   /* 지금 그림을 세울 때의 크기, 글자 크기 배율, ＋ 단추가 덮은 폭 */
function resized() {
  fit();
  if (!model || !S.w || !S.h || (S.w === stood.w && S.h === stood.h && covered === stood.covered)) return;
  restand();
}
function restand() {
  const was = stood;
  stood = {w: S.w, h: S.h, uz: GK.uz(), covered};
  if (plan) standAgain(was); else stand(wanted || {});
  remember();
}
const redraw = () => {
  sharpen();
  if (plan) restand();
};

/* ── 처음 ─────────────────────────────────────────────────────────── */
const first = JSON.parse(D.getElementById('rv-first').textContent || 'null');
fit();
if (first) show(windows.put(first), GK.state.get());
else {
  const from = new URL(location.href).searchParams.get('from') || 'now', again = () => go({name: '최근 2주', from, values: () => GK.state.get()});
  F.main.setAttribute('data-mode', 'none');
  F.tools.hidden = true;   /* 못 읽었으면 그 말과 「다시 읽기」만 선다 */
  empty.hidden = false;
  empty.append(el('p', {}, '최근 2주를 못 읽었다'), el('button', {type: 'button', class: 'gk-tool', onclick: again}, '다시 읽기'));
}
stood = {w: S.w || 0, h: S.h || 0, uz: GK.uz(), covered};
remember();
new ResizeObserver(() => requestAnimationFrame(resized)).observe(F.host);
window.addEventListener('resize', resized);
GK.onTheme(redraw);
D.fonts.addEventListener('loadingdone', redraw);
})();
