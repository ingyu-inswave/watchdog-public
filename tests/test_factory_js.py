"""공장값 화면 스크립트(`web/factory.js`, 이슈 #20509 작업 6)의 행동 — 서버가 그린 칸 줄·카드·절 목록·폰 칸을 가짜 DOM 으로 옮기고, 서버가 실제로
내는 답(`factory_view.handle`)을 차례로 물려 준다. 앞에 실리는 `web/setrow.js` 도 진짜를 돌린다. 눈으로 볼 것(폭, 겹침, 터치 크기)은 사본 콘솔 몫이다."""
import json

import pytest

import defaults
import factory_basket as fb
import factory_view as fv
import settings_page
import tracker
import ui
import updateinfo
from test_fboxmenu_js import _tree
from test_filterbox_js import _HARNESS
from test_sessionchat_js import _node
from test_settingsfind_js import _MORE

EFFORT, SIZE, CHECK, WINDOW, THEME = "launch.effort", "issue.size", "update.auto_check", "desk.window", "view.theme"

_DOM = r"""
/* HTML 글 → 나무(`_tree` 와 같은 꼴) — 스크립트가 끼우는 서버 답과 제가 짓는 줄 */
function parse(html){
  var root = ['template', {}, []], st = [root], re = /<(\/?)([a-z][a-z0-9]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|([^<]+)/gi, m, a, r, n;
  function plain(t){ return t.replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&'); }
  while ((m = re.exec(html))) {
    if (m[4] !== undefined) { st[st.length - 1][2].push(plain(m[4])); continue; }
    if (m[1]) { while (st.length > 1 && st.pop()[0] !== m[2]); continue; }
    n = [m[2], {}, []]; r = /([\w-]+)(?:="([^"]*)")?/g;
    while ((a = r.exec(m[3]))) n[1][a[1]] = plain(a[2] || '');
    st[st.length - 1][2].push(n);
    if (!/^(input|br|hr)$/.test(m[2])) st.push(n);
  }
  return root;
}
var build0 = build;
build = function(t){
  var e = build0(t);
  if (e.tagName === 'OPTION') { e.selected = e.defaultSelected = e.hasAttribute('selected'); e._value = e.at.value || ''; }
  return e;
};
Object.defineProperty(El.prototype, 'innerHTML', {set: function(v){
  var me = this, t = parse(v);
  me.kids = []; me.children = [];
  t[2].forEach(function(k){ me.add(build(k)); });
  if (me.tagName === 'TEMPLATE') me.content = {firstElementChild: me.children[0] || null};
}});
Object.defineProperty(El.prototype, 'options', {get: function(){ return this.tagName === 'SELECT' ? this.querySelectorAll('option') : undefined; }});
Object.defineProperty(El.prototype, 'firstElementChild', {get: function(){ return this.children[0] || null; }});
Object.defineProperty(El.prototype, 'open', {get: function(){ return this.hasAttribute('open'); }});
Object.defineProperty(El.prototype, 'isConnected', {get: function(){ return D.body.contains(this); }});
El.prototype.take = function(){ var p = this.parentElement, me = this; if (!p) return;
  p.kids = p.kids.filter(function(x){ return x !== me; }); p.children = p.children.filter(function(x){ return x !== me; }); this.parentElement = null;
  if (this.contains(D.activeElement)) D.activeElement = D.body; };
El.prototype.remove = El.prototype.take;
El.prototype.before = function(n){ var p = this.parentElement; if (n.parentElement) n.take(); n.parentElement = p;
  p.kids.splice(p.kids.indexOf(this), 0, n); p.children.splice(p.children.indexOf(this), 0, n); };
El.prototype.replaceWith = function(n){ this.before(n); this.take(); };
El.prototype.click = function(){ return fire(this, 'click'); };
function choose(sel, v){ sel.options.forEach(function(o){ o.selected = o.getAttribute('value') === v; }); sel._value = v; fire(sel, 'input'); fire(sel, 'change'); }

/* 창 하나 — 보낸 것은 `SENT`, 답은 `ANS` 에서 차례로 나간다. `null` 이면 끊긴 것이고 'hold' 면 `free(답)` 까지 쥔다 */
var SENT = [], ANS = [], LOG = [], held = [], GO = {};
function free(i, r){ held[i](r); return tick0(); }
function tick0(){ return new Promise(function(ok){ setImmediate(function(){ setImmediate(ok); }); }); }
function begin(o){
  o = o || {};
  var body = build(TREE);
  D = {body: body, activeElement: body, listeners: {}, addEventListener: El.prototype.addEventListener,
    getElementById: function(id){ return body.all().filter(function(x){ return x.at.id === id; })[0] || null; },
    querySelector: function(s){ return body.querySelector(s); }, querySelectorAll: function(s){ return body.querySelectorAll(s); },
    createElement: function(t){ return new El(t, {}); }, hasFocus: function(){ return true; }};
  var filter = {q: '', c: false, t: false}, pend = 0;
  WIN = {document: D, cap: {}, bub: {}, WD_BASE: '/wd', addEventListener: function(t, f, c){ var m = c === true ? this.cap : this.bub; (m[t] = m[t] || []).push(f); },
    AbortController: AbortController, _rowmenu: {place: function(d){ LOG.push('place'); }},
    wdSetBar: {n: function(){ return pend; }, scan: function(){ LOG.push('scan'); }},
    wdSetFind: {apply: function(q, c){ LOG.push('apply ' + JSON.stringify([q, c])); }, state: function(){ return filter; }, rerun: function(){ LOG.push('rerun'); }},
    wdSecWin: {newIssue: function(x){ LOG.push('new ' + x.q + ' ' + x.origin.getAttribute('data-fa')); return true; }},
    wdView: {take: function(k, v){ LOG.push('take ' + k + ' ' + v); D.querySelector('[data-view-key="' + k + '"]').parentElement; }}};
  WIN.setPending = function(n){ pend = n; };
  GO = {pathname: '/wd/settings', search: o.search || '', href: ''};
  function CE(type, x){ this.type = type; this.detail = (x || {}).detail; }
  function fetch(url, x){
    SENT.push([url, Object.fromEntries(x.body)]);
    var a = ANS.shift();
    if (a === 'hold') return new Promise(function(ok){ held.push(function(r){ ok({json: function(){ return Promise.resolve(r); }}); }); });
    if (a === null || a === undefined) return Promise.reject(new Error('끊김'));
    return Promise.resolve({json: function(){ return Promise.resolve(a); }});
  }
  new Function('window', 'document', 'location', 'fetch', 'setTimeout', 'clearTimeout', 'CustomEvent', SRC)(
    WIN, D, GO, fetch, function(f, ms){ if (!ms) f(); return 1; }, function(){}, CE);
}
function row(at){ return D.querySelectorAll('.set-row').filter(function(x){ return x.getAttribute('data-at') === at; })[0]; }
function fa(el, act){ return el.querySelectorAll('[data-fa=' + act + ']')[0] || null; }
function press(b){ b.focus(); b.click(); return tick0(); }
function pop(at){ var d = row(at).querySelector('.set-tm'); d.setAttribute('open', ''); fire(d, 'toggle'); return d; }
function said(at){ var x = row(at).querySelector('.set-fac'); return x ? x.textContent : ''; }
function item(at){ var b = row(at).querySelector('.fac-mi').querySelector('.mi'); return [b.textContent, b.getAttribute('aria-disabled'), (row(at).querySelector('.mi-sub') || {}).textContent]; }
function at(){ var a = D.activeElement, r = a.closest('.set-row,tr,.card'); return [a.getAttribute('data-fa') || a.tagName, r && (r.getAttribute('data-at') || r.getAttribute('data-k'))]; }
"""


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _plain(monkeypatch, tmp_path):
    monkeypatch.setattr(ui, "_NAMES", {})
    monkeypatch.setattr(ui, "_TOOLS", ((), frozenset(), {}, frozenset(), {}))
    monkeypatch.setattr(updateinfo, "publish_dir", lambda: str(tmp_path))
    monkeypatch.setattr(settings_page.teamset, "warm", lambda conn=None, *, find=False: None, raising=False)


def _post(**kw):
    return fv.handle({k: [v] for k, v in kw.items()})[1]


def _set(conn, **kw):
    for k, v in kw.items():
        defaults.put(conn, k.replace("__", "."), v, None)


def _html(conn, *keys):
    """화면의 뼈대 — 서버가 그린 조각만 잇는다. `keys` 의 칸은 보기 칸(`view.*`)이면 폼 밖에 선다."""
    st = settings_page._state(conn)
    rows, live = ("".join(settings_page._cell(st, k) for k in keys if (k.split(".")[0] in ("view", "desk")) is w) for w in (False, True))
    n = fv.count(conn)
    bar = settings_page._find_bar("", False, None, total=9, n_fd=99, factory=True)
    return (f'<div class="set" data-set-root data-at="" data-c="0">{settings_page._toc([("sec-menu", "내 메뉴"), ("sec-factory", "공장값 바꾸기", n)])}'
            f'<div class="set-main">{bar}{settings_page.factory_card(conn, st)}<div class="card set-sec" id="sec-g-view">{live}</div>'
            f'<form class="set-form" action="/wd/settings/save"><input type="hidden" name="token" value="TOK">{rows}</form></div></div>'
            f'{ui._fab_cell(fv.act(n))}')


def _run(html, answers, scenario, **o):
    return _node(f"var SRC = {json.dumps(ui.SETROW_JS + chr(10) + ui.FACTORY_JS)};\nvar TREE = {json.dumps(_tree(html), ensure_ascii=False)};\n"
                 + _HARNESS + _MORE + _DOM + f"\nANS = {json.dumps(answers, ensure_ascii=False)};\n(async function(){{ begin({json.dumps(o)});\n"
                 + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); });")


# ── 따르기와 되돌리기 ─────────────────────────────────────────────────

def test_follow_swaps_the_row_and_the_undo_sends_the_old_value(conn):
    _set(conn, launch__effort="high")
    html = _html(conn, EFFORT)
    a = _post(act="follow", key=EFFORT)
    b = _post(act="unfollow", key=EFFORT, value=a["prev"]["value"])
    got = _run(html, [a, b], r"""
      await press(fa(row('launch.effort'), 'follow'));
      var one = [said('launch.effort'), at(), LOG.slice()];
      await press(fa(row('launch.effort'), 'unfollow'));
      return [one, said('launch.effort'), at(), SENT];""")
    assert got[0] == ["check_circle공장값을 따른다되돌리기", ["unfollow", EFFORT], ["scan", "rerun"]]
    assert got[1].endswith("공장값 따르기") and got[2] == ["follow", EFFORT]
    assert got[3] == [["/wd/settings/factory", {"token": "TOK", "act": "follow", "key": EFFORT, "value": "high"}],
                      ["/wd/settings/factory", {"token": "TOK", "act": "unfollow", "key": EFFORT, "value": "high"}]]


def test_a_cut_request_says_so_and_can_be_sent_again(conn):
    _set(conn, launch__effort="high")
    html = _html(conn, EFFORT)
    got = _run(html, [None, _post(act="follow", key=EFFORT)], r"""
      await press(fa(row('launch.effort'), 'follow'));
      var bad = row('launch.effort').querySelector('.set-fac'), one = [bad.classList.contains('bad'), bad.textContent, !!bad.querySelector('[role=alert]'), at()];
      await press(fa(row('launch.effort'), 'retry'));
      return [one, said('launch.effort'), SENT.length, SENT[0][1].act === SENT[1][1].act];""")
    assert got == [[True, "report_problem저장하지 못했다다시 하기", True, ["retry", EFFORT]], "check_circle공장값을 따른다되돌리기", 2, True]


def test_undo_survives_an_answer_that_never_came(conn):
    """서버는 지웠는데 답이 끊겼다 — 다시 하기가 누른 순간의 값을 또 실어 되돌리기가 선다."""
    text = '긴 글 "따옴표" 끝'
    defaults.put(conn, "steward.focus", text)
    html = _html(conn, "steward.focus")
    _post(act="follow", key="steward.focus", value=text)                  # 이 답이 끊긴다
    again = _post(act="follow", key="steward.focus", value=text)
    back = _post(act="unfollow", key="steward.focus", value=text)
    got = _run(html, [None, again, back], r"""
      var k = 'steward.focus';
      await press(fa(row(k), 'follow')); await press(fa(row(k), 'retry'));
      var one = said(k);
      await press(fa(row(k), 'unfollow'));
      return [one, SENT.map(function(s){ return [s[1].act, s[1].value]; })];""")
    assert got == ["check_circle공장값을 따른다되돌리기", [["follow", text], ["follow", text], ["unfollow", text]]]


def test_a_choice_not_yet_read_back_sends_no_old_value(conn):
    """바로 걸리는 칸을 막 고르고 줄이 갈리기 전에 누른 따르기 — 단추가 든 값은 이미 옛것이라 싣지 않는다."""
    _set(conn, view__theme="term-dark")
    got = _run(_html(conn, THEME), ["hold", "hold"], r"""
      var c = row('view.theme').querySelector('select'); fire(c, 'wd:kept');
      await tick0(); press(fa(row('view.theme'), 'follow')); await tick0();
      await free(0, {ok: false}); await tick0();
      return SENT.map(function(s){ return [s[1].act, 'value' in s[1]]; });""")
    assert got == [["see", False], ["follow", False]]


def test_a_refusal_with_a_row_stands_the_new_row_and_its_reason(conn):
    """409 — 다시 그린 줄이 왔으니 그 줄이 맞고, 다시 하기는 같은 까닭으로 또 진다."""
    _set(conn, launch__effort="high")
    a = _post(act="see", key=EFFORT) | {"ok": False, "msg": "그새 팀 기본값이 걸렸다"}
    a["row"] = a["row"].replace("공장값 따르기", "새 줄")
    got = _run(_html(conn, EFFORT), [a], r"""
      await press(fa(row('launch.effort'), 'follow'));
      return [row('launch.effort').querySelectorAll('.set-fac').map(function(x){ return x.textContent; }), !!fa(row('launch.effort'), 'retry')];""")
    assert got[0][0].endswith("새 줄") and got[0][1] == "report_problem저장하지 못했다그새 팀 기본값이 걸렸다" and got[1] is False


def test_a_server_reason_without_a_row_stands_under_the_retry(conn):
    _set(conn, launch__effort="high")
    got = _run(_html(conn, EFFORT), [fv.refused("저장 실패: <잠김>")], r"""
      await press(fa(row('launch.effort'), 'follow'));
      return [said('launch.effort'), row('launch.effort').querySelector('.fac-m').textContent];""")
    assert got == ["report_problem저장하지 못했다다시 하기저장 실패: <잠김>", "저장 실패: <잠김>"]


def test_a_second_press_waits_for_the_first(conn):
    _set(conn, launch__effort="high")
    got = _run(_html(conn, EFFORT), ["hold"], r"""
      var b = fa(row('launch.effort'), 'follow'); await press(b); await press(b); return SENT.length;""")
    assert got == 1


def test_requests_go_one_at_a_time_so_a_late_card_never_wins(conn):
    _set(conn, launch__effort="high", issue__size="L")
    html = _html(conn, EFFORT, SIZE)
    a, b = _post(act="put", kind="spec", key=EFFORT), _post(act="put", kind="spec", key=SIZE)
    got = _run(html, ["hold", b], f"""
      await press(fa(row('launch.effort'), 'put')); await press(fa(row('issue.size'), 'put'));
      var one = SENT.length; await free(0, {json.dumps(a)});
      return [one, SENT.length, D.getElementById('sec-factory').querySelectorAll('tr[data-k]').length];""")
    assert got == [1, 2, 2]


def test_the_desktop_window_reopens_the_page_unless_something_is_unsaved(conn):
    _set(conn, desk__window="single")
    html, a = _html(conn, WINDOW), _post(act="follow", key=WINDOW)
    go = "await press(fa(row('desk.window'), 'follow')); return [GO.href, said('desk.window')];"
    assert _run(html, [a], go, search="?q=%EC%B0%BD&at=x&done=1")[0] == "/wd/settings?q=%EC%B0%BD&at=desk.window"
    kept = _run(html, [a], "WIN.setPending(2); " + go)
    assert kept[0] == "" and kept[1].endswith("되돌리기")


def test_a_view_cell_takes_the_value_without_reopening(conn):
    """줄이 고르던 값을 물려받으면 따른 공장값이 안 걸린다 — 바로 걸리는 칸에는 저장 전이 없다."""
    _set(conn, view__theme="term-dark")
    got = _run(_html(conn, THEME), [_post(act="follow", key=THEME)], r"""
      var s = row('view.theme').querySelector('select'); s.options.forEach(function(o){ o.selected = o.getAttribute('value') === 'term-hc'; }); s._value = 'term-hc';
      await press(fa(row('view.theme'), 'follow'));
      s = row('view.theme').querySelector('select');
      return [GO.href, s.options.filter(function(o){ return o.selected; })[0].getAttribute('value'), LOG.filter(function(x){ return /^take/.test(x); }).length];""")
    assert got == ["", "default", 1]


# ── 담기와 거두기 ─────────────────────────────────────────────────────

def test_put_from_the_menu_closes_it_and_repaints_row_card_and_counts(conn):
    _set(conn, launch__effort="high")
    html = _html(conn, EFFORT)
    a = _post(act="put", kind="spec", key=EFFORT)
    b = _post(act="cancel", kind="spec", key=EFFORT)
    got = _run(html, [a, b], r"""
      function heads(){ var tb = D.querySelector('.set-tb'); return [tb.hidden, tb.textContent, D.querySelector('[data-fab-pact=fac]').querySelector('.fabn').textContent,
        D.querySelector('[data-fkey=c]').querySelector('.fmi-n').textContent, D.getElementById('sec-factory').querySelectorAll('.ftab').length]; }
      var d = pop('launch.effort'), zero = heads();
      await press(fa(d, 'put'));
      var one = [d.open, said('launch.effort'), heads(), at()];
      await press(fa(row('launch.effort').querySelector('.set-fac'), 'cancel'));
      return [zero, one, heads(), said('launch.effort'), SENT.map(function(x){ return [x[1].act, x[1].kind, x[1].key]; })];""")
    assert got[0] == [True, "0", "담은 공장값", "99", 0]
    assert got[1][0] is False and got[1][1].endswith("담았다담기 취소")
    assert got[1][2] == [False, "1", "담은 공장값 1", "1", 1] and got[1][3] == ["SUMMARY", EFFORT]
    assert got[2] == [True, "0", "담은 공장값", "1", 0] and got[3].endswith("공장값 따르기")
    assert got[4] == [["put", "spec", EFFORT], ["cancel", "spec", EFFORT]]


def test_phone_cell_name_holds_one_digit(conn):
    got = _node("var window = {}, document = {querySelector: function(){ return null; }, addEventListener: function(){}};\n" + ui.SETROW_JS + ui.FACTORY_JS
                + "\nconsole.log(JSON.stringify([0, 1, 9, 10].map(window.wdFactory.plate)));")
    assert got == [fv.act(n)[1] for n in (0, 1, 9, 10)] == ["담은 공장값", "담은 공장값 1", "담은 공장값 9", "담은 공장값"]


def test_a_failed_put_says_it_on_the_row(conn):
    _set(conn, launch__effort="high")
    got = _run(_html(conn, EFFORT), [None], "await press(fa(pop('launch.effort'), 'put')); return said('launch.effort');")
    assert got == "report_problem담지 못했다다시 하기"


def test_card_buttons_keep_the_place_and_fail_inside_the_card(conn):
    _set(conn, launch__effort="high", issue__size="L")
    fb.put(conn, "spec", EFFORT)
    fb.put(conn, "spec", SIZE)
    html = _html(conn, EFFORT, SIZE)
    a = _post(act="cancel", kind="spec", key=EFFORT)
    b = _post(act="cancel", kind="spec", key=SIZE)
    got = _run(html, [None, a, b], r"""
      function card(){ return D.getElementById('sec-factory'); }
      await press(fa(card(), 'cancel'));
      var bad = [card().querySelector('.fc-bad').textContent, at(), said('launch.effort')];
      await press(fa(card(), 'retry'));
      var one = [!!card().querySelector('.fc-bad'), at(), said('launch.effort')];
      await press(fa(card(), 'cancel'));
      return [bad, one, at()];""")
    assert got[0][0] == "report_problem저장하지 못했다다시 하기" and got[0][1] == ["retry", "sec-factory"] and got[0][2].endswith("담기 취소")
    assert got[1][0] is False and got[1][1] == ["cancel", SIZE] and got[1][2].endswith("공장값 따르기")
    assert got[2] == ["diff", "sec-factory"]


def test_forget_sends_the_stored_number(conn):
    _set(conn, launch__effort="high")
    fb.put(conn, "spec", EFFORT)
    iid = tracker.create(conn, "올린 것", size="S")
    fb.file(conn, iid, [["spec", EFFORT, "high"]])
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    html = _html(conn, EFFORT)
    got = _run(html, [_post(act="forget", iid=str(iid))], r"""
      await press(fa(D.getElementById('sec-factory'), 'forget'));
      return [SENT[0][1], !!D.querySelector('.fc-filed'), at()];""")
    assert got == [{"token": "TOK", "act": "forget", "iid": str(iid)}, False, ["diff", "sec-factory"]]


# ── 저장 전 값 ────────────────────────────────────────────────────────

def test_unsaved_value_hides_the_line_button_and_turns_the_menu_item_off(conn):
    _set(conn, launch__effort="high")
    got = _run(_html(conn, EFFORT), [], r"""
      var r = row('launch.effort'), s = r.querySelector('select'), b = fa(r.querySelector('.set-fac'), 'follow'), out = [];
      pop('launch.effort'); out.push([b.hidden, item('launch.effort'), LOG.length]);
      choose(s, 'max'); pop('launch.effort'); out.push([b.hidden, item('launch.effort'), LOG.length]);
      await press(fa(r.querySelector('.fac-mi'), 'put')); out.push([r.querySelector('.set-tm').open, SENT.length]);
      choose(s, 'high'); pop('launch.effort'); out.push([b.hidden, item('launch.effort'), LOG.length]);
      return out;""")
    word = got[0][1]
    assert word[0] == "공장값으로 담기" and word[1] is None and "high" in word[2]
    assert got == [[False, word, 0], [True, ["공장값으로 담기", "true", "저장한 뒤에 담는다"], 1], [True, 0], [False, word, 2]]


def test_form_reset_brings_the_button_back(conn):
    _set(conn, launch__effort="high")
    got = _run(_html(conn, EFFORT), [], r"""
      var r = row('launch.effort'), s = r.querySelector('select'), b = fa(r, 'follow'), was;
      choose(s, 'max'); was = b.hidden;
      s.options.forEach(function(o){ o.selected = o.defaultSelected; }); fire(D.querySelector('.set-form'), 'reset');
      return [was, b.hidden];""")
    assert got == [True, False]


def test_an_item_that_is_always_locked_keeps_its_own_reason(conn, monkeypatch):
    _set(conn, launch__spawn_cap="3")
    key = "launch.spawn_cap"
    got = _run(_html(conn, key), [], r"""
      var i = row('launch.spawn_cap').querySelector('input'), was = item('launch.spawn_cap');
      i.value = '4'; fire(i, 'input'); pop('launch.spawn_cap');
      return [was, item('launch.spawn_cap')];""")
    assert got[0] == got[1] and got[0][1] == "true" and got[0][2].startswith("담지 못한다")


def test_a_swapped_row_that_is_still_unsaved_keeps_its_button_hidden(conn):
    """팀 줄이 칸을 갈아도(`wd:row`) 고쳐 둔 값은 남는다 — 단추도 숨은 채다."""
    _set(conn, launch__effort="high")
    a = _post(act="see", key=EFFORT)
    got = _run(_html(conn, EFFORT), [], f"""
      choose(row('launch.effort').querySelector('select'), 'max');
      WIN.wdSetRow.swap('launch.effort', {json.dumps(a["row"])}, false);
      var b = fa(row('launch.effort'), 'follow'), was = b.hidden;
      var s = row('launch.effort').querySelector('select'); s.options.forEach(function(o){{ o.selected = o.getAttribute('value') === 'max'; }});
      fire(D.querySelector('[data-set-root]'), 'wd:row');
      return [was, b.hidden];""")
    assert got == [False, True]


# ── 바로 걸리는 칸 ────────────────────────────────────────────────────

def test_kept_view_value_moves_only_the_factory_parts_and_drops_the_late_answer(conn):
    html = _html(conn, THEME)
    _set(conn, view__theme="term-dark")
    late = _post(act="see", key=THEME)
    _set(conn, view__theme="default")
    same = _post(act="see", key=THEME)
    _set(conn, view__theme="term-dark")
    now = _post(act="see", key=THEME)
    got = _run(html, ["hold", "hold", "hold"], f"""
      var r = row('view.theme'), s = r.querySelector('select'), before = [said('view.theme'), !!r.querySelector('.set-tm'), r.hasAttribute('data-fd')];
      s.focus(); fire(s, 'wd:kept'); await tick0(); fire(s, 'wd:kept'); await tick0();
      await free(0, {json.dumps(late)}); var dropped = said('view.theme');
      await free(1, {json.dumps(now)});
      var after = [row('view.theme') === r, r.querySelector('select') === s, D.activeElement === s, said('view.theme').slice(0, 3), !!r.querySelector('.set-tm'), r.hasAttribute('data-fd')];
      fire(s, 'wd:kept'); await tick0(); await free(2, {json.dumps(same)});
      return [before, dropped, after, [said('view.theme'), !!r.querySelector('.set-tm'), r.hasAttribute('data-fd')], SENT.map(function(x){{ return x[1].act; }})];""")
    assert got[0] == ["", False, False] and got[1] == ""
    assert got[2] == [True, True, True, "공장값", True, True]
    assert got[3] == ["", False, False] and got[4] == ["see"] * 3


def test_a_value_applied_by_the_swap_is_not_a_choice(conn):
    got = _run(_html(conn, THEME), [], r"""
      WIN.wdSetRow.taking = true; fire(row('view.theme').querySelector('select'), 'wd:kept'); await tick0(); return SENT.length;""")
    assert got == 0


# ── 올리기와 다른 문 ──────────────────────────────────────────────────

def test_file_diff_and_the_phone_cell_open_their_doors(conn):
    _set(conn, launch__effort="high")
    empty = _html(conn, EFFORT)
    fb.put(conn, "spec", EFFORT)
    assert _run(_html(conn, EFFORT), [], "await press(fa(D, 'file')); return LOG;") == ["new factory=1 file"]
    got = _run(empty, [], r"""
      await press(fa(D, 'diff'));
      var hit = 0; D.querySelector('[data-toc=sec-factory]').addEventListener('click', function(){ hit++; });
      await press(D.querySelector('[data-pact=fac]')); return [LOG, hit];""")
    assert got == [['apply ["",true]'], 1]


def test_an_issue_made_from_the_basket_repaints_the_card_and_the_filed_rows(conn):
    _set(conn, launch__effort="high", issue__size="L")
    fb.put(conn, "spec", EFFORT)
    html = _html(conn, EFFORT, SIZE)
    iid = tracker.create(conn, "공장값", size="S")
    fb.file(conn, iid, [["spec", EFFORT, "high"]])
    got = _run(html, [_post(act="card"), _post(act="see", key=EFFORT)], f"""
      fire(D.body, 'wd:issue-made', {{detail: {{issue: {iid}, factory: false}}}}); await tick0(); var none = SENT.length;
      fire(D.body, 'wd:issue-made', {{detail: {{issue: {iid}, factory: true}}}}); await tick0(); await tick0();
      return [none, SENT.map(function(x){{ return [x[1].act, x[1].key || '']; }}), said('launch.effort'), D.querySelector('.fc-filed').textContent, D.querySelector('.set-tb').hidden, at()];""")
    assert got[5] == ["diff", "sec-factory"]                     # 창이 닫히며 바탕으로 떨어진 초점
    assert got[0] == 0 and got[1] == [["card", ""], ["see", EFFORT]]
    assert got[2].endswith(f"이슈로 올렸다 #{iid}") and f"#{iid}" in got[3] and got[4] is True


def test_a_page_without_either_screen_gets_no_listeners():
    got = _node("var window = {}, document = {querySelector: function(){ return null; }, addEventListener: function(){ throw new Error('단다'); }};\n"
                + ui.SETROW_JS + ui.FACTORY_JS + "\nconsole.log(JSON.stringify(Object.keys(window.wdFactory).sort()));")
    assert got == ["landUrl", "plate"]


def test_script_is_plain_and_has_no_native_dialogs():
    assert "alert(" not in ui.FACTORY_JS and "confirm(" not in ui.FACTORY_JS
