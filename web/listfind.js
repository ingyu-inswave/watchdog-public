/* 목록 화면의 거르기 엔진(이슈 #20007 판 4) — 배치·회의록·알림이 공용 모듈(web/filterbox.js `window.wdFilter`) 뒤에 인라인으로
   싣는다. 목록 뿌리를 적은 칸(`[data-wd-filter][data-wd-lst]`)마다 그 뿌리의 data 속성에 맞는 엔진을 한 번 붙인다.
   - `[data-wd-tiles]`(배치) — 기본 엔진에 ① 거르는 동안 맞는 타일이 든 접이(`details.bt-more`)를 펴고, 맞는 타일이 없는 접이와
     절(`[data-bt-sec]`)을 숨긴다. 글을 지우면 접이는 거르기 전대로 돌아간다(이슈 #2310) ② 보이는 첫 타일만 `tabindex=0`(숨은
     타일이 쥐고 있으면 Tab 이 격자에 못 들어간다) ③ Enter 는 맨 위 타일을 펼치고 타일에 포커스를 준다(타일에서 Enter 를 누른
     것과 같다, keys.js `enter`). 머리를 눌러서 펼치므로 폰에서는 그 누름을 받는 화면 스크립트(`ui.BATCH_JS`)가 시트를 연다.
     ④ 목록 밖 저장소 줄(`[data-wd-mq]`, 설정 화면 머지 큐 카드로 옮긴 잡의 이름·키)도 같은 글로 거르고 맞은 수에 넣는다.
   - `[data-wd-nlist]`(알림) — 나눠 싣는 목록(`paged`). 지금 주소의 `q` 만 바꿔 조각(`frag=list`)을 받아 뿌리 안쪽을 간다.
     친 글과 목록이 안 맞은 동안 「더 보기」(`[data-wd-nmore]`)를 숨기고(옛 글의 다음 쪽이다), 글이 있으면 「모두 읽음」
     (`[data-wd-readall]`)에 대상 수(`data-n`)를 박는다 — 그 동작은 거른 것만이 아니라 전부를 읽음으로 바꾼다.
   - 그 밖(회의록) — 기본 엔진.
   주소는 지금 쪽 주소에서 만든다 — 콘솔 경로 글자가 없다. 두 번 실려도 칸마다 한 벌이다(`mount`). */
(function(){
  var F = window.wdFilter;
  if (!F) return;
  var FAIL = '거른 목록을 받지 못했다 — 글을 고치면 다시 받는다';

  function tiles(inp, root){
    var eng = F.basic(inp), apply = eng.apply, was = null;         /* was: 거르기 전 접이들의 열림(거르는 동안만) */
    function each(box, sel, f){ Array.prototype.forEach.call(box.querySelectorAll(sel), f); }
    /* box 안 첫 맞는 타일. open 이면 접힌 묶음 속 타일은 뺀다 */
    function hit(box, open){
      var ts = box.querySelectorAll('[data-title]');
      for (var i = 0; i < ts.length; i++) {
        var d = open ? ts[i].closest('details.bt-more') : null;
        if (!ts[i].hidden && (!d || d.open)) return ts[i];
      }
      return null;
    }
    function first(){ return hit(root, true) || hit(root); }
    function folds(q){
      if (q && !was) { was = []; each(root, 'details.bt-more', function(d){ was.push([d, d.open]); }); }
      each(root, 'details.bt-more', function(d){
        var h = !q || !!hit(d);
        d.hidden = !h;
        if (q && h) d.open = true;
      });
      each(root, '[data-bt-sec]', function(s){ s.hidden = !!q && !hit(s); });
      if (!q && was) { was.forEach(function(w){ w[0].open = w[1]; }); was = null; }
    }
    /* 저장소 줄(`[data-wd-mq]`, 이슈 #20168) — 설정 화면 카드로 옮긴 잡의 이름·키를 든 줄. 그 글에 맞으면 남고 맞은 수에 든다
       (0건 줄이 「없다」고 하지 않게). 다 빠지면 줄 묶음(`[data-wd-mqs]`)도 숨는다 */
    function mq(q){
      var n = 0;
      each(document, '[data-wd-mq]', function(x){
        var ok = !q || F.match(q, [], x.getAttribute('data-wd-mq'));
        x.hidden = !ok;
        if (ok && q) n++;
      });
      each(document, '[data-wd-mqs]', function(b){ b.hidden = !!q && !Array.prototype.some.call(b.querySelectorAll('[data-wd-mq]'), function(x){ return !x.hidden; }); });
      return n;
    }
    eng.apply = function(q){
      var res = apply(q), f, n = mq(q);
      if (n && res && typeof res.n === 'number') res.n += n;
      folds(q);
      f = first();
      each(root, '[data-title]', function(t){ t.setAttribute('tabindex', t === f ? '0' : '-1'); });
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
      if (all) all.textContent = (q ? (all.getAttribute('data-n') || '').replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '건 ' : '') + '모두 읽음';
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

  Array.prototype.forEach.call(document.querySelectorAll('[data-wd-filter][data-wd-lst]'), function(inp){
    var root = document.querySelector(inp.getAttribute('data-wd-lst'));
    if (!root || inp._wdFilter) return;
    F.mount(inp, root.hasAttribute('data-wd-tiles') ? tiles(inp, root) : root.hasAttribute('data-wd-nlist') ? notif(inp, root) : F.basic(inp));
  });
})();
