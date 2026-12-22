"""설정 칸 줄 갈아 끼우기(`web/setrow.js`, 이슈 #20509) — 모든 관제소에 실리는 `window.wdSetRow`. 팀 줄 스크립트
(`web/teamset.js`)는 이것을 쓰므로 그 앞에 실린다. 줄을 실제로 갈아 끼우는 것은 사본 콘솔(`tests/live/teamset-20575.py`)에서 본다."""
import json

import ui
from test_sessionchat_js import _node
from test_settings_team import _page, conn, team  # noqa: F401 — 팀 고정물


def _fn(expr):
    """`wdSetRow` 를 `S` 로 두고 식 하나를 돌린다 — 설정 화면이 아닌 문서라 듣개를 달 자리가 없다(달면 대역에 없어 터진다)."""
    return _node("var window = {}, document = {querySelector: function(){ return null; }};\n" + ui.SETROW_JS
                 + f"\nvar S = window.wdSetRow;\nconsole.log(JSON.stringify({expr}));")


def test_outside_the_settings_page_only_the_pure_functions_stand():
    assert _fn("[Object.keys(S).sort(), S.taking]") == [["carry", "ctlOf", "dirty", "taking", "valOf"], False]


def test_swapped_row_keeps_only_what_the_user_edited():
    """되돌린 뒤의 줄 — 안 고친 칸이 앞 팀 값을 「저장 전」으로 물려받으면 저장 줄이 거짓으로 선다."""
    sel = "{{type:'select-one', value:'{v}', options:[{{selected:{a}, defaultSelected:{b}}}, {{selected:{b2}, defaultSelected:false}}]}}"
    same, edited = sel.format(v="sonnet", a="true", b="true", b2="false"), sel.format(v="opus", a="false", b="true", b2="true")
    run = "(function(o, c){{ S.carry(o, c); return c.{k}; }})({o}, {c})"
    new = "{type:'select-one', value:'new'}"
    assert _fn("[" + ", ".join([
        run.format(k="value", o=same, c=new), run.format(k="value", o=edited, c=new),
        run.format(k="value", o="{type:'number', value:'35', defaultValue:'35'}", c="{type:'number', value:'70'}"),
        run.format(k="value", o="{type:'number', value:'36', defaultValue:'35'}", c="{type:'number', value:'70'}"),
        run.format(k="checked", o="{type:'checkbox', checked:true, defaultChecked:true}", c="{type:'checkbox', checked:false}"),
        run.format(k="checked", o="{type:'checkbox', checked:true, defaultChecked:false}", c="{type:'checkbox', checked:false}")]) + "]") == [
        "new", "opus", "70", "36", False, True]


def _dirty(*controls):
    """컨트롤마다 그것 하나를 든 칸 줄의 `dirty`. `null` 은 컨트롤이 없는(잠긴) 줄이다."""
    fake = """function row(c){
      if(c){c.hasAttribute = function(n){ return n === 'data-view-key' && !!c.live; };}
      return {querySelector: function(s){ return c && s === (c.options ? '.set-v select' : '.set-v input') ? c : null; }};
    }"""
    return _fn(f"(function(){{ {fake} return [{', '.join(controls)}].map(function(c){{ return S.dirty(row(c)); }}); }})()")


def test_dirty_checkbox_compares_with_what_the_server_drew():
    box = "{{type:'checkbox', checked:{a}, defaultChecked:{b}}}"
    assert _dirty(*[box.format(a=a, b=b) for a, b in (("true", "true"), ("false", "false"), ("true", "false"), ("false", "true"))]) == [
        False, False, True, True]


def test_dirty_select_looks_at_the_option_the_server_marked():
    def sel(*opts, live=False):
        body = ", ".join(f"{{selected:{a}, defaultSelected:{b}}}" for a, b in opts)
        return f"{{type:'select-one', options:[{body}], live:{json.dumps(live)}}}"
    f, t = "false", "true"
    assert _dirty(sel((t, t), (f, f)), sel((f, t), (t, f)), sel((f, f), (t, t)),
                  sel((t, f), (f, f)), sel((f, f), (t, f))) == [False, True, False, False, True]   # 표시가 없으면 첫 보기가 전 값이다


def test_dirty_text_ignores_the_blanks_around_it():
    text = "{{type:'{t}', value:{v}, defaultValue:{d}}}"
    assert _dirty(*[text.format(t=t, v=json.dumps(v), d=json.dumps(d)) for t, v, d in (
        ("text", "가", "가"), ("text", "  가 ", "가"), ("number", "36", "35"), ("text", "", "가"), ("password", "비밀", ""), ("password", "  ", ""))]) == [
        False, False, True, True, True, False]


def test_dirty_is_false_for_a_row_that_applies_at_once_or_has_no_control():
    assert _dirty("{type:'checkbox', checked:true, defaultChecked:false, live:true}",
                  "{type:'select-one', options:[{selected:false, defaultSelected:true}, {selected:true, defaultSelected:false}], live:true}",
                  "null") == [False, False, False]


def test_swap_counts_then_refilters_then_tells_the_row_then_applies_the_view():
    got = _node(r"""
      var log = [], old, fresh;
      function ctl(v){ return {type: 'select-one', value: v, tagName: 'SELECT', options: [], hasAttribute: function(n){ return n === 'data-view-key'; }}; }
      function line(c){ return {getAttribute: function(){ return 'view.theme'; }, closest: function(){ return null; },
        querySelector: function(s){ return s === '.set-v select' ? c : null; }, replaceWith: function(){ log.push('replace'); }}; }
      old = line(ctl('light')); fresh = line(ctl('dark'));
      var root = {querySelector: function(){ return {}; }, querySelectorAll: function(){ return [old]; }, addEventListener: function(){},
        dispatchEvent: function(e){ log.push(e.type); }};
      var document = {querySelector: function(){ return root; }, createElement: function(){ return {content: {firstElementChild: fresh}}; }};
      var window = {addEventListener: function(){}, wdSetBar: {scan: function(){ log.push('scan'); }}, wdSetFind: {rerun: function(){ log.push('rerun'); }},
        wdView: {take: function(k, v){ log.push('take ' + k + ' ' + v + ' ' + window.wdSetRow.taking); }}};
      function CustomEvent(t){ this.type = t; }
      """ + ui.SETROW_JS + r"""
      var out = window.wdSetRow.swap('view.theme', '<div></div>', false);
      console.log(JSON.stringify([log, out === fresh, window.wdSetRow.taking]));""")
    assert got == [["replace", "scan", "rerun", "wd:row", "take view.theme dark true"], True, False]


def test_console_outside_a_team_carries_the_row_script_without_the_team_one():
    html = _page()
    assert f"<script>{ui.SETROW_JS}</script>" in html and ui.TEAMSET_JS not in html
    assert html.index(f"<script>{ui.ROWMENU_JS}</script>") < html.index(f"<script>{ui.SETROW_JS}</script>")


def test_team_console_loads_the_row_script_before_the_team_one(team):
    team()
    html = _page()
    assert html.index(f"<script>{ui.SETROW_JS}</script>") < html.index(f"<script>{ui.TEAMSET_JS}</script>")
