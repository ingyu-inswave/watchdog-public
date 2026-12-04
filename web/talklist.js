/* 대화 목록(이슈 #2348 판 1) — `window.WDTalk.mount(root)`. 뿌리 안의 거르기 칸(`input[data-tl-q]`)은 치는 대로(250ms 늦춰,
   Enter 없음 — 판단 39) `root.dataset.src?q=` 로 목록 조각을 받아 목록 칸(`[data-tl-list]`)을 갈고, 「더 보기」
   (`button[data-tl-more]`)는 `&p=N` 을 받아 그 단추 자리에 줄을 붙인다. 폰(`(pointer:coarse)`)에서 행을 길게 누르면
   (500ms · 8px 움직이면 취소 · 진동 10ms — 판단 38) 시트(`window.esqSheet`)가 대화 면·정보 면·터미널를 연다.
   목록과 줄은 서버가 그린다 — 여기서는 갈아 끼우기만 한다. 페이지 로드 때 `#tl` 에 저절로 붙는다. */
(function(){
  if (window.WDTalk) return;
  var HOLD_MS = 500, MOVE_PX = 8, BUZZ_MS = 10, WAIT_MS = 250, PENDING_MS = 5000;

  function tlEsc(s){
    return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; });
  }

  function mount(root){
    if (!root) return null;
    if (root._tl) return root._tl;
    var api = root._tl = {load: function(){}};          /* 대화 면 펼침 판이 처음 조각을 받을 때 `load` 를 부른다 */
    var input = root.querySelector('input[data-tl-q]'), list = root.querySelector('[data-tl-list]');
    var src = root.dataset.src, seq = 0, timer = null, retry = null, hold = null;
    if (!list || !src) return api;

    function url(extra){
      var v = input ? input.value : '', qs = [];
      if (v.trim()) qs.push('q=' + encodeURIComponent(v));
      if (extra) qs.push(extra);
      return src + (qs.length ? '?' + qs.join('&') : '');
    }

    function tlFail(box){
      box.innerHTML = '<div class="alert"><b>대화 목록을 불러오지 못했다</b> <a href="">새로고침</a></div>';
    }

    function load(){
      var my = ++seq;
      clearTimeout(retry);
      fetch(url(''), {credentials: 'same-origin'})
        .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function(t){
          if (my !== seq) return;                       /* 늦게 온 옛 응답은 버린다 */
          list.innerHTML = t;
          if (list.querySelector('[data-pending]'))     /* 세션 상태를 아직 못 모았다 — 몇 초 뒤 다시 받는다 */
            retry = setTimeout(load, PENDING_MS);
        })
        .catch(function(){ if (my === seq) tlFail(list); });
    }

    function more(btn){
      if (btn.disabled) return;
      btn.disabled = true;
      var my = seq;
      fetch(url('p=' + encodeURIComponent(btn.dataset.p || '1')), {credentials: 'same-origin'})
        .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function(t){
          if (my !== seq || !btn.parentNode) return;    /* 그 사이 거르기가 바뀌었으면 버린다 */
          btn.insertAdjacentHTML('beforebegin', t);
          btn.parentNode.removeChild(btn);
        })
        .catch(function(){ btn.disabled = false; });
    }

    function clear(){
      if (input) { input.value = ''; input.focus(); }
      load();
    }

    if (input) {
      input.addEventListener('input', function(){
        clearTimeout(timer);
        timer = setTimeout(load, WAIT_MS);
      });
      input.addEventListener('keydown', function(e){
        if (e.key === 'Enter') e.preventDefault();      /* Enter 없음 — 치는 대로 걸러진다 */
      });
    }

    root.addEventListener('click', function(e){
      var t = e.target;
      var m = t.closest && t.closest('button[data-tl-more]');
      if (m && root.contains(m)) { e.preventDefault(); more(m); return; }
      var c = t.closest && t.closest('[data-tl-clear]');
      if (c && root.contains(c)) { e.preventDefault(); clear(); }
    });

    /* ── 폰: 행 길게 누르기 → 시트 ── */
    function coarse(){ return !!(window.matchMedia && matchMedia('(pointer:coarse)').matches); }

    function item(href, icon, name, blank){
      return '<a class="sd-b sd-line" href="' + tlEsc(href) + '"' + (blank ? ' target="_blank" rel="noopener"' : '') + '>' +
             '<span class="msr" aria-hidden="true">' + icon + '</span><span>' + tlEsc(name) + '</span></a>';
    }

    function sheet(row, pid){
      if (!window.esqSheet) return false;
      var title = (row.querySelector('.tl-t') || row).textContent.replace(/\s+/g, ' ').trim();
      var html = '<div class="shead sd-head"><b class="sd-t">' + tlEsc(title) + '</b>' +
        '<button type="button" class="sclose" aria-label="닫기">&times;</button></div>' +
        '<div class="sd-body"><div class="sd-acts sd-lines">' +
        item(row.getAttribute('href'), 'forum', '대화 면') +
        (row.dataset.tlInfo ? item(row.dataset.tlInfo, 'article', '정보 면') : '') +
        (row.dataset.tlTerm ? item(row.dataset.tlTerm, 'terminal', '터미널', true) : '') +
        '</div></div>';
      return esqSheet.open(html, {hold: pid, label: '대화 고르기'});
    }

    function cancel(){
      if (hold) { clearTimeout(hold.t); hold = null; }
    }

    root.addEventListener('pointerdown', function(e){
      if (e.pointerType === 'mouse' || !coarse() || e.button) return;
      var row = e.target.closest && e.target.closest('a.tl-row[data-tl-info]');
      if (!row || !root.contains(row)) return;
      cancel();
      hold = {x: e.clientX, y: e.clientY, t: setTimeout(function(){
        var pid = e.pointerId;
        hold = null;
        /* 손가락을 뗄 때의 click 은 시트가 삼킨다(esqSheet.open 의 hold) */
        if (sheet(row, pid) && navigator.vibrate) { try { navigator.vibrate(BUZZ_MS); } catch (x) {} }
      }, HOLD_MS)};
    });
    root.addEventListener('pointermove', function(e){
      if (hold && Math.hypot(e.clientX - hold.x, e.clientY - hold.y) > MOVE_PX) cancel();
    });
    ['pointerup', 'pointercancel', 'pointerleave', 'scroll'].forEach(function(n){
      root.addEventListener(n, function(){ if (hold) cancel(); }, true);
    });
    root.addEventListener('contextmenu', function(e){
      if (coarse() && e.target.closest && e.target.closest('a.tl-row')) e.preventDefault();   /* 길게 누름이 링크 메뉴를 열지 않게 */
    });

    if (list.querySelector('[data-pending]')) retry = setTimeout(load, PENDING_MS);
    api.load = load;
    return api;
  }

  /* ── 대화 면 머리의 「대화 목록」 단추(`button.tk-tl`, 이슈 #2348 판 1) ──
     데스크톱은 머리 아래 펼침 판(`.tk-tlp`), 폰(`(pointer:coarse)` 이고 1179px 이하)은 92% 아래 시트(`window.esqSheet` 의
     `full`)다 — 시트가 없는 화면이면 같은 꼴로 CSS 가 판을 아래에 붙여 세운다. 열면 거르기 칸에 바로 친다. 닫힘은 Esc(단추로
     초점 복귀)·바깥 누름·행 고름. 열 때마다 조각을 받고(응답이 올 때까지 앞 내용을 둔다), 지금 이슈 행에는
     `aria-current="page"` 를 단다. 목록과 줄은 서버가 그린다 — 위 `mount` 가 갈아 끼운다. */
  function face(btn){
    var wrap = document.querySelector('.tk-tlp'), home = wrap && wrap.querySelector('.tl-root');
    if (!home || btn._face) return;
    btn._face = 1;
    var iid = btn.dataset.iid || '', mode = '', obs = [];

    function phone(){
      return !!(window.matchMedia && matchMedia('(pointer:coarse)').matches && matchMedia('(max-width:1179px)').matches);
    }
    function mark(root){
      Array.prototype.forEach.call(root.querySelectorAll('a.tl-row[data-iid]'), function(a){
        if (a.dataset.iid === iid) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
      });
    }
    function watch(root){                                /* 조각이 갈릴 때마다 지금 이슈 표시를 다시 단다 */
      mark(root);
      if (!window.MutationObserver) return;
      var list = root.querySelector('[data-tl-list]');
      if (!list) return;
      var o = new MutationObserver(function(){ mark(root); });
      o.observe(list, {childList: true, subtree: true});
      obs.push(o);
    }
    function unwatch(){ obs.forEach(function(o){ o.disconnect(); }); obs = []; }
    function state(on){ btn.setAttribute('aria-expanded', on ? 'true' : 'false'); }
    function focusQ(root){
      var q = root && root.querySelector('input[data-tl-q]');
      if (q) q.focus();
    }

    function open(){
      if (mode) return;
      if (phone() && window.esqSheet) {
        var html = '<div class="shead sd-head"><b class="sd-t">대화 목록</b>' +
          '<button type="button" class="sclose" aria-label="닫기">&times;</button></div>' +
          '<div class="sd-body tk-tls">' + home.outerHTML.replace(' id="tk-tl"', '') + '</div>';
        if (!esqSheet.open(html, {full: true, label: '대화 목록'})) return;
        var root = document.querySelector('.sheet .tk-tls .tl-root');
        if (!root) return;
        mode = 'sheet';
        var sheetEl = document.querySelector('.sheet');       /* 시트를 끌어내리거나 스크림으로 닫은 경우 — 껍데기에는 닫힘 알림이 없다 */
        if (sheetEl && window.MutationObserver) {
          var so = new MutationObserver(function(){
            if (window.esqSheet && esqSheet.isOpen()) return;
            so.disconnect();
            if (mode === 'sheet') { mode = ''; unwatch(); state(false); btn.focus(); }
          });
          so.observe(sheetEl, {attributes: true, attributeFilter: ['class']});
        }
        var a = mount(root);
        watch(root);
        if (a) a.load();
        focusQ(root);
      } else {
        wrap.hidden = false;
        mode = 'panel';
        var b = mount(home);
        watch(home);
        if (b) b.load();                      /* 열 때마다 새로 받는다 — 응답이 올 때까지 앞 내용을 둔다 */
        focusQ(home);
      }
      state(true);
    }

    function close(refocus){
      if (!mode) return;
      if (mode === 'sheet') { if (window.esqSheet && esqSheet.isOpen()) esqSheet.close(); }
      else wrap.hidden = true;
      mode = '';
      unwatch();
      state(false);
      if (refocus) btn.focus();
    }

    btn.addEventListener('click', function(e){
      e.preventDefault();
      if (mode) close(true); else open();
    });
    document.addEventListener('keydown', function(e){
      if (mode && e.key === 'Escape') { e.preventDefault(); close(true); }
    }, true);
    document.addEventListener('pointerdown', function(e){      /* 판 밖 누름 — 시트는 껍데기가 스크림으로 닫는다 */
      if (mode !== 'panel') return;
      var t = e.target;
      if (wrap.contains(t) || btn.contains(t)) return;
      close(false);
    }, true);
    document.addEventListener('click', function(e){            /* 행 고름 — 이동은 링크가 하고 판은 접는다 */
      if (!mode) return;
      var row = e.target.closest && e.target.closest('a.tl-row');
      if (row && (wrap.contains(row) || row.closest('.tk-tls'))) close(false);
    }, true);
  }

  window.WDTalk = {mount: mount};
  var r = document.getElementById('tl');
  if (r) mount(r);
  var fb = document.querySelector('button.tk-tl');
  if (fb) face(fb);
})();
