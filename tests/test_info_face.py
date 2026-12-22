# tests/test_info_face.py
import re

import issues
import sessionchat_data as sd
import tracker
import verdict


def _detail(iid, agents=None):
    return issues.render_issue_detail("tok", iid, agents=agents)[1]


def test_info_face_has_no_send_tab_and_points_to_the_talk_face():
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    h = _detail(iid, agents=sd.live())
    assert "세션에 보내기" not in h and 'id="sessionchat"' not in h
    assert f'href="/issues/{iid}/talk"' in h and "대화 열기" in h
    assert f'data-state="/issues/{iid}/talk/state"' in h and 'aria-current="page"' in h
    assert f'/issues/{iid}/talk#s-{sd.BG}' in h and "/ai/s/" not in h


def test_no_session_no_talk_line():
    conn = tracker.connect()
    iid = tracker.create(conn, "세션 없음", size="S")
    h = _detail(iid)
    assert '<p class="tk-go"' not in h


def test_old_hash_redirect_script_is_on_the_info_face():
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    assert "location.hash==='#sessionchat'" in _detail(iid).replace(" ", "")


# ── 이 구현이 더 지키는 것 ─────────────────────────────────────────────────────

def test_faces_switch_live_flag_follows_the_live_session_on_both_faces():
    """`nav.faces` 의 `data-live` 는 두 면이 같은 판단(`talkview.faces_nav`)으로 그린다(계획 고른 것 8) — 산 세션이면 1,
    멈춘 세션이면 0. 정보 면이 지금 탭 상태 한 칸을 처음부터 싣는다."""
    import talkview
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    conn.commit()
    live, dead = _detail(iid, agents=sd.live()), _detail(iid, agents=sd.live(pid=""))
    assert f'<nav class="faces" data-iid="{iid}" data-live="1"' in live
    assert f'<nav class="faces" data-iid="{iid}" data-live="0"' in dead
    _code, page = talkview.render_page("tok", iid, agents=sd.live(pid=""), registry=None)
    assert f'<nav class="faces" data-iid="{iid}" data-live="0"' in page
    nav = live[live.index('<nav class="faces"'):]
    nav = nav[:nav.index("</nav>")]
    assert f'<a href="/issues/{iid}#info" aria-current="page">정보</a>' in nav
    # 상태 낱말은 대화 링크 이름(`title`·`aria-label`)에만 있고 탭 글은 「대화」 그대로다(#2291). 정보 면의 대화 링크는
    # 「이 화면」 「대화」 칸이 대신 누르는 탭이라 `data-pact="id-talk"` 를 단다(#20111 판 4)
    assert re.search(rf'<a href="/issues/{iid}/talk" data-pact="id-talk" title="대화 — [^"]+" aria-label="대화 — [^"]+">대화'
                     rf'<span class="tk-tabslot">', nav)


def test_composer_has_two_tabs_with_the_record_first_and_the_talk_line_under_the_text():
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    conn.commit()
    h = _detail(iid, agents=sd.live())
    import re
    assert re.findall(rf'<label for="ctab{iid}-\d">([^<]+)</label>', h) == ["댓글·결정 기록", "후속 등록"]
    assert f'id="ctab{iid}-1" checked' in h and '<div class="cpane cp1 cp-log"' in h
    go = h.index('<p class="tk-go"')      # 「대화 열기」는 글 칸 아래(이슈 #20621 답 12)
    assert h.index('<div class="composer"') < h.index('data-wd-compose') < go < h.index('class="cpane cp2')
    assert f'<p class="tk-go" data-iid="{iid}" data-live="1">' in h
    assert "cp-send" not in h and ".cpane.cp-send" not in h          # 해시 고르기 스크립트도 걷혔다


def test_facetab_script_rides_the_info_face():
    import ui
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    bare = tracker.create(conn, "세션 없음", size="S")
    conn.commit()
    assert f"<script>{ui.FACETAB_JS}</script>" in _detail(iid) and f"<script>{ui.FACETAB_JS}</script>" in _detail(bare)


_FACETAB_HARNESS = r"""
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
function boot(o){
  o = o || {};
  var W = {calls: [], timers: [], vis: 'visible'};
  /* 탭 상태 칸의 부모 — 대화 링크(`title`·`aria-label` 이 상태 낱말을 진다, #2291) */
  var link = {at: {}, setAttribute: function(a, v){ this.at[a] = v; }};
  var slot = {innerHTML: 'OLD', parentNode: link};
  W.link = link;
  var nav = {getAttribute: function(a){ return a === 'data-state' ? '/b/issues/7/talk/state' : null; },
             querySelector: function(s){ return s === '.tk-tabslot' ? slot : null; }};
  var doc = {listeners: {},
    get visibilityState(){ return W.vis; },
    querySelector: function(s){ return s === 'nav.faces[data-state]' && !o.noNav ? nav : null; },
    addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); }};
  function fetch(url, opt){ return new Promise(function(res, rej){ W.calls.push({url: url, opt: opt, res: res, rej: rej}); }); }
  W.ok = function(c, text){ c.res({ok: true, status: 200, text: function(){ return Promise.resolve(text); }}); };
  W.fail = function(c){ c.res({ok: false, status: 502, text: function(){ return Promise.resolve('x'); }}); };
  W.live = function(){ return W.timers.filter(function(t){ return !t.off; }); };
  W.fire = function(){ var t = W.live(); t.forEach(function(x){ x.off = true; }); t.forEach(function(x){ x.f(); }); };
  W.show = function(v){ W.vis = v; (doc.listeners.visibilitychange || []).forEach(function(f){ f(); }); };
  W.slot = slot;
  new Function('window', 'document', 'fetch', 'setTimeout', 'clearTimeout', SRC)(
    {fetch: fetch}, doc, fetch,
    function(f, ms){ W.timers.push({f: f, ms: ms}); return W.timers.length; },
    function(id){ if (id && W.timers[id - 1]) W.timers[id - 1].off = true; });
  return W;
}
"""


def test_facetab_polls_every_30s_while_visible_and_stays_quiet_on_failure():
    """30초마다 `data-state` 를 받아 탭 상태 칸을 바꾼다. 실패는 칸을 그대로 두고 다음 30초를 잡는다. 숨으면 타이머가 없고
    (받지 않는다), 다시 보이면 곧바로 한 번 받는다. 면 전환이 없으면 아무것도 안 한다."""
    import json

    import ui
    import talkview
    from test_sessionchat_js import _node
    busy, gone = talkview.tab_html("busy"), talkview.tab_html("gone")
    got = _node(f"var SRC = {json.dumps(ui.FACETAB_JS)};\nvar BUSY = {json.dumps(busy)}, GONE = {json.dumps(gone)};\n"
                + _FACETAB_HARNESS + r"""
      (async function(){
        var r = {}, w = boot();
        r.start = [w.calls.length, w.live().map(function(t){ return t.ms; })];
        w.fire(); await flush();
        r.req = [w.calls.length, w.calls[0].url, w.calls[0].opt.cache];
        w.ok(w.calls[0], BUSY); await flush();
        r.swapped = [w.slot.innerHTML, w.live().length, w.link.at['aria-label'], w.link.at.title];
        w.fire(); await flush(); w.fail(w.calls[1]); await flush();
        r.failed = [w.slot.innerHTML, w.live().length, w.link.at['aria-label']];
        w.fire(); await flush(); w.ok(w.calls[2], GONE); await flush();
        r.gone = [w.slot.innerHTML, w.link.at['aria-label']];
        w.fire(); await flush(); w.ok(w.calls[3], ''); await flush();
        r.none = w.link.at['aria-label'];
        w.show('hidden');
        r.hidden = w.live().length;
        w.show('visible'); await flush();
        r.back = [w.calls.length, w.live().length];
        var bare = boot({noNav: true});
        r.bare = [bare.calls.length, bare.live().length];
        return r;
      })().then(function(r){ console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e); process.exit(3); });
    """)
    assert got["start"] == [0, [30000]]
    assert got["req"] == [1, "/b/issues/7/talk/state", "no-store"]
    # 받은 칸의 점이 바뀌고 상태 낱말은 대화 링크 이름으로 간다(#2291). 실패는 칸·이름 모두 그대로
    assert got["swapped"] == [busy, 1, "대화 — 작업 중", "대화 — 작업 중"]
    assert got["failed"] == [busy, 1, "대화 — 작업 중"]
    assert got["gone"] == [gone, "대화 — 종료됨"] and 'class="dot"' not in gone
    assert got["none"] == "대화"
    assert got["hidden"] == 0
    assert got["back"] == [5, 0]                                      # 곧바로 한 번 — 받는 동안은 타이머가 없다
    assert got["bare"] == [0, 0]


def test_round_box_talk_link_goes_to_the_talk_face_with_the_session_anchor():
    bits = verdict.session_bits({"issue_id": 7, "claude_sid": sd.SID, "bg_id": "", "origin": "launch"})
    assert f'href="/issues/7/talk#s-{sd.SID[:8]}"' in "".join(bits)
    bits = verdict.session_bits({"issue_id": 7, "claude_sid": sd.SID, "bg_id": sd.BG})
    assert f'href="/issues/7/talk#s-{sd.BG}"' in "".join(bits)
    assert not any("대화" in b for b in verdict.session_bits({"issue_id": 7, "claude_sid": "", "bg_id": ""}))


def test_talk_links_skip_the_session_provider_even_when_one_is_installed(monkeypatch):
    """세션 제공자(개인 mangru 대역)가 있어도 정보 면의 「대화」 링크 둘(세션 칸·회차 상자)은 대화 면으로 간다 — 위 첫 시험의
    `/ai/s/` 단언이 제공자 없는 레인에서 빈 단언이 되지 않게 제공자를 끼운 채 한 번 더 잰다."""
    from helpers import fake_sessions
    fake_sessions(monkeypatch)
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    conn.commit()
    h = _detail(iid, agents=sd.live())
    assert "/ai/s/" not in h and h.count(f'/issues/{iid}/talk#s-{sd.BG}"') == 2
