
(function(){
  /* 줄 blame(#717 눈 게이트 11차 — IntelliJ Annotate). 머리의 blame 링크(`data-annot`)나 b 키가
     켜고 끈다. 켤 때 한 번 `annot` JSON(줄마다 띠 HTML)을 받아 각 줄의 줄 번호 **앞**에 끼운다 —
     텍스트 걷기(tn/textNodes)·복사(user-select:none)는 `.bl` 을 건너뛴다. 띠 클릭·커서 줄 Enter 는
     BLAME_JS(_blopen)가 그 줄 둘레 diff 를 제자리에 펼친다(16회차). 상태는 localStorage
     `wd.annot`(켠 사람은 다음 파일도 켜진 채 본다). 실패하면 종전 blame 페이지로 간다.
     띠를 끼우는 줄은 `.code` 의 **직계** `.l` 뿐이다 — 펼친 diff 조각의 행도 `.l` 이라(16회차).
     17회차(키보드 — 전부 blame 이 켜져 있을 때만): `[` `]` 로 열린 diff 넓히기 · Esc 로 닫기 · 찾기 띠
     오른쪽 상태 줄(커서 줄의 커밋) + o 로 그 커밋 전체 · `.` `,` 로 커밋 경계 점프. 커서(조각 행 포함)는
     BLOB_JS 의 window._codeCaret 이 다룬다.
     18회차(VS Code GitLens 의 current line blame): 커서 줄 글자 끝 오른쪽에 그 줄의 커밋 한 줄(작성자, 5주 전 ·
     제목)을 흐리게 — 19회차부터 blame 띠가 켜져 있어도 늘 띄운다(사용자 답 「blame 항상 표시」 → 「힌트를 늘」).
     o 는 그 커밋 전체. annot JSON 은 **구간**(`data-annot-ch` 줄, #954)마다 한 번 받는다 — 켜면 보이는 줄의
     구간, 스크롤하면 새로 보이는 구간, 힌트는 커서 줄의 구간, `.` `,` 는 건너갈 구간. 페이지 로드엔 안 받는다
     (안 쓰는 사람까지 blame 을 치르지 않게). */
  var code=document.querySelector('.code'),a=document.querySelector('.acts a[data-annot]');
  if(!code||!a)return;
  var busy=false,jp=false,st=null,hn=null,ht=null,mt=null,
      CH=+a.getAttribute('data-annot-ch')||1000,G=0,K={},done={},bad={},B=[],T=[];
  /* 작업 트리 자동 갱신(이슈 #746 Task 7, 판정 P32) — 스왑으로 파일이 미커밋이 되면
     캐럿 힌트·blame 띠 둘 다 HEAD 줄 번호에 못 묶인다(줄이 밀렸을 수 있다). `.wtstate`
     의 `data-wtunc` 가 그 판정을 나른다(wt.js 가 스왑마다 이 값을 산 요소에 옮긴다). */
  function wtUnc(){var s=document.querySelector('.wtstate');return !!(s&&s.getAttribute('data-wtunc')==='1');}
  /* 보기 토글의 「코드」 칸(19회차 — 머리 링크 줄 [코드 | blame], codeview.blob_head). 두 칸의 눌림
     (aria-current)은 켜짐의 유일한 원천 `.code.annot` 을 따라 on()/off() 가 맞춘다. 단축키는 이 스크립트가
     살아 있을 때만 통하니 title 의 (b) 도 여기서 붙인다(서버는 단축키 없이 낸다). */
  var cv=document.querySelector('.acts a[data-view="code"]');
  a.title='줄마다 마지막 커밋 켜기·끄기 (b)';
  function pressed(){
    var o=code.classList.contains('annot');
    if(o)a.setAttribute('aria-current','true');else a.removeAttribute('aria-current');
    if(cv){if(o)cv.removeAttribute('aria-current');else cv.setAttribute('aria-current','true');}
  }
  function C(){return window._codeCaret;}
  /* 파일 줄 번호 — id `L<n>`. `?f=` 로 거른 화면도 id 는 원래 줄 번호다(codeview._find_lines). 조각 행은 0. */
  function lineNo(l){var m=/^L(\d+)$/.exec(l&&l.id||'');return m?+m[1]:0;}
  function isOn(){return code.classList.contains('annot');}
  function chunkOf(n){return Math.floor((n-1)/CH);}
  /* 구간 k(줄 k*CH+1 부터 CH 줄) 받기 — 구간마다 약속 하나(K). 실패(네트워크·빈 JSON)도 기억해 다시 안 받는다
     (bad): 힌트는 조용히 접고, 켜기는 종전대로 blame 페이지로 간다. 받으면 표(B·T)를 채우고, 켜져 있으면 그
     자리에서 띠를 끼운다 — 누가 받았든(켜기·스크롤·힌트·점프) 끼우는 곳은 여기 하나다. 작업 트리 스왑(G)
     뒤에 도착한 옛 응답은 버린다. */
  function need(k){
    var u=a.getAttribute('data-annot');
    /* 미커밋으로 스왑되면 wt.js 가 data-annot 을 걷는다 — 받을 곳이 없다. 실패로 기억해 재시도 고리를 끊는다
       (다음 스왑이 bad 를 비운다). */
    if(!u){bad[k]=1;return Promise.reject(new Error('no-annot'));}
    if(!K[k]){
      var g=G,f=k*CH+1;
      K[k]=fetch(u+(u.indexOf('?')<0?'?':'&')+'from='+f+'&to='+(f+CH-1)).then(function(r){
        if(!r.ok||(r.headers.get('content-type')||'').indexOf('json')<0)throw new Error(r.status);
        return r.json();
      }).then(function(d){
        if(g!==G)throw new Error('stale');
        if(!d||d.error||!d.bands)throw new Error(d&&d.error||'empty');
        fill(d);done[k]=1;if(isOn())paintChunk(k);return d;
      });
      K[k].catch(function(){if(g===G)bad[k]=1;});
    }
    return K[k];
  }
  /* 줄 → 띠(B)·커밋(T) 표(인덱스 = 줄-1). 이어지는 줄(span.bl)은 위로 가장 가까운 글자 띠(a.bl)의 커밋 — **배열**에서
     센다(DOM 을 걸으면 `?f=` 화면에서 머리 줄이 걸러진 줄이 앞 형제의 커밋을 문다). 구간 첫 줄이 이어지는 줄이면
     앞 구간을 안 받았어도 서버가 준 `lead`(앞 줄의 글자 띠, codeview._blame_range)에서 커밋을 안다. 띠 title 은
     「sha7 · 작성자 · 날짜 ⏎ 제목」(codeview._blame_bands). */
  function commit(e){
    var tip=(e.getAttribute('title')||'').split('\n'),h=tip[0].split(' · ');
    return {tip:tip,who:h.length>2?h.slice(1,-1).join(' · '):'',day:h.length>2?h[h.length-1]:'',
            msg:tip.slice(1).join(' '),url:commitUrl(e),html:e.outerHTML};
  }
  function fill(d){
    var t=document.createElement('template'),c=null,e;
    if(d.lead){t.innerHTML=d.lead;e=t.content.firstElementChild;if(e)c=commit(e);}
    for(var i=0;i<d.bands.length;i++){
      t.innerHTML=d.bands[i];e=t.content.firstElementChild;
      if(e&&e.tagName==='A')c=commit(e);
      B[d.from-1+i]=d.bands[i];T[d.from-1+i]=c;
    }
  }
  /* 한 줄에 띠 끼우기(있으면 갈아 끼운다). 띠는 줄 id(L<n>)로 짝짓는다. 앞 줄이 바로 앞 번호가 아니거나(`?f=` 로
     거른 틈, 18회차 실측: L1982 에 1번 줄 띠) 아직 띠가 없으면(앞 구간을 안 받았다) 이어지는 줄이라도 그 커밋의
     글자 띠를 단다(자리 data-o 는 그 줄 것) — 빈 띠 누르기(BLAME_JS)·상태 줄·o·. , 가 위로 가장 가까운 글자 띠를
     본다. 앞 구간이 나중에 오면 paintChunk 가 이 줄을 다시 칠해 빈 띠로 되돌린다. */
  function paintLine(n){
    var l=document.getElementById('L'+n);
    if(!l||l.parentNode!==code||B[n-1]==null)return;
    var t=document.createElement('template');t.innerHTML=B[n-1];
    var b=t.content.firstElementChild;if(!b)return;
    var p=l.previousElementSibling;while(p&&!p.classList.contains('l'))p=p.previousElementSibling;
    var gap=!p||lineNo(p)!==n-1||!p.querySelector(':scope > .bl');
    if(gap&&b.tagName!=='A'&&T[n-1]){
      var o=b.getAttribute('data-o');t.innerHTML=T[n-1].html;b=t.content.firstElementChild;b.setAttribute('data-o',o||'');
      b.setAttribute('data-lead','1');   /* 진짜 커밋 경계가 아니다 — jump 가 앞 구간을 받아 확인한다 */
    }
    var old=l.querySelector(':scope > .bl');if(old)old.remove();
    var ln=l.querySelector('.ln');if(ln)l.insertBefore(b,ln);else l.insertBefore(b,l.firstChild);
  }
  /* 구간 하나 칠하기 + 다음 구간 첫 줄(이음새 — 이 구간이 늦게 왔으면 거기 글자 띠를 빈 띠로 되돌린다) */
  function paintChunk(k){
    var f=k*CH+1;for(var n=f;n<=f+CH;n++)paintLine(n);
  }
  /* 지금 보이는 줄의 구간들 — 찾기 띠 아래부터 화면(과 `.code`) 아래 끝까지. 맨 위 줄은 elementsFromPoint 로
     찾고(힌트·커서 같은 절대 자식이 위에 겹쳐도 그 밑의 줄을 줍는다) 거기서 형제를 따라 내려간다 — 숨긴 줄은
     빼고, 펼친 diff 조각은 건너뛴다(`?f=` 로 거른 화면은 이웃 줄이 먼 구간일 수 있어 줄마다 센다). 코드가 화면에
     없으면 커서 줄, 그것도 없으면 첫 구간. */
  function visChunks(){
    var ks={},out=[],cr=code.getBoundingClientRect(),bar=document.querySelector('.codebar'),
        top=Math.max(cr.top,bar?bar.getBoundingClientRect().bottom:0,0),bot=Math.min(cr.bottom,window.innerHeight),
        x=cr.left+Math.min(cr.width/2,200),r=null;
    for(var y=top+2;!r&&y<bot;y+=8){
      var es=document.elementsFromPoint(x,y);
      for(var i=0;i<es.length&&!r;i++){
        var l=es[i].closest&&es[i].closest('.l');
        if(l&&code.contains(l)){var fr=l.closest('.diff-frag');r=fr&&code.contains(fr)?fr:l;}
      }
    }
    /* 상한은 보이는 행만 센다 — 찾기 칸이 숨긴 줄까지 세면 거른 화면의 먼 줄(L100 옆 L5000)까지 못 간다 */
    for(var c=0;r&&c<3000;r=r.nextElementSibling){
      if(r.hidden)continue;
      c++;
      if(r.classList.contains('l')&&lineNo(r))ks[chunkOf(lineNo(r))]=1;
      if(r.getBoundingClientRect().top>bot)break;
    }
    for(var k in ks)out.push(+k);
    if(!out.length){var o=ownLine(),m=o?lineNo(o):0;out.push(m?chunkOf(m):0);}
    return out;
  }
  /* 켜진 채 스크롤·찾기 거름으로 새로 보이는 구간을 받는다(120ms 묶음). 받으면 need 가 칠한다. */
  function more(){
    if(!isOn()||mt)return;
    mt=setTimeout(function(){
      mt=null;if(!isOn())return;
      visChunks().forEach(function(k){if(!bad[k])need(k).catch(function(){});});
    },120);
  }
  function curRow(){var c=C();return c?c.cur():code.querySelector(':scope > .l.fcur');}
  /* 커서의 파일 줄 — 조각 행이면 그 조각의 소유 줄 */
  function ownLine(){var c=C(),l=curRow();return l&&c?c.own(l):l;}
  /* 그 줄의 커밋 머리 띠 — 위로 가장 가까운 `a.bl`(자기 포함). 사이의 조각(.diff-frag)은 건너뛴다. */
  function head(l){for(var r=l;r;r=r.previousElementSibling){if(r.classList.contains('l')){var h=r.querySelector(':scope > a.bl');if(h)return h;}}return null;}
  /* 그 커밋 전체 화면 — 전체 sha 는 띠 data-diff 의 b=(40자), 저장소 키는 그 경로의 둘째 칸(/code/<키>/…) */
  function commitUrl(h){
    try{var u=new URL(h.getAttribute('data-diff'),location.href),s=u.searchParams.get('b');
        return s?'/git/'+u.pathname.split('/')[2]+'/'+s:'';}catch(err){return '';}
  }
  /* 상태 줄 — 찾기 띠(.codebar, sticky) 오른쪽 끝 한 줄. 띠 title 의 두 줄(sha7 · 작성자 · 날짜 ⏎ 제목)을
     한 줄로 잇는다. 누르면(키보드는 o) 그 커밋 전체를 새 탭에. 커서가 없거나 blame 을 끄면 숨긴다. */
  function status(){
    if(!st){
      var f=document.getElementById('codef'),bar=f&&f.closest('.codebar');if(!bar)return;
      st=document.createElement('a');st.id='codecmt';st.className='opt';st.target='_blank';st.rel='noopener';st.hidden=true;
      bar.appendChild(st);
    }
    var l=code.classList.contains('annot')?ownLine():null,h=l?head(l):null,u=h?commitUrl(h):'';
    if(!u){st.hidden=true;return;}
    var tip=(h.getAttribute('title')||'').split('\n');
    st.textContent=tip[0]+(tip[1]?' · '+tip[1]:'');
    st.title=tip.join('\n')+'\n(o 또는 클릭 — 커밋 전체를 새 탭에)';
    st.href=u;st.hidden=false;
  }
  /* 상대 날짜 — 브라우저의 오늘 기준(오늘·어제·N일/주/개월/년 전). 띠 날짜는 YYYY-MM-DD. */
  function ago(d){
    var m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(d||'');if(!m)return '';
    var t=new Date(),n=Math.round((new Date(t.getFullYear(),t.getMonth(),t.getDate())-new Date(+m[1],m[2]-1,+m[3]))/864e5);
    if(n<=0)return '오늘';if(n===1)return '어제';if(n<7)return n+'일 전';if(n<30)return Math.floor(n/7)+'주 전';
    if(n<365)return Math.min(11,Math.max(1,Math.floor(n/30)))+'개월 전';return Math.floor(n/365)+'년 전';
  }
  /* 커서 줄 오른쪽 커밋 힌트(18회차). `.code` 의 절대 자식 하나(.kcaret 와 같은 꼴) — **줄 DOM 에 끼우지
     마라**: 텍스트 걷기·복사·찾기 거름이 줄 안 글자를 센다. blame 띠가 켜져 있어도 띄운다(19회차 — 띠가 글자를
     오른쪽으로 민 만큼 end(l) 이 따라간다). 커서가 diff 조각 행이면 숨긴다(줄 id 가 없다 — 조각 머리에 커밋
     메시지가 있다). 커서 줄의 구간을 아직 안 받았으면 여기서 받는다 — 받으면 그때 커서 줄에 다시 그린다. 폭은 `.code` 의 보이는 오른쪽
     끝까지로 자른다(절대 자식이 삐져나가면 `.code` 에 가로 스크롤이 생긴다), 남는 폭이 8em 미만이면 숨긴다. */
  function hint(){
    if(wtUnc()){if(hn)hn.hidden=true;return;}       /* P32 — 미커밋이면 힌트를 새로 안 받는다 */
    var l=C()&&C().cur(),n=l&&!l.hidden?lineNo(l):0,c=n?T[n-1]:null;
    if(n&&!c&&!K[chunkOf(n)])need(chunkOf(n)).then(function(){hint();},function(){});
    if(!c){if(hn)hn.hidden=true;return;}
    if(!hn){hn=document.createElement('div');hn.className='kblame';hn.setAttribute('aria-hidden','true');code.appendChild(hn);}
    var w=[c.who,ago(c.day)].filter(Boolean).join(', ');
    hn.textContent=w+(c.msg?(w?' · ':'')+c.msg:'');hn.title=c.tip.join('\n');
    var cr=code.getBoundingClientRect(),lr=l.getBoundingClientRect(),em=parseFloat(getComputedStyle(code).fontSize)||12,
        x=C().end(l)-cr.left+code.scrollLeft+2.5*em,room=code.scrollLeft+code.clientWidth-em-x;
    if(room<8*em){hn.hidden=true;return;}
    hn.style.left=x+'px';hn.style.top=(lr.top-cr.top+code.scrollTop)+'px';
    hn.style.height=hn.style.lineHeight=lr.height+'px';hn.style.maxWidth=room+'px';hn.hidden=false;
  }
  function off(){
    code.classList.remove('annot');pressed();
    /* 띠가 연 diff 조각부터 걷는다 — 커서가 그 안이면 소유 줄로 먼저(BLAME_JS _blclose, 17회차) */
    Array.prototype.forEach.call(code.querySelectorAll(':scope > .diff-frag'),function(fr){if(window._blclose)window._blclose(fr);else fr.remove();});
    Array.prototype.forEach.call(code.querySelectorAll(':scope > .l > .bl'),function(b){b.remove();});
    status();hint();
    try{localStorage.removeItem('wd.annot');}catch(err){}
  }
  /* 켜기 — 보이는 줄의 구간을 받은 뒤 켜고, 이미 받아 둔 구간(힌트가 받은 것 포함)을 다 칠한다. 실패하면 종전
     blame 페이지로 — 보던 자리의 쪽(`from`)으로 간다. */
  function on(){
    if(isOn()||busy)return;
    /* 미커밋(스왑으로 data-annot 이 걷혔다) — 줄 번호가 HEAD 와 안 맞으니 커밋본 blame 페이지(href 가 wt=0)로 */
    if(!a.getAttribute('data-annot')){location.href=a.getAttribute('href');return;}
    busy=true;
    var ks=visChunks(),g=G;
    /* 받는 사이 작업 트리가 스왑되면(G) 켜려던 요청을 버리지 않고 새 줄 위에서 다시 켠다(미커밋이 아니면) */
    function again(){if(!wtUnc())on();else pressed();}
    Promise.all(ks.map(need)).then(function(){
      busy=false;if(g!==G){again();return;}
      if(isOn())return;
      code.classList.add('annot');pressed();try{localStorage.setItem('wd.annot','1');}catch(err){}
      for(var k in done)paintChunk(+k);
      setTimeout(function(){status();hint();},0);   /* 약속 사슬 밖에서 — 여기서 던지면 아래 catch 가 blame 페이지로 떠난다 */
    }).catch(function(){
      busy=false;if(g!==G){again();return;}
      var h=a.getAttribute('href');location.href=h+(h.indexOf('?')<0?'?':'&')+'from='+(ks[0]*CH+1);
    });
  }
  function toggle(){if(code.classList.contains('annot'))off();else on();}
  a.addEventListener('click',function(e){e.preventDefault();toggle();});
  /* 「코드」 칸 — 띠가 켜져 있으면 끈다. 이미 코드 보기면 아무것도 안 한다(같은 화면을 다시 싣지 않는다). */
  if(cv)cv.addEventListener('click',function(e){e.preventDefault();if(code.classList.contains('annot'))off();});
  /* Enter 는 「마지막으로 손댄 것」 의 몫이다(16회차) — 머리의 blame 링크를 눌러 포커스가 링크에 남은
     채 ↓ 로 줄을 걸었다면 Enter 는 그 링크(끄기)가 아니라 커서 줄의 diff 다. 캐럿 이동(code-caret,
     BLOB_JS 가 쏜다)과 포커스 이동(focusin)의 순서로 가른다. */
  var seq=0,caretAt=0,focusAt=0;
  document.addEventListener('code-caret',function(){caretAt=++seq;});
  document.addEventListener('focusin',function(){focusAt=++seq;});
  document.addEventListener('code-line',function(){if(code.classList.contains('annot'))status();hint();});   /* BLOB_JS mark() */
  /* 힌트 자리 다시 재기(18회차) — 찾기 칸 거름은 150ms 디바운스(BLOB_JS 첫 조각)라 그 뒤에 잰다(커서 줄이
     숨으면 힌트도 숨는다). 창 폭·`.code` 가로 스크롤이 바뀌면 보이는 오른쪽 끝이 옮겨 가 자르는 폭이 낡는다. */
  var ff=document.getElementById('codef');
  if(ff)ff.addEventListener('input',function(){clearTimeout(ht);ht=setTimeout(function(){hint();more();},170);});
  window.addEventListener('resize',function(){hint();more();});
  code.addEventListener('scroll',function(){hint();more();},{passive:true});
  window.addEventListener('scroll',more,{passive:true});
  /* 대상 조각(17회차) — 커서가 조각 행이면 그 조각, 아니면 커서 줄 바로 다음 형제 조각 */
  function target(){
    var l=curRow();if(!l)return null;
    var fr=l.closest('.diff-frag');if(fr)return fr;
    var n=l.nextElementSibling;return n&&n.classList.contains('diff-frag')?n:null;
  }
  /* 커밋 경계 점프(17회차) — 다음/이전 「글자 있는 띠(a.bl)의 줄」로. 파일 줄 기준·숨긴 줄 제외, 캐럿은
     그 줄 첫 글자. 커서가 조각 행이면 소유 줄에서 센다. 커서가 없으면 찾기 띠 아래 첫 줄부터(그 줄 포함).
     끝이면 흘린다(처음으로 돌지 않는다 — ↓↑ 처럼 끝에서 멈춘다). */
  function jump(dir){
    var c=C();if(!c)return false;
    if(jp)return true;   /* 구간을 받는 중 — 길게 누른 . , 가 쌓여 받은 뒤 한꺼번에 경계를 여럿 넘지 않게 삼킨다 */
    var ls=Array.prototype.slice.call(code.querySelectorAll(':scope > .l')),l=ownLine(),i=l?ls.indexOf(l):-1;
    if(i<0){
      var bar=document.querySelector('.codebar'),top=bar?bar.getBoundingClientRect().bottom:0;
      for(i=0;i<ls.length&&(ls[i].hidden||ls[i].getBoundingClientRect().bottom<=top);i++);
      i-=dir;
    }
    for(var k=i+dir;k>=0&&k<ls.length;k+=dir){
      if(ls[k].hidden)continue;
      var hb=ls[k].querySelector(':scope > a.bl'),m=lineNo(ls[k]),q=m?chunkOf(m):-1,pq=m>1?chunkOf(m-1):-1;
      /* 구간 첫 줄의 임시 글자 띠(data-lead) — 앞 구간을 안 받아 세운 것이면 받아서 다시 센다(받으면 paintChunk 가
         이 줄을 빈 띠로 되돌리거나 진짜 경계로 남긴다). `?f=` 틈이 세운 것은 종전대로 경계다. */
      if(hb&&hb.hasAttribute('data-lead')&&pq>=0&&pq!==q&&!done[pq]&&!bad[pq])return wait(pq,dir);
      if(hb){c.set(ls[k]);return true;}
      /* 띠 없는 줄 = 아직 안 받은 구간(#954) — 받아서(칠해지면) 같은 자리에서 다시 센다. 받은(done)·실패한(bad)
         구간은 다시 받지 않는다(받았는데 띠가 없는 줄에서 끝없이 돌지 않게). */
      if(q>=0&&!done[q]&&!bad[q]&&!ls[k].querySelector(':scope > .bl'))return wait(q,dir);
    }
    return false;
  }
  /* 점프가 건너갈 구간을 받고 같은 자리에서 다시 센다 — 그 사이 끄거나 스왑되면(G) 그만둔다 */
  function wait(k,dir){
    var g=G;jp=true;
    function r(){jp=false;if(g===G&&isOn())jump(dir);}
    need(k).then(r,r);return true;
  }
  /* 한글 자판이 켜져 있어도 자리로 읽는다(KEYS_JS ch() 와 같은 폴백 — e.key 가 자모·Process 로 온다) */
  var CODES={KeyB:'b',KeyO:'o',BracketLeft:'[',BracketRight:']',Period:'.',Comma:','};
  function kname(e){var k=e.key||'';return k.length===1&&k.charCodeAt(0)<127?k:(CODES[e.code]||k);}
  document.addEventListener('keydown',function(e){
    if(e.defaultPrevented||e.isComposing)return;
    if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    if(e.target&&e.target.closest&&e.target.closest('input,textarea,select,[contenteditable]'))return;
    var on1=code.classList.contains('annot'),k=kname(e),fr;
    if(e.key==='Enter'){
      /* 커서 줄(.fcur)의 diff 열기·접기 — 줄 blame 이 켜져 있을 때만. 링크·버튼 위의 Enter 는
         그 뒤로 캐럿이 안 움직였으면 그것의 몫이다. 길게 눌러 여닫기가 반복되지 않게 repeat 는 거른다.
         커서가 조각 행이면 그 조각을 닫는다 — 소유 줄의 띠를 다시 누른 것과 같다(커서는 소유 줄로, 17회차). */
      if(e.repeat||!on1)return;
      if(e.target&&e.target.closest&&e.target.closest('a,button,summary')&&focusAt>caretAt)return;
      var l=ownLine();
      if(!l||!window._blopen||!window._blopen(l))return;
      e.preventDefault();e.stopImmediatePropagation();
      return;
    }
    /* g 무장 중(body.hk-g)의 b·o·.·, 는 전역 화면 이동 몫이다(#749 결정 749.7 — g b·g o·g , 를 가로챘다) */
    if(document.body.classList.contains('hk-g')&&(k==='b'||k==='o'||k==='.'||k===','))return;
    if(k==='b'){
      if(e.repeat)return;
      e.preventDefault();e.stopImmediatePropagation();toggle();
      return;
    }
    if(k==='o'){
      /* 커서 줄의 커밋 전체를 새 탭에 — 켜져 있으면 상태 줄의 것(띠), 꺼져 있으면 커서 줄 오른쪽 힌트의 것
         (18회차 E). 힌트가 안 보이면(아직 못 받음·받기 실패·찾기로 숨음·폭 모자람) 흘린다. */
      var ol=e.repeat?null:ownLine(),h=ol&&on1?head(ol):null,
          u=h?commitUrl(h):(ol&&!on1&&hn&&!hn.hidden&&T[lineNo(ol)-1]?T[lineNo(ol)-1].url:'');
      if(!u)return;
      window.open(u,'_blank','noopener');
      e.preventDefault();e.stopImmediatePropagation();
      return;
    }
    if(!on1)return;
    /* 17회차 키 — 반복되면 안 되는 것(받기·닫기·새 탭)은 repeat 를 거르고, . , 는 화살표처럼 흐른다.
       공통 가드에 repeat 를 넣지 마라(10회차: 길게 누른 키가 기본 동작으로 떨어진다). */
    if(k==='['||k===']'){
      if(e.repeat||!(fr=target())||!window._blmore||!window._blmore(fr,k===']'?'dn':'up'))return;
    }else if(e.key==='Escape'){
      /* 선택이 있으면 BLOB_JS 가 먼저 캐럿으로 접고 defaultPrevented 로 끝난다 — 여기는 선택이 없을 때 */
      if(e.repeat||!(fr=target())||!window._blclose)return;
      window._blclose(fr);
    }else if(k==='.'||k===','){
      if(!jump(k==='.'?1:-1))return;
    }else return;
    e.preventDefault();e.stopImmediatePropagation();
  });
  /* 작업 트리 자동 갱신(wt.js) 이 줄을 갈아 끼운 뒤 쏜다(#746 Task 7) — 받아 둔 구간(K·B·T)
     을 버린다(다음에 켜거나 힌트를 그릴 때 새로 받는다 — HEAD 가 움직였을 수 있다).
     띠(`.bl`)는 옛 `.l` 줄에 꽂혀 있던 것이라 스왑이 이미 지웠다 — **켜짐 자체**(`annot`
     클래스)는 그대로 남는데 그러면 눌림 표시는 「켜짐」인데 띠도 힌트도 죽은 채가 된다
     (리뷰 I1 — 되살리려면 b 를 두 번 눌러야 했다). 그래서 켜져 있었으면 일단 끄고,
     **미커밋이 아니면**(줄 번호가 여전히 HEAD 와 맞는다) `on()` 으로 새 annot 을 받아
     새 `.l` 줄에 다시 끼운다(성공하면 `on()` 이 스스로 클래스를 되돌리고 `pressed()` 도
     부른다) — 미커밋이면(HEAD 줄 번호를 못 믿는다, P32) `pressed()` 로 눌림 표시만
     바로잡는다. status()·hint() 는 어느 경우든 다시 그린다(hint 는 미커밋이면 스스로
     숨는다, `on()` 이 진행 중이어도 무해 — 끝나면 `on()` 이 다시 부른다). */
  document.addEventListener('wt:swapped',function(){
    G++;K={};done={};bad={};B=[];T=[];
    if(code.classList.contains('annot')){code.classList.remove('annot');if(!wtUnc())on();else pressed();}
    status();hint();
  });
  try{if(localStorage.getItem('wd.annot')==='1')on();}catch(err){}
})();
