/* 「아이디어」(`/thoughts`, 이슈 #20744) — 고르기와 「정리」, 여럿 지우기, 저절로 다시 받기. 마크업과 조각의 계약은 `thoughts_page.py`, 화면 판단은
   `specs/2026-12-26-quick-rec-20744-mockups/decisions.md` 다. 행 메뉴(web/rowmenu.js), 필터 칸(web/filterbox.js), 길게 누르기의 시트(web/swipe.js
   `detail`), 행 옮기기·`.`·`f`(web/keys.js)는 셸 것이고 여기는 이 화면의 뜻만 넘긴다.
   - 고른 것(`picks`)은 화면에 선 행이 아니라 rid 로 든다. 다른 쪽에 있거나 필터에 가린 것도 고른 채고, `wdKeep` 이 이 기기에 남겨 「계정 바꾸기」로
     나갔다 와도 있다. `once` 도 함께 남긴다 — 답을 못 받은 「정리」를 다시 눌러도 서버가 같은 메모를 준다.
   - 다시 받기(`refresh`)는 목록을 갈지 않고 rid 로 짝지어 바뀐 칸만 간다. 행과 `audio` 는 자리를 옮기지도 않는다(옮기면 소리가 멈춘다).
   - 고르는 것은 녹음과 정리한 주제(`data-kind="unit"`, `thoughts_work.unit_row`, 이슈 #20856) 둘이다. 녹음만이면 「지우기·정리」, 주제만이면 「일 아님·
     이슈로」, 섞였으면 「일 아님」만 선다. 「이슈로」는 새 이슈 창을 열 뿐이고, 이슈가 생기거나 거절당하면(`filed`) 그 창이 이 문서에
     `wd:issue-made` 를, 창이 서고 닫히면 `web/secwin.js` 가 `wd:newwin` 을 알린다.
   - 같은 행을 쓰는 다른 화면은 뿌리의 `data-keep` 으로 고른 것의 저장 이름을 가른다.
   - 「새로」의 기준은 이번에 보기 시작한 때의 것이다(`seen=` 으로 되돌려 준다). 본 때는 화면이 보일 때만 적는다. */
(function(){
  var root=document.getElementById('th');
  if(!root||root.__th)return;
  root.__th=1;
  var W=window,D=document,BASE=W.WD_BASE||'',K=W.esqFeel.K,NAME=root.dataset.keep||'thoughts';
  var BUSY=4000,IDLE=20000,EMPTY=6000;        /* 다시 받는 간격(ms) — 옮기거나 정리하는 것이 있을 때, 없을 때, 첫 녹음을 기다리는 빈 목록 */
  var AWAY=300000;                            /* 이만큼 안 보다 돌아오면 새로 보기 시작한 것이다 — 「새로」의 기준을 다시 잡는다 */
  var STALE=10,CAP=90000;                     /* 그린 지 이만큼(초) 지난 문서는 바로 다시 받는다 · 「정리」의 답을 기다리는 시한(ms) */
  var picks=new Map(),once='',mode=false,err='',warn=false,busy=false,told=0,touched=false,anchor='',last='';
  var dead={},from='',seq=0,timer=0,hid=0,looked=false,posted='',down=false,held=null,moving=null,box=null,owed=false;

  function one(s,r){return (r||root).querySelector(s);}
  function all(s,r){return Array.prototype.slice.call((r||root).querySelectorAll(s));}
  function rowOf(el){return el&&el.closest?el.closest('.th-it'):null;}
  function shown(){return all('.th-it').filter(function(r){return r.getClientRects().length>0;});}      /* 접힌 「할 일」은 화면에 없다 */
  function unit(id){return /^u-/.test(id);}
  function rowAt(rid){var e=rid?D.getElementById(rid):null;return e&&e.matches('.th-it')?e:null;}
  function phone(){return W.esqFeel.phone();}
  function visible(){return D.visibilityState==='visible'&&!D.prerendering;}
  function listed(){return root.hasAttribute('data-reader');}      /* 빈 목록과 못 읽은 화면에는 없다 */
  function say(text){if(W.esqSwipe)W.esqSwipe.toast(text,null,null,null,K.note);else if(W.wdFresh&&W.wdFresh.toast)W.wdFresh.toast(text);}
  function post(path,args,ctl){
    var b=new URLSearchParams(),t=one('input[name=token]');
    b.set('token',t?t.value:'');
    Object.keys(args).forEach(function(k){[].concat(args[k]).forEach(function(v){b.append(k,v);});});
    return fetch(BASE+path,{method:'POST',credentials:'same-origin',cache:'no-store',body:b,signal:ctl?ctl.signal:undefined});
  }

  /* ── 고르기 ── */
  function save(){
    if(!W.wdKeep)return;
    if(picks.size)W.wdKeep.set(NAME,{p:Array.from(picks.values()),once:once});else W.wdKeep.del(NAME);
  }
  function load(k){
    var v=k&&k.v;
    picks=new Map();once='';
    if(v&&Array.isArray(v.p))v.p.forEach(function(x){if(Array.isArray(x)&&x[0])picks.set(String(x[0]),x);});
    if(v&&typeof v.once==='string')once=v.once;
  }
  function changed(){once='';err='';warn=false;save();paint();}      /* 고른 것이 바뀌면 다른 「정리」다 */
  function put(row,on){
    if(!row||row.dataset.pick!=='1')return;
    var id=row.dataset.rid;
    if(on)picks.set(id,entry(row));else picks.delete(id);
  }
  function kind(row){return row.dataset.kind==='unit'?2:row.dataset.kind==='text'?1:0;}
  /* 하루 칸의 `data-ids` 와 같은 꼴 — 화면 밖에 있어도 이름, 갈래, 만든 이슈의 번호를 안다 */
  function entry(row){
    var m=(row.dataset.made||'').split(',').filter(Boolean).map(Number);
    return [row.dataset.rid,row.dataset.when,+row.dataset.at,kind(row)].concat(m.length?[m]:[]);
  }
  function toggle(row){if(!row||row.dataset.pick!=='1')return;put(row,!picks.has(row.dataset.rid));anchor=row.dataset.rid;changed();}
  function range(row,on){
    var rs=shown(),a=rs.indexOf(rowAt(anchor)),b=rs.indexOf(row);
    if(a<0)a=b;
    rs.slice(Math.min(a,b),Math.max(a,b)+1).forEach(function(r){put(r,on);});
    changed();
  }
  function days(input){try{return JSON.parse(input.dataset.ids);}catch(_){return [];}}
  function stop(){
    if(busy)return;                             /* 보낸 것의 답이 고른 것을 다시 본다 */
    var bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);
    picks.clear();mode=false;changed();
    if(had)focusRow(rowAt(last)||one('.th-it'));
  }
  /* 고른 것 가운데 글이 된 것 — 「정리」가 읽는다. 나머지는 지우기만 된다(이슈 #20838) */
  function units(){return Array.from(picks.keys()).filter(unit);}
  function texts(){return Array.from(picks.values()).filter(function(x){return x[3]!==0&&!unit(x[0]);}).map(function(x){return x[0];});}
  function names(){return Array.from(picks.values()).sort(function(a,b){return b[2]-a[2];}).map(function(x){return x[1];}).join(', ');}
  function paint(){
    var bar=one('[data-th-bar]'),n=picks.size,on=mode||n>0||!!err;
    if(!bar)return;
    all('.th-it .th-pk>input').forEach(function(i){i.checked=!i.disabled&&picks.has(i.value);});
    all('[data-th-day]').forEach(function(i){
      var ids=days(i),k=ids.filter(function(x){return picks.has(x[0]);}).length;
      i.checked=k>0&&k===ids.length;i.indeterminate=k>0&&k<ids.length;
    });
    bar.hidden=!on;
    root.classList.toggle('pick',on);
    root.classList.toggle('has',n>0);           /* 고른 것이 있으면 행 끝의 「이슈로」를 감춘다 — 한 건짜리로 잘못 누르지 않게 */
    var u=units().length,mix=u>0&&u<n,top=n?u>0:root.dataset.view==='done'||root.hasAttribute('data-keep'),lost=root.hasAttribute('data-broken');
    var c=one('[data-th-cnt]'),b=one('b',c),s=one('span',c),k=texts().length,bare=u?0:n-k,t=n?names():'행을 누르면 골라진다';
    b.textContent=n?n+'건 고름':top?'정리한 것을 고른다':'녹음을 고른다';
    s.textContent=mix?'녹음 '+(n-u)+' · 정리한 것 '+u:!bare?t:k?'글이 없는 '+bare+'건은 정리에서 빠진다':'글이 없어 지우기만 된다';
    s.title=n?t:'';c.classList.toggle('say',!!bare);
    var tell=one('[data-th-say]');
    tell.textContent=mix?'녹음과 정리한 것은 함께 이슈로 만들 수 없다':lost?'이슈로 간 기록을 읽지 못해 지금은 만들 수 없다':'세션 없이 새 이슈 창이 열린다';
    tell.hidden=!top;one('[data-th-who]').hidden=top;
    var e=one('[data-th-err]');
    e.hidden=!err;e.textContent=err;e.classList.toggle('w',warn);
    var go=one('[data-do=go]'),rm=one('[data-do=wipe]'),off=one('[data-do=offall]'),mk=one('[data-do=issueall]');
    rm.hidden=go.hidden=top;off.hidden=!top||lost;mk.hidden=!top||mix||lost;
    bar.classList.toggle('two',top&&mk.hidden);
    off.disabled=!n||!!busy;mk.disabled=!n||!!busy;off.textContent=busy==='off'?'바꾸는 중':'일 아님';
    rm.disabled=!n||busy;
    go.disabled=!k;go.textContent=busy==='tidy'?'시작하는 중':'정리';
    rm.textContent=busy==='wipe'?'지우는 중':'지우기';
    [go,mk].forEach(function(b){b.classList.toggle('ghost',making());});      /* 새 이슈 창이 서면 채운 단추는 그 창의 것 하나다 — 눌리기는 한다 */
    if(busy)go.setAttribute('aria-busy','true');else go.removeAttribute('aria-busy');
    /* 폰 단계 껍데기의 하단 줄도 비킨다 — 이 문서의 하단 줄은 thoughts.css 가 `.pick` 으로 감춘다 */
    var low=on&&phone(),h=D.documentElement.classList;
    if(h.contains('foot-off')!==low){
      h.toggle('foot-off',low);
      try{if(W.parent!==W)W.parent.wdStage.here();}catch(_){}
    }
    hold();
  }
  /* 폰의 뒤로 한 번은 고르기만 그만둔다. 남긴 고르기를 되살린 문서는 첫 누름을 기다린다 — 누름 없이 기록 칸을 쌓으면 안드로이드 Chrome 의 뒤로가 이
     문서를 통째로 건너뛴다(web/backlayer.js). 남은 칸에 선 문서는 물려받을 뿐이라 바로 한다 */
  function hold(){
    var S=history.state;
    if(W.wdBack&&(touched||S&&S.bk>0))W.wdBack.panel(one('[data-th-bar]'),function(){if(!busy)stop();},null,true);
  }

  /* ── 정리 ── */
  function word(key){var i=String(key||'').indexOf(':');return i<0?'':key.slice(i+1);}
  function moved(a,b){
    var both=/^acct:/.test(a)&&/^acct:/.test(b);
    return (both?'읽을 계정이':'읽을 계정이나 모델이')+' 바뀌었다('+(word(a)||'모름')+' → '+(word(b)||'모름')+').';
  }
  function press(){
    if(busy||!texts().length||Date.now()-told<K.again)return;      /* 방금 바뀐 계정을 못 본 채 이어 누른 것은 치지 않는다 */
    var ids=texts(),was=root.dataset.reader,ctl=W.AbortController?new AbortController():null;
    var cap=setTimeout(function(){if(ctl)ctl.abort();},CAP);
    if(!once)once=Date.now().toString(36)+Math.random().toString(36).slice(2);
    save();busy='tidy';err='';paint();
    post('/thoughts/tidy',{pick:ids,who:was,once:once},ctl).then(function(r){
      return r.json().then(function(j){return j&&(j.mid||j.message)?j:{message:'정리를 시작하지 못했다(HTTP '+r.status+')'};},
        function(){return {message:'정리를 시작하지 못했다(HTTP '+r.status+')'};});
    },function(){return {lost:1};}).then(function(j){
      clearTimeout(cap);busy=false;
      if(j.mid)return sent(ids);
      warn=j.error==='who';
      if(j.lost)err='관제소의 답을 받지 못했다. 고른 것은 그대로다. 다시 눌러도 두 번 시작하지 않는다.';
      else if(j.error==='who'&&j.reader){
        root.dataset.reader=j.reader.key;one('[data-th-who]').innerHTML=j.who_html||'';
        err='그 사이 '+moved(was,j.reader.key)+' 아직 시작하지 않았다. 이대로 정리하려면 한 번 더 누른다.';told=Date.now();
      }else if(j.error==='gone'){
        (j.ids||[]).forEach(function(id){picks.delete(id);});once='';
        err=j.message+'. 고른 것에서 뺐고 아직 시작하지 않았다.';
      }else err=j.message+'. 고른 것은 그대로다.';
      save();paint();
      if(j.lost||j.error==='gone')refresh();
    });
  }
  function sent(ids){
    var bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);
    picks.clear();
    mode=false;changed();
    if(had)focusRow(ids.map(rowAt).filter(Boolean)[0]||one('.th-it'));
    refresh();
  }

  /* ── 이슈로 ── 새 이슈 창을 그 주제의 글로 연다. 만드는 것은 그 창에서 사람이 한다. 못 여는 까닭(이미 이슈가 됐다 …)은 창이 말한다 */
  function issue(ids,b){
    var S=W.wdSecWin;
    if(busy||!ids.length)return;
    from=unit(last)&&ids.indexOf(last)>=0?last:ids[0];
    err='';
    if(!S||!S.newIssue||!S.newIssue({q:'seed='+ids.join(','),origin:b})){err='새 이슈 창을 열지 못했다. 고른 것은 그대로다.';warn=false;}
    paint();
  }
  function making(){try{return !!(W.wdSecWin&&W.wdSecWin.isNewOpen&&W.wdSecWin.isNewOpen());}catch(_){return false;}}
  /* 셸의 초점이 바탕에 떨어져 있다 — 창이 돌려줄 단추를 못 찾았다 */
  function loose(){try{var P=W.parent.document;return P.hasFocus()&&P.activeElement===P.body;}catch(_){return false;}}
  /* `filed` 는 만들지 않고 거절한 것이다(하나가 이미 이슈였거나 없어졌다) — 그것(`gone`)만 빼고 나머지는 고른 채 둔다. 화면에 있는 것은 다시 받을 때도 걸러진다 */
  D.addEventListener('wd:issue-made',function(e){
    var d=e.detail||{},ids=typeof d.seed==='string'?d.seed.split(',').filter(unit):[],hit=false;
    if(!ids.length)return;
    (d.filed?[].concat(d.gone||[]):ids).forEach(function(id){if(picks.delete(id))hit=true;});
    if(hit){if(!picks.size)mode=false;changed();}
    refresh().then(function(){
      if(making())owed=true;else back(rowAt(from)||rowAt(ids[0]));      /* 창이 아직 서 있다(차례의 다음 것, 거절, 첨부 실패) — 닫힌 뒤에 돌려준다 */
    });
  });
  D.addEventListener('wd:newwin',function(){
    paint();
    if(making()||!owed)return;
    owed=false;
    setTimeout(function(){if(!making()&&(D.hasFocus()||loose()))back(rowAt(from));},60);      /* 창이 먼저 제 자리로 돌려 본다 */
  });
  /* 누르던 단추가 사라졌으면 그 행으로 — 창의 글 칸처럼 딴 데서 쓰고 있으면 두고, 폰에서는 초점을 옮기지 않는다 */
  function back(row){
    var a=D.activeElement,bar=one('[data-th-bar]');
    if(phone()||a&&a!==D.body&&a.isConnected&&!(bar&&bar.contains(a)&&!a.getClientRects().length))return;
    focusRow(row||shown()[0]);
  }

  /* ── 일 아님과 되돌리기 ── 되돌릴 수 있어 묻지 않는다. 못 하면 고른 것 줄이 까닭을 말하고 고른 것은 그대로다 */
  function aside(ids,on,b){
    var bar=one('[data-th-bar]'),had=D.activeElement,ctl=W.AbortController?new AbortController():null,cap=setTimeout(function(){if(ctl)ctl.abort();},CAP),row=rowOf(b),many=b.dataset.do==='offall';
    if(busy||!ids.length){clearTimeout(cap);return;}
    had=!!had&&(!!bar&&bar.contains(had)||had===b);
    busy='off';err='';warn=false;paint();
    post(on?'/thoughts/back':'/thoughts/off',{pick:ids},ctl).then(function(r){
      return r.json().catch(function(){return {};}).then(function(j){return Array.isArray(j.done)?j:{message:j.message||'바꾸지 못했다(HTTP '+r.status+')'};});
    }).catch(function(){return {message:'관제소의 답을 받지 못했다'};}).then(function(j){
      clearTimeout(cap);busy=false;
      if(!j.done)err=j.message+'.'+(picks.size?' 고른 것은 그대로다.':'');
      else{
        var left=ids.filter(function(id){return j.done.indexOf(id)<0;}),kept=0;
        /* 건너뛴 주제는 이미 갈 곳이 있거나 지운 것이라 더 고를 것이 아니다. 건너뛴 녹음은 지우거나 정리할 수 있어 고른 채 둔다 */
        ids.forEach(function(id){if(left.indexOf(id)<0||unit(id))picks.delete(id);else if(picks.has(id))kept++;});
        if(!picks.size)mode=false;
        once='';
        if(left.length&&many){
          err=left.length+'건은 「일 아님」으로 두지 않았다 — 이미 이슈가 됐거나 정리했거나 아직 글이 아니다.'+(kept?' 녹음 '+kept+'건은 고른 채로 두었다.':'');
          warn=true;
        }else if(left.length)say('이미 이슈가 됐거나 정리했거나 지운 것이라 그대로다');
      }
      save();paint();
      if(j.done)refresh().then(function(){if(had)back(row||rowAt(ids[0]));});
    });
  }

  /* ── 여럿 지우기 ── 되돌릴 수 없어 몇 건인지 묻는다. 필터에 가렸거나 다른 쪽에 있는 것도 고른 채라 그 수를 함께 말한다 */
  function wipe(){
    if(busy||!picks.size)return;
    var ids=Array.from(picks.keys()),bar=one('[data-th-bar]'),had=!!bar&&bar.contains(D.activeElement);      /* 잠그면 초점을 잃으니 먼저 잰다 */
    if(units().length)return;                   /* 정리한 주제는 지우지 않는다 — 그때 이 단추는 없다 */
    var made=[];
    picks.forEach(function(x){(x[4]||[]).forEach(function(i){if(made.indexOf(i)<0)made.push(i);});});
    var ctl=W.AbortController?new AbortController():null,cap=setTimeout(function(){if(ctl)ctl.abort();},CAP),away=ids.filter(function(id){return !rowAt(id);}).length;
    if(!W.confirm('고른 녹음 '+ids.length+'건을 지울까요?\n'+(away?'지금 화면에 안 보이는 '+away+'건도 함께 지운다. ':'')
      +'글과 소리를 함께 지운다. 되돌릴 수 없다. 이미 정리한 메모는 남는다.'
      +(made.length?' 이미 만든 이슈 '+made.map(function(i){return '#'+i;}).join(', ')+' 는 남는다.':''))){clearTimeout(cap);return;}
    busy='wipe';err='';warn=false;paint();
    post('/thoughts/delete',{pick:ids},ctl).then(function(r){return r.ok?r.json():null;}).catch(function(){return null;}).then(function(j){
      clearTimeout(cap);busy=false;
      var left=j&&Array.isArray(j.left)?j.left.length:0,done=j&&Array.isArray(j.done)?j.done:[],rs=all('.th-it'),at=-1;
      done.forEach(function(id){
        var r=rowAt(id);
        dead[id]=1;picks.delete(id);
        if(r){if(at<0)at=rs.indexOf(r);r.remove();}
      });
      once='';if(j)mode=false;
      if(!j)err='관제소의 답을 받지 못했다. 고른 것은 그대로다. 다시 눌러도 된다.';
      else if(left)err=left+'건은 지우지 못했다. 고른 채로 두었다.';
      save();paint();
      if(had&&!phone()){rs=all('.th-it');focusRow(rs[Math.min(Math.max(at,0),rs.length-1)]);}
      refresh();
    });
  }

  /* ── 다시 받기 ── */
  function plan(){
    clearTimeout(timer);
    if(!visible())return;
    timer=setTimeout(function(){refresh();},!listed()?EMPTY:one('.th-it[data-kind=wait],.th-m.run')?BUSY:IDLE);
  }
  function refresh(o){
    o=o||{};
    var me=++seq,d=root.dataset,q=o.q===undefined?d.q||'':o.q,same=q===(d.q||''),a=['frag=1'];
    function arg(k,v){if(v)a.push(k+'='+encodeURIComponent(v));}
    arg('view',d.view);arg('q',q);arg('only',d.only);
    if(same&&+d.page>1)arg('page',d.page);
    if(!o.look)arg('seen',d.seen);
    if(same)arg('stay',all('.th-it').map(function(r){return r.dataset.rid;}).join(','));
    clearTimeout(timer);
    return fetch(location.pathname+'?'+a.join('&'),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(t){
      return new Promise(function(done){
        function go(){done(me===seq&&apply(t,same,o.look));}
        if(down)held=go;else go();              /* 누르는 손 밑에서 갈지 않는다 */
      });
    }).then(function(ok){if(me===seq)plan();return ok;},function(){
      if(me===seq)plan();
      if(o.q!==undefined&&me===seq)say('다시 받지 못했다. 앞의 목록이다');
      return false;
    });
  }
  function letgo(){down=false;if(moving){focusRow(moving,true);moving=null;}if(held){var f=held;held=null;setTimeout(f,60);}}      /* 뗀 뒤의 click 이 먼저다 */
  function bare(h){return h.replace(/ open=""/g,'').replace(/ style="[^"]*"/g,'');}
  function part(sel,nu,before){
    var a=one(sel),b=one(sel,nu);
    if(a&&b){if(a.outerHTML!==b.outerHTML)a.replaceWith(b);}
    else if(a)a.remove();
    else if(b)root.insertBefore(b,before());
  }
  function sound(a,b){                          /* 펼친 줄 — 있던 소리는 그대로 두고 곁의 단추만 간다 */
    var x=one('audio',a),y=one('audio',b);
    if(a.innerHTML===b.innerHTML)return;
    if(!x||!y||x.getAttribute('src')!==y.getAttribute('src')){a.innerHTML=b.innerHTML;return;}
    Array.prototype.slice.call(a.children).forEach(function(e){if(e!==x)e.remove();});
    Array.prototype.slice.call(b.children).forEach(function(e){if(e!==y)a.appendChild(e);});
  }
  function patch(a,b){
    if(!one('.th-op',b)){if(a.outerHTML!==b.outerHTML)a.replaceWith(b);return false;}      /* 이슈 행 — 펼치는 것도 듣는 것도 없다 */
    var came=a.dataset.kind!=='text'&&b.dataset.kind==='text',x=one('.th-en',a),y=one('.th-en',b);
    Array.prototype.forEach.call(b.attributes,function(t){if(t.name!=='class'&&a.getAttribute(t.name)!==t.value)a.setAttribute(t.name,t.value);});
    Array.prototype.slice.call(a.attributes).forEach(function(t){if(/^data-/.test(t.name)&&!b.hasAttribute(t.name))a.removeAttribute(t.name);});
    if(b.classList.contains('gone')&&!a.classList.contains('gone'))one('.th-op',a).open=false;      /* 갈 곳을 찾은 주제는 한 줄로 물러선다 */
    ['tidied','gone'].forEach(function(c){a.classList.toggle(c,b.classList.contains(c));});
    ['.th-pk','.th-tm','.th-bd'].forEach(function(s){var p=one(s,a),q=one(s,b);if(p&&q&&bare(p.outerHTML)!==bare(q.outerHTML))p.replaceWith(q);});
    sound(one('.th-pl',a),one('.th-pl',b));
    if(bare(x.innerHTML)!==bare(y.innerHTML)&&!one('.th-mn[open]',a))x.innerHTML=y.innerHTML;      /* 연 메뉴는 다음 번에 */
    return came;
  }
  function key(e){return e.dataset.rid?'r'+e.dataset.rid:e.dataset.g?'g'+e.dataset.g:e.dataset.k?'k'+e.dataset.k
    :e.matches('.th-day')?'d'+(one('input',e)?one('input',e).getAttribute('aria-label'):''):'b'+e.textContent;}
  /* 접힌 「할 일」 줄 — 펴 둔 것은 편 채 둔다. 거르는 말이 걸려 서버가 편 것은 편다 */
  function refold(a,b){
    if(b.open)a.open=true;
    if(one('summary',a).innerHTML!==one('summary',b).innerHTML)one('summary',a).innerHTML=one('summary',b).innerHTML;
  }
  function list(L,N,same){
    var old={},at=L.firstElementChild,came=[];
    Array.prototype.slice.call(L.children).forEach(function(e){old[key(e)]=e;});
    var next=Array.prototype.slice.call(N.children),has={};
    next.forEach(function(e){has[key(e)]=1;});
    Object.keys(old).forEach(function(k){if(!has[k]){if(at===old[k])at=at.nextElementSibling;old[k].remove();}});
    next.forEach(function(e){
      var o=old[key(e)];
      if(!o){
        L.insertBefore(e,at);
        if((e.dataset.rid||e.dataset.g)&&W._keepTab)W._keepTab(e);
        if(same&&e.dataset.rid&&one('.th-new',e))came.push(e);
        return;
      }
      if(o!==at)L.insertBefore(o,at);else at=at.nextElementSibling;
      if(e.dataset.rid){if(patch(o,e))came.push(o);}
      else if(e.dataset.g)came=came.concat(list(o,e,same));
      else if(e.matches('.th-fold'))refold(o,e);
      else if(o.outerHTML!==e.outerHTML)o.replaceWith(e);
    });
    return came;
  }
  function apply(text,same,look){
    var t=D.createElement('template'),nu;
    t.innerHTML=text;nu=t.content.querySelector('[data-th]');
    if(!nu)return false;
    if(!listed()||!nu.hasAttribute('data-reader')){
      if(listed()&&!nu.hasAttribute('data-empty'))return false;      /* 이번에 못 읽었다 — 앞의 목록을 둔다 */
      if(listed()||nu.hasAttribute('data-reader')){save();location.reload();return false;}      /* 첫 녹음이 왔거나 다 지웠다 — 틀이 다르다 */
      if(root.innerHTML!==nu.innerHTML)root.innerHTML=nu.innerHTML;
      root.toggleAttribute('data-empty',nu.hasAttribute('data-empty'));
      return true;
    }
    Object.keys(dead).forEach(function(id){var r=t.content.getElementById(id);if(r)r.remove();});      /* 지우기 앞에 떠난 답이 늦게 왔다 */
    var f=D.activeElement,row=rowOf(f),rid=row&&row.dataset.rid,rs=all('.th-it'),i=rs.indexOf(row),chip=f&&f.matches&&f.matches('.wf-seg [data-view]')?f.dataset.view:null;
    var was=root.dataset.reader,now=nu.dataset.reader,came;
    function top(){return one('.th-tools')||one('[data-th-list]');}      /* 메모 상세에는 도구 줄이 없다 */
    part('.th-note:not(.th-lost)',nu,function(){return one('.th-lost')||top();});
    part('.th-lost',nu,top);
    part('.th-fl',nu,function(){return one('[data-th-list]');});
    part('.wf-seg',nu,function(){return one('.th-tools').firstChild;});
    part('.th-last',nu,function(){return null;});
    part('.th-only',nu,function(){return one('[data-th-list]');});
    part('p.pgl',nu,function(){return one('[data-th-bar]');});
    came=list(one('[data-th-list]'),one('[data-th-list]',nu),same);
    var now2=false;                             /* 고른 채 글이 된 것은 이제 「정리」도 된다 */
    picks.forEach(function(x,id){
      var r=rowAt(id);
      if(!r)return;
      if(unit(id)){if(r.dataset.pick!=='1'&&!nu.hasAttribute('data-broken')){picks.delete(id);now2=true;}return;}      /* 다른 창에서 이슈가 됐다 */
      var k=(x[3]!==0?1:0)!==kind(r);
      if(k||String(x[4]||'')!==(r.dataset.made||'')){if(k)now2=true;picks.set(id,entry(r));}
    });
    root.toggleAttribute('data-broken',nu.hasAttribute('data-broken'));
    if(now2){if(!busy)once='';save();}          /* 「정리」가 읽을 것이 늘었다 — 앞에 보낸 것과 다른 정리다 */
    var who=one('[data-th-who]'),w2=one('[data-th-who]',nu);
    if(who.innerHTML!==w2.innerHTML&&!busy)who.innerHTML=w2.innerHTML;
    Array.prototype.forEach.call(nu.attributes,function(a){
      if(!/^data-/.test(a.name)||(a.name==='data-seen'&&!look)||(a.name==='data-reader'&&busy))return;
      root.setAttribute(a.name,a.value);
    });
    if(was!==now&&!busy&&texts().length){err=moved(was,now)+' 고른 것은 그대로다.';warn=true;told=Date.now();}
    paint();
    if(chip!==null&&!f.isConnected){f=one('.wf-seg [data-view="'+chip+'"]');if(f)f.focus({preventScroll:true});}
    else if(rid&&!f.isConnected){rs=all('.th-it');focusRow(rowAt(rid)||rs[Math.min(i,rs.length-1)],true);}
    if(box){box.defaultValue=root.dataset.q;box._wdFilter.redraw();}      /* 받은 글은 친 것이 아니다 — 당겨서 다시 읽기가 이 칸 탓에 막히지 않는다 */
    came.forEach(function(r){r.classList.add('came');setTimeout(function(){r.classList.remove('came');},1300);});
    if(came.length)seen();
    return true;
  }

  /* ── 본 때 ── */
  function seen(){
    var at=root.dataset.now;
    if(!visible()||!listed()||posted===at||!root.hasAttribute('data-seen'))return;
    posted=at;
    post('/thoughts/seen',{at:at}).catch(function(){posted='';});
  }
  function look(stale){looked=true;if(stale)refresh({look:1}).then(seen);else{seen();plan();}}
  function wake(){
    if(!visible()){hid=hid||Date.now();clearTimeout(timer);return;}
    var gone=hid?Date.now()-hid:0;
    hid=0;
    if(!looked)look(Math.abs(Date.now()/1000-root.dataset.now)>STALE);
    else if(gone>AWAY)look(true);
    else refresh();
  }
  D.addEventListener('visibilitychange',wake);
  D.addEventListener('prerenderingchange',wake);
  W.wdFresh=W.wdFresh||{};
  W.wdFresh.refresh=function(){refresh();};      /* 셸의 다시 받기(뒤로 와 되살아난 문서)도 이 길이다 */

  /* ── 누르기 ── */
  function focusRow(row,quiet){
    var s=row&&one('.th-op>summary,.th-hit',row);
    if(!s)return;
    s.focus({preventScroll:true});
    if(!quiet)row.scrollIntoView({block:'nearest'});
  }
  function flash(b,ok){                         /* 누른 단추가 답한다. 시트에서 눌러 단추가 안 보이면 알림으로 말한다 */
    var t=ok?'복사했다':'복사하지 못했다';
    if(!b.getClientRects().length){say(t);return;}
    var was=b.__was||(b.__was=b.innerHTML),i=one('.msr',b);
    if(!i)b.textContent=t;
    else{i.textContent=ok?'check':'warning_amber';if(b.matches('.mi'))b.lastChild.nodeValue=t;}
    b.setAttribute('aria-label',t);
    clearTimeout(b.__t);
    b.__t=setTimeout(function(){
      var m=b.closest('details.rowmenu');
      b.innerHTML=was;
      if(b.matches('.th-ib'))b.setAttribute('aria-label','글 복사');else b.removeAttribute('aria-label');
      if(m&&m.open){m.open=false;one('summary',m).focus({preventScroll:true});}
    },1200);
  }
  function copy(text,b){
    function old(){
      var a=D.createElement('textarea'),ok=false;
      a.value=text;a.style.cssText='position:fixed;opacity:0';
      D.body.appendChild(a);a.select();
      try{ok=D.execCommand('copy');}catch(_){}
      a.remove();b.focus({preventScroll:true});flash(b,ok);
    }
    if(navigator.clipboard&&W.isSecureContext)navigator.clipboard.writeText(text).then(function(){flash(b,true);},old);else old();
  }
  function act(b){
    var row=rowOf(b),a=b.dataset.do,m=b.closest('details.rowmenu');
    if(a==='copy')return copy(['.th-ti','.th-tx'].map(function(s){var e=one(s,row);return e?e.textContent:'';}).filter(Boolean).join('\n'),b);
    if(a==='issue')return issue([row.dataset.rid],b);
    if(a==='issueall')return issue(units(),b);
    if(a==='off'||a==='on'){if(m)m.open=false;return aside([row.dataset.rid],a==='on',b);}
    if(a==='offall')return aside(Array.from(picks.keys()),false,b);
    if(a==='pick'){if(m)m.open=false;mode=true;put(row,true);anchor=row.dataset.rid;return changed();}
    if(a==='mode'){if(root.dataset.view==='issue')return;mode=true;return paint();}      /* 이슈 행은 고를 것이 아니다 */
    if(a==='stop')return stop();
    if(a==='go')return press();
    if(a==='wipe')return wipe();
    if(a==='reload')return refresh();
  }
  /* 폰에서 고르는 동안은 행 전체가 누르는 자리다 — 펼침과 링크보다 먼저 받는다. 고를 수 없는 행(이슈, 이미 간 주제)의 링크는 그대로 간다 */
  root.addEventListener('click',function(e){
    var r=rowOf(e.target);
    if(!r||!root.classList.contains('pick')||!phone()||e.target.closest('.th-pk,[data-do],.th-mn,audio')||r.dataset.pick!=='1'&&e.target.closest('a[href]'))return;
    e.preventDefault();e.stopPropagation();toggle(r);
  },true);
  root.addEventListener('click',function(e){
    var t=e.target,b=t.closest('[data-do]'),c=t.closest('[data-copy]'),r=rowOf(t);
    if(c)return copy(c.dataset.copy,c);
    if(b)return b.type==='submit'?undefined:act(b);
    if(t.matches('[data-th-day]')){
      var on=t.checked;
      days(t).forEach(function(x){if(on)picks.set(x[0],x);else picks.delete(x[0]);});
      return changed();
    }
    if(!r)return;
    if(t.matches('input[name=pick]')){
      if(e.shiftKey&&anchor)range(r,t.checked);else{put(r,t.checked);changed();}
      anchor=r.dataset.rid;return;
    }
    /* 덮은 자리 위의 글(펼친 행의 글, 메모 상세의 글)을 누르면 펼침 머리를 대신 누른다. 글을 긁거나 두 번 눌러 낱말을 고르는 것은 펴기도 접기도 아니다 */
    if(t.closest('.th-bd')&&!t.closest('a')&&one('.th-op',r)&&!e.defaultPrevented){
      var was=one('.th-op',r).open,flip=function(){if(!String(getSelection())&&one('.th-op',r).open===was)one('.th-op>summary',r).click();};
      clearTimeout(r.__flip);
      if(e.pointerType==='touch'||!was&&e.detail<2)flip();else if(e.detail<2)r.__flip=setTimeout(flip,250);      /* 접기만 두 번째 누름을 기다린다 */
    }
  });
  root.addEventListener('mousedown',function(e){if(e.shiftKey&&e.target.closest('.th-pk'))e.preventDefault();});      /* 사이까지 고를 때 글이 긁히지 않게 */
  /* 오른쪽 단추는 세지 않는다 — 메뉴가 뗌을 삼키면 다시 받기가 다음 누름까지 선다. 놓친 뗌은 단추 없이 움직이는 것으로 안다 */
  D.addEventListener('pointerdown',function(e){if(!e.button)down=true;},true);
  D.addEventListener('pointermove',function(e){if(down&&!e.buttons)letgo();},true);
  D.addEventListener('click',function(){if(!touched){touched=true;if(one('[data-th-bar]'))hold();}},true);
  ['pointerup','pointercancel'].forEach(function(n){D.addEventListener(n,letgo,true);});
  D.addEventListener('dragend',letgo,true);

  /* 다시 옮기기와 지우기 — 폼을 그 자리에서 보낸다. 묻는 창은 폼의 `onsubmit` 이 먼저 띄운다 */
  root.addEventListener('submit',function(e){
    var f=e.target,r=rowOf(f),del=/\/delete$/.test(f.getAttribute('action')),rid=r&&r.dataset.rid;
    if(e.defaultPrevented||!r)return;
    e.preventDefault();
    try{sessionStorage.removeItem('esq:sy');sessionStorage.removeItem('esq:fk');}catch(_){}      /* 쪽을 안 떠난다 — 제출이 적은 되돌아올 자리를 걷는다 */
    if(f.__busy)return;
    f.__busy=1;
    var m=one('.th-mn',r);m.open=false;
    fetch(f.action,{method:'POST',credentials:'same-origin',cache:'no-store',body:new URLSearchParams(new FormData(f))}).then(function(x){
      if(!x.ok||!x.redirected||(W.wdKeep&&W.wdKeep.pure.away(x.url)))throw new Error(x.status);
      if(!del)return refresh();
      var rs=all('.th-it'),i=rs.indexOf(rowAt(rid)),mine=!D.activeElement||D.activeElement===D.body||rs[i]&&rs[i].contains(D.activeElement);
      dead[rid]=1;
      if(picks.delete(rid))changed();
      if(rs[i])rs[i].remove();
      if(mine&&!phone())focusRow(rs[i+1]||rs[i-1]);
      return refresh();
    }).catch(function(){say(del?'지우지 못했다. 녹음은 그대로다':'다시 옮기기를 보내지 못했다');}).then(function(){f.__busy=0;});
  });

  /* 소리는 한 번에 하나이고, 접으면 멈춘다 */
  root.addEventListener('play',function(e){all('audio').forEach(function(a){if(a!==e.target)a.pause();});},true);
  root.addEventListener('toggle',function(e){var d=e.target;if(d.matches('.th-op')&&!d.open)all('audio',d).forEach(function(a){a.pause();});},true);

  /* ── 키보드 ── 행 옮기기·행 메뉴·필터는 키 층(web/keys.js)이 한다. 초점은 행이 아니라 그 행의 펼침 머리에 둔다 — Enter 가 펼치고 화면
     낭독기가 펼침을 읽는다 */
  root.addEventListener('focusin',function(e){
    var r=rowOf(e.target);
    if(r)last=r.dataset.rid;
    if(e.target===r){if(down)moving=r;else focusRow(r,true);}      /* 누르는 사이에 옮기면 글이 안 긁힌다 — 뗀 뒤에 옮긴다 */
  });
  function over(){
    var B=W._kb0;
    return B.layered?B.layered():!!D.querySelector('dialog[open],details.rowmenu[open],html.sw-open,.sheet.on');
  }
  W.addEventListener('keydown',function(e){
    var B=W._kb0,t=e.target,h=D.body.classList,r,rs,n;
    if(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||!B||B.isEdit(t)||h.contains('hk-g')||h.contains('hinting')||over())return;
    if(t.closest&&t.closest('.niw'))return;      /* 새 이슈 창 안에서 누른 키는 그 창의 것이다 — Esc 는 창을 닫는다 */
    if(e.key==='Escape'){if((mode||picks.size||err)&&!busy&&B.takeEsc(e))stop();return;}
    /* 「정리」는 누름마다 손을 떼야 한다 — Enter 를 누르고 있으면 자동 반복이 방금 바뀐 계정을 못 본 채 한 번 더 누른다 */
    if(e.repeat&&e.key==='Enter'&&t.closest('[data-do=go]')){e.preventDefault();return;}
    r=rowOf(t);
    if(e.key===' '&&r&&t.matches('.th-op>summary,.th-hit')){e.preventDefault();if(!e.repeat)toggle(r);return;}
    if(e.shiftKey&&r&&(e.key==='ArrowUp'||e.key==='ArrowDown')){
      e.preventDefault();
      rs=shown();n=rs[rs.indexOf(r)+(e.key==='ArrowDown'?1:-1)];
      put(r,true);put(n,true);anchor=(n||r).dataset.rid;changed();
      if(n)focusRow(n);
      return;
    }
    if(e.shiftKey||!D.documentElement.classList.contains('hkon')||!picks.size)return;
    n=B.ch(e)==='c'?one('[data-do=go]'):B.ch(e)==='i'?one('[data-do=issueall]'):null;
    if(n&&!n.hidden){e.preventDefault();n.focus();}
  },true);

  /* ── 폰의 시트 ── 펼친 행에는 ⋯ 가 있고, 거기서 길게 누르기는 글을 고르는 손짓이라 뺀다 */
  if(W.esqSwipe)W.esqSwipe.detail('#th:not(.pick)','.th-it:not(.th-i,:has(>.th-op[open]))',{tap:'hold',key:'data-rid',lines:'1',title:'.th-tm>b,.th-ti',
    menu:'.th-again,.th-mn .rmenu>:not(.th-no),.th-m:not(.run),.th-is[href],.th-off>.th-lk,.th-u .th-pl>*,.th-u>.th-en>.th-lk',open:function(sheet,row){
      var L=sheet.querySelector('.sd-lines'),h=sheet.querySelector('.sd-t'),p=D.createElement('p');
      h.textContent=one('.th-op>summary',row).getAttribute('aria-label').replace(/ 녹음$/,'');
      p.className='sd-m th-sd';p.textContent=(one('.th-tx',row)||one('.th-sr',row)||{textContent:''}).textContent.replace(/^\s*[-*+]\s+/gm,'');
      L.parentNode.insertBefore(p,L);
      if(row.dataset.kind==='wait'&&one('.th-mn .th-no',row)){p=D.createElement('p');p.className='sd-m';p.textContent=one('.th-mn .th-no',row).textContent;L.appendChild(p);}
      function line(s){return L.querySelector(s)&&L.querySelector(s).closest('[data-sd]');}
      var again=line('[data-do=again]'),pick=line('[data-do=pick]'),text=line('[data-do=copy]'),del=line('[data-do=del]'),off=line('[data-do=off]'),on=line('[data-do=on]'),mk=line('[data-do=issue]');
      function ic(x,name){if(x&&!x.querySelector('.msr'))(x.matches('button,a')?x:x.querySelector('button,a')).insertAdjacentHTML('afterbegin','<span class="msr" aria-hidden="true">'+name+'</span>');}
      ic(mk,'add_task');ic(on,'undo');ic(text,'content_copy');ic(off,'inventory_2');
      if(again)again.querySelector('button').insertAdjacentHTML('afterbegin','<span class="msr" aria-hidden="true">replay</span>');
      var memos=Array.prototype.slice.call(L.querySelectorAll('a[data-sd]'));
      memos.forEach(function(a){                /* 갈 곳을 말로 적는다 — 이슈 번호 · 메모 제목 */
        var i=a.querySelector('b'),s=a.querySelector('span:last-child');
        if(i)i.insertAdjacentText('beforebegin','이슈 열기 · ');
        else if(a.querySelector('.msr'))s.insertAdjacentText('afterbegin','메모 열기 · ');
        else ic(a,'sticky_note_2');
      });
      if(del)del.classList.add('sd-danger');
      [mk,on,pick,again,text].concat(memos,[off,del]).forEach(function(x){if(x)L.appendChild(x);});
    }});

  /* ── 필터 칸 ── 치는 대로 서버가 거른다. 폰에서는 접혀 있고 하단 「검색」·＋ 「필터 칸」·`f` 가 편다(web/issuefind.js 와 같은 손잡이) */
  box=one('[data-wd-filter]');
  if(box&&W.wdFilter){
    var line=box.closest('[data-wf-fold]'),fold=function(open){all('.th-tools [data-wf-fold]').forEach(function(e){e.setAttribute('data-wf-fold',open?'open':'closed');});};      /* 줄은 폼과 그 안의 칸 두 겹이다 — 하나만 펴면 바깥이 감춘 채다(이슈 #20838) */
    W.wdFilter.mount(box,{
      apply:function(q){return {n:+root.dataset.total||0,more:(root.dataset.q||'')!==q};},
      server:function(q){return refresh({q:q});},
      url:function(q){
        var u=W.wdFilter.withQ(location.pathname+location.search,q);
        return q===(root.dataset.q||'')?u:u.replace(/([?&])(page|at)=[^&]*(?=&|$)/g,'$1').replace(/\?&+/,'?').replace(/&{2,}/g,'&').replace(/[?&]$/,'');
      },
      zero:function(){return null;},
      /* Enter — 걸린 첫 행으로. 없으면 셸이 통합 검색을 연다 */
      top:function(q){
        return box._wdFilter.flush().then(function(){
          var r=one('.th-it');
          if(box._wdFilter.q()!==q)return false;
          if(!r)return null;
          if(phone())box.blur();else focusRow(r);
          return false;
        });
      }
    });
    if(box.value.trim())fold(true);
    W._wfUnfold=function(t){if(t===box)fold(true);};
    W._wfFold=function(t){if(t===box&&!box.value.trim())fold(false);};
    line.addEventListener('click',function(e){
      if(!e.target.closest('[data-wd-fclear],[data-wf-fclose]')||box.value.trim()||!phone())return;
      box.blur();fold(false);
    });
  }

  /* ── `#<rid>` 착지 ── 뒤로 와 선 문서는 보던 자리를 그대로 둔다 */
  function land(first){
    var id=location.hash.slice(1),r=rowAt(id),nav=null;
    if(!/^[0-9a-f]{32}$/.test(id)||!listed())return;
    if(!r){
      /* 다른 쪽에 있거나 필터에 가렸다. 이미 그 주소로 왔는데 없으면 지운 것이다 — 조용히 목록 */
      if(new URLSearchParams(location.search).get('at')!==id)location.replace(BASE+'/thoughts?at='+id+'#'+id);
      return;
    }
    try{nav=performance.getEntriesByType('navigation')[0];}catch(_){}
    if(first&&nav&&nav.type!=='navigate')return;
    one('.th-op',r).open=true;
    r.scrollIntoView({block:'center'});
    if(!phone())focusRow(r,true);
  }
  W.addEventListener('hashchange',function(){land(false);});

  /* 셸 번들(`wdKeep`)은 본문 뒤에 실린다 — 남긴 것을 되살리는 일은 문서를 다 읽은 뒤다 */
  function boot(){
    var S=W.wdKeep;
    if(S){
      if(!picks.size)load(S.get(NAME));
      S.own(root,true);
      S.on(NAME,function(k){if(!busy){load(k);if(!picks.size)mode=false;paint();}});      /* 다른 창에서 고르거나 정리했다 */
    }
    paint();land(true);wake();
  }
  matchMedia(W.esqSwipe?W.esqSwipe.PHONE:'(pointer:coarse)').addEventListener('change',paint);
  if(D.readyState==='loading')D.addEventListener('DOMContentLoaded',boot);else boot();
})();
