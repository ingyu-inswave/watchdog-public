/* 처리량 단계 손잡이(이슈 #20511 판 2) — 사용량 화면 처리량 띠와 Claude 계정 화면 한 줄(`pace.limit_line`)이 함께 싣는다.
   - 고르기: `form[data-pace]` 의 단추(`name=level`)를 누르면 fetch 로 `POST /usage/pace`(`part=1`)를 보내고, 돌아온 조각(못 그리면 303 → 온 자리 화면)에서
     `#pace`·`#pace-pick`·`a.pace-ln` 을 갈아 끼운다. 화면은 옮기지 않고 열린 판은 열린 채다(판단 9·40). fetch 가 안 되면 폼 그대로(판단 43).
   - 폰 판: 폰 판정(`web/sheet.js` 와 같은 질의)이면 카드(`#pace`)·`[data-pact=pace]` 누름이 셸 시트에 `#pace-pick` 을 연다(판단 7·42).
     한도 화면 줄은 터치·폰에서만 길게 누르기(`esqFeel.press`, 500ms·8px)로 연다 — 마우스 누름은 길이와 상관없이 `/usage#pace`(판단 34).
   - 키: 화면 키 `t` 가 눌린 단계 단추로 초점을 옮긴다(판단 11). 단추 묶음 안 방향키·Home·End 는 초점만 옮기고 Enter·Space·누름이 고른다
     (판단 9) — 묶음 요소에 단 처리기라 키 표 R1 대상이 아니다. */
(function(){
  var MQ = window.matchMedia('(max-width:1179px) and (pointer:coarse)');
  function phone(){ return MQ.matches; }
  /* 떠 있는 층 — 판정은 `web/keys.js` 의 `layered`(`_kb0.layered`) 하나다. 없을 때만 그 선택자(keys.js `LAYERED`)를 베껴 쓴다 */
  var LAYERED = 'dialog[open], details.rowmenu[open], html.sw-open, .sheet.on, [role=menu]:not([hidden]):not(details:not([open]) *), [role=dialog]:not([hidden]):not([aria-hidden=true]):not(dialog)';
  function layered(){
    var kb = window._kb0;
    if (kb && kb.layered) return kb.layered();
    var ls = document.querySelectorAll(LAYERED);
    for (var i = 0; i < ls.length; i++) if (ls[i].getClientRects().length) return true;
    return false;
  }
  function pick(){ return document.getElementById('pace-pick'); }
  function sheetEl(){ return document.querySelector('.sheet'); }
  /* 셸 시트 안 판 — `us-pk-sh` 가 좌우 16px 안쪽을 준다(띠 안 `:target` 판은 띠가 준다) */
  function wrap(){ var p = pick(); return p ? '<div class="us us-pk us-pk-sh">' + p.innerHTML + '</div>' : ''; }
  /* hold — 길게 누르기로 열 때 아직 눌린 손가락의 pointerId(`web/sheet.js` 계약, `swipe.js`·`talklist.js` 와 같다). 그 손가락을 떼며
     나는 click 이 막 깔린 스크림에 떨어져 판을 도로 닫지 않게 시트가 그 click 하나를 먹는다. 카드 누름·「이 화면」 칸은 손가락이
     이미 떨어진 click 이라 주지 않는다 */
  function open(hold){
    var S = window.esqSheet, html = wrap(), o = {label: '속도와 처리량 단계'};
    if (hold != null) o.hold = hold;
    if (!S || !html || !S.open(html, o)) return false;
    rove(sheetEl());
    var b = sheetEl() && sheetEl().querySelector('.us-pk-rows button[aria-pressed=true]');
    if (b) b.focus({preventScroll: true});
    return true;
  }
  function rove(root){
    if (!root) return;
    Array.prototype.forEach.call(root.querySelectorAll('.us-pc-seg,.us-pk-rows'), function(g){
      if (g._pkRove) return; g._pkRove = true;
      g.addEventListener('keydown', function(e){
        var all = Array.prototype.slice.call(g.querySelectorAll('button[name=level]')), i = all.indexOf(e.target), k = e.key, j = -1;
        if (i < 0 || e.altKey || e.ctrlKey || e.metaKey) return;      /* Alt+방향키(뒤로)·Ctrl+Home 은 브라우저 몫 */
        if (k === 'ArrowRight' || k === 'ArrowDown') j = Math.min(all.length - 1, i + 1);
        else if (k === 'ArrowLeft' || k === 'ArrowUp') j = Math.max(0, i - 1);
        else if (k === 'Home') j = 0; else if (k === 'End') j = all.length - 1;
        if (j < 0) return;
        e.preventDefault(); e.stopPropagation(); all[j].focus();
      });
    });
  }
  function swapFrom(html){
    var doc = new DOMParser().parseFromString(html, 'text/html');
    ['pace', 'pace-pick'].forEach(function(id){
      var now = document.getElementById(id), next = doc.getElementById(id);
      if (now && next) now.replaceWith(document.importNode(next, true));
    });
    var ln = document.querySelector('a.pace-ln'), ln2 = doc.querySelector('a.pace-ln');
    if (ln && ln2) ln.replaceWith(document.importNode(ln2, true));
    var S = window.esqSheet, sh = sheetEl();
    if (S && S.isOpen && S.isOpen() && sh && sh.querySelector('.us-pk')) { var st = sh.scrollTop; S.swap(wrap()); sh.scrollTop = st; }
    rove(document); bindHold();
  }
  function plain(f, b){
    if (b && b.name) { var i = document.createElement('input'); i.type = 'hidden'; i.name = b.name; i.value = b.value; f.appendChild(i); }
    HTMLFormElement.prototype.submit.call(f);
  }
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f.matches || !f.matches('form[data-pace]') || !window.fetch || !window.DOMParser) return;
    e.preventDefault();
    var b = e.submitter, fd = new FormData(f), inSheet = !!f.closest('.sheet'), lv = b ? b.value : '';
    if (b && b.name) fd.set(b.name, b.value);
    fd.set('part', '1');                             /* 갈아 끼울 조각만 — 화면 전체는 분마다 사용량을 다시 세어 몇 초가 걸린다(이슈 #20541) */
    fetch(f.action, {method: 'POST', body: new URLSearchParams(fd), credentials: 'same-origin'})
      .then(function(r){
        /* 그새 팀이 잠갔다(이슈 #20575) — 새로 읽으면 단추가 꺼지고 「팀이 잠갔다 — 설정에서 보기」가 선다 */
        if (r.status === 409) { location.reload(); return null; }
        if (!r.ok) throw new Error(String(r.status));
        return r.text();
      })
      .then(function(html){
        if (html === null) return;
        /* 고름은 이미 서버에 섰다 — 갈아 끼우다 지면 폼을 다시 보내지 않고 새로 읽는다 */
        try {
          swapFrom(html);
          var root = inSheet ? sheetEl() : document.getElementById('pace');
          var again = root && root.querySelector('form[data-pace] button[name=level][value="' + lv + '"]');
          if (again) again.focus({preventScroll: true});
        } catch (err) { location.reload(); }
      }, function(){ plain(f, b); });                 /* 네트워크·ok 아닌 응답만 폼 그대로(판단 43) */
  }, true);
  document.addEventListener('click', function(e){
    var t = e.target;
    if (!t || !t.closest) return;
    if (t.closest('[data-pk-close]') && t.closest('.sheet') && window.esqSheet) { e.preventDefault(); window.esqSheet.close(); return; }
    if (!phone()) return;
    var act = t.closest('[data-pact=pace]'), card = t.closest('#pace');
    if (act || (card && !t.closest('a:not(.us-pc-tap),button,summary,form,input'))) { if (open(null)) e.preventDefault(); }
  });
  var fired = false;
  function bindHold(){
    var ln = document.querySelector('a.pace-ln'), F = window.esqFeel;
    if (!ln || !F || !F.press || ln._pkHold) return;
    ln._pkHold = true;
    var pid = null;                                  /* 누르는 손가락 — `esqFeel.press` 는 pointerId 를 넘기지 않아 여기서 잡는다 */
    ln.addEventListener('pointerdown', function(e){ pid = e.pointerId; }, true);
    F.press(ln, {onStart: function(){ fired = false; },
                 onFire: function(){ if (!phone()) return; fired = open(pid); if (fired && F.buzz) F.buzz(F.K.buzz); }});
    ln.addEventListener('click', function(e){ if (fired) { e.preventDefault(); fired = false; } }, true);
    ln.addEventListener('contextmenu', function(e){ if (phone()) e.preventDefault(); });
  }
  window.addEventListener('keydown', function(e){
    if (e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
    var kb = window._kb0, cls = document.body.classList;
    if (cls.contains('hk-g') || cls.contains('hinting')) return;
    if (kb && kb.isEdit && kb.isEdit(e.target)) return;
    if (!document.documentElement.classList.contains('hkon')) return;
    if (layered()) return;
    var k = kb ? kb.ch(e) : '';                      /* 물리 자리로 읽는다 — 한글 자판에서도 t(키 표 R7) */
    if (k !== 't') return;
    var b = document.querySelector('#pace .us-pc-seg button[aria-pressed=true]');
    if (!b || !b.getClientRects().length) return;
    e.preventDefault(); e.stopPropagation();
    if (!e.repeat) b.focus();
  }, true);
  function init(){ rove(document); bindHold(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  window.addEventListener('load', bindHold);          /* `feel.js` 는 본문 뒤에 실린다 — 그때 다시 단다 */
  window.esqPace = {open: open, bind: init};
})();
