(function(){
  /* 뜬 채 모델을 못 바꾸는 구동기의 대화(이슈 #20632) — 받는 세션의 조각이 `data-noswap="1"` 이면 ⋮ 의 모델 줄은 값만 보이고 누름이 없다.
     이름은 「모델」이고 글이 흐리며 올림·눌림 바탕과 초점이 없다. 꼴을 여기서 입히는 것은 안 실은 관제소의 CSS 를 그대로 두기 위해서다.
     모델 시트(`web/talkmenu.js`)는 Claude 모델 셋을 박아 들고 있어 그 세션에는 열리면 안 된다. 구동기 플러그인을 실은 관제소의 대화 면만
     싣는다. `web/talkmenu.js` 뒤에 실려 같은 사건의 듣개 가운데 뒤에 돈다(줄을 고쳐 놓은 다음이다). 바닥 모델 글은 서버가 단추 없이 그린다 */
  var root = document.getElementById('sessionchat');
  if (!root || !root.querySelector) return;
  var ROW = '#tk-menu [data-act=model]', name = '';       /* name — 값만 보이기 전 줄의 이름 */
  function no(){ var f = root.querySelector('.sc-frag'); return !!f && f.getAttribute('data-noswap') === '1'; }
  function dress(row, on){
    var l = row.querySelector('.l');
    if (on === (row.getAttribute('data-value') === '1')) return;
    if (on) { row.setAttribute('data-value', '1'); row.setAttribute('tabindex', '-1'); }
    else { row.removeAttribute('data-value'); row.removeAttribute('tabindex'); }
    row.style.color = on ? 'var(--muted)' : '';
    row.style.pointerEvents = on ? 'none' : '';
    if (l) { if (on) name = l.textContent; l.textContent = on ? '모델' : name; }
  }
  function paint(){
    var row = root.querySelector(ROW), off = no();
    if (row) dress(row, off);
    if (!off) return;                                /* 바꿀 수 있는 세션 — 나머지는 talkmenu.js 가 되살린다 */
    if (row) row.setAttribute('aria-disabled', 'true');
    if (document.querySelector('[data-tm=m]') && root.tkMenu) root.tkMenu.close();    /* 열어 둔 채 받는 세션이 바뀐 모델 시트 */
  }
  root.addEventListener('click', function(e){
    var b = e.target && e.target.closest ? e.target.closest('[data-act=model]') : null;
    if (b && no()) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  root.addEventListener('tk:state', paint);
  [].forEach.call(root.querySelectorAll('[data-d=menu], .tk-dmore, .tk-hmore'), function(b){ b.addEventListener('click', paint); });
})();
