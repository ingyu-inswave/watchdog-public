/* 팀 모드 메뉴(이슈 #1346 설계 · #1350 구현) — 팀 모드 화면에만 실린다(`ui.TEAM_MENU_JS_URL`).
   ① 레일의 「도구 모두」 단추: 누르면 펼치고 접는다. 펼침은 이 브라우저에 하나로 기억한다(`wd.navtools` — 부트
      `team_boot.js` 가 첫 그리기 전에 `html.navtools` 로 되살린다, 결정 2). 레일을 접은 상태에서 누르면 레일 접기를
      풀고 펼친다 — 두 기억(`wd.navfold`·`wd.navtools`)이 함께 바뀐다(결정 44).
   ② `/keys` 의 「도구 모두」(`details.kfold`, 결정 45): 주소 조각이 그 안 칸을 가리키면 펼친다(저장 오류는 서버가
      `open` 으로 그린다).
   팀 표식(`html.team`)도 개인 접힌 메뉴 표식(`html.mine`, 이슈 #1647)도 없으면 아무것도 안 한다. */
(function(){
  var H=document.documentElement;
  if(!H.classList.contains('team')&&!H.classList.contains('mine'))return;
  var b=document.querySelector('aside.drawer .dtools');
  function sync(){
    if(!b)return;
    /* 접힌 레일은 펼침 기억과 상관없이 안이 닫힌 꼴이다(team.css) — 읽는 이름도 그것을 따른다 */
    var on=H.classList.contains('navtools')&&!H.classList.contains('navfold');
    b.setAttribute('aria-expanded',on?'true':'false');
    b.title=H.classList.contains('navfold')?'도구 모두 — 누르면 레일을 펴고 펼친다':(on?'도구 모두 접기':'도구 모두 펼치기');
  }
  function set(on){
    H.classList.toggle('navtools',on);
    try{if(on)localStorage.setItem('wd.navtools','1');else localStorage.removeItem('wd.navtools');}catch(e){}
    sync();
  }
  if(b){
    b.addEventListener('click',function(){
      if(H.classList.contains('navfold')){
        if(window._navfold)window._navfold.toggle();
        else{H.classList.remove('navfold');try{localStorage.removeItem('wd.navfold');}catch(e){}}
        set(true);
        return;
      }
      set(!H.classList.contains('navtools'));
    });
    sync();
    /* 레일 접기는 손잡이·단축키 b·집중 보기 z 가 바꾼다 — 이름표가 따라오게 html 클래스를 본다 */
    if(window.MutationObserver)new MutationObserver(sync).observe(H,{attributes:true,attributeFilter:['class']});
  }
  function hashOpen(){
    var id='';
    try{id=decodeURIComponent(location.hash.slice(1));}catch(e){return;}
    if(!id)return;
    var t=document.getElementById(id);
    var d=t&&t.closest&&t.closest('details.kfold');
    if(d)d.open=true;
  }
  hashOpen();
  window.addEventListener('hashchange',hashOpen);
})();
