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
    js = "var window = {};\n" + str(ui.CALLBAR_JS) + "\nvar P = window.wdCallBar.pure;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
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
