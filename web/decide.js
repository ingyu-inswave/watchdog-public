/* 결정 바로 답하기(이슈 #1326) — 「제안대로 n건 보내기」 유예·되돌리기·beacon, 묶음 고침, 「결정 대기에서 답하기」.
   정본은 specs/2026-10-27-decide-inline-mockups/decisions.md(결정 8·13·19·24·25·27·28)와 구현 계약이다.
   - 일괄 단추는 바로 보내지 않는다. 카드의 data-grace 초(서버 상수 decisions.BULK_GRACE_SECONDS) 동안 줄과 토스트에
     「되돌리기」를 세우고, 끝나면 같은 폼을 fetch(JSON)로 한 번 보낸다. 결과는 sessionStorage 에 두고 새로 그린다 —
     답한 결정은 서버가 기록(타임라인)으로 옮겨 그리고, 이 스크립트는 결과 줄과 실패한 결정만 다시 단다.
   - 유예 중 화면이 가려지거나(pagehide·visibilitychange) 다른 답 폼이 나가면 보류분을 sendBeacon(FormData, 토큰은
     본문)으로 먼저 보낸다. 세션 재개는 서버가 「마지막 열린 결정이 답해질 때」 한 번 하므로 순서와 상관없다.
   - 단건 답(이걸로 답·제안대로 답·이 조합으로 답·이 글로 답·다시 보내기)은 종전 전체 POST 다 — 가로채지 않는다.
   모든 듣기는 document 에 위임한다 — 작업 흐름 상세 패널처럼 나중에 끼워 넣는 카드에도 그대로 걸린다.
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
  /* 일괄을 보낸 뒤 화면을 다시 읽어도 빠진 결정에 쓰던 글과 고친 조합이 남게 한다 — 칸이 autocomplete=off 라 브라우저는 안 되살린다 */
  function keepTouched(card,skip){
    var out={},rs=card.querySelectorAll('.drow');
    for(var i=0;i<rs.length;i++){
      var r=rs[i];if(skip.indexOf(r)>=0||!(wrote(r)||r.classList.contains('edited')))continue;
      var v={},a=r.querySelectorAll(WROTE),c=r.querySelectorAll('input[type=radio]:checked');
      for(var j=0;j<a.length;j++)if(a[j].value)v[a[j].name]=a[j].value;
      for(var k=0;k<c.length;k++)v[c[k].name]=c[k].value;
      out[r.getAttribute('data-did')]=v;
    }
    return out;
  }
  function putTouched(card,t){
    Object.keys(t||{}).forEach(function(did){
      var r=rowOf(card,did);if(!r)return;
      Object.keys(t[did]).forEach(function(n){
        var v=t[did][n];
        if(n==='text'||n==='note'){var x=r.querySelector('input[name="'+n+'"]');if(x)x.value=v;return;}
        var c=r.querySelector('input[name="'+n+'"][value="'+v+'"]');
        if(c){c.checked=true;onRadio(c);}
      });
      var d=r.querySelector('details.more');if(d)d.open=true;
    });
  }

  /* 일괄에 드는 결정 수와 빠지는 이유를 다시 센다(결정 7·19·27) — 고친 묶음·쓰던 글이 있는 결정·못 보낸 결정은 폼에서 빠진다. */
  function refresh(card){
    var f=card.querySelector('form.bulkf');if(!f)return;
    var ins=bulkInputs(card),n=0,ed=[],bad=[],wr=[];
    for(var i=0;i<ins.length;i++){
      var r=rowOf(card,ins[i].getAttribute('data-did'));
      var out=!!(r&&(r.classList.contains('edited')||r.classList.contains('failed')||wrote(r)));
      ins[i].disabled=out;
      if(!out)n++;
      else if(r.classList.contains('failed'))bad.push(r);
      else if(r.classList.contains('edited'))ed.push(r);
      else wr.push(r);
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
    if(ed.length)x+=' · '+link(ed)+'은 고친 조합이라 빠진다 — 「이 조합으로 답」으로 보낸다';
    if(wr.length)x+=' · '+link(wr)+'은 쓰던 글이 있어 빠진다 — 그 결정에서 보낸다';
    if(bad.length)x+=' · '+link(bad)+'은 「다시 보내기」로';
    var bx=m.querySelector('.bx');if(bx)bx.innerHTML=x;
  }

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
        var q=r.querySelector('.qs');
        var p=document.createElement('p');p.className='pendline';
        p.innerHTML=ico('check_circle')+'<span><span class="st">답함 · 곧 보냄</span> · '+esc(q?q.textContent:'')+'</span>';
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
  }
  /* 화면이 가려지거나 다른 답이 나갈 때 — 보류분을 beacon 으로 먼저 보낸다(결정 28, 계약). */
  function beacon(){
    var p=clear();if(!p)return;
    var ok=false;
    try{ok=navigator.sendBeacon&&navigator.sendBeacon(p.form.action,new FormData(p.form));}catch(e){ok=false;}
    if(!ok){
      /* beacon 이 못 실렸다 — keepalive fetch 로 보낸다. 폼을 submit() 하면 지금 나가는 단건 답 제출과 부딪혀
         한쪽(보류분)이 조용히 사라질 수 있다. keepalive 는 화면이 떠나도 요청을 끝까지 보낸다. */
      try{fetch(p.form.action,{method:'POST',body:new URLSearchParams(new FormData(p.form)),credentials:'same-origin',
                               keepalive:true});}catch(e){}
    }
    /* 기기를 떠났다 — 보내는 중 칸에서 뺀다(가려진 채 남는 화면이 「보내는 중」으로 영영 바쁘지 않게) */
    pendAll(p,false);
    /* 이미 보냈다 — 「되돌리기」를 남기지 않는다. 되돌리는 길은 기록의 「다시 열기」다(결정 25). */
    p.rows.forEach(function(r){
      var pl=r.querySelector('.pendline'),q=r.querySelector('.qs');
      if(pl)pl.innerHTML=ico('check_circle')+'<span>제안대로 답함 — 보냈다 · '+esc(q?q.textContent:'')+'</span>';
    });
    if(p.line){
      if(p.line.style)p.line.style.marginTop='';
      p.line.innerHTML='<span class="meta">'+ico('check_circle')+' '+p.rows.length
        +'건 보냈다 — 되돌리려면 아래 기록의 「다시 열기」</span>';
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
        var now=Date.now();
        var addr={};p.rows.forEach(function(r){addr[r.getAttribute('data-did')]=r.getAttribute('data-addr')||'';});
        var res={iid:p.card.getAttribute('data-iid'),at:now,saved:now,wait:p.card.getAttribute('data-wait'),
                 ok:(j.ok||[]).map(function(id){return addr[id]||String(id);}),
                 fail:(j.fail||[]).map(function(x){return {id:x.id,why:x.why,addr:addr[x.id]||''};}),
                 left:j.open_left,resume:j.resume||'',touched:keepTouched(p.card,p.rows)};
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
        refresh(p.card);
      });
  }

  /* ---- 결과 줄·못 보냄(결정 19) ---- */
  function markFail(r,why){
    if(r.classList.contains('failed'))return;
    r.classList.add('failed');
    var q=r.querySelector('.qs'),def=r.querySelector('form.def');
    var e=document.createElement('div');e.className='err';e.setAttribute('role','alert');
    e.innerHTML='<span>못 보냈다 — 다시 눌러 주세요 · 제안 「'+esc(q?q.textContent:'')+'」 — '+esc(why)+'</span>';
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
    putTouched(card,res.touched);
    result(card,res);
    refresh(card);
  }

  /* ---- 묶음 고침(결정 27) ---- */
  function onRadio(inp){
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
      qs.textContent=edited?parts.join(' · '):qs.getAttribute('data-orig');}
    var card=r.closest('.dz');if(card)refresh(card);
  }

  /* ---- 「결정 대기에서 답하기」(결정 13) — 그 결정의 접이를 연다 ---- */
  function openDec(did){
    var el=document.getElementById('d'+did);if(!el)return;
    var d=el.querySelector('details.more');if(d)d.open=true;
  }

  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!f||!f.closest)return;
    if(f.matches('form.bulkf')){e.preventDefault();start(f);return;}
    /* 유예 중 다른 답(전체 POST)이 나간다 — 보류분을 먼저 보낸다(결정 28) */
    if(pend&&f!==pend.form&&f.closest('.dz'))beacon();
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
    var t=e.target;if(t&&t.type==='radio'&&/^b\d+$/.test(t.name||''))onRadio(t);
  });
  document.addEventListener('input',function(e){
    var t=e.target;if(!t||!t.matches||!t.matches(WROTE))return;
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
  document.addEventListener('wd:regrown',function(){if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',restore);else restore();
  window._wdDecideApi={start:start,undo:undo,beacon:beacon,send:send,refresh:refresh,restore:restore,onRadio:onRadio};
})();
