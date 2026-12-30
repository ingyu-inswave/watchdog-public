/* 결정 바로 답하기(이슈 #1326) — 「제안대로 n건 보내기」 유예·되돌리기·beacon, 묶음 고침, 「결정 대기에서 답하기」.
   정본은 specs/2026-10-27-decide-inline-mockups/decisions.md(결정 8·13·19·24·25·27·28)와 구현 계약이다.
   - 일괄 단추는 바로 보내지 않는다. 카드의 data-grace 초(서버 상수 decisions.BULK_GRACE_SECONDS) 동안 줄과 토스트에
     「되돌리기」를 세우고, 끝나면 같은 폼을 fetch(JSON)로 한 번 보낸다. 결과는 sessionStorage 에 두고 새로 그린다 —
     답한 결정은 서버가 기록(타임라인)으로 옮겨 그리고, 이 스크립트는 결과 줄과 실패한 결정만 다시 단다.
   - 유예 중 화면이 가려지거나(pagehide·visibilitychange) 다른 답 폼이 나가면 보류분을 sendBeacon(FormData, 토큰은
     본문)으로 먼저 보낸다. 세션 재개는 서버가 「마지막 열린 결정이 답해질 때」 한 번 하므로 순서와 상관없다.
   - 단건 답(이걸로 답·제안대로 답·이 조합으로 답·이 글로 답·다시 보내기)은 종전 전체 POST 다 — 가로채지 않는다.
   모든 듣기는 document 에 위임한다 — 작업 흐름 상세 패널처럼 나중에 끼워 넣는 카드에도 그대로 걸린다.
   고른 묶음과 쓴 글은 `esqDecSend.draft`(web/decsend.js, 이슈 #20683)에 적고 거기서 되살린다 — 대화 카드, 행 판, 폰 「공유」와 같은 초안 하나다.
   JS 가 없으면 일괄 폼은 그냥 POST 되고 서버가 303 으로 상세를 다시 그린다. */
(function(){
  'use strict';
  if(window._wdDecide)return;
  window._wdDecide=1;
  var KEY='wd.decres';
  var pend=null;          /* {form, card, rows, timer, tick, left, toast, line, at} */
  /* 첫 누름 뒤 이 안(ms)의 둘째 누름은 빠른 두 번 누름이라 「지금 보내기」로 치지 않는다(이슈 #20024). 값은 공용 손맛 모듈
     `esqFeel.K.again`(web/feel.js, 이슈 #20186) — 모듈 없는 대역(node 시험)에서만 같은 값으로 물러선다 */
  function againMs(){ var f = window.esqFeel; return f ? f.K.again : 600; }

  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ico(n,cls){return '<span class="msr'+(cls?' '+cls:'')+'" aria-hidden="true">'+n+'</span>';}
  function hap(){try{if(navigator.vibrate)navigator.vibrate(10);}catch(e){}}
  /* 입력 표지(#20004 설계 2.6) — 보내는 중 칸은 셸의 fresh.js(window.wdFresh)가 쥔다. 이 스크립트가 셸보다 먼저 실리니
     부를 때마다 있는지 본다(처리기 안이라 그때는 있다). */
  function fr(name,a,b){var F=window.wdFresh;if(F&&typeof F[name]==='function'){try{F[name](a,b);}catch(e){}}}
  function pendAll(p,on){
    var iid=p.card.getAttribute('data-iid');
    p.rows.forEach(function(r){var d=r.getAttribute('data-did');if(on)fr('pendPut',iid,d);else fr('pendDone',d);});
  }
  function hm(t){var d=new Date(t),z=function(n){return (n<10?'0':'')+n;};return z(d.getHours())+':'+z(d.getMinutes());}
  function rowOf(card,did){return card.querySelector('.drow[data-did="'+did+'"]');}
  function title(r){var t=r.querySelector('.dec-t');return t?t.textContent:'';}
  function bulkInputs(card){return card?card.querySelectorAll('form.bulkf input[name=d]'):[];}
  function graceOf(card){var g=parseInt(card.getAttribute('data-grace'),10);return g>=0?g:10;}
  function sessionClause(card){
    return card.getAttribute('data-wait')==='1'?'마지막 답이 나가면 세션을 이어 띄운다'
      :'다 답해도 세션은 띄우지 않는다(이어 발사 꺼짐)';
  }

  /* 사람이 이 결정에 쓰던 글이 있다 — 일괄이 제안으로 덮으면 그 글을 잃는다(이슈 #20056 「손댄 답을 덮지 않는다」) */
  var WROTE='input[name="text"],input[name="note"]';
  function wrote(r){
    var a=r.querySelectorAll(WROTE);
    for(var i=0;i<a.length;i++)if((a[i].value||'').trim())return true;
    return false;
  }
  /* ---- 쓰던 답을 이 기기에(이슈 #20683) ----
     행에 다는 것: `_d` 마지막으로 적었거나 받은 초안 · `_pick` 고르던 보기 번호(한 물음 결정과 「현 상태 유지」는 여기서 켜 둘 칸이 없어 표지로만 보인다) ·
     `_none` 사람이 보기를 비웠다(`sel` 이 {}) · `_file` 붙인 파일의 표(여기서는 못 싣는다) · `_from` 되살린 때.
     kept: 결정마다 마지막으로 적었거나 받은 초안 — 이것과 다르게 온 것만 받는다(web/deccard.js 와 같다). busy: 나가는 중인 결정, hand: 여기서 만진 결정 */
  var S=null,T=null,kept={},busy={},hand={},heard={},joltAt=0;
  function each(l,f){Array.prototype.forEach.call(l||[],f);}
  function didOf(r){return r.getAttribute('data-did');}
  function iidOf(el){var c=el.closest('.dz');return c&&c.getAttribute('data-iid')||'';}
  function rowsOf(iid){return document.querySelectorAll('.dz[data-iid="'+iid+'"] .drow[data-did]');}
  function radios(r){return r.querySelectorAll('.bund input[type=radio]');}
  function noteOf(r){return r.querySelector('.bund input[name="note"]');}
  function freeOf(r){return r.querySelector('.dfree input[name="text"]');}
  function val(x){return x?x.value.trim():'';}
  function put(x,v){if(x&&x.value!==v)x.value=v;}
  /* 묶음의 고른 것 — `esqDecSend.modeOf`·`fields` 가 읽는 꼴 */
  function shape(r,pick){
    var f={},names={},n=0;
    each(radios(r),function(x){names[x.name]=1;if(x.checked)f[x.name]=x.value;});
    n=Object.keys(names).length;
    return {kind:n?'bundle':'opt',n:n||1,picked:Object.keys(f).length,sq:!!pick,sqv:pick||'',fields:f};
  }
  function out(r){return !!(busy[didOf(r)]||r.classList.contains('pend'));}
  /* 받은 초안(없으면 null — 서버가 그린 처음 상태)을 행에 그린다. typing: 여기서 치는 중인 글은 두고 보기만 따른다 */
  function apply(r,g,typing){
    var sel=g&&g.sel||null,rs=radios(r),nt=noteOf(r),fr=freeOf(r),to=fr;
    r._d=g;r._pick=sel&&(sel.sq||sel.opt)||'';r._none=!!sel&&!Object.keys(sel).length;r._file=g&&g.pic||'';
    each(rs,function(x){x.checked=sel&&!r._pick?S.onOf(x,sel,x.name):x.defaultChecked;});
    if(rs.length)onRadio(rs[0]);
    if(!typing){
      if(nt&&g&&(g.mode==='attach'||S.modeOf(shape(r,r._pick),{chosen:g.mode,touched:g.touched})==='attach'))to=nt;
      put(nt,'');put(fr,'');put(to,g?g.text:'');
    }
    foldUp(r);
  }
  function tagPick(r){
    each(r.querySelectorAll('.dtag.pick'),function(x){x.remove();});
    var b=r._pick&&(r.querySelector('.chs [name=opt][value="'+r._pick+'"],.chs [data-dfix="'+r._pick+'"]')||r.querySelector('.dtail [name=opt][value="'+r._pick+'"]'));
    if(!b)return;
    var t=document.createElement('span'),h=b.closest('.ch');
    t.className='dtag pick';t.textContent='고르던 보기';
    if(h)h.querySelector('.head').appendChild(t);else b.parentNode.insertBefore(t,b);
  }
  /* 있어야 하면(on) 한 줄을 세우고 아니면 걷는다. kind: 같은 말을 여러 자리에 세울 때의 공통 이름 */
  function line(r,cls,on,text,place,kind){
    var el=r.querySelector('.'+cls);
    if(!on){if(el)el.remove();return;}
    if(el)return;
    el=document.createElement('p');el.className=(kind?kind+' ':'')+cls;el.textContent=text;place(el);
  }
  /* 초안이 있는 행의 덧그림 — 표지, 되살린 줄(web/keep.js `line`, 대화 카드·행 판과 같은 꼴), 파일, 글이 함께 나간다는 말 */
  function paint(r){
    var K=window.wdKeep,h=r.querySelector('.dec-h'),el=r.querySelector('.kp-line'),fr=freeOf(r),talk=r.querySelector('.totalk'),n,any=!!(val(fr)||val(noteOf(r)));
    tagPick(r);
    if(el&&el._at!==r._from){el.remove();el=null;}
    if(!el&&r._from&&h&&K&&K.line){n=K.line(r._from,function(){wipe(r);});n._at=r._from;h.insertAdjacentElement('afterend',n);}
    line(r,'dfile',r._file,'대화에서 붙인 파일이 있다 — 여기서 답하면 그 파일은 빠지고 이 기기에 남는다',function(p){if(talk)talk.insertAdjacentElement('beforebegin',p);else r.appendChild(p);});
    /* 글 칸은 행의 맨 아래라 폰에서는 위쪽 단추를 누를 때 안 보인다 — 답 단추가 선 자리마다 그 곁에서 말한다 */
    [['.quick','afterend',r.querySelector('form.def')],['.chs','beforebegin',r.querySelector('.chs button[name=opt]')],['.bund .bfoot','beforebegin',true]].forEach(function(p,i){
      var at=r.querySelector(p[0]);
      line(r,'dalso-'+i,any&&at&&p[2],'보기로 답해도 쓰던 글이 함께 나간다',function(el){at.insertAdjacentElement(p[1],el);},'dalso');
    });
    line(r,'dalso-f',val(fr)&&val(noteOf(r)),'덧붙일 글도 함께 나간다',function(el){fr.form.insertAdjacentElement('afterend',el);},'dalso');
  }
  function open(r){var d=r.querySelector('details.more');if(d)d.open=true;}
  function some(g){return !!g&&(!!String(g.text||'').trim()||!!(g.sel&&Object.keys(g.sel).length));}
  function keep(r,ok){var K=window.wdKeep;if(K&&K.own)K.own(r,ok);}
  function recount(card){if(card&&!(pend&&pend.card===card))refresh(card);}
  /* 기기의 초안을 따라간다. 여기서는 적지 않는다(두 창이 되받아 맴돈다). fresh: 행이 새로 섰다 — 같은 초안이라도 다시 그린다 */
  function follow(iid,all,fresh){
    var cards=[];
    if(pend&&pend.card.getAttribute('data-iid')===iid)return;      /* 유예 중에는 나갈 목록이 정해졌다 — 되돌리면 그때 받는다 */
    each(rowsOf(iid),function(r){
      var d=didOf(r),g=all[d]||null,s=T.sig(g,d)+'|'+(g&&g.pic||''),a=document.activeElement;
      if(out(r)||(fresh?!g:s===(kept[d]||'|')))return;
      apply(r,g,!!a&&r.contains(a)&&a.matches(WROTE)&&document.hasFocus()&&!!val(a));
      if(!hand[d])r._from=some(g)?g.at:0;else if(!some(g))r._from=0;
      kept[d]=s;keep(r,true);
      paint(r);if(some(g))open(r);
      if(cards.indexOf(r.closest('.dz'))<0)cards.push(r.closest('.dz'));
    });
    cards.forEach(recount);
  }
  /* 다른 화면에서 보내 셸이 든 답(web/hold.js) — 이 화면이 새로 실렸거나 대화 카드, 행 판이 보냈다. 끝날 때까지 나가는 중으로 접어 다시 답하지
     않게 한다. 여기서 건넨 일괄(`handed`)은 제 줄이 있다. done: 방금 끝난 결정 → 할 말 */
  function stand(done){
    var H=S&&S.hold&&S.hold();
    each(document.querySelectorAll('.dz[data-iid]'),function(c){
      var l=H?H.answers(c.getAttribute('data-iid')):[],hit=false;
      each(c.querySelectorAll('.drow[data-did]'),function(r){
        var d=didOf(r),a=l.filter(function(x){return x.did===d;})[0],say=a?(a.sending?'답함 · 보내는 중':'답함 · 곧 보냄'):done&&done[d]||'',p;
        if(!r._held&&(!say||out(r)))return;
        if(!say&&r._held==='done')return;
        hit=true;p=r.querySelector('.pendline');
        if(!say){r._held='';r.classList.remove('pend');if(p)p.remove();return;}
        r._held=a?'wait':'done';r.classList.add('pend');
        if(!p){p=document.createElement('p');p.className='pendline';p.innerHTML=ico('check_circle')+'<span class="st"></span>';r.appendChild(p);}
        setSt(r,say);
      });
      if(hit){recount(c);catchUp(c);}
    });
  }
  function catchUp(card){var iid=card.getAttribute('data-iid');if(T)follow(iid,T.load(iid));}
  function looks(iid){return JSON.stringify([].map.call(rowsOf(iid),function(r){return [r._pick||'',!!r._none,shape(r).fields,val(noteOf(r)),val(freeOf(r))];}));}
  /* 다른 창이 고친 직후라 받지 않는 누름인가 */
  function jolted(el){return Date.now()-joltAt<againMs()&&!!el.closest('.dz')&&!el.closest('[data-undo]');}
  function seat(){
    if(!T)return;
    each(document.querySelectorAll('.dz[data-iid]'),function(c){
      var iid=c.getAttribute('data-iid');
      if(!heard[iid]){heard[iid]=1;T.on(iid,function(all){if(S.moved(function(){return looks(iid);},function(){follow(iid,all);}))joltAt=Date.now();});}
      follow(iid,T.load(iid),true);
    });
    stand();
  }
  /* 사람이 고치거나 썼다 — what: 'pick'(묶음의 라디오)·'note'(덧붙일 글)·'text'(선택지 밖 답). 두 칸에 다 썼으면 초안에는 이어 붙인다.
     갈래는 쓴 칸이 정한다. 한 물음 결정은 글 칸이 하나라, 덧붙이던 글을 고치는 것이면 갈래를 그대로 두고(`modeOf`) 새로 쓴 글만 「보기 대신」이다 */
  function touch(el,what){
    var r=el.closest('.drow[data-did]'),iid=r&&iidOf(r);if(!T||!iid||out(r))return;
    var d=didOf(r),g=r._d||{},sel=g.sel||null,fill=g.fill||{},mode=g.mode||'',nt=val(noteOf(r)),fr=val(freeOf(r)),now,s;
    if(what==='pick'){
      now=shape(r).fields;s={};
      each(radios(r),function(x){if(x.checked&&S.sealed(x))delete now[x.name];});      /* 접힌 채 둔 갈림길은 사람이 고른 것이 아니다 */
      Object.keys(fill).forEach(function(k){if(sel&&sel[k]===now[k])s[k]=1;});
      fill=s;sel=now;r._pick='';r._none=false;if(mode==='free')mode='';
    }else if(noteOf(r))mode=what==='note'?(nt?'attach':fr?'free':''):(fr?'free':nt?'attach':'');
    else if(!fr)mode='';
    else if(r._pick&&!(String(g.text||'').trim()&&S.modeOf(shape(r,r._pick),{chosen:mode,touched:g.touched})==='attach'))mode='free';
    g={sel:sel,touched:what==='pick'||!!g.touched,fill:fill,mode:mode,text:nt&&fr?nt+' — '+fr:nt?noteOf(r).value:fr?freeOf(r).value:''};
    hand[d]=1;
    keep(r,T.save(iid,d,g)===true);
    if(r._file)g.pic=r._file;
    r._d=g;kept[d]=T.sig(g,d)+'|'+r._file;
    if(!some(g))r._from=0;
    paint(r);
  }
  /* 보낸 초안의 [`sig`, 파일 표] */
  function sent(did){var k=kept[did]||'|',i=k.lastIndexOf('|');return [k.slice(0,i),k.slice(i+1)];}
  /* 받아졌다 — 초안을 지운다. 보내는 사이 다른 창이 고친 것은 남긴다(`kept` 는 나가는 동안 멎어 있다). 여기서 못 실은 파일은 남기고, 결정이 다시 열리면 대화 카드가 붙인다 */
  function drop(iid,did){
    if(!T||!iid)return;
    if(S.settled)S.settled([did]);
    var g=T.load(iid)[did],k=sent(did);
    if(T.newer(iid,did,k[0],k[1]))return;
    T.save(iid,did,g&&g.pic?{sel:null,text:'',again:true}:null);
  }
  function wipe(r){
    var d=didOf(r);if(out(r))return;
    T.save(iidOf(r),d,null);delete kept[d];delete hand[d];
    apply(r,null);r._from=0;keep(r,true);paint(r);recount(r.closest('.dz'));
    r.focus({preventScroll:true});
  }
  /* 답하는 폼에 그 행의 글을 함께 싣는다 — 안 실으면 답이 받아지면서 쓰던 글이 사라진다. 칸 이름은 대화 카드와 같은 규칙(`fields`)이다.
     글로 답하는 폼(`.dfree`)은 파일 칸이 없는데도 multipart 라 셸(web/fresh.js)이 비켜선다 — 받아짐을 들으려고 그 길로 보낸다 */
  function along(f){
    var r=f.closest('.drow[data-did]');if(!S||!r||!/\/answer$/.test(f.action))return;
    var nt=noteOf(r),fr=freeOf(r),t=[val(nt),val(fr)].filter(Boolean).join(' — '),b=f.querySelector('[name=opt]'),bund=!!f.querySelector('[name=b0]'),x;
    each(f.querySelectorAll('[data-along]'),function(y){y.remove();});
    if(f.classList.contains('dfree')){f.setAttribute('enctype','application/x-www-form-urlencoded');f.setAttribute('data-stay','');if(val(nt)){r._was={to:t,note:nt.value,free:fr.value};put(fr,t);put(nt,'');}return;}
    if(!t||!(b||bund))return;
    if(nt&&f.contains(nt)){put(nt,t);put(fr,'');return;}
    S.fields(bund?{kind:'bundle',n:0,picked:0,fields:{}}:{kind:'opt',n:1,picked:1,fields:{opt:b.value}},{mode:'attach',text:t}).forEach(function(kv){
      if(kv[0]==='opt')return;
      x=document.createElement('input');x.type='hidden';x.name=kv[0];x.value=kv[1];x.setAttribute('data-along','');f.appendChild(x);
    });
  }
  /* 못 보냈다 — 한 칸으로 모았던 글을 쓰던 칸으로 돌린다. 그새 고쳤으면 둔다 */
  function unmove(r){
    var w=r._was,nt=noteOf(r),fr=freeOf(r);r._was=null;
    if(!w||!nt||!fr||fr.value!==w.to||val(nt))return;
    put(nt,w.note);put(fr,w.free);paint(r);
  }
  /* 단건 답의 시작과 끝 — 셸의 보내기(web/fresh.js)가 부르는 자리에 이어 단다 */
  function hear(){
    S=window.esqDecSend||null;T=S&&S.draft||null;
    var H=window.wdFresh&&window.wdFresh._stayHooks;if(!T||!H)return;
    function tap(name,fn){var was=H[name];H[name]=function(f,how){if(was)was.apply(H,arguments);var r=f.closest&&f.closest('.drow[data-did]');if(r&&iidOf(r))fn(r,how);};}
    tap('before',function(r){busy[didOf(r)]=1;});
    tap('after',function(r,how){
      if(how==='go'){drop(iidOf(r),didOf(r));return;}
      delete busy[didOf(r)];unmove(r);catchUp(r.closest('.dz'));
    });
  }
  /* 답한 결정의 초안을 걷는다. 문서를 청한 때를 알 때만이다 — 「뒤로」가 캐시의 옛 화면을 냈으면 그 목록을 믿지 않는다 */
  function first(){
    var P=window.wdFresh&&window.wdFresh.pure,at=window.performance&&performance.timeOrigin||0,nav=null;
    try{nav=performance.getEntriesByType('navigation')[0];}catch(x){nav=null;}
    if(!T||!at||!P||!P.cachedBack||P.cachedBack(nav))return;
    each(document.querySelectorAll('.dz[data-iid]'),function(c){
      var iid=c.getAttribute('data-iid'),opens=[].map.call(c.querySelectorAll('.drow[data-did]'),didOf);
      T.sweep(iid,opens,c.hasAttribute('data-dec-open')?T.known(iid,opens):[].map.call(c.querySelectorAll('[data-dgone]'),function(x){return x.getAttribute('data-dgone');}),at);
    });
    each(document.querySelectorAll('i[data-dec-none]'),function(n){
      var iid=n.getAttribute('data-dec-none');T.sweep(iid,[],T.known(iid,[],+n.getAttribute('data-top')),at);
    });
  }
  window.addEventListener('click',function(e){
    if(e.target&&e.target.closest&&jolted(e.target)){e.preventDefault();e.stopImmediatePropagation();}
  },true);

  /* 일괄에 드는 결정 수와 빠지는 이유를 다시 센다(결정 7·19·27) — 고친 묶음·쓰던 글이 있는 결정·못 보낸 결정은 폼에서 빠진다. */
  function refresh(card){
    var f=card.querySelector('form.bulkf');if(!f)return;
    var ins=bulkInputs(card),n=0,ed=[],bad=[],wr=[],pk=[],fl=[],no=[];
    for(var i=0;i<ins.length;i++){
      var r=rowOf(card,ins[i].getAttribute('data-did'));
      var other=!!(r&&r._pick)&&r._pick!==String(ins[i].value).split(':')[1];      /* 다른 화면에서 제안과 다른 보기를 고르던 참이다 */
      var out=!!(r&&(r.classList.contains('edited')||r.classList.contains('failed')||wrote(r)||other||r._none||r._file||r._held));
      ins[i].disabled=out;
      if(!out)n++;
      else if(r._held);
      else if(r.classList.contains('failed'))bad.push(r);
      else if(r._none&&!wrote(r))no.push(r);
      else if(r.classList.contains('edited'))ed.push(r);
      else if(wrote(r))wr.push(r);
      else if(other)pk.push(r);
      else fl.push(r);
    }
    var btn=f.querySelector('button[type=submit]');
    /* 글은 서버(decisions._bulk_html)와 같다 — 「보내기」는 나가는 단추, 건수는 나갈 답의 수다(#20056 판단 14·31) */
    btn.textContent=n?'제안대로 '+n+'건 보내기':'보낼 답이 없다';
    btn.disabled=!n;
    var m=card.querySelector('.bulkm');if(!m)return;
    /* 덮는 목록이 줄의 위(이슈 상세)인지 아래(`/decisions` 묶음 카드, 이슈 #2389)인지는 서버가 data-where 로 준다 */
    var bn=m.querySelector('.bn');if(bn)bn.textContent=n?(m.getAttribute('data-where')||'위')+'에 보이는 답 '+n+'건이 나간다 · '+graceOf(card)+'초 안에 되돌릴 수 있다'
      :'제안대로 나갈 답이 없다';
    var link=function(rs){return rs.map(function(r){return '<a href="#'+r.id+'" data-jump="'+r.getAttribute('data-did')+'">'+esc(title(r))+'</a>';}).join(', ');};
    var x='';
    var fd=ed.filter(function(r){return r.querySelector('.bund[data-asks]');});ed=ed.filter(function(r){return fd.indexOf(r)<0;});
    if(ed.length)x+=' · '+link(ed)+'은 고친 조합이라 빠진다 — 「이 조합으로 답」으로 보낸다';
    if(fd.length)x+=' · '+link(fd)+'은 고친 조합이라 빠진다 — 그 결정에서 보낸다';
    if(wr.length)x+=' · '+link(wr)+'은 쓰던 글이 있어 빠진다 — 그 결정에서 보낸다';
    if(pk.length)x+=' · '+link(pk)+'은 고르던 보기가 제안과 달라 빠진다 — 그 결정에서 보낸다';
    if(no.length)x+=' · '+link(no)+'은 비워 둔 결정이라 빠진다 — 그 결정에서 보낸다';
    if(fl.length)x+=' · '+link(fl)+'은 붙인 파일이 있어 빠진다 — 대화에서 보낸다';
    if(bad.length)x+=' · '+link(bad)+'은 「다시 보내기」로';
    var bx=m.querySelector('.bx');if(bx)bx.innerHTML=x;
  }

  /* 나가는 답 한 줄 — 제안 한 줄(`.qs`)이거나 접힌 승인 카드의 `data-said` */
  function saidOf(r){var q=r.querySelector('.qs');return q?q.textContent:r.getAttribute('data-said')||'';}

  /* ---- 유예 ---- */
  function barText(card,n,left){
    return '<b>'+n+'건</b> 제안대로 답함 · <b class="cd">'+left+'</b>초 뒤 보낸다 · 한 번 더 누르면 바로 · '+sessionClause(card);
  }
  function start(f){
    var card=f.closest('.dz');if(!card||pend)return;
    var was=f.querySelector('button[type=submit]').textContent;
    refresh(card);
    /* 보이던 건수와 나갈 건수가 다르면 보내지 않고 새 건수를 보인다 — 사람이 본 수만 나간다 */
    if(was&&f.querySelector('button[type=submit]').textContent!==was)return;
    var ins=bulkInputs(card),rows=[];
    for(var i=0;i<ins.length;i++)if(!ins[i].disabled){var r=rowOf(card,ins[i].getAttribute('data-did'));if(r)rows.push(r);}
    if(!rows.length)return;
    var grace=graceOf(card);
    hap();
    var top0=topOf(f),w0=f.offsetWidth||0;
    rows.forEach(function(r){
      r.classList.add('pend');
      if(!r.querySelector('.pendline')){
        var p=document.createElement('p');p.className='pendline';
        p.innerHTML=ico('check_circle')+'<span><span class="st">답함 · 곧 보냄</span> · '+esc(saidOf(r))+'</span>';
        r.appendChild(p);
      }
      setSt(r,'답함 · 곧 보냄');   /* 못 보낸 뒤 다시 누르면 앞 줄이 남아 있다 */
    });
    var bulk=card.querySelector('.bulk');
    f.hidden=true;
    var line=document.createElement('div');line.className='pendbar';
    /* 처음 누른 자리(줄 맨 앞)에 「지금 보내기」, 되돌리기는 줄 끝으로 떼어 놓는다(이슈 #20024) */
    line.innerHTML='<button type="button" class="btn primary" data-now>지금 보내기</button>'
      +'<button type="button" class="btn ghost" data-undo>'+ico('undo')+'되돌리기</button>'
      +'<span class="meta">'+barText(card,rows.length,grace)+'</span>';
    var meta=bulk.querySelector('.bulkm');if(meta)meta.hidden=true;
    bulk.appendChild(line);
    /* 위 행들이 접혀 줄이 올라간 만큼 벌려 단추가 누른 자리에 그대로 서게 한다 */
    var gap=top0-topOf(line);
    if(gap>0)line.style.marginTop=gap+'px';
    var nb=line.querySelector('[data-now]');
    if(nb&&w0)nb.style.minWidth=w0+'px';   /* 글이 짧아져도 누른 자리가 단추 안이다 */
    var t=document.createElement('div');t.className='dz dz-toast';t.setAttribute('role','status');
    t.innerHTML='<span>'+rows.length+'건 제안대로 답함 · <b class="cd">'+grace+'</b>초 뒤 보낸다</span>'
      +'<button type="button" class="btn" data-undo>'+ico('undo')+'되돌리기</button>';
    document.body.appendChild(t);
    pend={form:f,card:card,rows:rows,left:grace,toast:t,line:line,at:Date.now()};
    pendAll(pend,true);
    pend.tick=setInterval(function(){
      if(!pend)return;pend.left=Math.max(0,pend.left-1);
      var cds=document.querySelectorAll('.cd');for(var i=0;i<cds.length;i++)cds[i].textContent=pend.left;
    },1000);
    pend.timer=setTimeout(function(){send();},grace*1000);
  }
  function setSt(r,t){var s=r.querySelector('.pendline .st');if(s)s.textContent=t;}
  function topOf(el){return el.getBoundingClientRect?el.getBoundingClientRect().top:0;}
  /* 지금 보내기 — 유예를 기다리지 않는다. `send` 가 보류분을 먼저 비우니 시간 만료·beacon 과 겹쳐도 한 번만 나간다 */
  function now(){
    if(!pend||Date.now()-pend.at<againMs())return;
    hap();send();
  }
  function clear(){
    if(!pend)return null;
    clearInterval(pend.tick);clearTimeout(pend.timer);
    var p=pend;pend=null;
    if(p.toast&&p.toast.parentNode)p.toast.parentNode.removeChild(p.toast);
    return p;
  }
  function undo(){
    var p=clear();if(!p)return;
    hap();
    pendAll(p,false);
    p.rows.forEach(function(r){r.classList.remove('pend');});
    if(p.line&&p.line.parentNode)p.line.parentNode.removeChild(p.line);
    p.form.hidden=false;
    var meta=p.card.querySelector('.bulkm');if(meta)meta.hidden=false;
    catchUp(p.card);
  }
  /* 셸이 있으면 남은 초를 셸이 이어 센다(이슈 #20683, web/hold.js) — 되돌리기도 셸의 줄에 선다. 끝은 `wd:hold` 로 듣는다 */
  var handed=null;
  function give(p){
    var X=window.esqDecSend,H=X&&X.hold&&X.hold(),ok=false;if(!H||p.beamed)return false;
    try{ok=H.put({iid:p.card.getAttribute('data-iid'),dids:p.rows.map(function(r){return r.getAttribute('data-did');}),
      addrs:p.rows.map(function(r){return r.getAttribute('data-addr')||'';}),how:'제안대로',
      sigs:p.rows.map(function(r){return sent(didOf(r))[0];}),pics:p.rows.map(function(r){return sent(didOf(r))[1];}),
      posts:[{action:p.form.action,data:String(new URLSearchParams(new FormData(p.form)))}],until:p.at+graceOf(p.card)*1000});}catch(e){ok=false;}
    if(!ok)return false;
    handed=p;p.line.hidden=true;
    return true;
  }
  document.addEventListener('wd:hold',function(e){
    var m=e.detail||{},p=handed;
    if(!p||!p.rows.some(function(r){return (m.dids||[]).indexOf(r.getAttribute('data-did'))>=0;})){
      var done={},say=m.state==='sent'?'답함 · 저장됨':m.state==='gone'?'다른 곳에서 이미 답했다':'';
      if(say)(m.dids||[]).forEach(function(d){done[d]=say;});
      stand(done);return;
    }
    if(m.state==='held'||m.state==='sending')return;
    handed=null;
    if(m.state==='sent'||m.state==='gone'){pendAll(p,false);location.reload();return;}
    p.line.hidden=false;pend=p;
    if(m.state==='left'){p.beamed=true;beacon();}else undo();
  });
  /* 화면이 가려지거나 다른 답이 나갈 때 — 보류분을 beacon 으로 먼저 보낸다(결정 28, 계약). */
  function beacon(){
    var p=clear();if(!p)return;
    if(give(p))return;
    var ok=!!p.beamed;                    /* 셸이 이미 beacon 으로 냈다 — 줄만 바꾼다 */
    if(!ok)try{ok=navigator.sendBeacon&&navigator.sendBeacon(p.form.action,new FormData(p.form));}catch(e){ok=false;}
    if(!ok){
      /* beacon 이 못 실렸다 — keepalive fetch 로 보낸다. 폼을 submit() 하면 지금 나가는 단건 답 제출과 부딪혀
         한쪽(보류분)이 조용히 사라질 수 있다. keepalive 는 화면이 떠나도 요청을 끝까지 보낸다. */
      try{fetch(p.form.action,{method:'POST',body:new URLSearchParams(new FormData(p.form)),credentials:'same-origin',
                               keepalive:true});}catch(e){}
    }
    /* 기기를 떠났다 — 보내는 중 칸에서 뺀다(가려진 채 남는 화면이 「보내는 중」으로 영영 바쁘지 않게) */
    pendAll(p,false);
    /* 이미 보냈다 — 「되돌리기」를 남기지 않는다. 되돌리는 길은 기록의 「답 고치기」다(결정 25). */
    p.rows.forEach(function(r){
      var pl=r.querySelector('.pendline');
      if(pl)pl.innerHTML=ico('check_circle')+'<span>제안대로 답함 — 보냈다 · '+esc(saidOf(r))+'</span>';
    });
    if(p.line){
      if(p.line.style)p.line.style.marginTop='';
      p.line.innerHTML='<span class="meta">'+ico('check_circle')+' '+p.rows.length
        +'건 보냈다 — 되돌리려면 아래 기록의 「답 고치기」</span>';
    }
  }
  function send(){
    var p=clear();if(!p)return;
    var meta=p.line.querySelector('.meta');
    if(meta)meta.innerHTML=ico('progress_activity','spin')+' '+p.rows.length+'건 보내는 중';
    ['[data-undo]','[data-now]'].forEach(function(s){var b=p.line.querySelector(s);if(b)b.remove();});
    p.rows.forEach(function(r){setSt(r,'답함 · 보내는 중');});
    var body=new URLSearchParams(new FormData(p.form));
    /* keepalive — 「지금 보내기」 직후 떠나도 잃지 않는다(이슈 #20024). 일괄 본문은 결정 번호뿐이라 64KB 상한에 닿지 않는다 */
    fetch(p.form.action,{method:'POST',body:body,credentials:'same-origin',keepalive:true,
                         headers:{'Accept':'application/json'}})
      .then(function(r){return r.json().catch(function(){return {};}).then(function(j){
        if(!r.ok){var er=new Error((j&&j.error)||('HTTP '+r.status));er.server=true;throw er;}return j;});})
      .then(function(j){
        pendAll(p,false);
        (j.ok||[]).forEach(function(id){drop(p.card.getAttribute('data-iid'),id);});
        var now=Date.now();
        var addr={};p.rows.forEach(function(r){addr[r.getAttribute('data-did')]=r.getAttribute('data-addr')||'';});
        var res={iid:p.card.getAttribute('data-iid'),at:now,saved:now,wait:p.card.getAttribute('data-wait'),
                 ok:(j.ok||[]).map(function(id){return addr[id]||String(id);}),
                 fail:(j.fail||[]).map(function(x){return {id:x.id,why:x.why,addr:addr[x.id]||''};}),
                 left:j.open_left,resume:j.resume||''};
        try{sessionStorage.setItem(KEY,JSON.stringify(res));}catch(e){}
        location.reload();
      })
      .catch(function(e){
        /* 못 보냈다 — 보류분은 아직 열린 채다. 결정마다 「못 보냄」 + 「다시 보내기」(결정 19). 이유는 서버가 준 말
           (403 토큰·413 상한 등), 응답이 없으면 연결이 끊긴 것이다. */
        pendAll(p,false);
        var why=(e&&e.server?e.message+'.':'연결이 끊겼다.')+' 답은 아직 열린 채다.';
        p.rows.forEach(function(r){r.classList.remove('pend');markFail(r,why);});
        if(p.line&&p.line.parentNode)p.line.parentNode.removeChild(p.line);
        p.form.hidden=false;var mm=p.card.querySelector('.bulkm');if(mm)mm.hidden=false;
        result(p.card,{ok:[],fail:p.rows.map(function(r){return {addr:r.getAttribute('data-addr')};})});
        refresh(p.card);catchUp(p.card);
      });
  }

  /* ---- 결과 줄·못 보냄(결정 19) ---- */
  function markFail(r,why){
    if(r.classList.contains('failed'))return;
    r.classList.add('failed');
    var def=r.querySelector('form.def:not(.bund)');      /* 접힌 승인 카드는 폼이 서 있어 거기서 다시 보낸다 */
    var e=document.createElement('div');e.className='err';e.setAttribute('role','alert');
    e.innerHTML='<span>못 보냈다 — 다시 눌러 주세요 · 제안 「'+esc(saidOf(r))+'」 — '+esc(why)+'</span>';
    if(def){
      var f=def.cloneNode(true);f.className='retry';
      var b=f.querySelector('button');if(b){b.textContent='다시 보내기';b.removeAttribute('title');b.removeAttribute('data-tip');}
      e.appendChild(f);
    }
    var h=r.querySelector('.dec-h');
    if(h){
      var pill=document.createElement('span');pill.className='pill bad';
      pill.innerHTML=ico('report_problem')+' 못 보냄';h.appendChild(pill);
      h.parentNode.insertBefore(e,h.nextSibling);
    }
  }
  /* 다 답한 뒤 세션 말(결정 23) — `batch.resume_on_decision` 의 상태. 못 띄운 것은 failed·capped·no-opts 뿐이고,
     기다림·건너뜀(waiting·skipped·raced 등)은 실패가 아니라 기록이 사정을 말한다. */
  function resumeText(res){
    var s=res.resume||'';
    if(/^(launched|delivered)$/.test(s))return '마지막 답이 나가 세션을 이어 띄웠다';
    if(s==='waking')return '쉬던 세션을 이어 띄워 답을 전하는 중이다 — 결과는 아래 기록에 남는다';
    if(s==='queued')return 'API 자리를 기다리는 이슈다 — 차례가 되어 뜨는 세션이 답을 읽는다';
    if(res.wait!=='1')return '이어 발사가 꺼져 있어 세션은 띄우지 않았다';
    if(/^(failed|capped|no-opts)$/.test(s))return '세션을 띄우지 못했다 — 아래 기록을 본다';
    return '이어 발사는 아래 기록에 사정이 남았다';
  }
  function result(card,res){
    var box=card.querySelector('.resbox');if(!box)return;
    var h='';
    if(res.ok&&res.ok.length)h+='<p class="res ok">'+ico('check_circle')+'<span>'+res.ok.length+'건 답함: '
      +res.ok.map(esc).join(' · ')+(document.querySelector('section.tlsec')?' — 아래 기록으로 옮겼다':'')
      +(res.saved?' · 저장됨 '+hm(res.saved):'')+'</span></p>';
    if(res.fail&&res.fail.length)h+='<p class="res bad">'+ico('report_problem')+'<span>'+res.fail.length+'건 못 보냄: '
      +res.fail.map(function(x){return esc(x.addr||x.id);}).join(' · ')+' — 아래에서 「다시 보내기」</span></p>';
    if(res.left===0)h+='<p class="res">'+ico('play_circle')+'<span>'+resumeText(res)+'</span></p>';
    box.innerHTML=h;
  }
  function restore(){
    var raw=null;try{raw=sessionStorage.getItem(KEY);sessionStorage.removeItem(KEY);}catch(e){}
    if(!raw)return;
    var res;try{res=JSON.parse(raw);}catch(e){return;}
    if(!res||Date.now()-(res.at||0)>60000)return;
    var card=document.querySelector('.dz[data-iid="'+res.iid+'"]');
    if(!card){
      /* 다 답해 카드가 사라졌다 — 기록 위에 결과 한 줄짜리 카드를 세운다(장면 6). */
      /* 이슈 상세는 기록 위, `/decisions` 는 첫 칩 줄 뒤(머리 줄의 최근 칩 다음, 보기 칩 위 — 이슈 #2389 사본 실측) */
      var tl=document.querySelector('section.tlsec'),chips=tl?null:document.querySelector('.chips');
      if(!tl&&!chips)return;
      card=document.createElement('div');card.className='card dz';if(tl)card.id='idec';
      card.setAttribute('data-iid',res.iid);
      card.innerHTML='<div class="resbox" role="status" aria-live="polite"></div>';
      if(tl)tl.parentNode.insertBefore(card,tl);else chips.parentNode.insertBefore(card,chips.nextSibling);
    }
    (res.fail||[]).forEach(function(x){var r=rowOf(card,x.id);if(r)markFail(r,x.why||'');});
    result(card,res);
    refresh(card);
  }

  /* ---- 묶음 고침(결정 27) ---- */
  function onRadio(inp){
    foldUp(inp.closest('.drow'));
    var r=inp.closest('.drow[data-picks]');if(!r)return;
    var picks=r.getAttribute('data-picks').split(','),edited=false,parts=[];
    for(var i=0;i<picks.length;i++){
      var c=r.querySelector('input[name="b'+i+'"]:checked');
      if(!c||c.value!==picks[i])edited=true;
      var lab=c&&c.closest('label');parts.push(lab?lab.getAttribute('data-short')||'':'');
    }
    r.classList.toggle('edited',edited);
    var tag=r.querySelector('.qprop .dtag');if(tag)tag.textContent=edited?'고침':'제안';
    var qs=r.querySelector('.qs');
    if(qs){if(!qs.hasAttribute('data-orig'))qs.setAttribute('data-orig',qs.textContent);
      qs.textContent=edited?parts.filter(Boolean).join(' · ')||'고른 것 없음':qs.getAttribute('data-orig');}
    var card=r.closest('.dz');if(card)refresh(card);
  }

  /* 접힌 승인 카드(이슈 #20794) — 「바꿈」과 보내기 이름을 고른 것에 맞춘다. 제안과 다르게 골랐으면 `d`(제안대로 답)가 잡는 `def` 를 뗀다 */
  function foldUp(r){
    var X=window.esqDecSend,f=r&&r.querySelector('.bund[data-asks]'),got={};if(!X||!f)return;
    each(radios(r),function(x){if(x.checked)got[x.name]=x.value;});
    f.querySelector('[data-sf-say]').textContent=X.foldSay(X.foldPaint(f));
    var go=X.foldGo(f.getAttribute('data-asks'),got),fix=go===X.FIX_SEND,note=f.elements.note,b=f.querySelector('[data-sf-go]');
    /* 고칠 곳은 글이 있어야 답이다 — 대화 카드와 결정 판처럼 글을 쓸 때까지 잠근다. 선택지 밖 답 칸의 글도 함께 나간다(`along`) */
    b.disabled=fix&&!val(note)&&!val(freeOf(r));b.textContent=b.disabled?X.FIX_WAIT:go;
    note.placeholder=fix?'고칠 곳':'덧붙일 글';
    f.classList.toggle('def',(r.getAttribute('data-picks')||'').split(',').every(function(v,i){return got['b'+i]===v;}));
    return b.disabled?note:null;
  }

  /* ---- 「결정 대기에서 답하기」(결정 13) — 그 결정의 접이를 연다 ---- */
  function openDec(did){
    var el=document.getElementById('d'+did);if(!el)return;
    var d=el.querySelector('details.more');if(d)d.open=true;
  }

  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!f||!f.closest)return;
    if(jolted(f)){e.preventDefault();e.stopImmediatePropagation();return;}
    if(f.matches('form.bulkf')){e.preventDefault();start(f);return;}
    /* 유예 중 다른 답(전체 POST)이 나간다 — 보류분을 먼저 보낸다(결정 28) */
    if(pend&&f!==pend.form&&f.closest('.dz'))beacon();
    along(f);
  },true);
  document.addEventListener('click',function(e){
    var u=e.target.closest&&e.target.closest('[data-undo]');
    if(u){e.preventDefault();undo();return;}
    var w=e.target.closest&&e.target.closest('.pendbar [data-now]');
    if(w){e.preventDefault();now();return;}
    var j=e.target.closest&&e.target.closest('[data-jump]');
    if(j)openDec(j.getAttribute('data-jump'));
  });
  document.addEventListener('change',function(e){
    var t=e.target;if(t&&t.type==='radio'&&/^b\d+$/.test(t.name||'')){
      onRadio(t);touch(t,'pick');
      /* 「고칠 곳」을 손으로 골랐다 — 글 칸으로 간다. 방향키로 훑는 중이면 초점을 뺏지 않는다(대화 카드와 같다) */
      var n=!t.closest('[data-sfold]')&&!t.matches(':focus-visible')&&foldUp(t.closest('.drow'));if(n)n.focus();
    }
  });
  document.addEventListener('input',function(e){
    var t=e.target;if(!t||!t.matches||!t.matches(WROTE))return;
    touch(t,t.name);foldUp(t.closest('.drow'));
    /* 유예 중에는 보낼 목록이 이미 정해졌다 — 바꾸면 줄이 말한 건수와 나가는 답이 어긋난다 */
    var card=t.closest('.dz');if(card&&!(pend&&pend.card===card))refresh(card);
  });
  window.addEventListener('pagehide',function(){if(pend)beacon();});
  /* 뒤로 가기 캐시에서 돌아오면 보낸 뒤의 옛 화면이다 — 다시 그린다. 되살아난 그림이 선 뒤(두 번째 그림 틀, 가려진 창은
     0.25초)에 받는다 — 미리 지어 둔 화면은 첫 바이트가 0.01초라 바로 받으면 되살아난 그림이 서기 전에 문서가 갈린다(이슈 #20060 판 3).
     셸 신선도(web/fresh.js)가 받을 수 있는 화면(화면 받기 wdFresh.refresh 나 뿌리 [data-fresh-root])이면 비켜선다 — fresh.js 의
     pageshow 가 같은 그림 뒤에 그 받기를 부른다. 여기서 다시 싣으면 뿌리만 가는 갈기가 문서째 다시 싣기로 돌아간다(이슈 #20200) */
  window.addEventListener('pageshow',function(e){
    if(!e||!e.persisted)return;
    var W=window.wdFresh;
    if(W&&(typeof W.refresh==='function'||document.querySelector('[data-fresh-root]')))return;
    var raf=window.requestAnimationFrame,done=false;
    function go(){if(done)return;done=true;location.reload();}
    if(!raf){go();return;}
    raf.call(window,function(){raf.call(window,go);});
    setTimeout(go,250);
  });
  document.addEventListener('visibilitychange',function(){if(document.hidden&&pend)beacon();});
  if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));
  window.addEventListener('hashchange',function(){if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));});
  /* 뿌리를 간 뒤(web/fresh.js F.regrow)에도 조각의 결정 접이를 다시 편다 — 다시 싣던 때와 같게 */
  document.addEventListener('wd:regrown',function(){seat();if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));});
  /* 저장은 이 파일보다, 셸 번들(`wdKeep`·`wdFresh`)은 문서 끝에 실린다 */
  function begin(){hear();first();seat();restore();}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',begin);else begin();
  window._wdDecideApi={start:start,undo:undo,beacon:beacon,send:send,refresh:refresh,restore:restore,onRadio:onRadio};
})();
