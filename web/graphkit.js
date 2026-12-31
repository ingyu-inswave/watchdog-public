/* graphkit — 이슈 그림 화면들이 함께 쓰는 바탕(이슈 #20806). 전역 하나 `GK`, 라이브러리 없음, `web/feel.js`(`esqFeel`) 뒤에 싣는다.
   첫 손님은 「이슈 둘레」이고 「최근 2주」·「전체 지도」가 같은 파일을 쓴다. 한 화면에만 맞는 것은 넣지 않는다.

예 — 점 몇 개를 그리고, 누르면 카드를 연다
  GK.href = n => base + '/issues/' + n;                          // 쪽이 정한다(주소 앞에 접두가 붙는 관제소가 있다)
  const G = GK.G; G.put(answer);                                 // answer = around.json 의 답. 몇 번이고 넣는다
  const F = GK.frame(root, {label:'#20663 둘레 그림', find:q => 물어본다(q), onFind:n => pick(n)});
  const S = GK.Stage(F.host, {
    bounds:{x0:-400, y0:-300, x1:400, y1:300},
    draw(ctx, v){ … },                                           // 넓은 바탕. 함수* 로 쓰고 yield 하면 조각내 그린다
    over(ctx, v){ if (me < 0) return false; GK.ring(ctx, v, at[me], 12); },
    hit:(x, y, tol) => 가장_가까운_번호_또는_-1,
    onTap:k => k < 0 ? GK.card.close() : pick(k),
    onRest:c => GK.state.set({c})});
  F.whole(S);
  function pick(k){ me = k; S.repaintOver(); GK.card(k, {stage:S, at:at[k], onPick:pick, onClose(){ me = -1; S.repaintOver(); }}); }
  const s0 = GK.state.get(); if (s0.c) S.jump(s0.c);

k 는 어디서나 이슈 번호다. 없음은 -1 이다.

자료 — GK.G
  G.put(answer)       answer.nodes 를 번호로 쌓는다. 같은 번호면 나중 것이 이긴다. 다른 열쇠(anc·kids·from…)는 화면이 읽는다
  G.words             {open, doing, hold, done} 상태 낱말. 쪽이 바꿔 넣을 수 있다. 기본값은 관제소의 말(tracker.STATE_LABEL)
  읽기(번호를 받는다) has · title · state('open'|'doing'|'hold'|'done') · born, done(ms, 안 끝났으면 null) · deg(이웃 수) · hub(큰 창인가) · end(마감 낱말)
                      up([번호, 제목]|null) · all, left, kids, items(이어 생긴 이슈 모두, 그 가운데 안 끝난 것, 바로 이어진 것, 달린 이슈의 수)
                      word(상태 낱말) · icon(상태 아이콘 요소) · span('3시간' — 난 때부터 끝난 때나 지금까지)
  읽기(ms 를 받는다)  when('12-24 14:20') · ago('3일 전') · len(길이 → '3시간') · now(지금, 값)
  끝난 것은 done 하나다. doing 은 찬 점, open·hold 는 빈 점이다. put 안 한 번호를 읽으면 오류가 난다 — 먼저 has 로 묻는다.

무대 — GK.Stage(host, opt) -> S
  opt  bounds{x0,y0,x1,y1} · min(없으면 전체 맞춤의 0.8배) max(6) · pad(전체 맞춤 여백 24) · draw(ctx,v) · over(ctx,v) · hit(wx,wy,tol,tolY)->k|-1
       onTap(k,p) onHover(k,p) onHold(k,p) onCamera(cam) onRest([x,y,k]) — p = {x,y,wx,wy,touch}, 빈 바닥은 k=-1(onHold 는 점에서만)
       onRest 와 over 는 GK.Stage 가 돌아오기 전에도 올 수 있다(지으며 첫 장을 그린다) — 받는 쪽은 S 나 제 자료가 아직 없는 때를 거른다
       점 위에 있던 포인터가 그림을 벗어나면 onHover(-1, null) 이다
       wheel 'zoom'|'pan' · axis 'both'|'x'|'y' 끌 수 있는 축 · zoomAxis 'both'|'x'|'y' 배율이 먹는 축(나머지 축은 세계 1 = 1px)
       clamp 'center'(가운데가 그림 안) | 'edge'(가장자리를 못 지나간다, 긴 목록·시간축) · margin(px) · ground(색 이름, 기본 bg)
  draw 를 안 주면 바탕 판(앞, 뒤, 밑그림)을 만들지 않는다 — 화면은 over 만으로 그린다. 바탕색은 자리의 CSS(--bg)라 ground 도 안 쓰고,
       S.measure() 는 0 이다.
  draw 는 화면보다 넓은 바탕에 그린다. v = {k,kx,ky,ox,oy,w,h,clip(카드에 안 가린 화면, px),box,moving,under,dpr,T,sx(x),sy(y)},
       화면 자리 = 세계*kx+ox, 단위 CSS px, T 는 GK.theme(). v.box 가 그려야 할 세계 범위다. v.under 면 맨 밑에 까는 작은 전체 그림을 그리는 중이다.
       선 250개나 점 500개쯤마다 yield 하면 움직이는 동안 조각내 그린다(한 장이 다 되면 바꿔 끼운다).
  over 는 화면 크기의 얇은 판. 움직이는 매 프레임 다시 그리니 가벼운 것만. 안 주면 판이 없다.
       그릴 것이 없으면 false(판을 치운다), 스스로 움직이는 동안은 true(다음 프레임에 또 부른다)를 돌려준다.
  S.repaint() 그림이 바뀜 · S.repaintOver() 고름만 바뀜 · S.setBounds(b) · S.jump([x,y,k]|{x,y,k}, 울타리 없이) 바로
  S.fly({x,y,k},ms) 가려지지 않은 곳의 가운데로 · S.reveal([x,y],여백,ms) 가려졌을 때만 조금 · S.fit(bounds,pad,ms)
  S.opt.min 가장 먼 배율은 나중에 바꿔도 된다(다음에 옮길 때부터 먹는다)
  S.zoomBy(배,px,py) · S.panBy(dx,dy) · S.insets{l,t,r,b} · S.setInsets(o) · S.cam{x,y,k} · S.w S.h · S.fitK 전체 맞춤 배율
  S.toWorld(px,py) · S.toScreen(wx,wy) · S.view() 지금 카메라의 v · S.isMoving() · S.stats · S.destroy()
  S.measure() 전체 한 장을 따로 그려 잰다 -> {js, all(래스터까지), units(조각 수), px} — 시간은 ms
  무대에 크기가 생기기 전(폰에서 가려진 무대는 0×0)에는 S.w·S.h 가 undefined 다. 그때의 S.fly(S.fit 도)는 버려지고 S.jump 는 기억했다가 크기가 생기면 옮긴다
  손짓: 끌기·튕기기·두 손가락·두 번 두드리기·휠·Ctrl+휠·트랙패드 벌리기. 왼쪽 가장자리에서 시작한 누름(ev.wdStageEdge)은
        두드리기와 길게 누르기만 받고 끌지 않는다 — 거기서 옆으로 끄는 것은 껍데기의 뒤로다.
  누름 하나는 한 가지 일만 한다: 그림을 누른 손가락 밑에 그 누름이 세운 단추나 카드는 그 누름으로 눌리지 않는다. 화면이 따로 막지 않는다.
  두 손가락이 관제소 글자 크기를 안 바꾸는 것은 `web/view.js` 의 `OWN` 이 `.gk-stage` 를 빼 두어서다.

그리는 손
  GK.lines(ctx,v,[[a,b],…],pos,{color,width,ok}) 선 — 색 T.line, 굵기 1px 가 기본. ok([a,b]) 가 거짓이면 안 긋는다
  GK.dots(ctx,v,ks,pos,{r,t|fill,line,lineWidth}) 점 — r(k) 는 반지름(화면 px, 0 이하면 안 찍는다). 색은 t(k) 0~1 의 GK.ramp 나 fill(k) 가 준 색,
       line 은 테두리 색(T.rim), lineWidth 는 테두리 굵기(1, 0 이면 없음)
       둘은 function* 라 draw 안에서 `yield*` 로 부른다. 부른 한 번 안에서 선 250개, 점 500개마다 yield 한다. pos 는 아래 「자리 찾기」의 자리표이고
       자리 없는 번호와 v.box 밖은 건너뛴다. 투명도(ctx.globalAlpha)는 부르는 쪽이 건다. 따로 만든 캔버스에도 그린다 — ctx 에 v.dpr 배율을 걸고 v 를 준다
  GK.live(ctx,px,py,r,진행중인가,{halo,width}) 안 끝난 점(화면 px) · GK.ring(ctx,v,[x,y],r,{color,width}) 둘레 테(세계 자리)
  GK.glyph(ctx,이름,px,py,크기,색) 아이콘 한 개를 가운데에. 글꼴이 아직이면 안 그리고 false · GK.font(크기,굵기) ctx.font 에 넣을 글
  GK.uz() 보기 설정의 글자 크기 배율. 캔버스의 글자 크기와 줄 높이에는 부르는 쪽이 곱한다(font·glyph 는 곱하지 않는다)
  GK.ease(0~1) 옮길 때의 곡선. 옮기는 시간은 esqFeel.K.gkMove 다

자리 찾기 — pos 는 번호로 읽는 자리표다(pos[번호] = [x, y], 세계 자리. 빈 데가 있는 배열도 된다). ks 는 볼 번호들이고 안 주면 pos 의 모두다. 자리 없는 번호는 건너뛴다
  GK.bounds(pos,ks) -> {x0,y0,x1,y1} 점을 모두 담는 네모. 점이 없으면 0~1
  GK.index(pos,ks) -> {nearest(x,y,reach,ok), within({x0,y0,x1,y1})} 한 번 지어 두고 누를 때마다 묻는다. 자리가 바뀌면 다시 짓는다
    nearest 는 reach 안(끝 포함)에서 가장 가까운 번호, 없으면 -1. 한 자리에 겹친 점은 ks 에서 나중 것이다. ok(번호) 가 거짓이면 그 점은 없는 셈이다
    within 은 네모 안(가장자리 포함)의 번호들. 차례는 정해져 있지 않다
  GK.step(k,'left'|'right'|'up'|'down',pos,ks) -> 화살표 쪽에 놓인 다음 번호, 없으면 -1. 그쪽으로 곧게 놓인 점이 비스듬한 가까운 점보다 먼저다. 한 자리에 겹친 점은 하나에만 닿으니 화면이 점을 겹치지 않게 놓는다

색 — GK.theme() -> 풀린 색 {live,liveInk,done,dark,bg,surface,surface2,text,muted,border,controlBorder,accent,accentInk,ok,okBg,warn,warnBg,danger,dangerBg,bar,markBg,selBg,rim,line,strong}
  관제소 토큰을 읽는다. 이 바탕만의 색은 graphkit.css 의 --gk-live(안 끝난 점과 줄)·--gk-live-ink(그 글자)·--gk-done 셋이다. rim 은 점 테두리, line 은 비치는 선, strong 은 그 위에 긋는 진한 선이다
  GK.ramp(0~1) 끝난 점의 색 — 1 에 가까울수록 밝다(이웃이 많다)
  GK.onTheme(fn(T)) 색·글자 크기·글꼴이 바뀌면 부른다(되돌림은 떼는 함수). 무대는 스스로 다시 그리니 화면은 글자 폭과 배치만 다시 잰다
                    글꼴 파일이 늦게 실린 때는 안 부른다(무대가 다시 그리기만 한다)

틀 — GK.frame(root, {label, find, onFind}) -> {main, host, cap, tools, say, hint, below, find, whole}
  root 는 폭과 높이가 있는 빈 요소다. 쪽마다 하나만 세운다
  host 무대 자리(초점을 받는다) · cap 그림 위 글 자리(화면이 채운다) · hint(켬) 그 글을 보이거나 걷는다(그림에 손대면 걷힌다, [data-off])
  below(글상자, 카드 없이) 그 글이 오른쪽 위의 단추 줄에 닿으면 줄 밑으로 내려 세우고([data-low]) 내려선 높이(px)를 준다. 안 닿거나 폰이면 제자리이고 0 이다.
        글이나 단추나 크기가 바뀌면 다시 부른다. 둘째 값이 참이면 카드가 서 있어도 없을 때의 줄로 잰다 — 그림을 세우는 셈에 쓴다
  tools 떠 있는 줄 하나 — 화면이 `gk-tool` 단추를 넣는다. 데스크톱은 오른쪽 위, 폰은 아래 · say(글) 화면 낭독기에 읽힌다
  whole(S,할 일) 다가가면 tools 맨 앞에 서는 「전체 보기」(.gk-whole). 할 일을 안 주면 S.fit()
  find() 찾기 칸을 연다. o.find(글) -> Promise<[[번호,제목,상태],…]>, 고르면 칸을 닫고 그 기록 칸까지 걷은 뒤 o.onFind(번호)

카드 — GK.card(k,{stage,at,far,k,rows:[[이름,값|Node]…],links:[{label,href|onclick}…],onPick,onClose,stay}) · GK.card.close() · GK.card.k(열린 번호, 없으면 -1)
  at 을 주면 가려진 점을 보이는 곳으로 옮긴다. far 면 가운데로 난다(배율 k). onPick(번호) 을 주면 「어디서 나왔나」를 눌러 그 이슈로 옮긴다
  「이슈 열기」는 GK.href(번호) · stay 는 아래 「화면의 층」과 같다. 떠 있는 카드를 다시 불러도 처음 준 것이 남는다

화면의 층 — GK.layer({onClose, stay, el, level}) -> {open(), close(), isOpen()}. 카드 밑에 뜨는 화면의 것(벌린 하루, 편 목록)을 카드와 한 더미에 얹는다
  const day = GK.layer({stay: true, onClose(){ GK.state.set({d: null}); fold(); }});        // 한 번 만들어 둔다
  function openDay(d){ day.open(); GK.state.set({d}); unfold(d); }                         // 다른 날로 갈아도 이대로다. 이미 열렸으면 기록 칸은 안 는다
  const s0 = GK.state.get(); if (s0.d) openDay(s0.d); if (s0.i) pick(+s0.i);               // 주소대로 되살린다
  그리기와 값은 화면 몫이다. onClose 는 무엇으로 닫혔든(뒤로, Esc, GK.leave, close()) 한 번 불리고, 거기서 제 값을 주소에서 지운다
  level(0~9) 은 층끼리의 차례다. 큰 것이 늘 위에 놓인다 — 큰 층이 떠 있을 때 작은 층을 열면 그 밑에 들어간다. 안 주면 0이고, 같으면 나중에 연 것이 위다
  close() 는 위에 뜬 카드와 찾기 칸부터 닫는다. 카드가 떠 있을 때 열어도 층은 카드 밑에 놓인다(카드는 그대로다)
  el 은 층의 요소(목록)다. 닫힐 때 초점이 그 안에 있었으면 연 자리로 돌려준다. el 이 없는 층은 초점을 안 옮긴다(가진 적이 없다)
  stay 를 켜면 폰에서 링크를 눌러 떠나도 닫지 않는다 — 돌아왔을 때 주소대로 다시 여는 화면이 켠다(카드와 층에 함께). 안 켜면 떠나는 누름이
       층을 닫고 주소의 값도 지워, 돌아온 화면에 고른 것이 없다
  되살리기는 쪽이 실리는 동안(pageshow 전에) 한다. 그래야 새로 고침 전에 쌓인 기록 칸을 물려받는다. 늦으면 바탕이 그 칸을 걷고 다시 쌓는다
  주소대로 연 쪽은 첫 누름 뒤에 기록 칸을 쌓는다. 그전의 뒤로는 화면을 나간다 — 누름 없이 쌓은 칸은 브라우저가 어차피 건너뛰고, 안드로이드에서는
       관제소까지 떠난다(web/backlayer.js)

주소 — `#c=x,y,배율&t=…&o=…`. 이슈 번호는 길(path)에 있고 여기서 안 다룬다
  GK.state.get() -> {c?:[x,y,k], …글} · set({…}) 지금 칸의 # 부분만 고친다(null 은 지움). history.state 와 길, ? 뒤는 그대로 둔다
  GK.state.push(주소, {…}, 표지) 새 칸을 쌓는다. # 부분은 준 것만으로 새로 짓고, 표지는 history.state 가 된다(`bk` 열쇠는 쓰지 않는다)
  GK.state.replace(주소, {…}, 표지) 쌓지 않고 지금 칸을 그 주소로 고쳐 적는다. history.state 의 남의 열쇠는 둔다
  GK.state.on(fn(값)) 뒤로·앞으로 가거나 사람이 주소를 고쳤을 때. 내려앉은 주소가 마지막으로 안 주소와 같거나
                     내려앉은 칸이 뜬 것의 칸(`bk`)이면 부르지 않는다

뒤로와 Esc
  화면의 층, 카드, 찾기 칸은 한 더미다(밑에서 위로 이 차례). Esc 한 번에 맨 위 것 하나만 닫힌다. 폰에서는 `wdBack.panel` 로 기록 칸을 하나씩 쌓아 뒤로 한 번에 하나만 닫힌다.
  그래서 스스로 기록을 다루는 화면은 셋을 지킨다.
  1. 칸을 쌓거나 history.back() 하기 전에 GK.leave(fn) 으로 감싼다 — 뜬 것을 닫고 그 칸을 걷은 뒤 fn 을 부른다. 안 그러면 카드의 칸이 이력 가운데 남아
     다음 뒤로가 헛돈다. 화면의 층도 함께 닫힌다. 뜬 것이 없으면 fn 은 바로 돈다. 카드를 이어 보이려면 fn 안에서 쌓은 뒤 GK.card 를 다시 부른다
  2. 쌓을 때는 history.pushState 대신 GK.state.push 를 쓴다 — 바탕이 지금 주소를 알아야 뒤로를 가려낸다
  3. 카드나 층이 떠 있는 동안 set 으로 적은 값과 replace 로 바꾼 주소는 그 뜬 것의 칸에 적힌다. 닫히면 바탕이 밑의 칸에 옮겨 적고(replace 의 표지는 안
     옮긴다) on 은 부르지 않는다. 사람이 다른 주소로 가서 닫힌 것이면 옮기지 않고, onClose 의 set 도 버리고, 그 주소로 on 을 부른다
     Navigation API 없는 브라우저에서 층을 연 채 새로 고치면, 뒤로 두 번 뒤에 층 밑에서 한 replace 가 사라지고 손으로 친 `#` 은 버려진다
  화면 키(화살표·0·[ ] 등)는 화면 몫이다. 이 파일은 Esc 만 받는다.

그 밖 — GK.phone() · GK.side() 카드가 옆에 서나(데스크톱과 눕힌 폰) · GK.reduced() · GK.el(태그,속성,…자식) · GK.icon(이름)

아직 안 옮긴 것 — labels·inLabels·regions·keys 와 전체 제목 찾기는 이슈 #20806 의 시안 sian/kit/graphkit.js 에 있다. 처음 쓰는 판이
함께 옮긴다. */
(() => {
'use strict';
const W = window, D = document, ROOT = D.documentElement, GK = W.GK = {}, FEEL = W.esqFeel, K = FEEL.K;
const clamp = (v, lo, hi) => v < lo ? lo : v > hi ? hi : v;
const isOff = v => v == null || v === false;

/* 폰 판정과 같은 질의를 따로 드는 것은 바뀌는 때를 들으려는 것이다 */
const phoneQuery = matchMedia('(max-width:1179px) and (pointer:coarse)');
const lyingQuery = matchMedia('(max-height:500px) and (orientation:landscape)');   /* 눕힌 폰 — 카드가 오른쪽에 선다 */
GK.phone = () => FEEL.phone();
GK.side = () => !GK.phone() || lyingQuery.matches;
GK.reduced = () => FEEL.still();
GK.href = n => /*app*/'/issues/' + n;

/* cubic-bezier(0.2,0,0,1) — CSS `--ease-std` 와 같은 곡선. 양 끝은 셈하지 않고 0과 1을 낸다 — 이분법의 답은 1에 조금 못 미쳐
   「1보다 작으면 아직 움직인다」를 보는 쪽이 영영 안 멎는다 */
GK.ease = x => {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const bezier = (t, p, q) => 3 * (1 - t) * (1 - t) * t * p + 3 * (1 - t) * t * t * q + t * t * t;
  let lo = 0, hi = 1, t = x;
  for (let i = 0; i < 18; i++) {
    t = (lo + hi) / 2;
    if (bezier(t, .2, 0) < x) lo = t; else hi = t;
  }
  return bezier(t, 0, 1);
};

/* ── 자료 ─────────────────────────────────────────────────────────── */
const nodes = new Map();
const node = k => nodes.get(+k);
const ms = iso => iso ? new Date(iso).getTime() : null;
const two = v => String(v).padStart(2, '0');
/* 이름을 `icon('…')` 꼴로 적어야 `icon_scan.py` 가 줍는다 */
const icon = GK.icon = name => el('span', {class: 'msr', 'aria-hidden': 'true'}, name);
const STATE_ICON = {open: () => icon('circle'), doing: () => icon('play_circle'), hold: () => icon('pause_circle'), done: () => icon('check_circle')};

const G = GK.G = {
  words: {open: '열림', doing: '진행', hold: '보류', done: '완료'},
  put(answer) {
    for (const n of answer.nodes || []) nodes.set(+n.id, {...n, born: ms(n.b), done: ms(n.d)});
    return G;
  },
  has: k => nodes.has(+k),
  title: k => node(k).t,
  state: k => node(k).s,
  born: k => node(k).born,
  done: k => node(k).done,
  deg: k => node(k).n,
  hub: k => !!node(k).hub,
  end: k => node(k).end || '',
  up: k => node(k).up || null,
  all: k => node(k).all || 0,
  left: k => node(k).left || 0,
  kids: k => node(k).kids || 0,
  items: k => node(k).items || 0,
  word: k => G.words[node(k).s] || node(k).s,
  icon: k => (STATE_ICON[node(k).s] || STATE_ICON.open)(),
  get now() { return Date.now(); },
  when(t) {
    if (t == null) return '';
    const d = new Date(t);
    return `${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`;
  },
  len(t) {
    const minutes = Math.max(0, t) / 6e4;
    if (minutes < 60) return `${Math.max(1, Math.round(minutes))}분`;
    if (minutes < 1440) return `${Math.round(minutes / 60)}시간`;
    return `${Math.round(minutes / 1440)}일`;
  },
  ago: t => G.now - t < 6e4 ? '방금' : G.len(G.now - t) + ' 전',
  span: k => G.len((G.done(k) ?? G.now) - G.born(k)),
};

/* ── 자리 찾기 — pos 는 번호로 읽는 자리표(pos[번호] = [x, y]) ───────── */
const placed = (pos, ks) => [...(ks || Object.keys(pos).map(Number))].filter(k => pos[k]);
GK.bounds = (pos, ks) => {
  const b = {x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity};
  for (const k of placed(pos, ks)) {
    const [x, y] = pos[k];
    b.x0 = Math.min(b.x0, x);
    b.x1 = Math.max(b.x1, x);
    b.y0 = Math.min(b.y0, y);
    b.y1 = Math.max(b.y1, y);
  }
  return b.x0 > b.x1 ? {x0: 0, y0: 0, x1: 1, y1: 1} : b;
};
/* 그림을 바둑판(긴 쪽 128칸)으로 나눠 점을 담아 둔다 — 물을 때는 닿는 칸만 본다 */
GK.index = (pos, ks) => {
  const all = placed(pos, ks), b = GK.bounds(pos, all), size = Math.max((b.x1 - b.x0) / 128, (b.y1 - b.y0) / 128, 1e-6);
  const cols = Math.floor((b.x1 - b.x0) / size) + 1, rows = Math.floor((b.y1 - b.y0) / size) + 1;
  const col = x => clamp(Math.floor((x - b.x0) / size), 0, cols - 1), row = y => clamp(Math.floor((y - b.y0) / size), 0, rows - 1);
  const cells = new Map();
  for (const k of all) {
    const cell = row(pos[k][1]) * cols + col(pos[k][0]);
    if (cells.has(cell)) cells.get(cell).push(k); else cells.set(cell, [k]);
  }
  const visit = (x0, y0, x1, y1, fn) => {
    if (x1 < b.x0 || x0 > b.x1 || y1 < b.y0 || y0 > b.y1) return;
    const lastRow = row(y1), lastCol = col(x1);
    for (let r = row(y0); r <= lastRow; r++) {
      for (let c = col(x0); c <= lastCol; c++) (cells.get(r * cols + c) || []).forEach(fn);
    }
  };
  return {
    nearest(x, y, reach, ok) {
      let best = -1, least = reach * reach;
      visit(x - reach, y - reach, x + reach, y + reach, k => {
        const [px, py] = pos[k], d = (px - x) ** 2 + (py - y) ** 2;
        if (d > least || (ok && !ok(k))) return;
        least = d;
        best = k;
      });
      return best;
    },
    within(box) {
      const found = [];
      visit(box.x0, box.y0, box.x1, box.y1, k => {
        const [x, y] = pos[k];
        if (x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1) found.push(k);
      });
      return found;
    },
  };
};
const WAY = {left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1]};
GK.step = (k, way, pos, ks) => {
  const from = pos[k], [dx, dy] = WAY[way];
  if (!from) return -1;
  let best = -1, least = Infinity;
  for (const q of placed(pos, ks)) {
    if (q === k) continue;
    const ax = pos[q][0] - from[0], ay = pos[q][1] - from[1];
    const along = ax * dx + ay * dy, aside = Math.abs(ax * dy) + Math.abs(ay * dx);
    if (along <= 1e-6 || aside > along * 1.2) continue;   /* 그쪽 부채꼴 밖이다 */
    const cost = along + aside * 2;                       /* 곧게 놓인 점이 비스듬한 가까운 점보다 먼저다 */
    if (cost >= least) continue;
    least = cost;
    best = q;
  }
  return best;
};

/* ── 색과 글자 크기 ───────────────────────────────────────────────── */
const TOKENS = ['bg', 'surface', 'surface-2', 'text', 'muted', 'border', 'control-border', 'accent', 'accent-ink', 'ok', 'ok-bg', 'warn', 'warn-bg',
  'danger', 'danger-bg', 'bar', 'mark-bg', 'sel-bg', 'gk-live', 'gk-live-ink', 'gk-done'];
const RAMP = {
  light: [[0, '#1b3f5e'], [.18, '#2f6d9c'], [.42, '#5b97be'], [.7, '#abcadd'], [1, '#ffffff']],
  dark: [[0, '#4a7da6'], [.18, '#5b98c8'], [.42, '#86b9e0'], [.7, '#bfdcf2'], [1, '#ffffff']],
};
const RIM = {light: '#12283b', dark: '#0a0d11'};
/* 선의 색 — 비치게 두어 겹친 곳이 짙어진다. 테마의 강조색과는 따로다(끝난 점의 파랑 계열) */
const LINE = {light: 'rgba(38,112,168,.17)', dark: 'rgba(104,170,222,.17)'};
const STRONG = {light: 'rgba(16,38,58,.72)', dark: 'rgba(206,228,246,.62)'};
const themeFns = new Set(), stages = new Set();
let look = null, probe = null;   /* look = {T, ramp, uz, family, sign} — 뿌리 속성이 바뀌면 버린다 */

/* 색 글 → [r,g,b] 또는 [r,g,b,a]. 못 읽으면 null */
function parseColor(text) {
  let m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(text);
  if (m) {
    const hex = m[1].length === 3 ? m[1].replace(/./g, '$&$&') : m[1];
    return [0, 2, 4].map(i => parseInt(hex.slice(i, i + 2), 16));
  }
  m = /^rgba?\(([^)]+)\)$/i.exec(text);
  if (m) return m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
  m = /^color\(srgb ([^)]+)\)$/i.exec(text);
  if (!m) return null;
  return m[1].split(/[\s/]+/).filter(Boolean).map((v, i) => i < 3 ? Math.round(v * 255) : +v);
}
const colorText = c => c.length > 3 && c[3] < 1 ? `rgba(${c.join(',')})` : `rgb(${c.slice(0, 3).join(',')})`;

/* 토큰 하나를 캔버스가 읽는 색으로. `color-mix()` 처럼 셈이 든 값은 요소의 computed `color` 로 푼다 */
function plainColor(styles, name) {
  const raw = styles.getPropertyValue('--' + name).trim();
  if (!raw || parseColor(raw)) return raw;
  if (!probe) {
    probe = el('span', {hidden: true, 'aria-hidden': 'true'});
    D.body.append(probe);
  }
  probe.style.color = `var(--${name})`;
  const solved = parseColor(getComputedStyle(probe).color);
  return solved ? colorText(solved) : raw;
}

const lightness = c => {
  const [r, g, b] = c.map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
  return .2126 * r + .7152 * g + .0722 * b;
};
const contrast = (a, b) => {
  const [hi, lo] = [lightness(a), lightness(b)].sort((x, y) => y - x);
  return (hi + .05) / (lo + .05);
};
/* 바탕이 어중간하게 밝은 테마(term-cool)에서는 가장 어두운 점이 묻힌다 — 3:1 이 될 때까지 희게 올린다. 밝은 테마의 밝은 끝은 테두리가 가른다 */
function readable(c, ground) {
  let out = c;
  for (let i = 1; i <= 20 && contrast(out, ground) < 3; i++) out = c.map(v => Math.round(v + (255 - v) * i / 20));
  return out;
}
/* 0~1 을 65칸으로 미리 풀어 둔다 — 점마다 색을 섞지 않게 */
function rampTable(dark, ground) {
  const stops = RAMP[dark ? 'dark' : 'light'].map(([t, hex]) => [t, dark ? readable(parseColor(hex), ground) : parseColor(hex)]);
  return Array.from({length: 65}, (_, i) => {
    const t = i / 64;
    let j = 0;
    while (j < stops.length - 2 && t > stops[j + 1][0]) j++;
    const [from, a] = stops[j], [to, b] = stops[j + 1], f = (t - from) / (to - from);
    return colorText(a.map((v, q) => Math.round(v + (b[q] - v) * f)));
  });
}
function readLook() {
  const styles = getComputedStyle(ROOT), T = {};
  for (const name of TOKENS) T[name.replace(/^gk-/, '').replace(/-(\w)/g, (_, c) => c.toUpperCase())] = plainColor(styles, name);
  const ground = parseColor(T.bg) || [255, 255, 255];
  T.dark = ground[1] < 128;
  const scheme = T.dark ? 'dark' : 'light';
  T.rim = RIM[scheme];
  T.line = LINE[scheme];
  T.strong = STRONG[scheme];
  const uz = parseFloat(styles.getPropertyValue('--uz')) || 1, family = getComputedStyle(D.body).fontFamily;
  return {T, uz, family, ramp: rampTable(T.dark, ground), sign: JSON.stringify([T, uz, family])};
}
const looks = () => look || (look = readLook());
GK.theme = () => looks().T;
GK.uz = () => looks().uz;
GK.font = (px, weight = 400) => `${weight} ${px}px ${looks().family}`;
GK.ramp = t => looks().ramp[Math.round(clamp(t || 0, 0, 1) * 64)];
GK.onTheme = fn => { themeFns.add(fn); return () => themeFns.delete(fn); };
/* 뿌리 class 는 색과 무관하게도 자주 바뀐다(`bk-open`·`vz-pinch`) — 읽은 값이 그대로면 다시 그리지 않는다 */
function relook() {
  const was = looks().sign;
  look = readLook();
  if (look.sign === was) return;
  for (const fn of themeFns) fn(look.T);
  for (const s of stages) s.repaint();
}
new MutationObserver(relook).observe(ROOT, {attributes: true, attributeFilter: ['data-scheme', 'data-theme', 'style', 'class']});

/* ── 그리는 손 ────────────────────────────────────────────────────── */
const circle = (ctx, x, y, r) => { ctx.beginPath(); ctx.arc(x, y, r, 0, 7); };
const LINE_BATCH = 250, DOT_BATCH = 500;
/* 선은 하나씩 긋는다 — 한 경로로 묶으면 겹친 곳이 안 짙어지고 래스터도 느리다 */
GK.lines = function* (ctx, v, pairs, pos, o = {}) {
  const {kx, ky, ox, oy, box} = v;
  ctx.strokeStyle = o.color || v.T.line;
  ctx.lineWidth = o.width || 1;
  let drawn = 0;
  for (const pair of pairs) {
    const a = pos[pair[0]], b = pos[pair[1]];
    if (!a || !b || (o.ok && !o.ok(pair))) continue;
    /* 두 끝이 같은 바깥쪽이면 그림에 안 닿는다 */
    if ((a[0] < box.x0 && b[0] < box.x0) || (a[0] > box.x1 && b[0] > box.x1) || (a[1] < box.y0 && b[1] < box.y0) || (a[1] > box.y1 && b[1] > box.y1)) continue;
    ctx.beginPath();
    ctx.moveTo(a[0] * kx + ox, a[1] * ky + oy);
    ctx.lineTo(b[0] * kx + ox, b[1] * ky + oy);
    ctx.stroke();
    if (++drawn % LINE_BATCH === 0) yield;
  }
};

/* 점은 한 장에 미리 그려 둔 것을 찍는다. 장은 하나뿐이고 다 차면 비우고 다시 채운다 — 확대를 거듭해도 늘지 않는다 */
const SHEET = 1024;
const STAMP_MAX = 40;   /* 반지름이 기기 px 로 이보다 큰 점은 드물고 장을 많이 먹으니 바로 그린다 */
const sheet = {c: null, ctx: null, at: new Map(), x: 0, y: 0, row: 0};
function emptySheet() {
  if (!sheet.c) return;
  sheet.ctx.clearRect(0, 0, SHEET, SHEET);
  sheet.at.clear();
  sheet.x = sheet.y = sheet.row = 0;
}
GK.onTheme(emptySheet);   /* 옛 색의 점은 다시 쓸 일이 없다 */
/* 장 위의 점 하나 [x, y, 한 변](기기 px). size 는 지름을 기기 px 로 반올림한 크기 칸이다 */
function stamp(fill, rim, lineWidth, size, dpr) {
  const key = `${dpr}|${fill}|${rim}|${lineWidth}|${size}`, made = sheet.at.get(key);
  if (made) return made;
  if (!sheet.c) {
    sheet.c = D.createElement('canvas');
    sheet.c.width = sheet.c.height = SHEET;
    sheet.ctx = sheet.c.getContext('2d');
    sheet.c.addEventListener('contextrestored', emptySheet);   /* 되찾은 장은 비어 있다 */
  }
  const r = size / 2, lw = Math.min(lineWidth * dpr, r * .4);   /* 작은 점은 테두리가 속을 먹지 않게 가늘게 */
  const side = Math.ceil(size + lw + 2);
  if (sheet.x + side > SHEET) {
    sheet.x = 0;
    sheet.y += sheet.row;
    sheet.row = 0;
  }
  if (sheet.y + side > SHEET) emptySheet();
  const ctx = sheet.ctx, s = [sheet.x, sheet.y, side];
  circle(ctx, s[0] + side / 2, s[1] + side / 2, r);
  ctx.fillStyle = fill;
  ctx.fill();
  if (lw) {
    ctx.strokeStyle = rim;
    ctx.lineWidth = lw;
    ctx.stroke();
  }
  sheet.at.set(key, s);
  sheet.x += side;
  sheet.row = Math.max(sheet.row, side);
  return s;
}
GK.dots = function* (ctx, v, ks, pos, o) {
  const {kx, ky, ox, oy, box, dpr} = v, rim = o.line || v.T.rim, lineWidth = o.lineWidth ?? 1;
  const fill = o.fill || (k => GK.ramp(o.t ? o.t(k) : 0));
  const seen = [];   /* [x, y, r, 색] 화면 px */
  for (const k of ks) {
    const p = pos[k];
    if (!p) continue;
    const r = o.r(k), mx = (r + 2) / kx, my = (r + 2) / ky;
    if (!(r > 0) || p[0] < box.x0 - mx || p[0] > box.x1 + mx || p[1] < box.y0 - my || p[1] > box.y1 + my) continue;
    seen.push([p[0] * kx + ox, p[1] * ky + oy, r, fill(k)]);
  }
  const small = r => r * dpr <= STAMP_MAX;
  const stampOf = (r, color) => stamp(color, rim, lineWidth, Math.max(1, Math.round(r * dpr * 2)), dpr);
  for (let from = 0; from < seen.length; from += DOT_BATCH) {
    if (from) yield;
    const part = seen.slice(from, from + DOT_BATCH);
    /* 찍는 사이에 장을 고치면 브라우저가 장을 통째로 베낀다 — 이 묶음이 쓸 점을 먼저 다 만든다 */
    for (const [, , r, color] of part) if (small(r)) stampOf(r, color);
    for (const [x, y, r, color] of part) {
      if (small(r)) {
        const [sx, sy, side] = stampOf(r, color), e = side / dpr;   /* 만드는 동안 장이 비워졌으면 여기서 다시 만든다 */
        ctx.drawImage(sheet.c, sx, sy, side, side, x - e / 2, y - e / 2, e, e);
        continue;
      }
      circle(ctx, x, y, r);
      ctx.fillStyle = color;
      ctx.fill();
      if (lineWidth) {
        ctx.strokeStyle = rim;
        ctx.lineWidth = lineWidth;
        ctx.stroke();
      }
    }
  }
};
/* 안 끝난 이슈의 점 — 진행은 찬 점, 열림과 보류는 빈 점, 셋 다 옅은 무리 하나 */
GK.live = (ctx, x, y, r, doing, o = {}) => {
  const T = GK.theme(), alpha = ctx.globalAlpha;
  if (o.halo !== 0) {
    ctx.globalAlpha = alpha * .2;
    ctx.fillStyle = T.live;
    circle(ctx, x, y, r + (o.halo ?? 5));
    ctx.fill();
    ctx.globalAlpha = alpha;
  }
  circle(ctx, x, y, r);
  ctx.fillStyle = doing ? T.live : T.bg;
  ctx.fill();
  ctx.lineWidth = o.width || Math.max(1.6, r * .32);
  ctx.strokeStyle = T.live;
  ctx.stroke();
};
GK.ring = (ctx, v, p, r, o = {}) => {
  circle(ctx, p[0] * v.kx + v.ox, p[1] * v.ky + v.oy, r);
  ctx.strokeStyle = o.color || v.T.accent;
  ctx.lineWidth = o.width || 2.5;
  ctx.stroke();
};
/* 아이콘 글꼴이 실리기 전에 그리면 이름 글자가 그대로 찍힌다 */
const ICON_FONT = '"Material Symbols Rounded"';
const iconsReady = () => D.fonts.check(`20px ${ICON_FONT}`, 'circle');
GK.glyph = (ctx, name, x, y, px, color) => {
  if (!iconsReady()) return false;
  ctx.fillStyle = color;
  ctx.font = `400 ${px}px ${ICON_FONT}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(name, x, y);
  ctx.textBaseline = 'alphabetic';
  return true;
};
D.fonts.addEventListener('loadingdone', () => { for (const s of stages) s.repaint(); });

/* ── 무대 ─────────────────────────────────────────────────────────── */
/* 그림판 두 장이 겹쳐 있다. 앞 장은 다 그린 그림이고 움직이는 동안 CSS 변환으로만 옮긴다. 뒤 장에 새 그림을 조각내 그려 다 되면 앞뒤를 바꾼다.
   그 밑에 전체를 작게 그린 밑그림(far) 한 장이 깔려, 빨리 끌거나 오므릴 때 아직 안 그린 가장자리가 비지 않는다.
   한 프레임에 그릴 조각 수(cap)는 프레임이 늦어졌는지를 보고 스스로 는다 — 전체가 cap 안에 들면 매 프레임 새로 그려 늘 또렷하다.
   `draw` 가 없는 무대에는 이 세 장이 없다(빈 손잡이만 둔다) — 폰에서 빈 판 세 장이 수십 MB 다. */
const HIT_TOUCH = 22, HIT_MOUSE = 8;   /* 누른 자리에서 점까지 봐주는 거리(px) */
const TINY = 1e-6;
/* 그림을 누른 손가락의 click 은 그림의 것이다. 화면은 손가락을 떼는 때(pointerup)에 일하는데, 브라우저는 그 조금 뒤에 그 자리에 있는 것으로
   mousedown·mouseup·click 을 보낸다. 그 일이 손가락 밑에 단추나 카드를 세웠으면 사람이 누르지 않은 그것이 눌리므로, 그림 밖에 떨어진 셋은 여기서 먹는다.
   창의 잡기에서 stopPropagation 으로 먹는다. 창의 잡기에서 누름을 세는 다른 듣개(폰 껍데기의 `tapped`, web/backlayer.js 의 `warm`)는 그대로 듣고,
   문서의 잡기에서 링크를 다시 누르는 것(backlayer 의 `unfold`)에는 안 닿는다.
   click 이 안 오는 누름(길게 누름, 끌기, 두 손가락)도 있으니 다음 pointerdown 이 표지를 지운다. 그래서 곧 이은 진짜 누름은 먹히지 않는다.
   마우스는 누른 채 붙잡은(setPointerCapture) 그림이 click 도 받아 표지를 안 세운다 */
let lifted = null;   /* 그림에서 막 뗀 손가락 {id, host} */
const buttonIn = e => e.target.closest('a,button,input');
const swallow = e => {
  const press = lifted;
  /* detail 0 은 자판과 스크립트의 click, pointerId 는 mousedown·mouseup 과 옛 Safari 의 click 에는 없다 */
  if (!press || !e.detail || (e.pointerId !== undefined && e.pointerId !== press.id)) return;
  if (e.type === 'click') lifted = null;
  if (press.host.contains(e.target) && !buttonIn(e)) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.type === 'mousedown') press.host.focus({preventScroll: true, focusVisible: false});   /* 그림에 떨어졌을 때처럼 초점은 고리 없이 그림에 선다 */
};
W.addEventListener('pointerdown', () => { lifted = null; }, true);
for (const type of ['mousedown', 'mouseup', 'click']) W.addEventListener(type, swallow, true);

const sameCam = (a, b) => a && a.x === b.x && a.y === b.y && a.k === b.k;

GK.Stage = (host, opt) => {
  const o = {max: 6, pad: 24, wheel: 'zoom', axis: 'both', zoomAxis: 'both', clamp: 'center', ground: 'bg', ...opt};
  const cam = {x: 0, y: 0, k: 1};
  const st = {frames: 0, jobs: 0, cap: 6, units: 0, late: 0, base: 16.7, direct: false};
  const S = {cam, host, insets: {l: 0, t: 0, r: 0, b: 0}, opt: o, stats: st};
  const zoomsX = o.zoomAxis !== 'y', zoomsY = o.zoomAxis !== 'x';
  const KX = k => zoomsX ? k : 1, KY = k => zoomsY ? k : 1;
  /* 움직이는 동안: 새 그림 한 장을 늦어도 몇 프레임에 끝내나, 여백의 얼마를 지나면(drift)·배율이 얼마나(ln) 달라지면(zoom) 새로 그리나 */
  const tune = S.tune = {frames: 40, drift: .4, zoom: .2};
  let w = 0, h = 0, margin = 0, dpr = 1, screenDpr = 0;
  let raf = 0, dead = false, ready = false, early = null;          /* early — 크기를 알기 전에 온 jump */
  let dirty = true, overDirty = true, changedAt = 0, rested = false;
  let job = null, farJob = null, lastTs = 0, painted = 0;
  let failed = Infinity, failedAt = 0, lateness = 0;               /* 한 번 넘친 조각 수와 그때 */

  const newCanvas = z => {
    const c = D.createElement('canvas');
    c.setAttribute('aria-hidden', 'true');
    c.style.zIndex = z;
    host.append(c);
    return c;
  };
  const newLayer = z => {
    if (!o.draw) return {c: null, ctx: null, cam: null, rest: true};
    const c = newCanvas(z);
    return {c, ctx: c.getContext('2d', {alpha: false}), cam: null, rest: false};
  };
  let back = newLayer(0), front = newLayer(1);
  /* 밑그림 — 멎어 있을 때만 그린다. 너무 긴 그림(목록·시간축)에서는 두지 않는다 */
  const far = Object.assign(newLayer(-1), {old: true, w: 0, h: 0});
  const sheets = () => o.draw ? [front, back] : [];   /* 앞과 뒤는 그릴 때마다 바뀐다 */
  const over = o.over ? newCanvas(2) : null, overCtx = over && over.getContext('2d');
  let overCam = null;

  const viewOf = (c, vw, vh, m, moving) => {
    const kx = KX(c.k), ky = KY(c.k), ox = vw / 2 + m - c.x * kx, oy = vh / 2 + m - c.y * ky, fw = vw + 2 * m, fh = vh + 2 * m, i = S.insets;
    return {
      k: c.k, kx, ky, ox, oy, w: fw, h: fh, dpr, moving, T: GK.theme(),
      clip: {x0: m + i.l, y0: m + i.t, x1: m + vw - i.r, y1: m + vh - i.b},
      box: {x0: -ox / kx, y0: -oy / ky, x1: (fw - ox) / kx, y1: (fh - oy) / ky},
      sx: x => x * kx + ox, sy: y => y * ky + oy,
    };
  };
  S.view = () => viewOf(cam, w, h, 0, isMoving());
  S.toWorld = (px, py) => [cam.x + (px - w / 2) / KX(cam.k), cam.y + (py - h / 2) / KY(cam.k)];
  S.toScreen = (x, y) => [(x - cam.x) * KX(cam.k) + w / 2, (y - cam.y) * KY(cam.k) + h / 2];
  /* 세계의 (wx,wy) 를 화면의 (px,py) 에 놓는 카메라 */
  const pinned = (wx, wy, px, py, k) => ({x: wx - (px - w / 2) / KX(k), y: wy - (py - h / 2) / KY(k), k});

  /* 카메라의 울타리 */
  const middle = () => { const i = S.insets; return [(i.l - i.r) / 2, (i.t - i.b) / 2]; };
  const scaleFor = (b, uw, uh) => Math.min(zoomsX ? uw / Math.max(TINY, b.x1 - b.x0) : Infinity, zoomsY ? uh / Math.max(TINY, b.y1 - b.y0) : Infinity);
  const fitK = (b, pad) => {
    const i = S.insets;
    return scaleFor(b, Math.max(40, w - i.l - i.r - 2 * pad), Math.max(40, h - i.t - i.b - 2 * pad));
  };
  /* 카드가 가린 것을 안 센 전체 맞춤 배율 */
  Object.defineProperty(S, 'fitK', {get: () => scaleFor(o.bounds, w - 2 * o.pad, h - 2 * o.pad)});
  const minK = () => Math.min(o.min ?? fitK(o.bounds, o.pad) * .8, o.max);
  const limitK = k => clamp(k, minK(), o.max);
  /* 그림의 a~z 를 화면의 lo~hi 에 — 다 들면 가운데, 넘치면 가장자리까지만 */
  const fenceEdge = (v, a, z, k, lo, hi, full) => {
    if ((z - a) * k + 2 * o.pad <= hi - lo) return (a + z) / 2 - ((lo + hi) / 2 - full / 2) / k;
    return clamp(v, a - (lo + o.pad - full / 2) / k, z - (hi - o.pad - full / 2) / k);
  };
  const fence = c => {
    const b = o.bounds, kx = KX(c.k), ky = KY(c.k), i = S.insets;
    if (o.clamp === 'center') {
      const [mx, my] = middle();
      return {x: clamp(c.x + mx / kx, b.x0, b.x1) - mx / kx, y: clamp(c.y + my / ky, b.y0, b.y1) - my / ky, k: c.k};
    }
    return {x: fenceEdge(c.x, b.x0, b.x1, kx, i.l, w - i.r, w), y: fenceEdge(c.y, b.y0, b.y1, ky, i.t, h - i.b, h), k: c.k};
  };
  const put = (x, y, k) => {
    if (!isFinite(x + y + k) || sameCam(cam, {x, y, k})) return;
    cam.x = x;
    cam.y = y;
    cam.k = k;
    changedAt = performance.now();
    rested = false;
    if (o.onCamera) o.onCamera(cam);
    if (frame) frame.seeWhole(S);
  };
  const putFenced = c => { const f = fence(c); put(f.x, f.y, f.k); };
  /* 울타리를 넘은 몫은 줄여서 — 고무줄처럼 끌려온다 */
  const putSoft = (x, y, k) => { const f = fence({x, y, k}); put(f.x + (x - f.x) * K.gkEdge, f.y + (y - f.y) * K.gkEdge, k); };

  /* 저절로 움직이는 것 — anim 은 끝이 있는 비행, glide 는 휠과 화살표가 쌓이는 목표, fling 은 관성 */
  let anim = null, glide = null, fling = null, gest = null;
  const stop = () => {
    const was = !!fling || !!anim;
    anim = glide = fling = null;
    return was;
  };
  const isMoving = S.isMoving = () => !!(anim || glide || fling || (gest && gest.live)) || performance.now() - changedAt < 90;
  /* 눈에 안 띄는 만큼의 차이 — 화면 반 px, 배율 0.1% */
  const barely = to => Math.abs(to.x - cam.x) * cam.k <= .5 && Math.abs(to.y - cam.y) * cam.k <= .5 && Math.abs(to.k / cam.k - 1) <= .001;
  const settle = () => {
    const k = limitK(cam.k), f = fence({x: cam.x, y: cam.y, k});
    if (!barely(f)) go(f, K.gkMove, true);
  };
  /* 가까운 곳 — 배율과 자리가 함께 매끄럽게 변하도록 화면 px 로 섞는다 */
  const nearPath = (a, to) => t => {
    const k = a.k * Math.pow(to.k / a.k, t);
    const f = Math.abs(to.k / a.k - 1) < 1e-4 ? t : (1 / a.k - 1 / k) / (1 / a.k - 1 / to.k);
    return [a.x + (to.x - a.x) * f, a.y + (to.y - a.y) * f, k];
  };
  /* 먼 곳 — 물러났다 다가가는 길(van Wijk·Nuij). length 는 그 길의 길이라 시간을 늘리는 데 쓴다 */
  const farPath = (a, to, vw) => {
    const rho = 1.2, dx = to.x - a.x, dy = to.y - a.y, w0 = vw / a.k, w1 = vw / to.k, d2 = dx * dx + dy * dy, d1 = Math.sqrt(d2);
    const b0 = (w1 * w1 - w0 * w0 + rho ** 4 * d2) / (2 * w0 * rho * rho * d1);
    const b1 = (w1 * w1 - w0 * w0 - rho ** 4 * d2) / (2 * w1 * rho * rho * d1);
    const r0 = Math.log(Math.sqrt(b0 * b0 + 1) - b0), r1 = Math.log(Math.sqrt(b1 * b1 + 1) - b1), length = (r1 - r0) / rho;
    const at = t => {
      const s = t * length, u = w0 / (rho * rho * d1) * (Math.cosh(r0) * Math.tanh(rho * s + r0) - Math.sinh(r0));
      return [a.x + u * dx, a.y + u * dy, a.k * Math.cosh(rho * s + r0) / Math.cosh(r0)];
    };
    return {at, length};
  };
  function go(target, time, straight) {
    stop();
    const to = {x: target.x, y: target.y, k: target.k ?? cam.k};
    /* 갈 데가 여기면 비행을 안 세운다 — 카메라가 안 바뀌면 onRest 가 안 오는데 그동안 isMoving 만 참이 된다 */
    if (!ready || GK.reduced() || time <= 0 || barely(to)) {
      put(to.x, to.y, to.k);
      wake();
      return;
    }
    const from = {...cam}, vw = Math.max(w, h), dist = Math.hypot((to.x - from.x) * KX(from.k), (to.y - from.y) * KY(from.k));
    let at = nearPath(from, to), length = time;
    if (!straight && dist >= vw * .9 && zoomsX && zoomsY) {
      const path = farPath(from, to, vw);
      at = path.at;
      length = Math.max(time, Math.min(700, 260 * path.length));
    }
    anim = {from: performance.now(), ms: length, at, to};
    wake();
  }
  /* free — 울타리로 당기지 않는다. 덮인 몫(insets)이 바뀌기 전에 서 있던 자리를 그대로 되살릴 때다 */
  S.jump = (c, free) => {
    stop();
    const [x, y, k] = (Array.isArray(c) ? c : [c.x, c.y, c.k]).map(Number);
    if (!isFinite(x + y + k)) return;
    if (!ready) {
      early = [x, y, k];
      return;
    }
    if (free) put(x, y, limitK(k)); else putFenced({x, y, k: limitK(k)});
    wake();
  };
  S.fly = (t, time = K.gkMove) => {
    const k = limitK(t.k ?? cam.k), [mx, my] = middle();
    go(fence({x: t.x - mx / KX(k), y: t.y - my / KY(k), k}), time);
  };
  S.fit = (b, pad = o.pad, time = K.gkMove) => {
    const box = b || o.bounds;
    S.fly({x: (box.x0 + box.x1) / 2, y: (box.y0 + box.y1) / 2, k: fitK(box, pad)}, time);
  };
  S.reveal = (p, pad = 48, time = K.gkMove) => {
    const base = anim ? anim.to : cam, i = S.insets, kx = KX(base.k), ky = KY(base.k);
    const x = (p[0] - base.x) * kx + w / 2, y = (p[1] - base.y) * ky + h / 2;
    const px = Math.min(pad, (w - i.l - i.r) / 2), py = Math.min(pad, (h - i.t - i.b) / 2);
    const dx = clamp(x, i.l + px, w - i.r - px) - x, dy = clamp(y, i.t + py, h - i.b - py) - y;
    if (dx || dy) go({x: base.x - dx / kx, y: base.y - dy / ky, k: base.k}, time, true);
  };
  S.setInsets = v => {
    const was = JSON.stringify(S.insets);
    Object.assign(S.insets, v);
    if (JSON.stringify(S.insets) === was) return;
    dirty = overDirty = true;
    wake();
  };
  S.zoomBy = (times, px = w / 2 + middle()[0], py = h / 2 + middle()[1], now) => {
    const from = glide && glide.k ? glide.k : cam.k, k = limitK(from * times), [wx, wy] = S.toWorld(px, py);
    anim = fling = null;
    if (now || GK.reduced()) {
      glide = null;
      putFenced(pinned(wx, wy, px, py, k));
    } else glide = {k, px, py, wx, wy};
    wake();
  };
  S.panBy = (dx, dy, now) => {
    if (o.axis === 'x') dy = 0;
    if (o.axis === 'y') dx = 0;
    const from = glide && !glide.k ? glide : cam;
    anim = fling = null;
    const c = fence({x: from.x + dx / KX(cam.k), y: from.y + dy / KY(cam.k), k: cam.k});
    if (now || GK.reduced()) {
      glide = null;
      put(c.x, c.y, c.k);
    } else glide = {x: c.x, y: c.y};
    wake();
  };

  /* 손가락과 마우스 */
  const pts = new Map();
  let tapAt = null, holdTimer = 0, hoverK = -1, hoverP = null, pinchK = 1;
  const local = e => { const r = host.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; };
  const info = (p, touch) => { const [wx, wy] = S.toWorld(p.x, p.y); return {x: p.x, y: p.y, wx, wy, touch}; };
  const pickAt = (p, touch) => {
    if (!o.hit) return -1;
    const [wx, wy] = S.toWorld(p.x, p.y), tol = touch ? HIT_TOUCH : HIT_MOUSE;
    return o.hit(wx, wy, tol / KX(cam.k), tol / KY(cam.k)) ?? -1;
  };
  const spread = (a, b) => Math.max(20, Math.hypot(a.x - b.x, a.y - b.y));
  const beginPan = p => { gest = {type: 'pan', p0: {...p}, c0: {...cam}, live: false, trail: []}; };
  const beginPinch = () => {
    const [a, b] = [...pts.values()], [wx, wy] = S.toWorld((a.x + b.x) / 2, (a.y + b.y) / 2);
    gest = {type: 'pinch', d0: spread(a, b), k0: cam.k, wx, wy, live: true};
  };
  const held = (p, touch) => {
    if (!gest || gest.live || pts.size !== 1) return;
    const k = pickAt(p, touch);
    if (k < 0) return;
    gest.tap = false;
    FEEL.buzz(K.buzz);
    o.onHold(k, info(p, touch));
  };
  host.addEventListener('pointerdown', e => {
    if (buttonIn(e) || (e.pointerType === 'mouse' && e.button)) return;
    const p = local(e), touch = e.pointerType !== 'mouse', caught = stop();
    if (gest && gest.edge) pts.clear();   /* 띠의 누름은 다음 손가락이 오면 버린다 — 떼기를 끝내 못 받았어도 다음 누름은 혼자다 */
    pts.set(e.pointerId, p);
    try { host.setPointerCapture(e.pointerId); } catch (_) { /* 이미 떨어진 손가락 */ }
    clearTimeout(holdTimer);
    if (pts.size === 1) {
      const near = tapAt && e.timeStamp - tapAt.t < K.gkDbl && Math.hypot(p.x - tapAt.x, p.y - tapAt.y) < K.gkDblNear;
      beginPan(p);
      Object.assign(gest, {tap: !caught, touch, dbl: !!near, edge: !!e.wdStageEdge});   /* 움직이던 그림을 잡아 세운 누름은 두드리기가 아니다 */
      tapAt = null;
      if (o.onHold && !near) holdTimer = setTimeout(held, K.hold, p, touch);
    } else if (pts.size === 2) beginPinch();
    else gest = null;
    wake();
  });
  /* 문턱을 넘었다 — 두 번째 두드린 손가락이면 위아래로 밀어 배율을 바꾸고, 아니면 끌기다 */
  const startDrag = (p, dist) => {
    clearTimeout(holdTimer);
    gest.tap = false;
    gest.live = true;
    host.classList.add('gk-drag');
    const p0 = gest.p0;
    if (gest.dbl && gest.touch) {
      const [wx, wy] = S.toWorld(p0.x, p0.y);
      gest = {type: 'slide', y0: p.y, k0: cam.k, px: p0.x, py: p0.y, wx, wy, live: true};
    } else if (gest.touch) {
      /* 문턱 몫만 빼서 첫 걸음이 안 튄다 */
      const f = K.slop / dist;
      gest.p0 = {x: p0.x + (p.x - p0.x) * f, y: p0.y + (p.y - p0.y) * f};
    }
  };
  host.addEventListener('pointermove', e => {
    const q = pts.get(e.pointerId), p = local(e);
    if (!q) {
      if (e.pointerType === 'mouse' && !pts.size) {
        hoverP = p;
        wake();
      }
      return;
    }
    q.x = p.x;
    q.y = p.y;
    if (!gest) return;
    /* 왼쪽 띠의 누름은 움직이지 않을 때만 그림의 것이다. 껍데기가 뒤로 끌기로 잡는 거리(web/stage.js `lock`, 8px 부터)를 가면 버린다 */
    if (gest.edge) {
      if (Math.hypot(p.x - gest.p0.x, p.y - gest.p0.y) >= K.slop) lift(e, true);
      return;
    }
    if (gest.type === 'pan') {
      const dist = Math.hypot(p.x - gest.p0.x, p.y - gest.p0.y);
      if (!gest.live && dist > (gest.touch ? K.slop : K.gkMouse)) startDrag(p, dist);
      if (gest.trail) {
        gest.trail.push([e.timeStamp, p.x, p.y]);
        while (gest.trail.length > 2 && e.timeStamp - gest.trail[0][0] > 100) gest.trail.shift();
      }
    }
    wake();
  });
  /* 배율의 끝을 넘은 몫도 줄여서 따라온다 */
  const softK = k => {
    const lo = minK();
    if (k < lo) return lo * Math.pow(k / lo, K.gkZoomEdge);
    return k > o.max ? o.max * Math.pow(k / o.max, K.gkZoomEdge) : k;
  };
  /* 손의 자리를 카메라로 — 프레임마다 한 번 */
  const drive = () => {
    if (!gest || !gest.live) return;
    const g = gest, [a, b] = [...pts.values()], freeX = o.axis !== 'y', freeY = o.axis !== 'x';
    const pin = (k, px, py) => { const c = pinned(g.wx, g.wy, px, py, softK(k)); putSoft(freeX ? c.x : cam.x, freeY ? c.y : cam.y, c.k); };
    if (g.type === 'pan' && a) {
      putSoft(freeX ? g.c0.x - (a.x - g.p0.x) / KX(cam.k) : cam.x, freeY ? g.c0.y - (a.y - g.p0.y) / KY(cam.k) : cam.y, cam.k);
    } else if (g.type === 'pinch' && b) pin(g.k0 * spread(a, b) / g.d0, (a.x + b.x) / 2, (a.y + b.y) / 2);
    else if (g.type === 'slide' && a) pin(g.k0 * Math.exp((a.y - g.y0) / 160), g.px, g.py);
  };
  const beginFling = (g, now) => {
    const a = g.trail[0], z = g.trail[g.trail.length - 1];
    if (!a || !z || z[0] - a[0] <= 8 || now - z[0] >= 60) return;   /* 멈췄다 뗀 손가락 */
    const vx = o.axis === 'y' ? 0 : (z[1] - a[1]) / (z[0] - a[0]), vy = o.axis === 'x' ? 0 : (z[2] - a[2]) / (z[0] - a[0]);
    const speed = Math.hypot(vx, vy), f = Math.min(1, K.gkFlingMax / speed);
    if (speed > K.gkFlingMin) fling = {vx: vx * f, vy: vy * f};
  };
  const tapped = (g, p, now) => {
    const k = pickAt(p, g.touch);
    if (g.dbl && k < 0) {
      S.zoomBy(2, p.x, p.y);
      return;
    }
    if (k < 0) tapAt = {t: now, x: p.x, y: p.y};
    if (o.onTap) o.onTap(k, info(p, g.touch));
  };
  const lift = (e, dropped) => {
    const p = pts.get(e.pointerId);
    if (!p) return;
    if (!dropped && e.pointerType !== 'mouse') lifted = {id: e.pointerId, host};
    drive();
    pts.delete(e.pointerId);
    clearTimeout(holdTimer);
    if (pts.size === 1 && gest) {   /* 두 손가락 가운데 하나를 먼저 뗐다 — 남은 손가락으로 이어 끈다 */
      beginPan(pts.values().next().value);
      gest.touch = true;
      gest.live = true;
      wake();
      return;
    }
    if (pts.size) return;
    const g = gest;
    gest = null;
    host.classList.remove('gk-drag');
    if (g && !dropped) {
      if (g.type === 'pan' && g.live && !GK.reduced()) beginFling(g, e.timeStamp);
      if (g.tap) tapped(g, p, e.timeStamp);
    }
    if (!fling && !anim && !glide) settle();
    wake();
  };
  const cancel = e => lift(e, true);
  host.addEventListener('pointerup', e => lift(e, false));
  host.addEventListener('pointercancel', cancel);
  const setHover = k => {
    if (k === hoverK) return;
    hoverK = k;
    host.classList.toggle('gk-hit', k >= 0);
    if (o.onHover) o.onHover(k, hoverP && info(hoverP, false));
  };
  host.addEventListener('pointerleave', () => { hoverP = null; setHover(-1); });
  host.addEventListener('contextmenu', e => { if (pts.size) e.preventDefault(); });
  /* Safari 의 트랙패드 벌리기. iOS 의 두 손가락도 같은 사건을 내지만 그때는 위의 손가락 셈이 맡는다 */
  host.addEventListener('gesturestart', e => { e.preventDefault(); pinchK = 1; });
  host.addEventListener('gesturechange', e => {
    e.preventDefault();
    if (pts.size || !e.scale) return;
    const p = local(e);
    S.zoomBy(e.scale / pinchK, p.x, p.y, true);
    pinchK = e.scale;
  });
  /* Chrome·Firefox 의 트랙패드 벌리기는 ctrlKey 가 붙은 작은 휠로 온다 */
  host.addEventListener('wheel', e => {
    e.preventDefault();
    const p = local(e), unit = e.deltaMode === 1 ? 32 : e.deltaMode === 2 ? h : 1, dx = e.deltaX * unit, dy = e.deltaY * unit;
    if (e.ctrlKey || e.metaKey || o.wheel === 'zoom') {
      const pinch = e.ctrlKey && Math.abs(dy) < 50;
      S.zoomBy(Math.exp(clamp(-(dy || dx) * (pinch ? .01 : .0018), -.5, .5)), p.x, p.y, pinch);
      return;
    }
    const sideways = e.shiftKey && !dx;
    S.panBy(sideways ? dy : dx, sideways ? 0 : dy, Math.abs(dy) < 50 && Math.abs(dx) < 50);
  }, {passive: false});

  /* 그리기 */
  /* 다른 카메라로 그린 장을 지금 카메라의 자리에 — cx, cy 는 그 장의 가운데(px) */
  const place = (layer, cx, cy) => {
    if (!layer.cam) return;
    const c = layer.cam, sx = KX(cam.k) / KX(c.k), sy = KY(cam.k) / KY(c.k);
    const x = (c.x - cam.x) * KX(cam.k) + w / 2 - sx * cx, y = (c.y - cam.y) * KY(cam.k) + h / 2 - sy * cy;
    layer.c.style.transform = `translate(${x}px,${y}px) scale(${sx},${sy})`;
  };
  const drawInto = (ctx, v, scale) => {
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.globalAlpha = 1;
    ctx.fillStyle = v.T[o.ground] || o.ground;
    ctx.fillRect(0, 0, v.w, v.h);
    const it = o.draw(ctx, v);
    return it && it.next ? it : null;
  };
  const begin = (layer, c, moving) => {
    layer.cam = {...c};
    st.jobs++;
    return {layer, it: drawInto(layer.ctx, viewOf(c, w, h, margin, moving), dpr), units: 0, moving};
  };
  /* 밑그림의 크기와 카메라. 너무 커지면 두지 않는다(null) */
  const farCam = () => {
    const b = o.bounds, bw = b.x1 - b.x0, bh = b.y1 - b.y0, k = Math.min(zoomsX ? 1100 / bw : Infinity, zoomsY ? 1100 / bh : Infinity), pad = 60;
    const fw = Math.ceil(bw * KX(k) + 2 * pad), fh = Math.ceil(bh * KY(k) + 2 * pad);
    if (!(fw <= 4000 && fh <= 4000 && fw * fh <= 3e6)) return null;
    return {x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2, k, w: fw, h: fh};
  };
  const beginFar = () => {
    const c = farCam();
    far.cam = null;
    far.c.hidden = true;
    far.old = false;
    if (!c) return null;
    if (far.w !== c.w || far.h !== c.h) {
      far.c.width = far.w = c.w;
      far.c.height = far.h = c.h;
      far.c.style.width = c.w + 'px';
      far.c.style.height = c.h + 'px';
    }
    return {layer: far, it: drawInto(far.ctx, {...viewOf(c, c.w, c.h, 0, false), dpr: 1, under: true}, 1), units: 0, c};
  };
  const run = (j, max) => {
    let n = 0;
    while (j.it && n < max) {
      n++;
      if (j.it.next().done) j.it = null;
    }
    j.units += n;
    return !j.it;
  };
  const finish = j => {
    st.units = Math.max(1, j.units);
    if (j.layer !== back) return;
    [front, back] = [back, front];
    front.c.style.zIndex = 1;
    back.c.style.zIndex = 0;
  };
  const drawFront = moving => {
    const j = begin(front, cam, moving);
    run(j, Infinity);
    finish(j);
    front.rest = !moving;
    dirty = false;
    return j.units;
  };
  /* 늦은 프레임이면 조각을 줄이고, 제때면 조금씩 늘린다. 한 번 넘친 값은 4초 동안 다시 넘보지 않는다 */
  const pace = (ts, gap) => {
    if (!painted || gap >= 400) return;
    const slow = gap > st.base * 1.6;
    lateness = lateness * .7 + (slow ? 1 : 0);
    if (slow && (lateness > 1.3 || gap > st.base * 3)) {
      failed = painted;
      failedAt = ts;
      st.cap = Math.max(1, Math.floor(painted * .6));
      st.late++;
    } else if (!slow && painted >= Math.floor(st.cap)) {
      if (ts - failedAt > 4000) failed = Infinity;
      st.cap = Math.min(st.cap * 1.25 + .25, Math.max(1, failed - 1), 4000);
    }
  };
  /* 다 못 그린 장을 버린다. 「그림이 바뀜」 표시는 그리기 시작할 때 내렸으니 여기서 되돌린다 — 안 그러면 카메라가 제자리일 때 앞 그림이 남는다 */
  const drop = () => {
    if (job && job.owed) dirty = true;
    job = null;
  };
  /* 새 그림을 어느 카메라로 그릴까. 아직 옛 그림이 쓸 만하면 null */
  const nextCam = moving => {
    const F = front.cam;
    if (!moving) return dirty || !sameCam(F, cam) || !front.rest ? cam : null;
    const kx = KX(cam.k), ky = KY(cam.k), slack = margin * tune.drift;
    if (!dirty && Math.abs(Math.log(cam.k / F.k)) <= tune.zoom && Math.abs(cam.x - F.x) * kx <= slack && Math.abs(cam.y - F.y) * ky <= slack) return null;
    /* 다 그렸을 때 있을 자리를 겨냥한다 */
    const time = Math.min(12, st.units / Math.max(1, st.cap)) * st.base, lim = margin * .6;
    return {x: cam.x + clamp(vel.x * time, -lim, lim) / kx, y: cam.y + clamp(vel.y * time, -lim, lim) / ky, k: cam.k};
  };
  function paint(ts, gap) {
    if (!o.draw) {   /* 바탕에 그릴 것이 없다 — 표시만 내려 프레임이 멎게 한다 */
      dirty = far.old = false;
      return;
    }
    pace(ts, gap);
    painted = 0;
    const moving = isMoving();
    st.direct = st.units <= st.cap;
    if (!front.cam) {
      drawFront(false);
      return;
    }
    if (moving && st.direct) {
      drop();
      if (dirty || !sameCam(front.cam, cam)) painted = drawFront(true);
      return;
    }
    if (farJob && (moving || dirty)) {
      farJob = null;
      far.old = true;
    }
    if (job && !moving && (dirty || job.moving || !sameCam(job.layer.cam, cam))) drop();   /* 멎었는데 옛 자리의 그림이면 버린다 */
    if (!job) {
      const c = nextCam(moving);
      if (c) {
        job = Object.assign(begin(back, c, moving), {owed: dirty});
        dirty = false;
      }
    }
    if (job) {
      const n = Math.max(1, Math.floor(st.cap), moving ? Math.ceil(st.units / tune.frames) : 12), was = job.units, done = run(job, n);
      painted = job.units - was;
      if (done) {
        finish(job);
        front.rest = !job.moving;
        job = null;
      }
    } else if (!moving && front.rest && !dirty && far.old && !farJob) farJob = beginFar();
    else if (farJob && run(farJob, 12)) {
      far.cam = farJob.c;
      far.c.hidden = false;
      farJob = null;
    }
  }
  function paintOver() {
    if (!over || !(overDirty || !overCam || (!sameCam(overCam, cam) && !over.hidden))) return;
    overCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!over.hidden) overCtx.clearRect(0, 0, w, h);
    const more = o.over(overCtx, viewOf(cam, w, h, 0, isMoving()));
    overDirty = more === true;
    over.hidden = more === false;
    overCam = {...cam};
  }
  const vel = {x: 0, y: 0};
  let lastCam = null;
  const measureSpeed = dt => {
    if (lastCam) {
      vel.x += ((cam.x - lastCam.x) * KX(cam.k) / dt - vel.x) * .35;
      vel.y += ((cam.y - lastCam.y) * KY(cam.k) / dt - vel.y) * .35;
    }
    lastCam = {...cam};
  };
  const stepAnim = now => {
    const a = anim, t = clamp((now - a.from) / a.ms, 0, 1);
    if (t < 1) {
      put(...a.at(GK.ease(t)));
      return;
    }
    anim = null;
    put(a.to.x, a.to.y, a.to.k);
  };
  const stepGlide = dt => {
    const f = 1 - Math.exp(-dt / K.gkGlide), g = glide;
    if (g.k) {
      const k = Math.abs(g.k / cam.k - 1) < .002 ? g.k : cam.k * Math.pow(g.k / cam.k, f);
      if (k === g.k) glide = null;
      putFenced(pinned(g.wx, g.wy, g.px, g.py, k));
      return;
    }
    const dx = g.x - cam.x, dy = g.y - cam.y;
    if (Math.abs(dx) * KX(cam.k) + Math.abs(dy) * KY(cam.k) < .5) {
      glide = null;
      put(g.x, g.y, cam.k);
    } else put(cam.x + dx * f, cam.y + dy * f, cam.k);
  };
  const stepFling = dt => {
    const d = Math.exp(-dt / K.gkFling);
    fling.vx *= d;
    fling.vy *= d;
    const x = cam.x - fling.vx * dt / KX(cam.k), y = cam.y - fling.vy * dt / KY(cam.k), f = fence({x, y, k: cam.k});
    put(f.x, f.y, cam.k);
    if (f.x !== x) fling.vx = 0;
    if (f.y !== y) fling.vy = 0;
    if (Math.hypot(fling.vx, fling.vy) >= .02) return;
    fling = null;
    settle();
  };
  function tick(ts) {
    raf = 0;
    if (dead || !w) return;
    const gap = lastTs ? ts - lastTs : 16.7, dt = clamp(gap, 1, 64);
    lastTs = ts;
    st.frames++;
    /* 이 화면이 프레임을 얼마마다 내나 — 120Hz 는 빨리 배우고, 느린 쪽은 조금씩만 믿는다 */
    if (gap > 5 && gap < st.base) st.base = Math.max(6, st.base + (gap - st.base) * .1);
    else if (gap < 18) st.base += (gap - st.base) * .02;
    drive();
    if (anim) stepAnim(performance.now());
    else if (glide) stepGlide(dt);
    else if (fling) stepFling(dt);
    measureSpeed(dt);
    if (hoverP && !pts.size && !isMoving()) setHover(pickAt(hoverP, false));
    paint(ts, gap);
    place(front, margin + w / 2, margin + h / 2);
    place(back, margin + w / 2, margin + h / 2);
    place(far, far.w / 2, far.h / 2);
    paintOver();
    if (!isMoving() && !rested) {
      rested = true;
      if (ready && o.onRest) o.onRest([+cam.x.toFixed(1), +cam.y.toFixed(1), +cam.k.toPrecision(5)]);
    }
    if (isMoving() || job || farJob || far.old || dirty || (overDirty && over) || !front.rest) wake();
    else {
      lastTs = 0;
      painted = 0;
    }
  }
  function wake() { if (!raf && !dead) raf = requestAnimationFrame(tick); }
  S.repaint = () => {
    dirty = overDirty = far.old = true;
    wake();
  };
  S.repaintOver = () => {
    overDirty = true;
    wake();
  };

  const size = () => {
    const r = host.getBoundingClientRect(), nw = Math.round(r.width), nh = Math.round(r.height), nd = W.devicePixelRatio || 1;
    if (!nw || !nh || (nw === w && nh === h && nd === screenDpr)) return;
    w = S.w = nw;
    h = S.h = nh;
    screenDpr = nd;
    margin = o.margin ?? Math.round(clamp(Math.min(w, h) * .25, 72, 200));
    const fw = w + 2 * margin, fh = h + 2 * margin;
    dpr = S.dpr = Math.min(nd, 3, Math.sqrt(8e6 / (fw * fh)));   /* 한 장이 800만 px 를 안 넘게 */
    for (const layer of sheets()) {
      layer.c.width = Math.round(fw * dpr);
      layer.c.height = Math.round(fh * dpr);
      layer.c.style.width = layer.c.width / dpr + 'px';
      layer.c.style.height = layer.c.height / dpr + 'px';
      layer.cam = null;
    }
    if (over) {
      over.width = Math.round(w * dpr);
      over.height = Math.round(h * dpr);
      over.style.width = w + 'px';
      over.style.height = h + 'px';
    }
    job = null;
    overCam = null;
    dirty = overDirty = true;
    if (ready) putFenced({x: cam.x, y: cam.y, k: limitK(cam.k)});
    else {
      ready = true;
      if (early) S.jump(early); else S.fit(o.bounds, o.pad, 0);
    }
    if (raf) cancelAnimationFrame(raf);
    tick(performance.now());   /* 새 크기의 빈 판이 한 프레임이라도 보이지 않게 바로 그린다 */
  };
  const watch = new ResizeObserver(size);
  watch.observe(host);
  W.addEventListener('resize', size);   /* 다른 모니터로 옮기면 크기는 그대로고 dpr 만 바뀐다 */
  for (const layer of sheets()) layer.c.addEventListener('contextrestored', S.repaint);
  if (over) over.addEventListener('contextrestored', S.repaintOver);
  S.setBounds = b => {
    o.bounds = b;
    S.repaint();
  };
  S.measure = () => {
    if (!o.draw) return {js: 0, all: 0, units: 0, px: 0};
    const c = D.createElement('canvas');
    c.width = front.c.width;
    c.height = front.c.height;
    const ctx = c.getContext('2d', {alpha: false}), from = performance.now(), j = {it: drawInto(ctx, viewOf(cam, w, h, margin, false), dpr), units: 0};
    run(j, Infinity);
    const js = performance.now() - from;
    ctx.getImageData(0, 0, 1, 1);   /* 래스터까지 끝내게 한다 */
    return {js, all: performance.now() - from, units: j.units, px: c.width * c.height};
  };
  S.destroy = () => {
    dead = true;
    stages.delete(S);
    watch.disconnect();
    W.removeEventListener('resize', size);
    cancelAnimationFrame(raf);
    for (const c of [front.c, back.c, far.c, over]) if (c) c.remove();
  };
  stages.add(S);
  size();
  return S;
};

/* ── 요소와 아이콘 ────────────────────────────────────────────────── */
function el(tag, attrs, ...kids) {
  const e = D.createElement(tag);
  for (const [name, v] of Object.entries(attrs || {})) {
    if (isOff(v)) continue;
    if (name.startsWith('on')) e.addEventListener(name.slice(2), v);
    else e.setAttribute(name, v === true ? '' : v);
  }
  e.append(...kids.filter(c => !isOff(c)));
  return e;
}
GK.el = el;
const stateIcon = state => (STATE_ICON[state] || STATE_ICON.open)();
const stateBadge = (state, ...more) => el('span', {class: 'gk-st', 'data-s': state, title: G.words[state] || state}, stateIcon(state), ...more);

/* ── 뜬 것 — 화면의 층, 카드, 찾기 칸이 뒤로 한 번, Esc 한 번에 하나씩 닫힌다 ── */
const LAYER = 0, CARD = 10, FINDER = 20;   /* 1~9 는 화면이 제 층끼리의 차례로 쓴다(GK.layer 의 level) */
const pile = [];   /* 밑에서 위로 {rank, close(), box?, stay?}. 카드는 늘 화면의 층 위, 찾기 칸은 늘 맨 위다 */
const isUp = x => pile.includes(x);
const entryDepth = () => (history.state && history.state.bk) || 0;   /* 뜬 것이 쌓은 칸의 깊이(web/backlayer.js) */
/* 주소대로 열어 둔 쪽은 첫 누름을 기다렸다가 기록 칸을 쌓는다 — 누름 없이 쌓으면 안드로이드 Chrome 의 뒤로가 이 문서를 통째로 건너뛴다(web/backlayer.js) */
const pressed = () => !navigator.userActivation || navigator.userActivation.hasBeenActive;
/* 늘 여닫은 뒤에 부른다. 열려 있으면 폰에서 기록 한 칸을 쌓고(새로 실리며 남은 칸이 있으면 물려받는다), 닫혀 있으면 그 칸을 걷는다 */
const keepEntry = x => {
  if (!W.wdBack || (isUp(x) && !pressed() && entryDepth() <= pile.indexOf(x))) return;
  W.wdBack.panel(x.box || x, x.close, () => isUp(x), x.stay);
};
/* 끌기만 한 손가락에는 click 이 없어 떼는 때도 듣는다 */
const PRESSES = ['pointerup', 'click'];
const firstPress = () => {
  if (!pressed()) return;
  for (const type of PRESSES) W.removeEventListener(type, firstPress, true);
  pile.forEach(keepEntry);
};
for (const type of PRESSES) W.addEventListener(type, firstPress, true);
/* 위에 있어야 할 것이 이미 떠 있으면 잠깐 들었다가 그 위에 다시 놓는다 — 기록 칸의 차례가 더미의 차례와 같아야 뒤로가 맨 위 것부터 닫는다 */
const putUp = x => {
  const above = isUp(x) ? [] : pile.filter(y => y.rank > x.rank);
  for (const y of above) takeDown(y);
  if (!isUp(x)) pile.push(x);
  pile.forEach(keepEntry);   /* 누름을 기다리던 밑의 것부터 쌓는다 */
  above.forEach(putUp);
};
const takeDown = x => {
  const at = pile.indexOf(x);
  if (at >= 0) pile.splice(at, 1);   /* 카드를 그리다 예외가 나면 더미에 없는 카드를 닫는다 — -1 을 떼면 맨 위의 남의 층이 빠진다 */
  keepEntry(x);
};
/* 닫힌 층에 있던 초점을 연 자리로, 그 자리가 없으면 그림으로 */
const giveBack = (layer, opener) => { if (W._kb0) W._kb0.giveBack(layer, opener, frame && frame.host); };
const afterEntries = fn => { if (W.wdBack) W.wdBack.after(fn); else fn(); };
const closeAll = list => { for (const x of [...list].reverse()) x.close(); };
GK.layer = (o = {}) => {
  let opener = null;
  const x = {rank: o.level || LAYER, stay: o.stay, close() {
    if (!isUp(x)) return;
    closeAll(pile.slice(pile.indexOf(x) + 1));
    if (!isUp(x)) return;   /* 위의 것이 닫히며 이것까지 닫았다 */
    takeDown(x);
    if (o.el) giveBack(o.el, opener);   /* 상자 없는 층은 초점을 가진 적이 없다 — 옮기면 손대지 않은 그림에 고리가 선다 */
    if (o.onClose) o.onClose();
  }};
  return {
    open() {
      if (!isUp(x)) opener = D.activeElement;
      putUp(x);
    },
    close: x.close,
    isOpen: () => isUp(x),
  };
};
GK.leave = fn => {
  closeAll(pile);
  afterEntries(fn);
};
/* 창 잡기 단계에서 받는다 — 뜬 것이 있을 때만. 위에 화면을 막는 대화 상자가 있으면 그것의 Esc 다 */
W.addEventListener('keydown', e => {
  const top = pile[pile.length - 1];
  if (top && !D.querySelector('dialog:modal') && W._kb0 && W._kb0.takeEsc(e)) top.close();
}, true);

/* ── 주소의 # 부분 ────────────────────────────────────────────────── */
GK.state = (() => {
  const listeners = new Set();
  const here = () => location.pathname + location.search + location.hash;
  const depth = entryDepth;
  /* 뜬 것의 칸을 뺀 밑의 칸이 기록에서 몇째인가. 뜬 것을 여닫아도 그대로고 새 칸이면 달라진다. 못 재는 브라우저에서는 null */
  const ground = () => W.navigation && W.navigation.currentEntry ? W.navigation.currentEntry.index - depth() : null;
  let mine = here(), wroteAt = depth(), wroteOver = ground();       /* 마지막으로 우리가 아는 주소와, 그것을 적은 칸의 깊이와 밑의 칸 */
  let strange = false;                                              /* 사람이 옮긴 칸에 섰는데 화면은 아직 못 들었다 */
  const seenAt = [];                                                /* 깊이 → 그 칸의 주소로 마지막에 안 것 */
  seenAt[wroteAt] = mine;
  const decode = v => { try { return decodeURIComponent(v); } catch (_) { return v; } };
  const read = () => {
    const out = {};
    for (const part of location.hash.slice(1).split('&')) {
      const i = part.indexOf('=');
      if (i < 1) continue;
      const key = part.slice(0, i), v = decode(part.slice(i + 1));
      if (key !== 'c') {
        out[key] = v;
        continue;
      }
      const c = v.split(',').map(Number);
      if (c.length === 3 && c.every(isFinite) && c[2] > 0) out.c = c;
    }
    return out;
  };
  const hashOf = values => {
    const parts = Object.entries(values).filter(([, v]) => v != null && v !== '')
      .map(([key, v]) => key + '=' + (Array.isArray(v) ? v.join(',') : encodeURIComponent(v)));
    return parts.length ? '#' + parts.join('&') : '';
  };
  const pathOf = url => url.split('#')[0];
  const know = () => {
    mine = here();
    wroteAt = depth();
    wroteOver = ground();
    strange = false;
    seenAt.length = wroteAt;
    seenAt[wroteAt] = mine;
  };
  /* 뜬 것이 닫혀 밑의 칸에 내려앉았나 — 사람이 주소를 고친 칸도 깊이가 0 이라, 그 칸이 들고 있던 주소나 기록에서의 자리로 가른다 */
  const isBelow = () => {
    const was = seenAt.slice(0, depth() + 1).filter(Boolean).pop();
    if (was && was === here()) return true;
    return ground() != null ? ground() === wroteOver : !was && pathOf(here()) === pathOf(mine);
  };
  /* 뜬 것이 닫혀 그 칸이 걷혔으면, 떠 있는 동안 적은 주소를 밑의 칸에 옮겨 적는다. 닫힘을 듣는 화면이 popstate 보다 먼저 읽고 쓰므로 get·set 도 부른다 */
  const catchUp = () => {
    if (depth() >= wroteAt) return;
    if (here() !== mine) {
      if (isBelow()) history.replaceState(history.state, '', mine);
      else strange = !depth();   /* 뜬 것의 칸이면 moved 가 듣지 않는다 */
    }
    wroteAt = depth();
    wroteOver = ground();
    if (here() === mine) seenAt.splice(wroteAt, Infinity, mine);
  };
  const moved = () => {
    catchUp();
    /* 뜬 것의 칸(`bk`)에 내려앉은 것은 지나가는 것이다 — 앞으로 가면 backlayer 가 popstate 는 막고 곧 되돌리지만 hashchange 는 온다.
       여기서 받으면 그 칸에 남은 옛 값이 살아나고, 되돌아온 밑의 칸까지 그 값으로 덮는다 */
    if (depth() || here() === mine) return;
    know();
    const values = read();
    for (const fn of listeners) fn(values);
  };
  W.addEventListener('popstate', moved);
  W.addEventListener('hashchange', moved);
  return {
    get() {
      catchUp();
      return read();
    },
    set(changes) {
      catchUp();
      if (strange) return;   /* 닫히는 층이 제 값을 걷는 것이다 — 사람이 간 칸의 주소는 그 층의 것이 아니다 */
      const url = location.pathname + location.search + hashOf({...read(), ...changes});
      if (url !== here()) history.replaceState(history.state, '', url);
      know();
    },
    push(url, values, mark) {
      history.pushState(mark || null, '', pathOf(url) + hashOf(values || {}));
      know();
    },
    replace(url, values, mark) {
      history.replaceState({...history.state, ...mark}, '', pathOf(url) + hashOf(values || {}));
      know();
    },
    on(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
})();

/* ── 찾기 칸 — 데스크톱은 그림 오른쪽 위, 폰은 자판 바로 위의 시트 ──── */
let finder = null;   /* 열려 있는 찾기 칸 {box, input, opener, close} */
function openFinder(o) {
  if (finder) {
    finder.input.focus();
    finder.input.select();
    return;
  }
  const sheet = GK.phone(), opener = D.activeElement, view = W.visualViewport;
  let rows = [], at = 0, turn = 0, waitTimer = 0, busyTimer = 0, asked = '', settled = true, takeFirst = false;
  const list = el('ul', {class: 'gk-list', role: 'listbox', id: 'gk-hits', 'aria-label': '찾은 이슈', hidden: true});
  const note = el('p', {class: 'gk-note', role: 'status', hidden: true});
  const input = el('input', {type: 'text', enterkeyhint: 'go', autocomplete: 'off', spellcheck: 'false', placeholder: '번호나 제목으로 찾기',
    'aria-label': '이슈 찾기', role: 'combobox', 'aria-controls': 'gk-hits', 'aria-expanded': 'false'});
  const box = el('div', {class: 'gk-find', role: 'dialog', 'aria-label': '이슈 찾기'},
    el('div', {class: 'gk-ask'}, icon('search'), input), note, list);
  const scrim = sheet && el('div', {class: 'gk-scrim', onclick: () => close()});

  const mark = () => {
    [...list.children].forEach((li, i) => li.setAttribute('aria-selected', String(i === at)));
    const li = list.children[at];
    if (!li) {
      input.removeAttribute('aria-activedescendant');
      return;
    }
    input.setAttribute('aria-activedescendant', li.id);
    li.scrollIntoView({block: 'nearest'});
  };
  const tell = (...what) => {
    note.replaceChildren(...what);
    note.hidden = !what.length;
  };
  const show = found => {
    rows = found;
    at = 0;
    list.replaceChildren(...rows.map(([id, title, state], i) => el('li', {role: 'option', id: 'gk-h' + i, onclick: () => take(id)},
      stateBadge(state), el('b', {}, '#' + id), el('span', {}, title))));
    list.hidden = !rows.length;
    input.setAttribute('aria-expanded', String(rows.length > 0));
    mark();
  };
  const take = id => {
    finder.opener = frame.host;   /* 고른 뒤의 화살표는 그림이 받는다 */
    close();
    frame.hint(false);
    if (o.onFind) afterEntries(() => o.onFind(id));   /* 화면이 새 칸을 쌓을 수 있으니 찾기 칸의 기록을 걷은 뒤에 */
  };
  /* 답은 물은 차례로 오지 않는다 — turn 이 그새 바뀌었으면 옛 물음의 답이다 */
  const ask = () => {
    const my = ++turn, late = () => my !== turn;
    clearTimeout(waitTimer);
    clearTimeout(busyTimer);
    settled = false;
    busyTimer = setTimeout(() => { if (!late()) tell('찾는 중'); }, K.gkBusy);
    const over = fn => v => {
      if (late()) return;
      clearTimeout(busyTimer);
      settled = true;
      fn(v);
    };
    Promise.resolve(asked).then(o.find).then(over(found => {
      show(found || []);
      tell(...(rows.length ? [] : ['찾은 이슈 없음']));
      if (takeFirst && rows.length) take(rows[0][0]);
      takeFirst = false;
    }), over(() => {
      takeFirst = false;
      show([]);
      tell('못 찾았다 ', el('button', {type: 'button', class: 'gk-tool', onclick: () => { input.focus(); ask(); }}, '다시 찾기'));
    }));
  };
  const typed = () => {
    const q = input.value.trim();
    if (q === asked) return;
    asked = q;
    turn++;   /* 떠난 물음의 답은 버린다 */
    takeFirst = false;
    clearTimeout(waitTimer);
    clearTimeout(busyTimer);
    settled = !q;
    if (q) waitTimer = setTimeout(ask, K.findWait);
    else {
      show([]);
      tell();
    }
  };
  input.addEventListener('input', typed);
  input.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;   /* 한글을 짓는 중의 Enter 는 글자를 맺는 몫이다 */
    const step = {ArrowDown: 1, ArrowUp: -1}[e.key];
    if (step && rows.length) {
      e.preventDefault();
      at = (at + step + rows.length) % rows.length;
      mark();
    } else if (e.key === 'Enter' && asked) {
      e.preventDefault();
      if (settled) {
        if (rows.length) take(rows[at][0]);
        return;
      }
      takeFirst = true;   /* 답이 오기 전에 눌렀다 — 앞 물음의 줄이 아니라 이 물음의 첫 줄을 고른다 */
      ask();
    }
  });
  list.addEventListener('pointerdown', e => { if (e.pointerType === 'mouse') e.preventDefault(); });   /* 글 칸의 초점을 지킨다 */
  box.addEventListener('focusout', e => { if (!sheet && e.relatedTarget && !box.contains(e.relatedTarget)) setTimeout(close); });

  /* 폰 — 자판이 가린 만큼 올라선다 */
  const rise = () => {
    box.style.bottom = Math.max(0, W.innerHeight - view.height - view.offsetTop) + 'px';
    box.style.maxHeight = Math.min(520, view.height * .8) + 'px';
  };
  const close = () => {
    if (!isOpen()) return;
    const back = finder.opener;
    finder = null;
    turn++;
    clearTimeout(waitTimer);
    clearTimeout(busyTimer);
    if (sheet && view) for (const t of ['resize', 'scroll']) view.removeEventListener(t, rise);
    if (scrim) scrim.remove();
    box.remove();
    takeDown(layer);
    giveBack(box, back);
  };
  const isOpen = () => !!finder && finder.box === box, layer = {rank: FINDER, box, close};
  finder = {box, input, opener, close};
  if (sheet) {
    D.body.append(scrim, box);
    if (view) {
      for (const t of ['resize', 'scroll']) view.addEventListener(t, rise);
      rise();
    }
  } else frame.main.append(box);
  putUp(layer);
  input.focus();
}

/* ── 틀 ───────────────────────────────────────────────────────────── */
let frame = null;
GK.frame = (root, o) => {
  const live = el('div', {class: 'gk-live', id: 'gk-live', 'aria-live': 'polite'});
  /* `data-no-ptr` 는 폰 껍데기의 당겨서 새로고침을 끈다(web/sheet.js) */
  const host = el('div', {class: 'gk-stage', tabindex: '0', role: 'application', 'aria-label': o.label, 'data-no-ptr': true});
  const cap = el('div', {class: 'gk-cap'}), tools = el('div', {class: 'gk-tools'});
  const main = el('div', {class: 'gk-main'}, host, cap, tools, live);
  const hint = on => cap.toggleAttribute('data-off', !on);
  const below = (box, bare = false) => {
    main.toggleAttribute('data-bare', bare);
    const low = !tools.hidden && !GK.phone() && box.offsetLeft + box.offsetWidth + 8 > tools.offsetLeft, top = low ? tools.offsetTop + tools.offsetHeight + 8 : 0;
    main.toggleAttribute('data-bare', false);
    box.style.top = '';
    const rest = box.offsetTop;
    if (low) box.style.top = top + 'px';
    box.toggleAttribute('data-low', low);
    return low ? Math.max(0, top - rest) : 0;
  };
  const wholeButton = el('button', {type: 'button', class: 'gk-tool gk-whole', title: '전체 보기 (0)', hidden: true}, icon('crop_original'), '전체 보기');
  let wholeStage = null;
  /* 전체 맞춤의 1.3배를 넘게 다가가 있을 때만 선다 */
  const seeWhole = S => {
    if (S !== wholeStage) return;
    const hide = S.cam.k <= S.fitK * 1.3;
    if (wholeButton.hidden !== hide) wholeButton.hidden = hide;   /* 매 프레임 불린다 — 같은 값도 다시 쓰면 꼴을 다시 센다 */
  };
  const whole = (S, act) => {
    wholeStage = S;
    wholeButton.onclick = () => {
      if (act) act(); else S.fit();
      host.focus({preventScroll: true});
    };
    tools.prepend(wholeButton);
    seeWhole(S);
  };
  main.addEventListener('pointerdown', e => {
    if (!host.contains(e.target)) return;
    hint(false);
    if (finder) finder.close();
  }, true);
  host.addEventListener('wheel', () => hint(false), {passive: true});
  const reshape = () => {   /* 폰과 데스크톱 꼴이 바뀌었다(폴드, 눕히기) */
    if (finder) finder.close();
    pile.forEach(keepEntry);
    if (GK.card.k >= 0) GK.card(GK.card.k, cardOpt);
  };
  phoneQuery.addEventListener('change', reshape);
  lyingQuery.addEventListener('change', reshape);
  root.append(main);
  if (GK.state.get().c) hint(false);
  frame = {main, host, cap, tools, hint, below, whole, seeWhole, say: text => { live.textContent = text; }, find: () => openFinder(o)};
  return frame;
};

/* ── 고른 이슈의 카드 ─────────────────────────────────────────────── */
let card = null, cardOpt = null, cardLayer = null;
/* 폰: 아래로 밀어 닫기 */
function letSwipe() {
  let pull = null, swipedAt = -1e9;
  const drop = (e, dropped) => {
    if (!pull) return;
    const {on, y, t} = pull, dy = Math.max(0, e.clientY - y), speed = dy / Math.max(1, e.timeStamp - t);
    pull = null;
    card.removeAttribute('data-pull');
    card.style.transform = '';
    if (!on) return;
    swipedAt = performance.now();
    if (!dropped && (dy > card.offsetHeight * K.close || (speed > K.swipe && dy > K.full))) GK.card.close();
  };
  const cancel = e => drop(e, true);
  /* 민 손가락의 뒤따르는 누름이 단추를 누르지 않게 */
  card.addEventListener('click', e => {
    if (performance.now() - swipedAt >= 300) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  card.addEventListener('pointerdown', e => {
    if (e.wdStageEdge || !GK.phone() || pull) return;
    if (card.hasAttribute('data-scroll') && !e.target.closest('.gk-grab')) return;
    pull = {y: e.clientY, t: e.timeStamp, id: e.pointerId, on: false};
  });
  card.addEventListener('pointermove', e => {
    if (!pull || e.pointerId !== pull.id) return;
    const dy = e.clientY - pull.y;
    if (!pull.on && dy > K.slop) {
      pull.on = true;
      try { card.setPointerCapture(e.pointerId); } catch (_) { /* 이미 떨어진 손가락 */ }
      card.setAttribute('data-pull', '');
    }
    if (pull.on) card.style.transform = `translateY(${Math.max(0, dy - K.slop)}px)`;
  });
  /* 막지 않으면 크롬이 빠르게 민 손을 관성으로 보고, 그 뒤 1초 안의 첫 누름을 관성을 멈추는 것으로 삼켜 단추가 안 눌린다 */
  card.addEventListener('touchmove', e => { if (pull && pull.on && e.cancelable) e.preventDefault(); }, {passive: false});
  card.addEventListener('pointerup', e => drop(e, false));
  card.addEventListener('pointercancel', cancel);
}
function cardRows(k, o) {
  const rows = [], up = G.up(k), all = G.all(k), kids = G.kids(k), left = G.left(k);
  if (up) {
    const text = `#${up[0]} ${up[1]}`;
    rows.push(['어디서 나왔나', o.onPick ? el('button', {type: 'button', class: 'gk-pick', title: text, onclick: () => o.onPick(up[0])}, text) : text]);
  }
  if (all) {
    rows.push(['이어 생긴 이슈', el('span', {}, `모두 ${all}건` + (all > kids ? ` (바로 이어진 것 ${kids}건)` : ''),
      left > 0 && el('b', {class: 'gk-left'}, ` ${left}건 남음`))]);
  }
  if (G.items(k)) rows.push(['달린 이슈', G.items(k) + '건']);
  return [...rows, ...(o.rows || [])];
}
function fillCard(k, o, rows) {
  const end = G.end(k), word = G.word(k) + (end && end !== '완료' ? ' · ' + end : ''), done = G.done(k);
  card.replaceChildren(
    el('div', {class: 'gk-grab'}, el('span', {class: 'gk-grip'}), el('div', {class: 'gk-no'}, el('b', {}, '#' + k), stateBadge(G.state(k), word),
      el('button', {type: 'button', class: 'gk-tool', 'aria-label': '닫기', title: '닫기 (Esc)', onclick: () => GK.card.close()}, icon('close')))),
    el('h2', {}, G.title(k)),
    el('p', {class: 'gk-time'}, `${G.when(G.born(k))} 생김`, done != null ? `, ${G.when(done)} 끝남 (${G.span(k)})` : ` (${G.ago(G.born(k))})`));
  if (rows.length) card.append(el('dl', {class: 'gk-rows'}, ...rows.flatMap(r => [el('dt', {}, r[0]), el('dd', {}, r[1])])));
  card.append(el('a', {class: 'gk-go', href: GK.href(k)}, '이슈 열기'));
  if (o.links && o.links.length) {
    card.append(el('div', {class: 'gk-also'}, ...o.links.map(l => l.href ? el('a', {href: l.href}, l.label)
      : el('button', {type: 'button', onclick: l.onclick}, l.label))));
  }
}
const cardIsOpen = () => GK.card.k >= 0;
/* 폰에서는 콘솔의 ＋ 단추(.fabmain)가 카드의 오른쪽 아래 귀퉁이 위에 뜬다. 누를 것이 그 밑에 들면 카드 안쪽을 그만큼 비워 왼쪽에 세운다.
   눕힌 폰은 카드가 오른쪽에 높이 서니 닿으면 늘 비운다. 세운 폰은 누를 것이 정말 덮일 때와, 굴리면 어느 줄이든 그 밑을 지나는 긴 카드만 비운다.
   카드는 밀려 들어오는 중일 수 있어 카드의 네모 대신 붙어 설 자리(틀의 오른쪽 아래)로 잰다 */
const clearPlus = () => {
  card.style.paddingRight = '';
  const plus = GK.phone() && D.querySelector('.fabmain'), side = GK.side();
  let pad = '';
  if (plus) {
    const p = plus.getBoundingClientRect(), r = (frame ? frame.main : D.body).getBoundingClientRect(), now = card.getBoundingClientRect();
    const right = r.right - now.right, down = side ? r.top - now.top : r.bottom - now.bottom;   /* 지금 자리에서 설 자리까지 */
    const covers = (b, dx, dy) => p.width > 0 && p.left < b.right + dx && p.right > b.left + dx && p.top < b.bottom + dy && p.bottom > b.top + dy;
    const touched = side || card.scrollHeight > card.clientHeight + 1 ? covers({left: r.right - card.offsetWidth, right: r.right, top: r.top, bottom: r.bottom}, 0, 0)
      : [...card.querySelectorAll('a,button')].some(e => covers(e.getBoundingClientRect(), right, down));
    if (touched) pad = Math.ceil(r.right - p.left) + 8 + 'px';
  }
  card.style.paddingRight = pad;
  card.style.setProperty('--gk-clear', pad || '0px');   /* 손잡이와 머리는 비우지 않고 가운데를 지킨다(graphkit.css) */
  card.toggleAttribute('data-clear', !!pad);
};
GK.card = (k, o = {}) => {
  if (!(k >= 0)) {
    GK.card.close();
    return;
  }
  if (!card) {
    card = el('section', {class: 'gk-card', 'aria-label': '고른 이슈'});
    (frame ? frame.main : D.body).append(card);
    letSwipe();
    cardLayer = {rank: CARD, box: card, close: GK.card.close};
  }
  cardOpt = o;
  GK.card.k = k;
  if (frame) frame.hint(false);
  const rows = cardRows(k, o), S = o.stage;
  fillCard(k, o, rows);
  clearPlus();
  card.scrollTop = 0;
  void card.offsetWidth;   /* 닫힌 자리를 한 번 재게 해야 미끄러져 들어온다 */
  card.setAttribute('data-on', '');
  card.toggleAttribute('data-scroll', card.scrollHeight > card.clientHeight + 1);
  cardLayer.stay = o.stay;
  putUp(cardLayer);
  if (S) {
    S.setInsets(GK.side() ? {r: card.offsetWidth, b: 0} : {b: card.offsetHeight, r: 0});
    if (o.at && o.far) S.fly({x: o.at[0], y: o.at[1], k: o.k});
    else if (o.at) S.reveal(o.at);
  }
  if (frame) {
    const said = rows.map(([name, value]) => name + ' ' + (typeof value === 'string' ? value : value.textContent));
    frame.say([`#${k} ${G.title(k)}`, G.word(k), ...said].join(', '));
  }
};
GK.card.k = -1;
GK.card.close = () => {
  if (!cardIsOpen()) return;
  const o = cardOpt;
  GK.card.k = -1;
  cardOpt = null;
  card.removeAttribute('data-on');
  takeDown(cardLayer);
  giveBack(card, null);
  if (o.stage) o.stage.setInsets({r: 0, b: 0});
  if (frame) frame.say('');
  if (o.onClose) o.onClose();
};
})();
