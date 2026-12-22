/* 설정 화면(`/settings`, 이슈 #2310 판 2) — 바뀐 칸을 세어 저장 줄(`.set-bar`)에 보이고, 제출할 때 바뀐 칸 이름을 싣는다.
   필터(`web/settingsfind.js`, 이슈 #20485 6-1)가 가린 칸도 세고 보내며, 저장 전 칸이 있으면 떠나기 전에 묻는다.
   스크립트가 없으면 셈 글과 되돌리기가 안 서고 폼 전체가 저장된다(`settings_page.handle_save` 의 종전 길).
   팀에 이어진 콘솔(뿌리 `data-t`, 이슈 #20575)에서는 바꾼 칸이 없으면 「저장」을 끄고, 갈아 끼운 칸 줄을 `wdSetBar.scan()` 으로 다시 읽는다
   (`web/teamset.js`). 잠긴 칸은 `data-set` 이 없어 세지 않는다.
   「저장 전」은 서버가 그린 값(defaultValue·defaultChecked·defaultSelected)과 견준 것이라 원래대로 돌린 칸은 빠진다. */
(function(){
  var form=document.querySelector('.set-form');
  if(!form)return;
  var SHOWN=2;                                   /* 저장 줄에 늘 보이는 항목 수 — 나머지는 「외 N」 */
  var bar=form.querySelector('.set-bar'),num=bar.querySelector('.set-n'),list=bar.querySelector('.set-list'),
      more=bar.querySelector('.set-more'),note=bar.querySelector('.set-note'),undo=bar.querySelector('.set-undo');
  var rows=[];
  function scan(){
    rows=[].map.call(form.querySelectorAll('[data-set]'),function(r){
      return {name:r.getAttribute('data-set'),el:r.querySelector('select')||r.querySelector('input'),
              label:name(r.querySelector('label')),was:r.querySelector('.set-was'),
              own:r.querySelector('[data-ts=own]'),                          /* 「이 값을 내 값으로」 — 저장 전에 고친 칸에서는 감춘다 */
              team:r.hasAttribute('data-tv'),                                /* 팀 값이 있는 칸(관리자) — 저장은 내 값만 바꾼다 */
              unit:(r.querySelector('.set-unit')||{}).textContent||''};      /* 수 칸의 단위(이슈 #20252) — 「전 값 30건」 */
    });
  }
  scan();
  /* 저장이 거절한 수 칸(이슈 #20252) — 서버가 적은 글을 값에, 저장값을 `data-base` 에 그렸다. 전 값을 저장값으로 돌려놓아 이 칸이
     바뀐 칸으로 서게 한다(그래야 고쳐 다시 저장할 때 `_changed` 에 실린다). value 를 다시 넣어 defaultValue 바꿈이 칸 글을 덮지 않게 한다 */
  rows.forEach(function(r){
    var el=r.el;
    if(!el||!el.hasAttribute('data-base'))return;
    var t=el.value;el.defaultValue=el.getAttribute('data-base');el.value=t;
  });
  /* 칸 이름 — 이름 옆 수(「검색 창에 싣기」 칸의 `.set-cnt`)는 뺀다 */
  function name(l){
    var c=l.querySelector('.set-cnt'),t=l.textContent;
    return (c?t.replace(c.textContent,''):t).trim();
  }
  var open=false,sent=null,going=false,pending=0,lift=0;
  var root=form.closest&&form.closest('[data-set-root]');
  var save=root&&root.hasAttribute('data-t')?bar.querySelector('button[type=submit]'):null;
  var done=bar.getAttribute('data-done');                                      /* 저장한 뒤 돌아온 화면 — 다시 고치기 전까지 「저장했다 n건」 */
  function masked(el){return !!(el.closest&&el.closest('[data-wd-fout]'));}        /* 필터로 가린 칸 */

  /* select 에서 고른 보기의 글 — key 는 selected(지금)나 defaultSelected(서버가 그린 것). 없으면 첫 보기다 */
  function picked(el,key){
    var op=el.options,hit=op[0];
    for(var i=0;i<op.length;i++)if(op[i][key])hit=op[i];
    return hit?hit.textContent:'';
  }
  /* 칸 하나의 전 값과 지금 값(보이는 글). 안 바뀌었으면 null. 비밀값은 글자를 내지 않는다 */
  function diff(el){
    var a,b;
    if(el.tagName==='SELECT'){a=picked(el,'defaultSelected');b=picked(el,'selected');}
    else if(el.type==='checkbox'){a=el.defaultChecked?'켬':'끔';b=el.checked?'켬':'끔';}
    else{
      a=(el.defaultValue||'').trim();b=el.value.trim();      /* 서버가 앞뒤 빈칸을 뗀다 */
      if(el.type==='password')return b?{secret:true}:null;
      if(a===b)return null;
      return {a:a||'빈 값',b:b||'빈 값'};
    }
    return a===b?null:{a:a,b:b};
  }
  /* 「30% 에서 40% 로」·「켬에서 끔으로」의 뒷말 — 한글 뒤에는 붙이고 받침(ㄹ 빼고)이 있으면 「으로」 */
  function josa(s,to){
    var c=s.charCodeAt(s.length-1)-0xAC00,ko=c>=0&&c<11172,f=ko?c%28:0;
    return (ko?'':' ')+(to?(f&&f!==8?'으로':'로'):'에서');
  }
  function changed(){
    return rows.map(function(r){
      var d=diff(r.el);
      if(d&&r.unit&&!d.secret){if(d.a!=='빈 값')d.a+=r.unit;if(d.b!=='빈 값')d.b+=r.unit;}
      return {row:r,d:d};
    }).filter(function(x){return x.d;});
  }

  function go(el){
    if(masked(el)&&window.wdSetFind)window.wdSetFind.show(el.closest('[data-set]'));     /* 가린 칸으로 가려면 그 칸은 보여야 한다 */
    el.scrollIntoView({block:'center'});
    el.focus({preventScroll:true});
  }
  /* 항목 한 줄 — 이름 · 전 값 · 「에서」 · 새 값을 따로 둔다. 좁으면 전 값, 이름, 새 값 차례로 준다(web/settings.css) */
  function item(x){
    var li=document.createElement('li'),b=document.createElement('button'),d=x.d;
    function part(cls,text,n){
      var s=document.createElement('span');
      s.className=cls+(n>6?' set-long':'');s.textContent=text;b.appendChild(s);
    }
    b.type='button';b.className='set-to';
    part('set-to-n',x.row.label,x.row.label.length);
    if(d.secret)part('set-to-b',' 새 값');
    else{
      part('set-to-a',' '+d.a,d.a.length);
      part('set-to-m',josa(d.a)+' ');
      part('set-to-b',d.b+josa(d.b,true));
    }
    li.appendChild(b);
    b.addEventListener('click',function(){go(x.row.el);});
    return li;
  }
  function fold(){
    var li=list.children,n=li.length;
    for(var i=0;i<n;i++)li[i].hidden=!open&&i>=SHOWN;
    more.hidden=n<=SHOWN;
    more.textContent=open?'접기':'외 '+(n-SHOWN);
    more.setAttribute('aria-expanded',open?'true':'false');
    place();
  }
  /* 떠 있는 ＋ 가 저장 줄과 겹치면 그 위로 8px 띄운다(판단 49) — 줄이 제자리에 선 동안은 안 비킨다. 잰 값은 `--set-lift`(web/settings.css) */
  function place(){
    var n=list.children.length,fab=document.querySelector('.fab'),main=fab&&fab.querySelector('.fabmain'),up=0;
    if(n&&main&&main.offsetHeight){
      var b=bar.getBoundingClientRect(),f=fab.getBoundingClientRect(),foot=f.bottom+lift,side=main.getBoundingClientRect();
      if(side.right>b.left&&side.left<b.right&&foot+8>b.top&&foot-main.offsetHeight-8<b.bottom)up=Math.round(foot+8-b.top);
    }
    if(up!==lift){lift=up;document.documentElement.style.setProperty('--set-lift',up+'px');}
    /* 붙은 줄(과 그 위로 비킨 ＋)이 차지하는 바닥 — 칸의 `scroll-margin-bottom` 이 읽는다(자판·Tab 으로 닿은 칸과 그 아래 「저장 전」 한 줄이
       저장 줄 뒤에 숨지 않게) */
    (root||form).style.setProperty('--set-pad',n?bar.offsetHeight+(parseFloat(window.getComputedStyle(bar).bottom)||0)+(up?64:36)+'px':'0px');
  }
  window.addEventListener('scroll',function(){if(pending)place();},{passive:true});
  window.addEventListener('resize',function(){if(pending)place();});
  function count(){
    var ch=changed(),n=ch.length,off=ch.filter(function(x){return masked(x.row.el);}).length;
    pending=n;
    rows.forEach(function(r){r.was.hidden=true;r.was.textContent='';if(r.own)r.own.hidden=false;});
    list.textContent='';
    ch.forEach(function(x){
      x.row.was.textContent=(x.d.secret?'저장 전 — 새 값을 넣었다':'저장 전 — 전 값 '+x.d.a)
        +(x.row.name.indexOf('search_find_')?'':' · 저장하면 검색 창'+(x.row.el.checked?'에 실린다':'에서 빠진다'))
        +(x.row.team?' · 내 값만 바뀐다':'');
      if(x.row.own)x.row.own.hidden=true;
      x.row.was.hidden=false;
      list.appendChild(item(x));
    });
    if(n)done=null;
    if(save)save.disabled=!n;
    var t=n?'저장 전 '+n+'건'+(off?' · 필터로 가린 '+off+'건 포함':''):done?'저장했다 '+done+'건':'저장 전 없음';
    if(num.textContent!==t)num.textContent=t;      /* role=status — 수가 바뀔 때만 읽는다 */
    if(n<=SHOWN)open=false;
    list.hidden=note.hidden=undo.hidden=!n;
    bar.classList.toggle('on',n>0);bar.classList.toggle('set-off',off>0);
    fold();
    return n;
  }

  function edited(e){
    /* 첫 글자에 줄이 바닥에 붙으면서 고치던 칸을 덮을 수 있다 — 가려졌을 때만 굴린다 */
    if(count()&&e.target&&e.target.scrollIntoView)e.target.scrollIntoView({block:'nearest'});
  }
  /* `change` 는 안 듣는다 — 글 칸을 떠나는 누름(mousedown) 중에 나서, 줄을 다시 그리거나 굴리면 그 누름이 빗나간다 */
  form.addEventListener('input',edited);
  more.addEventListener('click',function(){open=!open;fold();});
  undo.addEventListener('click',function(){
    form.reset();count();
    bar.focus({preventScroll:true});               /* 누른 단추가 사라진다 — 초점을 문서 처음으로 잃지 않게 */
  });
  form.addEventListener('submit',function(){
    if(!sent){sent=document.createElement('input');sent.type='hidden';sent.name='_changed';form.appendChild(sent);}
    /* 빈 값은 서버가 안 실린 것으로 읽어 전체 저장이 된다 — 바뀐 것이 없으면 쉼표 하나 */
    going=true;
    var st=window.wdSetFind&&window.wdSetFind.state(),fq=form.querySelector('input[name=_fq]'),fc=form.querySelector('input[name=_fc]'),ft=form.querySelector('input[name=_ft]');
    if(st&&fq)fq.value=st.q;                         /* 저장한 뒤 같은 필터로 돌아온다(`settings_page.handle_save`) */
    if(st&&fc)fc.value=st.c?'1':'';
    if(st&&ft)ft.value=st.t?'1':'';
    sent.value=changed().map(function(x){return x.row.name;}).join(',')||',';
  });
  /* 다른 듣개가 보내기를 막았으면 떠남 물음을 도로 켠다 — 창까지 올라온 때라 폼·문서의 듣개가 다 돈 뒤다 */
  window.addEventListener('submit',function(e){if(e.target===form&&e.defaultPrevented)going=false;});
  /* 「찍은 마크가 가는 곳」(이슈 #20442) — 인박스에 담으면 「저절로 보내기까지」는 쓸 일이 없다. 감춘 칸도 폼에 남아 값은 안 바뀐다 */
  form.addEventListener('change',function(e){                                  /* 폼에서 듣는다 — 칸 줄이 갈려도 산다 */
    var to=form.querySelector('select[name=mark_to]'),quiet;
    if(!to||e.target!==to)return;
    quiet=form.querySelector('[data-set=mark_quiet],[data-at="mark.quiet"]');
    if(quiet)quiet.hidden=to.value!=='keeper';
  });
  /* 저장 전 칸을 두고 떠나면 묻는다 — 글은 브라우저가 정한다. 이 폼을 내는 중에는 막지 않는다 */
  window.addEventListener('beforeunload',function(e){if(going||!count())return;e.preventDefault();e.returnValue='';});
  window.wdSetBar=function(){if(pending)count();};     /* 필터가 바뀌었다 — 가린 수를 다시 센다 */
  window.wdSetBar.scan=function(){scan();count();};    /* 칸 줄이 갈렸다(web/teamset.js) */
  window.wdSetBar.n=function(){return pending;};
  window.addEventListener('pageshow',function(){going=false;count();});       /* 뒤로 가기로 돌아오면 브라우저가 값을 되살린 뒤다 */
  bar.querySelector('.set-msg').hidden=false;
  count();
})();
