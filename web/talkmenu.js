(function(){
  /* 대화 ⋮ 메뉴·모델 시트·보기 설정 시트·알림 줄(이슈 20061) — `talkview` 페이지가 `SESSIONCHAT_JS` 뒤에 인라인으로 싣는다.
     이 앞부분은 DOM·타이머를 모르는 순수 판단이고 `window.WDTalkMenu` 로 내놓는다(시험: tests/test_talkmenu_js.py). 화면에 붙이는
     `bind` 는 이 아래(작업 7·8)가 잇는다. 정본: specs/2026-12-08-talk-menu-20061-mockups/decisions.md 5절(상태표)·6절(빈칸 1~13)·
     결정 8·11·13·16·23 과 같은 폴더 proto.html 의 `menuHtml`·`modelHtml`·`ACT`. 글자는 시안과 같다. */

  var PICK = '모델이나 effort 를 고른다';
  var SLOW = '첫 답은 대화를 다시 읽어 느리고 한도를 더 쓴다.';
  /* 터미널에서 연 세션 — 서버 `sessionacts.TERMINAL` 과 같은 글(빈칸 6) */
  var TERMINAL = '이 세션은 터미널에서 연 것이라 여기서 모델을 바꾸지 못한다';
  var MOVED = '그새 세션이 일을 시작했다. 아직 바꾸지 않았다.';
  /* 손맛 값 — 알림 줄 머무는 시간 `note`·누름 막기 `again`·진동 `buzz` 는 공용 손맛 모듈 `esqFeel.K`(web/feel.js — 모든 문서 머리에
     동기로 실린다) 한 곳이다(이슈 #20186). 부를 때 읽는다 */
  function K(){ return window.esqFeel.K; }
  var EFFORT = ['low', 'medium', 'high', 'xhigh', 'max'];
  /* 모델 표(`driver.pick_data`) — 서버가 ⋮ 뿌리 `data-models` 에 싣는다(이슈 #20644). 없으면(옛 조각) 모델 시트를 안 연다 */
  var DATA = null;
  function use(x){
    if (typeof x === 'string') try { x = JSON.parse(x); } catch (e) { x = null; }
    DATA = x && x.rows && x.rows.length ? x : null;
  }
  function models(){ return DATA ? DATA.rows : []; }
  function levels(){ return (DATA && DATA.levels) || EFFORT; }
  function rowOf(k){ return models().filter(function(r){ return r[0] === k; })[0] || null; }

  var WAIT = {perm: 1, card: 1, perm_term: 1, wait: 1, ask: 1, still: 1, held: 1, limit: 1};
  /* `frelay`·`frelay_fail` — 새 세션으로 넘기는 중과 띄우기 실패(이슈 #20300). 실패 뒤에는 산 세션이 없어 「다시 띄우기」 자리다 */
  var REST = {loading: 1, unknown: 1, waking: 1, relay: 1, frelay: 1};
  var OFF = {gone: 1, none: 1, '': 1, frelay_fail: 1};

  /* 판정(`verdict` + 신호 `sig.sub`) → 메뉴가 보는 다섯 갈래. 5절 상태표의 행이다 */
  function cls(v){
    v = v || {};
    var k = v.kind || '';
    if (v.lost || REST[k] || v.sub === 'kill') return 'rest';
    if (k === 'busy' || k === 'shell') return 'busy';
    if (WAIT[k]) return 'wait';
    if (k === 'idle' || k === 'merge' || k === 'push' || k === 'peer') return 'idle';      /* 머지·push·다른 세션을 기다리며 쉰다 */
    if (OFF[k]) return 'off';
    return 'rest';
  }

  /* ⋮ 메뉴의 줄 — 상태표(5절)에 따라 무엇이 서는지.
     `relaunch` 는 서버가 알린 갈래('' | 'launch' | 'next'), `pc` 는 그 회차가 뜰 다른 PC(이 PC 면 빈 글, 이슈 #20676), `live` 는 등록부에 산 세션이 있다는 신호(없으면 거짓) — 회차가 없어도
     산 세션이 있으면 서버가 look=live 로 거절하니 「띄우기」를 세우지 않는다. 회차 글자는 호출 쪽이 라이브 `rounds` 를 넘긴다.
     `relay` 는 「새 세션으로 넘어가기」(이슈 #20300 판단 2·13) — 산 세션이 있을 때(busy·idle·wait)만, 조정 이슈와 넘기는 중(`fr`)이면
     없다. 꺼졌으면 그 자리에 「다시 띄우기」가 선다(둘이 함께 서지 않는다).
     `term` 은 받는 세션이 사람 터미널에 켜져 있다는 신호(이슈 #20544) — 끄기도 넘어가기도 없다(서버도 거절한다). 이슈 없는 대화(`plain`)에
     저장 옵션이 없으면(`opts` 0) 모델 줄도 없다 — 고를 수 있는 것이 「다음 회차」뿐인데 대화에는 회차가 없다 */
  function plan(st){
    var c = st.c, pinned = !!st.pinned, rounds = st.rounds | 0;
    var up = (c === 'busy' || c === 'idle' || c === 'wait') && !st.term;
    return {
      pin: {on: pinned, label: pinned ? '고정 해제' : '이슈 고정'},
      model: st.coord || (st.plain && st.opts === '0') ? null : {rest: c === 'rest'},
      relaunch: c === 'off' && st.relaunch && !st.live
        ? {label: (st.pc ? st.pc + ' 에 ' : '') + (st.relaunch === 'launch' ? '띄우기' : '다시 띄우기'), round: rounds + 1} : null,
      sid: rounds >= 2,
      kill: up,
      relay: !st.coord && up && !st.fr
        ? {round: rounds, dim: rounds + '회차를 끄고 ' + (rounds + 1) + '회차로'} : null
    };
  }

  /* 표에 없는 이름은 서버 `driver.label` 처럼 — 서버가 짧은 이름(`short`)이라고 한 것만 첫 글자를 키운다 */
  function modelName(k){
    var r = rowOf(k);
    return r ? r[1] : ((DATA && DATA.short) || []).indexOf(k) >= 0 ? k.charAt(0).toUpperCase() + k.slice(1) : k;
  }
  /* 서버 `talkacts.label` 과 같다 — 이름과 effort 를 빈 것 빼고 공백으로 잇고 둘 다 비면 「정하지 않음」 */
  function label(model, effort){
    var p = [];
    if (model) p.push(modelName(model));
    if (effort) p.push(effort);
    return p.length ? p.join(' ') : '정하지 않음';
  }
  function lb(o){ return o ? label(o.model, o.effort) : label('', ''); }
  /* 조사 「로/으로」 — 서버 `talkacts.ro` 와 같다(`medium`·`Sonnet` 으로 끝나면 으로) */
  function ro(s){ return s + (/(medium|Sonnet)$/.test(s) ? '으로' : '로'); }

  /* 머리 부제의 「Opus 5.5 high」 → {name, model, effort}. 세션이 알린 이름 그대로 `name` 에 두고, 목록 밖이면 그 칸은 빈 값이다 */
  function parseCur(head){
    var name = String(head == null ? '' : head).replace(/^\s+|\s+$/g, '');
    if (!name) return null;
    var w = name.split(/\s+/), m = w[0].toLowerCase(), e = w[w.length - 1].toLowerCase(), model = '', effort = '';
    models().forEach(function(r){ if (r[0].toLowerCase() === m) model = r[0]; });
    if (EFFORT.indexOf(e) >= 0) effort = e;
    return {name: name, model: model, effort: effort};
  }

  /* 끊기는 것의 이름(빈칸 3) — 도구 하나 「Bash」, 여럿 「Bash 외 2개」, 백그라운드 작업만 「백그라운드 작업 2개」(수를 모르면
     「백그라운드 작업」), 도구 없이 생각 중이면 빈 글(호출 쪽이 덧말 없이 「하던 일이 결과 없이 끊긴다」만 쓴다) */
  function cutWhat(tools, bgN, shell){
    tools = tools || [];
    if (tools.length) return tools.length === 1 ? tools[0] : tools[0] + ' 외 ' + (tools.length - 1) + '개';
    if (bgN > 0) return '백그라운드 작업 ' + bgN + '개';
    return shell ? '백그라운드 작업' : '';
  }

  function same(a, b){ return !!a && !!b && a.model === b.model && a.effort === b.effort; }

  /* 짝 맞추기는 `web/modelpick.js` 하나다. 쓰임 `session` 은 새로 띄울 때(기본 구동기가 안 받으면 바뀐다), 그 밖은 고른 모델 그대로다 */
  function fit(how, model, effort){ return window.wdModelPick.fit(DATA || {}, how, model, effort); }
  /* 다음 회차에 적힌 값(예약·설정 기본값)이 실제로 뜨는 이름 — 단추와 같은 모델을 말한다. 그대로 뜨면 적힌 값의 이름이다 */
  function runs(o){
    if (!o || !DATA) return lb(o);
    var f = fit('session', o.model, o.effort);
    return lb(f.model !== o.model || f.effort !== o.effort ? f : o);
  }
  /* 고른 모델이 안 받는 effort. effort 를 안 받는 모델을 effort 없이 골랐으면 칸을 끄지 않는다 — 두 값이 다 있어야 단추가 산다 */
  function offLevels(model, effort){
    var off = fit('sheet', model, effort).off;
    return !effort && off.length === levels().length ? [] : off;
  }

  /* 모델 시트의 글·단추(결정 8·11, 빈칸 1·2·6·10·11) — 시트는 셋이다: 작업 중(단추 둘), 쉬는 중·세션 없음(단추 하나), 나를 기다림·
     터미널 세션(다음 회차만). 잃는 것이 없는 단추가 늘 맨 아래다.
     st = {c, term, fresh, nosess(바꿀 세션이 없다), n(받는 회차), cur({name,model,effort}|null), next|null, dflt|null, draft, cut, unread, moved,
           driver(지금 세션의 구동기 — 바꿀 세션이 없으면 빈 글)}. `note` 는 고른 짝이 실제로 도는 값의 안내 줄이고, `say` 는 누른 뒤
     알림 줄(`noteText`)의 값이다. 단추와 알림은 고른 값이 아니라 도는 값을 말한다 */
  function sheet(st){
    var c = st.c, n = st.n, cur = st.cur || null, next = st.next || null, draft = st.draft || {model: '', effort: ''};
    var nextv = next || (cur && cur.model ? {model: cur.model, effort: cur.effort} : null);
    var isCur = !!cur && !!draft.model && draft.model === cur.model && draft.effort === cur.effort;
    var isNext = !!nextv && same(draft, nextv);
    var full = !!(draft.model && draft.effort);
    var dl = isCur ? cur.name : lb(draft);
    var curName = cur ? cur.name : lb(nextv);
    /* 지금 세션은 제 구동기의 모델로만 바꾼다. 기본 구동기도 안 받는 모델이면 다음 회차에도 못 쓰니 그렇게 적지 않는다 */
    var picked = rowOf(draft.model), alien = !!st.driver && !!picked && picked[2] !== st.driver;
    /* `here` 는 지금 세션이, `later` 는 다음에 새로 뜨는 세션이 도는 값이다 */
    var here = fit('sheet', draft.model, draft.effort), later = fit('session', draft.model, draft.effort);
    function other(f){ return f.model !== draft.model || f.effort !== draft.effort; }
    var hl = other(here) ? label(here.model, here.effort) : dl;
    var ll = other(later) ? label(later.model, later.effort) : dl;
    /* 바꿀 세션이 없으면 「바꾸기」도 다음 회차 값이다 */
    var only = !!(st.fresh || st.nosess);
    var say = {now: {label: hl}, reserve: {label: ll, clear: isCur && !other(later), n: n},
               set: {label: only ? ll : hl, fresh: !!st.fresh, then: !only && !same(here, later) ? ll : ''}};
    var why = alien ? '이 세션은 ' + ((DATA.labels || {})[st.driver] || st.driver) + ' 로 돌고 있어 '
      + (later.model === draft.model ? '다음 회차부터 쓸 수 있다' : '지금은 못 바꾼다') : '';
    var lead, rows = [], btns = [];
    function btn(act, bcls, off, text){ btns.push({act: act, cls: bcls, label: text, disabled: !!off}); }
    function row(tone, icon, t, d){ rows.push({tone: tone, icon: icon, t: t, d: d}); }
    function reserve(){
      btn('reserve', 'pri', isNext || !full,
        isNext ? (next ? '다음 회차는 이미 ' + lb(later) : PICK) : !full ? PICK : (say.reserve.clear ? '다음 회차도 ' : '다음 회차부터 ') + ro(ll));
    }

    if (st.fresh) {
      var d0 = st.dflt && st.dflt.model && st.dflt.effort ? st.dflt : null;
      lead = '아직 띄운 적이 없다. 정하지 않으면 ' + (d0 ? '설정 기본값 ' + ro(runs(d0)) + ' 뜬다.' : '기본 모델로 뜬다.');
    } else if (st.term) {
      lead = TERMINAL;
    } else {
      lead = '지금 ' + (n ? n + '회차는 ' : '') + curName + '.' + (next ? ' 다음 회차는 ' + runs(next) + '.' : '');
    }

    if (c === 'busy' && !st.term) {
      var cw = st.cut ? ' — ' + st.cut : '';
      var un = st.unread > 0 ? ' 안 읽은 글 ' + st.unread + '건은 거둔다 — 뒤에 「다시 보내기」가 붙는다.' : '';
      row('bad', 'warning', '하던 일이 결과 없이 끊긴다' + cw, why || '새 모델이 하던 일을 잇는다. ' + SLOW + un);
      btn('now', 'risk', isCur || !full || alien, !full ? PICK : isCur ? '끊고 지금 바꾸기' : '끊고 지금 ' + ro(hl));
    }
    if (c === 'busy' || c === 'wait' || st.term) {
      row('ok', 'check', '끊기는 일이 없다',
        c === 'wait' ? '나를 기다리는 동안 ' + (n ? n + '회차 ' : '') + '모델은 그대로 둔다.' : (n ? n + '회차는 ' : '') + ro(curName) + ' 끝까지 간다.');
      reserve();
    } else {
      var told = st.fresh ? (other(later) ? '1회차가 ' + ro(ll) + ' 뜬다.' : '1회차가 이 모델로 뜬다.')
        : only && other(later) ? '다음 회차가 ' + ro(ll) + ' 뜬다.'
        : '다음 글부터 이 모델이 답한다(뜨는 데 30초쯤). ' + SLOW + (other(later) ? '' : ' 다음 회차도 이 모델이다.');
      row('ok', 'check', c === 'idle' ? '쉬는 중이라 끊기는 일이 없다' : '도는 세션이 없어 끊기는 일이 없다', why || told);
      var off = (isCur && !next) || !full;
      btn('set', 'pri', off || alien, off ? PICK : ro(say.set.label) + ' 바꾸기');
      /* 「바꾸기」 하나뿐인 꼴이라 끄면 다음 회차를 고를 길이 없다 — 따로 세운다 */
      if (alien) { row('ok', 'check', '끊기는 일이 없다', (n ? n + '회차는 ' : '') + ro(curName) + ' 남는다.'); reserve(); }
    }
    return {lead: lead, moved: st.moved ? MOVED : '', note: later.note, rows: rows, btns: btns, say: say};
  }

  /* 작성 줄 위 알림 한 줄의 글 — `undo` 는 [되돌리기], `retry` 는 [다시], `bad` 는 붉은 줄(다음 갱신까지 남는다) */
  function note(t, o){
    o = o || {};
    return {t: t, undo: !!o.undo, retry: !!o.retry, bad: !!o.bad};
  }
  function noteText(kind, d){
    d = d || {};
    switch (kind) {
      case 'pin-on': return note('고정했다. 이슈 목록 맨 위에 둔다.', {undo: true});
      /* 한 건이고 이 이슈일 때만 되돌릴 수 있다(판정 14) — 호출 쪽이 `own: true`(풀린 하나가 이 이슈)를 알릴 때만 되돌리기가 선다 */
      case 'pin-off': return (d.n | 0) > 1 ? note('사슬의 고정 ' + d.n + '건을 풀었다.') : note('고정을 풀었다.', {undo: d.own === true});
      case 'pin-fail': return note((d.on ? '고정을' : '고정 해제를') + ' 못 했다 — 관제소에 닿지 않았다. 고정 상태는 그대로다.', {retry: true, bad: true});
      case 'watch': return note(d.t + '.', {undo: d.undo});
      case 'watch-fail': return note('지켜보기를 바꾸지 못했다 — 관제소에 닿지 않았다.', {retry: true, bad: true});
      case 'reserve': return note((d.clear ? '다음 회차도 ' : '다음 회차부터 ') + d.label + '.' + (d.n ? ' ' + d.n + '회차는 그대로다.' : ''), {undo: true});
      case 'set': return note(ro(d.label) + ' 바꿨다. ' + (d.fresh ? '1회차가 이 모델로 뜬다.' : '다음 글부터 이 모델이 답한다.')
        + (d.then ? ' 다음 회차는 ' + ro(d.then) + ' 뜬다.' : ''), {undo: true});
      case 'now': return note(ro(d.label) + ' 바꿨다. 하던 일을 잇는 중이다.');
      case 'model-fail': return note('모델을 못 바꿨다 — 관제소에 닿지 않았다. 모델과 세션은 그대로다.', {retry: true, bad: true});
      case 'undo': return note('되돌렸다. ' + (d.next ? '다음 회차는 ' : '모델은 ') + d.label + '.');
      case 'undo-fail': return note('되돌리지 못했다' + (d.t ? ' — ' + d.t : ''), {bad: true});
      case 'error': return note(d.t || '', {bad: true});
    }
    return note(d.t || '');
  }

  /* ── 시트 HTML(작업 8) — 시안 `head`·`seg`·`modelHtml`·`viewHtml` 을 옮겼다. 시트는 셸 시트(`esqSheet`, 뿌리 밖)에도 서니 누름은
     `data-tm` 이름으로 문서 듣개 하나가 받는다. 바깥 `.tm-sh` 가 글자·누르는 자리 토큰을 쥔다(대화 면 토큰은 `.sc` 안에만 있다) ── */
  var VIEWN = {b: ['묶음'], l: ['줄마다'], a: ['전부 펼침']};
  function views(){ var tv = window.talkView; return tv && tv.VIEWS ? tv.VIEWS : VIEWN; }
  function head(t){
    return '<div class="tm-hd"><h3 id="tk-msh-t">' + esc(t) + '</h3>'
      + '<button type="button" class="tm-x" data-tm="shut" aria-label="닫기" title="닫기">' + icon('close') + '</button></div>';
  }
  /* 라디오 칸 한 줄 — 고른 칸만 `tabindex="0"`(아무것도 안 골랐으면 첫 칸이 자판 자리) */
  /* `off` 의 값은 끈다(고른 칸은 안 끈다). `cls` 는 칸 묶음에 더할 class */
  function seg(name, lab, rows, on, off, cls){
    off = off || [];
    var vals = rows.map(function(r){ return r[0]; }), first = vals.indexOf(on);
    if (first < 0) first = vals.map(function(v){ return off.indexOf(v) < 0; }).indexOf(true);
    return '<div class="tm-seg' + (cls ? ' ' + cls : '') + '" role="radiogroup" aria-label="' + esc(lab) + '">' + rows.map(function(r, i){
      var me = r[0] === on;
      return '<button type="button" role="radio" data-tm="' + name + '" data-v="' + esc(r[0]) + '" aria-checked="' + me + '" tabindex="'
        + (i === first ? 0 : -1) + '"' + (!me && off.indexOf(r[0]) >= 0 ? ' disabled' : '') + '>' + esc(r[1]) + '</button>';
    }).join('') + '</div>';
  }
  /* 모델 시트 — `sh` 는 `sheet(...)` 의 꼴, `draft` 는 고른 값. 단추마다 앞에 끊기나 굵은 줄과 흐린 줄(결정 8), 잃는 것 없는 단추가 맨 아래 */
  function modelHtml(sh, draft){
    draft = draft || {model: '', effort: ''};
    var h = head('모델 바꾸기') + '<p class="tm-lead">' + esc(sh.lead) + '</p>'
      + '<div class="tm-fld"><div class="tm-lg">모델</div>'
      + seg('m', '모델', models().map(function(r){ return [r[0], r[1]]; }), draft.model, null, 'tm-wrap') + '</div>'
      + '<div class="tm-fld"><div class="tm-lg">effort<span class="tm-hint">높을수록 오래 생각하고 한도를 더 쓴다</span></div>'
      + seg('e', 'effort', levels().map(function(e){ return [e, e]; }), draft.effort, offLevels(draft.model, draft.effort))
      + (sh.note ? '<p class="tm-fitn" role="status">' + esc(sh.note) + '</p>' : '') + '</div>';
    if (sh.moved) h += '<div class="tm-moved" role="alert">' + icon('priority_high') + '<span>' + esc(sh.moved) + '</span></div>';
    sh.rows.forEach(function(r, i){
      var b = sh.btns[i];
      h += '<div class="tm-opt"><div class="tm-cut ' + (r.tone === 'bad' ? 'bad' : 'ok') + '">' + (r.tone === 'bad' ? icon('warning') : icon('check'))
        + '<b>' + esc(r.t) + '</b></div><p class="tm-d">' + esc(r.d) + '</p></div>';
      if (b) h += '<div class="tm-go"><button type="button" class="btn ' + b.cls + '" data-tm="' + b.act + '"' + (b.disabled ? ' disabled' : '') + '>'
        + esc(b.label) + '</button></div>';
    });
    return '<div class="tm-sh">' + h + '</div>';
  }
  /* 새 창 이름 — 머리 줄 링크와 같은 `wd-talk-<id>`(같은 이슈는 같은 창) */
  function winName(href){ var m = /\/issues\/(\d+)\/talk/.exec(href || ''); return m ? 'wd-talk-' + m[1] : '_blank'; }
  /* 보기 설정 시트(결정 7) — v = {view, pct, theme, win: href|''}. 새 창 링크는 셸 없는 창이면 없다. 글자 크기와 테마는 관제소 전체
     보기 값이고(이슈 #20317 판단 13) 테마는 보기 설정 판과 같은 견본 라디오 열 줄(`wdView.themeRows`)을 폰 판의 두 줄 격자(`.vph`)로
     싣는다 — 줄마다 `data-tm="th"` 라 이 시트의 누름·화살표 듣개가 받는다. 도구 줄 보기만 이 기기에 남는다 */
  function thAttr(x){ return 'data-tm="th" data-v="' + esc(x) + '"'; }
  function viewHtml(v){
    var vn = views(), wv = window.wdView;
    /* 팀이 잠근 손잡이는 흐리고 줄 하나로 말한다(이슈 #20575) — 판(`web/view.js`)과 같은 링크 */
    var lk = (wv && wv.get && wv.get().lock) || {}, zoff = lk.fz ? ' disabled' : '';
    function th(x){ return thAttr(x) + (lk.theme ? ' aria-disabled="true"' : ''); }
    function fo(x){ return 'data-tm="fo" data-v="' + esc(x) + '"' + (lk.font ? ' aria-disabled="true"' : ''); }
    var goff = function(end){ return lk.gap || end ? ' aria-disabled="true"' : ''; };      /* `disabled` 면 끝 단계에서 초점이 떨어진다 */
    var h = head('보기 설정') + '<p class="tm-lead">글자 크기와 테마는 관제소 모든 화면에, 줄 간격과 글꼴은 대화 화면에만 걸린다. 도구 줄 보기는 이 기기에만 남는다.</p>' + (wv && wv.lockLink ? wv.lockLink() : '')
      + '<div class="tm-fld"><div class="tm-lg">도구 줄 보기</div>'
      + seg('v', '도구 줄 보기', ['b', 'l', 'a'].map(function(k){ return [k, (vn[k] || VIEWN[k])[0]]; }), v.view) + '</div>'
      + '<div class="tm-fld"><div class="tm-lg">글자 크기<span class="tm-hint">흐름을 두 손가락으로 집어도 바뀐다</span></div><div class="tm-row2">'
      + '<button type="button" class="tm-b" data-tm="z" data-v="-1" aria-label="글자 작게" title="글자 작게"' + zoff + '>' + icon('remove') + '</button>'
      + '<button type="button" class="tm-b" data-tm="z" data-v="0" aria-label="기본 크기로" title="기본 크기로"' + zoff + '>' + esc(v.pct) + '%</button>'
      + '<button type="button" class="tm-b" data-tm="z" data-v="1" aria-label="글자 크게" title="글자 크게"' + zoff + '>' + icon('add') + '</button></div></div>'
      + (v.gap ? '<div class="tm-fld"><div class="tm-lg">줄 간격</div><div class="tm-row2">'
      + '<button type="button" class="tm-b" data-tm="g" data-v="-1" aria-label="줄 간격 좁게" title="줄 간격 좁게"' + goff(v.gap <= wv.GAPS[0][0]) + '>' + icon('remove') + '</button>'
      + '<button type="button" class="tm-b" data-tm="g" data-v="0" title="기본 간격으로" aria-label="줄 간격 ' + esc(wv.gapText(v.gap)) + ', 누르면 기본 간격으로"' + goff() + '>' + esc(wv.gapText(v.gap)) + '</button>'
      + '<button type="button" class="tm-b" data-tm="g" data-v="1" aria-label="줄 간격 넓게" title="줄 간격 넓게"' + goff(v.gap >= wv.GAPS[wv.GAPS.length - 1][0]) + '>' + icon('add') + '</button></div></div>'
      + '<div class="tm-fld vph"><div class="tm-lg" id="tk-msh-fol">글꼴' + (wv.fontNote() ? '<span class="tm-hint">' + esc(wv.fontNote()) + '</span>' : '')
      + '</div><div class="vthl" role="radiogroup" aria-labelledby="tk-msh-fol">' + wv.fontRows(v.font, fo) + '</div></div>' : '')
      + '<div class="tm-fld vph"><div class="tm-lg" id="tk-msh-thl">테마</div><div class="vthl" role="radiogroup" aria-labelledby="tk-msh-thl">'
      + (wv && wv.themeRows ? wv.themeRows(v.theme, th) : '') + '</div></div>';
    if (v.win) h += '<a class="btn wide tm-b" data-tm="win" href="' + esc(v.win) + '" target="' + winName(v.win) + '">' + icon('open_in_new')
      + '<span>새 창으로 열기</span></a>';
    return '<div class="tm-sh">' + h + '</div>';
  }

  /* 머리 줄을 몇 단계 접을까(이슈 #20278, 단추 규칙 2.5절) — `open` 은 다 편 꼴의 제목 칸 폭, `gains` 는 단계마다 제목 칸이 넓어지는 폭(접는
     차례대로), `min` 은 제목 칸이 지킬 폭이다. 처음으로 `min` 을 채우는 단계 수를 준다. 다 접어도 모자라면 모든 단계다 */
  function foldSteps(open, gains, min){
    var n = 0;
    for (var w = open; w < min && n < gains.length; n++) w += gains[n];
    return n;
  }

  window.WDTalkMenu = {
    foldSteps: foldSteps,
    PICK: PICK, SLOW: SLOW, TERMINAL: TERMINAL, EFFORT: EFFORT,
    use: use, cls: cls, plan: plan, sheet: sheet, cutWhat: cutWhat, ro: ro, label: label, parseCur: parseCur, noteText: noteText, bind: bind,
    modelHtml: modelHtml, viewHtml: viewHtml
  };

  /* ── 화면에 붙이기(작업 7) ────────────────────────────────────────────────────────────────────────────────────────────
     대화 면 뿌리(id 가 sessionchat 이고 class 가 talk 인 요소)에 `root.scApi`(web/sessionchat.js)가 있을 때 한 번 묶는다(`root.tkMenu`). 고르개는 하나짜리 꼴만
     쓴다(시험 대역 DOM 이 그 꼴만 맞춘다). 주소는 서버가 뿌리 `data-flow`(`<접두>/issues/<id>/talk/flow`)로 박은 것에서 짓는다 */
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  /* 아이콘은 `icon('…')` 리터럴로 쓴다 — 아이콘 폰트 재생성 걷기(`icon_scan`)가 이 이름을 보고 subset 에 넣는다 */
  function icon(n, fill){ return '<span class="msr' + (fill ? ' msr--fill' : '') + '" aria-hidden="true">' + n + '</span>'; }
  function q1(el, s){ return el && typeof el.querySelector === 'function' ? el.querySelector(s) : null; }
  function setText(el, t){ if (el && el.textContent !== t) el.textContent = t; }
  function hide(el, off){ if (el && el.hidden !== !!off) el.hidden = !!off; }

  function bind(root){
    if (!root || root.tkMenu || !root.scApi || !root.classList || !root.classList.contains('talk')) return;
    var api = root.scApi, menu = q1(root, '.tk-menu'), slot = q1(root, '.tk-noteslot');
    if (!menu) return;
    var iid = String(menu.dataset.iid || root.dataset.iid || '');
    /* 작업 8 이 모델 시트·보기 설정 시트를 채운다 — 누름은 여기 이름으로 간다(시험이 갈아 끼운다) */
    /* `pin` — 키 `t`(web/keys.js `pinKey`, 이슈 #20252 판 4)가 「이슈 고정」 줄을 누른 것과 같은 길로 부른다(누름 막기·알림 줄·되돌리기 그대로) */
    var T = root.tkMenu = {sync: sync, note: note, unnote: function(){ unnote(); }, openModel: openModel, openView: openView, close: shut,
                           pin: function(){ if (guard()) pin(d().pinned !== '1'); return true; }};
    function url(op){ return String(root.dataset.flow || '').replace(/\/flow$/, '/' + op); }

    /* 둘째 누름 막기·진동(9절) */
    var lastAt = -1e9;
    function guard(){ var t = Date.now(); if (t - lastAt < K().again) return false; lastAt = t; return true; }
    function buzz(){ window.esqFeel.buzz(K().buzz); }          /* 진동 없는 기기는 모듈이 삼킨다 */

    function d(){ return menu.dataset; }
    use(d().models);
    function rounds(st){ return Math.max(st.round | 0, parseInt(d().rounds, 10) || 0); }   /* 판정 17 — 라이브 회차가 앞선다 */
    /* 메뉴 줄을 지금 사실에 맞춘다 — `tk:state` 와 ⋮ 를 열 때 */
    function sync(){
      var st = api.state(), c = cls(st), live = c === 'busy' || c === 'idle' || c === 'wait';
      var p = plan({c: c, pinned: d().pinned === '1', coord: d().coord === '1', relaunch: st.relaunch, pc: st.relaunchPc, rounds: rounds(st), live: st.ilive,
                    fr: !!st.fr, term: st.term, plain: st.plain, opts: st.opts});
      var pr = q1(menu, '[data-act=pin]'), pic = q1(pr, '.msr');
      if (pr) {
        if (pr.getAttribute('aria-checked') !== String(p.pin.on)) pr.setAttribute('aria-checked', String(p.pin.on));
        if (pic && pic.classList) { if (p.pin.on) pic.classList.add('msr--fill'); else pic.classList.remove('msr--fill'); }
        setText(q1(pr, '.l'), p.pin.label);
      }
      var mrow = q1(menu, '[data-act=model]'), slm = q1(root, '.sl-m');
      if (st.plain) hide(mrow, !p.model);
      if (mrow && p.model) {
        var pm = d().pm || '', pe = d().pe || '', cur = parseCur(st.head), now = '', next = '';
        if (!cur && (st.sm || st.se)) cur = {name: label(st.sm, st.se), model: st.sm, effort: st.se};
        if (p.model.rest) { now = st.w; mrow.setAttribute('aria-disabled', 'true'); }
        else {
          mrow.removeAttribute('aria-disabled');
          if (live) {
            now = cur ? cur.name : '';
            if ((pm || pe) && !(cur && cur.model === pm && cur.effort === pe)) next = '다음 회차 ' + runs({model: pm, effort: pe});
          } else now = pm || pe ? runs({model: pm, effort: pe}) : cur ? cur.name : runs({model: d().dm || '', effort: d().de || ''});
        }
        setText(q1(mrow, '.tk-mcur'), now);
        setText(q1(mrow, '.tk-mnext'), next);
      }
      if (slm && 'disabled' in slm) slm.disabled = !p.model || p.model.rest || !!st.away;
      var rl = q1(menu, '[data-act=relaunch]');
      hide(rl, !p.relaunch);
      if (rl && p.relaunch) { setText(q1(rl, '.l'), p.relaunch.label); setText(q1(rl, '.tk-mround'), p.relaunch.round + '회차'); }
      var rr = q1(menu, '[data-act=relay-now]');
      hide(rr, !p.relay);
      if (rr && p.relay) setText(q1(rr, '.tk-mrel'), p.relay.dim);
      hide(q1(menu, '[data-act=sheet]'), !p.sid);
      hide(q1(menu, '[data-act=kill]'), !p.kill);
      hide(q1(menu, 'hr.tk-mg3'), !p.kill);
      away(st.away || '');
      /* 조수 대화의 멈춤(이슈 #20111 결정 30) — 폰 보내기가 멈춤으로 바뀌지 않는 대신 「세션 끄기」 위에 선다. 턴이 도는 중이고 멈추는·
         끄는 중이 아닐 때만(넓은 창은 CSS 가 숨긴다 — 지금 줄의 멈춤이 그대로다). 다른 이슈 대화에는 이 줄이 없다 */
      hide(q1(menu, '[data-act=stop]'), !(st.kind === 'busy' && !st.sub && !st.lost));
      hide(q1(menu, '[data-act=find]'), !(root.tkFind || (window._sw && window._sw.open)));
      var tv = window.talkView, tz = window.talkZoom, vs = q1(menu, '.tk-mvs');
      if (vs && tv && tv.VIEWS && tv.get) {
        var pct = Math.round((tz && tz.get ? tz.get() : 14) / 14 * 100);
        setText(vs, tv.VIEWS[tv.get()][0] + ' · ' + pct + '%');
      }
    }

    /* 단추가 말한 PC 를 함께 보낸다 — 그사이 뜰 PC 가 바뀌었으면 말한 곳에 뜬다. 다른 PC 를 말하지 않았으면 칸이 없다 */
    function launchPc(f, pc){
      var x = q1(f, 'input[name=pc]');
      if (!pc) { if (x) x.remove(); return; }
      if (!x) { x = document.createElement('input'); x.type = 'hidden'; x.name = 'pc'; f.appendChild(x); }
      x.value = pc;
    }

    /* 닿지 않는 PC 의 세션(이슈 #20676) — 세션을 건드리는 줄은 숨기지 않고 잠그고, 까닭을 메뉴 맨 위에 세운다 */
    var awayEl = null, awayOn = false;
    function away(why){
      if (!why && !awayOn) return;
      awayOn = !!why;
      ['kill', 'stop', 'relay-now', 'model'].forEach(function(k){
        var b = q1(menu, '[data-act=' + k + ']');
        if (b && why) b.setAttribute('aria-disabled', 'true'); else if (b && k !== 'model') b.removeAttribute('aria-disabled');
      });
      if (!awayEl) {
        awayEl = document.createElement('div');
        awayEl.className = 'tk-maway';
        menu.insertBefore(awayEl, menu.firstChild);
      }
      awayEl.hidden = !why;
      setText(awayEl, why);
    }

    /* 작성 줄 위 알림 한 줄(결정 5·23) — `n` 은 `noteText` 의 꼴, `o` 는 {icon, fill, undo(), retry(), ms(머무는 시간, 없으면 `K.note`)}. 새 알림이 앞 것을 갈고, 붉지 않으면
       `K.note` 뒤에 걷힌다. 붉은 줄(안 닿음·오류)은 다음 알림까지 남는다 */
    var shown = null, noteT = null;
    function note(n, o){
      if (!slot) return;
      o = o || {};
      clearTimeout(noteT);
      var ic = n.bad ? icon('report_problem') : o.icon === 'push_pin' ? icon('push_pin', !!o.fill) : icon('check');
      var act = n.undo && o.undo ? 'undo' : n.retry && o.retry ? 'retry' : '';
      shown = {n: n, undo: o.undo, retry: o.retry};
      slot.innerHTML = '<div class="tk-note' + (n.bad ? ' bad' : '') + '">' + ic + '<span class="t">' + esc(n.t) + '</span>'
        + (act ? '<button type="button" class="btn sm ghost" data-tn="' + act + '">' + (act === 'undo' ? '되돌리기' : '다시') + '</button>' : '')
        + '</div>';
      if (!n.bad) {
        var mine = shown;
        noteT = setTimeout(function(){ if (shown === mine) unnote(); }, o.ms || K().note);    /* `o.ms` — 보내기 전 글 지우기의 10초 되돌리기(#20289) */
      }
    }
    function unnote(){ shown = null; clearTimeout(noteT); if (slot) slot.textContent = ''; }
    if (slot) slot.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-tn]') : null, cur = shown;
      if (!b || !cur || !guard()) return;
      var f = b.getAttribute('data-tn') === 'undo' ? cur.undo : cur.retry;
      if (f) f();
    });

    /* 고정(결정 5, 판정 14) — 바로 저장한다. 해제는 사슬의 고정을 모두 풀고, 한 건이고 이 이슈일 때만 되돌리기(풀린 차례를 싣는다) */
    var pinBusy = false;
    function pin(on, o){
      o = o || {};
      if (pinBusy) return;
      pinBusy = true;
      var data = {on: on ? '1' : '0'};
      if (on && o.rank !== undefined && o.rank !== null && o.rank !== '') data.rank = String(o.rank);
      api.post(url('pin'), data).then(function(res){
        pinBusy = false;
        var j = res.j || {};
        if (res.status === 200) {
          menu.dataset.pinned = j.pinned ? '1' : '0';
          sync();
          buzz();
          if (j.pinned) { note(noteText('pin-on'), {icon: 'push_pin', fill: true, undo: function(){ pin(false, {undo: true}); }}); return; }
          var ids = j.ids || [], own = ids.length === 1 && String(ids[0]) === iid, rank = (j.ranks || {})[iid];
          note(noteText('pin-off', {n: ids.length, own: own}),
               {icon: 'push_pin', undo: own ? function(){ pin(true, {rank: rank, undo: true}); } : null});
        } else if (o.undo) note(noteText('undo-fail', {t: j.error || (res.status ? 'HTTP ' + res.status : '관제소에 닿지 않았다')}));
        else if (!res.status || res.status >= 500) note(noteText('pin-fail', {on: on}), {retry: function(){ pin(on, o); }});
        else note(noteText('error', {t: j.error || 'HTTP ' + res.status}));
      });
    }

    /* 이 일 지켜보기(이슈 #20791) — 이슈 화면의 단추와 같은 주소에 뜻(`act`)을 보낸다. 폰이 없어 못 켜면 까닭의 창(web/livewatch.js)이 선다 */
    var looks = 0;
    function eye(b, on){
      b.setAttribute('aria-checked', String(on));
      q1(b, '.msr').classList.toggle('msr--fill', on);
      setText(q1(b, '.l'), window.wdWatch.NAME[on ? 1 : 0]);
    }
    /* 메뉴를 열 때마다 한 번 묻는다 — 폰에서 그만뒀거나 다른 화면에서 바꿨으면 줄이 옛것이다. 못 물었으면 있던 그대로다 */
    function look(){
      var b = q1(menu, '[data-act=watch]'), mine = ++looks;
      if (!b || pinBusy || !window.fetch) return;
      fetch(b.getAttribute('data-url'), {credentials: 'same-origin', cache: 'no-store'}).then(function(r){ return r.ok ? r.json() : null; })
        .then(function(j){ if (mine === looks && !pinBusy && j && typeof j.on === 'boolean') eye(b, j.on); }, function(){});
    }
    if (window.MutationObserver) new MutationObserver(function(){ if (!menu.hidden) look(); }).observe(menu, {attributes: true, attributeFilter: ['hidden']});
    function watch(b, act){
      if (pinBusy) return;
      pinBusy = true;
      looks++;
      api.post(b.getAttribute('data-url'), {act: act, fmt: 'json'}).then(function(res){
        pinBusy = false;
        var j = res.j || {};
        if (typeof j.on === 'boolean') eye(b, j.on);
        if (j.why) { window.wdWatch.why(j.why); return; }
        if (res.status === 200) { buzz(); note(noteText('watch', {t: j.said, undo: j.undo}), {ms: 10000, undo: function(){ watch(b, 'undo'); }}); }
        else if (!res.status || res.status >= 500) note(noteText('watch-fail'), {retry: function(){ watch(b, act); }});
        else note(noteText('error', {t: j.said || 'HTTP ' + res.status}));
      });
    }

    /* ── 시트 그릇(작업 8) — 폰(sessionchat.js `phone` 과 같은 질의)이고 셸 시트가 있으면 `esqSheet`(뿌리 밖, 끌어 닫기·뒤로 가기·
       Esc 는 셸 규칙), 아니면 뿌리의 `.tk-msheet`(데스크톱은 연 손잡이 옆에 뜬 칸, 폰 대체는 바닥에 붙은 칸 — 바깥 누름·Esc·[닫기]).
       닫으면 연 손잡이로 초점을 돌린다. 메뉴 줄은 누르면 메뉴와 함께 숨으니 기준은 보이는 손잡이다(이월 9): 바닥 `.sl-m`, 아니면
       넓은 창은 머리 ⋮(`.tk-dmore`), 폰은 ＋ — 폰 ⋮ 손잡이인 서랍 「메뉴」 칸(`[data-d=menu]`, #20071 결정 18)은 닫힌 서랍 안이다.
       폰 머리 ⋮(`.tk-hmore`, #20420 ③)로 메뉴를 열었고 그 단추가 보이면 그것이다(폰 단계 칸은 머리 줄이 감춰져 ＋ 로 떨어진) ── */
    var box = q1(root, '.tk-msheet'), PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)';
    var sh = null;      /* 열린 시트 {kind: 'model'|'view', shell, anchor, draft, moved, term, over, c, last} */
    function phone(){ try { return !!(window.matchMedia && window.matchMedia(PHONEQ).matches); } catch (x) { return false; } }
    function shellEl(){ return typeof document !== 'undefined' && document.querySelector ? document.querySelector('.sheet') : null; }
    function holder(){ return sh && sh.shell ? shellEl() : box; }
    function klass(el, c, on){ if (el && el.classList && el.classList.add) { if (on) el.classList.add(c); else el.classList.remove(c); } }
    var lastBy = null;  /* 메뉴를 마지막에 연 손잡이 — 아래 ⋮ 듣개가 적는다 */
    function seen(el){ try { return !!(el && el.getClientRects && el.getClientRects().length); } catch (x) { return false; } }
    function opener(a){
      if (a && a.classList && a.classList.contains('sl-m')) return a;
      var h = q1(root, '.tk-hmore');
      if (phone() && h && lastBy === h && seen(h)) return h;
      return phone() ? q1(root, '.tk-plus') || q1(root, '.tk-dmore') : q1(root, '.tk-dmore') || q1(root, '.tk-plus');
    }
    /* 데스크톱 뜬 칸 자리 — 바닥 `.sl-m` 이면 그 바로 위, ⋮ 면 그 아래 오른쪽. 폰 대체는 바닥에 붙인다(CSS `data-at=ph`) */
    function place(a){
      if (!box || !box.style) return;
      var s = box.style, W = window.innerWidth || 1280, H = window.innerHeight || 800, r = null, at = 'ph';
      try { r = a && a.getBoundingClientRect ? a.getBoundingClientRect() : null; } catch (x) { r = null; }
      s.top = s.bottom = s.left = s.right = s.maxHeight = '';
      if (!phone() && r) {
        if (a.classList && a.classList.contains('sl-m')) {
          at = 'up'; s.bottom = Math.round(H - r.top + 8) + 'px'; s.left = Math.round(Math.max(8, Math.min(r.left, W - 368))) + 'px';
          s.maxHeight = Math.round(Math.max(160, r.top - 16)) + 'px';
        } else {
          at = 'down'; s.top = Math.round(r.bottom + 8) + 'px'; s.right = Math.round(Math.max(8, W - r.right)) + 'px';
          s.maxHeight = Math.round(Math.max(160, H - r.bottom - 16)) + 'px';
        }
      }
      if (box.setAttribute) box.setAttribute('data-at', at);
    }
    /* 그린 뒤 초점 — `sel` 칸, 빈 글이면 시트 안 자판 자리 라디오, null 이면 옮기지 않는다 */
    function focusIn(sel){
      if (sel === null) return;
      var h = holder(), f = sel ? q1(h, sel) : null;
      if (!f) f = q1(h, '[role=radio][tabindex="0"]');
      if (f && f.focus) try { f.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    /* 지금 초점이 시트 안 칸이면 그 칸의 고르개(다시 그린 뒤 같은 칸으로), 아니면 null(초점을 안 옮긴다) */
    function focusSel(){
      var a = typeof document !== 'undefined' ? document.activeElement : null, tm = a && a.getAttribute ? a.getAttribute('data-tm') : '';
      if (!tm) return null;
      var v = a.getAttribute('data-v');
      return '[data-tm="' + tm + '"]' + (v === null ? '' : '[data-v="' + v + '"]');
    }
    function show(kind, a, extra){
      shut(true);
      sh = {kind: kind, anchor: opener(a), shell: phone() && !!window.esqSheet, draft: null, moved: false, term: false, over: null, c: ''};
      Object.keys(extra || {}).forEach(function(k){ sh[k] = extra[k]; });
      var html = body(), mine = sh;
      if (sh.shell) window.esqSheet.open(html, {label: kind === 'model' ? '모델 바꾸기' : '보기 설정',
                                                onClose: function(how){ if (sh === mine) gone(mine.quiet || how === 'menu'); }});
      else if (box) {
        box.innerHTML = html;
        place(sh.anchor);
        box.hidden = false;
        void box.offsetWidth;           /* 숨김을 푼 꼴을 먼저 잡아야 열기 전환이 돈다 */
        klass(box, 'in', true);
      }
      if (sh.anchor && sh.anchor.setAttribute && sh.anchor.classList && sh.anchor.classList.contains('sl-m')) sh.anchor.setAttribute('aria-expanded', 'true');
      focusIn('');
    }
    /* 다시 그리기 — 고른 값은 그대로(빈칸 1). 셸 시트는 바꿔 끼우면 맨 위로 굴러가니 굴린 자리를 되살린다. `sel` 이 없으면
       초점이 있던 칸으로 돌아간다 */
    function redraw(sel){
      if (!sh) return;
      if (sel === undefined) sel = focusSel();
      var html = body();
      if (sh.shell) {
        var el = shellEl(), top = el ? el.scrollTop : 0;
        /* 셸 시트를 남이 갈아 끼웠다(상세 시트는 앞 것의 onClose 를 안 부른다) — 남의 시트에 쓰지 않고 손을 뗀다 */
        if (!window.esqSheet.isOpen() || (el && !q1(el, '#tk-msh-t'))) { gone(true); return; }
        if (window.esqSheet.swap(html) === false) return;
        if (el) el.scrollTop = top;
      } else if (box) box.innerHTML = html;
      focusIn(sel);
    }
    /* 닫힘 뒤 정리 — 셸 시트는 그쪽이 닫힌 뒤 `onClose` 로 여기 온다 */
    function gone(quiet){
      var a = sh && sh.anchor;
      sh = null;
      if (a && a.setAttribute && a.classList && a.classList.contains('sl-m')) a.setAttribute('aria-expanded', 'false');
      if (!quiet && a && a.focus) try { a.focus({preventScroll: true}); } catch (x) { /* 초점 못 줌 */ }
    }
    function shut(quiet){
      if (!sh) return;
      var was = sh;
      was.quiet = !!quiet;
      if (was.shell) { if (window.esqSheet.isOpen()) window.esqSheet.close(); }      /* → onClose → gone */
      else if (box) { klass(box, 'in', false); box.hidden = true; box.innerHTML = ''; }
      if (sh === was) gone(quiet);
    }
    function body(){ return sh.kind === 'model' ? modelHtml(sheet(mfacts()), sh.draft) : viewHtml(vfacts()); }

    /* 모델 시트의 사실 — 열 때와 `tk:state` 마다 다시 잰다. `over` 는 서버가 「그새」 다른 상태를 알린 때(409 late)의 갈래이고, 화면
       상태가 그 뒤 바뀌면 걷힌다. 깨우는 중·불러오는 중 사이에는 앞 갈래를 둔다(시트가 쉬는 꼴로 뒤집히지 않게) */
    function mfacts(){
      /* 받는 세션이 바뀌면 표도 바뀔 수 있다 — 조각이 실었으면 그것이 메뉴의 것보다 새롭다 */
      var frag = q1(root, '.sc-frag'), x = d();
      var fa = function(k){ return (frag && frag.getAttribute && frag.getAttribute(k)) || ''; };
      use(fa('data-models') || x.models);
      var st = api.state(), c = cls(st), cur = parseCur(st.head);
      if (!cur && (st.sm || st.se)) cur = {name: label(st.sm, st.se), model: st.sm || '', effort: st.se || ''};
      if (c === 'rest') c = sh.c || 'off';
      if (sh.over && sh.over.base == null) sh.over.base = c;
      if (sh.over && sh.over.base !== c) { sh.over = null; sh.moved = false; }     /* 「그새」 줄도 붙잡은 갈래와 함께 걷는다 */
      sh.c = c;
      if (sh.over) c = sh.over.c;
      var next = x.pm || x.pe ? {model: x.pm || '', effort: x.pe || ''} : null;
      var dflt = x.dm || x.de ? {model: x.dm || '', effort: x.de || ''} : null;
      if (!sh.draft) {
        /* 첫 값 — 지금 모델(이름과 effort 를 다 안다), 없으면 예약, 없으면 설정 기본값. 목록 밖 모델이면 빈칸(빈칸 12) */
        var src = cur ? (cur.model && cur.effort ? cur : null) : next || dflt;
        sh.draft = {model: src ? src.model : '', effort: src ? src.effort : ''};
      }
      sh.last = {st: st, cur: cur, next: next};
      /* 받는 세션의 구동기 — 조각이 싣는다(다른 구동기를 실은 관제소만). 바꿀 세션이 없으면 안 가린다 */
      var drv = st.sid && st.relaunch !== 'launch' ? fa('data-driver') : '';
      return {c: c, term: st.opts === '0' || sh.term, fresh: st.relaunch === 'launch', nosess: !st.sid, n: st.round, cur: cur, next: next, dflt: dflt,
              draft: sh.draft, cut: cutWhat(st.tools, st.bgN, st.shell), unread: st.unread, moved: sh.moved, driver: drv};
    }
    function vfacts(){
      var tv = window.talkView, tz = window.talkZoom, tt = window.talkTheme, g = window.wdView && window.wdView.fontRows ? window.wdView.get() : {};
      var w = q1(root, '.tk-win') || q1(root, '.tk-win1');
      return {view: tv && tv.get ? tv.get() : 'b', pct: Math.round((tz && tz.get ? tz.get() : 14) / 14 * 100),
              theme: tt && tt.get ? tt.get() : 'default', gap: g.talk_gap || 0, font: g.talk_font || '', win: w && w.getAttribute ? w.getAttribute('href') || '' : ''};
    }

    function openModel(a, extra){
      /* 조정 이슈는 모델 바꾸기가 없다(빈칸 4, 이월 3) — 바닥 손잡이가 그려져 있어도 열지 않는다 */
      if (d().coord === '1' || !api.state || !DATA) return;
      show('model', a, extra);
    }
    function openView(a){ show('view', a); }

    /* 실행(결정 8·10·11·13·23, 빈칸 1·8, 판정 5) — 모두 600ms 막기·진동 10ms. 응답 갈래는 아래 `done` 이 맡는다 */
    var mBusy = false;
    function run(act){
      if (!sh || sh.kind !== 'model' || mBusy) return;
      var f = mfacts(), s = sheet(f), btn = s.btns.filter(function(b){ return b.act === act; })[0];
      if (!btn || btn.disabled || !guard()) return;
      buzz();
      var dr = {model: sh.draft.model, effort: sh.draft.effort}, cur = f.cur, st = sh.last.st, a = sh.anchor;
      var sess = !!st.sid && !f.fresh, req;
      if (act === 'now') req = api.op('model', {how: 'cut', model: dr.model, effort: dr.effort, was: cur ? cur.name : ''});
      else if (act === 'set') req = sess ? api.op('model', {how: 'swap', model: dr.model, effort: dr.effort, was: cur ? cur.name : ''})
                                        : api.post(url('model'), {model: dr.model, effort: dr.effort});
      else req = api.post(url('model'), {model: dr.model, effort: dr.effort});   /* 「다음 회차도 지금 모델」도 값을 실어 보낸다 — 예약을 지우면 발사분 모델로 뜰 수 있다 */
      mBusy = true;
      req.then(function(res){ mBusy = false; done(act, res, {dr: dr, say: s.say, sess: sess, sid: st.sid, a: a}); });
    }
    function setNext(m, e){ menu.dataset.pm = m || ''; menu.dataset.pe = e || ''; sync(); }
    function done(act, res, o){
      var j = res.j || {}, ok = res.status === 200, err = j.error || j.note || '';
      if (ok && act === 'reserve') {
        setNext(o.dr.model, o.dr.effort);
        shut();
        var prev = j.prev || {model: '', effort: ''};
        note(noteText('reserve', o.say.reserve),
             {undo: function(){ undo({model: prev.model || '', effort: prev.effort || ''}, true, false); }});
        return;
      }
      if (ok && act === 'now' && j.how !== 'swap') {
        setNext(o.dr.model, o.dr.effort);
        shut();
        note(noteText('now', o.say.now));
        api.refresh();
        return;
      }
      if (ok) {                          /* 쉬는 중·꺼짐 바꾸기 — 「끊고 지금」이 그새 쉬는 길로 간 것도 여기다(빈칸 1) */
        setNext(o.dr.model, o.dr.effort);
        shut();
        var pv = j.prev || {model: '', effort: ''}, form = {model: pv.model || '', effort: pv.effort || ''};
        if (j.how) {
          var fp = j.flags_prev || {};
          form.sid = o.sid; form.fm = fp.model || ''; form.fe = fp.effort || '';
        }
        note(noteText('set', o.say.set), {undo: function(){ undo(form, false, !!j.how); }});
        if (j.how) api.refresh();
        return;
      }
      /* 서버가 누른 때의 다른 상태를 알렸다 — 고른 값 그대로 그 꼴로 다시 그린다. 그새 시트를 닫았으면 다시 연다 */
      function again(x){
        if (sh && sh.kind === 'model') { Object.keys(x).forEach(function(k){ sh[k] = x[k]; }); redraw(''); }
        else { x.draft = {model: o.dr.model, effort: o.dr.effort}; openModel(o.a, x); }
      }
      if (res.status === 409 && j.late === 'busy') { again({moved: true, over: {base: sh && sh.c, c: 'busy'}}); return; }   /* 빈칸 1 */
      if (res.status === 409 && j.late === 'waiting') { again({moved: false, over: {base: sh && sh.c, c: 'wait'}}); return; }
      if (res.status === 409 && j.terminal) { again({moved: false, term: true}); return; }                     /* 판정 5 — 다음 회차만 */
      if (!res.status) {                                                                       /* 판정 5 — 안 닿음만 「못 바꿨다」 */
        var keep = o.dr;
        shut();
        note(noteText('model-fail'), {retry: function(){ openModel(o.a, {draft: {model: keep.model, effort: keep.effort}}); }});
        return;
      }
      shut();
      if (j.changed) {                    /* 끊고 옵션·이슈 값은 바꿨는데 이어 띄우기가 막혔다 — `mid` 가 있으면 사다리가 「전달 안 됨」을 말한다 */
        setNext(o.dr.model, o.dr.effort);
        if (!j.mid) note(noteText('error', {t: ro(o.say.now.label) + ' 바꿨다. 이어 띄우지 못했다 — ' + (err || 'HTTP ' + res.status)}));
        else unnote();                    /* 앞 실패 줄이 이 일을 말하는 것처럼 남지 않게 */
        api.refresh();
        return;
      }
      note(noteText('error', {t: err || 'HTTP ' + res.status}));       /* 502 killed 는 서버 글이 「세션은 꺼졌고 …」다 */
      if (j.killed) api.refresh();
    }
    /* 되돌리기(결정 23) — 이슈 값은 전 값(빈 값 포함)으로, 세션 길이면 그 세션 저장 옵션도(`sid`·`fm`·`fe`). 산 세션이면 옵션은 안
       건드린다(서버 `session: live`) */
    var SESS_UNDO = {failed: '세션 저장 옵션을 못 되돌렸다 — 다음 회차 값만 되돌렸다',
                     unsure: '세션 저장 옵션을 되돌렸는지 모른다 — 다음 회차 값만 되돌렸다',
                     unknown: '세션 상태를 못 읽어 세션 저장 옵션은 그대로다 — 다음 회차 값만 되돌렸다'};
    var uBusy = false;
    function undo(form, next, sess){
      if (uBusy) return;
      uBusy = true;
      api.post(url('model-undo'), form).then(function(res){
        var j = res.j || {};
        uBusy = false;
        if (res.status !== 200) {
          note(noteText('undo-fail', {t: j.error || (res.status ? 'HTTP ' + res.status : '관제소에 닿지 않았다')}));
          return;
        }
        setNext(form.model, form.effort);
        buzz();
        if (SESS_UNDO[j.session]) note(noteText('undo-fail', {t: SESS_UNDO[j.session]}));
        else {
          var n = noteText('undo', {label: label(form.model, form.effort), next: next});
          if (j.session === 'live') n.t += ' 세션은 이미 새 모델로 떴다 — 지금 세션 모델은 그대로다.';
          note(n);
        }
        if (sess) api.refresh();
      });
    }

    /* 테마 값 차례 — 시트 견본 줄과 같은 표(`wdView.THEMES`) */
    function themeVals(){ var w = window.wdView; return w && w.THEMES ? w.THEMES.map(function(t){ return t[0]; }) : []; }
    /* 보기 설정 — 값이 바뀌면 시트를 다시 그리고 메뉴의 「묶음 · 100%」를 고친다 */
    function viewAct(tm, v, e, b){
      var g = window.wdView && window.wdView.get ? window.wdView.get() : null;
      if (tm === 'th' && g && g.lock && g.lock.theme) return;
      if (tm === 'fo' && g && g.lock && g.lock.font) return;
      var tv = window.talkView, tz = window.talkZoom, tt = window.talkTheme;
      if (tm === 'v' && tv && tv.set) tv.set(v);
      else if (tm === 'z' && tz) { if (v === '0') tz.set(14); else tz.step(v === '1' ? 1 : -1); }
      else if (tm === 'th' && tt && tt.set) { tt.set(v); if (window.wdView && window.wdView.usedTheme) window.wdView.usedTheme(v); }   /* 고른 날을 적는다(이슈 #20279 판단 75) */
      else if (tm === 'g' && g) { if (v === '0') window.wdView.setGap(window.wdView.GAP_DEF); else window.wdView.stepGap(v === '1' ? 1 : -1); }
      else if (tm === 'fo' && g) window.wdView.setFont(v);
      else if (tm === 'win') {
        /* 새 창 — 머리 줄 단추(sessionchat.js `newWin`)와 같은 따로 창. 막히면 링크 기본 동작에 맡긴다. 수정키는 브라우저 몫.
           공용 부품(`web/popout.js`)으로 연다 — 같은 화면을 든 같은 이름 창이면 다시 싣지 않는다(이슈 #20297) */
        if (!(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button)) {
          var r = null, href = b.getAttribute('href') || '';     /* {win, how} — 앞으로 가져오기는 부품이 한다(web/popout.js 머리말) */
          try { r = window.wdPopout ? window.wdPopout.open(href, b.getAttribute('target') || winName(href), 'narrow') : null; } catch (x) { r = null; }
          if (r && e.preventDefault) e.preventDefault();
        }
        shut(true);
        return;
      }
      sync();
      redraw('[data-tm="' + tm + '"][data-v="' + v + '"]');
    }

    /* 시트 안 누름 — 문서에 하나(셸 시트는 뿌리 밖이다). `data-tm` 만 받고, 그 밖 누름은 뜬 칸(`.tk-msheet`)이면 바깥 누름이라 닫는다.
       시트를 여는 누름(메뉴 줄·바닥 손잡이)은 바깥이 아니다 */
    function pick(tm, v){
      if (tm === 'm') sh.draft.model = v; else sh.draft.effort = v;
      redraw('[data-tm="' + tm + '"][data-v="' + v + '"]');
    }
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('click', function(e){
        if (!sh) return;
        var t = e.target, b = t && t.closest ? t.closest('[data-tm]') : null;
        if (!b) {
          if (sh.shell) return;
          var o = t && t.closest ? t.closest('[data-act]') : null, oa = o && o.getAttribute ? o.getAttribute('data-act') : '';
          if (oa === 'model' || oa === 'viewset' || (box && box.contains && box.contains(t))) return;
          shut(true);                   /* 바깥 누름은 누른 자리가 초점을 가진다(글 칸을 누르면 거기서 쓴다) */
          return;
        }
        var tm = b.getAttribute('data-tm'), v = b.getAttribute('data-v');
        if (b.disabled || b.getAttribute('aria-disabled') === 'true') return;
        if (tm === 'shut') shut();
        else if (sh.kind === 'model' && (tm === 'm' || tm === 'e')) pick(tm, v);
        else if (sh.kind === 'model') run(tm);
        else viewAct(tm, v, e, b);
      });
      /* Esc 는 뜬 칸만(셸 시트는 그쪽 Esc), ←→↑↓ 는 라디오 칸 안에서 옮기며 고른다. 테마 라디오는 Home·End 로 첫 줄·끝 줄도(보기 설정
         판 `web/view.js` 의 라디오 묶음과 같다) */
      document.addEventListener('keydown', function(e){
        if (!sh) return;
        /* 셸 단축키(keys.js)의 Esc 가 같이 돌지 않게 잡는 단계에서 끊는다(sessionchat.js 메뉴 Esc 와 같은 꼴) */
        /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다 */
        if (e.key === 'Escape' && !sh.shell) { if (!e.defaultPrevented) { e.preventDefault(); e.stopPropagation(); shut(); } return; }
        var mv = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[e.key], t = e.target, he = e.key === 'Home' || e.key === 'End';
        var tm = (mv || he) && t && t.getAttribute ? t.getAttribute('data-tm') : '';
        if (he && tm !== 'th' && tm !== 'fo') return;
        var off = tm === 'e' ? offLevels(sh.draft.model, sh.draft.effort) : [];
        var list = tm === 'm' ? models().map(function(r){ return r[0]; })
          : tm === 'e' ? levels().filter(function(v){ return v === sh.draft.effort || off.indexOf(v) < 0; })
          : tm === 'v' ? ['b', 'l', 'a'] : tm === 'th' ? themeVals()
          : tm === 'fo' ? window.wdView.FONTS.map(function(f){ return f[0]; }) : null;
        if (!list || !list.length) return;
        e.preventDefault();
        var i = list.indexOf(t.getAttribute('data-v'));
        var nv = he ? list[e.key === 'Home' ? 0 : list.length - 1] : list[((i < 0 ? (mv > 0 ? -1 : 0) : i) + mv + list.length) % list.length];
        if (tm === 'v' || tm === 'th' || tm === 'fo') viewAct(tm, nv, e, t); else pick(tm, nv);
      }, true);
    }

    /* 메뉴 줄과 바닥 모델 손잡이(`.sl-m`) 누름 — 뿌리 위임 하나(판정 2). 끄기는 sessionchat.js 의 뿌리 위임이 확인 칸을 연다. 쉬는 줄
       (`aria-disabled`)·조정 이슈의 모델(이월 3)은 아무것도 안 한다 */
    root.addEventListener('click', function(e){
      var b = e.target && e.target.closest ? e.target.closest('[data-act]') : null;
      if (!b || (root.contains && !root.contains(b))) return;
      var act = b.getAttribute('data-act');
      if (act === 'pin') { if (guard()) pin(d().pinned !== '1'); }
      else if (act === 'watch') { if (guard()) watch(b, b.getAttribute('aria-checked') === 'true' ? 'off' : 'on'); }
      else if (act === 'relaunch') {
        var f = q1(menu, 'form.tk-launchf');
        if (!f || !guard()) return;
        buzz();
        launchPc(f, api.state().relaunchPc || '');
        if (typeof f.requestSubmit === 'function') f.requestSubmit(); else f.submit();
      } else if (act === 'find') {
        /* 「이 대화에서 찾기」 줄(#20301 판단 31) — 찾기 판(`web/talkfind.js`, 뿌리 위임으로 연다)이 없을 때만 통합 검색 창의 「화면 안」 */
        if (!root.tkFind && window._sw && window._sw.open) window._sw.open('page');
      }
      else if (act === 'model') {
        if (d().coord === '1' || b.getAttribute('aria-disabled') === 'true' || cls(api.state()) === 'rest') return;
        T.openModel(b);
      } else if (act === 'viewset') T.openView(b);
    });
    /* ⋮ 를 열면 바로 맞춘다 — sessionchat.js 의 여닫기 듣개가 먼저 돈다(먼저 묶였다) */
    [q1(root, '[data-d=menu]'), q1(root, '.tk-dmore'), q1(root, '.tk-hmore')].forEach(function(b){
      if (b) b.addEventListener('click', function(){ lastBy = b; sync(); });
    });
    /* 상태가 바뀌면 메뉴를 맞추고, 모델 시트가 열려 있으면 고른 값 그대로 다시 그린다(빈칸 1) */
    if (typeof root.addEventListener === 'function') root.addEventListener('tk:state', function(){
      sync();
      if (sh && sh.kind === 'model') redraw();
    });
    sync();
    foldHead(root, menu);
  }

  /* ── 머리 줄 접기(이슈 #20278, 단추 규칙 2.5절) ──
     제목 칸(`.tk-title`)이 FOLD_MIN 밑으로 줄면 차례대로 접는다 — ① 새 창으로 ② 대화 목록(⋮ 메뉴의 `data-fold` 줄이 대신 선다) ③ 도구 보기
     세 칸 → 한 단추 ④ 글자 크기와 보기 설정 → 「100%」 뜬 칸. 꼴은 머리 줄 class `tkf1`~`tkf4`(쌓인다)로 `web/talk.css` 가 그린다. 1024px 밑
     마우스 창은 #2245 좁은 꼴이 ①③④ 를 이미 했으므로 그 단계의 폭은 0 이고 ② 만 뜻이 있다. 폰 꼴과 조수 창은 제목 칸이 없어 접지 않는다.
     ⋮ 메뉴 줄(`data-fold` 1 새 창으로·2 대화 목록·4 보기 설정)은 그 머리 단추가 지금 안 보이면 켠다 — 접기가 감췄든 좁은 꼴이 감췄든 같다
     (이슈 #20502, 접은 폭으로 가리면 좁은 꼴에서 두 동작이 메뉴에도 없었다).
     재는 일은 늘 다 편 꼴에서 시작해 한 번의 그리기 안에서 끝난다(중간 꼴은 안 보인다). 지켜보는 것은 접기로 폭이 바뀌지 않는 것들뿐이라
     (머리 줄, 접지 않는 자식) 접은 결과가 다시 재기를 부르지 않는다 */
  var FOLD_MIN = 240, FOLD_PLAIN = 200, FOLD = 4;      /* 일반 대화(이슈 #20544)는 목록 옆 칸이라 머리가 좁다 — 시안의 단추 다섯이 다 서는 값 */
  function foldHead(root, menu){
    var hd = q1(root, '.hd'), title = q1(hd, '.tk-title'), fz = q1(hd, '.tk-fz'), fz1 = q1(hd, '.tk-fz1'), th = q1(hd, '.tk-th');
    if (!title || !fz || !fz1 || !title.getClientRects || !window.ResizeObserver) return;
    var min = root.dataset.place ? FOLD_PLAIN : FOLD_MIN;
    var views = q1(hd, '.tk-views'), view1 = q1(hd, '.tk-view1'), more = q1(hd, '.tk-dmore'), at = 0, lastW = 0;
    var heads = {1: q1(hd, '.tk-win'), 2: q1(hd, '.tk-tl'), 4: th};
    function on(el){ return !!(el && el.getClientRects().length); }
    function put(n){
      for (var i = 1; i <= FOLD; i++) { if (i <= n) hd.classList.add('tkf' + i); else hd.classList.remove('tkf' + i); }
      at = n;
    }
    function wide(){ return title.getBoundingClientRect().width; }
    function rows(mouse){
      Array.prototype.forEach.call(menu.querySelectorAll('[data-fold]'), function(x){
        var b = heads[x.getAttribute('data-fold')];
        x.hidden = !mouse || !b || on(b);
      });
    }
    function pop(open){
      if (open) root.classList.add('fzpop'); else root.classList.remove('fzpop');
      fz1.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    /* 글자 크기를 만지는 동안 ④ 를 그대로 두나 — 크기를 바꾸면 머리 줄 그림도 커져서, 누르던 단추가 손 밑에서 뜬 칸으로(또는 거꾸로) 옮겨 간다.
       뜬 칸이나 보기 설정 판이 열려 있거나, 창 폭은 그대로인데 초점이 세 칸 안에 있을 때다. 끝나면(아래 듣개) 다시 잰다 */
    function held(a, w){
      return fz1.getAttribute('aria-expanded') === 'true' || !!(th && th.getAttribute('aria-expanded') === 'true') || (w === lastW && fz.contains(a));
    }
    /* 아이콘 폰트가 왔나 — 오기 전에는 아이콘 이름이 글자 폭을 차지해 접을 것이 없는 줄도 접힌다. 폰트가 오면 ⋮ 단추의 폭이 바뀌어 다시 잰다 */
    function inked(){
      var ic = q1(more, '.msr'), f = document.fonts;
      try { return !ic || !f || !f.check || f.check('18px ' + getComputedStyle(ic).fontFamily, 'more_horiz'); } catch (x) { return true; }
    }
    /* 초점이 있던 단추가 숨었을 때 이어받을 자리 — 같은 일을 하는 단추, 없으면 ⋮ */
    function heir(a){
      if (menu.contains(a)) return menu;
      if (views && views.contains(a)) return view1;
      if (a === view1) return q1(views, '[aria-pressed=true]');
      if (a === fz1) return q1(fz, '[data-fz=reset]');
      return a === th ? fz1 : more;
    }
    function fit(){
      if (root.isConnected === false) return;
      var a = document.activeElement, was = at, w = hd.clientWidth, gains = [], n, i, x, v;
      if (!on(title) || !inked()) { put(0); rows(on(title)); lastW = w; return; }    /* 폰 꼴·조수 창, 아이콘 폰트가 아직 안 온 때 */
      if (root.classList.contains('fzpop') && !on(fz1)) pop(false);             /* 창을 넓혀 뜬 칸이 없어졌다 — 남은 표를 지운다 */
      put(0);
      x = v = wide();
      if (v < min) for (i = 1; i <= FOLD; i++) { put(i); gains.push(wide() - x); x = wide(); }
      n = foldSteps(v, gains, min);
      if (held(a, w)) n = was === FOLD ? FOLD : Math.min(n, FOLD - 1);
      put(n);
      lastW = w;
      rows(true);
      if (!a || a === document.body || !(hd.contains(a) || menu.contains(a))) return;
      if (!on(a) && fz.contains(a)) pop(true);                                  /* 창이 좁아져 세 칸이 접혔다 — 뜬 칸을 열어 그 단추에 남는다 */
      if (!on(a)) { a = heir(a); if (!on(a)) a = more; }
      if (a && a !== document.activeElement) a.focus({preventScroll: true});
    }
    var ro = new ResizeObserver(fit);
    [hd].concat(['.tk-id', '.tk-sec', '.tk-secpick', 'nav.faces', '.tk-find', '.tk-dock', '.tk-dmore'].map(function(s){ return q1(hd, s); }))
      .forEach(function(x){ if (x) ro.observe(x); });
    if (window.MutationObserver) {
      new MutationObserver(fit).observe(title, {childList: true, characterData: true, subtree: true});
      var mo = new MutationObserver(fit);
      [fz1, th].forEach(function(x){ if (x) mo.observe(x, {attributes: true, attributeFilter: ['aria-expanded']}); });
    }
    /* 세 칸에서 나갔다 — 다른 머리 단추를 누르는 중이면 그 누름이 끝난 뒤에 잰다(누르는 사이 단추가 움직이면 누름이 빗나간다) */
    fz.addEventListener('focusout', function(e){ if (!fz.contains(e.relatedTarget)) setTimeout(fit, 300); });
    /* 1024px 경계 — 꼴(위 ①③④)은 바뀌는데 머리 줄 폭은 그대로일 수 있다(셸 밖 문서는 창 820~1179px 에서 머리 줄이 820px 로 고정이다).
       그러면 ResizeObserver 가 안 돌아 좁은 제목이 그대로 남는다 */
    var mq = window.matchMedia ? window.matchMedia('(max-width:1023px)') : null;
    if (mq && mq.addEventListener) mq.addEventListener('change', fit);
    fit();
  }

  if (typeof document === 'undefined') return;
  bind(document.getElementById('sessionchat'));
})();
