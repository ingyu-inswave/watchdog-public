/* 지금 보이는 화면 → JPEG(이슈 #20110). `window.wdBake(opt)` 는 {blob, url, w, h, masked, inAddr} 를 주는 약속이다(inAddr — 가린 값 가운데 화면 주소의 질의에도 있는 것이 있다).
   보이는 요소만 복제하고 스타일시트를 통째로 실어 SVG foreignObject 로 그린다. 화면은 읽기만 한다 — 요소도 속성도 스크롤도 안 건드린다.
   화면 읽기는 기다림 없이 한 번에 끝난다(뒤에 기다리는 것은 글꼴 받기와 그리기뿐). 굽는 사이 목록이 새로 그려져도 누른 순간의 화면이 나온다.

   화면 밖 요소는 속을 비운 자리표(`data-bk-off`)로 남겨 자리만 지킨다. 속을 비우면 레이아웃이 달라지는 길이 셋이라 자리표가 막는다
   (셋을 안 막은 실측 판은 스크롤한 이슈 상세가 80px 어긋났다).
     · `.x:empty{display:none}` 이 걸려 사라진다 → 빈칸 글자 하나를 넣는다.
     · 세로 flex 안의 `flex:1` 은 basis 0% 라 height 를 안 읽는다 → `flex:none`.
     · 첫·끝 자식에서 새어 나오던 여백이 없어진다 → 접힌 값을 재어(`edge`) 자리표에 준다.
   붙박이(sticky)는 손대지 않는다. 스크롤을 음수 여백으로 흉내 내면 그림 안에서도 브라우저가 같은 자리에 붙인다. */
(function(){
  var X = 'http://www.w3.org/1999/xhtml', MASK = '••••••', NOTE = '이 칸은 그림에 안 담긴다';
  var DROP = /^(SCRIPT|NOSCRIPT|TEMPLATE|LINK|STYLE|META|TITLE|BASE|HEAD|SOURCE|TRACK|DATALIST)$/;
  var BOX = /^(IFRAME|VIDEO|AUDIO|OBJECT|EMBED|FRAME)$/;
  var ASIS = /^(button|submit|reset|image|range|color)$/;                /* 값이 곧 보이는 모습인 칸 */
  var DOTS = /^(text|search|url|tel|email|password)$/;                  /* 점을 값으로 받는 칸 — 나머지(숫자·날짜)는 글 칸으로 바꿔 담는다 */
  var CULL = /^(block|flow-root|list-item|flex|grid|table|table-row|-webkit-box)$/;
  var PIN = /^(block|flow-root|list-item|flex|grid|table-row|-webkit-box|inline-block|inline-flex|inline-grid)$/;
  var FLOW = /^(block|flow-root|list-item|table-cell|table-caption|inline-block)$/;
  var KEEP = ['display', 'position', 'top', 'right', 'bottom', 'left', 'float', 'z-index', 'order', 'grid-area', 'flex', 'align-self', 'justify-self',
    'vertical-align', 'box-sizing', 'width', 'height', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left', 'padding-top', 'padding-right',
    'padding-bottom', 'padding-left', 'border-top', 'border-right', 'border-bottom', 'border-left', 'border-radius', 'object-fit', 'opacity', 'transform'];
  var VAL = /\[value[^\]]*\]/g;
  /* 그림 안에는 주소·포커스·마우스가 없다. 시트·접이를 열거나 자리를 바꾸는 상태는 표지(`data-bk-target` 등)로 옮긴다. 마우스의 말풍선(`:hover::after`)은 뺀다 */
  var STATE = /:(target|focus-within|hover(?!::))(?![\w-])/g;
  var fonts = {};                                                       /* 글꼴 주소 → data URL 약속(두 번째 굽기부터 안 받는다) */

  /* XML 1.0 이 못 담는 글자와 짝 없는 서로게이트를 뺀다 — 하나라도 남으면 그림 전체가 안 열린다 */
  function clean(s){
    return s.replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]|[\x00-\x08\x0B\x0C\x0E-\x1F\uD800-\uDFFF\uFFFE\uFFFF]/g,
      function(m){ return m.length === 2 ? m : ''; });
  }
  function num(v){ return parseFloat(v) || 0; }
  function put(c, s){ c.setAttribute('style', (c.getAttribute('style') || '') + ';' + s); }
  /* 한 창 여러 칸의 칸은 `matchMedia` 가 창 폭으로 묻는 말을 칸 폭으로 옮긴다(`web/slot.js`). 시트의 조건은 이미 옮겨져 있다 */
  function media(q){ return (window.matchMedia.real || window.matchMedia)(q); }
  function is(n, sel){ try { return n.matches(sel); } catch (e) { return false; } }       /* 모르는 의사 클래스는 던진다 */
  function outOfFlow(cs){ return cs.position === 'absolute' || cs.position === 'fixed'; }
  /* 글꼴이 화면에서 ascent 를 몇 화소 descent 로 빌려 줬나(0·1, 이슈 #20205). 리눅스·안드로이드 크로미움은 배율이 1 보다 큰 화면(글자 자리를
     화소보다 잘게 잡는다)에서 descent 를 내림한 글꼴의 ascent 1 화소를 descent 로 옮긴다. 그림 안은 배율 1 이라 안 옮긴다 — 글꼴이 다른 인라인
     (코드 알약)이 화면에서는 1 화소 낮게 서서 줄 상자를 더 늘리고, 그림에서는 덜 늘려 줄마다 위로 쌓였다(배율 2.625 대화 면 3px).
     canvas 는 화면과 같은 글꼴 값을 준다 — 화면 크기로 잰 값을 64 배로 재어 줄인 값(반올림·빌림이 1/64 화소로 준다)과 견준다. 반올림만이면 ascent·descent
     가 각각 반 화소 안에서 어긋나 둘의 차가 1 을 못 넘고, 빌리면 ascent 는 반 화소 넘게 작고 descent 는 반 화소 넘게 커서 1 을 넘는다(ascent 하나만 보면
     19.5 바로 밑 같은 반올림 경계를 빌림으로 읽는다). 빌리지 않는 플랫폼(윈도·맥), 배율 1, 웹 글꼴은 0 이다. 글꼴을 못 실은 canvas 도 차가 음수라 0 이다 */
  var lend = {}, pen;
  function lent(cs, z){
    var k = z + '|' + cs.fontStyle + '|' + cs.fontWeight + '|' + cs.fontSize + '|' + cs.fontFamily, s = num(cs.fontSize), m, big, one;
    function at(px){ pen.font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + px + 'px ' + cs.fontFamily; m = pen.measureText('x'); return [m.fontBoundingBoxAscent, m.fontBoundingBoxDescent]; }
    if (k in lend) return lend[k];
    pen = pen || document.createElement('canvas').getContext('2d');
    one = at(s); big = at(s * z * 64); m = at(s * z);
    /* b: 빌린 화소. h: 배율 크기의 글 높이(ascent+descent). one: 1 배 크기 글 높이를 배율만큼 키운 값 — 레이아웃이 어느 쪽인지 가린다(`zoomed`) */
    return (lend[k] = { b: (m[1] - big[1] / 64) - (m[0] - big[0] / 64) > 1 ? 1 : 0, h: m[0] + m[1], one: (one[0] + one[1]) * z });
  }
  /* 이 화면의 레이아웃이 글꼴을 배율 크기로 짜나 — 진짜 배율 화면은 그렇고, 배율 흉내(Playwright deviceScaleFactor)는 1 배로 짜서 빌림 판정이 안
     맞는다(고치면 오히려 줄마다 내려간다). 요소의 실제 글 높이가 배율 크기 값과 맞고 1 배 값과는 다를 때만 그렇다고 본다 — 둘이 같으면 가리지 못해 안 고친다 */
  function zoomed(n, cs, f, z){
    var q = n.getClientRects()[0], h = q && (q.height - num(cs.paddingTop) - num(cs.paddingBottom) - num(cs.borderTopWidth) - num(cs.borderBottomWidth)) * z;
    return !!q && Math.abs(h - f.h) < 0.1 && Math.abs(h - f.one) >= 0.1;
  }

  /* 부모 안에서 흐름에 서는 첫(끝) 블록 — 글이나 인라인이 먼저 나오면 없다 */
  function edgeKid(n, last, from){
    for (var k = from || (last ? n.lastChild : n.firstChild); k; k = last ? k.previousSibling : k.nextSibling) {
      if (k.nodeType === 3 && /\S/.test(k.data)) return null;
      if (k.nodeType !== 1) continue;
      var cs = getComputedStyle(k);
      if (cs.display === 'none' || outOfFlow(cs) || cs.cssFloat !== 'none') continue;
      if (cs.display === 'contents') return edgeKid(k, last);
      return /^(inline|ruby)/.test(cs.display) ? null : k;
    }
    return null;
  }
  /* 요소의 위(아래) 여백에 안쪽에서 새어 나온 여백을 접어 더한 값. 새는지는 좌표로 가린다 — 새면 부모와 자식의 변이 겹친다 */
  function edge(n, last, inner, own){
    var pos = 0, neg = 0;
    function add(v){ v = num(v); if (v > pos) pos = v; if (v < neg) neg = v; }
    (function go(e, skip, cs){
      cs = cs || getComputedStyle(e);
      var s = last ? 'Bottom' : 'Top', k, q, r;
      if (!skip) add(cs['margin' + s]);
      if (!/^(block|list-item)$/.test(cs.display) || cs.overflowY !== 'visible' || num(cs['padding' + s]) || num(cs['border' + s + 'Width'])) return;
      r = e.getBoundingClientRect();
      for (k = edgeKid(e, last); k; k = edgeKid(e, last, last ? k.previousSibling : k.nextSibling)) {
        q = k.getBoundingClientRect();
        if (Math.abs(last ? q.bottom - r.bottom : q.top - r.top) > 0.1) return;
        go(k);
        if (q.height) return;
        add(getComputedStyle(k)[last ? 'marginTop' : 'marginBottom']);   /* 높이 없는 칸은 위아래 여백이 함께 접힌다 */
      }
    })(n, inner, own);
    return pos + neg;
  }

  window.wdBake = function(opt){
    opt = opt || {};
    return new Promise(function(done, fail){
      var H = document.documentElement, B = document.body, vw = innerWidth, vh = innerHeight, cw = H.clientWidth || vw, z = devicePixelRatio || 1;
      var skip = opt.skip == null ? '.markui,div.ss,.ss-view,.ss-toast,.hkpromo' : opt.skip;      /* 맨 `.ss` 는 코드 색칠의 `span.ss` 까지 뺀다. `.hkpromo` 는 찍기 단추를 누른 탓에 뜬 익히기 알림 */
      var doc = document.implementation.createHTMLDocument('');          /* 죽은 문서 — 복제한 그림·영상이 다시 받지 않는다 */
      var masked = 0, inAddr = false, asked = [], seen = new Set();
      new URLSearchParams(location.search).forEach(function(v, k){ if (v.trim() && k !== 'wdslot' && k !== 'desk' && k !== 'wdstage' && k !== 'stage') asked.push(v.trim()); });

      /* 스타일 — 미디어 조건은 지금 화면에서 판정한다(pointer·hover·prefers-* 는 그림 안에서 안 맞는다). 글꼴은 쓰인 것만 싣는다 */
      var live = {}, css = [], wait = [], names = {}, inner = {}, vals = [], lost = [], sels = ['[style*="position"]', 'dialog[open]', '[popover]'];
      function wt(v){ return String(v || '400').replace('normal', '400').replace('bold', '700'); }
      function face(f, w){ return f.replace(/["']/g, '') + '|' + wt(w); }
      if (document.fonts) document.fonts.forEach(function(f){ if (f.status === 'loaded') live[face(f.family, f.weight)] = 1; });
      function font(r, base){
        var m = /url\(["']?([^"')]+)["']?\)/.exec(r.cssText), i = css.length, u;
        if (!m || !live[face(r.style.getPropertyValue('font-family'), r.style.getPropertyValue('font-weight'))]) return;
        u = new URL(m[1], base).href; css.push('');
        fonts[u] = fonts[u] || fetch(u).then(function(x){ if (!x.ok) throw new Error('font ' + x.status); return x.blob(); }).then(function(b){
          return new Promise(function(ok, no){ var f = new FileReader(); f.onload = function(){ ok(f.result); }; f.onerror = no; f.readAsDataURL(b); });
        });
        /* 못 받으면 그 글꼴 없이 굽는다 — 글은 다음 글꼴로 서고 아이콘은 이름이 글자로 선다. 다음에 누르면 다시 받는다 */
        wait.push(fonts[u].then(function(data){ css[i] = r.cssText.replace(m[0], function(){ return 'url("' + data + '")'; }); }, function(){ delete fonts[u]; }));
      }
      function eat(rules, base){
        for (var i = 0; i < rules.length; i++) {
          var r = rules[i], text;
          if (window.CSSMediaRule && r instanceof CSSMediaRule) { if (media(r.conditionText || r.media.mediaText).matches) eat(r.cssRules, base); }
          else if (window.CSSSupportsRule && r instanceof CSSSupportsRule) { if (CSS.supports(r.conditionText)) eat(r.cssRules, base); }
          else if (r.type === 5) font(r, base);
          else if (r.type !== 3) { text = r.cssText; css.push(text); loose(r, text); }
        }
      }
      /* 규칙을 한 번 훑어 복제가 알아야 할 것을 모은다 — 속을 보는 이름(`inner`), 값을 보는 선택자(`vals`), 글로 되돌리면 값이 비는 규칙(`lost`:
         `border:1px solid var(--x);border-left-width:3px` 를 크로미움은 `border-top-width: ;` 로 준다), 흐름을 벗어나는 이름(`names`).
         끝엣것은 요소마다 물으면 큰 화면에서 느리고, 좌표로 맞히면(elementFromPoint) 더 느리다 */
      function loose(r, text){
        if (r.cssRules && r.type !== 7) [].forEach.call(r.cssRules, function(x){ loose(x, x.cssText); });
        var s = r.selectorText || '', bad = s && text.match(/[\w-]+(?=: ;)/g), t;
        if (s.indexOf(':has(') >= 0) s.split(':has(').slice(1).forEach(function(x){ (x.match(/\.[\w-]+/g) || []).forEach(function(c){ inner[c.slice(1)] = 1; }); });
        if (bad) lost.push([s, bad]);
        (s.match(VAL) || []).forEach(function(v){ if (vals.indexOf(v) < 0) vals.push(v); });
        if (!s || !/position: (absolute|fixed)/.test(text) || !/^(absolute|fixed)$/.test(r.style.position)) return;
        while (t !== s) { t = s; s = s.replace(/\([^()]*\)/g, ''); }
        s.split(',').forEach(function(x){
          var m = /\.([\w-]+)[^\s>+~]*$/.exec(x);
          if (m) names[m[1]] = 1; else if (!/::/.test(x)) sels.push(r.selectorText);
        });
      }
      css.push(':where(a[href]){text-decoration:underline}');            /* 그림 안의 a 는 링크가 아니라 밑줄을 잃는다 */
      [].forEach.call(document.styleSheets, function(s){
        if (s.disabled || (s.media.mediaText && !media(s.media.mediaText).matches)) return;
        var rules; try { rules = s.cssRules; } catch (e) { return; }      /* 다른 출처의 시트는 못 읽는다 */
        eat(rules, s.href || document.baseURI);
      });
      /* 스크롤 막대는 그림 안에서 늘 자리를 먹는 꼴로 선다 — 끄고, 화면에서 자리를 먹던 폭만 안쪽 여백으로 비운다(`walk`) */
      css.push('*,*::before,*::after{animation:none!important;transition:none!important;scrollbar-width:none!important}',
        '[data-bk-off]{visibility:hidden!important;flex:none!important;min-width:0!important;min-height:0!important;max-width:none!important;max-height:none!important}');

      /* 화면에 보이는 그런 요소의 조상은, 제 상자가 화면 밖이어도(지나간 칸에 사는 알림·시트·메뉴) 자리표로 비우지 않는다 */
      function mark(list){
        for (var i = 0, e, r; i < list.length; i++) {
          if (list[i].checkVisibility && !list[i].checkVisibility()) continue;      /* 접힌 칸 속은 자리를 묻기만 해도 브라우저가 그 속을 새로 짠다 */
          r = list[i].getBoundingClientRect();
          if (r.width && r.height && r.bottom > 0 && r.top < vh) for (e = list[i]; e && !seen.has(e); e = e.parentElement) seen.add(e);
        }
      }
      /* 이름들을 한 번에 묻는다 — 하나씩 물으면 이름 수만큼 문서를 훑는다 */
      function having(o){ var k = Object.keys(o).filter(function(x){ return /^-?[a-z_]/i.test(x); }); return k.length ? document.querySelectorAll('.' + k.join(',.')) : []; }
      mark(having(names));
      sels.forEach(function(q){ try { mark(document.querySelectorAll(q)); } catch (e) { /* 이 브라우저가 모르는 선택자 */ } });

      /* 조상이 속을 보고 모양을 정하는 규칙(`body:has(.x)`)의 `.x` 가 어느 요소 속에 있나 — 자리표가 그 이름만 남긴다 */
      var holds = new Map();
      [].forEach.call(having(inner), function(x){
        x.classList.forEach(function(k){
          if (inner[k]) for (var e = x.parentElement, h; e; e = e.parentElement) {
            h = holds.get(e); if (!h) holds.set(e, h = {});
            if (h[k]) break;
            h[k] = 1;
          }
        });
      });
      var aim = document.querySelector(':target'), states = new Map();
      ['target', 'focus-within', 'hover'].forEach(function(k){
        [].forEach.call(document.querySelectorAll(':' + k), function(e){ states.set(e, (states.get(e) || []).concat(k)); });
      });

      function shell(n){
        var c, i, a, at;
        c = doc.createElementNS(n.namespaceURI, /^[A-Za-z][\w.-]*$/.test(n.localName) ? n.localName : 'span');   /* `o:p` 같은 이름은 XML 이 못 연다 */
        for (i = 0, at = n.attributes; i < at.length; i++) {
          a = at[i];
          if (/^on/i.test(a.name) || a.name === 'data-token' || a.name === 'srcdoc' || (a.name === 'value' && !/^(LI|PROGRESS|METER)$/.test(n.tagName))) continue;
          if (a.namespaceURI) c.setAttributeNS(a.namespaceURI, a.name, clean(a.value));
          else if (/^[A-Za-z_][\w.-]*$/.test(a.name) && a.name !== 'xmlns') c.setAttribute(a.name, clean(a.value));
        }
        if (n.tagName === 'INPUT') { c.removeAttribute('checked'); if (n.checked) c.setAttribute('checked', ''); }      /* 숨은 체크칸도 `:checked~` 로 모양을 정한다 */
        /* 값은 안 남기되 값을 보는 규칙(`[value=pick]`)은 걸리게 — 스타일에서도 같은 이름으로 바꿔 적는다 */
        if (n.hasAttribute('value')) for (i = 0; i < vals.length; i++) if (is(n, vals[i])) c.setAttribute('data-bk-v' + i, '');
        (states.get(n) || []).forEach(function(k){ c.setAttribute('data-bk-' + k, ''); });
        return c;
      }
      /* 속을 버리는 칸에 조상의 `:has()` 가 찾을 것만 남긴다 — 이름(`holds`)과 주소가 가리킨 자리 */
      function husk(n, c){
        var at = aim && n !== aim && n.contains(aim), i;
        if (!at && !holds.has(n)) return c;
        i = hide(c.appendChild(doc.createElement('i'))); i.textContent = ' ';
        if (holds.has(n)) i.setAttribute('class', Object.keys(holds.get(n)).join(' '));
        if (at) i.setAttribute('data-bk-target', '');
        return c;
      }
      function hide(c){ put(c, 'display:none!important'); return c; }
      function size(cs){
        var w = cs.width, h = cs.height;
        return (w === 'auto' ? '' : 'width:' + w + '!important;') + (h === 'auto' ? '' : 'height:' + h + '!important;');
      }
      /* 다른 태그로 바꿔 담는 칸(canvas·iframe·video) — 태그 이름에 걸린 규칙을 잃으므로 계산된 값을 적는다 */
      function swap(n, cs, tag){
        var c = doc.createElement(tag), s = '', i, v;
        if (n.getAttribute('class')) c.setAttribute('class', clean(n.getAttribute('class')));
        for (i = 0; i < KEEP.length; i++) if ((v = cs.getPropertyValue(KEEP[i]))) s += KEEP[i] + ':' + (v === 'inline' ? 'inline-block' : v) + ';';
        put(c, s + 'overflow:hidden');
        return c;
      }
      /* 그림의 픽셀 — 보이는 크기로 줄여 옮긴다. 다른 출처의 그림은 브라우저가 막으니 빈칸이다 */
      function pixels(n, w, h, r){
        try {
          var k = Math.min(1, Math.max(r.width / w, r.height / h) * Math.min(devicePixelRatio || 1, 2)) || 1, v = document.createElement('canvas');
          v.width = Math.max(1, Math.round(w * k)); v.height = Math.max(1, Math.round(h * k));
          v.getContext('2d').drawImage(n, 0, 0, v.width, v.height);
          return v.toDataURL('image/webp', 0.9);
        } catch (e) { return ''; }
      }
      function inSight(n, r, clip){
        if (!(r.width && r.height && r.right > clip[0] && r.bottom > clip[1] && r.left < clip[2] && r.top < clip[3])) return false;
        return n.checkVisibility ? n.checkVisibility({ visibilityProperty: true, opacityProperty: true }) : getComputedStyle(n).visibility === 'visible';
      }
      /* 글을 친 칸 — 값 대신 점. 글 길이가 달라져도 자리가 그대로이게 크기를 적는다 */
      function dots(n, c, cs, r, clip){
        if (inSight(n, r, clip)) { masked++; inAddr = inAddr || asked.indexOf(String(n.value || '').trim()) >= 0; }
        put(c, size(cs));
      }

      /* 사람이 값을 넣는 칸이면 값을 가리거나(글) 보이는 대로 옮기고(체크·단추·범위) 참 — 속은 더 볼 것이 없다 */
      function typed(n, c, cs, r, clip){
        var tag = n.tagName, type = n.type;
        if (tag === 'INPUT') {
          if (type === 'checkbox' || type === 'radio') return true;
          if (ASIS.test(type)) { if (n.hasAttribute('value') || type === 'range' || type === 'color') c.setAttribute('value', clean(n.value)); }
          else if (type !== 'hidden' && type !== 'file' && (n.value || (n.validity && n.validity.badInput))) {
            if (!DOTS.test(type)) c.setAttribute('type', 'text');
            c.setAttribute('value', MASK); dots(n, c, cs, r, clip);
          }
          return true;
        }
        if (tag === 'TEXTAREA') { if (n.value) { c.textContent = MASK; dots(n, c, cs, r, clip); } return true; }
        if (!n.isContentEditable || (n.parentElement && n.parentElement.isContentEditable) || !(/\S/.test(n.textContent) || n.querySelector('img,video,canvas'))) return false;
        c.textContent = MASK; dots(n, c, cs, r, clip);
        return true;
      }

      /* 안쪽 스크롤 — 그림 안에서는 굴릴 수 없어 속을 당긴다. 세로는 첫 블록의 음수 여백이라 안의 붙박이도 제자리에 붙는다 */
      function pull(n, c, cs, of){
        var t = n.scrollTop, l = n.scrollLeft, flex = /flex/.test(cs.display), k, w, p, i, kids, s, ks;
        var first = edgeKid(n, false), down = first && (flex ? cs.flexDirection === 'column' : FLOW.test(cs.display));
        var across = first && flex && cs.flexDirection === 'row' && !t;
        if (down && t > 0) {
          p = flex || of.get(first).hasAttribute('data-bk-off') ? 0 : edge(first, false, true);
          w = (flex ? num(getComputedStyle(first).marginTop) : edge(first, false)) - t;
          put(of.get(first), 'margin-top:' + (w >= p ? w : w - p) + 'px!important');
        }
        if (across) put(of.get(first), 'margin-left:' + (num(getComputedStyle(first).marginLeft) - l) + 'px!important');
        for (i = 0, kids = [].slice.call(c.childNodes); i < kids.length; i++) if (kids[i].nodeType === 3 && /\S/.test(kids[i].data)) {
          s = doc.createElement('span'); c.replaceChild(s, kids[i]); s.appendChild(kids[i]);
          put(s, 'position:relative;left:' + (across ? 0 : -l) + 'px;top:' + (down ? 0 : -t) + 'px');
        }
        for (k = n.firstElementChild; k; k = k.nextElementSibling) {
          if (!of.has(k)) continue;
          ks = getComputedStyle(k);
          if (ks.position === 'absolute') { if (cs.position !== 'static') put(of.get(k), 'translate:' + -l + 'px ' + -t + 'px'); }
          else if (ks.position === 'static' || ks.position === 'relative') put(of.get(k), 'position:relative!important;bottom:auto!important;right:auto!important;left:'
            + (num(ks.left) - (across ? 0 : l)) + 'px!important;top:' + (num(ks.top) - (down ? 0 : t)) + 'px!important');
        }
      }

      /* up: 부모의 display, 자리표 금지(글줄 맞춤이 속에 달린 자리), 잘리는 네모 */
      function walk(n, up){
        if (n.nodeType === 3) return doc.createTextNode(clean(n.data));
        if (n.nodeType !== 1) return null;
        var html = n.namespaceURI === X, tag = html ? n.tagName : '', c, k, d, cs, r, root, in_, of, s, va;
        if (DROP.test(tag)) return hide(doc.createElement(tag === 'HEAD' ? 'head' : 'script'));      /* 차례를 세는 선택자(:nth-child)가 안 밀리게 자리는 남긴다 */
        if (!html) {
          c = shell(n);
          if (n.localName === 'script') return null;
          for (k = n.firstChild; k; k = k.nextSibling) if ((d = walk(k, up))) c.appendChild(d);
          return c;
        }
        c = shell(n); cs = getComputedStyle(n); root = n === H || n === B;
        if (skip && !root && is(n, skip)) return hide(c);
        if (cs.display === 'none') return hide(husk(n, c));
        r = n.getBoundingClientRect();
        if (!root && !seen.has(n) && outOfFlow(cs) && (r.bottom < -20 || r.top > vh + 20 || (cs.position === 'fixed' && cs.visibility === 'hidden'))) return hide(husk(n, c));
        if (!root && !seen.has(n) && !up.whole && (r.bottom < -20 || r.top > vh + 20) && CULL.test(cs.display)
            && !(cs.display === 'table-row' && [].some.call(n.cells || [], function(x){ return x.rowSpan > 1; }))) {
          s = size(cs);
          if (FLOW.test(up.display) && cs.cssFloat === 'none') s += 'margin-top:' + edge(n, false, false, cs) + 'px!important;margin-bottom:' + edge(n, true, false, cs) + 'px!important';
          c.setAttribute('data-bk-off', ''); put(c, s);
          if (n.firstChild) c.appendChild(doc.createTextNode(' '));
          return husk(n, c);
        }
        if (!root && r.height && PIN.test(cs.display)) {                  /* 보이는 상자도 높이를 못 박는다 — 글줄 높이가 조금 달라도 아래로 안 쌓인다 */
          put(c, 'height:' + cs.height + '!important');
          d = edge(n, true, false, cs);                                   /* 높이가 정해지면 끝 자식의 여백이 부모 밖으로 안 샌다 */
          if (d !== num(cs.marginBottom)) put(c, 'margin-bottom:' + d + 'px!important');
        }
        for (k = 0; k < lost.length; k++) if (is(n, lost[k][0])) put(c, lost[k][1].map(function(q){ return q + ':' + cs.getPropertyValue(q); }).join(';'));
        if (cs.animationName !== 'none') put(c, 'opacity:' + cs.opacity + ';transform:' + cs.transform);    /* 움직임을 끄면 끝 모습이 아니라 처음 모습이 된다 */
        /* 부모와 빌림이 다른 인라인은 그 차이만큼 내려 화면의 줄 상자를 만든다(`lent`). 글자는 1 화소 낮게 서지만 줄은 안 쌓인다 */
        if (z !== 1 && !root && cs.display === 'inline' && up.cs && (d = lent(cs, z).b - lent(up.cs, z).b) && zoomed(n, cs, lent(cs, z), z)) {
          va = cs.verticalAlign === 'baseline' ? 0 : /^-?[\d.]+px$/.test(cs.verticalAlign) ? num(cs.verticalAlign) : null;
          if (va !== null) put(c, 'vertical-align:' + (va - d / z) + 'px!important');
        }
        if (is(n, ':modal') || is(n, ':popover-open')) {                  /* 맨 위 층은 그림 안에 없다 — 선 자리에 못 박고 뒤 막은 그림자로 */
          d = getComputedStyle(n, '::backdrop').backgroundColor;
          put(c, 'display:' + cs.display + '!important;position:fixed!important;inset:auto!important;left:' + r.left + 'px!important;top:' + r.top
            + 'px!important;margin:0!important;max-width:none!important;max-height:none!important;z-index:2147483647!important;' + size(cs)
            + 'box-shadow:' + (cs.boxShadow === 'none' ? '' : cs.boxShadow + ',') + '0 0 0 200vmax ' + (d || 'transparent') + '!important');
        }
        in_ = up.clip;
        if (cs.position === 'fixed') in_ = [0, 0, vw, vh];

        if (typed(n, c, cs, r, in_)) return c;
        if (tag === 'SELECT' && !n.multiple && n.size < 2) {               /* 닫힌 목록 — 고른 것만 보인다 */
          put(c, size(cs)); d = n.options[n.selectedIndex];
          if (d) { k = shell(d); k.setAttribute('selected', ''); k.textContent = clean(d.label || d.text); c.appendChild(k); }
          return c;
        }
        if (tag === 'OPTION') { c.removeAttribute('selected'); if (n.selected) c.setAttribute('selected', ''); }
        if (tag === 'IMG') {
          c.removeAttribute('srcset'); c.removeAttribute('src'); c.removeAttribute('loading'); put(c, size(cs));
          if (n.complete && n.naturalWidth && (d = pixels(n, n.naturalWidth, n.naturalHeight, r))) c.setAttribute('src', d);
          return c;
        }
        if (tag === 'CANVAS') {
          c = swap(n, cs, 'img');
          if (n.width && n.height && (d = pixels(n, n.width, n.height, r))) c.setAttribute('src', d);
          return c;
        }
        if (BOX.test(tag)) {
          c = swap(n, cs, 'div');
          if (tag === 'IFRAME') {
            put(c, 'background:var(--surface-2);color:var(--muted)');
            d = c.appendChild(doc.createElement('div')); d.textContent = NOTE; put(d, 'padding:8px;font-size:calc(12px * var(--uz, 1));line-height:calc(16px * var(--uz, 1))');
          }
          return c;
        }
        if (cs.display === 'table-cell' && (n.colSpan || 1) === 1) put(c, 'width:' + cs.width + '!important');      /* 비운 줄이 정하던 칸 폭 */
        if (!root && (cs.overflowX !== 'visible' || cs.overflowY !== 'visible')) {
          in_ = [Math.max(in_[0], r.left), Math.max(in_[1], r.top), Math.min(in_[2], r.right), Math.min(in_[3], r.bottom)];
          /* 자리를 먹는 스크롤 막대 — 그림에서는 막대 없이 그 폭만 비운다 */
          s = n.offsetWidth - n.clientWidth - num(cs.borderLeftWidth) - num(cs.borderRightWidth);
          d = n.offsetHeight - n.clientHeight - num(cs.borderTopWidth) - num(cs.borderBottomWidth);
          if (n.clientWidth && (s > 2 || d > 2)) put(c, 'box-sizing:border-box!important;width:' + n.offsetWidth + 'px!important;height:' + n.offsetHeight + 'px!important;padding-right:'
            + (num(cs.paddingRight) + Math.max(0, s)) + 'px!important;padding-bottom:' + (num(cs.paddingBottom) + Math.max(0, d)) + 'px!important;overflow:hidden!important');
        }
        of = !root && (n.scrollTop || n.scrollLeft) ? new Map() : null;
        up = { cs: cs, display: cs.display === 'contents' ? up.display : cs.display, clip: in_, whole: up.whole || /^inline/.test(cs.display) || /baseline/.test(cs.alignItems)
          || (cs.display === 'table-cell' && cs.verticalAlign === 'baseline') };
        for (k = n.firstChild; k; k = k.nextSibling) {
          if (tag === 'DETAILS' && !n.open && k.nodeType === 1 && k.tagName !== 'SUMMARY' && !(k.checkVisibility && k.checkVisibility())) d = hide(husk(k, shell(k)));
          else d = walk(k, up);
          if (d) { c.appendChild(d); if (of && k.nodeType === 1) of.set(k, d); }
        }
        if (of) pull(n, c, cs, of);
        return c;
      }

      var hs = getComputedStyle(H), bs = getComputedStyle(B), top = walk(H, { display: 'block', whole: false, clip: [0, 0, vw, vh] });
      /* 문서 뿌리 노릇 — 접힘 막기, 굴린 만큼 당기기, 화면으로 넘어갔던 overflow 되돌리기, 밝고 어두움 못 박기
         (밝고 어두움은 뿌리 `data-scheme` 이 정한다 — 셸 CSS 가 그 값(없으면 OS 어두움 폴백)으로 `color-scheme` 을 하나로 박으니 셸 화면에서 둘 다 남는 것은 속성 없는 밝은 창뿐이다, 이슈 #20317) */
      put(top, 'display:flow-root!important;position:relative!important;width:' + cw + 'px!important;margin:' + -scrollY + 'px 0 0 ' + -scrollX + 'px!important;overflow:visible!important;color-scheme:'
        + (/light/.test(hs.colorScheme) && /dark/.test(hs.colorScheme) ? (H.getAttribute('data-scheme') === 'dark' ? 'dark' : 'light') : hs.colorScheme));
      if (hs.overflowX === 'visible' && hs.overflowY === 'visible') put(top.querySelector('body'), 'overflow:visible!important');
      var back = /^(transparent|rgba\(0, 0, 0, 0\))$/.test(hs.backgroundColor) ? bs.backgroundColor : hs.backgroundColor;

      var frame = doc.createElement('div'), sheet = doc.createElement('style');
      /* 그림 안의 레이아웃은 화소 하나가 1px 인 화면의 것이다. 폰은 글줄 높이를 더 잘게 반올림해서 그대로 두면 줄마다 조금씩 어긋나 쌓인다 —
         화면의 배율로 키워 놓고(`zoom` 은 화면 배율과 같은 길을 탄다 — 글꼴의 화소 빌림만 빼고, `lent`) 그만큼 줄여 그린다(`z`). 그림의 크기(vw·vh 가 재는 것)는 그대로다 */
      frame.setAttribute('style', 'position:relative;overflow:hidden;contain:paint;width:' + cw + 'px;height:' + vh + 'px' + (z === 1 ? '' : ';zoom:' + z));
      frame.appendChild(sheet); frame.appendChild(top);

      Promise.all(wait).then(function(){
        /* 그림에서는 svg 가 뿌리다 — `:root` 규칙이 html 에도 걸리게 한다(세기는 그대로) */
        sheet.textContent = clean(css.join('\n').replace(/:root/g, ':is(html,:root)').replace(VAL, function(v){ var i = vals.indexOf(v); return i < 0 ? v : '[data-bk-v' + i + ']'; })
          .replace(STATE, '[data-bk-$1]'));
        var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + vw + '" height="' + vh + '" style="font-size:' + hs.fontSize + '"><foreignObject x="0" y="0" width="' + vw * z
          + '" height="' + vh * z + '"' + (z === 1 ? '' : ' transform="scale(' + 1 / z + ')"') + '>' + new XMLSerializer().serializeToString(frame) + '</foreignObject></svg>';
        if (opt.onsvg) opt.onsvg(svg);                                   /* 시험용 갈고리 */
        var im = new Image();
        im.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
        return im.decode().then(function(){ return im; });
      }).then(function(im){
        var k = Math.min(devicePixelRatio || 1, 2), v = document.createElement('canvas'), g;
        v.width = Math.round(vw * k); v.height = Math.round(vh * k);
        g = v.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, v.width, v.height);
        g.fillStyle = back; g.fillRect(0, 0, v.width, v.height);
        g.drawImage(im, 0, 0, v.width, v.height);
        v.toBlob(function(b){
          if (!b) { fail(new Error('그림을 못 만들었다')); return; }
          done({ blob: b, url: URL.createObjectURL(b), w: vw, h: vh, masked: masked, inAddr: inAddr });
        }, 'image/jpeg', 0.85);
      }).catch(fail);
    });
  };
})();
