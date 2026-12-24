
(function(){
  var WDB=window.WD_BASE||'';
  /* 앱 경로(접두 뗀) — `back` 같은 서버가 다시 접두를 붙이는 값에 실린다 */
  function ap(p){return WDB&&p.indexOf(WDB+'/')===0?p.slice(WDB.length):p;}
  var box=document.querySelector('[data-peek]');
  if(!box)return;
  var data={};try{data=JSON.parse(box.textContent)}catch(_){return}
  var pop=null,opener=null;
  function close(refocus){
    if(!pop)return;
    pop.remove();pop=null;
    if(refocus&&opener&&document.contains(opener))opener.focus({preventScroll:true});
  }
  document.addEventListener('click',function(e){
    var a=e.target.closest?e.target.closest('[data-slot]'):null;
    if(!a){if(!pop||!pop.contains(e.target))close(false);return}      /* 창 안 누름은 닫지 않는다 — 「삭제」가 못 지운 까닭을 여기 말한다 */
    /* 같은 포인터가 끌다 놓은 click 은 caldrag.js(google 플러그인)의 swallowNextClick() 이
       소스에서 이미 삼켜 여기까지 안 온다 — click 은 pointerup 리스너가
       전부 끝난 뒤 뜨는데, 그때는 cleanup() 이 벗긴 .dragging 이 이미 없어
       이 검사로는 그 click 을 못 본다(수문장이 아니다). 여기 남기는 건
       진짜 동시(멀티터치, 다른 포인터가 아직 끄는 중) 같은 드문 경우만
       걸러내는 보조 그물이다. */
    if(document.querySelector('.dragging'))return;
    var d=data[a.dataset.slot];if(!d)return;
    e.preventDefault();close();
    pop=document.createElement('div');
    pop.className='card peek';
    var t=document.createElement('b');t.textContent=d.title;
    var w=document.createElement('p');w.className='muted';
    w.textContent=d.allday?'종일':
      (d.start_at||'').slice(11,16)+' ~ '+(d.end_at||'').slice(11,16);
    pop.appendChild(t);pop.appendChild(w);
    if(d.location){var l=document.createElement('p');l.textContent=d.location;
      pop.appendChild(l)}
    var row=document.createElement('p');
    var ed=document.createElement('a'),href=a.getAttribute('href')||'';
    if(ap(href).indexOf(/*app*/'/calendar/event/')===0)
      href+=(href.indexOf('?')<0?'?':'&')+'back='+encodeURIComponent(ap(location.pathname)+location.search);
    ed.href=href;
    /* **[열기]로 부른다**(독립 리뷰 I5) — 실제로 하는 일은 이슈 상세를 여는
       것뿐이라(이 버튼엔 편집 폼이 없다), '편집'이라고 적으면 눌러도 아무
       것도 안 바뀌는 화면에서 사용자가 자기 손짓을 의심한다. 진짜 제목·본문
       편집은 stage 3 몫 — push 가 "이동"과 "제목 변경"을 구분하게 고쳐야
       하는데(리뷰 I-2 의 --title 생략 결정과 맞물린다), 지금은 안 한다. */
    ed.textContent='열기';row.appendChild(ed);
    if(d.owned){
      var del=document.createElement('a');del.href='#';del.textContent=' 삭제';
      /* 못 지웠으면 까닭을 창 안에 말한다(이슈 #20680) — 말이 없으면 지워진 줄 안다 */
      var said=function(why){
        why='지우지 못했다 — '+why;
        if(!pop||!pop.contains(del)){alert(why);return}      /* 그새 창이 닫혔다(스크롤) */
        var p=pop.querySelector('[data-peek-err]');
        if(!p){p=document.createElement('p');p.setAttribute('role','alert');p.setAttribute('data-peek-err','');
          p.style.color='var(--danger)';pop.appendChild(p)}
        p.textContent=why};
      del.onclick=function(ev){ev.preventDefault();
        /* **되돌릴 수 없는 쪽엔 확인을 둔다**(독립 리뷰 I3) — [열기]
           바로 옆(몇 픽셀 차)이라 오탭 하나가 로컬에서 즉시 지우고,
           C1 이 고쳐진 지금은 5분 안에 구글·폰에서도 사라진다. 이
           저장소의 다른 파괴적 동작(memos·meetings·issues 등 11곳)이
           전부 confirm 을 두는 것과 같은 자리 — 여기만 빠져 있었다. */
        if(!confirm('이 일정을 삭제할까요? 되돌릴 수 없습니다'))return;
        var tok=(document.querySelector('[data-token]')||{dataset:{}})
                 .dataset.token||'';
        fetch(WDB+'/calendar/event/'+encodeURIComponent(a.dataset.slot)+'/delete',
          {method:'POST',headers:{'Content-Type':
           'application/x-www-form-urlencoded','X-Watchdog-Token':tok},
           body:'token='+encodeURIComponent(tok)})
          .then(function(r){return r.text().then(function(x){x=x.trim();
            if(r.ok&&x==='ok'){location.reload();return}
            /* 까닭은 평문 한 줄이다 — 쪽(HTML)이 오면 상태 번호로 말한다 */
            said(x&&x.charAt(0)!=='<'&&x.length<200?x:'서버가 '+r.status+' 로 답했다')})},
            function(){said('서버에 닿지 못했다')});
      };row.appendChild(del);
    }
    if(d.issue_id){var i=document.createElement('a');
      /* 지금 보기로 돌아온다(위 일정 상세 링크와 같은 값) — 맨 `/plan` 은 기억한 보기라 간트로 떨어질 수 있다(#2348 판 3) */
      i.href=WDB+'/issues/'+encodeURIComponent(d.issue_id)+'?back='+encodeURIComponent(ap(location.pathname)+location.search);
      i.textContent=' 이슈로';
      row.appendChild(i)}
    pop.appendChild(row);
    var r=a.getBoundingClientRect();
    pop.style.position='fixed';pop.style.zIndex='40';
    pop.style.left=Math.min(window.innerWidth-240,r.left)+'px';
    pop.style.top=Math.min(window.innerHeight-160,r.bottom+4)+'px';
    pop.style.width='220px';
    document.body.appendChild(pop);
    opener=a;
    /* 키보드로 눌렀으면(detail 0) 창의 첫 항목으로 — 스크롤하면 창이 닫히므로 preventScroll(#780 3h) */
    if(e.detail===0){var f=pop.querySelector('a[href],button');if(f)f.focus({preventScroll:true});}
    pop.addEventListener('keydown',function(ev){
      if(ev.key==='Escape'){ev.preventDefault();close(true);return;}
      if(ev.key!=='Tab')return;
      var fs=pop.querySelectorAll('a[href],button');if(!fs.length)return;
      if(!ev.shiftKey&&document.activeElement===fs[fs.length-1])close(true);   /* 기본 동작 → 연 요소의 다음 */
      else if(ev.shiftKey&&document.activeElement===fs[0]){ev.preventDefault();close(true);}
    });
  });
  window.addEventListener('scroll',function(){close(false);},true);
  var WRITE='input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]),textarea,select,[contenteditable]';
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||!pop||e.defaultPrevented)return;
    var t=document.activeElement;
    if(t&&t.closest&&t.closest(WRITE))return;
    e.preventDefault();close(true);
  });
})();
