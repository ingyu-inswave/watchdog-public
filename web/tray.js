/* /code 코멘트 바구니(이슈 #746) — 코드 여러 곳을 담아 메모와 함께 세션에 보낸다.
   담기: 파일 화면에서 줄을 고르고 c(KEYS_JS 가 window._codeTray.add 를 부른다) 또는 「담기」.
   선택이 없으면 커서 줄 하나를 담는다. 바구니는 이 브라우저에만 산다(localStorage codetray.v1
   — 사용자 결정 2026-09-23). 보내면 관제소가 세션 우편함에 넣고 세션 안 훅이 집는다. 여기선
   그 우편의 상태(대기 중 → 전달됨)를 3초마다 본다. 입력칸은 다시 그리지 않는다(치던 글자와
   초점을 지킨다) — 목록이 바뀔 때만 통째로 그린다. 함수 이름은 전부 tray 접두다(web/*.js 전역
   함수 이름 중복 그물 — tests/test_keys.py).

   담는 줄 글자(trayText)는 줄번호(.ln)·blame 띠(.bl)·펼치기 손잡이(.wm) 세 장식을 건너뛴다 —
   안 거르면 blame 을 켠 채 담을 때 스니펫에 날짜·작성자가 섞인다(판정 P10). 보내기는 한 번에
   하나뿐이다(판정 P42) — 보내는 동안 `sending` 이 서고, trayDraw 는 그 값을 보고 버튼을
   잠근다(다시 그리기가 c·담기·토글·storage 이벤트 어느 쪽에서 와도 같다 — 다들 trayDraw 를
   거치기 때문이다). targets·send 실패는 HTTP 상태를 그대로 보인다(판정 P16b) — 네트워크
   자체가 끊긴 경우(연결 실패)와 서버가 답은 했지만 거부한 경우(HTTP 4xx/5xx — 몸통이 JSON 이
   아니면 못 읽는다. 보내기의 413 은 #737 부터 JSON `{error}` 다)를 다른 문장으로 가른다. 이어 띄우기가 실패해도(502) 우편이
   이미 들어갔으면(mid 동봉) 성공과 같은 꼴로 접는다 — 바구니를 남기면 다음에 또 보내 우편이
   두 번 쌓인다(판정 P44). targets 의 `agents_ok:false` 는 "세션이 없다"와 다른 사실이라(판정
   P45) 목록칸과 별개로 남는 안내(.traywarn)를 둔다 — 재조회 없이는 안 지워야 해서 trayFlash
   (한 번 쓰고 마는 배너)가 아니라 trayDraw 가 매번 되살리는 자리로 둔다.

   fix round 1(리뷰 task-9-review.md) — 비행 중 조용히 사라지던 것과 다시 그릴 때 흔들리던
   것을 고쳤다. 항목마다 id 를 붙여(trayNewId) 보낸 뒤엔 **보낸 id 만** 걷는다(판정 P46) —
   비행 중에 c·담기·다른 탭으로 들어온 것은 남는다. 전체 메모도 보낼 때 값과 다르면(비행 중
   고쳤으면) 안 비운다. 비행 중엔 메모 입력칸을 readonly 로 그린다. 받는 쪽 select 는 고른
   값을 모듈 변수(chosenKey)에 쥐고 매번 그 값에 selected 를 달아 재그리기마다 첫 옵션으로
   안 돌아간다(I3) — 값은 배열 순번이 아니라 mode+sid/bg 의 안정 키(trayRowKey)다. 곳 수
   상한은 서버 상수 하나(`codeinbox.ITEMS_MAX`, 판정 P47)를 `data-max` 로 받아 담기 자체를
   막고, 「…(N줄 더)」 표지는 서버의 60줄 자르기 안에 들게 한 줄을 미리 비운다(M7). 폴링
   실패는 알약 글자에만 적고 바구니를 강제로 안 연다(M1), 받는 쪽을 못 읽은 것은 「없음」이 아닌
   실패 자리표시로 그리고 다시 열면 재시도한다(M2), 우편 상태 missing 은 그 항목만 멈추고
   더 쫓을 게 없으면 폴링 자체를 멈춘다(M3). 보내는 동안 「보내는 중…」을 보이고(판정 P49,
   페이지를 넘나드는 표식은 안 둔다), 새 세션 띄우기가 409 여도 이슈 로그는 이미 썼으므로
   P46 과 같은 꼴로 접는다(판정 P48). 폭이 좁아 바구니가 안 보이면(`#codetray{display:none}`,
   판정 P9) c 는 아무것도 안 담는다(M5, offsetParent 대신 getClientRects 로 본다). */
(function(){
  var host=document.getElementById('codetray');
  if(!host)return;
  var KEY='codetray.v1',LINES=60,CHARS=4000,MAX=parseInt(host.dataset.max,10)||20;
  var open=false,rows=null,issue=null,pollT=0,agentsOk=true,sending=false;
  var chosenKey='',targetsErr='',pollErr='';           // fix round 1 — I3·M1·M2
  function trayLoad(){try{var s=JSON.parse(localStorage.getItem(KEY)||'{}');return {items:s.items||[],note:s.note||'',sent:s.sent||[]};}catch(e){return {items:[],note:'',sent:[]};}}
  function traySave(s){try{localStorage.setItem(KEY,JSON.stringify(s));}catch(e){}}
  function trayEsc(v){return String(v).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  /* 렌더한 md 의 원문 접이 줄은 id 없이 data-n 만 든다(이슈 #20571) — 그 화면의 #L<n> 은 렌더 블록의 빈 닻이다 */
  function trayNo(el){var m=el&&el.id&&/^L(\d+)$/.exec(el.id);return m?parseInt(m[1],10):parseInt(el&&el.dataset&&el.dataset.n||'0',10);}
  function trayLineOf(n){var e=n&&(n.nodeType===1?n:n.parentElement);return e&&e.closest('.code > .l');}
  /* 바구니가 실제로 보이는가 — `#codetray` 는 position:fixed 라 `offsetParent` 가 보여도
     늘 null 이다(M5). `getClientRects` 는 `display:none` 이면 빈 배열을 준다 — 그때만 0. */
  function trayVisible(){return host.getClientRects().length>0;}
  function trayRange(){
    var sel=window.getSelection();
    if(sel&&sel.rangeCount&&!sel.isCollapsed){
      var r=sel.getRangeAt(0),a=trayNo(trayLineOf(r.startContainer)),b=trayNo(trayLineOf(r.endContainer));
      if(a&&b){
        // M9 — 줄 머리까지 끌거나 세 번 누르면 끝 경계가 다음 줄 맨 앞(offset 0)에 선다.
        // 그 줄은 고른 적이 없으므로 앞 줄로 접는다. 키보드 선택(BLOB_JS select())은 이
        // 자리에 안 온다 — 끝을 늘 그 줄의 childNodes.length 로 잡아 offset 0 이 안 난다.
        if(r.endOffset===0&&b>a)b--;
        return [Math.min(a,b),Math.max(a,b)];
      }
    }
    var c=window._codeCaret&&window._codeCaret.cur();
    if(c&&!trayNo(c)&&window._codeCaret.own)c=window._codeCaret.own(c);
    var n=trayNo(c);
    return n?[n,n]:null;
  }
  /* P10 — `.ln`(줄번호)·`.bl`(ANNOT_JS 줄 blame 띠, 켤 때 줄번호 앞에 낀다)·`.wm`(작업
     트리 펼치기 손잡이) 셋 다 장식이지 코드가 아니다. 셋 중 하나라도 빼먹으면 blame 을
     켜 둔 채 담은 스니펫에 "09-20 홍길동" 같은 글자가 실제 코드처럼 섞여 들어간다. */
  function trayText(n){
    var l=document.querySelector('.code > .l[data-n="'+n+'"]')||document.getElementById('L'+n),t='';if(!l)return '';
    Array.prototype.forEach.call(l.childNodes,function(k){
      if(!(k.nodeType===1&&(k.classList.contains('ln')||k.classList.contains('bl')||k.classList.contains('wm'))))t+=k.textContent;
    });
    return t;
  }
  function trayPath(){var m=/^\/code\/[^\/]+\/[^\/]+\/blob\/(.+)$/.exec(location.pathname);return m?decodeURIComponent(m[1]):'';}
  function trayFlashText(msg){var f=host.querySelector('.trayflash');if(f)f.textContent=msg;}
  function trayFlash(msg){if(!open){open=true;trayDraw();}trayFlashText(msg);}
  function trayNewId(){return Date.now().toString(36)+Math.random().toString(36).slice(2,8);}
  function trayAdd(){
    if(!trayVisible())return;                    // M5 — 안 보이는 바구니엔 안 담는다
    var p=trayPath(),rg=trayRange();
    if(!p||!rg){trayFlash('담을 줄이 없다 — 파일 화면에서 줄을 고르라');return;}
    var s=trayLoad();
    if(s.items.length>=MAX){trayFlash('바구니가 다 찼다 — 최대 '+MAX+'곳, 먼저 보내거나 빼라');return;}   // P47
    // M7 — 잘릴 만큼 길면(더보기 표지가 붙으면) 60줄에서 한 줄을 표지 자리로 비운다.
    // 서버(codesend.clean)는 `splitlines()[:60]` 이라 표지가 61번째 줄이면 통째로 버린다.
    var cap=(rg[1]-rg[0]+1)>LINES?LINES-1:LINES;
    var ls=[];for(var i=rg[0];i<=rg[1]&&ls.length<cap;i++)ls.push(trayText(i));
    var snip=ls.join('\n').slice(0,CHARS),more=rg[1]-rg[0]+1-ls.length;
    if(more>0)snip+='\n…('+more+'줄 더)';
    s.items.push({id:trayNewId(),repo:host.dataset.repo,ref:host.dataset.ref,sha:host.dataset.sha,wt:!!document.querySelector('.wtstate'),
      path:p,start:rg[0],end:rg[1],snippet:snip,note:'',seen:new Date().toTimeString().slice(0,8)});
    traySave(s);open=true;trayDraw();
    trayFlash('담았다 — '+p+':'+rg[0]+(rg[1]>rg[0]?'-'+rg[1]:''));
  }
  function trayHref(it){return '/code/'+encodeURIComponent(it.repo)+'/'+encodeURIComponent(it.ref)+'/blob/'+it.path.split('/').map(encodeURIComponent).join('/')+'#L'+it.start;}
  /* 받는 쪽의 안정 키(I3) — `rows` 배열 순번이 아니다: targets 를 다시 물으면 같은 세션이
     다른 순번으로 올 수 있어, 순번 값은 재그리기 사이에 뜻이 안 이어진다. sid·bg 쌍은
     그 세션 자체를 가리키는 값이라 재조회에도 같다. */
  function trayRowKey(r){return 'r:'+r.mode+':'+(r.sid||'')+':'+(r.bg||'');}
  function trayRowByKey(key){for(var i=0;i<rows.length;i++)if(trayRowKey(rows[i])===key)return rows[i];return null;}
  function trayOptions(){
    if(rows===null)return '<option value="">받는 쪽 찾는 중…</option>';
    if(targetsErr)return '<option value="">받는 쪽을 못 읽었다 — '+trayEsc(targetsErr)+'</option>';   // M2
    var keys={};
    var o=rows.map(function(r){
      var k=trayRowKey(r);keys[k]=1;
      return '<option value="'+trayEsc(k)+'"'+(k===chosenKey?' selected':'')+'>'+trayEsc(r.name)+' — '+trayEsc(r.why)+'</option>';
    });
    if(issue){
      keys.launch=1;keys.log=1;
      o.push('<option value="launch"'+('launch'===chosenKey?' selected':'')+'>#'+trayEsc(issue)+' 이슈로 새 세션 띄우기</option>');   // M6
      o.push('<option value="log"'+('log'===chosenKey?' selected':'')+'>#'+trayEsc(issue)+' 이슈 로그에만</option>');
    }
    if(!o.length)return '<option value="">받을 세션이 없다</option>';
    // I3 — 고른 곳이 재조회 뒤 목록에서 사라졌으면(세션 종료 등) 첫 옵션으로 조용히
    // 안 넘어간다 — 사람이 보이게 다시 고르게 한다.
    if(chosenKey&&!keys[chosenKey])o.unshift('<option value="" selected>고른 곳이 사라졌다 — 다시 고르라</option>');
    return o.join('');
  }
  function traySentHtml(s){return s.sent.slice(-5).reverse().map(function(x){return '<div>'+trayEsc(x.name)+' · '+trayEsc(x.label||x.state)+'</div>';}).join('');}
  function trayLabel(s){
    var pend=s.sent.filter(function(x){return x.state==='pending';}).length;
    // M1 — 폴링 실패는 알약 글자에 한 줄 붙을 뿐, 바구니를 억지로 안 연다.
    return '코멘트 '+s.items.length+(pend?' · 대기 '+pend:'')+(pollErr?' · 상태 확인 안 됨('+pollErr+')':'');
  }
  /* P45 — `.traywarn` 은 열린 몸통 안에 늘 존재(초기 hidden)하는 자리다. trayTargets
     가 값을 알 때마다(성공·재계산) 채우고 지운다 — trayDraw 가 통째로 다시 그릴 때도
     (c·담기·토글·storage) 이 함수가 같은 값을 다시 발라 사라지지 않는다. */
  function trayWarnSync(){
    var w=host.querySelector('.traywarn');
    if(!w)return;
    if(agentsOk){w.hidden=true;w.textContent='';}
    else{w.hidden=false;w.textContent='세션 목록을 다 못 물어봤다 — 비어 보이거나 짧아도 「없음」이 아니다';}
  }
  function trayDraw(){
    /* 토글에 포커스가 있었으면 다시 그린 새 토글로 되돌린다(#780 3j) — innerHTML 이 옛 토글을 통째로 갈아 치운다 */
    var had=document.activeElement&&host.contains(document.activeElement)
      &&document.activeElement.classList.contains('traytoggle');
    var s=trayLoad(),h='<button type="button" class="traytoggle" aria-expanded="'+open+'">'+trayLabel(s)+'</button>';
    if(open){
      // fix round 1(P46) — 비행 중엔 메모 입력칸을 readonly 로 그려 지금 치는 값이
      // 고정되게 한다(값 자체는 그대로 보인다 — 잠그는 것은 편집이지 표시가 아니다).
      var ro=sending?' readonly':'';
      h+='<div class="traybody"><div class="trayhead"><b>코멘트 바구니</b> <button type="button" data-tray="add" title="고른 줄 담기 (c)">담기</button></div>';
      h+=s.items.map(function(it,i){return '<div class="trayitem"><a href="'+trayEsc(trayHref(it))+'">'+trayEsc(it.path)+':'+it.start+(it.end>it.start?'-'+it.end:'')+'</a> <span class="meta">'+(it.wt?'작업 트리 '+trayEsc(it.seen):'커밋 '+trayEsc((it.sha||'').slice(0,7)))+'</span> <button type="button" data-tray="rm" data-i="'+i+'" aria-label="빼기">×</button><input class="traynote" data-i="'+i+'" placeholder="이 곳 메모"'+ro+' value="'+trayEsc(it.note)+'"></div>';}).join('')||'<p class="meta">비었다 — 줄을 고르고 c</p>';
      h+='<textarea class="trayall" placeholder="전체 메모(지시)"'+ro+'>'+trayEsc(s.note)+'</textarea>';
      h+='<p class="meta traywarn" hidden></p>';
      // P42 — `sending` 이 서 있으면 항목이 있어도 잠근다. 재그리기가 어느 트리거에서
      // 오든(c·담기·토글·storage) 이 식만 보므로 보내는 동안은 절대 안 풀린다.
      h+='<div class="trayfoot"><select class="traytgt" aria-label="받는 쪽">'+trayOptions()+'</select> <button type="button" data-tray="send"'+(s.items.length&&!sending?'':' disabled')+'>보내기</button></div>';
      h+='<div class="traysent">'+traySentHtml(s)+'</div><p class="trayflash meta" aria-live="polite"></p></div>';
    }
    host.innerHTML=h;
    if(had){var nt=host.querySelector('.traytoggle');if(nt)nt.focus({preventScroll:true});}
    if(open){trayWarnSync();if(rows===null)trayTargets();}
  }
  function traySentDraw(){var s=trayLoad(),b=host.querySelector('.traytoggle'),d=host.querySelector('.traysent');if(b)b.textContent=trayLabel(s);if(d)d.innerHTML=traySentHtml(s);}
  function trayTargets(){
    fetch(host.dataset.targets,{cache:'no-store'}).then(function(r){
      // P16b — 비2xx·비JSON(예: 500·모르는 경로 404 는 HTML 화면)을 한 갈래로 묶어 HTTP 상태를 그대로
      // 보인다. r.json() 이 거부해도(HTML 본문) 여기서 잡아 null 로 접으므로 아래
      // catch(진짜 네트워크 단절)와 문장이 갈린다.
      return r.json().catch(function(){return null;}).then(function(j){
        if(!r.ok||!j){rows=[];targetsErr='HTTP '+r.status;return;}         // M2
        rows=j.rows||[];issue=j.issue||null;agentsOk=j.agents_ok!==false;targetsErr='';   // P45
      });
    })
    .catch(function(){rows=[];targetsErr='연결 실패';})
    .then(function(){
      var sel=host.querySelector('.traytgt');if(sel)sel.innerHTML=trayOptions();
      trayWarnSync();
      if(targetsErr)trayFlash('받는 쪽을 못 읽었다 — '+targetsErr);
    });
  }
  /* 보낸 뒤 끝맺음 한 곳(fix round 1, P46) — 성공·P44(이어 띄우기 502+mid)·P48(새 세션
     409, 로그는 이미 씀) 셋이 모두 이 함수로 접는다. `sentIds`(보낼 때 담겨 있던 항목의
     id 집합)·`sentNote`(그때의 전체 메모)를 받아, **지금** 저장소를 다시 읽어 그 id 만
     걷고, 전체 메모는 그 사이 안 바뀌었을 때만 비운다 — 비행 중 c·담기·다른 탭으로 들어온
     것, 비행 중 고친 메모는 살아남는다. */
  function trayFinishSent(entry, sentIds, sentNote){
    var s=trayLoad();
    s.items=s.items.filter(function(it){return sentIds.indexOf(it.id)<0;});
    if(s.note===sentNote)s.note='';
    s.sent.push(entry);
    s.sent=s.sent.slice(-10);
    traySave(s);
    trayDraw();trayPoll();
  }
  function traySend(){
    if(sending)return;                                          // P42 — 보내는 동안 재진입 무시
    var s=trayLoad(),sel=host.querySelector('.traytgt'),v=sel&&sel.value,tgt,name;
    if(!s.items.length||!v){trayFlash('담은 것과 받는 쪽이 있어야 한다');return;}
    if(v==='launch'||v==='log'){tgt={mode:v,issue:issue};name='#'+issue+(v==='launch'?' 새 세션':' 로그');}
    else{
      var row=trayRowByKey(v);
      if(!row){trayFlash('고른 곳이 사라졌다 — 다시 고르라');return;}   // I3
      tgt={mode:row.mode,sid:row.sid,bg:row.bg,issue:issue};name=row.name;
    }
    chosenKey=v;                                                 // I3 — 실패해도 되그릴 때 같은 곳을 유지
    var sentIds=s.items.map(function(it){return it.id;}),sentNote=s.note;   // P46
    sending=true;trayDraw();trayFlashText('보내는 중…');           // P42 · P49(비행 표식은 저장소에 안 둔다)
    var body='token='+encodeURIComponent(host.dataset.token||'')+'&payload='+encodeURIComponent(JSON.stringify({items:s.items,note:s.note,target:tgt}));
    fetch(host.dataset.send,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:body})
    .then(function(r){return r.json().catch(function(){return null;}).then(function(j){return [r,j];});})
    .then(function(x){
      var r=x[0],j=x[1];sending=false;
      if(r.ok&&j){
        trayFinishSent({sid:j.sid||'',mid:j.mid||'',name:name,state:j.mid?'pending':'done',at:Date.now(),label:j.mid?'대기 중':(j.note||'보냄')}, sentIds, sentNote);
        return;
      }
      if(j&&j.mid){
        // P44 — 이어 띄우기가 실패해도(502) 우편은 이미 들어갔다(mid 동봉). 바구니를
        // 남기면 다음에 또 보내 같은 우편이 두 번 쌓인다 — 성공과 같은 꼴로 접는다.
        trayFinishSent({sid:j.sid||'',mid:j.mid,name:name,state:'pending',at:Date.now(),label:j.note||('HTTP '+r.status)}, sentIds, sentNote);
        trayFlash(j.note||('HTTP '+r.status));
        return;
      }
      if(j&&j.mode==='launch'&&!r.ok){
        // P48 — 새 세션 띄우기가 409 여도 이슈 로그는 이미 썼다(codesend._log_issue 가
        // launch() 호출보다 앞선다) — 바구니를 남기면 다시 보내 같은 코멘트가 로그에
        // 두 번 남는다. mid 는 없어(세션이 없다) sid/mid 없는 'done' 항목으로 접는다.
        trayFinishSent({sid:'',mid:'',name:name,state:'done',at:Date.now(),label:j.note||('HTTP '+r.status)}, sentIds, sentNote);
        trayFlash(j.note||('HTTP '+r.status));
        return;
      }
      trayDraw();
      if(j&&j.error&&(j.unsure||j.mode==='resume')){trayFlash(j.error);return;}   // 들어갔을 수 있다. 바구니는 두고 다시 보낼지는 사람이 정한다(이슈 #20643)
      trayFlash('못 보냈다 — HTTP '+r.status+(j&&(j.error||j.note)?' — '+(j.error||j.note):''));   // P16b
    })
    .catch(function(){sending=false;trayDraw();trayFlash('못 보냈다 — 연결 실패(바구니는 그대로)');});
  }
  function trayPoll(){
    clearTimeout(pollT);
    var q=trayLoad().sent.filter(function(x){return x.state==='pending'&&x.sid&&x.mid;});
    if(!q.length){if(pollErr){pollErr='';traySentDraw();}return;}   // M3 — 더 쫓을 게 없으면 멈춘다
    fetch(host.dataset.status+'?'+q.map(function(x){return 'm='+encodeURIComponent(x.sid+':'+x.mid);}).join('&'),{cache:'no-store'})
    .then(function(r){
      if(!r.ok){var e=new Error();e.httpStatus=r.status;throw e;}
      return r.json();
    })
    .then(function(j){
      pollErr='';
      var s=trayLoad();
      s.sent.forEach(function(x){
        var v=j[x.sid+':'+x.mid];if(!v)return;
        if(v.state==='delivered'){x.state='delivered';x.label='전달됨 '+String(v.at||'').slice(11,19);}
        else if(v.state==='missing'){x.state='missing';x.label='우편을 못 찾는다';}                     // M3
        else if(v.state==='pending'){var m=Math.floor((Date.now()-x.at)/60000);x.label=m?'대기 중 '+m+'분':'대기 중';}
      });
      traySave(s);traySentDraw();
    })
    // M1 — 열지 않는다(trayFlash 대신 trayLabel 이 보는 pollErr 만 바꾸고 알약을 다시 쓴다).
    // M8 — 문구는 고정 둘뿐이다: HTTP 상태(우리가 붙인 e.httpStatus) 아니면 「연결 실패」,
    // 브라우저가 주는 날것의 e.message(「Failed to fetch」 등)는 절대 안 보인다.
    .catch(function(e){pollErr=(e&&e.httpStatus)?('HTTP '+e.httpStatus):'연결 실패';traySentDraw();})
    .then(function(){
      if(trayLoad().sent.some(function(x){return x.state==='pending'&&x.sid&&x.mid;}))pollT=setTimeout(trayPoll,3000);   // M3
    });
  }
  host.addEventListener('click',function(e){
    var b=e.target.closest('button');if(!b)return;
    if(b.classList.contains('traytoggle')){
      open=!open;
      if(open&&targetsErr){rows=null;targetsErr='';}    // M2 — 다시 열면 재시도
      trayDraw();
      return;
    }
    var a=b.dataset.tray;
    if(a==='add')trayAdd();
    else if(a==='rm'){var s=trayLoad();s.items.splice(parseInt(b.dataset.i,10),1);traySave(s);trayDraw();}
    else if(a==='send')traySend();
  });
  host.addEventListener('change',function(e){if(e.target.classList.contains('traytgt'))chosenKey=e.target.value;});   // I3
  host.addEventListener('input',function(e){
    var s=trayLoad(),t=e.target;
    if(t.classList.contains('traynote')){var it=s.items[parseInt(t.dataset.i,10)];if(it){it.note=t.value;traySave(s);}}
    else if(t.classList.contains('trayall')){s.note=t.value;traySave(s);}
  });
  window.addEventListener('storage',function(e){if(e.key===KEY&&!host.contains(document.activeElement))trayDraw();});
  /* Esc 로 닫는다(#780 3j) — 열려 있을 때만, 닫으면 포커스는 토글로. 우선순위는 3j 그대로: 앞선 처리기가
     이벤트를 소비했으면(defaultPrevented) 건너뛰고, 닫았으면 우리도 소비해 뒤의 처리기(FAB 다이얼·서랍)가
     같은 Esc 를 또 먹지 않게 한다. */
  function trayClose(){
    if(!open)return false;
    open=false;trayDraw();
    var t=host.querySelector('.traytoggle');if(t)t.focus({preventScroll:true});
    return true;
  }
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.defaultPrevented||!open||e.ctrlKey||e.metaKey||e.altKey)return;
    var a=document.activeElement;
    if(a&&a.closest&&a.closest(WRITE))return;          /* 글쓰기 칸(.traynote·.trayall) — 단축키가 켜져 있으면 keys.js 가 포커스를 푼다 */
    e.preventDefault();trayClose();
  });
  window._codeTray={add:trayAdd,close:trayClose};
  trayDraw();trayPoll();
})();
