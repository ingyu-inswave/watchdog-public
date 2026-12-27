/* 끊긴 PC 의 「기다린다」와 「옮긴다」(이슈 #20676 판 7, `pclost_view`) — 누른 상자만 갈아 끼운다. 거절의 까닭도 그 상자 안에 선다. 스크립트가 없으면 폼이 그대로
   나가 같은 상자를 쪽으로 받는다. 목록이 30초마다 새로 서도 펴 둔 물음과 거절의 글과 초점은 남는다. 그사이 그 PC 가 답했으면(폼의 `met` 이 바뀐다) 물음은 접힌다.
   알림의 단추는 주소에 `pick=wait|move` 를 싣고 온다: 그쪽을 가리키기만 하고, 정하는 것은 한 번 더 누른 것이다. */
(function(){
  if (window._pcMove) return;
  window._pcMove = 1;
  var open = {}, errs = {}, at = null, HOLD = 'details.pcm-ask,details.pcm-tk';
  function name(box){ return box.getAttribute('data-pcm-box'); }
  function key(box, d){
    var m = box.querySelector('input[name=met]');
    return name(box) + '|' + (m ? m.value : '') + (d && d.matches('.pcm-tk') ? '|tk' : '');
  }
  function boxOf(d){ return d.matches('.pcm-tk') ? d.querySelector('[data-pcm-box]') : d.closest('[data-pcm-box]'); }
  function say(box, text){
    var e = box.querySelector('[data-pcm-err]'), p = document.createElement('p');
    p.className = 'pcm-err'; p.setAttribute('role', 'alert'); p.textContent = text;
    if (e) e.replaceChildren(p);
  }
  function spot(el){
    var box = el && el.closest && el.closest('[data-pcm-box]');
    if (!box) return null;
    return {box: name(box), el: el, sel: el.matches('summary') ? 'summary' : el.name === 'choice' ? '[name=choice][value="' + el.value + '"]' : ''};
  }
  function again(){
    document.querySelectorAll(HOLD).forEach(function(d){ var b = !d.open && boxOf(d); if (b && open[key(b, d)]) d.open = true; });
    document.querySelectorAll('[data-pcm-box]').forEach(function(b){
      var e = errs[name(b)];
      if (e && Date.now() - e.at < 60000 && !b.querySelector('.pcm-err')) say(b, e.text);
    });
    if (at && at.sel && !at.el.isConnected && (!document.activeElement || document.activeElement === document.body)) {
      var b = document.querySelector('[data-pcm-box="' + CSS.escape(at.box) + '"]'), to = b && b.querySelector(at.sel);
      if (to && to.offsetParent) to.focus({preventScroll: true});
      else at = null;
    }
    pick();
  }
  var want = new URLSearchParams(location.search), side = want.get('pick');
  function pick(){
    if (side !== 'wait' && side !== 'move') return;
    var box = document.querySelector('[data-pcm-box="' + CSS.escape((want.get('pc') || '') + '/0') + '"]');
    if (!box || box.querySelector('.pcm-pick')) return;
    var f = box.querySelector('form[data-pcm]'), b = f && f.querySelector(side === 'move' ? '.pcm-ask>summary, [value=move]' : '[value=wait]');
    if (!b) return;
    var p = document.createElement('p'), ask = b.matches('summary'), word = side === 'move' ? '옮긴다' : '기다린다';
    b.classList.add('pcm-pick');
    if (ask) b.parentNode.open = true;
    p.className = 'pcm-s'; p.setAttribute('role', 'status');
    p.textContent = ask ? '알림에서 「옮긴다」를 골랐다. 꺼진 것을 봤으면 아래의 「꺼졌다, 옮긴다」를 누른다' :
      b.getAttribute('aria-pressed') === 'true' ? '이미 「' + word + '」로 정해져 있다' : '알림에서 「' + word + '」를 골랐다. 한 번 더 누르면 정해진다';
    f.before(p);
    if (!pick.done) { pick.done = 1; b.focus({preventScroll: true}); }
  }
  function unpick(){
    if (!side) return;
    side = '';
    var u = new URL(location.href);
    u.searchParams.delete('pick');
    history.replaceState(history.state, '', u);
  }
  document.addEventListener('focusin', function(e){ at = spot(e.target); });
  document.addEventListener('toggle', function(e){
    var d = e.target;
    if (d && d.matches && d.matches(HOLD) && d.isConnected) { var b = boxOf(d); if (b) open[key(b, d)] = d.open; }
  }, true);
  document.addEventListener('submit', function(e){
    var f = e.target, box = f.closest && f.closest('form[data-pcm]') ? f.closest('[data-pcm-box]') : null, b = e.submitter;
    if (!box || !b) return;
    e.preventDefault();
    if (box.getAttribute('aria-busy') === 'true') return;
    var d = new URLSearchParams(new FormData(f)), v = b.value, k = name(box);
    d.set('choice', v);
    box.setAttribute('aria-busy', 'true');
    fetch(f.action, {method: 'POST', body: d, headers: {'X-Pcm': '1'}, credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(r.status === 403 ? '토큰이 맞지 않는다. 화면을 다시 연다' : '못 골랐다(' + r.status + '). 다시 누른다');
      return r.text();
    }).then(function(t){
      var x = document.createElement('template');
      x.innerHTML = t;
      var n = x.content.querySelector('[data-pcm-box]');
      if (!n) throw new Error('답을 못 읽었다. 화면을 다시 연다');
      var bad = n.querySelector('.pcm-err');
      errs[k] = bad ? {text: bad.textContent, at: Date.now()} : null;
      if (!bad) { delete open[key(box)]; unpick(); }
      if (!box.isConnected) box = document.querySelector('[data-pcm-box="' + CSS.escape(k) + '"]') || box;
      box.replaceWith(n);
      again();
      var to = n.querySelector('[aria-pressed=true]') || n.querySelector('summary, button, a');
      if (to) to.focus({preventScroll: true});
      if (!bad && window._wfRefreshSoft && !n.closest('[data-pane=list]')) window._wfRefreshSoft();
    }).catch(function(x){
      box.removeAttribute('aria-busy');
      say(box, x instanceof TypeError ? '관제소에 닿지 않아 못 골랐다. 다시 누른다' : x.message);
    });
  });
  new MutationObserver(again).observe(document.documentElement, {childList: true, subtree: true});
  again();
})();
