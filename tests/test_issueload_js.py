"""web/issueload.js 순수 부분(이슈 #20268) — 알약 문턱(0.3·2.0)·글·툴팁·응답 해석·행 하나 고치기. node 위 빈 창(`var window = {}`)으로
`window.wdIssueLoad.pure` 만 부른다(test_perf_js.py 와 같은 방식). 행 고치기는 가짜 행(`querySelector`·`insertBefore` 만 아는 객체)으로 잰다.
화면 연결(5초 받기·목록 갈림 뒤 다시 칠하기)은 사본 콘솔에서 잰다. node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import flow
import flow_view as fv
import ui
from test_flow_page import _issue, _rows


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — issueload.js 동작 검사를 건너뛴다")
    js = "var window = {};\n" + str(ui.ISSUELOAD_JS) + "\nvar P = window.wdIssueLoad.pure;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30, env={**os.environ, "TZ": "Asia/Seoul"})
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_loads_without_a_document():
    assert _run("return Object.keys(P).sort();") == ["badge", "issueOf", "patchCell", "patchRow", "plan"]


def test_badge_thresholds():
    """0.3코어 밑은 안 낸다(0.29 는 null, 0.3 은 낸다). 2.0 부터 주의 색 `wr`, 1.9 는 아니다. 글은 소수 한 자리."""
    got = _run("return [P.badge({cpu: 0.29, gate: 0, n: 3}, false), P.badge({cpu: 0.3, gate: 0, n: 3}, false),"
               " P.badge({cpu: 1.96, gate: 0, n: 3}, false), P.badge({cpu: 2.0, gate: 0, n: 3}, false), P.badge({cpu: 2.44, gate: 0.4, n: 5}, false)];")
    assert got[0] is None
    assert got[1]["text"] == "0.3코어" and got[1]["cls"] == ""
    assert got[2]["text"] == "2.0코어" and got[2]["cls"] == ""       # 문턱은 반올림 전 값으로 잰다
    assert got[3]["text"] == "2.0코어" and got[3]["cls"] == "wr"
    assert got[4]["text"] == "2.4코어" and got[4]["cls"] == "wr"


def test_badge_low_only_and_low_with_cpu():
    """낮춘 이슈는 값이 작아도 선다 — 값이 문턱 밑이면 「낮춤」만, 문턱 이상이면 「2.4코어 · 낮춤」. 값 없는 응답(info 없음)도 낮춤은 선다."""
    got = _run("return [P.badge({cpu: 0.1, gate: 0, n: 2}, true), P.badge({cpu: 2.4, gate: 0, n: 2}, true), P.badge(undefined, true), P.badge(undefined, false)];")
    assert got[0]["text"] == "낮춤" and got[0]["cls"] == "" and got[0]["tip"].endswith("낮춘 이슈 — 되돌리기는 행 시트")
    assert got[1]["text"] == "2.4코어 · 낮춤" and got[1]["cls"] == "wr"
    assert got[2]["text"] == "낮춤" and "프로세스 0개" in got[2]["tip"]
    assert got[3] is None


def test_badge_says_unknown_for_a_pc_it_could_not_read():
    """세션이 있는 PC 를 못 읽었으면 빈칸이 아니라 「모름」이다(이슈 #20676). PC 마다의 몫은 툴팁에 선다."""
    got = _run("return [P.badge(undefined, false, 'w1'), P.badge({cpu: 1.2, gate: 0, n: 3, pcs: {w2: 0.7}}, true, 'w1'),"
               " P.plan({state: 'ready', issues: {}, low: [], unknown: {'5': 'w1'}}, ['5', '6'])];")
    assert got[0]["text"] == "모름" and got[0]["tip"].startswith("w1 의 값을 못 읽었다")
    assert got[1]["text"] == "1.2코어 · 낮춤 · 모름" and "w2 0.7코어" in got[1]["tip"]
    assert got[2]["5"]["text"] == "모름" and got[2]["6"] is None


def test_badge_tip_with_and_without_gate():
    """툴팁 — 세션과 워크트리 몫은 cpu 에서 게이트 몫을 뺀 값이고, 게이트 몫이 0 이면 그 마디를 뺀다."""
    got = _run("return [P.badge({cpu: 2.4, gate: 0.6, n: 7}, false).tip, P.badge({cpu: 1.2, gate: 0, n: 3}, false).tip,"
               " P.badge({cpu: 1.2, gate: 0.01, n: 3}, false).tip];")
    assert got[0] == "이 이슈 프로세스 7개 · 세션과 워크트리 1.8코어 · 머지 게이트 0.6코어 · 5초 표본"
    assert got[1] == "이 이슈 프로세스 3개 · 세션과 워크트리 1.2코어 · 5초 표본"
    assert got[2] == got[1]                                           # 0.05 밑 게이트는 한 자리 글로 0.0 이라 마디를 안 낸다


def test_issue_of_and_plan():
    """행 열쇠 `issue-<번호>` 와 자식 행 `kid-<부모>-<번호>` 만 번호로 읽는다. `ready` 만 풀이하고, 응답에 없는 이슈는 null(알약을 지운다), 낮춘 이슈는 값이 없어도 선다."""
    got = _run("var r = {state: 'ready', issues: {'5': {cpu: 1.5, gate: 0, n: 2}, '6': {cpu: 0.1, gate: 0, n: 1}}, low: [6, 9]};"
               "return [P.issueOf('issue-12'), P.issueOf('sess-ab'), P.issueOf('issue-x'), P.issueOf(null),"
               " P.issueOf('kid-3-44'), P.issueOf('kid-3'), P.plan(r, ['5', '6', '7', '9']), P.plan({state: 'measuring'}, ['5']), P.plan({state: 'off'}, ['5']), P.plan(null, ['5'])];")
    assert got[:6] == ["12", None, None, None, "44", None]
    got = got[2:]
    p = got[4]
    assert p["5"]["text"] == "1.5코어" and p["6"]["text"] == "낮춤" and p["7"] is None and p["9"]["text"] == "낮춤"
    assert got[5:] == [None, None, None]                              # ready 가 아니면 있던 알약을 그대로 둔다


_FAKE = r"""
function El(tag){ this.tag = tag; this.attrs = {}; this.parentNode = null; this.nextSibling = null; this.kids = []; }
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.insertBefore = function(n, ref){
  var i = ref ? this.kids.indexOf(ref) : this.kids.length; this.kids.splice(i, 0, n); n.parentNode = this;
  this.kids.forEach(function(k, j, a){ k.nextSibling = a[j + 1] || null; });
};
El.prototype.removeChild = function(n){ this.kids.splice(this.kids.indexOf(n), 1); n.parentNode = null; this.kids.forEach(function(k, j, a){ k.nextSibling = a[j + 1] || null; }); };
function mkRow(withId){
  var t = new El('span'), id = new El('span'), txt = new El('#text');
  if (withId) t.insertBefore(id, null); t.insertBefore(txt, null);
  var row = {ownerDocument: {createElement: function(x){ return new El(x); }}, t: t, id: id,
    querySelector: function(s){
      if (s === '.wf-t > .id') return withId ? id : null;
      if (s === '.wf-t > .wf-ld') return t.kids.filter(function(k){ return k.tag === 'span' && k !== id; })[0] || null;
      return null;
    }};
  return row;
}
"""


def test_patch_row_insert_update_remove():
    """알약은 번호 바로 뒤에 한 번만 서고, 값이 바뀌면 그 자리에서 고치고, null 이면 걷는다. 같은 값이면 속성을 다시 쓰지 않는다."""
    body = (_FAKE + "var row = mkRow(true), b1 = P.badge({cpu: 2.5, gate: 0, n: 2}, false), b2 = P.badge({cpu: 0.5, gate: 0, n: 2}, false);"
            "P.patchRow(row, b1); var el = row.t.kids[1], first = [row.t.kids.length, el.attrs['class'], el.attrs['data-t'], el.attrs.role, row.t.kids[0] === row.id];"
            "var writes = 0, set = el.setAttribute; el.setAttribute = function(k, v){ writes++; return set.call(el, k, v); };"
            "P.patchRow(row, b1); var same = writes;"
            "P.patchRow(row, b2); var second = [row.t.kids.length, row.t.kids[1] === el, el.attrs['class'], el.attrs['data-t']];"
            "P.patchRow(row, null); var gone = row.t.kids.length;"
            "P.patchRow(row, null);"
            "var noid = mkRow(false); P.patchRow(noid, b1);"
            "return {first: first, same: same, second: second, gone: gone, noid: noid.t.kids.length};")
    got = _run(body)
    assert got["first"] == [3, "wf-ld wr", "2.5코어", "img", True]
    assert got["same"] == 0
    assert got["second"] == [3, True, "wf-ld", "0.5코어"]
    assert got["gone"] == 2
    assert got["noid"] == 1                                           # 번호 칸이 없는 행(세션 행 등)에는 달지 않는다


def test_issues_page_inlines_script_after_flow(monkeypatch):
    """`/issues` 쪽은 알약 스크립트를 FLOW_JS 곁에 한 번 싣는다 — 목록 조각(`data-pane=list`)보다 뒤, 받는 주소는 접두 자리(`WDB`)를 지나지 않은 개인 모드 글자 그대로."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    h = fv.render_page("TOK")
    assert h.count(ui.ISSUELOAD_JS) == 1
    assert h.index('data-pane="list"') < h.index(ui.FLOW_JS) < h.index(ui.ISSUELOAD_JS)
    assert "fetch('/issues/load'" in h
