(function(){
  /* 결정 판 클라이언트(이슈 #2349 Task 5, 판단 26·38·39·53·54·55·80·81·82·83·85) — 서버 함수 `decision_panel.render` 가 행의 숨은
     `.rp-info` 안에 지은 폼(`form.dp`)을 읽어 주 단추의 글·잠금, 「보낼 답」 줄을 고치고, 주 동작이 눌리면 고른 값을 POST 목록으로
     바꿔 공통 엔진의 유예(`esqSwipe.defer` — 10초·남은 초 토스트·떠나면 beacon)로 보낸다. 행은 유예 동안 접지 않고 머리에
     「답함 · 보내는 중」 표지를 달며, 저장되면 「저장됨 HH:MM」을 2초 보인 뒤 접는다(이슈 #20004 설계 2.6, web/fresh.js `mark`).
     판의 폼은 복제본이다(데스크톱 오른쪽 판 `.rp-panel`, 폰 상세 시트 `.sheet`). 판·시트의 주 단추는 행의 원래 `[data-dp-go]` 를
     누르게 되어 있어(web/rowpanel.js `run`, web/swipe.js 시트 동작) 보내기는 **원래 단추**의 누름에서 시작하고, 값은
     누른 단추가 선 그 폼에서 **누른 순간** 뜬다(`snap`, 이슈 #20683). 원본은 목록이 다시 오면 결정 목록과 미리 켠 제안이 달라져, 거기서
     읽으면 판이 보여 주지 않은 답이 나간다. 단추의 글과 잠금도 저마다 제가 선 폼의 상태다 — 원본의 잠금은 누름을 넘기기 직전에 푼다.
     이슈 화면(#2344 판 4)은 원본 뿌리가 `.rp-row` 가 아니라 `[data-dp-root]` 다 — 데스크톱 패널의 결정 자리는 그 자체가 원본(복제
     없음)이라 거기 주 단추를 바로 받고, 받아지면 그 자리를 2초 뒤 접고 `window._wfAnswered(뿌리)`(web/flow.js)로 패널과
     목록을 다시 받는다. 폰 시트의 원본이 될 이슈 행도 같은 표식을 달면 지금 쪽 행과 같은 길(시트 주 단추 → 원본 누름)을 탄다.
     밀어 두지 않은 결정이 둘 이상이면 판 머리의 「제안대로 n건 고르기」가 빈 물음을 제안으로 채우고 「보낼 답」으로 굴린다 — 고르기만
     하고 보내지 않는다(이슈 #20056 판단 14·32). 채운 물음은 `data-filled` 표식을 달아 「채운 n건 비우기」가 그것만 비운다.
     고른 보기·글·붙인 파일은 `esqDecSend.draft`(web/decsend.js, 이슈 #20683)에 적고 거기서 되살린다 — 대화 카드·폰 「공유」와 같은 초안 하나다.
     사람이 고른 것과 쓴 글은 같은 결정의 모든 폼에 함께 선다. 안 만진 결정은 폼마다 제 처음 상태라 서로 다를 수 있다.
     순수 함수 `label`·`posts`·`state`·`fills`·`headLabel` 은 `window.esqDecPanel` 로 내놓는다(tests/test_decpanel_js.py 가 node 위에서 부른다). */
  if(window.esqDecPanel)return;

  /* ── 순수 함수 ── */
  /* 채울 칸과 일괄 단추 글, 글·파일이 가는 갈래와 나가는 칸은 대화 결정 카드와 같은 규칙이라 보내기 공용(web/decsend.js — 이 파일보다 먼저 싣는다)에 있다 */
  var fills=window.esqDecSend.fills,headLabel=window.esqDecSend.headLabel,complete=window.esqDecSend.complete;
  function get(entries,name){
    for(var i=0;i<entries.length;i++)if(entries[i][0]===name)return String(entries[i][1]);
    return null;
  }
  /* 그 결정에 덧붙인 글 — 결정이 여럿이면 결정마다 `d<id>_note`, 하나면 `note` 다(이슈 #20683) */
  function noteOf(entries,did){var v=get(entries,'d'+did+'_note');return ((v===null?get(entries,'note'):v)||'').trim();}
  /* 결정 블록 하나의 상태 — m: 블록 메타 {did, kind 'bundle'|'opt'|'free', sug(제안 값 — 묶음 '0,1'|번호|'', 서버 `data-sug`),
     sq(현 상태 유지 번호|''), nq(물음 수), parked(밀어 둠)}, entries: 폼 값 [[이름, 값]…]. 제안은 미리 고른 칸이 아니라 `sug` 에서
     읽는다 — 결정이 여럿이면 아무것도 미리 고르지 않는다(이슈 #20056 판단 8) */
  function state(m,entries){
    var did=m.did,kind=m.kind,n=+m.nq||1,sug=String(m.sug==null?'':m.sug),sugs=sug.split(','),p='d'+did+'_';
    var sqv=m.sq?get(entries,p+'sq'):null;
    /* imgs·failed·sending — 그 블록에 붙인 그림 수와 그림 답의 실패·올리는 중(이슈 #2403 판 2, 메타가 싣는다) */
    var s={kind:kind,n:n,picked:0,changed:false,sq:!!sqv,sqv:sqv||'',text:false,prop:sug!=='',propv:sug,fields:{},
           imgs:+m.imgs||0,got:m.got||'',failed:!!m.failed,sending:!!m.sending,reading:!!m.reading,over:!!m.over};
    var note=noteOf(entries,did);
    if(kind==='bundle'){
      for(var i=0;i<n;i++){
        var v=get(entries,p+'b'+i);if(v===null||v==='')continue;
        s.picked++;s.fields['b'+i]=v;
        if(sugs[i]!==v)s.changed=true;
      }
      window.esqDecSend.foldState(s,m.asks,m.sets,!!note||s.imgs>0);
    }else if(kind==='opt'){
      var o=get(entries,p+'opt');
      if(o){s.picked=1;s.fields.opt=o;if(sug!==o)s.changed=true;}
      /* 승인 카드의 「고칠 곳을 적는다」(이슈 #20611, m.fix) — 「글 덧붙이기」 글이나 파일이 없으면 아직 고르는 중이다(deccard.js `pick`) */
      if(o&&m.fix&&o===m.fix&&!note&&!s.imgs){s.need=true;s.picked=0;}
    }else{
      var t=(get(entries,p+'text')||'').trim();s.text=!!t;s.fields.text=t;
    }
    /* note: 이 결정의 글 — 자유 글 결정은 답 칸의 글과 덧붙인 글을 잇는다. mode: 그 글과 파일이 가는 갈래, instead: 보기 대신 글·파일만 나간다 */
    s.note=kind==='free'?[s.fields.text,note].filter(Boolean).join(' — '):note;
    s.mode=window.esqDecSend.modeOf(s,{chosen:m.mode,touched:m.touched});
    s.instead=s.mode==='free'&&(!!s.note||s.imgs>0);
    return s;
  }
  /* 나갈 답이 있나 — 글이나 파일이 있으면 보기를 덜 골랐어도 그것이 답이다(대화 카드와 같다) */
  function done(b){return b.imgs>0||b.instead||complete(b)||(b.kind==='free'&&!!b.text);}
  /* 제안 그대로 — 제안이 현 상태 유지면 그 상자가 켜진 것이 제안 그대로다(리뷰 I1). 글이나 그림을 덧붙인 블록은 제안 그대로가 아니다 */
  function same(b){
    if(!done(b)||!b.prop||b.imgs>0||b.instead||b.note)return false;
    if(b.sq)return b.sqv!==''&&b.sqv===b.propv;
    return b.kind!=='free'&&!b.changed;
  }
  /* 주 단추 글·잠금(판단 53·81·82) — 서버 `decision_panel.go_label` 과 같은 규칙 */
  function label(blocks){
    /* 그림 답이 올라가는 중이면 잠그고, 그림 답이 실패했으면 같은 단추가 「다시 보내기」다(판단 21 — 같은 일의 단추를 둘 두지 않는다) */
    if(blocks.some(function(b){return b.sending;}))return {text:'보내는 중',disabled:true};
    /* 다른 창에서 붙인 파일을 아직 읽는 중 — 지금 보내면 파일 없이 나간다(이슈 #20683) */
    if(blocks.some(function(b){return b.reading;}))return {text:'붙인 파일을 읽는 중',disabled:true};
    /* 그림 상한을 넘은 블록이 있으면 잠근다(판단 23 = 2회차 판단 12 — 막는 줄은 그 블록 그림 줄 맨 위, 고른 그림은 남는다) */
    if(blocks.some(function(b){return b.over&&b.imgs>0;}))return {text:'파일 상한을 넘었다',disabled:true};
    if(blocks.some(function(b){return b.failed&&b.imgs>0;}))return {text:'다시 보내기',disabled:false};
    if(blocks.length===1){
      var b=blocks[0];
      if(b.instead&&(b.kind!=='free'||b.imgs>0))return {text:'글·파일로 답하기',disabled:false};
      if(b.sq)return {text:'현 상태 유지로 답하기',disabled:false};
      if(b.need)return {text:'고칠 곳을 적는다',disabled:true};
      if(b.fold){var fl=window.esqDecSend.foldLabel(b);return {text:fl.t,disabled:fl.off};}
      if(b.imgs>0)return {text:'고른 대로 답하기'+(b.n>1?' (물음 '+b.n+')':''),disabled:false};
      if(b.kind==='free')return {text:'답 보내기',disabled:!b.text};
      if(b.picked<b.n)return {text:'물음 '+b.n+'개 중 '+b.picked+'개 골랐다',disabled:true};
      return {text:(same(b)?'제안대로 답하기':'고른 대로 답하기')+(b.n>1?' (물음 '+b.n+')':''),disabled:false};
    }
    var n=blocks.length,m=blocks.filter(done).length;
    if(m<n)return {text:'답하기 (결정 '+n+' 중 '+m+')',disabled:m===0};
    return {text:(blocks.every(same)?'제안대로 답하기':'고른 대로 답하기')+' (결정 '+n+')',disabled:false};
  }
  function enc(pairs){return pairs.map(function(kv){return encodeURIComponent(kv[0])+'='+encodeURIComponent(kv[1]);}).join('&');}
  /* 요청 하나의 본문 상한 — 떠날 때 내는 beacon 과 keepalive 가 64KB 를 넘으면 브라우저가 버린다(web/swipe.js `small` 과 같은 값) */
  var MAX_BODY=60000;
  /* 폼 값 → POST 목록 [{action, data(urlencoded 글), dids}]. 다 된 결정만. 그림 없는 답은 몇 건이든 `answers` 요청 하나다(이슈 #20056
     판단 26) — 결정마다 `d=<id>` 와 `d<id>_<칸>`. 서버는 열린 결정에만 답하고 세션에는 끝에 한 번 알린다. 본문이 상한을 넘을 때만
     결정 단위로 나눈다(답을 잃지 않는 것이 한 번에 전하는 것보다 먼저다). `dids` 는 그 POST 가 답하는 결정 id 들이다 — 일부만
     받아졌을 때 받아진 결정을 다시 보내지 않게(리뷰 I2) */
  function posts(meta,entries,token,iid,back,WDB){
    WDB=WDB||'';   /* 주소 접두(window.WD_BASE) */
    var head=enc([['token',token],['back',back]]),imgs=[],out=[],cur=null;
    meta.forEach(function(m){
      var s=state(m,entries);if(!done(s))return;
      /* 그림이 붙은 블록(이슈 #2403 판 2) — 늘 그 결정의 answer 하나, `img:true` 표시(부르는 쪽이 그림 파트를 붙여 XHR 로 바로
         보낸다 — 유예·beacon 을 타지 않는다). `back` 은 싣지 않는다 — 서버가 결정 화면으로 돌려보내야 받아짐을 읽는다
         (web/decsend.js) */
      var f=window.esqDecSend.fields(s,{mode:s.mode,text:s.note,imgs:s.imgs});
      if(s.imgs>0){
        var q=[['token',token]].concat(f);
        imgs.push({action:WDB+'/decisions/'+m.did+'/answer',data:enc(q),dids:[+m.did],img:true});
        return;
      }
      var one='&'+enc([['d',m.did]].concat(f.map(function(kv){return ['d'+m.did+'_'+kv[0],kv[1]];})));
      if(!cur||cur.data.length+one.length>=MAX_BODY){
        cur={action:WDB+'/issues/'+[iid,'decisions','answers'].join('/'),data:head,dids:[]};out.push(cur);
      }
      cur.data+=one;cur.dids.push(+m.did);
    });
    return out.concat(imgs);
  }
  window.esqDecPanel={label:label,posts:posts,state:state,fills:fills,headLabel:headLabel};

  /* ── DOM 연결(문서 위임 — 원본·판·시트 어디서나) ── */
  var live={};   /* 결정 열쇠(data-dkey) → 사람이 마지막으로 만진 폼 */
  var gone={};   /* 결정 id → 1 — 받아진 보내기의 결정(일부만 받아진 것도, 리뷰 I2) */
  /* 결정 id → 1 — 10초 유예 중이거나 POST 가 아직 오가는 결정. 그 사이 같은 결정이 다시 답할 수 있는 꼴로 서도(데스크톱 패널을
     다시 받음, 폰 거르기 칸이 목록을 갈아 접힌 행이 열린 새 행으로) 두 번째 누름이 POST 를 또 보내지 않게 한다 — 그림 답이 가는
     `handle_answer` 는 열린 결정인지 보지 않아 덮어쓰고, 그림 없는 답이 가는 `answers` 는 둘째를 거절해 다 받아졌는데 「받지 않은 답이
     있다」고 말한다. 되돌리기·거절이면 풀고, 받아지면 gone 으로 */
  var flying={};
  /* 붙인 파일(이슈 #2403 판 2) — 결정 id → {imgs:[{file,url,fresh}], msg, failed, stopped, sending, pic, unread(못 읽은 파일이 기기에 있다)}. 폼이 아니라 결정에 매단다 —
     복제본은 고른 파일을 복제하지 않고 판은 다시 그려지지만 결정의 파일은 하나다. 파일은 기기의 초안에도 있어(이슈 #20683, `pic` 은 그 표)
     다시 연 판과 대화 카드에도 붙는다 */
  var PICS={};
  function refetchTodo(){if(window.nxRefetch)window.nxRefetch(document.querySelector('.nw-todo[data-src]'));}
  /* 입력 표지(이슈 #20004 설계 2.6) — web/fresh.js 의 window.wdFresh(mark·pendPut·pendDone). 셸 번들이 이 파일 뒤에 실리니
     부를 때마다 찾는다. 없으면(셸 밖 시험 쪽) 표지 없이 보낸다 */
  function fr(name,a,b,c){var F=window.wdFresh;if(F&&typeof F[name]==='function'){try{F[name](a,b,c);}catch(x){}}}
  var FAIL='못 보냈다 — 다시 눌러 주세요',SAVED_MS=2000;
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function cssv(v){return window.CSS&&CSS.escape?CSS.escape(v):v;}
  function metaOf(form){
    return [].map.call(form.querySelectorAll('fieldset.dp-d'),function(f){
      var did=f.getAttribute('data-did'),q=PICS[did],X=window.esqDecSend;
      return {did:did,fix:f.getAttribute('data-fix')||'',kind:f.getAttribute('data-kind'),sug:f.getAttribute('data-sug')||'',sq:f.getAttribute('data-sq')||'',
              nq:+f.getAttribute('data-nq')||1,parked:f.hasAttribute('data-parked'),el:f,asks:f.getAttribute('data-asks')||'',sets:X&&X.foldSets(f),
              imgs:q?q.imgs.length:0,got:q&&X?X.gotText(pfiles(q)):'',failed:!!(q&&q.failed),sending:!!q&&held(q),reading:locked(did),unread:!!(q&&q.unread),mode:f.getAttribute('data-mode')||'',touched:f.hasAttribute('data-touched'),
              over:!!(q&&q.imgs.length&&X&&X.overText(pfiles(q),X.limitsOf(f.querySelector('[data-dp-tray]'))))};
    });
  }
  /* 올리는 중이거나, 함께 보낸 앞 답이 끝나기를 기다린다 — 그 답은 이미 떠 두어 지금 고친 것이 나가지 않는다 */
  function held(q){return !!(q.sending||q.wait);}
  function entriesOf(form){var out=[];try{new FormData(form).forEach(function(v,k){out.push([k,String(v)]);});}catch(x){}return out;}
  /* 원본 뿌리 — 판(폼 + 주 단추)을 원본으로 품은 자리. 지금 쪽 행 `.rp-row`, 또는 `[data-dp-root]` 를 단 다른 자리(이슈 화면
     데스크톱 패널의 결정 자리 — 이슈 #2344 판 4, flow_view `_panel_decisions`. 폰 시트의 원본이 될 이슈 행도 이 표식을 단다).
     복제본(판 `.rp-panel`, 시트 `.sheet`) 안에 든 것은 뿌리가 아니다 — 시트의 주 단추는 셸이 원본을 누르게 한다 */
  var ROOT='.rp-row,[data-dp-root]';
  function rootOf(el){var r=el&&el.closest?el.closest(ROOT):null;return r&&!r.closest('.sheet,.rp-panel')?r:null;}
  function original(key){
    var k=cssv(key),bs=document.querySelectorAll('.rp-row [data-dp-go][data-dkey="'+k+'"],[data-dp-root] [data-dp-go][data-dkey="'+k+'"]');
    for(var i=0;i<bs.length;i++){var r=rootOf(bs[i]);if(r)return r;}
    return null;
  }
  function formsOf(key){return [].slice.call(document.querySelectorAll('form.dp[data-dkey="'+cssv(key)+'"]'));}
  /* 사람이 만진 폼이 아직 보이나 — 닫힌 시트와 판은 다음에 열 때까지 옛 폼을 품고 있다. 그 폼은 결정이 더 생긴 것도 모른다 */
  function alive(f){
    if(!f||!f.isConnected)return false;
    var b=f.closest('.sheet,.rp-panel');
    return !b||(b.matches('.sheet')?b.classList.contains('on'):!b.hidden);
  }
  /* 그 주 단추가 선 판(시트·판·원본)의 폼 — 단추는 이 폼만 말하고 이 폼만 보낸다 */
  function boxForm(go){
    var b=go.closest('.sheet,.rp-panel')||rootOf(go);
    return b?b.querySelector('form.dp[data-dkey="'+cssv(go.getAttribute('data-dkey')||'')+'"]'):null;
  }
  /* 이 폼에는 있는데 새로 온 목록에는 없는 결정들 — 다른 곳에서 답했다. 판·시트는 목록 행을 베낀 것이라 행이 늘 더 새것이다. 폼이 원본이면
     (데스크톱 판) 더 뒤에 청한 목록만 믿고, 그 목록이 모르는 새 결정(번호가 더 크다)은 세지 않는다 — 콘솔이 미리 지어 둔 목록일 수 있다 */
  function answered(form){
    var mine=!!rootOf(form),best=null,t=mine?asked(form):-1;
    formsOf(form.getAttribute('data-dkey')||'').forEach(function(f){if(f!==form&&rootOf(f)&&asked(f)>t){best=f;t=asked(f);}});
    if(!best)return [];
    var have=didsOf(best),top=Math.max.apply(null,have.map(Number));
    return didsOf(form).filter(function(d){return have.indexOf(d)<0&&!gone[+d]&&!flying[+d]&&(!mine||+d<top);});
  }
  /* off: 다른 곳에서 답한 결정들 */
  function look(form){
    var meta=metaOf(form),en=entriesOf(form);
    return {meta:meta,en:en,blocks:meta.map(function(m){return state(m,en);}),off:answered(form)};
  }
  /* 주 단추 — 받아진 결정과 다른 곳에서 답한 결정은 세지 않는다(「보낼 답」 줄과 같은 수) */
  function labelOf(L){
    var l=L.blocks.filter(function(b,i){return !gone[+L.meta[i].did]&&L.off.indexOf(L.meta[i].did)<0;});
    return label(l.length?l:L.blocks);
  }
  /* 결정의 제목 — 흐름 판의 머리에는 「결정 — 」이 앞에 붙는다(decision_panel.py) */
  function titleOf(m){
    var t=m.el.querySelector('.dp-dt'),x=t?t.textContent.trim():'';
    return m.el.closest('form.dp[data-flow]')?x.replace(/^결정 — /,''):x;
  }
  /* 한 결정의 답 — 고른 보기 머리를 굵게 */
  function gotOf(m,b,many){
    var heads=[];
    if(b.sq){var c=m.el.querySelector('input[name="d'+m.did+'_sq"]');heads.push(c?c.getAttribute('data-head')||'':'');}
    else if(m.kind==='free'){if(b.text)heads.push(b.fields.text);}
    else [].forEach.call(m.el.querySelectorAll('input[type=radio]'),function(r){if(r.checked&&!r.closest('[data-sfold]'))heads.push(r.getAttribute('data-head')||'');});
    var got=heads.length?heads.map(function(h){return '<b>'+esc(h)+'</b>';}).join(' · '):'고른 보기 없음';
    if(b.fold&&b.picked===b.n)got+=' · '+window.esqDecSend.foldSay(b.fold.chg);
    if(b.need&&!many)got+=' — 고칠 곳을 적어야 나간다';
    /* 그림이 붙은 블록 — 「보기 대신」이면 고른 보기 대신 글·파일, 「덧붙임」이면 고른 보기에 붙인 것(`b.got` — 「그림 n장 · 파일 m개」)을 덧붙인다 */
    if(b.imgs>0)got=(b.instead?'<b>글·파일</b>':got)+' · '+b.got;
    else if(b.instead)got='<b>'+esc(b.note)+'</b>';
    if(m.unread)got+=' · 못 읽은 파일은 빠진다';
    return got;
  }
  /* 「보낼 답」 줄. 결정이 여럿이면 「보낼 답 n건」 아래 나갈 결정마다 「제목: 답」, 끝에 안 나가는 결정의 제목
     (서버 `_send` 와 같은 꼴, 이슈 #20056 판단 32). 방금 보낸 결정(gone)은 판을 다시 받기 전이라도 어느 쪽에도 적지 않는다 */
  function sendLine(form,L){
    /* 유예 중이면 나갈 것은 유예에 실린 답뿐이다(`plan`) — 그새 다시 연 판은 다른 결정을 들고 제안도 미리 켜 둔다 */
    var w=waitOf(form.getAttribute('data-dkey'),form),plan=w&&w.plan,go=[],rest=[],past=[],many=L.meta.length>1;
    if(plan){
      many=many||plan.length!==1||!L.meta.some(function(m){return m.did===plan[0].did;});
      plan.forEach(function(p){go.push(many&&p.title?esc(p.title)+': '+p.got:p.got);});
    }
    L.meta.forEach(function(m,i){
      if(plan&&plan.some(function(p){return p.did===m.did;}))return;
      var b=L.blocks[i];
      if(!many){go.push(gotOf(m,b,many));return;}
      if(gone[+m.did])return;
      var ti=esc(titleOf(m));
      if(L.off.indexOf(m.did)>=0){past.push(ti);return;}
      if(!plan&&done(b))go.push(ti+': '+gotOf(m,b,many));else rest.push(ti);
    });
    if(!many)return '보낼 답 — '+go.join('');
    return ['<b>보낼 답 '+go.length+'건</b>'].concat(go,rest.length?'안 보내는 결정 — '+rest.join(', '):'안 보내는 결정 없음',past.length?'다른 곳에서 답했다 — '+past.join(', '):[]).join('<br>');
  }
  /* 「이미 답했다 — 다른 곳에서」가 선 자리(이슈 화면 패널 판 — web/flow.js `gone`, 폰 시트 — 아래 watch)의 주 단추는 보기를
     바꿔도 잠긴 채다 */
  function stale(el){var g=el.closest(ROOT+',.sheet');return !!(g&&g.querySelector('.rp-gone'));}
  var waits={};   /* 결정 열쇠 → 유예 중이거나 보내는 중인 지연 실행(swipe.js `defer` 가 돌려준 것) */
  /* 셸이 이어 세는 답(이슈 #20683, web/hold.js) — 여기서 건넨 것이든 다른 화면(대화 카드, 이 문서가 새로 실리기 전의 판)이 건넨 것이든 끝날 때까지
     나가는 중으로 잠그고, 「보낼 답」은 셸이 든 그 답만 적는다. 되돌리기는 셸의 줄에 있다.
     handed: 결정 열쇠 → 여기서 건넨 지연 실행의 끝 콜백. told: 남이 건넨 답이 끝난 결정 → {at: 때, text: 주 단추 글, p: 그 답} — 목록이 새로 올
     때까지 안 답한 꼴로 서지 않게 잠가 둔다. 그 뒤에 청한 목록에 열린 채 있으면 다시 열린 결정이라 푼다(`seat`). carried: 결정 열쇠 → 남이 건넨 답들(끝난 뒤에는 셸에 묻지 못한다) */
  var handed={},told={},carried={};
  function shellOf(key){var X=window.esqDecSend,H=X&&X.hold&&X.hold();return H?H.answers(key.replace(/^dec-/,'')):[];}
  function shellHas(key,did){return shellOf(key).some(function(a){return +a.did===+did;});}
  /* 셸이 든 답 하나를 「보낼 답」 글로 — 칸 이름은 `esqDecSend.fields` 가 낸 것이다. 묶음의 제안(`prop`)은 제안 값 그대로 읽는다 */
  function carriedOf(key,a){
    var m=null,f=a.fields,heads=[];
    formsOf(key).some(function(x){m=metaOf(x).filter(function(y){return y.did===String(a.did);})[0]||null;return !!m;});
    function head(n,v){var r=m&&m.el.querySelector('input[name="d'+a.did+'_'+n+'"][value="'+cssv(String(v))+'"]');heads.push(r&&r.getAttribute('data-head')||v+'번');}
    if(m&&f.prop&&m.kind==='bundle')m.sug.split(',').forEach(function(v,i){head('b'+i,v);});
    else if(f.prop==='b')heads.push('제안대로');
    else if(f.sq||(m&&f.prop&&f.prop===m.sq))head('sq',f.prop||f.opt);
    else if(f.prop||f.opt)head('opt',f.prop||f.opt);
    else if(f.b0!==undefined)for(var i=0;f['b'+i]!==undefined;i++)head('b'+i,f['b'+i]);
    else heads.push(f.text||'글 없이 답했다');
    return {did:String(a.did),title:m?titleOf(m):a.addr,got:heads.map(function(h){return '<b>'+esc(h)+'</b>';}).join(' · ')};
  }
  /* 이 폼의 답이 지금 나가는 중인가 — 여기 유예, 셸이 든 답, 방금 끝난 답 차례. 아니면 null */
  function waitOf(key,form){
    var w=waits[key],l,ds;if(w)return w;
    l=shellOf(key);
    if(l.length){
      carried[key]=l.map(function(a){return carriedOf(key,a);});
      return {done:true,held:true,plan:carried[key]};
    }
    ds=form?didsOf(form):[];
    if(!ds.length||!ds.every(function(d){return told[d];}))return null;
    return {done:true,told:told[ds[0]].text,plan:ds.map(function(d){return told[d].p;}).filter(Boolean)};
  }
  document.addEventListener('wd:hold',function(e){
    var m=e.detail||{},key='dec-'+m.iid,ds=(m.dids||[]).map(Number),h=handed[key],end=m.state==='sent'?'저장됨':m.state==='gone'?'이미 답했다':'';
    if(h&&h.fly.some(function(d){return ds.indexOf(d)>=0;})){
      if(m.state==='held'||m.state==='sending'){sync(key);return;}
      if(m.state==='undone'||m.state==='taken'){delete handed[key];h.o.onUndo();return;}
      if(m.state==='failed')h.bad=true;
      ds.forEach(function(d){(m.state==='failed'?h.left:m.state==='gone'?h.lost:h.got)[d]=m.state;});
      if(h.fly.some(function(d){return !h.got[d]&&!h.left[d]&&!h.lost[d];}))return;      /* 받아진 것과 못 받은 것을 따로 알린다 — 다 들은 뒤 한 번 */
      delete handed[key];
      /* 다른 곳에서 먼저 답해 안 쓰인 것(lost) — 보낸 것도 못 보낸 것도 아니다. 까닭은 셸의 줄이 말한다 */
      var lost=h.fly.filter(function(d){return h.lost[d];});
      if(h.bad)h.o.onFail({sent:[{dids:h.fly.filter(function(d){return h.got[d];})}],left:[],lost:lost,refused:false,shell:true});
      else h.o.onSent(h.fly.some(function(d){return h.got[d]==='left';})?'beacon':'shell',null,lost);
      return;
    }
    if(!formsOf(key).length)return;
    if(end){
      ds.forEach(function(d){gone[d]=1;told[d]={at:Date.now(),text:end,p:m.state==='sent'?(carried[key]||[]).filter(function(p){return +p.did===d;})[0]:null};});
      setTimeout(function(){var row=original(key);if(!row)return;if(row.matches('.rp-row'))refetchTodo();else if(window._wfAnswered)window._wfAnswered(row);},0);
    }
    resay(key);
  });
  /* 나가는 중인 답의 단추 — 같은 단추가 「지금 보내기」다(이슈 #20024). 셸이 든 것은 셸의 줄에서만 되돌린다 */
  function lockText(key,w){
    if(!w.done)return {text:'지금 보내기',disabled:false};
    var l=w.held&&!w.saved?shellOf(key):[];
    return {text:w.told||(w.saved?'저장됨':l.length&&!l.some(function(a){return a.sending;})?'곧 보냄':'보내는 중'),disabled:true};
  }
  /* 같은 결정의 주 단추마다 제가 선 폼의 상태로 글과 잠금을 맞춘다 — 다른 폼의 것을 달면 「보낼 답 0건」 옆에 켜진 단추가 선다. 유예 중이면 그
     답은 이미 떠 두었으니 보기는 잠근다 */
  function sync(key){
    [].forEach.call(document.querySelectorAll('[data-dp-go][data-dkey="'+cssv(key)+'"]'),function(b){
      var f=boxForm(b),w=waitOf(key,f),lb=w?lockText(key,w):f&&labelOf(look(f));if(!lb)return;
      b.textContent=lb.text;b.disabled=lb.disabled||stale(b);
    });
    formsOf(key).forEach(function(f){f.inert=!!waitOf(key,f);didsOf(f).forEach(function(d){keptLine(f,d);});});
  }
  /* 유예가 시작되거나 끝났다 — 단추와 함께 「보낼 답」 줄도 다시 쓴다 */
  function resay(key){sync(key);formsOf(key).forEach(refresh);}
  /* 누른 순간의 판 — 그 폼이 보인 것(고른 값, 단추 글)을 뜬다. 이 뒤로 폼과 목록이 어떻게 바뀌든 이것만 나간다. 같은 답을 다른 폼과 기기의
     초안에도 적어 둔다 */
  function snap(key,form){
    var tok=form.querySelector('input[name=token]'),bk=form.querySelector('input[name=back]'),L;
    if(!waitOf(key,form))store(form);
    L=look(form);
    return {key:key,form:form,iid:iidOf(form),tok:tok?tok.value:'',back:bk?bk.value:'now',meta:L.meta,en:L.en,blocks:L.blocks,lb:labelOf(L),
            titles:L.meta.map(titleOf),gots:L.meta.map(function(m,i){return gotOf(m,L.blocks[i],true);})};
  }
  /* 아직 아무도 안 보낸 결정인가 — 셸이 든 것도 나가는 중이다 */
  function free(key){return function(m){return !gone[+m.did]&&!flying[+m.did]&&!shellHas(key,m.did);};}
  /* 뜬 것에서 이 결정들(ok 가 참)만 */
  function part(sh,ok){
    var o={};Object.keys(sh).forEach(function(k){o[k]=sh[k];});
    ['blocks','titles','gots','meta'].forEach(function(k){o[k]=sh[k].filter(function(_,i){return ok(sh.meta[i]);});});
    return o;
  }
  function listOf(sh){return posts(sh.meta,sh.en,sh.tok,sh.iid,sh.back,window.WD_BASE||'');}
  function dim(c){
    var d=c.closest('fieldset.dp-d');
    if(d)[].forEach.call(d.querySelectorAll('.dp-q:not(.dp-or):not(.dp-pics)'),function(q){q.classList.toggle('off',!!c.checked);});
  }
  /* 「고칠 곳을 적는다」 가 켜진 동안 「글 덧붙이기」 가 고칠 곳 칸이다 — 고른 그 손에 접이를 펴고 초점을 준다. 화살표 키로 보기를 훑는
     중이면 초점은 두고 펴기만 한다 */
  var arrowed=false;
  document.addEventListener('keydown',function(e){arrowed=/^Arrow/.test(e.key||'');},true);
  document.addEventListener('pointerdown',function(){arrowed=false;},true);
  function fixHint(form,b){
    var ta=b&&noteEl(form,b.getAttribute('data-did')),c=b&&b.querySelector('input[type=radio]:checked');if(!ta)return null;
    var on=b.hasAttribute('data-fix')&&!!c&&c.value===b.getAttribute('data-fix');
    ta.placeholder=on?'고칠 곳':'';
    return on?ta:null;
  }
  function toFix(t,form){
    var ta=fixHint(form,t.closest('fieldset.dp-d'));if(!ta||!t.checked)return;
    openFold(ta.closest('details'),'note-'+ta.name);
    if(!arrowed)ta.focus();
  }
  function touched(e){
    var t=e.target,form=t&&t.closest&&t.closest('form.dp');if(!form)return;
    var key=form.getAttribute('data-dkey');if(!key)return;
    form.setAttribute('data-dirty','1');   /* 시트 안 좌우 넘김을 멈춘다(web/swipe.js, 판단 85) */
    live[key]=form;
    var hf=t.closest('fieldset.dp-d');(hf?[hf.getAttribute('data-did')]:didsOf(form)).forEach(function(d){hand[d]=1;});
    /* 사람이 그 결정의 보기를 만졌다 — 글·파일의 갈래(web/decsend.js `modeOf`)가 덧붙임이 된다. 판·시트는 복제본이라 표식은 만진 그 폼의
       블록에 단다 */
    if(t.matches&&t.matches('input[type=radio],input[type=checkbox]')){var tb=t.closest('fieldset.dp-d');if(tb){tb.setAttribute('data-touched','1');tb.removeAttribute('data-mode');}}
    /* 사람이 다시 고른 물음은 채운 표식이 떨어진다 — 「채운 n건 비우기」가 비우지 않는다(이슈 #20056 판단 17) */
    var fq=t.closest('.dp-q[data-filled]');if(fq)fq.removeAttribute('data-filled');
    /* 현 상태 유지를 켜면 그 결정의 다른 물음을 흐린다(판단 38·39) */
    if(t.name&&/_sq$/.test(t.name))dim(t);
    if(e.type==='change'&&t.type==='radio')toFix(t,form);
    wrote(form);
  }
  document.addEventListener('change',touched);
  document.addEventListener('input',touched);
  /* 이미 켜진 보기(미리 켠 제안, 채운 것, 「보기 대신 이 글로」)를 사람이 그대로 다시 누르면 change 가 오지 않는다 — 그것도 사람이 고른 것이다 */
  document.addEventListener('click',function(e){
    var t=e.target;if(t&&t.matches&&t.matches('form.dp .dp-q[data-filled] input[type=radio],form.dp .dp-d[data-mode] input[type=radio],form.dp .dp-d:not([data-touched]) input[type=radio]'))touched(e);
  });

  /* ── 제안대로 고르기(이슈 #20056 판단 14~17·32) ── */
  /* 누르면 판이 굴러 손가락 밑이 바뀌고 같은 단추가 「비우기」가 된다 — 첫 누름 뒤 이 안(ms)의 둘째 누름은 빠른 두 번 누름이라 받지 않는다
     (값은 공용 손맛 모듈 `esqFeel.K.again`, web/feel.js 이슈 #20186 — 모듈 없는 대역(node 시험)에서만 같은 값으로 물러선다) */
  var allAt=0;
  function againMs(){ var f = window.esqFeel; return f ? f.K.again : 600; }
  /* 지금 채울 수 있는 결정들 [{m, f}] — 보내는 중이거나 방금 받아진 결정은 뺀다 */
  function fillable(L){
    var out=[];
    L.meta.forEach(function(m,i){var f=!gone[+m.did]&&!flying[+m.did]&&fills(m,L.blocks[i]);if(f)out.push({m:m,f:f});});
    return out;
  }
  function filledIn(form){return [].slice.call(form.querySelectorAll('.dp-q[data-filled]'));}
  function paintHead(form,L){
    var b=form.querySelector('[data-dp-all]');if(!b)return;
    var ds={};filledIn(form).forEach(function(q){ds[q.closest('fieldset.dp-d').getAttribute('data-did')]=1;});
    var h=headLabel(fillable(L).length,Object.keys(ds).length);
    b.hidden=!h;if(!h)return;
    b.textContent=h.text;b.title=h.tip;b.setAttribute('data-act',h.act);
  }
  function fillAll(form){
    fillable(look(form)).forEach(function(x){
      Object.keys(x.f).forEach(function(k){
        var n=x.m.el.querySelector('input[name="d'+x.m.did+'_'+k+'"][value="'+cssv(x.f[k])+'"]');if(!n)return;
        n.checked=true;n.closest('.dp-q').setAttribute('data-filled','1');
        if(k==='sq')dim(n);
      });
    });
  }
  function clearFilled(form){
    filledIn(form).forEach(function(q){
      q.removeAttribute('data-filled');
      [].forEach.call(q.querySelectorAll('input'),function(n){n.checked=false;if(/_sq$/.test(n.name))dim(n);});
    });
  }
  window.addEventListener('click',function(e){
    if(Date.now()-allAt<againMs()&&e.target&&e.target.closest&&e.target.closest('form.dp,[data-dp-go]')){
      e.preventDefault();e.stopImmediatePropagation();   /* 그림 답을 받는 아래 창 잡기 단계에도 닿지 않게 */
    }
  },true);
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('form.dp [data-dp-all]');if(!b)return;
    e.preventDefault();
    var form=b.closest('form.dp'),key=form.getAttribute('data-dkey'),fill=b.getAttribute('data-act')!=='clear';
    if(stale(b)||didsOf(form).some(function(d){return !!PICS[d]&&held(PICS[d]);}))return;
    allAt=Date.now();
    if(fill)fillAll(form);else clearFilled(form);
    form.setAttribute('data-dirty','1');live[key]=form;didsOf(form).forEach(function(d){hand[d]=1;});
    wrote(form);
    var sl=form.querySelector('[data-send]');if(fill&&sl&&sl.scrollIntoView)sl.scrollIntoView({block:'nearest'});
  });

  /* 이 판을 보낸 뒤 세션이 이어 뜨나 — 이어 발사는 열린 결정이 하나도 안 남아야 뜬다. 일부만 보냈거나, 밀어 둔 결정이 남았거나, 그새 온
     목록에 새 결정이 있으면 그렇게 말하지 않는다 */
  function wakes(form,off){
    return form.getAttribute('data-word')==='답하면 세션이 이어 뜬다'&&[form].concat(formsOf(form.getAttribute('data-dkey')).filter(rootOf)).every(function(f){
      return didsOf(f).every(function(d){return !!gone[+d]||(off||[]).indexOf(d)>=0;});
    });
  }
  /* 다음 보이는 행 — 같은 절, 접히지 않은 것, 문서 순서로 뒤 */
  function shown(el){return !!el&&el.getClientRects().length>0&&el.style.height!=='0px'&&el.style.display!=='none';}
  function nextRow(row){
    var sect=row.closest('section')||row.parentNode;
    var rs=[].slice.call(sect.querySelectorAll('.rp-row'));
    for(var i=rs.indexOf(row)+1;i<rs.length;i++)if(rs[i]!==row&&shown(rs[i])&&!rs[i].closest('.rp-panel,details:not([open])'))return rs[i];
    return null;
  }
  /* aim: 지금 이 누름이 뜬 판(`snap`) — 창 잡기 단계(아래 「주 단추」)가 넣고, 원본의 누름이 꺼내 보낸다 */
  var aim=null;
  document.addEventListener('click',function(e){
    var t=e.target,go=t&&t.closest&&t.closest('[data-dp-go]');if(!go)return;
    var row=rootOf(go);if(!row)return;   /* 원본만 — 판·시트의 복제는 셸이 원본을 누르게 한다 */
    e.preventDefault();
    var S=window.esqSwipe,key=go.getAttribute('data-dkey'),sh=aim&&aim.key===key?aim:null;
    aim=null;
    if(stale(go)){if(S)S.toast('이미 답했다 — 다른 곳에서');return;}
    if(S&&waits[key]){S.now(waits[key]);return;}   /* 유예 중 한 번 더 — 기다리지 않고 보낸다(이슈 #20024) */
    if(!sh||!S)return;
    sync(key);
    if(sh.lb.disabled){S.toast(sh.lb.text);return;}
    send(sh,row,S);
  });
  /* 뜬 판을 원본 행(row)의 유예로 보낸다. 파일 답이 끝난 뒤의 나머지도 이 길이다 — 처음 누를 때 뜬 것을 그대로 받는다 */
  function send(sh,row,S){
    /* rp: 지금 쪽 행. 아니면 이슈 화면 뿌리(`[data-dp-root]`) — 보낸 뒤 손댈 것 대신 흐름 목록·패널을 다시 받고
       (web/flow.js `_wfAnswered`), 데스크톱 판이 다음 행으로 가지 않는다(이슈 #2344 판 4) */
    var rp=row.matches('.rp-row'),key=sh.key,form=sh.form,iid=sh.iid;
    var refetch=rp?refetchTodo:function(){if(window._wfAnswered)window._wfAnswered(row);};
    /* 앞서 받아진 결정(gone — 함께 보낸 그림 답, 나눠 보낸 앞 요청)은 다시 보내지 않는다 — 판을 다시 받기 전에 또 눌러도 같은 답이
       두 번 가지 않게. 다른 곳에서 답한 결정도 빼고, 뺐다고 말한다 */
    var off=answered(form),ok=free(key),on=part(sh,function(m){return ok(m)&&off.indexOf(m.did)<0;}),meta=on.meta,blocks=on.blocks,list=listOf(on);
    var lost=sh.meta.map(function(m,i){return off.indexOf(m.did)>=0&&(done(sh.blocks[i])||hand[m.did])?sh.titles[i]:'';}).filter(Boolean);
    if(lost.length)lost='「'+(lost[0].length>20?lost[0].slice(0,20)+'…':lost[0])+'」'+(lost.length>1?' 외 '+(lost.length-1)+'건은':'는')+' 다른 곳에서 답했다';else lost='';
    if(!list.length){
      /* 보내는 중인 결정 — 다시 받지 않는다. 유예 토스트가 서 있으면 새 토스트를 띄우지 않는다(토스트를 걷으면 엔진이 유예를
         그 자리에서 보내 되돌릴 길이 없어진다 — swipe.js toast) */
      if(sh.meta.some(function(m){return flying[+m.did]||shellHas(key,m.did);})){if(!S.pending())S.toast('답을 보내는 중이다');}
      else if(lost){S.toast(lost+' — 보낼 답이 없다');refetch();}
      else if(sh.meta.some(function(m){return gone[+m.did];})){S.toast('이미 보낸 답이다 — '+(rp?'손댈 것':'목록')+'을 다시 받는다');refetch();}
      else S.toast(sh.lb.text);
      return;
    }
    var bs=blocks.filter(done);
    var how=bs.every(function(b){return b.sq&&!b.instead;})?'현 상태 유지로':bs.every(same)?'제안대로':'고른 대로';
    var dids=meta.filter(function(m,i){return done(blocks[i]);}).map(function(m){return +m.did;});
    var plan=meta.map(function(m,i){return {did:m.did,title:on.titles[i],got:on.gots[i]};}).filter(function(_,i){return done(blocks[i]);});
    var todo=row.closest('.nw-todo');
    var pw=null,unfold=null;      /* 건 유예, 떠나며 접은 행을 펴는 함수 */
    var fly=[];list.forEach(function(q){(q.dids||[]).forEach(function(d){flying[d]=1;fly.push(d);});});
    function addrOf(d){var f=form.querySelector('fieldset.dp-d[data-did="'+d+'"]');return iid+'.'+(f?f.getAttribute('data-seq'):'');}
    /* 다른 곳에서 먼저 답한 결정 — 초안을 걷고, 목록이 새로 올 때까지 잠근다 */
    function beaten(l){(l||[]).forEach(function(d){gone[d]=1;told[d]={at:Date.now(),text:'이미 답했다',p:null};drop(iid,d);});}
    function land(){fly.forEach(function(d){delete flying[d];});if(waits[key]===pw)delete waits[key];resay(key);}
    /* 보내는 중 표지를 걷고 다른 화면 칸에서 뺀다(되돌리기·거절·끊김·저장 — 저장은 표지를 「저장됨」으로 바꾼 뒤 칸만 뺀다) */
    function unpend(clear){if(clear)fr('mark',row,null);fly.forEach(function(d){fr('pendDone',d);});}
    var nums=[todo&&todo.querySelector('.nw-cnt')];
    /* 누른 즉시 행 머리에 「답함 · 보내는 중」, 같은 브라우저의 다른 화면·탭에도(설계 2.6). 표지를 먼저 단다 — 같은 자리에 다른 탭
       알약이 겹쳐 서지 않게(web/fresh.js paintPend 가 표지 단 자리는 건너뛴다) */
    fr('mark',row,'sending');
    fly.forEach(function(d){fr('pendPut',iid,d);});
    /* row 는 유예 동안 접지 않는다(keep) — 지금 쪽은 행, 이슈 화면 데스크톱은 패널의 결정 자리, 폰은 시트의 원본 행. 저장된 뒤
       2초 「저장됨」을 보이고 접는다 */
    var dopt={row:row,keep:true,now:true,
      hand:function(q){
        var H=window.esqDecSend.hold&&window.esqDecSend.hold(),ok;if(!H)return false;
        handed[key]={fly:fly,o:dopt,got:{},left:{},lost:{}};
        ok=H.put({iid:iid,dids:fly,addrs:fly.map(addrOf),how:how,posts:q.posts,until:q.until,
                  sigs:fly.map(function(d){return kept[d]||'';})});
        if(ok)setTimeout(function(){sync(key);},0);else delete handed[key];
        return ok;
      },onGo:function(){sync(key);},posts:list.map(function(q){return {action:q.action,data:new URLSearchParams(q.data),dids:q.dids};}),
      /* 데스크톱 판(`.rp-row` 행, 옛 「지금」 쪽)은 판이 다음 행으로 넘어가 누른 자리가 다른 결정이다 — 「한 번 더 누르면」을 말하지 않는다 */
      text:'#'+iid+' '+how+' 답했다 — {s}초 뒤 보냄'+(lost?' · '+lost:'')+(rp&&!S.phone()?'':' · 한 번 더 누르면 바로'),sentText:'#'+iid+' 답을 이미 보냈다',
      onUndo:function(){land();unpend(true);catchUp(key);},
      /* 거절·끊김(리뷰 I2) — 받아진 POST 의 결정은 기억하고 「방금 처리」에 싣고, 판이 서버 상태를 보이게 손댈 것을 다시 받는다.
         아무것도 안 받아졌으면 엔진의 「행을 되살렸다」 글 대신 다시 누르라고 한다(일부만이면 엔진의 「일부만 보냈다」를, 서버가 거절한
         결정이 있으면 「받지 않은 답이 있다」를 둔다 — 나머지는 받아졌으니 다시 누르라는 말은 틀리다, 이슈 #20056 문항 11) */
      onFail:function(r){
        var ds=[];land();unpend(true);beaten(r&&r.lost);
        ((r&&r.sent)||[]).forEach(function(q){(q.dids||[]).forEach(function(d){gone[d]=1;drop(iid,d);ds.push(d);});});
        resay(key);catchUp(key);
        if(ds.length&&!(r&&r.shell))window.esqDecSend.settled(ds);
        if(ds.length&&window.esqRecent)window.esqRecent.add(iid,'answer',{dids:ds});
        if(!ds.length&&!(r&&r.refused))S.toast(FAIL);
        refetch();
      },
      /* lost: 보낸 것 가운데 다른 곳에서 먼저 답해 안 쓰인 결정 */
      onSent:function(sent,obj,lost){
        beaten(lost);
        var won=lost&&lost.length?fly.filter(function(d){return lost.indexOf(d)<0;}):fly,mine=function(d){return won.indexOf(+d)>=0;};
        land();
        if(!won.length){unpend(true);refetch();return;}
        if(sent!=='shell')window.esqDecSend.settled(fly);      /* 셸이 보낸 것의 알림은 셸이 안다(「다른 곳에서 먼저 답했다」를 여기서 걷지 않는다) */
        /* 떠나며 낸 답(beacon)은 받아졌는지 못 듣는다 — 초안은 두고, 답한 결정이 빠진 판이 올 때 지운다(`seat`) */
        won.forEach(function(d){gone[d]=1;if(sent!=='beacon')drop(iid,d);});
        var woke=wakes(form,off);
        /* 「저장됨」을 보이는 동안 주 단추가 다시 답하기로 돌아가지 않게 잠가 둔다 */
        var sv=sent==='beacon'?null:{done:true,saved:true,plan:plan.filter(function(p){return mine(p.did);})};
        if(sv){waits[key]=sv;resay(key);}
        if(window.esqRecent)window.esqRecent.add(iid,'answer',{dids:dids.filter(mine)});
        /* 떠나는 중(beacon) — 답을 못 받으니 「저장됨」이라 하지 않고 지금 접는다 */
        if(sent==='beacon'){unpend(true);if(row.isConnected)unfold=S.fold(row,{nums:nums});return;}
        fr('mark',row,'saved',new Date());unpend(false);
        setTimeout(function(){
          if(waits[key]===sv){delete waits[key];resay(key);catchUp(key);}
          if(row.isConnected)S.fold(row,{nums:nums});   /* 그새 목록이 다시 그려졌으면 옛 행은 없다 */
          if(S.pending())return;   /* 다음 유예가 토스트를 쥐었다 — 그 토스트를 걷지 않는다(걷으면 그 유예가 그 자리에서 나간다) */
          S.toast('#'+(won.length===dids.length?iid:won.map(addrOf).join(', '))+' 답을 보냈다 — '+(woke?'세션이 이어 뜬다. ':'')
                  +'되돌리려면 이슈 정보의 기록에서 「답 고치기」');
          refetch();
        },SAVED_MS);
      },
      /* 떠나며 낸 답을 서버가 비밀값이라 거절했다(이슈 #20765) — 답한 것으로 쳐 둔 것을 도로 연다. 거절된 요청의 결정만이다: 함께 낸 다른 요청은
         받아졌으니 답한 채로 둔다. `kept` 를 비워야 그새 새로 선 판에 초안이 다시 실린다 */
      onBack:function(refused,again){
        function ids(l){return l.reduce(function(o,q){return o.concat(q.dids||[]);},[]);}
        var ds=ids(refused);
        ds.forEach(function(d){delete gone[d];delete kept[d];});
        if(window.esqRecent&&window.esqRecent.drop)window.esqRecent.drop(iid,ds);
        if(unfold)unfold();unfold=null;
        fly=ids(again);
        if(fly.length){      /* 「그대로」 — 끝날 때까지 다시 나가는 중으로 잠근다 */
          fly.forEach(function(d){flying[d]=1;fr('pendPut',iid,d);});
          if(!waits[key])waits[key]=pw;
          fr('mark',row,'sending');
        }
        catchUp(key);resay(key);
        if(!fly.length)refetch();
      }};
    pw=waits[key]=window.esqSwipe.defer(form,dopt);
    pw.plan=plan;
    delete live[key];
    resay(key);
    /* 데스크톱 지금 쪽 — 판이 같은 절의 다음 행으로 간다. 없으면 빈 판 글(판단 54 ⑥) */
    if(rp&&row.isConnected&&!S.phone()&&window.esqRowPanel){
      var n=nextRow(row);
      if(n)window.esqRowPanel.open(n,true);else window.esqRowPanel.note('손댈 것을 다 끝냈다');
    }
  }

  /* 판·시트에 폼이 새로 서면 주 단추를 그 폼에 맞춘다. 폰 시트가 든 결정의 행이 문서에서 사라졌으면(목록이 다시 그려졌고
     그 결정은 이제 없다) 「이미 답했다」를 한 번 싣고 시트의 주 단추를 잠근다(판단 85 — 데스크톱 판은 web/rowpanel.js 가 한다) */
  function watch(ms){
    for(var i=0;i<ms.length;i++)for(var j=0;j<ms[i].addedNodes.length;j++){
      var n=ms[i].addedNodes[j];if(n.nodeType!==1)continue;
      var fs=n.matches('form.dp')?[n]:[].slice.call(n.querySelectorAll('form.dp'));
      fs.forEach(function(f){seat(f);var k=f.getAttribute('data-dkey');if(k)sync(k);});
      swept(n);
    }
    /* 다시 받은 목록에 없는 결정은 gone 에서 지운다 — 서버가 받은 것이 확인됐고, 나중에 「답 고치기」로 되살아나면 다시 답할 수 있어야 한다 */
    var gk=Object.keys(gone);
    if(gk.length){
      var have={};
      [].forEach.call(document.querySelectorAll('.rp-row fieldset.dp-d[data-did],[data-dp-root] fieldset.dp-d[data-did]'),function(f){
        if(rootOf(f))have[f.getAttribute('data-did')]=1;
      });
      gk.forEach(function(d){if(!have[d]){delete gone[d];delete told[d];if(PICS[d]){unpick(PICS[d]);delete PICS[d];}}});
    }
    [].forEach.call(document.querySelectorAll('.sheet.on form.dp[data-dkey]'),function(f){
      if(original(f.getAttribute('data-dkey'))||f.parentNode.querySelector('.rp-gone'))return;
      f.insertAdjacentHTML('beforebegin','<p class="rp-gone" role="status">이미 답했다 — 다른 곳에서</p>');
      var sh=f.closest('.sheet');
      if(sh)[].forEach.call(sh.querySelectorAll('.sd-foot button'),function(b){b.disabled=true;});
    });
  }
  if(window.MutationObserver)new MutationObserver(watch).observe(document.documentElement,{childList:true,subtree:true});

  /* ── 그림 붙이기(이슈 #2403 판 2 — 판단 21·27, 계획 「세션이 정한 갈림길」) ──
     결정 블록(`fieldset.dp-d`)마다 사진 줄이 있다(서버 `decision_panel._pics`). 고르기·붙여넣기(판 위)·빼기는 그 결정에
     매단다(`PICS`). 그림이 붙은 블록은 10초 유예를 타지 않는다 — 주 단추를 누르면 그 결정은 XHR multipart 로 바로 가고(web/decsend.js),
     판 안에 올리는 막대·[그만]이 선다. 판·시트가 닫히지 않게 판의 주 단추 누름을 창 잡기 단계에서 먼저 받는다(rowpanel.js `run`·
     swipe.js 시트 동작은 판을 닫고 원래 단추를 누른다). 끊기면 고른 보기·그림·글이 남고 주 단추가 「다시 보내기」다. 그림 블록이
     다 받아지면 남은 그림 없는 결정은 원래 단추를 눌러 지금 길(유예)로 보낸다. */
  function icon(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function mbOf(n){var X=window.esqDecSend;return X?X.mb(n):(n/1048576).toFixed(1)+'MB';}
  function pic(did){return PICS[did]||(PICS[did]={imgs:[],msg:'',failed:'',stopped:false,sending:null,wait:null,pic:'',unread:false});}
  function blockEl(form,did){return form.querySelector('fieldset.dp-d[data-did="'+cssv(String(did))+'"]');}
  function pfiles(q){return q.imgs.map(function(im){return im.file;});}
  function unpick(q){q.imgs.forEach(function(im){try{if(im.url)URL.revokeObjectURL(im.url);}catch(x){}});q.imgs=[];}
  function hasPhotos(form){return didsOf(form).some(function(d){var q=PICS[d];return !!q&&(q.imgs.length||held(q))&&!gone[+d];});}
  function msgHtml(kind,ic,t){return '<p class="dp-alert '+kind+'" role="'+(kind==='bad'?'alert':'status')+'">'+icon(ic)+'<span>'+esc(t)+'</span></p>';}
  function paintProg(form,did){
    var f=blockEl(form,did),q=pic(did),pr=f&&f.querySelector('[data-dp-prog]');
    if(!pr)return;
    pr.hidden=!q.sending;if(!q.sending)return;
    var s=q.sending,tot=s.total||1,pc=Math.min(100,Math.round(s.loaded/tot*100));
    if(!pr.querySelector('.bar')){
      pr.innerHTML='<span class="t"></span><span class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-label="올린 양"><i></i></span>'
        +'<button type="button" class="dp-stop" data-dp-abort title="올리기를 멈춘다 — 답도 파일도 나가지 않고 고른 파일은 남는다">그만</button>';
    }
    pr.querySelector('.t').innerHTML='<b>'+q.imgs.length+'개</b> 올리는 중 <span class="num">'+mbOf(s.loaded)+' / '+mbOf(tot)+'</span>';
    pr.querySelector('.bar i').style.width=pc+'%';
    pr.querySelector('.bar').setAttribute('aria-valuenow',String(pc));
  }
  /* 갈래 한 줄 — 단추 없이 규칙으로(web/decsend.js `modeOf` — 덜 골랐거나 손대지 않은 제안이면 보기 대신, 사람이 골랐으면 덧붙임) */
  function paintMode(m,b){
    var md=m.el.querySelector('[data-dp-mode]'),free=b.instead;if(!md)return;
    md.hidden=!b.imgs&&(!free||b.kind==='free');
    if(!md.hidden)md.innerHTML=icon(free?'edit_note':'attach_file')+'<span>'+(free?'보기 대신 이 글·파일로':'고른 보기에 덧붙임')+'</span>';
  }
  /* 한 블록의 사진 줄 — 고른 그림 칸·「n장 · x MB · 모두 빼기」·갈래 한 줄·막대·알림 줄. 올리는 동안 그 블록의 보기·고르기·빼기와
     판의 글 칸을 잠근다 */
  function paintPics(form,did){
    var f=blockEl(form,did),box=f&&f.querySelector('[data-dp-pics]');if(!box)return;
    var q=pic(did),n=q.imgs.length,X=window.esqDecSend,lock=held(q);
    if((n||q.failed||q.unread)&&!spare(form))openFold(box.closest('details'),'pics-'+did);
    var tray=box.querySelector('[data-dp-tray]'),cap=box.querySelector('[data-dp-cap]'),tl=box.querySelector('[data-dp-tiles]');
    if(tray){tray.hidden=!n;tray.classList.toggle('dp-sending',lock);}
    var total=q.imgs.reduce(function(t,im){return t+(im.file.size||0);},0);
    var lim=X&&tray?X.limitsOf(tray):{n:0,bytes:0};
    if(cap)cap.innerHTML='<b class="num">'+(X?X.countText(n,lim):n+'개')+'</b> · <span class="num">'+mbOf(total)+'</span>'
      +(n>=2&&!lock?' · <button type="button" class="dp-clear" data-dp-clear>모두 빼기</button>':'');
    /* 상한을 넘으면 막는 줄이 그림 줄 맨 위(판단 23 = 2회차 판단 12 — 주 단추가 잠긴다, `label`), HEIC 알림 줄은 그 아래(2회차 판단 11).
       판정·글은 대화 카드와 같이 쓰는 web/decsend.js */
    var lm=box.querySelector('[data-dp-lim]'),hn=box.querySelector('[data-dp-heic]');
    var ov=X?X.overText(pfiles(q),lim):'',ht=X&&!lock?X.heicNote(pfiles(q)):'';
    if(lm){lm.hidden=!ov;var ls=lm.querySelector('span:last-child');if(ls&&ls.textContent!==ov)ls.textContent=ov;}
    if(hn){hn.hidden=!ht;var hs=hn.querySelector('span:last-child');if(hs&&hs.textContent!==ht)hs.textContent=ht;}
    if(tl){
      var have=[].map.call(tl.children,function(t){return t._im;});
      if(have.length!==n||!have.every(function(im,i){return im===q.imgs[i];})){
        tl.textContent='';
        q.imgs.forEach(function(im,i){
          var t=document.createElement('div');t.className='dp-pic'+(!X||X.isImage(im.file)?'':' doc')+(im.fresh?' new':'');t._im=im;t.title=im.file.name||'';
          var pic1=!t.classList.contains('doc');
          t.innerHTML='<span class="ph">'+(pic1?'<img alt="'+esc(im.file.name||'')+'" src="'+esc(im.url)+'">':X.fileHtml(icon('description'),im.file,esc))+'</span>'
            +'<button type="button" class="x" data-dp-x="'+i+'" aria-label="빼기: '+esc(im.file.name||'')+'" title="빼기">'
            +'<span class="dot">'+icon('close')+'</span></button>';
          var img=t.querySelector('img');
          /* 미리보기를 못 그리는 칸(HEIC 등) — 그림 아이콘·형식·크기, 툴팁(2회차 판단 11) */
          if(img)img.addEventListener('error',function(){
            var ph=t.querySelector('.ph');if(ph)ph.innerHTML='<span class="np">'+icon('image')+(X?X.npHtml(im.file):'')+'</span>';
            if(X)t.title=(im.file.name?im.file.name+' — ':'')+X.NOPREV;
          });
          tl.appendChild(t);
        });
        tl.scrollLeft=tl.scrollWidth;
      }
    }
    var L=look(form),mi=L.meta.map(function(m){return m.did;}).indexOf(String(did));
    if(mi>=0)paintMode(L.meta[mi],L.blocks[mi]);
    paintProg(form,did);
    var ms=box.querySelector('[data-dp-msg]');
    if(ms){
      var h='';
      if(q.failed&&X)h+=msgHtml('bad','warning',X.failText(q.failed,n));
      else if(q.stopped&&X)h+=msgHtml('info','info',X.STOP);
      if(q.msg)h+=msgHtml('warn','warning',q.msg);
      if(q.unread)h+=msgHtml('warn','warning',UNREAD);
      ms.innerHTML=h;
    }
    /* 보기는 `disabled` 로 잠그지 않는다 — 잠근 칸은 폼 값(FormData)에서 빠져 갈래·「보낼 답」이 「고른 보기 없음」으로 읽힌다.
       누름을 막는 겉(`dp-busy`)과 글 칸 읽기 전용만 */
    f.classList.toggle('dp-busy',lock);f.inert=!!q.wait;      /* 차례를 기다리는 결정에는 누를 것(「그만」)이 없다 */
    [].forEach.call(f.querySelectorAll('input[data-dp-pick]'),function(x){x.disabled=lock;});
    [].forEach.call(f.querySelectorAll('textarea'),function(x){x.readOnly=lock;});
    var nt=noteEl(form,did);if(nt)nt.readOnly=lock;
  }
  /* 폼의 값이 바뀌었다 — 주 단추, 「보낼 답」 줄, 머리 일괄 단추를 다시 쓴다 */
  function refresh(form){
    var key=form.getAttribute('data-dkey'),L=look(form);if(key)sync(key);
    var sl=form.querySelector('[data-send]');if(sl)sl.innerHTML=sendLine(form,L);
    paintHead(form,L);
    L.meta.forEach(function(m,i){window.esqDecSend.foldPaint(m.el);paintMode(m,L.blocks[i]);});
  }
  /* 같은 결정의 모든 폼에 그 결정의 파일 줄을 다시 그린다 */
  function drawPics(key,did){
    formsOf(key).forEach(function(f){paintPics(f,did);});
    pic(did).imgs.forEach(function(im){im.fresh=false;});
  }

  /* ── 쓰던 답을 이 기기에(이슈 #20683, web/decsend.js `draft`) ──
     kept: 결정마다 마지막으로 적었거나 받은 초안(`sig`) — 이것과 다를 때만 적고, 다르게 온 것만 받는다(web/deccard.js `store`·`follow` 와
     같은 규칙). 나가는 중이거나 받아진 결정은 적지도 따르지도 않는다. lost: 이 기기에 못 적은 결정(파일은 lostPic) — 셸이 떠나기 전에 묻는다.
     filing: 파일을 적는 중인 수, reading: 파일을 읽는 중인 결정 → 그 읽기 하나(`late` 면 오래 걸려 보내기를 풀었다) */
  var T=window.esqDecSend.draft,kept={},lost={},lostPic={},filing={},reading={},heard={};
  /* hand: 이 문서에서 사람이 만진 결정, from: 되살린 초안의 때 — 만지기 전에 되살린 것만 「이어 쓰는 중」이다(web/deccard.js 와 같다) */
  var hand={},from={};
  var READ_MS=3000,OPENED=window.performance&&performance.timeOrigin||0;
  var UNREAD='전에 붙인 파일을 읽지 못했다 — 지금 보내면 그 파일은 빠지고 이 기기에 남는다';
  function locked(did){var r=reading[did];return !!r&&!r.late;}
  function iidOf(form){return form.getAttribute('data-iid')||'';}
  function didsOf(form){return [].map.call(form.querySelectorAll('fieldset.dp-d'),function(f){return f.getAttribute('data-did');});}
  function noteEl(form,did){return form.querySelector('textarea[name="d'+cssv(String(did))+'_note"]')||form.querySelector('textarea[name=note]');}
  function answerEl(form,did){return form.querySelector('textarea[name="d'+cssv(String(did))+'_text"]');}
  function boxes(b){return [].slice.call(b.querySelectorAll('input[type=radio],input[type=checkbox]'));}
  function put(el,v){if(el&&el.value!==v)el.value=v;}
  function flag(el,name,v){if(v)el.setAttribute(name,v);else el.removeAttribute(name);}
  /* 행 안에 숨은 원본인가 — 접이를 펴 두면 목록이 새로 받기를 멈춘다(web/flow.js `busy`) */
  function spare(form){return !!form.closest('.rp-info')&&!!rootOf(form);}
  function own(key){
    var K=window.wdKeep;if(!K||!K.own)return;
    formsOf(key).forEach(function(f){K.own(f,!didsOf(f).some(function(d){return lost[d]||lostPic[d];}));});
  }
  /* 폼의 한 결정 → 초안. 사람이 안 만졌고 서버가 그린 그대로면 보기는 비운다(`sel` null) — 미리 고른 제안은 사람이 고른 것이 아니다.
     현 상태 유지는 다른 보기와 함께 적지 않는다(카드에서는 하나만 켜진다) */
  function draftOf(form,did){
    var b=blockEl(form,did),p='d'+did+'_',sel={},fill={},same0=true,touched=b.hasAttribute('data-touched'),sq=null;
    boxes(b).forEach(function(x){
      if(x.checked!==x.defaultChecked)same0=false;
      if(!x.checked||window.esqDecSend.sealed(x))return;
      var f=x.name.slice(p.length);sel[f]=x.value;if(f==='sq')sq=x.value;
      if(x.closest('.dp-q[data-filled]'))fill[f]=1;
    });
    if(sq!==null)sel={sq:sq};
    var nt=noteEl(form,did),an=answerEl(form,did),t=[an?an.value:'',nt?nt.value:''].filter(function(v){return !!v.trim();});
    return {sel:same0&&!touched?null:sel,touched:touched,fill:fill,mode:b.getAttribute('data-mode')||'',text:t.join(' — ')};
  }
  /* 초안(없으면 null — 서버가 그린 처음 상태) → 폼의 한 결정. from: 글은 이 폼의 것을 지킨다(거기서 치는 중이다) */
  function apply(form,did,g,from){
    var b=blockEl(form,did);if(!b)return;
    var p='d'+did+'_',nt=noteEl(form,did),an=answerEl(form,did),t=g?g.text:'';
    boxes(b).forEach(function(x){
      var f=x.name.slice(p.length);
      x.checked=g&&g.sel?window.esqDecSend.onOf(x,g.sel,f):x.defaultChecked;
      if(x.checked||!x.closest('.dp-q').querySelector('input:checked'))flag(x.closest('.dp-q'),'data-filled',x.checked&&g&&g.fill[f]?'1':'');
      if(f==='sq')dim(x);
    });
    flag(b,'data-touched',g&&g.touched?'1':'');
    if(!from){put(an||nt,t);if(an&&nt&&nt.name!=='note')put(nt,'');else if(an&&nt&&didsOf(form).length===1)put(nt,'');}
    else if(from!==form)words(from,form,did);
    flag(b,'data-mode',g?g.mode:'');
    fixHint(form,b);
    window.esqDecSend.foldPaint(b);
  }
  function words(of,nf,did){
    var a=noteEl(of,did),b=noteEl(nf,did),c=answerEl(of,did),e=answerEl(nf,did);
    if(b)put(b,a?a.value:'');
    if(e)put(e,(b?[c]:[c,a]).map(function(x){return x?x.value:'';}).filter(function(v){return !!v.trim();}).join(' — '));
  }
  /* 폼 → 같은 결정의 다른 폼. 켜진 칸을 그대로 베끼지 않고 초안을 거친다 — 사람이 안 만졌으면 받는 폼이 제 처음 상태를 쓴다. 결정이 하나일 때
     미리 켜 둔 제안이, 결정이 늘어 아무것도 미리 켜지 않는 폼으로 넘어가면 묻지 않은 답이 나간다 */
  function carry(of,nf,did){
    if(!blockEl(of,did)||!blockEl(nf,did))return false;
    apply(nf,did,draftOf(of,did),of);
    return true;
  }
  /* 저절로 편 접이에는 이름을 준다 — 이름 없는 접이가 펴져 있으면 데스크톱 목록이 새로 받기를 멈춘다(web/flow.js `busy`) */
  function openFold(dt,name){if(dt&&!dt.open){dt.setAttribute('data-wf-fold',name);dt.open=true;}}
  /* 되살린 글이 접이 속에 숨지 않게 편다 */
  function unfold(form){
    if(spare(form))return;
    didsOf(form).forEach(function(d){var nt=noteEl(form,d),dt=nt&&nt.closest('details');if(dt&&nt.value.trim())openFold(dt,'note-'+d);});
  }
  /* 이 폼의 값이 정본이다 — 같은 결정의 다른 폼에 옮기고 기기에 적는다 */
  function store(form){
    var key=form.getAttribute('data-dkey'),iid=iidOf(form);if(!key||stale(form))return;
    var ds=didsOf(form),fs=formsOf(key);
    fs.forEach(function(f){if(f!==form)ds.forEach(function(d){carry(form,f,d);});});
    ds.forEach(function(d){
      if(gone[+d]||flying[+d])return;
      var g=draftOf(form,d),s=T.sig(g,d);
      if(s===(kept[d]||''))return;
      if(T.save(iid,d,g))delete lost[d];else lost[d]=1;
      kept[d]=s;
    });
    own(key);
  }
  /* 되살린 줄 「이어 쓰는 중 · … · 비우기」(web/keep.js `line`) — 결정마다 첫 물음 위에 선다. 판과 시트는 길어서 아래에 두면 되살아난 보기만 보인다. 숨은 원본에는 세우지 않는다 */
  function keptLine(form,did){
    var K=window.wdKeep,f=blockEl(form,did),box=f&&f.querySelector('.dp-q,[data-dp-pics]'),el=f&&f.querySelector('.kp-line'),n;
    var at=!box||spare(form)||gone[+did]||flying[+did]||waitOf(form.getAttribute('data-dkey'),form)||!K||!K.line?0:from[did]||0;
    if(el&&at&&el._at===at)return;
    if(el)el.remove();
    if(!at)return;
    n=K.line(at,function(){wipe(form,did);});n._at=at;
    box.insertAdjacentElement('beforebegin',n);
  }
  /* 그 결정에 고르고 쓰고 붙인 것을 모두 비운다 */
  function wipe(form,did){
    var key=form.getAttribute('data-dkey'),f=blockEl(form,did);if(waitOf(key,form)||flying[+did]||!f)return;
    pic(did).unread=false;drop(iidOf(form),did,true);
    formsOf(key).forEach(function(x){apply(x,did,null);});
    drawPics(key,did);formsOf(key).forEach(refresh);own(key);
    f.tabIndex=-1;f.focus({preventScroll:true});
  }
  /* 사람이 이 폼을 고쳤다 */
  function wrote(form){
    store(form);
    formsOf(form.getAttribute('data-dkey')).forEach(function(f){refresh(f);if(f!==form)unfold(f);});
  }
  /* 그 결정의 초안을 걷는다. 답이 받아진 것이면 보내는 사이 다른 창이 고친 초안은 남긴다. any: 고쳤어도 지운다(사람이 비웠다, 다른 곳에서 답했다) */
  function drop(iid,did,any){
    var q=PICS[did],left=!!q&&q.unread,newer=!any&&T.newer(iid,did,kept[did]);
    kept[did]='';delete lost[did];delete lostPic[did];delete reading[did];delete hand[did];delete from[did];
    if(q){unpick(q);q.pic='';q.unread=false;}
    if(!newer)T.save(iid,did,left?{sel:null,text:''}:null);      /* 못 읽어 빠진 파일은 지우지 않는다 */
  }
  /* 그 결정의 글을 치는 중인 폼 — 그 글은 다른 창이 고친 것으로 덮지 않는다 */
  function typing(fs,did){
    var a=document.activeElement;if(!a||!a.form||!document.hasFocus()||!String(a.value||'').trim())return null;
    return fs.filter(function(f){return a.form===f&&(a===noteEl(f,did)||a===answerEl(f,did));})[0]||null;
  }
  /* 기기의 초안을 따라간다. 여기서는 적지 않는다(두 창이 되받아 맴돈다) */
  function follow(iid,all){
    var key='dec-'+iid,fs=formsOf(key),ds={},hit=false;if(!fs.length||waits[key])return;
    fs.forEach(function(f){didsOf(f).forEach(function(d){ds[d]=1;});});
    Object.keys(ds).forEach(function(d){
      if(gone[+d]||flying[+d])return;
      var g=all[d]||null,s=T.sig(g,d),ty;
      if(s===(kept[d]||''))return;
      ty=typing(fs,d);if(ty)live[key]=ty;
      fs.forEach(function(f){apply(f,d,g,ty);});
      if(!hand[d])from[d]=g&&(g.text.trim()||(g.sel&&Object.keys(g.sel).length))?g.at:0;else if(!s)from[d]=0;
      kept[d]=s;delete lost[d];hit=true;
    });
    pics(iid,all,Object.keys(ds));
    if(hit){fs.forEach(function(f){refresh(f);unfold(f);});own(key);}
  }
  /* 지금 보이는 판과 시트의 고른 것과 글 */
  function seen(key){return formsOf(key).filter(function(f){return !spare(f)&&alive(f);}).map(function(f){return didsOf(f).map(function(d){return T.sig(draftOf(f,d),d);}).join();}).join();}
  function catchUp(key){follow(key.replace(/^dec-/,''),T.load(key.replace(/^dec-/,'')));}
  /* 파일은 표(`pic`)가 바뀐 결정만 다시 읽는다. 읽는 동안 보내기가 잠긴다 */
  function pics(iid,all,ds){
    var key='dec-'+iid,want={},me={late:false},drew=[];
    ds.forEach(function(d){
      var p=(all[d]&&all[d].pic)||'',q=PICS[d];
      if(filing[d]||gone[+d]||flying[+d]||(reading[d]&&reading[d].pic[d]===p)||p===((q&&q.pic)||''))return;
      if(p){want[d]=p;reading[d]=me;return;}
      delete reading[d];unpick(q);q.pic='';q.unread=false;drew.push(d);
    });
    me.pic=want;
    function draw(l){l.forEach(function(d){drawPics(key,d);});formsOf(key).forEach(refresh);}
    if(drew.length)draw(drew);
    var l=Object.keys(want);if(!l.length)return;
    draw([]);
    var t=setTimeout(function(){me.late=true;l.forEach(function(d){if(reading[d]===me)pic(d).unread=true;});draw(l);},READ_MS);
    function end(got){
      clearTimeout(t);
      l.forEach(function(d){
        if(reading[d]!==me)return;
        delete reading[d];
        var q=pic(d);if(filing[d]||gone[+d]||flying[+d])return;
        q.unread=!got||!got[d];if(q.unread)return;
        unpick(q);q.pic=want[d];q.imgs=got[d].map(shot);
      });
      draw(l);
    }
    T.files(iid).then(end,function(){end(null);});
  }
  function shot(f){
    var X=window.esqDecSend,url='';
    try{url=X.isImage(f)?URL.createObjectURL(f):'';}catch(x){url='';}
    return {file:f,url:url,fresh:false};
  }
  function like(a,b){return a.name===b.name&&a.size===b.size&&a.lastModified===b.lastModified;}
  /* 고른 파일을 적는다. more: 더한 것들, less: 뺀 것들 — 아직 못 읽은 파일이 기기에 있으면 적힌 목록에서 그것만 고친다 */
  function keepPics(form,did,more,less){
    var key=form.getAttribute('data-dkey'),iid=iidOf(form),q=pic(did),part=!!reading[did]||q.unread;
    filing[did]=(filing[did]||0)+1;
    T.putFiles(iid,did,part?function(had){
      var cut=(less||[]).slice();
      return had.filter(function(f){
        for(var i=0;i<cut.length;i++)if(like(f,cut[i])){cut.splice(i,1);return false;}      /* 같은 파일을 둘 붙였으면 뺀 만큼만 */
        return true;
      }).concat(more||[]);
    }:pfiles(q)).then(function(p){
      filing[did]--;delete lostPic[did];own(key);
      if(part)catchUp(key);else q.pic=p;
    },function(){
      filing[did]--;q.pic=(T.load(iid)[did]||{}).pic||'';
      if(q.imgs.length)lostPic[did]=1;
      own(key);
    });
  }
  /* 폼이 새로 섰다(목록·판을 다시 받음, 시트의 복제) — 만진 폼이 살아 있으면 그것을, 아니면 기기의 초안을 채운다. 유예 중이어도 채운다 */
  function seat(nf){
    var key=nf.getAttribute('data-dkey'),iid=iidOf(nf),of=live[key],any=false,all;if(!key||!iid)return;
    if(!heard[iid]){heard[iid]=1;T.on(iid,function(a){
      if(window.esqDecSend.moved(function(){return seen(key);},function(){follow(iid,a);}))allAt=Date.now();      /* 누름 막이는 「제안대로 고르기」의 것을 함께 쓴다 */
    });}
    if(rootOf(nf)&&asked(nf)){
      var freed=didsOf(nf).filter(function(d){return told[d]&&asked(nf)>=told[d].at;});
      freed.forEach(function(d){delete told[d];delete gone[d];});
      if(freed.length)resay(key);
      sweep(nf,iid,asked(nf));
    }
    all=T.load(iid);
    follow(iid,all);
    didsOf(nf).forEach(function(d){
      if(gone[+d])return;
      if(of!==nf&&alive(of)&&carry(of,nf,d))any=true;
      else if(all[d]){apply(nf,d,all[d]);any=true;if(!waits[key]&&!flying[+d])kept[d]=T.sig(all[d],d);}
      var q=PICS[d];if(!q)return;
      any=true;
      if((held(q)||q.failed||q.stopped)&&!spare(nf))nf.setAttribute('data-dirty','1');
      paintPics(nf,d);
    });
    /* 시트·판의 복제본은 원본에서 글자를 베껴 온다 — 「보낼 답」 줄은 늘 제 폼에서 다시 쓴다 */
    if(any||!spare(nf))refresh(nf);
    if(any){unfold(nf);own(key);}
    /* 새 목록이 결정 하나를 뺐다 — 열려 있는 판이 그것을 말한다 */
    if(rootOf(nf))formsOf(key).forEach(function(f){if(f!==nf&&!spare(f)&&answered(f).length)refresh(f);});
  }
  /* 이 조각을 서버에 청한 때 — 조각을 끼운 쪽이 뿌리에 적어 둔다(`__asked`, web/flow.js). 모르면 0 이고 그때는 지우지 않는다 */
  function asked(el){for(var n=el;n;n=n.parentNode)if(n.__asked)return n.__asked;return 0;}
  /* 답한 결정의 초안을 지운다. t 보다 새 초안은 저장이 건너뛴다. 판 조각은 청한 때 읽은 것이라 거기 없는 결정은 답한 것이다. 목록은 콘솔이 미리
     지어 둔 것일 수 있어(이슈 #20669) 목록이 아는 결정(번호가 목록의 것보다 작다)과 오래된 초안만 지운다 */
  function sweep(form,iid,t){
    var ds=didsOf(form);
    if(form.closest('[data-panel]')){T.sweep(iid,ds,null,t);return;}
    T.sweep(iid,ds,T.known(iid,ds),t);
  }
  /* 열린 결정이 하나도 없는 판 — 그 이슈의 남은 초안을 걷는다. 폼이 없는 까닭은 여럿이라(남의 요청의 물음은 열려 있어도 안 그린다) 서버가
     다 답했다고 적은 판(`data-dec-none`, flow_view.py)만 믿는다 */
  function swept(n){
    var p=n.matches('[data-panel]')?n:n.querySelector('[data-panel]'),t=p&&asked(p),iid=t&&p.hasAttribute('data-dec-none')?p.getAttribute('data-panel'):'';
    if(/^\d+$/.test(iid)&&!p.querySelector('form.dp[data-iid="'+iid+'"]'))T.sweep(iid,[],null,t);
  }
  /* 처음 받은 쪽 — 「뒤로」가 HTTP 캐시의 옛 쪽을 냈으면 그 목록을 믿지 않는다. 셸 번들(`wdFresh`)이 실린 뒤에 잰다 */
  function first(){
    var F=window.wdFresh,nav=null;
    try{nav=performance.getEntriesByType('navigation')[0];}catch(x){nav=null;}
    if(!OPENED||!F||!F.pure||!F.pure.cachedBack||F.pure.cachedBack(nav))return;
    [].forEach.call(document.querySelectorAll('form.dp[data-iid]'),function(f){if(rootOf(f)&&!asked(f))sweep(f,iidOf(f),OPENED);});
  }
  /* 셸 번들(`wdKeep`)은 이 파일보다 늦게 실린다. 셸이 이미 그 결정의 답을 들고 있으면 처음부터 잠가 세운다 */
  document.addEventListener('DOMContentLoaded',function(){first();
    [].forEach.call(document.querySelectorAll('form.dp[data-dkey]'),function(f){var k=f.getAttribute('data-dkey');if(rootOf(f)&&shellOf(k).length)resay(k);});
    Object.keys(heard).forEach(function(i){own('dec-'+i);});});
  /* 파일 더하기 — 그림이든 아니든 받는다(이슈 #20600). 미리보기 주소는 그림만 */
  function addPics(form,did,list){
    var q=pic(did),add=[].slice.call(list||[]);if(!add.length||held(q)||waitOf(form.getAttribute('data-dkey'),form))return;   /* 유예 중인 답에는 그림이 타지 않는다 */
    add.forEach(function(f){var im=shot(f);im.fresh=true;q.imgs.push(im);});
    q.msg='';q.failed='';q.stopped=false;
    var key=form.getAttribute('data-dkey');
    if(key)live[key]=form;
    form.setAttribute('data-dirty','1');hand[did]=1;
    keepPics(form,did,add);drawPics(key,did);wrote(form);
  }
  document.addEventListener('change',function(e){
    var t=e.target;if(!t||!t.matches||!t.matches('input[data-dp-pick]'))return;
    var form=t.closest('form.dp'),f=t.closest('fieldset.dp-d');if(!form||!f)return;
    addPics(form,f.getAttribute('data-did'),t.files);t.value='';
  });
  document.addEventListener('click',function(e){
    var t=e.target,b;if(!t||!t.closest)return;
    var form=t.closest('form.dp'),f=t.closest('fieldset.dp-d');if(!form||!f)return;
    var did=f.getAttribute('data-did'),q=pic(did);
    if((b=t.closest('[data-dp-x]'))){
      e.preventDefault();if(held(q))return;
      var im=q.imgs.splice(+b.getAttribute('data-dp-x'),1)[0];
      try{if(im&&im.url)URL.revokeObjectURL(im.url);}catch(x){}
      q.msg='';if(!q.imgs.length){q.failed='';q.stopped=false;}
      keepPics(form,did,null,im?[im.file]:[]);drawPics(form.getAttribute('data-dkey'),did);wrote(form);return;
    }
    if((b=t.closest('[data-dp-clear]'))){
      e.preventDefault();if(held(q))return;
      var all=pfiles(q);unpick(q);q.msg='';q.failed='';q.stopped=false;
      keepPics(form,did,null,all);drawPics(form.getAttribute('data-dkey'),did);wrote(form);return;
    }
    if((b=t.closest('[data-dp-abort]'))){
      e.preventDefault();
      if(q.sending&&q.sending.h)q.sending.h.stop();
      else if(q.sending){   /* 열림 확인 중 — 보내지 않는다. 보내는 중 표식도 바로 걷어 다시 누르면 다시 간다 */
        var run=q.sending.run;q.sending=null;q.stopped=true;delete flying[+did];run.free();drawPics(form.getAttribute('data-dkey'),did);formsOf(form.getAttribute('data-dkey')).forEach(refresh);
      }
    }
  });
  /* 판 위 붙여넣기·끌어 놓기가 갈 블록 {form, f} — 누른 자리의 블록, 결정이 하나면 그 블록, 여럿이면 파일 줄을 편 블록이 하나일 때 그
     블록. 판 밖이면 null, 판 위지만 블록을 못 정하면 f 가 비었다 */
  function dest(t){
    if(!t||!t.closest)return null;
    var form=t.closest('form.dp');
    if(!form){var bx=t.closest('.rp-panel,.sheet.on,.wf-panel');form=bx?bx.querySelector('form.dp'):null;}
    if(!form)return null;
    var f=t.closest('fieldset.dp-d'),all=form.querySelectorAll('fieldset.dp-d');
    if(!f&&all.length===1)f=all[0];
    if(!f){var op=[].filter.call(all,function(x){var d=x.querySelector('details.dp-phd');return d&&d.open;});if(op.length===1)f=op[0];}
    return {form:form,f:f||null};
  }
  document.addEventListener('paste',function(e){
    var cd=e.clipboardData;if(!cd||!cd.files||!cd.files.length)return;
    var d=dest(e.target);if(!d||!d.f)return;
    addPics(d.form,d.f.getAttribute('data-did'),cd.files);
    if(!cd.getData('text/plain'))e.preventDefault();
  });
  /* 끌어 놓기(이슈 #20600, 데스크톱) — 놓을 블록에 테(`dp-drop`)를 두른다. 잡기 단계에서 먼저 받는다: 목록 화면의 「끌어서 새 이슈」
     (web/newissue_hook.js)나 브라우저의 파일 열기로 새면 고른 것을 잃는다. 블록을 못 정하거나 그 답이 나가는 중이면 놓기만 먹는다.
     판 밖의 끌기와 파일이 아닌 끌기는 손대지 않는다 */
  var dropF=null;
  function dropMark(f){if(dropF===f)return;if(dropF)dropF.classList.remove('dp-drop');dropF=f;if(f)f.classList.add('dp-drop');}
  function dropTo(e){
    var dt=e.dataTransfer,d=dt&&dt.types&&[].indexOf.call(dt.types,'Files')>=0?dest(e.target):null;
    if(d&&d.f&&(waitOf(d.form.getAttribute('data-dkey'),d.form)||held(pic(d.f.getAttribute('data-did')))))d.f=null;
    dropMark(d?d.f:null);
    if(d){e.preventDefault();e.stopPropagation();}
    return d;
  }
  document.addEventListener('dragover',function(e){var d=dropTo(e);if(d)e.dataTransfer.dropEffect=d.f?'copy':'none';},true);
  /* 요소를 건널 때마다 오는 신호라 창을 벗어날 때만 테를 걷는다 */
  document.addEventListener('dragleave',function(e){if(!e.relatedTarget&&(e.clientX<=0||e.clientY<=0||e.clientX>=innerWidth||e.clientY>=innerHeight))dropMark(null);},true);
  document.addEventListener('dragend',function(){dropMark(null);},true);
  document.addEventListener('drop',function(e){
    var d=dropTo(e);dropMark(null);
    if(d&&d.f)addPics(d.form,d.f.getAttribute('data-did'),e.dataTransfer.files);
  },true);

  /* 그림 블록 보내기 — 블록마다 차례로. 보내기 바로 앞에 그 결정이 아직 열렸나 잰다(`handle_answer` 는 열린지 보지 않는다) */
  function sendPhotos(sh,go){
    var X=window.esqDecSend,S=window.esqSwipe,toast=function(t){if(S)S.toast(t);},key=sh.key,form=sh.form,iid=sh.iid;
    if(!X){toast('파일 붙인 답을 보낼 수 없다 — 화면을 새로 읽는다');return;}
    sync(key);
    if(sh.lb.disabled){toast(sh.lb.text);return;}
    var WDB=window.WD_BASE||'',all=listOf(part(sh,free(key)));
    var list=all.filter(function(q){return q.img;}),later=[];
    all.forEach(function(q){if(!q.img)later=later.concat(q.dids.map(String));});      /* 파일 답이 끝나면 나갈 나머지 */
    if(!list.length)return;
    var row=rootOf(go)||original(key),rp=!!(row&&row.matches('.rp-row')),sent=[],miss=0;
    /* 올리는 동안 판이 다시 그려진다 — 칠하기는 같은 결정의 모든 폼에, 읽기는 지금 보이는 폼(fm)에서 */
    function fm(){
      var l=formsOf(key);
      return l.filter(function(f){return f.getClientRects().length>0;})[0]||l[0]||form;
    }
    function draw(did){drawPics(key,did);formsOf(key).forEach(refresh);}
    function note(){if(sent.length&&window.esqRecent)window.esqRecent.add(iid,'answer',{dids:sent.slice()});}
    /* 입력 표지(이슈 #20004 설계 2.6) — 그림 없는 답과 같다: 누른 즉시 행 머리 「답함 · 보내는 중」·결정마다 다른 화면 칸, 블록이
       받아지거나 다른 곳에서 답했으면 그 칸을 빼고, 실패·멈춤이면 표지를 걷고 남은 칸을 다 뺀다 */
    var wait={};
    function out(did){if(wait[did]){delete wait[did];fr('pendDone',did);}}
    function outAll(){Object.keys(wait).forEach(out);}
    /* 올리는 동안 목록이 다시 그려지면 행이 갈린다 — 표지는 지금 문서의 원본 행에 */
    function mark(state,at){var r=row&&row.isConnected?row:original(key)||row;if(r)fr('mark',r,state,at);}
    mark('sending');
    /* 보낼 결정을 나머지까지 모두 잠근다 — 본문은 이미 떠 두었으니, 차례를 기다리는 동안 고친 답은 나가지 않고 받아진 뒤 지워진다. 멈추거나
       실패하면 푼다 */
    var run={free:function(){
      list.map(function(j){return String(j.dids[0]);}).concat(later).forEach(function(d){var q=pic(d);if(q.wait!==run)return;q.wait=null;delete flying[+d];drawPics(key,d);});
    }};
    later.forEach(function(d){pic(d).wait=run;flying[+d]=1;});
    list.forEach(function(j){var d=String(j.dids[0]);wait[d]=1;fr('pendPut',iid,d);pic(d).wait=run;flying[+d]=1;});
    list.map(function(j){return String(j.dids[0]);}).concat(later).forEach(function(d){drawPics(key,d);});
    function after(){
      note();outAll();run.free();
      var Sh=window.esqSheet;
      if(!sent.length&&!later.length){
        /* 보낸 것이 없다 — 다른 곳에서 이미 답했다(열림 확인). 받은 척하지 않는다: 판·시트를 두고(블록에 그 줄이 서 있다) 알리고
           목록만 다시 받는다 */
        if(miss)toast(X.GONE);
        mark(null);
        if(rp)refetchTodo();else if(window._wfAnswered&&row)window._wfAnswered(row);
        formsOf(key).forEach(refresh);
        return;
      }
      if(fm().closest('.sheet')&&Sh&&Sh.isOpen&&Sh.isOpen())Sh.close('act');
      if(later.length){   /* 나머지는 유예로 — 처음 누를 때 뜬 그대로. 그새 목록이 갈렸으면 지금 문서의 행에 매단다 */
        formsOf(key).forEach(refresh);
        if(S)send(part(sh,function(m){return later.indexOf(m.did)>=0;}),(row&&row.isConnected?row:original(key))||row,S);
        return;
      }
      var woke=wakes(fm());
      delete live[key];
      /* 받아졌다 — 「저장됨 HH:MM」을 2초 보인 뒤 알리고 다음 행·다시 받기(그림 없는 답의 onSent 와 같은 박자) */
      mark('saved',new Date());
      setTimeout(function(){
        toast('#'+iid+' 파일과 함께 답을 보냈다 — '+(woke?'세션이 이어 뜬다. ':'')
              +'되돌리려면 이슈 정보의 기록에서 「답 고치기」'+(miss?' · '+miss+'건은 이미 답해 보내지 않았다':''));
        if(rp&&!(S&&S.phone&&S.phone())&&window.esqRowPanel){   /* 판이 쥔 행이 사라지기 전에 다음 행으로(「이미 답했다」가 서지 않게) */
          var n=nextRow(row);
          if(n)window.esqRowPanel.open(n,true);else window.esqRowPanel.note('손댈 것을 다 끝냈다');
        }
        if(rp)refetchTodo();else if(window._wfAnswered&&row)window._wfAnswered(row);
      },SAVED_MS);
    }
    /* keep: 재는 동안 멈춘 뒤 사람이 다시 누른 보내기가 돈다 — 그 보내기의 표지는 걷지 않는다 */
    function halt(keep){run.free();note();outAll();if(!keep)mark(null);formsOf(key).forEach(refresh);catchUp(key);}
    function next(i){
      if(i>=list.length){after();return;}
      var job=list[i],did=String(job.dids[0]),q=pic(did);
      q.wait=null;
      var s=q.sending={h:null,run:run,loaded:0,total:q.imgs.reduce(function(t,im){return t+(im.file.size||0);},0)};
      q.failed='';q.stopped=false;q.msg='';flying[+did]=1;
      draw(did);
      X.check(WDB+'/issues/'+iid+'/talk/deccard',did,function(ok){
        if(q.sending!==s){if(!q.sending)delete flying[+did];halt(!!q.sending);return;}   /* 재는 동안 [그만] — 그 뒤 다시 누른 보내기는 건드리지 않는다 */
        if(ok===false){
          delete flying[+did];gone[+did]=1;drop(iid,did,true);q.sending=null;q.msg=X.GONE;miss++;out(did);
          draw(did);next(i+1);return;
        }
        var pairs=[];new URLSearchParams(job.data).forEach(function(v,k){pairs.push([k,v]);});
        s.h=X.upload({url:job.action,pairs:pairs,files:q.imgs.map(function(im){return im.file;}),
          onProgress:function(l,tot){if(q.sending!==s)return;s.loaded=l;s.total=tot;formsOf(key).forEach(function(f){paintProg(f,did);});},
          onOk:function(){
            if(q.sending!==s)return;
            delete flying[+did];gone[+did]=1;sent.push(+did);X.settled([did]);drop(iid,did);q.sending=null;out(did);
            draw(did);next(i+1);
          },
          onFail:function(why){if(q.sending!==s)return;delete flying[+did];q.sending=null;q.failed=why;drawPics(key,did);halt();toast(FAIL);},
          onStop:function(){if(q.sending!==s)return;delete flying[+did];q.sending=null;q.stopped=true;drawPics(key,did);halt();}});
      });
    }
    next(0);
  }
  /* 뜬 판을 곧 올 원본의 누름에 넘긴다 — 셸이 판을 닫고 원본을 누른다. 잠긴 단추에는 누름이 가지 않으니 원본의 잠금을 풀어 준다(숨은 원본은
     다른 답을 들고 있을 수 있다). 누름이 안 오면 버린다 */
  function pass(go,form){
    var key=go.getAttribute('data-dkey'),me=aim=snap(key,form);
    if(!rootOf(go))[].forEach.call(document.querySelectorAll('[data-dp-go][data-dkey="'+cssv(key)+'"]'),function(b){if(rootOf(b)&&!stale(b))b.disabled=false;});
    setTimeout(function(){if(aim===me)aim=null;sync(key);},0);
  }
  /* 주 단추(원본·판·시트 어디든) — 창 잡기 단계에서 셸이 판을 닫기 전에, 누른 단추가 선 폼을 뜬다. 그림 블록이 있으면 판을 닫지
     않고 여기서 보낸다 */
  window.addEventListener('click',function(e){
    var t=e.target,go=t&&t.closest&&t.closest('[data-dp-go]');if(!go||e.button)return;
    var key=go.getAttribute('data-dkey');if(!key)return;
    if(waitOf(key,boxForm(go)))return;   /* 유예 중이면 「지금 보내기」다 */
    var root=rootOf(go),form;
    if(root&&aim&&aim.key===key)return;   /* 판에서 넘어온 누름 — 판에서 뜬 것을 쓴다 */
    form=boxForm(go);if(!form)return;
    var pics=hasPhotos(form);
    if(pics){e.preventDefault();e.stopPropagation();}
    if(stale(go)){if(pics&&window.esqSwipe)window.esqSwipe.toast('이미 답했다 — 다른 곳에서');return;}
    if(pics)sendPhotos(snap(key,form),go);else pass(go,form);
  },true);
  /* 폼을 통째로 내는 길은 없다 — 글 칸의 Ctrl+Enter(web/keys.js `submitForm`)는 그 판의 주 단추를 누른 것이다. 그대로 두면 「보낼 답」도 유예도
     거치지 않고 폼의 값이 모두 나간다 */
  window.addEventListener('submit',function(e){
    var f=e.target;if(!f||!f.matches||!f.matches('form.dp'))return;
    e.preventDefault();
    var bs=[].filter.call(document.querySelectorAll('[data-dp-go]'),function(b){return boxForm(b)===f;});
    if(bs[0]&&!bs[0].disabled)bs[0].click();
  },true);
  /* 데스크톱 판의 Enter 주 동작(rowpanel.js `primary` — 판을 닫고 원래 단추를 누른다)도 판의 폼을 뜬다. 그림 블록이면 판의 주 단추
     누름으로 바꾼다.
     가로채는 것은 rowpanel 이 그 Enter 를 주 동작으로 받을 때뿐이다(`esqRowPanel.enterIsPrimary` — 화면이 스스로 연 판의 body
     Enter·겹창이 떠 있을 때·판 밖 단추는 아니다, 이슈 #2403 판 3). 판 안 summary 는 접이 몫이라 더 거른다 */
  window.addEventListener('keydown',function(e){
    if(e.key!=='Enter'||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||e.defaultPrevented)return;
    var R=window.esqRowPanel,t=e.target;
    if(!R||!R.enterIsPrimary||!R.enterIsPrimary(t))return;
    var pn=document.querySelector('.rp-panel:not([hidden])');if(!pn)return;
    if(t&&t.closest&&pn.contains(t)&&t.closest('summary'))return;
    var go=pn.querySelector('[data-dp-go]');
    var form=go&&boxForm(go);if(!form)return;
    if(!hasPhotos(form)){if(!e.repeat&&!go.disabled&&!waitOf(go.getAttribute('data-dkey'),form))pass(go,form);return;}   /* 누름은 rowpanel 이 한다(이어 누름 막이가 거기 있다) */
    e.preventDefault();e.stopPropagation();
    if(!e.repeat&&!go.disabled)go.click();
  },true);
})();
