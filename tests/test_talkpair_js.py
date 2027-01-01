"""web/talkpair.js — 대화 흐름 끝의 내 글과 답(이슈 #20883). 앞은 순수 판단(`window.WDTalkPair` 의 decide·spotOf·ago), 뒤는 카드 세우기·걷기·본 것 적기다.
정본은 `specs/2027-01-01-answer-pair-20883-plan.md` 2·2.1절. 진짜 화면의 자리와 손짓은 `tests/live/answer-pair.mjs` 가 잰다.

DOM 은 `test_talkmine_js.py` 의 작은 대역에 자리(`data-gy`·`data-gh` — 흐름 안 위 끝과 높이)와 낱말 고르개(`~=`)를 더한 것이다. `root.scApi` 는 부른 것을 적는
대역이다. node 가 없으면 건너뛴다."""
import json

import pytest

import ui
from test_sessionchat_js import _node
from test_talkmine_js import _DOM

_HEAD = "var window = {};\n" + ui.TALKPAIR_JS + "\nvar M = window.WDTalkPair;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


# ── 순수 판단 ──────────────────────────────────────────────────────────────────────────────────────────────────────

BASE = {"hush": False, "kept": False, "force": False, "seen": False, "mode": "end", "has": True, "hid": True, "near": False, "up": False}


@pytest.mark.parametrize("kw,want", [
    ({}, "card"),                                                   # 안 본 답이 화면 밖이다
    ({"hid": False}, ""),                                           # 답 첫 줄이 보인다
    ({"seen": True}, ""),
    ({"near": True}, "land"),                                       # 답 뒤에 쌓인 것이 절반보다 적다 — 답 자리에서 연다
    ({"near": True, "up": True}, "card"),                           # 이미 섰으면 흐름 상자가 늘어도 남는다
    ({"near": True, "up": True, "hid": False}, ""),                 # 답이 보이게 됐으면 걷는다
    ({"has": False}, "card"),                                       # 답 전 — 내 글이 화면 밖이다
    ({"has": False, "near": True}, "card"),
    ({"mode": "open"}, "land"), ({"mode": "open", "has": False}, ""),
    ({"mode": "off"}, ""), ({"mode": "off", "near": True}, ""),
    ({"kept": True, "seen": True, "mode": "off", "hid": False}, "card"),      # 이 화면에서 폈다
    ({"kept": True, "hush": True}, ""),                             # 다음 글을 보냈다
    ({"force": True, "seen": True, "mode": "off"}, "card"),         # 그 답의 링크로 왔다 — 어느 값이든 산다
    ({"force": True, "seen": True, "near": True}, "land"),
    ({"force": True, "has": False, "hid": False}, ""),
])
def test_decide(kw, want):
    assert _js(f"M.decide({json.dumps({**BASE, **kw})})") == want


@pytest.mark.parametrize("kw,want", [
    ({}, "me"), ({"between": True}, "ans"), ({"far": True}, "ans"),
    ({"to": "ask", "between": True}, "me"), ({"to": "ans"}, "ans"),
    ({"ans": False}, "me"), ({"ans": False, "to": "ans"}, "me"),    # 답이 아직이거나 안 불러온 앞 회차에 있다
    ({"me": False}, "ans"), ({"me": False, "to": "ask"}, ""), ({"me": False, "ans": False}, ""),
])
def test_spot_of(kw, want):
    assert _js("M.spotOf(" + json.dumps({"me": True, "ans": True, "between": False, "far": False, "to": "", **kw}) + ")") == want


def test_ago_reads_like_a_person_says_it():
    s = [0, 1, 59, 60, 185, 3599, 3600, 3660, 86399, 86400, 200000]
    assert _js(f"{s}.map(function(x){{ return M.ago(x * 1000); }})") == [
        "1초", "1초", "59초", "1분", "3분", "59분", "1시간", "1시간 1분", "23시간 59분", "1일", "2일"]


# ── 화면에 붙이기 ──────────────────────────────────────────────────────────────────────────────────────────────────────

_EXT = r"""
var match0 = match1;
match1 = function(n, s){
  if (s.indexOf(',') >= 0) return s.split(',').some(function(x){ return match1(n, x.trim()); });
  if (/^\S+ \S/.test(s)) return false;                       /* 후손 고르개(보내는 중 말풍선·결정 카드) — 이 대역에는 없다 */
  var m = /^\[([\w-]+)~="(.*)"\]$/.exec(s);
  return m ? (n.getAttribute(m[1]) || '').split(' ').indexOf(m[2]) >= 0 : match0(n, s);
};
function gone(n){ for (var x = n; x; x = x.parentNode) { if (x.hidden) return true; if (x === env.root) return false; } return true; }
N.prototype.getClientRects = function(){ return gone(this) ? [] : [1]; };
N.prototype.replaceChild = function(a, b){ var i = this.children.indexOf(b); this.children[i] = a; a.parentNode = this; b.parentNode = null; };
Object.defineProperty(N.prototype, 'nextSibling', {get: function(){ var c = this.parentNode.children; return c[c.indexOf(this) + 1] || null; }});
Object.defineProperty(N.prototype, 'nextElementSibling', {get: function(){ return this.nextSibling; }});
Object.defineProperty(N.prototype, 'offsetHeight', {get: function(){ return this.getBoundingClientRect().height; }});
/* 자리 — 흐름 상자는 위 0. 조각은 높이 env.H, 카드 그릇은 그 아래(카드가 서면 150) */
function cardH(){ var b = env.body.querySelector('.tk-pairbox'); return b && b.firstElementChild ? 150 : 0; }
N.prototype.getBoundingClientRect = function(){
  var t = -env.body.scrollTop, h;
  if (this === env.body) return {top: 0, bottom: env.h, height: env.h, left: 0, right: 400, width: 400};
  if (this.classList.contains('sc-frag')) h = env.H;
  else if (this.classList.contains('tk-pairbox') || this.classList.contains('ap')) { t += env.H; h = cardH(); }
  else { t += +(this.getAttribute('data-gy') || 0); h = +(this.getAttribute('data-gh') || 0); }
  return {top: t, bottom: t + h, height: h, left: 0, right: 400, width: 400};
};
function row(k, y, h, a){ return '<div class="ln ' + (/^m:/.test(k) ? 'mine' : 'say') + '" data-k="' + k + '" data-gy="' + y + '" data-gh="' + h + '"' + (a || '') + '></div>'; }
/* 조각 하나 — o: key·mids·seen·k·h(카드 지문)·go(머리 단추가 하는 일, 펼 답이 없으면 place)·rows·H */
function html(o){
  env.H = o.H;
  return '<div class="sc-log">' + o.rows + '</div><div class="tk-pairx" data-key="' + o.key + '" data-mids="' + (o.mids || 'q') + '" data-seen="' + (o.seen ? 1 : 0) + '" data-asked="0">'
    + '<div class="ap" data-k="' + (o.k || 'ap:q') + '" data-h="' + (o.h || 'h1') + '" data-open="false"><button class="ap-go" data-ap="' + (o.go || 'toggle') + '">내 글</button>'
    + '<button class="ap-x" data-ap="close">x</button><button class="ap-pl" data-ap="place">자리</button><div class="ap-full">전문</div></div></div>';
}
/* 답 뒤에 글이 쌓인 흐름 — 내 글 100, 답 200~500, 그 뒤 `tail` */
function buried(o){ o = Object.assign({key: 'ans:a1', tail: 1500}, o || {}); var r = row('m:q', 100, 80) + row('a1', 200, 300, ' data-ans="q"');
  for (var i = 0; i < 3; i++) r += row('w' + i, 500 + i * o.tail / 3, o.tail / 3);
  return Object.assign({rows: r, H: 500 + o.tail}, o); }
var posts = [], calls = [];
function talk(o){
  env.phone = true; env.h = 600;                             /* 움직임을 줄인 화면으로 친다 — 걷기가 그 자리에서 끝난다 */
  var w = new N('div'); w.innerHTML = '<div id="sessionchat" class="sc talk" data-flow="/x/issues/7/talk/flow"' + (o && o.mode ? ' data-pair="' + o.mode + '"' : '') + '><div class="sc-body"></div></div>';
  var r = env.root = w.firstElementChild, b = env.body = r.querySelector('.sc-body');
  r.isConnected = true;
  Object.defineProperty(b, 'clientHeight', {get: function(){ return env.h; }});
  Object.defineProperty(b, 'scrollHeight', {get: function(){ return env.H + cardH(); }});
  var gap = function(){ return b.scrollHeight - b.scrollTop - b.clientHeight; };
  env.ans = o && o.ans || [];
  r.scApi = {body: b, atEnd: function(){ return gap() <= 8; }, toEnd: function(){ calls.push('end'); b.scrollTop += gap(); }, pends: function(){ return env.pends || []; }, shown: function(){ return true; },
    toLine: function(el, off){ calls.push(['line', el.getAttribute('data-k'), off]); b.scrollTop += el.getBoundingClientRect().top - off; return true; },
    below: function(n){ calls.push(['below', n]); }, flow: function(){}, write: function(){ return null; },
    post: function(u, d){ posts.push([u, d.mid, d.key]); return Promise.resolve({status: env.ans.length ? env.ans.shift() : 200}); }};
  r.tkMine = {state: {on: false}, visit: function(mid){ calls.push(['visit', mid]); }, first: function(){ calls.push('first'); }};
  return r;
}
/* `sessionchat.js` `paint` 와 같은 차례 — pin, 조각 갈기, place, 자리 잡기, arrive */
function paint(o){
  var P = env.root.tkPair, b = env.body, f = b.querySelector('.sc-frag'), first = !f, low = !first && env.root.scApi.atEnd(), pin = !first && P ? P.pin() : null;
  if (!f) { f = new N('div'); f.setAttribute('class', 'sc-frag'); b.appendChild(f); }
  f.innerHTML = html(o);
  if (!P) return;
  P.place(f, low);
  if (!(pin && pin()) && (first || low)) env.root.scApi.toEnd();
  P.arrive(first ? env.root.scApi.atEnd() : !pin && low, first);
}
function up(){ var c = env.body.querySelector('.tk-pairbox'); return !!c && !!c.firstElementChild; }
function opened(){ return up() && env.body.querySelector('.tk-pairbox').firstElementChild.getAttribute('data-open') === 'true'; }
function hit(a){ return fire(env.body.querySelector('.tk-pairbox').querySelector('[data-ap=' + a + ']'), 'click', {}); }
/* 짧은 타이머(걷기)는 그대로, 긴 것(3초·1초)은 시험이 부른다 */
var late = [], setTimeout0 = require('timers').setTimeout;      /* 아래 선언이 전역의 것을 가린다 */
function setTimeout(f, ms){ if (ms >= 1000) { late.push(f); return late.length; } return setTimeout0(f, ms); }
function clearTimeout(i){ if (i) late[i - 1] = null; }
function pass(){ var l = late.slice(); late.length = 0; l.forEach(function(f){ if (f) f(); }); }
"""


def _run(scenario, bind=True):
    return _node("var window = {};\n" + _DOM + _EXT + ui.TALKPAIR_JS + "\n(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); process.exit(0); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


_BIND = "window.WDTalkPair.bind(r);"


def test_buried_answer_stands_whole_at_the_end_and_opening_is_seen_once():
    """쌓인 답은 카드로 서고 맨 아래에 붙는다. 편 것, 다시 편 것, × 가 겹쳐도 답 하나에 한 번만 적는다."""
    r = _run(f"""var r = talk(); {_BIND} paint(buried());
      var o = {{up: up(), open: opened(), end: r.scApi.atEnd(), posts: posts.length}};
      hit('toggle'); o.opened = opened(); o.line = calls[calls.length - 1];
      hit('toggle'); o.folded = [up(), opened()]; hit('toggle'); await flush(); paint(buried({{seen: 1}})); hit('close'); await flush();
      o.left = up(); o.all = posts; return o;""")
    assert r["up"] and not r["open"] and r["end"] and r["posts"] == 0
    assert r["opened"] and r["line"] == ["line", "ap:q", 8] and r["folded"] == [True, False]
    assert r["left"] is False and r["all"] == [["/x/issues/7/talk/pair-seen", "q", "ans:a1"]]


@pytest.mark.parametrize("status,again", [(0, 2), (503, 2), (200, 1), (404, 1), (400, 1)])
def test_failed_seen_post_goes_again_with_the_next_fragment(status, again):
    """못 닿았으면 다음 조각에서 다시 적는다. 서버가 받아 거절한 것(404·400)은 되풀이하지 않는다."""
    r = _run(f"""var r = talk({{ans: [{status}]}}); {_BIND} paint(buried()); hit('toggle'); await flush();
      var one = posts.length; paint(buried()); await flush(); paint(buried()); await flush(); return [one, posts.length, opened()];""")
    assert r == [1, again, True]


def test_seen_elsewhere_removes_the_folded_one_and_keeps_the_open_one():
    r = _run(f"""var r = talk(); {_BIND} paint(buried()); paint(buried({{seen: 1}})); var folded = up();
      r = talk(); {_BIND} paint(buried()); hit('toggle'); paint(buried({{seen: 1}})); var open = opened();
      paint(buried({{seen: 1, h: 'h2'}}));                                   /* 지문이 갈려 새 노드가 와도 편 채다 */
      return [folded, open, opened()];""")
    assert r == [False, True, True]


def test_reading_three_seconds_counts_as_seen():
    """답 첫 줄이 보인 채 3초가 지나면 본 것이다 — 그 앞에 화면 밖으로 나가면 아니다."""
    r = _run(f"""var r = talk(); {_BIND} paint(buried({{tail: 90}})); var a = up(); pass(); await flush(); var n = posts.length;
      posts.length = 0; r = talk(); {_BIND} paint(buried({{tail: 90}})); env.body.scrollTop = 5000; fire(env.body, 'scroll', {{}}); pass(); await flush();
      return [a, n, posts.length];""")
    assert r == [False, 1, 0]


def test_near_answer_lands_once_and_says_what_is_below():
    """답 뒤에 쌓인 것이 적으면 카드 대신 내 글이 위 끝 16px 에 온다 — 답마다 한 번, 맨 아래를 보고 있을 때만."""
    r = _run(f"""var r = talk(); {_BIND} env.h = 300; paint(buried({{tail: 90}}));
      var o = {{up: up(), calls: calls.filter(function(c){{ return c !== 'end'; }})}}; calls.length = 0;
      env.body.scrollTop = env.body.scrollHeight - 300; paint(buried({{tail: 120}})); o.twice = calls.filter(function(c){{ return c[0] === 'line'; }}).length;
      return o;""")
    assert r == {"up": False, "calls": [["line", "m:q", 16], ["below", 3]], "twice": 0}


def test_growing_view_keeps_the_standing_card():
    """자판이 내려가 흐름 상자가 늘면 「답 뒤에 쌓인 것」이 절반보다 적어진다 — 답이 여전히 화면 밖이면 카드를 걷지 않는다."""
    r = _run(f"""var r = talk(); {_BIND} env.h = 300; paint(buried({{tail: 240}})); var a = up();
      env.h = 420; r.scApi.toEnd(); paint(buried({{tail: 240}})); return [a, up()];""")
    assert r == [True, True]


def test_sending_the_next_message_removes_it_even_when_open():
    r = _run(f"""var r = talk(); {_BIND} paint(buried()); hit('toggle'); env.pends = [{{}}]; r.tkPair.sent(); var a = up(); paint(buried()); return [a, up()];""")
    assert r == [False, False]


@pytest.mark.parametrize("mode,want", [("off", [False, True]), ("open", [False, True]), ("end", [True, True])])
def test_link_opens_the_answer_under_every_setting(mode, want):
    """주소 `#a-<mid>` 는 `talk.pair` 가 무엇이든, 이미 본 것이어도 편 채로 세운다. 마지막 내 글이 아니면 거짓이다."""
    r = _run(f"""var r = talk({{mode: '{mode}'}}); {_BIND} paint(buried()); var a = up(); paint(buried({{seen: 1}}));
      var other = r.tkPair.open('zz'), ok = r.tkPair.open('q'); return [a, opened(), ok, other];""")
    assert r == [*want, True, False]


@pytest.mark.parametrize("touch,want", [("", True), ("doc.ls.wheel.forEach(function(f){ f({}); });", False)])
def test_link_before_the_answer_opens_it_when_it_comes(touch, want):
    """답 알림은 대개 답보다 먼저 온다 — 기다리는 중에 온 링크는 답이 오면 편다. 그사이 사람이 굴렸으면 그 사람의 자리다."""
    r = _run(f"""var r = talk(); {_BIND} paint(buried({{key: 'wait:', h: 'h0', go: 'place'}})); r.tkPair.open('q'); {touch} paint(buried()); return [up(), opened()];""")
    assert r == [True, want]


def test_fragment_drawn_before_the_script_still_ends_at_the_bottom():
    """첫 조각이 이 스크립트보다 먼저 그려졌다 — 카드만큼 길어진 뒤 맨 아래로 내리고, 놓친 주소 조각 도착(`tkMine.first`)도 부른다."""
    r = _run(f"""var r = talk(); paint(buried()); r.scApi.toEnd(); calls.length = 0; {_BIND} return [up(), r.scApi.atEnd(), calls];""")
    assert r == [True, True, ["end", "first"]]
