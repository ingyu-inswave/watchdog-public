/* 기술지원 시작(`/field`, 이슈 #20028 판 2) — 안내 칸과 되말하는 단추(pan2 결정 69~73). `fieldstart.render_page` 의 폼(`form[data-field]`)에
   붙고 글과 주소는 쪽에 실린 JSON(`[data-fd-data]`)의 것을 그대로 쓴다: `repos` 는 띄울 수 있는 저장소마다 단추 글(`at`)과 이름(`to`),
   `issues` 는 「<날짜> <사이트>」마다 열린 이슈다.
   - 저장소를 안 골랐으면 단추를 잠근다. 스크립트가 없으면 잠기지 않고 서버가 거절한다.
   - 사이트·날짜·저장소가 다 차고 그 이슈의 저장소가 다를 때만 안내 칸이 선다.
   - 산 세션이 있으면 단추가 「열기」를 말하고 숨은 칸 `open=1` 을 싣는다. 서버는 그 제출을 띄우지 않는다.
   칸을 고칠 때마다 처음부터 다시 정한다. 뒤로 가기로 돌아오면 브라우저가 칸을 되살린 뒤(`pageshow`) 한 번 더 정한다 — 보내는 동안의 단추
   잠금은 셸의 `submit_guard.js` 가 걸고 푼다. */
(function(){
  var START='support_agent',EDIT='edit';

  /* 지금 칸의 값 → 단추(`icon`·`say`·`off`·`open`)와 안내 칸(`note`, 안 서면 null). 사이트는 서버(`clean_site`)처럼 공백을 줄인다 */
  function plan(d,site,date,key){
    var r=d.repos[key],it=d.issues[date+' '+site.trim().replace(/\s+/g,' ')];
    if(!r)return {icon:START,say:'저장소를 고르면 시작한다',off:true,open:false,note:null};
    if(!it)return {icon:START,say:r.at,off:false,open:false,note:null};
    var differs=it.key!==key;
    return {icon:it.live&&differs?EDIT:START,say:!it.live?r.at:(differs?r.to+' 바꾸고 ':'')+'#'+it.id+' 열기',off:false,open:it.live,
      note:differs?{head:it.head,text:it.say[key],href:it.live?it.href:'',keep:'안 바꾸고 #'+it.id+' 열기'}:null};
  }
  window.esqField={plan:plan};

  var form=document.querySelector('form[data-field]'),src=document.querySelector('[data-fd-data]');
  if(!form||!src)return;
  var data=JSON.parse(src.textContent),box=form.querySelector('[data-fd-note]'),go=form.querySelector('button[type=submit]');
  function el(tag,cls,text){var n=document.createElement(tag);if(cls)n.className=cls;n.textContent=text;return n;}
  function set(n,text){if(n.textContent!==text)n.textContent=text;}
  function draw(){
    var on=form.querySelector('input[name=repo]:checked'),p=plan(data,form.elements.site.value,form.elements.date.value,on?on.value:'');
    var ic=el('span','msr',p.icon);ic.setAttribute('aria-hidden','true');
    go.replaceChildren(ic,el('span','',p.say));
    go.disabled=p.off;form.elements.open.value=p.open?'1':'';
    form.toggleAttribute('data-launch',!p.open);
    box.hidden=!p.note;
    if(!p.note)return;
    var a=box.querySelector('a');
    set(box.querySelector('h3>span:last-child'),p.note.head);set(box.querySelector('p'),p.note.text);
    set(a,p.note.keep);a.hidden=!p.note.href;a.setAttribute('href',p.note.href||'#');
  }
  form.addEventListener('input',draw);
  form.addEventListener('change',draw);
  form.addEventListener('click',function(e){if(e.target.closest('.kp-x'))setTimeout(draw,0);},true);      /* 「비우기」(web/keep.js)는 사건 없이 되돌린다 */
  window.addEventListener('pageshow',function(){setTimeout(draw,0);});
  draw();
})();

/* 기술지원 창 목록(`/field`, 이슈 #20243 판 3 작업 16·17) — `fieldwin.render` 가 그린 `[data-fw]` 에 붙는다.
   - 행 누름은 지금 세대 대화(사이트 칸 링크 `[data-fw-go]`)다. 데스크톱 행 끝 ⋯ 와 폰 길게 누르기(500ms, 8px 넘게 움직이면 취소, 진동 10ms)는
     동작 판(`details[data-fw-menu]`)을 연다(판단 35). 행 밀기는 없다 — 닫기는 확인을 거치는 글 단추다(6절 손짓 표).
   - 「골라 닫기」는 고르기 꼴(지난 열린 창만, 미리 고른 칸은 서버가 `checked` 로 그렸다)과 확인 줄 「n개 닫기 · 마무리 안 한 창 m」을 세운다.
     「n개 닫기」는 행을 곧바로 「닫힘」 구획으로 옮기고 토스트 「n개 닫았다 · n개 되돌리기」를 10초 둔다. 서버 호출(`POST /issues/<n>/state`,
     `state=done&was=…&fmt=json`, 종료 유형 `end` 는 싣지 않는다)은 10초 뒤 행마다, 쪽이 가려지면(`visibilitychange` hidden·`pagehide`) 바로다.
     되돌리기는 아무것도 안 보낸다. 거절 답이면 그 행을 원래 자리로 되돌리고 「#n 을 닫지 못했다 — 까닭」, 판 밖 등록 경고(`page`)면 그 이슈로
     가는 링크를 단다(판단 37·38).
   - 「닫힘」 구획의 「다시 열기」는 `state=doing&was=done` 한 번 — 세션은 띄우지 않는다(판단 52).
   - 폰은 목록 맨 위 「새 기술지원 창」 줄을 누르면 접어 둔 시작 폼이 그 자리에 펴진다(판단 40). 접기는 이 스크립트가 한다 — 없으면 폼이 늘 펴져 있다.
   순수 몫(`window.esqFieldWin.pure` — `plan`·`grace`·`closer`)은 node 시험이 잰다(`tests/test_field_js.py`). */
(function(){
  var GRACE_MS=10000;
  /* 길게 누르기 시간·흔들림 문턱·진동은 공용 손맛 모듈 `esqFeel.K`(web/feel.js) 한 곳이다 — 모듈 없는 대역(node 시험)에서만 같은 값으로 물러선다 */
  function feel(k,d){var f=window.esqFeel;return f&&f.K[k]!=null?f.K[k]:d;}
  function grace(now,started){return Math.max(0,Math.ceil((started+GRACE_MS-now)/1000));}
  /* 고른 행 → 닫을 행 번호(행 차례)와 그 가운데 마무리 안 한 창 수. rows 는 [{id, wrapped}], picked 는 번호 목록 */
  function plan(rows,picked){
    var on={},ids=[],un=0;
    (picked||[]).forEach(function(id){on[String(id)]=1;});
    (rows||[]).forEach(function(r){if(on[String(r.id)]){ids.push(r.id);if(!r.wrapped)un++;}});
    return {ids:ids,unwrapped:un};
  }
  /* 10초 유예 묶음 하나 — o.items [{id, calls:[[이슈, 앞 상태]]}], o.send(이슈, 앞 상태) → Promise(답 JSON), o.set/o.clear(타이머),
     o.now(), o.back(item, 거절 답, 답들) 거절(답들은 calls 와 같은 차례 — 받아진 세대를 가른다), o.done(item) 받아짐. `flush` 는 바로 보내고
     `undo` 는 안 보낸다(이미 보냈으면 거짓), `sent()` 는 보낸 뒤 답이 다 온 Promise(안 보냈으면 null) */
  function closer(o){
    var started=o.now(),over=false,sent=null,tm=o.set(fire,GRACE_MS);
    function one(it){
      return Promise.all(it.calls.map(function(c){
        var p;try{p=Promise.resolve(o.send(c[0],c[1]));}catch(e){p=Promise.reject(e);}     /* 바로 보낸다 — 쪽이 가려지는 순간에도 요청이 떠난다 */
        return p.then(null,function(e){
          return {ok:false,said:String(e&&e.message||e||'보내지 못했다')};
        });
      })).then(function(js){
        var bad=null;js.forEach(function(j){if(!bad&&!(j&&j.ok))bad=j||{ok:false};});
        if(bad)o.back(it,bad,js);else o.done(it);
      });
    }
    function fire(){
      if(over)return null;over=true;o.clear(tm);
      sent=Promise.all(o.items.map(one));
      return sent;
    }
    return {flush:fire,undo:function(){if(over)return false;over=true;o.clear(tm);return true;},
            left:function(){return grace(o.now(),started);},over:function(){return over;},sent:function(){return sent;}};
  }
  function form(map){return Object.keys(map).map(function(k){return encodeURIComponent(k)+'='+encodeURIComponent(map[k]);}).join('&');}
  var pure={plan:plan,grace:grace,closer:closer,form:form,GRACE_MS:GRACE_MS};
  window.esqFieldWin={pure:pure};

  var root=document.querySelector('[data-fw]');
  var fold=document.querySelector('.fd-wrap'),opener=document.querySelector('button.fw-new');
  function unfold(on){
    fold.toggleAttribute('data-open',on);if(opener)opener.setAttribute('aria-expanded',on?'true':'false');
    if(on){var s=fold.querySelector('input[name=site]');if(s){s.focus({preventScroll:true});fold.scrollIntoView({block:'nearest'});}}
  }
  if(fold&&opener){
    fold.setAttribute('data-fold','');
    opener.addEventListener('click',function(){unfold(!fold.hasAttribute('data-open'));});
  }
  /* 「이 화면」 칸 「새 기술지원 창」(`fieldstart.FIELD_ACTS`)이 대신 누르는 숨은 단추 — 펴고 접는 줄과 달리 늘 펴고 사이트 칸에 초점을 준다(리뷰 M1) */
  var opens=document.querySelector('[data-pact=fw-open]');      /* 따옴표 없이 — 쪽에 실린 이 글이 대상 표지로 세어지지 않게(그물 test_every_act_cell_has_its_target) */
  if(fold&&opens)opens.addEventListener('click',function(){unfold(true);});
  if(!root)return;
  var URL_BASE=root.getAttribute('data-fw-url')||'';
  var tok=root.querySelector('input[name=token]'),TOKEN=tok?tok.value:'';
  var openBody=root.querySelector('tbody[data-fw-open]'),closedBody=root.querySelector('tbody[data-fw-closed]');
  var band=root.querySelector('[data-fw-band]'),bar=root.querySelector('[data-fw-confirm]'),msg=root.querySelector('[data-fw-msg]');
  var sayEl=bar&&bar.querySelector('[data-fw-say]'),doBtn=bar&&bar.querySelector('[data-fw-do]');
  var PHONE='(max-width:767px),(max-width:1179px) and (pointer:coarse)';
  function phone(){return !!(window.matchMedia&&matchMedia(PHONE).matches);}
  function rows(body){return body?[].slice.call(body.querySelectorAll('tr[data-fw-row]')):[];}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}

  /* ── 셈 다시 맞추기 — 띠 수, 「닫힘 n」, 열린 창 없음 줄 ── */
  function recount(){
    var n=rows(openBody).filter(function(r){return r.hasAttribute('data-fw-stale');}).length;
    var nEl=band&&band.querySelector('[data-fw-stale-n]');
    if(nEl)nEl.textContent=String(n);
    if(band)band.hidden=!n;
    if(closedBody){var c=rows(closedBody).length,cEl=closedBody.querySelector('[data-fw-closed-n]');if(cEl)cEl.textContent=String(c);closedBody.hidden=!c;}
    var none=openBody&&openBody.querySelector('[data-fw-none]');if(none)none.hidden=rows(openBody).length>0;
  }

  /* ── 고르기 꼴 ── */
  function picking(){return root.hasAttribute('data-picking');}
  function candidates(){return rows(openBody).filter(function(r){return r.hasAttribute('data-fw-stale')&&r.querySelector('[data-fw-cb]');});}
  function current(){
    var cs=candidates();
    return plan(cs.map(function(r){return {id:r.getAttribute('data-fw-row'),wrapped:r.hasAttribute('data-fw-wrapped')};}),
                cs.filter(function(r){return r.querySelector('[data-fw-cb]').checked;}).map(function(r){return r.getAttribute('data-fw-row');}));
  }
  function sayPick(){
    if(!bar)return;var p=current(),n=p.ids.length;
    sayEl.textContent=n+'개 닫기 · 마무리 안 한 창 '+p.unwrapped;
    doBtn.textContent=n+'개 닫기';doBtn.disabled=!n;
  }
  function pickOn(){
    if(!bar)return;root.setAttribute('data-picking','');bar.hidden=false;sayPick();
    var first=candidates()[0];if(first)first.querySelector('[data-fw-cb]').focus();
  }
  function pickOff(){root.removeAttribute('data-picking');if(bar)bar.hidden=true;var b=root.querySelector('[data-fw-pick]');if(b&&band&&!band.hidden)b.focus();}

  /* ── 닫기 · 되돌리기 ── */
  var toastEl=null,toastTm=0,pend=null;
  function toast(text,undoText,undo){
    if(toastEl)toastEl.remove();clearTimeout(toastTm);
    var t=document.createElement('div');t.className='toast nx-toast';t.setAttribute('role','status');
    var s=document.createElement('span');s.textContent=text;t.appendChild(s);
    if(undo){var b=document.createElement('button');b.type='button';b.textContent=undoText;b.addEventListener('click',function(){gone();undo();});t.appendChild(b);}
    function gone(){if(t.parentNode)t.remove();if(toastEl===t)toastEl=null;}
    document.body.appendChild(t);toastEl=t;toastTm=setTimeout(gone,GRACE_MS);
    return gone;
  }
  function say(html){if(!msg)return;var p=document.createElement('p');p.className='fw-err';p.innerHTML=html;msg.appendChild(p);}
  function send(iid,body){
    return fetch(URL_BASE+encodeURIComponent(iid)+'/state',{method:'POST',credentials:'same-origin',keepalive:true,
      headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body}).then(function(r){return r.json();});
  }
  function today(){var d=new Date();return ('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2);}
  var CLOSED_WORD='<span class="fw-w fw-muted"><span class="msr" aria-hidden="true">check_circle</span>닫힘 ';
  var IDLE_WORD='<span class="fw-w fw-muted"><span class="msr" aria-hidden="true">pause_circle</span>쉬는 중</span>';
  function moveClosed(r){
    var st=r.querySelector('.fw-st');
    var cb=r.querySelector('[data-fw-cb]');
    r._fw={parent:r.parentNode,next:r.nextSibling,st:st.innerHTML,stale:r.hasAttribute('data-fw-stale'),cb:!!(cb&&cb.checked)};
    st.innerHTML=CLOSED_WORD+today()+'</span>';
    if(cb)cb.checked=false;
    r.removeAttribute('data-fw-stale');r.setAttribute('data-fw-pending','');
    var head=closedBody.querySelector('.fw-sec');closedBody.insertBefore(r,head?head.nextSibling:closedBody.firstChild);
  }
  function restore(r){
    var b=r._fw;if(!b)return;
    if(b.next&&b.next.parentNode===b.parent)b.parent.insertBefore(r,b.next);else b.parent.appendChild(r);
    r.querySelector('.fw-st').innerHTML=b.st;if(b.stale)r.setAttribute('data-fw-stale','');
    var cb=r.querySelector('[data-fw-cb]');if(cb)cb.checked=b.cb;      /* 되돌리면 고른 그대로 — 다시 「골라 닫기」를 누르면 같은 칸이 서 있다 */
    r.removeAttribute('data-fw-pending');r._fw=null;
  }
  function closeNow(){
    var p=current();if(!p.ids.length)return;
    var picked=p.ids.map(function(id){return root.querySelector('tr[data-fw-row="'+id+'"]');}).filter(Boolean);
    pickOff();
    closeRows(picked);
  }
  /* 행들을 닫힘 구획으로 옮기고 10초 유예 묶음 하나를 세운다 — 「n개 닫기」와 동작 판 「완료」(판단 35)가 같이 쓴다. 둘 다 사람의 누름이다 */
  function closeRows(picked){
    if(pend){pend.c.flush();pend=null;}
    if(!picked.length)return;
    picked.forEach(moveClosed);recount();
    var items=picked.map(function(r){
      return {id:r.getAttribute('data-fw-now'),row:r,calls:(r.getAttribute('data-fw-close')||'').split(/\s+/).filter(Boolean).map(function(x){
        var i=x.indexOf(':');return [x.slice(0,i),x.slice(i+1)];})};
    });
    var n=items.length;
    var c=closer({items:items,now:function(){return Date.now();},set:function(f,ms){return setTimeout(f,ms);},clear:function(t){clearTimeout(t);},
      send:function(iid,was){return send(iid,form({state:'done',was:was,fmt:'json',token:TOKEN}));},
      back:function(it,j,js){
        /* 받아진 세대는 닫는 목록에서 뺀다 — 남기면 다시 「골라 닫기」를 눌러도 그 세대가 늘 409 라 새로 고치기 전에는 못 닫는다(리뷰 M2) */
        var left=it.calls.filter(function(c,i){return !(js&&js[i]&&js[i].ok);});
        it.row.setAttribute('data-fw-close',left.map(function(c){return c[0]+':'+c[1];}).join(' '));
        restore(it.row);recount();
        var page=j&&j.page,link=' <a href="'+esc(URL_BASE+it.id)+'">#'+esc(it.id)+' 열기</a>';
        say('<span class="msr" aria-hidden="true">warning</span><span>#'+esc(it.id)+' 을 닫지 못했다 — '+esc(page?'판 밖 등록 경고가 있다. 이슈에서 닫는다':(j&&j.said)||'까닭 모름')+(page?link:'')+'</span>');
      },
      done:function(it){it.row.removeAttribute('data-fw-pending');it.row.setAttribute('data-fw-close','');it.row._fw=null;}});
    pend={c:c};
    var one=n===1?'#'+items[0].id+' 을 ':n+'개 ';
    toast(one+'닫았다',n===1?'되돌리기':n+'개 되돌리기',function(){
      if(c.undo()){pend=null;items.slice().reverse().forEach(function(it){restore(it.row);});recount();return;}
      /* 유예가 그새 끝났다(토스트와 보내기의 10초가 겹친다) — 말 없이 끝내지 않고 이미 닫았다고 말하고 다시 열기를 건넨다(리뷰 M3) */
      toast(one+'이미 닫았다 — 되돌리기 10초가 지났다','다시 열기',function(){
        Promise.resolve(c.sent()).then(function(){
          items.forEach(function(it){var r=it.row,b=r.querySelector('[data-fw-reopen]');
            if(b&&r.closest('tbody[data-fw-closed]')&&!r.hasAttribute('data-fw-pending'))reopen(r,b);});
        });
      });
    });
    setTimeout(function(){if(pend&&pend.c===c)pend=null;},GRACE_MS+50);      /* 보내기는 closer 의 타이머가 한다 */
  }
  function flushNow(){if(pend){var c=pend.c;pend=null;c.flush();if(toastEl){toastEl.remove();toastEl=null;}}}
  document.addEventListener('visibilitychange',function(){if(document.visibilityState==='hidden')flushNow();});
  window.addEventListener('pagehide',flushNow);

  function reopen(r,b){
    if(r.hasAttribute('data-fw-pending'))return;
    var iid=r.getAttribute('data-fw-now');b.disabled=true;
    send(iid,form({state:'doing',was:'done',fmt:'json',token:TOKEN})).then(function(j){
      if(!j||!j.ok)throw new Error((j&&j.said)||'거절');
      r.querySelector('.fw-st').innerHTML=IDLE_WORD;r.setAttribute('data-fw-close',iid+':doing');
      var none=openBody.querySelector('[data-fw-none]');openBody.insertBefore(r,none?none.nextSibling:openBody.firstChild);
      recount();b.disabled=false;
      toast('#'+iid+' 을 다시 열었다 — 글을 보내면 세션이 깬다');
    }).catch(function(e){b.disabled=false;say('<span class="msr" aria-hidden="true">warning</span><span>#'+esc(iid)+' 을 다시 열지 못했다 — '+esc(e&&e.message||e)+'</span>');});
  }

  /* ── 동작 판 ── */
  function menus(){return [].slice.call(root.querySelectorAll('details[data-fw-menu]'));}
  function shut(except){menus().forEach(function(d){if(d!==except)d.open=false;});}
  root.addEventListener('toggle',function(e){if(e.target.open)shut(e.target);},true);
  var held=0;      /* 길게 누르기로 판을 연 때 — 손을 뗄 때 오는 누름이 판을 닫거나 행을 열지 않게 */
  document.addEventListener('click',function(e){
    if(Date.now()-held<700)return;
    if(!e.target.closest||!e.target.closest('details[data-fw-menu]'))shut(null);
  });
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape')return;
    var open=menus().filter(function(d){return d.open;})[0];
    /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비키고, 받으면 막아 키 층이 비키게 한다(한 번에 하나) */
    var take=function(){return window._kb0?_kb0.takeEsc(e):(!e.defaultPrevented&&(e.preventDefault(),true));};
    if(open){if(take()){open.open=false;var s=open.querySelector('summary');if(s&&!phone())s.focus();}return;}
    if(picking()&&take())pickOff();
  });

  /* ── 누름 ── */
  root.addEventListener('click',function(e){
    var t=e.target;
    if(t.closest('[data-fw-pick]')){pickOn();return;}
    if(t.closest('[data-fw-cancel]')){pickOff();return;}
    if(t.closest('[data-fw-do]')){closeNow();return;}
    var rb=t.closest('[data-fw-reopen]');if(rb){reopen(rb.closest('tr[data-fw-row]'),rb);return;}
    var db=t.closest('[data-fw-done]');if(db){var dr=db.closest('tr[data-fw-row]');shut(null);if(dr&&dr.closest('tbody[data-fw-open]'))closeRows([dr]);return;}
    var r=t.closest('tr[data-fw-row]');if(!r)return;
    if(Date.now()-held<700){e.preventDefault();return;}       /* 길게 누르기 뒤에 오는 누름 */
    if(t.closest('a,button,input,label,summary,details,form'))return;
    if(picking()){var cb=r.querySelector('[data-fw-cb]');if(cb){cb.checked=!cb.checked;sayPick();}return;}
    var go=r.querySelector('[data-fw-go]');if(go)location.href=go.href;
  });
  root.addEventListener('change',function(e){if(e.target.matches('[data-fw-cb]'))sayPick();});

  /* 폰 길게 누르기 → 동작 판 */
  var press=null,fired=false;
  root.addEventListener('touchstart',function(e){
    var r=e.target.closest&&e.target.closest('tr[data-fw-row]');
    if(!r||picking()||e.touches.length!==1||r.closest('tbody[data-fw-closed]'))return;
    var p=e.touches[0];
    press={r:r,x:p.clientX,y:p.clientY,tm:setTimeout(function(){
      var d=r.querySelector('details[data-fw-menu]');press=null;if(!d)return;
      held=Date.now();fired=true;if(navigator.vibrate)try{navigator.vibrate(feel('buzz',10));}catch(x){}
      shut(d);d.open=true;var f=d.querySelector('.fw-mi');if(f)f.focus();
    },feel('hold',500))};
  },{passive:true});
  function cancel(){if(press){clearTimeout(press.tm);press=null;}}
  root.addEventListener('touchmove',function(e){
    if(!press)return;var p=e.touches[0];
    if(Math.abs(p.clientX-press.x)>feel('slop',8)||Math.abs(p.clientY-press.y)>feel('slop',8))cancel();
  },{passive:true});
  root.addEventListener('touchend',function(){if(fired){held=Date.now();fired=false;}cancel();});      /* 뗀 뒤 오는 누름까지 삼킨다 */
  root.addEventListener('touchcancel',cancel);
  root.addEventListener('contextmenu',function(e){if(e.target.closest&&e.target.closest('tr[data-fw-row]')&&phone())e.preventDefault();});
})();
