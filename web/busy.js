/* 대화 화면의 「작업 중」 판정(이슈 #20026) — 순수 함수만 둔다. DOM·타이머·시계를 만지지 않고 부르는 쪽(`web/sessionchat.js` 의
   `look`)이 값을 다 준다. 서버는 사실(`data-sig`)만 싣고 판정은 여기서 한다 — 60초·600초 문턱은 새 조각 없이 시간만 흘러도
   넘어가 서버가 판정하면 화면이 늦는다. 글·문턱·모양의 정본은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 4절이다.
   시각과 길이는 모두 밀리초, 시각은 서버 시계다(`skew` 로 걷은 값). */
(function(){
'use strict';
var LIM = {sig: 60e3,                 /* 마지막 신호가 이 안이면 「나아가는 것을 봤다」 */
           bash: 600e3, tool: 120e3,  /* 도구가 시작한 때부터 */
           bg: 1800e3};               /* 백그라운드 셸 — 기다리는 쪽(본 세션이나 하위 작업)의 턴 끝부터 */
/* 서버는 안 바뀌어도 20초에 답한다(`WAIT_BUDGET_S`). ask 에 끊고 다시 묻고 lost 에 상태 모름, 탭에 돌아온 뒤 load 가 넘으면 불러오는
   중이다. 돌아온 뒤 상태 모름까지(5초)는 lost 에서 ask 를 뺀 값이라 따로 두지 않는다 */
var NET = {ask: 25e3, lost: 30e3, load: 1e3};
var TOOL_SHOW = 10e3;                 /* 도구 95% 가 9.2초 안에 끝난다 — 더 빨리 이름을 바꾸면 부제가 깜빡인다 */
var QUIET = '새 줄이 없다 — 연결은 이어져 있다';

function known(v){ return v !== null && v !== undefined; }
function later(a, b){ return !known(a) ? (known(b) ? b : null) : !known(b) ? a : Math.max(a, b); }
function limOf(name, L){ return name === 'Bash' ? L.bash : L.tool; }
function join(a, by){ return a.filter(Boolean).join(by || ' · '); }
/* 걸린 시간 — 소수 없이(1초마다 고치는 글이라 소수는 흔들리기만 한다) */
function sec(ms){
  var s = Math.max(0, Math.floor(ms / 1000)), m = Math.floor(s / 60), r = s % 60;
  return s < 60 ? s + '초' : m + '분' + (r ? ' ' + r + '초' : '');
}
/* 화면 시계와 서버 시계의 차이 — 받은 때에서 서버가 그린 때를 뺀다. 전송 시간은 늘 더해지기만 하므로 작은 쪽이 맞다(큰 쪽을 따르면
   초가 뒤로 간다). 2초 넘게 벌어지면 시계가 고쳐진 것이라 새 값을 쓴다 */
function skew(prev, local, server){
  var d = local - server;
  return prev === null || Math.abs(d - prev) > 2000 ? d : Math.min(prev, d);
}
/* 초를 세는 「지금」 — 확인이 끊기면 그 자리에서 선다(끊긴 때, 탭을 떠난 때, 마지막 응답에서 25초) */
function still(s){
  if (s.lost && known(s.lostT)) return s.lostT;
  return known(s.back) ? s.backT : Math.min(s.t, s.ok + NET.ask);
}

/* 자기 명령을 기다리며 턴을 닫은 하위 작업이 상한 안에 있나(이슈 #20124 판단 10) — 그동안 그 기록은 안 늘어 60초 신호로는 못 본다 */
function waits(bg, t, L){ return (bg || []).some(function(x){ return x.kind === 'agent' && known(x.wait) && t - x.wait < L.bg; }); }

/* s = 서버 신호 `data-sig`(kind, sub, row, turn, ended, tools, subs, ref, bg, held)에 화면이 아는 것을 더한 것 — bgs 도는 작업의 요약
     (`WDTalkBg.sum(bg)`, 없거나 모르면 null — 그때는 이름 없는 글이다),
     t 지금, ok 응답을 기다리기 시작한 때(대개 마지막 응답), lost 끊겼다(그때 lostT), back 탭에 돌아온 뒤 지난 밀리초(응답이 오면
     null)와 떠난 때 backT, card 지금 줄 자리에 질문 카드가 섰다(늦은 카드는 kind 가 card 가 아니다), text 서버가 그린 지금 글.
   돌려주는 것 — kind 판정한 종류(끊김·불러오는 중·카드가 이긴 뒤의 값), w·wt 첫 낱말과 거기 붙는 시간, rest 부제의 뒤 글, d·ds 데스크톱
     설명과 시간(d 가 비고 tool 이 있으면 도구 이름과 명령), tail 흐름 끝 글, ph 글 칸 안내(빈 글이면 지금 안내 그대로), tone 색,
     bgw 이름을 아는 작업을 기다린다(흐름 끝은 글 대신 「기다리는 중 · 이름」 단추라 tail 이 빈다), held 턴을 끝냈고 다음 회차가
     보류다(이슈 #20467 — 일하는 세션이 아니지만 지금 줄은 이 판정의 글을 쓴다).
   모양 shape — prog(점과 테: 60초 안에 나아가는 것을 봤다), alive(찬 점: 살아 있다는 답은 왔다), open(빈 고리: 확인하지 못한다),
     me(호박: 내가 답할 것), rest(흐린 점), 빈 글(점 없음).
   move 되풀이 움직임, left 그 움직임이 저절로 서야 할 때까지 남은 밀리초, beat 응답이 올 때 한 번 번진다,
     turn 턴이 도는 중이다(`busy` 이고 턴이 안 끝났고 — 조용함도 든다 — 멈추는·끄는 중이 아니다). 조수 대화의 보내기가 이것일 때만
     「보내는 때」 메뉴를 연다(이슈 #20111 시안 6절 첫 표) — 끊겼거나 모르면 거짓이라 메뉴 없이 바로 나간다 */
function judge(s, lim){
  var L = lim || LIM, net = s.t - s.ok, k = s.kind, returned = known(s.back);
  var o = {kind: k, w: '', wt: '', rest: '', d: '', ds: '', tail: '', ph: '', tone: '', shape: '', tool: null,
           work: false, held: false, turn: false, bgw: false, quiet: false, lost: false, late: false, move: false, beat: false, left: 0};
  function set(w, shape, tone, d){ o.w = w; o.shape = shape; o.tone = tone; o.d = d || s.text || ''; return o; }
  if (s.lost || (returned ? s.back >= NET.lost - NET.ask : net >= NET.lost)) {
    o.kind = 'unknown'; o.lost = true; o.ph = '상태를 모른 채 보낸다';
    return set('상태 모름', 'open', '', '새 줄을 못 받았다 — 다시 받는 중. 보내기는 된다');
  }
  if (k === 'none') return o;
  if (k === 'loading' || (returned && s.back >= NET.load)) { o.kind = 'loading'; return set('불러오는 중', 'open', '', '기록과 상태를 받는 중'); }
  if (k === 'perm') { o.rest = '권한 요청'; return set('답 기다림', 'me', 'warn', '권한 요청'); }
  if (k === 'card' || s.card) { o.kind = 'card'; return set('답 기다림', 'me', 'warn', '질문 카드'); }
  if (k === 'perm_term') { o.rest = '권한 요청'; return set('나를 기다림', 'me', 'warn'); }
  if (k === 'wait' || k === 'ask' || k === 'held') return set('나를 기다림', 'me', 'warn');
  if (k === 'still') return set('막힘', 'me', 'warn');       /* 묻지 않고 멈췄다(이슈 #20698) */
  /* 계정 한도·로그인 끊김(이슈 #20290 시안 나3) — 판정이 실리면(`lim`, 서버 `sessionchat.limit_sig`) 「계정 한도 · 00:00 깨움」. 관제소가
     깨우는 갈래는 흐린 점, 사람 몫은 호박. 한도로 끝난 세션(`gone`)도 같다 — 「종료됨」이 아니라 깨울 때가 말한다 */
  if (s.lim && (k === 'limit' || k === 'gone')) { o.rest = s.lim.rest || ''; return set(s.lim.w, s.lim.me ? 'me' : 'rest', s.lim.me ? 'warn' : ''); }
  if (k === 'limit') return set('계정 한도', 'me', 'warn');
  if (k === 'merge' || k === 'push' || k === 'peer')
    return set(join([s.ref, k === 'merge' ? '머지 기다림' : k === 'push' ? 'push 기다림' : '세션 기다림'], ' '), 'rest', '');
  /* 새 세션으로 넘기는 중·띄우기 실패(이슈 #20300 판단 34) — 폰 부제만 쓴다. 일하는 세션이 아니다(`work` 거짓) — 지금 줄은 서버가 그린
     단계 글(「n회차를 끄는 중」)이 그대로이고, 도는 아이콘은 그 줄 몫이다 */
  if (k === 'frelay') return set('새 세션으로 넘기는 중', 'alive', 'ok');
  if (k === 'frelay_fail') return set('띄울 차례', 'rest', '');
  /* 끝내고 다음 회차에 넘긴 세션(이슈 #20467) — 이슈가 다음 회차를 붙들어 두었고(`held`, 서버 `sessionchat.held_why`) 본 세션의 턴이
     닫혔으면 「끝남」이다. 남은 백그라운드 작업이 등록부를 busy·shell 로 붙들어도 「아래 작업이 끝나기를 기다리는 중」이라 하지 않는다 —
     그 결과를 받을 회차는 이미 끝났고, 사람이 기다리는 줄 알고 글을 보내면 끝난 세션이 맥락을 통째 다시 읽는다. 멈추는·끄는 중과
     멈춤(`sub`)은 사람이 한 일이라 그 글이 이긴다. 데스크톱 지금 줄도 이 판정을 쓴다(`held` — 서버 글로 돌아가지 않게) */
  if (s.held && !s.sub && (k === 'idle' || k === 'shell' || (k === 'busy' && known(s.ended) && !(known(s.turn) && s.turn > s.ended)))) {
    o.held = true; o.rest = '다음 회차 보류: ' + s.held; o.ph = '보내면 이 세션이 다시 깨어난다 — 다음 회차는 관제소가 띄운다';
    if (known(s.ended)) o.ds = '끝난 지 ' + sec(still(s) - s.ended);
    return set('끝남', 'rest', '', o.rest);
  }
  if ((k === 'idle' || k === 'gone') && s.word) return set(s.word, 'rest', '');     // 쉬는 일반 대화(이슈 #20544) — 「답을 마침」·「멈춤」
  if (k === 'idle') return set('쉬는 중', 'rest', '');
  if (k === 'gone') return set('종료됨', 'rest', '');
  var launch = k === 'waking' ? '깨우는 중' : k === 'relay' ? '다음 회차 뜨는 중' : '';
  if (k !== 'busy' && k !== 'shell' && !launch) return set('상태 모름', 'open', '');        /* unknown·new */

  /* 여기부터 일하는 세션 — 무엇을 기다리나, 어디서부터 세나(4.3) */
  var t = still(s), name = '', dur = null, alive = false, old = null;
  /* 턴이 끝났나 — 등록부는 하위 작업이 도는 동안 busy 로 남는다. 끝난 뒤에 시작한 턴이 있으면 새 턴이다(그 첫 줄이 아직 안 쓰였다).
     뜨는 중인 세션의 `ended` 는 앞 회차 것이라 안 본다(시작은 `row` 로 온다) */
  var done = k === 'shell' || (!launch && known(s.ended) && !(known(s.turn) && s.turn > s.ended));
  /* 본 세션의 마지막 신호 — 턴 시작도 신호다. 안 세면 오래 쉰 세션에 글을 보낸 직후 첫 줄이 쓰일 때까지 「조용함 1시간」이 선다 */
  var sig = done && known(s.ended) ? s.ended : later(s.row, s.turn), age = known(sig) ? t - sig : null;
  if (!done) (s.tools || []).forEach(function(x){                /* 도구가 여럿이면 가장 오래 도는 것 */
    var t0 = known(x.t0) ? x.t0 : known(sig) ? sig : t;
    if (!old || t0 < old.t0) old = {id: x.id, name: x.name, t0: t0};
  });
  var sub = s.subs && (done || (old ? /^(Agent|TaskOutput)$/.test(old.name) : age === null || age >= L.sig)) ? s.subs : null;
  if (sub) old = null;
  o.work = true; o.tool = old;
  o.turn = k === 'busy' && !done && s.sub !== 'stop' && s.sub !== 'kill';
  if (done) o.ph = s.hold ? '보내면 ' + s.hold + '초 뒤 읽는다' : '보내면 바로 읽는다';      /* `hold` 보내기 취소 시간(이슈 #20705) */
  if (sub) {                                                     /* 하위 작업 기록이 신호다(여럿이면 서버가 가장 최근에 쓴 것을 싣는다) */
    name = '하위 작업'; dur = age; age = t - sub.sig;
    alive = (!!sub.tool && known(sub.tool.t0) && t - sub.tool.t0 < limOf(sub.tool.name, L)) || waits(s.bg, t, L);
    o.d = '하위 작업 ' + sub.n + '개를 기다리는 중';
  } else if (k === 'shell') {
    name = '백그라운드 작업'; dur = age; alive = age < L.bg;
    o.d = '백그라운드 작업이 끝나기를 기다리는 중';
  } else if (launch) {
    dur = age; o.d = s.text || '';
  } else if (old) {
    dur = t - old.t0; alive = dur < limOf(old.name, L);
    name = dur >= TOOL_SHOW ? old.name : '';
  } else o.d = '생각하는 중 — 다음 도구나 답을 쓴다';
  o.tail = old ? '' : sub || k === 'shell' || launch ? o.d : '생각하는 중';

  /* 신호 시각을 모르면(기록도 턴 시작도 없다) 살아 있다는 답만 안다 — 나아간다고도 조용하다고도 말하지 않는다 */
  var shape = age === null ? 'alive' : age < L.sig ? 'prog' : alive ? 'alive' : 'open';
  var turn = k === 'busy' && !done && known(s.turn) ? sec(t - s.turn) : '', turns = turn ? '턴 ' + turn : '';
  var took = dur === null ? '' : sec(dur), what = join([name, took], ' ');
  /* 기다리는 작업의 이름을 안다(이슈 #20124 판단 2·8) — 시간은 하나뿐일 때 그 작업이 돈 시간이고, 턴 끝에서 센 것은 「기다린 지」다 */
  var g = sub || k === 'shell' ? s.bgs : null;
  if (g) {
    o.bgw = true; o.d = '아래 작업이 끝나기를 기다리는 중'; o.tail = '';
    o.rest = g.n > 1 ? g.cnt : g.noun + ' ' + sec(t - g.first.t0);
    o.ds = took ? '기다린 지 ' + took : '';
  }
  o.late = returned || net >= NET.ask;
  if (shape === 'open') {                                        /* 첫 낱말을 바꾼다 — 선 세션이 「작업 중」으로 읽히지 않게 */
    o.w = '조용함'; o.tone = 'ink'; o.shape = 'open'; o.quiet = true; o.ph = '세션이 움직이면 읽는다';
    if (old) { o.rest = what; o.ds = join([took, turns]); return o; }
    if (g) { if (g.n > 1) o.wt = sec(age); return o; }           /* 하나면 시간이 이미 하나 섰다 */
    o.d = o.tail = QUIET;
    if (k === 'shell' && !sub) { o.rest = o.ds = what; return o; }
    o.wt = sec(age); o.rest = name; o.ds = join([o.wt, turns]);
    return o;
  }
  o.w = launch || {stop: '멈추는 중', kill: '끄는 중'}[s.sub] || '작업 중';
  if (k === 'busy' && s.sub && s.text) o.d = s.text;             /* 멈추는 중의 글은 언제 서는지를 말한다 */
  o.tone = 'ok';
  o.shape = o.late && shape === 'prog' ? 'alive' : shape;
  if (!g) {
    o.rest = name ? what : launch ? took : turn;
    o.ds = old ? join([took, turns]) : name ? join([what, turns]) : turns || o.rest;
  }
  o.move = shape === 'prog' && !o.late;
  o.beat = shape === 'alive' && !o.late;
  /* 신호로만 센다 — 응답 25초까지 넣으면 안 바뀐 응답(304)마다 끝나는 때가 늘어 움직임을 고쳐 걸고, 그때마다 스타일을 다시 계산한다.
     응답이 끊긴 것은 25초에 1초 주기가 보고 세운다(`late`) */
  if (o.move) o.left = Math.max(0, L.sig - age);
  return o;
}
/* 폰 부제 — [첫 낱말(과 거기 붙는 시간), 나머지, 컨텍스트]. 첫 낱말만 굵고 색이 있고, 컨텍스트는 자리가 모자라면 통째로 빠져서 나눠
   준다(판단 20). 상태를 모르는 동안은 번호만 잇는다 */
function subtitle(o, iid, ctx, place){     // place — 일반 대화(이슈 #20544)는 번호 대신 폴더를 말한다
  var blind = o.w === '상태 모름' || o.kind === 'loading';
  return [join([o.w, o.wt], ' '), join([o.rest, place || (iid ? '#' + iid : '')]), blind ? '' : ctx || ''];
}
/* 점 클래스 — `stand` 는 움직이지 않는 자리(움직임 줄이기, 다른 자리가 움직이는 동안의 머리 점)라 점과 테를 선 채로 둔다 */
function mkCls(o, stand){
  return join(['mk', o.tone, o.shape === 'open' ? 'open' : '', o.shape === 'prog' && stand ? 'ring' : '', o.shape ? '' : 'no'], ' ');
}
window.WDBusy = {LIM: LIM, NET: NET, sec: sec, skew: skew, still: still, judge: judge, subtitle: subtitle, mkCls: mkCls};
})();
