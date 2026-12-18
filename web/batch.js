/* 배치 화면(`/batch`, 이슈 #2310 판 2) — `batch.render_page` 가 밀기 엔진(web/swipe.js `esqSwipe`) 뒤에 인라인으로 싣는다.
   엔진이 없거나 스크립트가 꺼졌으면 아무것도 막지 않는다 — 스위치는 폼 그대로 바로 나가고 타일은 `<details>` 로 펼쳐진다.
   ① 스위치 — 화면은 누른 순간 바뀌고 요청은 10초 뒤에 나간다(`S.defer`: 되돌리기 토스트, 다른 것을 누르거나 떠나면 바로).
      보이는 값은 적어 두지 않고 「서버가 받은 값 + 아직 답을 못 받은 누름들」에서 셈한다(`want`). 앞 누름이 나가는 중에 뒤
      누름을 되돌리거나 앞 것이 거절돼도 마지막으로 살아 있는 값이 선다. 잡 하나는 여러 자리(타일, 펼친 칸, 시트 속 복제)에
      서므로 `[data-job]` 마다 함께 그린다. 타일은 화면을 다시 읽기 전까지 자리를 옮기지 않는다.
      설정 화면 머지 큐 카드 행(`.mq-job`)도 같은 스위치를 쓴다 — 이름·새로 고침 확인은 `[data-job][data-title]` 로 찾는다(이슈 #20168).
   ② 폰 — 타일 머리를 누르면 펼치지 않고 상세 시트가 펼친 칸을 복제해 연다. 시트 속 폼은 저마다 제 값으로 나간다.
      타일 어디든 길게 눌러도 같은 시트다(엔진 `tap:'hold'`, 이슈 #20169) — 누름은 타일 자신의 몫(머리 → 시트, 스위치 → 켬·끔)이고,
      길게 눌러 연 뒤 손을 뗄 때의 누름은 시트가 삼켜 스위치가 바뀌지 않는다. 시트 머리 맨 위에 「자리 · 갈래」(r3 몫 10).
      시트 좌우 넘김은 화면에 그려진 타일 차례로 자리·갈래를 넘어 잇는다(r2 판단 28, r3 판단 51 — 묶음은 `[data-wd-tiles]` 전체).
   ③ 자리 판(이슈 #20223 판 1, 시안 r3) — 판(`details[data-bt-sec]`, id `bt-place-<키>`)은 서버가 모두 그리고(옛 행만 닫음) 처음 고를
      판에 `.sel` 을 단다. 밀기 엔진이 없어도 돈다.
      데스크톱 — 탭 줄이 판 하나를 고른다. 처음 고를 판은 주소 `#place-<키>`(판 안 요소 주소면 그 판 — 판단 81) → `?saved=`·`raced`·
      `gated` 잡·`?timer=` 타이머의 자리(판단 80) → 서버 `.sel`(판단 46). 처음 고르기는 주소를 쓰지 않고, 사람이 탭·건강 줄 링크·탭 줄 화살표로 고를
      때만 `replaceState`(뒤로가 탭마다 서지 않는다 — 판단 74). 고른 판은 연다(옛 행 포함). 판 id 가 주소와 달라 브라우저가 읽은 뒤
      판으로 굴리지 않는다 — 첫 화면은 건강 줄·탭 줄부터다.
      폰(`(max-width:1179px) and (pointer:coarse)`) — 탭 대신 절이다. 처음 열림은 탈 난 절만 펴고 그 안 켜짐 접이는 닫는다(사용자
      결정 20223.5). 사람이 닫힌 절 머리를 누르면 다른 절을 닫고 그 머리를 위로 올린다(판단 49) — `toggle` 사건이 아니라 누름을
      가로챈다(사건에서 닫으면 처음 열림의 여럿 펴기도 서로 닫는다). 주소·`?saved=` 는 그 절만 펴고, 절 펴기는 주소를 안 바꾼다.
      폰 판정이면 `html.bt-phone`(미디어 질의가 바뀌면 다시 잰다). 끝나면 `bt-ready` 를 달아 폰 첫 그림 가림(web/batch.css)을 푼다. 거르기(web/listfind.js)가 쓸 손잡이는 `window.wdBatchPlaces`.
   ④ 잡 착지(이슈 #20277) — `?job=<번호>#job-<번호>` 로 오면 그 타일이 선 판(폰은 절)과 접이를 펴고 타일을 가운데로 굴려 테(`data-landed`)를
      단다. 타일은 펼치지 않는다(띠가 접힌 채로 보인다). 주소는 그 자리(`#place-<키>`)로 바꾼다 — 남기면 거르기를 지울 때마다 다시 착지한다.
      모르는 번호는 조용히 넘어간다. */
(function(){
  var root=document.documentElement,box=document.querySelector('[data-wd-tiles]'),strip=document.querySelector('[data-bt-tabs]');
  function ready(){root.classList.add('bt-ready');}
  if(!box||!root.classList.contains('bt-js')){ready();return;}
  var PHONE='(max-width:1179px) and (pointer:coarse)',qs=new URLSearchParams(location.search);
  function mq(s){try{return !!(window.matchMedia&&matchMedia(s).matches);}catch(x){return false;}}
  function phone(){return mq(PHONE);}
  function all(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s));}
  function secs(){return all('[data-wd-tiles]>details[data-bt-sec]');}
  function pnl(k){var d=k&&document.getElementById('bt-place-'+k);return d&&d.matches('[data-wd-tiles]>details[data-bt-sec]')?d:null;}
  function keyOf(d){return d?d.getAttribute('data-place-key')||'':'';}
  function filtering(){return box.classList.contains('filtering');}
  /* 닫힌 <details> 안 요소는 Chromium 에서 offsetParent 를 쥔 채 남는다 — 그려지는지는 checkVisibility 가 안다 */
  function seen(el){return !el.hidden&&(el.checkVisibility?el.checkVisibility():el.offsetParent!==null);}
  /* 보이는 첫 타일만 tabindex=0 — 숨은 판의 타일이 쥐고 있으면 Tab 이 격자에 못 들어간다(web/listfind.js 와 같은 규칙) */
  function fixTab(){
    var ts=all('[data-title]',box),f=null;
    for(var i=0;i<ts.length&&!f;i++)if(seen(ts[i]))f=ts[i];
    ts.forEach(function(t){t.setAttribute('tabindex',t===f?'0':'-1');});
  }
  function hashText(){try{return decodeURIComponent(location.hash.slice(1));}catch(x){return '';}}
  function hashKey(){var h=hashText();return h.indexOf('place-')===0&&pnl(h.slice(6))?h.slice(6):'';}
  /* 판 안 요소를 가리키는 주소(판 끝 조각의 앵커 등) — [그 판의 키, 요소] */
  function hashInner(){
    var h=hashText(),el=h&&h.indexOf('place-')!==0?document.getElementById(h):null,d=el&&el.closest('[data-wd-tiles]>details[data-bt-sec]');
    return d?{k:keyOf(d),el:el}:jobTile(/^job-\d+$/.test(h)?h.slice(4):h?'':qs.get('job'));
  }
  function jobTile(n){
    var t=/^\d+$/.test(n||'')&&box.querySelector('[data-key="job-'+n+'"]'),d=t&&t.closest('details[data-bt-sec]');
    return d?{k:keyOf(d),el:t,job:true}:null;
  }
  /* 판 안 요소로 간다 — 판은 이미 골랐다 */
  function go(hi){
    if(!hi.job){hi.el.scrollIntoView({block:'start'});return;}
    for(var d=hi.el.parentElement.closest('details');d&&box.contains(d);d=d.parentElement.closest('details'))d.open=true;
    fixTab();
    all('[data-landed]',box).forEach(function(t){t.removeAttribute('data-landed');});
    hi.el.setAttribute('data-landed','');
    try{var u=new URL(location.href);u.searchParams.delete('job');u.hash='place-'+hi.k;qs=u.searchParams;history.replaceState(history.state,'',u.pathname+u.search+u.hash);}catch(x){}
    ready();      /* 폰 첫 그림 가림을 먼저 푼다 — 가린 채로는 타일에 자리가 없어 굴러가지 않는다 */
    hi.el.scrollIntoView({block:'center'});
    if(!phone())hi.el.focus({preventScroll:true});
  }
  /* 저장·실행·새 잡 뒤 돌아온 주소의 잡이 선 자리(판단 80) — 카드로 옮긴 잡처럼 타일이 없으면 없다 */
  function savedKey(){
    var ns=['saved','raced','gated'];
    for(var i=0;i<ns.length;i++){
      var v=qs.get(ns[i]),t=v&&/^\d+$/.test(v)&&box.querySelector('[data-job="'+v+'"]');
      if(t)return keyOf(t.closest('details[data-bt-sec]'));
    }
    /* 타이머 동작 뒤(`?timer=<유닛>:<동작>:<rc>`, 이슈 #20223 판 2) — 그 타이머가 선 자리 */
    var tm=(qs.get('timer')||'').split(':')[0],te=/^[a-z][a-z0-9-]*$/.test(tm)&&box.querySelector('[data-unit="'+tm+'"]');
    return te?keyOf(te.closest('details[data-bt-sec]')):'';
  }
  function write(k){try{history.replaceState(history.state,'','#place-'+k);}catch(x){}}
  /* 데스크톱 고르기(판단 44·46·48) — 판마다 열고(옛 행 포함) 고른 판에만 `.sel`, 탭은 aria-selected·tabindex 를 돌린다 */
  function select(k,focus,human){
    var d=pnl(k);if(!d)return false;
    secs().forEach(function(x){x.classList.toggle('sel',x===d);x.open=true;});
    if(strip)all('a.tab',strip).forEach(function(a){
      var on=a.getAttribute('data-tab')===k;
      a.setAttribute('aria-selected',String(on));a.setAttribute('tabindex',on?'0':'-1');
      if(on&&focus)a.focus();
    });
    if(human)write(k);
    fixTab();
    return true;
  }
  function onsOf(d){return all('details[data-bt-ons]',d).filter(function(o){return o.closest('details[data-bt-sec]')===d;});}
  /* 폰 — 그 절만 편다(판단 49). 탈 없는 절의 켜짐 접이는 연다(r2 판단 36) */
  function openOnly(k,scroll){
    var d=pnl(k);if(!d)return false;
    secs().forEach(function(x){if(x!==d)x.open=false;});
    d.open=true;
    if(d.getAttribute('data-trouble')!=='1')onsOf(d).forEach(function(o){o.open=true;});
    if(scroll)d.scrollIntoView({block:'start',behavior:mq('(prefers-reduced-motion: reduce)')?'auto':'smooth'});
    fixTab();
    return true;
  }
  /* 막힌 띠(이슈 #20277)가 든 자리 — 접혀 있으면 사람이 풀어야 할 줄이 안 보인다 */
  function stuckIn(d){return !!d.querySelector('.ar-stuck');}
  /* 폰 처음 열림(r2 몫 2, 20223.5) — 탈 난 절과 막힌 띠가 든 절만 펴고 그 안 켜짐 접이는 닫는다. 켜짐 접이 안 「켜짐 n개 더」는 펴 둔다(머리는 CSS 가
     숨긴다 — 접이 두 단 상한, r2 판단 20) */
  function phoneFirst(){
    secs().forEach(function(d){
      var bad=d.getAttribute('data-trouble')==='1';
      d.classList.remove('sel');
      d.open=(bad||stuckIn(d))&&!d.classList.contains('old');
      onsOf(d).forEach(function(o){
        o.open=!bad||stuckIn(o);
        all('details.bt-more',o).forEach(function(m){m.open=true;});
      });
    });
  }
  function start(){
    var h=hashKey(),hi=h?null:hashInner(),sv=savedKey(),ph=phone();
    /* 기기 표지 — `?` 키 표의 배치 줄(keytable.py `when`)이 탭 줄(데스크톱)과 절 머리(폰)를 이것으로 가른다 */
    root.classList.toggle('bt-phone',ph);
    if(ph){
      /* 주소의 거르기 글로 열린 화면이면 거르기가 편 절을 닫지 않는다 — 거르기 엔진이 이미 거르기 전 열림을 적어 두었다 */
      if(!filtering()&&!(document.querySelector('[data-wd-filter]')||{}).value)phoneFirst();
      if(h)openOnly(h,true);
      else if(hi){openOnly(hi.k,false);go(hi);}
      else if(sv)openOnly(sv,true);
      else fixTab();
      return;
    }
    var bad=secs().filter(function(d){return d.getAttribute('data-trouble')==='1';})[0];
    var k=h||(hi&&hi.k)||sv||keyOf(box.querySelector(':scope>details[data-bt-sec].sel'))||keyOf(bad)||keyOf(secs()[0]);
    select(k,false,false);
    if(hi)go(hi);
  }
  try{start();}finally{ready();}
  try{matchMedia(PHONE).addEventListener('change',start);}catch(x){}

  window.addEventListener('hashchange',function(){
    var h=hashKey(),hi=h?null:hashInner();
    if(h){if(phone())openOnly(h,true);else select(h,false,false);}
    else if(hi){if(phone())openOnly(hi.k,false);else select(hi.k,false,false);go(hi);}
  });
  document.addEventListener('click',function(e){
    var t=e.target&&e.target.closest?e.target:null;
    if(!t||e.defaultPrevented)return;
    /* 자리 탭 — 거르는 동안에는 그 판으로 굴리기만 한다(판단 50). 새 탭으로 여는 누름(Ctrl·가운데)은 링크 그대로 */
    var tab=t.closest('[data-bt-tabs] a.tab');
    if(tab){
      if(e.ctrlKey||e.metaKey||e.shiftKey||e.button)return;
      e.preventDefault();
      var k=tab.getAttribute('data-tab'),p=pnl(k);
      if(filtering()){if(p&&!p.hidden)p.scrollIntoView({block:'start'});return;}
      select(k,false,true);
      return;
    }
    /* 판 머리 — 데스크톱은 거르는 동안의 제목일 뿐(판단 82). 폰은 닫힌 절을 누르면 그 절만(판단 49), 접기는 그 절만(기본 동작) */
    var sh=t.closest('[data-wd-tiles]>details[data-bt-sec]>summary');
    if(sh){
      if(!phone()){e.preventDefault();return;}
      if(!filtering()&&!sh.parentNode.open){e.preventDefault();openOnly(keyOf(sh.parentNode),true);}
      return;
    }
    /* 건강 줄 자리 링크(판단 74) — 데스크톱은 탭 고르기(replaceState — 탭 누름과 같다), 폰은 그 절만 펴기(주소 안 씀) */
    var hl=t.closest('.bt-hp a[href^="#place-"]');
    if(hl){
      var hk=hl.getAttribute('href').slice(7);
      if(!pnl(hk))return;
      e.preventDefault();
      if(phone())openOnly(hk,true);else select(hk,false,true);
    }
  });
  /* 탭 줄 키보드(판단 48) — 화살표는 옮기며 고른다(판이 이미 그려져 있다), Home·End 는 끝, 끝에서 돈다. Space 는 Enter 처럼 누름 */
  if(strip)strip.addEventListener('keydown',function(e){
    var tab=e.target.closest&&e.target.closest('a.tab');
    if(!tab||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    var ts=all('a.tab',strip).filter(seen),i=ts.indexOf(tab),to=null;
    if(i<0)return;
    if(e.key==='ArrowRight')to=ts[(i+1)%ts.length];
    else if(e.key==='ArrowLeft')to=ts[(i-1+ts.length)%ts.length];
    else if(e.key==='Home')to=ts[0];
    else if(e.key==='End')to=ts[ts.length-1];
    else if(e.key===' '){e.preventDefault();e.stopPropagation();tab.click();return;}
    if(!to)return;
    e.preventDefault();e.stopPropagation();
    if(filtering())to.focus();else select(to.getAttribute('data-tab'),true,true);
  });
  window.wdBatchPlaces={start:start,select:select,openOnly:openOnly,fixTab:fixTab,phone:phone};
})();
(function(){
  var S=window.esqSwipe;if(!S)return;
  var LEFT='wd.batch.left',jobs={};   /* 잡 번호 → {got: 서버가 받은 값, ops: 아직 답을 못 받은 누름(오래된 것 먼저)} */
  function want(j){return j.ops.length?j.ops[j.ops.length-1].on:j.got;}
  function paint(id){
    var on=want(jobs[id]);
    Array.prototype.forEach.call(document.querySelectorAll('[data-job="'+id+'"]'),function(el){
      el.classList.toggle('off',!on);
      var sw=el.querySelector('[data-bt-sw]');if(!sw)return;
      sw.setAttribute('aria-checked',String(on));
      sw.form.elements.on.value=on?'0':'1';
    });
  }
  document.addEventListener('submit',function(e){
    var f=e.target,sw=!e.defaultPrevented&&f.querySelector&&f.querySelector('[data-bt-sw]'),own=sw&&f.closest('[data-job]');
    if(!own)return;
    e.preventDefault();
    var id=own.getAttribute('data-job'),tile=document.querySelector('[data-job="'+id+'"][data-title]'),name=tile?tile.getAttribute('data-title'):'';
    /* 보낼 값은 보이는 스위치에서 정한다 — 숨은 칸은 뒤로 가기 때 브라우저가 옛 글로 되살릴 수 있다 */
    var now=sw.getAttribute('aria-checked')==='true',j=jobs[id]||(jobs[id]={got:now,ops:[]}),op={on:!now};
    j.ops.push(op);
    f.elements.on.value=op.on?'1':'0';
    function undo(){j.ops=j.ops.filter(function(x){return x!==op;});paint(id);}
    function sent(how){
      var i=j.ops.indexOf(op);
      if(how==='beacon')try{sessionStorage.setItem(LEFT,JSON.stringify({id:id,on:op.on,t:Date.now()}));}catch(x){}
      if(i>=0){j.got=op.on;j.ops=j.ops.slice(i+1);}   /* 뒤 누름의 답이 먼저 왔으면 앞 것의 답은 값을 되돌리지 않는다 */
      paint(id);
    }
    var did=name+(op.on?' 켬':' 끔');
    S.defer(f,{keep:true,text:did+' — {s}초 뒤에 보낸다. 화면을 떠나면 바로 보낸다',sentText:did+' — 이미 보냈다',
      back:name+' 스위치를 되돌렸다',onUndo:undo,onFail:undo,onSent:sent});
    paint(id);
  });
  /* 새로 고침은 새 쪽을 받은 뒤에야 pagehide 가 온다 — 떠나기 전에 보낸다. 그래도 새 쪽 요청과 나란히 가서 서버가 옛 값으로 그릴 수
     있다(시험 콘솔 실측 열두 번에 네 번). 떠나며 보낸 값을 적어 두고, 새로 연 화면이 그 값이 아니면 한 번만 다시 받는다 */
  window.addEventListener('beforeunload',function(){S.leave();});
  try{
    var left=JSON.parse(sessionStorage.getItem(LEFT)||'null');
    sessionStorage.removeItem(LEFT);
    var seen=left&&Date.now()-left.t<10000&&document.querySelector('[data-job="'+left.id+'"][data-title]');
    if(seen&&seen.classList.contains('off')===left.on)setTimeout(function(){location.reload();},300);
  }catch(x){}

  S.detail('[data-wd-tiles]','.bt',{title:'.bt-name',meta:'.bt-tail',extra:'.bt-x',acts:'',menu:'',key:'data-key',tap:'hold',group:'[data-wd-tiles]',
                                    open:function(sheet,row){
    /* 꼬리는 글만 복제된다 — 상태 색과 꺼짐은 조상의 표식이 정하므로 시트 몸에 단다 */
    var body=sheet.querySelector('.sd-body'),m=body.querySelector('.sd-m'),ic=row.querySelector('.bt-ic');
    /* 머리 맨 위 「자리 · 갈래」(r3 몫 10) — 넘겨 다른 자리로 가면 머리가 새로 그려져 다시 단다 */
    var head=sheet.querySelector('.sd-head'),sec=row.closest('[data-bt-sec]'),th=row.closest('.bt-tier'),tw=th&&th.querySelector('.bt-th>span');
    /* 「누가 돌리나」까지 싣는다(이슈 #20223 판 3 P15) — 같은 판의 두 공용 갈래(이 관제소·팀 서버)를 시트 머리에서 가른다 */
    var who=th&&th.querySelector('.bt-th>.who');
    var where=(sec&&sec.getAttribute('data-place')||'')+(tw?' · '+tw.textContent:'')+(who?' '+who.textContent:'');
    if(head&&where&&!head.querySelector('.sd-place')){
      var pl=document.createElement('span');pl.className='sd-place';pl.textContent=where;head.insertBefore(pl,head.firstChild);
    }
    body.setAttribute('data-job',row.getAttribute('data-job'));
    Array.prototype.forEach.call(row.classList,function(c){if(c==='off'||c.indexOf('st-')===0)body.classList.add(c);});
    if(m&&ic)m.insertBefore(ic.cloneNode(true),m.firstChild);
    if(window.wdTeamRuns&&wdTeamRuns.load)wdTeamRuns.load(body);   /* 팀 작업 지난 실행(판 3 P5) — web/batchteam.js */
  }});
  document.addEventListener('click',function(e){
    var h=e.target&&e.target.closest&&e.target.closest('.bt>details>summary');
    if(!h||e.defaultPrevented||!S.phone())return;
    var sh=window.esqSheet;
    if((sh&&sh.isOpen())||S.openRow(h.closest('.bt')))e.preventDefault();
  });
  /* 시트 안 편집 칸을 건드렸으면 좌우 넘김을 멈춘다(web/swipe.js `side`) — 넘기면 고친 것을 잃는다 */
  document.addEventListener('input',function(e){
    var f=e.target&&e.target.closest&&e.target.closest('.sheet .bt-form');
    if(f)f.setAttribute('data-dirty','');
  });
})();
