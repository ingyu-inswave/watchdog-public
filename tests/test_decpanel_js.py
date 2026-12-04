"""web/decpanel.js 의 순수 함수(이슈 #2349 Task 5, 판단 53·80·81·82) — 주 단추 글·잠금(`label`)과 판 폼의 값 → POST 목록(`posts`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqDecPanel` 을 부른다
(test_decide_js.py 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결은 글자 단언으로만 잰다(라이브 손짓은 Task 9)."""
import json
import shutil
import subprocess
import urllib.parse

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — decpanel.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}};
var window = {addEventListener: noop};
"""


def _call(expr):
    src = str(ui.DECPANEL_JS)
    return _node(_HARNESS + src + "\nvar P = window.esqDecPanel;\nconsole.log(JSON.stringify(" + expr + "));")


def _label(blocks):
    return _call(f"P.label({json.dumps(blocks)})")


def _posts(meta, entries, token="T", iid=7, back="now"):
    out = _call(f"P.posts({json.dumps(meta)}, {json.dumps(entries)}, {json.dumps(token)}, {iid}, {json.dumps(back)})")
    return [(p["action"], urllib.parse.parse_qsl(p["data"])) for p in out]


_B = {"kind": "bundle", "n": 2, "picked": 2, "prop": True, "changed": False, "sq": False, "text": False}


def test_label_single_bundle():
    assert _label([_B]) == {"text": "제안대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, picked=1, prop=False)]) == {"text": "물음 2개 중 1개 골랐다", "disabled": True}
    assert _label([dict(_B, sq=True)]) == {"text": "현 상태 유지로 답하기", "disabled": False}


def test_label_single_opt_has_no_count():
    assert _label([dict(_B, kind="opt", n=1, picked=1)]) == {"text": "제안대로 답하기", "disabled": False}
    assert _label([dict(_B, kind="opt", n=1, picked=0, prop=False)]) == {"text": "물음 1개 중 0개 골랐다", "disabled": True}


def test_label_free_text():
    free = {"kind": "free", "n": 1, "picked": 0, "prop": False, "changed": False, "sq": False}
    assert _label([dict(free, text=False)]) == {"text": "답 보내기", "disabled": True}
    assert _label([dict(free, text=True)]) == {"text": "답 보내기", "disabled": False}


def test_label_many():
    assert _label([_B, _B]) == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    assert _label([_B, dict(_B, picked=0)]) == {"text": "답하기 (결정 2 중 1)", "disabled": False}
    assert _label([dict(_B, picked=0), dict(_B, picked=1)]) == {"text": "답하기 (결정 2 중 0)", "disabled": True}
    assert _label([_B, dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (결정 2)", "disabled": False}


_M11 = {"did": "11", "kind": "bundle", "prop": "b", "sq": "", "nq": 2, "def": {"b0": "0", "b1": "1"}}
_M12 = {"did": "12", "kind": "opt", "prop": "2", "sq": "3", "nq": 1, "def": {"opt": "2"}}
_TB = [["token", "T"], ["back", "now"]]


def test_posts_accept_proposals_when_untouched():
    got = _posts([_M11], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["note", ""]])
    assert len(got) == 1
    action, data = got[0]
    assert action == "/issues/7/decisions/accept-proposals"
    assert ("d", "11:b") in data and ("token", "T") in data and ("back", "now") in data
    raw = _call(f"P.posts({json.dumps([_M11])}, {json.dumps(_TB + [['d11_b0', '0'], ['d11_b1', '1']])}, 'T', 7, 'now')")
    assert "d=11%3Ab" in raw[0]["data"]


def test_posts_answer_when_changed():
    got = _posts([_M11], _TB + [["d11_b0", "1"], ["d11_b1", "0"]])
    assert got == [("/decisions/11/answer", [("token", "T"), ("back", "now"), ("b0", "1"), ("b1", "0")])]
    got = _posts([_M11], _TB + [["d11_b0", "1"], ["d11_b1", "0"], ["note", "고칠 곳"]])
    assert ("note", "고칠 곳") in got[0][1]
    # 제안 그대로여도 덧붙인 글이 있으면 answer 로 간다 — accept-proposals 는 글을 못 싣는다
    got = _posts([_M11], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["note", "왜"]])
    assert got[0][0] == "/decisions/11/answer" and ("note", "왜") in got[0][1]


def test_posts_status_quo_and_single_text():
    got = _posts([_M12], _TB + [["d12_opt", "2"], ["d12_sq", "3"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("back", "now"), ("opt", "3"), ("sq", "1")])]
    got = _posts([_M12], _TB + [["d12_opt", "2"], ["note", "왜"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("back", "now"), ("opt", "2"), ("text", "왜")])]
    free = {"did": "13", "kind": "free", "prop": "", "sq": "", "nq": 1, "def": {}}
    got = _posts([free], _TB + [["d13_text", " 이렇게 "]])
    assert got == [("/decisions/13/answer", [("token", "T"), ("back", "now"), ("text", "이렇게")])]
    assert _posts([free], _TB + [["d13_text", "  "]]) == []


def test_posts_mixed_two_decisions():
    m14 = {"did": "14", "kind": "opt", "prop": "", "sq": "", "nq": 1, "def": {}}
    got = _posts([_M11, _M12, m14], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["d12_opt", "1"]])
    assert [a for a, _ in got] == ["/issues/7/decisions/accept-proposals", "/decisions/12/answer"]
    assert ("d", "11:b") in got[0][1] and ("d", "14:") not in got[0][1]
    assert ("opt", "1") in got[1][1]


def test_posts_base_prefix():
    out = _call(f"P.posts({json.dumps([_M12])}, {json.dumps(_TB + [['d12_opt', '1']])}, 'T', 7, 'now', '/wd')")
    assert out[0]["action"] == "/wd/decisions/12/answer"


def test_decpanel_wiring():
    js = str(ui.DECPANEL_JS)
    for s in ("[data-dp-go]", "esqSwipe.defer(", "posts:", "{s}초 안에 되돌리기", "esqRowPanel.open(",
              "손댈 것을 다 끝냈다", "data-dirty", "esqRecent.add(", "window.nxRefetch", "rp-gone",
              "이미 답했다 — 다른 곳에서", "결정 다시 열기", "new URLSearchParams("):
        assert s in js, s


def test_posts_carry_their_decision_ids():
    """리뷰 I2(a) — POST 마다 그 POST 가 답하는 결정 id 를 단다. 일부만 받아졌을 때 받아진 결정을 다시 보내지 않는 데 쓴다."""
    m14 = {"did": "14", "kind": "opt", "prop": "", "sq": "", "nq": 1, "def": {}}
    out = _call(f"P.posts({json.dumps([_M11, _M12, m14])}, "
                f"{json.dumps(_TB + [['d11_b0', '0'], ['d11_b1', '1'], ['d12_opt', '1'], ['d14_opt', '2']])}, 'T', 7, 'now')")
    assert [p["dids"] for p in out] == [[11], [12], [14]]


def test_decpanel_partial_failure_wiring():
    """리뷰 I2(a) — 엔진의 onFail({sent, left}) 를 받아 받아진 결정을 기억하고(`gone`), 손댈 것을 다시 받는다. 다시 누르면
    받아진 결정은 POST 목록에서 뺀다 — `handle_answer` 는 열린 결정인지 보지 않는다(`bin/issue-answer` 가 답한 결정을 고쳐
    답하는 길이라 서버에서 막지 않았다)."""
    js = str(ui.DECPANEL_JS)
    for s in ("onFail:function(r){", "gone[d]=1", "filter(function(m){return !gone[+m.did];})",
              "dids:q.dids", "window.nxRefetch(document.querySelector('.nw-todo[data-src]'))"):
        assert s in js, s


_M15 = {"did": "15", "kind": "opt", "prop": "3", "sq": "3", "nq": 1, "def": {}}


def test_status_quo_proposal_counts_as_proposal():
    """리뷰 I1 — 제안이 현 상태 유지(서버가 그 상자를 미리 켠다)면 주 단추는 서버 `go_label` 과 같은 「현 상태 유지로 답하기」,
    결정 여럿이면 「제안대로」에 들고, 덧붙인 글이 없으면 accept-proposals 로 `d=15:3` 을 보낸다."""
    en = _TB + [["d15_sq", "3"]]
    one = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(en)})])")
    assert one == {"text": "현 상태 유지로 답하기", "disabled": False}
    en2 = en + [["d11_b0", "0"], ["d11_b1", "1"]]
    two = _call(f"P.label([P.state({json.dumps(_M11)}, {json.dumps(en2)}), P.state({json.dumps(_M15)}, {json.dumps(en2)})])")
    assert two == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    got = _posts([_M15], en)
    assert got == [("/issues/7/decisions/accept-proposals", [("token", "T"), ("back", "now"), ("d", "15:3")])]
    got = _posts([_M15], en + [["note", "왜"]])
    assert got == [("/decisions/15/answer", [("token", "T"), ("back", "now"), ("opt", "3"), ("sq", "1"), ("text", "왜")])]
    # 상자를 끄면 아무것도 안 고른 것이다 — 잠긴다
    off = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(_TB)})])")
    assert off == {"text": "물음 1개 중 0개 골랐다", "disabled": True}
