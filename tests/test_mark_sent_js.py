"""화면 마킹 — 담기의 답을 듣기 전에 화면을 옮길 때(이슈 #20568 리뷰 반영). 옮기기를 붙들고, 못 붙든 것은 다음 문서가 서버에 묻는다.
같은 리뷰에서 고친 그림 다시 읽기, Esc 차례, 틀 밑 입력칸 초점, 셸 두 번 누름 막이도 여기서 잰다. 가짜 브라우저는 test_mark_multi_js 의 것이다."""
from test_mark_multi_js import _run

_TOOLS = r"""
function tick(w, ms){ var t = w.timers.filter(function(t){ return t.ms === ms && !t.done; }).pop(); if (!t) return false; t.done = 1; t.f(); return true; }
function boot(o, tab, path, more){
  var nav = {}, w = boot2(Object.assign({world: o, tab: tab, path: path, bake: false}, more, {win: Object.assign({navigation: {addEventListener: function(t, f){ nav.f = f; }}}, (more || {}).win)}));
  w.to = function(url, how){ var e = {cancelable: true, navigationType: how || 'push', destination: {url: url, sameDocument: false}, held: false, preventDefault: function(){ this.held = true; }}; nav.f(e); return e.held; };
  w.asks = function(){ return w.calls.filter(function(c){ return /\/inbox\/mark\?/.test(c.url); }); };
  w.says = function(){ return w.bar() ? w.hint() : null; };
  w.err = function(){ return w.box().querySelector('.markerr').textContent; };
  return w;
}
/* 화면 /issues 에서 자리 하나와 메모를 적고 「담기」를 누른 문서 */
async function sent(o, tab, more){ var a = boot(o, tab, '/issues', more); await a.cfg('off', 12); a.on(); a.click(); a.memo('담는 중'); a.press(0); await flush(); return a; }
async function next(o, tab, path){ var b = boot(o, tab, path || '/merge'); await b.cfg('off', 12); await flush(); return b; }
async function answer(w, obj, status){ w.reply(w.last(), status || 200, obj); await flush(); await flush(); }
function ahead(ms){ var f = Date.now; Date.now = function(){ return f() + ms; }; }       // 시간이 흐른다
function done(w, extra){ return {group: 5, n: 1, sent: Object.assign({state: 'done', answer: {ok: true, group: 5, n: 1}, payload: JSON.stringify(w.sent().payload)}, extra)}; }
"""


def _go(scenario):
    return _run(_TOOLS + scenario)


# ── 담는 중에 옮긴다 ─────────────────────────────────────────────────────────

def test_moving_while_sending_waits_for_the_answer():
    got = _go(r"""
      var o = world(), a = await sent(o, {}), r = [];
      r.push(a.to('/back', 'traverse'), a.to('/merge'), a.says(), a.went.length);
      await answer(a, {ok: true, group: 5, n: 1}); await settle();
      r.push(a.went, o.mark(), a.to('/b')); return r;
    """)
    assert got == [False, True, "담는 중이다 — 끝나면 옮긴다", 0, [["assign", "/merge", 0]], None, False]


def test_pressing_again_does_not_restart_the_wait():
    """붙드는 6초는 처음 누른 때부터다 — 답답해서 거듭 눌러도 늘어나지 않는다. 풀린 뒤의 새 붙듦은 다시 6초다."""
    got = _go(r"""
      function left(w){ return Math.round(w.timers[w.timers.length - 1].ms / 1000); }
      var o = world(), a = await sent(o, {}), r = []; a.to('/merge'); r.push(left(a)); ahead(4000); a.to('/inbox'); r.push(left(a)); a.timers[a.timers.length - 1].f(); await settle(); r.push(a.went);
      await answer(a, {error: '꽉 찼다'}, 500); a.press(0); await flush(); a.to('/merge'); r.push(left(a)); return r;
    """)
    assert got == [6, 2, [["assign", "/inbox", 0]], 6]


def test_moving_goes_on_when_the_answer_is_too_late():
    """붙드는 것은 6초까지다. 그 뒤 옮긴 문서는 답을 못 들었다는 표식(`left`)을 남긴다."""
    got = _go(r"""
      var o = world(), a = await sent(o, {}), r = []; r.push(a.to('/merge'), tick(a, 6000)); await settle();
      r.push(a.went.length, a.to('/merge')); o.leave(a); var m = o.mark(); r.push(m.left > 0, m.send > 0, m.at); return r;
    """)
    assert got == [True, True, 1, False, True, True, "/inbox/mark"]


def test_a_failure_during_the_move_is_told_once_on_the_next_screen():
    got = _go(r"""
      var o = world(), tab = {}, a = await sent(o, tab), r = []; a.to('/merge'); await answer(a, {error: '꽉 찼다'}, 500); await settle();
      r.push(a.went.length, o.mark().miss, o.mark().send); o.leave(a);
      var b = await next(o, tab); r.push([b.says(), b.asks().length, o.mark().miss === undefined, tick(b, 6000), b.says(), b.chip() !== null]); b.win.doc.fire('focus'); o.leave(b);
      var c = await next(o, tab); r.push([c.says(), c.chip() !== null]);
      return r;
    """)
    assert got == [1, "/inbox/mark", 0, ["담지 못했다 — 마크는 그대로 있다", 0, True, True, None, True], [None, True]]


def test_a_failure_without_a_move_leaves_nothing_for_the_next_screen():
    got = _go(r"""
      var o = world(), tab = {}, a = await sent(o, tab), r = []; await answer(a, {error: '꽉 찼다'}, 500); r.push(a.err(), o.mark().miss === undefined); o.leave(a);
      var b = await next(o, tab); r.push(b.says()); return r;
    """)
    assert got == ["꽉 찼다", True, None]


# ── 답을 못 듣고 떠났다 — 다음 문서가 묻는다 ─────────────────────────────────

def test_the_next_document_asks_and_ends_a_mark_the_server_took():
    """처리 중이라는 답은 몇 번이 와도 「모른다」로 세지 않는다."""
    got = _go(r"""
      var o = world(), tab = {}, a = await sent(o, tab), r = [], id = o.mark().id; o.leave(a);
      var b = await next(o, tab); r.push(b.asks()[0].url === '/inbox/mark?id=' + id + '&at=%2Finbox%2Fmark', b.posts().length);
      for (var i = 0; i < 4; i++) { await answer(b, {sent: {state: 'busy'}}); r.push(o.mark().send > 0 && tick(b, 700)); await flush(); }
      await answer(b, done(a)); r.push(b.asks().length, o.mark(), b.chip(), b.says());
      return r;
    """)
    assert got == [True, 0, True, True, True, True, 5, None, None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 1건"]


def test_a_mark_the_server_never_got_stays_and_says_so():
    """세 번 모른다고 해야 표식을 뗀다(요청이 아직 가는 중일 수 있다). 물음에 답이 없었으면 담겼는지 모른다고 말한다."""
    got = _go(r"""
      async function walk(reply, status){
        var o = world(), tab = {}, a = await sent(o, tab), r = []; o.leave(a); var b = await next(o, tab);
        for (var i = 0; i < 3; i++) { r.push(o.mark().send > 0); await answer(b, reply, status); if (i < 2) tick(b, 700); await flush(); }
        r.push(o.mark().send, o.mark().left === undefined, b.says(), b.asks().length, tick(b, 6000));
        b.go(); b.press(0); await flush(); r.push(b.posts().length); return r;
      }
      return [await walk({sent: {state: 'none', up: 9999}}), await walk({}, 502)];
    """)
    tail = [3, True, 1]
    assert got == [[True, True, True, 0, True, "담지 못했다 — 마크는 그대로 있다", *tail],
                   [True, True, True, 0, True, "담겼는지 확인하지 못했다 — 마크는 그대로 있다", *tail]]


def test_places_added_after_an_unheard_answer_are_kept():
    """받은 자리만 빼고 그 뒤 더한 자리를 남긴다(자리는 표식이 60초로 죽은 뒤부터 더할 수 있다). 마크 메모를 고쳤으면 통째로 남는다."""
    got = _go(r"""
      async function walk(change){
        var o = world(), tab = {}, a = await sent(o, tab); o.leave(a);
        var s = JSON.parse(o.ls['wd.mark']); s.mark.send -= 61000; s.mark.places[0].picT -= 61000; o.ls['wd.mark'] = JSON.stringify(s); var b = await next(o, tab); await change(b); await flush();
        await answer({last: function(){ return b.asks()[0]; }, reply: b.reply}, done(a)); var m = o.mark();
        return [m.places.map(function(p){ return p.n; }), m.memo, m.cur, m.send, b.says()];
      }
      return [await walk(async function(b){ b.chip().querySelector('.mkc-add').click(); b.click(); }),
              await walk(async function(b){ b.go(); b.memo('고친 글'); })];
    """)
    assert got == [[[2], "담는 중", 2, 0, "앞서 누른 것은 담겼다 — 그 뒤 더하거나 고친 자리만 남겼다"],
                   [[1], "고친 글", 1, 0, "앞서 누른 것은 담겼다 — 그 뒤 고친 것이 있어 마크를 남겼다. 다시 담으면 한 건이 더 생긴다"]]


# ── 화면은 그대로인데 답이 끊겼다 ────────────────────────────────────────────

_CUT = r"""
async function cut(w, c){ c = c || w.last(); c.res({ok: false, status: 502, json: function(){ return Promise.reject(new Error('html')); }}); await flush(); await flush(); tick(w, 0); await flush(); }
async function none(w, reply, status){ for (var i = 0; i < 3; i++) { await answer(w, reply, status); if (i < 2) tick(w, 700); await flush(); } }
"""


def test_a_lost_answer_is_asked_without_leaving_the_screen():
    """서버는 받았을 수 있다 — 떠나지 않아도 묻는다. 묻는 동안 단추는 막혀 있고, 받았으면 담은 것으로 끝낸다."""
    got = _go(_CUT + r"""
      var o = world(), a = await sent(o, {}), r = [], ans = done(a), b0 = a.box().querySelector('.btns').children[0]; await cut(a);
      r.push(a.asks().length, a.posts().length, b0.textContent, b0.disabled); await answer(a, ans);
      r.push(o.mark(), a.box(), a.says()); return r;
    """)
    assert got == [1, 1, "확인하는 중…", True, None, None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 1건"]


def test_a_lost_answer_the_server_does_not_know_says_so_in_the_box():
    """서버가 그때부터 떠 있었는데 모르면 안 담긴 것이고, 못 물었으면 모른다고 한다. 다시 누를 수 있다. 패널처럼 표지를 안 세우는 문서도 묻는다."""
    got = _go(_CUT + r"""
      async function walk(reply, status, more){
        var o = world(), a = await sent(o, {}, more), b0 = a.box().querySelector('.btns').children[0], r; await cut(a); await none(a, reply, status);
        r = [a.err(), a.open(), o.mark().send, b0.textContent, b0.disabled]; a.press(0); await flush(); r.push(a.posts().length); return r;
      }
      return [await walk({sent: {state: 'none', up: 9999}}), await walk({}, 502), await walk({sent: {state: 'none', up: 9999}}, 200, {nochrome: true})];
    """)
    tail = [True, 0, "담기", False, 2]
    assert got == [["담지 못했다 — 마크는 그대로 있다", *tail], ["담겼는지 확인하지 못했다 — 마크는 그대로 있다", *tail], ["담지 못했다 — 마크는 그대로 있다", *tail]]


def test_a_lost_answer_during_a_held_move_is_told_on_the_next_screen():
    got = _go(_CUT + r"""
      var o = world(), tab = {}, a = await sent(o, tab), r = []; a.to('/merge'); await cut(a); r.push(a.went.length); await none(a, {}, 502); await settle(); r.push(a.went.length); o.leave(a);
      var b = await next(o, tab); r.push(b.says(), b.asks().length); return r;
    """)
    assert got == [0, 1, "담겼는지 확인하지 못했다 — 마크는 그대로 있다", 0]


# ── 답을 못 듣고 끝난 담기의 나머지 ──────────────────────────────────────────

def test_a_document_that_died_without_a_word_is_asked_about_after_a_minute():
    """`pagehide` 도 못 부르고 죽은 문서의 표식은 60초가 되는 때 산 문서가 묻는다 — 그 순간 깨우는 것이 없으면 아무도 안 묻는다."""
    got = _go(r"""
      var o = world(), tab = {}, a = await sent(o, tab), r = []; a.win.doc.gone = true; var b = await next(o, tab); r.push(b.asks().length);
      var t = b.timers.filter(function(t){ return t.ms > 50000 && t.ms <= 60100; }).pop(); r.push(!!t);
      ahead(60100);
      if (t) t.f(); else return r; await flush(); r.push(b.asks().length); await answer(b, done(a)); r.push(o.mark(), b.says()); return r;
    """)
    assert got == [0, True, 1, None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 1건"]


def test_a_console_that_restarted_cannot_say_it_was_not_saved():
    """콘솔이 보낸 뒤에 다시 떴으면 기억이 없는 것이지 안 담긴 것이 아니다. 뜬 때를 안 주는 옛 콘솔도 같다."""
    got = _go(_CUT + r"""
      async function walk(up){
        var o = world(), tab = {}, a = await sent(o, tab); o.leave(a); var s = JSON.parse(o.ls['wd.mark']); s.mark.send -= 5000; o.ls['wd.mark'] = JSON.stringify(s);
        var b = await next(o, tab); await none(b, {sent: Object.assign({state: 'none'}, up)}); return [b.says(), o.mark().send];
      }
      return [await walk({up: 60}), await walk({up: 2}), await walk({})];
    """)
    unsure = ["담겼는지 확인하지 못했다 — 마크는 그대로 있다", 0]
    assert got == [["담지 못했다 — 마크는 그대로 있다", 0], unsure, unsure]


def test_another_visible_window_lets_the_one_that_left_speak_first():
    """보이는 창이 둘이면 담기를 누른 창이 말한다. 그 창이 5초 안에 안 뜨면(닫았다) 옆 창이 맡는다."""
    got = _go(_CUT + r"""
      async function walk(how, back){
        var o = world(), tab = {}, side = await next(o, {}, '/inbox'), a = await sent(o, tab), r = [];
        if (how === 'miss') { a.to('/merge'); await answer(a, {error: '꽉 찼다'}, 500); await settle(); }
        o.leave(a); side.win.doc.fire('focus'); await flush(); r.push(side.says(), side.asks().length);
        if (!back) { var t = side.timers.filter(function(t){ return t.ms > 4000 && t.ms <= 5100; }).pop(); if (!t) return r; ahead(5100); t.f(); await flush(); return r.concat(side.says(), side.asks().length); }
        var b = await next(o, tab); return r.concat(b.says(), b.asks().length);
      }
      return [await walk('miss', true), await walk('miss', false), await walk('left', true), await walk('left', false)];
    """)
    assert got == [[None, 0, "담지 못했다 — 마크는 그대로 있다", 0], [None, 0, "담지 못했다 — 마크는 그대로 있다", 0], [None, 0, None, 1], [None, 0, None, 1]]


# ── 담는 사이에 더 적은 것 — 보낸 것만 끝난다 ─────────────────────────────────

_GROW = r"""
/* `/issues/7`(산 세션이 붙은 이슈)에서 자리 하나를 `btn`(0 담기 · 1 세션)으로 보내는 사이에 change 가 고치고, 그 뒤 답이 온다 */
async function grow(btn, change, more){
  var o = world(), tab = {}, a = boot(o, tab, '/issues/7', more), r = {}; a.doc.ids.sessionchat = {dataset: {live: '1', iid: '7'}};
  await a.cfg((more || {}).shot || 'off', 12); a.on(); a.click(); await settle(); a.memo('담는 중'); a.press(btn); await flush();
  var c = a.posts()[0]; r.first = a.sent().payload; r.id = o.mark().id;
  if (change) await change(a, o);
  a.reply(c, 200, btn ? {ok: true, note: '#7 세션에 보냈다'} : {ok: true, id: 1, group: 5, n: 3}); await flush(); await flush(); await settle();
  var m = o.mark(), pill = a.body.children.filter(function(x){ return /markpill/.test(x.className); })[0], act = a.box() && a.box().querySelector('.btns').children;
  return Object.assign(r, {a: a, o: o, tab: tab, out: {mark: m && [m.places.map(function(p){ return p.n; }), m.memo, m.send], open: a.open(), says: a.says(), pill: pill ? [pill.textContent, pill.style.display] : null,
    ready: act && [!act[0].disabled, act[0].textContent, act[1].textContent]}});
}
function every(e, cls, out){ out = out || []; (e.children || []).forEach(function(c){ if ((' ' + c.className + ' ').indexOf(' ' + cls + ' ') >= 0) out.push(c); every(c, cls, out); }); return out; }
function note(w, k, t){ var n = every(w.box(), 'mkpn')[k]; n.value = t; n.listeners.input.forEach(function(f){ f({}); }); }
"""


def test_what_is_written_while_sending_survives_the_answer():
    """담기와 세션 갈래 모두 — 적은 글은 칸에 그대로 남고, 앞엣것이 담긴 것과 남긴 것을 함께 말한다. 단추는 다시 눌러진다."""
    got = _go(_GROW + r"""
      async function more(a){ a.memo('담는 중\n한 줄 더'); }
      var out = []; for (var b of [0, 1]) { var g = await grow(b, more); g.out.ta = g.a.box().querySelector('.markmemo').value; out.push(g.out); } return out;
    """)
    kept = {"mark": [[1], "담는 중\n한 줄 더", 0], "open": True, "ready": [True, "담기", "#7 세션에 보내기"], "ta": "담는 중\n한 줄 더"}
    assert got[0] == {**kept, "pill": ["마킹 3", "none"], "says": "앞서 누른 것은 담겼다 — 그 뒤 고친 것이 있어 마크를 남겼다. 다시 담으면 한 건이 더 생긴다"}
    assert got[1] == {**kept, "pill": None, "says": "앞서 누른 것은 세션에 갔다 — 그 뒤 고친 것이 있어 마크를 남겼다. 다시 보내면 글이 하나 더 간다"}


def test_nothing_written_while_sending_ends_the_mark_as_before():
    """반대쪽 — 안 바뀌었으면(고쳤다가 되돌린 것도) 깨끗이 비고 종전 글이 선다."""
    got = _go(_GROW + r"""
      async function back(a){ a.memo('딴 글'); a.memo('담는 중 '); }
      var out = []; for (var b of [0, 1]) for (var f of [null, back]) out.push((await grow(b, f)).out); return out;
    """)
    box = {"mark": None, "open": False, "pill": ["마킹 3", ""], "says": "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 3건", "ready": None}
    ses = {**box, "pill": None, "says": "#7 세션에 보냈다"}
    assert got == [box, box, ses, ses]


def test_a_place_added_by_another_window_survives_the_answer():
    """60초 넘게 가는 요청 — 다른 창은 더할 수 있다. 받은 자리만 빠지고 더한 자리가 남아 새 건으로 간다(같은 id, 다른 내용이라 서버가 안 삼킨다)."""
    got = _go(_GROW + r"""
      var g = await grow(0, async function(a, o){
        var s = JSON.parse(o.ls['wd.mark']); s.mark.send -= 61000; o.ls['wd.mark'] = JSON.stringify(s);
        var b = await next(o, {}, '/merge'); b.on(); b.click(); await flush(); o.b = b;
      }), r = [g.out.mark, g.out.says, every(g.o.b.box(), 'mkpl').length];
      tick(g.a, 6000); g.a.go(); g.a.press(0); await flush(); var p = g.a.sent().payload;
      r.push(p.places.map(function(x){ return x.n; }), p.path, p.memo, 'screens' in p); return r;
    """)
    assert got == [[[2], "담는 중", 0], "앞서 누른 것은 담겼다 — 그 뒤 더하거나 고친 자리만 남겼다", 1, [2], "/merge", "담는 중", False]


def test_a_note_a_frame_or_a_picture_changed_while_sending_survives():
    """자리 메모, 손잡이로 고친 넓이, 다시 찍은 그림도 그새 고친 것이다. 화면을 굴린 것은 아니다(안 찍는 설정의 좌표는 굴리면 달라진다)."""
    got = _go(_GROW + r"""
      async function two(change, more){
        var o = world(), a = boot(o, {}, '/issues', more); await a.cfg((more || {}).shot || 'off', 12); a.on(); a.click(); a.more(); a.click(a.other); await settle(); a.memo('두 곳'); a.press(0); await flush(); await flush();
        var c = a.posts()[0]; await change(a, o); a.reply(c, 200, {ok: true, id: 1, group: 5, n: 1}); await flush(); await settle(); var m = o.mark(); return [m && m.places.map(function(p){ return p.n; }), a.says()];
      }
      function move(a){ var h = every(a.box(), 'mkh')[3]; h.listeners.keydown.forEach(function(f){ f({key: 'ArrowRight', preventDefault: function(){}, stopPropagation: function(){}}); }); }
      return [await two(async function(a){ note(a, 0, '여기가 먼저'); }), await two(async function(a){ move(a); }),
              await two(async function(a){ move(a); a.memo('두 곳 더'); }), await two(async function(a){ a.win.scrollY = 300; }), await two(async function(a){ a.win.scrollY = 300; }, {shot: 'crop'}),
              await two(async function(a){ a.win.wdBake = function(){ return Promise.resolve({blob: new Blob(['b']), url: ''}); }; every(a.box(), 'bad')[0].click(); await settle(); }, {win: {wdBake: function(){ return Promise.reject(1); }}, bake: false, shot: 'crop'})];
    """)
    said = "앞서 누른 것은 담겼다 — 그 뒤 더하거나 고친 자리만 남겼다"
    gone = [None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 2곳, 묶음 1건"]
    assert got == [[[1], said], [[2], said], [[2], "앞서 누른 것은 담겼다 — 그 뒤 고친 메모와 더하거나 고친 자리만 남겼다"], gone, gone, [[1], said]]


def test_a_mark_discarded_while_sending_keeps_only_what_was_written_after():
    """누른 뒤 버렸다 — 서버는 받았으니 되살려 또 담지 않게 버린 자리도 비운다. 더 적은 것이 있으면 되돌리기가 그것을 돌려준다."""
    got = _go(_GROW + r"""
      async function drop(a){ a.press(2); } async function more(a){ a.memo('담는 중\n한 줄 더'); a.press(2); }
      var x = await grow(0, drop), y = await grow(0, more), r = [];
      [x, y].forEach(function(g){ var d = JSON.parse(g.o.ls['wd.mark']).drop; r.push([g.out.mark, g.out.says, d && d.mark.memo, d && d.mark.send]); });
      return r;
    """)
    assert got == [[None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 3건", None, None],
                   [None, "앞서 누른 것은 담겼다 — 그 뒤 고친 것은 버린 마크에 남아 있다", "담는 중\n한 줄 더", 0]]


def test_a_frame_moved_before_leaving_survives_the_later_ask():
    """담는 사이 넓이나 자리를 고치고 답을 못 들은 채 떠났다 — 다음 문서도 그 자리를 남긴다. 안 고친 자리는 빠진다."""
    got = _go(_GROW + r"""
      function drag(a){
        var fr = every(a.body, 'mkfr').filter(function(f){ return f.classList.contains('cur') || / cur/.test(f.className); })[0]; fr.closest = function(s){ return s === '.mkfr.cur' ? fr : null; };
        a.fire('pointerdown', {target: fr, button: 0}); a.fire('pointermove', {target: fr, clientX: 41, clientY: 31}); a.fire('pointerup', {target: fr, clientX: 41, clientY: 31});
      }
      async function walk(shift, bake){
        var o = world(), tab = {}, a = boot(o, tab, '/issues', {bake: !!bake}); await a.cfg('crop', 12); a.on(); a.click(); a.more(); a.click(a.other); await settle(); a.memo('두 곳'); a.press(0); await flush(); await flush();
        var sent = done(a), grip = every(a.box(), 'mkh')[3]; await settle();
        if (shift === 'move') { var w0 = o.mark().places[1].r.w; drag(a); tick(a, 120); await settle(); if (o.mark().places[1].r.w !== w0) return 'w'; }
        if (shift === 'size') { grip.listeners.keydown.forEach(function(f){ f({key: 'ArrowRight', preventDefault: function(){}, stopPropagation: function(){}}); }); tick(a, 120); await settle(); }
        o.leave(a); var b = await next(o, tab); await answer(b, sent); await settle(); var m = o.mark(); return [m && m.places.map(function(p){ return p.n; }), b.says()];
      }
      return [await walk('size'), await walk('move'), await walk('move', true), await walk(''), await walk('', true)];
    """)
    assert got == [[[2], "앞서 누른 것은 담겼다 — 그 뒤 더하거나 고친 자리만 남겼다"]] * 3 + [
                   [None, "인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 2곳, 묶음 1건"]] * 2


def test_what_survived_is_told_on_the_next_screen_when_the_move_was_held():
    got = _go(_GROW + r"""
      var g = await grow(0, async function(a){ a.memo('담는 중 더'); a.to('/merge'); }), r = [g.a.went.length]; g.o.leave(g.a);
      var b = await next(g.o, g.tab); r.push(b.says(), b.chip() === null, tick(b, 6000)); b.win.doc.fire('focus'); r.push(b.says()); return r;
    """)
    assert got == [1, "앞서 누른 것은 담겼다 — 그 뒤 고친 것이 있어 마크를 남겼다. 다시 담으면 한 건이 더 생긴다", True, True, None]


def test_an_older_answer_is_not_taken_for_the_second_press():
    """남은 마크를 또 담다가 답을 못 듣고 떠났다. 서버가 아는 것이 앞의 것뿐이면 둘째는 안 간 것이다 — 「담겼다」고 하지 않는다. 앞의 것과 같은 내용이면 담긴 것이 맞다."""
    got = _go(_GROW + r"""
      async function walk(change){
        var g = await grow(0, async function(a){ a.memo('담는 중 더'); }), r = [], ans = {sent: {state: 'done', answer: {ok: true, group: 5, n: 3}, payload: JSON.stringify(g.first)}};
        change(g.a); g.a.press(0); await flush(); g.o.leave(g.a); var b = await next(g.o, g.tab);
        for (var i = 0; i < 3 && g.o.mark(); i++) { await answer(b, ans); tick(b, 700); await flush(); }
        return [b.says(), g.o.mark() && g.o.mark().send];
      }
      return [await walk(function(){}), await walk(function(a){ a.memo('담는 중'); })];
    """)
    assert got == [["담지 못했다 — 마크는 그대로 있다", 0], ["인박스 「관제소 화면 마킹」 묶음 #5에 담았다 — 자리 1곳, 묶음 3건", None]]


# ── 그림 다시 읽기 — 못 읽은 것과 못 찍은 것은 다르다 ────────────────────────

_BACK = r"""
/* `/issues` 의 자리 하나를 저장에서 손보고(change) 같은 화면을 다시 연다 → [이 문서가 구운 수, 저장의 pic, 줄의 글] */
async function back(change, leave){
  var o = world(), tab = {}, a = boot(o, tab, '/issues', {bake: leave ? 'hang' : true}); await a.cfg('crop'); a.on(); a.click(); await settle();
  if (leave) o.leave(a); else { a.win.doc.gone = true; }
  var s = JSON.parse(o.ls['wd.mark']); change(s.mark.places[0], o); s.mark.box = ''; o.ls['wd.mark'] = JSON.stringify(s);
  var b = boot(o, tab, '/issues', {bake: true}); b.doc.querySelector = function(q){ return this.qs[q] || (/nth-child/.test(q) ? b.target : null); };
  await b.cfg('crop'); b.go(); await settle(); await settle();
  return [b.bakes, o.mark().places[0].pic, b.box().querySelector('.mkth').getAttribute('aria-label')];
}
"""


def test_a_picture_that_cannot_be_read_is_not_baked_over():
    got = _go(_BACK + "return await back(function(p, o){ Object.keys(o.pics).forEach(function(k){ delete o.pics[k]; }); });")
    assert got == [0, "ok", "자리 1 그림을 못 읽었다 — 다시 읽는 중"]


def test_a_picture_that_is_gone_can_be_taken_again_by_hand():
    """네 번(7초쯤) 못 읽으면 손으로 다시 찍는 단추가 선다. 그 전에도 뒤에도 저절로 굽지 않는다. 다른 화면의 것이면 그 화면으로 가고, 요소를 못 찾으면 단추 없이 그렇다고만 한다. 나중에라도 읽히면 그림이 선다."""
    got = _go(r"""
      async function walk(path, found){
        var o = world(), tab = {}, a = boot(o, tab, '/issues', {bake: true}); await a.cfg('crop'); a.on(); a.click(); await settle(); a.win.doc.gone = true;
        var s = JSON.parse(o.ls['wd.mark']), was = Object.assign({}, o.pics); s.mark.box = ''; o.ls['wd.mark'] = JSON.stringify(s); Object.keys(o.pics).forEach(function(k){ delete o.pics[k]; });
        var b = boot(o, tab, path, {bake: true}), r = []; b.doc.querySelector = function(q){ return this.qs[q] || (found && /nth-child/.test(q) ? b.target : null); }; await b.cfg('crop'); b.go(); await settle();
        function th(){ var t = b.box().querySelector('.mkth'); return [t.tagName, t.getAttribute('aria-label')]; }
        r.push(th()); for (var ms of [1000, 2000, 4000]) { tick(b, ms); await settle(); } r.push(th(), b.bakes);
        return {b: b, o: o, r: r, th: th, was: was};
      }
      var x = await walk('/issues', true); x.b.box().querySelector('.mkth').click(); await settle(); await settle(); x.r.push(x.b.bakes, x.o.mark().places[0].pic, Object.keys(x.o.pics).length, x.th());
      var y = await walk('/merge', true); y.b.box().querySelector('.mkth').click(); y.r.push(y.b.went, y.b.bakes);
      var z = await walk('/issues', false); Object.assign(z.o.pics, z.was); tick(z.b, 8000); await settle(); z.r.push(z.th());
      return [x.r, y.r, z.r];
    """)
    reading = ["DIV", "자리 1 그림을 못 읽었다 — 다시 읽는 중"]
    assert got == [[reading, ["BUTTON", "자리 1 그림을 못 읽었다 — 다시 찍기"], 0, 1, "ok", 1, ["BUTTON", "자리 1 그림 크게 보기"]],
                   [reading, ["BUTTON", "자리 1 그림을 못 읽었다 — 그 화면으로 가서 다시 찍기"], 0, [["assign", "/issues", 0]], 0],
                   [reading, ["DIV", "자리 1 그림을 못 읽었다"], 0, ["BUTTON", "자리 1 그림 크게 보기"]]]


def test_a_cut_off_picture_is_still_baked_again():
    """반대쪽 — 떠나며 `bad` 로 적힌 자리와 10초 넘게 `wait` 인 자리는 이어받아 굽는다. 갓 찍기 시작한 자리는 안 건드린다."""
    got = _go(_BACK + r"""
      return [await back(function(){}, true), await back(function(p){ p.pic = 'wait'; p.picT = Date.now() - 11000; }),
              (await back(function(p){ p.pic = 'wait'; p.picT = Date.now() - 1000; })).slice(0, 2)];
    """)
    assert [g[:2] for g in got] == [[1, "ok"], [1, "ok"], [0, "wait"]]


# ── Esc 는 나중에 연 층부터 ──────────────────────────────────────────────────



def test_escape_goes_to_the_layer_opened_after_the_memo_box():
    got = _go(r"""
      async function walk(tag, first, inText, taken){
        var o = world(), w = boot2({world: o, kb0: true}), l = new El(tag), up = first, r = []; l.getClientRects = function(){ return [1]; }; l.setAttribute('open', ''); w.body.appendChild(l);
        w.doc.querySelectorAll = function(s){ return /rowmenu\[open\]/.test(s) && up && l.getAttribute('open') !== null ? [l] : []; };
        await w.cfg('off'); w.on(); w.click(); up = true;
        function esc(){
          var e = {key: 'Escape', defaultPrevented: false, stopped: false, preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){ this.stopped = true; }};
          if (inText) w.box().querySelector('.markmemo').listeners.keydown.forEach(function(f){ f(e); });
          if (!e.stopped) w.doc.listeners.keydown.forEach(function(f){ f(e); });
          var seen = w.open(); if (taken) { e.preventDefault(); l.removeAttribute('open'); }        // 그 층이 받아 닫는다
          if (!e.stopped) w.win.doc.fire('keydown', e); return [seen, w.open(), l.getAttribute('open') !== null];
        }
        return [esc(), esc()];
      }
      return {later: await walk('DETAILS', false, false, true), text: await walk('DETAILS', false, true, false), first: (await walk('DETAILS', true, false, false))[0],
              deaf: (await walk('DIV', false, false, false))[0]};
    """)
    # [층의 차례에 메모 칸이 열려 있나, 끝난 뒤 열려 있나, 그 층이 열려 있나]
    assert got["later"] == [[True, True, False], [False, False, False]]     # 메뉴가 먼저, 다음 Esc 가 칸
    assert got["text"] == [[True, True, False], [False, False, False]]      # 글 칸에서는 메뉴가 Esc 를 못 받아 여기서 접는다
    assert got["first"] == [False, False, True]                             # 칸보다 먼저 떠 있던 층은 나중이다
    assert got["deaf"] == [True, False, True]                               # 안 받는 층이면 창까지 올라온 것을 칸이 받는다


def test_a_modal_dialog_keeps_the_escape_the_browser_closes_it_with():
    """`showModal()` 창은 글쇠를 안 막고 브라우저가 닫는다 — 창까지 올라온 Esc 를 칸이 받으면 칸만 접히고 창이 남는다. 모달이 아닌 창은 아무도 안 닫으니 칸이 받는다."""
    got = _go(r"""
      async function walk(modal){
        var o = world(), w = boot2({world: o, kb0: true}), l = new El('DIALOG'), up = false; l.getClientRects = function(){ return [1]; }; l.matches = function(s){ return s === ':modal' && modal; }; w.body.appendChild(l);
        w.doc.querySelectorAll = function(s){ return /rowmenu\[open\]/.test(s) && up ? [l] : []; };
        await w.cfg('off'); w.on(); w.click(); up = true;
        var e = {key: 'Escape', defaultPrevented: false, preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){}};
        w.doc.listeners.keydown.forEach(function(f){ f(e); }); w.win.doc.fire('keydown', e); return [w.open(), e.defaultPrevented];
      }
      return [await walk(true), await walk(false)];
    """)
    assert got == [[True, False], [False, True]]


def test_a_layer_closed_and_opened_again_counts_as_later():
    """칸을 열 때 떠 있던 메뉴도 닫았다 다시 열면 나중에 연 층이다. 닫은 적이 없으면 그대로 먼저 연 층이다."""
    got = _go(r"""
      async function walk(how){
        var o = world(), w = boot2({world: o, kb0: true}), l = new El('DETAILS'), up = true; l.getClientRects = function(){ return [1]; }; w.body.appendChild(l);
        w.doc.querySelectorAll = function(s){ return /rowmenu\[open\]/.test(s) && up ? [l] : []; };
        await w.cfg('off'); w.on(); w.click();
        if (how) { up = false; if (how === 'key') w.win.doc.fire('keydown', {key: 'Enter'}); else w.win.doc.fire('pointerdown', {}); up = true; }
        var e = {key: 'Escape', defaultPrevented: false, preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){}};
        w.win.doc.fire('pointerdown', {}); w.doc.listeners.keydown.forEach(function(f){ f(e); }); return w.open();
      }
      return [await walk('key'), await walk('pointer'), await walk('')];
    """)
    assert got == [True, True, False]


# ── 틀 밑의 입력칸 ───────────────────────────────────────────────────────────

def test_a_press_through_the_frame_focuses_the_field_under_it():
    got = _go(r"""
      var w = boot2({world: world()}), r = [], hits = 0; await w.cfg('off'); w.on(); w.click();
      var fr = w.body.children.filter(function(c){ return /mklayer/.test(c.className); })[0].children[0]; fr.className = 'mkfr cur';
      fr.closest = function(s){ return s === '.mkfr.cur' ? fr : null; };
      var inp = new El('INPUT'); inp.closest = function(s){ return /^input,/.test(s) ? inp : null; }; inp.addEventListener('click', function(){ hits++; });
      var lab = new El('LABEL'); lab.control = inp; lab.closest = function(s){ return s === 'label' ? lab : null; };
      function press(el){ FOCUS = null; w.doc.elementFromPoint = function(){ return el; }; w.fire('pointerdown', {target: fr, button: 0}); w.fire('pointerup', {target: fr, button: 0}); return FOCUS === inp; }
      r.push(press(inp), hits, press(lab)); inp.disabled = true; r.push(press(inp)); return r;
    """)
    assert got == [True, 1, True, False]


# ── 셸의 메뉴를 두 번 눌러도 메뉴로 안 간다 ──────────────────────────────────

def test_a_double_press_on_the_shell_does_not_open_the_menu():
    got = _go(r"""
      var o = world(), lis = [], z = new El('A'), aside = new El('ASIDE');
      function add(t, f){ lis.push([t, f]); } function del(t, f){ lis = lis.filter(function(x){ return x[0] !== t || x[1] !== f; }); }
      var P = {document: {documentElement: new El('HTML'), body: new El('BODY'), createElement: function(){ return new El('DIV'); }, getElementById: function(){ return null; }, addEventListener: function(){}, removeEventListener: function(){}, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }},
        wdDesk: {front: function(){ return '1'; }}, addEventListener: add, removeEventListener: del, innerWidth: 1600, innerHeight: 900, getComputedStyle: function(){ return {visibility: 'hidden'}; }};
      z.ownerDocument = P.document; z.closest = function(s){ return s === 'aside.drawer' ? aside : null; }; z.cloneNode = function(){ return {querySelectorAll: function(){ return []; }, textContent: '메뉴'}; };
      var frame = {isConnected: true, getAttribute: function(){ return '1'; }, closest: function(){ return {}; }, getBoundingClientRect: El.prototype.getBoundingClientRect};
      var w = boot2({world: o, win: {parent: P, frameElement: frame}}); w.doc.querySelectorAll = function(){ return []; }; await w.cfg('off'); w.on();
      function press(t, x){ var e = {type: t, target: z, clientX: x, clientY: 5, held: false, preventDefault: function(){ this.held = true; }, stopImmediatePropagation: function(){}}; lis.slice().forEach(function(l){ if (l[0] === t) l[1](e); }); return e.held; }
      var r = [press('click', 5), o.mark().places.length, w.win.wdMark.on(), press('mousedown', 6), press('click', 6), press('dblclick', 6), press('click', 60), o.mark().places.length];
      w.timers.filter(function(t){ return t.ms === 500; }).forEach(function(t){ t.f(); }); r.push(press('click', 6)); return r;
    """)
    assert got == [True, 1, False, True, True, True, False, 1, False]
