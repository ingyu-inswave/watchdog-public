/* 필터 칸의 필터 메뉴(이슈 #20485 6-1, 시안 판단 75~78·83·89·90) — `window.wdFMenu` 하나. 칸 HTML 은 `ui.filter_box(menu=…)` 가
   그린다: 찾기 줄 `[data-wd-fline]` 안에 칸 맨 앞 필터 단추 `[data-wd-fmenu]`, 바로 뒤 메뉴(`role=menu`, 항목 `[data-fkey]`), 칸 뒤
   켜진 필터 칩 `[data-wd-fchip]`.
   - 단추: 누름·Enter·Space 는 열고 닫기, ↓ 는 열고 첫 항목으로. 새로 열면 늘 닫힌 채에서 시작한다 — 기억할 상태가 없다(판단 78).
   - 메뉴 안: ↑↓ 이동(끝에서 돈다)·Home·End, Enter·Space 고름(닫고 단추로), Esc 닫고 단추로(겹친 층 — `_kb0.takeEsc`, 창 잡기 단계),
     Tab 닫고 기본 이동. 바깥을 누르면 닫힌다. 새 글쇠는 없다(판단 83). 열고 닫기에 움직임은 없다(손맛 값 표).
   - 고르면 찾기 줄에 `wd:fmenu` 사건(`detail: {key, on}`) — 켜고 끄는 항목(`menuitemcheckbox`)은 `on` 이 새 값, 동작 항목은 `on: null`.
     칩을 누르면 그 필터만 끄고(같은 사건, `on: false`) 초점은 칸 입력으로(판단 90).
   - 켜고 끄는 상태가 바뀌면 칩 `hidden`·단추 `.on`·단추 이름(「필터 메뉴 — 켜진 필터 k: 이름들」, 판단 77)을 고친다 — 서버
     `ui.filter_box` 와 같은 글이다. 화면이 상태를 바꿀 때는 `wdFMenu.set(줄 안 원소, key, on)` 을 부른다(사건은 안 낸다).
   자리는 data 속성과 role 로 찾는다 — 클래스 이름에 기대지 않는다. 문서 위임이라 나중에 그린 칸도 받고, 두 번 실려도 한 벌이다. */
(function(){
  if (window.wdFMenu) return;
  var cur = null, kbAt = 0;

  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  function lineOf(el){ return el && el.closest ? el.closest('[data-wd-fline]') : null; }
  function parts(line){
    return {line: line, btn: line.querySelector('[data-wd-fmenu]'), menu: line.querySelector('[role="menu"]')};
  }
  function items(p){ return p.menu ? Array.prototype.slice.call(p.menu.querySelectorAll('[data-fkey]')) : []; }
  function isCheck(it){ return it.getAttribute('role') === 'menuitemcheckbox'; }

  /* 켜진 필터 → 칩·단추 꼴·단추 이름. 이름 글은 `ui.filter_box` 와 같다 */
  function sync(line){
    var p = parts(line), on = [];
    items(p).forEach(function(it){
      if (!isCheck(it)) return;
      var k = it.getAttribute('data-fkey'), v = it.getAttribute('aria-checked') === 'true';
      each(line.querySelectorAll('[data-wd-fchip]'), function(c){ if (c.getAttribute('data-wd-fchip') === k) c.hidden = !v; });
      if (v) on.push(it.getAttribute('data-flabel') || k);
    });
    if (!p.btn) return;
    if (p.btn.classList) p.btn.classList.toggle('on', on.length > 0);
    p.btn.setAttribute('aria-label', on.length ? '필터 메뉴 — 켜진 필터 ' + on.length + ': ' + on.join(', ') : '필터 메뉴');
  }
  function find(line, key){
    var hit = null;
    items(parts(line)).forEach(function(it){ if (!hit && it.getAttribute('data-fkey') === key) hit = it; });
    return hit;
  }
  /* 화면이 상태를 바꿀 때(주소 `c=1` 로 그린 뒤 되돌리기 등) — 사건 없이 꼴만 맞춘다 */
  function set(el, key, on){
    var line = el && el.hasAttribute && el.hasAttribute('data-wd-fline') ? el : lineOf(el), it = line ? find(line, key) : null;
    if (!it || !isCheck(it)) return false;
    it.setAttribute('aria-checked', on ? 'true' : 'false');
    sync(line);
    return true;
  }
  function emit(line, key, on){
    var ev;
    try { ev = new CustomEvent('wd:fmenu', {bubbles: true, detail: {key: key, on: on}}); } catch (_) { return; }
    line.dispatchEvent(ev);
  }

  function open(p, first){
    if (cur && cur.menu !== p.menu) shut(false);
    p.menu.hidden = false;
    p.btn.setAttribute('aria-expanded', 'true');
    cur = p;
    if (first) { var l = items(p); if (l[0]) l[0].focus(); }
  }
  /* 닫는다 — `back` 이면 초점을 단추로(메뉴 안이나 body 에 있을 때만, `_kb0.giveBack`) */
  function shut(back){
    var p = cur;
    if (!p) return;
    cur = null;
    p.menu.hidden = true;
    p.btn.setAttribute('aria-expanded', 'false');
    if (!back) return;
    if (window._kb0 && window._kb0.giveBack) window._kb0.giveBack(p.menu, p.btn);
    else p.btn.focus();
  }
  function pick(p, it){
    var key = it.getAttribute('data-fkey'), on = null;
    if (isCheck(it)) {
      on = it.getAttribute('aria-checked') !== 'true';
      it.setAttribute('aria-checked', on ? 'true' : 'false');
      sync(p.line);
    }
    shut(true);
    emit(p.line, key, on);
  }
  function move(p, d){
    var l = items(p), i = l.indexOf(document.activeElement);
    if (!l.length) return;
    i = d === 'home' ? 0 : d === 'end' ? l.length - 1 : i < 0 ? (d > 0 ? 0 : l.length - 1) : (i + d + l.length) % l.length;
    l[i].focus();
  }

  document.addEventListener('click', function(e){
    var t = e.target, btn = t && t.closest ? t.closest('[data-wd-fmenu]') : null;
    if (btn) {
      /* 글쇠로 이미 열고 닫은 단추의 뒤따르는 누름(Space·Enter 가 낳는 click)은 한 번 버린다 */
      if (!e.detail && Date.now() - kbAt < 400) { kbAt = 0; return; }
      var p = parts(lineOf(btn));
      if (cur && cur.btn === btn) shut(false); else if (p.menu) open(p, false);
      return;
    }
    var it = t && t.closest ? t.closest('[data-fkey]') : null;
    if (it && cur && cur.menu.contains(it)) { pick(cur, it); return; }
    var chip = t && t.closest ? t.closest('[data-wd-fchip]') : null;
    if (chip) {
      var line = lineOf(chip), key = chip.getAttribute('data-wd-fchip');
      if (!line) return;
      if (cur && cur.line === line) shut(false);
      set(line, key, false);
      var inp = line.querySelector('[data-wd-filter]');
      if (inp) inp.focus();
      emit(line, key, false);
      return;
    }
    /* 바깥 누름 — 닫기만(초점은 누른 자리가 가져간다) */
    if (cur && !cur.menu.contains(t)) shut(false);
  });

  document.addEventListener('keydown', function(e){
    if (e.isComposing || e.keyCode === 229 || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target, btn = t && t.closest ? t.closest('[data-wd-fmenu]') : null;
    if (btn) {
      var p = parts(lineOf(btn));
      if (!p.menu) return;
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        kbAt = Date.now();
        if (cur && cur.btn === btn) shut(false); else open(p, false);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        open(p, true);
      } else if (e.key === 'Tab' && cur && cur.btn === btn) {
        shut(false);
      }
      return;
    }
    if (!cur || !t || !cur.menu.contains(t)) return;
    var k = e.key;
    if (k === 'ArrowDown' || k === 'ArrowUp' || k === 'Home' || k === 'End') {
      e.preventDefault();
      move(cur, k === 'ArrowDown' ? 1 : k === 'ArrowUp' ? -1 : k === 'Home' ? 'home' : 'end');
    } else if (k === 'Enter' || k === ' ') {
      var it = t.closest ? t.closest('[data-fkey]') : null;
      if (!it) return;
      e.preventDefault();
      pick(cur, it);
    } else if (k === 'Tab') {
      shut(false);                    /* 기본 이동은 그대로 — 메뉴 항목은 Tab 차례 밖(tabindex=-1)이라 칸 입력으로 간다 */
    }
  });

  /* 초점이 메뉴와 제 단추 밖으로 갔다(Ctrl+K 검색 창 등) — 닫는다. 열어 두면 가려진 메뉴가 첫 Esc 를 먹는다 */
  document.addEventListener('focusin', function(e){
    if (cur && e.target !== cur.btn && !cur.menu.contains(e.target)) shut(false);
  });

  /* 겹친 층 Esc(docs/dev-standards.md 1절) — 창 잡기 단계라 칸·키 층보다 먼저 받는다. 앞 층이 받았으면 비킨다 */
  window.addEventListener('keydown', function(e){
    if (!cur || e.key !== 'Escape') return;
    if (window._kb0 ? window._kb0.takeEsc(e) : (!e.defaultPrevented && !e.isComposing && (e.preventDefault(), true))) {
      e.stopPropagation();
      shut(true);
    }
  }, true);

  window.wdFMenu = {set: set, sync: sync, close: function(){ shut(false); }};
})();
