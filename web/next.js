(function(){
  /* 다음 할 일(이슈 #1327) — 손댈 것 행(공용 `.rp-row`)과 이슈 상세 머리 한 줄. 옛 「지금」 손댈 것 절(`now_list`)은 #20145 판 2·#20192 로 걷었다.
     ① 「N건 더 보기」 펼침을 갈래별로 sessionStorage 에 둔다(B11) — 다시 받아도 편 채로.
     ② 「봤음」은 누르는 순간 서버에 적고 그 전 값을 받는다. 토스트 10초 안의 되돌리기가 그 값으로 다시 적는다(결정 28).
     ③ 폰 판정일 때만 안 본 리포트 행 왼쪽 밀기 = 봤음, 멈춤 행 밀기 = 다시 띄우기·보관(10초 뒤 보냄, 이슈 #1229).
        밀기는 공통 엔진 `web/swipe.js`(`window.esqSwipe`, 이슈 #1229)가 하고 여기는 행이 무엇을 하는지만 알려 준다.
        폰 판정·진동도 그쪽 한 곳이다 — swipe.js 가 이 파일보다 먼저 실린다.
     ④ 「지금」 화면(`[data-own-ptr]`)의 첫 행 힌트·당겨서 새로고침·다시 받기 hook(`wdFresh.refresh`)은 그 쪽과 함께 걷었다(#20145 판 2).
     ⑤ 「방금 처리」 줄 — 밀어서 보낸 멈춤 동작·봤음을 공통 목록(web/recent_done.js)에 넣는다. 그림은 그 파일이 절 아래 자리에 한다.
     ⑥ 다시 받기 `refetch` 를 `window.nxRefetch` 로 내놓는다 — 결정 판(web/decpanel.js)이 답을 보낸 뒤 손댈 것을 다시 받는다.
     조각은 frag.js 가 끼운다 — 여기는 위임 이벤트만 쓰고, 다시 받을 주소는 조각 뿌리의 data-src 에서 읽는다. */
  if(window._nx)return;window._nx=1;
  var S=window.esqSwipe,EASE=S.EASE,dur=S.dur;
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
     같은 「못 읽었다」 글과 「다시 읽기」. 그사이 새 다시 받기가 자리를 바꿨으면(isConnected 거짓) 옛 줄은 멈춘다.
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
      if(g){g.textContent=g.getAttribute('data-giveup')+' ';
        g.insertAdjacentHTML('beforeend','<a class="btn ghost sm" href="" data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 읽기</a>');}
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
     행 안 `form[data-sw]`. 봤음은 누르는 순간 적는다(결정 28 — 되돌리기가 이전 값으로 다시 적는다). 멈춤 동작(다시 띄우기·
     보관)은 엔진 `defer` 가 행을 접고 10초 뒤에 보낸다 — 그 안의 되돌리기면 아무것도 안 보낸다. */
  var STALL={resume:{label:'다시 띄우기',icon:'play_arrow',cls:'go',word:'다시 띄우기 — 10초 뒤 다음 회차를 띄운다'},
             archive:{label:'보관',icon:'inventory_2',cls:'put',word:'보관한다'}};
  /* 다른 PC 에 뜰 행이면 밀기의 글도 그 PC 를 말한다 — 폼의 `pc` 칸이 그 이름이다(이슈 #20676) */
  function atPc(a,f){
    var p=a&&f&&f.querySelector('input[name="pc"]');
    return p&&p.value?{label:p.value+' 에 '+a.label,icon:a.icon,cls:a.cls,word:p.value+' 에 '+a.word}:a;
  }
  S.bind('.nw-todo','.rp-row[data-swipe-l],.rp-row[data-swipe-r]',function(row,dir){
    var name=row.getAttribute(dir==='l'?'data-swipe-l':'data-swipe-r');
    if(name==='seen'){
      var f=row.querySelector('form[data-seen]');if(!f)return null;
      return {label:'봤음',icon:'visibility',cls:'go',run:function(){seen(f);}};
    }
    var a=STALL[name],g=a?row.querySelector('form[data-sw="'+name+'"]'):null;if(!g)return null;
    a=atPc(a,g);
    return {label:a.label,icon:a.icon,cls:a.cls,run:function(){stall(row,g,name,a);}};
  });
  function stall(row,f,name,a){
    var iid=row.getAttribute('data-iid')||'',todo=row.closest('.nw-todo');
    S.defer(f,{row:row,text:'#'+iid+' '+a.word,sentText:'#'+iid+' '+a.label+' — 이미 보냈다',nums:[todo&&todo.querySelector('.nw-cnt')],onSent:function(how){
      recentAdd(iid,name);
      if(how!=='beacon'&&!S.pending())refetch(document.querySelector('.nw-todo[data-src]'));   /* 서버 값으로 맞춘다 — 기다리는 것이 없을 때만 */
    }});
  }

  /* ⑤ 「방금 처리」 — 그림·목록은 공통 web/recent_done.js(`window.esqRecent`, 이 파일보다 먼저 실린다). 그 파일이 없는 화면
     (이슈 상세 머리 한 줄)에는 멈춤 행 밀기도 없다 */
  function recentAdd(iid,kind,extra){if(window.esqRecent)window.esqRecent.add(iid,kind,extra);}

})();
