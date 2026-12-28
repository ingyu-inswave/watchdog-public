
(function(){
  /* 고정 간격(ms) — 그 카드가 아니면 0 */
  function every(el){return +el.getAttribute('data-refetch-every')||0;}
  var PICK=/^(checkbox|radio|range|color|file|button|submit|reset|image|hidden)$/i;
  /* 자리 안 입력란에 친 것이 있거나 포커스가 안에 있나 — `web/fresh.js` 의 판정(`wdFresh.pure.dirty`)을 빌린다. 고정 간격 카드가 아니면 글을
     치는 칸만 본다(이슈 #20749) — 눌러 둔 라디오의 포커스나 화면이 미리 고른 값 때문에 「확인 중」 조각이 안 채워지면 안 된다 */
  function typing(el){
    var a=document.activeElement,all=every(el)>0;
    function mine(x){
      if(x.closest&&x.closest('.rp-acts'))return false;      /* 행 속 숨은 원본(`rowpanel.acts`) — 판에 친 글을 스크립트가 옮겨 적은 자리다(web/rules.js) */
      return x.tagName==='TEXTAREA'||x.tagName==='INPUT'&&(all||!PICK.test(x.type||''))||all&&x.tagName==='SELECT';
    }
    if(a&&a!==document.body&&el.contains(a)&&mine(a))return true;
    var K=window.wdKeep,d=window.wdFresh&&window.wdFresh.pure&&window.wdFresh.pure.dirty;
    if(!d)return false;
    var els=el.querySelectorAll('input, textarea, select');
    for(var i=0;i<els.length;i++)if(mine(els[i])&&d(els[i])&&!(K&&K.held&&K.held(els[i])))return true;      /* 이 기기에 남긴 글은 갈아 낀 뒤 되살아난다 */
    return false;
  }
  /* 자리 안을 누르고 있나(이슈 #20749) — 누르고 떼는 사이 갈리면 click 이 나지 않아 접이가 안 열리고 단추가 안 눌린다. click 은 뗀 바로 뒤에
     나므로 조금 더 둔다. 오른쪽 단추는 메뉴가 뗌을 삼켜 끝을 모르니 세지 않는다 */
  var press=null;
  if(window.addEventListener){
    window.addEventListener('pointerdown',function(e){press=e.button?null:e.target;},true);
    ['pointerup','pointercancel'].forEach(function(t){window.addEventListener(t,function(){
      var was=press;setTimeout(function(){if(press===was)press=null;},100);
    },true);});
  }
  /* 자리 안 행의 ⋯ 메뉴가 열려 있거나 10초 유예 중인 줄이 있나(이슈 #20619) — 갈아 끼우면 누르려던 메뉴가 사라지고 접어 둔 줄이 되살아난다.
     맡길 거리는 세션 상태를 모으는 첫 1분 동안 이 길로 통째 바뀐다 */
  function held(el){
    var S=window.esqSwipe;
    if(press&&el.isConnected&&el.contains(press))return true;
    return !!(el.isConnected&&el.querySelector&&(el.querySelector('details.rowmenu[open]')||(el.querySelector('details.ra')&&S&&S.pending&&S.pending())));
  }
  /* 사람이 편 접이를 갈아 끼운 뒤에도 편다(이슈 #20683) — 남긴 글이 있어도 갈아 끼우니, 닫히면 쓰던 글이 사라진 듯 보인다. 머리글로 짝을 찾고,
     머리글이 바뀌었으면(개수가 든 말) 접이 수가 같을 때만 자리로 찾는다 */
  function folds(root){
    var l=[].slice.call(root.querySelectorAll?root.querySelectorAll('details'):[]),seen={};
    if(root.tagName==='DETAILS')l.unshift(root);
    return l.map(function(d){
      var s=d.querySelector('summary'),k=d.id||(s?s.textContent.replace(/\s+/g,' ').trim():'');
      seen[k]=(seen[k]||0)+1;
      return {d:d,k:k+'\n'+seen[k],open:d.open};
    });
  }
  function reopen(was,node){
    var now=folds(node);
    was.forEach(function(w,i){
      if(!w.open)return;
      var hit=now.filter(function(x){return x.k===w.k;})[0]||(now.length===was.length?now[i]:null);
      if(hit)hit.d.open=true;
    });
  }
  /* 다시 읽기 한 번 예약(이슈 #20494 답 초안 세션) — 탭이 가려져 있거나 자리 안에 쓰던 글·포커스가 있으면 그 번은 건너뛴다
     (가려진 탭이 팀 서버를 계속 읽지 않게, 갈아 끼우면 친 글을 잃지 않게). n 은 1 + 잇단 실패 수다 */
  function later(el,src,n,ms){
    var tick=function(){
      if(!el.isConnected)return;
      if(document.hidden||typing(el)){setTimeout(tick,ms);return;}
      el.dataset.frag=src;
      load(el,n);
    };
    setTimeout(tick,ms);
  }
  var FIXED_FAILS=6;   /* 고정 간격 자리가 잇달아 못 받으면 멈추는 횟수 — 서버가 4xx·5xx 를 내도 5초마다 두드리지 않는다 */
  /* 끝내 못 받은 자리의 다음 동작(단추 규칙 1-8, 이슈 #20506) — 지금 주소를 다시 연다 */
  var REREAD='<a class="btn ghost sm" href="" data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 읽기</a>';
  function load(el,n){
    fetch(el.dataset.frag).then(function(r){
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      var t=document.createElement('template');
      t.innerHTML=h;
      var node=t.content.firstElementChild;
      if(held(el)){setTimeout(function wait(){if(held(el))setTimeout(wait,500);else if(el.isConnected)load(el,n);},500);return;}      /* 놓으면 그때 새로 받는다 */
      /* 받아 오는 사이 치기 시작했다(이슈 #20749) — 갈면 포커스가 빠져 뒷글자를 잃고, 영문이면 그 글자가 화면 단축키로 간다. 이 답은 버리고
         놓은 뒤 새로 받는다. 놓자마자 받지 않는 것은 글 칸 밖 단추를 누르는 참일 수 있어서다 */
      if(el.isConnected&&typing(el)){later(el,el.dataset.frag,every(el)?Math.min(n,1):n,every(el)||4000);return;}
      if(!node){el.remove();return;}
      /* 포커스가 이 자리 안에 있었으면 같은 항목으로 되돌린다(#1077) */
      var fk=window._focusKeep&&window._focusKeep.key(el);
      var was=folds(el);
      el.replaceWith(node);
      reopen(was,node);
      if(window.wdKeep)window.wdKeep.restore(node);
      if(fk)window._focusKeep.restore(node,fk);
      var again=node.getAttribute('data-refetch');
      if(!again)return;
      var ms=every(node);
      if(ms>0){
        /* 고정 간격으로 계속 다시 읽는다(이슈 #20494 답 초안 세션) — 받은 조각이 표식을 떼면 멈춘다. 받으면 실패 수를 지운다 */
        later(node,again,1,ms);
        return;
      }
      if(n<4){
        setTimeout(function(){
          node.dataset.frag=again;
          load(node,n+1);
        },4000*Math.pow(2,n));
      }else{
        var b=node.querySelector('.busy');
        if(b)b.textContent=' · 갱신 지연 — 새로고침으로 확인';
        /* 끝내 못 받은 자리가 스스로 말할 글(이슈 #1327 B10) — 「모으는 중」을 그 글 + 「다시 읽기」로 바꾼다 */
        var g=node.querySelector('[data-giveup]');
        if(g){g.textContent=g.getAttribute('data-giveup')+' ';g.insertAdjacentHTML('beforeend',REREAD);}
      }
    }).catch(function(){
      var ev=every(el);
      if(n>0&&ev>0&&el.isConnected){
        /* 고정 간격 자리 — 끊겨도 다음 번에 다시 읽되, FIXED_FAILS 번 잇달아 못 받으면 멈추고 「다시 읽기」를 단다 */
        if(n<FIXED_FAILS){later(el,el.dataset.frag,n+1,ev);return;}
        var p=document.createElement('p');p.className='meta';p.setAttribute('data-refetch-stop','');
        p.textContent='다시 읽지 못해 멈췄다 ';p.insertAdjacentHTML('beforeend',REREAD);
        el.appendChild(p);
        return;
      }
      if(n>0)return;
      /* 자리가 스스로 실패 글을 든 경우(이슈 #1964 계보 카드 띄우기 자리) — 경고 상자 대신 그 글을 링크로 그린다 */
      var fb=el.getAttribute('data-fail');
      if(fb){
        var p=document.createElement('p');p.className='cs-pend';
        var l=document.createElement('a');l.href=el.getAttribute('data-fail-href')||'';l.textContent=fb;
        p.appendChild(l);el.removeAttribute('data-frag');el.textContent='';el.appendChild(p);
        return;
      }
      el.className='alert';
      el.innerHTML='<b><span class="msr" aria-hidden="true">warning</span> 카드를 불러오지 못했다</b>'
        +'<p class="empty-act">'+REREAD+'</p>';
    });
  }
  /* 조각을 통째로 갈아 낀 화면(이슈 상세의 옆 칸, web/req_card.js)은 새로 선 자리를 이것으로 받는다 */
  window._fragScan=function(root){root.querySelectorAll('[data-frag]').forEach(function(el){load(el,0)})};
  window._fragScan(document);
})();
