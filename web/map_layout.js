/* map_layout — 「전체 지도」 그림의 셈(이슈 #20806). DOM 을 모른다. 전역 하나 `MapLayout`, 그리기와 손짓은 web/map.js 가 맡는다.
   같은 것을 넣으면 같은 것이 나온다(시계도 난수도 안 본다).

예 — 답을 받아 화면에 세우기까지. 점과 선은 바탕(draw)에 긋고, 이름은 위의 얇은 판(over)에서 놓아 그 판에 그린다
  const ML = MapLayout, text = ML.text((s, px, weight) => 글의_폭);   // 캔버스의 measureText. 글꼴이 바뀌면 새로 만든다
  const model = ML.model(answer);                                     // answer = /map/data 의 답(made 가 null 이 아닌 것)
  let plan = ML.layout(model, {w, h, touch: GK.phone()});             // 자리의 크기가 바뀌거나 폰을 돌리면 다시
  let names = [];
  const asked = new Set();                                            // 제목을 청한 곳. 곳마다 한 번만 받는다
  const S = GK.Stage(host, {bounds: plan.bounds, max: 4, pad: ML.PAD, draw, over, …});
  S.jump(ML.home(plan, {t: 글의_높이, b: 단추의_높이}));

  function draw(ctx, v) { … }        // 점은 plan.at[번호] 를 v.sx·v.sy 로 옮긴 자리, 반지름 ML.radius(model, 번호, v.k). 이름은 여기서 안 놓는다
  function over(ctx, v) {            // v 는 화면 자리다(바탕의 여백이 없다). 무대 밖에서 놓아야 하면 S.view() 가 같은 것이다
    const pane = {...v, touch: GK.phone(), uz: GK.uz()};
    const want = ML.wanted(model, plan, pane, {place, chosen, day});
    names = ML.place(want, pane, text, {blocks, prev: names});
    for (const n of names) …         // ctx 를 옮기거나 키우지 않고 그대로: n.tie 의 줄, n.font 로 (n.tx, n.ty) 에 n.text, (n.cx, n.ty) 에 n.count
    for (const p of want.missing) if (!asked.has(p)) { asked.add(p); 제목을_받는다(p).then(t => { model.learn(t); S.repaintOver(); }); }
  }

  pane 에 draw 의 v 를 넣지 않는다. draw 의 v 는 화면보다 넓은 바탕의 자리라(여백 72~200px) 이름이 그만큼 어긋나 글과 단추를 덮는다.
  답에 그 제목이 없을 수 있다(빈 제목, 그 사이에 곳이 바뀜). asked 없이 missing 을 그때마다 받으면 받기와 다시 그리기가 끝없이 돈다.
  누름은 onTap 의 p.wx·p.wy 를 names 의 box 와 견준다. 글이나 단추의 자리가 바뀌면(카드가 열림) S.repaintOver().

단위
  「그림 자리」는 늘린 뒤의 지도 자리다(plan 이 준다. 무대의 세계와 같다). 화면 자리 = 그림 자리*k + ox(oy), 단위는 CSS px 다.
  화면 자리는 무대 자리(host)의 왼쪽 위가 0이다. 이름의 자리와 크기, blocks 가 화면 자리다. 글자 크기 배율(uz)로 나누지 않는다.
  때(day, t)는 첫날(answer.day0) 0시부터 센 날수다(1.5 = 둘째 날 낮 12시).
  이슈는 번호로, 곳은 answer 의 곳 번호로 부른다. 주소에서 온 번호는 넣기 전에 model.get(번호)과 model.placeOf(곳)로 있는지 묻는다(없으면 undefined, null).
  있는 이슈만 받는 것: ML.radius · ML.tone · ML.toIssue · ML.wanted 의 hover. 있는 곳만 받는 것: ML.toPlace · ML.stays · ML.wanted 의 place.
  없는 것을 넣으면 오류가 난다. get·near·own·title·placeOf·step·byKey 와 wanted 의 chosen 은 없는 번호를 받아도 된다.
  주소에서 온 날은 그대로 넣어도 된다(past·dayName·doneBetween·wanted 의 day). 수가 아니면 첫날, 벗어나면 첫날이나 now 로 친다.
  곳 0은 「어느 곳에도 안 든 이슈」(안 든 무리)다. 이슈 번호와 곳 번호는 겹칠 수 있다.
  cam 은 {x, y, k}. x·y 는 화면 한가운데(카드에 가린 데까지 친 w/2, h/2)에 오는 그림 자리다. S.cam 과 같고 S.jump 에 그대로 넣는다.
  insets 는 {l, t, r, b} 화면 px, 없는 쪽은 0이다.

ML.model(answer) → model                       한 답에 한 번. 화면 크기와 상관없다
  ids           선 이슈 모두(답의 차례)
  get(id)       {id, place(곳 번호, 어느 곳도 아니면 -1), deg(이웃 수), state 'done'|'open'|'doing'|'hold', open, born, done(때, 안 끝났으면 null)}
  near(id)      그림에 있는 이웃 번호들 · own(id) 그 가운데 이어 생김·요건·선행으로 이어진 것의 Set(나머지는 언급)
  title(id)     제목. 아직 못 받았으면 '' · learn({번호: 제목}) 나중에 받은 제목을 더한다(?titles= 와 ?i= 의 이웃)
  places[]      이름이 서고 점이 하나라도 있는 곳. 남은 이슈가 많은 것부터, 같으면 이슈가 많은 것부터
                {id, name, size(저장소로 거르기 전의 이슈 수), ids(선 이슈), open(그 가운데 남은 것, 이웃 많은 것부터), left(남은 수), done(다 끝났나)}
                「150건 가운데 18건 남음」의 150은 ids.length 다 — left 와 같은 것을 센 수다
  loose         안 든 무리. 같은 꼴이고 id 는 0. 하나도 없으면 null
  placeOf(곳 번호) → places 의 하나나 loose, 없으면 null
  open[]        안 끝난 점 · bright[] 남은 일이 있는 곳의 끝난 점(진하게) · pale[] 그 밖의 끝난 점(흐리게). 셋을 더하면 ids 다. 이웃 적은 것부터라
                그 차례로 그리면 큰 점이 위에 선다
  lines         {bright(남은 곳 안의 짝), pale(다 끝난 곳 안의 짝), strong(bright 가운데 두 끝의 이웃이 열둘 이상 — 위에 한 번 더 진하게),
                 across(곳을 건너는 짝, 두 끝의 이웃이 다섯 이상)} — 저마다 [[번호, 번호], …] 한 목록이고 곳끼리 모여 있다
                GK.lines 는 부른 한 번 안에서만 선을 세어 250개마다 쉰다. 그러니 목록 하나를 한 번에 주고, 다음 목록 앞에서 yield 한다
  sentence[]    첫 문장의 토막 {text, place?, n?}. text 를 이으면 문장이다. place 가 있으면 누를 수 있는 곳(0은 안 든 무리), n 은 그 토막이 말한 남은 이슈의 수이고
                n 을 모두 더하면 open.length 다
  round[]       j·k 가 도는 차례. 곳마다 모아서(places 의 차례, 안 든 무리가 끝), 곳 안에서는 이웃 많은 것부터
  curve         {counts[], most}. counts[i] 는 i 번째 날(0부터 오늘까지)이 끝날 때, 오늘은 지금 남아 있던 이슈의 수. 띠에서는 min(i + 1, now) 에 찍는다.
                most 는 그 가운데 가장 큰 수(적어도 1)
  now           답을 뜬 때 · day0 첫날 '2026-08-13'

ML.layout(model, {w, h, touch}) → plan         무대의 크기(px)와 폰인가
  at            {번호: [x, y]} 그림 자리. GK 의 pos 로 그대로 넣는다. 세운 화면이면 길게, 누운 화면이면 넓게 늘렸다
  bounds        무대에 줄 네모. 점이 몇 없으면 점들보다 넓다 — 그래야 전체로 볼 때 점 몇 개가 화면만큼 커지지 않는다
  box           점을 모두 담는 네모
  areas         Map(곳 번호 → {x0, y0, x1, y1, x, y}). 그 곳의 점을 모두 담는 네모와 가운데. 안 든 무리는 0
  whole         전체가 드는 배율(무대의 pad 가 ML.PAD 면 S.fitK 와 같다). 얼마나 다가갔나는 늘 k / whole 로 잰다
  w h touch     받은 것

카메라
  ML.home(plan, pads) → cam                    첫 자리. pads {l, t, r, b} 는 둘레의 글과 단추가 차지한 폭(px). 그 안에 그림 전체가 든다
  ML.toPlace(model, plan, 곳 번호, insets) → cam   그 곳의 남은 점이 모두 들고(남은 것이 하나 이하면 곳 전체) 둘레에 제목이 설 자리가 남는다
  ML.toIssue(model, plan, 번호, insets) → cam      그 이슈가 가운데. 이웃의 열에 일곱이 드는 배율
  ML.stays(model, plan, 곳 번호, cam, insets) → 참이면 아직 그 곳을 보고 있다. 거짓이면 화면이 곳을 푼다(멀리 끌었거나 오므렸다)
  ML.forFly(cam, insets) → cam                 S.fly 는 가려지지 않은 곳의 가운데를 받는다. S.fly(ML.forFly(cam, S.insets)) 로 부른다

점
  ML.radius(model, 번호, k, past) → 반지름(화면 px). 다가가면 배율보다 느리게 큰다. past 는 되감는 동안인가(안 끝난 점을 키우지 않는다)
  ML.tone(model, 번호, dark) → 0~1. 끝난 점의 밝기(GK.ramp 에 넣는 값). dark 는 어두운 바탕인가(GK.theme().dark)

차례
  ML.byKey(model, 1~9) → 그 자판이 가는 곳(places 의 하나나 loose), 없으면 null
  ML.step(model, 번호(-1 이면 고른 것 없음), 1|-1, 곳 번호?) → 다음이나 앞의 남은 이슈, 남은 것이 없으면 -1. 끝에서 처음으로 돈다
                곳을 주면 그 안에서만 돈다. 그 곳에 남은 것이 없으면 전체를 돈다

이름
  ML.text(measure) → text                      measure(글, 크기 px, 굵기) → 폭
  ML.wanted(model, plan, pane, state) → want
    pane 은 무대가 draw·over 에 준 v 에 touch 와 uz(글자 크기 배율)를 더한 것이다. 읽는 것은 {w, h, k, ox, oy, clip, touch, uz} 이다
    state {place, chosen, near, day, hover}, 모두 없어도 된다. 「없음」은 빼거나 null 이고 place·chosen·hover 는 -1 도 된다(day 의 -1은 첫날이다).
          앞의 것이 이긴다: hover · chosen(고른 이슈와 이웃) · day(되감은 때) · place(다가간 곳) · 다 없으면 전체
          hover 는 가리킨 이슈의 이름 하나다. 평소 이름을 놓고 따로 한 번 더 불러 그 위에 그린다(prev 로 넘기지 않는다). 이 이름은 점을 덮을 수 있다
          near 는 [[번호, 이어 생김인가], …] — 고른 것이 그림에 없는 큰 창일 때 ?i= 가 준 이웃을 넣는다. 안 주면 model 의 이웃
    → {items, dots, soft, max, missing}. missing 은 제목을 받아야 이름이 서는 곳의 번호들이다(?titles=). -1 은 이름이 서는 곳 밖의 끝난 이슈 모두다
          (그런 점의 get(번호).place 가 -1 이다). 곳마다 한 번만 받는다. 나머지는 ML.place 에 그대로 넘긴다
  ML.place(want, pane, text, {blocks, prev}) → 선 이름들
    blocks [{x, y, w, h}] 는 그림 위의 글과 단추의 화면 자리, prev 는 지난번에 돌려받은 것(처음이면 없음). 없는 상태로 갈아타도 그대로 넣어도 된다
    이름 {issue(번호, 곳이면 -1), place(곳 번호, 이슈면 -1), text, count(남은 수 글, 없으면 ''), font [크기 px, 굵기], quiet(흐린 글씨),
          x, y, w, h(둘레 네모), tx, ty(글의 왼쪽 끝과 가운데 높이. textAlign 'left', textBaseline 'middle'), cx(수가 시작하는 x),
          tie([[x, y], [x, y]] 떨어져 선 이름을 점에 잇는 가는 줄, 없으면 null), box{x0, y0, x1, y1}(누름을 받을 그림 자리),
          slot·home·k(다음 번에 제자리를 찾는 표)}
    이름끼리, blocks 와, 안 끝난 점(되감는 동안은 그날 남은 점)과 겹치지 않는다(hover 는 예외). 고른 이슈가 있으면 이웃과 고른 점만 피한다(나머지는 흐려져 있다)
    이름은 clip 안에 다 들거나 아주 밖에 선다. 다 끝난 곳의 이름은 흐린 덩이 위에, 남은 곳의 이름은 덩이 밑에 선다
    남은 곳과 안 든 무리는 덩이가 보이면 이름도 보인다 — 밑과 위가 막히면 옆, 줄인 이름, 줄로 이은 먼 자리 차례다
    prev 를 주면 온전히 곁에 선 이름은 비어 있는 한 그대로다. 줄였거나 떨어진 곳의 이름은 곁이 비면 돌아간다. 옮겨야 하면 가까운 자리로 가고,
    밀려나기 전 자리(home)가 다시 비면 돌아간다. 남은 곳의 이름은 화면 안으로 당겨지느라 미끄러질 수 있다

되감기
  한 날짜의 수는 하나다 — 그날이 끝난 때(오늘은 지금)의 것이다. past·doneBetween 은 때를 받아 그때가 든 날의 끝으로 셈한다
  ML.dayEnd(model, 때) → 그날이 끝난 때 = 곡선의 그날 점이 선 자리 · ML.dayAt(model, 때) → 그 자리가 가리키는 날(0 첫날)
  ML.there(model, 번호, 때) → 그 이슈가 그날 있었나(그날이 끝나기 전에 났나)
  ML.past(model, 때) → {open[], done[], yet[], by: Map(곳 번호 → 그날 남은 수), top: {place, n}|null}   그날 남아 있던 것, 그날까지 끝난 것, 아직 없던 것
                by 와 top 에는 안 든 무리가 없다. top 은 남은 것이 가장 많은 곳. open 과 yet 은 이웃 적은 것부터, done 은 끝난 차례다 —
                돌리며 doneBetween 을 덧그린 그림과 그날로 바로 간 그림의 위아래가 같다
  ML.doneBetween(model, 앞 때, 뒤 때) → 앞 날이 끝난 뒤부터 뒤 날이 끝날 때까지 끝난 이슈. 끝난 점을 쌓아 그리는 판에 더할 것
  ML.dayName(model, 때) → '12월 24일'
ML.PAD 무대에 줄 pad · ML.LOOSE 안 든 무리의 이름 */
(() => {
'use strict';
const ML = globalThis.MapLayout = {};
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v;
const sides = o => ({l: 0, t: 0, r: 0, b: 0, ...o});

const PAD = ML.PAD = 20;
ML.LOOSE = '어느 곳에도 안 든 이슈';
const STATES = ['done', 'open', 'doing', 'hold'];
const DAY_MS = 864e5;
const ACROSS = 5, STRONG = 12;   /* 곳을 건너는 선과 한 번 더 긋는 선이 두 끝에 바라는 이웃 수 */

/* ── 모형 ─────────────────────────────────────────────────────────── */
/* 시간대가 없는 글이다. 어느 기기에서 읽어도 같은 날수가 나오게 둘 다 UTC 로 읽는다 */
const daysSince = (day0, at) => (Date.parse(at.slice(0, 19) + 'Z') - Date.parse(day0)) / DAY_MS;

function readIssues(answer, named) {
  return new Map(answer.n.map(([id, x, y, place, deg, state, born, done]) => {
    const open = state !== 0;
    /* 소수 둘째 자리로 줄인 때라 끝난 때가 난 때를 앞설 수 있다 */
    return [id, {id, x, y, place: named.has(place) ? place : open ? 0 : -1, deg, state: STATES[state], open, born,
      done: open ? null : Math.max(born, done ?? born)}];
  }));
}

function gather(id, name, size, issues) {
  const open = issues.filter(q => q.open).sort((a, b) => b.deg - a.deg || a.id - b.id).map(q => q.id);
  return {id, name, size, ids: issues.map(q => q.id), open, left: open.length, done: !open.length};
}

/* 서로 이어진 짝을 이웃으로, 그리고 그을 선으로 나눈다. 큰 창은 답에 없다 */
function readPairs(answer, get, placeOf) {
  const near = new Map(answer.n.map(([id]) => [id, []])), own = new Map(answer.n.map(([id]) => [id, new Set()]));
  const inside = new Map(), across = [];
  for (const [list, strong] of [[answer.e, true], [answer.m, false]]) {
    for (let i = 0; i < list.length; i += 2) {
      const a = get(answer.n[list[i]][0]), b = get(answer.n[list[i + 1]][0]);
      near.get(a.id).push(b.id);
      near.get(b.id).push(a.id);
      if (strong) {
        own.get(a.id).add(b.id);
        own.get(b.id).add(a.id);
      }
      if (a.place < 0 || b.place < 0) continue;
      if (a.place !== b.place) {
        if (Math.min(a.deg, b.deg) >= ACROSS) across.push([a.id, b.id]);
      } else if (inside.has(a.place)) inside.get(a.place).push([a.id, b.id]);
      else inside.set(a.place, [[a.id, b.id]]);
    }
  }
  const within = done => [...inside].filter(([id]) => placeOf(id).done === done).flatMap(([, pairs]) => pairs), bright = within(false);
  return {near, own, lines: {bright, pale: within(true), strong: bright.filter(([a, b]) => Math.min(get(a).deg, get(b).deg) >= STRONG), across}};
}

/* 첫 문장. 말한 수를 더하면 언제나 남은 이슈의 수다 */
function tell(places, loose, total) {
  if (!total) return [{text: '남은 이슈가 없다.'}];
  const lit = places.filter(p => p.left), rest = lit.slice(2), doneCount = places.length - lit.length;
  const ending = doneCount ? [{text: ` 흐린 ${doneCount}곳은 다 끝났다.`}] : [];
  if (!places.length) return [{text: '남은 이슈는 '}, {text: `${total}건`, n: total}, {text: '이다.'}];
  if (!lit.length) return [{text: '남은 '}, {text: `${total}건은 어느 곳에도 안 들었다`, place: 0, n: total}, {text: '.'}, ...ending];
  if (lit.length === 1 && !loose) return [{text: `남은 ${total}건은 모두 `}, {text: lit[0].name, place: lit[0].id, n: total}, {text: '에 있다.'}, ...ending];
  const out = [{text: `남은 ${total}건은 `}];
  lit.slice(0, 2).forEach((p, i) => out.push({text: i ? ', ' : ''}, {text: p.name, place: p.id, n: p.left}, {text: `에 ${p.left}건`}));
  if (rest.length) {
    const n = rest.reduce((sum, p) => sum + p.left, 0);
    out.push({text: ', '}, {text: `다른 ${rest.length}곳에 ${n}건`, n});
  }
  if (loose) out.push({text: ' 있고, '}, {text: `${loose.left}건은 어느 곳에도 안 들었다`, place: 0, n: loose.left}, {text: '.'});
  else out.push({text: ' 있다.'});
  return [...out, ...ending].filter(piece => piece.text);
}

/* 날마다 남은 수. 난 날에 하나 더하고 끝난 날에 하나 뺀 뒤 한 번 훑어 쌓는다 */
function curveOf(issues, now) {
  const counts = new Array(Math.floor(now) + 1).fill(0), slot = t => Math.max(0, Math.ceil(t) - 1);
  for (const q of issues) {
    counts[slot(q.born)]++;
    if (q.done !== null) counts[slot(q.done)]--;
  }
  for (let i = 1; i < counts.length; i++) counts[i] += counts[i - 1];
  return {counts, most: counts.reduce((a, b) => Math.max(a, b), 1)};
}

ML.model = answer => {
  const issues = readIssues(answer, new Set(answer.p.map(p => p[0]))), all = [...issues.values()], get = id => issues.get(id);
  const members = new Map();
  for (const q of all) {
    const here = members.get(q.place);
    if (here) here.push(q); else members.set(q.place, [q]);
  }
  const places = answer.p.filter(([id]) => members.has(id)).map(([id, name, size]) => gather(id, name, size, members.get(id)))
    .sort((a, b) => b.left - a.left || b.ids.length - a.ids.length || a.id - b.id);
  const loose = members.has(0) ? gather(0, ML.LOOSE, members.get(0).length, members.get(0)) : null;
  const byId = new Map([...places, ...loose ? [loose] : []].map(p => [p.id, p])), placeOf = id => byId.get(id) || null;
  const {near, own, lines} = readPairs(answer, get, placeOf), titles = new Map(), learn = t => { for (const id in t) titles.set(+id, t[id]); };
  learn(answer.t);
  const small = [...all].sort((a, b) => a.deg - b.deg || a.id - b.id), pick = ok => small.filter(ok).map(q => q.id);
  const lively = q => q.place > 0 && !placeOf(q.place).done, open = pick(q => q.open);
  const now = all.reduce((t, q) => Math.max(t, q.born, q.done ?? 0), Math.max(0, daysSince(answer.day0, answer.at)));
  return {
    ids: all.map(q => q.id), get, near: id => near.get(id) || [], own: id => own.get(id) || new Set(), title: id => titles.get(id) || '', learn,
    places, loose, placeOf, open, bright: pick(q => !q.open && lively(q)), pale: pick(q => !q.open && !lively(q)), lines,
    sentence: tell(places, loose, open.length), round: [...places, ...loose ? [loose] : []].flatMap(p => p.open),
    curve: curveOf(all, now), now, day0: answer.day0,
    small, ended: all.filter(q => !q.open).sort((a, b) => a.done - b.done),   /* 이 파일이 되감을 때 읽는다 */
  };
};

/* ── 차례 ─────────────────────────────────────────────────────────── */
ML.byKey = (model, n) => {
  if (n === 9) return model.loose;
  const p = model.places[n - 1];
  return p && p.left ? p : null;
};

ML.step = (model, id, way, place = -1) => {
  const p = model.placeOf(place), round = p && p.left ? p.open : model.round, i = round.indexOf(id);
  if (!round.length) return -1;
  if (i < 0) return round[way > 0 ? 0 : round.length - 1];
  return round[(i + way + round.length) % round.length];
};

/* ── 자리와 카메라 ────────────────────────────────────────────────── */
const CLOSEST = 1.1;         /* 저절로 다가가는 배율의 끝. 이보다 크면 점 몇 개가 화면을 채운다 */

/* 화면 꼴에 맞춰 늘린다 — 세운 화면은 길게, 누운 화면은 넓게. 폰을 눕히면 아주 낮아서 더 넓힌다 */
const stretchFor = (w, h, touch) => w < h ? [1, 1.5] : touch ? [2.3, 1] : [1.3, 1];

function boundsOf(at, ids) {
  if (!ids.length) return {x0: 0, y0: 0, x1: 0, y1: 0};
  const b = {x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity};
  for (const id of ids) {
    const [x, y] = at[id];
    b.x0 = Math.min(b.x0, x);
    b.y0 = Math.min(b.y0, y);
    b.x1 = Math.max(b.x1, x);
    b.y1 = Math.max(b.y1, y);
  }
  return b;
}
const middleOf = b => [(b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2];
/* 네모 b 가 wide × high px 에 드는 배율 */
const scaleTo = (b, wide, high) => Math.min(Math.max(40, wide) / Math.max(1e-6, b.x1 - b.x0), Math.max(40, high) / Math.max(1e-6, b.y1 - b.y0));

ML.layout = (model, {w, h, touch}) => {
  const [sx, sy] = stretchFor(w, h, touch), at = {};
  for (const id of model.ids) {
    const q = model.get(id);
    at[id] = [q.x * sx, q.y * sy];
  }
  const box = boundsOf(at, model.ids), [x, y] = middleOf(box), wide = w - 2 * PAD, high = h - 2 * PAD;
  const halfX = Math.max(box.x1 - box.x0, wide / CLOSEST) / 2, halfY = Math.max(box.y1 - box.y0, high / CLOSEST) / 2;
  const bounds = {x0: x - halfX, y0: y - halfY, x1: x + halfX, y1: y + halfY};
  const areas = new Map([...model.places, ...model.loose ? [model.loose] : []].map(p => {
    const area = boundsOf(at, p.ids), [mx, my] = middleOf(area);
    return [p.id, {...area, x: mx, y: my}];
  }));
  return {w, h, touch, at, bounds, box, areas, whole: scaleTo(bounds, wide, high)};
};

/* 그림의 (x, y) 가 둘레를 뺀 화면의 가운데에 오는 카메라 */
const centred = ([x, y], k, {l, t, r, b}) => ({x: x - (l - r) / 2 / k, y: y - (t - b) / 2 / k, k});
ML.forFly = (cam, insets) => {
  const {l, t, r, b} = sides(insets);
  return {x: cam.x + (l - r) / 2 / cam.k, y: cam.y + (t - b) / 2 / cam.k, k: cam.k};
};

ML.home = (plan, pads) => {
  const {w, h, box} = plan, edge = w < h ? 8 : PAD, p = sides(pads);
  p.b += 10;                 /* 맨 아래 덩이의 이름이 그 밑에 설 자리 */
  return centred(middleOf(box), Math.min(CLOSEST, scaleTo(box, w - p.l - p.r - 2 * edge, h - p.t - p.b - 2 * PAD)), p);
};

/* 다가가서 볼 네모 — 남은 점이 둘 이상이면 그것들, 아니면 곳 전체 */
const lookAt = (model, plan, place) => {
  const p = model.placeOf(place);
  return p.left > 1 ? boundsOf(plan.at, p.open) : plan.areas.get(place);
};
/* 곳이 wide × high px 에 서는 배율. 둘레는 제목이 설 자리다. 안 든 이슈는 저마다 한 줄씩이라 제목이 안쪽으로도 선다 */
function placeScale(model, plan, place, wide, high) {
  const beside = !plan.touch ? Math.min(190, wide * .22) : place === 0 ? 28 : 64, above = plan.touch ? 72 : 80;
  return Math.min(CLOSEST, scaleTo(lookAt(model, plan, place), wide - 2 * beside, high - 2 * Math.min(above, high * .22)));
}
ML.toPlace = (model, plan, place, insets) => {
  const i = sides(insets), k = placeScale(model, plan, place, plan.w - i.l - i.r, plan.h - i.t - i.b);
  return centred(middleOf(lookAt(model, plan, place)), k, i);
};

ML.toIssue = (model, plan, id, insets) => {
  const i = sides(insets), [x, y] = plan.at[id];
  const far = model.near(id).map(q => Math.hypot(plan.at[q][0] - x, plan.at[q][1] - y)).sort((a, b) => a - b);
  const reach = far.length ? Math.max(60, far[Math.floor((far.length - 1) * .7)]) : 260;
  /* 폰에서는 아래에서 올라온 카드가 절반쯤 가린다 */
  const room = Math.min(plan.w - i.l - i.r, plan.touch ? plan.h * .55 : plan.h - i.t - i.b);
  return centred([x, y], clamp(.4 * room / reach, plan.whole * 2.4, plan.whole * 9), i);
};

ML.stays = (model, plan, place, cam, insets) => {
  const i = sides(insets), area = plan.areas.get(place), {x, y} = ML.forFly(cam, i), slack = 60 / cam.k;
  /* 지도만큼 큰 곳은 다가간 배율이 전체와 비슷하다. 가자마자 풀리지 않게 그 배율로도 견준다 */
  const least = Math.min(plan.whole * 1.25, .8 * placeScale(model, plan, place, plan.w - i.l - i.r, plan.h - i.t - i.b));
  return cam.k >= least && x >= area.x0 - slack && x <= area.x1 + slack && y >= area.y0 - slack && y <= area.y1 + slack;
};

/* ── 점 ───────────────────────────────────────────────────────────── */
ML.radius = (model, id, k, past = false) => {
  const {deg, open} = model.get(id), grown = (1 + .98 * Math.pow(deg, .64)) * Math.pow(k / .14, .62);
  return clamp(grown, open && !past ? 3 : .9, 30);
};
/* 가장 많이 이어진 점도 하얗게까지는 안 올린다 — 끝난 큰 점이 남은 이슈보다 먼저 보였다 */
ML.tone = (model, id, dark) => Math.min(dark ? .5 : .62, Math.sqrt(model.get(id).deg / 42));

/* ── 글 ───────────────────────────────────────────────────────────── */
ML.text = measure => {
  const widths = new Map();
  const wide = (s, font) => {
    const key = font[0] + '/' + font[1] + '/' + s;
    let w = widths.get(key);
    if (w === undefined) {
      if (widths.size > 2e4) widths.clear();
      w = measure(s, font[0], font[1]);
      widths.set(key, w);
    }
    return w;
  };
  /* 폭에 들게 끝을 「…」로 줄인다. 낱말이 갈리면 그 앞에서 끊되, 너무 짧아지면 그냥 끊는다 */
  const fit = (s, font, width) => {
    if (wide(s, font) <= width) return s;
    const chars = [...s];   /* UTF-16 칸으로 자르면 이모지가 반으로 갈린다 */
    let lo = 1, hi = chars.length;
    while (lo < hi - 1) {
      const half = (lo + hi) >> 1;
      if (wide(chars.slice(0, half).join('') + '…', font) <= width) lo = half; else hi = half;
    }
    const gap = chars.lastIndexOf(' ', lo);
    return chars.slice(0, gap > lo * .6 ? gap : lo).join('').replace(/[\s,.·—(]+$/, '') + '…';
  };
  return {wide, fit};
};

/* ── 어떤 이름을 바라나 ───────────────────────────────────────────────
   item {issue, place, text, count, size, bold(굵기), quiet, rank(2 꼭 세울 것, 1 남은 이슈, 0 끝난 것), weight, width(가장 넓은 폭), air(안 끝난 점과 둘 틈)}
   이슈면 점의 화면 자리 {x, y, r, lead(곁에 자리가 없으면 떨어져 서도 되나)}, 곳이면 {area(화면 네모), over(덩이 위에 얹나), rim(덩이 가장자리에 서나),
   seen(덩이가 조금이라도 보이나 — 그러면 이름도 보이는 자리에만 선다)} */
const CLOSE = 1.8;           /* 이만큼 다가가면 남은 이슈의 제목이 선다 */
const toX = (pane, x) => x * pane.k + pane.ox, toY = (pane, y) => y * pane.k + pane.oy;
const spotOf = (model, plan, pane, id, past) => ({x: toX(pane, plan.at[id][0]), y: toY(pane, plan.at[id][1]), r: ML.radius(model, id, pane.k, past)});
const within = (s, b) => s.x > b.x0 && s.y > b.y0 && s.x < b.x1 && s.y < b.y1;

function placeItem(model, plan, pane, p, count, {near = false, past = false} = {}) {
  const a = plan.areas.get(p.id), on = count > 0;
  let top = Infinity, bottom = -Infinity;   /* 점의 크기까지 친 위와 아래. 다가가면 점이 커서 가운데만 재면 이름이 제 점에 얹힌다 */
  for (const id of p.ids) {
    const y = toY(pane, plan.at[id][1]), r = ML.radius(model, id, pane.k, past);
    top = Math.min(top, y - r);
    bottom = Math.max(bottom, y + r);
  }
  const area = {x0: toX(pane, a.x0), y0: top, x1: toX(pane, a.x1), y1: bottom}, c = pane.clip;
  return {issue: -1, place: p.id, text: p.name, count: on ? String(count) : '', quiet: !on,
    size: !on ? 12 : pane.touch ? 13 : 14, bold: on ? 700 : 500,
    rank: on ? 2 : 0, weight: count * 60 + p.ids.length + (on ? 0 : 1e4), width: 260, air: on ? 1 : 10, over: !on && !near, rim: on,
    area, seen: on && area.x1 > c.x0 && area.x0 < c.x1 && area.y1 > c.y0 && area.y0 < c.y1};
}
const issueItem = (model, spot, id, more) => ({issue: id, place: -1, text: model.title(id), count: '', size: 12, bold: 500, quiet: false, rank: 0,
  weight: model.get(id).deg, width: 230, air: 1, ...spot, ...more});

/* 끝난 이슈의 이름은 다가갈수록 작은 점까지 선다. 돌려주는 것은 이름이 서는 가장 적은 이웃 수 */
const leastWhole = z => z <= 2.6 ? Infinity : z < 4 ? 14 : z < 7 ? 7 : z < 10 ? 3 : 1;
const leastInPlace = (z, left) => !left ? (z < 1.5 ? 10 : 4) : z < 1.6 ? Infinity : z < 2.5 ? 8 : 3;

/* 바라는 이름을 모으는 손. spots 는 보이는 점들의 화면 자리, titles 는 그 점들의 제목을 items 에 더하고 아직 못 받은 곳은 missing 에 적는다 */
function collector(model, plan, pane) {
  /* 그리는 판. 가운데가 판 밖이어도 걸친 점이 있어 가장 큰 반지름만큼 넓게 본다 */
  const canvas = {x0: -30, y0: -30, x1: pane.w + 30, y1: pane.h + 30}, items = [], missing = new Set();
  return {
    items,
    spots: (ids, area = canvas, past = false) => ids.map(id => ({id, ...spotOf(model, plan, pane, id, past)})).filter(s => within(s, area)),
    titles(spots, more) {
      for (const {id, ...spot} of spots) {
        if (model.title(id)) items.push(issueItem(model, spot, id, {width: pane.touch ? 172 : 230, ...more(id)}));
        else if (model.get(id).place) missing.add(model.get(id).place);   /* 0(안 든 무리)은 남은 것뿐이라 제목이 처음부터 왔다 */
      }
    },
    /* dots 는 이름이 덮으면 안 되는 점, soft 는 되도록 안 덮을 점, max 는 화면에 세울 이름의 수 */
    done: (dots, soft, max) => ({items, dots, soft, max, missing: [...missing]}),
  };
}

ML.wanted = (model, plan, pane, {place, chosen, near = null, day = null, hover} = {}) => {
  place ??= -1;
  chosen ??= -1;
  hover ??= -1;
  const {items, spots, titles, done} = collector(model, plan, pane), {touch, clip} = pane, deg = id => model.get(id).deg;
  if (hover !== -1) return pointed();
  if (chosen !== -1) return picked();
  if (day !== null) return backThen();
  return place !== -1 ? inPlace() : whole();

  function pointed() {
    const {r, ...spot} = spotOf(model, plan, pane, hover);
    titles([{id: hover, ...spot, r: r + 4}], () => ({size: 14, bold: 600, rank: 2, width: 320}));
    return done([], [], 1);
  }

  function picked() {
    const around = near || model.near(chosen).map(id => [id, model.own(chosen).has(id)]), own = new Set(around.filter(q => q[1]).map(q => q[0]));
    const seen = spots([...around.map(q => q[0]), chosen].filter(id => plan.at[id]), clip), kept = ({id}) => id === chosen || model.get(id).open;
    titles(seen.map(s => ({...s, r: s.r + (s.id === chosen ? 5 : 1)})), id => id === chosen ? {size: 14, bold: 700, rank: 2, lead: true}
      : {weight: (own.has(id) ? 1e4 : 0) + (model.get(id).open ? 5e3 : 0) + deg(id)});
    return done(seen.filter(kept), seen.filter(s => !kept(s)), touch ? 9 : 16);
  }

  function backThen() {
    const then = ML.past(model, day), busy = [...then.by].filter(([, n]) => n >= 3).sort((a, b) => b[1] - a[1] || a[0] - b[0]);
    for (const [id, n] of busy.slice(0, touch ? 4 : 6)) items.push(placeItem(model, plan, pane, model.placeOf(id), n, {past: true}));
    return done(spots(then.open, undefined, true), [], 40);
  }

  function inPlace() {
    const p = model.placeOf(place), closer = pane.k / placeScale(model, plan, place, clip.x1 - clip.x0, clip.y1 - clip.y0);
    const finished = spots(p.ids.filter(id => !model.get(id).open), clip), least = leastInPlace(closer, p.left);
    titles(spots(p.open, clip), () => ({bold: 600, rank: 1, lead: true}));
    titles(finished.filter(s => deg(s.id) >= least), () => ({quiet: true}));
    return done(spots(model.open), finished.filter(s => deg(s.id) > 5), p.left + (touch ? 6 : 12));
  }

  function whole() {
    const z = pane.k / plan.whole, lit = spots(model.open), least = leastWhole(z);
    if (z < 6) {
      /* 다 끝난 곳의 이름은 큰 곳부터 몇만. 다가가면 모두 */
      const finished = model.places.filter(p => p.done), some = z > 1.5 ? finished : finished.slice(0, touch ? 7 : 20);
      const named = [...model.places.filter(p => p.left), ...model.loose ? [model.loose] : [], ...some];
      for (const p of named) items.push(placeItem(model, plan, pane, p, p.left, {near: z > CLOSE}));
    }
    if (z <= CLOSE) return done(lit, spots(model.bright.filter(id => deg(id) > 1)), 60);
    titles(lit, () => ({bold: 600, rank: 1}));
    if (least < Infinity) titles(spots([...model.bright, ...model.pale].filter(id => deg(id) >= least)), () => ({quiet: true}));
    return done(lit, [], Math.round((clip.x1 - clip.x0) * (clip.y1 - clip.y0) / (touch ? 16000 : 26000)));
  }
};

/* ── 이름 놓기 ────────────────────────────────────────────────────────
   무거운 것부터 하나씩, 저마다 값이 가장 싼 자리에 놓는다. 곁에 자리가 없으면 떨어져 서고 가는 줄로 잇는다. */
const RINGS = [16, 28, 42, 58, 76, 96, 120];
const WAYS = Array.from({length: 12}, (_, i) => [Math.cos(i * Math.PI / 6), Math.sin(i * Math.PI / 6)]);
const ROOM = 10;             /* 밀려난 이름이 비켜 설 때 단추와 다른 이름에서 두려는 틈. 딱 붙여 옮기면 끄는 대로 몇 px 씩 거듭 밀린다 */
const OVER_DOT = 2.5, MOST_DOTS = 20;   /* 끝난 점 하나를 덮는 값과, 세는 점의 수. 곁의 다른 자리를 다 써 보고도 덮어야 할 때만 덮는다 */
const SHORT = 90;            /* 줄인 이름의 폭 */

/* 남은 곳의 이름은 모두 서야 한다. 덩이 밑과 위의 일곱 자리가 다 막히면 덩이 옆(값 BESIDE — 밑과 위는 점 스물을 덮어도 옆보다 싸고,
   옆은 점 스물을 덮어도 줄인 이름보다 싸다), 그래도 막히면 이름을 줄여 다시 대 보고(값 SHORTER), 떨어진 자리를 가까운 것부터 훑고(값 FARTHER), 끝으로 덩이 가운데에서 가까운 차례로
   촘촘히 넓혀 간다(값 FARTHEST). 다가간 곳의 남은 이슈도 떨어진 자리까지 다 막히면 제목을 줄여 다시 댄다 */
const BESIDE = 52, SHORTER = 110, FARTHER = 170, FARTHEST = 350, SPREAD = [], AROUND = [];
for (let dy = 0; dy <= 84; dy += 12) for (let dx = -120; dx <= 120; dx += 24) if (dy || dx) SPREAD.push([dx, dy, FARTHER + dy + Math.abs(dx) / 2]);
SPREAD.sort((a, b) => a[2] - b[2]);
/* 빈 자리의 폭이 몇 px 뿐일 때가 있어 10×8px 간격으로 본다. 성긴 고리는 그런 자리를 건너뛰었다. 더 촘촘하면 자리를 못 찾는 프레임이 몇 배로 늦다 */
for (let dy = -200; dy <= 200; dy += 8) for (let dx = -200; dx <= 200; dx += 10) {
  const far = Math.hypot(dx, dy);
  if (far <= 200) AROUND.push([dx, dy, FARTHEST + far]);
}
AROUND.sort((a, b) => a[2] - b[2]);

/* 이름을 놓아 볼 자리들 {n: 수, at(i)}. 자리는 [왼쪽 끝, 가운데 높이, 값, 떨어진 자리인가, 줄인 이름인가] 다. w 는 이름의 폭, short 는 줄인 이름의 폭.
   차례가 곧 slot 이라 화면에 따라 바뀌면 안 된다. 수천인 마지막 자리들은 볼 때 셈한다 */
const listed = list => ({n: list.length, at: i => list[i]});
function slotsOf(item, w, short, h, clip) {
  if (item.issue !== -1) {
    const {x, y, r} = item, tries = (w, add, cut) => {
      const near = [[x + r + 5, y, 0], [x - r - 5 - w, y, 1], [x - w / 2, y - r - 3 - h / 2, 2], [x - w / 2, y + r + 3 + h / 2, 2]];
      const far = !item.lead ? [] : RINGS.flatMap(ring => WAYS.map(([ux, uy]) => (
        [x + ux * (r + ring) - (ux < -.3 ? w : ux > .3 ? 0 : w / 2), y + uy * (r + ring), 2 + ring / 8, true])));
      return [...near, ...far].map(([left, middle, cost, apart = false]) => [left, middle, cost + add, apart, cut]);
    };
    return listed([...tries(w, 0, false), ...item.lead ? tries(short, SHORTER, true) : []]);
  }
  const {x0, y0, x1, y1} = item.area, x = (x0 + x1) / 2, over = y0 - 4 - h / 2, under = y1 + 4 + h / 2;
  if (item.over) return listed([[x - w / 2, (y0 + y1) / 2, 0]]);
  if (!item.rim) return listed([[x - w / 2, over, 0], [x - w / 2, under, .1]]);
  /* 곳의 가운데가 화면에 있으면 이름도 화면 안으로 당긴다 */
  const held = (left, w) => clamp(left, clip.x0 + 4, Math.max(clip.x0 + 4, clip.x1 - w - 4));
  const left = (at, w) => x > clip.x0 && x < clip.x1 ? held(at - w / 2, w) : at - w / 2;
  const beside = [[x, under], [x, over], [x + 24, under], [x - 24, under], [x + 24, over], [x - 24, over], [x, under + 12]];
  const sides = w => [.5, .25, .75].flatMap(part => [x1 + 4, x0 - 4 - w].map(at => [at, y0 + (y1 - y0) * part]));
  const fixed = [...beside.map(([at, y], i) => [left(at, w), y, i * .1]), ...sides(w).map(([at, y], i) => [at, y, BESIDE + i * .1]),
    ...beside.map(([at, y], i) => [left(at, short), y, SHORTER + i * .1, false, true]),
    ...sides(short).map(([at, y], i) => [at, y, SHORTER + 10 + i * .1, false, true]),
    ...SPREAD.flatMap(([dx, dy, cost]) => [[left(x + dx, short), under + dy, cost, true, true], [left(x + dx, short), over - dy, cost, true, true]])];
  /* 넓혀 가는 가운데는 덩이의 보이는 쪽 가운데다 */
  const cx = clamp(x, clip.x0, clip.x1), cy = clamp((y0 + y1) / 2, clip.y0, clip.y1), top = clip.y0 + h / 2, bottom = Math.max(top, clip.y1 - h / 2);
  const around = ([dx, dy, cost]) => [held(cx + dx - short / 2, short), clamp(cy + dy, top, bottom), cost, true, true];
  /* 덩이가 안 보이는 곳까지 수천 자리를 훑으면 프레임이 몇 배로 늦어진다 */
  return {n: fixed.length + (item.seen ? AROUND.length : 0), at: i => i < fixed.length ? fixed[i] : around(AROUND[i - fixed.length])};
}

/* 화면의 점을 칸에 담아 두고, 네모(air 만큼 넓힌)에 닿는 점의 수를 most 까지 센다 */
function dotGrid(dots) {
  const CELL = 48, cells = new Map(), key = (i, j) => i * 1e5 + j;
  let widest = 0;
  for (const s of dots) {
    const k = key(Math.floor(s.x / CELL), Math.floor(s.y / CELL)), here = cells.get(k);
    widest = Math.max(widest, s.r);
    if (here) here.push(s); else cells.set(k, [s]);
  }
  return (b, air, most) => {
    const reach = widest + air, i1 = Math.floor((b.x + b.w + reach) / CELL), j1 = Math.floor((b.y + b.h + reach) / CELL);
    let count = 0;
    for (let i = Math.floor((b.x - reach) / CELL); i <= i1; i++) for (let j = Math.floor((b.y - reach) / CELL); j <= j1; j++) {
      for (const s of cells.get(key(i, j)) || []) {
        const dx = Math.max(b.x - s.x, 0, s.x - b.x - b.w), dy = Math.max(b.y - s.y, 0, s.y - b.y - b.h);
        if (dx * dx + dy * dy < (s.r + air) ** 2 && ++count >= most) return count;
      }
    }
    return count;
  };
}

const meets = (a, b, gap) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h && b.y < a.y + a.h;

/* 떨어져 선 이름과 점을 잇는 줄. 점의 가장자리에서 떠난다. 곳의 이름은 덩이의 가운데로 잇되, 덩이에 붙어 섰으면 잇지 않는다 */
function tieOf({x, y, r, area}, b) {
  if (area) {
    if (meets(b, {x: area.x0, y: area.y0 - 16, w: area.x1 - area.x0, h: area.y1 - area.y0 + 32}, 0)) return null;
    [x, y, r] = [(area.x0 + area.x1) / 2, (area.y0 + area.y1) / 2, 0];
  }
  const to = [clamp(x, b.x, b.x + b.w), clamp(y, b.y + 2, b.y + b.h - 2)], d = Math.hypot(to[0] - x, to[1] - y), from = r + 1;
  return d > from + 2 ? [[x + (to[0] - x) / d * from, y + (to[1] - y) / d * from], to] : null;
}

/* 줄 [a, b] 가 네모를 지나나 */
function crosses([a, b], q) {
  let enter = 0, leave = 1;
  for (const [d, from, lo, hi] of [[b[0] - a[0], a[0], q.x, q.x + q.w], [b[1] - a[1], a[1], q.y, q.y + q.h]]) {
    if (Math.abs(d) < 1e-6) {
      if (from < lo || from > hi) return false;
      continue;
    }
    const one = (lo - from) / d, two = (hi - from) / d;
    enter = Math.max(enter, Math.min(one, two));
    leave = Math.min(leave, Math.max(one, two));
  }
  return enter <= leave;
}

const keyOf = q => q.issue !== -1 ? 'i' + q.issue : 'p' + q.place;

ML.place = (want, pane, text, {blocks = [], prev = []} = {}) => {
  const {clip, uz = 1} = pane, stood = new Map(prev.map(b => [keyOf(b), b])), litAt = dotGrid(want.dots), softAt = dotGrid(want.soft);
  const labels = [...want.items].sort((a, b) => b.rank - a.rank || stood.has(keyOf(b)) - stood.has(keyOf(a)) || b.weight - a.weight).map(labelOf);
  /* 덩이가 보이는 남은 곳이 빠지면 그 이름부터 앉히고 다시 놓는다. 먼저 선 이름들에 빈 자리와 줄의 길이 다 막힐 때가 있다.
     앞세우는 이름이 돌 때마다 늘어 곳의 수 안에서 끝난다 */
  let first = [], out, shown;
  for (;;) {
    arrange();
    const lost = labels.filter(l => l.item.seen && !underCard(l.item.area) && !first.includes(l) && !out.some(q => q.place === l.item.place));
    if (!lost.length) break;
    first = [...lost, ...first];
  }
  return out;

  /* 덩이의 보이는 쪽이 글이나 단추 밑에 다 들어갔나. 그런 곳은 앞세워 다시 놓지 않는다 */
  function underCard({x0, y0, x1, y1}) {
    const l = Math.max(x0, clip.x0), t = Math.max(y0, clip.y0), r = Math.min(x1, clip.x1), b = Math.min(y1, clip.y1);
    return blocks.some(q => l >= q.x && t >= q.y && r <= q.x + q.w && b <= q.y + q.h);
  }

  /* first 의 이름을 먼저, 나머지를 급의 차례로 놓아 out 을 채운다. 같은 급에서는 제자리가 그대로 빈 이름부터 앉힌다. 끄는 동안 화면 끝에서
     자리를 잃었거나 새로 들어온 이름이 서 있던 이름을 밀어내지 않는다. 서 있던 이름은 max 를 넘어도 남긴다 — 화면 밖에 서 있던 것이 들어온다고
     보던 이름이 빠지면 안 된다 */
  function arrange() {
    out = [];
    shown = 0;
    first.forEach(seat);
    for (const rank of [2, 1, 0]) {
      const rest = [];
      for (const l of labels) {
        if (l.item.rank !== rank || first.includes(l)) continue;
        /* 곳의 이름은 온전히 곁에 섰을 때만 그대로 앉힌다. 줄였거나 떨어졌던 것은 choose 가 곁으로 되돌린다. 이슈의 제목은 점 곁에 그대로 있다 */
        if (l.still && l.home < 0 && (l.item.issue !== -1 || l.full(l.was)) && l.open(l.was)) put(l, l.was);
        else rest.push(l);
      }
      rest.forEach(seat);
    }
  }

  function seat(l) {
    const i = shown < want.max || l.still && l.open(l.was) ? choose(l) : -1;
    if (i >= 0) put(l, i);
  }

  function put(l, i) {
    const name = l.at(i);
    out.push(name);
    if (touches(name)) shown++;
  }

  function touches(b) {
    return b.x + b.w >= clip.x0 && b.x <= clip.x1 && b.y + b.h >= clip.y0 && b.y <= clip.y1;
  }

  /* 다른 이름과 상관없이 설 수 있는 자리인가 */
  function fits(b, item) {
    if (b.x > pane.w || b.y > pane.h || b.x + b.w < 0 || b.y + b.h < 0) return false;
    const inside = b.x >= clip.x0 && b.y >= clip.y0 && b.x + b.w <= clip.x1 && b.y + b.h <= clip.y1;
    if (!inside && (item.lead || item.seen || touches(b))) return false;   /* 셈이 싼 것부터 거른다 */
    return !blocks.some(q => meets(b, q, 0)) && !litAt(b, item.air, 1);
  }

  /* 먼저 선 이름과 그 줄, 그리고 제 줄이 걸리지 않나 */
  function apart(b, item, far) {
    if (out.some(q => meets(b, q, 4) || q.tie && crosses(q.tie, b))) return false;
    const tie = far && tieOf(item, b);
    return !(tie && out.some(q => crosses(tie, q)));
  }

  /* 이름 하나를 놓을 채비 — 글과 폭, 놓아 볼 자리들, 지난번 자리(was), 밀려나기 전의 자리(home), 그때와 배율이 같은가(still) */
  function labelOf(item) {
    const font = [item.size * uz, item.bold], h = font[0] * 1.35, tail = item.count ? 5 + text.wide(item.count, font) : 0;
    const full = text.fit(item.text, font, item.width * uz), short = item.rim || item.lead ? text.fit(item.text, font, SHORT * uz) : full;
    const wide = text.wide(full, font) + tail, narrow = text.wide(short, font) + tail, slots = slotsOf(item, wide, narrow, h, clip);
    const boxAt = i => {
      const [left, middle, , , cut] = slots.at(i);
      return {x: left - 2, y: middle - h / 2, w: (cut ? narrow : wide) + 4, h};
    };
    const old = stood.get(keyOf(item)), was = old && old.slot < slots.n ? old.slot : -1, home = was >= 0 && old.home < slots.n ? old.home : -1;
    /* 같은 자리를 여러 번 묻는다(가까운 것 고르기, 다시 놓기). 먼저 선 이름과 상관없는 답은 적어 둔다 */
    const fitted = new Map(), open = i => {
      let ok = fitted.get(i);
      if (ok === undefined) fitted.set(i, ok = fits(boxAt(i), item));
      return ok && apart(boxAt(i), item, slots.at(i)[3]);
    };
    const centre = i => {
      const b = boxAt(i);
      return [b.x + b.w / 2, b.y + b.h / 2];
    };
    return {item, count: slots.n, was, home, still: was >= 0 && old.k === pane.k, open,
      roomy(i) {
        const {x, y, w, h} = boxAt(i), wide = {x: x - ROOM, y: y - ROOM, w: w + 2 * ROOM, h: h + 2 * ROOM}, near = q => meets(wide, q, 0);
        return !blocks.some(near) && !out.some(near);
      },
      full: i => !slots.at(i)[3] && !slots.at(i)[4],   /* 줄이지도 떨어지지도 않은 곁자리 */
      least: i => slots.at(i)[2],                     /* 덮는 점을 치기 전의 값. slots 의 차례로 커진다(곳) */
      costOf: i => slots.at(i)[2] + OVER_DOT * softAt(boxAt(i), 0, MOST_DOTS),
      farFrom(i) {
        const [x, y] = centre(was), [ix, iy] = centre(i);
        return Math.hypot(ix - x, iy - y);
      },
      at(i) {
        const b = boxAt(i), [tx, ty, , far, cut] = slots.at(i), label = cut ? short : full, pushed = was >= 0 && i !== was && !open(was);
        return {home: i === home ? -1 : home >= 0 ? home : pushed ? was : -1,
          issue: item.issue, place: item.place, text: label, count: item.count, font, quiet: item.quiet, ...b, tx, ty,
          cx: tx + text.wide(label, font) + 5, tie: far ? tieOf(item, b) : null, slot: i, k: pane.k,
          box: {x0: (b.x - pane.ox) / pane.k, y0: (b.y - pane.oy) / pane.k, x1: (b.x + b.w - pane.ox) / pane.k, y1: (b.y + b.h - pane.oy) / pane.k}};
      }};
  }
};

/* 놓을 자리의 차례, 없으면 -1. 처음 서는 이름은 값이 가장 싼 빈 자리다. 서 있던 이름은 온전히 곁에 섰고 비어 있으면 그대로다.
   줄였거나 떨어져 섰으면 더 싼 온전한 곁자리가 비는 대로 돌아간다(곳의 곁자리는 줄인 이름과 떨어진 자리보다 늘 싸다). 자리를 잃었으면 가까운 것부터다 —
   온전한 곁자리를 먼저 보고, 없으면 아무 빈 자리.
   밀려난 이름은 있던 자리(home)가 다시 비면 돌아간다 — 끌었다가 제자리로 오면 처음 그림이 다시 선다 */
function choose({count, was, home, open, full, roomy, least, costOf, farFrom}) {
  /* sorted 는 값이 자리의 차례로 커지는가다 — 그러면 더 비싼 자리부터는 안 본다. 아니면 값이 싼 셈이라 빈 자리인지 보기 전에 거른다 */
  const lowest = (ok, value, sorted = false) => {
    let best = -1, low = Infinity;
    for (let i = 0; i < count && !(sorted && least(i) >= low); i++) {
      if (!sorted && value(i) >= low || !ok(i) || !open(i)) continue;
      const v = value(i);
      if (v >= low) continue;
      low = v;
      best = i;
    }
    return best;
  };
  if (was < 0) return lowest(() => true, costOf, true);
  if (home >= 0 && (full(home) || !full(was)) && open(home)) return home;
  const stays = open(was);
  if (stays) {
    if (full(was)) return was;
    const cost = costOf(was), back = lowest(i => full(i) && costOf(i) < cost, costOf);
    return back < 0 ? was : back;
  }
  const near = lowest(full, farFrom);
  if (near >= 0) return near;
  const clear = lowest(roomy, farFrom);
  return clear >= 0 ? clear : lowest(() => true, farFrom);
}

/* ── 되감기 ───────────────────────────────────────────────────────── */
/* 주소에서 온 날은 무엇이든 올 수 있다. 수가 아니면 첫날이고, 벗어나면 첫날이나 지금이다 */
const dayIn = (model, day) => clamp(Number(day) || 0, 0, model.now);
ML.dayEnd = (model, time) => Math.min(model.now, Math.floor(dayIn(model, time)) + 1);
/* 곡선의 칸 규칙(curveOf) 그대로라, 그날 끝에 선 줄을 다시 읽어도 같은 날이다 */
ML.dayAt = (model, time) => Math.max(0, Math.ceil(dayIn(model, time)) - 1);
/* 「그날 있었나」는 여기 하나다 — 그날이 끝나기 전에 났으면 있다. 그리기, 누르기, 고르기, 이름, 수가 모두 이것을 따른다 */
const bornBy = (q, end) => q.born <= end;
ML.there = (model, id, time) => bornBy(model.get(id), ML.dayEnd(model, time));

ML.past = (model, asked) => {
  const day = ML.dayEnd(model, asked), over = q => bornBy(q, day) && q.done !== null && q.done <= day, open = [], yet = [], by = new Map();
  for (const q of model.small) {
    if (!bornBy(q, day)) yet.push(q.id);
    else if (!over(q)) {
      open.push(q.id);
      if (q.place > 0) by.set(q.place, (by.get(q.place) || 0) + 1);
    }
  }
  let top = null;
  for (const [place, n] of by) if (!top || n > top.n || n === top.n && place < top.place) top = {place, n};
  return {open, done: model.ended.filter(over).map(q => q.id), yet, by, top};
};

ML.doneBetween = (model, from, to) => {
  const after = ML.dayEnd(model, from), until = ML.dayEnd(model, to);
  return model.ended.filter(q => q.done > after && q.done <= until).map(q => q.id);
};

ML.dayName = (model, day) => {
  const d = new Date(Date.parse(model.day0) + Math.floor(dayIn(model, day)) * DAY_MS);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일`;
};
})();
