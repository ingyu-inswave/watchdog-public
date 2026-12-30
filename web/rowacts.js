/* 목록 행의 ⋯ 메뉴와 「맡기기」(이슈 #20619) — 작업 · 내가 할 일 · 끝남 · 만든 순 · 맡길 거리가 함께 쓴다. 줄의 정의와 보이는 조건은 서버
   `rowacts.py` 하나다. 행은 `details.ra`(보일 줄의 열쇠 `data-ra` 와 값)만 싣고, 줄은 쪽의 `template[data-ra-menu]` 한 벌을 연 행에 옮겨 채운다.
   - 데스크톱: 그 자리 메뉴. 자리 잡기 · 초점 · 화살표 · Esc · Tab · 바깥 누름은 `web/rowmenu.js` 몫이고 이 파일은 열기 직전에 속만 채운다.
     열린 동안 30초 갱신은 `details.rowmenu[open]` 을 보고 쉰다(web/flow.js `busy`).
   - 폰 판정: 메뉴 대신 짧은 시트(`esqSheet`). 끝의 「모두 보기」가 길게 누르기의 시트를 연다(`esqSwipe.openRow`).
   - 완료 · 다시 열기 · 고정 · 이번 차례 끝은 판의 줄과 같은 폼(`data-pl`)을 행 안에 지어 낸다 — 작업 목록은 web/flow.js 와 web/mineweek.js 가 받아
     그 화면의 되돌리기와 갱신을 그대로 탄다. 받는 스크립트가 없는 화면(만든 순, 맡길 거리)은 아래 `send` 가 받는다.
   - 맡기기는 바로 안 보낸다. 10초 유예(`esqSwipe.defer`)이고, 맡길 거리에서는 행의 숨은 `.dlg-give` 폼을 눌러 web/delegate.js 가 받는다.
   고정 행의 ⋯ 는 폰에서 끌기 손잡이와 한 칸이다 — 8px 넘게 움직이면 web/pinsort.js 가 가져가고 뒤따르는 누름을 먹는다.
   이 파일은 flow.js · mineweek.js **뒤**에 싣는다(먼저 받은 쪽이 `defaultPrevented` 로 말한다). delegate.js 는 `defer` 를 빌리니 그 앞이다. */
(function(){
  if(window.esqRowActs)return;
  var WDB=window.WD_BASE||'';
  var PHONE='(max-width:1179px) and (pointer:coarse)',ROW='.wf-row,.mv-line,.rp-row',NAV='[data-nav-item][data-key]';
  var open=null;                                     /* 시트가 든 행의 ⋯ */
  function phone(){return !!(window.matchMedia&&matchMedia(PHONE).matches)&&!!window.esqSheet;}
  function tpl(){return document.querySelector('template[data-ra-menu]');}
  function token(){return tpl().content.querySelector('input[name=token]').value;}
  function rowOf(el){return el&&el.closest?el.closest(ROW):null;}
  function navOf(row){return row&&(row.matches(NAV)?row:row.querySelector(NAV));}
  function say(text,undo){var S=window.esqSwipe,F=window.wdFresh;if(S&&S.toast)S.toast(text,undo||null);else if(F&&F.toast)F.toast(text);}
  function v(d,k){return d.getAttribute('data-'+k)||'';}

  /* ── 메뉴 채우기 ── */
  function menu(d){
    var m=tpl().content.firstElementChild.cloneNode(true),ks=v(d,'ra').split(' '),n=v(d,'iid');
    [].forEach.call(m.querySelectorAll('[data-ra-k]'),function(b){
      var k=b.getAttribute('data-ra-k'),g=b.querySelector('.g'),s=b.querySelector('small');
      if(ks.indexOf(k)<0||(k==='all'&&!phone())){b.remove();return;}
      if(k==='rep')b.href=v(d,'rep');
      if(k==='resv')b.href=WDB+'/issues/'+n+'/recheck?back='+encodeURIComponent(location.pathname.slice(WDB.length)+location.search);
      if(k==='pin'&&v(d,'pin')){g.textContent='고정 해제';b.querySelector('.msr').classList.add('msr--fill');}
      if(k==='give'&&v(d,'size'))s.textContent='크기 '+v(d,'size');
      if(k==='resv'&&v(d,'day'))s.textContent=v(d,'day');
      if(k==='later')s.textContent=v(d,'until').slice(5)+' 까지 보관';
      if(!s.textContent)s.remove();
    });
    return m;
  }
  function empty(d){var m=d.querySelector('.rmenu');if(m)m.remove();}
  function fill(d){empty(d);d.appendChild(menu(d));}
  function sheet(d){
    var row=rowOf(d),m=menu(d),box=document.createElement('div'),t=row&&row.querySelector('[data-lp-t],.mv-t1,.rp-t'),h=document.createElement('b');
    if(t)h.innerHTML=t.innerHTML;else h.textContent='#'+v(d,'iid');
    [].forEach.call(h.querySelectorAll('[id]'),function(x){x.removeAttribute('id');});
    h.className='sd-t';
    box.innerHTML='<div class="shead sd-head"><button type="button" class="sclose" aria-label="닫기">×</button></div><div class="sd-body ra-s"><div class="sd-acts sd-lines"></div></div>';
    box.firstChild.insertBefore(h,box.firstChild.firstChild);
    [].slice.call(m.children).forEach(function(b){b.className='sd-b sd-line';b.removeAttribute('role');box.querySelector('.sd-acts').appendChild(b);});
    open=d;
    esqSheet.open(box.innerHTML,{from:d.querySelector('summary'),label:'#'+v(d,'iid')+' 동작'});
  }

  /* 누름은 잡기 단계에서 받는다 — `details` 가 열리기 전에 속을 채워야 자리 잡기와 첫 초점이 맞는다. 키보드 Enter·Space 도 click 으로 온다 */
  function press(e){
    if(e.defaultPrevented)return;                    /* 화면 마크로 고르는 누름 — 자리만 고른다(web/mark.js, 이슈 #20773) */
    var s=e.target&&e.target.closest?e.target.closest('.ra>summary'):null,d=s&&s.parentNode;
    if(!d||!tpl())return;
    if(phone()){e.preventDefault();sheet(d);return;}
    if(!d.open)fill(d);
  }
  document.addEventListener('click',press,true);
  /* 셸 묶음(web/mark.js)은 이 파일보다 늦게 실려 같은 문서 잡기에서 뒤에 선다 — 다 실린 뒤 다시 걸어 마크가 먼저 막게 한다(web/scope.js 와 같다) */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){
    document.removeEventListener('click',press,true);document.addEventListener('click',press,true);});
  document.addEventListener('toggle',function(e){
    var d=e.target;if(!d.matches||!d.matches('details.ra'))return;
    d.querySelector('summary').setAttribute('aria-expanded',d.open?'true':'false');
    if(!d.open)empty(d);
  },true);
  /* 화면 키 `.`(web/keys.js) — 행(또는 만든 순의 링크 행)의 ⋯ 를 연다. ⋯ 가 없거나 안 보이면 false */
  function show(row){
    var r=rowOf(row)||row,d=r.querySelector('details.ra'),s=d&&d.querySelector('summary');
    if(!s||!shown(s)||!s.getClientRects().length)return false;
    if(!d.open){s.focus({preventScroll:true});s.click();}      /* 초점이 행에 남아 있으면 rowmenu.js 가 첫 줄로 옮기지 않는다 */
    return true;
  }

  /* ── 실행 ── */
  var RF={                                           /* 줄 → [판의 줄 이름, 길, 칸] */
    done:function(d){return ['done','state',{state:'done'}];},
    reopen:function(d){return ['state','state',{state:'open'}];},
    pin:function(d){return ['pin','talk/pin',{on:v(d,'pin')?'0':'1'}];},
    wend:function(d){return ['wend','week',{'do':'end',was:v(d,'wwas')}];}
  };
  function post(row,d,k){
    var x=RF[k](d),f=document.createElement('form'),o=x[2],T=tpl();
    f.method='post';f.hidden=true;f.action=WDB+'/issues/'+v(d,'iid')+'/'+x[1];
    f.setAttribute('data-pl',x[0]);f.setAttribute('data-ra-f',k);f.setAttribute('data-wf-was',v(d,'was'));
    if(k==='wend')f.setAttribute('data-mw','');
    o.token=token();o.back=T.getAttribute('data-back');
    Object.keys(o).forEach(function(n){var i=document.createElement('input');i.type='hidden';i.name=n;i.value=o[n];f.appendChild(i);});
    row.appendChild(f);
    f.requestSubmit();
    f.remove();                                      /* 칸은 이미 읽혔다 — 남겨 두면 행에서 폼을 찾는 키(`t`)가 이것을 집는다 */
  }
  /* 화면 키 `x`(web/keys.js) — 그 행 메뉴의 「완료로」를 메뉴를 열지 않고 낸다. 길과 되돌리기, 초점 옮기기가 메뉴와 하나다. 그 줄이 없는 행(닫힌
     이슈, 「이번 차례 끝」이 서는 매주 하는 일, ⋯ 없는 행)이면 false. 답이 오기 전에 한 번 더 누른 것은 먹는다 — 보내면 「이미 닫혔다」 알림이
     되돌리기 알림을 덮는다 */
  function done(row){
    var r=rowOf(row)||row,d=r.querySelector('details.ra'),t=Date.now();
    if(!d||v(d,'ra').split(' ').indexOf('done')<0)return false;
    if(r._raDone&&t-r._raDone<3000)return true;
    r._raDone=t;run(d,'done');
    return true;
  }
  function run(d,k){
    var row=rowOf(d);if(!row)return;
    if(RF[k])post(row,d,k);
    else if(k==='give')give(row,d);
    else if(k==='later'){var f=row.querySelector('form.dlg-later');if(f)f.requestSubmit();}
    else if(k==='all'&&window.esqSwipe&&esqSwipe.openRow)esqSwipe.openRow(row);
  }
  document.addEventListener('click',function(e){
    var t=e.target,b=t&&t.closest?t.closest('[data-ra-k]'):null,g=!b&&t&&t.closest?t.closest('[data-ra-give]'):null;
    if(g){give(rowOf(g),null);return;}
    if(!b||e.defaultPrevented)return;                /* 메뉴의 다시 챙길 날은 web/resv.js 가 먼저 받았다 */
    var k=b.getAttribute('data-ra-k'),inS=b.closest('.sheet'),d=inS?live(open):b.closest('details.ra');
    if(inS&&k!=='all')esqSheet.close('act');
    else if(!inS&&d){d.removeAttribute('open');d.querySelector('summary').focus({preventScroll:true});}
    if(b.matches('a')||!d)return;                    /* 링크 줄 — 리포트는 그냥 가고 다시 챙길 날은 web/resv.js 가 창을 연다 */
    e.preventDefault();run(d,k);
  });
  /* ── 맡기기(10초 유예) ── 맡길 거리는 web/delegate.js 가 제 폼으로 이것을 부르고, 다른 목록은 `give` 가 폼을 짓는다. 행을 접고 「#N 맡김 — 10초
     뒤 세션을 띄운다」 + 되돌리기, 10초 뒤 보낸다. 지연·되돌리기·떠날 때 바로 보내기는 공통 엔진 `esqSwipe.defer` 몫이다.
     o: {nums, why, json, keep, refresh, onSent} */
  var ACT={give:{label:'맡기기',icon:'outbox',cls:'go'},later:{label:'나중에',icon:'snooze',cls:'put'}};
  var held={};                                       /* 맡긴 이슈 — 유예 중이거나 답을 기다린다 */
  function defer(row,f,name,o){
    /* 같은 이슈를 또 맡기면 먹는다 — 엔진은 새 동작이 오면 기다리던 것을 바로 보내므로, 행이 그대로 남는 만든 순에서는 되돌릴 틈이 사라진다 */
    if(name==='give'){if(held[o.id])return;held[o.id]=1;}
    var S=window.esqSwipe,u=f.querySelector('input[name=until]'),id=o.id;
    var text=name==='give'?'#'+id+' 맡김 — 10초 뒤 세션을 띄운다':'#'+id+' 나중에 — '+(u?u.value.slice(5):'')+' 까지 보관';
    var had=row.contains(document.activeElement)&&!phone(),next=had&&!o.keep?after(navOf(row)):null;
    S.defer(f,{row:row,keep:o.keep,json:o.json,text:text,sentText:'#'+id+' '+ACT[name].label+' — 이미 보냈다',nums:o.nums||[],card:null,why:o.why,
      onUndo:function(){delete held[o.id];},onFail:function(){delete held[o.id];if(!S.pending())o.refresh();},onSent:function(how,obj){
        delete held[o.id];
        if(o.onSent)o.onSent(how);
        if(o.json&&how!=='beacon'&&!S.pending())say('#'+id+' '+(obj&&obj.said||'세션을 띄웠다'));
        if(how!=='beacon'&&!S.pending())o.refresh();   /* 서버 값으로 맞춘다 — 기다리는 것이 없을 때만(있으면 접힌 줄이 되살아난다) */
      }});
    if(next)focusNav(next);
  }
  function give(row,d){
    var f=row&&row.querySelector('form.dlg-give');
    if(f){f.requestSubmit();return;}
    if(!d||!window.esqSwipe)return;
    var n=v(d,'iid'),line=row.matches('.mv-line'),x=row.querySelector('.wf-xp[aria-expanded="true"]');
    if(x)x.click();                                  /* 펼친 자리를 먼저 접는다 — 접힌 행 밑에 자식 행만 남지 않게 */
    f=document.createElement('form');f.method='post';f.action=WDB+'/delegate/give/'+n;
    [['token',token()],['fmt','json']].forEach(function(p){var i=document.createElement('input');i.type='hidden';i.name=p[0];i.value=p[1];f.appendChild(i);});
    defer(row,f,'give',{id:n,json:true,keep:line,refresh:refresh});      /* 만든 순은 맡겨도 그 자리에 남는 목록이라 행을 안 접는다 */
  }

  /* ── 갱신과 초점 ── */
  function refresh(){
    if(window._mvAgain)return window._mvAgain();      /* 편 만큼 그대로 다시 받는다 — 100건으로 줄지 않는다 */
    if(window.esqDelegate)return window.esqDelegate.refresh();
    if(window._wfRefreshSoft)return window._wfRefreshSoft();
    return Promise.resolve();
  }
  function shown(x){return x.checkVisibility?x.checkVisibility():x.getClientRects().length>0;}      /* 닫힌 details 속 행은 Chromium 에서 자리를 쥔 채 남는다 */
  function seen(){return [].filter.call(document.querySelectorAll(NAV),function(x){return shown(x)&&rowOf(x);});}
  function after(nav){var a=seen(),i=a.indexOf(nav);return i<0?null:a[i+1]||a[i-1]||null;}
  function focusNav(n){if(!n.matches('a[href],[tabindex]'))n.tabIndex=-1;n.focus({preventScroll:true});n.scrollIntoView({block:'nearest'});}
  function byKey(k){return k?seen().filter(function(x){return x.getAttribute('data-key')===k;})[0]||null:null;}
  /* 목록을 다시 받은 뒤 초점 — 그 행이 남았으면 그 행, 빠졌으면 다음 행. `.` Enter `.` Enter 로 이어지게(판단 3) */
  function settle(row,had){
    var nav=navOf(row),k=nav&&nav.getAttribute('data-key'),n=nav&&after(nav),nk=n&&n.getAttribute('data-key');
    return refresh().then(function(){
      var a=document.activeElement;
      if(!had||(a&&a!==document.body&&a.isConnected&&!(a.closest&&a.closest('.toast'))))return;
      var to=byKey(k)||byKey(nk);if(to)focusNav(to);
    });
  }

  /* ── 받는 스크립트가 없는 화면의 폼(만든 순, 맡길 거리) ── */
  function req(u,o){
    var b=new URLSearchParams();Object.keys(o).forEach(function(n){if(o[n]!=null&&o[n]!=='')b.set(n,o[n]);});
    return fetch(u,{method:'POST',credentials:'same-origin',cache:'no-store',body:b}).then(function(r){
      return r.json().catch(function(){return {ok:false,said:'응답 '+r.status};});});
  }
  function bad(j){return !j||j.ok===false||!!j.error;}
  function pinned(j){return j.pinned?'고정했다':'고정을 풀었다'+((j.ids||[]).length>1?' — 사슬 '+j.ids.length+'건':'');}
  function mine(n){var F=window.wdFresh;return F&&F.mine?F.mine([+n]):null;}
  document.addEventListener('submit',function(e){
    var f=e.target,k=f&&f.getAttribute?f.getAttribute('data-ra-f'):'';
    if(!k||e.defaultPrevented||!window.fetch)return;
    e.preventDefault();
    var row=rowOf(f),u=f.action,o={},m=/\/issues\/(\d+)\//.exec(u),n=m?m[1]:'',had=!!row&&row.contains(document.activeElement)&&!phone();
    new FormData(f).forEach(function(x,y){o[y]=x;});o.fmt='json';
    if(k==='done'){o.end='완료';o.was=f.getAttribute('data-wf-was');}
    if(k==='reopen'){o.undo_any='1';o.was=f.getAttribute('data-wf-was');}
    var t=mine(n);
    req(u,o).then(function(j){
      if(j&&j.page){
        ['end','was'].forEach(function(n){var i=document.createElement('input');i.type='hidden';i.name=n;i.value=o[n];f.appendChild(i);});      /* 경고 화면이 되싣는다 — 빠지면 「그래도 완료」가 끝난 방식 · 기록 · 되돌리기 · 그새 바뀜 막이를 잃는다 */
        f.hidden=true;document.body.appendChild(f);HTMLFormElement.prototype.submit.call(f);return;       /* 닫기 전 경고 — 화면으로 거친다 */
      }
      if(bad(j)){say('#'+n+' '+(j&&(j.said||j.error)||'서버가 받지 않았다'));return;}
      var one=(j.ids||[]).length===1&&String(j.ids[0])===n,back=k!=='pin'?j.undo:j.pinned?{on:'0'}:one?{on:'1',rank:(j.ranks||{})[n]}:null;
      say('#'+n+' '+(k==='pin'?pinned(j):j.said),back?function(){
        req(j.undo_to||u,Object.assign({token:o.token,fmt:'json'},back)).then(function(x){
          say('#'+n+' '+(bad(x)?'되돌리지 못했다 — '+(x.said||x.error):k==='pin'?pinned(x):x.said||'되돌렸다'));if(row)settle(row,!phone());else refresh();
        },function(){say('#'+n+' 보냈는지 모른다 — 목록을 다시 받았다');refresh();});
      }:null);
      if(row)settle(row,had).then(function(){if(t&&window.wdFresh&&wdFresh.adopt)wdFresh.adopt(t,null);});else refresh();
    },function(){say('#'+n+' 보냈는지 모른다 — 목록을 다시 받았다. 그대로면 다시 누른다');refresh();});
  });
  /* 다시 챙길 날 창(web/recheck.js)이 한 일 — 목록을 든 화면이 흐름이 아니면 여기서 다시 받는다 */
  document.addEventListener('wd:diag',function(e){
    if(e.defaultPrevented||!tpl()||!(window._mvAgain||window.esqDelegate))return;
    e.preventDefault();refresh();
  });

  /* 시트의 다시 챙길 날 — 시트를 먼저 닫고 행에서 연다. 그래야 창이 닫힌 뒤 초점이 그 행의 ⋯ 로 돌아온다 */
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('.sheet a[data-ra-k=resv]'):null,d=b&&live(open);if(!d)return;
    e.preventDefault();e.stopPropagation();esqSheet.close('act');
    var a=b.cloneNode(false);a.hidden=true;d.appendChild(a);a.click();a.remove();
  },true);
  /* 시트를 연 사이 목록이 갈렸으면 같은 이슈의 새 ⋯ */
  function live(d){return !d||d.isConnected?d:document.querySelector('details.ra[data-iid="'+v(d,'iid')+'"]');}

  /* ── 검색 창 「이 행」(web/palette.js) ── 메뉴는 열 때 채우니, 닫힌 채로는 `lines` 가 떼어 낸 줄을 메뉴 차례대로 준다(목록은 안 건드린다). 고르면
     `real` 이 그 행의 ⋯ 를 채우고 진짜 줄을 돌려준다 — 그 사이 목록이 갈렸어도 같은 이슈의 새 ⋯ 다 */
  function lines(row){
    var d=row.querySelector('details.ra');
    return d&&tpl()?[].map.call(menu(d).children,function(b){b._ra=d;return b;}):[];
  }
  function real(b){var d=live(b._ra);if(!d)return null;fill(d);return d.querySelector('[data-ra-k="'+b.getAttribute('data-ra-k')+'"]');}
  /* 판의 줄 `el` 이 이 행 ⋯ 의 줄과 같은 일인가 — 창에 두 번 세우지 않는다 */
  function twin(row,el){
    var d=row.querySelector('details.ra'),p=el.closest('[data-pl]'),pl=p?p.getAttribute('data-pl'):'';
    var st=el.tagName==='OPTION'?el.value:((el.form&&el.form.elements.state)||{}).value;
    return !!d&&v(d,'ra').split(' ').some(function(k){
      if(k==='rep')return el.getAttribute('href')===v(d,'rep');
      if(k==='resv')return pl==='recheck';
      var x=RF[k]&&RF[k](d);
      return !!x&&(x[2].state?st===x[2].state:pl===x[0]);
    });
  }

  window.esqRowActs={show:show,done:done,rowOf:rowOf,defer:defer,ACT:ACT,lines:lines,real:real,twin:twin};
})();
