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


def test_clock_counts_minutes():
    assert _run("return [P.mmss(0), P.mmss(9.9), P.mmss(61), P.mmss(3600), P.mmss(-3)];") == ["0:00", "0:09", "1:01", "60:00", "0:00"]


class _Prov:
    def available(self):
        return True


def test_the_shells_and_pages_that_can_call_carry_the_strip(monkeypatch):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", {"call": _Prov()})
    tag = ui.call_tag()
    assert ui.addr(ui.CALLBAR_CSS_URL) in tag and tag.index(ui.addr(ui.CALLBAR_CSS_URL)) < tag.index(ui.addr(ui.CALL_JS_URL))
    assert "window.wdCallBar" in ui.CALL_ASSET_JS and ui.CALL_ASSET_JS.index("window.wdCall=") < ui.CALL_ASSET_JS.index("window.wdCallBar")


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
