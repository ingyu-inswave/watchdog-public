/* 모델과 effort 짝 맞추기(이슈 #20644) — `window.wdModelPick`. 표는 `driver.pick_data` 가 짓고 `ui.modelpick_tags` 가 `#wd-models` 에 싣는다.
   앞부분(`fit`)은 DOM 을 모르는 순수 판단이다. 서버의 `driver.fit`·`step_down` 과 같은 답을 내야 한다(그물 tests/test_modelpick_js.py).
   뒷부분(`bind`)은 `data-mp-model`·`data-mp-effort` 를 단 select 짝에 그 판단을 입힌다. `#wd-models` 를 실은 화면이면 스스로 돈다. */
(function () {
  'use strict';
  function rowOf(data, model) { return (data.rows || []).filter(function (r) { return r[0] === model; })[0] || null; }
  function ro(s) { return s + (/(medium|sonnet)$/i.test(s) ? ' 으로' : ' 로'); }
  function eul(s) { return s + (/^(medium|minimal|none)$/.test(s) ? ' 을' : ' 를'); }

  /* 고른 짝이 실제로 도는 값 → {model, effort, off: [못 고르는 단계], note: 안내 글}. 고른 값을 바꾸지는 않는다.
     `use` 가 `session` 이면 새 세션을 띄울 구동기(`data.pick`)가 안 받는 모델을 `data.instead` 로 바꿔 잰다 — 다른 구동기의 줄(둘 다 켰으면 제 구동기로 떠 안 바꾼다), 켜지 않은
     구동기의 것(`data.off`), 그리고 기본이 claude 가 아닐 때의 목록 밖 이름이다. claude 는 아무 구동기의 것도 아닌 이름을 그대로 띄운다.
     구동기를 못 골랐으면(빈 글) 안 바꾼다. 표에 없는 모델은 모든 단계를 받는다 */
  function fit(data, use, model, effort) {
    var out = { model: model, effort: effort, off: [], note: '' }, notes = [], levels = data.levels || [], row, takes, low, all;
    var chosen = !!effort && effort !== '-' && effort !== 'inherit';      /* 「앞 회차·역할 정의대로」는 고른 단계가 아니다 */
    if (!model || model === '-' || model === 'inherit') return out;
    row = rowOf(data, model);
    var alien = row ? !data.both && row[2] !== data.pick : data.pick !== 'claude' || (data.off || []).indexOf(model) >= 0;
    if (use === 'session' && data.pick && data.instead && data.instead !== model && alien) {
      out.model = data.instead;
      row = rowOf(data, data.instead);
      notes.push('기본 구동기 ' + ((data.labels || {})[data.pick] || data.pick) + ' 가 이 모델을 안 받아 ' + ro(data.instead) + ' 뜬다');
    }
    takes = row ? row[3] : null;
    if (takes) {
      /* effort 칸은 켠 구동기의 단계를 이은 것이다 — Claude 에 없는 단계(다른 구동기의 모델이 받는 것)도 못 고르면 흐린다 */
      all = levels.slice();
      (data.rows || []).forEach(function (r) { (r[3] || []).forEach(function (v) { if (all.indexOf(v) < 0) all.push(v); }); });
      out.off = all.filter(function (v) { return takes.indexOf(v) < 0; });
      if (!takes.length) {
        if (chosen) out.effort = '';
        notes.push('이 모델은 effort 를 안 받아 모델 기본으로 돈다');
      } else if (chosen && takes.indexOf(effort) < 0) {
        low = levels.slice(0, Math.max(0, levels.indexOf(effort))).filter(function (v) { return takes.indexOf(v) >= 0; }).pop() || '';
        out.effort = low;
        notes.push('이 모델은 ' + eul(effort) + ' 안 받아 ' + (low ? ro(low) : '모델 기본으로') + ' 돈다');
      }
    }
    out.note = notes.join('. ');
    return out;
  }

  var SEL = 'select[data-mp-model],select[data-mp-effort],[data-mp-value]';   /* 끝은 잠긴 모델 칸 — select 대신 값을 싣는다 */

  /* effort 칸 바로 뒤의 안내 줄 — 있으면 다시 쓴다(시트가 떠 간 복제본에는 이미 있다). 글이 그대로면 안 건드린다(감시자가 다시 안 돈다) */
  function say(sel, note) {
    var p = sel.nextElementSibling, lab = sel.parentNode, t;
    if (!p || p.className !== 'mp-note') {
      /* 이름표가 select 를 감싼 자리면 안내 글이 칸 이름에 섞인다 — 이름을 먼저 굳힌다 */
      t = lab.tagName === 'LABEL' && lab.firstChild && lab.firstChild.nodeType === 3 ? lab.firstChild.textContent.trim() : '';
      if (t && !sel.getAttribute('aria-label')) sel.setAttribute('aria-label', t);
      p = sel.ownerDocument.createElement('p');
      p.className = 'mp-note';
      p.setAttribute('role', 'status');
      lab.insertBefore(p, sel.nextSibling);
    }
    if (p.textContent !== note) p.textContent = note;
    p.hidden = !note;
  }

  /* 못 고르는 단계만 끈다. 고른 보기는 끄지 않는다 — 끈 보기는 폼이 안 싣고, 서버는 빠진 칸을 「지정 안 함」으로 읽어 값을 지운다.
     여기서 끈 것만 `data-mp-off` 로 표시해 되켠다 */
  function dim(sel, off) {
    Array.prototype.forEach.call(sel.options, function (o) {
      if (off.indexOf(o.value) >= 0 && !o.selected) {
        if (!o.disabled) { o.disabled = true; o.setAttribute('data-mp-off', ''); }
      } else if (o.hasAttribute('data-mp-off')) {
        o.disabled = false;
        o.removeAttribute('data-mp-off');
      }
    });
  }

  /* `root` 아래 짝을 지금 값에 맞춘다. 짝은 같은 폼 안의 같은 열쇠다(배치 화면은 잡마다 폼이 따로라 열쇠가 겹친다).
     여러 번 불러도 결과가 같다. 짝이 없는 칸은 두되, 짝이 있던 때의 흐림과 안내는 걷는다 */
  function bind(root, data) {
    var all = Array.prototype.slice.call(root.querySelectorAll(SEL));
    all.forEach(function (e) {
      var key = e.getAttribute('data-mp-effort'), scope, m, r, p;
      if (key === null) return;
      scope = e.closest('form') || root;
      m = Array.prototype.filter.call(scope.querySelectorAll(SEL), function (x) { return x.getAttribute('data-mp-model') === key; })[0];
      if (!m) {
        dim(e, []);
        p = e.nextElementSibling;
        if (p && p.className === 'mp-note') say(e, '');
        return;
      }
      r = fit(data, e.getAttribute('data-mp-use'), m.hasAttribute('data-mp-value') ? m.getAttribute('data-mp-value') : m.value, e.value);
      dim(e, r.off);
      say(e, r.note);
    });
  }

  window.wdModelPick = { fit: fit, bind: bind };

  var blob = typeof document !== 'undefined' && document.getElementById('wd-models');
  if (!blob || window.wdModelPickOn) return;
  window.wdModelPickOn = true;
  var table = JSON.parse(blob.textContent);
  function again() { bind(document, table); }
  again();
  document.addEventListener('DOMContentLoaded', again);
  document.addEventListener('change', function (ev) {
    var t = ev.target;
    if (t && t.getAttribute && (t.getAttribute('data-mp-model') !== null || t.getAttribute('data-mp-effort') !== null)) again();
  }, true);
  /* 「되돌리기」(form.reset)와 뒤로 가기는 값만 바꾼다 — reset 은 값이 돌아가기 전에 온다 */
  document.addEventListener('reset', function () { setTimeout(again, 0); }, true);
  window.addEventListener('pageshow', again);
  /* 칸이 갈리는 길이 여럿이다(화면 갱신, 설정 줄 바꿔 끼우기, 저장소 고른 뒤 다시 그리기, 폰 시트의 복제) — 길마다 걸지 않고 새 원소가
     설 때 다시 맞춘다 */
  new MutationObserver(function (list) {
    var fresh = list.some(function (x) { return Array.prototype.some.call(x.addedNodes, function (n) { return n.nodeType === 1; }); });
    if (fresh) again();
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
