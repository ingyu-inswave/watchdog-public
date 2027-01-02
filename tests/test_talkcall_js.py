"""web/talkcall.js — 대화 면의 통화(이슈 #20871). 앞은 순수 판단(`window.WDTalkCall`), 뒤는 작은 DOM(`test_sentact_js._EXT`)에 가짜 `wdCall` 을 물린 화면이다.
진짜 브라우저의 한 바퀴는 사본 콘솔에서 따로 잰다. node 가 없으면 건너뛴다."""
import ast
import json
import pathlib
import re

import pytest

import keytable
import talkview
import ui
from test_sentact_js import _EXT
from test_sessionchat_js import _node


def _js(expr):
    return _node("var window = {}; var document = {};\n" + ui.CALLWAIT_JS + ui.TALKCALL_JS + f"\nvar V = window.WDTalkCall;\nconsole.log(JSON.stringify({expr}));")


# ── 순수 판단 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("st, o, want", [
    ({"s": "dial"}, {}, ("dial", "거는 중", "지금 상황을 읽는다")),
    ({"s": "listen", "n_hand": 1}, {}, ("listen", "듣는 중", "2:14 · 맡긴 일 1")),
    ({"s": "think"}, {}, ("think", "생각하는 중", "2:14")),
    ({"s": "speak"}, {}, ("speak", "대답하는 중", "말하거나 누르면 멎는다")),
    ({"s": "speak"}, {"tap": True}, ("speak", "대답하는 중", "누르면 멎는다")),
    ({"s": "speak", "muted": True}, {}, ("speak", "대답하는 중", "누르면 멎는다")),       # 음소거면 말로는 못 멈춘다
    ({"s": "listen", "muted": True}, {}, ("mute", "음소거", "내 말이 안 들린다")),
    ({"s": "relink", "muted": True}, {}, ("relink", "다시 잇는 중", "0:06째 · 맡긴 일은 계속")),
    ({"s": "paused", "n_hand": 2}, {}, ("paused", "통화가 멎었다", "0:06째 · 맡긴 일 2")),
    ({"s": "paused", "by": "hidden"}, {}, ("paused", "통화가 멎었다", "화면이 가려져서 · 0:06째")),
])
def test_the_row_says_what_the_call_is_doing(st, o, want):
    f = _js(f"V.face(Object.assign({{t0: 1000, n_hand: 0}}, {json.dumps(st)}), Object.assign({{now: 135000, since: 129000}}, {json.dumps(o)}))")
    assert (f["k"], f["word"], f["sub"]) == want


@pytest.mark.parametrize("st, o, want", [
    ({}, {}, ("quiet", "듣는 중", "2:14")),
    ({}, {"noise": True}, ("noise", "듣는 중", "소음만 들린다")),
    ({"voice": True, "voice_at": 132000}, {"phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),
    ({"voice": True, "voice_at": 132000, "n_hand": 1}, {}, ("voice", "말이 들린다", "2:14 · 맡긴 일 1")),              # 데스크톱은 단추에 이름이 있어 시간을 둔다
    ({"voice": True, "voice_at": 131000}, {"phone": True, "noise": True}, ("stuck", "말이 들린다", "글이 안 나온다")),
    ({"voice": True, "voice_at": 100000}, {"since": 134000, "phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),    # 대답 중에 켜진 말소리의 4초는 듣기 시작한 때부터 센다
    ({"voice": True, "voice_at": 100000, "words": True}, {"phone": True}, ("words", "받아쓰는 중", "누르면 보낸다")),
    ({"miss": 1, "miss_at": 132000}, {}, ("miss", "못 들었다", "한 번 더 말한다")),
    ({"miss": 2, "miss_at": 132000}, {}, ("miss2", "못 들었다", "글로 써도 된다")),
    ({"miss": 1, "miss_at": 131000}, {}, ("quiet", "듣는 중", "2:14")),                                                  # 4초 서고 비킨다
    ({"miss": 1, "miss_at": 134000, "voice": True, "voice_at": 134500}, {"phone": True}, ("miss", "못 들었다", "한 번 더 말한다")),
    ({"miss": 1, "miss_at": 133500, "voice": True, "voice_at": 134000}, {"phone": True}, ("voice", "말이 들린다", "누르면 보낸다")),      # 다시 말하면 1.5초 뒤 비킨다
    ({"nosay_at": 134000}, {}, ("none", "듣는 중", "아직 말이 없다")),
    ({"nosay_at": 133000}, {}, ("quiet", "듣는 중", "2:14")),
])
def test_the_cell_says_whether_it_hears_me(st, o, want):
    f = _js(f"V.face(Object.assign({{s: 'listen', t0: 1000, n_hand: 0}}, {json.dumps(st)}), Object.assign({{now: 135000, since: 120000}}, {json.dumps(o)}))")
    assert (f["e"], f["word"], f["sub"]) == want
    assert f["k"] == "listen" and f["say"] == ("못 들었다" if "miss" in want[0] else "듣는 중"), "말소리와 소음이 오갈 때마다 읽으면 통화를 덮는다"
    assert (f["icon"], f["tone"]) == (("warning", "warn") if "miss" in want[0] else ("", ""))


# ── 맡긴 일을 기다리는 칸 ─────────────────────────────────────────────────
def _wait(w, st=None, o=None):
    w = {"k": "work", "what": "", "n": 1, "still": False, "tone": "drop", "at": 98000, **w}      # 37초 기다렸다
    return _js(f"V.face(Object.assign({{s: 'listen', t0: 1000, n_hand: 1, wait: {json.dumps(w)}}}, {json.dumps(st or {})}), Object.assign({{now: 135000, since: 120000, phone: true}}, {json.dumps(o or {})}))")


@pytest.mark.parametrize("w, want", [                      # 상태표의 줄마다 — (표지, 그림, 첫 줄, 시간, 둘째 줄, 색)
    ({"k": "queue"}, ("go", "", "시작하는 중", "0:37", "하던 일 끝내는 중", "ok")),
    ({"k": "wake"}, ("go", "", "시작하는 중", "0:37", "준비하는 중", "ok")),
    ({"what": "파일을 읽는 중"}, ("go", "", "확인 중", "0:37", "파일을 읽는 중", "ok")),
    ({}, ("go", "", "확인 중", "0:37", "생각하는 중", "ok")),
    ({"still": True, "what": "명령을 돌리는 중"}, ("still", "", "확인 중", "0:37", "명령을 돌리는 중", "ok")),
    ({"k": "queue", "at": 131001}, ("go", "", "시작하는 중", "0:03", "말해도 듣는다", "ok")),          # 맡긴 바로 뒤 4초
    ({"what": "파일을 읽는 중", "at": 131001}, ("go", "", "확인 중", "0:03", "말해도 듣는다", "ok")),
    ({"what": "파일을 읽는 중", "at": 131000}, ("go", "", "확인 중", "0:04", "파일을 읽는 중", "ok")),
    ({"k": "ask", "at": 134000}, ("", "rule", "내 차례", "", "카드를 누른다", "me")),
    ({"k": "ended"}, ("", "stop_circle", "일이 멈췄다", "", "다시 맡기면 된다", "bad")),
    ({"k": "limit"}, ("", "stop_circle", "일이 멈췄다", "", "계정 한도", "bad")),
    ({"k": "fail"}, ("", "stop_circle", "일이 멈췄다", "", "시작하지 못했다", "bad")),
    ({"k": "halt"}, ("", "stop_circle", "일이 멈췄다", "", "내가 멈췄다", "none")),
    ({"k": "unk"}, ("open", "", "상태 모름", "", "다시 알아보는 중", "none")),
    ({"k": "done"}, ("", "check_circle", "답이 나왔다", "", "곧 말한다", "ok")),
    ({"k": "done", "what": "답은 화면에 있다"}, ("", "check_circle", "답이 나왔다", "", "답은 화면에 있다", "ok")),
])
def test_the_cell_says_how_the_handed_work_is_going(w, want):
    f = _wait(w)
    assert (f["mark"], f["icon"], f["word"], f["time"], f["sub"], f["w"]) == want
    assert (f["k"], f["e"], f["tone"], f["n"]) == ("listen", "wait", "", 0), "칸은 그대로 「지금 보내기」다"


def test_waited_time_drops_its_seconds_at_ten_minutes_and_two_jobs_are_counted():
    got = _js("[0, -5000, 9999, 61000, 599999, 600000, 754000, 3600000].map(window.WDCallWait.gone)")
    assert got == ["0:00", "0:00", "0:09", "1:01", "9:59", "10분", "12분", "60분"]
    assert [_wait({"n": n})["n"] for n in (0, 1, 2, 3)] == [0, 0, 2, 3] and _wait({"k": "ask", "n": 2})["n"] == 0


@pytest.mark.parametrize("st, o, want", [                  # 차례 표 — 위가 이긴다
    ({"s": "paused"}, {}, "통화가 멎었다"), ({"s": "relink"}, {}, "다시 잇는 중"), ({"s": "dial"}, {}, "거는 중"),
    ({"s": "speak"}, {}, "대답하는 중"), ({"s": "think"}, {}, "생각하는 중"), ({"s": "think", "muted": True}, {}, "생각하는 중"),
    ({"voice": True, "voice_at": 134000}, {}, "말이 들린다"), ({"words": True}, {}, "받아쓰는 중"), ({"miss": 1, "miss_at": 134000}, {}, "못 들었다"),
    ({"nosay_at": 134000}, {}, "듣는 중"),
    ({}, {"noise": True}, "확인 중"), ({"muted": True}, {}, "확인 중"), ({"wait": None}, {}, "듣는 중"), ({"wait": None, "muted": True}, {}, "음소거"),
    ({"wait": {"k": "나중에 생긴 것"}}, {}, "듣는 중"),
])
def test_what_is_happening_now_wins_over_the_wait(st, o, want):
    f = _wait({}, st, o)
    assert f["word"] == want and ("w" in f) == (want == "확인 중")


def test_a_muted_wait_keeps_the_first_line_and_only_the_green_ones_give_up_the_second():
    f = _wait({"what": "파일을 읽는 중", "at": 134000}, {"muted": True})
    assert (f["k"], f["e"], f["word"], f["sub"], f["time"]) == ("mute", "", "확인 중", "내 말이 안 들린다", "0:01")
    assert [_wait({"k": k}, {"muted": True})["sub"] for k in ("ask", "ended", "unk", "done")] == ["카드를 누른다", "다시 맡기면 된다", "다시 알아보는 중", "곧 말한다"]


def test_only_the_first_line_is_read_out():
    a, b, c = _wait({}), _wait({"what": "파일을 읽는 중", "at": 1000, "n": 2}), _wait({}, {"voice": True, "voice_at": 134000})
    assert a["say"] == b["say"] == c["say"] == "확인 중. 말해도 듣는다" and a["first"] == b["first"] == c["first"] == "확인 중", "내가 말할 때마다 다시 읽지 않는다"
    assert [_wait({"k": k})["say"] for k in ("ask", "limit", "unk")] == ["내 차례. 카드를 누른다", "일이 멈췄다. 계정 한도", "상태 모름. 다시 알아보는 중"]
    assert _wait({}, {"miss": 1, "miss_at": 134000})["first"] == "못 들었다"


# ── 찾아보는 칸 ────────────────────────────────────────────────────────
LOOK = {"what": "이슈 목록", "tone": "drop", "at": 130000}


@pytest.mark.parametrize("st, want", [                     # (k, e, 표지, 첫 줄, 시간, 둘째 줄, 건수)
    ({}, ("think", "", "go", "찾아보는 중", "0:05", "이슈 목록", 0)),
    ({"look": {**LOOK, "what": "지난 기록", "at": 134900}}, ("think", "", "go", "찾아보는 중", "0:00", "지난 기록", 0)),      # 처음부터 무엇을 보는지다. 「말해도 듣는다」가 덮지 않는다
    ({"muted": True}, ("mute", "", "go", "찾아보는 중", "0:05", "내 말이 안 들린다", 0)),
    ({"wait": {"k": "work", "what": "파일을 읽는 중", "n": 2, "still": True, "tone": "drop", "at": 98000}, "n_hand": 2}, ("think", "", "go", "찾아보는 중", "0:05", "이슈 목록", 0)),
    ({"muted": True, "wait": {"k": "work", "what": "", "n": 1, "still": False, "tone": "drop", "at": 98000}}, ("mute", "", "go", "찾아보는 중", "0:05", "내 말이 안 들린다", 0)),
])
def test_the_cell_says_what_is_being_looked_up(st, want):
    f = _wait({}, {"s": "think", "wait": None, "look": LOOK, **st})
    assert (f["k"], f["e"], f["mark"], f["word"], f["time"], f["sub"], f["n"]) == want
    assert (f["w"], f["icon"], f["tone"], f["first"]) == ("ok", "", "", "찾아보는 중")
    assert f["say"] == "찾아보는 중. " + ("내 말이 안 들린다" if st.get("muted") else "말해도 듣는다"), "보는 것이 바뀔 때마다 읽으면 통화를 덮는다"


@pytest.mark.parametrize("st, want", [({"s": "speak"}, "대답하는 중"), ({"s": "relink"}, "다시 잇는 중"), ({"s": "paused"}, "통화가 멎었다"), ({"s": "listen"}, "확인 중"),
                                      ({"s": "listen", "voice": True, "voice_at": 134000}, "말이 들린다"), ({"s": "think", "look": None}, "생각하는 중")])
def test_looking_up_stands_only_while_it_thinks(st, want):
    assert _wait({}, {"look": LOOK, **st})["word"] == want


def test_the_screen_and_the_voice_use_the_same_words():
    """기다림의 낱말은 화면(`web/callwait.js`)과 목소리(`plugins/call/call_wait.py`)가 따로 쥔다. 플러그인은 싣지 않고 글자만 읽는다(층 경계)."""
    src = ast.parse((pathlib.Path(ui.__file__).parent / "plugins/call/call_wait.py").read_text(encoding="utf-8"))
    said = {n.value for n in ast.walk(src) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    shown = {k: _js(f"window.WDCallWait.show({{k: '{k}', what: '', at: 0}}, {{now: 9000}})") for k in ("queue", "wake", "work")}
    assert [v["sub"] for v in shown.values()] == ["하던 일 끝내는 중", "준비하는 중", "생각하는 중"]
    want = {v["sub"] for v in shown.values()} | {v["word"] for v in shown.values()}
    assert want - said == set()


def test_what_people_read_never_says_session():
    """통화 화면의 글에 「세션」이 없다 — 사람은 조수에게 말했다. 주석은 사람이 안 읽으니 걷고 잰다."""
    for src in (ui.CALLWAIT_JS, ui.CALL_JS, ui.CALLAUDIO_JS, ui.CALLBAR_JS, ui.TALKCALL_JS):
        code = re.sub(r"/\*.*?\*/", "", str(src), flags=re.S)
        assert [ln.strip()[:120] for ln in code.splitlines() if re.search("세션|전할게요|대요", ln)] == []
    rows = [str(r) for r in keytable.ROWS if "web/talkcall.js" in str(r)]
    seen = [str(getattr(talkview, n)) for n in dir(talkview) if n.startswith("CALL_")] + [talkview.call_slots()] + rows
    assert len(rows) >= 7 and [s[:160] for s in seen if "세션" in s] == []


def test_a_word_to_wait_never_stands_in_the_talk():
    x = _js("""(function(){ var T = {line: 1, lines: [1], s: 'answer', mean: [{t: 'x'}], heard: 'h', when: 1}, L = [{line: 1, who: 'me', text: 'h', done: true, at: 1}, {line: 2, who: 'call', kind: 'wait', text: '아직', done: true, said: 2, at: 2}];
      return [V.flow({lines: L, turns: [T]}, true).map(function(x){ return x.key; }), V.replied({lines: L}, 1), V.replied({lines: L.concat({line: 3, who: 'call', kind: 'answer', text: '네', done: true, said: 1})}, 1)]; })()""")
    assert x == [["t1"], False, True]


def test_noise_needs_a_second_and_a_half_and_survives_short_dips():
    x = _js("""(function(){ function run(l){ var m = {}, t = 1000; return l.map(function(v){ t += 120; return V.hum(m, v, t); }); }
      var on = [], dip = [], off = [], i; for (i = 0; i < 16; i++) { on.push(.4); dip.push(i % 5 === 4 ? 0 : .4); off.push(i % 10 > 4 ? 0 : .4); }
      return [run(on).indexOf(true), run(dip)[15], run(off).indexOf(true), run([0, 0, 0]).indexOf(true)]; })()""")
    assert x == [13, True, -1, -1]


def test_each_trouble_names_the_next_step():
    x = _js("""[V.trouble({err: 'mic'}, {app: true}), V.trouble({err: 'mic'}, {}), V.trouble({err: 'lost', n_hand: 1}, {linked: true}), V.trouble({err: 'lost'}, {linked: false}),
      V.trouble({err: 'engine', why: '통화 엔진이 아직 안 깔렸어요'}, {voice: true}), V.trouble({err: 'engine'}, {}),
      V.trouble({err: 'busy', other: {device: '데스크톱', iid: 20870, secs: 134}}, {phone: true}), V.trouble({err: 'other', why: '다른 이슈로 통화를 옮겼어요'}, {}), V.trouble({err: ''}, {})]""")
    assert "앱 권한" in x[0]["s"] and "주소 줄" in x[1]["s"] and x[0]["act"] == "again"
    assert x[2]["s"] == "30초 동안 다시 잇지 못했다. 맡긴 일 1건은 계속된다" and x[3]["s"] == "관제소에 닿지 못했다."
    assert (x[4]["act"], x[4]["s"]) == ("voice", "통화 엔진이 아직 안 깔렸어요. 차례로 주고받는 음성 대화는 된다") and x[5]["act"] == "again"      # 물러설 자리가 없으면 권하지 않는다
    assert (x[6]["b"], x[6]["s"], x[6]["name"], x[6]["act"]) == ("데스크톱에서 통화 중이다", "2:14째 · #20870", "이 폰으로 옮기기", "take")
    assert x[7]["s"] == "다른 이슈로 통화를 옮겼어요." and x[7]["name"] == "이 컴퓨터로 옮기기" and x[8] is None


def test_an_answer_is_escaped_and_shows_what_was_not_heard():
    x = _js("""[V.said({text: '<b>'}, true), V.said({text: '하나. 둘.', said: 3}, true), V.said({text: '하나. 둘.', said: 3}, false), V.said({text: '하나.', upto: 1}, false), V.said({text: '하나.', upto: 0}, false), V.said({text: '하나.', upto: 3}, false)]""")
    assert "&#60;b&#62;" in x[0]
    assert '하나.<span class="rest"> 둘.</span>' in x[1] and "cut" not in x[1] and "rest" not in x[2]
    assert "여기까지 말하고 멎었다" in x[3] and "말하기 전에 멎었다" in x[4] and "cut" not in x[5]


# ── 내 말 한 차례 ─────────────────────────────────────────────────────────
def _turn(o, env=None):
    t = {"line": 3, "lines": [3], "s": "hold", "mean": [{"t": "고친다", "k": ""}], "heard": "고쳐 줘", "exact": False, "typed": False, "due": None, "sub": "", "why": "", "mid": "", "of": 0, "when": 0, **o}
    return _js(f"V.turn({json.dumps(t)}, {json.dumps({'now': 100000, 'on': True, 'cards': True, **(env or {})})})")


CARD = [{"t": "배포한다", "k": "card"}]


@pytest.mark.parametrize("t, env, want", [                 # 상태 표(decisions.md)의 줄마다 — (첫 줄, 둘째 줄, 그림, 색, 단추, 고치나)
    ({"s": "hear", "mean": []}, {}, ("받아쓰는 중", "", "mic", "", "", False)),
    ({"s": "catch", "mean": []}, {}, ("알아듣는 중", "", "progress_activity", "", "", False)),
    ({"s": "answer"}, {}, ("바로 답한다", "", "call", "", "", True)),
    ({"s": "answer"}, {"answered": True}, ("답했다 · @", "", "call", "", "", True)),
    ({}, {}, ("곧 시작한다", "말로 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 105000}, {}, ("5초 뒤 시작한다", "말로 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 104001}, {}, ("5초 뒤 시작한다", "말로 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 99000}, {}, ("1초 뒤 시작한다", "말로 고칠 수 있다", "outbox", "go", "drop", True)),            # 서버의 다음 줄이 올 때까지 0초라고 하지 않는다
    ({"due": 105000, "sub": "fixed"}, {}, ("5초 뒤 시작한다", "뜻을 고쳐 새로 센다", "outbox", "go", "drop", True)),
    ({"due": -1}, {}, ("다시 듣고 시작한다", "말로 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 105000}, {"muted": True}, ("5초 뒤 시작한다", "누르면 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 105000}, {"on": False}, ("5초 뒤 시작한다", "누르면 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"due": 99000}, {"on": False}, ("곧 시작한다", "누르면 고칠 수 있다", "outbox", "go", "drop", True)),
    ({"s": "ask", "mean": CARD, "due": 105000}, {}, ("5초 뒤 카드로 묻는다", "누르기 전에는 안 한다", "rule", "me", "drop", True)),
    ({"mean": CARD, "due": 105000}, {}, ("5초 뒤 카드로 묻는다", "누르기 전에는 안 한다", "rule", "me", "drop", True)),
    ({"s": "redo", "due": 105000, "sub": "fixed", "of": 1}, {}, ("5초 뒤 바꿔 시작한다", "앞서 한 말 대신 한다", "outbox", "go", "drop", True)),
    ({"s": "talkover"}, {}, ("시작을 멈췄다", "지금 하는 말까지 듣는다", "outbox", "", "drop", True)),
    ({"s": "talkover", "sub": "reply"}, {}, ("시작을 멈췄다", "대답이 끝나면 새로 센다", "outbox", "", "drop", True)),
    ({"s": "fixing", "sub": "fixed"}, {}, ("시작을 멈췄다", "고치는 동안 시작 안 한다", "outbox", "", "drop", True)),
    ({"s": "held", "mean": [], "sub": "mean"}, {}, ("아직 시작 안 했다", "뜻을 못 적었다", "warning", "me", "give", True)),
    ({"s": "held", "sub": "missed"}, {}, ("아직 시작 안 했다", "방금 말을 놓쳤다", "warning", "me", "give", True)),
    ({"s": "held", "sub": "idle"}, {}, ("아직 시작 안 했다", "고치다 2분이 지났다", "warning", "me", "give", True)),
    ({"s": "sent"}, {}, ("맡았다 · @", "", "outbox", "", "halt", True)),
    ({"s": "sent", "mean": [], "sub": "raw"}, {}, ("맡았다 · @", "들린 말 그대로 갔다", "outbox", "", "halt", True)),
    ({"s": "swapsent"}, {}, ("아래 말로 바꿔 맡았다", "", "outbox", "", "", False)),
    ({"s": "fail", "why": "세션이 답하지 않는다"}, {}, ("시작하지 못했다", "세션이 답하지 않는다", "warning", "bad", "resend", True)),
    ({"s": "card"}, {}, ("말로는 답이 안 된다", "카드에서 누르면 된다", "rule", "me", "", True)),
    ({"s": "card"}, {"cards": False}, ("말로는 답이 안 된다", "카드에서 누르면 된다", "rule", "", "", True)),
    ({"s": "unclear", "mean": []}, {}, ("못 알아들었다", "다시 말하면 된다", "warning", "me", "", True)),
    ({"s": "unclear", "mean": [], "sub": "mean"}, {}, ("못 알아들었다", "뜻을 못 적었다. 다시 말하면 된다", "warning", "me", "", True)),
    ({"s": "noans", "mean": []}, {}, ("대답을 못 했다", "다시 말하면 된다", "warning", "me", "", True)),
    ({"s": "noans", "mean": []}, {"on": False}, ("대답을 못 했다", "다시 말하면 된다", "warning", "me", "", False)),      # 끝난 통화에는 다시 말할 데가 없다
    ({"s": "drop"}, {}, ("취소했다 · @", "", "undo", "", "", False)),
    ({"s": "keep"}, {}, ("안 바꿨다 · @", "앞서 한 말 그대로다", "undo", "", "", False)),
    ({"s": "swap"}, {}, ("시작 안 했다", "아래 말로 이어졌다", "undo", "", "", False)),
    ({"s": "over"}, {"on": False}, ("시작 안 했다", "통화가 끝났다", "undo", "", "", False)),
    ({"s": "cancel", "mean": []}, {}, ("위 말을 취소했다 · @", "", "undo", "", "", False)),
])
def test_the_next_line_of_every_state(t, env, want):
    v = _turn(t, env)
    assert (v["nx"], v["ns"], v["icon"], v["tone"], v["act"], v["pen"]) == want
    assert v["off"] == (t.get("s") in ("hear", "catch", "cancel"))


def test_what_was_heard_shows_its_tail_while_talking_and_its_kind_after():
    long = "가" * 90
    assert _turn({"s": "hear", "mean": [], "heard": long})["raw"] == "… " + "가" * 80
    assert _turn({"s": "unclear", "mean": [], "heard": long})["raw"] == long
    assert [_turn(o)["lab"] for o in ({}, {"exact": True}, {"exact": True, "typed": True})] == ["들린 말", "다시 들은 말", "고쳐 적음"]


def test_the_meaning_marks_only_what_changed_and_what_will_be_asked():
    x = _js("""[[{t: '<본다>', k: ''}, {t: '백업한다', was: '100%로', k: 'card'}, {t: '새로', was: '', k: ''}, {t: '', was: '빠졌다', k: ''}], [{t: '배포한다', k: 'card'}], []].map(function(m){
      return V.sayHtml(V.turn({s: 'hold', mean: m, heard: '들<은', due: null}, {on: true}), false); })""")
    assert x[0].count("mrow chg") == 3 and x[0].count("<s>") == 2 and "<s>100%로</s>" in x[0] and "<s>빠졌다</s></span></span>" in x[0]
    assert "&#60;본다&#62;" in x[0] and x[0].count("카드로 묻는다") == 1 and '<span class="rx"> 들&#60;은</span>' in x[0]
    assert "카드로 묻는다" not in x[1], "모두 물을 일이면 다음 줄이 말한다"
    assert "hd2" in x[2] and "mean" not in x[2]


def test_one_bubble_per_turn_at_its_last_line():
    x = _js("""(function(){ function T(o){ return Object.assign({lines: [o.line], s: 'answer', mean: [{t: 'x'}], heard: 'h' + o.line, when: 900}, o); }
      var L = [{line: 1, who: 'me', text: '이거', done: true, at: 1}, {line: 2, who: 'me', text: '고쳐 줘', done: true, at: 2}, {line: 3, who: 'call', text: '네', at: 3}, {line: 6, who: 'me', text: '또', done: false, at: 6}, {line: 7, who: 'me', text: '', at: 7}];
      function R(st, on){ return V.flow(st, on).map(function(x){ return [x.key, x.at, x.turn ? x.turn.s + ':' + x.turn.heard : x.line.text]; }); }
      return [R({lines: L, turns: [T({line: 2, lines: [1, 2]}), T({line: 5, s: 'sent'})]}, true), R({lines: L.slice(0, 2), turns: [T({line: 2, lines: [1, 2], s: 'hear', mean: []})]}, true), R({lines: L.slice(3), turns: []}, false)]; })()""")
    assert x[0] == [["t2", 2, "answer:h2"], [3, 3, "네"], ["t5", 900, "sent:h5"], ["t6", 6, "hear:또"]], "적어 고친 말은 줄 없이 와도 제 번호에 선다"
    assert x[1] == [["t2", 2, "hear:이거 고쳐 줘"]] and x[2] == [["t6", 6, "over:또"]]


def test_what_is_read_out_and_when():
    x = _js("""(function(){ var m = [{t: '본다'}, {t: '백업한다', was: '100%로'}], n = [{t: '본다'}]; function T(s, k, o){ return Object.assign({s: s, mean: k, due: null, sub: '', why: ''}, o); }
      return [V.news(T('catch', []), T('hold', n)), V.news(T('hold', n), T('hold', n, {due: 5000})), V.news(T('hold', n), T('hold', m)), V.news(T('hold', n), T('sent', n)), V.news(T('hold', n), T('drop', n)),
        V.news(T('hold', n), T('held', n, {sub: 'missed'})), V.news(T('hold', n), T('talkover', n)), V.news(T('hold', n), T('fail', n, {why: '안 받는다'})), V.news(T('catch', []), T('unclear', [])), V.news(null, T('sent', n))]; })()""")
    assert x == ["본다. 곧 시작한다", "", "뜻을 고쳤다. 백업한다", "맡았다", "취소했다", "아직 시작 안 했다. 방금 말을 놓쳤다", "", "시작하지 못했다. 안 받는다", "", "본다. 맡았다"]


@pytest.mark.parametrize("rows, lines, want", [
    ([[10], [20], [30]], [[15], [25], [40]], [1, 2, 3]),
    ([[10], [0], [30]], [[20]], [2]),                                       # 때가 없는 줄은 건너뛴다
    ([[10], [20, "9"], [30]], [[12], [20, "9"], [21]], [1, -1, 2]),         # 맡긴 말은 그 말풍선이 대신한다
    ([[10], [20, "9"], [30]], [[25], [26, "9"], [15]], [1, -1, 2]),         # 시계가 어긋나도 말의 차례는 지킨다
    ([], [[1], [2]], [0, 0]),
])
def test_live_lines_take_their_turn_between_server_rows(rows, lines, want):
    conv = lambda l: json.dumps([{"at": x[0], "mid": x[1] if len(x) > 1 else None} for x in l])
    assert _js(f"V.seats({conv(rows)}, {conv(lines)})") == want


def test_keys():
    x = _js("""[[{altKey: true, shiftKey: true, code: 'KeyC'}, false], [{altKey: true, code: 'KeyM'}, false], [{altKey: true, code: 'KeyM', key: 'ㅡ'}, true], [{altKey: true, ctrlKey: true, code: 'KeyM'}, true],
      [{key: 'Escape'}, true, true], [{key: 'Escape'}, true, false], [{altKey: true, code: 'KeyV'}, true], [{altKey: true, code: 'KeyV'}, false],
      [{altKey: true, code: 'Enter'}, true], [{altKey: true, code: 'NumpadEnter'}, true], [{altKey: true, code: 'Enter'}, false], [{altKey: true, shiftKey: true, code: 'Enter'}, true],
      [{ctrlKey: true, altKey: true, code: 'Enter'}, true], [{code: 'Enter'}, true]].map(function(a){ return V.keyOf(a[0], a[1], a[2]); })""")
    assert x == ["toggle", "", "mute", "", "stop", "", "voice", "", "send", "send", "", "", "", ""]
    y = _js("""[[{altKey: true, code: 'KeyX', key: 'ㅌ'}, {drop: true}], [{altKey: true, code: 'KeyX'}, {}], [{altKey: true, code: 'KeyU'}, {fix: true}], [{altKey: true, code: 'KeyU'}, {drop: true}], [{key: 'Escape'}, {pan: 'out'}],
      [{key: 'Enter', ctrlKey: true}, {pan: 'in'}], [{key: 'Enter', ctrlKey: true}, {pan: 'out'}], [{altKey: true, shiftKey: true, code: 'KeyX'}, {drop: true}]].map(function(a){ return V.keyOf(a[0], false, true, a[1]); })""")
    assert y == ["drop", "", "fix", "", "fixx", "fixok", "", ""], "끝난 통화가 마저 세는 동안에도 먹는다"


# ── 화면에 붙인 것 ────────────────────────────────────────────────────────
_PAGE = r"""
var LV = 0, opts = null, skew = 0, realNow = Date.now; Date.now = function(){ return realNow() + skew; };          /* `skew` 를 밀어 시간을 보낸다 */
var notes = [], log = [], fns = [], can = true, off = false, R, recCur = null, busy = false, store = {}, tabs = {};
function kv(o){ return {getItem: function(k){ return k in o ? o[k] : null; }, setItem: function(k, v){ o[k] = String(v); }}; }
window.localStorage = kv(store); window.sessionStorage = kv(tabs); window.innerWidth = 1280; window.addEventListener = function(){};
var CALL = {on: false, s: 'off', muted: false, iid: null, t0: 0, n_hand: 0, err: '', why: '', other: null, lines: [], turns: [], ended: 0};
var W = {can: function(){ return can; }, settle: function(){ log.push(['settle']); CALL.turns = []; }, state: function(){ return CALL; }, on: function(f){ fns.push(f); }, off: function(){}, level: function(){ return LV; },
  start: function(i, l, t, o){ log.push(['start', i, l, t]); opts = o; }, end: function(){ log.push(['end']); }, mute: function(b){ log.push(['mute', b]); set({muted: b}); }, pick: function(a){ log.push(['pick', a]); }, act: function(n, f){ log.push([n, f || null]); }};
window.WDCallTop = function(){ return W; };
function set(o){ Object.assign(CALL, o); fns.forEach(function(f){ f(CALL); }); }
doc.querySelector = function(s){ return doc.body.querySelector(s); };
doc.getElementById = function(id){ return doc.body.querySelector('#' + id); };
function vis(s){ var e = q(s); return !!e && !e.hidden; }
function press(s){ fire(q(s), 'click', {detail: 0}); }
function rows(h){ q('.sc-log').innerHTML = h; }
function order(){ return q('.sc-log').children.map(function(n){ return n.getAttribute('data-k') || (n.className.indexOf('cstart') >= 0 ? 'start' : (n.querySelector('.tx') || n.querySelector('.txt')).textContent); }); }
var top = new N('div'); doc.body.appendChild(top);
top.innerHTML = '<div id="sessionchat" class="talk" data-iid="7" data-call="1" data-cbarge="voice" data-cname="보미" data-cmiss="text" data-ctitle="#7 통화"><div class="sc-body"><div class="sc-frag"><div class="sc-log"></div></div></div>'
  + '<div class="tk-cerr" hidden></div><div class="tk-crule" hidden><button class="btn" data-cl="rule">알겠다</button></div><div class="tk-call" aria-label="통화" hidden></div>'
  + '<form class="sc-form"><textarea></textarea><button class="tk-callb" data-act="call" hidden>c</button><button class="tk-mic" data-act="voice">m</button></form></div>';
R = top.firstElementChild;
var lent = [];
R.scApi = {mark: function(el, k){ lent.push([el ? el.className : null, k]); }, body: q('.sc-body'), write: function(){ return off ? null : q('textarea'); }, refresh: function(){ log.push(['refresh']); }};
R.tkMenu = {note: function(n){ notes.push(n.t); }};
R.tkRec = {state: {cur: null}, busy: function(){ return busy; }, others: function(){ log.push(['others']); }, usable: function(){ return true; }};
R.setAttribute('data-cname', '보미<');
eval(WAIT); eval(SRC);
"""


def _run(body):
    return _node("var window = {}; var WAIT = " + json.dumps(ui.CALLWAIT_JS) + ", SRC = " + json.dumps(ui.TALKCALL_JS) + ";\n" + _EXT + _PAGE + "(async function(){ var out = {};\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_the_button_shows_only_when_a_call_can_be_made():
    got = _run("out.a = vis('.tk-callb'); off = true; fire(R, 'tk:frag'); out.locked = vis('.tk-callb'); off = false; can = false; fire(R, 'tk:frag'); out.cannot = vis('.tk-callb');"
               "can = true; fire(R, 'tk:frag'); press('.tk-callb'); out.log = log.slice(); busy = true; press('.tk-callb'); out.n = log.length;"
               "set({on: true, s: 'listen', iid: '8'}); out.elsewhere = [vis('.tk-callb'), vis('.tk-call')]; set({iid: '7'}); out.here = [vis('.tk-callb'), vis('.tk-call')];")
    assert (got["a"], got["locked"], got["cannot"]) == (True, False, False)
    assert got["log"] == [["others"], ["start", "7", "#7", False]] and got["n"] == 2, "녹음 중이면 걸지 않는다"
    assert got["elsewhere"] == [True, False] and got["here"] == [False, True]


def test_the_row_presses_and_the_first_time_rule():
    got = _run("set({on: true, s: 'dial', iid: '7', t0: 1}); out.dial = [vis('.tk-crule'), q('.cend').textContent]; set({s: 'speak'}); out.speak = [q('.cend').textContent, q('.chush').hidden];"
               "press('.chush'); out.guard = log.length; skew += 401; press('.chush'); press('[data-cl=mute]'); out.muted = q('[data-cl=mute]').getAttribute('aria-pressed'); press('[data-act=voice]'); press('[data-cl=rule]'); out.rule = [vis('.tk-crule'), store['talk:crule']];"
               "set({s: 'paused'}); out.paused = [!!q('[data-cl=mute]'), !!q('[data-cl=resume]')]; press('.cend'); out.log = log; out.notes = notes;")
    assert got["dial"][0] is True and got["dial"][1].endswith("그만") and got["speak"][0].endswith("끝내기") and got["speak"][1] is False
    assert got["guard"] == 0, "뜻이 막 바뀐 칸은 누름을 먹는다"
    assert got["muted"] == "true" and got["rule"] == [False, "1"] and got["paused"] == [False, True]
    assert got["log"] == [["stop", None], ["mute", True], ["end"]] and got["notes"] == ["통화 중이다. 끝낸 뒤에 쓸 수 있다"]


def test_the_middle_cell_is_one_button_through_every_state():
    got = _run("""function look(){ var b = q('.chush'); return [b.getAttribute('data-cl'), b.hidden, b.getAttribute('aria-label'), q('.tk-call').getAttribute('data-e'), q('.cw>b').textContent, q('[role=status]').textContent]; }
      set({on: true, s: 'listen', iid: '7', t0: Date.now()}); var node = q('.chush'); out.quiet = look(); set({voice: true, voice_at: Date.now()}); out.voice = look(); set({words: true}); out.words = look();
      node.focus(); set({s: 'think'}); out.think = look(); out.kept = doc.activeElement === node; out.off = node.getAttribute('aria-disabled'); skew += 500; press('.chush'); out.none = log.length;
      set({s: 'speak'}); out.speak = look(); set({s: 'listen', voice: false, words: false, miss: 1, miss_at: Date.now()}); out.miss = look(); out.same = q('.chush') === node && doc.activeElement === node;
      press('.chush'); out.early = log.length; skew += 401; press('.chush'); out.log = log.slice(); doc.activeElement = doc.body; set({s: 'think'}); out.gone = q('.chush').hidden;
      out.name = q('.tk-call').getAttribute('aria-label'); out.start = order(); out.html = q('.cstart').innerHTML;""")
    assert got["quiet"] == ["send", False, "지금 보내기", "quiet", "듣는 중", "듣는 중"]
    assert got["voice"][3:] == ["voice", "말이 들린다", "듣는 중"] and got["words"][3:] == ["words", "받아쓰는 중", "듣는 중"]
    assert got["think"][:3] == ["", False, "생각하는 중"] and got["kept"] and got["off"] == "true" and got["none"] == 0, "초점을 쥔 칸은 뜻이 없어도 안 사라진다"
    assert got["speak"][:3] == ["stop", False, "대답하는 중 — 누르면 멎는다"] and got["miss"][3:] == ["miss", "못 들었다", "못 들었다"]
    assert got["same"] and got["early"] == 0 and got["log"] == [["send", None]] and got["gone"]
    assert got["name"] == "통화 · 보미<" and "통화 시작 · 보미&amp;#60;" in got["html"], "이름은 글자로만 선다"


def test_the_waiting_cell_keeps_its_button_lends_its_dot_and_reads_once():
    got = _run("""function look(){ var r = q('.tk-call'); return [r.getAttribute('data-e'), r.getAttribute('data-w'), q('.cw>b').textContent, q('.cg').textContent, q('.cl').textContent, q('[role=status]').textContent, q('.chush').getAttribute('data-cl'), q('.chush').getAttribute('aria-label')]; }
      function W(o){ return Object.assign({k: 'work', what: '파일을 읽는 중', n: 2, still: false, tone: 'drop', at: Date.now() - 37000}, o); }
      set({on: true, s: 'listen', iid: '7', t0: Date.now(), wait: W()}); out.a = look(); var st = q('[role=status]'); st.textContent = '읽음'; set({wait: W({what: '명령을 돌리는 중', still: true})}); out.b = look(); set({voice: true, voice_at: Date.now()}); out.v = look().slice(0, 6);
      set({voice: false, muted: true}); out.m = look(); set({muted: false, wait: W({k: 'unk', what: ''})}); out.u = look(); set({wait: W({k: 'ask', what: ''})}); out.k = look(); set({wait: null}); out.n = look(); set({wait: W()}); set({on: false, s: 'off'}); out.lent = lent;""")
    assert got["a"] == ["wait", "ok", "확인 중", "0:37 · 2건", "파일을 읽는 중", "확인 중. 말해도 듣는다", "send", "지금 보내기"]
    assert got["b"][4:6] == ["명령을 돌리는 중", "읽음"] and got["v"] == ["voice", None, "말이 들린다", "", "0:00", "읽음"], "활동이 바뀌거나 내가 말해도 다시 안 읽는다"
    assert got["m"][1:] == ["ok", "확인 중", "0:37 · 2건", "내 말이 안 들린다", "읽음", "", "확인 중"]
    assert got["u"][1:6] == ["none", "상태 모름", "", "다시 알아보는 중", "상태 모름. 다시 알아보는 중"]
    assert got["k"][1:6] == ["me", "내 차례", "", "카드를 누른다", "내 차례. 카드를 누른다"] and got["n"][:6] == ["quiet", None, "듣는 중", "", "0:00", "듣는 중"]
    assert got["lent"] == [["mk", "go"], ["mk", "still"], [None, ""], ["mk", "still"], ["mk", "open"], [None, ""], ["mk", "go"], [None, ""]]


def test_alt_enter_sends_from_the_text_box_only_while_listening():
    got = _run("""function key(o){ return fire(q('textarea'), 'keydown', Object.assign({altKey: true, code: 'Enter', key: 'Enter'}, o)).defaultPrevented; }
      out.off = key(); set({on: true, s: 'listen', iid: '7'}); out.on = key(); out.rep = key({repeat: true}); set({s: 'think'}); out.think = key(); set({s: 'listen', muted: true}); out.muted = key(); out.log = log;
      out.held = fire(q('.chush'), 'keydown', {key: 'Enter', code: 'Enter', repeat: true}).defaultPrevented;""")
    assert got == {"off": False, "on": True, "rep": True, "think": True, "muted": True, "log": [["send", None]], "held": True}


def test_the_miss_setting_goes_with_the_dial():
    assert _run("""q('.sc-frag').setAttribute('data-sig', '{"hold":3}'); press('.tk-callb'); out.o = opts;""")["o"] == {"miss": "text", "hold": 3000,
        "card": {"kind": "issue", "who": "보미<", "title": "#7 통화", "path": "/issues/7/talk"}}


def test_the_app_is_told_who_and_where_the_call_is():
    """알림에 설 것 — 거는 자리마다(단추, 다시 걸기, 옮기기, 글쇠). 조수의 대화는 `sec` 이고 제목에 번호가 없다."""
    got = _run("""R.setAttribute('data-role', 'temp'); R.setAttribute('data-ctitle', '임시 조수'); window.WD_BASE = '/w'; var c = [];
      press('.tk-callb'); c.push(opts.card); opts = null; set({iid: '7', err: 'hold', why: '녹음 중이라 걸 수 없다', t0: 1}); press('[data-cl=again]'); c.push(opts.card); opts = null;
      set({err: 'busy', t0: 2, other: {device: '폰'}}); press('[data-cl=take]'); c.push(opts.card); opts = null; R.tkCall.toggle(); c.push(opts.card); out.c = c;""")
    assert got["c"] == [{"kind": "sec", "who": "보미<", "title": "임시 조수", "path": "/w/issues/7/talk"}] * 4


def test_a_held_call_has_no_mute_and_waits_for_the_earphone_with_one_button():
    got = _run("""function keys(){ return Array.prototype.filter.call(q('.tk-call').querySelectorAll('button'), function(b){ return b.className !== 'chush'; }).map(function(b){ return b.getAttribute('data-cl'); }); }
      function look(){ var r = q('.tk-call'); return [keys(), q('.cw>b').textContent, q('.cl').textContent, r.getAttribute('data-w'), r.getAttribute('data-h'), q('[role=status]').textContent]; }
      set({on: true, app: true, ear: 'Buds', mic: 'ear', mic_at: 1, s: 'listen', iid: '7', t0: Date.now()}); out.live = keys(); set({s: 'paused', hold: 'rec', hold_at: Date.now()}); out.rec = look();
      fire(q('textarea'), 'keydown', {altKey: true, code: 'KeyM', key: 'm'}); set({hold: 'phone'}); out.phone = look(); set({hold: 'ear', hold_at: Date.now() - 20000}); out.ear = look(); press('[data-cl=speaker]');
      set({s: 'relink', hold: '', broke_at: Date.now() - 48000}); out.net = look(); out.log = log; set({app: false, s: 'paused', by: 'hidden'}); out.plain = look();""")
    assert got["live"] == ["mute", "type", "end"]
    assert got["rec"] == [["type", "end"], "잠시 멎었다", "녹음 중", "me", "rec", "잠시 멎었다. 녹음 중"] and got["phone"][1:3] == ["잠시 멎었다", "다른 통화 중"] and got["phone"][5] == "잠시 멎었다. 다른 통화 중"
    assert got["ear"] == [["speaker", "end"], "이어폰 끊김", "0:20 · 2분까지", "me", "ear", "이어폰 끊김"]
    assert got["net"] == [["mute", "type", "end"], "다시 잇는 중", "0:48 · 2분까지", "bad", "net", "다시 잇는 중"]
    assert got["log"] == [["pick", "speaker"]], "멎은 동안 Alt+M 은 아무 일도 없다"
    assert got["plain"][:5] == [["resume", "end"], "통화가 멎었다", "화면이 가려져서 · 0:00째", None, None]


@pytest.mark.parametrize("st,o,want", [
    ({}, {}, "이어폰 마이크"), ({"mic": "phone"}, {}, "폰 마이크"), ({"mic_no": 134000, "mic_at": 134000}, {}, "못 바꿨다"), ({}, {"noise": True}, "이어폰 마이크"), ({"s": "think"}, {}, "이어폰 마이크"),
    ({"wait": {"k": "work", "what": "", "n": 1, "at": 100000}}, {}, "이어폰 마이크"), ({"wait": {"k": "ask", "what": "", "n": 1, "at": 100000}}, {}, "카드를 누른다"),
    ({"muted": True}, {}, "내 말이 안 들린다"), ({"s": "speak"}, {}, "말하거나 누르면 멎는다"), ({"words": True}, {"phone": True}, "누르면 보낸다"),
    ({"mic_at": 131000}, {}, "2:14"), ({"ear": ""}, {}, "2:14"), ({"app": False}, {}, "2:14"),
])
def test_four_seconds_after_a_change_the_second_line_names_the_mic(st, o, want):
    base = {"s": "listen", "t0": 1000, "n_hand": 0, "app": True, "ear": "Buds", "mic": "ear", "mic_at": 131001}
    assert _js(f"V.face({json.dumps({**base, **st})}, Object.assign({{now: 135000, since: 129000}}, {json.dumps(o)}))")["sub"] == want


def test_the_first_time_rule_stands_once_more_for_a_call_the_app_holds():
    got = _run("""function r(){ return [vis('.tk-crule'), q('.tk-crule').classList.contains('app')]; }
      store['talk:crule'] = '1'; set({on: true, s: 'dial', iid: '7', asking: true}); out.ask = r(); set({asking: false, app: true}); out.app = r(); press('[data-cl=rule]'); out.shut = [vis('.tk-crule'), store['talk:crule:app']];
      set({on: false, s: 'off', app: false}); set({on: true, s: 'dial', app: true}); out.again = r(); set({on: false, s: 'off', app: false}); set({on: true, s: 'dial'}); out.plain = r();""")
    assert got == {"ask": [False, False], "app": [True, True], "shut": [False, "1"], "again": [False, True], "plain": [False, False]}


def test_a_refused_call_says_why_and_when_it_can_be_made():
    for why in ("녹음 중이라 걸 수 없다", "다른 통화 중이라 걸 수 없다"):
        x = _js(f"V.trouble({{err: 'hold', why: '{why}'}}, {{phone: true}})")
        assert (x["icon"], x["quiet"], x["b"], x["s"], x["act"], x["name"]) == ("warning", True, why, "끝나면 걸 수 있다", "again", "다시 걸기")


def test_live_lines_stand_in_the_flow_until_the_server_folds_them():
    got = _run("""rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="b" data-at="50"></div>');
      set({on: true, s: 'listen', iid: '7', t0: 20, lines: [{line: 1, who: 'me', text: '해 줘', done: true, at: 30}, {line: 2, who: 'call', text: '맡길게요', done: true, at: 60}, {line: 3, who: 'me', text: '', at: 61}]});
      out.a = order(); var node = q('.sc-log').children[2];
      rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="b" data-at="50"></div><div class="ln" data-k="c" data-at="70"></div>'); R.tkCall.place(); out.b = order(); out.same = q('.sc-log').children[2] === node;
      CALL.turns = [{line: 1, lines: [1], s: 'sent', mean: [], heard: '해 줘', mid: 'x', due: null, sub: '', why: '', when: 30}]; rows('<div class="ln" data-k="a" data-at="10"></div><div class="ln" data-k="m:x" data-at="30"></div><div class="ln" data-k="c" data-at="70"></div>'); R.tkCall.place(); out.c = order();
      set({on: false, s: 'off'}); out.kept = order().length; out.refreshed = log.some(function(l){ return l[0] === 'refresh'; });
      rows('<div class="ln" data-k="a" data-at="10"><button data-cf="4"></button></div>'); R.tkCall.place(); out.d = order();""")
    assert got["a"] == ["a", "start", "해 줘", "b", "통화 답 맡길게요"] and got["b"] == ["a", "start", "해 줘", "b", "통화 답 맡길게요", "c"] and got["same"] is True
    assert got["c"] == ["a", "start", "m:x", "통화 답 맡길게요", "c"]
    assert got["kept"] == 5 and got["refreshed"] and got["d"] == ["a"]


def test_a_closed_trouble_stays_closed_and_a_new_one_shows():
    got = _run("set({iid: '7', err: 'lost', t0: 5}); out.a = vis('.tk-cerr'); press('[data-cl=shut]'); out.b = vis('.tk-cerr'); set({}); out.c = vis('.tk-cerr'); set({err: 'busy', t0: 9, other: {device: '폰'}}); out.d = vis('.tk-cerr');"
               "press('[data-cl=take]'); out.log = log; set({iid: '8'}); out.e = vis('.tk-cerr');")
    assert [got[k] for k in "abcde"] == [True, False, False, True, False] and ["start", "7", "#7", True] in got["log"]
