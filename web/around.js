/* around — 「이슈 둘레」 화면(이슈 #20806). 이슈 하나와 그 앞뒤를 그림으로 그리고, 점을 누르면 그 이슈가 가운데로 온다.
   배치와 이름의 셈은 web/around_layout.js(`AroundLayout`), 무대와 손짓과 카드와 찾기는 web/graphkit.js(`GK`) 가 맡는다. 여기는 그 둘을 잇는다:
   둘레 받기, 기록, 그리기, 단추, 키, 낭독. 쪽은 around_page.py 가 짓는다(#ar-root 의 data-cfg 에 주소와 상태 낱말, #ar-first 에 첫 둘레).

   셈의 자리는 「글자 크기 1배일 때의 px」다. 무대의 세계 = 셈의 자리 × uz 이고, 그릴 때는 캔버스를 uz 배로 키워 셈의 자리로 그린다.
   주소의 c 도 셈의 자리로 적어 글자 크기를 바꿔도 같은 곳을 가리킨다. */
(() => {
'use strict';
const D = document, root = D.getElementById('ar-root');
if (!root) return;
const GK = window.GK, AL = globalThis.AroundLayout, G = GK.G, K = window.esqFeel.K, CFG = JSON.parse(root.getAttribute('data-cfg'));
const el = GK.el, address = (pattern, id) => pattern.replace('{id}', id);
G.words = CFG.words;
GK.href = id => address(CFG.issue, id);

const HOVER_WAIT = 120;   /* 마우스가 스쳐 갈 때는 둘레를 안 흐린다(ms) */
const TOUCH_REACH = 22;   /* 손가락이 점에서 이만큼 벗어나도 그 점을 누른 것이다(px) — 무대의 누르기와 같은 값 */
const SLOW = 250;         /* 이만큼 답이 없으면 읽는 중이라고 말한다(ms) */
const GIVE_UP = 20000;    /* 이만큼 답이 없으면 못 읽은 것이다(ms) */
const OLD = 30000;        /* 보고 있는 답이 이보다 묵었으면 화면이 다시 보일 때 새로 받는다(ms) */

/* ── 둘레 받기 ── 받은 지 1분 안의 답은 다시 묻지 않는다 ──────────── */
const answers = (() => {
  const FRESH = 6e4, KEEP = 80, held = new Map();
  const put = answer => {
    G.put(answer);
    held.delete(answer.id);
    held.set(answer.id, {answer, at: Date.now()});
    if (held.size > KEEP) held.delete(held.keys().next().value);
    return answer;
  };
  /* 받아 둔 답, 없거나 낡았으면 null. `stale` 이면 낡은 것도 준다 */
  const get = (id, stale) => {
    const got = held.get(id);
    return got && (stale || Date.now() - got.at < FRESH) ? got.answer : null;
  };
  const age = id => held.has(id) ? Date.now() - held.get(id).at : Infinity;
  const ask = async (id, signal) => {
    const r = await fetch(address(CFG.data, id), {signal, cache: 'no-store'});
    if (r.status === 404) throw Object.assign(new Error('없는 이슈'), {missing: true});
    const answer = r.ok ? await r.json() : null;
    if (!answer || !answer.ok) throw new Error('이슈를 못 읽었다');
    put(answer);
    /* 봉한 옛 번호로 물으면 새 번호의 답이 온다. 옛 번호에도 그것을 둔다 — 안 그러면 옛 번호의 칸에 돌아올 때 낡은 그림이 다시 선다 */
    if (answer.id !== id) held.set(id, held.get(answer.id));
    return answer;
  };
  const asking = new Map();   /* 번호 → {promise, abort, askers}. 같은 번호를 함께 물으면 한 번만 받는다 */
  /* -> {promise, stop}. 없는 이슈면 오류에 `missing` 이 선다. stop 은 다른 물은 쪽이 없을 때만 받기를 끊는다 */
  const load = id => {
    let one = asking.get(id);
    if (!one) {
      const abort = new AbortController(), timer = setTimeout(() => abort.abort(), GIVE_UP);
      one = {abort, askers: 0};
      one.promise = ask(id, abort.signal).finally(() => {
        clearTimeout(timer);
        if (asking.get(id) === one) asking.delete(id);
      });
      asking.set(id, one);
    }
    one.askers++;
    let left = false;
    return {promise: one.promise, stop() {
      if (left) return;
      left = true;
      if (--one.askers) return;
      if (asking.get(id) === one) asking.delete(id);
      one.abort.abort();
    }};
  };
  /* 누를 것 같은 이슈를 미리 받는다 — 한 번에 둘까지, 데이터를 아끼는 회선에서는 안 받는다. 실패해도 말하지 않는다 */
  let ahead = 0;
  const thrifty = () => {
    const line = navigator.connection;
    return !!line && (line.saveData || line.type === 'cellular');
  };
  const expect = id => {
    if (ahead >= 2 || get(id) || asking.has(id) || thrifty()) return;
    ahead++;
    load(id).promise.catch(() => {}).finally(() => { ahead--; });
  };
  return {put, get, age, load, expect};
})();

/* ── 기록 ── 이 화면이 이력에 하는 일은 모두 여기를 지난다 ─────────────
   1. 칸 하나는 가운데 이슈 하나다. 주소는 /issues/<번호>/around#c=…&t=…&o=…, state 는 {ar: {i: 번호, d: 이 쪽에서 쌓은 칸의 수}} 다.
   2. 사람이 눌렀을 때 그 자리에서 쌓는다(답을 기다리지 않는다) — 안드로이드 크롬은 누름 없이 쌓은 칸을 뒤로에서 건너뛴다.
   3. state 에 `bk` 열쇠를 쓰지 않는다(web/backlayer.js 의 것이다). 지금 칸을 고쳐 적을 때 남의 열쇠는 그대로 둔다.
   4. ＋ 메뉴, 시트, 찾기는 같은 주소의 칸을 우리 칸 위에 쌓는다. 그 칸에는 `ar` 가 없다 — 그때 우리 자리는 주소로 찾는다(mark).
   5. 못 받은 이슈의 칸은 스스로 걷는다(takeBack). 우리 칸이 맨 위일 때만 걷고, 위에 남의 칸이 있으면 적어 두었다가(covered) 다시 맨 위로 오면 걷는다.
      걷은 것이 맞게 섰는지는 이슈가 아니라 깊이로 본다(떠난 칸의 한 칸 밑) — 뒤로 와서 받는 중에 쌓은 칸의 밑은 그려진 이슈의 것이 아니다.
      그때 오는 popstate 는 사람의 뒤로가 아니다. 걷는 동안 온 누름은 기다린다(settled). popstate 가 안 와도 LOST 뒤에는 놓아 준다.
   6. d 가 0 이면 밑에 우리 칸이 없다 — 그때 history.back() 은 이 화면을 떠난다.
   7. 걷고 선 칸이 그려진 이슈의 것이 아니면(뒤로 와서 받는 중에 누른 것이 실패했다) 뒤로 온 것처럼 그 이슈를 그리고, 그려진 뒤에 못 읽었다는 말을 한다.
      주소와 그림이 갈린 채 두지 않는다. 남의 칸 밑에 두었다가 늦게 걷은 때는 이미 한 말을 그림을 그린 뒤에도 세운다(arrived 의 late). */
const trail = (() => {
  const LOST = 1500;     /* 걷은 칸의 popstate 를 기다리는 한도(ms) */
  const YIELD = 50;      /* 위의 것이 닫힌 뒤 그것이 시킨 일(＋ 메뉴에서 고른 창)이 먼저 칸을 쌓게 두는 틈(ms) */
  const pathShape = CFG.page.split('{id}');
  const pageOf = id => address(CFG.page, id) + location.search;   /* 셸과 이슈 창과 따로 창의 표지(`wdslot`, `wdiw`, `chrome`)는 질의에 있다. 떼면 새로 읽을 때 그 꼴을 잃는다 */
  const known = [];      /* 깊이 → 그 칸의 이슈. 우리 칸 위에 남의 칸이 있을 때 우리 자리를 찾는다 */
  let undoing = null;    /* 걷는 중 {then, from, timer} — from 은 걷는 칸의 표지 */
  let covered = null;    /* 걷지 못하고 남의 칸 밑에 둔 표지 */
  let coveredTimer = 0, waiting = [], came = null, centre = () => -1, arrived = () => {}, changed = () => {};
  const top = () => (history.state && history.state.ar) || null;
  const mark = () => {
    if (top()) return top();
    const id = location.pathname.startsWith(pathShape[0]) ? parseInt(location.pathname.slice(pathShape[0].length), 10) : 0;
    return {i: id > 0 ? id : CFG.id, d: Math.max(0, known.lastIndexOf(id))};
  };
  const coveredOnTop = () => !!covered && !!top() && top().i === covered.i && top().d === covered.d;
  /* 뒤로 한 칸. 사람의 뒤로와 겹쳐도 한 칸만 가게 갈 칸을 이름으로 부르고, 그 칸을 모르면 history.back() 이다 */
  const step = () => {
    const nav = window.navigation, now = nav && nav.currentEntry, below = now && nav.entries()[now.index - 1];
    if (!below || !below.sameDocument || new URL(below.url).pathname !== address(CFG.page, centre())) {
      history.back();
      return;
    }
    const going = nav.traverseTo(below.key);
    going.committed.catch(() => {});
    going.finished.catch(() => {});
  };
  const finish = () => {
    if (!undoing) return;
    const {then, timer} = undoing, queue = waiting;
    clearTimeout(timer);
    undoing = null;
    waiting = [];
    changed();
    if (then) then();
    for (const next of queue) next();
  };
  const undo = then => {
    const from = top();
    undoing = {then, from, timer: setTimeout(() => {
      covered = from;
      finish();
    }, LOST)};
    step();
  };
  /* 이 내려앉음이 사람의 것인지 정한다. 사람의 것이 아니면 참 */
  const isOurs = () => {
    if (top()) known[top().d] = top().i;
    if (covered && top() && top().d < covered.d) covered = null;   /* 그 밑으로 갔다 */
    if (coveredOnTop()) {
      clearTimeout(coveredTimer);
      coveredTimer = setTimeout(() => {
        if (undoing || !coveredOnTop()) return;
        covered = null;
        undo();
      }, YIELD);
      return true;
    }
    if (!undoing) return false;
    const right = mark().d === undoing.from.d - 1;
    if (!right) undoing.then = null;   /* 사람의 뒤로가 겹쳐 더 갔다 — 못 읽었다는 말은 거기 것이 아니다 */
    setTimeout(finish, 0);             /* 이 popstate 를 듣는 다른 스크립트가 먼저 끝나게 */
    /* 할 말이 있으면 걷은 뒤의 일은 그쪽(then)이 한다. 말 없이 걷다가 다른 이슈의 칸에 섰으면 그 이슈를 그려야 한다 */
    return right && (!!undoing.then || mark().i === centre());
  };
  /* GK.state 는 주소가 바뀐 때만 부른다(came). 그 듣개가 먼저 달려 먼저 돈다 — 창에 바로 쏘는 사건은 잡기 단계로 달아도 단 차례대로 온다 */
  GK.state.on(values => { came = values; });
  const landed = () => {
    const values = came, ours = isOurs();
    came = null;
    if (!values) {   /* 주소는 그대로고 칸만 바뀌었다(카드 칸이 걷혔다) — 뒤로의 이름은 다시 센다 */
      changed();
      return;
    }
    if (ours) return;
    arrived(values, !!undoing && mark().d === undoing.from.d - 1);   /* 걷는 중이고 한 칸 밑이면 사람이 간 것이 아니라 늦게 걷은 것이다 */
    changed();
  };
  window.addEventListener('popstate', landed);
  window.addEventListener('hashchange', () => { if (came) landed(); });
  /* 뜬 것 없이 갓 실렸으면 첫 칸에도 표지를 단다 — 같은 이슈의 칸이 둘일 때 깊이를 가린다 */
  if (!history.state) GK.state.replace(location.pathname + location.search, GK.state.get(), {ar: {i: mark().i, d: 0}});
  if (top()) known[top().d] = top().i;
  return {
    depth: () => mark().d,
    /* 지금 칸의 이슈. 못 받은 칸이 남의 칸 밑에 남아 있으면 그 앞의 것, 곧 그려진 이슈다 */
    here: () => covered && (!top() || coveredOnTop()) ? centre() : mark().i,
    push(id, values) {
      if (coveredOnTop()) {   /* 걷으려던 칸이 맨 위다 — 그 칸을 쓴다 */
        covered = null;
        this.replace(id, values);
        return;
      }
      const d = this.depth() + 1;
      if (covered && covered.d >= d) covered = null;
      known.length = d;
      known[d] = id;
      GK.state.push(pageOf(id), values, {ar: {i: id, d}});
      changed();
    },
    replace(id, values) {
      const d = this.depth();
      known[d] = id;
      GK.state.replace(pageOf(id), values, {ar: {i: id, d}});
      changed();
    },
    /* 탭 꼴 셸이 이 쪽 밑에 둔 가운데, 없으면 0. 쪽이 새로 실리면(F5, 이슈에 갔다 온 뒤) 우리 깊이는 0 이어도 셸은 앞 칸을 안다 */
    under() {
      try {
        const m = /\/issues\/(\d+)\/around$/.exec(parent !== window && parent.wdDesk && parent.wdDesk.under ? parent.wdDesk.under(window) : '');
        return m ? +m[1] : 0;
      } catch (e) {
        return 0;
      }
    },
    /* 방금 쌓은 칸을 걷고 then 을 부른다 */
    takeBack(then) {
      if (top()) {
        undo(then);
        return;
      }
      covered = mark();
      if (then) then();
    },
    settled(fn) { if (undoing) waiting.push(fn); else fn(); },
    /* 지금 칸에서 뒤로 가면 서는 이슈, 온 길이 없으면 0. 받는 중인 칸이면 그려진 이슈다 */
    before() {
      const own = !!top() && !coveredOnTop();
      return (own ? pathOf(GK.state.get()) : path).slice(-1)[0] || 0;
    },
    /* on = {drawn, arrived, moved}. drawn() 은 지금 그려진 이슈다. moved() 는 칸이 어떻게든 바뀐 뒤에 부른다.
       arrived(값, late) 는 사람이 뒤로·앞으로 갔거나 주소를 고쳤을 때, 또는 늦게 걷다가 다른 이슈의 칸에 섰을 때(late) 부른다 */
    watch(on) {
      centre = on.drawn;
      arrived = on.arrived;
      changed = on.moved;
    },
  };
})();
const pathOf = values => String(values.t || '').split('.').map(Number).filter(id => id > 0);
const openedOf = values => new Set(values.o ? String(values.o).split('.') : []);
const joined = list => list.length ? list.join('.') : null;

/* ── 지금 그림 ────────────────────────────────────────────────────── */
let me = -1, read = null, plan = null, seen = null;
let path = [];                        /* 온 자취 — 앞서 본 가운데, 여덟까지 */
let opened = new Set();               /* 펼친 묶음의 열쇠 */
let eye = -1, eyeAt = -1e9, eyeTimer = 0;   /* 짚은 이슈와 짚은 때 */
let old = null, moveFrom = 0;         /* 옮겨 가는 동안의 앞 그림 {dots, threads} 과 시작한 때 */
let pending = null;                   /* 받는 중인 이슈 {id, pushed, path, stop, timer, slow} */
let leaving = false;                  /* 다른 이슈로 떠나느라 카드를 닫는 중 */
let wanted = null;                    /* 무대의 크기를 알기 전에 정해진 카메라 */

/* ── 틀과 단추 ────────────────────────────────────────────────────── */
root.querySelectorAll('.ar-msg').forEach(e => e.remove());
const F = GK.frame(root, {label: '이슈 둘레 그림', find: askFind, onFind: id => go(id)});
const firstLine = el('p');
F.cap.append(firstLine);
const backButton = el('button', {type: 'button', class: 'gk-tool ar-back', hidden: true, onclick: goBack},
  GK.icon('undo'), el('span', {}, '돌아가기'), el('b'));
const openLink = el('a', {class: 'gk-tool ar-open', title: '이슈 열기'}, el('b'), ' 열기');
/* 서버가 세운 단추 셋 — 데스크톱은 이 줄에서, 폰은 ＋ 메뉴의 「이 화면」이 대신 누른다 */
const actions = Object.fromEntries([...root.querySelectorAll('[data-pact]')].map(b => [b.getAttribute('data-pact'), b]));
/* 마우스로 눌렀으면 초점을 그림에 돌려준다 — 이어서 화살표로 짚을 수 있게 */
const thenPicture = act => e => {
  act();
  if (e.detail) F.host.focus({preventScroll: true});
};
actions['ar-find'].onclick = () => trail.settled(() => F.find());
actions['ar-fit'].onclick = thenPicture(() => trail.settled(whole));
actions['ar-all'].onclick = thenPicture(() => trail.settled(toggleAll));
F.tools.append(backButton, ...Object.values(actions), openLink);

const legend = el('p', {class: 'ar-key'},
  el('span', {}, el('i', {class: 'doing'}), el('b', {}, CFG.words.doing), el('i'), el('b', {}, `${CFG.words.open}, ${CFG.words.hold}`),
    el('i', {class: 'done'}), el('b', {}, CFG.words.done)),
  el('span', {}, '크고 밝을수록 이어진 이슈가 많다'), el('span', {}, '점을 누르면 그 이슈가 가운데로 온다'));
const messageText = el('span'), retryButton = el('button', {type: 'button', class: 'gk-tool'}, '다시 읽기');
const message = el('div', {class: 'ar-note', hidden: true}, messageText, retryButton);
const WAY_ICON = {up: () => GK.icon('arrow_upward'), down: () => GK.icon('arrow_downward'), left: () => GK.icon('arrow_upward'), right: () => GK.icon('arrow_upward')};   /* 옆은 CSS 가 돌린다 */
const moreButtons = Object.fromEntries(Object.keys(AL.WAYS).map(way => {
  const onclick = thenPicture(() => toMore(way));
  return [way, el('button', {type: 'button', class: 'ar-more', 'data-dir': way, hidden: true, onclick}, WAY_ICON[way](), el('span'))];
}));
/* `<nav>` 로 쓰지 않는다 — 셸의 하단 탭 규칙(web/shell.css `nav{…}`)이 데스크톱에서 감춰 Tab 이 못 닿는다 */
const linkList = el('div', {class: 'ar-links', role: 'navigation', 'aria-label': '이어진 이슈'});
F.main.append(legend, message, ...Object.values(moreButtons), linkList);
const quiet = () => {
  if (legend.hasAttribute('data-off')) return;
  legend.setAttribute('data-off', '');
  forgetSeats();
};
F.main.addEventListener('pointerdown', e => {
  if (linkList.contains(e.target)) return;
  quiet();
  forgetSeats();
}, true);
/* 휠과 트랙패드 벌리기는 누르지 않고 다가간다. 스크롤은 막지 않는다 — 그림의 휠은 graphkit 이 맡는다 */
F.main.addEventListener('wheel', quiet, {capture: true, passive: true});

async function askFind(q) {
  const r = await fetch(CFG.find + encodeURIComponent(q), {cache: 'no-store'});
  const got = r.ok ? await r.json() : null;
  if (!got || !got.ok) throw new Error('이슈를 못 찾았다');
  return got.hits;
}
/* 그림 위 한 줄. retry 를 주면 「다시 읽기」가 선다. 글이 비면 걷는다 */
function tell(s, retry) {
  message.hidden = !s;
  messageText.textContent = s || '';
  retryButton.hidden = !retry;
  retryButton.onclick = retry || null;
  forgetSeats();
  if (s) F.say(s);
}

/* ── 화면의 치수 ── 무대의 px 를 셈의 자리로 ──────────────────────── */
let text = null, seats = null;        /* seats: 단추와 글이 선 자리. 바뀔 때만 다시 잰다 */
/* 재는 캔버스도 문서에 붙인다. 떼어 둔 캔버스는 문서의 언어(`lang`)를 몰라 그리는 것과 다른 글꼴로 재고, 「」 든 제목의 끝 글자가 번호와 겹친다 */
const ruler = el('canvas', {hidden: true}), pencil = ruler.getContext('2d');
root.append(ruler);
function sharpen() {   /* 글꼴이나 글자 크기가 바뀌면 재 둔 폭을 버린다 */
  text = AL.text((s, px, weight) => {
    pencil.font = GK.font(px, weight);
    return pencil.measureText(s).width;
  });
}
sharpen();
function forgetSeats() { seats = null; }
function readSeats() {
  if (seats) return seats;
  const uz = GK.uz(), phone = GK.phone(), base = F.host.getBoundingClientRect(), capOn = !F.cap.hasAttribute('data-off'), capHigh = capOn ? F.cap.offsetHeight : 0;
  /* 좁은 창이나 큰 글자에서 단추 줄이 첫 문장에 닿으면 문장이 줄 밑으로 내려선다 */
  const low = !phone && capOn && F.cap.offsetLeft + F.cap.offsetWidth + 8 > F.tools.offsetLeft;
  F.cap.style.top = low ? F.tools.offsetTop + F.tools.offsetHeight + 8 + 'px' : '';
  const plus = D.querySelector('.fabmain'), blocks = [];
  for (const e of [...F.tools.children, legend, F.cap, message, plus]) {
    if (!e || e.hidden || e.hasAttribute('data-off')) continue;
    const r = e.getBoundingClientRect();
    if (r.width) blocks.push({id: -2, x: (r.left - base.left - 4) / uz, y: (r.top - base.top - 2) / uz, w: (r.width + 8) / uz, h: (r.height + 4) / uz});
  }
  const top = phone ? (capHigh ? capHigh + 4 : 12) : Math.max(capHigh ? 60 : 48, F.tools.offsetTop + F.tools.offsetHeight + 8, capHigh && F.cap.offsetTop + capHigh + 4);
  /* 폰은 바닥에 단추 줄이 있고, 처음에는 그 옆에 범례가 선다 — 둘 가운데 높은 쪽까지 비운다 */
  const chin = phone ? Math.max(openLink.offsetHeight, legend.hasAttribute('data-off') ? 0 : legend.offsetHeight) + 20 : 16;
  seats = {blocks, top: top / uz, foot: chin / uz};
  return seats;
}
/* 지금 카메라로 본 화면을 셈의 자리로 */
function paneAt() {
  const uz = GK.uz(), w = S.w / uz, h = S.h / uz, {top, foot} = readSeats(), touch = GK.phone(), c = S.cam;
  const insets = Object.fromEntries(Object.entries(S.insets).map(([side, px]) => [side, px / uz]));
  return {w, h, k: c.k, ox: w / 2 - c.x / uz * c.k, oy: h / 2 - c.y / uz * c.k, insets, top, foot, row: (touch ? 44 : 32) / uz, touch};
}
const toStage = c => ({x: c.x * GK.uz(), y: c.y * GK.uz(), k: c.k});
const fromStage = c => ({x: c.x / GK.uz(), y: c.y / GK.uz(), k: c.k});
const cameraNow = () => {
  const c = fromStage(S.cam);
  return [+c.x.toFixed(1), +c.y.toFixed(1), +c.k.toPrecision(5)];
};
const look = {issues: G, get text() { return text; }};

/* ── 무대 ─────────────────────────────────────────────────────────── */
const S = GK.Stage(F.host, {
  bounds: {x0: -400, y0: -300, x1: 400, y1: 300}, min: .12, max: 6, over: paint,
  hit: pointUnder,
  onTap: tapped,
  onHover(id) {
    choose(id);
    eyeAt = performance.now();
    clearTimeout(eyeTimer);
    if (id >= 0) eyeTimer = setTimeout(() => {
      S.repaintOver();
      expect(id);
    }, HOVER_WAIT + 10);
  },
  onRest() {
    if (!plan) return;   /* 바쁜 기기에서는 무대를 짓는 도중에 온다 — S 도 아직 없다 */
    /* 받는 동안이나 못 받은 뒤의 칸은 다른 이슈의 것이다 — 지금 그림의 자리를 거기 적지 않는다 */
    if (!pending && trail.here() === me) GK.state.set({c: cameraNow()});
    forgetSeats();
    S.repaintOver();
  },
});
/* 무대의 (x, y) 에서 tol 안에 있는 이슈, 없으면 -1 */
function pointUnder(x, y, tol) {
  if (!plan || !seen) return -1;
  const uz = GK.uz(), pane = paneAt();
  return AL.hit(plan, seen, pane, x / uz * pane.k + pane.ox, y / uz * pane.k + pane.oy, tol * pane.k / uz);
}
/* 누르면 옮겨 갈 이슈면 미리 받는다. 접힌 묶음의 점은 눌러도 펼치기만 한다 */
function expect(id) {
  const d = plan && plan.dots.get(id);
  if (d && id !== me && !d.opens) answers.expect(id);
}
function tapped(id, p) {
  if (!plan) return;
  const uz = GK.uz(), keys = AL.spotAt(seen, p.x / uz, p.y / uz) || (id >= 0 && plan.dots.get(id).opens);
  /* 멀리서는 줄이 촘촘하다 — 먼저 다가간다 */
  if (GK.phone() && S.cam.k <= .72) S.fly({x: plan.wide ? p.wx : toStage(AL.aim(plan, paneAt())).x, y: p.wy, k: 1});
  else if (keys) toggle(keys);
  else if (id < 0) GK.card.close();
  else if (id === me && !pending) detail();
  else go(id);
}
F.host.addEventListener('pointermove', e => {
  if (e.pointerType !== 'mouse' || e.buttons || !seen) return;
  const r = F.host.getBoundingClientRect(), uz = GK.uz();
  F.host.style.cursor = AL.spotAt(seen, (e.clientX - r.left) / uz, (e.clientY - r.top) / uz) ? 'pointer' : '';
});

let fingers = 0;   /* 그림에 닿아 있는 손가락과 누른 단추의 수 */
F.host.addEventListener('pointerdown', e => {
  fingers = e.isPrimary ? 1 : fingers + 1;
  if (e.pointerType === 'mouse' || e.wdStageEdge || fingers > 1) return;   /* 왼쪽 띠의 누름은 뒤로 끌기일 수 있어 미리 받지 않는다 */
  const r = F.host.getBoundingClientRect();
  expect(pointUnder(...S.toWorld(e.clientX - r.left, e.clientY - r.top), TOUCH_REACH / S.cam.k));
}, true);
for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, () => { fingers = Math.max(0, fingers - 1); }, true);

/* ── 그리기 ── 캔버스를 uz 배로 키우고 셈의 자리로 그린다 ─────────── */
const {POINTS} = AL, clamp01 = v => v < 0 ? 0 : v > 1 ? 1 : v;
const progress = () => old ? clamp01((performance.now() - moveFrom) / K.gkMove) : 1;
function paint(ctx, v) {
  if (!plan) return false;
  if (progress() >= 1) old = null;
  const moving = !!old, uz = GK.uz(), pane = paneAt(), T = v.T, t = moving ? GK.ease(progress()) : 1;
  const dimming = eye >= 0 && eye !== me && !moving && performance.now() - eyeAt > HOVER_WAIT;
  seen = AL.survey(look, plan, pane, {blocks: readSeats().blocks, eye, count: GK.card.k < 0, last: v.moving ? seen : null});
  showMore(moving ? {} : seen.more);
  const g = {ctx, pane, T, t, dimming, chain: dimming ? AL.chainTo(plan, eye) : null, thick: Math.sqrt(pane.k), size: AL.dotSize(pane.k),
    sx: x => x * pane.k + pane.ox, sy: y => y * pane.k + pane.oy};
  ctx.save();
  ctx.scale(uz, uz);
  drawThreads(g);
  drawOtherBranches(g);
  drawDots(g);
  if (eye >= 0 && plan.dots.has(eye) && !moving) drawRing(g, eye, eye === me ? 9 : 5);
  for (const item of seen.items) drawItem(g, item);
  const turning = pending && pending.slow && plan.dots.has(pending.id);
  if (turning) drawWaiting(g, pending.id);
  ctx.restore();
  return moving || turning ? true : undefined;   /* false 는 판을 치운다는 뜻이다 */
}
const fade = (g, id) => g.chain && !g.chain.has(id) ? .3 : 1;
/* 옮겨 가는 동안의 자리 -> [x, y, 반지름, 진하기] */
function placeNow({t}, id) {
  const b = plan.dots.get(id), a = old && old.dots.get(id);
  return a ? [a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.r + (b.r - a.r) * t, 1] : [b.x, b.y, b.r, old ? t : 1];
}
function strokeThread({ctx, pane, t}, to, from) {
  const at = i => (from ? from[i] + (to[i] - from[i]) * t : to[i]);
  let px = at(0) * pane.k + pane.ox, py = at(1) * pane.k + pane.oy;
  ctx.beginPath();
  ctx.moveTo(px, py);
  for (let i = 1; i < POINTS; i++) {
    const x = at(2 * i) * pane.k + pane.ox, y = at(2 * i + 1) * pane.k + pane.oy;
    if (i === 1) ctx.lineTo((px + x) / 2, (py + y) / 2); else ctx.quadraticCurveTo(px, py, (px + x) / 2, (py + y) / 2);
    px = x;
    py = y;
  }
  ctx.lineTo(px, py);
  ctx.stroke();
}
const MENTION = .3;   /* 언급한 이슈로 가는 줄의 진하기 */
function drawThreads(g) {
  const {ctx, T, t, thick} = g, ink = {flow: T.done, live: T.live, path: T.text, hub: T.text, ment: T.muted};
  const strength = l => l.alpha * (l.style === 'ment' ? MENTION : 1);
  ctx.lineCap = ctx.lineJoin = 'round';
  for (const [id, l] of old ? old.threads : []) {
    if (plan.threads.has(id)) continue;
    ctx.globalAlpha = strength(l) * Math.max(0, 1 - t * 1.6);
    ctx.strokeStyle = ink[l.style];
    ctx.lineWidth = l.w * thick;
    strokeThread(g, l.points);
  }
  for (const style of ['ment', 'flow', 'live', 'hub', 'path']) {
    ctx.strokeStyle = ink[style];
    ctx.setLineDash(style === 'hub' ? [2, 6] : []);
    for (const [id, l] of plan.threads) {
      if (l.style !== style) continue;
      const was = old && old.threads.get(id);
      ctx.globalAlpha = strength(l) * (old && !was ? t * t : 1) * fade(g, id);
      ctx.lineWidth = l.w * thick;
      strokeThread(g, l.points, was && was.points);
    }
  }
  ctx.setLineDash([]);
}
/* 온 길에서 갈라진 다른 갈래 — 이 그림의 물음 밖이라 흐려지며 사라진다 */
function drawOtherBranches(g) {
  const {ctx, T, t, pane: {k}} = g;
  ctx.lineWidth = 1;
  for (const id of read.anc) {
    const {side} = plan.dots.get(id);
    if (!side) continue;
    const at = placeNow(g, id), x = g.sx(at[0]), y = g.sy(at[1]), n = Math.min(9, side), long = 58 * k;
    const fading = plan.wide ? ctx.createLinearGradient(x, 0, x + long, 0) : ctx.createLinearGradient(0, y, 0, y + 34 * k);
    fading.addColorStop(0, T.done);
    fading.addColorStop(1, 'transparent');
    ctx.strokeStyle = fading;
    ctx.globalAlpha = .6 * t * fade(g, id);
    for (let i = 1; i <= n; i++) {
      const f = i / n;
      ctx.beginPath();
      ctx.moveTo(x, y);
      if (plan.wide) ctx.bezierCurveTo(x + long * .5, y, x + long * .5, y + 44 * f * k, x + long, y + (8 + 44 * f) * k);
      else ctx.bezierCurveTo(x, y + 18 * k, x - 22 * f * k, y + 14 * k, x - 24 * f * k, y + 34 * k);
      ctx.stroke();
    }
  }
}
function drawDots(g) {
  const {ctx, T, t} = g;
  for (const [id, d] of old ? old.dots : []) if (!plan.dots.has(id)) drawDot(g, d, d.x, d.y, d.r, Math.max(0, 1 - t * 1.6));
  for (const [id, d] of plan.dots) {
    if (id === me) continue;
    const [x, y, r, alpha] = placeNow(g, id);
    drawDot(g, d, x, y, r, alpha * fade(g, id));
  }
  const d = plan.dots.get(me), [x, y, r] = placeNow(g, me), ring = () => {
    ctx.beginPath();
    ctx.arc(g.sx(x), g.sy(y), r * g.size + 5, 0, 7);
  };
  ctx.globalAlpha = 1;
  ctx.fillStyle = T.bg;
  ring();
  ctx.fill();
  drawDot(g, d, x, y, r, 1);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = T.text;
  ctx.lineWidth = 2;
  ring();
  ctx.stroke();
}
function drawDot({ctx, T, pane, size, sx, sy}, d, wx, wy, radius, alpha) {
  const x = sx(wx), y = sy(wy), r = radius * size;
  if (x < -60 || y < -60 || x > pane.w + 60 || y > pane.h + 60) return;
  ctx.globalAlpha = alpha;
  if (d.open && !d.far) {
    GK.live(ctx, x, y, r, G.state(d.id) === 'doing');
    return;
  }
  /* 언급만 한 이슈는 회색 — 안 끝난 것은 속을 비운다 */
  const mentionFill = d.open && d.role === 'ment' ? T.bg : T.border;
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 7);
  ctx.fillStyle = d.hub ? T.surface : d.far ? mentionFill : GK.ramp(Math.sqrt(G.deg(d.id) / 45));
  ctx.fill();
  ctx.strokeStyle = d.far ? T.muted : d.hub ? T.text : T.rim;
  ctx.lineWidth = d.hub ? 1.5 : r < 4 ? .8 : 1.1;
  ctx.stroke();
  if (d.hub && r > 9) GK.glyph(ctx, 'forum', x, y + 1, Math.round(r * 1.25), T.text);
}
const ringRadius = (g, id, room) => placeNow(g, id)[2] * g.size + room;
function drawRing(g, id, room) {
  const {ox, oy, k} = g.pane;
  g.ctx.globalAlpha = 1;
  GK.ring(g.ctx, {T: g.T, kx: k, ky: k, ox, oy}, placeNow(g, id), ringRadius(g, id, room));
}
/* 받는 중 — 누른 점을 도는 고리. 움직임을 줄인 기기에서는 멈춰 선 고리다 */
function drawWaiting(g, id) {
  const {ctx, T} = g, [x, y] = placeNow(g, id), from = GK.reduced() ? 0 : performance.now() / 140;
  ctx.globalAlpha = 1;
  ctx.beginPath();
  ctx.arc(g.sx(x), g.sy(y), ringRadius(g, id, 7), from, from + 4.4);
  ctx.strokeStyle = T.accent;
  ctx.lineWidth = 3;
  ctx.stroke();
}
function drawItem(g, item) {
  const {ctx, T, t, dimming} = g, tones = {text: T.text, muted: T.muted, live: T.liveInk};
  let alpha = 1, dx = 0, dy = 0;
  if (item.kind === 'caption') {
    alpha = t;
  } else {   /* 이름은 점을 따라 옮겨 간다 */
    const d = plan.dots.get(item.id), now = placeNow(g, item.id);
    dx = (now[0] - d.x) * g.pane.k;
    dy = (now[1] - d.y) * g.pane.k;
    if (item.kind === 'label') alpha = old ? (old.dots.has(item.id) ? Math.max(.25, t) : t) : item.hot || !dimming ? 1 : .55;
    else dx = dy = 0;
  }
  if (item.ground) {
    ctx.globalAlpha = .94;
    ctx.fillStyle = T.bg;
    ctx.fillRect(item.ground.x, item.ground.y, item.ground.w, item.ground.h);
  }
  ctx.globalAlpha = alpha;
  ctx.textBaseline = 'alphabetic';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = T.bg;
  ctx.lineWidth = 4;
  for (const run of item.runs) {
    ctx.font = GK.font(...run.font);
    ctx.textAlign = run.align;
    ctx.fillStyle = tones[run.tone];
    ctx.strokeText(run.s, run.x + dx, run.y + dy);   /* 줄 위에서도 읽히게 바탕색을 두른다 */
    ctx.fillText(run.s, run.x + dx, run.y + dy);
  }
  if (item.icon) GK.glyph(ctx, item.icon.name, item.icon.x, item.icon.y, item.icon.size, T.muted);
}

/* ── 화면 밖에 남은 것 ────────────────────────────────────────────── */
let moreShown = '';
function showMore(more) {
  const uz = GK.uz(), now = Object.entries(more).map(([way, {ids, box}]) => [way, ids.length, box.x * uz | 0, box.y * uz | 0].join()).join(' ');
  if (now === moreShown) return;   /* 매 프레임 불린다 */
  moreShown = now;
  for (const [way, b] of Object.entries(moreButtons)) {
    const got = more[way];
    b.hidden = !got;
    if (!got) continue;
    const n = got.ids.length, {x, y, w, h} = got.box;
    b.lastChild.textContent = AL.moreText(way, n);
    b.setAttribute('aria-label', `남은 이슈가 ${AL.WAYS[way]} ${n}건 더 있다. 그쪽으로 옮긴다`);
    Object.assign(b.style, {left: x * uz + 'px', top: y * uz + 'px', width: w * uz + 'px', height: h * uz + 'px'});
  }
}
function toMore(way) {
  const got = seen && seen.more[way];
  if (!got) return;
  quiet();
  F.hint(false);
  forgetSeats();
  S.fly(toStage(AL.toward(plan, paneAt(), fromStage(S.cam), way, got.ids)));
}

/* ── 그림 세우기 ── 옛 자리에서 새 자리로 옮겨 간다 ───────────────── */
/* 지금 보이는 자리를 화면 px 로 떠 둔다. 움직이는 도중이면 그 가운데 자리다 */
function freeze() {
  const t = GK.ease(progress()), uz = GK.uz(), dots = new Map(), threads = new Map(), toScreen = (x, y) => S.toScreen(x * uz, y * uz);
  for (const [id, d] of plan.dots) {
    const [x, y, r] = placeNow({t}, id), [px, py] = toScreen(x, y);
    dots.set(id, {...d, x: px, y: py, r});
  }
  for (const [id, l] of plan.threads) {
    const was = old && old.threads.get(id), points = new Float32Array(POINTS * 2), at = i => was ? was.points[i] + (l.points[i] - was.points[i]) * t : l.points[i];
    for (let i = 0; i < POINTS; i++) [points[2 * i], points[2 * i + 1]] = toScreen(at(2 * i), at(2 * i + 1));
    threads.set(id, {...l, points});
  }
  return {dots, threads};
}
/* 떠 둔 화면 자리를 새 카메라의 셈의 자리로 */
function thaw(was) {
  const uz = GK.uz(), toPlan = (px, py) => S.toWorld(px, py).map(v => v / uz);
  for (const d of was.dots.values()) [d.x, d.y] = toPlan(d.x, d.y);
  for (const {points} of was.threads.values()) for (let i = 0; i < POINTS; i++) [points[2 * i], points[2 * i + 1]] = toPlan(points[2 * i], points[2 * i + 1]);
  return was;
}
/* camera: 셈의 자리 카메라. 없으면 처음 자리 */
function build(camera, still) {
  if (!read) return;
  if (!S.w || !S.h) {   /* 폰 껍데기에 덮인 면은 0×0 이다 — 크기가 서면 다시 온다 */
    wanted = camera || wanted;
    return;
  }
  const was = plan && !still && !GK.reduced() ? freeze() : null;
  camera = camera || wanted;
  wanted = null;
  forgetSeats();
  const pane = paneAt();
  read = AL.read(lastAnswer, G);   /* 접기가 나무를 고쳐 적으니 늘 새로 짓는다 */
  plan = AL.layout(read, {...look, text, space: pane, opened});
  const cage = AL.cage(plan, pane), uz = GK.uz();
  S.setBounds({x0: cage.x0 * uz, y0: cage.y0 * uz, x1: cage.x1 * uz, y1: cage.y1 * uz});
  const aimAt = show => {
    legend.hidden = show === 'none';
    legend.setAttribute('data-show', show);
    forgetSeats();
    firstView = AL.aim(plan, paneAt());
    S.jump(toStage(camera || firstView));
  };
  aimAt(legend.hasAttribute('data-off') ? 'all' : AL.legendShow(show => {   /* 처음 화면에서 가운데의 글이 비좁으면 범례가 먼저 물러선다 */
    aimAt(show);
    return AL.survey(look, plan, paneAt(), {blocks: readSeats().blocks}).tight;
  }));
  builtUz = uz;
  actions['ar-all'].setAttribute('aria-pressed', String(opened.size > 0));
  old = was ? thaw(was) : null;
  moveFrom = performance.now();
  S.repaintOver();
}
let lastAnswer = null;   /* 지금 가운데의 답 */
let firstView = null;    /* 그 그림의 처음 자리 */
let builtUz = 1;         /* 지금 그림을 세울 때의 글자 크기 배율 */
function home() {
  if (plan) S.fly(toStage(AL.aim(plan, paneAt())));
}
/* 전체 보기, 이미 전체면 처음 자리 */
function whole() {
  if (!plan) return;
  if (S.fitK < 1 && S.cam.k > S.fitK * 1.05) S.fly(toStage(AL.wholeView(plan, paneAt(), S.fitK)));
  else home();
}
function toggle(keys) {
  quiet();
  const on = !keys.every(key => opened.has(key));
  for (const key of keys) {
    if (on) {
      opened.add(key);
    } else {
      opened.delete(key);
      opened.delete(key + 'z');
    }
  }
  const c = fromStage(S.cam), k = Math.max(c.k, .9);
  /* 언급한 이슈의 이름은 왼쪽으로 적힌다 — 들어올 자리를 비켜 준다 */
  const x = plan.wide && on && keys.includes('m') ? Math.min(c.x, paneAt().w / 2 / k - 390) : c.x;
  build({x, y: c.y, k});
  if (!pending && trail.here() === me) GK.state.set({o: joined([...opened]), c: cameraNow()});   /* 다른 이슈의 칸에는 적지 않는다(onRest 와 같다) */
}
function toggleAll() {
  if (!plan) return;
  const keys = opened.size ? [...opened] : [...new Set(plan.captions.flatMap(c => c.keys))];
  if (keys.length) toggle(keys);
}

/* ── 옮겨 가기 ────────────────────────────────────────────────────── */
/* 사람이 이슈를 골랐다(점, 찾기, 카드, 링크 목록, 키) */
function go(id) {
  if (!(id >= 0)) return;
  if (id === me && !pending && trail.here() === me) {
    choose(-1);
    home();
    return;
  }
  const withCard = GK.card.k >= 0;
  leaving = true;
  GK.leave(() => {
    leaving = false;
    trail.settled(() => press(id, withCard));
  });
}
function press(id, withCard) {
  const pushed = pending && pending.pushed;
  if (pending && pending.id === id) return;
  if (id === me && pushed) {   /* 받는 중에 지금 가운데를 눌렀다 — 그만 받는다 */
    stopLoading();
    trail.takeBack();
    return;
  }
  if (id === trail.here() && !pushed) {   /* 뒤로 왔는데 못 읽은 이슈다 — 칸은 이미 있다 */
    open(id, leftAs(GK.state.get()));
    return;
  }
  /* 자취는 지금 칸까지다. 뒤로 와서 아직 받는 중이면 그 칸은 그려진 이슈(me)의 것이 아니다 */
  const next = pushed ? pending.path : [...path, trail.here()].slice(-8), values = {t: joined(next)};
  /* 받는 중이던 이슈는 본 적이 없으니 그 칸을 고쳐 쓴다 — 나중 누름이 이긴다 */
  if (pushed) {
    trail.replace(id, values);
  } else {
    if (plan && trail.here() === me) GK.state.set({c: cameraNow()});   /* 뒤로 오면 이 자리다 */
    trail.push(id, values);
  }
  open(id, {pushed: true, path: next, withCard});
}
/* 이슈를 가운데로. how: {pushed, path, opened, camera, withCard, replace, after} — pushed 는 칸을 이미 쌓았다, replace 는 그린 뒤 지금 칸을 고쳐 적는다.
   after 는 그린 뒤에 할 일이다. 못 그렸거나 그 전에 다른 곳으로 가면 버린다 */
function open(id, how) {
  stopLoading();
  if (me >= 0) quiet();
  const kept = answers.get(id, !how.pushed);
  if (kept) {
    show(kept, how);
    return;
  }
  const {promise, stop} = answers.load(id), mine = {id, pushed: !!how.pushed, path: how.path, stop, slow: false};
  const now = () => {
    mine.slow = true;
    tell(`#${id} 둘레를 읽는 중`);
    S.repaintOver();
  };
  mine.timer = setTimeout(now, plan ? SLOW : 0);
  pending = mine;
  promise.then(answer => {
    if (pending !== mine) return;
    stopLoading();
    show(answer, how);
  }, error => {
    if (pending !== mine) return;
    stopLoading();
    const say = () => {
      if (error.missing) tell(`#${id} 은 없는 이슈다`);
      else tell(`#${id} 둘레를 못 읽었다`, () => {
        tell('');
        if (how.pushed) go(id); else open(id, {...how, after: null});   /* 이 이슈를 다시 읽을 때 앞서 실패한 것의 말은 따라오지 않는다 */
      });
    };
    if (!how.pushed) {
      say();
      return;
    }
    trail.takeBack(() => {
      if (trail.here() === me) say(); else comeBack(GK.state.get(), say);
    });
  });
}
function stopLoading() {
  tell('');
  if (!pending) return;
  const {stop, timer} = pending;
  pending = null;
  clearTimeout(timer);
  stop();
  S.repaintOver();
}
function show(answer, how) {
  const id = answer.id, first = me < 0;
  me = id;
  eye = -1;
  path = how.path || [];
  opened = how.opened || new Set();
  lastAnswer = answer;
  read = AL.read(answer, G);
  if (how.replace || trail.here() !== id) trail.replace(id, {t: joined(path), o: joined([...opened])});   /* 뒤의 것은 봉한 옛 번호 */
  dress();
  build(how.camera);
  if (!first || how.camera) announce();
  if (how.withCard || GK.card.k >= 0) detail();   /* 받는 사이에 연 카드는 앞 가운데의 것이다 — 새 가운데로 다시 채운다 */
  freshen();   /* 전에 받은 답으로 바로 그리고, 묵었으면 뒤에서 새로 받는다 */
  if (how.after) how.after();
}
/* 그림 위에 서 있는 줄을 다시 세우는 함수, 없으면 null. 받는 중의 줄은 그 받기와 함께 버린다 */
function standing() {
  if (message.hidden || pending) return null;
  const said = messageText.textContent, retry = retryButton.onclick;
  return () => tell(said, retry);
}

/* ── 묵은 답 갈기 ── 화면이 다시 보일 때(다른 앱에서 돌아옴, 폰 껍데기에서 위 단계가 걷힘) 조용히 다시 받는다 ── */
let checking = false;
function freshen() {
  if (me < 0 || pending || checking || D.hidden || answers.age(me) < OLD) return;
  const id = me;
  checking = true;
  answers.load(id).promise.then(answer => swapIn(id, answer), () => {}).finally(() => { checking = false; });   /* 못 받았으면 다음에 보일 때 다시 묻는다 */
}
const contentOf = answer => JSON.stringify({...answer, at: ''});   /* at 은 서버가 읽은 때라 늘 다르다 */
/* 같은 가운데의 새 답 — 달라졌을 때만, 손이 떨어지고 움직임이 멎은 뒤에 그 자리에서 다시 그린다. 카메라, 짚은 이슈, 펼친 묶음은 그대로다.
   그 사이 팀 번호를 받았으면(답의 번호가 다르다) 가운데와 지금 칸의 주소도 새 번호로 간다. 칸은 늘지 않는다 */
function swapIn(id, answer) {
  if (me !== id || pending || contentOf(answer) === contentOf(lastAnswer)) return;
  if (fingers || old || S.isMoving()) {
    setTimeout(() => swapIn(id, answer), 200);
    return;
  }
  const renumbered = answer.id !== id;   /* 보는 사이에 팀 번호를 받았다 — 가운데의 번호가 바뀐다 */
  if (renumbered && trail.here() !== id) return;
  lastAnswer = answer;
  read = AL.read(answer, G);
  if (renumbered) {
    me = answer.id;
    if (opened.delete('p' + id)) opened.add('p' + me);   /* 가운데의 펼친 송이 — 열쇠에 번호가 들어 있다(around_layout.js `packKey`) */
    trail.replace(me, {t: joined(path), o: joined([...opened]), c: cameraNow()});
  }
  dress();
  build(fromStage(S.cam), true);
  if (eye >= 0 && !plan.dots.has(eye)) choose(-1);
  if (renumbered && GK.card.k === id) card();   /* 떠 있는 카드도 새 번호로 다시 채운다 */
}
D.addEventListener('visibilitychange', freshen);
window.addEventListener('pageshow', freshen);
trail.watch({
  drawn: () => me,
  moved: dressBack,
  arrived: (values, late) => comeBack(values, late ? standing() : null),
});
/* 지금 칸의 이슈를 그 칸에 적힌 대로 그린다(뒤로·앞으로, 걷고 선 칸). after 는 그린 뒤에 할 일이다 */
function comeBack(values, after) {
  const id = trail.here(), cancelled = !!pending;
  stopLoading();
  path = pathOf(values);
  if (id === me && (cancelled || !read)) return;   /* 받던 것을 그만뒀다 — 그림은 그대로다 */
  leaving = true;   /* 데스크톱의 뒤로는 뜬 것을 닫지 않는다 — 앞 이슈의 카드와 찾기 칸이 다른 가운데 위에 남지 않게 여기서 닫는다 */
  GK.leave(() => {});
  leaving = false;
  open(id, {...leftAs(values), after});
}
const cameraOf = ({c}) => c ? {x: c[0], y: c[1], k: c[2]} : null;
const leftAs = values => ({path: pathOf(values), opened: openedOf(values), camera: cameraOf(values)});
function goBack() {
  if (!path.length && !(pending && pending.pushed)) return;
  leaving = true;
  GK.leave(() => {
    leaving = false;
    trail.settled(() => {
      if (trail.depth() > 0 || trail.under() === path[path.length - 1]) history.back();
      else open(path[path.length - 1], {path: path.slice(0, -1), replace: true});
    });
  });
}
/* 가운데 이슈의 카드 */
function card() {
  GK.card(me, {stage: S, onPick: go, onClose() {
    forgetSeats();
    if (!leaving) requestAnimationFrame(home);
  }});
}
function detail() {
  if (!plan) return;
  card();
  forgetSeats();
  home();
}

/* ── 가운데가 바뀌면 함께 바뀌는 글 ───────────────────────────────── */
function dress() {
  firstLine.textContent = AL.answer(read, G);
  openLink.href = GK.href(me);
  openLink.firstChild.textContent = '#' + me;
  openLink.setAttribute('aria-label', `#${me} 이슈 열기`);
  const title = `#${me} 둘레`, head = D.querySelector('.top h1'), apart = D.querySelector('.toppop');
  D.title = D.title.replace(/#\d+ 둘레/, title);   /* 앞에 콘솔 이름이 붙어 있다 */
  if (head) head.textContent = title;
  /* 머리의 「따로 열기」 — 서버는 처음 가운데로 적었다. 창 이름에도 번호가 있다(ui.popout_name) */
  if (apart) for (const name of ['href', 'target']) apart.setAttribute(name, apart.getAttribute(name).replace(/(issues[/-])\d+(?=[/-]around)/, '$1' + me));
  if (window.wdRecentMoved) window.wdRecentMoved(title);
  dressBack();
  dressLinks();
}
/* 뒤로의 이름 — 그림의 「돌아가기」, 폰 머리의 단추, 폰 껍데기의 머리. 늘 지금 칸에서 물러서면 서는 곳을 말한다 */
function dressBack() {
  if (me < 0) return;
  const last = trail.before();
  backButton.hidden = !last;
  if (last) {
    backButton.lastChild.textContent = '#' + last;
    backButton.title = '앞서 본 이슈로 돌아가기';
    backButton.setAttribute('aria-label', `#${last}로 돌아가기`);
  }
  const stage = window.wdStage;
  if (stage && stage.restage) stage.restage({name: `#${me} 둘레`, sub: G.title(me), back: last && trail.depth() ? `#${last} 둘레` : '', parent: [/*app*/`/issues/${me}`, `#${me} 정보`]});
}
/* 가운데, 온 길, 남은 이슈의 링크와 나머지의 수 — 화면 낭독기와 Tab 이 읽는다. 초점이 들면 보인다 */
function dressLinks() {
  const link = id => {
    const state = AL.isOpen(G, id) ? AL.lasting(G, id) : G.word(id), href = id === me ? GK.href(id) : address(CFG.page, id);
    const onclick = e => {
      if (id === me || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
      e.preventDefault();
      F.host.focus({preventScroll: true});
      go(id);
    };
    return el('li', {}, el('a', {href, onclick}, `#${id} ${G.title(id)}, ${state}`));
  };
  const group = (name, ids) => ids.length ? [el('p', {}, name), el('ul', {}, ...ids.map(link))] : [];
  const left = read.down.filter(id => AL.isOpen(G, id));
  const rest = [[read.down.length - left.length, '이어진 끝난 이슈'], [read.from.length, '언급한 이슈'], [read.to.length, '언급된 곳']];
  linkList.replaceChildren(...group('가운데 이슈', [me]), ...group('온 길', read.anc), ...group('남은 이슈', left),
    el('p', {}, rest.map(([n, name]) => `${name} ${n}건`).join(', ')));
}
function announce() {
  F.say(`가운데 #${me} ${G.title(me)}, ${G.word(me)}. ${AL.answer(read, G)}. 언급한 이슈 ${read.from.length}건, 언급된 곳 ${read.to.length}건`);
}
/* 이슈를 짚는다(마우스를 올리거나 화살표로) */
function choose(id) {
  if (id === eye) return;
  eye = id;
  S.repaintOver();
  if (id >= 0) F.say(`#${id} ${G.title(id)}, ${AL.isOpen(G, id) ? AL.lasting(G, id) : G.word(id)}`);
}

/* ── 자판 ── 창 잡기 단계에서 받는다. 키 층(web/keys.js)이 `[` `]` 와 `/` 를 먼저 먹기 때문이다 ──────── */
const ARROWS = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]};
function pointAt(id) {
  if (!(id >= 0)) return;
  choose(id);
  eyeAt = -1e9;
  const d = plan.dots.get(id), uz = GK.uz();
  S.reveal([d.x * uz, d.y * uz], 90);
}
function pointAtLeft(by) {
  const {lives} = plan, i = lives.indexOf(eye), n = lives.length;
  if (n) pointAt(lives[i < 0 ? (by > 0 ? 0 : n - 1) : (i + by + n) % n]);
}
/* 이 키가 할 일, 우리 키가 아니면 null. inside: 초점이 단추나 링크에 있지 않다 — 화살표와 Enter 와 Space 는 거기서는 그 단추의 것이다 */
function keyAct(e, inside) {
  const c = window._kb0.ch(e);
  if (inside && ARROWS[e.key]) return () => pointAt(AL.step(plan, eye >= 0 ? eye : me, ARROWS[e.key]));
  if (inside && e.key === 'Enter') return () => { if (eye >= 0 && eye !== me) go(eye); else openLink.click(); };
  if (inside && c === ' ') return () => { if (GK.card.k >= 0) GK.card.close(); else detail(); };
  if (e.key === 'Backspace') return goBack;
  if (c === 'j') return () => pointAtLeft(1);
  if (c === 'k') return () => pointAtLeft(-1);
  if (c === 'o') return toggleAll;
  if (c === '0') return () => {
    choose(-1);
    whole();
  };
  if (c === '[') return () => S.zoomBy(1 / 1.5);
  if (c === ']') return () => S.zoomBy(1.5);
  if (c === '/') return () => F.find();
  return null;
}
window.addEventListener('keydown', e => {
  const kb = window._kb0, body = D.body.classList, page = D.documentElement.classList;
  if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented || !kb || !plan) return;
  if (body.contains('hk-g') || body.contains('hinting') || !page.contains('hkon') || page.contains('sw-open') || kb.isEdit(e.target)) return;
  if (D.querySelector('dialog[open],.sheet.on') || (window.esqRowPanel && window.esqRowPanel.isOpen())) return;
  if (e.key === 'Escape') {
    if (eye >= 0 && GK.card.k < 0 && kb.takeEsc(e)) {
      choose(-1);
      kb.giveBack(null, null, F.host);
    }
    return;
  }
  const focus = D.activeElement, act = keyAct(e, !focus || focus === D.body || focus === F.host);
  if (!act) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.repeat && (e.key === 'Enter' || e.key === 'Backspace' || e.key === ' ')) return;   /* 누르고 있어도 한 번만 옮긴다 */
  F.hint(false);
  quiet();
  forgetSeats();
  act();
}, true);

/* ── 크기와 색이 바뀔 때 ──────────────────────────────────────────── */
/* 머리 밑에서 하단 탭 위까지를 채운다. ＋ 단추가 그림을 덮으면 단추 줄이 비켜선다 */
function fit() {
  const nav = D.querySelector('body > nav:not(.wf-tabs)'), r = nav && nav.getBoundingClientRect();
  const bottom = r && r.height > 0 && r.top < innerHeight && getComputedStyle(nav).position === 'fixed' ? r.top : innerHeight;
  root.style.height = Math.max(160, Math.floor(bottom - root.getBoundingClientRect().top - scrollY)) + 'px';
  const box = root.getBoundingClientRect(), plus = D.querySelector('.fabmain'), p = plus && plus.getBoundingClientRect();
  const covered = p && p.width > 0 && p.left < box.right && p.bottom > box.bottom - 70 && p.top < box.bottom;
  root.style.setProperty('--ar-clear', (covered ? Math.ceil(box.right - p.left) : 0) + 'px');
}
let width = 0, height = 0;
function resized() {
  fit();
  if (!S.w || !S.h || (S.w === width && S.h === height)) return;
  const first = !width;
  width = S.w;
  height = S.h;
  if (first || !plan) build(wanted, true); else standAgain();
}
fit();
new ResizeObserver(() => requestAnimationFrame(resized)).observe(F.host);
window.addEventListener('resize', resized);
/* 크기나 글꼴이 바뀌어 다시 세운다 — 카메라는 같은 곳을 본다. 처음 자리에 있었거나 그림이 눕고 섰으면 새 배치의 처음 자리로 */
function standAgain() {
  const c = {x: S.cam.x / builtUz, y: S.cam.y / builtUz, k: S.cam.k}, wide = plan.wide;
  const moved = Math.abs(c.x - firstView.x) + Math.abs(c.y - firstView.y) + Math.abs(c.k - firstView.k) * 100 > 3;
  build(moved ? c : null, true);
  if (moved && plan.wide !== wide) build(null, true);
}
const redraw = () => {
  sharpen();
  if (plan) standAgain();
};
GK.onTheme(redraw);
D.fonts.addEventListener('loadingdone', redraw);

/* ── 처음 ─────────────────────────────────────────────────────────── */
const start = GK.state.get(), firstAnswer = JSON.parse(D.getElementById('ar-first').textContent || 'null'), how = leftAs(start);
if (how.path.length) quiet();
if (firstAnswer) show(answers.put(firstAnswer), how); else open(CFG.id, how);
if (S.w) {
  width = S.w;
  height = S.h;
}
})();
