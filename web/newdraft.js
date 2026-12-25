/* 새 이슈 창의 쓰던 글이 사는 자리(이슈 #20683) — `window.wdNewDraft`. 열쇠를 여기 한 곳에만 둔다: 창 속(web/newissue.js)이 쓰고, 「여기서 묻기」
   (web/herask.js)가 글을 넘기고, 폰의 「공유」(web/share.js)가 넣은 것을 도로 뺀다.
     TEXT · FILES      쓰던 글, 넣었던 첨부의 수(파일은 저장하지 않는다)
     get(열쇠) → 글 | null     set(열쇠, 글) — 빈 글이면 지운다     add(글) — 쓰던 글 뒤에 잇는다. 첫 줄(제목)은 비운다
   기기 저장소는 `wdKeep`(web/keep.js) 하나다. 못 적으면(너무 길다, 꽉 찼다) 전처럼 탭에 둔다. 탭에 남은 옛 초안은 기기에 글이 없을 때 한 번 옮긴다 —
   있으면 덮지 않고 두었다가, 그 글을 담거나 비운 뒤에 선다. */
(function(){
  var W=window;
  if(W.wdNewDraft)return;
  function tab(k,v){
    try{var s=W.sessionStorage;if(v===undefined)return s.getItem(k)||null;if(v===null)s.removeItem(k);else s.setItem(k,v);}catch(e){}
    return null;
  }
  function kept(k){var e=W.wdKeep?W.wdKeep.get(k):null;return e&&typeof e.v==='string'?e.v:null;}
  function get(k){
    var v=kept(k);
    if(v!==null)return v;
    v=tab(k);
    if(v!==null&&W.wdKeep&&W.wdKeep.set(k,v))tab(k,null);
    return v;
  }
  function set(k,v){
    var K=W.wdKeep,mine=kept(k)===null;      /* mine — 지금 보이는 것이 탭의 글이다 */
    v=v==null?'':String(v);
    if(!v){if(mine)tab(k,null);else K.del(k);return;}
    if(K&&(K.set(k,v)||kept(k)===v)){if(mine)tab(k,null);return;}
    if(K)K.del(k);                           /* 읽기는 기기가 먼저라 옛 글이 이긴다 */
    tab(k,v);
  }
  var N=W.wdNewDraft={TEXT:'wd-new-draft',FILES:'wd-new-files',get:get,set:set,
    add:function(t){set(N.TEXT,(get(N.TEXT)||'').replace(/\s+$/,'')+'\n\n'+t);}};
})();
