"""web/modelpick.js 의 짝 맞추기 `fit`(이슈 #20644) — 안내 글, 못 고르는 단계, 서버 `driver.fit` 과 같은 답. node 가 없으면 건너뛴다."""
import json

import pytest

import claude_run
import defaults
import driver
import helpers
import tracker
import ui
from test_sessionchat_js import _node

LEVELS = list(claude_run.EFFORT_LEVELS)
DATA = {"levels": LEVELS, "pick": "claude", "instead": "opus", "labels": {"claude": "Claude", "api": "API"},
        "rows": [["opus", "Opus", "claude", LEVELS], ["fake-small", "fake-small", "api", ["low", "high"]],
                 ["fake-top", "fake-top", "api", ["high"]], ["fake-none", "fake-none", "api", []]]}


def fits(data, calls):
    """`calls` 는 `[use, model, effort]` 의 목록 → 답의 목록."""
    return _node("var window = {};\n" + ui.MODELPICK_JS + f"\nvar D = {json.dumps(data)};\n"
                 f"console.log(JSON.stringify({json.dumps(calls)}.map(function (c) {{ return window.wdModelPick.fit(D, c[0], c[1], c[2]); }})));")


@pytest.fixture
def fake(monkeypatch, tmp_path):
    obj = helpers.fake_driver(monkeypatch, tmp_path)
    m = obj.models()
    monkeypatch.setattr(obj, "models", lambda: m._replace(names=(*m.names, "fake-top", "fake-none"), by_model={"fake-top": ("high",), "fake-none": ()}))
    return obj


def test_notes_say_what_will_run():
    api = {**DATA, "pick": "api", "instead": "fake-small"}
    assert [(r["effort"], r["note"]) for r in fits(api, [["session", "fake-small", "max"], ["session", "fake-top", "low"], ["session", "fake-none", "high"],
                                                         ["session", "fake-small", "high"], ["session", "fake-small", "medium"]])] == [
        ("high", "이 모델은 max 를 안 받아 high 로 돈다"), ("", "이 모델은 low 를 안 받아 모델 기본으로 돈다"),
        ("", "이 모델은 effort 를 안 받아 모델 기본으로 돈다"), ("high", ""), ("low", "이 모델은 medium 을 안 받아 low 로 돈다")]


def test_swapped_model_is_said_first_and_measured_by_the_new_one():
    api = {**DATA, "pick": "api", "instead": "fake-small"}
    swap = "기본 구동기 API 가 이 모델을 안 받아 fake-small 로 뜬다"
    a, b, c = fits(api, [["session", "opus", "high"], ["session", "opus", "max"], ["subagent", "opus", "max"]])
    assert a == {"model": "fake-small", "effort": "high", "off": ["medium", "xhigh", "max"], "note": swap}
    assert (b["model"], b["effort"], b["note"]) == ("fake-small", "high", swap + ". 이 모델은 max 를 안 받아 high 로 돈다")
    assert c == {"model": "opus", "effort": "max", "off": [], "note": ""}          # 구동기를 고르는 것은 세션 발사뿐이다


def test_off_lists_what_the_model_does_not_take():
    got = fits({**DATA, "pick": "api", "instead": "fake-small"}, [["session", "fake-small", ""], ["session", "fake-none", "-"], ["short", "haiku", "max"]])
    assert [r["off"] for r in got] == [["medium", "xhigh", "max"], LEVELS, []]     # 표에 없는 haiku 는 모든 단계를 받는다
    assert [r["effort"] for r in got] == ["", "-", "max"]
    assert got[2]["model"] == "haiku" and got[0]["note"] == ""


def test_a_level_only_another_driver_has_is_dimmed_for_a_model_that_does_not_take_it():
    """effort 칸은 켠 구동기의 단계를 이은 것이다 — Claude 에 없는 단계도 그 모델이 안 받으면 흐리고, 받는 모델로 옮기면 켜진다."""
    data = {**DATA, "both": True, "rows": [*DATA["rows"], ["fake-mini", "fake-mini", "api", ["minimal", "high"]]]}
    opus, mini, none = fits(data, [["session", "opus", "minimal"], ["session", "fake-mini", "max"], ["session", "fake-none", "minimal"]])
    assert opus["off"] == ["minimal"] and (opus["effort"], opus["note"]) == ("", "이 모델은 minimal 을 안 받아 모델 기본으로 돈다")
    assert "minimal" not in mini["off"] and {"low", "max"} <= set(mini["off"])
    assert set(none["off"]) == {*LEVELS, "minimal"}


@pytest.mark.parametrize("model", ["", "-", "inherit"])
def test_unset_model_dims_nothing(model):
    got = fits({**DATA, "pick": "api", "instead": "fake-small"}, [[u, model, "max"] for u in driver.USES])
    assert got == [{"model": model, "effort": "max", "off": [], "note": ""}] * 3


def test_inherit_effort_is_not_a_level_to_lower():
    a, b = fits({**DATA, "pick": "api", "instead": "fake-small"}, [["session", "fake-small", "inherit"], ["subagent", "fake-none", "inherit"]])
    assert (a["effort"], a["note"], a["off"]) == ("inherit", "", ["medium", "xhigh", "max"])
    assert (b["effort"], b["note"]) == ("inherit", "이 모델은 effort 를 안 받아 모델 기본으로 돈다")


def test_no_driver_to_launch_with_never_swaps():
    a, b = fits({**DATA, "pick": "", "instead": ""}, [["session", "fake-small", "max"], ["session", "opus", "max"]])
    assert (a["model"], a["effort"]) == ("fake-small", "high") and (b["model"], b["effort"], b["note"]) == ("opus", "max", "")


def test_outside_the_table():
    """목록 밖 모델 — 기본이 claude 면 서버가 그대로 띄우고, 켜지 않은 구동기의 것(`off`)이거나 기본이 다른 구동기면 바뀐다."""
    plain, other = {**DATA, "off": ["p/off"]}, {**DATA, "pick": "api", "instead": "fake-small", "off": []}
    a, b, c = fits(plain, [["session", "opus[1m]", "max"], ["session", "p/off", "high"], ["subagent", "p/off", "high"]])
    assert a == {"model": "opus[1m]", "effort": "max", "off": [], "note": ""} and c["note"] == ""
    assert (b["model"], b["note"]) == ("opus", "기본 구동기 Claude 가 이 모델을 안 받아 opus 로 뜬다")
    assert fits(other, [["session", "opus[1m]", "low"]])[0]["model"] == "fake-small"


@pytest.mark.parametrize("on", ["claude", "api", "both"])
@pytest.mark.parametrize("default", ["claude", "api"])
def test_agrees_with_the_server(fake, on, default):
    """화면이 말하는 값과 서버가 실제로 띄울 값이 같다 — 두 구동기의 모델 모두, 단계 모두."""
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", on)
        defaults.put(conn, "driver.default", default)
        data = driver.pick_data(conn)
        pairs = [(m, e) for m in (*claude_run.MODELS, *fake.models().names, "haiku", "opus[1m]", "no-such-model") for e in LEVELS]
        want = [driver.fit(driver.pick(conn, m), m, e) for m, e in pairs]
    finally:
        conn.close()
    got = fits(data, [["session", m, e] for m, e in pairs])
    assert [(p, r["model"], r["effort"]) for p, r in zip(pairs, got)] == [(p, m, e or "") for p, (m, e) in zip(pairs, want)]
    for r in got:                       # 안내는 바뀔 때만 서고, 도는 단계는 흐려지지 않는다
        assert r["effort"] not in r["off"]
    assert [bool(r["note"]) for r in got] == [(m, e) != (r["model"], r["effort"]) for (m, e), r in zip(pairs, got)]


def test_tags_carry_the_table_once_and_safely():
    html = ui.modelpick_tags({"rows": [["</script><b>", "x", "api", []]]})
    assert html.count('id="wd-models"') == 1 and "</script><b>" not in html and "wdModelPick" in html
    assert json.loads(html.split('id="wd-models">')[1].split("</script>")[0])["rows"][0][0] == "</script><b>"


# `bind` — 최소 DOM 대역. 스크립트가 쓰는 자리만 흉내 낸다.
_DOM = r"""
var doc = {createElement: function (tag) { return new El(tag, {}); }};
function El(tag, attrs, kids) {
  this.tagName = tag.toUpperCase(); this.attrs = attrs || {}; this.kids = []; this.parentNode = null; this.ownerDocument = doc;
  this.textContent = ''; this.hidden = false; this.className = this.attrs.class || '';
  (kids || []).forEach(function (k) { this.add(k); }, this);
}
El.prototype.add = function (k) { k.parentNode = this; this.kids.push(k); return k; };
El.prototype.getAttribute = function (n) { return n in this.attrs ? this.attrs[n] : null; };
El.prototype.setAttribute = function (n, v) { this.attrs[n] = String(v); };
El.prototype.removeAttribute = function (n) { delete this.attrs[n]; };
El.prototype.hasAttribute = function (n) { return n in this.attrs; };
El.prototype.insertBefore = function (node, ref) { node.parentNode = this; var i = ref ? this.kids.indexOf(ref) : this.kids.length; this.kids.splice(i, 0, node); return node; };
Object.defineProperty(El.prototype, 'nextSibling', {get: function () { var p = this.parentNode; return (p && p.kids[p.kids.indexOf(this) + 1]) || null; }});
Object.defineProperty(El.prototype, 'nextElementSibling', {get: function () { return this.nextSibling; }});
Object.defineProperty(El.prototype, 'firstChild', {get: function () { return this.text ? {nodeType: 3, textContent: this.text} : this.kids[0] || null; }});
El.prototype.closest = function (tag) { for (var n = this; n; n = n.parentNode) if (n.tagName === tag.toUpperCase()) return n; return null; };
El.prototype.querySelectorAll = function () {
  var out = [];
  (function walk(n) { n.kids.forEach(function (k) { if (k.hasAttribute('data-mp-model') || k.hasAttribute('data-mp-effort')) out.push(k); walk(k); }); })(this);
  return out;
};
function select(what, values, cur, key) {
  var a = {'data-mp-use': 'session'}; a['data-mp-' + what] = key || 'k';
  var s = new El('select', a);
  s.value = cur;
  s.options = values.map(function (v) {
    var o = new El('option', {}); o.value = v; o.disabled = false;
    Object.defineProperty(o, 'selected', {get: function () { return s.value === v; }});
    return o;
  });
  return s;
}
function off(s) { return s.options.filter(function (o) { return o.disabled; }).map(function (o) { return o.value; }); }
function notes(n) { return n.kids.reduce(function (a, k) { return a.concat(k.className === 'mp-note' ? [[k.textContent, k.hidden, k.getAttribute('role')]] : [], notes(k)); }, []); }
var EFFORTS = ['-', 'low', 'medium', 'high', 'xhigh', 'max'], MODELS = ['-', 'fake-small', 'fake-none', 'opus'];
"""


def bound(scenario):
    data = {**DATA, "pick": "api", "instead": "fake-small"}
    return _node("var window = {};\n" + ui.MODELPICK_JS + _DOM + f"\nvar D = {json.dumps(data)}, bind = window.wdModelPick.bind;\n" + scenario)


def test_bind_never_disables_the_chosen_option():
    got = bound("""
      var m = select('model', MODELS, 'fake-small'), e = select('effort', EFFORTS, 'max'), root = new El('div', {}, [new El('form', {}, [m, e])]);
      bind(root, D);
      var first = [off(e), e.value, notes(root)];
      e.value = 'low'; bind(root, D);                    /* 고른 값이 옮겨 가면 앞 값은 흐려진다 */
      var second = [off(e), notes(root)];
      m.value = 'fake-none'; bind(root, D);
      var third = off(e);
      m.value = '-'; bind(root, D);                      /* 모델이 기본이면 아무것도 흐리지 않는다 */
      console.log(JSON.stringify([first, second, third, off(e), notes(root)]));
    """)
    first, second, third, last, end = got
    assert first[0] == ["medium", "xhigh"] and first[1] == "max"        # max 는 안 받지만 고른 보기라 켜 둔다
    assert first[2] == [["이 모델은 max 를 안 받아 high 로 돈다", False, "status"]]
    assert second == [["medium", "xhigh", "max"], [["", True, "status"]]]
    assert third == ["medium", "high", "xhigh", "max"]                   # 고른 low 만 남는다
    assert last == [] and end == [["", True, "status"]]                  # 여러 번 불러도 안내 줄은 하나다


def test_bind_pairs_within_the_form_and_leaves_a_lone_select():
    got = bound("""
      var a = select('effort', EFFORTS, '-'), b = select('effort', EFFORTS, '-'), lone = select('effort', EFFORTS, 'max');
      var am = select('model', MODELS, 'fake-small'), bm = select('model', MODELS, 'opus');
      var fa = new El('form', {}, [am, a]), fb = new El('form', {}, [bm, b]), fc = new El('form', {}, [lone]);
      var root = new El('div', {}, [fa, fb, fc]);
      bind(root, D);
      var first = [off(a), off(b), off(lone), notes(fc)];
      fa.kids.splice(0, 1);                              /* 모델 칸이 잠긴 줄로 갈렸다 — 남은 effort 칸의 흐림을 걷는다 */
      bind(root, D);
      console.log(JSON.stringify([first, off(a), notes(fa)]));
    """)
    assert got[0][0] == ["medium", "xhigh", "max"] and got[0][1] == ["medium", "xhigh", "max"]   # opus 는 구동기가 바꿔 잰다
    assert got[0][2] == [] and got[0][3] == []
    assert got[1] == [] and got[2] == [["", True, "status"]]


def test_bind_reads_the_model_from_a_locked_cell():
    """팀이 모델 칸만 잠그면 모델 select 가 없다 — 잠긴 칸이 실은 값으로 effort 칸을 잰다."""
    got = bound("""
      var cell = new El('div', {'data-mp-model': 'k', 'data-mp-use': 'session', 'data-mp-value': 'fake-small'});
      var e = select('effort', EFFORTS, 'max'), root = new El('div', {}, [new El('form', {}, [cell, e])]);
      bind(root, D);
      console.log(JSON.stringify([off(e), notes(root)]));
    """)
    assert got == [["medium", "xhigh"], [["이 모델은 max 를 안 받아 high 로 돈다", False, "status"]]]


def test_bind_names_a_label_wrapped_select_apart_from_its_note():
    got = bound("""
      var m = select('model', MODELS, 'fake-small'), e = select('effort', EFFORTS, 'max'), lab = new El('label', {}, [e]);
      lab.text = 'effort';
      bind(new El('div', {}, [new El('form', {}, [m, lab])]), D);
      console.log(JSON.stringify([e.getAttribute('aria-label'), lab.kids.map(function (k) { return k.tagName; })]));
    """)
    assert got == ["effort", ["SELECT", "P"]]
