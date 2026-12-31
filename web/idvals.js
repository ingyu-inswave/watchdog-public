/* 꼬리 줄에서 값 바꾸기(이슈 #20621 판 2, 결정 21~33) — 값을 누르면 그 아래에 고르는 판이 뜨고, 고르면 바로 저장한다.
   `issues.render_issue_detail` 이 이슈 상세에만 싣는다. `web/repopick.js`(`wdParts` — 자리 다시 그리기) 뒤에 선다.
   - 판의 속은 서버가 값마다 `<template data-vp="<열쇠>">` 으로 그린다(`issue_vals`, 마크업 계약은 그 머리말). 줄마다 보낼 칸(`data-body`)과 「그새
     바뀌었나」 가드(`data-vp-guard`)가 들어 있어 여기서는 값의 뜻을 모른다.
   - `mount(그릇, 열쇠, 주인)` 이 판의 속을 담고 고르기(누름·화살표·찾기·여럿 고르기·폼)까지 맡는다. 닫기와 초점은 주인 몫이고 주인은 셋이다:
     값이나 옆 칸 줄(`#iset`) 아래에 뜨는 판, 시트를 쓰는 창(`sheets`)의 셸 시트, 그리고 설정이나 ⋯ 를 담은 시트(web/idhead.js) 안의 한
     걸음(`esqSheet.step`). 걸음에서는 뒤로 가기, 돌아가기 단추, 고르기가 모두 앞의 속으로 돌아간다.
   - 뜬 판은 `body` 끝에 선다. 꼬리 줄은 저장할 때마다 통째로 다시 그려지므로 그 안에 두면 다른 저장이 열어 둔 판을 지운다. 다시 그린 뒤
     (`wd:parts`)에 펼침 표지, `data-fresh-hold`, 도는 표시를 새 꼬리 줄에 옮긴다.
   - 저장은 한 줄로 차례차례 간다. 저장하는 동안 그 값만 안 눌린다(`aria-busy`, 꼬리 줄과 설정 줄 둘 다). 가드는 사람이 고를 때 본 값 그대로이고,
     내 앞 저장이 함께 바꾼 값만큼만 옮긴다(`moved`) — 다시 그린 판에서 읽으면 그새 남이 바꾼 값을 말없이 덮는다. 답이 온 저장은 자리를 다시
     그리는 중이어도 같은 값의 다음 저장(되돌리기·「그래도」)을 받는다.
   - 글과 날짜 폼에 쓴 것은 치는 대로 이 기기에 남는다(web/keep.js, `issue-val:<이슈>:<열쇠>`) — 저장이 막히거나 저장하지 않고 닫거나 화면을
     떠났다 와도 다시 열면 그 글이 들어 있다. 기기에 못 적으면 이 문서 안에만 둔다(`drafts`).
   - 됐으면 알림과 10초 되돌리기(답의 `undo` 를 그대로 되보낸다)다. 못 바꾼 까닭은 꼬리 줄 아래 `[data-iv-msg]` 에 닫거나 새로 고를 때까지 남는다. 설정
     시트가 열려 있으면 그 맨 위에도 선다.
   - 주소 조각 `#irepo`·`#irepo-row` 는 저장소 판을, `#ival` 은 첫 값을 가리킨다. */
(function(){
  if(window.wdVals||!window.wdParts)return;
  var UNDO_MS=10000,SAY_MS=4000,WAIT_MS=30000,EDGE=16,GAP=4,MIN=96,TWICE_MS=500;
  function one(s,r){return (r||document).querySelector(s);}
  function all(s,r){return [].slice.call((r||document).querySelectorAll(s));}
  function seen(el){return el.checkVisibility?el.checkVisibility():el.getClientRects().length>0;}      /* 닫힌 접이 안의 것은 네모가 있어도 안 보인다 */
  function mods(e){return e.ctrlKey||e.metaKey||e.altKey;}
  function read(el,name){return JSON.parse(el.getAttribute(name));}
  function icon(name){return '<span class="msr'+(name==='progress_activity'?' spin':'')+'" aria-hidden="true">'+name+'</span>';}
  function sheets(){return !!(window.esqSheet&&window.esqSwipe&&esqSwipe.phone());}      /* 셸 시트를 쓰는 창(폰) */
  function button(key){return one('.id-tail button.ivb[data-v-open="'+key+'"]');}
  function tpl(key){return one('.id-tail template[data-vp="'+key+'"]');}
  function row(key){return one('#iset summary[data-v-open="'+key+'"]');}      /* 설정 줄 — 옆 칸이나 시트에 담긴 채 */
  function lifted(){return sheets()&&esqSheet.isOpen()?one('.sheet>:is(#iset,.id-mpanel)'):null;}      /* web/idhead.js 가 시트에 담은 것 */
  function inner(key){var t=tpl(key);return t&&one('.vp-in',t.content);}

  /* 조사 — `repo_state.josa` 와 같은 규칙. 「L 이틀+」처럼 소리 없는 글자로 끝나면 그 앞을 본다 */
  function josa(word,a,b){
    var w=word.toLowerCase().replace(/[^가-힣a-z0-9]+$/,'').replace(/([lmn])e$/,'$1'),c=w.slice(-1),ro=b==='로',n=c.charCodeAt(0)-0xac00;
    if(n>=0&&n<=11171)return n%28&&!(ro&&n%28===8)?a:b;
    return c&&(ro?'mn036':'lmnr013678').indexOf(c)>=0?a:b;
  }

  /* ── 판의 속 ── */
  /* 저장되지 않은 폼의 글 {열쇠: {vals, sent, now, seen}} — `sent` 는 보냈다가 막혔나, `now` 는 막힌 때 서버의 지금 값(모르면 빈 글), `seen` 은
     안 보낸 글을 쓰기 시작한 때의 가드(그새 값이 바뀌었는지 견준다) */
  var drafts={};
  function kn(key,url){return 'issue-val:'+((/\/issues\/(\d+)\//.exec(url||'')||[])[1]||'')+':'+key;}
  function draftOf(key,url){var K=window.wdKeep,e=K&&K.get(kn(key,url));return e&&e.v||drafts[key]||null;}
  function stash(key,url,d){
    var ok=!!window.wdKeep&&wdKeep.set(kn(key,url),d);
    if(ok)delete drafts[key];else drafts[key]=d;
    return ok;
  }
  function drop(key,url){delete drafts[key];if(window.wdKeep)wdKeep.del(kn(key,url));}
  /* `box` 에 `key` 의 판을 담고 고르기까지 맡는다. 주인 `host` 는 `close(초점을 돌려줄까)`, `moved()`(높이가 바뀌었다), `away(할 일)`(다
     비키고 다른 자리로 간다), `view`(구르는 상자)를 준다.
     돌려주는 것: `focus(글 칸도 되나)` 처음 초점, `sync()` 꼬리 줄이 다시 그려진 뒤 부른다 — 판이 달라졌으면 고르던 줄을 지킨 채 새 속으로
     바꾸고, 고치던 것(여럿 고르기·폼에 친 글)이 있으면 둔다. `leave()` 판이 걷힐 때 부른다. */
  function mount(box,key,host){
    var src='',touched=false,had='',keys=true,done=false;
    function wrap(){return one('.vp-in',box);}
    function url(){return wrap().getAttribute('data-vp-url');}
    function ids(){return all('[data-vp-many] .vo[aria-selected=true]',box).map(function(r){return +r.getAttribute('data-id');}).sort(function(a,b){return a-b;}).join(',');}
    function fill(){var t=tpl(key);src=t.innerHTML;box.replaceChildren(document.importNode(t.content,true));touched=false;had=ids();draft();}
    function draft(){
      var f=one('.vf',box),d=f&&draftOf(key,url()),n;if(!d)return;
      if(window.wdKeep)wdKeep.own(box,true);
      if(all('input',f).every(function(i){return i.value===d.vals[i.name];})){drop(key,url());return;}      /* 그새 그 값이 됐다 */
      Object.keys(d.vals).forEach(function(k){if(f.elements[k])f.elements[k].value=d.vals[k];});
      n=document.createElement('p');n.className='vn w';n.setAttribute('data-vp-draft','');
      n.textContent=(d.sent?'저장하지 못한 글이다':'저장하지 않은 글이다')+(d.now?'. 지금 값은 「'+d.now+'」'+josa(d.now,'이다','다')
        :d.seen&&d.seen!==wrap().getAttribute('data-vp-guard')?'. 쓰는 사이 값이 「'+plain(f)+'」'+josa(plain(f),'으로','로')+' 바뀌었다':'');
      f.prepend(n);touched=true;
    }
    /* 폼이 그려질 때의 값을 글로 — 칸이 여럿이면 칸 이름을 단다 */
    function plain(f){
      var at=all('input',f);
      return at.map(function(i){return (at.length>1?i.parentNode.firstChild.textContent+' ':'')+(i.defaultValue.replace(/,/g,', ')||'없음');}).join(' · ');
    }
    /* 저장하지 않고 닫은 글을 남긴다. 닫힌 시트는 내려가는 동안 속을 담고 있고 그 뒤에도 비우지 않으므로, 보이는 글은 두고 기본값만 맞춰
       「친 글」로 세지 않게 한다(web/fresh.js `dirty`) */
    function leave(){
      if(!done)note();
      all('.vf input',box).forEach(function(i){i.defaultValue=i.value;});
    }
    /* 폼의 글을 적는다 — 치는 동안과 닫을 때 */
    function note(){
      var at=all('.vf input',box),d,vals={},ok=true;
      if(!at.length)return;
      d=draftOf(key,url());
      at.forEach(function(i){vals[i.name]=i.value;});
      if(at.every(function(i){return i.value===i.defaultValue;}))drop(key,url());
      else if(!d||at.some(function(i){return i.value!==d.vals[i.name];}))
        ok=stash(key,url(),{vals:vals,sent:false,now:d?d.now:'',seen:d?d.seen:wrap().getAttribute('data-vp-guard')});
      if(window.wdKeep)wdKeep.own(box,ok);
    }
    function finder(){var f=one('[data-vp-find]',box);return f&&seen(f)?f:null;}
    /* 화살표가 걷는 것 — 안 잠긴 줄, 그 뒤의 「고른 대로 저장」·「맞다」·「저장소 화면 열기」. Tab 은 판을 닫으므로 이 길로 닿는다 */
    function stops(){return all('.vo:not([aria-disabled=true]),[data-vp-save],form:not(.vf) button,a.rk-btn',box).filter(seen);}
    function first(){return stops().filter(function(r){return r.getAttribute('aria-selected')==='true';})[0]||stops()[0];}
    function focus(typing){
      keys=typing!==false;
      var at=keys&&(finder()||one('.vf input',box))||first()||box,cur=one('.vo[aria-selected=true]',box);
      at.focus({preventScroll:true});
      host.view.scrollTop=cur&&at===cur&&cur.offsetTop+cur.offsetHeight>host.view.clientHeight?cur.offsetTop-host.view.clientHeight/2:0;
    }
    function send(body,word){
      var v=wrap(),job={key:key,name:v.getAttribute('data-vp-name'),url:v.getAttribute('data-vp-url'),guard:read(v,'data-vp-guard'),body:body,word:word};
      done=true;host.close(true);start(job);
    }
    function many(){
      touched=true;one('[data-vp-one]',box).hidden=true;one('[data-vp-many]',box).hidden=false;
      filter();var at=keys&&finder()||first();if(at)at.focus({preventScroll:true});
    }
    function toggle(row){
      var on=row.getAttribute('aria-selected')!=='true';touched=true;
      row.setAttribute('aria-selected',String(on));row.firstElementChild.outerHTML=on?icon('check'):'<span></span>';
    }
    function saveMany(b){
      var now=ids(),names=all('[data-vp-many] .vo[aria-selected=true]',box).map(function(r){return r.getAttribute('data-word');});
      if(now===had){host.close(true);return;}
      send(Object.assign(read(b,'data-body'),{project_ids:now}),!names.length?one('[data-vp-one] .vo',box).getAttribute('data-word')
        :names[0]+(names.length>1?' 외 '+(names.length-1)+'개':''));
    }
    function choose(row){
      if(row.getAttribute('aria-disabled')==='true')return;
      if(row.hasAttribute('data-vp-hand')){done=true;host.away(handOver);return;}
      if(row.hasAttribute('data-vp-more')){many();return;}
      if(row.hasAttribute('data-id')){toggle(row);return;}
      if(row.getAttribute('aria-selected')==='true'||!row.hasAttribute('data-body')){host.close(true);return;}
      send(read(row,'data-body'),row.getAttribute('data-word'));
    }
    function norm(s){return s.toLowerCase().replace(/\s/g,'');}
    function filter(){
      var f=one('[data-vp-find]',box),none=one('[data-vp-none]',box),left=0;if(!f)return;
      all('[role=listbox] .vo',box).forEach(function(r){r.hidden=norm(one('.n',r).textContent).indexOf(norm(f.value))<0;if(seen(r))left++;});
      none.hidden=left>0;host.moved();
    }
    function sync(){
      var t=tpl(key);if(!t){host.close(false);return;}
      if(touched||t.innerHTML===src)return;
      var a=document.activeElement,on=box.contains(a),f=one('[data-vp-find]',box),q=f&&f.value,typing=a===f,mark=on&&a.getAttribute('data-body'),y=host.view.scrollTop,at;
      fill();
      f=one('[data-vp-find]',box);if(f&&q){f.value=q;filter();}
      if(on){
        at=typing&&f||mark&&stops().filter(function(r){return r.getAttribute('data-body')===mark;})[0]||first()||box;
        at.focus({preventScroll:true});host.view.scrollTop=y;
      }
      host.moved();
    }
    box.addEventListener('click',function(e){
      var r=e.target.closest('.vo,[data-vp-save]');if(!r||e.button||done)return;      /* 고른 뒤에도 비키는 동안 잠깐 보인다 */
      if(r.hasAttribute('data-vp-save'))saveMany(r);else choose(r);
      if(!pop||pop.leaving)shutAt=Date.now();
    });
    box.addEventListener('input',function(e){if(e.target.matches('[data-vp-find]'))filter();else{touched=true;note();}});
    box.addEventListener('submit',function(e){
      if(!e.target.matches('.vf'))return;      /* 「맞다」는 web/repopick.js 가 보낸다 */
      e.preventDefault();if(!done)send(Object.assign(read(e.target,'data-body'),Object.fromEntries(new FormData(e.target))),null);
    });
    box.addEventListener('keydown',function(e){
      var k=e.key,a=document.activeElement,find=a===one('[data-vp-find]',box),list,i,n;
      if(mods(e))return;
      if(k!=='Escape'&&k!=='Tab'&&k!=='Shift'&&!/^F\d/.test(k))e.stopPropagation();      /* 화면의 글자 키(`r`·`d`·`;`·`?`)는 판이 열린 동안 쉰다 */
      if(e.isComposing||e.keyCode===229||a.matches('.vf input'))return;
      if(e.repeat&&(k==='Enter'||k===' ')&&!find){e.preventDefault();return;}               /* 판을 연 Enter 를 누른 채면 바로 골라진다 */
      list=stops();i=list.indexOf(a);
      if(k==='ArrowDown')n=i+1;else if(k==='ArrowUp')n=i<0?-1:i-1;
      else if(!find&&k==='Home')n=0;else if(!find&&k==='End')n=-1;
      else{if(find&&k==='Enter'){e.preventDefault();if(!e.repeat&&list[0])list[0].click();}return;}
      e.preventDefault();n=list[(n+list.length)%list.length];
      if(n){n.focus({preventScroll:true});n.scrollIntoView({block:'nearest'});}
    });
    fill();
    return {focus:focus,sync:sync,leave:leave};
  }
  /* 「인계로 닫기」 — 받을 이슈가 있어야 닫히므로 저장하지 않고 작성칸의 「후속 등록」을 펴 제목 칸으로 간다 */
  function handOver(){
    var pane=one('.tlsec .composer .cp-follow'),tab=pane&&document.getElementById(pane.getAttribute('data-tab')),to=pane&&one('input[name=title]',pane);
    if(!tab||!to)return;
    var box=pane.closest('details');if(box)box.open=true;
    tab.checked=true;pane.scrollIntoView({block:'center'});to.focus({preventScroll:true});
  }

  /* ── 여는 자리 ── 값이나 옆 칸 줄 아래에 뜨는 판, 셸 시트, 시트 안의 한 걸음 */
  /* pop: {key, side(설정 줄에서 열었나), el, ctl, up, sheet, step, from(누른 것), y(걸음 앞의 구른 자리), leaving, focus}. shutAt: 판 안을 눌러 닫은 때 */
  var pop=null,shutAt=0;
  function anchor(){return pop&&(pop.side?row(pop.key):button(pop.key));}
  function mark(on){
    var a=anchor(),t=one('.id-tail');
    if(a)a.setAttribute('aria-expanded',String(on));
    if(t){if(on)t.setAttribute('data-fresh-hold','');else t.removeAttribute('data-fresh-hold');}
  }
  /* 값 아래, 모자라면 위, 그래도 모자라면 넓은 쪽에서 높이를 줄여 안에서 구른다. 한 번 정한 위아래는 창 크기가 바뀔 때까지 지킨다(찾는 동안 뛰지 않게) */
  function place(){
    if(pop.sheet)return;
    var a=anchor();if(!a){close(false);return;}
    var el=pop.el,s=el.style,r=a.getBoundingClientRect(),y=el.scrollTop,o,h,view,below,above;
    s.left=s.top='0';s.maxHeight='';
    o=el.getBoundingClientRect();h=o.height;
    s.left=Math.max(EDGE,Math.min(pop.side?r.right-o.width:r.left,document.documentElement.clientWidth-EDGE-o.width))-o.left+'px';
    view=window._rowmenu&&_rowmenu.room?_rowmenu.room(a,el,a):{top:0,bot:window.innerHeight};
    below=view.bot-GAP*2-r.bottom-GAP;above=r.top-GAP-view.top-GAP*2;
    if(pop.up===null)pop.up=h>below&&(above>=h||above>below);
    var max=Math.max(MIN,Math.floor(pop.up?above:below));
    if(h>max){s.maxHeight=max+'px';h=max;}
    s.top=(pop.up?r.top-GAP-h:r.bottom+GAP)-o.top+'px';el.scrollTop=y;
  }
  /* 판이 걷혔다 — 표지를 걷고 초점을 연 자리로 돌린다 */
  function gone(focus){
    var p=pop,a=anchor(),t=p.from&&p.from.isConnected&&seen(p.from)?p.from:a;
    mark(false);pop=null;p.ctl.leave();
    if(!p.sheet)p.el.remove();
    else if(p.step&&esqSheet.isOpen()){p.el.remove();p.head.remove();one('.sheet').scrollTop=p.y;}      /* 시트째 내려갈 때는 담긴 채로 — 바로 빼면 빈 시트가 내려간다 */
    if(!focus)return;
    if(!t||!seen(t))t=p.step&&one('.sheet>.shead>b');
    if(t)t.focus({preventScroll:true});
  }
  /* 시트는 기록 칸을 쥐고 있다 — 시트째면 셸이 닫으며 걷고(`onClose` 가 `gone`), 걸음이면 뒤로 가기가 걷는다(`step` 이 `gone`) */
  function close(focus){
    var p=pop;if(!p)return;
    if(!p.sheet||!esqSheet.isOpen()){gone(focus);return;}
    if(p.leaving)return;
    p.focus=focus;
    if(!p.step)esqSheet.close();
    else if(p.hop){p.leaving=true;history.back();}
    else gone(focus);      /* 기록 칸을 못 쌓았다 — 뒤로 가면 화면을 떠난다 */
  }
  /* 시트를 다 걷고 다른 자리로 — 셸이 제 기록 칸을 걷은 뒤라야 옮긴 화면이 뒤로 밀리지 않는다 */
  function away(then){
    if(!sheets()||!esqSheet.isOpen()){close(true);then();return;}
    window.addEventListener('popstate',function(){requestAnimationFrame(function(){setTimeout(then,0);});},{once:true});
    esqSheet.close();
  }
  function head(name,back){
    return '<div class="shead">'+(back?'<button type="button" class="iv-bk" title="돌아가기" aria-label="돌아가기">'+icon('arrow_back')+'</button>':'')
      +'<b tabindex="-1">'+name+'</b><button type="button" class="sclose" aria-label="닫기">'+icon('close')+'</button></div>';
  }
  /* `from` 은 누른 것 — 옆 칸(`#iset`)의 줄이면 그 줄 아래에 320px 로 뜬다. 떴으면 true */
  function open(key,from){
    if(!tpl(key)||busy[key]||pop&&pop.leaving)return false;
    var sheet=sheets(),step=sheet&&!!lifted(),side=!!(from&&from.closest&&from.closest('#iset')),el=document.createElement('div'),
        name=inner(key).getAttribute('data-vp-name'),label=name+' 고르기',s=one('.sheet'),p;
    if(sheet&&pop)return false;
    close(false);
    el.tabIndex=-1;
    p=pop={key:key,side:side,el:el,up:null,sheet:sheet,step:step,from:from};
    if(!sheet){
      el.className='ivp'+(side?' side':'');
      el.setAttribute('role','dialog');el.setAttribute('aria-label',label);
      document.body.appendChild(el);
    }else{
      el.className='ivs';
      if(!step)esqSheet.open(head(name,false),{label:label,full:!!one('[data-vp-find]',tpl(key).content),onClose:function(how){
        if(pop!==p)return;
        gone(how!=='act'&&how!=='menu'&&p.focus!==false);
      }});
      else{
        p.y=s.scrollTop;
        one('.shandle',s).insertAdjacentHTML('afterend',head(name,true));
        p.head=one('.shead',s);one('.iv-bk',p.head).addEventListener('click',function(){close(true);});
        p.hop=esqSheet.step(function(){if(pop===p)gone(p.focus!==false);});
      }
      one('.shead',s).after(el);s.scrollTop=0;
    }
    p.ctl=mount(el,key,{close:close,away:away,view:sheet?s:el,moved:function(){if(pop===p&&p.ctl)place();}});
    el.addEventListener('keydown',sheet?sheetKey:popKey);
    mark(true);place();if(pop)p.ctl.focus(!sheet);
    return true;
  }
  function esc(e){return window._kb0?_kb0.takeEsc(e):e.key==='Escape'&&!e.defaultPrevented&&(e.preventDefault(),true);}
  function sheetKey(e){if(pop&&pop.step&&e.key==='Escape'&&esc(e))close(true);}      /* 걸음만 물러난다 — 시트째 닫는 Esc 는 셸이 받는다 */
  function popKey(e){
    if(esc(e)){close(true);return;}
    if(e.key!=='Tab'||mods(e))return;
    /* 폼 안에서는 칸을 옮기고, 끝에서 나갈 때와 폼이 아닌 판에서는 닫는다. Tab 의 제 동작이 값에서 다음 값으로 옮긴다 */
    var f=one('.vf',pop.el),at=f?all('input,button',f):[],i=at.indexOf(document.activeElement);
    if(i>=0&&at[i+(e.shiftKey?-1:1)])return;
    if(e.shiftKey)e.preventDefault();
    close(true);
  }
  function outside(t){var a=anchor();return !!pop&&!pop.sheet&&!pop.el.contains(t)&&!(a&&a.contains(t));}
  document.addEventListener('focusin',function(e){if(outside(e.target))close(false);});
  document.addEventListener('keydown',function(e){      /* 초점이 판을 놓쳤을 때(누른 글이 사라졌다) */
    if(!pop||pop.sheet||pop.el.contains(e.target))return;
    popKey(e);
    if(pop&&!mods(e)&&(e.key.length===1||e.key==='Process')&&e.key!==' ')e.stopPropagation();
  },true);
  window.addEventListener('resize',function(){      /* 돌리거나 넓힌 창 — 시트와 뜬 판은 서로의 창에 서지 않는다. 걸음은 담은 쪽(web/idhead.js)이 시트째 닫는다 */
    if(!pop)return;
    if(pop.sheet){if(!sheets()&&!pop.step&&esqSheet.isOpen())esqSheet.close();}
    else if(sheets())close(false);
    else{pop.up=null;place();}
  });

  /* ── 누름과 글쇠 ── */
  /* 줄을 두 번 누르면 첫 누름이 판을 닫아 둘째가 판 밑의 것에 떨어진다 */
  function twice(e){if(e.detail>1&&!pop&&Date.now()-shutAt<TWICE_MS&&!e.target.closest('.id-tail')){e.preventDefault();e.stopImmediatePropagation();return true;}return false;}
  window.addEventListener('mousedown',twice,true);
  window.addEventListener('click',function(e){
    if(twice(e))return;
    var t=e.target,a=t.closest&&t.closest('a[href]'),to=a&&a.pathname===location.pathname&&a.hash;
    if(outside(t))close(false);
    if(to&&!e.button&&!mods(e)&&!e.shiftKey&&go(to,a))e.preventDefault();
  },true);
  /* 여는 자리 — 꼬리 줄의 값과 설정 줄. 판이 없는 줄(못 그렸다)은 접이와 폼 그대로다 */
  var OPENS='.id-tail button.ivb[data-v-open],#iset summary[data-v-open]';
  function opener(e){return e.target.closest&&e.target.closest(OPENS);}
  document.addEventListener('click',function(e){
    var b=opener(e),key=b&&b.getAttribute('data-v-open'),side=b&&b.tagName==='SUMMARY';
    if(!b||e.defaultPrevented||!tpl(key))return;
    if(side)e.preventDefault();
    if(pop&&pop.side===side&&pop.key===key)close(true);else open(key,b);
  });
  document.addEventListener('keydown',function(e){
    var b=e.key==='ArrowDown'&&!mods(e)&&!e.shiftKey&&!pop&&opener(e);
    if(b&&open(b.getAttribute('data-v-open'),b)){e.preventDefault();e.stopPropagation();}
  },true);
  all('#iset summary[data-v-open]').forEach(function(b){if(tpl(b.getAttribute('data-v-open')))b.setAttribute('aria-haspopup','dialog');});
  /* 주소 조각과 같은 쪽의 링크. 맡았으면 true */
  function mine(hash){return hash==='#ival'?!!one('.id-tail button.ivb'):(hash==='#irepo'||hash==='#irepo-row')&&!!tpl('repo');}
  function go(hash,from){
    if(!mine(hash))return false;
    if(!lifted())one('.id-tail').scrollIntoView({block:'nearest'});
    if(hash==='#ival')one('.id-tail button.ivb').focus({preventScroll:true});else open('repo',from);
    return true;
  }
  function arrive(){
    var h=location.hash;if(!mine(h))return;
    if(one(':target'))location.replace('#_');      /* `replaceState` 는 `:target` 을 못 걷는다 — 남으면 좁은 창에 저장소 시트가 함께 선다 */
    history.replaceState(null,'',location.pathname+location.search);      /* 시트가 제 기록 칸을 쌓기 전에 */
    go(h);
  }
  window.addEventListener('hashchange',arrive);
  if(document.readyState==='complete')setTimeout(arrive,0);else window.addEventListener('load',function(){setTimeout(arrive,0);});

  /* ── 저장 ── */
  /* job: {key, name, url, guard, body, word} + own(까닭 줄에서 다시 보낸다)·undoing(되돌리기) */
  var line=Promise.resolve(),waiting=0,busy={},ahead=[];      /* ahead: 저장은 됐는데 판의 가드에 아직 안 든 내 변경 */
  /* 내 저장이 함께 바꾼 값 {이름: [앞, 뒤]} — `/set` 의 답(`undo` 는 앞 값, `undo.was` 는 뒤 값)이 말한 것만이다: 담당을 정하면 채워지는 담당 팀원과
     그 되돌리기, 태그 글로 바꾼 저장소(`key`). 저장소·상태가 바꾼 태그와 다시 열기가 바꾼 마감은 옮기지 않는다 — 그 폼은 앞 값이 든 글을 통째로
     보내므로 가드를 옮기면 방금 고른 저장소와 떨어진 대기 태그를 되살린다. 막히고 까닭이 선다. */
  function moved(job,d){
    var b=job.undoing?job.body:d.undo,out={},was;
    if(!b||!b.set||!b.was)return out;
    was=JSON.parse(b.was);
    Object.keys(was).forEach(function(k){if(typeof b[k]==='string')out[k]=job.undoing?[was[k],b[k]]:[b[k],was[k]];});
    if(out.tags)out.key=out.tags.map(function(t){return (/(?:^|,)repo:([^,]+)/.exec(t)||['',''])[1];});
    delete out.tags;delete out.due;delete out.promised;
    return out;
  }
  function shift(job,m){
    var g=job.guard,v;if(!g)return;
    if('seen' in g){
      v=JSON.parse(g.seen);Object.keys(v).forEach(function(k){if(m[k]&&v[k]===m[k][0])v[k]=m[k][1];});
      job.guard={seen:JSON.stringify(v)};
    }else if(job.key==='repo'&&m.key&&g.was===m.key[0])job.guard={was:m.key[1]};
  }
  function hold(ms){if(window.wdFresh&&wdFresh.hold)wdFresh.hold(waiting?WAIT_MS:ms);}
  function ticket(){return window.wdFresh&&wdFresh.mine?wdFresh.mine():null;}
  function free(t){if(t&&window.wdFresh&&wdFresh.adopt)wdFresh.adopt(t,null);}
  function say(text,undo){if(window.nxToast)nxToast(text,undo||null,0,null,undo?UNDO_MS:SAY_MS);}
  function shown(b){
    var x=one('.ivx',b)||one('.pill',b).cloneNode(true);
    all('.msr',x).forEach(function(m){m.remove();});return x.textContent.trim();
  }
  /* 새 글에 도는 표시 — 꼬리 줄의 값과 설정 줄. 되돌릴 앞 꼴을 `job` 에 둔다. 다시 그려져 새 자리가 섰으면 그것이 앞 꼴이다 */
  function paint(job){
    var b=button(job.key),r=row(job.key),v=r&&one('.v',r),x;
    if(b&&job.word!==null){
      if(job.at!==b){job.at=b;job.html=b.innerHTML;job.label=b.getAttribute('aria-label');}
      b.setAttribute('aria-busy','true');b.setAttribute('aria-disabled','true');b.setAttribute('aria-label',job.name+' '+job.word+' — 저장하는 중');
      if((x=one('.ivx',b))){x.textContent=job.word;x.classList.remove('no');if(!one('.spin',b))b.insertAdjacentHTML('beforeend',icon('progress_activity'));}
      else{x=one('.pill',b);x.textContent=job.word;x.insertAdjacentHTML('beforeend',icon('progress_activity'));}
    }
    if(!v)return;
    if(job.cell!==v){job.cell=v;job.cellHtml=v.innerHTML;}
    r.setAttribute('aria-busy','true');r.setAttribute('aria-disabled','true');
    if(job.word===null)v.innerHTML=job.cellHtml;else v.textContent=job.word;      /* 글과 날짜는 저장된 꼴을 여기서 모른다 */
    v.insertAdjacentHTML('beforeend',icon('progress_activity'));
  }
  function unlock(job){
    var r=row(job.key);delete busy[job.key];
    if(r){r.removeAttribute('aria-busy');r.removeAttribute('aria-disabled');}
  }
  /* 다시 그리지 않고 끝낼 때 — `keep` 이면 새 글을 두고 표시만 걷는다(저장은 됐는데 다시 그리기가 실패했다) */
  function settle(job,keep){
    if(busy[job.key]!==job)return;
    unlock(job);
    var b=job.at,v=job.cell;
    if(b&&b.isConnected){
      b.removeAttribute('aria-busy');b.removeAttribute('aria-disabled');b.setAttribute('aria-label',job.label);
      if(keep)all('.spin',b).forEach(function(m){m.remove();});else b.innerHTML=job.html;
    }
    if(v&&v.isConnected){if(keep)all('.spin',v).forEach(function(m){m.remove();});else v.innerHTML=job.cellHtml;}
  }
  document.addEventListener('wd:parts',function(e){
    if(e.detail.names.indexOf('tail')<0)return;
    ahead=[];
    Object.keys(busy).forEach(function(k){if(busy[k].answered)unlock(busy[k]);else paint(busy[k]);});
    if(pop){mark(true);pop.ctl.sync();if(pop)place();}
  });
  function start(job){
    var b=button(job.key),r=row(job.key),last=busy[job.key];
    if(last&&!last.answered)return;
    if(last)settle(last,last.keep);      /* 답은 왔고 다시 그리는 중이다 — 도는 표시를 걷고 이 저장이 자리를 잇는다 */
    job.was=b?shown(b):r?one('.v',r).textContent.trim():'';waiting++;
    ahead.forEach(function(m){shift(job,m);});
    busy[job.key]=job;paint(job);hold(WAIT_MS);
    if(job.own||job.undoing)unwarn(job.key);else unwarn();
    line=line.then(function(){return run(job);}).then(null,function(x){if(window.console)console.warn('idvals',x);settle(job);}).then(function(){waiting--;});
  }
  function post(url,body){
    var ctl=new AbortController(),t=setTimeout(function(){ctl.abort();},WAIT_MS),code=0;
    return fetch(url,{method:'POST',body:body,credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'},signal:ctl.signal})
      .then(function(r){code=r.status;return r.json();}).then(function(d){return {d:d,code:code};},function(){return {d:null,code:code};})
      .then(function(got){clearTimeout(t);return got;});
  }
  function run(job){
    var side=one('#iset form.kvform').elements,body=new URLSearchParams(job.body),now=inner(job.key),row,t=ticket();
    Object.keys(job.guard||{}).forEach(function(k){body.set(k,job.guard[k]);});
    body.set('token',side.token.value);body.set('back',side.back.value);body.set('fmt','json');
    /* 서버가 「고르면 생기는 일」을 주의색으로 적은 줄 — 세션이 저절로 뜬다(`issue_vals.claude_note`) */
    row=now&&all('.vo[data-body]',now).filter(function(r){return r.getAttribute('data-body')===JSON.stringify(job.body);})[0];
    job.starts=!!(row&&one('.d.go',row));
    return post(job.url,body).then(function(got){
      var d=got.d,ok=!!(d&&d.ok),m,undo=ok&&d.undo?function(){start({key:job.key,name:job.name,url:job.url,guard:null,body:d.undo,word:job.was,undoing:true});}:null;
      waiting--;hold(undo?UNDO_MS:0);waiting++;      /* 이 저장은 끝났다 — 뒤에 기다리는 저장만 센다 */
      if(job.word===null&&!ok&&!(d&&d.now&&d.now.same))stash(job.key,job.url,{vals:job.body,sent:true,now:d&&d.now?d.now.word:''});
      if(!d||typeof d.ok!=='boolean'){free(t);settle(job);lost(job,got.code);return;}
      if(ok){
        m=moved(job,d);ahead.push(m);Object.keys(busy).forEach(function(k){if(k!==job.key)shift(busy[k],m);});
        if(job.word===null||job.undoing)drop(job.key,job.url);
        say((d.said||d.toast)+after(job,d),undo);
      }else refused(job,d);
      job.answered=true;job.keep=ok||!!d.now;
      return redraw(job.key,t).then(function(done){if(!done)settle(job,job.keep);if(ok)mirror(job.key);});
    });
  }
  function after(job,d){
    if(job.undoing||!job.guard)return '';
    if(!d.undo&&job.key==='size'&&JSON.parse(job.guard.seen).size==='')return '. 비울 수는 없으니 틀렸으면 다시 고른다';
    return job.starts?'. 자리가 나면 세션이 뜬다':'';
  }
  /* 다시 그릴 자리 — 저장소와 태그는 저장소 값이 보이는 자리 모두(`wdParts.own`) */
  function redraw(key,t){
    var names=['tail','line','acts','watch',key+'-v',key];      /* `watch` 는 지켜보기의 켜짐 줄 — 단추(`acts`)와 함께 바뀌어야 한다(web/livewatch.js) */
    if(key==='state')names.push('rc','rc-row');      /* 닫으면 다시 챙길 날 줄이 걷히고 다시 열면 돌아온다 */
    if(key==='owner')names.push('assignee-v','assignee');      /* 담당을 정하면 비어 있던 담당 팀원이 함께 채워진다 */
    if(key==='proj')names.push('edit-ms');
    if(key==='tags'||key==='repo')names=names.concat(wdParts.own);
    return wdParts.redraw(names,t);
  }
  /* 본문 편집 폼의 같은 칸을 새 값으로 — 그 폼은 전 칸을 다시 써서, 옛 값이 남으면 다음 저장이 방금 고른 것을 되돌린다. 다시 그린 설정 줄의
     폼에서 읽고 그 칸만 고친다(친 글이 든 다른 칸은 그대로). 저장소는 태그 칸이 `edit-tags` 자리라 이미 바뀌었다 */
  function mirror(key){
    var to=one('.pane.edit form');if(!to)return;
    (key==='owner'?['owner','assignee']:[key]).forEach(function(k){
      var from=one('#iset form.kvform[data-rk-part="'+k+'"]');
      [].forEach.call(from?from.elements:[],function(a){
        if(!a.name||a.type==='hidden')return;
        [].forEach.call(to.elements,function(b){
          if(b.name!==a.name||a.type==='checkbox'&&b.value!==a.value)return;
          if(b.type==='checkbox')b.checked=b.defaultChecked=a.checked;
          else{b.value=a.value;if(b.tagName==='SELECT')[].forEach.call(b.options,function(o){o.defaultSelected=o.selected;});else b.defaultValue=b.value;}
        });
      });
    });
  }

  /* ── 못 바꾼 까닭 ── 꼬리 줄 바로 아래, 시트에 설정이나 ⋯ 를 담았으면 그 맨 위에도(web/idhead.js 가 자리를 두고 `tell` 을 부른다). 값마다 한
     줄이고 새로 고르면 모두 지운다. 서 있는 동안 화면이 스스로 다시 받지 않는다 */
  var whys={};      /* 열쇠 → 줄 하나를 새로 짓는 함수 */
  function unwarn(key){
    if(key)delete whys[key];else whys={};
    all('[data-iv-msg]').forEach(function(m){
      all('.iv-m',m).forEach(function(r){if(!key||r.getAttribute('data-k')===key)r.remove();});
      m.hidden=!m.firstElementChild;if(m.hidden)m.removeAttribute('data-fresh-hold');
    });
  }
  function put(m,key){m.setAttribute('data-fresh-hold','');m.hidden=false;m.append(whys[key]());}
  function tell(m){Object.keys(whys).forEach(function(k){put(m,k);});}
  /* `acts` 는 [글, 누르면 할 일이나 주소, 위험한가] 들이다 */
  function warn(job,lead,text,acts){
    unwarn(job.key);
    whys[job.key]=function(){return why(job,lead,text,acts);};
    all('[data-iv-msg]').forEach(function(m){put(m,job.key);});
  }
  function why(job,lead,text,acts){
    var r=document.createElement('div'),t=document.createElement('span'),g=document.createElement('span'),b,x;
    r.className='iv-m';r.setAttribute('data-k',job.key);r.innerHTML=icon('warning');
    t.className='t';b=document.createElement('b');b.textContent=lead;if(lead)t.append(b,' ');t.append(text);
    g.className='go';
    acts.forEach(function(a){
      var link=typeof a[1]==='string';
      x=document.createElement(link?'a':'button');x.className='btn ghost sm'+(a[2]?' no':'');x.textContent=a[0];
      if(link){
        x.href=a[1];
        x.addEventListener('click',function(e){if(lifted()){e.preventDefault();away(function(){location.hash=a[1];});}});      /* 갈 곳이 시트 밑이다 */
      }else{x.type='button';x.addEventListener('click',function(){back(job.key);a[1]();});}
      g.append(x);
    });
    x=document.createElement('button');x.type='button';x.className='iv-x';x.title='닫기';x.setAttribute('aria-label','닫기');x.innerHTML=icon('close');
    x.addEventListener('click',function(){back(job.key);unwarn(job.key);});
    g.append(x);r.append(t,g);
    return r;
  }
  function back(key){var b=[lifted()&&row(key),button(key),row(key),one('.id-set')].filter(function(x){return x&&seen(x);})[0];if(b)b.focus({preventScroll:true});}
  function retry(job,more,body){
    return function(){start({key:job.key,name:job.name,url:job.url,guard:more||job.guard,body:Object.assign({},job.body,body),word:job.want||job.word,own:true,undoing:job.undoing});};
  }
  function lost(job,code){
    warn(job,job.undoing?'되돌렸는지 모른다.':'저장했는지 모른다.',(code?'서버의 답을 읽지 못했다(HTTP '+code+')':'서버가 답하지 않았다')+'. 지금 보이는 값은 바꾸기 전 것이다',
      [[job.undoing?'다시 되돌리기':'다시 저장',retry(job)]]);
  }
  function refused(job,d){
    var now=d.now,head=job.undoing?'되돌리지 않았다.':'바꾸지 않았다.',word,next;
    if(d.page){
      warn(job,'닫지 않았다.','판 밖 등록 물음 '+d.asks.n+'건이 답 없이 남았다 「'+d.asks.title+'」. 이대로 닫으면 등록되지 않은 채 묻힌다',
        [['답하러 가기','#idec'],['그래도 닫기',retry(job,null,{confirm_register:'1'}),true]]);
    }else if(now){
      word=now.word;job.want=job.word;
      if(job.word!==null){job.word=word;if(busy[job.key]===job)paint(job);}
      if(now.same){drop(job.key,job.url);say('이미 「'+word+'」'+josa(word,'이다','다'));return;}
      /* 가드를 지금 값으로 바꿔 다시 보낸다 — `seen` 은 이름별 JSON 글, `was` 는 값 하나다 */
      next=job.guard&&('seen' in job.guard?{seen:JSON.stringify(now.vals)}:{was:now.vals[Object.keys(now.vals)[0]]});
      warn(job,head,'그새 다른 곳에서 '+job.name+josa(job.name,'이','가')+' 「'+word+'」'+josa(word,'으로','로')+' 바뀌었다',
        next?[[job.want===null||job.key==='state'?'그래도 바꾸기':'그래도 「'+job.want+'」'+josa(job.want,'으로','로'),retry(job,next)]]:[]);
    }else warn(job,'',d.said||d.toast||head,[]);
  }

  window.wdVals={open:open,close:close,tell:tell};
})();
