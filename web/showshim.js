/* showshim — 격리 문서 안의 대역(이슈 #20059 판 2, 설계 4.6). `showproxy.inject_shim` 이 대리한 HTML 문서의 머리에
   `window.__SHOW__ = {front, origin, state, local, session, cookie}` 뒤에 싣는다 — 쪽 스크립트보다 먼저 돈다.
   격리 문서(opaque origin)는 쿠키·저장소가 던지므로 흉내 내고, 바뀐 값은 `state` 로 보내 다음 문서가 `__SHOW__` 로 이어받는다.
   절대 주소(`/x`, `origin/x`)는 표가 든 앞부분(`front/x`)으로 바꾸고, 사외 길이 못 나르는 메서드는 POST + `X-Show-Method`
   로, 팀 서버가 지우는 `Authorization` 은 `X-Show-Authorization` 으로 바꾼다(콘솔이 되돌린다). 전역은 `__SHOW__` 하나만
   읽고 새로 만들지 않는다. 쪽이 갈음하는 ES2015 글 메서드(`startsWith` 등)에 기대지 않는다 — WebSquare 는 위치 인자를
   무시하는 `startsWith` 를 깐다(실제 개발 슬롯에서 앞부분이 두 번 붙었다, 판 2 Task 11). */
(function () {
  'use strict';
  var C = window.__SHOW__;
  if (!C || !C.front) return;
  var FRONT = String(C.front).replace(/\/+$/, '');
  var ORIGIN = String(C.origin || '').replace(/\/+$/, '');
  var SELF = location.origin && location.origin !== 'null' ? location.origin : '';
  var F0 = window.fetch.bind(window);
  var T0 = window.setTimeout.bind(window);
  var noop = function () {};

  /* ── 주소 ─────────────────────────────────────────────────────────────── */

  function begins(s, p, at) { at = at || 0; return s.slice(at, at + p.length) === p; }
  /* `s` 의 `at` 부터가 이미 `front/` 아래인가 — 경로끼리 잰다. 쪽이 `location.pathname` 으로 지은 주소는 앞부분을 이미
     달고 오고, `~` 는 `%7E` 로 올 수 있다 */
  function under(s, at) {
    at = at || 0;
    var head = s.slice(at, at + FRONT.length * 3 + 1);
    return begins(head, FRONT + '/') || begins(head.replace(/%7e/gi, '~'), FRONT + '/');
  }
  /* 다른 PC 의 앱이면(`C.far`, 이슈 #20676) 「내 PC」와 등록한 호스트로 적은 주소는 그 PC 의 포트다 — `showproxy._Far` 와 같은 규칙이다.
     등록한 포트면 앞부분, 다른 포트면 관제소의 `offsite` 안내 화면, 손님이면 `other`. 관제소 자신의 주소(`own`)는 그대로 둔다 */
  var FAR = C.far || null;
  /* 빗금 하나는 `http:` 뒤에서만 주소다. 뒤돌아보기를 안 쓰니 스킴 자리가 둘이다(1·2), 그다음이 호스트 3·포트 4·다음 글자 5 */
  var NET = '(?:(?:(https?):)?[/\\\\]{2,}|(http):[/\\\\])(?:[^/\\\\?#@"\'\\s<>]*@)?([0-9a-z.-]+|\\[[0-9a-f:.]+\\])(?::(\\d{0,5}))?(?=([/\\\\?#"\'\\s)<>&]|$))';
  var NET_RE = new RegExp('^' + NET, 'i');
  var HERE = /^(?:localhost|.+\.localhost|127(?:\.\d+){1,3}|0(?:\.0){0,3}|::1?|::ffff:(?:127\.[\d.]+|0\.0\.0\.0|7f[0-9a-f]{2}:[0-9a-f]{1,4}|0:0))$/;
  function isHere(host) {
    var h = host.toLowerCase();
    if (/^[\d.]+$/.test(h)) try { h = new URL('http://' + h).hostname; } catch (e) { /* 주소 글자가 아니다 */ }   /* `2130706433`·`00` */
    return HERE.test(h.replace(/^\[|\]$/g, '').replace(/\.$/, ''));
  }
  function spot(scheme, host, port) {
    scheme = (scheme || FAR.scheme).toLowerCase(); host = host.toLowerCase();
    var bare = host.replace(/^\[|\]$/g, ''), n = Number(port || (scheme === 'https' ? 443 : 80));
    var here = isHere(host);
    if (!here && bare !== FAR.host) return null;
    if (scheme === FAR.scheme && n === FAR.port) return FRONT;
    if (FAR.other) return FAR.other;
    if (here && FAR.own.some(function (o) { return o[0] === scheme && o[1] === n; })) return null;
    return FAR.offsite + scheme + '@' + FAR.pc + '/' + host + ':' + n;
  }
  /* 관제소를 루프백으로 연 창에서 쪽이 제 주소로 지은 것은 관제소의 것이다 */
  var ME = FAR && NET_RE.exec(SELF);
  if (ME && isHere(ME[3])) FAR.own.push([ME[1].toLowerCase(), Number(ME[4] || (ME[1].toLowerCase() === 'https' ? 443 : 80))]);
  /* 바꿀 주소면 바꾼 글, 아니면 null */
  function farPort(s) {
    var m = FAR && NET_RE.exec(s), to = m && spot(m[1] || m[2], m[3], m[4]);
    if (!to) return null;
    var c = m[5], rest = '/' + s.slice(m[0].length + (c === '/' || c === '\\' ? 1 : 0));
    return to === FRONT && under(rest) ? rest : to + rest;
  }
  function slashPath(s, at) { var c = s.charAt(at + 1); return s.charAt(at) === '/' && c !== '/' && c !== '\\'; }

  /* `/x`(`//`·`/\` 아님, 이미 `front/` 아래 아님) → `front/x`. `origin/x` → `front/x`. 이 문서의 origin 으로 푼 `/x`
     (Request 객체·`new URL` 꼴)도 앞부분 밖이면 같다. 그 밖(상대·다른 호스트)은 그대로. */
  function fix(u) {
    if (u == null) return u;
    var s = String(u), far = farPort(s);
    if (far) return far;
    if (FAR && FAR.offsite && begins(s, FAR.offsite)) return s;      /* 이미 바꾼 것 */
    if (s.charAt(0) === '/') return slashPath(s, 0) && !under(s) ? FRONT + s : s;
    var low = s.toLowerCase();
    if (ORIGIN && begins(low, ORIGIN.toLowerCase()) && slashPath(s, ORIGIN.length)) {
      var rest = s.slice(ORIGIN.length);
      return under(rest) ? rest : FRONT + rest;
    }
    if (SELF && begins(low, SELF.toLowerCase()) && slashPath(s, SELF.length) && !under(s, SELF.length))
      return FRONT + s.slice(SELF.length);
    return s;
  }

  /* `showproxy.rewrite_html` 과 같은 꼴 — 따옴표 친 href|src|action|formaction|poster|data, url(…), @import.
     앞 글자 막기는 뒤돌아보기 대신 앞 글자를 lead 에 넣어 되돌려 쓴다(뒤돌아보기를 모르는 Safari 16.4 미만에서 대역째 죽지 않게) */
  function esc(s) { return s.replace(/[.*+?^${}()|[\]\\\/]/g, '\\$&'); }
  var START = '(' + (ORIGIN ? esc(ORIGIN) + '/|' : '') + '/(?![/\\\\]))';
  var LEAD_HTML = '((?:^|[^\\w-])(?:href|src|action|formaction|poster|data)\\s*=\\s*["\']|url\\(\\s*["\']?|@import\\s+["\'])';
  var LEAD_CSS = '(url\\(\\s*["\']?|@import\\s+["\'])';
  var HTML_RE = new RegExp(LEAD_HTML + START, 'gi'), CSS_RE = new RegExp(LEAD_CSS + START, 'gi');
  /* 앞부분 아래인 것은 그대로(`origin/front/x` 는 `/front/x`) — `fix` 와 같은 규칙 */
  function toFront(m, lead, start, at, all) {
    if (FAR && FAR.offsite && begins(all, FAR.offsite, at + lead.length)) return m;
    return under(all, at + lead.length + start.length - 1) ? lead + '/' : lead + FRONT + '/';
  }
  function toFar(m, lead, scheme, single, host, port, next) {
    var to = spot(scheme || single, host, port);
    return to ? lead + to + (next === '/' || next === '\\' ? '' : '/') : m;
  }
  function fixAll(re, lead) {
    var far = FAR && new RegExp(lead + NET, 'gi');
    return function (s) { s = s.replace(re, toFront); return far ? s.replace(far, toFar) : s; };
  }
  var fixHtml = fixAll(HTML_RE, LEAD_HTML), fixCss = fixAll(CSS_RE, LEAD_CSS);

  /* ── 상태(저장소·스크립트 쿠키) 보내기 ──────────────────────────────── */

  /* 바뀐 키만 보낸다(`{local: {set, del}, session: {set, del}, cookies}`) — 콘솔은 키마다 합친다. 통째로 보내면 낡은 탭이
     다른 탭이 방금 넣은 토큰을 지우고, 큰 저장소는 비콘·keepalive 몫(64 KiB)을 넘는다 */
  var timer = 0, cookies = [], changes = fresh();
  var BEACON_MAX = 60000;                            /* 비콘·keepalive 몫 64 KiB 에서 머리 몫을 남긴다 */

  function fresh() { return { local: Object.create(null), session: Object.create(null) }; }   /* `__proto__` 키도 값이다 */
  function dirty() { return cookies.length > 0 || Object.keys(changes.local).length > 0 || Object.keys(changes.session).length > 0; }
  function delta(ch) {
    var set = Object.create(null), del = [];
    Object.keys(ch).forEach(function (k) { if (ch[k] === null) del.push(k); else set[k] = ch[k]; });
    return { set: set, del: del };
  }
  function taken() {
    var out = { cookies: cookies };
    ['local', 'session'].forEach(function (a) { if (Object.keys(changes[a]).length) out[a] = delta(changes[a]); });
    cookies = []; changes = fresh();
    if (timer) { clearTimeout(timer); timer = 0; }
    return JSON.stringify(out);
  }
  function big(b) { return new Blob([b]).size > BEACON_MAX; }
  function plain(b) { try { F0(C.state, { method: 'POST', body: b }).catch(noop); } catch (e) { /* 다음 문서가 옛 값을 받는다 */ } }
  function post(b) {
    if (big(b)) { plain(b); return; }
    try {
      F0(C.state, { method: 'POST', body: b, keepalive: true }).catch(function () { plain(b); });
    } catch (e) { plain(b); }
  }
  function flush() { timer = 0; if (dirty()) post(taken()); }
  function touch() { if (!timer) timer = T0(flush, 700); }
  function changed(area, k, v) { changes[area][k] = v; touch(); }
  /* 떠나기 직전(R11) — 비콘 한 번. 로그인 뒤 첫 화면이 토큰을 알아야 한다. 몫을 넘는 한 번은 일반 POST 다 */
  function leave() {
    if (!dirty()) return;
    var b = taken(), ok = false;
    if (!big(b)) { try { ok = navigator.sendBeacon(C.state, b); } catch (e) { ok = false; } }
    if (!ok) post(b);
  }

  /* ── 저장소 흉내 ─────────────────────────────────────────────────────── */

  function storage(init, area) {
    var d = Object.create(null);
    Object.keys(init || {}).forEach(function (k) { d[k] = String(init[k]); });
    var api = {
      getItem: function (k) { k = String(k); return k in d ? d[k] : null; },
      setItem: function (k, v) { k = String(k); v = String(v); if (d[k] !== v) { d[k] = v; changed(area, k, v); } },
      removeItem: function (k) { k = String(k); if (k in d) { delete d[k]; changed(area, k, null); } },
      clear: function () { Object.keys(d).forEach(function (k) { api.removeItem(k); }); },
      key: function (i) { var ks = Object.keys(d); i = Number(i) >>> 0; return i < ks.length ? ks[i] : null; },
      get length() { return Object.keys(d).length; }
    };
    var proxy = new Proxy(api, {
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
    return proxy;
  }
  var LOCAL = storage(C.local, 'local'), SESSION = storage(C.session, 'session');
  Object.defineProperty(window, 'localStorage', { configurable: true, enumerable: true, get: function () { return LOCAL; } });
  Object.defineProperty(window, 'sessionStorage', { configurable: true, enumerable: true, get: function () { return SESSION; } });

  /* ── document.cookie 흉내 — 읽기는 받은 값 + 스크립트가 쓴 것, 쓰기는 지역 사전과 보낼 목록에 ─────────────────── */

  var jar = [];
  function jarSet(name, value) {
    for (var i = 0; i < jar.length; i++) if (jar[i][0] === name) { jar[i][1] = value; return; }
    jar.push([name, value]);
  }
  function jarDrop(name) { jar = jar.filter(function (c) { return c[0] !== name; }); }
  function nameValue(s) {
    var i = s.indexOf('=');
    return i < 0 ? ['', s.trim()] : [s.slice(0, i).trim(), s.slice(i + 1).trim()];
  }
  String(C.cookie || '').split(';').forEach(function (p) { if (p.trim()) { var nv = nameValue(p); jarSet(nv[0], nv[1]); } });
  Object.defineProperty(document, 'cookie', {
    configurable: true,
    get: function () { return jar.map(function (c) { return c[0] ? c[0] + '=' + c[1] : c[1]; }).join('; '); },
    set: function (v) {
      v = String(v);
      var parts = v.split(';'), nv = nameValue(parts[0]), maxAge = null, expires = null;
      for (var i = 1; i < parts.length; i++) {
        var a = nameValue(parts[i]), k = a[0].toLowerCase();
        if (k === 'max-age' && /^-?\d+$/.test(a[1])) maxAge = parseInt(a[1], 10);
        else if (k === 'expires') expires = Date.parse(a[1]);
      }
      var gone = maxAge !== null ? maxAge <= 0 : (expires !== null && !isNaN(expires) && expires <= Date.now());
      if (gone) jarDrop(nv[0]); else jarSet(nv[0], nv[1]);
      cookies.push(v);
      touch();
    }
  });

  /* ── 요청: fetch·XMLHttpRequest·EventSource ─────────────────────────── */

  var AUTH = 'X-Show-Authorization';                /* 팀 서버(`relayproto.REQ_DROP`)가 Authorization 을 지운다 */
  function tunnel(m) { m = String(m || 'GET').toUpperCase(); return m === 'GET' || m === 'POST' ? null : m; }
  function authed(h) { try { return !!h && new Headers(h).has('authorization'); } catch (e) { return false; } }
  function go(url, init) {
    init = init || {};
    var m = tunnel(init.method);
    if (m || authed(init.headers)) {
      var h = new Headers(init.headers || undefined);
      if (h.has('authorization')) { h.set(AUTH, h.get('authorization')); h['delete']('authorization'); }
      if (m) h.set('X-Show-Method', m);
      init = Object.assign({}, init, m ? { method: 'POST', headers: h } : { headers: h });
    }
    return F0(url, init);
  }
  window.fetch = function (input, init) {
    if (typeof Request === 'function' && input instanceof Request) {
      var r = input, url = fix(r.url);
      if (url === r.url && !tunnel((init && init.method) || r.method) && !r.headers.has('authorization') &&
          !authed(init && init.headers)) return F0(r, init);
      var base = { method: r.method, headers: r.headers, credentials: r.credentials, cache: r.cache, redirect: r.redirect,
                   referrer: r.referrer, integrity: r.integrity, keepalive: r.keepalive, signal: r.signal };
      if (r.method === 'GET' || r.method === 'HEAD' || (init && 'body' in init)) return go(url, Object.assign(base, init));
      return r.clone().arrayBuffer().then(function (b) { base.body = b; return go(url, Object.assign(base, init)); });
    }
    return go(input instanceof URL ? fix(input.href) : fix(input), init);
  };

  var XHR = window.XMLHttpRequest && XMLHttpRequest.prototype, xopen = XHR && XHR.open, xset = XHR && XHR.setRequestHeader;
  if (xopen) {
    XHR.open = function (method, url) {
      var a = Array.prototype.slice.call(arguments), m = tunnel(method);
      a[1] = fix(url);
      if (m) a[0] = 'POST';
      var out = xopen.apply(this, a);
      if (m) xset.call(this, 'X-Show-Method', m);
      return out;
    };
    XHR.setRequestHeader = function (name, value) {
      return xset.call(this, String(name).toLowerCase() === 'authorization' ? AUTH : name, value);
    };
  }

  var ES = window.EventSource;
  if (ES) {
    var Shown = function EventSource(url, opts) { return new ES(fix(url), opts); };
    Shown.prototype = ES.prototype;
    Object.setPrototypeOf(Shown, ES);
    window.EventSource = Shown;
  }

  /* ── 요소 주소: 속성 쓰기·setAttribute·innerHTML·window.open ─────────── */

  function hook(ctor, prop) {
    var proto = ctor && ctor.prototype, d = proto && Object.getOwnPropertyDescriptor(proto, prop);
    if (!d || !d.set) return;
    Object.defineProperty(proto, prop, { configurable: true, enumerable: d.enumerable, get: d.get,
                                         set: function (v) { d.set.call(this, fix(v)); } });
  }
  [[window.HTMLImageElement, 'src'], [window.HTMLScriptElement, 'src'], [window.HTMLLinkElement, 'href'],
   [window.HTMLAnchorElement, 'href'], [window.HTMLIFrameElement, 'src'], [window.HTMLSourceElement, 'src'],
   [window.HTMLMediaElement, 'src'], [window.HTMLFormElement, 'action']].forEach(function (p) { hook(p[0], p[1]); });

  var setAttr = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    var k = String(name).toLowerCase();
    return setAttr.call(this, name, k === 'src' || k === 'href' || k === 'action' ? fix(value) : value);
  };

  var inner = Object.getOwnPropertyDescriptor(Element.prototype, 'innerHTML');
  if (inner && inner.set) {
    Object.defineProperty(Element.prototype, 'innerHTML', { configurable: true, enumerable: inner.enumerable, get: inner.get,
      set: function (v) { inner.set.call(this, v == null ? v : fixHtml(String(v))); } });
  }

  /* 스크립트가 지어 넣는 `<style>` 글(`style.textContent = '…url("/x")…'`) — 실제 개발 슬롯의 상표 로고가 이 길이다 */
  var text = Object.getOwnPropertyDescriptor(Node.prototype, 'textContent');
  if (text && text.set && window.HTMLStyleElement) {
    Object.defineProperty(HTMLStyleElement.prototype, 'textContent', { configurable: true, enumerable: text.enumerable,
      get: text.get, set: function (v) { text.set.call(this, v == null ? v : fixCss(String(v))); } });
  }

  var wopen = window.open;
  window.open = function (url) {
    var a = Array.prototype.slice.call(arguments);
    if (a.length && a[0] != null) a[0] = fix(a[0]);
    return wopen.apply(window, a);
  };

  /* ── 최상위 폼 POST(R10) — 사외 최상위 폼 POST 는 SameSite=Lax 로 로그인 302 를 받으므로 fetch 로 보낸다 ────── */

  var submit0 = HTMLFormElement.prototype.submit;
  function formBody(form, sub, enc) {
    var fd;
    try { fd = sub ? new FormData(form, sub) : new FormData(form); } catch (e) { fd = new FormData(form); }
    if (enc === 'multipart/form-data') return fd;
    if (enc === 'text/plain') {
      var lines = [];
      fd.forEach(function (v, k) { lines.push(k + '=' + (typeof v === 'string' ? v : v.name) + '\r\n'); });
      return lines.join('');
    }
    var q = new URLSearchParams();
    fd.forEach(function (v, k) { q.append(k, typeof v === 'string' ? v : v.name); });
    return q;
  }
  function attr(sub, form, subName, formName) {
    return sub && sub.hasAttribute(subName) ? sub.getAttribute(subName) : form.getAttribute(formName);
  }
  function onSubmit(e) {
    var form = e.target;
    if (e.defaultPrevented || !(form instanceof HTMLFormElement)) return;
    var sub = e.submitter || null;
    if (String(attr(sub, form, 'formmethod', 'method') || 'get').toLowerCase() !== 'post') return;
    var target = String(attr(sub, form, 'formtarget', 'target') || '').toLowerCase();
    if (target && target !== '_self') return;
    var action = attr(sub, form, 'formaction', 'action');
    var enc = String(attr(sub, form, 'formenctype', 'enctype') || '').toLowerCase();
    e.preventDefault();
    F0(action ? fix(action) : location.href, { method: 'POST', body: formBody(form, sub, enc) })
      .then(function (r) {
        if (r.redirected) { location.assign(r.url); return; }
        return r.text().then(function (t) {
          document.open();
          document.write(fixHtml(t));
          document.close();
          arm();                                   /* document.open 은 문서·창의 듣기를 지운다 */
        });
      })
      .catch(function () { submit0.call(form); });
  }

  function arm() {
    window.addEventListener('beforeunload', leave);
    window.addEventListener('pagehide', leave);
    window.addEventListener('submit', onSubmit);   /* 창에서 듣는다 — 쪽의 듣기가 먼저 막을 기회를 갖는다 */
  }
  arm();
})();
