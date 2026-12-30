"""보기 값 저장소 `web/view.js`(이슈 #20317 작업 3, 판단 23·24·25·26·38·18절) — node 가짜 DOM.

가짜는 문서 뿌리(`attrs`·`dataset`·`style`), 토큰 단추 하나(`[data-token]`), `localStorage`, 질의별 `matchMedia`(듣개를 모은다),
`fetch`(부른 것을 적고 `mode` 대로 답한다), 창 듣개(`storage`)다. 실제 순서대로 머리 인라인(`view.boot_script`)을 먼저 돌리고
그 위에서 `view.js` 를 돌린다 — 시작 상태(기기 값이 이겼나, `wd.view`)는 인라인이 만든 그대로다."""
import json
import re

import settings_page
import ui
import view
from test_sessionchat_js import _node


_H = r"""
var held = [], store = {}, writes = 0, calls = [], mode = 'ok', phone = false, dark = false, wl = {}, mql = {}, seen = [];
var cls = {}, dl = {}, dopt = {}, X = {};
var root = {attrs: {}, dataset: {}, st: {},
  classList: {add: function(c){ cls[c] = 1; }, remove: function(c){ delete cls[c]; }, contains: function(c){ return !!cls[c]; }},
  getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function(k, v){ this.attrs[k] = String(v); },
  removeAttribute: function(k){ delete this.attrs[k]; },
  style: {setProperty: function(k, v){ root.st[k] = v; }}};
var tokEl = {getAttribute: function(k){ return k === 'data-token' ? 'TK' : null; }}, noTok = false;
var fDoc = {documentElement: root,
  addEventListener: function(t, f, o){ (dl[t] = dl[t] || []).push(f); (dopt[t] = dopt[t] || []).push(o); },
  querySelector: function(s){ return !noTok && /\[data-token\]/.test(s) ? tokEl : null; }};
var fStore = {
  getItem: function(k){ return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
  setItem: function(k, v){ writes++; store[k] = String(v); },
  removeItem: function(k){ delete store[k]; }
};
function fMM(q){
  if (!mql[q]) mql[q] = {L: [], get matches(){ return q.indexOf('prefers-color-scheme') >= 0 ? dark : phone; },
                         addEventListener: function(t, f){ this.L.push(f); }};
  return mql[q];
}
function fFetch(url, o){
  calls.push({url: url, body: String(o.body), method: o.method, cred: o.credentials, redirect: o.redirect, cache: o.cache});
  if (mode === 'hold') return new Promise(function(res, rej){
    held.push(function(bad){ if (bad) rej(new Error('net')); else res({type: 'basic', ok: true, status: 204}); }); });
  if (mode === 'reject') return Promise.reject(new Error('net'));
  if (mode === 'opaque') return Promise.resolve({type: 'opaqueredirect', ok: false, status: 0});
  if (mode === '500') return Promise.resolve({type: 'basic', ok: false, status: 500});
  if (mode === '200') return Promise.resolve({type: 'basic', ok: true, status: 200});   /* 옛 「저장 실패」 화면 */
  return Promise.resolve({type: 'basic', ok: true, status: 204});
}
var fWin = {addEventListener: function(t, f){ (wl[t] = wl[t] || []).push(f); }};
fWin.top = fWin;
/* 두 손가락 시험 도구 — 가짜 시각 뷰포트(`vv`), 손가락(`T`), 문서 듣개 부르기(`fire`) */
function vv(scale){
  var o = {scale: scale, L: [], addEventListener: function(t, f){ if (t === 'resize') this.L.push(f); },
           removeEventListener: function(t, f){ this.L = this.L.filter(function(g){ return g !== f; }); }};
  o.fire = function(){ o.L.slice().forEach(function(f){ f(); }); };
  return o;
}
function T(x, y, ov){ return {clientX: x, clientY: y, target: {closest: function(s){ return ov && s.split(',').indexOf(ov === true ? '.tm-ov' : ov) >= 0 ? this : null; }}}; }
function fire(t, touches){
  var e = {touches: touches || [], target: touches && touches[0] ? touches[0].target : null, hit: false, preventDefault: function(){ this.hit = true; }};
  (dl[t] || []).forEach(function(f){ f(e); });
  return e;
}
function settle(){ return new Promise(function(r){ setTimeout(r, 0); }); }
function flip(q){ (mql[q] || {L: []}).L.forEach(function(f){ f({matches: mql[q].matches}); }); }
function run(attrs){
  for (var k in attrs) root.attrs[k] = attrs[k];
  new Function('document', 'localStorage', 'matchMedia', BOOT)(fDoc, fStore, fMM);
  if (between) between();
  new Function('window', 'document', 'localStorage', 'matchMedia', 'fetch', SRC)(fWin, fDoc, fStore, fMM, fFetch);
  wdView = fWin.wdView;
  wdView.on(function(g){ seen.push(g); });
}
var wdView, between = null;
function out(){
  return {x: X, cls: Object.keys(cls).sort(), dopt: dopt, a: root.attrs, st: root.st, ds: root.dataset, calls: calls, seen: seen, got: wdView.get(),
          store: store['wd.view'] ? JSON.parse(store['wd.view']) : null, keys: Object.keys(store).sort(), writes: writes};
}
"""

SERVER = {"data-theme": "default", "data-fz-desk": "14", "data-fz-phone": "14",
          "data-view-at": "2026-12-11T19:00:00", "data-view-unset": "", "data-view-save": "/settings/save"}


def _run(post="", pre="", attrs=None):
    boot = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    a = dict(SERVER, **(attrs or {}))
    js = (f"var BOOT = {json.dumps(boot)}; var SRC = {json.dumps(ui.VIEW_JS)};" + _H
          + "(async function(){" + pre + f"; run({json.dumps(a)}); await settle();"
          + post + "; await settle(); console.log(JSON.stringify(out())); })().catch(function(e){ console.error(e); process.exit(1); });")
    return _node(js)


def _bodies(r):
    """보낸 몸 — 모두 바로 남기기 표식(`settings_page.LIVE_MARKER`)을 싣는다. 견주기 쉽게 표식은 떼고 낸다."""
    mark = "&{}={}".format(*settings_page.LIVE_MARKER)
    assert all(mark in c["body"] for c in r["calls"]), r["calls"]
    return [c["body"].replace(mark, "") for c in r["calls"]]


def test_set_theme_posts_one_key():
    r = _run("wdView.setTheme('term-dark')")
    assert _bodies(r) == ["token=TK&view_theme=term-dark"]
    c = r["calls"][0]
    assert (c["url"], c["method"], c["cred"], c["redirect"], c["cache"]) == (
        "/settings/save", "POST", "same-origin", "manual", "no-store")
    assert r["a"]["data-theme"] == "term-dark" and r["a"]["data-scheme"] == "dark"
    assert r["store"]["theme"] == "term-dark" and r["store"]["pending"] == []
    assert r["got"]["theme"] == "term-dark" and r["got"]["pending"] is False


def _used(r):
    return [(c["url"], c["body"], c["method"], c["cred"]) for c in r["calls"] if c["url"].endswith("/keys/used")]


def test_pick_theme_records_the_day_once_per_theme_per_day():
    """사람이 테마를 고르면 값을 걸고 `theme:<값>` 을 `POST /keys/used` 로 적는다(이슈 #20279 판단 75). 같은 날 같은 테마는 한 번 —
    저장소 표 `wd.keyuse`(`keys.js` 와 같은 표)에 오늘 날짜로 남긴다."""
    r = _run("wdView.pickTheme('term-dark'); wdView.pickTheme('term-light'); wdView.pickTheme('term-dark')")
    assert _used(r) == [("/keys/used", "token=TK&key=theme%3Aterm-dark", "POST", "same-origin"),
                        ("/keys/used", "token=TK&key=theme%3Aterm-light", "POST", "same-origin")]
    assert r["got"]["theme"] == "term-dark"
    assert any(c["url"] == "/settings/save" for c in r["calls"])                   # 값 저장 길은 그대로
    r2 = _run("wdView.pickTheme('term-dark'); X.ku = JSON.parse(fStore.getItem('wd.keyuse'))")
    assert list(r2["x"]["ku"]["k"]) == ["theme:term-dark"] and len(r2["x"]["ku"]["d"]) == 10      # 오늘 날짜 YYYY-MM-DD


def test_set_theme_and_other_non_pick_paths_do_not_record():
    """프로그램이 거는 길(`setTheme`·옛 값 옮기기·다른 창 `storage`)과 모르는 값은 적지 않는다 — 고른 날이 아니다."""
    r = _run("wdView.setTheme('term-dark'); wdView.pickTheme('neon'); wdView.usedTheme('x'); wdView.setKey('view.theme', 'term-light')")
    assert _used(r) == []
    r = _run("wdView.pickTheme('term-dark')", attrs={"data-view-save": ""})
    assert _used(r) == [], "저장 주소가 없는 화면(보기 값을 못 남기는 창)은 적지 않는다"
    r = _run("noTok = true; wdView.pickTheme('term-dark')")
    assert _used(r) == []


def test_pick_theme_failure_does_not_touch_the_view_value():
    r = _run("mode = 'reject'; wdView.pickTheme('term-dark')")
    assert r["got"]["theme"] == "term-dark" and len(_used(r)) == 1


def test_view_panel_and_sheet_theme_pick_paths_call_pick_theme():
    """사람 길 셋이 모두 기록 길을 탄다 — 보기 설정 판의 누름·화살표(`view.js`), 대화 보기 설정 시트(`talkmenu.js`),
    설정 화면 「보기」 카드(`settings_page.py`). 프로그램 길은 `setTheme` 그대로다."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vj = open(os.path.join(root, "web", "view.js"), encoding="utf-8").read()
    assert vj.count("api.pickTheme(") == 2 and "api.setTheme(" not in vj
    tm = open(os.path.join(root, "web", "talkmenu.js"), encoding="utf-8").read()
    assert "tt.set(v); if (window.wdView && window.wdView.usedTheme) window.wdView.usedTheme(v);" in tm
    assert "w.pickTheme(s.value)" in settings_page.VIEW_CARD_JS


def test_set_theme_light_and_default_scheme():
    r = _run("wdView.setTheme('term-paper')")
    assert r["a"]["data-scheme"] == "light"
    r = _run("dark = true; wdView.setTheme('default')", attrs={"data-theme": "term-paper", "data-scheme": "light"})
    assert r["a"]["data-theme"] == "default" and r["a"]["data-scheme"] == "dark"


def test_set_fz_uses_form_key():
    r = _run("wdView.setFz(16)")
    assert _bodies(r) == ["token=TK&view_fz_desk=16"] and r["st"]["--fz"] == "16px"
    assert r["got"]["fz"] == 16 and r["got"]["fz_desk"] == 16 and r["got"]["phone"] is False
    r = _run("wdView.setFz(16)", pre="phone = true")
    assert _bodies(r) == ["token=TK&view_fz_phone=16"] and r["st"]["--fz"] == "16px"
    assert r["got"]["phone"] is True and r["got"]["fz_desk"] == 14


def test_take_applies_a_server_value_without_sending():
    """설정 화면에서 팀 값을 걸거나 풀어 새로 선 값(이슈 #20575) — 이 창에 걸고 보내지 않는다. 못 남긴 표시는 지운다. 그 뒤 앞 값을
    다시 고르면 남긴다. 잠긴 키와 모르는 키·값은 버린다."""
    r = _run("wdView.take('view.theme', 'term-dark'); wdView.take('view.fz_desk', '18')")
    assert r["a"]["data-theme"] == "term-dark" and r["st"]["--fz"] == "18px" and r["calls"] == [] and r["store"]["theme"] == "term-dark"
    r = _run("wdView.take('view.theme', 'term-dark'); wdView.setTheme('default')")
    assert _bodies(r) == ["token=TK&view_theme=default"]
    r = _run("mode = 'reject'; wdView.setTheme('term-hc'); await settle(); wdView.take('view.theme', 'term-dark')")
    assert r["store"]["pending"] == [] and r["store"]["theme"] == "term-dark"
    r = _run("wdView.take('view.theme', '없는것'); wdView.take('theme', 'term-dark'); wdView.take('view.x', '1')")
    assert r["a"]["data-theme"] == "default"
    r = _run("wdView.take('view.theme', 'term-dark')", attrs={"data-view-lock": "view.theme"})
    assert r["a"]["data-theme"] == "default"


def test_failure_keeps_value_and_pending():
    r = _run("mode = 'reject'; wdView.setTheme('term-dark')")
    assert r["a"]["data-theme"] == "term-dark"
    assert r["store"]["pending"] == ["theme"] and r["store"]["theme"] == "term-dark"
    # 서버와 같은 꼴(모양만 — 시각대는 브라우저 시계)이라 머리 인라인의 `Date.parse` 견주기가 같은 꼴끼리다
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", r["store"]["at"])
    assert r["seen"][-1]["pending"] is True and r["got"]["pending"] is True


def test_http_error_is_failure():
    r = _run("mode = '500'; wdView.setFz(18)")
    assert r["store"]["pending"] == ["fz_desk"] and r["st"]["--fz"] == "18px"


def test_no_flash_while_in_flight():
    """보내는 동안에는 실패 상태로 알리지 않는다 — 판·시트의 실패 줄이 저장마다 깜빡이지 않게."""
    r = _run("wdView.setTheme('term-dark'); var mid = wdView.get().pending; await settle(); seen.push({mid: mid})")
    assert r["seen"][-1] == {"mid": False}
    assert all(s.get("pending") is not True for s in r["seen"][:-1])


def test_retry_on_next_load():
    pend = "store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:14, fz_phone:14, pending:true, at:'2026-12-11T20:00:00'})"
    r = _run("", pre=pend)
    assert r["ds"]["viewPending"] == "1"
    assert _bodies(r) == ["token=TK&view_theme=term-hc"]
    assert r["store"]["pending"] == [] and r["a"]["data-theme"] == "term-hc"


def test_retry_on_load_sends_each_differing_key():
    pend = "store['wd.view'] = JSON.stringify({theme:'default', fz_desk:20, fz_phone:12, pending:true, at:'2026-12-11T20:00:00'})"
    r = _run("", pre=pend)
    assert sorted(_bodies(r)) == ["token=TK&view_fz_desk=20", "token=TK&view_fz_phone=12"]


def test_stale_pending_cleared_without_post():
    """기기 값이 서버보다 늦지 않으면(인라인이 서버 값을 걸었다) 보낼 것이 없다 — 남은 표시만 지운다."""
    pend = "store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:true, at:'2026-12-11T18:00:00'})"
    r = _run("", pre=pend)
    assert r["calls"] == [] and r["store"]["pending"] == [] and r["a"]["data-theme"] == "default"


def test_retry_load_failure_keeps_pending():
    pend = ("mode = 'reject'; store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:14, fz_phone:14,"
            " pending:true, at:'2026-12-11T20:00:00'})")
    r = _run("", pre=pend)
    assert len(r["calls"]) == 1 and r["store"]["pending"] == ["theme"] and r["got"]["pending"] is True


def test_server_theme_read_from_boot_not_root():
    """뿌리 `data-theme` 는 앞선 스크립트(작업 6 전 대화 면 다리)가 바꿨을 수 있다 — 서버 테마는 인라인이 쓴 `wd.view` 에서 읽는다."""
    r = _run("wdView.setFz(16)", pre="between = function(){ root.attrs['data-theme'] = 'term-hc'; }",
             attrs={"data-theme": "term-dark"})
    assert _bodies(r) == ["token=TK&view_fz_desk=16"] and r["got"]["theme"] == "term-dark"


def test_retry_on_load_only_in_top_window():
    """칸(iframe) 문서는 시작 때 다시 남기지 않는다 — 맨 위 창 하나가 보낸다."""
    pend = ("fWin.top = {}; store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:14, fz_phone:14,"
            " pending:true, at:'2026-12-11T20:00:00'})")
    r = _run("", pre=pend)
    assert r["calls"] == [] and r["store"]["pending"] == ["theme", "fz_desk", "fz_phone"] and r["a"]["data-theme"] == "term-hc"


def test_retry_on_load_top_access_throws():
    pend = ("Object.defineProperty(fWin, 'top', {get: function(){ throw new Error('cross'); }});"
            " store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:14, fz_phone:14, pending:true, at:'2026-12-11T20:00:00'})")
    r = _run("", pre=pend)
    assert r["calls"] == []


def test_one_request_per_key_last_value_last():
    """같은 키를 빨리 두 번 바꾸면 첫 요청이 돌아온 뒤 마지막 값을 한 번 보낸다 — 서버에 마지막 값이 마지막에 닿는다."""
    r = _run("mode = 'hold'; wdView.step(1); wdView.step(1); await settle(); var n1 = calls.length;"
             " held.shift()(); await settle(); var n2 = calls.length; held.shift()(); await settle(); seen.push({n1: n1, n2: n2})")
    assert r["seen"][-1] == {"n1": 1, "n2": 2}
    assert _bodies(r) == ["token=TK&view_fz_desk=16", "token=TK&view_fz_desk=18"]
    assert r["store"]["pending"] == [] and r["got"]["pending"] is False and r["st"]["--fz"] == "18px"


def test_failed_then_resent_latest_clears_pending():
    """첫 요청이 실패해도 그 사이 바꾼 마지막 값이 남으면 실패 표시는 풀린다."""
    r = _run("mode = 'hold'; wdView.step(1); wdView.step(1); await settle(); held.shift()(true); await settle();"
             " held.shift()(); await settle()")
    assert _bodies(r) == ["token=TK&view_fz_desk=16", "token=TK&view_fz_desk=18"]
    assert r["store"]["pending"] == [] and r["got"]["pending"] is False


def test_no_token_fails_without_post():
    r = _run("noTok = true; wdView.setTheme('term-dark')")
    assert r["calls"] == [] and r["store"]["pending"] == ["theme"] and r["a"]["data-theme"] == "term-dark"


def test_migrate_drops_out_of_step_value():
    r = _run("", pre="store['talk:fz'] = '15'", attrs={"data-view-unset": "view.fz_desk"})
    assert r["calls"] == [] and "talk:fz" not in r["keys"] and r["st"]["--fz"] == "14px"


def test_retry_on_next_set():
    r = _run("mode = 'reject'; wdView.setTheme('term-dark'); await settle(); mode = 'ok'; calls.length = 0; wdView.setFz(16)")
    assert sorted(_bodies(r)) == ["token=TK&view_fz_desk=16", "token=TK&view_theme=term-dark"]
    assert r["store"]["pending"] == [] and r["got"]["pending"] is False


def test_manual_retry():
    r = _run("mode = 'reject'; wdView.setTheme('term-dark'); await settle(); mode = 'ok'; calls.length = 0; wdView.retry()")
    assert _bodies(r) == ["token=TK&view_theme=term-dark"] and r["store"]["pending"] == []
    assert r["seen"][-1]["pending"] is False


def test_saved_key_not_resent():
    r = _run("wdView.setTheme('term-dark'); await settle(); calls.length = 0; wdView.setFz(16)")
    assert _bodies(r) == ["token=TK&view_fz_desk=16"]


def test_migrate_only_unset():
    r = _run("", pre="store['talk:fz'] = '18'; store['talk:theme'] = 'term-hc'",
             attrs={"data-view-unset": "view.fz_desk view.fz_phone"})
    assert _bodies(r) == ["token=TK&view_fz_desk=18"]
    assert r["st"]["--fz"] == "18px" and r["a"]["data-theme"] == "default"
    assert "talk:fz" not in r["keys"] and "talk:theme" not in r["keys"]


def test_migrate_phone_key_and_theme():
    r = _run("", pre="phone = true; store['talk:fz'] = '12'; store['talk:theme'] = 'term-hc'",
             attrs={"data-view-unset": "view.theme view.fz_desk view.fz_phone"})
    assert sorted(_bodies(r)) == ["token=TK&view_fz_phone=12", "token=TK&view_theme=term-hc"]
    assert r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "12px"


def test_migrate_default_value_still_creates_row():
    """공장값과 같은 옛 값도 올린다 — 행이 생겨야 뒤에 여는 기기가 올리지 않는다(판단 25 「먼저 연 기기가 이긴다」)."""
    r = _run("", pre="store['talk:fz'] = '14'", attrs={"data-view-unset": "view.fz_desk"})
    assert _bodies(r) == ["token=TK&view_fz_desk=14"]


def test_migrate_nothing_unset_only_clears():
    r = _run("", pre="store['talk:fz'] = '18'; store['talk:theme'] = 'bogus'")
    assert r["calls"] == [] and "talk:fz" not in r["keys"] and "talk:theme" not in r["keys"]


def test_storage_event_applies_without_post():
    other = json.dumps({"theme": "term-amber", "fz_desk": 20, "fz_phone": 14, "pending": False, "at": "2026-12-11T21:00:00"})
    r = _run(f"store['wd.view'] = {json.dumps(other)}; wl.storage.forEach(function(f){{ f({{key: 'wd.view', newValue: store['wd.view']}}); }});"
             "wl.storage.forEach(function(f){ f({key: 'other', newValue: 'x'}); })")
    assert r["a"]["data-theme"] == "term-amber" and r["a"]["data-scheme"] == "dark" and r["st"]["--fz"] == "20px"
    assert r["calls"] == [] and r["seen"][-1]["theme"] == "term-amber"


def test_storage_event_success_means_server_has_it():
    """다른 창이 남긴 값(pending 거짓)은 서버 값이다 — 이 창이 다음에 다른 키를 바꿀 때 그 키를 다시 보내지 않는다."""
    other = json.dumps({"theme": "term-amber", "fz_desk": 14, "fz_phone": 14, "pending": False, "at": "x"})
    r = _run(f"wl.storage.forEach(function(f){{ f({{key: 'wd.view', newValue: {json.dumps(other)}}}); }}); wdView.setFz(16)")
    assert _bodies(r) == ["token=TK&view_fz_desk=16"]


def test_unknown_theme_ignored():
    r = _run("wdView.setTheme('x'); wdView.setFz(13)")
    assert r["calls"] == [] and r["a"]["data-theme"] == "default" and r["st"]["--fz"] == "14px"


def test_same_value_no_post():
    r = _run("wdView.setTheme('default'); wdView.setFz(14)")
    assert r["calls"] == []


def test_step_bounds():
    r = _run("wdView.step(1)", attrs={"data-fz-desk": "24"})
    assert r["calls"] == [] and r["st"]["--fz"] == "24px"
    r = _run("wdView.step(-1)", attrs={"data-fz-desk": "8"})
    assert r["calls"] == []
    r = _run("wdView.step(-1)", attrs={"data-fz-desk": "24"})
    assert _bodies(r) == ["token=TK&view_fz_desk=22"]


def test_only_204_is_success():
    """남았다는 답은 빈 204 하나다(`settings_page.LIVE_MARKER`). 도메인 길의 로그인 만료(302 → `opaqueredirect`)와 옛 「저장 실패」
    화면(200)은 실패다 — 값은 이 기기에, 키는 남은 목록에."""
    for mode in ("opaque", "200"):
        r = _run(f"mode = '{mode}'; wdView.setTheme('term-dark')")
        assert r["store"]["pending"] == ["theme"] and r["got"]["pending"] is True, mode
        assert r["a"]["data-theme"] == "term-dark"


def test_form_change_switches_fz():
    """판단 38 — 기기 꼴 질의가 바뀌면 그 자리에서 다른 꼴의 크기로."""
    r = _run(f"phone = true; flip({json.dumps(view.PHONE_MQ)})", attrs={"data-fz-desk": "18", "data-fz-phone": "12"})
    assert r["st"]["--fz"] == "12px" and r["got"]["fz"] == 12 and r["got"]["phone"] is True
    assert r["seen"][-1]["fz"] == 12 and r["calls"] == []


def test_set_fz_sets_scale_tokens():
    """판 2 — 크기를 바꾸면 뿌리에 `--fz` 와 곱 토큰 `--uz`·`--uzr`(px ÷ 14, 14 는 `1`), 18px 이상이면 `data-big`."""
    r = _run("var o = []; [8, 14, 18, 24, 16].forEach(function(px){ wdView.setFz(px);"
             " o.push([root.st['--fz'], root.st['--uz'], root.st['--uzr'], 'data-big' in root.attrs]); }); seen.push({o: o})")
    assert next(x["o"] for x in r["seen"] if "o" in x) == [["8px", "0.571429", "0.571429", False], ["14px", "1", "1", False],
                                  ["18px", "1.285714", "1.285714", True], ["24px", "1.714286", "1.714286", True],
                                  ["16px", "1.142857", "1.142857", False]]
    r = _run("", attrs={"data-fz-desk": "20"})                               # 시작 값도(인라인과 같은 셈)
    assert r["st"]["--uz"] == "1.428571" and "data-big" in r["a"]


def test_form_change_switches_scale_tokens():
    """판단 38 — 기기 꼴이 바뀌면 곱 토큰·`data-big` 도 그 꼴 값으로(앞뒤 둘 다)."""
    q = json.dumps(view.PHONE_MQ)
    r = _run(f"var a = [root.st['--uz'], 'data-big' in root.attrs]; phone = true; flip({q});"
             f" var b = [root.st['--uz'], 'data-big' in root.attrs]; phone = false; flip({q});"
             " seen.push({a: a, b: b, c: [root.st['--uz'], 'data-big' in root.attrs]})",
             attrs={"data-fz-desk": "18", "data-fz-phone": "12"})
    assert next(x for x in r["seen"] if "a" in x) == {"a": ["1.285714", True], "b": ["0.857143", False], "c": ["1.285714", True]}
    assert r["st"]["--uzr"] == "1.285714" and r["calls"] == []


def test_on_returns_off():
    r = _run("var n = 0, off = wdView.on(function(){ n++; }); wdView.setTheme('term-dark'); await settle(); off();"
             "wdView.setTheme('term-hc'); await settle(); seen.push({n: n})")
    assert r["seen"][-1]["n"] >= 1
    n_before = r["seen"][-1]["n"]
    r2 = _run("var n = 0, off = wdView.on(function(){ n++; }); off(); wdView.setTheme('term-dark'); await settle(); seen.push({n: n})")
    assert r2["seen"][-1]["n"] == 0 and n_before >= 1


def test_no_save_url_is_failure():
    r = _run("wdView.setTheme('term-dark')", attrs={"data-view-save": ""})
    assert r["calls"] == [] and r["store"]["pending"] == ["theme"] and r["a"]["data-theme"] == "term-dark"


def test_constants_match_view_py():
    r = _node(f"var SRC = {json.dumps(ui.VIEW_JS)};" + _H
              + "new Function('window','document','localStorage','matchMedia','fetch', SRC)(fWin, fDoc, fStore, fMM, fFetch);"
              "var v = fWin.wdView; console.log(JSON.stringify({T: v.THEMES, S: v.STEPS, D: v.DEF, B: v.BIG, p: [v.pct(14), v.pct(16), v.pct(8)],"
              " u: v.STEPS.map(v.uz), q: Object.keys(mql)}));")
    assert [[t[0], t[1]] for t in r["T"]] == [list(x) for x in view.THEMES]
    assert [t[2] for t in r["T"]] == ["기기 밝기 따름"] + [""] * (len(view.THEMES) - 1)
    assert r["S"] == list(view.STEPS) and r["D"] == view.DEF and r["p"] == [100, 114, 57] and r["B"] == view.BIG
    # 곱 토큰 셈 — 머리 인라인과 같은 값(소수 여섯째 자리, 꼬리 0 없음)
    assert r["u"] == [f"{x / view.DEF:.6f}".rstrip("0").rstrip(".") for x in view.STEPS] and r["u"][view.STEPS.index(14)] == "1"
    assert view.PHONE_MQ in r["q"]
    src = ui.VIEW_JS
    surf = re.search(r"var SURFACE = (\{.*?\});", src, re.S).group(1)
    assert json.loads(surf.replace("'", '"')) == view.SURFACE
    assert re.search(r"var TINT = \[(.*?)\];", src).group(1).replace("'", "") == ", ".join(ui.THEME_COLORS)
    assert f"'{view.STORE_KEY}'" in src
    assert json.dumps(sorted(view.LIGHT)).replace('"', "'") in src.replace('"', "'")


def test_never_throws_without_storage_or_media():
    r = _node(f"var SRC = {json.dumps(ui.VIEW_JS)};" + _H
              + "for (var k in SERVER) root.attrs[k] = SERVER[k];"
              "var bad = {getItem: function(){ throw new Error('b'); }, setItem: function(){ throw new Error('b'); },"
              " removeItem: function(){ throw new Error('b'); }};"
              "new Function('window','document','localStorage','matchMedia','fetch', SRC)(fWin, fDoc, bad, undefined, fFetch);"
              "fWin.wdView.setTheme('term-dark'); setTimeout(function(){ console.log(JSON.stringify({t: root.attrs['data-theme'],"
              " c: calls.length})); }, 0);".replace("SERVER", json.dumps(SERVER)))
    assert r == {"t": "term-dark", "c": 1}


# ── 옛 문서·남은 키(리뷰 고침 2·3) ──────────────────────────────────────────

def _copy(**kw):
    d = {"theme": "term-hc", "fz_desk": 20, "fz_phone": 14, "pending": [], "at": "2026-12-11T20:00:00",
         "srv": "2026-12-11T20:00:00"}
    d.update(kw)
    return f"store['wd.view'] = {json.dumps(json.dumps(d))}"


def test_stale_document_does_not_touch_device_copy():
    """HTTP 캐시에서 다시 선 옛 문서(서버 값 `at` 이 기기 사본이 맞춘 서버 시각보다 이르다) — 기기 값으로 그리고 `wd.view` 를 쓰지
    않는다(다른 창에 `storage` 가 가서 되돌리지 않게). 보낼 것도 없다."""
    r = _run("", pre=_copy(), attrs={"data-theme": "term-dark", "data-fz-desk": "14", "data-view-at": "2026-12-11T19:00:00"})
    assert r["writes"] == 0 and r["calls"] == []
    assert r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "20px" and r["got"]["pending"] is False
    assert "viewPending" not in r["ds"]
    r = _run("wdView.setFz(22)", pre=_copy(), attrs={"data-theme": "term-dark", "data-view-at": "2026-12-11T19:00:00"})
    assert _bodies(r) == ["token=TK&view_fz_desk=22"], "옛 문서의 테마를 서버에 없는 값으로 보고 다시 보내지 않는다"
    assert r["store"]["theme"] == "term-hc"


def test_empty_server_at_never_overwrites_device_copy():
    """DB 를 못 읽은 문서(`at` 빈 값, 공장값)는 기기 사본을 덮지 않는다."""
    r = _run("", pre=_copy(), attrs={"data-theme": "default", "data-view-at": "", "data-view-unset": "view.theme view.fz_desk view.fz_phone"})
    assert r["writes"] == 0 and r["calls"] == [] and r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "20px"


def test_later_server_value_wins_over_device_copy():
    """다른 기기가 더 늦게 남긴 값(서버 `at` 이 더 늦다)은 기기 사본을 이긴다 — 남은 키가 그보다 이르면 그 키도."""
    r = _run("", pre=_copy(srv="2026-12-11T18:00:00", at="2026-12-11T18:30:00", pending=["theme"]),
             attrs={"data-theme": "term-dark", "data-fz-desk": "16"})
    assert r["calls"] == [] and r["a"]["data-theme"] == "term-dark" and r["st"]["--fz"] == "16px"
    assert r["store"]["pending"] == [] and r["store"]["srv"] == SERVER["data-view-at"] and r["store"]["fz_desk"] == 16


def test_pending_key_wins_others_follow_server():
    """남은 키(`pending` 목록)만 기기 값이 이긴다 — 그 사이 다른 기기가 바꾼 키는 서버 값을 따르고, 다시 남길 때도 남은 키만 보낸다."""
    r = _run("", pre=_copy(srv="2026-12-11T18:00:00", at="2026-12-11T20:00:00", pending=["theme"], fz_desk=14),
             attrs={"data-theme": "default", "data-fz-desk": "18"})
    assert _bodies(r) == ["token=TK&view_theme=term-hc"]
    assert r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "18px"
    assert r["store"]["fz_desk"] == 18 and r["store"]["pending"] == [] and r["store"]["theme"] == "term-hc"


def test_resend_sends_only_pending_keys():
    """다시 남기기는 남은 키만 — 서버와 다른 키라도 남은 목록 밖이면 보내지 않는다."""
    r = _run("mode = 'ok'; calls.length = 0; wdView.retry()", pre="mode = 'reject';" + _copy(pending=["fz_desk"]),
             attrs={"data-theme": "term-dark", "data-fz-desk": "14", "data-view-at": "2026-12-11T19:00:00"})
    assert _bodies(r) == ["token=TK&view_fz_desk=20"]


def test_old_boolean_pending_is_all_keys():
    r = _run("", pre="store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:12, pending:true, at:'2026-12-11T20:00:00'})")
    assert sorted(_bodies(r)) == ["token=TK&view_fz_desk=20", "token=TK&view_fz_phone=12", "token=TK&view_theme=term-hc"]
    assert r["store"]["pending"] == []


def test_storage_success_elsewhere_clears_pending_key():
    """같은 기기 다른 창이 그 키를 남기면(`storage`, 목록에서 빠짐) 이 창의 남은 목록에서도 빠진다 — 다음 바꿈에 다시 보내지 않는다."""
    other = json.dumps({"theme": "term-dark", "fz_desk": 14, "fz_phone": 14, "pending": [], "at": "2026-12-11T21:00:00",
                        "srv": "2026-12-11T19:00:00"})
    r = _run("mode = 'reject'; wdView.setTheme('term-dark'); await settle(); var mid = wdView.get().pending;"
             f" wl.storage.forEach(function(f){{ f({{key: 'wd.view', newValue: {json.dumps(other)}}}); }});"
             " seen.push({mid: mid, after: wdView.get().pending}); mode = 'ok'; calls.length = 0; wdView.setFz(16)")
    assert any(s.get("mid") is True and s.get("after") is False for s in r["seen"])
    assert _bodies(r) == ["token=TK&view_fz_desk=16"]


def test_pageshow_from_bfcache_rereads_device_copy():
    """뒤로가기 캐시에서 되살아난 창은 얼어 있던 동안의 `storage` 를 못 받았다 — `pageshow`(`persisted`)에 `wd.view` 를 다시 읽어
    뿌리를 맞추고 알린다. 보내지 않는다."""
    r = _run(_copy(theme="term-amber", fz_desk=22) + "; wl.pageshow.forEach(function(f){ f({persisted: false}); });"
             " var mid = root.attrs['data-theme']; wl.pageshow.forEach(function(f){ f({persisted: true}); }); seen.push({mid: mid})")
    assert r["seen"][-1] == {"mid": "default"}
    assert r["a"]["data-theme"] == "term-amber" and r["st"]["--fz"] == "22px" and r["seen"][-2]["theme"] == "term-amber"
    assert r["calls"] == []


def test_theme_change_updates_theme_color_meta():
    """테마를 바꾸면 앱 창 색 `<meta name="theme-color">` 도 서버가 고르는 꼴(`view.theme_color`)로 바꾼다."""
    pre = ("var metas = [{c: '#f6f7f9', m: '(prefers-color-scheme:light)'}, {c: '#0f1216', m: '(prefers-color-scheme:dark)'}];"
           "function Meta(o){ this.o = o; this.setAttribute = function(k, v){ if (k === 'content') this.o.c = v; else if (k === 'media') this.o.m = v; else this.o[k] = v; };"
           " this.getAttribute = function(k){ return k === 'content' ? this.o.c : k === 'media' ? (this.o.m || null) : null; }; }"
           "var els = metas.map(function(o){ return new Meta(o); });"
           "fDoc.head = {appendChild: function(e){ els.push(e); metas.push(e.o); }};"
           "fDoc.createElement = function(){ return new Meta({name: 'theme-color'}); };"
           "fDoc.querySelectorAll = function(s){ return /theme-color/.test(s) ? els.slice() : []; };"
           "els.forEach(function(e){ e.remove = function(){ var i = els.indexOf(e); els.splice(i, 1); metas.splice(i, 1); }; });"
           "Meta.prototype.remove = function(){ var i = els.indexOf(this); if (i >= 0) { els.splice(i, 1); metas.splice(i, 1); } };")
    r = _run("wdView.setTheme('term-teal'); await settle(); seen.push({m1: metas.map(function(o){ return [o.c, o.m || ''] })});"
             " wdView.setTheme('default'); await settle(); seen.push({m2: metas.map(function(o){ return [o.c, o.m || ''] })})", pre=pre)
    m1 = next(x["m1"] for x in r["seen"] if "m1" in x)
    assert m1 == [[view.SURFACE["term-teal"], ""]]
    light, dark = ui.THEME_COLORS
    assert r["seen"][-1]["m2"] == [[light, "(prefers-color-scheme:light)"], [dark, "(prefers-color-scheme:dark)"]]


# ── 싣는 자리 ────────────────────────────────────────────────────────────────

def test_loaded_in_shell_bundle_and_shell_docs():
    import desk
    import stageshell
    assert ui.VIEW_JS in ui.SHELL_JS_PARTS
    assert ui.VIEW_JS in ui.shell_asset(ui.SHELL_JS_URL[len("/assets/"):])[0].decode()
    assert ui.shell_asset(ui.VIEW_JS_URL[len("/assets/"):])[0].decode() == ui.VIEW_JS
    for doc in (desk.render_shell("/", stamp=("b", "3")), stageshell.render_shell("/issues", stamp=("b", "3"))):
        assert f'<script src="{ui.addr(ui.VIEW_JS_URL)}"></script>' in doc
    ui.set_chrome(False)
    try:
        assert ui.addr(ui.SHELL_JS_URL) in ui.page("t", "<p>x</p>")        # 따로 창(`chrome=0`)도 셸 번들을 싣는다
    finally:
        ui.set_chrome(True)


def test_stage_shell_carries_token(monkeypatch):
    """폰 단계 껍데기는 폼·마킹 단추가 없다 — 몸에 토큰을 달아 그 문서에서 바꾼 값도 남긴다."""
    import stageshell
    monkeypatch.setattr(ui, "_page_token", lambda: "TOK")
    doc = stageshell.render_shell("/issues", stamp=("b", "3"))
    body = doc[doc.index('<body class="stage-shell"'):doc.index('<header id="sg-head">')]
    assert body.endswith(' data-token="TOK">'), body[-80:]


def test_set_key_names_the_key():
    """설정 화면 「보기」 카드(작업 5)는 기기 꼴과 상관없이 키를 골라 건다 — 키마다 한 요청, 뿌리에는 지금 꼴의 키와 테마만 걸린다."""
    r = _run("wdView.setKey('view.fz_phone', '18')")
    assert _bodies(r) == ["token=TK&view_fz_phone=18"]
    assert r["got"]["fz_phone"] == 18 and r["got"]["fz_desk"] == 14 and r["st"].get("--fz", "14px") == "14px"
    r = _run("wdView.setKey('view.fz_phone', 18)", pre="phone = true")
    assert r["st"]["--fz"] == "18px" and r["got"]["fz"] == 18
    r = _run("wdView.setKey('view.fz_desk', '20'); wdView.setKey('view.theme', 'term-amber')")
    assert sorted(_bodies(r)) == ["token=TK&view_fz_desk=20", "token=TK&view_theme=term-amber"]
    assert r["st"]["--fz"] == "20px" and r["a"]["data-theme"] == "term-amber"


def test_set_key_refuses_unknown_key_and_value():
    r = _run("wdView.setKey('view.fz_desk', '15'); wdView.setKey('view.theme', 'x'); wdView.setKey('launch.model', 'sonnet');"
             " wdView.setKey('fz_desk', '16')")
    assert r["calls"] == [] and r["got"]["fz_desk"] == 14 and r["got"]["theme"] == "default"


def _rows(expr):
    boot = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    js = (f"var BOOT = {json.dumps(boot)}; var SRC = {json.dumps(ui.VIEW_JS)};" + _H + f"run({json.dumps(SERVER)});"
          + f"console.log(JSON.stringify({expr}));")
    return _node(js)


def test_theme_rows_are_one_renderer_for_panel_and_talk_sheet():
    """작업 6 — 테마 라디오 열 줄은 판과 대화 면 보기 설정 시트가 같이 쓴다(`themeRows(고른 값, 줄 속성)`). 속성을 안 주면 판의
    `data-vtheme`, 주면 그 글만. 고른 줄이 `aria-checked`·자판 자리를 쥐고, 모르는 값이면 첫 줄이 자판 자리다."""
    r = _rows("[wdView.themeRows('term-dark'), wdView.themeRows('neon', function(v){ return 'data-x=\"' + v + '\"'; })]")
    rows = [re.findall(r'<button type="button" class="vthi" role="radio"[^>]*>', h) for h in r]
    assert [len(x) for x in rows] == [10, 10]
    assert all("data-vtheme=" in b for b in rows[0]) and not any("data-vtheme" in b for b in rows[1])
    on = [b for b in rows[0] if 'aria-checked="true"' in b]
    assert len(on) == 1 and 'data-vtheme="term-dark"' in on[0] and 'tabindex="0"' in on[0]
    assert sum('tabindex="0"' in b for b in rows[0]) == 1
    assert 'aria-checked="true"' not in r[1] and 'tabindex="0"' in rows[1][0] and 'data-x="default"' in rows[1][0]
    assert 'aria-label="기본 — 기기 밝기 따름"' in rows[0][0] and '<span class="vths">기기 밝기 따름</span>' in r[0]


# ── 두 손가락(이슈 #20394 판 2) ────────────────────────────────────────────────

_PRE_TOUCH = "phone = true; "     # 가짜 `matchMedia` 는 해 질의 아닌 모두를 `phone` 으로 답한다 — `(pointer:coarse)` 도


def _pinch(post, pre=""):
    return _run(post, pre=_PRE_TOUCH + pre)


def _fz_after(moves, pre=""):
    """두 손가락으로 시작해 `moves`(두 번째 손가락 x 목록)대로 움직인 뒤의 크기와 서버로 간 몸."""
    body = ("var a = fire('touchstart', [T(0, 0), T(100, 0)]); X.start = a.hit;"
            + "".join(f"fire('touchmove', [T(0, 0), T({x}, 0)]);" for x in moves) + "X.n = wdView.get().fz;")
    return _pinch(body, pre)


def test_pinch_class_on_coarse_not_zoomed():
    r = _pinch("")
    assert r["cls"] == ["vz-pinch"]
    r = _run("")                                              # 정밀 포인터 — 표지 없음
    assert r["cls"] == []


def test_pinch_class_drops_when_top_viewport_zoomed():
    # 껍데기(맨 위 창)가 2배 — 칸 iframe 자기 `visualViewport.scale` 은 1 이어도 맨 위 창 값을 읽는다
    r = _pinch("", pre="var own = vv(1); fWin.visualViewport = own; fWin.top = {visualViewport: vv(2)};")
    assert r["cls"] == ["vz-bz"]


def test_pinch_class_follows_viewport_resize_and_media_change():
    r = _pinch("X.a = Object.keys(cls).join(); top.scale = 2; top.fire(); X.b = Object.keys(cls).join();"
               "top.scale = 1; top.fire(); X.c = Object.keys(cls).join();"
               "phone = false; flip('(pointer:coarse)'); X.d = Object.keys(cls).join();",
               pre="var top = vv(1); fWin.top = {visualViewport: top};")
    assert [r["x"][k] for k in "abcd"] == ["vz-pinch", "vz-bz", "vz-pinch", ""]


def test_pinch_free_root_drops_pinch_class_and_mark_pinch_rereads():
    """뿌리에 `vz-free` 가 있으면 `vz-pinch` 를 안 단다(#20420 ②) — 껍데기가 앱 문서 아닌 맨 칸(리포트)일 때 달고, `markPinch` 로 다시 매긴다."""
    r = _pinch("X.a = Object.keys(cls).join(); cls['vz-free'] = 1; wdView.markPinch(); X.b = Object.keys(cls).join();"
               "delete cls['vz-free']; wdView.markPinch(); X.c = Object.keys(cls).join();")
    assert [r["x"][k] for k in "abc"] == ["vz-pinch", "vz-free", "vz-pinch"]


def test_pinch_top_viewport_listener_removed_on_pagehide():
    r = _pinch("X.on = top.L.length; wl.pagehide.forEach(function(f){ f(); }); X.off = top.L.length;",
               pre="var top = vv(1); fWin.top = {visualViewport: top};")
    assert (r["x"]["on"], r["x"]["off"]) == (1, 0)


def test_pinch_top_viewport_listener_back_on_pageshow_persisted():
    """뒤로가기 캐시에서 되살아나면(`pageshow` 의 `persisted`) pagehide 가 뗀 맨 위 창 듣개를 다시 걸고, 얼어 있던 동안 바뀐 확대를
    다시 읽는다. persisted 가 아닌 pageshow 는 아무것도 안 한다."""
    r = _pinch("wl.pagehide.forEach(function(f){ f(); }); top.scale = 2;"
               "wl.pageshow.forEach(function(f){ f({persisted: false}); }); X.a = [top.L.length, Object.keys(cls).join()];"
               "wl.pageshow.forEach(function(f){ f({persisted: true}); }); X.b = [top.L.length, Object.keys(cls).join()];",
               pre="var top = vv(1); fWin.top = {visualViewport: top};")
    assert r["x"]["a"] == [0, "vz-pinch"] and r["x"]["b"] == [1, "vz-bz"]


def test_pinch_zoomed_helper():
    r = _pinch("X.a = wdView.zoomed(); top.scale = 1.5; X.b = wdView.zoomed();",
               pre="var top = vv(1); fWin.top = {visualViewport: top};")
    assert (r["x"]["a"], r["x"]["b"]) == (False, True)


def test_pinch_spread_steps_up_via_bump_and_pill():
    r = _fz_after([115])
    assert r["x"]["n"] == 16 and r["got"]["fz"] == 16
    assert _bodies(r) == ["token=TK&view_fz_phone=16"]


def test_pinch_close_steps_down_and_small_moves_do_nothing():
    assert _fz_after([114, 113])["x"]["n"] == 14                       # 문턱 아래
    assert _fz_after([86])["x"]["n"] == 12                             # 오므리기 — 한 단계 아래


def test_pinch_one_step_per_ratio_then_rebases():
    # 115 에서 한 단계, 그 거리를 새 기준으로 — 132(115*1.15)에서 또 한 단계
    r = _fz_after([115, 120, 132.25])
    assert r["x"]["n"] == 18


def test_pinch_ignored_for_one_three_fingers_and_overlay():
    one = "fire('touchstart', [T(0, 0)]); fire('touchmove', [T(300, 0)]); X.n = wdView.get().fz;"
    three = "fire('touchstart', [T(0, 0), T(100, 0), T(50, 50)]); fire('touchmove', [T(0, 0), T(300, 0), T(50, 50)]); X.n = wdView.get().fz;"
    ovl = "fire('touchstart', [T(0, 0), T(100, 0, true)]); fire('touchmove', [T(0, 0), T(300, 0, true)]); X.n = wdView.get().fz;"
    graph = ovl.replace("true", "'.gk-stage'")                         # 이슈 그림의 무대(#20806)도 제 두 손가락을 쓴다
    for body in (one, three, ovl, graph):
        r = _pinch(body)
        assert r["x"]["n"] == 14 and r["calls"] == [], body


def test_pinch_ended_gesture_does_not_count():
    r = _pinch("fire('touchstart', [T(0, 0), T(100, 0)]); fire('touchend', [T(0, 0)]);"
               "fire('touchmove', [T(0, 0), T(300, 0)]); X.n = wdView.get().fz;")
    assert r["x"]["n"] == 14


def test_pinch_ignored_when_not_vz_pinch():
    # 정밀 포인터(표지 없음)와 확대된 채(`vz-bz`) 모두 세지 않는다
    body = "fire('touchstart', [T(0, 0), T(100, 0)]); fire('touchmove', [T(0, 0), T(300, 0)]); X.n = wdView.get().fz;"
    assert _run(body)["x"]["n"] == 14
    r = _pinch(body, pre="fWin.top = {visualViewport: vv(2)};")
    assert r["x"]["n"] == 14 and r["cls"] == ["vz-bz"]


def test_pinch_uses_talkzoom_step_when_present():
    pre = ("var got = []; fWin.talkZoom = {step: function(d, sh){ got.push([d, sh]); wdView.setFz(wdView.get().fz + (d > 0 ? 2 : -2)); }};")
    r = _fz_after([115, 130], pre=pre)
    assert r["x"]["n"] == 16                                           # 두 번째 움직임(130/115 < 1.15)은 단계가 아니다
    r = _pinch("fire('touchstart', [T(0, 0), T(100, 0)]); fire('touchmove', [T(0, 0), T(115, 0)]); X.got = got;", pre=pre)
    assert r["x"]["got"] == [[1, True]] and r["got"]["fz"] == 16


def test_pinch_vibrates_only_when_value_changed():
    pre = "X.v = 0; Object.defineProperty(globalThis, 'navigator', {value: {vibrate: function(n){ X.v += n; }}, configurable: true});"
    assert _fz_after([115], pre=pre)["x"]["v"] == 10
    # 끝 단계(24)에서 더 벌려도 값이 안 바뀌어 진동이 없다
    r = _run("fire('touchstart', [T(0, 0), T(100, 0)]); fire('touchmove', [T(0, 0), T(115, 0)]);",
             pre=_PRE_TOUCH + pre, attrs={"data-fz-phone": "24"})
    assert r["x"]["v"] == 0 and r["got"]["fz"] == 24


def test_pinch_touch_listeners_are_passive_gesture_not():
    r = _pinch("")
    for t in ("touchstart", "touchmove", "touchend", "touchcancel"):
        assert r["dopt"][t] == [{"passive": True}], t
    assert r["dopt"]["gesturestart"] == [None] and r["dopt"]["gesturechange"] == [None]


def test_pinch_gesture_prevented_only_with_vz_pinch():
    body = "X.a = fire('gesturestart', [T(0, 0)]).hit; X.b = fire('gesturechange', [T(0, 0, true)]).hit;"
    r = _pinch(body)
    assert (r["x"]["a"], r["x"]["b"]) == (True, False)                 # 덮개 안은 제 두 손가락
    assert _run(body)["x"]["a"] is False                               # 표지 없음 — 막지 않는다
    assert _pinch(body, pre="fWin.top = {visualViewport: vv(2)};")["x"]["a"] is False


def test_pinch_never_throws_without_classlist():
    r = _pinch("X.ok = 1;", pre="delete root.classList;")
    assert r["x"]["ok"] == 1


def test_pinch_css_line_in_shell_css():
    assert "html.vz-pinch{touch-action:pan-x pan-y}" in ui.SHELL_CSS
