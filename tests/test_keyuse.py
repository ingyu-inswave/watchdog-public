"""관제소 키 사용 날 기록(이슈 #2346) — `keyuse.py`·`POST /keys/used`·`bin/key-days`·`web/keys.js` 의 보내기.

지표는 원시 누름 횟수가 아니라 키별 「쓴 날 수」다(ux 프로필 2절). 그래서 그물은 셋을 잰다 — 같은 날 같은 키는
한 행(서버)·한 번 보냄(브라우저), 날이 바뀌면 다시 센다, 세는 키 말고는 표에 쌓이지 않는다. 날짜는 늘 오늘에서 잰
상대 날이다(고정 날짜를 박지 않는다).
"""
import datetime
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import types

import pytest

import console
import keyuse
import tracker
from helpers import LiveConsole

TOKEN = "keyuse-token"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = datetime.date.today()


class _Day(datetime.date):
    @classmethod
    def today(cls):
        return TODAY


_CLOCK = types.SimpleNamespace(date=_Day, timedelta=datetime.timedelta)


@pytest.fixture(autouse=True)
def _one_day(monkeypatch):
    """코드의 「오늘」을 이 파일을 읽은 날로 못박는다 — 자정을 넘겨 도는 전체 시험에서 `TODAY` 와 하루 어긋난다(이슈 #20730 의 게이트)."""
    monkeypatch.setattr(keyuse, "datetime", _CLOCK)


def _d(n):
    return (TODAY - datetime.timedelta(days=n)).isoformat()


def _rows():
    c = tracker.connect()
    try:
        return [tuple(r) for r in c.execute("SELECT user_id, day, key FROM key_use ORDER BY day, key")]
    finally:
        c.close()


# ── 키 이름 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("k", [";", "r", "?", "num", "desk:group", "desk:pane", "desk:move", "desk:count", "desk:menu",
                               "g:/issues", "g:/issues/N", "g:https://example.org/x"])
def test_counted_keys_are_accepted(k):
    assert keyuse.norm_key(k) == k


@pytest.mark.parametrize("k", ["", "j", "x", "g", "g:", "g:/a b", "num2", "<script>", "g:" + "a" * 301])
def test_other_names_are_refused(k):
    with pytest.raises(ValueError):
        keyuse.norm_key(k)


def test_labels_read_as_the_key_and_where_it_went():
    assert keyuse.label("g:/issues") == "g → /issues"
    assert keyuse.label("num") == "숫자 답"
    assert keyuse.label(";") == "; 표지"


# ── 쓰기: 사람·날·키마다 한 행 ───────────────────────────────────────────────

def test_same_day_same_key_is_one_row_and_new_day_is_another():
    assert keyuse.record(None, "?", _d(1)) is True
    assert keyuse.record(None, "?", _d(1)) is False
    assert keyuse.record(None, "?", _d(0)) is True
    assert keyuse.record(None, "g:/issues", _d(0)) is True
    assert _rows() == [(0, _d(1), "?"), (0, _d(0), "?"), (0, _d(0), "g:/issues")]


def test_default_day_is_today_and_people_are_kept_apart():
    keyuse.record(None, "num")
    keyuse.record(7, "num")
    keyuse.record(7, "num")
    assert sorted(_rows()) == [(0, _d(0), "num"), (7, _d(0), "num")]


def test_bad_key_writes_nothing():
    with pytest.raises(ValueError):
        keyuse.record(None, "j")
    tracker.connect().close()
    assert _rows() == []


# ── 읽기: 창 안의 쓴 날 수 ───────────────────────────────────────────────────

def test_day_counts_count_days_not_presses_and_keep_fixed_keys_at_zero():
    for n in (0, 1, 2, 40):                      # 40일 전은 30일 창 밖
        keyuse.record(None, "g:/issues", _d(n))
    keyuse.record(None, "g:/issues", _d(0))      # 같은 날 두 번째 — 날 수는 그대로
    keyuse.record(3, "g:/issues", _d(1))         # 다른 사람이 같은 날 — 사람을 가리지 않으면 날은 하나
    keyuse.record(3, "?", _d(5))
    lo, hi = keyuse.window(TODAY)
    c = tracker.connect()
    try:
        all_ = keyuse.day_counts(c, lo, hi)
        one = keyuse.day_counts(c, lo, hi, user_id=3)
    finally:
        c.close()
    assert all_ == {";": 0, "r": 0, "?": 1, "num": 0, "desk:group": 0, "desk:pane": 0, "desk:move": 0, "desk:count": 0, "desk:menu": 0, "sec:pick": 0, "g:/issues": 3}
    assert one == {";": 0, "r": 0, "?": 1, "num": 0, "desk:group": 0, "desk:pane": 0, "desk:move": 0, "desk:count": 0, "desk:menu": 0, "sec:pick": 0, "g:/issues": 1}
    assert keyuse.rows_sorted(all_)[:2] == [(3, "g:/issues"), (1, "?")]


def test_window_includes_today():
    lo, hi = keyuse.window(TODAY, 30)
    assert hi == _d(0) and lo == _d(29)


def test_day_counts_without_table_is_zeros(tmp_path):
    p = tmp_path / "old.db"
    sqlite3.connect(p).close()
    c = keyuse.connect_ro(str(p))
    try:
        assert keyuse.day_counts(c, _d(29), _d(0)) == {";": 0, "r": 0, "?": 0, "num": 0, "desk:group": 0, "desk:pane": 0,
                                                    "desk:move": 0, "desk:count": 0, "desk:menu": 0, "sec:pick": 0}
    finally:
        c.close()


# ── POST /keys/used ─────────────────────────────────────────────────────────

def test_endpoint_needs_token_refuses_other_keys_and_takes_beacon_multipart(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        assert lc.get("/keys/used")[0] == 404
        assert lc.post("/keys/used", {"key": "?"}, token="wrong")[0] == 403
        assert lc.post("/keys/used", {"key": "j"}, token=TOKEN)[0] == 400
        status, _loc, body = lc.post("/keys/used", {"key": "?"}, token=TOKEN)
        assert status == 200 and json.loads(body) == {"ok": True, "new": True}
        status, _loc, body = lc.post("/keys/used", {"key": "?"}, token=TOKEN)
        assert status == 200 and json.loads(body) == {"ok": True, "new": False}
        b = "beaconboundary"
        parts = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                        for k, v in {"token": TOKEN, "key": "g:/decisions"}.items())
        status, _h, _body = lc.request("POST", "/keys/used",
                                       {"Content-Type": f"multipart/form-data; boundary={b}"},
                                       (parts + f"--{b}--\r\n").encode())
        assert status == 200
    assert _rows() == [(0, _d(0), "?"), (0, _d(0), "g:/decisions")]


# ── bin/key-days ────────────────────────────────────────────────────────────

def _cli():
    path = os.path.join(ROOT, "bin", "key-days")
    loader = importlib.machinery.SourceFileLoader("key_days_cli", path)
    spec = importlib.util.spec_from_loader("key_days_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.datetime = _CLOCK
    return mod


def test_cli_prints_days_per_key_and_json(capsys):
    keyuse.record(None, "g:/issues", _d(0))
    keyuse.record(None, "g:/issues", _d(3))
    keyuse.record(None, "num", _d(2))
    cli = _cli()
    assert cli.main(["--db", tracker.DB_PATH]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"{_d(29)} ~ {_d(0)}(30일) 가운데 그 키를 쓴 날 수"
    assert [ln.split(None, 1) for ln in out[1:3]] == [["2", "g → /issues"], ["1", "숫자 답"]]
    assert {ln.split(None, 1)[1] for ln in out[3:]} == {"; 표지", "r 글 칸", "? 이 화면 키",
                                                   "묶음 오가기", "칸 고르기", "칸 옮기기", "칸 수", "탭 메뉴", "조수 고르기"}
    assert cli.main(["--db", tracker.DB_PATH, "--days", "2", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert (j["lo"], j["hi"]) == (_d(1), _d(0))
    assert j["keys"][0] == {"key": "g:/issues", "label": "g → /issues", "days": 1}
    assert {k["key"]: k["days"] for k in j["keys"]}["num"] == 0


def test_cli_does_not_create_the_db(tmp_path, capsys):
    missing = tmp_path / "none.db"
    assert _cli().main(["--db", str(missing)]) == 2
    assert not missing.exists()


# ── web/keys.js — 보내기 ────────────────────────────────────────────────────

# keys.js 가 만지는 것만 가짜로: 문서(keydown 등록·질의), localStorage, sendBeacon, 날짜. 보낸 것은 W.sent 에 쌓인다.
_HARNESS = r"""
var SRC = __SRC__;
function boot(o){
  o = o || {};
  var W = {sent: [], handlers: [], store: o.store || {}, day: o.day || [2026, 0, 5]};
  var body = {classList: {add: function(){}, remove: function(){}}, appendChild: function(){}};
  var dialog = {setAttribute: function(){}, addEventListener: function(){}, showModal: function(){ this.open = true; },
                close: function(){ this.open = false; }, open: false};
  var links = o.links || {};
  var doc = {
    body: body, activeElement: null, documentElement: {classList: {add: function(){}, remove: function(){}}},
    contains: function(){ return true; },
    createElement: function(){ return dialog; },
    querySelectorAll: function(){ return []; },
    querySelector: function(s){
      if (s === '[data-token]') return {getAttribute: function(){ return 'tok'; }};
      var m = /^a\.ditem\[data-hk="(.)"\]$/.exec(s);
      if (m && links[m[1]]) return {href: links[m[1]], target: ''};
      return null;
    },
    addEventListener: function(t, f){ if (t === 'keydown') W.handlers.push(f); }
  };
  var loc = {href: 'https://h/wd/issues', origin: 'https://h', hash: '', pathname: '/wd/issues', search: ''};
  var win = {WD_BASE: '/wd', addEventListener: function(){}};
  function FD(){ this.p = {}; }
  FD.prototype.append = function(k, v){ this.p[k] = v; };
  var nav = {sendBeacon: function(u, f){ W.sent.push([u, f.p.key, f.p.token]); return true; }};
  var ls = {getItem: function(k){ return k in W.store ? W.store[k] : null; },
            setItem: function(k, v){ W.store[k] = String(v); }};
  function D(){ return {getFullYear: function(){ return W.day[0]; }, getMonth: function(){ return W.day[1]; },
                        getDate: function(){ return W.day[2]; }, now: function(){ return 0; }}; }
  D.now = function(){ return 1000; };   // arm() 은 pend=Date.now() 를 참으로 읽는다
  new Function('window', 'document', 'location', 'localStorage', 'navigator', 'FormData', 'Date', 'URL',
               'setTimeout', 'clearTimeout', SRC)(win, doc, loc, ls, nav, FD, D, URL,
               function(){ return 1; }, function(){});
  W.win = win;
  W.key = function(k){
    var e = {key: k, code: '', defaultPrevented: false, shiftKey: false, ctrlKey: false, metaKey: false, altKey: false,
             target: {closest: function(){ return null; }}, preventDefault: function(){ this.defaultPrevented = true; }};
    W.handlers.forEach(function(f){ f(e); });
    return e;
  };
  return W;
}
"""


def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — keys.js 보내기 동작 검사를 건너뛴다")
    # 키 층(#2345)은 키 바탕(kbdbase.js, window._kb0)이 먼저 서야 선다 — 셸 번들과 같은 차례로 앞에 붙인다.
    src = ""
    for name in ("kbdbase.js", "keys.js"):
        with open(os.path.join(ROOT, "web", name), encoding="utf-8") as f:
            src += f.read() + "\n"
    js = _HARNESS.replace("__SRC__", json.dumps(src)) + body
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)   # 키 자산 원문이 커서 -e 인자 한도(128KB)를 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_js_g_chord_sends_where_it_went_once_a_day():
    got = _node(r"""
var W = boot({links: {i: 'https://h/wd/issues?view=list', x: 'https://ext.example/a/b?q=1'}});
W.key('g'); W.key('i');
W.key('g'); W.key('i');           // 같은 날 두 번째 — 보내지 않는다
W.key('g'); W.key('x');           // 드로어 바깥 바로가기
W.key('g'); W.key('z');           // 글자 없는 칸 — 보낼 것이 없다
var a = W.sent.slice();
W.day = [2026, 0, 6];              // 다음 날 — 다시 센다
W.key('g'); W.key('i');
console.log(JSON.stringify({a: a, b: W.sent.slice(a.length)}));
""")
    assert got["a"] == [["/wd/keys/used", "g:/issues", "tok"],
                        ["/wd/keys/used", "g:https://ext.example/a/b", "tok"]]
    assert got["b"] == [["/wd/keys/used", "g:/issues", "tok"]]


def test_js_help_semicolon_r_count_and_unanswered_digit_does_not():
    got = _node(r"""
var W = boot();
// `?` 가 띄운 겹침은 열린 동안 뒤 화면 키를 쉬게 한다 — 그래서 `?` 를 맨 뒤에 누른다
var e1 = W.key(';'), e2 = W.key('r');   // 키 층(#2345)의 표지·글 칸 — switch 가 받아 막았으니 센다(글 칸이 없어 상태 줄만 떠도)
var e3 = W.key('2');               // 결정 행이 없는 화면 — 답이 안 나갔으니 세지 않는다
W.win._keyActs.used(';');          // 같은 날 — 다른 자리가 이 길로 불러도 다시 안 보낸다
W.key('?');
W.win._keyActs.used('?');          // 같은 날 — 다시 안 보낸다
console.log(JSON.stringify({sent: W.sent.map(function(s){ return s[1]; }),
                            seen: [e1.defaultPrevented, e2.defaultPrevented, e3.defaultPrevented]}));
""")
    assert got == {"sent": [";", "r", "?"], "seen": [True, True, True]}


def test_js_day_store_is_replaced_not_grown():
    got = _node(r"""
var W = boot({store: {'wd.keyuse': JSON.stringify({d: '2026-01-04', k: {'?': 1, 'num': 1}})}});
W.key('?');
console.log(JSON.stringify({sent: W.sent.length, store: JSON.parse(W.store['wd.keyuse'])}));
""")
    assert got == {"sent": 1, "store": {"d": "2026-01-05", "k": {"?": 1}}}



# ── 테마 고른 날(이슈 #20279 판단 11·42·75) — `theme:<값>` ───────────────────────────────────

def test_theme_pick_keys_are_the_view_theme_values_only():
    import view
    for v, name in view.THEMES:
        assert keyuse.norm_key(f"theme:{v}") == f"theme:{v}"
        assert keyuse.label(f"theme:{v}") == "테마 고름 → " + name
    for bad in ("theme:", "theme:neon", "theme:term-dark ", "theme:<script>", "theme"):
        if bad.strip() == "theme:term-dark":
            continue                                    # 앞뒤 공백은 norm_key 가 깎는다
        with pytest.raises(ValueError):
            keyuse.norm_key(bad)


def test_theme_pick_is_stored_with_its_day_and_counted_by_days(tmp_path):
    keyuse.record(None, "theme:term-dark", _d(3))
    keyuse.record(None, "theme:term-dark", _d(3))       # 같은 날 두 번째 — 한 행
    keyuse.record(None, "theme:term-light", _d(1))
    keyuse.record(None, "theme:term-dark", _d(0))
    assert _rows() == [(0, _d(3), "theme:term-dark"), (0, _d(1), "theme:term-light"), (0, _d(0), "theme:term-dark")]
    c = keyuse.connect_ro(tracker.DB_PATH)
    try:                                                 # 30일 뒤 controller 가 묻는 한 줄 — 테마를 고른 서로 다른 날 수
        n = c.execute("SELECT COUNT(DISTINCT day) FROM key_use WHERE key LIKE 'theme:%' AND day >= ?", (_d(29),)).fetchone()[0]
        counts = keyuse.day_counts(c, _d(29), _d(0))
    finally:
        c.close()
    assert n == 3 and counts["theme:term-dark"] == 2 and counts["theme:term-light"] == 1


def test_endpoint_takes_theme_pick_and_refuses_unknown_theme(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        assert lc.post("/keys/used", {"key": "theme:neon"}, token=TOKEN)[0] == 400
        status, _loc, body = lc.post("/keys/used", {"key": "theme:term-dark"}, token=TOKEN)
        assert status == 200 and json.loads(body) == {"ok": True, "new": True}
    assert _rows() == [(0, _d(0), "theme:term-dark")]
