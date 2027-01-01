"""web/calldial.js(이슈 #20896) — 아이디어 통화를 거는 자리가 언제 서고, 통화가 끊길 때 무엇을 묻나. 순수 부분은 node 위 가짜 창으로 부르고, 누름과 창은
`tests/live/ideacall.mjs --only entry,busy,swap` 이 브라우저로 잰다."""
import json
import re
import shutil
import subprocess

import pytest

import keytable
import plugin_registry
import ui


def _run(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — calldial.js 동작 검사를 건너뛴다")
    js = "var window = {};\n" + str(ui.CALLDIAL_JS) + "\nvar P = window.wdCallDial.pure;\nconsole.log(JSON.stringify(" + expr + "));"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _kind(st, want, sec=False):
    return _run(f"P.kind({json.dumps(st)},{json.dumps(want)},{json.dumps(sec)})")


def test_it_asks_only_when_an_idea_call_is_on_one_side():
    issue, idea = {"on": True, "iid": "5", "s": "listen"}, {"on": True, "idea": True, "iid": 0, "s": "quiet"}
    assert _kind(issue, "idea") == "issue" and _kind(issue, "idea", True) == "sec" and _kind(idea, "issue") == "idea"
    assert _kind(issue, "issue") == "" and _kind(idea, "idea") == ""          # 이슈에서 이슈로는 지금 그대로, 아이디어 통화 중이면 그 통화로 간다
    assert _kind({"on": False}, "idea") == "" and _kind(dict(idea, s="park"), "issue") == "" and _kind(dict(idea, s="ending"), "issue") == ""


def test_a_left_idea_asks_even_in_an_idea_call():
    """「통화하기」는 늘 새 통화다 — 끝낸 뒤 10초에만 안 묻는다(판 2, 시안 5.3절)."""
    idea = {"on": True, "idea": True, "iid": 0, "s": "quiet"}
    assert _kind(idea, "from") == "idea" and _kind(dict(idea, s="park"), "from") == "" and _kind(dict(idea, s="ending"), "from") == ""
    assert _kind({"on": True, "iid": "5", "s": "listen"}, "from") == "issue" and _kind({"on": True, "iid": "5", "s": "listen"}, "from", True) == "sec"


def test_the_words_of_the_small_window():
    """시안 5.3절의 글 그대로다. 조수와의 통화는 번호로 부르지 않는다."""
    assert _run('P.words("issue",{iid:20871,n_hand:0})') == {"b": "#20871 통화 중이다", "s": "통화는 한 번에 하나만 한다", "a": ["그 통화 열기", "끝내고 새로 걸기"]}
    assert _run('P.words("issue",{iid:20871,n_hand:2}).s') == "끝내도 맡긴 일은 계속된다"
    assert _run('P.words("sec",{iid:7}).b') == "조수와 통화 중이다"
    assert _run('P.words("idea",{})') == {"b": "아이디어 통화 중이다", "s": "끝내면 말한 것은 정리해 남긴다", "a": ["하던 통화 열기", "끝내고 새로 걸기"]}
    assert _run('P.words("idea",{keep:true}).s') == "끝내면 말한 것은 남겨 둔다"


def test_shift_c_is_read_by_its_place_on_the_board():
    hit = lambda edit=False, **e: _run(f"P.hit({json.dumps({'code': 'KeyC', 'shiftKey': True, **e})},{{edit:{json.dumps(edit)}}})")
    assert hit(key="C") and hit(key="ㅊ")
    assert not hit(edit=True) and not hit(shiftKey=False) and not hit(altKey=True) and not hit(ctrlKey=True) and not hit(isComposing=True) and not hit(code="KeyV")


class _Call:
    def available(self):
        return True


class _Idea:
    def keep(self, call):
        return ""


CELL = r'<button type="button" class="fabact" data-idea-call><span class="msr"[^>]*>call</span><span class="fabn">아이디어 통화</span></button>'


@pytest.mark.parametrize("have,stands", [({}, False), ({"call": _Call()}, False), ({"idea_call": _Idea()}, False), ({"call": _Call(), "idea_call": _Idea()}, True)])
def test_entries_stand_only_where_an_idea_call_can_be_made(monkeypatch, have, stands):
    monkeypatch.setattr(plugin_registry, "PROVIDERS", have)
    fab = ui.fab_html()
    assert bool(re.search(CELL, fab)) is stands and ui.idea_on() is stands and ("data-idea-on" in ui.call_tag()) is stands
    if stands:
        assert fab.index("data-app-rec") < fab.index("data-idea-call") < fab.index("data-app-photo")          # 폰의 칸 차례(같은 order)


def test_the_key_is_listed_only_there():
    row = next(r for r in keytable.ROWS if r.keys == ("Shift", "C"))
    assert row.grp == "어디서나" and row.d == "아이디어 통화" and row.when == "link[data-idea-on]" and "link[data-idea-on]" in ui.CALLDIAL_JS
