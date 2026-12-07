(function(){
  /* 다음 할 일(이슈 #1327) — 지금 화면의 손댈 것 절(#2349 부터 `now_list` 의 `.nw-todo`, 행은 공용 `.rp-row`)과 이슈 상세 머리 한 줄.
     ① 「N건 더 보기」 펼침을 갈래별로 sessionStorage 에 둔다(B11) — 다시 받아도 편 채로.
     ② 「봤음」은 누르는 순간 서버에 적고 그 전 값을 받는다. 토스트 10초 안의 되돌리기가 그 값으로 다시 적는다(결정 28).
     ③ 폰 판정일 때만 안 본 리포트 행 왼쪽 밀기 = 봤음, 멈춤 행 밀기 = 이어 실행·대기로·보관(10초 뒤 보냄, 이슈 #1229),
        지금 화면 당겨서 새로고침(결정 19·20·38, 손맛 값 표).
        밀기는 공통 엔진 `web/swipe.js`(`window.esqSwipe`, 이슈 #1229)가 하고 여기는 행이 무엇을 하는지만 알려 준다.
        손맛 값 `T`·폰 판정·진동도 그쪽 한 곳이다 — swipe.js 가 이 파일보다 먼저 실린다.
     ④ bfcache 로 돌아오면 다음 할 일 조각을 다시 받는다(B15).
     ⑤ 「방금 처리」 줄 — 밀어서 보낸 멈춤 동작·봤음을 공통 목록(web/recent_done.js)에 넣는다. 그림은 그 파일이 절 아래 자리에 한다.
     ⑥ 다시 받기 `refetch` 를 `window.nxRefetch` 로 내놓는다 — 결정 판(web/decpanel.js)이 답을 보낸 뒤 손댈 것을 다시 받는다.
     조각은 frag.js 가 끼운다 — 여기는 위임 이벤트만 쓰고, 다시 받을 주소는 조각 뿌리의 data-src 에서 읽는다. */
  if(window._nx)return;window._nx=1;
  var S=window.esqSwipe,T=S.T,EASE=S.EASE,phone=S.phone,dur=S.dur,buzz=S.buzz;
  function ss(k,v){try{if(v===undefined)return sessionStorage.getItem(k);if(v===null)sessionStorage.removeItem(k);else sessionStorage.setItem(k,v);}catch(e){}return null;}

  /* ① 펼침 — 손댈 것의 갈래와 돌고 있음 조각의 예약 절(이슈 #20018) */
  var MORE='.nw-todo [data-more],.nw-c [data-more]';
  function applyMore(root){
    (root||document).querySelectorAll(MORE).forEach(function(b){
      var k=b.getAttribute('data-more');
      if(ss('nx-more-'+k)==='1')openMore(b,k);
    });
  }
  function openMore(b,k){
    var card=b.closest('.nw-todo,.nw-c');if(!card)return;
    card.querySelectorAll('.rp-row[data-kind="'+k+'"][hidden]').forEach(function(r){r.hidden=false;});
    b.setAttribute('aria-expanded','true');
    b.remove();
  }
  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest(MORE);if(!b)return;
    var k=b.getAttribute('data-more');ss('nx-more-'+k,'1');openMore(b,k);
  });
  if(window.MutationObserver){
    new MutationObserver(function(ms){
      for(var i=0;i<ms.length;i++)for(var j=0;j<ms[i].addedNodes.length;j++){
        var n=ms[i].addedNodes[j];if(n.nodeType===1&&(n.matches('.nw-todo,.nw-c')||n.querySelector('.nw-todo,.nw-c')))applyMore(n.parentNode||document);
      }
    }).observe(document.documentElement,{childList:true,subtree:true});
  }
  applyMore(document);

  /* 다시 받기 — 조각 뿌리의 data-src. 받은 조각이 「모으는 중」(`data-refetch`)이면 1·2·4·8·16초 뒤 다시 받는다 —
     쓰기 뒤 세션 목록 캐시를 지우면(이슈 #20004 설계 2.4) 미는 변경이 부른 다시 받기가 이 자리로 떨어지는데, 첫 로드의
     백오프(web/frag.js)는 여기서 돌지 않아 손댈 것이 「모으는 중」에 멈췄다(#20004 독립 확인). 끝내 못 받으면 frag.js 와
     같은 「못 읽었다 · 새로고침」 글. 그사이 새 다시 받기가 자리를 바꿨으면(isConnected 거짓) 옛 줄은 멈춘다.
     이미 채워진 조각이 서 있으면 「모으는 중」으로 바꾸지 않고 둔 채 다시 받는다 — 바꾸면 답하지 않은 결정 행까지 1초쯤
     통째로 비었다(#20004 독립 확인 2회차). 그동안 답한 행이 1초쯤 남지만 미는 변경 합격선(5초) 안이다 */
  function refetch(node,k){
    k=k||0;
    var src=node&&node.getAttribute('data-src');if(!src||!node.isConnected)return Promise.resolve();
    return fetch(src,{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var n=t.content.firstElementChild;if(!n||!node.isConnected)return;
      var wait=n.hasAttribute('data-refetch');
      if(wait&&k<5&&!node.hasAttribute('data-refetch')){setTimeout(function(){refetch(node,k+1);},1000*Math.pow(2,k));return;}
      node.replaceWith(n);
      if(!wait)return;
      if(k<5){setTimeout(function(){refetch(n,k+1);},1000*Math.pow(2,k));return;}
      var g=n.querySelector('[data-giveup]');
      if(g){g.textContent=g.getAttribute('data-giveup')+' · ';var a=document.createElement('a');a.href='';
        a.textContent='새로고침';g.appendChild(a);}
    }).catch(function(){});
  }
  window.nxRefetch=refetch;   /* 결정 판(web/decpanel.js)이 답을 보낸 뒤 손댈 것을 다시 받는다 — 복사본을 두지 않는다 */

  /* ② 봤음 */
  var toast=S.toast;      /* 알림은 엔진 한 곳(밀기 지연 실행도 같은 알림을 쓴다 — 화면에 하나) */
  window.nxToast=toast;   /* 같은 알림을 요건 카드(web/req_card.js, 이슈 #1556)가 쓴다 — 알림은 화면에 하나다 */
  function post(action,form,extra){
    var fd=new FormData(form);
    Object.keys(extra).forEach(function(k){fd.set(k,extra[k]);});
    return fetch(action,{method:'POST',credentials:'same-origin',body:new URLSearchParams(fd)}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.json();
    });
  }
  function seen(form){
    var iid=form.getAttribute('data-seen');
    var holder=form.closest('.nw-todo')||form.closest('.nx-line');
    var row=form.closest('.rp-row');
    if(form.dataset.busy)return;form.dataset.busy='1';
    post(form.action,form,{fmt:'json'}).then(function(j){
      if(!j||!j.ok)throw new Error('refused');
      var prev=j.prev||'';
      if(row)recentAdd(iid,'seen',{prev:prev});   /* 「방금 처리」에서 「안 봄으로」(손댈 것 행만 — 이슈 상세 머리 한 줄은 아니다) */
      var go=function(){refetch(holder);};
      if(row){row.style.transition='opacity '+dur()+'ms '+EASE;row.style.opacity='0';setTimeout(go,dur());}
      else go();
      toast('#'+iid+' 리포트를 봤음으로 뒀다',function(){
        post(form.action,form,{fmt:'json',undo:'1',prev:prev}).then(function(){
          refetch(document.querySelector('.nw-todo[data-src]')||document.querySelector('.nx-line[data-src]'));
        }).catch(function(){toast('되돌리지 못했다 — 새로고침해 확인해라');});
      });
    }).catch(function(){delete form.dataset.busy;form.submit();});
  }
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f.matches||!f.matches('form[data-seen]'))return;
    e.preventDefault();seen(f);
  });

  /* ③-1 행 밀기(폰 판정일 때만 — 판정·문턱·띠는 엔진 몫). 표식은 서버가 다는 `data-swipe-l|r`(동작 이름), 그 동작의 폼은
     행 안 `form[data-sw]`. 봤음은 누르는 순간 적는다(결정 28 — 되돌리기가 이전 값으로 다시 적는다). 멈춤 동작(이어 실행·대기로·
     보관)은 엔진 `defer` 가 행을 접고 10초 뒤에 보낸다 — 그 안의 되돌리기면 아무것도 안 보낸다. */
  var STALL={resume:{label:'이어 실행',icon:'play_arrow',cls:'go',word:'이어 실행 — 10초 뒤 다음 회차를 띄운다'},
             park:{label:'대기로',icon:'pause',cls:'put',word:'대기로 둔다'},
             archive:{label:'보관',icon:'inventory_2',cls:'put',word:'보관한다'}};
  S.bind('.nw-todo','.rp-row[data-swipe-l],.rp-row[data-swipe-r]',function(row,dir){
    var name=row.getAttribute(dir==='l'?'data-swipe-l':'data-swipe-r');
    if(name==='seen'){
      var f=row.querySelector('form[data-seen]');if(!f)return null;
      return {label:'봤음',icon:'visibility',cls:'go',run:function(){seen(f);}};
    }
    var a=STALL[name],g=a?row.querySelector('form[data-sw="'+name+'"]'):null;if(!g)return null;
    return {label:a.label,icon:a.icon,cls:a.cls,run:function(){stall(row,g,name,a);}};
  });
  function stall(row,f,name,a){
    var iid=row.getAttribute('data-iid')||'',todo=row.closest('.nw-todo');
    S.defer(f,{row:row,text:'#'+iid+' '+a.word,sentText:'#'+iid+' '+a.label+' — 이미 보냈다',nums:[todo&&todo.querySelector('.nw-cnt')],onSent:function(how){
      recentAdd(iid,name);
      if(how!=='beacon'&&!S.pending())refetch(document.querySelector('.nw-todo[data-src]'));   /* 서버 값으로 맞춘다 — 기다리는 것이 없을 때만 */
    }});
  }

  /* ③-3 행 탭·길게 누르기 → 상세 시트는 공용 행 → 판 부품(web/rowpanel.js — `.rp-row` 전부)이 건다(이슈 #2349). 여기서는
     「지금」 화면(`[data-own-ptr]`)인지만 안다 — 이 파일을 함께 싣는 이슈 상세에는 힌트를 걸지 않는다 */
  var NOW_PAGE=!!document.querySelector('[data-own-ptr]');

  /* ③-4 첫 행 힌트(Task 5) — 세션당 한 번, 손댈 것의 리포트 행(봤음 밀기, #2349 판단 27). 이슈 상세(머리 한 줄)에는 걸지 않는다 */
  if(NOW_PAGE)S.hint('.nw-todo .rp-row[data-swipe-l="seen"]');

  /* ③-2 지금 화면 당겨서 새로고침(폰 판정일 때만) — 고정(이슈 #20011 판 2)·손댈 것·돌고 있음·오늘 끝남 네 조각만 다시 받는다(#2349 빈칸 14). 할 일
     입력 값은 그대로 */
  var pl=null,ptr=null;
  function parts(){
    return ['.nw-pin[data-src]','.nw-todo[data-src]','.nw-c[data-src]','.nw-done[data-src]'].map(function(s){return document.querySelector(s);})
      .filter(Boolean);
  }
  /* 당기기의 주인 표식 — sheet.js 는 이 표식이 있으면 제 당기기(전체 reload)를 안 시작한다 */
  function nowPage(){return !!document.querySelector('[data-own-ptr]');}
  if(nowPage()&&phone()){try{document.documentElement.style.overscrollBehaviorY='contain';}catch(e){}}
  function plStart(x,y,target){
    pl=null;
    if(!phone()||!nowPage()||window.scrollY>0)return;
    if(window.esqSheet&&esqSheet.isOpen())return;   /* 시트가 열린 동안은 당기지 않는다(손짓 명세 — 시트 닫힘·맨 위일 때만) */
    if(target&&target.closest&&target.closest('[data-swipe-l],[data-swipe-r],input,textarea,select'))return;
    pl={x:x,y:y,on:false,dead:false,d:0,pid:null};
  }
  function plMove(x,y){
    if(!pl||pl.dead)return;
    var dx=x-pl.x,dy=y-pl.y;
    if(!pl.on){
      if(Math.abs(dx)<T.slop&&Math.abs(dy)<T.slop)return;
      if(dy<=0||Math.abs(dx)>Math.abs(dy)||window.scrollY>0){pl.dead=true;return;}
      pl.on=true;
      var g=document.querySelector('[data-own-ptr]');
      ptr=document.createElement('div');ptr.className='nx-ptr';ptr.setAttribute('aria-hidden','true');
      g.parentNode.insertBefore(ptr,g);
    }
    pl.d=Math.max(0,dy*T.resist);
    ptr.style.height=Math.min(pl.d,T.pull*1.5)+'px';
    var ready=pl.d>=T.pull;ptr.classList.toggle('ready',ready);
    ptr.innerHTML='<span class="msr" aria-hidden="true">refresh</span> '+(ready?'놓으면 새로 읽는다':'당겨서 새로 읽기');
  }
  function plEnd(){
    if(!pl)return;var p=pl;pl=null;if(!p.on)return;
    var el=ptr;ptr=null;
    if(p.d>=T.pull){
      buzz();
      if(el)el.innerHTML='<span class="msr" aria-hidden="true">refresh</span> 새로 읽는 중';
      Promise.all(parts().map(function(n){return refetch(n);})).then(function(){if(el)el.remove();});
    }else if(el){el.remove();}
  }
  /* 손가락은 터치 이벤트로 받는다 — 맨 위에서 아래로 끄는 손가락은 브라우저 스크롤이 가져가 pointer 쪽은 pointercancel 로
     끊기지만 touchmove 는 계속 온다. 마우스·펜은 아래 pointer 이벤트(폰 문맥의 마우스 — 자동 시험 레인)로 받는다. */
  document.addEventListener('touchstart',function(e){
    if(e.touches.length!==1)return;
    plStart(e.touches[0].clientX,e.touches[0].clientY,e.target);
  },{passive:true});
  document.addEventListener('touchmove',function(e){if(pl&&pl.pid===null)plMove(e.touches[0].clientX,e.touches[0].clientY);},{passive:true});
  function plTouchEnd(){if(pl&&pl.pid===null)plEnd();}
  document.addEventListener('touchend',plTouchEnd);
  document.addEventListener('touchcancel',plTouchEnd);
  document.addEventListener('pointerdown',function(e){
    if(e.pointerType==='touch'||!e.isPrimary||e.button!==0)return;
    plStart(e.clientX,e.clientY,e.target);if(pl)pl.pid=e.pointerId;
  },{passive:true});
  document.addEventListener('pointermove',function(e){if(pl&&pl.pid===e.pointerId)plMove(e.clientX,e.clientY);},{passive:true});
  document.addEventListener('pointerup',function(e){if(pl&&pl.pid===e.pointerId)plEnd();});
  /* pointercancel 은 빼앗긴 손짓이다(이슈 #149) — 다시 받지 않고 표시만 걷는다 */
  function cancel(e){if(!pl||pl.pid!==e.pointerId)return;pl=null;if(ptr){ptr.remove();ptr=null;}}
  document.addEventListener('pointercancel',cancel);

  /* ⑤ 「방금 처리」 — 그림·목록은 공통 web/recent_done.js(`window.esqRecent`, 이 파일보다 먼저 실린다). 그 파일이 없는 화면
     (이슈 상세 머리 한 줄)에는 멈춤 행 밀기도 없다 */
  function recentAdd(iid,kind,extra){if(window.esqRecent)window.esqRecent.add(iid,kind,extra);}

  /* ④ 다시 받기 — 당기기와 같은 조각(빈칸 14, 고정 조각은 이슈 #20011 판 2). 뒤로가기(bfcache)·탭 복귀·미는 변경 때 web/fresh.js 가 이 hook 을
     부른다(이슈 #20004 설계 2.7). 제 pageshow 처리기는 두지 않는다 — 둘이 겹치면 조각을 두 번 받는다. fresh.js 가 이
     파일보다 늦게 실리므로 이름 공간을 지우지 않고 잇는다. 지금 화면에서만 건다 — 이 파일을 함께 싣는 이슈 상세는 세 조각이
     없어(빈 hook 이 되면 상세가 영영 안 바뀐다) hook 없이 fresh.js 의 reload 를 받는다 */
  if(nowPage())(window.wdFresh=window.wdFresh||{}).refresh=function(){parts().forEach(function(n){refetch(n);});};
})();
