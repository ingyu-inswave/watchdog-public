/* findpress.js — 폰 하단 「검색」 칸의 누름(이슈 #20619). 설정이 「화면 필터 먼저」면 두 단계다 — 첫 누름은 이 화면의 필터 칸(`f` 키와 같은
   칸), 그 칸에 커서가 있을 때 누르면 둘째 누름이라 친 글을 실은 통합 검색이다. 공장값 「바로 통합 검색」은 한 번에 연다(이슈 #20646).
   상태마다 할 일은 `pure` 하나가 정한다.
   셸 번들(화면 문서)과 단계 껍데기 문서가 함께 싣는다. 화면 문서는 누름을 처리하고(`press`) 「지금 커서가 이 화면의 찾기 칸에 있나」를
   재며(`state`), 하단 줄이 선 문서는 그 답으로 칸의 꼴을 바꾼다(`paint`). 누름은 껍데기에서는 `web/stage.js` `onNavClick` 이, 끈 폰에서는
   `web/searchwin.js` 의 `data-swopen` 듣개가 부른다. 설정 `nav.find` 는 누른 칸의 `<nav data-find>` 로 온다(`screen` | `all`). */
(function(){
  if(typeof window==='undefined')return;
  var W=window, D=W.document;
  var PHONE='(max-width:1179px) and (pointer:coarse)';
  var KBD=120, SLOP=8;          /* 자판 판정(web/stage.js T.kbd 와 같은 값)과 「그새 안 굴렸다」의 폭 */
  /* 칸을 고르는 차례 — web/keys.js focusFind 와 같다(그물 tests/test_findpress_js.py). keys.js 는 단축키를 끄면 안 실려 여기 따로 둔다 */
  var ORDER=['[data-wd-filter]:not([data-wd-nokey])', '#codef', '[data-wd-find]'];
  var LAYERS='dialog[open],html.sw-open .sw-layer,.sheet.on,[role=dialog]:not([hidden]):not(dialog)';
  var st=null;                  /* 첫 누름이 적어 둔 것 — {f, y 누르기 전 자리, at 커서를 준 뒤 자리, folded 접힌 것을 폈나} */

  /* 누르면 할 일 — 위에서부터 처음 맞는 줄 하나(설계 search-decisions.md 3절의 열 줄) */
  function pure(s){
    if(!s.phone||s.mod)return 'keep';        /* 1 폰이 아니거나 보조 키·가운데 단추 — 지금 그대로 */
    if(!s.ready)return 'keep';               /* 2 화면이 아직 안 실렸거나 못 불러왔다 */
    if(s.page)return 'page';                 /* 3 `/search` 화면 — 그 칸에 커서 */
    if(s.open)return 'window';               /* 4 통합 검색 창이 열려 있다 — 그 칸에 커서 */
    if(s.mode==='all')return 'all';          /* 5 설정이 「바로 통합 검색」 */
    if(s.own)return 'second';                /* 6 둘째 누름 */
    if(s.covered)return 'all';               /* 7 다른 층이 덮었다 — 가린 칸에 커서를 두지 않는다 */
    if(s.field)return 'first';               /* 8 첫 누름 */
    if(s.talk)return 'talk';                 /* 9 대화 면 — 「이 대화에서 찾기」 */
    return 'all';                            /* 10 */
  }

  function phone(){ return !!(W.matchMedia&&W.matchMedia(PHONE).matches); }
  function vis(e){ return !!e&&e.offsetParent!==null; }
  /* 접힌 이슈 필터 칸(web/issuefind.js) — 펴면 보이니 있는 것으로 친다 */
  function folded(e){
    var l=W._wfUnfold&&e.closest?e.closest('[data-wf-fold=closed]'):null;
    return !!l&&vis(l.parentNode);
  }
  function field(){
    var qs=[D.querySelectorAll(ORDER[0]), [D.getElementById(ORDER[1].slice(1))], D.querySelectorAll(ORDER[2])], i, j, e;
    for(i=0;i<qs.length;i++)for(j=0;j<qs[i].length;j++){ e=qs[i][j]; if(e&&(vis(e)||folded(e)))return e; }
    return null;
  }
  /* 덮은 층 — keys.js layered() 는 폰에서 늘 참이다(닫힌 메뉴 시트가 visibility:hidden 인 채 자리를 갖는다). 보이는 것만 센다.
     드로어(`#mtog`)는 대화 상자 표식이 없어 따로 본다 */
  function covered(){
    var m=D.getElementById('mtog');
    if(m&&m.checked)return true;
    return Array.prototype.some.call(D.querySelectorAll(LAYERS), function(e){
      return !!e.getClientRects().length&&W.getComputedStyle(e).visibility!=='hidden';
    });
  }
  function talk(){ var r=D.getElementById('sessionchat'); return r&&r.tkFind&&r.tkFind.open?r:null; }
  /* 커서가 이 화면의 찾기 칸에 있나 — `data-fdq` 는 「이 대화에서 찾기」 판의 칸 */
  function own(a){ return !!a&&a!==D.body&&(a===field()||(!!a.matches&&a.matches('[data-fdq]'))); }
  function state(){
    var a=D.activeElement, on=!D.querySelector('[data-swpage]')&&own(a);   /* `/search` 화면은 눌러도 그 칸이라 둘째 누름이 없다 */
    return {on:on, q:on?String(a.value||'').trim():''};
  }
  /* 찾기가 끝났다 — 빈 채면 폈던 필터를 접고, 그새 안 굴렸으면 누르기 전 자리로 */
  function finish(a){
    var s=st, q=String(a.value||'').trim(), stay;
    st=null;
    a.blur();
    if(q||!s||s.f!==a)return;
    stay=Math.abs(W.scrollY-s.at)<=SLOP;
    if(s.folded&&W._wfFold)W._wfFold(a);
    if(!stay||W.scrollY===s.y)return;
    /* 되돌리는 굴림은 끈 폰의 하단 줄을 접는다(web/sheet.js onScroll — 내림으로 읽는다). 그 듣개 뒤에 서서 다시 세운다 */
    W.addEventListener('scroll', function(){ D.body.classList.remove('navhide'); }, {once:true, passive:true});
    W.scrollTo(0, s.y);
  }
  /* 누름 하나 — 처리했으면 true, 「지금 그대로」면 false(부른 쪽이 하던 대로 한다). `o` = {mode: nav.find 값, mod: 보조 키·가운데 단추} */
  function press(o){
    var a=D.activeElement, mine=own(a), f=field(), r=talk(), p, q, m;
    var act=pure({phone:phone(), mod:!!(o&&o.mod), ready:!!W._sw, page:!!D.querySelector('[data-swpage]'),
                  open:!!(W._sw&&W._sw.isOpen()), mode:o&&o.mode, own:mine, covered:!mine&&covered(), field:!!f, talk:!!r});
    if(act==='keep')return false;
    if(act==='page'){ p=D.querySelector('[data-swpage] [data-wd-find]'); if(!p)return false; p.focus(); p.select(); return true; }
    if(act==='first'){
      st={f:f, y:W.scrollY, at:0, folded:folded(f)};
      if(st.folded)W._wfUnfold(f);
      f.focus(); if(f.select)f.select();           /* 누른 손짓 안에서 줘야 폰 자판이 뜬다 */
      st.at=W.scrollY;
      return true;
    }
    if(act==='talk'){ r.tkFind.open(null); return true; }
    m=D.getElementById('mtog'); if(m&&m.checked)m.checked=false;
    if(act==='second'){
      q=String(a.value||'').trim();
      finish(a);
      W._sw.open(null, q?{q:q, noback:true}:{noback:true});   /* 닫아도 필터로 커서를 돌려보내지 않는다 — 돌려보내면 첫 누름이 없어진다 */
      return true;
    }
    W._sw.open();                                   /* window · all */
    return true;
  }
  function done(){ var a=D.activeElement; if(own(a))finish(a); }      /* 자판이 내려갔다 */

  /* ── 하단 줄이 선 문서 — 칸의 꼴. `s` 는 화면 문서의 state() 값(없으면 꺼짐) ── */
  function cell(){ return D.querySelector('body>nav:not(.sg-faces):not(.faces) a.nsearch'); }
  function paint(s){
    var c=D.body&&cell(), two, on, q, key, l, b, t, i;
    if(!c)return;
    two=phone()&&c.parentNode.getAttribute('data-find')!=='all';
    on=two&&!!(s&&s.on); q=on?s.q:'';
    D.body.classList.toggle('findon', on);
    key=(two?'2':'1')+(on?'+':'-')+q;
    if(c._find===key)return;
    c._find=key;
    l=c.querySelector('.ntl');
    if(!on){
      l.textContent='검색';
      c.removeAttribute('aria-label');
      if(two)c.setAttribute('aria-description', '이 화면에 필터 칸이 있으면 그 칸으로 간다. 한 번 더 누르면 통합 검색');
      else c.removeAttribute('aria-description');
      return;
    }
    b=D.createElement('span'); b.className='fs'; b.textContent='통합 검색';     /* 자판이 없을 때의 칸 글 */
    t=D.createElement('span'); t.className='fl';                               /* 자판 위 띠의 글 */
    if(q){ i=D.createElement('i'); i.textContent=q; t.append('통합 검색에서 「', i, '」 찾기'); }
    else t.textContent='한 번 더 누르면 통합 검색';
    l.textContent=''; l.append(b, t);
    c.setAttribute('aria-label', q?'통합 검색에서 「'+q+'」 찾기':'통합 검색');
    c.removeAttribute('aria-description');
  }
  /* 화면 문서의 커서·글이 바뀌었다 — 단계 껍데기의 칸 문서면 껍데기에, 아니면 이 문서의 하단 줄에 */
  function tell(){
    var G=null;
    try{ if(W.parent&&W.parent!==W&&W.parent.wdStage&&W.parent.wdStage.find)G=W.parent.wdStage; }catch(x){}
    if(G)G.find(); else paint(state());
  }
  /* 단계 이동을 끈 문서 — 자판이 화면을 줄이지 않고 덮으니 visualViewport 로 재고 하단 줄을 자판 위(`--findkb`)로 올린다. 폭이 바뀐
     것(화면 돌리기)은 자판이 내려간 것으로 치지 않는다 */
  function watch(){
    var v=W.visualViewport, max=0, wid=0, up=false;
    if(!v||W.parent!==W||D.body.classList.contains('stage-shell'))return;
    function measure(){
      var h=v.height*v.scale, turn=W.innerWidth!==wid, now;
      wid=W.innerWidth; max=turn?h:Math.max(max, h);
      now=!turn&&max-h>KBD;
      D.documentElement.style.setProperty('--findkb', Math.max(0, W.innerHeight-v.height-v.offsetTop)+'px');
      if(now===up)return;
      up=now;
      D.body.classList.toggle('findkb', up);
      if(!up&&!turn)done();
    }
    v.addEventListener('resize', measure); v.addEventListener('scroll', measure); W.addEventListener('resize', measure);
    measure();
  }

  W.wdFind={press:press, state:state, done:done, pure:pure, field:field, paint:paint};
  if(!D||!D.addEventListener)return;
  ['focusin', 'focusout', 'input'].forEach(function(k){
    D.addEventListener(k, function(){
      setTimeout(function(){ if(st&&D.activeElement!==st.f)st=null; tell(); }, 0);
    });
  });
  /* 둘째 누름 차례의 칸은 누를 때 커서를 붙잡는다 — 안 그러면 mousedown 에서 필터 칸이 초점을 잃어 첫 누름이 되풀이된다 */
  D.addEventListener('mousedown', function(e){
    var c=e.target&&e.target.closest?e.target.closest('body>nav a.nsearch'):null;
    if(c&&D.body.classList.contains('findon'))e.preventDefault();
  }, true);
  function boot(){ paint(state()); watch(); }
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded', boot); else boot();
})();
