"""web/deccard.js 의 순수 함수(이슈 #2403 판 1 Task 2, 판단 14·15·16·29) — 갈래 기본값(`modeOf`), 보내기 이름(`goLabel`), 보낼 칸
(`fields` — web/decpanel.js `posts` 의 결정 한 건 꼴과 같은가), 「보낼 답 —」 글(`sendText`), 여럿을 한 번에 보낼 때의 글과 채울 결정
(`bulkOf`·`sumText`·`allText`·`whatText`, 이슈 #20056).

test_decpanel_js.py 와 같은 방식 — node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤
`window.esqDecCard` 를 부른다(뿌리 `#sessionchat` 이 없으니 화면 층은 묶이지 않는다). node 가 없으면 건너뛴다. 화면 동작(펴기·넘기기·
올리기)은 사본 콘솔 Playwright 실측이 잰다."""
import inspect
import json
import shutil
import subprocess
import urllib.parse

import pytest

import decisions
import talkview
import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — deccard.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, getElementById: function(){ return null; }, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}};
var window = {addEventListener: noop};
"""


def _call(expr):
    src = _HARNESS + str(ui.DECSEND_JS) + str(ui.DECCARD_JS) + "\nvar C = window.esqDecCard;\n"
    return _node(src + "console.log(JSON.stringify(" + expr + "));")


_OPT = {"did": "12", "kind": "opt", "sug": "2", "sq": "3", "nq": 1}
_BUN = {"did": "11", "kind": "bundle", "sug": "0,1", "sq": "", "nq": 2}
_FREE = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1}


def _look(m, entries, chosen="", touched=False, draft=False):
    """pick → modeOf → goLabel 한 번에."""
    return _call(f"(function(){{var s = C.pick({json.dumps(m)}, {json.dumps(entries)});"
                 f"var mode = C.modeOf(s, {{chosen: {json.dumps(chosen)}, touched: {json.dumps(touched)}}});"
                 f"return {{mode: mode, L: C.goLabel(s, {{draft: {json.dumps(draft)}, mode: mode}})}};}})()")


def test_mode_untouched_proposal_with_draft_is_instead():
    """서버가 미리 고른 제안을 손대지 않은 채 글·파일을 넣으면 「보기 대신」(판단 15)."""
    got = _look(_OPT, [["d12_opt", "2"]], draft=True)
    assert got == {"mode": "free", "L": {"t": "글·파일로 답하기", "off": False}}


def test_mode_person_picked_is_attach_and_person_choice_is_kept():
    got = _look(_OPT, [["d12_opt", "1"]], touched=True, draft=True)
    assert got == {"mode": "attach", "L": {"t": "고른 대로 답하기", "off": False}}
    # 사람이 누른 갈래는 지킨다 — 손대지 않은 제안이어도 「덧붙임」, 직접 골랐어도 「보기 대신」
    assert _look(_OPT, [["d12_opt", "2"]], chosen="attach", draft=True)["mode"] == "attach"
    assert _look(_OPT, [["d12_opt", "1"]], chosen="free", touched=True, draft=True)["mode"] == "free"


def test_mode_incomplete_is_instead_even_if_attach_chosen():
    """보기를 다 고르지 않았으면 「보기 대신」 하나뿐 — 덧붙임은 잠긴다."""
    got = _look(_BUN, [["d11_b0", "0"]], chosen="attach", touched=True, draft=True)
    assert got["mode"] == "free" and got["L"] == {"t": "글·파일로 답하기", "off": False}
    assert _look(_FREE, [], chosen="attach", draft=True)["mode"] == "free"


def test_go_label_follows_shared_panel_rules_without_draft():
    assert _look(_OPT, [["d12_opt", "2"]])["L"] == {"t": "제안대로 답하기", "off": False}
    assert _look(_OPT, [["d12_opt", "1"]], touched=True)["L"] == {"t": "고른 대로 답하기", "off": False}
    assert _look(_OPT, [["d12_sq", "3"]], touched=True)["L"] == {"t": "현 상태 유지로 답하기", "off": False}
    assert _look(dict(_OPT, sug=""), [])["L"] == {"t": "물음 1개 중 0개 골랐다", "off": True}
    assert _look(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]])["L"] == {"t": "제안대로 답하기 (물음 2)", "off": False}
    assert _look(_BUN, [["d11_b0", "1"], ["d11_b1", "1"]], touched=True)["L"] == {"t": "고른 대로 답하기 (물음 2)", "off": False}
    assert _look(_BUN, [["d11_b0", "1"]], touched=True)["L"] == {"t": "물음 2개 중 1개 골랐다", "off": True}
    assert _look(_FREE, [])["L"] == {"t": "글·파일로 답하기", "off": True}
    # 덧붙임이면 제안 그대로여도 「고른 대로」 — 글이 붙은 답은 제안 승인이 아니다
    assert _look(_OPT, [["d12_opt", "2"]], chosen="attach", draft=True)["L"] == {"t": "고른 대로 답하기", "off": False}


def test_status_quo_proposal_untouched_is_status_quo_label():
    m = dict(_OPT, sug="3")
    assert _look(m, [["d12_sq", "3"]])["L"] == {"t": "현 상태 유지로 답하기", "off": False}


def test_first_label_matches_what_the_server_drew():
    """서버 `decision_panel.card_go` 의 처음 이름과 JS 가 같은 상태에서 다시 센 이름이 같다 — 펴는 순간 글이 바뀌지 않게."""
    import decision_panel
    src = inspect.getsource(decision_panel.card_go) + inspect.getsource(decision_panel.go_label)
    for word in ("글·파일로 답하기", "현 상태 유지로 답하기", "제안대로 답하기"):
        assert word in src
        assert word in ui.DECCARD_JS
    # 제안 없는 한 물음 — 서버 `go_label` 은 「물음 1개 중 0개 골랐다」(잠김), JS 도 같은 글
    assert "물음 {_nq(m)}개 중 0개 골랐다" in src
    assert _look(dict(_OPT, sug=""), [])["L"]["t"] == "물음 1개 중 0개 골랐다"


def _fields(m, entries, mode, text="", imgs=0):
    return _call(f"(function(){{var s = C.pick({json.dumps(m)}, {json.dumps(entries)});"
                 f"return C.fields({json.dumps(m)}, s, {{mode: {json.dumps(mode)}, text: {json.dumps(text)}, imgs: {imgs}}});}})()")


def _panel(meta, entries, note=""):
    """decpanel.js 가 같은 결정에 지은 답 칸 — 판은 늘 `answers` 요청이라(이슈 #20056) 앞머리 `d<id>_` 를 떼면 한 건 답의 칸이다."""
    src = _HARNESS + str(ui.DECSEND_JS) + str(ui.DECPANEL_JS) + "\nvar P = window.esqDecPanel;\n"
    ent = entries + ([["note", note]] if note else [])
    out = _node(src + f"console.log(JSON.stringify(P.posts({json.dumps([meta])}, {json.dumps(ent)}, 'T', 7, 'now')));")
    assert [p["action"] for p in out] == ["/issues/7/decisions/answers"]
    head = f"d{meta['did']}_"
    return [[k[len(head):], v] for k, v in urllib.parse.parse_qsl(out[0]["data"]) if k.startswith(head)]


def _plan(m, entries, mode, text="", imgs=0):
    """카드의 보낼 길 — (길 'accept'|'answer', 칸)."""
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
])
def test_plan_matches_the_shared_panel_post(meta, entries, note):
    """덧붙임(또는 글 없는 답)의 칸은 공유 판 `posts` 의 결정 한 건과 같다 — 현 상태 유지 `opt+sq=1(+text)`, 묶음 `b0..(+note)`,
    한 물음 `opt(+text)`."""
    assert _plan(meta, entries, "attach", note) == ("answer", _panel(dict(meta, mode="attach"), entries, note))
    if not note:   # 글이 없으면 갈래는 쓰이지 않는다
        assert _plan(meta, entries, "free") == ("answer", _panel(meta, entries))


@pytest.mark.parametrize("meta,entries,d", [
    (_OPT, [["d12_opt", "2"]], "12:2"),
    (_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "11:b"),
    (dict(_OPT, sug="3"), [["d12_sq", "3"]], "12:3"),   # 제안이 현 상태 유지 — 그 상자가 켜진 채
])
def test_plan_untouched_proposal_takes_accept_proposals(meta, entries, d):
    """하나짜리 카드에서 고른 것이 제안 그대로이고 글이 없음 → accept-proposals 한 건 `d=<id>:<번호|b>`(서버가 열린 결정에만 답한다 — 오래 편 카드·beacon 도
    덮어쓰지 않는다). 공유 판은 이 길을 쓰지 않는다."""
    assert _plan(meta, entries, "attach") == _plan(meta, entries, "free") == ("accept", [["d", d]])


def test_plan_with_images_never_takes_accept_proposals():
    """그림이 붙은 답은 accept-proposals 가 실을 수 없다 — 손대지 않은 제안이어도 answer(덧붙임이면 opt, 보기 대신이면 빈 칸)."""
    assert _plan(_OPT, [["d12_opt", "2"]], "attach", imgs=1) == ("answer", [["opt", "2"]])
    assert _plan(_OPT, [["d12_opt", "2"]], "free", imgs=1) == ("answer", [])
    assert _plan(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "attach", imgs=2) == ("answer", [["b0", "0"], ["b1", "1"]])


def test_free_decision_text_matches_the_shared_panel():
    assert _plan(_FREE, [], "free", " 이렇게 ") == ("answer", _panel(_FREE, [["d13_text", " 이렇게 "]]))
    assert _fields(_FREE, [], "free", " 이렇게 ") == _panel(_FREE, [["d13_text", " 이렇게 "]])


def test_instead_sends_text_only_and_image_only_sends_nothing():
    """「보기 대신」이면 한 물음도 묶음도 글만(고른 보기는 싣지 않는다), 그림만이면 빈 칸 — 서버가 「(그림으로 답했다)」로 받는다."""
    assert _fields(_OPT, [["d12_opt", "2"]], "free", "이 사진처럼") == [["text", "이 사진처럼"]]
    assert _fields(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], "free", "다르게") == [["text", "다르게"]]
    assert _fields(_OPT, [["d12_sq", "3"]], "free", "글") == [["text", "글"]]
    assert _fields(_OPT, [["d12_opt", "2"]], "free", "", imgs=2) == []
    # 글·파일이 없으면 갈래와 상관없이 보기 답이다
    assert _fields(_OPT, [["d12_opt", "2"]], "free") == [["opt", "2"]]


def test_send_text_matches_server_card_send():
    def st(m, entries, heads, sq_head=""):
        return _call(f"C.sendText(C.pick({json.dumps(m)}, {json.dumps(entries)}), "
                     f"{{heads: {json.dumps(heads)}, sqHead: {json.dumps(sq_head)}}})")
    assert st(_OPT, [["d12_opt", "2"]], ["후속 이슈로"]) == "후속 이슈로 (제안)"
    assert st(_OPT, [["d12_opt", "1"]], ["이 판에서"]) == "이 판에서"
    assert st(_OPT, [["d12_sq", "3"]], [], "현 상태 유지") == "현 상태 유지"
    assert st(dict(_OPT, sug=""), [], []) == "" and st(_BUN, [], []) == ""
    assert st(_BUN, [["d11_b0", "0"]], ["넣는다"]) == "물음 2개 중 1개 골랐다"
    assert st(_BUN, [["d11_b0", "0"], ["d11_b1", "1"]], ["넣는다", "뺀다"]) == "넣는다 · 뺀다"


def _now(m, entries, heads=(), **o):
    s = f"C.pick({json.dumps(m)}, {json.dumps(entries)})"
    return _call(f"C.nowOf({s}, {json.dumps(dict(o, heads=list(heads)))})")


def test_fold_line_says_what_goes_out():
    """접기 줄 왼쪽(이슈 #20562 판단 3) — 안 골랐고 안 썼으면 null(남은 수와 세션 낱말), 고르거나 썼으면 나갈 답 하나."""
    assert _now(_OPT, []) is None and _now(_FREE, [], mode="free") is None
    assert _now(_OPT, [["d12_opt", "2"]], ["후속 이슈로"]) == {"l": "보낼 답", "a": "후속 이슈로 (제안)", "p": ""}
    assert _now(_OPT, [["d12_opt", "1"]], ["이 판에서"], mode="attach", text=True, imgs=2, got="그림 1장 · 파일 1개") == {"l": "보낼 답", "a": "이 판에서", "p": "+ 쓴 글 + 그림 1장 · 파일 1개"}
    assert _now(_OPT, [], mode="free", imgs=2) == {"l": "보낼 답", "a": "파일 2개", "p": ""}
    # 「보기 대신」이면 고른 보기는 나가지 않는다
    assert _now(_OPT, [["d12_opt", "1"]], ["이 판에서"], mode="free", text=True) == {"l": "보낼 답", "a": "쓴 글", "p": ""}
    # 덜 고른 묶음은 아직 나갈 답이 아니다 — 앞말이 없고, 글을 쓰면 글만 나간다
    assert _now(_BUN, [["d11_b0", "0"]], ["넣는다"]) == {"l": "", "a": "물음 2개 중 1개 골랐다", "p": ""}
    assert _now(_BUN, [["d11_b0", "0"]], ["넣는다"], mode="free", text=True) == {"l": "보낼 답", "a": "쓴 글", "p": ""}


def test_text_hint_matches_the_server():
    """하나짜리 글 칸의 안 글(판단 11) — 서버가 처음 그린 글과 스크립트가 다시 짓는 글이 같다."""
    import decision_panel as dp
    def hint(m, entries):
        return _call(f"C.hintOf(C.pick({json.dumps(m)}, {json.dumps(entries)}))")
    assert [hint(_OPT, []), hint(_BUN, [["d11_b0", "0"]]), hint(_FREE, []), hint(_OPT, [["d12_opt", "1"]])] == \
        [dp.CARD_HINT, dp.CARD_HINT_BUNDLE, dp.CARD_HINT_FREE, dp.CARD_HINT_MORE]


def test_talk_page_loads_the_card_script_last():
    """보내기 공용(web/decsend.js, 이슈 #2403 판 2)이 카드보다 먼저 선다."""
    src = inspect.getsource(talkview.render_page)
    assert "<script>{ui.TALKMEDIA_JS}</script><script>{ui.DECCARD_JS}</script>" in src
    assert src.index("<script>{ui.DECSEND_JS}</script>") < src.index("<script>{ui.DECCARD_JS}</script>")


def test_card_script_strings_and_shape():
    """판단 문구 그대로 · 대화 면 자리 기억과 다른 열쇠 · 질문 카드 칸은 보기만 한다(갈아 끼우지 않는다, 판단 42). 실패·멈춤 글과
    끊김 까닭은 공유 판과 같이 쓰는 web/decsend.js 로 옮겼다(이슈 #2403 판 2) — 두 파일을 함께 잰다."""
    js = ui.DECCARD_JS + ui.DECSEND_JS
    for s in ("답한 결정이다", "초 뒤 보냄", "되돌리기", "올리는 중", "그만",
              "보내지 못했다 — ", "답도 파일도 나가지 않았다. 고른 파일 ", "보내기 단추로 다시 보낸다",
              "올리기를 멈췄다 — 답도 파일도 나가지 않았다(올리던 것은 관제소가 버린다). 고른 파일과 글은 그대로 있다",
              "연결이 끊겼다", "다시 보내기 — ", "모두 빼기", "건 답함", "interactive-widget=resizes-content"):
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
    assert js.count("check(did,") >= 2                                  # 유예 끝(post)과 그림 XHR 앞(upload)
    assert "if (d.done || busy(d) || k.L.off || Date.now() - lastGo < againMs()) return;" in js
    assert "'Accept': 'application/json'" in js and "/decisions/accept-proposals" in js
    leave = js[js.index("function leave(dying){"):js.index("'beforeunload'")]
    assert "refetch(" not in leave and "settle(" not in leave and "stale = true" in leave
    adopt = js[js.index("function adopt(html, t0, soft){"):js.index("function firstOpen(")]
    assert "slotEl.innerHTML" not in adopt and "replaceChild(n, o)" in adopt   # 답 칸(파일 입력)은 갈지 않는다



def test_card_grace_says_sending_and_saved():
    """이슈 #20004 설계 2.6 — 카드 밖 줄(이슈 #20050)은 나가기 전 「N초 뒤 보냄」(이슈 #20024), 나가면 「답함 · 보내는 중」, 받아지면 2초 「저장됨 HH:MM」, 실패 글 앞머리, 다른 화면 칸."""
    src = str(ui.DECCARD_JS)
    for s in ("보내는 중", "</b>초 뒤 보냄", "저장됨 ", "pendPut", "pendDone", "못 보냈다 — 다시 눌러 주세요"):
        assert s in src, s
    assert "초 안에 되돌리기" not in src
    # 앞머리가 「못 보냈다」를 말하니 공용 실패 글의 같은 앞말은 이 한 자리에서만 뗀다(web/decsend.js 는 그대로)
    assert "FAIL + ' · ' + X.failText(d.failed, n).replace(/^보내지 못했다 — /, '')" in src
    assert "'보내지 못했다 — '" in str(ui.DECSEND_JS)

# ── 판 3(판단 13·17 꼬리·18·34) ─────────────────────────────────────────────

def _bulk(items):
    return _call(f"C.bulkOf({json.dumps(items)})")


def _it(m, entries, **kw):
    out = {"m": m, "entries": entries, "todo": True, "text": False, "imgs": 0}
    out.update(kw)
    return out


_OPT2 = {"did": "14", "kind": "opt", "sug": "1", "sq": "", "nq": 1}
_SQP = {"did": "15", "kind": "opt", "sug": "3", "sq": "3", "nq": 1}


def test_bulk_fills_only_what_the_person_left_empty():
    """「제안대로 n건 고르기」(이슈 #20056 판단 15·16) — 빈 결정만 채운다. 다른 보기·글·파일이 있으면 사람이 답한 것이라 두고, 묶음은 빈
    물음만 채운다. 제안이 현 상태 유지면 그 상자다."""
    got = _bulk([_it(_BUN, []), _it(_OPT, []), _it(_OPT2, []), _it(_SQP, [])])
    assert got == [{"did": "11", "f": {"b0": "0", "b1": "1"}}, {"did": "12", "f": {"opt": "2"}},
                   {"did": "14", "f": {"opt": "1"}}, {"did": "15", "f": {"sq": "3"}}]
    got = _bulk([_it(_BUN, [["d11_b0", "1"]]), _it(_OPT, [["d12_opt", "1"]]), _it(_OPT2, [], text=True), _it(_SQP, [], imgs=1)])
    assert got == [{"did": "11", "f": {"b1": "1"}}]
    assert _bulk([_it(_OPT, [["d12_opt", "2"]]), _it(_OPT, [["d12_sq", "3"]])]) == []          # 이미 다 골랐다


def test_bulk_leaves_out_parked_answered_and_no_suggestion():
    assert _bulk([_it(dict(_OPT, parked=True), []), _it(_OPT2, [], todo=False), _it(_FREE, []), _it(dict(_OPT, sug=""), [])]) == []


def test_word_of_matches_server_session_word():
    """머리 낱말은 밀어 둔 결정 수까지 서버와 같다(이슈 #20056 판단 35)."""
    import decision_panel as dp
    for live in (False, True):
        for wait in (False, True):
            for n in (0, 1, 3):
                assert _call(f"C.wordOf({json.dumps(live)}, {json.dumps(wait)}, {n})") == dp.session_word(live, wait, n)


def test_after_line_says_what_sending_does_without_a_live_session():
    """나갈 답 아래 줄(이슈 #20825) — 산 세션이 없을 때만 선다. 이어 발사가 켜졌으면 새 세션이 뜬다고, 꺼졌거나 밀어 둔 결정이 남았으면 답이
    남는다고 말한다."""
    assert _call("C.afterOf(true, true, 0)") == "" and _call("C.afterOf(true, false, 2)") == ""
    assert _call("C.afterOf(false, true, 0)") == "세션이 끝났어도 보내면 새 세션이 이어 뜬다"
    assert _call("C.afterOf(false, false, 0)") == "세션이 끝났어도 답은 남는다 — 다음 회차가 읽는다"
    assert _call("C.afterOf(false, true, 2)") == "세션이 끝났어도 답은 남는다 — 밀어 둔 2건도 답해야 새 세션이 뜬다"


def test_sum_and_send_words():
    """고른 수 줄(판단 11)과 보내기 단추(판단 20) — 밀어 둔 것이라도 남으면 「고른 n건만」이다."""
    import decision_panel as dp
    assert _call("C.sumText({n: 3, k: 0, done: 0, one: 0})") == dp.CARD_SUM.format(n=3, k=0)
    assert _call("C.sumText({n: 3, k: 1, done: 1, one: 0})") == "3건 중 1건 골랐다 · 답함 1"
    assert _call("C.sumText({n: 3, k: 3, done: 0, one: 0})") == "3건 다 골랐다"
    assert _call("C.sumText({n: 1, k: 1, done: 0, one: 6})") == "물음 6개 다 골랐다"
    assert _call("[C.allText(3, 0), C.allText(2, 1), C.allText(0, 3)]") == ["답 3건 보내기", "고른 2건만 보내기", "보낼 답이 없다"]


def _what(**kw):
    o = {"n": 3, "stay": 0, "part": False, "imgs": [], "live": False, "wait": True, "secs": 10}
    o.update(kw)
    return _call(f"C.whatText({json.dumps(o)})")


def test_what_happens_when_sent():
    """판단 20·25 — 산 세션이 있으면 전한다, 없으면 이어 발사가 무엇을 기다리나. 그림이 섞이면 「한 번에」라고 하지 않는다."""
    undo = "10초 안에 되돌릴 수 있다"
    assert _what(live=True) == f"3건을 한 번에 세션에 전한다. {undo}"
    assert _what(live=True, n=1) == f"답을 세션에 전한다. {undo}"
    assert _what(live=True, wait=False) == f"3건을 한 번에 세션에 전한다. {undo}"                   # 산 세션이면 스위치와 상관없다(문항 17)
    assert _what() == f"다 답하면 세션이 이어 뜬다. {undo}"
    assert _what(n=2, stay=1, part=True) == f"나머지 1건까지 답해야 세션이 이어 뜬다. {undo}"
    assert _what(n=2, stay=1) == f"밀어 둔 1건까지 답해야 세션이 이어 뜬다. {undo}"
    assert _what(wait=False, stay=1, part=True) == f"답은 다음 회차가 읽는다. {undo}"
    assert _what(live=True, imgs=["7.3"]) == f"파일을 붙인 답(7.3)은 바로 올려 세션에 따로 전하고, 나머지 2건은 {undo}"
    assert _what(imgs=["7.3"]) == f"다 답하면 세션이 이어 뜬다. 파일을 붙인 답(7.3)은 바로 올리고, 나머지 2건은 {undo}"
    assert _what(n=1, live=True, imgs=["7.3"]) == "파일을 붙인 답(7.3)은 바로 올려 세션에 전한다"
    assert _what(n=0) == ""


def test_head_button_words_for_a_lone_bundle_match_the_server():
    import decision_panel as dp
    assert _send("S.headLabel(1, 0, true)") == {"act": "fill", "text": dp.FILL_ONE, "tip": dp.FILL_ONE_TIP}
    assert _send("S.headLabel(0, 1, true)") == {"act": "clear", "text": dp.UNFILL_ONE, "tip": dp.UNFILL_TIP}


def test_feel_constants_sit_at_the_top_of_the_card_script():
    """손맛 값은 `deccard.js` 머리의 상수다(이슈 #20056 문항 25) — 값은 설계의 「손맛 값 표」. 둘째 누름 막이만 공용 손맛 모듈
    `esqFeel.K.again` 을 읽는다(이슈 #20186 — 모듈 없는 대역에서는 같은 600 으로 물러선다)."""
    top = ui.DECCARD_JS[:ui.DECCARD_JS.index("/* ── 순수 함수 ── */")]
    for s in ("AUTO = true", "DWELL = 200", "TRANS = 300", "SHIFT = 24", "cubic-bezier(0.05,0.7,0.1,1)",
              "function againMs(){ var f = window.esqFeel; return f ? f.K.again : 600; }", "SLOP = 8", "VIB = 10"):
        assert s in top, s


def test_card_script_pan3_pieces():
    """스위치는 화면을 떠나지 않는다(302 를 따라가지 않는 fetch), 스위치는 보내는 중 잠금에서 빠진다, 떠날 때 beacon, 다 답함 줄은 「다음 결정 #번호」(`data-next`, 주소 접두 WDB)."""
    js = ui.DECCARD_JS
    assert "redirect: 'manual'" in js and "opaqueredirect" in js
    assert ".dc-foot button:not(.wait-sw)" in js
    assert "beacon(job.url, b.body)" in js[js.index("function leave(dying){"):js.index("'beforeunload'")]
    assert "다음 결정 #' + nx" in js and "WDB + '/issues/' + nx + '/talk#dec'" in js
    assert "lastNext = card.getAttribute('data-next')" in js


# ── 판 3 그림 손맛 ④(판단 22·23·32·40, 2회차 판단 10~13) ─────────────────────

def _send(expr):
    """web/decsend.js(보내기 공용 — 대화 카드·공유 판이 같이 쓴다)의 순수 함수를 node 위에서."""
    src = _HARNESS + str(ui.DECSEND_JS) + "\nvar S = window.esqDecSend;\n"
    return _node(src + "console.log(JSON.stringify(" + expr + "));")


_LIM = {"n": 20, "bytes": 300 * 1048576}


def _files(n, size=1048576, name="a.png", typ="image/png"):
    return json.dumps([{"name": name, "type": typ, "size": size} for _ in range(n)])


def test_limits_come_from_the_element_and_zero_means_unmeasured():
    got = _send("S.limitsOf({getAttribute: function(n){ return {'data-max-n': '20', 'data-max-bytes': '314572800'}[n] || null; }})")
    assert got == _LIM
    assert _send("S.limitsOf(null)") == {"n": 0, "bytes": 0}
    assert _send(f"S.overText({_files(99)}, S.limitsOf(null))") == ""          # 상한을 모르면 재지 않는다


def test_over_text_counts_files_then_total_bytes():
    """막는 줄(2회차 판단 12) — 21장이면 장 수, 20장 안인데 합계가 넘으면 크기. 딱 상한이면 넘지 않았다."""
    lim = json.dumps(_LIM)
    assert _send(f"S.overText({_files(20)}, {lim})") == ""
    assert _send(f"S.overText({_files(21)}, {lim})") == "한 번에 20개까지 보낸다 — 1개를 빼야 답이 나간다"
    assert _send(f"S.overText({_files(25)}, {lim})") == "한 번에 20개까지 보낸다 — 5개를 빼야 답이 나간다"
    assert _send(f"S.overText({_files(2, 150 * 1048576)}, {lim})") == ""
    assert _send(f"S.overText({_files(3, 101 * 1048576)}, {lim})") == "파일 합계가 300MB 를 넘는다 — 몇 개를 빼야 답이 나간다"
    assert _send(f"S.countText(3, {lim})") == "3 / 20개" and _send("S.countText(3, {n: 0})") == "3개"


def test_heic_detection_by_name_or_type_and_note_counts_only_heic():
    """HEIC 칸·알림 줄(2회차 판단 11) — 이름 꼬리나 형식 표로 가린다(형식 표가 빈 브라우저). 알림 줄은 HEIC·HEIF 만 센다."""
    fl = json.dumps([{"name": "IMG_1.HEIC", "type": "", "size": 2411724}, {"name": "x", "type": "image/heif", "size": 1},
                     {"name": "a.png", "type": "image/png", "size": 1}, {"name": "b.jpg", "type": "image/jpeg", "size": 1}])
    assert _send(f"{fl}.map(S.isHeic)") == [True, True, False, False]
    assert _send(f"S.heicNote({fl})") == "HEIC 2장은 미리보기 없이 보낸다 — 관제소가 JPEG 로 바꾼다"
    assert _send("S.heicNote([{name: 'a.heif', type: '', size: 1}])") == "HEIF 1장은 미리보기 없이 보낸다 — 관제소가 JPEG 로 바꾼다"
    assert _send("S.heicNote([{name: 'a.png', type: 'image/png', size: 1}])") == ""
    assert _send(f"{fl}.map(S.fmtOf)") == ["HEIC", "HEIF", "PNG", "JPG"]
    assert _send("S.fmtOf({name: '', type: ''})") == "그림"
    assert _send("S.npHtml({name: 'IMG_1.HEIC', type: '', size: 2411724})") == "<b>HEIC</b><span>2.3MB</span>"
    assert _send("S.NOPREV") == "미리보기를 못 하는 형식이다 — 보내면 관제소가 JPEG 로 바꾼다"
    assert _send("S.isImage({name: 'x.heic', type: ''})") is True
    assert _send("S.isImage({name: 'a.svg', type: 'image/svg+xml'})") is False      # 서버가 파일로 받는다
    # 붙인 것을 종류로 센 글(이슈 #20600) — 서버 `decisions.count_label` 과 같은 글
    pic, doc = "{name: 'a.png', type: 'image/png'}", "{name: 'run.log', type: 'text/plain'}"
    assert _send(f"S.gotText([{pic}, {doc}, {pic}])") == "그림 2장 · 파일 1개" == decisions.count_label(2, 1)
    assert _send(f"S.gotText([{doc}])") == "파일 1개" == decisions.count_label(0, 1)
    assert _send("S.gotText([])") == "" == decisions.count_label(0, 0)
    assert "&lt;b&gt;" in _send("S.fileHtml('', {name: '<b>', size: 1}, function(s){ return s.replace(/</g, '&lt;').replace(/>/g, '&gt;'); })")


def _key(**kw):
    o = {"ch": "1", "mod": False, "open": True, "typing": False, "dialog": False, "locked": False}
    o.update(kw)
    return _call(f"C.keyOf({json.dumps(o)})")


def test_card_number_keys_follow_the_info_face_meaning_and_guards():
    """카드 숫자 키(판단 40, 2회차 판단 13) — 1~9 그 보기, d 제안대로(keys.js `answerRow` 와 같은 뜻). 글 칸에 쓰는 중·겹창·접힌
    카드·Ctrl 류는 카드 키가 아니고(셸로 흘린다), 유예·올리는 중이면 받되 아무것도 안 한다('lock')."""
    assert _key(ch="1") == "1" and _key(ch="9") == "9" and _key(ch="d") == "prop"
    for c in ("0", "u", "x", "", "Enter"):
        assert _key(ch=c) == "", c
    assert _key(typing=True) == "" and _key(dialog=True) == "" and _key(open=False) == "" and _key(mod=True) == ""
    assert _key(locked=True) == "lock" and _key(ch="d", locked=True) == "lock"
    assert _key(locked=True, typing=True) == ""


def _fkey(**kw):
    o = {"ch": "a", "mod": False, "typing": False, "dialog": False, "has": True, "open": False}
    o.update(kw)
    return _call(f"C.foldKeyOf({json.dumps(o)})")


def test_fold_key_a_unfolds_and_folds_with_guards():
    """펴기·접기 키 `a`(이슈 #20220) — 접혀 있으면 펴고 펴져 있으면 접는다. 글 칸에 쓰는 중·겹창·Ctrl 류·카드 없는 화면·다른 글자는
    키가 아니다(셸로 흘린다)."""
    assert _fkey() == "unfold" and _fkey(open=True) == "fold"
    for c in ("b", "d", "1", "", "Escape"):
        assert _fkey(ch=c) == "", c
    assert _fkey(typing=True) == "" and _fkey(open=True, typing=True) == ""
    assert _fkey(dialog=True) == "" and _fkey(mod=True) == "" and _fkey(has=False) == ""
    js = ui.DECCARD_JS
    blk = js[js.index("/* 펴기·접기 키 `a`(이슈 #20220)"):js.index("/* 끌어 놓기(판단 22")]
    assert "if (!window._keyActs" in blk and "fold(true)" in blk and "openCard('', true)" in blk
    assert blk.rstrip().endswith("}, true);")


def test_fold_key_a_is_free_in_shell_and_listed():
    """`a` 는 셸 키(keys.js switch)가 안 쓰는 글자이고, 「이 화면 단축키」 표(keytable)의 결정 묶음에 대화 화면 조건으로 실린다."""
    import re
    import keytable
    import river_page
    shell = ui._web("keys.js")
    assert not re.search(r"case 'a':", shell)
    rows = [r for r in keytable.all_rows() if r.keys == ("a",)]
    assert rows[0].grp == "결정" and "#sessionchat" in rows[0].when
    # 둘째는 최근 2주의 안 끝난 이슈 목록(이슈 #20806)이다 — 그 화면의 문서에는 대화가 없어 결정 카드의 `a` 와 만나지 않는다
    assert [(r.grp, r.when) for r in rows[1:]] == [("화면 꼴", "#rv-root")]
    assert "sessionchat" not in river_page.render_page(None)


def test_card_script_pan3_taskd_pieces():
    """상한은 조각 값(`limitsOf(card)`)으로 재고 넘으면 보내기를 잠근다, 숫자 키·끌어 놓기는 잡기 단계(작성 줄 놓기·셸 키보다 먼저),
    단축키를 끈 화면(`_keyActs` 없음)에서는 숫자 키를 받지 않는다, 그림 보존은 결정의 초안과 함께 공용 저장으로."""
    js = ui.DECCARD_JS
    assert "X.limitsOf(card)" in js and "go.disabled = lock || k.L.off || !!ov;" in js
    assert "if (over(d)) { toLimit(); return; }" in js
    keys = js[js.index("/* 카드 숫자 키(판단 40"):js.index("/* 끌어 놓기(판단 22")]
    assert "if (!window._keyActs" in keys and "dialog[open]" in keys and keys.rstrip().endswith("}, true);")
    drop = js[js.index("/* 끌어 놓기(판단 22"):]
    assert "document.addEventListener('drop'" in drop and "'Files'" in drop and "dc-drop" in drop
    # 초안의 저장은 web/decsend.js `draft` 하나다(이슈 #20683) — 카드가 따로 여는 저장소는 없고, 끝난 결정의 것은 파일까지 지운다
    assert "indexedDB" not in js and "T.putFiles(" in js and "localStorage" not in js
    fin = js[js.index("function finish(did, gone, addr, unheard){"):js.index("/* 다 답함 줄을 이미 보인")]
    assert "forget(did, unheard || left || newer);" in fin      # 못 읽은 파일만 남긴다


def test_number_key_drops_a_chosen_free_mode_before_sending():
    """숫자 키는 그 번호 보기로 답한다 — 사람이 전에 「보기 대신」 갈래를 골라 뒀어도 보내기 전에 풀어야 opt 가 실린다
    (판 3 머지 전 리뷰 Important: 풀지 않으면 `modeOf` 가 사람이 누른 갈래를 지켜 글·파일만 나간다)."""
    src = (ROOT / "web" / "deccard.js").read_text(encoding="utf-8") if "ROOT" in globals() else \
        (__import__("pathlib").Path(__file__).resolve().parents[1] / "web" / "deccard.js").read_text(encoding="utf-8")
    i = src.index("if (act === 'lock') return;")
    j = src.index("if (!many && !hold) send();", i)
    body = src[i:j]
    assert "d.touched = true;" in body
    assert "if (d.mode === 'free') d.mode = '';" in body
    assert body.index("d.touched = true;") < body.index("if (d.mode === 'free') d.mode = '';")


# ── 새 결정 저절로 펴기(이슈 #20171) ─────────────────────────────────────────────────────────────

_SEEN = {"seen": True, "typing": False, "dialog": False, "open": False}


def _fresh(dids, base, **o):
    return _call(f"C.freshOf({json.dumps(dids)}, {json.dumps(base)}, {json.dumps(dict(_SEEN, **o))})")


def test_fresh_new_decision_opens_first_asked():
    """기준보다 큰 결정이 들어오면 새것 가운데 먼저 물은 것을 펴고 기준을 가장 큰 것으로 올린다."""
    assert _fresh(["7", "12", "11"], 9) == {"did": "11", "fresh": True, "base": 12}


def test_fresh_known_or_older_decisions_do_not_open():
    """새로 고침 전부터 있던 결정·앞 회차 줄로 올라온 옛 결정(기준 이하)은 펴지 않는다."""
    assert _fresh(["7", "9"], 9) == {"did": "", "fresh": False, "base": 9}
    assert _fresh([], 9) == {"did": "", "fresh": False, "base": 9}


@pytest.mark.parametrize("flag", ["typing", "dialog", "open"])
def test_fresh_busy_screen_is_not_interrupted_but_base_moves(flag):
    """글을 쓰는 중·겹창·이미 펴진 카드면 가로채지 않는다 — 기준은 올려 뒤늦게 펴지 않는다."""
    assert _fresh(["12"], 9, **{flag: True}) == {"did": "", "fresh": True, "base": 12}


def test_fresh_hidden_window_does_not_open():
    """창이 안 보이면 펴지 않는다(그때는 알림 몫이다)."""
    assert _fresh(["12"], 9, seen=False) == {"did": "", "fresh": True, "base": 12}


def test_fresh_initial_base_is_max_of_known():
    """처음 기준 — 카드의 결정과 흐름 줄 가운데 가장 큰 번호."""
    assert _call('C.freshOf(["3", "15", "8"], 0, {}).base') == 15


# ── 다른 기기에서 답한 결정(이슈 #20252) ─────────────────────────────────────────────────────────────

def _drift(card_open, card_all, server):
    return _call(f"C.driftOf({json.dumps(card_open)}, {json.dumps(card_all)}, {json.dumps(server)})")


def test_drift_answered_elsewhere_is_caught():
    """카드에서 열린 장이 서버 열린 목록(조각 `data-decs`)에 없으면 다른 곳에서 답한 것이다 — 뒤에서 맞춘다."""
    assert _drift(["8", "9"], ["8", "9"], "9") is True
    assert _drift(["8"], ["8"], "") is True                    # 마지막 하나를 답했다


def test_drift_reopened_elsewhere_is_caught():
    """카드에서 답한 장이 서버에서 다시 열렸다."""
    assert _drift(["9"], ["8", "9"], "8,9") is True


def test_drift_in_step_or_new_or_old_fragment_is_quiet():
    """같으면 그대로. 카드에 없는 새 결정은 `freshOf` 몫이고, `data-decs` 없는 옛 조각(null)은 견주지 않는다."""
    assert _drift(["8", "9"], ["7", "8", "9"], "8,9") is False
    assert _drift(["8"], ["8"], "8,12") is False
    assert _drift(["8"], ["8"], None) is False


def test_drift_is_checked_on_every_flow_fragment():
    """흐름 조각을 그릴 때마다(`tk:frag`) 견주고, 어긋나면 펴 있든 접혀 있든 `sync` — 따로 묻는 고리를 두지 않는다."""
    src = str(ui.DECCARD_JS)
    assert "root.addEventListener('tk:frag', fresh);" in src        # 집중 보기를 나갈 때도 같은 함수를 부른다(#20741)
    body = src[src.index("function fresh(){"):]
    body = body[:body.index("\n  }\n")]
    assert "driftOf(arts().filter(isOpen).map(didOf), arts().map(didOf), fr.getAttribute('data-decs'))) sync();" in body
    assert "setInterval" not in body and "setTimeout" not in body


def test_missing_card_is_only_a_new_open_decision_without_a_page():
    """카드 받기가 진 새 결정(이슈 #20741) — 흐름에 서 있고 서버에 열려 있는데 카드에 없는, 기준보다 새것만이다. 답한 것·옛것·이미 든 것은 아니다."""
    def miss(flow, card, server, base):
        return _call(f"C.missOf({json.dumps(flow)}, {json.dumps(card)}, {json.dumps(server)}, {base})")
    assert miss(["7", "9"], [], "7,9", 7) == [9]
    assert miss(["9"], ["9"], "9", 7) == []
    assert miss(["9"], [], "", 7) == [] and miss(["9"], [], None, 7) == []


def test_fold_key_a_goes_to_the_ask_card_on_an_ask_issue():
    """팀원 요청 이슈(이슈 #20494 판 2 Task 6) — 대화 면에 결정 카드가 없고 「요청 카드에서 답하기」(`a.tk-ask`)가 서 있으면 `a` 는 그
    링크로 간다(답 줄임키가 요청 카드로 간다). 글 칸에 쓰는 중·겹창·Ctrl 류는 여전히 키가 아니다. 흐름의 「결정 카드에서 답하기」
    (`a[data-dec]`)도 카드가 없으면 그 링크로 간다."""
    assert _fkey(has=False, ask=True) == "ask"
    assert _fkey(has=False, ask=True, typing=True) == "" and _fkey(has=False, ask=True, mod=True) == ""
    assert _fkey(has=False, ask=True, dialog=True) == "" and _fkey(has=False, ask=True, ch="b") == ""
    assert _fkey(has=False) == "" and _fkey(ask=True) == "unfold"
    js = ui.DECCARD_JS
    blk = js[js.index("/* 펴기·접기 키 `a`(이슈 #20220)"):js.index("/* 끌어 놓기(판단 22")]
    assert "a.tk-ask" in blk and "act === 'ask'" in blk
    click = js[js.index("/* 여는 길 — 띠(`#dec`)"):js.index("if ((b = t.closest('.dc-out'))")]
    assert "a.tk-ask" in click and "!card" in click


# ---- 승인 카드의 「고칠 곳을 적는다」(이슈 #20611) — 글·파일 없이는 안 나간다 ----------------

_FIX = {"did": "14", "kind": "opt", "sug": "", "sq": "", "nq": 1, "fix": "2"}


def _fix(entries, o):
    return _call(f"(function(){{var s = C.pick({json.dumps(_FIX)}, {json.dumps(entries)}, {json.dumps(o)});"
                 f"var mode = C.modeOf(s, {{chosen: '', touched: true}});"
                 f"return {{done: C.complete(s), L: C.goLabel(s, {{draft: !!(s.text || s.imgs), mode: mode}}), hint: C.hintOf(s),"
                 f" fields: C.fields({json.dumps(_FIX)}, s, {{mode: mode, text: {json.dumps('머리글' if o.get('text') else '')}}}),"
                 f" now: C.nowOf(s, {{heads: ['고칠 곳을 적는다'], mode: mode, text: s.text}})}};}})()")


def test_the_fix_choice_without_text_is_locked_and_asks_for_the_text():
    got = _fix([["d14_opt", "2"]], {})
    assert got["done"] is False and got["L"] == {"t": "고칠 곳을 적는다", "off": True} and got["hint"] == "고칠 곳"
    assert got["now"] == {"l": "", "a": "고칠 곳을 적는다", "p": ""}


def test_the_fix_choice_with_text_or_a_file_can_be_sent():
    got = _fix([["d14_opt", "2"]], {"text": True})
    assert got["done"] is True and got["L"] == {"t": "고른 대로 답하기", "off": False}
    assert got["fields"] == [["opt", "2"], ["text", "머리글"]]
    assert _fix([["d14_opt", "2"]], {"imgs": 1})["done"] is True
    assert _fix([["d14_opt", "1"]], {})["L"] == {"t": "고른 대로 답하기", "off": False}


def test_the_shared_panel_holds_the_fix_choice_until_there_is_text():
    src = _HARNESS + str(ui.DECSEND_JS) + str(ui.DECPANEL_JS) + "\nvar P = window.esqDecPanel;\n"
    body = """var m = %s, look = function(e){ var b = P.state(m, e); return {L: P.label([b]),
      posts: P.posts([m], e, 'T', 7, 'now').map(function(p){ return p.data; })}; };
console.log(JSON.stringify([look([['d14_opt', '2']]), look([['d14_opt', '2'], ['note', 'x']]), look([['d14_opt', '1']])]));""" % json.dumps(dict(_FIX, touched=True))
    empty, noted, yes = _node(src + body)
    assert empty == {"L": {"text": "고칠 곳을 적는다", "disabled": True}, "posts": []}
    assert noted["L"]["disabled"] is False and "d14_opt=2&d14_text=x" in noted["posts"][0]
    assert yes["L"]["disabled"] is False and "d14_opt=1" in yes["posts"][0]
