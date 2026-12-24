"""폰 메뉴 시트 「이어 가는 대화」(이슈 #2348 판 1, 판단 49) — 계약 문자열과 node 위 가짜 DOM 동작.

조각(`/sessions/talk?top=3`)은 서버가 그린다(tests/test_talklist_page.py). 여기서는 시트 쪽만 본다:
절 자리(`data-talktop`)가 어디에 서는가(내 메뉴 시트는 「최근·대화」 탭, 전 화면 시트는 「최근」 바로 뒤) · 팀 모드에서는 안 그리는가 ·
그릴 때 캐시를 바로 그리고 다시 받아 갈아 끼우는가 · 닫힌 뒤 늦게 온 응답은 버리는가 · 실패하면 끝 줄만 남는가.
"""
import json
import re
import shutil
import subprocess

import pytest

import talklist
import ui

JS = ui.SHEET_JS


# ── 계약 문자열 ──

def test_talk_slot_follows_recent_in_menu_html():
    m = re.search(r"function menuHtml\(from\)\{.*?\n  \}\n", JS, re.S)   # 길게 누른 하단 탭 칸 주소(이슈 #20485 판단 28)
    assert m, "menuHtml 을 못 찾았다"
    body = m.group(0)
    assert "if (MINE) return mineHtml(from);" in body                                  # 내 메뉴 시트는 제 그리기가 따로 있다(이슈 #20677)
    assert body.index("recentHtml()") < body.index("talkHtml()") < body.index("ssect\">빠른 이동")
    assert "data-talktop" in JS


def test_talk_slot_follows_recent_in_all_screens_sheet():
    assert "recentHtml() + talkHtml()" in re.search(r"function allHtml\(\)\{.*?\n  \}\n", JS, re.S).group(0)


def test_talk_source_and_cache_key():
    assert "/sessions/talk?top=3" in JS
    assert "talk:top" in JS and "sessionStorage" in JS
    assert "window.WD_BASE" in JS                      # 받는 주소는 접두를 붙인다


def test_labels_match_server_fragment():
    assert "이어 가는 대화" in JS
    assert talklist.ALL_LABEL == "이슈에서 모두 보기" and talklist.ALL_LABEL in JS      # 끝 줄은 이슈 목록으로(#2417 판단 26)
    assert "대화 모두 보기" not in JS


def test_team_mode_is_gated_off_by_the_html_team_mark():
    assert "var TEAMMODE = document.documentElement.classList.contains('team')" in JS
    assert re.search(r"function talkHtml\(\)\{\s*if \(TEAMMODE\) return '';", JS)


def test_talk_icons_are_in_the_subset():
    have = set(open("assets/msr-icons.txt", encoding="utf-8").read().split())
    assert {"forum", "chevron_right"} <= have


def test_row_press_height_comes_from_the_shared_rule():
    css = ui.CSS
    assert ".stalk{" in css
    assert re.search(r"\.tl-row\{[^}]*min-height:44px", css)
    assert re.search(r"@media \(pointer:fine\)\{\.tl-row[^}]*min-height:32px", css)


# ── node 위 가짜 DOM ──

HARNESS = r"""
var caps = {}, store = {}, fetches = [], pending = [];
function CL(init){ var s = {}; (init||[]).forEach(function(c){ s[c] = 1; });
  return { add: function(){ [].slice.call(arguments).forEach(function(c){ s[c] = 1; }); },
           remove: function(){ [].slice.call(arguments).forEach(function(c){ delete s[c]; }); },
           contains: function(c){ return !!s[c]; }, toggle: function(c, on){ if (on) s[c] = 1; else delete s[c]; } }; }
var talkNode = null, html = '', stage = null;
/* 절 자리 — 글에 `data-talktop` 이 있으면 그 상자 하나를 흉내 낸다(`data-flat` 은 접지 않는 자리, 내 메뉴 시트의 탭) */
function talkIn(v){ var m = /data-talktop([^>]*)>([\s\S]*?)<\/div>/.exec(v);
  talkNode = m ? { innerHTML: m[2], hasAttribute: function(a){ return m[1].indexOf(a) >= 0; }, querySelectorAll: function(){ return []; }, querySelector: function(){ return null; } } : null; }
/* 내 메뉴 시트의 위쪽 칸(`.smstage`) — 탭을 바꾸면 이 안만 갈린다 */
function Stage(){ var h = ''; var s = { setAttribute: function(){}, scrollTop: 0, querySelectorAll: function(){ return []; },
    querySelector: function(sel){ return sel === '[data-talktop]' ? talkNode : null; } };
  Object.defineProperty(s, 'innerHTML', { get: function(){ return h; }, set: function(v){ h = v; talkIn(v); } }); return s; }
var sheet = { classList: CL(), style: {}, offsetHeight: 400, scrollHeight: 400,
  setAttribute: function(){}, querySelectorAll: function(){ return []; },
  getAttribute: function(a){  /* 서버가 접두를 붙여 내린다(ui.TALK_ALL_HREF) */
    return a === 'data-talk-all' ? ((typeof window !== 'undefined' && window.WD_BASE) || '') + '/issues' : null; },
  querySelector: function(sel){ return sel === '[data-talktop]' ? talkNode : sel === '.smstage' ? stage : null; } };
Object.defineProperty(sheet, 'innerHTML', {
  get: function(){ return html; },
  set: function(v){ html = v; stage = v.indexOf('class="smstage"') >= 0 ? Stage() : null; talkIn(v); } });
var scrim = { classList: CL(), style: {}, addEventListener: function(){} };
var drawer = { children: [], classList: CL(), querySelector: function(){ return null; } };
function A(href, on){ return { getAttribute: function(a){ return a === 'href' ? href : null; }, childNodes: [],
  querySelector: function(){ return null; }, classList: CL(on ? ['on'] : []), tagName: 'A' }; }
var NAV = (typeof NAVLINKS === 'undefined' ? [] : NAVLINKS).map(function(x){ return A(x[0], x[1]); });
var navEl = { querySelectorAll: function(){ return NAV; },
  querySelector: function(){ return NAV.filter(function(a){ return a.classList.contains('on'); })[0] || null; } };
var htmlEl = { classList: CL(MODE) };
var bodyEl = { classList: CL() };
var document = { documentElement: htmlEl, body: bodyEl,
  querySelector: function(s){ return { 'aside.drawer': drawer, 'body > nav': navEl, '.sheet': sheet, '.sheetscrim': scrim }[s] || null; },
  getElementById: function(){ return null; },
  addEventListener: function(t, f, c){ (caps[t] = caps[t] || []).push(f); } };
var window = { matchMedia: function(){ return { matches: true }; }, WD_BASE: BASE, esqSwipe: null,
  addEventListener: function(){} };
var sessionStorage = { getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = v; } };
function fetchFn(url){
  fetches.push(url);
  return new Promise(function(res, rej){ pending.push({ res: res, rej: rej }); });
}
var location = { pathname: '/', search: '' }, localStorage = { getItem: function(){ return null; } };
new Function('window', 'document', 'sessionStorage', 'fetch', 'navigator', 'requestAnimationFrame', 'location', 'localStorage', SRC)(
  window, document, sessionStorage, fetchFn, {}, function(){}, location, localStorage);
function openMenuByTap(){
  var ev = { target: { closest: function(s){ return /nmenu/.test(s) ? {} : null; } },
             preventDefault: function(){}, stopPropagation: function(){} };
  (caps.click || []).forEach(function(f){ f(ev); });
}
/* 내 메뉴 시트의 탭 하나를 누른다 */
function tapTab(name){
  var b = { getAttribute: function(a){ return a === 'data-smtab' ? name : null; } };
  var ev = { target: { closest: function(s){ return s === '.sheet [data-smtab]' ? b : null; } }, preventDefault: function(){}, stopPropagation: function(){} };
  (caps.click || []).forEach(function(f){ f(ev); });
}
function tapActiveTab(){
  var tab = NAV.filter(function(a){ return a.classList.contains('on'); })[0];
  var ev = { target: { closest: function(s){ return /nav a\[href\]/.test(s) ? tab : null; } },
             preventDefault: function(){}, stopPropagation: function(){} };
  (caps.click || []).forEach(function(f){ f(ev); });
}
function clickData(re){
  var ev = { target: { closest: function(s){ return re.test(s) ? {} : null; } },
             preventDefault: function(){}, stopPropagation: function(){} };
  (caps.click || []).forEach(function(f){ f(ev); });
}
function closeByHandle(){
  var ev = { target: { closest: function(s){ return /sclose|data-close/.test(s) ? {} : null; } },
             preventDefault: function(){}, stopPropagation: function(){} };
  (caps.click || []).forEach(function(f){ f(ev); });
}
function ok(text){ return { ok: true, text: function(){ return Promise.resolve(text); } }; }
function tick(){ return new Promise(function(r){ setTimeout(r, 0); }); }
"""

FRAG = '<a class="tl-row tl-g-wait" href="/issues/101/talk#s-ab"><span class="tl-t">#101 일</span></a>' \
       '<a class="tl-row tl-all" href="/issues"><span class="tl-t">이슈에서 모두 보기</span></a>'


def _node(body, mode, base="", nav=()):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sheet.js 동작 검사를 건너뛴다")
    js = (f"var SRC = {json.dumps(JS)}, MODE = {json.dumps(mode)}, BASE = {json.dumps(base)}, NAVLINKS = {json.dumps(list(nav))};\n"
          + HARNESS + "(async function(){\n" + body + "\n})().then(function(r){ console.log(JSON.stringify(r)); });")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_mine_opens_with_slot_then_fetches_and_swaps():
    got = _node(f"""
      openMenuByTap();
      var before = [html.indexOf('data-talktop') >= 0, fetches.length];
      tapTab('talk');
      var first = stage.innerHTML, f0 = fetches.slice();
      pending[0].res(ok({json.dumps(FRAG)})); await tick(); await tick();
      return {{before: before, slot: first.indexOf('data-talktop') >= 0, head: first.indexOf('이어 가는 대화') >= 0,
               onlyAll: first.indexOf('tl-all') >= 0 && first.indexOf('tl-g-wait') < 0,
               fetches: f0, swapped: talkNode.innerHTML.indexOf('tl-g-wait') >= 0, cached: store['talk:top'] === {json.dumps(FRAG)}}};
    """, ["mine"], base="/wd")
    # 열기만 해서는 자리도 받기도 없다 — 「최근·대화」 탭을 눌러야 선다(이슈 #20677)
    assert got == {"before": [False, 0], "slot": True, "head": True, "onlyAll": True, "fetches": ["/wd/sessions/talk?top=3"],
                   "swapped": True, "cached": True}


def test_cached_fragment_paints_first():
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG)};
      openMenuByTap(); tapTab('talk');
      return {{painted: stage.innerHTML.indexOf('tl-g-wait') >= 0, fetched: fetches.length}};
    """, ["mine"])
    assert got == {"painted": True, "fetched": 1}


def test_late_response_is_dropped_when_sheet_closed():
    got = _node(f"""
      openMenuByTap(); tapTab('talk');
      closeByHandle();
      var closed = !sheet.classList.contains('on');
      pending[0].res(ok({json.dumps(FRAG)})); await tick(); await tick();
      return {{closed: closed, swapped: talkNode.innerHTML.indexOf('tl-g-wait') >= 0}};
    """, ["mine"])
    assert got == {"closed": True, "swapped": False}


def test_failure_leaves_only_the_all_link():
    got = _node("""
      store['talk:top'] = '<a class="tl-row tl-g-wait">옛 줄</a><a class="tl-row tl-all">x</a>';
      openMenuByTap(); tapTab('talk');
      pending[0].rej(new Error('net')); await tick(); await tick();
      var n = talkNode.innerHTML;
      return {only: n.indexOf('옛 줄') < 0 && n.indexOf('tl-all') >= 0 && n.indexOf('이슈에서 모두 보기') >= 0,
              href: /href="([^"]*)"/.exec(n)[1]};
    """, ["mine"], base="/wd")
    assert got == {"only": True, "href": "/wd/issues"}


def test_non_ok_response_counts_as_failure():
    got = _node("""
      openMenuByTap(); tapTab('talk');
      pending[0].res({ ok: false, status: 500, text: function(){ return Promise.resolve('x'); } });
      await tick(); await tick();
      return {all: talkNode.innerHTML.indexOf('tl-all') >= 0, cached: 'talk:top' in store};
    """, ["mine"])
    assert got == {"all": True, "cached": False}


def test_team_mode_draws_nothing_and_fetches_nothing():
    got = _node("""
      openMenuByTap();
      return {opened: sheet.classList.contains('on'), slot: html.indexOf('data-talktop') >= 0,
              head: html.indexOf('이어 가는 대화') >= 0, fetched: fetches.length};
    """, ["team"])
    assert got == {"opened": True, "slot": False, "head": False, "fetched": 0}


# ── 한 줄만 보이고 나머지는 「n개 더」로 접는다(이슈 #20485 4-3) — 전 화면 시트의 것이다. 내 메뉴 시트는 제 탭이 있어 다 편다(이슈 #20677) ──

ALL = "tapActiveTab(); clickData(/data-all/);"          # 그룹 시트 → 「전 화면」
ALLNAV = [["/g", True]]


def test_mine_tab_shows_every_talk_row_unfolded():
    """탭은 대화만의 자리라 접지 않는다 — 캐시로 그린 때와 새 답으로 갈아 끼운 때가 같다."""
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG4)};
      openMenuByTap(); tapTab('talk');
      var a = talkNode.innerHTML;
      pending[0].res(ok(a)); await tick(); await tick();
      return {{rows: a.split('<a ').length - 1, cached: /hidden|data-talk-more/.test(a), fresh: /hidden|data-talk-more/.test(talkNode.innerHTML)}};
    """, ["mine"])
    assert got == {"rows": 5, "cached": False, "fresh": False}


FRAG4 = ('<a class="tl-row tl-g-wait" href="/issues/1/talk">#1 첫째</a>'
         '<a class="tl-row tl-g-work" href="/issues/2/talk">#2 둘째</a>'
         '<a class="tl-row tl-g-ended" href="/issues/3/talk">#3 셋째</a>'
         '<a class="tl-row tl-g-ended" href="/issues/4/talk">#4 넷째</a>'
         '<a class="tl-row tl-all" href="/issues">이슈에서 모두 보기</a>')


def test_only_the_first_talk_row_shows_and_the_rest_fold_with_the_all_link():
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG4)};
      {ALL}
      var n = talkNode.innerHTML;
      var rows = n.split('<a ').slice(1);
      return {{n: rows.length, shown: rows.filter(function(r){{ return !/^hidden /.test(r); }}).map(function(r){{ return /#\\d|모두 보기/.exec(r)[0]; }}),
              more: /data-talk-more[^>]*aria-expanded="false"[\\s\\S]*?3개 더/.test(n), firstThenButton: n.indexOf('#1 첫째') < n.indexOf('data-talk-more'),
              allFolded: /tl-all[^>]*hidden|hidden[^>]*tl-all/.test(n),
              classes: rows.map(function(r){{ return (/^[^>]*class="([^"]*)"/.exec(r) || [,''])[1]; }})}};
    """, [], nav=ALLNAV)
    assert got["shown"] == ["#1"] and got["n"] == 5 and got["more"] is True and got["firstThenButton"] is True and got["allFolded"] is True
    # 접은 줄은 원래 클래스(`tl-g-*`·`tl-all`)를 그대로 지닌다 — `tl-rest` 를 클래스 목록 안에 더한다(실측: 목록을 닫아 뒤 클래스가 속성으로 새던 결함)
    assert got["classes"] == ["tl-row tl-g-wait", "tl-row tl-rest tl-g-work", "tl-row tl-rest tl-g-ended", "tl-row tl-rest tl-g-ended", "tl-row tl-rest tl-all"]


def test_a_single_talk_row_has_nothing_to_fold():
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG)};
      {ALL}
      var n = talkNode.innerHTML;
      return {{fold: n.indexOf('data-talk-more') >= 0, hidden: n.indexOf(' hidden') >= 0, all: n.indexOf('tl-all') >= 0}};
    """, [], nav=ALLNAV)
    assert got == {"fold": False, "hidden": False, "all": True}


def test_the_more_button_opens_and_closes_the_folded_rows():
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG4)};
      {ALL}
      var rest = [{{hidden: true}}, {{hidden: true}}, {{hidden: true}}, {{hidden: true}}], attrs = {{'aria-expanded': 'false', 'data-more': '3개 더'}}, label = {{textContent: '3개 더'}};
      var btn = {{ getAttribute: function(a){{ return attrs[a]; }}, setAttribute: function(a, v){{ attrs[a] = v; }},
                  querySelector: function(){{ return label; }},
                  closest: function(){{ return {{ querySelectorAll: function(){{ return rest; }} }}; }} }};
      var ev = {{ target: {{ closest: function(s){{ return /data-talk-more/.test(s) ? btn : null; }} }}, preventDefault: function(){{}}, stopPropagation: function(){{}} }};
      (caps.click || []).forEach(function(f){{ f(ev); }});
      var open = {{hidden: rest.map(function(r){{ return r.hidden; }}), exp: attrs['aria-expanded'], label: label.textContent}};
      (caps.click || []).forEach(function(f){{ f(ev); }});
      return {{open: open, shut: rest.map(function(r){{ return r.hidden; }}), exp2: attrs['aria-expanded'], label2: label.textContent}};
    """, [], nav=ALLNAV)
    assert got["open"] == {"hidden": [False] * 4, "exp": "true", "label": "접기"}
    assert got["shut"] == [True] * 4 and got["exp2"] == "false" and got["label2"] == "3개 더"


def test_a_new_answer_does_not_fold_rows_a_person_opened():
    got = _node(f"""
      store['talk:top'] = {json.dumps(FRAG4)};
      {ALL}
      var before = talkNode.innerHTML.indexOf(' hidden') >= 0;
      talkNode.querySelector = function(){{ return {{}}; }};                 // 펼침 단추(aria-expanded=true)가 있다
      pending[0].res(ok({json.dumps(FRAG4)})); await tick(); await tick();
      return {{before: before, after: talkNode.innerHTML.indexOf(' hidden') >= 0, label: talkNode.innerHTML.indexOf('접기') >= 0}};
    """, [], nav=ALLNAV)
    assert got == {"before": True, "after": False, "label": True}


def test_fold_css_hides_folded_rows_and_keeps_the_press_height():
    css = ui.CSS
    assert ".tl-row[hidden]{display:none}" in css
    assert 'class="tl-more tl-fold"' in JS                          # 누르는 자리 높이(터치 44px·마우스 32px)는 `.tl-more` 의 것이다
    assert re.search(r"\.tl-more\{[^}]*min-height:44px", css) and re.search(r"@media \(pointer:fine\)\{[^}]*\.tl-more[^}]*min-height:32px", css)


# ── 시트 종류별 자리: 메뉴 시트(내 메뉴 접힘)·전 화면 시트에는 서고, 그룹 시트·팀에는 안 선다 ──

def test_all_screens_sheet_has_the_slot_and_fetches():
    """개인 기본 메뉴의 전 화면 시트(그룹 시트의 「전 화면」 단추) — 「최근」 바로 뒤에 서고 받기도 돈다."""
    got = _node("""
      store['talk:top'] = '<a class="tl-row tl-g-wait">캐시</a><a class="tl-row tl-all">x</a>';
      tapActiveTab();                               // 그룹 시트(절 없음)
      var groupFetches = fetches.length;
      clickData(/data-all/);                        // 「전 화면」 단추 → allHtml
      return {groupFetches: groupFetches, title: html.indexOf('전 화면') >= 0, slot: html.indexOf('data-talktop') >= 0,
              head: html.indexOf('이어 가는 대화') >= 0, painted: html.indexOf('캐시') >= 0, fetched: fetches.length};
    """, [], nav=[["/g", True]])
    assert got["groupFetches"] == 0 and got["title"] is True
    assert got["slot"] is True and got["head"] is True and got["painted"] is True and got["fetched"] == 1


def test_group_sheet_has_no_talk_slot():
    got = _node("""
      tapActiveTab();
      return {group: html.indexOf('data-peek') >= 0 || html.indexOf('sgbar') >= 0,
              slot: html.indexOf('data-talktop') >= 0, head: html.indexOf('이어 가는 대화') >= 0, fetched: fetches.length};
    """, [], nav=[["/g", True]])
    assert got == {"group": True, "slot": False, "head": False, "fetched": 0}


def test_slot_precedes_the_quick_line_in_both_sheets():
    js_all = re.search(r"function allHtml\(\)\{.*?\n  \}\n", JS, re.S).group(0)
    assert "recentHtml() + talkHtml()" in js_all
    js_group = re.search(r"function groupHtml\(gpath\)\{.*?\n  \}\n", JS, re.S).group(0)
    assert "talkHtml" not in js_group


# ── 걸음 — 상세 시트 속이 한 단계 더 들어간다(이슈 #20124, `esqSheet.step`) ──

# 브라우저 기록 흉내 — 물러서기는 늦게 오고(popstate), 몇 칸을 물러서도 popstate 는 하나다
HIST = r"""
var H = {list: [null], at: 0, pops: 0, calls: []}, wl = {};
var history = {get state(){ return H.list[H.at]; },
  pushState: function(s){ H.list = H.list.slice(0, H.at + 1).concat([s]); H.at++; },
  back: function(){ H.calls.push('back'); move(-1); }, go: function(n){ H.calls.push(n); move(n); }};
function move(n){ setTimeout(function(){ H.at = Math.max(0, H.at + n); H.pops++; (wl.popstate || []).forEach(function(f){ f({state: history.state}); }); }, 0); }
"""
STEPS = r"""
var E = window.esqSheet, log = [];
function on(){ return sheet.classList.contains('on'); }
function open(x){ E.open('<p>' + (x || 'a') + '</p>', {onClose: function(how){ log.push(['close', x || 'a', how === undefined ? null : how]); }}); }
function step(x){ return E.step(function(){ log.push(['back', x]); }); }
async function settle(){ for (var i = 0; i < 4; i++) await tick(); }
async function back(){ history.back(); await settle(); }
async function shut(how){ E.close(how); await settle(); }
"""


def _hist(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sheet.js 동작 검사를 건너뛴다")
    # 위 대역의 창과 부르는 줄에 기록을 더한다
    h = HARNESS.replace("addEventListener: function(){} };\nvar sessionStorage",
                        "addEventListener: function(t, f){ (wl[t] = wl[t] || []).push(f); } };\nvar sessionStorage")
    h = h.replace("'localStorage', SRC)(", "'localStorage', 'history', SRC)(").replace("location, localStorage);", "location, localStorage, history);")
    assert "'history', SRC" in h and "wl[t]" in h and "localStorage, history);" in h
    js = (f"var SRC = {json.dumps(JS)}, MODE = [], BASE = '', NAVLINKS = [['/g', true]];\n" + HIST + h + STEPS
          + "(async function(){\n" + body + "\n})().then(function(r){ console.log(JSON.stringify(r)); });")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_back_takes_one_step_then_closes():
    got = _hist("""
      open(); var s = step('list'), n = H.at;
      await back(); var a = [on(), H.at, log.slice()];
      await back();
      return {s: s, n: n, a: a, b: [on(), H.at, log]};
    """)
    assert got == {"s": True, "n": 2, "a": [True, 1, [["back", "list"]]], "b": [False, 0, [["back", "list"], ["close", "a", "pop"]]]}


def test_close_from_a_step_leaves_no_history_entry():
    """× 는 쌓은 칸까지 한 번에 걷고 그 popstate 하나를 삼킨다 — 다음 시트와 다음 뒤로 가기가 제대로 돈다."""
    got = _hist("""
      open(); step('x'); await shut();
      var a = [on(), H.at, H.pops, H.calls.slice(), log.slice()];
      open('b'); var n = H.at; await back();
      return {a: a, n: n, b: [on(), H.at, log.slice(1)]};
    """)
    assert got == {"a": [False, 0, 1, [-2], [["close", "a", None]]], "n": 1, "b": [False, 0, [["close", "b", "pop"]]]}


def test_step_again_after_back_and_close():
    got = _hist("""
      open(); step('1'); await back(); step('2'); var n = H.at; await shut();
      return [n, on(), H.at, log];
    """)
    assert got == [2, False, 0, [["back", "1"], ["close", "a", None]]]


def test_two_steps_taken_back_at_once_restore_the_lower_one():
    got = _hist("""
      open(); step('1'); step('2'); history.go(-2); await settle(); var a = [on(), H.at, log.slice()];
      await shut();
      return [a, on(), H.at];
    """)
    assert got == [[True, 1, [["back", "1"]]], False, 0]


def test_forward_onto_a_step_already_taken_back_is_undone():
    """되돌린 걸음의 칸으로 브라우저 「앞으로」를 눌러도 시트 속은 그대로다 — 제 칸으로 물러서고 그 popstate 를 삼킨다. 닫으면 남는 칸이 없다."""
    got = _hist("""
      open(); step('x'); await back(); history.go(1); await settle(); var a = [on(), H.at, log.slice()];
      await shut();
      return [a, on(), H.at];
    """)
    assert got == [[True, 1, [["back", "x"]]], False, 0]


def test_another_entry_above_a_step_does_not_count_as_a_step():
    """시트 위에 선 검색 창(`{sw:1}`)의 칸이 걷힌 뒤로 가기는 걸음이 아니다."""
    got = _hist("""
      open(); step('x'); history.pushState({sw: 1}, ''); await back(); var a = [on(), H.at, log.length];
      await back();
      return [a, on(), H.at, log];
    """)
    assert got == [[True, 2, 0], True, 1, [["back", "x"]]]


def test_leaving_by_an_action_inside_a_step_keeps_the_entries_as_stale():
    """시트 안 동작으로 닫히면('act') 칸을 남긴다 — 화면에 남아 뒤로 가면 쌓은 수만큼 마저 간다."""
    got = _hist("""
      history.pushState({page: 1}, ''); open(); step('x'); await shut('act'); var a = [on(), H.at];
      await back();
      return {a: a, at: H.at, calls: H.calls};
    """)
    assert got == {"a": [False, 3], "at": 0, "calls": ["back", -2]}


def test_next_sheet_reuses_the_stale_entries_and_one_back_closes_it():
    got = _hist("""
      open(); step('x'); await shut('act'); open('b'); var n = H.at; await back();
      var a = [on(), H.at, log.slice(1)];
      open('c'); step('y'); E.open('<p>d</p>', {}); await shut();            // 열린 시트를 갈아 끼웠다
      return {n: n, a: a, b: [on(), H.at]};
    """)
    assert got == {"n": 2, "a": [False, 0, [["close", "b", None]]], "b": [False, 0]}


def test_sheets_without_steps_keep_the_old_history():
    """걸음을 안 쓰는 시트 — 칸 하나(`{esqSheet:1}`)를 쌓고 `history.back()` 한 번으로 걷는다. 닫힌 시트에는 걸음이 없다."""
    got = _hist("""
      var no = step('x');
      open(); var st = history.state; await shut(); var a = [on(), H.at, H.calls.slice()];
      open(); await back(); var b = [on(), H.at, log.slice(1)];
      open(); await shut('act'); var kept = H.at; open('b'); var again = H.at; await shut();
      return {no: no, st: st, a: a, b: b, kept: kept, again: again, end: H.at};
    """)
    assert got == {"no": False, "st": {"esqSheet": 1}, "a": [False, 0, ["back"]], "b": [False, 0, [["close", "a", "pop"]]],
                   "kept": 1, "again": 1, "end": 0}
