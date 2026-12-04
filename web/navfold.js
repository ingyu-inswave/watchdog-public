(function(){
  var b=document.querySelector('.dfold');if(!b)return;
  /* 이름표는 지금 접힘을 따른다 — 부트(navfold_boot.js)가 접어 둔 채 열려도, 집중 보기(keys.js z)가 접어도 맞게 */
  function label(){b.setAttribute('aria-label',document.documentElement.classList.contains('navfold')?'메뉴 펼치기':'메뉴 접기');}
  /* 손잡이와 단축키 b(keys.js, 이슈 #1179)가 같은 토글을 쓴다 — 저장도 한 자리 */
  function toggle(){
    var on=document.documentElement.classList.toggle('navfold');
    try{if(on)localStorage.setItem('wd.navfold','1');else localStorage.removeItem('wd.navfold');}catch(e){}
    label();
  }
  b.addEventListener('click',toggle);
  label();
  window._navfold={toggle:toggle,label:label};
})();
