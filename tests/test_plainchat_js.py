"""web/plainchat.js 의 순수 판단(이슈 #20544) — 주소 짓기, 질의 잇기, 임시저장 꼴, 보내기 열쇠.

`tests/test_myreq_js.py` 와 같은 방식이다: node 에 최소 가짜 `window`·`document` 를 두고 실어 `wdPlain._p` 를 부른다(뿌리 `#pc` 가 없으면
화면 붙이기는 건너뛴다). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import plainchat
import plainpage
import ui


def call(expr, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — plainchat.js 동작 검사를 건너뛴다")
    js = ("var window={crypto:globalThis.crypto};var document={getElementById:function(){return null}};" + pre + "\n" + str(ui.PLAINCHAT_JS)
          + "\nvar P=window.wdPlain._p;\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_item_url_fills_only_the_number_slot():
    assert call("[P.itemUrl('/talk/0',12),P.itemUrl('/w0/0x/talk/0',7),P.itemUrl('/b/issues/0/talk?wdiw=1',20544)]") \
        == ["/talk/12", "/w0/0x/talk/7", "/b/issues/20544/talk?wdiw=1"]


def test_id_of_reads_back_the_path():
    assert call("[P.idOf('/b/talk/12','/b/talk/0'),P.idOf('/b/talk','/b/talk/0'),P.idOf('/b/talk/','/b/talk/0'),P.idOf('/b/talk/list','/b/talk/0')]") \
        == [12, 0, 0, 0]


def test_list_url_carries_only_the_peeked_repo():
    assert call("[P.listUrl('/talk/list',{q:'a b&',arch:true,before:'2026-12-18T10:00:00,5'},'?repo=all&q=old&session=x'),P.listUrl('/talk/list',{},'')]") \
        == ["/talk/list?q=a%20b%26&arch=1&before=2026-12-18T10%3A00%3A00%2C5&repo=all", "/talk/list"]


def test_keep_search_drops_what_belongs_to_one_chat():
    assert call("[P.keepSearch('?q=a&session=x&before=c&repo=all',false),P.keepSearch('?arch=1',false),P.keepSearch('',true)]") \
        == ["?q=a&repo=all", "", "?arch=1"]


def test_draft_round_trip_and_fourteen_days():
    day = 86400000
    assert call(f"[P.draftUnpack(P.draftPack({{t:'글',r:'edge',n:'abcd-1234'}},1000),1000+13*{day}),"
                f"P.draftUnpack(P.draftPack({{t:'글'}},1000),1001+14*{day}),P.draftUnpack('깨진',0),P.draftUnpack(null,0)]") \
        == [{"t": "글", "r": "edge", "n": "abcd-1234"}, None, None, None]


def test_draft_carries_file_names_and_model_only_when_present():
    """붙인 파일 이름 `f` 와 고른 모델 `m`·`e` 는 있을 때만 싣는다(이슈 #20544 판 7 고침) — 되살리지 못한 파일을 사람에게 말하는 근거다."""
    assert call("P.draftUnpack(P.draftPack({t:'글',n:'abcd-1234',f:['a.txt','b.log'],m:'sonnet',e:'high'},1),1)") \
        == {"t": "글", "r": "", "n": "abcd-1234", "f": ["a.txt", "b.log"], "m": "sonnet", "e": "high"}
    assert call("Object.keys(JSON.parse(P.draftPack({t:'글',f:[]},1))).join()") == "t,at,r,n"
    assert call("P.draftUnpack(JSON.stringify({t:'',at:1,f:[3,'',null,'x']}),1).f") == ["x"]


def test_draft_refuses_a_broken_key():
    assert call("P.draftUnpack(JSON.stringify({t:'글',at:1,n:'a b'}),1).n") == ""


def test_only_the_draft_of_the_sent_key_is_ours_to_erase():
    """새 대화의 임시저장 자리는 탭이 몇이든 하나다 — 보낸 열쇠와 다른 열쇠의 글은 다른 탭이 그 뒤에 쓴 것이라 안 지운다. 없거나 낡았으면 지킬 것이 없다."""
    raw = "P.draftPack({t:'다른 탭의 글',n:'key-of-tab-B'},1000)"
    assert call(f"[P.draftMine({raw},'key-of-tab-A',1000),P.draftMine({raw},'key-of-tab-B',1000),P.draftMine(null,'key-of-tab-A',1000),"
                f"P.draftMine({raw},'key-of-tab-A',1001+14*86400000)]") == [False, True, True, True]


@pytest.mark.parametrize("pre", ["", "window.crypto=undefined;"])
def test_nonce_is_what_the_server_takes(pre):
    a, b = call("[P.newNonce(),P.newNonce()]", pre)
    assert a != b and plainchat.NONCE_RE.fullmatch(a) and plainchat.NONCE_RE.fullmatch(b)


# ── 밖에서 온 시작(이슈 #20544 판단 3·47) — 화면 동작은 `tests/live/talk-start.mjs` 가 사본 콘솔에서 잰다 ─────────────

def test_arrive_takes_the_hash_and_the_session_storage_text_and_never_a_query():
    """`/talk#new`(빠른 액션·Shift+N)와 `sessionStorage['wd.talk.prefill']`(검색 창)만 받는다. 글을 주소 질의로 받지 않는다(접근 기록에 남는다)."""
    js = str(ui.PLAINCHAT_JS)
    block = js[js.index("function arrive()"):js.index("arrive();\n  window.wdPlain")]
    assert "sessionStorage.getItem('wd.talk.prefill')" in block and "sessionStorage.removeItem('wd.talk.prefill')" in block
    assert "location.hash === '#new'" in block and "URLSearchParams" not in block and "location.search)" not in block.replace("location.pathname + location.search)", "")
    assert "Date.now() - o.t < 120000" in block                              # 2분 지난 글은 버린다
    assert "fresh();" in block and "setSelectionRange" in block            # 새 대화 칸으로 가 커서를 글 끝에 둔다
    assert "submit" not in block and "requestSubmit" not in block and "sendBtn" not in block      # 보내지 않는다
    assert "addEventListener('hashchange'" in js                            # 이미 /talk 에 있을 때(빠른 액션·검색 창)도 같은 길


def test_search_window_hands_its_text_over_through_session_storage():
    """검색 창 바닥의 「새 대화로 보내기」 — 글이 있을 때만 서고, 글은 sessionStorage 로, 이동은 `/talk#new`(글 없는 주소)다."""
    import os
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "searchwin.js"), encoding="utf-8").read()
    assert 'data-act="talk-new" hidden>' in js and "새 대화로 보내기</button>" in js
    body = js[js.index("P.toTalk = function(){"):js.index("P.foot = function(){")]
    assert "sessionStorage.setItem('wd.talk.prefill', JSON.stringify({ t: Date.now(), q: q }))" in body and "this.leave('/talk#new', false)" in body
    assert "?q=" not in body and "encodeURIComponent" not in body and "\\?" not in body
    assert "tb.hidden = !this.st.q.trim()" in js and "k === 'talk-new'" in js
    # 폰 이력 칸(수리 2) — 틀 밖 문서는 그 칸 자리에서 옮겨(replace) 칸이 더 안 쌓이고, 틀 속(폰 단계 껍데기)은 종전 길이다
    assert "had && window.parent === window" in body and "location.replace(" in body and body.index("location.replace(") < body.index("this.leave('/talk#new', false)")


# ── 열면 고른 행이 보이는 자리(이슈 #20544 판단 56) — 사본 콘솔에서 재는 장면은 보고서의 「수리 1」 ─────────────────────

def test_selected_row_is_followed_until_the_person_scrolls():
    """첫 맞춤 한 번으로는 셸 배치·목록 갈아 끼우기·칸 크기 바뀜이 자리를 밀어 간다. 사람이 굴리기 전까지는 그때마다 다시 맞춘다."""
    js = str(ui.PLAINCHAT_JS)
    assert "var follow = true;" in js and "function settle() { if (follow) reveal(); }" in js
    assert "new ResizeObserver(settle).observe(rowsEl)" in js                          # 칸 크기가 바뀔 때
    put = js[js.index("function put(l, keep)"):js.index("/* keep=false 는")]
    assert "settle();" in put and put.index("settle();") > put.index("rowsEl.appendChild(l)")      # 목록을 갈아 끼운 뒤
    for ev in ("'wheel'", "'touchstart'", "'pointerdown'"):
        assert ev in js[js.index("var follow = true;"):js.index("function mark()")]       # 사람이 굴리면 그만
    assert "window.addEventListener('keydown', function () { follow = false; }, true)" in js
    pop = js[js.index("addEventListener('popstate'"):js.index("frame.addEventListener('load'")]
    assert "follow = true;" in pop and "reveal();" in pop                                # 뒤로·앞으로 가면 다시 따라간다


def test_rows_scroll_leaves_a_margin_around_the_revealed_row():
    """`scrollIntoView({block:'nearest'})` 는 여백이 0 이라 행 바닥이 칸 가장자리에 붙어 반올림 한 자락에 가려진다 — scroll-padding 이 막는다."""
    import os
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "plainchat.css"), encoding="utf-8").read()
    rule = css[css.index("#pc .pc-rows{"):]
    rule = rule[:rule.index("}") + 1]
    assert "scroll-padding:8px 0 16px" in rule


def test_put_does_not_redeclare_the_stamp_name():
    js = str(ui.PLAINCHAT_JS)
    put = js[js.index("function put(l, keep)"):js.index("/* keep=false 는")]
    assert put.count("var at ") + put.count(", at = ") == 1 and "fidAt" in put          # data-at 와 초점 자리가 이름을 나눠 쓰지 않는다


def test_stale_from_is_cut_not_kept():
    """거둔 대화가 그새 다시 보내졌거나 되돌려져 서버가 409 로 거절하면(`from` 이 낡았다) 그 번호를 끊는다 — 안 끊으면 다음 보내기도 같은 `from` 이 실려 계속 409 라
    새 대화 칸이 막힌다(이슈 #20544, Task 11b 리뷰 I1). `from` 을 실은 요청의 409 만 해당한다 — 다른 거절(400·500)이나 `from` 없는 요청은 그대로 둔다."""
    assert call("[P.fromGone(409,5),P.fromGone(409,0),P.fromGone(400,5),P.fromGone(500,5),P.fromGone(200,5),P.fromGone(undefined,5)]") \
        == [True, False, False, False, False, False]


def test_an_open_chat_refetches_the_list_when_the_watched_repo_changes():
    """`/talk` 는 web/scope.js 가 본문째 다시 받고, `/talk/<번호>` 는 이 화면이 `wd:scope` 를 듣고 목록만 다시 받는다 — 둘이 겹쳐 받지 않는다."""
    js = str(ui.PLAINCHAT_JS)
    block = js[js.index("addEventListener('wd:scope'"):][:200]
    assert "if (!idOf(location.pathname, item)) return;" in block and "get(false)" in block
    assert call("[P.idOf('/talk','/talk/0'),P.idOf('/talk/12','/talk/0')]") == [0, 12]


# ── 번호 없는 행(관제소 밖에서 연 세션, 이슈 #20544 판 2) — 눌러 보는 동작은 사본 콘솔에서 브라우저로 쟀다 ─────────────

def _js():
    return str(ui.PLAINCHAT_JS)


def test_a_row_without_a_number_is_pressed_through_post_and_never_followed_as_a_link():
    """폰도 링크를 따라가지 않는다 — 단계 이동이 링크를 잇기 전에 `POST /talk/open` 으로 번호를 만들어야 한다. 그래서 폰 분기(`coarse()`) 앞이다."""
    js = _js()
    click = js[js.index("root.addEventListener('click'"):js.index("else if (t.hasAttribute('data-pc-new')) fresh();")]
    assert click.index("t.hasAttribute('data-sid')") < click.index("if (coarse() && !wide()) return;")
    assert "e.preventDefault(); adopt(t); return;" in click
    adopt = js[js.index("function adopt(a) {"):js.index("function older(btn) {")]
    assert "root.getAttribute('data-open')" in adopt and "&sid=' + encodeURIComponent(sid)" in adopt and "fe.token.value" in adopt
    assert "inflight[sid]" in adopt and "aria-busy" in adopt                           # 두 번 눌러도 한 번, 누르는 동안 행은 바쁘다
    assert adopt.index("if (born[sid])") < adopt.index("fetch(")                       # 번호를 받은 뒤 목록이 갈리기 전에 또 눌러도 다시 만들지 않는다
    assert adopt.index("open(+o.id)") < adopt.index("refresh();")                      # 받은 번호로 연 뒤 목록을 다시 받는다
    assert "nope(" in adopt and "removeAttribute('aria-busy')" in adopt               # 실패하면 까닭을 말하고 행은 그대로다
    assert "if (!(e && e.server)) refresh();" in adopt                                 # 서버가 안 된다고 하면 다시 안 읽는다 — 답을 못 받았을 때만


def test_the_filter_top_hit_and_the_selected_mark_do_not_take_a_row_without_a_number_for_zero():
    js = _js()
    assert "if (a.hasAttribute('data-sid')) adopt(a); else open(a.getAttribute('data-id'));" in js
    mark = js[js.index("function mark() {"):js.index("function show(id) {")]
    assert "if (i && i === sel)" in mark                                                # 번호 없는 행(0)이 「고른 것 없음」(0)과 같지 않다


def test_focus_and_place_survive_the_swap_when_a_row_gets_its_number():
    js = _js()
    assert "function rowKey(x)" in js and "born[sid]" in js
    put = js[js.index("function put(l, keep) {"):js.index("/* 계정 여유")]
    assert "rowKey(f)" in put and "rowFor(fid)" in put and "rowFor(a.id)" in put
    assert "adopting > 0" in js[js.index("function rowsBusy()"):js.index("function later()")]      # 누르는 동안 목록을 갈아 끼우지 않는다
    assert "adopt: adopt" in js


def test_the_failure_line_template_stands_above_the_list():
    html = plainpage._stale()
    assert '<template id="pc-nope">' in html and "data-pc-open-err" in html and "data-pc-why" in html
