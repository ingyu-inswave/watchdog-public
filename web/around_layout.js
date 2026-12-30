/* around_layout — 「이슈 둘레」 그림의 셈(이슈 #20806). DOM 을 모른다. 전역 하나 `AroundLayout`, 그리기와 손짓은 web/around.js 가 맡는다.

자리의 단위는 「글자 크기 1배일 때의 px」다. 부르는 쪽이 화면의 폭과 높이, 손가락 줄의 높이를 글자 크기 배율로 나눠 `space` 로 넘기고, 나온 자리에
그 배율을 곱해 그린다 — 그래서 글자가 커지면 배치가 같은 비율로 벌어진다.

  issues   이슈를 읽는 손. graphkit 의 `GK.G` 와 같은 이름(title state hub deg born word span len)을 쓴다
  text     AroundLayout.text(재기) — 재기(글, 크기, 굵기) 는 글의 폭을 돌려준다
  space    {w, h, row(누르는 줄의 가장 낮은 높이), touch}
  opened   펼친 묶음의 열쇠 Set. p번호(끝난 이슈) r번호(내려가는 길의 사이) a(온 길의 사이) m·n(언급) mz·nz(언급의 나머지)
  pane     지금 카메라로 본 화면 {w, h, k, ox, oy, insets{l,t,r,b}, top, foot, row, touch}. 화면 자리 = 세계*k + ox. top·foot 은 글과 단추가 차지한 높이

순서: read(답) → layout → aim(처음 카메라) → survey(이름, 누르는 자리, 화면 밖 수) → 그리기 */
(() => {
'use strict';
const AL = globalThis.AroundLayout = {};
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v;
const sum = (list, f) => list.reduce((total, x) => total + f(x), 0);

/* 글꼴은 [크기, 굵기] 다 */
const TITLE = [17, 600], SMALL = [12, 400], SMALL_BOLD = [12, 600], SENTENCE = [13, 400], SENTENCE_BOLD = [13, 600];
const TITLE_LINE = 23, SENTENCE_LINE = 19;
const LABEL_GAP = 20;        /* 점 가운데에서 이름까지 */
const FIRST_COL = 312;       /* 넓은 창에서 첫 가지가 서는 곳 */
const SHOW = 24;             /* 송이를 펼칠 때 이름으로 적는 끝난 이슈의 수 */
const NEAR = .72;            /* 이보다 다가가야 이름이 제 크기로 선다 */

/* ── 이슈 하나를 읽는 말 ──────────────────────────────────────────── */
/* 큰 창(조수, 기술지원)은 늘 열려 있어 남은 일로 세지 않는다 */
const isOpen = AL.isOpen = (issues, id) => issues.state(id) !== 'done' && !issues.hub(id);
/* 크고 밝을수록 이어진 이슈가 많다 */
const radius = (issues, id) => Math.max(isOpen(issues, id) ? 7 : 4.5, Math.min(14, 3.6 + 1.3 * Math.sqrt(issues.deg(id))));
/* 큰 창의 제목 「[조수] …」는 「조수 · …」로 적는다. 여느 이슈의 [갈래] 는 제목 그대로 둔다 */
const nameOf = AL.nameOf = (issues, id) => issues.title(id).replace(/^\[([^\]]+)\]\s{0,9}/, (head, kind) => issues.hub(id) ? kind + ' · ' : head);
const hubName = (issues, id) => (issues.title(id).match(/^\[([^\]]+)\]/) || [, '조정 창'])[1];
const lasting = AL.lasting = (issues, id) => `${issues.word(id)} ${issues.span(id)}째`;

/* ── 글 ───────────────────────────────────────────────────────────── */
AL.text = measure => {
  const widths = new Map(), wrapped = new Map();
  const wide = (s, font) => {
    const key = font[0] + '/' + font[1] + '/' + s;
    let w = widths.get(key);
    if (w === undefined) {
      if (widths.size > 3e4) widths.clear();
      w = measure(s, font[0], font[1]);
      widths.set(key, w);
    }
    return w;
  };
  /* 폭에 들게 「…」로 줄인다. `dots` 면 들어도 줄임표를 단다(뒤에 글이 더 있다) */
  const cut = (s, font, width, dots) => {
    if (!dots && wide(s, font) <= width) return s;
    let lo = 0, hi = s.length + 1;
    while (lo < hi - 1) {
      const mid = (lo + hi) >> 1;
      if (wide(s.slice(0, mid) + '…', font) <= width) lo = mid; else hi = mid;
    }
    return s.slice(0, lo).trimEnd() + '…';
  };
  /* 낱말 사이에서 접고, 한 낱말이 칸보다 길 때만 낱말을 쪼갠다 */
  const wrap = (s, font, width, most) => {
    const key = [font, width | 0, most, s].join('|');
    const known = wrapped.get(key);
    if (known) return known;
    const lines = [], words = s.split(/\s+/);
    let line = '';
    while (words.length) {
      const longer = line ? line + ' ' + words[0] : words[0];
      if (wide(longer, font) <= width) {
        line = longer;
        words.shift();
        continue;
      }
      if (lines.length === most - 1) {
        line = cut(line ? line + ' ' + words.join(' ') : words.join(' '), font, width, true);
        break;
      }
      if (line) {
        lines.push(line);
        line = '';
        continue;
      }
      let fits = words[0].length;
      while (fits > 1 && wide(words[0].slice(0, fits), font) > width) fits--;
      lines.push(words[0].slice(0, fits));
      words[0] = words[0].slice(fits);
      if (!words[0]) words.shift();
    }
    if (line) lines.push(line);
    if (wrapped.size > 5000) wrapped.clear();
    wrapped.set(key, lines);
    return lines;
  };
  /* 색이 섞인 문장 [[글, 말투]…] 을 접어 줄마다 [[낱말, 말투, x]…] */
  const rich = (parts, font, width) => {
    const space = wide(' ', font), lines = [[]];
    let x = 0;
    for (const [s, tone] of parts) {
      for (const word of s.split(' ')) {
        const w = wide(word, font);
        if (x && x + w > width) {
          lines.push([]);
          x = 0;
        }
        lines[lines.length - 1].push([word, tone, x]);
        x += w + space;
      }
    }
    return lines;
  };
  return {wide, cut, wrap, rich};
};

/* 이름표 — 안 끝난 이슈는 끝까지 적고 번호와 상태를 붙인다. 끝난 이슈는 한 줄로 물러선다 */
const KIND = {live: {font: [14, 600], most: 9}, anc: {font: [14, 400], most: 3}, done: {font: [13, 400], most: 1}, ment: {font: [13, 400], most: 1}};
function tag(ctx, id, kind, width, most) {
  const {issues, text} = ctx;
  if (kind !== 'ment' && isOpen(issues, id)) kind = 'live';
  const live = kind === 'live', font = KIND[kind].font, noteFont = [12, live ? 600 : 400];
  const limit = live && most !== 1 ? KIND.live.most : most || KIND[kind].most;
  const lines = text.wrap(nameOf(issues, id), font, width, limit);
  const note = live ? `#${id} · ${lasting(issues, id)}` : '';
  const noteWide = note ? text.wide(note, noteFont) : 0, lastWide = text.wide(lines[lines.length - 1], font);
  const inline = !!note && lastWide + 8 + noteWide <= width;   /* 마지막 줄 뒤에 붙나, 제 줄에 서나 */
  const lineHeight = font[0] === 14 ? 20 : 18;
  return {kind, lines, font, lineHeight, note, noteFont, inline,
    w: Math.max(...lines.map(l => text.wide(l, font)), inline ? lastWide + 8 + noteWide : noteWide),
    h: lines.length * lineHeight + (note && !inline ? 16 : 0)};
}
/* 언급한 이슈의 한 줄 이름 뒤에 「선행 · 진행 3일째」를 붙인다 */
function noted(ctx, label, note, width) {
  if (!note) return label;
  const {text} = ctx, noteWide = text.wide(note, label.noteFont);
  label.note = note;
  label.inline = true;
  label.lines = [text.cut(label.lines[0], label.font, width - noteWide - 8)];
  label.w = text.wide(label.lines[0], label.font) + 8 + noteWide;
  return label;
}

/* ── 서버의 답을 나무로 ───────────────────────────────────────────── */
/* 가지 하나: kids 이름으로 서는 것, shown 송이에서 펼친 것, packed 송이로 물러난 것. total·left 는 자기까지 센 수다 */
AL.read = (answer, issues) => {
  const me = answer.id, down = [], upOf = new Map();
  let last = issues.born(me);
  const grow = (id, depth, up) => {
    const open = isOpen(issues, id);
    const branch = {id, depth, up, open, deg: issues.deg(id), born: issues.born(id), kids: [], shown: [], packed: [], total: 1, left: open ? 1 : 0};
    for (const kid of answer.kids[id] || []) {
      down.push(kid);
      upOf.set(kid, id);
      last = Math.max(last, issues.born(kid));
      const below = grow(kid, depth + 1, branch);
      branch.kids.push(below);
      branch.total += below.total;
      branch.left += below.left;
    }
    return branch;
  };
  const tree = grow(me, 0, null), pairs = list => (list || []).map(([id, word]) => ({id, word}));
  return {me, tree, down, upOf, anc: answer.anc || [], side: answer.side || {}, from: pairs(answer.from), to: pairs(answer.to),
    left: tree.left - (tree.open ? 1 : 0),                                  /* 이어 생긴 것 가운데 안 끝난 수 */
    leftAbove: (answer.anc || []).filter(id => isOpen(issues, id)).length,  /* 온 길에서 안 끝난 수 */
    lasted: last - issues.born(me)};                                        /* 마지막으로 이어 생길 때까지(ms) */
};
const flat = t => [t.id, ...t.packed.flatMap(flat), ...t.shown.flatMap(flat), ...t.kids.flatMap(flat)];
const below = t => [...t.kids, ...t.shown];
const countAll = list => sum(list, t => flat(t).length);
const walk = (t, visit) => {
  visit(t);
  below(t).forEach(kid => walk(kid, visit));
};
const byBorn = (a, b) => a.born - b.born, byDeg = (a, b) => b.deg - a.deg;
const packKey = t => 'p' + t.id;

/* ── 접기 ── 끝난 것은 점 송이로 물러선다. 어느 쪽도 점은 안 없앤다 ───── */
const intoPack = (t, list) => {
  t.packed.push(...list);
  t.kids = t.kids.filter(kid => !list.includes(kid));
};
/* 남은 것이 있으면 다 끝난 가지는 모두 송이로 */
function packFinished(read, branches) {
  for (const t of branches) {
    const finished = t.kids.filter(kid => !kid.left);
    if (finished.length && (read.down.length > 8 || countAll(finished) > 2)) intoPack(t, finished);
  }
}
/* 모두 끝났으면 이름이 `room` 줄에 들 때까지, 줄을 많이 아끼는 묶음부터 송이로 */
function packToFit(read, branches, room) {
  const size = t => 1 + (t.packed.length ? 1 : 0) + sum(t.kids, size), root = read.tree;
  let now = size(root) - 1;
  while (now > room) {
    let best = null, bestScore = 0;
    for (const t of branches) {
      const leaves = t.kids.filter(kid => !kid.kids.length && !kid.packed.length), choices = [];
      if (leaves.length > 2 || leaves.length && t.packed.length) choices.push(leaves);
      if (t.kids.length > leaves.length) choices.push([...t.kids]);
      for (const choice of choices) {
        const kids = t.kids, packed = t.packed;
        t.packed = [...packed];
        intoPack(t, choice);
        const score = (now - (size(root) - 1)) / Math.sqrt(countAll(choice));
        t.kids = kids;
        t.packed = packed;
        if (score > bestScore) {
          bestScore = score;
          best = [t, choice];
        }
      }
    }
    if (!best) break;
    intoPack(...best);
    now = size(root) - 1;
  }
  if (root.kids.length || !root.packed.length) return;
  /* 모두 송이가 됐으면 많이 이어진 몇은 이름을 돌려준다 — 이름이 하나도 없으면 갈 곳이 없다 */
  const named = [...root.packed].sort(byDeg).slice(0, Math.min(6, room));
  for (const t of named) {
    t.packed = [...t.packed, ...t.kids];
    t.kids = [];
  }
  root.packed = root.packed.filter(t => !named.includes(t));
  root.kids = named.sort(byBorn);
}
/* 사람이 펼친 송이 — 많이 이어진 것부터 `SHOW` 건까지 이름으로 */
function openPacks(branches, opened) {
  for (const t of branches) {
    if (!t.packed.length || !opened.has(packKey(t))) continue;
    const got = [];
    let n = 0;
    for (const kid of [...t.packed].sort(byDeg)) {
      if (n && n + kid.total > SHOW) continue;
      got.push(kid);
      n += kid.total;
    }
    t.shown = got.sort(byBorn);
    t.packed = t.packed.filter(kid => !got.includes(kid));
  }
}
/* 끝난 이슈가 외줄로 다섯 넘게 이어지면 가운데는 구슬로 꿴다 */
function stringBeads(tree, opened) {
  walk(tree, t => {
    if (!t.depth || t.bead || t.inRun) return;
    const run = [];
    for (let q = t; q.depth && !q.open && q.kids.length === 1 && !q.packed.length && !q.shown.length; q = q.kids[0]) run.push(q);
    for (const q of run) q.inRun = true;
    const key = run.length ? 'r' + run[0].id : '';
    if (run.length < 5 || opened.has(key)) return;
    for (const q of run.slice(1, -1)) {
      q.bead = true;
      q.runKey = key;
    }
    run[1].runStart = run.length - 2;   /* 구슬의 수 — 「사이 N건」은 첫 구슬이 든다 */
  });
}
AL.fold = (read, room, opened) => {
  const branches = [];
  walk(read.tree, t => branches.push(t));
  if (read.left) packFinished(read, branches); else packToFit(read, branches, room);
  openPacks(branches, opened);
  stringBeads(read.tree, opened);
};

/* ── 송이 — 해바라기씨 배열 ───────────────────────────────────────── */
const seedGap = (n, wide) => n < 40 ? (wide ? 15 : 11) : n < 100 ? 10 : 8.6;
const packRadius = (n, wide) => seedGap(n, wide) * Math.sqrt(Math.max(0, n - .6)) + 6;
const seedAt = (i, gap) => {
  const r = gap * Math.sqrt(i + .4), turn = i * 2.39996;
  return [r * Math.cos(turn), r * Math.sin(turn)];
};

/* ── 줄 하나를 고른 점 32개로 — 자리를 옮길 때 옛 줄과 새 줄을 점끼리 섞는다 ── */
const POINTS = AL.POINTS = 32;
function evenly(path) {
  const run = [0], out = new Float32Array(POINTS * 2);
  for (let i = 1; i < path.length; i++) run.push(run[i - 1] + Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]));
  const total = run[run.length - 1];
  for (let i = 0, j = 1; i < POINTS; i++) {
    const s = total * i / (POINTS - 1);
    while (j < path.length - 1 && run[j] < s) j++;
    const f = run[j] > run[j - 1] ? (s - run[j - 1]) / (run[j] - run[j - 1]) : 0, a = path[j - 1], b = path[j];
    out[2 * i] = a[0] + (b[0] - a[0]) * f;
    out[2 * i + 1] = a[1] + (b[1] - a[1]) * f;
  }
  return out;
}
const bezier = (a, b, c, d, steps) => Array.from({length: steps + 1}, (_, i) => {
  const t = i / steps, u = 1 - t, mix = j => u * u * u * a[j] + 3 * u * u * t * b[j] + 3 * u * t * t * c[j] + t * t * t * d[j];
  return [mix(0), mix(1)];
});

/* ── 배치 ── 넓은 창은 왼쪽(온 곳)에서 오른쪽(이어진 곳)으로, 폰은 위에서 아래로. 배율 1 에서 이름이 다 서게 자리를 잡는다 ──
   나무의 자리는 (u, v) 로 센다: u 는 자라는 쪽, v 는 옆이다. 넓은 창은 (x, y) = (u, v), 폰은 (v, u) 다 */
AL.layout = (read, {issues, text, space, opened}) => {
  const wide = space.w > space.h * 1.05, margin = wide ? 0 : 34;   /* margin: 폰에서 줄기 왼쪽 여백 */
  const plan = {me: read.me, read, wide, margin, dots: new Map(), threads: new Map(), captions: [], bands: [], lumps: [],
    all: {x0: -20, y0: -20, x1: 20, y1: 20}};
  const ctx = {issues, text, opened, space, plan, read, wide, tree: read.tree, right: space.w - margin - 14, row: space.row, packs: [], end: 0,
    meRadius: radius(issues, read.me) + 5,
    at: (u, v) => wide ? [u, v] : [v, u]};
  const titleBottom = placeCentre(ctx);
  const rows = wide ? Math.max(8, Math.floor((space.h - 100) / 34))
    : Math.max(5, Math.floor((space.h - 130 - titleBottom - Math.min(read.anc.length, 4) * 44) / space.row));
  AL.fold(read, rows, opened);
  walk(read.tree, t => {
    if (!t.packed.length) return;
    t.pack = t.packed.flatMap(flat).sort((a, b) => issues.deg(b) - issues.deg(a));
    t.packR = packRadius(t.pack.length, wide);
    ctx.packs.push(t);
  });
  if (wide) placeWide(ctx); else placeTall(ctx, titleBottom);
  for (const t of ctx.packs) {
    const [x, y] = ctx.at(t.packU, t.packV);
    placeSeeds(ctx, t.pack, x, y, seedGap(t.pack.length, wide));
    plan.lumps.push([x, y, t.packR]);
  }
  drawThreads(ctx);
  placeAncestors(ctx);
  plan.family = {...plan.all};
  ctx.groupY = ctx.end + (read.tree.kids.length || read.tree.shown.length || read.tree.pack ? 8 : 0);
  placeMentions(ctx, read.from, 'm', '이 이슈에서 언급한 이슈');
  placeMentions(ctx, read.to, 'n', '이 이슈가 언급된 곳');
  const spot = id => plan.dots.get(id);
  plan.lives = read.down.filter(id => isOpen(issues, id)).sort((a, b) => spot(a).y - spot(b).y || spot(a).x - spot(b).x);
  return plan;
};
function addDot(ctx, id, x, y, more) {
  const {issues} = ctx;
  ctx.plan.dots.set(id, {id, x, y, r: radius(issues, id), role: 'kid', open: isOpen(issues, id), hub: issues.hub(id), rank: 0, ...more});
}
const addThread = (ctx, id, path, style, w, alpha = 1) => ctx.plan.threads.set(id, {points: evenly(path), style, w, alpha});
function cover(ctx, x0, y0, x1, y1) {
  const box = ctx.plan.all;
  box.x0 = Math.min(box.x0, x0);
  box.y0 = Math.min(box.y0, y0);
  box.x1 = Math.max(box.x1, x1);
  box.y1 = Math.max(box.y1, y1);
}
const placeSeeds = (ctx, ids, cx, cy, gap, more) => ids.forEach((id, i) => {
  const [dx, dy] = seedAt(i, gap);
  addDot(ctx, id, cx + dx, cy + dy, {r: Math.min(radius(ctx.issues, id) * .8, gap * .5), role: 'pack', rank: -10, ...more});
});

/* 가운데 이슈의 글 — 어디서 나와 몇 건이 남았나. [[글, 말투]…] */
function centreSentence({issues, read}) {
  const {me, anc} = read, parts = [], n = read.down.length, hub = issues.hub(me);
  if (anc.length) {
    const real = anc.filter(id => !issues.hub(id));
    if (real.length === 1) parts.push([`#${real[0]}에서 이어져 나왔다.`, 'muted']);
    else if (real.length) parts.push([`처음 이슈 #${real[real.length - 1]}에서 ${real.length}번 이어져 나왔다.`, 'muted']);
    else parts.push([`${hubName(issues, anc[0])}에게 한 말에서 나왔다.`, 'muted']);
    if (read.leftAbove) parts.push([`앞선 이슈 ${read.leftAbove}건도 안 끝났다.`, 'live']);
  }
  if (!hub) {
    const doing = {doing: '진행 중이다.', hold: '보류 중이다.'}[issues.state(me)] || '기다리고 있다.';
    parts.push(isOpen(issues, me) ? [`${issues.span(me)}째 ${doing}`, 'live'] : [`${issues.span(me)} 만에 끝났다.`, 'muted']);
  }
  if (n) {
    const quick = hub || read.lasted < 36e5;   /* 큰 창이거나 한 시간 안에 다 생겼으면 동안을 안 적는다 */
    parts.push([quick ? `여기서 ${n}건이 이어 생겼고` : `${issues.len(read.lasted)} 동안 ${n}건이 이어 생겼고`, 'muted']);
    parts.push(read.left ? [`${read.left}건이\u00a0남았다`, 'live'] : ['모두 끝났다', 'muted']);
  } else {
    parts.push([read.from.length || read.to.length || anc.length ? '이어 생긴 이슈는 없다' : '앞뒤로 이어진 이슈 없이 홀로 있다', 'muted']);
  }
  return parts;
}
function placeCentre(ctx) {
  const {issues, text, read, wide, right, plan, meRadius} = ctx, {me} = read, width = wide ? 226 : right - 28;
  const title = text.wrap(nameOf(issues, me), TITLE, width, 5), sentence = text.rich(centreSentence(ctx), SENTENCE, width);
  const h = 16 + title.length * TITLE_LINE + sentence.length * SENTENCE_LINE, reach = wide ? h + 32 : h - 14;
  const no = `#${me} · ${issues.hub(me) ? '이어 도는 창' : issues.word(me)}`;
  addDot(ctx, me, 0, 0, {r: meRadius, role: 'me', centre: {no, title, sentence, h}});
  if (wide) {
    cover(ctx, -meRadius, -reach, width - meRadius, 24);
  } else {
    cover(ctx, -plan.margin + 4, -20, right, reach);
    plan.bands.push({id: me, y0: -22, y1: reach});
  }
  return reach;
}
/* 모두 끝난 그림에서는 끝난 이름이 주인공이라 또렷하게 적는다 */
const toned = (ctx, label) => {
  if (!ctx.read.left && label.kind === 'done') label.tone = 'text';
  return label;
};
const rankOf = t => (t.open ? 200 : 60) - t.depth;
const beadRadius = (ctx, t) => t.bead ? Math.min(4.5, radius(ctx.issues, t.id)) : radius(ctx.issues, t.id);
const doneCount = t => `끝난 이슈 ${countAll(t.packed) + countAll(t.shown)}건`;

/* ── 넓은 창의 가지 ── 가지마다 열을 하나씩 옮기고, 잎부터 위에서 아래로 쌓은 뒤 어미를 그 가운데에 세운다 ── */
function placeWide(ctx) {
  const {read, tree, space, text, plan, packs} = ctx;
  let deepest = 0;
  (function column(t, col) {
    deepest = Math.max(deepest, col + (t.packed.length && t.depth ? 1 : 0));
    below(t).forEach(kid => column(kid, col + (kid.bead ? 0 : 1)));
  })(tree, 0);
  const beadRun = (function longest(t) { return (t.bead ? 1 : 0) + Math.max(0, ...below(t).map(longest)); })(tree) * 16;
  const nameAbove = read.anc.length ? 200 + Math.min(74, tag(ctx, read.anc[0], 'anc', 148, 4).w / 2) : 110;
  const lead = plan.lead = Math.max(nameAbove, read.from.length && read.down.length ? 240 : 0);   /* 가운데 왼쪽에 비워 둘 폭 */
  const step = deepest > 1 ? clamp((space.w - 40 - lead - FIRST_COL - 300 - beadRun) / (deepest - 1), 176, 260) : 0;
  const pad = space.touch ? 14 : read.down.length < 40 ? 24 : 8;
  if (read.left > 12) tree.kids = denseInside(tree.kids);
  tree.u = 0;
  tree.v = 0;
  stackWide(ctx, {lead, step, pad});
  walk(tree, t => {
    if (!t.depth) return;
    const label = t.label;
    if (label) label.side = label.above ? 'up' : 'r';
    addDot(ctx, t.id, t.u, t.v, {label: label || null, r: beadRadius(ctx, t), rank: rankOf(t), opens: t.bead ? [t.runKey] : null});
    cover(ctx, t.u - 20, t.v - 20, t.u + (label && !label.above ? LABEL_GAP + label.w : 24), t.v + 20);
  });
  if (tree.pack) {   /* 가운데의 송이는 바로 밑에 늘어진다 */
    tree.packU = 0;
    tree.packV = 58 + tree.packR;
  }
  walk(tree, t => {
    if (t.headV != null) plan.captions.push({x: t.headU - 6, y: t.headV, align: 'l', text: doneCount(t), keys: [packKey(t)], icon: 'expand_less'});
    if (t.runStart) plan.captions.push({x: t.u - 6, y: t.v + 20, align: 'l', text: `사이 ${t.runStart}건`, keys: [t.runKey], icon: 'expand_more'});
  });
  for (const t of packs) {
    const root = !t.depth, {packU: u, packV: v, packR: r} = t;
    plan.captions.push({x: root ? 0 : u + r + 8, y: root ? v + r + 14 : v, align: root ? 'c' : 'l',
      text: `끝난 이슈 ${t.pack.length}건`, keys: [packKey(t)], icon: 'expand_more'});
    cover(ctx, u - r, v - r, u + r + (root ? 0 : 110), v + r + (root ? 28 : 0));
  }
}
/* 남은 것이 한 화면을 넘으면, 자리를 덜 쓰고 남은 것이 많은 가지를 가운데 가까이 둔다 */
function denseInside(kids) {
  const cost = t => 1 + (t.packed.length ? 1.4 : 0) + sum(t.kids, cost), out = [];
  const list = [...kids].sort((a, b) => cost(a) / a.left - cost(b) / b.left || byBorn(a, b));
  list.forEach((t, i) => i % 2 ? out.unshift(t) : out.push(t));
  return out;
}
function shiftDown(t, by) {
  for (const kid of below(t)) {
    kid.v += by;
    shiftDown(kid, by);
  }
  if (t.pack && t.depth) t.packV += by;
  if (t.headV != null) t.headV += by;
}
function stackWide(ctx, {lead, step, pad}) {
  const {tree, space, row, issues} = ctx;
  let y = 0;
  const stack = t => {
    const top = y, seats = [], nextU = t.u + (t.depth ? step : FIRST_COL);
    for (const kid of t.kids) {
      kid.u = kid.bead ? t.u + 16 : nextU;
      stack(kid);
      seats.push(kid.v);
    }
    if (t.shown.length) {
      t.headU = nextU;
      t.headV = y + row / 2;
      y += row;
      for (const kid of t.shown) {
        kid.u = nextU;
        stack(kid);
        seats.push(kid.v);
      }
    }
    if (t.pack && t.depth) {
      const half = Math.max(t.packR, row / 2);
      t.packU = nextU + t.packR - 6;
      t.packV = y + 6 + half;
      y += 2 * half + 12;
      seats.push(t.packV);
    }
    if (!t.depth) return;
    if (!seats.length) {   /* 잎 — 이름이 오른쪽에 선다 */
      t.label = toned(ctx, tag(ctx, t.id, 'done', clamp(space.w - lead - t.u - 48, 140, 300)));
      const h = Math.max(row, t.label.h + pad);
      t.v = y + h / 2;
      y += h;
      return;
    }
    t.v = (seats[0] + seats[seats.length - 1]) / 2;
    if (t.bead) return;
    /* 길목 — 이름은 점 위에. 가지가 위로 안 올라가면 조금 더 길게 적는다 */
    const straight = below(t).length === 1 && !t.pack && below(t)[0].kids.length < 2;
    t.label = toned(ctx, tag(ctx, t.id, 'done', step - (straight ? 28 : 74), 2));
    t.label.above = true;
    const need = t.label.h + Math.max(radius(issues, t.id), 14) + 14 - (t.v - top);
    if (need <= 0) return;
    t.v += need;
    shiftDown(t, need);
    y += need;
  };
  stack(tree);
  shiftDown(tree, -y / 2);
  ctx.end = y / 2;
}

/* ── 폰의 가지 ── 이슈마다 한 줄. 송이는 가지가 끝나는 곳에 나란히 눕는다 — 남은 이름이 먼저 위에 모인다 ── */
function placeTall(ctx, titleBottom) {
  const {tree, plan, right, row, text} = ctx;
  let deepest = 0;
  (function indent(t, lane) {
    t.lane = lane;
    deepest = Math.max(deepest, lane);
    below(t).forEach(kid => indent(kid, lane + (kid.bead && t.bead ? 0 : 1)));
  })(tree, 0);
  const lane = clamp(130 / Math.max(1, deepest), 8, 26), waiting = [];
  let y = titleBottom + 4;
  const hasPack = t => t.packed.length > 0 || below(t).some(hasPack);

  const layLine = (line, x, x0) => {   /* 송이 한 줄과 그 이름 */
    const half = Math.max(row / 2, ...line.map(t => t.packR)), keys = line.map(packKey), label = `끝난 이슈 ${sum(line, t => t.pack.length)}건`;
    y += 18;
    const top = y - 4, middle = y + half, beside = x + text.wide(label, SMALL_BOLD) + 14 <= right;
    for (const t of line) t.packU = middle;
    y += 2 * half;
    plan.captions.push({x: beside ? x - 6 : Math.max(0, x0), y: beside ? middle : y + 14, align: 'l', text: label, keys, icon: 'expand_more'});
    if (!beside) y += 28;
    plan.bands.push({keys, y0: top, y1: y + 4});
    y += 6;
  };
  const layPacks = atEnd => {
    if (!waiting.length) return;
    const list = waiting.splice(0).sort((a, b) => a.lane - b.lane), x0 = atEnd ? -8 : (list[0].lane + .7) * lane;
    let x = x0, line = [];
    for (const t of list) {
      if (line.length && x + 2 * t.packR > right) {
        layLine(line, x, x0);
        line = [];
        x = x0;
      }
      t.packV = x + t.packR;
      x += 2 * t.packR + 14;
      line.push(t);
    }
    layLine(line, x, x0);
  };
  const beadRow = t => {
    t.v = t.lane * lane;
    t.u = y + 6;
    if (t.runStart) plan.captions.push({x: t.v + 14, y: y + 22, align: 'l', text: `사이 ${t.runStart}건`, keys: [t.runKey], icon: 'expand_more'});
    const h = t.kids[0].bead ? 11 : 44;   /* 마지막 구슬 밑에 「사이 N건」이 설 자리를 둔다 */
    /* 구슬이 선 띠를 눌러도 펼쳐진다. 구슬 하나하나는 손가락보다 작다 */
    plan.bands.push({keys: [t.runKey], y0: t.runStart ? y - 4 : y, y1: y + h});
    y += h;
  };
  const nameRow = t => {
    t.v = t.lane * lane;
    t.label = toned(ctx, tag(ctx, t.id, 'done', right - t.v - LABEL_GAP));
    const h = Math.max(row, t.label.h + 14);
    t.u = y + (h - t.label.h) / 2 + t.label.lineHeight / 2;
    plan.bands.push({id: t.id, y0: y, y1: y + h, x0: t.v - 16});
    y += h;
  };
  const oneRow = t => t.bead ? beadRow(t) : nameRow(t);
  const stack = t => {
    t.kids.sort((a, b) => hasPack(a) - hasPack(b) || a.total - b.total || byBorn(a, b));
    for (const kid of t.kids) {
      layPacks(false);
      oneRow(kid);
      stack(kid);
    }
    if (t.shown.length) {
      layPacks(false);
      t.headV = y + row / 2;
      plan.bands.push({keys: [packKey(t)], y0: y, y1: y + row});
      y += row;
      for (const kid of t.shown) {
        oneRow(kid);
        stack(kid);
      }
    }
    if (t.pack) waiting.push(t);
  };
  tree.u = 0;
  tree.v = 0;
  stack(tree);
  layPacks(true);
  ctx.end = y;
  walk(tree, t => {
    if (t.headV != null) plan.captions.push({x: (t.lane + 1) * lane - 6, y: t.headV, align: 'l', text: doneCount(t), keys: [packKey(t)], icon: 'expand_less'});
    if (!t.depth) return;
    if (t.label) t.label.side = 'r';
    addDot(ctx, t.id, t.v, t.u, {label: t.label || null, r: beadRadius(ctx, t), rank: rankOf(t), opens: t.bead ? [t.runKey] : null});
  });
  cover(ctx, 0, 0, 0, y);
}

/* ── 줄기 ── 이어진 이슈마다 가운데에서 거기까지 실 한 가닥. 같은 길을 가는 실은 나란히 묶인다 ── */
function drawThreads(ctx) {
  const {tree, plan, wide, issues} = ctx, across = id => wide ? plan.dots.get(id).y : plan.dots.get(id).x;
  const along = id => wide ? plan.dots.get(id).x : plan.dots.get(id).y;
  const hanging = wide && tree.pack;   /* 넓은 창에서 가운데의 송이는 밑으로 따로 늘어진다 */
  const order = t => {   /* 이 가지를 지나는 실의 차례 — 위로 갈 실은 위에 */
    const items = below(t).map(kid => ({u: kid.u, v: kid.v, ids: order(kid), kid}));
    if (t.pack && !(hanging && !t.depth)) items.push({u: t.packU, v: t.packV, ids: [...t.pack].sort((a, b) => across(a) - across(b)), pack: t});
    items.sort((a, b) => wide ? a.v - b.v : b.u - a.u || a.v - b.v);
    const half = items.length >> 1, own = t.depth ? [t.id] : [];
    t.items = items;
    t.ids = [...items.slice(0, half).flatMap(i => i.ids), ...own, ...items.slice(half).flatMap(i => i.ids)];
    return t.ids;
  };
  const paths = new Map(), total = order(tree).length, spread = n => Math.min(2.4, (wide ? 40 : 30) / Math.max(1, n));
  /* 점으로 드는 다발은 점 폭 안으로 모인다 */
  const pinch = (r, n) => Math.min(1, 1.3 * r / (n * spread(n)));
  const run = t => {
    const n = t.ids.length, pinched = pinch(t.depth ? radius(issues, t.id) : ctx.meRadius, n);
    const offset = new Map(t.ids.map((id, i) => [id, (i - (n - 1) / 2) * spread(n)]));
    for (const item of t.items) {
      const m = item.ids.length, tight = item.kid ? pinch(radius(issues, item.kid.id), m) : 1;
      item.ids.forEach((id, j) => {
        const path = paths.get(id) || [], off = offset.get(id);
        paths.set(id, path);
        const u1 = item.pack ? along(id) : item.u, v1 = item.pack ? across(id) : item.v + (j - (m - 1) / 2) * spread(m) * tight;
        path.push(...strand(ctx, t, item, {u1, v1, off, pinched}));
      });
      if (item.kid) run(item.kid);
    }
  };
  run(tree);
  const many = total > 40, thin = many ? Math.max(.1, 12 / total) : .42;
  for (const [id, path] of paths) {
    if (isOpen(issues, id)) addThread(ctx, id, path, 'live', 2);
    else addThread(ctx, id, path, 'flow', many ? .9 : 1.2, thin);
  }
  if (!hanging) return;
  const crowded = tree.pack.length > 40;
  for (const id of tree.pack) {
    const d = plan.dots.get(id);
    addThread(ctx, id, bezier([0, 0], [d.x * .1, 30], [d.x * .4, d.y - tree.packR * .9], [d.x, d.y], 20), 'flow', crowded ? .8 : 1.1, crowded ? .22 : .42);
  }
}
/* 실 한 가닥의 한 구간 — 어미 점에서 나와 제 자리로 벌어져 곧게 가다가, 꺾여 다음 점으로 든다 */
function strand(ctx, t, item, {u1, v1, off, pinched}) {
  const {wide, at} = ctx, reach = (item.pack ? item.u - item.pack.packR : u1) - t.u, side = Math.abs(v1 - t.v - off);
  let bend;
  if (wide) bend = Math.min(item.pack ? 150 : t.depth ? 78 : 96, reach * .5);
  else if (item.pack) bend = Math.min(reach * .7, 22 + side * .16);
  else bend = Math.min(28, reach * .8);
  const fan = Math.min(34, reach - bend), turn = t.u + reach - bend, v0 = t.v + off;
  const path = [at(t.u, t.v + off * pinched), at(t.u + fan * .5, t.v + off * (pinched + 1) / 2), at(t.u + fan, v0)];
  if (turn > t.u + fan) path.push(at(turn, v0));
  const middle = turn + (u1 - turn) * .5;
  return [...path, ...bezier([turn, v0], [middle, v0], [middle, v1], [u1, v1], 14).slice(1).map(p => at(...p))];
}

/* ── 온 길 ── 가까운 둘과 처음은 이름까지, 사이가 길면 구슬로 ── */
function placeAncestors(ctx) {
  const {issues, plan, read, wide, right, opened} = ctx, {anc, me} = read, n = anc.length, close = 2;
  const folds = n > close + 3 && !opened.has('a'), tail = n && issues.hub(anc[n - 1]) ? 2 : 1;
  let u = wide ? -26 : -22;
  anc.forEach((id, i) => {
    const bead = folds && i >= close && i < n - tail, afterBeads = folds && i === n - tail;
    const label = bead ? null : tag(ctx, id, 'anc', wide ? 148 : right - LABEL_GAP, wide ? 4 : 2), h = label ? Math.max(44, label.h + 14) : 0;
    if (wide) u -= bead ? (i === close ? 90 : 14) : afterBeads ? 100 : 170;
    else u -= bead ? (i === close ? 24 : 11) : afterBeads ? 16 + h / 2 : h;
    const x = wide ? u : 0, y = wide ? 0 : label ? u + (h - label.h) / 2 + label.lineHeight / 2 : u;
    if (label) label.side = wide ? 'top' : 'r';
    if (label && !wide) plan.bands.push({id, y0: u, y1: u + h});
    addDot(ctx, id, x, y, {role: 'up', r: issues.hub(id) ? 13 : bead ? Math.min(4.5, radius(issues, id)) : radius(issues, id),
      side: read.side[id] || 0, label, rank: 150 - i, opens: bead ? ['a'] : null});
    if (wide) cover(ctx, x - 80, -(label ? label.h + 24 : 8), x, 10);
    else cover(ctx, x, y - 24, x, y + 10);
  });
  const chain = [me, ...anc].map(id => plan.dots.get(id));
  for (let i = 0; i + 1 < chain.length; i++) {
    const child = chain[i], parent = chain[i + 1];
    addThread(ctx, child.id, [[parent.x, parent.y], [child.x, child.y]], parent.hub ? 'hub' : 'path', 2.4);
  }
  if (!folds) return;
  const first = plan.dots.get(anc[close]), last = plan.dots.get(anc[n - tail - 1]), x = (first.x + last.x) / 2, y = (first.y + last.y) / 2;
  const caption = {text: `사이 ${n - tail - close}건`, keys: ['a'], icon: 'expand_more'};
  plan.captions.push(wide ? {...caption, x, y: -20, align: 'c'} : {...caption, x: 14, y, align: 'l'});
  if (!wide) plan.bands.push({keys: ['a'], y0: Math.min(y - 22, last.y - 6), y1: Math.max(y + 22, first.y + 6)});
}

/* ── 언급한 이슈와 언급된 곳 ── 이어진 일이 아니니 회색 송이로 물러서 있다가 누르면 펼쳐진다 ── */
function mentionCaption(ctx, list, word, room) {
  const {text} = ctx, parts = new Map(), fits = s => text.wide(s, SMALL_BOLD) <= room;
  for (const o of list) parts.set(o.word, (parts.get(o.word) || 0) + 1);
  let s = [...parts].map(([w, n]) => `${w || word} ${n}건`).join(', ');
  if (!fits(s)) s = s.replace(/이 이슈(가|에서) /, '');
  if (!fits(s) && parts.size > 1) s = s.split(', ')[0] + ` 외 ${list.length - [...parts][0][1]}건`;
  return s;
}
function mentionThread(ctx, id, x, y, i) {
  const bow = 13 + Math.min(10, i * 1.4 + 4);   /* 폰: 왼쪽으로 부푼 정도 */
  const path = ctx.wide ? bezier([0, 0], [0, y * .8], [x * .4, y], [x, y], 24) : bezier([0, 0], [-bow * 1.33, y * .12], [-bow * 1.33, y * .88], [x, y], 28);
  addThread(ctx, id, path, 'ment', 1);
}
function mentionLump(ctx, rest, cx, cy) {
  const ids = rest.map(o => o.id);
  placeSeeds(ctx, ids, cx, cy, seedGap(ids.length, ctx.wide), {far: true, rank: -20});
  for (const id of ids) mentionThread(ctx, id, ctx.plan.dots.get(id).x, ctx.plan.dots.get(id).y, 4);
}
function placeMentions(ctx, list, key, word) {
  if (!list.length) return;
  const {opened, wide, right, read} = ctx, alone = !read.down.length;
  const open = opened.has(key) !== alone;   /* 이어진 것이 없는 이슈에서는 처음부터 펼친다 */
  const most = !open ? 0 : opened.has(key + 'z') || !alone ? 60 : wide ? 7 : 6;
  const shown = !open ? [] : list.length <= most + 2 ? list : list.slice(0, most), rest = list.slice(shown.length);
  const caption = mentionCaption(ctx, list, word, wide ? 220 : right - 2 * packRadius(list.length, wide) - 24);
  const g = {list, key, shown, rest, caption, leftward: key === 'm', restR: rest.length ? packRadius(rest.length, wide) : 0};
  if (shown.length) listMentions(ctx, g); else foldMentions(ctx, g);
}
function foldMentions(ctx, {key, rest, caption, leftward, restR}) {
  const {plan, wide, row, tree, text} = ctx, soft = {text: caption, keys: [key], icon: 'expand_more'};
  if (wide) {
    /* 가운데 송이의 양옆. 그 송이가 크면 밑으로 내려선다 */
    const packR = tree.pack ? tree.packR : 0, big = packR > 60, away = big ? 96 : tree.pack ? Math.max(packR, 34) + restR + 60 : 60 + restR;
    const cx = leftward ? -away : away, cy = 58 + (big ? 2 * packR + 32 + restR : Math.max(restR, packR));
    mentionLump(ctx, rest, cx, cy);
    plan.captions.push({...soft, x: cx, y: cy + restR + 14, align: 'c'});
    cover(ctx, cx - 80, 0, cx + 80, cy + restR + (text.wide(caption, SMALL_BOLD) > 150 ? 40 : 28));
    return;
  }
  const h = Math.max(row, 2 * restR + 8), y = ctx.groupY;
  mentionLump(ctx, rest, restR - 8, y + h / 2);
  plan.captions.push({...soft, x: 2 * restR + 2, y: y + h / 2, align: 'l'});
  plan.bands.push({keys: [key], y0: y, y1: y + h});
  ctx.groupY += h;
  cover(ctx, 0, 0, 0, ctx.groupY);
}
function listMentions(ctx, {key, shown, rest, caption, leftward, restR}) {
  const {plan, wide, row, right, tree, issues, read} = ctx, dir = leftward ? -1 : 1, h = Math.max(row, 34);
  const x = !wide ? 0 : leftward ? -70 : tree.kids.length || tree.shown.length ? FIRST_COL : 140;
  let y = !wide ? ctx.groupY : leftward ? 50 : Math.max(40, ctx.end + 16);
  plan.captions.push({x: wide ? x - dir * 6 : -6, y: y + row / 2, align: wide && leftward ? 'r' : 'l', text: caption, keys: [key], icon: 'expand_less'});
  if (!wide) plan.bands.push({keys: [key], y0: y, y1: y + row});
  y += row;
  shown.forEach((o, i) => {
    const width = wide ? 290 : right - LABEL_GAP, open = isOpen(issues, o.id), cy = y + h / 2;
    const label = noted(ctx, tag(ctx, o.id, 'ment', width), [o.word, open ? lasting(issues, o.id) : ''].filter(Boolean).join(' · '), width);
    if (!read.down.length) label.tone = 'text';
    label.side = wide && leftward ? 'l' : 'r';
    addDot(ctx, o.id, x, cy, {role: 'ment', far: true, r: Math.min(9, radius(issues, o.id) * .85), label, rank: 20 - i});
    if (!wide) plan.bands.push({id: o.id, y0: y, y1: y + h});
    mentionThread(ctx, o.id, x, cy, i);
    y += h;
  });
  if (rest.length) {
    const half = Math.max(row / 2, restR + 4), keys = [key + 'z'];
    mentionLump(ctx, rest, wide ? x + dir * (restR - 6) : restR - 8, y + half);
    plan.captions.push({x: wide ? x + dir * (2 * restR + 2) : 2 * restR + 2, y: y + half, align: wide && leftward ? 'r' : 'l',
      text: `그 밖에 ${rest.length}건`, keys, icon: 'expand_more'});
    if (!wide) plan.bands.push({keys, y0: y, y1: y + 2 * half});
    y += 2 * half;
  }
  if (wide) {
    cover(ctx, leftward ? x - 310 : x, 0, leftward ? x : x + 310, y);
  } else {
    ctx.groupY = y + 4;
    cover(ctx, 0, 0, 0, ctx.groupY);
  }
}

/* ── 카메라 ───────────────────────────────────────────────────────── */
/* 처음 자리 — 이름이 제 크기로 서는 배율 1 에서, 온 곳과 남은 것이 함께 들게 */
AL.aim = (plan, pane) => {
  const {insets: edge, top} = pane, foot = edge.b ? 12 : pane.foot, w = pane.w - edge.l - edge.r, h = pane.h - edge.t - edge.b - top - foot, box = plan.all;
  const spots = plan.lives.map(id => plan.dots.get(id)), me = plan.dots.get(plan.me), tall = box.y1 - box.y0;
  let x, y;
  if (plan.wide) {
    x = box.x1 - box.x0 <= w - 40 ? (box.x0 + box.x1) / 2 : Math.max(box.x0 - 20, -plan.lead) + w / 2;
    if (tall <= h) y = (box.y0 + box.y1) / 2;
    else y = Math.min(clamp(0, box.y0 + h / 2, box.y1 - h / 2), h / 2 - me.centre.h - 40);   /* 가운데 제목은 늘 다 보인다 */
  } else {
    const last = spots.length ? Math.max(...spots.map(d => d.y + d.label.h - 6)) : plan.family.y1;
    let y0 = box.y0;
    if (tall > h) {
      if (edge.b) y0 = -20;
      else if (last - y0 > h) y0 = Math.min(last - h, -26);
    }
    x = w / 2 - plan.margin;
    y = y0 + h / 2;
  }
  return {x, y: y + (foot - top) / 2, k: 1};
};
/* 카메라가 다닐 수 있는 범위 */
AL.cage = (plan, pane) => {
  const box = plan.all, x1 = plan.wide ? box.x1 + 20 : Math.max(box.x1 + 20, pane.w / 2 * (box.y1 - box.y0 + 100) / pane.h);
  return {x0: box.x0 - 20, x1, y0: box.y0 - 30, y1: box.y1 + 70};
};
/* 전체가 드는 카메라. `fit` 은 범위가 꼭 맞는 배율이다 */
AL.wholeView = (plan, pane, fit) => {
  const box = plan.all, y = (box.y0 + box.y1) / 2;
  return plan.wide ? {x: (box.x0 + box.x1) / 2, y, k: fit} : {x: (pane.w / 2 - plan.margin) / fit, y: y + 24 / fit, k: fit * .94};
};

/* ── 이름 놓기 ── 급한 것부터 놓고, 자리가 겹치면 안 적는다. 단추가 선 자리(blocks)에도 안 적는다 ── */
const meets = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
/* 화면의 1px 이 셈의 자리로 얼마인가 — 누르는 줄의 높이가 44px 나 32px 라 안다. 떠 있는 것과 재는 자리에 쓴다 */
const onePx = pane => pane.row / (pane.touch ? 44 : 32);
/* 「위에 N건 더」의 윗변. 첫 문장이나 단추 줄에서 4px 넘게 띄운 `top` 에서 그만큼만 올라붙는다 */
const topEdge = pane => pane.top - Math.min(4, 4 * onePx(pane));
const dotSize = AL.dotSize = k => Math.pow(k, .6);   /* 멀어져도 점은 덜 줄어든다 */
/* 한 화면 분의 종이. boxes 는 이미 찬 자리, spots 는 누르면 펼치거나 접는 자리, whole 은 이름이 화면 안에 다 선 이슈 */
function names(ctx, plan, pane, blocks, eye) {
  const sheet = {...ctx, plan, pane, blocks, eye, near: pane.k > NEAR, size: dotSize(pane.k), edge: pane.w - pane.insets.r,
    sx: x => x * pane.k + pane.ox, sy: y => y * pane.k + pane.oy, boxes: [...blocks], spots: [], whole: new Set(), under: [], over: []};
  const lost = nameCentre(sheet);
  for (const d of plan.dots.values()) {
    if (d.role === 'pack' || d.id === plan.me || d.r * sheet.size <= 3.5) continue;
    const r = d.r * sheet.size - 2;
    sheet.boxes.push({id: -2, x: sheet.sx(d.x) - r, y: sheet.sy(d.y) - r, w: 2 * r, h: 2 * r});
  }
  for (const [x, y, radius] of plan.lumps) {
    const r = radius * pane.k * .84;
    if (r > 24) sheet.boxes.push({id: -2, x: sheet.sx(x) - r, y: sheet.sy(y) - r, w: 2 * r, h: 2 * r});
  }
  const rank = d => d.id === eye ? 1e3 : d.rank;
  const list = [...plan.dots.values()].filter(d => d.id !== plan.me && (d.label || d.id === eye)).sort((a, b) => rank(b) - rank(a));
  for (const d of list) nameDot(sheet, d);
  if (sheet.near) for (const caption of plan.captions) nameCaption(sheet, caption);
  /* 폰에서는 송이가 누운 띠 전체가 펼치는 자리다 */
  if (sheet.near && !plan.wide) {
    for (const band of plan.bands) if (band.keys) sheet.spots.push({keys: band.keys, x: 0, y: sheet.sy(band.y0), w: pane.w, h: (band.y1 - band.y0) * pane.k});
  }
  /* 먼저 놓은 것이 위에 오게 거꾸로 그린다 */
  return {items: [...sheet.under.reverse(), ...sheet.over], boxes: sheet.boxes, spots: sheet.spots, whole: sheet.whole, lost};
}
const isFree = (sheet, box) => !sheet.boxes.some(b => meets(box, b));
/* 가운데 이슈의 글과 그것이 차지한 네모. 단추의 자리도 이 네모를 보고 정한다(placeMore) */
function centreWords({text}, plan, pane) {
  const d = plan.dots.get(plan.me), {no, title, sentence, h} = d.centre, runs = [];
  const x = d.x * pane.k + pane.ox, y = d.y * pane.k + pane.oy, r = d.r * dotSize(pane.k) + 5;
  const disc = {id: -1, x: x - r, y: y - r, w: 2 * r, h: 2 * r};
  if (pane.k <= NEAR) {
    const line = text.cut(title.join(' '), TITLE, plan.wide ? 260 : pane.w - x - r - 24), w = text.wide(line, TITLE);
    const left = plan.wide ? x - r - 12 - w : x + r + 11;
    runs.push({s: line, x: left, y: y + 6, font: TITLE, tone: 'text', align: 'left'});
    return {box: {id: d.id, x: left - 2, y: y - 14, w: w + 4, h: 26}, disc, runs};
  }
  const left = plan.wide ? x - r : x + r + 11, top = plan.wide ? y - Math.max(r, 24) - 10 - h : y - 24;
  const w = Math.max(...title.map(line => text.wide(line, TITLE)), ...sentence.map(line => {
    const [word, , at] = line[line.length - 1];
    return at + text.wide(word, SENTENCE);
  }));
  runs.push({s: no, x: left, y: top + 11, font: SMALL, tone: 'muted', align: 'left'});
  title.forEach((s, i) => runs.push({s, x: left, y: top + 32 + i * TITLE_LINE, font: TITLE, tone: 'text', align: 'left'}));
  const under = top + 31 + title.length * TITLE_LINE;
  sentence.forEach((line, i) => {
    for (const [s, tone, at] of line) runs.push({s, x: left + at, y: under + i * SENTENCE_LINE, font: tone === 'live' ? SENTENCE_BOLD : SENTENCE, tone, align: 'left'});
  });
  return {box: {id: d.id, x: left - 2, y: top - 2, w: w + 4, h: h + 6}, disc, runs};
}
/* -> 다 못 적은 줄의 수 */
function nameCentre(sheet) {
  const {box, disc, runs} = centreWords(sheet, sheet.plan, sheet.pane), {kept, lost} = stopBefore(sheet, runs);
  sheet.boxes.push(box, disc);
  sheet.under.push({kind: 'me', id: box.id, runs: kept});
  return lost;
}
/* 떠 있는 것의 네모는 이름이 바짝 붙지 않게 위아래로 2px 씩 부풀어 온다. 바로 밑에 서도 되는 글과 단추는 그 부푼 만큼을 눈감는다 */
const trimmed = pane => {
  const by = 3 * onePx(pane);   /* 2px 에 px 를 정수로 깎아 재는 오차 1px */
  return b => ({...b, y: b.y + by, h: b.h - 2 * by});
};
/* 끌다 보면 글이 못 비키는 단추(맨 위의 줄, 「#번호 열기」, ＋) 밑으로 든다. 가리는 줄은 그 앞에서 「…」로 멈추고, 앞에 자리가 없으면 안 적는다 */
function stopBefore({text, blocks, pane}, runs) {
  const kept = [], solid = blocks.map(trimmed(pane));
  let lost = 0, stopped = null;
  for (const run of runs) {   /* 한 줄이 낱말 여럿으로 온다. 줄의 이름은 y 다 */
    if (run.y === stopped) continue;
    const size = run.font[0], box = {x: run.x, y: run.y - size * .8, w: text.wide(run.s, run.font), h: size * 1.05};
    const walls = solid.filter(b => meets(box, b)), before = kept[kept.length - 1];
    if (!walls.length) {
      kept.push(run);
      continue;
    }
    stopped = run.y;
    lost++;
    const end = Math.min(...walls.map(b => b.x)) - 4, cutTo = q => ({...q, s: text.cut(q.s, q.font, end - q.x, true)});
    if (end - run.x >= 60) kept.push(cutTo(run));
    else if (before && before.y === run.y) kept[kept.length - 1] = cutTo(before);
  }
  return {kept, lost};
}
/* 이 점에 적어 볼 이름들 — 앞의 것부터. 안 들면 `nameDot` 이 줄인 것을 뒤에 더한다 */
function candidates(sheet, d, x) {
  const {plan, pane, near} = sheet, hot = d.id === sheet.eye;
  const label = d.label || {...tag(sheet, d.id, 'done', 260, 2), side: x > pane.w - 300 ? 'l' : 'r', pop: true};
  if (!near && !hot) {   /* 멀리서는 안 끝난 것만, 한 줄로 */
    return d.open && !d.far ? [{...tag(sheet, d.id, label.kind, Math.max(24, plan.wide ? 230 : pane.w - x - 34), 1), side: label.side}] : [];
  }
  const cutShort = near && hot && d.label && label.lines.length < 3 && /…$/.test(label.lines[label.lines.length - 1]);
  return cutShort ? [{...tag(sheet, d.id, label.kind, Math.max(label.w, 240), 4), side: label.side, pop: true}, label] : [label];
}
/* 이름이 설 자리 — 글의 왼쪽 위 */
function seatOf(sheet, d, label, x, y) {
  const r = d.r * sheet.size, off = Math.max(LABEL_GAP, r + 8);
  if (sheet.plan.wide && label.side === 'r' && sheet.edge - x - off < 90) return null;
  if (label.side === 'up') return {x: x - r + 2, y: y - Math.max(r, 14) - 6 - label.h};
  if (label.side === 'top') return {x: Math.max(6, x - label.w / 2), y: y - r - 8 - label.h};
  return {x: label.side === 'l' ? x - off - label.w : x + off, y: y - (sheet.plan.wide || label.pop ? label.h : label.lineHeight) / 2};
}
function nameDot(sheet, d) {
  const {pane, near, edge} = sheet, x = sheet.sx(d.x), y = sheet.sy(d.y), hot = d.id === sheet.eye;
  if (x < -340 || x > pane.w + 340 || y < -60 || y > pane.h + 60) return;
  const tries = candidates(sheet, d, x);
  while (tries.length) {
    const label = tries.shift(), seat = seatOf(sheet, d, label, x, y);
    if (!seat) continue;
    const box = {id: d.id, x: seat.x - 2, y: seat.y, w: label.w + 4, h: label.h}, live = label.kind === 'live';
    const shorter = (width, most) => tries.push({...tag(sheet, d.id, label.kind, width, most), side: label.side, tone: label.tone, short: true});
    if (near && !live && !hot && (label.side === 'r' || label.side === 'up') && box.x + box.w > edge + 2) {
      if (!label.short && seat.x < edge - 100) shorter(edge - seat.x - 8, label.lines.length);
      continue;
    }
    if (!label.pop && !isFree(sheet, box)) {
      /* 단추가 이름의 뒤쪽을 가리면 그 앞까지만 적는다 */
      const wall = near && !live && !label.short && label.side === 'r' && label.lines.length === 1 && sheet.blocks.find(b => b.x > seat.x + 100 && meets(box, b));
      if (wall) shorter(wall.x - seat.x - 6, 1);
      continue;
    }
    sheet.boxes.push(box);
    if (box.x >= 0 && box.x + box.w <= edge + 4 && box.y >= 0 && box.y + box.h <= pane.h - pane.insets.b) sheet.whole.add(d.id);
    const item = {kind: 'label', id: d.id, hot, runs: labelRuns(sheet, label, seat, hot)};
    if (label.pop) sheet.over.unshift({...item, ground: {x: box.x - 4, y: box.y - 4, w: box.w + 8, h: box.h + 8}});   /* 짚은 이름은 바탕을 깔고 덮는다 */
    else sheet.under.push(item);
    return;
  }
}
function labelRuns({text}, label, seat, hot) {
  const align = {l: 'right', top: 'center'}[label.side] || 'left', live = label.kind === 'live';
  const x = align === 'left' ? seat.x : align === 'right' ? seat.x + label.w : seat.x + label.w / 2;
  const tone = live || label.kind === 'anc' || label.tone || hot ? 'text' : 'muted', noteTone = live ? 'live' : 'muted';
  const runs = [], noteWide = label.note ? text.wide(label.note, label.noteFont) : 0;
  const name = (s, x, y, a) => runs.push({s, x, y, font: label.font, tone, align: a});
  const note = (x, y, a) => runs.push({s: label.note, x, y, font: label.noteFont, tone: noteTone, align: a});
  label.lines.forEach((s, i) => {
    const y = seat.y + (i + 1) * label.lineHeight - 5, w = text.wide(s, label.font);
    if (!label.inline || i < label.lines.length - 1) {
      name(s, x, y, align);
    } else if (align === 'right') {
      note(x, y, align);
      name(s, x - noteWide - 8, y, align);
    } else {
      const from = align === 'left' ? x : x - (w + 8 + noteWide) / 2;
      name(s, from, y, 'left');
      note(from + w + 8, y, 'left');
    }
  });
  if (label.note && !label.inline) note(x, seat.y + label.lines.length * label.lineHeight + 12, align);
  return runs;
}
function nameCaption(sheet, c) {
  const {text, pane, plan} = sheet, x = sheet.sx(c.x), y = sheet.sy(c.y), w = text.wide(c.text, SMALL_BOLD) + 18;
  const box = {id: -3, x: c.align === 'l' ? x : c.align === 'r' ? x - w : x - w / 2, y: y - 9, w, h: 18};
  if (c.align === 'c' && box.x < 8 && x > -20) box.x = 8;
  const off = box.x < 2 && c.align !== 'l' || box.x > pane.w || y < -20 || y > pane.h + 20;
  if (off || !isFree(sheet, box)) return;
  sheet.boxes.push(box);
  sheet.spots.push({keys: c.keys, x: box.x - 6, y: y - pane.row / 2, w: w + 12, h: pane.row});
  sheet.under.push({kind: 'caption', id: plan.me, icon: {name: c.icon, x: box.x + w - 8, y: y + 1, size: 18},
    runs: [{s: c.text, x: box.x, y: y + 4, font: SMALL_BOLD, tone: 'muted', align: 'left'}]});
}

/* ── 화면 밖에 남은 것 ── 안 끝난 이슈는 이름이 다 서거나, 어느 쪽에 몇 건이 더 있는지에 꼭 든다 ── */
const WAYS = AL.WAYS = {up: '위에', down: '아래에', left: '왼쪽에', right: '오른쪽에'};
const moreHeight = pane => Math.max(pane.row, 32);
AL.moreText = (way, n) => `${WAYS[way]} ${n}건 더`;
/* 「아래에 23건 더」 단추의 자리 — 비킬 것이 없을 때 */
AL.moreBox = (text, plan, pane, way, n) => {
  const h = moreHeight(pane), w = text.wide(AL.moreText(way, n), [pane.touch ? 15 : 14, 600]) + (pane.touch ? 52 : 44);
  const right = pane.w - pane.insets.r, middle = (pane.h - h) / 2, bottom = pane.h - pane.insets.b - pane.foot - h;
  if (way === 'left') return {x: 12, y: middle, w, h};
  /* 눕힌 폰은 오른쪽 가운데가 이름의 자리라 아래로 내린다 */
  if (way === 'right') return {x: right - 12 - w, y: pane.touch && plan.wide ? bottom : middle, w, h};
  return {x: right / 2 - w / 2, y: way === 'up' ? topEdge(pane) : bottom, w, h};
};
/* 단추의 자리 — 가운데의 글, 늘 떠 있는 것(blocks), 먼저 선 단추를 비켜선다. 제 변을 따라 가장 가까운 빈 데로 가고, 그 변에 빈 데가 없으면 안쪽으로 물러선다.
   last 는 바로 앞 프레임의 survey 다. 움직이는 동안에는 거기 섰던 자리가 비어 있으면 그대로 두어 단추가 튀지 않는다
   -> {more: {way: {ids, box}}, astray: 제 변에서 빈 데를 못 찾은 단추의 수} */
const CLEAR = 6;   /* 단추와 글 사이 */
function placeMore(ctx, plan, pane, gone, blocks, last) {
  const grow = (b, by) => ({x: b.x - by, y: b.y - by, w: b.w + 2 * by, h: b.h + 2 * by});
  const words = centreWords(ctx, plan, pane).box;   /* 글의 네모는 마지막 줄 밑에 5px 이 남는다 — 단추가 3px 까지 다가선다 */
  const taken = [{x: words.x - CLEAR, y: words.y, w: words.w + 2 * CLEAR, h: words.h - 3}, ...blocks.map(trimmed(pane))], more = {};
  let astray = 0;
  for (const [way, ids] of Object.entries(gone)) {
    if (!ids.length) continue;
    const home = AL.moreBox(ctx.text, plan, pane, way, ids.length), was = last && last.plan === plan && last.more[way];
    const seat = freeSeat(pane, way, home, was ? {...home, x: was.box.x + (was.box.w - home.w) / 2, y: was.box.y} : home, taken);
    const box = seat || home;   /* 빈 데가 아예 없으면 제자리에 서고 글이 그 앞에서 멈춘다(stopBefore) */
    if (!seat || (way === 'up' || way === 'down' ? box.y !== home.y : box.x !== home.x)) astray++;
    more[way] = {ids: [...ids], box};
    taken.push(grow(box, CLEAR));
  }
  return {more, astray};
}
/* want 가 비었으면 거기, 아니면 가장 가까운 빈 데, 없으면 undefined. home 은 비킬 것이 없을 때의 자리다 */
function freeSeat(pane, way, home, want, taken) {
  const {w, h} = home, x0 = 4, x1 = pane.w - pane.insets.r - 4 - w,   /* 비킬 때는 가장자리에 4px 까지 붙는다 */
    y0 = topEdge(pane), y1 = pane.h - pane.insets.b - pane.foot - h;
  const isFree = box => !taken.some(b => box.x < b.x + b.w - .01 && b.x < box.x + w - .01 && box.y < b.y + b.h - .01 && b.y < box.y + h - .01);
  if (isFree(want)) return want;
  const xs = [want.x, home.x, ...taken.flatMap(b => [b.x - w, b.x + b.w])].filter(x => x >= x0 && x <= x1);
  const ys = [want.y, home.y, ...taken.flatMap(b => [b.y - h, b.y + b.h])].filter(y => y >= y0 && y <= y1);
  const far = box => Math.abs(box.x - want.x) + Math.abs(box.y - want.y);
  const nearest = seats => seats.filter(isFree).sort((a, b) => far(a) - far(b))[0];
  const edge = way === 'up' || way === 'down' ? xs.map(x => ({x, y: home.y, w, h})) : ys.map(y => ({x: home.x, y, w, h}));
  return nearest(edge) || nearest(xs.flatMap(x => ys.map(y => ({x, y, w, h}))));
}
/* 처음 화면의 범례를 얼마나 보일까 — 다(all), 색 셋만(colors), 안 보임(none). 가운데의 글과 단추가 제자리에 서는 것 가운데 많이 보이는 쪽을 고른다.
   tightAt(보임) 은 그때 survey 의 tight 다. 범례를 걷어도 나아지지 않으면 걷지 않는다 */
AL.legendShow = tightAt => {
  let best = 'all', least = Infinity;
  for (const show of ['all', 'colors', 'none']) {
    const tight = tightAt(show);
    if (tight < least) [best, least] = [show, tight];
    if (!least) break;
  }
  return best;
};
function outside(plan, pane) {
  const right = pane.w - pane.insets.r, gone = {up: [], down: [], left: [], right: []}, top = topEdge(pane);
  const bottom = pane.h - pane.insets.b - (pane.insets.b ? 12 : pane.foot - 4), spare = moreHeight(pane) + 6;
  const sort = (from, to) => {
    for (const list of Object.values(gone)) list.length = 0;
    for (const id of plan.lives) {
      const d = plan.dots.get(id), label = d.label, x = d.x * pane.k + pane.ox, y = d.y * pane.k + pane.oy, beside = label && label.side === 'r';
      const low = !beside ? 0 : plan.wide ? label.h / 2 : label.h - label.lineHeight / 2;
      if (y + low > to) gone.down.push(id);
      else if (y < from) gone.up.push(id);
      else if (x > right - 40 || beside && x + 18 + label.w > right) gone.right.push(id);
      else if (x < pane.insets.l + 8) gone.left.push(id);
    }
  };
  sort(top, bottom);
  /* 단추가 서면 그 단추가 가리는 줄도 밖이다 */
  if (gone.up.length || gone.down.length) sort(gone.up.length ? top + spare : top, gone.down.length ? bottom - spare : bottom);
  return gone;
}
/* 화면 안에 있으나 이름이 못 선 이슈는 어느 쪽 수에 넣나 */
function nearestWay(plan, pane, id) {
  const d = plan.dots.get(id), dx = (d.x * pane.k + pane.ox) / pane.w - .5, dy = (d.y * pane.k + pane.oy) / pane.h - .5;
  if (plan.wide && Math.abs(dx) > Math.abs(dy)) return dx > 0 ? 'right' : 'left';
  return dy > 0 ? 'down' : 'up';
}
/* 이름과 화면 밖 수를 함께 정한다. 이름을 놓아 보고, 못 선 이슈가 있으면 수에 넣고 그 단추의 자리를 비운 채 다시 놓는다 — 수는 늘기만 해서 끝난다
   blocks 는 늘 떠 있는 것들의 네모, last 는 움직이는 동안의 바로 앞 결과다(placeMore)
   -> {items, boxes, spots, more: {way: {ids, box}}, tight: 가운데의 글이 비좁은 정도(0 이면 넉넉하다), plan} */
AL.survey = (ctx, plan, pane, {blocks = [], eye = -1, count = true, last = null} = {}) => {
  const gone = count && pane.k > .55 ? outside(plan, pane) : {up: [], down: [], left: [], right: []};
  for (;;) {
    const {more, astray} = placeMore(ctx, plan, pane, gone, blocks, last);
    const seen = names(ctx, plan, pane, [...blocks, ...Object.values(more).map(m => ({id: -2, ...m.box}))], eye);
    const counted = new Set(Object.values(gone).flat());
    const missing = count && pane.k > NEAR ? plan.lives.filter(id => !seen.whole.has(id) && !counted.has(id)) : [];
    if (!missing.length) return {...seen, more, plan, tight: astray + seen.lost * 10};
    for (const id of missing) gone[nearestWay(plan, pane, id)].push(id);
  }
};
/* 「아래에 23건 더」를 누르면 갈 카메라 — 그쪽에서 가장 가까운 이슈가 보이게 */
AL.toward = (plan, pane, camera, way, ids) => {
  const spots = ids.map(id => plan.dots.get(id)), nearer = {up: (a, b) => a.y > b.y, down: (a, b) => a.y < b.y, left: (a, b) => a.x > b.x, right: (a, b) => a.x < b.x}[way];
  const d = spots.reduce((a, b) => nearer(a, b) ? a : b), {k} = camera, y = d.y * k + pane.oy;
  const inside = y > pane.top && y < pane.h - pane.insets.b - pane.foot;
  if (way === 'left' || way === 'right') return {x: d.x + (way === 'right' ? -.1 : .1) * pane.w / k, y: d.y, k};
  if (inside) return {x: plan.wide ? d.x + .1 * pane.w / k : camera.x, y: d.y, k};   /* 안에 있으나 이름이 못 섰다 — 한가운데로 */
  return {x: camera.x, y: d.y + (way === 'down' ? 1 : -1) * pane.h * .22 / k, k};
};

/* ── 누른 자리 ────────────────────────────────────────────────────── */
AL.spotAt = (seen, x, y) => {
  const spot = seen.spots.find(s => x >= s.x && x <= s.x + s.w && y >= s.y && y <= s.y + s.h);
  return spot ? spot.keys : null;
};
/* 화면 자리 (x, y) 에서 `tol` 안의 이슈, 없으면 -1 */
AL.hit = (plan, seen, pane, x, y, tol) => {
  if (AL.spotAt(seen, x, y)) return -1;
  const wx = (x - pane.ox) / pane.k, wy = (y - pane.oy) / pane.k;
  if (!plan.wide && pane.k > NEAR && pane.k < 2.2) {   /* 폰: 줄 하나가 통째로 누르는 자리 */
    const band = plan.bands.find(b => wy >= b.y0 && wy < b.y1);
    return band && band.id >= 0 && wx >= (band.x0 ?? -26) ? band.id : -1;
  }
  let best = -1, gap = Infinity;
  for (const b of seen.boxes) {
    if (b.id < 0 || x < b.x - 4 || x > b.x + b.w + 4) continue;
    const dy = Math.abs(y - b.y - b.h / 2);
    if (dy > Math.max(b.h / 2 + 3, tol) || dy >= gap) continue;
    gap = dy;
    best = b.id;
  }
  if (best >= 0) return best;
  gap = tol;
  for (const d of plan.dots.values()) {
    const off = Math.max(0, Math.hypot(d.x - wx, d.y - wy) * pane.k - d.r * .5);
    if (off >= gap) continue;
    gap = off;
    best = d.id;
  }
  return best;
};

/* ── 자판과 낭독 ──────────────────────────────────────────────────── */
/* 화살표 쪽의 다음 점. 곧은 쪽이 가깝고, 이름 있는 점이 송이의 점보다 앞선다 */
AL.step = (plan, id, [dx, dy]) => {
  const from = plan.dots.get(id);
  let best = -1, least = Infinity;
  for (const d of plan.dots.values()) {
    const ax = d.x - from.x, ay = d.y - from.y, ahead = ax * dx + ay * dy, aside = Math.abs(ax * dy) + Math.abs(ay * dx);
    if (d.id === id || ahead < 1) continue;
    const cost = (ahead + aside * (aside > ahead ? 4 : 2)) * (d.role === 'pack' && from.role !== 'pack' ? 3 : 1);
    if (cost >= least) continue;
    least = cost;
    best = d.id;
  }
  return best;
};
/* 이 점에서 가운데까지의 길 — 짚으면 이 길만 또렷하다 */
AL.chainTo = (plan, id) => {
  const {me, read} = plan, out = new Set([me, id]);
  if (read.anc.includes(id)) {
    for (const above of read.anc) {
      out.add(above);
      if (above === id) break;
    }
  }
  for (let q = id; read.upOf.has(q); q = read.upOf.get(q)) out.add(q);
  return out;
};
/* 한 문장 — 이 그림이 답하는 것. 남은 것이 몰린 가지가 있으면 그 이름을 댄다 */
AL.answer = (read, issues) => {
  const n = read.down.length, {left} = read;
  if (!n) return read.anc.length ? '여기서 더 이어진 이슈는 없다' : '이 이슈에서 이어진 이슈는 없다';
  if (!left) return `여기서 이어진 ${n}건은 모두 끝났다`;
  const from = isOpen(issues, read.me) ? '이 이슈 말고도' : issues.hub(read.me) ? '여기서 나온 이슈가' : '끝난 이슈 뒤에';
  let t = read.tree;
  for (let next = t; next; next = t.kids.find(kid => kid.left > 1 && kid.left >= left * .6)) t = next;
  if (!t.depth) return `${from} ${left}건이 남았다`;
  return `${from} ${left}건이 남았다. ${t.left === left ? '모두' : t.left + '건은'} 「${nameOf(issues, t.id).split(' — ')[0]}」 쪽이다`;
};
})();
