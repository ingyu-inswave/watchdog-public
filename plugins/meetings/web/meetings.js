/* 회의록(이슈 #2310 판 3) — 목록과 한 건이 본문에 함께 싣는다. 조각 넷은 서로 기대지 않고 제 자리가 없는 화면에서는 아무 일도 안 한다. */

/* 「폰에서 받은 녹음」의 설치 명령 — 클립보드에 담기만 한다(실행하지 않는다). 못 담으면 골라 둔다. 문서에 한 번만 건다(화면을 다시
   받아도 겹치지 않게). */
if(!window.mtCopy){window.mtCopy=1;document.addEventListener('click',function(e){
  var b=e.target&&e.target.closest?e.target.closest('.mt-cmd [data-copy]'):null,text=b&&b.dataset&&b.dataset.copy;if(!text)return;
  function pick(){var r=document.createRange();r.selectNodeContents(b.parentElement.querySelector('code'));var s=getSelection();s.removeAllRanges();s.addRange(r)}
  try{navigator.clipboard.writeText(text).then(function(){b.textContent='복사했다'},pick)}catch(_){pick()}
});}

/* 목록 — 폰에서 행을 왼쪽으로 밀면 확인함으로 바꾸거나 푼다. 행 안 폼을 그대로 낸다 — 바깥 영향이 없고 같은 손짓으로 되돌리므로 10초 유예를
   쓰지 않는다. 밀기 엔진(web/swipe.js `esqSwipe`)은 머리 「더 보기」 단추와 함께 쪽 끝에 실려 문서를 다 읽은 뒤에 물린다. 엔진이 없는
   화면(칸 모드, 패널, 업로드 폼을 편 목록)에는 행 안 단추가 있다. 합칠 것을 고르는 동안(`jp-pick`, web/join.js)에는 쉰다. */
(function(){
  var ACT={set:{label:'확인함으로',icon:'check_circle'},clear:{label:'확인 해제',icon:'visibility'}},gone=null;
  document.addEventListener('DOMContentLoaded',function(){
    var S=window.esqSwipe;if(!S)return;
    S.bind('html:not(.jp-pick) [data-wd-meets]','.mt-row[data-swipe-l]',function(row,dir){
      var mode=row.getAttribute('data-swipe-l'),a=ACT[mode],f=dir==='l'&&a?row.querySelector('form.mt-ok'):null;
      if(!f)return null;
      return {label:a.label,icon:a.icon,cls:mode==='set'?'go':'put',run:function(r){gone=r;f.requestSubmit();}};
    });
  });
  /* 뒤로 가기로 되살아난 문서에 밀려 나간 채 남은 행을 제자리로 */
  window.addEventListener('pageshow',function(e){if(e.persisted&&gone){gone.removeAttribute('style');gone=null;}});
})();

/* 「확인함으로」·삭제·재정리를 낸 때 — 폰 껍데기에서 덮여 있던 목록은 그대로라 지운 회의록이 남아 있다. 드러날 때 다시 받게 때를 적는다(읽는 쪽은
   `web/joinnav.js` 「덮여 있던 화면」). */
window.addEventListener('submit',function(e){
  try{if(/\/meetings\/[^\/]+\/(reviewed|delete|rerun)$/.test(new URL(e.target.action).pathname))sessionStorage.setItem('wd.jn.at',String(Date.now()))}catch(_){}
},true);

/* 한 건 — 폰에서 긴 요약을 접는다(시안 판단 9). 요약 바로 뒤에서 돌아 그리기 전에 끝난다. 480px 안에 온전히 드는 마지막 덩이에서 잘라 줄을
   반으로 가르지 않고, 480px 를 160px 넘게 웃돌 때만 접는다(남은 것이 단추보다 작은 접기를 막는다). 편 것은 이 탭이 기억한다 — 요약을 펴고
   아래에서 폼을 내면 돌아온 화면이 같은 높이여야 스크롤 자리가 맞는다(web/scroll_keep.js). */
(function(){
  var MAX=480,SLACK=160,K='wd.mtsum',s=document.querySelector('[data-mt-sum]'),kept=null;
  if(!s||!matchMedia('(max-width:1179px) and (pointer:coarse)').matches)return;
  var md=s.querySelector('.md'),b=s.querySelector('.mt-rest'),box=md.getBoundingClientRect(),cut=0,next='';
  try{kept=sessionStorage.getItem(K)}catch(_){}
  if(box.height<=MAX+SLACK||kept===location.pathname)return;
  function each(q,f){Array.prototype.forEach.call(md.querySelectorAll(q),function(e){var r=e.getBoundingClientRect();f(r.top-box.top,r.bottom-box.top,e)})}
  each('p,li,tr,blockquote,pre',function(t,e){if(e<=MAX&&e>cut)cut=e});
  if(cut<MAX/2)cut=MAX;                       /* 덩이 하나가 길다 */
  each('h2,h3,h4',function(t,e,h){if(!next&&t>=cut)next=h.textContent.trim()});
  md.style.maxHeight=Math.ceil(cut)+'px';
  if(next)b.textContent+=' — '+next+'부터';
  b.hidden=false;
  b.addEventListener('click',function(){
    md.style.maxHeight='';b.hidden=true;
    md.setAttribute('tabindex','-1');md.focus({preventScroll:true});      /* 누른 단추가 사라진다 — 읽던 자리에 초점을 둔다 */
    try{sessionStorage.setItem(K,location.pathname)}catch(_){}
  });
})();

/* 한 건 — 손질의 줄을 편 동안은 화면이 스스로 다시 받지 않는다(`data-fresh-hold`, web/fresh.js·slot.js). 다시 받으면 치던 화자 이름과 펼친
   줄이 사라진다. 줄마다 `data-keep-tab` 으로 기억하지 않는 것은 한 번 접은 기억이 `#spk` 착지로 편 줄을 도로 접기 때문이다(web/scroll_keep.js).
   `toggle` 은 거품이 없어 잡는 단계로 듣는다. */
document.addEventListener('toggle',function(e){
  var d=e.target;if(d&&d.matches&&d.matches('details.mt-tool'))d.toggleAttribute('data-fresh-hold',d.open);
},true);

/* 한 건 — 앵커 착지. ⏱ 링크(원문 `#t70`)와 「익명 화자 N」·폼을 낸 뒤의 `#spk`·`#terms` 는 목적지가 접힌 것 안이고 두 겹일 수 있다.
   브라우저 기본 스크롤은 접힌 것 앞에서 조용히 실패하므로(자동 펼침은 브라우저마다 다르다) 자신과 조상을 다 연 뒤 옮긴다. */
(function(){
  function land(){
    var id='',el,d;
    try{id=decodeURIComponent(location.hash.slice(1))}catch(_){}
    if(id==='pick'||id==='reply'||id==='join')return;    /* 고르는 자리(web/picks.js)와 합친 녹음의 줄(web/joinnav.js)은 제 착지가 있다 */
    el=id&&document.getElementById(id);if(!el)return;
    for(d=el;d;d=d.parentElement)if(d.tagName==='DETAILS')d.open=true;
    el.scrollIntoView({block:/^t\d+$/.test(id)?'center':'start'});
  }
  window.addEventListener('hashchange',land);
  document.addEventListener('DOMContentLoaded',land);
  /* 같은 링크를 다시 누르면 hashchange 가 안 온다 */
  document.addEventListener('click',function(e){
    if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
    var a=e.target&&e.target.closest?e.target.closest('a[href^="#"]'):null;
    if(a&&a.hash&&a.hash===location.hash){e.preventDefault();land()}
  });
})();
