"""web/talkvoice.js — 음성 대화의 고리와 들려주기(이슈 #20349). 앞은 순수 판단(`window.WDTalkVoice`), 가운데는 작은 DOM(`test_sentact_js._EXT`)에 가짜 목소리와
가짜 녹음 손잡이를 물린 고리, 끝은 진짜 `web/talkrec.js` 와 함께 문 고리다(`test_talkrec_js._PAGE`). 진짜 브라우저의 한 바퀴는 `tests/live/voice-talk.mjs` 몫이다.
node 가 없으면 건너뛴다."""
import json

import pytest

import mdrender
import talkhl
import ui
from test_sentact_js import _EXT
from test_sessionchat_js import _node
from test_talkrec_js import _PAGE as _REC_PAGE

_HEAD = "var window = {}; var document = {};\n" + ui.TALKREC_JS + "\n" + ui.TALKVOICE_JS + "\nvar V = window.WDTalkVoice;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


# ── 순수 판단 ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, want", [
    ("`web/talkrec.js` 와 /srv/a/b/c.md 를 봤다.", "talkrec.js 와 c.md 를 봤다."),
    ("경로(web/a_b.js:120)에서, TCP/IP 와 12/28 은 그대로", "경로(a b.js 120줄)에서, TCP/IP 와 12/28 은 그대로"),
    ("커밋 a1b2c3d4e 와 defaced, 20261229 는", "커밋 a1b2 와 defaced, 20261229 는"),
    ("[#20349] 는 #7 뒤다", "이슈 20349 는 이슈 7 뒤다"),
    ("https://x.y/z?a=1 에 있다. 주소는 https://a.b.", "링크 에 있다. 주소는 링크."),
    ("✅ **됐다** — 켜기 → 끄기 · 3~5초 ①첫째 🟢", "됐다, 켜기, 끄기, 3에서 5초 1 첫째"),
    ("---", ""), ("", ""), (None, ""),
])
def test_text_is_made_fit_to_be_heard(raw, want):
    assert _js(f"V.tidy({json.dumps(raw)})") == want


def test_inline_code_short_as_is_long_by_name_and_sentences_do_not_break_at_numbers():
    assert _js("['npm run x', 'python3 -m pytest tests/test_a.py -q', '/srv/git/watchdog/web/talkrec.js', 'a1b2c3d4e5f60718'].map(V.codeWord)") == ["npm run x", "코드", "talkrec.js", "a1b2"]
    assert _js("V.sentences('했다. 1. 첫째다. 둘까? \"그래!\" 끝')") == ["했다.", "1. 첫째다.", "둘까?", '"그래!"', "끝"]


# 순수 판단이 읽는 진짜 DOM 의 이름(childNodes·nodeType·nodeValue)을 시험 DOM 에 단다
_NODES = r"""
Object.defineProperty(N.prototype, 'childNodes', {get: function(){ return this.children; }});
Object.defineProperty(N.prototype, 'nodeType', {get: function(){ return this.text !== null ? 3 : 1; }});
Object.defineProperty(N.prototype, 'nodeValue', {get: function(){ return this.text; }});
"""
_MD = """## 결과

세 저장소의 점검을 마쳤습니다. `web/talkrec.js` 를 고쳤습니다.

- 하나 `a1b2c3d4e`
- 둘
  - 안쪽

| a | b |
|---|---|
| 1 | 2 |

```py
x = 1

y = 2
```

나머지는 내일 합니다. [글](https://a.b/c) 과 https://x.y/z 를 봅니다. 오늘 밤에 올릴까요?
"""


def _dom(body):
    return _node("var window = {}; var SRC = " + json.dumps(ui.TALKVOICE_JS) + ";\n" + _EXT + _NODES
                 + "new Function('window', 'document', SRC)(window, {getElementById: function(){ return null; }}); var V = window.WDTalkVoice;\n" + body)


def test_the_rendered_answer_is_read_from_the_page():
    html = mdrender.md_html(_MD, fence=talkhl.fence)
    r = _dom(f"var d = new N('div'); d.innerHTML = {json.dumps(html)}; var sp = V.speakable(d.firstElementChild);"
             "console.log(JSON.stringify([sp, V.plan(sp, {more: 0}), V.plan(sp, {all: true, more: 2, dec: {n: 1, q: '올릴까?', r: '올린다'}})]));")
    sp, brief, full = r
    assert [(p["l"], p["h"]) for p in sp["paras"]] == [
        (["결과"], True), (["세 저장소의 점검을 마쳤습니다.", "talkrec.js 를 고쳤습니다."], False), (["하나 a1b2", "둘", "안쪽"], False),
        (["나머지는 내일 합니다.", "글 과 링크 를 봅니다.", "오늘 밤에 올릴까요?"], False)]
    assert (sp["table"], sp["code"]) == (1, 2)
    assert brief == ["세 저장소의 점검을 마쳤습니다.", "나머지는 내일 합니다.", "글 과 링크 를 봅니다.", "오늘 밤에 올릴까요?", "표 1개, 코드 2줄, 문장 5개는 화면에 있다."]
    assert full[:4] == ["결정 하나가 기다린다.", "올릴까?", "권장은 올린다.", "결과"] and full[-2:] == ["표 1개, 코드 2줄은 화면에 있다.", "그 앞에 온 답 2개도 화면에 있다."] and len(full) == 14


def test_brief_keeps_the_end_of_a_long_last_paragraph_and_buttons_are_not_read():
    r = _js("(function(){ function s(c, n){ return new Array(n).join(c) + '.'; } return V.plan({paras: [{l: [s('가', 41)]}, {l: [s('나', 91), s('다', 91), s('라', 61)]}], table: 0, code: 0}, {}).map(function(x){ return x[0] + x.length; }); })()")
    assert r == ["가41", "다91", "라61", "문14"]
    assert _js("V.plan({paras: [], table: 0, code: 0}, {more: 3})") == []
    assert _js("V.plan({paras: [{l: ['하나.', '둘.']}], table: 0, code: 0}, {})") == ["하나.", "둘."]
    r = _dom("var d = new N('div'); d.innerHTML = '<div class=\"md\"><p>글<button>복사</button><span class=\"msr\">edit</span> 이다.</p></div>'; console.log(JSON.stringify(V.speakable(d.firstElementChild).paras));")
    assert r == [{"l": ["글 이다."], "h": False}]


def test_decisions_come_first_and_say_only_what_is_known():
    assert _js("V.decision({n: 3, q: '언제 올릴까', r: '오늘 밤'})") == ["결정 3개가 기다린다.", "먼저, 언제 올릴까.", "권장은 오늘 밤.", "나머지 2개는 화면에 있다."]
    assert _js("[V.decision({n: 1, q: '둘까?', r: ''}), V.decision(null), V.decision({n: 0})]") == [["결정 하나가 기다린다.", "둘까?"], [], []]


def test_long_sentences_are_cut_where_they_can_be():
    r = _js("V.pieces([new Array(21).join('열두 글자짜리 말, '), new Array(200).join('가'), '짧다.'])")
    assert all(0 < len(x) <= 80 for x in r) and r[0].endswith(",") and r[-1] == "짧다." and "".join(r).count("가") == 199


def test_answers_piled_before_this_one_are_counted_from_my_last_word():
    rows = "[['say', 1], ['end', 2], ['mine', 3], ['say', 4], ['end', 5], ['end', 6], ['say', 7], ['say', 8], ['end', 9], ['say', 10, 'k'], ['end', 11]].map(function(x){ return {t: x[0], at: x[1], k: x[2] || ''}; })"
    assert _js(f"[V.behind({rows}, 0, 'k'), V.behind({rows}, 5, 'k'), V.behind({rows}, 9, 'k'), V.behind([], 0, 'k')]") == [2, 1, 0, 0]


def test_end_of_speech():
    r = _js("""(function(){ var m = {t0: 0}, out = [], now = 0; function run(ms, db){ for (var e = now + ms; now < e;) { now += 100; var r = V.hear(m, db, now); if (r) out.push(r + ' ' + now); if (r === 'send') return; } }
      run(3000, -80); run(1000, -30); run(1400, -80); run(500, -40); run(2000, -80); run(300, -44); run(4000, -46); return out; })()""")
    assert r == ["soon 7400", "back 8000", "soon 9700", "send 11700"] and _js("(function(){ var m = {t0: 0}, r = [], t; for (t = 100; t <= 8000; t += 100) r.push(V.hear(m, -60, t)); return [r.lastIndexOf(''), r[79]]; })()") == [78, "none"]
    # 크기를 모르면 조용하다고 하지 않는다 · 1초에 한 번만 재는 가려진 창은 두 번 조용했다고 끝내지 않는다
    assert _js("(function(){ var m = {t0: 0}, o = [], t; for (t = 1000; t < 60000; t += 1000) o.push(V.hear(m, null, t)); return o.join(''); })()") == ""
    assert _js("(function(){ var m = {t0: 0}, o = []; [-30, -80, -80, -80, -30].forEach(function(d, i){ o.push(V.hear(m, d, i * 1000)); }); return o.join(''); })()") == ""


def test_what_the_session_is_doing():
    assert _js("[{kind: 'busy'}, {kind: 'busy', ended: 5, turn: 3}, {kind: 'busy', ended: 5, turn: 9}, {kind: 'waking'}, {kind: 'shell'}, {kind: 'idle'}, null].map(V.running)") == [True, False, True, True, False, False, False]
    assert _js("V.saying({kind: 'limit', lim: {w: '계정 한도', rest: '00:00 깨움'}})") == {"t": "계정 한도 · 00:00 깨움", "me": True}
    assert _js("[V.saying({kind: 'card'}).me, V.saying({kind: 'gone'}).me, !!V.saying({kind: 'relay'}).me, V.saying({kind: 'idle'}), V.saying({kind: 'busy'}, true).me, V.saying({kind: 'idle'}, true).me]") == [True, True, False, None, False, True]


def test_the_row_says_one_thing_per_state():
    r = _js("['speak', 'wait', 'listen', 'soon', 'stt', 'work', 'held'].map(function(s){ var f = V.face(s, {sec: 37, left: 1.24, open: true, awake: true, line: s === 'held' ? '화면이 꺼져 섰다' : ''}); return [f.ic, f.b, f.vt || '', f.v2, f.act, f.name || '']; })")
    assert r == [["volume_up", "들려주는 중", "", "요점만 · 나머지는 화면에", "stop", "그만 듣기"], ["mic", "내 차례", "", "누르면 듣는다 · 화면 켜 둠", "talk", "말하기"],
                 ["mic", "듣는 중", "", "0:37 · 말이 멎으면 곧 보낸다", "now", "지금 보내기"], ["send", "곧 보낸다", "1.2초", "말하면 이어 듣는다", "now", "지금 보내기"],
                 ["progress_activity", "받아쓰는 중", "", "다 되면 보내고, 답이 오면 들려준다", "", ""], ["", "세션이 일하는 중", "0:37", "답이 오면 들려준다 · 말하면 끼워 넣는다", "talk", "말하기"],
                 ["warning", "음성 대화가 섰다", "", "화면이 꺼져 섰다", "again", "이어 듣기"]]
    assert _js("[V.face('wait', {}).v2, V.face('wait', {nov: true, awake: true}).v2, V.face('speak', {all: true}).v2, V.face('listen', {open: false}).b]") == [
        "누르면 듣는다", "한국어 목소리가 없다 · 답은 화면에", "마지막 글 전부", "마이크를 여는 중"]


def test_keys():
    r = _js("[[{altKey: true, shiftKey: true, code: 'KeyV'}, false], [{altKey: true, code: 'KeyV'}, true], [{key: ' '}, true], [{key: ' '}, false], [{key: 'Escape'}, true], [{key: ' ', ctrlKey: true}, true]].map(function(x){ return V.keyOf(x[0], x[1]); })")
    assert r == ["toggle", "", "go", "", "end", ""]


# ── 고리 — 가짜 목소리와 가짜 녹음 손잡이 ──────────────────────────────────────────────────────────────
# `synth` 는 부른 글을 `said` 에 적고 시험이 `spoke()`·`broke(까닭)` 으로 끝낸다. `opened` 는 `tkRec.open` 이 받은 것들, `H.log` 는 손잡이에 한 일이다
_SYNTH = r"""
var said = [], cancels = 0, synth = {speaking: false, ls: {}, voices: [{lang: 'en-US'}, {lang: 'ko-KR', name: 'net'}, {lang: 'ko-KR', name: 'dev', localService: true}], u: null,
  getVoices: function(){ return this.voices; }, addEventListener: function(t, f){ this.ls[t] = f; },
  speak: function(u){ this.u = u; this.speaking = !env.silent; said.push(u.text); if (env.deny) { this.speaking = false; setTimeout(function(){ u.onerror({error: 'not-allowed'}); }, 0); } else if (!env.silent) u.onstart(); },
  cancel: function(){ cancels++; var u = this.u; this.u = null; this.speaking = false; if (u) u.onerror({error: 'canceled'}); }};
window.speechSynthesis = synth; window.SpeechSynthesisUtterance = function(t){ this.text = t; };
function spoke(){ var u = synth.u; synth.u = null; synth.speaking = false; u.onend(); }
function broke(w){ var u = synth.u; synth.u = null; synth.speaking = false; u.onerror({error: w || 'synthesis-failed'}); }
function through(){ for (var n = 0; synth.u && n < 50; n++) spoke(); }
"""
_PAGE = _NODES + _SYNTH + r"""
var ls = {}, notes = [], holds = [], opened = [], H = null, TA, writeOff = false, quits = [], winL = {}, busyRec = false, STATE = {rows: {}, open: 0, cur: null, eat: 0};
window.addEventListener = function(t, f){ (winL[t] = winL[t] || []).push(f); }; window.top = window;
function winFire(t){ (winL[t] || []).forEach(function(f){ f({}); }); }
var localStorage = {getItem: function(k){ if (env.broken) throw new Error('x'); return k in ls ? ls[k] : null; }, setItem: function(k, v){ if (env.broken) throw new Error('x'); ls[k] = String(v); }};
doc.querySelector = function(s){ return doc.body.querySelector(s); };
doc.getElementById = function(id){ return doc.body.querySelector('#' + id); };
var F = {sig: {kind: 'idle'}, said: '', at: 0, dec: '', rows: '', more: ''};
function esc(s){ return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;'); }
/* 조각 — 줄은 통째로 갈린다(고리가 옛 마디를 쥐고 있으면 여기서 드러난다) */
function frag(o){ Object.assign(F, o || {});
  q('.sc-body').innerHTML = '<div class="sc-frag" data-now="' + (clock.t + 500000) + '" data-said="' + F.said + '" data-said-at="' + (F.at || '') + '" data-decsay="' + esc(F.dec ? JSON.stringify(F.dec) : '') + '" data-sig="' + esc(JSON.stringify(F.sig)) + '" ' + F.more + '>' + F.rows + '</div>';
  fire(R, 'tk:frag'); }
function sayLn(k, text){ return '<div class="ln say" data-k="' + k + '"><span class="msr">terminal</span><div><span class="who">세션</span><div class="md"><p>' + text + '</p></div></div><time>10:00</time></div>'; }
function endLn(at){ return '<div class="ln end" data-k="e' + at + '" data-at="' + at + '">턴 끝</div>'; }
function vm(o){ return '<div class="ln mine vm' + (o.st === 'failed' ? ' bad' : '') + '" id="m-x1" data-k="m:x1" data-once="' + o.once + '" data-st="' + (o.st || 'stt') + '" data-then="send"><div><span class="vt">' + (o.t || '') + '</span></div></div>'; }
function mineLn(at, line){ return '<div class="ln mine" data-k="m:x1" data-at="' + at + '"><div>' + (line || '') + '</div></div>'; }
/* 답 하나 — 서버 시계는 이 기기보다 500초 빠르다 */
function answer(k, text, more){ var at = clock.t + 500000; frag(Object.assign({said: k, at: at, rows: F.rows + sayLn(k, text) + endLn(at), sig: {kind: 'idle'}}, more || {})); }
function Handle(o){ H = this; this.o = o; this.once = 'o' + (opened.length + 1); this.log = []; opened.push(this); }
['send', 'drop', 'park'].forEach(function(k){ Handle.prototype[k] = function(){ this.log.push(k); if (k === 'send') { STATE.open = 1; fakeSetTimeout(function(){ STATE.open = 0; }, 200); } STATE.cur = k === 'park' ? {once: this.once} : null; }; });
function boot(attrs){
  var top = new N('div'); doc.body.appendChild(top);
  top.innerHTML = '<div id="sessionchat" class="sc talk" data-iid="7" data-voice="1" data-vread="brief" data-vrate="1.25" data-vlisten="tap" ' + (attrs || '') + '><div class="sc-body"></div>'
    + '<div class="tk-vintro" role="dialog" hidden><button type="button" data-vl="close">닫기</button><button type="button" data-vl="go">시작</button></div><div class="tk-vloop" role="group" tabindex="-1" hidden></div>'
    + '<div class="tk-drawer"><button type="button" class="tk-dt" data-d="vtalk" data-act="vtalk">음성 대화</button></div><form class="sc-form"><button type="button" class="tk-plus">+</button><textarea></textarea></form></div>';
  R = top.firstElementChild; TA = q('textarea');
  R.tkWake = {lock: null, hold: function(on, who){ holds.push([on, who]); this.lock = on && phoneOn ? {} : null; }};
  R.tkMenu = {note: function(n){ notes.push(n.t); }};
  R.tkRec = {state: STATE, others: function(){ quits.push('others'); }, usable: function(){ return !writeOff; }, covered: function(){ return !!env.covered; }, busy: function(){ if (STATE.cur) notes.push('busy'); return !!STATE.cur; },
    open: function(o){ if (env.noOpen) return null; var h = new Handle(o); STATE.cur = {once: h.once, o: o}; return h; }};
  R.scApi = {body: q('.sc-body'), write: function(){ return writeOff ? null : TA; }, state: function(){ return {lost: !!env.lost}; }};
  frag();
  new Function('window', 'document', 'navigator', 'localStorage', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', REC + ';\n' + SRC)(window, doc, fakeNav, localStorage, fakeSetTimeout, fakeClearTimeout, fakeSetInterval, fakeClearInterval, fakeDate);
}
function st(){ var v = q('.tk-vloop'); return v.hidden ? 'off' : v.getAttribute('data-s'); }
function v2(){ return q('.tk-vloop .v2').textContent; }
function main(){ return q('.tk-vloop .vgo'); }
function hit(a){ var b = R.querySelectorAll('[data-vl="' + a + '"]').filter(function(x){ return !x.hidden && x.parentNode && !x.parentNode.hidden; })[0]; if (!b) throw new Error('단추가 없다: ' + a); fire(b, 'click', {detail: 1}); }
function toggle(){ fire(q('[data-act=vtalk]'), 'click', {detail: 1}); }
function key(k, o){ return fire(doc.activeElement, 'keydown', Object.assign({key: k, code: k === ' ' ? 'Space' : k}, o || {})); }
function vis(v){ doc.visibilityState = v; fire(doc.body, 'visibilitychange'); }
/* `ms` 동안 0.1초마다 크기 `db` 로 잰다 */
function hearing(ms, db){ var h = H; for (var i = 0; i < ms / 100; i++) { tick(100); if (h.log.length) return; h.o.level(db); } }
function listen(){ hit('talk'); H.o.ready(); }
function speakOut(){ listen(); hearing(1000, -20); hearing(3600, -80); }
/* 켠다 — 처음 규칙은 본 것으로 */
function on(){ ls['talk:vintro'] = '1'; toggle(); }
var FREE = [[true, 'voice'], [false, 'voice']];
"""


def _run(body):
    return _node("var window = {}; var REC = " + json.dumps(ui.TALKREC_JS) + ", SRC = " + json.dumps(ui.TALKVOICE_JS) + ";\n" + _EXT + _PAGE
                 + "(async function(){ var out = [], add = out.push; out.push = function(){ return add.apply(out, [].map.call(arguments, function(x){ return x === undefined ? null : JSON.parse(JSON.stringify(x)); })); };\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_first_time_shows_the_rules_and_speaks_only_after_start():
    r = _run("""boot(); answer('k1', '끝났다.'); toggle(); await flush(); out.push(q('.tk-vintro').hidden, st(), said, doc.activeElement === q('[data-vl=go]'), quits); hit('close'); out.push(q('.tk-vintro').hidden, st(), ls['talk:vintro'] || null);
      toggle(); hit('go'); out.push(st(), said, ls['talk:vintro'], R.classList.contains('tk-loop')); toggle(); out.push(st(), R.classList.contains('tk-loop')); toggle(); out.push(q('.tk-vintro').hidden, st());""")
    assert r == [False, "off", [], True, ["others"], True, "off", None, "speak", ["끝났다."], "1", True, "off", False, True, "speak"]


def test_one_full_round():
    r = _run("""phoneOn = true; boot(); answer('k1', '첫 답이다. 가운데다.'); on(); out.push(st(), v2(), synth.u.rate, synth.u.voice.name, main().getAttribute('aria-label')); spoke(); out.push(st()); spoke(); out.push(st(), v2(), said, ls['talk:vheard:7'] === String(F.at));
      hit('talk'); out.push(st(), q('.v1 b').textContent); H.o.ready(); hearing(1000, -20); out.push(st(), v2(), q('.vu').hidden, R.querySelectorAll('.vu .on').length); hearing(1500, -80); out.push(st(), q('.vt').textContent, buzz.length);
      hearing(500, -20); out.push(st()); hearing(3600, -80); out.push(H.log, st(), main().hidden);
      STATE.rows.o1 = {st: 'up', mid: '', rec: {then: 'send'}}; tick(300); out.push(st()); STATE.rows.o1.st = 'ok'; STATE.rows.o1.mid = 'x1'; tick(300); out.push(st());
      delete STATE.rows.o1; frag({rows: F.rows + vm({once: 'o1'})}); out.push(st()); var old = F.rows.replace(vm({once: 'o1'}), ''); frag({rows: old + mineLn(clock.t + 500000)}); out.push(st()); tick(3250); out.push(st(), q('.vt').textContent, v2());
      frag({sig: {kind: 'busy', turn: clock.t + 498000}}); out.push(st(), q('.vt').textContent); tick(5000); answer('k2', '둘째 답이다.'); out.push(st(), said.slice(-1)); spoke(); out.push(st(), opened.length, notes); hit('end'); out.push(st(), holds);""")
    assert r[:5] == ["speak", "요점만 · 나머지는 화면에", 1.25, "dev", "그만 듣기"]
    assert r[5:9] == ["speak", "wait", "누르면 듣는다 · 화면 켜 둠", ["첫 답이다.", "가운데다."]] and r[9] is True
    assert r[10:12] == ["listen", "마이크를 여는 중"] and r[12:16] == ["listen", "0:01 · 말이 멎으면 곧 보낸다", False, 4]
    assert r[16] == "soon" and r[17].endswith("초") and r[18] == 2
    assert r[19:23] == ["listen", ["send"], "stt", True]
    assert r[23:27] == ["stt", "stt", "stt", "work"]            # 쉬는 세션에 보낸 뒤 턴이 서기 전의 틈도 일하는 중이다
    assert r[27:30] == ["work", "0:03", "답이 오면 들려준다 · 말하면 끼워 넣는다"] and r[30:32] == ["work", "0:02"]
    assert r[32:] == ["speak", ["둘째 답이다."], "wait", 1, [], "off", [[True, "voice"], [False, "voice"]]]


def test_heard_answers_are_not_repeated_and_the_memory_survives_a_broken_store():
    r = _run("""boot(); answer('k1', '하나.'); answer('k2', '둘.'); on(); through(); out.push(said, st()); toggle(); toggle(); out.push(said.length, st()); tick(1000); answer('k3', '셋.'); out.push(said.slice(2)); hit('stop'); out.push(st(), said.length); tick(2000); out.push(st(), said.length);""")
    assert r == [["둘.", "그 앞에 온 답 1개도 화면에 있다."], "wait", 2, "wait", ["셋."], "wait", 3, "wait", 3]
    assert _run("env.broken = true; boot(); answer('k1', '하나.'); toggle(); hit('go'); spoke(); toggle(); toggle(); out.push(st(), said);") == ["wait", ["하나."]]


def test_a_turn_without_words_is_passed_over_and_a_decision_is_said_first():
    r = _run("""boot(); frag({said: '', at: 501000}); on(); out.push(st(), said, ls['talk:vheard:7']); tick(1000); answer('k1', '했다.', {dec: {n: 2, q: '올릴까', r: '올린다'}}); through(); out.push(said, st());""")
    assert r == ["wait", [], "501000", ["결정 2개가 기다린다.", "먼저, 올릴까.", "권장은 올린다.", "나머지 1개는 화면에 있다.", "했다."], "wait"]


def test_auto_listening_opens_only_when_it_is_my_turn():
    r = _run("""boot('data-x="1"'); R.setAttribute('data-vlisten', 'auto'); answer('k1', '하나.'); on(); out.push(opened.length); spoke(); out.push(st(), opened.length); H.o.ready(); hearing(8100, -80); out.push(st(), H.log, notes, opened.length);
      answer('k2', '둘.', {sig: {kind: 'card'}}); spoke(); out.push(st(), v2(), opened.length); tick(1000); answer('k3', '셋.', {sig: {kind: 'busy', turn: clock.t + 500001, ended: clock.t + 500000}}); spoke(); out.push(st(), opened.length);
      frag({sig: {kind: 'idle'}}); toggle(); toggle(); out.push(st(), opened.length); tick(1000); answer('k4', '넷.'); hit('stop'); out.push(st(), opened.length);""")
    assert r == [0, "listen", 1, "wait", ["drop"], ["말이 없어 듣기를 닫았다"], 1, "wait", "세션이 물음을 띄웠다 · 화면에서 답한다", 1, "work", 1, "wait", 1, "wait", 1]


def test_an_answer_that_comes_while_i_speak_waits_for_my_words():
    r = _run("""boot(); on(); listen(); hearing(1000, -20); answer('k1', '왔다.'); hearing(500, -20); out.push(st(), said); hit('now'); out.push(H.log, st(), said); STATE.rows.o1 = {st: 'up', rec: {then: 'send'}}; spoke(); out.push(st());""")
    assert r == ["listen", [], ["send"], "speak", ["왔다."], "stt"]


def test_no_voice_goes_straight_to_my_turn_and_still_listens():
    r = _run("""synth.voices = [{lang: 'en-US'}]; boot(); answer('k1', '하나.'); on(); out.push(st(), v2(), said); speakOut(); out.push(H.log, st(), v2());""")
    assert r == ["wait", "한국어 목소리가 없다 · 답은 화면에", [], ["send"], "stt", "다 되면 보낸다 · 답은 화면에"]
    assert _run("delete window.speechSynthesis; boot(); answer('k1', '하나.'); on(); out.push(st(), v2());") == ["wait", "한국어 목소리가 없다 · 답은 화면에"]


def test_a_korean_voice_that_lives_on_a_server_is_never_used():
    """기기 밖 목소리(Chrome 의 Google 한국어 등)를 쓰면 답의 글이 그 회사 서버로 나간다 — 없는 것으로 친다."""
    r = _run("""synth.voices = [{lang: 'en-US', localService: true}, {lang: 'ko-KR', name: 'net', localService: false}];
      boot(); answer('k1', '첫 답이다.'); on(); out.push(st(), v2(), said);""")
    assert r == ["wait", "한국어 목소리가 없다 · 답은 화면에", []]


@pytest.mark.parametrize("lang,want", [("ko_KR", "speak"), ("ko", "speak"), ("kok_IN_#Deva", "wait")])
def test_only_korean_counts_as_a_korean_voice(lang, want):
    """안드로이드는 `ko_KR` 로 적고, 콘칸어 `kok` 도 ko 로 시작한다."""
    assert _run(f"synth.voices = [{{lang: '{lang}', localService: true}}]; boot(); answer('k1', '하나.'); on(); out.push(st());") == [want]


def test_an_empty_voice_list_is_waited_for():
    r = _run("""var l = synth.voices; synth.voices = []; boot(); answer('k1', '하나.'); on(); out.push(st(), v2(), said.length); tick(500); synth.voices = l; synth.ls.voiceschanged(); out.push(st(), said);""")
    assert r == ["wait", "누르면 듣는다", 0, "speak", ["하나."]]
    r = _run("""var l = synth.voices; synth.voices = []; boot(); answer('k1', '하나.'); on(); tick(2100); out.push(st(), v2()); synth.voices = l; synth.ls.voiceschanged(); out.push(st());""")
    assert r == ["wait", "한국어 목소리가 없다 · 답은 화면에", "speak"]


def test_a_refused_voice_asks_for_one_press_and_not_for_ever():
    r = _run("""env.deny = true; boot(); answer('k1', '하나. 둘.'); on(); await flush(); out.push(st(), v2(), main().textContent, ls['talk:vheard:7'] || null); env.deny = false; hit('again'); out.push(st(), said); through(); out.push(st());""")
    assert r == ["held", "한 번 눌러야 소리를 낼 수 있다", "volume_up이어 듣기", None, "speak", ["하나.", "하나."], "wait"]
    assert _run("env.deny = true; boot(); answer('k1', '하나.'); on(); await flush(); hit('again'); await flush(); out.push(st(), notes); tick(3000); out.push(st(), said.length);") == [
        "wait", ["들려주지 못했다 — 답은 화면에 있다"], "wait", 2]
    # 거절한다는 말도 없이 소리가 안 난다 — 시작 소식을 6초 기다린다
    assert _run("env.silent = true; boot(); answer('k1', '하나.'); on(); tick(5900); out.push(st()); tick(200); out.push(st());") == ["speak", "held"]


def test_the_app_stopping_by_itself_stands_the_loop_and_goes_on_from_that_sentence():
    """앱은 뒤로 가거나 다른 것이 위에 뜨면 스스로 멈추고 `error away` 를 준다 — 못 말한 것으로 읽으면 그 답을 들은 것으로 치고 버린다."""
    app = """phoneOn = true; var N = null; window.wdSay = {can: function(cb){ cb(true); }, say: function(t, r, on){ said.push(t); N = on; on.start(); }, stop: function(){}};
      boot(); answer('k1', '하나. 둘.'); on(); N.end(); """
    r = _run(app + "N.error('away'); out.push(st(), v2(), said, notes, ls['talk:vheard:7'] || null); tick(2000); out.push(st(), said.length); hit('again'); N.end(); out.push(st(), said);")
    assert r == ["held", "다른 화면으로 가서 섰다", ["하나.", "둘."], [], None, "held", 2, "wait", ["하나.", "둘.", "둘."]]
    # 앱의 소식이 화면이 가려진 소식보다 먼저 와도 까닭은 화면 꺼짐이다
    assert _run(app + "N.error('away'); vis('hidden'); vis('visible'); out.push(st(), v2());") == ["held", "화면이 꺼져 섰다"]
    assert _run(app + "N.error('engine'); out.push(st());") == ["wait"]


def test_a_missing_end_and_errors_do_not_stall():
    r = _run("""boot(); answer('k1', '하나. 둘. 셋.'); on(); tick(4000); out.push(said.length); tick(3000); out.push(said, cancels > 0); broke(); out.push(said.length, st()); spoke(); out.push(st(), notes);""")
    assert r == [1, ["하나.", "둘."], True, 3, "speak", "wait", ["들려주지 못했다 — 답은 화면에 있다"]]
    # 첫 문장부터 지면 들은 것으로 치지 않고 선다. 다시 눌러도 지면 놓아준다
    assert _run("boot(); answer('k1', '하나. 둘.'); on(); broke(); out.push(st(), said, ls['talk:vheard:7'] || null); hit('again'); broke(); out.push(st(), said.length, notes);") == [
        "held", ["하나."], None, "wait", 2, ["들려주지 못했다 — 답은 화면에 있다"]]


def test_a_voice_that_keeps_failing_stands_instead_of_skipping_to_the_end():
    """한 문장은 건너뛰어도, 잇달아 지면 처음 못 말한 문장에서 선다 — 물음으로 끝난 답을 못 들은 채 마이크가 열리면 안 된다."""
    r = _run("""boot(); R.setAttribute('data-vlisten', 'auto'); answer('k1', '하나. 둘. 셋. 넷.'); on(); spoke(); broke(); out.push(st(), said.length); broke(); out.push(st(), v2(), said, ls['talk:vheard:7'] || null, opened.length);
      hit('again'); out.push(said.slice(3)); spoke(); spoke(); broke(); out.push(st(), notes, opened.length);""")
    assert r == ["speak", 3, "held", "들려주지 못했다 — 답은 화면에 있다", ["하나.", "둘.", "셋."], None, 0, ["둘."], "wait", ["들려주지 못했다 — 답은 화면에 있다"], 0]


def test_a_voice_that_leaves_the_list_midway_is_not_replaced_by_the_browser():
    r = _run("""boot(); answer('k1', '하나. 둘. 셋.'); on(); synth.voices = [{lang: 'ko-KR', name: 'net'}]; spoke(); await flush(); await flush(); await flush(); out.push(said, st());""")
    assert r == [["하나."], "held"]


def test_a_level_that_could_not_be_measured_is_not_speech():
    """소리 재기가 잠깐 서도 말한 것으로 치지 않는다 — 치면 빈 소리가 3.6초 뒤에 간다. 못 잰 채로 서면 말이 있었을 수 있으니 남긴다."""
    r = _run("boot(); on(); listen(); hearing(300, null); hearing(4000, -80); out.push(st(), H.log); hearing(4500, -80); out.push(st(), H.log, notes);")
    assert r == ["listen", [], "wait", ["drop"], ["말이 없어 듣기를 닫았다"]]
    assert _run("boot(); on(); listen(); hearing(300, null); H.o.ended('off'); out.push(H.log);") == [["park"]]


def test_covered_by_another_app_screen_stops_listening_and_sends_nothing():
    """앱의 다른 화면이 덮으면 웹은 숨은 줄 모른다 — 그대로 두면 그 앞에서 한 말이 저절로 간다."""
    r = _run("""boot(); on(); listen(); hearing(500, -80); winFire('wdaway'); out.push(H.log, st(), v2()); hit('again'); out.push(st()); H.o.ready(); hearing(1000, -20); winFire('wdaway'); hearing(5000, -80); out.push(H.log);""")
    assert r == [["drop"], "held", "다른 화면으로 가서 섰다", "listen", ["park"]]
    assert _run("boot(); answer('k1', '하나. 둘.'); on(); winFire('wdaway'); out.push(st(), v2(), synth.speaking); hit('again'); out.push(said);") == ["held", "다른 화면으로 가서 섰다", False, ["하나.", "하나."]]


def test_an_app_that_had_no_voice_is_asked_again_when_an_answer_comes():
    r = _run(_APP + "window.top = {wdSay: app.api}; boot(); on(); app.cb(false); out.push(v2()); app.cb = null; answer('k1', '하나.'); out.push(typeof app.cb); app.cb(true); out.push(st(), app.said.length);")
    assert r == ["한국어 목소리가 없다 · 답은 화면에", "function", "speak", 1]


def test_cancelling_does_not_move_the_loop_on():
    """멈추면 브라우저가 끊긴 말의 `onerror` 를 부른다 — 그것을 끝으로 읽어 다음 문장을 말하지 않는다. 마이크는 말을 멈춘 뒤에 연다."""
    r = _run("""boot(); answer('k1', '하나. 둘.'); on(); var c0 = cancels, atOpen = null, real = R.tkRec.open; R.tkRec.open = function(o){ atOpen = [cancels > c0, synth.speaking]; return real(o); };
      R.tkVoice.talk(); out.push(atOpen, st(), said, ls['talk:vheard:7'] === String(F.at)); H.o.ready(); hearing(8100, -80); out.push(st(), said.length);""")
    assert r == [[True, False], "listen", ["하나."], True, "wait", 1]


def test_the_cap_sends_at_once_and_a_double_press_does_not_send_silence():
    r = _run("""boot(); on(); hit('talk'); H.o.ready(); hit('now'); out.push(H.log, st()); tick(500); fire(main(), 'click', {detail: 2}); out.push(H.log); hearing(1000, -20); H.o.ended('cap'); out.push(H.log, st());""")
    assert r == [[], "listen", [], ["send"], "stt"]


def test_transcription_that_failed_or_heard_nothing_returns_to_my_turn():
    r = _run("""boot(); on(); speakOut(); frag({rows: vm({once: 'o1', st: 'failed', t: '들린 말이 없다 · 보내지 않았다'})}); out.push(st(), notes); tick(3000); out.push(notes.length);
      STATE.rows.o2 = {st: 'up', rec: {then: 'send'}}; speakOut(); out.push(st()); STATE.rows.o2.st = 'bad'; tick(300); out.push(st(), v2()); STATE.rows.o2.st = 'up'; tick(300); out.push(st()); delete STATE.rows.o2; tick(300); out.push(st());""")
    assert r == ["wait", ["들린 말이 없다 · 보내지 않았다"], 1, "stt", "wait", "올리지 못했다 · 망이 닿으면 올린다", "stt", "wait"]


def test_waiting_for_an_answer_never_lasts_for_ever():
    base = "boot(); on(); STATE.rows.o1 = {st: 'ok', mid: 'x1', rec: {then: 'send'}}; speakOut(); tick(300); delete STATE.rows.o1; "
    # 받아쓰는 동안 끝난 턴은 이 말의 답이 아니다
    r = _run(base + "frag({rows: vm({once: 'o1'}), at: clock.t + 500000}); through(); out.push(st()); frag({rows: mineLn(0)}); out.push(st()); tick(1000); frag({at: clock.t + 500000}); out.push(st());")
    assert r == ["stt", "work", "wait"]
    # 쉬는 세션이 끝내 턴을 안 열었다 · 세션에 닿지 않았다 · 물음을 띄웠다 · 흐름에서 사라졌다
    assert _run(base + "frag({rows: mineLn(0)}); tick(89000); out.push(st()); tick(2000); out.push(st());") == ["work", "wait"]
    assert _run(base + "frag({rows: mineLn(0, '<div class=\"sa-line bad\">전달 안 됨</div>')}); out.push(st(), notes);") == ["wait", ["보낸 말이 세션에 닿지 않았다"]]
    assert _run(base + "frag({rows: mineLn(0), sig: {kind: 'perm'}}); out.push(st(), v2()); frag({sig: {kind: 'busy', turn: 1}}); out.push(st());") == ["wait", "세션이 권한을 묻는다 · 화면에서 답한다", "work"]
    assert _run(base + "frag({rows: vm({once: 'o1'})}); out.push(st()); frag({rows: ''}); out.push(st());") == ["stt", "wait"]


def test_screen_off_while_speaking_or_listening_stands_the_loop():
    r = _run("""phoneOn = true; boot(); answer('k1', '하나. 둘.'); on(); spoke(); vis('hidden'); out.push(st(), synth.speaking); vis('visible'); tick(1000); out.push(st(), v2(), said); hit('again'); out.push(st(), said); spoke(); out.push(st());
      listen(); hearing(500, -80); H.o.ended('off'); vis('hidden'); vis('visible'); out.push(H.log, st(), v2()); hit('again'); out.push(st(), opened.length);""")
    assert r == ["held", False, "held", "화면이 꺼져 섰다", ["하나.", "둘."], "speak", ["하나.", "둘.", "둘."], "wait", ["drop"], "held", "화면이 꺼져 섰다", "listen", 2]
    # 데스크톱은 다른 탭을 봐도 이어 간다
    assert _run("boot(); answer('k1', '하나.'); on(); vis('hidden'); out.push(st(), synth.speaking);") == ["speak", True]


def test_words_said_before_the_screen_went_off_become_a_stopped_recording():
    r = _run("""phoneOn = true; boot(); on(); listen(); hearing(1000, -20); H.o.ended('off'); out.push(H.log, st()); answer('k1', '왔다.'); tick(1000); out.push(said); hit('talk'); out.push(opened.length); STATE.cur = null; H.o.ended('del'); out.push(st(), said);
      spoke(); listen(); hearing(1000, -20); H.o.ended('off'); STATE.cur = null; STATE.rows.o2 = {st: 'up', rec: {then: 'send'}}; H.o.ended('send'); out.push(st()); delete STATE.rows.o2; tick(300); listen(); hearing(1000, -20); H.o.ended('mic'); STATE.cur = null; H.o.ended('edit'); out.push(st(), holds[holds.length - 1]);""")
    assert r == [["park"], "wait", [], 1, "speak", ["왔다."], "stt", "off", [False, "voice"]]


def test_an_answer_that_came_while_the_screen_was_off_waits_for_a_press():
    base = "phoneOn = true; boot(); on(); frag({sig: {kind: 'busy', turn: clock.t + 500000}}); vis('hidden'); out.push(st()); tick(5000); "
    r = _run(base + "answer('k1', '왔다.'); out.push(st(), said); tick(5000); vis('visible'); out.push(st(), v2(), said); hit('again'); out.push(st(), said);")
    assert r == ["work", "wait", [], "held", "그사이 답이 왔다 · 누르면 들려준다", [], "speak", ["왔다."]]
    # 돌아온 뒤에 온 답은 바로 들려준다 · 아직이면 그대로 일하는 중이다
    assert _run(base + "vis('visible'); out.push(st()); tick(5000); answer('k1', '왔다.'); out.push(st());") == ["work", "work", "speak"]


def test_the_loop_ends_when_the_composer_locks_or_the_page_goes():
    r = _run("""boot(); on(); listen(); hearing(500, -20); writeOff = true; frag(); out.push(st(), H.log, notes, holds); writeOff = false; STATE.cur = null; on(); listen(); hearing(500, -80); winFire('pagehide'); out.push(st(), H.log, holds.length, synth.speaking);
      STATE.cur = null; on(); listen(); R.parentNode.removeChild(R); tick(300); out.push(H.log, holds.length, clock.q.filter(function(x){ return !x.done; }).length);""")
    assert r[:4] == ["off", ["park"], ["글 칸이 잠겨 음성 대화를 끝냈다"], [[True, "voice"], [False, "voice"]]]
    assert r[4:8] == ["off", ["drop"], 4, False] and r[8:10] == [["drop"], 6] and r[10] == 0


def test_every_way_out_lets_the_microphone_and_the_voice_go():
    r = _run("""boot(); answer('k1', '하나.'); on(); hit('end'); out.push(synth.speaking, st(), doc.activeElement === TA); on(); hit('stop'); listen(); hearing(1000, -20); hit('end'); out.push(H.log, st(), holds.length); STATE.cur = null;
      env.noOpen = true; on(); hit('talk'); out.push(st()); env.noOpen = false; hit('talk'); H.o.fail('deny'); STATE.cur = null; out.push(st()); H.o.level(-10); H.o.ready(); out.push(st()); STATE.cur = {once: 'z'}; toggle(); toggle(); out.push(st(), notes);""")
    assert r == [False, "off", True, ["drop"], "off", 4, "wait", "wait", "wait", "off", ["busy"]]


def test_keys_work_outside_fields_menus_and_buttons():
    r = _run("""boot(); ls['talk:vintro'] = '1'; answer('k1', '하나.'); var V3 = {altKey: true, shiftKey: true, code: 'KeyV'}; TA.focus(); out.push(key('V', Object.assign({isComposing: true}, V3)).defaultPrevented, key('V', V3).defaultPrevented, st()); await flush(); out.push(doc.activeElement === q('.tk-vloop'));
      key(' '); out.push(st()); key(' '); out.push(st()); key(' ', {repeat: true}); H.o.ready(); hearing(1000, -20); key(' '); out.push(H.log); STATE.cur = null;
      var i = new N('input'); R.appendChild(i); i.focus(); out.push(key(' ').defaultPrevented, key('Escape').defaultPrevented); main().focus(); out.push(key(' ').defaultPrevented); doc.body.querySelector = (function(f){ return function(s){ return s === 'dialog[open]' ? env.dlg || null : f.call(this, s); }; })(doc.body.querySelector);
      env.dlg = i; out.push(key('Escape').defaultPrevented, st()); env.dlg = null; key('Escape'); out.push(st(), key('Escape').defaultPrevented, key(' ').defaultPrevented);""")
    assert r == [False, True, "speak", True, "wait", "listen", ["send"], False, False, False, False, "stt", "off", False, False]


def test_only_a_page_that_can_record_gets_it():
    assert _run("boot(); out.push(!!R.tkVoice); R.tkVoice = null; delete R.tkRec; new Function('window', 'document', SRC)(window, doc); out.push(!!R.tkVoice);") == [True, False]


# ── 앱 목소리(결정 20349.1) ──────────────────────────────────────────────────────────────────────────

_APP = r"""var app = {said: [], stops: 0, on: null, cb: null}; app.api = {can: function(cb){ app.cb = cb; }, say: function(t, r, on){ app.said.push([t, r]); app.on = on; if (env.appErr) on.error('x'); }, stop: function(){ app.stops++; }};
"""


def test_the_app_voice_wins_over_the_browser():
    r = _run(_APP + """window.top = {wdSay: app.api}; boot(); answer('k1', '하나. 둘.'); on(); out.push(st(), app.said); app.cb(true); out.push(st(), app.said, said); app.on.start(); app.on.end(); out.push(app.said.length); hit('stop'); out.push(app.stops > 0, st(), cancels); app.on.end(); out.push(st(), app.said.length);""")
    assert r == ["wait", [], "speak", [["하나.", 1.25]], [], 2, True, "wait", 0, "wait", 2]


def test_the_app_without_a_korean_voice_or_an_answer_is_no_voice():
    assert _run(_APP + "window.top = {wdSay: app.api}; boot(); answer('k1', '하나.'); on(); app.cb(false); out.push(st(), v2(), said);") == ["wait", "한국어 목소리가 없다 · 답은 화면에", []]
    # 맨 위가 다른 출처면 던진다 — 앱이 아닌 것이다
    assert _run("Object.defineProperty(window, 'top', {get: function(){ return new Proxy({}, {get: function(){ throw new Error('SecurityError'); }}); }}); boot(); answer('k1', '하나.'); on(); out.push(st(), said);") == ["speak", ["하나."]]


def test_an_app_error_or_a_missing_end_does_not_stall_the_loop():
    assert _run(_APP + "env.appErr = true; window.top = {wdSay: app.api}; boot(); answer('k1', '하나. 둘.'); on(); app.cb(true); out.push(st(), v2(), app.said.length, notes, ls['talk:vheard:7'] || null); hit('again'); out.push(st(), app.said.length, notes);") == [
        "held", "들려주지 못했다 — 답은 화면에 있다", 1, [], None, "wait", 2, ["들려주지 못했다 — 답은 화면에 있다"]]
    r = _run(_APP + "window.top = {wdSay: app.api}; boot(); answer('k1', '하나. 둘. 셋.'); on(); app.cb(true); app.on.start(); tick(7000); out.push(app.said.length); app.on.start(); app.on.error('net'); out.push(app.said.length); tick(6100); out.push(st(), app.said.length);")
    assert r == [2, 3, "held", 3]


# ── 진짜 녹음과 함께 ─────────────────────────────────────────────────────────────────────────────────

_BOTH = r"""var loud = 0.2, ta0 = boot;
window.AudioContext = function(){ this.state = 'running'; this.close = function(){ return Promise.resolve(); }; this.createMediaStreamSource = function(){ return {connect: function(){}}; }; this.createAnalyser = function(){ return {getFloatTimeDomainData: function(b){ for (var i = 0; i < b.length; i++) b[i] = loud; }}; }; };
window.top = window; ls['talk:vintro'] = '1';
doc.createElement = (function(f){ return function(t){ return f.call(doc, t); }; })(doc.createElement);
async function both(){
  await boot(); var a = '<div class="tk-vintro" hidden></div><div class="tk-vloop" tabindex="-1" hidden></div><button type="button" data-act="vtalk">t</button>', d = new N('div'); d.innerHTML = a; d.children.slice().forEach(function(c){ R.appendChild(c); });
  new Function('window', 'document', 'navigator', 'localStorage', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date', VSRC)(window, doc, fakeNav, localStorage, fakeSetTimeout, fakeClearTimeout, fakeSetInterval, fakeClearInterval, fakeDate);
  fire(q('[data-act=vtalk]'), 'click', {detail: 1}); await settle();
}
function st(){ var v = q('.tk-vloop'); return v.hidden ? 'off' : v.getAttribute('data-s'); }
function go(){ fire(q('.vgo'), 'click', {detail: 1}); return settle(); }
"""


def _both(body):
    return _node("var window = {}; var SRC = " + json.dumps(ui.TALKREC_JS) + ", VSRC = " + json.dumps(ui.TALKVOICE_JS) + ";\n" + _EXT + _NODES + _REC_PAGE + _SYNTH + _BOTH
                 + "(async function(){ var out = [], add = out.push; out.push = function(){ return add.apply(out, [].map.call(arguments, function(x){ return x === undefined ? null : JSON.parse(JSON.stringify(x)); })); };\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_with_the_real_recorder_words_go_up_and_come_back_as_an_answer():
    r = _both("""await both(); out.push(st()); await go(); tick(1000); out.push(st(), line(), live()); loud = 0; tick(1600); out.push(st()); tick(2100); await settle(); out.push(st(), live(), xhrs.length, lastx().body.then, errb());
      var k = once(); await lastx().respond(200, ok(9)); out.push(st()); await frag(vm(9, {once: k})); out.push(st(), pend()); tick(1000); await frag('<div class="ln mine" id="m-m9" data-k="m:m9" data-at="1"></div>', 'data-said-at="0"'); out.push(st());
      await frag(undefined, 'data-said="k" data-said-at="' + clock.t + '"'); out.push(st()); out.push(holders.filter(function(x, i){ return !holds[i]; }));""")
    assert r == ["wait", "listen", None, 1, "soon", "stt", 0, 1, "send", None, "stt", "stt", [], "work", "wait", ["rec"]]


def test_with_the_real_recorder_the_screen_going_off_keeps_the_words():
    off = "doc.visibilityState = 'hidden'; fire(doc.body, 'visibilitychange'); await settle(); doc.visibilityState = 'visible'; fire(doc.body, 'visibilitychange'); await settle();"
    r = _both("phoneOn = true; await both(); await go(); tick(1000); " + off + "out.push(line(), live(), R.classList.contains('tk-loop')); await hit('send'); out.push(line(), xhrs.length, st()); await lastx().respond(200, ok(9)); await frag(''); tick(31000); await settle(); out.push(st());"
              "await go(); loud = 0; tick(500); " + off + "out.push(line(), live(), st(), Object.keys(DB).length); await go(); out.push(st(), live());")
    assert r == [["cut", "녹음이 섰다", "화면 꺼짐 · 0:01"], 0, True, None, 1, "stt", "wait", None, 0, "held", 0, "listen", 1]


def test_with_the_real_recorder_alt_v_and_retry_are_talking_and_find_ends_the_loop():
    r = _both("""env.gum = 'NotAllowedError'; await both(); await go(); out.push(st(), errb()); env.gum = 'ok'; fire(q('[data-ve=retry]'), 'click'); await settle(); out.push(st(), line(), errb()); out.push(R.tkRec.busy(), st()); fire(q('[data-vl=end]'), 'click', {detail: 1}); out.push(st(), live());
      fire(q('[data-act=vtalk]'), 'click', {detail: 1}); altV(); await settle(); out.push(st(), live()); loud = 0; tick(8200); await settle(); out.push(st(), live(), R.tkRec.busy(), st(), xhrs.length);""")
    assert r == ["wait", "마이크를 쓸 수 없다", "listen", None, None, True, "listen", "off", 0, "listen", 1, "wait", 0, False, "off", 0]
