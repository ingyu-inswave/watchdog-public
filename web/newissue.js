/* 새 이슈 판(이슈 #2344 판 3, 판단 22~30·45, r1 점검 문항 7·22~28) — 서버가 그린 폼 `form#new.ni`(newissue.sheet)를 덧입힌다.
   차례별·만든 순·상태별 세 쪽 끝 인라인. 여는 길: `[data-wd-new]` 누름(도구줄 「새 이슈」·FAB 「새 이슈」 — 같은 쪽이면 이동을 막고
   판), 키 층 `n`(keys.js 가 `window.WdNewIssue.open` 을 부른다), 도착 때 `#new` 해시, 파일을 쪽 어디에 끌어 놓아도(`Files` 가 실린
   끌기만 — 상태별 행 끌기와 겹치지 않게). 보내기는 `fetch` 한 번(`POST /issues/new`, multipart, `fmt=json`)이고 실패하면 판이 파일을
   들고 그 번호로 이어 한다(`/issues/<N>/file`·`/issues/<N>/session`, `fmt=json`). 쓰던 글은 `sessionStorage`(탭 동안).
   JS 가 없으면 폼이 그대로 302 로 간다 — 이 스크립트가 없을 때 판은 `:target`(`#new`)이 세운다(`html.ni-js` 가 그 규칙을 끈다).
   주소는 폼 `action`(경로 접두를 품는다)에서 접두 `B` 를 읽어 만든다. 서버가 주는 `talk`·`loc`·`home` 은 접두 없는 앱 경로다.
   저장소 화면(`/repos?new=…`, 이슈 #20028)은 같은 폼에 글과 저장소를 채워 싣는다(`data-ni-preset`). 그때는 ① 쓰던 글을 그 판만의 이름으로
   두고 ② 닫으면 저장소 화면으로 가고(`data-ni-home`) ③ 담기를 마치면 답의 `home` 으로 간다. `data-ni-pc` 면 「담기만」 하나다. */
(function(){
  'use strict';
  var W = window;
  /* ── DOM 없는 순수 조각 — tests/test_newissue_2344.py 가 node 로 잰다 ── */
  /* 이름 가운데 줄임(판단 45) — 끝 keep 자(기본 18)는 늘 보인다. [앞, 끝] 을 주고 앞쪽만 말줄임이 먹는다 */
  function midName(n, keep){
    n = String(n == null ? '' : n); keep = keep || 18;
    var k = Math.max(0, n.length - keep);
    return [n.slice(0, k), n.slice(k)];
  }
  /* 「301 KB」·「1.5 MB」(시안 fsize) */
  function sizeLabel(b){
    b = +b || 0;
    return b >= 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB';
  }
  /* 한도 글자 — 상수가 MB 배수라 「200MB」 */
  function mbLabel(b){ var m = b / 1048576; return (m === Math.floor(m) ? m : m.toFixed(1)) + 'MB'; }
  /* 넣는 순간 재는 한도(문항 25) — sizes 는 파일 크기 목록. 파일 하나가 maxFile 을 넘으면 그 줄 사유(보내지 않는다), 나머지의 합이
     maxTotal 을 넘거나 수가 maxN 을 넘으면 주 단추 위 한 줄(단추 꺼짐). → {errs, total, over, count} */
  function limits(sizes, maxFile, maxTotal, maxN){
    var errs = [], total = 0, n = 0;
    for (var i = 0; i < sizes.length; i++) {
      if (sizes[i] > maxFile) { errs.push(mbLabel(maxFile) + ' 넘음'); continue; }
      errs.push(''); total += sizes[i]; n++;
    }
    var over = total > maxTotal ? '한 번에 ' + mbLabel(maxTotal) + '까지 — ' + Math.max(1, Math.ceil((total - maxTotal) / 1048576)) + ' MB 넘음' : '';
    var count = n > maxN ? '한 번에 ' + maxN + '개까지 — ' + (n - maxN) + '개 넘음' : '';
    return {errs: errs, total: total, over: over, count: count};
  }
  /* 첫 줄 = 제목(inbox._split 과 같은 규칙 — 앞뒤 빈 줄을 걷고 첫 줄) */
  function titleOf(text){
    var t = String(text == null ? '' : text).replace(/\r\n?/g, '\n').trim();
    return t ? t.split('\n')[0].trim() : '';
  }
  /* 실패 알림 글(판단 28) — 띄우기를 바랐으면 「세션은 아직 띄우지 않았다」 */
  function failText(iid, failed, launch){
    var names = failed.map(function(f){ return f.name + ': ' + f.why; }).join('; ');
    return '#' + iid + (launch ? ' 은 담겼고 세션은 아직 띄우지 않았다. ' : ' 은 담겼다. ') +
      '파일 ' + failed.length + '개를 올리지 못했다 — ' + names;
  }
  /* 쓰던 글·첨부 수의 열쇠 — 채워 온 판은 어느 저장소의 무엇이고 무슨 글로 왔나까지 이름이다. 이슈 화면의 글과 안 섞이고, 서버가 만든
     글이 달라지면 옛 글을 되살리지 않는다 */
  function draftKeys(preset, filled){
    var tail = preset == null ? '' : ':' + preset + ':' + filled;
    return ['wd-new-draft' + tail, 'wd-new-files' + tail];
  }
  W.WdNewIssuePure = {midName: midName, sizeLabel: sizeLabel, mbLabel: mbLabel, limits: limits, titleOf: titleOf, failText: failText,
                      draftKeys: draftKeys};

  var doc = W.document;
  var F = doc && doc.getElementById ? doc.getElementById('new') : null;
  if (!F || !F.classList || !F.classList.contains('ni') || !W.fetch || !W.FormData) return;
  var root = doc.documentElement;
  root.classList.add('ni-js');
  var B = (F.getAttribute('action') || '').replace(/\/issues\/new$/, '');
  var $ = function(s){ return F.querySelector(s); };
  var T = $('textarea[name=text]'), hintT = $('[data-ni-title]'), nEl = $('[data-ni-n]'), list = $('[data-ni-files]');
  var lost = $('[data-ni-lost]'), pick = $('[data-ni-pick]'), drop = $('[data-ni-drop]'), steps = $('[data-ni-steps]');
  var alertBox = $('[data-ni-alert]'), bt = $('[data-ni-bt]'), fold = $('.ni-fold');
  var MAXF = +F.getAttribute('data-max-file'), MAXT = +F.getAttribute('data-max-total'), MAXN = +F.getAttribute('data-max-n');
  var NOTE_MAX = +F.getAttribute('data-note-max') || 200;
  var PRE = F.getAttribute('data-ni-preset'), preset = PRE !== null, PC = F.hasAttribute('data-ni-pc');
  var KEYS = draftKeys(PRE, T.defaultValue), KD = KEYS[0], KF = KEYS[1], KT = 'wd-new-toast';
  /* 접이 둘은 JS 쪽에서 누름 단추로 — 폼의 첫 submit 단추가 되면 Ctrl+Enter·암묵 제출이 「다듬어 담기」를 누른다 */
  F.querySelectorAll('.ni-fb button').forEach(function(b){ b.type = 'button'; });
  var files = [];          /* {f, name, size, url, note, up, why} — up: 올림, why: 서버가 못 올린 사유 */
  var mode = 'edit';       /* edit · sending · fail(첨부 실패 — 이슈 있음) · lfail(띄우기 실패) · net(답 없음) */
  var want = '', iid = 0, opened = false, lastAct = '', home = '';      /* home: 담긴 뒤 돌아갈 저장소 화면(첨부를 이어 올린 뒤에도 쓴다) */

  function ss(k, v){ try { if (v === undefined) return W.sessionStorage.getItem(k); if (v === null) W.sessionStorage.removeItem(k); else W.sessionStorage.setItem(k, v); } catch (e) {} return null; }
  function esc(s){ return String(s).replace(/[&<>"']/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function ic(n, cls){ return '<span class="msr' + (cls ? ' ' + cls : '') + '" aria-hidden="true">' + n + '</span>'; }
  function token(){ var t = F.querySelector('input[name=token]'); return t ? t.value : ''; }
  function back(){ var t = F.querySelector('input[name=back]'); return t ? t.value : ''; }

  /* ── 그리기 ── */
  function draw(){
    var lim = limits(files.map(function(x){ return x.size; }), MAXF, MAXT, MAXN), title = titleOf(T.value);
    nEl.textContent = files.length;
    list.innerHTML = files.map(function(x, k){
      var nm = midName(x.name), err = lim.errs[k] ? '올리지 못했다 — ' + lim.errs[k] : x.why ? '올리지 못했다 — ' + x.why : '';
      return '<div class="ni-row"><span class="ni-th">' + (x.url ? '<img alt="" src="' + esc(x.url) + '">' : ic('attach_file')) + '</span>' +
        '<span class="ni-fx"><span class="ni-fn" title="' + esc(x.name) + '"><span class="h">' + esc(nm[0]) + '</span><span class="t">' + esc(nm[1]) + '</span></span>' +
        '<span class="ni-fs' + (err ? ' dng' : '') + '">' + (k + 1) + '/' + files.length + ' · ' + (err ? esc(err) : sizeLabel(x.size) + (x.up ? ' · 올림' : '')) + '</span>' +
        (x.up ? '' : '<input class="ni-note" type="text" data-ni-note="' + k + '" value="' + esc(x.note || '') + '" maxlength="' + NOTE_MAX +
          '" placeholder="설명 한 줄 — 넣지 않아도 된다" aria-label="' + esc(x.name) + ' 설명">') + '</span>' +
        (mode === 'sending' || x.up ? '' : '<button class="ni-ib" type="button" data-ni-rm="' + k + '" aria-label="' + esc(x.name) +
          ' 빼기" title="첨부에서 빼기">' + ic('remove') + '</button>') + '</div>';
    }).join('');
    hintT.textContent = title ? '제목: ' + title.slice(0, 60) : '첫 줄(제목)을 적어야 담을 수 있다';
    var block = lim.over || lim.count;
    var msg = alertBox.getAttribute('data-msg') || '';
    if (!msg && block) msg = block;
    alertBox.hidden = !msg;
    alertBox.innerHTML = msg ? ic('warning') + '<span>' + esc(msg) + '</span>' : '';
    var busy = mode === 'sending';
    if (mode === 'fail') {
      bt.innerHTML = '<button class="ni-btn" type="button" data-ni-act="skipfail">' + (want === 'launch' ? '파일 빼고 세션 시작' : want === 'refine' ? '파일 빼고 다듬어 담기' : '파일 빼고 끝내기') +
        '</button><button class="ni-btn pri" type="button" data-ni-act="retry">' + ic('refresh') + '다시 올리기</button>';
    } else if (mode === 'lfail') {
      bt.innerHTML = '<a class="ni-btn pri" data-ni-open-issue href="' + esc(B + alertBox.getAttribute('data-loc')) + '">이슈 열기</a>';
    } else if (mode === 'net') {
      bt.innerHTML = '<button class="ni-btn pri" type="button" data-ni-act="resend">' + ic('refresh') + '다시 보내기</button>';
    } else if (PC) {
      bt.innerHTML = '<button class="ni-btn pri" type="submit" data-ni-act="save">담기만</button>';
    } else {
      /* 제출 단추는 주 단추 하나 — 글 칸 Ctrl+Enter(keys.js 가 폼의 첫 submit 단추를 누른다)가 「담고 세션 시작」이다 */
      bt.innerHTML = '<button class="ni-btn" type="button" data-ni-act="save">담기만</button>' +
        '<button class="ni-btn pri" type="submit" name="launch" value="1" data-ni-act="launch">' + ic('play_arrow') + '담고 세션 시작</button>';
    }
    /* 파일 하나가 200MB 를 넘으면 그 줄만 빨강이고 보내지 않는다(문항 25) — 단추를 끄는 것은 합·개수 상한뿐 */
    var off = busy || (mode === 'edit' && (!title || !!block));
    bt.querySelectorAll('button').forEach(function(b){ b.disabled = off || (busy && true); });
    F.querySelectorAll('.ni-fb button').forEach(function(b){ b.disabled = busy || mode !== 'edit'; });
    pick.disabled = busy || mode === 'lfail';
    F.setAttribute('aria-busy', busy ? 'true' : 'false');
    if (lost) { var n = +(ss(KF) || 0); lost.hidden = !(n && !files.length && mode === 'edit'); lost.textContent = (preset ? '앞서' : '새로 고침 전에') + ' 넣었던 첨부 ' + n + '개는 다시 넣는다'; }
  }
  function say(msg, loc){
    if (msg) alertBox.setAttribute('data-msg', msg); else alertBox.removeAttribute('data-msg');
    if (loc) alertBox.setAttribute('data-loc', loc); else alertBox.removeAttribute('data-loc');
  }
  function drawSteps(list2){
    if (!list2) { steps.hidden = true; steps.innerHTML = ''; return; }
    steps.hidden = false;
    steps.innerHTML = list2.map(function(s){
      var icn = s[1] === 1 ? ic('check', 'ni-ok') : s[1] === -1 ? ic('warning', 'ni-dng') : ic('hourglass_top', 'ni-mut');
      return '<li>' + icn + esc(s[0]) + '</li>';
    }).join('');
  }

  /* ── 열고 닫기 ── */
  function setHash(on){
    if (!W.history || !W.history.replaceState) return;
    var bare = W.location.pathname + W.location.search;
    if (on && W.location.hash !== '#new') W.history.replaceState(null, '', bare + '#new');
    if (!on && W.location.hash === '#new') W.history.replaceState(null, '', bare);
  }
  var opener = null;            /* 판을 연 자리 — 닫으면 그리로 포커스를 돌린다(이슈 #20292 닫은 뒤 포커스) */
  function open(){
    var fab = doc.getElementById('fabtog'); if (fab) fab.checked = false;
    if (!opened) {
      opener = doc.activeElement;
      opened = true; F.classList.add('on'); root.classList.add('ni-open');
      var d = preset || !T.value ? ss(KD) : ''; if (d) T.value = d;
      draw();
    }
    setHash(true);
    setTimeout(function(){ try { T.focus(); } catch (e) {} }, 0);
  }
  function close(){
    if (!opened) return;
    if (preset) {                 /* 쪽을 떠난다 — 보내는 중이면 끊기므로 안 닫고, 이미 담겼으면 그 알림이 서는 주소로 간다 */
      if (mode !== 'sending') W.location.replace(home ? B + home : F.getAttribute('data-ni-home'));
      return;
    }
    opened = false; F.classList.remove('on'); root.classList.remove('ni-open'); setHash(false);
    if (mode === 'lfail' || mode === 'net') { mode = 'edit'; say(''); drawSteps(null); draw(); }
    /* 대신 갈 자리 — 보이는 「새 이슈」 단추(데스크톱 도구줄). 폰은 그것이 숨고 FAB 메뉴 단추도 닫히면 숨으니 FAB 본체로 */
    var seen = function(sel){ return [].filter.call(doc.querySelectorAll(sel), function(x){
      return x.getClientRects().length && getComputedStyle(x).visibility !== 'hidden'; })[0] || null; };
    var fb = seen('[data-wd-new]') || seen('label.fabmain');
    if (W._kb0) W._kb0.giveBack(F, opener, fb); else if (fb) try { fb.focus(); } catch (e) {}
    opener = null;
  }
  function clearDraft(){
    files.forEach(function(x){ if (x.url) try { URL.revokeObjectURL(x.url); } catch (e) {} });
    files = []; T.value = ''; iid = 0; want = ''; mode = 'edit'; say(''); drawSteps(null);
    ss(KD, null); ss(KF, null);
    /* 프로젝트 체크도 푼다 — 남으면 다음 이슈가 말없이 팀 이슈가 된다(서버에 지우기가 없다) */
    Array.prototype.forEach.call(F.querySelectorAll('input[name="project"]'), function(c){ c.checked = false; });
    var pf = F.querySelector('[data-ni-projects]'); if (pf) pf.open = false;
  }

  /* ── 첨부 ── */
  function addFiles(fl){
    if (mode === 'sending' || mode === 'lfail') return;
    for (var i = 0; i < fl.length; i++) {
      var f = fl[i];
      files.push({f: f, name: f.name || '붙여넣은 그림.png', size: f.size, note: '', up: false, why: '',
                  url: /^image\//.test(f.type || '') && W.URL && URL.createObjectURL ? URL.createObjectURL(f) : ''});
    }
    ss(KF, String(files.length));
    draw();
  }

  /* ── 보내기 ── */
  function post(url, body){
    return W.fetch(url, {method: 'POST', body: body, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
      .then(function(r){
        /* 4xx 는 아무것도 안 만든 거절이다 — 본문이 JSON 이 아니어도(400 HTML) 「답 없음」으로 접지 않는다 */
        return r.json().catch(function(){ if (r.status >= 400 && r.status < 500) return {ok: false, why: '담지 못했다 — 서버가 거절했다(' + r.status + ')'}; throw new Error(r.status); })
          .then(function(j){ if (j && !j.why && j.error) j.why = j.error; return j; });
      });
  }
  function finishSaved(r){
    var t = r.title || titleOf(T.value);
    clearDraft();
    if (home) { W.location.replace(B + home); return; }      /* 알림은 그 화면이 주소의 `added` 로 낸다 */
    close();
    ss(KT, JSON.stringify({text: '#' + r.issue + ' 「' + t.slice(0, 40) + '」 을 담았다 — 보기', href: B + '/issues/' + r.issue}));
    /* 목록을 새로 받는다 — 쪽을 다시 읽고 알림은 다음 쪽이 띄운다(새 이슈는 차례별 대기·만든 순 맨 위, 판단 30) */
    W.location.replace(W.location.pathname + W.location.search);
  }
  function launched(r){
    clearDraft(); ss(KT, null);
    if (preset) W.location.replace(B + r.talk);      /* 대화에서 뒤로 가면 같은 글이 채워진 판이 아니라 저장소 화면이다 */
    else W.location.href = B + r.talk;
  }
  function launchFail(r){
    /* 이슈는 이미 담겼다 — 쓰던 글·첨부를 비운다. 남겨 두면 판을 닫았다 다시 열고 「담기만」을 눌러 같은 이슈가
       또 생겼다(머지 전 리뷰 Important 1). clearDraft 가 mode 를 edit 로 되돌리므로 그 뒤에 lfail 로 둔다 */
    var loc = r.loc || /*app*/'/issues/' + r.issue;
    clearDraft(); mode = 'lfail';
    say('#' + r.issue + ' 은 담겼고 세션을 띄우지 못했다 — ' + (r.why || '사유 모름'), loc);
    draw();
  }
  function after(r){
    /* 첨부가 다 오른 뒤의 끝 — 띄우기면 세션, 다듬어 담기면 재해석, 나머지는 끝 */
    if (want === 'launch') {
      var u = new URLSearchParams(); u.set('token', token()); u.set('fmt', 'json'); u.set('back', back());
      return W.fetch(B + '/issues/' + iid + '/session', {method: 'POST', body: u, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
        .then(function(x){ return x.json(); }).then(function(s){
          if (s.launched) launched(s); else launchFail({issue: iid, why: s.why, loc: s.loc});
        }, function(){
          /* 답이 없다 — 이슈는 이미 있다. 다시 보내면 둘째 세션이 뜰 수 있어 이슈로 보낸다 */
          launchFail({issue: iid, why: '답을 받지 못했다 — 세션이 떴는지 이슈에서 확인한다'});
        });
    }
    if (want === 'refine') {
      var v = new URLSearchParams(); v.set('token', token()); v.set('back', back());
      return W.fetch(B + '/issues/' + iid + '/reinterpret', {method: 'POST', body: v, credentials: 'same-origin'})
        .then(function(){ finishSaved(r); }, function(){ finishSaved(r); });
    }
    finishSaved(r);
  }
  function applyUpload(sent, ans){
    /* 답의 이름으로 보낸 줄을 짚는다 — 같은 이름이 둘이면 앞에서부터 */
    var used = [];
    function take(name){ for (var i = 0; i < sent.length; i++) if (used.indexOf(i) < 0 && sent[i].name === name) { used.push(i); return sent[i]; } return null; }
    (ans.uploaded || []).forEach(function(n){ var x = take(n); if (x) { x.up = true; x.why = ''; } });
    (ans.failed || []).forEach(function(f){ var x = take(f.name); if (x) x.why = f.why; });
  }
  function failState(){
    mode = 'fail'; ss(KD, null); ss(KF, null);   /* 이슈가 생겼다 — 새로 고침 뒤 같은 글로 또 담지 않게 */
    var bad = files.filter(function(x){ return x.why; }).map(function(x){ return {name: x.name, why: x.why}; });
    say(failText(iid, bad, want === 'launch'));
    draw();
  }
  function stepList(n, launch){
    var s = [['이슈 담기', 0]];
    if (n) s.push(['파일 ' + n + '개 올리기', 0]);
    if (launch) s.push(['세션 띄우기', 0]);
    return s;
  }
  function netFail(){
    mode = 'net'; say('보내지 못했다 — 담겼는지 모른다. 이슈 목록에서 확인한 뒤 다시 보낸다'); drawSteps(null); draw();
  }
  function send(a){
    want = a; lastAct = a; mode = 'sending'; say('');
    var fd = new FormData();
    fd.append('token', token()); fd.append('back', back()); fd.append('fmt', 'json'); fd.append('text', T.value);
    if (a === 'launch') fd.append('launch', '1');
    if (a === 'refine') fd.append('refine', '1');
    if (a === 'toclaude') fd.append('to_claude', '1');
    // 묶을 프로젝트(이슈 #2294 판 C — 합류한 콘솔에만 칸이 선다). 고른 것만 싣는다.
    Array.prototype.forEach.call(F.querySelectorAll('input[name="project"]:checked'), function(c){ fd.append('project', c.value); });
    /* 저장소 화면에서 연 판의 칸 — 저장소는 고른 라디오이거나 숨은 칸이다 */
    Array.prototype.forEach.call(F.querySelectorAll('input[name=repo]:checked:not(:disabled),input[type=hidden][name=repo],input[name=home],input[name=home_key]'),
      function(c){ fd.append(c.name, c.value); });
    files.forEach(function(x){ fd.append('files', x.f, x.name); fd.append('note', x.note || ''); });
    var st = stepList(files.length, a === 'launch');
    drawSteps(st); draw();
    post(F.getAttribute('action'), fd).then(function(r){
      if (!r || !r.issue) { mode = 'edit'; drawSteps(null); say((r && r.why) || '담지 못했다'); draw(); return; }
      iid = r.issue; home = r.home || ''; st[0][1] = 1;
      /* 채운 글은 주소의 이름에서 다시 나온다 — 담긴 뒤 새로 고치거나 뒤로 와도 같은 판이 또 서지 않게 쿼리를 뗀다. `home` 을 그대로 넣으면
         닫을 때의 이동이 같은 주소가 되어 쪽을 다시 받지 않는다 */
      if (home) W.history.replaceState(null, '', F.getAttribute('data-ni-home').split('#')[0]);
      applyUpload(files, r);
      if (files.length) st[1][1] = (r.failed || []).length ? -1 : 1;
      if ((r.failed || []).length) { drawSteps(st); failState(); return; }
      if (a === 'launch') {
        st[st.length - 1][1] = r.launched ? 1 : -1; drawSteps(st);
        if (r.launched) launched(r); else launchFail(r);
        return;
      }
      drawSteps(st);
      finishSaved(r);          /* 다듬어 담기는 서버가 첨부를 올린 뒤 다듬는 세션을 이미 띄웠다 */
    }, netFail);
  }
  function retry(){
    var todo = files.filter(function(x){ return !x.up; });
    if (!todo.length) { mode = 'sending'; draw(); after({issue: iid, title: titleOf(T.value)}); return; }
    mode = 'sending'; say('');
    var fd = new FormData();
    fd.append('token', token()); fd.append('fmt', 'json');
    todo.forEach(function(x){ x.why = ''; fd.append('file', x.f, x.name); fd.append('note', x.note || ''); });
    var st = [['이슈 #' + iid + ' 담기', 1], ['파일 ' + todo.length + '개 올리기', 0]].concat(want === 'launch' ? [['세션 띄우기', 0]] : []);
    drawSteps(st); draw();
    post(B + '/issues/' + iid + '/file', fd).then(function(r){
      applyUpload(todo, r);
      if (!r.ok) {
        if (!(r.failed || []).length) todo.forEach(function(x){ if (!x.up) x.why = r.why || '올리지 못했다'; });
        st[1][1] = -1; drawSteps(st); failState(); return;
      }
      st[1][1] = 1; drawSteps(st);
      after({issue: iid, title: titleOf(T.value)});
    }, function(){ st[1][1] = -1; drawSteps(st); todo.forEach(function(x){ if (!x.up) x.why = '보내지 못했다'; }); failState(); });
  }
  function skipFail(){
    files = files.filter(function(x){ return x.up; });
    ss(KF, String(files.length));
    mode = 'sending'; say(''); draw();
    after({issue: iid, title: titleOf(T.value)});
  }
  function act(a){
    if (mode === 'sending') return;
    if (a === 'retry') { retry(); return; }
    if (a === 'skipfail') { skipFail(); return; }
    if (a === 'resend') { mode = 'edit'; send(lastAct || 'save'); return; }
    if (mode !== 'edit') return;
    if (!titleOf(T.value)) { say('첫 줄(제목)을 먼저 적는다'); draw(); say(''); try { T.focus(); } catch (e) {} return; }
    var lim = limits(files.map(function(x){ return x.size; }), MAXF, MAXT, MAXN);
    if (lim.over || lim.count) { draw(); return; }
    /* 200MB 넘는 줄은 판에서 뺀다 — 넣는 순간 「올리지 못했다」로 보였고 보내지 않는다 */
    files = files.filter(function(x, k){ return !lim.errs[k]; });
    ss(KF, String(files.length));
    send(a);
  }

  /* ── 사건 ── */
  F.addEventListener('submit', function(e){
    e.preventDefault();
    var s = e.submitter;
    act(s && s.getAttribute('data-ni-act') || 'save');
  });
  F.addEventListener('click', function(e){
    var t = e.target;
    if (t.closest('[data-ni-close]')) { e.preventDefault(); close(); return; }
    var rm = t.closest('[data-ni-rm]');
    if (rm) { var k = +rm.getAttribute('data-ni-rm'), x = files[k]; if (x && x.url) try { URL.revokeObjectURL(x.url); } catch (er) {} files.splice(k, 1); ss(KF, String(files.length)); draw(); return; }
    var b = t.closest('button[type=button][data-ni-act]');
    if (b) { e.preventDefault(); act(b.getAttribute('data-ni-act')); }
  });
  var scrim = doc.querySelector('.ni-scrim');
  if (scrim) scrim.addEventListener('click', function(e){ e.preventDefault(); close(); });
  F.addEventListener('input', function(e){
    var t = e.target;
    if (t === T) { ss(KD, T.value); if (mode === 'edit') say(''); draw(); return; }
    if (t.hasAttribute && t.hasAttribute('data-ni-note')) { var x = files[+t.getAttribute('data-ni-note')]; if (x) x.note = t.value; }
  });
  F.addEventListener('keydown', function(e){
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
    /* 설명 칸의 Enter 는 폼 기본 단추(접이 「다듬어 담기」)를 누르는 암묵 제출이다 — 막는다 */
    if (e.key === 'Enter' && e.target && e.target.hasAttribute && e.target.hasAttribute('data-ni-note')) e.preventDefault();
  });
  pick.addEventListener('change', function(){ addFiles(pick.files); pick.value = ''; });
  F.addEventListener('paste', function(e){
    var fs = (e.clipboardData && e.clipboardData.files) || [];
    if (!fs.length) return;
    /* 글도 함께 든 클립보드(Excel 셀·Word)는 글을 기본 붙여넣기에 맡기고 그림은 넣지 않는다 — web/sessionchat.js 와 같은 가드
       (머지 전 리뷰 Important 2) */
    if (e.clipboardData.getData && e.clipboardData.getData('text/plain')) return;
    e.preventDefault(); addFiles(fs);
  });
  function hasFiles(e){ var t = e.dataTransfer && e.dataTransfer.types; return !!t && Array.prototype.indexOf.call(t, 'Files') >= 0; }
  doc.addEventListener('dragover', function(e){
    if (!hasFiles(e)) return;
    e.preventDefault();
    if (!opened) open();
    drop.classList.add('on');
  });
  doc.addEventListener('dragleave', function(e){ if (e.target === drop || !e.relatedTarget) drop.classList.remove('on'); });
  doc.addEventListener('drop', function(e){
    if (!hasFiles(e)) return;
    e.preventDefault(); drop.classList.remove('on');
    addFiles(e.dataTransfer.files);
  });
  doc.addEventListener('click', function(e){
    if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest('[data-wd-new]');
    if (!a) return;
    e.preventDefault(); open();
  });
  doc.addEventListener('keydown', function(e){
    /* 겹친 층 Esc(이슈 #20292) — 앞 층이 받았으면 비키고, 받으면 막아 키 층이 비키게 한다 */
    if (opened && e.key === 'Escape' && (e.target === doc.body || !e.target)
        && (W._kb0 ? W._kb0.takeEsc(e) : !e.defaultPrevented && (e.preventDefault(), true))) close();
  });
  W.addEventListener('hashchange', function(){ if (W.location.hash === '#new') open(); });

  /* 저장소를 바꾸면 접이 머리를 그 저장소의 띄우기 줄(`template`, `repo_pick.fold`)로 갈아 끼운다 — `web/inbox.js` 와 같은 꼴. 새로 고치면
     브라우저가 고른 행을 되살린 뒤(`pageshow`) 다시 정한다 */
  var rf = F.querySelector('.rk-fold');
  /* 팀 안내 줄(`[data-ni-team]` — 접이 밖, 팀 이슈가 되는 줄의 키들)은 그 줄이 골라졌을 때만 보인다(이슈 #20179 판 5 작업 5) */
  var tn = F.querySelector('[data-ni-team]');
  function repoLine(){
    var on = rf.querySelector('input[name=repo]:checked:not(:disabled)'); if (!on) return;
    if (tn) tn.hidden = (' ' + tn.getAttribute('data-ni-team') + ' ').indexOf(' ' + on.value + ' ') < 0;
    Array.prototype.forEach.call(rf.querySelectorAll('template[data-ib-line]'), function(t){
      if (t.getAttribute('data-ib-line') === on.value) rf.querySelector('summary').replaceChildren(t.content.cloneNode(true));
    });
  }
  if (rf) { rf.addEventListener('change', repoLine); W.addEventListener('pageshow', function(){ setTimeout(repoLine, 0); }); }
  /* 보는 저장소를 이 화면에서 바꾸면(`wd:scope`, web/scope.js) 닫혀 있는 판의 저장소 줄도 그 범위로 다시 고른다 — 서버 `scope_pick` 과 같은
     규칙: 저장소·「저장소 없음」은 그 줄(잠긴 줄이면 「안 정함」), 「전체」·「안 정함」은 「안 정함」 줄. 열린 판은 사람이 고르는 중이라 두지 않는다 */
  if (rf) doc.addEventListener('wd:scope', function(e){
    if (opened) return;
    var w = (e.detail && e.detail.word) || '', key = (w === 'all' || w === 'undecided') ? '' : w;
    var to = key && rf.querySelector('input[name=repo][value="' + key.replace(/"/g, '') + '"]:not(:disabled)');
    to = to || rf.querySelector('input[name=repo][value=""]');
    if (to) { to.checked = true; repoLine(); }
  });

  W.WdNewIssue = {open: open, close: close, isOpen: function(){ return opened; }};

  /* 다음 쪽 알림(「담기만」 뒤 쪽을 다시 읽었다) — 셸 토스트 꼴(ui.toast) */
  var toast = ss(KT);
  if (toast) {
    ss(KT, null);
    try {
      var o = JSON.parse(toast), el = doc.createElement('div');
      el.className = 'toast';
      el.innerHTML = '<a href="' + esc(o.href) + '">' + esc(o.text) + '</a>';
      doc.body.appendChild(el);
      setTimeout(function(){ if (el.parentNode) el.parentNode.removeChild(el); }, 4000);
    } catch (e) {}
  }
  /* 문서를 읽는 중에 열면 글 칸이 포커스를 잃는다(이슈 #20136) — 브라우저가 읽기를 마치며 주소 조각 `#new` 로 가는데, 폼은 포커스를 못 받아
     그때 포커스가 있던 칸을 푼다. 사람이 누르지 않았는데 풀린 칸에 한 번 돌려준다. 그 사이 사람이 다른 칸으로 옮겼으면 그 칸이 돌려받고,
     빈 자리를 눌러 푼 것은 그대로 둔다. */
  function keepFocus(){
    var hand = false;
    /* 누름이 포커스를 옮기는 것은 mousedown 바로 뒤다(터치 탭도 같고, 터치 스크롤에는 안 온다) */
    function down(){ hand = true; setTimeout(function(){ hand = false; }, 0); }
    function out(e){
      if (hand || e.relatedTarget || !opened || doc.activeElement !== doc.body) return;      /* 창을 떠난 것이면 activeElement 가 그대로다 */
      stop(); try { e.target.focus({preventScroll: true}); } catch (er) {}      /* 미루지 않는다 — 풀린 사이에 친 글자가 사라진다 */
    }
    function stop(){ doc.removeEventListener('mousedown', down, true); doc.removeEventListener('focusout', out); }
    doc.addEventListener('mousedown', down, true); doc.addEventListener('focusout', out);
    /* 조각 이동은 load 바로 앞이나 그다음 그리기에 온다 — 두 번 그린 뒤 듣기를 끝낸다 */
    W.addEventListener('load', function(){ W.requestAnimationFrame(function(){ W.requestAnimationFrame(function(){ setTimeout(stop, 0); }); }); });
  }
  if (preset || W.location.hash === '#new') { if (doc.readyState !== 'complete') keepFocus(); open(); } else draw();
})();
