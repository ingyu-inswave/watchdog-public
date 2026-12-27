/* /code 작업 트리 자동 갱신(이슈 #746) — 워크트리 브랜치의 파일 화면을 지금 디스크에 맞춘다.
   파일 지문(data-wtfp, 2초)과 트리 지문(data-wttfp, 10초)을 보고, 바뀌었으면 같은 주소를
   다시 받아(wtre=1 — 「최근」을 흔들지 않는다) 갈아 낀다. **트리 지문만 바뀌었으면**(이
   파일 자신은 그대로) 레일과 `.wtstate` 만 맞추고 `.code`/`.wtmd` 는 안 건드린다(캐럿·
   선택·스크롤이 안 흔들린다 — 판정 P37). 파일 자신이 바뀌었으면 코드 줄(`.wtcode .code`
   의 자식 중 서버가 낸 `.l` 줄만)·md 렌더(`.wtmd`)·레일 몸통까지 간다 — `.code` 요소
   자신과 그 안의 JS 오버레이(BLOB_JS 의 `.kcaret`, ANNOT_JS 의 `.kblame`)는 그대로 둔다
   (판정 P1a). 이때 순서는 **줄 갈기 → `.wtstate` 동기화 → `'wt:swapped'` 디스패치 →
   캐럿 복원 → 맨 위 줄 스크롤(마지막)** 이다(판정 P35 — 스크롤이 마지막이라야 캐럿
   복원 자신의 스크롤을 덮어써 "맨 위 줄을 되살린다"가 산다). BLOB_JS 는 찾기 목록을
   다시 걷고 w 스택을 비우며, ANNOT_JS 는 blame 띠를 다시 그리거나(깨끗해졌으면) 눌림만
   끈다(미커밋이면, 판정 P1b). 사람이 이 카드(`.wtcode` — 코드·md 렌더 둘 다) 안에서
   고르는 중이거나 diff 조각을 펼쳤거나 입력 칸에 포커스가 있는 동안은 갈지 않고
   「변경 있음」만 알린다(판정 P1d·P37). 탭이 숨으면 멈추고, 실패하면 간격을 두 배씩
   늘려 30초까지 물러선다(/live 규칙). 카드 없는 응답(지움·이름바뀜·2MB 초과·이진
   전환 — 화면 종류 자체가 바뀐 경우)은 손이 없으면 그 자리에서 다시 열어 진짜 화면을
   보인다(판정 P36 — `wtre` 없이 지금 주소 그대로, `location.hash=` 대입은 안 한다).
   그 화면엔 WT_JS 가 없어(P14) 폴링은 저절로 멎는다. 지문이 404 면(작업 트리나 가지가
   지워졌다 — 머지 뒤 정리, 이슈 #1324) 물러서며 되풀이하지 않고 `wtgone=1` 로 한 번 다시
   연다 — 서버가 커밋본(가지가 없으면 base 가지의 같은 경로)을 띠와 함께 낸다. 이미
   `wtgone=1` 로 연 화면이면 다시 열지 않고 멈춘다(되여는 고리를 막는다). */
(function(){
  var st=document.querySelector('.wtstate');
  if(!st)return;
  var FILE_MS=2000,MAX_MS=30000,TREE_EVERY=5;
  // `fpT` 를 렌더 시점 값(data-wttfp0, P38 리뷰 M8 격상)으로 씨앗한다 — null 로 두면
  // 렌더부터 첫 트리 틱(10초)까지의 트리 변경이 기준선에 조용히 흡수돼 영영 안 잡힌다.
  // `held` 는 파일과 트리를 **따로** 기억한다(heldFile/heldTree) — 하나로 합치면, 트리만
  // 바뀐 채 손을 대고 있다가(md 렌더에서 글 선택 중 다른 파일이 바뀌는 것처럼) 트리
  // 정기 점검(10초)이 아닌 틱에 손을 떼는 흔한 경우 그 되풀이가 "무슨 변화인지 몰라
  // 안전하게 전체로" 로 떨어져 P37 이 지키려던 선택을 다시 지운다.
  var fpF=st.getAttribute('data-wtfp0')||null,fpT=st.getAttribute('data-wttfp0')||null,
      fails=0,timer=0,ticks=0,away='',heldFile=false,heldTree=false,lastOk=Date.now(),stopped=false;
  function wtAgo(){
    var e=st.querySelector('.wtago');if(!e||stopped)return;
    var s=Math.round((Date.now()-lastOk)/1000);
    if(away){e.textContent=away+' 의 지금을 모른다 — '+s+'초 전';return;}
    e.textContent=(heldFile||heldTree)?'변경 있음 — 선택을 풀거나 펼친 조각을 닫으면 갱신':(s<3?'방금':s+'초 전');
  }
  /* 갈지 않고 기다릴 때(판정 P1d·P37) — 카드(`.wtcode` — 코드·md 렌더 둘 다) 안 선택,
     펼친 diff 조각, 입력 칸 포커스. 선택 검사 대상을 `.wtcode` 카드 전체로 잡는다 — md
     렌더 카드에는 `.code` 가 없어(mdrender.md_html 은 `<pre><code>` 만 낸다) `.wtcode
     .code` 로 좁히면 그 화면에서 선택이 하나도 안 지켜졌다(리뷰 I4). */
  function wtBusy(){
    if(window.wdFresh&&window.wdFresh.leaving&&window.wdFresh.leaving())return true;   // 떠나는 중에 다시 열면 그 이동이 취소된다(이슈 #20132)
    var card=document.querySelector('.wtcode'),sel=window.getSelection();
    if(card&&sel&&!sel.isCollapsed&&sel.rangeCount&&card.contains(sel.getRangeAt(0).commonAncestorContainer))return true;
    if(document.querySelector('.wtcode .diff-frag'))return true;
    var ae=document.activeElement;
    return !!(ae&&/^(INPUT|TEXTAREA|SELECT)$/.test(ae.tagName));
  }
  function wtTopLine(){
    var ls=document.querySelectorAll('.wtcode .code > .l');
    for(var i=0;i<ls.length;i++){var r=ls[i].getBoundingClientRect();if(r.bottom>0)return {id:ls[i].id,top:r.top};}
    return null;
  }
  /* 서버가 낸 `.l` 줄만 갈아 끼운다 — BLOB_JS(`.kcaret`)·ANNOT_JS(`.kblame`)가 `.code` 에
     직접 붙인 오버레이는 손대지 않는다(판정 P1a — 브리프의 `replaceChildren(...전부)` 는
     이 오버레이까지 지워 캐럿·힌트를 죽였다). `.diff-frag` 는 스왑 시점엔 없다(열려 있으면
     `wtBusy` 가 스왑 자체를 막는다). */
  function wtSwapLines(oc,nc){
    var olds=Array.prototype.slice.call(oc.querySelectorAll(':scope > .l'));
    var news=Array.prototype.slice.call(nc.querySelectorAll(':scope > .l'));
    var ref=olds.length?olds[0]:oc.firstChild;
    for(var i=0;i<news.length;i++)oc.insertBefore(news[i],ref);
    for(var j=0;j<olds.length;j++)oc.removeChild(olds[j]);
  }
  /* blame 링크는 보기 토글(`.acts .seg`)의 한 칸 — **글자로** 찾는다(라벨이 늘 "blame",
     codeview.blob_head). `data-view` 속성값으로 찾으면(속성 선택자) 이 스크립트의 소스
     글자 자체가 그 속성=값 짝을 그대로 물게 되어, 신규 파일 화면(그 칸이 없어야 하는
     화면인데도 이 `<script>` 본문 자체엔 그 글자가 실려 있다)의 "그 짝이 없다" 그물을
     거짓으로 misfire 시킨다(2026-09-24 실측, `test_untracked_new_file_opens_only_in_
     worktree_mode` — 이 주석은 일부러 그 글자를 안 잇는다). is_new 가 스왑으로 바뀔 수도
     있어(Claude 가 커밋하면 blame 칸이 새로 생긴다) 마지막 칸으로 짐작하지도 않는다. */
  function wtBlameLink(root){
    var as=root.querySelectorAll('.acts .seg a');
    for(var i=0;i<as.length;i++)if(as[i].textContent==='blame')return as[i];
    return null;
  }
  /* 커밋마다 바뀌는 머리 — 커밋 번호와 크기(`.fbase`), 부제, 담아 보내는 줄에 실리는 커밋(`#codetray`). 글이 그대로여도 커밋만으로 바뀐다(이슈 #20676) */
  function wtSyncHead(doc){
    ['.filehead .fbase','p.sub'].forEach(function(q){
      var o=document.querySelector(q),n=doc.querySelector(q);
      if(o&&n&&o.innerHTML!==n.innerHTML)o.innerHTML=n.innerHTML;
    });
    var a=document.getElementById('codetray'),b=doc.getElementById('codetray');
    if(a&&b)a.setAttribute('data-sha',b.getAttribute('data-sha')||'');
  }
  /* `.wtstate` 의 모드 글자·`data-wtunc` 와 blame 링크를 받아온 문서 것으로 맞춘다(판정
     P32) — 살아 있는 `.wtstate` 요소 자신과 그 `data-wtfp`/`data-wttfp`(같은 파일·같은
     ref 라 안 바뀐다)·`.wtago`(이 스크립트가 스스로 잰다)는 그대로 둔다. blame 링크는
     캐럿 커밋 힌트(ANNOT_JS)가 미커밋이면 죽어야 하는 재료라 href·title·data-annot
     유무까지 같이 옮긴다(오늘도 서버가 미커밋이면 data-annot 을 안 낸다, P1b). */
  function wtSyncState(doc){
    wtSyncHead(doc);
    var ns=doc.querySelector('.wtstate');
    if(ns){
      if(ns.hasAttribute('data-wtunc'))st.setAttribute('data-wtunc',ns.getAttribute('data-wtunc'));
      else st.removeAttribute('data-wtunc');
      var ago=st.querySelector('.wtago');
      var kids=Array.prototype.slice.call(ns.childNodes);
      while(st.firstChild)st.removeChild(st.firstChild);
      for(var i=0;i<kids.length;i++){
        var k=kids[i];
        if(k.nodeType===1&&k.classList&&k.classList.contains('wtago')&&ago)st.appendChild(ago);
        else st.appendChild(k);
      }
    }
    var oa=wtBlameLink(document),na=wtBlameLink(doc);
    if(oa&&na){
      oa.setAttribute('href',na.getAttribute('href')||'');
      if(na.hasAttribute('title'))oa.setAttribute('title',na.getAttribute('title'));else oa.removeAttribute('title');
      if(na.hasAttribute('data-annot'))oa.setAttribute('data-annot',na.getAttribute('data-annot'));else oa.removeAttribute('data-annot');
    }
  }
  /* 다시 열 때 쓰는 진짜 주소 — 지금 주소에서 `wtre` 만 뺀다(해시는 이미 있는 값을
     그대로 들고 간다, `.hash` 대입은 안 한다 — 판정 P36). */
  function wtReloadUrl(){var u=new URL(location.href);u.searchParams.delete('wtre');return u.toString();}
  /* full=false(트리 지문만 바뀜, 이 파일 자신은 그대로, 판정 P37) — 레일과 `.wtstate`
     만 맞추고 `.code`/`.wtmd` 는 손대지 않는다(캐럿·선택·스크롤 보존). 이때는
     `'wt:swapped'` 도 안 쏜다 — 그 파일의 줄·blame 재료가 그대로라 BLOB_JS 찾기 목록도
     ANNOT_JS annot 캐시도 낡지 않는다.
     full=true — 줄까지 갈아 끼우고 캐럿·스크롤을 되살린다(순서는 판정 P35). */
  function wtSwap(doc,full){
    var find=document.querySelector('.coderail .treefind');
    var orb=document.querySelector('.coderail .railbody'),nrb=doc.querySelector('.coderail .railbody');
    if(!full){
      var did=false;
      if(orb&&nrb&&!(find&&find.value)){orb.replaceWith(nrb);did=true;}
      if(doc.querySelector('.wtstate')){wtSyncState(doc);did=true;}
      return did;
    }
    var oc=document.querySelector('.wtcode .code'),nc=doc.querySelector('.wtcode .code');
    var om=document.querySelector('.wtmd'),nm=doc.querySelector('.wtmd');
    if(!(oc&&nc)&&!(om&&nm))return false;
    var top=wtTopLine(),cur=window._codeCaret&&window._codeCaret.cur(),curId=cur&&cur.id;
    if(oc&&nc)wtSwapLines(oc,nc);
    if(om&&nm)om.innerHTML=nm.innerHTML;
    if(orb&&nrb&&!(find&&find.value))orb.replaceWith(nrb);
    wtSyncState(doc);
    /* BLOB_JS 는 찾기 목록(`ls`/`txt`)을 다시 걷고 활성 질의가 있으면 `go()` 를 다시
       돌리며 w 스택을 비운다. ANNOT_JS 는 캐시한 annot 을 버리고 깨끗해졌으면 띠를
       다시 그리거나 미커밋이면 눌림을 끈다(판정 P1b·I1). 캐럿을 되살리기 **전에** 쏜다
       — 그 시점엔 `.fcur` 가 없어 힌트가 잠깐 숨고, 뒤이은 `set` 의 `code-line` 이벤트가
       다시 그린다(판정 P35). */
    try{document.dispatchEvent(new CustomEvent('wt:swapped'));}catch(err){}
    if(curId&&window._codeCaret){var c=document.getElementById(curId);if(c)window._codeCaret.set(c);}
    // 맨 위 줄 스크롤은 **맨 마지막**이다(판정 P35) — 캐럿 복원(`set`)이 스스로
    // `scrollIntoView` 를 할 수 있는데, 그보다 나중이라야 이 델타가 최종 자리를 정한다.
    if(top){var l=document.getElementById(top.id);if(l)window.scrollBy(0,l.getBoundingClientRect().top-top.top);}
    return true;
  }
  function wtArm(ms){clearTimeout(timer);timer=setTimeout(wtTick,ms);}
  function wtDelay(){return fails?Math.min(FILE_MS*Math.pow(2,fails),MAX_MS):FILE_MS;}
  function wtJson(u){return fetch(u,{cache:'no-store'}).then(function(r){if(r.status===404)throw new Error('gone');if(!r.ok)throw new Error(r.status);return r.json();});}
  function wtGone(){
    clearTimeout(timer);
    var u=new URL(location.href);
    if(u.searchParams.get('wtgone')){stopped=true;st.textContent='작업 트리가 지워져 자동 갱신을 멈췄다';return;}
    u.searchParams.delete('wtre');u.searchParams.set('wtgone','1');location.replace(u.toString());
  }
  function wtPage(){var u=new URL(location.href);u.hash='';u.searchParams.set('wtre','1');return u.toString();}
  function wtTick(){
    if(document.hidden){wtArm(FILE_MS);return;}
    ticks++;
    // 트리 쪽에 놓친 변화가 있으면(heldTree) 5틱을 안 기다리고 매 틱 다시 잰다 — 안
    // 그러면 되살릴 때 새 `t` 가 없어 `fpT` 를 못 갱신하고, 다음 정기 점검(10초)이 또
    // "바뀌었다" 로 잡아 레일을 한 번 더 간다.
    var tree=(ticks%TREE_EVERY===0)||heldTree;
    Promise.all([wtJson(st.getAttribute('data-wtfp')),tree?wtJson(st.getAttribute('data-wttfp')):null])
    .then(function(rs){
      away=rs[0].away||(rs[1]&&rs[1].away)||'';        // 다른 PC 가 끊겼거나 그 목록을 모른다(이슈 #20676) — 있던 것을 둔 채 물러선다
      if(away)throw new Error('away');
      var f=rs[0].fp,t=rs[1]&&rs[1].fp;
      var fileChanged=heldFile||(fpF!==null&&f!==fpF);
      var treeChanged=heldTree||(!!t&&fpT!==null&&t!==fpT);
      if(!(fileChanged||treeChanged)){fpF=f;if(t)fpT=t;lastOk=Date.now();return;}
      if(wtBusy()){heldFile=fileChanged;heldTree=treeChanged;return;}
      return fetch(wtPage(),{cache:'no-store'}).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();})
        .then(function(h){
          if(wtBusy()){heldFile=fileChanged;heldTree=treeChanged;return;}   // 받는 사이 사람이 손을 댔을 수 있다
          var doc=new DOMParser().parseFromString(h,'text/html');
          var full=fileChanged||!treeChanged;              // 판정 P37 — 트리만 바뀌었을 때만 가볍게
          if(wtSwap(doc,full)){heldFile=false;heldTree=false;fpF=f;if(t)fpT=t;lastOk=Date.now();return;}
          // full 스왑이 카드를 못 찾았다(판정 P36). 화면 종류가 바뀐 것이다 — 손이 없으면
          // 그 자리에서 다시 연다. full 이 아니면(레일만 노렸는데 못 갈았다 — 예: 찾기
          // 칸에 입력이 남아 있다) 이 파일 자체가 사라진 게 아니므로 놀랄 이유가 없다.
          if(full)location.replace(wtReloadUrl());
        });
    })
    .then(function(){fails=0;wtAgo();wtArm(wtDelay());},function(e){if(e&&e.message==='gone'){wtGone();return;}fails++;wtAgo();wtArm(wtDelay());});
  }
  document.addEventListener('visibilitychange',function(){if(!document.hidden&&!stopped)wtArm(200);});
  setInterval(wtAgo,5000);
  wtArm(FILE_MS);
})();
