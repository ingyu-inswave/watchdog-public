"""대화 입력칸 「/」 목록(web/sessionchat.js, 이슈 #20099)의 행동 — 여는 자리·거르기·글 중간 고르기·받기 한 번·다시 받기·강조 자리·
코드가 칸을 바꾼 뒤.

하네스(가짜 DOM·fetch·시계)는 test_sessionchat_js.py·test_talk_js.py 것을 쓴다. node 가 없으면 건너뛴다."""
import json

import sessionchat_data as sd
from test_sessionchat_js import SRC, _node
from test_talk_js import _TALK

_SLASH = _TALK + r"""
var ITEMS = ['alpha', 'beta', 'grilling', 'sync', 'superpowers:brainstorming', 'zeta'].map(function(c){
  return {cmd: c, desc: c === 'zeta' ? '회의록 정리' : c + ' desc', text: '/' + c + ' '}; });
function slashBoot(quick){
  var box = new El('DIV'); box.hidden = true;
  var w = bootTalk(SRC, {pre: function(o){
    o.form.sel['.tk-quick'] = box;
    o.root.dataset.slash = '/issues/7/talk/slash';
    if (quick) o.root.dataset.quick = JSON.stringify(quick);
    o.ta.setSelectionRange = function(a){ this.selectionStart = a; };
  }});
  w.box = box;
  w.gets = function(){ return w.calls.filter(function(c){ return c.url.indexOf('/talk/slash') >= 0; }); };
  /* 사람이 친 것처럼 — 글과 커서(안 주면 끝)를 놓고 input */
  w.type = function(v, at){ w.one.ta.value = v; w.one.ta.selectionStart = at === undefined ? v.length : at; w.emit(w.one.ta, 'input'); };
  w.key = function(k){ return w.emit(w.one.ta, 'keydown', {key: k, stopPropagation: function(){}}).defaultPrevented; };
  w.give = async function(){ w.gets().forEach(function(c){ if (!c.done) w.reply(c, 200, JSON.stringify({items: ITEMS})); }); await flush(); };
  w.list = function(){ return box.hidden ? null : (box.innerHTML.match(/<b>\/[^<]*/g) || []).map(function(x){ return x.slice(4); }); };
  w.on = function(){ var m = /aria-selected="true"><b>\/([^<]*)/.exec(box.innerHTML); return box.hidden || !m ? null : m[1]; };
  return w;
}
"""


def _run(body):
    return _node(f"var SRC = {json.dumps(SRC)};\nvar SID = {json.dumps(sd.SID)}, SID2 = {json.dumps(sd.SID2)};\n" + _SLASH
                 + "(async function(){\n" + body + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                   " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_opens_only_after_a_space_and_fetches_once():
    r = _run("""var w = slashBoot(), o = {};
      w.type('a/b'); w.type('주소 http://x'); o.none = [w.list(), w.gets().length];
      w.type('/'); await w.give(); o.all = w.list();
      w.type('/gri'); o.gri = w.list();
      w.type('/br'); o.afterColon = w.list();
      w.type('/회의'); o.desc = w.list();
      w.type('/없는것'); o.no = w.list();
      w.type(''); o.shut = w.list();
      w.type('이거 보고 /gri'); o.mid = w.list();
      w.type('줄\\n/gri'); o.line = w.list();
      o.gets = w.gets().length;
      return o;""")
    assert r["none"] == [None, 0]
    assert r["all"] == ["alpha", "beta", "grilling", "sync", "superpowers:brainstorming", "zeta"]
    assert r["gri"] == ["grilling"] and r["afterColon"] == ["superpowers:brainstorming"] and r["desc"] == ["zeta"]
    assert r["no"] is None and r["shut"] is None and r["mid"] == ["grilling"] and r["line"] == ["grilling"]
    assert r["gets"] == 1


def test_pick_changes_only_that_word():
    """고르면 그 낱말만 바뀐다. 커서 뒤에 이어진 글자는 고른 이름의 나머지일 때만 함께 바꾸고, 사람이 쓴 글이면 둔다."""
    r = _run("""var w = slashBoot(), out = [];
      w.type('/'); await w.give();
      [['이거 보고 /gri'], ['이거 /gri 뒷글', 7], ['/grilling x', 4], ['/brainstorming x', 6], ['/a file', 1], ['/고쳐 줘', 1]].forEach(function(c){
        w.type(''); w.type(c[0], c[1]);
        if (c[0] === '/고쳐 줘') w.key('ArrowDown');
        w.key('Enter'); out.push([w.one.ta.value, w.one.ta.selectionStart, w.list()]);
      });
      return {out: out, posts: w.xhrs.length + w.posts().length};""")
    assert r["out"] == [["이거 보고 /grilling ", 16, None], ["이거 /grilling 뒷글", 13, None], ["/grilling x", 10, None],
                        ["/superpowers:brainstorming x", 27, None], ["/alpha a file", 7, None], ["/beta 고쳐 줘", 6, None]]
    assert r["posts"] == 0


def test_quick_commands_lead_only_when_the_word_is_the_whole_text():
    r = _run("""var w = slashBoot([{cmd: '마무리', desc: '현장 마무리', text: '마무리'}]), o = {};
      w.type('/'); o.before = w.list(); await w.give(); o.whole = w.list().slice(0, 2);
      w.type('이거 /'); o.mid = w.list()[0];
      return o;""")
    assert r == {"before": ["마무리"], "whole": ["마무리", "alpha"], "mid": "alpha"}


def test_sending_shuts_the_list_and_the_next_enter_is_not_eaten():
    """보내기가 칸을 비울 때 input 이 오지 않는다 — 열린 목록이 남으면 빈 칸의 다음 Enter 가 옛 항목을 넣었다."""
    r = _run("""var w = slashBoot(), o = {};
      w.type('/sync'); await w.give(); o.open = w.list();
      w.emit(w.one.form, 'submit'); o.sent = w.xhrs.length; o.shut = w.list();
      o.eaten = w.key('Enter'); o.text = w.one.ta.value;
      w.type('/'); w.key('Escape'); o.esc = w.list(); w.emit(w.one.form, 'submit');      /* Esc 로 닫은 낱말도 보내면 잊는다 */
      w.type('/'); o.again = w.list().length;
      return o;""")
    assert r == {"open": ["sync"], "sent": 1, "shut": None, "eaten": False, "text": "", "esc": None, "again": 6}


def test_withdrawn_text_does_not_leave_the_list_open():
    r = _run("""var w = slashBoot(), o = {};
      w.type('앞 글'); w.emit(w.one.form, 'submit'); w.xhrs[0].fail(); await flush();
      w.type('/'); await w.give(); o.open = w.list().length;
      w.clickPend('pend-withdraw'); o.text = w.one.ta.value; o.shut = w.list(); o.eaten = w.key('Enter');
      return o;""")
    assert r == {"open": 6, "text": "앞 글\n/", "shut": None, "eaten": False}


def test_highlight_goes_back_to_the_top_for_a_new_word_or_filter():
    r = _run("""var w = slashBoot(), o = {}, i;
      w.type('/'); await w.give();
      for (i = 0; i < 4; i++) w.key('ArrowDown');
      w.emit(w.one.ta, 'click'); o.kept = w.on();                      /* 같은 글자로 다시 그리면 고르던 항목 */
      w.type('/s'); o.filter = w.on();
      w.type('/'); w.key('ArrowDown'); w.key('ArrowDown');
      w.type('/ /'); o.word = w.on();                                  /* 거르는 글자는 같고(빈 글자) 낱말 자리만 바뀐다 */
      return o;""")
    assert r == {"kept": "superpowers:brainstorming", "filter": "sync", "word": "alpha"}


def test_highlight_stays_on_the_same_command_when_the_list_arrives():
    r = _run("""var w = slashBoot([{cmd: '가', desc: 'x', text: '가'}, {cmd: '나', desc: 'x', text: '나'}]);
      w.type('/'); w.key('ArrowDown'); await w.give();
      return [w.on(), w.list().length];""")
    assert r == ["나", 8]


def test_failed_fetch_is_asked_again_but_not_on_every_letter():
    r = _run("""var w = slashBoot(), o = {};
      w.type('/'); w.fail(w.gets()[0], 'x'); await flush();
      w.type('/g'); w.type('/gr'); o.letters = w.gets().length;
      w.tick(5000); w.type('/gri'); o.later = w.gets().length;
      w.fail(w.gets()[1], 'x'); await flush();
      w.type(''); w.type('/'); o.word = w.gets().length; await w.give(); o.list = w.list().length;
      w.type(''); w.type('/'); o.done = w.gets().length;
      w.one.sel.value = SID2; w.type(''); w.type('/');                 /* 성공한 빈 목록은 기억한다 */
      w.reply(w.gets()[3], 200, '{"items": []}'); await flush();
      w.type(''); w.type('/'); w.tick(9000); w.type('/a'); o.empty = w.gets().length;
      return o;""")
    assert r == {"letters": 1, "later": 2, "word": 3, "list": 6, "done": 3, "empty": 4}
