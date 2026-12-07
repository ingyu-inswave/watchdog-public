(function(){
  /* 지금 화면(이슈 #1214 → #2349) — 쪽 손잡이 셋. 행 누름 → 판·시트는 공용 web/rowpanel.js, 손짓·당기기는 web/next.js 몫이다.
     ① 손댈 것 머리의 새로고침 단추(`[data-nw-refresh]`, 판단 60) — 기본 이동을 막고 고정(이슈 #20011 판 2)·손댈 것·돌고 있음·오늘 끝남 네 조각만
        다시 받는다(`window.nxRefetch`, web/next.js). JS 가 없으면 링크가 `/` 를 다시 연다 — 할 일 입력 값은 지킨다.
     ② 데스크톱(1180 이상, 폰 판정 아님)에서 손댈 것 조각이 끼워지면(행을 한 번 세울 때까지) 판이 닫혀 있을 때 첫 보이는 행을 판에 세운다(판단 17·
        25·40). 행이 없으면 빈 판 글. 768 마우스 창(1180 미만)은 고르지 않는다(판단 18).
     ③ 오늘 끝남 거르기(판단 7) — 손댈 것에 선 이슈는 오늘 끝남에서 뺀다. 두 조각이 따로 오므로 하나가 끼워질 때마다 다시 정한다.
        pick(오늘 끝남 행 [{iid, cs}], 손댈 것 이슈 목록, n) → 보일 인덱스(쓸 수 있음·셀 단계 없음 행은 앞에서 n개,
        못 쓰는 행은 모두 — #2415 판단 8). */
  if(window.nwDone)return;
  var SHOW=5,DESK='(min-width:1180px)',PHONE='(max-width:1179px) and (pointer:coarse)';
  var EMPTY='손댈 것이 없다 — 돌고 있음·오늘 끝남 행을 고르면 여기 선다';
  /* 이 파일을 싣는 화면은 지금 쪽(`now_view.render_page`) 하나다 */
  function mq(q){return !!(window.matchMedia&&matchMedia(q).matches);}

  /* ① 새로고침 */
  var PARTS=['.nw-pin[data-src]','.nw-todo[data-src]','.nw-c[data-src]','.nw-done[data-src]'];
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest&&e.target.closest('[data-nw-refresh]');if(!a||!window.nxRefetch)return;
    e.preventDefault();
    PARTS.forEach(function(s){var n=document.querySelector(s);if(n)window.nxRefetch(n);});
  });

  /* 진단 판에서 닫거나 취소했다(`wd:diag`, web/diag.js) — 네 조각을 다시 받는다. 열린 판·시트는 web/rowpanel.js 가 지킨다. 답이 오기 전에
     판을 닫았으면 한 일과 거절을 알림으로 말한다(판 안의 「취소」는 없다 — 되돌리려면 이슈에서 연다) */
  document.addEventListener('wd:diag',function(e){
    var d=e.detail||{};
    if(!document.querySelector('[data-dg="'+d.iid+'"]')&&window.nxToast)window.nxToast('#'+d.iid+' '+d.said);
    if(d.ok)gone(d.iid,!!d.undo);
    if(window.nxRefetch)PARTS.forEach(function(s){var n=document.querySelector(s);if(n)window.nxRefetch(n);});
  });
  /* 닫은 행은 그 자리에서 뺀다 — 다시 받기는 세션 목록을 새로 모으는 동안 옛 행을 둔다(web/next.js `refetch`). 취소하면 되돌린다 */
  function gone(iid,on){
    var row=document.querySelector('.nw-todo .rp-row[data-kind=stall][data-iid="'+iid+'"]'),c=document.querySelector('.nw-todo .nw-cnt');
    if(!row||row.hasAttribute('data-gone')===on)return;
    row.toggleAttribute('data-gone',on);
    if(c)c.textContent=String(Math.max(0,parseInt(c.textContent,10)+(on?-1:1)));
    if(window.esqRowPanel&&window.esqRowPanel.sync)window.esqRowPanel.sync();
  }

  /* ② 데스크톱 첫 행 — 행을 한 번 세울 때까지 조각이 끼워질 때마다 본다. 첫 조각이 아직 모으는 중(`data-refetch`)이거나 0건이면
     다음 조각에서 다시 고른다(빈 판 글은 모으는 중이 아닐 때만). 사람이 판을 연 뒤(isOpen)면 고르지 않는다.
     스스로 연 판은 `open(row,true,true)` — 사람이 고르기 전 body Enter 를 주 동작으로 받지 않는다(web/rowpanel.js quiet, 리뷰 I3) */
  var picked=false;
  function firstRow(todo){
    if(picked)return;
    var P=window.esqRowPanel;if(!P||!mq(DESK)||mq(PHONE))return;
    if(P.isOpen()){picked=true;return;}
    var row=[].filter.call(todo.querySelectorAll('.rp-row'),function(r){return r.getClientRects().length>0;})[0];
    if(row){picked=true;window.esqRowPanel.open(row,true,true);}
    else if(!todo.hasAttribute('data-refetch'))window.esqRowPanel.note(EMPTY);
  }

  /* ③ 오늘 끝남 거르기 — 다섯 상한은 쓸 수 있음(`ok`)·셀 단계 없음(`none`) 행만 센다(#2415 판단 8). 도는 중·기다림·내 차례·
     실패 행은 늘 남기되 손댈 것에 선 이슈는 뺀다. 행의 상태 키는 서버가 단 `data-cs`(옛 꼴 숫자 목록은 상한에 드는 행으로 본다).
     「전에 끝남 · 아직 못 씀」 층 행은 `data-iid` 가 없어 거르기 밖이다 */
  function pick(done,todo,n){
    var skip={},out=[],c=0;
    (todo||[]).forEach(function(x){skip[x]=1;});
    for(var i=0;i<done.length;i++){
      var d=done[i],obj=d!==null&&typeof d==='object',id=obj?d.iid:d,cs=obj?d.cs:'none';
      if(skip[id])continue;
      if(cs==='ok'||cs==='none'){if(c>=n)continue;c++;}
      out.push(i);
    }
    return out;
  }
  function iids(sel){
    return [].map.call(document.querySelectorAll(sel),function(r){return +r.getAttribute('data-iid');});
  }
  function doneRows(sel){
    return [].map.call(document.querySelectorAll(sel),function(r){
      return {iid:+r.getAttribute('data-iid'),cs:r.getAttribute('data-cs')||'none'};
    });
  }
  function filter(){
    var rows=document.querySelectorAll('.nw-done .rp-row[data-iid]');if(!rows.length)return;
    var keep={};pick(doneRows('.nw-done .rp-row[data-iid]'),iids('.nw-todo .rp-row[data-iid]'),SHOW).forEach(function(i){keep[i]=1;});
    [].forEach.call(rows,function(r,i){r.hidden=!keep[i];});
  }
  window.nwDone={pick:pick,filter:filter};

  if(window.MutationObserver&&document.documentElement){
    new MutationObserver(function(ms){
      var hit=false,todo=null;
      for(var i=0;i<ms.length;i++)for(var j=0;j<ms[i].addedNodes.length;j++){
        var n=ms[i].addedNodes[j];if(n.nodeType!==1||!n.matches)continue;
        if(n.matches('.nw-done,.nw-todo')||n.querySelector('.nw-done,.nw-todo'))hit=true;
        var t=n.matches('.nw-todo[data-src]')?n:n.querySelector('.nw-todo[data-src]');if(t)todo=t;
      }
      if(hit)filter();
      if(todo)firstRow(todo);
    }).observe(document.documentElement,{childList:true,subtree:true});
  }
})();
