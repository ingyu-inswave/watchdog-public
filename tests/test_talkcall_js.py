"""web/talkcall.js — 대화 면의 통화(이슈 #20871). 앞은 순수 판단(`window.WDTalkCall`), 뒤는 작은 DOM(`test_sentact_js._EXT`)에 가짜 `wdCall` 을 물린 화면이다.
진짜 브라우저의 한 바퀴는 사본 콘솔에서 따로 잰다. node 가 없으면 건너뛴다."""
import json

import pytest

import ui
from test_sentact_js import _EXT
from test_sessionchat_js import _node


def _js(expr):
    return _node("var window = {}; var document = {};\n" + ui.TALKCALL_JS + f"\nvar V = window.WDTalkCall;\nconsole.log(JSON.stringify({expr}));")


# ── 순수 판단 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("st, o, want", [
    ({"s": "dial"}, {}, ("dial", "거는 중", "세션 현황을 읽는다")),
    ({"s": "listen", "n_hand": 1}, {}, ("listen", "듣는 중", "2:14 · 맡긴 일 1")),
    ({"s": "think"}, {}, ("think", "생각하는 중", "2:14")),
    ({"s": "speak"}, {}, ("speak", "대답하는 중", "말하거나 누르면 멎는다")),
    ({"s": "speak"}, {"tap": True}, ("speak", "대답하는 중", "누르면 멎는다")),
    ({"s": "speak", "muted": True}, {}, ("speak", "대답하는 중", "누르면 멎는다")),       # 음소거면 말로는 못 멈춘다
    ({"s": "listen", "muted": True}, {}, ("mute", "음소거", "내 말이 안 들린다")),
    ({"s": "relink", "muted": True}, {}, ("relink", "다시 잇는 중", "0:06째 · 맡긴 일은 계속")),
    ({"s": "paused", "n_hand": 2}, {}, ("paused", "통화가 멎었다", "0:06째 · 맡긴 일 2")),
    ({"s": "paused", "by": "hidden"}, {}, ("paused", "통화가 멎었다", "화면이 가려져서 · 0:06째")),
])
def test_the_row_says_what_the_call_is_doing(st, o, want):
    f = _js(f"V.face(Object.assign({{t0: 1000, n_hand: 0}}, {json.dumps(st)}), Object.assign({{now: 135000, since: 129000}}, {json.dumps(o)}))")
    assert (f["k"], f["word"], f["sub"]) == want


@pytest.mark.parametrize("st, o, want", [
    ({}, {}, ("quiet", "듣는 중", "2:14")),
    ({}, {"noise": True}, ("noise", "듣는 중", "소음만 들린다")),
    ({"voice": True, "voice_at": 132000}, {"phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),
    ({"voice": True, "voice_at": 132000, "n_hand": 1}, {}, ("voice", "말이 들린다", "2:14 · 맡긴 일 1")),              # 데스크톱은 단추에 이름이 있어 시간을 둔다
    ({"voice": True, "voice_at": 131000}, {"phone": True, "noise": True}, ("stuck", "말이 들린다", "글이 안 나온다")),
    ({"voice": True, "voice_at": 100000}, {"since": 134000, "phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),    # 대답 중에 켜진 말소리의 4초는 듣기 시작한 때부터 센다
    ({"voice": True, "voice_at": 100000, "words": True}, {"phone": True}, ("words", "받아쓰는 중", "누르면 보낸다")),
    ({"miss": 1, "miss_at": 132000}, {}, ("miss", "못 들었다", "한 번 더 말한다")),
    ({"miss": 2, "miss_at": 132000}, {}, ("miss2", "못 들었다", "글로 써도 된다")),
    ({"miss": 1, "miss_at": 131000}, {}, ("quiet", "듣는 중", "2:14")),                                                  # 4초 서고 비킨다
    ({"miss": 1, "miss_at": 134000, "voice": True, "voice_at": 134500}, {"phone": True}, ("miss", "못 들었다", "한 번 더 말한다")),
    ({"miss": 1, "miss_at": 133500, "voice": True, "voice_at": 134000}, {"phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),      # 다시 말하면 1.5초 뒤 비킨다
    ({"nosay_at": 134000}, {}, ("none", "듣는 중", "아직 말이 없다")),
    ({"nosay_at": 133000}, {}, ("quiet", "듣는 중", "2:14")),
])
def test_the_cell_says_whether_it_hears_me(st, o, want):
    f = _js(f"V.face(Object.assign({{s: 'listen', t0: 1000, n_hand: 0}}, {json.dumps(st)}), Object.assign({{now: 135000, since: 120000}}, {json.dumps(o)}))")
    assert (f["e"], f["word"], f["sub"]) == want
    assert f["k"] == "listen" and f["say"] == ("못 들었다" if "miss" in want[0] else "듣는 중"), "말소리와 소음이 오갈 때마다 읽으면 통화를 덮는다"
    assert (f["icon"], f["tone"]) == (("warning", "warn") if "miss" in want[0] else ("", ""))


def test_noise_needs_a_second_and_a_half_and_survives_short_dips():
    x = _js("""(function(){ function run(l){ var m = {}, t = 1000; return l.map(function(v){ t += 120; return V.hum(m, v, t); }); }
      var on = [], dip = [], off = [], i; for (i = 0; i < 16; i++) { on.push(.4); dip.push(i % 5 === 4 ? 0 : .4); off.push(i % 10 > 4 ? 0 : .4); }
      return [run(on).indexOf(true), run(dip)[15], run(off).indexOf(true), run([0, 0, 0]).indexOf(true)]; })()""")
    assert x == [13, True, -1, -1]


def test_each_trouble_names_the_next_step():
    x = _js("""[V.trouble({err: 'mic'}, {app: true}), V.trouble({err: 'mic'}, {}), V.trouble({err: 'lost', n_hand: 1}, {linked: true}), V.trouble({err: 'lost'}, {linked: false}),
      V.trouble({err: 'engine', why: '통화 엔진이 아직 안 깔렸어요'}, {voice: true}), V.trouble({err: 'engine'}, {}),
      V.trouble({err: 'busy', other: {device: '데스크톱', iid: 20870, secs: 134}}, {phone: true}), V.trouble({err: 'other', why: '다른 이슈로 통화를 옮겼어요'}, {}), V.trouble({err: ''}, {})]""")
    assert "앱 권한" in x[0]["s"] and "주소 줄" in x[1]["s"] and x[0]["act"] == "again"
    assert x[2]["s"] == "30초 동안 다시 잇지 못했다. 맡긴 일 1건은 계속된다" and x[3]["s"] == "관제소에 닿지 못했다."
    assert (x[4]["act"], x[4]["s"]) == ("voice", "통화 엔진이 아직 안 깔렸어요. 차례로 주고받는 음성 대화는 된다") and x[5]["act"] == "again"      # 물러설 자리가 없으면 권하지 않는다
    assert (x[6]["b"], x[6]["s"], x[6]["name"], x[6]["act"]) == ("데스크톱에서 통화 중이다", "2:14째 · #20870", "이 폰으로 옮기기", "take")
    assert x[7]["s"] == "다른 이슈로 통화를 옮겼어요." and x[7]["name"] == "이 컴퓨터로 옮기기" and x[8] is None


def test_a_line_is_escaped_and_shows_what_was_not_heard():
    x = _js("""(function(){ var hm = function(){ return 'T'; }; return [
      V.said({who: 'me', text: '<b>', done: false}, true, hm), V.said({who: 'me', line: 3, text: 'a', done: true, hand: 'hold'}, true, hm), V.said({who: 'me', line: 3, text: 'a', done: true, hand: 'hold'}, false, hm),
      V.said({who: 'me', text: 'a', done: true, hand: 'failed', why: '<x>'}, true, hm), V.said({who: 'call', text: '하나. 둘.', said: 3}, true, hm), V.said({who: 'call', text: '하나. 둘.', said: 3}, false, hm),
      V.said({who: 'call', text: '하나.', upto: 1}, false, hm), V.said({who: 'call', text: '하나.', upto: 0}, false, hm), V.said({who: 'call', text: '하나.', upto: 3}, false, hm)]; })()""")
    assert "&#60;b&#62;" in x[0] and "받아쓰는 중" in x[0]
    assert 'data-cl="drop" data-line="3"' in x[1] and "data-cl" not in x[2] and "못 맡겼다" in x[2]
    assert "&#60;x&#62; · T" in x[3]
    assert '하나.<span class="rest"> 둘.</span>' in x[4] and "cut" not in x[4] and "rest" not in x[5]
    assert "여기까지 말하고 멎었다" in x[6] and "말하기 전에 멎었다" in x[7] and "cut" not in x[8]


@pytest.mark.parametrize("rows, lines, want", [
    ([[10], [20], [30]], [[15], [25], [40]], [1, 2, 3]),
    ([[10], [0], [30]], [[20]], [2]),                                       # 때가 없는 줄은 건너뛴다
    ([[10], [20, "9"], [30]], [[12], [20, "9"], [21]], [1, -1, 2]),         # 맡긴 말은 그 말풍선이 대신한다
    ([[10], [20, "9"], [30]], [[25], [26, "9"], [15]], [1, -1, 2]),         # 시계가 어긋나도 말의 차례는 지킨다
    ([], [[1], [2]], [0, 0]),
])
def test_live_lines_take_their_turn_between_server_rows(rows, lines, want):
    conv = lambda l: json.dumps([{"at": x[0], "mid": x[1] if len(x) > 1 else None} for x in l])
    assert _js(f"V.seats({conv(rows)}, {conv(lines)})") == want


def test_keys():
    x = _js("""[[{altKey: true, shiftKey: true, code: 'KeyC'}, false], [{altKey: true, code: 'KeyM'}, false], [{altKey: true, code: 'KeyM', key: 'ㅡ'}, true], [{altKey: true, ctrlKey: true, code: 'KeyM'}, true],
      [{key: 'Escape'}, true, true], [{key: 'Escape'}, true, false], [{altKey: true, code: 'KeyV'}, true], [{altKey: true, code: 'KeyV'}, false],
      [{altKey: true, code: 'Enter'}, true], [{altKey: true, code: 'NumpadEnter'}, true], [{altKey: true, code: 'Enter'}, false], [{altKey: true, shiftKey: true, code: 'Enter'}, true],
      [{ctrlKey: true, altKey: true, code: 'Enter'}, true], [{code: 'Enter'}, true]].map(function(a){ return V.keyOf(a[0], a[1], a[2]); })""")
    assert x == ["toggle", "", "mute", "", "stop", "", "voice", "", "send", "send", "", "", "", ""]


# ── 화면에 붙인 것 ────────────────────────────────────────────────────────
_PAGE = r"""
var LV = 0, opts = null, skew = 0, realNow = Date.now; Date.now = function(){ return realNow() + skew; };          /* `skew` 를 밀어 시간을 보낸다 */
var notes = [], log = [], fns = [], can = true, off = false, R, recCur = null, busy = false, store = {}, tabs = {};
function kv(o){ return {getItem: function(k){ return k in o ? o[k] : null; }, setItem: function(k, v){ o[k] = String(v); }}; }
window.localStorage = kv(store); window.sessionStorage = kv(tabs); window.innerWidth = 1280; window.addEventListener = function(){};
var CALL = {on: false, s: 'off', muted: false, iid: null, t0: 0, n_hand: 0, err: '', why: '', other: null, lines: []};
var W = {can: function(){ return can; }, state: function(){ return CALL; }, on: function(f){ fns.push(f); }, off: function(){}, level: function(){ return LV; },
  start: function(i, l, t, o){ log.push(['start', i, l, t]); opts = o; }, end: function(){ log.push(['end']); }, mute: function(b){ log.push(['mute', b]); set({muted: b}); }, act: function(n, f){ log.push([n, f || null]); }};
window.WDCallTop = function(){ return W; };
function set(o){ Object.assign(CALL, o); fns.forEach(function(f){ f(CALL); }); }
doc.querySelector = function(s){ return doc.body.querySelector(s); };
doc.getElementById = function(id){ return doc.body.querySelector('#' + id); };
function vis(s){ var e = q(s); return !!e && !e.hidden; }
function press(s){ fire(q(s), 'click', {detail: 0}); }
function rows(h){ q('.sc-log').innerHTML = h; }
function order(){ return q('.sc-log').children.map(function(n){ return n.getAttribute('data-k') || (n.className.indexOf('cstart') >= 0 ? 'start' : n.querySelector('.tx').textContent); }); }
var top = new N('div'); doc.body.appendChild(top);
top.innerHTML = '<div id="sessionchat" class="talk" data-iid="7" data-call="1" data-cbarge="voice" data-cname="보미" data-cmiss="text"><div class="sc-body"><div class="sc-frag"><div class="sc-log"></div></div></div>'
  + '<div class="tk-cerr" hidden></div><div class="tk-crule" hidden><button class="btn" data-cl="rule">알겠다</button></div><div class="tk-call" aria-label="통화" hidden></div>'
  + '<form class="sc-form"><textarea></textarea><button class="tk-callb" data-act="call" hidden>c</button><button class="tk-mic" data-act="voice">m</button></form></div>';
R = top.firstElementChild;
R.scApi = {body: q('.sc-body'), write: function(){ return off ? null : q('textarea'); }, refresh: function(){ log.push(['refresh']); }};
R.tkMenu = {note: function(n){ notes.push(n.t); }};
R.tkRec = {state: {cur: null}, busy: function(){ return busy; }, others: function(){ log.push(['others']); }, usable: function(){ return true; }};
R.setAttribute('data-cname', '보미<');
eval(SRC);
"""


def _run(body):
    return _node("var window = {}; var SRC = " + json.dumps(ui.TALKCALL_JS) + ";\n" + _EXT + _PAGE + "(async function(){ var out = {};\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_the_button_shows_only_when_a_call_can_be_made():
    got = _run("out.a = vis('.tk-callb'); off = true; fire(R, 'tk:frag'); out.locked = vis('.tk-callb'); off = false; can = false; fire(R, 'tk:frag'); out.cannot = vis('.tk-callb');"
               "can = true; fire(R, 'tk:frag'); press('.tk-callb'); out.log = log.slice(); busy = true; press('.tk-callb'); out.n = log.length;"
               "set({on: true, s: 'listen', iid: '8'}); out.elsewhere = [vis('.tk-callb'), vis('.tk-call')]; set({iid: '7'}); out.here = [vis('.tk-callb'), vis('.tk-call')];")
    assert (got["a"], got["locked"], got["cannot"]) == (True, False, False)
    assert got["log"] == [["others"], ["start", "7", "#7", False]] and got["n"] == 2, "녹음 중이면 걸지 않는다"
    assert got["elsewhere"] == [True, False] and got["here"] == [False, True]


def test_the_row_presses_and_the_first_time_rule():
    got = _run("set({on: true, s: 'dial', iid: '7', t0: 1}); out.dial = [vis('.tk-crule'), q('.cend').textContent]; set({s: 'speak'}); out.speak = [q('.cend').textContent, q('.chush').hidden];"
               "press('.chush'); out.guard = log.length; skew += 401; press('.chush'); press('[data-cl=mute]'); out.muted = q('[data-cl=mute]').getAttribute('aria-pressed'); press('[data-act=voice]'); press('[data-cl=rule]'); out.rule = [vis('.tk-crule'), store['talk:crule']];"
               "set({s: 'paused'}); out.paused = [!!q('[data-cl=mute]'), !!q('[data-cl=resume]')]; press('.cend'); out.log = log; out.notes = notes;")
    assert got["dial"][0] is True and got["dial"][1].endswith("그만") and got["speak"][0].endswith("끝내기") and got["speak"][1] is False
    assert got["guard"] == 0, "뜻이 막 바뀐 칸은 누름을 먹는다"
    assert got["muted"] == "true" and got["rule"] == [False, "1"] and got["paused"] == [False, True]
    assert got["log"] == [["stop", None], ["mute", True], ["end"]] and got["notes"] == ["통화 중이다. 끝낸 뒤에 쓸 수 있다"]


def test_the_middle_cell_is_one_button_through_every_state():
    got = _run("""function look(){ var b = q('.chush'); return [b.getAttribute('data-cl'), b.hidden, b.getAttribute('aria-label'), q('.tk-call').getAttribute('data-e'), q('.cw>b').textContent, q('[role=status]').textContent]; }
      set({on: true, s: 'listen', iid: '7', t0: Date.now()}); var node = q('.chush'); out.quiet = look(); set({voice: true, voice_at: Date.now()}); out.voice = look(); set({words: true}); out.words = look();
      node.focus(); set({s: 'think'}); out.think = look(); out.kept = doc.activeElement === node; out.off = node.getAttribute('aria-disabled'); skew += 500; press('.chush'); out.none = log.length;
      set({s: 'speak'}); out.speak = look(); set({s: 'listen', voice: false, words: false, miss: 1, miss_at: Date.now()}); out.miss = look(); out.same = q('.chush') === node && doc.activeElement === node;
      press('.chush'); out.early = log.length; skew += 401; press('.chush'); out.log = log.slice(); doc.activeElement = doc.body; set({s: 'think'}); out.gone = q('.chush').hidden;
      out.name = q('.tk-call').getAttribute('aria-label'); out.start = order(); out.html = q('.cstart').innerHTML;""")
    assert got["quiet"] == ["send", False, "지금 보내기", "quiet", "듣는 중", "듣는 중"]
    assert got["voice"][3:] == ["voice", "말이 들린다", "듣는 중"] and got["words"][3:] == ["words", "받아쓰는 중", "듣는 중"]
    assert got["think"][:3] == ["", False, "생각하는 중"] and got["kept"] and got["off"] == "true" and got["none"] == 0, "초점을 쥔 칸은 뜻이 없어도 안 사라진다"
    assert got["speak"][:3] == ["stop", False, "대답하는 중 — 누르면 멎는다"] and got["miss"][3:] == ["miss", "못 들었다", "못 들었다"]
    assert got["same"] and got["early"] == 0 and got["log"] == [["send", None]] and got["gone"]
    assert got["name"] == "통화 · 보미<" and "통화 시작 · 보미&amp;#60;" in got["html"], "이름은 글자로만 선다"


def test_alt_enter_sends_from_the_text_box_only_while_listening():
    got = _run("""function key(o){ return fire(q('textarea'), 'keydown', Object.assign({altKey: true, code: 'Enter', key: 'Enter'}, o)).defaultPrevented; }
      out.off = key(); set({on: true, s: 'listen', iid: '7'}); out.on = key(); out.rep = key({repeat: true}); set({s: 'think'}); out.think = key(); set({s: 'listen', muted: true}); out.muted = key(); out.log = log;
      out.held = fire(q('.chush'), 'keydown', {key: 'Enter', code: 'Enter', repeat: true}).defaultPrevented;""")
    assert got == {"off": False, "on": True, "rep": True, "think": True, "muted": True, "log": [["send", None]], "held": True}


def test_the_miss_setting_goes_with_the_dial():
    assert _run("press('.tk-callb'); out.o = opts;")["o"] == {"miss": "text"}


def test_live_lines_stand_in_the_flow_until_the_server_folds_them():
    got = _run("""rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="b" data-at="50"></div>');
      set({on: true, s: 'listen', iid: '7', t0: 20, lines: [{line: 1, who: 'me', text: '해 줘', done: true, at: 30}, {line: 2, who: 'call', text: '맡길게요', done: true, at: 60}, {line: 3, who: 'me', text: '', at: 61}]});
      out.a = order(); var node = q('.sc-log').children[2];
      rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="b" data-at="50"></div><div class="ln" data-k="c" data-at="70"></div>'); R.tkCall.place(); out.b = order(); out.same = q('.sc-log').children[2] === node;
      CALL.lines[0].hand = 'sent'; CALL.lines[0].mid = 'x'; rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="m:x" data-at="30"></div><div class="ln" data-k="c" data-at="70"></div>'); R.tkCall.place(); out.c = order();
      set({on: false, s: 'off'}); out.kept = order().length; out.refreshed = log.some(function(l){ return l[0] === 'refresh'; });
      rows('<div class="ln" data-k="a" data-at="10"><button data-cf="4"></button></div>'); R.tkCall.place(); out.d = order();""")
    assert got["a"] == ["a", "start", "해 줘", "b", "통화 답 맡길게요"] and got["b"] == ["a", "start", "해 줘", "b", "통화 답 맡길게요", "c"] and got["same"] is True
    assert got["c"] == ["a", "start", "m:x", "통화 답 맡길게요", "c"]
    assert got["kept"] == 5 and got["refreshed"] and got["d"] == ["a"]


def test_a_closed_trouble_stays_closed_and_a_new_one_shows():
    got = _run("set({iid: '7', err: 'lost', t0: 5}); out.a = vis('.tk-cerr'); press('[data-cl=shut]'); out.b = vis('.tk-cerr'); set({}); out.c = vis('.tk-cerr'); set({err: 'busy', t0: 9, other: {device: '폰'}}); out.d = vis('.tk-cerr');"
               "press('[data-cl=take]'); out.log = log; set({iid: '8'}); out.e = vis('.tk-cerr');")
    assert [got[k] for k in "abcde"] == [True, False, False, True, False] and ["start", "7", "#7", True] in got["log"]
