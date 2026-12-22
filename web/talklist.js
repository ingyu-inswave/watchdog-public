/* 대화 목록(이슈 #2348 판 1) — `window.WDTalk.mount(root)`. 뿌리 안의 거르기 칸(`input[data-tl-q]`, 공용 `ui.filter_box`)은
   공용 거르기 모듈(`window.wdFilter`, web/filterbox.js — 이 스크립트 앞에 실린다, 이슈 #20007 판 3)에 붙는다 — 지우기·Esc·수·
   0건 줄·검색 창은 모듈이 하고, 여기는 치는 대로(150ms 쉰 뒤) `root.dataset.src?q=` 로 목록 조각을 받아 목록 칸
   (`[data-tl-list]`)을 가는 일(`server`)과 수(`apply` — 받은 조각 맨 앞 표지 `data-wd-total`, 그 표지의 `data-q` 가 지금 글일
   때만), Enter 로 남은 맨 위 행 열기(`top` — 행이 없으면 모듈이 검색 창)만 넘긴다. 칸은 주소에 안 남긴다(`data-wd-nourl`). 「더 보기」
   (`button[data-tl-more]`)는 `&p=N` 을 받아 그 단추 자리에 줄을 붙인다. 폰(`(pointer:coarse)`)에서 행을 길게 누르면
   (`K.hold` 500ms · `K.slop` 8px 움직이면 취소 · 진동 `K.buzz` — 판단 38, 값은 공용 손맛 모듈 `esqFeel.K` 한 곳 — 이슈 #20186) 시트
   (`window.esqSheet`)가 대화 면·정보 면을 연다(웹 터미널 줄은 이슈 #2395 에서 걷었다). 누르는 동안 행에 `esqFeel.hold` 진행
   (`--hold`·`holding`)이 차고, 움직임·떼기로 취소하면 되감긴다 — 발동은 이 파일의 타이머다.
   목록과 줄은 서버가 그린다 — 여기서는 갈아 끼우기만 한다. 페이지 로드 때 `#tl` 에 저절로 붙는다. */
(function(){
  if (window.WDTalk) return;
  /* 손맛 값은 `esqFeel.K`(web/feel.js — 모든 문서 머리에 동기로 실린다) 한 곳이다: hold·slop·buzz·pending */
  function K(){ return window.esqFeel.K; }

  function tlEsc(s){
    return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; });
  }

  /* 시트를 연 손가락(pointerId) — 시트가 먼저 열리면 브라우저 길게 누르기의 contextmenu 는 손가락 자리를 덮은 시트(목록 밖)에서
     난다. 그 손가락이 눌려 있는 동안은 어디서 난 것이든 막는다(이슈 #20254, web/swipe.js 의 같은 막이). 뿌리마다가 아니라 한 번 건다 */
  var held = null;
  document.addEventListener('contextmenu', function(e){ if (held !== null) e.preventDefault(); });
  ['pointerup', 'pointercancel'].forEach(function(n){
    window.addEventListener(n, function(e){ if (held !== null && e.pointerId === held) held = null; }, true);
  });

  function mount(root){
    if (!root) return null;
    if (root._tl) return root._tl;
    var api = root._tl = {load: function(){}};          /* 대화 면 펼침 판이 처음 조각을 받을 때 `load` 를 부른다 */
    var input = root.querySelector('input[data-tl-q]'), list = root.querySelector('[data-tl-list]');
    var src = root.dataset.src, seq = 0, retry = null, hold = null, olds = 0;
    if (!list || !src) return api;

    function url(extra){
      var v = input ? input.value : '', qs = [];
      if (v.trim()) qs.push('q=' + encodeURIComponent(v));
      if (extra) qs.push(extra);
      return src + (qs.length ? '?' + qs.join('&') : '');
    }

    function tlFail(box){
      box.innerHTML = '<div class="alert"><b>대화 목록을 불러오지 못했다</b><p class="empty-act"><a class="btn ghost sm" href="" data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 읽기</a></p></div>';
    }

    /* 세션 상태를 아직 못 모았거나 낡은 값(서버는 그 요청에 새로 모으기 시작했다)이면 몇 초 뒤 다시 받는다 — 안 받으면 열어 둔 내내
       흐린 빈 고리로 남는다(이슈 #20026). 낡은 값은 갱신이 계속 실패하는 때일 수 있어 세 번까지다 */
    function later(){
      var wait = list.querySelector('[data-pending]');
      if (!wait && !list.querySelector('.tl-old')) { olds = 0; return; }
      if (wait || ++olds <= 3) retry = setTimeout(load, K().pending);
    }

    function load(){
      var my = ++seq;
      clearTimeout(retry);
      return fetch(url(''), {credentials: 'same-origin'})
        .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function(t){
          if (my !== seq) return;                       /* 늦게 온 옛 응답은 버린다 */
          list.innerHTML = t;
          later();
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

    /* 칸 안 수 — 받은 조각이 그 글로 센 수(고정 행 포함)일 때만. 받는 중이면 수를 비운다 */
    function count(q){
      var t = list.querySelector('[data-wd-total]');
      return {n: t && (t.getAttribute('data-q') || '') === q ? parseInt(t.getAttribute('data-wd-total'), 10) || 0 : null};
    }

    /* Enter(설계 2.2) — 남은 맨 위 행을 연다. 행 클릭과 같은 길(`click()`)이라 판·시트도 행을 고를 때처럼 접힌다. 행이 없으면
       null → 모듈이 검색 창을 연다. 목록이 아직 그 글의 조각이 아니면(치자마자 Enter) 그 글로 받고 나서 고른다 */
    function topRow(){
      var rs = list.querySelectorAll('a.tl-row[data-iid]');
      for (var i = 0; i < rs.length; i++) if (!rs[i].hidden) return rs[i];
      return null;
    }
    function top(q){
      var pick = function(){ var a = topRow(); if (!a) return null; a.click(); return false; };
      if (count(q).n !== null) return pick();
      return load().then(pick);
    }

    if (input && window.wdFilter) {
      window.wdFilter.mount(input, {
        apply: count,
        server: function(){ return load(); },
        top: top,
        zero: function(){ return list.querySelector('[data-wd-fzero]'); }
      });
    }

    root.addEventListener('click', function(e){
      var t = e.target;
      var m = t.closest && t.closest('button[data-tl-more]');
      if (m && root.contains(m)) { e.preventDefault(); more(m); }
    });

    /* ── 폰: 행 길게 누르기 → 시트 ── */
    function coarse(){ return !!(window.matchMedia && matchMedia('(pointer:coarse)').matches); }

    function item(href, icon, name){
      return '<a class="sd-b sd-line" href="' + tlEsc(href) + '">' +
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
        '</div></div>';
      return esqSheet.open(html, {hold: pid, label: '대화 고르기'});
    }

    /* 발동 전 취소 — 진행을 그 자리에서 되감는다 */
    function cancel(){
      if (hold) { clearTimeout(hold.t); hold.H.cancel(); hold = null; }
    }

    root.addEventListener('pointerdown', function(e){
      if (e.pointerType === 'mouse' || !coarse() || e.button) return;
      var row = e.target.closest && e.target.closest('a.tl-row[data-tl-info]');
      if (!row || !root.contains(row)) return;
      cancel();
      var me = hold = {x: e.clientX, y: e.clientY, H: window.esqFeel.hold(row), t: setTimeout(function(){
        var pid = e.pointerId;
        if (hold !== me) return;
        hold = null;
        /* 손가락을 뗄 때의 click 은 시트가 삼킨다(esqSheet.open 의 hold) */
        if (sheet(row, pid)) { held = pid; window.esqFeel.buzz(); }
        me.H.end();
      }, K().hold)};
    });
    root.addEventListener('pointermove', function(e){
      if (hold && Math.hypot(e.clientX - hold.x, e.clientY - hold.y) > K().slop) cancel();
    });
    ['pointerup', 'pointercancel', 'pointerleave', 'scroll'].forEach(function(n){
      root.addEventListener(n, function(){ if (hold) cancel(); }, true);
    });
    root.addEventListener('contextmenu', function(e){
      if (coarse() && e.target.closest && e.target.closest('a.tl-row')) e.preventDefault();   /* 길게 누름이 링크 메뉴를 열지 않게 */
    });

    later();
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

    /* 초점을 단추로 — 머리 줄이 넘쳐 단추가 ⋮ 메뉴로 접혔으면(이슈 #20278) 그 메뉴 단추로 */
    function giveBack(){
      var m = btn.getClientRects && !btn.getClientRects().length ? document.querySelector('.tk-dmore') : null;
      (m && m.getClientRects().length ? m : btn).focus();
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
            if (mode === 'sheet') { mode = ''; unwatch(); state(false); giveBack(); }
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
      if (refocus) giveBack();
    }

    btn.addEventListener('click', function(e){
      e.preventDefault();
      if (mode) close(true); else open();
    });
    /* 거르기 칸 안의 Esc 는 칸 몫이다(공용 모듈 — 한 번 지우고 두 번째에 칸에서 나간다, 이슈 #20007 판 3 판단 28) — 판은
       칸 밖의 Esc 에만 닫는다(칸에서 나간 뒤 한 번 더). 캡처 단계라 칸 듣개보다 먼저 돈다 — 여기서 비키지 않으면 첫 Esc 가
       글 대신, 두 번째 Esc 가 칸 나가기 대신 판을 닫는다 */
    document.addEventListener('keydown', function(e){
      if (!mode || e.key !== 'Escape' || e.isComposing || e.defaultPrevented) return;   /* 앞 층이 받았으면 비킨다(이슈 #20292) */
      var t = e.target;
      if (t && t.matches && t.matches('input[data-wd-filter]')) return;
      /* 위에 검색 창이 떠 있으면(0건 줄 단추가 연다) 그 Esc 는 창을 닫는 것 하나다 — 판까지 한 번에 닫지 않는다 */
      if (window._sw && window._sw.isOpen && window._sw.isOpen()) return;
      e.preventDefault(); close(true);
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
