/* showstore — 보기 주소(`/show/<열쇠>/…`)가 폴더·파일 등록에서 낸 HTML 문서의 저장소 대역(이슈 #20166).
   `showroute._serve_local` 이 `showproxy.inject_tag` 로 머리 첫 자리에 인라인으로 넣는다 — 쪽 스크립트보다 먼저 돈다.
   격리 문서(`sandbox` 에 `allow-same-origin` 없음 → opaque origin)는 `localStorage`·`sessionStorage` 에 닿는 순간 SecurityError
   를 던지고, 시안·시제품 스크립트가 그 줄에서 멈춘다. 그래서 진짜 저장소가 던질 때만 메모리 저장소로 갈음한다 — 던지지 않는
   문서(격리가 풀린 곳)는 손대지 않는다. 값은 이 문서가 사는 동안만 남는다(새로 고침·다른 문서로 가면 비어 있다). 서버에 보내는
   길(`showshim.js` 의 `__show/state`)은 사외 포트 대리 몫이고 여기엔 없다. */
(function () {
  'use strict';
  function blocked(name) {
    try { var s = window[name]; return !s; } catch (e) { return true; }
  }
  function memory() {
    var d = Object.create(null);                         /* `__proto__` 키도 값이다 */
    var api = {
      getItem: function (k) { k = String(k); return k in d ? d[k] : null; },
      setItem: function (k, v) { d[String(k)] = String(v); },
      removeItem: function (k) { delete d[String(k)]; },
      clear: function () { Object.keys(d).forEach(function (k) { delete d[k]; }); },
      key: function (i) { var ks = Object.keys(d); i = Number(i) >>> 0; return i < ks.length ? ks[i] : null; },
      get length() { return Object.keys(d).length; }
    };
    if (typeof Proxy !== 'function') return api;
    return new Proxy(api, {
      get: function (t, k) { return typeof k !== 'string' || k in t ? t[k] : (k in d ? d[k] : undefined); },
      set: function (t, k, v) { if (typeof k === 'string' && !(k in t)) api.setItem(k, v); return true; },
      deleteProperty: function (t, k) { if (typeof k === 'string' && !(k in t)) api.removeItem(k); return true; },
      has: function (t, k) { return k in t || (typeof k === 'string' && k in d); },
      ownKeys: function () { return Object.keys(d); },
      getOwnPropertyDescriptor: function (t, k) {
        if (typeof k === 'string' && k in d) return { value: d[k], writable: true, enumerable: true, configurable: true };
        return undefined;
      }
    });
  }
  ['localStorage', 'sessionStorage'].forEach(function (name) {
    if (!blocked(name)) return;
    var store = memory();
    try {
      Object.defineProperty(window, name, { configurable: true, enumerable: true, get: function () { return store; } });
    } catch (e) { /* 갈음하지 못하면 쪽은 옛날처럼 던진다 */ }
  });
})();
