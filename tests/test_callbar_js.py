"""web/callbar.js(이슈 #20871 판단 19·20) 순수 부분 — 어디에 서나(`place`), 무엇이라 적나(`words`). node 위 가짜 창으로 `window.wdCallBar.pure` 만
부른다(`test_statusbar_js.py` 와 같은 방식). DOM 연결은 브라우저로 잰다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import desk
import plugin_registry
import ui


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — callbar.js 동작 검사를 건너뛴다")
    js = "var window = {};\n" + str(ui.CALLWAIT_JS) + str(ui.CALLBAR_JS) + "\nvar P = window.wdCallBar.pure;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _place(**e):
    base = {"bar": "", "shell": "page", "talk": None, "front": None, "iid": "20870"}
    return _run(f"return P.place({json.dumps({**base, **e})});")


@pytest.mark.parametrize("want,env", [
    ("cell", {"bar": "self"}),                                      # 데스크톱 셸의 맨 위 문서 — 상태 표시줄 끝 칸
    ("", {"bar": "outer", "shell": "deskslot", "talk": "7"}),       # 그 안의 칸 문서는 다른 대화여도 안 세운다(칸이 있다)
    ("", {"shell": "deskslot"}),                                    # 좁아 표시줄이 감춰진 셸 — 맨 위 문서가 띠를 세운다
    ("nav", {"shell": "stage"}),                                    # 폰, 대화가 아닌 화면
    ("", {"shell": "stage", "front": "20870"}),                     # 그 대화 면이 보인다
    ("", {"shell": "stage", "front": "7"}),                         # 다른 대화 — 그 칸 문서가 작성 줄 위에 세운다
    ("form", {"shell": "stageslot", "talk": "7"}),
    ("", {"shell": "stageslot", "talk": "20870"}),
    ("", {"shell": "stageslot"}),                                   # 대화가 아닌 칸 — 껍데기 몫이다
    ("nav", {}),                                                    # 낱장
    ("form", {"talk": "7"}),
    ("", {"talk": "20870"}),
])
def test_place(want, env):
    assert _place(**env) == want


def _words(**s):
    base = {"s": "listen", "muted": False, "iid": 20870, "t0": 0, "n_hand": 0}
    sec = s.pop("sec", False)
    return _run(f"return P.words({json.dumps({**base, **s})}, 31000, {json.dumps(sec)});")


def test_words_say_which_call_and_what_it_is_doing():
    assert _words() == {"title": "통화 중 · #20870", "line": "듣는 중 · 0:31", "tone": ""}
    assert _words(s="speak", n_hand=2)["line"] == "대답하는 중 · 0:31 · 맡긴 일 2"
    assert _words(s="think")["line"].startswith("생각하는 중")
    assert _words(s="dial")["line"] == "거는 중"
    assert _words(sec=True)["title"] == "조수와 통화 중"


def test_words_mute_and_trouble_carry_a_tone():
    assert _words(muted=True) == {"title": "통화 중 · #20870", "line": "음소거 · 0:31", "tone": "warn"}
    assert _words(muted=True, s="speak")["line"].startswith("대답하는 중")       # 대답은 음소거와 상관없이 들린다
    assert _words(s="relink")["tone"] == "bad" and _words(s="relink")["line"].startswith("다시 잇는 중")
    assert _words(s="paused") == {"title": "통화 중 · #20870", "line": "통화가 멎었다", "tone": "warn"}
    assert _words(s="paused", by="hidden")["line"] == "화면이 가려져서 멎었다"


def test_words_follow_the_waiting_cell():
    w = {"k": "work", "what": "파일을 읽는 중", "n": 1, "still": False, "tone": "drop", "at": -6000}
    assert _words(wait=w) == {"title": "통화 중 · #20870", "line": "확인 중 · 파일을 읽는 중 · 0:37", "tone": "ok"}
    assert _words(wait={**w, "n": 2}, n_hand=2)["line"] == "확인 중 · 파일을 읽는 중 · 0:37 · 맡긴 일 2"
    assert _words(wait=w, muted=True)["line"] == "확인 중 · 내 말이 안 들린다 · 0:37" and _words(wait={**w, "at": 30000})["line"] == "확인 중 · 말해도 듣는다 · 0:01"
    got = {k: _words(wait={**w, "k": k, "what": ""}) for k in ("ask", "ended", "unk", "done")}
    assert {k: (v["line"], v["tone"]) for k, v in got.items()} == {"ask": ("내 차례 · 카드를 누른다", "me"), "ended": ("일이 멈췄다 · 다시 맡기면 된다", "bad"),
                                                                 "unk": ("상태 모름 · 다시 알아보는 중", ""), "done": ("답이 나왔다 · 곧 말한다", "ok")}
    assert [_words(wait=w, s=s)["line"].split(" · ")[0] for s in ("speak", "think", "relink", "paused")] == ["대답하는 중", "생각하는 중", "다시 잇는 중", "통화가 멎었다"]


def test_words_follow_the_looking_cell():
    look = {"what": "머지 줄", "tone": "drop", "at": 26000}
    assert _words(s="think", look=look) == {"title": "통화 중 · #20870", "line": "찾아보는 중 · 머지 줄 · 0:05", "tone": "ok"}
    assert _words(s="think", look=look, muted=True)["line"] == "찾아보는 중 · 내 말이 안 들린다 · 0:05"
    w = {"k": "work", "what": "", "n": 1, "still": False, "tone": "drop", "at": 0}
    assert _words(s="think", look=look, wait=w, n_hand=1)["line"] == "찾아보는 중 · 머지 줄 · 0:05 · 맡긴 일 1"
    assert [_words(s=s, look=look)["line"].split(" · ")[0] for s in ("speak", "listen", "relink", "paused")] == ["대답하는 중", "듣는 중", "다시 잇는 중", "통화가 멎었다"]


APP = {"app": True, "ear": "Buds", "mic": "ear", "mic_at": 1000}


@pytest.mark.parametrize("st,want", [
    ({"s": "paused", "hold": "phone", "hold_at": 104000}, ("잠시 멎었다 · 다른 통화 중", "warn")),
    ({"s": "paused", "hold": "rec", "hold_at": 104000, "muted": True, "n_hand": 2}, ("잠시 멎었다 · 녹음 중", "warn")),
    ({"s": "paused", "hold": "ear", "hold_at": 104000}, ("이어폰 끊김 · 0:20 · 2분까지", "warn")),
    ({"s": "relink", "broke_at": 76000, "n_hand": 1}, ("다시 잇는 중 · 0:48 · 2분까지", "bad")),
    ({"s": "listen", "mic_at": 121000}, ("듣는 중 · 이어폰 마이크", "")),
    ({"s": "think", "mic": "speaker", "mic_at": 121000}, ("생각하는 중 · 폰 마이크", "")),
    ({"s": "listen", "mic_no": 121000, "mic_at": 121000}, ("듣는 중 · 못 바꿨다", "")),
    ({"s": "listen", "mic_at": 121000, "muted": True}, ("음소거 · 2:03", "warn")),
    ({"s": "listen", "mic_at": 121000, "ear": ""}, ("듣는 중 · 2:03", "")),
    ({"s": "listen", "mic_at": 120000}, ("듣는 중 · 2:03", "")),
])
def test_a_call_the_app_holds_says_the_words_of_the_row(st, want):
    """글은 specs/…/background/decisions.md 의 상태표 「통화 줄」 칸이다. 아이디어 통화도 같다."""
    for idea in (False, True):
        s = {"iid": 0 if idea else "20870", "idea": idea, "t0": 1000, "n_hand": 0, "muted": False, **APP, **st}
        w = _run(f"return P.words({json.dumps(s)}, 124000, false);")
        assert (w["line"], w["tone"]) == want and w["title"] == ("아이디어 통화 중" if idea else "통화 중 · #20870")


def test_clock_counts_minutes():
    assert _run("return [P.mmss(0), P.mmss(9.9), P.mmss(61), P.mmss(3600), P.mmss(-3)];") == ["0:00", "0:09", "1:01", "60:00", "0:00"]


class _Prov:
    def available(self):
        return True


def test_the_shells_and_pages_that_can_call_carry_the_strip(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"call": _Prov()})
    tag = ui.call_tag()
    assert ui.addr(ui.CALLBAR_CSS_URL) in tag and tag.index(ui.addr(ui.CALLBAR_CSS_URL)) < tag.index(ui.addr(ui.CALL_JS_URL))
    assert "window.wdCallBar" in ui.CALL_ASSET_JS and ui.CALL_ASSET_JS.index("window.wdCall=") < ui.CALL_ASSET_JS.index("window.wdCallBar={")


def test_desk_bar_keeps_a_place_at_its_end_only_where_calls_can_be_made(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {})
    assert "sb-callg" not in desk.bar_html()
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"call": _Prov()})
    out = desk.bar_html()
    assert out.index('class="sb-sp"') < out.index('class="sb-g sb-callg"') < out.index('class="sb-clock"')


def test_statusbar_js_treats_the_call_cell_like_the_other_pcs_cell():
    """통화가 끝나면 답에서 `call` 이 빠진다 — 그 칸을 비워야 한다."""
    assert "keys.push('pcs', 'call')" in ui.STATUSBAR_JS and "(k==='pcs'||k==='call')" in ui.STATUSBAR_JS


def test_an_idea_call_has_no_number():
    """아이디어 통화(이슈 #20896, 시안 4.4절) — 번호 0 이 새어 나오지 않고, 끝낸 뒤 10초는 세는 글이다."""
    assert _words(idea=True, iid=0) == {"title": "아이디어 통화 중", "line": "듣는 중 · 0:31", "tone": ""}
    assert _words(idea=True, iid=0, s="quiet") == {"title": "아이디어 통화 중", "line": "말을 기다리는 중 · 0:31", "tone": "ok"}
    assert _words(idea=True, iid=0, s="quiet", muted=True)["line"] == "음소거 · 0:31"
    assert _words(idea=True, iid=0, s="relink")["line"] == "다시 잇는 중" and _words(idea=True, iid=0, s="dial")["line"] == "거는 중"
    assert _words(idea=True, iid=0, s="paused", by="sound")["line"] == "새로 고쳐서 멎었다"
    assert _words(idea=True, iid=0, s="park", park={"until": 38500, "how": "tidy"}) == {"title": "통화를 끝냈다", "line": "8초 뒤 정리한다", "tone": ""}
    assert _words(idea=True, iid=0, s="park", park={"until": 38500, "how": "short"})["line"] == "8초 안에 이어 할 수 있다"


def test_an_idea_call_says_the_first_line_of_its_page():
    """둘째 줄은 통화 쪽의 첫 줄과 같은 낱말이다(시안 4.4절)."""
    idea = lambda **s: _words(idea=True, iid=0, **s)
    assert idea(voice=True)["line"] == "말이 들린다 · 0:31" and idea(voice=True, words=True)["line"] == "받아쓰는 중 · 0:31"
    assert idea(miss_at=29000) == {"title": "아이디어 통화 중", "line": "못 들었다 · 0:31", "tone": "warn"} and idea(miss_at=1000)["line"] == "듣는 중 · 0:31"
    assert idea(idle=60000)["line"] == "곧 통화를 끝낸다 · 0:31" and idea(idle=60000, voice=True)["line"] == "말이 들린다 · 0:31"
    assert idea(voice=True, muted=True) == {"title": "아이디어 통화 중", "line": "음소거 · 0:31", "tone": "warn"}
    assert idea(s="ending", s_at=20500)["line"] == "끝내는 중 · 0:20"        # 누른 자리에서 멎은 시간


# 귀퉁이 그림과 시트(`mic`) — 문서 없이 단추 하나와 시트, 길게 누르기를 흉내 낸다. `FIRE` 는 500ms 를 채운 누름이고 `KEY` 는 아래 화살표다
_SHEET = """
var ST = {on: false}, OPENED = 0, FIRE = null;
window.esqFeel = {phone: function(){ return true; }, buzz: function(){}, press: function(b, o){ FIRE = o.onFire; return function(){ FIRE = null; }; }};
window.esqSheet = {open: function(){ OPENED++; return false; }, close: function(){}};
window.addEventListener = window.removeEventListener = function(){};
window.WDCallTop = function(){ return {state: function(){ return ST; }, on: function(){}, off: function(){}}; };
var setInterval = function(){ return 1; }, clearInterval = function(){};
function el(){ var a = {}, h = {}, kid = null; return {isConnected: true, A: a, H: h, classList: {add: function(){}, remove: function(){}},
  setAttribute: function(k, v){ a[k] = String(v); }, getAttribute: function(k){ return k in a ? a[k] : null; }, removeAttribute: function(k){ delete a[k]; },
  querySelector: function(){ return kid; }, appendChild: function(e){ kid = e; }, remove: function(){}, addEventListener: function(k, f){ h[k] = f; }, removeEventListener: function(){}}; }
var document = {readyState: 'complete', body: null, querySelector: function(){ return null; }, createElement: el, documentElement: {style: {removeProperty: function(){}}}};
"""
# ── 앱이 준 주소로 가기(`open`) ──────────────────────────────────────────

def _inner(path, base=""):
    return _run(f"return P.inner({json.dumps(path)}, 'https://box.test{base}/issues/1/talk', {json.dumps(base)});")


@pytest.mark.parametrize("path", ["/issues/20871", "/issues/20871#c123", "/issues/20871?tab=log&x=1#c123", "/thoughts/call"])
def test_an_address_of_this_console_is_followed_with_its_query_and_hash(path):
    assert _inner(path) == path


@pytest.mark.parametrize("path", [
    "https://other.test/issues/1", "https://box.test/issues/1", "//other.test/issues/1", "/\\other.test/issues/1", "/\t/other.test/x", "/.//other.test/x", "/a/..//other.test",
    "javascript:alert(1)", "issues/1", "", None, 5, {}, ["/issues/1"]])
def test_anything_else_is_not_an_address(path):
    assert _inner(path) == ""


@pytest.mark.parametrize("path,want", [
    ("/issues/2#c1", "/wd/issues/2#c1"),              # 알림의 주소는 접두가 없다
    ("/wd/issues/2?a=1#c1", "/wd/issues/2?a=1#c1"),   # `ask` 의 `path` 꼴은 접두가 있다
    ("/wd", "/wd"),
    ("/wdx/issues", "/wd/wdx/issues"),                # 접두는 마디로 견준다
    ("/../elsewhere", ""),                            # 접두를 벗어난다
    ("//other.test/wd/issues/2", ""),
    ("/.//other.test/x", "/wd//other.test/x"),        # 접두가 앞에 서면 바깥이 아니다
])
def test_a_base_path_is_neither_lost_nor_doubled(path, want):
    assert _inner(path, "/wd") == want


def _open(path, takes=True, state=None, run="", step="null"):
    """맨 위 문서(폰 껍데기)에서 `open(path)` — 껍데기에 건넨 주소와 `location.assign` 한 주소. `run` 을 주면 그 식의 값이고 `step` 은 껍데기의 `stepBack` 이다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — callbar.js 동작 검사를 건너뛴다")
    st = state or {"on": True, "iid": 7, "s": "listen"}
    js = ("var OVER = [], WENT = [];\nvar window = {WD_BASE: '', addEventListener: function(){}, wdStageShell: {over: function(u, linked){ OVER.push(linked ? u : 'stack:' + u); return " + json.dumps(takes) + "; }, stepBack: " + step + "},"
          " WDCallTop: function(){ return {state: function(){ return " + json.dumps(st) + "; }, on: function(){}}; }};\n"
          "var document = {readyState: 'complete', body: null, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};\n"
          "var location = {href: 'https://box.test/issues/7/talk', assign: function(u){ WENT.push(u); }};\n"
          + str(ui.CALLWAIT_JS) + str(ui.CALLBAR_JS) + "\ndocument.body = {classList: {contains: function(c){ return c === 'stage-shell'; }}};\n"
          + (f"console.log(JSON.stringify({run}));" if run else "window.wdCallBar.open(" + json.dumps(path) + ");\nconsole.log(JSON.stringify([OVER, WENT]));"))
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_the_phone_shell_takes_the_address_first():
    assert _open("/issues/9#c1") == [["https://box.test/issues/9#c1"], []]
    assert _open("/issues/9?x=1#c1", takes=False) == [["https://box.test/issues/9?x=1#c1"], ["/issues/9?x=1#c1"]]


@pytest.mark.parametrize("state", [{"on": False, "iid": 7, "s": "off"}, {"on": True, "iid": 0, "s": "park", "idea": True}])
def test_the_address_is_followed_whatever_the_call_is_doing(state):
    assert _open("/issues/9", state=state) == [["https://box.test/issues/9"], []]


@pytest.mark.parametrize("path", [None, "", "https://other.test/x", "//other.test/x"])
def test_without_a_usable_address_it_goes_to_the_conversation_as_before(path):
    assert _open(path) == [["stack:https://box.test/issues/7/talk"], []]
    assert _open(path, state={"on": False, "iid": 7, "s": "off"}) == [[], []]


@pytest.mark.parametrize("step,did", [("function(){ return true; }", True), ("function(){ return false; }", False), ("null", False), ("function(){ throw new Error('x'); }", False)])
def test_the_phone_back_is_offered_to_the_shell_first(step, did):
    """관제소 앱이 통화 중에 폰의 뒤로를 받으면 먼저 묻는다. 껍데기가 못 맡으면(옛 껍데기, 기록이 다 있다) 앱이 하던 대로 한다."""
    assert _open("", run="window.wdCallBar.stepBack()", step=step) is did


_ON = {"on": True, "app": True, "ear": "Buds", "mic": "ear", "s": "listen"}


def _mic(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — callbar.js 동작 검사를 건너뛴다")
    js = ("var window = {};\n" + _SHEET + str(ui.CALLWAIT_JS) + str(ui.CALLBAR_JS) + "\nST = " + json.dumps(_ON)
          + "; var b = el(), M = window.wdCallBar.mic; M(b, ST);\nconsole.log(JSON.stringify((function(){" + body + "})()));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("change,opens", [
    ("", 1),
    ("b.isConnected = false;", 0),                       # 통화 줄을 다시 지었다
    ("ST = {on: false};", 0),                            # 끝났다
    ("ST.s = 'ending';", 0),
    ("ST.s = 'park';", 0),                               # 아이디어 통화를 끝낸 뒤 10초
    ("ST.s = 'paused';", 0),
    ("ST.ear = '';", 0),                                 # 이어폰이 빠졌다
])
def test_the_sheet_does_not_open_on_a_call_that_ended_while_it_was_pressed(change, opens):
    press = _mic(change + "FIRE(); return OPENED;")
    key = _mic(change + "b.H.keydown({key: 'ArrowDown', preventDefault: function(){}, stopPropagation: function(){}}); return OPENED;")
    assert (press, key) == (opens, opens)


def test_the_keyboard_way_into_the_sheet_is_announced():
    got = _mic("var on = [b.A['aria-haspopup'], b.A['aria-keyshortcuts']]; ST.ear = ''; M(b, ST); return [on, 'aria-haspopup' in b.A, 'aria-keyshortcuts' in b.A];")
    assert got == [["dialog", "ArrowDown"], False, False]
