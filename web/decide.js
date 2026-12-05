/* 결정 바로 답하기(이슈 #1326) — 「모두 제안대로」 유예·되돌리기·beacon, 묶음 고침, 「결정 대기에서 답하기」.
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
  var pend=null;          /* {form, card, rows, timer, tick, left, toast} */

  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ico(n,cls){return '<span class="msr'+(cls?' '+cls:'')+'" aria-hidden="true">'+n+'</span>';}
  function hap(){try{if(navigator.vibrate)navigator.vibrate(10);}catch(e){}}
  function rowOf(card,did){return card.querySelector('.drow[data-did="'+did+'"]');}
  function title(r){var t=r.querySelector('.dec-t');return t?t.textContent:'';}
  function bulkInputs(card){return card?card.querySelectorAll('form.bulkf input[name=d]'):[];}
  function sessionClause(card){
    return card.getAttribute('data-wait')==='1'?'마지막 답이 나가면 세션을 이어 띄운다'
      :'다 답해도 세션은 띄우지 않는다(이어 발사 꺼짐)';
  }

  /* 일괄에 드는 결정 수와 빠지는 이유를 다시 센다(결정 7·19·27) — 고친 묶음·못 보낸 결정은 폼에서 빠진다.
     그림을 붙인 결정(이슈 #2394)도 빠진다 — 일괄 답은 그림을 싣지 않으니, 남겨 두면 붙인 그림이 말없이 버려진다. */
  function hasImg(r){return !!(r&&r.querySelector('.dimg.has'));}
  function refresh(card){
    var f=card.querySelector('form.bulkf');if(!f)return;
    var ins=bulkInputs(card),n=0,ed=[],bad=[],im=[];
    for(var i=0;i<ins.length;i++){
      var r=rowOf(card,ins[i].getAttribute('data-did'));
      var out=!!(r&&(r.classList.contains('edited')||r.classList.contains('failed')||hasImg(r)));
      ins[i].disabled=out;
      if(!out)n++;
      else if(r.classList.contains('failed'))bad.push(r);
      else if(hasImg(r)&&!r.classList.contains('edited'))im.push(r);
      else ed.push(r);
    }
    var btn=f.querySelector('button[type=submit]');
    btn.textContent=n>=2?'모두 제안대로':'제안대로';
    btn.disabled=!n;
    var m=card.querySelector('.bulkm');if(!m)return;
    /* 덮는 목록이 줄의 위(이슈 상세)인지 아래(`/decisions` 묶음 카드, 이슈 #2389)인지는 서버가 data-where 로 준다 */
    var bn=m.querySelector('.bn');if(bn)bn.textContent=(m.getAttribute('data-where')||'위')+' '+n+'건을 보이는 제안대로 한 번에 답한다';
    var link=function(rs){return rs.map(function(r){return '<a href="#'+r.id+'" data-jump="'+r.getAttribute('data-did')+'">'+esc(title(r))+'</a>';}).join(', ');};
    var x='';
    if(ed.length)x+=' · '+link(ed)+'은 고친 조합이라 빠진다 — 「이 조합으로 답」으로 보낸다';
    if(bad.length)x+=' · '+link(bad)+'은 「다시 보내기」로';
    if(im.length)x+=' · '+link(im)+'은 그림을 붙여 빠진다 — 그 결정의 답 단추로 보낸다';
    var bx=m.querySelector('.bx');if(bx)bx.innerHTML=x;
  }

  /* ---- 유예 ---- */
  function barText(card,n,left){
    return '<b>'+n+'건</b> 제안대로 답함 · <b class="cd">'+left+'</b>초 뒤 보낸다 · '+sessionClause(card);
  }
  function start(f){
    var card=f.closest('.dz');if(!card||pend)return;
    var ins=bulkInputs(card),rows=[];
    for(var i=0;i<ins.length;i++)if(!ins[i].disabled){var r=rowOf(card,ins[i].getAttribute('data-did'));if(r)rows.push(r);}
    if(!rows.length)return;
    var grace=parseInt(card.getAttribute('data-grace'),10);if(!(grace>=0))grace=10;
    hap();
    rows.forEach(function(r){
      r.classList.add('pend');
      if(!r.querySelector('.pendline')){
        var q=r.querySelector('.qs');
        var p=document.createElement('p');p.className='pendline';
        p.innerHTML=ico('check_circle')+'<span>제안대로 답함 — 아직 보내기 전 · '+esc(q?q.textContent:'')+'</span>';
        r.appendChild(p);
      }
    });
    var bulk=card.querySelector('.bulk');
    f.hidden=true;
    var line=document.createElement('div');line.className='pendbar';
    line.innerHTML='<span class="meta">'+barText(card,rows.length,grace)+'</span>'
      +'<button type="button" class="btn ghost" data-undo>'+ico('undo')+'되돌리기</button>';
    var meta=bulk.querySelector('.bulkm');if(meta)meta.hidden=true;
    bulk.appendChild(line);
    var t=document.createElement('div');t.className='dz dz-toast';t.setAttribute('role','status');
    t.innerHTML='<span>'+rows.length+'건 제안대로 답함 · <b class="cd">'+grace+'</b>초 뒤 보낸다</span>'
      +'<button type="button" class="btn" data-undo>'+ico('undo')+'되돌리기</button>';
    document.body.appendChild(t);
    pend={form:f,card:card,rows:rows,left:grace,toast:t,line:line};
    pend.tick=setInterval(function(){
      if(!pend)return;pend.left=Math.max(0,pend.left-1);
      var cds=document.querySelectorAll('.cd');for(var i=0;i<cds.length;i++)cds[i].textContent=pend.left;
    },1000);
    pend.timer=setTimeout(function(){send();},grace*1000);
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
    /* 이미 보냈다 — 「되돌리기」를 남기지 않는다. 되돌리는 길은 기록의 「다시 열기」다(결정 25). */
    p.rows.forEach(function(r){
      var pl=r.querySelector('.pendline'),q=r.querySelector('.qs');
      if(pl)pl.innerHTML=ico('check_circle')+'<span>제안대로 답함 — 보냈다 · '+esc(q?q.textContent:'')+'</span>';
    });
    if(p.line){
      p.line.innerHTML='<span class="meta">'+ico('check_circle')+' '+p.rows.length
        +'건 보냈다 — 되돌리려면 아래 기록의 「다시 열기」</span>';
    }
  }
  function send(){
    var p=clear();if(!p)return;
    var meta=p.line.querySelector('.meta');
    if(meta)meta.innerHTML=ico('progress_activity','spin')+' '+p.rows.length+'건 보내는 중';
    var b=p.line.querySelector('[data-undo]');if(b)b.remove();
    var body=new URLSearchParams(new FormData(p.form));
    fetch(p.form.action,{method:'POST',body:body,credentials:'same-origin',
                         headers:{'Accept':'application/json'}})
      .then(function(r){return r.json().catch(function(){return {};}).then(function(j){
        if(!r.ok){var er=new Error((j&&j.error)||('HTTP '+r.status));er.server=true;throw er;}return j;});})
      .then(function(j){
        var addr={};p.rows.forEach(function(r){addr[r.getAttribute('data-did')]=r.getAttribute('data-addr')||'';});
        var res={iid:p.card.getAttribute('data-iid'),at:Date.now(),wait:p.card.getAttribute('data-wait'),
                 ok:(j.ok||[]).map(function(id){return addr[id]||String(id);}),
                 fail:(j.fail||[]).map(function(x){return {id:x.id,why:x.why,addr:addr[x.id]||''};}),
                 left:j.open_left,resume:j.resume||''};
        try{sessionStorage.setItem(KEY,JSON.stringify(res));}catch(e){}
        location.reload();
      })
      .catch(function(e){
        /* 못 보냈다 — 보류분은 아직 열린 채다. 결정마다 「못 보냄」 + 「다시 보내기」(결정 19). 이유는 서버가 준 말
           (403 토큰·413 상한 등), 응답이 없으면 연결이 끊긴 것이다. */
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
    e.innerHTML='<span>제안 「'+esc(q?q.textContent:'')+'」을 보내지 못했다 — '+esc(why)+'</span>';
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
      +res.ok.map(esc).join(' · ')+(document.querySelector('section.tlsec')?' — 아래 기록으로 옮겼다':'')+'</span></p>';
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
    var j=e.target.closest&&e.target.closest('[data-jump]');
    if(j)openDec(j.getAttribute('data-jump'));
  });
  document.addEventListener('change',function(e){
    var t=e.target;if(t&&t.type==='radio'&&/^b\d+$/.test(t.name||''))onRadio(t);
  });
  window.addEventListener('pagehide',function(){if(pend)beacon();});
  /* 뒤로 가기 캐시에서 돌아오면 보낸 뒤의 옛 화면이다 — 다시 그린다 */
  window.addEventListener('pageshow',function(e){if(e&&e.persisted)location.reload();});
  document.addEventListener('visibilitychange',function(){if(document.hidden&&pend)beacon();});
  if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));
  window.addEventListener('hashchange',function(){if(/^#d\d+$/.test(location.hash))openDec(location.hash.slice(2));});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',restore);else restore();
  /* 답 그림(이슈 #2394) — 결정 행의 「그림 붙이기」 칸(`decisions._img_pick`)은 `form=` 으로 「이 글로 답」 폼에 속한다. 여기서는
     ① 고른 그림을 쌓고(다시 골라도 앞 그림이 남는다) 작은 그림으로 보이고 ② 행 안에 붙여넣은 캡처를 칸에 더하고 ③ 다른 답
     단추(이걸로 답·제안대로 답·이 조합으로 답·현 상태 유지)로 보낼 때 칸을 그 폼으로 옮겨 multipart 로 보낸다. 폼 데이터는
     submit 이벤트가 끝난 뒤에 모이므로 여기서 옮겨도 실린다. 「모두 제안대로」 일괄 답은 그림을 싣지 않는다(밖). */
  function imgIn(row){return row?row.querySelector('input.dimg-in'):null;}
  function imgShow(inp){
    var box=inp.closest('.dimg'),list=box&&box.querySelector('.dimg-list');if(!list)return;
    var fs=inp.files||[];
    list.querySelectorAll('img.dimg-th').forEach(function(o){try{URL.revokeObjectURL(o.src);}catch(e){}});
    list.textContent='';
    for(var i=0;i<fs.length;i++){
      var im=document.createElement('img');im.className='dimg-th';im.alt=fs[i].name||'붙인 그림';
      try{im.src=URL.createObjectURL(fs[i]);}catch(e){}
      list.appendChild(im);
    }
    if(fs.length){
      var x=document.createElement('button');x.type='button';x.className='btn ghost dimg-clear';
      x.textContent='그림 '+fs.length+'장 빼기';list.appendChild(x);
    }
    box.classList.toggle('has',fs.length>0);
    var card=box.closest('.dz');if(card)refresh(card);
  }
  function imgSet(inp,lists){
    var dt;try{dt=new DataTransfer();}catch(e){return false;}
    lists.forEach(function(l){for(var i=0;i<(l?l.length:0);i++){if(/^image\//.test(l[i].type||''))dt.items.add(l[i]);}});
    inp.files=dt.files;inp._wdPrev=Array.prototype.slice.call(dt.files);imgShow(inp);return true;
  }
  document.addEventListener('change',function(e){
    var t=e.target;if(!t||!t.classList||!t.classList.contains('dimg-in'))return;
    if(!imgSet(t,[t._wdPrev,t.files]))imgShow(t);
  });
  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('.dimg-clear');if(!b)return;
    var inp=imgIn(b.closest('.drow'));if(!inp)return;
    inp._wdPrev=[];if(!imgSet(inp,[])){inp.value='';imgShow(inp);}
  });
  document.addEventListener('paste',function(e){
    var row=e.target&&e.target.closest&&e.target.closest('.drow'),inp=imgIn(row),cd=e.clipboardData;
    if(!inp||!cd||!cd.files||!cd.files.length)return;
    if(imgSet(inp,[inp._wdPrev,cd.files])&&!cd.getData('text/plain'))e.preventDefault();
  });
  document.addEventListener('submit',function(e){
    var f=e.target,path='';
    try{path=new URL(f.action,location.href).pathname;}catch(x){}
    if(!f||!f.closest||!/\/decisions\/\d+\/answer$/.test(path))return;
    var inp=imgIn(f.closest('.drow'));if(!inp||!inp.files||!inp.files.length||inp.form===f)return;
    inp.removeAttribute('form');f.appendChild(inp);f.enctype='multipart/form-data';
  });

  window._wdDecideApi={start:start,undo:undo,beacon:beacon,send:send,refresh:refresh,restore:restore,onRadio:onRadio};
})();
