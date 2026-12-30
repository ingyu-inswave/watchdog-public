(function(){
  /* 결정 파일 답 보내기 공용(이슈 #2403 판 2, 그림이 아닌 파일은 #20600) — 대화 결정 카드(web/deccard.js)와 공유 결정 판(web/decpanel.js)이 같이 쓰는 몫.
     이 파일과 deccard.js·decpanel.js 의 `imgs`·「그림 답」은 붙인 파일 모두를 말한다 — 그림이 아닌 파일도 같은 길로 나가고, 칸의 생김새와
     종류를 가려 세는 글(`gotText`)만 `isImage` 로 갈린다.
     그림이 붙은 답은 XHR multipart(`/decisions/<id>/answer` + `img` 파트)로 바로 간다(beacon 은 파일을 못 싣는다, 판단 21).
     받아짐 판정(판단 43, 판 1 이탈): 머리를 받았을 때 status 200 이고 302 를 따라 결정 화면(`/decisions`) 경로에 닿았다 →
     본문은 끊는다. 로그인 화면으로 간 것을 받아짐으로 읽지 않게 경로까지 본다. 그래서 그림 답에는 `back` 을 싣지 않는다 —
     `back` 이 있으면 서버가 다른 화면으로 돌려보내 받아짐을 못 읽는다(`decisions._back`).
     보내기 바로 앞 확인(`check`): `handle_answer` 는 열린 결정인지 보지 않아 두 번 가면 덮어쓴다 — 대화 카드 조각을 다시 받아 그
     결정이 아직 열렸을 때만 보낸다. 실패·멈춤·이미 답함 글(판단 21 문구)도 여기 하나다.
     쓰던 답을 이 기기에 남기는 저장(`draft`, 이슈 #20683)도 여기 하나다 — 폰 「공유」(web/share.js)와 결정 화면도 그것만 쓴다.
     「제안대로 고르기」가 채울 칸(`fills`)과 머리 일괄 단추 글(`headLabel`)도 두 화면이 같은 규칙이라 여기 하나다(이슈 #20056).
     싣는 차례: 이 파일이 먼저, 그다음 deccard.js·decpanel.js(둘 다 실리자마자 `window.esqDecSend` 를 읽는다). */
  if (window.esqDecSend) return;

  var STOP = '올리기를 멈췄다 — 답도 파일도 나가지 않았다(올리던 것은 관제소가 버린다). 고른 파일과 글은 그대로 있다';
  var GONE = '이 결정은 다른 곳에서 이미 답했다 — 보내지 않았다';
  var CUT = '연결이 끊겼다';

  /* 0.1MB 가 안 되면 KB 로 — 로그·문서는 작아 「0.0MB」로만 보였다(이슈 #20600) */
  function mb(n){ return n > 0 && n < 104858 ? Math.max(1, Math.round(n / 1024)) + 'KB' : (n / 1048576).toFixed(1) + 'MB'; }
  /* 실패 글(판단 21) — n: 남은 파일 수. 파일이 없으면 보기·글 꼴(판 1 이탈) */
  function failText(why, n){
    return '보내지 못했다 — ' + why + '. ' + (n
      ? '답도 파일도 나가지 않았다. 고른 파일 ' + n + '개와 글은 그대로 있다 — 보내기 단추로 다시 보낸다'
      : '답이 나가지 않았다. 고른 보기와 글은 그대로 있다 — 보내기 단추로 다시 보낸다');
  }
  /* 302 를 따라 닿은 주소가 결정 화면인가 */
  function landed(url){
    var WDB = window.WD_BASE || '';
    try { return new URL(url, location.href).pathname.replace(/\/+$/, '') === WDB + '/decisions'; } catch (x) { return false; }
  }
  /* 오류 본문 → 까닭 글. 서버 `_page` 는 카드 하나(`.card`)에, `handle_answer` 의 거절은 맨 글이다 */
  function causeOf(status, text){
    var S = window.wdSecret, gate = S && S.answered(status, text);      /* 비밀값으로 보여 막힌 답(이슈 #20765) — 화면 한 장이라 글을 긁으면 단추 이름까지 딸려 온다 */
    if (gate) return gate.said;
    var t = '';
    try {
      var doc = new DOMParser().parseFromString(String(text || ''), 'text/html'), c = doc.querySelector('.card');
      if (c) t = c.textContent;
      else if (doc.body && !doc.body.firstElementChild) t = doc.body.textContent;
    } catch (x) { t = ''; }
    t = String(t || '').replace(/\s+/g, ' ').trim();
    if (t.length > 200) t = t.slice(0, 199) + '…';
    return t || '서버가 받지 않았다(' + status + ')';
  }
  /* 로그인 화면으로 돌려보내진 답인가 — 200 이라 그대로 읽으면 「결정이 없다」·「고쳤다」로 읽힌다. 규칙은 web/keep.js 에 있다(셸 번들이라 이
     파일보다 늦게 실린다) */
  function lost(r){ var K = window.wdKeep; return !!r.redirected && !!K && K.pure.away(r.url); }
  /* 그 결정이 아직 열렸나 — src: 대화 카드 조각 주소. then(열림 true|아님 false|못 받음 null, 조각 글).
     못 재면 보낸다 — 연결이 끊겼으면 보내기도 끊김으로 실패한다 */
  function check(src, did, then){
    fetch(src, {credentials: 'same-origin'}).then(function(r){
      if (!r.ok || lost(r)) throw new Error(String(r.status));
      return r.text();
    }).then(function(html){
      var tpl = document.createElement('template');
      tpl.innerHTML = String(html);
      var a = tpl.content.querySelector('article.dc-d[data-did="' + did + '"]');
      then(!!a && a.getAttribute('data-state') === 'open', html);
    }).catch(function(){ then(null, null); });
  }
  /* 그림 답 하나 — o: {url, pairs([[이름, 값]…]), files([File]), onProgress(올린 바이트, 합계), onOk, onFail(까닭), onStop}.
     돌려주는 손잡이의 `stop()` 이 [그만]이다. 끝 표식을 먼저 단다: `abort()` 는 'abort' 앞에 readyState 4(status 0) 를 한 번 더
     알려 끊김으로 읽힌다 */
  function upload(o){
    var total = o.files.reduce(function(t, f){ return t + (f.size || 0); }, 0), end = '';
    var fd = new FormData();
    o.pairs.forEach(function(kv){ fd.append(kv[0], kv[1]); });
    o.files.forEach(function(f){ fd.append('img', f, f.name || 'image.png'); });
    var x = new XMLHttpRequest(), next = null;
    x.open('POST', o.url);
    x.upload.onprogress = function(e){
      if (end) return;
      if (e.lengthComputable && o.onProgress) o.onProgress(Math.min(total, e.loaded * total / Math.max(1, e.total)), total);
    };
    x.onreadystatechange = function(){
      if (end || x.readyState < 2) return;
      if (x.status === 200 && x.responseURL && landed(x.responseURL)) { end = 'ok'; try { x.abort(); } catch (y) {} o.onOk(); return; }
      if (x.readyState !== 4) return;
      end = 'bad';
      var S = window.wdSecret, gate = S && S.answered(x.status, x.responseText), tk = o.pairs.filter(function(kv){ return kv[0] === 'token'; })[0];
      var fail = function(){ o.onFail(x.status ? causeOf(x.status, x.responseText) : CUT); };
      if (!gate) { fail(); return; }
      /* 비밀값으로 보여 막혔다(이슈 #20765) — 아무것도 저장되지 않았다. 「그대로 보낸다」면 같은 답을 처음부터 다시 올린다 */
      S.ask(gate, {verb: '보낸다', token: tk ? tk[1] : '', n: o.files.length}).then(function(how){ if (how === 'allow') next = upload(o); else fail(); });
    };
    x.onerror = function(){ if (!end) { end = 'bad'; o.onFail(CUT); } };
    x.onabort = function(){ if (!end) { end = 'stop'; if (o.onStop) o.onStop(); } };
    x.send(fd);
    return {total: total, stop: function(){
      if (next) { next.stop(); return; }
      if (end) return;
      end = 'stop';
      try { x.abort(); } catch (y) {}
      if (o.onStop) o.onStop();
    }};
  }
  /* 그림 파일인가 — 형식 표가 HEIC 를 비워 두는 브라우저가 있어 이름도 본다. SVG 는 서버가 파일로 받는다(`sessionchat.sniff`) */
  function isImage(f){ return /^image\/(?!svg)/.test(f.type || '') || /\.(heic|heif)$/i.test(f.name || ''); }

  /* ── 상한·형식(이슈 #2403 판 3, 판단 23 = 2회차 판단 11·12) ── 대화 카드와 공유 판 파일 줄이 같이 쓴다 */
  /* 상한 값 — 서버가 조각·판에 싣는다(`issue_file.MAX_UPLOAD_FILES`·`MAX_UPLOAD_BYTES` → `data-max-n`·`data-max-bytes`).
     싣지 않았으면 0(재지 않는다) — 스크립트에 수를 따로 적지 않는다 */
  function limitsOf(el){
    var g = function(n){ var v = el && el.getAttribute ? +el.getAttribute(n) : 0; return v > 0 ? v : 0; };
    return {n: g('data-max-n'), bytes: g('data-max-bytes')};
  }
  function sum(files){ return (files || []).reduce(function(t, f){ return t + ((f && f.size) || 0); }, 0); }
  /* 넘었나 — 넘었으면 막는 줄 글(그 결정의 보내기가 잠긴다), 아니면 '' */
  function overText(files, lim){
    files = files || []; lim = lim || {};
    if (lim.n && files.length > lim.n) return '한 번에 ' + lim.n + '개까지 보낸다 — ' + (files.length - lim.n) + '개를 빼야 답이 나간다';
    if (lim.bytes && sum(files) > lim.bytes) return '파일 합계가 ' + Math.round(lim.bytes / 1048576) + 'MB 를 넘는다 — 몇 개를 빼야 답이 나간다';
    return '';
  }
  /* 「n / <상한>개」 — 상한을 모르면 「n개」 */
  function countText(n, lim){ return n + (lim && lim.n ? ' / ' + lim.n : '') + '개'; }
  /* HEIC·HEIF 인가 — 이름이나 형식 표로(형식 표가 빈 브라우저가 있다) */
  function isHeic(f){ return /^image\/hei[cf](-sequence)?$/i.test((f && f.type) || '') || /\.(heic|heif)$/i.test((f && f.name) || ''); }
  /* 칸에 적을 형식 — 이름 꼬리, 없으면 형식 표 뒤쪽(「image/heic」 → HEIC), 그래도 없으면 「그림」. 영숫자만 남겨 그대로 HTML 에 싣는다 */
  function fmtOf(f){
    var m = /\.([A-Za-z0-9]{1,8})$/.exec((f && f.name) || '');
    if (m) return m[1].toUpperCase();
    var t = /^image\/([A-Za-z0-9]{1,8})/.exec((f && f.type) || '');
    return t ? t[1].toUpperCase() : '그림';
  }
  /* 붙인 것을 종류로 센 글 — 「그림 2장 · 파일 1개」, 없는 쪽은 뺀다(서버 `decisions.count_label` 과 같은 글) */
  function gotText(files){
    var n = (files || []).length, p = (files || []).filter(isImage).length;
    return (p ? ['그림 ' + p + '장'] : []).concat(n > p ? ['파일 ' + (n - p) + '개'] : []).join(' · ');
  }
  /* 그림이 아닌 파일의 칸 속(이슈 #20600) — 아이콘(부르는 쪽 `icon`)·이름·크기. 긴 이름은 두 줄에서 잘리고 전문은 툴팁이다 */
  function fileHtml(ic, f, esc){ return '<span class="np nf">' + ic + '<b>' + esc((f && f.name) || '이름 없음') + '</b><span>' + mb((f && f.size) || 0) + '</span></span>'; }
  var NOPREV = '미리보기를 못 하는 형식이다 — 보내면 관제소가 JPEG 로 바꾼다';
  /* 그림 묶음 알림 줄 — HEIC·HEIF 가 있으면 「HEIC n장은 미리보기 없이 보낸다 — 관제소가 JPEG 로 바꾼다」, 없으면 '' */
  function heicNote(files){
    var h = (files || []).filter(isHeic);
    if (!h.length) return '';
    var lab = h.every(function(f){ return fmtOf(f) === 'HEIF'; }) ? 'HEIF' : 'HEIC';
    return lab + ' ' + h.length + '장은 미리보기 없이 보낸다 — 관제소가 JPEG 로 바꾼다';
  }
  /* 미리보기를 못 그린 칸 속(아이콘은 부르는 쪽이 앞에 붙인다) — 형식 굵게 · 크기 */
  function npHtml(f){ return '<b>' + fmtOf(f) + '</b><span>' + mb((f && f.size) || 0) + '</span>'; }

  /* ── 제안대로 고르기(이슈 #20056 판단 14~17·22·32) ── */
  /* 이 결정에서 채울 칸 {필드: 값}, 없으면 null(판단 15·16) — 밀어 두지 않았고 제안이 있고 아직 다 고르지 않은 결정만. 묶음은 물음
     단위라 사람이 고른 물음은 두고 빈 물음만 채운다. 다른 보기·현 상태 유지·글·파일이 있으면 이미 사람이 답한 것이라 덮지 않는다.
     제안이 현 상태 유지면 그 상자({sq: 번호})다. m: {sq, parked}, b: {kind, n, prop(제안이 있다), propv(제안 값 — 서버 `data-sug`),
     picked, fields(고른 칸), sq, text, imgs} — 공유 판 `state`, 대화 카드 `pick` 이 짓는다 */
  function fills(m, b){
    if (m.parked || !b.prop || b.text || b.imgs > 0 || b.sq || (b.fold && b.need) || (b.kind !== 'free' && b.picked >= b.n)) return null;
    if (b.kind === 'bundle') {
      var out = {}, v = b.propv.split(',');
      for (var i = 0; i < b.n; i++) if (b.fields['b' + i] == null) out['b' + i] = v[i];
      return out;
    }
    return m.sq && String(m.sq) === b.propv ? {sq: b.propv} : {opt: b.propv};
  }
  /* 머리 일괄 단추(서버 `decision_panel.FILL`·`UNFILL` 과 같은 글) — fill: 채울 결정 수, filled: 채운 물음이 있는 결정 수, one: 결정이
     하나뿐이라 건수를 말하지 않는다(대화 카드의 묶음 결정). 더 채울 것이 있으면 고르기가 먼저다. 둘 다 없으면 null(숨긴다) */
  function headLabel(fill, filled, one){
    if (fill) return {act: 'fill', text: one ? '제안대로 고르기' : '제안대로 ' + fill + '건 고르기',
                      tip: (one ? '빈 물음을' : '빈 결정 ' + fill + '건을') + ' 세션 제안으로 고르고 보낼 답을 보인다 — 아직 보내지 않는다'};
    if (filled) return {act: 'clear', text: one ? '채운 것 비우기' : '채운 ' + filled + '건 비우기',
                        tip: '제안으로 채운 것만 비운다 — 직접 고르고 쓴 답은 그대로다'};
    return null;
  }

  /* ── 글·파일이 가는 갈래와 나가는 칸(이슈 #20683) ── 대화 카드와 행 판이 같은 초안에서 같은 본문을 내게 규칙이 여기 하나다.
     s: {kind, n(물음 수), picked(고른 수), sq(현 상태 유지를 켰다), sqv(그 번호), fields({b0…}·{opt})} — 카드 `pick`, 판 `state` 가 짓는다 */
  function complete(s){ return !!s.sq || (s.kind !== 'free' && s.picked >= s.n); }
  /* o: {chosen(사람이 누른 갈래|''), touched(사람이 이 결정의 보기를 만졌다)}. 보기를 다 고르지 않았으면 「보기 대신」('free'), 사람이 누른
     갈래는 지킨다, 사람이 보기를 직접 골랐으면 「덧붙임」('attach'), 서버가 미리 고른 제안을 손대지 않았으면 「보기 대신」(제안을 말없이
     받아들이지 않는다) */
  function modeOf(s, o){
    o = o || {};
    if (!complete(s)) return 'free';
    if (o.chosen === 'free' || o.chosen === 'attach') return o.chosen;
    return o.touched ? 'attach' : 'free';
  }
  /* 결정 하나의 답 칸 — o: {mode, text, imgs(붙인 수)}. 「보기 대신」이면 글만(파일만이면 빈 목록 — 서버가 「(그림으로 답했다)」로 받는다), 아니면
     현 상태 유지 `opt=<번호>&sq=1`(+`text`), 묶음 `b0..`(+`note`), 한 물음 `opt`(+`text`) */
  function fields(s, o){
    o = o || {};
    var t = String(o.text || '').trim(), out = [];
    if ((t || (o.imgs || 0) > 0) && o.mode === 'free') { if (t) out.push(['text', t]); return out; }
    if (s.sq) { out.push(['opt', s.sqv], ['sq', '1']); if (t) out.push(['text', t]); }
    else if (s.kind === 'bundle') {
      for (var i = 0; i < s.n; i++) out.push(['b' + i, s.fields['b' + i]]);
      if (t) out.push(['note', t]);
    } else if (s.kind === 'opt') { out.push(['opt', s.fields.opt]); if (t) out.push(['text', t]); }
    return out;
  }

  /* ── 접힌 승인 카드(이슈 #20794 설계 4.2, 시안 2절 B) ── 「세션이 정한 것 N」 안의 물음은 서버(`decisions.fold_html`)가 세션이 정한 보기를 켜서
     그린다. 그 보기는 라디오의 `defaultChecked` 가 안다. 이슈 상세, 결정 판, 대화 카드가 함께 쓰고 글은 서버의 `FOLD_*`·`*_SEND` 와 같다 */
  function foldSay(n){ return n ? '바꾼 ' + n + '건도 함께 간다' : '나머지는 세션이 정한 대로 간다'; }
  /* 보내기 이름 — asks: 'b0:0:1'(승인 물음의 칸, 승인 보기, 고칠 곳 보기 — 여럿이면 빈칸으로 잇는다), f: 고른 칸 */
  var APPROVE_WAIT = '승인이나 고칠 곳을 고른다', FIX_SEND = '고칠 곳 보내기', FIX_WAIT = '고칠 곳을 적는다';
  function foldGo(asks, f){
    var l = String(asks).split(' ').map(function(x){ x = x.split(':'); return {v: f[x[0]], yes: x[1], fix: x[2]}; });
    if (l.some(function(q){ return q.v == null; })) return APPROVE_WAIT;
    if (l.some(function(q){ return q.v === q.fix; })) return FIX_SEND;
    return l.every(function(q){ return q.v === q.yes; }) ? '승인 보내기' : '고른 답 보내기';
  }
  /* 접힌 물음에서 세션이 정한 보기인가. 초안에는 적지 않는다 — 사람이 고른 것이 아니다 */
  function sealed(r){ return !!(r && r.defaultChecked && r.closest && r.closest('[data-sfold]')); }
  /* 초안 `sel` 을 라디오에 얹을 때 이 보기를 켜나 — 초안에 없는 접힌 물음은 세션이 정한 보기다. 비워 두면 접힌 채 빠진 답이 나간다 */
  function onOf(r, sel, key){ return sel && sel[key] != null ? sel[key] === r.value : sealed(r); }
  /* 결정 블록 → 접힌 물음의 {칸: 세션이 정한 값}, 안 접은 카드면 null */
  function foldSets(el){
    var fo = el && el.querySelector ? el.querySelector('[data-sfold]') : null, out = {};
    if (!fo) return null;
    [].forEach.call(fo.querySelectorAll('input[type=radio]'), function(r){ if (r.defaultChecked) out[/b\d+$/.exec(r.name)[0]] = r.value; });
    return out;
  }
  /* 상태 s(카드 `pick`, 판 `state`)에 접힌 카드의 셈을 단다 — `fold` {asks, n(서 있는 물음), k(그 가운데 고른 것), chg(바꾼 갈림길)}. 접힌 것은 늘
     골라져 있어 `picked` 는 서 있는 것만 센다. 다 골랐으면 물음 수와 같다. own: 쓴 글이나 붙인 파일이 있다 — 없이 「고칠 곳」을 골랐으면 한 물음
     승인 카드처럼 아직 고르는 중이다(`need`, 이슈 #20611) */
  function foldState(s, asks, sets, own){
    if (!sets) return s;
    var ks = Object.keys(sets), k = Object.keys(s.fields).filter(function(f){ return !(f in sets); }).length;
    s.fold = {asks: asks, n: s.n - ks.length, k: k, chg: ks.filter(function(f){ return s.fields[f] !== sets[f]; }).length};
    s.picked = k === s.fold.n ? s.n : k;
    if (!own && !s.sq && s.picked === s.n && foldFix(s)) { s.need = true; s.picked = 0; }
    return s;
  }
  /* 접힌 카드의 보내기 이름과 잠김 */
  function foldLabel(s){
    var t = foldGo(s.fold.asks, s.fields), off = s.picked < s.n;
    return {t: off && t !== APPROVE_WAIT ? '물음 ' + s.fold.n + '개 중 ' + s.fold.k + '개 골랐다' : t, off: off};
  }
  function foldFix(s){ return !!s.fold && foldGo(s.fold.asks, s.fields) === FIX_SEND; }
  /* 지금 고른 것을 접힌 줄에 — 물음마다 고른 보기 머리와 「바꿈」, 줄에 「바꿈 n」(B3). 바꾼 수를 준다 */
  function foldPaint(el){
    var fo = el && el.querySelector ? el.querySelector('[data-sfold]') : null, n = 0;
    if (!fo) return 0;
    [].forEach.call(fo.querySelectorAll('[data-sf-q]'), function(q){
      var on = q.querySelector('input:checked');
      /* 현 상태 유지를 고르면 카드가 다른 보기를 다 끈다 — 접힌 물음까지 비면 다시 승인했을 때 빠진 답이 나간다 */
      if (!on) { on = [].filter.call(q.querySelectorAll('input[type=radio]'), sealed)[0]; if (on) on.checked = true; }
      var chg = !!on && !on.defaultChecked;
      var l = fo.querySelector('[data-sf="' + q.getAttribute('data-sf-q') + '"]'), p = l && l.querySelector('.sf-p');
      if (chg) n++;
      [q, l].forEach(function(x){ if (x) x.classList.toggle('chg', chg); });
      if (p && on) { var t = JSON.parse(q.getAttribute('data-sf-h'))[+on.value]; if (p.textContent !== t) p.textContent = t; }
    });
    var c = fo.querySelector('.sf-c');
    if (c) { c.hidden = !n; c.querySelector('.sf-n').textContent = n; }
    return n;
  }

  /* 다른 창의 초안을 받아 그리는 일(`draw`)이 보이는 보기나 글(`look` 이 내는 글)을 바꿨나. 바꿨으면 부른 화면은 그때부터 `esqFeel.K.again`(0.6초) 동안
     누름을 받지 않는다 — 이미 내려오던 손가락이 안 본 답을 보낸다. 대화 카드, 행 판, 결정 화면이 함께 쓴다 */
  function moved(look, draw){ var was = look(); draw(); return look() !== was; }

  /* ── 쓰던 답 하나(이슈 #20683) ── 결정의 초안은 이슈마다 하나고 대화 카드, 행 판과 시트, 결정 화면, 폰 「공유」가 이것만 읽고 쓴다.

       load(이슈)               {결정: {sel, touched, fill, mode, text, at, pic?, again?}} — 기기·탭·메모리에서 결정마다 새것
       save(이슈, 결정, d|null)  그 결정만 고쳐 쓴다. true: 기기에 적었다 · null: 못 적어 탭에 두었다 · false: 이 문서의 메모리뿐이다.
                                null 을 주면 파일까지 지운다
       on(이슈, fn)             바뀌면 fn(load 값) — 다른 창의 것은 바로, 이 문서의 것은 한 박자 뒤에 한 번. 걷는 함수를 준다
       files(이슈)              약속 → {결정: [File]}. 못 읽으면 거절이다(「파일이 없다」와 가른다)
       putFiles(이슈, 결정, [File] | 지금 것을 받아 새것을 내는 함수)   약속 → 그 파일들의 표 `pic`(없으면 ''). 못 적으면 거절
       sweep(이슈, 열린 결정들, 답한 결정들|null, 때)   열려 있지 않은 결정의 초안을 지운다 — 셋째를 주면 그 안에서만. 지운 결정들을 준다.
                                `때` 는 그 목록을 서버에 달라고 한 순간(ms)이다. 그보다 새 초안은 목록이 모르는 결정의 것일 수 있어 두고,
                                때를 모르면(캐시에서 온 옛 화면) 아무것도 하지 않는다
       known(이슈, 열린 결정들, 끝 번호)   미리 지어 둔 것일 수 있는 목록으로 `sweep` 을 부를 때의 셋째 — 그 목록이 아는 결정(번호가 `끝 번호` 를 넘지
                                않는다)과 한 시간 넘은 초안만 준다. 끝 번호를 안 주면 열린 결정 가운데 가장 큰 번호다
       sig(d, 결정?)            보기·갈래·글이 같은가를 재는 글. 빈 초안은 ''
       newer(이슈, 결정, 보낸 초안의 `sig`, 그 `pic`?)   답이 받아졌을 때 지우기 전에 묻는다 — 보내는 사이 다른 창이 고쳤으면 `again` 을 달아
                                남기고 참을 준다. 표가 없으면 답한 결정이라 `sweep` 이 곧 지운다

     `sel` 은 {b0: '1'} · {opt: '2'} · {sq: '3'} 이고 폼 칸 이름의 `d<결정>_` 은 떼어 받는다. null 은 아무도 안 만졌다(하나뿐이면 기본값을 미리
     켠다), {} 는 사람이 비웠다(다시 켜지 않는다) — 그래서 {} 는 빈 초안이 아니다. `pic` 은 붙인 파일이 바뀔 때마다 새로 짓는다 —
     파일은 IndexedDB 에 있어 다른 창에 바뀜이 가지 않으니 이 표로 안다. 파일을 다 적은 뒤에 적는다.
     `again` 은 답을 고치려고 앞 답을 옮겨 둔 초안이다. 결정이 아직 답한 채여도 `sweep` 이 지우지 않고, 열린 결정으로 그려지거나 사람이
     고치면(표 없는 `save`) 떨어진다. 받는 쪽(`on`)은 저장하지 않는다 — 두 창이 서로 되받아 맴돈다. */
  var draft = (function(){
    var W = window, PRE = 'talk:dc:', STORE = 'draft', KNOWN_MS = 3600000;
    var mem = {}, heard = {}, due = {}, turn = {}, orphans = {};
    function has(o, k){ return Object.prototype.hasOwnProperty.call(o, k); }
    function obj(v){ return !!v && typeof v === 'object' && !Array.isArray(v); }
    function list(v){ return Array.isArray(v) ? v : []; }
    function none(){}
    /* 접두가 다른 관제소끼리는 이슈 번호가 같아도 다른 이슈다. IndexedDB 는 DB 이름이 이미 가른다 */
    function pre(){ return PRE + (W.WD_BASE ? W.WD_BASE + ':' : ''); }
    function key(iid){ return pre() + iid; }
    function area(name){ try { return W[name] || null; } catch (x) { return null; } }
    function read(s, k){
      var v = null;
      try { v = s ? JSON.parse(s.getItem(k) || 'null') : null; } catch (x) { v = null; }
      return obj(v) ? v : {};
    }
    function write(s, k, o){
      try {
        if (!s) return false;
        if (Object.keys(o).length) s.setItem(k, JSON.stringify(o)); else s.removeItem(k);
        return true;
      } catch (x) { return false; }
    }

    function bare(did, o){
      var p = 'd' + did + '_', out = {};
      Object.keys(o).forEach(function(n){ out[n.indexOf(p) === 0 ? n.slice(p.length) : n] = o[n]; });
      return out;
    }
    function norm(did, g){
      g = obj(g) ? g : {};
      var n = {sel: null, touched: !!g.touched, fill: obj(g.fill) ? bare(did, g.fill) : {}, mode: g.mode === 'free' || g.mode === 'attach' ? g.mode : '',
               text: String(g.text == null ? '' : g.text), at: +g.at || 0};
      if (obj(g.sel)) { n.sel = bare(did, g.sel); Object.keys(n.sel).forEach(function(k){ n.sel[k] = String(n.sel[k]); }); }
      if (g.pic) n.pic = String(g.pic);
      if (g.again) n.again = true;
      return n;
    }
    function blank(d){ return !d.sel && !d.mode && !d.text; }
    function sig(d, did){
      if (!d) return '';
      var n = norm(did, d);
      return blank(n) ? '' : JSON.stringify([n.sel && Object.keys(n.sel).sort().map(function(k){ return [k, n.sel[k]]; }), n.touched, Object.keys(n.fill).sort(), n.mode, n.text]);
    }

    /* 세 자리를 합친다. 때(`at`)가 없는 것은 이 이슈 앞의 탭 초안이라, 기기에 그 결정이 없을 때만 받는다 */
    function gather(iid){
      var out = {};
      [read(area('localStorage'), key(iid)), read(area('sessionStorage'), key(iid)), mem[iid] || {}].forEach(function(all, i){
        Object.keys(all).forEach(function(did){
          var n = norm(did, all[did]);
          if (blank(n) && !n.pic) return;
          if (i && !n.at) { if (has(out, did)) return; n.at = Date.now(); }
          if (!has(out, did) || n.at > out[did].at) out[did] = n;
        });
      });
      return out;
    }
    function load(iid){
      var out = gather(iid), t = area('sessionStorage'), k = key(iid);
      /* 탭이나 메모리에 남은 것은 기기로 옮긴다. 아직도 못 적으면 그대로 둔다 */
      if ((Object.keys(read(t, k)).length || Object.keys(mem[iid] || {}).length) && write(area('localStorage'), k, out)) { write(t, k, {}); delete mem[iid]; }
      return out;
    }
    function put(iid, did, n){
      var k = key(iid), l = area('localStorage'), t = area('sessionStorage'), L = read(l, k), S = read(t, k), M = mem[iid] || (mem[iid] = {});
      if (n) L[did] = n; else if (has(L, did)) delete L[did]; else l = null;
      if (l ? write(l, k, L) : !n) { if (has(S, did)) { delete S[did]; write(t, k, S); } delete M[did]; return true; }
      if (!n) return false;
      S[did] = n;
      if (write(t, k, S)) { delete M[did]; return null; }
      M[did] = n;
      return false;
    }
    function save(iid, did, d){
      did = String(did);
      var was = gather(iid)[did] || null, n, same, on;
      if (!d) {
        put(iid, did, null);
        putFiles(iid, did, []).catch(none);
        if (was) tell(iid);
        return true;
      }
      n = norm(did, d);
      if (!has(d, 'pic') && was && was.pic) n.pic = was.pic;
      if (blank(n) && !n.pic) { if (was) { put(iid, did, null); tell(iid); } return true; }
      same = !!was && sig(was) === sig(n) && (was.pic || '') === (n.pic || '') && !!was.again === !!n.again;
      if (same) {
        n.at = was.at;
        on = read(area('localStorage'), key(iid))[did];
        if (obj(on) && +on.at === n.at) return true;
      } else n.at = Math.max(Date.now(), was ? was.at + 1 : 0);
      on = put(iid, did, n);
      if (!same) tell(iid);
      return on;
    }

    /* ── 알리기 ── */
    function fire(iid){
      if (!(heard[iid] || []).length) return;
      var all = load(iid);
      heard[iid].slice().forEach(function(fn){ try { fn(all); } catch (e) { if (W.console) W.console.warn('draft', e); } });
    }
    /* 이 문서에서 바꾼 것 — 부른 쪽이 여러 결정을 이어 적는 중에 끼어들면 아직 안 적은 결정을 옛것으로 되돌리니, 다 적은 뒤에 한 번 */
    function tell(iid){
      if (!heard[iid] || due[iid]) return;
      due[iid] = true;
      setTimeout(function(){ due[iid] = false; fire(iid); }, 0);
    }
    function on(iid, fn){
      (heard[iid] = heard[iid] || []).push(fn);
      return function(){ heard[iid] = heard[iid].filter(function(x){ return x !== fn; }); };
    }
    if (W.addEventListener) {
      W.addEventListener('storage', function(e){
        if (e.storageArea && e.storageArea !== area('localStorage')) return;
        Object.keys(heard).forEach(function(iid){ if (e.key == null || e.key === key(iid)) fire(iid); });
      });
      /* 「뒤로」로 되살아난 문서는 자는 동안의 바뀜을 못 들었다 */
      W.addEventListener('pageshow', function(e){ if (e.persisted) Object.keys(heard).forEach(fire); });
    }

    /* ── 붙인 파일 ── 대화 작성 줄이 쓰는 칸(`watchdog-talk` 의 `draft`)에 이슈마다 {결정: [File]} 하나 */
    function db(mode, f){
      return new Promise(function(res, rej){
        var bad = function(){ rej(new Error('db')); }, out = {}, rq;
        try { rq = W.indexedDB.open('watchdog-talk' + (window.WD_BASE || ''), 1); } catch (x) { bad(); return; }
        rq.onerror = bad;
        rq.onupgradeneeded = function(){ rq.result.createObjectStore(STORE); };
        rq.onsuccess = function(){
          var d = rq.result, t;
          try {
            t = d.transaction(STORE, mode);
            t.oncomplete = function(){ d.close(); res(out.v); };
            t.onabort = function(){ d.close(); bad(); };
            f(t.objectStore(STORE), out);
          } catch (x) { d.close(); bad(); }
        };
      });
    }
    /* 한 이슈의 칸을 읽어 고쳐 쓴다 — `f(칸)` 이 참을 줄 때만 적는다 */
    function edit(iid, f){
      return db('readwrite', function(os){
        var q = os.get(PRE + iid);
        q.onsuccess = function(){
          var v = obj(q.result) ? q.result : {};
          if (!f(v)) return;
          if (Object.keys(v).length) os.put(v, PRE + iid); else os['delete'](PRE + iid);
        };
      });
    }
    function files(iid){
      return db('readonly', function(os, out){
        var q = os.get(PRE + iid);
        out.v = {};
        q.onsuccess = function(){
          var v = obj(q.result) ? q.result : {};
          Object.keys(v).forEach(function(did){
            var l = list(v[did]).filter(function(f){ return f && typeof f.size === 'number'; });
            if (l.length) out.v[did] = l;
          });
        };
      });
    }
    function putFiles(iid, did, what){
      did = String(did);
      var k = iid + '.' + did, my = turn[k] = (turn[k] || 0) + 1, n = 0;
      return edit(iid, function(v){
        var had = has(v, did), l = list(typeof what === 'function' ? what(list(v[did]).slice()) : what).slice();
        n = l.length;
        l.put = Date.now();      /* 붙인 때 — 목록에 단 값도 저장소가 함께 옮긴다(`at` 은 배열의 함수 이름이라 못 쓴다). 초안 없이 남은 파일을 걷을 때 본다 */
        if (n) v[did] = l; else delete v[did];
        return n || had;
      }).then(function(){
        var pic = n ? Date.now().toString(36) + Math.random().toString(36).slice(2, 8) : '';
        if (turn[k] !== my) return pic;      /* 같은 결정에 뒤 것이 걸려 있다 — 그것이 적는다 */
        var was = gather(iid)[did] || null, d = was || norm(did, {});
        if ((was && was.pic || '') === pic) return pic;
        if (pic) d.pic = pic; else delete d.pic;
        d.at = Math.max(Date.now(), d.at + 1);
        put(iid, did, blank(d) && !pic ? null : d);
        tell(iid);
        return pic;
      });
    }

    /* ── 지우기 ── */
    function newer(iid, did, was, pic){
      var d = gather(iid)[did];
      if (!d || (sig(d) === (was || '') && (pic == null || (d.pic || '') === pic))) return false;
      d.again = true;
      save(iid, did, d);
      return true;
    }
    function sweep(iid, open, answered, when){
      if (!(+when > 0)) return [];
      var all = gather(iid), o = {}, a = answered ? {} : null, gone = [], hit = false;
      list(open).forEach(function(x){ o[x] = 1; });
      list(answered).forEach(function(x){ a[x] = 1; });
      Object.keys(all).forEach(function(did){
        var d = all[did];
        if (d.at > when) return;
        if (o[did]) { if (d.again) { delete d.again; put(iid, did, d); hit = true; } return; }
        if (d.again || (a && !a[did])) return;
        put(iid, did, null);
        turn[iid + '.' + did] = (turn[iid + '.' + did] || 0) + 1;
        gone.push(did); hit = true;
      });
      /* 글 없이 파일만 남은 옛 칸도 걷는다 — 이 문서에서 이슈마다 한 번. 그새 다시 선 초안과 새로 붙인 파일은 둔다 */
      if (gone.length || (!a && !orphans[iid])) {
        if (!a) orphans[iid] = true;
        edit(iid, function(v){
          var now = gather(iid), l = Object.keys(v).filter(function(did){
            return !has(now, did) && !(v[did] && v[did].put > when) && (gone.indexOf(did) >= 0 || (!a && !o[did]));
          });
          l.forEach(function(did){ delete v[did]; });
          return l.length;
        }).catch(none);
      }
      if (hit) tell(iid);
      return gone;
    }
    function known(iid, open, top){
      var all = load(iid), t = top || Math.max.apply(null, list(open).map(Number).concat(0));
      return Object.keys(all).filter(function(did){ return +did <= t || Date.now() - all[did].at > KNOWN_MS; });
    }
    /* 기한이 지난 결정과, 수를 넘은 만큼 오래된 이슈를 버린다. 기한과 수는 `wdKeep` 것이다 */
    function prune(){
      var P = W.wdKeep && W.wdKeep.pure, s = area('localStorage'), p = pre(), ids = [], es = [], now = Date.now(), i, k;
      if (!P || !s) return;
      try { for (i = 0; i < s.length; i++) { k = s.key(i); if (k && k.indexOf(p) === 0 && /^\d+$/.test(k.slice(p.length))) ids.push(k.slice(p.length)); } } catch (x) { return; }
      ids.forEach(function(iid){
        var all = read(s, key(iid)), dids = Object.keys(all), at = 0;
        var old = P.prune(dids.map(function(did){ return [did, P.pack(1, obj(all[did]) ? all[did].at : 0)]; }), now, dids);
        dids.forEach(function(did){ if (old.indexOf(did) < 0) at = Math.max(at, +all[did].at || 0); });
        if (at) old.forEach(function(did){ save(iid, did, null); });
        es.push([iid, P.pack(1, at)]);
      });
      P.prune(es, now, Object.keys(heard)).forEach(function(iid){
        write(s, key(iid), {});
        edit(iid, function(v){ Object.keys(v).forEach(function(did){ delete v[did]; }); return true; }).catch(none);
        tell(iid);
      });
      strays(P, now);
    }
    /* 이 기기에 초안이 없는 파일 — 탭이나 메모리에만 적힌 초안의 것이고, 그 탭이 닫히면 아무도 걷지 않는다. 다른 탭의 초안은 여기서 안 보이니
       없다고 바로 지우지 않고 붙인 때부터 기한을 센다. 때가 없는 옛 파일은 처음 본 지금부터 센다 */
    function strays(P, now){
      db('readwrite', function(os){
        var q = os.getAllKeys();
        q.onsuccess = function(){
          list(q.result).forEach(function(k){
            var iid = String(k).indexOf(PRE) === 0 ? String(k).slice(PRE.length) : '', g;
            if (!/^\d+$/.test(iid)) return;
            g = os.get(k);
            g.onsuccess = function(){
              var v = obj(g.result) ? g.result : {}, mine = gather(iid), hit = false;
              Object.keys(v).forEach(function(did){
                var l = v[did];
                if (has(mine, did)) return;
                if (Array.isArray(l) && l.length && !l.put) { l.put = now; hit = true; }
                else if (!Array.isArray(l) || !l.length || P.prune([[did, P.pack(1, l.put)]], now, [did]).length) { delete v[did]; hit = true; }
              });
              if (!hit) return;
              if (Object.keys(v).length) os.put(v, k); else os['delete'](k);
            };
          });
        };
      }).catch(none);
    }
    /* `wdKeep` 은 셸 번들에 있어 이 파일보다 늦게 실린다 */
    if (document.readyState === 'loading' && document.addEventListener) document.addEventListener('DOMContentLoaded', prune);
    else setTimeout(prune, 0);

    return {load: load, save: save, on: on, files: files, putFiles: putFiles, sweep: sweep, newer: newer, known: known, sig: sig};
  })();

  /* ── 답 고치기(이슈 #20683) ── 결정 「전체」, 대화 기록의 답 줄, 이슈 정보의 `form[data-redo]`(`decisions.fix_form`). 확인받고 앞 답을 초안에
     넣은 다음에 여는 POST 를 보낸다 — 거꾸로면 다시 열린 결정이 빈 카드로 선다. 사람이 쓰던 초안(`again` 이거나 답한 때(`data-at`)보다 새것)은
     덮지 않고, 사람이 한 답이 아니면(`data-pick` 이 null) 아무것도 안 넣는다. 거절(4xx)이거나 이미 열려 있으면(리다이렉트 없는 200) 넣기 전으로
     돌리되 그새 다른 창이 고친 초안은 건드리지 않는다. 받았는지 모르면(망 끊김·5xx) 초안을 둔다.
     창의 잡기 단계에서 받아, 다른 제출 손잡이(떠남 beacon·두 번 제출 막기)와 폼의 네이티브 확인에 닿지 않게 한다 */
  var LAND = 'wd.redo';
  function redo(f){
    if (f.redoing || !window.confirm(f.getAttribute('data-note'))) return;
    var iid = f.getAttribute('data-iid'), did = f.getAttribute('data-redo'), land = f.getAttribute('data-land'), btn = f.querySelector('button'),
        pick = JSON.parse(f.getAttribute('data-pick')), had = draft.load(iid)[did] || null, at = 0,
        mine = !!had && !!draft.sig(had) && (!pick || had.again || had.at > +f.getAttribute('data-at')), put = null;
    if (mine && !had.again) { put = {}; Object.keys(had).forEach(function(k){ put[k] = had[k]; }); }      /* `again` 이 없으면 답한 결정의 초안으로 걷힌다 */
    else if (!mine && pick) put = {sel: pick.sel, touched: true, fill: {}, mode: pick.mode, text: pick.text};
    if (put) { put.again = true; draft.save(iid, did, put); at = (draft.load(iid)[did] || {}).at || 0; }
    function back(){ if (at && (draft.load(iid)[did] || {}).at === at) draft.save(iid, did, had); }
    var body = new URLSearchParams(new FormData(f)), tok = document.querySelector('input[name=token]');
    if (!body.get('token')) body.set('token', tok ? tok.value : '');     /* 대화 흐름 줄은 토큰 없이 온다 */
    f.redoing = true; btn.disabled = true;
    function unknown(){ f.redoing = false; btn.disabled = false; window.alert('보냈는지 확인하지 못했다 — 화면을 다시 열어 확인한다'); }
    fetch(f.getAttribute('action'), {method: 'POST', credentials: 'same-origin', body: body}).then(function(r){
      if (lost(r)) {      /* 결정은 답한 채다 — 다시 읽으면 로그인 화면이 이 주소로 돌아올 길과 함께 선다 */
        back();
        window.alert('답을 고치지 못했다 — 로그인이 풀렸다. 화면을 다시 읽는다');
        window.location.reload();
        return;
      }
      if (r.redirected) { arrive(r.url.split('#')[0], land); return; }
      if (r.ok) {
        var l = window.location, talk = (window.WD_BASE || '') + '/issues/' + iid + '/talk';
        back();
        arrive(land.indexOf('dec-') || l.pathname === talk ? l.href.split('#')[0] : talk, land);
        return;
      }
      if (r.status < 400 || r.status >= 500) { unknown(); return; }
      back();
      return r.text().catch(function(){ return ''; }).then(function(t){
        window.alert('답을 고치지 못했다 — ' + causeOf(r.status, t) + '. 화면을 다시 읽는다');
        window.location.reload();
      });
    }, unknown);
  }
  /* 열린 결정의 카드로 간다. 지금 화면이 그 문서면 해시만 바꾸면 새로 안 읽으니 다시 읽는다 — 다시 읽은 쪽은 브라우저가 누르던 자리로 도로
     굴리니, 되굴리기를 끄고 갈 곳을 탭에 적어 `settle` 이 카드로 굴린다 */
  function arrive(url, hash){
    var l = window.location;
    if (url !== l.href.split('#')[0]) { l.assign(url + '#' + hash); return; }
    l.hash = hash;
    try { sessionStorage.setItem(LAND, hash); window.history.scrollRestoration = 'manual'; } catch (x) { /* 못 적으면 스스로 굴려야 한다 */ }
    l.reload();
  }
  function settle(){
    var to = '', el;
    try { to = sessionStorage.getItem(LAND); if (to) sessionStorage.removeItem(LAND); } catch (x) { return; }
    if (!to) return;
    el = window.location.hash === '#' + to && document.getElementById(to);
    if (el) el.scrollIntoView({block: 'start'});
    setTimeout(function(){ window.history.scrollRestoration = 'auto'; }, 0);      /* `load` 안에서 켜면 브라우저가 그 뒤에 되굴린다 */
  }
  if (window.addEventListener) window.addEventListener('load', settle);
  if (window.addEventListener) window.addEventListener('submit', function(e){
    var f = e.target;
    if (!f || !f.getAttribute || !f.getAttribute('data-redo') || e.defaultPrevented) return;
    e.preventDefault(); e.stopImmediatePropagation();
    redo(f);
  }, true);

  /* 유예 중인 답을 이어 맡는 셸(web/hold.js) — 이 문서를 품은 창들에서 찾는다. 셸 없는 창이면 null */
  function hold(){
    var w = window;
    try { while (w.parent && w.parent !== w) { w = w.parent; if (w.wdHold) return w.wdHold; } } catch (x) {}
    return null;
  }

  /* 셸을 안 거치고 여기서 보낸 답이 받아졌다 — 셸에 남은 그 결정의 「못 보냈다」 줄을 걷는다 */
  function settled(dids){ var H = hold(); if (H) H.clear(dids); }

  /* 사람이 이 문서를 못 보나 — 칸 속의 칸(이슈 창)은 바깥 칸이 가려져도 제 `visibilityState` 가 그대로라 품은 창까지 본다 */
  function unseen(){
    var w = window;
    try { for (;;) { if (w.document.visibilityState === 'hidden') return true; if (!w.parent || w.parent === w) return false; w = w.parent; } } catch (x) { return false; }
  }

  window.esqDecSend = {hold: hold, settled: settled, unseen: unseen, fills: fills, headLabel: headLabel, complete: complete, modeOf: modeOf, fields: fields, moved: moved,
                       FIX_SEND: FIX_SEND, FIX_WAIT: FIX_WAIT, foldSay: foldSay, foldGo: foldGo, sealed: sealed, onOf: onOf, foldSets: foldSets, foldState: foldState, foldLabel: foldLabel, foldFix: foldFix, foldPaint: foldPaint, landed: landed, lost: lost, causeOf: causeOf, check: check, upload: upload, failText: failText, isImage: isImage, gotText: gotText, fileHtml: fileHtml,
                       mb: mb, STOP: STOP, GONE: GONE, CUT: CUT, limitsOf: limitsOf, overText: overText, countText: countText,
                       isHeic: isHeic, fmtOf: fmtOf, heicNote: heicNote, npHtml: npHtml, NOPREV: NOPREV, draft: draft};
})();
