/* 데스크톱 상태 표시줄(이슈 #20109) — 셸 문서(`desk.render_shell`)의 맨 아래 줄과 위로 덮는 판 셋. 셸 문서만 싣는다.
   꼴의 정본은 specs/2026-12-08-statusbar-20108-r4-mockups/decisions.md(판단 78~112), 계약은 specs/2026-12-08-statusbar-20109-plan.md 다.
   칸과 판의 글은 서버(`statusbar.py`, `GET /statusbar`)가 조각으로 짓는다. 여기는 묻고, 달라진 조각만 갈고, 열고 닫고, 시계를 맞춘다.
     1. 보이는 동안 5초마다 묻는다. 셸의 긴 대기가 변경을 들으면 바로(1초에 한 번까지), 판을 열면 앞 물음을 안 기다리고 묻는다.
     2. 칸 문서는 `hook(w)`(desk.js `hook` 이 문서마다 한 번)로 받는다 — 누름과 Esc, 그리고 `<html data-sb>`. 이 표지는 「표시줄이 살아 있다」이고
        칸 문서의 CSS 가 옮겨 온 경고를 감추는 조건이다. 잇달아 두 번 못 받거나, 폭이 768 이 안 되거나, 그 경고가 설 칸이 잘리면 뗀다.
   DOM 없는 판정은 `bar.pure` 에 모았다(tests/test_statusbar_js.py 가 node 로 잰다). */
(function(){
  var D=window.wdDesk=window.wdDesk||{}, bar=D.bar={};
  var TABS=['me','ops','box'], LAST='wd.sb.tab';
  var ASK_MS=5000, NEWS_MS=1000, LIMIT_MS=10000, OLD_MS=60000, MISS=2;

  /* ── 순수 판정 ── */
  /* 답 글 → {at, line, pane, asks, turns} 또는 null(실패). 로그인 화면 같은 HTML 도 여기서 실패가 된다 */
  function parse(text){
    var j=null;
    try{ j=JSON.parse(text); }catch(e){ return null; }
    if(!j||typeof j.at!=='number'||!j.line||typeof j.line!=='object')return null;
    var p=j.pane;
    return {at:j.at, line:j.line, pane:p&&TABS.indexOf(p.key)>=0&&typeof p.html==='string'?p:null, asks:j.asks, turns:j.turns};
  }
  /* 물음 차례 st {n 낸 번호, seen 받아들인 번호, miss 잇달아 못 받은 수} — 답을 화면에 쓸까. 늦게 온 답과 늦은 실패는 새 답을 못 이긴다 */
  function settle(st, n, ok){
    if(n<=st.seen)return false;
    if(!ok){ st.miss++; return false; }
    st.seen=n;st.miss=0;
    return true;
  }
  /* 다음 물음까지 ms — 간격은 물은 때부터 잰다. news 는 그새 변경을 들었다는 것 */
  function due(now, last, news){ return Math.max(0, Math.min(last+(news?NEWS_MS:ASK_MS)-now, ASK_MS)); }
  /* 달라진 조각의 이름 — held 는 지금 그려진 글. 답에 없는 칸은 둔다. 다른 PC 의 칸(`pcs`)과 통화 칸(`call`)만은 답에 없으면 없어진 것이라 비운다 */
  function changed(held, line, keys){
    return keys.filter(function(k){ var v=(k==='pcs'||k==='call')&&line[k]===undefined?'':line[k]; return typeof v==='string'&&v!==(held[k]||''); });
  }
  /* 열 판 — want 가 없으면 마지막 탭(없거나 모르는 값이면 내 몫). 이미 열린 것을 다시 부르면 ''(닫는다) */
  function pick(want, open, last){
    if(open&&(!want||want===open))return '';
    return TABS.indexOf(want)>=0?want:TABS.indexOf(last)>=0?last:TABS[0];
  }
  function beside(k, key){
    var d=key==='ArrowRight'?1:key==='ArrowLeft'?-1:0;
    return d?TABS[(TABS.indexOf(k)+d+TABS.length)%TABS.length]:'';
  }
  /* 줄에서 덜어 내는 단계의 바닥값(판단 96, 계획 1절 자) — CSS 가 `.t1`~`.t9` 로 읽는다: 1 조용한 칸 · 2 키 표시와 여백 · 3 관제소 칸 아이콘 ·
     4 그림 · 5 아이콘 모두 · 6 문턱 아래 칸과 날짜 · 7 표지가 선 칸의 낱말 · 8 머신 칸(가장 나쁜 표지 하나가 탭에 선다)과 탭 화살표 · 9 내 몫과 시계만.
     6~8 은 폭이 부르지 않고 경고가 여럿 켜져 넘칠 때만 선다(`fit`) */
  var WIDE=[1680, 1440, 1280, 1180, 1024], PACK=8, NARROW=9;
  function tier(w){
    if(w<768)return NARROW;
    var n=0;
    while(n<WIDE.length&&w<WIDE[n])n++;
    return n;
  }
  function two(n){ return (n<10?'0':'')+n; }
  function stamp(d){
    var day=two(d.getMonth()+1)+'-'+two(d.getDate())+' ('+'일월화수목금토'.charAt(d.getDay())+')', t=two(d.getHours())+':'+two(d.getMinutes());
    return {time:t, date:day, full:d.getFullYear()+'-'+day+' '+t};
  }
  /* 조수 칸의 눌린 꼴(이슈 #20243 판단 54) — 조수 창이 열린 동안 눌린 꼴이다. 보이는 글·접근 이름은 그대로다. 서버 조각(`statusbar._c_sec`)의
     여는 태그만 고친다 — 받은 줄로 칸을 갈 때마다 이것을 거쳐 눌린 꼴이 남는다 */
  function mark(html, on){
    var m=/^\s*<a\b[^>]*>/.exec(String(html||''));
    if(!m)return html;
    var tag=m[0].replace(/\saria-pressed="[^"]*"/, '').replace(/\ssb-front\b/g, '');
    if(on)tag=tag.replace(/\sclass="([^"]*)"/, function(x, c){ return ' class="'+c+' sb-front"'; });
    tag=tag.replace(/>$/, ' aria-pressed="'+(on?'true':'false')+'">');
    return tag+String(html).slice(m[0].length);
  }
  /* 보는 저장소 칸의 잠시 보기(이슈 #20179 판 4 작업 8, 판단 81) — 앞 칸 문서가 잠시 보기 중이면(`<html data-peek>`) 이름 뒤에 「· 이 화면만 X」를
     잇고 읽는 이름·풍선도 같이 고친다. 숫자는 기억한 값 그대로다(판단 47) — 서버 조각은 기억한 값으로 지은 그대로 두고 글만 덧붙인다. name 이 비면 그대로 */
  function peekMark(html, name){
    if(!name)return html;
    var v=String(name).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;'), add='이 화면만 '+v;
    return String(html||'').replace(/(<span class="sb-lb">[^<]*<\/span>)/, function(x){ return x+'<span class="sb-sub">·</span><b class="sb-n sb-pk">'+add+'</b>'; })
      .replace(/\s(aria-label|title|data-tip)="(보는 저장소 [^"·—]*?)( · | — )/g, function(x, k, a, c){ return ' '+k+'="'+a+' · '+add+c; });
  }
  bar.pure={parse:parse, settle:settle, due:due, changed:changed, pick:pick, beside:beside, tier:tier, stamp:stamp, mark:mark, peekMark:peekMark, TABS:TABS};

  if(typeof document==='undefined'||!document.documentElement)return;

  /* ── 상태 ── open 열린 판('' 이면 접힘). held 그려진 글(칸 이름과 `pane.<판>`). home 판을 열기 전 포커스를 쥐던 원소(셸 것이거나
     앞 칸 문서 것, 닫히면 비운다). shown 옮긴 경고가 설 칸이 줄에 온전히 서 있나 */
  var root=null, line=null, tabs={}, panes={}, keys=[], held={}, cells={}, got={};
  var open='', home=null, pressing=false, shown=false;
  var st={n:0, seen:0, miss:0}, at=0, out=0, last=0, news=false, timer=0, minute=0;
  function $(id){ return document.getElementById(id); }
  function live(){ return st.seen>0&&st.miss<MISS; }

  /* ── 칸 문서 ── */
  function frames(){ return Array.prototype.slice.call(document.querySelectorAll('#desk-slots > iframe')); }
  function flag(doc){ doc.documentElement.toggleAttribute('data-sb', live()&&shown); }
  function flags(){ frames().forEach(function(f){ try{ flag(f.contentDocument); }catch(e){} }); }      /* 못 읽는 문서(연결 오류 쪽)는 건너뛴다 */
  /* 칸 안 누름은 셸 문서의 가벼운 닫기에 안 보인다 — 칸 문서에서 받아 닫고, 누름은 막지 않는다(한 번에 칸에서도 먹는다) */
  bar.hook=function(w){
    if(!root)return;
    flag(w.document);
    bar.repeek();
    w.addEventListener('pointerdown', function(){ close(false); secShut(); }, true);      /* 조수 고르기 판도 칸 안 누름에 닫힌다 */
    w.addEventListener('keydown', function(e){
      if(e.key!=='Escape'||!open||e.isComposing)return;
      e.preventDefault();e.stopImmediatePropagation();
      close(true);
    }, true);
  };

  /* ── 여닫기(판단 82) — 탭 단추는 `popovertarget` 이다. 같은 탭을 누르면 닫히는 것은 브라우저가 맡는다: 스크립트로 열면 `pointerdown` 의 가벼운
     닫기 뒤에 `click` 이 다시 연다. 열리고 닫힌 것은 어느 길이든 `beforetoggle` 한 곳에서 안다 ── */
  function turned(k, on){
    if(on){
      var a=document.activeElement;
      if(!home){                                       /* 다른 탭을 누르면 판이 닫혔다 열린다 — 처음 자리를 지킨다 */
        try{ home=a&&a.tagName==='IFRAME'?a.contentDocument.activeElement:a; }catch(e){}
      }
      open=k;
      secShut();                                       /* 조수 고르기 판과 함께 열리지 않는다 */
      try{ localStorage.setItem(LAST, k); }catch(e){}
      if(got[k]&&Date.now()-got[k]>OLD_MS){ put(panes[k], blank[k]); delete held['pane.'+k]; delete got[k]; }      /* 묵은 값을 지금처럼 보이지 않게 */
      ask();
    }else if(open===k)open='';
    TABS.forEach(function(x){
      tabs[x].setAttribute('aria-selected', x===open?'true':'false');
      tabs[x].parentNode.classList.toggle('on', x===open);
    });
  }
  /* 포커스를 열기 전 자리로 — 셸의 단추였으면 그 단추, 아니면 앞 칸 문서다. 칸 문서의 포커스 원소는 셸이 포커스를 가져갈 때 풀려 다시 쥐여 준다 */
  function back(){
    var h=home, f=$('desk-f-'+D.front()), doc=null;
    home=null;
    if(h&&h.ownerDocument===document&&h!==document.body&&h.isConnected&&h.checkVisibility()){ h.focus(); return; }
    if(!f)return;
    f.focus();
    try{ f.contentWindow.focus();doc=f.contentDocument; }catch(e){}
    if(h&&doc&&h.ownerDocument===doc&&h!==doc.body&&h.isConnected)h.focus({preventScroll:true});
  }
  function close(refocus){
    if(!open)return;
    if(!refocus)home=null;
    panes[open].hidePopover();
    if(refocus)back();
  }
  /* 브라우저가 닫은 뒤(같은 탭, 셸 빈 데 누름) — 포커스가 허공에 남았거나 칸 iframe 까지만 돌아왔으면 처음 자리로. 칸의 본문이 쥐고 있으면 이어 친
     글이 단축키가 된다 */
  function settled(p){
    if(open)return;
    var a=document.activeElement, idle=a===document.body||p.contains(a);
    try{ idle=idle||(a.id==='desk-f-'+D.front()&&a.contentDocument.activeElement===a.contentDocument.body); }catch(e){}
    if(idle&&(home||a.tagName!=='IFRAME'))back();
    home=null;
  }
  bar.isOpen=function(){ return !!open; };
  /* 줄이 눈에 보이나 — 칸 하나 꼴 셸은 폭 767 이하에서 줄을 감춘다(`desk.css`, 이슈 #20485). 감춘 줄은 판도 못 열고 `s` 도 안 먹는다 */
  bar.here=function(){ return !!(root&&root.getClientRects().length); };
  bar.close=function(){ close(true); };
  bar.toggle=function(k){
    if(!bar.here())return;
    var last='';
    try{ last=localStorage.getItem(LAST); }catch(e){}
    k=pick(k, open, last);
    if(k)panes[k].showPopover();else close(true);
  };
  /* ←·→ 는 옆 탭 — 판이 열려 있으면 판을 바꾸고, 접혀 있으면 탭 단추 사이를 옮긴다 */
  function onKey(e){
    if(e.defaultPrevented||e.isComposing||e.altKey||e.ctrlKey||e.metaKey||e.shiftKey)return;
    if(e.key==='Escape'&&open){ e.preventDefault(); close(true); return; }
    var tab=e.target.closest('.sb-tab'), k=open||(tab&&tab.getAttribute('data-k')), to=k&&(tab||e.target.closest('.sb-pnl'))?beside(k, e.key):'';
    if(!to)return;
    e.preventDefault();
    if(open)panes[to].showPopover();else tabs[to].focus();
  }

  /* ── 조각 갈기 ── */
  var tpl=document.createElement('template');
  /* 누르고 있거나 글을 고르는 중인 조각은 다음 차례로 미룬다 — 갈면 누름이 사라지고 고른 글이 풀린다. 줄의 글은 고를 수 없다(CSS) */
  function reading(el){
    var s=window.getSelection();
    return pressing||!!(s&&s.rangeCount&&!s.isCollapsed&&s.getRangeAt(0).intersectsNode(el));
  }
  /* 칸 하나 — 요소는 그대로 두고 속성과 속만 맞춘다(포커스와 풍선이 남는다) */
  function cell(k, html){
    var el=cells[k], n;
    tpl.innerHTML=html;
    n=tpl.content.firstElementChild;
    if(!n){
      if(!el)return;
      if(el.contains(document.activeElement))(tabs[el.parentNode.getAttribute('data-g')]||tabs.box).focus();
      el.remove();delete cells[k];
      return;
    }
    n.setAttribute('data-c', k);
    if(!el){
      if(k==='call'&&!line.querySelector('.sb-callg'))return;      /* 통화 자리가 없는 뼈대 */
      var g=k==='call'?line.querySelector('.sb-callg'):line.querySelector('[data-cells~="'+k+'"]')||line.querySelector('[data-g="box"]'), after=keys.slice(keys.indexOf(k)+1).filter(function(x){ return cells[x]&&cells[x].parentNode===g; })[0];
      g.insertBefore(n, after?cells[after]:null);
      cells[k]=n;
      return;
    }
    Array.prototype.slice.call(el.attributes).forEach(function(a){ if(!n.hasAttribute(a.name))el.removeAttribute(a.name); });
    Array.prototype.forEach.call(n.attributes, function(a){ if(el.getAttribute(a.name)!==a.value)el.setAttribute(a.name, a.value); });
    var a=document.activeElement, held=a!==el&&el.contains(a)?a.getAttribute('data-k'):null;      /* 다른 PC 의 칸들은 한 조각 안의 링크 여럿이다 */
    el.replaceChildren.apply(el, Array.prototype.slice.call(n.childNodes));
    if(held!==null)(Array.prototype.filter.call(el.children, function(x){ return x.getAttribute('data-k')===held; })[0]||tabs.box).focus({preventScroll:true});
  }
  /* 판의 몸 — 스크롤 자리와 포커스(`data-k`)를 되돌린다. 그 자리가 사라졌으면 판 자신이 쥔다 */
  function put(p, html){
    var box=p.querySelector('.sb-body'), a=document.activeElement, k=box.contains(a)?a.getAttribute('data-k'):null, y=p.scrollTop, x=p.scrollLeft;
    box.innerHTML=html;
    p.scrollTop=y;p.scrollLeft=x;
    if(k===null)return;
    var same=Array.prototype.filter.call(box.querySelectorAll('[data-k]'), function(e){ return e.getAttribute('data-k')===k; })[0];
    (same||p).focus({preventScroll:true});
  }
  function take(r){
    var ks=pressing?[]:changed(held, r.line, keys), p=r.pane;
    at=r.at;
    if(Array.isArray(r.asks))D.asks(r.asks);           /* 결정을 못 읽은 답(null)은 탭의 「답할 것」을 안 건드린다 */
    if(r.turns&&typeof r.turns==='object'&&!Array.isArray(r.turns))D.turns(r.turns);   /* 뒤 대화의 신호(#20156 판 2) — 못 지은 답(null)은 앞 값을 둔다 */
    ks.forEach(function(k){ cell(k, k==='sec'?mark(r.line[k], secTo):k==='scope'?peekMark(r.line[k], peekHeld):r.line[k]||'');held[k]=r.line[k]||''; });
    if(p){
      got[p.key]=Date.now();
      if(held['pane.'+p.key]!==p.html&&!reading(panes[p.key])){ put(panes[p.key], p.html); held['pane.'+p.key]=p.html; }
    }
    if(ks.length)fit();
  }
  /* 줄이 넘치지 않을 때까지 덜어 낸다 — 바닥값은 폭이 정하고(tier), 경고가 여럿 켜져 그래도 넘치면 한 단계씩 더. 마지막 단계는 관제소 묶음이
     안에서 잘려 줄은 안 넘친다. 옮긴 경고가 설 칸까지 잘렸으면 표지를 떼어 화면 안 경고를 되살린다 */
  var MOVED=['sink', 'sess', 'conn'];
  function fit(){
    var n=tier(window.innerWidth), was=shown;
    if(open&&!bar.here())close(false);                 /* 열어 둔 채 폭이 줄어 줄이 감춰졌다 — 보이지 않는 판을 열어 두지 않는다 */
    tight(n);
    while(n<PACK&&line.scrollWidth>line.clientWidth)tight(++n);
    shown=n<NARROW&&!MOVED.some(function(k){ return cells[k]&&cut(cells[k]); });
    if(shown!==was)flags();
  }
  function cut(el){
    function end(e){ return e.getBoundingClientRect().right; }
    return end(el)>Math.min(end(el.parentNode), end(line))+.5;
  }
  function tight(n){ for(var i=1;i<=NARROW;i++)root.classList.toggle('t'+i, i<=n); }

  /* ── 시계와 「갱신」 ── */
  function word(el, s){ if(el.textContent!==s)el.textContent=s; }
  function clock(){
    clearTimeout(minute);
    var now=stamp(new Date()), seen=at?stamp(new Date(at*1000)):null, lost=st.miss>=MISS, c=line.querySelector('.sb-clock');
    word(c.querySelector('.sb-time'), now.time);word(c.querySelector('.sb-date'), now.date);
    word(c.querySelector('.sb-asof .sb-n'), seen?seen.time:'--:--');
    c.classList.toggle('sb-lost', lost);
    var say='지금 '+now.full+(seen?'. 표시줄 값은 '+(seen.date===now.date?seen.time:seen.full)+' 에 받은 것이다':'. 표시줄 값을 아직 못 받았다')
      +(lost?'. 관제소가 답하지 않는다':'');
    if(c.title!==say)c.title=say;
    if(!document.hidden)minute=setTimeout(clock, 60000-Date.now()%60000+20);
  }

  /* ── 묻기 ── */
  function plan(){
    clearTimeout(timer);
    if(!out&&!document.hidden)timer=setTimeout(ask, due(Date.now(), last, news));
  }
  function ask(){
    clearTimeout(timer);
    if(!root||document.hidden)return;
    var n=++st.n, c=new AbortController(), stop=setTimeout(function(){ c.abort(); }, LIMIT_MS);
    out++;last=Date.now();news=false;
    fetch((window.WD_BASE||'')+'/statusbar'+(open?'?pane='+open:''), {credentials:'same-origin', cache:'no-store', signal:c.signal}).then(function(r){
      if(r.status!==200)throw new Error(r.status);
      return r.text();
    }).then(parse).catch(function(){ return null; }).then(function(r){
      clearTimeout(stop);out--;plan();
      var was=live();
      if(settle(st, n, !!r))take(r);
      if(live()!==was)flags();
      clock();
    });
  }
  /* 변경을 들었다 — 도는 물음은 그 변경을 못 봤을 수 있어 끝난 뒤 다시 묻는다 */
  bar.refresh=function(){ news=true; if(root)plan(); };

  /* ── 보는 저장소 칸의 잠시 보기 — 앞 칸 문서의 `<html data-peek>`. 칸 문서가 실릴 때(`hook`)·앞 칸이 바뀔 때(desk.js 그리기)·칸 문서가 잠시 보기를
     걷을 때(web/scope.js) 다시 칠한다. 못 읽는 문서는 잠시 보기 없음이다 ── */
  var peekHeld='';
  function peekNow(){
    var f=D.front&&$('desk-f-'+D.front());
    try{ return f&&f.contentDocument&&f.contentDocument.documentElement.getAttribute('data-peek')||''; }catch(e){ return ''; }
  }
  bar.repeek=function(){
    var p=peekNow();
    if(p===peekHeld)return;
    peekHeld=p;
    if(root&&held.scope){ cell('scope', peekMark(held.scope, p)); fit(); }
  };

  /* ── 조수 칸 — 셸(desk.js `secDraw`)이 조수 창이 열렸는지를 넘긴다. seed 는 첫 답 전의 뼈대 칸 ── */
  var secTo=false, seed='';
  bar.sec=function(on){
    on=!!on;
    if(on===secTo)return;
    secTo=on;
    if(root&&(held.sec||seed))cell('sec', mark(held.sec||seed, secTo));
  };
  function secShut(){ var S=window.wdSec; if(S&&S.close)S.close(); }

  /* ── 뜨기 — desk.js 의 boot 가 먼저 돈다(앞서 실린다). 셸이 안 서는 창(갈아타는 중)이면 아무것도 안 한다 ── */
  var blank={};
  function boot(){
    var r=document.querySelector('footer.sb');
    if(!r||!D.front||!D.front())return;
    line=r.querySelector('.sb-line');
    TABS.forEach(function(k){
      var p=panes[k]=$('sb-p-'+k);
      tabs[k]=$('sb-t-'+k);
      blank[k]=p.querySelector('.sb-body').innerHTML;
      p.autofocus=true;                                /* 열면 판이 포커스를 쥔다 — 실린 뒤에 달아 첫 그림의 포커스는 그대로다 */
      p.addEventListener('beforetoggle', function(e){ turned(k, e.newState==='open'); });
      p.addEventListener('toggle', function(){ settled(p); });
      p.querySelector('.sb-x').addEventListener('click', function(){ close(true); });
      /* 마우스로 누른 탭은 포커스를 안 빼앗는다(칸 줄과 같다, #20088 판단 34) — 닫으면 보던 칸으로 돌아간다 */
      tabs[k].addEventListener('mousedown', function(e){ e.preventDefault(); });
    });
    Array.prototype.forEach.call(line.querySelectorAll('[data-cells]'), function(g){ keys=keys.concat(g.getAttribute('data-cells').split(' ')); });
    keys.push('pcs', 'call');                          /* 다른 PC 의 칸(이슈 #20676)과 통화 칸(#20871) — 뼈대에는 없고 답에 있을 때만 선다 */
    Array.prototype.forEach.call(line.querySelectorAll('[data-c]'), function(e){ cells[e.getAttribute('data-c')]=e; });
    root=r;
    if(cells.sec){ seed=cells.sec.outerHTML; if(secTo)cell('sec', mark(seed, secTo)); }
    root.addEventListener('keydown', onKey);
    root.addEventListener('pointerdown', function(e){ pressing=e.button===0; });      /* 오른쪽 누름은 메뉴가 떼는 사건을 먹는다 */
    /* 스크롤 막대를 끌다 놓으면 떼는 사건이 안 올 수 있다 — 단추 없이 움직인 것으로도 안다 */
    ['pointerup', 'pointercancel', 'pointermove'].forEach(function(n){
      window.addEventListener(n, function(e){ if(!e.buttons||n==='pointercancel')pressing=false; }, true);
    });
    /* 링크는 셸의 누름(desk.js `press`)이 칸으로 연다. 뒤에 여는 누름(가운데·Ctrl)은 판을 둔다 */
    root.addEventListener('click', function(e){
      var s=e.target.closest('[data-c="sec"]'), S=window.wdSec;
      /* 조수 칸 — 누름은 단추와 같다(결정 10). 판(펼침)이 열려 있으면 닫고 고르기 판을 연다(둘이 함께 서지 않는다) */
      if(s&&S&&S.press&&!e.defaultPrevented&&e.button===0&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey){ e.preventDefault(); close(false); S.press('bar', s); return; }
      if(e.target.closest('a[href]')&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey)close(false);
    });
    /* 칸 문서 안의 iframe(코드 화면 HTML 미리보기)을 누른 것은 칸 문서도 못 본다 — 포커스가 거기까지 들어간 것으로 안다 */
    window.addEventListener('blur', function(){
      setTimeout(function(){
        var f=document.activeElement;
        try{ if(open&&f.tagName==='IFRAME'&&f.contentDocument.activeElement.tagName==='IFRAME')close(false); }catch(e){}
      }, 0);
    });
    document.addEventListener('visibilitychange', function(){ clearTimeout(timer); if(!document.hidden){ clock(); ask(); } });
    new ResizeObserver(fit).observe(line);
    var callg=line.querySelector('.sb-callg');      /* 통화 칸은 5초 답을 안 기다리고 서고 걷힌다(web/callbar.js) — 줄 폭은 그대로라 따로 본다 */
    if(callg)new ResizeObserver(fit).observe(callg);
    document.fonts.ready.then(fit);                    /* 아이콘 글꼴이 실리기 전에는 이름 글자 폭으로 잰다 */
    clock();ask();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
