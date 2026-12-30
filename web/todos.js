(function(){
  /* 할 일 한 화면(`/todos`, 이슈 #2145) — 골격(todos.render_page)과 조각 두 자리(`/todos/next?part=top|rep`) 위의 손짓.
     ① 띠 채우기 — 조각이 끼워지면(`.td-frag` 등장) 위 자리의 `data-counts`·`data-halt` 로 갈래 띠를 다시 그린다. 규칙은
        서버 `todos.band_html` 과 같다(안 온 갈래 「불러오는 중」 한 덩어리 → 남은 갈래 칩 → 0건 한 덩어리 → 접어 둠). 갈래
        이름·아이콘은 띠의 `data-k`, 골격이 센 수는 `data-base` 에서 읽는다(두 벌로 적지 않는다). 조각이 실패(`.alert`)나
        경고 띠(`.nx-stale`)로 오면 다섯 갈래 칩은 「못 읽음」. 맡길 거리에 선 이슈(`data-give`)도 위 조각이 싣는다 — 접어 둠·빈 화면
        문장·내 차례 끝 줄의 수와 「판정할 차례」 행의 단추를 채운다(이슈 #20619, 골격은 작업 흐름을 모으지 않는다).
     ② 누름 막기 — 조각이 끼워진 뒤 450ms 는 행 안 단추·링크 누름을 버린다(판단 27, web/sheet.js 의 click 막기 값).
     ③ 판 — 행은 공용 행 → 판 부품이다(이슈 #2308 판단 4·5, web/rowpanel.js 가 이 파일보다 먼저 실린다). 행을 누르면 데스크톱은
        오른쪽 판이 열리고(폰은 누름이 「리포트」·「이슈 열기」 도착지로 가고 길게 누르면 상세 시트 — 이슈 #20169) 주 단추 「했다」·줄 「리포트」·덧줄(합격선·판정·이슈)이 거기 선다. 판은 행의
        원래 폼을 누르므로 아래 ④ 의 제출 처리가 그대로 받는다. 옛 펼침(`.td-x`·`.td-more`)은 판의 덧줄로 옮겼다.
     ④ 10초 유예 — [했다]·[봤음]·「모두 했다」 폼 제출과 왼쪽 밀기는 모두 `esqSwipe.defer` 로 보낸다(판단 8, 데스크톱 단추도
        같은 길). 행을 접고 묶음 머리 수·띠 칩 수를 줄이고, 되돌리기·거절이면 모두 돌린다. 엔진의 성공 판정은 「PRG 리다이렉트가
        이 화면으로 돌아왔다」라 `fmt=json` 을 붙이지 않는다(붙이면 200 JSON 이 거절로 읽혀 행이 되살아난다).
        멈춤 행 밀기(오른쪽 다시 띄우기·왼쪽 대기로/보관)는 옛 「지금」(web/next.js)과 같은 갈래다.
     ⑤ 유예 중 조각 — 기다리는 동작이 있으면 이 스크립트의 조각 다시 받기를 미룬다. frag.js 의 다시 받기(`data-refetch`)가
        그 사이 끼워 넣었으면 접힌 행과 같은 `data-key` 의 행을 다시 접는다(시안 12절 6).
     ⑥ 띠 칩 누름 — 그 묶음으로 부드럽게(움직임 줄이기면 바로) 뛴다. 띠는 sticky — 머리 막대가 붙박이면 그 높이만큼 내린다.
     ⑦ 빈 화면 — 여덟 갈래 모두 0 · 세션 상태 ok(「세는 중」 없음) · 두 조각 읽기 성공일 때만 골격이 숨겨 둔 `.td-empty` 를 편다.
     ⑧ 접은 줄(이슈 #20787) — 묶음 끝 접이(`.td-old`)의 행은 앞의 수에 안 든다. 거기서 「했다」·「봤음」을 누르면 접이의 수와 띠 「접은 할 일」만
        준다. 띠의 그 링크(`a[data-old]`)는 접이를 펴고 그리로 간다.
     주기 새로고침은 없다(12절 3) — 조각은 열 때(frag.js)·bfcache 복귀·유예 동작을 보낸 뒤에만 다시 받는다. j/k 는 행의
     `data-nav-item` 으로 이미 든다. 밀기 엔진(web/swipe.js)이 이 파일보다 먼저 실린다. */
  if(window._td)return;window._td=1;
  var S=window.esqSwipe,root=document.querySelector('.td');if(!S||!root)return;
  var GUARD=450,FIVE=['ask','fail','stall','acct','rep'];
  var STALL={resume:{label:'다시 띄우기',icon:'play_arrow',cls:'go',word:'다시 띄우기 — 10초 뒤 다음 회차를 띄운다'},
             park:{label:'대기로',icon:'pause',cls:'put',word:'대기로 둔다'},
             archive:{label:'보관',icon:'inventory_2',cls:'put',word:'보관한다'}};
  /* 다른 PC 에 뜰 행이면 밀기의 글도 그 PC 를 말한다 — 폼의 `pc` 칸이 그 이름이다(이슈 #20676) */
  function atPc(a,f){
    var p=a&&f&&f.querySelector('input[name="pc"]');
    return p&&p.value?{label:p.value+' 에 '+a.label,icon:a.icon,cls:a.cls,word:p.value+' 에 '+a.word}:a;
  }
  function json(s,d){try{return JSON.parse(s);}catch(e){return d;}}
  function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}

  /* ── ① 띠 ── */
  var band=root.querySelector('.td-band');
  var K=json(band&&band.getAttribute('data-k'),[]);          /* [[갈래, 이름, 아이콘], …] — todos_model.KINDS 순 */
  var base=json(band&&band.getAttribute('data-base'),{});    /* 골격이 센 수(리포트 할 일·내 차례 이슈) */
  var foldedLi=band?band.querySelector('li[data-folded]'):null,foldedHtml=foldedLi?foldedLi.outerHTML:'';
  var frag={counts:null,halt:'',dfr:null,give:null,bad:{top:false,rep:false},got:{top:false,rep:false}};
  var emptyEl=root.querySelector('.td-empty'),tailEl=emptyEl&&emptyEl.querySelector('[data-fold]'),tailHtml=tailEl?tailEl.innerHTML:'';
  var adj=[];   /* 화면이 먼저 뺀 수 {k, n, st:'pend'|'sent', at} — 되돌리면 빠지고, 서버가 안 수를 받으면 걷힌다 */
  var SPIN='<span class="msr spin" aria-hidden="true">progress_activity</span>';
  function ic(k,icon){return '<span class="k-'+k+'"><span class="msr" aria-hidden="true">'+esc(icon)+'</span></span>';}
  function counts(){
    var c={};Object.keys(base).forEach(function(k){c[k]=base[k];});
    if(frag.bad.top||frag.bad.rep)FIVE.forEach(function(k){c[k]='failed';});
    else if(frag.counts)FIVE.forEach(function(k){if(k in frag.counts)c[k]=frag.counts[k];});
    adj.forEach(function(a){if(typeof c[a.k]==='number')c[a.k]=Math.max(0,c[a.k]-a.n);});
    return c;
  }
  /* 접어 둠 — 골격 글(띠의 덩어리, 빈 화면 문장의 끝 말)에서 위 조각이 와야 아는 링크 둘을 고친다. 「밀어 둔 결정」(`a[data-dfr]`)은
     `data-dfr`(답 기다림 행에 선 이슈의 결정을 뺀 id 목록, 서버 `todos._deferred_left` — 묶음 끝 줄과 같은 목록)로 수와 `?d=` 를 줄이고,
     「맡길 거리」(`a[data-give]`)는 `data-give` 의 수를 붙인다. 목록이 비면 링크(와 옆 「 · 」)를 걷고, 남는 링크가 없으면 글째 걷는다.
     새 링크를 짓지 않는다. */
  function foldNow(h){
    function put(re,ids,fn){
      var m=ids&&re.exec(h);if(!m)return;
      h=ids.length?h.replace(m[0],fn(m[0])):h.replace(' · '+m[0],'').replace(m[0]+' · ','').replace(m[0],'');
    }
    /* 접은 할 일 — 화면이 먼저 뺀 몫을 덜고, 다 빠지면 링크를 걷는다 */
    var o=/<a data-old[^>]*>[\s\S]*?<\/a>/.exec(h),left=o?+(/(?:class="num">)(\d+)/.exec(o[0])||[0,0])[1]:0;
    adj.forEach(function(a){if(a.k==='old-todo')left-=a.n;});
    put(/<a data-old[^>]*>[\s\S]*?<\/a>/,o?(left>0?[left]:[]):null,function(a){return a.replace(/(<span class="num">)\d+/,'$1'+left);});
    put(/<a data-dfr[^>]*>[\s\S]*?<\/a>/,frag.dfr,function(a){
      return a.replace(/([?&]d=)\d+/,'$1'+(+frag.dfr[0])).replace(/(<span class="num">)\d+/,'$1'+frag.dfr.length);});
    put(/<a data-give[^>]*>[\s\S]*?<\/a>/,frag.give,function(a){return a.replace('</a>',' '+giveNum()+'</a>');});
    return /<a /.test(h)?h:'';
  }
  function giveNum(){return '<span class="num">'+frag.give.length+'</span>';}
  /* 내 차례 묶음 — 끝 줄의 수(0 이어도 선다)와 「판정할 차례」 행의 단추. 맡길 거리에 선 이슈면 그 화면의 그 행으로, 아니면 골격대로 이슈로 간다 */
  function drawGive(){
    var foot=root.querySelector('.td-gfoot a[data-give]');
    if(foot&&frag.give)foot.innerHTML='맡길 거리 '+giveNum()+'건';
    [].forEach.call(root.querySelectorAll('a[data-give-href]'),function(a){
      var t=a.lastChild,on=!!frag.give&&frag.give.indexOf(+a.closest('.td-row').getAttribute('data-iid'))>=0;
      if(!a._was)a._was=[a.getAttribute('href'),t.nodeValue];
      a.setAttribute('href',on?a.getAttribute('data-give-href'):a._was[0]);
      t.nodeValue=on?' '+a.getAttribute('data-give-word'):a._was[1];
    });
  }
  function drawBand(){
    if(!band)return;
    var c=counts(),lead='',on='',zero=[],h='';
    var pend=K.filter(function(x){return !(x[0] in c);});
    if(pend.length)lead='<li data-pending data-kinds="'+pend.map(function(x){return x[0];}).join(' ')+'"><span class="td-unk">'+SPIN
      +esc(pend.map(function(x){return x[1];}).join('·'))+' 불러오는 중</span></li>';
    K.forEach(function(x){
      var k=x[0],name=esc(x[1]);if(!(k in c))return;
      var v=c[k],halt=k==='fail'&&frag.halt&&!frag.bad.top&&!frag.bad.rep;
      if(v===null)on+='<li data-kind="'+k+'"><span class="td-unk" title="세션 상태를 모으는 중">'+ic(k,x[2])+name+' 세는 중</span></li>';
      else if(v==='failed')on+='<li data-kind="'+k+'"><span class="td-unk" title="이 묶음을 읽지 못했다">'+ic(k,x[2])+name+' 못 읽음</span></li>';
      else if(v||halt){
        var label=name+' '+(+v)+'건'+(halt?' · 정지':'')+' — 그 묶음으로';
        on+='<li data-kind="'+k+'"><a class="td-chip" href="#td-'+k+'" aria-label="'+label+'" title="'+label+'">'+ic(k,x[2])
          +'<span class="td-lbl">'+name+'</span> <b class="num">'+(+v)+'</b>'+(halt?' · 정지':'')+'</a></li>';
      }else zero.push(x);
    });
    h=lead+on;
    if(zero.length)h+=(h?'<li class="td-sep" aria-hidden="true"></li>':'')+'<li data-zero data-kinds="'
      +zero.map(function(x){return x[0];}).join(' ')+'"><span class="td-zero" title="지금 없는 갈래">0건 '
      +esc(zero.map(function(x){return x[1];}).join('·'))+'</span></li>';
    var fold=foldNow(foldedHtml);
    if(fold)h+=(h?'<li class="td-sep" aria-hidden="true"></li>':'')+fold;
    var ul=band.querySelector('ul');if(ul&&ul.innerHTML!==h)ul.innerHTML=h;
    if(tailEl)tailEl.innerHTML=foldNow(tailHtml);
    /* 빈 화면(판단 20) — 여덟 갈래가 모두 0(null 「세는 중」·「못 읽음」이 아니고)이고 두 조각을 다 읽었고 머지 큐가 안 멈췄을 때만
       (정지는 수가 0 이어도 조각이 「머지 큐 정지」 묶음·행을 그린다). 서버가 숨겨 둔 문장을 편다. 화면이 먼저 뺀 수(유예 중 「했다」)로 0 이 된 것도 같다 — 되돌리면 다시 숨는다 */
    var empty=frag.got.top&&frag.got.rep&&!frag.bad.top&&!frag.bad.rep&&!frag.halt&&K.every(function(x){return c[x[0]]===0;});
    if(emptyEl)emptyEl.hidden=!empty;
    root.classList.toggle('td-is-empty',empty);
  }

  /* ── ② 누름 막기 · ⑤ 끼워진 조각 ── */
  var guardUntil=0;
  document.addEventListener('click',function(e){
    /* 판(web/rowpanel.js)·시트가 대신 누르는 원래 단추(스크립트 누름, isTrusted 거짓)는 막지 않는다 — 사람은 판의 줄을 눌렀다 */
    if(Date.now()>=guardUntil||!e.isTrusted||!e.target||!e.target.closest)return;
    var row=e.target.closest('.td .td-row');if(!row||!e.target.closest('a,button,summary,input,label,select'))return;
    e.preventDefault();e.stopImmediatePropagation();
  },true);
  var gone={};   /* data-key → 접은 동작 — 다시 끼워진 조각의 같은 행을 다시 접는다 */
  function oldOf(row){return row.closest('.td-old');}
  function headOf(row){var old=oldOf(row),sec=row.closest('.td-sec');return old?old.querySelector('summary .td-n'):sec?sec.querySelector('.td-gh .td-n'):null;}
  function bumpHead(el,by){if(!el)return;var n=parseInt(el.textContent,10);if(isNaN(n))return;
    el.textContent=String(Math.max(0,n+by))+el.textContent.replace(/^\s*\d+/,'');}
  function shownRow(r){return r.getClientRects().length>0;}
  function refold(node){
    [].forEach.call(node.querySelectorAll('.td-row[data-key]'),function(r){
      var a=gone[r.getAttribute('data-key')];if(!a||r.hidden)return;
      r.hidden=true;bumpHead(headOf(r),-1);a.refolded.push(r);
      /* 묶음의 마지막 보이는 행이었으면 묶음을 숨긴다 — 엔진 `fold` 가 빈 카드를 숨기는 것과 같다(머리 「0」만 남지 않게) */
      var sec=r.closest('.td-sec');
      if(sec&&!sec.hidden&&!sec.querySelector('.td-old')&&![].some.call(sec.querySelectorAll('.td-row'),shownRow)){sec.hidden=true;a.secs.push(sec);}
    });
  }
  function seenFrag(n){
    var part=n.getAttribute('data-part')||'top';
    var failed=!!n.querySelector(':scope > .alert'),stale=!!n.querySelector('.nx-stale');
    frag.bad[part]=failed||stale;frag.got[part]=true;
    if(part==='top'&&!failed){
      frag.counts=json(n.getAttribute('data-counts'),null);frag.halt=n.getAttribute('data-halt')||'';
      var dfr=json(n.getAttribute('data-dfr'),null);frag.dfr=Array.isArray(dfr)?dfr:null;
      frag.give=json(n.getAttribute('data-give'),null);drawGive();
    }
    var since=n._tdAt;   /* 이 스크립트가 받은 조각이면 받기 시작한 때 — 그 전에 보낸 동작은 서버가 이미 안다 */
    if(since){
      if(part==='top'&&!failed)adj=adj.filter(function(a){return !(a.st==='sent'&&a.at<=since&&FIVE.indexOf(a.k)>=0);});
      Object.keys(gone).forEach(function(key){var a=gone[key];if(a.st==='sent'&&a.at<=since)delete gone[key];});
    }
    refold(n);
    guardUntil=Date.now()+GUARD;
    drawBand();
  }
  function partOf(el){var m=/[?&]part=(\w+)/.exec(el.getAttribute('data-frag')||el.getAttribute('data-src')||'');return m?m[1]:'top';}
  if(window.MutationObserver)new MutationObserver(function(ms){
    var redraw=false;
    ms.forEach(function(m){
      if(m.type==='attributes'){   /* frag.js 가 자리를 경고 상자(`.alert`)로 바꿨다 — 조각을 못 받았다 */
        var t=m.target;if(t.classList&&t.classList.contains('alert')&&t.hasAttribute('data-frag')){frag.bad[partOf(t)]=true;frag.got[partOf(t)]=true;redraw=true;}
        return;
      }
      [].forEach.call(m.addedNodes,function(n){
        if(n.nodeType!==1)return;
        if(n.matches('.td-frag'))seenFrag(n);
        else [].forEach.call(n.querySelectorAll('.td-frag'),seenFrag);
      });
    });
    if(redraw)drawBand();
  }).observe(root,{childList:true,subtree:true,attributes:true,attributeFilter:['class']});

  /* 다시 받기 — 조각 뿌리의 data-src. 기다리는 동작이 있으면 미뤘다가 그것이 끝난 뒤 받는다.
     이 스크립트가 끼운 조각은 frag.js 를 거치지 않으므로 서버의 다시 받기 약속(`data-refetch` — 세션 상태 모름·경고 띠·실패)을
     여기서 지킨다: frag.js 와 같은 상한(4000·2^n ms 뒤, n<4 — 주기 새로고침 아님), 끝내 못 받으면 `data-giveup` 글 + 「다시 읽기」(이슈 #20506).
     받기 실패(연결·5xx)도 같은 상한으로 다시 받는다. 자리마다 가장 나중 사슬 하나만 이어 간다(`chain`).
     frag.js 가 앞서 건 다시 받기 사슬은 frag.js 를 고치지 않고는 멈출 수 없다 — 그 사슬은 문서에서 떨어진 옛 뿌리를 갈아 끼우려
     해서(부모 없는 `replaceWith` 는 아무 일도 안 한다) 화면은 바뀌지 않고, 남은 횟수(최대 4번)만큼 GET 만 나간다. */
  var want={},chain={};
  function current(part){return root.querySelector('.td-frag[data-part="'+part+'"][data-src]');}
  function giveup(node){
    if(!node)return;
    var b=node.querySelector('.busy');if(b)b.textContent=' · 갱신 지연 — 새로고침으로 확인';
    var g=node.querySelector('[data-giveup]');
    if(g){g.textContent=g.getAttribute('data-giveup')+' ';
      g.insertAdjacentHTML('beforeend','<a class="btn ghost sm" href="" data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 읽기</a>');}
  }
  function refetch(part,n){
    n=n||0;
    if(S.pending()){if(!(part in want))want[part]=n;return;}
    var node=current(part);if(!node)return;
    var me=chain[part]=(chain[part]||0)+1,at=Date.now();
    function again(){
      if(chain[part]!==me)return;
      if(n<4)setTimeout(function(){if(chain[part]===me)refetch(part,n+1);},4000*Math.pow(2,n));
      else giveup(current(part));
    }
    fetch(node.getAttribute('data-src'),{credentials:'same-origin',cache:'no-store'}).then(function(r){
      if(!r.ok)throw new Error(r.status);return r.text();
    }).then(function(h){
      if(chain[part]!==me)return;
      var t=document.createElement('template');t.innerHTML=h;
      var nn=t.content.firstElementChild,cur=current(part);if(!nn||!cur)return;
      nn._tdAt=at;cur.replaceWith(nn);
      if(window._keepTab)_keepTab(nn,cur);                   /* 편 접이(「접은 리포트」)는 펴진 채로 — 여러 건을 훑는 동안 닫히지 않게 */
      if(nn.hasAttribute('data-refetch'))again();
    }).catch(again);
  }
  function flush(){if(S.pending())return;var w=want;want={};Object.keys(w).forEach(function(p){refetch(p,w[p]);});}

  /* ── ④ 10초 유예 ── */
  function leadOf(row){
    var b=row.querySelector('.rp-t b'),t=(b?b.textContent:(row.querySelector('.rp-t')||row).textContent).trim();
    return t.length>24?t.slice(0,23)+'…':t;
  }
  function retire(f,row,o){
    row=row||f.closest('.td-row');if(!row)return false;
    var rows=o.rows||[row],head=headOf(row),k=row.getAttribute('data-kind');
    var a={k:oldOf(row)?'old-'+k:k,n:rows.length,st:'pend',at:0,refolded:[],secs:[]};adj.push(a);
    rows.forEach(function(r){gone[r.getAttribute('data-key')]=a;});
    var extra=rows.filter(function(r){return r!==row;}).map(function(r){return S.fold(r,{nums:[head]});});
    drawBand();
    function back(){
      extra.forEach(function(fn){fn();});
      a.secs.forEach(function(sec){sec.hidden=false;});
      /* 되돌린 행의 묶음을 직접 편다 — 그 묶음을 숨긴 것이 앞선 동작의 `secs` 일 수 있다 */
      a.refolded.forEach(function(r){r.hidden=false;bumpHead(headOf(r),1);var sec=r.closest('.td-sec');if(sec)sec.hidden=false;});
      rows.forEach(function(r){delete gone[r.getAttribute('data-key')];});
      adj=adj.filter(function(x){return x!==a;});drawBand();flush();
    }
    S.defer(f,{row:row,text:o.text,sentText:o.sentText,why:o.why,nums:[head],card:o.card&&!row.closest('.td-sec').querySelector('.td-old')?row.closest('.td-sec'):null,rows:'.td-row',
      onUndo:back,onFail:back,onSent:function(how){
        a.st='sent';a.at=Date.now();
        if(FIVE.indexOf(k)<0)rows.forEach(function(r){delete gone[r.getAttribute('data-key')];});   /* 골격 행은 다시 안 끼워진다 */
        if(how!=='beacon'&&o.refetch)o.refetch.forEach(function(p){if(!(p in want))want[p]=0;});
        flush();
      }});
    return true;
  }
  function done(f,row){
    var ids=[].map.call(f.querySelectorAll('input[name="id"]'),function(i){return i.value;});
    /* 보이는 행만 — 이미 접혀 기다리는(또는 보낸) 행을 두 번 접지 않는다. 밀린 행은 옮겨졌어도 상자가 있다 */
    var rows=ids.map(function(id){return root.querySelector('.td-row[data-key="todo-'+id+'"]');})
      .filter(function(r){return r&&r.getClientRects().length>0;});
    if(row&&rows.indexOf(row)<0)rows.unshift(row);
    if(!rows.length)return false;
    var iid=rows[0].getAttribute('data-iid'),many=rows.length>1;
    var what=many?'#'+iid+' 할 일 '+rows.length+'건':leadOf(rows[0]);
    return retire(f,rows[0],{rows:rows,text:'했다 — '+what,sentText:'했다 — '+what+' · 이미 보냈다'});
  }
  function seen(f,row){
    row=row||f.closest('.td-row');if(!row)return false;
    var what=leadOf(row);
    return retire(f,row,{text:'봤음 — '+what,sentText:'봤음 — '+what+' · 이미 보냈다',card:true,refetch:['top','rep']});
  }
  function stall(f,row,a){
    var iid=row.getAttribute('data-iid')||'';
    return retire(f,row,{text:'#'+iid+' '+a.word,sentText:'#'+iid+' '+a.label+' — 이미 보냈다',card:true,refetch:['top']});
  }
  /* 내 차례 이슈 「완료」(이슈 #20074) — 상태 폼(`/issues/N/state`, 끝난 방식 완료)을 같은 10초 유예로 보낸다. 거절 화면(닫기 전 경고·
     그새 바뀐 상태)이 오면 그 화면 경고 상자의 머리 글을 토스트로 보이고 행을 되살린다 */
  function alertOf(h){var t=document.createElement('template');t.innerHTML=h;var b=t.content.querySelector('.alert b');if(!b)return '';
    [].forEach.call(b.querySelectorAll('.msr'),function(x){x.remove();});      /* 아이콘 글자(ligature)는 글이 아니다 */
    return b.textContent.trim()+' — 행을 되살렸다. 이슈에서 확인한다';}
  function close(f,row){
    row=row||f.closest('.td-row');if(!row)return false;
    var iid=row.getAttribute('data-iid')||'';
    /* 기술지원 이슈(`data-field`)는 밀어 닫아도 경고 한 줄이 보이게 토스트에 잇는다. 마지막 행이면 묶음째 접는다(`card`) */
    var fw=f.hasAttribute('data-field')?' · 기술지원 「마무리」를 건너뛴다':'';
    return retire(f,row,{text:'#'+iid+' 완료로 닫는다'+fw,sentText:'#'+iid+' 완료로 닫았다 — 이미 보냈다',why:alertOf,card:true});
  }
  function isDone(f){try{return /\/todos\/done$/.test(new URL(f.action,location.href).pathname);}catch(e){return false;}}
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||!f.closest||!f.closest('.td')||e.defaultPrevented)return;
    var ok=f.matches('form[data-seen]')?seen(f):f.matches('form[data-close]')?close(f):isDone(f)?done(f):null;
    if(ok)e.preventDefault();
  });

  /* 밀기 — 폰 판정일 때만(엔진 몫). 표식은 행의 `data-swipe-l|r`(동작 이름), 그 동작의 폼은 행 안 `form[data-sw]` */
  S.bind('.td','.td-row[data-swipe-l],.td-row[data-swipe-r]',function(row,dir){
    var name=row.getAttribute(dir==='l'?'data-swipe-l':'data-swipe-r'),f;
    if(name==='done'){f=row.querySelector('form[data-sw="done"]');if(!f)return null;
      return {label:'했다',icon:'check',cls:'go',run:function(){if(window.esqRowPanel)esqRowPanel.swiped();done(f,row);}};}
    if(name==='close'){f=row.querySelector('form[data-close]');if(!f)return null;
      return {label:'완료',icon:'check_circle',cls:'go',run:function(){if(window.esqRowPanel)esqRowPanel.swiped();close(f,row);}};}
    if(name==='seen'){f=row.querySelector('form[data-seen]');if(!f)return null;
      return {label:'봤음',icon:'visibility',cls:'go',run:function(){seen(f,row);}};}
    var a=STALL[name];f=a?row.querySelector('form[data-sw="'+name+'"]'):null;if(!f)return null;
    a=atPc(a,f);
    return {label:a.label,icon:a.icon,cls:a.cls,run:function(){stall(f,row,a);}};
  });

  /* ── ⑥ 띠 칩 → 그 묶음 · 띠 붙는 자리 ── */
  /* 접은 줄로 — 띠와 빈 화면 문장의 「접은 할 일」 */
  root.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a[data-old]'),box=a&&document.getElementById(a.getAttribute('href').slice(1));if(!box)return;
    e.preventDefault();box.open=true;
    box.scrollIntoView({behavior:S.still()?'auto':'smooth',block:'start'});
    var s=box.querySelector('summary');if(s)s.focus({preventScroll:true});
  });
  if(band)band.addEventListener('click',function(e){
    var a=e.target.closest&&e.target.closest('a.td-chip[href^="#"]');if(!a)return;
    var sec=document.getElementById(a.getAttribute('href').slice(1));if(!sec)return;
    e.preventDefault();
    sec.scrollIntoView({behavior:S.still()?'auto':'smooth',block:'start'});
    var h=sec.querySelector('h2');if(h){h.setAttribute('tabindex','-1');h.focus({preventScroll:true});}
  });
  function pin(){
    if(!band)return;var top=document.querySelector('.top'),y=0;
    if(top){var p=getComputedStyle(top).position;if(p==='fixed'||p==='sticky')y=Math.round(top.getBoundingClientRect().height);}
    /* 폰은 필터 칸이 띠 위 전체 폭이다 — 칸 높이만큼 덜 붙어 칸은 밀려나고 갈래 줄만 남는다 */
    var fb=band.querySelector('.fbox-bar');
    if(fb&&window.matchMedia&&window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches){var cs=getComputedStyle(fb);y-=Math.round(fb.offsetHeight+(parseFloat(cs.marginTop)||0)+(parseFloat(cs.marginBottom)||0));}
    band.style.top=y?y+'px':'';
  }
  pin();window.addEventListener('resize',pin);

  /* 이 스크립트보다 먼저 끼워진 조각이 있으면 지금 읽는다 */
  [].forEach.call(root.querySelectorAll('.td-frag'),seenFrag);

  /* bfcache 로 돌아오면 두 조각을 다시 받는다(떠날 때 기다리던 동작은 엔진이 beacon 으로 이미 보냈다) */
  window.addEventListener('pageshow',function(e){if(e.persisted){refetch('top',0);refetch('rep',0);}});
})();
