/* 보는 저장소(이슈 #20179 판 4 작업 7) — 고르개 판과 범위를 바꾸는 누름 하나. 정본은 specs/2026-12-09-repo-switch-mockups/r2/decisions.md
   (판단 4·5·9·14·33·35·50·57·58·71·76·77·78·80·82·83)와 계획 판 4 갈림길 3·4 다. 드로어 바로 뒤에 서는 자산이고(`ui._drawer_wrap`), 드로어 없는
   칸 문서는 `ui.page` 가 따로 싣는다.
     1. `[data-scope-open]`(레일 고르개·폰 이름표·「다른」 칩·레일 「다른 저장소」 줄·메뉴 시트 줄·표시줄 첫 칸·결정 빈 상태 「저장소 고르기」)을
        누르거나 `g r`(web/keys.js `chord`)이면 판을 연다. 판은 열 때마다 `GET /scope/picker` 조각을 받는다. 데스크톱은 누른 것에 붙은
        겹판(`.scp-pop`), 폰((max-width:1179px) and (pointer:coarse) — 셸 sheet.js 와 같은 질의)은 셸 상세 시트(window.esqSheet)다.
        판 안: 숫자 0~9(`data-scope-key`)·↑↓·Enter·Esc, Tab 은 판 안에서만 돈다. 등록이 여섯 이상이면 거르기 칸(치는 대로 거른다).
     2. 줄을 고르면 `POST /scope`(사외 길은 5). 사외 길 표지 없이 409 를 받으면(쿠키가 안 남는다) 그 범위의 잠시 보기 주소로 간다(갈림길 3). 되면 판을 닫고 이름을 갈고
        앞 목록을 흐린 채 본문을 다시 받는다 — 주소·방문 기록은 그대로다(판단 71). 다시 받기가 실패하면 앞 범위로 `POST /scope` 를 되돌리고
        보던 화면을 둔다(판단 35, 갈림길 4). 끝나면 메뉴 숫자와 상태 표시줄을 다시 묻는다.
     3. `a[data-scope-to]`(차례별 「안 정함 n」·빈 상태 링크)는 그 낱말로 `POST /scope` 를 보내고, 되면 `wd:scope`(by 'pick', 이름은
        `data-scope-label`)를 쏜 뒤 주소의 잠시 보기(`repo=`)를 빼고 다시 싣는다. 못 바꾸면(409 포함) 링크 주소(그 범위의 잠시 보기)로 간다.
        사외 길은 POST 없이 탭 주소를 갈고 쏜 뒤 그 범위 주소로 간다. 옛 화면별 인라인 스크립트(`SCOPE_TO_JS`)를 이 하나로 모았다.
        잠시 보기 띠의 「X로 바꾸기」·범위 밖 이슈 머리의 「X로 바꾸기」도 이 링크다(작업 8).
     4. 잠시 보기(작업 8 — 판단 26·48·72, 서버가 띠를 세운 화면만 `<html data-peek-word>`): 목록 링크·같은 화면 보기 바꾸기·GET 폼에 `repo=` 를
        잇고(레일·하단 탭·메뉴 시트·서브탭·검색 창은 잇지 않는다 — 메뉴로 옮기면 풀린다), 나중에 끼운 조각도 잇는다. `Esc` 는 `repo=` 를 뺀
        주소로 간다(띠의 「돌아가기」). 판에서 고르면 잠시 보기가 끝난다 — 다시 받기 전에 주소의 `repo=` 를 빼고(replaceState), 다 받으면 띠·표지를
        걷고 이은 링크를 되돌린다. 받지 못해 되돌리면 주소도 되돌린다. 기억한 범위를 다시 고르면 「돌아가기」다.
     5. 사외 길(판 6 작업 2 — r1 판단 52, 결정 20179.19, 서버가 `<html data-relay-scope="<낱말>">` 로 알린다): 중계가 쿠키를 떼므로 주소의 `repo=` 가
        그 탭의 기억이다(`scope.entry`). 고르면 `POST /scope` 없이 주소의 `repo=` 를 갈고(replaceState, 「전체」는 `repo=all`) 본문·숫자를 다시 받는다.
        `repo=` 를 다른 뜻으로 읽는 경로(SKIP — 코드·조수 등, 플러그인 경로는 문서의 `data-relay-skip`)는 탭 범위를 `wdscope=` 로 싣는다
        (`relayKey`). 서버가 Referer 로 범위를 정한 문서
        (`data-relay-fill`)는 실리자마자 제 주소에 적는다(`relayFill`).
        잇는 범위는 4 보다 넓다 — 같은 출처·접두 아래의 모든 링크와 GET 폼(레일·하단 탭·메뉴 시트·검색 창 포함, 판단 72 의 「안 붙인다」는 쿠키가
        있는 길 몫이다)과 같은 출처 GET `fetch`(조각·숫자·표시줄 — `window.fetch` 를 감싸는 자리는 여기 하나). 서버가 머리에서 이 스크립트를 먼저
        싣는다(`ui.base_head`) — 드로어 끝의 메뉴 숫자 스크립트가 실리자마자 묻기 때문이다.
     6. 한 창 여러 칸(판 6 작업 3 — r1 판단 53): 고르기가 되면 `wd:scope`(by 'pick')를 쏘고, 셸(데스크톱 칸 셸·폰 단계 껍데기)이 그것을 듣고
        다른 산 칸마다 `follow`, 셸 문서는 `mirror` 로 맞춘다(web/pane.js `scopeFollow` — 두 셸이 같은 함수다). 셸 문서에서 고르면(데스크톱 레일)
        다시 받기 대신 그 함수로 칸들을 돌린다. 판은 그 창의 칸이 둘 이상이면 `?panes=<n>` 으로 받아 바닥에 「이 창의 칸 모두가 …」가 선다.
        3 의 링크로 바꾼 것도 같은 사건을 쏘아 퍼진다. 폰 고르개(상세 시트) 위에서 고친 주소는 시트가 걷힌 뒤 다시 적는다(`afterSheet`).
   다시 받는 길: 화면이 건 받기(`wdFresh.refresh` — 이슈 목록 flow.js·머지 큐 mq.js, 참·거짓을 돌려준다) → 뿌리(`[data-fresh-root]`, 결정 화면 —
   `wdFresh.regrow`) → 따라가는 화면의 나머지(만든 순·최근 2주·규칙 — 이슈 #20293·#20806)는 같은 주소를 먼저 받아 보고 되면 다시 싣는다. 따라가지 않는 화면은 받지 않는다.
   DOM 없는 판정은 `pure` 에 모았다(tests/test_scope_js.py 가 node 로 잰다). */
(function(){
  if(window.wdScope)return;
  var PHONE='(max-width:1179px) and (pointer:coarse)';
  var FOLLOW=/^\/(issues|decisions|merge|rules|talk|river|map)\/?$/;

  /* ── 순수 판정 ── */
  /* 접두(base)를 뗀 경로가 보는 저장소를 따라가는 화면(이슈 목록 세 보기와 「최근 2주」·「전체 지도」·결정·머지 큐·규칙·대화)인가 */
  function follows(path,base){
    var p=String(path||'');
    if(base){if(p.indexOf(base+'/')!==0&&p!==base)return false;p=p.slice(base.length)||'/';}
    return FOLLOW.test(p);
  }
  /* 그 범위의 잠시 보기 주소 — 따라가는 화면이면 지금 주소에 `repo=<낱말>`, 아니면 이슈 목록에 */
  function peekUrl(href,word,base){
    var u=new URL(href);
    if(!follows(u.pathname,base)){u=new URL((base||'')+'/issues',u.href);}
    u.searchParams.set('repo',word);u.hash='';
    return u.href;
  }
  /* 지금 주소에서 잠시 보기(`repo=`)를 뺀 주소 */
  function unpeek(href){var u=new URL(href);u.searchParams.delete('repo');return u.href;}
  /* 다시 받는 길 — 'refresh'(화면 받기) · 'regrow'(뿌리) · 'probe'(받아 보고 다시 싣기) · 'none'(따라가지 않는 화면) */
  function plan(hasRefresh,hasRoot,follow){
    if(!follow)return 'none';
    return hasRefresh?'refresh':hasRoot?'regrow':'probe';
  }
  /* 화면 받기의 답 → 'ok'(참 — 갈았다) · 'fail'(거짓 — 받지 못했다) · 'later'(화면이 미뤘다 — 머지 큐 내리기를 보내는 중, 더 새 받기에
     밀림: 하던 일이 끝나면 새 범위로 받는다) · 'unknown'(그 밖 — 갈았는지 모른다: 같은 주소를 받아 보고 다시 싣는다) */
  function verdict(v){return v===true?'ok':v===false?'fail':v==='later'?'later':'unknown';}
  /* 잠시 보기 잇기(판단 72) — 링크 주소 href 를 낱말 word 의 잠시 보기로 이은 주소, 이을 것이 아니면 null. 잇는 것: 같은 출처이고 접두(base)를 뗀
     경로가 따라가는 화면이거나 그 아래(이슈 정보·대화·게이트 기록 — 판단 48 「연 이슈 정보에도 남는다」)이며 `repo=` 가 아직 없는 주소. 해시는 남긴다.
     doc 은 문서 주소다 */
  var FAMILY=/^\/(issues|decisions|merge|rules|talk|river|map)(\/|$)/;
  function carry(href,word,base,doc){
    if(!word||!href)return null;
    var u,d;
    try{d=new URL(doc);u=new URL(href,d.href);}catch(e){return null;}      /* 상대 주소(`?view=made`·`5/talk`)는 문서 주소로 푼다 */
    if(u.origin!==d.origin)return null;
    var p=u.pathname;
    if(base){if(p.indexOf(base+'/')!==0)return null;p=p.slice(base.length);}
    if(!FAMILY.test(p)||u.searchParams.has('repo'))return null;
    u.searchParams.set('repo',word);
    return u.href;
  }
  /* 사외 길 잇기(판 6 작업 2) — 같은 출처이고 접두(base) 아래인 모든 주소에 탭의 낱말을 잇는다. 「전체」(all)·빈 낱말, 조각만 있는 링크(`#…`),
     이미 `repo=` 가 있는 주소, 다른 출처(`javascript:`·`mailto:` 포함)는 null. doc 은 문서 주소다 */
  /* `repo=` 를 다른 뜻으로 읽는 경로(접두 뗀 앱 경로, 그 아래 포함) — 잇지 않는다. 서버 `scope.OTHER_REPO` 와 같은 목록이다(시험이 맞춘다):
       /code(코드 랜딩 `?repo=<키>` 옛 주소 → 그 저장소 302·모르면 404, `/code/files?repo=` 찾기 조각) · /code-inbox(`/code-inbox/targets?repo=`)
       · /secretary(「그 저장소 조수」 `?repo=<키>`) · /api(`/api/merge?repo=` 걸러 받기) */
  var SKIP=/^\/(code|code-inbox|secretary|api)(\/|$)/;
  /* 플러그인이 더한 SKIP 경로(고침 3 — `reg.scope_skip`, 서버 `scope._PLUGIN_OTHER`) — 사외 길 문서의 `<html data-relay-skip="/<접두> …">`.
     핵심이 플러그인 이름을 적지 않게 문서가 알린다. 부를 때 읽는다 */
  function skipMore(p){
    var h=document.documentElement,v=h&&h.getAttribute?h.getAttribute('data-relay-skip'):null;
    if(!v)return false;
    return String(v).split(/\s+/).some(function(x){return !!x&&(p===x||p.indexOf(x+'/')===0);});
  }
  /* 사외 길에서 그 경로의 탭 범위를 싣는 질의 이름(고침 2 — 서버 `scope._tab_key`) — SKIP 경로는 `wdscope`(그 경로의 `repo=` 는 건드리지 않는다),
     그 밖은 `repo`. 잇기(`carryAll`)·문서 주소 갈기(`relayHref` — 고르기·따라가기·셸 맞추기·데스크톱 쉬는 칸·실린 뒤 적기)가 모두 이 하나를 쓴다.
     path 는 접두(base)가 붙은 경로다 */
  function relayKey(path,base){
    var p=String(path||'');
    if(base&&(p===base||p.indexOf(base+'/')===0))p=p.slice(base.length)||'/';
    return SKIP.test(p)||skipMore(p)?'wdscope':'repo';
  }
  function carryAll(href,word,base,doc){
    if(!word||word==='all'||!href||String(href).charAt(0)==='#')return null;
    var u,d;
    try{d=new URL(doc);u=new URL(String(href),d.href);}catch(e){return null;}
    if(u.origin!==d.origin)return null;
    var p=u.pathname;
    if(base&&p!==base&&p.indexOf(base+'/')!==0)return null;
    var k=relayKey(p,base);
    if(u.searchParams.has(k))return null;
    u.searchParams.set(k,word);
    return u.href;
  }
  /* 사외 길 받기 잇기 — `fetch(input, init)` 의 주소에 낱말을 이은 주소, 이을 것이 아니면 null. 글·URL 주소의 GET(방법을 안 적은 것 포함)만 —
     `Request` 와 POST 는 그대로다 */
  function relayGet(input,init,word,base,doc){
    var s=typeof input==='string'?input:(input&&typeof input.href==='string'&&input.searchParams)?input.href:null;
    if(s==null)return null;
    if((init&&init.method?String(init.method):'GET').toUpperCase()!=='GET')return null;
    return carryAll(s,word,base,doc);
  }
  /* 사외 길 문서 주소 — 지금 주소의 범위 이름(`relayKey` — 보통 `repo=`, SKIP 경로는 `wdscope=`)을 낱말로 간다. 「전체」는 `all` 로 적는다(고침 2 —
     빼면 「Referer 를 보라」와 갈리지 않아 뒤로 가기의 낡은 Referer 가 지운 범위를 되살린다). 빈 낱말만 뺀다. 해시는 남는다 */
  function relayHref(href,word,base){
    var u=new URL(href),k=relayKey(u.pathname,base);
    if(!word)u.searchParams.delete(k);else u.searchParams.set(k,word);
    return u.href;
  }
  /* ↑↓ — 보이는 줄 n 개에서 i 의 다음 자리(돌아간다). i 가 -1 이면 아래는 첫 줄, 위는 끝 줄 */
  function step(i,n,d){if(!n)return -1;if(i<0)return d>0?0:n-1;return (i+d+n)%n;}
  /* 거르기 — 이름·키 글에 친 글이 드나(대소문자 무시) */
  function hit(text,q){q=String(q||'').trim().toLowerCase();return !q||String(text||'').toLowerCase().indexOf(q)>=0;}

  /* ── 손 ── */
  function base(){return window.WD_BASE||'';}
  /* 사외 길 낱말 — 사외 길이 아니면 null(쿠키가 있는 길), 사외 길이면 탭이 기억한 낱말(「전체」는 all) */
  function relayWord(){var h=document.documentElement;return h&&h.getAttribute?h.getAttribute('data-relay-scope'):null;}
  /* 사외 길의 같은 출처 GET `fetch` 에 탭의 낱말을 잇는다 — 부를 때의 낱말을 읽는다(고르면 바뀐다). 감싸기는 한 번만 */
  (function(){
    var f=window.fetch;
    if(relayWord()==null||typeof f!=='function'||f.wdRelay)return;
    var g=function(input,init){
      var n=null;
      try{n=relayGet(input,init,relayWord(),base(),location.href);}catch(e){}
      return f.call(window,n||input,init);
    };
    g.wdRelay=true;
    window.fetch=g;
  })();
  /* 사외 길의 스크립트 이동(검색 창 결과 열기·키 이동·조수 고르기·당겨 새로 고침 — `location.href = __off(u)` 꼴)도 같은 낱말을 잇는다.
     이동 주소를 고치는 자리는 `window.__off` 하나다 — 패널 문서(web/panel.js)는 앞의 것을 이어 부른다. 쿠키 길은 만들지 않는다 */
  (function(){
    if(relayWord()==null)return;
    var prev=window.__off;
    window.__off=function(u){
      var v=prev?prev(u):u,n=null;
      try{n=carryAll(v,relayWord(),base(),location.href);}catch(e){}
      return n||v;
    };
  })();
  function phone(){try{return !!(window.esqSheet&&window.matchMedia&&matchMedia(PHONE).matches);}catch(e){return false;}}
  function token(){
    var t=document.querySelector('[data-scope-token]');
    if(t)return t.getAttribute('data-scope-token')||'';
    t=document.querySelector('[data-token]');
    return t?t.getAttribute('data-token')||'':'';
  }
  function post(word,url,tok){
    return fetch(url||base()+'/scope',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'repo='+encodeURIComponent(word)+'&token='+encodeURIComponent(tok==null?token():tok)}).then(function(r){return r.status;});
  }
  function trig(){return document.querySelector('.dscope');}
  /* 지금 낱말 — 레일 고르개(`.dscope`), 없으면 레일 없는 데스크톱 칸 문서의 표지(`<html data-scope-now>`, `ui.page` 칸 모드 — 판 6 작업 3), 없으면 판이
     받은 낱말 */
  function nowAttr(){var h=document.documentElement;return h&&h.hasAttribute&&h.hasAttribute('data-scope-now')?h:null;}
  function curWord(){
    var t=trig();if(t)return t.getAttribute('data-scope-word')||'all';
    var h=nowAttr();if(h)return h.getAttribute('data-scope-now')||'all';
    return (box&&box.getAttribute('data-scope-current'))||'all';
  }
  function curName(){var n=document.querySelector('[data-scope-name]');return n?n.textContent:'';}
  /* 이름 갈기 — 레일 고르개·폰 이름표·메뉴 시트 줄 등 `[data-scope-name]` 과 고르개 낱말·읽는 이름 */
  function rename(word,name){
    Array.prototype.forEach.call(document.querySelectorAll('[data-scope-name]'),function(el){el.textContent=name;});
    var t=trig();
    if(t){t.setAttribute('data-scope-word',word);t.setAttribute('aria-label','보는 저장소: '+name+' — 바꾸기');}
    var h=nowAttr();if(h)h.setAttribute('data-scope-now',word);
    var c=document.querySelector('.topscope');if(c){c.setAttribute('aria-label','보는 저장소: '+name);c.toggleAttribute('data-all',word==='all');}
  }

  /* 받는 동안·실패 한 줄(판단 35) — 화면 위 가운데 한 줄. again 이 있으면 「다시 받기」 단추 */
  var line=null;
  function say(text,again,alert){
    if(line&&line.parentNode)line.parentNode.removeChild(line);
    line=null;
    if(!text)return;
    line=document.createElement('div');
    line.className='scp-line'+(alert?' bad':'');line.setAttribute('role',alert?'alert':'status');
    var b=document.createElement('span');b.textContent=text;line.appendChild(b);
    if(again){
      var x=document.createElement('button');x.type='button';x.className='btn ghost sm';x.textContent='다시 받기';
      x.addEventListener('click',function(){say('');again();});line.appendChild(x);
    }
    var z=document.createElement('button');z.type='button';z.className='scp-x';z.setAttribute('aria-label','닫기');z.textContent='×';
    z.addEventListener('click',function(){say('');});line.appendChild(z);
    document.body.appendChild(line);
  }
  function dim(on){document.documentElement.classList.toggle('scbusy',!!on);}
  /* 미룸 줄은 목록이 나중에 실제로 갈리면 걷는다 — 셸 뿌리 갈기(`wd:regrown`, web/fresh.js)·이슈 목록 갈기(`wf:swapped`, web/flow.js).
     그새 다른 줄이 섰으면 그 줄은 두고 듣기만 뗀다 */
  function laterGoes(){
    var l=line;
    function gone(){
      document.removeEventListener('wd:regrown',gone);document.removeEventListener('wf:swapped',gone);
      if(line===l)say('');
    }
    document.addEventListener('wd:regrown',gone);document.addEventListener('wf:swapped',gone);
  }

  /* 같은 주소를 받아 보고 되면 다시 싣는다 → 'ok' | 'fail' */
  function probe(){
    return fetch(location.href,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(r.status!==200)return 'fail';
      location.reload();return 'ok';
    },function(){return 'fail';});
  }
  /* 셸 문서인가(데스크톱 칸 셸 — 칸 창 목록을 건 `wdPane`, 판 6 작업 3). 셸에는 다시 받을 목록이 없다 — 칸들이 따라가며 제 것을 받는다 */
  function shellPanes(){var P=window.wdPane;return P&&typeof P.scopeWins==='function'&&typeof P.scopeFollow==='function'?P:null;}
  /* 본문 다시 받기 → 약속('ok' | 'fail' | 'later', `verdict`). 화면 받기가 모르는 답을 주면 받아 보고 다시 싣는다. 셸 문서면 칸마다 따라가게 하고
     끝이다(칸이 못 받으면 그 칸에 「다시 받기」 줄이 선다) */
  function refetch(word,name){
    var S=shellPanes();
    if(S&&word){try{S.scopeFollow(S.scopeWins(),null,word,name||'');}catch(e){}return Promise.resolve('ok');}
    var F=window.wdFresh||{};
    var how=plan(typeof F.refresh==='function',!!document.querySelector('[data-fresh-root]')&&typeof F.regrow==='function',
                 follows(location.pathname,base()));
    var p;
    try{
      if(how==='none')return Promise.resolve('ok');
      if(how==='probe')return probe();
      p=how==='refresh'?F.refresh('scope',true):F.regrow('[data-fresh-root]',true,true);   /* 받는 중인 옛 범위 받기는 끊는다 */
    }catch(e){return Promise.resolve('fail');}
    return Promise.resolve(p).then(verdict,function(){return 'fail';}).then(function(v){return v==='unknown'?probe():v;});
  }
  /* 범위가 바뀌었다고 알린다(`wd:scope`, detail {word, name, by}) — 다시 받지 않는 자리(새 이슈 판의 저장소 줄 — 이슈 #20179 판 5, 띄우기 판의
     미리 고름 — 판 6 작업 3)가 따라 고친다. by 는 'pick'(이 문서에서 골랐다 — 셸이 다른 칸에 퍼뜨린다, web/pane.js `hookScope`) ·
     'follow'(다른 칸을 따라갔다 — 다시 퍼뜨리지 않는다) */
  function told2(word,name,by){try{document.dispatchEvent(new CustomEvent('wd:scope',{detail:{word:word,name:name||'',by:by||'pick'}}));}catch(e){}}
  function counts(){
    if(window.wdMenuCnt)window.wdMenuCnt.ask(true);
    var D=window.wdDesk;if(D&&D.bar&&D.bar.refresh)D.bar.refresh();
  }

  /* ── 잠시 보기(작업 8 — 판단 24·26·48·72·81) — 서버가 띠를 세운 화면만 `<html data-peek-word>` 가 있다 ── */
  function peekWord(){var h=document.documentElement;return h&&h.getAttribute?h.getAttribute('data-peek-word')||'':'';}
  /* 잇지 않는 자리(판단 72) — 레일·하단 탭·메뉴 시트·떠 있는 메뉴·검색 창·서브탭(메뉴로 옮기면 풀린다), 띠 자신·고르개 판. 그 밖(목록의 행,
     같은 화면의 보기 바꾸기 — 만든 순 칩·차례 링크·사슬 새로 고침·결정 거르기 칩)은 잇는다 */
  var NOCARRY='.drawer,body>nav,.sheet,.fabacts,.sw-layer,.sw-sheet,[data-subnav],.secbtn,[data-peek-band],[data-nocarry],.scp-pop,.scp-line';
  /* 사외 길은 메뉴로 가는 길에도 잇는다 — 빼는 것은 일부러 표지한 자리와 고르개 판·한 줄뿐이다(판 6 작업 2) */
  var NOCARRY_RELAY='[data-nocarry],.scp-pop,.scp-line';
  function sweep(root){
    var r=relayWord(),wide=r!=null,w=wide?(r==='all'?'':r):peekWord();
    if(!w||!root||!root.querySelectorAll)return;
    var doc=location.href,list=[],skip=wide?NOCARRY_RELAY:NOCARRY,join=wide?carryAll:carry;
    if(root.matches&&root.matches('a[href],form'))list.push(root);
    Array.prototype.push.apply(list,root.querySelectorAll('a[href],form'));
    list.forEach(function(el){
      if(el.closest&&el.closest(skip))return;
      if(el.tagName==='FORM'){       /* GET 폼(만든 순 찾기 등)은 숨은 칸 하나 — 보내면 질의가 바뀌어도 잠시 보기가 남는다. 사외 길 SKIP 경로는 `wdscope` 칸 */
        var act=el.getAttribute('action')||location.pathname,k='repo';
        if(wide){try{k=relayKey(new URL(act,doc).pathname,base());}catch(e){return;}}
        if((el.getAttribute('method')||'get').toLowerCase()!=='get'||el.querySelector('input[name="'+k+'"]'))return;
        if(!join(act,w,base(),doc))return;
        var i=document.createElement('input');i.type='hidden';i.name=k;i.value=w;i.setAttribute('data-pk0','');el.appendChild(i);
        return;
      }
      if(el.hasAttribute('data-scope-to')||el.hasAttribute('data-pk0'))return;
      var h=el.getAttribute('href'),n=join(h,w,base(),doc);
      if(n){el.setAttribute('data-pk0',h);el.setAttribute('href',n);}
    });
  }
  /* 잠시 보기를 걷는다(고르개에서 고른 뒤) — 표지·띠·「이 화면만」·제목 옆 표지를 떼고, 이은 링크와 폼 칸을 처음대로 되돌린다. 표시줄 첫 칸도 다시 그린다 */
  var watch=null;
  function unpeekDom(){
    var h=document.documentElement;
    h.removeAttribute('data-peek');h.removeAttribute('data-peek-word');
    if(watch){watch.disconnect();watch=null;}
    Array.prototype.forEach.call(document.querySelectorAll('[data-peek-band],[data-peek-only]'),function(el){if(el.parentNode)el.parentNode.removeChild(el);});
    uncarry();
    try{var B=window.parent&&window.parent!==window&&window.parent.wdDesk&&window.parent.wdDesk.bar;if(B&&B.repeek)B.repeek();}catch(e){}
  }
  /* 이은 링크와 폼 칸을 처음대로 되돌린다 */
  function uncarry(){
    Array.prototype.forEach.call(document.querySelectorAll('[data-pk0]'),function(el){
      if(el.tagName==='INPUT'){if(el.parentNode)el.parentNode.removeChild(el);return;}
      el.setAttribute('href',el.getAttribute('data-pk0'));el.removeAttribute('data-pk0');
    });
  }
  /* 폰 고르개는 상세 시트라 기록 칸 하나(`{esqSheet:1}`) 위에서 고른다 — 닫기가 그 칸을 뒤로 걷으면(web/sheet.js `rewind`, 비동기) 그 칸에 적은 주소가
     함께 사라진다. 걷힌 뒤 내려앉은 칸에 그때 at() 이 내는 주소를 다시 적는다(null 이면 안 적는다). 사외 길 `relaySet` 과 쿠키 길 잠시 보기 끝내기
     (`change`, 고침 — 작업 2 고침 2 걱정 2를 폰 390 에서 재어 재현했다)가 같이 쓴다 */
  function afterSheet(at){
    try{
      if(!(history.state&&history.state.esqSheet))return;
      var again=function(){
        window.removeEventListener('popstate',again);
        var u=null;try{u=at();}catch(e){}
        if(u)try{history.replaceState(history.state,'',u);}catch(e){}
      };
      window.addEventListener('popstate',again);
    }catch(e){}
  }
  /* 사외 길 — 탭의 낱말을 갈고(표지·주소) 이은 링크를 새 낱말로 다시 잇는다. href 를 주면 그 주소로 되돌린다(받지 못해 되돌릴 때) */
  function relaySet(word,href){
    document.documentElement.setAttribute('data-relay-scope',word);
    afterSheet(function(){var w=relayWord();return w==null?null:relayHref(location.href,w,base());});
    try{history.replaceState(history.state,'',href||relayHref(location.href,word,base()));}catch(e){}
    uncarry();sweep(document.body);
  }
  /* 사외 길 — 서버가 범위를 질의가 아니라 Referer 로 정한 GET 문서(`<html data-relay-fill>`, 고침 2)는 그 범위를 제 주소에 적는다(방문 기록은 그대로).
     그래야 이 화면의 POST·다시 싣기·뒤로 가기가 낡은 Referer 대신 주소를 본다. 표지(`data-relay-scope`)가 없으면(쿠키 길) 아무것도 안 한다 */
  function relayFill(){
    var h=document.documentElement,w=relayWord();
    if(w==null||!h.hasAttribute||!h.hasAttribute('data-relay-fill'))return;
    h.removeAttribute('data-relay-fill');
    try{history.replaceState(history.state,'',relayHref(location.href,w,base()));}catch(e){}
  }
  /* 사외 길(판 6 작업 2) — 쿠키가 안 남으니 `POST /scope` 없이 탭의 주소를 갈고 다시 받는다. 받지 못하면 주소·이름을 되돌린다 */
  function relayChange(word,name,prev,pname){
    var was=location.href;
    close();rename(word,name);dim(true);say(name+' 목록을 받는 중');
    relaySet(word);
    return refetch(word,name).then(function(v){
      dim(false);moving=false;
      if(v==='ok'){say('');counts();told2(word,name,'pick');return;}
      if(v==='later'){counts();told2(word,name,'pick');say('보는 저장소는 '+name+' — 목록은 하던 일이 끝나면 받는다');laterGoes();return;}
      relaySet(prev,was);rename(prev,pname);counts();
      say(name+' 목록을 받지 못해 보던 범위('+pname+')로 두었다',function(){change(word,name);},true);
    });
  }
  function peekStart(){
    relayFill();
    if(!peekWord()&&relayWord()==null)return;      /* 사외 길은 「전체」여도 지켜본다 — 고른 뒤 끼운 조각도 잇는다 */
    sweep(document.body);
    /* 조각(30초 다시 받기·거르기·만든 순 더 보기)이 갈아 끼운 행도 잇는다 */
    if(typeof MutationObserver==='function'&&document.body){
      watch=new MutationObserver(function(ms){
        ms.forEach(function(m){Array.prototype.forEach.call(m.addedNodes,function(n){if(n.nodeType===1)sweep(n);});});
      });
      watch.observe(document.body,{childList:true,subtree:true});
    }
  }
  /* Esc — 주소의 `repo=` 를 뺀 주소로(띠의 「돌아가기」와 같다). 다른 것이 먼저 받은 Esc(판·시트·대화창·메뉴·칸 나오기, 키 층이 행으로 돌린 것·
     숫자 답 유예 되돌림 — `defaultPrevented`, 풍선 닫기 — web/tip.js 의 `wdTipClosed`)는 건드리지 않는다 — 창 단계에서 받아 문서의 손잡이가 다 돈 뒤에 본다 */
  function editable(t){
    return !!(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName||'')));
  }
  function onEsc(e){
    if(e.key!=='Escape'||e.defaultPrevented||e.wdTipClosed||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    if(!peekWord()||box||editable(e.target))return;
    if(document.querySelector('dialog[open],details.rowmenu[open]')||document.documentElement.classList.contains('sw-open'))return;
    if(window.esqSheet&&window.esqSheet.isOpen&&window.esqSheet.isOpen())return;
    e.preventDefault();
    location.assign(unpeek(location.href));
  }

  /* 범위를 바꾼다(판단 71·35, 갈림길 3·4) */
  var moving=false;
  function change(word,name){
    var prev=curWord(),pname=curName();
    if(moving)return;
    /* 지금 범위를 다시 골랐다 — 잠시 보기 중이면 그것을 끝낸다(띠의 「돌아가기」와 같다), 아니면 판만 닫는다 */
    if(word===prev){close();if(peekWord())location.assign(unpeek(location.href));return;}
    moving=true;
    if(relayWord()!=null){relayChange(word,name,prev,pname);return;}
    post(word).then(function(st){
      if(st===409){location.assign(peekUrl(location.href,word,base()));return;}
      if(st<200||st>=300){moving=false;told('보는 저장소를 바꾸지 못했다 — '+st);return;}
      close();rename(word,name);dim(true);say(name+' 목록을 받는 중');
      /* 잠시 보기 중에 고르면 잠시 보기가 끝난다(작업 8) — 다시 받기가 새로 기억한 범위를 받게 주소의 `repo=` 를 먼저 뺀다(방문 기록은 늘리지
         않는다). 받지 못해 앞 범위로 되돌리면 주소도 되돌린다 — 띠는 다 받은 뒤에 걷는다 */
      var was=peekWord()?location.href:'',land=was?unpeek(was):'';
      if(was){afterSheet(function(){return land;});history.replaceState(history.state,'',land);}
      return refetch(word,name).then(function(v){
        dim(false);moving=false;
        if(v==='ok'){if(was)unpeekDom();say('');counts();told2(word,name,'pick');return;}
        /* 화면이 미뤘다 — 범위는 바뀌었고 목록은 하던 일이 끝나면 받는다. 되돌리지 않는다 */
        if(v==='later'){if(was)unpeekDom();counts();told2(word,name,'pick');say('보는 저장소는 '+name+' — 목록은 하던 일이 끝나면 받는다');laterGoes();return;}
        /* 받지 못했다 — 앞 범위로 되돌리고 보던 화면을 둔다. 되돌리기도 못 했으면 그렇다고 말한다(쿠키는 새 범위다) */
        return post(prev).then(function(st){return st>=200&&st<300;},function(){return false;}).then(function(back){
          counts();
          if(back&&was){land=was;history.replaceState(history.state,'',was);}
          else if(was)unpeekDom();
          if(back){rename(prev,pname);say(name+' 목록을 받지 못해 보던 범위('+pname+')로 두었다',function(){change(word,name);},true);}
          else say(name+' 목록을 받지 못했고 보던 범위('+pname+')로도 되돌리지 못했다 — 보는 저장소는 '+name+'다',
                   function(){location.reload();},true);
        });
      });
    },function(){moving=false;told('보는 저장소를 바꾸지 못했다 — 망이 끊겼다');});
  }

  /* 다른 칸에서 고른 범위를 따라간다(이슈 #20283 → 판 6 작업 3) — 두 셸이 같이 쓰는 칸 사이 따라가기(web/pane.js `scopeFollow`)가 고른 칸 말고
     산 칸마다 부른다. 쿠키는 고른 칸이 이미 바꿨으니(사외 길은 칸마다 제 주소가 기억이다) `POST /scope` 없이 이름을 갈고 본문을 다시 받는다.
     같은 문서의 따라오는 자리(띄우기 판 등)도 고치게 `wd:scope`(by 'follow')를 쏜다. 받지 못하면 그 칸에 「다시 받기」 줄을 세운다 */
  function follow(word,name){
    if(!word||word===curWord()||moving)return;
    rename(word,name);
    if(relayWord()!=null)relaySet(word);
    told2(word,name,'follow');
    (function go(){
      refetch().then(function(v){counts();if(v==='fail')say(name+' 목록을 받지 못했다',go,true);});
    })();
  }
  /* 셸 문서를 칸의 고름에 맞춘다(판 6 작업 3, web/pane.js `scopeFollow`) — 이름(레일 고르개·폰 이름표)·사외 길 표지와 주소·이은 링크(레일·하단 탭),
     메뉴 숫자·표시줄. 셸에는 다시 받을 목록이 없다. 이미 그 낱말이면(셸에서 골랐다) 아무것도 안 한다 — 사외 길은 탭 표지까지 같아야 같다(폰 단계
     껍데기는 고르개 없이 사외 길에만 이 스크립트를 싣는다) */
  function mirror(word,name){
    var r=relayWord();
    if(!word||word===curWord()&&(r==null||r===word))return;
    rename(word,name);
    if(r!=null&&r!==word)relaySet(word);
    counts();
  }

  /* ── 판 ── */
  var box=null,opener=null,pop=null;
  function told(text){
    if(!box){say(text,null,true);return;}
    var m=box.querySelector('.scp-msg');
    if(!m){m=document.createElement('p');m.className='scp-msg';m.setAttribute('role','alert');box.insertBefore(m,box.firstChild);}
    m.textContent=text;
  }
  function opts(){
    return box?Array.prototype.filter.call(box.querySelectorAll('.scp-o'),function(o){return !o.hidden;}):[];
  }
  function focusOpt(o){if(o){o.focus();if(o.scrollIntoView)o.scrollIntoView({block:'nearest'});}}
  /* 이 창의 칸 수(판 6 작업 3) — 셸(제 창이거나 위층)이 건 `wdPane.paneCount`. 셸 밖이면 1. 둘 이상이면 판 바닥에 「이 창의 칸 모두가 …」(판단 53) */
  function panes(){
    var ws=[window];
    try{if(window.parent&&window.parent!==window)ws.push(window.parent);}catch(e){}
    for(var i=0;i<ws.length;i++){
      try{var P=ws[i].wdPane;if(P&&typeof P.paneCount==='function')return +P.paneCount()||1;}catch(e){}
    }
    return 1;
  }
  function load(){
    var me=box,n=panes();
    fetch(base()+'/scope/picker'+(n>1?'?panes='+n:''),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(r.status!==200)throw new Error(r.status);
      return r.text();
    }).then(function(t){
      if(box!==me)return;
      box.innerHTML=t;
      var root=box.querySelector('[data-scope-picker]');
      if(root)box.setAttribute('data-scope-current',root.getAttribute('data-scope-current')||'all');
      var q=box.querySelector('.scp-q');
      if(q)q.addEventListener('input',function(){
        Array.prototype.forEach.call(box.querySelectorAll('.scp-o'),function(o){
          o.hidden=!hit((o.getAttribute('data-scope-name')||'')+' '+(o.getAttribute('data-scope-word')||''),q.value);
        });
      });
      if(pop)place();
      focusOpt(box.querySelector('.scp-o.on')||opts()[0]);
    },function(){
      if(box!==me)return;
      box.innerHTML='<p class="scp-msg" role="alert">고르개를 받지 못했다 <button type="button" class="btn ghost sm" data-scope-reload data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span>다시 받기</button></p>';
      var b=box.querySelector('[data-scope-reload]');
      b.addEventListener('click',function(){box.innerHTML='<p class="scp-msg">받는 중</p>';load();});
      b.focus();
    });
  }
  function place(){
    if(!pop)return;
    var a=opener&&opener.getBoundingClientRect?opener.getBoundingClientRect():null;
    var w=pop.offsetWidth,h=pop.offsetHeight,W=window.innerWidth,H=window.innerHeight;
    if(!a||(!a.width&&!a.height)){pop.style.left=Math.max(8,(W-w)/2)+'px';pop.style.top='64px';return;}
    var top=a.bottom+4;
    if(top+h>H-8)top=Math.max(8,a.top-h-4);
    pop.style.left=Math.min(Math.max(8,a.left),Math.max(8,W-w-8))+'px';pop.style.top=top+'px';
  }
  function expanded(on){var t=trig();if(t)t.setAttribute('aria-expanded',on?'true':'false');}
  /* 누른 것(없으면 보이는 고르개)에 판을 연다. 이미 열려 있으면 닫는다 */
  function open(from){
    if(box){close();return;}
    opener=from||visibleTrigger();
    var shell='<div class="scp-box" data-scope-box><p class="scp-msg">받는 중</p></div>';
    if(phone()){
      window.esqSheet.open(shell,{label:'보는 저장소',onClose:function(){box=null;expanded(false);}});
      box=document.querySelector('.sheet [data-scope-box]');
    }else{
      pop=document.createElement('div');
      pop.className='scp-pop';pop.setAttribute('role','dialog');pop.setAttribute('aria-label','보는 저장소');
      pop.innerHTML=shell;document.body.appendChild(pop);
      box=pop.querySelector('[data-scope-box]');
      place();
    }
    expanded(true);
    load();
  }
  function visibleTrigger(){
    var c=[trig(),document.querySelector('.topscope')];
    for(var i=0;i<c.length;i++)if(c[i]&&c[i].offsetParent!==null)return c[i];
    return null;
  }
  /* stay — 초점을 옮기지 않는다(판 밖 누름으로 닫을 때). 그 밖(Esc·고름·여는 단추 다시 누름)은 연 자리로 돌려준다 */
  function close(stay){
    var back=stay===true?null:opener;
    if(pop){if(pop.parentNode)pop.parentNode.removeChild(pop);pop=null;box=null;}
    else if(box){box=null;if(window.esqSheet&&window.esqSheet.isOpen())window.esqSheet.close();}
    opener=null;expanded(false);
    if(stay===true)return;
    if(back&&back.isConnected&&back.offsetParent!==null)back.focus();
    else{var v=visibleTrigger();if(v)v.focus();}
  }

  /* 누름 — 판 여는 것은 캡처로 받는다(셸이 링크를 칸으로 옮기기 전에, 표시줄 첫 칸은 `/repos` 링크다). 문서가 다 실린 뒤에 건다 — 셸 시트
     (sheet.js)의 캡처가 먼저 돌아, 시트 막을 눌러 닫은 손가락의 뒤따르는 click(그 자리의 머리 이름표에 떨어진다)을 먹은 것(`defaultPrevented`)을
     여기서 다시 열지 않는다 */
  function onClick(e){
    if(e.defaultPrevented)return;
    var t=e.target&&e.target.closest?e.target:null;if(!t)return;
    var o=t.closest('[data-scope-open]');
    if(o&&!(box&&box.contains(o))){
      if(e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
      /* 다른 자리에서 누른 손가락의 click 이 여기 떨어졌다(시트 막을 눌러 닫으면 막이 사라진 자리의 이름표로 click 이 간다) — 판을 열지 않는다.
         키보드·스크립트 누름(`detail` 0)은 그대로다 */
      if(e.detail&&stray(o))return;
      e.preventDefault();e.stopPropagation();
      if(box&&opener===o){close();return;}
      if(box)close();
      open(o);return;
    }
    var c=box&&t.closest('.scp-o');
    if(c&&box.contains(c)){e.preventDefault();change(c.getAttribute('data-scope-word'),c.getAttribute('data-scope-name')||'');return;}
    if(pop&&!pop.contains(t))close(true);      /* 겹판 밖 누름은 닫는다 — 초점은 누른 자리에 둔다(고르개로 옮기지 않는다) */
  }
  /* op — 누른 자리가 고르개 여는 것이었나. 「다른」 단추는 값이 바뀔 때 다시 지어져 pointerdown 과 click 사이에 갈릴 수 있다 — 그때 누른 옛
     단추는 새 단추 안에 없지만 다른 자리에서 온 click 이 아니다 */
  var down={el:null,at:0,op:false};
  document.addEventListener('pointerdown',function(e){
    var t=e.target;down={el:t,at:Date.now(),op:!!(t&&t.closest&&t.closest('[data-scope-open]'))};
  },true);
  function stray(o){return !!(down.el&&!down.op&&!o.contains(down.el)&&Date.now()-down.at<1000);}
  /* 그 click 앞의 터치 호환 mousedown 도 막는다 — 안 막으면 이름표가 초점을 가져간다(막만 있던 자리를 누른 것처럼 초점은 문서로 간다) */
  document.addEventListener('mousedown',function(e){
    var o=e.target&&e.target.closest?e.target.closest('[data-scope-open]'):null;
    if(o&&stray(o)){
      e.preventDefault();
      var a=document.activeElement;if(a&&a.blur&&a!==document.body)a.blur();   /* 빈 자리를 누른 것과 같게 — 초점은 문서로 */
    }
  },true);
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){document.addEventListener('click',onClick,true);});
  else document.addEventListener('click',onClick,true);
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[data-scope-to]'):null;
    if(!a||e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    e.preventDefault();
    var w=a.getAttribute('data-scope-to'),nm=a.getAttribute('data-scope-label')||'';
    /* 사외 길 — 쿠키가 안 남아 `POST /scope` 는 409 다. 탭 주소를 갈고(`relaySet`) 셸에 알린 뒤 그 범위 주소로 간다(링크 주소의 범위 이름을 그 낱말로) */
    if(relayWord()!=null){
      relaySet(w);told2(w,nm,'pick');
      var h=a.href;try{h=relayHref(a.href,w,base());}catch(x){}
      location.assign(h);return;
    }
    post(w,a.getAttribute('data-scope-url'),a.getAttribute('data-scope-token')||'').then(function(st){
      if(st<200||st>=300)throw new Error(st);
      told2(w,nm,'pick');      /* 고르개 고름과 같다 — 셸이 다른 칸을 따라가게 하고 셸 문서를 맞춘다(판 6 작업 3 고침). 이 칸은 다시 싣는다 */
      var u=unpeek(location.href);
      if(u===location.href)location.reload();else location.assign(u);
    }).catch(function(){location.assign(a.href);});
  });
  /* 판 안의 키 — 캡처로 받아 화면 키(j/k·숫자 답 등)에 안 샌다 */
  document.addEventListener('keydown',function(e){
    if(!box||e.isComposing)return;
    var typing=e.target&&e.target.classList&&e.target.classList.contains('scp-q');
    /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비킨다. 닫으면 close 가 연 자리로 포커스를 돌린다 */
    if(e.key==='Escape'){if(window._kb0?_kb0.takeEsc(e):!e.defaultPrevented&&(e.preventDefault(),true)){e.stopPropagation();close();}return;}
    if(e.ctrlKey||e.metaKey||e.altKey)return;
    var list=opts(),i=list.indexOf(document.activeElement);
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();e.stopPropagation();focusOpt(list[step(i,list.length,e.key==='ArrowDown'?1:-1)]);return;
    }
    if(e.key==='Tab'&&pop){
      var f=Array.prototype.filter.call(pop.querySelectorAll('button,input,a[href]'),function(x){return !x.disabled&&!x.hidden&&x.offsetParent!==null;});
      if(f.length){var k=f.indexOf(document.activeElement);e.preventDefault();e.stopPropagation();
        f[e.shiftKey?(k<=0?f.length-1:k-1):(k<0||k===f.length-1?0:k+1)].focus();}
      return;
    }
    if(!typing&&/^[0-9]$/.test(e.key)){
      var o=box.querySelector('.scp-o[data-scope-key="'+e.key+'"]');
      e.preventDefault();e.stopPropagation();
      if(o&&!o.hidden)change(o.getAttribute('data-scope-word'),o.getAttribute('data-scope-name')||'');
      return;
    }
    if((!typing&&e.key.length===1)||e.key==='Enter')e.stopPropagation();   /* 판이 열린 동안 글자·Enter 는 화면 키로 가지 않는다(Enter 는 고른 줄의 누름) */
  },true);
  window.addEventListener('resize',function(){if(pop)place();});
  window.addEventListener('keydown',onEsc);
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',peekStart);else peekStart();

  window.wdScope={open:function(from){open(from);},close:close,isOpen:function(){return !!box;},change:change,follow:follow,mirror:mirror,
    pure:{follows:follows,peekUrl:peekUrl,unpeek:unpeek,carry:carry,carryAll:carryAll,relayGet:relayGet,relayHref:relayHref,relayKey:relayKey,
          plan:plan,verdict:verdict,step:step,hit:hit}};
})();
