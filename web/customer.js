/* 고객 하나의 화면(이슈 #20796, `customer_page.py`) — 글은 모두 서버가 그린다. 여기서는 펴기, 거르기, 더 보기, 판 열기, 보내기, 조각 갈기를 한다.
   - 몸 `#cu` 의 `data-mail` 이 메일의 형편이고(wait 받는 중, lost 관제소가 답하지 않았다, still 그 밖) 형편마다의 글은 CSS 가 고른다. `wait` 로 온 몸이면
     `/mail` 을 한 번 부른다. 「다시 받기」(`data-cu-mailgo`)도 같은 길이고, 「다시 읽기」(`data-cu-again`)는 바깥 망에 안 가는 `/body` 다.
   - 몸을 갈아도 고른 종류, 편 자리, 펴 둔 덩이가 남고 읽던 줄은 제자리에 선다. 줄은 `data-cu-id` 로 찾는데, 같은 열쇠가 목록마다 한 번씩 들어 있어
     제가 있던 목록 안에서만 찾는다. 묶음은 열쇠가 바뀌거나 둘로 갈릴 수 있어 그 속의 줄로 찾는다.
   - 메일을 받는 사이 몸이 갈렸으면 그 답은 옛것이라 버리고 `/body` 를 다시 받는다.
   - 판이 서 있거나 보내는 중이면 갈지 않고 끝난 뒤에 간다. 바꾼 줄은 되돌리기 줄이 되어 몸이 갈려도 제자리에 남는다.
   - 보내기는 누른 판과 줄을 끝까지 제 것으로 든다(`once`). 답이 왔을 때 그 판이 없으면 까닭은 줄 아래에 서고, 손이 다른 데 가 있으면 초점을 옮기지 않는다.
   - 답이 안 온 보내기는 적혔는지 모른다 — 그대로라고 말하지 않고 몸을 다시 읽어 맞춘다.
   - 펴 둔 것은 이 탭에만 적고(`sessionStorage`) 새로 읽기와 뒤로 가기에서만 되살린다. */
(function(){
  'use strict';
  var W=window,D=document,root=cu(),KEY,P;
  if(!root||!root.hasAttribute('data-cu-url'))return;
  KEY='wd:cu:'+root.getAttribute('data-cu-url');
  var swaps=0,flying=false,leaving=false,down=false,later=[],undos={},title0=root.getAttribute('data-name')||'';
  function cu(){return D.getElementById('cu');}
  function one(s,r){return (r||cu()).querySelector(s);}
  function all(s,r){return [].slice.call((r||cu()).querySelectorAll(s));}
  function by(name,v,r){return all('['+name+']',r).filter(function(x){return x.getAttribute(name)===v;})[0];}
  function key(x){return x.getAttribute('data-cu-id');}
  function id(){return cu().getAttribute('data-cu-url').match(/\d+$/)[0];}
  P=wdCuPan({row:row,hush:hush,free:settle,keys:'#cu a,#cu button',save:save,
    base:function(){return cu().getAttribute('data-cu-url').replace(/\d+$/,'');},
    token:function(){return cu().getAttribute('data-token');},
    press:function(t){(t.hasAttribute('data-cu-do')?act:t.hasAttribute('data-cu-fix')?pick:drop)(t);},
    hunt:function(q){return piece('/notes?q='+encodeURIComponent(q));},
    gone:function(p){if(p.dirty)calm(body);settle();},
    sent:function(){swaps++;},      /* 이것이 적히기 전에 그린 몸은 옛것이다 */
    lost:function(){swaps++;calm(body);},
    fail:function(w,e,said){
      var x=say(w,e.lost?e.message+'. 적혔는지 새로 읽는다':said+e.message);
      if(e.lost){x.setAttribute('data-cu-lost','');if(undos[key(w)])undos[key(w)].lost=true;}
    }});
  var head=P.head,ask=P.ask,show=P.show,step=P.step,shut=P.shut,send=P.send,once=P.once,here=P.here,no=P.no,bad=P.bad;
  function piece(tail){return P.piece(tail[0]==='/'?id()+tail:tail);}      /* `/` 로 시작하면 이 고객의 것이다 */

  /* ── 펴기, 더 보기, 거르기 ── */
  function box(b){return D.getElementById(b.getAttribute('aria-controls'));}
  function isOpen(b){return b.getAttribute('aria-expanded')==='true';}
  function fold(b,on){
    var said=b.hasAttribute('data-less')&&one('span',b);
    if(isOpen(b)===on)return;
    b.setAttribute('aria-expanded',String(on));box(b).hidden=!on;
    if(!said)return;
    if(on){b.setAttribute('data-more',said.textContent);said.textContent=b.getAttribute('data-less');}
    else said.textContent=b.getAttribute('data-more');
  }
  function chunks(pane){return all('[data-cu-chunk]',pane);}
  function shown(pane){return chunks(pane).filter(function(c){return !c.hidden;}).length;}
  function more(pane,n){
    chunks(pane).slice(0,n).forEach(function(c,i,cut){
      var b=one('[data-cu-more]',c);
      c.hidden=false;
      if(b&&i<cut.length-1)b.remove();
    });
  }
  function kind(k){
    var b=by('data-cu-kind',k);
    if(!b)return;
    all('[data-cu-kind]').forEach(function(x){x.setAttribute('aria-pressed',String(x===b));});
    all('[data-cu-pane]').forEach(function(p){p.hidden=p.getAttribute('data-cu-pane')!==k;});
    b.parentNode.scrollLeft+=Math.min(0,b.offsetLeft-b.parentNode.offsetLeft-b.parentNode.scrollLeft)
      ||Math.max(0,b.offsetLeft+b.offsetWidth-b.parentNode.offsetLeft-b.parentNode.scrollLeft-b.parentNode.clientWidth);
  }

  /* ── 펴 둔 것 ── */
  function inside(b){return all('[data-cu-id]',box(b)).map(key);}
  function now(){
    var on=one('[data-cu-kind][aria-pressed=true]'),s={kind:on?on.getAttribute('data-cu-kind'):'',panes:{},folds:[],runs:[]};
    all('[data-cu-pane]').forEach(function(p){s.panes[p.getAttribute('data-cu-pane')]=shown(p);});
    all('[data-cu-fold]').filter(isOpen).forEach(function(b){
      if(b.hasAttribute('data-cu-run'))s.runs=s.runs.concat(inside(b));else s.folds.push(b.getAttribute('aria-controls'));
    });
    return s;
  }
  function back(s){
    all('[data-cu-pane]').forEach(function(p){more(p,s.panes[p.getAttribute('data-cu-pane')]||1);});
    all('[data-cu-fold]').forEach(function(b){
      fold(b,b.hasAttribute('data-cu-run')?inside(b).some(function(k){return s.runs.indexOf(k)>=0;}):s.folds.indexOf(b.getAttribute('aria-controls'))>=0);
    });
    kind(s.kind);      /* 자리를 재므로 맨 뒤 — 먼저 재면 화살표가 갈 때마다 다시 돈다 */
  }
  function keep(){try{sessionStorage.setItem(KEY,JSON.stringify(now()));}catch(e){}}

  /* ── 읽던 줄 ── */
  function place(x){var p=x.closest('[data-cu-pane]');return p?p.getAttribute('data-cu-pane'):'';}
  function find(k,where){return all('[data-cu-id]').filter(function(x){return key(x)===k&&place(x)===where;})[0];}
  /* 눈앞의 줄들 `[열쇠, 목록, 위 끝]`, 다 보이는 것부터. 맨 위에 서 있으면 빈 목록 — 새로 온 것이 보이는 편이 낫다 */
  function reading(){
    var top=head(),rows;
    if(W.scrollY<=0)return [];
    rows=all('[data-cu-id]').map(function(x){return [key(x),place(x),x.getBoundingClientRect()];}).filter(function(r){
      return r[2].height&&r[2].bottom>top&&r[2].top<W.innerHeight;
    });
    return rows.filter(function(r){return r[2].top>=top;}).concat(rows).map(function(r){return [r[0],r[1],r[2].top];});
  }
  function reveal(x){
    var c=x.closest('[data-cu-chunk]'),i=x.closest('.cu-in');
    if(c)more(c.parentNode,Math.max(shown(c.parentNode),chunks(c.parentNode).indexOf(c)+1));
    if(i)all('[data-cu-fold]').forEach(function(b){if(box(b)===i)fold(b,true);});
  }
  /* `change()` 가 위의 것을 늘리거나 줄여도 읽던 줄은 제자리다. 브라우저가 스스로 맞추는 것은 그동안 쉰다(두 번 맞춰진다) */
  function still(change){
    var rows=reading(),el=D.documentElement,x=null,was;
    el.style.overflowAnchor='none';
    change();
    rows.some(function(r){x=find(r[0],r[1]);was=r[2];return x;});
    if(x){
      reveal(x);
      W.scrollBy({top:x.getBoundingClientRect().top-was,behavior:'instant'});
    }
    requestAnimationFrame(function(){requestAnimationFrame(function(){el.style.overflowAnchor='';});});
  }

  /* 초점이 있던 자리를 새 몸에서 찾는 함수. 몸 밖에 있었으면 null */
  function seat(){
    var a=D.activeElement,w,k,where;
    if(!a||!cu().contains(a))return null;
    if((k=a.getAttribute('aria-controls'))&&!a.hasAttribute('data-cu-run'))return function(){return by('aria-controls',k);};
    if((w=a.closest('[data-cu-id]'))){
      k=key(w);where=place(w);
      return function(){var x=find(k,where);return x&&one('a,button',x);};
    }
    if((k=a.getAttribute('data-cu-kind')))return function(){return by('data-cu-kind',k);};
    if(a.hasAttribute('data-cu-more'))return function(){return all('[data-cu-more]').filter(function(b){return b.offsetParent;})[0];};
    return function(){return null;};
  }
  function sit(at){
    if(!at)return;
    var x=at();
    (x&&x.offsetParent?x:cu()).focus({preventScroll:true});
  }

  /* ── 판 ── 폰은 셸의 상세 시트(`esqSheet` 가 끌어 닫기, 뒤로, Esc 를 맡는다), 그 밖은 줄 곁의 뜨는 판이다. 속은 서버가 `<template>` 으로 실었거나
     조각으로 온다. 이름 폼은 바깥을 눌러도 닫히지 않는다 */
  function tpl(name){return one('template[data-cu-tpl="'+name+'"]').content.firstElementChild.cloneNode(true);}
  function put1(el,s,text){var x=one(s,el);if(x)x.textContent=text;}
  function row(btn){return btn.closest('[data-cu-id]');}
  function titleOf(w){
    if(w.hasAttribute('data-t'))return w.getAttribute('data-t');
    var t=one('.cu-t',w)||one('.cu-row>span:not(.msr):not(.cu-dc)',w);
    return t.querySelector('.cu-meta')?t.firstChild.textContent:t.textContent;
  }
  function plate(w){
    var el=tpl(w.getAttribute('data-k')),a=one('a.cu-row',w),go=one('[data-cu-go]',el),url=w.getAttribute('data-go')||(a&&a.getAttribute('href'));
    put1(el,'[data-cu-t]',titleOf(w));put1(el,'[data-cu-m]',w.getAttribute('data-m')||'');put1(el,'[data-cu-site]',w.getAttribute('data-site')||'');
    if(!url)go.remove();else{go.href=url;if(a&&a.target){go.target=a.target;go.rel='noopener';}}
    if(w.getAttribute('data-k')==='todo'&&!w.hasAttribute('data-key'))all('[data-cu-do]',el).forEach(function(b){b.remove();});      /* 회의록에서 없어진 줄은 고를 수 없다 */
    if(!w.hasAttribute('data-last'))all('[data-cu-do=quiet]',el).forEach(function(b){b.remove();});
    return el;
  }
  function open(btn,finger){
    var name=btn.getAttribute('data-cu-open'),w=row(btn);
    if(P.pan&&P.pan.btn===btn){shut(true);return;}
    if(one('.cu-row[aria-busy=true]',w))return;      /* 이 줄에서 보낸 것의 답을 아직 못 받았다 */
    say(w,'');hush();
    if(name==='notes'||name==='sites')bring(btn,'/'+name,finger);
    else show(btn,name==='names'?tpl('names'):plate(w),finger);
  }
  function bring(btn,tail,finger){
    var w=row(btn),k=key(w),where=place(w),what=btn.getAttribute('data-cu-open');
    /* 받는 사이 몸이 갈렸으면 새 몸의 같은 단추다 */
    function again(){var x;btn.removeAttribute('aria-busy');if(!btn.isConnected){x=find(k,where);btn=x&&by('data-cu-open',what,x);}return btn;}
    if(btn.hasAttribute('aria-busy'))return;
    btn.setAttribute('aria-busy','true');
    piece(tail).then(function(el){if(again()&&!P.pan)show(btn,el,finger);},function(){
      if(!again())return;
      var p=say(row(btn),'못 열었다. 관제소가 답하지 않았다'),r=p.getBoundingClientRect();
      if(r.top<head()||r.bottom>W.innerHeight-80)p.scrollIntoView({block:'center',behavior:'instant'});      /* ＋ 에서 불렀으면 이 줄은 화면 밖이다. 아래 80px 는 폰의 ＋ 자리다 */
    });
  }
  /* ── 보내기 ── 거절은 누른 자리에 선다. 진 줄은 그대로다 */
  /* 줄 아래의 까닭 — 몸이 갈려도 남고 다음에 무엇을 누르면 걷힌다. `calmly` 는 진 것이 아니라 알리는 말이고 그 줄을 누를 때까지 선다 */
  function hush(){all('.cu-say[role=alert]').forEach(function(x){x.remove();});}
  function say(w,text,calmly){
    var old=w.nextElementSibling,p;
    if(old&&old.matches('.cu-say'))old.remove();
    if(!text)return;
    p=bad(text);p.classList.add('cu-say');p.setAttribute('data-cu-id','say:'+key(w));
    p.setAttribute('data-cu-keep','');
    if(calmly)p.setAttribute('role','status');
    w.after(p);return p;
  }

  /* ── 되돌리기 줄 ── 바꾼 줄 자체가 되돌리기이고 떠날 때까지 선다. `undos` 는 줄의 열쇠마다 `{go: 되돌리는 함수, was: 치운 줄}` */
  function gonerow(k,title,said){
    var el=tpl('gone');
    el.setAttribute('data-cu-id',k);put1(el,'.cu-t',title);put1(el,'[data-cu-m]',said);
    return el;
  }
  function turn(p,w,said,go){
    var k=key(w),t=titleOf(w),was=[],sit1=here(p,w);
    if(P.pan&&(P.pan===p||key(P.pan.row)===k))shut();      /* 답을 기다리는 사이 같은 기록에 다시 연 판도 옛것이다 */
    all('[data-cu-id]').filter(function(x){return key(x)===k;}).forEach(function(x){
      var el=gonerow(k,t,said);
      say(x,'');was.push([el,x]);x.replaceWith(el);
      if(x===w)w=el;
    });
    undos[k]={go:go,was:was};
    if(sit1)one('button',w).focus({preventScroll:true});
    calm(body);
  }
  function undo(b){
    var w=row(b),k=key(w),u=undos[k],place1=place(w);
    say(w,'');
    once(b,null,w,function(){return u.go().then(function(j){
      var sit1=here(null,w);
      delete undos[k];
      all('[data-cu-keep]').filter(function(x){return key(x)===k;}).forEach(function(el){
        var pair=u.was.filter(function(p){return p[0]===el;})[0]||u.was[0],x=pair&&pair[1];
        if(x){x=pair[0]===el?x:x.cloneNode(true);el.replaceWith(x);}
        else{x=el.previousElementSibling;el.remove();}
        if(el===w)w=x;
      });
      if(w&&j.why)say(w,j.why,true);
      w=w&&w.isConnected?w:find(k,place1);
      if(sit1)(w&&one('a,button',w)||cu()).focus({preventScroll:true});
      calm(body);
    });},'되돌리지 못했다. ');
  }
  function fix(of,k,given){return send(of+'/fix',Object.assign({kind:k,key:given.key,to:given.to},given.undo?{undo:given.undo}:{}));}
  function backfix(of,k,key1,j){return function(){return fix(of,k,{key:key1,to:'',undo:j.undo});};}
  /* 끝 글자의 소리로 고른 「으로」 — `{n}` 자리에 번호와 함께 든다 */
  function num(said,n){return said.replace('{n}',n+(/[036]$/.test(String(n))?'으로':'로'));}

  function act(b){
    var w=P.pan.row,p=P.pan,what=b.getAttribute('data-cu-do'),said=b.getAttribute('data-said'),k=w.getAttribute('data-k'),v=w.getAttribute('data-key'),me=id(),t;
    if(what==='pick'){
      once(b,p,w,function(){return piece('pick?kind='+k+'&key='+encodeURIComponent(v)).then(function(el){if(P.pan===p)step(el);},function(){throw new Error('못 열었다. 관제소가 답하지 않았다');});});
      return;
    }
    once(b,p,w,function(){
      if(what==='drop0')return fix(me,k,{key:v,to:0}).then(function(j){if(j.undo)turn(p,w,w.getAttribute('data-said')||said,backfix(me,k,v,j));else{done(p);calm(body);}});
      if(what==='quiet'){
        t={thread:v,last:w.getAttribute('data-last')};
        return send(me+'/quiet',Object.assign({on:1},t)).then(function(){turn(p,w,said,function(){return send(me+'/quiet',Object.assign({on:0},t));});});
      }
      t={mid:w.getAttribute('data-mid'),key:v};
      return send(me+'/todo',Object.assign({act:what},t)).then(function(j){
        turn(p,w,num(said,j.issue),function(){return send(me+'/todo/undo',Object.assign({rev:j.rev},t));});
      });
    });
  }
  function done(p){if(P.pan===p)shut();}

  /* 고르는 줄 — 고객, 빠진 회의록, 사이트 */
  function pick(b){
    var p=P.pan,k=b.getAttribute('data-cu-fix'),v=b.getAttribute('data-key'),of=b.getAttribute('data-of'),to=b.getAttribute('data-to'),said=b.getAttribute('data-said');
    if(k==='site'&&!p.stepped){site(b);return;}
    once(b,p,p.row,function(){return fix(of,k,{key:v,to:to}).then(function(j){
      if(p.stepped&&j.undo){turn(p,p.row,said,backfix(of,k,v,j));return;}
      var sit1=here(p,p.row);
      done(p);
      if(!j.undo){if(sit1)p.btn.focus({preventScroll:true});return;}
      var el=gonerow('link:'+v,titleOf2(b),said),at=p.row;
      undos['link:'+v]={go:backfix(of,k,v,j),was:[]};
      at.after(el);if(sit1){one('button',el).focus({preventScroll:true});el.scrollIntoView({block:'nearest'});}
      calm(body);
    });});
  }
  function titleOf2(b){return b.lastElementChild.firstChild.textContent;}
  /* 사이트는 판을 닫지 않고 켜고 끈다. 옮겨 온 것을 다시 누르면 돌려놓는다 */
  function site(b){
    var p=P.pan,v=b.getAttribute('data-key'),of=b.getAttribute('data-of'),m=p.moved[v],said=b.getAttribute('data-moved');
    once(b,p,p.row,function(){return fix(m?m.of:of,'site',m?{key:v,to:'',undo:m.undo}:{key:v,to:b.getAttribute('data-to')}).then(function(j){
      p.dirty=true;if(P.pan!==p)calm(body);
      if(m)delete p.moved[v];else if(said&&j.undo)p.moved[v]={of:of,undo:j.undo,said:said};
      return piece('/sites').then(function(el){
        if(P.pan!==p)return;
        one('.cu-lst',p.el).innerHTML=one('.cu-lst',el).innerHTML;
        Object.keys(p.moved).forEach(function(s){var x=by('data-key',s,p.el);if(x)put1(x,'.cu-meta',p.moved[s].said);});
        (by('data-key',v,p.el)||p.el).focus({preventScroll:true});
      },function(){throw new Error('적었는데 목록을 다시 못 받았다. 닫으면 새로 읽는다');});
    });});
  }
  /* 「뺀 기록」의 되돌리기 — 이것도 되돌릴 수 있다 */
  function restore(b){
    var w=row(b),k=w.getAttribute('data-k'),v=w.getAttribute('data-key'),me=id();
    once(b,null,w,function(){return fix(me,k,{key:v,to:''}).then(function(j){
      if(j.undo){turn(null,w,'이 고객으로 돌아왔다',backfix(me,k,v,j));return;}
      var sit1=here(null,w);
      w.remove();if(sit1)cu().focus({preventScroll:true});calm(body);
    });},'되돌리지 못했다. ');
  }

  /* ── 이름 ── */
  function save(f){
    var p=P.pan;
    once(f,p,p.row,function(){return send('save',wdNameForm.values(f)).then(function(){
      var sit1=here(p,p.row);
      if(W.wdKeep)wdKeep.done(f);
      done(p);if(sit1)p.btn.focus({preventScroll:true});
      calm(body);
    });});
  }
  /* 몸 밖의 이름 — 화면 머리와 문서 제목. 갈린 몸이 든 지금 이름에 맞춘다 */
  function titles(){
    var name=cu().getAttribute('data-name');
    if(!name||name===title0)return;
    if(!title0){title0=name;return;}      /* 이름을 모르고 그린 몸이었다 — 바꿀 옛 이름이 없다 */
    all('.top h1,.top .tt,h1',D).forEach(function(h){if(h.textContent.trim()===title0)h.textContent=name;});
    D.title=D.title.replace(title0,function(){return name;});title0=name;
  }
  function drop(b){
    var f=b.closest('form'),p=P.pan,to=cu().getAttribute('data-cu-url').replace(/customers\/\d+$/,'projects');
    if(!wdNameForm.sure(b))return;
    once(b,p,p.row,function(){return send(id()+'/delete',{sure:1}).then(function(){
      function go(){if(!leaving){leaving=true;location.replace(to);}}
      if(W.wdKeep)wdKeep.del(f.getAttribute('data-draft'));
      if(P.pan!==p||!p.sheet){go();return;}
      W.addEventListener('popstate',function(){setTimeout(go,0);},{once:true});setTimeout(go,1000);      /* 시트의 기록 칸부터 걷는다 — 그 칸을 갈면 밑의 이 고객이 뒤로 가는 길에 남는다 */
      shut();
    });});
  }

  /* 갈기 전의 되돌리기 줄들과 그 둘레. 새 몸에는 그 줄이 없으니 앞뒤에 있던 줄을 보고 제자리에 다시 끼운다 */
  function spot(x){
    var p=x.closest('[data-cu-pane]'),s=x.closest('[data-cu-sub]');
    return p?'[data-cu-pane="'+p.getAttribute('data-cu-pane')+'"]':s?'[data-cu-sub="'+s.getAttribute('data-cu-sub')+'"]':x.closest('#cu-basis')?'#cu-basis':'.cu-card';
  }
  function carry(){
    return all('[data-cu-keep]').map(function(x){
      var s=spot(x),l=all('[data-cu-id]',x.closest(s)),i=l.indexOf(x);
      return {el:x,s:s,fold:!!x.closest('.cu-in'),near:l.slice(0,i).reverse().map(key),far:l.slice(i+1).map(key)};
    });
  }
  /* 답을 못 받은 것(`lost`)은 새 몸이 답이다. 되돌리기를 보냈는데 그 줄이 있던 자리마다 돌아와 있으면 되돌려진 것이라 되돌리기 줄을 걷는다.
     이은 것(`link:`)은 돌아올 줄이 없어 늘 걷는다 — 아직 이어져 있으면 새 몸의 기록에 선다 */
  function came(k,kept){
    return undos[k]&&undos[k].lost&&(/^link:/.test(k)||kept.every(function(c){return key(c.el)!==k||one(c.s)&&all('[data-cu-id]',one(c.s)).some(function(x){return key(x)===k;});}));
  }
  function lay(kept){
    var back1=Object.keys(undos).filter(function(k){return came(k,kept);});
    kept=kept.filter(function(c){return back1.indexOf(key(c.el).replace(/^say:/,''))<0;});
    back1.forEach(function(k){delete undos[k];});
    Object.keys(undos).forEach(function(k){delete undos[k].lost;});
    kept.forEach(function(c){
      var home=one(c.s)||/pane/.test(c.s)&&one('[data-cu-pane]'),l,at,k=key(c.el),sub;
      if(!home){
        home=D.createElement('div');home.className='cu-sub';
        if(/sub/.test(c.s)){home.setAttribute('data-cu-sub',c.s.split('"')[1]);sub=all('[data-cu-sub]').pop();
          if(sub)sub.after(home);else one('.cu-card').appendChild(home);}
        else (D.getElementById('cu-past')||one('.cu-card')).appendChild(home);
      }
      l=all('[data-cu-id]',home);
      function get1(k1){return l.filter(function(x){return key(x)===k1;})[0];}
      /* 묶음(`.cu-in`) 밖에 있던 줄은 묶음 밖에 — 앞뒤의 줄이 접힌 묶음 속이면 되돌리기가 그 안에 숨는다 */
      function out(x){return !c.fold&&x.closest('.cu-in')||x;}
      if(c.el.matches('.cu-say[role=alert]')){
        if(!get1(k.slice(4)))return;      /* 까닭의 줄이 이제 없다 — 옆 줄의 말이 되지 않게 함께 걷는다 */
        if(c.el.hasAttribute('data-cu-lost')){c.el.removeAttribute('data-cu-lost');c.el.lastChild.textContent='관제소가 답하지 않았다. 다시 읽었으니 적혔는지 본다';}
      }
      if((at=get1(k))){at.replaceWith(c.el);return;}
      c.near.some(function(n){at=get1(n);return at;});
      if(at){at=out(at);if(at.nextElementSibling&&at.nextElementSibling.matches('.cu-in'))at=at.nextElementSibling;at.after(c.el);return;}
      c.far.some(function(n){at=get1(n);return at;});
      if(at&&(at=out(at)).matches('.cu-in'))at=at.previousElementSibling;
      if(at)at.before(c.el);else(one('[data-cu-chunk]',home)||home).appendChild(c.el);
    });
  }

  /* ── 갈기 ── */
  function put(html){
    var s=now(),at=seat(),kept=carry();
    still(function(){cu().outerHTML=html;titles();lay(kept);back(s);if(flying)cu().setAttribute('data-mail','wait');});
    swaps++;sit(at);keep();
  }
  /* 누르고 있는 손, 선 판(치던 글도 그 안이다), 보내는 중인 것이 있으면 그것이 끝난 뒤에 간다 — 손 밑의 것이 사라지지 않게. 미룬 것은 온 차례대로 모두 한다 */
  function hand(){return down||P.pan||P.busy;}
  function calm(f){if(hand()||later.length){later.push(f);settle();}else f();}
  function settle(){setTimeout(function(){while(later.length&&!hand())later.shift()();},0);}
  /* 글을 받는다. 없는 고객이면(404) 화면째 다시 연다 */
  function get(tail){
    return ask(cu().getAttribute('data-cu-url')+tail,function(r){
      if(r.status===404)location.replace(cu().getAttribute('data-cu-url'));
      if(!r.ok)throw new Error('');
      return r.text();
    }).then(function(html){
      if(html.indexOf('<div id="cu"')!==0)throw new Error('');      /* 문 앞의 다른 쪽(로그인 등)이 왔다 */
      return html;
    });
  }
  function mode(m){
    var at=seat();
    still(function(){cu().setAttribute('data-mail',m);});
    if(at&&!D.activeElement.offsetParent)cu().focus({preventScroll:true});      /* 누른 「다시 받기」는 받는 동안 없다 */
  }
  function mail(){
    if(flying)return;
    var was=swaps;
    flying=true;
    if(cu().getAttribute('data-mail')!=='wait')mode('wait');
    get('/mail').then(function(html){
      flying=false;
      calm(function(){if(was===swaps)put(html);else{swaps++;body();}});      /* 받고 있던 `/body` 도 이 메일보다 옛것일 수 있어 함께 버린다 */
    },function(){
      flying=false;
      if(!leaving)calm(function(){mode('lost');});
    });
  }
  function body(link){
    if(cu().hasAttribute('aria-busy'))return;
    var was=swaps;
    cu().setAttribute('aria-busy','true');
    get('/body').then(function(html){
      calm(function(){
        if(was===swaps){put(html);return;}
        cu().removeAttribute('aria-busy');body(link);      /* 받는 사이 몸이 갈렸다 — 먼저 그린 이 답이 새 몸을 덮지 않게 */
      });
    },function(){
      cu().removeAttribute('aria-busy');
      if(leaving)return;
      if(link&&!P.pan&&!one('[data-cu-keep]'))location.assign(link);      /* 스크립트가 없을 때와 같은 길. 되돌리기 줄이나 판이 서 있으면 그것을 버리지 않는다 */
      else calm(function(){mode('lost');});
    });
  }

  /* ── 듣기 ── */
  D.addEventListener('click',function(e){
    var t=e.target.closest&&e.target.closest('[data-cu-fold],[data-cu-kind],[data-cu-more],[data-cu-mailgo],[data-cu-again],[data-cu-open],[data-cu-undo],[data-cu-back],[data-cu-new]'),p,n,x,over;
    if(!t)return;
    if(t.hasAttribute('data-cu-open')){open(t);return;}
    if(t.hasAttribute('data-cu-undo')){undo(t);return;}
    if(t.hasAttribute('data-cu-back')){restore(t);return;}
    if(t.hasAttribute('data-cu-new')){if(W.wdSecWin&&wdSecWin.newIssue)wdSecWin.newIssue({q:cu().getAttribute('data-new-issue'),origin:t});return;}
    if(t.matches('a')){
      if(e.defaultPrevented||e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
      e.preventDefault();
      if(t.hasAttribute('data-cu-mailgo'))mail();else body(t.href);
      return;
    }
    if(t.hasAttribute('data-cu-fold')){
      fold(t,!isOpen(t));
      over=t.getBoundingClientRect().top-head();
      if(over<0)W.scrollBy({top:over,behavior:'instant'});      /* 긴 것을 접으면 단추가 화면 위로 올라간다 */
    }else if(t.hasAttribute('data-cu-kind'))kind(t.getAttribute('data-cu-kind'));
    else{
      p=t.closest('[data-cu-pane]');n=shown(p);x=D.activeElement===t;
      more(p,n+1);
      if(x&&(x=one('[data-nav-item]',chunks(p)[n])))x.focus({preventScroll:true});
    }
    keep();
  });
  /* 폰 — 기록의 줄을 길게 누르면 「더 보기」와 같은 시트다 */
  if(W.esqSwipe)esqSwipe.detail('#cu','.cu-has',{tap:'hold',lift:function(w,finger){esqFeel.buzz();open(one('[data-cu-open=row]',w),finger);return true;}});
  /* 손가락은 터치로 센다 — 굴리기 시작하면 `pointercancel` 이 오는데 손은 아직 유리 위에 있다 */
  W.addEventListener('pointerdown',function(e){if(e.pointerType!=='touch')down=true;},true);
  ['pointerup','pointercancel'].forEach(function(n){W.addEventListener(n,function(e){if(e.pointerType!=='touch'){down=false;settle();}},true);});
  W.addEventListener('touchstart',function(){down=true;},{capture:true,passive:true});
  ['touchend','touchcancel'].forEach(function(n){W.addEventListener(n,function(e){down=e.touches.length>0;settle();},{capture:true,passive:true});});
  W.addEventListener('pagehide',function(){leaving=true;});
  W.addEventListener('pageshow',function(e){
    leaving=false;
    if(e.persisted&&cu().getAttribute('data-mail')==='wait')mail();      /* 떠나며 끊긴 받기를 잇는다 */
  });

  /* ── 서자마자 ── */
  (function(){
    var u=new URL(location.href),nav=(performance.getEntriesByType('navigation')[0]||{}).type,again=nav==='reload'||nav==='back_forward',s;
    if(u.searchParams.has('fresh')){      /* 남기면 새로 읽을 때마다 메일을 받는다 */
      again=true;u.searchParams.delete('fresh');
      try{history.replaceState(history.state,'',u.pathname+u.search+u.hash);}catch(e){}
    }
    try{s=again&&JSON.parse(sessionStorage.getItem(KEY));if(s)back(s);else sessionStorage.removeItem(KEY);}catch(e){}
    if(root.getAttribute('data-mail')==='wait')mail();
  })();
})();
