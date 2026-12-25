/* 설정 화면 「내 링크」(`#sec-links`)·「켤 때 빠진 것」(`#sec-skipped`) 카드(이슈 #20434 판 1) — `settings_page.render_page` 가 그 화면에만 싣는다.
   - 보내기: 카드 속 폼과 `data-post` 단추를 fetch 로 보내고 답(`{card, ext, focus}`)의 카드로 제 id 자리를 갈아 끼운다. **화면을 새로 열지
     않는다** — 저장 폼에 저장 안 한 값이 있을 수 있다. 주소(`action`·`data-post`·`data-look`)는 카드가 들고 있고 접두가 이미 붙어 있다.
   - 메뉴의 「바로가기」 절(`data-ext`)도 함께 간다. 한 창 여러 칸 셸에서는 드로어가 위층 문서에 있어 `window.top` 것도 간다(같은 출처일 때만).
     폰 시트는 열 때마다 드로어를 읽는다(`web/sheet.js` `extHtml`).
   - 적다 만 글: 갈아 끼우는 카드의 다른 폼에 적던 글을 새 카드로 옮긴다. 견줄 값은 저장된 값(`base`)이다 — 거절돼 돌아온 폼의
     `defaultValue` 는 사람이 적은 글이라 쓸 수 없다. 저장된 값과 다른 폼에는 `data-fresh-hold` 를 달아 화면이 스스로 다시 받지 않게 한다.
   - 포커스: 답이 일러 준 자리로 간다. 답을 기다리는 사이 사람이 다른 칸으로 갔으면 뺏지 않는다.
   - 상태(`look`): 실린 뒤와 카드를 간 뒤에 물어 `.lk-slot` 을 채운다. 답 없는 서버가 있으면 몇 초 걸린다 — 그동안 화면은 다 쓸 수 있다.
   - 기기에 남은 글(`data-draft="link:<행>"`, web/keep.js): 되살아난 폼은 행을 펴고 「여는 길」을 다시 묻는다. 받아지면 `done`, 「그만」이면 지운다.
   - `Esc`: 펼친 행을 닫고 포커스를 그 행으로 돌린다(적던 글은 남는다). 글 칸 안의 첫 `Esc` 는 셸 몫이다(칸에서 나온다). 「그만」은 적던 글을 버린다. */
(function () {
  if (window._mylinks) return; window._mylinks = 1;
  var root = document.querySelector('.set');
  if (!root) return;
  var LOOK_MS = 150, TYPE_MS = 250, WAIT_MS = 60000;   // 잇단 옮기기를 한 번으로 · 주소를 치는 동안 · 답을 기다리는 끝(DB 잠금 15초보다 길다)
  var LOST = '관제소의 답을 받지 못했다. 잠시 뒤 다시 누른다.';
  var base = {}, ways = {}, sending = {}, tail = Promise.resolve(), lookNo = 0, lookT = 0, typeT = {};

  function keep(fn) { if (window.wdKeep) fn(window.wdKeep); }           // 셸 번들은 이 파일보다 늦게 실린다
  function each(list, f) { Array.prototype.forEach.call(list, f); }
  function links() { return document.getElementById('sec-links'); }
  function slotOf(f) { return f.getAttribute('data-form'); }
  function formOf(card, slot) {
    var hit = null;
    if (card) each(card.querySelectorAll('.lk-form'), function (f) { if (slotOf(f) === slot) hit = f; });
    return hit;
  }
  function vals(f) {
    var v = f.querySelector('input[name=via]:checked');
    return {name: f.elements.name.value, url: f.elements.url.value, via: v ? v.value : '1'};
  }
  function same(a, b) { return !!a && !!b && a.name === b.name && a.url === b.url && a.via === b.via; }
  /* 고른 쪽을 `defaultChecked` 로도 적는다 — 안 적으면 `fresh.js` 가 사람이 고친 값으로 센다 */
  function setVia(f, via, saved) {
    each(f.querySelectorAll('input[name=via]'), function (r) {
      if (saved) r.defaultChecked = r.value === via;
      r.checked = r.value === via;
    });
  }
  function put(f, v, saved) {
    ['name', 'url'].forEach(function (n) { if (saved) f.elements[n].defaultValue = v[n]; f.elements[n].value = v[n]; });
    setVia(f, v.via, saved);
  }
  function getWay(f) { return {hidden: f.querySelector('.lk-wayf').hidden, plain: f.querySelector('.lk-plain').textContent}; }
  function putWay(f, w) { f.querySelector('.lk-wayf').hidden = w.hidden; f.querySelector('.lk-plain').textContent = w.plain; }
  function judged(f, got) {
    var p = f.querySelector('.lk-plain');
    putWay(f, {hidden: !got.here, plain: p.getAttribute(got.loop ? 'data-loop' : 'data-lan')});
  }
  function hold(f) { f.toggleAttribute('data-fresh-hold', !same(vals(f), base[slotOf(f)]) || !!f.querySelector('.lk-err')); }
  function lock(b, on) { if (on) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); }
  /* 보내는 동안 — 잠근 단추가 포커스를 쥐고 있게 `disabled` 대신 `aria-disabled` 로 잠근다 */
  function busy(f, on) {
    lock(f.querySelector('[type=submit]'), on);
    f.querySelector('.lk-go').hidden = on;
    f.querySelector('.lk-busy').hidden = !on;
  }
  /* 저장된 값 익히기 — 서버가 적던 글을 실어 보낸 폼(`data-fresh-hold`)에서는 익히지 않는다 */
  function learn(card) {
    base['new'] = {name: '', url: '', via: '1'};
    each(card.querySelectorAll('.lk-form'), function (f) {
      if (f.hasAttribute('data-fresh-hold') || slotOf(f) === 'new') return;
      base[slotOf(f)] = vals(f); ways[slotOf(f)] = getWay(f);
    });
  }

  /* ── 보내기 ── */
  function answer(status, text) {
    var o = null;
    try { o = JSON.parse(text); } catch (e) { o = null; }
    if (o && typeof o.card === 'string') { o.ok = status === 200; return o; }
    if (o && o.rows || o && typeof o.here === 'boolean') return o;
    if (o && typeof o.error === 'string' && o.error) return {error: o.error};
    return {error: '관제소가 이 화면이 읽지 못하는 답을 보냈다(HTTP ' + status + '). 잠시 뒤 다시 누른다.'};
  }
  function post(url, fields) {
    var stop = window.AbortController ? new AbortController() : null;
    var t = setTimeout(function () { if (stop) stop.abort(); }, WAIT_MS);
    return fetch(url, {method: 'POST', body: new URLSearchParams(fields), credentials: 'same-origin', signal: stop ? stop.signal : undefined})
      .then(function (r) { return r.text().then(function (s) { return answer(r.status, s); }); })
      .catch(function () { return {error: LOST}; })
      .then(function (out) { clearTimeout(t); return out; });
  }
  /* 동작은 누른 차례대로 하나씩 — 앞 답이 카드를 간 뒤에 다음 답이 온다. `at` 은 {id 카드, slot 보낸 폼, sent 보낸 값, from 누를 때의 포커스} */
  function run(url, fields, at, after) {
    at.from = document.activeElement;
    tail = tail.then(function () { return post(url, fields); }).then(function (out) {
      after();
      if (out.error) say(at, out.error); else take(out, at);
      look(LOOK_MS);
    }).catch(function (e) { if (window.console) console.error(e); });
  }

  /* ── 갈아 끼우기 ── */
  function carry(old, now, was, at) {
    var open = null;
    each(old.querySelectorAll('.lk-form'), function (f) {
      var slot = slotOf(f), to = formOf(now, slot), v = vals(f), mine = at.slot === slot;
      if (!to) return;
      if (sending[slot]) busy(to, true);
      if (same(v, was[slot]) || (mine && same(v, at.sent))) return;       // 손대지 않았거나 방금 보낸 글이다
      if (!mine && to.hasAttribute('data-fresh-hold')) return;            // 서버가 이 폼을 채워 보냈다
      put(to, v); putWay(to, getWay(f)); hold(to);
      var d = f.closest('details');
      if (d && d.open) open = to.closest('details');
    });
    if (open && !now.querySelector('details[open]')) open.open = true;
  }
  /* 「되돌리기」가 든 줄은 화면을 떠날 때까지 남는다(결정 12) — 그사이 다른 동작의 답에는 그 줄이 없으니 새 카드로 옮긴다. 새로 지웠으면 새 줄이,
     되돌리기가 됐으면 남길 것이 없다 */
  function keepUndo(old, now, done) {
    var b = old.querySelector('.lk-note [data-a="undo"]');
    if (!b || done || now.querySelector('[data-a="undo"]')) return;
    (now.querySelector('.lk-note') || now.querySelector('.lk-lead')).insertAdjacentElement('afterend', b.closest('.lk-note'));
  }
  function docs() {
    var out = [document];
    try { if (window.top !== window && window.top.document) out.push(window.top.document); } catch (e) { /* 다른 출처의 틀 */ }
    return out;
  }
  function swapExt(doc, html) {
    var dr = doc.querySelector('aside.drawer');
    if (!dr) return;                                                      // 칸 문서에는 드로어가 없다
    var old = dr.querySelectorAll('[data-ext]'), t = doc.createElement('template');
    t.innerHTML = html;
    dr.insertBefore(t.content, old[0] || dr.querySelector('a[data-edit]') || dr.querySelector('.drfeet'));
    each(old, function (n) { n.remove(); });
  }
  function writing(el) { return !!(el && el.matches && el.matches('input:not([type=radio]):not([type=checkbox]),textarea,select,[contenteditable]')); }
  function go(el) { el.focus({preventScroll: true}); el.scrollIntoView({block: 'nearest'}); }
  function goTo(sel) {
    var el = null;
    try { el = sel && document.querySelector(sel); } catch (e) { el = null; }
    el = el || document.querySelector('#sec-links summary, #sec-links input[name="name"], #sec-links a');
    if (el) go(el);
  }
  function take(out, at) {
    var a = document.activeElement, moved = a && a !== document.body && a !== at.from, inside = moved && a.closest('.card.lkc');
    var back = inside && writing(a) && a.form ? {slot: slotOf(a.form), name: a.name, s: a.selectionStart, e: a.selectionEnd} : null;
    if (out.card) {
      var t = document.createElement('template');
      t.innerHTML = out.card;
      var now = t.content.firstElementChild, old = document.getElementById(now.id), was = {};
      if (now.id === 'sec-links') {
        Object.keys(base).forEach(function (k) { was[k] = base[k]; });
        learn(now);
        if (old) { carry(old, now, was, at); keepUndo(old, now, at.undo && out.ok); }
        lookNo++;                                                         // 가는 중이던 상태 답은 옛 카드 것이다
      }
      if (old && out.ok && at.slot) keep(function (K) { K.done(formOf(old, at.slot)); });      // 받아졌다
      if (old) old.replaceWith(now);
      if (now.id === 'sec-links') revive();
    } else {
      var gone = document.getElementById(at.id), chip = document.querySelector('[data-set-toc] a[href="#' + at.id + '"]');
      if (gone) gone.remove();
      if (chip) chip.remove();
    }
    if (typeof out.ext === 'string') docs().forEach(function (d) { swapExt(d, out.ext); });
    if (back) {
      var f = formOf(links(), back.slot), el = f && f.elements[back.name];
      if (el) { el.focus({preventScroll: true}); try { el.setSelectionRange(back.s, back.e); } catch (e) { /* 글 칸이 아니다 */ } return; }
    }
    if (!moved || inside) goTo(out.focus);
  }
  /* 카드를 못 받았다 — 지금 카드를 그대로 두고 한 줄만 세운다. 되돌리기가 든 줄은 지우지 않는다 */
  function say(at, text) {
    var card = document.getElementById(at.id) || links();
    if (!card) return;
    var a = document.activeElement, old = card.querySelector('[data-lk-lost]'), n = document.createElement('div');
    if (old) old.remove();
    n.className = 'lk-note bad';
    n.setAttribute('data-lk-lost', ''); n.setAttribute('role', 'status'); n.tabIndex = -1;
    n.innerHTML = '<span class="msr" aria-hidden="true">report_problem</span><span></span>';
    n.lastChild.textContent = text;
    card.querySelector('.lk-lead').insertAdjacentElement('afterend', n);
    if (!a || a === document.body || a === at.from) go(n);
  }

  root.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f.matches || !f.matches('.lkc .lk-form')) return;
    e.preventDefault();
    var slot = slotOf(f);
    if (sending[slot]) return;
    sending[slot] = 1; busy(f, true);
    run(f.getAttribute('action'), new FormData(f), {id: 'sec-links', slot: slot, sent: vals(f)}, function () {
      delete sending[slot];
      var now = formOf(links(), slot);
      if (now) busy(now, false);
    });
  });
  root.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('.lkc [data-a]');
    if (!b) return;
    var k = b.getAttribute('data-a'), to = b.getAttribute('data-post'), card = b.closest('.card.lkc');
    if (k === 'close') { cancel(b.closest('.lk-form')); return; }
    if (k === 'fix') { fix(b); return; }
    if (!to) return;
    e.preventDefault();                                                   // 「다시 읽기」는 `<a>` 다
    if (b.getAttribute('aria-disabled') === 'true') return;
    lock(b, true);
    var v = JSON.parse(b.getAttribute('data-f'));
    v.token = card.getAttribute('data-token');
    run(to, v, {id: card.id, undo: k === 'undo'}, function () { lock(b, false); });
  });

  /* ── 폼 ── */
  function cleanErr(el) { if (el) { el.removeAttribute('aria-invalid'); el.removeAttribute('aria-describedby'); } }
  function fix(b) {
    var f = b.closest('.lk-form'), u = f.elements.url;
    u.value = b.getAttribute('data-u');
    b.closest('.lk-err').remove(); cleanErr(u);
    u.dispatchEvent(new Event('input', {bubbles: true})); u.focus();      // 손으로 친 것과 같은 길 — 기기에도 적힌다
  }
  function cancel(f) {
    var slot = slotOf(f), d = f.closest('details');
    clearTimeout(typeT[slot]);
    each(f.querySelectorAll('.lk-err'), function (n) { n.remove(); });
    cleanErr(f.elements.name); cleanErr(f.elements.url);
    if (base[slot]) put(f, base[slot], true);
    keep(function (K) { K.del(f.getAttribute('data-draft')); });
    putWay(f, ways[slot] || {hidden: true, plain: f.querySelector('.lk-plain').textContent});
    hold(f);
    shut(d);
  }
  function shut(d) { if (!d) return; d.open = false; d.querySelector('summary').focus(); }
  /* 주소를 치면 「여는 길」을 보일지 묻는다 — 이름을 푸는 일이라 서버만 안다. 답이 늦게 와도 그때의 주소와 다르면 버린다 */
  function typed(f) {
    var slot = slotOf(f), u = f.elements.url.value.trim();
    hold(f);
    clearTimeout(typeT[slot]);
    if (!/^https?:\/\/[^\s\/?#]/i.test(u)) { f.querySelector('.lk-wayf').hidden = true; return; }
    typeT[slot] = setTimeout(function () {
      var card = links();
      post(card.getAttribute('data-look'), {token: card.getAttribute('data-token'), url: u}).then(function (got) {
        var now = formOf(links(), slot);
        if (!got.error && now && now.elements.url.value.trim() === u) judged(now, got);
      });
    }, TYPE_MS);
  }
  root.addEventListener('input', function (e) {
    var f = e.target.closest && e.target.closest('.lkc .lk-form');
    if (!f) return;
    if (e.target.name === 'url') typed(f); else hold(f);
  });

  /* 되살아난 폼 — 접힌 행에 글이 숨지 않게 펴고, 사건 없이 바뀐 칸에 붙들기와 「여는 길」을 맞춘다 */
  function revive() {
    var card = links();
    if (!card) return;
    keep(function (K) { K.restore(card); });
    each(card.querySelectorAll('.lk-form'), function (f) {
      if (!f.querySelector('.kp-line')) return;
      typed(f);
      var d = f.closest('details');
      if (d && !card.querySelector('details[open]')) d.open = true;
    });
  }
  root.addEventListener('click', function (e) {                           // 「비우기」 — 단추가 사건을 멈춰서 먼저 듣는다
    var x = e.target.closest && e.target.closest('.lkc .kp-x'), f = x && x.closest('.lk-form');
    if (f) setTimeout(function () { typed(f); }, 0);
  }, true);

  /* ── 실린 뒤 채우기 ── */
  function setSlot(li, name, html) {
    var el = li.querySelector('.lk-slot[data-slot="' + name + '"]'), t = document.createElement('span');
    if (!el) return;
    t.innerHTML = html;
    if (t.innerHTML === el.innerHTML) return;
    var a = document.activeElement, k = el.contains(a) ? a.getAttribute('data-a') : null, had = el.contains(a);
    el.innerHTML = html;
    if (had) (k && el.querySelector('[data-a="' + k + '"]') || li.querySelector('summary')).focus({preventScroll: true});
  }
  function fill(rows) {
    var card = links();
    each(card ? card.querySelectorAll('li[data-id]') : [], function (li) {
      var got = rows[li.getAttribute('data-id')], f = li.querySelector('.lk-form');
      if (!got) return;
      setSlot(li, 'way', got.way); setSlot(li, 'st', got.st); setSlot(li, 'why', got.why);
      if (!f || got.unread) return;                                       // 못 잰 행 — 이 PC 인지 모르니 폼은 그린 대로 둔다
      var slot = slotOf(f), b = base[slot], clean = same(vals(f), b) && !f.querySelector('.lk-err');
      var lan = f.querySelector('.lk-plain').getAttribute(got.loop ? 'data-loop' : 'data-lan');
      ways[slot] = {hidden: !got.here, plain: lan};
      if (clean) judged(f, got);
      if (clean && !got.here && b.via !== '1') { b.via = '1'; setVia(f, '1', true); }   // 안쪽 주소로 고치면 처음 값은 「폰에서도 열기」다
    });
  }
  function look(ms) {
    clearTimeout(lookT);
    lookT = setTimeout(function () {
      var card = links(), no = ++lookNo;
      if (!card || !card.querySelector('.lk-slot')) return;
      post(card.getAttribute('data-look'), {token: card.getAttribute('data-token')}).then(function (got) {
        if (got.rows && no === lookNo) fill(got.rows);
      });
    }, ms);
  }

  window.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
    var K0 = window._kb0, cls = document.body.classList, at = document.activeElement;
    var d = links() && links().querySelector('details.lk-d[open]');
    if (!d || !K0 || K0.isEdit(e.target) || cls.contains('hk-g') || cls.contains('hinting')) return;
    if (at && at !== document.body && !d.contains(at)) return;            // 다른 층의 Esc 다
    if (K0.takeEsc(e)) shut(d);
  });

  if (links()) {
    learn(links()); look(0);
    if (window.wdKeep || document.readyState !== 'loading') revive(); else document.addEventListener('DOMContentLoaded', revive);
  }
})();
