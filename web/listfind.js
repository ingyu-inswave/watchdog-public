/* 목록 화면의 거르기 엔진(이슈 #20007 판 4) — 배치·회의록·알림이 공용 모듈(web/filterbox.js `window.wdFilter`) 뒤에 인라인으로
   싣는다. 목록 뿌리를 적은 칸(`[data-wd-filter][data-wd-lst]`)마다 그 뿌리의 data 속성에 맞는 엔진을 한 번 붙인다.
   - `[data-wd-tiles]`(배치) — 기본 엔진에 ① 자리 판(`[data-bt-sec]`)·갈래(`.bt-tier`)·켜짐 접이(`details[data-bt-ons]`)·접이
     (`details.bt-more`)를 넘어 거른다 — 맞는 것이 든 것은 펴고 없는 것은 숨긴다. 거르는 동안 뿌리와 탭 줄(`[data-bt-tabs]`)에
     `.filtering`(데스크톱 CSS 가 모든 판과 판 머리를 보인다), 탭마다 맞은 수 「(n)」(`[data-th]`), 0건이면 탭 줄을 숨긴다. 글을
     지우면 거르기 전 열림으로 돌아가고 판 배치는 화면 스크립트(`window.wdBatchPlaces`)에 돌려준다 — 고르던 탭(`.sel`)은 거르기가
     건드리지 않는다(이슈 #2310, #20223 판 1 시안 r3 판단 50·82) ② 보이는 첫 타일만 `tabindex=0`(숨은 타일이 쥐고 있으면 Tab 이
     격자에 못 들어간다) ③ Enter 는 맨 위 타일을 펼치고 타일에 포커스를 준다(타일에서 Enter 를 누른 것과 같다, keys.js `enter`).
     머리를 눌러서 펼치므로 폰에서는 그 누름을 받는 화면 스크립트(`ui.BATCH_JS`)가 시트를 연다. ④ 판 안 `[data-wd-mq]` 줄(머지 큐
     줄 — 설정 화면 카드로 옮긴 잡의 이름·키, 공용 조각 줄)도 같은 글로 거르고 줄 하나를 1건으로 센다. 타일이 0인 판도 그 줄이
     맞으면 남는다. 판 머리 수는 그대로다(r2 판단 32). 판 끝 조각(push 집계)은 `data-wd-fhide` 라 거르는 동안 숨는다(판단 81).
   - `[data-wd-nlist]`(알림) — 나눠 싣는 목록(`paged`). 지금 주소의 `q` 만 바꿔 조각(`frag=list`)을 받아 뿌리 안쪽을 간다.
     친 글과 목록이 안 맞은 동안 「더 보기」(`[data-wd-nmore]`)를 숨기고(옛 글의 다음 쪽이다), 글이 있으면 「모두 읽음」
     (`[data-wd-readall]`)에 대상 수를 박는다 — 거른 것 가운데 안 읽은 줄(조각 끝 표지 `data-wd-unread`)만 읽음으로 바꾸고, 0건이거나 아직
     안 맞은 동안은 못 누른다(이슈 #20680).
   - 그 밖(회의록) — 기본 엔진.
   주소는 지금 쪽 주소에서 만든다 — 콘솔 경로 글자가 없다. 두 번 실려도 칸마다 한 벌이다(`mount`). */
(function(){
  var F = window.wdFilter;
  if (!F) return;
  var FAIL = '필터 결과 목록을 받지 못했다 — 글을 고치면 다시 받는다';

  function tiles(inp, root){
    var eng = F.basic(inp), apply = eng.apply, was = null, early = false;   /* was: 거르기 전 접이·판들의 열림(거르는 동안만) */
    var FOLDS = 'details.bt-more, details[data-bt-ons], [data-bt-sec]';
    function each(box, sel, f){ Array.prototype.forEach.call(box.querySelectorAll(sel), f); }
    function some(box, sel, f){ return Array.prototype.some.call(box.querySelectorAll(sel), f); }
    function strip(){ return document.querySelector('[data-bt-tabs]'); }
    /* 그려지는 타일인가 — 숨은 것과 닫힌 접이·판 안은 아니다(타일 안 접이는 조상이 아니라 상관없다) */
    function drawn(t){
      if (t.hidden) return false;
      for (var e = t.parentElement; e && e !== root; e = e.parentElement) if (e.hidden || (e.tagName === 'DETAILS' && !e.open)) return false;
      return true;
    }
    /* box 안 첫 맞는 타일. open 이면 닫힌 접이·판 속 타일은 뺀다 */
    function hit(box, open){
      var ts = box.querySelectorAll('[data-title]');
      for (var i = 0; i < ts.length; i++) if (open ? drawn(ts[i]) : !ts[i].hidden) return ts[i];
      return null;
    }
    /* 맞은 것 — 타일과 보이는 `[data-wd-mq]` 줄(머지 큐 줄·공용 조각 줄)이 다 친다. 타일 0인 판도 줄이 맞으면 남는다(「노트북」 꼴) */
    function hits(box){
      var n = 0;
      each(box, '[data-title], [data-wd-mq]', function(x){ if (!x.hidden) n++; });
      return n;
    }
    function first(){ return hit(root, true) || hit(root); }
    function places(){ var out = []; each(root, '[data-bt-sec]', function(s){ out.push(s); }); return out; }
    /* 접이·갈래·판 — 맞는 것이 든 것은 펴고 없는 것은 숨긴다. 판마다 맞은 수를 그 탭의 `[data-th]` 에(r3 몫 1, 판단 50) */
    function folds(q, n){
      var tb = strip(), P = window.wdBatchPlaces;
      if (q && !was) {
        was = [];
        each(root, FOLDS, function(d){ was.push([d, d.open]); });
        early = !P;                                                   /* 화면 스크립트보다 먼저 적었다 — 주소 `?q=` 로 연 화면 */
      }
      each(root, 'details.bt-more, details[data-bt-ons]', function(d){
        var h = !q || !!hits(d);
        d.hidden = !h;
        if (q && h) d.open = true;
      });
      each(root, '.bt-tier', function(s){ s.hidden = !!q && !hits(s); });
      places().forEach(function(s){
        var k = hits(s), key = s.getAttribute('data-place-key');
        s.hidden = !!q && !k;
        if (q && k) s.open = true;
        if (tb && key) each(tb, '[data-tab]', function(a){
          if (a.getAttribute('data-tab') !== key) return;
          var c = a.querySelector('[data-th]');
          if (c) c.textContent = q ? '(' + k + ')' : '';
        });
      });
      /* 거르는 동안은 모든 판이 머리와 함께 한 목록이다(화면 CSS batch.css) — 0건이면 탭 줄도 숨는다 */
      root.classList.toggle('filtering', !!q);
      if (tb) { tb.classList.toggle('filtering', !!q); tb.hidden = !!q && !n; }
      if (!q && was) {
        was.forEach(function(w){ w[0].open = w[1]; });
        was = null;
        /* 판 배치는 화면 스크립트(batch.js `wdBatchPlaces`) 몫으로 돌린다 — 데스크톱은 고르던 판(`.sel`, 거르기는 안 건드린다)을 다시 고르고
           (주소는 안 쓴다), 주소 글로 열린 폰은 처음 열림을 다시 한다(그때 적은 열림은 서버 그림이라) */
        if (P && !P.phone()) {
          var sel = places().filter(function(s){ return s.classList.contains('sel'); })[0];
          if (sel) P.select(sel.getAttribute('data-place-key'), false, false);
        } else if (P && early) P.start();
        early = false;
      }
    }
    eng.apply = function(q){
      var res = apply(q), n = 0, f, P;
      each(root, '[data-wd-mq]', function(x){
        var ok = !q || F.match(q, [], x.getAttribute('data-wd-mq'));
        x.hidden = !ok;
        if (ok && q) n++;
      });
      if (n && res && typeof res.n === 'number') res.n += n;
      folds(q, res && typeof res.n === 'number' ? res.n : n);
      P = window.wdBatchPlaces;
      if (P) P.fixTab();
      else {
        f = first();
        each(root, '[data-title]', function(t){ t.setAttribute('tabindex', t === f ? '0' : '-1'); });
      }
      return res;
    };
    /* 접이를 먼저 편다 — 편 타일은 격자 한 줄을 다 써 자리가 바뀌고, 포커스가 바뀐 자리로 화면을 옮긴다 */
    eng.top = function(){
      var t = first(), m = t ? t.querySelector('[data-nav-main]') : null, d = m ? m.closest('details') : null;
      if (!t) return null;
      if (d && !d.open) m.click();
      t.focus();
      return false;
    };
    return eng;
  }

  function notif(inp, root){
    var line = null;
    /* 실패 한 줄 — 목록은 그대로 두고 뿌리 바로 앞에 세운다(뿌리 안은 조각이 갈릴 때 지워진다) */
    function fail(on){
      if (on && !line) {
        line = document.createElement('p');
        line.setAttribute('class', 'meta');
        line.setAttribute('role', 'status');
        line.setAttribute('data-wd-ferr', '');
        line.textContent = FAIL;
        root.parentNode.insertBefore(line, root);
      } else if (!on && line) {
        line.parentNode.removeChild(line);
        line = null;
      }
    }
    function now(q){ return inp.value.trim() === q; }
    /* 조각은 1초 넘게 걸린다 — 그 사이 사람이 편 묶음, 연 「⋯」 메뉴, 목록 안 포커스를 갈고 나서 되돌린다. 새 조각에 없는
       묶음은 버린다(글에 안 맞아 빠졌다). 되돌릴 일을 하는 함수를 돌려준다 */
    function keep(){
      var fk = window._focusKeep && window._focusKeep.key(root), was = [], act = document.activeElement;
      var sum = act && act.tagName === 'SUMMARY' ? act.parentNode : null;       /* 접이 머리는 `_focusKeep` 열쇠가 없다 */
      Array.prototype.forEach.call(root.querySelectorAll('[data-iid]'), function(g){
        var m = g.querySelector('details.rowmenu');
        if (g.open || (m && m.open) || (sum && (sum === g || sum === m)))
          was.push({iid: g.getAttribute('data-iid'), open: g.open, menu: m && m.open, at: sum ? (sum === g ? 1 : sum === m ? 2 : 0) : 0});
      });
      return function(){
        was.forEach(function(w){
          var g = root.querySelector('[data-iid="' + w.iid + '"]'), m = g ? g.querySelector('details.rowmenu') : null;
          if (g && w.open && g.tagName === 'DETAILS') g.open = true;
          if (m && w.menu) m.open = true;
          var s = w.at && (w.at === 2 ? m : g), head = s ? s.querySelector('summary') : null;
          if (head) head.focus({preventScroll: true});
        });
        if (fk) window._focusKeep.restore(root, fk);
      };
    }
    function load(q){
      var u = F.withQ(location.pathname + location.search, q);
      return fetch(u + (u.indexOf('?') < 0 ? '?' : '&') + 'frag=list', {credentials: 'same-origin'})
        .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function(t){
          var box = document.createElement('template');
          box.innerHTML = t;
          var m = box.content.querySelector('[data-wd-total]');
          if (!m) throw new Error('표지 없음');             /* 조각이 아닌 쪽이 200 으로 왔다 — 목록을 덮지 않는다 */
          if (!now(m.getAttribute('data-q') || '')) return;  /* 그 사이 글을 고쳤다 — 늦게 온 옛 답은 버린다 */
          var back = keep();
          root.innerHTML = t;
          back();
          fail(false);
        })
        .catch(function(){ if (now(q)) fail(true); });
    }
    var eng = F.paged(inp, load), server = eng.server, apply = eng.apply;
    eng.apply = function(q){
      var res = apply(q), more = root.querySelector('[data-wd-nmore]'), all = document.querySelector('[data-wd-readall]');
      if (more) more.hidden = !eng.synced(q);
      if (all) {
        var ok = eng.synced(q), m = q && ok ? root.querySelector('[data-wd-unread]') : null, b = all.closest('button');
        var n = m ? m.getAttribute('data-wd-unread') || '0' : q ? '' : all.getAttribute('data-n') || '';
        /* 종류를 고른 채 글을 지웠으면 그 종류의 수를 말한다 — `data-n` 은 서버가 그 고름으로 센 수다 */
        all.textContent = (n && (q || all.hasAttribute('data-kinds')) ? n.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '건 ' : '') + '모두 읽음';
        if (b) b.disabled = !ok || n === '0';
      }
      return res;
    };
    /* 받을 것이 없으면 목록이 이미 그 글이다 — 앞 글의 실패 줄을 걷는다 */
    eng.server = function(q){
      var p = server(q);
      if (!p) fail(false);
      return p;
    };
    return eng;
  }

  /* 착지(이슈 #20485 6-1, 판단 31·58) — 주소 `at` 의 타일(`data-key`)이 든 판을 고른 판으로 하고, 필터가 가렸어도 보이게 한 뒤 표시·초점을
     준다. 판을 고르는 손잡이(`window.wdBatchPlaces`)는 이 모듈 뒤에 실리는 화면 스크립트 몫이라 문서를 다 읽은 뒤에 한다. 없으면 판 탭을 누른다 */
  function landTile(root){
    var at = '', L = window.wdLand;
    try { at = new URLSearchParams(location.search).get('at') || ''; } catch (_) { return; }
    if (!at || !L) return;
    var t = Array.prototype.filter.call(root.querySelectorAll('[data-key]'), function(x){ return x.getAttribute('data-key') === at; })[0];
    if (!t) return;
    var sec = null, e, P = window.wdBatchPlaces, key, tab, strip = document.querySelector('[data-bt-tabs]');
    for (e = t; e && e !== root; e = e.parentElement) {
      e.hidden = false;
      if (e.tagName === 'DETAILS') e.open = true;
      if (!sec && e.hasAttribute('data-bt-sec')) sec = e;
    }
    if (strip) strip.hidden = false;
    key = sec ? sec.getAttribute('data-place-key') : '';
    if (key) {
      if (P) { if (P.phone()) P.openOnly(key, false); else P.select(key, false, false); }
      else if ((tab = document.querySelector('[data-bt-tabs] a[data-tab="' + key + '"]'))) tab.click();
    }
    L.mark(t);
  }
  var landRoots = [];

  Array.prototype.forEach.call(document.querySelectorAll('[data-wd-filter][data-wd-lst]'), function(inp){
    var root = document.querySelector(inp.getAttribute('data-wd-lst'));
    if (!root || inp._wdFilter) return;
    F.mount(inp, root.hasAttribute('data-wd-tiles') ? tiles(inp, root) : root.hasAttribute('data-wd-nlist') ? notif(inp, root) : F.basic(inp));
    if (root.hasAttribute('data-wd-tiles')) landRoots.push(root);
  });
  function landAll(){ landRoots.forEach(landTile); }
  if (landRoots.length) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', landAll);
    else landAll();
  }
})();
