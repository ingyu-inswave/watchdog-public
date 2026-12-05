"""web/deccard.js 의 순수 함수(이슈 #2403 판 1 Task 2, 판단 14·15·16·29) — 갈래 기본값(`modeOf`), 보내기 이름(`goLabel`), 보낼 칸
(`fields` — web/decpanel.js `posts` 의 결정 한 건 꼴과 같은가), 「보낼 답 —」 글(`sendText`).

test_decpanel_js.py 와 같은 방식 — node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤
`window.esqDecCard` 를 부른다(뿌리 `#sessionchat` 이 없으니 화면 층은 묶이지 않는다). node 가 없으면 건너뛴다. 화면 동작(펴기·넘기기·
올리기)은 사본 콘솔 Playwright 실측이 잰다."""
import inspect
import json
import shutil
import subprocess
import urllib.parse

import pytest

import talkview
import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — deccard.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, getElementById: function(){ return null; }, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}};
var window = {addEventListener: noop};
"""


def _call(expr):
    src = _HARNESS + str(ui.DECCARD_JS) + "\nvar C = window.esqDecCard;\n"
    return _node(src + "console.log(JSON.stringify(" + expr + "));")


_OPT = {"did": "12", "kind": "opt", "prop": "2", "sq": "3", "nq": 1, "def": {"opt": "2"}}
_BUN = {"did": "11", "kind": "bundle", "prop": "b", "sq": "", "nq": 2, "def": {"b0": "0", "b1": "1"}}
_FREE = {"did": "13", "kind": "free", "prop": "", "sq": "", "nq": 1, "def": {}}


def _look(m, entries, chosen="", touched=False, draft=False):
    """pick → modeOf → goLabel 한 번에."""
    return _call(f"(function(){{var s = C.pick({json.dumps(m)}, {json.dumps(entries)});"
                 f"var mode = C.modeOf(s, {{chosen: {json.dumps(chosen)}, touched: {json.dumps(touched)}}});"
                 f"return {{mode: mode, L: C.goLabel(s, {{draft: {json.dumps(draft)}, mode: mode}})}};}})()")


def test_mode_untouched_proposal_with_draft_is_instead():
    """서버가 미리 고른 제안을 손대지 않은 채 글·그림을 넣으면 「보기 대신」(판단 15)."""
    got = _look(_OPT, [["d12_opt", "2"]], draft=True)
    assert got == {"mode": "free", "L": {"t": "글·그림으로 답하기", "off": False}}


def test_mode_person_picked_is_attach_and_person_choice_is_kept():
    got = _look(_OPT, [["d12_opt", "1"]], touched=True, draft=True)
    assert got == {"mode": "attach", "L": {"t": "고른 대로 답하기", "off": False}}
    # 사람이 누른 갈래는 지킨다 — 손대지 않은 제안이어도 「덧붙임」, 직접 골랐어도 「보기 대신」
    assert _look(_OPT, [["d12_opt", "2"]], chosen="attach", draft=True)["mode"] == "attach"
    assert _look(_OPT, [["d12_opt", "1"]], chosen="free", touched=True, draft=True)["mode"] == "free"


def test_mode_incomplete_is_instead_even_if_attach_chosen():
    """보기를 다 고르지 않았으면 「보기 대신」 하나뿐 — 덧붙임은 잠긴다."""
    got = _look(_BUN, [["d11_b0", "0"]], chosen="attach", touched=True, draft=True)
    assert got["mode"] == "free" and got["L"] == {"t": "글·그림으로 답하기", "off": False}
    assert _look(_FREE, [], chosen="attach", draft=True)["mode"] == "free"


def test_go_label_follows_shared_panel_rules_without_draft():
    assert _look(_OPT, [["d12_opt", "2"]])["L"] == {"t": "제안대로 답하기", "off": False}
    assert _look(_OPT, [["d12_opt", "1"]], touched=True)["L"] == {"t": "고른 대로 답하기", "off": False}
    assert _look(_OPT, [["d12_sq", "3"]], touched=True)["L"] == {"t": "현 상태 유지로 답하기", "off": False}
    assert _look(dict(_OPT, prop=""), [])["L"] == {"t": "물음 1개 중 0개 골랐다", "off": True}
    assert _look(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]])["L"] == {"t": "제안대로 답하기 (물음 2)", "off": False}
    assert _look(_BUN, [["d11_b0", "1"], ["d11_b1", "1"]], touched=True)["L"] == {"t": "고른 대로 답하기 (물음 2)", "off": False}
    assert _look(_BUN, [["d11_b0", "1"]], touched=True)["L"] == {"t": "물음 2개 중 1개 골랐다", "off": True}
    assert _look(_FREE, [])["L"] == {"t": "글·그림으로 답하기", "off": True}
    # 덧붙임이면 제안 그대로여도 「고른 대로」 — 글이 붙은 답은 제안 승인이 아니다
    assert _look(_OPT, [["d12_opt", "2"]], chosen="attach", draft=True)["L"] == {"t": "고른 대로 답하기", "off": False}


def test_status_quo_proposal_untouched_is_status_quo_label():
    m = dict(_OPT, prop="3")
    assert _look(m, [["d12_sq", "3"]])["L"] == {"t": "현 상태 유지로 답하기", "off": False}


def test_first_label_matches_what_the_server_drew():
    """서버 `decision_panel.card_go` 의 처음 이름과 JS 가 같은 상태에서 다시 센 이름이 같다 — 펴는 순간 글이 바뀌지 않게."""
    import decision_panel
    src = inspect.getsource(decision_panel.card_go) + inspect.getsource(decision_panel.go_label)
    for word in ("글·그림으로 답하기", "현 상태 유지로 답하기", "제안대로 답하기"):
        assert word in src
        assert word in ui.DECCARD_JS
    # 제안 없는 한 물음 — 서버 `go_label` 은 「물음 1개 중 0개 골랐다」(잠김), JS 도 같은 글
    assert "물음 {_nq(m)}개 중 0개 골랐다" in src
    assert _look(dict(_OPT, prop="", def_=None), [])["L"]["t"] == "물음 1개 중 0개 골랐다"


def _fields(m, entries, mode, text="", imgs=0):
    return _call(f"(function(){{var s = C.pick({json.dumps(m)}, {json.dumps(entries)});"
                 f"return C.fields({json.dumps(m)}, s, {{mode: {json.dumps(mode)}, text: {json.dumps(text)}, imgs: {imgs}}});}})()")


def _panel(meta, entries, note=""):
    """decpanel.js `posts` 가 같은 결정에 지은 POST 하나 — (길 'accept'|'answer', 칸(token·back 뺌))."""
    src = _HARNESS + str(ui.DECPANEL_JS) + "\nvar P = window.esqDecPanel;\n"
    ent = entries + ([["note", note]] if note else [])
    out = _node(src + f"console.log(JSON.stringify(P.posts({json.dumps([meta])}, {json.dumps(ent)}, 'T', 7, 'now')));")
    assert len(out) == 1, out
    act = out[0]["action"]
    assert act.endswith("/answer") or act == "/issues/7/decisions/accept-proposals", act
    return ("accept" if act.endswith("accept-proposals") else "answer",
            [[k, v] for k, v in urllib.parse.parse_qsl(out[0]["data"]) if k not in ("token", "back")])


def _plan(m, entries, mode, text="", imgs=0):
    """카드의 보낼 길 — (길, 칸)으로 `_panel` 과 같은 꼴."""
    p = _call(f"(function(){{var s = C.pick({json.dumps(m)}, {json.dumps(entries)});"
              f"return C.plan({json.dumps(m)}, s, {{mode: {json.dumps(mode)}, text: {json.dumps(text)}, imgs: {imgs}}});}})()")
    return ("accept", [["d", p["d"]]]) if p["accept"] else ("answer", p["pairs"])


@pytest.mark.parametrize("meta,entries,note", [
    (_OPT, [["d12_opt", "1"]], ""),
    (_OPT, [["d12_opt", "1"]], "왜"),
    (_OPT, [["d12_opt", "2"]], "덧붙임"),          # 제안 그대로 + 글 → answer 로 간다
    (_OPT, [["d12_sq", "3"]], ""),
    (_OPT, [["d12_sq", "3"]], "그대로 둔다"),
    (_BUN, [["d11_b0", "1"], ["d11_b1", "0"]], ""),
    (_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "고칠 곳"),
    # 손대지 않은 제안·글 없음 → accept-proposals 한 건(서버가 열린 결정에만 답한다 — 오래 편 카드·beacon 도 덮어쓰지 않는다)
    (_OPT, [["d12_opt", "2"]], ""),
    (_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], ""),
    (dict(_OPT, prop="3"), [["d12_sq", "3"]], ""),   # 제안이 현 상태 유지 — 그 상자가 켜진 채
])
def test_plan_matches_the_shared_panel_post(meta, entries, note):
    """덧붙임(또는 글 없는 답)의 길과 칸은 공유 판 `posts` 의 결정 한 건과 같다 — 손대지 않은 제안은 accept-proposals
    `d=<id>:<번호|b>`, 그 밖은 answer: 현 상태 유지 `opt+sq=1(+text)`, 묶음 `b0..(+note)`, 한 물음 `opt(+text)`."""
    assert _plan(meta, entries, "attach", note) == _panel(meta, entries, note)
    if not note:   # 글이 없으면 갈래는 쓰이지 않는다
        assert _plan(meta, entries, "free") == _panel(meta, entries)


def test_plan_with_images_never_takes_accept_proposals():
    """그림이 붙은 답은 accept-proposals 가 실을 수 없다 — 손대지 않은 제안이어도 answer(덧붙임이면 opt, 보기 대신이면 빈 칸)."""
    assert _plan(_OPT, [["d12_opt", "2"]], "attach", imgs=1) == ("answer", [["opt", "2"]])
    assert _plan(_OPT, [["d12_opt", "2"]], "free", imgs=1) == ("answer", [])
    assert _plan(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "attach", imgs=2) == ("answer", [["b0", "0"], ["b1", "1"]])


def test_free_decision_text_matches_the_shared_panel():
    assert _plan(_FREE, [], "free", " 이렇게 ") == _panel(_FREE, [["d13_text", " 이렇게 "]])
    assert _fields(_FREE, [], "free", " 이렇게 ") == _panel(_FREE, [["d13_text", " 이렇게 "]])[1]


def test_instead_sends_text_only_and_image_only_sends_nothing():
    """「보기 대신」이면 한 물음도 묶음도 글만(고른 보기는 싣지 않는다), 그림만이면 빈 칸 — 서버가 「(그림으로 답했다)」로 받는다."""
    assert _fields(_OPT, [["d12_opt", "2"]], "free", "이 사진처럼") == [["text", "이 사진처럼"]]
    assert _fields(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "free", "다르게") == [["text", "다르게"]]
    assert _fields(_OPT, [["d12_sq", "3"]], "free", "글") == [["text", "글"]]
    assert _fields(_OPT, [["d12_opt", "2"]], "free", "", imgs=2) == []
    # 글·그림이 없으면 갈래와 상관없이 보기 답이다
    assert _fields(_OPT, [["d12_opt", "2"]], "free") == [["opt", "2"]]


def test_send_text_matches_server_card_send():
    def st(m, entries, heads, sq_head=""):
        return _call(f"C.sendText(C.pick({json.dumps(m)}, {json.dumps(entries)}), "
                     f"{{heads: {json.dumps(heads)}, sqHead: {json.dumps(sq_head)}}})")
    assert st(_OPT, [["d12_opt", "2"]], ["후속 이슈로"]) == "후속 이슈로 (제안)"
    assert st(_OPT, [["d12_opt", "1"]], ["이 판에서"]) == "이 판에서"
    assert st(_OPT, [["d12_sq", "3"]], [], "현 상태 유지") == "현 상태 유지"
    assert st(dict(_OPT, prop=""), [], []) == "고른 보기 없음"
    assert st(_BUN, [["d11_b0", "0"]], ["넣는다"]) == "물음 2개 중 1개 골랐다"
    assert st(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], ["넣는다", "뺀다"]) == "넣는다 · 뺀다"


def test_talk_page_loads_the_card_script_last():
    """보내기 공용(web/decsend.js, 이슈 #2403 판 2)이 카드보다 먼저 선다."""
    src = inspect.getsource(talkview.render_page)
    assert "<script>{ui.TALKMEDIA_JS}</script><script>{ui.DECCARD_JS}</script>" in src
    assert src.index("<script>{ui.DECSEND_JS}</script>") < src.index("<script>{ui.DECCARD_JS}</script>")


def test_card_script_strings_and_shape():
    """판단 문구 그대로 · 대화 면 자리 기억과 다른 열쇠 · 질문 카드 칸은 보기만 한다(갈아 끼우지 않는다, 판단 42). 실패·멈춤 글과
    끊김 까닭은 공유 판과 같이 쓰는 web/decsend.js 로 옮겼다(이슈 #2403 판 2) — 두 파일을 함께 잰다."""
    js = ui.DECCARD_JS + ui.DECSEND_JS
    for s in ("보기를 고르면 덧붙일 수 있다", "초 뒤 보낸다", "되돌리기", "올리는 중", "그만",
              "보내지 못했다 — ", "답도 그림도 나가지 않았다. 고른 그림 ", "보내기 단추로 다시 보낸다",
              "올리기를 멈췄다 — 답도 그림도 나가지 않았다(올리던 것은 관제소가 버린다). 고른 그림과 글은 그대로 있다",
              "연결이 끊겼다", "다시 보내기 — ", "그림이 아닌 파일 ", "모두 빼기", "건 답함", "interactive-widget=resizes-content"):
        assert s in js, s
    assert "'talk:dc:'" in js and "history.replaceState" in js
    assert "midslot.innerHTML" not in js and "midslot.textContent" not in js
    assert "TILE_MS" not in js


def test_card_script_guards_sends():
    """리뷰 반영 — 보내기 바로 앞에 조각을 다시 받아 열린 결정인지 잰다(`handle_answer` 는 열린지 안 본다), 받아진 결정은 다시
    보내지 않는다, 떠날 때(화면 숨김 — 폰의 사진 고르기 창 포함)는 카드를 다시 받지 않는다. 확인과 「이미 답했다」 글은 보내기
    공용(web/decsend.js `check`·`GONE`, 이슈 #2403 판 2)이 진다."""
    js = ui.DECCARD_JS
    assert "이 결정은 다른 곳에서 이미 답했다 — 보내지 않았다" in ui.DECSEND_JS and "var GONE = X.GONE;" in js
    assert "function check(did, then){ X.check(src(), did, then); }" in js
    assert "function check(did, then)" in js and "check(did, function(ok, html)" in js
    assert js.count("check(did,") >= 2                                  # 유예 끝(post)과 그림 XHR 앞(upload)
    assert "if (d.done || busy(d) || k.L.off) return;" in js
    assert "'Accept': 'application/json'" in js and "/decisions/accept-proposals" in js
    leave = js[js.index("function leave(){"):js.index("function refresh(){")]
    assert "refetch(" not in leave and "accepted(" not in leave and "stale = true" in leave
    adopt = js[js.index("function adopt(html){"):js.index("function firstOpen(")]
    assert "slotEl.innerHTML" not in adopt and "'.dc-head', '.dc-cards'" in adopt   # 답 칸(파일 입력)은 갈지 않는다
