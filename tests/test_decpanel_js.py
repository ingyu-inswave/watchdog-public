"""web/decpanel.js 의 순수 함수(이슈 #2349 Task 5, 판단 53·80·81·82) — 주 단추 글·잠금(`label`)과 판 폼의 값 → POST 목록(`posts`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqDecPanel` 을 부른다
(test_decide_js.py 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결은 글자 단언으로만 잰다(라이브 손짓은 Task 9)."""
import json
import os
import re
import shutil
import subprocess
import urllib.parse

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — decpanel.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)      # `-e` 인자 하나는 128KB 를 못 넘는다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}};
var window = {addEventListener: noop};
"""


def _call(expr):
    src = str(ui.DECSEND_JS) + str(ui.DECPANEL_JS)      # 채울 칸·일괄 단추 글은 보내기 공용에 있다
    return _node(_HARNESS + src + "\nvar P = window.esqDecPanel;\nconsole.log(JSON.stringify(" + expr + "));")


def _label(blocks):
    return _call(f"P.label({json.dumps(blocks)})")


def _posts(meta, entries, token="T", iid=7, back="now"):
    out = _call(f"P.posts({json.dumps(meta)}, {json.dumps(entries)}, {json.dumps(token)}, {iid}, {json.dumps(back)})")
    return [(p["action"], urllib.parse.parse_qsl(p["data"])) for p in out]


_B = {"kind": "bundle", "n": 2, "picked": 2, "prop": True, "changed": False, "sq": False, "text": False}


def test_label_single_bundle():
    assert _label([_B]) == {"text": "제안대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, picked=1, prop=False)]) == {"text": "물음 2개 중 1개 골랐다", "disabled": True}
    assert _label([dict(_B, sq=True)]) == {"text": "현 상태 유지로 답하기", "disabled": False}


def test_label_single_opt_has_no_count():
    assert _label([dict(_B, kind="opt", n=1, picked=1)]) == {"text": "제안대로 답하기", "disabled": False}
    assert _label([dict(_B, kind="opt", n=1, picked=0, prop=False)]) == {"text": "물음 1개 중 0개 골랐다", "disabled": True}


def test_label_free_text():
    free = {"kind": "free", "n": 1, "picked": 0, "prop": False, "changed": False, "sq": False}
    assert _label([dict(free, text=False)]) == {"text": "답 보내기", "disabled": True}
    assert _label([dict(free, text=True)]) == {"text": "답 보내기", "disabled": False}


def test_label_many():
    assert _label([_B, _B]) == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    assert _label([_B, dict(_B, picked=0)]) == {"text": "답하기 (결정 2 중 1)", "disabled": False}
    assert _label([dict(_B, picked=0), dict(_B, picked=1)]) == {"text": "답하기 (결정 2 중 0)", "disabled": True}
    assert _label([_B, dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (결정 2)", "disabled": False}


_M11 = {"did": "11", "kind": "bundle", "sug": "0,1", "sq": "", "nq": 2}
_M12 = {"did": "12", "kind": "opt", "sug": "2", "sq": "3", "nq": 1}
_TB = [["token", "T"], ["back", "now"]]


_ANS = "/issues/7/decisions/answers"


def _one(entries):
    """`answers` 본문에서 token·back 뒤의 칸들."""
    assert entries[:2] == [("token", "T"), ("back", "now")]
    return entries[2:]


def test_posts_one_answers_request_for_every_kind():
    """이슈 #20056 판단 26 — 그림 없는 답은 몇 건이든, 제안 그대로여도, 하나여도 `answers` 요청 하나다. 칸 이름은 `d<id>_` + 한 건 답의 칸."""
    free = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1}
    en = _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["d12_opt", "1"], ["d13_text", " 이렇게 "], ["d15_sq", "3"], ["note", ""]]
    got = _posts([_M11, _M12, free, _M15], en)
    assert [a for a, _ in got] == [_ANS]
    assert _one(got[0][1]) == [("d", "11"), ("d11_b0", "0"), ("d11_b1", "1"), ("d", "12"), ("d12_opt", "1"),
                               ("d", "13"), ("d13_text", "이렇게"), ("d", "15"), ("d15_opt", "3"), ("d15_sq", "1")]
    got = _posts([_M12], _TB + [["d12_opt", "2"]])                   # 하나여도 같다
    assert got == [(_ANS, [("token", "T"), ("back", "now"), ("d", "12"), ("d12_opt", "2")])]


def test_posts_note_goes_where_the_server_reads_it():
    """덧붙인 글은 묶음이면 `note`, 나머지는 `text` — 끝점은 `note` 를 `b0…` 와 함께일 때만 읽는다."""
    free = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1}
    en = _TB + [["d11_b0", "1"], ["d11_b1", "0"], ["d12_opt", "2"], ["d13_text", "이렇게"], ["d15_sq", "3"], ["note", "왜"]]
    (_a, data), = _posts([dict(m, touched=True) for m in (_M11, _M12, free, _M15)], en)
    assert ("d11_note", "왜") in data and ("d12_text", "왜") in data and ("d13_text", "이렇게 — 왜") in data
    assert ("d15_text", "왜") in data and "d12_note" not in dict(data)


def test_posts_take_the_note_of_each_decision():
    """이슈 #20683 — 결정이 여럿인 판은 글 칸이 결정마다 하나다(`d<id>_note`). 제 칸이 있으면 함께 쓰는 `note` 는 보지 않는다."""
    en = _TB + [["d11_b0", "1"], ["d11_b1", "0"], ["d11_note", "첫째"], ["d12_opt", "2"], ["d12_note", ""], ["note", "공용"]]
    (_a, data), = _posts([dict(_M11, touched=True), dict(_M12, touched=True)], en)
    assert ("d11_note", "첫째") in data and "d12_text" not in dict(data)


def test_posts_keep_the_text_of_a_free_decision_under_status_quo():
    """자유 글 결정에서 현 상태 유지를 켜도 쓴 글은 함께 나간다 — 대화 카드와 같다(이슈 #20683)."""
    m = {"did": "13", "kind": "free", "sug": "", "sq": "3", "nq": 1, "touched": True}
    (_a, data), = _posts([m], _TB + [["d13_text", "이렇게"], ["d13_sq", "3"], ["d13_note", "덧"]])
    assert _one(data) == [("d", "13"), ("d13_opt", "3"), ("d13_sq", "1"), ("d13_text", "이렇게 — 덧")]


def test_text_instead_of_options_goes_alone():
    """「보기 대신 이 글로」(`mode` 가 free)로 둔 초안은 판에서도 글만 나간다. 덧붙임(attach)은 손대지 않은 제안에도 보기를 싣는다(이슈 #20683)."""
    en = _TB + [["d12_opt", "2"], ["note", "글"]]
    (_a, data), = _posts([dict(_M12, mode="free")], en)
    assert _one(data) == [("d", "12"), ("d12_text", "글")]
    assert _call(f"P.label([P.state({json.dumps(dict(_M12, mode='free'))}, {json.dumps(en)})])") == {"text": "글·파일로 답하기", "disabled": False}
    assert _img_posts([dict(_M12, imgs=1, mode="attach")], en) == [("/decisions/12/answer", [("token", "T"), ("opt", "2"), ("text", "글")], True)]
    assert _call(f"P.label([P.state({json.dumps(dict(_M12, reading=True))}, {json.dumps(en)})])") == {"text": "붙인 파일을 읽는 중", "disabled": True}


def test_text_on_an_untouched_proposal_or_a_half_picked_bundle_goes_alone():
    """이슈 #20683 — 손대지 않은 제안과 덜 고른 묶음에 쓴 글은 글만 나간다(대화 카드와 같다). 사람이 고르면 보기에 덧붙는다."""
    en = _TB + [["d12_opt", "2"], ["d11_b0", "0"], ["d12_note", "글"], ["d11_note", "덜 고른 글"]]
    (_a, data), = _posts([_M12, dict(_M11, touched=True)], en)
    assert _one(data) == [("d", "12"), ("d12_text", "글"), ("d", "11"), ("d11_text", "덜 고른 글")]
    (_a, data), = _posts([dict(_M12, touched=True)], en)
    assert _one(data) == [("d", "12"), ("d12_opt", "2"), ("d12_text", "글")]


def test_note_on_the_suggested_option_is_not_just_the_suggestion():
    """이슈 #20683 — 제안과 같은 보기를 고르고 글을 덧붙였으면 대화 카드처럼 「고른 대로 답하기」다."""
    m, en = dict(_M12, touched=True), _TB + [["d12_opt", "2"]]
    assert _call(f"P.label([{_state(m, en)}])")["text"] == "제안대로 답하기"
    assert _call(f"P.label([{_state(m, en + [['d12_note', '덧붙인 글']])}])")["text"] == "고른 대로 답하기"


def test_posts_leave_out_what_is_not_picked():
    """일부만 골라도 고른 것만 나간다(판단 32). 덜 고른 묶음과 빈 글은 고른 것이 아니다."""
    m14 = {"did": "14", "kind": "opt", "sug": "", "sq": "", "nq": 1}
    free = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1}
    (_a, data), = _posts([_M11, _M12, m14, free], _TB + [["d11_b0", "0"], ["d12_opt", "1"], ["d13_text", "  "]])
    assert [v for k, v in data if k == "d"] == ["12"]
    assert _posts([_M11, free], _TB + [["d11_b0", "0"], ["d13_text", "  "]]) == []


def test_posts_split_only_over_the_beacon_limit():
    """본문이 60,000자를 넘을 때만 결정 단위로 나눈다(구현 계약 「떠날 때」) — beacon 은 64KB 를 넘으면 통째로 버려진다."""
    frees = [{"did": str(d), "kind": "free", "sug": "", "sq": "", "nq": 1} for d in (21, 22, 23)]
    en = _TB + [[f"d{d}_text", "가" * 3000] for d in (21, 22, 23)]           # 한 글자가 9자로 늘어 결정마다 27,000자
    out = _call(f"P.posts({json.dumps(frees)}, {json.dumps(en)}, 'T', 7, 'now')")
    assert [p["dids"] for p in out] == [[21, 22], [23]] and all(len(p["data"]) < 60000 for p in out)
    assert all(p["action"] == _ANS and p["data"].startswith("token=T&back=now&d=") for p in out)


def test_posts_base_prefix():
    out = _call(f"P.posts({json.dumps([_M12])}, {json.dumps(_TB + [['d12_opt', '1']])}, 'T', 7, 'now', '/wd')")
    assert out[0]["action"] == "/wd/issues/7/decisions/answers"


def _state(m, en, **kw):
    return f"P.state({json.dumps(dict(m, **kw))}, {json.dumps(en)})"


def _fills(m, en, **kw):
    return _call(f"P.fills({json.dumps(dict(m, **kw))}, {_state(m, en, **kw)})")


def test_fills_only_empty_questions_of_suggested_decisions():
    """이슈 #20056 판단 15·16·21 — 빈 물음만 채운다. 사람이 다른 보기·글·파일·현 상태 유지로 답한 결정, 다 고른 결정, 밀어 둔 결정,
    제안 없는 결정은 건드리지 않는다."""
    assert _fills(_M12, _TB) == {"opt": "2"} and _fills(_M15, _TB) == {"sq": "3"}
    assert _fills(_M11, _TB) == {"b0": "0", "b1": "1"}
    assert _fills(_M11, _TB + [["d11_b0", "1"]]) == {"b1": "1"}              # 사람이 바꾼 물음은 두고 나머지만
    assert _fills(_M12, _TB + [["d12_opt", "1"]]) is None
    assert _fills(_M12, _TB + [["d12_sq", "3"]]) is None
    assert _fills(_M11, _TB + [["d11_b0", "1"], ["d11_b1", "0"]]) is None
    assert _fills(_M12, _TB, imgs=1) is None and _fills(_M12, _TB, parked=True) is None
    assert _fills(dict(_M12, sug=""), _TB) is None
    only_sq = {"did": "16", "kind": "free", "sug": "1", "sq": "1", "nq": 1}
    assert _fills(only_sq, _TB) == {"sq": "1"} and _fills(only_sq, _TB + [["d16_text", "글"]]) is None


def test_head_button_words_match_the_server():
    import decision_panel as dp
    assert _call("P.headLabel(3, 1)") == {"act": "fill", "text": dp.FILL.format(n=3), "tip": dp.FILL_TIP.format(n=3)}
    assert _call("P.headLabel(0, 2)") == {"act": "clear", "text": dp.UNFILL.format(n=2), "tip": dp.UNFILL_TIP}
    assert _call("P.headLabel(0, 0)") is None


def test_first_label_matches_the_server():
    """서버가 그린 처음 글(`go_label`)과 스크립트가 같은 폼에서 다시 지은 글이 같다 — 어긋나면 판을 여는 순간 단추가 바뀐다."""
    import decision_panel as dp
    from test_decision_panel import AT, DFLT, PLAIN, REC, SEED, _row
    cases = [[_row(DFLT)], [_row(REC)], [_row(PLAIN)], [_row(SEED)], [_row(SEED), _row(DFLT, did=12)],
             [_row(DFLT), _row(REC, did=12, deferred_at=AT)]]
    for rows in cases:
        html, blocks = dp.render("T", {"id": 7, "title": "t"}, rows, prior={}), []
        en = [[n, v] for n, v in re.findall(r'<input type="(?:radio|checkbox)" name="(\w+)" value="(\w+)"[^>]* checked', html)]
        for tag in re.findall(r'<fieldset class="dp-d"[^>]*>', html):
            a = dict(re.findall(r'data-(\w+)="([^"]*)"', tag))
            blocks.append(_state({k: a[k] for k in ("did", "kind", "sug", "sq", "nq")}, en))
        text, locked = dp.go_label(dp.models(rows))
        assert _call(f"P.label([{','.join(blocks)}])") == {"text": text, "disabled": locked}


def test_decpanel_wiring():
    js = str(ui.DECPANEL_JS)
    for s in ("[data-dp-go]", "esqSwipe.defer(", "posts:", "{s}초 뒤 보냄", "esqRowPanel.open(",
              "손댈 것을 다 끝냈다", "data-dirty", "esqRecent.add(", "window.nxRefetch", "rp-gone",
              "이미 답했다 — 다른 곳에서", "new URLSearchParams("):
        assert s in js, s


def test_sent_toast_points_at_the_issue_record_not_the_now_screen():
    """답 알림의 되돌리기 안내(#20145 판 2) — 「지금」 화면과 그 「방금 처리」는 걷혔다. 사람이 답한 결정의 「답 고치기」는 이슈 정보 면
    기록에 있다(`timeline._reopen_form`). 그림 없는 답과 그림과 함께 보낸 답 두 알림이 같은 글이다."""
    js = str(ui.DECPANEL_JS)
    assert js.count("+'되돌리려면 이슈 정보의 기록에서 「답 고치기」'") == 2
    assert "「지금」 화면 " not in js and "「방금 처리」에서 「결정 다시 열기」" not in js


def test_posts_carry_their_decision_ids():
    """리뷰 I2(a) — POST 마다 그 POST 가 답하는 결정 id 를 단다. 일부만 받아졌을 때 받아진 결정을 다시 보내지 않는 데 쓴다."""
    m14 = {"did": "14", "kind": "opt", "sug": "", "sq": "", "nq": 1}
    out = _call(f"P.posts({json.dumps([_M11, dict(_M12, imgs=1), m14])}, "
                f"{json.dumps(_TB + [['d11_b0', '0'], ['d11_b1', '1'], ['d12_opt', '1'], ['d14_opt', '2']])}, 'T', 7, 'now')")
    assert [p["dids"] for p in out] == [[11, 14], [12]]


def test_decpanel_partial_failure_wiring():
    """리뷰 I2(a) — 엔진의 onFail({sent, left}) 를 받아 받아진 결정을 기억하고(`gone`), 손댈 것을 다시 받는다. 다시 누르면
    받아진 결정은 POST 목록에서 뺀다. 서버가 일부만 거절했으면(`refused`) 엔진의 「받지 않은 답이 있다」를 덮지 않는다(이슈 #20056)."""
    js = str(ui.DECPANEL_JS)
    for s in ("onFail:function(r){", "gone[d]=1", "return !gone[+m.did]&&!flying[+m.did]&&!shellHas(key,m.did);", "part(sh,function(m){return ok(m)&&",
              "dids:q.dids", "if(!ds.length&&!(r&&r.refused))S.toast(FAIL);", "window.nxRefetch(document.querySelector('.nw-todo[data-src]'))"):
        assert s in js, s



def test_answer_marks_and_keeps_row_until_saved():
    """이슈 #20004 설계 2.6 — 누른 즉시 「보내는 중」 표지(행은 접지 않고 유예만), 결정마다 다른 화면 칸, 저장되면 「저장됨」 뒤
    접기, 아무것도 안 받아졌으면 「못 보냈다 — 다시 눌러 주세요」."""
    src = str(ui.DECPANEL_JS)
    assert "keep:true" in src.replace(" ", "")
    for s in ("wdFresh", "pendPut", "pendDone", "'sending'", "'saved'", "못 보냈다 — 다시 눌러 주세요"):
        assert s in src, s
    assert "o.keep" in str(ui.SWIPE_JS)
    # 파일을 붙인 답(sendPhotos)도 같은 표지·칸 — 받아지면 「저장됨」 2초 뒤 알림, 실패·멈춤이면 표지를 걷고 칸을 비운다(fix 1)
    send = src[src.index("function sendPhotos(sh,go){"):src.index("/* 주 단추(원본·판·시트 어디든)")]
    for s in ("mark('sending')", "fr('pendPut',iid,d)", "fr('pendDone',did)", "mark('saved',new Date())", "},SAVED_MS);",
              "if(!keep)mark(null)", "toast(FAIL)"):
        assert s in send, s
    assert "if(sent==='beacon'){unpend(true);" in src

_M15 = {"did": "15", "kind": "opt", "sug": "3", "sq": "3", "nq": 1}


def test_status_quo_proposal_counts_as_proposal():
    """리뷰 I1 — 제안이 현 상태 유지(서버가 그 상자를 미리 켠다)면 주 단추는 서버 `go_label` 과 같은 「현 상태 유지로 답하기」,
    결정 여럿이면 「제안대로」에 든다. 보낼 때는 그 번호와 `sq=1` 이다."""
    en = _TB + [["d15_sq", "3"]]
    one = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(en)})])")
    assert one == {"text": "현 상태 유지로 답하기", "disabled": False}
    en2 = en + [["d11_b0", "0"], ["d11_b1", "1"]]
    two = _call(f"P.label([P.state({json.dumps(_M11)}, {json.dumps(en2)}), P.state({json.dumps(_M15)}, {json.dumps(en2)})])")
    assert two == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    got = _posts([_M15], en)
    assert got == [(_ANS, [("token", "T"), ("back", "now"), ("d", "15"), ("d15_opt", "3"), ("d15_sq", "1")])]
    # 상자를 끄면 아무것도 안 고른 것이다 — 잠긴다
    off = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(_TB)})])")
    assert off == {"text": "물음 1개 중 0개 골랐다", "disabled": True}


# ── 이슈 화면 뿌리(`[data-dp-root]`, 이슈 #2344 판 4) — 진짜 브라우저로 잰다 ─────────────────────────────

def test_issue_root_wiring_leaves_the_now_screen_path_alone():
    """뿌리는 `.rp-row` 또는 `[data-dp-root]`(복제본 `.sheet`·`.rp-panel` 안은 아니다). 지금 쪽 행만 손댈 것을 다시 받고
    데스크톱 판을 다음 행으로 옮긴다 — 이슈 화면 뿌리는 flow.js `_wfAnswered` 를 부른다."""
    js = str(ui.DECPANEL_JS)
    for s in ("var ROOT='.rp-row,[data-dp-root]';", "!r.closest('.sheet,.rp-panel')", "var rp=row.matches('.rp-row'),",
              "window._wfAnswered(row)", "if(rp&&row.isConnected&&!S.phone()&&window.esqRowPanel){", "boxForm(go)"):
        assert s in js, s


PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_ROOT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test', IID = P.iid;
const out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 60 && !f(); i++) await wait(50); }
/* 쪽 하나 — `/issues` 는 그 장면의 쪽, 패널·목록 조각은 서버 글, POST 는 받아 적는다. 가로챈 응답의 303 을 fetch 가 따라가지
   못해(Playwright route) 쪽의 fetch 가 POST 만 「`/issues` 로 돌아왔다」(흐름 복귀 `back=flow` 의 PRG)로 바꿔 돌려준다 */
async function open(pageHtml, opts, listBody){
  const ctx = await b.newContext(opts);
  const log = { posts: [], gets: [], gone: false };
  await ctx.addInitScript(() => { const f = window.fetch.bind(window);
    window.fetch = (u, o) => (o && o.method === 'POST')
      ? f(u, o).then(() => ({ ok: true, status: 200, redirected: true, url: location.origin + '/issues' })) : f(u, o); });
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      if (log.cut) return route.abort();
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>ok</p>' }); }
    log.gets.push(u.pathname);
    if (u.pathname === `/issues/${IID}/panel`) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: log.gone ? P.panelGone : P.panel });
    const other = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);   /* 다른 행의 패널 — 판 없는 조각 */
    if (other) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: `<div data-panel="${other[1]}"><p>패널 ${other[1]}</p></div>` });
    if (u.pathname === '/issues/flow') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: listBody || P.list });
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: pageHtml });
  });
  const page = await ctx.newPage();
  await page.clock.install();
  await page.goto(ORIGIN + '/issues');
  await page.clock.runFor(200);
  return { ctx, page, log };
}
const n = (log, p) => log.gets.filter((x) => x === p).length;
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const PANEL = `/issues/${IID}/panel`, DESK = { viewport: { width: 1280, height: 900 } };
/* 입력 표지(이슈 #20004 설계 2.6) — 결정 자리 머리의 표지 글·다른 탭 알약 수·보내는 중 칸 */
const marks = (pg) => pg.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
  return { mark: r ? [].map.call(r.querySelectorAll('.fr-mark'), (m) => m.textContent) : null,
           pills: r ? r.querySelectorAll('.fr-pend').length : null, pend: localStorage.getItem('wd.pendans') }; });
async function untilEval(pg, f){ for (let i = 0; i < 60; i++) { if (await pg.evaluate(f)) return; await wait(50); } }
/* 그 행의 동작 판을 연다 — 데스크톱 행 한 번 누름(이슈 #20255) */
const call = (pg, id) => pg.click(`[data-key="issue-${id}"] [data-nav-main]`);
async function desk(){
  const o = await open(P.desk, DESK);
  await call(o.page, IID);
  await until(() => n(o.log, PANEL) >= 1); await o.page.clock.runFor(100);
  await o.page.waitForSelector('[data-pane=detail] [data-dp-root] [data-dp-go]');
  return o;
}
try {
  /* 데스크톱 패널 — 보기를 바꾸고 주 단추 → 판이 접히고 유예 토스트, 10초 뒤 POST, 받아지면 패널·목록을 다시 받는다 */
  { const { ctx, page, log } = await desk();
    const go = '[data-pane=detail] [data-dp-go]';
    out.first = await page.textContent(go);
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    out.picked = await page.textContent(go);
    await page.click(go); await page.clock.runFor(400);
    out.folded = await page.evaluate(() => getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display);
    out.sending = await marks(page);
    out.deferToast = await toast(page);
    out.postsDuringUndo = log.posts.length;
    await page.clock.runFor(10500);
    await until(() => log.posts.length >= 1);
    await untilEval(page, () => !!document.querySelector('[data-pane=detail] [data-dp-root] .fr-mark.ok'));
    out.saved = await marks(page);
    out.savedShown = await page.evaluate(() => getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display);
    out.panelGetsBeforeFold = n(log, PANEL);
    await page.clock.runFor(2100);
    await until(() => n(log, PANEL) >= 2 && n(log, '/issues/flow') >= 1);
    await wait(200); await page.clock.runFor(50);
    out.posts = log.posts; out.panelGets = n(log, PANEL); out.listGets = n(log, '/issues/flow');
    out.sentToast = await toast(page);
    out.recent = await page.evaluate(() => JSON.parse(sessionStorage.getItem('dlg-recent') || '[]').map((x) => [x.iid, x.kind, x.dids]));
    out.boardBack = await page.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
      return !!r && getComputedStyle(r).display !== 'none'; });
    await ctx.close(); }
  /* 되돌리기 — 판을 되살리고 아무것도 안 보낸다 */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="1"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    await page.click('.nx-toast button'); await page.clock.runFor(11000); await wait(300);
    out.undo = { posts: log.posts.length, panelGets: n(log, PANEL), shown: await page.evaluate(() =>
      getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display !== 'none'), marks: await marks(page) };
    await ctx.close(); }
  /* 다른 탭(같은 브라우저) — 그 탭의 같은 결정 자리에 알약, 누른 탭은 표지 하나만(알약과 겹쳐 서지 않는다). 되돌리면 둘 다 걷힌다 */
  { const { ctx, page, log } = await desk();
    const p2 = await ctx.newPage(); await p2.goto(ORIGIN + '/issues'); await call(p2, IID);
    await p2.waitForSelector('[data-pane=detail] [data-dp-root] [data-dp-go]');
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    await untilEval(p2, () => !!document.querySelector('[data-pane=detail] [data-dp-root] .fr-pend'));
    out.otherTab = { mine: await marks(page), other: await marks(p2) };
    await page.click('.nx-toast button'); await page.clock.runFor(100);
    await untilEval(p2, () => !document.querySelector('[data-pane=detail] [data-dp-root] .fr-pend'));
    out.otherTabUndo = { mine: await marks(page), other: await marks(p2) };
    await ctx.close(); }
  /* 끊김 — 아무것도 안 받아졌다: 표지·칸을 걷고 「못 보냈다 — 다시 눌러 주세요」, 결정 자리는 그대로 */
  { const { ctx, page, log } = await desk();
    log.cut = true;
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    await page.clock.runFor(10500);
    await until(() => log.posts.length >= 1);
    await untilEval(page, () => !document.querySelector('[data-pane=detail] [data-dp-root] .fr-mark'));
    await wait(100);
    out.cut = { toast: await toast(page), marks: await marks(page), shown: await page.evaluate(() =>
      getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display !== 'none') };
    await ctx.close(); }
  /* 복제본 안의 뿌리 표식은 뿌리가 아니다 — 시트(`.sheet`)에 든 판의 주 단추를 눌러도 이 파일은 보내지 않는다 */
  { const { ctx, page, log } = await desk();
    await page.evaluate(() => { const s = document.createElement('div'); s.className = 'sheet on';
      s.innerHTML = document.querySelector('[data-pane=detail] [data-dp-root]').outerHTML; document.body.appendChild(s);
      s.querySelector('input[value="2"]').click(); });
    await page.click('.sheet [data-dp-go]'); await page.clock.runFor(11000); await wait(300);
    out.clone = { posts: log.posts.length, toast: await toast(page) };
    await ctx.close(); }
  /* 판단 85 — 판에서 고른 채 다른 곳에서 답했다: 30초 갱신이 받은 패널에 그 판이 없으면 「이미 답했다」 줄 + 주 단추 잠금,
     보기를 다시 바꿔도 잠긴 채 */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    log.gone = true;
    await page.clock.runFor(30500);
    await until(() => n(log, PANEL) >= 2); await wait(200); await page.clock.runFor(50);
    const st = () => page.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
      const g = r && r.querySelector('.rp-gone');
      return { line: g ? g.textContent : null, locked: r.querySelector('[data-dp-go]').disabled,
               dirty: r.querySelector('form.dp').hasAttribute('data-dirty') }; });
    out.goneLocked = await st();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="1"])');
    out.goneAfterPick = await st();
    out.gonePosts = log.posts.length;
    await ctx.close(); }
  /* 폰 — 목록 행이 원본 뿌리(폰 시트가 원본 단추를 누르는 길): 행을 접고, 받아지면 목록만 다시 받는다(패널 없음) */
  { const { ctx, page, log } = await open(P.phone, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    await page.evaluate(() => { const i = document.querySelector('.wf-row input[value="2"]'); i.checked = true;
      i.dispatchEvent(new Event('change', { bubbles: true })); document.querySelector('.wf-row [data-dp-go]').click(); });
    await page.clock.runFor(400);
    out.phoneFolded = await page.evaluate(() => getComputedStyle(document.querySelector('.wf-row')).display);
    await page.clock.runFor(10500);
    await until(() => log.posts.length >= 1); await wait(200);
    await page.clock.runFor(2100);
    await until(() => n(log, '/issues/flow') >= 1);
    out.phone = { posts: log.posts.map((p) => p.path), panelGets: n(log, PANEL), listGets: n(log, '/issues/flow') };
    await ctx.close(); }
  /* 리뷰 I1 — 유예 중인 결정이 답할 수 있는 꼴로 다시 서도 두 번째 누름은 POST 를 또 보내지 않는다. 데스크톱: 답 → 다른 행의 판 →
     처음 행의 판으로 돌아와 아직 열린 판을 새로 받음 → 보기는 잠겼고 주 단추가 「지금 보내기」라 처음 답이 바로 나간다(이슈 #20024) */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    const t0 = await toast(page);
    await call(page, 90);
    await until(() => n(log, "/issues/90/panel") >= 1); await wait(100); await page.clock.runFor(50);
    await call(page, IID);
    await until(() => n(log, PANEL) >= 2); await wait(100); await page.clock.runFor(50);
    await page.waitForSelector('[data-pane=detail] [data-dp-root] [data-dp-go]');
    const t1 = await toast(page);
    const again = await page.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
      return [r.querySelector('[data-dp-go]').textContent, r.querySelector('form.dp').inert]; });
    await page.clock.runFor(700);
    await page.click('[data-pane=detail] [data-dp-go]'); await wait(200);
    const soon = log.posts.length;
    await page.clock.runFor(10500); await wait(300); await page.clock.runFor(11000); await wait(300);
    /* 토스트는 남은 초를 세므로 글 앞머리와 되돌리기 단추로 같은 유예 토스트인지 본다 */
    const head = (t) => String(t || '').split(' — ')[0];
    out.twiceDesk = { posts: log.posts.map((p) => [p.path, p.body]), toasts: [head(t0), head(t1)],
                      again, soon };
    await ctx.close(); }
  /* 폰: 시트로 답 → 유예 중 거르기 칸이 목록을 강제로 다시 받아 접힌 행이 열린 새 행으로 갈림 → 새 행에서 다시 답 */
  { const { ctx, page, log } = await open(P.phone, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, P.phoneList);
    const answer = (v) => page.evaluate((v) => { const i = document.querySelector(`.wf-row input[value="${v}"]`); i.checked = true;
      i.dispatchEvent(new Event('change', { bubbles: true })); document.querySelector('.wf-row [data-dp-go]').click(); }, v);
    await answer('2'); await page.clock.runFor(400);
    await page.evaluate(() => window._wfRefresh());
    await until(() => n(log, '/issues/flow') >= 1); await wait(100); await page.clock.runFor(50);
    const swapped = await page.evaluate(() => getComputedStyle(document.querySelector('.wf-row')).display !== 'none');
    await answer('1'); await page.clock.runFor(400);
    await page.clock.runFor(10500); await wait(300); await page.clock.runFor(11000); await wait(300);
    out.twicePhone = { swapped, posts: log.posts.map((p) => [p.path, p.body]) };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def _no_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@needs_browser
def test_issue_panel_root_answers_folds_and_refetches_in_a_browser(_no_sessions, tmp_path):
    """이슈 화면(#2344 판 4) — 패널의 결정 자리(`[data-dp-root]`)가 원본 뿌리다. 데스크톱: 보기를 고르면 주 단추 글이 바뀌고,
    누르면 판이 접히고 「n초 뒤 보냄」, 10초 뒤 `back=flow` 로 POST, 받아지면 패널·목록을 다시 받는다(flow.js
    `_wfAnswered`)·「방금 처리」 기록. 되돌리기는 판을 되살리고 아무것도 안 보낸다. 시트 복제 안의 표식은 뿌리가 아니다.
    폰: 행이 원본 뿌리면 행을 접고 목록만 다시 받는다."""
    import decision_panel
    import flow_view as fv
    import tracker
    from test_flow_panel import NOW, _seed_panel_issue
    iid = _seed_panel_issue()
    conn = tracker.connect()
    try:
        rows = tracker.decisions(conn, iid, state="open")
        issue = tracker.get(conn, iid)
    finally:
        conn.close()
    (did,) = [int(r["id"]) for r in rows]
    _c, panel = fv.render_panel("TOK", iid, now=NOW)
    lst = (f'<div data-pane="list"><div class="wf-row" data-nav-item data-key="issue-{iid}">'
           f'<a class="wf-go" data-nav-main href="/issues/{iid}">#{iid}</a></div>'
           f'<div class="wf-row" data-nav-item data-key="issue-90"><a class="wf-go" data-nav-main href="/issues/90">#90</a></div></div>')
    # 셸 번들(web/fresh.js 포함)은 화면 스크립트 뒤에 실린다 — 진짜 차례대로
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FEEL_JS, ui.SWIPE_JS, ui.RECENT_DONE_JS, ui.DECSEND_JS, ui.DECPANEL_JS, ui.FLOW_JS, ui.KEEP_JS, ui.FRESH_JS))
    desk = f'<!doctype html><meta charset="utf-8"><div>{lst}<div data-pane="detail" hidden></div></div>{scripts}'
    board = decision_panel.render("TOK", issue, rows, prior={}, back="flow") + decision_panel.go(iid, rows)
    phone_list = (f'<div data-pane="list"><div class="wf-row" data-nav-item '
                  f'data-key="issue-{iid}" data-dp-root><a class="wf-go" href="/issues/{iid}">#{iid}</a><div hidden>{board}</div>'
                  f'</div></div>')
    phone = (f'<!doctype html><meta charset="utf-8"><div>{phone_list}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "panel": panel, "list": lst, "desk": desk, "phone": phone,
                                                 "phoneList": phone_list,
                                                 "panelGone": re.sub(r'<section class="wf-dec".*?</section>', "", panel, flags=re.S)}),
                                     encoding="utf-8")
    js = tmp_path / "root.mjs"
    js.write_text(_ROOT_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["first"] == "물음 1개 중 0개 골랐다" and got["picked"] == "고른 대로 답하기"
    # 이슈 #20004 설계 2.6 — 유예 동안 접지 않고 머리에 「보내는 중」 표지 하나(같은 자리의 다른 탭 알약은 서지 않는다), 칸에 그 결정
    assert got["folded"] != "none" and got["deferToast"].startswith(f"#{iid} 고른 대로 답했다 — ")
    assert got["sending"]["mark"] == ["답함 · 보내는 중"] and got["sending"]["pills"] == 0
    assert [(x["iid"], x["did"]) for x in json.loads(got["sending"]["pend"])] == [(iid, did)]
    assert got["postsDuringUndo"] == 0
    # 받아지면 「저장됨 HH:MM」·칸 비움, 2초 동안은 접지도 다시 받지도 않는다
    assert re.fullmatch(r"저장됨 \d\d:\d\d", got["saved"]["mark"][0]) and len(got["saved"]["mark"]) == 1
    assert got["saved"]["pend"] is None and got["savedShown"] != "none" and got["panelGetsBeforeFold"] == 1
    (post,) = got["posts"]
    assert post["path"] == f"/issues/{iid}/decisions/answers"
    assert urllib.parse.parse_qsl(post["body"]) == [("token", "TOK"), ("back", "flow"), ("d", str(did)), (f"d{did}_opt", "2")]
    assert got["panelGets"] == 2 and got["listGets"] == 1
    assert got["sentToast"] == f"#{iid} 답을 보냈다 — 되돌리려면 이슈 정보의 기록에서 「답 고치기」"
    assert got["recent"] == [[iid, "answer", [did]]]
    assert got["boardBack"] is True                               # 다시 받은 패널(사본 서버는 같은 판을 낸다)
    assert got["undo"] == {"posts": 0, "panelGets": 1, "shown": True, "marks": {"mark": [], "pills": 0, "pend": None}}
    assert got["otherTab"]["mine"]["mark"] == ["답함 · 보내는 중"] and got["otherTab"]["mine"]["pills"] == 0
    assert got["otherTab"]["other"]["mark"] == [] and got["otherTab"]["other"]["pills"] == 1
    assert got["otherTabUndo"]["mine"] == {"mark": [], "pills": 0, "pend": None}
    assert got["otherTabUndo"]["other"]["pills"] == 0
    assert got["cut"] == {"toast": "못 보냈다 — 다시 눌러 주세요", "marks": {"mark": [], "pills": 0, "pend": None}, "shown": True}
    assert got["clone"] == {"posts": 0, "toast": None}
    assert got["phoneFolded"] != "none"
    assert got["phone"] == {"posts": [f"/issues/{iid}/decisions/answers"], "panelGets": 0, "listGets": 1}
    assert got["goneLocked"] == {"line": "이미 답했다 — 다른 곳에서", "locked": True, "dirty": False}
    assert got["goneAfterPick"]["locked"] is True and got["gonePosts"] == 0
    # 리뷰 I1 — 유예 중 같은 결정의 두 번째 답은 보내지 않는다. 한 번 더 누르면 처음 답 하나가 바로 나간다(이슈 #20024)
    first = [f"/issues/{iid}/decisions/answers", f"token=TOK&back=flow&d={did}&d{did}_opt=2"]
    assert got["twiceDesk"] == {"posts": [first], "toasts": [f"#{iid} 고른 대로 답했다"] * 2,
                                "again": ["지금 보내기", True], "soon": 1}
    assert got["twicePhone"] == {"swapped": True, "posts": [first]}


# ── 그림이 붙은 블록(이슈 #2403 판 2 — 계획 「세션이 정한 갈림길」, 판단 21·27) ─────────────────────────────

def _img_posts(meta, entries, token="T", iid=7, back="now"):
    out = _call(f"P.posts({json.dumps(meta)}, {json.dumps(entries)}, {json.dumps(token)}, {iid}, {json.dumps(back)})")
    return [(p["action"], urllib.parse.parse_qsl(p["data"]), bool(p.get("img"))) for p in out]


def test_photo_mode_is_by_rule():
    """갈래는 단추 없이 판단 15 규칙으로(대화 카드 `modeOf` 와 같다) — 보기를 다 고르지 않았으면 「보기 대신」('free'), 서버가 미리
    고른 제안을 손대지 않았으면 「보기 대신」, 사람이 그 결정의 보기를 직접 골랐으면(현 상태 유지 포함) 「덧붙임」('attach')."""
    def pm(m, en, touched=False):
        return _call(f"P.state({json.dumps(dict(m, imgs=1, touched=touched))}, {json.dumps(en)}).mode")
    assert pm(_M12, _TB + [["d12_opt", "2"]]) == "free"                    # 손대지 않은 제안(서버 미리 고름)
    assert pm(_M12, _TB + [["d12_opt", "2"]], touched=True) == "attach"    # 사람이 고름(같은 보기라도)
    assert pm(_M12, _TB + [["d12_opt", "1"]], touched=True) == "attach"
    assert pm(_M12, _TB, touched=True) == "free"                           # 고른 보기 없음
    assert pm(_M12, _TB + [["d12_sq", "3"]], touched=True) == "attach"
    assert pm(_M12, _TB + [["d12_sq", "3"]]) == "free"                     # 서버가 켠 현 상태 유지 그대로
    assert pm(_M11, _TB + [["d11_b0", "0"]], touched=True) == "free"
    assert pm(_M11, _TB + [["d11_b0", "0"], ["d11_b1", "1"]]) == "free"
    assert pm(_M11, _TB + [["d11_b0", "0"], ["d11_b1", "1"]], touched=True) == "attach"
    free = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1}
    assert pm(free, _TB + [["d13_text", "글"]], touched=True) == "free"
    assert "touched:f.hasAttribute('data-touched')" in ui.DECPANEL_JS and "tb.setAttribute('data-touched','1')" in ui.DECPANEL_JS


def test_label_photo_block_done_and_names():
    """그림이 붙은 블록은 다 된 블록이다(보기 대신이면 그림만으로) — 이름은 대화 카드와 같은 「글·파일로 답하기」/「고른 대로
    답하기」, 제안 그대로가 아니다. 올리는 중이면 잠긴 「보내는 중」, 실패했으면 같은 단추가 「다시 보내기」."""
    def lb(blocks):
        return _call(f"P.label([{','.join(blocks)}])")

    def st(m, en, **kw):
        return f"P.state({json.dumps(dict(m, **kw))}, {json.dumps(en)})"
    assert lb([st(_M12, _TB, imgs=2)]) == {"text": "글·파일로 답하기", "disabled": False}
    assert lb([st(_M12, _TB + [["d12_opt", "2"]], imgs=1)]) == {"text": "글·파일로 답하기", "disabled": False}
    assert lb([st(_M12, _TB + [["d12_opt", "2"]], imgs=1, touched=True)]) == {"text": "고른 대로 답하기", "disabled": False}
    assert lb([st(_M11, _TB + [["d11_b0", "0"], ["d11_b1", "1"]], imgs=1, touched=True)]) \
        == {"text": "고른 대로 답하기 (물음 2)", "disabled": False}
    assert lb([st(_M12, _TB + [["d12_sq", "3"]], imgs=1)]) == {"text": "글·파일로 답하기", "disabled": False}      # 손대지 않은 현 상태 유지는 안 나간다
    assert lb([st(_M12, _TB + [["d12_sq", "3"]], imgs=1, touched=True)]) == {"text": "현 상태 유지로 답하기", "disabled": False}
    assert lb([st(_M12, _TB, imgs=1, sending=True)]) == {"text": "보내는 중", "disabled": True}
    assert lb([st(_M12, _TB, imgs=1, failed=True)]) == {"text": "다시 보내기", "disabled": False}
    # 결정 여럿 — 그림만 붙인 블록도 다 된 것으로 센다, 그림 블록이 섞이면 「제안대로」가 아니다
    en = _TB + [["d11_b0", "0"], ["d11_b1", "1"]]
    assert lb([st(_M11, en), st(_M12, en, imgs=1)]) == {"text": "고른 대로 답하기 (결정 2)", "disabled": False}
    m14 = {"did": "14", "kind": "opt", "sug": "", "sq": "", "nq": 1}
    assert lb([st(_M11, _TB), st(m14, _TB, imgs=1)]) == {"text": "답하기 (결정 2 중 1)", "disabled": False}


def test_posts_photo_block_is_marked_and_goes_alone():
    """그림 블록은 늘 그 결정의 answer 하나에 `img` 표시 — `answers` 요청에 싣지 않고(이슈 #20056 판단 25), `back` 을
    싣지 않는다(서버가 결정 화면으로 돌려보내야 받아짐을 읽는다). 「덧붙임」(사람이 고름)이면 보기 칸 + 덧붙인 글, 「보기 대신」
    (손대지 않은 제안·덜 고름)이면 글만 — 제안 번호를 싣지 않는다."""
    en = _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["d12_opt", "2"]]
    # 손대지 않은 제안 + 그림 — 보기 대신: opt 없이 그림(과 글)만
    got = _img_posts([_M11, dict(_M12, imgs=2)], en)
    assert got == [(_ANS, [("token", "T"), ("back", "now"), ("d", "11"), ("d11_b0", "0"), ("d11_b1", "1")], False),
                   ("/decisions/12/answer", [("token", "T")], True)]
    got = _img_posts([dict(_M12, imgs=1)], _TB + [["d12_opt", "2"], ["note", "이 그림처럼"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("text", "이 그림처럼")], True)]
    # 사람이 고른 보기 + 그림 — 덧붙임: opt 를 싣는다
    got = _img_posts([dict(_M12, imgs=1, touched=True)], _TB + [["d12_opt", "2"], ["note", "이 그림처럼"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("opt", "2"), ("text", "이 그림처럼")], True)]
    got = _img_posts([dict(_M12, imgs=1, touched=True)], _TB + [["d12_opt", "1"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("opt", "1")], True)]
    # 보기 대신 — 고른 보기 없음이면 글만(그림만이면 빈 칸 — 서버가 「(그림으로 답했다)」로 받는다)
    m14 = {"did": "14", "kind": "opt", "sug": "", "sq": "", "nq": 1}
    assert _img_posts([dict(m14, imgs=1)], _TB) == [("/decisions/14/answer", [("token", "T")], True)]
    assert _img_posts([dict(m14, imgs=1)], _TB + [["note", "왜"]]) == [("/decisions/14/answer", [("token", "T"), ("text", "왜")], True)]
    # 묶음을 다 고르지 않았으면 보기 대신 — 물음 칸을 싣지 않는다
    got = _img_posts([dict(_M11, imgs=1, touched=True)], _TB + [["d11_b0", "0"], ["note", "글"]])
    assert got == [("/decisions/11/answer", [("token", "T"), ("text", "글")], True)]
    # 묶음 다 고름(사람이) — 덧붙임(물음 칸 + note), 현 상태 유지(사람이 켬) — opt·sq
    got = _img_posts([dict(_M11, imgs=1, touched=True)], _TB + [["d11_b0", "0"], ["d11_b1", "1"]])
    assert got == [("/decisions/11/answer", [("token", "T"), ("b0", "0"), ("b1", "1")], True)]
    got = _img_posts([dict(_M12, imgs=1, touched=True)], _TB + [["d12_sq", "3"], ["note", "왜"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("opt", "3"), ("sq", "1"), ("text", "왜")], True)]
    # 자유 글 결정 — 그 칸 글과 덧붙인 글을 잇는다
    free = {"did": "13", "kind": "free", "sug": "", "sq": "", "nq": 1, "imgs": 1}
    assert _img_posts([free], _TB + [["d13_text", "이렇게"], ["note", "덧"]]) \
        == [("/decisions/13/answer", [("token", "T"), ("text", "이렇게 — 덧")], True)]


def test_photo_wiring_skips_grace_and_uses_shared_sender():
    """그림 블록은 유예·beacon 을 타지 않고 보내기 공용(web/decsend.js)으로 바로 간다 — 판·시트가 닫히지 않게 주 단추를 창 잡기
    단계에서 먼저 받는다. 그림은 사람이 만진 폼에 매단다(복제본 — 파일 입력 값은 복제되지 않는다). XHR·받아짐 판정·실패 글은
    decsend.js 하나에만 있다(deccard.js 와 복사하지 않는다)."""
    js = str(ui.DECPANEL_JS)
    for s in ("var PICS={};", "PICS[did]", "window.esqDecSend", "X.upload({", "X.check(WDB+'/issues/'+iid+'/talk/deccard'",
              "window.addEventListener('click',function(e){", "},true);", "filter(function(q){return q.img;})",
              "'보기 대신 이 글·파일로'", "'고른 보기에 덧붙임'", "data-dp-abort", "data-dp-x", "data-dp-clear",
              "esqRowPanel.open(n,true)", "Sh.close('act')", "send(part(sh,", "f.classList.toggle('dp-busy',lock);"):
        assert s in js, s
    for s in ("XMLHttpRequest", "responseURL", "DOMParser", "보내지 못했다 — ", "sendBeacon"):
        assert s not in js, s
    send = str(ui.DECSEND_JS)
    for s in ("XMLHttpRequest", "x.responseURL && landed(x.responseURL)", "=== WDB + '/decisions'", "fd.append('img', f",
              "'보내지 못했다 — '", "올리기를 멈췄다 — ", "이 결정은 다른 곳에서 이미 답했다 — 보내지 않았다"):
        assert s in send, s
    assert "XMLHttpRequest" not in ui.DECCARD_JS and "X.upload({" in ui.DECCARD_JS
    # 리뷰 반영 — 열림 확인에서 모두 「이미 답했다」면 받은 척하지 않는다(토스트 GONE·판을 둔 채 목록만 다시 받는다), 일부면 토스트에
    # 그 수를 붙인다. 열림 확인 중 [그만]은 보내는 중 표식을 바로 걷는다(다시 누르면 다시 간다)
    aft = js[js.index("function after(){"):js.index("function halt(")]
    gate = aft.index("if(!sent.length&&!later.length){")
    assert "toast(X.GONE)" in aft[gate:aft.index("return;", gate)] and gate < aft.index("Sh.close('act')")
    assert "건은 이미 답해 보내지 않았다" in aft
    assert "q.sending=null;q.stopped=true;delete flying[+did];" in js and "if(!q.sending)delete flying[+did];" in js


def test_label_locks_while_a_photo_block_is_over_the_limit():
    """그림 상한(판단 23 = 2회차 판단 12, 이슈 #2403 판 3) — 넘은 블록이 있으면 주 단추가 잠긴다(실패 「다시 보내기」보다 먼저,
    올리는 중 「보내는 중」 다음). 넘음 판정은 대화 카드와 같이 쓰는 web/decsend.js `overText`, 상한 값은 사진 줄 `data-max-*`."""
    def lb(blocks):
        return _call(f"P.label([{','.join(blocks)}])")

    def st(m, en, **kw):
        return f"P.state({json.dumps(dict(m, **kw))}, {json.dumps(en)})"
    lock = {"text": "파일 상한을 넘었다", "disabled": True}
    assert lb([st(_M12, _TB, imgs=21, over=True)]) == lock
    assert lb([st(_M12, _TB, imgs=21, over=True, failed=True)]) == lock
    assert lb([st(_M12, _TB, imgs=21, over=True, sending=True)]) == {"text": "보내는 중", "disabled": True}
    en = _TB + [["d11_b0", "0"], ["d11_b1", "1"]]
    assert lb([st(_M11, en), st(_M12, en, imgs=21, over=True)]) == lock
    assert lb([st(_M12, _TB, imgs=2, over=False)]) == {"text": "글·파일로 답하기", "disabled": False}
    js = ui.DECPANEL_JS
    assert "X.overText(pfiles(q),X.limitsOf(f.querySelector('[data-dp-tray]')))" in js
    assert "X.countText(n,lim)" in js and "X.heicNote(pfiles(q))" in js and "X.npHtml(im.file)" in js and "X.NOPREV" in js
