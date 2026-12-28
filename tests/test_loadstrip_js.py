"""web/loadstrip.js(이슈 #20769)의 순수 판정 — 받은 답 합치기 `wdLoadStrip.pure.join`. 칸이 올린 답, 다른 창의 저장된 답, 껍데기가 스스로 물은
답이 한 값으로 모인다. 띠의 셈(`strip`·`seats`)은 test_fabload_js.py 가 잰다."""
import json

import ui
from test_fresh_js import _node

NOW = 1_800_000_000_000


def _join(held, info):
    return _node("var window = {};\n" + ui.FABLOAD_JS + "\n" + ui.LOADSTRIP_JS
                 + "\nvar NOW = %d;\nconsole.log(JSON.stringify(window.wdLoadStrip.pure.join(%s, %s, NOW)));" % (NOW, json.dumps(held), json.dumps(info)))


def _h(v=None, t=None, since=None, lost=None):
    return {"v": v, "t": t, "since": since, "lost": lost}


def test_it_needs_the_pure_part_of_fabload():
    assert _node("var window = {};\n" + ui.LOADSTRIP_JS + "\nconsole.log(JSON.stringify(window.wdLoadStrip === undefined));") is True


def test_a_later_answer_wins_and_ends_the_failure():
    assert _join(_h("옛", NOW - 9000, NOW - 5000), {"v": "새", "t": NOW - 1000, "lost": None}) == _h("새", NOW - 1000)
    assert _join(_h(), {"v": "새", "t": NOW, "lost": None}) == _h("새", NOW)


def test_an_answer_without_load_is_an_answer():
    # 옛 서버와 링크 표의 답에는 `load` 가 없다 — 값을 지우고 때는 남는다(띠가 없다)
    assert _join(_h("옛", NOW - 9000), {"t": NOW - 1000}) == _h(None, NOW - 1000)


def test_an_earlier_or_future_answer_is_ignored():
    held = _h("지금", NOW - 1000, NOW - 500)
    assert _join(held, {"v": "옛", "t": NOW - 9000, "lost": None}) == held
    assert _join(held, {"v": "앞날", "t": NOW + 1, "lost": None}) == held
    assert _join(_h(), {"v": None, "t": None, "lost": None}) == _h()


def test_a_failure_starts_at_its_first_moment():
    assert _join(_h("값", NOW - 90000), {"v": "값", "t": NOW - 90000, "lost": 60000})["since"] == NOW - 60000
    # 이미 적은 때가 이르면 둔다, 새것이 이르면 당긴다
    assert _join(_h("값", NOW - 90000, NOW - 70000), {"t": None, "lost": 60000})["since"] == NOW - 70000
    assert _join(_h("값", NOW - 90000, NOW - 50000), {"t": None, "lost": 60000})["since"] == NOW - 60000


def test_a_failure_never_starts_before_the_last_answer():
    # 오래 못 받은 칸의 소식이 와도 다른 칸이 방금 받은 답보다 앞서 실패했다고 하지 않는다
    assert _join(_h("값", NOW - 3000), {"t": NOW - 90000, "lost": 80000}) == _h("값", NOW - 3000, NOW - 3000, 80000)


def test_a_clock_that_went_back_does_not_hold_the_old_answer():
    """폰 시계가 뒤로 가면 든 답의 때가 앞날이 된다 — 그대로 두면 그 때가 올 때까지 새 답을 모두 버린다."""
    ahead = _h("옛", NOW + 3_600_000, NOW + 3_500_000)
    assert _join(ahead, {"v": "새", "t": NOW - 10, "lost": None}) == _h("새", NOW - 10)
    assert _join(ahead, {"t": None, "lost": None}) == _h("옛")


def test_the_same_failure_length_told_again_is_not_a_new_failure():
    """묻기를 쉬는 동안(가려짐) 칸은 옛 실패 길이를 그대로 들고 있다 — 돌아와 다시 말해도 「못 읽음」을 앞당기지 않는다."""
    assert _join(_h("값", NOW - 700000, None, 55000), {"v": "값", "t": NOW - 700000, "lost": 55000})["since"] is None
    assert _join(_h("값", NOW - 700000, None, 55000), {"v": "값", "t": NOW - 700000, "lost": 60000})["since"] == NOW - 60000


def test_join_does_not_touch_what_it_was_given():
    out = _node("var window = {};\n" + ui.FABLOAD_JS + "\n" + ui.LOADSTRIP_JS + "\nvar h = {v: 1, t: 5, since: 6}, n = window.wdLoadStrip.pure.join(h, {v: 2, t: 7}, 9);"
                "\nconsole.log(JSON.stringify([h, n]));")
    assert out == [{"v": 1, "t": 5, "since": 6}, {"v": 2, "t": 7, "since": None}]
