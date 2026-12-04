(function(){
  /* 결정 판 클라이언트(이슈 #2349 Task 5, 판단 26·38·39·53·54·55·80·81·82·83·85) — 서버 함수 `decision_panel.render` 가 행의 숨은
     `.rp-info` 안에 지은 폼(`form.dp`)을 읽어 주 단추의 글·잠금, 「보낼 답」 줄을 고치고, 주 동작이 눌리면 고른 값을 POST 목록으로
     바꿔 공통 엔진의 유예(`esqSwipe.defer` — 10초·남은 초 토스트·떠나면 beacon·거절이면 행 되살림)로 보낸다.
     판의 폼은 복제본이다(데스크톱 오른쪽 판 `.rp-panel`, 폰 상세 시트 `.sheet`). 판·시트의 주 단추는 행의 원래 `[data-dp-go]` 를
     누르게 되어 있어(web/rowpanel.js `run`, web/swipe.js 시트 동작) 이 파일은 **원래 단추**의 누름만 받고, 값은 사람이 마지막으로
     만진 폼(없으면 행 안 원본 — 서버가 제안을 미리 골라 둔 것)에서 읽는다. 같은 결정의 주 단추는 어디 있든(원본·판·시트) 같은 글과
     잠금을 단다 — 원본이 잠겨 있으면 판에서 누른 것이 원본에 닿지 않는다.
     순수 함수 `label`·`posts`·`state` 는 `window.esqDecPanel` 로 내놓는다(tests/test_decpanel_js.py 가 node 위에서 부른다). */
  if(window.esqDecPanel)return;

  /* ── 순수 함수 ── */
  function get(entries,name){
    for(var i=0;i<entries.length;i++)if(entries[i][0]===name)return String(entries[i][1]);
    return null;
  }
  /* 결정 블록 하나의 상태 — m: 블록 메타 {did, kind 'bundle'|'opt'|'free', prop('b'|번호|''), sq(현 상태 유지 번호|''),
     nq(물음 수), def({필드: 제안 값})}, entries: 폼 값 [[이름, 값]…] */
  function state(m,entries){
    var did=m.did,kind=m.kind,n=+m.nq||1,def=m.def||{},p='d'+did+'_';
    var sqv=m.sq?get(entries,p+'sq'):null;
    var s={kind:kind,n:n,picked:0,changed:false,sq:!!sqv,sqv:sqv||'',text:false,prop:!!m.prop,propv:String(m.prop||''),fields:{}};
    if(kind==='bundle'){
      for(var i=0;i<n;i++){
        var v=get(entries,p+'b'+i);if(v===null||v==='')continue;
        s.picked++;s.fields['b'+i]=v;
        if(def['b'+i]==null||String(def['b'+i])!==v)s.changed=true;
      }
    }else if(kind==='opt'){
      var o=get(entries,p+'opt');
      if(o){s.picked=1;s.fields.opt=o;if(String(m.prop)!==o)s.changed=true;}
    }else{
      var t=(get(entries,p+'text')||'').trim();s.text=!!t;s.fields.text=t;
    }
    return s;
  }
  function done(b){return !!b.sq||(b.kind==='free'?!!b.text:b.picked>=b.n);}
  /* 제안 그대로 — 제안이 현 상태 유지(서버가 그 상자를 미리 켠다, 리뷰 I1)면 그 상자가 켜진 채인 것도 제안 그대로다 */
  function same(b){
    if(!done(b)||!b.prop)return false;
    if(b.sq)return b.sqv!==''&&b.sqv===b.propv;
    return b.kind!=='free'&&!b.changed;
  }
  /* 주 단추 글·잠금(판단 53·81·82) — 서버 `decision_panel.go_label` 과 같은 규칙 */
  function label(blocks){
    if(blocks.length===1){
      var b=blocks[0];
      if(b.sq)return {text:'현 상태 유지로 답하기',disabled:false};
      if(b.kind==='free')return {text:'답 보내기',disabled:!b.text};
      if(b.picked<b.n)return {text:'물음 '+b.n+'개 중 '+b.picked+'개 골랐다',disabled:true};
      return {text:(same(b)?'제안대로 답하기':'고른 대로 답하기')+(b.n>1?' (물음 '+b.n+')':''),disabled:false};
    }
    var n=blocks.length,m=blocks.filter(done).length;
    if(m<n)return {text:'답하기 (결정 '+n+' 중 '+m+')',disabled:m===0};
    return {text:(blocks.every(same)?'제안대로 답하기':'고른 대로 답하기')+' (결정 '+n+')',disabled:false};
  }
  function enc(pairs){return pairs.map(function(kv){return encodeURIComponent(kv[0])+'='+encodeURIComponent(kv[1]);}).join('&');}
  /* 폼 값 → POST 목록 [{action, data(urlencoded 글)}]. 다 된 결정만. 제안 그대로이고 덧붙인 글이 없는 결정은 accept-proposals
     한 번으로 묶고(`d=<id>:b`·`d=<id>:<번호>` — 서버가 제안을 다시 계산해 맞을 때만 답한다), 나머지는 결정마다 answer 하나 —
     묶음 `b0..`+`note`, 한 물음 `opt`+`text`, 현 상태 유지 `opt=<번호>&sq=1`, 자유 글 `text`(판단 80). 모두 `token`·`back` 을 싣는다.
     POST 마다 `dids`(그 POST 가 답하는 결정 id 들)를 단다 — 일부만 받아졌을 때 받아진 결정을 다시 보내지 않게(리뷰 I2) */
  function posts(meta,entries,token,iid,back,WDB){
    WDB=WDB||'';   /* 주소 접두(window.WD_BASE) */
    var note=(get(entries,'note')||'').trim(),acc=[],accd=[],out=[];
    meta.forEach(function(m){
      var s=state(m,entries);if(!done(s))return;
      if(same(s)&&!note){acc.push(['d',m.did+':'+(m.kind==='bundle'?'b':String(m.prop))]);accd.push(+m.did);return;}
      var p=[['token',token],['back',back]];
      if(s.sq){p.push(['opt',s.sqv],['sq','1']);if(note)p.push(['text',note]);}
      else if(m.kind==='bundle'){for(var i=0;i<s.n;i++)p.push(['b'+i,s.fields['b'+i]]);if(note)p.push(['note',note]);}
      else if(m.kind==='opt'){p.push(['opt',s.fields.opt]);if(note)p.push(['text',note]);}
      else p.push(['text',s.fields.text+(note?' — '+note:'')]);
      out.push({action:WDB+'/decisions/'+m.did+'/answer',data:enc(p),dids:[+m.did]});
    });
    if(acc.length)out.unshift({action:WDB+'/issues/'+[iid,'decisions','accept-proposals'].join('/'),
                               data:enc([['token',token],['back',back]].concat(acc)),dids:accd});
    return out;
  }
  window.esqDecPanel={label:label,posts:posts,state:state};

  /* ── DOM 연결(문서 위임 — 원본·판·시트 어디서나) ── */
  var live={};   /* 결정 열쇠(data-dkey) → 사람이 마지막으로 만진 폼 */
  var gone={};   /* 결정 id → 1 — 일부만 받아진 보내기에서 받아진 결정(리뷰 I2) */
  function refetchTodo(){if(window.nxRefetch)window.nxRefetch(document.querySelector('.nw-todo[data-src]'));}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function cssv(v){return window.CSS&&CSS.escape?CSS.escape(v):v;}
  function metaOf(form){
    return [].map.call(form.querySelectorAll('fieldset.dp-d'),function(f){
      var did=f.getAttribute('data-did'),def={},pre='d'+did+'_';
      [].forEach.call(f.querySelectorAll('input[type=radio][checked]'),function(r){def[r.name.slice(pre.length)]=r.value;});
      return {did:did,kind:f.getAttribute('data-kind'),prop:f.getAttribute('data-prop')||'',sq:f.getAttribute('data-sq')||'',
              nq:+f.getAttribute('data-nq')||1,def:def,el:f};
    });
  }
  function entriesOf(form){var out=[];try{new FormData(form).forEach(function(v,k){out.push([k,String(v)]);});}catch(x){}return out;}
  function original(key){
    var b=document.querySelector('.rp-row [data-dp-go][data-dkey="'+cssv(key)+'"]');
    return b?b.closest('.rp-row'):null;
  }
  /* 쓸 폼 — 만진 폼이 문서에 붙어 있으면 그것, 아니면 행 안 원본 */
  function formFor(key){
    var f=live[key];if(f&&f.isConnected)return f;
    var row=original(key);return row?row.querySelector('form.dp'):null;
  }
  function look(form){
    var meta=metaOf(form),en=entriesOf(form);
    return {meta:meta,en:en,blocks:meta.map(function(m){return state(m,en);})};
  }
  /* 「보낼 답」 줄 — 고른 보기 머리를 굵게, 결정이 여럿이면 결정마다 「제목: 」 한 줄(서버 `_send` 와 같은 꼴) */
  function sendLine(form,L){
    var many=L.meta.length>1;
    return '보낼 답 — '+L.meta.map(function(m,i){
      var b=L.blocks[i],heads=[];
      if(b.sq){var c=m.el.querySelector('input[name="d'+m.did+'_sq"]');heads.push(c?c.getAttribute('data-head')||'':'');}
      else if(m.kind==='free'){if(b.text)heads.push(b.fields.text);}
      else [].forEach.call(m.el.querySelectorAll('input[type=radio]'),function(r){if(r.checked)heads.push(r.getAttribute('data-head')||'');});
      var got=heads.length?heads.map(function(h){return '<b>'+esc(h)+'</b>';}).join(' · '):'고른 보기 없음';
      var t=many&&m.el.querySelector('.dp-dt');
      return many?esc(t?t.textContent:'')+': '+got:got;
    }).join('<br>');
  }
  /* 한 결정 이슈의 주 단추(원본·판·시트 모두)를 쓸 폼의 상태로 맞춘다 */
  function sync(key){
    var form=formFor(key);if(!form)return null;
    var L=look(form),lb=label(L.blocks);
    [].forEach.call(document.querySelectorAll('[data-dp-go][data-dkey="'+cssv(key)+'"]'),function(b){
      b.textContent=lb.text;b.disabled=lb.disabled;
    });
    return {form:form,L:L,lb:lb};
  }
  function touched(e){
    var t=e.target,form=t&&t.closest&&t.closest('form.dp');if(!form)return;
    var key=form.getAttribute('data-dkey');if(!key)return;
    form.setAttribute('data-dirty','1');   /* 시트 안 좌우 넘김을 멈춘다(web/swipe.js, 판단 85) */
    live[key]=form;
    /* 현 상태 유지를 켜면 그 결정의 다른 물음을 흐린다(판단 38·39) */
    if(t.name&&/_sq$/.test(t.name)){
      var d=t.closest('fieldset.dp-d');
      if(d)[].forEach.call(d.querySelectorAll('.dp-q:not(.dp-or)'),function(q){q.classList.toggle('off',!!t.checked);});
    }
    var st=sync(key);
    var sl=form.querySelector('[data-send]');if(sl&&st)sl.innerHTML=sendLine(form,look(form));
  }
  document.addEventListener('change',touched);
  document.addEventListener('input',touched);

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
    var row=go.closest('.rp-row');if(!row)return;   /* 원본만 — 판·시트의 복제는 셸이 원본을 누르게 한다 */
    e.preventDefault();
    var S=window.esqSwipe,key=go.getAttribute('data-dkey'),st=sync(key);if(!st||!S)return;
    if(st.lb.disabled){S.toast(st.lb.text);return;}
    var form=st.form,iid=form.getAttribute('data-iid')||'';
    var tok=form.querySelector('input[name=token]'),bk=form.querySelector('input[name=back]');
    /* 앞서 일부만 받아진 보내기의 받아진 결정(gone)은 다시 보내지 않는다 — 판을 다시 받기 전에 또 눌러도 같은 답이 두 번
       가지 않게(`handle_answer` 는 열린 결정인지 보지 않는다 — 답한 결정을 고쳐 답하는 CLI 길이라 서버에서 막지 않았다) */
    var meta=st.L.meta.filter(function(m){return !gone[+m.did];});
    var blocks=meta.map(function(m){return st.L.blocks[st.L.meta.indexOf(m)];});
    var list=posts(meta,st.L.en,tok?tok.value:'',iid,bk?bk.value:'now',window.WD_BASE||'');
    if(!list.length){
      if(meta.length<st.L.meta.length){S.toast('이미 보낸 답이다 — 손댈 것을 다시 받는다');refetchTodo();}
      else S.toast(st.lb.text);
      return;
    }
    var bs=blocks.filter(done);
    var how=bs.every(function(b){return b.sq;})?'현 상태 유지로':bs.every(same)?'제안대로':'고른 대로';
    var dids=meta.filter(function(m,i){return done(blocks[i]);}).map(function(m){return +m.did;});
    var word=form.getAttribute('data-word')||'',todo=row.closest('.nw-todo');
    window.esqSwipe.defer(form,{row:row,posts:list.map(function(q){return {action:q.action,data:new URLSearchParams(q.data),dids:q.dids};}),
      text:'#'+iid+' '+how+' 답했다 — {s}초 안에 되돌리기',sentText:'#'+iid+' 답을 이미 보냈다',
      nums:[todo&&todo.querySelector('.nw-cnt')],
      /* 거절·끊김(리뷰 I2) — 받아진 POST 의 결정은 기억하고 「방금 처리」에 싣고, 판이 서버 상태를 보이게 손댈 것을 다시 받는다 */
      onFail:function(r){
        var ds=[];
        ((r&&r.sent)||[]).forEach(function(q){(q.dids||[]).forEach(function(d){gone[d]=1;ds.push(d);});});
        if(ds.length&&window.esqRecent)window.esqRecent.add(iid,'answer',{dids:ds});
        refetchTodo();
      },
      onSent:function(sent){
        if(window.esqRecent)window.esqRecent.add(iid,'answer',{dids:dids});
        if(sent==='beacon'||S.pending())return;   /* 떠나는 중이거나 다음 유예가 토스트를 쥐었다 — 그 토스트를 걷지 않는다 */
        S.toast('#'+iid+' 답을 보냈다 — '+(word==='답하면 세션이 이어 뜬다'?'세션이 이어 뜬다. ':'')
                +'되돌리려면 「방금 처리」에서 「결정 다시 열기」');
        refetchTodo();
      }});
    delete live[key];
    /* 데스크톱 — 판이 같은 절의 다음 행으로 간다. 없으면 빈 판 글(판단 54 ⑥) */
    if(!S.phone()&&window.esqRowPanel){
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
      fs.forEach(function(f){var k=f.getAttribute('data-dkey');if(k)sync(k);});
    }
    /* 다시 받은 목록에 없는 결정은 gone 에서 지운다 — 서버가 받은 것이 확인됐고, 나중에 「결정 다시 열기」로 되살아나면 다시 답할 수 있어야 한다 */
    var gk=Object.keys(gone);
    if(gk.length){
      var have={};
      [].forEach.call(document.querySelectorAll('.rp-row fieldset.dp-d[data-did]'),function(f){have[f.getAttribute('data-did')]=1;});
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
})();
