"""CALDRAG_JS(google `web/caldrag.js`) — 브라우저 없이 잴 수 있는 것만 잰다(계약·이름·취소 경로).

"블록이 어느 슬롯에 떨어졌나" 는 원리적으로 여기서 못 본다 —
`plugins/google/live/calendar-grid.mjs` 가 그 자리다."""
import os
import re
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_grid  # noqa: E402
import calendar_page  # noqa: E402
import plan  # noqa: E402
import ui  # noqa: E402
from helpers import css_rule, inline_assets  # noqa: E402

# 하네스 본문(판 G — 옛 `ui.CALDRAG_JS`). google 플러그인의 전 화면 스크립트 자산이다.
with open(os.path.join(ghelpers.PLUGIN_DIR, "web", "caldrag.js"), encoding="utf-8") as _f:
    CALDRAG_JS = _f.read()


def test_하네스_이름이_기존_셋과_안_겹친다():
    # 두 JS 가 모든 페이지에 실린다 — 겹치면 한 번의 누름을 둘이 함께 집는다.
    mine = set(re.findall(r"data-[a-z]+", CALDRAG_JS))
    others = set()
    for src in (ui.REORDER_JS, calendar_page._JS, plan._JS):   # 옛 TRACKDRAG_JS 는 #2348 판 3 로 걷혔다
        others |= set(re.findall(r"data-[a-z]+", src))
    assert mine & {"data-slot", "data-slotgrid", "data-slotcell"}
    assert not ({"data-slot", "data-slotgrid", "data-slotcell"} & others)


def test_취소_네_경로_전부_저장을_안_한다():
    for word in ("pointercancel", "contextmenu", "blur", "Escape"):
        assert word in CALDRAG_JS


# pointercancel 이 저장 함수를 안 부르는지는 여기서 6줄 정규식으로 재지
# 않는다 — 호출 그래프를 끝까지 펼쳐 재는 더 강한 그물이
# `tests/test_issue149.py::BLOCKS`(CALDRAG_JS 항목)에 있다. 여기 다시
# 약한 사본을 만들지 마라.


def test_capture_는_안정_노드에_건다():
    assert "setPointerCapture" in CALDRAG_JS
    assert re.search(r"g\.grid\.setPointerCapture", CALDRAG_JS)


def test_touch_action_은_끄는_요소에만_건다():
    """#148 Task 13 라이브 게이트가 실측 — touch-action:none 을 JS 로
    (문턱을 넘긴 뒤) 동적으로 걸면 컴포지터가 touchstart 시점에 이미
    스크롤로 판정을 끝낸 뒤라 폰 드래그가 전부 pointercancel 로 죽었다.
    그래서 이제 CALDRAG_JS 는 이 속성을 아예 안 건드리고, `cal_grid.CSS`
    의 `.blk[data-slot]` 정적 규칙 하나가 전담한다 — 조상(`.tday`·
    `.timegrid`·`.slotcell`)엔 안 걸어 두 손가락 제스처를 살려 둔다(#145)."""
    assert "touchAction" not in CALDRAG_JS
    css = cal_grid.CSS
    assert "touch-action:none" in css_rule(css, ".blk[data-slot]")
    for anc in (".tday", ".timegrid", ".slotcell"):
        assert "touch-action" not in css_rule(css, anc)


def test_저장_주소_두_개가_계약대로다():
    assert "/calendar/event/move" in CALDRAG_JS
    assert "/calendar/event/new" in CALDRAG_JS


def test_배치판_하네스의_해제_본문이_계약대로다():
    """이슈 #240 D — 달력 배치판 하네스(`calendar_page._JS`)의 저장 주소는 여전히
    블록의 `data-url` 하나이고, 트레이 드롭은 그 주소에 절대 날짜 대신
    `clear=1` 을 보낸다(서버 `issues.handle_date` 의 세 번째 갈래). 새 주소를
    만들지 않는다 — 해제 경로는 서버에 하나다."""
    js = calendar_page._JS
    assert "closest('[data-tray-drop]')" in js
    assert "'&clear=1'" in js
    assert "s.el.dataset.url" in js
    assert "/date" not in js          # 주소는 DOM 이 싣는다 — JS 에 박지 않는다


def test_리사이즈가_이동과_같은_하네스에_산다():
    # 넷을 다섯으로 늘리지 않는다(spec 함정).
    assert "data-edge" in CALDRAG_JS
    assert CALDRAG_JS.count("addEventListener('pointerdown'") == 1


def test_가장자리_자동_스크롤이_있다():
    # 시간 그리드는 하루치가 한 화면에 안 든다 — 브라우저는 안 해 준다.
    assert "requestAnimationFrame" in CALDRAG_JS
    assert "scrollTop" in CALDRAG_JS


def test_자동_스크롤이_드래그가_끝나면_멈춘다():
    # 세대 표시(seq) 없이 rAF 를 돌리면 루프가 페이지 수명 내내 산다.
    assert "g.seq!==seq" in CALDRAG_JS


def test_JS_가_page_출력에_실제로_실린다():
    # brief 원안은 ui.py 소스에서 "CALDRAG_JS" 문자열을 grep 하는데, 이건
    # 정의 자체가 항상 만족시켜 아무것도 증명하지 못한다. page() 가 실제로
    # 뱉는 HTML 에 하네스가 실렸는지를 봐야 한다.
    #
    # 마커로 `data-slotgrid=` 를 고른다: CALDRAG_JS 소스 안에서 querySelector
    # 인자 문자열로만 등장하고(다른 세 하네스는 이 속성명을 아예 모른다),
    # `data-slotgrid` 앞에 `data-slot`·`data-slotcell` 도 함께 매칭될 수 있는
    # `data-slot` 단독 마커보다 유일성이 높다.
    html = inline_assets(ui.page("t", "<p>x</p>"))
    assert "data-slotgrid" in html


def _drop_body():
    """`function drop(e){ … }` 본문 — 중괄호를 세서 끊는다(test_issue149.py
    의 `_body` 와 같은 방식, 여기서 한 자리만 쓰므로 따로 두지 않고 인라인)."""
    i = CALDRAG_JS.index("function drop(e)")
    j = CALDRAG_JS.index("{", i)
    depth = 0
    for k in range(j, len(CALDRAG_JS)):
        if CALDRAG_JS[k] == "{":
            depth += 1
        elif CALDRAG_JS[k] == "}":
            depth -= 1
            if depth == 0:
                return CALDRAG_JS[i:k + 1]
    raise AssertionError("drop 이 안 닫혔다")


def test_드래그_종료가_다음_클릭을_capture_로_한번만_삼킨다():
    # click 은 pointerup 리스너가 다 끝난 뒤 뜬다 — cleanup() 이 지운
    # .dragging 은 그때 이미 없어 클래스만으로는 못 걸러낸다(#148 fix round 1
    # Important). CALDRAG_JS 가 click 을 소스에서 capture 로 직접 삼키고,
    # 안 쓰면 스스로 리스너를 치운다.
    assert "addEventListener('click',eat,true)" in CALDRAG_JS
    assert "removeEventListener('click',eat,true)" in CALDRAG_JS


def test_클릭_스와프는_실제_드래그에서만_건다():
    # 문턱 아래(탭)에서는 g.live 가 false 다 — 탭은 peek 을 열어야 하므로
    # swallowNextClick 은 live 분기 안에서만 불러야 한다.
    body = _drop_body()
    assert "if(live){" in body
    assert "swallowNextClick();" in body


def test_클릭_스와프는_터치에는_안_건다():
    # 터치는 pointermove 의 preventDefault 가 합성 click 자체를 막아 애초에
    # 삼킬 짝 click 이 없다(#148 fix round 1 이 폰을 건드리지 않은 이유와
    # 같은 사실). 거기서 걸면 다음 진짜 탭(다른 블록 peek)을 대신 삼킨다
    # (#148 fix round 2 회귀) — 그래서 마우스에만 걸어야 한다.
    body = _drop_body()
    assert "e.pointerType!=='touch'" in body
    # swallowNextClick() 호출이 그 조건 뒤에 오는지까지 본다 — 조건과 호출이
    # 따로 놀면(둘 다 있지만 안 묶이면) 이 문자열 그물은 못 잡는다는 걸
    # 알면서도, 최소한 같은 if 문 한 줄 안에 붙어 있는 모양은 고정한다.
    assert "if(e.pointerType!=='touch')swallowNextClick();" in body


def _save_body():
    """`function save(){ … }` 본문 — `_drop_body` 와 같은 중괄호 세기."""
    i = CALDRAG_JS.index("function save()")
    j = CALDRAG_JS.index("{", i)
    depth = 0
    for k in range(j, len(CALDRAG_JS)):
        if CALDRAG_JS[k] == "{":
            depth += 1
        elif CALDRAG_JS[k] == "}":
            depth -= 1
            if depth == 0:
                return CALDRAG_JS[i:k + 1]
    raise AssertionError("save 가 안 닫혔다")


def test_저장_실패는_침묵하지_않는다():
    """독립 리뷰 I2 — 이전엔 `'ok'` 가 아니면 아무 일도 안 해, 400/403/500/
    네트워크 오류가 '성공했지만 화면에 안 보임'과 구분이 안 됐다. 같은
    페이지의 배치판 하네스(`calendar_page._JS`)가 이미 쓰는 계약(alert +
    reload)을 그대로 따라야 한다."""
    body = _save_body()
    assert ".catch(function(err)" in body
    assert "alert(" in body
    assert "location.reload()" in body
    # 성공 경로도 여전히 reload 한다 — catch 만 추가하고 then 을 안 지웠는지.
    assert body.count("location.reload()") == 2


def test_자정을_넘기는_이동은_분을_당겨_자른다():
    """실측 `'2026-08-24T24:00:00+09:00'` 가 `_parse_ts` 에 거절돼 자정을
    넘기는 이동이 매번 조용히 실패했다(독립 리뷰 I2). 길이는 유지한 채
    시작 쪽을 당겨 끝이 자정을 넘지 않게 한다(끝을 24:00 으로 자르면 길이가
    화면 밖에서 바뀐다)."""
    assert "mv+len>1439" in CALDRAG_JS
    assert "mv=Math.max(0,1439-len)" in CALDRAG_JS


def test_빈_슬롯_생성은_손짓이_끝난_뒤_제목을_묻는다():
    """독립 리뷰 I5 — 드래그 도중 prompt 를 띄우면 손짓이 끊긴다. `save()`
    는 pointerup(=손을 뗀 뒤)에서만 불리므로 여기서 물어도 제스처엔 안
    닿는다. 취소·빈 값은 서버 기본 제목이 그대로 산다(비어 있으면 안 붙임)."""
    body = _save_body()
    assert "prompt(" in body
    assert "if(ttl)body+='&title='" in body


def test_PEEK_JS_는_dragging_을_단독_수문장으로_안_쓴다():
    # 같은 포인터의 드래그→릴리스 click 은 CALDRAG_JS 가 소스에서 이미
    # 삼키므로, PEEK_JS 에 남은 .dragging 검사는 진짜 동시(멀티터치) 같은
    # 드문 경우만 잡는 보조 그물이다 — 그 사실이 주석에 있어야 다시 유일한
    # 수문장으로 오인해 걷어내는 걸 막는다.
    idx = ui.PEEK_JS.index("querySelector('.dragging')")
    around = ui.PEEK_JS[max(0, idx - 600):idx]
    assert "보조" in around
