(function(){
  /* 머지 큐 맨 위 「무거운 시험 줄」(이슈 #2669) — 누름, 폰 시트, 키, 새로 받은 뒤 되살리기. 마크업은 `line_view`, 꼴은 `web/line.css`,
     정한 것의 정본은 `specs/2026-12-25-heavy-line-2669-mockups/decisions.md` 2.4·5·7·10절이다.
     · 행을 누르면 폰은 셸 상세 시트(window.esqSheet)에, 그 밖은 행 바로 뒤 `div.ln-det` 에 그 행의 template 을 복제한다. 하나만 편다.
     · 블록은 두 길로 갈린다. 4초 받기(merge_band.js)는 자리째 바꾸고 `mp:swapped` 를 낸다 — 여기서 펼침·더 보기·시트·초점을 새 자리에
       다시 맞춘다. 30초 갱신(mq.js)은 목록 칸을 통째로 갈아 `wd:regrown` 이 온다 — 그 응답은 주소로 온 표시를 모르므로(조각은 서버에 안
       간다) 옛 자리를 도로 놓고 곧바로 한 번 받는다. 그래서 되살리는 길은 하나다.
     · 따라가는 것은 열쇠다. 열쇠가 사라졌으면 그 행이 싣던 요청 번호로 잇는다(묶음이 갈라지거나 앞 묶음에 탔다). 그것도 없으면 끝난
       것이다 — 펼침은 접고 초점은 첫 행으로, 폰 시트는 닫지 않고 머리 한 줄만 「끝남」이다. 「못 읽음」 블록은 끝난 것이 아니라 기다린다.
     · 주소 조각 `#line-<이슈>` 로 온 표시만 `asked` 다. 받기가 이것을 `mine` 으로 싣는다. 서버가 스스로 고른 표시(방금 본 이슈)는 싣지
       않는다 — 실으면 끝난 시험이 「지금 줄에 없다」가 된다(결정 16·17). `#line` 은 브라우저가 블록으로 굴리는 것이 다다.
     · 이 파일은 mq.js 보다 먼저 실린다 — 펼친 높이를 되살린 뒤에 mq.js 가 오른쪽 판 자리를 잰다. */
  if(window.esqLine)return;
  var PHONE='(max-width:1179px) and (pointer:coarse)',FOCUSABLE='.ln-row,.ln-rest,.ln-more';
  function issueOf(hash){var m=/^#line-(\d{1,9})$/.exec(String(hash||''));return m?+m[1]:0;}
  /* 옮겨 갈 자리 — 끝에서 멈춘다. 행 밖(알림의 링크)에서는 첫 행이다 */
  function next(rows,at,key){
    if(!rows.length)return -1;
    if(at<0)return 0;
    return Math.max(0,Math.min(rows.length-1,at+(key==='ArrowDown'||key==='j'?1:-1)));
  }
  /* 펼친 행 {key, issues, reqs} 이 새 행들 어디로 갔나 — 열쇠, 다음 요청 번호, 없으면 null */
  function follow(prev,rows){
    if(!prev)return null;
    var i,j;
    for(i=0;i<rows.length;i++)if(rows[i].key===prev.key)return rows[i];
    for(j=0;j<prev.reqs.length;j++)
      for(i=0;i<rows.length;i++)if(rows[i].reqs.indexOf(prev.reqs[j])>=0)return rows[i];
    return null;
  }
  var asked=0;      /* 주소로 온 이슈 */
  window.esqLine={issueOf:issueOf,next:next,follow:follow,asked:function(){return asked;}};

  var root=null,slot=null,open=null,more=false;
  var landing=0;                    /* 아직 그 행에 못 선 주소의 이슈 — 답을 기다리는 사이 사람이 누르거나 굴리면 버린다 */
  var back=false;                   /* 셸 시트가 열려 있거나 방금 닫혔다 — 이때 돌아온 주소는 새로 온 것이 아니다 */
  var sheet=null,sheetHtml='';      /* 폰 시트에 담은 행 */
  var last=null;                    /* 블록 안에서 초점이 있는 자리 {el, kind, row|keep|href, wait} */
  function slotNow(){return document.querySelector('.mp-slot[data-mpk="line"]');}
  function sec(){return slot&&slot.querySelector('.mq-line');}
  function arr(list){return Array.prototype.slice.call(list);}
  function seen(el){return el.offsetParent!==null;}
  function phone(){return !!(window.esqSheet&&window.matchMedia&&window.matchMedia(PHONE).matches);}
  function model(it){
    return {el:it,key:it.getAttribute('data-mpkeep'),kind:it.getAttribute('data-kind'),
            issues:(it.getAttribute('data-issues')||'').split(' ').filter(Boolean).map(Number),
            reqs:arr(it.querySelector('template.mq-sheet').content.querySelectorAll('a.ln-q')).map(function(a){return +a.getAttribute('href').slice(3);})};
  }
  function rows(){var s=sec();return s?arr(s.querySelectorAll('.mq-item')).map(model):[];}
  function unread(){var n=slot.querySelector('.mq-line .mq-sec-h .n');return !n||n.textContent==='못 읽음';}
  function btn(r){return r.el.querySelector('.ln-row');}
  function stops(){var s=sec();return s?arr(s.querySelectorAll(FOCUSABLE)).filter(seen):[];}
  function pull(){document.dispatchEvent(new CustomEvent('mp:pull'));}

  /* ── 더 보기와 펼침 ── */
  function setMore(on){
    var s=sec();more=on;if(!s)return;
    s.classList.toggle('is-open',on);
    s.querySelectorAll('.ln-more').forEach(function(b){
      var lb=b.querySelector('.lb');
      if(!b.hasAttribute('data-lb'))b.setAttribute('data-lb',lb.textContent);
      lb.textContent=on?'접기':b.getAttribute('data-lb');
      b.querySelector('.ln-in').hidden=on;b.setAttribute('aria-expanded',String(on));
    });
  }
  function shut(){
    var s=sec();open=null;if(!s)return;
    s.querySelectorAll('.ln-det').forEach(function(d){d.remove()});
    s.querySelectorAll('.ln-row[aria-expanded=true]').forEach(function(b){b.setAttribute('aria-expanded','false')});
  }
  function copy(r){return r.el.querySelector('template.mq-sheet').content.cloneNode(true);}
  function expand(r){
    shut();
    var d=document.createElement('div');d.className='ln-det mq-sh';d.appendChild(copy(r));
    r.el.after(d);btn(r).setAttribute('aria-expanded','true');open=r;
    unfold(r);
  }
  /* 펼치거나 초점을 둔 행이 접히는 자리로 밀렸으면 줄을 편다 — 읽던 행만 남기고 숨기지 않는다 */
  function unfold(r){if(!more&&!seen(r.el))setMore(true);}

  /* ── 폰 시트 ── */
  function sheetEl(){return document.querySelector('.sheet .mq-sh[data-lnfor]');}
  function sheetOn(){return !!(sheet&&window.esqSheet&&window.esqSheet.isOpen()&&sheetEl());}
  function wrap(r){
    var d=document.createElement('div');d.appendChild(copy(r));
    return '<div class="mq"><div class="mq-sh" data-lnfor="1">'+d.innerHTML+'</div></div>';
  }
  function openSheet(r){
    var html=wrap(r);
    window.esqSheet.open(html,{label:sec().getAttribute('aria-label'),onClose:function(how){
      var was=sheet;sheet=null;
      if(how!=='menu'&&was)goRow(follow(was,rows()));
    }});
    sheet=r;sheetHtml=html;
    var x=sheetEl()&&sheetEl().querySelector('.mq-x');if(x)x.focus({preventScroll:true});
  }
  function syncSheet(all){
    var r=follow(sheet,all),el=sheetEl(),box=el.closest('.sheet');
    if(!r){
      var m=el.querySelector('.mq-sh-m');if(m)m.textContent='끝남';
      sheetHtml='';return;                     /* 같은 행이 다시 서면(줄로 돌아감) 새 내용으로 돌아온다 */
    }
    sheet=r;
    var html=wrap(r);if(html===sheetHtml)return;
    var a=document.activeElement,href=a&&el.contains(a)?a.getAttribute('href')||'':null,top=box.scrollTop;
    window.esqSheet.swap(html);sheetHtml=html;box.scrollTop=top;
    if(href===null)return;
    var to=(href&&arr(sheetEl().querySelectorAll('a')).filter(function(x){return x.getAttribute('href')===href})[0])||sheetEl().querySelector('.mq-x');
    if(to)to.focus({preventScroll:true});
  }

  /* ── 초점 ── */
  function note(el){
    var it=el.closest('.mq-item'),det=el.closest('.ln-det');
    last=it?{kind:'row',row:model(it)}:det?{kind:'det',row:open,href:el.getAttribute('href')}:el.matches('.ln-more')?{kind:'more'}
      :el.hasAttribute('data-mpkeep')?{kind:'keep',keep:el.getAttribute('data-mpkeep')}:{kind:'link',href:el.getAttribute('href')};
    last.el=el;
  }
  function go(el){if(el){el.focus({preventScroll:true});if(document.activeElement===el)note(el);}}
  function goRow(r){
    if(r){unfold(r);go(btn(r));}
    else go(stops()[0]);
  }
  /* 갈아 끼우기로 사라진 초점을 새 자리의 같은 것으로. 없으면 블록의 첫 행이다 */
  function refocus(all){
    if(!last||last.el.isConnected)return;
    var w=last,s=sec();
    if(w.wait&&document.activeElement&&document.activeElement!==document.body){last=null;return;}
    last=null;
    function byHref(scope){return arr(scope.querySelectorAll('a')).filter(function(a){return a.getAttribute('href')===w.href})[0];}
    if(w.kind==='row'||w.kind==='det'){
      var r=follow(w.row,all),d=w.kind==='det'&&r&&open&&open.key===r.key&&s.querySelector('.ln-det'),l=d&&byHref(d);
      if(l)go(l);else goRow(r);
    }else go((w.kind==='more'?arr(s.querySelectorAll('.ln-more')).filter(seen)[0]
      :w.kind==='keep'?arr(s.querySelectorAll('[data-mpkeep]')).filter(function(x){return x.getAttribute('data-mpkeep')===w.keep})
        .map(function(x){return x.querySelector('.ln-row')||x})[0]
      :byHref(s))||stops()[0]);
  }
  /* 새 자리가 섰다 */
  function restore(){
    if(more)setMore(true);
    if(unread()){if(last)last.wait=true;return;}
    var all=rows();
    if(open){var r=follow(open,all);if(r)expand(r);else open=null;}
    if(sheetOn())syncSheet(all);
    refocus(all);
  }

  /* ── 줄로 가기와 이슈 표시 ── */
  /* 표시한 이슈의 대표 행 — 도는 것, 시작하는 것, 가장 앞에서 기다리는 것(결정 15) */
  function lead(){
    var mine=rows().filter(function(r){return r.el.classList.contains('is-mine')});
    function of(kind){return mine.filter(function(r){return r.kind===kind})[0];}
    return of('run')||of('called')||mine[0]||null;
  }
  function show(el){if(el)el.scrollIntoView({block:'nearest'});}
  function toLine(){var r=lead();goRow(r);show(document.activeElement);}
  /* 끌고 가도 되나 — 초점이 아무 데도 없거나 이 블록이거나 방금 누른 그 링크이고, 겹창도 시트도 없다 */
  function idle(){
    var a=document.activeElement;
    return (!a||a===document.body||slot.contains(a)||(a.matches('a[href]')&&a.hash===location.hash))&&!layered(null)&&!(window.esqSheet&&window.esqSheet.isOpen());
  }
  /* 주소로 왔다 — 줄에 없는 이슈면 맨 위 한 줄(「…지금 줄에 없다」)의 링크로. 사람이 이미 다른 일을 하고 있으면 표시만 남기고 만다 */
  function land(){
    landing=0;if(!idle())return;
    var r=lead(),gone=!r&&sec()&&sec().querySelector('.ln-al.quiet a');
    if(gone)go(gone);else goRow(r);
    var a=document.activeElement;if(a&&slot.contains(a))a.scrollIntoView({block:'center'});
  }
  function fromHash(){
    var n=issueOf(location.hash);
    if(!n){if(asked&&!location.hash){asked=0;pull();}return;}      /* 뒤로 가서 조각이 없어졌다. 다른 조각(고른 요청)은 표시를 풀지 않는다 */
    if(n===asked&&back&&!(window.esqSheet&&window.esqSheet.isOpen()))return;      /* 시트를 닫아 이 칸으로 돌아왔다 — 다시 끌고 가지 않는다 */
    asked=landing=n;pull();
  }
  function forget(){
    asked=landing=0;
    if(issueOf(location.hash))try{history.replaceState(history.state,'',location.pathname+location.search)}catch(e){}
    pull();
  }

  function press(r){
    if(phone()){openSheet(r);return;}
    if(open&&open.key===r.key)shut();else expand(r);
  }
  function keysOn(){
    var b=document.body.classList;
    return document.documentElement.classList.contains('hkon')&&!b.contains('hk-g')&&!b.contains('hinting');
  }
  function letter(e){return window._kb0&&window._kb0.ch?window._kb0.ch(e):'';}
  function plain(e){return !(e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey);}
  /* 블록 안에서만 먹는 키 — 요소에 달아 셸 키 층(문서)보다 먼저 받는다. Enter 와 Tab 은 브라우저의 것이다 */
  function onBlockKey(e){
    var a=document.activeElement;
    if(!plain(e)||!a||!a.closest||!a.closest('.mq-line'))return;
    if(e.key==='Escape'){
      if((!open&&!asked)||document.body.classList.contains('hk-g')||!(window._kb0&&window._kb0.takeEsc(e)))return;
      if(open){var r=open;shut();goRow(follow(r,rows()));}
      else forget();
      return;
    }
    var k=e.key==='ArrowDown'||e.key==='ArrowUp'?e.key:keysOn()?letter(e):'';
    if(k!=='ArrowDown'&&k!=='ArrowUp'&&k!=='j'&&k!=='k')return;
    e.preventDefault();
    var R=stops(),det=a.closest('.ln-det'),at=R.indexOf(det?btn(open):a);
    var to=R[det&&(k==='ArrowUp'||k==='k')?at:next(R,at,k)];      /* 펼친 자리에서 위는 그 행이다 */
    if(to){go(to);show(to);}
  }
  function layered(t){
    if(t&&t.closest&&t.closest('[role=dialog],[aria-modal=true],.sheet'))return true;
    return arr(document.querySelectorAll('dialog[open],[aria-modal=true]')).some(function(d){return d.getClientRects().length>0;});
  }
  function onClick(e){
    var t=e.target.closest?e.target:null;if(!t)return;
    var m=t.closest('.mq-line .ln-more');
    if(m){setMore(!more);if(!more&&open&&!seen(open.el))shut();return;}
    var b=t.closest('.mq-line .ln-row');if(b){press(model(b.closest('.mq-item')));return;}
    /* 「큐 N」 — 그 행이 이 쪽에 없으면(고른 저장소 밖, 머지 줄이 없는 범위) 저장소를 가리지 않는 전부 보기의 그 행으로 간다. 있으면
       데스크톱은 주소 조각 그대로이고, 시트는 같은 시트에 그 요청을 연다(그냥 두면 주소가 시트 칸 위에 쌓여 뒤로 가기가 한 번 헛돈다) */
    var q=t.closest('.mq-line a.ln-q,.sheet .mq-sh[data-lnfor] a.ln-q');
    if(!q||e.defaultPrevented||e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
    var key=q.getAttribute('href').slice(1),M=window.esqMq;
    if(!(M&&M.has&&M.has(key))){e.preventDefault();location.href=location.pathname+'?repo=all&all=1&at='+key.slice(2)+'#'+key;}
    else if(q.closest('.sheet')){e.preventDefault();sheet=null;M.open(key);}
  }
  function init(){
    slot=slotNow();if(!slot)return;
    root=slot.closest('.mq');
    document.addEventListener('click',onClick);
    root.addEventListener('keydown',onBlockKey);
    document.addEventListener('focusin',function(e){
      var t=e.target;
      if(t.closest&&slot.contains(t)&&t.closest('.mq-line'))note(t);
      else if(last&&(last.wait||last.el.isConnected))last=null;      /* 떼어 낸 직후의 초점 옮김(셸의 되살리기)은 사람이 떠난 것이 아니다 */
    });
    document.addEventListener('focusout',function(e){
      var el=e.target;if(!last||last.el!==el||e.relatedTarget)return;
      setTimeout(function(){if(last&&last.el===el&&el.isConnected&&document.activeElement!==el)last=null;},0);
    });
    /* `l` — 창 잡기 단계다. 셸 키 층이 `g` 대기를 풀기 전에 보아야 `g` 다음 글자를 먹지 않는다 */
    window.addEventListener('keydown',function(e){
      if(!plain(e)||e.repeat||!keysOn()||(window._kb0&&window._kb0.isEdit(e.target))||letter(e)!=='l'||layered(e.target))return;
      if(!sec()||!stops().length)return;
      e.preventDefault();toLine();
    },true);
    document.addEventListener('mp:swapped',function(e){
      var s=slotNow();if(!s||s===slot)return;
      slot=s;restore();
      if(landing&&e.detail&&e.detail.mine===landing&&!unread())land();      /* 「못 읽음」이면 다음 답을 기다린다 */
    });
    document.addEventListener('wd:regrown',function(){
      var s=slotNow();if(!s||s===slot)return;
      s.replaceWith(slot);
      if(last&&!last.wait)go(last.el);
      pull();
    });
    window.addEventListener('resize',function(){if(open)unfold(open);});
    ['keydown','pointerdown','wheel'].forEach(function(k){
      window.addEventListener(k,function(e){if(e.isTrusted&&!e.repeat)landing=0;},{capture:true,passive:true});
    });
    /* 시트를 닫으면 셸이 쌓은 칸을 비동기로 걷고 그때 주소가 돌아온다 — 닫힌 뒤 잠깐까지 본다 */
    var sh=document.querySelector('.sheet');
    if(sh&&window.MutationObserver)new MutationObserver(function(){
      if(sh.classList.contains('on'))back=true;
      else if(back)setTimeout(function(){if(!sh.classList.contains('on'))back=false;},500);
    }).observe(sh,{attributes:true,attributeFilter:['class']});
    window.addEventListener('hashchange',fromHash);
    fromHash();
    /* 첫 그림은 미리 지어 둔 것일 수 있다(prebuild_worker.py) — 방금 본 이슈와 그 사이의 줄을 모른다. 간격을 기다리지 않고 한 번 받는다 */
    if(!asked)pull();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
