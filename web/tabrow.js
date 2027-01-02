(function(){
  /* 이슈 탭 줄(이슈 #20485 5-3 → #20619) — `flow.js` 를 안 싣는 쪽(만든 순·사슬·스카이라인·최근 2주·전체 지도)의 몫이다.
     1. 맞춤(`flow.js` 의 `tabsFit` 과 같은 식) — 좁은 폭에서는 탭 줄이 줄 안에서 옆으로 밀리므로(CSS `nav.wf-tabs`) 켜진 탭을 보이는
        자리로 옮기고, 더 밀 수 있는 쪽 끝을 `data-ov` 로 알려 흐리게 한다.
     2. 탭 위 ← → — 포커스를 옆 탭으로 옮기고 끝에서는 멈춘 채 키를 먹는다. Enter 는 링크 그대로 연다. */
  if(window._wfTabRow)return;
  window._wfTabRow=true;
  var n=document.querySelector('nav.wf-tabs');
  if(!n)return;
  var tabsMoved=false;      /* 사람이 줄을 밀었으면 다시 켜진 탭으로 되돌리지 않는다 */
  function tabsFit(){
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
  n.addEventListener('scroll',function(){tabsMark(n);},{passive:true});
  ['wheel','touchstart','pointerdown'].forEach(function(t){n.addEventListener(t,function(){tabsMoved=true;},{passive:true});});
  window.addEventListener('resize',function(){tabsMoved=false;tabsFit();});
  /* 창 크기는 그대로인데 머리만 좁아지는 때(셸 없는 쪽에서 조수 창이 본문을 민다, 이슈 #20906) — 머리 폭이 바뀌면 창 크기가 바뀐 것과 같이 다시 맞춘다.
     탭 줄이 아니라 머리를 잰다: 탭 줄은 수 칸이 바뀔 때도 폭이 바뀌어, 사람이 밀어 둔 줄이 되돌아간다 */
  if(window.ResizeObserver){
    var wide=n.parentNode.clientWidth;
    new ResizeObserver(function(){
      var w=n.parentNode.clientWidth;
      if(w!==wide){wide=w;tabsMoved=false;tabsFit();}
    }).observe(n.parentNode);
  }
  document.addEventListener('keydown',function(e){
    if((e.key!=='ArrowLeft'&&e.key!=='ArrowRight')||e.defaultPrevented||e.isComposing||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;
    var a=document.activeElement;
    if(!a||a.parentNode!==n)return;
    var ts=Array.prototype.slice.call(n.querySelectorAll('a[role=tab]')),j=ts.indexOf(a)+(e.key==='ArrowRight'?1:-1);
    e.preventDefault();
    if(j>=0&&j<ts.length)ts[j].focus();
  });
  tabsFit();
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(tabsFit);
})();
