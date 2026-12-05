(function(){
  /* 결정 그림 답 보내기 공용(이슈 #2403 판 2) — 대화 결정 카드(web/deccard.js)와 공유 결정 판(web/decpanel.js)이 같이 쓰는 몫.
     그림이 붙은 답은 XHR multipart(`/decisions/<id>/answer` + `img` 파트)로 바로 간다(beacon 은 파일을 못 싣는다, 판단 21).
     받아짐 판정(판단 43, 판 1 이탈): 머리를 받았을 때 status 200 이고 302 를 따라 결정 화면(`/decisions`) 경로에 닿았다 →
     본문은 끊는다. 로그인 화면으로 간 것을 받아짐으로 읽지 않게 경로까지 본다. 그래서 그림 답에는 `back` 을 싣지 않는다 —
     `back` 이 있으면 서버가 다른 화면으로 돌려보내 받아짐을 못 읽는다(`decisions._back`).
     보내기 바로 앞 확인(`check`): `handle_answer` 는 열린 결정인지 보지 않아 두 번 가면 덮어쓴다 — 대화 카드 조각을 다시 받아 그
     결정이 아직 열렸을 때만 보낸다. 실패·멈춤·이미 답함 글(판단 21 문구)도 여기 하나다.
     싣는 차례: 이 파일이 먼저, 그다음 deccard.js·decpanel.js(둘 다 보낼 때 `window.esqDecSend` 를 읽는다). */
  if (window.esqDecSend) return;

  var STOP = '올리기를 멈췄다 — 답도 그림도 나가지 않았다(올리던 것은 관제소가 버린다). 고른 그림과 글은 그대로 있다';
  var GONE = '이 결정은 다른 곳에서 이미 답했다 — 보내지 않았다';
  var CUT = '연결이 끊겼다';

  function mb(n){ return (n / 1048576).toFixed(1) + 'MB'; }
  /* 실패 글(판단 21) — n: 남은 그림 장 수. 그림이 없으면 보기·글 꼴(판 1 이탈) */
  function failText(why, n){
    return '보내지 못했다 — ' + why + '. ' + (n
      ? '답도 그림도 나가지 않았다. 고른 그림 ' + n + '장과 글은 그대로 있다 — 보내기 단추로 다시 보낸다'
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
  /* 그림 파일인가 — 형식 표가 HEIC 를 비워 두는 브라우저가 있어 이름도 본다 */
  function isImage(f){ return /^image\//.test(f.type || '') || /\.(heic|heif)$/i.test(f.name || ''); }

  window.esqDecSend = {landed: landed, causeOf: causeOf, check: check, upload: upload, failText: failText, isImage: isImage,
                       mb: mb, STOP: STOP, GONE: GONE, CUT: CUT};
})();
