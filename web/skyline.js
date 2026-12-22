(function(){
  /* 탭 줄 맞춤(이슈 #20485 5-3) — `flow.js` 의 `tabsFit` 과 같은 식이다. 좁은 폭에서는 탭 줄이 줄 안에서 옆으로 밀리므로(CSS `nav.wf-tabs`) 켜진 「스카이라인」을
     보이는 자리로 옮기고, 더 밀 수 있는 쪽 끝을 `data-ov` 로 알려 흐리게 한다. 이 화면은 `flow.js` 를 안 싣는다 */
  var tabsMoved=false;      /* 사람이 줄을 밀었으면 다시 켜진 탭으로 되돌리지 않는다(수 칸이 갱신될 때마다 부르므로) */
  function tabsFit(){
    var n=document.querySelector('nav.wf-tabs');
    if(!n)return;
    var s=n.querySelector('a[aria-selected=true]');
    if(s&&!tabsMoved&&n.scrollWidth>n.clientWidth){
      var nr=n.getBoundingClientRect(),sr=s.getBoundingClientRect();
      if(sr.left<nr.left||sr.right>nr.right)n.scrollLeft+=(sr.left+sr.width/2)-(nr.left+nr.width/2);
    }
    tabsMark(n);
  }
  /* 더 밀 수 있는 쪽 끝 표시만 — 사람이 줄을 밀 때(`scroll`)는 켜진 탭으로 되돌리지 않는다 */
  function tabsMark(n){
    var l=n.scrollLeft>1,r=n.scrollLeft+n.clientWidth<n.scrollWidth-1;
    if(l||r)n.setAttribute('data-ov',(l?'l':'')+(r?'r':''));else n.removeAttribute('data-ov');
  }
  var n=document.querySelector('nav.wf-tabs');
  if(!n)return;
  n.addEventListener('scroll',function(){tabsMark(n);},{passive:true});
  ['wheel','touchstart','pointerdown'].forEach(function(t){n.addEventListener(t,function(){tabsMoved=true;},{passive:true});});
  window.addEventListener('resize',function(){tabsMoved=false;tabsFit();});
  tabsFit();
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(tabsFit);
})();
(function(){
  /* 이슈 스카이라인(`/skyline`, 이슈 #20328 판 2) — 열린 이슈를 단계 칸마다 건물로, 높이는 그 단계에 머문 시간(로그 축).
     값은 `skyline_page.reply`(쪽 뿌리 `data-cfg.src`)가 30초마다 주는 모형 그대로다. 판단(기준선·넘음·병목·무리·문제·되돌이 낱말·
     축 끝·차례)은 모두 서버 모형(`skyline_model.build`)이 했고, 이 파일은 자리를 재서 그리기만 한다. 시안 `mockup-r4/src/sky.js` 의
     지금 보기 몫을 옮겼다.
     - 다시 보기(판 3): 시간 띠(`#sk-band`, `role=slider`)와 재생 조작. 들어갈 때마다 `?replay=1` 로 사건 목록 통째(`skyline_replay.build`)를
       받고, 시각 T 의 상태 = `init` 에 `at <= T` 인 사건의 `set` 을 차례로 덮은 것(`skyline_replay.apply` 와 같은 일, 규칙 없음). 그 상태로
       지금 모형과 같은 꼴의 모형(`repModel`)을 지어 같은 그리기 함수에 넘긴다(기준선·축은 지금 모형 것). 끝에 닿으면 지금 보기로 돌아온다 —
       서버의 창 끝 맞춤 사건이 그 둘을 같게 한다. 칸 폭은 창 안 최대 건수(`stages[].maxn`)라 재생 중 안 움직인다.
     - 데스크톱: 칸 누름 = 그 단계 목록(행 → 판 공용 부품 `esqRowPanel.show`, 행은 화면 밖 `#sk-rows`), 건물 누름 = 같은 목록에서
       그 이슈에 포커스. 판을 닫으면(Esc) 포커스는 그 칸으로 돌아온다. 폰 세로는 단계를 줄로 눕히고(R4-7) 줄 누름 = 아래 시트.
     - 키: Tab 단계 칸 → 시간 띠 → 문제 줄 → 아래 줄, Enter 목록, Esc 닫고 그 칸, `w` 전광판(Esc·`w` 로 나옴), `t` 보기 바꾸기,
       Space 재생·멈춤, ←→ 사건 하나씩, Home·End 처음·끝(R4-25). 탭 옮김은 Tab·Enter·`g i` 다 — ←→ 는 이 화면에서 사건 옮김이다.
     - 전광판(R4-19·R4-20): 번인 옮김 2px 아홉 자리(설정 `stagemap.wall_shift`), 밤 흐림(`stagemap.wall_night`), Wake Lock(보이면 다시
       요청), 전체 화면은 단추를 누를 때만. 누름은 일을 열지 않고 아래 줄을 잠깐 보인다. 순환(R4-18): 지금 `wall_now_s` 초 → 창 전체를
       `wall_replay_s` 초에 한 번 → 지금(설정 `stagemap.wall_cycle`, 움직임 줄이기면 지금만).
     손맛 값은 `esqFeel.K` 의 `sky*` 다(web/feel.js). */
  var root=document.getElementById('sky-root');
  if(!root||root._sky)return;root._sky=1;
  var CFG={};try{CFG=JSON.parse(root.getAttribute('data-cfg')||'{}');}catch(x){}
  var SET=CFG.set||{},FK=(window.esqFeel&&window.esqFeel.K)||{};
  var KK={fly:FK.skyFly||700,grow:FK.skyGrow||300,pulse:FK.skyPulse||600,loop:FK.skyLoop||900,peek:FK.skyPeek||5000,shift:FK.skyShift||60000};
  var SHIFTS=[[0,0],[2,0],[2,2],[0,2],[-2,2],[-2,0],[-2,-2],[0,-2],[2,-2]];   /* 번인 옮김 폭 2px — 안전 막이라 코드 상수 */
  var $=function(id){return document.getElementById(id);};
  var stage=$('sk-stage'),topEl=$('sk-top'),foot=$('sk-foot'),rowsBox=$('sk-rows'),band=$('sk-band');
  var reduce=window.matchMedia?matchMedia('(prefers-reduced-motion:reduce)'):{matches:false};
  var GS={session:'s-work',wait:'s-wait',idle:'s-stop'};
  var PS={me:['p-me','사람 답'],red:['p-red','머지 빨강'],conflict:['p-conflict','충돌 기다림'],limit:['p-limit','한도']};
  var PORDER=['me','red','conflict','limit'];
  var D=null,rowsHTML='',ok=true,err='',old=false,lastOk=0,dataAt='',pollT=0,busy=false;
  var kiosk=false,wake=null,wentFs=false,shiftI=0,shiftT=0,peekT=0,nightT=0;
  var BAR={},lastHz=null,measure=null;
  /* 다시 보기 — D 는 그리는 모형(지금 보기면 NOWM, 다시 보기면 T 의 모형). RP 는 받은 사건 목록(들어갈 때마다 새로), cur 는 T 의 상태 */
  var NOWM=null,BAND=null,REPERR='',view='now',RP=null,T=0,ei=0,cur={},LC={},RC={},NEWN=0;
  var playing=false,playLen=0,lastF=0,lastDraw=0,pend=null,fetching=false,cycT=0,lockTop=0,footMin=0,drag=null,bandKey='',gen=0,raf=0;
  var LIVE={session:1,wait:1,idle:1},GN={session:'일하는 중',wait:'기다림',idle:'멈춤'};
  root.style.setProperty('--fly',KK.fly+'ms');root.style.setProperty('--grow',KK.grow+'ms');root.style.setProperty('--pulse',KK.pulse+'ms');

  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function icon(n,c){return '<span class="msr'+(c?' '+c:'')+'" aria-hidden="true">'+n+'</span>';}
  function sh(k){return '<i class="sk-sh '+k+'" aria-hidden="true"></i>';}
  function md(s){return String(s||'').slice(5,16).replace('T',' ');}
  function ms(s){return s?new Date(s).getTime():NaN;}   /* 서버 시각 글은 「YYYY-MM-DDTHH:MM:SS」(오프셋 없음) — 이 기기 지역 시각으로 읽는다 */
  function pad2(n){return (n<10?'0':'')+n;}
  function isoOf(t){var d=new Date(t);return d.getFullYear()+'-'+pad2(d.getMonth()+1)+'-'+pad2(d.getDate())+'T'+pad2(d.getHours())+':'+pad2(d.getMinutes())+':'+pad2(d.getSeconds());}
  function dur(m){if(m==null)return '모름';m=Math.max(0,m);return m<60?Math.round(m)+'분':m<1440?Math.round(m/60)+'시간':Math.round(m/1440)+'일';}
  function isLand(){return innerWidth>innerHeight;}
  function lowLand(){return isLand()&&innerHeight<560;}   /* `.short` 와 같은 문턱 */
  function textW(t){
    if(!measure){measure=document.createElement('canvas').getContext('2d');var cs=getComputedStyle(root);measure.font=cs.fontSize+' '+cs.fontFamily;}
    return measure.measureText(t).width;
  }
  function hitOf(R){return function(q){return q.l<R.r&&q.r>R.l&&q.t<R.b&&q.b>R.t;};}

  /* ── 뿌리 자리 — 본문 칸 온 폭(쪽 좌우 여백을 음수 여백으로 먹는다)에 머리 아래부터 창 바닥(폰은 하단 탭 위)까지 한 장의 어두운 면.
        쪽 스크롤은 없다(전광판은 CSS 가 덮는다). 셸의 쪽 아래 여백은 CSS 가 이 쪽에서만 0 으로 둔다(`body:has(>#sky-root)`) ── */
  var MIN_H=200;
  function fit(){
    if(kiosk){root.style.height='';root.style.marginLeft=root.style.marginRight='';return;}
    /* 먹을 여백은 셸 거터(`--gut`, 레일이 서는 폭) — 없으면(폰) 쪽 왼쪽 여백. 오른쪽 쪽 여백은 목록 판이 열리면 판 폭까지 커지니 읽지 않는다 */
    var px=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--gut'))||parseFloat(getComputedStyle(document.body).paddingLeft)||0;
    root.style.marginLeft=root.style.marginRight=(-px)+'px';
    var nav=document.querySelector('body > nav:not(.wf-tabs)'),nr=nav&&nav.getBoundingClientRect(),
        bot=nr&&nr.height>0&&nr.top<innerHeight&&getComputedStyle(nav).position==='fixed'?nr.top:innerHeight;
    var top=root.getBoundingClientRect().top+(window.scrollY||0);
    /* 하한은 MIN_H — 눕힌 폰(390 높이)은 머리·하단 탭을 빼면 약 270px 이라 더 큰 하한은 판을 하단 탭 밑으로 밀어 전광판 단추를 가린다 */
    var h=Math.max(MIN_H,Math.floor(bot-top));root.style.height=h+'px';
    var over=document.documentElement.scrollHeight-innerHeight;
    if(over>0)root.style.height=Math.max(MIN_H,h-over)+'px';
  }

  /* ── 축 — 모형이 준 바닥·위 끝 사이 로그 ── */
  function yA(m){var a=D.axis;return Math.min(1,Math.max(0,Math.log(Math.max(m||0,a.lo)/a.lo))/Math.log(a.hi/a.lo));}

  /* ── 자리 — 칸(눕히면 줄) 폭은 창 안 최대 건수(`maxn`, R4-8)에 비례, 최소는 머리 글. 다시 보기 중에도 같은 값이라 칸이 안 움직인다 ── */
  function solve(K,cnt,avail,minOf,maxS){
    var fixed={},s=0;
    for(var it=0;it<6;it++){
      var free=avail,sl=0,ch=false;
      K.forEach(function(k){if(fixed[k])free-=minOf(k);else sl+=cnt[k];});
      s=free/Math.max(1,sl);
      K.forEach(function(k){if(!fixed[k]&&cnt[k]*s<minOf(k)){fixed[k]=1;ch=true;}});
      if(!ch)break;
    }
    s=Math.min(s,maxS);
    var e={},used=0;K.forEach(function(k){e[k]=fixed[k]?minOf(k):cnt[k]*s;used+=e[k];});
    var extra=Math.max(0,avail-used)/K.length;K.forEach(function(k){e[k]+=extra;});
    return {s:s,e:e};
  }
  function barSize(s){var bw=Math.max(4,Math.round(s*0.72));return {bw:bw,cs:Math.min(12,Math.max(6,bw))};}
  function geo(sky){
    var r=sky.getBoundingClientRect(),W=r.width,H=r.height,K=D.stages.map(function(s){return s.k;});
    var cnt={},S={},NS={};D.stages.forEach(function(s){cnt[s.k]=Math.max(1,s.maxn!=null?s.maxn:s.n);S[s.k]=s;});
    /* 되돌이 줄 수(줄 최소 높이·땅 밑 칸)는 지금 모형 것 — 되돌이는 창 끝에 가장 많아 다시 보기 중 줄이 커졌다 줄었다 하지 않는다 */
    (NOWM||D).stages.forEach(function(s){NS[s.k]=s;});
    var nLoops=function(k){return Math.max((NS[k]||S[k]).loops.length,S[k].loops.length);};
    var pad2=16,gap2=8,sw=W>=1000?80:88;
    /* 칸 최소 폭은 시안 규칙 그대로 112 — 머리 글 폭으로 늘리면 건수 적은 칸이 폭을 먹어 건물이 가늘고 성기다(#20328 판 2 눈 점검).
       머리 글이 넘치면 그 칸 머리만 두 줄로 접힌다(`stk`). 목록 판이 열려 좁으면 글 폭만큼만 쥔다(「넘음 · 기준」이 두 줄) */
    var minOf=function(k,tight){var s=S[k];
      if(tight)return Math.min(240,Math.max(80,textW(s.k+(s.bn?' · 병목':''))+8,textW('넘음 '+s.over)+8,textW('기준 '+(s.base_txt||''))+8));
      return 112;};
    var availV=W-pad2*2-sw-gap2*K.length;
    var sumMin=function(t){return K.reduce(function(a,k){return a+minOf(k,t);},0);};
    var tight=sumMin(false)>availV;
    /* 세로 화면은 늘 눕힌다. 가로여도 좁아서(목록 판) 줄여 본 최소 폭 합도 안 들어가면 눕힌다 */
    var hz=!isLand()||(tight&&sumMin(true)>availV);
    var g,B={},x,y;
    if(hz){
      var fl=Math.min(40,Math.max(22,0.042*Math.min(innerWidth,innerHeight))),l1=Math.ceil(fl*1.3),pad=8,gap=4,lg=20,hw=176,sr=l1+21+8;
      var rmin=function(k){return l1+8+21*nLoops(k);};
      var need=sr+gap*K.length+4+K.reduce(function(a,k){return a+rmin(k);},0);   /* 줄 최소 높이 합 — 모자라면 쪽이 늘어난다(render) */
      var sv=solve(K,cnt,H-sr-gap*K.length-4,rmin,28);
      y=sr+gap;K.forEach(function(k){B[k]={p:y,e:sv.e[k]};y+=sv.e[k]+gap;});
      g=barSize(sv.s);
      return {need:need,W:W,H:H,hz:true,pad:pad,gap:gap,lg:lg,hw:hw,sr:sr,s:sv.s,B:B,K:K,S:S,nLoops:nLoops,gx:pad+lg+hw,gx1:W-pad-2*g.cs-8,bw:g.bw,cs:g.cs};
    }
    var sv2=solve(K,cnt,availV,function(k){return minOf(k,tight);},40);
    x=pad2+sw+gap2;K.forEach(function(k){B[k]={p:x,e:sv2.e[k]};x+=sv2.e[k]+gap2;});
    g=barSize(sv2.s);
    return {W:W,H:H,hz:false,pad:pad2,gap:gap2,sw:sw,s:sv2.s,B:B,K:K,S:S,nLoops:nLoops,bw:g.bw,cs:g.cs};
  }

  /* ── 머리·바닥 ── */
  function staleMin(){return lastOk?Math.floor((Date.now()-lastOk)/60000):0;}
  function drawTop(){
    var h=D.head,land=isLand();
    var mode;
    /* 다시 보기 동안 강조색 꼬리표(R4-18) — 같은 한 줄 안이라 머리 줄 수·높이는 그대로다(R4-17) */
    if(view==='rep')mode='<span class="sk-repchip">'+icon('history','sm')+'다시 보기 '+esc(md(isoOf(T)))+'</span>'+
      (land?' · '+(D.win_h||24)+'시간을 '+Math.round((playLen||(SET.replay_s||45)*1000)/1000)+'초로':'');
    else{
      mode=!ok?'<b>지난번 값</b> · '+esc(md(dataAt||D.now))+'에 셈':'<b>지금</b> · '+esc(md(D.now))+' 기준';
      if(lastOk&&Date.now()-lastOk>(CFG.stale||120)*1000)mode+=' · <span class="sk-stale">갱신 멈춤 '+staleMin()+'분</span>';
      else if(old&&ok)mode+=' · 다시 세는 중';
    }
    var repos=(h.repos||[]).map(function(p){return esc(p[0])+' '+p[1];}).join(' · ');
    repos+=(repos?' · ':'')+'<span title="보는 저장소와 상관없이 모든 저장소의 진행 이슈">모든 저장소</span>';
    if(!h.sess_known)repos+=' · 세션 목록 못 읽음';
    var meta='<div class="sk-meta">'+mode+(land?(repos?' · '+repos:''):'<br>'+repos)+'</div>';
    topEl.innerHTML='<div class="sk-big"><b class="num'+(h.idle?'':' z')+'">'+h.idle+'</b><span>'+sh('s-stop')+' 멈춤</span></div>'+
      '<div class="sk-side"><div class="sk-split num"><span class="k">진행 '+h.total+'</span><span class="k">'+sh('s-work')+'일하는 중 '+h.session+
      '</span><span class="k">'+sh('s-wait')+'기다림 '+h.wait+'</span></div>'+(land?meta:'')+'</div>'+
      /* 폰 세로와 낮은 가로(눕힌 폰)는 전광판 단추가 머리 오른쪽 끝이다 — 바닥 오른쪽은 셸의 ＋ 단추가 덮고, 낮은 가로는 바닥 읽는 법
         줄까지 두면 지도 칸이 머리 글과 겹칠 만큼 줄어 그 줄을 접는다(CSS `.land.short`). 높은 가로는 바닥 읽는 법 줄 끝(`drawFoot`) */
      ((land&&!lowLand())||kiosk?'':'<button type="button" class="sk-btn sk-wallt" data-sk-wall title="전광판 (w)" aria-label="전광판 (w)" aria-keyshortcuts="w">'+icon('bedtime_off')+'</button>')+
      (land?'':meta);
  }
  function drawFoot(){
    var tag=kiosk?'span':'button';
    var item=function(k,n,inner){return '<'+tag+' class="p"'+(kiosk?'':' type="button" data-p="'+k+'"')+'>'+inner+'<span><b class="num">'+n+'</b>건</span></'+tag+'>';};
    var on=PORDER.filter(function(k){return (D.probs[k]||[]).length;}),off=PORDER.filter(function(k){return !(D.probs[k]||[]).length;});
    var probs=on.map(function(k){return item(k,D.probs[k].length,sh(PS[k][0])+PS[k][1]);}).join('')+
      (D.off.length?item('off',D.off.length,'단계 밖'):'')+
      (off.length?'<span class="p zero">'+icon('check_circle','sm')+off.map(function(k){return PS[k][1];}).join('·')+' 0건</span>':'');
    var key='<span><i class="k-thr"></i>기준(지난 '+D.base_days+'일 '+D.base_pct+'%)</span><span><i class="k-hi"></i>밝은 몫 넘음</span>'+
      '<span><i class="k-ap"></i>점선 추정</span><span>칸 너비 = '+(D.win_h||24)+'시간 최대 건수</span><span>회 = '+esc(md(D.win_start))+'부터</span>'+
      (kiosk||!isLand()||lowLand()?'':'<button type="button" class="sk-btn sk-wallb sk-sp" data-sk-wall title="전광판 (w)" aria-label="전광판 (w)" aria-keyshortcuts="w">'+icon('bedtime_off')+'</button>');
    foot.innerHTML='<div class="sk-probs">'+probs+'</div><div class="sk-key">'+key+'</div>';
    /* 다시 보기 중 바닥은 늘기만 한다 — 문제 줄이 한 줄↔두 줄로 오가면 지도가 사건 없이 흔들린다(R4-17 과 같은 까닭) */
    if(view==='rep'){footMin=Math.max(footMin,foot.offsetHeight);foot.style.minHeight=footMin+'px';}
    if(view==='rep')[].forEach.call(foot.querySelectorAll('button.p'),function(b){b.title='다시 보기 중 — 목록은 지금 보기에서 (t)';});
    clearFab();
  }
  /* 떠 있는 빠른 액션 단추(`.fab`, 1180 밑 폭에서 오른쪽 아래)가 전광판 단추를 덮으면 그 왼쪽으로 비킨다 — 눕힌 폰에서 단추가
     그 밑에 깔려 손가락이 빠른 액션을 눌렀다(독립 확인 1회차) */
  function clearFab(){
    var b=foot.querySelector('.sk-wallb'),f=document.querySelector('.fab .fabmain');if(!b)return;b.style.marginRight='';if(!f)return;
    var br=b.getBoundingClientRect(),fr=f.getBoundingClientRect();
    if(fr.width&&br.right>fr.left-8&&br.left<fr.right&&br.bottom>fr.top&&br.top<fr.bottom)b.style.marginRight=Math.ceil(br.right-fr.left+8)+'px';
  }

  /* ── 지도 ── */
  function shell(){
    if($('sk-sky'))return;
    stage.innerHTML='<div class="sk-sky" id="sk-sky"><div id="sk-cols"></div><svg id="sk-svg" aria-hidden="true"></svg><div id="sk-heads"></div>'+
      '<div id="sk-hits"></div><div class="sk-bars" id="sk-bars" aria-hidden="true"></div><div id="sk-tags" aria-hidden="true"></div>'+
      '<svg id="sk-fx" aria-hidden="true"></svg></div>'+
      '<div class="sk-err" id="sk-err" role="status" hidden></div>';
    BAR={};lastHz=null;
  }
  function drawErr(sky){
    var bad=!ok&&view==='now',eb=$('sk-err');eb.hidden=!bad;   /* 다시 보기는 받은 사건 목록으로 그리니 못 읽음 띠를 얹지 않는다 */
    if(bad)eb.innerHTML=icon('report_problem')+'<span>트래커를 못 읽었다 · '+esc(md(dataAt||D.now).slice(6))+' 값을 흐리게'+
      (kiosk?' · '+(CFG.poll||30)+'초마다 다시 센다':'')+'</span>'+
      (kiosk?'':'<button type="button" class="sk-btn" data-sk-retry data-keep-label="next">'+icon('refresh')+'다시 세기</button>');
    sky.style.top=bad?(eb.offsetHeight+16)+'px':'';
  }
  function drawMsg(ic,line,sub){
    BAR={};lastHz=null;
    stage.innerHTML='<div class="sk-msg">'+icon(ic)+'<p>'+esc(line)+'</p>'+(sub?'<p class="sub">'+esc(sub)+'</p>':'')+'</div>';
  }
  function render(inst){
    shell();
    var sky=$('sk-sky');drawErr(sky);
    var g=geo(sky),hz=g.hz,K=g.K,S=g.S,iss=D.issues;
    /* 눕힌 줄이 지도 칸에 안 들어가면(폰 세로에 되돌이 낱말이 두 칸 이상) 잘리지 않게 뿌리를 늘린다 — 쪽이 스크롤된다. 전광판은 화면에 고정이라 안 늘린다 */
    if(hz&&!kiosk&&g.need>g.H){root.style.height=(root.getBoundingClientRect().height+Math.ceil(g.need-g.H))+'px';g=geo(sky);}
    sky.classList.toggle('hz',hz);
    var flip=lastHz!==null&&lastHz!==hz,instant=flip||!!inst;   /* 끌기·건너뛰기는 옮김 없이 바로 그 자리(시안 seek) */
    if(flip){$('sk-bars').innerHTML='';BAR={};}
    lastHz=hz;
    var short=innerHeight<560&&!hz,hh='',ch='',hb='',sv='';
    var loopTxt=function(k,sep){return S[k].loops.map(function(p){return '<span class="'+p[0]+'">'+esc(p[1])+'</span>';}).join(sep);};
    /* ① 머리 — 시작 전(진행 수 밖) + 단계 다섯. 세우면 위, 눕히면 왼쪽 */
    if(hz){
      hh+='<div class="sk-hd start" style="left:'+(g.pad+g.lg)+'px;width:'+(g.hw-8)+'px;top:0"><span class="n num">'+D.start.n+'</span><span class="l">시작 전</span><span class="lp num">새 이슈 '+D.start.new+'</span></div>';
      K.forEach(function(k){var s=S[k],b=g.B[k];
        hh+='<div class="sk-hd'+(s.n?'':' zero')+'" style="left:'+(g.pad+g.lg)+'px;width:'+(g.hw-8)+'px;top:'+b.p+'px"><span class="n num">'+s.n+'</span><span class="l">'+esc(k)+
          (s.bn?' · <b>병목</b>':'')+' · 넘음 '+s.over+'</span>'+S[k].loops.map(function(p){return '<span class="lp '+p[0]+'">'+esc(p[1])+'</span>';}).join('')+'</div>';});
    }else{
      hh+='<div class="sk-hd start" style="left:'+g.pad+'px;width:'+g.sw+'px;top:0"><span class="n num">'+D.start.n+'</span><span class="l">시작 전</span><span class="nw2 num">새 이슈 '+D.start.new+'</span></div>';
      K.forEach(function(k){var s=S[k],b=g.B[k];
        hh+='<div class="sk-hd'+(s.n?'':' zero')+'" style="left:'+b.p+'px;width:'+b.e+'px;top:4px"><span class="n num">'+s.n+'</span><span class="l">'+esc(k)+(s.bn?' · <b>병목</b>':'')+
          '</span><span class="ob num"><span>넘음 '+s.over+'</span>'+(short||!s.base_txt?'':' · <span>기준 '+esc(s.base_txt)+'</span>')+'</span></div>';});
    }
    var heads=$('sk-heads');heads.innerHTML=hh;
    if(!hz)[].forEach.call(heads.children,function(e){if(e.scrollWidth>e.clientWidth+1)e.classList.add('stk');});
    /* ② 땅과 나이 자 */
    var top,ground,ph,A,first=g.B[K[0]].p,lastEnd=g.B[K[K.length-1]].p+g.B[K[K.length-1]].e;
    if(hz){top=first;ground=g.gx;ph=g.gx1-g.gx;A=function(v){return g.gx+v*ph;};}
    else{
      var two=K.some(function(k){return g.nLoops(k)>1;}),headH=0;
      [].forEach.call(heads.children,function(e){headH=Math.max(headH,e.offsetTop+e.offsetHeight);});
      top=headH+12+2*g.cs+4;
      /* 다시 보기 중 머리 글(병목 자리)이 두 줄로 접혔다 펴지면 지도 위 끝이 흔들린다 — 다시 보기 동안은 늘기만 한다 */
      if(view==='rep'){lockTop=Math.max(lockTop,top);top=lockTop;}
      ground=g.H-((two?2:1)*21+12);ph=Math.max(40,ground-top);A=function(v){return ground-v*ph;};
    }
    /* ③ 칸 판·땅·누르는 자리·눈금 */
    K.forEach(function(k){var b=g.B[k],s=S[k],lab=esc(k)+' '+s.n+'건 — '+(view==='rep'?'다시 보기 중(목록은 지금 보기에서, t)':'목록 열기');
      ch+=hz?'<div class="sk-col'+(s.bn?' bn':'')+'" style="left:'+g.gx+'px;top:'+b.p+'px;width:'+(g.gx1-g.gx)+'px;height:'+b.e+'px"></div>'
            :'<div class="sk-col'+(s.bn?' bn':'')+'" style="left:'+b.p+'px;top:'+top+'px;width:'+b.e+'px;height:'+ph+'px"></div>';
      if(!kiosk)hb+='<button type="button" class="sk-hit" data-k="'+esc(k)+'" aria-label="'+lab+'" title="'+lab+'" style="'+
        (hz?'left:'+g.pad+'px;top:'+b.p+'px;width:'+(g.W-g.pad*2)+'px;height:'+b.e+'px':'left:'+b.p+'px;top:4px;width:'+b.e+'px;height:'+(g.H-8)+'px')+'"></button>';});
    ch+=hz?'<div class="sk-ground" style="left:'+(ground-1)+'px;top:'+first+'px;width:2px;height:'+(lastEnd-first)+'px"></div>'
          :'<div class="sk-ground" style="left:'+first+'px;width:'+(lastEnd-first)+'px;top:'+ground+'px"></div>';
    var TK=[],ticks=D.axis.ticks.map(function(t){return [A(yA(t[0])),t[1]];});
    if(hz){   /* 글 너비를 재서 8px 사이. 땅은 왼쪽 맞춤, 맨 위 값은 늘 보이고 붙는 앞 눈금을 뺀다 */
      var tk=ticks.map(function(t){var v=t[0],w=textW(t[1]),L=v<=ground+1?v:Math.min(v,g.W-4-w/2)-w/2;return [v,t[1],L,L+w];});
      var fits=function(t){return !TK.length||t[2]>=TK[TK.length-1][3]+8;};
      tk.slice(0,-1).forEach(function(t){if(fits(t))TK.push(t);});
      var topT=tk[tk.length-1];if(topT){while(TK.length&&!fits(topT))TK.pop();TK.push(topT);}
    }else{var last=1e9;ticks.forEach(function(t){if(last-t[0]<22)return;last=t[0];TK.push(t);});}
    TK.forEach(function(t){var v=t[0],l=t[1];
      ch+=hz?'<span class="sk-tick hz'+(v<=ground+1?' first':'')+'" style="left:'+Math.min(v,g.W-4-textW(l)/2)+'px;top:'+(g.sr-12)+'px">'+esc(l)+'</span>'
            :'<span class="sk-tick" style="right:'+(g.W-g.pad-g.sw+4)+'px;top:'+v+'px">'+esc(l)+'</span>';
      sv+=hz?'<line class="gl" x1="'+v+'" x2="'+v+'" y1="'+first+'" y2="'+lastEnd+'"/>':'<line class="gl" x1="'+first+'" x2="'+lastEnd+'" y1="'+v+'" y2="'+v+'"/>';});
    if(!hz)K.forEach(function(k){var b=g.B[k],t=loopTxt(k,'<br>');if(t)ch+='<div class="sk-lpt num" style="left:'+b.p+'px;width:'+b.e+'px;top:'+(ground+6)+'px">'+t+'</div>';});
    var fk=document.activeElement&&document.activeElement.classList.contains('sk-hit')?document.activeElement.getAttribute('data-k'):null;
    $('sk-cols').innerHTML=ch;
    var hits=$('sk-hits');if(hits.innerHTML!==hb)hits.innerHTML=hb;
    if(fk){var nb=hitBtn(fk);if(nb&&document.activeElement!==nb)nb.focus({preventScroll:true});}
    /* ④ 기준 점선과 되돌이 고리(0회면 안 그린다) */
    K.forEach(function(k){var s=S[k],b=g.B[k];if(s.base==null)return;var v=A(yA(s.base));
      sv+=hz?'<line class="thr" x1="'+v+'" x2="'+v+'" y1="'+b.p+'" y2="'+(b.p+b.e)+'"/>':'<line class="thr" x1="'+b.p+'" x2="'+(b.p+b.e)+'" y1="'+v+'" y2="'+v+'"/>';});
    K.forEach(function(k){var b=g.B[k];if(!S[k].loops.length)return;
      if(hz){var xr=g.pad+g.lg-2,xl=g.pad+2,yt=b.p+6,yb=b.p+b.e-6,r=6;
        sv+='<path class="lp" data-k="'+esc(k)+'" d="M'+xr+' '+yb+' L'+(xl+r)+' '+yb+' Q'+xl+' '+yb+' '+xl+' '+(yb-r)+' L'+xl+' '+(yt+r)+' Q'+xl+' '+yt+' '+(xl+r)+' '+yt+' L'+(xr-6)+' '+yt+'"/>'+
          '<polygon points="'+(xr-7)+','+(yt-4)+' '+(xr-7)+','+(yt+4)+' '+xr+','+yt+'" fill="var(--control-border)"/>';}
      else{var xl2=b.p+4,xr2=b.p+b.e-4,bt=g.H-4,r2=8,gy=ground+2;
        sv+='<path class="lp" data-k="'+esc(k)+'" d="M'+xr2+' '+gy+' L'+xr2+' '+(bt-r2)+' Q'+xr2+' '+bt+' '+(xr2-r2)+' '+bt+' L'+(xl2+r2)+' '+bt+' Q'+xl2+' '+bt+' '+xl2+' '+(bt-r2)+' L'+xl2+' '+(gy+6)+'"/>'+
          '<polygon points="'+(xl2-4)+','+(gy+8)+' '+(xl2+4)+','+(gy+8)+' '+xl2+','+gy+'" fill="var(--control-border)"/>';}});
    $('sk-svg').innerHTML=sv;
    /* ⑤ 건물 — 칸 안 차례는 모형 그대로(오래된 것이 앞). 세우면 왼쪽부터, 눕히면 위부터 */
    var bars=$('sk-bars');bars.style.setProperty('--bw',g.bw+'px');bars.style.setProperty('--cs',g.cs+'px');
    var seen={},rects=[],cand=[],L1=hz?'width':'height',P1=hz?'left':'bottom';
    K.forEach(function(k){
      var b=g.B[k],s=S[k],n=s.ids.length,st=Math.min(g.s,b.e/Math.max(1,n)),o=b.p+(b.e-st*n)/2;
      var thrH=s.base==null?null:yA(s.base)*ph;
      s.ids.forEach(function(id,j){
        var r=iss[String(id)];if(!r)return;
        var h=Math.max(2,yA(r.dwell)*ph),th=thrH==null?h:Math.min(h,thrH),q=Math.round(o+j*st+(st-g.bw)/2);
        var tx=hz?ground:q,ty=hz?q:ground,el=BAR[id],born=!el;
        if(born){el=document.createElement('div');el.innerHTML='<i class="lo"></i><i class="hi"></i><i class="cap"></i><i class="pm"></i>';bars.appendChild(el);BAR[id]=el;}
        var kids=[el].concat([].slice.call(el.children)),lo=el.children[0],hi=el.children[1],cap=el.children[2],pm=el.children[3];
        el.setAttribute('data-id',id);el.setAttribute('data-k',k);
        el.className='sk-bd'+(r.approx?' ap':'')+(r.over?' over':'');
        cap.className='cap sk-sh '+(GS[r.grp]||'s-wait');pm.className=r.prob?'pm sk-sh '+PS[r.prob][0]:'pm';
        if(born||instant){kids.forEach(function(x){x.style.transition='none';});if(born&&!reduce.matches&&!inst)el.style.opacity='0';}
        el.style.transform='translate('+tx+'px,'+ty+'px)';
        lo.style[L1]=th+'px';hi.style[P1]=th+'px';hi.style[L1]=Math.max(0,h-th)+'px';
        cap.style[P1]=(h+2)+'px';pm.style[P1]=(h+2+g.cs+2)+'px';
        if(born||instant){void el.offsetWidth;kids.forEach(function(x){x.style.transition='';});el.style.opacity='';}
        el.title='#'+id+' '+r.title+' · '+k+' '+dur(r.dwell)+(r.approx?'(추정)':'')+' · '+r.grp_n+(r.prob?' · '+r.prob_n:'')+(r.red_n?' · 빨강 '+r.red_n+'회':'');
        seen[id]=1;
        var end=h+2+g.cs+(r.prob?g.cs+2:0);
        rects.push(hz?{l:ground,r:ground+end+2,t:q-2,b:q+g.bw+2}:{l:q-2,r:q+g.bw+2,t:ground-end-2,b:ground});
        var pri=r.prob==='red'||r.prob==='me'||r.prob==='limit';
        if(pri||(j===0&&r.over))cand.push({q:q,end:end,txt:'#'+id+(r.red_n?' · 빨강 '+r.red_n+'회':''),pri:pri?0:1});
      });
    });
    Object.keys(BAR).forEach(function(id){if(seen[id])return;var el=BAR[id];delete BAR[id];
      el.classList.add('gone');setTimeout(function(){el.remove();},reduce.matches||instant?0:400);});
    /* ⑥ 번호표 — 문제 꼴(빨강·사람 답·한도)과 칸마다 가장 오래된 넘음 하나. 겹치면 다른 자리, 그래도 겹치면 뺀다(R4-12) */
    var placed=[],tg='',minL=hz?g.gx:first,maxR=g.W-4;
    cand.sort(function(a,b){return a.pri-b.pri||b.end-a.end;}).forEach(function(c){
      var w=textW(c.txt),hg=21;
      var tries=hz?[{l:ground+c.end+4,t:c.q+g.bw/2-hg/2}]:[c.q+g.bw/2-w/2,c.q+g.bw-w+2,c.q-2].map(function(lx){return {l:lx,t:ground-c.end-hg-2};});
      for(var i=0;i<tries.length;i++){var p=tries[i],R={l:p.l,r:p.l+w,t:p.t,b:p.t+hg};
        if(R.l<minL||R.r>maxR||R.t<(hz?first:top))continue;
        if(placed.some(hitOf(R))||rects.some(hitOf(R)))continue;
        placed.push(R);tg+='<span class="sk-tag num" style="left:'+Math.round(R.l)+'px;top:'+Math.round(R.t)+'px">'+esc(c.txt)+'</span>';break;}
    });
    $('sk-tags').innerHTML=tg;
  }

  /* 한 장 그리기 — 빈·읽는 중·못 읽음(R4-21)을 가른다 */
  function frame(inst,hits){
    var now=view==='now';
    root.classList.toggle('land',isLand());root.classList.toggle('short',innerHeight<560);root.classList.toggle('sk-rep',!now);
    root.classList.toggle('sk-kiosk',kiosk);root.classList.toggle('st-error',now&&!ok&&!!D);root.classList.toggle('st-old',now&&old&&ok);
    fit();
    drawBand();
    if(!D){
      topEl.innerHTML='<div class="sk-meta"><b>'+(ok?'읽는 중':'못 읽음')+'</b>'+(ok?'':' · '+esc(err))+'</div>';
      drawMsg(ok?'progress_activity':'report_problem',ok?'트래커에서 진행 이슈를 읽는 중':'트래커를 못 읽었다 — 지난번에 센 값도 없다','시작 전 · 설계 · 구현 · 머지 · 내보내기 · 쓸 수 있음');
      foot.innerHTML=kiosk?'':'<div class="sk-key"><button type="button" class="sk-btn" data-sk-retry data-keep-label="next">'+icon('refresh')+'다시 세기</button></div>';
      return;
    }
    drawTop();drawFoot();
    if(!D.head.total){drawMsg('check_circle','진행 이슈 0건','시작 전 '+D.start.n+'건 · 새 이슈 '+D.start.new);return;}
    render(inst);
    if(hits&&hits.length&&!inst)fx(hits);
  }

  /* ── 값 받기 — 30초마다, 숨은 탭은 보일 때 곧바로 ── */
  function take(j){
    if(j&&j.ok){NOWM=j.model;BAND=j.band||null;REPERR=j.replay_err||'';rowsHTML=j.rows||'';ok=true;old=false;err='';lastOk=Date.now();dataAt=j.at;}
    else{ok=false;err=(j&&j.err)||'응답 없음';
      if(!NOWM&&j&&j.last){NOWM=j.last.model;BAND=j.last.band||null;rowsHTML=j.last.rows||'';dataAt=j.last.at;}}
    putRows();
    if(view==='rep')return;   /* 다시 보기는 들어갈 때 받은 사건 목록으로 그린다 — 새 지금 값은 지금 보기로 돌아올 때 쓴다 */
    D=NOWM;frame();
  }
  function poll(){
    clearTimeout(pollT);
    if(busy||!CFG.src)return;
    busy=true;
    fetch(CFG.src,{credentials:'same-origin',cache:'no-store'}).then(function(r){return r.json();}).then(take,function(){take(null);})
      .then(function(){busy=false;pollT=setTimeout(poll,(CFG.poll||30)*1000);},function(){busy=false;pollT=setTimeout(poll,(CFG.poll||30)*1000);});
  }
  /* 판 재료 — 화면 밖에 그린 행. 셸 j/k 행 이동이 밟지 않게 `data-nav-item` 을 뗀다. 판이 열려 있으면 같은 열쇠 새 행으로 옮겨 간다(rowpanel) */
  function putRows(){
    if(rowsBox.getAttribute('data-html')===rowsHTML)return;
    rowsBox.innerHTML=rowsHTML;rowsBox.setAttribute('data-html',rowsHTML);
    [].forEach.call(rowsBox.querySelectorAll('[data-nav-item]'),function(x){x.removeAttribute('data-nav-item');});
  }

  /* ── 다시 보기(판 3) ──────────────────────────────────────────────
     규칙은 없다 — 서버가 무리·문제·단계를 다 굴려 `init`·`events` 로 줬다. 여기는 덮기(`step`)와 그 상태로 모형 짓기(`repModel`)뿐 */
  function srcOf(q){return CFG.src+(CFG.src.indexOf('?')<0?'?':'&')+q;}
  function prep(rp){
    var ev=rp.events||[],times=[],last=null;
    ev.forEach(function(e){e.ms=ms(e.at);if(e.ms!==last)times.push(e.ms);last=e.ms;});
    var t0=ms(rp.t0),t1=ms(rp.t1),first=rp.first?ms(rp.first):null;
    var real=ev.filter(function(e){return !e.est;});
    RP={t0:t0,t1:t1,init:rp.init||{},ev:ev,times:times,maxn:rp.maxn||{},band:rp.band||null,
        /* 시작 시각 — 첫 사건 앞 건너뛰기(설정 `skip_lead`)면 첫 사건 1분 앞과 창 시작 중 늦은 것 */
        start:SET.skip_lead!==false&&first!=null?Math.max(t0,first-60000):t0,
        last:real.length?real[real.length-1].ms:t0};
  }
  function reset(){cur={};Object.keys(RP.init).forEach(function(id){cur[id]=Object.assign({},RP.init[id]);});ei=0;LC={};RC={};NEWN=0;}
  function step(e){
    var id=String(e.id),s=cur[id]||(cur[id]={});
    if(s.grp==null&&e.set.grp==='start')NEWN++;          /* 「새로 n」 — 창 시작부터 지도 밖에서 시작 전 칸으로 든 사건 수 */
    Object.assign(s,e.set);
    if(e.loop){var c=LC[s.stage]||(LC[s.stage]={red:0,merged:0,reopen:0});c[e.loop]=(c[e.loop]||0)+1;}
    if(e.k==='red'&&!e.est)RC[id]=(RC[id]||0)+1;
  }
  function advance(t){var hits=[];while(ei<RP.ev.length&&RP.ev[ei].ms<=t){step(RP.ev[ei]);hits.push(RP.ev[ei]);ei++;}T=t;return hits;}
  function seek(t){reset();advance(Math.max(RP.t0,Math.min(RP.t1,t)));}
  function loopWords(stage,c){   /* `skyline_model.loop_words` 와 같은 글 — 그쪽을 고치면 여기도 */
    var out=[],pan=stage==='구현';if(!c)return out;
    if(c.merged)out.push(['p',(pan?'판 다녀옴':'착지')+' '+c.merged+'회']);
    if(c.red)out.push(['r',(pan?'판 ':'')+'빨강 '+c.red+'회']);
    if(c.reopen)out.push(['p','다시 엶 '+c.reopen+'회']);
    return out;
  }
  /* T 의 상태 → 지금 모형과 같은 꼴(`skyline_model.build` 반환). 기준선·축·병목 셈은 지금 모형 것을 그대로 쓴다.
     머문 시간은 T 를 나이 계단(설정 `age_step_min`)으로 내린 시각에서 잰다(R4-22) — 단계를 옮긴 건물만 그때 바로 다시 선다 */
  function repModel(){
    var N=NOWM,stepMs=Math.max(1,+SET.age_step_min||60)*60000,at=T>=RP.t1?T:Math.floor(T/stepMs)*stepMs,NS={};
    N.stages.forEach(function(s){NS[s.k]=s;});
    var iss={},list=[],off=[],head={total:0,session:0,wait:0,idle:0,sess_known:N.head.sess_known},repos={},startN=0;
    Object.keys(cur).forEach(function(id){var s=cur[id];
      if(s.grp==='start'){startN++;return;}
      if(!LIVE[s.grp])return;
      head.total++;head[s.grp]++;repos[s.repo]=(repos[s.repo]||0)+1;
      /* 칸 위반(over)·머문 분은 `skyline_model.build` 의 `dwell`·`over` 와 같은 셈(기준선 NS[lane].base 는 지금 모형 것) */
      var lane=s.lane||null,dw=s.since?Math.max(0,Math.floor((at-ms(s.since))/60000)):null,base=lane&&NS[lane]?NS[lane].base:null;
      var pk=s.prob||null,b={id:+id,title:s.title||'',repo:s.repo,stage:s.stage,lane:lane,grp:s.grp,grp_n:GN[s.grp],prob:pk,
        prob_n:pk&&PS[pk]?PS[pk][1]:'',red_n:RC[id]||0,dwell:dw,since:s.since,approx:s.acc!=='rec',
        over:lane&&base!=null&&dw!=null?dw>base:null};
      iss[id]=b;list.push(b);if(!lane)off.push(b);
    });
    var stages=N.stages.map(function(ns){var k=ns.k;
      var rs=list.filter(function(b){return b.lane===k;}).sort(function(a,b){return (b.dwell||0)-(a.dwell||0)||a.id-b.id;});
      return {k:k,n:rs.length,base:ns.base,base_txt:ns.base_txt,over:rs.filter(function(r){return r.over;}).length,
              loops:loopWords(k,LC[k]),ids:rs.map(function(r){return r.id;}),maxn:RP.maxn[k]!=null?RP.maxn[k]:ns.maxn};});
    var bn=null;   /* `skyline_model.build` 의 병목 루프와 같은 규칙 — `BN_COLS`(앞 넷)에서 (기준 넘은 수, 건수)가 가장 큰 칸, 처음 만난 칸 우선 */
    stages.slice(0,4).forEach(function(s){if(s.over&&(!bn||s.over>bn.over||(s.over===bn.over&&s.n>bn.n)))bn=s;});   /* BN_COLS = 쓸 수 있음 뺀 넷 */
    stages.forEach(function(s){s.bn=!!bn&&s.k===bn.k;});
    /* 문제 표지 차례는 `skyline_model.PROBS`(red·me·limit·conflict) 와 같다 — 한 이슈에 여럿이면 서버가 앞의 것 하나로 줘서 `s.prob` 가 이미 하나 */
    var byAge=list.slice().sort(function(a,b){return (b.dwell||0)-(a.dwell||0);}),probs={};
    ['red','me','limit','conflict'].forEach(function(k){probs[k]=byAge.filter(function(b){return b.prob===k;}).map(function(b){return b.id;});});
    /* 저장소 줄 차례 — `skyline_model.build` 의 `repos` 정렬(건수 내림, 「기타」는 같은 건수에서 뒤, 이름순)과 같다 */
    var rl=Object.keys(repos).map(function(r){return [r,repos[r]];}).sort(function(a,b){
      return b[1]-a[1]||((a[0]==='기타')-(b[0]==='기타'))||(a[0]<b[0]?-1:a[0]>b[0]?1:0);});
    return {now:isoOf(T),win_start:isoOf(RP.t0),win_h:N.win_h,base_days:N.base_days,base_pct:N.base_pct,head:Object.assign(head,{repos:rl}),
            /* 「새 이슈」 끝 값은 지금 모형 것 — 지금은 창 안에 만든 이슈 수, 재생은 시작 전 칸에 든 사건 수라 셈이 달라 끝 = 지금이 깨진다 */
            start:{n:startN,new:T>=RP.t1&&N.start?N.start.new:NEWN},stages:stages,bottleneck:bn?bn.k:null,issues:iss,off:off.map(function(b){return b.id;}),probs:probs,axis:N.axis};
  }
  function show(inst,hits){D=repModel();frame(inst,hits);}
  /* 들어감 — 그 순간의 지금에 맞춘 사건 목록을 통째로 받는다(재생 끝 = 지금이 늘 선다). o: {frac|at:'start'|'last', play, len} */
  /* 세대 — 전광판 들어감·나옴, 지금으로, 보기 바꾸기가 올린다. 그 전에 띄운 받기는 답이 와도 버린다(늦은 답이 멈춘 다시 보기를 세우지 않게) */
  function bump(){gen++;pend=null;}
  function enterReplay(o){
    if(REPERR&&!o.force){if(kiosk)wallCycle();return;}
    pend=o;if(fetching)return;
    fetching=true;root.classList.add('sk-fetching');
    var g=gen;
    var done=function(j){
      fetching=false;root.classList.remove('sk-fetching');
      if(g!==gen){var q=pend;pend=null;if(q)enterReplay(q);return;}   /* 낡은 답 — 그 뒤에 새로 청한 게 있으면 그걸로 */
      var w=pend;pend=null;
      if(!j||!j.ok){take(j||null);if(kiosk)wallCycle();return;}
      NOWM=j.model;BAND=j.band||BAND;REPERR=j.replay_err||'';rowsHTML=j.rows||rowsHTML;ok=true;old=false;err='';lastOk=Date.now();dataAt=j.at;putRows();
      if(!j.replay||!w){if(!REPERR&&!j.replay)REPERR='사건 목록 없음';D=NOWM;frame();if(kiosk)wallCycle();return;}
      if(kiosk&&!w.play){w.play=true;w.len=+SET.wall_replay_s||60;}   /* 전광판의 다시 보기는 늘 돈다 — 멈춘 채 서지 않는다 */
      prep(j.replay);
      if(window.esqRowPanel&&window.esqRowPanel.isOpen())window.esqRowPanel.close();
      view='rep';lockTop=0;footMin=foot.offsetHeight;bandKey='';
      seek(w.frac!=null?RP.t0+w.frac*(RP.t1-RP.t0):w.at==='last'?RP.last:w.at==='t0'?RP.t0:RP.start);
      show(true);
      if(w.play)setPlay(true,w.len);
    };
    fetch(srcOf('replay=1'),{credentials:'same-origin',cache:'no-store'}).then(function(r){return r.json();}).then(done,function(){done(null);});
  }
  function exitReplay(){
    bump();
    if(view!=='rep')return;
    setPlay(false);view='now';RP=null;D=NOWM;lockTop=0;footMin=0;foot.style.minHeight='';bandKey='';
    frame(reduce.matches);
  }
  function setPlay(on,len){
    if(on&&view!=='rep'){if(!kiosk)enterReplay({at:'start',play:true,len:len});return;}
    if(on){
      if(T>=RP.t1){seek(RP.start);show(true);}
      else if(T<RP.start){advance(RP.start);show(true);}   /* 첫 사건 앞 빈 시간은 건너뛴다 */
      playLen=(len||+SET.replay_s||45)*1000;
    }
    cancelAnimationFrame(raf);raf=0;   /* 한 프레임 안에 끄고 켜도 틀이 둘 돌지 않게 */
    playing=!!on&&view==='rep';
    playBtn();
    if(playing){lastF=performance.now();lastDraw=lastF;drawTop();raf=requestAnimationFrame(tick);}
  }
  function tick(now){
    if(!playing)return;
    var dt=Math.min(250,now-lastF);lastF=now;
    var hits=advance(Math.min(RP.t1,T+dt*(RP.t1-RP.t0)/playLen));
    if(hits.length||now-lastDraw>400){lastDraw=now;show(reduce.matches,hits);}else bandCur();
    if(T>=RP.t1){playing=false;exitReplay();if(kiosk)wallCycle();return;}
    raf=requestAnimationFrame(tick);
  }
  function togglePlay(){if(view==='rep')setPlay(!playing);else setPlay(true);}
  function nextEv(){   /* → · 다음 사건 단추 — 다음 사건 시각까지 덮고 맥박. 더 없으면 지금으로 */
    if(view!=='rep')return;
    setPlay(false);
    var t=null;for(var i=0;i<RP.times.length;i++)if(RP.times[i]>T){t=RP.times[i];break;}
    if(t==null){if(T<RP.t1)t=RP.t1;else{exitReplay();return;}}
    show(reduce.matches,advance(t));
  }
  function prevEv(){
    setPlay(false);
    var t=RP.t0;for(var i=RP.times.length-1;i>=0;i--)if(RP.times[i]<T){t=RP.times[i];break;}
    seek(t);show(true);
  }
  function jump(t){setPlay(false);seek(t);show(true);}
  /* ←→·Home·End·Space — 창(단축키 켬)과 시간 띠(늘) 두 곳에서 부른다. 받았으면 참 */
  function navKey(e){
    var k=e.key,rep=view==='rep';
    if(REPERR&&!rep)return false;
    if(k===' '||k==='Spacebar'){
      if(e.repeat)return true;   /* 누르고 있는 Space 는 재생·멈춤을 깜박이지 않게 먹기만 한다 */
      if(e.target.closest&&e.target.closest('button,a,input,select,textarea,summary'))return false;   /* 단추 위에서는 단추가 받는다 */
      togglePlay();return true;
    }
    if(k==='ArrowLeft'){if(rep)prevEv();else enterReplay({at:'last'});return true;}
    if(k==='ArrowRight'){if(!rep)return false;nextEv();return true;}
    if(k==='Home'){if(rep)jump(RP.t0);else enterReplay({at:'t0'});return true;}
    if(k==='End'){if(!rep)return false;jump(RP.t1);return true;}
    return false;
  }
  function toggleView(){if(view==='rep')exitReplay();else if(fetching)bump();else if(!REPERR)enterReplay({at:'start'});}   /* 받는 중에 또 누르면 취소 */

  /* 맥박과 되돌이 표지(R4-10, R4.8) — 사건이 닿은 건물 꼭대기에 맥박(빨강은 붉은 테), 되돌이 사건은 그 칸 고리를 도는 표지 하나.
     움직임 줄이기면 없다 */
  function fx(hits){
    if(reduce.matches)return;
    var svg=$('sk-fx');
    hits.forEach(function(e){
      if(e.est)return;
      var el=BAR[e.id];
      if(el){el.classList.remove('hit','hit-red');void el.offsetWidth;el.classList.add('hit');if(e.k==='red'||e.loop==='red')el.classList.add('hit-red');
        clearTimeout(el._ht);el._ht=setTimeout(function(){el.classList.remove('hit','hit-red');},KK.pulse);}
      if(!e.loop||!svg)return;
      var s=cur[String(e.id)]||{},p=root.querySelector('#sk-svg path.lp[data-k="'+cssq(s.stage||'')+'"]');if(!p)return;
      var NSV='http://www.w3.org/2000/svg',r=document.createElementNS(NSV,'rect'),a=document.createElementNS(NSV,'animateMotion');
      r.setAttribute('x','-5');r.setAttribute('y','-5');r.setAttribute('width','10');r.setAttribute('height','10');r.setAttribute('transform','rotate(45)');
      r.setAttribute('fill',e.loop==='red'?'var(--danger)':'var(--text)');r.setAttribute('class','sk-lpm');
      a.setAttribute('dur',KK.loop+'ms');a.setAttribute('path',p.getAttribute('d'));a.setAttribute('begin','indefinite');a.setAttribute('fill','freeze');
      r.appendChild(a);svg.appendChild(r);
      try{a.beginElement();}catch(x){}
      setTimeout(function(){r.remove();},KK.loop+50);
    });
  }

  /* ── 시간 띠(R4-15) — 30분 칸 단계 옮김(기록 채움 · 추정 회색), 빨강 붉은 세로 금, 지금 자리 금, 다시 보기 중 손잡이.
        뼈대는 값·폭이 바뀔 때만 다시 짓고(끌기 중 포인터 잡기를 안 잃게), 손잡이·aria 는 `bandCur` 가 옮긴다 ── */
  function bandSrc(){
    if(view==='rep'&&RP)return {b:RP.band,t0:RP.t0,t1:RP.t1};
    return BAND&&NOWM?{b:BAND,t0:ms(NOWM.win_start),t1:ms(NOWM.now)}:null;
  }
  function hourLab(t){var d=new Date(t);return d.getHours()===0?(d.getMonth()+1)+'-'+d.getDate():pad2(d.getHours())+'시';}
  function drawBand(){
    if(!band)return;
    var src=bandSrc();
    if(REPERR&&view==='now'){
      var k0='err|'+REPERR;if(bandKey!==k0){bandKey=k0;band.innerHTML='<p class="sk-bmsg">'+icon('report_problem','sm')+'다시 보기를 못 읽음</p>';}
      band.hidden=false;return;
    }
    if(!src||!src.b){band.hidden=true;bandKey='';return;}
    band.hidden=false;
    var b=src.b,bins=b.bins||[],tl=band.querySelector('.sk-tl'),live=!kiosk;
    /* 틀(단추·슬라이더 뼈대)은 켠 쪽(live)이 바뀔 때만 다시 짓는다 — 지금 보기 시각이 30초마다 흘러도, 보기가 바뀌어도 슬라이더
       요소는 그대로라 포커스와 끌기 포인터 잡기를 잃지 않는다. 값(막대·금·눈금)은 그 안 내용만 바꾼다 */
    var full=!tl||band.getAttribute('data-live')!==String(live);
    var key=[kiosk,src.t0,src.t1,JSON.stringify(bins),(b.reds||[]).join(),band.clientWidth].join('|');
    if(full){
      var ae=document.activeElement,fk=null;   /* 어쩔 수 없이 다시 지을 때 포커스를 같은 자리로 되돌린다 */
      if(ae&&ae!==document.body&&band.contains(ae))fk=ae.classList.contains('sk-tl')?'.sk-tl':['[data-sk-play]','[data-sk-next]','[data-sk-now]'].filter(function(q){return ae.matches(q);})[0]||'.sk-tl';
      band.setAttribute('data-live',String(live));
      band.innerHTML=(live?'<div class="sk-bctl">'+
        '<button type="button" class="sk-btn sk-ib" data-sk-play aria-keyshortcuts="Space"></button>'+
        '<button type="button" class="sk-btn sk-ib" data-sk-next title="다음 사건 (→)" aria-label="다음 사건 (→)" aria-keyshortcuts="ArrowRight" hidden>'+icon('skip_next')+'</button>'+
        '<button type="button" class="sk-btn" data-sk-now title="지금으로 (t)" aria-label="지금으로 (t)" aria-keyshortcuts="t" hidden>'+icon('my_location')+'<span>지금</span></button></div>':'')+
        '<div class="sk-tl" '+(live?'role="slider" tabindex="0" aria-keyshortcuts="ArrowLeft ArrowRight Home End" aria-valuemin="0"':'aria-hidden="true"')+'></div>';
      tl=band.querySelector('.sk-tl');bandKey='';
      if(fk){var nf=band.querySelector(fk);if(nf&&nf.hidden)nf=tl;if(nf&&nf.focus)nf.focus({preventScroll:true});}
    }
    if(key!==bandKey){
      bandKey=key;
      var span=Math.max(1,src.t1-src.t0),binMs=(b.min||30)*60000,mx=1,tot=0;
      bins.forEach(function(v){mx=Math.max(mx,v[0]+v[1]);tot+=v[0]+v[1];});
      var w=1000,h=20,sv='<svg viewBox="0 0 '+w+' '+h+'" preserveAspectRatio="none" aria-hidden="true">';
      bins.forEach(function(v,i){
        var x0=i*binMs/span*w,x1=Math.min(w,(i+1)*binMs/span*w),bw=Math.max(1,x1-x0-2),hr=v[0]/mx*(h-4),ha=v[1]/mx*(h-4);
        if(hr)sv+='<rect class="rec" x="'+(x0+1).toFixed(1)+'" y="'+(h-hr).toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+hr.toFixed(1)+'"/>';
        if(ha)sv+='<rect class="est" x="'+(x0+1).toFixed(1)+'" y="'+(h-hr-ha).toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+ha.toFixed(1)+'"/>';
      });
      (b.reds||[]).forEach(function(r){var x=(ms(r)-src.t0)/span*w;if(x>=0&&x<=w)sv+='<rect class="red" x="'+(x-1).toFixed(1)+'" y="0" width="2" height="'+h+'"/>';});
      sv+='</svg>';
      var reds=(b.reds||[]).length,lab='다시 볼 시각 — '+(b.min||30)+'분 칸 단계 옮김 '+tot+'건 · 빨강 '+reds+'회(빨간 금)';
      if(live){tl.setAttribute('aria-label',lab);tl.setAttribute('aria-valuemax',Math.round(span/60000));}
      tl.innerHTML=sv+'<i class="now"></i><i class="cur"></i><div class="sk-tks"></div>';
      ticks(tl,src);
    }
    bandCur();
  }
  /* 띠 아래 글 — 왼쪽 끝 창 시작, 오른쪽 끝 「지금」, 사이는 들어가는 만큼의 시 눈금(글 폭을 재서 8px 사이) */
  function ticks(tl,src){
    var W=tl.clientWidth,box=tl.querySelector('.sk-tks');if(!W||!box)return;
    tl.setAttribute('data-w',W);
    var span=src.t1-src.t0,L=md(isoOf(src.t0)),out=[],placed=[];
    if(textW(L)+textW('지금')+24>W)L=L.slice(6);
    var put=function(txt,l,cls){var wd=textW(txt);placed.push([l,l+wd]);out.push('<span'+(cls?' class="'+cls+'"':'')+' style="left:'+Math.round(l)+'px">'+esc(txt)+'</span>');};
    put(L,0);var rw=textW('지금');put('지금',W-rw,'end');
    var pxh=W/(span/3600000),stepH=[1,2,3,6,12,24].filter(function(s){return s*pxh>=textW('00시')+16;})[0]||24;
    var t=new Date(src.t0);t.setMinutes(0,0,0);t=t.getTime()+3600000;
    for(;t<src.t1;t+=3600000){
      if(new Date(t).getHours()%stepH)continue;
      var txt=hourLab(t),wd=textW(txt),l=(t-src.t0)/span*W-wd/2;
      if(placed.some(function(p){return l<p[1]+8&&l+wd>p[0]-8;}))continue;
      put(txt,l);
    }
    box.innerHTML=out.join('');
  }
  function bandCur(){
    var tl=band&&band.querySelector('.sk-tl'),src=bandSrc();if(!tl||!src)return;
    var span=Math.max(1,src.t1-src.t0),t=view==='rep'?T:src.t1,c=tl.querySelector('.cur');
    if(c)c.style.left=((t-src.t0)/span*100).toFixed(3)+'%';
    [].forEach.call(band.querySelectorAll('[data-sk-next],[data-sk-now]'),function(x){   /* 다시 보기 중에만 보이는 단추 — 보기가 바뀌어도 띠를 다시 짓지 않고 여기서 켠다 */
      var hid=view!=='rep';
      if(x.hidden!==hid){if(hid&&document.activeElement===x)tl.focus({preventScroll:true});x.hidden=hid;}});
    if(!kiosk){tl.setAttribute('aria-valuenow',Math.round((t-src.t0)/60000));tl.setAttribute('aria-valuetext',view==='rep'?md(isoOf(t)):'지금');}
    playBtn();
    if(view==='rep'){var tt=topEl.querySelector('.sk-repchip');if(tt)tt.lastChild.nodeValue='다시 보기 '+md(isoOf(T));}
  }
  function playBtn(){
    var b=band&&band.querySelector('[data-sk-play]');if(!b)return;
    var on=playing&&view==='rep',t=on?'멈춤 (Space)':view==='rep'?'재생 (Space)':'지난 '+((NOWM&&NOWM.win_h)||24)+'시간 다시 보기 (Space)';
    if(b.getAttribute('data-on')!==String(on)){b.setAttribute('data-on',String(on));b.innerHTML=on?icon('pause'):icon('play_arrow');}
    if(b.title!==t){b.title=t;b.setAttribute('aria-label',t);}
  }
  /* 끌기·누름 — 마우스와 손가락 같은 길(pointer). 지금 보기에서 누르면 그 시각 다시 보기로(사건 목록을 그때 받는다) */
  function fracAt(x){var r=band.querySelector('.sk-tl').getBoundingClientRect();return Math.max(0,Math.min(1,(x-r.left)/Math.max(1,r.width)));}
  function scrub(x){
    var f=fracAt(x);
    if(view!=='rep'||!RP){if(!REPERR)enterReplay({frac:f});return;}
    setPlay(false);seek(RP.t0+f*(RP.t1-RP.t0));show(true);
  }
  if(band){
    band.addEventListener('pointerdown',function(e){
      var tl=e.target.closest('.sk-tl');if(kiosk||!tl||e.button>0)return;
      e.preventDefault();drag=e.pointerId;try{tl.setPointerCapture(e.pointerId);}catch(x){}
      tl.focus({preventScroll:true});scrub(e.clientX);
    });
    band.addEventListener('pointermove',function(e){if(drag===e.pointerId)scrub(e.clientX);});
    ['pointerup','pointercancel','lostpointercapture'].forEach(function(n){band.addEventListener(n,function(e){if(drag===e.pointerId)drag=null;});});
    ['pointerup','pointercancel'].forEach(function(n){window.addEventListener(n,function(e){if(drag===e.pointerId)drag=null;});});   /* 띠 밖에서 놓아도 끌기가 끝난다 */
    /* 띠에 포커스가 있으면 단축키를 꺼도 ←→·Home·End·Space 가 먹는다(슬라이더의 기본 키) */
    band.addEventListener('keydown',function(e){
      if(kiosk||!e.target.classList||!e.target.classList.contains('sk-tl')||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||e.isComposing)return;
      if(navKey(e))e.preventDefault();
    });
  }
  /* 전광판 순환(R4-18) — 지금 `wall_now_s` 초 → 창 전체를 `wall_replay_s` 초에 한 번 → 지금. 움직임 줄이기면 지금만 */
  function wallCycle(){
    clearTimeout(cycT);
    if(!kiosk||SET.wall_cycle===false||reduce.matches)return;
    cycT=setTimeout(function(){
      if(!kiosk)return;
      if(view==='now'&&!REPERR&&!fetching)enterReplay({at:'start',play:true,len:+SET.wall_replay_s||60});   /* 못 받으면 enterReplay 가 다시 건다 */
      else wallCycle();   /* 지금 못 들어갈 때 — 순환을 끊지 말고 다음 차례를 기다린다 */
    },(+SET.wall_now_s||120)*1000);
  }

  /* ── 목록 열기 · 돌아올 자리 ── */
  function cssq(s){return window.CSS&&CSS.escape?CSS.escape(s):String(s).replace(/"/g,'\\"');}
  function hitBtn(k){return root.querySelector('.sk-hit[data-k="'+cssq(k)+'"]');}
  function openerOf(key){
    if(key.indexOf('sky-p-')===0)return root.querySelector('button.p[data-p="'+cssq(key.slice(6))+'"]');
    if(key==='sky-off')return root.querySelector('button.p[data-p="off"]');
    return hitBtn(key.slice(4));
  }
  function openList(key,focusId){
    var row=rowsBox.querySelector('.rp-row[data-key="'+cssq(key)+'"]');
    if(!row||!window.esqRowPanel)return;
    window.esqRowPanel.show(row);
    if(focusId==null)return;
    setTimeout(function(){
      var a=document.querySelector('.rp-panel:not([hidden]) a[data-iid="'+focusId+'"], .sheet.on a[data-iid="'+focusId+'"]');
      if(a){[].forEach.call(document.querySelectorAll('a.sk-sel'),function(x){x.classList.remove('sk-sel');});a.classList.add('sk-sel');a.focus({preventScroll:false});}
    },0);
  }
  /* 판이 닫히며 포커스를 화면 밖 행에 돌려주면 그 행을 연 칸(또는 문제 단추)으로 옮긴다 */
  rowsBox.addEventListener('focusin',function(e){
    var row=e.target.closest&&e.target.closest('.rp-row');if(!row)return;
    var b=openerOf(row.getAttribute('data-key')||'');
    if(b)b.focus({preventScroll:true});else root.focus&&root.focus();
  });

  /* ── 전광판 ── */
  function nightOn(){
    var m=/^(\d+)-(\d+)$/.exec(String(SET.wall_night||''));if(!m)return false;
    var a=+m[1],b=+m[2],h=new Date().getHours();
    return a>b?(h>=a||h<b):(h>=a&&h<b);
  }
  function nightCheck(){
    var n=root.querySelector('.sk-night');
    if(!n){n=document.createElement('div');n.className='sk-night';n.hidden=true;root.appendChild(n);}
    n.hidden=!(kiosk&&nightOn());
  }
  function askWake(){if(kiosk&&navigator.wakeLock&&document.visibilityState==='visible')navigator.wakeLock.request('screen').then(function(w){wake=w;},function(){});}
  function enterWall(fromClick){
    if(kiosk)return;
    bump();
    if(view==='rep')exitReplay();   /* 전광판은 지금에서 시작해 순환한다 */
    kiosk=true;
    if(window.esqRowPanel&&window.esqRowPanel.isOpen())window.esqRowPanel.close();
    if(fromClick&&document.documentElement.requestFullscreen&&!document.fullscreenElement)
      document.documentElement.requestFullscreen().then(function(){wentFs=true;},function(){});
    askWake();
    clearInterval(shiftT);
    if(SET.wall_shift&&SET.wall_shift!=='0')shiftT=setInterval(function(){
      if(!kiosk)return;shiftI=(shiftI+1)%SHIFTS.length;root.style.transform='translate('+SHIFTS[shiftI][0]+'px,'+SHIFTS[shiftI][1]+'px)';},KK.shift);
    clearInterval(nightT);nightT=setInterval(nightCheck,60000);
    bandKey='';frame();nightCheck();wallCycle();
  }
  function exitWall(){
    if(!kiosk)return;
    bump();kiosk=false;root.classList.remove('peek');clearTimeout(peekT);clearTimeout(cycT);clearInterval(shiftT);clearInterval(nightT);root.style.transform='';
    if(view==='rep'){setPlay(false);view='now';RP=null;D=NOWM;lockTop=0;footMin=0;foot.style.minHeight='';}
    bandKey='';
    if(document.fullscreenElement&&wentFs)document.exitFullscreen().catch(function(){});
    wentFs=false;
    if(wake){wake.release().catch(function(){});wake=null;}
    nightCheck();frame();
    var b=root.querySelector('.sk-hit')||root.querySelector('[data-sk-wall]');if(b)b.focus({preventScroll:true});
  }
  document.addEventListener('visibilitychange',function(){
    if(document.visibilityState!=='visible')return;
    askWake();if(!busy)poll();
  });
  document.addEventListener('fullscreenchange',function(){if(!document.fullscreenElement&&wentFs&&kiosk)exitWall();});

  /* ── 누름 ── */
  root.addEventListener('click',function(e){
    var t=e.target;
    if(t.closest('[data-sk-wall]')){e.preventDefault();if(kiosk)exitWall();else enterWall(true);return;}
    if(kiosk){   /* 전광판은 일을 열지 않는다 — 아래 줄을 잠깐 보인다(R4-20) */
      e.preventDefault();e.stopPropagation();root.classList.add('peek');clearTimeout(peekT);
      peekT=setTimeout(function(){root.classList.remove('peek');},KK.peek);return;
    }
    if(t.closest('[data-sk-retry]')){e.preventDefault();poll();return;}
    if(t.closest('[data-sk-play]')){e.preventDefault();togglePlay();return;}
    if(t.closest('[data-sk-next]')){e.preventDefault();nextEv();return;}
    if(t.closest('[data-sk-now]')){e.preventDefault();exitReplay();return;}
    /* 다시 보기 중 칸·건물·문제 누름은 목록을 열지 않는다 — 판의 줄은 지금 행이라 그 시각과 다르다. 재생만 멈춘다 */
    if(view==='rep'){if(t.closest('button.p[data-p],.sk-bd,.sk-hit')){e.preventDefault();setPlay(false);}return;}
    var pb=t.closest('button.p[data-p]');
    if(pb){var p=pb.getAttribute('data-p');openList(p==='off'?'sky-off':'sky-p-'+p);return;}
    var bd=t.closest('.sk-bd');
    if(bd&&bd.getAttribute('data-k')){openList('sky-'+bd.getAttribute('data-k'),bd.getAttribute('data-id'));return;}
    var hb=t.closest('.sk-hit');
    if(hb)openList('sky-'+hb.getAttribute('data-k'));
  },true);

  /* ── 키 — `w` 전광판, 전광판에서 Esc 나옴, `t` 보기 바꾸기, Space·←→·Home·End 다시 보기(`navKey`).
        셸이 먼저 받는 g 무장(`hk-g`)·힌트 모드·글 칸·겹창은 비킨다. 창 잡기 단계에서 받는다 — 키 층(`web/keys.js`)이 `t`(고정)·
        ←→(보기 전환)을 먼저 먹기 때문이다(Git 작업대와 같은 길). 받은 키는 막아 키 층이 다시 돌지 않게 한다 ── */
  window.addEventListener('keydown',function(e){
    if(e.isComposing||e.ctrlKey||e.metaKey||e.altKey)return;
    var kb=window._kb0,cls=document.body.classList;
    if(kiosk&&e.key==='Escape'){if(!kb||kb.takeEsc(e))exitWall();return;}
    if(e.defaultPrevented||e.shiftKey||cls.contains('hk-g')||cls.contains('hinting'))return;
    if(kb&&kb.isEdit&&kb.isEdit(e.target))return;
    if(!document.documentElement.classList.contains('hkon'))return;
    if(window.esqRowPanel&&window.esqRowPanel.isOpen())return;
    if(document.querySelector('dialog[open],.sheet.on')||document.documentElement.classList.contains('sw-open'))return;
    var c=kb?kb.ch(e):'';
    if(c==='w'||(c==='t'&&!kiosk)){   /* 이 화면 키는 되풀이 키도 먹는다(키 층으로 새지 않게) — 되풀이는 일은 안 한다 */
      e.preventDefault();e.stopPropagation();if(e.repeat)return;
      if(c==='t')toggleView();else if(kiosk)exitWall();else enterWall(false);return;}
    if(kiosk)return;
    if(navKey(e)){e.preventDefault();e.stopPropagation();}
  },true);

  var roT=0;
  if(window.ResizeObserver)new ResizeObserver(function(){cancelAnimationFrame(roT);roT=requestAnimationFrame(function(){measure=null;frame();});}).observe(stage);
  /* 띠 칸 폭은 바닥 줄을 그린 뒤에야 정해지는 틀이 있다(낮은 가로 셸 — 띠와 문제 줄이 한 줄을 나눈다) — 눈금 글은 px 자리라 폭이 바뀌면 다시 놓는다 */
  if(window.ResizeObserver&&band)new ResizeObserver(function(){var tl=band.querySelector('.sk-tl'),src=bandSrc();if(tl&&src&&String(tl.clientWidth)!==tl.getAttribute('data-w'))ticks(tl,src);}).observe(band);
  addEventListener('resize',function(){cancelAnimationFrame(roT);roT=requestAnimationFrame(frame);});
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(function(){measure=null;frame();});
  /* 처음 — 지난 값이 있으면 흐리게 먼저 그리고(시안 R4.19), 곧바로 새 값을 받는다 */
  try{var last=JSON.parse(($('sk-last')||{}).textContent||'null');if(last&&last.model){D=NOWM=last.model;BAND=last.band||null;rowsHTML=last.rows||'';dataAt=last.at;old=true;}}catch(x){}
  putRows();frame();poll();
  setInterval(function(){if(D&&view==='now'&&lastOk&&Date.now()-lastOk>(CFG.stale||120)*1000)drawTop();},30000);
})();
