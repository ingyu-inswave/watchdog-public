/* Ctrl+K — 검색 창의 「동작」(이슈 #1409 T11, UX 결정 3). 옛 팔레트 창(#780)은 걷었다. 여기 남은 것은 동작의 재료다:
   포커스한 행의 동작(「이 행」)과 이 화면의 버튼(「이 화면」)을 모으고(collect), 고른 동작을 마우스로 누를 때와
   똑같이 누른다(run). 관제소 화면·새 이슈는 창이 0층 자료(/search/layer0 — 팔레트 자료와 같은 화면 목록·번호 문법)로
   그리고, 이슈는 기록 종류가 맡는다(결정 3 — 옮기지 않는다). 옛 팔레트 조건의 새 자리는
   tests/test_palette.py 의 `test_palette_conditions_moved` 가 이름으로 대응한다. */
(function(){
  /* 셸 번들 조각이다(키 바탕 kbdbase.js 바로 뒤) — 단축키를 꺼도 Ctrl+K 가 산다(#2345 판단 28). 행 판정·키 글자 읽기는 키 바탕
     (window._kb0)에서, 단추의 단축키 글자(keyFor)는 켬일 때만 실리는 keys.js 의 window._keyActs 에서 누를 때 읽는다 — 끔이면 꼬리가 없다. */
  var K0=window._kb0;
  if(window._palette||!K0)return;
  var ka={rowOf:K0.rowHolding,linkOf:K0.linkOf,ch:K0.ch,
          keyFor:function(el){var t=window._keyActs;return t&&t.keyFor?t.keyFor(el):null;}};
  var ACT='button, summary, label.btn, a.btn, input[type=submit], input[type=button]';

  /* 버튼꼴 요소 모으기. 보임 판정은 keys.js 의 행 모집단과 같은 규칙에 visibility 를 더한다 — 그려진 상자가 있고(getClientRects)
     접힌 details·숨김 조상 안이 아니며(checkVisibility) visibility:hidden 도 아니다(옵션 — 닫힌 뒤에도 내용을 품은 채
     숨는 하단 시트 같은 것을 거른다. 앞 이름은 새 엔진, 뒤 이름은 옛 엔진이 읽는다). 이 크로뮴은 닫힌 details 안 요소에도
     상자를 남기므로 둘 다 본다(판정 T12-o). 예외는 포커스한 행의 닫힌 행 메뉴 몸통 하나다(inClosedMenu). */
  function visible(el){
    return el.getClientRects().length>0&&
      (!el.checkVisibility||el.checkVisibility({visibilityProperty:true,checkVisibilityCSS:true}));
  }
  function label(el){
    var c=el.cloneNode(true);
    Array.prototype.forEach.call(c.querySelectorAll('.msr,.ra-dg'),function(x){x.remove();});
    var t=(c.textContent||'').replace(/\s+/g,' ').trim();
    if(!t&&el.tagName==='INPUT')t=(el.value||'').trim();
    if(!t)t=el.getAttribute('aria-label')||el.getAttribute('title')||el.getAttribute('data-tip')||'';
    return t.replace(/\s+/g,' ').trim();
  }
  function dest(el){
    if(el.tagName==='A')return 'a:'+(el.getAttribute('href')||'');
    var f=el.form||(el.closest&&el.closest('form'));
    return f?'f:'+(f.getAttribute('action')||''):'';
  }
  function risky(el){
    if(el.matches('.stop,.danger'))return true;
    var f=el.form||el.closest('form');
    return !!(f&&/confirm\(/.test(f.getAttribute('onsubmit')||''));
  }
  /* 꼬리 「단축키 x」 — keys.js 의 keyFor(키 표 acts, #2345 판단 45)가 툴팁 끝 키와 같은 표에서 읽는다 */
  function keyOf(el){
    var k=ka.keyFor&&ka.keyFor(el);
    return k&&k.key||'';
  }
  /* 행의 테두리 — ⋯ 가 선 목록(web/rowacts.js)은 그 행 칸이다. 만든 순은 행이 링크라 ⋯ 가 형제고, 링크만 행으로 보면 ⋯ 가 「이 화면」으로 샌다 */
  function rowOf(el){var R=window.esqRowActs;return R&&R.rowOf(el)||ka.rowOf(el);}
  function inClosedMenu(el){
    var d=el.closest('details.rowmenu');
    return !!d&&!d.open&&!!el.closest('.rmenu');
  }
  function rowCtx(r){
    var a=ka.linkOf(r);
    var m=a&&/\/issues\/(\d+)/.exec(a.getAttribute('href')||'');
    if(m)return '#'+m[1];
    /* 타일은 이름 칸(.bt-name)이 있다 — 통째로 읽으면 아이콘 리거처 글자(play_circle)가 섞인다(#1078 리뷰) */
    return ((r.querySelector('.row-name, .bt-name, .mm-lb .t')||r).textContent||'').replace(/\s+/g,' ').trim().slice(0,20);
  }
  /* 창을 여는 순간 포커스가 있던 요소(back)의 행 동작이 먼저, 그다음 문서의 버튼 — 같은 이름·같은 목적지는 한 번(앞의 것).
     행은 창의 행 꼴(kind 'act', `_act` 에 요소, `_grp` 에 「이 행」·「이 화면」)이다. */
  function collect(back){
    var out=[],seen={},R=window.esqRowActs,backRow=back?rowOf(back):null;
    /* 작업 흐름의 동작 판 안이면 그 판을 부른 행이다(이슈 #20145) — 판의 줄은 저마다 항목이라 줄을 행으로 잡으면 나머지 줄이 빠진다 */
    if(back&&back.closest&&back.closest('[data-pane=detail]'))backRow=document.querySelector('[data-pane=list] .sel[data-key]')||backRow;
    function add(el,ctx,grp,name){
      var n=name||label(el);if(!n)return;
      if(ctx&&n.indexOf(ctx+' ')===0)n=n.slice(ctx.length+1);      /* 「#N 동작」 — 번호는 뒤에 붙는다 */
      var k=n+'\n'+dest(el);if(seen[k])return;seen[k]=1;
      var hint=keyOf(el);
      out.push({kind:'act',key:'p:'+location.pathname+'\n'+n,title:ctx?n+' ('+ctx+')':n,_act:el,_grp:grp,
                danger:risky(el),tail:hint?'단축키 '+hint:null});
    }
    if(backRow&&document.contains(backRow)){
      var ctx=rowCtx(backRow);
      /* 옮기기 버튼의 구획 경계 disabled 는 메뉴가 열릴 때 rowmenu.js 가 맞춘다 — 닫힌 메뉴를 모으기 전에 같은 계산을
         부른다(spec 3b: disabled 는 뺀다). */
      /* ⋯ 메뉴의 줄이 메뉴 차례 그대로 맨 앞이다(`rowacts.LINES`, 이슈 #20619) — 판의 줄은 그 뒤고, 같은 일을 하는 줄은 뺀다 */
      if(R)R.lines(backRow).forEach(function(b){add(b,ctx,'이 행',b.querySelector('.g').textContent);});
      var rm=backRow.querySelector('details.rowmenu:not(.ra)');
      if(rm&&!rm.open&&window._reorder&&window._reorder.sync)window._reorder.sync(rm);
      /* 작업 흐름 행의 동작은 행에 숨겨 싣는 폰 시트의 줄이다(flow_view._sheet) — 판은 닫힌 동안 비어 있다. 고르는 줄은 보기마다 동작 하나고,
         결정의 「답하기」는 고른 것이 있어야 하니 뺀다 */
      if(backRow.matches('[data-lp]'))Array.prototype.forEach.call(backRow.querySelectorAll('.rp-acts a, .rp-acts button, .rp-acts option'),function(el){
        if(el.disabled||el.matches('[data-dp-go], [data-wf-alt], select~button')||(R&&R.twin(backRow,el)))return;
        var g=el.querySelector('.g');      /* 줄 이름만 — 오른쪽 덧글은 뺀다 */
        add(el,ctx,'이 행',el.tagName==='OPTION'?el.closest('form').getAttribute('aria-label')+' — '+el.textContent:g?g.textContent:'');
      });
      else Array.prototype.forEach.call(backRow.querySelectorAll(ACT),function(el){
        if(el.disabled||el.matches('[data-ra-k]'))return;
        if(!visible(el)&&!inClosedMenu(el))return;
        add(el,ctx,'이 행');
      });
    }
    Array.prototype.forEach.call(document.querySelectorAll(ACT),function(el){
      if(el.disabled||!(visible(el)||el.matches('.topmark')))return;   /* 화면 마킹 토글은 감춰 두었지만(#20110) 이름으로 찾아 켠다 */
      if(el.closest('nav,.drawer,.sw-layer,.sw-sheet,[data-swpage]'))return;
      if(rowOf(el)||el.matches('[data-term]'))return;      /* 붙을 PC(이슈 #20898)는 제 이름의 줄이 따로 선다 */
      add(el,'','이 화면');
    });
    return out;
  }
  /* 창이 닫히고 기억한 자리로 포커스가 돌아간 뒤 부른다 — 확인 창과 연타 가드는 마우스로 누를 때와 똑같이 탄다(spec 3b
     실행). 닫힌 행 메뉴 몸통 안 요소면 메뉴를 먼저 연다. 접기·행 메뉴의 summary 는 열지 않는다(곧이은 click 이 기본 동작으로
     다시 닫는다) — 포커스를 준 채 눌러야 행 메뉴 스크립트가 열림에서 첫 활성 항목으로 포커스를 옮긴다(spec 3i, 판정 T12-a). */
  function run(el){
    if(el&&el._ra)el=window.esqRowActs.real(el);      /* ⋯ 메뉴의 줄 — 이제 그 행에 채운다 */
    if(!el||!document.contains(el))return;
    if(el.tagName==='OPTION'){el.parentNode.value=el.value;el.closest('form').requestSubmit();return;}
    var d=el.closest('.rmenu')&&el.closest('details.rowmenu');
    if(d&&!d.open)d.open=true;
    if(el.matches('summary'))el.focus({preventScroll:true});
    el.click();
  }
  /* visible·act 는 ; 표지(keys.js, #2345 판단 46)가 같은 판정·같은 단추 선택자로 대상을 고르게 내보낸다 — 두 벌로 적지 않는다 */
  window._palette={collect:collect,run:run,visible:visible,act:ACT};

  /* 캡처 단계에서 받는다 — 입력칸 안에서도 Ctrl+K(맥 Cmd+K). 글자 판정은 keys.js 의 ch() 를 그대로 쓴다:
     한글 자판이면 물리 키 코드로 읽고, key 가 출력 가능한 ASCII 면 그 글자다(판정 T12-k). 창이 「동작」으로 열려 있으면
     닫고, 다른 종류로 열려 있으면 「동작」으로 바꾼다. */
  document.addEventListener('keydown',function(e){
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&ka.ch(e)==='k'){
      var sw=window._sw;if(!sw)return;
      e.preventDefault();e.stopPropagation();
      if(e.repeat)return;
      if(sw.isOpen()&&sw.tab()==='act')sw.close();else sw.open('act');
    }
  },true);
})();
