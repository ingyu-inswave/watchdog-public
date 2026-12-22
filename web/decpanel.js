(function(){
  /* 결정 판 클라이언트(이슈 #2349 Task 5, 판단 26·38·39·53·54·55·80·81·82·83·85) — 서버 함수 `decision_panel.render` 가 행의 숨은
     `.rp-info` 안에 지은 폼(`form.dp`)을 읽어 주 단추의 글·잠금, 「보낼 답」 줄을 고치고, 주 동작이 눌리면 고른 값을 POST 목록으로
     바꿔 공통 엔진의 유예(`esqSwipe.defer` — 10초·남은 초 토스트·떠나면 beacon)로 보낸다. 행은 유예 동안 접지 않고 머리에
     「답함 · 보내는 중」 표지를 달며, 저장되면 「저장됨 HH:MM」을 2초 보인 뒤 접는다(이슈 #20004 설계 2.6, web/fresh.js `mark`).
     판의 폼은 복제본이다(데스크톱 오른쪽 판 `.rp-panel`, 폰 상세 시트 `.sheet`). 판·시트의 주 단추는 행의 원래 `[data-dp-go]` 를
     누르게 되어 있어(web/rowpanel.js `run`, web/swipe.js 시트 동작) 이 파일은 **원래 단추**의 누름만 받고, 값은 사람이 마지막으로
     만진 폼(없으면 행 안 원본 — 서버가 그린 처음 상태)에서 읽는다. 같은 결정의 주 단추는 어디 있든(원본·판·시트) 같은 글과
     잠금을 단다 — 원본이 잠겨 있으면 판에서 누른 것이 원본에 닿지 않는다.
     이슈 화면(#2344 판 4)은 원본 뿌리가 `.rp-row` 가 아니라 `[data-dp-root]` 다 — 데스크톱 패널의 결정 자리는 그 자체가 원본(복제
     없음)이라 거기 주 단추를 바로 받고, 받아지면 그 자리를 2초 뒤 접고 `window._wfAnswered(뿌리)`(web/flow.js)로 패널과
     목록을 다시 받는다. 폰 시트의 원본이 될 이슈 행도 같은 표식을 달면 지금 쪽 행과 같은 길(시트 주 단추 → 원본 누름)을 탄다.
     밀어 두지 않은 결정이 둘 이상이면 판 머리의 「제안대로 n건 고르기」가 빈 물음을 제안으로 채우고 「보낼 답」으로 굴린다 — 고르기만
     하고 보내지 않는다(이슈 #20056 판단 14·32). 채운 물음은 `data-filled` 표식을 달아 「채운 n건 비우기」가 그것만 비운다.
     순수 함수 `label`·`posts`·`state`·`fills`·`headLabel` 은 `window.esqDecPanel` 로 내놓는다(tests/test_decpanel_js.py 가 node 위에서 부른다). */
  if(window.esqDecPanel)return;

  /* ── 순수 함수 ── */
  /* 채울 칸과 일괄 단추 글은 대화 결정 카드와 같은 규칙이라 보내기 공용(web/decsend.js — 이 파일보다 먼저 싣는다)에 있다 */
  var fills=window.esqDecSend.fills,headLabel=window.esqDecSend.headLabel;
  function get(entries,name){
    for(var i=0;i<entries.length;i++)if(entries[i][0]===name)return String(entries[i][1]);
    return null;
  }
  /* 결정 블록 하나의 상태 — m: 블록 메타 {did, kind 'bundle'|'opt'|'free', sug(제안 값 — 묶음 '0,1'|번호|'', 서버 `data-sug`),
     sq(현 상태 유지 번호|''), nq(물음 수), parked(밀어 둠)}, entries: 폼 값 [[이름, 값]…]. 제안은 미리 고른 칸이 아니라 `sug` 에서
     읽는다 — 결정이 여럿이면 아무것도 미리 고르지 않는다(이슈 #20056 판단 8) */
  function state(m,entries){
    var did=m.did,kind=m.kind,n=+m.nq||1,sug=String(m.sug==null?'':m.sug),sugs=sug.split(','),p='d'+did+'_';
    var sqv=m.sq?get(entries,p+'sq'):null;
    /* imgs·failed·sending — 그 블록에 붙인 그림 수와 그림 답의 실패·올리는 중(이슈 #2403 판 2, 메타가 싣는다) */
    var s={kind:kind,n:n,picked:0,changed:false,sq:!!sqv,sqv:sqv||'',text:false,prop:sug!=='',propv:sug,fields:{},
           imgs:+m.imgs||0,got:m.got||'',failed:!!m.failed,sending:!!m.sending,touched:!!m.touched,over:!!m.over};
    if(kind==='bundle'){
      for(var i=0;i<n;i++){
        var v=get(entries,p+'b'+i);if(v===null||v==='')continue;
        s.picked++;s.fields['b'+i]=v;
        if(sugs[i]!==v)s.changed=true;
      }
    }else if(kind==='opt'){
      var o=get(entries,p+'opt');
      if(o){s.picked=1;s.fields.opt=o;if(sug!==o)s.changed=true;}
      /* 승인 카드의 「고칠 곳을 적는다」(이슈 #20611, m.fix) — 「글 덧붙이기」 글이나 파일이 없으면 아직 고르는 중이다(deccard.js `pick`) */
      if(o&&m.fix&&o===m.fix&&!(get(entries,'note')||'').trim()&&!s.imgs){s.need=true;s.picked=0;}
    }else{
      var t=(get(entries,p+'text')||'').trim();s.text=!!t;s.fields.text=t;
    }
    return s;
  }
  /* 보기를 다 골랐나 — 현 상태 유지 상자도 다 고른 것이다. 자유 글 결정은 고를 보기가 없다 */
  function complete(b){return !!b.sq||(b.kind!=='free'&&b.picked>=b.n);}
  /* 그림이 붙은 블록의 갈래(이슈 #2403 판 2 — 판단 15, 대화 카드 `modeOf` 와 같은 규칙, 단추 없이): 보기를 다 고르지 않았으면
     「보기 대신 이 글·파일로」('free' — 그림만으로도 다 된 블록), 사람이 그 결정의 보기를 직접 골랐으면 「고른 보기에 덧붙임」
     ('attach'), 서버가 미리 고른 제안을 손대지 않았으면 「보기 대신」(제안을 말없이 받아들이지 않는다). `touched` 는 메타가
     사람이 만진 폼의 블록 표식(`data-touched`)에서 싣는다 */
  function photoMode(b){return complete(b)&&b.touched?'attach':'free';}
  function done(b){return b.imgs>0||!!b.sq||(b.kind==='free'?!!b.text:b.picked>=b.n);}
  /* 제안 그대로 — 제안이 현 상태 유지면 그 상자가 켜진 것이 제안 그대로다(리뷰 I1). 그림이 붙은 블록은 제안 그대로가 아니다 */
  function same(b){
    if(!done(b)||!b.prop||b.imgs>0)return false;
    if(b.sq)return b.sqv!==''&&b.sqv===b.propv;
    return b.kind!=='free'&&!b.changed;
  }
  /* 주 단추 글·잠금(판단 53·81·82) — 서버 `decision_panel.go_label` 과 같은 규칙 */
  function label(blocks){
    /* 그림 답이 올라가는 중이면 잠그고, 그림 답이 실패했으면 같은 단추가 「다시 보내기」다(판단 21 — 같은 일의 단추를 둘 두지 않는다) */
    if(blocks.some(function(b){return b.sending;}))return {text:'보내는 중',disabled:true};
    /* 그림 상한을 넘은 블록이 있으면 잠근다(판단 23 = 2회차 판단 12 — 막는 줄은 그 블록 그림 줄 맨 위, 고른 그림은 남는다) */
    if(blocks.some(function(b){return b.over&&b.imgs>0;}))return {text:'파일 상한을 넘었다',disabled:true};
    if(blocks.some(function(b){return b.failed&&b.imgs>0;}))return {text:'다시 보내기',disabled:false};
    if(blocks.length===1){
      var b=blocks[0];
      if(b.sq)return {text:'현 상태 유지로 답하기',disabled:false};
      if(b.need)return {text:'고칠 곳을 적는다',disabled:true};
      if(b.imgs>0)return photoMode(b)==='free'?{text:'글·파일로 답하기',disabled:false}
                                              :{text:'고른 대로 답하기'+(b.n>1?' (물음 '+b.n+')':''),disabled:false};
      if(b.kind==='free')return {text:'답 보내기',disabled:!b.text};
      if(b.picked<b.n)return {text:'물음 '+b.n+'개 중 '+b.picked+'개 골랐다',disabled:true};
      return {text:(same(b)?'제안대로 답하기':'고른 대로 답하기')+(b.n>1?' (물음 '+b.n+')':''),disabled:false};
    }
    var n=blocks.length,m=blocks.filter(done).length;
    if(m<n)return {text:'답하기 (결정 '+n+' 중 '+m+')',disabled:m===0};
    return {text:(blocks.every(same)?'제안대로 답하기':'고른 대로 답하기')+' (결정 '+n+')',disabled:false};
  }
  function enc(pairs){return pairs.map(function(kv){return encodeURIComponent(kv[0])+'='+encodeURIComponent(kv[1]);}).join('&');}
  /* 결정 하나의 답 칸(판단 80, `handle_answer` 와 `answers` 끝점이 같은 뜻으로 읽는다) — 현 상태 유지 `opt=<번호>`·`sq=1`, 묶음 `b0..`, 한
     물음 `opt`, 자유 글 `text`. 덧붙인 글(note)은 묶음만 `note` 이고 나머지는 `text` 다 */
  function fieldsOf(m,s,note){
    var p=[],i;
    if(s.sq){p.push(['opt',s.sqv],['sq','1']);if(note)p.push(['text',note]);}
    else if(m.kind==='bundle'){for(i=0;i<s.n;i++)p.push(['b'+i,s.fields['b'+i]]);if(note)p.push(['note',note]);}
    else if(m.kind==='opt'){p.push(['opt',s.fields.opt]);if(note)p.push(['text',note]);}
    else p.push(['text',[s.fields.text,note].filter(Boolean).join(' — ')]);
    return p;
  }
  /* 요청 하나의 본문 상한 — 떠날 때 내는 beacon 과 keepalive 가 64KB 를 넘으면 브라우저가 버린다(web/swipe.js `small` 과 같은 값) */
  var MAX_BODY=60000;
  /* 폼 값 → POST 목록 [{action, data(urlencoded 글), dids}]. 다 된 결정만. 그림 없는 답은 몇 건이든 `answers` 요청 하나다(이슈 #20056
     판단 26) — 결정마다 `d=<id>` 와 `d<id>_<칸>`. 서버는 열린 결정에만 답하고 세션에는 끝에 한 번 알린다. 본문이 상한을 넘을 때만
     결정 단위로 나눈다(답을 잃지 않는 것이 한 번에 전하는 것보다 먼저다). `dids` 는 그 POST 가 답하는 결정 id 들이다 — 일부만
     받아졌을 때 받아진 결정을 다시 보내지 않게(리뷰 I2) */
  function posts(meta,entries,token,iid,back,WDB){
    WDB=WDB||'';   /* 주소 접두(window.WD_BASE) */
    var note=(get(entries,'note')||'').trim(),head=enc([['token',token],['back',back]]),imgs=[],out=[],cur=null;
    meta.forEach(function(m){
      var s=state(m,entries);if(!done(s))return;
      /* 그림이 붙은 블록(이슈 #2403 판 2) — 늘 그 결정의 answer 하나, `img:true` 표시(부르는 쪽이 그림 파트를 붙여 XHR 로 바로
         보낸다 — 유예·beacon 을 타지 않는다). `back` 은 싣지 않는다 — 서버가 결정 화면으로 돌려보내야 받아짐을 읽는다
         (web/decsend.js). 「보기 대신」이면 글만(자유 글 결정은 그 칸 글과 덧붙인 글), 「덧붙임」이면 고른 칸 그대로 */
      if(s.imgs>0){
        var q=[['token',token]],t=m.kind==='free'?[s.fields.text,note].filter(Boolean).join(' — '):note;
        if(photoMode(s)!=='free')q=q.concat(fieldsOf(m,s,note));
        else if(t)q.push(['text',t]);
        imgs.push({action:WDB+'/decisions/'+m.did+'/answer',data:enc(q),dids:[+m.did],img:true});
        return;
      }
      var one='&'+enc([['d',m.did]].concat(fieldsOf(m,s,note).map(function(kv){return ['d'+m.did+'_'+kv[0],kv[1]];})));
      if(!cur||cur.data.length+one.length>=MAX_BODY){
        cur={action:WDB+'/issues/'+[iid,'decisions','answers'].join('/'),data:head,dids:[]};out.push(cur);
      }
      cur.data+=one;cur.dids.push(+m.did);
    });
    return out.concat(imgs);
  }
  window.esqDecPanel={label:label,posts:posts,state:state,photoMode:photoMode,fills:fills,headLabel:headLabel};

  /* ── DOM 연결(문서 위임 — 원본·판·시트 어디서나) ── */
  var live={};   /* 결정 열쇠(data-dkey) → 사람이 마지막으로 만진 폼 */
  var gone={};   /* 결정 id → 1 — 받아진 보내기의 결정(일부만 받아진 것도, 리뷰 I2) */
  /* 결정 id → 1 — 10초 유예 중이거나 POST 가 아직 오가는 결정. 그 사이 같은 결정이 다시 답할 수 있는 꼴로 서도(데스크톱 패널을
     다시 받음, 폰 거르기 칸이 목록을 갈아 접힌 행이 열린 새 행으로) 두 번째 누름이 POST 를 또 보내지 않게 한다 — 그림 답이 가는
     `handle_answer` 는 열린 결정인지 보지 않아 덮어쓰고, 그림 없는 답이 가는 `answers` 는 둘째를 거절해 다 받아졌는데 「받지 않은 답이
     있다」고 말한다. 되돌리기·거절이면 풀고, 받아지면 gone 으로 */
  var flying={};
  /* 붙인 그림(이슈 #2403 판 2) — 폼 → {결정 id: {imgs:[{file,url,fresh}], msg, failed, stopped, sending}}. 판·시트는 복제본이라
     파일 입력의 고른 파일은 복제되지 않는다 — 그림은 사람이 만진 그 폼에 매달아 두고, 보낼 때도 값 읽기와 같은 폼(`formFor`)에서
     꺼낸다. 그 폼이 문서에서 떨어지면(판을 다시 열면 새로 복제한다) 고른 보기와 함께 그림도 놓는다 */
  var PICS=window.WeakMap?new WeakMap():null;
  /* 결정 열쇠(data-dkey) → 그림 상태(PICS)를 쥔 폼. 판이 다시 그려져 그 폼이 떨어지면 `adopt` 가 새 폼으로 옮기고 여기를 고친다 —
     올리기 콜백(`sendPhotos`)은 이것으로 지금 폼을 찾는다(이슈 #2403 판 3) */
  var holder={};
  function refetchTodo(){if(window.nxRefetch)window.nxRefetch(document.querySelector('.nw-todo[data-src]'));}
  /* 입력 표지(이슈 #20004 설계 2.6) — web/fresh.js 의 window.wdFresh(mark·pendPut·pendDone). 셸 번들이 이 파일 뒤에 실리니
     부를 때마다 찾는다. 없으면(셸 밖 시험 쪽) 표지 없이 보낸다 */
  function fr(name,a,b,c){var F=window.wdFresh;if(F&&typeof F[name]==='function'){try{F[name](a,b,c);}catch(x){}}}
  var FAIL='못 보냈다 — 다시 눌러 주세요',SAVED_MS=2000;
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function cssv(v){return window.CSS&&CSS.escape?CSS.escape(v):v;}
  function metaOf(form){
    var ph=PICS?PICS.get(form):null;
    return [].map.call(form.querySelectorAll('fieldset.dp-d'),function(f){
      var did=f.getAttribute('data-did'),q=ph&&ph[did],X=window.esqDecSend;
      return {did:did,fix:f.getAttribute('data-fix')||'',kind:f.getAttribute('data-kind'),sug:f.getAttribute('data-sug')||'',sq:f.getAttribute('data-sq')||'',
              nq:+f.getAttribute('data-nq')||1,parked:f.hasAttribute('data-parked'),el:f,
              imgs:q?q.imgs.length:0,got:q&&X?X.gotText(pfiles(q)):'',failed:!!(q&&q.failed),sending:!!(q&&q.sending),touched:f.hasAttribute('data-touched'),
              over:!!(q&&q.imgs.length&&X&&X.overText(pfiles(q),X.limitsOf(f.querySelector('[data-dp-tray]'))))};
    });
  }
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
  /* 쓸 폼 — 만진 폼이 문서에 붙어 있으면 그것, 아니면 누른 뿌리(root, 없으면 원본 뿌리) 안 폼 */
  function formFor(key,root){
    var f=live[key];if(f&&f.isConnected)return f;
    var row=root||original(key);return row?row.querySelector('form.dp'):null;
  }
  function look(form){
    var meta=metaOf(form),en=entriesOf(form);
    return {meta:meta,en:en,blocks:meta.map(function(m){return state(m,en);})};
  }
  /* 「보낼 답」 줄 — 고른 보기 머리를 굵게. 결정이 여럿이면 「보낼 답 n건」 아래 나갈 결정마다 「제목: 답」, 끝에 안 나가는 결정의 제목
     (서버 `_send` 와 같은 꼴, 이슈 #20056 판단 32). 방금 보낸 결정(gone)은 판을 다시 받기 전이라도 어느 쪽에도 적지 않는다 */
  function sendLine(form,L){
    var go=[],rest=[],many=L.meta.length>1;
    L.meta.forEach(function(m,i){
      var b=L.blocks[i],heads=[];
      if(b.sq){var c=m.el.querySelector('input[name="d'+m.did+'_sq"]');heads.push(c?c.getAttribute('data-head')||'':'');}
      else if(m.kind==='free'){if(b.text)heads.push(b.fields.text);}
      else [].forEach.call(m.el.querySelectorAll('input[type=radio]'),function(r){if(r.checked)heads.push(r.getAttribute('data-head')||'');});
      var got=heads.length?heads.map(function(h){return '<b>'+esc(h)+'</b>';}).join(' · '):'고른 보기 없음';
      if(b.need&&!many)got+=' — 고칠 곳을 적어야 나간다';
      /* 그림이 붙은 블록 — 「보기 대신」이면 고른 보기 대신 글·파일, 「덧붙임」이면 고른 보기에 붙인 것(`b.got` — 「그림 n장 · 파일 m개」)을 덧붙인다 */
      if(b.imgs>0)got=(photoMode(b)==='free'?'<b>글·파일</b>':got)+' · '+b.got;
      if(!many){go.push(got);return;}
      if(gone[+m.did])return;
      var t=m.el.querySelector('.dp-dt'),ti=esc(t?t.textContent:'');
      if(done(b))go.push(ti+': '+got);else rest.push(ti);
    });
    if(!many)return '보낼 답 — '+go.join('');
    return ['<b>보낼 답 '+go.length+'건</b>'].concat(go,rest.length?'안 보내는 결정 — '+rest.join(', '):'안 보내는 결정 없음').join('<br>');
  }
  /* 「이미 답했다 — 다른 곳에서」가 선 자리(이슈 화면 패널 판 — web/flow.js `gone`, 폰 시트 — 아래 watch)의 주 단추는 보기를
     바꿔도 잠긴 채다 */
  function stale(el){var g=el.closest(ROOT+',.sheet');return !!(g&&g.querySelector('.rp-gone'));}
  /* 한 결정 이슈의 주 단추(원본·판·시트 모두)를 쓸 폼의 상태로 맞춘다 */
  var waits={};   /* 결정 열쇠 → 유예 중이거나 보내는 중인 지연 실행(swipe.js `defer` 가 돌려준 것) */
  function sync(key,root){
    var form=formFor(key,root);if(!form)return null;
    var L=look(form),lb=label(L.blocks),w=waits[key];
    /* 유예 중이면 같은 단추가 「지금 보내기」다(이슈 #20024) — 그 답은 이미 떠 두었으니 보기는 잠근다 */
    if(w)lb=w.done?{text:w.saved?'저장됨':'보내는 중',disabled:true}:{text:'지금 보내기',disabled:false};
    [].forEach.call(document.querySelectorAll('[data-dp-go][data-dkey="'+cssv(key)+'"]'),function(b){
      b.textContent=lb.text;b.disabled=lb.disabled||stale(b);
    });
    [].forEach.call(document.querySelectorAll('form.dp[data-dkey="'+cssv(key)+'"]'),function(f){f.inert=!!w;});
    return {form:form,L:L,lb:lb};
  }
  function dim(c){
    var d=c.closest('fieldset.dp-d');
    if(d)[].forEach.call(d.querySelectorAll('.dp-q:not(.dp-or):not(.dp-pics)'),function(q){q.classList.toggle('off',!!c.checked);});
  }
  /* 「고칠 곳을 적는다」 가 켜진 동안 「글 덧붙이기」 가 고칠 곳 칸이다 — 고른 그 손에 접이를 펴고 초점을 준다. 화살표 키로 보기를 훑는
     중이면 초점은 두고 펴기만 한다 */
  var arrowed=false;
  document.addEventListener('keydown',function(e){arrowed=/^Arrow/.test(e.key||'');},true);
  document.addEventListener('pointerdown',function(){arrowed=false;},true);
  function toFix(t,form){
    var ta=form.querySelector('textarea[name=note]');if(!ta)return;
    var on=[].some.call(form.querySelectorAll('fieldset.dp-d[data-fix]'),function(f){
      var c=f.querySelector('input[type=radio]:checked');return !!c&&c.value===f.getAttribute('data-fix');});
    ta.placeholder=on?'고칠 곳':'';
    var b=t.closest('fieldset.dp-d');
    if(!on||!t.checked||!b||t.value!==b.getAttribute('data-fix'))return;
    ta.closest('details').open=true;
    if(!arrowed)ta.focus();
  }
  function touched(e){
    var t=e.target,form=t&&t.closest&&t.closest('form.dp');if(!form)return;
    var key=form.getAttribute('data-dkey');if(!key)return;
    form.setAttribute('data-dirty','1');   /* 시트 안 좌우 넘김을 멈춘다(web/swipe.js, 판단 85) */
    live[key]=form;
    /* 사람이 그 결정의 보기를 만졌다 — 그림 블록의 갈래(`photoMode`)가 덧붙임이 된다. 판·시트는 복제본이라 표식은 만진 그 폼의
       블록에 단다(쓸 폼 `formFor` 와 같은 폼) */
    if(t.matches&&t.matches('input[type=radio],input[type=checkbox]')){var tb=t.closest('fieldset.dp-d');if(tb)tb.setAttribute('data-touched','1');}
    /* 사람이 다시 고른 물음은 채운 표식이 떨어진다 — 「채운 n건 비우기」가 비우지 않는다(이슈 #20056 판단 17) */
    var fq=t.closest('.dp-q[data-filled]');if(fq)fq.removeAttribute('data-filled');
    /* 현 상태 유지를 켜면 그 결정의 다른 물음을 흐린다(판단 38·39) */
    if(t.name&&/_sq$/.test(t.name))dim(t);
    refresh(form);
    if(e.type==='change'&&t.type==='radio')toFix(t,form);
    /* 보기를 바꾸면 그림 블록의 갈래 한 줄이 바뀐다 */
    var ph=PICS&&PICS.get(form);if(ph)Object.keys(ph).forEach(function(d){paintPics(form,d);});
  }
  document.addEventListener('change',touched);
  document.addEventListener('input',touched);
  /* 채워진 보기를 사람이 그대로 다시 누르면 change 가 오지 않는다 — 그것도 사람이 고른 것이다 */
  document.addEventListener('click',function(e){
    var t=e.target;if(t&&t.matches&&t.matches('form.dp .dp-q[data-filled] input[type=radio]'))touched(e);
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
    var form=b.closest('form.dp'),key=form.getAttribute('data-dkey'),fill=b.getAttribute('data-act')!=='clear',ph=PICS&&PICS.get(form);
    if(stale(b)||ph&&Object.keys(ph).some(function(d){return !!ph[d].sending;}))return;
    allAt=Date.now();
    if(fill)fillAll(form);else clearFilled(form);
    form.setAttribute('data-dirty','1');live[key]=form;
    refresh(form);
    if(ph)Object.keys(ph).forEach(function(d){paintPics(form,d);});
    var sl=form.querySelector('[data-send]');if(fill&&sl&&sl.scrollIntoView)sl.scrollIntoView({block:'nearest'});
  });

  /* 이 판을 보낸 뒤 세션이 이어 뜨나 — 이어 발사는 열린 결정이 하나도 안 남아야 뜬다. 일부만 보냈거나 밀어 둔 결정이 남으면 그렇게
     말하지 않는다 */
  function wakes(form){
    return form.getAttribute('data-word')==='답하면 세션이 이어 뜬다'&&metaOf(form).every(function(m){return !!gone[+m.did];});
  }
  /* 다음 보이는 행 — 같은 절, 접히지 않은 것, 문서 순서로 뒤 */
  function shown(el){return !!el&&el.getClientRects().length>0&&el.style.height!=='0px'&&el.style.display!=='none';}
  function nextRow(row){
    var sect=row.closest('section')||row.parentNode;
    var rs=[].slice.call(sect.querySelectorAll('.rp-row'));
    for(var i=rs.indexOf(row)+1;i<rs.length;i++)if(rs[i]!==row&&shown(rs[i])&&!rs[i].closest('.rp-panel,details:not([open])'))return rs[i];
    return null;
  }
  document.addEventListener('click',function(e){
    var t=e.target,go=t&&t.closest&&t.closest('[data-dp-go]');if(!go)return;
    var row=rootOf(go);if(!row)return;   /* 원본만 — 판·시트의 복제는 셸이 원본을 누르게 한다 */
    /* rp: 지금 쪽 행. 아니면 이슈 화면 뿌리(`[data-dp-root]`) — 보낸 뒤 손댈 것 대신 흐름 목록·패널을 다시 받고
       (web/flow.js `_wfAnswered`), 데스크톱 판이 다음 행으로 가지 않는다(이슈 #2344 판 4) */
    var rp=row.matches('.rp-row');
    e.preventDefault();
    var S=window.esqSwipe,key=go.getAttribute('data-dkey');
    if(stale(go)){if(S)S.toast('이미 답했다 — 다른 곳에서');return;}
    if(S&&waits[key]){S.now(waits[key]);return;}   /* 유예 중 한 번 더 — 기다리지 않고 보낸다(이슈 #20024) */
    var st=sync(key,row);if(!st||!S)return;
    if(st.lb.disabled){S.toast(st.lb.text);return;}
    var refetch=rp?refetchTodo:function(){if(window._wfAnswered)window._wfAnswered(row);};
    var form=st.form,iid=form.getAttribute('data-iid')||'';
    var tok=form.querySelector('input[name=token]'),bk=form.querySelector('input[name=back]');
    /* 앞서 받아진 결정(gone — 함께 보낸 그림 답, 나눠 보낸 앞 요청)은 다시 보내지 않는다 — 판을 다시 받기 전에 또 눌러도 같은 답이
       두 번 가지 않게 */
    var meta=st.L.meta.filter(function(m){return !gone[+m.did]&&!flying[+m.did];});
    var blocks=meta.map(function(m){return st.L.blocks[st.L.meta.indexOf(m)];});
    var list=posts(meta,st.L.en,tok?tok.value:'',iid,bk?bk.value:'now',window.WD_BASE||'');
    if(!list.length){
      /* 보내는 중인 결정 — 다시 받지 않는다. 유예 토스트가 서 있으면 새 토스트를 띄우지 않는다(토스트를 걷으면 엔진이 유예를
         그 자리에서 보내 되돌릴 길이 없어진다 — swipe.js toast) */
      if(st.L.meta.some(function(m){return flying[+m.did];})){if(!S.pending())S.toast('답을 보내는 중이다');}
      else if(meta.length<st.L.meta.length){S.toast('이미 보낸 답이다 — '+(rp?'손댈 것':'목록')+'을 다시 받는다');refetch();}
      else S.toast(st.lb.text);
      return;
    }
    var bs=blocks.filter(done);
    var how=bs.every(function(b){return b.sq;})?'현 상태 유지로':bs.every(same)?'제안대로':'고른 대로';
    var dids=meta.filter(function(m,i){return done(blocks[i]);}).map(function(m){return +m.did;});
    var todo=row.closest('.nw-todo');
    var fly=[];list.forEach(function(q){(q.dids||[]).forEach(function(d){flying[d]=1;fly.push(d);});});
    function land(){fly.forEach(function(d){delete flying[d];});delete waits[key];sync(key);}
    /* 되돌리기·실패 — 고른 것을 행의 원본에 옮겨 둔다. 만진 폼은 복제본이라 판·시트가 닫히면 없어지고, 여럿이면 원본이 빈 채라 다시
       열었을 때 처음부터 골라야 한다(이슈 #20056) */
    function keepPicks(){
      var r=original(key),f=r&&r.querySelector('form.dp');
      if(f&&f!==form){carry(form,f);refresh(f);}
    }
    /* 보내는 중 표지를 걷고 다른 화면 칸에서 뺀다(되돌리기·거절·끊김·저장 — 저장은 표지를 「저장됨」으로 바꾼 뒤 칸만 뺀다) */
    function unpend(clear){if(clear)fr('mark',row,null);fly.forEach(function(d){fr('pendDone',d);});}
    var nums=[todo&&todo.querySelector('.nw-cnt')];
    /* 누른 즉시 행 머리에 「답함 · 보내는 중」, 같은 브라우저의 다른 화면·탭에도(설계 2.6). 표지를 먼저 단다 — 같은 자리에 다른 탭
       알약이 겹쳐 서지 않게(web/fresh.js paintPend 가 표지 단 자리는 건너뛴다) */
    fr('mark',row,'sending');
    fly.forEach(function(d){fr('pendPut',iid,d);});
    /* row 는 유예 동안 접지 않는다(keep) — 지금 쪽은 행, 이슈 화면 데스크톱은 패널의 결정 자리, 폰은 시트의 원본 행. 저장된 뒤
       2초 「저장됨」을 보이고 접는다 */
    waits[key]=window.esqSwipe.defer(form,{row:row,keep:true,now:true,onGo:function(){sync(key);},posts:list.map(function(q){return {action:q.action,data:new URLSearchParams(q.data),dids:q.dids};}),
      /* 데스크톱 판(`.rp-row` 행, 옛 「지금」 쪽)은 판이 다음 행으로 넘어가 누른 자리가 다른 결정이다 — 「한 번 더 누르면」을 말하지 않는다 */
      text:'#'+iid+' '+how+' 답했다 — {s}초 뒤 보냄'+(rp&&!S.phone()?'':' · 한 번 더 누르면 바로'),sentText:'#'+iid+' 답을 이미 보냈다',
      onUndo:function(){land();keepPicks();unpend(true);},
      /* 거절·끊김(리뷰 I2) — 받아진 POST 의 결정은 기억하고 「방금 처리」에 싣고, 판이 서버 상태를 보이게 손댈 것을 다시 받는다.
         아무것도 안 받아졌으면 엔진의 「행을 되살렸다」 글 대신 다시 누르라고 한다(일부만이면 엔진의 「일부만 보냈다」를, 서버가 거절한
         결정이 있으면 「받지 않은 답이 있다」를 둔다 — 나머지는 받아졌으니 다시 누르라는 말은 틀리다, 이슈 #20056 문항 11) */
      onFail:function(r){
        var ds=[];land();unpend(true);
        ((r&&r.sent)||[]).forEach(function(q){(q.dids||[]).forEach(function(d){gone[d]=1;ds.push(d);});});
        keepPicks();
        if(ds.length&&window.esqRecent)window.esqRecent.add(iid,'answer',{dids:ds});
        if(!ds.length&&!(r&&r.refused))S.toast(FAIL);
        refetch();
      },
      onSent:function(sent){
        land();fly.forEach(function(d){gone[d]=1;});
        var woke=wakes(form);
        /* 「저장됨」을 보이는 동안 주 단추가 다시 답하기로 돌아가지 않게 잠가 둔다 */
        var sv=sent==='beacon'?null:{done:true,saved:true};
        if(sv){waits[key]=sv;sync(key);}
        if(window.esqRecent)window.esqRecent.add(iid,'answer',{dids:dids});
        /* 떠나는 중(beacon) — 답을 못 받으니 「저장됨」이라 하지 않고 지금 접는다 */
        if(sent==='beacon'){unpend(true);if(row.isConnected)S.fold(row,{nums:nums});return;}
        fr('mark',row,'saved',new Date());unpend(false);
        setTimeout(function(){
          if(waits[key]===sv){delete waits[key];sync(key);}
          if(row.isConnected)S.fold(row,{nums:nums});   /* 그새 목록이 다시 그려졌으면 옛 행은 없다 */
          if(S.pending())return;   /* 다음 유예가 토스트를 쥐었다 — 그 토스트를 걷지 않는다(걷으면 그 유예가 그 자리에서 나간다) */
          S.toast('#'+iid+' 답을 보냈다 — '+(woke?'세션이 이어 뜬다. ':'')
                  +'되돌리려면 이슈 정보의 기록에서 「다시 열기」');
          refetch();
        },SAVED_MS);
      }});
    delete live[key];
    sync(key);
    /* 데스크톱 지금 쪽 — 판이 같은 절의 다음 행으로 간다. 없으면 빈 판 글(판단 54 ⑥) */
    if(rp&&!S.phone()&&window.esqRowPanel){
      var n=nextRow(row);
      if(n)window.esqRowPanel.open(n,true);else window.esqRowPanel.note('손댈 것을 다 끝냈다');
    }
  });

  /* 판·시트에 폼이 새로 서면 주 단추를 쓸 폼에 맞춘다. 폰 시트가 든 결정의 행이 문서에서 사라졌으면(목록이 다시 그려졌고
     그 결정은 이제 없다) 「이미 답했다」를 한 번 싣고 시트의 주 단추를 잠근다(판단 85 — 데스크톱 판은 web/rowpanel.js 가 한다) */
  function watch(ms){
    for(var i=0;i<ms.length;i++)for(var j=0;j<ms[i].addedNodes.length;j++){
      var n=ms[i].addedNodes[j];if(n.nodeType!==1)continue;
      var fs=n.matches('form.dp')?[n]:[].slice.call(n.querySelectorAll('form.dp'));
      fs.forEach(function(f){adopt(f);var k=f.getAttribute('data-dkey');if(k)sync(k);});
    }
    /* 다시 받은 목록에 없는 결정은 gone 에서 지운다 — 서버가 받은 것이 확인됐고, 나중에 「결정 다시 열기」로 되살아나면 다시 답할 수 있어야 한다 */
    var gk=Object.keys(gone);
    if(gk.length){
      var have={};
      [].forEach.call(document.querySelectorAll('.rp-row fieldset.dp-d[data-did],[data-dp-root] fieldset.dp-d[data-did]'),function(f){
        if(rootOf(f))have[f.getAttribute('data-did')]=1;
      });
      gk.forEach(function(d){if(!have[d])delete gone[d];});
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
     결정 블록(`fieldset.dp-d`)마다 사진 줄이 있다(서버 `decision_panel._pics`). 고르기·붙여넣기(판 위)·빼기는 사람이 만진 폼에
     매단다(`PICS`). 그림이 붙은 블록은 10초 유예를 타지 않는다 — 주 단추를 누르면 그 결정은 XHR multipart 로 바로 가고(web/decsend.js),
     판 안에 올리는 막대·[그만]이 선다. 판·시트가 닫히지 않게 판의 주 단추 누름을 창 잡기 단계에서 먼저 받는다(rowpanel.js `run`·
     swipe.js 시트 동작은 판을 닫고 원래 단추를 누른다). 끊기면 고른 보기·그림·글이 남고 주 단추가 「다시 보내기」다. 그림 블록이
     다 받아지면 남은 그림 없는 결정은 원래 단추를 눌러 지금 길(유예)로 보낸다. */
  function icon(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function mbOf(n){var X=window.esqDecSend;return X?X.mb(n):(n/1048576).toFixed(1)+'MB';}
  function pic(form,did){
    if(!PICS)return {imgs:[],msg:'',failed:'',stopped:false,sending:null};
    var p=PICS.get(form);if(!p){p={};PICS.set(form,p);}
    return p[did]||(p[did]={imgs:[],msg:'',failed:'',stopped:false,sending:null});
  }
  function blockEl(form,did){return form.querySelector('fieldset.dp-d[data-did="'+cssv(String(did))+'"]');}
  function pfiles(q){return q.imgs.map(function(im){return im.file;});}
  function unpick(q){q.imgs.forEach(function(im){try{if(im.url)URL.revokeObjectURL(im.url);}catch(x){}});q.imgs=[];}
  function hasPhotos(form){
    var ph=PICS&&PICS.get(form);if(!ph)return false;
    return Object.keys(ph).some(function(d){return (ph[d].imgs.length||ph[d].sending)&&!gone[+d];});
  }
  function msgHtml(kind,ic,t){return '<p class="dp-alert '+kind+'" role="'+(kind==='bad'?'alert':'status')+'">'+icon(ic)+'<span>'+esc(t)+'</span></p>';}
  function paintProg(form,did){
    var f=blockEl(form,did),q=pic(form,did),pr=f&&f.querySelector('[data-dp-prog]');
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
  /* 한 블록의 사진 줄 — 고른 그림 칸·「n장 · x MB · 모두 빼기」·갈래 한 줄·막대·알림 줄. 올리는 동안 그 블록의 보기·고르기·빼기와
     판의 글 칸을 잠근다 */
  function paintPics(form,did){
    var f=blockEl(form,did),box=f&&f.querySelector('[data-dp-pics]');if(!box)return;
    var q=pic(form,did),n=q.imgs.length,X=window.esqDecSend,lock=!!q.sending;
    var dt=box.closest('details');if(dt&&(n||q.failed||lock))dt.open=true;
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
          var t=document.createElement('div');t.className='dp-pic'+(!X||X.isImage(im.file)?'':' doc')+(im.fresh?' new':'');t._im=im;im.fresh=false;t.title=im.file.name||'';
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
    /* 갈래 한 줄 — 단추 없이 규칙으로(`photoMode` — 덜 골랐거나 손대지 않은 제안이면 보기 대신, 사람이 골랐으면 덧붙임) */
    var md=box.querySelector('[data-dp-mode]');
    if(md){
      md.hidden=!n;
      if(n){
        var L=look(form),i=L.meta.map(function(m){return m.did;}).indexOf(String(did)),b=i<0?null:L.blocks[i];
        var free=!b||photoMode(b)==='free';
        md.innerHTML=icon(free?'edit_note':'attach_file')+'<span>'+(free?'보기 대신 이 글·파일로':'고른 보기에 덧붙임')+'</span>';
      }
    }
    paintProg(form,did);
    var ms=box.querySelector('[data-dp-msg]');
    if(ms){
      var h='';
      if(q.failed&&X)h+=msgHtml('bad','warning',X.failText(q.failed,n));
      else if(q.stopped&&X)h+=msgHtml('info','info',X.STOP);
      if(q.msg)h+=msgHtml('warn','warning',q.msg);
      ms.innerHTML=h;
    }
    /* 보기는 `disabled` 로 잠그지 않는다 — 잠근 칸은 폼 값(FormData)에서 빠져 갈래·「보낼 답」이 「고른 보기 없음」으로 읽힌다.
       누름을 막는 겉(`dp-busy`)과 글 칸 읽기 전용만 */
    f.classList.toggle('dp-busy',lock);
    [].forEach.call(f.querySelectorAll('input[data-dp-pick]'),function(x){x.disabled=lock;});
    [].forEach.call(f.querySelectorAll('textarea'),function(x){x.readOnly=lock;});
    var ph=PICS&&PICS.get(form)||{};
    var nt=form.querySelector('textarea[name=note]');
    if(nt)nt.readOnly=Object.keys(ph).some(function(d){return !!ph[d].sending;});
  }
  /* 폼의 값이 바뀌었다 — 주 단추, 「보낼 답」 줄, 머리 일괄 단추를 다시 쓴다 */
  function refresh(form){
    var key=form.getAttribute('data-dkey'),L=look(form);if(key)sync(key);
    var sl=form.querySelector('[data-send]');if(sl)sl.innerHTML=sendLine(form,L);
    paintHead(form,L);
  }
  /* 파일 더하기 — 그림이든 아니든 받는다(이슈 #20600). 미리보기 주소는 그림만 */
  function addPics(form,did,list){
    var q=pic(form,did),X=window.esqDecSend;if(q.sending||waits[form.getAttribute('data-dkey')])return;   /* 유예 중인 답에는 그림이 타지 않는다 */
    [].forEach.call(list||[],function(f){
      var url='';try{url=!X||X.isImage(f)?URL.createObjectURL(f):'';}catch(x){url='';}
      q.imgs.push({file:f,url:url,fresh:true});
    });
    q.msg='';q.failed='';q.stopped=false;
    var key=form.getAttribute('data-dkey');
    if(key){live[key]=form;holder[key]=form;}
    form.setAttribute('data-dirty','1');   /* 시트 안 좌우 넘김을 멈춘다(그림을 잃는다) */
    paintPics(form,did);refresh(form);
  }
  document.addEventListener('change',function(e){
    var t=e.target;if(!t||!t.matches||!t.matches('input[data-dp-pick]'))return;
    var form=t.closest('form.dp'),f=t.closest('fieldset.dp-d');if(!form||!f)return;
    addPics(form,f.getAttribute('data-did'),t.files);t.value='';
  });
  document.addEventListener('click',function(e){
    var t=e.target,b;if(!t||!t.closest)return;
    var form=t.closest('form.dp'),f=t.closest('fieldset.dp-d');if(!form||!f)return;
    var did=f.getAttribute('data-did'),q=pic(form,did);
    if((b=t.closest('[data-dp-x]'))){
      e.preventDefault();if(q.sending)return;
      var im=q.imgs.splice(+b.getAttribute('data-dp-x'),1)[0];
      try{if(im&&im.url)URL.revokeObjectURL(im.url);}catch(x){}
      q.msg='';if(!q.imgs.length){q.failed='';q.stopped=false;}
      paintPics(form,did);refresh(form);return;
    }
    if((b=t.closest('[data-dp-clear]'))){
      e.preventDefault();if(q.sending)return;
      unpick(q);q.msg='';q.failed='';q.stopped=false;paintPics(form,did);refresh(form);return;
    }
    if((b=t.closest('[data-dp-abort]'))){
      e.preventDefault();
      if(q.sending&&q.sending.h)q.sending.h.stop();
      else if(q.sending){   /* 열림 확인 중 — 보내지 않는다. 보내는 중 표식도 바로 걷어 다시 누르면 다시 간다 */
        q.sending=null;q.stopped=true;delete flying[+did];paintPics(form,did);refresh(form);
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
    if(d&&d.f&&(waits[d.form.getAttribute('data-dkey')]||pic(d.form,d.f.getAttribute('data-did')).sending))d.f=null;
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

  /* 폼 → 같은 결정의 다른 폼으로 고른 보기·글과 만짐·채움 표식을 옮긴다. 채움 표식은 떼기도 한다 — 받는 폼에 옛 표식이 남으면 「채운 n건
     비우기」가 그 뒤 사람이 고른 것을 비운다 */
  function carry(of,nf){
    [].forEach.call(of.elements,function(x){
      if(!x.name||x.type==='file'||x.type==='hidden')return;
      var box=x.type==='radio'||x.type==='checkbox';
      [].forEach.call(nf.elements,function(y){
        if(y.name!==x.name)return;
        if(box){if(y.value===x.value)y.checked=x.checked;}else y.value=x.value;
        if(box){var yq=y.closest('.dp-q');if(x.closest('.dp-q[data-filled]'))yq.setAttribute('data-filled','1');else yq.removeAttribute('data-filled');}
      });
    });
    [].forEach.call(of.querySelectorAll('fieldset.dp-d[data-touched]'),function(f){
      var b=blockEl(nf,f.getAttribute('data-did'));if(b)b.setAttribute('data-touched','1');
    });
    [].forEach.call(nf.querySelectorAll('input[type=checkbox][name$="_sq"]'),dim);
  }
  /* 판이 다시 그려졌다(rowpanel `fill` — 「이미 답했다」 뒤 행이 돌아옴·다른 행에 갔다 돌아옴, 시트, 이슈 화면 패널) — 같은 결정
     열쇠의 그림 상태를 쥔 옛 폼이 문서에서 떨어졌고 그 상태가 올리기를 거쳤으면(올리는 중·실패·멈춤) 새로 보이는 폼으로 옮긴다:
     그림·상태 묶음, 고른 보기·글, 만짐 표식. 막대·[그만]·실패 글이 그 블록에 다시 서고, 올리기의 끝(받아짐·실패·멈춤)도 새 폼에
     칠한다(`sendPhotos` 가 `holder` 로 지금 폼을 찾는다). 올리기 전의 고른 그림만 있는 폼은 옮기지 않는다 — 판을 다시 열면 고른
     보기와 함께 놓는다(판 2 규칙). 행 안 숨은 원본처럼 안 보이는 폼으로는 옮기지 않는다(다음에 보이는 폼이 서면 그때) */
  function adopt(nf){
    var key=nf.getAttribute('data-dkey'),of=key&&holder[key],ph=of&&PICS&&PICS.get(of);
    if(!ph||of===nf||of.isConnected||!nf.getClientRects().length)return;
    if(!Object.keys(ph).some(function(d){var q=ph[d];return q.sending||q.failed||q.stopped;}))return;
    carry(of,nf);
    if(of.hasAttribute('data-dirty'))nf.setAttribute('data-dirty','1');
    PICS.delete(of);PICS.set(nf,ph);holder[key]=nf;
    if(!live[key]||!live[key].isConnected)live[key]=nf;
    Object.keys(ph).forEach(function(d){paintPics(nf,d);});
    refresh(nf);
  }

  /* 그림 블록 보내기 — 블록마다 차례로. 보내기 바로 앞에 그 결정이 아직 열렸나 잰다(`handle_answer` 는 열린지 보지 않는다) */
  function sendPhotos(key,form,go){
    var X=window.esqDecSend,S=window.esqSwipe,toast=function(t){if(S)S.toast(t);};
    if(!X){toast('파일 붙인 답을 보낼 수 없다 — 화면을 새로 읽는다');return;}
    var st=sync(key);if(!st)return;
    if(st.lb.disabled){toast(st.lb.text);return;}
    var iid=form.getAttribute('data-iid')||'',tok=form.querySelector('input[name=token]'),bk=form.querySelector('input[name=back]');
    var WDB=window.WD_BASE||'';
    var meta=st.L.meta.filter(function(m){return !gone[+m.did]&&!flying[+m.did];});
    var list=posts(meta,st.L.en,tok?tok.value:'',iid,bk?bk.value:'now',WDB).filter(function(q){return q.img;});
    if(!list.length)return;
    var row=rootOf(go)||original(key),rp=!!(row&&row.matches('.rp-row')),sent=[],lost=0;
    /* 올리는 동안 판이 다시 그려지면 그림 상태가 새 폼으로 옮겨 간다(`adopt`) — 칠하기·남은 결정 읽기는 늘 지금 폼(fm)에 */
    var ph0=PICS&&PICS.get(form);holder[key]=form;
    function fm(){var f=holder[key];return f&&ph0&&PICS.get(f)===ph0?f:form;}
    function note(){if(sent.length&&window.esqRecent)window.esqRecent.add(iid,'answer',{dids:sent.slice()});}
    /* 입력 표지(이슈 #20004 설계 2.6) — 그림 없는 답과 같다: 누른 즉시 행 머리 「답함 · 보내는 중」·결정마다 다른 화면 칸, 블록이
       받아지거나 다른 곳에서 답했으면 그 칸을 빼고, 실패·멈춤이면 표지를 걷고 남은 칸을 다 뺀다 */
    var wait={};
    function out(did){if(wait[did]){delete wait[did];fr('pendDone',did);}}
    function outAll(){Object.keys(wait).forEach(out);}
    /* 올리는 동안 목록이 다시 그려지면 행이 갈린다 — 표지는 지금 문서의 원본 행에 */
    function mark(state,at){var r=row&&row.isConnected?row:original(key)||row;if(r)fr('mark',r,state,at);}
    mark('sending');
    list.forEach(function(q){var d=String(q.dids[0]);wait[d]=1;fr('pendPut',iid,d);});
    function after(){
      note();outAll();
      var L2=look(fm()),rest=L2.meta.filter(function(m,i){return !gone[+m.did]&&!flying[+m.did]&&done(L2.blocks[i]);});
      var Sh=window.esqSheet;
      if(!sent.length&&!rest.length){
        /* 보낸 것이 없다 — 다른 곳에서 이미 답했다(열림 확인). 받은 척하지 않는다: 판·시트를 두고(블록에 그 줄이 서 있다) 알리고
           목록만 다시 받는다 */
        if(lost)toast(X.GONE);
        mark(null);
        if(rp)refetchTodo();else if(window._wfAnswered&&row)window._wfAnswered(row);
        refresh(fm());
        return;
      }
      if(fm().closest('.sheet')&&Sh&&Sh.isOpen&&Sh.isOpen())Sh.close('act');
      if(rest.length){   /* 남은 그림 없는 결정은 지금 길(유예)로 — 원래 단추를 누른다 */
        var o=row&&row.querySelector('[data-dp-go]');if(o)o.click();
        return;
      }
      var woke=wakes(fm());
      delete live[key];delete holder[key];
      /* 받아졌다 — 「저장됨 HH:MM」을 2초 보인 뒤 알리고 다음 행·다시 받기(그림 없는 답의 onSent 와 같은 박자) */
      mark('saved',new Date());
      setTimeout(function(){
        toast('#'+iid+' 파일과 함께 답을 보냈다 — '+(woke?'세션이 이어 뜬다. ':'')
              +'되돌리려면 이슈 정보의 기록에서 「다시 열기」'+(lost?' · '+lost+'건은 이미 답해 보내지 않았다':''));
        if(rp&&!(S&&S.phone&&S.phone())&&window.esqRowPanel){   /* 판이 쥔 행이 사라지기 전에 다음 행으로(「이미 답했다」가 서지 않게) */
          var n=nextRow(row);
          if(n)window.esqRowPanel.open(n,true);else window.esqRowPanel.note('손댈 것을 다 끝냈다');
        }
        if(rp)refetchTodo();else if(window._wfAnswered&&row)window._wfAnswered(row);
      },SAVED_MS);
    }
    /* keep: 재는 동안 멈춘 뒤 사람이 다시 누른 보내기가 돈다 — 그 보내기의 표지는 걷지 않는다 */
    function halt(keep){note();outAll();if(!keep)mark(null);refresh(fm());}
    function next(i){
      if(i>=list.length){after();return;}
      var job=list[i],did=String(job.dids[0]),q=pic(fm(),did);
      var s=q.sending={h:null,loaded:0,total:q.imgs.reduce(function(t,im){return t+(im.file.size||0);},0)};
      q.failed='';q.stopped=false;q.msg='';flying[+did]=1;
      paintPics(fm(),did);refresh(fm());
      X.check(WDB+'/issues/'+iid+'/talk/deccard',did,function(ok){
        if(q.sending!==s){if(!q.sending)delete flying[+did];halt(!!q.sending);return;}   /* 재는 동안 [그만] — 그 뒤 다시 누른 보내기는 건드리지 않는다 */
        if(ok===false){
          delete flying[+did];gone[+did]=1;unpick(q);q.sending=null;q.msg=X.GONE;lost++;out(did);
          paintPics(fm(),did);refresh(fm());next(i+1);return;
        }
        var pairs=[];new URLSearchParams(job.data).forEach(function(v,k){pairs.push([k,v]);});
        s.h=X.upload({url:job.action,pairs:pairs,files:q.imgs.map(function(im){return im.file;}),
          onProgress:function(l,tot){if(q.sending!==s)return;s.loaded=l;s.total=tot;paintProg(fm(),did);},
          onOk:function(){
            if(q.sending!==s)return;
            delete flying[+did];gone[+did]=1;sent.push(+did);unpick(q);q.sending=null;out(did);
            paintPics(fm(),did);refresh(fm());next(i+1);
          },
          onFail:function(why){if(q.sending!==s)return;delete flying[+did];q.sending=null;q.failed=why;paintPics(fm(),did);halt();toast(FAIL);},
          onStop:function(){if(q.sending!==s)return;delete flying[+did];q.sending=null;q.stopped=true;paintPics(fm(),did);halt();}});
      });
    }
    next(0);
  }
  /* 주 단추(원본·판·시트 어디든) — 쓸 폼에 그림 블록이 있으면 여기서 받는다(판·시트를 닫지 않게 창 잡기 단계) */
  window.addEventListener('click',function(e){
    var t=e.target,go=t&&t.closest&&t.closest('[data-dp-go]');if(!go||e.button)return;
    var key=go.getAttribute('data-dkey');if(!key)return;
    if(waits[key])return;   /* 유예 중이면 「지금 보내기」다 */
    var form=formFor(key,rootOf(go));if(!form||!hasPhotos(form))return;
    e.preventDefault();e.stopPropagation();
    if(stale(go)){if(window.esqSwipe)window.esqSwipe.toast('이미 답했다 — 다른 곳에서');return;}
    sendPhotos(key,form,go);
  },true);
  /* 데스크톱 판의 Enter 주 동작(rowpanel.js `primary` — 판을 닫고 원래 단추를 누른다)도 그림 블록이면 판의 주 단추 누름으로.
     가로채는 것은 rowpanel 이 그 Enter 를 주 동작으로 받을 때뿐이다(`esqRowPanel.enterIsPrimary` — 화면이 스스로 연 판의 body
     Enter·겹창이 떠 있을 때·판 밖 단추는 아니다, 이슈 #2403 판 3). 판 안 summary 는 접이 몫이라 더 거른다 */
  window.addEventListener('keydown',function(e){
    if(e.key!=='Enter'||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||e.defaultPrevented)return;
    var R=window.esqRowPanel,t=e.target;
    if(!R||!R.enterIsPrimary||!R.enterIsPrimary(t))return;
    var pn=document.querySelector('.rp-panel:not([hidden])');if(!pn)return;
    if(t&&t.closest&&pn.contains(t)&&t.closest('summary'))return;
    var go=pn.querySelector('[data-dp-go]'),key=go&&go.getAttribute('data-dkey'),form=key&&formFor(key);
    if(!form||!hasPhotos(form))return;
    e.preventDefault();e.stopPropagation();
    if(!e.repeat&&!go.disabled)go.click();
  },true);
})();
