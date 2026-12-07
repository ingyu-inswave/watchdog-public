(function(){
  /* 한 번 쓰는 쿼리를 주소에서 지운다 — 남기면 새로고침마다 같은 알림이 다시 선다.
     added=(빠른 등록 토스트)는 어느 화면이든, launched=(띄운 뒤 토스트)·look=(띄우지 않은 까닭 한 줄, 이슈 #1487 결정 10·19)는
     그 값을 읽는 이슈 상세에서만 지운다(다른 화면의 같은 이름 쿼리는 건드리지 않는다). rq=(요건 조작 뒤 알림, 이슈 #1556)와
     repoed=·repoed_kind=(저장소를 바꾸고 왔다는 알림, 이슈 #20028)도 이슈 상세에서만. */
  if(!history.replaceState)return;
  var u=new URL(location.href),hit=false;
  var keys=['added'];
  if(/\/issues\/\d+$/.test(u.pathname))keys.push('launched','look','rq','repoed','repoed_kind');
  /* /keys 의 「저장했다」 한 줄(이슈 #2345 판단 42) — 다시 저장하거나 떠나면 사라진다 */
  if(/\/keys$/.test(u.pathname))keys.push('saved','chg','n');
  keys.forEach(function(k){if(u.searchParams.has(k)){u.searchParams.delete(k);hit=true}});
  if(hit)history.replaceState(null,'',u);
})();
