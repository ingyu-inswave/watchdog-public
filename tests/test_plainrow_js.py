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
    assert call(f"P.drops({{pinned:false,archived:false,issue:false}},{ops})") == ["unpin", "unarchive", "place", "delete"]
    assert call(f"P.drops({{pinned:false,archived:false,issue:false,place:true}},{ops})") == ["unpin", "unarchive", "delete"]
    assert call(f"P.drops({{archived:true,place:true}},{ops[:-1]},'delete'])") == ["unpin", "archive"]      # 지우기는 보관한 대화에만
    assert call(f"P.drops({{pinned:true,archived:true,issue:true}},{ops})") == ["pin", "archive", "place", "promote", "delete"]
    assert call("P.drops({},['pin'])") == ["unpin", "unarchive", "place", "promote", "delete"]                  # 표에 없는 동작은 세우지 않는다


def test_archive_says_why_it_rests():
    assert call("[P.why({can:true}),P.why({state:'work'}),P.why({state:'wait'}),P.why({state:'hold',why:'글을 거둔 뒤에'}),P.why({archived:true})]") \
        == ["", "답을 마친 뒤에", "답을 마친 뒤에", "글을 거둔 뒤에", ""]


def test_menu_body_names_only_ops_the_server_has():
    ops = re.findall(r'data-pc-op="(\w+)"', plainpage._rowmenu())
    assert ops == ["pin", "unpin", "rename", "adopt", "promote", "place", "archive", "unarchive", "delete"]
    assert set(ops) - {"adopt"} <= set(plainchat.OPS)               # 「대화로 열기」는 번호가 없는 행의 것이라 `POST /talk/open` 이 따로 받는다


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


# ── 번호 없는 행(관제소 밖에서 연 세션) ─────────────────────────────────────

def test_row_without_a_number_keeps_only_open_as_a_conversation():
    """메뉴에는 「대화로 열기」 하나만 남는다 — 번호가 있어야 하는 동작은 모두 뺀다. 번호 있는 행은 그 한 줄만 빠지고 앞 규칙 그대로다."""
    ops = "['pin','unpin','archive','unarchive','rename','promote']"
    assert call(f"P.drops({{sid:true}},{ops})") == ["pin", "unpin", "rename", "promote", "place", "archive", "unarchive", "delete"]
    assert call(f"P.drops({{sid:true,pinned:true,archived:true,issue:true,place:true}},{ops})") == ["pin", "unpin", "rename", "promote", "place", "archive", "unarchive", "delete"]
    assert "adopt" not in call(f"P.drops({{pinned:false,archived:false,issue:false}},{ops})")


def test_keys_only_move_the_focus_over_a_row_without_a_number():
    """`j`·`k` 로 지나가기만 할 때 번호를 만들지 않는다 — 열린 대화가 따라오는 `P.to` 는 번호 있는 행에만 부른다. `t` 로 고정도 안 한다."""
    js = _js()
    step = js[js.index("function go(d) {"):js.index("/* 이슈가 된 대화의 칸은")]
    assert "if (sel && !r.hasAttribute('data-sid')) P.to(idOf(r));" in step
    pin = js[js.index("K.pin = function"):js.index("/* `r` — 열린 대화의 글 칸.")]
    assert "!r.hasAttribute('data-sid')" in pin


def test_menu_of_a_row_without_a_number_hides_the_number_and_the_new_window():
    js = _js()
    menu = js[js.index("function menu(r, at, pid) {"):js.index("/* 길게 눌렀는데")]
    assert "f.sid ? [] : ['adopt']" in menu and "[data-pc-num]" in menu and "querySelectorAll('hr')" in menu
    assert "if (op === 'adopt') return P.adopt(r);" in js[js.index("function act(op, r) {"):js.index("/* 폴더 바꾸기")]
    rowmenu = plainpage._rowmenu()
    assert 'data-pc-num>번호 #<span data-pc-rn>' in rowmenu and 'data-pc-op="adopt"' in rowmenu
