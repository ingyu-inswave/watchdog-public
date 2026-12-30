/* 규칙 화면(`/rules`, 이슈 #20293 판 1) — `rules_page.render_page` 가 밀기 엔진·행 판·거르기 칸(`FILTERBOX_JS`) 뒤에 인라인으로 싣는다.
   정본은 specs/2026-12-11-rules-view-20293-mockups/decisions.md 판단 22·24·49 다. 하는 일 셋:
     1. 도구 줄 거르기 칸(`ui.filter_box`, 목록 뿌리 `[data-ru-list]`)에 `wdFilter.mount(inp, wdFilter.basic(inp))` 를 한 번 붙인다. 뿌리는
        다시 재는 동안 조각으로 갈려 끼워지므로(web/frag.js 의 `replaceWith`) 뿌리의 부모를 지켜보다가 칸에 글이 있으면 다시 거른다.
     2. 칸에 글이 있는 동안 맞는 줄이 든 접이(`details` — 살필 것 묶음·공통 몫·기준 안 나머지)를 열고 `data-ru-opened` 표지를 단다. 글이
        비면 표지 단 것만 닫는다 — 사람이 연 접이는 그대로다. 글을 고쳐 더는 맞는 줄이 없는 표지 단 접이도 닫는다.
     3. 폰: 도구 줄은 숨어 있다. ＋ 판 「파일 거르기」가 누르는 숨은 단추(`[data-pact=filter]`)를 누르면 `body.ru-find` 로 줄을 잠시 세우고
        칸에 포커스한다. 닫기(`[data-ru-close]`)는 글을 지우고 줄을 걷는다. 빈 칸에서 `Esc` 도 걷는다(글이 있으면 `Esc` 는 지우기만 —
        web/filterbox.js 몫이다). 데스크톱에서는 줄이 늘 서고 표지는 꼴에 아무 일도 안 한다.
   친 글은 주소 `q` 에 남고(web/filterbox.js) 서버가 그 글로 칸을 채워 그린다. 다시 읽기 링크의 `q` 는 `data-keepq` 로 filterbox.js 가,
   당겨서 새로고침 주소(`[data-ptr-go]`)의 `q` 는 여기서 거를 때마다 고친다 — 다시 읽어도 거른 채다.
   판 2(이슈 #20293, 판단 20·45·56) — 맡기기 폼(`form[data-ru-fix]`, 서버가 그린다)을 움직이는 일 넷이 더 있다:
     4. 보내기 — 폼의 submit 을 붙잡아(문서 잡기 단계라 판·시트 안 복제 폼도 한 길이다) 10초 유예로 건다(`esqSwipe.defer` 의 json 모드).
        토스트 「되돌리기」·「지금 보내기」, 단추 글은 「보내는 중 — 한 번 더 누르면 바로」. 한 번 더 누르면(Ctrl+Enter 도 같은 길) 바로 보낸다 —
        첫 누름 뒤 600ms 안의 둘째는 엔진이 무시한다(판단 20). 같은 줄의 폼(원본·복제)은 `data-row-key` 로 한 짝이라 유예 하나를 나눈다.
     5. 빈 글 끄기 — 글 칸이 비면(하위 폴더 규칙이면 폴더 칸도) 단추가 꺼지고 「글을 적으면 켜진다」가 선다(판단 56). 판·시트 안 복제 폼에서
        고친 글·자리는 그 줄 원본 폼에 거울로 옮긴다 — Enter(판 주 동작)는 원본 단추를 누르므로 고친 글이 나가려면 원본이 같아야 한다.
        「규칙 추가」의 자리를 고르면 「이슈가 생긴다」 줄의 저장소 이름이 그 자리 것으로 바뀌고, 하위 폴더면 폴더 칸이 선다.
     6. 입구 열기 — 도구 줄·묶음의 `[data-ru-open=<입구 열쇠>]` 가 숨은 입구 줄(`.ru-entry`)을 판·시트로 연다. 판은 숨은 줄을 안 받으므로 숨김을
        풀고 열며, 판이 닫히면 다시 숨긴다(j·k 에 안 드러나게). 열린 판의 글 칸에 초점.
     7. 보낸 뒤 카드 — 받으면 그 줄의 폼을 모두 카드(「맡겼다 · HH:MM」·만든 이슈·세션 줄·「이슈로」)로 바꾸고, 줄 꼬리에 「맡김」 알약을 단다
        (입구 줄 제외). 떠나며 beacon 으로 나가면 답이 없어 「맡겼다 — 이슈 화면에서 확인한다」 한 줄이다. 거절·되돌리기는 단추를 「맡기기」로
        돌리고 글은 그대로 둔다.
   두 번 실려도 한 벌이다. */
(function(){
  if (window.wdRules) return;
  var LIST = '[data-ru-list]', FIND = 'ru-find', MARK = 'data-ru-opened';
  var F = window.wdFilter, inp = document.querySelector('.ru-bar [data-wd-filter]'), api = null;

  function each(list, f){ Array.prototype.forEach.call(list || [], f); }
  /* 접이 안에 거르기에 맞아 보이는 줄이 있나 — 줄은 `[data-title]`(기본 엔진이 hidden 으로 거른다) */
  function hasHit(d){
    var rows = d.querySelectorAll('[data-title]');
    for (var i = 0; i < rows.length; i++) if (!rows[i].hidden) return true;
    return false;
  }
  /* 2 — 맞는 줄이 든 접이를 열고 표지를 단다. 글이 없으면 표지 단 것만 닫는다 */
  function unfold(q){
    var root = document.querySelector(LIST);
    if (!root) return;
    each(root.querySelectorAll('details'), function(d){
      var hit = !!q && hasHit(d);
      if (hit && !d.open) { d.open = true; d.setAttribute(MARK, ''); }
      else if (!hit && d.hasAttribute(MARK)) { d.open = false; d.removeAttribute(MARK); }
    });
  }
  /* 당겨서 새로고침 주소에 지금 글 — 다른 칸(fresh·repo)은 그대로 */
  function keepPull(q){
    var go = document.querySelector('[data-ptr-go]');
    if (go && F.withQ) go.setAttribute('data-ptr-go', F.withQ(go.getAttribute('data-ptr-go'), q));
  }
  function engine(){
    var base = F.basic(inp), apply = base.apply;
    base.apply = function(q){ var res = apply(q); unfold(q); keepPull(q); return res; };
    return base;
  }

  /* 3 — 폰 「파일 거르기」 */
  var opener = null;
  function openFind(){
    opener = document.activeElement;
    document.body.classList.add(FIND);
    if (inp) inp.focus();
  }
  function closeFind(){
    if (api && api.q()) api.set('');
    document.body.classList.remove(FIND);
  }

  if (F && inp) {
    api = F.mount(inp, engine());
    var root = document.querySelector(LIST), host = root ? root.parentNode : null;
    /* 1 — 뿌리가 갈려 끼워지면(같은 부모의 자식 바뀜) 칸 글로 다시 거른다 */
    if (host && window.MutationObserver) {
      new MutationObserver(function(){ if (api.q()) api.run(); }).observe(host, {childList: true});
    }
  }
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null;
    if (!t) return;
    if (t.closest('[data-pact=filter]')) { e.preventDefault(); openFind(); }
    else if (t.closest('[data-ru-close]')) { e.preventDefault(); closeFind(); }
  });
  /* 빈 칸의 Esc — 칸 자리 듣개(web/filterbox.js 의 지우기)보다 먼저 보려고 문서 잡기 단계에서 본다. 글이 있는 Esc 는 지우기만이다 */
  document.addEventListener('keydown', function(e){
    if (e.key !== 'Escape' || e.isComposing || !inp || e.target !== inp) return;
    /* 겹친 층 Esc(docs/dev-standards.md 1절) — 받으면 막고, 닫은 뒤 포커스는 연 자리로(없으면 목록 첫 항목) */
    if (!inp.value && document.body.classList.contains(FIND) && window._kb0 && _kb0.takeEsc(e)) {
      closeFind();
      var root = document.querySelector(LIST);
      _kb0.giveBack(inp, opener, root ? root.querySelector('summary, a[href]') : null);
    }
  }, true);

  /* ── 판 2 — 맡기기 폼 ───────────────────────────────────────────────────────────────────────────── */
  var FORM = 'form[data-ru-fix]', GO = '보내는 중 — 한 번 더 누르면 바로', GO0 = '맡기기';
  var S = window.esqSwipe, pends = {};     /* 줄 열쇠 → 걸린 유예(원본·복제 폼이 하나를 나눈다) */
  var edits = {};                          /* 줄 열쇠 → 사람이 고친 칸 {text, folder, place} — 조각이 갈려 폼이 새로 그려져도 다시 얹는다 */
  var typing = null, entry = null;         /* 글 칸에 초점이 있던 {key, name} · 판으로 연 입구 {key, row} */

  function esc(v){ return window.CSS && CSS.escape ? CSS.escape(v) : String(v).replace(/["\\]/g, '\\$&'); }
  function shown(el){ return !!el && el.getClientRects().length > 0; }
  function keyOf(f){ return f.getAttribute('data-row-key') || ''; }
  function inCopy(f){ return !!f.closest('.rp-panel, .sheet'); }
  /* 한 줄의 폼 모두 — 줄의 원본, 판의 복제, 시트의 복제 */
  function formsOf(key){ return key ? [].slice.call(document.querySelectorAll(FORM + '[data-row-key="' + esc(key) + '"]')) : []; }
  function origOf(key){
    var all = formsOf(key);
    for (var i = 0; i < all.length; i++) if (!inCopy(all[i])) return all[i];
    return null;
  }
  function say(btn, t){
    var n = btn.lastChild;
    if (n && n.nodeType === 3) n.nodeValue = t; else btn.appendChild(document.createTextNode(t));
  }
  function field(f, sel){ return f.querySelector(sel); }
  /* 보낼 수 없는 꼴인가 — 이슈를 둘 저장소를 모르거나(서버가 이름 칸 없이 그렸다), 고를 자리가 있는데 골라진 것이 없거나,
     글이 비었거나, 하위 폴더 규칙인데 폴더 칸이 비었다 */
  function blocked(f){
    if (field(f, '[data-ru-to]') && !field(f, '[data-ru-toname]')) return true;
    if (field(f, 'input[name=place]') && !field(f, 'input[name=place]:checked')) return true;
    var t = field(f, 'textarea[name=text]');
    if (t && !t.value.trim()) return true;
    var sub = field(f, 'input[name=place]:checked'), dir = field(f, 'input[name=folder]');
    return !!(sub && sub.value === 'sub' && dir && !dir.value.trim());
  }
  /* 2 — 단추 꺼짐·빈 글 귀띔. 유예가 걸린 동안은 단추를 안 건드린다(「보내는 중」 글을 지키고, 한 번 더 눌러 바로 보내게) */
  function refresh(f){
    var btn = field(f, '[data-ru-go]'), t = field(f, 'textarea[name=text]'), em = field(f, '[data-ru-empty]');
    if (btn && !live(keyOf(f))) btn.disabled = blocked(f);
    if (em) em.hidden = !(t && !t.value.trim()) || !field(f, '[data-ru-toname]');
  }
  function live(key){ var p = pends[key]; return !!p && !p.done; }
  /* 유예 동안 글·자리를 못 고친다 — 이미 뜬 값이 나가는데 고친 글이 나갈 듯 보이는 거짓을 막는다(초점은 칸에 남아 Ctrl+Enter 가 된다) */
  function lock(f, on){
    each(f.querySelectorAll('textarea[name=text], input[name=folder]'), function(x){ x.readOnly = on; });
    var w = field(f, 'fieldset.ru-where'); if (w) w.disabled = on;      /* 자리 고르개 — 안쪽 칸이 제 disabled 를 따로 가져 풀면 그대로 돌아온다 */
  }
  function restore(key){
    pends[key] = null;
    each(formsOf(key), function(f){
      var b = field(f, '[data-ru-go]'); if (b) say(b, GO0);
      lock(f, false); refresh(f);
    });
  }

  /* 자리 고르개가 바뀐 말 — 「이슈가 생긴다」 줄의 저장소 이름·폴더 칸 */
  function placeUi(f, r){
    var nm = field(f, '[data-ru-toname]'); if (nm && r.getAttribute('data-to')) nm.textContent = r.getAttribute('data-to');
    var dir = field(f, '[data-ru-folder]'); if (dir) dir.hidden = r.value !== 'sub';
  }
  /* 판·시트 안 복제 폼의 값을 줄 원본에 거울로 옮긴다 */
  function mirror(c){
    var o = origOf(keyOf(c));
    if (!o || o === c) return;
    each(c.querySelectorAll('textarea[name=text], input[name=folder]'), function(x){
      var y = field(o, x.tagName.toLowerCase() + '[name=' + x.name + ']'); if (y && y.value !== x.value) y.value = x.value;
    });
    var r = field(c, 'input[name=place]:checked');
    if (r) { each(o.querySelectorAll('input[name=place]'), function(y){ y.checked = y.value === r.value; }); placeUi(o, r); }
    refresh(o);
  }
  function note(key, name, v){ if (key) (edits[key] = edits[key] || {})[name] = v; }
  document.addEventListener('input', function(e){
    var t = e.target, f = t && t.closest ? t.closest(FORM) : null;
    if (!f || !t.matches('textarea[name=text], input[name=folder]')) return;
    note(keyOf(f), t.name, t.value);
    refresh(f); if (inCopy(f)) mirror(f);
  });
  /* 3 — 「규칙 추가」의 자리 고르기 */
  document.addEventListener('change', function(e){
    var t = e.target, f = t && t.closest ? t.closest(FORM) : null;
    if (!f || !t.matches('input[name=place]') || !t.checked) return;
    note(keyOf(f), 'place', t.value);
    placeUi(f, t);
    refresh(f); if (inCopy(f)) mirror(f);
  });
  /* 되살리기와 「비우기」(web/keep.js)는 사건 없이 값을 바꾼다 — 되살린 줄이 서고 걷히는 것을 보고 단추·자리 말·원본을 맞춘다(이슈 #20683) */
  function kept(f){
    var t = field(f, 'textarea[name=text]'), dir = field(f, 'input[name=folder]'), r = field(f, 'input[name=place]:checked'), key = keyOf(f);
    if (t) note(key, 'text', t.value);
    if (dir) note(key, 'folder', dir.value);
    if (r) { note(key, 'place', r.value); placeUi(f, r); }
    refresh(f); if (inCopy(f)) mirror(f);
  }
  if (window.MutationObserver) new MutationObserver(function(ms){
    ms.forEach(function(m){
      var f = m.target;
      function line(l){ return Array.prototype.some.call(l, function(x){ return x.nodeType === 1 && x.classList.contains('kp-line'); }); }
      if (!f.isConnected) return;      /* 보낸 폼은 카드로 바뀌며 떼어졌다 — 그 글을 적으면 갈려 온 새 폼에 보낸 글이 선다 */
      if (f.matches && f.matches(FORM) && (line(m.addedNodes) || line(m.removedNodes))) kept(f);
    });
  }).observe(document.body, {childList: true, subtree: true});
  /* 글 칸에 초점이 있던 자리 — 조각이 갈리며 칸이 새로 지어지면 초점을 새 칸으로 되돌린다 */
  document.addEventListener('focusin', function(e){
    var t = e.target, f = t && t.closest ? t.closest(FORM) : null;
    typing = f && inCopy(f) && t.matches('textarea[name=text], input[name=folder]') ? {key: keyOf(f), name: t.name} : null;
    /* Esc 로 떠남 — 층을 닫는 키가 아니라 이 칸의 초점 기억만 지운다, 그래서 화면 전체가 아니라 칸에 단다 */
    if (typing && !t._ruEsc) { t._ruEsc = 1; t.addEventListener('keydown', function(ev){ if (ev.key === 'Escape') typing = null; }); }
  });
  /* 칸이 지워질 때도 focusout 이 올 수 있어(브라우저마다) 「떠남」은 다른 칸으로 옮김·밖을 누름·Esc 로만 친다 */
  document.addEventListener('focusout', function(e){ if (e.relatedTarget) typing = null; });
  document.addEventListener('pointerdown', function(e){ if (typing && !(e.target && e.target.closest && e.target.closest('textarea, input'))) typing = null; }, true);

  /* 7 — 보낸 뒤 카드 */
  function el(tag, cls, text){ var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function two(n){ return (n < 10 ? '0' : '') + n; }
  function card(f, obj){
    var d = new Date(), c = el('div', 'ru-sent'), head = el('p');
    c.setAttribute('role', 'status');
    var ic = el('span', 'msr', 'check_circle_outline'); ic.setAttribute('aria-hidden', 'true');
    head.appendChild(ic); head.appendChild(document.createTextNode(obj ? ' 맡겼다 · ' + two(d.getHours()) + ':' + two(d.getMinutes())
                                                  : ' 맡겼다 — 이슈 화면에서 확인한다'));      /* beacon — 답이 없어 한 줄이다 */
    c.appendChild(head);
    if (!obj) return c;
    c.appendChild(el('p', '', (obj.repo_name || obj.repo || '') + ' 이슈 #' + obj.issue + ' 「' + (obj.title || '') + '」를 만들었다'));
    c.appendChild(el('p', '', obj.launched ? '세션이 떴다 — 고쳐서 머지 큐로 보낸다'
                          : obj.waiting ? 'API 자리가 나면 세션을 띄운다'
                          : obj.queued ? '세션은 띄우지 않았다 — 이슈 화면에서 띄운다'
                          : '세션을 띄우지 못했다 — ' + (obj.why || '까닭을 알 수 없다')));
    var B = (f.getAttribute('action') || '').replace(/\/rules\/fix$/, '');
    var a = el('a', 'btn sm ghost'), ai = el('span', 'msr', 'arrow_right_alt'); ai.setAttribute('aria-hidden', 'true');
    a.href = obj.loc ? B + obj.loc : B + '/issues'; a.appendChild(ai); a.appendChild(document.createTextNode('이슈로'));
    var p = el('p'); p.appendChild(a); c.appendChild(p);
    return c;
  }
  /* 돌려주는 함수는 이것을 되돌린다 — 떠나며 낸 글을 서버가 비밀값이라 거절했으면(이슈 #20765) 카드를 걷고 폼과 친 글을 도로 세운다 */
  function sent(key, obj){
    var typed = edits[key], cards = [], mark = null;
    pends[key] = null; delete edits[key];
    var focus = null, fs = formsOf(key);
    var row = document.querySelector('.rp-row[data-key="' + esc(key) + '"]'), isEntry = !!row && row.classList.contains('ru-entry');
    each(fs, function(f){
      /* 입구 줄(규칙 추가·점검 맡기기)은 여러 번 쓴다 — 판·시트의 복제만 카드로 바꾸고 원본은 처음 꼴로 되돌린다 */
      if (isEntry && !inCopy(f)) {
        var t = field(f, 'textarea[name=text]'); if (t && !typed) typed = {text: t.value};
        f.reset(); lock(f, false);
        var b = field(f, '[data-ru-go]'); if (b) say(b, GO0);
        var r = field(f, 'input[name=place]:checked'); if (r) placeUi(f, r);
        refresh(f); return;
      }
      var c = card(f, obj);
      f.replaceWith(c); cards.push([c, f]);
      var a = c.querySelector('a');
      if (a && shown(a) && (!focus || inCopy(a))) focus = a;
    });
    if (row && !isEntry) {
      var tail = row.querySelector('.rp-tail');
      if (tail && !tail.querySelector('.ru-mark')) tail.insertBefore(mark = el('span', 'ru-mark', '맡김'), tail.firstChild);
    }
    if (focus) try { focus.focus(); } catch (x) {}
    return function(){
      cards.forEach(function(x){ if (x[0].isConnected) x[0].replaceWith(x[1]); });
      if (mark) mark.remove();
      if (typed) edits[key] = typed;
      restore(key); reapply(key);
    };
  }

  /* 1 — 보내기: 첫 누름은 유예를 걸고, 유예 중 다시 누르면 바로 보낸다 */
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.matches || !f.matches(FORM)) return;
    e.preventDefault();
    if (!S) return;
    var key = keyOf(f);
    if (live(key)) { S.now(pends[key]); return; }
    if (blocked(f)) return;
    var undo = null;                                 /* 떠나며 낸 뒤 — 거절됐으면 이것으로 폼을 도로 세운다 */
    var p = S.defer(f, {
      json: true, keep: true, now: true, text: '맡긴다 — {s}초 뒤 보낸다', back: '글은 그대로 두었다',
      onSent: function(how, obj){ if (obj && window.wdKeep) window.wdKeep.done(f); undo = sent(key, obj); },        /* beacon 으로 나가면 obj 가 없다 */
      onFail: function(){ if (undo) undo(); else restore(key); },
      onBack: function(refused, again){ if (!again.length && undo) undo(); },      /* 「그대로」면 카드를 둔 채 한 번 더 나간다 */
      onUndo: function(){ restore(key); }
    });
    pends[key] = p;
    each(formsOf(key), function(g){
      var b = field(g, '[data-ru-go]'); if (b) { say(b, GO); b.disabled = false; }
      lock(g, true);
    });
  }, true);

  /* 6 — 입구 열기 */
  function rehide(row){ row.hidden = true; }
  function watchShut(row, opener){
    var done = false, mo = [];
    /* 갈려 나간 줄(조각 교체가 판을 닫았다)은 열쇠를 지우지 않는다 — 교체 뒤 `swapped` 가 같은 입구를 다시 연다 */
    function end(){
      if (done) return; done = true; mo.forEach(function(m){ m.disconnect(); });
      var a = document.activeElement, back = !a || a === document.body || row.contains(a);
      rehide(row); if (entry && entry.row === row && row.isConnected) entry = null;
      /* 숨는 줄에 초점이 남으면 초점이 사라진다 — 연 단추가 보이면 그리로 돌린다 */
      if (back && opener && opener.isConnected && shown(opener)) try { opener.focus({preventScroll: true}); } catch (x) {}
    }
    if (!window.MutationObserver) return;
    var m1 = new MutationObserver(function(){ if (row.getAttribute('aria-expanded') !== 'true') end(); });
    m1.observe(row, {attributes: true, attributeFilter: ['aria-expanded']}); mo.push(m1);
    var sh = document.querySelector('.sheet');
    if (sh && sh.classList.contains('on')) {      /* 폰 — 판이 아니라 시트다 */
      var m2 = new MutationObserver(function(){ if (!sh.classList.contains('on')) end(); });
      m2.observe(sh, {attributes: true, attributeFilter: ['class']}); mo.push(m2);
    }
  }
  function openEntry(key, opener){
    var row = document.querySelector('.rp-row[data-key="' + esc(key) + '"]'), R = window.esqRowPanel;
    if (!row || !R) return;
    var was = row.hidden, x = window.scrollX, y = window.scrollY;
    if (was) row.hidden = false;
    var ok = R.show(row);
    if (!ok) { if (was) rehide(row); return; }
    /* 입구 줄은 목록 끝에 숨어 있어 판이 줄을 화면에 끌어오면 보던 자리를 잃는다 — 연 자리 그대로 둔다 */
    if (was) { window.scrollTo(x, y); watchShut(row, opener); entry = {key: key, row: row, opener: opener}; }
    var ta = null;
    each(formsOf(key), function(f){ var t = field(f, 'textarea[name=text]'); if (t && inCopy(f) && shown(t)) ta = t; });
    if (ta) try { ta.focus(); } catch (x) {}
  }

  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('[data-ru-open]') : null;
    if (!t) return;
    e.preventDefault(); openEntry(t.getAttribute('data-ru-open'), t);
  });

  /* 조각이 갈려 폼이 새로 그려졌다(`/rules/list` 다시 재기, web/frag.js) — 판은 새 원본으로 복제본을 다시 짓고(web/rowpanel.js `resync`) 숨은 입구 줄은
     새 줄이 안 보여 판을 닫는다. 그래서 줄 열쇠마다 ① 사람이 고친 글·폴더·자리를 새 폼에 다시 얹고 ② 열려 있던 입구는 다시 열고 ③ 걸린 유예는
     「보내는 중」·잠금을 새 폼에도 건다(유예는 서버 요청이라 조각과 상관없이 간다) ④ 글 칸에 있던 초점을 되돌린다 */
  function reapply(key){
    var d = edits[key] || {};
    each(formsOf(key), function(f){
      each(f.querySelectorAll('textarea[name=text], input[name=folder]'), function(x){ if (d[x.name] != null && x.value !== d[x.name]) x.value = d[x.name]; });
      if (d.place != null) each(f.querySelectorAll('input[name=place]'), function(r){ r.checked = r.value === d.place; if (r.checked) placeUi(f, r); });
      refresh(f);
      if (live(key)) { var b = field(f, '[data-ru-go]'); if (b) { say(b, GO); b.disabled = false; } lock(f, true); }
    });
  }
  function swapped(){
    var keys = {}, k;
    for (k in edits) keys[k] = 1;
    for (k in pends) if (live(k)) keys[k] = 1;
    if (entry && !entry.row.isConnected) {          /* 판이 열려 있던 입구 — 새 줄을 다시 연다(복제본은 새 원본에서) */
      var key = entry.key, op = entry.opener; entry = null;
      if (!formsOf(key).some(function(f){ return inCopy(f) && shown(f); })) openEntry(key, op);
    }
    for (k in keys) reapply(k);
    var a = document.activeElement;
    if (typing && (!a || a === document.body || !a.closest || !a.closest(FORM))) {
      each(formsOf(typing.key), function(f){
        var t = inCopy(f) && field(f, '[name=' + typing.name + ']');
        if (t && shown(t)) try { t.focus(); t.setSelectionRange(t.value.length, t.value.length); } catch (x) {}
      });
    }
  }
  var rootNow = document.querySelector(LIST), hostNow = rootNow ? rootNow.parentNode : null;
  if (hostNow && window.MutationObserver) {
    new MutationObserver(function(){ if (!rootNow.isConnected) { rootNow = document.querySelector(LIST); swapped(); } }).observe(hostNow, {childList: true});
  }

  window.wdRules = {open: openFind, close: closeFind};
})();
