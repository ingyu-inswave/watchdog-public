"""결정 답 유예 중 한 번 더 누르면 바로 보낸다(이슈 #20024) — 네 자리(결정 판 엔진 `web/swipe.js`, 이슈 상세 일괄 `web/decide.js`, 대화 카드
낱장과 「제안대로 n건」 `web/deccard.js`). 첫 누름 직후 0.6초의 둘째 누름은 치지 않고, 바로 보내기·시간 만료·떠날 때 beacon 이 겹쳐도
답은 한 번만 나간다. 결정 판의 같은 자리 단추는 tests/test_decpanel_js.py,
대화 카드는 tests/test_deccard_close_20050.py 의 브라우저 시험이 잰다."""
import re

import ui
from test_decide_js import _run as _decide
from test_swipe_defer_js import _POSTS
from test_swipe_defer_js import _run as _swipe

_LEAVE = "W.doc.visibilityState='hidden'; (W.doc.listeners.visibilitychange||[]).forEach(function(f){ f({}); });"
_PRESS = "t.children[t.children.length-1].listeners.click[0]();"


def test_guard_is_the_same_everywhere():
    """둘째 누름 막이 600ms 는 공용 손맛 모듈 `esqFeel.K.again` 한 곳이다(이슈 #20186). 결정 쪽 셋은 `feel.js` 없는 대역(node 시험·
    손으로 지은 시험 쪽)에서도 돌아 모듈이 없을 때만 같은 값으로 물러선다 — 그 값이 `K.again` 과 같아야 한다."""
    k = re.search(r"again:(\d+)", ui.FEEL_JS).group(1)
    assert k == "600"
    m = re.search(r"again:(\d+)", ui.SWIPE_JS)                  # 행 밀기 엔진은 Task 8 이 `esqFeel.K` 별칭으로 옮긴다
    assert m is None or m.group(1) == k
    for js in (ui.DECIDE_JS, ui.DECPANEL_JS, ui.DECCARD_JS):
        assert "AGAIN" not in js
        assert re.findall(r"function againMs\(\)\{ var f = window\.esqFeel; return f \? f\.K\.again : (\d+); \}", js) == [k]


def test_engine_now_ignores_a_fast_double_press_then_sends_once():
    r = _swipe(f"""
      var S = boot(SRC);
      S.defer(form('/f','z=0'), {{posts:[{{action:'/a',data:'x=1'}}], text:'{{s}}초 뒤 보냄', now:true, onGo:function(){{ W.go=(W.go||0)+1; }},
                                  onSent:function(h){{ W.sent.push(h); }}}});
      var t = W.body.children[0], labels = t.children.slice(1).map(function(b){{ return b.textContent; }});
      W.advance(599); {_PRESS} var fast = W.calls.length;
      W.advance(1); {_PRESS} {_PRESS} var first = W.calls.length;
      var toast = W.body.children.length;
      W.advance(20000); {_LEAVE}
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      return {{labels:labels, fast:fast, first:first, toast:toast, all:W.calls.length, beacons:W.beacons, sent:W.sent, go:W.go}};""")
    assert r == {"labels": ["되돌리기", "지금 보내기"], "fast": 0, "first": 1, "toast": 0, "all": 1, "beacons": [], "sent": ["now"], "go": 1}


def test_engine_now_does_nothing_after_timer_undo_or_leave():
    r = _swipe(f"""
      var S = boot(SRC), o = function(){{ return {{posts:[{{action:'/a',data:'x=1'}}], text:'t', now:true}}; }};
      var p = S.defer(form('/f',''), o()); W.advance(10000); var a = [S.now(p), W.calls.length];
      p = S.defer(form('/f',''), o()); var t = W.body.children[0]; t.children[1].listeners.click[0](); W.advance(1000);
      var b = [S.now(p), W.calls.length];
      p = S.defer(form('/f',''), o()); W.advance(1000); {_LEAVE} var c = [S.now(p), W.calls.length, W.beacons.length];
      return [a, b, c];""")
    assert r == [[False, 1], [False, 1], [False, 1, 1]]


def test_engine_leave_after_now_beacons_only_what_has_not_gone():
    """여러 POST 를 차례로 보내는 중에 떠나면 남은 것만 beacon 으로 — 잃지도 두 번 보내지도 않는다."""
    r = _swipe(f"""
      var S = boot(SRC), p = S.defer(form('/f',''), {{posts:{_POSTS}, text:'t', now:true}});
      W.advance(700); S.now(p); {_LEAVE} {_LEAVE}
      W.calls[0].res({{redirected:true, url:'https://h/'}}); await flush();
      return {{calls: W.calls.map(function(c){{ return c.url; }}), beacons: W.beacons}};""")
    assert r == {"calls": ["/a"], "beacons": [["/b", "y=2"]]}


def test_engine_beaconed_posts_count_as_sent_when_the_first_fails():
    """리뷰 지적 — 떠날 때 beacon 으로 낸 답을 「남은 답」으로 돌려주면 다시 눌러 두 번 간다."""
    r = _swipe(f"""
      var S = boot(SRC), got, p = S.defer(form('/f',''), {{posts:{_POSTS}, text:'t', now:true, onFail:function(x){{ got = x; }}}});
      W.advance(700); S.now(p); {_LEAVE}
      W.calls[0].rej(new Error('cut')); await flush();
      var u = function(q){{ return q.action; }};
      return {{sent: got.sent.map(u), left: got.left.map(u), toast: W.toastText()}};""")
    assert r == {"sent": ["/b"], "left": ["/a"], "toast": "일부만 보냈다 — 남은 답을 다시 보내라"}


def test_sends_survive_leaving_right_after_the_press():
    """보내는 fetch 는 모두 keepalive 다 — 없으면 연결을 맺는 중에 떠난 답을 브라우저가 거둔다(리뷰 실측 0/4). 64KB 를 넘는 글만 뺀다."""
    r = _swipe("""var S = boot(SRC), big = new Array(60001).join('x');
      [['/a','x=1'],['/b',big]].forEach(function(q){ S.defer(form('/f',''), {posts:[{action:q[0],data:q[1]}], text:'t'}); W.advance(10000); });
      return W.calls.map(function(c){ return c.o.keepalive; });""")
    assert r == [True, False]
    assert "keepalive: small(body)" in ui.DECCARD_JS and "keepalive: !plain && small(body)" in ui.DECCARD_JS and "credentials:'same-origin',keepalive:true," in ui.DECIDE_JS


def test_other_deferred_actions_have_no_send_now():
    """밀기 동작(다시 띄우기·보관·할 일)은 합격선 밖이다 — `now` 를 안 주면 단추도 없다."""
    r = _swipe("""var S = boot(SRC); S.defer(form('/f',''), {text:'t'});
      return W.body.children[0].children.map(function(x){ return x.textContent; });""")
    assert r == ["t", "되돌리기"]


def test_detail_bulk_second_press_sends_once():
    r = _decide("""
      var w = boot(SRC), real = Date.now, clock = 5000; Date.now = function(){ return clock; };
      w.submit(w.form);
      var line = w.bulk.children.filter(function(c){ return c.className === 'pendbar'; })[0], html = line.innerHTML;
      line.sel['.meta'] = new El('SPAN');
      var b = new El('BUTTON'); b.up['.pendbar [data-now]'] = b;
      clock += 599; w.emit(w.doc, 'click', {target: b}); var fast = w.posts().length;
      clock += 1; w.emit(w.doc, 'click', {target: b}); w.emit(w.doc, 'click', {target: b});
      w.fire(); w.doc.hidden = true; w.emit(w.doc, 'visibilitychange');
      Date.now = real;
      return {html: html, fast: fast, posts: w.posts().length, beacons: w.beacons.length};""")
    assert r["fast"] == 0 and r["posts"] == 1 and r["beacons"] == 0
    assert r["html"].index("data-now") < r["html"].index("data-undo")          # 처음 누른 자리가 줄 맨 앞이다
    assert "초 뒤 보낸다 · 한 번 더 누르면 바로" in r["html"]
