/* 대화 면 본문 팝업과 머리 ⋮ 칸 창 API(이슈 #20420 ③④, 결정 20420.1).
   ④ 머리 제목(폰 제목 덩이 `.tk-tt`·넓은 창 `.tk-title` — 둘 다 `data-bp-open`)을 누르면 「이 대화를 시작한 이유」 팝업이 선다 — `#번호 제목`
   · 이슈 본문 · 「정보 면 전체 보기」 · 닫기(마크업은 서버 `talkview._bodypop_html` 의 `dialog.tk-bodypop`). 폰이고 셸 시트(`esqSheet`)가
   있으면 안(`.tk-bpin`)을 시트에 옮겨 연다 — 끌어 닫기·스크림·Esc·뒤로 가기는 셸 규칙이다. 아니면 `<dialog>` 가운데 모달(바깥 누름·Esc·
   [닫기]). 제목 덩이는 정보 면 링크라(JS 가 없을 때의 길) 링크 기본을 막는다 — `web/swipe.js` 의 `data-face-go` 문서 듣개는 막힌 누름을
   건너뛴다. 정보 면은 면 탭·밀기와 팝업 안 링크로 간다.
   ③ 폰 단계 껍데기(`web/stage.js`)는 칸 문서 머리 줄을 감추고 제 머리에서 이 칸 창의 두 API 를 부른다 — `wdTalkBody.open()`(제목 누름)과
   `wdTalkMore.toggle()`(머리 ⋮ — 칸의 머리 ⋮ `.tk-hmore` 를 손가락 누름처럼 눌러 `web/sessionchat.js` 의 메뉴 여닫기·`web/talkmenu.js`
   의 맞추기를 그대로 탄다). 앞부분 `window.WDTalkBody` 는 DOM 을 모르는 순수 판단이다. */
(function(){
  'use strict';
  var LABEL = '이 대화를 시작한 이유';
  var PHONEQ = '(max-width:1179px) and (pointer:coarse),(max-width:767px)';   /* sessionchat.js `phone` 과 같은 문턱 */
  /* 여는 꼴 — 폰이고 셸 시트가 있으면 'sheet', 아니면 `<dialog>` 모달이 되면 'modal', 그것도 없으면 'attr'(`open` 속성만) */
  function mode(phone, sheet, modal){ return phone && sheet ? 'sheet' : modal ? 'modal' : 'attr'; }
  /* 누름을 팝업이 받나 — 주 단추이고 새 탭·새 창 글쇠가 없을 때만(그때는 정보 면 링크 기본대로 간다) */
  function takes(e){ return !!e && !e.button && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey; }
  if (typeof window !== 'undefined') window.WDTalkBody = {mode: mode, takes: takes};
  if (typeof document === 'undefined' || typeof window === 'undefined') return;
  var root = document.getElementById('sessionchat');
  if (!root || !root.classList || !root.classList.contains('talk')) return;
  var dlg = root.querySelector('.tk-bodypop');
  var how = '';         /* 지금 연 꼴 — '' 는 닫힘 */
  var from = null;      /* 모달을 연 자리 — 닫으면 포커스를 돌린다(겹친 층 Esc L2, 이슈 #20292) */
  function phone(){ try { return !!(window.matchMedia && window.matchMedia(PHONEQ).matches); } catch (x) { return false; } }
  function sh(){ return window.esqSheet && typeof window.esqSheet.open === 'function' ? window.esqSheet : null; }
  function isOpen(){
    if (how === 'sheet') return !!(sh() && sh().isOpen());
    return !!(dlg && (dlg.open || (dlg.hasAttribute && dlg.hasAttribute('open'))));
  }
  function open(){
    if (!dlg) return false;
    if (isOpen()) return true;
    var pin = dlg.querySelector('.tk-bpin');
    how = mode(phone(), !!(sh() && pin), typeof dlg.showModal === 'function');
    if (how === 'sheet') {
      var ok = sh().open(pin.outerHTML, {label: LABEL, pull: true, onClose: function(){ how = ''; }});
      if (ok === false) how = '';
      return ok !== false;
    }
    from = document.activeElement || null;
    if (how === 'modal') dlg.showModal(); else dlg.setAttribute('open', '');
    return true;
  }
  /* 닫은 뒤 포커스 — 연 자리, 그것이 안 그려졌으면(폰 단계 껍데기가 열었다 — 칸 머리 줄이 감춰짐) 보이는 머리 제목 */
  function giveBack(){
    var k = window._kb0, f = from;
    from = null;
    if (k && typeof k.giveBack === 'function') k.giveBack(dlg, f, root.querySelector('.tk-title') || root.querySelector('.tk-tt'));
  }
  /* how — 셸 시트에 넘기는 닫힌 까닭('act' 면 화면을 떠나는 누름이라 기록 칸을 남긴다, `web/sheet.js`) */
  function close(why){
    if (how === 'sheet') { var s = sh(); how = ''; if (s && s.isOpen()) s.close(why); return; }
    how = '';
    if (!dlg) return;
    if (typeof dlg.close === 'function' && dlg.open) dlg.close();
    else if (dlg.removeAttribute) dlg.removeAttribute('open');
    giveBack();
  }
  window.wdTalkBody = {open: open, close: close, isOpen: isOpen};

  /* ③ 껍데기 머리 ⋮ — 칸의 머리 ⋮ 를 손가락 누름(`detail` 1 — 메뉴 그릇에 초점, 첫 줄을 고른 것으로 안 보인다)으로 누른다 */
  function more(){ return root.querySelector('.tk-hmore'); }
  function menuOpen(){ var m = root.querySelector('.tk-menu'); return !!(m && !m.hidden); }
  function toggle(){
    var b = more();
    if (!b) return false;
    var ev;
    try { ev = new window.MouseEvent('click', {bubbles: true, cancelable: true, detail: 1}); }
    catch (x) { b.click(); return menuOpen(); }
    b.dispatchEvent(ev);
    return menuOpen();
  }
  window.wdTalkMore = {toggle: toggle, open: function(){ return menuOpen() || toggle(); }, isOpen: menuOpen};

  root.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('[data-bp-open]') : null;
    if (!t || !takes(e)) return;
    e.preventDefault();
    open();
  });
  /* 넓은 창 제목(`span[role=button]`)의 Enter·Space — 링크(`.tk-tt`)는 Enter 가 누름을 낸다 */
  root.addEventListener('keydown', function(e){
    var t = e.target;
    if (!t || !t.hasAttribute || !t.hasAttribute('data-bp-open') || t.tagName === 'A') return;
    if (e.key !== 'Enter' && e.key !== ' ') return;
    e.preventDefault();
    open();
  });
  /* 시트 안 「정보 면 전체 보기」 — 셸 시트가 쌓은 기록 칸을 먼저 걷고(닫기 → 뒤로) 그 popstate 뒤에 면을 옮긴다(`esqSwipe.faceGo` — 폰
     `location.replace`). 칸을 남긴 채 옮기면 정보 면에서 기기의 뒤로가 대화 면으로 한 번 더 돈다(면 넘기기는 뒤로 한 번, 이슈 #20111
     결정 49). 시트가 칸을 안 쌓았으면 popstate 가 안 오니 시한으로 간다 */
  function leaveTo(href){
    var done = false;
    function go(){
      if (done) return;
      done = true;
      window.removeEventListener('popstate', go);
      var w = window.esqSwipe;
      if (w && typeof w.faceGo === 'function') w.faceGo(href); else window.location.replace(href);
    }
    window.addEventListener('popstate', go);
    setTimeout(go, 500);
    close();
  }
  /* [닫기] — 모달 안이든 셸 시트로 옮긴 사본이든. 모달 안 「정보 면 전체 보기」는 링크 그대로 간다(`web/swipe.js` 의 폰 면 넘기기·
     데스크톱 링크 기본) */
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('[data-bp-close],.tk-bpl') : null;
    if (!t || !isOpen()) return;
    if (t.hasAttribute('data-bp-close')) { e.preventDefault(); close(); return; }
    if (how !== 'sheet' || !takes(e)) return;
    e.preventDefault();
    leaveTo(t.getAttribute('href'));
  });
  if (dlg) {
    /* 막(backdrop) 누름 — 누른 곳이 `<dialog>` 자신이면 안 칸 밖이다 */
    dlg.addEventListener('click', function(e){ if (e.target === dlg) close(); });
    dlg.addEventListener('close', function(){ if (how !== 'sheet') how = ''; });
  }
  /* Esc — 모달이 받으면 다른 층(셸 Esc·대화 면 뜬 것 닫기)보다 먼저 먹는다(겹친 층 Esc, 이슈 #20292 — 뒤 층은 `defaultPrevented` 로
     비킨다). 셸 시트는 제 Esc 가 닫는다 */
  window.addEventListener('keydown', function(e){
    if (e.key !== 'Escape' || how === 'sheet' || !isOpen()) return;
    if (window._kb0 ? !window._kb0.takeEsc(e) : e.defaultPrevented) return;
    if (!window._kb0) e.preventDefault();
    close();       /* 닫고 연 자리로 포커스를 돌린다(`giveBack`) */
  }, true);
})();
