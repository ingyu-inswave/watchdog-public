/* 문서 화면의 돌아가는 줄과 닿은 절(이슈 #1619, #1611 판단 기록 결정 25·26·28) — 관제소 md 문서 화면
   (`docs_page._render_md`)과 안내서 html 의 복귀 줄(`docs_page._bar`)이 인라인으로 싣는다.
   - `a[data-back]`: 떠나온 화면으로 가는 링크. 이름과 주소는 서버가 자기 화면 표에서 지었다(요청 글자를 되울리지 않는다).
     누르면 뒤로 가기와 같다 — 떠나온 화면(같은 출처·같은 경로)이 이 문서 바로 앞 기록이면, 이 문서 안에서 쌓인 절 이동만큼
     함께 거슬러 떠나기 전 자리로 간다. 아니면(새 탭으로 열었다 등) 링크대로 그 화면을 연다. 절 이동 수는 기록마다 `dmd` 로 단다.
   - `[data-dm-hub]`: 허브에서 거르던 말이 있으면 「문서 허브 — 「…」 거르던 자리」로 적고 그 주소로 잇는다(글자는 textContent).
   - `[data-dm-toc]`: 닿은 절이 든 `##` 절을 목록에서 굵게(`aria-current`). 검색 창 주소(`#sw?q=…`)는 절이 아니라 건너뛴다.
   닿은 절의 칠과 위 띄우기는 CSS(`:target`)가 한다. */
(function(){
  'use strict';
  var depth = 0;
  function state(){ return history.state || {}; }
  function stamp(n){
    try { var s = Object.assign({}, history.state || {}); s.dmd = n; history.replaceState(s, ''); } catch (_) {}
  }
  function ref(){
    try { var r = document.referrer ? new URL(document.referrer) : null; return r && r.origin === location.origin ? r : null; }
    catch (_) { return null; }
  }
  function path(a){ try { return new URL(a.href, location.href).pathname; } catch (_) { return ''; } }
  function hashId(){
    var h = location.hash || '';
    if (!h || h === '#' || h.indexOf('#sw') === 0) return '';
    try { return decodeURIComponent(h.slice(1)); } catch (_) { return h.slice(1); }
  }
  function current(){
    var toc = document.querySelector('[data-dm-toc]');
    if (!toc) return;
    var links = [].slice.call(toc.querySelectorAll('a[href^="#"]')), id = hashId(), el = id && document.getElementById(id), hit = null;
    links.forEach(function(a){
      a.removeAttribute('aria-current');
      var t = null;
      try { t = el && document.getElementById(decodeURIComponent(a.getAttribute('href').slice(1))); } catch (_) { t = null; }
      if (t && (t === el || (t.compareDocumentPosition(el) & 4))) hit = a;
    });
    if (hit) hit.setAttribute('aria-current', 'true');
  }
  var s0 = state();
  if (typeof s0.dmd === 'number') depth = s0.dmd; else stamp(0);
  window.addEventListener('popstate', function(){ var s = state(); if (typeof s.dmd === 'number') depth = s.dmd; });
  window.addEventListener('hashchange', function(){
    var s = state();
    if (typeof s.dmd === 'number') depth = s.dmd; else { depth += 1; stamp(depth); }
    current();
  });
  document.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('a[data-back]');
    if (!a || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    /* 여기서 묻기 판이 폰에서 쌓은 기록 칸(`{ask:1}`, web/herask.js)도 이 문서의 것이다 — 그 칸에서 절로 갔으면 `dmd` 가 이미 셌다 */
    var r = ref(), s = state(), n = depth + 1 + (s.ask && typeof s.dmd !== 'number' ? 1 : 0);
    if (r && r.pathname === path(a) && history.length > n){ e.preventDefault(); history.go(-n); }
  });
  function boot(){
    var hub = document.querySelector('[data-dm-hub]'), r = ref();
    if (hub && r && r.pathname === path(hub)){
      var q = (r.searchParams.get('q') || '').trim(), t = hub.querySelector('[data-dm-hubt]');
      if (q && t){
        t.textContent = '문서 허브 — 「' + q + '」 거르던 자리';
        hub.setAttribute('href', r.pathname + '?q=' + encodeURIComponent(q));
      }
    }
    current();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
