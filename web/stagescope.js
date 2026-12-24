/* 폰 단계 껍데기의 보는 저장소 이름표·「다른」 칩(이슈 #20283) — 껍데기 문서(`body.stage-shell`, `stageshell.scope_chip`)만 싣는다.
   칸 문서(`body.stage`)는 크롬 화면이라 머리(`.top`) 안에 이름표(`.topscope`)·「다른」 칩(`.topother`)이 다 있지만 `stage.css` 가 폰에서 머리째
   감춘다. 이 스크립트가 맨 칸(`.sg-slot:not(.off)` 의 iframe) 문서의 두 칩을 껍데기 `#sg-scope` 로 베껴 그린다.
     1. 베끼는 것 — 이름표의 `[data-scope-name]` 글·`aria-label`, 「다른」 칩의 안 글(`innerHTML`)·`hidden`·`hot`·`aria-label`. 「다른」 칩은 맨 칸의
        메뉴 숫자 스크립트(menucnt.js)가 5초마다 칠한다 — 그 칠을 따라간다.
     2. 다시 베끼는 때 — 몸 class(`sg-h`·`sg-f`, stage.js drawHead)·`#sg-slots` 하위 class/자식 변화, iframe `load`(문서에 캡처로), 맨 칸 문서의
        두 칩·드로어 고르개(`.dscope`) 변화(맨 칸이 바뀌거나 칸이 다시 실리거나 세 원소가 갈리면 다시 붙는다).
     3. 맨 칸에 이름표가 없으면(그 화면이 머리를 안 그린다·아직 안 실렸다) `#sg-scope` 를 감추고 몸 표지 `sg-sc` 를 뗀다. 보이면 `sg-sc` 와
        `--sg-scw`(칩 폭 + 간격 — 머리·면 줄이 오른쪽을 비운다)를 몸에 단다.
     4. 누르면 맨 칸 문서의 고르개(`wdScope.open`)를 연다 — 폰이면 그 문서의 상세 시트다. 껍데기에는 scope.js 가 없다.
     5. 칸 사이 따라가기(이슈 #20179 판 6 작업 3 — 데스크톱 셸과 한 함수) — 칸 창 목록·칸 수를 `wdPane.scopeShell` 로 걸고 칸 문서가 실릴 때마다
        `wdPane.hookScope` 로 듣는다. 한 칸이 고르면(그 문서의 `wd:scope`, by 'pick') 다른 산 칸이 `wdScope.follow` 로 따라간다(web/pane.js
        `scopeFollow`). 쿠키는 고른 칸이 이미 바꿨으니(사외 길은 칸마다 제 주소가 기억이다) 그 칸들은 이름을 갈고 본문만 다시 받는다.
        창이 없는 칸(쉬는 칸)은 `idle(낱말)` 몫이다 — 사외 길이면 그 칸이 깰 주소의 범위를 scope.js 의 한 함수(`relayHref` — SKIP 경로는 `wdscope=`)로
        갈아 둔다(stage.js `wdStageShell.restUrls`, 판 6 작업 3 리뷰 I-3). 쿠키 길은 깰 때 쿠키를 읽으니 아무것도 안 한다.
   칩은 면 줄(`nav.sg-faces`) 밖(`#sg-scope`)에 선다 — stage.js 가 면 줄의 `a` 를 통째 다시 짓는다.
   DOM 없는 판정은 `pure` 에 모았다(tests/test_stagescope_js.py 가 node 로 잰다). */
(function(){
  if(window.wdStageScope)return;
  /* 칩 그리기(1~4번)는 껐다(이슈 #20420 ①) — 위 머리의 칩이 탭 줄을 덮어 「보는 저장소」는 칸 문서 메뉴 시트의 「보는 저장소」 줄(web/sheet.js, 이슈 #20679)이 맡는다.
     5번 칸 사이 따라가기는 그대로 둔다. 되살릴 일이 생기면 이 값만 켜면 `#sg-scope`·`sg-sc`·`--sg-scw` 가 다시 선다 */
  var DRAW=false;

  /* ── 순수 판정 ── */
  /* 맨 칸에서 읽은 값 src(없으면 null — 이름표가 없다) → 껍데기 꼴. 「다른」 칩이 없는 문서면 감춘다 */
  function view(src){
    if(!src||src.name==null)return {show:false};
    var o=src.other;
    return {show:true,name:String(src.name),label:src.label||('보는 저장소: '+src.name),
            other:o?{html:o.html||'',hidden:!!o.hidden,hot:!!o.hot,label:o.label||''}:{html:'',hidden:true,hot:false,label:''}};
  }

  /* 칸 기록의 주소 u(접두 뗀 앱 주소, stage.js `canon`)를 사외 길 낱말 word 로 간 주소 — R 은 scope.js 의 `relayHref`. 접두가 없는 주소라 접두
     없이 간다. R 이 없으면 그대로 */
  function restUrl(u, word, R){
    if(typeof R!=='function')return u;
    var x=new URL(R(new URL(u, 'https://stage.invalid').href, word, ''));
    return x.pathname+x.search+x.hash;
  }

  /* ── 손 ── */
  var body,box,chip,nameEl,other;
  var fdoc=null,fobs=null,refs=[],queued=false;

  function frames(){return Array.prototype.slice.call(document.querySelectorAll('#sg-slots .sg-slot iframe'));}
  /* 맨 칸 — 보이는 칸 가운데 맨 뒤(위에 쌓인 것) */
  function front(){
    var s=document.querySelectorAll('#sg-slots .sg-slot:not(.off)');
    for(var i=s.length-1;i>=0;i--){var f=s[i].querySelector('iframe');if(f)return f;}
    return null;
  }
  function docOf(f){try{return f&&f.contentDocument||null;}catch(e){return null;}}
  function winOf(f){try{return f&&f.contentWindow||null;}catch(e){return null;}}
  function read(d){
    var ts=d&&d.querySelector?d.querySelector('.topscope'):null;
    if(!ts)return null;
    var n=ts.querySelector('[data-scope-name]'),to=d.querySelector('.topother'),ds=d.querySelector('.dscope');
    return {name:(n||ts).textContent.trim(),label:ts.getAttribute('aria-label'),word:ds?ds.getAttribute('data-scope-word'):null,
            other:to?{html:to.innerHTML,hidden:to.hidden,hot:to.classList.contains('hot'),label:to.getAttribute('aria-label')}:null};
  }
  /* 같은 값이면 쓰지 않는다 — 쓸 때마다 변화 기록이 나서 되먹임이 돈다 */
  function cls(el,c,on){if(el.classList.contains(c)!==!!on)el.classList.toggle(c,!!on);}
  function attr(el,k,v){if(v){if(el.getAttribute(k)!==v)el.setAttribute(k,v);}else if(el.hasAttribute(k))el.removeAttribute(k);}

  function parts(d){return d&&d.querySelector?[d.querySelector('.topscope'),d.querySelector('.topother'),d.querySelector('.dscope')]:[null,null,null];}
  /* 맨 칸 문서에 붙는다 — 두 칩과 드로어 고르개만 본다(문서 전체를 보면 목록 다시 받기마다 돈다). 칩이 갈려 끼워졌거나 몸이 다 실리기 전에
     붙었으면(그때는 셋이 아직 없다) `stale` 이 지금 원소와 견줘 다시 붙인다 */
  function attach(d){
    if(fobs){fobs.disconnect();fobs=null;}
    fdoc=d;refs=parts(d);
    if(!d||typeof MutationObserver!=='function')return;
    var ts=refs[0],to=refs[1],ds=refs[2];
    var W=d.defaultView&&d.defaultView.MutationObserver||MutationObserver;
    fobs=new W(schedule);
    [ts,to].forEach(function(el){if(el)fobs.observe(el,{attributes:true,childList:true,subtree:true,characterData:true});});
    if(ds)fobs.observe(ds,{attributes:true,attributeFilter:['data-scope-word']});
  }
  /* 붙인 원소와 지금 문서의 원소가 다르면 다시 붙는다(없던 것이 생겼거나 갈려 끼워졌다) */
  function stale(d){
    var now=parts(d);
    for(var i=0;i<now.length;i++)if(now[i]!==refs[i])return true;
    return false;
  }

  function paint(){
    queued=false;
    var f=front(),d=docOf(f);
    if(d!==fdoc||stale(d))attach(d);
    var v=view(read(d));
    if(!DRAW||!v.show){
      if(!box.hidden)box.hidden=true;
      cls(body,'sg-sc',false);body.style.removeProperty('--sg-scw');
      return;
    }
    if(nameEl.textContent!==v.name)nameEl.textContent=v.name;
    attr(chip,'aria-label',v.label);
    if(other.innerHTML!==v.other.html)other.innerHTML=v.other.html;
    if(other.hidden!==v.other.hidden)other.hidden=v.other.hidden;
    cls(other,'hot',v.other.hot);
    attr(other,'aria-label',v.other.label);
    if(box.hidden)box.hidden=false;
    cls(body,'sg-sc',true);
    /* 칩 무리 왼쪽 끝부터 화면 오른쪽 끝까지 + 간격 8 — 이름표가 맨 왼쪽이다 */
    var W=document.documentElement.clientWidth||window.innerWidth,left=chip.getBoundingClientRect().left;
    body.style.setProperty('--sg-scw',Math.max(16,Math.ceil(W-left+8))+'px');
  }
  function schedule(){
    if(queued)return;
    queued=true;
    (window.requestAnimationFrame||setTimeout)(paint);
  }
  function tap(which){
    return function(e){
      var f=front(),w=winOf(f),d=docOf(f);
      if(!w||!d||!w.wdScope)return;
      e.preventDefault();
      w.wdScope.open(d.querySelector(which)||d.querySelector('.topscope'));
    };
  }

  function start(){
    body=document.body;box=document.getElementById('sg-scope');
    if(!body||!box)return;
    chip=box.querySelector('.sg-scope');nameEl=chip&&chip.querySelector('[data-scope-name]');other=box.querySelector('.sg-other');
    if(!chip||!nameEl||!other)return;
    chip.addEventListener('click',tap('.topscope'));
    other.addEventListener('click',tap('.topother'));
    if(typeof MutationObserver==='function'){
      var mo=new MutationObserver(schedule);
      mo.observe(body,{attributes:true,attributeFilter:['class']});
      var slots=document.getElementById('sg-slots');
      if(slots)mo.observe(slots,{attributes:true,attributeFilter:['class'],childList:true,subtree:true});
    }
    /* 칸이 다시 실리면(칸 안 폼 보내기·다시 싣기) 같은 문서처럼 보여도 무조건 다시 붙는다. 칸 사이 따라가기 듣개도 그 문서에 단다 */
    var WP=window.wdPane;
    if(WP&&WP.scopeShell){
      WP.scopeShell(function(){return frames().map(winOf).filter(Boolean);},function(){return frames().length;},function(word){
        var h=document.documentElement,SS=window.wdStageShell,R=window.wdScope&&window.wdScope.pure&&window.wdScope.pure.relayHref;
        if(!h||h.getAttribute('data-relay-scope')==null||!SS||typeof SS.restUrls!=='function')return;
        SS.restUrls(function(u){return restUrl(u,word,R);});
      });
      frames().forEach(function(f){WP.hookScope(winOf(f));});
    }
    document.addEventListener('load',function(e){
      if(!e.target||e.target.tagName!=='IFRAME')return;
      fdoc=null;schedule();
      if(WP&&WP.hookScope)WP.hookScope(winOf(e.target));
    },true);
    window.addEventListener('resize',schedule);
    schedule();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();

  window.wdStageScope={sync:schedule,pure:{view:view,restUrl:restUrl}};
})();
