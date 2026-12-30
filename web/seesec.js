/* 결정 카드의 「볼 것」을 제자리에서 펼쳐 읽는다(이슈 #20839) — 이슈 본문의 한 절을 가리키는 볼 것(`decisions._see_section`)은 링크가 아니라
   접이(`details[data-dsx]`)다. 펼치면 그 절의 글만 받아(`GET /issues/<번호>/sec?at=`) 안의 `.dsx-in` 에 넣는다. 카드를 떠나지 않아 고른 답과
   쓰던 글이 그대로다. 글 끝의 「접기」 한 번이면 접고 「볼 것」 줄로 돌아온다.
   - 펼칠 때마다 새로 받는다 — 결정을 올린 뒤 본문이 바뀌었으면 지금 글이고, 절이 없어졌으면 서버가 그렇게 말한다.
   - 펼친 동안 화면이 스스로 다시 읽지 않는다(`data-fresh-hold`, web/fresh.js). 읽던 글이 접히지 않게.
   대화 카드는 뒤에서 새로 그려져도 보던 장을 그대로 두므로(web/deccard.js `adopt`) 따로 되살리지 않는다. */
(function(){
  'use strict';
  var D=document;
  function say(box,text){
    var p=D.createElement('p');p.className='meta';p.setAttribute('role','status');p.textContent=text;
    box.textContent='';box.appendChild(p);
  }
  function read(d){
    var box=d.querySelector('.dsx-in'),shut=d.querySelector('[data-dsx-shut]'),n=d.__n=(d.__n||0)+1;
    if(shut)shut.hidden=false;
    if(!box.firstChild)say(box,'읽는 중');      /* 앞서 받은 글이 있으면 새 글이 올 때까지 그것을 보인다 */
    fetch(d.getAttribute('data-dsx'),{cache:'no-store'}).then(function(r){
      var K=window.wdKeep;
      if(r.redirected&&K&&K.pure&&K.pure.away(r.url))throw new Error('login');      /* 로그인이 풀려 로그인 화면이 왔다 — 카드 안에 넣지 않는다 */
      if(r.status===404)return null;
      if(!r.ok)throw new Error(r.status);
      return r.text();
    }).then(function(h){
      if(d.__n!==n)return;
      if(h===null)say(box,'이 이슈가 없다. 지워졌거나 다른 곳으로 옮겨졌다.');
      else if(box.__h!==h||!box.querySelector('.dsx-t,.dsx-gone')){box.innerHTML=h;}
      box.__h=h;
    }).catch(function(){
      if(d.__n===n&&!box.querySelector('.dsx-t'))say(box,'글을 받지 못했다. 접었다 다시 펼치면 새로 받는다.');
    });
  }
  D.addEventListener('toggle',function(e){
    var d=e.target;
    if(!d||!d.matches||!d.matches('details[data-dsx]'))return;
    if(d.open){d.setAttribute('data-fresh-hold','');read(d);}
    else{d.removeAttribute('data-fresh-hold');d.__n=(d.__n||0)+1;}
  },true);
  D.addEventListener('click',function(e){
    var b=e.target&&e.target.closest?e.target.closest('[data-dsx-shut]'):null,d=b&&b.closest('details[data-dsx]');
    if(!d)return;
    e.preventDefault();
    d.open=false;
    var s=d.querySelector('summary');
    s.focus({preventScroll:true});
    s.scrollIntoView({block:'nearest'});
  });
})();
