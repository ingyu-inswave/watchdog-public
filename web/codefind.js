/* 치는 대로 거르기의 맞춤 규칙 하나(이슈 #1374 — spec 5.5, 결정 5·20·21·46). /o(`codepick.js`)와 /code 랜딩이 같이 쓴다.
   - match(q, fields, opts) → {ok, name, marks, fmarks}: 대소문자 무시 부분 일치이고 띄어 쓴 말이 모두 들어야 한다.
     번호꼴 말(`12`·`#12`)은 이름 칸의 숫자 덩이(`i1374-x` 의 1374) 가운데 하나가 그 숫자로 시작해도 맞는다 — 공용 거르기
     칸 규칙(`wdFilter.match`·`tracker.filter_match`, 이슈 #20007 판 3 판단 45)과 같은 「번호 앞자리」이고 칠하기는 `#` 를
     뗀 숫자로 한다. fields[0] 이 이름이다. 원격 줄(기본)은 이름·작성자·제목 어느 칸에서 맞아도 걸리고, `name` 은 모든 말이 이름에서
     맞았는지(정렬 앞)다. opts.local(로컬 줄)이면 모든 칸이 이름이라 말이 모두 그 칸들에서 맞아야 걸린다. 칸 사이를
     걸치는 말은 맞지 않는다. marks 는 이름 칸의 [시작, 끝] 구간, fmarks 는 칸마다의 구간이다.
   - paint(el, marks): el 의 원문 글자(처음 칠할 때 data-t 에 둔다)에 구간을 <mark> 로 칠한다. 빈 구간이면 원문으로.
   - wire(root, opts) → {apply(q), refresh(), hits()}: root 안 `[data-fgrp]` 묶음(값 local·remote)의 `[data-f]` 줄을 거른다.
     줄의 칸은 `data-f` 를 \x1f 로 가른 것이고, 칠할 원소는 줄 안 `[data-fi="<칸 번호>"]` 다. 걸린 줄을 이름 맞춤 먼저
     `[data-fhead]` 에 cap 개(칠 때 data-find-open, 아니면 data-open — 0 이면 다 머리), 나머지를 `[data-fbody]` 에 옮기고
     `[data-ffold]` 접이와 `[data-fmore]` 수를 맞춘다. 칠 때 걸린 것 없는 묶음과 칠 때가 아니면 `data-ftyping` 묶음을
     숨긴다. root 의 `[data-fhide-typing]` 은 칠 때 숨고, `[data-fempty]`(안의 `[data-fq]` 에 친 글자)는 칠 때 걸린 것이
     없을 때만 서며 그때 `[data-fhide-empty]` 가 숨는다.
     opts.input 을 주면 그 칸의 input 이벤트마다(한글 조합 중에도 — isComposing 을 보지 않는다, 결정 5) 거른다. 지연은
     칸의 data-delay(ms, 0 이면 그 자리에서). opts.onApply(hits, q) 는 거른 뒤 부른다. 칸 안 키(↑↓·Enter·Esc)는 부르는
     화면이 단다 — 그쪽이 isComposing 이면 비킨다.
     상한 둘(랜딩 「다른 브랜치」, 결정 46·83): `data-more` 줄은 안 칠 때 숨고(펼침 5 + 접이 15 밖), 묶음의 `data-find-max`
     는 칠 때 보이는 줄 수 상한이다 — 넘으면 `[data-fover]`(안의 `[data-fovern]` 에 걸린 수)가 선다. hits 는 상한 앞의
     걸린 수다.
   - landing(root): /code 랜딩(결정 23·24·58·59·60·78, 27). root 의 칸(공용 거르기 칸 `[data-wd-filter]`, 이슈 #20007 판 3)
     하나가 공용 모듈(`window.wdFilter`, web/filterbox.js — 이 스크립트 앞에 실린다)에 붙어 카드(`[data-lcard]`)마다
     wire 를 부르고, 카드 머리 `[data-lhit]`(「N개 걸림」 = 브랜치 + 파일), 걸린 것 없는 카드의 `[data-lnone]` 한 줄,
     두 카드 모두 없을 때 카드 위 `[data-lempty]` 하나(카드는 `[data-lbody]` 를 걷어 머리만)를 켜고 끈다. 친 동안
     `[data-lgrid]` 에 `data-typing` 을 달아 줄의 저장소 이름(`.lrepo`)이 선다. 위·아래는 두 카드의 보이는 줄
     (`[data-repo]`)을 화면 순서로 오가고 치면 맨 위가 골라진다. 제출(Enter — 빈 칸이어도)은 GET 폼 그대로이고 골라진 줄이
     ref 줄(`data-ref`)이면 `[data-lpick]` 에 `<키>:<ref>` 를 싣는다 — 저장소는 서버가 정한다. 골라진 줄이 파일 줄이거나
     안 친 채 위·아래로 고른 줄이면 그 줄의 주소로 간다. 파일 찾기: 카드의 `data-lfiles-q`(앱 경로)에 `&q=` 를 붙여
     root 의 data-files-delay 뒤 GET 하고, 응답 머리 X-Total 이 그 카드 파일 수, 본문이 `[data-lfiles]` 에 들어간다
     (data-files-min 자 밑이면 묻지 않고 `[data-lshort]` 가 선다, X-Pending 이면 수를 모르는 채로 둔다). 주소 `?q=`·지우기·
     Esc·칸 안 수(「브랜치 n건」 — 두 카드의 걸린 브랜치·워크트리 줄 합)·0건 줄(`[data-lempty]` 안 `[data-wd-fzero]`)은 모듈이
     하고, 여기는 「지금 받기」 폼의 `[data-lback]` 을 친 값으로 고친다. 받기 조각을 갈아 끼우면(`wd:fetch-swapped`,
     detail.el = 카드) 다시 걸러 친 값과 고른 줄을 지킨다. 거르기 칸 옆 「지금 받기」(`.lfall`, 폰, 이슈 #2310)는 한 저장소라도
     받는 중이면 꺼진 채 오고, 카드마다의 상태 읽기가 다 끝나면(`wd:fetch-done`) 켠다.
   - lists(root): 변경 화면의 「이 목록 거르기」(결정 55). root 안 `[data-lfilt]` 덩이마다 칸 `[data-lfin]` 의 input
     이벤트마다(지연 0, 조합 중에도) 덩이 안 `[data-lf]`(값 = 경로) 줄을 같은 맞춤 규칙(띄어 쓴 말 모두, 대소문자 무시)으로
     숨기고, 걸린 줄이 없는 폴더 소제목(`[data-lsect]`, 같은 부모 안에서 다음 소제목 앞까지)도 숨긴다. 친 동안
     `details[data-lfold]` 를 펼치고(비우면 처음 상태로), `[data-lfcnt]` 에 「N개 걸림」(비면 「N개」)을 적는다. 줄 안
     링크에는 친 말을 `lq=` 로 잇는다(파일·diff 화면이 그 목록으로 앞·다음을 세운다 — Task 9). */
(function(){
  var SEP='\x1f';
  function terms(q){return Array.isArray(q)?q:String(q||'').toLowerCase().split(/\s+/).filter(Boolean);}
  function marksIn(text,T){
    var low=String(text||'').toLowerCase(),m=[],out=[];
    T.forEach(function(t){var i=low.indexOf(t);while(t&&i>=0){m.push([i,i+t.length]);i=low.indexOf(t,i+t.length);}});
    m.sort(function(a,b){return a[0]-b[0]||b[1]-a[1];});
    m.forEach(function(x){var l=out[out.length-1];if(l&&x[0]<=l[1]){if(x[1]>l[1])l[1]=x[1];}else out.push([x[0],x[1]]);});
    return out;
  }
  function match(q,fields,opts){
    var T=terms(q),fs=(fields||[]).map(function(f){return String(f==null?'':f);});
    var local=!!(opts&&opts.local),names=local?fs:fs.slice(0,1);
    var nl=names.join(SEP).toLowerCase(),al=fs.join(SEP).toLowerCase(),ok=true,name=true,nums=nl.match(/\d+/g)||[];
    if(!T.length)return {ok:true,name:true,marks:[],fmarks:fs.map(function(){return [];})};
    T.forEach(function(t){
      var m=/^#?(\d+)$/.exec(t),num=!!m&&nums.some(function(d){return d.indexOf(m[1])===0;});
      if(!num&&al.indexOf(t)<0)ok=false;
      if(!num&&nl.indexOf(t)<0)name=false;
    });
    if(local&&!name)ok=false;
    var P=T.map(function(t){var m=/^#(\d+)$/.exec(t);return m?m[1]:t;});
    var fm=fs.map(function(f){return ok?marksIn(f,P):[];});
    return {ok:ok,name:ok&&name,marks:fm[0]||[],fmarks:fm};
  }
  function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
  function paint(el,marks){
    if(!el)return;
    var t=el.getAttribute('data-t');
    if(t===null){
      if(!marks||!marks.length)return;
      t=el.textContent;el.setAttribute('data-t',t);
    }
    if(!marks||!marks.length){el.textContent=t;return;}
    var out='',at=0;
    marks.forEach(function(m){out+=esc(t.slice(at,m[0]))+'<mark>'+esc(t.slice(m[0],m[1]))+'</mark>';at=m[1];});
    el.innerHTML=out+esc(t.slice(at));
  }
  function all(el,s){return [].slice.call(el.querySelectorAll(s));}
  function wire(root,opts){
    opts=opts||{};
    var groups=[],last=0,cur='';
    function refresh(){
      groups=all(root,'[data-fgrp]').map(function(g){
        return {el:g,rows:all(g,'[data-f]'),head:g.querySelector('[data-fhead]'),fold:g.querySelector('[data-ffold]'),
          body:g.querySelector('[data-fbody]'),more:g.querySelector('[data-fmore]'),cnt:g.querySelector('[data-fcnt]'),
          open:+(g.getAttribute('data-open')||0),findOpen:+(g.getAttribute('data-find-open')||0),
          findMax:+(g.getAttribute('data-find-max')||0),over:g.querySelector('[data-fover]'),
          overN:g.querySelector('[data-fovern]'),
          local:g.getAttribute('data-fgrp')==='local',typingOnly:g.hasAttribute('data-ftyping')};
      });
    }
    function apply(q){
      cur=String(q||'');
      var T=terms(cur),typing=T.length>0,hits=0;
      groups.forEach(function(g){
        var named=[],other=[];
        g.rows.forEach(function(r){
          var m=match(T,(r.getAttribute('data-f')||'').split(SEP),{local:g.local}),
              ok=m.ok&&(typing||!r.hasAttribute('data-more'));
          r.hidden=!ok;
          all(r,'[data-fi]').forEach(function(el){paint(el,m.fmarks[+el.getAttribute('data-fi')]||[]);});
          if(ok)(m.name||!typing?named:other).push(r);
        });
        var shown=named.concat(other),cap=typing?g.findOpen:g.open,hit=shown.length,
            over=typing&&g.findMax>0&&hit>g.findMax;
        if(over){shown.slice(g.findMax).forEach(function(r){r.hidden=true;});shown=shown.slice(0,g.findMax);}
        if(g.over)g.over.hidden=!over;
        if(g.overN)g.overN.textContent=String(hit);
        hits+=hit;
        if(g.head){
          shown.forEach(function(r,i){((cap&&g.body&&i>=cap)?g.body:g.head).appendChild(r);});
        }
        var rest=cap&&g.body?Math.max(0,shown.length-cap):0;
        if(g.fold)g.fold.hidden=!rest;
        if(g.more)g.more.textContent=String(rest);
        if(g.cnt)g.cnt.textContent=(typing?hit+' / ':'')+g.rows.length+'개';
        g.el.hidden=typing?!hit:g.typingOnly;
      });
      var none=typing&&!hits;
      all(root,'[data-fhide-typing]').forEach(function(el){el.hidden=typing;});
      all(root,'[data-fhide-empty]').forEach(function(el){el.hidden=none;});
      all(root,'[data-fempty]').forEach(function(el){
        el.hidden=!none;
        all(el,'[data-fq]').forEach(function(s){s.textContent=cur;});
      });
      last=hits;
      if(opts.onApply)opts.onApply(hits,cur);
      return hits;
    }
    refresh();
    var inp=opts.input,tm=null;
    if(inp){
      var delay=+(inp.getAttribute('data-delay')||0);
      inp.addEventListener('input',function(){
        var v=inp.value;
        if(tm)clearTimeout(tm);
        if(delay>0)tm=setTimeout(function(){apply(v);},delay);else apply(v);
      });
    }
    return {apply:apply,refresh:refresh,hits:function(){return last;},q:function(){return cur;}};
  }
  function vis(el,root){
    for(var e=el;e&&e!==root;e=e.parentNode){
      if(e.hidden)return false;
      if(e!==el&&e.tagName==='DETAILS'&&!e.open)return false;
    }
    return true;
  }
  function landing(root){
    var inp=root.querySelector('[data-wd-filter]'),form=root.querySelector('[data-lform]'),
        pickIn=root.querySelector('[data-lpick]'),grid=root.querySelector('[data-lgrid]')||root,
        top=root.querySelector('[data-lempty]'),B=window.WD_BASE||'',
        min=+(root.getAttribute('data-files-min')||0),fdelay=+(root.getAttribute('data-files-delay')||0),
        ri=0,moved=false,cur='',selEl=null,selId='',doc=typeof document!=='undefined'?document:null;
    if(!inp)return null;
    var cards=all(root,'[data-lcard]').map(function(c){
      return {el:c,w:wire(c),body:c.querySelector('[data-lbody]'),hit:c.querySelector('[data-lhit]'),
        none:c.querySelector('[data-lnone]'),wait:c.querySelector('[data-lwait]'),short:c.querySelector('[data-lshort]'),
        files:c.querySelector('[data-lfiles]'),path:c.getAttribute('data-lfiles-q')||'',br:0,ft:null,seq:0,tm:null};
    });
    function compact(q){return String(q||'').replace(/\s/g,'');}
    function rows(){return all(grid,'[data-repo]').filter(function(r){return vis(r,root);});}
    function typing(){return terms(cur).length>0;}
    function lid(r){
      return r?(r.getAttribute('data-repo')||'')+SEP+(r.getAttribute('data-ref')||r.getAttribute('data-path')||
        r.getAttribute('data-href')||r.getAttribute('href')||''):'';
    }
    function sel(){return (typing()||moved)?rows()[ri]||null:null;}
    function paint(){
      var rs=rows(),on=typing()||moved;
      if(ri>=rs.length)ri=Math.max(0,rs.length-1);
      all(grid,'[data-repo]').forEach(function(r){if(r.classList)r.classList.toggle('on',on&&r===rs[ri]);});
      var s=on?rs[ri]:null;
      selEl=s;selId=lid(s);
      if(pickIn)pickIn.value=(s&&typing()&&s.getAttribute('data-ref'))?s.getAttribute('data-repo')+':'+s.getAttribute('data-ref'):'';
      if(s&&s.scrollIntoView)s.scrollIntoView({block:'nearest'});
    }
    function counts(){
      var t=typing(),unknown=function(c){return c.ft==='pend'||c.ft===-1;},
          none=t&&cards.every(function(c){return !c.br&&!unknown(c)&&!(c.ft>0);});
      cards.forEach(function(c){
        var n=c.br+(c.ft>0?c.ft:0);
        if(c.hit){c.hit.hidden=!t;c.hit.textContent=n+'개 걸림';}
        if(c.none)c.none.hidden=!(t&&!none&&!n&&!unknown(c));
        if(c.wait)c.wait.hidden=!(t&&!c.br&&c.ft==='pend');
        if(c.short)c.short.hidden=!(t&&c.path&&compact(cur).length<min);
        if(c.body)c.body.hidden=none;
      });
      if(top)top.hidden=!none;
      all(root,'[data-fq]').forEach(function(s){s.textContent=cur;});
    }
    function keep(fn){
      // 갈기 전에 칠한 줄(selEl·selId)을 쥔다 — 받기 조각은 이 함수가 불리기 전에 줄을 이미 갈아 끼웠으니 지금 ri 자리의
      // 줄은 이웃일 수 있다(C34). 같은 원소가 남았으면 그것, 아니면 같은 이름(저장소·ref·경로) 줄, 없으면 자리를 지킨다.
      var s=selEl,id=selId,rs,i,j;
      fn();
      if(s){
        rs=rows();i=rs.indexOf(s);
        for(j=0;i<0&&j<rs.length;j++)if(lid(rs[j])===id)i=j;
        if(i>=0)ri=i;
      }
      paint();
    }
    /* 파일 목록을 다른 요청이 만드는 중이면(X-Pending) 잠시 뒤 같은 글로 다시 묻는다(이슈 #20091) — 안 그러면 다시 칠 때까지
       「준비 중」이 남고 0건 줄이 안 선다. 다시 묻기는 1분까지 — 그 뒤로는 글을 다시 치면 묻는다 */
    var PEND_MS=1500,PEND_MAX=40;
    function files(c,q,k){
      var my=++c.seq;
      k=k||0;
      if(c.tm)clearTimeout(c.tm);
      c.tm=null;
      if(!c.path||compact(q).length<min){
        c.ft=null;
        if(c.files){c.files.innerHTML='';c.files.hidden=true;}
        return;
      }
      c.ft='pend';
      c.tm=setTimeout(function(){
        fetch(B+c.path+(c.path.indexOf('?')<0?'?':'&')+'q='+encodeURIComponent(q),{credentials:'same-origin'})
          .then(function(r){
            if(!r.ok)throw new Error(String(r.status));
            var n=+(r.headers.get('X-Total')||0),p=r.headers.get('X-Pending')==='1';
            return r.text().then(function(t){return {n:p?-1:n,t:t};});
          })
          .then(function(x){
            if(my!==c.seq)return;
            keep(function(){c.ft=x.n;if(c.files){c.files.innerHTML=x.t;c.files.hidden=!x.t;}counts();});
            if(x.n===-1&&k<PEND_MAX)c.tm=setTimeout(function(){if(my===c.seq)files(c,q,k+1);},PEND_MS);
          },function(){
            if(my!==c.seq)return;
            keep(function(){c.ft=0;if(c.files){c.files.innerHTML='';c.files.hidden=true;}counts();});
          });
      },fdelay);
    }
    /* 주소 `q` 는 공용 모듈이 고친다 — 여기는 「지금 받기」 뒤 돌아올 자리만 */
    function keepQ(q){
      all(root,'[data-lback]').forEach(function(b){b.value=/*app*/'/code'+(q?'?q='+encodeURIComponent(q):'');});
    }
    function filter(q,kept){
      var run=function(){
        cur=String(q||'');
        if(grid.setAttribute){if(typing())grid.setAttribute('data-typing','');else if(grid.removeAttribute)grid.removeAttribute('data-typing');}
        cards.forEach(function(c){c.br=c.w.apply(cur);files(c,cur);});
        counts();
      };
      if(kept)keep(run);
      else{run();ri=0;moved=false;paint();}
      keepQ(cur);
    }
    function target(r){
      if(!r)return '';
      var h=r.getAttribute('data-href')||r.getAttribute('href');
      if(!h){var a=r.querySelector&&r.querySelector('[href]');h=a&&a.getAttribute('href');}
      return h||'';
    }
    /* 골라진 줄이 파일 줄이거나 안 친 채 고른 줄이면 그 주소로 — 그때 true. 아니면 GET 폼이 그대로 간다(`pick` 을 싣고) */
    function jump(){
      var s=sel(),h=(s&&(!typing()||!s.getAttribute('data-ref')))?target(s):'';
      if(h){location.href=h;return true;}
      paint();
      return false;
    }
    function send(){
      if(!form)return;
      if(form.requestSubmit)form.requestSubmit();
      else if(!jump()&&form.submit)form.submit();
    }
    /* 칸 안 키 — 공용 모듈보다 먼저 단다(같은 칸의 듣개는 단 차례로 돈다). ↑↓ 는 여기, Esc 는 모듈. Enter 는 글이 있으면 모듈이
       `top` 으로 부르고(→ send), 빈 칸 Enter 는 모듈이 안 받으니 여기서 폼을 보낸다(「비우고 Enter 면 첫 저장소 기준」) */
    inp.addEventListener('keydown',function(e){
      if(e.isComposing||e.keyCode===229)return;
      var k=e.key,n=rows().length;
      if(k==='ArrowDown'){if(typing()||moved)ri=Math.min(n-1,ri+1);else ri=0;moved=true;paint();}
      else if(k==='ArrowUp'){ri=Math.max(0,ri-1);moved=true;paint();}
      else if(k==='Enter'&&!String(inp.value||'').trim()&&!e.ctrlKey&&!e.metaKey&&!e.altKey)send();
      else return;
      e.preventDefault();e.stopPropagation();
    });
    if(form)form.addEventListener('submit',function(e){if(jump())e.preventDefault();});
    /* 공용 거르기 모듈(web/filterbox.js, 이슈 #20007 판 3) — 치는 순간 거르기(`apply`)와 칸 안 수(두 카드의 걸린 브랜치·
       워크트리 줄 합, 늦게 오는 파일 줄은 뺀다 — 카드 머리 「N개 걸림」이 센다), 지우기·Esc·주소 `q`·0건 줄은 모듈 몫 */
    var W=window.wdFilter,api=null,keeping=false;
    function swapped(){if(api){keeping=true;try{api.run();}finally{keeping=false;}}else filter(inp.value,true);}
    if(doc&&doc.addEventListener)doc.addEventListener('wd:fetch-swapped',function(e){
      var d=e.detail||{};
      cards.forEach(function(c){if(c.el===d.el){c.w.refresh();swapped();}});
    });
    var left=all(root,'[data-fetchpoll]'),allBtn=root.querySelector('.lfall button');
    function idle(el){
      left=left.filter(function(c){return c!==el;});
      if(!left.length&&allBtn&&!allBtn.dataset.guard){   /* 방금 누른 단추는 제출 가드 몫 */
        allBtn.disabled=false;allBtn.removeAttribute('aria-busy');}
    }
    if(doc&&doc.addEventListener)doc.addEventListener('wd:fetch-done',function(e){idle((e.detail||{}).el);});
    idle(null);
    var q0='';
    try{q0=new URLSearchParams(location.search).get('q')||'';}catch(e){}
    if(q0&&!inp.value)inp.value=q0;
    if(W)api=W.mount(inp,{
      apply:function(q){
        filter(q,keeping);
        return {n:cards.reduce(function(s,c){return s+c.br;},0)};
      },
      top:function(){send();return false;},
      zero:function(){return top?top.querySelector('[data-wd-fzero]'):null;}
    });
    if(!String(inp.value||'').trim())paint();
    return {filter:filter,rows:rows,sel:sel,cards:cards};
  }
  function lists(root){
    all(root,'[data-lfilt]').forEach(function(box){
      var inp=box.querySelector('[data-lfin]');
      if(!inp)return;
      var rows=all(box,'[data-lf]'),sects=all(box,'[data-lsect]'),folds=all(box,'details[data-lfold]'),
          cnt=box.querySelector('[data-lfcnt]'),parents=[];
      rows.forEach(function(r){if(r.parentNode&&parents.indexOf(r.parentNode)<0)parents.push(r.parentNode);});
      function links(r){return (r.tagName==='A'?[r]:[]).concat(all(r,'a[href]'));}
      function apply(q){
        var T=terms(q),typing=T.length>0,hits=0;
        rows.forEach(function(r){
          var path=String(r.getAttribute('data-lf')||'').toLowerCase(),ok=true;
          T.forEach(function(t){if(path.indexOf(t)<0)ok=false;});
          r.hidden=!ok;if(ok)hits++;
          links(r).forEach(function(a){
            if(a._lq0===undefined)a._lq0=a.getAttribute('href')||'';
            var h=a._lq0;
            a.setAttribute('href',typing?h+(h.indexOf('?')<0?'?':'&')+'lq='+encodeURIComponent(String(q).trim()):h);
          });
        });
        parents.forEach(function(p){
          var kids=[].slice.call(p.children||[]),sect=null,any=false;
          function close(){if(sect)sect.hidden=!any;}
          kids.forEach(function(k){
            if(k.hasAttribute&&k.hasAttribute('data-lsect')){close();sect=k;any=false;}
            else if(k.hasAttribute&&k.hasAttribute('data-lf')&&!k.hidden)any=true;
          });
          close();
        });
        if(!typing)sects.forEach(function(s){s.hidden=false;});
        folds.forEach(function(d){
          if(typing){if(d._was===undefined)d._was=!!d.open;d.open=true;}
          else if(d._was!==undefined){d.open=d._was;d._was=undefined;}
        });
        if(cnt)cnt.textContent=typing?hits+'개 걸림':rows.length+'개';
        return hits;
      }
      inp.addEventListener('input',function(){apply(inp.value);});
      if(inp.value)apply(inp.value);
    });
  }
  window.WDFind={match:match,paint:paint,wire:wire,terms:terms,landing:landing,lists:lists};
  if(typeof document!=='undefined'&&document.querySelector){
    var lr=document.querySelector('[data-land]');
    if(lr)landing(lr);
    if(document.querySelector('[data-lfilt]'))lists(document);
  }
})();
