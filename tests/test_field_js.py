"""web/field.js 의 판정(이슈 #20028 판 2) — 칸의 값에서 단추 글, 「열기」 제출인가, 안내 칸을 정한다. node 에 최소 가짜를 두고
`window.esqField.plan` 을 부른다(`tests/test_repos_js.py` 와 같은 방식). 화면에 옮기는 몫은 브라우저로 잰다."""
import json
import shutil
import subprocess

import pytest

import ui

DATA = {"repos": {"aa": {"at": "Alpha에서 시작", "to": "Alpha 로"}, "bb": {"at": "관제소에서 시작", "to": "관제소로"}},
        "issues": {"2026-11-24 한빛 은행": {"id": 7, "key": "aa", "live": False, "href": "/issues/7", "head": "#7 이 이미 있다",
                                        "say": {"bb": "글7"}},
                   "2026-11-24 산곳": {"id": 8, "key": "aa", "live": True, "href": "/issues/8", "head": "#8 세션이 살아 있다",
                                     "say": {"bb": "글8"}}}}


def plan(site, date, key):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — field.js 동작 검사를 건너뛴다")
    js = ("var document={querySelector:function(){return null}},window={};" + str(ui.FIELD_JS)
          + f"\nconsole.log(JSON.stringify(window.esqField.plan({json.dumps(DATA)},{json.dumps(site)},{json.dumps(date)},{json.dumps(key)})));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_저장소를_안_고르면_잠긴다():
    got = plan("한빛 은행", "2026-11-24", "")
    assert (got["off"], got["say"], got["note"]) == (True, "저장소를 고르면 시작한다", None)


@pytest.mark.parametrize("site,date,key,say", [
    ("", "2026-11-24", "bb", "관제소에서 시작"), ("새곳", "2026-11-24", "bb", "관제소에서 시작"),
    ("한빛 은행", "2026-11-25", "bb", "관제소에서 시작"), ("한빛 은행", "", "bb", "관제소에서 시작"),
    ("한빛 은행", "2026-11-24", "aa", "Alpha에서 시작")])
def test_값이_안_갈리면_조용하다(site, date, key, say):
    assert plan(site, date, key) == {"icon": "support_agent", "say": say, "off": False, "open": False, "note": None}


def test_값이_다르면_무엇이_바뀌는지_말한다():
    got = plan("  한빛   은행 ", "2026-11-24", "bb")                              # 안쪽 공백은 서버처럼 하나로 본다
    assert got["note"] == {"head": "#7 이 이미 있다", "text": "글7", "href": "", "keep": "안 바꾸고 #7 열기"}
    assert (got["say"], got["open"]) == ("관제소에서 시작", False)


def test_산_세션이_있으면_띄운다고_말하지_않는다():
    got = plan("산곳", "2026-11-24", "bb")
    assert (got["icon"], got["say"], got["open"]) == ("edit", "관제소로 바꾸고 #8 열기", True)
    assert got["note"] == {"head": "#8 세션이 살아 있다", "text": "글8", "href": "/issues/8", "keep": "안 바꾸고 #8 열기"}
    got = plan("산곳", "2026-11-24", "aa")                                       # 바꿀 것이 없으면 열기만 한다
    assert (got["icon"], got["say"], got["open"], got["note"]) == ("support_agent", "#8 열기", True, None)


# ── 골라 닫기(이슈 #20243 판 3 작업 17, 판단 37·38·52) — `window.esqFieldWin.pure` ─────────────────

_CLOSER = r"""
var P=window.esqFieldWin.pure,clock=0,timers=[],sent=[],backs=[],dones=[];
function set(f,ms){timers.push({f:f,at:clock+ms,on:true});return timers.length-1;}
function clear(i){if(timers[i])timers[i].on=false;}
function tick(ms){clock+=ms;timers.forEach(function(t){if(t.on&&t.at<=clock){t.on=false;t.f();}});}
var ANSWER=%(answer)s;
var ITEMS=%(items)s;
function mk(){return P.closer({items:ITEMS,now:function(){return clock;},set:set,clear:clear,
  send:function(iid,was){sent.push(iid+':'+was);return Promise.resolve(ANSWER[iid]||{ok:true});},
  back:function(it,j,js){backs.push([it.id,j.said||'',!!j.page].concat(js.length>1?[js.map(function(x){return !!x.ok;})]:[]));},
  done:function(it){dones.push(it.id);}});}
var c=mk(),out={};
%(steps)s
setTimeout(function(){out.sent=sent;out.backs=backs;out.dones=dones;console.log(JSON.stringify(out));},20);
"""


ITEMS = [{"id": "7", "calls": [["7", "doing"]]}, {"id": "8", "calls": [["8", "open"]]}]


def run_js(steps, answer=None, items=None):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — field.js 동작 검사를 건너뛴다")
    js = ("var document={querySelector:function(){return null}},window={};" + str(ui.FIELD_JS)
          + _CLOSER % {"answer": json.dumps(answer or {}), "steps": steps, "items": json.dumps(items or ITEMS)})
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_plan_counts_the_unwrapped_among_the_picked():
    got = run_js("out.plan=P.plan([{id:'1',wrapped:false},{id:'2',wrapped:true},{id:'3',wrapped:false}],['3','2']);")
    assert got["plan"] == {"ids": ["2", "3"], "unwrapped": 1}           # 행 차례, 고른 둘 가운데 마무리 안 한 창 하나


def test_grace_counts_down_ten_seconds():
    got = run_js("out.g=[P.grace(1000,1000),P.grace(1001,1000),P.grace(10999,1000),P.grace(11000,1000),P.grace(20000,1000)];")
    assert got["g"] == [10, 10, 1, 0, 0]


def test_undo_within_ten_seconds_sends_nothing():
    got = run_js("tick(9999);out.undo=c.undo();tick(5000);out.again=c.undo();")
    assert (got["undo"], got["again"], got["sent"], got["dones"]) == (True, False, [], [])


def test_after_ten_seconds_each_row_is_sent_once():
    got = run_js("tick(9999);out.early=sent.length;tick(1);tick(20000);out.undo=c.undo();c.flush();")
    assert got["early"] == 0 and got["sent"] == ["7:doing", "8:open"] and got["dones"] == ["7", "8"]
    assert got["undo"] is False                                          # 보낸 뒤에는 되돌리기가 없다


def test_hidden_page_sends_at_once():
    got = run_js("tick(1000);c.flush();out.n=sent.length;tick(20000);")
    assert got["n"] == 2 and got["sent"] == ["7:doing", "8:open"]       # 가려지면 바로, 10초 뒤에 또 보내지 않는다


def test_refused_answer_puts_the_row_back():
    got = run_js("tick(10000);", answer={"8": {"ok": False, "said": "그새 바뀌었다"}})
    assert got["dones"] == ["7"] and got["backs"] == [["8", "그새 바뀌었다", False]]
    got = run_js("tick(10000);", answer={"7": {"ok": False, "page": True}})
    assert got["backs"] == [["7", "", True]] and got["dones"] == ["8"]  # 판 밖 등록 경고 — 화면이 이슈로 가는 링크를 단다


def test_bodies_carry_no_end_kind():
    got = run_js("out.close=P.form({state:'done',was:'doing',fmt:'json',token:'t k'});"
                 "out.reopen=P.form({state:'doing',was:'done',fmt:'json',token:'t'});")
    assert got["close"] == "state=done&was=doing&fmt=json&token=t%20k" and "end=" not in got["close"]
    assert got["reopen"] == "state=doing&was=done&fmt=json&token=t"


def test_partly_closed_window_tells_which_generation_went_through():
    """세대 둘 가운데 하나만 받아지면 거절 손에 세대별 답이 간다 — 화면은 받아진 세대를 닫는 목록에서 뺀다(리뷰 M2)."""
    got = run_js("tick(10000);", answer={"31": {"ok": False, "said": "그새 바뀌었다"}},
                 items=[{"id": "31", "calls": [["30", "doing"], ["31", "doing"]]}])
    assert got["sent"] == ["30:doing", "31:doing"] and got["backs"] == [["31", "그새 바뀌었다", False, [True, False]]]


def test_sent_is_null_before_and_a_promise_after_flush():
    """늦은 되돌리기(리뷰 M3)가 다시 열기를 보내기 끝에 잇는다 — 보내기 전 `sent()` 는 null, 보낸 뒤는 답이 다 온 Promise."""
    got = run_js("out.before=c.sent();tick(10000);out.undo=c.undo();c.sent().then(function(){out.after=dones.length;});")
    assert got["before"] is None and got["undo"] is False and got["after"] == 2
