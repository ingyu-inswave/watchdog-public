"""세션 목록의 거르기 칸(이슈 #20007 판 4 작업 3, 시안 판단 30·40·45) — 서버가 거른 목록과 web/sessions.js 의 행동.

지키는 것(계획 `specs/2026-12-07-screen-find-pan4-plan.md` 「작업 3 — 세션」):
- 세션 id 앞자리·이슈 번호·제목으로 걸리고, 수는 「더 보기」가 닿는 14일 전체다. 「더 보기」 수는 전체에서 보이는 것을 뺀 나머지.
- 주소는 늘 `view=rounds` 를 함께 싣는다 — `q` 만 있으면 옛 대화 주소로 읽혀 이슈 화면으로 302 된다(#2417).
- 30초 재조회도 글을 싣고, 늦게 온 옛 답은 버린다. 글에 안 맞는 펼친 행은 숨었다가 글을 지우면 제자리로 돌아온다.

JS 는 `test_filterbox_js` 의 가짜 DOM 위에서 실제 두 스크립트를 함께 돌린다."""
import datetime as dt
import json
import re

import pytest

import sessionlist as sl
import talklist
import tracker
import ui
from test_filterbox_js import _HARNESS
from test_sessionchat_js import _node

NOW = dt.datetime(2026, 10, 12, 15, 0, 0)


def _r(key, title, iid=7, group="ended", kind="done", wait_min=None, **kw):
    return {"key": key, "bg": key, "sid": "", "iid": iid, "title": title, "n": 1, "gen": 1, "group": group, "kind": kind,
            "status": "상태", "cost": "$1.0", "run": "", "bar": [], "start": "", "ended_at": "", "live": False,
            "wait_min": wait_min, "steps": None, "flow_only": False, **kw}


RECENT = [_r("a1b2c3d4", "관제소 대시보드", 2386, "wait", "card", 5),
          _r("0f0f0f0f", "관제소 오래 끊김", 901, "wait", "relaunch", 5000),
          _r("beefcafe", "회의록 정리", 1204),
          _r("77777777", "이름 없는 <세션>", None, "work", "working"),
          _r("dddddddd", "흐름 전용 관제소", 55, flow_only=True)]
WIDE = RECENT[:4] + [_r("dddddddd", "흐름 전용 관제소", 55), _r("99999999", "관제소 지난주", 1205),
                     _r("88888888", "지난주에만 있는 배포", 1300)]


@pytest.fixture
def lists(monkeypatch):
    """3일 목록과 14일 목록을 준다. `lists["wide"]` 를 예외로 바꾸면 14일 목록이 실패하고, 알림 글(`PENDING` 등)로 바꾸면 빈 행과
    그 알림이 온다(`_assembled(wait=False)` 의 첫 수집 중·잇단 실패)."""
    box = {"recent": RECENT, "wide": WIDE, "hidden": 3, "asked": []}

    def assembled(more, now, *, wait=True):
        box["asked"].append((more, wait))
        rows = box["wide" if more else "recent"]
        if isinstance(rows, Exception):
            raise rows
        if isinstance(rows, str):
            return ([], [], 0), rows
        return (rows, [], 0 if more else box["hidden"]), ""
    monkeypatch.setattr(sl, "_assembled", assembled)
    return box


def _frag(q="", **kw):
    return sl.render_list_fragment({"q": [q], **{k: [v] for k, v in kw.items()}}, now=NOW)


def _keys(html):
    return re.findall(r'class="sl-item[^"]*" data-key="(\w+)"', html)


def _mark(html):
    m = re.match(r'<i hidden data-wd-total="(\d*)" data-q="([^"]*)"></i>', html)
    assert m, html[:120]
    return m.groups()


def _more(html):
    m = re.search(r'<p class="sl-more"><a data-keepq href="([^"]*)">([^<]*)</a></p>', html)
    return m.groups() if m else None


def _zero_shown(html):
    (tag,) = re.findall(r"<div class=\"fbox-zero\"[^>]*>", html)       # 조각엔 0건 줄이 늘 하나 든다
    return " hidden" not in tag


# ── 서버 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("q,want", [
    ("a1b2", ["a1b2c3d4"]),                        # 세션 id 앞자리
    ("A1B2C3D4", ["a1b2c3d4"]),                    # 대소문자 무시
    ("1204", ["beefcafe"]), ("#120", ["beefcafe"]),  # 이슈 번호 앞자리
    ("정리 회의록", ["beefcafe"]),                   # 제목 — 낱말 모두, 차례 무관
    ("관제소", ["a1b2c3d4", "0f0f0f0f"]),            # 흐름 전용 행(dddddddd)은 3일 목록에 없다
    ("<세션>", ["77777777"]),                       # 이슈 없는 행도 제목으로
    ("상태", []),                                   # 상태 줄은 보지 않는다
])
def test_fragment_filters_by_id_number_and_title(lists, q, want):
    assert _keys(_frag(q)) == want


def test_total_is_the_fourteen_day_count_and_more_is_the_rest(lists):
    html = _frag("관제소")
    assert _mark(html) == ("4", "관제소")                          # 14일 걸린 넷(흐름 전용이던 행도 그 목록엔 선다)
    assert _more(html) == ("/sessions?more=1&amp;q=%EA%B4%80%EC%A0%9C%EC%86%8C", "더 보기 2 ▸")
    assert "나를 기다림 <b>2</b>" in html and "끝난 세션" not in html     # 묶음 머리와 칩은 걸린 행 수
    assert not _zero_shown(html) and sl.EMPTY_RECENT not in html
    assert _more(_frag("회의록")) is None and _mark(_frag("회의록")) == ("1", "회의록")      # 나머지 0 이면 「더 보기」가 없다


def test_more_view_counts_itself(lists):
    html = _frag("관제소", more="1")
    assert _mark(html) == ("4", "관제소") and len(_keys(html)) == 4 and _more(html) is None
    assert lists["asked"] == [(True, True)]                          # 14일 목록을 두 번 모으지 않는다


def test_no_text_is_the_old_list_without_collecting_the_wide_one(lists):
    html = _frag("  ")
    assert _mark(html) == ("", "") and lists["asked"] == [(False, True)]
    assert _more(html) == ("/sessions?more=1", "더 보기 3 ▸") and len(_keys(html)) == 4
    assert '<details class="sl-old"><summary>' in html and not _zero_shown(html)


def test_text_only_beyond_three_days_says_so_and_points_to_more(lists):
    html = _frag("지난주에만")
    assert _keys(html) == [] and _mark(html) == ("1", "지난주에만")
    assert sl.EMPTY_RECENT in html and sl.EMPTY not in html and _more(html)[1] == "더 보기 1 ▸"
    assert not _zero_shown(html) and "sl-chips" not in html


def test_zero_everywhere_is_the_zero_line(lists):
    for kw in ({}, {"more": "1"}):
        html = _frag("없는 <글>", **kw)
        assert _mark(html) == ("0", "없는 &lt;글&gt;") and _zero_shown(html)
        assert "「없는 &lt;글&gt;」에 맞는 세션이 없다" in html and "없는 <글>" not in html
        assert _more(html) is None and sl.EMPTY_RECENT not in html and sl.EMPTY not in html


def test_old_fold_is_open_while_filtering(lists):
    html = _frag("오래")
    assert '<details class="sl-old" open><summary>오래 끊긴 회차 1 ▸</summary>' in html


def test_wide_list_failure_keeps_rows_and_drops_the_number(lists):
    lists["wide"] = RuntimeError("database is locked")
    html = _frag("관제소")
    assert _keys(html) == ["a1b2c3d4", "0f0f0f0f"] and _mark(html) == ("", "관제소")
    assert _more(html)[1] == "더 보기 ▸" and "database is locked" not in html
    html = _frag("지난주에만")                                          # 모르는 동안은 「없다」고 하지 않는다
    assert sl.EMPTY_RECENT in html and not _zero_shown(html) and _mark(html)[0] == ""
    lists["hidden"] = 0
    assert _more(_frag("관제소")) is None


def test_wide_list_is_not_waited_for(lists):
    """14일 목록이 아직 없으면(캐시가 지워진 뒤) 3일 안의 행을 바로 내고, 수를 모른다고 표지에 적어 화면이 곧 다시 받게 한다."""
    lists["wide"] = sl.PENDING
    html = _frag("관제소")
    assert lists["asked"] == [(False, True), (True, False)]
    assert html.startswith('<i hidden data-wd-total="" data-q="관제소" data-pending></i>')
    assert _keys(html) == ["a1b2c3d4", "0f0f0f0f"] and _more(html)[1] == "더 보기 ▸" and "모으는 중" not in html
    assert not _zero_shown(_frag("없는 글"))                            # 모르는 동안은 「없다」고 하지 않는다
    assert 'data-q="관제소" data-pending></i>' in sl.render_page("tok", {"view": ["rounds"], "q": ["관제소"]}, now=NOW)
    lists["wide"] = sl.pending_failed(2, "database is locked")          # 잇단 실패 — 모르지만 5초마다 묻지 않는다
    assert _mark(_frag("관제소")) == ("", "관제소")


def test_failed_fragment_still_carries_the_mark(lists):
    lists["recent"] = RuntimeError("database is locked")
    html = _frag("가")
    assert _mark(html) == ("", "가") and "세션 목록을 만들 수 없다" in html


def test_page_has_the_box_above_the_list_and_both_scripts(lists):
    html = sl.render_page("tok", {"view": ["rounds"], "q": [" 관제소 "]}, now=NOW)
    box = html.index('<div class="fbox-bar"><div class="fbox"')
    root = html.index('<div id="sl" data-wd-sl ')
    assert box < root and 'placeholder="세션·이슈 거르기"' in html and 'data-unit="세션"' in html
    assert 'data-wd-lst="[data-wd-sl]"' in html and 'value="관제소"' in html
    assert 'data-list="/sessions/list"><i hidden data-wd-total="4" data-q="관제소"></i>' in html      # 안쪽 맨 앞이 표지
    assert html.index(ui.FILTERBOX_JS) < html.index(ui.SESSIONS_JS) and ui.LISTFIND_JS not in html
    assert 'data-ids="2386" data-title="a1b2c3d4 관제소 대시보드"' in html and '<span class="sl-t" data-wd-name>' in html
    plain = sl.render_page("tok", {}, now=NOW)
    assert 'data-ids="" data-title="77777777 이름 없는 &lt;세션&gt;"' in plain


def test_real_rows_beyond_three_days_are_counted():
    """조립까지 실제로 — 3일 안 하나, 3일 밖 하나가 같은 글에 걸리면 전체 2, 보이는 것 1, 더 보기 1."""
    conn = tracker.connect()
    try:
        for bg, ago in (("11111111", 1), ("22222222", 7), ("33333333", 8)):
            iid = tracker.create(conn, "딴 일" if bg == "33333333" else f"배포 {ago}일 전", size="M")
            conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
            conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin) VALUES (?,?,'',?,?,'launch')",
                         (iid, f"i{iid}", (NOW - dt.timedelta(days=ago)).isoformat(), bg))
        conn.commit()
    finally:
        conn.close()
    html = _frag("배포")
    assert (_keys(html), _mark(html), _more(html)[1]) == (["11111111"], ("2", "배포"), "더 보기 1 ▸")
    assert sorted(_keys(_frag("배포", more="1"))) == ["11111111", "22222222"]


def test_open_row_that_does_not_match_is_still_drawn():
    """`?s=` 로 펼친 행이 글에 안 맞아도 서버는 그린다 — 화면이 숨겼다가 글을 지우면 되돌린다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "펼친 일", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin) VALUES (?,?,'',?,?,'launch')",
                     (iid, f"i{iid}", (NOW - dt.timedelta(hours=1)).isoformat(), "44444444"))
        conn.commit()
    finally:
        conn.close()
    html = sl.render_page("tok", {"view": ["rounds"], "s": ["44444444"], "q": ["딴 글"]}, now=NOW)
    assert 'class="sl-item open" data-key="44444444"' in html and "찾은 회차" in html
    html = sl.render_page("tok", {"view": ["rounds"], "s": ["44444444"], "q": ["펼친"]}, now=NOW)
    assert html.count('data-key="44444444"') == 1 and "찾은 회차" not in html


def test_box_and_more_addresses_are_not_the_old_talk_address():
    """칸이 싣는 주소와 「더 보기」 주소는 새로 고쳐도 세션 화면이다. `q` 만 있는 주소는 그대로 302 다(#2417)."""
    assert talklist.legacy_redirect({"view": ["rounds"], "q": ["가"]}) is None
    assert talklist.legacy_redirect({"view": ["rounds"], "s": ["abcd1234"], "q": ["가"]}) is None
    assert talklist.legacy_redirect({"more": ["1"], "q": ["가"]}) is None
    assert talklist.legacy_redirect({"q": ["가"]}) == "/issues?q=%EA%B0%80"


def test_console_passes_the_text_to_page_and_fragment(lists):
    from helpers import LiveConsole
    with LiveConsole() as lc:
        code, body = lc.get("/sessions?view=rounds&q=1204")
        assert code == 200 and _keys(body) == ["beefcafe"] and 'value="1204"' in body
        code, body = lc.get("/sessions/list?q=1204")
        assert code == 200 and _keys(body) == ["beefcafe"] and _mark(body) == ("1", "1204")


# ── 스크립트 ──────────────────────────────────────────────────────────────

# `test_filterbox_js` 가짜 DOM 에 sessions.js 가 쓰는 것(클래스 선택자·classList·dataset·조각 갈기·행 자리)을 더한다.
# 조각은 글자 대신 짓는 함수다 — `FRAG[글자]()` 가 자식 목록을 돌려준다.
_MORE = r"""
function simple(el, s){
  var at = [], rest = s.replace(/\[([a-z-]+)(?:="([^"]*)")?\]/gi, function(_, k, v){ at.push([k, v]); return ''; });
  var m = /^([a-z]*)((?:\.[\w-]+)*)$/i.exec(rest);
  if (!m) throw new Error('선택자 모름: ' + s);
  if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
  var cls = (el.getAttribute('class') || '').split(' ');
  return m[2].split('.').filter(Boolean).every(function(c){ return cls.indexOf(c) >= 0; }) &&
    at.every(function(a){ return el.hasAttribute(a[0]) && (a[1] === undefined || el.getAttribute(a[0]) === a[1]); });
}
var P = El.prototype, FRAG = {};
function get(k, f){ Object.defineProperty(P, k, {get: f, configurable: true}); }
get('id', function(){ return this.getAttribute('id') || ''; });
get('style', function(){ return this._st || (this._st = {}); });
get('parentNode', function(){ return this.parentElement; });
get('firstChild', function(){ return this.children[0] || null; });
get('nextSibling', function(){ return this.nextElementSibling; });
get('classList', function(){
  var me = this, list = function(){ return (me.getAttribute('class') || '').split(' ').filter(Boolean); };
  return {contains: function(c){ return list().indexOf(c) >= 0; },
          toggle: function(c, on){ var l = list().filter(function(x){ return x !== c; }); if (on) l.push(c); me.setAttribute('class', l.join(' ')); }};
});
get('dataset', function(){
  var me = this;
  return new Proxy({}, {get: function(_, k){ var v = me.getAttribute('data-' + k); return v === null ? undefined : v; },
    set: function(_, k, v){ me.setAttribute('data-' + k, v); return true; }, deleteProperty: function(_, k){ me.removeAttribute('data-' + k); return true; }});
});
P.remove = function(){
  var p = this.parentElement; if (!p) return;
  p.children.splice(p.children.indexOf(this), 1); p.kids.splice(p.kids.indexOf(this), 1); this.parentElement = null; };
P.insertBefore = function(n, ref){
  n.remove();
  if (!ref) return this.add(n);
  n.parentElement = this; this.children.splice(this.children.indexOf(ref), 0, n); this.kids.splice(this.kids.indexOf(ref), 0, n); return n; };
P.replaceWith = function(n){ this.parentElement.insertBefore(n, this); this.remove(); };
P.appendChild = function(f){ var me = this; f.children.slice().forEach(function(k){ k.remove(); me.add(k); }); };
P.getBoundingClientRect = function(){ return {top: 0}; };
P.scrollIntoView = function(){};
P.contains = function(n){ for (var e = n; e; e = e.parentElement) if (e === this) return true; return false; };
Object.defineProperty(P, 'innerHTML', {get: function(){ return ''; }, set: function(t){
  var me = this; me.kids = []; me.children = [];
  if (me.tagName === 'TEMPLATE') me.content = me;
  (FRAG[t] ? FRAG[t]() : t ? [h('p', {}, [t])] : []).forEach(function(k){ me.add(k); });
}});

function mark(q, n){ return h('i', {hidden: '', 'data-wd-total': n, 'data-q': q}); }
function item(key, title, iid, open){
  return h('div', {'class': 'sl-item' + (open ? ' open' : ''), 'data-key': key, 'data-ids': iid || '', 'data-title': key + ' ' + title}, [
    h('div', {'class': 'sl-row', 'aria-expanded': open ? 'true' : 'false'}, [h('span', {'class': 'sl-t', 'data-wd-name': ''}, [title])]),
    h('div', open ? {'class': 'sl-ex'} : {'class': 'sl-ex', hidden: ''}, open ? [h('p', {}, ['단계'])] : [])]);
}
function grp(g, kids){
  return h('section', {id: 'sl-g-' + g, 'class': 'sl-grp sl-' + g}, [h('h2', {'class': 'sl-sec'}, [h('b', {}, [String(kids.length)])]),
    h('div', {'class': 'sl-list'}, kids)]);
}
function fold(kids, open){ var d = h('details', {'class': 'sl-old'}, kids); d.open = !!open; return d; }
function chips(gs){ return h('div', {'class': 'sl-chips'}, gs.map(function(g){ return h('a', {href: '#sl-g-' + g}, [h('b', {}, ['9'])]); })); }
function tail(q){ return h('div', {'data-sl-tail': ''}, [h('p', {'class': 'sl-more'}, [h('a', {'data-keepq': '', href: '/sessions?more=1' + (q ? '&q=' + q : '')}, ['더 보기'])])]); }
/* 서버 목록 셋 — 빈 글 · 「가」(끝남 묶음의 행과 접힘 안 행) · 「나」 */
function full(open){
  return [mark('', ''), chips(['wait', 'ended']),
          grp('wait', [item('aaaa0001', '나 하나', '11', open === 'aaaa0001'), fold([item('aaaa0002', '가 접힘', '12', open === 'aaaa0002')], open === 'aaaa0002')]),
          grp('ended', [item('aaaa0003', '가 끝남', '13', open === 'aaaa0003'), item('aaaa0004', '다 끝남', '14')]), tail(), fzero('세션이')];
}
FRAG['빈'] = function(){ return full(); };
FRAG['가'] = function(){ return [mark('가', '5'), chips(['wait', 'ended']), grp('wait', [fold([item('aaaa0002', '가 접힘', '12')], true)]),
                                 grp('ended', [item('aaaa0003', '가 끝남', '13')]), tail('%EA%B0%80'), fzero('세션이')]; };
FRAG['나'] = function(){ return [mark('나', '1'), chips(['wait']), grp('wait', [item('aaaa0001', '나 하나', '11')]), fzero('세션이')]; };
FRAG['없'] = function(){ return [mark('없', '0'), fzero('세션이')]; };

var R;
/* 화면 하나를 세우고 sessions.js 까지 싣는다 — o: open(펼친 행) · more · value(주소의 글) · rows(첫 목록) */
function screen(o){
  o = o || {};
  R = h('div', {id: 'sl', 'data-wd-sl': '', 'data-list': '/sessions/list' + (o.more ? '?more=1' : '')}, o.rows || full(o.open));
  boot({nodes: [h('div', {'class': 'fbox-bar'}, [fbox({'data-wd-lst': '[data-wd-sl]', 'data-unit': '세션', value: o.value || ''})]), R]});
  W.reqs = []; W.vis = 'visible'; W.late = null;
  W.doc.getElementById = function(id){ return id === 'sl' ? R : null; };
  W.doc.createElement = function(t){ return h(t, {}); };
  Object.defineProperty(W.doc, 'visibilityState', {get: function(){ return W.vis; }});
  W.win.addEventListener = function(){}; W.win.scrollBy = function(){};
  new Function('document', 'window', 'setInterval', 'setTimeout', 'clearTimeout', 'fetch', 'history', SL)(
    W.doc, W.win, function(f){ W.every = f; }, function(f, ms){ W.late = [f, ms]; return 1; }, function(){ W.late = null; },
    function(u){ return new Promise(function(res, rej){
      W.reqs.push({u: u, ok: function(t){ res({ok: true, text: function(){ return Promise.resolve(t); }}); return W.flush(); },
                   bad: function(s){ res({ok: false, status: s}); return W.flush(); }, fail: function(){ rej(new Error('net')); return W.flush(); }}); }); },
    {replaceState: function(a, b, u){ W.url = u; W.urls++; }});
}
/* 치고 쉬고 답을 준다 */
async function typed(q, t){ W.type(q); W.tick(); await W.reqs[W.reqs.length - 1].ok(t); }
function shown(){ return R.querySelectorAll('.sl-item').filter(function(x){ return !x.hidden && !(x.closest('.sl-grp') || {}).hidden; }).map(function(x){ return x.dataset.key; }); }
function at(key){ return R.querySelector('.sl-item[data-key="' + key + '"]'); }
function opened(){ return R.querySelectorAll('.sl-item.open').map(function(x){ return x.dataset.key; }); }
function click(key){ var row = at(key).querySelector('.sl-row'); R.listeners.click.forEach(function(f){ f({target: row, preventDefault: function(){}}); }); }
function staleLine(){ return W.body.querySelectorAll('p').filter(function(x){ return x.className === 'sl-stale'; }).length; }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.FILTERBOX_JS)}, SL = {json.dumps(ui.SESSIONS_JS)};\n" + _HARNESS + _MORE
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e);"
                   " process.exit(3); });")


GA = "%EA%B0%80"


def test_js_address_always_has_the_view_and_the_text():
    got = _run(r"""
      var r = {};
      screen();
      W.type('가'); W.tick();
      r.typed = [W.url, W.reqs[0].u];
      await W.reqs[0].ok('가');
      click('aaaa0003'); r.open = W.url;
      W.type('가 끝'); W.tick(); r.both = W.url;
      W.type(''); W.tick(); r.clear = W.url;
      screen({more: 1});
      W.type("가'~"); W.tick(); r.more = [W.url, W.reqs[0].u, R.querySelector('.sl-more a').getAttribute('href')];
      return r;
    """)
    assert got["typed"] == [f"/sessions?view=rounds&q={GA}", f"/sessions/list?q={GA}"]
    assert got["open"] == f"/sessions?view=rounds&s=aaaa0003&q={GA}"                 # 펼칠 때도 글을 지닌다
    assert got["both"] == f"/sessions?view=rounds&s=aaaa0003&q={GA}%20%EB%81%9D"      # 칠 때도 펼친 행을 지닌다
    assert got["clear"] == "/sessions?view=rounds&s=aaaa0003"
    assert got["more"] == [f"/sessions?view=rounds&more=1&q={GA}%27%7E", f"/sessions/list?more=1&q={GA}%27%7E",
                           f"/sessions?more=1&q={GA}%27%7E"]


def test_js_address_carries_the_path_prefix():
    """경로 접두가 선 배포 사본 — 칸이 싣는 주소에도 접두가 붙는다(`ui.BasedJS`)."""
    based = ui.SESSIONS_JS.based("/watchdog")
    assert "return WDB + '/sessions?' + qs.join('&')" in based and "return '/sessions?'" not in based


def test_js_filters_at_once_then_follows_the_server():
    got = _run(r"""
      var r = {};
      screen();
      W.type('가');
      var n = function(g){ var e = R.querySelector('.sl-' + g); return e ? [e.hidden, e.querySelector('.sl-sec b').textContent,
        R.querySelector('.sl-chips a[href="#sl-g-' + g + '"] b').textContent] : null; };
      r.local = [W.out.textContent, shown(), n('wait'), n('ended'), R.querySelector('[data-sl-tail]').hidden];
      W.type('나');
      r.group = [shown(), n('ended'), R.querySelector('details.sl-old').hidden, R.querySelector('.sl-chips a[href="#sl-g-ended"]').style.display];
      await typed('가', '가');
      r.served = [W.out.textContent, shown(), R.querySelector('details.sl-old').open, R.querySelector('[data-sl-tail]').hidden];
      await typed('없', '없');
      r.zero = [W.out.textContent, R.querySelector('[data-wd-fzero]').hidden];
      await typed('', '빈');
      r.clear = [W.out.textContent, shown().length, R.querySelector('details.sl-old').open, n('ended')];
      return r;
    """)
    assert got["local"] == ["세션 2건+", ["aaaa0002", "aaaa0003"], [False, "1", "1"], [False, "1", "1"], True]
    assert got["group"] == [["aaaa0001"], [True, "0", "0"], True, "none"]            # 빈 묶음·접힘·칩은 숨는다
    assert got["served"] == ["세션 5건", ["aaaa0002", "aaaa0003"], True, False]
    assert got["zero"] == ["세션 0건", False]
    assert got["clear"] == ["", 4, False, [False, "2", "2"]]


def test_js_refetch_carries_the_text_and_drops_late_answers():
    got = _run(r"""
      var r = {};
      screen();
      W.every(); r.plain = W.reqs[0].u;
      W.type('가');                                                  // 재조회가 오기 전에 쳤다
      await W.reqs[0].ok('빈');
      r.late = [R.querySelector('[data-wd-total]').getAttribute('data-q'), shown(), W.out.textContent];
      W.tick(); await W.reqs[1].ok('가');
      W.every(); r.url = W.reqs[2].u;
      await W.reqs[2].ok('가');
      r.same = [W.out.textContent, shown(), W.timers.length]; W.tick(); r.asked = W.reqs.length;      // 맞췄다고 또 받지 않는다
      W.every(); await typed('나', '나');                             // 「가」 재조회와 「나」 받기가 엇갈린다
      await W.reqs[3].ok('가');
      r.cross = [shown(), W.out.textContent];
      W.vis = 'hidden'; W.every(); r.hidden = W.reqs.length;
      return r;
    """)
    assert got["plain"] == "/sessions/list" and got["url"] == f"/sessions/list?q={GA}"
    assert got["late"] == ["", ["aaaa0002", "aaaa0003"], "세션 2건+"]
    assert got["same"][:2] == ["세션 5건", ["aaaa0002", "aaaa0003"]] and got["asked"] == 3
    assert got["cross"] == [["aaaa0001"], "세션 1건"] and got["hidden"] == 5


def test_js_asks_again_soon_while_the_server_is_still_counting():
    got = _run(r"""
      FRAG['가 세는 중'] = function(){ var l = FRAG['가'](), m = mark('가', ''); m.setAttribute('data-pending', ''); return [m].concat(l.slice(1)); };
      var r = {};
      screen(); r.idle = W.late;
      await typed('가', '가 세는 중');
      r.pending = [W.out.textContent, W.late[1]];
      W.late[0](); r.url = W.reqs[1].u; await W.reqs[1].ok('가');
      r.done = [W.out.textContent, W.late];
      screen({value: '가', rows: FRAG['가 세는 중']()}); r.page = W.late[1];     // 주소로 연 화면도
      return r;
    """)
    assert got == {"idle": None, "pending": ["세션 2건+", 5000], "url": f"/sessions/list?q={GA}", "done": ["세션 5건", None], "page": 5000}


def test_js_failure_uses_the_stale_line_and_keeps_the_list():
    got = _run(r"""
      var r = {};
      screen();
      W.type('가'); W.tick(); await W.reqs[0].bad(500);
      r.http = [staleLine(), shown(), W.out.textContent];
      W.every(); await W.reqs[1].fail(); W.tick();
      r.net = [staleLine(), W.reqs.length];                           // 실패한 재조회가 요청을 하나 더 부르지 않는다
      W.every(); await W.reqs[2].ok('가');
      r.ok = [staleLine(), W.out.textContent];
      W.every(); await W.reqs[3].ok('로그인 쪽');                       // 표지 없는 200
      r.wrong = [staleLine(), shown()];
      W.every(); await W.reqs[4].ok('가');
      W.type('나'); W.tick(); W.type('가'); W.tick(); await W.reqs[5].fail();
      r.left = [staleLine(), W.reqs.length];                          // 떠난 글의 실패는 말하지 않는다
      return r;
    """)
    assert got["http"] == [1, ["aaaa0002", "aaaa0003"], "세션 2건+"]
    assert got["net"] == [1, 2] and got["ok"] == [0, "세션 5건"]
    assert got["wrong"] == [1, ["aaaa0002", "aaaa0003"]] and got["left"] == [0, 6]


def test_js_open_row_that_does_not_match_hides_and_comes_back():
    got = _run(r"""
      var r = {};
      screen({open: 'aaaa0001'});
      var ex = at('aaaa0001').querySelector('.sl-ex');
      await typed('가', '가');
      var kept = at('aaaa0001');
      r.kept = [opened(), kept.hidden, R.children.indexOf(kept), shown(), W.url, W.out.textContent];
      W.every(); await W.reqs[1].ok('가');
      r.again = [opened(), at('aaaa0001').hidden, R.querySelectorAll('.sl-item[data-key="aaaa0001"]').length];
      await typed('', '빈');
      r.back = [opened(), at('aaaa0001').hidden, !!at('aaaa0001').closest('.sl-wait'), at('aaaa0001').querySelector('.sl-ex') === ex, W.url,
                R.querySelectorAll('.sl-item[data-key="aaaa0001"]').length];
      screen({open: 'aaaa0002'});                                     // 접힘 안 행 — 돌아오면 접힘도 연다
      await typed('나', '나'); r.fold = [at('aaaa0002').hidden];
      await typed('', '빈'); r.fold.push(R.querySelector('details.sl-old').open, opened());
      return r;
    """)
    assert got["kept"] == [["aaaa0001"], True, 1, ["aaaa0002", "aaaa0003"], f"/sessions?view=rounds&s=aaaa0001&q={GA}", "세션 5건"]
    assert got["again"] == [["aaaa0001"], True, 1]
    assert got["back"] == [["aaaa0001"], False, True, True, "/sessions?view=rounds&s=aaaa0001", 1]
    assert got["fold"] == [True, True, ["aaaa0002"]]


def test_js_fold_openness_follows_the_person_only_for_the_same_text():
    got = _run(r"""
      var r = [], d = function(){ return R.querySelector('details.sl-old'); };
      screen();
      await typed('가', '가'); r.push(d().open);                        // 거르는 동안 서버가 연 채로
      d().open = false; W.every(); await W.reqs[1].ok('가'); r.push(d().open);      // 같은 글 — 사람이 닫은 그대로
      await typed('', '빈'); r.push(d().open);
      d().open = true; W.every(); await W.reqs[3].ok('빈'); r.push(d().open);
      return r;
    """)
    assert got == [True, False, False, True]


def test_js_enter_opens_the_top_row_and_focuses_it():
    got = _run(r"""
      var r = {}, foc = function(){ return W.focused && W.focused.closest('.sl-item') ? W.focused.closest('.sl-item').dataset.key + ' ' + W.focused.getAttribute('class') : null; };
      screen({open: 'aaaa0001'});
      W.type('가'); W.key('Enter');
      r.wait = [W.reqs.length, opened(), foc()];                       // 서버 목록이 오면 고른다
      await W.reqs[0].ok('가');
      r.enter = [opened(), foc(), W.nav, W.sw.length, W.url];
      var d = R.querySelector('details.sl-old'); d.open = false;
      W.key('Enter'); r.again = [opened(), d.open];                    // 이미 펼친 행은 닫지 않는다. 닫힌 접힘은 연다
      W.type('없'); W.key('Enter'); await W.reqs[W.reqs.length - 1].ok('없');
      r.none = [W.sw, opened()];
      W.sw = []; W.type('가'); W.key('Enter'); W.inp.value = '가나'; await W.reqs[W.reqs.length - 1].ok('가');
      r.moved = [W.sw.length, W.nav];
      return r;
    """)
    assert got["wait"] == [1, ["aaaa0001"], None]
    assert got["enter"] == [["aaaa0002"], "aaaa0002 sl-row", None, 0, f"/sessions?view=rounds&s=aaaa0002&q={GA}"]
    assert got["again"] == [["aaaa0002"], True]
    assert got["none"] == [[[None, "없"]], ["aaaa0002"]]
    assert got["moved"] == [0, None]


def test_js_found_row_outside_the_server_count_is_not_called_zero():
    """주소 `?s=` 로 연 14일 밖 행이 글에 맞으면 화면에 서 있다 — 칸이 0건이라 하지 않는다. 안 맞으면 묶음째 숨는다."""
    got = _run(r"""
      var rows = function(){ return [mark('옛', '0'), h('section', {'class': 'sl-grp sl-found'}, [h('h2', {'class': 'sl-sec'}, [h('b', {}, ['1'])]),
        item('bbbb0001', '옛 일', '3', true)]), fzero('세션이')]; };
      screen({value: '옛', rows: rows()});
      var r = [W.out.textContent, R.querySelector('[data-wd-fzero]').hidden, shown(), W.reqs.length];
      W.type('딴');
      return r.concat([shown(), R.querySelector('.sl-found').hidden]);
    """)
    assert got == ["세션 1건", True, ["bbbb0001"], 0, [], True]
