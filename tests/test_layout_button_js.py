"""이슈 #20619 작업 2 — 짜임 단추의 손(web/flow.js): 부분 POST, 메뉴 먼저 닫기, 목록만 다시 받기, 갱신 때 글·체크 맞추기."""
from test_flow_refresh_js import _run

# 가짜 짜임 단추 — `flow_view.layout_button` 의 뼈대(details > summary[글] + form > button[name=issues_layout])
_LAY = r"""
  var w = boot({rows: 'LIST:issue-7 LAY:state'}), said = [], log = [];
  w.win.fetch = true; w.win.URLSearchParams = URLSearchParams;
  w.win.esqSwipe = {toast: function(t){ said.push(t); }};
  function El(at){ return {at: at, textContent: '', getAttribute: function(a){ return a in this.at ? this.at[a] : null; },
    setAttribute: function(a, v){ this.at[a] = String(v); }, focus: function(){ log.push('focus'); }}; }
  var names = {state: '상태마다 칸', under: '막는 이슈 밑에', pins: '고정 칸 따로'};
  var btns = Object.keys(names).map(function(k){ var b = El({'data-name': names[k], 'aria-checked': String(k === 'state')});
    b.name = 'issues_layout'; b.value = k; return b; });
  var label = El({}), sum = El({'aria-label': '이슈 목록 짜임 — 상태마다 칸'});
  var lay = El({'data-wf-lay': '이슈 목록 짜임', open: ''});
  lay.removeAttribute = function(a){ delete lay.at[a]; log.push('shut'); };
  lay.querySelectorAll = function(){ return btns; };
  lay.querySelector = function(s){ return s === 'summary' ? sum : s === '[data-wf-lay-name]' ? label : null; };
  var form = El({action: '/settings/save'});
  form.closest = function(s){ return s === 'details[data-wf-lay]' ? lay : null; };
  form.querySelector = function(){ return {value: 'TOK'}; };
  var q = w.doc.querySelector;
  w.doc.querySelector = function(s){ return s === 'details[data-wf-lay]' ? lay : q.call(w.doc, s); };
  function choose(k){
    var ev = {type: 'submit', target: form, submitter: btns.filter(function(b){ return b.value === k; })[0], defaultPrevented: false,
      preventDefault: function(){ this.defaultPrevented = true; }};
    w.doc.listeners.submit.forEach(function(f){ f(ev); });
    return ev.defaultPrevented;
  }
  function posts(){ return w.calls.filter(function(c){ return /settings\/save/.test(c.url); }); }
  function lists(){ return w.calls.filter(function(c){ return /\/issues\/flow/.test(c.url); }); }
  function mark(){ return {label: label.textContent, on: btns.filter(function(b){ return b.getAttribute('aria-checked') === 'true'; }).map(function(b){ return b.value; }),
    aria: sum.getAttribute('aria-label')}; }
  w.runTimers(); await flush();
"""


def test_choice_posts_live_closes_the_menu_then_refetches_the_list():
    got = _run(_LAY + r"""
      var prevented = choose('under'); await flush();
      var p = posts()[0], body = {};
      p.opt.body.forEach(function(v, n){ body[n] = v; });
      var before = lists().length;
      w.reply(p, '', 204); await flush();
      var order = log.slice(), asked = lists().length - before;
      w.reply(lists().pop(), 'LIST:issue-7 LAY:under'); await flush();
      return {prevented: prevented, url: p.url, method: p.opt.method, redirect: p.opt.redirect, body: body, before: before,
              order: order, asked: asked, said: said, mark: mark()};
    """)
    assert got["prevented"] and got["url"] == "/settings/save" and got["method"] == "POST" and got["redirect"] == "manual"
    assert got["body"] == {"token": "TOK", "issues_layout": "under", "_live": "1"}
    assert got["before"] == 0 and got["order"] == ["shut", "focus"] and got["asked"] == 1 and got["said"] == []
    assert got["mark"] == {"label": "막는 이슈 밑에", "on": ["under"], "aria": "이슈 목록 짜임 — 막는 이슈 밑에"}


def test_refused_choice_says_why_and_leaves_the_current_one():
    got = _run(_LAY + r"""
      var r = {};
      for (var i = 0, s = [409, 503, 0]; i < s.length; i++) {
        choose('pins'); await flush(); w.reply(posts().pop(), '', s[i] || 1); await flush();
      }
      choose('pins'); await flush(); w.fail(posts().pop()); await flush();
      return {said: said, lists: lists().length, mark: mark(), posts: posts().length};
    """)
    assert got["said"][0] == "팀이 잠갔다" and got["said"][1:] == ["짜임을 저장하지 못했다"] * 3
    assert got["lists"] == 0 and got["posts"] == 4
    assert got["mark"]["on"] == ["state"] and got["mark"]["aria"] == "이슈 목록 짜임 — 상태마다 칸"


def test_a_value_changed_in_another_window_follows_the_next_fragment():
    got = _run(_LAY + r"""
      w.intervals[0](); await flush();
      w.reply(lists().pop(), 'LIST:issue-7 LAY:pins'); await flush();
      return mark();
    """)
    assert got == {"label": "고정 칸 따로", "on": ["pins"], "aria": "이슈 목록 짜임 — 고정 칸 따로"}
