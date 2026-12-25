"""web/secretary.js(이슈 #20111 판 3) — `/secretary` 로 가는 누름 하나의 규칙(결정 10·13·59), 상태 받기와 칠하기(결정 7·8, 60초),
돌아갈 곳(`wd.sec.from`), 대화 고르기와 맡기는 칸(결정 19~23).

순수 판정은 `wdSec.pure` 로, 누름·칠하기·묻기는 node 위의 작은 가짜 문서와 손으로 돌리는 시계로 잰다. 시트의 뒤로 가기·키·판 자리와
맡기는 칸의 한 번 보내기는 진짜 브라우저(Playwright)로 `ui.page` 쪽을 열어 잰다 — 없으면 그 시험만 건너뛴다."""
import base64
import json
import os
import re
import shutil
import subprocess

import pytest

import secretary_board
import ui
from helpers import inline_assets
from test_shell_2308 import PW, needs_browser

NOW = 1_800_000_000_000


def _node(js):
    """node 로 JS 한 토막을 돌려 마지막 `console.log` 의 JSON 을 돌려준다(표준 입력 — 인자 길이 한도를 피한다)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secretary.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 가짜 문서 — 칠할 단추는 `btn(이름)`(점·수·펼침 자리와 이름), 표시줄 칸은 자리 없는 `[data-sec]`. 시계는 `run(초)`, 답은 `say`
# (객체는 JSON 200, null 은 끊김), 간 주소는 `went`, 뒤로 가기는 `backs`, 시트는 `sheets`.
_DOM = r"""
var T = %d, Q = [], tid = 0, calls = [], went = [], backs = 0, sheets = [], L = {}, WL = {}, store = {}, S = {phone: false, vis: 'visible'};
Date.now = function(){ return T; };
setTimeout = function(f, ms){ Q.push({id: ++tid, at: T + (ms || 0), f: f}); return tid; };
clearTimeout = function(id){ Q = Q.filter(function(q){ return q.id !== id; }); };
var flush = function(){ return new Promise(function(r){ setImmediate(r); }); };
async function run(sec){
  var end = T + sec * 1000; await flush();
  for (;;) {
    var n = Q.filter(function(q){ return q.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
    if (!n) break;
    Q.splice(Q.indexOf(n), 1); T = Math.max(T, n.at); n.f(); await flush();
  }
  T = end; await flush();
}
function El(cls, attrs, text){
  var e = {className: cls || '', attrs: attrs || {}, children: [], hidden: false, textContent: text || '', childNodes: []};
  if (text) e.childNodes = [{nodeType: 3, nodeValue: ' ' + text + ' '}];
  e.classList = {contains: function(c){ return (' ' + e.className + ' ').indexOf(' ' + c + ' ') >= 0; },
                 add: function(c){ if (!e.classList.contains(c)) e.className = (e.className + ' ' + c).trim(); },
                 remove: function(c){ e.className = (' ' + e.className + ' ').replace(' ' + c + ' ', ' ').trim(); }};
  e.getAttribute = function(k){ return k in e.attrs ? e.attrs[k] : null; };
  e.setAttribute = function(k, v){ e.attrs[k] = String(v); };
  e.hasAttribute = function(k){ return k in e.attrs; };
  e.querySelector = function(q){
    var c = q.charAt(0) === '.' ? q.slice(1) : null;
    for (var i = 0; i < e.children.length; i++) if (c && e.children[i].classList.contains(c)) return e.children[i];
    return null;
  };
  return e;
}
function btn(name){
  var b = El('secbtn', {'data-sec': '', 'aria-label': name, title: name + ' 창 — 단축키 g 다음 9'});
  b.children = [El('bn', {}, name), El('sx'), El('dot'), El('cnt'), El('msr')];
  b.children.forEach(function(c){ if (c.className !== 'bn' && c.className !== 'msr') c.hidden = true; });
  return b;
}
function looks(b){
  return {dot: !b.querySelector('.dot').hidden, cnt: b.querySelector('.cnt').hidden ? '' : b.querySelector('.cnt').textContent,
          sx: !b.querySelector('.sx').hidden, label: b.getAttribute('aria-label'), title: b.getAttribute('title'), on: b.classList.contains('on'),
          pressed: b.getAttribute('aria-pressed'), fill: b.querySelector('.msr').classList.contains('msr--fill')};
}
var B = btn('조수'), BAR = El('sb-c', {'data-sec': '', 'aria-label': '표시줄 칸'}), drawerOn = null, body = El('');
var SEL = {'[data-sec=""] .bn, [data-sec=""] .tslbl': function(){ return B.children[0]; }, 'aside.drawer a.ditem.on': function(){ return drawerOn; }};
var document = {body: body, referrer: '', addEventListener: function(k, f){ (L[k] = L[k] || []).push(f); },
  querySelector: function(q){ return SEL[q] ? SEL[q]() : null; },
  querySelectorAll: function(q){ return q === '[data-sec=""]' ? [B, BAR] : []; },
  getElementById: function(){ return null; }, createElement: function(){ return El(''); }};
Object.defineProperty(document, 'visibilityState', {get: function(){ return S.vis; }});
var location = {origin: 'https://wd.test', pathname: '/issues', search: '', hash: ''};
Object.defineProperty(location, 'href', {get: function(){ return location.origin + location.pathname + location.search + location.hash; },
  set: function(v){ went.push(String(v)); }});
var sessionStorage = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = String(v); }};
var history = {state: null, length: 3, back: function(){ backs++; }};
var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, removeEventListener: function(){},
  matchMedia: function(){ return {get matches(){ return S.phone; }}; }, history: history,
  esqSheet: {open: function(html, o){ sheets.push({html: html, label: o.label}); return true; }, close: function(){}}};
function fire(k, e){ (WL[k] || []).forEach(function(f){ f(e || {}); }); }
/* 답 — 객체는 JSON 200, null 은 끊김 */
var say = null;
window.fetch = function(u){
  calls.push([u, T]);
  var v = say;
  if (v === null) return Promise.reject(new TypeError('Failed to fetch'));
  return Promise.resolve({ok: true, status: 200, text: function(){ return Promise.resolve(JSON.stringify(v)); }});
};
function at(path){ location.pathname = path; }
/* 조수 판 꼴(secretary_board.board) */
function board(o){
  return Object.assign({at: 1800000000, name: '조수', sec: {id: 7, word: '쉬는 중', since: null, tail: '', url: '/secretary/7'},
                        temps: [], see: 0, full: false, busy: false}, o || {});
}
var TEMP = {id: 9, ask: '로그 훑기', word: '작업 중', since: 1799999700, given: '14:47', url: '/secretary/9'};
""" % NOW

_JS = ui.SECRETARY_JS


def _pure(expr):
    return _node(_DOM + _JS + "\nvar P = window.wdSec.pure;\nconsole.log(JSON.stringify(" + expr + "));")


def _flow(body, setup=""):
    """`setup` 뒤에 스크립트를 싣고 `body`(async, `out` 을 채운다)를 돌린다."""
    return _node(_DOM + setup + "\n" + _JS + "\n(async function(){ var M = window.wdSec, out = {};\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e); process.exit(1); });")


# ── 순수 판정 ────────────────────────────────────────────────────────────────

def test_decide_four_ways():
    """결정 10 — 창이 없는 자리(창 모드 문서, `wdSecWin` 없음 — 넷째 인자)의 규칙. 조수 화면이면 돌아가고, 아니면 임시 조수가 있으면 고르기, 열린 조수면 그 대화, 없으면 시작 화면. 상태를 모르면
    `/secretary`(서버가 같은 답)."""
    r = _pure("""[P.decide(board(), '/secretary/7', false, true), P.decide(board(), '/secretary', false, true),
      P.decide(board(), '/secretary/start', false, true),
      P.decide(board({temps: [TEMP]}), '/issues', false, true), P.decide(board({temps: [TEMP], sec: null}), '/issues', false, true),
      P.decide(board(), '/issues/3', false, true), P.decide(board({sec: null}), '/', false, true), P.decide(null, '/issues', false, true),
      P.decide(board(), '/secretaryx', false, true)]""")
    assert r == [{"back": True}] * 3 + [{"pick": True}] * 2 + [{"go": "/secretary/7"}, {"go": "/secretary/start"},
                                                           {"go": "/secretary"}, {"go": "/secretary/7"}]



def test_decide_opens_the_window():
    """판단 20 — 창이 있는 자리에서 누름은 하나다: 조수 대화 쪽이 앞이면 돌아가고(지금 규칙 그대로), 아니면 창(`{win}`). 임시 조수가 있어도,
    상태를 몰라도 창이다 — 고르기·가기는 창 안(칩·임시 조수 줄)의 몫이다."""
    r = _pure("""[P.decide(board(), '/issues', false), P.decide(board(), '/secretary/7', false), P.decide(board(), '/issues/9/talk', true),
      P.decide(board({temps: [TEMP]}), '/issues', false), P.decide(null, '/issues', false), P.decide(board({sec: null}), '/', false)]""")
    assert r == [{"win": True}, {"back": True}, {"back": True}, {"win": True}, {"win": True}, {"win": True}]


def test_tip_last_line_is_the_chosen_secretary_or_the_latest_seen_one():
    """판단 54 — 툴팁 둘째 줄은 상태 답의 `last`: 판이 고른 조수(`sec`)의 것, 없으면 볼 것이 가장 늦게 생긴 조수의 것. 없으면 빈 글."""
    r = _pure("""[P.tipLast(board({sec: {id: 7, last: '고른 답'}, secs: [{id: 8, see: 1, see_at: 9, last: '다른 답'}]})),
      P.tipLast(board({sec: {id: 7, last: ''}, secs: [{id: 7, see: 0, see_at: null, last: ''}, {id: 8, see: 1, see_at: 5, last: '옛 답'},
                                                     {id: 9, see: 2, see_at: 9, last: '늦은 답'}]})),
      P.tipLast(board({sec: null, secs: []})), P.tipLast(null)]""")
    assert r == ["고른 답", "늦은 답", "", ""]

def test_app_path_strips_the_prefix_and_refuses_other_places():
    r = _pure("""[P.appPath('/secretary', '', 'https://wd.test/issues'), P.appPath('/secretary?x=1#y', '', 'https://wd.test/a'),
      P.appPath('https://other.test/secretary', '', 'https://wd.test/a'), P.appPath('/wd/secretary', '/wd', 'https://wd.test/wd/issues'),
      P.appPath('/secretary', '/wd', 'https://wd.test/wd/issues'), P.appPath('/wd', '/wd', 'https://wd.test/wd/')]""")
    assert r == ["/secretary", "/secretary", "", "/secretary", "", "/"]


def test_label_three_shapes_and_the_way_back():
    """결정 7·8 — 볼 것이 작업 중을 이기고, 임시 조수가 있으면 「대화 고르기」가 붙는다. 조수 화면이면 「돌아가기 · <갈 곳>」."""
    r = _pure("""[P.label(board({busy: true}), '조수', ''), P.label(board({busy: true, see: 2}), '조수', ''),
      P.label(board({temps: [TEMP]}), '조수', ''), P.label(board(), '조수', ''), P.label(null, '조수', ''),
      P.label(board({see: 1}), '조수', '이슈')]""")
    assert r == ["조수 — 작업 중", "조수 — 볼 것 2", "조수 · 대화 고르기", "조수", "조수", "돌아가기 · 이슈"]


def test_from_name_duration_and_gist():
    r = _pure("""[P.fromName('/issues/42', '이슈'), P.fromName('/issues/42/talk', ''), P.fromName('/decisions', '결정'),
      P.fromName('/x', ''), P.dur(59), P.dur(24 * 60 + 5), P.dur(125 * 60), P.dur(26 * 3600),
      P.gist('  \\n첫 줄\\n둘째', []), P.gist('', [{type: 'image/png'}, {type: 'image/jpeg'}]), P.gist('', [{type: 'text/plain'}]),
      P.gist('가'.repeat(41), []).length]""")
    assert r == ["#42", "#42", "결정", "이전 화면", "0분째", "24분째", "2시간 5분째", "1일 2시간째",
                 "첫 줄", "사진 2장", "파일 1개", 41]


def test_parse_takes_only_the_board_shape():
    r = _pure("""[P.parse(JSON.stringify(board())) !== null, P.parse('<!doctype html>'), P.parse('{"at":1}'), P.parse('null')]""")
    assert r == [True, None, None, None]


def test_rows_first_is_the_secretary_and_the_seen_one_says_so():
    """결정 20·21 — 조수 첫 줄, 임시 조수는 맡긴 말과 「임시 조수, 14:47 맡김」, 지금 보는 대화는 바탕과 「보는 중」. 조수 이슈가
    없으면 첫 줄이 「조수 · 시작 전」이고 시작 화면으로 간다(결정 37)."""
    r = _pure("""[P.rowsHtml(board({temps: [TEMP], sec: Object.assign(board().sec, {word: '작업 중', since: 1800000000 - 300, tail: '빌드 봐 줘'})}),
        '/secretary/9', '조수', '/wd', [{ask: '새 일', given: '15:00'}]),
      P.rowsHtml(board({sec: null, temps: [TEMP]}), '/issues', '조수', '', [])]""")
    a, b = r
    assert a.index('href="/wd/secretary/7"') < a.index('href="/wd/secretary/9"') < a.index("새 일")
    assert "<b>조수</b>" in a and "5분째" in a and "빌드 봐 줘" in a
    assert "임시 조수, 14:47 맡김" in a and "임시 조수, 15:00 맡김" in a and "띄우는 중" in a
    assert a.count("보는 중") == 1 and 'class="secpk-r cur" href="/wd/secretary/9"' in a
    assert 'href="/secretary/start"' in b and "조수 · 시작 전" in b


def test_give_box_only_while_busy_and_says_why_when_full():
    r = _pure("""[P.tossHtml(board({busy: true}), '조수'), P.tossHtml(board(), '조수'),
      P.tossHtml(board({busy: true, full: true, temps: [TEMP, TEMP, TEMP]}), '조수'), P.tossHtml(board({busy: true, sec: null}), '조수')]""")
    busy, idle, full, none = r
    assert "임시 조수에게 바로 맡기기" in busy and 'placeholder="임시 조수에게 맡길 일"' in busy and "data-sec-go" in busy
    assert idle == "" == none
    assert "임시 조수 셋이 아직 안 끝났다. 하나가 끝나거나 하나를 접으면 더 맡길 수 있다." in full and "textarea" not in full


def test_one_request_for_two_presses_and_the_key_holds_until_it_lands():
    """맡기는 칸 — 보내는 동안의 둘째 누름은 요청을 안 낸다. 끊기면 같은 열쇠로 다시 보내고(서버가 같은 행으로 답한다), 받아지면 새 열쇠다.
    빈 칸은 요청 없이 「맡길 일을 쓴다.」."""
    r = _flow("""
var sent = [], res = [], next = null, n = 0;
var g = M.pure.giver(function(p){ sent.push(p.once); return new Promise(function(ok, no){ next = {ok: ok, no: no}; }); },
                     function(){ return 'k' + (++n); });
out.first = g.send('할 일', [], function(r){ res.push(r.status); });
out.second = g.send('할 일', [], function(r){ res.push(r.status); });
out.during = sent.slice();
next.no(new Error('끊김')); await flush();
g.send('할 일', [], function(r){ res.push(r.status); }); next.ok({status: 200, state: 'temp'}); await flush();
g.send('다른 일', [], function(r){ res.push(r.status); }); next.ok({status: 200}); await flush();
var empty = null; out.emptySent = g.send('  ', [], function(r){ empty = r; }); out.empty = M.pure.outcome(empty);
out.sent = sent; out.res = res;
out.fell = M.pure.outcome({status: 200, state: 'after', temp: 'gone'}); out.idle = M.pure.outcome({status: 200, state: 'sent', temp: 'idle'}); out.ok = M.pure.outcome({status: 200, state: 'temp'});
out.held = M.pure.outcome({status: 200, state: 'hold', temp: 'idle', due_ms: 1});
out.err = M.pure.outcome({status: 409, error: '세션이 없다'});""", setup="say = board();")
    assert r["first"] is True and r["second"] is False and r["during"] == ["k1"]
    assert r["sent"] == ["k1", "k1", "k2"]                               # 끊긴 뒤에도 같은 열쇠, 받아진 뒤 새 열쇠
    assert r["res"] == [0, 200, 200]
    assert r["emptySent"] is True and r["empty"] == {"err": "맡길 일을 쓴다."}
    assert r["fell"] == {"fell": "임시 조수를 못 띄워 조수 차례에 넣었다."} and r["ok"] == {"ok": True}
    assert r["idle"] == {"fell": "조수가 쉬고 있어 바로 읽는다."}           # 고른 때 다시 쟀더니 쉬었다(결정 29) — 못 띄운 것이 아니다
    assert r["held"] == {"fell": "조수가 쉬고 있어 곧 읽는다."}            # 몇 초 들고 있다 넘긴다(이슈 #20705)
    assert r["err"] == {"err": "세션이 없다"}


def test_slip_words_after_an_unsure_or_moved_answer():
    """들어갔는지 모른다는 답 뒤에는 같은 열쇠로 다시 눌러도 같은 답이다 — 다시 누르라 하지 않고 조수 대화를 가리킨다(이슈 #20705).
    옮긴 글의 답은 「띄우는 중」 줄을 세우지 않는다."""
    r = _flow("""
out.unsure = M.pure.outcome({status: 502, unsure: true, state: 'failed', error: '들어갔는지 모른다: 답이 없다. 안 서면 다시 보낸다'});
out.moved = M.pure.outcome({status: 200, moved: true, state: 'withdrawn'});""", setup="say = board();")
    assert r["unsure"] == {"err": "들어갔는지 모른다. 조수 대화를 열어 보고, 안 갔으면 그 글의 「다시 보내기」로 보낸다."}
    assert r["moved"] == {"fell": "다른 대화로 옮긴 글이다. 그 대화에서 본다."}


# ── 누름 ─────────────────────────────────────────────────────────────────────

def test_press_four_ways_in_the_page():
    """실릴 때 판을 받고, 누름이 넷으로 갈린다 — 이동은 돌아갈 곳을 먼저 적는다."""
    r = _flow("""
await run(0); M.press('click'); out.go = went.slice(); out.from = JSON.parse(store['wd.sec.from']);
say = board({sec: null}); M.ask(); await run(0); went.length = 0; M.press('click'); out.start = went.slice();
say = board({temps: [TEMP]}); M.ask(); await run(0); went.length = 0; S.phone = true; M.press('click');
out.pick = {went: went.slice(), n: sheets.length, label: sheets[0] && sheets[0].label, rows: (sheets[0].html.match(/data-sec-row[ >]/g) || []).length};
say = null; M.ask(); await run(61); M.ask(); await run(0); out.unknown = M.state(); S.phone = false; M.press('click'); out.home = went.slice();""",
              setup="say = board(); drawerOn = El('ditem on', {}, '이슈');")
    assert r["go"] == ["/secretary/7"] and r["from"] == {"url": "/issues", "name": "이슈"}
    assert r["start"] == ["/secretary/start"]
    assert r["pick"] == {"went": [], "n": 1, "label": "대화 고르기", "rows": 2}
    assert r["unknown"] is None and r["home"] == ["/secretary"]



_WIN = """var tog = [], up = []; S.open = false;
window.wdSecWin = {host: function(){ return true; }, isOpen: function(){ return S.open; },
  toggle: function(how, o){ tog.push([how, o]); S.open = !S.open; if (L.secwin) L.secwin.forEach(function(f){ f(); }); }};"""


def test_press_toggles_the_window():
    """판단 20·45 — 창이 있는 문서의 누름은 `wdSecWin.toggle(how, {focus: true, origin})` 하나다(가는 주소 없음). 볼 것이 있으면 여는
    조수가 판이 고른 조수(`sec.repo`)다 — 창에 남은 탭 기억보다 앞선다. `/secretary` 를 가리키는 걸쇠(`claim` — `g 9`·검색 창)도 같은 누름이다.
    창이 닫힌 채 조수 대화 쪽이 앞이면 창 대신 돌아간다(열린 창은 먼저 닫는다 — 아래 `test_on_a_secretary_screen_an_open_window_closes_first`)."""
    r = _flow("""await run(0); M.press('key'); out.a = tog.slice(); out.went = went.slice();
say = board({see: 2, sec: {id: 8, repo: 'edge', word: '쉬는 중', url: '/secretary/8'}}); M.ask(); await run(0); tog.length = 0;
M.press('click'); out.b = tog.slice(); tog.length = 0; out.claim = M.claim('/secretary'); out.c = tog.slice(); tog.length = 0;
S.open = false; at('/secretary/7'); M.press('click'); out.back = [tog.length, backs];""", setup="say = board(); document.referrer = 'https://wd.test/issues';" + _WIN)
    assert r["a"] == [["key", {"focus": True, "origin": None}]] and r["went"] == []
    assert r["b"] == [["click", {"focus": True, "origin": None, "repo": "edge"}]]
    assert r["claim"] is True and r["c"] == [["key", {"focus": True, "origin": None, "repo": "edge"}]]
    assert r["back"] == [0, 1]


def test_decide_closes_an_open_window_before_going_back():
    """판 2 전체 리뷰 Important — 창이 열려 있으면(다섯째 인자) 조수 화면(주소·태그)이어도 누름은 먼저 창을 닫는다(`{win}`). 창이 닫힌
    조수 화면은 지금 규칙 그대로 돌아간다(#20111 결정 10). 창이 없는 자리(`nowin`)에는 열린 창이 없다 — 돌아가기 그대로."""
    r = _pure("""[P.decide(board(), '/secretary/7', false, false, true), P.decide(board(), '/issues/9/talk', true, false, true),
      P.decide(board(), '/issues', false, false, true), P.decide(board(), '/secretary/7', false, false, false),
      P.decide(board(), '/issues/9/talk', true, false, false), P.decide(board(), '/secretary/7', false, true, true)]""")
    assert r == [{"win": True}, {"win": True}, {"win": True}, {"back": True}, {"back": True}, {"back": True}]


def test_on_a_secretary_screen_an_open_window_closes_first():
    """두 상태 — 조수 대화 쪽에서 창이 열린 채 누르면 창을 닫고 쪽에 머문다(뒤로 가기 0). 닫힌 뒤 다시 누르면 돌아간다. 창이 열린 동안
    단추는 「돌아가기」로 칠하지 않는다(누름이 창 닫기다)."""
    r = _flow("""await run(0); at('/secretary/7'); S.open = true; fire('wd:secwin'); out.openLook = looks(B);
M.press('click'); out.first = {tog: tog.length, backs: backs, open: S.open}; out.shutLook = looks(B);
M.press('click'); out.second = {tog: tog.length, backs: backs};""",
              setup="say = board(); document.referrer = 'https://wd.test/issues';" + _WIN
                    + " window.addEventListener = function(k, f){ (WL[k] = WL[k] || []).push(f); if (k === 'wd:secwin') (L.secwin = L.secwin || []).push(f); };")
    assert r["first"] == {"tog": 1, "backs": 0, "open": False}
    assert r["second"] == {"tog": 1, "backs": 1}
    assert r["openLook"]["label"] == "조수" and r["openLook"]["pressed"] == "true" and not r["openLook"]["on"]
    assert r["shutLook"]["label"].startswith("돌아가기") and r["shutLook"]["pressed"] == "false"


def test_window_document_press_closes_the_parent_window_and_never_goes_back():
    """판 2 전체 리뷰 Minor 4 — 창 속 문서(뿌리 `data-secwin`)의 누름은 부모의 창을 닫는다. `history.back()` 은 묶인 탭 기록을 거슬러
    바깥 쪽을 떠나게 하니 부르지 않는다. 창 속 본문의 `/secretary` 링크는 누름 규칙이 가로채지 않는다(창 안 이동 — web/sessionchat.js)."""
    r = _flow("""await run(0); at('/secretary/7'); M.press('click'); out.closed = shut.slice(); out.backs = backs; out.went = went.slice();
var ev = {target: {closest: function(q){ return q.indexOf('a[href]') === 0 ? link : null; }}, button: 0, detail: 1, prevented: false,
          preventDefault: function(){ ev.prevented = true; }};
L.click.forEach(function(f){ f(ev); }); out.linkPrevented = ev.prevented; out.closed2 = shut.length;""",
              setup="say = board(); document.referrer = 'https://wd.test/issues'; var shut = [];"
                    " SEL['#sessionchat[data-secwin]'] = function(){ return El('sc'); };"
                    " window.parent = {wdSecWin: {close: function(h){ shut.push(h); }}};"
                    " var link = El('', {href: '/secretary'}); link.matches = function(){ return false; };")
    assert r["closed"] == ["click"] and r["backs"] == 0 and r["went"] == []
    assert r["linkPrevented"] is False and r["closed2"] == 1


def test_slot_document_hands_the_press_to_the_shell():
    """칸 문서(`body.slot`)의 누름과 걸쇠는 셸(`parent.wdDesk.sec.press`)로 넘긴다 — 칸 안 `g 9` 가 셸의 창을 연다. 셸이 없으면(다른 출처·셸
    밖) 걸쇠는 받지 않는다."""
    r = _flow("""await run(0); body.className = 'slot'; out.claim = M.claim('/secretary'); M.press('click'); out.up = up.slice();
window.parent = {}; out.none = M.claim('/secretary');""",
              setup="say = board();" + _WIN + " window.parent = {wdDesk: {sec: {press: function(h, o){ up.push([h, o]); return true; }}}};")
    assert r == {"claim": True, "up": [["key", None], ["click", None]], "none": False}


def test_paint_presses_the_button_while_the_window_is_open():
    """판단 54 — 창이 열린 동안 단추는 눌린 꼴(`aria-pressed="true"`, 채운 아이콘). 툴팁 둘째 줄은 상태 답의 `last`. 닫으면 되돌아간다."""
    r = _flow("""await run(0); out.shut = looks(B); M.press('key'); out.open = looks(B); M.press('key'); out.again = looks(B);""",
              setup="say = board({see: 1, sec: {id: 7, repo: 'watchdog', word: '쉬는 중', url: '/secretary/7', last: '끝냈다'}});"
                    + _WIN + " window.addEventListener = function(k, f){ (WL[k] = WL[k] || []).push(f); if (k === 'wd:secwin') (L.secwin = L.secwin || []).push(f); };")
    assert r["shut"]["pressed"] == "false" and not r["shut"]["fill"] and r["shut"]["title"] == "조수 창 — 단축키 g 다음 9\n끝냈다"
    assert r["open"]["pressed"] == "true" and r["open"]["fill"]
    assert r["again"]["pressed"] == "false" and not r["again"]["fill"]

@pytest.mark.parametrize("phone,ref,stored,want", [
    (False, "https://wd.test/issues", None, {"backs": 1, "went": []}),
    (False, "", None, {"backs": 0, "went": ["/issues"]}),
    (False, "https://elsewhere.test/x", None, {"backs": 0, "went": ["/issues"]}),
    (True, "https://wd.test/issues", {"url": "/decisions", "name": "결정"}, {"backs": 0, "went": ["/decisions"]}),
    (True, "https://wd.test/issues", None, {"backs": 0, "went": ["/issues"]}),
])
def test_on_a_secretary_screen_the_press_goes_back(phone, ref, stored, want):
    """결정 13·59 — 조수 화면에서는 돌아간다. 폰은 들어오기 전 화면(없으면 이슈 목록), 그 밖은 같은 관제소에서 왔으면 뒤로."""
    st = f"store['wd.sec.from'] = {json.dumps(json.dumps(stored))};" if stored else ""
    r = _flow("await run(0); M.press('click'); out.backs = backs; out.went = went;",
              setup=f"say = board(); at('/secretary/7'); S.phone = {json.dumps(phone)}; document.referrer = {json.dumps(ref)}; {st}")
    assert r == want


def test_stage_back_button_is_left_to_stageback():
    """조수 화면(`/secretary/7`)의 폰 뒤로 단추는 부모가 `/secretary` 라도 이 위임이 받지 않는다 — `web/stageback.js` 몫(이슈 #20200).
    같은 꼴의 `/secretary` 링크(단추 표지 없음)는 그대로 받는다 — 시험이 위임을 실제로 지나는지의 짝이다. 끝에 두 스크립트를 같은
    문서에 싣고 누름이 `wdStage.go` 에 닿는 것(앞 화면으로 뒤로)을 본다."""
    r = _flow("""await run(0);
function link(stage){
  var a = El(stage ? 'stg-back' : '', stage ? {href: '/secretary', 'data-stage-back': ''} : {href: '/secretary'});
  a.closest = function(q){ return (q === '[data-stage-back]' && !stage) || q.indexOf('data-sec-') >= 0 ? null : a; };
  a.matches = function(){ return false; };
  return a;
}
function click(a){
  var e = {target: a, button: 0, detail: 1, defaultPrevented: false, preventDefault: function(){ e.defaultPrevented = true; }};
  (L.click || []).forEach(function(f){ f(e); }); return e;
}
out.stage = click(link(true)).defaultPrevented; out.stageWent = went.slice(); out.stageBacks = backs;
out.plain = click(link(false)).defaultPrevented;
went.length = 0; backs = 0; L.click = L.click.slice(0, 1);
window.document = document; window.location = location; location.replace = function(u){ went.push('replace:' + u); };
eval(STAGEBACK);
out.both = click(link(true)).defaultPrevented; out.bothWent = went.slice(); out.bothBacks = backs;""",
              setup="say = board(); at('/secretary/7'); S.phone = true; document.referrer = 'https://wd.test/issues';"
                    " var STAGEBACK = " + json.dumps(str(ui.STAGEBACK_JS)) + ";")
    assert r["stage"] is False and r["stageWent"] == [] and r["stageBacks"] == 0
    assert r["plain"] is True                                   # 표지 없는 `/secretary` 링크는 조수 규칙이 받는다
    # 둘 다 실린 문서 — stageback 위임이 받아 같은 출처 앞 화면으로 history.back() 한다(조수의 「돌아가기」 주소로 가지 않는다)
    assert r["both"] is True and r["bothBacks"] == 1 and r["bothWent"] == []


def test_claim_takes_only_the_secretary_address():
    r = _flow("""await run(0);
out.c = ['/secretary', '/secretary?from=key', '/secretary/7', '/secretary/start', '/issues', 'https://other.test/secretary'].map(function(h){
  went.length = 0; var c = M.claim(h); return [c, went.slice()]; });
body.className = 'slot'; out.slot = M.claim('/secretary');""", setup="say = board();")
    assert r["c"] == [[True, ["/secretary/7"]], [True, ["/secretary/7"]], [False, []], [False, []], [False, []], [False, []]]
    assert r["slot"] is False                                            # 칸 모드 문서는 칸 셸이 받는다


def test_claim_under_a_prefix():
    r = _flow("await run(0); out.a = M.claim('/wd/secretary'); out.b = M.claim('/secretary'); out.went = went; out.ask = calls[0][0];",
              setup="window.WD_BASE = '/wd'; location.pathname = '/wd/issues'; say = board();")
    assert r == {"a": True, "b": False, "went": ["/wd/secretary/7"], "ask": "/wd/secretary/state"}


# ── 칠하기와 묻기 ────────────────────────────────────────────────────────────

def test_paint_three_shapes_and_the_bar_cell_is_left_alone():
    """작업 중은 초록 점, 볼 것은 수(작업 중을 이긴다), 안 끝난 임시 조수는 펼침 표시. 쉬면 아무 표시 없이 이름만. 툴팁의 단축키 글자는
    남는다. 칠할 자리 없는 표시줄 칸은 서버가 그리니 손대지 않는다."""
    r = _flow("""await run(0); out.busy = looks(B);
say = board({busy: true, see: 3}); fire('wd:ask'); await run(0); out.see = looks(B);
say = board({temps: [TEMP]}); fire('wd:ask'); await run(0); out.temps = looks(B);
say = board(); fire('wd:ask'); await run(0); out.idle = looks(B); out.bar = BAR.getAttribute('aria-label');""",
              setup="say = board({busy: true});")
    tip, off = "조수 창 — 단축키 g 다음 9", {"pressed": "false", "fill": False}
    assert r["busy"] == {"dot": True, "cnt": "", "sx": False, "label": "조수 — 작업 중", "title": tip, "on": False, **off}
    assert r["see"] == {"dot": False, "cnt": "3", "sx": False, "label": "조수 — 볼 것 3", "title": tip, "on": False, **off}
    assert r["temps"] == {"dot": False, "cnt": "", "sx": True, "label": "조수 · 대화 고르기", "title": tip, "on": False, **off}
    assert r["idle"]["label"] == "조수" and not (r["idle"]["dot"] or r["idle"]["cnt"] or r["idle"]["sx"])
    assert r["bar"] == "표시줄 칸"


def test_on_a_secretary_screen_the_button_says_where_it_goes():
    r = _flow("await run(0); out.b = looks(B);",
              setup="say = board({busy: true, see: 1, temps: [TEMP]}); at('/secretary'); store['wd.sec.from'] = JSON.stringify({url: '/issues/42', name: '#42'});")
    assert r["b"] == {"dot": False, "cnt": "", "sx": False, "label": "돌아가기 · #42", "title": "돌아가기 · #42 — 단축키 g 다음 9", "on": True,
                      "pressed": "false", "fill": False}


def test_ask_rides_the_menu_count_moments_and_60s_of_failure_clears():
    """묻는 때는 실릴 때와 `wd:ask`(메뉴 숫자가 묻는 때). 60초 이어 못 받으면 표시를 걷고 `state()` 가 null — 받는 이(`on`)도 null 을
    받는다. 다시 받으면 돌아온다. 가려진 창은 묻지 않는다."""
    r = _flow("""var seen = []; M.on(function(b){ seen.push(b ? b.see : null); });
await run(0); say = null;
for (var i = 0; i < 12; i++) { await run(5); fire('wd:ask'); await run(0); }
out.at59 = looks(B).cnt; out.s59 = M.state() !== null;
await run(5); fire('wd:ask'); await run(0); out.at64 = looks(B); out.s64 = M.state();
say = board({see: 1}); fire('wd:ask'); await run(0); out.back = looks(B).cnt;
S.vis = 'hidden'; var n = calls.length; fire('wd:ask'); await run(0); out.hidden = calls.length - n;
out.seen = [seen[0], seen[seen.length - 2], seen[seen.length - 1]]; out.u = calls[0][0];""", setup="say = board({see: 2});")
    assert r["at59"] == "2" and r["s59"] is True
    assert r["at64"]["cnt"] == "" and r["at64"]["label"] == "조수" and r["s64"] is None
    assert r["back"] == "1" and r["hidden"] == 0
    assert r["seen"] == [2, None, 1] and r["u"] == "/secretary/state"


def test_open_picker_keeps_rows_while_the_answer_is_the_same():
    """고르기가 열린 동안 같은 판이 다시 오면 줄을 갈아 끼우지 않는다 — 줄 요소와 초점이 그대로다. 판이 바뀌면 다시 그리고 초점을 같은
    자리 줄에 되돌린다."""
    setup = """say = board({temps: [TEMP]}); S.phone = true;
var writes = 0, rowEls = [];
function mkRows(n){ rowEls = []; for (var i = 0; i < n; i++) (function(i){ rowEls.push({i: i, focus: function(){ document.activeElement = this; }}); })(i); }
var box = {}; Object.defineProperty(box, 'innerHTML', {set: function(v){ writes++; mkRows((v.match(/data-sec-row[ >]/g) || []).length); }});
var ROOT = {querySelector: function(q){ return q === '[data-sec-rows]' ? box : null; },
  querySelectorAll: function(q){ return q === 'a[data-sec-row]' ? rowEls : []; }, contains: function(){ return true; }, focus: function(){}};
SEL['.sheet [data-sec-pick]'] = function(){ return ROOT; };
mkRows(2);"""
    r = _flow("""await run(0); M.press('click'); await run(0);
var first = rowEls[0]; first.focus(); out.w0 = writes;
fire('wd:ask'); await run(0); fire('wd:ask'); await run(0);
out.same = {writes: writes, row: rowEls[0] === first, focus: document.activeElement === first};
say = board({temps: [TEMP, Object.assign({}, TEMP, {id: 10, ask: '다른 일', url: '/secretary/10'})]}); fire('wd:ask'); await run(0);
out.changed = {writes: writes, rows: rowEls.length, row: rowEls[0] === first, focus: document.activeElement === rowEls[0]};""", setup=setup)
    assert r["w0"] == 0
    assert r["same"] == {"writes": 0, "row": True, "focus": True}
    assert r["changed"] == {"writes": 1, "rows": 3, "row": False, "focus": True}


def test_from_keeps_the_first_screen_when_moving_between_secretary_screens():
    r = _flow("""await run(0);
at('/issues/42/talk'); M.from(); out.a = JSON.parse(store['wd.sec.from']);
at('/decisions'); drawerOn = El('ditem on', {}, '결정'); M.from(); out.b = JSON.parse(store['wd.sec.from']);
at('/x'); drawerOn = null; M.from(); out.c = JSON.parse(store['wd.sec.from']);
at('/secretary/7'); M.from(); out.d = JSON.parse(store['wd.sec.from']);""", setup="say = board();")
    assert r["a"] == {"url": "/issues/42/talk", "name": "#42"}
    assert r["b"] == {"url": "/decisions", "name": "결정"}
    assert r["c"] == {"url": "/x", "name": "이전 화면"} == r["d"]


# ── 자산과 마크업 ────────────────────────────────────────────────────────────

def test_shell_carries_the_script_and_the_style():
    assert ui.SECRETARY_JS in ui.SHELL_JS_PARTS and ui.SHELL_JS_PARTS[-1] == ui.FRESH_JS
    assert ui.SECRETARY_CSS in ui.css_with_base("") and ui.css_with_base("").startswith(ui.CSS)
    assert "조수" not in re.sub(r"/\*.*?\*/", "", ui.SECRETARY_JS, flags=re.S)   # 이름은 서버 답(`secretary_ledger.NAME`)에서 읽는다


def test_search_window_goes_through_the_press_rule():
    """검색 창이 여는 주소도 같은 걸쇠를 지난다(`go` 하나가 모든 여는 길의 끝이다)."""
    go = ui.SEARCHWIN_JS.split("function go(h){", 1)[1].split("}\n", 1)[0]
    assert go.strip().startswith("if (window.wdSec && window.wdSec.claim(h)) return false;")
    assert ui.SEARCHWIN_JS.count("location.href =") == 1


def test_head_button_on_mouse_pages_only():
    """셸이 아닌 마우스 화면의 머리 단추 — 화면 보내기 왼쪽, `data-pc` 로 폰에서 걷고, 탭 줄 셸의 칸과 패널에는 없다(칸 하나 셸의 칸은 줄이 없어 머리가 든다)."""
    html = ui.page("이슈", "<p>x</p>", active="/issues")
    top = html[html.index('<div class="top"'):html.index("</div>", html.index('<div class="top"'))]
    assert top.index('class="topsec') < top.index('class="topsend')
    a = top[top.index("<a class=\"topsec"):top.index("</a>", top.index("<a class=\"topsec")) + 4]
    for bit in ('href="/secretary"', "data-sec ", "data-pc ", 'aria-label="조수"', 'data-keep-label="clash"', 'class="tslbl">조수<',
                'class="dot"', 'class="cnt"', 'class="sx"', 'aria-pressed="false"', 'data-tip="조수 창 — 단축키 g 다음 9"'):
        assert bit in a, bit
    assert "<kbd" not in a and 'class="kbds"' not in a        # 단추 안에는 글쇠가 없다 — `g 9` 는 툴팁 첫 줄과 `?` 목록이 싣는다(이슈 #20278 어긋남 1)
    assert "topsec" not in ui.page("이슈", "<p>x</p>", chrome=False)
    ui.set_slot(True)
    try:
        ui.set_desk_window("tabs")
        assert "topsec" not in ui.page("이슈", "<p>x</p>", active="/issues")
        ui.set_desk_window("single")
        assert 'class="topsec' in ui.page("이슈", "<p>x</p>", active="/issues")
    finally:
        ui.set_slot(False)



def test_tool_menu_start_item_opens_the_window():
    """이슈 도구줄 ⋯ 「조수 시작」(이슈 #20243 판단 20)은 값 없는 `data-sec` 를 단다 — 누름 하나가 창을 연다(조수가 없으면 창의 빈 꼴이 시작
    단추를 든다). 주소는 시작 화면 그대로라 스크립트가 없어도 간다."""
    import flow_view
    import secretary
    m = re.search(r'<a class="mi" href="([^"]*)"( data-sec)?>조수 시작</a>', flow_view._more_menu("turn"))
    assert m and m[1] == secretary.PAGE_PATH and m[2] == " data-sec"

def test_head_reserves_room_for_the_button():
    css = ui.CSS
    assert ".top:has(>.topsec){--tr:172px}" in css and ".top:has(>.topsec .sx:not([hidden])){--tr:196px}" in css      # 폭마다 같다(이슈 #20278)
    phone = css[css.index("  .top [data-pc]{display:none}"):]
    # 폰은 머리의 오른쪽 단추를 다 걷어(이슈 #20111 판 4 시안 결정 45) 자리도 비운다
    assert phone.startswith("  .top [data-pc]{display:none}\n  .top:has(>.topsec){--tr:0px}\n  .top:has(>.topsec .sx:not([hidden])){--tr:0px}")
    assert "\n  .top{--tl:0px;--tr:0px}" in phone[:600]
    assert "@media (min-width:1180px){\n  .top{--tr:294px}" not in css and ".topsec{right:294px" not in css      # 넓은 창 글 단추·240px 검색 칸 규칙은 걷었다
    assert ".topsec{position:absolute;right:92px;" in css and "width:72px;height:38px;padding:0 10px;" in css and ".topsec:has(.sx:not([hidden])){width:96px}" in css


# ── 브라우저 ────────────────────────────────────────────────────────────────

_BJS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 800 } };
const b = await chromium.launch();
/* 로그인이 풀렸다 — 돌려보내진 로그인 화면도 200 이다 */
const out302 = (page, on) => page.evaluate((on) => { if (!on) { window.fetch = window.__fetch; return; } window.__fetch = window.fetch;
  window.fetch = (u, o) => (o && o.method === 'POST' ? Promise.resolve({ ok: true, status: 200, redirected: true, url: location.origin + '/login?next=x', text: () => Promise.resolve('<h1>로그인</h1>') }) : window.__fetch(u, o)); }, on);
async function open(o, board, posts){
  const ctx = await b.newContext(o);
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === '/secretary/state') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(board.v) });
    if (u.pathname === '/menu-counts') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"at":1,"n":{}}' });
    if (req.method() === 'POST' && /\/sessionchat$/.test(u.pathname)) {
      posts.push([u.pathname, req.postData() || '']);
      await new Promise((r) => setTimeout(r, 300));
      if (board.fail) return route.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"못 보냈다"}' });
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"state":"temp","mid":"m1","chat_id":5}' });
    }
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[u.pathname] || '<p>away</p>' });
  });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/prev');
  return { ctx, page };
}
const painted = (page) => page.waitForFunction(() => /—|·/.test((document.querySelector('[data-sec=""]') || {}).getAttribute('aria-label') || ''));
const sheetOn = (page) => page.evaluate(() => !!document.querySelector('.sheet.on [data-sec-pick]'));
const BUSY = { at: 1800000000, name: '조수', sec: { id: 7, word: '작업 중', since: 1799999700, tail: '빌드 봐 줘', url: '/secretary/7' },
  temps: [{ id: 9, ask: '로그 훑기', word: '작업 중', since: null, given: '14:47', url: '/secretary/9' }], see: 0, full: false, busy: true };
try {
  /* 폰 — 조수 단추는 조수 창을 여닫는다(이슈 #20243 판단 20). 대화 고르기 시트(대화 면 「대화 고르기」가 여는 것)는 뒤로 한 번이 시트만,
     둘째 뒤로는 앞 화면 */
  { const posts = [], board = { v: BUSY }, { ctx, page } = await open(PHONE, board, posts);
    await page.goto(ORIGIN + '/issues'); await painted(page);
    out.phonePaint = await page.evaluate(() => { const b = document.querySelector('.secbtn');
      return { label: b.getAttribute('aria-label'), dot: !b.querySelector('.dot').hidden, sx: !b.querySelector('.sx').hidden }; });
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    const sheetIs = () => page.evaluate(() => { const w = document.getElementById('secwin'), r = w && !w.hidden ? w.getBoundingClientRect() : null,
      n = document.querySelector('body > nav').getBoundingClientRect();
      return { open: wdSecWin.isOpen(), h: r ? Math.round(r.height) : 0, above: r ? Math.round(n.top - r.bottom) : null, url: location.pathname,
        state: history.state, fab: getComputedStyle(document.querySelector('.fab')).visibility, scrim: !!document.querySelector('.secscrim') }; });
    out.pwin = { open: await page.evaluate(() => wdSecWin.isOpen()), pressed: await page.getAttribute('.secbtn', 'aria-pressed'), sheet: await sheetOn(page),
      look: await sheetIs() };
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    out.pwin.shut = await page.evaluate(() => !wdSecWin.isOpen());
    /* 뒤로 가기 셋(작업 10, 판단 48) — ① 연 채 뒤로 한 번은 시트만 ② 높이를 두 번 바꾸고 뒤로 한 번도 같다 ③ × 로 닫은 뒤 뒤로는 앞 쪽 */
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    await page.goBack(); await page.waitForTimeout(400); out.b1 = await sheetIs();
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    await page.tap('#secwin .sechandle'); await page.waitForTimeout(400); out.high = await sheetIs();
    await page.tap('#secwin .sechandle'); await page.waitForTimeout(400);
    await page.goBack(); await page.waitForTimeout(400); out.b2 = await sheetIs();
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    await page.tap('#secwin [data-secwin-x]'); await page.waitForTimeout(400); out.bx = await sheetIs();
    await page.goBack(); await page.waitForURL('**/prev'); out.bx.after = page.url();
    await page.goto(ORIGIN + '/issues'); await painted(page);
    /* 끌어 닫기 — 낮은 높이에서 손잡이를 260px 천천히 아래로(시제품 9절) */
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    const hb = await page.$eval('#secwin .sechandle', (e) => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
    await page.mouse.move(hb[0], hb[1]); await page.mouse.down();
    for (let i = 1; i <= 26; i++) { await page.mouse.move(hb[0], hb[1] + i * 10); await page.waitForTimeout(40); }
    await page.mouse.up(); await page.waitForTimeout(500); out.drag = await sheetIs();
    await page.goBack(); await page.waitForURL('**/prev'); out.drag.after = page.url();
    await page.goto(ORIGIN + '/issues'); await painted(page);
    /* 저장소 고르개의 자리는 조수 창 머리의 칩이다(이슈 #20544 — 단추를 길게 누르면 자리가 바뀐다). 뒤로 한 번은 고르개만 */
    await page.tap('.secbtn'); await page.waitForTimeout(400);
    await page.tap('[data-secwin-chip]'); await page.waitForTimeout(400);
    out.chip = { pick: await page.locator('.secpick').count(), look: await sheetIs() };
    await page.goBack(); await page.waitForTimeout(400);
    out.chip.back = { pick: await page.locator('.secpick').count(), look: await sheetIs() };
    await page.goBack(); await page.waitForTimeout(400);
    const pick = () => page.evaluate(() => wdSec.pick('click', document.querySelector('.secbtn')));
    await pick(); await page.waitForTimeout(400);
    out.open = { on: await sheetOn(page), rows: await page.locator('.sheet [data-sec-row]').count(), toss: await page.locator('.sheet [data-sec-text]').count(),
      url: page.url() };
    await page.goBack(); await page.waitForTimeout(400);
    out.back1 = { on: await sheetOn(page), url: page.url() };
    await page.goBack(); await page.waitForTimeout(300);
    out.back2 = page.url();
    /* 맡기는 칸 — 두 번 눌러도 요청 하나, 「띄우는 중」 줄, 보던 화면은 그대로 */
    await page.goto(ORIGIN + '/issues'); await painted(page);
    await pick(); await page.waitForTimeout(400);
    await page.tap('.sheet [data-sec-go]'); await page.waitForTimeout(100);
    out.empty = await page.textContent('.sheet [data-sec-why]');
    await page.fill('.sheet [data-sec-text]', '배포 로그 훑어 줘\n자세히');
    await page.evaluate(() => { const g = document.querySelector('.sheet [data-sec-go]'); g.click(); g.click(); });
    await page.waitForTimeout(800);
    out.give = { posts: posts.length, path: posts[0] && posts[0][0], temp: posts[0] && /name="when"\r\n\r\ntemp/.test(posts[0][1]),
      once: posts[0] && /name="once"\r\n\r\n[0-9a-f]{20}\r\n/.test(posts[0][1]),
      pend: await page.locator('.sheet .secpk-r.pend').count(), pendText: await page.textContent('.sheet .secpk-r.pend'),
      left: await page.inputValue('.sheet [data-sec-text]'), url: page.url(), on: await sheetOn(page) };
    /* 줄을 누르면 시트의 기록 칸을 먼저 걷고 간다 — 간 화면에서 뒤로 한 번이면 보던 화면 */
    await page.tap('.sheet [data-sec-row]'); await page.waitForURL('**/secretary/7');
    out.row = { from: await page.evaluate(() => sessionStorage.getItem('wd.sec.from')) };
    await page.goBack(); await page.waitForURL('**/issues'); await page.waitForTimeout(300);
    out.row.back = { url: page.url(), on: await sheetOn(page), state: await page.evaluate(() => history.state) };
    await ctx.close(); }
  /* 폰 — 떠 있는 메뉴의 조수 칸도 같은 누름이다(판단 20) — 창이 열리고 메뉴는 닫힌다 */
  { const posts = [], board = { v: BUSY }, { ctx, page } = await open(PHONE, board, posts);
    await page.goto(ORIGIN + '/acts'); await painted(page);
    await page.tap('label.fabmain'); await page.waitForTimeout(400);
    await page.tap('.fabhere [data-fk="sec"]'); await page.waitForTimeout(500);
    out.fab = { win: await page.evaluate(() => wdSecWin.isOpen()), fab: await page.evaluate(() => document.getElementById('fabtog').checked), url: page.url() };
    await ctx.close(); }
  /* 데스크톱 — 머리 단추 아래 400px 판, Esc 로 닫기, g 9 는 첫 줄 초점, 위 화살표 한 번이 맡기는 칸, 판 밖 누름은 닫기 */
  { const posts = [], board = { v: BUSY }, { ctx, page } = await open(DESK, board, posts);
    await page.goto(ORIGIN + '/issues'); await painted(page);
    out.desk = await page.evaluate(() => { const t = document.querySelector('.topsec'), r = t.getBoundingClientRect(), h = document.querySelector('.top h1').getBoundingClientRect(),
      s = document.querySelector('.topsend').getBoundingClientRect();
      return { w: r.width, h: r.height, gap: s.left - r.right, overlap: h.right > r.left, label: t.getAttribute('aria-label') }; });
    await page.click('#nb'); await page.waitForTimeout(100);
    out.sect = await page.evaluate(() => ({ pop: !!document.querySelector('.secpop'), dot: document.getElementById('nd').hidden, url: location.pathname,
      label: document.querySelector('[data-sec="needs"]').getAttribute('aria-label') }));
    /* 머리 단추·g 9 — 조수 창을 여닫는다(판단 20), 열린 동안 눌린 꼴과 채운 종(판단 54) */
    await page.click('.topsec'); await page.waitForTimeout(200);
    out.win = await page.evaluate(() => { const t = document.querySelector('.topsec'), w = document.getElementById('secwin');
      return { open: !!w && !w.hidden, pressed: t.getAttribute('aria-pressed'), fill: t.querySelector('.msr').classList.contains('msr--fill'), url: location.pathname }; });
    await page.mouse.click(300, 600); await page.keyboard.press('g'); await page.keyboard.press('9'); await page.waitForTimeout(200);
    out.win.key = await page.evaluate(() => ({ open: wdSecWin.isOpen(), pressed: document.querySelector('.topsec').getAttribute('aria-pressed') }));
    /* 대화 고르기 판(대화 면 「대화 고르기」가 여는 것) — 머리 단추 아래 400px, Esc 로 닫기, 키로 열면 첫 줄 초점 */
    await page.evaluate(() => wdSec.pick('click', document.querySelector('.topsec'))); await page.waitForTimeout(100);
    out.pop = await page.evaluate(() => { const p = document.querySelector('.secpop'), t = document.querySelector('.topsec').getBoundingClientRect(), r = p && p.getBoundingClientRect();
      return p && { w: r.width, below: r.top >= t.bottom, rightEdge: Math.round(t.right - r.right), rows: p.querySelectorAll('[data-sec-row]').length }; });
    await page.keyboard.press('Escape'); await page.waitForTimeout(100);
    out.esc = await page.evaluate(() => ({ gone: !document.querySelector('.secpop'), focus: document.activeElement.className }));
    await page.evaluate(() => { document.querySelector('.topsec').focus(); wdSec.pick('key', document.querySelector('.topsec')); }); await page.waitForTimeout(200);
    out.key = await page.evaluate(() => ({ open: !!document.querySelector('.secpop'), first: document.activeElement.matches('a[data-sec-row]'),
      href: document.activeElement.getAttribute('href') }));
    await page.keyboard.press('ArrowDown'); out.key.down = await page.evaluate(() => document.activeElement.getAttribute('href'));
    await page.keyboard.press('ArrowUp'); await page.keyboard.press('ArrowUp');
    out.key.up = await page.evaluate(() => document.activeElement.hasAttribute('data-sec-text'));
    await page.mouse.click(600, 600); await page.waitForTimeout(100);
    out.key.away = await page.evaluate(() => !document.querySelector('.secpop'));
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    acts = (("sec", "조수", "room_service", "/secretary"),)
    # 머지 큐·대시보드 구획도 `data-sec="<열쇠>"` 를 쓴다 — 조수 표지(값 없는 `data-sec`)와 갈려야 한다
    sect = '<section class="mq-sec" data-sec="needs"><button type="button" id="nb">구획</button><i class="dot" id="nd"></i></section>'
    pages = {"/issues": inline_assets(ui.page("이슈", '<div class="card"><p>목록</p></div>' + sect, active="/issues")),
             "/acts": inline_assets(ui.page("이슈", '<div class="card"><p>목록</p></div>', active="/issues", acts=acts))}
    d = tmp_path_factory.mktemp("sec6")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = d / "sec.mjs"
    js.write_text(_BJS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_phone_picker_sheet_and_one_back_one_layer(run):
    assert run["phonePaint"] == {"label": "조수 — 작업 중 · 대화 고르기", "dot": True, "sx": True}
    p = run["pwin"]
    assert (p["open"], p["pressed"], p["sheet"], p["shut"]) == (True, "true", False, True)     # 단추는 창을 여닫는다(판단 20)
    look = p["look"]                                                                          # 폰은 아래 시트 — 낮은 높이 58%, 하단 줄 위, 막 없음
    assert look["h"] == round(0.58 * 844) and look["above"] == 0 and look["state"] == {"sheet": 1}
    assert look["fab"] == "hidden" and not look["scrim"]


@needs_browser
def test_phone_back_button_closes_only_the_sheet(run):
    """Review Focus 4(판단 48) — 연 채 뒤로 한 번은 시트만 닫고 주소가 그대로, 높이를 두 번 바꾸고 뒤로 한 번도 같다, ×로 닫은 뒤 뒤로 가기는
    보던 쪽의 앞 쪽으로 간다(빈 기록 칸이 남지 않는다)."""
    assert (run["b1"]["open"], run["b1"]["url"], run["b1"]["state"]) == (False, "/issues", None)
    assert run["high"]["h"] == round(0.92 * 844) and run["high"]["state"] == {"sheet": 1}        # 손잡이 누름 — 높은 높이, 칸은 그대로 하나
    d = run["drag"]                                                                         # 낮은 높이에서 260px 천천히 끌어 내림 — 닫힘, 제 칸을 걷음
    assert (d["open"], d["url"], d["state"]) == (False, "/issues", None) and d["after"] == "https://wd.test/prev"
    assert (run["b2"]["open"], run["b2"]["url"], run["b2"]["state"]) == (False, "/issues", None)
    assert (run["bx"]["open"], run["bx"]["url"], run["bx"]["state"]) == (False, "/issues", None)
    assert run["bx"]["after"] == "https://wd.test/prev"


@needs_browser
def test_phone_chip_opens_the_repo_picker(run):
    """저장소 고르개는 조수 창 머리의 칩이 연다(이슈 #20544 phone-slot 판단 7). 뒤로 한 번은 고르개만 닫고 시트는 남는다."""
    h = run["chip"]
    assert h["pick"] >= 1 and h["look"]["open"] and h["look"]["scrim"] and h["look"]["state"] == {"pick": 1}
    assert h["back"]["pick"] == 0 and h["back"]["look"]["open"] and not h["back"]["look"]["scrim"] and h["back"]["look"]["url"] == "/issues"
    assert run["open"] == {"on": True, "rows": 2, "toss": 1, "url": "https://wd.test/issues"}
    assert run["back1"] == {"on": False, "url": "https://wd.test/issues"}       # 뒤로 한 번은 시트만
    assert run["back2"] == "https://wd.test/prev"                              # 둘째 뒤로가 앞 화면


@needs_browser
def test_floating_menu_cell_opens_the_window(run):
    assert run["fab"] == {"win": True, "fab": False, "url": "https://wd.test/acts"}


@needs_browser
def test_give_box_sends_once_and_stays_on_the_page(run):
    assert run["empty"] == "맡길 일을 쓴다."
    g = run["give"]
    assert (g["posts"], g["path"], g["temp"], g["once"]) == (1, "/issues/7/sessionchat", True, True)
    assert g["pend"] == 1 and "배포 로그 훑어 줘" in g["pendText"] and "띄우는 중" in g["pendText"]
    assert (g["left"], g["url"], g["on"]) == ("", "https://wd.test/issues", True)


@needs_browser
def test_row_leaves_after_the_sheet_entry_is_gone(run):
    r = run["row"]
    assert json.loads(r["from"]) == {"url": "/issues", "name": "이슈"}
    assert r["back"] == {"url": "https://wd.test/issues", "on": False, "state": None}


@needs_browser
def test_desktop_head_button_pop_keys_and_outside(run):
    d = run["desk"]
    # 임시 조수 펼침 표시(`.sx`)가 선 꼴이라 72 가 아니라 96 — 72 이면 이름이 「조··」로 잘린다(판 2 전체 리뷰 Minor 8, 이슈 #20278 로 폭마다 같은 꼴)
    assert (d["w"], d["h"], d["gap"], d["overlap"]) == (96, 38, 8, False) and d["label"] == "조수 — 작업 중 · 대화 고르기"
    assert run["sect"] == {"pop": False, "dot": False, "url": "/issues", "label": None}   # 값 있는 `data-sec` 는 남의 구획
    assert run["win"] == {"open": True, "pressed": "true", "fill": True, "url": "/issues", "key": {"open": False, "pressed": "false"}}
    assert run["pop"] == {"w": 400, "below": True, "rightEdge": 0, "rows": 2}
    assert run["esc"]["gone"] is True and "topsec" in run["esc"]["focus"]
    k = run["key"]
    assert (k["open"], k["first"], k["href"]) == (True, True, "/secretary/7")
    assert k["down"] == "/secretary/9" and k["up"] is True and k["away"] is True


def test_tagged_secretary_talk_is_a_secretary_screen_whatever_the_address():
    """결정 12 — 조수 화면은 주소가 아니라 태그로 가른다. 조수·임시 조수 이슈의 대화(뿌리 `#sessionchat[data-role]`)를 `/issues/<n>/talk`
    로 열어도 누름은 돌아가기이고 단추는 「돌아가기 · <갈 곳>」, 들어온 곳(`wd.sec.from`)은 덮지 않는다. 표지가 없는 보통 이슈 대화는
    연다. 실릴 때 `wd:sec` 를 내 먼저 돈 대화 면 스크립트가 판을 받게 한다."""
    r = _pure("[P.decide(board(), '/issues/9/talk', true), P.decide(board(), '/issues/9/talk', false, true), P.decide(null, '/issues', true)]")
    assert r == [{"back": True}, {"go": "/secretary/7"}, {"back": True}]
    f = _flow("""await run(0); out.b = looks(B); M.from(); out.from = JSON.parse(store['wd.sec.from']); M.press('click');
out.backs = backs; out.went = went.slice();""",
              setup="""say = board({busy: true}); at('/issues/9/talk'); document.referrer = 'https://wd.test/issues';
store['wd.sec.from'] = JSON.stringify({url: '/issues/42', name: '#42'}); SEL['#sessionchat[data-role]'] = function(){ return El('sc talk'); };""")
    assert f["b"]["label"] == "돌아가기 · #42" and f["b"]["on"] is True
    assert f["from"] == {"url": "/issues/42", "name": "#42"}
    assert f["backs"] == 1 and f["went"] == []
    plain = _flow("await run(0); M.press('click'); out.went = went.slice(); out.seen = seen;",
                  setup="say = board(); at('/issues/9/talk'); var seen = []; window.dispatchEvent = function(e){ seen.push(e.type); };")
    assert plain == {"went": ["/secretary/7"], "seen": ["wd:sec"]}


# ── 진짜 대화 면(작업 8 고침 1회차) — 본문 인라인 `sessionchat.js` 가 셸 번들의 `secretary.js` 보다 먼저 도는 실제 차례에서 판을 받는가 ──

_TJS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 800 } };
const b = await chromium.launch();
async function open(o, board){
  const ctx = await b.newContext(o);
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === '/secretary/state') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(board.v) });
    if (u.pathname === '/menu-counts') return route.fulfill({ status: 200, contentType: 'application/json', body: '{"at":1,"n":{}}' });
    if (/\/talk\/flow$/.test(u.pathname)) {
      if (u.searchParams.get('stamp')) return route.fulfill({ status: 304, body: '' });
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.flow });
    }
    if (req.method() !== 'GET') return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    const a = P.assets[u.pathname.replace(/^\/assets\//, '')];        /* 본문에 안 끼운 자산(defer·속성 붙은 것) */
    if (a) return route.fulfill({ status: 200, contentType: a[1], body: Buffer.from(a[0], 'base64') });
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.pages[u.pathname] || '<p>away</p>' });
  });
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(ORIGIN + '/prev');
  return { ctx, page, errs };
}
const SEE = { at: 1, name: '조수', sec: { id: P.sec, word: '쉬는 중', since: null, tail: '', url: '/secretary/' + P.sec }, temps: [], see: 2, full: false, busy: false };
const BUSY = { ...SEE, see: 0, busy: true, sec: { ...SEE.sec, word: '작업 중' },
  temps: [{ id: 99, ask: '로그 훑기', word: '작업 중', since: null, given: '14:47', url: '/secretary/99' }] };
try {
  /* 폰 — 다른 이슈 대화: 서랍 「조수」 줄의 상태 글과 ＋ 의 볼 것 수 */
  { const board = { v: SEE }, { ctx, page, errs } = await open(PHONE, board);
    await page.goto(ORIGIN + P.plain);
    await page.waitForFunction(() => (document.querySelector('.tk-srow .r') || {}).textContent === '볼 것 2', null, { timeout: 5000 }).catch(() => {});
    out.plain = await page.evaluate(() => ({ r: document.querySelector('.tk-srow .r').textContent, cnt: document.querySelector('.tk-pcnt').hidden ? '' : document.querySelector('.tk-pcnt').textContent,
      sec: typeof window.wdSec }));
    board.v = { ...SEE, see: 0, busy: true, sec: { ...SEE.sec, word: '작업 중' } };
    await page.evaluate(() => window.wdSec.ask());
    await page.waitForFunction(() => document.querySelector('.tk-srow .r').textContent === '작업 중', null, { timeout: 5000 }).catch(() => {});
    out.plain.busy = await page.evaluate(() => [document.querySelector('.tk-srow .r').textContent, document.querySelector('.tk-pcnt').hidden]);
    out.plain.errs = errs;
    await ctx.close(); }
  /* 폰 — 조수 대화: 안 끝난 임시 조수가 있으면 서랍 「대화 고르기」와 부제 「임시 조수 1」 */
  { const board = { v: BUSY }, { ctx, page, errs } = await open(PHONE, board);
    await page.goto(ORIGIN + P.secTalk);
    await page.waitForFunction(() => /임시 조수 1/.test((document.querySelector('.tk-subw') || {}).textContent || ''), null, { timeout: 5000 }).catch(() => {});
    out.sec = await page.evaluate(() => ({ pick: !document.querySelector('.tk-srow2 .pk1').hidden, sub: document.querySelector('.tk-subw').textContent, errs: [] }));
    out.sec.errs = errs;
    await ctx.close(); }
  /* 데스크톱 — 조수 이슈를 /issues/<n>/talk 로 열어도 머리 단추는 돌아가기(태그로 가른다, 결정 12) */
  { const board = { v: { ...SEE, see: 0 } }, { ctx, page, errs } = await open(DESK, board);
    await page.goto(ORIGIN + '/issues');                         /* 같은 관제소에서 왔다 */
    await page.goto(ORIGIN + P.secTalk);
    await page.waitForFunction(() => !!window.wdSec && !!window.wdSec.state(), null, { timeout: 5000 }).catch(() => {});
    out.desk = await page.evaluate(() => { const t = document.querySelector('.tk-sec');
      return { label: t.getAttribute('aria-label'), text: t.querySelector('.msr').textContent, tip: t.getAttribute('data-tip'), on: t.classList.contains('on') }; });
    await page.click('.tk-sec');
    await page.waitForURL('**/issues', { timeout: 5000 }).catch(() => {});
    out.desk.url = page.url(); out.desk.errs = errs;
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def talk_run(tmp_path_factory):
    import commits
    import secretary_ledger
    import talkview
    import tracker
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(commits, "discover", lambda i: ([], ""))
        conn = tracker.connect()
        sec = tracker.create(conn, "[조수] 관제소", size="S", tags=secretary_ledger.TAG)
        plain = tracker.create(conn, "보통 이슈", size="S")
        conn.commit()
        _c, flow = talkview.render_flow(conn, plain, sid="", token="t", agents={}, registry=[])
        conn.close()
        pages = {f"/issues/{plain}/talk": inline_assets(talkview.render_page("tok", plain, agents={}, registry=None)[1]),
                 f"/issues/{sec}/talk": inline_assets(talkview.render_page("tok", sec, agents={}, registry=None)[1]),
                 "/issues": inline_assets(ui.page("이슈", "<p>목록</p>", active="/issues"))}
    assets = {}
    for u in re.findall(r'/assets/([^"?)\s]+)', "".join(pages.values())):
        a = ui.shell_asset(u)
        if a:
            assets[u] = [base64.b64encode(a[0]).decode(), a[1]]
    d = tmp_path_factory.mktemp("sec8")
    (d / "p.json").write_text(json.dumps({"pages": pages, "flow": flow, "assets": assets, "sec": sec, "plain": f"/issues/{plain}/talk",
                                          "secTalk": f"/issues/{sec}/talk"}), encoding="utf-8")
    js = d / "talk.mjs"
    js.write_text(_TJS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(d / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_real_talk_page_gets_the_board_although_it_binds_first(talk_run):
    """작업 8 고침 1회차 Critical — 대화 면 인라인 스크립트는 셸 번들보다 먼저 묶인다. `wd:sec` 로 늦게 묶여도 서랍 「조수」 줄의 상태 글·＋ 의
    볼 것 수(다른 이슈 대화), 「대화 고르기」·부제 「임시 조수 1」(조수 대화)이 진짜 브라우저에서 선다."""
    assert talk_run["plain"]["r"] == "볼 것 2" and talk_run["plain"]["cnt"] == "2" and talk_run["plain"]["sec"] == "object"
    assert talk_run["plain"]["busy"] == ["작업 중", True] and talk_run["plain"]["errs"] == []
    assert talk_run["sec"]["pick"] is True and "임시 조수 1" in talk_run["sec"]["sub"] and talk_run["sec"]["errs"] == []


@needs_browser
def test_real_secretary_talk_by_issue_address_goes_back(talk_run):
    """작업 8 고침 1회차 Important — 조수 이슈를 `/issues/<n>/talk` 로 열어도 데스크톱 머리 단추는 제목 앞 「뒤로 — 이슈」(이슈 #20278)이고 누르면 돌아간다."""
    d = talk_run["desk"]
    assert d["label"] == "뒤로 — 이슈" and d["text"] == "chevron_left" and d["tip"].startswith("뒤로 — 이슈") and d["on"] is False
    assert d["url"] == "https://wd.test/issues" and d["errs"] == []


def test_dot_table_is_shared_with_the_window():
    """조수 창(web/secwin.js, 이슈 #20243 작업 8)이 같은 낱말→점 표를 읽는다(secretary_board.DOT 와 같다). 모르는 낱말은 빈 점."""
    import secretary_board
    words = list(secretary_board.DOT)
    got = _pure("[" + ", ".join(json.dumps(w) for w in words) + "].map(P.dot).concat([P.dot('모름')])")
    assert got == [secretary_board.DOT[w] for w in words] + ["mk open"]


def test_slip_takes_a_new_key_when_the_text_is_changed():
    """들어갔는지 모른다(502)·옮긴 글(409) 답은 같은 열쇠로는 다시 눌러도 그대로다. 글을 고쳤으면 다른 부탁이라 새 열쇠, 안 고쳤으면
    같은 열쇠로 묻기만 한다(이슈 #20705). 답을 못 받은 글도 그렇다 — 옛 열쇠로 고친 글을 보내면 앞 글의 답이 와서 고친 글이 지워진다."""
    r = _flow("""
var sent = [], next = null, n = 0;
var g = M.pure.giver(function(p){ sent.push(p.once); return new Promise(function(ok){ next = ok; }); }, function(){ return 'k' + (++n); });
async function press(text, answer){ g.send(text, [], function(){}); next(answer); await flush(); }
var unsure = {status: 502, unsure: true}, moved = {status: 409, moved: true};
await press('할 일', unsure);
await press('할 일\\n', unsure);
await press('다른 일', moved);
await press('다른 일', {status: 0});
await press('다른 일', moved);
await press('셋째 일', {status: 0});
await press('넷째 일', {status: 200});
out.sent = sent;""", setup="say = board();")
    assert r["sent"] == ["k1", "k1", "k2", "k2", "k2", "k3", "k4"]


_MEM = """
var box = {}, heard = {}, sent = [], next = null, n = 0;
global.wdKeep = window.wdKeep = {get: function(k){ return box[k] || null; }, set: function(k, v){ box[k] = {v: v, at: 1}; return true; },
  del: function(k){ delete box[k]; }, on: function(k, f){ heard[k] = f; }};
function open(){ return M.pure.giver(function(p){ sent.push(p.once); return new Promise(function(ok){ next = ok; }); },
                                     function(){ return 'k' + (++n); }, M.pure.slipMem('sec-temp')); }
async function press(g, text, answer){ g.send(text, [], function(){}); if (answer) next(answer); await flush(); }
function why(t){ return M.pure.slipMem('sec-temp').why(t); }
"""


def test_reopened_slip_asks_with_the_former_key_when_the_answer_was_lost():
    """남긴 글(이슈 #20683)을 다시 연 칸에서 누를 때의 열쇠(이슈 #20705) — 답을 못 받았거나 답 전에 떠났으면 앞 열쇠라 두 번 안 간다. 고친 글은
    새 열쇠다. 받아졌으면 남은 것이 없어 똑같은 새 부탁도 새로 간다."""
    r = _flow(_MEM + """
await press(open(), '할 일');                         /* 답 전에 화면을 떠났다 */
out.why = why('할 일');
var g = open();
await press(g, '할 일\\n', {status: 0});
g = open();
await press(g, '할 일', {status: 200});
out.left = Object.keys(box);
await press(open(), '할 일', {status: 0});
await press(open(), '고친 일', {status: 502, error: '못 넣었다'});
out.plain = why('고친 일');
await press(open(), '고친 일', {status: 200});
out.sent = sent;""", setup="say = board();")
    assert r["sent"] == ["k1", "k1", "k1", "k5", "k6", "k6"]
    assert "이미 갔을 수 있다" in r["why"] and "고치면 새로 간다" in r["why"] and r["left"] == [] and r["plain"] == ""


def test_reopened_slip_is_not_refused_for_ever_after_an_unsure_answer():
    """들어갔는지 모른다·옮긴 글이라고 이미 말한 글은 같은 열쇠로는 늘 같은 답이다 — 다시 연 칸은 그 까닭을 보이고, 그래도 누르면 새로 간다."""
    r = _flow(_MEM + """
await press(open(), '할 일', {status: 502, unsure: true});
out.unsure = why('할 일'); out.other = why('다른 일');
await press(open(), '할 일', {status: 409, moved: true});
out.moved = why('할 일');
heard['sec-temp'](null);                              /* 다른 창에서 글을 버렸다 */
out.gone = Object.keys(box);
var g = open();
await press(g, '할 일', {status: 0});
g.fresh();                                            /* 「비우기」 */
out.cleared = Object.keys(box);
await press(g, '할 일', {status: 200});
out.sent = sent;""", setup="say = board();")
    assert r["sent"][0] != r["sent"][1] and r["sent"][2] != r["sent"][3] and len(set(r["sent"])) == 4
    assert "들어갔는지 모른다" in r["unsure"] and "새로 간다" in r["unsure"] and r["other"] == ""
    assert "옮긴 글" in r["moved"] and r["gone"] == [] == r["cleared"]


def test_lost_answer_is_not_called_a_failure():
    """답을 못 받은 것(상태 0, 까닭 없는 5xx)은 「보내지 못했다」가 아니다 — 이미 갔을 수 있다. 앞단이 낸 502 도 다시 연 칸에 같은 말이 선다. 까닭이 적힌 5xx 는
    그 까닭이다."""
    r = _flow(_MEM + """
out.say = [{status: 0}, {status: 502}, {status: 504}, {status: 500, error: '못 보냈다'}, {status: 404}].map(function(x){ return M.pure.outcome(x).err; });
await press(open(), '할 일', {status: 502});
out.why = why('할 일');
await press(open(), '할 일', {status: 200});
out.sent = sent;""", setup="say = board();")
    lost = "답을 못 받았다. 이미 갔을 수 있다. 그대로 다시 누르면 간 글인지부터 보고, 고치면 새로 간다."
    assert r["say"] == [lost, lost, lost, "못 보냈다", "보내지 못했다(404)"] and r["why"] == lost
    assert r["sent"] == ["k1", "k1"]


_TO = _MEM + """
var tos = [];
function to(sec){ return M.pure.giver(function(p){ sent.push(p.once); tos.push(p.to); return new Promise(function(ok){ next = ok; }); },
                                      function(){ return 'k' + (++n); }, M.pure.slipMem('sec-temp'), sec); }
"""


def test_lost_text_is_asked_of_the_secretary_it_went_to():
    """조수가 바뀐 뒤 다시 연 칸 — 답을 잃은 글은 앞 조수에게 같은 열쇠로 묻는다(서버는 이슈와 열쇠로 찾는다). 고친 글과, 앞 조수가 까닭을 적어 거절한 뒤의
    누름은 지금 조수에게 새로 간다. 못 간 것이 분명한 글도 지금 조수다."""
    r = _flow(_TO + """
await press(to(10), '할 일', {status: 0});
out.why = [M.pure.slipMem('sec-temp').why('할 일', 20), M.pure.slipMem('sec-temp').why('할 일', 10)];
var g = to(20);
await press(g, '할 일', {status: 409, error: '닫힌 대화다'});
await press(g, '할 일', {status: 0});
await press(to(30), '고친 일', {status: 500, error: '못 넣었다'});
await press(to(40), '고친 일', {status: 200});
await press(to(10), '셋째', {status: 0});
g = to(20); var got = null;
g.send('셋째', [], function(x){ got = M.pure.outcome(x); }); next({status: 200, state: 'temp'}); await flush();
out.got = got; out.tos = tos; out.sent = sent;""", setup="say = board();")
    assert r["tos"] == [10, 10, 20, 30, 40, 10, 10]
    k = r["sent"]
    assert k[0] == k[1] != k[2] and k[3] != k[4] and k[5] == k[6]
    assert "#10" in r["why"][0] and "#10" not in r["why"][1] and "#10" in r["got"]["fell"]


def test_late_answer_does_not_touch_the_key_of_another_text():
    """앞 칸의 답이 늦게 왔다 — 그새 다시 연 칸에서 보낸 다른 글의 열쇠를 지우거나 덮지 않는다. 그새 지운 글의 열쇠도 되살리지 않는다."""
    r = _flow(_MEM + """
await press(open(), '앞 글'); var late = next;
await press(open(), '뒤 글', {status: 0}); var k = box['sec-temp:once'].v.k;
late({status: 200}); await flush(); out.ok = box['sec-temp:once'] && box['sec-temp:once'].v.k === k;
await press(open(), '앞 글'); late = next;
await press(open(), '뒤 글', {status: 0}); k = box['sec-temp:once'].v.k;
late({status: 0}); await flush(); out.lost = box['sec-temp:once'].v.k === k;
var g = open(); await press(g, '셋째'); late = next; g.fresh(); late({status: 0}); await flush();
out.gone = Object.keys(box); await press(g, '셋째', {status: 200}); out.keys = sent.slice(-2);""", setup="say = board();")
    assert r["ok"] is True and r["lost"] is True and r["gone"] == [] and r["keys"][0] != r["keys"][1]


def test_text_cleared_by_another_window_renews_the_key_of_this_slip():
    """이 창에서 답을 잃은 글을 다른 창이 끝냈다 — 나중에 똑같이 쓴 글은 새 부탁이라 새 열쇠다."""
    r = _flow(_MEM + """
var g = open(); await press(g, '할 일', {status: 0});
heard['sec-temp'](null);
await press(g, '할 일', {status: 200});
out.sent = sent;""", setup="say = board();")
    assert r["sent"][0] != r["sent"][1]


def test_changed_files_are_another_request():
    """글은 같아도 붙인 파일(이름, 크기)이 앞 누름과 다르면 새 열쇠다 — 옛 열쇠면 앞 글의 답만 오고 파일이 버려진다. 파일도 같으면 한 번만 간다. 다시 연 칸은
    파일을 못 되살리니, 빈 채로 누르면 앞 글을 묻는다."""
    r = _flow(_MEM + """
var a = {name: 'a.png', size: 3}, a2 = {name: 'a.png', size: 3}, b = {name: 'a.png', size: 4};
async function put(g, files, answer){ g.send('할 일', files, function(){}); next(answer); await flush(); }
var g = open(); await put(g, [], {status: 0}); await put(g, [a], {status: 0}); await put(g, [a2], {status: 0}); await put(g, [b], {status: 0});
await put(open(), [], {status: 0});
await put(open(), [a], {status: 0});
out.sent = sent;""", setup="say = board();")
    k = r["sent"]
    assert k[0] != k[1] == k[2] != k[3] == k[4] != k[5]


_LATE_BJS = r"""
  const key = (p) => (/name="once"\r\n\r\n([0-9a-f]+)/.exec(p[1]) || [])[1];
  for (const [name, view] of [['desk', DESK], ['phone', PHONE]]) {
    const posts = [], board = { v: { ...BUSY, sec: { ...BUSY.sec, id: 10 } } }, { ctx, page } = await open(view, board, []), hang = [];
    await ctx.route(/\/sessionchat$/, (route) => { posts.push([new URL(route.request().url()).pathname, route.request().postData() || '']); hang.push(route); });
    const ok = (r) => r.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"state":"temp","mid":"m1"}' }).catch(() => {});
    const pick = async () => { await page.evaluate(() => wdSec.pick('click', document.querySelector('[data-sec=""]'))); await page.waitForTimeout(500); };
    const enter = async () => { await page.goto(ORIGIN + '/issues'); await painted(page); await pick(); };
    const look = () => page.evaluate(() => { const w = document.querySelector('[data-sec-why]'); return [document.querySelector('[data-sec-text]').value, w.hidden ? '' : w.textContent, w.scrollWidth <= w.clientWidth]; });
    const press = async () => { await page.click('[data-sec-go]'); await page.waitForTimeout(300); };
    const r = out[name] = {};
    /* 답을 잃고, 조수가 바뀐 뒤 다시 연다 */
    await enter(); await page.fill('[data-sec-text]', '할 일'); await press();
    board.v = BUSY; await enter(); r.other = await look(); await press(); await ok(hang[1]); await page.waitForTimeout(400); r.told = await look();
    r.paths = posts.map((p) => p[0]); r.same = key(posts[0]) === key(posts[1]);
    /* 답이 오기 전에 칸을 닫았다 다시 열어 고친다 — 늦은 답이 고친 글을 안 지운다 */
    await page.fill('[data-sec-text]', '앞 글'); await press();
    await page.click('[data-sec-x]'); await page.waitForTimeout(700); await pick(); await page.fill('[data-sec-text]', '고친 글');
    await ok(hang[2]); await page.waitForTimeout(500); r.late = (await look())[0];
    await enter(); r.kept = (await look())[0];
    /* 안 고쳤으면 늦은 답이 다시 연 칸도 비운다 */
    await press(); await page.click('[data-sec-x]'); await page.waitForTimeout(700); await pick(); r.wait = (await look())[0];
    await ok(hang[3]); await page.waitForTimeout(500); r.done = (await look()).slice(0, 2);
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_reopened_slip_after_the_secretary_changed_or_a_late_answer(tmp_path):
    """다시 연 칸(두 폭) — 조수가 바뀌었어도 답을 잃은 글은 앞 조수에게 묻고 누구에게 가는지 보인다. 앞 칸의 늦은 답은 그새 고친 글을 안 지운다."""
    pages = {"/issues": inline_assets(ui.page("이슈", '<div class="card"><p>목록</p></div>', active="/issues"))}
    (tmp_path / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "late.mjs"
    js.write_text(_BJS.split("try {", 1)[0].replace("__PW__", os.path.join(PW, "index.mjs")) + "try {" + _LATE_BJS, encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    for name, r in json.loads(p.stdout.strip().splitlines()[-1]).items():
        assert r["paths"] == ["/issues/10/sessionchat"] * 2 and r["same"], (name, r)
        assert r["other"][0] == "할 일" and "#10" in r["other"][1] and r["other"][2], (name, r)
        assert r["told"][0] == "" and "#10" in r["told"][1], (name, r)
        assert r["late"] == r["kept"] == r["wait"] == "고친 글" and r["done"] == ["", ""], (name, r)


_KEEP_BJS = r"""
  for (const [name, view] of [['desk', DESK], ['phone', PHONE]]) {
    const posts = [], board = { v: BUSY }, { ctx, page } = await open(view, board, posts);
    const pick = async () => { await page.evaluate(() => wdSec.pick('click', document.querySelector('[data-sec=""]'))); await page.waitForTimeout(400); };
    const box = () => page.evaluate(() => { const t = document.querySelector('[data-sec-text]');
      return t ? [t.value, !!t.form && !!t.form.querySelector('.kp-line')] : null; });
    const go = async () => { await page.goto(ORIGIN + '/issues'); await painted(page); await pick(); };
    const r = out[name] = {};
    await go(); await page.fill('[data-sec-text]', '배포 로그 훑어 줘');
    await go(); r.back = await box();
    board.fail = true; await page.click('[data-sec-go]'); await page.waitForTimeout(700);
    await go(); r.failed = await box();
    await out302(page, true); await page.click('[data-sec-go]'); await page.waitForTimeout(300); r.login = await box(); await out302(page, false);
    board.fail = false; await page.click('[data-sec-go]'); await page.waitForTimeout(700);
    r.left = await box();
    await go(); r.sent = await box();
    r.posts = posts.length;
    await ctx.close(); }
  /* 스크립트 없이도 서는 `/secretary` 고르기 화면의 맡기는 칸 — 스크립트가 있으면 같은 값을 `fetch` 로 낸다 */
  { const posts = [], board = { v: BUSY }, { ctx, page } = await open(DESK, board, posts);
    const box = () => page.evaluate(() => { const t = document.querySelector('.sec-give textarea'); return [t.value, !!document.querySelector('.sec-give .kp-line')]; });
    const go = async () => { await page.goto(ORIGIN + '/secretary-pick'); await page.waitForTimeout(300); };
    const r = out.form = {};
    await go(); await page.fill('.sec-give textarea', '빌드 다시 돌려 줘');
    await go(); r.back = await box();
    board.fail = true; await page.click('.sec-give button[type=submit]'); await page.waitForTimeout(700);
    await go(); r.failed = await box();
    await out302(page, true); await page.click('.sec-give button[type=submit]'); await page.waitForTimeout(300); r.login = await box(); await go();
    board.fail = false; await page.click('.sec-give button[type=submit]'); await page.waitForTimeout(900);
    r.sent = await box();
    await go(); r.after = await box();
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_give_text_survives_leaving_and_goes_only_when_sent(tmp_path):
    """「맡길 일」(이슈 #20683) — 대화 고르기 판·시트의 칸과 `/secretary` 의 칸. 화면을 떠나도 남고, 받아지면 지워지고, 실패하면 남는다."""
    give = secretary_board._give_form("tok", {"sec": {"id": 7}, "busy": True, "full": False})
    pages = {"/issues": inline_assets(ui.page("이슈", '<div class="card"><p>목록</p></div>', active="/issues")),
             "/secretary-pick": inline_assets(ui.page("대화 고르기", give, active="/issues"))}
    (tmp_path / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "keep.mjs"
    js.write_text(_BJS.split("try {", 1)[0].replace("__PW__", os.path.join(PW, "index.mjs")) + "try {" + _KEEP_BJS, encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for name in ("desk", "phone"):
        r = got[name]
        assert r["back"] == ["배포 로그 훑어 줘", True], name
        assert r["failed"] == ["배포 로그 훑어 줘", True] and r["login"] == ["배포 로그 훑어 줘", True], name
        assert r["left"] == ["", False] and r["sent"] == ["", False] and r["posts"] == 2, name
    f = got["form"]
    assert f["back"] == ["빌드 다시 돌려 줘", True] and f["failed"] == ["빌드 다시 돌려 줘", True] and f["login"] == ["빌드 다시 돌려 줘", True]
    assert f["sent"] == ["", False] and f["after"] == ["", False]


_ONCE_BJS = r"""
  const key = (p) => (/name="once"\r\n\r\n([0-9a-f]+)/.exec(p[1]) || [])[1];
  const forms = { slip: ['/issues', '[data-sec-text]', '[data-sec-go]'], form: ['/secretary-pick', '.sec-give textarea', '.sec-give button[type=submit]'] };
  for (const [name, view] of [['desk', DESK], ['phone', PHONE]]) for (const [kind, [url, box, go]] of Object.entries(forms)) {
    const posts = [], board = { v: BUSY }, { ctx, page } = await open(view, board, posts);
    let mode = 'hang';
    await ctx.route(/\/sessionchat$/, async (route) => {
      posts.push(['', route.request().postData() || '']);
      if (mode === 'hang') return;                          /* 답이 안 온다 — 그 사이 화면을 떠난다 */
      if (mode === 'unsure') return route.fulfill({ status: 502, contentType: 'application/json', body: '{"error":"답이 없다","unsure":true}' });
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"state":"temp","mid":"m1"}' });
    });
    const enter = async () => { await page.goto(ORIGIN + url); if (kind === 'slip') { await painted(page); await page.evaluate(() => wdSec.pick('click', document.querySelector('[data-sec=""]'))); } await page.waitForTimeout(400); };
    const look = () => page.evaluate((b) => { const t = document.querySelector(b), w = t.form.querySelector('[data-sec-why]'); return [t.value, w && !w.hidden ? w.textContent : '']; }, box);
    const press = async () => { await page.click(go); await page.waitForTimeout(400); };
    const r = out[name + '-' + kind] = {};
    await enter(); await page.fill(box, '빌드 봐 줘'); await press();
    await enter(); r.lost = await look(); mode = 'unsure'; await press();
    await enter(); r.unsure = await look(); await page.click('.kp-x'); r.cleared = await look();
    await page.fill(box, '빌드 봐 줘'); mode = 'ok'; await press();
    await enter(); r.sent = await look();
    const k = posts.map(key); r.same = k[0] === k[1]; r.fresh = k[2] !== k[1]; r.n = k.length; r.keys = k.every(Boolean);
    r.left = await page.evaluate(() => Object.keys(localStorage).filter((x) => /once/.test(x)));
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_kept_give_text_goes_once_and_is_never_stuck(tmp_path):
    """남긴 「맡길 일」(이슈 #20683)과 보내기 열쇠(이슈 #20705) — 답을 못 받고 떠났다 돌아와 누르면 앞 열쇠라 서버가 한 번만 받는다. 모른다는 답을 받은 글은
    다시 열면 까닭이 서고 새 열쇠다. 「비우기」 뒤 똑같이 쓴 글은 새 부탁이다. 고르기 판과 `/secretary` 의 칸이 같다."""
    give = secretary_board._give_form("tok", {"sec": {"id": 7}, "busy": True, "full": False})
    pages = {"/issues": inline_assets(ui.page("이슈", '<div class="card"><p>목록</p></div>', active="/issues")),
             "/secretary-pick": inline_assets(ui.page("대화 고르기", give, active="/issues"))}
    (tmp_path / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    js = tmp_path / "once.mjs"
    js.write_text(_BJS.split("try {", 1)[0].replace("__PW__", os.path.join(PW, "index.mjs")) + "try {" + _ONCE_BJS, encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    for name, r in json.loads(p.stdout.strip().splitlines()[-1]).items():
        assert r["same"] and r["fresh"] and r["keys"] and r["n"] == 3, (name, r)
        assert r["lost"][0] == r["unsure"][0] == "빌드 봐 줘", name
        assert "이미 갔을 수 있다" in r["lost"][1] and "들어갔는지 모른다" in r["unsure"][1], (name, r)
        assert r["cleared"] == ["", ""] and r["sent"] == ["", ""] and r["left"] == [], (name, r)
