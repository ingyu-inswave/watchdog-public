/* 설정 칸 줄(`.set-row[data-at]`)을 서버가 새로 그린 것으로 갈아 끼우기와 폰의 칸 이름 길게 누르기(이슈 #20509 — `web/teamset.js`(이슈 #20575)에서
   뗐다). 모든 관제소의 설정 화면에 실리고, 팀 줄 스크립트는 이것 뒤에 선다. `window.wdSetRow` 로 낸다.
   - `swap(key, html, keep)` 은 줄을 바꾼 뒤 저장 줄(`wdSetBar.scan`)과 필터(`wdSetFind.rerun`)를 다시 세게 하고, 뿌리(`[data-set-root]`)로
     `wd:row` 를 쏜 다음 「보기」 칸의 값을 이 창에 건다. 줄에 딸린 것을 더 그릴 화면은 `wd:row` 를 받는다.
   - `taking` 은 `swap` 이 「보기」 값을 거는 동안만 참이다 — 그때 오는 `wd:kept` 는 사람이 고른 것이 아니다.
   - `dirty(row)` 는 `web/settings.js` 의 `diff` 와 같은 뜻의 「저장 전」이다. 고르면 바로 걸리는 칸(`data-view-key`)은 저장 전이 없다.
   - 설정 화면(`[data-set-root] .set-form`)이 아닌 문서에서는 셈만 하는 함수를 내고 듣개를 달지 않는다. */
(function(){
  if(window.wdSetRow)return;
  var EAT=450;

  /* ── 셈만 하는 것 ── */
  function ctlOf(row){return row.querySelector('.set-v select')||row.querySelector('.set-v input');}
  function valOf(c){return c.type==='checkbox'?(c.checked?'1':'0'):c.value;}
  /* 줄을 갈아 끼울 때 — 사람이 고쳐 둔 값만 새 컨트롤로 옮긴다. 안 고친 칸은 새 줄의 값이 맞다(되돌린 팀 값이 저장 전 값으로 남지 않게) */
  function carry(o,c){
    if(!o||!c||c.type!==o.type)return;
    if(o.type==='checkbox'){if(o.checked!==o.defaultChecked)c.checked=o.checked;return;}
    if(o.options?[].some.call(o.options,function(x){return x.defaultSelected&&!x.selected;}):o.value!==o.defaultValue)c.value=o.value;
  }
  /* select 의 보기 하나 — key 는 selected(지금)나 defaultSelected(서버가 그린 것). 없으면 첫 보기다 */
  function picked(c,key){
    var op=c.options,hit=op[0];
    for(var i=0;i<op.length;i++)if(op[i][key])hit=op[i];
    return hit;
  }
  function dirty(row){
    var c=ctlOf(row);
    if(!c||c.hasAttribute('data-view-key'))return false;
    if(c.options)return picked(c,'selected')!==picked(c,'defaultSelected');
    if(c.type==='checkbox')return c.checked!==c.defaultChecked;
    return c.value.trim()!==(c.defaultValue||'').trim();      /* 서버가 앞뒤 빈칸을 뗀다 */
  }
  var api=window.wdSetRow={ctlOf:ctlOf,valOf:valOf,carry:carry,dirty:dirty,taking:false};

  var root=document.querySelector('[data-set-root]'),form=root&&root.querySelector('.set-form');
  if(!form)return;
  var desk={};                                              /* 칸마다 — 「데스크톱 창」 카드의 첫 select */

  function rowOf(key){
    return [].filter.call(root.querySelectorAll('.set-row[data-at]'),function(r){return r.getAttribute('data-at')===key;})[0]||null;
  }
  function feel(){return window.esqFeel||null;}
  function phone(){return !!(window.matchMedia&&window.matchMedia('(max-width:1179px) and (pointer:coarse)').matches);}

  /* 줄을 새로 그린 것으로 바꾼다. `keep` 이면 저장 전에 고친 값을 새 컨트롤에 옮긴다 */
  function swap(key,html,keep){
    var old=rowOf(key),t=document.createElement('template'),c,o;
    if(!old||!html)return old;
    t.innerHTML=html;
    var row=t.content.firstElementChild;
    if(!row)return old;
    o=ctlOf(old);c=ctlOf(row);
    /* 「데스크톱 창」 카드 — `web/deskset.js` 가 처음 select 를 쥐고 있어 그 select 를 새 줄에 옮겨 쓴다(잠겨 있던 동안은 간직한다) */
    if(o&&o.tagName==='SELECT'&&old.closest('#sec-desk'))desk[key]=o;
    if(desk[key]&&c&&c!==desk[key]){
      [].forEach.call(desk[key].options,function(x){x.defaultSelected=x.value===c.value;});
      desk[key].value=c.value;c.replaceWith(desk[key]);c=desk[key];
    }else if(keep)carry(o,c);
    old.replaceWith(row);
    if(window.wdSetBar&&window.wdSetBar.scan)window.wdSetBar.scan(keep?null:row.getAttribute('data-set'));      /* `keep` 이 아니면 고치던 값을 버린 것이다 */
    if(window.wdSetFind&&window.wdSetFind.rerun)window.wdSetFind.rerun();
    root.dispatchEvent(new CustomEvent('wd:row',{bubbles:true}));
    /* 「보기」 칸 — 새로 선 값을 이 창에도 건다. 안 걸면 이 창이 쥔 값과 같은 값을 고를 때 안 남는다 */
    if(c&&c.hasAttribute('data-view-key')&&window.wdView&&window.wdView.take){api.taking=true;window.wdView.take(key,valOf(c));api.taking=false;}
    return row;
  }
  api.rowOf=rowOf;api.swap=swap;

  /* ── 폰: 칸 이름 길게 누르기 → ⋯ 메뉴(이슈 #20575 시안 8절) ── */
  var held=null,eat=0;
  function drop(){if(!held)return;clearTimeout(held.t);if(held.h)held.h.cancel();held=null;}
  root.addEventListener('pointerdown',function(e){
    var lb=e.target.closest?e.target.closest('[data-tlp]'):null,d=lb&&lb.querySelector('.set-tm'),K=(feel()||{}).K||{hold:500,slop:8};
    drop();
    if(!d||!phone()||e.isPrimary===false||e.target.closest('.set-tm'))return;
    held={x:e.clientX,y:e.clientY,slop:K.slop,h:feel()?feel().hold(lb.closest('.set-row'),K.hold):null,t:setTimeout(function(){
      if(held.h)held.h.end();
      held=null;eat=Infinity;                        /* 손을 뗄 때 오는 누름은 먹는다 — 이름이 값 칸을 누르고, 메뉴가 바깥 누름으로 닫힌다 */
      if(feel())feel().buzz();
      d.setAttribute('open','');
    },K.hold)};
  });
  window.addEventListener('pointerdown',function(){eat=0;},true);
  root.addEventListener('pointermove',function(e){
    if(held&&Math.hypot(e.clientX-held.x,e.clientY-held.y)>held.slop)drop();
  });
  ['pointerup','pointercancel'].forEach(function(t){window.addEventListener(t,function(){drop();if(eat)eat=Date.now()+EAT;});});
  window.addEventListener('click',function(e){
    if(!eat)return;
    var on=Date.now()<eat;
    eat=0;
    if(on){e.preventDefault();e.stopImmediatePropagation();}
  },true);
  root.addEventListener('contextmenu',function(e){if(phone()&&e.target.closest&&e.target.closest('[data-tlp]'))e.preventDefault();});
})();
