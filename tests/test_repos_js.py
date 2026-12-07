"""web/repos.js 의 판정 함수(이슈 #20028 판 1 작업 3) — 주소 조각 열쇠, 답을 받을 판 고르기, 접이 이름, 답의 성패, 알림 글.

`tests/test_mq_js.py` 와 같은 방식이다: node 에 최소 가짜를 두고 스크립트를 실어 `window.esqRepos` 를 부른다."""
import json
import re
import shutil
import subprocess

import pytest

import ui


def call(expr, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — repos.js 동작 검사를 건너뛴다")
    js = ("var noop=function(){};var document={addEventListener:noop,readyState:'loading',querySelectorAll:function(){return []}};"
          "var location={hash:''};var window={addEventListener:noop};" + str(ui.REPOS_JS) + "\nvar R=window.esqRepos;" + pre
          + "\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_주소_조각에서_저장소_키를_읽는다():
    got = call("['#repo-edge','repo-a-b2','#repo-%65dge','#repo-','#unpicked','','#repo-a\"]','#repo-%E0%A4%A','#lane-edge'].map(R.hashKey)")
    assert got == ["edge", "a-b2", "edge", "", "", "", "", "", ""]


VIEWS = """
function k(key){return {key:key,querySelector:function(){return key===null?null:{getAttribute:function(){return key}}}}}
function doc(list){return {querySelectorAll:function(sel){doc.sel=sel;return list}}}
"""


def test_끝난_답은_그_저장소를_보이는_판만_바꾼다():
    """점검하는 사이 다른 행을 열었으면(판에는 `bb`) `aa` 의 답은 아무 판도 안 바꾼다. 안 고른 이슈 판(폼 없음)도 마찬가지다."""
    got = call("[[k('aa')],[k('bb')],[k(null)],[],[k('bb'),k('aa')]].map(function(l){return R.views(doc(l),'aa').map(function(v){return v.key})})",
               VIEWS)
    assert got == [["aa"], [], [], [], ["aa"]]


def test_닫힌_판과_시트는_아예_안_본다():
    """닫힌 판은 `hidden`, 닫힌 시트는 `.on` 이 없을 뿐 글이 남아 있다 — 고르개가 그 둘을 빼야 끝난 답이 닫힌 것을 손대지 않는다."""
    sel = call("(R.views(doc([]),'aa'),doc.sel)", VIEWS).split(",")
    assert sel == [".rp-panel:not([hidden]) .rs-k", ".sheet.on .rs-k"]
    js = re.sub(r"/\*.*?\*/", "", str(ui.REPOS_JS), flags=re.S)
    checks = js[js.index("var on={}"):js.index("var req=null")]                        # 점검 — 끝난 답이 판을 여는 일은 없다
    assert "function checkAll" in checks and "esqRowPanel" not in checks and "esqSheet" not in checks


def test_접이_이름은_수가_바뀌어도_같다():
    got = call("[R.foldName('사람 없이 도는 일 5'),R.foldName('사람 없이 도는 일 12 '),R.foldName('검사 결과 원문','선언이 깨졌다'),R.foldName(null)]")
    assert got == ["사람 없이 도는 일", "사람 없이 도는 일", "선언이 깨졌다|검사 결과 원문", ""]


def test_답의_성패():
    cases = [{"ok": True, "key": "aa", "list": "<x>", "net": True, "toast": "됐다"},
             {"ok": True, "key": "aa", "list": "<x>", "net": False, "toast": "못 닿음"},
             {"ok": False, "key": "aa", "list": "<x>", "toast": "처음 점검하지 못했다"},
             {"ok": True, "key": "bb", "list": "<x>", "toast": ""}, {"ok": False}, None]
    got = call(f"{json.dumps(cases)}.map(function(d){{return R.outcome(d,'aa')}})")
    assert [(g["ok"], g["net"], g["say"]) for g in got] == [
        (True, True, "됐다"), (True, False, "못 닿음"), (False, True, "처음 점검하지 못했다"),
        (False, True, "점검하지 못했다"), (False, True, "점검하지 못했다"), (False, True, "점검하지 못했다")]


def test_모두_점검의_알림은_하나다():
    a, far, bad = ({"name": "가", "ok": True, "net": True}, {"name": "나", "ok": True, "net": False},
                   {"name": "다", "ok": False, "net": True})
    got = call(f"{json.dumps([[a, a], [a, far, bad], [bad], []])}.map(R.tally)")
    assert got == ["2곳 점검했다", "2곳 점검했다. GitHub 에 못 닿은 1곳은 받아 둔 선언으로 봤다. 다 점검하지 못했다",
                   "다 점검하지 못했다", ""]


# ── 걸음(판 3) ────────────────────────────────────────────────────────

DONE, STEP, REFUSED = {"ok": True, "key": "aa", "list": "<x>"}, {"ok": True, "step": "<s>"}, {"ok": False, "step": "<s>", "error": "까닭"}


def verdicts(cases):
    got = call(f"{json.dumps(cases)}.map(function(c){{return R.verdict(c[0],c[1],c[2])}})")
    return [(g["act"], g["why"]) for g in got]


def test_걸음의_답은_보낸_때_보이던_것이_그대로일_때만_받는다():
    assert verdicts([[STEP, False, True], [REFUSED, True, True], [{"ok": False, "error": "막힘"}, False, True]]) == [
        ("step", ""), ("step", ""), ("tell", "막힘")]
    assert verdicts([[STEP, False, False], [{"ok": False, "error": "막힘"}, False, False], [None, False, False]]) == [("", "")] * 3


def test_쓰기의_답은_떠난_뒤에도_버리지_않는다():
    """이미 일어난 일이라 목록은 새로 하고, 안 됐으면 알림으로 말한다."""
    assert verdicts([[DONE, True, True], [DONE, True, False], [REFUSED, True, False]]) == [("done", ""), ("done", ""), ("say", "까닭")]


def test_끊기면_읽기와_쓰기를_다르게_말한다():
    assert verdicts([[None, False, True], [None, True, True], [None, True, False], [{}, True, True]]) == [
        ("tell", "연결이 끊겼다. 다시 누른다"), ("tell", "연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다"),
        ("say", "연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다"), ("tell", "하지 못했다. 다시 누른다")]


def test_쓰는_길을_안다():
    import repos_steps
    got = call(f"{json.dumps([*repos_steps.PATHS, '/wd/c/abc/repos/add', '/repos/check', ''])}.map(R.writes)")
    assert got == [False, False, True, True, True, False, True, True, False, False]


def test_확인_칸은_목록_끝이_바닥_칸_위로_보여야_열린다():
    assert call("[[700,650],[659,650],[658,650],[100,650]].map(function(a){return R.ended(a[0],a[1])})") == [False, False, True, True]
