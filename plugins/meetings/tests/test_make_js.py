"""`web/make.js`(이슈 #20897 판 2)의 순수 함수 — 누르기 전의 말이 서버(`make_page.words`)와 같은 글인지, 다시 받는 간격과 옛 답 가리기. 화면의 손짓은
라이브 하네스가 밟는다. node 가 없으면 건너뛴다."""
import json

import make_page as mp
from test_make_page import SAID
from test_sessionchat_js import _node

STAGE = ("var window = globalThis; globalThis.addEventListener = function(){};"
         "globalThis.document = {readyState: 'loading', addEventListener: function(){}, getElementById: function(){ return null; }};\n")


def _run(body):
    return _node(STAGE + mp.JS + "\nvar P = wdMake.pure, SAID = " + json.dumps([[r, n, f, no] for r, n, f, no, _s, _t in SAID], ensure_ascii=False)
                 + ";\nconsole.log(JSON.stringify((function(){" + body + "})()));")


def test_the_same_words_as_the_server():
    assert _run("return SAID.map(function(x){ return wdMake.seatWords(x[0], x[1], x[2], x[3]); });") == [
        mp.words(r, n, f, no) for r, n, f, no, _s, _t in SAID]


def test_waiting_at_zero_slows_down():
    got = _run("return [0,1,2,3,4,5,9].map(P.pause);")
    assert got[0] < 1500 and got[1] >= 5000 and got == sorted(got) and got[-1] == got[-2] == 60000


def test_an_old_answer_is_dropped():
    """고친 것을 보낸 뒤에 온, 그 앞에 부른 답은 옛 글이다."""
    assert _run("return [P.fresh({m:3,busy:0},3), P.fresh({m:4,busy:0},3), P.fresh({m:3,busy:1},3)];") == [True, False, False]


def test_a_long_text_is_not_sent_with_keepalive():
    assert _run("return [P.small('가'.repeat(20000)), P.small('가'.repeat(25000)), P.small('a'.repeat(60000)), P.small('a'.repeat(70000))];") == [True, False, True, False]


def test_drafts_go_to_the_right_place():
    """기기에 남은 글 — 서버와 같으면 버리고, 서버가 그대로면 보내고, 그새 바뀌었으면 사람에게 보인다. 이미 이슈가 됐어도 말없이 버리지 않는다. 답을 못
    받고 떠난 제 앞 글이 서버에 있으면 남의 글로 치지 않는다."""
    got = _run("var now={t:'가',b:'나',sum:'s1'};return [P.draft({v:{t:'가',b:'나'},base:'s0'},now),P.draft({v:{t:'가',b:'다'},base:'s1'},now),"
               "P.draft({v:{t:'가',b:'다'},base:'s0'},now),P.draft({v:{t:'가',b:'다'},base:'s1'},null),"
               "P.draft({v:{t:'가',b:'다',sent:{t:' 가 ',b:'나'}},base:'s0'},now)];")
    assert got == ["drop", "send", "ask", "shut", "send"]


def test_a_text_not_saved_yet_looks_like_the_saved_one():
    body = "첫 줄 <b>\n- 하나(녹음 확인)\n\n끝 & \"말\""
    assert _run(f"return P.lines({json.dumps(body, ensure_ascii=False)});") == mp._text(body)
