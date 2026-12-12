"""web/myreq.js 의 순수 판단(이슈 #20161 판 1 작업 7·8) — 보기 고르기, 막힌 저장소 대체, 조각 주소, 봤음 알림 글, 밀기 판정.

`tests/test_repos_js.py` 와 같은 방식이다: node 에 최소 가짜 `window`·`document`·`location` 을 두고 스크립트를 실어
`window.WDReq` 를 부른다. 화면 붙이기는 `document` 가 진짜 DOM 이 아니면(가짜에 `querySelector` 가 없다) 건너뛴다. 실제 손짓·키는
라이브 하네스(작업 10)가 잰다. node 가 없으면 건너뛴다."""
import json
import re
import shutil
import subprocess

import pytest

import ui


def call(expr, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — myreq.js 동작 검사를 건너뛴다")
    js = ("var noop=function(){};var location={hash:'',search:'',pathname:'/requests'};"
          "var window={addEventListener:noop,location:location};" + pre + "\n" + str(ui.MYREQ_JS)
          + "\nvar W=window.WDReq;\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_pick_view_order():
    assert call("[W.pickView('res',null),W.pickView('',null),W.pickView('','res'),W.pickView('x','sent'),W.pickView('sent','res')]") \
        == ["res", "sent", "res", "sent", "sent"]


def test_pick_view_ignores_unknown_stored_value():
    assert call("[W.pickView('','zz'),W.pickView(null,undefined)]") == ["sent", "sent"]


def test_ls_survives_throwing_storage():
    pre = "Object.defineProperty(window,'localStorage',{get:function(){throw new Error('SecurityError')}});"
    assert call("(W.LS.setItem('a','1'),W.LS.getItem('a'))", pre) == "1"
    assert call("(W.LS.setItem('a','1'),W.LS.removeItem('a'),W.LS.getItem('a'))", pre) is None


def test_ls_uses_real_storage_when_it_works():
    pre = "var box={};window.localStorage={getItem:function(k){return k in box?box[k]:null},setItem:function(k,v){box[k]=String(v)},removeItem:function(k){delete box[k]}};"
    assert call("(W.LS.setItem('wd.requests.view','res'),[box['wd.requests.view'],W.LS.getItem('wd.requests.view')])", pre) == ["res", "res"]


def test_urls():
    assert call("W.rowsUrl('/x/requests/rows',{view:'res',band:'new',all:1})") == "/x/requests/rows?view=res&band=new&all=1"
    assert call("W.itemUrl('/requests/item','s:12')") == "/requests/item?key=s%3A12"
    assert call("W.seenText(20158)") == "#20158 결과를 봤음으로 뒀다"


def test_rows_url_drops_empty_values_and_encodes():
    assert call("W.rowsUrl('/requests/rows',{view:'sent',band:'',all:0,before:'',q:''})") == "/requests/rows?view=sent"
    assert call("W.rowsUrl('/requests/rows',{view:'sent',before:'2026-12-01'})") == "/requests/rows?view=sent&before=2026-12-01"
    assert call("W.rowsUrl('/requests/rows',{view:'res',q:'#20132 배포 a&b'})") \
        == "/requests/rows?view=res&q=%2320132%20%EB%B0%B0%ED%8F%AC%20a%26b"


def test_storage_is_touched_only_through_ls():
    """기기 저장소는 `LS` 막이 하나로만 부른다(R3-10) — 파일 안 `localStorage` 글자는 그 정의 한 곳이다."""
    js = re.sub(r"/\*.*?\*/", "", str(ui.MYREQ_JS), flags=re.S)
    assert js.count("localStorage") == 1
    assert "'wd.requests.view'" in js



def test_swipe_of():
    assert call("[W.swipeOf({view:'res',seen:'/s',talk:'/t'},'l').kind, W.swipeOf({view:'res',seen:'',talk:'/t'},'l').kind,"
                " W.swipeOf({view:'res',seen:'',talk:'/t'},'r').kind, W.swipeOf({view:'sent',seen:'/s',talk:'/t'},'l').kind]") \
        == ["seen", "stop", "talk", "stop"]


def test_swipe_of_sent_right_is_talk():
    assert call("W.swipeOf({view:'sent',seen:'',talk:'/t'},'r').kind") == "talk"
