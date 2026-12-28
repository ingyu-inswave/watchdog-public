/* 모두 펼치기 · 모두 접기와 편 것 기억(이슈 #20681) — 이슈 목록, 이슈 정보, 커밋, 코드 검색 결과가 함께 쓴다. 접힌 것이 줄줄이 서는 곳에 단추
   하나를 두고, 편 것은 새로 고치거나 다시 와도 펴 둔다. 쪽 안에 그대로 실린다 — 목록은 목록 바로 뒤라 접힌 채 한 번 그려졌다 펴지지 않는다.
   서버가 다는 표식:
   - `[data-foldmem="<자리>"]` — 이 안의 접이는 이 기기에 기억한다(`localStorage` 의 `wd.folds`). 자리는 화면마다 다른 글이다(`issues/work`,
     `issue/20663`, `code/<저장소>?q=…`). 이 밖의 `data-keep-tab` 은 종전대로 그 탭에만 기억한다(web/scroll_keep.js).
   - `[data-foldbox="<묶음>"]` — 단추 `button[data-foldall="<묶음>"]` 하나가 여닫는 범위. 두 표식을 한 요소에 달아도 된다.
   접이는 넷이다 — 목록 행의 펼침 칸(`[data-rel] > button[aria-controls]` — 작업 탭에서는 숨은 단추라 행이 보이는지로 잰다), 펼친 자리의 둘째 층(`[data-rel-of] > button[data-fold]`), 묶음 접이
   (`[data-sf]`), 이름 있는 접이(`details`·체크 칸의 `data-keep-tab`). 메뉴(`details.rowmenu`)와 이름 없는 접이(쓰는 폼)는 건드리지 않는다.
   기억의 꼴은 `{<자리>: {a: {<묶음>: 0|1}, m: {<묶음>|<접이>: 0|1}}}` 이다. 모두 단추는 `a` 를 적고 그 묶음의 `m` 을 비우고(지금 화면에 없는 것도), 하나를
   누르면 `m` 에 적는다. 그래서 모두 편 뒤에 새로 들어온 행도 펴진 채 선다. 펼친 자리의 첫 둘째 층(끝난 하위 이슈뿐인 행)은 서버가 펴서 내니 모두 접기가
   건드리지 않는다 — 접으면 그 행만 두 번 눌러야 펴진다. 묶음 접이의 기억만 종전 자리(`wd.sfold`, web/flow.js)에 둔다.
   걸러진 동안의 모두 단추는 보이는 것만 바꾼다 — 안 보이는 행까지 바꾸면 글을 지운 뒤 놀란다.
   단추는 접힌 것이 하나라도 보이면 「모두 펼치기」, 다 펴졌으면 「모두 접기」다. 접이가 둘 이하면 숨는다. 폰은 단추를 걷고 「이 화면」 칸
   (`.fabact[data-fk="foldall"]`)이 대신 누르므로 그 칸의 이름과 아이콘도 같이 바꾼다. */
(function(){
  if (window._foldMem) return;
  var B = window.WD_BASE || '', K = 'wd.folds' + B, SF_K = 'wd.sfold' + B;
  var SF_ALL = ['resv', 'fresh', 'later', 'pins', 'tail'];      /* flow_view.SF_KEYS 와 같다 */
  var MAX_AT = 60, MAX_ROW = 200;                                                /* 자리와 접이의 상한 — 오래된 것부터 버린다 */
  var NAME = ['모두 펼치기', '모두 접기'], ICON = ['unfold_more', 'unfold_less'];
  var XP = '[data-rel] > button[aria-controls]', LEFT = '[data-rel-of] > button[data-fold]', SF = 'button[data-sf]';
  var BOX = 'input[type=checkbox][data-keep-tab]', FOLDS = [XP, LEFT, SF, 'details[data-keep-tab]', BOX].join(', ');

  function each(l, f){ Array.prototype.forEach.call(l, f); }
  function get(k){ try { return window.localStorage.getItem(k); } catch (x) { return null; } }
  function put(k, v){ try { if (v) window.localStorage.setItem(k, v); else window.localStorage.removeItem(k); } catch (x) { /* 막힌 저장소 — 이번 쪽만 */ } }
  function read(){
    var v = null;
    try { v = JSON.parse(get(K)); } catch (x) { /* 못 읽는 값 — 새로 적는다 */ }
    return v && typeof v === 'object' ? v : {};
  }
  function home(el){ return el.closest('[data-foldmem]'); }
  function at(el){ var h = home(el); return h ? h.getAttribute('data-foldmem') : null; }
  function group(el){ var g = el.closest('[data-foldbox]'); return g ? g.getAttribute('data-foldbox') : ''; }
  function slot(all, p){ var s = all[p]; return {a: s && s.a || {}, m: s && s.m || {}}; }
  function save(all, p, s){
    var ks = Object.keys(s.m);
    while (ks.length > MAX_ROW) delete s.m[ks.shift()];
    delete all[p];                                         /* 지웠다 넣어 맨 뒤(가장 최근)로 보낸다 */
    if (ks.length || Object.keys(s.a).length) all[p] = s;
    ks = Object.keys(all);
    while (ks.length > MAX_AT) delete all[ks.shift()];
    put(K, Object.keys(all).length ? JSON.stringify(all) : '');
  }

  /* ── 접이 하나 ── */
  function keyOf(el){
    if (el.hasAttribute('data-keep-tab')) return el.getAttribute('data-keep-tab');
    return el.hasAttribute('data-fold') ? el.parentNode.id + ' ' + el.getAttribute('data-fold') : el.parentNode.getAttribute('data-key');
  }
  function memKey(el){ return group(el) + '|' + keyOf(el); }
  function lead(el){ return el.matches(LEFT) && !el.previousElementSibling; }      /* 펼친 자리의 첫 둘째 층 — 행을 펴면 바로 보여야 한다 */
  function isOpen(el){ return el.type === 'checkbox' ? el.checked : el.tagName === 'DETAILS' ? el.open : el.getAttribute('aria-expanded') === 'true'; }
  function set(el, on){
    on = !!on;
    if (isOpen(el) === on) return;
    if (el.type === 'checkbox') { el.checked = on; return; }
    if (el.tagName === 'DETAILS') { el.open = on; return; }
    el.setAttribute('aria-expanded', on ? 'true' : 'false');
    if (el.matches(SF)) {                                  /* 상자가 여럿이거나 없다(web/flow.js `sfOpen` 과 같다) */
      each((el.getAttribute('aria-controls') || '').split(' '), function(id){ var x = id && document.getElementById(id); if (x) x.hidden = !on; });
      return;
    }
    var id = el.getAttribute('aria-controls'), a = id ? document.getElementById(id) : el.nextElementSibling;
    if (el.matches(XP)) {
      each(['aria-label', 'title'], function(n){            /* 「관련 이슈 n건 펼치기」 ↔ 「… 접기」(web/flow.js relSet 과 같다) */
        var v = el.getAttribute(n);
        if (v) el.setAttribute(n, v.replace(/(펼치기|접기)$/, on ? '접기' : '펼치기'));
      });
      if (a) a.hidden = !on || el.parentNode.hidden;        /* 거르기가 숨긴 행의 자리는 숨은 채다 */
    } else if (a) a.hidden = !on;
  }
  /* 거르기가 펴거나 숨긴 묶음 접이 — 상태가 사람 것이 아니라 손대지 않는다(web/issuefind.js) */
  function held(el){ return el.hasAttribute('data-sfq') || el.hasAttribute('data-sf0'); }
  function seen(x){ if (x.type === 'checkbox' || x.matches(XP)) x = x.parentNode; return x.checkVisibility ? x.checkVisibility() : x.getClientRects().length > 0; }

  /* ── 기억 ── */
  function note(el, on){
    var p = at(el), all, s, k, g;
    if (p == null) return;
    all = read(); s = slot(all, p); k = memKey(el); g = s.a[group(el)];
    delete s.m[k];
    if (g == null || g !== (on ? 1 : 0)) s.m[k] = on ? 1 : 0;
    save(all, p, s);
  }
  /* root 안의 접이를 기억대로 맞춘다. old 는 방금 떼어 낸 옛 조각 — 거기서 펴져 있던 접이는 누른 기록이 없어도 잇는다(scroll_keep.js 와 같은 규칙).
     fresh 면 아직 안 맞춘 접이만 본다 */
  function apply(root, old, fresh){
    var all = read(), was = {}, to = null;
    root = root || document;
    if (old) each(old.querySelectorAll('details[data-keep-tab][open]'), function(d){ was[d.getAttribute('data-keep-tab')] = 1; });
    try { to = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch (x) { /* 못 읽는 주소 */ }
    function one(el){
      if (fresh && el._fold) return;
      el._fold = 1;
      var h = home(el), s, k, v, a;
      if (!h || el.matches(SF)) return;                     /* 묶음 접이는 web/flow.js `_wfFolds` 가 입힌다 */
      s = slot(all, h.getAttribute('data-foldmem')); k = memKey(el); a = s.a[group(el)];
      v = was[keyOf(el)] || (s.m[k] != null ? s.m[k] : !a && lead(el) ? null : a);
      if (v == null) return;
      if (!v && el.tagName === 'DETAILS' && (h.getAttribute('data-q') || h.getAttribute('data-asked') === '1' || (to && to !== el && el.contains(to)))) return;   /* 거르기가 편 것과 주소가 가리킨 것은 접지 않는다 */
      set(el, v);
    }
    if (root.nodeType === 1 && root.matches(FOLDS)) one(root);
    each(root.querySelectorAll(FOLDS), one);
    if (window._hitsFit) window._hitsFit();
    later();
  }

  /* ── 단추 ── */
  function boxOf(b){ return document.querySelector('[data-foldbox="' + b.getAttribute('data-foldall') + '"]'); }
  /* 묶음의 접이 — 거르기가 행째 숨긴 것과 이 폭에서 접이가 아닌 것(폰에서만 접히는 「n건 더」)은 뺀다 */
  function foldsIn(box){
    var gone = {}, out = [];
    each(box.querySelectorAll(XP), function(c){ if (c.parentNode.hidden) gone[c.getAttribute('aria-controls')] = 1; });
    each(box.querySelectorAll(FOLDS), function(el){
      if (el.closest('[data-foldbox]') !== box || (el.hidden && !el.matches(XP))) return;
      if (el.matches(XP) ? el.parentNode.hidden : el.hasAttribute('data-fold') && gone[el.parentNode.id]) return;
      if (el.matches(SF) && (held(el) || window.getComputedStyle(el).display === 'none')) return;
      out.push(el);
    });
    return out;
  }
  function anyShut(fs){ return fs.some(function(el){ return !isOpen(el) && seen(el); }); }
  function text(el, v){ if (el && el.textContent !== v) el.textContent = v; }
  function attr(el, n, v){ if (el.getAttribute(n) !== v) el.setAttribute(n, v); }
  function sync(){
    each(document.querySelectorAll('button[data-foldall]'), function(b){
      var box = boxOf(b), fs = box ? foldsIn(box) : [], i = !fs.length || anyShut(fs) ? 0 : 1, off = fs.length <= 2;
      if (b.hidden !== off) b.hidden = off;
      text(b.querySelector('.msr'), ICON[i]);
      text(b.querySelector('[data-foldname]'), NAME[i]);
      attr(b, 'aria-label', NAME[i]); attr(b, 'title', NAME[i]);
      var c = b.hasAttribute('data-pact') ? document.querySelector('.fabact[data-fab-pact="' + b.getAttribute('data-pact') + '"]') : null;
      if (!c) return;
      text(c.querySelector('.msr'), ICON[i]); text(c.querySelector('.fabn'), NAME[i]);
      if (c.disabled !== off) c.disabled = off;
    });
  }
  var timer = 0;
  function later(){ if (!timer) timer = setTimeout(function(){ timer = 0; sync(); }, 0); }
  function setAll(box, on){
    var fs = foldsIn(box), p = at(box), g = box.getAttribute('data-foldbox'), v = on ? 1 : 0;
    /* 걸러진 동안 — 보이는 것만. 서버가 거른 목록은 안 맞는 행이 아예 없어 뿌리의 표식으로 안다 */
    var part = !!box.getAttribute('data-q') || !!box.getAttribute('data-lq') || box.getAttribute('data-asked') === '1' || !!box.querySelector('[data-title][hidden], [data-sf0], [data-sfq]');
    var all = read(), s = slot(all, p), sf = false;
    if (!part) { s.a[g] = v; Object.keys(s.m).forEach(function(k){ if (k.indexOf(g + '|') === 0) delete s.m[k]; }); }
    fs.forEach(function(el){
      if (!on && lead(el)) { set(el, true); delete s.m[memKey(el)]; return; }
      set(el, on);
      if (el.matches(SF)) { sf = true; return; }
      delete s.m[memKey(el)];
      if (part && s.a[g] !== v) s.m[memKey(el)] = v;
    });
    if (p != null) save(all, p, s);
    if (sf) put(SF_K, on ? SF_ALL.join(' ') : '');
    if (window._hitsFit) window._hitsFit();                /* 편 파일의 첫 일치를 보이는 자리로 민다(web/code.js) */
    sync();
  }

  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null, b = t && t.closest('button[data-foldall]'), box = b && boxOf(b);
    if (b) {
      e.preventDefault();
      if (box) setAll(box, anyShut(foldsIn(box)));
      /* 메뉴의 항목이면 메뉴를 닫는다 — 편 목록을 가리고, 열린 메뉴는 30초 갱신도 세운다 */
      var m = b.closest('details.rowmenu[open]');
      if (m) { m.removeAttribute('open'); m.querySelector('summary').focus({preventScroll: true}); }
      return;
    }
    var s = t && t.closest('summary'), d = s && s.parentNode;
    if (!d || !d.matches || !d.matches('details[data-keep-tab]') || !home(d)) return;
    if (e.defaultPrevented || t.closest('summary a,summary button,summary input,summary label')) return;      /* 접이를 여닫지 않는 누름 */
    note(d, !d.open);                                       /* 여닫히기 바로 전이다(scroll_keep.js 와 같다) */
  });
  document.addEventListener('change', function(e){
    if (!e.target || !e.target.matches || !e.target.matches(BOX)) return;
    if (home(e.target)) note(e.target, e.target.checked);
    later();
  });

  window._foldMem = {apply: apply, note: note, sync: sync};
  apply(document);
  /* 나중에 들어온 조각(갈아 낀 목록, 치는 대로 바뀌는 검색 결과, 더 받은 기록)도 그려지기 전에 기억대로 맞춘다 */
  if (window.MutationObserver) new MutationObserver(function(ms){
    ms.forEach(function(m){ each(m.addedNodes, function(n){ if (n.nodeType === 1 && n.isConnected && (n.matches('[data-foldmem]') || home(n) || n.querySelector('[data-foldmem]'))) apply(n, null, true); }); });
    later();
  }).observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['aria-expanded', 'hidden', 'open']});
})();
