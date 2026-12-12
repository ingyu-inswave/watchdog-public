// 「이 주소는 예비 길이다 — 평소에는 도메인으로 연다」 줄(이슈 #20149, `ui.domain_note`) — 직접 주소로 연 화면과 한 창 여러 칸 셸의 머리에 선다.
// 닫기는 없다(이슈 #20219): 줄은 늘 서고, 이 파일은 링크만 짓는다.
// 링크는 누르는 때 지금 주소(경로·질의·조각)로 다시 짓는다 — 셸은 앞 칸이 바뀔 때마다, 목록은 거를 때마다 주소가 바뀐다.
// 셸 질의 `desk=` 는 뺀다(그 창이 셸인지는 도메인에서 다시 정한다). `pointerdown` 은 가운데 누르기와 「링크 주소 복사」 몫, `click` 은 글쇠 몫이다.
(function(){
  function here(d){
    var b=window.WD_BASE||'', p=location.pathname;
    if(b&&(p===b||p.indexOf(b+'/')===0))p=p.slice(b.length)||'/';
    var q=location.search.slice(1).split('&').filter(function(s){ return s&&!/^desk(=|$)/.test(s); }).join('&');
    return d+p+(q?'?'+q:'')+location.hash;
  }
  function aim(e){
    var a=e.target.closest&&e.target.closest('a[data-dn-open]');
    if(a)a.href=here(a.getAttribute('data-dn-open'));
  }
  document.addEventListener('pointerdown', aim, true);
  document.addEventListener('click', aim, true);
})();
