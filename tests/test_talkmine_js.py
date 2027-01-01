"""web/talkmine.js — 내 글 오가기(이슈 #20071 Task 4). 앞부분은 순수 판단(`window.WDTalkMine` 의 merge·seq·step·pos·emptyLabel·
match·groups·pointCss·listHtml), 뒷부분은 화면에 붙이기(오가기 줄·가리킴 `<style id="tk-minept">`·앞 회차 이어 받기·제자리로·받기
실패·서랍 칸 수 맞춤·Task 5 모아 보기 시트/판·거르기). 정본은 `specs/2026-12-08-talk-mine-20071-mockups/decisions.md` 12절 5~13·결정 4·7·10·11.

`tests/test_talk_js.py` 의 대역 DOM 은 사건 거품·innerHTML 풀기·고르개 맞춤이 없어, 여기에 작은 DOM 을 따로 둔다(원장 판정 — 그 DOM
으로 못 그리는 행동은 집중 시험 파일을 더해도 된다). `root.scApi` 는 web/sessionchat.js 대신 부른 것을 적는 대역이다 — scApi 자체의
행동은 test_talk_js.py 가 진짜 sessionchat.js 로 잰다. node 가 없으면 건너뛴다."""
import json

import pytest

import ui
from test_sessionchat_js import _node

_HEAD = "var window = {};\n" + ui.TALKMINE_JS + "\nvar M = window.WDTalkMine;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


def _it(mid, **kw):
    base = {"mid": mid, "n": 1, "sid8": "aaaaaaaa", "created": "2026-12-08T10:00:00", "text": "글 " + mid, "files": [],
            "who": "내 글", "key": "m:" + mid, "gone": False, "round_at": "2026-12-08T09:00:00"}
    return {**base, **kw}


# ── 순수 판단 ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_merge_adds_sending_ones_at_the_end_and_server_wins_on_the_same_mid():
    srv = [_it("a"), _it("b")]
    r = _js("M.merge(" + json.dumps(srv) + ", [{mid: 'b', text: 'x', files: []}, {mid: 'c', text: '새 글', files: []},"
            " {mid: '', text: '아직', files: [{name: 'p.png', img: true}]}])")
    assert [x["mid"] for x in r[:3]] == ["a", "b", "c"]
    assert r[1]["text"] == "글 b" and not r[1].get("pending")
    assert r[2]["pending"] is True and r[2]["key"] == "m:c" and r[2]["gone"] is False and r[2]["n"] is None
    assert r[3]["pending"] is True and r[3]["text"] == "아직" and r[3]["mid"] and r[3]["key"] == ""
    assert len(r) == 4


def test_seq_puts_the_newest_first():
    r = _js("M.seq(" + json.dumps([_it("a"), _it("b"), _it("c")]) + ").map(function(x){ return x.mid; })")
    assert r == ["c", "b", "a"]


def test_step_walks_older_with_up_skips_gone_and_locks_at_the_ends():
    items = [_it("d"), _it("c", gone=True), _it("b"), _it("a")]      # seq 차례(새 것이 앞)
    r = _js(f"""(function(I){{ return [M.step(I, null, 'up'), M.step(I, null, 'down'), M.step(I, 'd', 'up'),
              M.step(I, 'b', 'down'), M.step(I, 'a', 'up'), M.step(I, 'd', 'down'), M.step(I, 'zz', 'up')]; }})({json.dumps(items)})""")
    assert r == ["d", None, "b", "d", None, None, None]


def test_step_from_null_skips_a_gone_newest():
    items = [_it("c", gone=True), _it("b")]
    assert _js(f"M.step({json.dumps(items)}, null, 'up')") == "b"


def test_pos_counts_from_the_newest_and_leaves_gone_out_of_the_denominator():
    items = [_it("d"), _it("c", gone=True), _it("b"), _it("a")]
    r = _js(f"(function(I){{ return [M.pos(I, 'd'), M.pos(I, 'b'), M.pos(I, 'a'), M.pos(I, 'c')]; }})({json.dumps(items)})")
    assert r == [{"n": 1, "m": 3}, {"n": 2, "m": 3}, {"n": 3, "m": 3}, {"n": 0, "m": 3}]


@pytest.mark.parametrize("files,want", [
    ([{"name": "a.png", "img": True}, {"name": "b.png", "img": True}], "그림 2장만 보냄"),
    ([{"name": "a.log", "img": False}], "파일 1개만 보냄"),
    ([{"name": "a.png", "img": True}, {"name": "a.log", "img": False}, {"name": "b.zip", "img": False}], "그림 1장 · 파일 2개만 보냄"),
    ([], "파일만 보냄")])
def test_empty_label(files, want):
    assert _js(f"M.emptyLabel({json.dumps(files)})") == want


def test_match_ignores_case_needs_every_word_and_takes_text_literally():
    it = _it("a", text="Deploy 로그를 봤다 (a.b*)")
    r = _js(f"""(function(x){{ return [M.match(x, 'deploy'), M.match(x, 'DEPLOY 로그'), M.match(x, '로그 없음'),
              M.match(x, 'a.b*'), M.match(x, 'a.c'), M.match(x, ''), M.match(x, '  ')]; }})({json.dumps(it)})""")
    assert r == [True, True, False, True, False, True, True]


def test_groups_heads_and_outside_round_last():
    items = [_it("e", n=2, round_at="2026-12-08T11:05:00"), _it("d", n=None, round_at=None),
             _it("c", n=2, round_at="2026-12-08T11:05:00"), _it("b", n=1, round_at="2026-12-07T09:30:00")]
    r = _js(f"M.groups({json.dumps(items)}).map(function(g){{ return [g.n, g.head, g.items.map(function(x){{ return x.mid; }})]; }})")
    assert r == [[2, "2회차 · 12-08 11:05 시작", ["e", "c"]], [1, "1회차 · 12-07 09:30 시작", ["b"]], [None, "회차 밖", ["d"]]]


def test_groups_put_sending_ones_into_the_newest_round():
    items = [{"mid": "pend:0", "n": None, "pending": True, "gone": False, "text": "", "files": []},
             _it("b", n=3, round_at="2026-12-08T11:05:00")]
    r = _js(f"M.groups({json.dumps(items)}).map(function(g){{ return [g.n, g.items.map(function(x){{ return x.mid; }})]; }})")
    assert r == [[3, ["pend:0", "b"]]]


def test_point_css_rings_the_bubble_or_the_whole_history_line_and_escapes_the_key():
    r = _js("""[M.pointCss('m:abc', false), M.pointCss('h:7', true), M.pointCss('h:"x\\\\y', true)]""")
    assert r[0] == '#sessionchat .sc-log>[data-k="m:abc"]>div:first-child{outline:2px solid var(--accent);outline-offset:2px}'
    assert r[1] == '#sessionchat .sc-log>[data-k="h:7"]{outline:2px solid var(--accent);outline-offset:2px}'
    assert r[2] == '#sessionchat .sc-log>[data-k="h:\\"x\\\\y"]{outline:2px solid var(--accent);outline-offset:2px}'


def test_land_is_16():
    assert _js("M.LAND") == 16


# ── 모아 보기 목록 꼴(순수) ───────────────────────────────────────────────────────────────────────────────────────────

def _list(items, cur=None, q="", st=""):
    return _js(f"M.listHtml(M.groups({json.dumps(items)}), {json.dumps(cur)}, {json.dumps(q)}, {json.dumps(st)})")


def test_list_html_head_filter_numbers_and_round_heads():
    items = [_it("c", n=2, round_at="2026-12-08T11:05:00", created="2026-12-08T11:30:00", text="셋째"),
             _it("b", n=1, round_at="2026-12-07T09:30:00", created="2026-12-07T10:15:00", text="둘째"),
             _it("a", n=1, round_at="2026-12-07T09:30:00", created="2026-12-07T09:40:00", text="첫째")]
    h = _list(items, cur="b")
    assert "<h2>내 글 목록</h2>" in h
    assert 'type="search"' in h and 'aria-label="내 글과 답 필터"' in h and "autofocus" not in h
    assert ">2회차 · 12-08 11:05 시작</h3>" in h and ">1회차 · 12-07 09:30 시작</h3>" in h
    assert h.index("셋째") < h.index("둘째") < h.index("첫째")
    assert [f'<span class="no">{n}</span>' in h for n in (1, 2, 3)] == [True] * 3
    assert h.index('<span class="no">1</span>') < h.index("셋째") < h.index('<span class="no">2</span>')
    assert '<span class="tm"><span>11:30</span><span>12-08</span></span>' in h
    cur = [x for x in h.split("<button")[1:] if 'aria-current="true"' in x]
    assert len(cur) == 1 and "둘째" in cur[0]


def test_list_html_numbers_skip_gone_and_follow_the_walk_order_even_for_outside_rounds():
    """번호는 오가기 줄의 n 과 같은 수 — 「회차 밖」 묶음이 아래에 서도 번호는 새 것 차례 그대로, 보관 지남은 번호가 없다."""
    items = [_it("d", n=None, round_at=None, text="밖 글"), _it("c", n=1, gone=True, text="옛 글"), _it("b", n=1, text="둘째")]
    h = _list(items)
    rows = h.split('<button type="button" class="ml-row"')[1:]
    assert 'class="no">2</span>' in rows[0] and "둘째" in rows[0]          # 묶음 차례는 회차 먼저, 밖은 맨 아래
    assert 'class="no">1</span>' in rows[1] and "밖 글" in rows[1]         # 번호는 새 것 차례 그대로
    assert 'class="no"></span>' in h.split("옛 글")[0].rsplit('class="ml-row', 1)[1]


def test_list_html_who_prefix_empty_label_image_icon_and_sending():
    items = [_it("e", text="", files=[{"id": 1, "name": "a.png", "img": True}], created=""),
             _it("d", who="이슈 기록에 남긴 글", text="기록 글"),
             _it("c", text="그림 글", files=[{"id": 2, "name": "b.png", "img": True}]),
             _it("b", text="", files=[]),
             {"mid": "pend:0", "n": None, "pending": True, "gone": False, "text": "보내는 글", "files": [], "who": "내 글", "created": ""}]
    h = _list([items[4]] + items[:4])
    assert '<span class="who">이슈 기록에 남긴 글</span>' in h
    assert h.count('class="who"') == 1
    assert '<span class="only">그림 1장만 보냄</span>' in h and '<span class="only">파일만 보냄</span>' in h
    assert h.index("그림 글") < h.index("</button>", h.index("그림 글")) and "image</span>" in h
    assert "보내는 중</span>" in h and h.index("보내는 글") < h.index("기록 글")


def test_list_html_gone_row_is_not_a_button_and_says_expired():
    h = _list([_it("b", gone=True, text="보관 글", created="2026-12-01T10:00:00"), _it("a")])
    gone = [x for x in h.split('class="ml-row') if "보관 글" in x][0]
    assert gone.startswith(" gone") and "<button" not in gone.split("</div>")[0]
    assert "보관 지남</span>" in gone and "data-mid" not in gone


def test_list_html_filter_marks_the_match_and_empty_result_has_a_clear_button():
    items = [_it("b", text="배포 로그를 봤다"), _it("a", text="다른 글")]
    h = _list(items, q="로그")
    assert "<mark>로그</mark>" in h and "다른 글" not in h and 'value="로그"' in h
    z = _list(items, q="없는말")
    assert "「없는말」 든 내 글이나 답이 없다" in z and 'data-mla="clear"' in z and "ml-row" not in z


def test_list_html_escapes_text_and_states():
    h = _list([_it("a", text="<b>x</b> & \"q\"")])
    assert "&lt;b&gt;x&lt;/b&gt; &amp; &quot;q&quot;" in h and "<b>x" not in h
    assert "내 글을 받는 중" in _list([], st="loading")
    e = _list([], st="error")
    assert "내 글 목록을 못 받았다" in e and 'data-mla="retry"' in e and "다시 받기" in e


# ── 화면에 붙이기 — 작은 DOM ─────────────────────────────────────────────────────────────────────────────────────────

_DOM = r"""
function N(tag){ this.tagName = String(tag).toUpperCase(); this.a = {}; this.children = []; this.parentNode = null; this.ls = {};
  this.hidden = false; this.style = {}; this.text = null; this.scrollTop = 0; }
N.prototype.getAttribute = function(k){ if (k === 'hidden') return this.hidden ? '' : null; return k in this.a ? this.a[k] : null; };
N.prototype.setAttribute = function(k, v){ if (k === 'hidden') { this.hidden = true; return; } this.a[k] = String(v); };
N.prototype.removeAttribute = function(k){ if (k === 'hidden') this.hidden = false; delete this.a[k]; };
N.prototype.hasAttribute = function(k){ return this.getAttribute(k) !== null; };
Object.defineProperty(N.prototype, 'id', {get: function(){ return this.a.id || ''; }, set: function(v){ this.a.id = v; }});
Object.defineProperty(N.prototype, 'className', {get: function(){ return this.a['class'] || ''; }, set: function(v){ this.a['class'] = v; }});
Object.defineProperty(N.prototype, 'classList', {get: function(){
  var n = this;
  function L(){ return (n.a['class'] || '').split(/\s+/).filter(Boolean); }
  return {contains: function(c){ return L().indexOf(c) >= 0; },
          add: function(c){ var l = L(); if (l.indexOf(c) < 0) l.push(c); n.a['class'] = l.join(' '); },
          remove: function(c){ n.a['class'] = L().filter(function(x){ return x !== c; }).join(' '); }};
}});
Object.defineProperty(N.prototype, 'dataset', {get: function(){
  var n = this;
  function k(p){ return 'data-' + String(p).replace(/[A-Z]/g, function(c){ return '-' + c.toLowerCase(); }); }
  return new Proxy({}, {get: function(t, p){ var v = n.a[k(p)]; return v === undefined ? undefined : v; },
                        set: function(t, p, v){ n.a[k(p)] = String(v); return true; }});
}});
Object.defineProperty(N.prototype, 'textContent', {
  get: function(){ return this.text !== null ? this.text : this.children.map(function(c){ return c.textContent; }).join(''); },
  set: function(v){ this.children = []; var t = new N('#text'); t.text = String(v); t.parentNode = this; this.children.push(t); }});
Object.defineProperty(N.prototype, 'innerHTML', {set: function(h){ this.children = []; parse(this, String(h)); }});
Object.defineProperty(N.prototype, 'firstElementChild', {get: function(){ return this.children.filter(function(c){ return c.text === null; })[0] || null; }});
N.prototype.appendChild = function(c){ if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; };
N.prototype.removeChild = function(c){ this.children = this.children.filter(function(x){ return x !== c; }); c.parentNode = null; return c; };
N.prototype.contains = function(o){ for (var x = o; x; x = x.parentNode) if (x === this) return true; return false; };
N.prototype.addEventListener = function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); };
N.prototype.dispatchEvent = function(e){ fire(this, e.type, e); return true; };
N.prototype.focus = function(){ doc.activeElement = this; };
N.prototype.matches = function(s){ return match1(this, s); };
N.prototype.closest = function(s){ for (var x = this; x && x.text === null; x = x.parentNode) if (match1(x, s)) return x; return null; };
N.prototype.querySelectorAll = function(s){ var out = []; (function walk(n){ n.children.forEach(function(c){ if (c.text !== null) return;
  if (match1(c, s)) out.push(c); walk(c); }); })(this); return out; };
N.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
/* 줄 자리 — 흐름 상자는 위 0·높이 500, `.sc-log` 줄 i 는 i*100 - 굴린 값 */
N.prototype.getBoundingClientRect = function(){
  if (this === env.body) return {top: 0, bottom: 500, height: 500};
  var p = this.parentNode, i = p ? p.children.indexOf(this) : 0;
  var top = p && p.classList.contains('sc-log') ? i * 100 - env.body.scrollTop : 0;
  return {top: top, bottom: top + 100, height: 100};
};
/* 하나짜리 고르개 — 꼬리표·#id·.class·[a]·[a=v]·[a="v"]·[a^="v"] 만 */
function match1(n, s){
  var m, rest = s, tag = /^[a-zA-Z]+/.exec(rest);
  if (tag) { if (n.tagName !== tag[0].toUpperCase()) return false; rest = rest.slice(tag[0].length); }
  while (rest) {
    if ((m = /^#([\w-]+)/.exec(rest))) { if (n.a.id !== m[1]) return false; }
    else if ((m = /^\.([\w-]+)/.exec(rest))) { if (!n.classList.contains(m[1])) return false; }
    else if ((m = /^\[([\w-]+)(\^?=)?(?:"((?:[^"\\]|\\.)*)"|([^\]]*))?\]/.exec(rest))) {
      var v = n.getAttribute(m[1]), want = m[3] !== undefined ? m[3].replace(/\\(.)/g, '$1') : m[4];
      if (v === null) return false;
      if (m[2] === '=' && v !== want) return false;
      if (m[2] === '^=' && v.indexOf(want) !== 0) return false;
    } else throw new Error('고르개를 못 읽는다: ' + s);
    rest = rest.slice(m[0].length);
  }
  return true;
}
/* 작은 HTML 풀기 — 여는·닫는 꼬리표와 글. 홑꼬리표는 없다고 본다(시험 조각에 안 쓴다) */
function parse(root, h){
  var cur = root, re = /<\/([a-z0-9]+)\s*>|<([a-z0-9]+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|([^<]+)/gi, m;
  while ((m = re.exec(h))) {
    if (m[1]) { cur = cur.parentNode || root; continue; }
    if (m[4]) { var t = new N('#text'); t.text = m[4].replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
      t.parentNode = cur; cur.children.push(t); continue; }
    var el = new N(m[2]), ar = /([\w-]+)(?:="([^"]*)")?/g, x;
    while ((x = ar.exec(m[3]))) el.setAttribute(x[1], x[2] === undefined ? '' : x[2].replace(/&quot;/g, '"').replace(/&amp;/g, '&'));
    cur.appendChild(el);
    if (!/^(input|br|img)$/i.test(m[2])) cur = el;
  }
}
/* 사건 — 대상에서 뿌리까지 거품, 이어 문서 */
function fire(t, type, o){
  var e = Object.assign({type: type, target: t, defaultPrevented: false, stopped: false, detail: 0}, o || {});
  e.preventDefault = function(){ e.defaultPrevented = true; };
  e.stopPropagation = function(){ e.stopped = true; };
  for (var x = t; x && !e.stopped; x = x.parentNode) (x.ls[type] || []).slice().forEach(function(f){ f.call(x, e); });
  if (!e.stopped) (doc.ls[type] || []).slice().forEach(function(f){ f(e); });
  return e;
}
var doc = {activeElement: null, ls: {}, addEventListener: function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); },
           createElement: function(t){ return new N(t); }, getElementById: function(){ return null; }};
var document = doc;
var env = {};
/* 받기 대역 — 부른 주소를 적고, 시험이 답을 준다 */
var fetches = [];
function fetch(url, opt){ return new Promise(function(res, rej){ fetches.push({url: url, res: res, rej: rej}); }); }
function reply(i, status, body){
  var f = fetches[i];
  f.res({status: status, ok: status >= 200 && status < 300, json: function(){ return Promise.resolve(body); }});
}
function flush(){ return new Promise(function(r){ setTimeout(r, 0); }); }
window.CustomEvent = function(type, o){ this.type = type; this.detail = o && o.detail; };
window.matchMedia = function(){ return {matches: !!env.phone}; };

/* 대화 면 한 벌 — 흐름(`.sc-body` > `.sc-frag` > `.sc-log`)·바닥 칸(경고 줄·오가기 줄 그릇·넓은 창 단추·＋·서랍). `keys` 는 흐름 줄 열쇠 */
function page(o){
  o = o || {};
  env.phone = o.phone !== false;
  var root = new N('div');
  root.innerHTML = '<div id="sessionchat" class="sc talk" data-flow="/x/issues/7/talk/flow">'
    + '<div class="sc-body"><div class="sc-frag" data-mine="' + (o.mine === undefined ? 2 : o.mine) + '" data-mine-v="' + (o.v || '2:9:t')
    + '"><div class="sc-log"></div></div></div>'
    + '<div class="sc-dockwrap"><div class="tk-subrow"><div class="sc-subslot"></div><div class="tk-mined">'
    + '<button type="button" class="btn ghost" data-act="mine-list">내 글 목록</button>'
    + '<button type="button" class="btn ghost" data-act="mine-last">마지막 내 글</button></div></div>'
    + '<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" role="group" aria-label="내 글" hidden></div>'
    + '<form class="sc-form"><button type="button" class="tk-plus">+</button>'
    + '<div class="tk-drawer" hidden><button type="button" class="tk-dt" data-d="list" data-act="mine-list">내 글 목록</button>'
    + '<button type="button" class="tk-dt" data-d="last" data-act="mine-last">마지막 내 글</button></div></form></div></div>';
  var r = root.firstElementChild;
  env.root = r; env.body = r.querySelector('.sc-body'); env.log = r.querySelector('.sc-log'); env.frag = r.querySelector('.sc-frag');
  rows(o.keys || []);
  env.calls = [];
  var pends = o.pends || [];
  env.befores = o.befores || 0;
  r.scApi = {body: env.body,
    from: function(c){ env.calls.push(['from', c]); },
    unfold: function(s){ env.calls.push(['unfold', s]); },
    earlier: function(s){ env.calls.push(['earlier', s]); if (env.befores > 0) { env.befores--; return true; } return false; },
    pends: function(){ return pends; },
    composeHold: function(on){ env.calls.push(['hold', on]); if (on) r.classList.add('tk-hold'); else r.classList.remove('tk-hold'); },
    toLine: function(el, off){ env.calls.push(['line', el.getAttribute('data-k'), off]);
      env.body.scrollTop += el.getBoundingClientRect().top - env.body.getBoundingClientRect().top - (off || 0); return true; },
    toEnd: function(){ env.calls.push(['end']); },
    state: function(){ return {}; }};
  window.WDTalkMine.bind(r);
  return r;
}
/* 흐름 줄을 새 노드로 다시 그린다 — 1초 갱신이 줄 노드를 갈아 끼우는 것과 같다 */
function rows(keys){
  env.log.children = [];
  keys.forEach(function(k){
    var d = new N('div'); d.setAttribute('class', /^s:/.test(k) ? 'seam' : /^m:/.test(k) ? 'ln mine' : 'ln hist'); d.setAttribute('data-k', k);
    if (/^f:/.test(k)) d.setAttribute('data-fold', k.slice(2));
    var inner = new N('div'); d.appendChild(inner);
    env.log.appendChild(d);
  });
}
function q(s){ return env.root.querySelector(s); }
function click(el){ return fire(el, 'click', {detail: 1}); }
function key(el, k, shift){ return fire(el, 'keydown', {key: k, shiftKey: !!shift}); }
function state(){ return env.root.dispatchEvent({type: 'tk:state'}); }
function frag(){ return env.root.dispatchEvent({type: 'tk:frag'}); }
function pos(){ var p = q('.tk-mpos'); return p ? p.textContent.replace(/progress_activity/, '').trim() : null; }
function pt(){ var s = q('#tk-minept'); return s ? s.textContent : null; }
function it(mid, o){ return Object.assign({mid: mid, n: 1, sid8: 'aaaaaaaa', created: '2026-12-08T10:00:00', text: '글', files: [],
  who: '내 글', key: 'm:' + mid, gone: false, round_at: '2026-12-08T09:00:00'}, o || {}); }
/* 셸 시트 대역(`web/sheet.js` `esqSheet`) — 연 html 을 `.sheet` 노드에 풀어 담는다. 닫아도 내용은 남는다(진짜 `fill` 과 같다). 이 노드는
   뿌리 밖이라 사건은 문서까지만 거품이 오른다 */
function shell(){
  env.sheet = null; env.sheetOpen = false; env.sh = [];
  window.esqSheet = {
    open: function(html, o){ var n = new N('div'); n.setAttribute('class', 'sheet'); n.innerHTML = html; env.sheet = n; env.sheetOpen = true;
      env.onClose = o && o.onClose; env.sh.push(['open', o && o.label, html]); return true; },
    close: function(how){ env.sh.push(['close']); env.sheetOpen = false; if (env.onClose) env.onClose(how); },
    isOpen: function(){ return env.sheetOpen; }};
  doc.querySelector = function(){ return env.sheet ? env.sheet.querySelector('.tk-ml') : null; };
}
function rowsOf(host){ return host.querySelectorAll('.ml-row'); }
function listItems(){ return [it('a', {text: '첫째 글', created: '2026-12-08T09:40:00'}), it('b', {text: '둘째 로그', created: '2026-12-08T10:15:00'})]; }
"""


def _run(scenario):
    return _node("var window = {};\n" + _DOM + ui.TALKMINE_JS + "\n(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_last_goes_and_shows_nav():
    """서랍 「마지막 내 글」 → 목록을 처음 받고(`/flow` → `/mine`, 처음은 빈 `v`) 마지막 내 글로 간다 — 오가기 줄이 서고 위치 글
    「내 글 1/2」, 작성 줄은 `tk-hold`, 가리킴 style 은 그 열쇠, 초점은 ↑, 도착은 흐름 위 끝에서 16px."""
    r = _run("""var root = page({keys: ['s:aaaaaaaa', 'm:a', 'h:1', 'm:b', 'h:2']});
      root.scApi.body.scrollTop = 300;
      click(q('.tk-drawer').querySelector('[data-d=last]'));
      var url = fetches[0].url;
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      return {url: url, nav: q('.tk-mnav').hidden, pos: pos(), hold: root.classList.contains('tk-hold'), pt: pt(),
              focus: doc.activeElement && doc.activeElement.getAttribute('data-mn'), line: env.calls.filter(function(c){ return c[0] === 'line'; }),
              top: env.body.scrollTop};""")
    assert r["url"] == "/x/issues/7/talk/mine?v="
    assert r["nav"] is False and r["pos"] == "내 글 1/2" and r["hold"] is True
    assert r["pt"] == '#sessionchat .sc-log>[data-k="m:b"]>div:first-child{outline:2px solid var(--accent);outline-offset:2px}'
    assert r["focus"] == "up" and r["line"] == [["line", "m:b", 16]] and r["top"] == 284


def test_nav_markup_labels_and_end_lock():
    r = _run("""var root = page({keys: ['m:a', 'm:b']});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      var nav = q('.tk-mnav'), b = function(m){ return nav.querySelector('[data-mn=' + m + ']'); };
      var out = {labels: ['close', 'home', 'list', 'up', 'down'].map(function(m){ return [b(m).getAttribute('aria-label'), b(m).textContent]; }),
                 first: [b('up').getAttribute('aria-disabled'), b('down').getAttribute('aria-disabled')]};
      click(b('up'));
      out.second = [pos(), b('up').getAttribute('aria-disabled'), b('down').getAttribute('aria-disabled'), pt()];
      click(b('up'));
      out.locked = pos();
      key(b('down'), 'Enter', true);
      out.shift = pos();
      key(b('up'), 'Enter');
      out.enter = pos();
      return out;""")
    assert r["labels"] == [["오가기 끄기 — 이 자리에 머문다", "close"], [None, "제자리로"], [None, "목록"],
                           ["더 앞 내 글", "arrow_upward"], ["더 뒤 내 글", "arrow_downward"]]
    assert r["first"] == ["false", "true"]
    assert r["second"][:3] == ["내 글 2/2", "true", "false"] and '"m:a"' in r["second"][3]
    assert r["locked"] == "내 글 2/2"
    assert r["shift"] == "내 글 1/2" and r["enter"] == "내 글 2/2"


def test_point_survives_node_swap():
    r = _run("""var root = page({keys: ['m:a', 'm:b']});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      var before = pt();
      rows(['m:a', 'm:b', 'h:3']); state(); frag();
      return [before, pt(), root.querySelectorAll('#tk-minept').length,
              env.log.children.map(function(x){ return [x.getAttribute('class'), Object.keys(x.a).sort().join(',')]; })];""")
    assert r[0] == r[1] and '"m:b"' in r[1] and r[2] == 1
    assert r[3] == [["ln mine", "class,data-k"], ["ln mine", "class,data-k"], ["ln hist", "class,data-k"]]


def test_history_only_line_gets_the_whole_line_ring():
    r = _run("""var root = page({keys: ['m:a', 'h:9']});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b', {key: 'h:9'})]}); await flush();
      return pt();""")
    assert r == '#sessionchat .sc-log>[data-k="h:9"]{outline:2px solid var(--accent);outline-offset:2px}'


def test_go_loads_older_until_key_appears():
    """목표 열쇠가 흐름에 없고 그 회차 이음매도 없으면 `scApi.from('s:<sid8>')` — 받는 동안 위치 글은 「1회차 받는 중」이고 테는
    걷는다. 조각이 와서 줄이 생기면 도착."""
    r = _run("""var root = page({keys: ['s:bbbbbbbb', 'm:b']});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a', {n: 1, sid8: 'aaaaaaaa'}), it('b', {n: 2, sid8: 'bbbbbbbb'})]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      var out = {calls: env.calls.filter(function(c){ return c[0] === 'from'; }), pos: pos(), pt: pt(),
                 icon: q('.tk-mpos').textContent.indexOf('progress_activity') >= 0};
      click(q('.tk-mnav').querySelector('[data-mn=down]'));          /* 받는 동안 ↑↓ 는 안 돈다 */
      out.still = pos();
      state();                                                       /* 조각 아닌 상태 사건 — 그대로 기다린다 */
      out.wait = [pos(), env.calls.filter(function(c){ return c[0] === 'from'; }).length];
      rows(['s:aaaaaaaa', 'm:a', 's:bbbbbbbb', 'm:b']); frag();
      out.after = [pos(), pt(), env.calls.filter(function(c){ return c[0] === 'line'; }).pop()];
      return out;""")
    assert r["calls"] == [["from", "s:aaaaaaaa"]] and r["pos"] == "1회차 받는 중" and r["pt"] == "" and r["icon"]
    assert r["still"] == "1회차 받는 중"
    assert r["wait"] == ["1회차 받는 중", 1]
    assert r["after"][0] == "내 글 2/2" and '"m:a"' in r["after"][1] and r["after"][2] == ["line", "m:a", 16]


def test_cut_front_widens_three_steps_then_warns():
    r = _run("""var root = page({keys: ['s:aaaaaaaa', 'm:b'], befores: 5});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      var n0 = env.calls.filter(function(c){ return c[0] === 'earlier'; }).length;
      frag(); frag(); frag();
      return {n0: n0, n: env.calls.filter(function(c){ return c[0] === 'earlier'; }).length, warn: [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent],
              pos: pos(), pt: pt(), seam: env.calls.filter(function(c){ return c[0] === 'line'; }).pop()};""")
    assert r["n0"] == 1 and r["n"] == 3
    assert r["warn"][0] is False and r["warn"][1].endswith("이 글이 있는 앞부분이 길어 흐름에 다 못 실었다 — 목록에서 글을 읽는다")
    assert r["pos"] == "내 글 2/2" and r["pt"] == "" and r["seam"] == ["line", "s:aaaaaaaa", 16]


def test_seam_without_its_front_loads_that_round_once():
    """이음매는 있는데 줄도 잘린 앞부분 단추도 없다(이슈 #20263) — 창이 뒤 회차부터라 겹쳐 돈 앞 회차가 창 시작 뒤 줄만 실린 꼴이다.
    경고 대신 그 회차부터(`from('s:<sid8>')`) 한 번 받고, 줄이 생기면 도착한다. 받아도 없으면 그때 경고하고 다시 받지 않는다."""
    r = _run("""var root = page({keys: ['s:aaaaaaaa', 's:bbbbbbbb', 'm:b']});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b', {n: 2, sid8: 'bbbbbbbb'})]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      var froms = function(){ return env.calls.filter(function(c){ return c[0] === 'from'; }); };
      var out = {first: [froms(), pos(), q('.tk-mwarn').hidden]};
      rows(['s:aaaaaaaa', 'm:a', 's:bbbbbbbb', 'm:b']); frag();
      out.after = [pos(), pt(), env.calls.filter(function(c){ return c[0] === 'line'; }).pop(), q('.tk-mwarn').hidden];
      return out;""")
    assert r["first"] == [[["from", "s:aaaaaaaa"]], "1회차 받는 중", True]
    assert r["after"][0] == "내 글 2/2" and '"m:a"' in r["after"][1] and r["after"][2] == ["line", "m:a", 16] and r["after"][3] is True


def test_seam_without_its_front_warns_after_one_load():
    r = _run("""var root = page({keys: ['s:aaaaaaaa', 'm:b']});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      frag(); frag();
      return {from: env.calls.filter(function(c){ return c[0] === 'from'; }), earlier: env.calls.filter(function(c){ return c[0] === 'earlier'; }).length,
              warn: [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent], pos: pos()};""")
    assert r["from"] == [["from", "s:aaaaaaaa"]] and r["earlier"] == 2
    assert r["warn"][0] is False and r["warn"][1].endswith("이 글이 있는 앞부분이 길어 흐름에 다 못 실었다 — 목록에서 글을 읽는다")
    assert r["pos"] == "내 글 2/2"


def test_folded_batch_unfolds_before_landing_and_unknown_round_warns():
    r = _run("""var root = page({keys: ['m:b', 'f:cccccccc']});
      env.log.children[1].setAttribute('data-k', 'm:c');
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '3:9:t', items: [it('a', {n: null, key: 'm:a'}), it('b'), it('c')]}); await flush();
      var out = {unfold: env.calls.filter(function(c){ return c[0] === 'unfold'; })};
      click(q('.tk-mnav').querySelector('[data-mn=up]')); click(q('.tk-mnav').querySelector('[data-mn=up]'));
      out.warn = q('.tk-mwarn').textContent; out.pos = pos(); out.from = env.calls.filter(function(c){ return c[0] === 'from'; }).length;
      return out;""")
    assert r["unfold"] == [["unfold", "cccccccc"]]
    assert r["warn"].endswith("이 글이 어느 회차인지 못 찾았다") and r["pos"] == "내 글 3/3" and r["from"] == 0


def test_second_press_while_loading_is_ignored():
    r = _run("""var root = page({keys: ['m:a', 'm:b']});
      click(q('[data-act=mine-last]')); click(q('.tk-drawer').querySelector('[data-d=last]'));
      var n = fetches.length;
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      return [n, fetches.length, pos()];""")
    assert r == [1, 1, "내 글 1/2"]


def test_back_to_place_restores_scroll():
    r = _run("""var root = page({keys: ['m:a', 'h:1', 'h:2', 'm:b', 'h:3', 'h:4']});
      env.body.scrollTop = 250;
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      var moved = env.body.scrollTop;
      env.phone = true;
      click(q('.tk-mnav').querySelector('[data-mn=home]'));
      var out = {moved: moved, top: env.body.scrollTop, nav: q('.tk-mnav').hidden, hold: root.classList.contains('tk-hold'), pt: pt(),
                 focus: doc.activeElement && doc.activeElement.getAttribute('class')};
      /* × 는 지금 자리에서 끈다, Esc 도 같다 — 넓은 창이면 초점은 모델 줄 「마지막 내 글」 */
      env.phone = false;
      click(q('[data-act=mine-last]')); await flush();
      env.body.scrollTop = 77;
      key(q('.tk-mnav').querySelector('[data-mn=up]'), 'Escape');
      out.esc = [env.body.scrollTop, q('.tk-mnav').hidden, doc.activeElement && doc.activeElement.getAttribute('data-act')];
      return out;""")
    assert r["moved"] == -16 and r["top"] == 250 and r["nav"] is True and r["hold"] is False and r["pt"] == ""
    assert r["focus"] == "tk-plus"
    assert r["esc"] == [77, True, "mine-last"]


def test_back_to_place_finds_the_same_row_after_older_rounds_were_inserted_above():
    """오가기 동안 앞 회차를 받아(`from`) 흐름 위에 줄이 끼면(`keepView` 가 그만큼 굴린 값을 옮긴다) 처음 굴린 값은 다른 줄이다 —
    「제자리로」는 시작할 때 보던 첫 줄을 열쇠로 찾아 같은 어긋남(줄 위 끝이 상자 위 끝에서 -30)으로 돌린다."""
    r = _run("""var root = page({keys: ['s:bbbbbbbb', 'h:1', 'h:2', 'm:b', 'h:3', 'h:4']});
      env.body.scrollTop = 130;                                      /* 보던 첫 줄 h:1(위 끝 -30) */
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a', {n: 1, sid8: 'aaaaaaaa'}), it('b', {n: 2, sid8: 'bbbbbbbb'})]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      rows(['s:aaaaaaaa', 'm:a', 'h:0', 's:bbbbbbbb', 'h:1', 'h:2', 'm:b', 'h:3', 'h:4']); env.body.scrollTop += 300; frag();
      var arrived = pt();
      click(q('.tk-mnav').querySelector('[data-mn=home]'));
      return {arrived: arrived, top: env.body.scrollTop, h1: env.log.children[4].getBoundingClientRect().top,
              last: env.calls.filter(function(c){ return c[0] === 'line'; }).pop()};""")
    assert '"m:a"' in r["arrived"]
    assert r["last"] == ["line", "h:1", -30] and r["h1"] == -30 and r["top"] == 430


def test_back_to_place_at_the_bottom_goes_to_the_end_and_a_lost_row_uses_the_raw_value():
    """맨 아래에서 시작했으면 「제자리로」는 `toEnd`(그대로). 보던 줄이 흐름에서 사라졌으면 처음 굴린 값으로 돌린다."""
    r = _run("""var root = page({keys: ['m:a', 'h:1', 'h:2', 'm:b']});
      env.body.scrollHeight = 400; env.body.clientHeight = 300; env.body.scrollTop = 100;
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      click(q('.tk-mnav').querySelector('[data-mn=home]'));
      var out = {end: env.calls.filter(function(c){ return c[0] === 'end'; }).length};
      env.body.scrollHeight = 2000; env.body.scrollTop = 250;
      click(q('[data-act=mine-last]')); await flush();
      rows(['m:x', 'm:a', 'h:9', 'm:b']);                             /* 보던 줄 h:2 가 없어졌다 */
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      click(q('.tk-mnav').querySelector('[data-mn=home]'));
      out.top = env.body.scrollTop; out.line = env.calls.filter(function(c){ return c[0] === 'line'; }).pop();
      return out;""")
    assert r["end"] == 1
    assert r["top"] == 250 and r["line"] == ["line", "m:a", 16]


def test_session_view_finds_a_shared_thread_message_by_its_bubble_key():
    """`?session=` 로 본 면 — 서버 목록의 열쇠는 이력 줄(`h:…`)인데 흐름은 같은 글을 말풍선 `m:<mid>` 로 그렸다. 열쇠로 못 찾으면
    `m:<mid>` 로 한 번 더 찾아 넓히기 없이 도착하고, 가리킴도 그 말풍선이다."""
    r = _run("""var root = page({keys: ['s:aaaaaaaa', 'm:a', 'm:b'], befores: 5});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a', {key: 'h:77'}), it('b')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      return {pos: pos(), pt: pt(), warn: q('.tk-mwarn').hidden, earlier: env.calls.filter(function(c){ return c[0] === 'earlier'; }).length,
              line: env.calls.filter(function(c){ return c[0] === 'line'; }).pop()};""")
    assert r["pos"] == "내 글 2/2" and r["warn"] is True and r["earlier"] == 0
    assert r["pt"] == '#sessionchat .sc-log>[data-k="m:a"]>div:first-child{outline:2px solid var(--accent);outline-offset:2px}'
    assert r["line"] == ["line", "m:a", 16]


def test_fetch_fail_warns():
    r = _run("""var root = page({keys: ['m:a']});
      click(q('[data-act=mine-last]'));
      fetches[0].rej(new Error('x')); await flush();
      var out = {warn: [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent], nav: q('.tk-mnav').hidden, hold: root.classList.contains('tk-hold')};
      click(q('.tk-plus'));
      out.cleared = q('.tk-mwarn').hidden;
      click(q('[data-act=mine-last]'));
      out.again = fetches.length;
      reply(1, 500, null); await flush();
      out.fail2 = q('.tk-mwarn').textContent;
      return out;""")
    assert r["warn"][0] is False and r["warn"][1].endswith("내 글 목록을 못 받았다 — 다시 누른다")
    assert r["nav"] is True and r["hold"] is False and r["cleared"] is True
    assert r["again"] == 2 and r["fail2"].endswith("내 글 목록을 못 받았다 — 다시 누른다")


def test_all_gone_hides_last():
    r = _run("""var root = page({keys: ['m:a'], mine: 2});
      click(q('[data-act=mine-last]'));
      reply(0, 200, {v: '2:9:t', items: [it('a', {gone: true}), it('b', {gone: true})]}); await flush();
      var d = q('.tk-drawer');
      return [q('.tk-mnav').hidden, d.querySelector('[data-d=last]').hidden, d.querySelector('[data-d=list]').hidden,
              q('.tk-mined').hidden, q('.tk-mined').querySelector('[data-act=mine-last]').hidden];""")
    assert r == [True, True, False, False, True]


def test_mine_count_zero_hides_and_one_shows_the_tiles():
    r = _run("""var root = page({keys: [], mine: 0});
      state();
      var d = q('.tk-drawer'), out = [[d.querySelector('[data-d=last]').hidden, d.querySelector('[data-d=list]').hidden, q('.tk-mined').hidden]];
      env.frag.setAttribute('data-mine', '1'); env.frag.setAttribute('data-mine-v', '1:3:t'); frag();
      out.push([d.querySelector('[data-d=last]').hidden, d.querySelector('[data-d=list]').hidden, q('.tk-mined').hidden]);
      return out;""")
    assert r == [[True, True, True], [False, False, False]]


def test_version_change_refetches_and_moves_the_pointer_when_the_line_vanishes():
    r = _run("""var root = page({keys: ['m:a', 'm:b', 'm:c']});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '3:9:t', items: [it('a'), it('b'), it('c')]}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=up]'));
      var before = [pos(), pt()];
      env.frag.setAttribute('data-mine-v', '2:9:u'); frag();
      var url = fetches[1] && fetches[1].url;
      reply(1, 200, {v: '2:9:u', items: [it('a'), it('c')]}); await flush();
      var after = [pos(), pt()];
      env.frag.setAttribute('data-mine-v', '0::'); frag();
      reply(2, 200, {v: '0::', items: []}); await flush();
      return {before: before, url: url, after: after, off: [q('.tk-mnav').hidden, root.classList.contains('tk-hold')]};""")
    assert r["before"][0] == "내 글 2/3" and '"m:b"' in r["before"][1]
    assert r["url"] == "/x/issues/7/talk/mine?v=3%3A9%3At"
    assert r["after"][0] == "내 글 2/2" and '"m:a"' in r["after"][1]
    assert r["off"] == [True, False]


def test_sending_bubble_counts_and_list_hook_fires():
    r = _run("""var root = page({keys: ['m:a'], pends: [{mid: '', text: '보내는 중 글', files: []}]});
      var hooks = 0; root.addEventListener('tk:mine-list', function(){ hooks++; });
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '1:9:t', items: [it('a')]}); await flush();
      var p = pos();
      click(q('.tk-mnav').querySelector('[data-mn=list]'));
      click(q('.tk-mined').querySelector('[data-act=mine-list]'));
      return [p, hooks, pt()];""")
    assert r == ["내 글 1/2", 2, ""]


# ── 모아 보기 — 폰 시트·넓은 창 판·거르기 ───────────────────────────────────────────────────────────────────────────────

def test_list_opens_sheet_on_phone_without_moving_the_flow():
    """서랍 「내 글 목록」 → 셸 시트(`esqSheet.open`, 이름 「내 글 목록」)가 먼저 「받는 중」으로 열리고, 목록이 오면 줄이 선다. 흐름은 안
    움직이고(굴림·도착 호출 없음) 오가기 줄도 안 켜진다. 폰은 거르기 칸에 초점을 주지 않는다."""
    r = _run("""shell();
      var root = page({keys: ['m:a', 'm:b']});
      root.scApi.body.scrollTop = 300;
      click(q('.tk-drawer').querySelector('[data-d=list]'));
      var first = env.sh[0], url = fetches[0].url;
      reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      var host = env.sheet.querySelector('.tk-ml');
      return {call: [first[0], first[1], first[2].indexOf('받는 중') >= 0], url: url, rows: rowsOf(host).map(function(x){ return x.getAttribute('data-mid'); }),
              nums: host.querySelectorAll('.no').map(function(x){ return x.textContent; }), nav: q('.tk-mnav').hidden, top: env.body.scrollTop,
              lines: env.calls.filter(function(c){ return c[0] === 'line' || c[0] === 'hold'; }), focus: doc.activeElement,
              keep: root.tkMine.state.keep, panel: !!q('.tk-mlist')};""")
    assert r["call"] == ["open", "내 글 목록", True] and r["url"] == "/x/issues/7/talk/mine?v="
    assert r["rows"] == ["b", "a"] and r["nums"] == ["1", "2"]
    assert r["nav"] is True and r["top"] == 300 and r["lines"] == [] and r["focus"] is None and r["keep"] is True and r["panel"] is False


def test_list_opens_panel_on_wide_and_closes_by_outside_esc_and_x():
    r = _run("""shell();
      var root = page({keys: ['m:a', 'm:b'], phone: false});
      var opener = q('.tk-mined').querySelector('[data-act=mine-list]');
      opener.focus(); click(opener); reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      var p = q('.tk-mlist'), out = {sheet: env.sh.length, panels: root.querySelectorAll('.tk-mlist').length, hidden: p.hidden,
        rows: rowsOf(p).length, focus: doc.activeElement && doc.activeElement.getAttribute('data-mlq'), role: p.getAttribute('role'), label: p.getAttribute('aria-label')};
      click(opener); out.again = [root.querySelectorAll('.tk-mlist').length, p.hidden, fetches.length];
      click(p.querySelector('h2')); out.inside = p.hidden;
      env.body.focus(); click(env.body); out.outside = [p.hidden, root.tkMine.state.keep, doc.activeElement === env.body];
      opener.focus(); click(opener); out.reopen = [p.hidden, rowsOf(p).length];
      key(q('.ml-q'), 'Escape'); out.esc = [p.hidden, doc.activeElement === opener];
      click(opener); click(p.querySelector('.ml-x')); out.x = p.hidden;
      click(opener); click(q('.tk-mnav') ? q('.tk-mnav').querySelector('[data-mn=close]') : env.body); out.sib = p.hidden;
      return out;""")
    assert r["sheet"] == 0 and r["panels"] == 1 and r["hidden"] is False and r["rows"] == 2 and r["focus"] == "1"
    assert r["role"] == "dialog" and r["label"] == "내 글 목록"
    assert r["again"] == [1, False, 1] and r["inside"] is False and r["outside"] == [True, False, True]
    assert r["reopen"] == [False, 2] and r["esc"] == [True, True] and r["x"] is True and r["sib"] is True


def test_list_row_goes_and_closes_sheet_then_focus_up():
    r = _run("""shell();
      var root = page({keys: ['m:a', 'm:b']});
      click(q('.tk-drawer').querySelector('[data-d=list]'));
      reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      click(env.sheet.querySelector('[data-mid=a]'));
      return {sh: env.sh.map(function(c){ return c[0]; }), nav: q('.tk-mnav').hidden, pos: pos(), pt: pt(), keep: root.tkMine.state.keep,
              focus: doc.activeElement && doc.activeElement.getAttribute('data-mn'), line: env.calls.filter(function(c){ return c[0] === 'line'; })};""")
    assert r["sh"] == ["open", "close"] and r["nav"] is False and r["pos"] == "내 글 2/2" and '"m:a"' in r["pt"]
    assert r["keep"] is False and r["focus"] == "up" and r["line"] == [["line", "m:a", 16]]


def test_list_row_from_the_nav_bar_marks_the_current_row_and_keeps_the_nav():
    r = _run("""var root = page({keys: ['m:a', 'm:b'], phone: false});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      click(q('.tk-mnav').querySelector('[data-mn=list]'));
      var p = q('.tk-mlist'), cur = p.querySelectorAll('[aria-current=true]').map(function(x){ return x.getAttribute('data-mid'); });
      var nav = [q('.tk-mnav').hidden, pos()];
      click(p.querySelector('[data-mid=a]'));
      return {cur: cur, nav: nav, after: [p.hidden, q('.tk-mnav').hidden, pos(), doc.activeElement.getAttribute('data-mn')], fetches: fetches.length};""")
    assert r["cur"] == ["b"] and r["nav"] == [False, "내 글 1/2"]
    assert r["after"] == [True, False, "내 글 2/2", "up"] and r["fetches"] == 1


def test_filter_narrows_keeps_the_input_and_clears():
    r = _run("""var root = page({keys: ['m:a', 'm:b'], phone: false});
      click(q('.tk-mined').querySelector('[data-act=mine-list]')); reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      var p = q('.tk-mlist'), inp = q('.ml-q'), out = {};
      inp.value = '로그'; fire(inp, 'input');
      out.one = [rowsOf(p).map(function(x){ return x.getAttribute('data-mid'); }), q('.ml-q') === inp, doc.activeElement === inp, p.querySelectorAll('mark').length];
      inp.value = '없는말'; fire(inp, 'input');
      out.none = [rowsOf(p).length, p.textContent.indexOf('「없는말」 든 내 글이나 답이 없다') >= 0];
      click(p.querySelector('[data-mla=clear]'));
      out.clear = [rowsOf(p).length, inp.value, doc.activeElement === inp];
      return out;""")
    assert r["one"] == [["b"], True, True, 1]
    assert r["none"] == [0, True] and r["clear"] == [2, "", True]


def test_list_retry_after_fail_and_state_while_loading():
    r = _run("""shell();
      var root = page({keys: ['m:a', 'm:b']});
      click(q('.tk-drawer').querySelector('[data-d=list]'));
      var host = function(){ return env.sheet.querySelector('.tk-ml'); };
      var out = {loading: host().textContent.indexOf('내 글을 받는 중') >= 0};
      fetches[0].rej(new Error('x')); await flush();
      out.err = [host().textContent.indexOf('내 글 목록을 못 받았다') >= 0, !!host().querySelector('[data-mla=retry]'), rowsOf(host()).length];
      click(host().querySelector('[data-mla=retry]'));
      out.retry = [fetches.length, host().textContent.indexOf('내 글을 받는 중') >= 0];
      reply(1, 200, {v: '2:9:t', items: listItems()}); await flush();
      out.ok = [rowsOf(host()).length, !!host().querySelector('[data-mla=retry]')];
      return out;""")
    assert r["loading"] is True and r["err"] == [True, True, 0]
    assert r["retry"] == [2, True] and r["ok"] == [2, False]


def test_list_opened_while_last_is_fetching_waits_for_the_same_fetch():
    r = _run("""var root = page({keys: ['m:a', 'm:b'], phone: false});
      click(q('[data-act=mine-last]'));
      click(q('.tk-mined').querySelector('[data-act=mine-list]'));
      var n = fetches.length;
      reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      return [n, rowsOf(q('.tk-mlist')).length, q('.tk-mnav').hidden, pos()];""")
    assert r == [1, 2, False, "내 글 1/2"]


def test_list_row_with_unknown_round_warns_and_gone_row_is_not_a_target():
    r = _run("""var root = page({keys: ['m:a'], phone: false});
      click(q('.tk-mined').querySelector('[data-act=mine-list]'));
      reply(0, 200, {v: '3:9:t', items: [it('a', {gone: true, text: '보관 글'}), it('b', {n: null, key: 'm:b', text: '밖 글'}), it('c', {key: 'm:c'})]}); await flush();
      var p = q('.tk-mlist'), gone = p.querySelector('.gone');
      var out = {gone: [gone.tagName, gone.getAttribute('data-mid'), p.textContent.indexOf('보관 지남') >= 0]};
      click(gone); out.afterGone = [p.hidden, q('.tk-mnav').hidden];
      click(p.querySelector('[data-mid=b]'));
      out.warn = [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent, q('.tk-mnav').hidden, p.hidden];
      return out;""")
    assert r["gone"] == ["DIV", None, True] and r["afterGone"] == [False, True]
    assert r["warn"][0] is False and r["warn"][1].endswith("이 글이 어느 회차인지 못 찾았다") and r["warn"][2:] == [False, True]


def test_list_redraws_on_version_change_and_keeps_filter_and_scroll():
    r = _run("""var root = page({keys: ['m:a', 'm:b'], phone: false});
      click(q('.tk-mined').querySelector('[data-act=mine-list]')); reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      var p = q('.tk-mlist'), inp = q('.ml-q'), body = p.querySelector('[data-mlb]');
      inp.value = '글'; fire(inp, 'input'); body.scrollTop = 40;
      env.frag.setAttribute('data-mine-v', '3:9:u'); frag();
      var url = fetches[1].url;
      reply(1, 200, {v: '3:9:u', items: listItems().concat([it('c', {text: '셋째 글'})])}); await flush();
      return [url, rowsOf(p).length, q('.ml-q').value, body.scrollTop, p.querySelectorAll('.no').map(function(x){ return x.textContent; })];""")
    assert r == ["/x/issues/7/talk/mine?v=2%3A9%3At", 2, "글", 40, ["1", "3"]]     # 새 글 c 가 1, 거른 글 b 는 빠지고 번호는 그대로


def test_sheet_closed_by_the_user_or_replaced_lets_go_of_the_list():
    r = _run("""shell();
      var root = page({keys: ['m:a', 'm:b']});
      var tile = q('.tk-drawer').querySelector('[data-d=list]');
      tile.focus(); click(tile); reply(0, 200, {v: '2:9:t', items: listItems()}); await flush();
      doc.activeElement = null;
      env.onClose('pop');
      var out = {closed: [root.tkMine.state.keep, doc.activeElement === q('.tk-plus')]};   /* 칸은 닫힌 서랍 안이라 ＋ 로 */
      click(tile); out.reopen = [env.sh.length, root.tkMine.state.keep];
      env.sheet = new N('div'); env.sheet.setAttribute('class', 'sheet'); env.sheet.innerHTML = '<div class="tm-sh"></div>';
      state();
      out.replaced = [root.tkMine.state.keep, env.sh.filter(function(c){ return c[0] === 'close'; }).length];
      return out;""")
    assert r["closed"] == [False, True] and r["reopen"] == [2, True] and r["replaced"] == [False, 0]


# ── 주소 조각 도착(이슈 #20161 — 내 요청 화면의 줄이 `#m-<mid>`·`#da-<id>` 로 온다) ─────────────────────────────────────

def test_hash_target():
    got = _js("['#m-c0123abcd','#da-42','#dec-42','#s-aaaaaaaa','#m-c01','#m-c0123abcd9',''].map(M.hashTarget)")
    assert got == [{"kind": "m", "mid": "c0123abcd"}, {"kind": "da", "id": "42"}, None, None, None, None, None]


def test_hash_target_rejects_odd_forms():
    got = _js("['#m-C0123ABCD','#da-','#da-1234567890','#da-4x','m-c0123abcd',null].map(M.hashTarget)")
    assert got == [None, None, None, None, None, None]


def test_hash_m_fetches_then_goes():
    """`#m-<mid>` 로 연 면 — 첫 그림(`tk:frag`) 뒤 내 글 목록을 받고 그 글로 간다(오가기 줄이 서고 흐름 위 16px, 가리킴 테). 둘째 조각은
    다시 굴리지 않고, 주소 조각은 그대로 둔다."""
    r = _run("""globalThis.location = {hash: '#m-c0123abcd'};
      var root = page({keys: ['s:aaaaaaaa', 'm:c0123abcd', 'h:1', 'm:cffffffff']});
      var before = fetches.length;
      frag();
      var url = fetches[0] && fetches[0].url;
      reply(0, 200, {v: '2:9:t', items: [it('c0123abcd'), it('cffffffff')]}); await flush();
      frag(); await flush();
      return {before: before, url: url, line: env.calls.filter(function(c){ return c[0] === 'line'; }),
              nav: q('.tk-mnav').hidden, pos: pos(), pt: pt(), hash: location.hash};""")
    assert r["before"] == 0
    assert r["url"] == "/x/issues/7/talk/mine?v="
    assert r["line"] == [["line", "m:c0123abcd", 16]]
    assert r["nav"] is False and r["pos"] == "내 글 2/2"
    assert '"m:c0123abcd"' in r["pt"] and r["hash"] == "#m-c0123abcd"


def test_hash_da_points_the_answer_line_without_fetching():
    r = _run("""globalThis.location = {hash: '#da-42'};
      var root = page({keys: ['m:a', 'h:dec_a:42', 'h:2']});
      frag(); await flush();
      return {fetches: fetches.length, line: env.calls.filter(function(c){ return c[0] === 'line'; }), pt: pt(),
              warn: q('.tk-mwarn').hidden};""")
    assert r["fetches"] == 0
    assert r["line"] == [["line", "h:dec_a:42", 16]]
    assert r["pt"] == '#sessionchat .sc-log>[data-k="h:dec_a:42"]{outline:2px solid var(--accent);outline-offset:2px}'
    assert r["warn"] is True


def test_hash_da_missing_line_warns():
    r = _run("""globalThis.location = {hash: '#da-77'};
      var root = page({keys: ['m:a', 'h:2']});
      frag(); await flush();
      var w = q('.tk-mwarn');
      return {line: env.calls.filter(function(c){ return c[0] === 'line'; }).length, hidden: w.hidden, text: w.textContent};""")
    assert r["line"] == 0 and r["hidden"] is False
    assert "이 답이 있는 앞부분은 흐름에 안 실렸다 — 정보 면의 결정에서 본다" in r["text"]


def test_hashchange_lands_again():
    r = _run("""var hs = []; window.addEventListener = function(t, f){ if (t === 'hashchange') hs.push(f); };
      globalThis.location = {hash: ''};
      var root = page({keys: ['m:a', 'h:dec_a:5', 'h:dec_a:9']});
      frag(); await flush();
      var none = env.calls.filter(function(c){ return c[0] === 'line'; }).length;
      location.hash = '#da-9'; hs.forEach(function(f){ f(); });
      return {none: none, n: hs.length, line: env.calls.filter(function(c){ return c[0] === 'line'; })};""")
    assert r["none"] == 0 and r["n"] == 1
    assert r["line"] == [["line", "h:dec_a:9", 16]]


# ── 글마다의 답(이슈 #20883) ──────────────────────────────────────────────────────────────────────────────────────────

def _ans(**kw):
    return {"st": "ans", "at": "2026-12-08T10:05:00", "text": "서버가 정렬한다", "key": "ans:a1", "same": False, "new": False, **kw}


def test_state_words_equal_the_card_at_the_end():
    """목록의 상태 글·아이콘·색이 흐름 끝 카드(`talkpair_view.WORDS`)와 같다."""
    import talkpair_view
    assert _js("M.ST") == {k: [icon, cls.strip(), word] for k, (icon, cls, word) in talkpair_view.WORDS.items()}


def test_hash_target_reads_an_answer_link():
    assert _js("['#a-c0123abcd','#a-C0123ABCD','#a-c01','#a-dec-4'].map(M.hashTarget)") == [{"kind": "a", "mid": "c0123abcd"}, None, None, None]


def test_list_row_says_the_answer_under_my_message():
    h = _list([_it("c", a=_ans(new=True)), _it("b", a=_ans(same=True)), _it("a", a=_ans(st="wait", at="", text="", key="wait:"))])
    rows = h.split('<div class="ml-it">')[1:]
    assert "답함</span> 12-08 10:05 · 서버가 정렬한다" in rows[0] and 'aria-label="안 본 답"' in rows[0] and 'class="ml-ex"' in rows[0]
    assert "위 글과 같은 답" in rows[1] and "ml-dot" not in rows[1]
    assert "답 기다리는 중" in rows[2] and "ml-ex" not in rows[2]                 # 펼 답이 없다


def test_filter_reads_answers_and_keeps_the_found_word_in_sight():
    """필터가 답 글도 본다. 한 줄이라 찾은 낱말이 뒤에 있으면 앞을 자르고, 걸러져 안 보이는 「위 글」은 가리키지 않는다."""
    items = [_it("c", text="셋째", a=_ans(text="정렬은 서버가 하고 글꼴은 그대로 둔다")), _it("b", text="둘째", a=_ans(text="정렬은 서버가 하고 글꼴은 그대로 둔다", same=True)), _it("a", text="첫째")]
    h = _list(items, q="글꼴")
    assert h.count('class="ml-it"') == 2 and "… 하고 <mark>글꼴</mark>은 그대로" in h
    only = _list(items, q="둘째")
    assert only.count('class="ml-it"') == 1 and "위 글과 같은 답" not in only and "정렬은 서버가" in only


def test_expand_gets_the_whole_answer_marks_it_seen_and_folds():
    """꺾쇠 — 전문을 받아 그 줄 아래에 편다. 못 받으면 까닭과 「다시 받기」, 받아 보인 뒤에야 본 것이다. 다시 누르면 접힌다."""
    r = _run("""var root = page({keys: ['m:a', 'm:b'], phone: false}), seen = []; root.tkPair = {seen: function(m, k){ seen.push([m, k]); }, here: function(){ return null; }};
      click(q('.tk-mined').querySelector('[data-act=mine-list]'));
      reply(0, 200, {v: '2:9:t', items: [it('a'), it('b', {a: {st: 'ans', at: '2026-12-08T10:05:00', text: '앞', key: 'ans:a1', same: false, 'new': true}})]}); await flush();
      var p = q('.tk-mlist'), ex = function(){ return p.querySelector('.ml-ex'); }, out = {n: p.querySelectorAll('.ml-ex').length};
      click(ex()); out.load = [fetches[1].url, ex().getAttribute('aria-expanded'), p.querySelector('.ml-ans').textContent.indexOf('답을 받는 중') >= 0];
      reply(1, 500, {}); await flush(); out.fail = [p.querySelector('.ml-ans').textContent.indexOf('답을 못 받았다') >= 0, seen.length];
      click(p.querySelector('.ml-ans').querySelector('[data-again]')); reply(2, 200, {html: '<p>전문이다</p>', held: {at: '2026-12-08T10:01:00', text: '먼저'}}); await flush();
      out.ok = [p.querySelector('.ml-ans').textContent, seen]; click(ex()); out.fold = [p.querySelectorAll('.ml-ans').length, fetches.length];
      out.nav = q('.tk-mnav').hidden; return out;""")
    assert r["n"] == 1 and r["load"] == ["/x/issues/7/talk/mine?answer=b", "true", True] and r["fail"] == [True, 0]
    assert r["ok"] == ["12-08 10:01 에 한 말: 먼저전문이다", [["b", "ans:a1"]]] and r["fold"] == [0, 3] and r["nav"] is True


def test_going_lands_where_the_pair_says_and_stepping_lands_on_my_message():
    """「마지막 내 글」과 목록 줄은 `root.tkPair.spot` 이 고른 자리(내 글이나 답)에 선다. ↑ ↓ 는 늘 내 글이다(`to` 가 ask)."""
    r = _run("""var root = page({keys: ['m:a', 'x1', 'm:b', 'x2']}), to = [];
      root.tkPair = {here: function(){ return null; }, spot: function(mid, el, t){ to.push([mid, t]); return t === 'ask' ? el : env.log.children[mid === 'b' ? 3 : 1]; }};
      click(q('.tk-drawer').querySelector('[data-d=last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      click(q('[data-mn=up]'));
      return {to: to, line: env.calls.filter(function(c){ return c[0] === 'line'; }).map(function(c){ return c[1]; })};""")
    assert r == {"to": [["b", ""], ["a", "ask"]], "line": ["x2", "m:a"]}


def test_answer_link_opens_the_last_one_in_place_and_walks_to_an_older_one():
    r = _run("""var out = [];
      for (var last of [true, false]) {
        fetches.length = 0; globalThis.location = {hash: '#a-c0123abcd'};
        var root = page({keys: ['m:c0123abcd', 'm:b']}), asked = []; root.tkPair = {here: function(){ return null; }, spot: function(m, el){ return el; }, open: function(m){ asked.push(m); return last; }};
        frag(); await flush();
        if (!last) { reply(0, 200, {v: '2:9:t', items: [it('c0123abcd'), it('b')]}); await flush(); }
        out.push([asked, fetches.length, q('.tk-mnav').hidden]);
      }
      return out;""")
    assert r == [[["c0123abcd"], 0, True], [["c0123abcd"], 1, False]]


def test_first_fragment_between_the_scripts_waits_for_the_pair_script():
    """페이지를 읽는 중에 첫 조각이 서면 `web/talkpair.js` 가 아직 없다 — 그 스크립트가 `tkMine.first` 를 부를 때까지 기다린다."""
    r = _run("""doc.readyState = 'loading'; globalThis.location = {hash: '#a-c0123abcd'};
      var root = page({keys: ['m:c0123abcd']}), n = 0; frag(); await flush(); var early = fetches.length;
      root.tkPair = {here: function(){ return null; }, open: function(){ n++; return true; }}; root.tkMine.first(); root.tkMine.first(); frag(); await flush();
      return [early, n, fetches.length];""")
    assert r == [0, 1, 0]


def test_my_message_link_always_lands_on_my_message():
    """`#m-<mid>` 는 내 글을 가리킨 링크다(#20161) — 사이에 다른 글이 끼었어도 답이 아니라 내 글에 선다."""
    r = _run("""globalThis.location = {hash: '#m-c0123abcd'}; var root = page({keys: ['m:c0123abcd', 'x', 'm:b']}), to = [];
      root.tkPair = {here: function(){ return null; }, spot: function(m, el, t){ to.push(t); return el; }};
      frag(); await flush(); reply(0, 200, {v: '2:9:t', items: [it('c0123abcd'), it('b')]}); await flush(); return to;""")
    assert r == ["ask"]
