
(function(){
  var KEY='wd.recent',MAX=8,SHOW=2;
  var top=document.querySelector('.top');if(!top)return;
  var u=new URL(location.href);u.searchParams.delete('chrome');
  /* 저장소 화면의 채운 새 이슈 판(`?new=…&for=…`, 이슈 #20028)은 화면이 아니라 하던 일이다 — 칩이 맡긴 글을 다시 열지 않게 뗀다 */
  if(/\/repos$/.test(u.pathname)){u.searchParams.delete('new');u.searchParams.delete('for');}
  var here=u.pathname+u.search;
  var h1=top.querySelector('h1');
  var raw=top.getAttribute('data-recent')||(h1?h1.textContent:'');
  /* **자르기는 한 번, 저장 전에.** 아래 겹침 필터가 저장된 `t` 와 견주는데,
     저장은 잘린 값이고 비교는 안 잘린 값이면 24자를 넘는 이름이 영영 안 겹친다
     (실측: `ClusterSseEmitterService.java` 가 정확히 그 자리였다 — 저장은
     `ClusterSseEmitterService`). */
  function short(s){return s.replace(/\s+/g,' ').trim().slice(0,24);}
  var name=short(raw);
  var list=[];
  try{list=JSON.parse(localStorage.getItem(KEY)||'[]');}catch(e){list=[];}
  if(!Array.isArray(list))list=[];
  /* 이름으로도 겹침을 뺀다 — 칩에 보이는 것은 이름뿐이라 **같은 이름 둘은
     사용자에게 같은 칩이다**. URL 만 보면 `/code` 히트가 실어 주는 `?q=` 때문에
     같은 파일 방문이 이름이 똑같은 칩 둘로 선다(독립 리뷰 I-3, 이슈 #390 보정 2 가
     `/code` 에서 고친 바로 그 상태를 blob 화면에서 되살렸다). `/code` 칩은 이름이
     `코드 · <질의>` 로 갈리므로 질의가 다르면 그대로 둘 다 남는다. */
  /* 옛 「지금」 칩(`/`)은 버린다 — 「지금」은 이슈 화면으로 합쳤고 `/` 는 첫 화면으로 302 하는 들머리다(#20145 판 2) */
  list=list.filter(function(x){return x&&typeof x.p==='string'&&typeof x.t==='string'
                                      &&x.p!==here&&x.t!==name&&x.t!=='지금';});
  var show=list.filter(function(x){return x.p.split('?')[0]!==location.pathname;}).slice(0,SHOW);
  if(show.length){
    var wrap=document.createElement('span');wrap.className='recents';
    /* 칩 앞 「최근」 글(이슈 #2308) — 폰은 이 묶음째 CSS 가 걷고 메뉴 시트 「최근」 줄이 대신한다(web/sheet.js). 첫 칩과 한 묶음(`.rfirst`)이라
       자리가 모자라 첫 칩이 빠지면 글도 함께 빠진다(이슈 #20441) */
    var first=document.createElement('span');first.className='rfirst';
    var lb=document.createElement('span');lb.className='rlbl';lb.textContent='최근';first.appendChild(lb);
    var units=show.map(function(x,i){
      var a=document.createElement('a');a.className='rchip';a.href=x.p;
      a.textContent=x.t;a.title='최근 화면: '+x.t;
      if(i){wrap.appendChild(a);return a;}
      first.appendChild(a);wrap.appendChild(first);return first;
    });
    top.appendChild(wrap);
    /* 자리가 모자라 CSS 가 둘째 줄로 내려 감춘 칩(shell.css `.recents`)은 키보드와 읽기 프로그램에서도 뺀다 — 폭이 바뀔 때마다 다시 본다 */
    if(window.ResizeObserver)new ResizeObserver(function(){
      var y=wrap.getBoundingClientRect().bottom;
      units.forEach(function(e){e.inert=e.getBoundingClientRect().top>=y;});
    }).observe(wrap);
  }
  if(name){list.unshift({p:here,t:name});}
  try{localStorage.setItem(KEY,JSON.stringify(list.slice(0,MAX)));}catch(e){}
  /* 문서를 안 바꾸고 보는 것이 바뀌는 화면(「이슈 둘레」, 이슈 #20806) — 이 문서의 줄을 지금 주소와 이름으로 고친다. 옮긴 만큼 줄이 늘지 않는다 */
  window.wdRecentMoved=function(name){
    var now=location.pathname+location.search,t=short(name),xs;
    try{
      xs=JSON.parse(localStorage.getItem(KEY)||'[]');
      xs=xs.filter(function(x){return x&&x.p!==here&&x.p!==now&&x.t!==t;});
      xs.unshift({p:now,t:t});
      localStorage.setItem(KEY,JSON.stringify(xs.slice(0,MAX)));
    }catch(e){}
    here=now;
  };
})();
