"""`web/photos.js`·`web/photoadd.js`(이슈 #20792) — 못 읽은 곳의 자리, 표식 세기, 옮긴 글을 그리는 글자가 파이썬과 같은지와, 브라우저가 미리 말하는
한도가 관제소의 것과 같은지. 창과 손짓은 라이브 하네스가 밟는다. node 가 없으면 건너뛴다."""
import json

import photo_page
import photos
import ui
from test_sessionchat_js import _node

PID = "a" * 32
WORDS = ["", "표식이 없는 글\n둘째 줄", "단말 [[못 읽음]]대, 예산 [[못 읽음]]만원", "담당 [[?문태오]] 와 [[?한 도윤]]",
         "보드의 (?) 와 [못 읽음] 은 여느 글자다 [[?]] [[?a\nb]] [[못읽음]]",
         "[[?[[못 읽음]]]] [[[못 읽음]]] <b>&amp;\"'</b> [[?<i>&'\"]]\n[[못 읽음]][[못 읽음]]"]
# 두 스크립트가 싣자마자 만지는 것만 세운다
STAGE = ("var window = globalThis, SAID = {}; globalThis.addEventListener = function(){}; globalThis.matchMedia = function(){ return {matches: false, addEventListener: function(){}}; };"
         "globalThis.document = {readyState: 'loading', addEventListener: function(k, fn){ (SAID[k] = SAID[k] || []).push(fn); }};\n")


def _run(body, parts=True):
    return _node(STAGE + photo_page.ADD_JS + "\n" + (photo_page.JS if parts else "") + "\nvar WORDS = " + json.dumps(WORDS)
                 + ";\nconsole.log(JSON.stringify((function(){" + body + "})()));")


def test_the_pressed_mark_is_found_among_equal_ones():
    text = "가 [[못 읽음]] 나 [[못 읽음]] 다 [[못 읽음]]"
    got = _run("var s = " + json.dumps(text) + ", P = wdPhotos.pure; return [P.spot(s, 0), P.spot(s, 1), P.spot(s, 2), P.spot(s, 9), P.spot('없다', 0),"
               " P.spot('[[못 읽음]][[못 읽음]]', 1)];")
    mark, at = "[[못 읽음]]", []
    for _ in range(3):
        at.append(text.index(mark, at[-1] + 1 if at else 0))
    ends = [[a, a + len(mark)] for a in at]
    assert got == [*ends, ends[-1], None, [len(mark), 2 * len(mark)]]      # 앞의 것을 채워 그만큼 없으면 마지막 것이다


def test_marks_and_plain_words_match_the_server():
    got = _run("var P = wdPhotos.pure; return WORDS.map(function(s){ return [P.marks(s), P.plain(s)]; });")
    assert got == [[list(photos.marks(s)), photos.plain(s)] for s in WORDS]


def test_the_words_are_drawn_as_the_server_draws_them():
    got = _run(f"return WORDS.map(function(s){{ return wdPhotos.pure.html(s, '{PID}', '3'); }});")
    assert got == [photo_page.words_html(s, PID, 3) for s in WORDS]


def test_the_browser_says_the_same_limits():
    got = _node("var window = globalThis;\n" + ui.PHOTOSEND_JS + "\nvar P = WdPhotoSend.pure; console.log(JSON.stringify([P.EDGE, P.MAX, P.HEIC_MAX, P.SHOTS]));")
    assert got == [photos.EDGE, photos.SIZE_MAX, photos.HEIC_MAX, photos.SHOT_MAX]


def test_the_add_part_stands_alone_and_loading_twice_listens_once():
    assert _run("return [!!window.wdPhotoKit, !!window.wdPhotos, Object.keys(wdPhotoKit.ACT).sort()];", parts=False) == [True, False, ["add", "unmove"]]
    twice = _node(STAGE + (photo_page.ADD_JS + "\n" + photo_page.JS + "\n") * 2 + "console.log(JSON.stringify([SAID.click.length, SAID.submit.length, Object.keys(wdPhotoKit.ACT).sort()]));")
    assert twice == [1, 1, ["add", "cmp", "copy", "edit", "gap", "issue", "move", "unmove"]]


def test_a_note_without_photos_carries_only_the_add_part():
    light, full = photo_page.style(False) + photo_page.script(True, False), photo_page.style() + photo_page.script(True)
    assert "ph-cmp" not in light and "wdPhotoKit" in light and ui.PHOTOSEND_JS_URL in light
    assert "dialog.ph-cmp" in full and full.index(photo_page.ADD_JS) < full.index(photo_page.JS) and full.index(photo_page.ADD_CSS) < full.index(photo_page.CSS)
