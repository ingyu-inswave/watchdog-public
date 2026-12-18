/* 현황 성능 탭 그리기(이슈 #20163) — `perf_view.render_page` 가 인라인으로 싣는다. 쪽은 뼈대(`[data-perf]`)뿐이고 값은
   `data-src`(`/infra/perf/data`)의 JSON 으로 `data-tick`(5000ms)마다 받아 판 다섯(CPU · 메모리·swap · 프로세스 · 디스크 · 네트워크)을
   그린다. 그림 계약은 시안 3회차 `specs/2026-12-09-perf-tab-20163-mockups/`(`tools/perf.js` 의 판 함수들을 JSON 꼴에 맞춰 옮겼다).

   - 갱신: 보이는 동안만 받는다. 멈춤(`p`·단추)은 받기는 계속하고(프로세스 훑기가 15초 뒤 꺼지지 않게) 그리기만 멈춘다. 행을 펼쳤거나
     시트가 열린 동안은 표 줄만 갈지 않는다(그래프·머리값은 간다, r1 결정 20). 받기가 두 번 잇따라 실패하면 수집기 멈춤과 같은 줄을 그린다.
   - 키는 창 캡처로 keys.js 보다 먼저 받는다 — 그래프 ←/→, 행 ↑/↓·Enter·Space·Esc, 글자 p·v·c·m(단축키 켬일 때만). 받은 키는 막는다.
   - 값은 늘 `esc` 해 넣는다. 명령줄은 서버가 가린 뒤의 글이다(J12). 색은 `web/shell.css` 토큰만 — 이 파일은 class 만 단다.
   - 아이콘 이름은 늘 글자 그대로 `icon('pause')` 꼴로 부른다 — `icon_scan.RE_CALL` 이 변수 안 이름을 못 본다.
   순수 부분은 `window.wdPerf.pure` 로 내놓아 node 시험(tests/test_perf_js.py)이 부른다. DOM 은 tests/live/perf.mjs 가 잰다. */
(function () {
'use strict';
var N = 96;                       // 8분 고리 표본 수(boxstat.KEEP) — 그래프 가로 칸 수
var PHONE_Q = '(max-width:1179px) and (pointer:coarse)';   // 폰 판정 하나(docs/ux-profile.md 5절)

/* ── 순수 부분 ── */
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
/* 바이트 → 1024 단위 세 자리(`statusbar._size` 와 같은 규칙: 99.95 넘으면 소수 없음, B 는 소수 없음) */
function size(b) {
  if (b == null || isNaN(b)) return '—';
  b = +b; var U = 'BKMGT', i = 0;
  while (b >= 1024 && i < 4) { b /= 1024; i++; }
  return (U[i] === 'B' || b >= 99.95) ? Math.round(b) + U[i] : b.toFixed(1) + U[i];
}
function rate(b) { return b == null || isNaN(b) ? '—' : size(b) + '/s'; }
function core1(v) { return v == null ? '—' : (v / 100).toFixed(1); }
/* 이슈별 보기 줄의 이슈 번호 — 이슈 줄과 번호 아는 머지 게이트 줄만(`kind`·`iid` 는 서버가 단다). 없으면 null */
function issueId(r) { return r && (r.kind === 'issue' || r.kind === 'gate') && r.iid != null ? +r.iid : null; }
/* 기다림 줄 「가장 많이 쓰는 것」 — 이름별은 이름 둘, 이슈별은 이슈 둘(「그 밖」은 누가 쓰는 것이 아니라 뺀다). 글은 이미 esc 된 조각 */
function topUsers(P) {
  if (!P || P.state !== 'ready') return '';
  var rows = P.rows || [];
  if (P.view === 'issue') rows = rows.filter(function (r) { return r.kind !== 'other'; });
  else if (P.view !== 'name') return '';
  return sortRows(rows, 'cpu').slice(0, 2).map(function (r) { return '<b>' + esc(pname(r.name)) + '</b> ' + core1(r.cpu) + '코어'; }).join(' · ');
}
function issueHref(n) { return (window.WD_BASE || '') + '/issues/' + n; }
function nextView(v) { return v === 'name' ? 'one' : v === 'one' ? 'issue' : 'name'; }
function pname(n) { return /^\d+\.\d+\.\d+$/.test(n || '') ? 'claude ' + n : String(n == null ? '' : n); }
function pct1(v) { return v == null ? '—' : v.toFixed(v < 10 ? 1 : 0) + '%'; }
function r1(v) { return Math.round(v * 10) / 10; }
function hms(t) {
  if (t == null) return '—';
  var d = new Date(t * 1000);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map(function (x) { return String(x).padStart(2, '0'); }).join(':');
}
function vals(a) { return (a || []).filter(function (v) { return v != null; }); }
function icon(n, fill) { return '<span class="msr' + (fill ? ' msr--fill' : '') + '" aria-hidden="true">' + n + '</span>'; }
function mk(lv) { return lv ? '<i class="mk ' + lv + '" aria-hidden="true"></i>' : ''; }

/* 명령줄 — 실행 파일 이름(`comm`)만 굵게. 이름이 명령줄에 없거나 커널 이름(`[…`)이면 굵게 하지 않는다(K7). comm 은 15자에서 잘려
   나오므로 15자면 그 낱말 끝(공백·`/` 앞)까지 늘려 굵게 한다. claude 판 번호 이름은 「claude」 를 찾는다. */
function cmdHtml(c, comm) {
  c = c == null ? '' : String(c);
  comm = /^\d+\.\d+\.\d+$/.test(comm || '') ? 'claude' : (comm || '');
  if (!comm || comm.indexOf('[') >= 0 || c.indexOf(comm) < 0) return esc(c);
  /* 실행 파일 자리 — 앞이 처음·`/`·공백이고 뒤가 `/` 가 아닌(디렉터리 이름이 아닌) 첫 자리. 없으면 처음 나온 자리 */
  var k = -1, e = -1;
  for (var i = c.indexOf(comm); i >= 0; i = c.indexOf(comm, i + 1)) {
    if (i > 0 && c[i - 1] !== '/' && !/\s/.test(c[i - 1])) continue;
    var j = i + comm.length;
    if (comm.length >= 15) while (j < c.length && !/[\s/]/.test(c[j])) j++;
    if (c[j] === '/') continue;
    k = i; e = j; break;
  }
  if (k < 0) { k = c.indexOf(comm); e = k + comm.length; }
  return esc(c.slice(0, k)) + '<b>' + esc(c.slice(k, e)) + '</b>' + esc(c.slice(e));
}

/* 점 그래프 — 표본 하나가 세로 한 열, 오른쪽 끝이 지금, 바닥에서 4px 마다 점 하나(시안 `dots`, `statusbar.dots` 꼴). 높이 = rows × 4px */
function dots(hist, o) {
  var rows = o.rows, vmax = o.vmax || 100, tone = o.tone || function () { return o.cls || 'k'; };
  var w = 3 * N, h = rows * 4, paths = {}, n = (hist || []).length;
  for (var j = 0; j < n; j++) {
    var v = hist[j], i = n - 1 - j;
    if (v == null || v <= 0 || i >= N) continue;
    var k = Math.max(1, Math.min(rows, Math.ceil(v * rows / vmax))), c = tone(v);
    var d = 'M' + (w - 1.5 - 3 * i) + ' ' + (h - 2) + 'h0';
    for (var q = 1; q < k; q++) d += 'm0-4h0';
    (paths[c] = paths[c] || []).push(d);
  }
  var body = '';
  for (var c2 in paths) body += '<path class="' + c2 + '" d="' + paths[c2].join('') + '"/>';
  return '<svg class="pf-dots" viewBox="0 0 ' + w + ' ' + h + '" preserveAspectRatio="none" style="height:' + h + 'px" aria-hidden="true">'
    + '<line class="base" x1="0" x2="' + w + '" y1="' + (h - 0.25) + '" y2="' + (h - 0.25) + '"/>' + body + '</svg>';
}

/* 코어 격자의 열 — 하이브리드면 P 코어 번호를 8칸씩, 그다음 E 코어를 8칸씩. 아니면(또는 짜임을 못 읽었으면) 논리 CPU 를 8칸씩(K3) */
function chunk(ids, label) { var out = []; for (var i = 0; i < ids.length; i += 8) out.push([label, ids.slice(i, i + 8)]); return out; }
function nsort(a) { return a.slice().sort(function (x, y) { return x - y; }); }
function grid(topo, ncpu) {
  if (topo && topo.kind === 'hybrid' && topo.p && topo.p.length && topo.e && topo.e.length)
    return chunk(nsort(topo.p), 'P코어').concat(chunk(nsort(topo.e), 'E코어'));
  var ids = []; for (var i = 0; i < (ncpu || 0); i++) ids.push(i);
  return chunk(ids, 'CPU');
}
function topoText(topo, ncpu) {
  var head = '논리 CPU ' + (ncpu == null ? '—' : ncpu);
  if (topo && topo.kind === 'hybrid' && topo.p && topo.e)
    return head + ' · P코어 ' + (topo.p_cores || '?') + '개×' + (topo.threads || '?') + '스레드 + E코어 ' + topo.e.length + '개';
  if (topo && topo.cores) return head + ' · 코어 ' + topo.cores + '개×' + (topo.threads || '?') + '스레드';
  return head;
}
function coreWhat(topo, id) {
  if (topo && topo.kind === 'hybrid' && topo.p && topo.e) {
    var p = nsort(topo.p), e = nsort(topo.e), k = p.indexOf(id), t = topo.threads || 1;
    if (k >= 0) return 'P코어 ' + Math.floor(k / t) + (t > 1 ? '의 ' + (k % t + 1) + '번째 스레드' : '');
    if (e.indexOf(id) >= 0) return 'E코어 ' + e.indexOf(id);
  }
  return '논리 CPU ' + id;
}

/* 기다림 줄 첫 글 — 기다린 시간(PSI) 가운데 문턱을 넘은 가장 큰 것. PSI 를 못 읽는 커널이면 CPU 사용률로 떨어진다(Review Focus 3) */
function waitText(psi, cpu, lim) {
  if (!psi) {
    var c = cpu && cpu.now;
    return {warn: false, l1: c == null ? 'CPU 사용률 못 읽음' : 'CPU 사용률 ' + Math.round(c) + '%'};
  }
  var over = [['cpu', 'CPU 가 모자라다'], ['memory', '메모리가 모자라다'], ['io', '디스크가 밀린다']]
    .filter(function (x) { return psi[x[0]] != null && r1(psi[x[0]]) >= lim; })
    .sort(function (a, b) { return psi[b[0]] - psi[a[0]]; });
  return over.length ? {warn: true, l1: over[0][1]} : {warn: false, l1: '자원이 넉넉하다'};
}

/* 메모리 구성 막대 폭(%) — 사용 · 비울 수 있는 캐시 · 빈 곳. 셋의 합으로 나눠 늘 100 이다 */
function memParts(m) {
  var u = Math.max(0, m.used || 0), c = Math.max(0, m.cache || 0);
  var f = m.free != null ? Math.max(0, m.free) : Math.max(0, (m.total || 0) - u - c);
  var s = u + c + f;
  if (!s) return {u: 0, c: 0, f: 100};
  return {u: u * 100 / s, c: c * 100 / s, f: f * 100 / s};
}

/* swap 장치 한 줄 풀이 — zram 은 실제로 차지한 메모리와 압축 배수, 파일·파티션은 이름. 쓰는 차례는 우선순위로(`prev` 는 앞 장치) */
function swapLine(d, prev) {
  var order = !prev ? '먼저 쓴다' : prev.kind === 'zram' ? 'zram 이 차면 쓴다' : '앞 swap 이 차면 쓴다';
  if (d.kind === 'zram') {
    var z = d.zram;
    if (!z) return '압축 값 못 읽음 · ' + order;
    return '실제로 차지한 메모리 <b class="num">' + size(z.mem_used) + '</b>'
      + (z.mem_used > 0 && z.orig ? ' (' + (z.orig / z.mem_used).toFixed(1) + '배 압축)' : '') + ' · ' + order;
  }
  var h = vals(d.hist), zero = h.length > 0 && Math.max.apply(null, h) <= 0;
  return esc(d.name) + ' · ' + order + (zero ? (h.length >= N ? ' · 8분 내내 0B' : ' · 지금까지 0B') : '');
}

/* 표 줄 세우기 — 키 큰 순, 같으면 서버가 준 차례 그대로(안정 정렬) */
function sortRows(rows, key) {
  return rows.map(function (r, i) { return [r, i]; })
    .sort(function (a, b) { return ((b[0][key] || 0) - (a[0][key] || 0)) || (a[1] - b[1]); })
    .map(function (x) { return x[0]; });
}

window.wdPerf = {pure: {size: size, rate: rate, core1: core1, pname: pname, cmdHtml: cmdHtml, dots: dots, grid: grid, waitText: waitText,
                        memParts: memParts, swapLine: swapLine, sortRows: sortRows, topoText: topoText, issueId: issueId, topUsers: topUsers, nextView: nextView, issueHref: issueHref}};
if (typeof document === 'undefined') return;

/* ── 화면 ── */
var root = document.querySelector('[data-perf]');
if (!root) return;
var SRC = root.getAttribute('data-src'), TICK = +root.getAttribute('data-tick') || 5000;
var MQ = window.matchMedia ? window.matchMedia(PHONE_Q) : {matches: false};
function phone() { return MQ.matches; }
var D = null;              // 그리는 값(멈춤이면 멈춘 때의 값)
var latest = null;         // 마지막으로 받은 값
var paused = false, view = 'name', sortKey = 'cpu', openKey = null, more = false, sheetOpen = false;
var failN = 0, forceRows = false, built = false, seq = 0, timer = null;
var cursor = {};           // 그래프 키 → 고른 표본의 시각(초)
var FMT = {};              // 그래프 키 → (표본 번호) → 풍선 글

function nRows() { return more ? 40 : phone() ? 8 : 14; }
function lim(k) { return D && D.limits ? D.limits[k] : null; }
function failed() { return failN >= 2 || (D && D.state === 'fail'); }
/* `t` 고리의 표본 번호 i 에 맞는 값 — 고리마다 길이가 다를 수 있어 오른쪽(지금)에 맞춘다 */
function at(hist, i) { var n = D.t.length, j = (hist || []).length - (n - i); return j >= 0 ? hist[j] : null; }

function graph(key, hist, o, label, fmt) {
  FMT[key] = function (i) { return hms(D.t[i]) + ' · ' + fmt(at(hist, i), i); };
  return '<div class="pf-g" data-g="' + key + '" tabindex="0" role="img" aria-label="' + esc(label) + ' 지난 8분. 왼쪽 오른쪽 화살표로 시각을 고른다">'
    + (o.top ? '<span class="gtop">' + esc(o.top) + '</span>' : '')
    + dots(hist, o) + '<div class="cur-line"></div><div class="cur-tip"></div>'
    + (o.axis === false ? '' : '<div class="gax"><span>8분 전</span><span>4분 전</span><span>지금</span></div>') + '</div>';
}

/* 기다림 줄(K9) — 한 줄: 아이콘 · 첫 글 · 기다린 시간 셋 · 가장 많이 쓰는 것 둘 · 멈춤 */
function waitLine() {
  var p = D.psi, w = waitText(p, D.cpu, lim('psi'));
  var top = topUsers(D.procs);
  var l2 = p ? '지난 10초 일이 기다린 시간 CPU <b class="num">' + pct1(p.cpu) + '</b> · 메모리 <b class="num">' + pct1(p.memory)
      + '</b> · 디스크 <b class="num">' + pct1(p.io) + '</b> (' + lim('psi') + '% 넘으면 모자람)'
    : '일이 기다린 시간은 이 기계에서 못 읽는다';
  return '<div class="pf-wait' + (w.warn ? ' warn' : '') + '" id="wait" aria-live="polite">'
    + (w.warn ? icon('warning') : icon('check_circle'))
    + '<span class="l1">' + esc(w.l1) + '</span><span class="l2">' + l2 + (top ? ' · 가장 많이 쓰는 것 ' + top : '') + '</span>'
    + '<span class="acts"><button class="pf-ibtn" id="pf-pause" type="button" aria-pressed="' + paused + '" aria-label="멈춤" data-kbd="p"'
    + ' data-tip="멈춤 — 그래프와 표" title="멈춤 — 그래프와 표">' + icon('pause', paused) + '</button></span></div>';
}
function failLine() {
  var chk = checkHref();
  return '<div class="pf-wait warn" id="wait" role="alert">' + icon('warning')
    + '<span class="l1">수집기가 30초 넘게 답이 없다</span>'
    + '<span class="l2">아래 값과 그래프는 마지막으로 받은 ' + hms(D.at) + ' 의 것이다. 콘솔이 살아 있는지는 점검 탭에서 본다.</span>'
    + (chk ? '<span class="acts"><a class="pf-btn" data-keep-label="next" href="' + esc(chk) + '">' + icon('arrow_right_alt') + '점검 탭 열기</a></span>' : '') + '</div>';
}
function checkHref() {
  var a = document.querySelector('.itabs a.tab[href$="infra/check"]');
  return a ? a.getAttribute('href') : '';
}

function cpuPanel() {
  var C = D.cpu || {}, L = lim('cpu'), now = C.now, lv = now != null && Math.round(now) >= L ? 'wr' : '';
  var cores = C.cores || [], ncpu = C.ncpu || cores.length || null, hot = cores.filter(function (v) { return v != null && Math.round(v) >= L; }).length;
  var cols = grid(C.topo, ncpu).map(function (c) {
    return '<div class="mcol"><div class="mh">' + c[0] + '</div>' + c[1].map(function (id) {
      var v = cores[id], h = v != null && Math.round(v) >= L, r = v == null ? '—' : Math.round(v);
      return '<div class="mrow' + (h ? ' hot' : '') + '" title="CPU ' + id + ' · ' + r + '% · ' + esc(coreWhat(C.topo, id)) + '"><span class="mi num">' + id + '</span>'
        + '<i class="mb"><i style="width:' + (v == null ? 0 : Math.max(0, Math.min(100, v))).toFixed(0) + '%"></i></i><span class="mv num">' + r + '</span></div>';
    }).join('') + '</div>';
  });
  var ld = C.load, per = ld && ncpu ? ld[0] / ncpu : null, llv = per != null && per > lim('load') ? 'wr' : '';
  var T = C.temp, tl = lim('temp') || [0, 10];
  var tlv = T && T.now != null && T.high != null ? (T.now >= T.high + tl[1] ? 'dg' : T.now >= T.high + tl[0] ? 'wr' : '') : '';
  var tn = T && T.high != null ? vals(T.hist).filter(function (v) { return v >= T.high + tl[0]; }).length : 0;
  var tk = C.tasks;
  return '<div class="ph"><h2 id="h-cpu">CPU</h2><span class="big num' + (lv ? ' wr-t' : '') + '">' + mk(lv) + (now == null ? '—' : Math.round(now) + '%') + '</span>'
    + '<span class="meta num">8분 평균 ' + (C.avg == null ? '—' : C.avg + '%') + ' · 가장 높음 ' + (C.max == null ? '—' : C.max + '%') + ' · ' + L + '% 이상 주의</span>'
    + '<span class="meta end">' + esc(topoText(C.topo, ncpu)) + '</span></div>'
    + '<div class="cpu-in"><div class="cpu-g">' + graph('cpu', C.hist, {rows: phone() ? 20 : 32, top: '100%', tone: function (v) { return Math.round(v) >= L ? 'wr' : 'k'; }},
        'CPU 사용률', function (v) { return v == null ? '—' : Math.round(v) + '%'; }) + '</div>'
    + (cols.length ? '<div class="cores" style="grid-template-columns:repeat(' + cols.length + ',minmax(0,1fr))" aria-label="논리 CPU ' + ncpu + '개의 지금 사용률">' + cols.join('') + '</div>' : '')
    + '</div><div class="facts">'
    + '<span class="fk">부하 1분</span><span class="fv">' + (ld ? mk(llv) + '<b class="num' + (llv ? ' wr-t' : '') + '">' + ld[0].toFixed(1) + '</b> ' + (per != null ? '<span class="num mut">÷ ' + ncpu + ' = ' + per.toFixed(2) + '</span> ' : '') + '<span class="mut">'
        + lim('load') + ' 넘으면 주의 · 5분 <span class="num">' + ld[1].toFixed(1) + '</span> · 15분 <span class="num">' + ld[2].toFixed(1) + '</span></span>' : '<span class="mut">못 읽음</span>')
    + '<button class="pf-ibtn" type="button" title="부하는 지금 CPU 를 쓰거나 차례를 기다리거나 디스크를 기다리는 일의 수를 1분 동안 평균 낸 값이다. 논리 CPU 수로 나눠 1을 넘으면 할 일이 CPU 보다 많다." aria-label="부하 계산 기준">' + icon('info') + '</button></span>'
    + '<span class="fk">지금 일 수</span><span class="fv">' + (tk ? '실행·차례 대기 <b class="num">' + tk.running + '</b> · 디스크 대기 <b class="num">' + tk.blocked + '</b>' : '<span class="mut">못 읽음</span>') + '</span>'
    + '<span class="fk">온도</span><span class="fv">' + (T && T.now != null ? mk(tlv) + '<b class="num' + (tlv ? ' ' + tlv + '-t' : '') + '">' + Math.round(T.now) + '°</b>'
        + (T.high != null ? ' <span class="mut">' + Math.round(T.high + tl[0]) + '° 주의 · ' + Math.round(T.high + tl[1]) + '° 위험' + (tn ? ' · 8분 중 ' + Math.round(T.high + tl[0]) + '° 넘은 때 ' + tn + '번' : '') + '</span>' : '')
      : '<span class="mut">못 읽음</span>') + '</span>'
    + '<span class="fk">' + L + '% 이상</span><span class="fv">' + (hot ? '<span class="wr-t">' + mk('wr') + ' ' + hot + '개</span>' : '<span class="num">0개</span>')
    + ' <span class="mut">/ 논리 CPU ' + (ncpu == null ? '—' : ncpu) + '</span></span></div>';
}

function memPanel() {
  var m = D.mem, S = D.swap || {};
  if (!m) return '<div class="ph"><h2 id="h-mem">메모리</h2></div><p class="pf-empty">메모리 값을 못 읽었다</p>';
  var pc = m.total ? Math.round(m.used * 100 / m.total) : null, lv = pc != null && pc >= lim('mem') ? 'wr' : '', w = memParts(m);
  var devs = (S.devs || []).map(function (d, i, all) {
    var key = 'swap' + i, nm = d.kind === 'zram' ? 'zram' : 'swap ' + (d.kind === 'file' ? '파일' : '장치'), p2 = d.size ? Math.round(d.used * 100 / d.size) : 0;
    var u = d.size ? Math.max(0, Math.min(100, d.used * 100 / d.size)) : 0;
    return '<div class="swdev"><div class="sh"><b>' + nm + '</b> <span class="num">' + size(d.used) + '</span> <span class="mut num">/ ' + size(d.size) + ' · ' + p2 + '%</span></div>'
      + '<div class="stack sm" role="img" aria-label="' + nm + ' 사용 ' + size(d.used) + ', 빈 곳 ' + size(d.size - d.used) + '"><i class="u" style="width:' + u.toFixed(2) + '%"></i><i class="f" style="width:' + (100 - u).toFixed(2) + '%"></i></div>'
      + '<div class="sd mut">' + swapLine(d, i ? all[i - 1] : null) + '</div>'
      + graph(key, d.hist, {rows: 10, vmax: d.size || 1, cls: 'br', axis: false}, nm + ' 사용', function (v) { return size(v); }) + '</div>';
  }).join('');
  var swh = S.total
    ? '<span class="num b">' + size(S.used) + '</span><span class="mut num">/ ' + size(S.total) + '</span>'
      + '<span class="mut end">swap 읽기·쓰기 <b class="num">' + rate(S.in) + '</b> · <b class="num">' + rate(S.out) + '</b>'
      + '<button class="pf-ibtn" type="button" title="읽기는 swap 에서 메모리로 되읽은 양, 쓰기는 메모리에서 swap 으로 내보낸 양이다. 계속 크면 메모리가 모자라 느려진다." aria-label="swap 읽기·쓰기 뜻">' + icon('info') + '</button></span>'
    : '<span class="mut">swap 없음</span>';
  return '<div class="ph"><h2 id="h-mem">메모리</h2><span class="big num' + (lv ? ' wr-t' : '') + '">' + mk(lv) + size(m.used) + '</span>'
    + '<span class="meta num">/ ' + size(m.total) + ' · ' + (pc == null ? '—' : pc + '%') + ' · ' + lim('mem') + '% 이상 주의</span></div>'
    + '<div class="stack" role="img" aria-label="사용 ' + size(m.used) + ', 비울 수 있는 캐시 ' + size(m.cache) + ', 빈 곳 ' + size(m.free) + '">'
    + '<i class="u" style="width:' + w.u.toFixed(2) + '%"></i><i class="c" style="width:' + w.c.toFixed(2) + '%"></i><i class="f" style="width:' + w.f.toFixed(2) + '%"></i></div>'
    + '<div class="legend"><span><i class="u"></i>사용 <b class="num">' + size(m.used) + '</b></span><span><i class="c"></i>비울 수 있는 캐시 <b class="num">' + size(m.cache) + '</b></span>'
    + '<span><i class="f"></i>빈 곳 <b class="num">' + size(m.free) + '</b></span><span>남음 <b class="num">' + size(m.avail) + '</b></span></div>'
    + '<div class="mg">' + graph('mem', m.hist, {rows: phone() ? 10 : 14, vmax: m.total, cls: 'br', top: size(m.total)}, '메모리 사용', function (v) { return size(v); }) + '</div>'
    + '<div class="swh" id="swap"><h3>swap</h3>' + swh + '</div>'
    + (devs ? '<div class="swcols">' + devs + '</div>' : '');
}

function diskPanel() {
  var lv2 = lim('disk') || [85, 95], chk = checkHref();
  var body = (D.disks || []).map(function (d, i) {
    var pc = d.pct, lv = pc == null ? '' : pc >= lv2[1] ? 'dg' : pc > lv2[0] ? 'wr' : '';
    var top = Math.max(64 * 1024, Math.max.apply(null, [0].concat(vals(d.hist))) * 1.1);
    return '<div class="lr"><div class="l1"><b>' + esc(d.path) + '</b><span class="mut s12">' + esc([d.dev, (d.kind ? d.kind + ' ' : '') + size(d.size)].filter(Boolean).join(' · '))
        + (d.temp != null ? ' · ' + Math.round(d.temp) + '°' : '') + '</span>'
      + '<span class="end"><i class="gm' + (lv ? ' ' + lv : '') + '"><i style="width:' + Math.max(0, Math.min(100, pc || 0)) + '%"></i></i>' + mk(lv)
      + '<b class="num' + (lv ? ' ' + lv + '-t' : '') + '">' + (pc == null ? '—' : pc + '%') + '</b> <span class="num mut s12">' + size(d.avail) + ' 남음</span></span></div>'
      + '<div class="l2"><span class="num s12">읽기 ' + rate(d.r) + ' · 쓰기 ' + rate(d.w) + ' · 바쁨 ' + (d.busy == null ? '—' : Math.round(d.busy) + '%') + '</span>'
      + '<span class="sp">' + graph('disk' + i, d.hist, {rows: 6, vmax: top, axis: false}, d.path + ' 읽고 쓴 양', function (v) { return '읽고 쓴 양 ' + rate(v); }) + '</span></div></div>';
  }).join('');
  return '<div class="ph"><h2 id="h-disk">디스크</h2><span class="meta">' + (D.disks || []).length + '개 · ' + lv2[0] + '% 넘으면 주의</span>'
    + (chk ? '<a class="meta end" href="' + esc(chk) + '#infra-disk">어디가 찼나 — 점검 탭</a>' : '') + '</div>'
    + (body || '<p class="pf-empty">디스크 값을 못 읽었다</p>');
}

function netPanel() {
  var nics = (D.net || []).map(function (x) {
    var sum = vals(x.rx_hist).concat(vals(x.tx_hist)).reduce(function (a, b) { return a + b; }, 0);
    return {x: x, sum: sum};
  }).sort(function (a, b) { return b.sum - a.sum; });
  var body = nics.map(function (o, i) {
    var x = o.x, rx = x.rx_hist || [], tx = x.tx_hist || [], n = Math.max(rx.length, tx.length), both = [];
    for (var k = 0; k < n; k++) {
      var a = rx[rx.length - n + k], b = tx[tx.length - n + k];
      both.push(a == null && b == null ? null : (a || 0) + (b || 0));
    }
    var top = Math.max(64 * 1024, Math.max.apply(null, [0].concat(vals(both))) * 1.1);
    var g = graph('net' + i, both, {rows: 6, vmax: top, cls: 't', axis: false}, x.dev + ' 받고 보낸 양', function (v, j) { return '받음 ' + rate(at(rx, j)) + ' · 보냄 ' + rate(at(tx, j)); });
    return '<div class="lr"><div class="l1"><b>' + esc(x.dev) + '</b><span class="end num s12">받음 <b>' + rate(x.rx) + '</b> · 보냄 <b>' + rate(x.tx) + '</b></span></div>'
      + '<div class="l2"><span class="sp wide">' + g + '</span></div></div>';
  }).join('');
  return '<div class="ph"><h2 id="h-net">네트워크</h2><span class="meta">실물 장치 ' + nics.length + '개</span></div>'
    + (body || '<p class="pf-empty">네트워크 장치가 없다</p>');
}

function findRow(key) {
  var rows = (D && D.procs && D.procs.rows) || [];
  for (var i = 0; i < rows.length; i++) if (rows[i].key === key) return rows[i];
  return null;
}
function detail(r) {
  var ps = r.pid != null ? [{pid: r.pid, cpu: r.cpu, rss: r.rss, cmd: r.cmd}] : r.members;
  if (!ps) return '<div class="cmdl"><div class="ci"><span class="num mut">…</span><code>' + esc(r.cmd || pname(r.name)) + '</code><span class="num">' + core1(r.cpu) + '코어</span><span class="num">' + size(r.rss) + '</span></div>'
    + '<div class="mut s12">' + icon('progress_activity') + ' 묶음 안 프로세스를 읽는 중</div></div>';
  return '<div class="cmdl">' + ps.map(function (p) {
    return '<div class="ci"><span class="num mut">' + p.pid + '</span><code>' + esc(p.cmd || pname(r.name)) + '</code><span class="num">' + core1(p.cpu) + '코어</span><span class="num">' + size(p.rss) + '</span></div>';
  }).join('') + (r.members_more ? '<div class="mut s12">외 ' + r.members_more + '개 — 「프로세스별」에서 모두 본다</div>' : '') + '</div>';
}

function procPanel() {
  var P = D.procs || {}, head = '<div class="ph"><h2 id="h-procs">프로세스</h2>';
  if (P.state !== 'ready')
    return head + '</div><p class="pf-empty">' + icon('progress_activity') + ' 재는 중 — 1초 사이를 두고 두 번 훑어야 순위가 나온다</p>';
  var one = view === 'one', rows = sortRows(P.rows || [], sortKey === 'rss' ? 'rss' : 'cpu'), ncpu = (D.cpu && D.cpu.ncpu) || '—';
  var maxc = Math.max.apply(null, [1].concat(rows.map(function (r) { return r.cpu || 0; })));
  var th = function (k, label, wd) {
    var on = sortKey === k;
    return '<th class="n" style="width:' + wd + '"' + (on ? ' aria-sort="descending"' : '') + '><button type="button" data-sort="' + k + '" title="' + (k === 'cpu' ? 'CPU 순 (c)' : '메모리 순 (m)') + '">'
      + label + (on ? ' ' + icon('arrow_downward') : '') + '</button></th>';
  };
  var cols = one ? 5 : 4;
  var thead = '<thead><tr>' + (one ? '<th class="n" style="width:80px">PID</th>' : '') + '<th style="width:' + (one ? '136px' : '176px') + '">이름</th>'
    + '<th>명령줄' + (one ? '' : ' <span class="mut">— 가장 많이 쓰는 하나</span>') + '</th>'
    + th('cpu', 'CPU 코어 · 합 ' + core1(P.sum_cpu), '152px') + th('rss', '메모리', '88px') + '</tr></thead>';
  var body = rows.map(function (r) {
    var iid = issueId(r), label = esc(pname(r.name));
    var open = openKey === r.key, name = (iid != null ? '<a class="iss" href="' + esc(issueHref(iid)) + '" title="' + label + ' — 이슈 열기">' + label + '</a>' : label) + (!one && r.n > 1 ? '<span class="cnt">×' + r.n + '</span>' : '');
    return '<tr class="prow" tabindex="0" data-key="' + esc(r.key) + '" aria-expanded="' + open + '" title="' + esc(r.cmd) + '">'
      + (one ? '<td class="n c-pid">' + r.pid + '</td>' : '')
      + '<td class="c-name">' + name + '</td><td class="c-cmd"><code>' + cmdHtml(r.cmd, r.comm) + '</code></td>'
      + '<td class="n c-cpu"><i class="bar"><i style="width:' + ((r.cpu || 0) * 100 / maxc).toFixed(0) + '%"></i></i>' + core1(r.cpu) + '</td>'
      + '<td class="n c-mem">' + size(r.rss) + '</td></tr>'
      + (open ? '<tr class="det"><td colspan="' + cols + '">' + detail(r) + '</td></tr>' : '');
  }).join('');
  if (!one && P.rest != null)
    body += '<tr class="rest"><td colspan="' + (cols - 2) + '"><span class="who">목록에 안 잡힌 몫 — 두 번 훑는 사이 생겼다 끝난 프로세스와 커널</span></td><td class="n c-cpu">' + core1(P.rest) + '</td><td class="n c-mem"></td></tr>';
  var left = Math.min(40, rows.length + (P.more || 0)) - rows.length;
  return head + '<span class="meta num">' + P.count + '개 · ' + hms(P.at) + ' 값</span></div>'
    + '<div class="ptool"><div class="seg" role="group" aria-label="보는 법 (v)">'
    + '<button type="button" data-view="name" aria-pressed="' + (view === 'name') + '">이름별</button><button type="button" data-view="one" aria-pressed="' + one + '">프로세스별</button>'
    + '<button type="button" data-view="issue" aria-pressed="' + (view === 'issue') + '">이슈별</button>'
    + '</div><span class="meta">CPU 코어 1.0 = 논리 CPU 하나를 다 씀 (전체 ' + ncpu + ') · 행을 누르면 명령줄 전체</span></div>'
    + '<table class="pt' + (one ? ' one' : '') + '">' + thead + '<tbody>' + body + '</tbody></table>'
    + (left > 0 && !more ? '<button class="pf-btn" type="button" id="pf-more">' + icon('expand_more') + '더 보기 ' + left + '개</button>' : '');
}

function foot() {
  var t = vals(D.t), born = D.state === 'start' && t.length ? '콘솔이 ' + hms(t[0]) + ' 에 다시 떴다 — 그래프는 그때부터 쌓인다. ' : '';
  return born + '지난 8분은 콘솔 메모리에만 있다 — 콘솔을 다시 띄우면 처음부터 쌓인다.';
}

function build() {
  root.innerHTML = '<div class="pf-top"></div><div class="pf-body">'
    + '<div class="pf-r1"><section class="pn" id="cpu" aria-labelledby="h-cpu"></section><section class="pn" id="mem" aria-labelledby="h-mem"></section></div>'
    + '<div class="pf-r2"><section class="pn" id="procs" aria-labelledby="h-procs"></section>'
    + '<div class="pf-side"><section class="pn" id="disk" aria-labelledby="h-disk"></section><section class="pn" id="net" aria-labelledby="h-net"></section></div></div></div>'
    + '<p class="pf-foot"></p>';
  built = true;
}
function part(sel, html) { var el = root.querySelector(sel); if (el) el.innerHTML = html; }

/* 다시 그리기 — `rowsToo` 가 거짓이면(행 펼침·시트) 표 줄은 둔다. 초점은 data-key·data-g·data-view·data-sort·id 로 되돌린다(시안 `render`) */
function draw(rowsToo) {
  if (!D) {
    if (failN >= 2) root.innerHTML = '<p class="pf-boot">' + icon('warning') + ' 값을 받지 못했다 — 5초마다 다시 묻는다</p>';
    return;
  }
  var ae = document.activeElement, keep = ae && ae.dataset && root.contains(ae) ? (ae.dataset.key || ae.dataset.g || ae.dataset.view || ae.dataset.sort || ae.id) : null;
  if (!built) build();
  part('.pf-top', failed() ? failLine() : waitLine());
  root.classList.toggle('pf-stale', !!failed());
  part('#cpu', cpuPanel());
  part('#mem', memPanel());
  if (rowsToo) part('#procs', procPanel());
  part('#disk', diskPanel());
  part('#net', netPanel());
  part('.pf-foot', esc(foot()));
  tabs();
  for (var g in cursor) setCursor(g);
  if (keep) {
    var q = '[data-key="' + CSS.escape(keep) + '"],[data-g="' + CSS.escape(keep) + '"],[data-view="' + CSS.escape(keep) + '"],[data-sort="' + CSS.escape(keep) + '"],#' + CSS.escape(keep);
    var el = root.querySelector(q);
    if (el) el.focus({preventScroll: true});
  }
}
/* 탭 줄 — 오른쪽 글(갱신·멈춤과 값 시각)과 두 탭의 표지(기다림 주의·실패한 점검 수)를 받은 값으로 맞춘다 */
function tabs() {
  var sub = document.querySelector('.itabs .tsub');
  if (sub) sub.textContent = (paused ? '멈춤' : failed() ? '받기 실패' : '5초마다') + (D && D.at ? ' · ' + hms(D.at) + ' 값' : '');
  var perf = document.querySelector('.itabs a.tab[aria-current]'), chk = document.querySelector('.itabs a.tab[href$="infra/check"]');
  if (perf) {
    var m = perf.querySelector('.mk');
    if (D.wait && !m) perf.insertAdjacentHTML('beforeend', ' <i class="mk wr" aria-hidden="true"></i>');
    if (!D.wait && m) m.remove();
  }
  if (chk && D.checks_bad != null) {
    var c = chk.querySelector('.tc'), mm = chk.querySelector('.mk');
    if (D.checks_bad > 0) {
      if (!c) { chk.insertAdjacentHTML('beforeend', ' <i class="mk dg" aria-hidden="true"></i><span class="tc"></span>'); c = chk.querySelector('.tc'); }
      c.textContent = D.checks_bad;
    } else { if (c) c.remove(); if (mm) mm.remove(); }
  }
}

/* ── 그래프 커서 ── */
function setCursor(g) {
  var w = root.querySelector('.pf-g[data-g="' + g + '"]'), t = cursor[g], i = D ? D.t.indexOf(t) : -1;
  if (!w || i < 0 || !FMT[g]) { delete cursor[g]; if (w) w.classList.remove('on'); return; }
  var svg = w.querySelector('svg'), r = svg.getBoundingClientRect(), wr = w.getBoundingClientRect();
  var off = D.t.length - 1 - i, x = (r.left - wr.left) + r.width * ((3 * N - 1.5 - 3 * off) / (3 * N));
  var line = w.querySelector('.cur-line'), tip = w.querySelector('.cur-tip');
  line.style.left = x + 'px'; line.style.top = (r.top - wr.top) + 'px'; line.style.height = r.height + 'px';
  tip.style.left = Math.max(48, Math.min(wr.width - 48, x)) + 'px'; tip.textContent = FMT[g](i);
  w.classList.add('on');
}
function clearCursor(g) { delete cursor[g]; var w = root.querySelector('.pf-g[data-g="' + g + '"]'); if (w) w.classList.remove('on'); }
function moveCursor(w, step) {
  var g = w.dataset.g, n = D.t.length, i = cursor[g] == null ? n - 1 : D.t.indexOf(cursor[g]);
  if (i < 0) i = n - 1;
  i = Math.max(0, Math.min(n - 1, i + step));
  if (D.t[i] == null) return;
  cursor[g] = D.t[i]; setCursor(g);
}
root.addEventListener('mousemove', function (e) {
  if (!D) return;
  var w = e.target.closest && e.target.closest('.pf-g');
  root.querySelectorAll('.pf-g.on').forEach(function (x) { if (x !== w && document.activeElement !== x) clearCursor(x.dataset.g); });
  if (!w) return;
  var r = w.querySelector('svg').getBoundingClientRect(), n = D.t.length;
  var off = Math.round((r.right - 1.5 * r.width / (3 * N) - e.clientX) / (3 * r.width / (3 * N)));
  var i = Math.max(0, Math.min(n - 1, n - 1 - off));
  if (D.t[i] == null) return;
  cursor[w.dataset.g] = D.t[i]; setCursor(w.dataset.g);
});
root.addEventListener('mouseleave', function () { root.querySelectorAll('.pf-g.on').forEach(function (x) { if (document.activeElement !== x) clearCursor(x.dataset.g); }); });
root.addEventListener('focusout', function (e) { if (e.target.classList && e.target.classList.contains('pf-g')) clearCursor(e.target.dataset.g); });

/* ── 행 펼침·시트 ── */
function sheetHtml(r) {
  return '<div class="pf pf-sh"><h3>' + esc(pname(r.name)) + (r.n > 1 ? ' <span class="mut s12">×' + r.n + '</span>' : '') + '</h3>'
    + '<p class="mut s12">CPU <b class="num">' + core1(r.cpu) + '코어</b> · 메모리 <b class="num">' + size(r.rss) + '</b></p>'
    + detail(r) + '<div class="go"><button class="pf-btn" type="button" data-close>닫기</button></div></div>';
}
function toggleRow(key) {
  var r = findRow(key);
  if (!r) return;
  if (phone() && window.esqSheet) {
    openKey = key; sheetOpen = true;
    window.esqSheet.open(sheetHtml(r), {label: '프로세스 자세히', onClose: function () { sheetOpen = false; openKey = null; draw(true); }});
  } else {
    openKey = openKey === key ? null : key;
    draw(true);
  }
  if (openKey && view !== 'one') { forceRows = true; pull(); }   // 묶음 안 다섯을 바로 받아 채운다
}
function closeRow() {
  if (sheetOpen && window.esqSheet) { window.esqSheet.close(); return true; }
  if (!openKey) return false;
  var k = openKey; openKey = null; draw(true);
  var tr = root.querySelector('tr.prow[data-key="' + CSS.escape(k) + '"]'); if (tr) tr.focus({preventScroll: true});
  return true;
}
function setView(v) { if (v === view) return; view = v; openKey = null; more = false; draw(true); forceRows = true; pull(); }
function setSort(k) { sortKey = k; draw(true); forceRows = true; pull(); }
function togglePause() {
  paused = !paused;
  if (!paused && latest) D = latest;
  draw(true);
}

root.addEventListener('click', function (e) {
  var t = e.target.closest && e.target.closest('[data-view],[data-sort],#pf-pause,#pf-more,tr.prow');
  if (!t || !root.contains(t)) return;
  if (e.target.closest('a.iss')) return;       // 이슈 링크는 줄을 펼치지 않고 그대로 간다
  if (t.dataset.view) setView(t.dataset.view);
  else if (t.dataset.sort) setSort(t.dataset.sort);
  else if (t.id === 'pf-pause') togglePause();
  else if (t.id === 'pf-more') { more = true; forceRows = true; pull(); }
  else toggleRow(t.dataset.key);
});

/* ── 키 — 창 캡처로 keys.js(문서 거품)보다 먼저. 글 칸·조합 키·위에 뜬 창(화면 보내기·검색·도움말)에서는 흘린다 ── */
function layered(e) {
  if (document.querySelector('dialog[open]')) return true;
  if (window.wdScreenSend && window.wdScreenSend.isOpen && window.wdScreenSend.isOpen()) return true;
  var t = e.target;
  return !!(t && t.closest && t.closest('[role=dialog],[aria-modal=true],.sheet'));
}
function editing(e) {
  var K0 = window._kb0;
  if (K0 && K0.isEdit) return K0.isEdit(e.target);
  return !!(e.target && e.target.matches && e.target.matches('input,textarea,select,[contenteditable],[contenteditable] *'));
}
function letter(e) {
  var K0 = window._kb0;
  if (K0 && K0.ch) return K0.ch(e);
  return e.key && e.key.length === 1 ? e.key.toLowerCase() : '';
}
window.addEventListener('keydown', function (e) {
  if (e.defaultPrevented || e.isComposing || !D) return;
  if (e.key === 'Escape' && sheetOpen) { e.preventDefault(); e.stopImmediatePropagation(); closeRow(); return; }
  if (layered(e) || editing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
  var a = document.activeElement, done = false;
  if (a && a.classList && a.classList.contains('pf-g') && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
    moveCursor(a, e.key === 'ArrowLeft' ? -1 : 1); done = true;
  } else if (a && a.matches && a.matches('.pf tr.prow')) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      var rows = Array.prototype.slice.call(root.querySelectorAll('tr.prow')), k = rows.indexOf(a), nx = rows[k + (e.key === 'ArrowDown' ? 1 : -1)];
      if (nx) nx.focus(); done = true;
    } else if (e.key === 'Enter' || e.key === ' ') { toggleRow(a.dataset.key); done = true; }
  }
  if (!done && e.key === 'Escape' && !e.shiftKey) done = closeRow();
  /* g 를 누른 뒤(body.hk-g)의 글자는 전역 화면 이동 몫이다 — `g m` 머지 큐·`g v` 코드를 여기서 가로채지 않는다(#749 결정 749.7) */
  if (!done && !e.shiftKey && document.documentElement.classList.contains('hkon') && !e.repeat
      && !document.body.classList.contains('hk-g')) {
    var c = letter(e);
    if (c === 'p') { togglePause(); done = true; }
    else if (c === 'v') { setView(nextView(view)); done = true; }
    else if (c === 'c') { setSort('cpu'); done = true; }
    else if (c === 'm') { setSort('rss'); done = true; }
  }
  if (done) { e.preventDefault(); e.stopImmediatePropagation(); }
}, true);

/* ── 받기 ── */
function url() {
  return SRC + (SRC.indexOf('?') < 0 ? '?' : '&') + 'view=' + view + '&sort=' + sortKey + '&n=' + nRows() + (openKey ? '&open=' + encodeURIComponent(openKey) : '');
}
function got(j) {
  latest = j;
  var force = forceRows, first = !built, rowsToo = force || first || (!openKey && !sheetOpen);
  forceRows = false;
  if (!paused || !D) D = j;
  else if (force) D = Object.assign({}, D, {procs: j.procs});   // 멈춤 중 사람이 고른 보기·순서·펼침은 표에만 바로 들인다
  if (!paused || force || first) draw(rowsToo);
  if (sheetOpen && openKey && window.esqSheet) { var r = findRow(openKey); if (r) window.esqSheet.swap(sheetHtml(r)); }
  if (first && location.hash) { var h = document.getElementById(location.hash.slice(1)); if (h) h.scrollIntoView(); }
}
function schedule() { clearTimeout(timer); if (!document.hidden) timer = setTimeout(pull, TICK); }
function pull() {
  clearTimeout(timer);
  if (document.hidden) return;
  var my = ++seq;
  fetch(url(), {credentials: 'same-origin', cache: 'no-store', headers: {Accept: 'application/json'}})
    .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
    .then(function (j) { if (my !== seq) return; failN = 0; got(j); })
    .catch(function () { if (my !== seq) return; failN++; if (failN >= 2) draw(!openKey && !sheetOpen); })
    .then(function () { if (my === seq) schedule(); });
}
document.addEventListener('visibilitychange', function () { if (document.hidden) clearTimeout(timer); else pull(); });
if (MQ.addEventListener) MQ.addEventListener('change', function () { if (D) draw(!openKey && !sheetOpen); });
pull();
})();
