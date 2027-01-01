"""설정 화면의 수 칸(이슈 #20252) — 수 설정은 고르기 칸이 아니라 직접 적는 숫자 칸이다.

지키는 것:
- 폭(`defaults.bounds`)이 있는 int 칸 전부가 `<input type="number" inputmode="numeric">` 이고 min·max·step 이 폭과 같다.
  옛 보기는 `<datalist>` 제안으로 남는다. 폼은 `novalidate` — 폭 밖 수도 서버가 판정한다.
- 폭 안이면 옛 보기 밖 수도 저장된다. 폭 밖·수 아님·빈 칸은 그 칸만 거절하고, 같은 제출의 나머지는 저장한다.
- 거절한 칸은 `/settings?bad=…` 로 돌아와 **그 칸 옆에** 까닭(`defaults.reject`)이 서고 적은 글이 칸에 남는다.
- `web/settings.js` 는 거절한 칸의 `data-base`(저장값)를 전 값으로 삼아 그 칸을 바뀐 칸으로 센다.
"""
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_filterbox_js import _HARNESS  # noqa: E402
from test_sessionchat_js import _node  # noqa: E402

NUMBER_KEYS = {"launch.ctx_max", "launch.spawn_ctx_max", "launch.spawn_cap", "launch.queue_cap",
               "launch.queue_low", "launch.queue_high", "launch.spawn_low", "launch.spawn_high",   # 단계마다의 동시 수(이슈 #20610)
               "steward.daily_cap", "dispose.daily_cap", "dispose.issue_cap", "dispose.sample_k",
               "launch.acct_floor",                  # 계정 여유 브레이크(이슈 #20259)
               "rules.claude_md_limit", "rules.near_ratio", "rules.memory_index_target",   # 규칙 화면(이슈 #20293)
               "tmpsweep.pytest_hours", "tmpsweep.days", "tmpsweep.pressure_pct", "tmpsweep.pressure_days",   # 임시 폴더 정리(이슈 #20354)
               "sweep.wait_hours",                   # 배경 명령을 기다려 주는 시간(이슈 #20818)
               "update.check_every",                 # 새 버전 확인 간격(이슈 #20310)
               "update.auto_hours",                  # 저절로 깔기 시간대 길이(이슈 #20877)
               "stagemap.base_days", "stagemap.base_pct",   # 이슈 스카이라인 기준선(이슈 #20328 판 2)
               "stagemap.window_h", "stagemap.replay_s", "stagemap.age_step_min",      # 다시 보기·전광판 순환(판 3)
               "stagemap.wall_now_s", "stagemap.wall_replay_s", "mark.quiet", "pc.busy_load",
               "line.hot_wait", "line.bundle",       # 무거운 시험 한 줄(이슈 #20701)
               "todos.fold_days",                    # 할 일 접는 날수(이슈 #20787)
               "share.recent", "share.often",        # 공유 화면의 줄 수(이슈 #20652)
               "customer.run_min", "customer.rows", "customer.mail_days", "customer.reply_days",      # 고객 기록(이슈 #20796)
               "talk.pair_short",                    # 답으로 보지 않을 짧은 글(이슈 #20883)
               "talk.sync_mb",                       # 미리 올리는 첨부의 크기(이슈 #20783)
               "secretary.swap_idle",                # 조수 낮 교체 조용한 시간(이슈 #20568 판 2)
               "cal.lead_min", "premeet.lead_min", "premeet.mail_days"}      # 일정 알림과 지난번 이야기(이슈 #20789, google 플러그인)


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _get(key):
    conn = tracker.connect()
    try:
        return defaults.get(conn, key)
    finally:
        conn.close()


def _row(html, name):
    """`data-set="<name>"` 줄 하나(여는 태그부터 다음 줄 앞까지)."""
    at = html.index(f'data-set="{name}"')
    end = html.find('<div class="field set-row', at)
    return html[html.rindex("<div", 0, at):end if end > 0 else len(html)]


def _redirect_query(loc):
    path, _, rest = loc.partition("?")
    query, _, frag = rest.partition("#")
    return path, urllib.parse.parse_qs(query), frag


# ── 어떤 칸이 수 칸인가 ──────────────────────────────────────────────────────

def test_every_int_setting_with_a_range_is_a_number_field():
    """화면의 수 설정 전수 — int 칸은 모두 폭이 있고(선택지만 받는 옛 꼴이 남지 않았다), 그 칸 전부가 숫자 칸이다."""
    ints = {s.key for s in defaults.SPECS if s.kind == "int"}
    assert ints == NUMBER_KEYS
    assert all(defaults.bounds(k) for k in ints)
    for k in ints:                                   # 공장값과 옛 보기는 모두 폭 안이다 — 보기가 제안으로 남아도 고르면 저장된다
        lo, hi, step = defaults.bounds(k)
        assert lo <= defaults.spec(k).default <= hi
        assert all(lo <= v <= hi for v in defaults.choices(k)), k


def test_number_field_renders_with_bounds_and_suggestions():
    from team_fixture import joined
    conn = tracker.connect()
    joined(conn, login="alice")                       # 「저절로 보내기까지」(mark.quiet)는 팀에 든 콘솔에만 선다(이슈 #20442)
    conn.close()
    html = settings_page.render_page("T")
    assert re.search(r'<form class="set-form"[^>]* novalidate>', html)
    for k in NUMBER_KEYS:
        name = defaults.form_name(k)
        lo, hi, step = defaults.bounds(k)
        row = _row(html, name)
        tag = re.search(r'<input type="number"[^>]*>', row).group(0)
        assert f'id="set-{name}"' in tag and f'name="{name}"' in tag
        assert 'inputmode="numeric"' in tag
        assert f'min="{lo}"' in tag and f'max="{hi}"' in tag and f'step="{step}"' in tag
        assert f'value="{defaults.spec(k).default}"' in tag
        assert f'list="set-{name}-list"' in tag
        assert "<select" not in row, k
        sug = re.findall(r'<option value="(\d+)"', row[row.index(f'<datalist id="set-{name}-list">'):])
        assert sug == [str(v) for v in defaults.choices(k)], k
        assert f"{lo}~{hi}" in row                   # 받는 폭 한 줄
    # 단위는 옛 보기 라벨의 꼬리다
    assert '<span class="set-unit" aria-hidden="true">건</span>' in _row(html, "steward_daily_cap")
    assert '<span class="set-unit" aria-hidden="true">%</span>' in _row(html, "launch_ctx_max")
    assert '<span class="set-unit" aria-hidden="true">개</span>' in _row(html, "launch_queue_cap")


# ── 저장 ─────────────────────────────────────────────────────────────────────

def test_in_range_value_outside_the_old_choices_is_saved():
    assert 45 not in defaults.STEWARD_CAP_CHOICES and 7 not in defaults.DISPOSE_DAILY_CAP_CHOICES
    code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="steward_daily_cap,dispose_daily_cap",
                                                 steward_daily_cap="45", dispose_daily_cap=" 007 "))
    assert code == 200 and re.fullmatch(r"/settings\?done=\d+", loc), loc          # 전체 폼은 쓴 칸 수를 잇는다(#20485)
    assert (_get("steward.daily_cap"), _get("dispose.daily_cap")) == (45, 7)
    conn = tracker.connect()
    try:
        assert tracker.setting_get(conn, "dispose.daily_cap", "") == "7"     # 적은 글이 아니라 수로 쓴다
    finally:
        conn.close()
    tag = re.search(r'<input type="number"[^>]*>', _row(settings_page.render_page("T"), "steward_daily_cap")).group(0)
    assert 'value="45"' in tag and "data-base" not in tag
    # 부분 POST(CLI)도 같은 폭을 쓴다
    settings_page.handle_save(_f(token="T", launch_spawn_cap="9"))
    assert _get("launch.spawn_cap") == 9


def test_out_of_range_is_refused_with_its_field_and_typed_value_but_others_are_saved():
    before = _get("steward.daily_cap")
    code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="steward_daily_cap,launch_model",
                                                 steward_daily_cap="500", launch_model="sonnet"))
    assert code == 200
    path, q, frag = _redirect_query(loc)
    assert (path, q, frag) == ("/settings", {"bad": ["steward_daily_cap"], "v_steward_daily_cap": ["500"]}, "set-steward_daily_cap")
    assert _get("steward.daily_cap") == before                      # 거절한 칸은 옛 값
    assert _get("launch.model") == "sonnet"                         # 같은 제출의 나머지는 저장된다

    html = settings_page.render_page("T", bad=settings_page.bad_from_query(q))
    row = _row(html, "steward_daily_cap")
    assert 'class="field set-row set-bad"' in row
    tag = re.search(r'<input type="number"[^>]*>', row).group(0)
    assert 'value="500"' in tag and f'data-base="{before}"' in tag    # 적은 글은 칸에, 저장값은 전 값 자리에
    assert 'aria-invalid="true"' in tag and 'aria-errormessage="set-steward_daily_cap-err"' in tag
    err = re.search(r'<p class="set-err" id="set-steward_daily_cap-err" role="alert">.*?</p>', row).group(0)
    assert "받는 폭 밖이다(500) — 1~200 사이의 수를 적는다" in err
    # 까닭은 그 칸에만 — 다른 칸에는 없다
    assert html.count('class="set-err"') == 1
    assert "set-bad" not in _row(html, "dispose_daily_cap")


def test_not_a_number_and_empty_say_why():
    for typed, why in (("abc", "정수가 아니다 — 1~100 사이의 수를 적는다"), ("1.5", "정수가 아니다 — 1~100 사이의 수를 적는다"),
                       ("-3", "받는 폭 밖이다(-3) — 1~100 사이의 수를 적는다")):
        _code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="dispose_daily_cap",
                                                      dispose_daily_cap=typed))
        _p, q, _frag = _redirect_query(loc)
        assert q == {"bad": ["dispose_daily_cap"], "v_dispose_daily_cap": [typed]}, typed
        row = _row(settings_page.render_page("T", bad=settings_page.bad_from_query(q)), "dispose_daily_cap")
        assert why in row, typed
    # 비운 칸 — 빈 값은 폼에서 사라지지만 스크립트가 바뀐 칸으로 실었다
    _code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="dispose_daily_cap"))
    _p, q, _frag = _redirect_query(loc)
    assert q == {"bad": ["dispose_daily_cap"]}
    row = _row(settings_page.render_page("T", bad=settings_page.bad_from_query(q)), "dispose_daily_cap")
    assert "비었다 — 1~100 사이의 수를 적는다" in row and 'value=""' in row
    assert _get("dispose.daily_cap") == 15


def test_full_form_without_script_keeps_an_emptied_number_as_before():
    """스크립트 없는 전체 폼에서 비운 칸은 폼에서 사라진다 — 종전처럼 옛 값을 두고 돌려보내지 않는다."""
    code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", launch_model="opus"))
    assert code == 200 and re.fullmatch(r"/settings\?done=\d+", loc), loc          # 전체 폼은 쓴 칸 수를 잇는다(#20485)


def test_bad_query_ignores_names_that_are_not_number_fields():
    q = {"bad": ["launch_model", "zz", "steward_daily_cap"], "v_steward_daily_cap": ["0"], "v_launch_model": ["x"]}
    # 이름은 모든 칸을 받는다(팀이 잠근 칸도 거절한다, #20575) — 모르는 이름만 버리고, 팀에 안 이어진 콘솔은 그린 때 숫자 칸만 말한다
    assert settings_page.bad_from_query(q) == {"launch_model": "x", "steward_daily_cap": "0"}
    html = settings_page.render_page("T", bad=settings_page.bad_from_query(q))
    assert "set-err" in _row(html, "steward_daily_cap") and "set-err" not in _row(html, "launch_model")
    assert "저장하지 않았다" not in html
    # 받을 수 있는 값으로 조작된 주소는 까닭을 세우지 않는다
    html = settings_page.render_page("T", bad={"steward_daily_cap": "40"})
    assert "set-err" not in _row(html, "steward_daily_cap")


# ── web/settings.js — 거절한 칸은 바뀐 칸이다 ─────────────────────────────────

_MORE = r"""
Object.defineProperty(El.prototype, 'className', {get: function(){ return this.at['class'] || ''; }, set: function(v){ this.at['class'] = v; }});
Object.defineProperty(El.prototype, 'type', {get: function(){ return this.at.type || ''; }});
Object.defineProperty(El.prototype, 'name', {get: function(){ return this.at.name || ''; }, set: function(v){ this.at.name = v; }});
Object.defineProperty(El.prototype, 'classList', {get: function(){ var me = this; me._cl = me._cl || {};
  return {toggle: function(c, on){ me._cl[c] = !!on; }, contains: function(c){ return !!me._cl[c]; }}; }});
Object.defineProperty(El.prototype, 'offsetHeight', {get: function(){ return 100; }});
/* 브라우저처럼 — defaultValue 는 value 속성이고, 손대지 않은 칸은 그 값을 따라간다 */
Object.defineProperty(El.prototype, 'defaultValue', {get: function(){ return this.at.value || ''; },
  set: function(v){ this.at.value = String(v); if (!this.dirty) this._value = String(v); }});
El.prototype.appendChild = function(c){ this.add(c); return c; };
var W = {on: {}};
function row(name, label, c){ return h('div', {'class': 'set-row', 'data-set': name}, [h('label', {}, [label]), h('div', {}, [c]),
  h('div', {}, [h('p', {'class': 'set-was', hidden: ''})])]); }
function page(base){
  var at = {id: 'set-cap', name: 'cap', type: 'number', value: '500'};
  if (base !== null) at['data-base'] = base;
  W.cap = h('input', at);
  var _set = Object.getOwnPropertyDescriptor(El.prototype, 'value').set;
  Object.defineProperty(W.cap, 'value', {get: function(){ return this._value; }, set: function(v){ this.dirty = true; _set.call(this, v); }});
  W.bar = h('div', {'class': 'set-bar'}, [
    h('div', {'class': 'set-msg', hidden: ''}, [h('span', {'class': 'set-n'}), h('ul', {'class': 'set-list', hidden: ''}),
      h('button', {'class': 'set-more', hidden: ''}), h('p', {'class': 'set-note', hidden: ''}, ['안내'])]),
    h('button', {'class': 'set-undo', hidden: ''}, ['바꾼 것 되돌리기'])]);
  var r = row('cap', '하루 상한', W.cap);
  r.children[1].add(h('span', {'class': 'set-unit'}, ['건']));            // 단위는 칸 뒤 — 전 값·새 값에 붙는다
  W.form = h('form', {'class': 'set-form'}, [r, W.bar]);
  W.form.style = {setProperty: function(){}};
  var body = h('body', {}, [W.form]);
  var doc = {querySelector: function(s){ return body.querySelector(s); }, createElement: function(t){ return h(t, {}); }};
  var win = {addEventListener: function(t, f){ W.on[t] = f; }, getComputedStyle: function(){ return {bottom: '0px'}; }};
  new Function('window', 'document', SRC)(win, doc);
  (W.form.listeners.submit || []).forEach(function(f){ f({}); });
  var sent = W.form.querySelectorAll('input').filter(function(x){ return x.name === '_changed'; })[0];
  return {value: W.cap.value, base: W.cap.defaultValue, head: W.bar.querySelector('.set-n').textContent,
          was: W.form.querySelector('.set-was').textContent, item: W.bar.querySelector('li') ? W.bar.querySelector('li').textContent : '',
          sent: sent.value};
}
"""


def _js(expr):
    return _node(f"var SRC = {json.dumps(ui.SETTINGS_JS)};\n" + _HARNESS + _MORE + f"console.log(JSON.stringify({expr}));")


def test_js_refused_field_counts_as_changed_against_the_saved_value():
    got = _js("[page('30'), page(null)]")
    assert got[0] == {"value": "500", "base": "30", "head": "저장 전 1건", "was": "저장 전 — 전 값 30건",
                      "item": "하루 상한 30건에서 500건으로", "sent": "cap"}
    # 거절이 아닌 칸(data-base 없음)은 그대로다
    assert got[1]["value"] == "500" and got[1]["head"] == "저장 전 없음" and got[1]["sent"] == ","
