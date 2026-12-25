/* 「내가 할 일」 탭 메모 펴기·쓰기·끝내기(이슈 #20152 판 1 작업 5, 1회차 판단 16~22·40·46·47·54·55). 판 표식은 mine_view.py 머리 주석.
   - 구획 「메모 펴기」(`[data-mb-fold]`)는 그 구획 행을 모두 펴거나 접고 기기에 기억한다(`wd.mine.fold` + WD_BASE = {구획: 1|0}). 기억이 없으면
     「지금 할 것」만 편다. 한 행 펴기(`[data-mb-toggle]`)와 「앞 메모」(`[data-mb-prev]`)는 이 쪽에서만 산다(쪽 안 메모리).
   - 데스크톱 「메모 쓰기」(`[data-mb-write]`)·키 `r`(keys.js → `_mineWrite`)은 펼친 메모 아래 글 칸(`textarea[data-wd-compose]`)을 열고 포커스.
     Enter 로 남기고(한글 조합 중 Enter 는 아니다, Shift+Enter 는 줄바꿈) 칸은 열린 채 비운다. 보내기는 판 뿌리 `data-log` 에 `fmt=json`,
     받아지면 알림 「#n 메모를 남겼다」와 10초 되돌리기(답의 `undo` 칸을 그대로 되보낸다), 목록을 다시 받는다. 거절(`ok` 가 참이 아님)·끊김이면
     글은 칸에 남고 아래 빨간 한 줄(서버 글, 없으면 「남기지 못했다」).
   - 폰 판정이면 「메모 쓰기」는 글 칸에 포커스를 준 시트(web/sheet.js `esqSheet.open`)다. 같은 보내기이고 받아지면 시트를 닫는다.
   - 「완료」(`form[data-pl=done]`)는 갈래(`data-gal`)가 정할 것·기다리는 것이면 폼을 내지 않고 그 자리에 「완료」·「할 일로 바꾸기」 한 줄을 세운다.
     「완료」는 폼을 `requestSubmit()`(flow.js 의 JSON·10초 되돌리기 길), 「할 일로 바꾸기」는 `_mineMove(번호, 'todo', {keepPin: true})`. 그 밖 갈래는 폼 그대로.
   - `_mineMove(번호, 칸, {keepPin})` 는 `/issues/<번호>/move` 의 하나뿐인 보내기·되돌리기 길이다(작업 6 의 끌기·키 옮기기도 이것을 부른다).
   - 폰 밀기(web/swipe.js `bind`) — 왼쪽은 「완료」(10초 알림 뒤 `/state` 를 보낸다, 정할 것·기다리는 것은 닫지 않고 행을 펴서 위 한 줄), 오른쪽은
     정보(서버가 행에 실은 `data-go-info`). 매주 하는 일(`[data-mw-row]`, 판 3)의 왼쪽은 「이번 차례 끝」 — 바로 저장한다(web/mineweek.js
     `_mineWeekEnd`). 폰에서 처음 한 번 손짓 안내(「알았다」가 `wd:mine-hint` 에 '1').
   - 「닫히지 않은 행」은 펼친 메모에 「완료」 폼이나 매주 하는 일의 「이번 차례 끝」 폼(`form[data-mw][data-pl=wend]`)이 있는 행이다(`openOf`) —
     메모 쓰기·쓰던 글 되살리기가 그것을 본다. 매주 행에는 「완료」 폼이 없다(이슈를 닫는 길은 판의 「반복 그만두기」 하나).
   - 30초 갱신·거르기가 목록을 통째로 갈면 flow.js 가 `_mineApply(새 목록)` 을 불러 편 구획·편 행·앞 메모·쓰던 글·끝내기 한 줄을 다시 건다.
   - 제 쓰기 창(`own`) — 이 판의 쓰기(메모·옮기기·되돌리기의 `post`, 판·목록에서 낸 행 동작 폼, 알림 단추, 폰 밀기 완료)는 보낸 뒤와 답을 받은 뒤 OWN_MS
     동안 뿌리 <html> 에 `data-mb-wrote` 를 단다(`data-mb-own` 은 「제 누름을 받는 자리」 표식이라 다른 이름이다 — <html> 에 달면 모든
     자리가 그것이 된다). 그 쓰기가 밀어 온 변경(`/fresh`)은 누른 지 2초 안에 닿아 web/fresh.js 가 바쁨으로 읽고 「새 변경 있음」 줄을 쪽
     머리에 세운다 — 판은 제 쓰기 뒤 목록을 이미 다시 받으니 그 줄은 군더더기이고 판을 민다. 창 안에서는 그 줄을 CSS 로 숨기고
     (web/shell.css), 창이 끝날 때 줄이 남아 있으면 줄을 누른 것과 같은 받기(`wdFresh.check('own', true)` — 목록만 제자리에서 간다)로
     걷는다(들고 있거나 글을 치는 중이면 창을 한 번 더 연다). `wdFresh.hold` 는 쓰지 않는다 — 그동안 밀려온 변경을 바쁨('grace')으로
     읽어 오히려 줄을 세운다(실측, 머지 전 최종 리뷰 고침 2회차).
   - `window._mineKit = {post, say, again, own}` — 한 줄 담기(web/mineline.js, 판 2)가 이 보내기·알림·다시 받기·제 쓰기 창을 그대로 쓴다.
   이벤트는 문서 위임만 쓰고(목록이 갈려도 산다) 자리는 data 속성으로 찾는다 — 클래스 이름에 기대지 않는다(flow.js 머리 규칙). */
(function(){
  if (window._mine) return;
  window._mine = 1;
  var PHONE = window.matchMedia('(max-width:1179px) and (pointer:coarse)');      /* flow.js 와 같은 폰 판정 */
  var FOLD_KEY = 'wd.mine.fold' + (window.WD_BASE || ''), HINT_KEY = 'wd:mine-hint';
  var FOLD_OPEN = '메모 펴기', FOLD_SHUT = '메모 접기';
  var KEPT = '메모를 남겼다', NOT_KEPT = '남기지 못했다', LOST = '보냈는지 모른다 — 목록을 다시 받았다';
  var HINT = '길게 누른 채 움직이면 다른 칸으로 옮기고, 그대로 떼면 동작이 나온다. 왼쪽으로 밀면 완료, 오른쪽은 정보';
  var PLACE = '메모 — Enter 로 남긴다 · Shift+Enter 는 줄바꿈';
  var ASK = {decide: 1, wait: 1};                                                 /* 「완료」가 한 줄을 세우는 갈래 */

  /* 쪽 안 메모리 — 번호(글) → 값 */
  var rowOpen = {}, prevOpen = {}, drafts = {}, asking = {}, sheetDrafts = {}, memFold = {};
  var restored = {}, seen = {}, heard = {};                        /* restored: 되살린 때, seen: 마지막으로 본 저장 글, heard: 다른 창을 듣는 번호 */

  function each(box, sel, f){ Array.prototype.forEach.call(box.querySelectorAll(sel), f); }
  function esc(t){ return String(t).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function icon(n){ return '<span class="msr" aria-hidden="true">' + n + '</span>'; }
  function board(root){ return (root || document).querySelector('[data-mine-board]'); }
  function rowOf(el){ var r = el && el.closest ? el.closest('[data-mine-iid]') : null, b = board(); return r && b && b.contains(r) ? r : null; }
  function rowById(id){ var b = board(); return b ? b.querySelector('[data-mine-iid="' + String(id).replace(/\D/g, '') + '"]') : null; }
  function iidOf(r){ return r.getAttribute('data-mine-iid'); }
  function secOf(r){ var s = r.closest('[data-mb-sec]'); return s ? s.getAttribute('data-mb-sec') : ''; }
  function memoOf(r){ return r.querySelector('div[data-mb-own]'); }
  function doneOf(r){ var m = memoOf(r); return m ? m.querySelector('form[data-pl=done]') : null; }
  function openOf(r){ var m = memoOf(r); return doneOf(r) || (m ? m.querySelector('form[data-mw][data-pl=wend]') : null); }
  function actsOf(r){ var m = memoOf(r), w = m && m.querySelector('[data-mb-write]'); return w ? w.parentNode : null; }

  /* ── 구획 기억 ── 저장소가 막히면(사생활 창) 이 쪽 메모리만 산다 */
  function folds(){ try { return JSON.parse(window.localStorage.getItem(FOLD_KEY) || '{}') || {}; } catch (e) { return {}; } }
  function secOpen(sec){
    if (sec in memFold) return memFold[sec];
    var f = folds();
    return sec in f ? !!f[sec] : sec === 'now';
  }
  function setFold(sec, on){
    memFold[sec] = on;
    var f = folds(); f[sec] = on ? 1 : 0;
    try { window.localStorage.setItem(FOLD_KEY, JSON.stringify(f)); } catch (e) { /* 막힌 저장소 — 이 쪽에서만 */ }
  }
  function paintFold(btn, on){
    btn.setAttribute('aria-expanded', on ? 'true' : 'false');
    btn.textContent = on ? FOLD_SHUT : FOLD_OPEN;
  }

  /* ── 쓰던 글 ── 기기에 남긴다(web/keep.js, 이슈 #20683) — 데스크톱 칸과 폰 시트가 같은 이름을 쓴다. 조각이 없으면 쪽 메모리만 산다 */
  function kn(id){ return 'minememo:' + id; }
  function kept(id){
    var e = window.wdKeep && window.wdKeep.get(kn(id));
    if (!e || typeof e.v !== 'string') return null;
    follow(id);
    seen[id] = e.v;
    return e;
  }
  function stash(ta, id, text){
    var K = window.wdKeep;
    if (!K) return;
    follow(id);
    var ok = K.set(kn(id), text);
    seen[id] = text;
    if (!text) unline(ta, id);
    if (ta) K.own(ta.parentNode, ok);                                /* 남긴 칸 — 화면을 떠날 때 묻지 않는다 */
  }
  function unline(ta, id){
    delete restored[id];
    var l = ta && ta.parentNode ? ta.parentNode.querySelector('.kp-line') : null;
    if (l) l.remove();
  }
  function forget(id){
    if (window.wdKeep) window.wdKeep.del(kn(id));
    delete restored[id]; delete seen[id];
  }
  /* 되살린 칸 위에 한 줄 — 「비우기」는 글과 저장을 함께 걷는다 */
  function mark(ta, id){
    var w = ta.parentNode;
    if (!window.wdKeep || !restored[id] || !ta.value) return;
    window.wdKeep.own(w, true);
    if (w.querySelector('.kp-line')) return;
    w.insertBefore(window.wdKeep.line(restored[id], function(){
      ta.value = '';
      if (w.closest('[data-mb-sheet]')) delete sheetDrafts[id]; else drafts[id] = '';
      unline(ta, id); forget(id);
    }), w.firstChild);
  }
  function taOf(id){
    var sh = document.querySelector('[data-mb-sheet="' + id + '"] textarea'), r = rowById(id);
    return sh || (r ? r.querySelector('textarea[data-mb-text]') : null);
  }
  /* 다른 창이 같은 메모를 고치거나 보냈다 — 손대지 않은 칸은 따르고, 여기서 따로 쓴 글은 둔다 */
  function follow(id){
    if (heard[id] || !window.wdKeep) return;
    heard[id] = window.wdKeep.on(kn(id), function(e){
      var ta = taOf(id), was = seen[id], now = e && typeof e.v === 'string' ? e.v : '';
      var cur = ta ? ta.value : id in drafts ? drafts[id] : sheetDrafts[id];
      seen[id] = now;
      if (cur !== undefined && cur !== was) return;
      if (id in drafts) drafts[id] = now;
      if (id in sheetDrafts) sheetDrafts[id] = now;
      if (ta) { ta.value = now; if (!now) unline(ta, id); }
    });
  }

  /* ── 펴기 ── */
  function show(r, on){
    var m = memoOf(r), t = r.querySelector('[data-mb-toggle]');
    if (m) m.hidden = !on;
    if (t) t.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  function prev(r, on){
    var p = r.querySelector('[data-mb-prev]'), old = p && p.nextElementSibling;
    if (!p || !old) return;
    old.hidden = !on;
    p.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  /* 빈 글 칸은 행을 접으면 걷는다 — 쓰던 글이 있으면 둔다 */
  function dropEmpty(r){
    var id = iidOf(r);
    if (drafts[id] !== '') return;
    delete drafts[id];
    var w = r.querySelector('[data-mb-wr]');
    if (w) w.remove();
  }

  /* ── 글 칸 ── 칸은 펼친 메모의 글 칸(`.mb-mt` — 덩이의 첫 자식) 끝에 선다 */
  function box(r, text){
    var m = memoOf(r), w = m && m.querySelector('[data-mb-wr]'), id = iidOf(r);
    if (!m) return null;
    if (!w) {
      w = document.createElement('div');
      w.className = 'mb-wr';
      w.setAttribute('data-mb-wr', '');
      w.innerHTML = '<textarea data-wd-compose data-mb-text rows="2" aria-label="#' + esc(id) + ' 메모" placeholder="' + esc(PLACE) + '"></textarea>'
        + '<p class="mb-err" data-mb-err role="alert" hidden></p>';
      (m.firstElementChild || m).appendChild(w);
    }
    var t = w.querySelector('textarea');
    if (text != null && t.value !== text) t.value = text;
    mark(t, id);
    return t;
  }
  function errLine(ta, text){
    var e = ta && ta.parentNode ? ta.parentNode.querySelector('[data-mb-err]') : null;
    if (!e) return;
    e.textContent = text || '';
    e.hidden = !text;
  }
  function phone(){ return PHONE.matches && !!window.esqSheet; }
  /* 「메모 쓰기」·`r` — 열었으면 true */
  function write(r){
    if (!r || !openOf(r)) return false;                   /* 닫힌 일은 메모 쓰기 단추가 없다(mine_view._memo) */
    if (phone()) return sheetWrite(r);
    var id = iidOf(r);
    rowOpen[id] = true; show(r, true);
    if (!drafts[id]) seed(id);
    var t = box(r, drafts[id]);
    if (!t) return false;
    t.focus({preventScroll: true});
    t.scrollIntoView({block: 'nearest'});
    return true;
  }
  /* 처음 서는 칸 — 남긴 글이 있으면 그것으로 */
  function seed(id){
    var e = kept(id);
    drafts[id] = e ? e.v : '';
    if (e) restored[id] = e.at;
  }
  /* 폰 — 글 칸에 포커스를 준 시트. 시트 꼴은 밀기 엔진의 상세 시트(web/swipe.js build)와 같은 이름을 쓴다 */
  function sheetWrite(r){
    var id = iidOf(r), t = r.querySelector('[data-lp-t]');
    var html = '<div class="shead sd-head"><b class="sd-t">' + esc(t ? t.textContent : '#' + id) + '</b>'
      + '<button type="button" class="sclose" aria-label="닫기">×</button></div>'
      + '<div class="sd-body mb-sw" data-mb-sheet="' + esc(id) + '"><div class="mb-wr" data-mb-wr>'
      + '<textarea data-wd-compose data-mb-text rows="4" aria-label="#' + esc(id) + ' 메모" placeholder="' + esc(PLACE) + '"></textarea>'
      + '<p class="mb-err" data-mb-err role="alert" hidden></p></div>'
      + '<div class="sd-foot"><button type="button" class="sd-b sd-pri" data-mb-send>' + icon('edit_note') + ' 남기기</button></div></div>';
    if (!window.esqSheet.open(html, {label: '메모 쓰기'})) return false;
    var ta = document.querySelector('[data-mb-sheet="' + esc(id) + '"] textarea');
    var e = kept(id);
    if (e && !(id in sheetDrafts)) { sheetDrafts[id] = e.v; restored[id] = e.at; }
    if (ta) { ta.value = sheetDrafts[id] || ''; mark(ta, id); ta.focus(); }
    return true;
  }

  /* ── 보내기 ── 빈 값과 null 은 싣지 않는다(flow.js send 와 같다). 답에 상태 코드(`http`)를 얹는다 — 옮기기가 서버 오류를 가른다 */
  var OWN_MS = 12000, ownT = 0;                                                  /* 알림 되돌리기 10초(esqSwipe T.undo) + 밀려오는 변경 2초 */
  /* 들고 있거나(.dnd) 글을 치거나 알림 유예 중이면 목록을 갈 때가 아니다 — 창을 한 번 더 연다 */
  function ownBusy(){
    var a = document.activeElement, S = window.esqSwipe;
    return !!document.querySelector('[data-mine-board].dnd') || !!(a && a.matches && a.matches('textarea, input:not([type=checkbox]):not([type=radio])'))
      || !!(S && S.pending && S.pending());
  }
  function ownEnd(){
    ownT = 0;
    var F = window.wdFresh, bar = document.querySelector('.fr-bar');
    if (bar && ownBusy()) { own(); return; }
    document.documentElement.removeAttribute('data-mb-wrote');
    if (bar && F && F.check) F.check('own', true);
  }
  function own(){
    document.documentElement.setAttribute('data-mb-wrote', '');
    clearTimeout(ownT);
    ownT = setTimeout(ownEnd, OWN_MS);
  }
  /* 판·판 옆 상세에서 낸 행 동작 폼(flow.js 가 JSON 으로 보낸다 — 완료 등)과 알림 단추(되돌리기)도 제 쓰기다. 판이 선 쪽에서만 */
  document.addEventListener('submit', function(e){
    var f = e.target;
    if (board() && f && f.matches && f.matches('form[data-pl]')) own();
  }, true);
  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target.closest('.toast button') : null;
    if (t && board()) own();
  }, true);
  function post(url, fields){
    own();
    var body = new URLSearchParams();
    Object.keys(fields).forEach(function(n){ if (fields[n] != null && fields[n] !== '') body.set(n, fields[n]); });
    return fetch(url, {method: 'POST', credentials: 'same-origin', cache: 'no-store', body: body}).then(function(res){
      own();                                                                     /* 늦게 온 답 — 창을 답에서 다시 잰다 */
      return res.json().then(function(j){
        if (j && typeof j === 'object') j.http = res.status;
        return j;
      }, function(){ return {ok: false, said: '', http: res.status}; });
    });
  }
  /* 판 뿌리의 주소(`/issues/0/log`·`/issues/0/move`)에서 번호 자리 0 을 바꾼다 */
  function addr(b, attr, id){
    return String(b.getAttribute(attr) || '').replace(/\/0\/([a-z]+)$/, '/' + String(id).replace(/\D/g, '') + '/$1');
  }
  function say(text, undo){
    var S = window.esqSwipe, F = window.wdFresh;
    if (S && S.toast) S.toast(text, undo || null);
    else if (F && F.toast) F.toast(text);
  }
  /* 목록을 다시 받는다 — force 는 글 칸에 포커스가 있어도 간다(flow.js `_wfRefresh`), 아니면 30초 갱신과 같은 길(판도 다시 받는다) */
  function again(force){
    var F = window.wdFresh, p = force && window._wfRefresh ? window._wfRefresh() : F && F.refresh ? F.refresh() : null;
    return p && p.then ? p : Promise.resolve();
  }
  /* 한 줄 담기(web/mineline.js, 판 2)가 같은 보내기·알림·다시 받기·제 쓰기 창을 빌린다 */
  window._mineKit = {post: post, say: say, again: again, own: own};
  function keep(ta){
    var b = board(), sh = ta.closest('[data-mb-sheet]'), r = sh ? null : rowOf(ta);
    var id = sh ? sh.getAttribute('data-mb-sheet') : r ? iidOf(r) : '';
    if (!b || !id || ta._mbBusy || !ta.value.trim()) return;
    var url = addr(b, 'data-log', id), token = b.getAttribute('data-token'), sent = ta.value;
    ta._mbBusy = true;
    errLine(ta, '');
    post(url, {token: token, text: sent, fmt: 'json'}).then(function(j){
      ta._mbBusy = false;
      if (!j || j.ok !== true) { errLine(ta, (j && j.said) || NOT_KEPT); return; }
      var had = document.activeElement === ta;
      /* 보낸 글 그대로면 걷는다 — 보내는 사이 고친 글은 새 글이라 남긴다 */
      if (ta.value === sent) { ta.value = ''; unline(ta, id); if ((kept(id) || {}).v === sent) forget(id); }
      if (sh) { if (ta.value) sheetDrafts[id] = ta.value; else delete sheetDrafts[id]; if (window.esqSheet) window.esqSheet.close(); }
      else drafts[id] = ta.value;
      say('#' + id + ' ' + (j.said || KEPT), j.undo ? function(){ unkeep(id, url, token, j.undo); } : null);
      again(true).then(function(){
        var nr = had && !sh ? rowById(id) : null, t = nr && box(nr, null);
        if (t) t.focus({preventScroll: true});
      });
    }, function(){ ta._mbBusy = false; errLine(ta, NOT_KEPT); });
  }
  function unkeep(id, url, token, undo){
    var f = {token: token, fmt: 'json'};
    Object.keys(undo).forEach(function(n){ f[n] = undo[n]; });
    post(url, f).then(function(j){
      say('#' + id + ' ' + (j && j.ok === true ? j.said || '되돌렸다' : '되돌리지 못했다 — ' + ((j && j.said) || NOT_KEPT)));
      again(false);
    }, function(){ say('#' + id + ' ' + LOST); again(false); });
  }

  /* ── 옮기기(하나뿐인 길 — 판·시트의 「옮기기」 단추, 끌기, 키 h·l 은 web/minedrag.js 가 이것을 부른다) ── opts.keepPin: 갈래만 바꾸고
     고정은 둔다. opts.was: 행이 목록에 없을 때만 쓰는 지문(판 단추의 `data-was`) — 행이 있으면 행의 것이 늘 더 새것이다. 받아지면 목록을
     다시 받고(판이 그 행 것이면 판도 — flow.js `_wfStay`), 다 받은 뒤 `window._mineLanded(번호, 칸, 다시 알리기)` 가 놓은 자리를 짚는다
     (web/minedrag.js — 보이면 2초 짚기, 화면 밖이면 알림 끝에 그 말). 서버 오류(500·글 아닌 답)는 「#n 을 옮기지 못했다. 아무것도 바뀌지
     않았다」. 답(JSON, 끊기면 {ok:false, lost:true})을 Promise 로 돌려준다 */
  var MOVE_FAIL = '을 옮기지 못했다. 아무것도 바뀌지 않았다';
  function move(iid, to, opts){
    opts = opts || {};
    var b = board(), r = rowById(iid);
    if (!b) return Promise.resolve(null);
    var url = addr(b, 'data-move', iid), token = b.getAttribute('data-token');
    var f = {token: token, to: to, was: r ? r.getAttribute('data-was') : opts.was || '', fmt: 'json'};
    if (opts.keepPin) f.keep_pin = '1';
    return post(url, f).then(function(j){
      if (j && j.ok === true) {
        var text = '#' + iid + ' ' + (j.said || '옮겼다'), un = j.undo ? function(){ unmove(iid, url, token, j.undo); } : null;
        say(text, un);
        var p = window._wfStay && window._wfStay('issue-' + String(iid).replace(/\D/g, ''));
        (p && p.then ? p : again(false)).then(function(){
          if (window._mineLanded) window._mineLanded(iid, to, function(tail){ say(text + tail, un); });
        });
      } else {
        say('#' + iid + ' ' + (j && j.said && !(j.http >= 500) ? j.said : MOVE_FAIL));
        if (j && j.stale) again(false);                    /* 그새 바뀜(409) — 새 목록을 받는다 */
      }
      return j;
    }, function(){
      say('#' + iid + ' ' + LOST); again(false);
      return {ok: false, lost: true};
    });
  }
  function unmove(iid, url, token, undo){
    var f = {token: token, fmt: 'json'};
    Object.keys(undo).forEach(function(n){ f[n] = undo[n]; });
    post(url, f).then(function(j){
      say('#' + iid + ' ' + (j && j.ok === true ? j.said || '되돌렸다' : '되돌리지 못했다 — ' + ((j && j.said) || '')));
      again(false);
    }, function(){ say('#' + iid + ' ' + LOST); again(false); });
  }

  /* ── 끝내기 한 줄 ── 정할 것·기다리는 것의 「완료」 자리에 「완료」·「할 일로 바꾸기」 */
  function asks(r){ return !!ASK[r.getAttribute('data-gal')]; }
  function ask(r, focus){
    var id = iidOf(r), acts = actsOf(r), line = r.querySelector('[data-mb-choice]');
    if (!acts) return;
    asking[id] = true;
    if (!line) {
      line = document.createElement('div');
      line.className = 'mb-act mb-ch';
      line.setAttribute('data-mb-choice', '');
      line.setAttribute('role', 'group');
      line.setAttribute('aria-label', '#' + id + ' 끝내기');
      line.innerHTML = '<button type="button" class="mb-w" data-mb-end>' + icon('check') + '완료</button>'
        + '<button type="button" class="mb-w" data-mb-totodo>' + icon('swap_horiz') + '할 일로 바꾸기</button>';
      acts.parentNode.insertBefore(line, acts.nextSibling);
    }
    acts.hidden = true;
    if (focus) line.querySelector('button').focus({preventScroll: true});
  }
  function unask(r){
    var line = r.querySelector('[data-mb-choice]'), acts = actsOf(r);
    delete asking[iidOf(r)];
    if (line) line.remove();
    if (acts) acts.hidden = false;
  }

  /* ── 새 목록에 다시 건다(flow.js 가 목록을 간 뒤 부른다) ── */
  function apply(root){
    var b = board(root && root.querySelector ? root : document);
    if (!b) return;
    each(b, '[data-mb-fold]', function(btn){ paintFold(btn, secOpen(btn.getAttribute('data-mb-fold'))); });
    each(b, '[data-mine-iid]', function(r){
      var id = iidOf(r);
      show(r, id in rowOpen ? rowOpen[id] : secOpen(secOf(r)));
      if (prevOpen[id]) prev(r, true);
      /* 남긴 글이 있는 행은 칸을 편다(데스크톱 — 폰은 행에 글 칸이 없다) */
      if (!(id in drafts) && openOf(r) && !phone() && kept(id)) { seed(id); rowOpen[id] = true; show(r, true); }
      if (id in drafts && openOf(r)) box(r, drafts[id]);
      if (asking[id] && asks(r)) ask(r, false);
    });
  }

  document.addEventListener('click', function(e){
    var t = e.target && e.target.closest ? e.target : null;
    if (!t || e.defaultPrevented) return;
    var send = t.closest('[data-mb-send]');
    if (send) {
      var sh = send.closest('[data-mb-sheet]'), sta = sh && sh.querySelector('textarea');
      if (sta) keep(sta);
      return;
    }
    var r = rowOf(t);
    if (!r) {
      var fb = t.closest('[data-mb-fold]'), b = board();
      if (!fb || !b || !b.contains(fb)) return;
      var sec = fb.getAttribute('data-mb-fold'), on = fb.getAttribute('aria-expanded') !== 'true';
      setFold(sec, on);
      paintFold(fb, on);
      each(b, '[data-mb-sec="' + sec + '"] [data-mine-iid]', function(x){
        delete rowOpen[iidOf(x)];
        show(x, on);
        if (!on) dropEmpty(x);
      });
      return;
    }
    var id = iidOf(r), hit;
    if ((hit = t.closest('[data-mb-toggle]'))) {
      var open = hit.getAttribute('aria-expanded') !== 'true';
      rowOpen[id] = open; show(r, open);
      if (!open) dropEmpty(r);
    } else if ((hit = t.closest('[data-mb-prev]'))) {
      var po = hit.getAttribute('aria-expanded') !== 'true';
      if (po) prevOpen[id] = true; else delete prevOpen[id];
      prev(r, po);
    } else if (t.closest('[data-mb-write]')) {
      e.preventDefault();
      write(r);
    } else if (t.closest('[data-mb-end]')) {
      var f = doneOf(r);
      unask(r);
      if (f && f.requestSubmit) f.requestSubmit(); else if (f) f.submit();
    } else if (t.closest('[data-mb-totodo]')) {
      unask(r);
      move(id, 'todo', {keepPin: true});
    } else if ((hit = t.closest('button')) && hit.form && hit.form === doneOf(r) && asks(r)) {
      e.preventDefault();                                   /* 폼을 내지 않는다 — 한 줄을 세운다 */
      ask(r, true);
    }
  });
  /* 글 칸 — Enter 로 남긴다(한글 조합 중·Shift 는 아니다). 끝내기 한 줄의 Esc 는 한 줄을 걷고 「완료」로 돌아간다 */
  document.addEventListener('keydown', function(e){
    var t = e.target;
    if (!t || !t.matches) return;
    if (t.matches('[data-mb-text]') && e.key === 'Enter' && !e.shiftKey && !e.altKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      keep(t);
      return;
    }
    var line = e.key === 'Escape' && !e.defaultPrevented && t.closest ? t.closest('[data-mb-choice]') : null, r = line && rowOf(line);
    if (r) {
      e.preventDefault();
      unask(r);
      var f = doneOf(r), btn = f && f.querySelector('button');
      if (btn) btn.focus({preventScroll: true});
    }
  });
  document.addEventListener('input', function(e){
    var t = e.target;
    if (!t || !t.matches || !t.matches('[data-mb-text]')) return;
    errLine(t, '');
    var sh = t.closest('[data-mb-sheet]'), r = sh ? null : rowOf(t);
    if (sh) sheetDrafts[sh.getAttribute('data-mb-sheet')] = t.value;
    else if (r) drafts[iidOf(r)] = t.value;
    var id = sh ? sh.getAttribute('data-mb-sheet') : r ? iidOf(r) : '';
    if (id) stash(t, id, t.value);
  });

  /* ── 폰 밀기 ── 왼쪽 「완료」(정할 것·기다리는 것은 펴서 한 줄), 오른쪽 정보. 밀어서 한 바깥 영향 동작은 10초 뒤에 보낸다(엔진 `defer`).
     매주 하는 일의 왼쪽은 「이번 차례 끝」 — 이슈를 닫지 않으니 바로 저장하고 되돌리기가 거꾸로 쓴다(web/mineweek.js) */
  function home(r){                                         /* 밀려 나간 행을 제자리로 */
    var EF = window.esqFeel, F = EF && EF.follow ? EF.follow(r, 'x') : null;
    if (!F) { r.style.transform = ''; return; }
    F.to(0).then(function(ok){ if (ok) { r.style.transform = ''; r.style.transition = ''; } });
  }
  function swipeDone(r){
    var S = window.esqSwipe, f = doneOf(r), id = iidOf(r);
    if (!S || !f) return;
    if (asks(r)) {
      home(r);
      rowOpen[id] = true; show(r, true);
      ask(r, false);
      return;
    }
    var data = new URLSearchParams(new FormData(f));
    data.set('end', '완료');
    data.set('was', f.getAttribute('data-wf-was') || '');
    own();                                                 /* 10초 뒤 보낸다 — 창(12초)이 그 보내기와 밀려오는 변경을 덮는다 */
    S.defer(f, {row: r, posts: [{action: f.action, data: data}], text: '#' + id + ' 완료 — {s}초 뒤 닫는다',
                onSent: function(){ own(); again(false); }, onFail: function(){ again(false); }});
  }
  function bindSwipe(){
    var S = window.esqSwipe;
    if (!S || !S.bind) return false;
    S.bind('[data-mine-board]', '[data-nav-item][data-mine-iid]', function(row, dir){
      if (dir === 'r') {
        var href = row.getAttribute('data-go-info');
        return href ? {label: '정보', icon: 'article', cls: 'open', run: function(){ S.leave(); location.assign(href); }} : null;
      }
      if (row.hasAttribute('data-mw-row') && window._mineWeekEnd && row.querySelector('form[data-mw][data-pl=wend]'))
        return {label: '이번 차례 끝', icon: 'check', cls: 'go', run: function(r){ home(r); window._mineWeekEnd(r); }};
      return doneOf(row) ? {label: '완료', icon: 'check', cls: 'go', run: swipeDone} : null;
    });
    return true;
  }

  /* ── 폰 처음 한 번 안내 ── 목록 칸 앞에 선다(목록은 갱신마다 갈리니 그 밖) */
  function hint(){
    if (!PHONE.matches || !board() || document.querySelector('[data-mb-hint]')) return;
    var seen = null;
    try { seen = window.localStorage.getItem(HINT_KEY); } catch (e) { seen = null; }
    if (seen === '1') return;
    var l = document.querySelector('[data-pane=list]'), cols = l && l.parentElement;
    if (!cols || !cols.parentElement) return;
    var h = document.createElement('div'), s = document.createElement('span'), x = document.createElement('button');
    h.className = 'wf-hint'; h.setAttribute('data-mb-hint', ''); h.setAttribute('role', 'note');
    s.textContent = HINT;
    x.type = 'button'; x.setAttribute('data-mb-hint-x', ''); x.textContent = '알았다';
    x.addEventListener('click', function(){
      h.remove();
      try { window.localStorage.setItem(HINT_KEY, '1'); } catch (e) { /* 막힌 저장소 — 이 쪽에서만 숨는다 */ }
    });
    h.appendChild(s); h.appendChild(x);
    cols.parentElement.insertBefore(h, cols);
  }

  window._mineApply = apply;
  window._mineWrite = write;
  window._mineOpen = function(r, on){
    if (!r) return;
    var id = iidOf(r);
    rowOpen[id] = !!on; show(r, !!on);
    if (!on) dropEmpty(r);
  };
  window._mineMove = move;

  apply(document);
  /* 쓰던 글 조각은 셸 번들이라 이 스크립트 뒤에 선다 — 선 뒤에 한 번 더 건다 */
  if (!window.wdKeep) document.addEventListener('DOMContentLoaded', function(){ apply(document); });
  if (!bindSwipe()) document.addEventListener('DOMContentLoaded', bindSwipe);
  hint();
})();
