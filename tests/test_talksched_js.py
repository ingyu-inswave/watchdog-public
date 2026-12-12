"""web/talksched.js 의 순수 판단(`window.WDTalkSched`) — 예약 프리셋 시각(서버 `chatsched_view.presets` 와 같은 셈), 시각 고르개 범위,
`data-in` 줄 가르기, 메뉴 맞추기(`prep`, 작은 대역 DOM), ↑↓ 걸음, 알림 글 — 와 web/sessionchat.js 의 쓰던 글 꼴(고치기 첨부 `f`)·글 칸 안내
고르기(`scSec.ph`). node 가 없으면 건너뛴다(이슈 #20289 판 2)."""
import datetime as dt
import json

import chatsched_view as cv
import ui
from test_sessionchat_js import _node

_HEAD = ("var window = {}; var document = {};\n" + ui.TALKSCHED_JS + "\nvar S = window.WDTalkSched;\n")


def _js(expr, head=_HEAD):
    return _node(head + f"console.log(JSON.stringify({expr}));")


def _ms(d):
    return f"new Date({d.year}, {d.month - 1}, {d.day}, {d.hour}, {d.minute}, {d.second}).getTime()"


def test_presets_match_the_server_clock():
    for at in (dt.datetime(2026, 12, 11, 8, 20, 30), dt.datetime(2026, 12, 11, 16, 59), dt.datetime(2026, 12, 11, 17, 0),
               dt.datetime(2026, 12, 31, 23, 30)):
        got = _js(f"S.presets({_ms(at)})")
        want = [{"k": k, "name": n, "due": d, "right": r, "on": on} for k, n, d, r, on in cv.presets(at)]
        assert got == want, at


def test_range_rounds_the_low_end_up_and_checks_values():
    r = _js(f"(function(){{ var r = S.range({_ms(dt.datetime(2026, 12, 11, 8, 20, 30))}, 300, 604800);"
            " return [r, S.inRange('2026-12-11T08:26', r), S.inRange('2026-12-11T08:25', r), S.inRange('2026-12-18T08:20', r),"
            " S.inRange('2026-12-18T08:21', r), S.inRange('', r)]; })()")
    assert r[0] == {"min": "2026-12-11T08:26", "max": "2026-12-18T08:20", "def": "2026-12-11T09:20"}
    assert r[1:] == [True, False, True, False, False]


def test_shows_splits_rows_by_mode_and_limit():
    r = _js("[S.shows('', 'idle', false), S.shows('busy', 'idle', false), S.shows('busy', 'busy', false), S.shows('idle', 'idle'),"
            " S.shows('lim', 'idle', false), S.shows('lim', 'busy', true)]")
    assert r == [True, False, True, True, False, True]


_DOM = r"""
function El(attrs, kids){ this.a = attrs || {}; this.kids = kids || []; this.hidden = !!this.a.hidden; this.textContent = this.a.text || ''; this.parentNode = null;
  var me = this; this.kids.forEach(function(k){ k.parentNode = me; }); }
El.prototype.getAttribute = function(k){ return k in this.a ? this.a[k] : null; };
El.prototype.setAttribute = function(k, v){ this.a[k] = String(v); };
El.prototype.all = function(){ var out = []; this.kids.forEach(function(k){ out.push(k); out = out.concat(k.all()); }); return out; };
El.prototype.match = function(s){
  var m = /^\[([\w-]+)(?:=([\w-]+))?\]$/.exec(s); if (m) return m[1] in this.a && (m[2] === undefined || this.a[m[1]] === m[2]);
  if (s.charAt(0) === '.') return (' ' + (this.a['class'] || '') + ' ').indexOf(' ' + s.slice(1) + ' ') >= 0;
  return (this.a.tag || '') === s; };
El.prototype.querySelectorAll = function(s){ return this.all().filter(function(e){ return e.match(s); }); };
El.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
"""


def test_prep_hides_rows_updates_presets_and_resets_the_picker():
    r = _js("""(function(){
      var r9 = new El({'data-pk': 'tom9', 'data-due': 'x'}, [new El({'class': 'r', text: 'old'})]);
      var r18 = new El({'data-pk': 'today18'}, [new El({'class': 'r'})]);
      var stop = new El({'data-in': 'busy', role: 'menuitem'}), now = new El({'data-in': 'idle', role: 'menuitem', hidden: true});
      var room = new El({'data-in': 'lim', role: 'menuitem'}), band = new El({'data-in': 'lim'});
      var inp = new El({tag: 'input', 'data-min': '300', 'data-max': '604800'}); inp.value = '';
      var dt = new El({'class': 'tk-lpdt'}, [inp]); dt.hidden = false;
      var pick = new El({'data-when': 'pick', role: 'menuitem', 'aria-expanded': 'true'});
      var m = new El({}, [band, stop, now, pick, dt, r9, r18, room]);
      S.prep(m, {mode: 'idle', lim: false, now: """ + _ms(dt.datetime(2026, 12, 11, 17, 5)) + """});
      var a = [m.getAttribute('data-mode'), stop.hidden, now.hidden, room.hidden, band.hidden, r9.getAttribute('data-due'),
               r9.kids[0].textContent, r18.hidden, dt.hidden, pick.getAttribute('aria-expanded'), inp.min, inp.value,
               S.rows(m).length];
      S.prep(m, {mode: 'busy', lim: true, now: """ + _ms(dt.datetime(2026, 12, 11, 9, 0)) + """});
      return a.concat([stop.hidden, now.hidden, room.hidden, r18.hidden]);
    })()""", head=_HEAD + _DOM)
    assert r == ["idle", True, False, True, True, "2026-12-12T09:00", "12-12 09:00", True, True, "false", "2026-12-11T17:10",
                 "2026-12-11T18:05", 2, False, True, False, False]


def test_step_walks_and_stops_at_the_ends():
    r = _js("(function(){ var L = ['a', 'b', 'c']; return [S.step(L, null, 'ArrowUp'), S.step(L, null, 'ArrowDown'),"
            " S.step(L, 'a', 'ArrowUp'), S.step(L, 'b', 'ArrowDown'), S.step(L, 'c', 'ArrowDown'), S.step([], 'a', 'ArrowUp')]; })()")
    assert r == ["c", "a", "a", "c", "c", None]


def test_ok_text_tells_limit_hold_apart():
    r = _js("[S.okText('send', {state: 'sent'}), S.okText('send', {state: 'sched', reason: 'limit'}),"
            " S.okText('when', {state: 'kept'}), S.okText('when', {state: 'sched'}), S.okText('send', {state: 'waking'})]")
    assert r == ["보냈다", "계정 한도로 미뤘다 — 계정 여유가 생기면 보낸다", "임시저장했다", "예약을 걸었다",
                 "세션을 깨우는 중이다 — 깨면 이 글을 읽는다"]          # 깨우는 중은 「보냈다」가 아니다(리뷰 9)


_SC = "var window = {}; var document = {getElementById: function(){ return null; }};\n" + ui.SESSIONCHAT_JS + "\nvar C = window.scSec;\n"


def test_draft_keeps_returned_attachments_with_the_text():
    """판 1 갈림길 8 — 고치기로 돌아온 첨부 번호는 쓰던 글과 함께 저장소에 두고, 글이 비어도 첨부가 있으면 버리지 않는다."""
    r = _node(_SC + """console.log(JSON.stringify([
      JSON.parse(C.pack('글', 5, [{id: 12, name: 'a.png', img: 1}])), JSON.parse(C.pack('글', 5, [])),
      C.unpack(C.pack('', 7, [{id: 3, name: 'b.log', img: false}]), 0),
      C.prune([['talk:draft:1', C.pack('', 100, [{id: 3, name: 'b', img: false}])], ['talk:draft:2', C.pack('', 100)]], 100)]));""")
    assert r[0] == {"t": "글", "at": 5, "f": [{"id": 12, "name": "a.png", "img": True}]}
    assert r[1] == {"t": "글", "at": 5}
    assert r[2] == {"t": "", "at": 7, "f": [{"id": 3, "name": "b.log", "img": False}]}
    assert r[3] == ["talk:draft:2"]


def test_placeholder_order_limit_then_verdict_then_phone_hold():
    """판단 5·27 — 계정 한도 안내가 판정 안내를 이기고, 폰 빈 칸 「보낼 글 · 길게 눌러 예약」은 다른 안내가 없을 때만. 잠긴 칸은 둘 다 아니다."""
    r = _node(_SC + """console.log(JSON.stringify([
      C.ph({lim: '계정 여유가 생기면 보낸다', verdict: '보내면 바로 읽는다', hold: 'H', base: 'B'}),
      C.ph({verdict: '보내면 바로 읽는다', hold: 'H', base: 'B'}),
      C.ph({kind: '도구 뒤에 끼어 읽힌다', hold: 'H', base: 'B'}),
      C.ph({hold: '보낼 글 · 길게 눌러 예약', base: '세션에 보낼 글'}),
      C.ph({base: '세션에 보낼 글'}),
      C.ph({locked: true, lim: 'L', hold: 'H', frag: '보관 기간이 지났다', base: 'B'}),
      C.ph({sec: '부탁을 쓴다', lim: 'L'})]));""")
    assert r == ["계정 여유가 생기면 보낸다", "보내면 바로 읽는다", "도구 뒤에 끼어 읽힌다", "보낼 글 · 길게 눌러 예약", "세션에 보낼 글",
                 "보관 기간이 지났다", "부탁을 쓴다"]
    assert json.dumps(cv.PH_HOLD, ensure_ascii=False) and cv.PH_LIMIT == "계정 여유가 생기면 보낸다"


def test_placeholder_relay_beats_everything():
    """새 세션으로 넘어가기(이슈 #20300 판단 7) — 확인 칸·넘기는 단계의 안내가 조수·한도·판정 안내를 이긴다."""
    r = _node(_SC + """console.log(JSON.stringify([C.ph({relay: '7회차의 첫 글 — 안 써도 된다', sec: 'S', lim: 'L', verdict: 'V', base: 'B'}),
      C.ph({relay: '', verdict: 'V', base: 'B'})]));""")
    assert r == ["7회차의 첫 글 — 안 써도 된다", "V"]


def test_relay_now_send_refusal_stays_as_a_red_note():
    """넘기는 중에 보내기 전 말풍선 「지금 보내기」(이슈 #20300) — 서버 409 `code: relay`(`forcerelay.MARK_RETRY`)는 붉은 알림 줄로 남는다
    (다른 409 처럼 저절로 걷히면 다시 누를 때를 놓친다). 다른 409 갈래보다 먼저 가른다."""
    js = ui.TALKSCHED_JS
    i = js.index("j.code === 'relay'")
    assert "note(j.error, {bad: true})" in js[i:i + 80] and i < js.index("note(j.error || T.late)")


def test_screen_send_does_not_say_sent_when_held_on_limit():
    """리뷰 4 — 화면 보내기도 같은 보내기 라우트라 한도면 `{state: "sched", reason: "limit"}` 가 온다. 「세션에 보냈다」가 아니다."""
    js = ui.SCREENSEND_JS if hasattr(ui, "SCREENSEND_JS") else open("web/screensend.js", encoding="utf-8").read()
    i = js.index("b.state === 'sched' && b.reason === 'limit'")
    assert "계정 한도로 미뤘다" in js[i:i + 200] and i < js.index("' 세션에 보냈다'")


def test_flow_stamp_moves_when_the_limit_lifts(monkeypatch):
    """리뷰 6 — 한도 판정이 도장에 섞여, 사용량이 돌아오면 기다리는 조각이 다시 그려진다(`data-lim`)."""
    import talkview
    import tracker
    conn = tracker.connect()
    iid = tracker.create(conn, "도장", size="S")
    kw = dict(sid="", frm="", before="", session="", registry=[], agents={}, now=1000.0)
    monkeypatch.setattr(talkview, "_limit_held", lambda conn, recv, now, memo: True)
    a = talkview.flow_stamp(conn, iid, memo={}, **kw)
    monkeypatch.setattr(talkview, "_limit_held", lambda conn, recv, now, memo: False)
    b = talkview.flow_stamp(conn, iid, memo={}, **kw)
    assert a != b
