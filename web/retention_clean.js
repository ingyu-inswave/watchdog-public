/* 보관 현황 비우기 화면(이슈 #20485 6-2, retention_clean_page.py) — 목록 칸과 확인 화면 첫 초점.
   목록: 칸을 끄면 그 줄을 흐리게·줄 긋고, 요약·제목·단추의 개수(`[data-rc-n]`)·크기(`[data-rc-size]`)와 디스크 뒤 글
   (`[data-rc-disk]`)을 다시 짓고, 「지우기 확인으로」 폼의 숨은 `skip` 에 끈 줄 번호(`data-i`)를 쉼표로 넣는다.
   크기 꼴은 `retention.fmt_bytes`(십진, 한 자리 — 반올림 동률은 파이썬처럼 짝수 쪽), 사용률은 `retention.disk_after`·`df_rows` 와
   같은 올림, 디스크 글은 `retention.disk_text`·`disk_change_text(…, estimate=True)` 꼴이다 — 셋 중 하나를 바꾸면 여기도 바꾼다.
   스크립트가 없으면 칸이 모두 켠 채로 확인 화면에 간다(숨은 `skip` 은 빈 값).
   사람이 고를 때만 지우는 자리(`[data-rc-hand]`, 이슈 #20846)는 거꾸로다: 모두 꺼진 채 서고 서버가 숨은 `skip` 에 모든 줄 번호를
   넣어 단추를 잠근다. 켠 줄에 `data-on` 을 주고, 모두 켜면 `skip` 은 `none`(`retention_clean.SKIP_NONE`)이다 — 빈 값은 「모두 뺌」이다.
   켠 줄이 함께 골라야 하는 줄(`data-needs`, 줄 번호)이 남으면 그 줄에 `data-need` 를 주고 단추를 잠근다.
   확인 화면: 제목(`[data-rc-first]`)에 첫 초점 — 위험 단추에 먼저 서지 않게. */
(function(){
  'use strict';
  var first=document.querySelector('[data-rc-first]');
  if(first){try{first.focus({preventScroll:true})}catch(e){first.focus()}}
  var list=document.querySelector('[data-rc-list]');
  if(!list)return;
  var UNITS=[['TB',1e12],['GB',1e9],['MB',1e6],['KB',1e3]];
  /* toFixed 는 값 그대로 반올림하고 동률만 위로 올린다 — 파이썬 `:.1f` 는 동률을 짝수 쪽으로. 한 자리 동률은 x 가 정확히
     n+0.25·n+0.75 일 때뿐이다(x*4 는 2의 거듭제곱 곱이라 정확하다) */
  function one(x){
    var q=x*4;
    if(Number.isInteger(q)&&q%2===1){var lo=Math.floor(x*10);return ((lo%2===0?lo:lo+1)/10).toFixed(1)}
    return x.toFixed(1);
  }
  function fmt(b){
    for(var i=0;i<UNITS.length;i++){if(b>=UNITS[i][1])return one(b/UNITS[i][1])+UNITS[i][0]}
    return b+'B';
  }
  function disk(pct,avail){return '사용 '+pct+'% · '+fmt(avail)+' 남음'}
  function each(sel,fn){var xs=document.querySelectorAll(sel);for(var i=0;i<xs.length;i++)fn(xs[i])}
  function nfmt(n){return String(n).replace(/\B(?=(\d{3})+(?!\d))/g,',')}
  function syncHand(){
    var rows=list.querySelectorAll('tr.rc-row'),n=0,bytes=0,off=[],on={},need={},short=false,i,r,c;
    for(i=0;i<rows.length;i++){
      r=rows[i];c=r.querySelector('input[type="checkbox"]');
      if(c&&c.checked&&!c.disabled){on[r.getAttribute('data-i')]=1;n++;bytes+=Number(r.getAttribute('data-bytes'))||0;r.setAttribute('data-on','')}
      else{off.push(r.getAttribute('data-i'));r.removeAttribute('data-on')}
    }
    for(i=0;i<rows.length;i++){
      r=rows[i];
      if(!on[r.getAttribute('data-i')])continue;
      (r.getAttribute('data-needs')||'').split(',').forEach(function(k){if(k!==''&&!on[k]){need[k]=1;short=true}});
    }
    for(i=0;i<rows.length;i++){
      if(need[rows[i].getAttribute('data-i')])rows[i].setAttribute('data-need','');
      else rows[i].removeAttribute('data-need');
    }
    each('[data-rc-disk]',function(e){
      var used=Number(e.getAttribute('data-used')),avail=Number(e.getAttribute('data-avail'));
      e.textContent=n?diskChange(e.getAttribute('data-before'),used,avail,bytes):e.getAttribute('data-none');
    });
    each('form[data-rc-goform] input[name="skip"]',function(e){e.value=off.length?off.join(','):'none'});
    each('[data-rc-go]',function(e){
      e.disabled=n===0||short;
      e.textContent=n?nfmt(n)+'개 · '+fmt(bytes)+' '+e.getAttribute('data-picked'):e.getAttribute('data-idle');
    });
    each('[data-rc-why]',function(e){e.textContent=e.getAttribute(short?'data-need':n?'data-picked':'data-idle')});
  }
  function diskChange(before,used,avail,bytes){
    var u=Math.max(used-bytes,0),a=avail+bytes,pct=(u+a)?Math.ceil(u*100/(u+a)):0;
    return before+'에서 '+disk(pct,a)+'으로(예상)';
  }
  function sync(){
    var rows=list.querySelectorAll('tr.rc-row'),n=0,bytes=0,off=[];
    for(var i=0;i<rows.length;i++){
      var r=rows[i],c=r.querySelector('input[type="checkbox"]');
      if(!c||c.checked){n++;bytes+=Number(r.getAttribute('data-bytes'))||0;r.removeAttribute('data-off')}
      else{off.push(r.getAttribute('data-i'));r.setAttribute('data-off','')}
    }
    each('[data-rc-n]',function(e){e.textContent=nfmt(n)});
    each('[data-rc-size]',function(e){e.textContent=fmt(bytes)});
    each('[data-rc-disk]',function(e){
      var used=Number(e.getAttribute('data-used')),avail=Number(e.getAttribute('data-avail'));
      if(!isFinite(used)||!isFinite(avail))return;
      e.textContent=diskChange(e.getAttribute('data-before'),used,avail,bytes);
    });
    each('form[data-rc-goform] input[name="skip"]',function(e){e.value=off.join(',')});
    each('[data-rc-go]',function(e){e.disabled=n===0});
  }
  var run=list.hasAttribute('data-rc-hand')?syncHand:sync;
  list.addEventListener('change',function(e){if(e.target&&e.target.type==='checkbox')run()});
  /* 뒤로 와서 브라우저가 칸 상태를 되살린 경우에도 수가 칸과 맞게 */
  window.addEventListener('pageshow',run);
  run();
})();
