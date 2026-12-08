/* 메뉴 숫자(이슈 #20115) — 이슈·결정·머지 큐 칸에 「내가 볼 건수」를 묻고 그린다. 정본은
   specs/2026-12-08-menu-badge-20115-mockups/decisions.md 3.2·3.3 이다. `ui._drawer_wrap` 이 드로어 바로 뒤에 싣는 자산이라 드로어를 그리는
   화면이면 어디나 따라온다. HTML 에는 숫자가 없고, 화면 머리에 그려진 수도 읽지 않는다 — 늘 서버(`GET /menu-counts`)가 센 값이다.
     1. 실릴 때 `localStorage` 의 마지막 답(60초 안)을 첫 그림 전에 그리고 바로 묻는다. 이때 하단 탭은 아직 문서에 없어, 들어오는 때 그린다.
     2. 묻는 때 — 실릴 때, 뒤로가기로 되살아날 때, 보이거나 포커스를 받을 때, 이 창에서 답이 저장된 때(`ask(true)` — fresh.js 의 pendDone 과
        sessionchat.js 의 질문 카드), 보이는 동안 5초마다(포커스가 없으면 30초). 가려진 창은 묻지 않는다.
     3. 답에 없는 칸은 지금 그린 것을 두고, `null` 은 「?」, 0 은 아무것도 없다. 묻기가 60초 이어 실패하면 모두 「?」다.
     4. 안 보이는 칸은 「메뉴」와 닫힌 「도구 모두」가 대신 말한다(결정 8). 펼친 「도구 모두」의 숫자는 team.css 가 감춘다.
   숨은 글까지 `.mcnt` 안에 두어 keys.js `keyName` 과 sheet.js `labelOf` 의 이름에 개수가 섞이지 않는다. 움직임도 `aria-live` 도 없다(결정 17).
   DOM 없는 판정은 `pure` 에 모았다(tests/test_menucnt_js.py 가 node 로 잰다). */
(function(){
  if(window.wdMenuCnt)return;
  var ISSUES=/*app*/'/issues',WORD={};
  WORD[ISSUES]='내 차례';WORD[/*app*/'/decisions']='답할 결정';WORD[/*app*/'/merge']='손댈 것';
  var ASK_MS=5000,AWAY_MS=30000,STALE_MS=60000,LIMIT_MS=10000;
  var UNK='개수를 못 셌다';

  /* ── 순수 판정. 든 값 held = {at 서버 시각, n {경로: 수|null}, t 받은 때(이 기기 시각)} ── */
  function within(now,t){return typeof t==='number'&&now-t>=0&&now-t<STALE_MS;}
  /* 답 글 → {at, n} 또는 null(실패). 로그인 화면 같은 HTML 도 여기서 실패가 된다. 모양이 틀린 칸은 빠진 칸으로 친다 */
  function parse(text){
    var j=null,n={},k;
    try{j=JSON.parse(text);}catch(e){return null;}
    if(!j||typeof j.at!=='number'||!j.n||typeof j.n!=='object')return null;
    for(k in WORD)if(j.n[k]===null||(typeof j.n[k]==='number'&&j.n[k]>=0))n[k]=j.n[k];
    return {at:j.at,n:n};
  }
  /* 저장해 둔 답 — 60초 안의 것만 */
  function saved(raw,now){
    var h=parse(raw),j;
    if(!h)return null;
    j=JSON.parse(raw);
    return within(now,j.t)?{at:h.at,n:h.n,t:j.t}:null;
  }
  /* 엇갈린 두 답은 서버 시각이 늦은 쪽이 이긴다. 든 값을 받은 지 60초가 넘었으면 새 답이 이긴다(서버 시계가 뒤로 간 때 붙들리지 않게).
     새 답에 없는 칸은 든 값을 둔다 */
  function merge(held,got,now){
    var n={},k;
    if(held&&held.at>got.at&&within(now,held.t))return held;
    for(k in WORD){
      if(got.n[k]!==undefined)n[k]=got.n[k];
      else if(held&&held.n[k]!==undefined)n[k]=held.n[k];
    }
    return {at:got.at,n:n,t:now};
  }
  /* 칸에 그릴 값 — 수, null(「?」), undefined(아직 모른다: 그린 것을 둔다). lost 는 묻기가 이어 실패한 길이(첫 실패에서 마지막 실패까지 ms,
     실패 중이 아니면 null). 지금 시각으로 재지 않는다 — 가려졌다 돌아온 창이 묻기도 전에 「?」를 그린다 */
  function shown(held,lost,path){
    var v=held?held.n[path]:undefined;
    if(lost!=null&&(v===undefined||lost>=STALE_MS))return null;
    return v;
  }
  /* 안 보이는 칸들을 대신 말하는 값(결정 8) — 못 센 칸이 있으면 「?」, 이슈가 안에 있으면 이슈 수, 없으면 합. 아직 모르는 칸이 있으면
     모자란 합을 그리지 않는다 */
  function speak(paths,val){
    var sum=0,i,v,wait=false;
    for(i=0;i<paths.length;i++){
      v=val(paths[i]);
      if(v===null)return null;
      if(v===undefined)wait=true;else sum+=v;
    }
    if(paths.indexOf(ISSUES)>=0)return val(ISSUES);
    return wait?undefined:sum;
  }
  /* 칸 글 — {t 보이는 글, say 읽는 글, cls}, 0 이면 null */
  function label(v,word){
    if(v===0)return null;
    if(v===null)return {t:'?',say:UNK,cls:'mcnt unk'};
    var t=v>99?'99+':String(v);
    return {t:t,say:(word?word+' ':'')+v+'건',cls:'mcnt'+(t.length>1?' w'+t.length:'')};
  }
  /* 다음 물음까지의 간격 — 가려졌으면 -1(묻지 않는다) */
  function gap(visible,focus){return !visible?-1:focus?ASK_MS:AWAY_MS;}
  /* 링크 주소 → 세는 칸의 경로, 아니면 ''. 경로 접두(WD_BASE)를 떼고 본다 */
  function pathOf(href,base){
    var p=String(href||'');
    if(base){if(p.indexOf(base+'/')!==0)return '';p=p.slice(base.length);}
    p=p.split(/[?#]/)[0];
    return WORD.hasOwnProperty(p)?p:'';
  }

  /* ── 든 값 ── */
  var held=null,since=null,lost=null;      /* since 첫 실패 때 */
  function base(){return window.WD_BASE||'';}
  function key(){return 'wd.menucnt'+base();}      /* 사외 길은 한 출처에 콘솔이 여럿일 수 있다 */
  function load(){var raw=null;try{raw=localStorage.getItem(key());}catch(e){}return raw?saved(raw,Date.now()):null;}
  function newer(){var s=load();if(s&&(!held||s.at>held.at))held=s;}      /* 다른 창이 받은 더 늦은 답 */
  function val(p){return shown(held,lost,p);}

  /* ── 그리기 ── */
  function has(el,c){return !!(el.classList&&el.classList.contains(c));}
  function each(list,f){Array.prototype.forEach.call(list||[],f);}
  function put(el,v,word){
    var old=null,m=null,o;
    if(v===undefined)return;
    each(el.children,function(c){if(has(c,'mcnt'))old=c;});
    o=label(v,word);
    if(old&&o&&old.getAttribute('data-say')===o.say)return;
    if(o){
      m=document.createElement('span');m.className=o.cls;m.setAttribute('data-say',o.say);
      var a=document.createElement('span'),b=document.createElement('span');
      a.setAttribute('aria-hidden','true');a.textContent=o.t;
      b.className='srlive';b.textContent=' '+o.say;
      m.appendChild(a);m.appendChild(b);
    }
    if(old)el.removeChild(old);
    if(m)el.appendChild(m);
  }
  function link(a){return pathOf(a.getAttribute('href'),base());}
  function paint(){
    var nav=document.querySelector('body > nav:not(.faces)'),dr=document.querySelector('aside.drawer');
    var tabs={},all=[],fold=[],menu=null,tools=null;
    each(nav&&nav.children,function(el){
      if(has(el,'nmenu')){menu=el;return;}
      var p=link(el);
      if(p){tabs[p]=1;put(el,val(p),WORD[p]);}
    });
    each(dr&&dr.children,function(el){
      if(has(el,'dtools')){tools=el;return;}
      var p=has(el,'ditem')?link(el):'';
      if(!p)return;
      all.push(p);put(el,val(p),WORD[p]);
      if(has(el,'tfold')&&!has(el,'on'))fold.push(p);      /* 켜진 화면 줄은 닫혀도 남는다(team.css) */
    });
    if(tools)put(tools,speak(fold,val),'');
    if(menu)put(menu,speak(all.filter(function(p){return !tabs[p];}),val),'');
    /* 폰 시트의 화면 칸 — 「최근」 칩과 대화 줄에는 달지 않는다 */
    each(document.querySelectorAll('.sheet a.sgi, .sheet a.sli'),function(el){
      var p=link(el);if(p)put(el,val(p),WORD[p]);
    });
  }
  /* 접힌 레일 툴팁에 잇는 글(tip.js) — 「 · 답할 결정 3건」. data-tip 으로 달면 keyName 이 이름으로 읽는다 */
  function tip(el){
    var p=document.documentElement.classList.contains('navfold')&&has(el,'ditem')?link(el):'';
    var v=p?val(p):undefined,o=v===undefined?null:label(v,WORD[p]);
    return o?' · '+o.say:'';
  }

  /* ── 묻기 — 한 번에 하나 ── */
  var cur=null,again=false,last=0,timer=0;
  function visible(){return document.visibilityState!=='hidden';}
  function focused(){try{return document.hasFocus?document.hasFocus():true;}catch(e){return true;}}
  function plan(){
    clearTimeout(timer);timer=0;
    var g=gap(visible(),focused());
    if(g>=0&&!cur)timer=setTimeout(function(){ask();},Math.max(0,last+g-Date.now()));
  }
  function take(got){
    if(!got){
      if(since==null)since=Date.now();
      lost=Date.now()-since;
      return;
    }
    since=lost=null;
    newer();
    held=merge(held,got,Date.now());
    try{localStorage.setItem(key(),JSON.stringify(held));}catch(e){}
  }
  /* after 가 true 면 이 창에서 답이 저장된 뒤다 — 묻는 중인 답은 저장 앞의 수일 수 있어 끝나고 한 번 더 묻는다 */
  function ask(after){
    if(!visible()||!window.fetch)return;
    if(cur){if(after===true)again=true;return;}
    clearTimeout(timer);timer=0;
    last=Date.now();
    var me=cur={ctl:window.AbortController?new AbortController():null,to:0};
    function done(got){
      if(cur!==me)return;
      clearTimeout(me.to);cur=null;
      take(got);
      paint();
      if(again){again=false;ask();}else plan();
    }
    me.to=setTimeout(function(){var c=me.ctl;done(null);if(c)c.abort();},LIMIT_MS);
    var o={cache:'no-store',credentials:'same-origin'};
    if(me.ctl)o.signal=me.ctl.signal;
    fetch(base()+'/menu-counts',o).then(function(r){return r.ok?r.text():'';})
      .then(function(t){done(parse(t));},function(){done(null);});
  }
  /* 가려지거나 떠난다 — 묻던 것을 버린다. 끊긴 묻기도, 묻지 않고 가려져 있던 시간도 실패로 세지 않는다. 이미 「?」가 섰으면 첫 실패 때를
     둔다 — 지우면 돌아와 또 실패한 때 옛 수가 다시 선다 */
  function stop(){
    var c=cur&&cur.ctl;
    if(lost!=null&&lost<STALE_MS)since=null;
    if(cur)clearTimeout(cur.to);
    cur=null;again=false;clearTimeout(timer);timer=0;
    if(c)try{c.abort();}catch(e){}
  }
  function back(){newer();paint();ask();}

  window.wdMenuCnt={ask:ask,paint:paint,tip:tip,
    pure:{parse:parse,saved:saved,merge:merge,shown:shown,speak:speak,label:label,gap:gap,pathOf:pathOf}};

  document.addEventListener('visibilitychange',function(){if(visible())back();else stop();});
  window.addEventListener('focus',function(){ask();});
  window.addEventListener('blur',function(){setTimeout(plan,0);});
  window.addEventListener('pagehide',stop);
  window.addEventListener('pageshow',function(e){if(e&&e.persisted)back();});

  held=load();
  paint();
  if(document.readyState==='loading'){
    /* 하단 탭과 그 뒤 형제가 문서에 들어오는 때마다 — 첫 그림에 숫자가 있게 */
    var mo=held&&window.MutationObserver&&document.body?new MutationObserver(paint):null;
    if(mo)mo.observe(document.body,{childList:true});
    document.addEventListener('DOMContentLoaded',function(){if(mo)mo.disconnect();paint();});
  }
  ask();
})();
