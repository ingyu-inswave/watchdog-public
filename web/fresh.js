/* 화면 신선도(이슈 #20004 설계 2.2) — 셸 번들 끝 조각이라 ui.page() 를 쓰는 모든 화면에 실린다.
   하는 일은 여섯이다.
     1. 뒤로가기 복귀 — pageshow 의 persisted 면 다시 받는다(body 속성 유무와 상관없이). 떠나기 전 손가락 시각은 지우고
        5초 묶음은 이 한 번 건너뛴다(F.check 의 nogap). 뒤로가기 캐시를 놓쳐 HTTP 캐시 저장본으로 실린 뒤로가기
        (F.pure.cachedBack)도 첫 실림에서 같게 다시 받는다(이슈 #20060 판 2). 친 글·시트 같은 바쁨은 지금처럼 줄로 미룬다.
     2. 탭 복귀 — 보이게 되면 GET /fresh?since= 를 한 번 묻고, 이 화면이 보는 변경이 그새 있었으면 다시 받는다.
     3. 서버가 미는 변경 — 보이고 포커스가 있는 위층 창(패널 iframe 은 아니다)만 &wait=1 긴 대기를 잇는다. 가려지거나 포커스를
        잃으면 끊고, 포커스를 받으면 한 번 묻고 다시 잇는다(데스크톱 창마다 연결을 쥐지 않게).
     4. 화면이 보는 변경 — <body data-fresh="issues decisions issue:12"> 낱말(셸이 data-fresh-seq·data-fresh-boot 와 함께 싣는다).
     5. 재는 줄 — 위층 창이 화면이 선 뒤·되살아날 때 GET /fresh?move= 한 줄(이슈 #20060).
     6. 스스로 새로 고치는 화면(`ui.page(refresh=)`, <meta name=wd-refresh> 의 초)의 타이머 — 화면 보내기 창이 서 있으면 건너뛰고, 다른 이동이 시작되면 거둔다(이슈 #20110). 폰 단계 껍데기의 숨은 칸은 드러날 때까지 기다린다(이슈 #20200).
   다시 받기는 화면이 건 window.wdFresh.refresh(why, forced) 를 부르고, 없으면 뿌리([data-fresh-root])가 있으면 그 뿌리만
   갈아 끼우고(F.regrow, 이슈 #20200), 그것도 없으면 location.reload() 다. 바쁜 화면(친 글·포커스·
   열린 시트·보내는 중·다른 화면으로 떠나는 중·숫자 키 답 유예·2초 안 손가락/스크롤)은 미루고 머리 아래에 「새 변경 있음」 줄을 세운다. 한가해지면
   (3초 잇달아) 스스로 다시 받는다. 다시 받기는 5초에 한 번까지로 묶는다(밀려온 변경 여럿은 한 번).
   브라우저 전역(history·fetch·AbortController)은 처리기 안에서만 만진다 — tests/test_fresh_js.py 가 그 전역 없이 싣는다.
   DOM 없는 판정은 F.pure 에 모았다(같은 시험이 node 로 잰다).
   쓰기 뒤 기록(설계 2.5) — a[data-sheet] 는 location.replace 로 해시만 바꾸고, form[data-stay] 는 fetch 로 보내 착지 주소로
   location.replace 한다(리다이렉트 없는 200 은 원래 제출로 다시, 4xx·5xx·끊김은 「못 보냈다」 알림).
   입력 표지(설계 2.6) — F.mark(행, 'sending'|'saved'|null) 가 행 머리 앞에 「답함 · 보내는 중」/「저장됨 HH:MM」을 두고,
   F.pendPut/F.pendDone 이 localStorage wd.pendans 칸을 고쳐 같은 브라우저의 다른 화면·탭이 결정 행([data-ask-iid])에
   「답함 · 보내는 중」 알약을 붙인다(storage 이벤트, 60초 지나면 스스로 버린다). 답 data-stay 폼은 여기서 그 둘을 건다.
   내 쓰기(이슈 #20299) — 화면이 쓰기를 보내기 전에 F.mine() 으로 표를 받고, 그 쓰기가 바꾼 자리를 다시 그린 쪽(전체 쪽 문서나 번호를 실은 조각 뿌리)을 받으면
   F.adopt(표, 문서) 로 돌려준다. 표가 살아 있는 동안 밀려온 변경은 띠도 다시 받기도 미뤄 두고, 돌려받을 때 그 쪽의 변경 번호
   (body data-fresh-seq)까지 기준 번호를 당긴다 — 미룬 변경이 그 번호 안이면 내 쓰기가 부른 것이라 버리고, 그 뒤 번호거나 표를 받기 전부터
   못 받은 변경이 있었으면 지금처럼 띠·다시 받기로 간다. 옛 번호로 나간 묻기의 답이 당긴 뒤에 오면 당긴 번호로 다시 묻는다.
   F.mine(이슈 번호들)로 표에 내 쓰기의 이슈를 적으면, 표가 사는 동안 그 밖 이슈의 변경이 섞여 밀려왔을 때 번호 안이어도 띠로 간다 — 감시기는
   한 회차의 커밋을 번호 하나로 묶어 남이 같은 순간에 쓴 것을 번호로는 못 가른다(이슈 #20326 독립 확인). */
(function(){
  var F=window.wdFresh=window.wdFresh||{};   /* 화면 스크립트가 먼저 refresh 를 걸었어도 지우지 않는다 */
  var GAP_MS=5000,TOUCH_MS=2000,IDLE_MS=3000,RETRY_MS=5000,TICK_MS=1000,LEAVE_MS=60000;
  var NOTE='wd.freshnote',AT='wd.fresh.at',AUTO='wd.move.auto',PEND='wd.pendans',PEND_MS=60000;

  /* ── 순수 판정 ── */
  function words(s){
    var out=[],a=String(s||'').split(/\s+/);
    for(var i=0;i<a.length;i++)if(a[i])out.push(a[i]);
    return out;
  }
  /* 이 화면(낱말 ws)이 변경 ev={kinds,iids} 를 보는가. kinds 에 '*' 가 있으면 기동이 바뀌었거나 고리를 놓친 것이라
     낱말이 하나라도 있는 화면은 다 본다. 낱말 없는 화면은 미는 변경을 안 본다. */
  function wants(ws,ev){
    if(!ws||!ws.length||!ev)return false;
    var kinds=ev.kinds||[],iids=ev.iids||[],i,j;
    if(kinds.indexOf('*')>=0)return true;
    for(i=0;i<ws.length;i++){
      var w=ws[i];
      if(kinds.indexOf(w)>=0)return true;
      if(w.indexOf('issue:')===0){
        var n=w.slice(6);
        for(j=0;j<iids.length;j++)if(String(iids[j])===n)return true;
      }
    }
    return false;
  }
  var NOVAL={hidden:1,submit:1,button:1,file:1,reset:1,image:1};
  /* 서버가 selected 를 안 단 홑 고르기 칸에서 브라우저가 대신 고르는 보기 — 첫 고를 수 있는 것, 대신 고르지 않는 칸은 -1(이슈 #20045) */
  function autoPick(el,op){
    if(el.multiple||el.size>1)return -1;
    var first=-1;
    for(var i=0;i<op.length;i++){
      if(op[i].defaultSelected)return -1;
      var g=op[i].parentNode;
      if(first<0&&!op[i].disabled&&!(g&&g.tagName==='OPTGROUP'&&g.disabled))first=i;
    }
    return first;
  }
  /* 입력란에 친 것이 있는가 — 기본값(서버가 그린 값)과 다르면 친 것이다 */
  function dirty(el){
    if(!el)return false;
    var tag=String(el.tagName||'').toUpperCase();
    if(tag==='SELECT'){
      var op=el.options||[],base=autoPick(el,op);
      for(var i=0;i<op.length;i++)if(!!op[i].selected!==(!!op[i].defaultSelected||i===base))return true;
      return false;
    }
    var type=String(el.type||'').toLowerCase();
    if(tag==='INPUT'&&NOVAL[type])return false;
    if(type==='checkbox'||type==='radio')return !!el.checked!==!!el.defaultChecked;
    return String(el.value==null?'':el.value)!==String(el.defaultValue==null?'':el.defaultValue);
  }
  /* 바쁜 까닭 하나(차례대로 첫 것), 한가하면 빈 글 */
  function busyWhy(s){
    if(!s)return '';
    if(s.dirty)return 'dirty';
    if(s.focus)return 'focus';
    if(s.sheet)return 'sheet';
    if(s.pending>0)return 'pending';
    if(s.leaving)return 'leaving';
    if(s.grace)return 'grace';
    if(s.touchAgo!=null&&s.touchAgo<TOUCH_MS)return 'touch';
    return '';
  }
  /* 마지막 다시 받기(last) 뒤 5초가 안 됐으면 남은 만큼 기다린다 */
  function delay(last,now){return last==null?0:Math.max(0,GAP_MS-(now-last));}
  /* 다시 받기 한 번 청의 갈래 — 줄을 누른 것(forced)은 바쁨·묶음을 둘 다 건너뛴다 */
  function step(why,last,now,forced){
    if(forced)return {act:'refresh',delay:0};
    if(why)return {act:'bar',delay:0};
    return {act:'refresh',delay:delay(last,now)};
  }
  /* 긴 대기는 보이고 포커스가 있는 위층 창이고 낱말이 있을 때만 — 연결은 브라우저에서 화면 하나가 쥔다(HTTP/1.0 호스트당
     6연결 상한). 데스크톱은 가려진 창도 visible 이라 포커스로 가른다. 포커스 없는 창은 포커스를 받을 때 한 번 묻는다 */
  function shouldWait(top,visible,focus,ws){return !!(top&&visible&&focus&&ws&&ws.length);}
  /* 포커스가 있으면 바쁜 입력인가 — 글을 치는 칸만. 누르면 끝나는 칸(라디오·체크·슬라이더·색·고르기)은 친 값이 있으면
     dirty 가 잡으니 포커스만으로는 바쁘지 않다(누른 뒤 포커스가 남아 늘 바쁨으로 굳는다) */
  var NOFOCUS={radio:1,checkbox:1,range:1,color:1};
  function focusBusy(tag,type,editable){
    tag=String(tag||'').toUpperCase();type=String(type||'').toLowerCase();
    if(tag==='TEXTAREA')return true;
    if(tag==='SELECT')return false;
    if(tag==='INPUT')return !NOVAL[type]&&!NOFOCUS[type];
    return !!editable;
  }
  /* :target 이 열린 시트인가 — 시트로 정한 것([data-sheet-target])이 덮개(position:fixed)로 떠 있을 때만. 상세로 가는
     #idec·#req 같은 절 앵커나 데스크톱의 #iset(옆 칸)은 시트가 아니다 */
  function sheetTarget(marked,position){return !!marked&&position==='fixed';}
  /* data-stay 폼의 fetch 답(설계 2.5) — 성공은 POST 주소와 다른 곳으로 리다이렉트됐을 때뿐이다. 리다이렉트 없는 200 은
     서버가 그린 실패·게이트 경고 화면이라 원래 제출로 다시 보여 준다('native'). 4xx·5xx·답 없음은 'fail'. */
  function stayResult(resp,postUrl){
    if(!resp||!resp.ok)return 'fail';
    if(resp.redirected&&resp.url&&resp.url!==postUrl)return 'go';
    return 'native';
  }

  /* ── 입력 표지(설계 2.6) ── */
  function pad2(n){return (n<10?'0':'')+n;}
  function hhmm(d){d=d||new Date();return pad2(d.getHours())+':'+pad2(d.getMinutes());}
  /* 머리 앞 표지 글 — 누른 즉시 「답함 · 보내는 중」, 서버가 받으면 「저장됨 HH:MM」(받은 시각), 그 밖은 빈 글 */
  function markText(state,at){
    if(state==='sending')return '답함 · 보내는 중';
    if(state==='saved')return '저장됨 '+hhmm(at);
    return '';
  }
  function toId(x){var n=parseInt(x,10);return n>0&&String(n)===String(x)?n:null;}
  /* 보내는 중 칸(localStorage wd.pendans) — [{iid, did, t}]. 깨진 글·모양이 틀린 항목·60초 지난 항목은 읽을 때 버린다 */
  function pendLoad(raw,now){
    var a;
    try{a=JSON.parse(raw||'[]');}catch(e){return [];}
    if(!a||typeof a.length!=='number')return [];
    var out=[];
    for(var i=0;i<a.length;i++){
      var x=a[i],iid=x&&toId(x.iid),did=x&&toId(x.did);
      if(!iid||!did||typeof x.t!=='number'||!(now-x.t<PEND_MS))continue;
      out.push({iid:iid,did:did,t:x.t});
    }
    return out;
  }
  function pendDrop(list,did){
    var out=[];
    for(var i=0;i<list.length;i++)if(String(list[i].did)!==String(did))out.push(list[i]);
    return out;
  }
  /* 같은 결정은 한 줄 — 다시 누르면 시각만 새로 */
  function pendPut(list,iid,did,now){
    var out=pendDrop(list,did),i=toId(iid),d=toId(did);
    if(i&&d)out.push({iid:i,did:d,t:now});
    return out;
  }

  /* 재는 줄(이슈 #20060 설계 2.1) — 화면 낱말·이동 방식·한 줄 글. 서버 changes.move_mark 가 같은 목록으로 다시 거른다 */
  var MOVE_PAGES=[['now',/^\/$/],['issues',/^\/issues$/],['issue',/^\/issues\/\d+$/],['talk',/^\/issues\/\d+\/talk$/],
                  ['merge',/^\/merge$/],['decisions',/^\/decisions$/],['code',/^\/code$/]];
  function movePage(path,base){
    var p=String(path||'/');
    if(base&&(p===base||p.indexOf(base+'/')===0))p=p.slice(base.length)||'/';
    for(var i=0;i<MOVE_PAGES.length;i++)if(MOVE_PAGES[i][1].test(p))return MOVE_PAGES[i][0];
    return 'other';
  }
  /* auto — 이 스크립트가 건 다시 받기(되살아난 뒤·탭 복귀·밀려온 변경)로 다시 실린 것. 사람이 누른 다시 받기와 가른다 */
  function moveHow(type,persisted,auto){
    if(persisted||type==='back_forward')return 'back';
    if(type==='reload')return auto?'auto':'reload';
    return 'open';
  }
  function moveMs(v){
    if(typeof v!=='number'||!isFinite(v))return '-';
    var n=Math.round(v);
    return n>=0&&n<=600000?String(n):'-';
  }
  /* 꼬리 live(이슈 #20200 판 3 — 폰 단계 껍데기가 살아 있는 칸 수를 싣는다) — 0..99 정수가 아니면 꼬리를 안 단다 */
  function moveLive(v){
    if(typeof v!=='number'||!isFinite(v))return '';
    var n=Math.round(v);
    return n>=0&&n<=99?',live:'+n:'';
  }
  function moveMark(page,how,bf,paint,ttfb,live){
    return 'page:'+page+',how:'+how+',bf:'+(bf?1:0)+',paint:'+moveMs(paint)+',ttfb:'+moveMs(ttfb)+moveLive(live);
  }
  /* 뒤로가기 캐시를 놓친 뒤로가기(이슈 #20060 판 2) — 그때 Chrome 은 HTTP 캐시 저장본을 서버에 묻지 않고 쓴다(no-cache 여도).
     본문이 캐시에서 왔으면 옛 화면일 수 있다. transferSize 가 없는 옛 브라우저는 모른다(false) */
  /* 내 쓰기(이슈 #20299) — 표를 받을 때 못 받은 변경 번호 had, 지금 못 받은 변경 번호 need, 다시 그린 쪽의 번호 s.
     미룬 변경이 모두 내 쓰기가 다시 그린 쪽 안에 들었나 */
  function ownCovers(had,need,s){return !had&&need>0&&need<=s;}
  /* 표가 사는 동안 밀려온 변경의 이슈 번호(got)에 내 쓰기의 이슈(mine) 밖 번호가 섞였나 — 남이 같은 회차에 바꿨다(이슈 #20326). 감시기는 한 회차에
     본 커밋을 번호 하나로 묶으니 번호만으로는 못 가른다. 표가 이슈를 안 적었으면(mine 없음) 가르지 않는다 */
  function alien(got,mine){
    if(!mine||!got)return false;
    for(var i=0;i<got.length;i++)if(mine.indexOf(+got[i])<0)return true;
    return false;
  }
  /* 묻기 답(번호 got)이 왔을 때 — 보낸 번호 sent 와 지금 번호 cur 가 다르면(그새 F.adopt 가 당겼다) 그 답은 옛 번호 뒤의 합이다.
     '' 그대로 받는다 · 'skip' 당긴 번호까지 이미 받았다 · 'again' 그 뒤 변경도 있다, 당긴 번호로 다시 묻는다 */
  function staleAnswer(sent,cur,got){
    if(got==null||sent===cur)return '';
    return got<=cur?'skip':'again';
  }
  function cachedBack(nav){
    if(!nav||nav.type!=='back_forward')return false;
    return nav.deliveryType==='cache'||(typeof nav.transferSize==='number'&&nav.transferSize===0);
  }

  F.pure={words:words,wants:wants,dirty:dirty,busyWhy:busyWhy,delay:delay,step:step,shouldWait:shouldWait,
          focusBusy:focusBusy,sheetTarget:sheetTarget,
          stayResult:stayResult,alien:alien,markText:markText,pendLoad:pendLoad,pendPut:pendPut,pendDrop:pendDrop,hhmm:hhmm,
          movePage:movePage,moveHow:moveHow,moveMark:moveMark,cachedBack:cachedBack,ownCovers:ownCovers,staleAnswer:staleAnswer,
          GAP_MS:GAP_MS,TOUCH_MS:TOUCH_MS,IDLE_MS:IDLE_MS,PEND_MS:PEND_MS};
  F.FAIL='못 보냈다 — 다시 눌러 주세요';

  if(window._wdFresh)return;
  window._wdFresh=true;

  /* ── 알림 ── */
  F.toast=function(text){
    if(!text)return;
    if(window.nxToast){window.nxToast(text);return;}
    var b=document.body;if(!b||!document.createElement)return;
    var t=document.createElement('div');
    t.className='toast';t.setAttribute('role','status');t.textContent=text;
    b.appendChild(t);
    setTimeout(function(){if(t.parentNode)t.parentNode.removeChild(t);},3600);
  };
  /* 다음 화면에서 띄울 알림 — reload 를 건너 sessionStorage 로 넘긴다. undo({url, body}: 되돌리기 POST 의 주소와 칸, 토큰은 뺀다)가 있으면 그 화면의
     알림에 「되돌리기」가 선다(web/closeask.js) — 밀기 엔진(web/swipe.js)과 쓰기 토큰이 없는 화면이면 글만 */
  F.note=function(text,undo){try{sessionStorage.setItem(NOTE,undo?JSON.stringify({text:text,undo:undo}):String(text));}catch(e){}};
  function showNote(){
    var n=null;
    try{n=sessionStorage.getItem(NOTE);if(n)sessionStorage.removeItem(NOTE);}catch(e){n=null;}
    if(!n)return;
    var u=null,S=window.esqSwipe,tok;
    if(n.charAt(0)==='{')try{var o=JSON.parse(n);n=o.text;u=o.undo;}catch(e){}
    if(u&&S&&S.toast&&(tok=writeToken()))S.toast(n,function(){noteUndo(u,tok);});
    else F.toast(n);
  }
  function writeToken(){
    var i=document.querySelector('input[name=token]'),t=document.querySelector('template[data-ra-menu]');
    i=i||(t&&t.content.querySelector('input[name=token]'));
    return i?i.value:'';
  }
  function noteUndo(u,tok){
    var b=new URLSearchParams({token:tok,fmt:'json'});
    Object.keys(u.body).forEach(function(k){if(u.body[k]!=null&&u.body[k]!=='')b.set(k,u.body[k]);});
    fetch(u.url,{method:'POST',credentials:'same-origin',cache:'no-store',body:b}).then(function(r){return r.json();}).then(function(j){
      F.note(j&&j.ok===true?j.said||'되돌렸다':'되돌리지 못했다 — '+(j&&j.said||'서버가 받지 않았다'));
      window.location.reload();
    }).catch(function(){F.toast('되돌렸는지 모른다 — 새로 고쳐 확인해라');});
  }
  /* 화면 스크립트(nxToast 등)가 다 실린 뒤에 띄운다 — 인라인 화면 스크립트는 번들 앞, 플러그인·키 스크립트는 번들 뒤다 */
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',showNote);
  else showNote();

  /* ── body 가 준 값 ── */
  var body=document.body;
  function attr(k){return body&&body.getAttribute?body.getAttribute(k):null;}
  var ws=words(attr('data-fresh'));
  var seq=attr('data-fresh-seq')||'';
  var boot=attr('data-fresh-boot')||'';
  function num(v){var n=parseInt(v,10);return n>=0?n:0;}

  /* ── 바쁨 상태 ── */
  var pend=0;        /* 이 문서가 보내는 중인 답·쓰기 수 — Task 5·6 이 올리고 내린다 */
  var holdTo=0;      /* 화면이 「되돌리기」 알림을 세운 동안 — 스스로 다시 받으면 알림이 걷혀 되돌릴 길이 없다(web/repopick.js) */
  F.hold=function(ms){holdTo=ms>0?Date.now()+ms:0;};
  /* 떠나는 중(이슈 #20132) — 이동이 시작된 뒤(beforeunload: 링크·낸 폼·스크립트 이동 모두) 이 문서를 새로 고치면 답을 기다리던 이동이
     취소돼 옛 화면에 남는다. 서버가 쓴 변경은 그 폼의 답보다 먼저 밀려오고, 단축키로 낸 폼은 손가락 2초 묶음에도 안 걸린다. 이동이 이 문서에
     머문 채 끝나는 경우(내려받기·취소)는 알 길이 없어 60초 뒤에 푼다 — 그동안은 줄이 서서 눌러 받을 수 있다. 세지 않는 것은 둘이다: 제 새로
     고침(잇달아 밀려온 변경이 갈리는 화면에 줄을 세운다)과 한 창 여러 칸의 셸이 물어보려고 만든 사건(desk.js, isTrusted 거짓) */
  var leaveTo=0,ownGo=false;
  window.addEventListener('beforeunload',function(e){
    if(e&&e.isTrusted===false)return;
    if(ownGo){ownGo=false;return;}
    leaveTo=Date.now()+LEAVE_MS;
  });
  F.leaving=function(){return Date.now()<leaveTo;};
  function reloadSelf(){
    try{sessionStorage.setItem(AUTO,here());}catch(e){}   /* 다시 실린 문서의 재는 줄이 how:auto 로 적게 */
    ownGo=true;
    window.location.reload();
  }
  var lastTouch=null;
  function touched(){lastTouch=Date.now();}
  var opt={capture:true,passive:true};
  document.addEventListener('touchstart',touched,opt);
  document.addEventListener('pointerdown',touched,opt);
  document.addEventListener('scroll',touched,opt);

  /* 필터 칸(`[data-wd-fbar]`, 이슈 #20485 I1) — 친 글은 주소 `q` 에 실려 서버가 같은 글로 그리고, 갈아 끼울 때 칸 자체가 산다(`keepBars`).
     그래서 거기 친 글은 바쁨이 아니고, 초점은 받기가 칸을 살리는 화면(화면이 건 받기·뿌리 갈기 — `run` 의 차례)에서만 바쁨이 아니다
     (안 그러면 전부 보기에서 필터를 쓰는 동안 30초 갱신이 굶는다). 그 밖(일정·할 일)은 받기가 쪽 전체 다시 싣기라 초점을 바쁨으로 센다 —
     치던 글과 캐럿, 폰 자판을 잃는다. 한글 조합 중은 늘 미룬다 */
  function ownBox(el){return !!(el&&el.closest&&el.closest('[data-wd-fbar]'));}
  var composing=0;
  document.addEventListener('compositionstart',function(){composing=1;},true);
  document.addEventListener('compositionend',function(){composing=0;},true);
  F.composing=function(){return composing>0;};
  function anyDirty(){
    var els=document.querySelectorAll('input, textarea, select');
    for(var i=0;i<els.length;i++){
      var el=els[i];
      if(el.closest&&el.closest('[data-fresh-ignore]'))continue;
      if(ownBox(el))continue;
      if(dirty(el))return true;
    }
    return false;
  }
  function focused(){
    var a=document.activeElement;
    if(!a||!a.tagName)return false;
    if(ownBox(a)&&(typeof F.refresh==='function'||document.querySelector('[data-fresh-root]')))return composing>0;
    return focusBusy(a.tagName,a.type,a.isContentEditable);
  }
  /* 화면 보내기 창(이슈 #20110) — 열려 있거나 찍는 중, 닫은 채 보내는 중이면 다시 받기가 글과 그림을 끊는다 */
  function sending(){var sn=window.wdScreenSend;return !!(sn&&sn.hold());}
  function sheetOpen(){
    if(sending())return true;
    if(document.querySelector('dialog[open]'))return true;
    var ds=document.querySelectorAll('details[open]');
    /* 처음부터 펴 두는 접이(`data-fresh-ok`, 이슈 #20018 진단)는 연 시트가 아니다 — 세면 그 화면은 영영 스스로 다시 받지 않는다 */
    for(var i=0;i<ds.length;i++)if(!ds[i].hasAttribute('data-fresh-ok')&&ds[i].querySelector('form'))return true;
    var h=window.location.hash;
    if(h&&h.length>1){
      try{
        var t=document.querySelector(':target');
        if(t&&sheetTarget(t.hasAttribute('data-sheet-target'),window.getComputedStyle(t).position))return true;
      }catch(e){}
    }
    return false;
  }
  function graceOn(){
    try{var k=window._keyActs;return !!(k&&k.graceOn&&k.graceOn());}catch(e){return false;}
  }
  function state(){
    /* `data-fresh-hold` — 다시 읽으면 사라지는 것이 서 있다(닫은 자리의 「취소」, 거절 글. web/diag.js) */
    return {dirty:anyDirty(),focus:focused(),sheet:sheetOpen(),pending:pend,leaving:F.leaving(),
            grace:graceOn()||Date.now()<holdTo||!!document.querySelector('[data-fresh-hold]'),
            touchAgo:lastTouch==null?null:Date.now()-lastTouch};
  }
  function why(){try{return busyWhy(state());}catch(e){return '';}}

  /* ── 마지막 다시 받기 시각 — 같은 주소일 때만 센다(reload 를 건너 지킨다) ── */
  function here(){return window.location.pathname+window.location.search;}
  function lastAt(){
    try{var v=JSON.parse(sessionStorage.getItem(AT)||'null');return v&&v.p===here()?v.t:null;}catch(e){return null;}
  }
  function markAt(){try{sessionStorage.setItem(AT,JSON.stringify({p:here(),t:Date.now()}));}catch(e){}}

  /* ── 「새 변경 있음」 줄 ── */
  var bar=null,idleTick=0,idleMs=0,barWhy='';
  function placeBar(el){
    var top=document.querySelector('body > .top');
    if(!top){body.insertBefore(el,body.firstChild);return;}
    /* body > .top + .chips 인접 계약(머리 칩 줄)을 깨지 않게 칩 줄 뒤에 선다 */
    var ref=top,nx=top.nextElementSibling;
    if(nx&&nx.classList&&nx.classList.contains('chips'))ref=nx;
    ref.parentNode.insertBefore(el,ref.nextSibling);
  }
  function showBar(w){
    barWhy=w;
    if(!bar){
      bar=document.createElement('div');
      bar.className='fr-bar';bar.setAttribute('role','status');
      var b=document.createElement('button');
      b.type='button';b.textContent='새 변경 있음 · 눌러서 새로 고침';
      b.addEventListener('click',function(){F.check('bar',true);});
      bar.appendChild(b);
      placeBar(bar);
    }
    if(!idleTick){
      idleMs=0;
      idleTick=setInterval(function(){
        if(why()){idleMs=0;return;}
        idleMs+=TICK_MS;
        if(idleMs>=IDLE_MS){stopIdle();F.check(barWhy);}
      },TICK_MS);
    }
  }
  function stopIdle(){if(idleTick){clearInterval(idleTick);idleTick=0;}idleMs=0;}
  function hideBar(){
    stopIdle();
    if(bar&&bar.parentNode)bar.parentNode.removeChild(bar);
    bar=null;
  }

  /* ── 뿌리 갈기(이슈 #20200 판 1) — 같은 주소를 다시 받아 뿌리(sel) 하나만 갈아 끼운다. 문서를 다시 싣지 않아 되살아난 뒤에도
     머리·스크롤·뒤로 기록이 그대로다. 받는 사이 바빠졌으면(친 글·포커스·시트 등) 갈지 않고 「새 변경 있음」 줄로 미룬다.
     forced(사람이 줄·경고 단추를 누른 받기)는 옛 reloadSelf 와 같다 — 바쁨을 보지 않고 간다(폼 든 접이를 `#d<번호>` 로 편 결정 화면은
     영영 바빠서, 미루면 눌러도 안 받는다). 받기가 실패하면(200 아님·뿌리 없음·끊김) 옛 뿌리를 두고 경고 하나를 세운다 — 스스로 다시
     싣기로 물러서지 않는다(판단 30). 다만 forced 받기가 200 아닌 답이나 뿌리 없는 문서(세션이 끝나 로그인 화면으로 간 302 등)를
     받으면 사람이 누른 것이니 다시 싣는다 — 경고만 되풀이하면 로그인 화면으로 갈 길이 없다. 망이 끊긴 것(받기 자체 실패)은 다시
     실어도 오류 화면뿐이라 forced 여도 경고다. 경고는 뿌리 맨 앞 자식이다: 뿌리 앞 형제면 머지 큐의 두 칸 격자(.mq-grid)에서 칸
     하나를 먹는다. 다음 성공은 뿌리째 갈아 경고도 함께 걷힌다. 같은 뿌리를 받는 중이면 그 받기를 돌려준다(겹쳐 받지 않는다) —
     그때 forced 로 불렀으면 받는 중인 받기를 forced 로 올린다. 간 뒤 document 에 wd:regrown{detail:{sel}} 을 낸다 ── */
  var growing={};
  /* 갈아 끼울 때 필터 칸은 새 것으로 바꾸지 않고 옛 칸을 새 뿌리의 그 자리로 옮긴다 — 친 글·붙은 듣개가 그대로고 초점·캐럿은 옮긴 뒤 되돌린다.
     같은 순서로 같은 수가 있을 때만(없으면 서버 그림대로). 서버가 센 전체 수만 새 칸에서 받는다. 한글 조합 중에는 갈지 않는다(`focused`) —
     원소를 옮기면 조합이 끊긴다 */
  function keepBars(old,node){
    var a=old.querySelectorAll?old.querySelectorAll('[data-wd-fbar]'):[],b=node.querySelectorAll?node.querySelectorAll('[data-wd-fbar]'):[],out=[];
    if(!a.length||a.length!==b.length)return out;
    for(var i=0;i<a.length;i++)out.push({old:a[i],nu:b[i]});
    return out;
  }
  function syncBar(p){
    var o=p.old.querySelector?p.old.querySelector('[data-wd-filter]'):null,n=p.nu.querySelector?p.nu.querySelector('[data-wd-filter]'):null;
    if(!o||!n)return;
    var t=n.getAttribute('data-wd-total-all');
    if(t==null)o.removeAttribute('data-wd-total-all');else o.setAttribute('data-wd-total-all',t);
  }
  function swapRoot(old,node){
    var kept=keepBars(old,node);
    if(!kept.length){old.replaceWith(node);return;}
    var a=document.activeElement,mine=!!(a&&a.tagName&&ownBox(a)),s=null,e=null,d=null;
    if(mine){try{s=a.selectionStart;e=a.selectionEnd;d=a.selectionDirection;}catch(x){}}
    kept.forEach(syncBar);
    kept.forEach(function(p){p.nu.replaceWith(p.old);});
    old.replaceWith(node);
    if(mine&&document.activeElement!==a){
      try{a.focus({preventScroll:true});if(s!=null&&a.setSelectionRange)a.setSelectionRange(s,e,d||'none');}catch(x){}
    }
  }
  function warnStale(sel){
    if(document.querySelector('.fresh-stale'))return;    /* 하나만 — 되풀이된 실패가 쌓이지 않게 */
    var a=document.createElement('div');
    a.className='alert fresh-stale';a.setAttribute('role','alert');
    var t=document.createElement('b');t.textContent='새 목록을 받지 못했다';a.appendChild(t);
    var b=document.createElement('button');
    b.type='button';b.className='btn ghost sm';b.textContent='다시 받기';
    b.addEventListener('click',function(){F.check('stale',true);});
    a.appendChild(b);
    var root=document.querySelector(sel);
    if(root)root.insertBefore(a,root.firstChild);else placeBar(a);
  }
  function unstale(){
    var s=document.querySelector('.fresh-stale');
    if(s&&s.parentNode)s.parentNode.removeChild(s);
  }
  /* 화면이 「새 변경 있음」 줄을 세운다 — 머지 큐가 보내는 중이라 누른 받기를 미룰 때(web/mq.js) */
  F.bar=function(w){showBar(w||'bar');};
  /* 받기 시한(15초) — 폰 망이 바뀔 때(셀↔Wi-Fi, wg 굴) 낡은 연결 위 fetch 는 거절도 없이 멈출 수 있다. 멈춘 받기가 growing 을 쥐면
     뒤 받기가 모두 그 약속에 올라타 경고도 없이 영영 서 있다(옛 다시 싣기는 도는 표시라도 보였다). 시한이 지나면 끊고 망 실패로 친다
     — 경고 하나, forced 여도 다시 싣지 않는다. 누른 받기가 시한 절반(7.5초)보다 오래 받는 중인 받기를 만나면 그것을 끊고 새로 받는다.
     AbortController 가 없는 창은 시한 없이 지금처럼 받는다. F.GROW_MS 는 시험이 짧게 잡는 자리다 */
  F.GROW_MS=15000;
  /* renew — 받는 중인 받기가 어려도 끊고 새로 받는다: 보는 저장소를 바꾼 뒤의 받기(web/scope.js·web/mq.js)다. 받는 중인 받기는 `POST /scope`
     앞에 옛 쿠키로 나가 옛 범위 본문을 받는다 */
  F.regrow=function(sel,forced,renew){
    var cur=growing[sel],ms=F.GROW_MS;
    if(cur){
      if(!renew&&!(forced&&cur.ctl&&Date.now()-cur.at>ms/2)){if(forced)cur.forced=true;return cur.p;}
      cur.dropped=true;delete growing[sel];   /* 오래 멈춘 받기 — 끊고 새로 받는다(끊긴 쪽은 경고 없이 false) */
      try{cur.ctl.abort();}catch(e){}
    }
    var AC=window.AbortController;
    var job={forced:!!forced,p:null,at:Date.now(),ctl:AC?new AC():null,timer:0,dropped:false};
    if(job.ctl)job.timer=setTimeout(function(){try{job.ctl.abort();}catch(e){}},ms);
    function gone(why_){var x=new Error('regrow '+why_);x.answer=true;return x;}   /* 답은 왔는데 뿌리를 못 얻었다 */
    job.p=Promise.resolve().then(function(){
      var o={credentials:'same-origin',cache:'no-store'};
      if(job.ctl)o.signal=job.ctl.signal;
      return fetch(window.location.href,o);
    }).then(function(r){
      if(!r||r.status!==200)throw gone(r&&r.status);
      return r.text();
    }).then(function(text){
      var nu=new DOMParser().parseFromString(String(text||''),'text/html').querySelector(sel);
      var old=document.querySelector(sel);
      if(!nu||!old)throw gone('no '+sel);
      if(job.dropped)return false;   /* 끊기기 전에 답이 왔다 — 새 받기가 간다 */
      var w=job.forced?'':why();
      if(w){showBar(w);return false;}   /* 받는 사이 글을 쓰기 시작했다 */
      var K=window._focusKeep,fk=null;
      try{fk=K&&K.key?K.key(old):null;}catch(e){fk=null;}
      var node=document.importNode(nu,true);
      swapRoot(old,node);
      try{if(fk)K.restore(node,fk);}catch(e){}
      unstale();hideBar();
      try{document.dispatchEvent(new CustomEvent('wd:regrown',{detail:{sel:sel}}));}
      catch(e){if(window.console)console.warn('fresh',e);}
      return true;
    }).then(null,function(e){
      if(job.dropped)return false;   /* 누른 받기가 이 받기를 끊고 새로 받는다 — 경고는 그쪽 몫이다 */
      /* 이 갈래는 던지지 않는다 — 던지면 약속이 거절된 채 growing 에 남아 뒤 받기가 모두 같은 약속에 올라탄다 */
      try{if(window.console)console.warn('fresh regrow',e);}catch(x){}
      if(job.forced&&e&&e.answer){reloadSelf();return false;}
      try{warnStale(sel);}catch(x){}   /* 망 실패·시한 — forced 여도 경고다 */
      return false;
    }).then(function(v){clearTimeout(job.timer);return v;});
    growing[sel]=job;
    function clear(){if(growing[sel]===job)delete growing[sel];}
    job.p.then(clear,clear);
    return job.p;
  };

  /* ── 다시 받기 ── */
  var rTimer=0,holdPaint=false;
  function run(w,forced,nogap){
    /* 뒤로가기 캐시에 든 문서는 되살아난 그림이 서기 전에 다시 받지 않는다 — 되살아날 때 visibilitychange 가 pageshow 보다
       먼저 와 묻기(resume)의 답이 그림보다 앞선다. 붙든 받기는 버린다: pageshow 의 afterPaint 가 다시 묻는다 */
    if(holdPaint)return;
    if(!forced&&why()){showBar(w);return;}   /* 기다리는 사이 바빠졌다 */
    /* 되살아난 뒤 다시 받기(nogap)는 5초 묶음을 열지 않는다 — 떠날 때 beacon 으로 나간 답(decide.js)이 이 받기보다 늦게
       닿으면 곧이어 밀려온 변경이 5초를 기다려 옛 상태가 선다(신선도 하네스 s3a, 이슈 #20060 판 2) */
    if(!nogap)markAt();
    hideBar();
    need=0;   /* 다시 받은 쪽이 지금까지의 변경을 다 싣는다 */
    /* 차례는 화면이 건 받기 → 뿌리 갈기([data-fresh-root]) → 다시 싣기다. forced(사람이 누름)는 받기에 넘긴다 — 바쁨을 보지 않고 간다 */
    if(typeof F.refresh==='function'){
      try{F.refresh(w,forced);}catch(e){if(window.console)console.warn('fresh',e);}
    }else if(document.querySelector('[data-fresh-root]'))F.regrow('[data-fresh-root]',forced);
    else reloadSelf();
  }
  /* nogap — 5초 묶음을 이 한 번 건너뛴다(되살아난 뒤, 이슈 #20060 판 2). 바쁨은 그대로 줄로 미룬다 */
  F.check=function(w,forced,nogap){
    var st=step(forced?'':why(),nogap?null:lastAt(),Date.now(),!!forced);
    if(st.act==='bar'){showBar(w);return;}
    if(rTimer){
      if(!forced&&!nogap)return;     /* 이미 잡힌 다시 받기에 묶는다 */
      clearTimeout(rTimer);          /* 줄을 눌렀거나 되살아났다 — 지금 다시 건다 */
    }
    rTimer=setTimeout(function(){rTimer=0;run(w,!!forced,!!nogap);},st.delay);
  };

  /* ── 내 쓰기(이슈 #20299) ── */
  /* need — 이 화면이 보는 변경 가운데 아직 다시 받지 않은 가장 큰 번호(0 이면 없다). own — 살아 있는 표 수, put — 표가 사는 동안 미룬 받기의 까닭.
     표는 OWN_MS 뒤 스스로 풀린다 — 다시 그리기가 끝내 안 오면(망이 끊김) 미룬 받기를 놓지 않게 */
  var need=0,own=0,put='',OWN_MS=30000,owns=[];
  function release(t){
    if(!t||t.done)return;
    t.done=true;clearTimeout(t.timer);
    owns=owns.filter(function(x){return x!==t;});
    own=Math.max(0,own-1);
    if(!own&&put){var w=put;put='';if(need)F.check(w);}
  }
  /* iids — 이 쓰기가 바꾸는 이슈 번호(고를 수 있다). 주면 표가 사는 동안 그 밖 이슈의 변경이 밀려왔을 때 돌려받아도 줄로 간다(alien) */
  F.mine=function(iids){
    var t={had:need,done:false,timer:0,iids:iids&&iids.length?iids.map(Number):null,alien:false};
    own++;owns.push(t);
    t.timer=setTimeout(function(){release(t);},OWN_MS);
    return t;
  };
  /* doc — 그 쓰기 뒤에 받은 전체 쪽(DOMParser 문서)이거나 번호를 실은 조각 뿌리(data-fresh-seq·data-fresh-boot 를 단 요소 — 작업 탭
     목록 조각, 이슈 #20326). 없으면(다시 그리기 실패) 표만 푼다. 당겼으면 true */
  F.adopt=function(t,doc){
    var b=doc&&(doc.body||doc),s=b&&b.getAttribute?parseInt(b.getAttribute('data-fresh-seq'),10):NaN,ok=false;
    if(t&&!t.done&&s>=0&&(b.getAttribute('data-fresh-boot')||'')===boot){
      if(s>num(seq))seq=String(s);
      if(!t.alien&&ownCovers(t.had,need,s)){need=0;ok=true;}
    }
    release(t);
    return ok;
  };

  /* 스스로 새로 고치는 화면(현황 30초, relay 20초 등) — meta refresh 는 미룰 길이 없어 스크립트가 꺼진 브라우저에만 남겼다. 미루는 것은 화면
     보내기 창과 다시 읽으면 사라지는 알림뿐이고, 그 밖의 바쁨(만진 지 2초·편 접이)은 안 본다 — 전처럼 간격마다 새로 고친다.
     meta refresh 는 다른 이동이 시작되면 스스로 물러났다 — 타이머도 그래야 한다. 간격마다 도는 타이머는 답을 기다리는 이동(스냅샷 준비 중 화면의
     다음 답, 눌린 링크·낸 폼)을 끊고, 끊긴 쪽이 다시 청해 영영 안 열린다. 그래서 한 번짜리 타이머 하나를 쓰고, 이동이 시작되면(beforeunload —
     링크·폼·제 새로 고침 모두) 거둔다. 이동이 이 문서에 머문 채 끝나는 경우(내려받기·취소)에 새로 고침이 영영 죽지 않도록 넉넉한 기다림(60초,
     간격이 더 길면 간격) 뒤에 다시 건다. 되살아난 문서(pageshow persisted)는 간격으로 다시 건다 — 어느 경우에도 타이머는 하나다 */
  var tickBack=null,tick=document.querySelector('meta[name="wd-refresh"]'),every=tick&&tick.getAttribute?parseInt(tick.getAttribute('content'),10):0;
  if(every>0){
    var tickT=0;
    var armTick=function(ms){if(tickT)clearTimeout(tickT);tickT=setTimeout(onTick,ms);};
    var onTick=function(){
      tickT=0;
      if(sending()||document.querySelector('[data-fresh-hold]')){armTick(every*1000);return;}
      if(inFrame&&document.visibilityState==='hidden')return;   /* 숨은 칸 — 드러날 때 주기를 다시 건다(아래) */
      reloadSelf();   /* 이 새로 고침도 beforeunload 를 부른다 — 답이 오기 전에 또 부르지 않는다 */
    };
    /* 폰 단계 껍데기의 칸(이슈 #20200 판 3 정한 것 7, 부모 창의 wdStage 에 껍데기만 다는 how 가 있는 iframe — wdStage 자체는 stageback.js 가 일반 셸에도 만든다) — 숨은 칸(껍데기 `S.cloak` 이 visibilityState 를 덮는다)은 스스로 다시 싣지 않고
       기다렸다가, 드러날 때 주기를 처음부터 다시 건다(드러나자마자 다시 싣지 않는다 — 돌아올 때 다시 싣지 않기가 그 이슈의 목적). 위층 창은 그대로다 */
    var inFrame=false;   /* 폰 껍데기 칸만 — 데스크톱 한 창 여러 칸(desk.js)의 칸 iframe 은 지금 그대로(「끄면 지금과 같다」) */
    try{inFrame=window.parent!==window&&!!window.parent.wdStage&&typeof window.parent.wdStage.how==='function';}catch(e){inFrame=false;}
    if(inFrame)document.addEventListener('visibilitychange',function(){if(document.visibilityState!=='hidden'&&!F.leaving())armTick(every*1000);});   /* 떠나는 중이면 위 넉넉한 기다림 그대로 */
    armTick(every*1000);
    window.addEventListener('beforeunload',function(){armTick(Math.max(LEAVE_MS,every*1000));});
    tickBack=function(){armTick(every*1000);};   /* 되살아난 문서 — 아래 pageshow 듣개가 부른다 */
  }

  /* ── 쓰기 뒤 같은 주소 기록을 쌓지 않기(설계 2.5) ── */
  /* 설정 시트 링크(a[data-sheet], 머리 꼬리 줄 #iset·닫기 #_) — 해시만 바꾸고 기록은 늘리지 않는다. :target CSS 는 그대로 돈다. */
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest?e.target.closest('a[data-sheet]'):null;
    if(!a)return;
    var h=a.getAttribute('href');
    if(!h)return;
    e.preventDefault();
    window.location.replace(h);
  },true);

  /* ── 입력 표지(설계 2.6) — decpanel.js·deccard.js·swipe.js·decide.js 도 같은 것을 부른다 ── */
  /* container 안 첫 [data-fr-head](없으면 container)의 맨 앞 표지 하나. state 가 null 이면 걷는다(원래대로). */
  function markOf(head){
    var k=head.children||[];
    for(var i=0;i<k.length;i++)if(k[i].classList&&k[i].classList.contains('fr-mark'))return k[i];
    return null;
  }
  F.mark=function(container,state,at){
    if(!container||!container.querySelector)return;
    var head=container.matches&&container.matches('[data-fr-head]')?container
      :(container.querySelector('[data-fr-head]')||container);
    var m=markOf(head);
    var t=markText(state,at);
    if(!t){if(m&&m.parentNode)m.parentNode.removeChild(m);return;}
    if(!m){
      m=document.createElement('span');m.setAttribute('role','status');
      head.insertBefore(m,head.firstChild);
    }
    m.className='fr-mark'+(state==='saved'?' ok':'');
    m.textContent=t;
  };

  /* 보내는 중 칸 — 같은 브라우저의 다른 화면·탭이 결정 행([data-ask-iid])에 「답함 · 보내는 중」을 붙인다 */
  var mine={},pTick=0;
  function pendRead(){var raw=null;try{raw=localStorage.getItem(PEND);}catch(e){}return raw;}
  function pendSave(list){
    try{if(list.length)localStorage.setItem(PEND,JSON.stringify(list));else localStorage.removeItem(PEND);}catch(e){}
  }
  /* 장식이 붙는 자리 — 행 꼬리 줄(지금 행 .rp-tail·결정 목록 줄 .dl-sub·흐름 행 상태 칸 [data-lp-m]), 결정 판은 머리 글,
     없으면 행 자신. 그 자리의 맨 앞에 선다. 흐름 행의 칸은 class 대신 길게 누름 속성으로 찾는다(wf- 이름은 흐름 모듈 밖에 쓰지 않는다) */
  var PEND_SLOT='.rp-tail, .dl-sub, [data-lp-m], [data-fr-head]';
  function ownPills(el){
    var out=[],ps=el.querySelectorAll('.fr-pend');
    for(var i=0;i<ps.length;i++)if(ps[i].closest('[data-ask-iid]')===el)out.push(ps[i]);
    return out;
  }
  function paintPend(){
    var raw=pendRead(),list=pendLoad(raw,Date.now());
    if(raw&&JSON.stringify(list)!==raw)pendSave(list);   /* 만료·깨진 항목을 버린 채로 다시 적는다 */
    var on={};
    for(var i=0;i<list.length;i++)on[String(list[i].iid)]=1;
    var els=document.querySelectorAll('[data-ask-iid]');
    for(var j=0;j<els.length;j++){
      var el=els[j],has=ownPills(el),want=!!on[String(el.getAttribute('data-ask-iid'))];
      var slot=el.querySelector(PEND_SLOT);
      if(!slot||slot.closest('[data-ask-iid]')!==el)slot=el;
      /* 그 자리에 이 문서의 표지(F.mark)가 이미 서 있으면 같은 말이 둘 겹친다 — 알약은 세우지 않는다(결정 판 머리 p.dp-it) */
      if(want&&markOf(slot))want=false;
      if(want&&!has.length){
        var p=document.createElement('span');
        p.className='pill fr-pend';p.textContent=markText('sending');
        /* 꼬리 줄은 넘치면 말줄임으로 잘린다 — 알약은 줄 맨 앞에 서야 늘 보인다 */
        slot.insertBefore(p,slot.firstChild);
      }else if(!want){
        for(var x=0;x<has.length;x++)if(has[x].parentNode)has[x].parentNode.removeChild(has[x]);
      }
    }
    /* 칸이 비지 않은 동안 1초마다 — 조각 갈아 끼우기와 60초 만료를 따라잡는다 */
    if(list.length&&!pTick)pTick=setInterval(paintPend,TICK_MS);
    else if(!list.length&&pTick){clearInterval(pTick);pTick=0;}
  }
  F.paintPend=paintPend;
  F.pendPut=function(iid,did){
    pendSave(pendPut(pendLoad(pendRead(),Date.now()),iid,did,Date.now()));
    var k=String(did);
    if(!mine[k]){mine[k]=1;pend++;}
    paintPend();
  };
  F.pendDone=function(did){
    pendSave(pendDrop(pendLoad(pendRead(),Date.now()),did));
    var k=String(did);
    if(mine[k]){delete mine[k];pend=Math.max(0,pend-1);}
    paintPend();
    if(window.wdMenuCnt)window.wdMenuCnt.ask(true);      /* 답이 저장됐다 — 메뉴 숫자를 바로 다시 묻는다(web/menucnt.js, 이슈 #20115) */
  };
  window.addEventListener('storage',function(e){if(!e||e.key===PEND||e.key===null)paintPend();});
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',paintPend);
  else paintPend();

  /* data-stay 답 폼(상세 #idec·/decisions 단건) — 행 머리 표지와 보내는 중 칸을 건다 */
  function answerOf(form){
    var a=form&&form.getAttribute?String(form.getAttribute('action')||''):'';
    var m=/\/decisions\/(\d+)\/answer(?:[?#]|$)/.exec(a);
    var row=m&&form.closest?form.closest('[data-did]'):null;
    if(!row)return null;
    var card=form.closest('[data-iid]');
    return {row:row,did:row.getAttribute('data-did')||m[1],iid:card?card.getAttribute('data-iid'):null};
  }
  F._stayHooks={
    before:function(form){
      var c=answerOf(form);if(!c)return;
      F.mark(c.row,'sending');
      if(c.iid)F.pendPut(c.iid,c.did);
    },
    after:function(form,result){
      var c=answerOf(form);if(!c)return;
      if(result==='go'){
        var now=new Date();
        F.mark(c.row,'saved',now);
        if(c.iid)F.note('#'+c.iid+' 결정 저장됨 '+hhmm(now));
      }else{
        F.mark(c.row,null);   /* 'fail' 은 Task 5 가 「못 보냈다」 알림을, 'native' 는 서버가 그린 화면이 이어진다 */
      }
      F.pendDone(c.did);
    }
  };
  function hook(name,a,b,c){
    var h=F._stayHooks;
    if(h&&typeof h[name]==='function'){try{h[name](a,b,c);}catch(x){if(window.console)console.warn('fresh',x);}}
  }
  function stayBody(form,sub){
    var fd;
    try{fd=new FormData(form,sub||undefined);}catch(x){fd=new FormData(form);}
    /* FormData 가 둘째 인자를 모르는 브라우저(Chrome 112 전) — 누른 단추의 name·value 를 직접 붙인다 */
    if(sub&&sub.name&&fd.getAll(sub.name).indexOf(sub.value)<0)fd.append(sub.name,sub.value);
    return new URLSearchParams(fd);
  }
  function lock(form,on){
    var bs=form.querySelectorAll('button[type=submit]');
    for(var i=0;i<bs.length;i++){
      if(on){if(!bs[i].disabled){bs[i].disabled=true;bs[i].setAttribute('data-stay-lock','1');}}
      else if(bs[i].getAttribute('data-stay-lock')){bs[i].disabled=false;bs[i].removeAttribute('data-stay-lock');}
    }
  }
  /* 4xx 본문에서 까닭 한 줄 — .alert, 없으면 .card, 없으면 맨 글 앞 120자 */
  function failWhy(text){
    var t='';
    try{
      var d=new DOMParser().parseFromString(String(text||''),'text/html');
      var el=d.querySelector('.alert')||d.querySelector('.card')||d.body;
      t=el?el.textContent:'';
    }catch(x){t=String(text||'');}
    t=String(t||'').replace(/\s+/g,' ').trim().slice(0,120);
    return t?' · '+t:'';
  }
  document.addEventListener('submit',function(e){
    var form=e.target;
    if(e.defaultPrevented||!form||!form.matches||!form.matches('form[data-stay]'))return;
    if(form.hasAttribute('data-stay-native'))return;
    if(String(form.getAttribute('enctype')||'').toLowerCase().indexOf('multipart')>=0)return;
    if(!window.fetch||!window.URLSearchParams||!window.FormData)return;   /* 못 가로채면 원래 제출 그대로 */
    var sub=e.submitter||null;
    var body,post;
    try{body=stayBody(form,sub);post=new URL(form.action,window.location.href).href;}catch(x){return;}
    e.preventDefault();
    lock(form,true);
    pend++;
    hook('before',form);
    function done(){pend=Math.max(0,pend-1);}
    function fail(why){
      done();lock(form,false);
      hook('after',form,'fail',null);
      F.toast(F.FAIL+(why||''));
    }
    fetch(form.action,{method:'POST',body:body,credentials:'same-origin',redirect:'follow'}).then(function(r){
      var res=stayResult(r,post);
      if(res==='go'){
        done();
        hook('after',form,'go',r.url);
        window.location.replace(r.url);
        return;
      }
      if(res==='native'){
        done();lock(form,false);
        hook('after',form,'native',r.url);
        /* 서버가 그린 실패·게이트 화면을 그대로 보이게 원래 제출을 다시 낸다(단추를 먼저 풀어야 누른 단추 값이 실린다) */
        form.setAttribute('data-stay-native','1');
        try{
          if(form.requestSubmit)form.requestSubmit(sub&&sub.form===form?sub:undefined);
          else{
            if(sub&&sub.name){
              var hi=document.createElement('input');
              hi.type='hidden';hi.name=sub.name;hi.value=sub.value;form.appendChild(hi);
            }
            form.submit();
          }
        }finally{form.removeAttribute('data-stay-native');}
        return;
      }
      if(r&&r.status>=400&&r.status<500){
        return r.text().then(function(t){fail(failWhy(t));},function(){fail('');});
      }
      fail('');
    },function(){fail('');});
  });

  /* ── 변경 번호 묻기·긴 대기 ── */
  function isTop(){try{return window.top===window;}catch(e){return false;}}
  function visible(){return document.visibilityState!=='hidden';}
  function hasFocus(){try{return document.hasFocus?document.hasFocus():true;}catch(e){return true;}}
  function url(){
    return (window.WD_BASE||'')+'/fresh?since='+encodeURIComponent(seq)+'&boot='+encodeURIComponent(boot);
  }
  function ask(extra,signal){
    var o={cache:'no-store',credentials:'same-origin'};
    if(signal)o.signal=signal;
    return fetch(url()+extra,o);
  }
  /* 200 답 — 번호를 갈고, 이 화면이 보는 변경이면 다시 받기를 청한다. sent 는 이 묻기가 실은 번호다 — 그새 F.adopt 가 번호를 당겼으면
     답에 내 쓰기가 섞였으니 당긴 번호까지는 버리고, 그 뒤 변경이 있으면 true(당긴 번호로 다시 묻는다) */
  function take(j,w,sent){
    if(!j)return false;
    var nb=j.boot?String(j.boot):boot,got=j.seq!=null?num(j.seq):null;
    if(nb===boot){
      var st=staleAnswer(num(sent),num(seq),got);
      if(st)return st==='again';
    }
    if(got!=null){
      if(nb!==boot)need=0;   /* 기동이 바뀌었다 — 옛 번호는 뜻이 없다 */
      seq=String(got);
    }
    boot=nb;
    if(wants(ws,j)){
      need=Math.max(need,got||0);
      if(own){   /* 내 쓰기가 오가는 중 — 다시 그린 쪽을 받은 뒤 가른다(F.adopt). 내 이슈 밖 번호가 섞였으면 그 표는 덮지 못한다 */
        owns.forEach(function(t){if(alien(j.iids,t.iids))t.alien=true;});
        put=w;return false;
      }
      F.check(w);
    }
    return false;
  }
  var gen=0,ctl=null,waiting=false,wTimer=0;
  function later(ms){clearTimeout(wTimer);wTimer=setTimeout(loop,ms);}
  function loop(){
    wTimer=0;
    if(waiting||!window.fetch||!shouldWait(isTop(),visible(),hasFocus(),ws))return;
    waiting=true;
    var g=gen,sent=seq;
    ctl=window.AbortController?new AbortController():null;
    ask('&wait=1',ctl&&ctl.signal).then(function(r){
      if(g!==gen)return -1;
      if(r.status===200)return r.json().then(function(j){
        if(g!==gen)return -1;
        if(take(j,'push',sent))return 0;   /* 당긴 번호로 곧바로 다시 묻는다 — 서버 번호와 달라 긴 대기 없이 답한다 */
        return j&&j.wait===0?RETRY_MS:0;   /* 자리가 없었다 — 5초 간격 묻기로 내린다 */
      });
      if(r.status===304)return 0;
      return RETRY_MS;
    }).then(function(ms){
      if(g!==gen)return;
      waiting=false;ctl=null;
      later(ms);
    },function(){
      if(g!==gen)return;   /* 끊었다 */
      waiting=false;ctl=null;
      later(RETRY_MS);
    });
  }
  function stop(){
    gen++;
    clearTimeout(wTimer);wTimer=0;
    if(ctl){try{ctl.abort();}catch(e){}}
    ctl=null;waiting=false;
  }

  /* 돌아옴(탭이 보이게 됨·창이 포커스를 받음) — 곧바로 한 번 묻고, 이 화면이 보는 변경이 그새 있었으면 다시 받은 뒤 긴 대기를 잇는다 */
  function resume(){
    if(!ws.length||!window.fetch){loop();return;}
    var g=gen,sent=seq;
    ask('').then(function(r){
      return r.status===200?r.json():null;
    }).then(function(j){
      if(g!==gen)return;
      take(j,'tab',sent);   /* 다시 물을 것이면 아래 긴 대기가 당긴 번호로 묻는다 */
      loop();
    },function(){
      if(g===gen)loop();
    });
  }
  document.addEventListener('visibilitychange',function(){
    if(!visible()){stop();return;}
    resume();
  });
  /* 포커스를 잃으면 긴 대기를 놓는다 — 다만 포커스가 이 문서 안 iframe(패널)으로 간 것이면 문서는 여전히 포커스를 가졌다 */
  window.addEventListener('blur',function(){
    setTimeout(function(){if(!hasFocus())stop();},0);
  });
  window.addEventListener('focus',function(){
    if(waiting||wTimer||!visible())return;   /* 이미 잇고 있다(iframe 에서 돌아옴 등) */
    resume();
  });
  window.addEventListener('pagehide',function(e){
    stop();
    if(e&&e.persisted)holdPaint=true;   /* 뒤로가기 캐시로 간다 — 되살아난 그림 뒤에 푼다(run) */
  });
  /* 되살아난 문서가 한 번 그린 뒤(두 번째 그림 틀) — 미리 지어 둔 화면은 다시 받기가 0.1초 안에 와서, 바로 부르면 되살아난
     그림이 서기 전에 문서를 갈아 치워 첫 그림이 다시 받은 문서의 것(0.35초)이 된다(이슈 #20060 판 3 back-nav 재기).
     가려진 창은 그림 틀이 안 오니 0.25초에 부른다. 그림 틀이 없는 창(시험의 가짜 창)은 바로 부른다 */
  function afterPaint(f){
    var raf=window.requestAnimationFrame,done=false;
    if(!raf){f();return;}
    function go(){if(done)return;done=true;f();}
    raf.call(window,function(){raf.call(window,go);});
    setTimeout(go,250);
  }
  window.addEventListener('pageshow',function(e){
    if(!e||!e.persisted)return;
    if(tickBack)tickBack();
    leaveTo=0;ownGo=false;     /* 떠났던 이동은 끝났다 */
    lastTouch=null;            /* 떠나기 전 누른 손가락이 되살아나 「바쁨」으로 읽히지 않게 */
    moveBack(e);
    afterPaint(function(){holdPaint=false;F.check('back',false,true);if(visible())loop();});   /* 긴 대기의 첫 답도 다시 받기를 부른다 */
  });

  /* ── 재는 줄(이슈 #20060 설계 2.1) — 위층 창에서 화면이 선 뒤 한 번, 되살아날 때마다 한 번 GET /fresh?move= 를 싣는다.
     since·boot·wait 를 싣지 않아 긴 대기를 안 타고, 답은 읽지 않는다(번호를 갈지도 다시 받기를 청하지도 않는다).
     성능 API 가 없는 창(시험의 가짜 창·옛 브라우저)은 싣지 않는다 ── */
  function perf(){try{var p=window.performance;return p&&p.getEntriesByType?p:null;}catch(e){return null;}}
  function sendMove(mark){
    try{
      fetch((window.WD_BASE||'')+'/fresh?move='+encodeURIComponent(mark),
            {cache:'no-store',credentials:'same-origin',keepalive:true}).catch(function(){});
    }catch(e){}
  }
  var MOVE_TRIES=10,MOVE_GAP=500;   /* 첫 그림이 아직 없으면(가려진 채 열린 탭) 0.5초마다 10번 더 보고 paint:- 로 싣는다 */
  function moveFirst(n){
    var p=perf();
    if(!p||!window.fetch||!isTop())return;
    var fcp=p.getEntriesByName?p.getEntriesByName('first-contentful-paint')[0]:null;
    if(!fcp&&n<MOVE_TRIES){setTimeout(function(){moveFirst(n+1);},MOVE_GAP);return;}
    var nav=p.getEntriesByType('navigation')[0]||{},auto=false;
    try{auto=sessionStorage.getItem(AUTO)===here();sessionStorage.removeItem(AUTO);}catch(e){}
    sendMove(moveMark(movePage(window.location.pathname,window.WD_BASE||''),moveHow(nav.type,false,auto),false,
                      fcp?fcp.startTime:null,nav.responseStart));
  }
  /* 되살아남 — 누른 순간은 문서가 모른다. pageshow 에서 다음 그림까지를 싣고 서버 첫 바이트는 없다(ttfb:-) */
  function moveBack(e){
    var p=perf();
    if(!p||!window.fetch||!isTop())return;
    var t0=e&&typeof e.timeStamp==='number'?e.timeStamp:null;
    var raf=window.requestAnimationFrame||function(f){setTimeout(f,0);};
    raf(function(){setTimeout(function(){
      sendMove(moveMark(movePage(window.location.pathname,window.WD_BASE||''),'back',true,
                        t0==null||!p.now?null:p.now()-t0,null));
    },0);});
  }
  /* 뒤로가기 캐시를 놓친 뒤로가기 — 본문이 HTTP 캐시에서 왔으면 되살아난 것과 같이 다시 받는다(재는 줄은 먼저, how:back·bf:0) */
  function backCheck(){
    var p=perf(),nav=null;
    if(!p)return;
    try{nav=p.getEntriesByType('navigation')[0];}catch(e){nav=null;}
    if(cachedBack(nav))F.check('back',false,true);
  }
  function firstShow(){moveFirst(0);backCheck();}
  if(document.readyState==='complete')setTimeout(firstShow,0);
  else window.addEventListener('load',function(){setTimeout(firstShow,0);});

  if(visible())loop();
})();
