"""폰의 「공유」로 온 파일과 글을 작성 칸의 초안에 넣기(이슈 #20652) — `web/share.js` 와 그것을 받는 자리들을 node 가짜 브라우저로 잰다.

`doc(o)` 가 `/app/share` 문서 하나다. 저장소는 `test_mark_store_js` 의 가짜 출처(`origin()`)를 그대로 쓴다 — 글은 `o.ls`, 파일은 `o.pics`, 탭 저장소는
`o.ss`. 자리에서 물러나는 것은 같은 `o` 로 문서를 다시 여는 것이다. 화면 꼴과 실제 이동은 `tests/live/share.mjs` 가 본다."""
import json
import re

import pytest

import test_appbridge_js
import test_talk_js
import ui
from test_mark_store_js import _FAKE as _ORIGIN
from test_sessionchat_js import _node

_DOC = _ORIGIN + r"""
var F1 = {i: 0, name: 'a.png', size: 3, type: 'image/png'}, F2 = {i: 1, name: 'b.pdf', size: 3, type: 'application/pdf'};
function held(over){ var s = {no: 7, key: 'k', busy: false, total: 2, text: '', files: [F1, F2], left: {}, first: ''}; for (var k in over || {}) s[k] = over[k]; return s; }
function old(name, at){ return new File(['abc'], name, {lastModified: at || 1000}); }
function names(v){ return (v || []).map(function(f){ return f.name; }); }
/* 무엇이든 받는 요소 — 선택자마다 자식 하나를 만들어 기억한다 */
function El(at){ this.at = at || {}; this.kids = {}; this.on = {}; this.hidden = false; this.innerHTML = ''; this.textContent = ''; this.value = ''; this.style = {}; this.parentNode = {insertBefore: function(){}};
  var me = this; this.classList = {contains: function(c){ return (' ' + (me.at['class'] || '') + ' ').indexOf(' ' + c + ' ') >= 0; }, toggle: function(){}, add: function(){}, remove: function(){}};
  Object.defineProperty(this, 'content', {get: function(){ return this; }}); }
El.prototype = {
  getAttribute: function(k){ return k in this.at ? this.at[k] : null; }, setAttribute: function(k, v){ this.at[k] = String(v); }, hasAttribute: function(k){ return k in this.at; },
  removeAttribute: function(k){ delete this.at[k]; }, querySelector: function(s){ if (/sh-fail|sh-tm|sh-zero|sh-two/.test(s)) return null; return this.kids[s] || (this.kids[s] = new El()); },
  querySelectorAll: function(s){ return this.all && this.all(s) || []; }, addEventListener: function(t, f){ (this.on[t] = this.on[t] || []).push(f); },
  appendChild: function(c){ return c; }, removeChild: function(c){ return c; }, contains: function(){ return true; }, remove: function(){}, focus: function(){}, blur: function(){},
  closest: function(s){ return /^\.sh-two|^\.sh-dock/.test(s) ? null : this; }
};
function doc(o, opt){
  opt = opt || {}; o.ss = o.ss || {};
  var keep = globalThis.SRC; globalThis.SRC = ''; var d = o.open({base: opt.base}); globalThis.SRC = keep;
  var win = d.win, root = new El(), lis = {}, w = {went: '', back: 0, asked: [], root: root, win: win};
  var ss = {getItem: function(k){ return k in o.ss ? o.ss[k] : null; }, removeItem: function(k){ delete o.ss[k]; },
    setItem: function(k, v){ if (opt.ssFull && /^talk:/.test(k)) throw new Error('QuotaExceededError'); o.ss[k] = String(v); }};
  win.sessionStorage = ss; win.top = win; win.crypto = crypto;
  win.wdNative = {v: 1}; if (opt.share !== null) win.wdNative.share = opt.share || held();
  win.addEventListener = function(t, f){ (lis[t] = lis[t] || []).push(f); };
  var document = {addEventListener: function(){}, getElementById: function(i){ return i === 'share' ? root : null; }, createElement: function(){ return new El(); }, createTextNode: function(t){ return t; }, createDocumentFragment: function(){ return new El(); }};
  var loc = {replace: function(u){ w.went = u; }}; Object.defineProperty(loc, 'href', {set: function(u){ w.went = u; }});
  var fetch = function(u, q){
    w.asked.push(u);
    if (opt.srv && /talk\/draft$/.test(u)) { var a = opt.srv(q && q.method ? JSON.parse(decodeURIComponent(q.body.split('&d=')[1])) : null); return Promise.resolve({status: a[0], json: function(){ return Promise.resolve(a[1]); }}); }
    if (/\/share\/ok/.test(u)) return Promise.resolve({ok: true, json: function(){ return Promise.resolve(opt.ok || {ok: true}); }});
    return Promise.resolve({ok: !(opt.bad && opt.bad(+u.split('/').pop())), blob: function(){ return Promise.resolve(new Blob(['abc'])); }});
  };
  var timer = function(f, ms){ var t = setTimeout(f, ms >= 400 && ms < 1000 ? 1 : ms); if (t.unref && ms >= 1000) t.unref(); return t; };
  new Function('window', 'document', 'location', 'history', 'performance', 'navigator', 'fetch', 'setTimeout', globalThis.SRC)(win, document, loc,
    {state: null, back: function(){ w.back++; }, pushState: function(){}, replaceState: function(){}}, {getEntriesByType: function(){ return [{type: opt.byBack ? 'back_forward' : 'navigate'}]; }}, {}, fetch, timer);
  w.row = function(to, did){ return new El({'class': 'sh-row', 'data-to': to, 'data-go': '/go/' + to, 'data-did': did}); };
  w.press = async function(r){ root.on.click[0]({target: r}); for (var i = 0; i < 6; i++) { await flush(); await new Promise(function(x){ setTimeout(x, 2); }); } return r; };
  w.sub = function(r){ return r.kids['.sh-s'] ? r.kids['.sh-s'].textContent : ''; };
  w.fire = function(t, e){ (lis[t] || []).forEach(function(f){ f(e || {}); }); };
  return w;
}
async function settle(){ await flush(); await new Promise(function(x){ setTimeout(x, 5); }); await flush(); }
"""


def _run(scenario):
    return _node(f"globalThis.SRC = {json.dumps(ui.DECSEND_JS + ui.SHARE_JS)};\n" + _DOC + "(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); process.exit(0); }, function(e){"
                   " console.error(e && e.stack || e); process.exit(3); });")


# ── 넣기와 되돌리기 ─────────────────────────────────────────────────────────

def test_talk_appends_after_the_draft_and_back_takes_only_that_out():
    r = _run("""var o = origin(), w = doc(o, {share: held({text: '이 줄'})});
      o.pics['12'] = [old('old.txt')]; o.ls['talk:draft:12'] = JSON.stringify({t: '쓰던 글', at: 1});
      await w.press(w.row('12'));
      var out = {went: w.went, files: names(o.pics['12']), text: JSON.parse(o.ls['talk:draft:12']).t, rec: JSON.parse(o.ss['wd:share'])};
      doc(o, {share: held({text: '이 줄'})}); await settle();
      out.back = [names(o.pics['12']), JSON.parse(o.ls['talk:draft:12']).t, 'wd:share' in o.ss];
      return out;""")
    assert r["went"] == "/go/12" and r["files"] == ["old.txt", "a.png", "b.pdf"] and r["text"] == "쓰던 글\n\n이 줄"
    assert (r["rec"]["no"], r["rec"]["to"], r["rec"]["text"]) == (7, "12", "이 줄") and [m[:2] for m in r["rec"]["marks"]] == [["a.png", 3], ["b.pdf", 3]]
    assert r["back"] == [["old.txt"], "쓰던 글", False]


@pytest.mark.parametrize("raced", [False, True])
def test_back_takes_what_was_already_uploaded_out_of_the_console_draft_too(raced):
    """대화 화면이 열려 파일을 올리고 글을 맞춘 뒤 뒤로 왔다(이슈 #20783) — 이 기기의 초안과 관제소의 초안에서 넣은 것만 빠지고, 맞춘 표시는 남는다."""
    r = _run("""var o = origin(), w = doc(o, {share: held({text: '이 줄'})}); await w.press(w.row('12'));
      var m = JSON.parse(o.ss['wd:share']).marks, up = [{id: 'd1', name: 'a.png'}, {id: 'd2', name: 'b.pdf'}], mine = {id: 'd3', name: 'c.png'};
      delete o.pics['12']; o.ls['talk:draft:12'] = JSON.stringify({t: '이 줄', at: 1, r: 5, g: 'x', k: 'k', f: [Object.assign({src: m[0].join('|')}, up[0]), Object.assign({src: m[1].join('|')}, up[1]), mine]});
      var st = {rev: 5, t: '이 줄', s: '', f: up.concat(mine)}, sent = [], raced = RACED;
      doc(o, {share: held({text: '이 줄'}), srv: function(d){ if (!d) return [200, st]; sent.push(d); if (raced) { raced = false; st.rev = 6; st.t = '앞에 씀\\n\\n이 줄'; return [409, {now: st}]; } return [200, {ok: true}]; }}); await settle(); await settle();
      var d = JSON.parse(o.ls['talk:draft:12']), z = sent[sent.length - 1]; return [d.t, d.f.map(function(x){ return x.id; }), d.g, sent.length, z.rev, z.t, z.f.map(function(x){ return x.id; }), 'wd:share' in o.ss];""".replace("RACED", str(raced).lower()))
    assert r[:3] == ["", ["d3"], "x"] and r[-1] is False
    assert r[3:7] == ([2, 6, "앞에 씀", ["d3"]] if raced else [1, 5, "", ["d3"]])


def test_back_asks_the_console_nothing_when_the_talk_was_never_matched():
    r = _run("""var o = origin(), w = doc(o, {share: held({text: '이 줄'})}); await w.press(w.row('12')); var n = 0;
      doc(o, {share: held({text: '이 줄'}), srv: function(){ n++; return [200, {}]; }}); await settle(); return [n, 'talk:draft:12' in o.ls];""")
    assert r == [0, False]


def test_new_issue_undo_takes_only_what_was_lent_out_of_the_kept_draft():
    """새 이슈 창을 둔 채 문서를 새로 읽었다 — 기기에 남은 새 이슈 초안(web/newdraft.js)에서 공유로 넣은 글과 파일 수만 뺀다."""
    keep = ("window.wdKeep = {get: function(k){ var v = window.localStorage.getItem('k:' + k); return v === null ? null : {v: v, at: 1}; },"
            " set: function(k, v){ window.localStorage.setItem('k:' + k, v); return true; }, del: function(k){ window.localStorage.removeItem('k:' + k); }};\n")
    r = _run(f"globalThis.SRC = {json.dumps(keep + ui.NEWDRAFT_JS + ui.DECSEND_JS + ui.SHARE_JS)};" + """
      var one = async function(text, n){
        var o = origin(); o.ls['k:wd-new-draft'] = text; o.ls['k:wd-new-files'] = n;
        o.ss = {'wd:share': JSON.stringify({no: 7, to: 'newissue', text: '이 줄', marks: [['a.png', 3, 1], ['b.pdf', 3, 1]]})};
        doc(o, {share: held({text: '이 줄'})}); await settle();
        return [o.ls['k:wd-new-draft'] || null, o.ls['k:wd-new-files'] || null, 'wd:share' in o.ss];
      };
      return [await one('쓰던 글\\n\\n이 줄', '3'), await one('이 줄', '2')];""")
    assert r == [["쓰던 글", "1", False], [None, None, False]]


def test_back_takes_the_files_out_of_the_windows_that_opened_the_talk():
    """대화를 연 창은 넣은 파일을 제 칸(`<이슈>:<창의 열쇠>`)으로 옮긴다(이슈 #20783) — 뒤로 오면 그 칸에서 넣은 것만 빠지고, 고르는 줄은 그 칸의 파일까지 센다."""
    r = _run("""var o = origin(), w = doc(o); await w.press(w.row('12')); var got = o.pics['12'], K = '12:11111111111111111111', K2 = '12:22222222222222222222'; delete o.pics['12'];
      o.pics[K] = {at: 1, f: [old('mine.png'), got[0]], up: [{id: 'd1', f: got[1]}]}; o.pics[K2] = {at: 1, f: [], up: [{id: 'd1', f: got[1]}]}; o.pics['120:33333333333333333333'] = {at: 1, f: [got[0]], up: []};
      doc(o); await settle(); return [names(o.pics[K].f), o.pics[K].up.length, K2 in o.pics, Object.keys(o.pics).length];""")
    assert r == [["mine.png"], 0, False, 2]


def test_same_file_already_there_stays_when_undone():
    """이름과 크기가 같은 파일이 이미 있어도 새로 넣은 것만 빠진다 — 고친 때를 넣은 때로 새로 적는다."""
    r = _run("""var o = origin(), w = doc(o); o.pics['12'] = [new File(['xyz'], 'a.png', {lastModified: 1000})];
      await w.press(w.row('12')); var n = names(o.pics['12']);
      doc(o); await settle();
      return [n, await Promise.all(o.pics['12'].map(function(f){ return f.text(); }))];""")
    assert r == [["a.png", "a.png", "b.pdf"], ["xyz"]]


def test_edited_text_stays_and_sent_share_is_not_undone():
    """넣은 글을 고쳤으면 글은 남고 파일만 빠진다. 앱이 든 것이 없으면(보낸 뒤) 아무것도 안 뺀다."""
    r = _run("""var o = origin(), w = doc(o, {share: held({text: '이 줄'})}), out = {};
      await w.press(w.row('12'));
      var gone = {ls: JSON.stringify(o.ls), ss: JSON.stringify(o.ss)};
      doc(o, {share: null}); await settle();
      out.none = [names(o.pics['12']), gone.ls === JSON.stringify(o.ls), gone.ss === JSON.stringify(o.ss)];
      o.ls['talk:draft:12'] = JSON.stringify({t: '이 줄을 고쳤다', at: 1});
      doc(o, {share: held({text: '이 줄'})}); await settle();
      out.edited = ['12' in o.pics, JSON.parse(o.ls['talk:draft:12']).t];
      return out;""")
    assert r == {"none": [["a.png", "b.pdf"], True, True], "edited": [False, "이 줄을 고쳤다"]}


def test_decision_draft_keeps_the_other_decisions():
    """결정의 글은 결정 카드와 행 판이 읽는 기기의 초안에 들어간다(이슈 #20683). 탭에 남은 옛 초안도 그리로 옮겨 가고, 파일이 바뀐 표가 붙는다."""
    r = _run("""var o = origin(), w = doc(o, {share: held({text: '캡처'})});
      o.pics['talk:dc:4'] = {'9': [old('nine.txt')]}; o.ss['talk:dc:4'] = JSON.stringify({'9': {sel: null, touched: false, fill: {}, mode: 'free', text: '아홉'}});
      await w.press(w.row('4.1', '2'));
      var put = o.pics['talk:dc:4'], d = JSON.parse(o.ls['talk:dc:4']), out = {files: [names(put['9']), names(put['2'])], text: d['2'].text, nine: d['9'].text, pic: [!!d['2'].pic, !!d['9'].pic], tab: 'talk:dc:4' in o.ss};
      doc(o, {share: held({text: '캡처'})}); await settle();
      out.back = [Object.keys(o.pics['talk:dc:4']), Object.keys(JSON.parse(o.ls['talk:dc:4']))];
      return out;""")
    assert r == {"files": [["nine.txt"], ["a.png", "b.pdf"]], "text": "캡처", "nine": "아홉", "pic": [True, False], "tab": False, "back": [["9"], ["9"]]}


def test_decision_text_that_fits_nowhere_is_said():
    """기기에 못 적으면 탭에 둔다. 탭에도 못 적으면 자리로 옮긴 문서에는 글이 없으니 넣지 못했다고 말하고 그대로 있는다."""
    r = _run("""var out = [];
      for (const tab of [false, true]) {
        var o = origin(), w = doc(o, {share: held({text: '캡처', files: [], total: 0}), ssFull: tab}); o.full = true;
        var row = await w.press(w.row('4.1', '2'));
        out.push([w.went, 'talk:dc:4' in o.ss, !!w.sub(row)]);
      }
      return out;""")
    assert r == [["/go/4.1", True, False], ["", False, True]]


def test_new_talk_gets_a_new_send_key_and_keeps_its_draft():
    r = _run("""var o = origin(), w = doc(o, {share: held({text: 'x'})});
      o.ls['talk:draft:new'] = JSON.stringify({t: '물어볼 것', at: Date.now(), r: '', n: 'old-key'});
      await w.press(w.row('newtalk'));
      var d = JSON.parse(o.ls['talk:draft:new']), out = [d.t, d.f, d.n !== 'old-key', names(o.pics['new'].files)];
      doc(o, {share: held({text: 'x'})}); await settle();
      d = JSON.parse(o.ls['talk:draft:new']);
      return out.concat([d.t, 'f' in d, 'new' in o.pics]);""")
    assert r == ["물어볼 것\n\nx", ["a.png", "b.pdf"], True, ["a.png", "b.pdf"], "물어볼 것", False, False]


# ── 못 넣을 때 ─────────────────────────────────────────────────────────────

def test_closed_decision_locks_the_row_and_puts_nothing():
    r = _run("""var o = origin(), w = doc(o, {ok: {ok: false, why: '방금 답이 나갔다. 다른 곳을 고른다'}}), row = w.row('4.1', '2');
      await w.press(row);
      return [w.went, w.sub(row), row.at['aria-disabled'], Object.keys(o.pics), 'wd:share' in o.ss];""")
    assert r == ["", "방금 답이 나갔다. 다른 곳을 고른다", "true", [], False]


@pytest.mark.parametrize("how, opt", [("text", "ssFull: true"), ("file", "bad: function(i){ return i === 1; }"), ("quota", "")])
def test_failure_rolls_everything_back_and_says_so(how, opt):
    """글을 못 쓰거나, 파일 하나를 못 읽거나, 파일 저장소가 꽉 차면 있던 초안 그대로다."""
    r = _run(f"""var o = origin(), w = doc(o, {{share: held({{text: '이 줄'}}), {opt}}}), row = w.row('12');
      o.pics['12'] = [old('old.txt')]; o.ls['talk:draft:12'] = JSON.stringify({{t: '쓰던 글', at: 1}});
      {"o.full = true;" if how == "text" else "o.idb = 'quota';" if how == "quota" else ""}
      await w.press(row);
      return [w.went, w.sub(row), names(o.pics['12']), JSON.parse(o.ls['talk:draft:12']).t, 'wd:share' in o.ss, row.hasAttribute('aria-busy')];""")
    assert r == ["", "넣지 못했다. 다시 누르거나 다른 곳을 고른다", ["old.txt"], "쓰던 글", False, False]


def test_back_after_sent_steps_over_this_page():
    r = _run("""var o = origin(), a = doc(o, {share: null, byBack: true}), b = doc(o, {share: null});
      o.ss['wd:share:done'] = '7'; var c = doc(o, {byBack: true});      /* 앱이 아직 안 치운 묵은 값도 없는 것이다 */
      return [a.back, b.back, c.back];""")
    assert r == [1, 0, 1]


def test_pure_text_rules():
    r = _run("""var P = doc(origin()).win.wdSharePick._p;
      return [P.addText('', 'b'), P.addText('a \\n', 'b'), P.cutText('a\\n\\nb', 'b'), P.cutText('a\\n\\nb!', 'b'), P.cutText('b', 'b'),
        P.leftText({left: {big: 1}, first: 'demo.mp4'}), P.leftText({left: {read: 1}, first: '사진'}), P.leftText({left: {many: 3, read: 2}}), P.leftText({}),
        P.tiles({files: [1, 2, 3, 4], total: 4}), P.tiles({files: [1], total: 3, busy: true}),
        P.dropMarks([{name: 'a', size: 1, lastModified: 5}, {name: 'a', size: 1, lastModified: 5}], [['a', 1, 5]]).length];""")
    assert r == ["b", "a\n\nb", "a", "a\n\nb!", "", "demo.mp4 는 200MB 를 넘어 뺐다", "사진 을 읽지 못해 뺐다",
                 "5개를 뺐다. 20개까지라 뺀 것 3개, 읽지 못한 것 2개", "", [0, 1, "+2"], [0, "wait", "wait"], 1]


# ── 관제소마다 다른 초안 저장소 ─────────────────────────────────────────────

def test_draft_store_name_follows_the_console_path():
    """접두가 없으면 이름이 그대로라 있던 초안이 남고, 있으면 접두가 붙는다. 여는 다섯 자리가 같은 이름이어야 넣은 것이 열린다."""
    for base in ("", "/c/kim"):
        r = _run(f"""var o = origin(), w = doc(o, {{base: {json.dumps(base)}}}); await w.press(w.row('12'));
          return [o.db, Object.keys(o.ss), w.asked.every(function(u){{ return u.indexOf({json.dumps(base + "/app/share/")}) === 0; }})];""")
        assert r == [f"watchdog-talk{base} 1", [f"wd:share{base}"], True]
    assert ui.SESSIONCHAT_JS.based("").count("indexedDB.open('watchdog-talk', 1)") == 1
    assert ui.SESSIONCHAT_JS.based("/c/kim").count("""indexedDB.open('watchdog-talk' + "/c/kim", 1)""") == 1
    for js in (ui.DECSEND_JS, ui.PLAINCHAT_JS, ui.APPBRIDGE_JS):
        assert re.findall(r"indexedDB\.open\((.*?),\s*1\)", str(js).replace(" ", "")) == ["'watchdog-talk'+(window.WD_BASE||'')"]


# ── 받는 자리 ──────────────────────────────────────────────────────────────

def test_talk_keeps_picked_files_beside_recalled_attachments():
    """고치기로 돌아온 첨부(`f`)와 고른 파일이 함께 든 초안 — 여는 순간의 그리기가 아직 안 읽은 파일을 지우지 않는다(`dhold`)."""
    r = test_talk_js._run("""var ls = {'talk:draft:7': JSON.stringify({t: '글', at: 1000000, f: [{id: 3, name: 'old.png', size: 5}]})}, db = {'7': pics()};
      var w = bootTalk(SRC, {win: {localStorage: store(ls), sessionStorage: store({}), indexedDB: idb(db)}}); await flush(); await flush();
      return [(db['7'] || []).map(function(f){ return f.name; }), w.one.prev.children.length];""", test_talk_js._FILES)
    assert r == [["a.jpg", "b.jpg"], 4]                  # 첨부 하나 · 파일 둘 · 합계


def test_phone_shell_leaves_room_for_back_only_while_the_share_is_held():
    """폰 껍데기의 `needNow` — 앱이 그 공유를 들고 있는 동안은 연 자리(`floor`) 아래의 이력 칸을 안 쌓고, 비우거나 다른 공유면 보통 때와 같다."""
    src = str(ui.STAGE_JS)
    i = src.index("  var floor=null;")
    cut = src[i:src.index("  function active()", i)]
    r = _node("""var window = {}, ss = {}, depth = 3, HOME = '/', cur = '/issues', guard = true, seen = [];
      var sessionStorage = {getItem: function(k){ return ss[k] || null; }}, P = {need: function(n, below, g){ return n + below + (g ? 1 : 0); }};
      function base(){ return ''; } function st(){ return {length: depth}; } function under(){ return 0; }
      """ + cut + """
      function at(){ seen.push(needNow()); }
      at(); floor = 3; at();
      ss['wd:share'] = JSON.stringify({no: 7}); window.wdNative = {share: {no: 7}}; at(); depth = 5; at(); depth = 3;
      window.wdNative = {share: {no: 8}}; at(); window.wdNative = {}; at(); ss = {}; window.wdNative = {share: {no: 7}}; at();
      floor = null; ss['wd:share'] = JSON.stringify({no: 7}); at();
      console.log(JSON.stringify(seen));""")
    assert r == [4, 4, 0, 2, 4, 4, 4, 4]


def test_share_page_never_runs_inside_a_shell():
    """`share.js` 의 이력 칸(`wdShare`)이 폰 껍데기의 겹침 표에 없는 까닭 — 두 셸 모두 이 문서를 안 싸고, 그 스크립트는 이 문서만 싣는다."""
    import desk
    import stageshell
    doc = {"Sec-Fetch-Dest": "document"}
    assert stageshell.wants_shell("GET", "/issues", {"stage": ["1"]}, doc)
    assert not stageshell.wants_shell("GET", "/app/share", {"stage": ["1"]}, doc)
    assert not any(stageshell.boot_wanted("GET", "/app/share", {}, doc, relay) for relay in (False, True))
    assert not desk.wants_shell("GET", "/app/share", {"desk": ["1"]}, {**doc, "Sec-CH-UA-Mobile": "?0"})
    assert not any(ui.SHARE_JS is p or ui.SHARE_JS == p for p in ui.SHELL_JS_PARTS)


# ── 다리(web/appbridge.js) ─────────────────────────────────────────────────

_BRIDGE = """var ss = {}, native = {v: 1, share: {no: 7}}, W = boot({native: native, noToken: false});
  W.win.sessionStorage = {getItem: function(k){ return k in ss ? ss[k] : null; }, setItem: function(k, v){ ss[k] = String(v); }, removeItem: function(k){ delete ss[k]; }};
  function hold(to){ ss = to ? {'wd:share': JSON.stringify({no: 7, to: to})} : {}; W.posted.length = 0; W.calls.length = 0; }
  function focus(tag){ W.loads.forEach(function(l){ if (l[0] === 'focusin') l[1]({target: {tagName: tag || 'TEXTAREA'}}); }); }
  function acts(){ return W.posted.filter(function(m){ return m.name === 'share'; }).map(function(m){ return m.act; }); }
"""


def test_keyboard_is_asked_for_once_and_only_where_one_writes():
    r = test_appbridge_js._run(_BRIDGE + """var out = {};
      ['12', 'newtalk', 'newissue', '4.1', 'file:12', null].forEach(function(to){ hold(to); focus('INPUT'); var a = acts().length; focus(); focus(); out[to] = [a].concat(acts()); });
      console.log(JSON.stringify(out));""")
    once = [0, "type"]
    assert r == {"12": once, "newtalk": once, "newissue": once, "4.1": [0], "file:12": [0], "null": [0]}


def test_sent_speaks_once_for_the_held_share_only():
    """넣은 자리와 같을 때만 앱에 말하고 적은 것을 지운다. 보낸 기록은 대화만 남긴다. 앱이 그새 다른 공유를 들었으면 앱에는 말하지 않는다."""
    r = test_appbridge_js._run(_BRIDGE + """var out = [];
      function say(to, by){ hold(to); var a = W.win.wdShare.sent(by), b = W.win.wdShare.sent(by); out.push([a, b, acts(), W.calls.map(function(c){ return [c.url, c.o.body]; }), ss['wd:share:done'] || null]); }
      say('12', '12'); say('4.1', '4.1'); say('12', '13'); say(null, '12');
      W.top.wdNative = {v: 1, share: {no: 8}}; say('12', '12');
      console.log(JSON.stringify(out));""")
    log = [["/app/share/sent", '{"to":"12"}']]
    assert r == [[True, False, ["sent"], log, "7"], [True, False, ["sent"], [], "7"], [False, False, [], [], None], [False, False, [], [], None],
                 [True, False, [], log, "7"]]


def test_decision_answer_names_its_place_without_the_card():
    """답이 받아졌을 때 부르는 자리는 줄이 보낼 때 적어 둔 것이다 — 응답보다 실시간 갱신이 먼저면 그 장은 이미 카드에 없다."""
    js = str(ui.DECCARD_JS)
    fin = js[js.index("function finish(did, gone, addr, unheard){"):js.index("/* 다 답함 줄을 이미 보인")]
    got = _node("""var D = {'2': {imgs: []}}, said = [], window = {wdShare: {sent: function(t){ said.push(t); }}};
      function fr(){} function told(){} function store(){} function letGo(){} function forget(){} function blank(){ return {imgs: []}; } function artOf(){ return null; }
      var iid = 4, X = {settled: function(){}}, T = {newer: function(){ return false; }, save: function(){}}; function sigOf(){ return ''; }
      """ + fin + """finish('2', false, '4.1'); finish('2', true); finish('2', false, ''); console.log(JSON.stringify(said));""")
    assert got == ["4.1"]
    assert js.count("finish(did, false, name(did).addr") == 3 and "finish(did, false)" not in js
