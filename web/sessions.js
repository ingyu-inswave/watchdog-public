/* 세션 목록(이슈 #1024 spec 4.4·4.5·6.3) — 행 펼침(한 번에 하나)·단계 열기·스크롤 보정·주소 상태·
   30초 목록 재조회. 목록과 조각은 서버가 그린다(`/sessions/list`·`/sessions/steps?s=`) — 여기서는
   갈아 끼우고 여닫기만 한다. meta refresh 는 쓰지 않는다(펼친 행과 쓰던 답이 날아간다).
   거르기 칸(이슈 #20007 판 4)은 공용 모듈(web/filterbox.js)의 나눠 싣는 목록 엔진(`paged`)에 이 화면 일을 얹는다 — 서버 맞춤은
   30초 재조회와 한 길(`slFetch`)이고, 주소는 늘 `view=rounds` 를 함께 싣는다(`q` 만 있는 주소는 옛 대화 보기라 302 된다).
   움직임(일하는 중 점·빗금)은 CSS 만이고, 움직임 줄이기는 CSS 가 끈다. */
(function(){
  if (window._sl) return;
  window._sl = 1;
  var root = document.getElementById('sl');
  if (!root) return;
  var more = /[?&]more=1\b/.test(root.dataset.list || '');
  var F = window.wdFilter, inp = F ? document.querySelector('[data-wd-filter][data-wd-lst]') : null, fbox = null;

  function slQ(){ return inp ? inp.value.trim() : ''; }

  function slItem(el){ return el && el.closest ? el.closest('.sl-item') : null; }

  function slOpenItem(){ return root.querySelector('.sl-item.open'); }

  function slAddr(q){
    var it = slOpenItem(), qs = ['view=rounds'];   // 보기를 박아 둔다 — `q` 만 있으면 옛 대화 보기 주소로 읽혀 이슈 화면으로 302 된다(#2417)
    if (more) qs.push('more=1');
    if (it) {
      qs.push('s=' + encodeURIComponent(it.dataset.key));
      var st = it.querySelector('.sl-st.open');
      if (st && st.dataset.i) qs.push('step=' + encodeURIComponent(st.dataset.i));
    }
    if (q) qs.push('q=' + F.enc(q));
    return '/sessions?' + qs.join('&');
  }

  function slUrl(){
    try { history.replaceState(null, '', slAddr(slQ())); } catch (e) {}
  }

  function slFail(ex){
    ex.innerHTML = '<div class="alert"><b>카드를 불러오지 못했다</b><p class="empty-act"><a class="btn ghost sm" href="" data-keep-label="next"><span class="msr" aria-hidden="true">refresh</span> 다시 읽기</a></p></div>';
  }

  function slLoad(it){
    var ex = it.querySelector('.sl-ex');
    if (!ex || ex.dataset.loaded || ex.children.length) return;
    ex.dataset.loaded = '1';
    ex.innerHTML = '<p class="sl-dim">불러오는 중…</p>';
    fetch('/sessions/steps?s=' + encodeURIComponent(it.dataset.key), {credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(t){ ex.innerHTML = t; if (window.wdKeep) window.wdKeep.restore(ex); })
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
      o.classList.remove('open'); o.setAttribute('aria-expanded', 'false');
      var b = o.querySelector('.sl-sb');
      if (b) b.hidden = true;
    });
    st.classList.toggle('open', !was);
    if (sb) sb.hidden = was;
    slUrl();
    st.setAttribute('aria-expanded', String(st.classList.contains('open')));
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
    var row = e.target.closest && e.target.closest('.sl-row'), st = e.target;
    if (st.matches && st.matches('.sl-st')) { e.preventDefault(); slStep(st); return; }      // 단계 줄도 키로 편다(이슈 #20799)
    if (!row || e.target !== row) return;
    e.preventDefault();
    slToggle(slItem(row));
  });

  // 띄우기·답하기는 한 번만 — 응답(다음 화면)이 올 때까지 두 번째 제출을 막는다. 답 상자는 선택지마다
  // 폼이 따로라 상자 안 단추를 함께 잠근다. 잠금은 다음 틱에 건다 — 제출 중에 단추를 끄면 그 단추의
  // name=opt 값이 실리지 않는다. 뒤로 가기로 돌아온 화면(bfcache)은 다시 누를 수 있게 푼다.
  var busy = [];
  root.addEventListener('submit', function(e){
    if (e.defaultPrevented) return;            // 끄기 확인에서 「취소」 — 잠그면 다시 못 누른다
    var box = e.target && e.target.closest ? e.target.closest('.sl-launch, .sl-dec, .sl-stop') : null;
    if (!box) return;
    if (box.dataset.busy) { e.preventDefault(); return; }
    box.dataset.busy = '1';
    busy.push(box);
    setTimeout(function(){
      /* 비밀값 문(web/secretgate.js)이 먼저 묻느라 막았다 — 아직 안 나갔다. 지나가면 같은 폼이 다시 온다 */
      if (e.defaultPrevented) { delete box.dataset.busy; busy.splice(busy.indexOf(box), 1); return; }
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

  // 목록 받기 — 30초 재조회(탭이 보일 때만)와 거르기 칸의 서버 맞춤이 함께 쓴다. 열린 행의 펼친 노드와 상태는 새 목록으로 옮긴다.
  var stale = null;
  function slStale(on){
    if (on && !stale) {
      stale = document.createElement('p');
      stale.className = 'sl-stale';
      stale.textContent = '목록을 새로 받지 못했다 — 30초 뒤 다시 받는다';
      root.parentNode.insertBefore(stale, root);
    } else if (!on && stale) { stale.remove(); stale = null; }
  }

  // 표지(목록 안쪽 맨 앞) — 그 조각이 거른 글을 든다(web/filterbox.js `paged`)
  function slMark(node){ return inp ? node.querySelector('[data-wd-total]') : null; }
  function slMarkQ(m){ return m ? m.getAttribute('data-q') || '' : ''; }

  /* 서버가 전체 수(14일 목록)를 아직 모으는 중이면(표지의 `data-pending`) 30초를 기다리지 않고 5초 뒤 다시 받는다 */
  var chase = null;
  function slChase(mark){
    clearTimeout(chase);
    chase = mark && mark.hasAttribute('data-pending') ? setTimeout(slRefresh, 5000) : null;
  }

  /* 글 `q` 의 목록을 받아 갈고, 갈았으면 true 로 끝나는 Promise */
  function slFetch(q){
    var u = root.dataset.list || '/sessions/list';
    return fetch(inp ? F.withQ(u, q) : u, {credentials: 'same-origin'})
      .then(function(r){ if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function(html){
        var tpl = document.createElement('template');
        tpl.innerHTML = html;
        var mark = slMark(tpl.content), was = slMarkQ(slMark(root));
        if (inp && !mark) throw new Error('표지 없음');        // 조각이 아닌 쪽이 200 으로 왔다 — 목록을 덮지 않는다
        if (slMarkQ(mark) !== slQ()) return;                   // 그 사이 글을 고쳤다 — 늦게 온 옛 답은 버린다
        // 「오래 끊긴 회차」 접힘은 사람이 연 그대로 둔다 — 새 목록이 늘 닫힌 채로 오니 열림을 옮긴다. 거른 글이 바뀐
        // 조각이면 안 옮긴다 — 거르는 동안은 서버가 열어 그리고, 글을 지우면 닫아 그린다.
        // 포커스 자리는 행을 옮기기 **전에** 잰다 — 펼친 패널(.sl-ex)을 새 목록으로 옮기는 순간 그 안 포커스는
        // body 로 떨어진다(#1077 리뷰 I4b). 옮긴 노드가 그대로 살아 있으면 그 요소로, 아니면 열쇠로 되돌린다.
        var act = document.activeElement, fk = window._focusKeep && window._focusKeep.key(root);
        var fold = root.querySelector('details.sl-old'), newFold = tpl.content.querySelector('details.sl-old');
        if (fold && newFold && was === slMarkQ(mark)) newFold.open = fold.open;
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
            // 목록에서 빠진 행(끝난 지 3일 지남, 거른 글에 안 맞음 등)은 펼친 그대로 맨 위(표지 다음)에 남긴다. 글에 안 맞는
            // 행은 칸의 화면 맞춤이 숨기고, 글을 지우면 새 목록의 제자리로 돌아간다.
            var keep = mark ? mark.nextSibling : tpl.content.firstChild;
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
        slChase(mark);
        return true;
      })
      .catch(function(){ if (slQ() === q) slStale(true); });    // 떠난 글의 실패는 말하지 않는다
  }

  function slRefresh(){
    if (document.visibilityState !== 'visible') return;
    // 새 목록은 이미 거른 것이지만 맨 위에 남긴 펼친 행의 숨김과 칠하기는 다시 맞춰야 한다
    slFetch(slQ()).then(function(ok){ if (ok && fbox && slQ()) fbox.run(); });
  }
  setInterval(slRefresh, 30000);

  // ── 거르기 칸 ──
  function slShown(node){
    return Array.prototype.filter.call(node.querySelectorAll('.sl-item'), function(x){ return !x.hidden; });
  }

  /* 행을 숨긴 뒤의 묶음 — 남은 행이 없는 묶음과 접힘은 숨기고, 묶음 머리와 위 칩의 수는 남은 행 수로 */
  function slGroups(){
    Array.prototype.forEach.call(root.querySelectorAll('.sl-grp'), function(g){
      var n = slShown(g).length, b = g.querySelector('.sl-sec b'),
          chip = g.id ? root.querySelector('.sl-chips a[href="#' + g.id + '"]') : null;
      g.hidden = !n;
      if (b) b.textContent = n;
      if (chip) { chip.style.display = n ? '' : 'none'; chip.querySelector('b').textContent = n; }
    });
    Array.prototype.forEach.call(root.querySelectorAll('details.sl-old'), function(d){ d.hidden = !slShown(d).length; });
  }

  /* Enter — 맨 위 남은 행을 펼치고 그 행에 포커스(행을 누른 것과 같다, 이미 펼쳤으면 그대로). 없으면 null(검색 창) */
  function slTop(){
    var it = slShown(root)[0], d = it ? it.closest('details.sl-old') : null;
    if (!it) return null;
    if (d) d.open = true;
    if (!it.classList.contains('open')) slToggle(it);
    it.querySelector('.sl-row').focus();
    return false;
  }

  function slEngine(){
    var eng = F.paged(inp, slFetch), apply = eng.apply;
    eng.apply = function(q){
      var res = apply(q), n, tail = root.querySelector('[data-sl-tail]');
      slGroups();
      if (tail) tail.hidden = !eng.synced(q);                  // 옛 글의 「더 보기」다 — 새 조각이 올 때까지 숨긴다
      n = slShown(root).length;                                // 14일 밖에서 주소로 연 행은 서버 수에 없다 — 보이는데 0건이라 하지 않는다
      return !res.more && res.n < n ? {n: n} : res;
    };
    eng.url = slAddr;
    eng.top = function(q){
      if (eng.synced(q) || !fbox) return slTop();
      return fbox.flush().then(function(){ return slQ() === q ? slTop() : false; });
    };
    return eng;
  }
  if (inp) { fbox = F.mount(inp, slEngine()); slChase(slMark(root)); }

  // 서버가 이미 연 행(주소 ?s=)으로 스크롤한다.
  var opened = slOpenItem();
  if (opened) {
    var ex = opened.querySelector('.sl-ex');
    if (ex && ex.children.length) ex.dataset.loaded = '1';
    opened.scrollIntoView({block: 'start'});
  }
})();
