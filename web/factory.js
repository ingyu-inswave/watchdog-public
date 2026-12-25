/* 설정 화면과 내 메뉴 고치기 화면의 공장값 — 따르기, 담기, 올리기(이슈 #20509). 마크업과 `POST /settings/factory` 는 `factory_view.py` 다.
   모든 관제소의 설정 화면에 실리고 `web/setrow.js` 뒤에 선다. 듣개는 화면 뿌리와 문서에 한 벌이다(위임) — 갈아 끼운 줄과 카드도 받는다.
   - 단추는 하는 일(`data-fa`)만 들고 어느 칸인지는 감싼 자리가 말한다. 구획과 카드의 `tr` 은 `data-kind`·`data-k`, 공장값 줄은 칸 줄의
     `data-at`, 올린 벌은 `data-iid` 다(`spot`).
   - 답은 언제나 지금 DB 로 다시 그린 줄과 카드를 다 싣는다. 요청은 한 번에 하나씩 보낸다 — 앞 답의 카드가 뒤 답의 카드를 덮지 않는다.
   - 끊기거나 20초를 넘기면 `{ok: false}` 로 받고, 실패는 누른 자리에 「다시 하기」와 함께 선다.
   - 저장 전 값은 못 담는다. ⋯ 가 열릴 때 재서 담기 항목을 끄고 까닭을 바꿔 세운다(`gate`). 서버는 저장된 값만 안다.
   - 화면마다 다른 것은 `SCREENS` 의 한 벌이 말한다: `unsaved(구획)` 저장 전 값인가 · `land(자리, 하는 일, 답)` 답을 화면에 옮기기 ·
     `fail(자리, 하는 일, 답, 다시)` 실패를 말하기 · `seen(단추)` 담을 때 더 실을 것(없어도 된다) · `acts` 그 화면에만 있는 일.
   - 「공장값 따르기」는 누른 순간의 내 값(`data-own`)을 처음부터 싣고 다시 하기도 그것을 또 싣는다. 서버가 이미 지우고 답만 끊겼어도 되돌릴
     값이 남고, 그새 다른 창이 새로 저장한 값은 서버가 알아보고 안 지운다. */
(function(){
  if(window.wdFactory)return;
  var WAIT=20000,CARD='sec-factory',LATER='저장한 뒤에 담는다';

  /* ── 셈만 하는 것 ── */
  /* 폰 「이 화면」 칸 이름 — `factory_view.act` 와 같다. 여덟 자까지라 한 자리 수만 붙는다 */
  function plate(n){return '담은 공장값'+(n>=1&&n<=9?' '+n:'');}
  /* 그 칸으로 착지하며 화면을 다시 여는 주소 — 필터는 남긴다(`web/teamset.js` 의 것은 팀 밖에 없다) */
  function landUrl(path,search,key){
    var ps=String(search||'').replace(/^\?/,'').split('&').filter(function(p){return p&&!/^(at|done)(=|$)/.test(p);});
    return path+'?'+ps.concat('at='+encodeURIComponent(key)).join('&');
  }
  window.wdFactory={plate:plate,landUrl:landUrl};

  function q(el,sel){return el?el.querySelector(sel):null;}
  function all(el,sel){return el?[].slice.call(el.querySelectorAll(sel)):[];}
  function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function make(html){var t=document.createElement('template');t.innerHTML=html;return t.content.firstElementChild;}
  function focusTo(el){if(el)el.focus({preventScroll:true});return !!el;}
  /* 초점이 `el` 안이거나 갈 곳을 잃었나 — 그새 사람이 다른 칸으로 갔으면 뺏지 않는다 */
  function ours(el){var a=document.activeElement;return !a||a===document.body||(!!el&&el.contains(a));}
  /* `el` 이 있던 자리를 지킨 채 고친다 — 위의 카드가 자라면 보던 줄이 밀린다(굴림을 스스로 붙드는 브라우저에서는 0이다) */
  function steady(el,work){
    var y=el&&el.getBoundingClientRect().top,d;
    work();
    if(!el||!window.requestAnimationFrame)return;
    window.requestAnimationFrame(function(){
      d=el.isConnected?el.getBoundingClientRect().top-y:0;
      if(Math.abs(d)>1)window.scrollBy({top:d,behavior:'instant'});
    });
  }

  /* ── 보내기 ── */
  var line=Promise.resolve();
  function send(o){return line=line.then(function(){return ask(o);});}
  function ask(o){
    var tk=document.querySelector('input[name=token]'),b=new URLSearchParams({token:tk?tk.value:''}),ab=window.AbortController?new AbortController():null;
    Object.keys(o).forEach(function(k){b.append(k,o[k]);});
    var t=setTimeout(function(){if(ab)ab.abort();},WAIT);
    return fetch((window.WD_BASE||'')+'/settings/factory',{method:'POST',credentials:'same-origin',cache:'no-store',body:b,
      signal:ab?ab.signal:undefined}).then(function(r){return r.json();}).catch(function(){return {ok:false};}).then(function(r){
      clearTimeout(t);return r&&typeof r==='object'?r:{ok:false};});
  }

  /* ── 두 화면이 같이 쓰는 몫 ── */
  var busy={},again=null,scr=null;
  /* 단추가 말하는 자리 — `card` 는 카드에서 눌렀나, `i` 는 그 카드 행이 몇째인가 */
  function spot(b){
    var s=b.closest('.fac-mi')||b.closest('tr[data-kind]'),row=b.closest('.set-row'),set=b.closest('[data-iid]'),card=b.closest('#'+CARD);
    var at=s?{kind:s.getAttribute('data-kind'),key:s.getAttribute('data-k')}:set?{kind:'iid',key:set.getAttribute('data-iid')}
      :row?{kind:'spec',key:row.getAttribute('data-at')}:null;
    if(!at)return null;
    at.card=!!card;
    at.i=card?all(card,'tr [data-fa=cancel]').map(function(x){return x.closest('tr').getAttribute('data-k');}).indexOf(at.key):-1;
    return at;
  }
  function run(at,act,more){
    var id=at.kind+' '+at.key,o=at.kind==='iid'?{act:act,iid:at.key}:act==='put'||act==='cancel'?{act:act,kind:at.kind,key:at.key}:{act:act,key:at.key};
    if(busy[id])return;
    busy[id]=1;
    Object.keys(more||{}).forEach(function(k){o[k]=more[k];});
    send(o).then(function(r){
      delete busy[id];
      if(r.ok)scr.land(at,act,r);
      else scr.fail(at,act,r,function(){run(at,act,more);});
    });
  }
  /* ⋯ 가 열릴 때 — 저장 전이면 담기 항목을 끄고 까닭을 세운다. 돌아왔으면 원래 글로. 저장해도 못 담는 칸(`data-lock`)은 그 까닭 그대로다 */
  function gate(d){
    var b=q(d,'.fac-mi [data-fa=put]'),sub=b&&b.closest('.fac-mi').querySelector('.mi-sub'),on;
    if(!sub||b.hasAttribute('data-lock'))return;
    on=scr.unsaved(b.closest('.fac-mi'));
    if(on===!!sub.was)return;
    if(on){
      sub.was={text:sub.textContent,off:b.hasAttribute('aria-disabled')};
      b.setAttribute('aria-disabled','true');sub.textContent=LATER;
    }else{
      if(!sub.was.off)b.removeAttribute('aria-disabled');
      sub.textContent=sub.was.text;sub.was=null;
    }
    if(window._rowmenu&&window._rowmenu.place)window._rowmenu.place(d);
  }

  /* ── 설정 화면 ── */
  function settings(root){
    var R=window.wdSetRow,prevs={},kept={};              /* 칸마다 — 되돌릴 앞 내 값, 바로 걸리는 칸이 몇 번째로 남았나 */
    if(!R||!R.swap)return null;
    function card(){return document.getElementById(CARD);}
    function unsent(){return !!(window.wdSetBar&&window.wdSetBar.n&&window.wdSetBar.n());}
    function live(row){var c=row&&R.ctlOf(row);return !!c&&c.hasAttribute('data-view-key');}
    /* 저장 전인 칸의 공장값 줄에는 단추가 안 선다 — 무엇을 두고 하는 일인지 헷갈린다 */
    function tidy(row){var bs=all(row,'.set-fac .tm-x'),on=!!bs.length&&R.dirty(row);bs.forEach(function(b){b.hidden=on;});}
    function sweep(){all(root,'.set-row[data-at]').forEach(tidy);}
    /* 고친 채 기다리던 값은 새 줄에 옮긴다. 바로 걸리는 칸은 고른 것이 곧 저장된 것이라 새 줄의 값이 맞다 */
    function swap(key,html){return R.swap(key,html,!live(R.rowOf(key)));}
    function heads(n){
      var diff=all(root,'.set-row[data-at][data-fd]').length,m=q(root,'[data-fkey=c] .fmi-n'),b=q(card(),'[data-fa=diff]'),tb=q(root,'[data-toc='+CARD+'] .set-tb'),
          f=document.querySelector('[data-fab-pact=fac] .fabn');
      if(m)m.textContent=String(diff).replace(/\B(?=(\d{3})+(?!\d))/g,',');
      if(b)b.textContent='공장값과 다른 칸 '+diff+'개 보기';
      if(n===null||n===undefined)return;
      if(tb){tb.textContent=n;tb.hidden=!n;}
      if(f)f.textContent=plate(n);
    }
    /* 카드를 답의 것으로 바꾼다. 초점이 카드 안이었으면 누른 행의 자리(`i`)나 바닥 단추로 옮긴다 */
    function repaint(r,i){
      var old=card(),now=r.card&&old?make(r.card):null,had,bs;
      if(now){
        had=old.contains(document.activeElement);
        steady(old.contains(document.activeElement)?null:(document.activeElement||old).closest('.set-row'),function(){old.replaceWith(now);});
        bs=all(now,'tr [data-fa=cancel]');
        if(had)focusTo((i>=0&&bs[Math.min(i,bs.length-1)])||q(now,'.fc-foot button:not([disabled])')||q(now,'button'));
      }
      heads(r.n);
    }
    function landed(row,menu){
      if(!row)return;
      return (menu&&focusTo(q(row,'.set-tm summary')))||focusTo(q(row,'.set-fac .tm-x:not([hidden])'))||focusTo(q(row,'.set-tm summary'))||focusTo(R.ctlOf(row));
    }
    function land(at,act,r){
      var row=at.kind==='spec'?R.rowOf(at.key):null,mine,menu;
      if(act==='follow'&&r.prev)prevs[at.key]=r.prev.value;
      if(act==='unfollow')delete prevs[at.key];
      /* 데스크톱 창 꼴은 화면을 새로 열어야 걸린다. 이 기기에 못 남긴 칸이 있으면 줄만 바꾸고 다음에 여는 화면부터 선다 */
      if(act==='follow'&&r.prev&&at.key==='desk.window'&&!unsent()){location.href=landUrl(location.pathname,location.search,at.key);return;}
      if(row&&r.row){
        mine=!at.card&&ours(row);menu=!!q(row,'.set-tm')&&q(row,'.set-tm').contains(document.activeElement);
        row=swap(at.key,r.row);tidy(row);
        if(mine)landed(row,menu);
      }
      repaint(r,at.i);
    }
    function words(act,r,retry){
      return '<span class="fac-t" role="alert"><span class="msr" aria-hidden="true">report_problem</span><span>'+(act==='put'?'담지 못했다':'저장하지 못했다')+'</span></span>'
        +(retry?'<button type="button" class="tm-x" data-fa="retry">다시 하기</button>':'')+(r.msg?'<p class="fac-m">'+esc(r.msg)+'</p>':'');
    }
    /* 줄이나 카드가 다시 그려져 왔으면(409) 그것부터 끼운다. 그때는 그새 달라진 것이라 다시 하기를 안 세운다 — 같은 까닭으로 또 진다 */
    function fail(at,act,r,redo){
      var row=at.kind==='spec'?R.rowOf(at.key):null,here=at.card?card():row,mine=ours(here),box,old,n,b;
      if(r.row||r.card)land(at,'',r);
      here=at.card?card():at.kind==='spec'?R.rowOf(at.key):null;
      if(!here)return;
      n=document.createElement('div');
      n.innerHTML=words(act,r,!r.row&&!r.card);
      if(at.card){
        n.className='fc-bad bad';box=q(here,'.fc-bad');
        if(box)box.replaceWith(n);else q(here,'.fc-foot').before(n);
      }else{
        n.className='meta set-fac bad';old=q(here,'.set-fac');
        if(!old)q(here,'.set-h').appendChild(n);
        else if(r.row){old.before(n);n.before(old);}
        else old.replaceWith(n);
        tidy(here);
      }
      b=q(n,'[data-fa=retry]');
      if(b)b.redo=redo;
      if(mine&&b)focusTo(b);
    }
    /* 줄만 다시 그린다 — 방금 따른 줄의 「되돌리기」는 화면을 새로 열 때까지 남는다 */
    function see(key){
      send({act:'see',key:key}).then(function(r){
        var row=R.rowOf(key);
        if(r.ok&&r.row&&row&&!busy['spec '+key]&&!q(row,'[data-fa=unfollow]'))tidy(swap(key,r.row));
      });
    }
    /* 고르면 바로 걸리는 칸이 남았다 — 공장값 줄, 이름 줄의 ⋯, 표지만 옮긴다. 칸은 두어 고르던 것과 초점을 지킨다 */
    function stayed(key,html){
      var row=R.rowOf(key),now=make(html),pair,had,open;
      if(!R.ctlOf(now)){swap(key,html);return;}                      /* 그새 팀이 잠갔다 */
      if(now.hasAttribute('data-fd'))row.setAttribute('data-fd','');else row.removeAttribute('data-fd');
      pair=[q(row,'.set-lb')||q(row,'.flabel'),q(now,'.set-lb')||q(now,'.flabel')];
      had=pair[0].contains(document.activeElement);open=!!q(pair[0],'.set-tm[open]');
      pair[0].replaceWith(pair[1]);
      if(open&&q(pair[1],'.set-tm'))q(pair[1],'.set-tm').setAttribute('open','');
      if(had)focusTo(q(pair[1],'.set-tm summary')||R.ctlOf(row));
      all(row,'.set-fac').forEach(function(x){had=x.contains(document.activeElement);x.remove();if(had)focusTo(R.ctlOf(row));});
      all(now,'.set-fac').forEach(function(x){q(row,'.set-h').appendChild(x);});
    }
    root.addEventListener('wd:kept',function(e){
      var row=e.target.closest('.set-row'),key=row&&row.getAttribute('data-at'),n;
      if(!key||R.taking)return;                                      /* `taking` 이면 줄을 갈면서 건 값이다 */
      all(row,'[data-own]').forEach(function(b){b.removeAttribute('data-own');});   /* 줄이 갈릴 때까지는 옛 값이다 — 실으면 서버가 남의 새 값으로 본다 */
      n=kept[key]=(kept[key]||0)+1;
      send({act:'see',key:key}).then(function(r){
        if(!r.ok||!r.row||kept[key]!==n||busy['spec '+key]||!R.rowOf(key))return;
        stayed(key,r.row);repaint(r,-1);
      });
    });
    ['input','change'].forEach(function(t){root.addEventListener(t,function(e){
      var row=e.target.closest&&e.target.closest('.set-row[data-at]');
      if(row)tidy(row);
    });});
    root.addEventListener('reset',function(){setTimeout(sweep,0);});  /* 저장 줄의 「바꾼 것 되돌리기」 — 값은 이 사건 뒤에 돌아온다 */
    root.addEventListener('wd:row',function(){sweep();heads(null);}); /* 칸 줄이 갈렸다(web/setrow.js) */
    window.addEventListener('pageshow',sweep);                        /* 뒤로 가기로 돌아오면 브라우저가 값을 되살린 뒤다 */
    /* 새 이슈 창이 담은 것으로 이슈를 만들었다 — 카드에서 빠진 칸이 올린 칸이다 */
    document.addEventListener('wd:issue-made',function(e){
      function keys(){return all(card(),'tr[data-kind=spec] [data-fa=cancel]').map(function(b){return b.closest('tr').getAttribute('data-k');});}
      if(!e.detail||!e.detail.factory)return;
      send({act:'card'}).then(function(r){
        var was=keys(),now;
        if(!r.ok)return;
        repaint(r,-1);now=keys();
        /* 담기 단추가 꺼지며 초점이 바탕으로 떨어진 채 창이 닫힌다 — 누르러 왔던 카드로 돌려준다 */
        if(document.activeElement===document.body&&document.hasFocus&&document.hasFocus())focusTo(q(card(),'.fc-foot button:not([disabled])'));
        was.forEach(function(k){if(now.indexOf(k)<0)see(k);});
      });
    });
    root.addEventListener('click',function(e){
      var a=e.target.closest&&e.target.closest('[data-pact=fac]')?q(root,'[data-toc='+CARD+']'):null,F=window.wdSetFind;
      if(!a)return;
      if(card()&&card().hasAttribute('data-wd-fout')&&F){F.apply('',true);F.apply('',false);}     /* 거르는 말에 가려져 있었다 — 풀고 간다 */
      a.click();
    });
    return {
      unsaved:function(sec){var row=sec.closest('.set-row');return !!row&&R.dirty(row);},
      land:land,fail:fail,
      acts:{
        follow:function(at,b){run(at,'follow',b.hasAttribute('data-own')?{value:b.getAttribute('data-own')}:null);},
        unfollow:function(at){run(at,'unfollow',{value:prevs[at.key]});},
        forget:function(at){run(at,'forget');},
        diff:function(){if(window.wdSetFind)window.wdSetFind.apply('',true);},
        file:function(at,b){if(window.wdSecWin&&window.wdSecWin.newIssue)window.wdSecWin.newIssue({q:'factory=1',origin:b});}
      }
    };
  }

  /* ── 내 메뉴 고치기 화면 — 답의 구획(`cell.mi`)과 이름 곁 글(`cell.fb`)만 옮기고 행은 두어, 고치던 이름과 차례가 남는다 ── */
  function mymenu(){
    var M=window.wdMyMenu;
    if(!M)return null;
    function put(at,r,bad,text){
      var s=M.seat(at.kind,at.key),old=q(s,'.fac-mi'),now,had,d;
      if(!s)return;
      if(r.cell){
        now=old&&r.cell.mi?make(r.cell.mi):null;
        if(now){had=old.contains(document.activeElement);old.replaceWith(now);}
        if(r.cell.fb)s.setAttribute('data-fb',r.cell.fb);else s.removeAttribute('data-fb');
      }
      if(bad)s.setAttribute('data-fbad',bad);else s.removeAttribute('data-fbad');
      M.redraw(text||(r.cell&&r.cell.fb)||'담기를 취소했다');
      d=now&&now.closest('details');
      if(!d||!d.open)return;                                         /* 답을 기다리는 사이 ⋯ 를 다시 열었으면 새 구획도 재고 자리를 맞춘다 */
      gate(d);
      if(window._rowmenu&&window._rowmenu.place)window._rowmenu.place(d);
      if(had)focusTo(now.hidden?q(d,'summary'):q(now,'button'));
    }
    return {
      unsaved:function(sec){return M.now(sec.closest('.mm-row,.mm-ghead'))!==sec.getAttribute('data-cur');},
      land:function(at,act,r){put(at,r,'','');},
      /* 다시 하기는 같은 메뉴다 — 단추를 따로 안 세운다 */
      fail:function(at,act,r){var t=act==='put'?'담지 못했다':'저장하지 못했다';put(at,r,t,t+(r.msg?' — '+r.msg:''));},
      /* 이 창에 보인 저장된 이름 — 다른 창이 그새 바꿨으면 서버가 담지 않는다 */
      seen:function(b){return {seen:b.closest('.fac-mi').getAttribute('data-cur')};},
      acts:{}
    };
  }

  /* 뿌리 → 그 화면의 한 벌. 문서에는 하나만 선다 */
  var SCREENS=[['[data-set-root]',settings],['section.mm',mymenu]],root=null;
  SCREENS.forEach(function(s){if(!scr&&(root=document.querySelector(s[0])))scr=s[1](root);});
  if(!scr)return;

  root.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-fa]'):null,act=b&&b.getAttribute('data-fa'),d=b&&b.closest('details.rowmenu'),at;
    if(!b||b.disabled)return;
    if(b.getAttribute('aria-disabled')==='true'){e.preventDefault();return;}      /* 못 담는 까닭이 바로 밑에 있다 — 메뉴는 열린 채다 */
    if(d){d.removeAttribute('open');focusTo(q(d,'summary'));}
    if(act==='retry'){if(b.redo)b.redo();return;}
    at=spot(b);
    if(act==='put'||act==='cancel')run(at,act,act==='put'&&scr.seen?scr.seen(b):null);
    else if(scr.acts[act])scr.acts[act](at,b);
  });
  document.addEventListener('toggle',function(e){
    var d=e.target;
    if(d.open&&d.matches&&d.matches('details.rowmenu')&&root.contains(d))gate(d);
  },true);
})();
