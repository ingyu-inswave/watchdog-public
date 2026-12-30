/* 새 이슈 창 속(이슈 #20485 판 2 3-1, 설계서 specs/2026-12-18-newissue-popup-design.md 5·9·10·12·13절) — 창 틀(web/secwin.js 의 새 이슈 종류)이
   처음 열 때 따로 자산으로 한 번 싣는다(`window.wdNewIssueUrl`). 창 틀이 `WdNewIssue.attach(자리, 환경)` 을 부르면 폼 조각
   `GET /issues/new?frag=1`(서버 `newissue.frag`)을 받아 붙이고 덧입힌다 — 첨부 줄·붙여넣기·차례 줄·한 번 보내기와 실패 이어 하기·쓰던 글·
   담은 뒤 두 줄 알림. 보내기는 `fetch` 한 번(`POST /issues/new`, multipart, `fmt=json`)이고 실패하면 창이 파일을 들고 그 번호로 이어 한다
   (`/issues/<N>/file`·`/issues/<N>/session`, `fmt=json`). 쓰던 글과 그에 딸린 것(첨부 수, 보던 화면,
   「담겼는지 모른다」)은 `wdNewDraft`(web/newdraft.js — 이 기기에 14일), 「방금 담음」만 `sessionStorage` 다.
   상태 일곱(설계서 9절): 받는 중(loading)·못 받음(loaderr)·쓰는 중(edit)·보내는 중(sending)·첨부 실패(fail)·띄우기 실패(lfail)·답 없음(net).
   「채운 단추」는 그 상태에서 Ctrl+Enter 가 누르는 단추다 — 폼의 `type=submit` 이 그것 하나다. 창 밖 키·누름·놓기·여닫기는 창 틀 몫이다.
   주소는 폼 `action`(경로 접두를 품는다)에서 접두 `B` 를 읽어 만든다. 서버가 주는 `talk`·`loc`·`home` 은 접두 없는 앱 경로다.
   저장소 화면의 채운 조각(`data-ni-preset`)은 ① 쓰던 글을 그 조각만의 이름으로 두고(일반 글은 제 열쇠에 남는다) ② 담기를 마치면 그 화면이 아직
   저장소 화면일 때만 답의 `home` 으로 다시 받는다. `data-ni-pc` 면 「담기만」 하나다. JS 없는 길(쪽 폼과 `:target`)은 서버 몫이다.
   정리한 글로 채운 조각(숨은 칸 `seed`, 이슈 #20856)은 다듬어 담지 않고, 여럿이면 「따로 만들기」(`data-ni-each`)가 같은 창을 하나씩 다시 채운다 —
   남은 것(`data-ni-then`)이 있으면 담은 뒤 닫지도 옮기지도 않고 다음 것을 받는다. 실패하면 그 자리에 서고, 창을 닫으면 나머지는 만들지 않는다. */
(function(){
  'use strict';
  var W = window, ND = W.wdNewDraft;
  /* ── DOM 없는 순수 조각 — tests/test_newissue_2344.py·tests/test_newissue_win_js.py 가 node 로 잰다 ── */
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
  /* 창의 첨부 실패 바닥 알림(설계서 9절) — 파일 이름은 첨부 줄만 적는다. 같은 실패를 두 번 말하지 않는다 */
  function failShort(iid, want){
    return '#' + iid + (want === 'launch' || want === 'refine' ? ' 은 담겼고 세션은 아직 띄우지 않았다' : ' 은 담겼다 — 못 올린 파일은 위 첨부 줄에 있다');
  }
  /* 쓰던 글·첨부 수의 열쇠 — 채워 온 판은 어느 저장소의 무엇이고 무슨 글로 왔나까지 이름이다. 이슈 화면의 글과 안 섞이고, 서버가 만든
     글이 달라지면 옛 글을 되살리지 않는다 */
  function draftKeys(preset, filled){
    var tail = preset == null ? '' : ':' + preset + ':' + filled;
    return [ND.TEXT + tail, ND.FILES + tail];
  }
  /* 담은 뒤 두 줄 알림(설계서 10절) — 첫 줄은 무엇을 담았나(제목만 40자에서 자른다), 둘째 줄은 세션 결과이고 자르지 않는다.
     `kind` 는 save·launch·waiting(API 자리를 기다린다)·refine·toclaude·failclose. `r` 은 답({issue, title, talk}), `n` 은 올린 첨부 수(실패 닫기면 못 올린 수),
     `where` 는 보던 화면을 적었나, `now` 는 띄우기 기본값 글(「opus · high」), `agent` 는 화면이 부르는 주체 이름(기본 「클로드」) → {head, line, href, label} */
  function doneLines(kind, r, n, where, now, agent){
    var t = String(r && r.title || ''), iid = r && r.issue, head = '#' + iid + ' 「' + (t.length > 40 ? t.slice(0, 40) + '…' : t) + '」';
    var open = /*app*/'/issues/' + iid;
    if (kind === 'launch') return {head: head, line: '세션을 띄웠다 — 띄우기 기본값(' + (now || '설정값') + ')', href: r.talk || open, label: '대화 열기'};
    if (kind === 'waiting') return {head: head, line: '담았다 · API 자리가 나면 세션을 띄운다', href: open, label: '이슈 열기'};
    if (kind === 'refine') return {head: head, line: '담았다 · 다듬는 세션이 돈다. 다 다듬으면 원 이슈는 닫히고 새 이슈가 선다', href: open, label: '열기'};
    if (kind === 'toclaude') {
      var w = agent || '클로드', c = w.charCodeAt(w.length - 1) - 0xAC00;
      var josa = (c >= 0 && c < 11172 && c % 28) ? '으로' : '로';
      return {head: head, line: '담았다 · 처리 주체를 ' + w + josa + ' 맡겼다', href: open, label: '열기'};
    }
    if (kind === 'failclose') return {head: head, line: '담겼다 — 파일 ' + n + '개는 못 올렸고 세션은 띄우지 않았다', href: open, label: '이슈 열기'};
    return {head: head, line: '담았다 · 세션은 띄우지 않았다' + (n ? ' · 첨부 ' + n : '') + (where ? ' · 보던 화면 적음' : ''), href: open, label: '열기'};
  }
  /* 받는 사이 새 조각으로 바꿔 끼워도 되나(설계서 9절) — 글 칸이 비었고 첨부가 없고 쓰는 중이며 한글 조합 중이 아니다 */
  function swapOk(st){
    st = st || {};
    return !String(st.text || '').trim() && !st.files && st.mode === 'edit' && !st.composing;
  }
  /* 표지 수명(설계서 13절) — 방금 담음은 1시간, 「담겼는지 모른다」는 초안과 같이 14일(글만 돌아오면 같은 것을 또 담는다). BEAT 는 보내는 창이
     「아직 보내는 중」을 다시 적는 틈이고, LIVE 동안 소식이 없으면 그 창은 말없이 죽은 것이다 */
  var MARK_TTL_MS = 3600000, SEND_TTL_MS = 14 * 86400000, BEAT_MS = 20000, LIVE_MS = 90000;
  function fresh(at, now, ttl){ at = +at || 0; return at > 0 && now >= at && now - at < (ttl || MARK_TTL_MS); }
  /* 보낸 것 가운데 답을 모르는 것들 [{at: 보낸 때, title, up: 보내는 중이라고 마지막으로 적은 때 — 0 이면 답을 못 받고 끝났다}…]. 옛 꼴은 하나짜리다 */
  function sendsOf(o, now){ return (Array.isArray(o) ? o : o ? [o] : []).filter(function(x){ return x && fresh(x.at, now, SEND_TTL_MS); }); }
  function sending(o, now){ return fresh(o.up, now, LIVE_MS); }
  /* 저장소에서 사라진 글이 내 글의 이어 쓰기인가 — 다른 창이 내 글을 받아 이어 쓰고 담은 것이라, 다시 적으면 담은 글의 앞부분이 초안으로 되살아난다 */
  function grew(was, mine){ function t(x){ return String(x || '').replace(/\s+$/, ''); } return t(was).indexOf(t(mine)) === 0; }
  /* 띄우기 안내 줄에서 지금 기본값 글을 읽는다 — 「…(지금 opus · high)으로 뜨고…」 */
  function launchNow(meta){ var m = /\(지금 ([^)]+)\)/.exec(String(meta || '')); return m ? m[1] : ''; }
  /* 하나씩 만드는 차례(이슈 #20856) — 남은 씨앗 목록 → 첫 것을 채울 조각 질의. 거꾸로는 질의 → {seed, of: 모두 몇, nth: 몇째, next: 다음 질의} */
  function queueQ(refs, of){ return !refs[0] ? '' : 'seed=' + refs[0] + (refs.length > 1 ? '&then=' + refs.slice(1).join(',') : '') + (of ? '&of=' + of : ''); }
  function queueOf(q){
    var u = new URLSearchParams(q || ''), t = u.get('then'), rest = t ? t.split(',') : [], of = +u.get('of') || 0;
    return {seed: u.get('seed') || '', of: of, nth: of - rest.length, next: queueQ(rest, of)};
  }
  W.WdNewIssuePure = {midName: midName, sizeLabel: sizeLabel, mbLabel: mbLabel, limits: limits, titleOf: titleOf, failText: failText,
                      failShort: failShort, draftKeys: draftKeys, doneLines: doneLines, swapOk: swapOk, fresh: fresh, launchNow: launchNow,
                      MARK_TTL_MS: MARK_TTL_MS, sendsOf: sendsOf, sending: sending, grew: grew};

  var doc = W.document;
  if (!doc || W.WdNewIssue) return;
  var KS = 'wd-new-sending', KL = 'wd-new-last', KW = 'wd-new-where', KQ = 'wd-new-left', KM = 'wd-new-moved';      /* KQ — 쓰던 글을 두고 닫은 창 {q: 조각 질의, k: 그 글의 열쇠}. KM — 보내다 떠난 창에 옮겨 와 있던 글 */
  var cur = null, unhook = null, slot = null, env = null, wired = null, seq = 0, toastT = 0, pend = null, fillText = '', lent = null, away = false, gone = false, quiet = false, held = false, setAt = 0;      /* pend — 폼이 서기 전에 놓은 파일. quiet — 차례의 다음 것을 받는 중이다(폰의 자판을 띄우지 않는다). held — 앞 건을 보낸 키가 아직 눌려 있을 수 있다. setAt — 차례의 것이 선 때. gone — 창을 닫아 두었다. away — 「어디에 넣을까」 위에 연 창이다(이슈 #20652): 그 화면은 읽는 사람에게 뜻이 없어 보던 화면을 안 보이고 안 적고 표지도 안 건드린다 */

  function ss(k, v){ try { if (v === undefined) return W.sessionStorage.getItem(k); if (v === null) W.sessionStorage.removeItem(k); else W.sessionStorage.setItem(k, v); } catch (e) {} return null; }
  function parse(t){ try { return JSON.parse(t || 'null'); } catch (e) { return null; } }
  function esc(s){ return String(s).replace(/[&<>"']/g, function(c){ return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function ic(n, cls){ return '<span class="msr' + (cls ? ' ' + cls : '') + '" aria-hidden="true">' + n + '</span>'; }
  function feel(k, d){ var f = W.esqFeel; return f && f.K && f.K[k] ? f.K[k] : d; }
  function phone(){ return !!(env && env.phone && env.phone()); }
  /* 쓰던 글을 두고 닫은 창 — 글이 아직 있으면 그 표지. 채운 창(저장소 화면)의 글은 제 열쇠에 있어, 빈 질의로 열면 안 보인다(이슈 #20680) */
  function left(){ var o = parse(ND.get(KQ)); return o && o.k && titleOf(ND.get(o.k)) ? o : null; }
  /* 표지 읽기 — 1시간이 지난 것은 읽지 않고 지운다 */
  function mark(k){
    var o = parse(ss(k));
    if (o && !fresh(o.at, Date.now())) { ss(k, null); return null; }
    return o;
  }
  function sends(){ return sendsOf(parse(ND.get(KS)), Date.now()); }
  function setSends(l){ ND.set(KS, l.length ? JSON.stringify(l.slice(-5)) : null); }

  /* 부른 화면이 담은 결과를 제 몸으로 말하면(`preventDefault`) 알림을 안 띄운다 — 폰의 「어디에 넣을까」(web/share.js)는 담고 나면 할 말이 이것뿐이다 */
  function heard(name, detail){
    try {
      var d = env && env.screen ? env.screen() : null, w = d && d.defaultView;
      return !!w && !d.dispatchEvent(new w.CustomEvent(name, {cancelable: true, detail: detail}));
    } catch (e) { return false; }                      /* 다른 출처 */
  }
  function told(o){ return heard('wd:issue-done', {head: o.head, line: o.line, href: o.href, label: o.label || '열기'}); }
  /* 창을 닫아 둔 사이 못 담았다 — 창 속의 글은 아무도 못 본다 */
  function late(why){ if (gone && !heard('wd:issue-late', {why: why})) toast({head: why, line: '쓰던 글은 새 이슈 창에 남아 있다'}); }
  /* ── 담은 뒤 알림 — 창 주인 문서 바닥 가운데, 포커스를 빼앗지 않는다 ── */
  function toast(o, ms){
    if (o.href && told(o)) return;
    var d = env ? env.doc : doc, old = d.querySelector('.niw-toast'), el = d.createElement('div');
    if (old && old.parentNode) old.parentNode.removeChild(old);
    clearTimeout(toastT);
    el.className = 'niw-toast'; el.setAttribute('role', 'status');
    el.innerHTML = '<div class="niw-tx"><p class="niw-th">' + esc(o.head) + '</p>' + (o.line ? '<p class="niw-tl">' + esc(o.line) + '</p>' : '') + '</div>'
      + (o.href ? '<a class="niw-tg" href="' + esc(o.href) + '">' + esc(o.label || '열기') + '</a>' : '')
      + '<button type="button" class="niw-tx-x" aria-label="알림 닫기" title="알림 닫기">' + ic('close') + '</button>';
    d.body.appendChild(el);
    function drop(){ clearTimeout(toastT); if (el.parentNode) el.parentNode.removeChild(el); }
    el.querySelector('.niw-tx-x').addEventListener('click', drop);
    var a = el.querySelector('.niw-tg');
    if (a && env && env.shell) a.addEventListener('click', function(e){
      if (e.button > 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault(); drop(); env.open(a.href);
    });
    toastT = setTimeout(drop, ms || feel('noteAct', 10000));
  }

  /* 앞 건의 알림을 새 폼의 바닥 단추 위로 올린다 — 창이 열린 채 뜨는 알림은 차례에서뿐이다 */
  function lift(){
    var d = env.doc, el = d.querySelector('.niw-toast'), f = el && cur.form.querySelector('.ni-f');
    if (f) el.style.bottom = d.defaultView.innerHeight - f.getBoundingClientRect().top + 8 + 'px';
  }
  /* 이슈가 생겼다고(또는 이미 있다고) 보던 화면에 알린다(#20509 — 설정 화면이 바구니를 다시 그린다). 화면이 없거나 다른 출처면 넘어간다.
     `seed` 는 정리한 글로 채운 창만 싣는다. 만든 것이 아니라 거절당했으면(`gone` — 이미 이슈로 간 것, 또는 없어진 것. 없어진 것이면 `issue` 는 0)
     `filed` 를 세운다 — 나머지는 아직 이슈가 아니다 */
  function tellMade(n, factory, seed, gone){
    try {
      var d = env && env.screen ? env.screen() : null, w = d && d.defaultView, o = {issue: n, factory: factory};
      if (seed) o.seed = seed;
      if (seed && gone) { o.filed = true; o.gone = gone; }
      if (w) d.dispatchEvent(new w.CustomEvent('wd:issue-made', {detail: o}));
    } catch (e) { /* 다른 출처 */ }
  }
  /* 차례의 그것을 받는다 — 앞 폼을 먼저 걷는다. 남겨 두면 받는 사이 친 글이 끝난 것의 초안이 된다 */
  function go(q){ env.q = q; quiet = held = true; loading(); fetchFrag(q); }
  /* 막 선 자리다 — 앞 건에서 두 번 누른 것이 여기에 떨어진다. 사람이 아직 못 본 것을 담거나 건너뛰지 않는다 */
  function justSet(){ return quiet && Date.now() - setAt < feel('again', 600); }

  /* ── 폼 한 벌을 덧입힌다(설계서 9절) — 받은 조각의 `form.ni` 하나. 돌려주는 손은 모듈 변수 `cur` 가 든다 ── */
  function mount(F, q){
    var B = (F.getAttribute('action') || '').replace(/\/issues\/new$/, '');
    var $ = function(s){ return F.querySelector(s); };
    /* 사람이 쓴 글이 있나 — 채워 온 글을 손대지 않았으면 없다 */
    /* 지금 글의 제목 — 넣어 준 고객 이름만 있으면 아직 없는 것이다(이슈 #20796) */
    function headOf(){ return F.hasAttribute('data-ni-seed') && T.value.trim() === T.defaultValue.trim() ? '' : titleOf(T.value); }
    function typed(){ return !!titleOf(T.value) && T.value !== T.defaultValue; }
    var T = $('textarea[name=text]'), hintT = $('[data-ni-title]'), nEl = $('[data-ni-n]'), list = $('[data-ni-files]');
    var lost = $('[data-ni-lost]'), pick = $('[data-ni-pick]'), steps = $('[data-ni-steps]'), drop = $('[data-ni-drop]');
    var alertBox = $('[data-ni-alert]'), bt = $('[data-ni-bt]'), fold = $('.ni-fold'), meta = $('.ni-meta'), setL = $('[data-ni-set]');
    var whereC = $('[data-ni-where]'), whereL = $('[data-ni-where-line]'), body = $('.ni-b');
    var MAXF = +F.getAttribute('data-max-file'), MAXT = +F.getAttribute('data-max-total'), MAXN = +F.getAttribute('data-max-n');
    var NOTE_MAX = +F.getAttribute('data-note-max') || 200;
    var PRE = F.getAttribute('data-ni-preset'), preset = PRE !== null, PC = F.hasAttribute('data-ni-pc');
    var FAC = !!$('input[name=factory]');      /* 공장값 바꾸기 채운 창(#20509) — 보던 화면 표지를 일반 새 이슈와 따로 둔다(꺼진 체크가 옮지 않게) */
    var seedI = $('input[name=seed]'), SEED = seedI ? seedI.value : '', seedL = $('[data-ni-from]'), each = $('[data-ni-each]');
    var NEXT = SEED ? queueQ((F.getAttribute('data-ni-then') || '').split(','), queueOf(q).of) : '';      /* 이것을 마치면 받을 조각 — 빈 글이면 마지막이다 */
    var KWF = FAC ? KW + '-factory' : KW;
    var KEYS = draftKeys(PRE, T.defaultValue), KD = KEYS[0], KF = KEYS[1], KN = KF + ':notes';
    var files = [];          /* {f, name, size, url, note, up, why} — up: 올림, why: 서버가 못 올린 사유 */
    var beat = 0, markT = 0, later = '';      /* beat — 답을 기다리는 동안 도는 시계. later — 그동안 다른 화면이 넘긴 글 */
    var mode = 'edit';       /* edit · sending · fail(첨부 실패 — 이슈 있음) · lfail(띄우기 실패) · net(답 없음) */
    var want = '', iid = 0, lastAct = '', home = '', warn = '', composing = false, taken = false, over = false, sentWhere = false, metaText = meta ? meta.textContent : '';
    /* 담은 뒤 이을 것 — 보내는 중에 창을 닫으면(over) 차례가 끝난다. 그사이 창이 다시 열려도 잇지 않는다 */
    function more(){ return over ? '' : NEXT; }
    var marks = doc.createElement('div'), done = doc.createElement('p');
    marks.className = 'ni-marks'; done.className = 'ni-done'; done.hidden = true;
    if (body) { body.insertBefore(done, body.firstChild); body.insertBefore(marks, body.firstChild); }
    /* 접이 둘은 JS 쪽에서 누름 단추로 — 폼의 submit 단추는 채운 단추 하나다(Ctrl+Enter·암묵 제출이 그것만 누른다) */
    F.querySelectorAll('.ni-fb button').forEach(function(b){ b.type = 'button'; });
    /* 같은 초안을 두 창이 볼 수 있다(이슈 #20683). seen — 저장소에서 마지막으로 본 글, mine — 이 창이 읽었거나 적은 글, touched — 사람이 이 창에서
       글이나 파일을 넣었다(이때부터 다른 창을 따르지 않는다), sent — 보낸 글, lostN — 앞서 넣었던 첨부 수, wh — 쓰기 시작한 화면.
       화면을 창이 들고 있어야 다른 창이 쓰기 시작한 화면이 이 창의 글에 붙지 않는다 */
    var seen = ND.get(KD), mine = seen, touched = false, sent = null, sentAt = 0;
    var lostN = +(ND.get(KF) || 0), wh = parse(ND.get(KWF));
    /* 첨부 설명 — 파일은 남길 수 없어 글만 파일 이름마다 남겼다가, 같은 이름을 다시 넣으면 한 번 세운다(붙여 넣은 그림은 이름이 다 같다) */
    var notes = parse(ND.get(KN)) || {};
    function noteOf(n){ var t = Object.prototype.hasOwnProperty.call(notes, n) ? String(notes[n]) : ''; delete notes[n]; return t; }
    function keepNotes(){
      var v = Object.assign({}, notes);
      files.forEach(function(x){ if (x.note && !x.up) v[x.name] = x.note; });
      ND.set(KN, Object.keys(v).length ? JSON.stringify(v) : null);
    }
    var seed = F.hasAttribute('data-ni-seed');        /* 고객 화면이 넣어 준 고객 이름 — 쓰던 글이 있으면 그것이 이긴다 */
    var d0 = preset || seed || !T.value ? seen : ''; if (d0) T.value = d0;
    if (seed && d0) unproject();                      /* 고객의 프로젝트도 고객 이름과 함께 물러난다 */
    else if (seed) T.setSelectionRange(T.value.length, T.value.length);
    if (whereC && wh && wh.off) whereC.checked = false;
    /* 글은 사람이 여기서 칠 때(typing)만 적는다 — 파일을 넣거나 보내기를 누른 것은 새 글이 아니라, 다른 창의 글을 밀어내지도 이미 담긴 글을 되살리지도
       않는다. 이 창을 비웠다고 다른 창의 글을 지우지도 않는다. 첨부 수는 저장된 글이 이 창의 것일 때만 적는다 */
    function save(typing){
      if (iid || taken) return;                /* 이미 이슈가 됐다 — 남기면 같은 것을 또 담는다 */
      var had = ND.get(KD);
      if (typing && (had === mine || T.value)) { ND.set(KD, T.value); had = seen = mine = T.value || null; }
      if (had === mine) ND.set(KF, files.length || lostN || null);
    }
    /* 담겼다 — 저장된 글이 보낸 그 글일 때만 지운다. 다른 창이 쓴 글은 남는다 */
    function wipe(){
      var had = ND.get(KD);
      if (had !== null && had !== sent) return;
      ND.set(KD, null); ND.set(KF, null); ND.set(KWF, null); ND.set(KN, null); notes = {};
    }
    /* 이 창이 보낸 것의 표 — up 이 참이면 「보내는 중」, 거짓이면 「담겼는지 모른다」 */
    function others(){ return sends().filter(function(o){ return o.at !== sentAt; }); }
    function markSend(up){ setSends(others().concat({at: sentAt, title: titleOf(sent), up: up ? Date.now() : 0})); }
    function still(){ clearInterval(beat); beat = 0; }
    function unmark(){ still(); setSends(others()); }
    /* 다른 창이 초안을 바꿨다 */
    function follow(){
      var was = seen, v = seen = ND.get(KD);
      if (iid || taken || composing) return;
      /* 닫아 둔 창의 글은 화면에 없다 — 저장된 글 그대로였으면 따른다. 안 그러면 다른 창이 담은 글이 다시 열 때 또 선다 */
      if (gone && !files.length && grew(was, T.value)) touched = false;
      if (touched) {
        /* 저장된 글이 사라졌다. 이 창의 글이 그 글이거나 앞부분이면 담긴 것이라 두고, 아니면 화면에만 있는 글이라 다시 적는다. 가운데를 고쳐 담은
           것도 다시 적는다 — 옛 글이 한 번 더 서는 것이 안 보낸 글을 잃는 것보다 낫다. 딸린 열쇠도 따로 알려 오니 사라진 그때만 본다 */
        if (v === null && was !== null && T.value !== T.defaultValue && !grew(was, T.value)) save(true);
        return;
      }
      if (mode !== 'edit' || T.value !== (mine === null ? T.defaultValue : mine)) return;
      var t = v === null ? T.defaultValue : v;
      if (T.value !== t) T.value = t;
      mine = v; lostN = +(ND.get(KF) || 0); wh = parse(ND.get(KWF));
      if (whereC) whereC.checked = wh ? !wh.off : whereC.defaultChecked;
      draw();
    }
    if (unhook) unhook();
    unhook = W.wdKeep ? (function(offs){ return function(){ offs.forEach(function(f){ f(); }); }; })([KD, KF, KWF].map(function(k){ return W.wdKeep.on(k, follow); })
      .concat(W.wdKeep.on(KS, drawMarks))) : null;      /* 다른 창이 보내기 시작했거나 끝냈다 */

    function token(){ var t = F.querySelector('input[name=token]'); return t ? t.value : ''; }
    function back(){ var t = F.querySelector('input[name=back]'); return t ? t.value : ''; }
    function primary(){ return F.getAttribute('data-ni-primary') === 'launch' ? 'launch' : 'save'; }
    function afterLaunch(){ return F.getAttribute('data-ni-after') === 'talk' ? 'talk' : 'stay'; }

    /* ── 보던 화면(설계서 12절) — 쓰기 시작한 화면. 없으면 지금 화면 ── */
    function screenNow(){
      var d = env && env.screen ? env.screen() : doc, w = d && d.defaultView, o = null;
      try { if (w && w.wdMark && w.wdMark.where) o = w.wdMark.where(); } catch (e) { o = null; }
      var path = o && o.path || (env && env.back ? env.back() : ''), title = o && o.title || (d && d.title) || '';
      if (env && env.base && path.indexOf(env.base + '/') === 0) path = path.slice(env.base.length);
      return {path: String(path).slice(0, 300), title: String(title).replace(/\s+/g, ' ').trim().slice(0, 120)};
    }
    function whereOf(){ return wh && wh.path ? wh : screenNow(); }
    function whereShown(){ return !!whereC && !away && !/^\/issues(?:[?#]|$)/.test(whereOf().path); }
    function whereOn(){ return whereShown() && whereC.checked && !whereC.disabled; }
    function drawWhere(){
      if (!whereC) return;
      var lab = whereC.closest('label'), show = whereShown(), w = whereOf();
      if (lab) lab.hidden = !show;
      if (whereL) { whereL.hidden = !show; whereL.textContent = (w.title ? w.title + ' · ' : '') + w.path + ' — 본문 끝에 한 줄로 붙는다'; }
    }

    /* ── 맨 위 두 줄 — 방금 담음·담겼는지 모른다(설계서 13절) ── */
    function drawMarks(){
      var last = mark(KL), h = '', live = false, now = Date.now(), own = mode === 'sending' || mode === 'net' ? sentAt : 0;      /* 제가 보낸 것은 차례 줄과 바닥 알림이 말한다 */
      sends().forEach(function(o){
        if (o.at === own) return;
        if (sending(o, now)) { live = true; h += '<p class="ni-last" data-ni-elsewhere>' + ic('progress_activity', 'ni-spin') + '<span>다른 창에서 「' + esc(o.title || '') + '」을 담는 중이다</span></p>'; return; }
        h += '<p class="ni-unsure">' + ic('warning', 'ni-dng') + '<span>앞서 보낸 「' + esc(o.title || '') + '」이 담겼는지 모른다 — 이슈 목록에서 확인한다 '
          + '<a href="' + esc(B + '/issues') + '">이슈 목록</a></span><button type="button" class="ni-ib" data-ni-unsure-x="' + (+o.at) + '" aria-label="이 줄 닫기" title="이 줄 닫기">' + ic('close') + '</button></p>';
      });
      if (!preset && ND.get(KM)) h += '<p class="ni-last">' + ic('hourglass_top', 'ni-mut') + '<span>옮겨 온 글이 기다린다 — 지금 글을 담으면 새 이슈 창에 선다</span></p>';
      clearTimeout(markT);
      if (live) markT = setTimeout(drawMarks, BEAT_MS);      /* 저쪽이 말없이 죽었으면 소식이 끊긴 것을 스스로 안다 */
      if (last && last.iid) h += '<p class="ni-last">' + ic('check_circle_outline', 'ni-ok') + '<span>방금 담음 · <a href="' + esc(B + '/issues/' + last.iid) + '">#' + esc(last.iid)
        + ' 「' + esc(String(last.title || '').slice(0, 40)) + '」</a>' + (last.lost ? ' · 파일 ' + esc(last.lost) + '개 못 올림' : '') + '</span></p>';
      if (marks._h !== h) marks.innerHTML = marks._h = h;      /* 시계가 돌 때마다 갈면 링크에 선 초점이 사라진다 */
      marks.hidden = !h;
    }

    /* ── 그리기 ── */
    function buttons(){
      var ks = ' aria-keyshortcuts="Control+Enter"';
      if (mode === 'fail') {
        return '<button class="ni-btn" type="button" data-ni-act="skipfail">' + (want === 'launch' ? '파일 빼고 세션 시작' : want === 'refine' ? '파일 빼고 다듬어 담기' : '파일 빼고 끝내기')
          + '</button><button class="ni-btn pri" type="submit" data-ni-act="retry"' + ks + '>' + ic('replay') + '다시 올리기</button>';
      }
      if (mode === 'lfail') return '<a class="ni-btn' + (more() ? '' : ' pri') + '" data-ni-open-issue href="' + esc(B + alertBox.getAttribute('data-loc')) + '">이슈 열기</a>'
        + (more() ? '<button class="ni-btn pri" type="submit" data-ni-act="next"' + ks + '>다음 건으로</button>' : '');
      if (mode === 'net') return '<button class="ni-btn pri" type="submit" data-ni-act="resend"' + ks + '>' + ic('replay') + '다시 보내기</button>';
      if (PC) return '<button class="ni-btn pri" type="submit" data-ni-act="save"' + ks + '>담기만</button>';
      var save = primary() === 'save';
      var sv = '<button class="ni-btn' + (save ? ' pri' : '') + '" type="' + (save ? 'submit' : 'button') + '" data-ni-act="save"' + (save ? ks : '') + '>담기만</button>';
      var go = '<button class="ni-btn' + (save ? '' : ' pri') + '" type="' + (save ? 'button' : 'submit') + '" data-ni-act="launch"' + (save ? '' : ks) + '>'
        + ic('play_circle') + '담고 세션 시작</button>';
      return save ? go + sv : sv + go;          /* 채운 것이 끝(오른쪽)에 선다 */
    }
    function draw(){
      var lim = limits(files.map(function(x){ return x.size; }), MAXF, MAXT, MAXN), title = headOf(), busy = mode === 'sending', fl = mode === 'fail';
      nEl.textContent = files.length;
      list.innerHTML = files.map(function(x, k){
        var nm = midName(x.name, 12), err = lim.errs[k] ? '올리지 못했다 — ' + lim.errs[k] : x.why ? '올리지 못했다 — ' + x.why : '';
        var st = err ? esc(err) : sizeLabel(x.size) + (x.up ? ' · 올림' : busy ? ' · 올리는 중' : '');
        var rm = esc(x.name) + ' 첨부에서 빼기 — 이 파일만 보내지 않는다';
        return '<div class="ni-row' + (err ? ' dng' : '') + '"><span class="ni-th">' + (x.url ? '<img alt="" src="' + esc(x.url) + '">' : ic('attach_file')) + '</span>' +
          '<span class="ni-fx"><span class="ni-fn" title="' + esc(x.name) + '"><span class="h">' + esc(nm[0]) + '</span><span class="t">' + esc(nm[1]) + '</span></span>' +
          '<span class="ni-fs' + (err ? ' dng' : '') + '">' + st + '</span>' +
          (x.up || fl ? '' : '<input class="ni-note" type="text" data-ni-note="' + k + '" value="' + esc(x.note || '') + '" maxlength="' + NOTE_MAX +
            '" placeholder="설명 한 줄 — 넣지 않아도 된다" aria-label="' + esc(x.name) + ' 설명">') + '</span>' +
          (busy || x.up || fl ? '' : '<button class="ni-ib" type="button" data-ni-rm="' + k + '" aria-label="' + rm + '" title="' + rm + '">' + ic('delete_outline') + '</button>') + '</div>';
      }).join('');
      hintT.textContent = title ? '제목: ' + title : '첫 줄(제목)을 적어야 담을 수 있다';
      var block = lim.over || lim.count;
      var msg = alertBox.getAttribute('data-msg') || '';
      if (!msg && block) msg = block;
      alertBox.hidden = !msg;
      alertBox.innerHTML = msg ? ic('warning') + '<span>' + esc(msg) + '</span>' : '';
      bt.innerHTML = buttons();
      /* 파일 하나가 200MB 를 넘으면 그 줄만 빨강이고 보내지 않는다(문항 25) — 단추를 끄는 것은 합·개수 상한뿐 */
      var off = busy || (mode === 'edit' && (!title || !!block));
      bt.querySelectorAll('button').forEach(function(b){ b.disabled = off; });
      F.querySelectorAll('.ni-fb button').forEach(function(b){ b.disabled = busy || mode !== 'edit'; });
      if (each) each.disabled = mode !== 'edit';      /* 담겼거나 담겼는지 모르는 것을 나누면 둘이 된다 */
      /* 첨부 실패 잠금 — 이슈는 이미 담겼다. 글·보던 화면·저장소는 여기서 못 고친다. 파일 넣기와 접이는 숨긴다 */
      T.readOnly = fl || busy || mode === 'lfail' && !!more();      /* 보내는 동안 친 글은 보낸 것도 새 초안도 아니게 되고, 다음 건으로 가면 사라진다 */
      if (whereC) whereC.disabled = fl;
      F.querySelectorAll('input[name=repo]').forEach(function(r){
        if (fl && !r.disabled) { r.disabled = true; r.setAttribute('data-ni-lock', ''); }
        else if (!fl && r.hasAttribute('data-ni-lock')) { r.disabled = false; r.removeAttribute('data-ni-lock'); }
      });
      pick.disabled = busy || mode === 'lfail' || fl;
      var pl = pick.closest('label'); if (pl) pl.hidden = fl;
      if (fold) fold.hidden = fl;
      if (meta) { meta.hidden = fl; meta.textContent = busy ? '보내는 동안 창을 닫아도 보내기는 이어지고, 끝나면 알림이 뜬다' : metaText; }
      if (setL) setL.hidden = fl || busy;
      done.hidden = !fl;
      if (fl) done.innerHTML = ic('check_circle_outline', 'ni-ok') + '<span>#' + esc(iid) + ' 은 이미 담겼다 — 아래 글은 여기서 고칠 수 없다 · '
        + '<a href="' + esc(B + '/issues/' + iid) + '">#' + esc(iid) + ' 열기</a></span>';
      F.setAttribute('aria-busy', busy ? 'true' : 'false');
      if (lost) { lost.hidden = !(lostN && !files.length && mode === 'edit'); lost.textContent = '앞서 넣었던 첨부 ' + lostN + '개는 다시 넣는다'; }
      drawWhere();
      drawMarks();
      if (later && (mode === 'edit' || mode === 'net')) {
        var t = later, msg0 = alertBox.getAttribute('data-msg'), loc0 = alertBox.getAttribute('data-loc');
        later = ''; fill(t);
        if (msg0) { say(msg0, loc0); draw(); }                  /* 넣은 글은 사람이 친 것이 아니다 — 거절의 까닭을 걷지 않는다 */
      }
    }
    function say(msg, loc){
      if (msg) alertBox.setAttribute('data-msg', msg); else alertBox.removeAttribute('data-msg');
      if (loc) alertBox.setAttribute('data-loc', loc); else alertBox.removeAttribute('data-loc');
    }
    /* 차례 줄 — 끝남 check_circle_outline · 지금 단계(처음 0 인 것) progress_activity · 기다림 hourglass_top · 실패 warning */
    function drawSteps(list2){
      if (!list2) { steps.hidden = true; steps.innerHTML = ''; return; }
      steps.hidden = false;
      var nowAt = -1, failed = false;
      list2.forEach(function(s, i){ if (nowAt < 0 && s[1] === 0) nowAt = i; if (s[1] === -1) failed = true; });
      steps.innerHTML = list2.map(function(s, i){
        var icn = s[1] === 1 ? ic('check_circle_outline', 'ni-ok') : s[1] === -1 ? ic('warning', 'ni-dng')
          : i === nowAt && !failed ? ic('progress_activity', 'ni-spin') : ic('hourglass_top', 'ni-mut');
        var label = failed && s[1] === 0 && /^세션 띄우기/.test(s[0]) ? '세션 띄우기 — 파일을 마친 뒤 띄운다' : s[0];
        return '<li>' + icn + esc(label) + '</li>';
      }).join('');
    }
    function clearDraft(){
      files.forEach(function(x){ if (x.url) try { URL.revokeObjectURL(x.url); } catch (e) {} });
      files = []; T.value = ''; T.readOnly = false; iid = 0; want = ''; mode = 'edit'; say(''); drawSteps(null);
      wipe(); seen = ND.get(KD); mine = wh = sent = null; lostN = 0; touched = false; moved();
      if (whereC) whereC.checked = whereC.defaultChecked;
      unproject();                /* 남으면 다음 이슈가 말없이 팀 이슈가 된다(서버에 지우기가 없다) */
    }
    function unproject(){
      Array.prototype.forEach.call(F.querySelectorAll('input[name="project"]'), function(c){ c.checked = false; });
      var pf = F.querySelector('[data-ni-projects]'); if (pf) pf.open = false;
    }

    /* 옮겨 온 글은 저장된 초안이 없을 때만 새 초안이 된다 — 빈 창이 넘겨받고, 다른 창의 초안이 있으면 기기에서 기다린다 */
    function park(){ ND.set(KM, (ND.get(KM) ? ND.get(KM) + '\n\n' : '') + later); later = ''; }
    function moved(){
      var t = preset || T.value || ND.get(KD) !== null ? null : ND.get(KM);
      if (t) { ND.set(KM, null); later = t + (later ? '\n\n' + later : ''); }
    }

    /* ── 하나씩 만들기(이슈 #20856) ── */
    /* 이 폼을 비우고 차례의 그것을 받는다. 담는 동안 넘어온 글은 새 이슈 창의 것이라 기기에서 기다린다 */
    function onward(to){
      if (fillText) { later += (later ? '\n\n' : '') + fillText; fillText = ''; }
      if (later) park();
      taken = false; clearDraft(); go(to);
    }
    function split(){
      if (mode !== 'edit') return;
      if ((typed() || files.length) && !W.confirm('하나씩 새로 채운다 — 여기서 고친 글과 넣은 첨부는 남지 않는다. 따로 만들까?')) return;
      if (ND.get(KD) === mine) sent = mine;      /* 버리는 것은 이 창의 초안이다 — 다른 창이 쓴 글은 남는다(`wipe`) */
      var refs = SEED.split(',');
      onward(queueQ(refs, refs.length));
    }

    /* ── 첨부 ── */
    function addFiles(fl){
      if (mode === 'sending' || mode === 'lfail' || mode === 'fail') return;
      for (var i = 0; i < fl.length; i++) {
        var f = fl[i];
        files.push({f: f, name: f.name || '붙여넣은 그림.png', size: f.size, note: noteOf(f.name || '붙여넣은 그림.png'), up: false, why: '',
                    url: /^image\//.test(f.type || '') && W.URL && URL.createObjectURL ? URL.createObjectURL(f) : ''});
      }
      touched = true; lostN = 0; save();
      draw();
    }

    /* ── 보내기 ── */
    function post(url, data){
      return W.fetch(url, {method: 'POST', body: data, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
        .then(function(r){
          /* 4xx 는 아무것도 안 만든 거절이다 — 본문이 JSON 이 아니어도(400 HTML) 「답 없음」으로 접지 않는다 */
          return r.json().catch(function(){ if (r.status >= 400 && r.status < 500) return {ok: false, why: '담지 못했다 — 서버가 거절했다(' + r.status + ')'}; throw new Error(r.status); })
            .then(function(j){ if (j && !j.why && j.error) j.why = j.error; return j; });
        });
    }
    function made(n, which){
      lent = null;
      if (W.wdShare) W.wdShare.sent('newissue');      /* 폰의 「공유」로 받은 것이면 앱이 들고 있던 것을 비운다(이슈 #20652) */
      tellMade(n, FAC, SEED, which);
    }
    /* 이슈는 만들었는데 온 쪽에 표시를 못 했다(답의 `warn`) — 그 창의 끝말에 잇는다 */
    function warned(t){ return warn ? t + ' · ' + warn : t; }
    function remember(r, lostN){ ss(KL, JSON.stringify({iid: r.issue, title: r.title || titleOf(T.value), at: Date.now(), lost: lostN || 0})); }
    /* 끝 — 창을 닫고 그 화면에 머물며 두 줄 알림. 차례에 남은 것이 있으면 닫지 않고 다음 것을 받는다. 저장소 화면의 채운 창이면 그 화면이 아직 저장소 화면일 때만 다시 받는다 */
    function finish(kind, r){
      var t = r.title || titleOf(T.value), n = files.filter(function(x){ return x.up; }).length, wh = sentWhere;
      remember({issue: r.issue, title: t});
      if (more()) onward(NEXT);
      else { clearDraft(); draw(); if (env) env.close('done'); }
      var dl = doneLines(kind, {issue: r.issue, title: t, talk: r.talk || ''}, n, wh, launchNow(metaText), F.getAttribute('data-ni-agent') || '클로드');
      dl.href = B + dl.href; dl.line = warned(dl.line);
      toast(dl);
      if (home && env) {
        var d = env.screen(), w = d && d.defaultView;
        try {
          if (w && /\/repos$/.test(w.location.pathname)) {
            /* 셸 칸이면 알림은 이 창의 것 하나다 — 그 화면의 「담김」 알림이 또 서지 않게 `added` 를 뗀다. 셸이 없으면 쪽째 다시 받아 이 알림이
               사라지니 그 화면의 알림(`added`)이 대신 선다 */
            var to = d === env.doc ? home : home.replace(/([?&])added=\d+&?/, '$1').replace(/[?&]$/, '');
            w.location.replace(B + to);
          }
        } catch (e) { /* 다른 출처 */ }
      }
    }
    function launched(r){
      if (afterLaunch() === 'talk' && !NEXT && !warn) {      /* 남은 것이 있거나 할 말이 있으면 머문다 — 알림의 「대화 열기」로 간다 */
        remember(r); clearDraft(); draw();
        if (env) { env.close('done'); env.open(B + r.talk); }
        return;
      }
      finish('launch', r);
    }
    function launchFail(r){
      /* 이슈는 이미 담겼다 — 쓰던 글·첨부를 비운다. 남겨 두면 판을 닫았다 다시 열고 「담기만」을 눌러 같은 이슈가
         또 생겼다(머지 전 리뷰 Important 1). clearDraft 가 mode 를 edit 로 되돌리므로 그 뒤에 lfail 로 둔다 */
      var loc = r.loc || /*app*/'/issues/' + r.issue;
      remember(r);
      clearDraft(); mode = 'lfail';
      say(warned('#' + r.issue + ' 은 담겼고 세션을 띄우지 못했다 — ' + (r.why || '사유 모름')), loc);
      draw();
      if (gone) {                                      /* 닫아 두었다 — 담겼다는 말도 여기서 한다. 안 하면 같은 것을 또 담는다 */
        toast({head: doneLines('save', r, 0).head, line: warned('담겼다 — 세션을 띄우지 못했다: ' + (r.why || '사유 모름')), href: B + loc, label: '이슈 열기'});
        W.WdNewIssue.onClose('late');
      }
    }
    /* 이미 이슈로 올린 공장값이나 정리한 글이다(#20509·#20856 — 다른 창이 먼저 올렸거나, 답이 끊긴 앞 요청이 만들었다). 그 이슈로 가는 길을 세우고 보던 화면의 카드도
       다시 그리게 한다. 쓰던 글은 닫을 때까지 보이고 닫으면 비운다 — 남으면 다음에 연 창이 옛 항목을 또 보낸다 */
    function already(n, why, which){
      var a = doc.activeElement, b;
      mode = 'lfail'; taken = true; drawSteps(null);
      wipe();
      say(SEED ? why + ' — 창을 닫으면 여기서 고친 글은 사라진다' : why, /*app*/'/issues/' + n); draw();
      if (gone && SEED) {                              /* 닫아 두었다 — 여기서 안 말하면 아무도 모른다 */
        made(n, which);
        toast({head: why, line: '', href: B + '/issues/' + n, label: '이슈 열기'});
        W.WdNewIssue.onClose('late');
        return;
      }
      b = !a || a === doc.body || F.contains(a) ? bt.querySelector('.pri') : null;
      if (b) b.focus();
      made(n, which);
    }
    function afterFiles(r){
      /* 첨부가 다 오른 뒤의 끝 — 띄우기면 세션, 다듬어 담기면 재해석, 나머지는 끝 */
      if (want === 'launch') {
        var u = new URLSearchParams(); u.set('token', token()); u.set('fmt', 'json'); u.set('back', back());
        return W.fetch(B + '/issues/' + iid + '/session', {method: 'POST', body: u, credentials: 'same-origin', headers: {'Accept': 'application/json'}})
          .then(function(x){ return x.json(); }).then(function(s){
            if (s.launched) launched({issue: iid, title: r.title, talk: s.talk || s.loc}); else if (s.waiting) finish('waiting', {issue: iid, title: r.title}); else launchFail({issue: iid, title: r.title, why: s.why, loc: s.loc});
          }, function(){
            /* 답이 없다 — 이슈는 이미 있다. 다시 보내면 둘째 세션이 뜰 수 있어 이슈로 보낸다 */
            launchFail({issue: iid, title: r.title, why: '답을 받지 못했다 — 세션이 떴는지 이슈에서 확인한다'});
          });
      }
      if (want === 'refine') {
        var v = new URLSearchParams(); v.set('token', token()); v.set('back', back());
        return W.fetch(B + '/issues/' + iid + '/reinterpret', {method: 'POST', body: v, credentials: 'same-origin'})
          .then(function(){ finish('refine', r); }, function(){ finish('refine', r); });
      }
      finish(want === 'toclaude' ? 'toclaude' : 'save', r);
    }
    function applyUpload(sent, ans){
      /* 답의 이름으로 보낸 줄을 짚는다 — 같은 이름이 둘이면 앞에서부터 */
      var used = [];
      function take(name){ for (var i = 0; i < sent.length; i++) if (used.indexOf(i) < 0 && sent[i].name === name) { used.push(i); return sent[i]; } return null; }
      (ans.uploaded || []).forEach(function(n){ var x = take(n); if (x) { x.up = true; x.why = ''; } });
      (ans.failed || []).forEach(function(f){ var x = take(f.name); if (x) x.why = f.why; });
    }
    function failState(){
      mode = 'fail'; wipe();   /* 이슈가 생겼다 — 새로 고침 뒤 같은 글로 또 담지 않게 */
      /* 못 올린 줄을 맨 위로 — 빨간 줄로 그리고 그 줄로 구른다 */
      files = files.filter(function(x){ return x.why; }).concat(files.filter(function(x){ return !x.why; }));
      say(warned(failShort(iid, want)));
      draw();
      var first = list.querySelector('.ni-row.dng');
      if (first && first.scrollIntoView) try { first.scrollIntoView({block: 'nearest'}); } catch (e) {}
      if (gone) W.WdNewIssue.onClose('late');      /* 보내는 중에 닫았다 — 닫을 때 할 말을 지금 한다. 안 하면 못 올린 파일을 아무도 모른다 */
    }
    function stepList(n, launch){
      var s = [['이슈 담기', 0]];
      if (n) s.push(['파일 ' + n + '개 올리기', 0]);
      if (launch) s.push(['세션 띄우기', 0]);
      return s;
    }
    function netFail(){
      still(); markSend(false);                /* 다시 보내 답을 받거나 사람이 ✕ 를 누를 때까지 남는다 */
      mode = 'net'; say('보내지 못했다 — 담겼는지 모른다. 이슈 목록에서 확인한 뒤 다시 보낸다', /*app*/'/issues'); drawSteps(null); draw();
      alertBox.insertAdjacentHTML('beforeend', ' <a href="' + esc(B + '/issues') + '">이슈 목록</a>');
      late('보내지 못했다 — 담겼는지 모른다. 이슈 목록에서 확인한 뒤 다시 보낸다');
    }
    function send(a){
      want = a; lastAct = a; mode = 'sending'; warn = ''; over = false; say('');
      still(); sent = T.value; sentAt = Date.now();      /* 앞서 답을 못 받은 것의 표는 둔다 — 다른 글의 답이 그것을 풀어 주지 않는다 */
      /* 글이 이 기기에 남으니 이것도 함께 남아야 한다 — 글만 돌아오면 같은 것을 또 담는다. 답을 못 받았던 같은 글이면 이번 답이 대신한다 */
      setSends(sends().filter(function(o){ return sending(o, sentAt) || o.title !== titleOf(sent); }));
      markSend(true); beat = setInterval(function(){ markSend(true); }, BEAT_MS);
      var fd = new FormData();
      fd.append('token', token()); fd.append('back', back()); fd.append('fmt', 'json'); fd.append('text', T.value);
      if (a === 'launch') fd.append('launch', '1');
      if (a === 'refine') fd.append('refine', '1');
      if (a === 'toclaude') fd.append('to_claude', '1');
      sentWhere = whereOn();
      if (sentWhere) { var w = whereOf(); fd.append('where_path', w.path); fd.append('where_title', w.title); }
      // 묶을 프로젝트(이슈 #2294 판 C — 합류한 콘솔에만 칸이 선다). 고른 것만 싣는다.
      Array.prototype.forEach.call(F.querySelectorAll('input[name="project"]:checked'), function(c){ fd.append('project', c.value); });
      /* 저장소 화면에서 연 판의 칸 — 저장소는 고른 라디오이거나 숨은 칸이다 */
      Array.prototype.forEach.call(F.querySelectorAll('input[name=repo]:checked:not(:disabled),input[type=hidden][name=repo],input[name=home],input[name=home_key],input[name=factory],input[name=seed]'),
        function(c){ fd.append(c.name, c.value); });
      files.forEach(function(x){ fd.append('files', x.f, x.name); fd.append('note', x.note || ''); });
      var st = stepList(files.length, a === 'launch');
      drawSteps(st); draw();
      post(F.getAttribute('action'), fd).then(function(r){
        unmark();                     /* 어떤 답이든 받았다 — 「담겼는지 모른다」가 아니다 */
        if (r && r.filed) { already(r.filed, r.why, r.gone || []); return; }
        if (r && !r.issue && r.gone) tellMade(0, FAC, SEED, r.gone);
        if (!r || !r.issue) { mode = 'edit'; drawSteps(null); say((r && r.why) || '담지 못했다'); draw(); late((r && r.why) || '담지 못했다'); return; }
        iid = r.issue; home = r.home || ''; warn = r.warn || ''; st[0][1] = 1;
        made(iid);
        applyUpload(files, r);
        if (files.length) st[1][1] = (r.failed || []).length ? -1 : 1;
        if ((r.failed || []).length) { remember(r, r.failed.length); drawSteps(st); failState(); return; }
        if (a === 'launch') {
          st[st.length - 1][1] = r.launched || r.waiting ? 1 : -1; drawSteps(st);
          if (r.launched) launched(r); else if (r.waiting) finish('waiting', r); else launchFail(r);
          return;
        }
        drawSteps(st);
        finish(a === 'toclaude' ? 'toclaude' : a === 'refine' ? 'refine' : 'save', r);   /* 다듬어 담기는 서버가 첨부를 올린 뒤 다듬는 세션을 이미 띄웠다 */
      }, netFail);
    }
    function retry(){
      var todo = files.filter(function(x){ return !x.up; }), t = titleOf(T.value);
      if (!todo.length) { mode = 'sending'; draw(); afterFiles({issue: iid, title: t}); return; }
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
        afterFiles({issue: iid, title: t});
      }, function(){ st[1][1] = -1; drawSteps(st); todo.forEach(function(x){ if (!x.up) x.why = '보내지 못했다'; }); failState(); });
    }
    function skipFail(){
      files = files.filter(function(x){ return x.up; });
      mode = 'sending'; say(''); draw();
      afterFiles({issue: iid, title: titleOf(T.value)});
    }
    function act(a){
      if (mode === 'sending' || (FAC || SEED) && a === 'refine') return;      /* 다듬는 세션은 원 이슈를 닫는다 — 올린 공장값과 정리한 글이 번호를 잃는다 */
      if (justSet()) return;
      if (a === 'next') { if (mode === 'lfail' && more()) onward(NEXT); return; }
      if (a === 'retry') { retry(); return; }
      if (a === 'skipfail') { skipFail(); return; }
      if (a === 'resend') { mode = 'edit'; send(lastAct || 'save'); return; }
      if (mode !== 'edit') return;
      if (!headOf()) { say('첫 줄(제목)을 먼저 적는다'); draw(); say(''); try { T.focus(); } catch (e) {} return; }
      var lim = limits(files.map(function(x){ return x.size; }), MAXF, MAXT, MAXN);
      if (lim.over || lim.count) { draw(); return; }
      /* 200MB 넘는 줄은 판에서 뺀다 — 넣는 순간 「올리지 못했다」로 보였고 보내지 않는다 */
      files = files.filter(function(x, k){ return !lim.errs[k]; });
      save();
      send(a);
    }

    /* ── 사건(폼 안에서만) ── */
    F.addEventListener('submit', function(e){
      e.preventDefault();
      var s = e.submitter;
      act(s && s.getAttribute('data-ni-act') || (mode === 'fail' ? 'retry' : mode === 'net' ? 'resend' : primary()));
    });
    F.addEventListener('click', function(e){
      var t = e.target;
      if (t.closest('[data-ni-unsure-x]')) { e.preventDefault(); var gone1 = +t.closest('[data-ni-unsure-x]').getAttribute('data-ni-unsure-x'); setSends(sends().filter(function(o){ return o.at !== gone1; })); drawMarks(); return; }
      if (t.closest('[data-ni-each]')) { split(); return; }
      var rm = t.closest('[data-ni-rm]');
      if (rm) { var k = +rm.getAttribute('data-ni-rm'), x = files[k]; if (x && x.url) try { URL.revokeObjectURL(x.url); } catch (er) {} files.splice(k, 1); save(); draw(); return; }
      var b = t.closest('button[type=button][data-ni-act]');
      if (b) { e.preventDefault(); act(b.getAttribute('data-ni-act')); }
    });
    F.addEventListener('input', function(e){
      var t = e.target;
      if (t === T) {
        if (mode === 'sending') { T.value = sent; return; }      /* 누른 순간 조합 중이던 글자가 뒤늦게 든다 */
        touched = true; save(true);
        if (whereC && !away && T.value) { if (!(wh && wh.path)) keepWhere(screenNow()); else if (ND.get(KWF) !== JSON.stringify(wh)) keepWhere(wh); }
        if (mode === 'edit') say(''); draw(); return;
      }
      if (t.hasAttribute && t.hasAttribute('data-ni-note')) { var x = files[+t.getAttribute('data-ni-note')]; if (x) { x.note = t.value; if (!iid && !taken) keepNotes(); } }
    });
    function keepWhere(w){ wh = {path: w.path, title: w.title, off: !whereC.checked}; ND.set(KWF, JSON.stringify(wh)); }
    if (whereC) whereC.addEventListener('change', function(){ keepWhere(whereOf()); });
    T.addEventListener('compositionstart', function(){ composing = true; });
    T.addEventListener('compositionend', function(){ composing = false; });
    T.addEventListener('focus', function(){ if (env && env.raise) env.raise(); });
    F.addEventListener('keydown', function(e){
      /* 설명 칸의 Enter 는 폼 암묵 제출이다 — 막는다 */
      if (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && e.target && e.target.hasAttribute && e.target.hasAttribute('data-ni-note')) e.preventDefault();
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

    /* 저장소를 바꾸면 접이 머리를 그 저장소의 띄우기 줄(`template`, `repo_pick.fold`)로 갈아 끼운다 — `web/inbox.js` 와 같은 꼴 */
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
    if (rf) { rf.addEventListener('change', repoLine); repoLine(); }

    /* 다른 화면이 채워 온 본문(여기서 묻기, 이슈 #20628) — 첫 줄(제목)은 비우고 커서를 거기 둔다. 쓰던 글이 있으면 그 뒤에 잇는다. 보내는 중이면 끝난 뒤에 넣는다.
       저장된 초안이 다른 창의 것이면 기기에서 기다린다 — 여기 넣으면 그 글을 밀어낸다 */
    function fill(t){
      if (mode === 'sending') { later += (later ? '\n\n' : '') + t; return; }
      var own = ND.get(KD), had = T.value.trim();
      if (own !== null && own !== mine) { later = t; park(); drawMarks(); return; }
      T.value = had ? T.value.replace(/\s+$/, '') + '\n\n' + t : '\n\n' + t;
      T.dispatchEvent(new Event('input', {bubbles: true}));
      if (gone) return;
      T.focus({preventScroll: true});
      try { T.setSelectionRange(0, 0); } catch (e) {}
      T.scrollTop = 0;
    }

    moved(); draw();
    return {
      form: F, q: q,
      /* 공장값 창과 정리한 글로 채운 창의 글은 채운 것이다 — 손대지 않았으면 빈 칸과 같다. 닫고 더 담거나 값을 바꾼 뒤 다시 열면 새로 채운 글이 선다 */
      state: function(){ return {text: (FAC || SEED) && T.value === T.defaultValue ? '' : T.value, files: files.length, mode: mode, composing: composing}; },
      mode: function(){ return mode; },
      fill: fill,
      /* 문서가 떠난다 — 답은 이제 아무도 못 듣는다 */
      cut: function(){
        if (beat) { still(); markSend(false); }
        if (later) park();      /* 보낸 글에 붙이면 그 글을 두 번 담게 된다 */
      },
      /* `first` — 막 선 폼이다. 여럿을 채운 창은 데스크톱에서 제목 줄을 골라 두고, 폰에서 차례로 넘어온 것은 자판이 안 뜨게 채운 줄에 둔다 */
      focus: function(first){
        if (first && quiet && seedL && phone()) { seedL.setAttribute('tabindex', '-1'); seedL.focus({preventScroll: true}); return; }
        if (mode === 'fail' || mode === 'lfail' || mode === 'net') { var b = bt.querySelector('.pri'); if (b) { b.focus(); return; } }
        try { T.focus({preventScroll: true}); var n = T.value.length, pickT = first && each && !phone() && T.value === T.defaultValue;
          T.setSelectionRange(pickT ? 0 : n, pickT ? (T.value + '\n').indexOf('\n') : n); if (pickT) T.scrollTop = 0; } catch (e) {}
      },
      files: addFiles,
      where: drawWhere,
      /* 빌려준 것(`lent`)만 도로 뺀다 — 글은 끝이 그대로일 때만 */
      drop: function(fl, t){
        files = files.filter(function(x){
          if (fl.indexOf(x.f) < 0) return true;
          if (x.url) try { URL.revokeObjectURL(x.url); } catch (e) {}
          return false;
        });
        save();
        if (t && T.value.slice(-t.length) === t) { T.value = T.value.slice(0, -t.length).replace(/\n\n$/, ''); T.dispatchEvent(new Event('input', {bubbles: true})); }
        draw();
      },
      hover: function(on){ if (drop) drop.classList.toggle('on', !!on); },
      /* 새 조각을 받았는데 바꿔 끼우지 않는다 — 띄우기 안내 줄과 채운 단추 갈래만 새 값으로(설계서 9절) */
      refresh: function(G){
        ['data-ni-primary', 'data-ni-after'].forEach(function(a){ var v = G.getAttribute(a); if (v != null) F.setAttribute(a, v); });
        var m = G.querySelector('.ni-meta'); if (m) metaText = m.textContent;
        draw();
      },
      /* 창을 닫았다(설계서 9절 「닫으면」 칸) */
      closed: function(how){
        if (mode === 'sending') over = true;
        if (typed() && how !== 'done') ND.set(KQ, JSON.stringify({q: q || '', k: KD}));
        if (mode === 'fail') {
          var bad = files.filter(function(x){ return !x.up; }).length, t = titleOf(T.value);
          remember({issue: iid, title: t}, bad);
          var dl = doneLines('failclose', {issue: iid, title: t}, bad);
          dl.href = B + dl.href;
          toast(dl);
          clearDraft(); draw();
          return;
        }
        if (taken) { taken = false; clearDraft(); draw(); return; }
        if (mode === 'lfail' || mode === 'net') { mode = 'edit'; say(''); drawSteps(null); draw(); return; }
        if (mode === 'edit' && how !== 'done' && how !== 'swap' && how !== 'leave' && typed()) {
          toast({head: '쓰던 글은 남겨 두었다 — ' + (phone() ? '＋ 의 「새 이슈」로 다시 연다' : 'n 으로 다시 연다'), line: ''}, feel('note', 4000));
        }
      },
      scope: function(w){
        if (!rf) return;
        var key = (w === 'all' || w === 'undecided') ? '' : w;
        var to = key && rf.querySelector('input[name=repo][value="' + key.replace(/"/g, '') + '"]:not(:disabled)');
        to = to || rf.querySelector('input[name=repo][value=""]');
        if (to) { to.checked = true; repoLine(); }
      }
    };
  }

  /* ── 창 몸 — 받는 중·못 받음 ── */
  function loading(){
    slot.innerHTML = '<p class="ni-hint niw-load" role="status">' + ic('progress_activity', 'ni-spin') + '새 이슈 창을 받는 중</p>';
  }
  /* 차례 가운데의 것이면 몇째인지 말하고 다음 것으로 갈 수 있다. 이미 이슈로 간 것(`no` 는 그 번호)은 다시 받아도 같아 그 이슈로 가는 길을 세운다 */
  function loadErr(why, q, status, no, gone){
    var L = left(), text = (q ? L && L.q === q && ND.get(L.k) : ND.get(draftKeys(null, '')[0])) || '', c = queueOf(q);
    var skip = !!c.next && (status === 404 || status === 409);      /* skip — 다시 받아도 안 열린다 */
    var ks = ' aria-keyshortcuts="Control+Enter"', again = '<button class="ni-btn' + (skip ? '' : ' pri') + '" type="button" data-niw-reload' + (skip ? '' : ks) + '>' + ic('replay') + '다시 받기</button>';
    if (no) again = '<a class="ni-btn' + (skip ? '' : ' pri') + '" data-ni-open-issue href="' + esc((env.base || '') + '/issues/' + no) + '">이슈 열기</a>';
    slot.innerHTML = '<div class="niw-lerr"><p class="ni-alert" role="alert">' + ic('warning') + '<span>' + (c.of ? c.of + '건 중 ' + c.nth + '번째를 열지 못했다' : '새 이슈 양식을 받지 못했다') + ' — ' + esc(why) + '</span></p>'
      + (text ? '<label class="ni-hint" for="niw-keep">쓰던 글 — 남아 있다</label><textarea id="niw-keep" class="niw-keep" readonly rows="6">' + esc(text) + '</textarea>' : '')
      + '<div class="ni-bt">' + (text ? '<button class="ni-btn" type="button" data-niw-copy>' + ic('content_copy') + '글 복사</button>' : '') + again
      + (c.next ? '<button class="ni-btn' + (skip ? ' pri' : '') + '" type="button" data-niw-next' + (skip ? ks : '') + '>다음 건으로</button>' : '') + '</div></div>';
    setAt = Date.now();
    if (quiet && canFocus()) { var b = slot.querySelector('.pri'); if (b) b.focus(); }      /* 누른 단추가 걷혔다 */
    if (no || (gone && gone.length)) tellMade(no, false, c.seed, gone);
  }
  function copyText(){
    var t = slot.querySelector('.niw-keep'); if (!t) return;
    var v = t.value;
    function old(){ try { t.select(); doc.execCommand('copy'); } catch (e) {} }
    try { if (W.navigator && navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(v).catch(old); else old(); } catch (e) { old(); }
  }
  /* 창 몸에서 받는 키(설계서 11절) — Esc 는 창 안 초점일 때만 창을 닫고, Ctrl+Enter 는 그 상태의 채운 단추. 둘 다 키 층보다 먼저 받고 막는다 */
  function wireSlot(){
    var root = slot.closest ? (slot.closest('.niw') || slot) : slot;
    if (wired === root) return;
    wired = root;
    root.addEventListener('keydown', function(e){
      if (e.key === 'Escape') {
        if (e.isComposing || e.keyCode === 229) return;
        /* 화면 마킹이 켜져 있으면 마킹이 맨 위 층이다 — 창은 비켜 Esc 를 마킹(문서 단계)에 넘긴다(dev-standards 「겹친 층」) */
        var od = root.ownerDocument;
        if (od && od.documentElement.classList.contains('marking')) return;
        var take = W._kb0 && W._kb0.takeEsc ? W._kb0.takeEsc(e) : (!e.defaultPrevented && (e.preventDefault(), true));
        if (!take) return;
        e.stopPropagation();
        if (env) env.close('key');
        return;
      }
      if (!e.repeat) held = false;
      /* 누른 채로 둔 Enter — 차례의 다음 것을 보지도 않고 담거나 그 글에 빈 줄을 넣는다. 글 칸에서 새로 누른 것의 되풀이만 둔다 */
      if (e.key === 'Enter' && e.repeat && (held || e.ctrlKey || e.metaKey || e.target.closest('button,a'))) { e.preventDefault(); e.stopPropagation(); return; }
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && !e.isComposing) {
        e.preventDefault(); e.stopPropagation();
        var F = cur && cur.form.parentNode === slot ? cur.form : null, b = F ? F.querySelector('button[type=submit]:not(:disabled)') : null;
        if (b) { if (F.requestSubmit) F.requestSubmit(b); else b.click(); return; }
        var r = slot.querySelector('.niw-lerr button.pri'); if (r) r.click();
      }
    });
    slot.addEventListener('click', function(e){
      var t = e.target;
      if (!t || !t.closest) return;
      if (t.closest('[data-niw-reload]')) { e.preventDefault(); fetchFrag(env ? env.q || '' : ''); return; }
      if (t.closest('[data-niw-next]')) { e.preventDefault(); if (!justSet()) { pend = null; go(queueOf(env.q).next); } return; }      /* 여기 놓은 파일은 못 연 그것의 것이다 */
      if (t.closest('[data-niw-copy]')) { e.preventDefault(); copyText(); }
    });
    slot.addEventListener('dragover', function(e){ if (cur && cur.hover) cur.hover(true); });
    slot.addEventListener('dragleave', function(e){ if (cur && cur.hover && !e.relatedTarget) cur.hover(false); });
    slot.addEventListener('drop', function(){ if (cur && cur.hover) cur.hover(false); });
    doc.addEventListener('wd:scope', function(e){ if (cur && !isOpen()) cur.scope((e.detail && e.detail.word) || ''); });
  }
  function put(F, css){
    slot.innerHTML = '';
    css.forEach(function(x){ slot.appendChild(x); });
    slot.appendChild(F);
  }
  /* 떨어져 있던 앞 폼을 되세운다 — 받는 틈에 놓은 파일을 붙이고, 누가 다른 칸으로 옮기지 않았으면 글 칸에 선다. 건넨 글은 이미 서 있던
     폼에도 붙인다 — 다시 받기가 실패해도 다음에 열 때까지 미루지 않는다 */
  function standAgain(css){
    if (cur.form.parentNode !== slot) {
      put(cur.form, css);
      if (pend) { cur.files(pend); pend = null; }
      if (canFocus()) cur.focus();
    }
    if (fillText) { cur.fill(fillText); fillText = ''; }
  }
  /* 앞 폼이 다른 것의 것이다 — 새 조각이 올 때까지 세워 두면 그 사이의 Ctrl+Enter 와 「담기만」이 앞의 것을 담는다(이슈 #20856). 보내는 중인 것은
     그대로 둔다. 친 글은 칠 때마다 초안에 적어 걷어도 남는다 */
  function stale(q){ return !!cur && cur.q !== q && cur.mode() !== 'sending'; }
  /* 조각을 받는다 — 창을 열 때마다 새로 받는다(판단 7). 같은 것의 앞 폼이 있으면 그대로 보이다가 바꿔 끼우기 규칙대로 */
  function fetchFrag(q){
    var my = ++seq, url = (env.base || '') + '/issues/new?frag=1&back=' + encodeURIComponent(env.back ? env.back() : '') + (q ? '&' + q : '');
    if (!cur || stale(q)) loading();
    W.fetch(url, {credentials: 'same-origin', headers: {Accept: 'text/html'}}).then(function(r){
      return r.text().then(function(t){ return {ok: r.ok, status: r.status, text: t}; });
    }).then(function(a){
      if (my !== seq) return;
      var box = doc.createElement('div');
      box.innerHTML = a.text;
      var F = a.ok ? box.querySelector('form.ni') : null;
      if (!F) {
        var no = box.querySelector('[data-filed]'), lostE = box.querySelector('[data-gone]'), filed = a.status === 409, L;
        /* 이미 이슈로 간 것이다 — 닫아 둔 폼을 되세우면 끝난 것을 또 쓰게 되고, 들고 있으면 닫을 때 그 글을 다시 표지로 남긴다 */
        if (filed && cur && cur.q === q && cur.mode() === 'edit') { if (unhook) unhook(); unhook = cur = null; }
        if (cur && cur.q === q) { standAgain([]); return; }   /* 앞 폼이 선다 — 보내기는 그대로 된다 */
        loadErr(a.ok ? '양식이 비었다' : (box.textContent || '').trim() || '서버가 ' + a.status + ' 로 답했다', q, a.status, no ? +no.getAttribute('data-filed') : 0,
          ((lostE && lostE.getAttribute('data-gone')) || '').split(',').filter(Boolean));
        L = a.status === 404 || filed ? left() : null;
        if (L && L.q === q) ND.set(KQ, null);      /* 채워 온 까닭이 그새 풀렸다 — 글은 방금 보였고, 다음에 열면 빈 창이다 */
        return;
      }
      var css = Array.prototype.slice.call(box.querySelectorAll('link[rel=stylesheet],style'));
      var swap = !cur || (cur.q !== q ? cur.mode() !== 'sending' : swapOk(cur.state()));
      if (swap) {
        var had = cur && slot.contains(doc.activeElement) && cur.form.contains(doc.activeElement);
        put(F, css);
        cur = mount(F, q); setAt = Date.now();
        if (pend) { cur.files(pend); pend = null; }
        if (quiet && isOpen()) lift();
        if (had || canFocus()) cur.focus(true);
        if (fillText) { cur.fill(fillText); fillText = ''; }
      } else {
        standAgain(css);
        cur.refresh(F);
      }
    }, function(){
      if (my !== seq) return;
      if (cur && cur.q === q) { standAgain([]); return; }
      loadErr('연결을 확인한다', q);
    });
  }
  /* 받은 폼에 초점을 줘도 되나 — 창이 열려 있고, 그사이 사람이 창 밖 다른 칸으로 옮기지 않았다(바탕·창 안·연 자리면 준다) */
  function canFocus(){
    if (!isOpen()) return false;
    var a = doc.activeElement, root = slot && slot.closest ? slot.closest('.niw') || slot : slot, o = env && env.origin ? env.origin() : null;
    /* 연 자리는 사람이 연 때(키·누름)만 — 주소 `#new` 로 연 것은 사람이 그사이 고른 칸이 연 자리로 잡힌다 */
    return !a || a === doc.body || a === doc.documentElement || !!(root && root.contains(a)) || !!(o && env.how !== 'hash' && (a === o.el || a === o.fr));
  }
  function isOpen(){ var s = W.wdSecWin; return !!(s && s.isNewOpen && s.isNewOpen()); }
  /* 창 틀이 연다 — `sl` 은 창 몸 자리, `en` 은 환경(창 틀 `envOf`) */
  function attach(sl, en){
    env = en; away = !!en.lend; gone = quiet = false;
    if (cur) cur.where();
    if (slot !== sl) { slot = sl; wired = null; }
    wireSlot();
    var q = en.q || '', L = q || en.text || en.lend ? null : left();
    if (L) q = L.q;                        /* 「쓰던 글은 남겨 두었다 — ＋ 의 「새 이슈」로 다시 연다」의 그 글(이슈 #20680) */
    en.q = q;                              /* 「다시 받기」도 같은 것을 받는다 */
    if (cur && cur.form.parentNode === slot && !stale(q)) cur.focus();
    if (en.text) fillText = en.text;
    /* 「어디에 넣을까」(web/share.js)가 건넨 것 — 안 담고 닫으면 도로 뺀다. 그 화면에서 다른 자리를 고르면 거기에 다시 들어간다 */
    if (en.lend && !lent) lent = {files: en.files || [], text: en.text || ''};
    fetchFrag(q);
    if (en.files && en.files.length) { if (cur && cur.form.parentNode === slot) cur.files(en.files); else pend = en.files; }
  }
  if (W.addEventListener) W.addEventListener('pagehide', function(){ if (cur) cur.cut(); });
  W.WdNewIssue = {
    attach: attach,
    isOpen: isOpen,
    focus: function(){ if (cur) cur.focus(); },
    fill: function(t){ if (cur && slot && cur.form.parentNode === slot) cur.fill(t); else fillText = t; },      /* 떨어진 폼은 다른 것의 것이다 */
    files: function(fs){
      if (!fs || !fs.length) return;
      if (cur && slot && cur.form.parentNode === slot) { cur.files(fs); if (cur.hover) cur.hover(false); } else pend = fs;
    },
    /* 빌려준 것을 도로 뺀다 → 뺄 것이 더 없나. 보내는 중이면 안 빼고 false 다 — 담기면 `made` 가 비우고, 못 담았으면 다음에 닫거나 다른 자리를 고를 때 뺀다 */
    unlend: function(){
      if (!lent) return true;
      if (cur && cur.mode() === 'sending') return false;
      if (pend === lent.files) pend = null;
      fillText = '';
      if (cur) cur.drop(lent.files, lent.text);
      lent = null;
      return true;
    },
    sends: function(){ return !!cur && cur.mode() === 'sending'; },
    onClose: function(how){
      gone = true;
      this.unlend();
      if (cur) cur.closed(how);
    }
  };
})();
