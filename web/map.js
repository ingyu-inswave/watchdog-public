/* map — 「전체 지도」 화면(이슈 #20806 판 3). 이슈 전부를 점으로 세우고, 곳(많이 이어진 이슈의 덩이)의 이름을 누르면 그곳으로 다가가고, 점을 누르면 카드가 선다.
   자리와 크기와 이름의 셈은 web/map_layout.js(`MapLayout`), 무대와 손짓과 카드와 층과 찾기는 web/graphkit.js(`GK`) 가 맡는다. 여기는 그 둘을 잇는다:
   그리기, 다가가기, 고르기, 누르기의 차례, 제목을 나중에 받기, 되감기, 키, 주소(`#i=번호&p=곳&t=되감은 날&c=x,y,배율`), 묵은 답 갈기, 아직 셈하지 않았거나 못 읽은 때.
   쪽은 map_page.py 가 짓는다(#mp-root 의 data-cfg, #mp-first 의 첫 답).

   그림은 두 판에 나눠 선다. 바탕(draw)은 늘 같은 그림(선과 점)이고, 고른 것과 다가간 것에 따라 바뀌는 것(물러나게 하는 막, 도드라진 점, 이름)은 모두 얇은 판(over)이다.
   이름은 그림이 멎었을 때 놓는다. 손가락이 끄는 동안 프레임마다 놓으면 폰이 못 따라간다 — 움직이는 동안은 서 있는 이름이 제 점에 붙어 함께 가고(ride),
   오래 끌면 가끔만 다시 놓는다. 화면이 스스로 옮기는 동안(flying)은 놓지 않는다.

   폰의 뒤로와 Esc 가 걷는 층은 밑에서 위로 곳(inside), 되감기(rewound), 답을 기다리는 고르기(choosing)나 카드다. 되감는 동안에는 곳을 보다 왔어도 지도 전체의
   그날을 그리고, 되감기를 닫으면 보던 곳으로 돌아온다. */
(() => {
'use strict';
const D = document, root = D.getElementById('mp-root');
if (!root) return;
const GK = window.GK, ML = globalThis.MapLayout, G = GK.G, K = window.esqFeel.K, CFG = JSON.parse(root.getAttribute('data-cfg'));
const el = GK.el;
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v;
G.words = CFG.words;
GK.href = id => CFG.issue.replace('{id}', id);

const NEAR = 1.3;           /* 전체의 이 배를 넘게 다가가면 「전체 보기」가 선다 */
const CLOSE = 1.8;          /* 이보다 멀면 곳을 보는 것이라 이름이 먼저 눌린다. map_layout.js 가 이슈의 제목을 세우는 배율과 같다 */
const PLACE = 1e12;         /* 무대는 누른 것을 수 하나로 준다. 곳은 이만큼 더해 이슈 번호와 가른다 */
const FADE = 240;           /* 고르거나 다가갈 때 나머지가 물러나는 시간(ms) */
const RISE = 140;           /* 옮긴 뒤에 놓은 이름이 떠오르는 시간(ms) */
const RENEW = 150;          /* 끄는 동안 이름을 다시 놓는 가장 짧은 사이(ms) */
const SHARE = 8;            /* 이름 놓기가 끄는 시간의 이 몫을 넘지 않게 한다. 느린 기기에서는 사이가 저절로 벌어진다 */
const SLOW = 250;           /* 이만큼 답이 없으면 점에 고리가 돈다(ms) */
const GIVE_UP = 20000;      /* 이만큼 답이 없으면 못 읽은 것이다(ms) */
const BESIDE = 6;           /* 이름의 글자에서 이만큼 비켜 눌러도 그 이름이다(px) */
const VEIL = .86;           /* 물러난 그림을 덮는 바탕색의 짙기 */
const SPEED = 6;            /* 되감기가 1초에 가는 날 수 */
const STRIDE = 60;          /* 한 장에 이만큼(ms)보다 멀리 가지 않는다. 느린 기기에서는 점을 덜 그리지 않고 하루하루가 천천히 간다 */
const REBAKE = 300;         /* 움직이는 동안 끝난 점의 판을 다시 굽는 가장 짧은 사이(ms) */
const SPARE = .5;           /* 그 판이 그림보다 넓은 둘레 — 그림의 좁은 변에 대한 몫 */
const FAT = 1.5;            /* 판을 이 배율까지만 늘려 붙인다 */
const DEAR = 24;            /* 한 번 굽는 데 이보다 걸리는 기기는 줄이다가 바로 다시 구울 때 성기게 굽는다(ms) */
const LINGER = 1000;        /* 되감는 동안 이름을 다시 놓는 사이(ms). 그사이 남은 수만 바뀐다 */
const OLD = 30000;          /* 보고 있는 답이 이보다 묵었으면 화면이 다시 보일 때 새로 받는다(ms) */
const POLL = 3000;          /* 자리를 셈하는 동안 다 됐는지 묻는 사이(ms) */
const PATIENCE = 120000;    /* 셈을 이만큼 기다린다(ms) */

/* ── 지금 그림 ────────────────────────────────────────────────────── */
let model = null, plan = null, home = null;   /* home 은 전체가 드는 첫 자리의 카메라다 */
let place = null;                     /* 다가간 곳의 번호(0은 안 든 무리), 없으면 null */
let me = -1, near = null;             /* 고른 이슈와 그 이웃 [[번호, 이어 생김인가], …] — 그림에 있는 이웃만 */
let hot = -1;                         /* 마우스가 가리키는 것(누르기와 같은 수) */
let names = [], namesOf = '';         /* 서 있는 이름과, 그것이 무엇을 볼 때의 이름인가 */
let placedAt = -1e9, cost = 0;        /* 이름을 마지막으로 놓은 때와 걸린 시간 */
let stoodAt = -1e9;                   /* 떠오르기 시작한 때 */
let shiftedAt = -1e9, veiledAt = -1e9;/* 고른 것이 바뀐 때, 막이 드리운 때 */
let flying = false;                   /* 화면이 스스로 옮기는 중 */
let day = null, playing = false;      /* 되감은 때(첫날 0시부터 센 날수), 되감지 않으면 null. 저절로 가는 중인가 */
let scrubbing = false;                /* 손가락이 띠를 끄는 중 */
let before = null;                    /* 고르기 전의 자리 {카메라, 그때의 크기와 판, 전체였나}. 카드를 닫으면 거기로 돌아간다. 사람이 그림을 옮겼으면 null */
/* 크기가 바뀌기 전에 사람이 보던 그림 {그때의 크기, 판, 모형, 카메라, 고른 것}. 크기가 몇 번을 거쳐 바뀌든 그 크기로 돌아오면 이것이 그대로 선다.
   사람이 그림을 옮기거나 다른 것을 고르면 버린다(null) */
let held = null;
let shade = null;                     /* 지금 선 그림에서 카드가 덮은 몫. 카드가 없으면 null — 크기가 바뀌면 바탕이 먼저 고쳐 적으니 여기 남긴다 */
let steered = false;                  /* 폰을 돌린 뒤에 사람이 그림을 옮겼다 — 다시 돌리면 고른 것으로 다가가지 않고 옮긴 자리를 지킨다 */
let standing = false;                 /* 크기에 맞춰 세우는 중 */
let waiting = 0;                      /* 고른 이슈의 답을 기다리기 시작한 때, 안 기다리면 0 */
let staying = false;                  /* 층을 걷되 카메라는 그대로 두는 중 */
let handing = false;                  /* 기다리던 고르기를 카드에 넘기는 중 */
let order = new Map();                /* 번호 → 바탕에 그리는 차례. 겹친 점은 나중 것이 위에 보인다 */
let index = null;
const asked = new Set(), failed = new Set(), full = new Set();   /* 제목을 청한 곳, 그 가운데 못 받은 곳, 카드의 답을 받은 이슈 */

/* ── 틀과 단추 ────────────────────────────────────────────────────── */
root.querySelectorAll('.imap-msg').forEach(e => e.remove());
fillDown();
const F = GK.frame(root, {label: '전체 지도 그림', find: askFind, onFind: id => pick(id, true)});
/* 마우스로 눌렀으면 초점을 그림에 돌려준다 — 이어서 화살표로 옮길 수 있게 */
const thenPicture = act => e => {
  act();
  if (e.detail) F.host.focus({preventScroll: true});
};
const actions = Object.fromEntries([...root.querySelectorAll('[data-pact]')].map(b => [b.getAttribute('data-pact'), b]));
actions['mp-find'].onclick = () => F.find();
actions['mp-fit'].onclick = thenPicture(whole);
const rewindButton = el('button', {type: 'button', class: 'gk-tool', 'data-pact': 'mp-rewind', 'aria-pressed': 'false', onclick: turn},
  GK.icon('history'), '되감기');
F.tools.append(actions['mp-fit'], rewindButton, actions['mp-find']);
const mark = state => el('i', {class: 'imap-mark', 'data-s': state, 'aria-hidden': 'true'});
const sentence = el('p', {class: 'imap-say'});
const signs = el('p', {class: 'imap-key'}, el('span', {}, mark('doing'), CFG.words.doing), el('span', {}, mark('open'), `${CFG.words.open}, ${CFG.words.hold}`),
  el('span', {}, mark('done'), CFG.words.done), el('span', {}, '크고 밝을수록 이어진 이슈가 많다'));
const where = el('p', {class: 'imap-where'});   /* 지금 보는 것. 첫 문장이 걷히면 그 자리에 선다 */
F.cap.append(sentence, signs);
F.main.append(where);

/* 다가간 곳은 카드 밑의 층이다 — 폰의 뒤로와 Esc 가 카드, 되감기, 곳, 화면의 차례로 하나씩 걷는다 */
const inside = GK.layer({stay: true, onClose() {
  place = null;
  GK.state.set({p: null});
  shift();
  if (!staying) goHome(K.gkMove);
  tell();
}});
/* 답을 기다리는 동안에는 카드가 없다. 그사이의 뒤로와 Esc 가 고른 것부터 물리게 층을 하나 세워 두고, 카드가 서면 그 자리를 넘긴다 */
const choosing = GK.layer({stay: true, level: 2, onClose() { if (me >= 0 && !handing) unpick(); }});

async function ask(key, value, stop) {
  const url = new URL(CFG.data, location.href);
  if (key) url.searchParams.set(key, value);
  const r = await fetch(url, {cache: 'no-store', signal: stop});
  if (r.status === 404) throw Object.assign(new Error('없다'), {gone: true});
  const got = r.ok ? await r.json() : null;
  if (!got || !got.ok) throw new Error('못 읽었다');
  return got;
}
/* 지도 전체의 답 */
async function askMap() {
  const stop = new AbortController(), end = setTimeout(() => stop.abort(), GIVE_UP);
  try { return await ask('', '', stop.signal); } finally { clearTimeout(end); }
}
async function askFind(q) { return (await ask('find', q)).hits; }

/* ── 글자 ─────────────────────────────────────────────────────────── */
/* 재는 캔버스도 문서에 붙인다. 떼어 둔 캔버스는 문서의 언어(`lang`)를 몰라 그리는 것과 다른 글꼴로 잰다 */
const ruler = el('canvas', {hidden: true}), pencil = ruler.getContext('2d');
root.append(ruler);
let text = null;
function sharpen() {
  text = ML.text((s, px, weight) => {
    pencil.font = GK.font(px, weight);
    return pencil.measureText(s).width;
  });
}
sharpen();

/* ── 무대 ─────────────────────────────────────────────────────────── */
const S = GK.Stage(F.host, {
  bounds: {x0: 0, y0: 0, x1: 400, y1: 400}, max: 4, pad: ML.PAD, draw, over,
  hit: under,
  onTap: tapped,
  onHover: hover,
  onCamera() {
    if (plan && !flying && !standing && S.w === stood.w && S.h === stood.h) {   /* 크기가 바뀔 때 무대와 stand 가 옮기는 것은 사람의 것이 아니다 */
      if (held && !here(held)) steered = true;
      before = held = null;
    }
    remember();
    sync();
  },
  onRest() {
    if (!plan) return;   /* 무대를 짓는 도중에도 온다 — S 도 아직 없다 */
    flying = false;
    if (place !== null && me < 0 && day === null && !ML.stays(model, plan, place, S.cam, room())) leave();
    keep();
    sync();
    S.repaintOver();   /* 움직이는 동안의 마지막 장에는 이름이 제 점에 붙어만 있다 */
  },
});
/* 화면이 스스로 옮긴다. cam 은 셈(ML)의 카메라, 손이 닿으면 무대가 그만둔다 */
function fly(cam, ms = K.gkMove) {
  if (ms) {
    held = null;
    steered = false;
    send(ML.forFly(cam, S.insets), ms);
  } else S.jump([cam.x, cam.y, cam.k]);
}
/* 그림이 안 움직이는 비행에는 멎음(onRest)이 안 온다. 무대는 그런 비행을 안 세우니, 띄운 뒤에 물으면 표가 안 남는다 */
function send(to, ms) {
  flying = true;   /* 띄우는 자리에서 바로 오는 onCamera(움직임 줄이기)가 사람의 것으로 읽히지 않게 */
  S.fly(to, ms);
  flying = S.isMoving();
}
for (const type of ['pointerdown', 'wheel']) F.host.addEventListener(type, () => { flying = false; }, {capture: true, passive: true});

/* 그림 위의 글이 단추 줄에 닿으면 줄 밑에 선다(좁은 창, 큰 글자). 첫 문장은 전체를 볼 때의 줄로 잰다 — 다가가면 「전체 보기」가 더 서서, 그때 잰 것을 쓰면
   돌아온 첫 그림이 달라진다 */
let dropped = 0;   /* 첫 문장이 내려선 높이(px) */
function lower() {
  const near = F.main.hasAttribute('data-near');
  F.main.toggleAttribute('data-near', false);
  dropped = F.below(F.cap, true);
  F.main.toggleAttribute('data-near', near);
  F.below(where);
}
/* 곳으로 다가갈 때 비워 둘 둘레 — 위의 글과 폰의 아래 단추 줄 */
function room() {
  const i = S.insets, tall = S.w < S.h;   /* 누운 화면은 글과 단추가 왼쪽 귀퉁이에 있어 위아래를 안 막는다 */
  return {l: i.l, r: i.r, t: i.t + (tall ? 52 * GK.uz() + dropped : 0), b: Math.max(i.b, tall && GK.phone() ? 60 : 0)};
}
/* 전체가 드는 첫 자리. 세운 화면은 글 밑, 누운 화면은 글을 왼쪽에 두고 남는 폭만큼 오른쪽으로 비켜 선다 */
function homeCam(card) {
  const {offsetHeight: high, offsetWidth: broad, offsetTop: top} = F.cap, phone = GK.phone();
  if (day !== null) return ML.home(plan, {t: S.w < S.h ? where.offsetTop + where.offsetHeight + 4 : 0, b: bandHigh()});   /* 띠와 표시 한 줄 사이에 */
  if (card) return ML.home(plan, card);   /* 카드가 서면 글은 걷혀 있다 */
  if (S.w < S.h) return ML.home(plan, {t: top + high + 4, b: phone ? 56 : 0});
  /* 점이 없거나 하나면 그림의 폭과 높이가 모두 0이라 0/0 이 된다 */
  const {x0, y0, x1, y1} = plan.box, wide = x1 > x0 ? (x1 - x0) * S.h / (y1 - y0) : 0;
  const spare = S.w - covered - wide, least = clamp(spare * .6, 0, broad);
  /* 지도의 왼쪽 위 귀퉁이는 비어 있어 글과 조금 겹쳐 선다. 글자를 키워 안 끝난 점까지 덮으면 그만큼 더 비켜 선다 */
  const covers = cam => model.open.some(id => {
    const [x, y] = plan.at[id];
    return (x - cam.x) * cam.k + S.w / 2 < broad + 32 && (y - cam.y) * cam.k + S.h / 2 < top + high + 12;
  });
  let l = least, b = 0;
  const beside = () => {
    let cam = ML.home(plan, {l, r: covered, b});
    while (covers(cam) && l < broad + 32) cam = ML.home(plan, {l: l += 24, r: covered, b});
    return cam;
  };
  let cam = beside();
  /* 눕힌 폰은 「되감기」가 오른쪽 아래에 뜬다. 그 밑에 안 끝난 점이 들면 누를 수가 없어, 아래를 조금씩 더 비운다 — 점이 벗어나는 데까지만.
     폭에 걸린 지도는 위로만 올라가고, 높이에 걸리면 그만큼 작아진다 */
  const row = phone ? S.h - (rewindButton.getBoundingClientRect().top - F.host.getBoundingClientRect().top) : 0;
  while (b < row && underButton(cam)) {
    b = Math.min(row, b + 8);
    cam = beside();
  }
  return cam;
}
/* 첫 자리 cam 에서 「되감기」 밑에 드는 안 끝난 점이 있는가. 단추가 안 섰으면 네모가 0 이라 없다 */
function underButton(cam) {
  const r = rewindButton.getBoundingClientRect(), base = F.host.getBoundingClientRect();
  return r.width > 0 && model.open.some(id => {
    const x = (plan.at[id][0] - cam.x) * cam.k + S.w / 2 + base.left, y = (plan.at[id][1] - cam.y) * cam.k + S.h / 2 + base.top, rim = ML.radius(model, id, cam.k) + 4;
    return x > r.left - rim && x < r.right + rim && y > r.top - rim && y < r.bottom + rim;
  });
}
/* 무대는 화면 가운데를 그림의 네모 안에 둔다 — 점이 적은 작은 지도에서 글을 피해 선 자리가 거기에 걸린다 */
function setHome() {
  const {x, y, k} = homeCam(), b = plan.bounds, up = bandHigh() / 2 / k;   /* 띠가 덮은 만큼 가운데는 위에 있다 */
  home = {x: clamp(x, b.x0, b.x1), y: clamp(y - up, b.y0, b.y1) + up, k};
  letOut(k);
}
/* 무대는 전체 맞춤의 0.8배보다 멀어지지 않는다. 큰 글자로 첫 문장이 길거나 카드가 아래를 가리면 전체가 드는 배율이 그보다 멀다 */
function letOut(k) { S.opt.min = Math.min(plan.whole * .8, k); }
function goHome(ms) {
  if (!plan || !S.w || !S.h) return;
  setHome();
  fly(home, ms);
}
const isHome = (c = S.cam) => {
  return !!home && Math.abs(c.k / home.k - 1) < .02 && Math.hypot(c.x - home.x, c.y - home.y) * c.k < 3;
};

/* ── 바탕 그림 ────────────────────────────────────────────────────── */
/* 되감는 동안 바탕은 그날의 그림에 가려 있다. 닫을 때 바로 보이게 그려는 두되, 빈 조각을 섞어 한 장에 그리는 몫을 줄인다 — 되감기가 끊기지 않게 */
function* draw(ctx, v) {
  for (const _ of paint(ctx, v)) {
    yield;
    if (day !== null) for (let i = 0; i < 3; i++) yield;
  }
}
function* paint(ctx, v) {
  if (!model || !plan) return;
  const T = v.T, at = plan.at, z = v.k / plan.whole, faint = Math.min(.8, .4 + Math.max(0, z - 1.4) * .16), rim = Math.min(1, .42 + z * .14);
  const r = id => ML.radius(model, id, v.k), t = id => ML.tone(model, id, T.dark), {lines} = model;
  ctx.globalAlpha = faint * .8;
  yield* GK.lines(ctx, v, lines.pale, at, {width: .9});
  yield;
  ctx.globalAlpha = .62;
  yield* GK.lines(ctx, v, lines.across, at, {width: .8});
  yield;
  ctx.globalAlpha = faint;
  yield* GK.dots(ctx, v, model.pale, at, {r, t, lineWidth: rim * .6});
  yield;
  ctx.globalAlpha = 1;
  yield* GK.lines(ctx, v, lines.bright, at);
  yield;
  ctx.globalAlpha = .5;
  yield* GK.lines(ctx, v, lines.strong, at, {color: T.strong});
  yield;
  ctx.globalAlpha = 1;
  yield* GK.dots(ctx, v, model.bright, at, {r, t, lineWidth: rim});
  yield;
  for (const id of model.open) lamp(ctx, v, id);
}
/* 안 끝난 점. past 는 되감은 그날의 것인가. 무리와 점 사이에 바탕색 한 겹을 둔다 — 붙어 선 주황끼리도, 짙은 점과도 갈라 선다 */
function lamp(ctx, v, id, past = false) {
  const [wx, wy] = plan.at[id], x = v.sx(wx), y = v.sy(wy), r = ML.radius(model, id, v.k, past), alpha = ctx.globalAlpha;
  if (x < -40 || y < -40 || x > v.w + 40 || y > v.h + 40) return;
  const disc = (radius, color) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 7);
    ctx.fill();
  };
  ctx.globalAlpha = alpha * .2;
  disc(r + Math.min(5, 2 + r * .6), v.T.live);
  ctx.globalAlpha = alpha;
  disc(r + Math.max(1.6, r * .32) / 2 + 1.1, v.T.bg);
  GK.live(ctx, x, y, r, past || model.get(id).state === 'doing', {halo: 0});   /* 그날 진행이었는지는 기록이 없다 */
}

/* ── 위의 판 ──────────────────────────────────────────────────────── */
const run = it => { for (const _ of it); };   /* 얇은 판은 한 번에 다 그린다 */
const rising = (from, ms) => GK.reduced() ? 1 : GK.ease(clamp((performance.now() - from) / ms, 0, 1));
/* 고른 것이나 다가간 곳이 바뀌었다 — 이름은 새로 서야 한다 */
function shift() {
  shiftedAt = performance.now();
  if (isPlain()) veiledAt = -1e9; else if (veiledAt < 0) veiledAt = shiftedAt;
  forgetSeats();
  S.repaintOver();
}
/* 물러난 것이 없는 그림인가 — 전체를 보거나, 되감아 그날의 전체를 본다 */
const isPlain = () => me < 0 && (place === null || day !== null);
function over(ctx, v) {
  if (!model || !plan) return false;
  if (playing) advance();
  if (day !== null) drawPast(ctx, v);
  const plain = isPlain(), veil = plain ? 1 : rising(veiledAt, FADE), turned = plain ? 1 : rising(shiftedAt, FADE);
  if (!plain) {
    ctx.globalAlpha = VEIL * veil;
    ctx.fillStyle = v.T.bg;
    ctx.fillRect(0, 0, v.w, v.h);
    ctx.globalAlpha = 1;
    if (me >= 0) drawChosen(ctx, v, turned); else drawPlace(ctx, v);
  }
  const stood = namesNow(v), risen = rising(stoodAt, RISE);
  ctx.globalAlpha = risen;
  for (const n of stood) drawName(ctx, v.T, n);
  ctx.globalAlpha = 1;
  if (hot >= 0 && hot < PLACE && hot !== me && model.get(hot) && there(hot)) drawTag(ctx, v, hot);
  const rings = waiting && performance.now() - waiting >= SLOW && there(me) && plan.at[me];
  if (rings) drawWait(ctx, v);
  /* true 는 「한 장 더」다 — 무언가 실제로 움직일 때만. false 는 판을 치우라는 뜻이라 멎었을 때는 아무것도 안 준다.
     그림이 움직이는 중(v.moving)에도 달라고 한다 — 마지막 두 장의 카메라가 같으면 무대가 도착한 장에서 이 판을 안 불러, 이름이 한 장 늦게 선다 */
  return playing || v.moving || veil < 1 || turned < 1 || risen < 1 || !!rings && !GK.reduced() || undefined;
}
function drawPlace(ctx, v) {
  const p = model.placeOf(place), own = lookup(p);
  run(GK.lines(ctx, v, own.lines, plan.at));
  ctx.globalAlpha = p.left ? .5 : 1;
  run(GK.dots(ctx, v, own.done, plan.at, {r: id => ML.radius(model, id, v.k), t: id => ML.tone(model, id, v.T.dark)}));
  ctx.globalAlpha = 1;
  for (const id of p.open) lamp(ctx, v, id);
}
/* 다가간 곳의 선과 끝난 점. 프레임마다 쓰니 곳마다 한 번만 고른다 */
let looked = null;
function lookup(p) {
  if (!looked || looked.of !== p) {
    const mine = new Set(p.ids);
    looked = {of: p, mine, lines: (p.left ? model.lines.bright : model.lines.pale).filter(([a]) => mine.has(a)),
      done: (p.left ? model.bright : model.pale).filter(id => mine.has(id))};
    looked.stack = ranked([...looked.done, ...p.open]);
  }
  return looked;
}
/* 지금 그림에 선 이웃 — 되감는 동안은 그날까지 난 것만 */
const linked = () => near.filter(([id]) => !unborn(id));
/* 그 이슈가 안 끝났나 — 되감는 동안은 그날에 */
const isOpen = id => day === null ? model.get(id).open : then().left.has(id);
/* 덧그린 점의 반지름(화면 px). 고른 이슈와 이어진 끝난 점(lit)은 작아도 보이게 키운다. 누름도 이것으로 읽는다 — 보이는 만큼 눌린다 */
const sizeOf = (id, k, lit) => {
  const r = ML.radius(model, id, k, day !== null);
  return lit && !isOpen(id) ? Math.max(2.6, r) : r;
};
function drawChosen(ctx, v, turned) {
  const T = v.T, past = day !== null, at = there(me) ? plan.at[me] : null, links = linked(), ids = links.map(q => q[0]);
  const rank = stack(), all = (at ? [...ids, me] : ids).sort((a, b) => rank.get(a) - rank.get(b));
  if (at) {
    const x = v.sx(at[0]), y = v.sy(at[1]);
    ctx.strokeStyle = T.accent;
    for (const [id, own] of links) {
      const [wx, wy] = plan.at[id];
      ctx.globalAlpha = turned * (own ? .85 : links.length > 40 ? .28 : .42);
      ctx.lineWidth = own ? 1.6 : 1;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(v.sx(wx), v.sy(wy));
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
  run(GK.dots(ctx, v, all.filter(id => !isOpen(id)), plan.at, {r: id => sizeOf(id, v.k, true), t: id => ML.tone(model, id, T.dark)}));
  for (const id of all) if (isOpen(id)) lamp(ctx, v, id, past);
  if (at) GK.ring(ctx, v, at, sizeOf(me, v.k) + 4);
}
/* 답이 늦다 — 고른 점 둘레에 고리가 돈다 */
function drawWait(ctx, v) {
  const [wx, wy] = plan.at[me], turn = GK.reduced() ? 0 : performance.now() / 160;
  ctx.strokeStyle = v.T.accent;
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  ctx.arc(v.sx(wx), v.sy(wy), ML.radius(model, me, v.k) + 9, turn, turn + 1.7);
  ctx.stroke();
}
/* 줄과 점 위에서도 읽히게 바탕색을 두른다 */
function drawName(ctx, T, n) {
  if (n.tie) {
    ctx.strokeStyle = T.muted;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(...n.tie[0]);
    ctx.lineTo(...n.tie[1]);
    ctx.stroke();
  }
  ctx.font = GK.font(...n.font);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = T.bg;
  ctx.lineWidth = 4;
  ctx.strokeText(n.text, n.tx, n.ty);
  if (n.count) ctx.strokeText(n.count, n.cx, n.ty);
  ctx.fillStyle = n.quiet ? T.muted : T.text;
  ctx.fillText(n.text, n.tx, n.ty);
  if (!n.count) return;
  ctx.fillStyle = T.liveInk;
  ctx.fillText(n.count, n.cx, n.ty);
}
function drawTag(ctx, v, id) {
  const pane = paneOf(v);
  GK.ring(ctx, v, plan.at[id], ML.radius(model, id, v.k, day !== null) + 3, {width: 2});
  if (me < 0 && names.some(n => n.issue === id)) return;
  const of = id + ':' + stamp(v);
  if (v.moving || tagged.of !== of) {
    const want = ML.wanted(model, plan, pane, {hover: id});
    want.missing.forEach(bring);
    tagged = {of, names: ML.place(want, pane, text, {blocks: readSeats()})};
  }
  for (const n of tagged.names) drawName(ctx, v.T, n);
}

/* ── 이름 ─────────────────────────────────────────────────────────── */
const paneOf = v => ({...v, touch: GK.phone(), uz: GK.uz()});
const looking = () => (day === null ? '' : 't') + (me >= 0 ? 'i' + me : day === null && place !== null ? 'p' + place : '');
/* 서 있는 이름을 그대로 써도 되는가. 고리와 물러남이 도는 프레임마다 다시 놓으면 가만히 둔 폰이 계속 일한다.
   보는 것과 카메라와 크기와 글자 배율이 같고, 그사이 비켜 설 자리나 아는 제목이 안 바뀌었으면(`outdate`) 그대로다 */
let placedFor = '', tagged = {of: ''};
const isRunning = () => playing || scrubbing;
const stamp = v => [looking(), v.ox, v.oy, v.k, v.w, v.h, GK.uz(), GK.phone(), day].join();
function outdate() {
  placedFor = tagged.of = '';
  S.repaintOver();
}
/* 되감는 동안 밀려난 이름은 새 자리가 비어 있으면 눌러앉고, 다시 선 쪽은 이름을 한꺼번에 놓아 하나씩 자리 잡았던 때와 달라진다. 되감기를 켜거나 쪽을
   떠날 때의 이름을 들어 두었다가 같은 답을 같은 카메라로 다시 보면 거기서부터 놓는다. 늦게 오는 제목이 있어 다른 것을 볼 때까지 든다.
   날았다 돌아온 카메라는 끝자리가 흔들려 반 px, 0.1% 안이면 같다 */
let rested = null, kept = null;   /* 멎은 오늘의 그림에 마지막으로 놓은 이름과 그때 본 것, 다시 볼 때를 위해 든 그것(used 는 다시 쓰였나) */
const sight = v => ({model, of: looking(), size: [v.w, v.h, GK.uz(), GK.phone()].join(), ox: v.ox, oy: v.oy, k: v.k});
const sameSight = (a, b) => a.model === b.model && a.of === b.of && a.size === b.size && Math.abs(a.ox - b.ox) < .5 && Math.abs(a.oy - b.oy) < .5 && Math.abs(a.k / b.k - 1) < .001;
/* 되감는 동안 선 곳 이름의 수는 그날의 것이다. 이름은 가끔만 다시 놓아도 수는 하루하루 따라간다 */
function namesNow(v) {
  const stood = placeNames(v);
  if (day === null) return stood;
  /* 이름은 가끔만 다시 놓는다 — 앞 날로 끌면 그새 없는 것이 된 이슈의 이름이 남는다 */
  if (me >= 0) return stood.filter(n => !(n.issue >= 0 && unborn(n.issue)));
  const {by} = then();
  return stood.filter(n => by.has(n.place)).map(n => ({...n, count: String(by.get(n.place))}));
}
function placeNames(v) {
  const now = performance.now(), of = looking(), same = of === namesOf;
  if (!v.moving && isRunning() && same && now - placedAt < Math.max(LINGER, cost * SHARE)) return names;
  if (v.moving) {
    if (flying) return same ? names.map(n => ride(n, v)) : [];
    if (same && now - placedAt < Math.max(RENEW, cost * SHARE)) return names.map(n => ride(n, v));
  }
  if (!v.moving && placedFor === stamp(v)) return names;
  const pane = paneOf(v), want = ML.wanted(model, plan, pane, me >= 0 ? {chosen: me, near: linked()} : day !== null ? {day} : place !== null ? {place} : {});
  const today = !v.moving && day === null, old = today && kept && sameSight(kept, sight(v)) ? kept : null;
  names = ML.place(want, pane, text, {blocks: readSeats(), prev: old ? old.names : same ? names : []});   /* 다른 것을 보던 이름의 자리는 안 물려받는다 — 새로 선 쪽과 같아야 한다 */
  for (const n of names) hold(n, v);
  if (today) {
    rested = {...sight(v), names};
    /* 껍데기에 덮인 쪽은 크기가 바뀌었다 돌아온다 — 덮인 동안 놓은 것으로는 쓰였다고도 지났다고도 치지 않는다 */
    if (!D.hidden) {
      if (old) old.used = true;
      else if (kept?.used) kept = null;
    }
  }
  if (!same) stoodAt = now;
  namesOf = of;
  placedFor = v.moving || isRunning() ? '' : stamp(v);   /* 움직이며 놓은 것은 멎으면 다시 놓는다 */
  placedAt = performance.now();
  cost = placedAt - now;
  want.missing.forEach(bring);
  return names;
}
/* 이름이 붙어 갈 그림의 자리 — 이슈면 제 점, 곳이면 덩이에서 이름에 가장 가까운 데 */
function hold(n, v) {
  const area = n.issue >= 0 ? null : plan.areas.get(n.place), wx = (n.tx + n.w / 2 - v.ox) / v.k, wy = (n.ty - v.oy) / v.k;
  n.at = area ? [clamp(wx, area.x0, area.x1), clamp(wy, area.y0, area.y1)] : plan.at[n.issue];
  n.from = [v.sx(n.at[0]), v.sy(n.at[1])];
}
function ride(n, v) {
  const dx = v.sx(n.at[0]) - n.from[0], dy = v.sy(n.at[1]) - n.from[1];
  return {...n, tx: n.tx + dx, ty: n.ty + dy, cx: n.cx + dx, tie: n.tie && n.tie.map(([x, y]) => [x + dx, y + dy])};
}
/* 끝난 이슈의 제목은 설 만큼 다가갔을 때 곳마다 한 번 받는다. 못 받으면 말없이 두고, 다음에 그 곳으로 다가갈 때 다시 청한다 */
async function bring(id) {
  if (asked.has(id)) return;
  asked.add(id);
  try {
    learn((await ask('titles', id)).t);
    outdate();
  } catch (_) { failed.add(id); }
}
function askAgain() {
  for (const id of failed) asked.delete(id);
  failed.clear();
}

/* 이름이 비켜 설 글과 단추의 화면 자리. 첫 문장은 손을 대어 걷혀 있어도 센다 — 손을 떼면 그 자리에 돌아온다 */
let seats = null;
function forgetSeats() {
  seats = null;
  outdate();
}
function readSeats() {
  if (seats) return seats;
  const base = F.host.getBoundingClientRect();
  seats = [];
  const says = isHome() && day === null;
  for (const e of [...F.tools.children, says ? sentence : where, says ? signs : null, band, D.querySelector('.fabmain')]) {
    if (!e || e === where && !where.hasAttribute('data-on')) continue;
    const r = e.getBoundingClientRect();
    if (r.width && r.height) seats.push({x: r.left - base.left - 4, y: r.top - base.top - 2, w: r.width + 8, h: r.height + 4});
  }
  return seats;
}

/* ── 누르기 ───────────────────────────────────────────────────────── */
/* 점이 쌓인 차례. 그리는 쪽과 누르는 쪽이 이것 하나를 읽는다 — 갈리면 위에 보이는 점을 눌렀는데 밑의 점이 열린다 */
const ranked = ids => new Map(ids.map((id, i) => [id, i]));
const stack = () => day === null ? order : then().stack ??= ranked([...then().done, ...then().open]);
/* 그림 자리 (x, y) 에 그려진 점. 겹쳐 있으면 위에 보이는 것이다. slop px 까지 비켜 눌러도 그 점이다. 도드라진 점만 볼 때는 그 점들이 덧그려진 차례(rank)와
   이어진 점의 키운 크기(lit)로 읽는다 */
function dotAt(x, y, ok, {slop = 2, rank = stack(), lit = false} = {}) {
  const k = S.cam.k, far = 34 / k, hits = [];
  for (const id of index.within({x0: x - far, y0: y - far, x1: x + far, y1: y + far})) {
    const [px, py] = plan.at[id], off = Math.hypot(px - x, py - y) * k - sizeOf(id, k, lit);
    if (off <= slop && ok(id)) hits.push([Math.max(0, off), -rank.get(id), id]);
  }
  hits.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  return hits.length ? hits[0][2] : -1;
}
/* 그림 자리 (x, y) 에 쓰인 이름. slack px 까지 비켜 눌러도 그 이름이다 */
function nameAt(x, y, slack = 0) {
  const d = slack / S.cam.k;
  for (let i = names.length - 1; i >= 0; i--) {
    const {box, issue, place: of} = names[i];
    if (x >= box.x0 - d && x <= box.x1 + d && y >= box.y0 - d && y <= box.y1 + d) return issue >= 0 ? issue : PLACE + of;
  }
  return -1;
}
/* 누른 것, 없으면 -1. 다가간 그림의 차례가 약속이다: 쓰인 이름 위(글자 밑에 가린 끝난 점이 아니라 눈에 보이는 글자다. 안 끝난 점은 이름이 덮지
   않는다), 점 위(도드라진 점이 먼저이되, 손가락이 바로 다른 점 위면 그 점이다), 이름의 곁, 가까운 점. 곳에 안 묶였어도 같다 — 손으로 키우거나 카드를 닫으면 곳 없이 제목이 선다.
   전체를 볼 때는 점이 손가락보다 작고 이름이 흐린 덩이 위에 서 있어 이름이 먼저다(이름은 안 끝난 점을 덮지 않는다) */
function under(x, y, tol) {
  if (!plan || !index) return -1;
  const any = there;   /* 그날 없던 이슈는 안 눌린다 */
  const dot = () => dotAt(x, y, any), open = () => index.nearest(x, y, tol * .7, id => any(id) && isOpen(id)), close = () => index.nearest(x, y, tol, any);
  const label = () => nameAt(x, y), beside = () => nameAt(x, y, BESIDE), first = ways => {
    for (const way of ways) {
      const id = way();
      if (id >= 0) return id;
    }
    return -1;
  };
  if (me >= 0) {
    const mine = new Set(linked().map(q => q[0]).concat(me).filter(there)), ok = id => mine.has(id);
    return first([label, () => dotAt(x, y, ok, {slop: 0, lit: true}), dot, beside, () => index.nearest(x, y, tol, ok)]);
  }
  if (place !== null && day === null) {
    const {mine, stack: rank} = lookup(model.placeOf(place)), ok = id => mine.has(id);
    return first([label, () => dotAt(x, y, ok, {slop: 0, rank}), dot, beside, () => index.nearest(x, y, tol * .7, id => ok(id) && isOpen(id)), () => index.nearest(x, y, tol, ok)]);
  }
  return first(S.cam.k < plan.whole * CLOSE ? [label, dot, open, close] : [label, dot, beside, open, close]);
}
function tapped(id) {
  if (!plan) return;
  if (id >= PLACE) {
    if (day === null) go(id - PLACE);   /* 되감는 동안의 이름은 읽을 것이다 — 누르면 되감기가 끝나 버린다 */
  } else if (id >= 0) pick(id);
  else drop();
}
function hover(id) {
  if (hot === id) return;
  hot = id;
  F.host.title = id >= PLACE && day === null ? closer(model.placeOf(id - PLACE)) : '';
  S.repaintOver();
}

/* ── 곳으로 다가가기 ──────────────────────────────────────────────── */
const closer = p => `${p.name} 가까이 보기`;   /* 이름 뒤에 조사를 붙이지 않는다 */
function go(id) {
  if (!plan || !model.placeOf(id)) return;
  askAgain();
  F.hint(false);
  endRewind();
  drop();
  before = null;
  place = id;
  hot = -1;
  inside.open();
  GK.state.set({p: id});
  shift();
  tell();
  fly(ML.toPlace(model, plan, id, room()));
  const {name} = model.placeOf(id);
  F.say(`${name}, ${where.textContent.slice(name.length).trim()}`);   /* 글을 그냥 읽히면 이름과 수가 붙는다 */
}
/* 곳을 풀고 보던 자리에 머문다 — 멀리 끌었거나, 다른 데의 이슈를 골랐다 */
function leave() { stayPut(inside.close); }
/* 층을 걷되 그림은 그 자리에 둔다 */
function stayPut(close) {
  const was = staying;
  staying = true;
  close();
  staying = was;
}
function whole() {
  if (!plan) return;
  if (day === null) leave();   /* 되감는 동안에는 되감기가 곳의 위에 있다. 곳은 되감기를 닫을 때 푼다(stopRewind) */
  drop();
  goHome(K.gkMove);
}

/* ── 고르기 ───────────────────────────────────────────────────────── */
const nearOf = id => model.get(id) ? model.near(id).map(q => [q, model.own(id).has(q)]) : [];
/* far 면 멀리서 온 것이라(찾기, 카드의 「어디서 나왔나」) 그 점으로 다가간다. 그림에 없는 이슈(큰 창)면 전체를 보며 닿은 이슈를 켠다 */
function pick(id, far) {
  if (!plan) return;
  const spot = model.get(id);
  if (day !== null) {
    play(false);
    if (!spot || unborn(id)) endRewind();   /* 그날에는 없는 이슈다(찾기로 골랐다) */
  }
  if (place !== null && day === null && !(spot && spot.place === place)) leave();
  if (me < 0) before = far ? null : {...stood, cam: {...S.cam}, plan, home: isHome()};
  held = null;
  steered = false;
  me = id;
  near = nearOf(id);
  hot = -1;
  F.hint(false);
  GK.state.set({i: id});
  shift();
  if (far && spot) fly(ML.toIssue(model, plan, id, cardRoom()));
  else if (far) {
    const cam = homeCam(cardRoom());
    letOut(cam.k);
    fly(cam);
  }
  if (full.has(id)) putCard();
  else if (GK.card.k >= 0) putCard({reading: true});   /* 떠 있던 카드에 앞 이슈의 번호가 남지 않게 */
  else choosing.open();
  read(id);
  tell();
  if (!S.isMoving()) keep();   /* 그림이 안 움직이면 멎음(onRest)도 안 온다 */
}
/* 카드가 가릴 자리의 어림 — 카드는 답이 온 뒤에 서지만 그림은 먼저 떠난다 */
const cardRoom = () => GK.side() ? {r: 320} : {b: S.h * .45};
let reading = null;
/* quiet: 떠 있는 카드를 새 답으로 다시 채우는 것이라 기다리는 티를 안 낸다. restored: 주소의 이슈라 정말 있는지 아직
   모른다. 그 주소가 카메라도 주었으면(gave) 없는 이슈여도 그림은 그 자리에 둔다 */
async function read(id, {quiet = false, restored = false, gave = false} = {}) {
  if (reading) reading.abort();
  waiting = quiet ? 0 : performance.now();   /* 고리를 깨우는 타이머보다 먼저 적어야 그때 SLOW 가 지나 있다 */
  const mine = reading = new AbortController(), late = quiet ? 0 : setTimeout(() => {
    if (!model.get(id) && GK.card.k < 0 && !restored) putCard({reading: true}); else S.repaintOver();
  }, SLOW), end = setTimeout(() => mine.abort(), GIVE_UP);
  let got = null, gone = false;
  try { got = await ask('i', id, mine.signal); } catch (e) { gone = !!e.gone; /* 못 읽었으면 아래에서 카드가 말한다 */ }
  clearTimeout(late);
  clearTimeout(end);
  if (reading !== mine) return;   /* 그사이 다른 이슈를 골랐거나 카드를 닫았다 */
  reading = null;
  waiting = 0;
  if (gone && !model.get(id)) {   /* 그림에도 서버에도 없다 — 말없이 물린다 */
    before = null;
    drop();
    if (!gave && place === null) goHome(K.gkMove);
    return;
  }
  if (got && !model.get(id) && model.get(got.node.id)) {   /* 그사이 팀 번호를 받은 이슈의 옛 번호다 */
    pick(got.node.id, !gave);
    return;
  }
  if (got) {
    G.put({nodes: [{...got.node, id}]});   /* 옛 번호로 물으면 답은 새 번호다. 카드의 번호는 누른 것이다 */
    full.add(id);
    learn(Object.fromEntries(got.near.map(([q, title]) => [q, title])));
    if (!model.get(id)) near = got.near.filter(([q]) => model.get(q)).map(([q, , , own]) => [q, !!own]);
  }
  putCard(got || full.has(id) ? {} : {failed: true});
  if (!model.get(id)) shift(); else outdate();
}
/* 나중에 받은 제목. 답을 새로 받아도 다시 묻지 않게 따로도 들고 있다 */
const known = {};
function learn(titles) {
  Object.assign(known, titles);
  model.learn(titles);
}
/* 답이 오기 전이나 못 읽었을 때의 카드는 그림이 아는 것만 말한다. 그림이 아는 때는 15분쯤 어긋나 있어 적지 않는다(map.css 의 data-rough) */
function rough(reading) {
  const n = model.get(me), day = t => t == null ? null : new Date(Date.parse(model.day0 + 'T00:00:00') + t * 864e5).toISOString();
  return {id: me, t: model.title(me) || (reading ? '제목을 읽는 중' : '이 이슈를 못 읽었다'), s: n ? n.state : 'open', b: day(n ? n.born : 0), d: n ? day(n.done) : null, n: n ? n.deg : 0, hub: 0};
}
let carded = {};
function putCard(o = {}) {
  carded = o;
  const id = me, dot = plan && plan.at[id], was = F.main.querySelector('.gk-card'), top = GK.card.k === id && was ? was.scrollTop : 0;
  const spot = model.get(id), isRough = !!(o.reading || o.failed) && !full.has(id), rows = [];
  if (isRough) G.put({nodes: [rough(o.reading)]});
  root.toggleAttribute('data-rough', isRough);
  const way = (p, words) => el('button', {type: 'button', class: 'gk-pick', title: closer(p), onclick: () => go(p.id)}, words);
  const p = spot && model.placeOf(spot.place);
  /* 점이 큰 까닭. 점의 크기를 정하는 그 수라, 「이어 생긴 이슈」와 달리 글에서 서로 부른 것까지 든다 */
  if (spot && spot.deg) rows.push(['이어진 이슈', `모두 ${spot.deg}건 (글에서 부른 것까지)`]);
  if (p) rows.push(['있는 곳', way(p, p === model.loose ? '어느 곳에도 안 듦' : `${p.name}, ${p.left ? p.left + '건 남음' : '모두 끝남'}`)]);
  if (!spot) {
    const most = touched().slice(0, 3);
    if (most.length) rows.push(['많이 닿은 곳', el('div', {}, ...most.map(([q, n]) => way(q, `${q.name} ${n}건`)))]);
  }
  if (o.failed) rows.push(['이슈 내용', el('div', {}, '못 읽었다', el('button', {type: 'button', class: 'gk-pick', onclick: () => read(id)}, '다시 읽기'))]);
  const still = flying;
  flying = true;   /* 가려진 점을 보이려 옮기는 것은 사람이 옮긴 것이 아니다 */
  handing = true;
  choosing.close();   /* 같은 틱에 닫고 열어야 카드가 그 기록 칸을 물려받는다 */
  handing = false;
  const card = {stage: S, stay: true, at: dot, rows, links: [{label: '이슈 둘레', href: CFG.around.replace('{id}', id)}],
    onPick: q => pick(q, true), onClose: unpick};
  GK.card(id, card);
  card.at = null;   /* 폰을 돌리면 바탕이 이 카드를 다시 세운다. 그때 그림을 놓는 것은 stand 다 — 바탕까지 옮기면 보던 자리를 잃는다 */
  if (top) F.main.querySelector('.gk-card').scrollTop = top;
  if (day !== null) {   /* 옆에 선 카드는 띠를 안 덮는다 — 바탕이 셈한 자리에는 띠가 빠져 있다 */
    cover();
    if (dot) S.reveal(dot);
  }
  if (plan && S.w === stood.w && S.h === stood.h) noteShade();
  flying = still || S.isMoving();
  forgetSeats();
  S.repaintOver();
}
/* 큰 창이 닿은 이슈가 많은 곳부터 [[곳, 건수], …] */
function touched() {
  const count = new Map();
  for (const [q] of near) {
    const {place: of} = model.get(q);
    if (of > 0) count.set(of, (count.get(of) || 0) + 1);
  }
  return [...count].sort((a, b) => b[1] - a[1] || a[0] - b[0]).map(([of, n]) => [model.placeOf(of), n]);
}
/* 고른 것을 물린다. 카드나 기다리던 층이 닫히며 unpick 이 온다 */
function drop() {
  GK.card.close();
  choosing.close();
}
function unpick() {
  if (reading) reading.abort();
  reading = null;
  waiting = 0;
  me = -1;
  near = held = null;
  GK.state.set({i: null});
  cover();
  shift();
  if (before && !staying) send(ML.forFly(cameraBefore(), S.insets));   /* 카드만큼 비켜 섰던 그림을 제자리로 */
  /* 카드를 연 채 멀리 끌었으면 곳도 놓는다 — 고른 동안에는 onRest 가 안 봤다 */
  else if (!before && !staying && day === null && model.placeOf(place) && !ML.stays(model, plan, place, S.cam, room())) leave();
  before = null;
  keep();
  sync();
  tell();
}

/* ── 되감기 ── 첫날부터 하루하루. 자리는 지금의 자리다 ──────────────── */
/* day 는 이어서 보는 동안만 날 사이를 흐르고, 멈추면 온 날(0 첫날 … lastDay 오늘)이다. 무엇이 남았나는 늘 그 날이 끝난 때로 센다(ML) */
const lastDay = () => Math.floor(model.now);
const wholeDay = time => clamp(Math.floor(time), 0, lastDay());
/* 보는 날에 아직 없는 이슈인가. 큰 창은 점이 없어 늘 있는 것으로 친다 */
const unborn = id => day !== null && !!model.get(id) && !ML.there(model, id, day);
const there = id => !unborn(id);
/* 그날 남아 있던 것과 끝난 것, 아직 없던 것. 한 장을 그리는 동안 여러 번 묻는다 */
let thought = null;
function then() {
  const end = ML.dayEnd(model, day);
  if (!thought || thought.end !== end || thought.of !== model) {
    const past = ML.past(model, day);
    thought = {...past, end, of: model, left: new Set(past.open)};
  }
  return thought;
}
/* 띠 — 이어서 보기, 그날과 남은 수, 남은 수의 오르내림, 닫기. 누를 것 셋을 뺀 데를 누르면 멈추거나 이어 가고, 끌면 그날로 간다 */
const playButton = el('button', {type: 'button', class: 'gk-tool', onclick: () => play(!playing)});
const dayLine = el('p'), curve = el('i', {class: 'imap-curve', 'aria-hidden': 'true'}), dayEnds = el('div', {class: 'imap-ends', 'aria-hidden': 'true'});
const slider = el('input', {type: 'range', min: 0, step: 'any', 'aria-label': '날짜'}), rail = el('div', {class: 'imap-rail'}, curve, slider);
const band = el('div', {class: 'imap-band', role: 'group', 'aria-label': '되감기', 'data-no-ptr': true}, playButton, el('div', {class: 'imap-days'}, dayLine, rail, dayEnds),
  el('button', {type: 'button', class: 'gk-tool', 'aria-label': '되감기 닫기', title: '되감기 닫기 (Esc)', onclick: () => rewound.close()}, GK.icon('close')));
const rewound = GK.layer({stay: true, level: 1, el: band, onClose: stopRewind});   /* 곳의 위, 카드의 밑 */
const bandHigh = () => day === null ? 0 : band.offsetHeight + 20;   /* 띠의 아래 여백 12~16px 까지 */
/* 띠가 덮는 만큼 그림의 아래를 비운다. 세운 폰의 카드는 띠를 덮고 제가 덮은 만큼 이미 비웠다 */
function cover() {
  const high = bandHigh();
  root.style.setProperty('--mp-band', high + 'px');
  if (GK.card.k < 0 || GK.side()) S.setInsets({b: high});
}

/* 단추와 `v`. 자판으로 켰으면 초점을 띠에 두고, 마우스로 눌렀으면 그림에 둔다 — 어느 쪽이든 Space 와 화살표가 이어진다 */
function turn(e) {
  if (day === null) rewind(); else rewound.close();
  if (e.detail) F.host.focus({preventScroll: true}); else if (day !== null) playButton.focus({preventScroll: true});
}
/* 첫날부터 돌린다. 곳에 있었으면 그 자리에서 본다. 고른 이슈는 지금의 것이라 물린다 */
function rewind() {
  if (!plan || !model.ids.length) return;
  drop();
  const wasHome = isHome();
  raiseBand(0);
  cover();
  shift();
  sync();
  setHome();
  if (wasHome) fly(home);
  if (!GK.reduced()) play(true);
  F.say(dayLine.textContent);
}
/* 띠를 세운다. from 은 첫날이거나 주소가 말한 때다 */
function raiseBand(from) {
  kept = rested;
  day = clamp(from, 0, model.now);
  F.main.append(band);
  F.main.setAttribute('data-back', '');
  rewindButton.setAttribute('aria-pressed', 'true');
  rewound.open();
  drawCurve();
  play(false);
}
/* 띠가 닫혔다(단추, `v`, Esc, 뒤로, 다른 일이 되감기를 끝냈다) */
function stopRewind() {
  const wasHome = isHome();
  day = null;
  playing = scrubbing = false;
  thought = film = null;
  clearTimeout(noting);
  noting = 0;
  band.remove();
  F.main.removeAttribute('data-back');
  rewindButton.setAttribute('aria-pressed', 'false');
  GK.state.set({t: null});
  cover();
  if (plan) {
    setHome();
    const left = place !== null && !ML.stays(model, plan, place, S.cam, room());   /* 되감으며 그곳을 떠났다 */
    if (left) leave();
    if (wasHome && place === null && !staying) fly(home);
  }
  shift();
  sync();
  keep();
  freshen();
}
const endRewind = () => stayPut(rewound.close);

function play(on) {
  if (on && day >= lastDay()) day = 0;
  if (!on) day = wholeDay(day);
  playing = on;
  wentAt = performance.now();
  playButton.replaceChildren(GK.icon(on ? 'pause' : 'play_arrow'));
  playButton.setAttribute('aria-label', on ? '멈춤' : '이어서 보기');
  playButton.setAttribute('title', (on ? '멈춤' : '이어서 보기') + ' (Space)');
  showDay();
  if (!on) noteDay();
  outdate();
}
let wentAt = 0;
function advance() {
  const now = performance.now();
  day = Math.min(model.now, day + Math.min(STRIDE, now - wentAt) / 1000 * SPEED);
  wentAt = now;
  if (day >= model.now) play(false);
  else {
    showDay();
    noteDay(LINGER);
  }
}
/* 사람이 그날로 갔다 */
function toDay(to) {
  if (playing) play(false);
  day = wholeDay(to);
  showDay();
  noteDay(300);
  S.repaintOver();
}
const step = by => toDay(day + by);
/* 주소에 그날을 적는다. 하루마다 적으면 브라우저가 막는다(replaceState 는 30초에 200번까지) */
let noting = 0;
function noteDay(after = 0) {
  if (after) {
    noting = noting || setTimeout(noteDay, after);
    return;
  }
  clearTimeout(noting);
  noting = 0;
  if (day !== null) GK.state.set({t: wholeDay(day)});
}
/* 고른 이슈가 나기 전의 날로 갔으면 물린다. 띠를 끄는 동안에는 두고 손을 뗄 때 한다 — 옆에 선 카드가 걷히면 띠가 넓어져 손가락 밑의 날짜가 건너뛴다.
   그동안 고른 점은 안 그린다 */
function letUnborn() {
  if (me >= 0 && !scrubbing && unborn(me)) drop();
}
let dayShown = '';
function showDay() {
  letUnborn();
  /* 멈춘 줄은 곡선의 그날 점에 선다 */
  slider.value = playing ? day : ML.dayEnd(model, day);
  const {open, top} = then(), name = ML.dayName(model, day), most = top && top.n > 2 ? `, ${model.placeOf(top.place).name}에 ${top.n}건` : '';
  const said = `${name} 남은 이슈 ${open.length}건${most}`;
  if (said === dayShown) return;
  dayShown = said;
  dayLine.replaceChildren(el('b', {}, name), ' 남은 이슈 ', el('em', {}, open.length + '건'), GK.phone() ? '' : most);
  slider.setAttribute('aria-valuetext', said);
}
function drawCurve() {
  const {counts, most} = model.curve, at = (x, n) => `${(x / model.now * 100).toFixed(2)}% ${(100 - n / most * 92).toFixed(1)}%`;
  slider.setAttribute('max', model.now);
  curve.style.clipPath = `polygon(0% 100%,${counts.map((n, i) => at(Math.min(i + 1, model.now), n)).join()},100% 100%)`;
  dayEnds.replaceChildren(el('span', {}, ML.dayName(model, 0) + ' 첫날'), el('span', {}, '오늘 ' + ML.dayName(model, model.now)));
  dayShown = '';
}
/* 화살표의 한 걸음은 하루다. 브라우저의 걸음은 폭의 1%다 */
slider.addEventListener('keydown', e => {
  const by = {ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1}[e.key];
  if (!by || e.ctrlKey || e.metaKey || e.altKey) return;
  e.preventDefault();
  step(by);
});
slider.addEventListener('input', () => toDay(ML.dayAt(model, +slider.value)));
/* 손가락은 슬라이더가 아니라 띠가 받는다(map.css 의 pointer-events) — 누르기만 하면 멈추거나 이어 가고, 끌어야 그날로 간다.
   단추에서 시작한 누름도 옆으로 끌면 띠의 것이다 — 크롬은 단추 곁의 손가락을 단추에게 넘겨, 띠 양 끝의 손잡이를 잡을 수 없다.
   그런 누름은 끌기 전에는 잡지 않고(잡으면 단추가 누름을 못 받는다) 손이 흔들린 누름과 갈리게 더 멀리 가야 끌기다 */
let grip = null;
const TAP_DRIFT = 16;   /* 크롬은 15px 까지 흔들린 누름에도 click 을 낸다 */
const gripBand = id => {
  try { band.setPointerCapture(id); } catch (_) { /* 이미 떨어진 손가락 */ }
};
band.addEventListener('pointerdown', e => {
  if (e.button || e.isPrimary === false) return;
  grip = {id: e.pointerId, x: e.clientX, edge: e.wdStageEdge, button: !!e.target.closest('button')};
  if (!grip.button) gripBand(e.pointerId);
});
band.addEventListener('pointermove', e => {
  if (!grip || e.pointerId !== grip.id || grip.edge) return;
  if (!scrubbing) {
    if (e.buttons === 0) { grip = null; return; }   /* 잡기 전의 마우스는 띠 밖에서 떼면 pointerup 이 안 온다 */
    if (Math.abs(e.clientX - grip.x) <= (grip.button ? TAP_DRIFT : K.slop)) return;
    scrubbing = true;
    if (grip.button) gripBand(e.pointerId);   /* 잡은 뒤에는 click 이 단추에 안 간다 */
  }
  const r = rail.getBoundingClientRect();
  toDay(ML.dayAt(model, (e.clientX - r.left) / r.width * model.now));
});
const letGo = pressed => e => {
  if (!grip || e.pointerId !== grip.id) return;
  const dragged = scrubbing, {button} = grip;
  grip = null;
  scrubbing = false;
  if (dragged) {
    noteDay();
    outdate();
    letUnborn();
  } else if (pressed && !button && day !== null) play(!playing);   /* 단추의 누름은 click 이 한다 */
};
const cancel = letGo(false);   /* 뺏긴 손가락은 멈춤·이어 보기를 안 한다 */
band.addEventListener('pointerup', letGo(true));
band.addEventListener('pointercancel', cancel);

/* 끝난 점과 아직 없던 점의 판. 프레임마다 다 그리면 점이 많아 느리다 — 앞으로 갈 때는 그사이 끝난 것만 더한다.
   판은 그림보다 둘레(margin)만큼 넓게 굽는다. 그림이 움직이는 동안에는 그 판을 카메라대로 옮기고 늘려 붙이고, 둘레를 다 썼을 때만 가끔 다시 굽는다.
   굽는 일이 끄는 손을 멈칫하게 한다.
   줄여서 판이 그림을 못 덮게 된 때만은 기다리지 않는다(끝난 점이 네모로 잘려 보인다). 멎으면 제자리에서 다시 굽는다 */
let film = null;
function drawPast(ctx, v) {
  const now = performance.now(), same = film && film.of === plan && film.high === v.h && film.wide === v.w && film.dpr === v.dpr && film.dark === v.T.bg;
  const still = same && film.cam.k === v.k && film.cam.ox === v.ox && film.cam.oy === v.oy;
  const shrunk = same && v.moving && v.k < film.cam.k && bare(v);   /* 줄여서 판이 그림보다 작아졌다 — 더 기다리면 끝난 점이 네모로 잘려 보인다 */
  if (same && day >= film.day && (still ? v.moving || !film.coarse : v.moving && !shrunk && (!usedUp(v) || now - film.madeAt < Math.max(REBAKE, film.cost * SHARE)))) {
    const ended = ML.doneBetween(model, film.day, day);
    if (ended.length) pressDone(ended);
    film.day = day;
  } else shoot(v, shrunk && (film.coarse || film.cost > DEAR));
  const at = filmBox(v);
  ctx.globalAlpha = 1;
  ctx.fillStyle = v.T.bg;
  ctx.fillRect(0, 0, v.w, v.h);
  ctx.drawImage(film.sheet, at.x, at.y, at.w, at.h);
  for (const id of then().open) lamp(ctx, v, id, true);
}
/* 구워 둔 판이 지금 카메라에서 서는 네모(화면 px) */
function filmBox(v) {
  const {cam, margin} = film, zoom = v.k / cam.k;
  return {x: v.ox - (cam.ox + margin) * zoom, y: v.oy - (cam.oy + margin) * zoom, w: (film.wide + 2 * margin) * zoom, h: (film.high + 2 * margin) * zoom};
}
/* 그 판이 그림을 다 못 덮는다(빈 가장자리가 선다) */
function bare(v) {
  const {x, y, w, h} = filmBox(v);
  return x > 0 || y > 0 || x + w < v.w || y + h < v.h;
}
/* 덮지 못하거나 너무 늘려 점이 눈에 띄게 굵어졌다 */
const usedUp = v => bare(v) || v.k > film.cam.k * FAT;
/* rough 면 픽셀을 반으로 굽되 화면 1px 에 한 픽셀 밑으로는 안 내린다 — 더 성기면 외딴 끝난 점이 사라진다. 멎으면 촘촘히 다시 굽는다 */
function shoot(v, rough) {
  const from = performance.now(), margin = Math.round(clamp(Math.min(v.w, v.h) * SPARE, 72, 240)), sheet = film && film.sheet || D.createElement('canvas');
  const dpr = rough ? Math.min(v.dpr, Math.max(1, v.dpr * Math.SQRT1_2)) : v.dpr, coarse = dpr < v.dpr, wide = Math.round((v.w + 2 * margin) * dpr), high = Math.round((v.h + 2 * margin) * dpr);
  if (sheet.width !== wide || sheet.height !== high) {
    sheet.width = wide;
    sheet.height = high;
  }
  const ctx = sheet.getContext('2d'), bv = {...widened(v, margin), dpr};
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, bv.w, bv.h);
  film = {sheet, ctx, v: bv, cam: v, margin, of: plan, wide: v.w, high: v.h, dpr: v.dpr, coarse, dark: v.T.bg, day, madeAt: from, cost: 0};
  /* 없던 점은 한 길로 모아 한 번에 칠한다. 다음에 끝난 점이 그 위를 덮는다 */
  const r = clamp(.5 * Math.pow(v.k / .14, .62), .7, 2), {yet, done} = then();
  ctx.fillStyle = v.T.muted;
  ctx.globalAlpha = .34;
  ctx.beginPath();
  for (const id of yet) {
    const x = bv.sx(plan.at[id][0]), y = bv.sy(plan.at[id][1]);
    if (x < -2 || y < -2 || x > bv.w + 2 || y > bv.h + 2) continue;
    ctx.moveTo(x + r, y);
    ctx.arc(x, y, r, 0, 7);
  }
  ctx.fill();
  ctx.globalAlpha = 1;
  pressDone(done);
  film.cost = performance.now() - from;
}
/* 사방으로 margin 만큼 넓힌 보기 — 그 왼쪽 위가 판의 (0, 0) 이다 */
function widened(v, margin) {
  const ox = v.ox + margin, oy = v.oy + margin, w = v.w + 2 * margin, h = v.h + 2 * margin;
  return {...v, ox, oy, w, h, box: {x0: -ox / v.kx, y0: -oy / v.ky, x1: (w - ox) / v.kx, y1: (h - oy) / v.ky},
    sx: x => x * v.kx + ox, sy: y => y * v.ky + oy};
}
function pressDone(ids) {
  const {ctx, v} = film;
  run(GK.dots(ctx, v, ids, plan.at, {r: id => ML.radius(model, id, v.k, true), t: id => ML.tone(model, id, v.T.dark), lineWidth: .6}));
}

/* ── 그림 위의 글 ─────────────────────────────────────────────────── */
function say() {
  const lead = id => () => {
    go(id);
    F.host.focus({preventScroll: true});   /* 누른 이름은 첫 문장과 함께 걷힌다 */
  };
  sentence.replaceChildren(...model.sentence.map(part => part.place === undefined ? part.text
    : el('button', {type: 'button', onclick: lead(part.place)}, part.text)));
}
/* 지금 보는 것 한 줄. 첫 문장이 서 있으면 map.css 가 감춘다 */
let told = '';
function tell() {
  if (!plan) return;
  const p = place === null || day !== null ? null : model.placeOf(place), far = S.cam.k < plan.whole * CLOSE;
  const now = me >= 0 ? '' : day !== null ? 'past' : p ? 'p' + place : far ? 'all' : '';
  if (now === told) return;
  told = now;
  where.toggleAttribute('data-on', !!now);
  where.toggleAttribute('data-past', now === 'past');
  forgetSeats();
  if (now === 'past') where.replaceChildren(...[['doing', '그날 남아 있던 이슈'], ['done', '그날까지 끝난 이슈'], ['yet', '아직 없던 이슈']].map(([m, t]) => el('span', {}, mark(m), t)));
  else if (p === model.loose && p) where.replaceChildren(el('b', {}, p.name), el('em', {}, p.left + '건'), ' 모두 남음');
  else if (now && p) where.replaceChildren(el('b', {}, p.name), `${p.ids.length}건 가운데 `, p.left ? el('em', {}, p.left + '건 남음') : '남은 것 없음, 모두 끝남');
  else if (now) where.replaceChildren('남은 이슈 ', el('em', {}, model.open.length + '건'), model.places.some(q => q.done) ? ', 흐린 곳은 다 끝났다' : '');
  F.below(where);
}
/* 다가가거나 고르면 첫 문장을 걷고, 전체의 첫 자리로 돌아오면 다시 세운다. 매 프레임 불린다 */
let closeUp = null, fingers = 0;
function sync() {
  if (!plan) return;
  F.hint(me < 0 && place === null && day === null && isHome() && !fingers);
  const now = place !== null && day === null || S.cam.k > plan.whole * NEAR;
  if (closeUp !== now) {
    closeUp = now;
    F.main.toggleAttribute('data-near', now);
    F.below(where);
    forgetSeats();
  }
  tell();
}
F.main.addEventListener('pointerdown', e => { fingers = e.isPrimary ? 1 : fingers + 1; }, true);
for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, () => {
  fingers = Math.max(0, fingers - 1);
  if (!fingers) setTimeout(sync, 60);   /* 떼면서 한 일을 보고 정한다 */
}, true);
function keep() {
  const {x, y, k} = S.cam;
  if (plan) GK.state.set({c: isHome() && me < 0 && place === null ? null : [+x.toFixed(1), +y.toFixed(1), +k.toPrecision(5)]});
}

/* ── 자판 ── 창 잡기 단계에서 받는다. 키 층(web/keys.js)이 `/` 를 먼저 먹기 때문이다. 뜬 것을 걷는 Esc 는 바탕이 받는다 ──────── */
const ARROWS = {ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down'};
function pickNext(by) {
  const next = ML.step(model, me, by, place === null ? undefined : place);
  if (next < 0) return;
  endRewind();   /* 남은 이슈의 차례는 지금의 것이다 */
  pick(next);
}
/* 이어진 이슈가 그쪽에 있으면 그것, 없으면 그쪽의 다음 점 */
function pickBeside(way) {
  const beside = GK.step(me, way, plan.at, linked().map(q => q[0])), next = beside >= 0 ? beside : GK.step(me, way, plan.at, model.ids.filter(there));
  if (next >= 0) pick(next);
}
/* 이 키가 할 일, 우리 키가 아니면 null. onPicture: 초점이 단추나 링크에 있지 않다 — 화살표와 Enter 는 거기서는 그 단추의 것이다 */
function keyAct(e, onPicture) {
  const c = window._kb0.ch(e), way = ARROWS[e.key];
  if (way && day !== null && (me < 0 && onPicture || band.contains(D.activeElement)) && (way === 'left' || way === 'right')) return () => step(way === 'left' ? -1 : 1);
  if (way) return onPicture && me >= 0 && plan.at[me] ? () => pickBeside(way) : null;
  if (e.key === ' ') return (onPicture || D.activeElement === slider) && day !== null ? () => play(!playing) : null;
  if (e.key === 'Enter') return onPicture && GK.card.k >= 0 ? () => F.main.querySelector('.gk-go').click() : null;
  if (e.key === 'Escape') return me < 0 && place === null && day === null && !isHome() && !F.main.querySelector('.gk-find') ? whole : null;
  if (c === 'j') return () => pickNext(1);
  if (c === 'k') return () => pickNext(-1);
  if (c === 'v') return () => rewindButton.click();
  if (c === '0') return whole;
  if (c === '/') return () => F.find();
  if (/^[1-9]$/.test(c)) {
    const p = ML.byKey(model, +c);
    return p && (() => go(p.id));
  }
  return null;
}
window.addEventListener('keydown', e => {
  const kb = window._kb0, body = D.body.classList, page = D.documentElement.classList;
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented || !kb || !plan) return;
  const dial = e.target === slider && (e.key === ' ' || kb.ch(e) === 'v');   /* 날짜 슬라이더는 글 칸이 아니다 — Space 와 v 는 거기서도 먹는다 */
  if (body.contains('hk-g') || body.contains('hinting') || !page.contains('hkon') || page.contains('sw-open') || !dial && kb.isEdit(e.target)) return;
  if (D.querySelector('dialog[open],.sheet.on') || (window.esqRowPanel && window.esqRowPanel.isOpen())) return;
  const focus = D.activeElement, act = keyAct(e, !focus || focus === D.body || focus === F.host);
  if (!act) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.repeat && e.key === 'Enter') return;   /* 누르고 있어도 한 번만 연다 */
  act();
}, true);

/* ── 세우기, 크기와 색이 바뀔 때 ──────────────────────────────────── */
/* 머리 밑에서 하단 탭 위까지를 채운다 */
function fillDown() {
  const nav = D.querySelector('body > nav:not(.wf-tabs)'), r = nav && nav.getBoundingClientRect();
  const bottom = r && r.height > 0 && r.top < innerHeight && getComputedStyle(nav).position === 'fixed' ? r.top : innerHeight;
  root.style.height = Math.max(160, Math.floor(bottom - root.getBoundingClientRect().top - scrollY)) + 'px';
}
let covered = 0;   /* ＋ 단추가 그림의 오른쪽 아래를 덮는 폭(px). 아래 단추 줄이 비켜서고, 누운 화면에서는 지도도 비켜 선다 */
function fit() {
  fillDown();
  const box = root.getBoundingClientRect(), plus = D.querySelector('.fabmain'), p = plus && plus.getBoundingClientRect();
  /* 그림과 실제로 겹칠 때만이다. 데스크톱의 ＋ 는 그림 왼쪽의 레일에 있어, 왼쪽 끝만 견주면 지도 전체를 비워 두게 된다 */
  const covers = p && p.width > 0 && p.left < box.right && p.right > box.left && p.bottom > box.bottom - 70 && p.top < box.bottom;
  covered = covers ? Math.ceil(box.right - p.left) : 0;
  root.style.setProperty('--mp-clear', covered + 'px');
  forgetSeats();
}
let seen = null;   /* 지금 크기에서 마지막으로 본 자리. 크기가 바뀌면 무대가 먼저 제 울타리로 카메라를 당기니, 다시 세울 때는 이것에서 옮긴다 */
let stood = {w: 0, h: 0};
let sided = null;       /* 마지막으로 세울 때 카드가 옆에 섰나 */
function remember() { if (plan && S.w === stood.w && S.h === stood.h) seen = {x: S.cam.x, y: S.cam.y, k: S.cam.k, home: isHome()}; }
/* 지금 크기에 맞춰 움직임 없이 세운다. 전체를 보고 있었으면 다시 전체, 곳에 있었으면 다시 그곳, 아니면 보던 자리를 같은 배율로 */
let aim = null;    /* 다음에 설 카메라 — 주소가 주었거나, 답을 갈기 전에 보던 자리다 */
let trust = false; /* aim 은 이 크기에서 보던 자리다. 주소의 것은 폰을 돌린 뒤일 수 있어 볼 것이 안 보이면 버린다 */
function stand() {
  if (!model || !S.w || !S.h) return;   /* 폰 껍데기에 덮인 면은 0×0 이다 — 크기가 서면 다시 온다 */
  const was = plan, saw = seen;
  keepHeld(was, saw);
  standing = true;
  stood = {w: S.w, h: S.h};
  plan = ML.layout(model, {w: S.w, h: S.h, touch: GK.phone()});
  index = GK.index(plan.at, model.ids);
  names = [];
  namesOf = placedFor = '';
  S.setBounds(plan.bounds);
  forgetSeats();
  film = null;
  tell();      /* 되감기의 첫 자리는 표시 한 줄의 높이를 뺀 데다 */
  lower();
  cover();
  setHome();
  if (GK.card.k >= 0 && (!was || sided !== GK.side())) putCard(carded);   /* 크기가 없을 때 섰거나 아래와 옆을 오간 카드다 — 가린 폭을 다시 잰다 */
  sided = GK.side();
  const insets = GK.card.k >= 0 ? S.insets : cardRoom();
  const sameSize = !!held && here(held);
  if (!aim && held && (sameSize || !held.home && nearly(held.plan, plan)) && (me < 0 || plan.at[me] || sameSize) && !(held.home && me < 0 && place === null)) {
    aim = sameSize ? held.cam : carried(moved, held.cam, held.plan, held.shade);
    trust = sameSize && held.model === model && held.card === GK.card.k;   /* 그 뒤로 점이 옮겨졌거나 카드가 섰으면 고른 것이 보이는지 다시 본다 */
  }
  else if (!aim && held && held.steered && !held.home) aim = carried(inScale, held.cam, held.plan, held.shade);
  /* 크기가 조금만 달라졌으면(주소 띠, 껍데기가 자리를 잡는 중) 다시 맞추지 않고 보던 배율 그대로 둔다 — 이슈에 갔다 온 그림이 여기서 튀었다 */
  if (!aim && saw && !saw.home && was && nearly(was, plan) && (me < 0 || plan.at[me])) aim = moved(saw, was);
  if (aim && shows(aim)) {
    if (me >= 0 && !plan.at[me]) letOut(homeCam(insets).k);
    S.jump(aim, trust);
  } else if (place !== null && me < 0 && day === null) fly(ML.toPlace(model, plan, place, room()), 0);
  else if (me >= 0 && plan.at[me]) fly(ML.toIssue(model, plan, me, insets), 0);
  else if (me >= 0) {   /* 큰 창은 점이 없다 — 첫 자리가 아니라 카드를 뺀 자리에 전체가 선다 */
    const cam = homeCam(insets);
    letOut(cam.k);
    fly(cam, 0);
  } else if (!was || !saw || saw.home) fly(home, 0);
  else fly(inScale(saw, was), 0);
  aim = null;
  trust = standing = flying = false;
  noteShade();
  remember();
  sync();
  S.repaint();
  S.repaintOver();
}
const here = of => of.w === S.w && of.h === S.h;
/* 그때의 판에서 잰 카메라를 지금 판의 같은 자리로. moved 는 배율을 그대로, inScale 은 판에 맞춘 배율로 옮긴다 */
const across = (v, side, a, b) => b[side + 1] > b[side + 0] ? a[side + 0] + (v - b[side + 0]) / (b[side + 1] - b[side + 0]) * (a[side + 1] - a[side + 0]) : v;
const moved = ({x, y, k}, from) => ({x: across(x, 'x', plan.box, from.box), y: across(y, 'y', plan.box, from.box), k});
const inScale = (cam, from) => ({...moved(cam, from), k: cam.k / from.whole * plan.whole});
/* 사람이 본 가운데는 카드가 덮지 않은 곳의 가운데다. 옛 덮인 몫(card)에서 그 점을 옮기고 지금 덮인 몫만큼 판의 가운데를 되잡는다 */
function carried(map, cam, from, card) {
  if (!card || GK.card.k < 0) return map(cam, from);
  const {l, t, r, b} = S.insets, to = map(ML.forFly(cam, card), from);
  return ML.forFly(to, {l: r, r: l, t: b, b: t});
}
const noteShade = () => { shade = GK.card.k >= 0 ? {...S.insets} : null; };
/* 고르기 전의 자리를 지금 크기의 카메라로. 그때 크기면 그대로, 전체였으면 지금의 전체다 */
function cameraBefore() {
  if (here(before)) return before.cam;
  if (before.home) { setHome(); return home; }
  return (nearly(before.plan, plan) ? moved : inScale)(before.cam, before.plan);
}
/* 크기가 바뀌기 바로 앞에 부른다. 들고 있는 그림이 지금 고른 것의 것이면 그대로 둔다 — 사이의 크기에서 셈으로 선 그림은 사람이 놓은 것이 아니다 */
function keepHeld(was, saw) {
  const mine = held && held.me === me && held.place === place && held.rewound === (day !== null);
  if (mine && (held.w !== stood.w || held.h !== stood.h) || mine && !saw) return;
  held = !was || !saw || flying ? null   /* 날아가는 도중의 자리는 보던 자리가 아니다 */
    : {...stood, plan: was, model, cam: {x: saw.x, y: saw.y, k: saw.k}, home: saw.home,
      shade, me, place, rewound: day !== null, card: GK.card.k, steered: steered || !!mine && held.steered};
  steered = false;
}
const nearly = (a, b) => a.w < a.h === b.w < b.h && Math.abs(a.w / b.w - 1) < .25 && Math.abs(a.h / b.h - 1) < .25;
/* 그 카메라에 볼 것(다가간 곳, 고른 이슈)이 보이나 */
function shows({x, y, k}) {
  if (trust) return true;
  const spot = me >= 0 && plan.at[me], i = S.insets;
  if (spot) {
    const px = (spot[0] - x) * k + S.w / 2, py = (spot[1] - y) * k + S.h / 2;
    return px > i.l && px < S.w - i.r && py > i.t && py < S.h - i.b;
  }
  return me >= 0 || place === null || day !== null || ML.stays(model, plan, place, {x, y, k}, room());
}
function resized() {
  fit();
  if (S.w !== stood.w || S.h !== stood.h) stand();
  else if (plan) cover();   /* 바탕이 카드를 다시 세우며 띠가 덮은 몫을 지웠을 수 있다 */
}
const redraw = () => {
  sharpen();
  if (plan) stand();
};

/* ── 답 ── */
let shown = null, shownAt = 0;   /* 지금 그린 답과 받은 때 */
let shownContent = null;         /* 그 답의 내용(contentOf). 답이 200KB 안팎이라 처음 견줄 때 한 번만 만든다 */
function take(answer) {
  shown = answer;
  shownContent = null;
  shownAt = Date.now();
  model = ML.model(answer);
  model.learn(Object.fromEntries(Object.entries(known).filter(([id]) => !(id in answer.t))));
  order = ranked([...model.pale, ...model.bright, ...model.open]);
  asked.clear();
  failed.clear();
  looked = thought = film = null;
  told = '?';
  hot = -1;
  rewindButton.hidden = !model.ids.length;
  say();
}
/* 첫 답이 왔다 — 쪽에 실려 왔거나, 다시 읽었거나, 자리를 막 셈했다 */
function begin(answer) {
  const pressed = none.contains(D.activeElement);
  none.remove();
  root.removeAttribute('data-none');
  F.tools.hidden = signs.hidden = false;
  take(answer);
  restore(GK.state.get());
  kept = recallNames() || kept;
  fit();
  stand();
  if (pressed) F.host.focus({preventScroll: true});   /* 초점이 서 있던 단추가 사라졌다 */
}

/* ── 주소 ── */
const number = text => /^\d{1,15}$/.test(text) ? +text : -1;
/* 주소대로 세운다. 없는 곳과 없는 날은 말없이 버린다. 없는 이슈는 서버에 물어야 안다(read). 층은 쪽이 실리는 동안 선다 — 그래야 새로 고치기 전에
   쌓인 기록 칸을 물려받는다. 무대의 크기는 아직 모를 수 있어 카메라는 stand 가 놓는다 */
function restore(values) {
  const to = number(values.p), at = values.t === undefined || values.t === '' ? NaN : Number(values.t), id = number(values.i);
  seen = before = held = null;
  aim = values.c ? {x: values.c[0], y: values.c[1], k: values.c[2]} : null;
  trust = false;
  place = to >= 0 && model.placeOf(to) ? to : null;
  if (place !== null) inside.open();
  if (isFinite(at) && model.ids.length) raiseBand(at);
  const chosen = id >= 0 && there(id);   /* 그날에 아직 없는 이슈는 안 고른다 */
  GK.state.set({p: place, t: day, i: chosen ? id : null});
  if (chosen) {
    me = id;
    near = nearOf(id);
    choosing.open();
    read(id, {restored: true, gave: !!aim});
  }
  shift();
}
/* 사람이 `#` 을 고쳤거나 고친 칸에서 뒤로, 앞으로 갔다 */
GK.state.on(values => {
  if (!model) return;
  stayPut(() => {
    drop();
    rewound.close();
    inside.close();
  });
  restore(values);
  stand();
});

/* ── 묵은 답 갈기 ── 화면이 다시 보일 때 조용히 다시 받는다. 보고 있는 동안과 되감는 동안에는 안 바뀐다(되감기를 닫으면 그때 본다) ── */
let checking = false;
function freshen() {
  if (checking || D.hidden || day !== null || shown && Date.now() - shownAt < OLD) return;
  const was = shown;
  checking = true;
  /* 못 받았으면 다음에 보일 때 다시 묻는다. 빈 화면이면 다른 데서 셈이 끝났는지 본다 */
  askMap().then(answer => was ? swapIn(was, answer, contentOf(answer)) : found(answer), () => {}).finally(() => { checking = false; });
}
const contentOf = answer => JSON.stringify({...answer, at: answer.at.slice(0, 10)});   /* at 은 서버가 읽은 때라 늘 다르다. 날이 바뀐 것은 되감기의 「오늘」이 바뀐 것이다 */
/* 새 답이 다르면, 손이 떨어지고 움직임이 멎은 뒤에 다시 그린다. 카메라, 고른 이슈, 다가간 곳은 그대로다 */
function swapIn(was, answer, content) {
  if (shown !== was || day !== null || !answer.made) return;
  shownContent ??= contentOf(was);
  if (content === shownContent) {
    shown = answer;
    shownAt = Date.now();
    return;
  }
  if (fingers || S.isMoving() || plan && (S.w !== stood.w || S.h !== stood.h)) {   /* 끝은 크기가 막 바뀌었거나 껍데기에 덮인 때다 */
    setTimeout(() => swapIn(was, answer, content), 200);
    return;
  }
  const atHome = isHome(), cam = {...S.cam}, hadRead = full.has(me);
  take(answer);
  shownContent = content;
  full.clear();
  if (hadRead) full.add(me);   /* 새 답이 올 때까지 떠 있는 카드의 내용을 둔다 */
  if (me >= 0) near = model.get(me) ? nearOf(me) : near.filter(([id]) => model.get(id));
  const lost = place !== null && !model.placeOf(place);
  if (plan) {
    aim = atHome && me < 0 && place === null ? null : cam;
    trust = true;
    seen = null;
    stand();
  }
  if (lost) {
    before = null;   /* 그 곳이 없어졌다 — 카드까지 걷고 전체로 */
    inside.close();
  } else if (me >= 0) read(me, {quiet: GK.card.k >= 0});
}
D.addEventListener('visibilitychange', freshen);
window.addEventListener('pageshow', freshen);

/* ── 떠날 때의 이름 ── 쪽을 버리는 길(pagehide)과 껍데기가 살려 둔 채 덮는 길(visibilitychange) 둘 다다. 버려진 쪽을 위해 쪽 칸에도 적는다(제목은 빼고) */
const LEFT = 'wd:map-names:' + location.pathname;
/* 같은 답인지 가르는 짧은 표. 답은 200KB 안팎이라 통째로 적지 않는다 */
function answerMark() {
  const all = shownContent ??= contentOf(shown);
  let h = 0;
  for (let i = 0; i < all.length; i++) h = h * 31 + all.charCodeAt(i) | 0;
  return all.length + ':' + h;
}
let onScreen = !D.hidden;   /* 덮인 채의 크기로 놓은 이름을 보던 것 위에 덮어 적지 않는다 */
function keepNames() {
  if (!onScreen || !rested || rested.model !== model) return;
  kept = {...rested};
  const {model: _, names: stood, ...seenThen} = rested;
  const seats = stood.map(({issue, place, slot, home, k}) => ({issue, place, slot, home, k}));
  try { sessionStorage.setItem(LEFT, JSON.stringify({...seenThen, answer: answerMark(), names: seats})); } catch { /* 못 적으면 새로 선 쪽은 처음부터 놓는다 */ }
}
function recallNames() {
  try {
    const left = JSON.parse(sessionStorage.getItem(LEFT));
    if (left.answer === answerMark() && left.names.every(n => Number.isInteger(n.slot) && Number.isInteger(n.home))) return {...left, model, used: false};
  } catch { /* 없거나 깨진 칸 */ }
  return null;
}
D.addEventListener('visibilitychange', () => {
  if (D.hidden) keepNames();
  onScreen = !D.hidden;
});
window.addEventListener('pagehide', keepNames);

/* ── 그릴 것이 없을 때 ── 아직 셈하지 않았다, 못 읽었다. 그림의 도구와 ＋ 메뉴의 「이 화면」은 함께 걷힌다(map.css 의 data-none) ── */
const none = el('div', {class: 'imap-none'});
let unreadUp = false;   /* 선 빈 화면이 「못 읽었다」인가 */
function vacate(text, ...more) {
  root.setAttribute('data-none', '');
  F.tools.hidden = signs.hidden = true;
  none.replaceChildren(el('p', {}, text), ...more);
  F.main.append(none);
  F.say(none.children[0].textContent);
}
/* 기다리는 동안 두 번 눌리지 않는 단추. `disabled` 를 걸지 않는다 — 누른 단추가 꺼지면 초점이 사라진다 */
function busyButton(type, text, busyText, act) {
  const button = el('button', {type, class: 'gk-tool imap-do'}, text);
  let busy = false;
  const set = on => {
    busy = on;
    button.setAttribute('aria-disabled', String(on));
    button.replaceChildren(...on ? [GK.icon('progress_activity'), busyText] : [text]);
  };
  return {button, set, press() { if (!busy) act(set); }};
}
function unread() {
  unreadUp = true;
  const again = busyButton('button', '다시 읽기', '읽는 중', set => {
    set(true);
    askMap().then(found, () => {
      set(false);
      F.say('전체 지도를 못 읽었다');
    });
  });
  again.button.addEventListener('click', again.press);
  vacate('전체 지도를 못 읽었다', again.button);
}
/* 빈 화면에서 다시 물은 답. 지도가 그새 섰으면 둔다. 셈하기 전의 화면은 다시 짓지 않는다 — 눌러 둔 것과 까닭이 남는다 */
function found(answer) {
  if (shown) return;
  if (answer.made) begin(answer);
  else if (unreadUp) unmade(answer.run);
}
/* 자리를 한 번도 셈하지 않았다. run 은 배치의 「지금 실행」 주소이고, 사람이 그 배치를 지웠으면 없다. 폼이라 스크립트가 못 보내도 눌린다 */
function unmade(run, why = '') {
  unreadUp = false;
  const note = el('p', {class: 'imap-note', role: 'status'}, why);
  if (!run) {
    vacate('아직 자리를 셈하지 않았다', el('p', {class: 'imap-note'}, '배치 화면에 「전체 지도 자리 셈」이 없다. ', el('a', {href: CFG.batch}, '배치 화면에서 다시 만든다')));
    return null;
  }
  const {button, press, set} = busyButton('submit', '지금 셈하기', '셈하는 중', busy => compute(run, busy, note));
  const form = el('form', {method: 'post', action: run}, ...Object.entries({token: CFG.token, back: CFG.back, confirm: 1}).map(([name, value]) => el('input', {type: 'hidden', name, value})), button);
  form.addEventListener('submit', e => {
    e.preventDefault();
    press();
  });
  vacate('아직 자리를 셈하지 않았다', form, note);
  return {set, note};
}
/* 셈은 그 요청 안에서 돈다. 앞의 프록시가 30초에 504 를 내도 관제소는 셈을 계속하니, 답이 무엇이든 다 됐는지는 자료에 묻는다 */
function compute(run, busy, note) {
  let why = '', answered = false;
  fetch(run, {method: 'POST', body: new URLSearchParams({token: CFG.token, back: CFG.back, confirm: '1'})})
    .then(async r => { why = reasonOf(r, r.status >= 500 ? '' : await r.text()); }, () => { why = '보내지 못했다. 연결을 확인하고 다시 누른다'; })
    .finally(() => { answered = true; });
  awaitLayout(busy, note, () => answered && why);
}
/* 안 돈 까닭, 돌고 있거나 돌았으면 '' */
function reasonOf(r, page) {
  if (r.status >= 500) return '';
  if (!r.ok) return `못 돌렸다(${r.status}). 화면을 새로 고치고 다시 누른다`;
  if (r.redirected) return /[?&]gated=/.test(r.url) ? '지금은 배치가 멈춰 있다. 배치 화면에서 까닭을 본다' : '';
  const box = new DOMParser().parseFromString(page, 'text/html').querySelector('.alert');
  if (!box) return '';
  box.querySelectorAll('.msr').forEach(e => e.remove());
  return [...box.childNodes].map(e => e.textContent.trim()).filter(Boolean).join(', ');
}
/* 셈이 끝나 자료가 올 때까지 묻는다 */
function awaitLayout(busy, note, whyNot = () => '') {
  const until = Date.now() + PATIENCE;
  busy(true);
  note.textContent = '처음에는 10초에서 40초쯤 걸린다. 끝나면 지도가 저절로 선다';
  const look = async () => {
    if (shown) return;   /* 다시 보일 때 물은 답으로 이미 섰다 */
    const why = whyNot();   /* 묻기 전에 읽는다 — 까닭이 선 뒤에 한 번은 더 묻는다 */
    const answer = await askMap().catch(() => null);
    if (shown) return;   /* 묻는 사이에 다른 답이 세웠다 — 두 번 세우지 않는다 */
    if (answer && answer.made) begin(answer);
    else if (why || Date.now() > until) {
      busy(false);
      note.textContent = why || '2분이 지나도 셈이 안 끝났다. 배치 화면의 「전체 지도 자리 셈」 이력에 까닭이 있다';
    } else setTimeout(look, POLL);
  };
  setTimeout(look, POLL);
}

/* ── 처음 ─────────────────────────────────────────────────────────── */
const first = JSON.parse(D.getElementById('mp-first').textContent || 'null');
fit();
if (!first) unread();
else if (first.made) begin(first);
else {
  const waits = unmade(first.run), url = new URL(location.href), beaten = url.searchParams.has('raced');
  if (beaten) {   /* 다른 데서 먼저 돌리는 중이다 — 다 될 때까지 기다린다. 새로 고치면 처음 꼴로 묻게 표지는 뗀다 */
    url.searchParams.delete('raced');
    GK.state.replace(url.pathname + url.search, GK.state.get());
    if (waits) awaitLayout(waits.set, waits.note);
  }
}
new ResizeObserver(() => requestAnimationFrame(resized)).observe(F.host);
window.addEventListener('resize', resized);
GK.onTheme(redraw);
D.fonts.addEventListener('loadingdone', redraw);
})();
