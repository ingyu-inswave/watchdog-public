"""대화 목록 행의 메뉴·밀기·키(이슈 #20544) — `web/plainrow.js` 의 순수 판단과 행 메뉴의 몸.

`tests/test_plainops_js.py` 와 같은 방식이다: node 에 뿌리 없는 가짜 `document` 를 두고 실어 `wdPlainRow._p` 를 부른다. 손짓과 초점은
사본 콘솔에서 브라우저로 쟀다."""
import json
import re
import shutil
import subprocess

import pytest

import plainchat
import plainpage
import ui


def call(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — plainrow.js 동작 검사를 건너뛴다")
    js = ("var window={};var document={getElementById:function(){return null}};\n" + str(ui.PLAINROW_JS)
          + "\nvar P=window.wdPlainRow._p;console.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_next_row_stops_at_both_ends_and_starts_from_the_first_shown():
    assert call("[P.next(3,0,1,0),P.next(3,2,1,0),P.next(3,0,-1,0)]") == [1, 2, 0]
    assert call("[P.next(5,-1,1,2),P.next(5,-1,1,-1),P.next(0,-1,1,0)]") == [2, 0, -1]      # 자리가 없으면 화면에 보이는 첫 행, 빈 목록은 없다


def test_menu_drops_what_the_row_cannot_do():
    ops = "['pin','unpin','archive','unarchive','rename','promote']"
    assert call(f"P.drops({{pinned:false,archived:false,issue:false}},{ops})") == ["unpin", "unarchive", "place"]
    assert call(f"P.drops({{pinned:false,archived:false,issue:false,place:true}},{ops})") == ["unpin", "unarchive"]
    assert call(f"P.drops({{pinned:true,archived:true,issue:true}},{ops})") == ["pin", "archive", "place", "promote"]
    assert call("P.drops({},['pin'])") == ["unpin", "unarchive", "place", "promote"]                  # 표에 없는 동작은 세우지 않는다


def test_archive_says_why_it_rests():
    assert call("[P.why({can:true}),P.why({state:'work'}),P.why({state:'wait'}),P.why({state:'hold',why:'글을 거둔 뒤에'}),P.why({archived:true})]") \
        == ["", "답을 마친 뒤에", "답을 마친 뒤에", "글을 거둔 뒤에", ""]


def test_menu_body_names_only_ops_the_server_has():
    ops = re.findall(r'data-pc-op="(\w+)"', plainpage._rowmenu())
    assert ops == ["pin", "unpin", "rename", "promote", "place", "archive", "unarchive"]
    assert set(ops) <= set(plainchat.OPS)


def test_letter_keys_are_shown_only_when_they_work(monkeypatch):
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    assert "<kbd>" not in plainpage._rowmenu()
    monkeypatch.setattr(ui, "hotkeys_on", lambda: True)
    assert plainpage._rowmenu().count("<kbd>t</kbd>") == 2


def test_undo_goes_to_the_last_toast_only_while_it_is_live():
    """Ctrl+Z — 맨 끝 알림 줄 하나만 본다. 걷히는 중이거나 되돌릴 단추가 없는 줄이면 먹지 않는다(옛 줄을 되살리지 않는다)."""
    assert call("[P.undoAt([]),P.undoAt([{undo:true}]),P.undoAt([{undo:true},{undo:false}]),P.undoAt([{undo:false},{undo:true}])]") == [-1, 0, -1, 1]
    assert call("[P.undoAt([{undo:true,gone:true}]),P.undoAt([{undo:true,gone:false}])]") == [-1, 0]


def test_write_key_waits_for_the_pane_that_is_not_there_yet():
    """`r` — 글 칸이 있고 칸이 쉬는 중이며 다 실렸을 때만 바로 간다. 아니면 실리는 대로 이어 가고 삼켜 버리지 않는다."""
    assert call("[P.writeStep(true,false,true),P.writeStep(false,false,true),P.writeStep(true,true,true),P.writeStep(true,false,false)]") \
        == ["focus", "wait", "wait", "wait"]


def _js():
    return str(ui.PLAINROW_JS)


def test_arrows_leave_a_hidden_list_alone():
    """좁은 한 칸에서 대화를 연 뒤(목록이 가려짐)의 ↑·↓ 는 본문을 굴리고 다른 대화로 갈아 끼우지 않는다."""
    js = _js()
    assert "K.arrow = function (d) { if (!shown() || !inList()" in js


def test_long_press_that_opens_no_menu_does_not_fall_through_to_the_row_link():
    js = _js()
    lift = js[js.index("lift: function"):js.index("S.bind('#pc'")]
    assert "if (menu(r, null, pid)) S.buzz(); else eatClick();" in lift and "return true;" in lift
    body = js[js.index("function eatClick()"):js.index("/* ── 폰")] if "/* ── 폰" in js else js[js.index("function eatClick()"):]
    assert "preventDefault()" in body and "stopPropagation()" in body and "450" in body      # click 하나만, 짧게


def test_ctrl_z_does_not_take_the_text_field_or_the_bare_z():
    js = _js()
    h = js[js.index("W.addEventListener('keydown'"):js.index("/* ← — 새 대화")]
    assert "e.shiftKey" in h and "e.altKey" in h and "!(e.ctrlKey || e.metaKey)" in h and "k !== 'z'" in h
    assert "textarea,select,[contenteditable],input:" in h                         # 글 칸의 Ctrl+Z 는 그 칸 몫
