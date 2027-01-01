"""설정 화면(이슈 #2310 판 2, 시안 판단 14) — 세 칸, 절 이동 칩, 바닥 저장 줄, 「바뀐 칸만 쓴다」.

지키는 것:
- 네 종류 칸이 모두 이름·값·설명 세 칸이고 이름은 `label for` 로 이어진다.
- 절 이동 칩은 화면에 선 카드와 하나씩, 같은 차례로 맞는다.
- `_changed` 가 실리면 그 이름의 칸만 쓴다 — 다른 탭에서 바꾼 값을 덮지 않고 없던 키도 만들지 않는다.
- 바뀐 셈은 원래 값과 견준다(돌려놓으면 빠진다). 비밀값 글자는 HTML 과 저장 줄 어디에도 없다.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_filterbox_js import _HARNESS  # noqa: E402
from test_sessionchat_js import _node  # noqa: E402

SECRET = "https://hooks.example/abcdEFGH1234"


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _spec(kind, **kw):
    return defaults.Spec("x.y", "ui", "가짜 칸", kw.get("help", "설명 글"), kind, kw.get("options", ()), "",
                         defaults._is_one if kind == "bool" else None)     # 판정 칸 — 공장값 줄(#20485)이 bool 은 판정으로 읽는다


def _rows():
    conn = tracker.connect()
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT key, value FROM setting")}
    finally:
        conn.close()


def _seed(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


# ── 칸 ──────────────────────────────────────────────────────────────────────

def test_every_kind_has_name_value_and_help_cells():
    cases = [("select", "a", {"options": (("a", "가"), ("b", "나"))}), ("int", 1, {"options": ((1, "1개"), (2, "2개"))}),
             ("bool", True, {}), ("text", "글", {}), ("secret", SECRET, {})]
    for kind, val, kw in cases:
        html = settings_page._field(_spec(kind, **kw), val)
        assert re.match(r'<div class="field set-row" data-set="x_y"[^>]*><label class="flabel" for="set-x_y">가짜 칸</label>'
                        r'<div class="set-v">', html), kind                  # 맞춤 칸(`data-f*`)은 이름 앞에 선다(#20485)
        v, h = html.split('<div class="set-h">')
        assert re.search(r'<(?:input type="\w+"|select) id="set-x_y" aria-describedby="set-x_y-help" name="x_y"', v), kind
        assert h.startswith('<p class="set-was" hidden></p>') and '<div class="meta" id="set-x_y-help">설명 글</div>' in h, kind


def test_help_cell_stands_even_without_help():
    html = settings_page._field(_spec("text", help=""), "")
    assert '<div class="set-h"><p class="set-was" hidden></p>' in html and 'class="meta" id=' not in html and "aria-describedby" not in html


def test_secret_value_never_reaches_the_page():
    html = settings_page._field(_spec("secret"), SECRET)
    assert SECRET[:-4] not in html
    assert "저장됨 …1234" in html and 'value=""' in html


# ── 절 이동 칩과 저장 줄 ────────────────────────────────────────────────────

def test_jump_chips_match_the_standing_cards_in_order(monkeypatch):
    monkeypatch.setattr(settings_page.mylinks_view, "settings_skipped", lambda token: "")       # 이 기계에서 빠진 플러그인에 안 걸리게
    html = settings_page.render_page("T")
    nav = re.search(r'<div class="set-toc" role="navigation" aria-label="절" data-set-toc>(.*?)</div>', html).group(1)
    hrefs = re.findall(r'<a href="#([^"]+)" data-toc=', nav)
    cards = re.findall(r'<(?:div class="card(?: set-sec(?: tms)?| lkc lk)?"|section class="mset") id="([^"]+)"[^>]*>', html)   # 머지 큐 절(#20168 C10)
    assert hrefs == cards and len(set(hrefs)) == len(hrefs) >= 9
    assert (html.count('<div class="card"') + html.count('<div class="card ')
            + html.count('<section class="mset"')) == len(cards)                      # 이름표 없는 카드가 없다
    assert nav.index('href="#sec-menu"') < nav.index('href="#sec-desk"') < nav.index('href="#sec-g-view"')      # 이슈 #20433
    names = re.findall(r'<a [^>]*><span>([^<]+)</span>', nav)
    # 「보기」는 저장 폼 밖 카드라 「화면·동작」 위에 선다(이슈 #20317 판단 14)
    assert names[:7] == ["내 메뉴", "내 링크", "내 도구 잇기", "데스크톱 창", "보기", "화면·동작", "검색 창에 싣기"] and names[-2:] == ["알림 게이트", "단축키"]
    assert names.index("머지 큐") == names.index("도메인으로 열기") - 1
    assert names.index("PC") == names.index("도메인으로 열기") + 1 and names.index("PC") == names.index("PC 에 붙기") - 1 == names.index("폰 앱") - 2   # 이슈 #20228 K7
    assert names.index("폰 앱") == names.index("폰") - 1                    # 앱으로 이은 폰 카드(이슈 #20594)
    # 「폰」(이슈 #20200 판 2)은 늘 선다 — 알림 게이트 바로 앞. 보임은 폰 판정 CSS 몫이다
    assert names.index("폰") == names.index("알림 게이트") - 1 and names.count("폰") == 1
    assert "chips" not in nav                                           # 셸의 `body>.top+.chips` 는 서브탭 몫이다


def test_save_bar_closes_the_form_and_works_without_script():
    html = settings_page.render_page("T")
    form = html[html.index('action="/settings/save"'):]
    form = form[:form.index("</form>")]
    bar = form[form.index('<div class="set-bar"'):]
    assert form.count('type="submit"') == 1 == bar.count('type="submit"')
    assert bar.count('type="button"') == 2                                  # 되돌리기와 「외 N」 은 제출하지 않는다
    assert '<div class="set-msg" hidden>' in bar                            # 셀 수 없으면(스크립트 없음) 셈 글이 안 선다
    assert 'class="btn ghost set-undo" hidden' in bar
    assert 'name="_changed"' not in html                                    # 스크립트가 제출 직전에 만든다
    assert ui.SETTINGS_CSS in html and f"<script>{ui.SETTINGS_JS}</script>" in html


# ── 바뀐 칸만 쓴다 ──────────────────────────────────────────────────────────

def test_changed_list_writes_only_those_keys():
    """다른 탭이 그새 바꾼 값(launch.model)이 이 화면의 옛 값으로 안 돌아가고, 없던 키가 안 생긴다."""
    _seed(**{"launch.model": "sonnet", "merge.auto": "1"})
    before = _rows()
    form = _f(token="T", _form="settings", _changed="launch_ctx_max", launch_model="opus", launch_ctx_max="50", issue_prio="high")
    assert settings_page.handle_save(form) == (200, "", "/settings?done=1")
    assert _rows() == {**before, "launch.ctx_max": "50", "team.own.launch.ctx_max": "1"}     # 쓴 칸은 내가 고른 칸이다


def test_changed_bool_and_cleared_text():
    _seed(**{"merge.auto": "1", "dispose.on": "1", "issue.tags": "a, b"})
    before = _rows()
    # 풀린 박스와 비운 글은 폼에 안 실린다(parse_qs 가 빈 값을 버린다) — 이름이 목록에 있을 때만 쓴다
    settings_page.handle_save(_f(token="T", _form="settings", _changed="merge_auto,issue_tags"))
    assert _rows() == {**before, "merge.auto": "0", "issue.tags": "", "team.own.merge.auto": "1", "team.own.issue.tags": "1"}


def test_changed_ignores_unknown_names_and_nothing_changed_writes_nothing():
    _seed(**{"merge.auto": "1"})
    before = _rows()
    settings_page.handle_save(_f(token="T", _form="settings", _changed="nope,hk_map,_form,token", hk_map="{}", launch_model="sonnet"))
    settings_page.handle_save(_f(token="T", _form="settings", _changed=",", launch_model="sonnet"))      # 바뀐 것 없이 누른 저장
    assert _rows() == before


def test_changed_still_drops_bad_values_and_needs_the_form_marker():
    _seed(**{"launch.model": "sonnet", "merge.auto": "1"})
    settings_page.handle_save(_f(token="T", _form="settings", _changed="launch_model", launch_model="gpt-9"))
    assert _rows()["launch.model"] == "sonnet"
    # 표식 없는 부분 POST 는 `_changed` 를 안 본다 — 보낸 키만 쓰는 종전 뜻 그대로
    settings_page.handle_save(_f(token="T", _changed="merge_auto", launch_model="opus"))
    assert (_rows()["launch.model"], _rows()["merge.auto"]) == ("opus", "1")


def test_full_form_without_changed_is_as_before():
    _seed(**{"merge.auto": "1", "dispose.on": "1"})
    settings_page.handle_save(_f(token="T", _form="settings", merge_auto="1", launch_model="sonnet"))
    got = _rows()
    assert (got["merge.auto"], got["dispose.on"], got["launch.model"]) == ("1", "0", "sonnet")


# ── web/settings.js ─────────────────────────────────────────────────────────

_MORE = r"""
Object.defineProperty(El.prototype, 'className', {get: function(){ return this.at['class'] || ''; }, set: function(v){ this.at['class'] = v; }});
Object.defineProperty(El.prototype, 'type', {get: function(){ return this.at.type || ''; }, set: function(v){ this.at.type = v; }});
Object.defineProperty(El.prototype, 'name', {get: function(){ return this.at.name || ''; }, set: function(v){ this.at.name = v; }});
Object.defineProperty(El.prototype, 'options', {get: function(){ return this.children; }});
Object.defineProperty(El.prototype, 'classList', {get: function(){ var me = this; me._cl = me._cl || {};
  return {toggle: function(c, on){ me._cl[c] = !!on; }, contains: function(c){ return !!me._cl[c]; }}; }});
Object.defineProperty(El.prototype, 'offsetHeight', {get: function(){ return 100; }});
El.prototype.appendChild = function(c){ this.add(c); return c; };
El.prototype.scrollIntoView = function(o){ W.scrolled.push([this.at.id, o.block]); };
function opt(v, t, sel){ var o = h('option', {value: v}, [t]); o.defaultSelected = o.selected = !!sel; return o; }
function pick(s, v){ s.options.forEach(function(o){ o.selected = o.at.value === v; }); fire('input', s); }
function inp(name, type, v){ var e = h('input', {id: 'set-' + name, name: name, type: type, value: v}); e.defaultValue = v; return e; }
function box(name, on){ var e = inp(name, 'checkbox', '1'); e.checked = e.defaultChecked = on; return e; }
function row(name, label, c){ return h('div', {'class': 'set-row', 'data-set': name}, [h('label', {}, [label]), h('div', {}, [c]),
  h('div', {}, [h('p', {'class': 'set-was', hidden: ''})])]); }
function fire(t, target){ var ev = {target: target}; (W.form.listeners[t] || []).forEach(function(f){ f(ev); }); }
function click(el){ el.listeners.click.forEach(function(f){ f({}); }); }
function shut(e){ return e.hidden ? null : e.textContent; }
function page(){
  W = {scrolled: [], focused: null, on: {}};
  W.ctx = h('select', {id: 'set-ctx', name: 'ctx'}, [opt('30', '30%', true), opt('40', '40%')]);
  W.own = h('select', {id: 'set-own', name: 'own'}, [opt('', '미정'), opt('me', '나')]);       // 고른 표시가 없으면 첫 보기가 기본이다
  W.own.options[0].selected = true;
  W.auto = box('auto', true); W.tags = inp('tags', 'text', ''); W.hook = inp('hook', 'password', '');
  W.bar = h('div', {'class': 'set-bar'}, [
    h('div', {'class': 'set-msg', hidden: ''}, [h('span', {'class': 'set-n'}), h('ul', {'class': 'set-list', hidden: ''}),
      h('button', {'class': 'set-more', hidden: ''}), h('p', {'class': 'set-note', hidden: ''}, ['안내'])]),
    h('button', {'class': 'set-undo', hidden: ''}, ['바꾼 것 되돌리기'])]);
  W.form = h('form', {'class': 'set-form'}, [row('ctx', '컨텍스트 상한', W.ctx), row('own', '처리 주체', W.own), row('auto', '머지 큐 자동 실행', W.auto),
    row('tags', '태그', W.tags), row('hook', '웹훅', W.hook), W.bar]);
  W.form.style = {setProperty: function(k, v){ W.pad = v; }};
  W.form.reset = function(){
    [W.ctx, W.own].forEach(function(s){ var any = s.options.some(function(o){ return o.defaultSelected; });
      s.options.forEach(function(o, i){ o.selected = any ? o.defaultSelected : i === 0; }); });
    W.auto.checked = W.auto.defaultChecked; W.tags.value = ''; W.hook.value = ''; };
  var body = h('body', {}, [W.form]);
  var doc = {querySelector: function(s){ return body.querySelector(s); }, createElement: function(t){ return h(t, {}); }};
  var win = {addEventListener: function(t, f){ W.on[t] = f; }, getComputedStyle: function(){ return {bottom: '52px'}; }};
  W.start = function(){ new Function('window', 'document', SRC)(win, doc); return W; };
  return W;
}
function type(el, v){ el.value = v; fire('input', el); }
function items(){ return W.bar.querySelectorAll('li').filter(function(l){ return !l.hidden; }).map(function(l){ return l.textContent; }); }
function was(el){ return shut(el.closest('[data-set]').querySelector('.set-was')); }
function q(c){ return W.bar.querySelector('.' + c); }
function head(){ return q('set-n').textContent; }
function sent(){ fire('submit', W.form); var e = W.form.querySelectorAll('input').filter(function(x){ return x.name === '_changed'; });
  return [e.length, e[0].value, e[0].type]; }
"""


def _js(scenario):
    return _node(f"var SRC = {json.dumps(ui.SETTINGS_JS)};\n" + _HARNESS + _MORE
                 + "console.log(JSON.stringify((function(){\n" + scenario + "\n})()));")


def test_js_counts_names_both_values_and_reverts():
    got = _js(r"""
      page().start(); var r = {};
      r.idle = [q('set-msg').hidden, head(), q('set-undo').hidden, q('set-note').hidden, W.bar.classList.contains('on')];
      pick(W.ctx, '40');
      r.one = [head(), items(), was(W.ctx), q('set-undo').hidden, q('set-note').hidden, W.bar.classList.contains('on'), W.pad];
      W.auto.checked = false; fire('input', W.auto);
      r.two = [head(), items(), was(W.auto), q('set-more').hidden];
      pick(W.ctx, '30'); W.auto.checked = true; fire('input', W.auto);
      r.back = [head(), items(), was(W.ctx), was(W.auto), q('set-undo').hidden, W.bar.classList.contains('on')];
      return r;
    """)
    assert got["idle"] == [False, "저장 전 없음", True, True, False]
    assert got["one"] == ["저장 전 1건", ["컨텍스트 상한 30% 에서 40% 로"], "저장 전 — 전 값 30%", False, False, True, "188px"]
    assert got["two"] == ["저장 전 2건", ["컨텍스트 상한 30% 에서 40% 로", "머지 큐 자동 실행 켬에서 끔으로"], "저장 전 — 전 값 켬", True]
    assert got["back"] == ["저장 전 없음", [], None, None, True, False]


def test_js_text_empty_value_secret_and_default_first_option():
    got = _js(r"""
      page().start(); var r = {};
      type(W.tags, '  '); r.blank = head();                             // 서버가 앞뒤 빈칸을 떼니 빈칸만 친 것은 그대로다
      type(W.tags, 'a, b'); type(W.hook, 'https://hooks.example/SECRET'); pick(W.own, 'me');
      click(q('set-more'));
      r.items = items(); r.was = [was(W.own), was(W.tags), was(W.hook)];
      r.leak = W.form.textContent.indexOf('SECRET');
      return r;
    """)
    assert got["blank"] == "저장 전 없음"
    assert got["items"] == ["처리 주체 미정에서 나로", "태그 빈 값에서 a, b 로", "웹훅 새 값"]
    assert got["was"] == ["저장 전 — 전 값 미정", "저장 전 — 전 값 빈 값", "저장 전 — 새 값을 넣었다"]
    assert got["leak"] == -1


def test_js_item_keeps_the_new_value_apart_so_the_old_one_can_shrink_first():
    """좁은 폭에서 전 값만 남고 새 값이 잘리던 것 — 전 값과 새 값이 딴 칸이고, 긴 전 값만 먼저 준다."""
    got = _js(r"""
      page().start(); W.tags.defaultValue = W.tags.value = '아주 긴 지금 값이다'; type(W.tags, '더 긴 새 값으로 바꿨다'); pick(W.own, 'me');
      return W.bar.querySelectorAll('li').map(function(l){ return l.children[0].children.map(function(s){ return [s.className, s.textContent]; }); });
    """)
    assert got == [[["set-to-n", "처리 주체"], ["set-to-a", " 미정"], ["set-to-m", "에서 "], ["set-to-b", "나로"]],
                   [["set-to-n", "태그"], ["set-to-a set-long", " 아주 긴 지금 값이다"], ["set-to-m", "에서 "], ["set-to-b", "더 긴 새 값으로 바꿨다로"]]]
    shrink = {k: int(re.search(re.escape(k) + r"\{[^}]*flex-shrink:(\d+)", ui.SETTINGS_CSS).group(1))
              for k in (".set-to-a.set-long", ".set-to-n.set-long", ".set-to-b")}
    assert shrink[".set-to-a.set-long"] >= 1000 * shrink[".set-to-n.set-long"] >= 1000000 * shrink[".set-to-b"]


def test_js_three_or_more_fold_and_item_goes_to_its_field():
    got = _js(r"""
      page().start(); var r = {}, m = q('set-more');
      pick(W.ctx, '40'); pick(W.own, 'me'); type(W.tags, 'a'); type(W.hook, 'x');
      r.fold = [head(), items().length, shut(m), m.getAttribute('aria-expanded')];
      click(m); r.open = [items().length, shut(m), m.getAttribute('aria-expanded')];
      type(W.hook, 'xy'); r.stay = items().length;                       // 펼친 채 더 쳐도 안 접힌다
      click(m); r.shut = items().length;
      W.scrolled = [];
      click(W.bar.querySelectorAll('li')[1].children[0]);
      r.go = [W.scrolled, W.focused === W.own];
      return r;
    """)
    assert got["fold"] == ["저장 전 4건", 2, "외 2", "false"]
    assert got["open"] == [4, "접기", "true"]
    assert (got["stay"], got["shut"]) == (4, 2)
    assert got["go"] == [[["set-own", "center"]], True]


def test_js_undo_submit_names_and_pageshow():
    got = _js(r"""
      page().start(); var r = {};
      r.none = sent();                                                    // 빈 글은 폼에서 사라져 전체 저장이 된다 — 쉼표 하나를 싣는다
      pick(W.ctx, '40'); W.auto.checked = false; fire('input', W.auto); type(W.tags, 'a');
      r.three = sent();
      click(q('set-undo'));
      r.undo = [head(), W.ctx.options[0].selected, W.auto.checked, W.tags.value, W.focused === W.bar];
      r.after = sent();
      W.tags.value = '되살린 글'; W.on.pageshow({});                        // 뒤로 가기가 되살린 값
      r.back = [head(), items()];
      return r;
    """)
    assert got["none"] == [1, ",", "hidden"]
    assert got["three"] == [1, "ctx,auto,tags", "hidden"]
    assert got["undo"] == ["저장 전 없음", True, True, "", True]
    assert got["after"] == [1, ",", "hidden"]
    assert got["back"] == ["저장 전 1건", ["태그 빈 값에서 되살린 글로"]]


def test_js_keeps_the_edited_field_above_the_bar_only_while_it_sticks():
    got = _js(r"""
      page().start(); var r = {};
      type(W.tags, 'a'); r.on = W.scrolled.slice();
      var li = W.bar.querySelector('li'); W.scrolled = [];
      fire('change', W.tags);                                             // 칸을 떠나는 누름 중에 난다 — 굴리거나 항목을 갈면 그 누름이 빗나간다
      r.blur = [W.scrolled.length, W.bar.querySelector('li') === li];
      type(W.tags, ''); r.off = W.scrolled;
      return r;
    """)
    assert got == {"on": [["set-tags", "nearest"]], "blur": [0, True], "off": []}
