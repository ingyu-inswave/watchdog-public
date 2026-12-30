/* 다른 화면의 「고객 고치기」와 「고르기」(이슈 #20796) — 판의 몸통은 `web/cupan.js` 이고, 여기는 이슈와 회의록의 머리 줄, 목록 `/projects` 의 사이트 줄과
   「고객 더하기」다. `customer_doors.assets` 가 고르는 단추가 선 화면에만 싣는다.
   - 머리 줄은 `[data-cu-head]`(`data-kind`,`data-key`)이고 고객이 없으면 `hidden` 이거나 「고객 정하기」를 든다. 고르면 그 자리에 「고객 마루운수」와 「되돌리기」가 선다.
     모습은 `was` 에 적은 것에서 늘 새로 그린다 — 꼬리 줄이 따로 갈려도(`data-rk-part="tail"`) 되돌리기가 그 자리에 다시 선다.
   - 고르는 단추의 글(정하기·고치기)과 폰 「이 화면」 칸은 머리 줄을 따른다.
   - 답이 안 온 보내기는 적혔는지 모른다 — 고르는 판을 다시 받아 지금 고객을 보고 맞춘다. */
(function(){
  'use strict';
  var W=window,D=document,HEAD='[data-cu-head]',box=D.querySelector('[data-cu-doors]'),was={},nth={},asking={},lost=null,P,
      tick=!!one('meta[name=wd-refresh],[data-slot-refresh]');      /* 스스로 새로 읽는 중인 화면(정리 중인 회의록) — 되돌리기가 그것을 막지 않는다 */
  if(!box||W._cupick)return;W._cupick=1;
  function one(s,r){return (r||D).querySelector(s);}
  function all(s,r){return [].slice.call((r||D).querySelectorAll(s));}
  function key(x){return x.getAttribute('data-kind')+':'+x.getAttribute('data-key');}
  function mine(sel,k){return all(sel).filter(function(x){return key(x)===k;});}
  function head(k){return mine(HEAD,k)[0];}
  function seen(x){return x&&x.checkVisibility?x.checkVisibility():!!(x&&x.offsetParent);}

  P=wdCuPan({row:function(b){return b.closest('[data-cu-site],[data-cu-add]')||head(key(b));},
    host:function(b){return b.closest('.id-more,.mt-cu,.mt-tool,[data-cu-site],[data-cu-add]');},
    keys:'[data-cu-pick],[data-cu-undo],[data-cu-new-name]',
    base:function(){return box.getAttribute('data-cu-doors');},
    token:function(){return box.getAttribute('data-token');},
    press:pick,save:save,hunt:function(){return Promise.reject();},
    gone:function(p){
      p.el.removeAttribute('data-fresh-hold');      /* 닫힌 시트는 속을 그대로 둔다 */
      if(lost!==null){var k=lost;lost=null;reread(k,'');}      /* 판 안에서 끊겼다 — 닫으면 맞춘다 */
    },
    free:function(){},sent:function(){lost=null;},lost:function(){lost=P.at;},
    hush:function(){Object.keys(was).forEach(function(k){if(was[k].why){was[k].why='';draw(k);}});},
    fail:function(w,e,said){var k=P.at,due=lost!==null,p;lost=null;if(e.lost)reread(k,said);else if(k){tell(k,said+e.message);if(due)again(k,'',said+e.message);}else{p=P.bad(e.message);p.classList.add('cu-why');w.append(p);}}});
  function reread(k,said){if(k)again(k,said);else location.reload();}

  /* ── 그리기 ── `was[열쇠]` 는 `{held,undo,said,why}` 이고 `held` 가 null 이면 서버가 그린 그대로다 */
  function el(tag,cls,text){var x=D.createElement(tag);if(cls)x.className=cls;if(text)x.textContent=text;return x;}
  function tell(k,text){(was[k]=was[k]||{held:null}).why=text;draw(k);}
  function draw(k){
    var h=head(k),s=was[k],b,on;
    if(!h||!s)return;
    all('[data-cu-more]',h).forEach(function(x){x.remove();});
    if(s.held){
      on=one('[data-cu-pick]',h);h.textContent='';
      if(s.held.length)h.append('고객 ');
      s.held.forEach(function(c,i){var a=el('a','',c.name);a.href=box.getAttribute('data-cu-doors')+c.id;if(i)h.append(', ');h.append(a);});
      if(!s.held.length&&s.undo)h.append(s.said);
      else if(!s.held.length&&h.hasAttribute('data-cu-ask'))h.append(on||one('[data-cu-doors] [data-cu-blank]').content.firstElementChild.cloneNode(true));
    }
    if(s.undo){b=el('button','cu-undo','되돌리기');b.type='button';b.setAttribute('data-cu-undo',k);b.setAttribute('data-cu-more','');if(!tick)b.setAttribute('data-fresh-hold','');h.append(b);}      /* 저절로 새로 읽으면 사라진다 */
    if(s.why){b=P.bad(s.why);b.classList.add('cu-why');b.setAttribute('data-cu-more','');h.append(b);}
    follow();
  }
  /* 머리 줄을 따르는 것들. 바뀐 것만 만진다 — `idacts.js` 와 아래의 지켜보기가 다시 돌지 않게 */
  function follow(){
    all(HEAD).forEach(function(h){
      var k=key(h),site=h.closest('[data-cu-site]'),known=!!one('a',h),text=known?'고객 고치기':'고객 정하기',cell;
      set(h,'hidden',!h.textContent.trim());
      if(site){set(one('[data-cu-pick]',site),'hidden',known);set(one('[data-cu-was]',site),'hidden',known);return;}
      mine('[data-cu-pick]',k).forEach(function(b){
        var t=one('span:last-child',b),act=b.getAttribute('data-cu-act');
        if(t.textContent!==text)t.textContent=text;
        if(!act)return;
        if(b.closest('.mt-tool'))set(b.closest('.mt-tool'),'hidden',!known);
        if(known&&b.getAttribute('data-pact')!==act)b.setAttribute('data-pact',act);
        if(!known&&b.hasAttribute('data-pact'))b.removeAttribute('data-pact');
        cell=one('.fabact[data-fab-pact="'+act+'"]');
        if(cell&&h.getAttribute('data-kind')!=='issue')set(cell,'hidden',!known);      /* 이슈 상세의 칸은 `idacts.js` 가 앉힌다 */
      });
    });
    var n=one('[data-cu-left]');
    if(n){var left=String(all('[data-cu-site] '+HEAD).filter(function(h){return !one('a',h);}).length);if(n.textContent!==left)n.textContent=left;}
  }
  function set(x,name,on){if(x&&x.hasAttribute(name)!==on)x.toggleAttribute(name,on);}

  /* ── 고르기 ── */
  function open(b){
    var k=key(b);
    if(P.pan&&P.pan.btn===b){P.shut(true);return;}
    if(P.busy&&P.at===k||b.hasAttribute('aria-busy'))return;      /* 다른 줄의 답을 기다리는 동안은 열리고, 누르면 판이 그렇다고 말한다 */
    if(was[k]&&was[k].why){was[k].why='';draw(k);}
    b.setAttribute('aria-busy','true');
    aside(b).then(function(){return P.piece('pick?kind='+b.getAttribute('data-kind')+'&key='+encodeURIComponent(b.getAttribute('data-key')));}).then(function(p){
      b.removeAttribute('aria-busy');
      b=b.isConnected?b:mine('[data-cu-pick]',k).filter(seen)[0];      /* 받는 사이 머리가 갈렸다 */
      p.setAttribute('data-fresh-hold','');
      if(b&&!P.pan)P.show(b,p);
    },function(){b.removeAttribute('aria-busy');tell(k,'못 열었다. 관제소가 답하지 않았다');closeMore(b);});
  }
  /* 폰의 더 보기는 산 노드를 시트에 담는다(web/idhead.js) — 그 시트에 판을 그리면 담긴 것이 사라진다. 내려가 제자리로 돌아간 뒤에 연다 */
  function aside(b){
    var end=Date.now()+1500;
    if(!b.closest('.sheet'))return Promise.resolve();
    esqSheet.close();
    return new Promise(function(ok){(function look(){if(b.closest('.sheet')&&Date.now()<end)setTimeout(look,30);else setTimeout(ok,30);})();});
  }
  function closeMore(b){var m=b.closest('details.id-more');if(m)m.open=false;else if(b.closest('.sheet')&&W.esqSheet)esqSheet.close();}
  function pick(b){
    var p=P.pan,k,given;
    if(!b.hasAttribute('data-cu-fix'))return;
    k=b.getAttribute('data-cu-fix')+':'+b.getAttribute('data-key');
    given={kind:b.getAttribute('data-cu-fix'),key:b.getAttribute('data-key'),to:b.getAttribute('data-to')};
    send(b,p,k,function(){return P.send(b.getAttribute('data-of')+'/fix',given).then(function(j){
      var sit=P.here(p,p.row);
      if(P.pan===p)P.shut();
      closeMore(p.btn);
      if(j.undo){was[k]={held:j.held||null,undo:j.undo,of:b.getAttribute('data-of'),said:b.getAttribute('data-said')};draw(k);}
      return settle(k,j,sit);
    });},'');
  }
  function undo(b){
    var k=b.getAttribute('data-cu-undo'),s=was[k],i=k.indexOf(':');
    send(b,null,k,function(){return P.send(s.of+'/fix',{kind:k.slice(0,i),key:k.slice(i+1),to:'',undo:s.undo}).then(function(j){
      var sit=P.here(null,head(k));
      was[k]={held:j.held||null};draw(k);
      return settle(k,j,sit);
    });},'되돌리지 못했다. ');
  }
  /* 적혔다. 앞서 떠난 다시 읽기의 답은 버린다. 답에 지금 고객이 없으면(`held` 를 못 읽었다) 따로 묻는다 */
  function settle(k,j,sit){
    nth[k]=(nth[k]||0)+1;
    return (j.held||!j.undo&&!was[k]?Promise.resolve():again(k,'','')).then(function(){if(sit)rest(k);});
  }
  function send(b,p,k,f,said){if(!P.busy){P.at=k;if(asking[k])lost=k;nth[k]=(nth[k]||0)+1;}P.once(b,p,head(k),f,said);}
  /* 초점 — 되돌리기, 없으면 고르는 단추나 고객 이름. 폰의 시트가 닫히며 옮기는 초점보다 뒤에 선다 */
  function rest(k){
    setTimeout(function(){
      var h=head(k),x=h&&(one('[data-cu-undo]',h)||mine('[data-cu-pick]',k).filter(seen)[0]||one('a',h)||one('#imore>summary'));
      if(!x||P.pan)return;
      x.focus({preventScroll:true});x.scrollIntoView({block:'nearest'});
    },0);
  }
  /* 답이 끊겼다 — 지금 누구의 것인지 다시 물어 그 모습으로 선다. 되돌리기는 그대로일 때만 남는다. `why` 는 새 모습 곁에 설 말이고, 빈
     글이면 적힌 것은 안다. 묻는 사이 같은 자리에서 또 보냈으면 이 답은 옛것이라 버리고(`nth`), 그 보내기가 지면 다시 묻는다(`asking`) */
  function again(k,said,why){
    var i=k.indexOf(':'),s=was[k]||{},n=nth[k]=(nth[k]||0)+1;
    asking[k]=n;
    return P.piece('pick?kind='+k.slice(0,i)+'&key='+encodeURIComponent(k.slice(i+1))).then(function(p){
      if(nth[k]!==n)return;
      var held=all('[data-cu-fix][aria-pressed=true]',p).map(function(x){return {id:x.getAttribute('data-to'),name:x.lastElementChild.firstChild.textContent};}),
          same=why===''||s.held&&s.held.map(function(c){return String(c.id);}).join()===held.map(function(c){return c.id;}).join();
      was[k]={held:held,undo:same?s.undo:'',of:s.of,said:s.said,why:why===undefined?'관제소가 답하지 않았다. 다시 읽은 지금 모습이다':why};draw(k);
    },function(){if(nth[k]===n)tell(k,why===''?'적었는데 지금 고객을 못 읽었다. 화면을 새로 고치면 보인다':why||said+'관제소가 답하지 않았다. 적혔는지 모른다');})
      .finally(function(){if(asking[k]===n)delete asking[k];});
  }

  /* ── 고객 더하기 ── */
  function add(b){
    if(P.pan&&P.pan.btn===b){P.shut(true);return;}
    all('.cu-why',b.closest('[data-cu-add]')).forEach(function(x){x.remove();});
    P.show(b,one('template',b.closest('[data-cu-add]')).content.firstElementChild.cloneNode(true));
  }
  function save(f){
    var p=P.pan;P.at='';
    P.once(f,p,p.row,function(){return P.send('save',wdNameForm.values(f)).then(function(){if(W.wdKeep)wdKeep.done(f);location.reload();return new Promise(function(){});});},'');      /* 새 화면이 설 때까지 바쁨이다 — 또 누르면 둘이 된다 */
  }

  D.addEventListener('click',function(e){
    var t=e.target.closest&&e.target.closest('[data-cu-pick],[data-cu-undo],[data-cu-new-name]');
    if(!t)return;
    if(t.hasAttribute('data-cu-pick'))open(t);else if(t.hasAttribute('data-cu-undo'))undo(t);else add(t);
  });
  /* 꼬리 줄이 갈렸다 — 바꾼 것이 있으면 그 위에 다시 얹고, 없으면 단추의 글만 맞춘다. 서버가 새로 그린 줄은 이미 그 고객이라 이름은 그대로 둔다 */
  var root=one('.id-head');
  if(root)new MutationObserver(function(ms){
    if(!ms.some(function(m){return [].some.call(m.addedNodes,function(n){return n.nodeType===1&&n.matches('[data-rk-part=tail]');});}))return;
    all(HEAD,root).forEach(function(h){
      var s=was[key(h)];
      if(s&&s.held)s.held=all('a',h).map(function(a){return {id:a.getAttribute('href').match(/\d+$/)[0],name:a.textContent};});
      if(s)draw(key(h));
    });
    follow();
  }).observe(root,{childList:true});
  follow();
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',follow);      /* 「이 화면」 칸은 본문 뒤에 선다 */
})();
