
(function(){
  /* .tgl 체크박스: Enter 도 Space 처럼 토글(#780 3f). 체크박스의 Enter 기본 동작은 없다. */
  document.addEventListener('keydown',function(e){
    if(e.key!=='Enter'||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    var t=e.target;
    if(!t||!t.classList||!t.classList.contains('tgl'))return;
    e.preventDefault();t.click();
  });
})();

(function(){
  var inp=document.getElementById('codeq');if(!inp)return;
  var box=document.getElementById('hits'),base=inp.dataset.hits,seq=0,timer=null,poll=null,polls=0;
  // 돋보기(`/search`) 전용 갈래(#1381 ④) — /code 는 150ms 디바운스와 요청 방식 그대로다.
  // 앞 fetch 를 AbortController 로 끊고, 탭마다 무작위 cid 와 늘어나는 gen 을 실어 서버가
  // 같은 cid 의 앞 요청을 멈추게 한다. 번호 꼴이면 바로 가기만 담은 빠른 조각(jump=1)을 함께 받는다.
  var SEARCH=/\/search\/hits$/.test(base||''),DEBOUNCE=SEARCH?20:150,ctl=null,gen=0;
  var cid=SEARCH?Math.random().toString(36).slice(2,12)+Date.now().toString(36):'';
  var jumpRe=[];
  try{jumpRe=JSON.parse(inp.dataset.jump||'[]').map(function(s){return new RegExp(s,'i');});}catch(_){jumpRe=[];}
  function isJump(v){v=(v||'').trim();for(var i=0;i<jumpRe.length;i++)if(jumpRe[i].test(v))return true;return false;}
  var again0=box&&box.getAttribute('data-refetch');
  if(again0){if(polls++<15){poll=setTimeout(function(){run(again0)},2000);}}
  // 좁은 칸에서 줄의 첫 일치가 오른쪽 밖에 걸리면 그 앞 24px 까지 가로로 민다(#760 G4-7) —
  // 앞 맥락 40칸이 폰 칸을 다 채웠다. 이미 보이는 줄·접혀 폭이 0 인 줄은 그대로 둔다.
  // 읽기를 다 한 뒤 쓰기를 몰아 줄마다 배치를 다시 재지 않는다.
  // 기준은 줄 번호 오른쪽이다 — 번호(`.ln`)는 줄 안에 붙박혀(ui.CSS) 밀린 글자를 덮는다.
  function fit(root){
    var hs=root&&root.querySelectorAll?root.querySelectorAll('.hit'):[],todo=[];
    for(var i=0;i<hs.length;i++){
      var h=hs[i],m=h.querySelector('mark');if(!m||!h.clientWidth)continue;
      var hr=h.getBoundingClientRect(),mr=m.getBoundingClientRect(),ln=h.querySelector('.ln');
      var edge=ln?ln.getBoundingClientRect().right:hr.left;
      if(mr.right>hr.right)todo.push([h,mr.left-edge-24]);
    }
    for(var j=0;j<todo.length;j++)todo[j][0].scrollLeft+=todo[j][1];
  }
  fit(box);
  window._hitsFit=function(){fit(box)};      // 스크립트가 편 파일(모두 펼치기·기억, web/foldall.js)은 change 가 없어 여기로 부른다
  // 접혀 있던 파일을 펴면 그 안 줄도 같은 자리로.
  document.addEventListener('change',function(e){
    var t=e.target;
    if(t&&t.classList&&t.classList.contains('tgl')&&t.closest&&t.closest('#hits'))fit(t.parentNode);
  });
  function params(){
    var re=document.getElementById('codere'),refs=document.getElementById('coderefs');
    var p=new URLSearchParams();p.set('q',inp.value);
    if(re&&re.checked)p.set('mode','re');
    if(refs&&refs.value)p.set('refs',refs.value);
    var tab=document.getElementById('codetab');if(tab&&tab.value)p.set('tab',tab.value);
    var g=document.getElementById('codeg');if(g&&g.value)p.set('g',g.value);
    var cw=document.getElementById('codeword');if(cw&&cw.checked)p.set('w','1');
    var cc=document.getElementById('codecase');if(cc&&cc.value)p.set('c',cc.value);
    var ch=document.getElementById('codech');if(ch&&ch.value)p.set('ch',ch.value);
    var ra=document.getElementById('codeall');if(ra&&ra.checked)p.set('repos',ra.value);
    return p.toString();
  }
  function swap(h){
    var t=document.createElement('template');t.innerHTML=h;
    var n=t.content.firstElementChild;if(!n)return;
    box.replaceWith(n);box=n;fit(n);
    var again=n.getAttribute('data-refetch');
    if(again){
      if(polls++<15){clearTimeout(poll);poll=setTimeout(function(){run(again)},2000);}
      else{var b=n.querySelector('.busy');if(b)b.textContent+=' · 30초 넘게 준비 중 — 새로고침으로 확인';}
    }else{polls=0;}
  }
  function esc(s){
    return String(s).replace(/[&<>"]/g,function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];
    });
  }
  function leap(){
    var g=box&&box.getAttribute('data-go');
    if(g)location.replace(window.__off?window.__off(g):g);
  }
  function runSearch(u,jump){
    var my=++seq,full=false,tab=document.getElementById('codetab');
    if(ctl)ctl.abort();
    ctl=(typeof AbortController==='function')?new AbortController():null;
    var opt=ctl?{signal:ctl.signal}:{},sep=u.indexOf('?')<0?'?':'&';
    function quiet(e){return e&&e.name==='AbortError';}
    if(isJump(inp.value)&&(!tab||!tab.value||tab.value==='all')){
      fetch(u+sep+'jump=1',opt).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})
        .then(function(h){if(my!==seq||full)return;swap(h);if(jump&&box.getAttribute('data-go'))leap();})
        .catch(function(){});
    }
    fetch(u+sep+'cid='+cid+'&gen='+(++gen),opt).then(function(r){
        if(r.status===204)return null;if(!r.ok)throw new Error(r.status);return r.text();})
      .then(function(h){if(h===null||my!==seq)return;full=true;swap(h);if(jump)leap();})
      .catch(function(e){if(my!==seq||quiet(e))return;
        box.innerHTML='<div class="alert"><b>검색 실패</b>'+esc(e)+'</div>';});
  }
  function run(u,jump){
    if(SEARCH)return runSearch(u,jump);
    var my=++seq;
    fetch(u).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})
      .then(function(h){if(my!==seq)return;swap(h);if(jump)leap();})
      .catch(function(e){if(my!==seq)return;
        // e 는 네트워크·서버가 준 값이라 HTML 에 그대로 이어 붙이면 안 된다
        // (다른 곳 전부 esc 하는 규율을 JS 도 지킨다) — innerHTML 로 붙이되
        // 텍스트 부분은 escape 한다.
        box.innerHTML='<div class="alert"><b>검색 실패</b>'+esc(e)+'</div>';});
  }
  function go(jump){
    clearTimeout(poll);
    // 빈 입력 = 최근 항목(spec D7) — 지우지 않고 조각을 다시 받는다(R16). /code 는
    // 서버가 빈 뿌리를 내므로 동작이 같다. run() 이 seq 를 올려 늦은 응답을 버린다.
    if(!inp.value.trim()){history.replaceState(null,'',location.pathname);run(base);return;}
    var qs=params();
    history.replaceState(null,'',location.pathname+'?'+qs);
    run(base+'?'+qs,jump===true);
  }
  inp.addEventListener('input',function(){clearTimeout(timer);timer=setTimeout(go,DEBOUNCE);});
  // 좁힘 칸도 같은 디바운스로 다시 돈다 — 칸이 없는 화면에선 건너뛴다
  var gi=document.getElementById('codeg');
  if(gi)gi.addEventListener('input',function(){clearTimeout(timer);timer=setTimeout(go,DEBOUNCE);});
  var re=document.getElementById('codere');if(re)re.addEventListener('change',go);
  // 같이 볼 ref 칸 — 확정(change)에만 다시 돈다. 글자마다 돌리면 반쯤 친 ref 가
  // rev-parse 를 타고 "해석 안 됨" 절이 깜빡인다. 칸이 없는 화면에선 건너뛴다.
  var ri=document.getElementById('coderefs');if(ri)ri.addEventListener('change',go);
  // 대소문자·단어 단위는 확정(change)에만 다시 돈다 — 손잡이라 디바운스가 필요 없다.
  // `go()` 가 params() 를 다시 읽으므로 off 는 자연히 0(첫 장)으로 돌아간다.
  var cw2=document.getElementById('codeword');if(cw2)cw2.addEventListener('change',go);
  var cc2=document.getElementById('codecase');if(cc2)cc2.addEventListener('change',go);
  // 견줄 base 칸도 확정(change)에만 다시 돈다 — 글자마다 돌리면 반쯤 친 값으로
  // git diff 가 매번 돈다.
  var ch2=document.getElementById('codech');if(ch2)ch2.addEventListener('change',go);
  var ra2=document.getElementById('codeall');if(ra2)ra2.addEventListener('change',go);
  // `data-page` 링크(앞/뒤 장)는 조각을 갈아 끼운다 — 페이지 이동이 아니다.
  // 조각은 swap 마다 새 노드라 링크에 직접 못 걸고 document 위임으로 잡는다.
  // 주의: 이 스크립트는 **모든 페이지**에 실린다 — 주석에 화면 낱말을 그대로 쓰면
  // 그 낱말이 온 사이트 HTML 에 섞인다(실측: 알림·판정 화면의 「없어야 한다」
  // 단언 2건이 여기 주석 때문에 깨졌다).
  document.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[data-page]');
    if(!a)return;e.preventDefault();clearTimeout(timer);clearTimeout(poll);
    var h=a.getAttribute('href');run(h);
    history.replaceState(null,'',location.pathname+'?'+h.split('?')[1]);
  });
  // 받은 것을 늘 같은 자리에 끼운다 — 성공이든 아니든. 삼키면 눌러도 아무 일이
  // 안 일어나 번호가 왜 안 먹는지 읽을 자리가 없어진다(서버는 실패도 같은 뿌리
  // 모양으로 낸다). 서버 것이 아니면 상태값만 담은 뿌리를 직접 만든다.
  function peekin(a,h,st){
    var t=document.createElement('template');t.innerHTML=h;
    var n=t.content.firstElementChild;
    if(!n||!n.classList||!n.classList.contains('peek')){
      n=document.createElement('div');n.className='peek';
      n.innerHTML='<div class="alert"><b>'+esc(st)+'</b></div>';
    }
    a.after(n);
  }
  // 히트 줄 번호를 누르면 그 줄 맥락 조각을 받아 히트 바로 아래에 끼운다. 한 번 더
  // 누르면 접는다. 손잡이는 번호(.ln) 하나다 — 히트 링크 자체의 기본 이동은 살린다.
  // 히트 href 는 `<base>/blob/<path>[?…]#L<n>` 이라 거기서 조각 주소를 만든다.
  // 쿼리는 버린다(패널 화면에서 chrome=0 이 붙는다).
  function peekToggle(a){
    var open=a.nextElementSibling;
    if(open&&open.classList.contains('peek')){open.remove();return;}
    var m=(a.getAttribute('href')||'').match(/^(.*)\/blob\/([^?#]*)(?:\?[^#]*)?#L(\d+)$/);
    if(!m)return;
    fetch(m[1]+'/peek/'+m[2]+'?l='+m[3]+'&c=5')
      .then(function(r){return r.text().then(function(h){peekin(a,h,r.status);});})
      .catch(function(err){peekin(a,'',err);});
  }
  document.addEventListener('click',function(e){
    var ln=e.target.closest&&e.target.closest('.hit .ln');if(!ln)return;
    e.preventDefault();e.stopPropagation();
    peekToggle(ln.closest('.hit'));
  });
  /* 포커스한 결과 행의 Space = 줄 번호를 누른 것과 같다(#780 3f). Enter 는 지금처럼 파일을 연다. */
  document.addEventListener('keydown',function(e){
    if(e.key!==' '||e.defaultPrevented||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    var a=e.target;
    if(!a||!a.matches||!a.matches('a.hit'))return;
    e.preventDefault();peekToggle(a);
  });
  inp.form&&inp.form.addEventListener('submit',function(e){e.preventDefault();clearTimeout(timer);go(true);});
})();

/* 코드 상자 가장자리 그림자(이슈 #20317 판단 35, CSS `.edge-r`) — 가로로 굴리는 코드 상자의 오른쪽에 더 있으면 `.edge-r` 과 굴린
   거리 `--edge-x` 를 달고, 끝까지 밀면 뗀다. 굴림(잡는 단계에서 상자의 scroll)·창 크기·상자 크기(글자 크기를 바꾸면 줄 높이가 바뀐다)·
   새로 붙은 상자(조각 바꿔 끼우기·대화 흐름)에 다시 잰다. 상자 안 글이 바뀌어도 그 상자를 다시 잰다. 모든 화면에 실린다 — 상자가
   없으면 아무것도 안 한다. 다는 것은 클래스와 상자 인라인 변수 하나뿐이라 지켜보는 갈래(childList·characterData)에 다시 걸리지 않는다. */
(function(){
  if(typeof window==='undefined'||!document.documentElement)return;   /* 문서 없는 시험 대역 */
  var SEL='.code,.diff,.diff.side .dl,.diff.side .dr,.md pre';
  var seen=typeof WeakSet==='function'?new WeakSet():null,ro=null,todo=[],all=false,queued=false;
  /* 값이 그대로면 쓰지 않는다 — 큰 파일을 그리는 동안 같은 상자가 한 프레임에 수천 번 들어와도 스타일을 다시 셈하게 하지 않는다 */
  function mark(el){
    var more=el.scrollLeft+el.clientWidth<el.scrollWidth-1,x=more?el.scrollLeft+'px':'';
    if(el.style.getPropertyValue('--edge-x')!==x){if(x)el.style.setProperty('--edge-x',x);else el.style.removeProperty('--edge-x');}
    if(more!==el.classList.contains('edge-r'))el.classList.toggle('edge-r',more);
    if(ro&&seen&&!seen.has(el)){seen.add(el);ro.observe(el);}
  }
  function flush(){
    queued=false;
    var list=all?document.querySelectorAll(SEL):todo,done=[];all=false;todo=[];
    for(var i=0;i<list.length;i++){if(done.indexOf(list[i])<0){done.push(list[i]);mark(list[i]);}}
  }
  function later(el){
    if(el)todo.push(el);else all=true;
    if(queued)return;queued=true;
    (window.requestAnimationFrame||setTimeout)(flush);
  }
  if(typeof ResizeObserver==='function')ro=new ResizeObserver(function(es){for(var i=0;i<es.length;i++)later(es[i].target);});
  document.addEventListener('scroll',function(e){
    var t=e.target;if(t&&t.nodeType===1&&t.matches(SEL))mark(t);
  },true);
  window.addEventListener('resize',function(){later(null);});
  window.addEventListener('load',function(){later(null);});
  if(typeof MutationObserver==='function'){
    new MutationObserver(function(ms){
      for(var i=0;i<ms.length;i++){
        var m=ms[i],t=m.target.nodeType===1?m.target:m.target.parentElement,box=t&&t.closest?t.closest(SEL):null;
        if(box)later(box);
        for(var j=0;j<m.addedNodes.length;j++){
          var n=m.addedNodes[j];if(n.nodeType!==1)continue;
          if(n.matches(SEL))later(n);
          var inner=n.querySelectorAll(SEL);for(var k=0;k<inner.length;k++)later(inner[k]);
        }
      }
    }).observe(document.documentElement,{childList:true,subtree:true,characterData:true});
  }
  window.wdCodeEdge=mark;
  later(null);
})();
