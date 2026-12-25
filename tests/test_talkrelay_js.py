"""web/talkrelay.js 의 순수 판단(이슈 #20300) — 새 세션으로 넘어가기 확인 칸(판단 5·6·7·9·12·35), 그새 바뀜 줄, 응답 갈래, 메뉴·보내는
때 줄 덧글과 글 칸 안내. 글자는 공통 표(`.superpowers/sdd/2026-12-11-relay-now-20300/common-context.md`)와 시안
`specs/2026-12-11-20253-pan3-mockups/proto.html` 의 `confirmHtml` 과 같다. node 가 없으면 건너뛴다."""
import json
import re

import ui
from test_sessionchat_js import _node

_HEAD = ("var window = {};\n" + ui.FEEL_JS + "\n" + ui.TALKMENU_JS + "\n" + ui.TALKRELAY_JS
         + "\nvar R = window.WDTalkRelay;\n")

PARTS = [["이번 회차 지시", "이슈 기록 [잔여 본문] 11:02", 812], ["HANDOFF.md", "없음", 0],
         ["작업 폴더", "/w/i1 · 커밋 안 한 파일 3개", 120], ["열린 결정", "없음", 0], ["이슈 기록", "마지막 10줄", 900],
         ["6회차 마지막 글", "나·세션 12개 원문", 2400], ["옛 대화 기록", "경로와 더 읽는 명령", 89],
         ["새 세션에 줄 말", "없음", None]]
PV = {"ok": 1, "n_old": 6, "n_new": 7, "busy": True, "state": "busy", "sec": False, "cwd": "/w/i1", "dirty": 3,
      "model": "Opus high", "parts": PARTS, "len": 4321, "text": "# 인계문\n본문"}


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


def _cf(**st):
    base = {"n": 6, "busy": False, "tool": "", "since": "", "sec": False, "dirty": 3, "cwd": "/w/i1", "model": "Opus high",
            "textLen": 0, "pv": None, "detOpen": False, "fullOpen": False, "moved": ""}
    return _js("R.confirmHtml(" + json.dumps({**base, **st}, ensure_ascii=False) + ")")


def _text(h):
    return re.sub(r"<[^>]+>", "", h)


def test_confirm_busy():
    h = _cf(busy=True, tool="Agent", since="11:25")
    t = _text(h)
    assert "하던 일이 결과 없이 끊긴다 — Agent" in t
    assert "6회차는 11:25부터 일하는 중" in t
    assert 'class="loss"' in h and ">warning<" in h
    assert 'class="btn risk" data-rl="go"' in h
    assert "6회차를 끄고 7회차를 새로 띄운다" in t
    assert 'role="alertdialog"' in h and 'aria-labelledby="rl-cf-t"' in h and 'aria-describedby="rl-cf-d"' in h
    assert 'class="confirm rl-cf"' in h
    assert ">forward<" in h and "새 세션으로 넘어가기" in t
    # 첫 초점이 될 [취소]가 확인 단추보다 앞이다(판단 5)
    assert h.index('data-rl="cancel"') < h.index('data-rl="go"')


def test_confirm_busy_without_tool_or_since():
    t = _text(_cf(busy=True))
    assert "하던 일이 결과 없이 끊긴다" in t and "끊긴다 —" not in t and "부터 일하는 중" not in t


def test_confirm_idle_has_no_cut_line():
    h = _cf()
    assert "끊긴다" not in _text(h)
    assert 'class="btn" data-rl="go"' in h and "risk" not in h
    t = _text(h)
    assert "인계문은 관제소가 기록으로 짓는다. 6회차에게 묻지 않는다." in t
    assert "커밋 안 한 파일 3개는 작업 폴더에 그대로 남아 7회차가 잇는다" in t and "/w/i1" in t
    assert "7회차는 Opus high 로 뜬다" in t and "— 이 이슈의 발사 옵션" in t


def test_confirm_text_line():
    assert "쓴 글 36자는 7회차의 첫 글로 간다." in _text(_cf(textLen=36))
    assert "쓴 글 1,234자는 7회차의 첫 글로 간다." in _text(_cf(textLen=1234))
    assert "글 칸에 쓰면 7회차의 첫 글로 간다. 비워 두면 인계문만." in _text(_cf(textLen=0))


def test_confirm_secretary():
    h = _cf(sec=True, pv=dict(PV, sec=True))
    t = _text(h)
    assert "원장(조수 이슈 본문 표)은 관제소가 접어 7회차 발사문에 싣는다. 조수에게 묻지 않는다." in t
    assert "인계문은 관제소가" not in t
    assert "커밋 안 한 파일" not in t and "/w/i1" not in t
    assert "<details" not in h


def test_confirm_table_from_preview():
    h = _cf(pv=PV)
    t = _text(h)
    assert "인계문에 드는 것 · 약 4,321자" in t
    assert '<details data-rl="det"' in h
    body = h[h.index("<tbody>"):h.index("</tbody>")]
    assert body.count("<tr>") == 8
    assert "2,400" in body and "이번 회차 지시" in body
    assert 'data-rl="full"' in h and "전문 보기" in t and "<pre" not in h
    # 펴 두었고 전문도 펴면 `pv.text` 가 `<pre>` 에 선다
    h2 = _cf(pv=PV, detOpen=True, fullOpen=True)
    assert "<details open" in h2 and '<pre class="hand">' in h2 and "# 인계문\n본문" in h2


def test_confirm_for_an_api_session_does_not_promise_the_uncommitted_files():
    """상자 안의 클론에서 일한 세션이다(이슈 #20643). 원래 저장소의 고친 파일은 이 세션의 것이 아니다."""
    t = _text(_cf(box="api/0a1b2c3d/", dirty=0))
    assert "커밋한 것은 원래 저장소의 api/0a1b2c3d/… 브랜치에 있다" in t and "7회차가 잇지 못한다" in t
    assert "작업 폴더에 그대로 남아" not in t and "/w/i1" not in t


def test_confirm_table_before_preview_and_on_failure():
    t = _text(_cf(pv=None))
    assert "인계문에 드는 것 · 약 …자" in t
    h = _cf(pv=False)
    assert "인계문 미리 보기를 못 받았다" in _text(h)
    assert 'data-rl="go"' in h            # 넘어가기는 된다
    # 못 받았으면 「…」 자리표시가 남지 않는다 — 수를 뺀 꼴, 모델 줄은 없다(리뷰 1회차 Minor 2)
    t = _text(_cf(pv=False, dirty=None, model=""))
    assert "…" not in t
    assert "커밋 안 한 파일은 작업 폴더에 그대로 남아 7회차가 잇는다" in t
    assert "로 뜬다" not in t


def test_confirm_first_words_row_follows_the_composer():
    """「새 세션에 줄 말」 행은 보이기만 한다(설계서 3.3 — 글자 수 합에 세지 않는다)."""
    h = _cf(pv=PV, textLen=36)
    assert "인계문에 드는 것 · 약 4,321자" in _text(h)
    row = re.search(r"<tr><td>새 세션에 줄 말</td><td>([^<]*)</td>", h)
    assert row and row.group(1) == "글 칸의 글"
    row0 = re.search(r"<tr><td>새 세션에 줄 말</td><td>([^<]*)</td>", _cf(pv=PV))
    assert row0 and row0.group(1) == "없음"


def test_confirm_moved_line():
    h = _cf(moved="그새 세션이 일을 시작했다 — 끊기는 일 줄을 더했다")
    i_head, i_mv, i_ul = h.index('id="rl-cf-t"'), h.index('role="alert"'), h.index('<ul id="rl-cf-d"')
    assert i_head < i_mv < i_ul
    assert ">priority_high<" in h and "그새 세션이 일을 시작했다 — 끊기는 일 줄을 더했다" in _text(h)
    assert 'role="alert"' not in _cf()


def test_confirm_error_line_is_red():
    h = _cf(err="관제소에 닿지 않았다")
    assert 'class="cfmv bad" role="alert"' in h and "관제소에 닿지 않았다" in _text(h)


def test_moved_note():
    r = _js("[R.movedNote('idle','busy'), R.movedNote('busy','idle'), R.movedNote('wait','idle'), R.movedNote('busy','wait'),"
            " R.movedNote('busy','busy')]")
    assert r == ["그새 세션이 일을 시작했다 — 끊기는 일 줄을 더했다", "그새 세션이 쉬기 시작했다 — 끊기는 일 줄을 걷었다", "",
                 "그새 세션이 쉬기 시작했다 — 끊기는 일 줄을 걷었다", ""]


def test_state_of():
    assert _js("['busy','idle','wait','off','rest',''].map(R.stateOf)") == ["busy", "idle", "wait", None, None, None]


def test_answer_mapping():
    r = _js("""[R.answer(202, {ok: 1, id: 3}), R.answer(409, {code: 'moved', state: 'busy', error: 'x'}),
               R.answer(409, {code: 'busy_relay', error: '이미 넘기는 중'}), R.answer(500, {error: '터졌다'}),
               R.answer(0, {}), R.answer(409, {code: 'human', error: '사람이 띄운 세션은 끄지 않는다'})]""")
    assert r[0] == {"act": "stage"}
    assert r[1] == {"act": "moved", "state": "busy"}
    assert r[2] == {"act": "already", "t": "이미 넘기는 중이다"}
    assert r[3] == {"act": "error", "t": "터졌다"}
    assert r[4] == {"act": "error", "t": "관제소에 닿지 않았다"}
    assert r[5] == {"act": "error", "t": "사람이 띄운 세션은 끄지 않는다"}


def test_dims_and_ph():
    assert _js("[R.menuDim(6), R.sendDim(6), R.ph('confirm', 6), R.ph('stage', 6)]") == [
        "6회차를 끄고 7회차로", "쓴 글은 7회차 첫 글로", "7회차의 첫 글 — 안 써도 된다", "다음 회차에 보낼 글"]


def test_can_relay_follows_the_menu_rule():
    """보내는 때 메뉴의 넘어가기 줄(판단 2·13) — 산 세션이 있고 넘기는 중이 아니며 조정 이슈가 아닐 때만. 사람 터미널에
    켜져 있는 세션(`term`, 이슈 #20544)도 관제소가 못 꺼 줄이 안 선다."""
    r = _js("""[R.can({c: 'busy'}), R.can({c: 'idle'}), R.can({c: 'wait'}), R.can({c: 'off'}), R.can({c: 'rest'}),
               R.can({c: 'idle', fr: true}), R.can({c: 'idle', coord: true}),
               R.can({c: 'idle', term: true}), R.can({c: 'busy', term: true})]""")
    assert r == [True, True, True, False, False, False, False, False, False]


def test_keep_once_per_relay_id():
    """끄기 실패의 쓴 글 돌려놓기(판단 6) — 그 relay id 마다 한 번. 글 칸이 비지 않았으면 돌려놓지 않는다."""
    r = _js("""(function(){ var seen = {};
      var a = R.keepPlan({st: 'failed', fail: 'stop', id: 4, keep: {text: '안녕', files: []}}, '', seen);
      seen[4] = 1;
      var b = R.keepPlan({st: 'failed', fail: 'stop', id: 4, keep: {text: '안녕', files: []}}, '', seen);
      var c = R.keepPlan({st: 'failed', fail: 'stop', id: 5, keep: {text: '안녕', files: []}}, '쓰던 글', seen);
      var d = R.keepPlan({st: 'failed', fail: 'launch', id: 6, keep: {text: '안녕', files: []}}, '', seen);
      var e = R.keepPlan({st: 'failed', fail: 'begin', id: 7, keep: {text: '', files: [{id: 9, name: 'a.png', img: true}]}}, '', seen);
      var f = R.keepPlan({st: 'stopping', id: 8}, '', seen);
      return [a, b, c, d, e, f]; })()""")
    assert r[0] == "fill" and r[1] == "" and r[2] == "busy" and r[3] == "" and r[4] == "fill" and r[5] == ""


def test_keep_plan_same_text_still_in_the_box_is_nothing():
    """끄기 전 실패(`begin`)는 202 가 아니라 글 칸이 그대로다 — 같은 글이 들어 있고 더 돌려놓을 파일이 없으면 할 일이 없다(「돌려놓지
    못했다」 알림을 띄우지 않는다, 최종 리뷰 Minor B). 글이 다르거나 돌려놓을 파일이 더 있으면 지금처럼 알림 줄이다."""
    r = _js("""(function(){ var seen = {};
      var fr = function(id, keep){ return {st: 'failed', fail: 'begin', id: id, keep: keep}; };
      return [R.keepPlan(fr(1, {text: '다음 일', files: []}), '다음 일', seen),
              R.keepPlan(fr(2, {text: '다음 일', files: []}), '  다음 일 ', seen),
              R.keepPlan(fr(3, {text: '다음 일', files: [{id: 9, name: 'a.txt'}]}), '다음 일', seen, 1),
              R.keepPlan(fr(4, {text: '다음 일', files: [{id: 9, name: 'a.txt'}]}), '다음 일', seen, 0),
              R.keepPlan(fr(5, {text: '다음 일', files: []}), '다른 글', seen),
              R.keepPlan(fr(6, {text: '', files: [{id: 9, name: 'a.txt'}]}), '', seen, 1),
              R.keepPlan(fr(7, {text: '', files: [{id: 9, name: 'a.txt'}]}), '', seen, 0),
              R.keepPlan(fr(8, {text: '안녕', files: []}), '', seen, 2)]; })()""")
    assert r == ["", "", "", "busy", "busy", "", "fill", "busy"]


# ── 화면에 붙이기(`bind`) — 가짜 뿌리·확인 칸 자리·글 칸·fetch 로 돌린다 ────────────────────────────────────────────

_BIND = r"""
globalThis.document = {activeElement: null};
var calls = [], answers = [];
globalThis.fetch = function(u, o){ return new Promise(function(res, rej){ calls.push({u: u, o: o || {}, res: res, rej: rej}); }); };
function reply(c, status, j){ c.res({status: status, text: function(){ return Promise.resolve(JSON.stringify(j)); }}); }
function flush(){ return new Promise(function(r){ setTimeout(r, 0); }); }
function el(tag, at){
  var e = {tagName: tag, ls: {}, at: at || {}, dataset: {}, value: '', open: false,
    addEventListener: function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); },
    getAttribute: function(k){ return k in this.at ? this.at[k] : null; },
    focus: function(){ document.activeElement = this; }};
  return e;
}
function emit(e, type, ev){
  ev = ev || {}; ev.defaultPrevented = false; ev.type = type;
  ev.preventDefault = function(){ ev.defaultPrevented = true; }; ev.stopPropagation = function(){};
  (e.ls[type] || []).forEach(function(f){ f(ev); });
  return ev;
}
/* 확인 칸 자리 — `innerHTML` 을 글로 쥐고 `data-rl` 단추를 그때그때 만든다(다시 그리면 새 단추) */
function slotEl(){
  var s = el('DIV'), h = '', made = {};
  Object.defineProperty(s, 'innerHTML', {get: function(){ return h; }, set: function(v){ h = String(v); made = {}; }});
  Object.defineProperty(s, 'textContent', {get: function(){ return h.replace(/<[^>]+>/g, ''); }, set: function(v){ h = String(v); made = {}; }});
  s.querySelector = function(q){ var m = /data-rl="?([a-z]+)"?/.exec(q);
    if (!m || h.indexOf('data-rl="' + m[1] + '"') < 0) return null;
    return made[m[1]] || (made[m[1]] = el('BUTTON', {'data-rl': m[1]})); };
  s.contains = function(x){ return Object.keys(made).some(function(k){ return made[k] === x; }); };
  return s;
}
/* 강제 이음매 `details.tk-brief` — summary 와 `.full` */
function briefEl(u){
  var d = el('DETAILS', {'data-brief': u}), sm = el('SUMMARY'), full = el('DIV');
  sm.innerHTML = '<span class="msr">article</span>인계문 4,321자 보기'; full.textContent = '';
  d.classList = {contains: function(c){ return c === 'tk-brief'; }};
  d.querySelector = function(q){ return q === 'summary' ? sm : q === '.full' ? full : null; };
  d.sm = sm; d.full = full;
  return d;
}
function rig(){
  var o = {slot: slotEl(), ta: el('TEXTAREA'), rc: [], cleared: 0, refreshed: 0, S: {kind: 'idle', round: 6}, kf: []};
  o.api = {confirmSlot: function(){ return o.slot; }, state: function(){ return o.S; },
    compose: function(){ return {text: o.ta.value}; }, relayConfirm: function(on, p){ o.rc.push([on, p || '']); },
    parts: function(){ return {text: o.ta.value, files: [], kf: o.kf}; },
    clearSent: function(p){ o.cleared++; if (o.ta.value === p.text) o.ta.value = ''; }, refresh: function(){ o.refreshed++; },
    ready: function(){ return Promise.resolve(); }, body: el('DIV')};
  o.root = el('DIV'); o.root.dataset = {flow: '/issues/7/talk/flow', iid: '7'}; o.root.scApi = o.api;
  o.root.classList = {contains: function(c){ return c === 'talk'; }};
  o.root.querySelector = function(q){ return q === 'textarea[data-wd-compose]' ? o.ta : null; };
  R.bind(o.root);
  o.R = o.root.tkRelay;
  o.toggle = function(d, open){ d.open = open; emit(o.root, 'toggle', {target: d}); };
  return o;
}
"""


def _bind(scenario):
    return _node(_HEAD + _BIND + "(async function(){\n" + scenario + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_brief_seam_folds_its_summary_and_refetches_after_a_failure():
    """강제 이음매 「인계문 n자 보기」(리뷰 1회차 Minor 3) — 펴면 summary 가 「접기」, 접으면 원래 글. 받기가 실패하면 그 글을 보이되
    다음에 펼 때 다시 받는다. 받은 글은 주소마다 쥔다(다시 펴도 안 받는다)."""
    r = _bind("""var o = rig(), d = briefEl('/issues/7/relay-now/brief?sid8=bbbbbbbb'), x = {};
      var orig = d.sm.innerHTML;
      o.toggle(d, true); x.open = [d.sm.innerHTML.indexOf('접기') >= 0, calls.length];
      reply(calls[0], 500, {error: '터졌다'}); await flush();
      x.fail = d.full.textContent;
      o.toggle(d, false); x.shut = d.sm.innerHTML === orig;
      o.toggle(d, true); x.again = calls.length;
      reply(calls[1], 200, {ok: 1, text: '# 인계문 본문'}); await flush();
      x.ok = d.full.textContent;
      o.toggle(d, false); o.toggle(d, true); x.cached = [calls.length, d.full.textContent];
      return x;""")
    assert r["open"] == [True, 1]
    assert r["fail"] == "터졌다" and r["shut"] is True
    assert r["again"] == 2 and r["ok"] == "# 인계문 본문"
    assert r["cached"] == [2, "# 인계문 본문"]


def test_confirm_esc_in_composer_and_focus_after_accept():
    """판단 9 「Esc 취소」는 글 칸에 초점이 있어도 닫는다(리뷰 1회차 Minor 5). 202 로 칸이 닫히면 초점은 글 칸으로(Minor 4).
    미리 보기 실패는 자리표시 없는 꼴이다(Minor 2). 코드가 글 칸을 바꾸면 `redraw` 가 「쓴 글 n자」 줄을 맞춘다(Minor 1)."""
    r = _bind("""var o = rig(), x = {};
      o.R.open(); x.first = document.activeElement && document.activeElement.getAttribute('data-rl');
      o.ta.focus(); var ev = emit(o.ta, 'keydown', {key: 'Escape'});
      x.esc = [o.R.isOpen(), ev.defaultPrevented, o.slot.innerHTML, document.activeElement === o.ta];
      o.R.open(); reply(calls[calls.length - 1], 500, {error: 'x'}); await flush();
      x.pvx = o.slot.textContent;
      o.ta.value = '첫 글'; o.R.redraw(); x.typed = o.slot.textContent.indexOf('쓴 글 3자는 7회차의 첫 글로 간다') >= 0;
      o.ta.value = ''; o.R.redraw(); x.empty = o.slot.textContent.indexOf('글 칸에 쓰면 7회차의 첫 글로 간다') >= 0;
      o.ta.value = '첫 글';
      o.slot.querySelector('[data-rl="go"]').focus();
      emit(o.slot, 'click', {target: {closest: function(){ return o.slot.querySelector('[data-rl="go"]'); }}});
      var post = calls[calls.length - 1];
      reply(post, 202, {ok: 1, id: 3, n_new: 7}); await flush();
      x.accept = [post.o.method, o.R.isOpen(), o.cleared, o.refreshed, document.activeElement === o.ta];
      emit(o.ta, 'keydown', {key: 'Escape'}); x.idleEsc = o.rc.length;
      return x;""")
    assert r["first"] == "cancel"
    assert r["esc"] == [False, True, "", True]
    assert "…" not in r["pvx"] and "인계문 미리 보기를 못 받았다" in r["pvx"] and "로 뜬다" not in r["pvx"]
    assert "커밋 안 한 파일은 작업 폴더에 그대로 남아 7회차가 잇는다" in r["pvx"]
    assert r["typed"] is True and r["empty"] is True
    assert r["accept"] == ["POST", False, 1, 1, True]
    assert r["idleEsc"] == 4                         # 닫힌 뒤 Esc 는 아무것도 안 한다(열기·닫기 두 번 = 4)


def test_go_sends_the_refetched_fids():
    """고쳐 다시 고른 첨부(`kf`)는 폼 칸 `fids` 로 간다(최종 리뷰 Important 1) — 서버가 첫 글에 싣는다."""
    r = _bind("""var o = rig(), x = {};
      o.kf = [{id: 9, name: 'a.txt', img: false}, {id: 12, name: 'b.png', img: true}];
      o.R.open(); reply(calls[calls.length - 1], 500, {error: 'x'}); await flush();
      emit(o.slot, 'click', {target: {closest: function(){ return o.slot.querySelector('[data-rl="go"]'); }}});
      var post = calls[calls.length - 1];
      x.fids = post.o.body.get('fids');
      return x;""")
    assert r["fids"] == "9,12"


def test_go_takes_the_composer_so_its_text_goes_one_way():
    """글 칸의 글이 다른 길(다른 대화로, 임시저장)로 나가는 중이면 안 넘어가고 까닭을 말한다. 넘어가는 동안에는 잡고, 어느 답이든 놓는다.
    실을 글이 없으면 안 잡는다(이슈 #20705)."""
    r = _bind("""var o = rig(), x = {locks: []}, held = true;
      o.api.lock = function(on){ x.locks.push(on); return !(on && held); };
      function go(){ emit(o.slot, 'click', {target: {closest: function(){ return o.slot.querySelector('[data-rl="go"]'); }}}); }
      function sent(){ return calls.filter(function(c){ return c.o.method === 'POST'; }); }
      o.ta.value = '첫 글'; o.R.open(); go(); x.no = [sent().length, o.slot.textContent.indexOf('앞서 누른 것의 답을 기다리는 중이다') >= 0];
      held = false; go(); reply(sent()[0], 500, {error: 'x'}); await flush(); x.fail = x.locks.slice();
      go(); reply(sent()[1], 202, {ok: 1, id: 3, n_new: 7}); await flush(); x.ok = x.locks.length;
      o.ta.value = ''; o.R.open(); go(); x.none = [sent().length, x.locks.length]; return x;""")
    assert r["no"] == [0, True]
    assert r["fail"] == [True, True, False] and r["ok"] == 5
    assert r["none"] == [3, 5]
