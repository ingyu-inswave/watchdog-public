// 단계 칸 문서(`wdstage=1`, 이슈 #20200 판 2) — 폰 단계 껍데기의 칸(iframe) 안에서만 실린다. 머리 맨 앞에 서서 동기로 돈다.
// 데스크톱 칸(`web/slot.js`)과 달리 폭 문턱을 옮기지 않는다 — 폰 칸은 레일이 없어 창 폭 그대로다.
(function(){
  // 껍데기(`web/stage.js` 의 `wdStageShell`) — 아직 없거나 다른 출처면 null(읽기가 던진다)
  function shell(){
    try{var p=window.parent;return p&&p!==window&&p.wdStageShell?p.wdStageShell:null;}catch(e){return null;}
  }
  // ① 껍데기가 이 칸을 받는다 — 없으면 조용히 넘어간다
  try{var s=shell();if(s&&s.adopt)s.adopt(window);}catch(e){}
  // ② 첫 그림 — 첫 `first-contentful-paint` 의 시각을 껍데기에 알린다(한 번만). 이미 그렸으면 buffered 가 바로 준다
  try{
    if(window.PerformanceObserver){
      var told=false,po=new PerformanceObserver(function(list){
        if(told)return;
        var es=list.getEntries();
        for(var i=0;i<es.length;i++){
          if(es[i].name!=='first-contentful-paint')continue;
          told=true;
          try{po.disconnect();}catch(x){}
          try{var s2=shell();if(s2&&s2.painted)s2.painted(window,es[i].startTime);}catch(x){}
          return;
        }
      });
      po.observe({type:'paint',buffered:true});
    }
  }catch(e){}
  // ③ 폼 제출에 칸 표지를 잇는다(`web/slot.js` ② 꼴) — GET 폼은 숨은 칸, 그 밖은 action 질의. 그래야 제출 뒤 화면(302 착지 포함 — 서버가
  // Location 에 잇는다)도 칸 문서라 칸 안에 하단 탭이 한 겹 더 서지 않는다.
  function mark(u){try{var x=new URL(u,location.href);if(x.origin!==location.origin)return u;
    if(x.searchParams.get('wdstage')!=='1')x.searchParams.set('wdstage','1');
    return x.pathname+x.search+x.hash;}catch(e){return u;}}
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||f.tagName!=='FORM')return;
    if((f.getAttribute('method')||'get').toLowerCase()==='get'){
      if(!f.querySelector('input[name="wdstage"]')){var i=document.createElement('input');i.type='hidden';i.name='wdstage';i.value='1';f.appendChild(i);}
    }else{f.setAttribute('action',mark(f.getAttribute('action')||(location.pathname+location.search)));}
  },true);
})();
