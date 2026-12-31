/* river_layout — 「최근 2주」 그림의 셈(이슈 #20806). DOM 을 모른다. 전역 하나 `RiverLayout`, 그리기와 손짓은 web/river.js 가 맡는다.
   같은 것을 넣으면 같은 것이 나온다(시계도 난수도 안 본다).

예 — 답을 받아 화면에 세우기까지
  const RL = RiverLayout, uz = GK.uz();
  const model = RL.model(answer);                                      // answer = /river/data 의 답
  const text = RL.text((s, px, weight) => 글의_폭);                     // 캔버스의 measureText. 글꼴이 바뀌면 새로 만든다
  const plan = RL.layout(model, {w: S.w / uz, h: S.h / uz, touch: GK.phone()}, {day: -1, list: false});
  for (const s of plan.water) 채운다(s.pts);  for (const l of plan.links) 긋는다(l.pts);  for (const [id, [x, y]] of plan.at) 점을_찍는다(id, x, y);
  const {names, sides} = RL.names(model, plan, pane, text, {chosen: me, blocks});
  const marks = RL.axis(model, plan, pane, text, {spot});

단위
  자리는 「글자 크기 1배일 때의 px」다. 화면의 폭과 높이를 글자 크기 배율로 나눠 넣고, 나온 자리에 그 배율을 곱해 그린다.
  때 t 는 첫날 0시부터 센 날수다(1.5 = 둘째 날 낮 12시). day 는 model.days 의 차례(0부터)이고 -1 이면 벌린 날이 없다.
  이슈는 번호(id)로 부른다. pts 는 [x0,y0,x1,y1,…] 을 담은 Float32Array 다.
  pane 은 지금 카메라로 본 화면 {w, h, k, ox, oy, insets{l,t,r,b}, top, foot}. 화면 자리 = 그림 자리*k + ox(oy). insets 는 카드가 가린 폭,
  top·foot 은 위의 글과 아래의 단추가 차지한 높이다. 모두 글자 크기 배율로 나눈 값이다(web/around_layout.js 의 pane 과 같다).

RL.model(answer) → model                       한 답에 한 번. 화면 크기와 상관없다
  ids           세는 이슈(오래된 것부터). 조수 창은 들지 않는다
  get(id)       {id, title, name(제목의 앞 토막), state, open, t, day, talk(조수에게 한 말에서 났나), room(처음 만난 조수 창|null), deg, up(나온 이슈 번호|null), kids[], family}. 창도 읽힌다
                부모가 돌고 도는 고리는 가장 먼저 난 이슈의 위를 끊는다 — 그 이슈의 up 은 null 이고 get·trail·줄·목록이 끊긴 꼴을 따른다
  days[]        {i, date '2026-12-18', ids, n, talk, out, open, short '18 금', long '18일 금요일', count '64개'}. n·talk·out·open 은 서버가 다 센 값이라
                ids 보다 많을 수 있다(상한에 걸린 답). 지난 두 주에서는 short '12/18 금', long '12월 18일 금요일' 이다. bare 는 언제나 '18 금'
  families[]    {root, ids, talk, direct(조수 창에서 바로 났나), outside(처음 이슈가 그림 밖의 이슈에서 났나), big}
  big[]         이름을 다는 큰 갈래, 큰 것부터. 일곱까지
  opens         안 끝난 이슈. 목록에 서는 차례다(오래된 날부터, 그날 안에서는 갈래로 모아)
  list[]        그 목록의 꼴 {day, ago(며칠 전), groups: [{from: 번호|null, title, ids}]}. from 이 있으면 그 이슈에서 둘 이상 나왔다
                ago 는 답을 뜬 날(answer.at)에서 거슬러 센 날수다. 안 끝난 것은 언제나 지금의 상태라 지난 두 주에서는 14 를 넘는다
  sentence      {peak, side, families} — 저마다 끝맺은 글이다. 빠진 토막은 ''. 이어 붙일 때는 빈 것을 빼고 ' ' 로 잇는다
  heading       지난 두 주의 「12월 2일 ~ 15일」. 지금의 두 주면 ''
  peak(가장 부푼 날의 차례, 이슈가 없으면 -1) · total nTalk nOut nOpen(모두 센 값) · cut · scope · past · main(번호|null) · rooms · now(지금의 두 주면 답을 뜬 t, 지난 두 주면 날수) · end(그림이 끝나는 t)

RL.layout(model, {w, h, touch, top, foot, right, drop}, {day, list}) → plan
  w·h 는 무대의 크기, touch 는 폰인가, day 는 벌릴 날, list 는 안 끝난 목록을 폈나(그림이 목록에 자리를 내준다). 둘을 함께 켜지 않는다
                top·foot 은 세운 폰에서 첫 줄과 범례가, 아래의 단추 줄이 차지한 높이다. 그림은 그 사이에 선다(안 주면 위 78, 아래 64)
                drop 은 누운 그림에서 위의 글이 단추 줄 밑으로 내려선 높이다. 그림도 그만큼 내려 선다
                right 는 눕힌 폰에서 오른쪽 아래의 ＋ 단추가 덮는 폭이다. 오늘의 점과 날 이름이 그 왼쪽에서 끝난다
                눕힌 폰에서 낮은 화면(h < LOW)의 벌린 하루는 top(그날의 머리 높이)을 위에 남긴다. 남는 하루가 ROOMY 보다 낮으면 plan.squeezed 다
                벌린 하루의 점은 서로 30px(마우스로 보는 화면은 22px) 떨어져 선다. 작은 폰에서 하루에 70건쯤 되면 자리가 모자라 더 붙는다(360×560 에서 19px 까지)
  w h W H       받은 크기와 그림이 실제로 선 크기(목록을 펴면 한쪽이 짧다)
  standing      참이면 위가 지금이고 조수 쪽이 왼쪽이다(세운 폰). 거짓이면 왼쪽에서 오른쪽으로 흐르고 조수 쪽이 위다
  at            Map(번호 → [x, y]). 창도 든다. main 은 가운데 줄의 끝에 선다
  r             Map(번호 → 반지름). 화면에서의 반지름은 RL.radius(plan, 번호, k) — 다가가도 점은 배율만큼 커지지 않는다. main 이 아닌 창은 0 이다
  order         점을 그리는 차례. 안 끝난 것과 큰 것이 나중이라 위에 선다
  water[]       {pts, family|null, talk}. 닫힌 꼴이다. 처음 둘은 양쪽 물 전체(한쪽이 없으면 그 하나는 넓이가 0), 나머지는 큰 갈래의 짙은 띠
  links[]       {id, from, stem(가운데 줄에서 뻗었나), big, pts}. id 는 새로 난 쪽이다
  trunk         {from, to, thin} 가운데 줄. thin 이면 가는 테두리색 줄로 긋고 끝의 큰 점을 안 그린다(조수에게서 난 이슈가 없는 두 주)
  near          날 이름이 서는 띠의 너비(standing 은 왼쪽, 아니면 아래)
  pos(t)        때 → 시간 축의 자리(standing 이면 y, 아니면 x). 날의 금은 pos(i), 날의 끝은 pos(min(i+1, model.end))
  timeAt(x,y) · dayAt(x,y)   그 자리의 때와 날. 그림 밖이면 가까운 끝
  origin(id)    그림 밖에서 온 처음 이슈가 처음 쪽 끝에서 이어져 오는 길(점선으로 긋는다) → pts
  한 model 에서 나온 두 plan 은 standing 이 같으면 at·water·links 의 차례와 pts 의 길이가 같다 — 하루를 벌릴 때 둘을 섞어 옮기면 된다.
  그동안의 RL.axis 에는 {...plan, pos: 섞은 함수} 를 넣는다

RL.names(model, plan, pane, text, {chosen, blocks}) → {names, sides}
  names[]       {id, lines, x, y, w, h, tie, box}. 글은 NAME 글꼴, i 번째 줄의 가운데 높이는 y + LINE*(i+.5). tie 는 떨어져 선 이름을 점에 잇는 실금
                [[x,y],[x,y]] 이거나 null. x·y·tie 는 화면 자리, box{x0,y0,x1,y1} 는 누름을 받을 그림 자리다
  sides[]       {talk, rows, count, x, y, w, h, right}. 두 물의 이름. rows 는 SIDE 글꼴로 y + 10 + 20*i, count 는 SMALL 글꼴로 y + 8 + 20*rows.length 에,
                right 면 오른쪽 끝을 x + w 에 맞춘다. 다가가거나 하루를 벌렸거나 조수에게서 난 이슈가 없으면 빈다
  chosen 은 고른 이슈(없으면 -1) — 온 길과 간 길의 이름만 선다. 창을 고르면(trail 의 whole) 이름도 두 물의 이름도 없다. blocks[{x,y,w,h}] 는 떠 있는 글과 단추의 화면 자리다. 이름은 그 밑에 서지 않는다
  이름(두 물의 이름도)은 안 끝난 점과 main 의 점을 덮지 않고 서로 겹치지 않는다. 자리가 없는 이름은 빠진다. 고른 이슈가 있으면 흐려진 점은 덮을 수 있다

RL.axis(model, plan, pane, text, {spot}) → [{i, line, from, to, at, name, count, on, strong, quiet, tall, wide, hours: [{at, text}]}]   보이는 날만
  눕힌 그림에서는 한 줄의 글이 APART 보다 가까우면 앞 날의 글이 줄거나 비워진다(name·count 가 '')
  line 은 그날이 시작하는 금, from~to 는 그날의 칸, at 은 글의 가운데(모두 시간 축의 화면 자리). count 가 '' 면 적지 않는다. wide 는 둘레 상자의 너비
  on 고른 날(벌린 날, 목록에서는 spot) · strong 굵게 · quiet 흐리게 · tall 두 줄로 적을 높이가 있다(standing)

RL.trail(model, id) → null | {id, ids:Set, back:[나온 이슈…], root, trunk(가운데 줄까지 가나), outside(점선이 끝까지 가나), whole(창을 골랐나)}
                창을 고르면 그 창에서 난 것 모두다(답의 room 이 그 창인 이슈). 두 주보다 앞선 이슈를 거쳐 온 것도 든다
RL.radius(plan, id, k) · RL.pairs(제목) 이름의 앞 두 낱말 · text.wide(글, 글꼴) · text.wrap(글, 글꼴, 폭, 줄 수) → [줄…]
RL.NAME · RL.SIDE · RL.SMALL 글꼴 [크기, 굵기] · RL.LINE 이름의 줄 높이 */
(() => {
'use strict';
const RL = globalThis.RiverLayout = {};
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v;
const mix = (a, b, e) => a + (b - a) * e;
const smooth = x => {
  x = clamp(x, 0, 1);
  return x * x * (3 - 2 * x);
};

const NAME = RL.NAME = [12, 600], SIDE = RL.SIDE = [16, 600], SMALL = RL.SMALL = [12, 400];
const LINE = RL.LINE = 16;
const NAMED = 7;             /* 이름을 다는 큰 갈래의 수 */
const FALLBACK_MIN = 5, FALLBACK_NAMED = 3;   /* 큰 갈래가 하나도 없는 두 주에서 이름을 다는 갈래(설계 2.3) */
const DAY_MS = 864e5, WEEKDAYS = '일월화수목금토';
const LAST_DAY = .5;         /* 오늘의 칸은 적어도 반 날이다 — 자정을 막 넘겨도 날 이름과 점이 설 자리가 있다 */

/* ── 모형 ─────────────────────────────────────────────────────────── */
/* 제목의 앞 토막. 너무 짧으면 무엇인지 모르니 제목을 다 쓴다 */
const headOf = title => {
  const plain = title.replace(/\(#\d+\)/g, ''), head = plain.split(/ [—–·] /)[0];
  return head.length < 9 ? plain : head;
};
/* 이름의 앞 두 낱말. 「Re:」와 「[1/7]」 같은 차례 표는 무엇에 관한 것인지 말하지 않으니 건너뛴다 */
RL.pairs = title => {
  const head = headOf(title), plain = head.replace(/^(?:(?:re|fwd?):\s*|\[\d+\/\w+\]\s*)+/i, '');
  return (plain || head).split(' ').slice(0, 2).join(' ').replace(/[,.:·—–]+$/, '');
};

/* 그날 0시부터 센 몫. 이슈의 시각은 시간대가 없는 글이라 어디서 읽어도 같은 날에 든다 */
const readTime = iso => {
  const d = new Date(iso), two = v => String(v).padStart(2, '0');
  return {date: `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`,
    part: (d.getHours() * 3600 + d.getMinutes() * 60 + d.getSeconds()) * 1000 / DAY_MS};
};

function readDays(rows, past) {
  return rows.map(([date, talk, out, open], i) => {
    const [year, month, day] = date.split('-').map(Number), week = WEEKDAYS[new Date(year, month - 1, day).getDay()];
    const bare = `${day} ${week}`, prefix = past ? `${month}월 ` : '';
    return {i, date, month, day, ids: [], n: talk + out, talk, out, open, bare, short: past ? `${month}/${bare}` : bare,
      long: `${prefix}${day}일 ${week}요일`, called: `${prefix}${day}일`, count: `${talk + out}개`};
  });
}

function readIssues(answer, days) {
  const dayOf = new Map(days.map(d => [d.date, d.i]));
  return new Map(answer.nodes.map(n => {
    const {date, part} = readTime(n.b), day = dayOf.get(date);
    /* 창은 두 주보다 먼저 열렸을 수 있다. 줄 위에만 서니 처음으로 둔다 */
    return [n.id, {id: n.id, title: n.t, name: headOf(n.t), state: n.s, open: n.s !== 'done', t: day === undefined ? 0 : day + part, day: day ?? -1,
      talk: !!n.side, room: n.room, deg: n.n, hub: !!n.hub, up: n.up ? n.up[0] : null, upTitle: n.up ? n.up[1] : '', kids: [], family: null}];
  }));
}

/* 부모가 돌고 도는 무리에는 처음 이슈가 없어 갈래가 서지 않는다. 고리마다 가장 먼저 난 이슈를 처음으로 삼아 그 위를 끊는다.
   모형의 up 을 비우니 길, 줄, 점선, 목록이 모두 끊긴 꼴을 따른다. 고리에 딸린 꼬리가 더 먼저 났어도 끊는 곳은 고리 안이다 */
function cutLoops(ids, all, joined) {
  const walked = new Set(), older = (a, b) => a.t < b.t || a.t === b.t && a.id < b.id;
  for (const id of ids) {
    const path = new Set();
    let q = all.get(id);
    while (!walked.has(q.id) && !path.has(q.id) && joined(q)) {
      path.add(q.id);
      q = all.get(q.up);
    }
    if (path.has(q.id)) {        /* 지나온 곳에 다시 닿았으면 q 는 고리 안이다 */
      let first = q;
      for (let p = all.get(q.up); p !== q; p = all.get(p.up)) if (older(p, first)) first = p;
      first.up = null;
      first.upTitle = '';
    }
    for (const seen of path) walked.add(seen);
  }
}

/* 나온 이슈가 같은 그림에 있고 큰 창이 아니면 이어진 것이다. 그렇게 이어진 한 무리가 갈래다 */
function readFamilies(ids, all, rooms) {
  const counted = new Set(ids), joined = q => counted.has(q.up) && !all.get(q.up).hub;
  cutLoops(ids, all, joined);
  for (const id of ids) {
    const q = all.get(id);
    if (joined(q)) all.get(q.up).kids.push(id);
  }
  /* 상한에 걸린 답(cut > 0)에서는 부모가 빠진 이슈도 outside 가 되어 점선을 그린다 — 부모가 난 때를 몰라 두 주 앞의 것과 못 가른다 */
  return ids.filter(id => !joined(all.get(id))).map(root => {
    const q = all.get(root), family = {root, ids: [root], talk: q.talk, direct: rooms.has(q.up), outside: q.up !== null && !all.has(q.up), big: false};
    for (const id of family.ids) {        /* 도는 동안 뒤에 붙는다 */
      family.ids.push(...all.get(id).kids);
      all.get(id).family = family;
    }
    return family;
  });
}

function pickBig(families, all, least) {
  const sized = min => families.filter(f => f.ids.length >= min).sort((a, b) => b.ids.length - a.ids.length || all.get(a.root).t - all.get(b.root).t);
  const usual = sized(least), big = usual.length ? usual.slice(0, NAMED) : sized(FALLBACK_MIN).slice(0, FALLBACK_NAMED);
  for (const f of big) f.big = true;
  return big;
}

/* 안 끝난 목록 — 오래된 날부터. 같은 이슈에서 둘 이상 나왔으면 그 이름 밑에 모으고, 나머지가 앞에 선다 */
function readList(days, all, today) {
  const dayNumber = date => Date.parse(date) / DAY_MS;        /* 날짜만 있는 글은 UTC 0시라 차가 딱 떨어진다 */
  return days.map(d => {
    const open = d.ids.map(id => all.get(id)).filter(q => q.open), born = new Map(), groups = new Map();
    const parent = q => q.up !== null && !all.get(q.up)?.hub ? q.up : null;
    for (const q of open) born.set(parent(q), (born.get(parent(q)) || 0) + 1);
    for (const q of open) {
      const from = born.get(parent(q)) > 1 ? parent(q) : null;
      if (!groups.has(from)) groups.set(from, {from, title: from === null ? '' : headOf(q.upTitle), ids: []});
      groups.get(from).ids.push(q.id);
    }
    return {day: d.i, ago: dayNumber(today) - dayNumber(d.date), groups: [...groups.values()].sort((a, b) => (a.from ?? -1) - (b.from ?? -1))};
  }).filter(section => section.groups.length);
}

/* 첫 줄의 세 토막. 뒤가 빠지면 앞 토막이 스스로 끝맺는다 */
function readSentence(days, peak, all, anyTalk) {
  const none = {peak: '', side: '', families: ''};
  if (peak < 0) return none;
  const day = days[peak], sizes = new Map();
  for (const id of day.ids) {
    const family = all.get(id).family;
    sizes.set(family, (sizes.get(family) || 0) + 1);
  }
  const byGrowth = ([f, n], [g, m]) => m - n || g.ids.length - f.ids.length || f.root - g.root;
  const grown = [...sizes].filter(([, n]) => n > 1).sort(byGrowth).slice(0, 2);
  let called = grown.map(([f]) => RL.pairs(all.get(f.root).title));
  if (called[0] === called[1]) called = grown.map(([f], i) => `${called[i]} #${f.root}`);
  const outMore = day.out >= day.talk;
  return {
    peak: `${day.called}에 가장 부풀었다(${day.n}개).`,
    side: anyTalk ? `${outMore ? day.out : day.talk}개가 ${outMore ? '조수 밖에서' : '조수에게 한 말에서'} ${called.length ? '났고' : '났다.'}` : '',
    families: called.length ? `${called.join(', ')} 갈래가 컸다.` : '',
  };
}

RL.model = answer => {
  const past = !answer.now, days = readDays(answer.days, past), all = readIssues(answer, days), rooms = new Set(answer.rooms);
  const ids = [...all.keys()].filter(id => !rooms.has(id)).sort((a, b) => all.get(a).t - all.get(b).t || a - b);
  for (const id of ids) days[all.get(id).day].ids.push(id);
  const seen = readTime(answer.at);
  const families = readFamilies(ids, all, rooms), big = pickBig(families, all, answer.big), list = readList(days, all, seen.date);
  const sum = key => days.reduce((n, d) => n + d[key], 0), nTalk = sum('talk'), total = sum('n');
  const peak = total ? days.reduce((best, d) => d.n >= best.n ? d : best).i : -1;      /* 여럿이면 나중 날 */
  const first = days[0], last = days[days.length - 1], now = past ? days.length : days.length - 1 + seen.part;
  return {
    get: id => all.get(id), ids, days, families, big, list, opens: list.flatMap(s => s.groups.flatMap(g => g.ids)),
    sentence: readSentence(days, peak, all, nTalk > 0),
    heading: past ? `${first.month}월 ${first.day}일 ~ ${last.month === first.month ? '' : last.month + '월 '}${last.day}일` : '',
    peak, total, nTalk, nOut: sum('out'), nOpen: sum('open'), cut: answer.cut, scope: answer.scope, past, main: answer.main, rooms: answer.rooms,
    now, end: Math.max(now, days.length - 1 + LAST_DAY),
  };
};

/* 고른 이슈가 온 길과 간 길. 창을 고르면 그 창에서 난 것 모두다 */
RL.trail = (model, id) => {
  const me = model.get(id);
  if (!me) return null;
  if (!me.family) {
    const mine = model.ids.filter(i => model.get(i).room === id);
    return {id, ids: new Set([id, ...mine]), back: [], root: null, trunk: true, outside: false, whole: true};
  }
  const {root, direct, outside} = me.family, back = [], from = [id];
  for (let q = me; q.id !== root;) {
    q = model.get(q.up);
    back.push(q.id);
  }
  for (const q of from) from.push(...model.get(q).kids);
  return {id, ids: new Set([...from, ...back]), back, root, trunk: direct, outside, whole: false};
};

/* ── 자리 ─────────────────────────────────────────────────────────────
   물의 두께 = 그 무렵 새로 난 이슈 수. 이슈 하나가 차지하는 넓이가 어디서나 같다.
   때 t 와 가운데 줄에서 떨어진 거리 q(조수 쪽이 +)로 셈하고 at() 이 눕히거나 세운다.
   하루를 벌리면 그날의 길이만 늘고 나머지는 준다. 두께는 그대로라 모양이 이어진다. */
const STEPS = 24;            /* 물의 두께를 하루에 몇 번 재나 */
const SPREAD = .3;           /* 이슈 하나가 앞뒤로 번지는 폭(날) */
const THICKEST = 36;         /* 하루에 하나 꼴일 때의 두께. 이슈가 몇 없는 두 주가 화면을 가득 채우지 않게 한다 */
const FINGER = 30, POINTER = 22;   /* 벌린 하루에서 점 사이의 거리(폰, 마우스) */
const LOW = 320, ROOMY = 120;      /* 눕힌 폰: 이보다 낮은 화면은 벌린 날의 머리 밑에서 시작한다. 그러고 남는 하루가 ROOMY 도 안 되면 머리를 한 줄로 */
const APART = 6;                   /* 눕힌 그림에서 한 줄에 선 두 날의 글 사이 */

/* 그림의 가장자리. start·end 는 시간 축의 앞뒤, near 는 날 이름이 서는 쪽, far 는 그 맞은편이다 */
function margins(standing, touch, day, list, model, top, foot, low, right, drop) {
  if (standing) {
    const near = model.past ? 64 : 54;      /* 지난 두 주는 날 이름에 달이 붙어 길다 */
    return list ? {start: 16, end: 12, near: 70, far: 10} : {start: day >= 0 ? 68 : Math.max(78, top + 14), end: Math.max(64, foot + 8), near, far: 10};
  }
  /* 조수 쪽이 비면 물이 위에서 바로 시작하니 첫 줄이 설 자리를 남긴다. 낮은 화면의 벌린 날은 머리(top)가 그보다 높으면 머리만큼이다 */
  const far = day >= 0 || touch || !model.nTalk ? 44 : 14;
  return {start: 14, end: list ? 24 : Math.max(34, touch && right ? right + 8 : 0), near: list || touch ? 44 : 64, far: (low ? Math.max(far, top) : far) + drop};
}

/* 때와 시간 축의 자리를 잇는다. 벌린 날이 있으면 그날만 길다 */
function timeline(length, end, day, tightest) {
  if (day < 0) {
    const unit = length / end;
    return {along: t => t * unit, back: x => x / unit};
  }
  const close = Math.min(day + 1, end), rest = end - (close - day), unit = rest > 0 ? Math.min(tightest, length * .45 / rest) : 0;
  const room = length - unit * rest, start = day * unit;
  return {
    along: t => t <= day ? t * unit : t < close ? start + (t - day) / (close - day) * room : start + room + (t - close) * unit,
    back: x => {
      if (x > start && x < start + room) return day + (x - start) / room * (close - day);
      if (x <= start) return unit ? x / unit : day;
      return unit ? close + (x - start - room) / unit : close;
    },
  };
}

/* 이슈마다 넓이 1 의 둥근 언덕을 쌓는다. 언덕이 그림 끝에 걸려도 넓이는 1 이다 */
function density(times, count, timeOf) {
  const out = new Float64Array(count), reach = 4 * SPREAD * STEPS, hill = new Float64Array(2 * Math.ceil(reach) + 2);
  for (const t of times) {
    const first = Math.max(0, Math.floor(t * STEPS - reach)), last = Math.min(count - 1, Math.ceil(t * STEPS + reach));
    let whole = 0;
    for (let i = first; i <= last; i++) {
      const away = (timeOf(i) - t) / SPREAD;
      whole += hill[i - first] = Math.exp(-away * away / 2);
    }
    for (let i = first; i <= last; i++) out[i] += hill[i - first] / whole * STEPS;
  }
  return out;
}

/* 한쪽 물을 이루는 띠. 가운데 줄에서 바깥으로 혼자인 이슈, 작은 갈래, 큰 갈래(큰 것이 가장 바깥) 차례다 */
function bandsOf(model, talk, count, timeOf) {
  const mine = model.families.filter(f => f.talk === talk && !f.big), some = ok => mine.filter(ok).flatMap(f => f.ids);
  const bands = [{ids: some(f => f.ids.length === 1), family: null}, {ids: some(f => f.ids.length > 1), family: null},
    ...model.big.filter(f => f.talk === talk).reverse().map(f => ({ids: f.ids, family: f}))];
  for (const b of bands) {
    b.way = talk ? 1 : -1;
    b.thick = density(b.ids.map(id => model.get(id).t), count, timeOf);
  }
  return bands;
}

const thickest = (bands, count) => {
  let most = 0;
  for (let i = 0; i < count; i++) most = Math.max(most, bands.reduce((sum, b) => sum + b.thick[i], 0));
  return most;
};

/* 띠를 가운데 줄에서 바깥으로 쌓는다. lo·hi 는 가운데 줄에서 떨어진 거리다 */
function stack(bands, gap, scale) {
  let lo = new Float64Array(bands[0].thick.length).fill(gap);
  for (const b of bands) {
    b.lo = lo;
    b.hi = lo = lo.map((v, i) => v + b.thick[i] * scale);
  }
  return bands;
}

/* 때 t 의 값. 잰 자리 사이는 곧게 잇는다 */
const read = (values, t) => {
  const x = clamp(t * STEPS, 0, values.length - 1), i = Math.min(values.length - 2, Math.floor(x));
  return values[i] + (values[i + 1] - values[i]) * (x - i);
};

const bare = (deg, scale) => 1.5 * scale + .66 * scale * Math.sqrt(Math.min(42, deg));
/* 이어진 이슈가 많을수록 크고, 안 끝난 점은 작아도 보일 만큼은 크다 */
function radiusOf(q, {standing, touch, day, list}) {
  const scale = standing ? 1 : touch ? .8 : 1.35, near = day >= 0 && q.day === day ? 1.6 : 1;
  return Math.max(q.open ? (touch ? 3 : 3.6) * near : 0, bare(q.deg, scale) * near * (list && !q.open ? .7 : 1));
}
RL.radius = (plan, id, k) => (plan.r.get(id) || 0) * Math.pow(k, .62);

/* 점마다 제 띠 안에서 빈자리를 고른다 — 이웃과 먼 곳, 그다음 나온 이슈와 같은 결. share 는 띠의 두께에서 차지한 자리(0~1)다 */
function seatInBands(model, bands, r, at) {
  const CELL = 14, SPAN = 1 << 12, HALF = SPAN >> 1, grid = new Map(), share = new Map(), home = new Map(), bandOf = new Map();
  const cell = (x, y) => (Math.floor(x / CELL) + HALF) * SPAN + Math.floor(y / CELL) + HALF;
  const free = (x, y, radius) => {
    const middle = cell(x, y);
    let least = 12;
    for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) {
      for (const o of grid.get(middle + i * SPAN + j) || []) least = Math.min(least, Math.hypot(o[0] - x, o[1] - y) - o[2] - radius);
    }
    return least;
  };
  const byWeight = (a, b) => model.get(b).deg - model.get(a).deg || model.get(a).t - model.get(b).t || a - b;
  for (const b of bands) for (const id of [...b.ids].sort(byWeight)) {
    const {t, up} = model.get(id), radius = r.get(id), lo = read(b.lo, t), thick = read(b.hi, t) - lo;
    const edge = Math.min(.5, (radius + .6) / Math.max(.01, thick)), wish = share.has(up) ? share.get(up) : b.family ? .5 : id * .618 % 1;
    let best = -1e9, chosen = .5, seat = null;
    for (let i = 0; i <= 28; i++) {
      const f = edge + (1 - 2 * edge) * i / 28, q = at(t, b.way * (lo + f * thick));
      const score = Math.min(8, free(q[0], q[1], radius)) - Math.abs(f - wish) * thick * .02;
      if (score <= best) continue;
      best = score;
      chosen = f;
      seat = q;
    }
    share.set(id, chosen);
    bandOf.set(id, b);
    home.set(id, seat);
    const key = cell(seat[0], seat[1]), here = grid.get(key);
    if (here) here.push([seat[0], seat[1], radius]); else grid.set(key, [[seat[0], seat[1], radius]]);
  }
  return {share, home, bandOf};
}

/* 겹친 점끼리 조금씩 비켜 세운다. 점은 {x, y, r, open} 이고 keep 이 저마다의 울타리로 되돌리고, 되돌렸으면 참이다 */
function pushApart(dots, rounds, needOf, keep) {
  for (let round = 0; round < rounds; round++) {
    let moved = false;
    for (let i = 0; i < dots.length; i++) for (let j = i + 1; j < dots.length; j++) {
      const p = dots[i], q = dots[j], need = needOf(p, q);
      let dx = q.x - p.x, dy = q.y - p.y;
      if (dx * dx + dy * dy >= need * need) continue;
      let away = Math.hypot(dx, dy);
      if (away < .01) {                     /* 똑같은 자리면 번호가 갈라설 쪽을 정한다 */
        dx = Math.cos(q.id);
        dy = Math.sin(q.id);
        away = 1;
      }
      const push = (need - Math.min(away, need)) / 2 / away * .7;
      p.x -= dx * push;
      p.y -= dy * push;
      q.x += dx * push;
      q.y += dy * push;
      moved = true;
    }
    for (const p of dots) if (keep(p)) moved = true;
    if (!moved) return;
  }
}

const tight = (dots, gap) => dots.some((p, i) => dots.slice(i + 1).some(q => Math.hypot(q.x - p.x, q.y - p.y) < gap));

/* 점을 제자리에서 leash 안에, 그날의 칸(from~to) 안에, 제 쪽 물 안에 둔다. leash 가 없으면 물가를 넘어 그림 끝까지 쓴다.
   점을 옮겼으면 참이다 */
function keeper(plan, from, to, leash) {
  const {standing, mid, W, H, margin, gaps} = plan, middle = (from + to) / 2;
  return p => {
    const radius = p.r + 1, away = Math.hypot(p.x - p.x0, p.y - p.y0);
    let {x, y} = p;
    if (leash && away > leash) {
      x = p.x0 + (x - p.x0) * leash / away;
      y = p.y0 + (y - p.y0) * leash / away;
    }
    let along = standing ? y : x, across = standing ? x : y;
    if (p.talk) {
      const inner = mid - gaps.talk - radius, outer = (standing ? margin.near : margin.far - 6) + radius;
      across = clamp(leash ? Math.max(across, Math.min(p.shore, inner)) : across, outer, inner);
    } else {
      const inner = mid + gaps.out + radius, outer = (standing ? W : H - margin.near) - radius - 2;
      across = clamp(leash ? Math.min(across, Math.max(p.shore, inner)) : across, inner, outer);
    }
    along = clamp(along, Math.min(from + radius, middle), Math.max(to - radius, middle));
    const [nextX, nextY] = standing ? [across, along] : [along, across], moved = nextX !== p.x || nextY !== p.y;
    p.x = nextX;
    p.y = nextY;
    return moved;
  };
}

/* 날마다 점들을 비켜 세운다 → Map(번호 → 자리) */
function settleDays(model, plan, seats, r) {
  const {standing, touch, day, mid} = plan, places = new Map(), gap = touch ? FINGER : POINTER;
  for (const d of model.days) {
    const opened = d.i === day, edges = [plan.pos(d.i), plan.pos(Math.min(d.i + 1, model.end))], from = Math.min(...edges), to = Math.max(...edges);
    const dots = d.ids.map(id => {
      const [x, y] = seats.home.get(id), {t, talk, open} = model.get(id), shore = mid - seats.bandOf.get(id).way * (plan.edge(t, talk) + 4);
      return {id, x, y, x0: x, y0: y, r: r.get(id), open, talk, shore};
    });
    const need = opened ? (p, q) => Math.max(gap, p.r + q.r + 4) : (p, q) => p.r + q.r + (p.open && q.open ? 2 : .8);
    pushApart(dots, opened ? 120 : 9, need, keeper(plan, from, to, opened ? 36 : standing ? 9 : 12));
    /* 한때에 몰려 난 점이 아직 붙어 있으면 골라 누를 수 있게 물가를 넘어 그날의 빈 곳까지 쓴다 */
    if (opened && tight(dots, gap - .5)) {
      /* 같은 때에 난 점은 한 줄로 서서 옆으로 밀리지 않는다. 번호대로 조금 흔들어 푼다 */
      for (const p of dots) p[standing ? 'y' : 'x'] += Math.cos(p.id) * 2;
      pushApart(dots, 400, need, keeper(plan, from, to, 0));
    }
    for (const p of dots) places.set(p.id, [p.x, p.y]);
  }
  return places;
}

/* ── 물과 줄의 꼴 ─────────────────────────────────────────────────── */
const inBand = (b, t, share) => b.way * mix(read(b.lo, t), read(b.hi, t), share);

/* 물길은 부모의 결을 타고 가다가 새 이슈가 난 때에 갈라진다. from·to 는 {t, share(띠에서 차지한 자리), off(비켜 선 만큼)} */
function streamPath(band, from, to, at) {
  const length = to.t - from.t, parts = Math.max(12, Math.ceil(Math.abs(length) * 28)), out = new Float32Array(2 * parts + 2);
  const turn = Math.abs(length) > .1 ? Math.max(0, 1 - .42 / Math.abs(length)) : 0;
  for (let i = 0; i <= parts; i++) {
    const s = i / parts, e = smooth(s), t = from.t + length * s, share = mix(from.share, to.share, smooth((s - turn) / (1 - turn)));
    const p = at(t, inBand(band, t, share));
    out[2 * i] = p[0] + mix(from.off[0], to.off[0], e);
    out[2 * i + 1] = p[1] + mix(from.off[1], to.off[1], e);
  }
  return out;
}

/* 가운데 줄에서 뻗어 오르는 줄기. 조금 앞선 때에서 떠나 이슈에 닿는다 */
function stemPath(band, to, unit, at) {
  const high = Math.abs(inBand(band, to.t, to.share)), lean = Math.min(.5, .06 + high / unit * .4), out = new Float32Array(32);
  for (let i = 0; i <= 15; i++) {
    const e = i / 15, u = 1 - e, back = u ** 3 + 3 * .38 * u * u * e + 3 * .12 * u * e * e;
    const p = at(to.t - lean * back, band.way * (3 * high * .34 * u * e * e + high * e ** 3));
    out[2 * i] = p[0] + to.off[0] * e * e;
    out[2 * i + 1] = p[1] + to.off[1] * e * e;
  }
  return out;
}

/* lo 와 hi 사이의 닫힌 꼴. 바깥 가장자리를 따라 갔다가 안쪽으로 돌아온다 */
function waterShape(lo, hi, way, timeOf, at, first = 0, last = lo.length - 1) {
  const count = last - first + 1, out = new Float32Array(4 * count);
  for (let i = 0; i < count; i++) {
    const t = timeOf(first + i), outer = at(t, way * hi[first + i]), inner = at(t, way * lo[first + i]);
    out.set(outer, 2 * i);
    out.set(inner, 4 * count - 2 - 2 * i);
  }
  return out;
}

function waterOf(talkBands, outBands, timeOf, at) {
  const whole = bands => ({family: null, talk: bands === talkBands,
    pts: waterShape(bands[0].lo, bands[bands.length - 1].hi, bands[0].way, timeOf, at)});
  const dark = b => {
    const wet = v => v > .04;
    return {family: b.family, talk: b.way > 0, pts: waterShape(b.lo, b.hi, b.way, timeOf, at, b.thick.findIndex(wet), b.thick.findLastIndex(wet))};
  };
  return [whole(talkBands), whole(outBands), ...[...talkBands, ...outBands].filter(b => b.family).map(dark)];
}

RL.layout = (model, {w, h, touch, top = 0, foot = 0, right = 0, drop = 0}, {day = -1, list = false} = {}) => {
  const standing = touch && h > w * .9;                /* 폰을 눕히면 데스크톱처럼 눕힌다 */
  const W = list && !standing ? w - (touch ? Math.min(320, w * .46) : 360) : w, H = list && standing ? Math.round(h * .44) : h;
  const low = !standing && touch && day >= 0 && H < LOW, margin = margins(standing, touch, day, list, model, top, foot, low, right, drop), end = model.end;
  const length = Math.max(40, (standing ? H : W) - margin.start - margin.end), wide = Math.max(40, (standing ? W : H) - margin.near - margin.far);
  const {along, back} = timeline(length, end, day, standing ? 20 : 40);
  const pos = standing ? t => margin.start + length - along(t) : t => margin.start + along(t);
  const timeAt = (x, y) => clamp(back(standing ? margin.start + length - y : x - margin.start), 0, end);

  const count = Math.ceil(end * STEPS) + 1, timeOf = i => Math.min(end, i / STEPS);
  const talkBands = bandsOf(model, true, count, timeOf), outBands = bandsOf(model, false, count, timeOf);
  const gaps = standing ? {talk: 6, out: 6} : {talk: 9, out: 10}, sky = standing ? 10 : wide < 420 ? 12 : 40;
  const talkMost = thickest(talkBands, count), outMost = thickest(outBands, count), room = wide - gaps.talk - gaps.out - 2 * sky;
  const scale = Math.min(THICKEST, room / Math.max(1, talkMost + outMost)), spare = (room - (talkMost + outMost) * scale) / 2;
  const mid = (standing ? margin.near : margin.far) + sky + talkMost * scale + gaps.talk + spare;
  const at = standing ? (t, q) => [mid - q, pos(t)] : (t, q) => [pos(t), mid - q];
  stack(talkBands, gaps.talk, scale);
  stack(outBands, gaps.out, scale);
  const shore = {true: talkBands[talkBands.length - 1].hi, false: outBands[outBands.length - 1].hi};

  const plan = {w, h, W, H, standing, touch, day, list, margin, near: margin.near, gaps, mid, pos, timeAt, edge: (t, talk) => read(shore[talk], t),
    squeezed: low && H - margin.near - margin.far < ROOMY,
    dayAt: (x, y) => Math.min(model.days.length - 1, Math.floor(timeAt(x, y)))};
  const r = new Map(model.ids.map(id => [id, radiusOf(model.get(id), plan)]));
  const seats = seatInBands(model, [...talkBands, ...outBands], r, at), places = settleDays(model, plan, seats, r);
  for (const id of model.rooms) {
    places.set(id, at(id === model.main ? end : clamp(model.get(id).t, 0, end), 0));
    r.set(id, id === model.main ? standing ? 6 : 8 : 0);
  }

  const knot = id => {
    const p = places.get(id), h0 = seats.home.get(id);
    return {t: model.get(id).t, share: seats.share.get(id), off: [p[0] - h0[0], p[1] - h0[1]]};
  };
  const links = model.families.flatMap(f => {
    const band = seats.bandOf.get(f.root), stem = {id: f.root, from: model.get(f.root).up, stem: true, big: f.big};
    return (f.direct ? [{...stem, pts: stemPath(band, knot(f.root), length / end, at)}] : []).concat(f.ids.slice(1).map(id => {
      const from = model.get(id).up;
      return {id, from, stem: false, big: f.big, pts: streamPath(band, knot(from), knot(id), at)};
    }));
  });
  return Object.assign(plan, {
    at: places, r, links, order: [...model.ids].sort((a, b) => model.get(a).open - model.get(b).open || model.get(a).deg - model.get(b).deg),
    water: waterOf(talkBands, outBands, timeOf, at), trunk: {from: at(0, 0), to: at(end, 0), thin: !model.nTalk},
    origin: id => {
      const here = knot(id);
      return streamPath(seats.bandOf.get(id), {...here, t: 0}, here, at);
    },
  });
};

/* ── 글 ───────────────────────────────────────────────────────────── */
RL.text = measure => {
  const widths = new Map();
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
  /* 폭에 들게 끝을 「…」로 줄인다. 한 글자는 남긴다 */
  const cut = (s, font, width) => {
    const chars = [...s], head = n => chars.slice(0, n).join('').trimEnd() + '…';   /* UTF-16 칸으로 자르면 이모지가 반으로 갈린다 */
    let lo = 1, hi = chars.length;
    while (lo < hi - 1) {
      const half = (lo + hi) >> 1;
      if (wide(head(half), font) <= width) lo = half; else hi = half;
    }
    return head(lo);
  };
  /* 낱말 사이에서 접는다. 마지막 줄에는 남은 글을 다 넣고 넘치면 줄인다 */
  const wrap = (s, font, width, most) => {
    const words = s.split(' '), lines = [];
    while (words.length && lines.length < most) {
      let line = words.shift();
      if (lines.length === most - 1) line = [line, ...words.splice(0)].join(' ');
      else while (words.length && wide(line + ' ' + words[0], font) <= width) line += ' ' + words.shift();
      lines.push(wide(line, font) > width ? cut(line, font, width) : line);
    }
    return lines;
  };
  return {wide, wrap};
};

/* ── 이름 놓기 ────────────────────────────────────────────────────────
   안 끝난 점과 큰 점은 덮지 않는다. 점에서 떨어지면 실금으로 잇고, 실금은 다른 이름을 지나지 않는다. */
const CLOSE = 1.9;           /* 이만큼 다가가면 큰 갈래 대신 보이는 이슈의 이름이 선다 */
const FAR_VIEW = 1.3;        /* 이보다 다가가면 두 물의 이름을 걷는다 */
const SENTENCE_WIDE = 520;   /* 눕힌 그림의 왼쪽 위는 첫 줄의 자리다. 두 물의 이름이 그 밑에 서지 않는다 */

const seenBy = pane => {
  const {l = 0, t = 0, r = 0, b = 0} = pane.insets || {};
  return {x0: l, y0: t, x1: pane.w - r, y1: pane.h - b};
};
const toScreen = (pane, [x, y]) => [x * pane.k + pane.ox, y * pane.k + pane.oy];
const meets = (a, b, dx, dy) => a.x < b.x + b.w + dx && b.x < a.x + a.w + dx && a.y < b.y + b.h + dy && b.y < a.y + a.h + dy;
const cutShort = lines => lines[lines.length - 1].endsWith('…');

/* 실금 [a, b] 가 네모(조금 넓혀서)를 지나나 */
function crosses([a, b], box) {
  let enter = 0, leave = 1;
  for (const [d, p, lo, hi] of [[b[0] - a[0], a[0], box.x - 3, box.x + box.w + 3], [b[1] - a[1], a[1], box.y - 2, box.y + box.h + 2]]) {
    if (Math.abs(d) < 1e-6) {
      if (p < lo || p > hi) return false;
      continue;
    }
    const one = (lo - p) / d, two = (hi - p) / d;
    enter = Math.max(enter, Math.min(one, two));
    leave = Math.min(leave, Math.max(one, two));
    if (enter > leave) return false;
  }
  return true;
}

/* 화면 네모가 점의 네모(옆으로 over, 위아래로 under 만큼 넓힌)에 닿나 */
const covers = (dot, box, over, under) => dot.x + dot.r + over > box.x && dot.x - dot.r - over < box.x + box.w
  && dot.y + dot.r + under > box.y && dot.y - dot.r - under < box.y + box.h;

/* 보이는 점을 화면 자리의 칸에 담아, 네모 둘레의 점만 골라 준다 */
function dotsOnScreen(model, plan, pane) {
  const CELL = 40, cells = new Map(), main = model.main === null ? [] : [model.main];
  let widest = 0;
  for (const id of [...model.ids, ...main]) {
    const [x, y] = toScreen(pane, plan.at.get(id)), r = RL.radius(plan, id, pane.k);
    if (x < -40 || y < -40 || x > pane.w + 40 || y > pane.h + 40) continue;
    widest = Math.max(widest, r);
    const dot = {id, x, y, r, open: id === model.main || model.get(id).open};
    const key = Math.floor(x / CELL) * 1e4 + Math.floor(y / CELL), here = cells.get(key);
    if (here) here.push(dot); else cells.set(key, [dot]);
  }
  /* 하나라도 걸려 visit 이 참을 내면 거기서 그친다 */
  return (box, visit) => {
    const reach = Math.max(8, widest + 2), x1 = Math.floor((box.x + box.w + reach) / CELL), y1 = Math.floor((box.y + box.h + reach) / CELL);
    for (let i = Math.floor((box.x - reach) / CELL); i <= x1; i++) for (let j = Math.floor((box.y - reach) / CELL); j <= y1; j++) {
      for (const dot of cells.get(i * 1e4 + j) || []) if (visit(dot)) return true;
    }
    return false;
  };
}

/* 이름 하나를 놓아 볼 자리들 — 점의 오른쪽, 왼쪽, 위, 아래, 그다음 둘레를 훑는다 */
function* triesAround({x, y, r}, w, h, reach) {
  yield [x + r + 6, y - h / 2];
  yield [x - r - 6 - w, y - h / 2];
  yield [x - w / 2, y - r - 5 - h];
  yield [x - w / 2, y + r + 5];
  for (let dy = -reach; dy <= reach; dy += 12) for (let dx = -reach - w / 2; dx <= reach + w / 2; dx += 14) yield [x - w / 2 + dx, y - h / 2 + dy];
}

/* 이 자리의 값(작을수록 좋다). 못 서는 자리면 null.
   ground {field(들어야 할 네모), axis(가운데 줄), standing, taken(이미 선 이름), blocks, near(점 찾기), big(안 덮을 점의 크기), lit, crowd, farthest} */
function seatCost(own, box, short, limit, ground) {
  const {field, axis, standing, taken, blocks, near, big, lit, crowd, farthest} = ground, {x, y, w, h} = box;
  if (x < field.x0 || y < field.y0 || x + w > field.x1 || y + h > field.y1) return null;
  /* 이름은 제 점과 같은 쪽 물에 선다 */
  const [spot, from, to] = standing ? [own.x, x, x + w] : [own.y, y, y + h];
  if (spot < axis ? to > axis - 5 : from < axis + 5) return null;
  if (taken.some(q => meets(box, q, 8, 4) || q.tie && crosses(q.tie, box)) || blocks.some(q => meets(box, q, 8, 4))) return null;
  const foot = [clamp(own.x, x + 2, x + w - 2), clamp(own.y, y - 1, y + h + 1)], away = Math.hypot(foot[0] - own.x, foot[1] - own.y) - own.r;
  let cost = Math.max(0, away) * .055 + (short ? 1.5 : 0);
  if (cost >= limit || away > farthest) return null;
  const tie = away > 9 ? [[own.x, own.y], foot] : null;
  if (tie && (taken.some(q => crosses(tie, q)) || blocks.some(q => crosses(tie, q)))) return null;
  const stopped = near(box, q => {
    if (q.id === own.id) return covers(q, box, 2, q.open ? 2 : -1);
    if (lit && !lit.has(q.id)) {
      if (q.x >= x - 8 && q.x <= x + w + 8 && q.y >= y - 6 && q.y <= y + h + 6) cost += .1;
      return false;
    }
    if (q.open || q.r >= big) return covers(q, box, 2, 2);
    if (covers(q, box, 0, -2)) cost += crowd;
    return cost >= limit;
  });
  return stopped || cost >= limit ? null : {cost, tie};
}

/* 이름 하나의 가장 좋은 자리. 넓은 꼴부터 재고, 줄이지 않고 넉넉히 선 꼴이 있으면 거기서 그친다 */
function seatName(own, label, must, shapes, reach, ground, text) {
  let best = null, limit = must ? 12 : 7;
  for (const [width, most] of shapes) {
    const lines = text.wrap(label, NAME, width, most), short = cutShort(lines);
    const w = Math.max(...lines.map(s => text.wide(s, NAME))), h = lines.length * LINE;
    for (const [x, y] of triesAround(own, w, h, reach)) {
      const seat = seatCost(own, {x, y, w, h}, short, limit, ground);
      if (!seat) continue;
      limit = seat.cost;
      best = {id: own.id, lines, x, y, w, h, tie: seat.tie};
    }
    if (best && !cutShort(best.lines) && limit < 3) break;
  }
  return best;
}

/* wanted [{id, weight, must}] 를 무거운 것부터 max 개까지 놓는다 */
function placeNames(model, plan, pane, text, wanted, {max, shapes, reach, blocks, lit, crowd}) {
  const {standing, near: axisWide} = plan, view = seenBy(pane), {k} = pane, top = Math.max(4, pane.top || 0), foot = Math.max(4, pane.foot || 0);
  const ground = {
    field: {x0: view.x0 + (standing ? axisWide : 4) + 4, y0: view.y0 + top, x1: view.x1 - 6, y1: view.y1 - (standing ? foot : axisWide)},
    axis: standing ? plan.mid * k + pane.ox : plan.mid * k + pane.oy, standing, taken: [], blocks, near: dotsOnScreen(model, plan, pane),
    big: standing ? 5 : 7, lit, crowd, farthest: standing ? 90 : 130,
  };
  const seen = wanted.map(want => {
    const [x, y] = toScreen(pane, plan.at.get(want.id));
    return {...want, x, y, r: RL.radius(plan, want.id, k), name: model.get(want.id).name};
  }).filter(q => q.x > view.x0 && q.y > view.y0 && q.x < view.x1 && q.y < view.y1).sort((a, b) => b.weight - a.weight).slice(0, max * 4);
  const same = new Map();
  for (const q of seen) same.set(q.name, (same.get(q.name) || 0) + 1);
  for (const q of seen) {
    if (ground.taken.length >= max) break;
    const label = q.name + (same.get(q.name) > 1 ? ' #' + q.id : ''), put = seatName(q, label, q.must, shapes, reach, ground, text);
    if (!put) continue;
    const {x, y, w, h} = put;
    put.box = {x0: (x - 4 - pane.ox) / k, x1: (x + w + 4 - pane.ox) / k, y0: (y - 2 - pane.oy) / k, y1: (y + h + 2 - pane.oy) / k};
    ground.taken.push(put);
  }
  return ground.taken;
}

/* 한쪽 물의 이름 — 물이 가장 얕은 때의 빈 하늘에 적는다. 점은 물 가장자리 밖으로도 나가니 안 끝난 점(dots)은 따로 피한다. 설 자리가 없으면 null */
function sideName(model, plan, pane, text, blocks, dots, talk) {
  const {standing, mid, near, W, H} = plan, way = talk ? 1 : -1, view = seenBy(pane), number = talk ? model.nTalk : model.nOut;
  const rows = !talk ? ['조수 밖에서'] : standing ? ['조수에게', '한 말에서'] : ['조수에게 한 말에서'];
  const w = Math.max(...rows.map(s => text.wide(s, SIDE))), h = rows.length * 20 + 18;
  const [across, along] = standing ? [w, h] : [h, w], half = along / 2 + 10;
  const sky = standing ? talk ? mid - near : W - mid : talk ? mid : H - near - mid;
  let best = null;
  for (let t = 1; t <= model.end - 1; t += .1) {
    const p = plan.pos(t);
    if (!standing && talk && p < SENTENCE_WIDE) continue;
    let deep = 0;
    for (let e = -1; e <= 1; e += .1) deep = Math.max(deep, plan.edge(standing ? plan.timeAt(0, p + e * half) : plan.timeAt(p + e * half, 0), talk));
    const room = sky - deep - across;
    if (best && room <= best.room) continue;
    const inner = mid - way * (deep + clamp(room / 2, 4, 28)), [x, y] = toScreen(pane, standing ? [inner, p] : [p, inner]);
    const box = {x: standing ? talk ? x - w : x : x - along / 2, y: standing ? y - along / 2 : talk ? y - h : y, w, h};
    if (box.x < view.x0 + (standing ? near : 0) || box.y < view.y0 || box.x + w > view.x1 || box.y + h > view.y1 || blocks.some(q => meets(box, q, 0, 0))) continue;
    if (dots(box, q => q.open && covers(q, box, 2, 2))) continue;
    best = {room, box};
  }
  return best && {talk, rows, count: number + '개', right: standing && talk, ...best.box};
}

const PHONE_SHAPES = [[142, 2], [96, 3], [78, 3], [172, 2]], WIDE_SHAPES = [[178, 2], [250, 2]];   /* 이름의 꼴 [폭, 줄 수] */

RL.names = (model, plan, pane, text, {chosen = -1, blocks = []} = {}) => {
  const {standing, day} = plan, none = {names: [], sides: []}, trail = chosen === -1 ? null : RL.trail(model, chosen);
  if (trail) {
    if (trail.whole) return none;
    /* 고른 이슈의 제목은 카드에 있다. 그림에는 온 길과 큰 가지의 이름만 적는다 */
    const wanted = [...trail.ids].filter(id => id !== chosen).map(id => {
      const q = model.get(id);
      return {id, weight: (trail.back.includes(id) ? 1e3 : 0) + (q.open ? 60 : 0) + q.deg};
    }).filter(q => q.weight >= 6);
    const [x, y] = toScreen(pane, plan.at.get(chosen)), r = RL.radius(plan, chosen, pane.k) + 6, ring = {x: x - r, y: y - r, w: 2 * r, h: 2 * r};
    const how = standing ? {max: 3, shapes: PHONE_SHAPES.slice(0, 2), reach: 60} : {max: 5, shapes: WIDE_SHAPES.slice(0, 1), reach: 80};
    return {names: placeNames(model, plan, pane, text, wanted, {...how, blocks: [...blocks, ring], lit: trail.ids, crowd: 1.6}), sides: []};
  }
  if (plan.list || !model.ids.length) return none;
  const close = day >= 0 || pane.k >= CLOSE, sides = [];
  if (day < 0 && pane.k <= FAR_VIEW && model.nTalk) {
    const dots = dotsOnScreen(model, plan, pane);
    for (const talk of [true, false]) if (talk ? model.nTalk : model.nOut) sides.push(sideName(model, plan, pane, text, blocks, dots, talk));
  }
  const stood = sides.filter(Boolean), issues = day >= 0 ? model.days[day].ids : model.ids;
  const wanted = close ? issues.map(id => ({id, weight: (model.get(id).open ? 40 : 0) + model.get(id).deg}))
    : model.big.map(f => ({id: f.root, weight: f.ids.length, must: true}));
  const how = close ? standing ? {max: 6, reach: 50} : {max: 10, reach: 70} : {max: NAMED, reach: standing ? 150 : 170};
  const names = placeNames(model, plan, pane, text, wanted, {...how, shapes: standing ? PHONE_SHAPES : WIDE_SHAPES, lit: null, crowd: close ? 9 : 1.6,
    blocks: [...blocks, ...stood.map(({x, y, w, h}) => ({x: x - 4, y: y - 2, w: w + 8, h: h + 4}))]});
  return {names, sides: stood};
};

/* ── 날 이름 ──────────────────────────────────────────────────────── */
RL.axis = (model, plan, pane, text, {spot = -1} = {}) => {
  const {standing, list, day} = plan, full = standing ? pane.h : pane.w, marks = [];
  const place = t => plan.pos(t) * pane.k + (standing ? pane.oy : pane.ox);
  /* 눕힌 그림의 칸이 좁으면 달을 빼고, 더 좁으면 요일과 「개」도 뺀다. 날마다 다르지 않게 가장 좁은 온 날에 맞춘다(오늘의 짧은 칸은 옆이 비었다) */
  const others = model.days.filter(d => d.i !== day && d.i + 1 <= model.end);
  const cell = Math.min(...others.map(d => Math.abs(place(d.i + 1) - place(d.i))));
  const fits = write => standing || others.every(d => text.wide(write(d), [12, 600]) + APART <= cell);
  const named = [d => d.short, d => d.bare].find(fits) || (d => String(d.day)), roomy = fits(d => d.count);
  const inked = (m, key) => text.wide(m[key], [12, m.strong ? 600 : 400]), padded = m => Math.max(inked(m, 'name'), inked(m, 'count')) + 12;
  for (const d of model.days) {
    const close = Math.min(d.i + 1, model.end), line = place(d.i), edge = place(close);
    const from = Math.min(line, edge), to = Math.max(line, edge), size = to - from;
    if (to < 0 || from > full) continue;
    const chosen = d.i === day, on = chosen || list && d.i === spot, strong = on || !list && day < 0 && d.i === model.peak;
    /* 다가가서 칸이 화면보다 커지면 글이 보이는 쪽을 따라온다 */
    const at = size < 34 ? (from + to) / 2 : clamp((from + to) / 2, Math.min(to - 17, Math.max(from + 17, 24)), Math.max(from + 17, full - 24));
    const name = chosen ? d.short : named(d), number = list ? d.open : d.n, unit = (standing ? list : !chosen && !roomy) ? '' : '개';
    const count = list && !number ? '' : number + unit;
    marks.push({i: d.i, line, from, to, at, name, count, on, strong, quiet: list && !d.open, tall: chosen || size >= 28,
      hours: list ? [] : hoursOf(d.i, size / (close - d.i) / 24, at)});
    marks[marks.length - 1].wide = padded(marks[marks.length - 1]);
  }
  /* 오늘의 칸은 짧아 글이 어제의 글에 닿는다. 그 오른쪽은 비었으니 비켜 세운다 */
  const [before, today] = marks.slice(-2);
  if (!standing && today && today.i === model.days.length - 1) today.at = Math.max(today.at, Math.min(before.at + (before.wide + today.wide) / 2 - 6, full - today.wide / 2 + 4));
  if (!standing) giveWay();
  return marks;

  /* 칸이 아주 좁거나 오늘의 글이 화면 끝에 막혔으면 앞의 글이 물러선다: 날 수와 개수만, 그래도 닿으면 비운다(짙은 칸의 글은 남긴다) */
  function giveWay() {
    const near = (a, b) => ['name', 'count'].some(key => a[key] && b[key] && b.at - a.at - (inked(a, key) + inked(b, key)) / 2 < APART);
    let next = null;
    for (const m of [...marks].reverse()) {
      if (next && near(m, next)) {
        m.name = String(model.days[m.i].day);
        m.count = m.count.replace('개', '');
        if (!m.on && near(m, next)) m.name = m.count = '';
        m.wide = padded(m);
      }
      if (m.name) next = m;
    }
  }

  /* 칸이 넓으면 시각을 적는다. 날 이름과 겹치는 것은 뺀다 */
  function hoursOf(i, hour, at) {
    const step = [6, 3, 2, 1].filter(n => hour * n > (standing ? 44 : 60)).pop(), out = [];
    if (step) for (let h = step; h < 24 && i + h / 24 <= model.now; h += step) {
      const spotAt = place(i + h / 24);
      if (Math.abs(spotAt - at) > (standing ? 26 : 44)) out.push({at: spotAt, text: String(h).padStart(2, '0') + '시'});
    }
    return out;
  }
};
})();
