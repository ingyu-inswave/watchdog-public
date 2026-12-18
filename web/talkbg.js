/* 대화 화면의 백그라운드 작업(이슈 #20124, `window.WDTalkBg`, 시험: tests/test_talkbg_js.py) — 앞은 도는 작업 목록의 차례, 세기, 글, 줄의 속을
   짓는 순수 함수이고 뒤는 줄을 누르면 열리는 판(목록과 상세)이다. 줄을 세우고 걷는 것은 `web/sessionchat.js` `bgSync` 다. 글과 규칙의 정본은
   `specs/2026-12-08-bg-tasks-20124-mockups/decisions.md` 와 같은 폴더 `src/model.js` 다.

   항목 x = 서버 `bgtasks.running` 의 item(`data-sig` 의 `bg`): id, kind, name, mono, brief(설명이 있을 때 명령에서 지은 이름), t0, by(띄운
   하위 작업의 id), byname, type, doing(하위 작업이 도는 도구), wait(자기 작업을 기다리며 닫은 턴의 끝). 시각은 서버 시계의 밀리초다.
   서버 목록에는 도는 것만 있다. 열린 판이 쥔 끝난 항목에는 `end` 가 있다 — `data-sig` 의 `ends` 값 {status, code, at} 그대로이고, 세션이
   꺼졌으면 status 가 'gone', 끝난 꼴을 아직 못 읽었으면 빈 객체다. 글은 글자 그대로라 HTML 에 넣는 쪽이 이스케이프한다(`tailHtml`·
   `lineHtml` 은 스스로 한다). */
(function(){
'use strict';
var sec = window.WDBusy.sec;
/* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
function icon(n, c){ return '<span class="msr' + (c ? ' ' + c : '') + '" aria-hidden="true">' + n + '</span>'; }
/* 상태 점 — `web/sessionchat.js` 의 `MARK` 와 같은 꼴이고 모양 클래스는 거기(`marks`)가 단다 */
var MARK = '<i class="mk" aria-hidden="true"></i>';
var UP = icon('expand_less', 'up');                                /* 위로 열린다 — 열려 있으면 CSS 가 뒤집는다 */
var KIND = {shell: '명령', monitor: '지켜보기', agent: '하위 작업', other: '그 밖의 작업'};
var ICON = {shell: icon('build'), monitor: icon('radar'), agent: icon('group'), other: icon('hourglass_top')};
/* 하위 작업이 기다리는 것 하나 */
var BELOW = {shell: '아래 명령을', monitor: '아래 지켜보기를', agent: '아래 하위 작업을', other: '아래 작업을'};
/* 끝난 꼴(판단 11) — [행의 글, 그림, 색, 상세의 글] */
var ENDS = {completed: ['끝남', icon('check'), 'ok', '끝났다'],
            failed: ['오류로 끝남', icon('report_problem'), 'bad', '오류로 끝났다'],
            stopped: ['중단됨', icon('stop_circle'), '', '중단됐다'],
            gone: ['세션과 함께 꺼짐', icon('stop_circle'), '', '세션이 꺼져서 결과를 모른다']};
ENDS.killed = ENDS.stopped;

function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
function known(v){ return v !== null && v !== undefined; }
function of(map, x){ return map[x.kind] || map.other; }           /* 모르는 종류도 빼지 않는다(판단 27) */
function live(items){ return items.filter(function(x){ return !x.end; }); }

/* 목록 차례(판단 9) → [{x, dep}] — 나중에 시작한 것부터, 하위 작업이 띄운 것은 그 바로 아래(dep 1). 띄운 하위 작업이 목록에 없으면 제
   차례로 선다 */
function order(items){
  var has = {}, out = [];
  items.forEach(function(x){ has[x.id] = 1; });
  function put(list, dep){
    list.sort(function(a, b){ return b.t0 - a.t0; }).forEach(function(x){
      out.push({x: x, dep: dep});
      put(items.filter(function(y){ return y.by === x.id; }), 1);
    });
  }
  put(items.filter(function(x){ return !x.by || !has[x.by]; }), 0);
  return out;
}
/* 세션이 기다리는 것(판단 5) — 산 하위 작업이 띄운 것은 그 하위 작업의 몫이고, 하위 작업이 끝나면 세션의 몫이다 */
function tops(items){ return order(live(items)).filter(function(r){ return !r.dep; }).map(function(r){ return r.x; }); }
function noun(tp){ return tp.every(function(x){ return x.kind === 'agent'; }) ? KIND.agent : '백그라운드 작업'; }
/* 줄에 서는 그림 — 종류가 하나면 그 종류, 섞였으면 모래시계(판단 8) */
function lineIcon(tp){ return tp.length && tp.every(function(x){ return x.kind === tp[0].kind; }) ? of(ICON, tp[0]) : ICON.other; }

/* 하위 작업이 지금 하는 일(판단 10) — 기다림은 서버가 턴 끝(`wait`)을 준 때뿐이다. 띄운 작업이 살아 있어도 턴이 안 끝났으면 생각하는 중 */
function doing(x, items){
  if (x.doing) return x.doing;
  var own = known(x.wait) ? live(items).filter(function(y){ return y.by === x.id; }) : [];
  return !own.length ? '생각하는 중' : (own.length > 1 ? '아래 작업 ' + own.length + '개를' : of(BELOW, own[0])) + ' 기다리는 중';
}
/* 끝난 꼴의 글 — 중단한 것의 종료 코드는 신호 번호라 안 말한다. 꼴을 모르면 성공을 뜻하는 그림을 안 단다 */
function endOf(end){
  var st = end && end.status, e = ENDS[st] || ['끝남', '', '', '끝났다'];
  var c = end && known(end.code) && e !== ENDS.stopped ? '(코드 ' + end.code + ')' : '';
  return {w: e[0] + c, ic: e[1], tone: e[2], say: e[3] + c};
}
/* 행 둘째 줄 — 종류와 하는 일 */
function meta(x, items){
  var what = x.end ? endOf(x.end).w
    : x.kind === 'agent' ? doing(x, items)
    : x.by ? (live(items).some(function(y){ return y.id === x.by; }) ? '하위 작업이 띄움' : '끝난 하위 작업이 띄움')
    : x.brief;
  return of(KIND, x) + (what ? ' · ' + what : '');
}
function ago(ms){ return ms < 5000 ? '방금' : sec(ms) + ' 전'; }
/* 줄과 판정(`WDBusy.judge` 의 `s.bgs`)이 쓰는 요약 — 도는 것이 없거나 목록을 모르면(`data-sig` 에 `bg` 가 없다) null */
function sum(items){
  var tp = tops(items || []), n = tp.length, w = noun(tp);
  return n ? {n: n, noun: w, cnt: w + ' ' + n + '개', first: tp[0], more: n > 1 ? '외 ' + (n - 1) + '개' : '', ic: lineIcon(tp)} : null;
}
/* 폰 끝줄 단추의 속(판단 1·3) — 기다리는 중이면 세션의 점, 아니면 종류 그림. 이름만 줄고 「외 N개」와 화살표는 안 잘린다(CSS) */
function tailHtml(g, wait){
  return '<span class="ic">' + (wait ? MARK : g.ic) + '</span><span class="ld">' + (wait ? '기다리는 중' : '백그라운드') + ' ·</span><span class="nm'
    + (g.first.mono ? ' mono' : '') + '">' + esc(g.first.name) + '</span>' + (g.more ? '<span class="more">' + g.more + '</span>' : '') + UP;
}
/* 데스크톱 작업 줄의 속(판단 8) — 이름 전부를 쉼표로, 하나뿐이면 돈 시간(`t` 는 서버 시계). 초는 화면 읽기가 읽지 않는다 */
function lineHtml(g, tp, t){
  return '<span class="ic">' + g.ic + '</span><span class="n">' + (g.n > 1 ? g.cnt : g.noun) + '</span><span class="nm">'
    + tp.map(function(x){ return x.mono ? '<span class="mono">' + esc(x.name) + '</span>' : esc(x.name); }).join(', ')
    + '</span><span class="tm" aria-hidden="true">' + (g.n > 1 ? '' : sec(t - g.first.t0)) + '</span>' + UP;
}

/* ── 판 — 작업 목록과 작업 하나의 상세(판단 6·7·9·11~16·23~27) ────────────────────────────────────────────────────────────────
   줄 단추(`[data-bgo]`)를 누르면 열린다. 폰은 셸 시트(`esqSheet`, 대화 뿌리 밖), 셸 시트가 안 서는 창은 뿌리의 `.tk-bgp` 다. 목록은 흐름 신호로만
   그리고, 명령 전문과 출력은 상세를 열 때 `talk/task` 로 받는다. 판이 쥔 것은 여는 때의 세션(`sid`) 것이고 닫으면 버린다.
   P = {root, sid, n 회차 글, sheet 셸 시트인가, el 뜬 칸, btn 연 단추, items 쥔 작업(끝난 것은 `end` 와 선 시각 `t1`), ord 차례 [번호, 들임],
        t 초를 세는 때, lost 끊김, gone 세션 꺼짐, moved 넘어간 회차 글, v 열린 상세(목록이면 null), from 목록으로 돌아갈 행과 굴린 자리,
        step 상세 몫의 기록 칸을 쌓았다, leaving 뒤로 가기를 불렀고 아직 안 왔다, closing 그것이 오면 닫는다}
   v = {id, back 목록으로 갈 수 있다, d 받은 상세, ver 다음에 실을 판 표시, st '' 받음·blank(0.3초까지)·load·err, fails 잇단 실패, all·say·prompt
        펴기, busy 가는 요청, tm 다음 물음, done 끝난 응답을 받아 멈췄다(그때의 목록 seen·신호의 끝 sk), stick 출력 끝을 따라간다, top 출력의
        굴린 자리, ctop 편 명령의 굴린 자리, rose 명령을 펴면서 시트를 올렸다} */
var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)', SHEETQ = '(max-width:1179px) and (pointer:coarse)';
var WAIT = {poll: 2000, fail: 5000, cut: 8000, load: 300}, LINE = 18;       /* LINE 은 명령과 출력의 줄 높이(CSS `.tk-bg pre`) */
var cur = null, P = null, downIn = false;

function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
function each(el, s, f){ Array.prototype.forEach.call(el && el.querySelectorAll ? el.querySelectorAll(s) : [], f); }
function join(a){ return a.filter(Boolean).join(' · '); }
function hm(t){ var d = new Date(t); return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2); }
function mq(q){ try { return !!(window.matchMedia && window.matchMedia(q).matches); } catch (x) { return false; } }
function sheetOk(){ return mq(SHEETQ) && !!window.esqSheet; }
function focus(el){ if (el && el.focus) try { el.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ } }
function host(){ return q1(P.sheet ? document.querySelector('.sheet') : P.el, '.tk-bg'); }
function find(id){ return P.items.filter(function(x){ return x.id === id; })[0]; }
function byKey(el, k){ var r = null; each(el, '[data-bf]', function(x){ if (!r && x.getAttribute('data-bf') === k) r = x; }); return r; }
/* 글 하나만 바뀌는 자리 — `put` 은 이 속만 고친다 */
function lv(t, tag, at){ return '<' + (tag || 'span') + ' data-lv' + (at || '') + '>' + t + '</' + (tag || 'span') + '>'; }

/* 바뀐 것만 고친다 — 글 자리(`data-lv`: 초, 하는 일, 한 말, 도구, 출력)만 다르면 그 속만 고쳐 누르던 단추와 고른 글이 남는다.
   아니면 통째로 갈고 초점을 같은 손잡이(`data-bf`)로 돌린다. 통째로 갈았으면 참 */
function put(el, h){
  var vals = [], k = h.replace(/(<\w+ data-lv[^>]*>)([^<]*)/g, function(_, a, t){ vals.push(t); return a; }), same = el.wdK === k;
  var a = document.activeElement, f = !same && a && el.contains(a) ? a.getAttribute('data-bf') : '';
  if (!same) { el.innerHTML = h; el.wdK = k; }
  Array.prototype.forEach.call(el.querySelectorAll('[data-lv]'), function(n, i){
    if (same && n.wdV !== vals[i]) n.innerHTML = vals[i];
    n.wdV = vals[i];
  });
  if (f) focus(byKey(el, f) || byKey(host(), 'title'));
  return !same;
}

/* 판을 그리는 글 */
function stopAt(x){ return known(x.end.at) ? x.end.at : x.t1; }
function dur(x){ return sec((x.end ? stopAt(x) : P.t) - x.t0); }
function rowHtml(x, dep){
  var e = x.end ? endOf(x.end) : null;
  return '<button type="button" class="bg-row' + (dep ? ' dep' : '') + (e ? ' gone' + (e.tone ? ' t-' + e.tone : '') : '') + '" data-bf="i:' + esc(x.id) + '">'
    + (e && e.ic ? e.ic : of(ICON, x)) + '<span class="tx"><span class="t1' + (x.mono ? ' mono' : '') + '">' + esc(x.name) + '</span>'
    + lv(esc(meta(x, P.items)), 'span', ' class="t2"') + '</span>' + lv(dur(x), 'span', ' class="tm"') + icon('chevron_right', 'go') + '</button>';
}
function title(h, mono){ return '<h2 tabindex="-1" data-bf="title"' + (mono ? ' class="mono"' : '') + '>' + h + '</h2>'; }
var SHUT = '<button type="button" class="ml-x" data-bf="close" aria-label="닫기" title="닫기">' + icon('close') + '</button>';
var BACK = '<button type="button" class="ml-x" data-bf="list" aria-label="목록으로" title="목록으로">' + icon('chevron_left') + '</button>';
/* 목록 머리 — 줄에 적힌 수와 행 수의 차이를 여기서 말한다(판단 5) */
function listHead(){
  var g = sum(P.items), n = live(P.items).length, dep = n - (g ? g.n : 0), gone = P.items.length - n;
  var more = join([dep ? '그 밖에 하위 작업이 띄운 것 ' + dep + '개' : '', gone ? '끝난 것 ' + gone + '개' : '']);
  return title((g ? g.cnt : '백그라운드 작업') + (more ? '<small>' + more + '</small>' : '')) + SHUT;
}
/* 시간이 선 까닭 — 이름과 받아 둔 출력은 남는다(판단 18·26) */
function noteHtml(){
  var m = P.lost ? [icon('sync'), '새 줄을 못 받았다 — 다시 받는 중']
    : P.moved ? [icon('swap_horiz'), esc(P.moved) + '로 넘어갔다. 여기는 ' + esc(P.n || '앞 회차') + '의 작업이다.']
    : P.gone ? [icon('stop_circle'), '세션이 꺼졌다. 이 작업들의 결과는 모른다.'] : null;
  return m ? '<div class="bg-note">' + m[0] + '<span>' + m[1] + '</span></div>' : '';
}
function metaHtml(x){
  var own = x.by && live(P.items).filter(function(y){ return y.id === x.by; })[0], was = x.by && !own ? x.byname : '';
  return '<div class="bg-mt"><span>' + join([of(KIND, x) + (x.type ? '(' + esc(x.type.split(':').pop()) + ')' : ''), hm(x.t0) + ' 시작']) + ' ·</span>' + lv(dur(x), 'b')
    + (own ? '<button type="button" class="bg-own" data-bf="i:' + esc(own.id) + '"><span>' + esc(own.name) + ' 하위 작업이 띄움</span></button>'
       : was ? '<span class="bg-was">' + esc(was) + '(끝난 하위 작업)이 띄움</span>' : '') + '</div>';
}
function endHtml(x){
  var e = x.end ? endOf(x.end) : null;
  return e ? '<div class="bg-end' + (e.tone ? ' t-' + e.tone : '') + '">' + e.ic + '<span>' + e.say + (x.end.status === 'gone' ? '.' : '. 결과는 대화에 이어진다.') + '</span></div>' : '';
}
function no(t, b){ return '<div class="bg-no"><span>' + t + '</span>' + (b || '') + '</div>'; }
function lab(h, r){ return '<div class="lab"><span>' + h + '</span>' + r + '</div>'; }
function unfold(k, on){ return '<button type="button" class="lk r" data-bf="' + k + '" aria-expanded="' + !!on + '">' + (on ? '접기' : '다 보기') + '</button>'; }
/* 명령과 출력(하위 작업이면 네 절)은 요청 하나로 함께 온다 — 받는 중과 실패도 하나로 선다(판단 23) */
function bodyHtml(x, v){
  var st = dead(x) && !v.busy ? 'err' : v.st;                     /* 꺼진 세션의 것은 받을 길이 없다 */
  if (!v.d) return st === 'blank' ? '' : st === 'load' ? no('내용을 받는 중')
    : no('내용을 못 받았다', dead(x) ? '' : '<button type="button" class="ml-b" data-bf="retry" data-keep-label="next">' + icon('refresh') + '다시 받기</button>');
  return '<div class="bg-card">' + (v.d.cmd ? '<div class="bg-in' + (v.all ? ' all' : '') + '">' + lab('명령', unfold('all', v.all))
      + (v.all ? '<pre tabindex="0" data-bf="cmd">' : '<pre class="cl">') + esc(v.d.cmd) + '</pre></div>' : '')
    + '<div class="bg-res">' + lab('출력', lv(lastHtml(x, v), 'span', ' class="r"')) + outHtml(x, v.d) + '</div></div>';
}
/* 출력 이름표 오른쪽 — 마지막으로 출력이 붙은 때(파일 시각)와 잘림. 두 번 잇달아 못 받으면 그 자리가 말한다(판단 12·25) */
function lastHtml(x, v){
  var o = v.d.out;
  if (v.fails > 1 && !dead(x)) return '새 출력을 못 받았다 — 다시 받는 중';
  return o && o.text ? join([o.cut ? '끝 ' + o.text.split('\n').length + '줄' : '', '마지막 출력 ' + (x.end ? hm(o.mt) : ago(P.t - o.mt))]) : '';
}
function outHtml(x, d){
  if (!d.out) return no('출력 파일이 이 컴퓨터에 없다. 다른 컴퓨터에서 도는 세션이거나 파일이 지워졌다.');
  if (d.out.text) return '<div class="bg-out" tabindex="0" role="log" aria-live="off" aria-label="출력" data-bf="out">' + lv(esc(d.out.text), 'pre') + '</div>';
  return no(d.to ? '명령이 출력을 ' + esc(d.to) + ' 파일로 보내서 여기에는 안 나온다.'
    : x.end && x.end.status !== 'gone' ? '출력 없이 끝났다.' : '아직 출력이 없다. 시작한 지 ' + lv(dur(x)) + '.');
}
function fold(h, t, n, k, v){
  return '<div class="bg-sec">' + lab(h, unfold(k, v[k])) + lv(esc(t), 'p', v[k] ? '' : ' class="cl" style="--n:' + n + '"') + '</div>';
}
/* 하위 작업 본문의 네 절 — 절마다 따로 그려 한 절의 꼴이 바뀌어도(도구 줄 수, 새로 한 말) 다른 절의 고른 글과 단추가 남는다 */
var SECS = '<div data-bp></div><div data-bp></div><div data-bp></div><div data-bp></div>';
function agentHtml(x, v, a){
  var own = live(P.items).filter(function(y){ return y.by === x.id; }), h = '';
  if (!x.end) {
    var does = a.doing || doing({id: x.id, wait: a.wait}, P.items).replace(/^아래 /, '');       /* 기다리는 것이 바로 밑에 행으로 선다 */
    h = '<div class="bg-sec bg-now">' + lab('지금', lv(v.fails > 1 && !dead(x) ? '새 내용을 못 받았다 — 다시 받는 중' : '마지막 움직임 ' + ago(P.t - a.mt), 'span', ' class="r"'))
      + lv(esc(does), 'p') + own.map(function(y){ return rowHtml(y, 0); }).join('') + '</div>';
  }
  return [h, a.say ? fold('마지막에 한 말', a.say, 8, 'say', v) : '', a.recent.length ? '<div class="bg-sec"><h3>최근 도구</h3>' + a.recent.map(function(r){
    return '<div class="bg-tl">' + icon('build') + '<span>' + lv(esc(r[0]), 'b') + ' ' + lv(esc(r[1])) + '</span>' + lv(known(r[2]) ? hm(r[2]) : '') + '</div>';
  }).join('') + '</div>' : '', a.prompt ? fold('맡긴 글', a.prompt, 4, 'prompt', v) : ''];
}

/* 빈 칸들을 세우고 `paint` 가 채운다. 셸 시트는 명령을 펴면 92% 로 올리고(`full`) 접으면 내린다. 사람이 이미 끌어 올린 시트면
   `full` 을 안 싣는다 — 실으면 셸 시트가 제가 올린 것으로 알고 접을 때 내린다 */
function frame(){
  var v = P.v;
  return '<div class="tk-ml tk-bg"><div class="ml-sh' + (!v ? ' ls' : v.back ? ' bk' : '') + '" data-bh></div><div role="status" data-bn></div>'
    + (v ? '<div data-bm></div><div role="status" data-be></div><div class="' + (find(v.id).kind === 'agent' ? 'ml-body' : 'bg-bd') + '" data-bd></div>'
         : '<div class="ml-body" data-br></div>') + '</div>';
}
function draw(){
  if (P.sheet) window.esqSheet.swap(frame(), {full: !!(P.v && P.v.all && P.v.rose)});
  else P.el.innerHTML = frame();
  paint();
}
function paint(){
  var h = host(), v = P.v, x = v && shown(v);
  if (!h) { end(true); return; }                                  /* 남이 셸 시트를 갈아 끼웠다 — 손을 뗀다 */
  put(q1(h, '[data-bn]'), noteHtml());
  if (!v) {
    put(q1(h, '[data-bh]'), listHead());
    put(q1(h, '[data-br]'), P.ord.map(function(r){ return rowHtml(find(r[0]), r[1]); }).join(''));
    return;
  }
  put(q1(h, '[data-bh]'), (v.back ? BACK : '') + title(esc(x.name), x.mono) + SHUT);
  put(q1(h, '[data-bm]'), metaHtml(x));
  put(q1(h, '[data-be]'), endHtml(x));
  var bd = q1(h, '[data-bd]'), fresh = v.d !== v.drawn;
  if (fresh) slide(bd, v);
  v.drawn = v.d;
  if (body(bd, x, v) || fresh) fit();
}
function body(bd, x, v){
  if (!v.d || !v.d.agent) return put(bd, bodyHtml(x, v));
  var h = agentHtml(x, v, v.d.agent), i = 0, n = bd.wdK !== SECS && put(bd, SECS);
  each(bd, '[data-bp]', function(el){ n = put(el, h[i++]) || n; });
  return n;
}
/* 상세가 보는 작업 — 응답의 끝이 흐름 신호보다 먼저 올 수 있다 */
function shown(v){
  var x = find(v.id), e = v.d && v.d.end;
  return e ? Object.assign({}, x, {end: e, t1: known(x.t1) ? x.t1 : P.t}) : x;
}
/* 끝 200줄이 밀려 앞줄이 빠지면 읽던 줄이 위로 올라간다 — 빠진 높이만큼 함께 올린다 */
function slide(bd, v){
  var pre = q1(q1(bd, '.bg-out'), 'pre'), t = pre && pre.firstChild, o = v.d && v.d.out;
  if (v.stick || !t || !o || !document.createRange) return;
  var i = t.data.indexOf(o.text.slice(0, 400)), r = document.createRange();
  if (i <= 0) return;
  r.setStart(t, 0); r.setEnd(t, i);
  v.top = Math.max(0, v.top - Math.round(r.getBoundingClientRect().height / LINE) * LINE);
}
/* 그린 뒤 맞추기 — 접힌 글이 안 넘치면 [다 보기]를 숨기고, 굴리는 칸의 높이를 줄 높이의 배수로 내려 첫 줄이 반으로 안 잘리게 한다. 편 명령이
   넘쳐도 출력 다섯 줄은 남긴다(판단 12). 높이를 풀고 재는 동안 브라우저가 굴린 자리를 0 으로 당기므로 되돌린다 — 명령은 읽던 자리, 출력은 끝이나
   읽던 자리다(판단 14) */
function fit(){
  var h = P && P.v ? host() : null, res = q1(h, '.bg-res'), out = q1(h, '.bg-out'), cmd = q1(q1(h, '.all'), 'pre');
  each(h, '.cl', function(c){ var b = q1(c.parentNode, '.lk'); if (b) b.hidden = c.scrollHeight <= c.clientHeight + 1; });
  if (cmd) {
    cmd.style.maxHeight = '';
    var room = q1(h, '.bg-card').clientHeight - 36 - Math.min(res.scrollHeight, 36 + 5 * LINE);
    if (cmd.scrollHeight > room) cmd.style.maxHeight = Math.max(4, Math.floor(room / LINE)) * LINE + 'px';
    cmd.scrollTop = P.v.ctop;
  }
  if (!out) return;
  out.style.maxHeight = '';
  out.style.maxHeight = Math.max(2, Math.floor((res.clientHeight - q1(res, '.lab').offsetHeight - 8) / LINE)) * LINE + 'px';
  out.scrollTop = P.v.stick ? out.scrollHeight : P.v.top;
}

/* 상세 받기(판단 14·23·25) — 상세가 열려 있고 화면이 보이고 안 끝났을 때만 2초마다(두 번 잇달아 못 받았거나 아직 못 받았으면 5초마다) 묻는다.
   끊겼거나 회차가 넘어갔으면 받아 둔 것을 지키고 안 묻는다. 멈췄던 물음은 `look` 이 다시 건다 */
function dead(x){ return P.gone || !!(x.end && x.end.status === 'gone'); }
function can(v){ return !!P && P.v === v && !document.hidden && !dead(find(v.id)) && (!v.d || !(v.done || P.lost || P.moved)); }
function view(id, back){ return {id: id, back: back, d: null, ver: '', st: 'blank', fails: 0, busy: null, tm: 0, done: false, stick: true, top: 0, ctop: 0, rose: false}; }
function start(v){
  setTimeout(function(){ if (P && P.v === v && v.st === 'blank') { v.st = 'load'; paint(); } }, WAIT.load);
  ask(v);
}
function ask(v){
  clearTimeout(v.tm); v.tm = 0;
  if (v.busy || !can(v)) return;
  var ctl = typeof AbortController === 'function' ? new AbortController() : null, rq = v.busy = {at: Date.now(), ctl: ctl, cut: 0};
  function got(ok, d){
    if (v.busy !== rq) return;                                    /* 끊었거나 다른 것을 연 뒤에 왔다 */
    clearTimeout(rq.cut); v.busy = null;
    if (ok) {
      v.fails = 0;
      if (d) { v.d = d; v.ver = d.v; v.st = ''; v.done = !!d.end; v.seen = cur.items; v.sk = endKey(find(v.id)); }
    } else { v.fails++; if (!v.d) v.st = 'err'; }
    paint();
    if (can(v)) v.tm = setTimeout(function(){ ask(v); }, Math.max(0, (v.fails > 1 || !v.d ? WAIT.fail : WAIT.poll) - (Date.now() - rq.at)));
  }
  rq.cut = setTimeout(function(){ got(false); if (ctl) ctl.abort(); }, WAIT.cut);
  fetch(String(P.root.dataset.flow || '').replace(/\/flow$/, '/task') + '?sid=' + encodeURIComponent(P.sid) + '&id=' + encodeURIComponent(v.id)
        + (v.ver ? '&v=' + encodeURIComponent(v.ver) : ''), {cache: 'no-store', credentials: 'same-origin', signal: ctl ? ctl.signal : undefined})
    .then(function(r){ if (r.status === 304) return null; if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
    .then(function(d){ got(true, d); }, function(){ got(false); });
}
function halt(v){
  if (!v) return;
  var rq = v.busy;
  clearTimeout(v.tm); v.tm = 0; v.busy = null;
  if (rq) { clearTimeout(rq.cut); if (rq.ctl) rq.ctl.abort(); }
}
function endKey(x){ return x.end && x.end.status && x.end.status !== 'gone' ? x.end.status + x.end.at : ''; }

/* 흐름 신호를 쥔 목록에 합친다 — 사라진 것은 끝난 것으로 남고 새것은 맨 아래다(판단 11·24). 다른 세션의 신호면 시간을 세운 채 그대로 둔다 */
function merge(st){
  P.lost = !!st.lost;
  if (st.sid !== P.sid) { if (st.sid) P.moved = st.n || '다음 회차'; return; }
  P.moved = ''; P.t = st.t; P.gone = !!st.gone;
  if (!st.items && !P.gone) return;                               /* 목록을 모른다 */
  var now = {}, had = {}, ends = st.ends || {};
  (st.items || []).forEach(function(x){ now[x.id] = x; });
  P.items = P.items.map(function(x){
    had[x.id] = 1;
    if (now[x.id]) return now[x.id];
    return Object.assign({}, x, {end: ends[x.id] || (x.end && x.end.status ? x.end : P.gone ? {status: 'gone'} : {}), t1: x.end ? x.t1 : P.t});
  });
  (st.items || []).forEach(function(x){ if (!had[x.id]) { P.items.push(x); P.ord.push([x.id, 0]); } });
  var v = P.v;
  if (!v || !v.done) return;
  /* 끝난 응답을 받고 멈춘 뒤 — 다시 이어 띄운 하위 작업은 잠깐 앞 회의 끝을 말한다. 새 신호에서 아직 돌거나 끝이 바뀌었으면 다시 받는다 */
  var x = find(v.id), k = endKey(x), again = !x.end ? st.items !== v.seen : k !== v.sk && !!k && k !== endKey(v.d);
  v.sk = k;
  if (again) { v.done = false; v.ver = ''; v.d = Object.assign({}, v.d, {end: null}); }
}
/* 화면이 다시 판정할 때마다 `web/sessionchat.js` `look` 이 부른다 — st = {root, sid 받는 세션, n 회차 글, items 도는 작업(모르면 null),
   ends 최근 끝(모르면 null), t 서버 시계(확인이 끊기면 선다), lost 끊겼다, gone 세션이 꺼졌다}. 판의 초도 이 `t` 로 센다 */
function look(st){
  cur = st;
  if (!P) return;
  if (P.root !== st.root) { end(true); return; }
  merge(st);
  expand();
  var grew = !P.sheet && place();
  paint();
  if (grew) fit();
  if (P && P.v && !P.v.busy && !P.v.tm) ask(P.v);
}
/* 사람이 받는 세션을 바꿨다 — 판은 앞 세션의 것이라 닫는다(판단 26) */
function swap(){ shut('out'); }

/* 열고 닫기 — 줄 단추의 `aria-expanded` 는 이 판의 몫이다. 회차가 넘어갔으면 줄은 새 회차의 것이다 */
function expand(){ each(cur.root, '[data-bgo]', function(b){ var on = String(!!P && !P.moved); if (b.getAttribute('aria-expanded') !== on) b.setAttribute('aria-expanded', on); }); }
/* 지금 선 줄 단추 — 폭이 바뀌면 폰 단추와 넓은 창 단추가 갈린다 */
function line(){
  var b = P.btn.hidden ? null : P.btn;
  each(P.root, '[data-bgo]', function(x){ if (!b && !x.hidden) b = x; });
  return b;
}
function open(btn){
  if (!cur.items || !cur.items.length) return;
  var ord = order(cur.items).map(function(r){ return [r.x.id, r.dep]; }), sheet = sheetOk(), el = q1(cur.root, '.tk-bgp');
  if (!sheet && !el) return;
  var p = P = {root: cur.root, sid: cur.sid, n: cur.n, sheet: sheet, el: el, btn: btn, items: cur.items.slice(), ord: ord, t: cur.t, lost: !!cur.lost, gone: !!cur.gone,
               moved: '', v: ord.length > 1 ? null : view(ord[0][0], false), from: null, step: false, leaving: false, closing: false, quiet: false};
  if (sheet) window.esqSheet.open(frame(), {label: '백그라운드 작업', onClose: function(how){ if (P === p) end(p.quiet || how === 'menu'); }});
  else { el.innerHTML = frame(); el.hidden = false; place(); }
  paint();
  if (!sheet) { void el.offsetWidth; el.classList.add('in'); fit(); }          /* 숨김을 푼 꼴을 먼저 잡아야 열기 전환이 돈다 */
  expand();
  enter();
}
/* 그린 뒤 — 상세는 제목에 초점을 주고 받기 시작한다. 목록은 떠났던 행(없으면 첫 행)이다 */
function enter(){
  var h = host(), f = P.from;
  if (P.v) { focus(byKey(h, 'title')); start(P.v); return; }
  if (f) q1(h, '[data-br]').scrollTop = f.top;
  focus(f && byKey(h, 'i:' + f.id) || q1(h, '.bg-row'));
}
function go(id){
  var p = P, w = p.v;
  if (p.leaving || !find(id)) return;
  if (!w) p.from = {id: id, top: q1(host(), '[data-br]').scrollTop};
  else if (!w.back) p.from = {id: w.id, top: 0};
  halt(w);
  p.v = view(id, true);
  if (p.sheet && !p.step) p.step = window.esqSheet.step(function(){ if (P !== p) return; p.leaving = false; if (p.closing) shut(p.quiet ? 'out' : ''); else list(); });
  draw();
  enter();
}
function list(){ halt(P.v); P.v = null; P.step = false; draw(); enter(); }
function toList(){
  if (!P.step) list();
  else if (!P.leaving) { P.leaving = true; history.back(); }                   /* 뒤로 가기가 칸을 걷으면 셸 시트가 걸음(`go`)을 되돌린다 */
}
/* 닫기 — 'out' 이면 초점을 안 옮긴다(누른 자리가 초점을 가진다). 셸 시트는 쌓은 기록 칸을 걷고 `onClose` 로 돌아온다.
   뒤로 가기가 아직 안 왔으면 온 뒤에 닫는다 — 겹쳐 물러서면 화면을 떠난다 */
function shut(how){
  var p = P;
  if (!p) return;
  p.quiet = how === 'out';
  if (p.sheet && host() && window.esqSheet.isOpen()) {
    if (p.leaving) { p.closing = true; return; }
    window.esqSheet.close();
  }
  if (P === p) end(p.quiet);
}
function end(quiet){
  var p = P, b = line(), body = q1(p.root, '.sc-body');
  halt(p.v);
  P = null;
  if (!p.sheet) { p.el.classList.remove('in'); p.el.hidden = true; p.el.innerHTML = ''; }
  expand();
  if (quiet) return;
  /* 줄이 없어졌으면 흐름 상자 — 글 칸에 주면 폰 자판이 올라온다(판단 16) */
  if (!b && body && !body.hasAttribute('tabindex')) body.setAttribute('tabindex', '-1');
  focus(b || body);
}
/* 뜬 칸의 자리 — 넓은 창은 줄 단추 위(폭 640 까지), 좁은 마우스 창은 바닥에 붙인다(`web/talkmenu.js` `place` 와 같은 꼴). 폭은 창이 아니라
   대화 칸을 따른다. 바닥 칸의 높이가 바뀌면 따라 옮기고, 단추가 없어졌으면 그 자리에 둔다. 쓸 수 있는
   높이가 바뀌었으면 참 */
function place(){
  var s = P.el.style, was = s.maxHeight, R = P.root.getBoundingClientRect(), b = line(), r = b && b.getBoundingClientRect(), H = window.innerHeight || 800, ph = mq(PHONEQ), w = Math.min(640, R.width - 16);
  P.el.setAttribute('data-at', ph ? 'ph' : 'up');
  if (!ph && !r) return false;
  s.left = Math.round(ph ? R.left : Math.max(R.left + 8, Math.min(r.left + 8, R.right - w - 8))) + 'px';
  s.width = Math.round(ph ? R.width : w) + 'px';
  s.bottom = Math.round(Math.max(0, ph ? H - R.bottom : H - r.top + 8)) + 'px';
  s.maxHeight = Math.round(ph ? H * 0.85 : Math.max(160, Math.min(600, r.top - R.top - 16))) + 'px';
  return s.maxHeight !== was;
}

/* 누름과 글쇠 — 셸 시트는 뿌리 밖이라 문서에서 받는다 */
function act(k){
  var v = P.v;
  if (k === 'close') shut();
  else if (k === 'list') toList();
  else if (k.slice(0, 2) === 'i:') go(k.slice(2));
  else if (k === 'retry') { v.st = 'load'; paint(); ask(v); }
  else if (k === 'all') {
    v.all = !v.all; v.ctop = 0;
    if (P.sheet) { if (v.all) v.rose = !document.querySelector('.sheet').classList.contains('full'); draw(); focus(byKey(host(), k)); } else paint();
  }
  else if (k === 'say' || k === 'prompt') { v[k] = !v[k]; paint(); }
}
function onClick(e){
  var t = e.target, b = cur && t && t.closest ? t.closest('[data-bgo]') : null, inside = downIn, h, a;
  downIn = false;
  if (b && cur.root.contains(b)) {
    if (P && !P.moved) shut(); else { shut('out'); open(b); }
    return;
  }
  h = P && t && t.closest ? P.sheet ? host() : P.el : null;
  if (!h) return;
  if (h.contains(t)) { a = t.closest('[data-bf]'); if (a) act(a.getAttribute('data-bf')); }
  else if (!P.sheet && !inside) shut('out');                      /* 판 안에서 글을 끌어 고르다 밖에서 뗀 것은 바깥 누름이 아니다 */
}
function eat(e){ e.preventDefault(); e.stopPropagation(); }
function typing(t){ return !!t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '') || t.isContentEditable); }
/* 창의 잡는 단계에서 받아 대화 화면과 셸의 글쇠보다 먼저 먹는다(판단 16). 판 위에 뜬 창(대화상자, 검색 창)의 글쇠와 글 쓰는 칸의 글자는 그쪽 몫이다 */
function onKey(e){
  if (!P || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')
      || (window._sw && window._sw.isOpen && window._sw.isOpen())) return;
  var k = e.key, h = host(), dir = {ArrowDown: 1, ArrowUp: -1}[k];
  if (!h) return;
  /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받은 Esc 는 위 defaultPrevented 에서 비켰다. 받았다고 막아 다음 층이 비키게 한다 */
  if (k === 'Escape') { e.preventDefault(); e.stopPropagation(); if (!e.repeat) { if (P.v && P.v.back) toList(); else shut(); } return; }
  if (typing(e.target) || e.shiftKey) return;
  if (k === 'r' || k === ';' || e.code === 'KeyR' || e.code === 'Semicolon') eat(e);
  else if (k === 'ArrowLeft' && P.v && P.v.back) { eat(e); toList(); }
  else if (dir && P.v) { if (h.contains(e.target)) e.stopPropagation(); }       /* 출력과 글을 굴리는 것은 브라우저다 */
  else if (dir) {
    var rows = [], i;
    each(h, '.bg-row', function(x){ rows.push(x); });
    i = rows.indexOf(document.activeElement);
    eat(e);
    rows[Math.max(0, Math.min(rows.length - 1, i + dir))].focus();
  }
}
if (typeof document !== 'undefined' && document.addEventListener && window.addEventListener) {
  document.addEventListener('click', onClick);
  window.addEventListener('keydown', onKey, true);
  window.addEventListener('pointerdown', function(e){ var h = P && (P.sheet ? host() : P.el); downIn = !!(h && h.contains(e.target)); }, true);
  document.addEventListener('scroll', function(e){
    var o = e.target, v = P && P.v;
    if (!v || !o || !o.classList) return;
    if (o.classList.contains('bg-out')) { v.top = o.scrollTop; v.stick = o.scrollHeight - o.scrollTop - o.clientHeight < 24; }
    else if (o.getAttribute('data-bf') === 'cmd') v.ctop = o.scrollTop;
  }, true);
  window.addEventListener('resize', function(){
    if (!P) return;
    if (P.sheet !== sheetOk()) { shut('out'); return; }           /* 그릇이 바뀌는 폭을 넘었다 */
    if (!P.sheet) place();
    fit();
  });
  /* 셸 시트의 높이가 다 바뀐 뒤 줄 배수를 다시 맞춘다 */
  document.addEventListener('transitionend', function(e){ if (P && P.sheet && e.propertyName === 'height' && e.target.contains(host())) fit(); });
}
window.WDTalkBg = {KIND: KIND, ICON: ICON, order: order, tops: tops, noun: noun, lineIcon: lineIcon, doing: doing, meta: meta, endOf: endOf,
                   ago: ago, sum: sum, tailHtml: tailHtml, lineHtml: lineHtml, look: look, swap: swap};
})();
