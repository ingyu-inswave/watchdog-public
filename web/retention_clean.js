/* 보관 현황 비우기 화면(이슈 #20485 6-2, retention_clean_page.py) — 목록 칸과 확인 화면 첫 초점.
   목록: 칸을 끄면 그 줄을 흐리게·줄 긋고, 요약·제목·단추의 개수(`[data-rc-n]`)·크기(`[data-rc-size]`)와 디스크 뒤 글
   (`[data-rc-disk]`)을 다시 짓고, 「지우기 확인으로」 폼의 숨은 `skip` 에 끈 줄 번호(`data-i`)를 쉼표로 넣는다.
   크기 꼴은 `retention.fmt_bytes`(십진, 한 자리 — 반올림 동률은 파이썬처럼 짝수 쪽), 사용률은 `retention.disk_after`·`df_rows` 와
   같은 올림, 디스크 글은 `retention.disk_text`·`disk_change_text(…, estimate=True)` 꼴이다 — 셋 중 하나를 바꾸면 여기도 바꾼다.
   스크립트가 없으면 칸이 모두 켠 채로 확인 화면에 간다(숨은 `skip` 은 빈 값).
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
      var u=Math.max(used-bytes,0),a=avail+bytes,pct=(u+a)?Math.ceil(u*100/(u+a)):0;
      e.textContent=e.getAttribute('data-before')+'에서 '+disk(pct,a)+'으로(예상)';
    });
    each('form[data-rc-goform] input[name="skip"]',function(e){e.value=off.join(',')});
    each('[data-rc-go]',function(e){e.disabled=n===0});
  }
  list.addEventListener('change',function(e){if(e.target&&e.target.type==='checkbox')sync()});
  /* 뒤로 와서 브라우저가 칸 상태를 되살린 경우에도 수가 칸과 맞게 */
  window.addEventListener('pageshow',sync);
  sync();
})();
