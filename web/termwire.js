/* PC 붙기의 선(이슈 #20898) — 브라우저 쪽 암호와 채널. 선 위의 꼴(바이트 배치·열쇠 내는 법·글의 속)의 정본은 `termcrypt.py` 머리다.
     window.wdTermWire  {pure, device, forget, pairState, pairAsk, pairSelf, connect}
       채널(`termdoor.py` 의 짝) — 터미널 창 하나. 화면을 안 그린다.
              connect({pc, fresh, size: [칸, 줄]}) → ch. 부르자마자 잇기 시작한다. `fresh` 면 산 셸을 끝내고 새로 연다. 새로 부른 것은 늘 화면을 비우고 셸이
                                           쥔 마지막 256KB 부터 다시 그린다 — 넘겨준 창이 「여기로 가져오기」를 할 때, 그사이 셸이 새것으로 바뀌었을 수 있다
              ch.key(글)                   글쇠. 아직 안 이어졌으면(`joining`) 들고 있다가 보내고, 끊긴 동안(`lost`)과 끝난 뒤에는 버린다
              ch.size(칸, 줄) · ch.touch()(계속 쓰기) · ch.end()(셸을 끝낸다)
              ch.hide(bool)                가려진 창은 듣지 않고 60초마다 살아 있다고만 한다
              ch.close()                   이 창만 그만둔다. 셸은 산다. 그 뒤로 사건이 안 온다
              ch.state()                   지금 형편
              ch.on(이름, fn)
                'state' (형편)             joining 잇는 중 · on 이어짐 · lost 끊겨서 다시 잇는 중 · unreach 안 닿음 · stopped 그만뒀다. 뒤의 둘은 끝이라 다시
                                           하려면 connect 를 새로 부른다
                'out'   (자리, 바이트, 끊김)  화면 글(Uint8Array). 글자가 가운데서 잘려 올 수 있으니 글로 바꾸지 말고 준다. `끊김` 이면 앞 글과 안 이어진다 —
                                           화면을 비우고 그린다. `connect` 뒤 첫 글은 늘 그렇고(셸이 아직 아무것도 안 냈으면 그때까지 안
                                           온다), 저절로 다시 이은 것은 그린 데서 이어진다
                'msg'   (사전)             on · echo · soon · taken · end · fail · full. `state` 보다 먼저 온다. soon 은 여러 번 오고 마지막 `left` 가 맞다. null 이면
                                           예고를 거둔 것이다. `on` 뒤에는 늘 echo(켜짐)와 soon(null)이 따라와 앞 연결에서 들은 것을 되돌린다. 답을 못 들은
                                           거절도 이 꼴로 준다 — fail 의 why 는 정본의 것과 `token`(화면을 새로 열어야 한다), 기능을 껐으면 end/off
       허락(`termkeys.py` 의 짝) — 이 브라우저의 기기 열쇠는 IndexedDB 에 꺼낼 수 없는 꼴로 둔다. 요청이 안 되면 모두 던진다(오류의 `status` 는 HTTP 코드, 못 닿았으면 0).
              device()                     → {id, key}, 허락 전이면 null. 관제소에서 끊긴 것은 여기서 모른다
              forget()                     이 브라우저의 것만 지운다
              pairState()                  → {open, left, left_tries}. 물어도 청함으로 세지 않는다
              pairAsk(onDigits, signal?)   → 'ok' | 'no' | 'shut' | 'wait'. 숫자가 서면 onDigits('012345') 를 한 번 부르고 허락을 기다린다. `signal` 로 그만두면 'no'.
                                           'shut' 는 받기가 닫힘, 'wait' 는 이 브라우저가 5분에 세 번을 다 써 기다려야 함. 셈을 적을 수 없으면 던진다
              pairSelf(label)              → 'ok' | 'no'. 직접 주소의 등록한 브라우저만 된다
       pure — DOM 없는 암호 조각(node 에서도 `require` 로 읽는다, tests/test_termcrypt.py). 모두 async 이고 바이트는 Uint8Array 다.
              pair()                       → {pub(65), shared(peer) → z(32)}. 비밀 열쇠는 꺼낼 수 없다.
              transcript(pubB,nB,pubS,nS)  → salt(32)
              deviceKey(z, tr)             → 꺼낼 수 없는 HMAC 열쇠(CryptoKey) — IndexedDB 에 그대로 둔다
              channelKeys(z, devKey, tr)   → [up, down] (꺼낼 수 없는 AES-GCM 열쇠)
              digits(pubB,nB,pubS,nS)      → 여섯 자리 글
              commit(pubB, nB)             → 지문(32)
              seal(key, num, aad, data)    → 번호‖암호문‖표식
              open(key, frame, aad)        → [num, data]. 차례 검사는 부르는 쪽이 한다.
   `crypto.subtle` 은 https(또는 localhost) 문서에만 있다. */
(function(root){
  'use strict';

  /* ── 암호 ── `termcrypt.py` 의 짝. 예외 글에 값을 싣지 않는다. */
  var pure = (function(){
    var PUB_LEN = 65, NONCE_LEN = 32, KEY_LEN = 32, NUM_LEN = 8, TAG_LEN = 16;
    var ECDH = {name: 'ECDH', namedCurve: 'P-256'};
    var HMAC = {name: 'HMAC', hash: 'SHA-256', length: 256};
    var enc = new TextEncoder();

    function subtle(){ return root.crypto.subtle; }

    function sized(value, size, why){
      if (!(value instanceof Uint8Array) || value.length !== size) throw new Error(why);
      return value;
    }

    function point(value){
      sized(value, PUB_LEN, '공개 열쇠가 아니다');
      if (value[0] !== 4) throw new Error('공개 열쇠가 아니다');    /* 비압축 꼴만 */
      return value;
    }

    function cat(parts){
      var size = parts.reduce(function(n, p){ return n + p.length; }, 0), out = new Uint8Array(size), at = 0;
      parts.forEach(function(p){ out.set(p, at); at += p.length; });
      return out;
    }

    function joined(pub, n){ return cat([point(pub), sized(n, NONCE_LEN, '난수 길이가 틀리다')]); }

    async function sha256(data){ return new Uint8Array(await subtle().digest('SHA-256', data)); }

    async function pair(){
      var keys = await subtle().generateKey(ECDH, false, ['deriveBits']);
      return {
        pub: new Uint8Array(await subtle().exportKey('raw', keys.publicKey)),
        shared: async function(peer){
          point(peer);
          var other;
          try { other = await subtle().importKey('raw', peer, ECDH, false, []); }     /* 곡선 밖의 점은 여기서 걸린다 */
          catch (e) { throw new Error('공개 열쇠가 아니다'); }
          return new Uint8Array(await subtle().deriveBits({name: 'ECDH', public: other}, keys.privateKey, 256));
        }
      };
    }

    async function transcript(pubB, nB, pubS, nS){ return sha256(cat([joined(pubB, nB), joined(pubS, nS)])); }

    async function hkdfKey(ikm, salt, info, algorithm, usages){
      var base = await subtle().importKey('raw', ikm, 'HKDF', false, ['deriveKey']);
      var params = {name: 'HKDF', hash: 'SHA-256', salt: salt, info: enc.encode(info)};
      return subtle().deriveKey(params, base, algorithm, false, usages);
    }

    async function deviceKey(z, tr){
      sized(z, KEY_LEN, '열쇠 길이가 틀리다');
      sized(tr, KEY_LEN, '주고받은 값의 길이가 틀리다');
      return hkdfKey(z, tr, 'wd-term device', HMAC, ['sign']);
    }

    async function channelKeys(z, devKey, tr){
      sized(z, KEY_LEN, '열쇠 길이가 틀리다');
      sized(tr, KEY_LEN, '주고받은 값의 길이가 틀리다');
      var ikm = new Uint8Array(await subtle().sign('HMAC', devKey, z));
      var aes = {name: 'AES-GCM', length: 256}, both = ['encrypt', 'decrypt'];
      return [await hkdfKey(ikm, tr, 'wd-term up', aes, both), await hkdfKey(ikm, tr, 'wd-term down', aes, both)];
    }

    async function digits(pubB, nB, pubS, nS){
      var seen = await sha256(cat([enc.encode('wd-term code'), joined(pubB, nB), joined(pubS, nS)]));
      var n = new DataView(seen.buffer).getBigUint64(0);
      return String(n % 1000000n).padStart(6, '0');
    }

    async function commit(pubB, nB){ return sha256(joined(pubB, nB)); }

    function gcm(num, aad){
      var iv = new Uint8Array(12);
      new DataView(iv.buffer).setBigUint64(12 - NUM_LEN, BigInt(num));
      return {name: 'AES-GCM', iv: iv, additionalData: aad, tagLength: TAG_LEN * 8};
    }

    async function seal(key, num, aad, data){
      if (!Number.isSafeInteger(num) || num < 1) throw new Error('번호가 범위 밖이다');
      var params = gcm(num, aad);
      var body = new Uint8Array(await subtle().encrypt(params, key, data));
      return cat([params.iv.subarray(12 - NUM_LEN), body]);
    }

    async function open(key, frame, aad){
      if (!(frame instanceof Uint8Array) || frame.length < NUM_LEN + TAG_LEN) throw new Error('안 풀린다');
      var num = Number(new DataView(frame.buffer, frame.byteOffset, NUM_LEN).getBigUint64(0));
      if (!Number.isSafeInteger(num) || num < 1) throw new Error('안 풀린다');
      try { return [num, new Uint8Array(await subtle().decrypt(gcm(num, aad), key, frame.subarray(NUM_LEN)))]; }
      catch (e) { throw new Error('안 풀린다'); }
    }

    return {pair: pair, transcript: transcript, deviceKey: deviceKey, channelKeys: channelKeys, digits: digits,
            commit: commit, seal: seal, open: open};
  })();

  /* ── 허락 ── 기기 열쇠를 나눠 가지고 간직한다. 숫자와 열쇠는 콘솔 로그와 오류 글에 싣지 않는다. */
  var allow = (function(){
    var STORE = 'dev', SLOT = 'me', ASKED = 'asked', ASKS = 3, ASKED_MS = 300 * 1000;        /* `termkeys.py` 의 ASKS·OPEN_SEC */
    var STORE_MS = 5000, POLL_MS = 1000, ASK_MS = 330 * 1000;      /* 받기는 5분이다 */

    /* 관제소마다 따로 — 도메인 하나에 여러 사람의 관제소가 경로만 달리해 선다 */
    function base(){ return root.WD_BASE || ''; }

    function b64(u){ return root.btoa(String.fromCharCode.apply(null, u)); }

    function bytes(s){ return Uint8Array.from(root.atob(s), function(c){ return c.charCodeAt(0); }); }

    function nap(ms){ return new Promise(function(ok){ setTimeout(ok, ms); }); }

    /* 한 번에 열고 닫는다 — 드물게 쓰고, 열어 두면 다른 창의 판 올리기를 막는다 */
    function disk(mode, f){
      return new Promise(function(ok, no){
        var t = setTimeout(function(){ no(new Error('이 브라우저의 저장소가 답하지 않는다')); }, STORE_MS), db = null, out;
        function end(done, v){ clearTimeout(t); if (db) db.close(); done(v); }
        function bad(){ end(no, new Error('이 브라우저에 열쇠를 못 둔다')); }
        try {
          var rq = root.indexedDB.open('wd-term' + base(), 1);
          rq.onupgradeneeded = function(){ rq.result.createObjectStore(STORE); };
          rq.onerror = rq.onblocked = bad;
          rq.onsuccess = function(){
            db = rq.result;
            try {
              var tx = db.transaction(STORE, mode), q = f(tx.objectStore(STORE));
              q.onsuccess = function(){ out = q.result; };
              tx.oncomplete = function(){ end(ok, out); };
              tx.onerror = tx.onabort = bad;
            } catch (e) { bad(); }
          };
        } catch (e) { bad(); }
      });
    }

    async function device(){ return (await disk('readonly', function(s){ return s.get(SLOT); })) || null; }

    async function forget(){ await disk('readwrite', function(s){ return s['delete'](SLOT); }); }

    /* 열쇠를 못 두면 방금 받은 허락을 도로 끊는다 — 아무도 못 쓰는 기기가 목록에 남지 않게 */
    async function keep(id, key){
      try { await disk('readwrite', function(s){ return s.put({id: id, key: key}, SLOT); }); }
      catch (e) { await post('drop', {id: id}).catch(function(){}); throw e; }
    }

    function fault(status, why){ var e = new Error(why); e.status = status; return e; }

    async function post(step, body){
      var el = root.document.querySelector('[data-token]'), r, got;
      try {
        r = await root.fetch(base() + '/term/pair/' + step, {method: 'POST', credentials: 'same-origin', cache: 'no-store', body: JSON.stringify(body || {}),
          headers: {'Content-Type': 'application/json', 'X-Watchdog-Token': (el && el.getAttribute('data-token')) || ''}});
        got = await r.json();
      } catch (e) { throw fault(r && r.status >= 400 ? r.status : 0, '관제소에 닿지 못했다'); }
      if (!r.ok) throw fault(r.status, (got && got.error) || '관제소가 거절했다');
      return got;
    }

    /* 답을 잃은 것만 다시 보낸다 — 같은 것을 두 번 받아도 괜찮은 걸음(`show`)에만 쓴다 */
    async function again(step, body){
      for (var n = 0; ; n++) {
        try { return await post(step, body); }
        catch (e) { if (e.status || n >= 4) throw e; }
        await nap(POLL_MS);
      }
    }

    async function fresh(){ return {p: await pure.pair(), n: root.crypto.getRandomValues(new Uint8Array(32))}; }

    async function keyFrom(me, pub, n){ return pure.deviceKey(await me.p.shared(pub), await pure.transcript(me.p.pub, me.n, pub, n)); }

    function pairState(){ return post('state'); }

    /* 이 브라우저가 지문의 원본을 더 내놓아도 되나(5분에 셋). `spend` 면 하나 쓴다. 관제소의 셈만으로는 모자란다: 중계가 관제소인 척 답하면 거기서는 안
       보이고, 제가 쥔 숫자와 맞을 때까지 뽑을 수 있다. 읽기와 적기가 한 거래라 창 여럿이 함께 청해도 셋이다. 「허락됐다」는 답에도 지우지 않는다 — 그것도
       중계가 지어낼 수 있다. */
    async function room(spend){
      var ok = false;
      await disk('readwrite', function(s){
        var q = s.get(ASKED);
        q.onsuccess = function(){
          var now = Date.now(), near = (q.result || []).map(function(t){ return Math.min(t, now); }).filter(function(t){ return now - t < ASKED_MS; });
          ok = near.length < ASKS;
          s.put(ok && spend ? near.concat(now) : near, ASKED);
        };
        return {};
      });
      return ok;
    }

    async function pairAsk(onDigits, signal){
      function gone(){ return !!(signal && signal.aborted); }
      function quit(){ post('quit', {rid: got.rid}).catch(function(){}); return 'no'; }      /* 안 알리면 허락하는 쪽이 아무도 안 기다리는 숫자를 허락한다 */
      await device();                                    /* 열쇠를 못 두는 브라우저(사생활 보호 창)면 청함을 쓰기 앞에 던진다 */
      if (!await room(false)) return 'wait';
      var me = await fresh(), got;
      if (gone()) return 'no';
      try { got = await post('hi', {commit: b64(await pure.commit(me.p.pub, me.n))}); }
      catch (e) { if (e.status === 409) return 'shut'; throw e; }
      var pub = bytes(got.pub), n = bytes(got.n), key = await keyFrom(me, pub, n);
      if (!await room(true)) return 'wait';              /* 내놓기 앞에 적는다 — 답을 못 받은 것도 센다 */
      if (!(await again('show', {rid: got.rid, pub: b64(me.p.pub), n: b64(me.n)})).ok) return 'no';
      if (gone()) return quit();
      onDigits(await pure.digits(me.p.pub, me.n, pub, n));
      for (var until = Date.now() + ASK_MS; Date.now() < until;) {
        await nap(POLL_MS);
        if (gone()) return quit();
        var said;
        try { said = await post('wait', {rid: got.rid}); }
        catch (e) { if (e.status && e.status < 500) throw e; continue; }      /* 끊긴 사이에 허락됐을 수 있다 */
        if (said.s === 'ok') { await keep(said.id, key); return 'ok'; }
        if (said.s !== 'wait') return 'no';
      }
      return 'no';
    }

    async function pairSelf(label){
      await device();
      var me = await fresh(), got;
      try { got = await post('self', {pub: b64(me.p.pub), n: b64(me.n), label: label || ''}); }
      catch (e) { if (e.status === 403) return 'no'; throw e; }
      await keep(got.id, await keyFrom(me, bytes(got.pub), bytes(got.n)));
      return 'ok';
    }

    return {device: device, forget: forget, pairState: pairState, pairAsk: pairAsk, pairSelf: pairSelf, base: base, b64: b64, bytes: bytes};
  })();

  /* ── 채널 ──
     글 하나의 답을 받은 뒤 다음 글을 보낸다. 답을 잃으면 같은 바이트로 다시 보낸다 — 콘솔은 바로 앞과 같은 글에만 앞의 답을 준다. 안 되면 채널(`link`)을
     버리고 새로 맺는다. 지킴이가 마지막으로 친 묶음의 번호를 `on.seq` 로 알려 주므로, 답을 못 받은 묶음은 그보다 뒤의 것만 같은 번호로 다시 보낸다.
     끝난 `link` 의 답이 늦게 와도 `link === now` 가 거른다. */
  function connect(opts){
    var KEYS_MAX = 16384, BACK = [1, 2, 5, 10], JOIN_MS = 15000, BEAT_MS = 60000, UP_MS = 15000, DOWN_MS = 40000, RESEND = [500, 1000];
    var enc = new TextEncoder(), dec = new TextDecoder(), fns = {state: [], out: [], msg: []};
    var win = allow.b64(root.crypto.getRandomValues(new Uint8Array(9)));
    var state = '', link = null, hidden = false, ever = false;
    var size = opts.size || [80, 24], sized = false, touched = false, ending = false, beat = false;
    var keys = '', wait = [], next = 1;               /* 안 보낸 글쇠, 지킴이가 쳤다고 안 한 묶음 [{n, d}], 다음 묶음의 번호 */
    var at = null;                                    /* 그린 데까지. 저절로 다시 이을 때만 말한다 */
    var fails = 0, since = 0, keepMs = 30 * 60000, backT = null, joinT = null;

    function emit(name){
      var args = [].slice.call(arguments, 1);
      fns[name].slice().forEach(function(f){
        try { f.apply(null, args); } catch (e) { setTimeout(function(){ throw e; }, 0); }      /* 화면의 잘못이 선을 멈추지 않게 */
      });
    }

    function turn(s){ if (s !== state) { state = s; emit('state', s); } }

    function over(){ return state === 'stopped' || state === 'unreach'; }

    /* ── 채널 하나의 처음과 끝 ── */

    function drop(){
      clearTimeout(joinT); clearTimeout(backT);
      joinT = backT = null;
      if (link) { link.quit.abort(); if (link.ear) link.ear.abort(); }
      link = null;
    }

    function stop(s, said){
      drop();
      clearInterval(beatT);
      keys = ''; wait = [];
      if (said) emit('msg', said);
      turn(s);
    }

    /* 이 채널은 못 쓴다 — 쉬었다가 새로 맺는다 */
    function lose(l){
      if (l !== link || over()) return;
      drop();
      var now = Date.now();
      if (ever && state !== 'lost') { keys = ''; touched = ending = false; fails = 0; since = now; turn('lost'); }
      if (!since) since = now;
      var ms = BACK[Math.min(fails++, BACK.length - 1)] * 1000, left = since + JOIN_MS - now;
      if (ever ? now - since + ms > keepMs : left <= 0) return stop(ever ? 'stopped' : 'unreach');
      if (!ever) ms = Math.min(ms, left);
      backT = setTimeout(join, ms);
    }

    async function join(){
      drop();
      var l = link = {ch: '', up: null, down: null, sent: 0, got: 0, on: false, busy: false, first: true, again: [], quit: new AbortController(), ear: null};
      if (!since) since = Date.now();
      /* 처음 여는 것은 쉬는 틈까지 합쳐 15초, 다시 잇는 것은 한 번에 15초 */
      joinT = setTimeout(function(){ if (ever) lose(l); else stop('unreach'); }, ever ? JOIN_MS : Math.max(0, since + JOIN_MS - Date.now()));
      try {
        var dev = await allow.device();
        if (l !== link) return;
        if (!dev) return stop('stopped', {t: 'fail', why: 'device'});
        var p = await pure.pair(), n = root.crypto.getRandomValues(new Uint8Array(32));
        var r = await ask(l, '/term/open', JSON.stringify({dev: dev.id, pub: allow.b64(p.pub), n: allow.b64(n)}), 'application/json', UP_MS);
        if (!r || r.status !== 200) return refused(l, r);
        var got = JSON.parse(dec.decode(r.body)), pub = allow.bytes(got.pub);
        var ks = await pure.channelKeys(await p.shared(pub), dev.key, await pure.transcript(p.pub, n, pub, allow.bytes(got.n)));
        if (l !== link) return;
        l.ch = got.ch; l.up = ks[0]; l.down = ks[1];
        listen(l); pump(l);
      } catch (e) { lose(l); }
    }

    /* 거절된 답 — 다시 해도 같은 것이면 그만두고, 나머지는 새로 맺는다 */
    function refused(l, r){
      if (l !== link) return;
      var why = '';
      if (r && r.status === 403) {
        try { why = JSON.parse(dec.decode(r.body)).why; } catch (e) {}
        return stop('stopped', {t: 'fail', why: why || 'token'});
      }
      if (r && r.status === 404) return stop('stopped', {t: 'end', why: 'off'});
      lose(l);
    }

    /* 요청 하나 → {status, body}, 못 닿았거나 시한이 지났으면 null */
    async function ask(l, path, body, type, ms, ear){
      var ctl = new AbortController(), t = setTimeout(function(){ ctl.abort(); }, ms), el = root.document.querySelector('[data-token]');
      function cut(){ ctl.abort(); }
      (ear || l.quit).signal.addEventListener('abort', cut);
      try {
        var head = {'X-Watchdog-Token': (el && el.getAttribute('data-token')) || ''};
        if (type) head['Content-Type'] = type;
        var r = await root.fetch(allow.base() + path, {method: body === null ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store',
          headers: head, body: body === null ? undefined : body, signal: ctl.signal});
        return {status: r.status, body: new Uint8Array(await r.arrayBuffer())};
      } catch (e) { return null; }
      finally { clearTimeout(t); (ear || l.quit).signal.removeEventListener('abort', cut); }
    }

    /* ── 올리기 ── */

    function take(l){
      var b, n;
      if (l.first) { l.first = false; sized = false; return {t: 'attach', pc: opts.pc, 'new': !ever && !!opts.fresh, at: at, cols: size[0], rows: size[1], win: win, again: ever}; }
      if (!l.on) return null;
      if (sized) { sized = false; return {t: 'size', cols: size[0], rows: size[1]}; }
      if (touched) { touched = false; return {t: 'touch'}; }
      if (ending) { ending = false; return {t: 'end'}; }
      if ((b = l.again.shift())) return {t: 'key', n: b.n, d: b.d};
      if (keys) {
        n = Math.min(keys.length, KEYS_MAX);
        if (n < keys.length && keys.charCodeAt(n - 1) >= 0xD800 && keys.charCodeAt(n - 1) < 0xDC00) n--;      /* 글자를 반으로 안 자른다 */
        b = {n: next++, d: keys.slice(0, n)};
        keys = keys.slice(n);
        wait.push(b);
        return {t: 'key', n: b.n, d: b.d};
      }
      if (beat) { beat = false; return {t: 'beat'}; }
      return null;
    }

    async function pump(l){
      if (l.busy) return;
      l.busy = true;
      try {
        for (var m; l === link && l.up && (m = take(l));) {
          var frame = await pure.seal(l.up, ++l.sent, enc.encode(l.ch + '|up'), enc.encode(JSON.stringify(m))), r = null;
          for (var i = 0; l === link; i++) {
            r = await ask(l, '/term/up/' + l.ch, frame, 'application/octet-stream', UP_MS);
            if ((r && r.status < 500) || i >= RESEND.length) break;
            await nap(l, RESEND[i]);
          }
          if (l !== link) return;
          if (!r || r.status !== 200) return refused(l, r);
        }
      } catch (e) { lose(l); }
      finally { l.busy = false; }
    }

    function nap(l, ms){
      return new Promise(function(ok){
        var t = setTimeout(ok, ms);
        l.quit.signal.addEventListener('abort', function(){ clearTimeout(t); ok(); });
      });
    }

    function send(){ if (link) pump(link); }

    /* ── 듣기 ── 이어질 때까지는 가려진 창도 듣는다. 안 그러면 이어졌다는 말을 못 듣는다 */

    async function listen(l){
      if (l.ear) return;
      try {
        for (var miss = 0; l === link && (!hidden || !l.on);) {
          l.ear = new AbortController();
          var r = await ask(l, '/term/down/' + l.ch + '?after=' + l.got, null, '', DOWN_MS, l.ear);
          if (l !== link) return;
          if (r && r.status === 200) { miss = 0; await read(l, r.body); continue; }
          if (l.ear.signal.aborted) continue;                       /* 가려져서 끊은 것이다 */
          if (r && r.status < 500 || miss >= RESEND.length) return refused(l, r);
          await nap(l, RESEND[miss++]);
        }
      } catch (e) { lose(l); }
      finally { l.ear = null; if (l === link && !hidden) setTimeout(function(){ if (l === link && !hidden) listen(l); }, 0); }
    }

    async function read(l, b){
      var view = new DataView(b.buffer, b.byteOffset, b.length), aad = enc.encode(l.ch + '|down');
      for (var i = 0; i < b.length;) {
        var n = view.getUint32(i), got = await pure.open(l.down, b.slice(i + 4, i + 4 + n), aad);
        i += 4 + n;
        if (l !== link) return;
        if (got[0] <= l.got) continue;
        if (got[0] !== l.got + 1) throw new Error('번호가 건너뛰었다');
        l.got = got[0];
        if (got[1][0] === 111) {                                    /* 'o' */
          var from = Number(new DataView(got[1].buffer, got[1].byteOffset + 1, 8).getBigUint64(0)), data = got[1].subarray(9), cut = from !== at;
          at = from + data.length;
          emit('out', from, data, cut);
        } else heard(l, JSON.parse(dec.decode(got[1].subarray(1))));
        if (l !== link) return;
      }
    }

    function heard(l, m){
      if (m.t === 'ack') { wait = wait.filter(function(b){ return b.n > m.n; }); return; }
      if (m.t === 'on') {
        clearTimeout(joinT); joinT = null;
        wait = ever ? wait.filter(function(b){ return b.n > m.seq; }) : [];
        if (wait.length && wait[0].n !== m.seq + 1) wait = [];       /* 다른 셸이다 */
        l.again = wait.slice();
        next = m.seq + wait.length + 1;
        l.on = ever = true; fails = since = 0;
        if (typeof m.keep === 'number') keepMs = m.keep * 60000;
        emit('msg', m);
        emit('msg', {t: 'echo', on: true});                          /* 지킴이는 막 붙은 창에 여기서 달라진 것만 말한다 */
        emit('msg', {t: 'soon', left: null});
        if (l !== link) return;
        turn('on');
        return send();
      }
      if (m.t === 'end' || m.t === 'taken' || m.t === 'fail' || m.t === 'full') return stop(m.why === 'unreach' ? 'unreach' : 'stopped', m);
      emit('msg', m);
    }

    var beatT = setInterval(function(){ if (hidden && link && link.on) { beat = true; send(); } }, BEAT_MS);

    var ch = {
      state: function(){ return state; },
      on: function(name, f){ fns[name].push(f); return ch; },
      key: function(s){ if (state === 'on' || state === 'joining') { keys += s; send(); } },
      size: function(c, r){ if (c !== size[0] || r !== size[1]) { size = [c, r]; sized = true; send(); } },
      touch: function(){ if (state === 'on') { touched = true; send(); } },
      end: function(){ if (state === 'on') { ending = true; send(); } },
      hide: function(h){
        hidden = !!h;
        if (hidden) { if (link && link.on && link.ear) link.ear.abort(); }
        else if (link && link.ch) listen(link);
        else if (backT && state === 'lost') join();                 /* 보려고 돌아왔다 — 쉬는 틈을 기다리지 않는다 */
      },
      close: function(){ fns = {state: [], out: [], msg: []}; stop('stopped'); }
    };
    state = 'joining';
    join();
    return ch;
  }

  root.wdTermWire = {pure: pure, device: allow.device, forget: allow.forget, pairState: allow.pairState, pairAsk: allow.pairAsk, pairSelf: allow.pairSelf,
                     connect: connect};
  if (typeof module !== 'undefined' && module.exports) module.exports = root.wdTermWire;
})(typeof window !== 'undefined' ? window : globalThis);
