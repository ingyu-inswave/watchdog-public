/* 새 이슈 창 갈고리(이슈 #20485 판 2 3-1, 설계서 5·7절) — 이슈 화면 세 보기와 저장소 화면의 채운 쪽이 `newissue.block` 으로 쪽 끝에 싣는다.
   쪽에는 JS 없는 길을 위해 서버가 폼(`form#new.ni`, `:target` 덮개)을 그대로 싣는다. JS 가 돌면 이 갈고리가 ① 그 폼과 가림막을 걷고
   ② 주소 `#new` 로 왔거나 해시가 `#new` 로 바뀌면 해시를 떼고 창 틀(`wdSecWin.newIssue`, web/secwin.js)에 새 이슈 창을 청한다 — 채운 쪽이면
   그 폼의 `data-ni-preset`(「저장소/이름」)을 조각 질의로 ③ 이슈 화면에서는 창이 닫힌 채 파일을 끌어 오면 창을 연다(놓은 파일은 창 틀이 건넨다).
   창 속 일(보내기·쓰던 글·알림)은 창 속 스크립트(web/newissue.js) 몫이다. */
(function(){
  'use strict';
  var W = window, D = document;
  if (W.__wdNiHook) return;
  W.__wdNiHook = 1;
  var F = D.getElementById('new'), pre = F ? F.getAttribute('data-ni-preset') : null, q = '';
  if (pre != null) {
    var i = pre.indexOf('/'), key = i < 0 ? pre : pre.slice(0, i), want = i < 0 ? '' : pre.slice(i + 1), u = [];
    if (key) u.push('new=' + encodeURIComponent(key));
    if (want) u.push('for=' + encodeURIComponent(want));
    q = u.join('&');
  }
  D.documentElement.classList.add('ni-js');
  /* 쪽 폼을 걷는다 — 창이 같은 문서에 같은 폼(같은 id)을 짓는다 */
  if (F && F.classList.contains('ni')) {
    var sc = F.nextElementSibling;
    if (sc && sc.classList.contains('ni-scrim') && sc.parentNode) sc.parentNode.removeChild(sc);
    if (F.parentNode) F.parentNode.removeChild(F);
  }
  function sw(){ var s = W.wdSecWin; return s && s.newIssue ? s : null; }
  function bare(){ return location.pathname + location.search; }
  /* 해시는 곧바로 뗀다 — 문서를 다 읽은 브라우저가 조각 `#new` 로 가며 그때 초점을 푸는 일(이슈 #20136)이 없게 */
  function takeHash(){
    if (location.hash !== '#new') return false;
    if (W.history && history.replaceState) history.replaceState(history.state, '', bare());
    return true;
  }
  var arrived = takeHash();
  function openNow(){ var s = sw(); if (s) s.newIssue({q: q, how: 'hash'}); }
  function board(){ return Array.prototype.some.call(D.querySelectorAll('form.dp'), function(f){ return f.getClientRects().length > 0; }); }
  function openFromHash(){ if (takeHash()) openNow(); }
  function boot(){
    if (arrived) openNow();
    W.addEventListener('hashchange', openFromHash);
    if (pre != null) return;
    /* 끌어 놓기로 여는 것은 이슈 목록 화면만(설계서 7절 끝 줄) */
    D.addEventListener('dragover', function(e){
      var t = e.dataTransfer && e.dataTransfer.types, s = sw();
      if (e.defaultPrevented || !t || Array.prototype.indexOf.call(t, 'Files') < 0 || !s || s.isNewOpen()) return;
      e.preventDefault();
      if (!board()) s.newIssue({how: 'drop'});
    });
    /* 결정 판이 펴져 있으면 끄는 것만으로 열지 않는다(이슈 #20600) — 파일을 그 판의 결정에 놓으러 목록 위를 지나는 길에 창이 열리면 판이
       밀려나 파일이 새 이슈로 간다. 목록에 놓았을 때 연다. 판에 놓은 것은 web/decpanel.js 가 먼저 받아 여기 안 온다 */
    D.addEventListener('drop', function(e){
      var fs = e.dataTransfer && e.dataTransfer.files, s = sw();
      if (e.defaultPrevented || !fs || !fs.length || !s || s.isNewOpen() || !board()) return;
      e.preventDefault(); e.stopPropagation();
      s.newIssue({how: 'drop', files: fs});
    });
  }
  /* 창 틀(셸 번들)은 이 갈고리보다 늦게 설 수 있다 — 문서가 다 읽힌 뒤 */
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', boot); else setTimeout(boot, 0);
})();
