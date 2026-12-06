/* 세션 목록(이슈 #1024 spec 4.4·4.5·6.3) — 행 펼침(한 번에 하나)·단계 열기·스크롤 보정·주소 상태·
   30초 목록 재조회. 목록과 조각은 서버가 그린다(`/sessions/list`·`/sessions/steps?s=`) — 여기서는
   갈아 끼우고 여닫기만 한다. meta refresh 는 쓰지 않는다(펼친 행과 쓰던 답이 날아간다).
   움직임(일하는 중 점·빗금)은 CSS 만이고, 움직임 줄이기는 CSS 가 끈다. */
(function(){
  if (window._sl) return;
  window._sl = 1;
  var root = document.getElementById('sl');
  if (!root) return;
  var more = /[?&]more=1\b/.test(root.dataset.list || '');

  function slItem(el){ return el && el.closest ? el.closest('.sl-item') : null; }

  function slOpenItem(){ return root.querySelector('.sl-item.open'); }

  function slUrl(){
    var it = slOpenItem(), qs = ['view=rounds'];   // 보기를 박아 둔다 — 맨 /sessions 도 이제 세션별이지만(#2417), 옛 주소를 쓰는 북마크·링크와 같은 꼴로 남긴다
    if (more) qs.push('more=1');
    if (it) {
      qs.push('s=' + encodeURIComponent(it.dataset.key));
      var st = it.querySelector('.sl-st.open');
      if (st && st.dataset.i) qs.push('step=' + encodeURIComponent(st.dataset.i));
    }
    try { history.replaceState(null, '', '/sessions' + '?' + qs.join('&')); } catch (e) {}
  }

  function slFail(ex){
    ex.innerHTML = '<div class="alert"><b>카드를 불러오지 못했다</b> <a href="">새로고침</a></div>';
  }

  function slLoad(it){
    var ex = it.querySelector('.sl-ex');
    if (!ex || ex.dataset.loaded || ex.children.length) return;
    ex.dataset.loaded = '1';
    ex.innerHTML = '<p class="sl-dim">불러오는 중…</p>';
    fetch('/sessions/steps?s=' + encodeURIComponent(it.dataset.key), {credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(t){ ex.innerHTML = t; })
      .catch(function(){ delete ex.dataset.loaded; slFail(ex); });
  }

  function slSet(it, on){
    it.classList.toggle('open', on);
    var row = it.querySelector('.sl-row'), ex = it.querySelector('.sl-ex');
    if (row) row.setAttribute('aria-expanded', on ? 'true' : 'false');
    if (ex) ex.hidden = !on;
  }

  function slToggle(it){
    var row = it.querySelector('.sl-row');
    var before = row.getBoundingClientRect().top;
    var was = it.classList.contains('open');
    var cur = slOpenItem();
    if (cur && cur !== it) slSet(cur, false);
    slSet(it, !was);
    if (!was) slLoad(it);
    // 위 행이 닫히며 생기는 튐을 지운다 — 누른 행이 누르기 전 자리에 그대로 있게.
    var after = row.getBoundingClientRect().top;
    if (Math.abs(after - before) > 0.5) window.scrollBy(0, after - before);
    slUrl();
  }

  function slStep(st){
    var sb = st.querySelector('.sl-sb');
    var was = st.classList.contains('open');
    var box = st.closest('.sl-ex') || root;
    box.querySelectorAll('.sl-st.open').forEach(function(o){
      if (o === st) return;
      o.classList.remove('open');
      var b = o.querySelector('.sl-sb');
      if (b) b.hidden = true;
    });
    st.classList.toggle('open', !was);
    if (sb) sb.hidden = was;
    slUrl();
  }

  root.addEventListener('click', function(e){
    var t = e.target;
    var row = t.closest('.sl-row');
    if (row && root.contains(row)) {
      if (t.closest('a')) return;              // 행 안 이슈 링크는 지나간다
      e.preventDefault();
      slToggle(slItem(row));
      return;
    }
    var st = t.closest('.sl-st');
    if (!st || t.closest('.sl-sb') || t.closest('a, button, input, form')) return;   // 단계 내용 안 누르기는 지나간다
    slStep(st);
  });

  root.addEventListener('keydown', function(e){
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var row = e.target.closest && e.target.closest('.sl-row');
    if (!row || e.target !== row) return;
    e.preventDefault();
    slToggle(slItem(row));
  });

  // 띄우기·답하기는 한 번만 — 응답(다음 화면)이 올 때까지 두 번째 제출을 막는다. 답 상자는 선택지마다
  // 폼이 따로라 상자 안 단추를 함께 잠근다. 잠금은 다음 틱에 건다 — 제출 중에 단추를 끄면 그 단추의
  // name=opt 값이 실리지 않는다. 뒤로 가기로 돌아온 화면(bfcache)은 다시 누를 수 있게 푼다.
  var busy = [];
  root.addEventListener('submit', function(e){
    var box = e.target && e.target.closest ? e.target.closest('.sl-launch, .sl-dec') : null;
    if (!box) return;
    if (box.dataset.busy) { e.preventDefault(); return; }
    box.dataset.busy = '1';
    busy.push(box);
    setTimeout(function(){
      box.querySelectorAll('button').forEach(function(b){ b.disabled = true; });
    }, 0);
  });
  window.addEventListener('pageshow', function(e){
    if (!e.persisted) return;
    busy.splice(0).forEach(function(box){
      delete box.dataset.busy;
      box.querySelectorAll('button').forEach(function(b){ b.disabled = false; });
    });
  });

  // 30초 목록 재조회 — 탭이 보일 때만. 열린 행의 펼친 노드와 상태는 새 목록으로 옮긴다.
  var stale = null;
  function slStale(on){
    if (on && !stale) {
      stale = document.createElement('p');
      stale.className = 'sl-stale';
      stale.textContent = '목록을 새로 받지 못했다 — 30초 뒤 다시 받는다';
      root.parentNode.insertBefore(stale, root);
    } else if (!on && stale) { stale.remove(); stale = null; }
  }

  function slRefresh(){
    if (document.visibilityState !== 'visible') return;
    fetch(root.dataset.list || '/sessions/list', {credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(html){
        var tpl = document.createElement('template');
        tpl.innerHTML = html;
        // 「오래 끊긴 회차」 접힘은 사람이 연 그대로 둔다 — 새 목록이 늘 닫힌 채로 오니 열림을 옮긴다.
        // 포커스 자리는 행을 옮기기 **전에** 잰다 — 펼친 패널(.sl-ex)을 새 목록으로 옮기는 순간 그 안 포커스는
        // body 로 떨어진다(#1077 리뷰 I4b). 옮긴 노드가 그대로 살아 있으면 그 요소로, 아니면 열쇠로 되돌린다.
        var act = document.activeElement, fk = window._focusKeep && window._focusKeep.key(root);
        var fold = root.querySelector('details.sl-old'), newFold = tpl.content.querySelector('details.sl-old');
        if (fold && newFold) newFold.open = fold.open;
        var cur = slOpenItem();
        // 사람이 닫은 접힘 안의 펼친 행은 접는다 — 재조회가 닫은 접힘을 다시 열면 안 된다.
        var curFold = cur && cur.closest ? cur.closest('details.sl-old') : null, folded = !!(curFold && !curFold.open);
        if (folded) cur = null;
        if (cur) {
          var twin = tpl.content.querySelector('.sl-item[data-key="' + cur.dataset.key + '"]');
          if (twin) {
            var oldEx = cur.querySelector('.sl-ex'), newEx = twin.querySelector('.sl-ex');
            if (oldEx && newEx) newEx.replaceWith(oldEx);
            slSet(twin, true);
            // 펼친 행이 접힘 안으로 옮겨 갔으면 접힘을 연다 — 펼친 것이 숨으면 안 된다.
            var inFold = twin.closest ? twin.closest('details.sl-old') : null;
            if (inFold) inFold.open = true;
          } else {
            // 목록에서 빠진 행(끝난 지 3일 지남 등)은 펼친 그대로 맨 위에 남긴다.
            var keep = tpl.content.firstChild;
            tpl.content.insertBefore(cur, keep);
          }
        }
        root.innerHTML = '';
        root.appendChild(tpl.content);
        if (fk) {
          if (act && act.isConnected && root.contains(act)) act.focus({preventScroll: true});
          else window._focusKeep.restore(root, fk);
        }
        if (folded) slUrl();
        slStale(false);
      })
      .catch(function(){ slStale(true); });
  }
  setInterval(slRefresh, 30000);

  // 서버가 이미 연 행(주소 ?s=)으로 스크롤한다.
  var opened = slOpenItem();
  if (opened) {
    var ex = opened.querySelector('.sl-ex');
    if (ex && ex.children.length) ex.dataset.loaded = '1';
    opened.scrollIntoView({block: 'start'});
  }
})();
