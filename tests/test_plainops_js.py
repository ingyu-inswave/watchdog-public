"""`web/plainops.js` 의 순수 판단(이슈 #20544) — 동작 주소, 거절 글, 「보관」을 쉬게 할 때, 읽음의 열쇠, 남은 되돌리기 시간.

`tests/test_plainchat_js.py` 와 같은 방식이다: node 에 뿌리 없는 가짜 `document` 를 두고 실어 `wdPlainOps._p` 를 부른다."""
import json
import shutil
import subprocess

import pytest

import talkview
import ui


def call(expr):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — plainops.js 동작 검사를 건너뛴다")
    js = ("var window={};var document={getElementById:function(){return null}};\n" + str(ui.PLAINOPS_JS)
          + "\nvar O=window.wdPlainOps,P=O._p;\nPromise.resolve(" + expr + ").then(function(v){console.log(JSON.stringify(v))});")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_url_changes_only_the_last_part():
    assert call("[P.opUrl('/b/talk/7/pin','rename'),P.opUrl('/talk/7/','seen')]") == ["/b/talk/7/rename", "/talk/7/seen"]


def test_refusal_is_the_servers_own_words():
    assert call("[P.refusal({status:409,j:{error:'까닭'}}),P.refusal({status:500,j:{}}),P.refusal({status:0,j:{}})]") \
        == ["까닭", "하지 못했다(500)", "관제소에 닿지 않아 하지 못했다"]


def test_archive_rests_only_while_working_or_waiting_for_the_person():
    got = call("[['busy','busy'],['busy','shell'],['wait','perm'],['wait','limit'],['wait','ask'],['wait','wait'],['wait','card'],['wait','held'],['idle','idle'],['off','closed'],['rest','']]"
               ".map(function(x){return P.archiveRests(x[0],x[1])})")
    assert got == [True, False, True, False, False, False, True, False, False, False, False]


def test_seen_key_is_one_per_answer_and_none_while_working():
    assert call("[P.seenKey({ended:5},'idle'),P.seenKey({ended:6},'idle'),P.seenKey({ended:5},'busy'),P.seenKey(null,'idle'),P.seenKey({},'off')]") \
        == ["k5", "k6", "", "", "k0"]


def test_undo_left_is_what_remains_of_ten_seconds():
    assert call("[P.undoLeft(JSON.stringify({id:7,title:'글',until:9000}),1000),P.undoLeft(JSON.stringify({id:7,until:99999999}),0).ms,"
                "P.undoLeft(JSON.stringify({id:7,until:1400}),1000),P.undoLeft('깨진',0),P.undoLeft(null,0)]") \
        == [{"id": 7, "title": "글", "ms": 8000}, 10000, None, None, None]


def test_half_edited_text_lives_until_the_text_under_it_changes():
    """「글 고치기」 판에서 고치다 만 글 — 바탕 글이 그대로일 때만 다음에 열 때 잇는다."""
    assert call("[P.keepLeft({old:'글',t:'고친 글'},'글'),P.keepLeft({old:'글',t:'고친 글'},'다른 데서 고친 글'),P.keepLeft(null,'글')]") \
        == [{"old": "글", "t": "고친 글"}, None, None]


def test_names_without_a_row_do_nothing():
    """`place` 줄은 뒤 작업이 더한다 — 그때까지 눌러도 아무 일이 없다. 물려받은 이름(`toString`)도 동작이 아니다."""
    assert call("Promise.all(['place','toString'].map(function(n){return O.run(n,{})}))") == [False, False]


def test_became_an_issue_follows_the_last_digit():
    assert call("[20540,21,2,3,4,5,6,7,8,9].map(P.became)") == [
        f"이슈 #{n} {j} 됐다" for n, j in ((20540, "이"), (21, "이"), (2, "가"), (3, "이"), (4, "가"), (5, "가"), (6, "이"), (7, "이"), (8, "이"), (9, "가"))]


def test_menu_words_match_the_server_ones():
    """누른 뒤 바뀌는 줄 이름을 화면이 다시 쓴다 — 서버가 처음 그린 글과 같아야 한다."""
    for word in (talkview.PLAIN_PIN, talkview.PLAIN_UNPIN, talkview.PLAIN_ARCHIVE, talkview.PLAIN_UNARCHIVE):
        assert f"'{word}'" in ui.PLAINOPS_JS


def test_tab_title_changes_only_the_name_in_front():
    assert call("[P.retitle('대 — 대화','대','새 이름'),P.retitle('대화','','x'),P.retitle('가','나','다')]") == ["새 이름 — 대화", "대화", "가"]


def test_ctrl_z_goes_to_the_list_only_when_the_field_has_nothing_to_undo():
    assert call("[P.undoGoes(false,'',false),P.undoGoes(true,'',false),P.undoGoes(true,'글',false),P.undoGoes(true,'',true)]") == [True, True, False, False]


def test_recalled_text_travels_with_its_undo_time():
    assert call("P.undoLeft(JSON.stringify({id:7,title:'가',until:9000,back:{text:'글'}}),1000)") == {"id": 7, "title": "가", "ms": 8000, "back": {"text": "글"}}


def test_send_key_is_kept_for_the_same_content_and_new_for_a_changed_one():
    """덧붙이기·새로 시작의 열쇠(Task 11b 리뷰 M2) — 답이 유실돼 같은 내용을 다시 보내면 앞 열쇠, 글을 고쳤으면 새 열쇠."""
    assert call("(function(){var n=0,mk=function(){return 'k'+(++n)},a=P.sendKey(null,'x',mk),b=P.sendKey(a,'x',mk),c=P.sendKey(b,'y',mk);"
                "return [a.n,b.n,c.n,a===b]})()") == ["k1", "k1", "k2", True]


def test_request_guard_aborts_after_the_limit_and_can_be_withdrawn():
    """요청 시한(Task 11b 리뷰 M8) — 시한이 지나면 요청의 `signal` 이 끊기고, 거두면 끊기지 않는다."""
    assert call("new Promise(function(ok){var a={},b={},da=P.guard(a,10),db=P.guard(b,10);db();setTimeout(function(){ok([a.signal.aborted,b.signal.aborted])},40)})") == [True, False]


def test_ctrl_z_watches_every_field_of_the_document():
    """글 고치기 판의 글 칸은 뿌리 밖(body)에 서니 `input` 을 문서 전체에서 받아야 쓴 적 있는 칸이 가려진다(Task 11b 리뷰 M4)."""
    import ui as _ui
    js = str(_ui.PLAINOPS_JS)
    assert "D.addEventListener('input', function (e) { if (wrote) wrote.add(e.target); }, true)" in js


def test_pane_undo_is_there_for_the_list_and_false_when_no_row_stands():
    """칸 문서의 되돌리기 줄은 칸 문서에 선다 — 목록 문서의 Ctrl+Z(`web/plainrow.js` `paneUndo`)가 이 길로 눌러 본다. 칸이 안 실렸으면(뿌리 없음) 거짓이다."""
    assert call("O.undo()") is False
    assert "wdPlainOps.undo()" in str(ui.PLAINROW_JS) and "API.undo()" in str(ui.PLAINOPS_JS)
