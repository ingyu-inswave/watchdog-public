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
  /* 그 결정이 아직 열렸나 — src: 대화 카드 조각 주소. then(열림 true|아님 false|못 받음 null, 조각 글).
     못 재면 보낸다 — 연결이 끊겼으면 보내기도 끊김으로 실패한다 */
  function check(src, did, then){
    fetch(src, {credentials: 'same-origin'}).then(function(r){
      if (!r.ok) throw new Error(String(r.status));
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
    var x = new XMLHttpRequest();
    x.open('POST', o.url);
    x.upload.onprogress = function(e){
      if (end) return;
      if (e.lengthComputable && o.onProgress) o.onProgress(Math.min(total, e.loaded * total / Math.max(1, e.total)), total);
    };
    x.onreadystatechange = function(){
      if (end || x.readyState < 2) return;
      if (x.status === 200 && x.responseURL && landed(x.responseURL)) { end = 'ok'; try { x.abort(); } catch (y) {} o.onOk(); return; }
      if (x.readyState === 4) { end = 'bad'; o.onFail(x.status ? causeOf(x.status, x.responseText) : CUT); }
    };
    x.onerror = function(){ if (!end) { end = 'bad'; o.onFail(CUT); } };
    x.onabort = function(){ if (!end) { end = 'stop'; if (o.onStop) o.onStop(); } };
    x.send(fd);
    return {total: total, stop: function(){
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
    if (m.parked || !b.prop || b.text || b.imgs > 0 || b.sq || (b.kind !== 'free' && b.picked >= b.n)) return null;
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

  window.esqDecSend = {fills: fills, headLabel: headLabel, landed: landed, causeOf: causeOf, check: check, upload: upload, failText: failText, isImage: isImage, gotText: gotText, fileHtml: fileHtml,
                       mb: mb, STOP: STOP, GONE: GONE, CUT: CUT, limitsOf: limitsOf, overText: overText, countText: countText,
                       isHeic: isHeic, fmtOf: fmtOf, heicNote: heicNote, npHtml: npHtml, NOPREV: NOPREV};
})();
