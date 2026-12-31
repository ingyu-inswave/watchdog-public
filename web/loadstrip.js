/* 폰 부하 띠(이슈 #20769) — 폰의 어느 화면에서나 맨 위나 맨 아래의 6px 이 타워 부하를 말한다. 정본은
   specs/2026-12-28-load-strip-20769-mockups/decisions.md 의 0절(나머지 절을 이긴다)과 4·5절이다. PC 가 여럿일 때(이슈 #20848)는
   specs/2026-12-30-load-layers-20848-mockups/decisions.md 의 4~7절이다.
     - 셈과 글은 web/fabload.js 의 `wdFabLoad.pure`(`seats`·`strip`·`phase`·`over`·`say`, 여럿은 `boxes`·`layout`·`sayAll`)가 정한다. 여기서는
       그리기만 한다. 그 파일 바로 뒤에 싣는다.
     - 요소 둘(`.loadstrip[data-at=top|bot]`)은 `ui.loadstrip_html()` 이 감춘 채 싣는다. 이 파일은 class 와 값만 바꾼다.
     - 뿌리 표지 `html.ls-top`·`html.ls-bot` 은 그 띠가 서 있다는 뜻이다. 하단 줄의 바탕, 불러오는 막대, 큰 글자의 줄 자리가 이것을 본다.
     - 띠에 서는 PC 가 하나면 서버가 실은 `.lsc`·`.ls1`·`.ls2` 를 그린다. 둘부터는 띠에 `ls-many` 를 달아 그 셋을 감추고, 여기서 지은 `.lsm` 아래에
       PC 마다 한 구역을 그린다.
   문서마다 하는 일이 다르다.
     ① 단계 껍데기(`body.stage-shell`) — 띠를 그린다. 값은 칸이 `take()` 로 올리고, 없으면 `localStorage` `wd.menucnt`(5초마다, `storage` 사건)에서
        읽는다. 드로어가 없는 칸처럼 묻는 칸이 없어 답도 실패도 35초 없으면 스스로 `GET /menu-counts` 를 묻는다.
     ② 칸 문서(`body.stage`) — 그리지 않고 위층에 올린다.
     ③ 껍데기를 끈 폰 문서 — 제 띠를 그린다. 값은 fabload.js 가 답마다 넘긴다.
   함정 셋.
     - `wd.fab.over`(넘어 있던 때)는 읽기만 한다. 껍데기가 적으면 칸의 ＋ 가 「10분 안에 이미 넘었다」로 읽어 넘는 순간을 안 알린다.
     - 설정은 가장 늦게 열린 문서의 것이 이긴다(`at`). 뒤로 가기는 살려 둔 옛 칸을 다시 보이는데, 그 칸은 옛 설정을 들고 있다.
     - 아래 띠는 하단 줄보다 아래 층이고 하단 줄 바탕의 위 6px 을 비워 보인다(CSS). 하단 줄 위에 얹으면 배지와 조수 단추를 덮는다. */
(function(){
  if(window.wdLoadStrip||!window.wdFabLoad)return;
  var F=window.wdFabLoad.pure,TICK=5000,ASK_AFTER=35000,LIMIT=10000,STALE=60000;
  function past(t,now){return typeof t==='number'&&t<=now?t:null;}
  /* 받은 답 합치기 — held {v, t 받은 때, since 이어지는 실패의 첫 때, lost 마지막으로 들은 실패의 길이}. 늦게 받은 답이 이기고 since 를 지운다.
     앞날의 때는 시계가 뒤로 간 기기의 옛 기억이라 든 것도 온 것도 버린다. i.lost 는 `wdMenuCnt.load()` 의 값이고, 묻기를 쉬는 동안(가려짐)에는
     옛 수가 그대로 남아 온다 — 같은 수가 다시 오면 새 실패가 아니다 */
  function join(h,i,now){
    var o={v:h.v,t:past(h.t,now),since:past(h.since,now),lost:h.lost},t=past(i.t,now),s;
    if(t!==null&&(o.t===null||t>o.t)){o.v=i.v||null;o.t=t;o.since=null;}
    if(typeof i.lost==='number'&&i.lost!==o.lost){s=Math.max(now-i.lost,o.t||0);if(o.since===null||s<o.since)o.since=s;}
    if(i.lost!==undefined)o.lost=i.lost;
    return o;
  }
  var API=window.wdLoadStrip={pure:{join:join}};
  if(typeof document==='undefined'||!window.matchMedia)return;
  var body=document.body,root=document.documentElement;
  var top=document.querySelector('.loadstrip[data-at=top]'),bot=document.querySelector('.loadstrip[data-at=bot]');
  if(!body||!top||!bot)return;
  /* fabload.js 의 첫 그림은 이 파일보다 먼저다 — 한 번 더 불러 값을 받는다 */
  function handover(){if(window.wdFabLoad.paint)window.wdFabLoad.paint();}

  /* ② 칸 문서 */
  if(body.classList.contains('stage')){
    API.take=function(info,c){try{var P=window.parent!==window&&window.parent.wdLoadStrip;if(P&&P.take)P.take(info,c);}catch(e){}};
    API.paint=function(){};
    handover();
    return;
  }

  /* ── 그리기 ── */
  var MQ=window.matchMedia('(max-width:1179px) and (pointer:coarse)');
  var K0={breathGap:600000,cool:30000,loadLen:600};        /* web/feel.js `K` 가 없는 문서의 같은 값 */
  var held={v:null,t:null,since:null,lost:null},hot=null,heard=0;     /* hot 이 문서가 본 마지막 넘음, heard 마지막으로 칸이 실패를 올린 때 */
  var conf={load:top.getAttribute('data-load')||'off',breath:top.getAttribute('data-breath'),pcs:top.getAttribute('data-pcs')||'one',
    at:window.performance&&performance.timeOrigin||0};
  function K(){var k=window.esqFeel&&window.esqFeel.K;return k&&k.breaths?k:K0;}
  function base(){return window.WD_BASE||'';}
  function saved(k){try{return localStorage.getItem(k+base());}catch(e){return null;}}
  function mem(){var s=saved('wd.fab.over'),n=s===null?NaN:Number(s);return isFinite(n)?Math.max(n,hot||0):hot;}
  function cls(el,n,on){if(el.classList.contains(n)!==!!on)el.classList.toggle(n,!!on);}
  function prop(el,n,v){if(el.style.getPropertyValue(n)!==v)el.style.setProperty(n,v);}
  function attr(el,n,v){if(el.getAttribute(n)!==v){if(v===null)el.removeAttribute(n);else el.setAttribute(n,v);}}
  /* 전환 없이 — 첫 그림, 다시 설 때, 하단 줄이 접히고 돌아올 때 두 틀 동안. 알리기를 껐으면(`breath` 0) 늘 */
  var calming=0;
  function hush(){[top,bot].forEach(function(el){cls(el,'ls-still',calming>0||conf.breath==='0');});}
  function calm(){
    calming++;hush();
    requestAnimationFrame(function(){requestAnimationFrame(function(){calming--;hush();});});
  }
  /* PC 여럿의 그림(`F.layout` 의 `g`, 한 대면 null) — `.lsm` 아래 구역 `i.lsz`(칸 `i.lzc`, 이어진 줄 `i.lz1`, 아랫줄 `i.lz2`)와 구역 사이의 금
     `i.lzt`. 모두 `<i>` 라 전환을 끄는 규칙(`ls-still`, 움직임 줄이기)이 그대로 닿는다. 구역 수나 꼴(`g.key`)이 바뀌면, 한 대와 여럿을 오갈 때도
     새로 짓고 전환 없이 선다 */
  function side(v){return 'calc('+v[0]+'% + '+v[1]+'px)';}
  function zones(el,g){
    var m=el.querySelector('.lsm'),key=g&&g.key,e,c,i,j;
    if((m&&m.getAttribute('data-k'))!==key){
      calm();
      if(m)el.removeChild(m);
      cls(el,'ls-many',!!g);
      if(!g)return;
      m=document.createElement('span');m.className='lsm';m.setAttribute('data-k',key);
      m.innerHTML=g.S.map(function(s){return '<i class="lsz"><i class="lzc">'+new Array(s.n+1).join('<i></i>')+'</i><i class="lz1"></i><i class="lz2"></i></i>';}).join('')
        +g.Z.map(function(){return '<i class="lzt"></i>';}).join('');
      el.appendChild(m);
    }
    if(!g)return;
    g.S.forEach(function(s,k){
      e=m.children[k];c=e.firstChild.children;
      cls(e,'on',s.on);cls(e,'stop',s.stop);cls(e,'un',s.un);
      prop(e,'left',side(s.l));prop(e,'right',side(s.r));
      prop(e,'--n',String(s.n));prop(e,'--y',s.y+'px');prop(e,'--t',s.t+'px');prop(e,'--oy',s.oy+'px');prop(e,'--oh',s.oh+'px');prop(e,'--uh',s.uh+'px');
      prop(e,'--w',!s.w?'0px':s.w>=s.n?'100%':'calc((100% + 12px) * '+s.w+' / '+s.n+' - 12px)');
      for(j=0;j<s.n;j++)if(c[j].className!==s.c[j])c[j].className=s.c[j];
    });
    for(i=0;i<g.Z.length;i++){
      e=m.children[g.S.length+i];
      prop(e,'left',side(g.Z[i].x));prop(e,'--y',g.Z[i].y+'px');prop(e,'--h',g.Z[i].h+'px');
    }
  }
  function draw(el,d,said,g){
    if(!d){if(!el.hidden)el.hidden=true;return;}
    if(el.hidden){calm();el.hidden=false;}
    var c=el.querySelectorAll('.lsc i'),i;
    for(i=0;i<8;i++)if(c[i].className!==(d.c[i]==='.'?'':d.c[i]))c[i].className=d.c[i]==='.'?'':d.c[i];
    cls(el,'ls-over',d.on);cls(el,'ls-stop',d.stop);
    prop(el,'--ls-w',d.w>=8?'100%':d.w?'calc((100% + 12px) * '+d.w+' / 8 - 12px)':'0px');
    prop(el,'--ls-len',(conf.breath==='0'?0:K().loadLen)+'ms');
    attr(el,'aria-label',said);attr(el,'aria-hidden',said?null:'true');
    zones(el,g);
  }
  function paint(){
    var now=Date.now(),v=held.v,ph=F.phase({v:v,t:held.t,lost:held.since===null?null:now-held.since},now),s=F.seats(conf.load),on=false,d,said,was,ps,g;
    if(ph==='val'){
      if(v.lv)hot=held.t;
      on=F.over(mem(),v.lv?held.t:now,v.lv,K()).on;
    }
    d=MQ.matches&&(s.top||s.bot)?F.strip(v,ph,on):null;
    ps=d?F.boxes(v,ph,conf.pcs):[];
    g=ps.length>1?F.layout(ps,conf.pcs,on):null;
    said=!d?null:g?F.sayAll(v,ph,conf.pcs):(v&&v.box?v.box+' ':'')+F.say(v,ph);
    hush();
    draw(top,s.top?d:null,said,g);
    draw(bot,s.bot?d:null,s.top?null:said,g);          /* 둘이 서면 위 것만 읽힌다 */
    was=root.classList.contains('ls-top');
    cls(root,'ls-top',d&&s.top);cls(root,'ls-bot',d&&s.bot);
    /* 큰 글자에서는 껍데기의 줄이 6px 내려간다 — 관제소 이름표(web/appbridge.js)가 자리를 다시 재게 한다 */
    if(was!==!!(d&&s.top)&&root.hasAttribute('data-big'))window.dispatchEvent(new Event('resize'));
  }
  API.take=function(info,c){
    var now=Date.now();
    if(info&&typeof info.lost==='number')heard=now;     /* 답은 held.t 가 센다. 「아직 모름」은 묻는 칸이 아니다 — 세면 바로 연 리포트가 40초 동안 재는 중이다 */
    held=join(held,info||{},now);
    if(c&&c.at>=conf.at)conf={load:c.load,breath:c.breath,pcs:c.pcs||'one',at:c.at};
    paint();
  };
  API.paint=paint;

  /* 아래 띠의 자리 — 하단 줄의 높이를 재서 그 위 끝에 붙인다. 줄이 `display:none` 이면(자판, 여기서 묻기) 0 이라 바닥이다. 밀려 나가는 접힘
     (`navhide`, `sg-focus`)은 CSS 가 안다. 줄을 통째 갈아 끼우면(web/stage.js `remenu`) 떼인 줄의 크기가 0 이 된 때 새 줄을 다시 찾는다 */
  var nav=null,ro=window.ResizeObserver?new ResizeObserver(fit):null;
  function fit(){
    var n=document.querySelector('body>nav:not(.sg-faces):not(.faces)'),h=n?n.getBoundingClientRect().height:0;
    if(n!==nav){
      if(ro&&nav)ro.unobserve(nav);
      nav=n;
      if(ro&&nav)ro.observe(nav,{box:'border-box'});
    }
    if(h)prop(bot,'--ls-nav',Math.round(h*100)/100+'px');
    if(bot.classList.contains('ls-fold')===h>0){calm();cls(bot,'ls-fold',!h);}
  }
  fit();
  if(!ro)window.addEventListener('resize',fit);

  /* ③ 껍데기를 끈 문서 — 값은 늘 fabload.js 가 넘긴다(폰 판정이 바뀔 때도) */
  if(!body.classList.contains('stage-shell')){handover();return;}

  /* ── ① 껍데기의 값 ── */
  var raw=null,cur=null;
  function visible(){return document.visibilityState!=='hidden';}
  function pull(){
    var s=saved('wd.menucnt'),j;
    if(s!==null&&s!==raw){
      raw=s;
      try{j=JSON.parse(s);}catch(e){j=null;}
      if(j&&typeof j==='object')held=join(held,{v:j.load&&typeof j.load==='object'?j.load:null,t:j.t},Date.now());
    }
    paint();
  }
  /* 한 번에 하나. 칸이 소식을 올리고 있으면(실패라도) 그 칸이 묻는 중이라 겹쳐 묻지 않는다 */
  function ask(){
    var s=F.seats(conf.load),me;
    if(cur||!window.fetch||!visible()||!MQ.matches||!(s.top||s.bot)||Date.now()-Math.max(past(held.t,Date.now())||0,past(heard,Date.now())||0)<=ASK_AFTER)return;
    me=cur={ctl:window.AbortController?new AbortController():null,to:0};
    function done(j){
      if(cur!==me)return;
      clearTimeout(me.to);cur=null;
      if(j&&typeof j.at==='number')held=join(held,{v:j.load&&typeof j.load==='object'?j.load:null,t:Date.now()},Date.now());
      else if(held.since===null)held.since=Date.now();
      paint();
    }
    me.to=setTimeout(function(){done(null);if(me.ctl)me.ctl.abort();},LIMIT);
    fetch(base()+'/menu-counts',{cache:'no-store',credentials:'same-origin',signal:me.ctl?me.ctl.signal:undefined})
      .then(function(r){return r.ok?r.json():null;}).then(done,function(){done(null);});
  }
  /* 가려진 동안은 실패로 세지 않는다 — 이미 「못 읽음」이 섰으면 첫 실패 때를 둔다(web/menucnt.js `stop` 과 같은 규칙) */
  function away(){
    var c=cur;
    if(held.since!==null&&Date.now()-held.since<STALE)held.since=null;
    if(c){cur=null;clearTimeout(c.to);if(c.ctl)c.ctl.abort();}
  }
  setInterval(function(){pull();ask();},TICK);
  window.addEventListener('storage',function(e){if(e.key===null||e.key==='wd.menucnt'+base())pull();});
  document.addEventListener('visibilitychange',function(){if(visible())pull();else away();});
  if(MQ.addEventListener)MQ.addEventListener('change',paint);
  pull();
})();
