"""web/scope.js(이슈 #20179 판 4 작업 7) — 보는 저장소를 바꾸는 누름 하나: 고르개 판의 줄·`a[data-scope-to]` 링크.

범위를 바꾸면 앞 목록을 흐린 채 본문을 다시 받고, 받지 못하면 앞 범위로 `POST /scope` 를 되돌린다(판단 35, 갈림길 4). 사외 길은
`POST /scope` 가 409 라 그 범위의 잠시 보기 주소로 간다(갈림길 3). node 위의 작은 가짜 문서로 잰다 — 판의 꼴과 키 걷기는 사본 콘솔
캡처(작업 보고)가 본다."""
import json

import ui
from test_sessionchat_js import _node

# 가짜 문서 — 스크립트가 쓰는 선택자만 답한다. `o` 는 경우마다의 설정(주소·뿌리·받기 답·POST 답).
_HARNESS = r"""
function El(cls, attrs, text){
  var e = {className: cls || '', attrs: attrs || {}, textContent: text || '', children: [], offsetParent: {}, isConnected: true,
    hidden: false, focused: 0, style: {}};
  e.classList = {contains: function(c){ return (' ' + e.className + ' ').indexOf(' ' + c + ' ') >= 0; },
    toggle: function(c, on){ var has = e.classList.contains(c); if (on === undefined) on = !has;
      if (on && !has) e.className += ' ' + c; if (!on && has) e.className = (' ' + e.className + ' ').replace(' ' + c + ' ', ' ').trim(); }};
  e.getAttribute = function(k){ return k in e.attrs ? e.attrs[k] : null; };
  e.hasAttribute = function(k){ return k in e.attrs; };
  e.toggleAttribute = function(k, on){ if (on) e.attrs[k] = ''; else delete e.attrs[k]; };
  e.setAttribute = function(k, v){ e.attrs[k] = String(v); };
  e.appendChild = function(c){ e.children.push(c); c.parentNode = e; return c; };
  e.removeChild = function(c){ e.children.splice(e.children.indexOf(c), 1); c.parentNode = null; return c; };
  e.addEventListener = function(t, f){ (e['on' + t] = e['on' + t] || []).push(f); };
  e.focus = function(){ e.focused++; };
  e.querySelector = function(){ return null; };
  e.querySelectorAll = function(){ return []; };
  return e;
}
function run(o){
  var log = [], went = [], L = {}, refreshes = [], events = [];
  var html = El('', Object.assign(o.now ? {'data-scope-now': o.now} : {}, o.htmlAttrs || {})), body = El();
  var trig = El('dscope', {'data-scope-word': o.prev || 'watchdog', 'data-scope-token': 'T'});
  var names = [El('dscn', {'data-scope-name': ''}, o.prevName || '관제소'), El('tsn', {'data-scope-name': ''}, o.prevName || '관제소')];
  var chip = El('topscope', {});
  var root = o.root ? El('', {'data-fresh-root': ''}) : null;
  var sel = {'.dscope': o.now ? null : trig, '[data-scope-token]': trig, '[data-scope-name]': names[0], '.topscope': chip, '[data-fresh-root]': root};
  var document = {documentElement: html, body: body,
    createElement: function(){ var x = El();     /* 겹판 — 판 자리(`[data-scope-box]`)를 답한다 */
      x.querySelector = function(q){ return q === '[data-scope-box]' ? (x.box = x.box || El()) : null; }; return x; },
    addEventListener: function(t, f, cap){ (L[t] = L[t] || []).push({f: f, cap: !!cap}); },
    removeEventListener: function(t, f){ L[t] = (L[t] || []).filter(function(h){ return h.f !== f; }); },
    querySelector: function(q){ return q in sel ? sel[q] : null; },
    querySelectorAll: function(q){ return q === '[data-scope-name]' ? names : []; },
    dispatchEvent: function(ev){ events.push([ev.type, ev.detail]); }};
  var F = {};
  if (o.refresh !== undefined) F.refresh = function(w, forced){ refreshes.push([w, forced, html.className]); return o.refresh; };
  F.regrow = function(s, forced, renew){ refreshes.push(['regrow', s, forced, renew, html.className]); return Promise.resolve(o.regrow); };
  var window = {WD_BASE: o.base || '', wdFresh: F, addEventListener: function(){}, innerWidth: 1280, innerHeight: 800,
    wdMenuCnt: {ask: function(a){ log.push(['menu', a]); }}, wdDesk: {bar: {refresh: function(){ log.push(['bar']); }}}};
  if (o.pane) window.wdPane = {scopeWins: function(){ return ['w1', 'w2']; }, paneCount: function(){ return o.pane; },
    scopeFollow: function(ws, from, word, name){ log.push(['fan', ws, from, word, name]); return ws.length; }};
  var u = new URL(o.href);
  var location = {href: o.href, pathname: u.pathname, reload: function(){ went.push('reload'); }, assign: function(x){ went.push(x); }};
  var posts = (o.posts || [204, 204]).slice();
  function fetch(url, init){
    if (init && init.method === 'POST') {
      log.push(['post', url, String(init.body)]);
      var st = posts.shift();
      return st === 'down' ? Promise.reject(new Error('down')) : Promise.resolve({status: st, ok: st >= 200 && st < 300});
    }
    log.push(['get', url]);
    return Promise.resolve({status: o.probe || 200, ok: (o.probe || 200) === 200, text: function(){ return Promise.resolve(''); }});
  }
  new Function('window', 'document', 'location', 'fetch', 'URL', SRC)(window, document, location, fetch, URL);
  var S = window.wdScope;
  return {S: S, log: log, went: went, L: L, refreshes: refreshes, events: events, html: html, body: body, trig: trig, names: names, chip: chip};
}
var tick = function(){ return new Promise(function(r){ setTimeout(r, 5); }); };
function out(r, extra){
  var line = r.body.children.filter(function(c){ return c.parentNode === r.body && /scp-line/.test(c.className); })[0];
  return JSON.parse(JSON.stringify(Object.assign({log: r.log, went: r.went, refreshes: r.refreshes, events: r.events, word: r.trig.attrs['data-scope-word'],
    names: r.names.map(function(n){ return n.textContent; }), busy: r.html.classList.contains('scbusy'),
    line: line ? {cls: line.className, role: line.attrs.role, text: line.children[0].textContent,
                  again: line.children.length > 2 && line.children[1].textContent} : null}, extra || {})));   /* 그때의 사본 */
}
"""


def _run(cases):
    return _node(f"var SRC = {json.dumps(ui.SCOPE_JS)};\n" + _HARNESS + cases)


def test_change_refetches_in_place_and_asks_the_counts():
    """되면 이름을 갈고 앞 목록을 흐린 채 화면 받기(`wdFresh.refresh('scope', true)`)를 부르고, 끝나면 흐림을 걷고 메뉴 숫자·표시줄을 다시 묻는다.
    주소는 그대로다(판단 71)."""
    got = _run(r"""
    (async function(){
      var res = null, r = run({href: 'https://h/issues?t=field', refresh: new Promise(function(x){ res = x; })});
      r.S.change('edge', 'EdgeSquare');
      await tick();
      var mid = out(r);
      res(true); await tick();
      console.log(JSON.stringify({mid: mid, end: out(r)}));
    })();
    """)
    mid, end = got["mid"], got["end"]
    assert mid["log"] == [["post", "/scope", "repo=edge&token=T"]]
    assert mid["busy"] is True and mid["refreshes"] == [["scope", True, " scbusy"]]          # 받는 동안 앞 목록이 흐리다
    assert mid["names"] == ["EdgeSquare", "EdgeSquare"] and mid["word"] == "edge"
    assert mid["line"] == {"cls": "scp-line", "role": "status", "text": "EdgeSquare 목록을 받는 중", "again": False}
    assert end["busy"] is False and end["line"] is None and end["went"] == []
    assert end["log"][1:] == [["menu", True], ["bar"]]
    assert mid["events"] == [] and end["events"] == [["wd:scope", {"word": "edge", "name": "EdgeSquare", "by": "pick"}]]   # 받은 뒤에 알린다 — 새 이슈 판 저장소 줄·띄우기 판이 따라 고치고 셸이 다른 칸에 퍼뜨린다


def test_failed_refetch_posts_the_previous_scope_back():
    """다시 받기가 실패하면 앞 범위로 `POST /scope` 를 되돌리고 이름도 되돌린다 — 보던 화면은 그대로이고 「다시 받기」 줄이 선다(판단 35, 갈림길 4).
    결정 화면(뿌리 `[data-fresh-root]`)도 같다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues', refresh: Promise.resolve(false)});
      a.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var b = run({href: 'https://h/decisions?f=all', root: true, regrow: false, prev: 'all', prevName: '전체'});
      b.S.change('watchdog', '관제소'); await tick(); await tick();
      console.log(JSON.stringify({a: out(a), b: out(b)}));
    })();
    """)
    a, b = got["a"], got["b"]
    assert [x for x in a["log"] if x[0] == "post"] == [["post", "/scope", "repo=edge&token=T"], ["post", "/scope", "repo=watchdog&token=T"]]
    assert a["word"] == "watchdog" and a["names"] == ["관제소", "관제소"] and a["busy"] is False and a["went"] == []
    assert a["line"] == {"cls": "scp-line bad", "role": "alert", "text": "EdgeSquare 목록을 받지 못해 보던 범위(관제소)로 두었다",
                         "again": "다시 받기"}
    assert ["menu", True] in a["log"]                                       # 되돌린 범위의 숫자를 다시 묻는다
    assert b["refreshes"] == [["regrow", "[data-fresh-root]", True, True, " scbusy"]]     # 받는 중인 옛 범위 받기는 끊고 새로(renew)
    assert [x[2] for x in b["log"] if x[0] == "post"] == ["repo=watchdog&token=T", "repo=all&token=T"] and b["word"] == "all"


def test_relay_goes_to_the_peek_address_instead_of_reverting():
    """사외 길(409 — 중계가 쿠키를 뗀다)은 되돌리지 않고 그 범위의 잠시 보기 주소로 간다(갈림길 3). 따라가지 않는 화면이면 이슈 목록의 잠시 보기다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/o/x/decisions?f=all#d5', base: '/o/x', posts: [409], refresh: Promise.resolve(true)});
      a.S.change('edge', 'EdgeSquare'); await tick();
      var b = run({href: 'https://h/o/x/infra', base: '/o/x', posts: [409]});
      b.S.change('none', '저장소 없음'); await tick();
      console.log(JSON.stringify({a: out(a), b: out(b)}));
    })();
    """)
    assert got["a"]["went"] == ["https://h/o/x/decisions?f=all&repo=edge"]
    assert got["a"]["log"] == [["post", "/o/x/scope", "repo=edge&token=T"]] and got["a"]["word"] == "watchdog"
    assert got["a"]["refreshes"] == [] and got["a"]["busy"] is False
    assert got["b"]["went"] == ["https://h/o/x/issues?repo=none"]


def test_refetch_paths_by_screen():
    """만든 순·상태별(화면 받기·뿌리 없음)은 같은 주소를 먼저 받아 보고 되면 다시 싣는다. 따라가지 않는 화면은 받지 않는다. 거절(403)·끊김은
    판에 한 줄만 남기고 범위를 바꾸지 않는다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues?view=made'});
      a.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var b = run({href: 'https://h/issues?view=made', probe: 502});
      b.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var c = run({href: 'https://h/infra'});
      c.S.change('edge', 'EdgeSquare'); await tick();
      var d = run({href: 'https://h/issues', posts: [403], refresh: Promise.resolve(true)});
      d.S.change('edge', 'EdgeSquare'); await tick();
      var e = run({href: 'https://h/issues', posts: ['down'], refresh: Promise.resolve(true)});
      e.S.change('edge', 'EdgeSquare'); await tick();
      var f = run({href: 'https://h/issues', refresh: Promise.resolve(true)});
      f.S.change('watchdog', '관제소'); await tick();
      console.log(JSON.stringify({a: out(a), b: out(b), c: out(c), d: out(d), e: out(e), f: out(f)}));
    })();
    """)
    assert got["a"]["went"] == ["reload"] and ["get", "https://h/issues?view=made"] in got["a"]["log"]
    assert got["b"]["went"] == [] and got["b"]["word"] == "watchdog" and got["b"]["line"]["role"] == "alert"
    assert got["c"]["refreshes"] == [] and got["c"]["went"] == [] and got["c"]["word"] == "edge" and got["c"]["line"] is None
    for k in ("d", "e"):
        assert got[k]["word"] == "watchdog" and got[k]["refreshes"] == [] and got[k]["line"]["role"] == "alert", k
    assert got["d"]["line"]["text"] == "보는 저장소를 바꾸지 못했다 — 403"
    assert got["f"]["log"] == [] and got["f"]["refreshes"] == []                    # 지금 범위를 다시 고르면 아무 일도 없다


def test_scope_to_link_posts_then_reloads_without_the_peek():
    """「안 정함 n」·빈 상태 링크(`a[data-scope-to]`) — `POST /scope` 가 되면 주소의 잠시 보기(`repo=`)를 빼고 다시 싣는다. 못 바꾸면(사외 길
    409 포함) 링크 주소(그 범위의 잠시 보기)로 간다. 옛 화면별 인라인 스크립트가 하던 일 그대로다."""
    got = _run(r"""
    function link(o){
      var r = run(o);
      var a = El('', {'data-scope-to': 'undecided', 'data-scope-url': '/scope', 'data-scope-token': 'T'});
      a.href = '/issues?repo=undecided';
      var ev = {target: {closest: function(q){ return q === 'a[data-scope-to]' ? a : null; }}, button: 0, defaultPrevented: false,
        preventDefault: function(){ ev.defaultPrevented = true; ev.prevented = true; }, stopPropagation: function(){}};
      r.L.click.forEach(function(h){ if (!h.cap) h.f(ev); });
      return r;
    }
    (async function(){
      var p = link({href: 'https://h/issues'}), k = link({href: 'https://h/issues?t=field&repo=edge'});
      var bad = link({href: 'https://h/issues', posts: [409]}), down = link({href: 'https://h/issues', posts: ['down']});
      await tick();
      console.log(JSON.stringify({plain: out(p), peek: out(k), bad: out(bad), down: out(down)}));
    })();
    """)
    assert got["plain"]["log"] == [["post", "/scope", "repo=undecided&token=T"]] and got["plain"]["went"] == ["reload"]
    assert got["peek"]["went"] == ["https://h/issues?t=field"]
    assert got["bad"]["went"] == got["down"]["went"] == ["/issues?repo=undecided"]


def test_deferred_unknown_and_unrevertable_refetches():
    """리뷰 고침 1회차 — 화면 받기의 답 셋을 가른다. 미룸(`'later'` — 머지 큐 내리기를 보내는 중·더 새 받기)은 실패가 아니라 되돌리지 않고
    「하던 일이 끝나면 받는다」 한 줄. 모르는 답(undefined)은 성공으로 치지 않고 같은 주소를 받아 보고 다시 싣는다. 받지 못해 되돌리는
    `POST /scope` 까지 실패하면 앞 범위라고 말하지 않는다 — 이름은 새 범위 그대로, 줄은 「되돌리지 못했다」와 다시 싣기."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/merge', refresh: Promise.resolve('later')});
      a.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var b = run({href: 'https://h/issues', refresh: Promise.resolve(undefined)});
      b.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var c = run({href: 'https://h/issues', refresh: Promise.resolve(false), posts: [204, 500]});
      c.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var again = c.body.children.filter(function(x){ return /scp-line/.test(x.className) && x.parentNode === c.body; })[0].children[1];
      var oc = out(c); again.onclick[0](); oc.went = c.went.slice();
      console.log(JSON.stringify({a: out(a), b: out(b), c: oc}));
    })();
    """)
    a, b, c = got["a"], got["b"], got["c"]
    assert [x for x in a["log"] if x[0] == "post"] == [["post", "/scope", "repo=edge&token=T"]]       # 되돌리지 않는다
    assert a["word"] == "edge" and a["busy"] is False and a["went"] == [] and ["menu", True] in a["log"]
    assert a["line"] == {"cls": "scp-line", "role": "status", "text": "보는 저장소는 EdgeSquare — 목록은 하던 일이 끝나면 받는다",
                         "again": False}
    assert ["get", "https://h/issues"] in b["log"] and b["went"] == ["reload"] and b["word"] == "edge"
    assert [x[2] for x in c["log"] if x[0] == "post"] == ["repo=edge&token=T", "repo=watchdog&token=T"]
    assert c["word"] == "edge" and c["names"] == ["EdgeSquare", "EdgeSquare"]                       # 앞 범위라고 그리지 않는다
    assert c["line"]["role"] == "alert" and c["line"]["again"] == "다시 받기"
    assert c["line"]["text"] == "EdgeSquare 목록을 받지 못했고 보던 범위(관제소)로도 되돌리지 못했다 — 보는 저장소는 EdgeSquare다"
    assert c["went"] == ["reload"]                                                                  # 「다시 받기」는 다시 싣기


def test_deferred_line_goes_when_the_list_is_redrawn():
    """미룸 줄 「…목록은 하던 일이 끝나면 받는다」는 × 말고도 목록이 나중에 실제로 갈리면 걷힌다(작업 7 리뷰 Minor 3) — 셸 뿌리 갈기
    (`wd:regrown`, 머지 큐)나 이슈 목록 갈기(`wf:swapped`, web/flow.js). 받지 못한 줄(되돌림)은 그 갈기로 걷지 않는다 — 갈린 목록은 앞 범위다."""
    got = _run(r"""
    function fire(r, t){ (r.L[t] || []).forEach(function(h){ h.f({type: t}); }); }
    (async function(){
      var a = run({href: 'https://h/merge', refresh: Promise.resolve('later')});
      a.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      var before = out(a).line; fire(a, 'wd:regrown');
      var b = run({href: 'https://h/issues', refresh: Promise.resolve('later')});
      b.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      fire(b, 'wf:swapped');
      var c = run({href: 'https://h/issues', refresh: Promise.resolve(false)});
      c.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      fire(c, 'wf:swapped'); fire(c, 'wd:regrown');
      console.log(JSON.stringify({before: before, a: out(a).line, b: out(b).line, c: out(c).line}));
    })();
    """)
    assert got["before"]["text"] == "보는 저장소는 EdgeSquare — 목록은 하던 일이 끝나면 받는다"
    assert got["a"] is None and got["b"] is None
    assert got["c"]["role"] == "alert"


def test_click_guard_lets_a_press_through_when_the_opener_was_redrawn():
    """누름 막이(시트 막을 눌러 닫은 손가락의 click 이 이름표로 떨어지면 판을 열지 않는다)는 누른 자리가 고르개 여는 것이었으면 막지 않는다 —
    「다른」 단추는 값이 바뀔 때 다시 지어져, pointerdown 과 click 사이에 갈리면 누른 옛 단추가 새 단추 안에 없다(작업 7 리뷰 Minor 3)."""
    got = _run(r"""
    function node(opener){ var e = El(opener ? 'dother' : 'scrim', {});
      e.closest = function(q){ return q === '[data-scope-open]' && opener ? e : null; };
      e.contains = function(x){ return x === e; }; return e; }
    function press(r, from, to){
      (r.L.pointerdown || []).forEach(function(h){ h.f({target: from}); });
      var ev = {target: to, detail: 1, button: 0, defaultPrevented: false, preventDefault: function(){ ev.defaultPrevented = true; },
        stopPropagation: function(){}};
      (r.L.click || []).forEach(function(h){ if (h.cap) h.f(ev); });
      return r.log.filter(function(x){ return x[1] === '/scope/picker'; }).length;
    }
    var a = run({href: 'https://h/issues'}), b = run({href: 'https://h/issues'});
    console.log(JSON.stringify({redrawn: press(a, node(true), node(true)), scrim: press(b, node(false), node(true))}));
    """)
    assert got == {"redrawn": 1, "scrim": 0}


def test_carry_rule():
    """잠시 보기 잇기(작업 8, 판단 72) — 넷째 인자는 문서 주소다. 같은 출처의 따라가는 화면과 그 아래(이슈 정보·대화·게이트 기록)만, `repo=` 가 없을 때만. 해시는 남는다."""
    got = _run(r"""
    var P = run({href: 'https://h/issues'}).S.pure;
    console.log(JSON.stringify([
      P.carry('/issues/5', 'edge', '', 'https://h'), P.carry('/issues/5/talk#end', 'all', '', 'https://h'),
      P.carry('/decisions?f=all&d=3', 'none', '', 'https://h'), P.carry('/merge/40/gate', 'edge', '', 'https://h'),
      P.carry('/merge?repo=all', 'edge', '', 'https://h'), P.carry('/infra', 'edge', '', 'https://h'),
      P.carry('/issuesx', 'edge', '', 'https://h'), P.carry('https://else/issues', 'edge', '', 'https://h'),
      P.carry('/o/x/issues', 'edge', '/o/x', 'https://h'), P.carry('/issues', 'edge', '/o/x', 'https://h'),
      P.carry('/issues', '', '', 'https://h'), P.carry('', 'edge', '', 'https://h'),
      P.carry('?view=made', 'edge', '', 'https://h/issues?repo=edge'), P.carry('5/talk', 'edge', '', 'https://h/issues/'),
      P.carry('gate', 'edge', '', 'https://h/merge/40/x'),
      P.carry('/river', 'edge', '', 'https://h/issues?repo=edge'), P.carry('/o/x/river?from=2026-06-02', 'edge', '/o/x', 'https://h'),
      P.carry('/map', 'edge', '', 'https://h/issues?repo=edge'), P.carry('/o/x/map', 'edge', '/o/x', 'https://h')]));
    """)
    assert got == ["https://h/issues/5?repo=edge", "https://h/issues/5/talk?repo=all#end", "https://h/decisions?f=all&d=3&repo=none",
                   "https://h/merge/40/gate?repo=edge", None, None, None, None, "https://h/o/x/issues?repo=edge", None, None, None,
                   # 상대 주소는 문서 주소로 푼다(리뷰 Minor 1) — 질의만 있는 링크·상대 경로
                   "https://h/issues?view=made&repo=edge", "https://h/issues/5/talk?repo=edge", "https://h/merge/40/gate?repo=edge",
                   # 이슈 화면의 탭 「최근 2주」와 「전체 지도」(이슈 #20806)는 제 주소가 `/river`·`/map` 이라 따로 든다
                   "https://h/river?repo=edge", "https://h/o/x/river?from=2026-06-02&repo=edge",
                   "https://h/map?repo=edge", "https://h/o/x/map?repo=edge"]


def test_pure_helpers():
    got = _run(r"""
    var P = run({href: 'https://h/issues'}).S.pure;
    console.log(JSON.stringify({
      follows: [P.follows('/issues', ''), P.follows('/decisions', ''), P.follows('/merge', ''), P.follows('/issues/12', ''),
                P.follows('/infra', ''), P.follows('/o/x/merge', '/o/x'), P.follows('/merge', '/o/x'), P.follows('/river', ''), P.follows('/map', '')],
      peek: [P.peekUrl('https://h/issues?view=made&repo=edge#x', 'all', ''), P.peekUrl('https://h/keys', 'edge', '')],
      plan: [P.plan(true, true, true), P.plan(false, true, true), P.plan(false, false, true), P.plan(true, true, false)],
      verdict: [P.verdict(true), P.verdict(false), P.verdict('later'), P.verdict(undefined), P.verdict(1)],
      step: [P.step(-1, 4, 1), P.step(-1, 4, -1), P.step(3, 4, 1), P.step(0, 4, -1), P.step(0, 0, 1)],
      hit: [P.hit('EdgeSquare edge', 'EDGE'), P.hit('관제소 watchdog', '엣지'), P.hit('x', ' ')]}));
    """)
    assert got["follows"] == [True, True, True, False, False, True, False, True, True]
    assert got["peek"] == ["https://h/issues?view=made&repo=all", "https://h/issues?repo=edge"]
    assert got["plan"] == ["refresh", "regrow", "probe", "none"]
    assert got["verdict"] == ["ok", "fail", "later", "unknown", "unknown"]
    assert got["step"] == [0, 3, 0, 3, -1]
    assert got["hit"] == [True, False, True]


def test_follow_renames_and_refetches_without_posting():
    """다른 칸에서 고른 범위를 따라간다(이슈 #20283 — 폰 단계 껍데기가 맨 칸에서 고른 뒤 다른 산 칸마다 부른다). 쿠키는 맨 칸이 이미 바꿨으니
    `POST /scope` 없이 이름을 갈고 본문을 다시 받고 메뉴 숫자를 묻는다. 같은 낱말이면 아무 일도 없다. 받지 못하면 「다시 받기」 줄이 서고,
    누르면 다시 받는다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues', refresh: Promise.resolve(true)});
      a.S.follow('edge', 'EdgeSquare'); await tick();
      var b = run({href: 'https://h/issues', refresh: Promise.resolve(true)});
      b.S.follow('watchdog', '관제소'); await tick();
      var c = run({href: 'https://h/issues', refresh: Promise.resolve(false)});
      c.S.follow('edge', 'EdgeSquare'); await tick();
      var cl = out(c);
      var line = c.body.children.filter(function(x){ return /scp-line/.test(x.className); })[0];
      line.children[1].onclick.forEach(function(f){ f(); }); await tick();
      console.log(JSON.stringify({a: out(a), b: out(b), c: cl, c2: out(c)}));
    })();
    """)
    a, b, c, c2 = got["a"], got["b"], got["c"], got["c2"]
    assert a["log"] == [["menu", True], ["bar"]] and a["refreshes"] == [["scope", True, ""]]
    assert a["word"] == "edge" and a["names"] == ["EdgeSquare", "EdgeSquare"] and a["line"] is None and a["went"] == []
    # 같은 문서의 따라오는 자리(띄우기 판 등)가 고치게 알린다 — 셸이 다시 퍼뜨리지 않게 by 'follow'(판 6 작업 3)
    assert a["events"] == [["wd:scope", {"word": "edge", "name": "EdgeSquare", "by": "follow"}]]
    assert b["log"] == [] and b["refreshes"] == [] and b["names"] == ["관제소", "관제소"] and b["events"] == []
    assert c["word"] == "edge" and c["line"] == {"cls": "scp-line bad", "role": "alert", "text": "EdgeSquare 목록을 받지 못했다",
                                                  "again": "다시 받기"}
    assert len(c2["refreshes"]) == 2 and not any(x[0] == "post" for x in c2["log"])


def test_relay_carry_rules():
    """사외 길 잇기(판 6 작업 2) — 같은 출처·접두 아래 모든 주소, GET `fetch` 만, 문서 주소의 `repo=` 갈기(「전체」는 뺀다)."""
    got = _run(r"""
    var P = run({href: 'https://h/issues'}).S.pure;
    console.log(JSON.stringify({
      all: [P.carryAll('/infra', 'edge', '', 'https://h/issues'), P.carryAll('/keys?x=1#k', 'none', '', 'https://h'),
            P.carryAll('/issues', 'all', '', 'https://h'), P.carryAll('/issues', '', '', 'https://h'),
            P.carryAll('#top', 'edge', '', 'https://h/issues?repo=edge'), P.carryAll('mailto:a@b', 'edge', '', 'https://h'),
            P.carryAll('/o/x', 'edge', '/o/x', 'https://h'), P.carryAll('/o/xy', 'edge', '/o/x', 'https://h'),
            P.carryAll('/merge?repo=all', 'edge', '', 'https://h'), P.carryAll('https://else/issues', 'edge', '', 'https://h')],
      get: [P.relayGet('/menu-counts', undefined, 'edge', '', 'https://h/issues'),
            P.relayGet('/menu-counts', {method: 'get'}, 'edge', '', 'https://h'),
            P.relayGet('/scope', {method: 'POST'}, 'edge', '', 'https://h'),
            P.relayGet(new URL('https://h/statusbar'), {}, 'edge', '', 'https://h'),
            P.relayGet({url: 'https://h/x'}, {}, 'edge', '', 'https://h')],
      href: [P.relayHref('https://h/issues?view=made&repo=edge#x', 'none'), P.relayHref('https://h/issues?repo=edge', 'all'),
             P.relayHref('https://h/merge', 'edge')]}));
    """)
    assert got["all"] == ["https://h/infra?repo=edge", "https://h/keys?x=1&repo=none#k", None, None, None, None,
                          "https://h/o/x?repo=edge", None, None, None]
    assert got["get"] == ["https://h/menu-counts?repo=edge", "https://h/menu-counts?repo=edge", None,
                          "https://h/statusbar?repo=edge", None]
    # 「전체」는 지우지 않고 `repo=all` 로 적는다(고침 2 N-1 — 뒤로 가기가 싣는 낡은 Referer 를 이긴다)
    assert got["href"] == ["https://h/issues?view=made&repo=none#x", "https://h/issues?repo=all", "https://h/merge?repo=edge"]


def test_relay_other_repo_routes_use_wdscope():
    """고침 2(N-2, 작업 3 리뷰 I-1) — `repo=` 를 다른 뜻으로 읽는 경로(SKIP)는 잇기·주소 갈기 모두 `wdscope=` 를 쓰고 그 경로의 `repo=` 는 건드리지
    않는다. 보통 경로는 종전대로 `repo=`. 접두 아래 경로도 같다."""
    got = _run(r"""
    var P = run({href: 'https://h/issues'}).S.pure;
    console.log(JSON.stringify({
      href: [P.relayHref('https://h/code?ref=main', 'none'), P.relayHref('https://h/secretary', 'undecided'),
             P.relayHref('https://h/code/files?repo=watchdog&path=a', 'all'), P.relayHref('https://h/code?wdscope=edge&repo=x', 'none'),
             P.relayHref('https://h/o/x/code?repo=w', 'edge', '/o/x'), P.relayHref('https://h/o/x/issues', 'edge', '/o/x'),
             P.relayHref('https://h/issues?repo=edge', 'none'), P.relayHref('https://h/codex?repo=a', 'none')],
      carry: [P.carryAll('/code', 'edge', '', 'https://h/issues'), P.carryAll('/code?repo=watchdog', 'edge', '', 'https://h'),
              P.carryAll('/code?wdscope=x', 'edge', '', 'https://h'), P.carryAll('/o/x/secretary/7', 'edge', '/o/x', 'https://h'),
              P.carryAll('/api/merge', 'all', '', 'https://h'), P.carryAll('/issues', 'edge', '', 'https://h')],
      key: [P.relayKey('/code', ''), P.relayKey('/code-inbox/targets', ''), P.relayKey('/o/x/api/merge', '/o/x'),
            P.relayKey('/issues', ''), P.relayKey('/codex', ''), P.relayKey('/o/x/issues', '/o/x')]}));
    """)
    assert got["href"] == ["https://h/code?ref=main&wdscope=none", "https://h/secretary?wdscope=undecided",
                           "https://h/code/files?repo=watchdog&path=a&wdscope=all", "https://h/code?wdscope=none&repo=x",
                           "https://h/o/x/code?repo=w&wdscope=edge", "https://h/o/x/issues?repo=edge",
                           "https://h/issues?repo=none", "https://h/codex?repo=none"]
    assert got["carry"] == ["https://h/code?wdscope=edge", "https://h/code?repo=watchdog&wdscope=edge", None,
                            "https://h/o/x/secretary/7?wdscope=edge", None, "https://h/issues?repo=edge"]
    assert got["key"] == ["wdscope", "wdscope", "wdscope", "repo", "repo", "repo"]


# ── 한 창 여러 칸(판 6 작업 3, r1 판단 53) ──────────────────────────────────

def test_desk_pane_reads_and_writes_its_scope_marker():
    """레일이 없는 데스크톱 칸 문서는 `<html data-scope-now>` 가 지금 낱말이다 — 따라가기가 그것으로 같은 낱말을 건너뛰고(되먹임 없음), 따라간 뒤
    표지를 간다. 표지 없이 판이 받은 낱말(없으면 「전체」)로 읽던 옛 길은 「전체」로 따라가는 칸을 건너뛰었다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues', now: 'watchdog', refresh: Promise.resolve(true)});
      a.S.follow('all', '전체'); await tick();
      var b = run({href: 'https://h/issues', now: 'all', refresh: Promise.resolve(true)});
      b.S.follow('all', '전체'); await tick();
      console.log(JSON.stringify({a: out(a, {now: a.html.attrs['data-scope-now']}), b: out(b, {now: b.html.attrs['data-scope-now']})}));
    })();
    """)
    assert got["a"]["now"] == "all" and got["a"]["refreshes"] == [["scope", True, ""]]
    assert got["b"]["now"] == "all" and got["b"]["refreshes"] == [] and got["b"]["events"] == []


def test_mirror_fixes_the_shell_without_refetching():
    """셸 문서 맞추기(`mirror`) — 이름을 갈고 메뉴 숫자·표시줄을 다시 묻는다. 셸에는 다시 받을 목록이 없어 받지 않고 `POST /scope` 도 없다.
    이미 그 낱말이면(셸에서 골랐다) 아무것도 안 한다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues?desk=1', refresh: Promise.resolve(true)});
      a.S.mirror('edge', 'EdgeSquare'); await tick();
      var b = run({href: 'https://h/issues?desk=1', refresh: Promise.resolve(true)});
      b.S.mirror('watchdog', '관제소'); await tick();
      console.log(JSON.stringify({a: out(a), b: out(b)}));
    })();
    """)
    a, b = got["a"], got["b"]
    assert a["word"] == "edge" and a["names"] == ["EdgeSquare", "EdgeSquare"]
    assert a["log"] == [["menu", True], ["bar"]] and a["refreshes"] == [] and a["went"] == [] and a["events"] == []
    assert b["log"] == [] and b["names"] == ["관제소", "관제소"]


def test_a_pick_in_the_shell_turns_the_panes_instead_of_refetching():
    """셸 문서(칸 창 목록을 건 `wdPane`)에서 고르면 — 데스크톱 레일 고르개 — 쿠키를 바꾼 뒤 다시 받기(셸을 통째 다시 싣던 받아 보기) 대신 칸마다
    따라가게 한다(`scopeFollow(칸 창, null, 낱말, 이름)`). 되면 숫자를 묻고 `wd:scope`(by 'pick')를 쏜다."""
    got = _run(r"""
    (async function(){
      var a = run({href: 'https://h/issues?desk=1', pane: 2, refresh: Promise.resolve(true)});
      a.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      console.log(JSON.stringify(out(a)));
    })();
    """)
    assert got["log"] == [["post", "/scope", "repo=edge&token=T"], ["fan", ["w1", "w2"], None, "edge", "EdgeSquare"], ["menu", True], ["bar"]]
    assert got["refreshes"] == [] and got["went"] == [] and got["word"] == "edge"
    assert got["events"] == [["wd:scope", {"word": "edge", "name": "EdgeSquare", "by": "pick"}]]


def test_picker_asks_for_the_pane_line_when_the_window_has_two_panes():
    """판은 그 창의 칸 수(셸이 건 `wdPane.paneCount` — 제 창이거나 위층)가 둘 이상이면 `?panes=<n>` 으로 받는다 — 바닥에 「이 창의 칸 모두가 같은
    저장소를 본다」가 선다(판단 53). 칸 하나·셸 밖은 질의 없이 받는다."""
    got = _run(r"""
    var a = run({href: 'https://h/issues', pane: 2}), b = run({href: 'https://h/issues', pane: 1}), c = run({href: 'https://h/issues'});
    [a, b, c].forEach(function(r){ r.S.open(); });
    console.log(JSON.stringify([a, b, c].map(function(r){ return r.log.filter(function(x){ return x[0] === 'get'; }).map(function(x){ return x[1]; }); })));
    """)
    assert got == [["/scope/picker?panes=2"], ["/scope/picker"], ["/scope/picker"]]


def test_desk_idle_pane_url_uses_the_same_helper():
    """작업 3 리뷰 I-1 — 데스크톱 셸의 쉬는 칸 깰 주소 갈기(web/desk.js `relayUrl`)도 scope.js 의 `relayHref` 하나를 쓴다. 코드 칸은 `wdscope=`,
    보통 칸은 `repo=`, 「전체」는 `repo=all` 이고 그 경로의 `repo=` 는 건드리지 않는다. 함수 원문을 desk.js 에서 떼어 잰다."""
    import re as _re
    m = _re.search(r"  function relayUrl\(u, word\)\{\n.*?\n  \}\n", str(ui.DESK_JS), _re.S)
    assert m, "web/desk.js 의 relayUrl 꼴이 바뀌었다"
    got = _run("var DESK = " + json.dumps(m.group(0)) + r""";
    var r = run({href: 'https://h/o/x/issues', base: '/o/x'});
    var relayUrl = new Function('window', 'location', 'URL', DESK + '; return relayUrl;')({wdScope: r.S, WD_BASE: '/o/x'}, {origin: 'https://h'}, URL);
    console.log(JSON.stringify([relayUrl('/o/x/code?ref=main', 'none'), relayUrl('/o/x/code?repo=watchdog#L3', 'all'),
      relayUrl('/o/x/issues?view=made', 'none'), relayUrl('/o/x/issues?repo=edge', 'all'), relayUrl('/o/x/secretary/7', 'edge')]));
    """)
    assert got == ["/o/x/code?ref=main&wdscope=none", "/o/x/code?repo=watchdog&wdscope=all#L3",
                   "/o/x/issues?view=made&repo=none", "/o/x/issues?repo=all", "/o/x/secretary/7?wdscope=edge"]



def test_desk_pane_back_stack_follows_the_pick():
    """이슈 #20333 — 사외 길에서 고르면 데스크톱 셸이 칸마다 「뒤로」 더미도 간다(web/desk.js `relayTab`). 앞 문서 주소(back)와 같은 문서
    자리(past, 절대 주소)는 산 칸·쉬는 칸 모두, 지금·깰 주소(url·rest.url)는 창이 없는 칸만 간다 — 산 칸 주소는 그 칸 문서가 따라가며 간다.
    창 기록 줄(`V`)과 칸 안 되돌리기 줄(`inner.list`)의 그 칸 주소도 간다(이슈 #20682) — 다른 칸의 것은 그대로다."""
    import re as _re
    src = str(ui.DESK_JS)
    m1 = _re.search(r"  function relayUrl\(u, word\)\{\n.*?\n  \}\n", src, _re.S)
    m2 = _re.search(r"  function relayTab\(t, word, live\)\{\n.*?\n  \}\n", src, _re.S)
    assert m1 and m2, "web/desk.js 의 relayUrl·relayTab 꼴이 바뀌었다"
    got = _run("var DESK = " + json.dumps(m1.group(0) + m2.group(0)) + r""";
    var r = run({href: 'https://h/o/x/issues', base: '/o/x'});
    var V = [{id: 1, u: '/issues?repo=edge'}, {id: 3, u: '/issues?repo=edge'}];
    var relayTab = new Function('window', 'location', 'URL', 'V', DESK + '; return relayTab;')({wdScope: r.S, WD_BASE: '/o/x'}, {origin: 'https://h'}, URL, V);
    function tab(id){ return {id: id, inner: {list: [{url: '/issues?repo=edge'}, null]}, url: '/decisions?view=all&repo=edge', rest: {url: '/decisions?view=all&repo=edge'},
      back: ['/issues?repo=edge&wdslot=1', '/code?repo=watchdog'], past: [{href: 'https://h/o/x/decisions?repo=edge#d3', state: 1}]}; }
    var live = tab(1), idle = tab(2);
    relayTab(live, 'watchdog', true); relayTab(idle, 'watchdog', false);
    console.log(JSON.stringify([live, idle, V]));
    """)
    back = ["/issues?repo=watchdog&wdslot=1", "/code?repo=watchdog&wdscope=watchdog"]
    past = [{"href": "https://h/o/x/decisions?repo=watchdog#d3", "state": 1}]
    inner = {"list": [{"url": "/issues?repo=watchdog"}, None]}
    assert got[0] == {"id": 1, "inner": inner, "url": "/decisions?view=all&repo=edge", "rest": {"url": "/decisions?view=all&repo=edge"}, "back": back, "past": past}
    assert got[1] == {"id": 2, "inner": inner, "url": "/decisions?view=all&repo=watchdog", "rest": {"url": "/decisions?view=all&repo=watchdog"}, "back": back, "past": past}
    assert got[2] == [{"id": 1, "u": "/issues?repo=watchdog"}, {"id": 3, "u": "/issues?repo=edge"}]


# ── 판 6 작업 3 고침 — 「안 정함 n」·빈 상태 링크도 칸에 퍼진다(리뷰 I-2), 플러그인 경로 SKIP(고침 2 걱정 1) ─────────────

_LINK = r"""
function link(o, label){
  var r = run(o);
  var at = {'data-scope-to': 'undecided', 'data-scope-url': '/scope', 'data-scope-token': 'T'};
  if (label) at['data-scope-label'] = label;
  var a = El('', at);
  a.href = 'https://h/issues?repo=undecided';
  var ev = {target: {closest: function(q){ return q === 'a[data-scope-to]' ? a : null; }}, button: 0, defaultPrevented: false,
    preventDefault: function(){ ev.defaultPrevented = true; }, stopPropagation: function(){}};
  r.L.click.forEach(function(h){ if (!h.cap) h.f(ev); });
  return r;
}
"""


def test_scope_to_link_tells_the_panes_like_a_pick():
    """`a[data-scope-to]` 로 바꾼 범위도 고르개 고름처럼 `wd:scope`(by 'pick', 이름은 서버가 단 `data-scope-label`)를 쏜다 — 셸이 다른 칸을
    따라가게 하고 셸 문서를 맞춘다(web/pane.js `hookScope`). 쿠키 길은 `POST /scope` 가 된 뒤·다시 싣기 전에 쏘고, 못 바꾸면(409·끊김) 쏘지 않는다.
    사외 길은 POST 없이 탭 주소를 간 뒤 쏘고 그 범위 주소로 간다."""
    got = _run(_LINK + r"""
    (async function(){
      var ok = link({href: 'https://h/issues'}, '안 정함'), bad = link({href: 'https://h/issues', posts: [409]}, '안 정함');
      var bare = link({href: 'https://h/issues'});
      var relay = link({href: 'https://h/issues?repo=edge', htmlAttrs: {'data-relay-scope': 'edge'}}, '안 정함');
      await tick();
      console.log(JSON.stringify({ok: out(ok), bad: out(bad), bare: out(bare), relay: out(relay, {mark: relay.html.attrs['data-relay-scope']})}));
    })();
    """)
    ok, bad, bare, relay = got["ok"], got["bad"], got["bare"], got["relay"]
    assert ok["log"] == [["post", "/scope", "repo=undecided&token=T"]] and ok["went"] == ["reload"]
    assert ok["events"] == [["wd:scope", {"word": "undecided", "name": "안 정함", "by": "pick"}]]
    assert bad["events"] == [] and bad["went"] == ["https://h/issues?repo=undecided"]
    assert bare["events"] == [["wd:scope", {"word": "undecided", "name": "", "by": "pick"}]]
    assert relay["log"] == [] and relay["mark"] == "undecided"                       # 사외 길 — POST 0, 탭 표지를 간다
    assert relay["events"] == [["wd:scope", {"word": "undecided", "name": "안 정함", "by": "pick"}]]
    assert relay["went"] == ["https://h/issues?repo=undecided"]


def test_pane_that_followed_a_scope_link_posts_its_next_pick():
    """리뷰 I-2 의 굳는 경우 — 칸 1 에서 「안 정함 n」을 누르면 칸 2 가 따라가(`follow`) 지금 낱말이 「안 정함」이 된다. 그래서 칸 2 에서 앞 범위
    (edge)를 다시 고르면 「같은 범위」로 판만 닫지 않고 `POST /scope` 를 보낸다. 고치기 전에는 칸 2 가 edge 로 남아 POST 가 빠지고 쿠키가
    「안 정함」으로 굳었다."""
    got = _run(_LINK + r"""
    (async function(){
      var one = link({href: 'https://h/issues', now: 'edge'}, '안 정함');
      var two = run({href: 'https://h/decisions', now: 'edge', root: true, regrow: true});
      await tick();
      one.events.forEach(function(e){ if (e[0] === 'wd:scope' && e[1].by === 'pick') two.S.follow(e[1].word, e[1].name); });
      await tick();
      var mid = two.html.attrs['data-scope-now'];
      two.S.change('edge', 'EdgeSquare'); await tick(); await tick();
      console.log(JSON.stringify({mid: mid, two: out(two)}));
    })();
    """)
    assert got["mid"] == "undecided"
    assert [x for x in got["two"]["log"] if x[0] == "post"] == [["post", "/scope", "repo=edge&token=T"]]


def test_plugin_skip_routes_join_the_relay_skip_list():
    """플러그인이 `reg.scope_skip` 으로 둔 경로(사외 길 문서의 `<html data-relay-skip="/gitbench …">`)도 SKIP 이다 — 잇기·주소 갈기가 `wdscope=`
    를 쓰고 그 경로의 `repo=` 는 건드리지 않는다. 표지가 없으면 핵심 목록 그대로다."""
    got = _run(r"""
    var A = run({href: 'https://h/issues', htmlAttrs: {'data-relay-scope': 'edge', 'data-relay-skip': '/gitbench /fakebench'}}).S.pure;
    var B = run({href: 'https://h/issues', htmlAttrs: {'data-relay-scope': 'edge'}}).S.pure;
    console.log(JSON.stringify({
      a: [A.relayKey('/gitbench', ''), A.relayKey('/o/x/gitbench/api/repos', '/o/x'), A.relayKey('/fakebench/1', ''), A.relayKey('/gitbenchx', ''),
          A.relayHref('https://h/gitbench?repo=watchdog', 'none'), A.carryAll('/gitbench', 'edge', '', 'https://h/issues'),
          A.relayKey('/code', ''), A.relayKey('/issues', '')],
      b: [B.relayKey('/gitbench', ''), B.relayHref('https://h/gitbench?repo=watchdog', 'none')]}));
    """)
    assert got["a"] == ["wdscope", "wdscope", "wdscope", "repo", "https://h/gitbench?repo=watchdog&wdscope=none",
                        "https://h/gitbench?wdscope=edge", "wdscope", "repo"]
    assert got["b"] == ["repo", "https://h/gitbench?repo=none"]
