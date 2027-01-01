"""취소는 저장이 아니다 — 같은 배선 네 곳(이슈 #149).

`pointercancel` 은 **사용자가 손을 뗀 게 아니다**. 브라우저·OS 가 제스처를
가져갔다는 뜻이다. 그런데 이 저장소의 드래그 넷이 전부 그 이벤트를 저장 경로
(`drop`)에 묶고 있었다 — 달력(#148)이 독립 리뷰 Critical 1 로 자기 몫을 고쳤고,
남은 셋이 이 판이다. **넷째(`ui.REORDER_JS`)는 이 판이 실측으로 찾았다**(이슈
본문은 셋이라고 적혀 있었다).

증상은 조용한 오기록이다 — 사용자는 취소했다고 믿는데 값이 바뀌어 있고, 바뀐
이유를 되짚을 실마리가 화면에 없다.

단언은 **문구가 아니라 계약**으로 짚는다:
  1. `pointercancel` 은 `cancel` 로 간다(`drop` 으로 가지 않는다).
  2. 취소 경로엔 쓰기가 **직접도 간접도** 없다 — `fetch` 만 보면
     `function cancel(e){drop(e)}` 변이가 통과한다(#148 에서 실제로 놓쳤다).
  3. 취소는 화면을 **되돌린다**(끌던 자리에 그대로 두면 화면과 DB 가 갈린다).
  4. `lostpointercapture` 를 종료 신호로 쓰면 **타깃을 거른다** — 터치의 암묵
     캡처 때문에 안 거르면 그게 드래그 *시작* 신호가 되어 폰 저장이 죽는다.

JS 를 문자열로 재는 한계는 `tests/live/track-drag.mjs` 가 메운다(브라우저 두
레인에서 실제로 끌고 취소한다). 이 파일 혼자로는 그물이 아니다.
"""
import pathlib
import re

import plan
import ui
from helpers import tree_py, web_js_files

# ── 재는 대상 셋 ──────────────────────────────────────────────────────────
# plan._JS 는 IIFE 둘이 한 문자열이다 — 계약이 달라(기간=days, 마감=절대 날짜)
# 따로 잰다. 가르는 자리는 두 번째 IIFE 앞의 주석 머리다.
_PLAN_SPLIT = plan._JS.index("/* 마감(○) 놓기")
PLAN_DAYS = plan._JS[:_PLAN_SPLIT]
PLAN_DUE = plan._JS[_PLAN_SPLIT:]

# 위치 기반 복원 — 아래 세 곳 전부 style.left/width 로 자리를 되돌리거나
# insertBefore 로 순서를 되돌린다(REORDER_JS).
_RESTORE_POS = ("style.left=", "style.width=", "insertBefore(")

# (이름, JS, capture 를 잡는 노드, lostpointercapture 필터가 대조할 표현
#  (해당 없으면 None — 아래 TestLostPointerCaptureIsFiltered 가 그 경우
#  건너뛴다), 취소가 화면을 되돌릴 때 실제로 닿는 표현들(OR).
#  **자리를 옮기지 않는 하네스는 되돌릴 자리가 없다** — CALDRAG_JS 는 블록을
#  옮기지 않고 `.dragging` 클래스로 흐리게만 표시하므로, 복원은 위치가 아니라
#  그 클래스를 벗기는 것이다. 그래서 이 표현이 하네스마다 다르다.)
BLOCKS = [
    ("ui.REORDER_JS", ui.REORDER_JS, "list.setPointerCapture",
     "e.target===list", _RESTORE_POS),
    ("plan._JS(기간 손잡이)", PLAN_DAYS, "track.setPointerCapture",
     "e.target===g.track", _RESTORE_POS),
    ("plan._JS(마감 놓기)", PLAN_DUE, "track.setPointerCapture",
     "e.target===g.track", _RESTORE_POS),
    # 달력 하네스(#148 단계 2, 옛 `ui.CALDRAG_JS`)는 판 G 가 google 플러그인의 `web/caldrag.js` 로
    # 옮겼다 — 같은 계약을 `plugins/google/tests/test_issue149_google.py` 가 이 파일의 `_body`·
    # `_reachable`·`WRITES` 로 잰다.
]

# 저장으로 나가는 표현. `drop(`·`send(` 는 **간접 호출** 변이를 잡는다.
# `sendBeacon(` 은 `send(` 부분문자열에 안 걸리고(`sendB…`), 폼 제출·주소 이동도
# 훌륭한 쓰기다 — 문자열 그물의 바닥은 라이브 게이트가 받치지만, 아는 원시형을
# 빼 둘 이유는 없다(독립 리뷰 M5).
WRITES = ("fetch(", "send(", "drop(", "sendBeacon(", ".submit(",
          "location.href=", "location.assign(", "location.replace(",
          "XMLHttpRequest")


def _body(js, head):
    """`function NAME(...){ … }` 본문 — **중괄호를 세서** 끊는다.

    처음엔 `js.index("\n  }")` 로 끊었는데, 한 줄짜리 함수
    (`function restore(s){s.bar.style.width=s.w0+'%'}`)에서는 그 표식이 **다음**
    함수의 닫는 줄이라 남의 본문까지 딸려 왔다(독립 리뷰 M4). 지금은 과포함이라
    단언이 더 엄해질 뿐이지만, 누가 그 뒤로 `drop` 을 옮기면 아무 결함 없이
    빨간불이 뜬다 — 그 빨강은 "빨간 걸 무시하는 법"을 가르친다."""
    i = js.index(head)
    j = js.index("{", i)
    depth = 0
    for k in range(j, len(js)):
        if js[k] == "{":
            depth += 1
        elif js[k] == "}":
            depth -= 1
            if depth == 0:
                return js[i:k + 1]
    raise AssertionError(f"닫히지 않은 함수: {head}")


def _reachable(js, start_body):
    """취소 경로에서 **닿는 코드 전부**(호출 그래프를 끝까지 펼친다).

    `cancel` 본문만 보면 `function cancel(e){save()}` 꼴 변이가 통과한다(#148 이
    실제로 놓친 자리). 그래서 부르는 이름을 펼치는데, **1단만 펼치면 선이
    임의적이다** — `cancel → finishUp → persist` 처럼 한 겹만 더 끼우면 그물이
    통째로 뚫린다(독립 리뷰 I1). 워크리스트로 닫힐 때까지 돈다."""
    seen, out, queue = set(), [], [start_body]
    while queue:
        body = queue.pop()
        out.append(body)
        for name in re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", body):
            head = "function " + name + "("
            if name in seen or head not in js:
                continue
            seen.add(name)
            queue.append(_body(js, head))
    return "\n".join(out)


class TestCancelIsNotASave:
    def test_pointercancel_goes_to_cancel_not_drop(self):
        for name, js, _cap, _flt, _restore in BLOCKS:
            assert "window.addEventListener('pointercancel',cancel)" in js, name
            assert "window.addEventListener('pointercancel',drop)" not in js, name
            # 정상 종료는 그대로 저장 경로다 — 취소를 갈랐다고 저장이 죽으면
            # 고친 게 아니라 기능을 없앤 것이다.
            assert "window.addEventListener('pointerup',drop)" in js, name

    def test_cancel_path_never_writes(self):
        for name, js, _cap, _flt, _restore in BLOCKS:
            reach = _reachable(js, _body(js, "function cancel(e)"))
            for w in WRITES:
                assert w not in reach, f"{name}: 취소 경로가 {w} 에 닿는다"

    def test_cancel_restores_the_screen(self):
        """끌던 자리에 그대로 두면 화면은 새 값, DB 는 옛 값인데 알림이 없다.
        (이 저장소의 기존 규칙 — `REORDER_JS` 의 '조용한 어긋남 금지')

        되돌릴 표현은 **하네스마다 다르다**(`BLOCKS` 의 5번째 필드) — 자리를
        옮기는 하네스는 위치를 되돌리고, 옮기지 않는 하네스(CALDRAG_JS)는
        `.dragging` 클래스를 벗기는 것으로 충분하다. 전부를 한 OR 로 묶으면
        "흐리게만 하고 절대 안 벗기는" 새 하네스도 통과해 버린다."""
        for name, js, _cap, _flt, restore in BLOCKS:
            reach = _reachable(js, _body(js, "function cancel(e)"))
            assert any(r in reach for r in restore), name

    def test_cancel_clears_the_drag_state(self):
        """상태를 안 비우면 그 페이지에서 드래그가 통째로 막힌다(#141 이 지불)."""
        for name, js, _cap, _flt, _restore in BLOCKS:
            body = _body(js, "function cancel(e)")
            reach = _reachable(js, body)
            assert "pointerId!==" in body, name        # 남의 포인터는 안 받는다
            assert "g=null" in reach or "drag=null" in reach, name


class TestLostPointerCaptureIsFiltered:
    def test_target_is_compared_to_the_captured_node(self):
        """터치엔 **암묵 캡처**가 있어 `setPointerCapture` 로 옮기는 순간
        *원래 타깃*에서 이 이벤트가 발화해 window 까지 올라온다. 안 거르면
        그게 드래그 시작 신호가 되어 폰 저장이 통째로 죽는다(#148 실측:
        폰 레인 8건 동시 빨강 · 마우스엔 암묵 캡처가 없어 데스크톱은 초록).
        그래서 이 단언은 **두 레인짜리 라이브 게이트와 짝**이다."""
        for name, js, cap, flt, _restore in BLOCKS:
            assert cap in js, name                     # 캡처를 실제로 잡는다
            if flt is None:
                # `flt=None` 은 "안 본다" 가 아니라 "이 하네스는 실제로
                # lostpointercapture 를 안 쓴다" 는 **확인 가능한 주장**이어야
                # 한다 — 그냥 continue 하면 나중에 필터 없는 리스너가 몰래
                # 붙어도(사람이든 변이든) 이 항목은 여전히 초록이다. "본 적
                # 없음"과 "퇴행함"을 못 가르는 스킵은 이 저장소가 이미 값을
                # 치른 실수(증거 부재를 통과로 읽는 것)와 같은 모양이다.
                assert "lostpointercapture" not in js, (
                    f"{name}: lostpointercapture 를 추가했으면 flt 를 채워라")
                continue
            i = js.index("'lostpointercapture'")
            near = js[i:i + 160]
            assert flt in near, f"{name}: 타깃 필터가 없다"
            assert "cancel(e)" in near, name


class TestNoScreenSlipsBack:
    """새 화면이 같은 배선을 다시 들고 오는 걸 막는다 — 이 판이 고친 것은
    네 곳이지만, 이 결함의 본질은 **복붙되는 배선**이다(#148 이 셋을 남겼다)."""

    # 코드에 나타나는 `pointercancel` 의 **아는 표기** 한 가지. 이 형태로 안
    # 적힌 등장은 전부 실패로 떨어진다 — 허용목록만 두면 화살표 함수
    # (`('pointercancel',(e)=>drop(e))`)가 정규식에 **매치조차 안 돼 조용히**
    # 통과한다(독립 리뷰 I2). 새 화면이 가장 쓰기 쉬운 게 그 형태다.
    # 세 번째 인자(`,true`)를 받는 형태도 아는 표기다 — `\)` 만 허용했더니
    # `ui.TIP_JS` 의 캡처 단계 등록을 "모르는 표기"로 세었다(실측).
    BIND = re.compile(r"""(['"])pointercancel\1\s*,\s*(\w+)\s*[,)]""")
    # hide = ui.TIP_JS 의 칩 숨김(저장 아님) · mcancel = web/feel.js `drag` 의 Motion 경로 취소(onCancel 로 돌리고 뒤따르는
    # onEnd 를 삼킨다 — 같은 함수의 대체 경로가 이미 `cancel` 을 쓴다, #20186) · lpCancel = DB 작업대 길게 누르기
    # 타이머 걷기(저장 아님 — pointerup 과 같은 함수, #20183) · dragCancel = 조수 창 폰 시트 끌기 취소(끌기 전 높이로, #20243) ·
    # holdCancel = 조수 단추 길게 누르기 타이머 걷기(저장 아님, #20243)
    OK_HANDLERS = ("cancel", "hide", "mcancel", "lpCancel", "dragCancel", "holdCancel")
    # 놓음과 취소를 한 함수가 받되 이벤트 종류로 가르는 자리 — (파일, 함수). 이름만으로는 저장인지 모르니 파일을 못박고, 가르는 판정은
    # 제 시험이 잰다: stage.js `dragEnd` 는 `release(ev.type, …)` 가 pointercancel 이면 늘 'revert'(tests/test_stage_js.py, #20200)
    # pinsort.js `release` 는 잡기 전 대기(`wait`)를 걷고 뒤따르는 누름을 먹을 때를 적을 뿐이다 — 저장은 `drop`, 취소는 `cancel` 이 받는다(#20619)
    # ideacall.js `ungrip` 은 손잡이를 풀고, 끝 소식이 안 온 시트를 제자리로 되돌릴 뿐이다(`land(0,0,true)` 는 닫지 않는다, #20896)
    # 나머지 둘은 `pointerup` 일 때만 닫거나 넘긴다
    OK_BY_FILE = {("stage.js", "dragEnd"), ("herask.js", "end"), ("pinsort.js", "release"), ("ideacall.js", "ungrip")}

    def _sources(self):
        """**브라우저로 나가는 소스만** 센다.

        하위 디렉토리도 훑는다(루트만 보면 새 패키지가 사각이 된다). 대신
        `tests/` 는 뺀다 — 그물 자신이 `pointercancel',drop)` 를 *없는지 재려고*
        문자열로 들고 있어서, 안 빼면 그물이 자기를 결함으로 신고한다(실측).

        web/*.js 도 센다(이슈 #735). ui.py 에서 파일로 옮긴 셸 스크립트라, 빼면
        드래그 넷과 툴팁의 배선이 이 그물 밖으로 빠지고 그물은 초록인 채로 남는다."""
        root = pathlib.Path(__file__).resolve().parent.parent
        skip = ("__pycache__", "evidence", "tests", "docs", "specs", "plans")
        return ([f for f in tree_py(root)
                 if not any(part in skip for part in f.relative_to(root).parts)]
                + web_js_files())

    def test_the_web_scripts_are_actually_swept(self):
        """web/ 쪽이 살아 있는지 센다. 옮겨 온 넷(TIP, REORDER, CALDRAG,
        SHEET)이 pointercancel 을 하나씩 건다 — 0 이면 아래 두 검사가 그 넷을 못 본다
        (TRACKDRAG 는 로드맵과 함께 걷혔다 — #2348 판 3. 문턱 5 는 남은 `web/*.js` 의 수로 넘는다)."""
        web = [f for f in self._sources() if f.parent.name == "web"]
        known = sum(len(self.BIND.findall(f.read_text(encoding="utf-8")))
                    for f in web)
        assert known >= 5, known

    def test_no_python_source_binds_pointercancel_to_a_save(self):
        bad = []
        for f in self._sources():
            src = f.read_text(encoding="utf-8")
            for m in self.BIND.finditer(src):
                if m.group(2) not in self.OK_HANDLERS and (f.name, m.group(2)) not in self.OK_BY_FILE:
                    bad.append(f"{f.name}: pointercancel → {m.group(2)}()")
        assert not bad, bad

    def test_every_pointercancel_binding_uses_the_known_shape(self):
        """**모르는 표기 = 실패.** 등장 횟수와 아는 표기의 매치 수가 어긋나면,
        그 차이가 곧 위 단언이 못 본 배선이다. 주석·문서 문구에서의 언급은
        빼고 센다(`addEventListener`·`removeEventListener` 붙은 것만 — 아는 표기는 떼는 줄에도 맞으니 떼는 줄도 센다,
        안 세면 걷개를 둔 파일(web/feel.js, #20186)이 「모르는 표기」로 떨어진다)."""
        for f in self._sources():
            src = f.read_text(encoding="utf-8")
            listens = len(re.findall(
                r"(?:add|remove)EventListener\(\s*['\"]pointercancel", src))
            known = len(self.BIND.findall(src))
            assert listens == known, (
                f"{f.name}: pointercancel 리스너 {listens}건 중 아는 표기는 "
                f"{known}건 — 나머지는 위 그물이 못 본다")


class TestFabDoesNotEatTaps:
    """라이브 게이트가 덤으로 잡은 것 — 닫힌 FAB 의 **빈 상자**가 폰에서 화면
    오른쪽 아래를 덮어 그 밑의 마커·링크가 통째로 안 눌렸다(390px 실측:
    `/plan` 마감 ○ 다섯 중 셋). `.fabacts` 는 `visibility:hidden` 이라 안 보일
    뿐 자리는 차지한다 — 안 보이는 것과 없는 것은 다르다."""

    def test_wrapper_passes_pointers_through(self):
        i = ui.CSS.index(".fab{")
        assert "pointer-events:none" in ui.CSS[i:i + 260]

    def test_the_actual_buttons_still_receive_them(self):
        # 껍데기만 끄고 끝내면 FAB 자체가 안 눌린다 — 되살리는 줄이 짝이다.
        assert ".fabmain,.fabact{pointer-events:auto}" in ui.CSS

    def test_every_interactive_child_of_the_fab_is_revived(self):
        """`.fab` 안에 새 버튼을 넣고 `.fabmain`/`.fabact` 를 안 붙이면 **아무
        신호 없이 죽는다** — 리터럴 두 줄의 존재만 재는 그물은 그걸 못 본다
        (독립 리뷰 M9). 마크업에서 상호작용 후손을 세어 짝을 강제한다."""
        html = ui.page("t", "<p>x</p>", active="/")
        i = html.index('<div class="fab" ')
        block = html[i:html.index("</div>", html.index("fabmain", i))]
        tags = re.findall(r"<(a|button|label|input|select|textarea)\b[^>]*>",
                          block)
        assert tags, "FAB 마크업을 못 찾았다 — 이 그물이 헛돈다"
        for m in re.finditer(r"<(?:a|button|label|input|select|textarea)\b"
                             r"[^>]*class=\"([^\"]*)\"", block):
            cls = m.group(1).split()
            assert "fabmain" in cls or "fabact" in cls, (
                f"`.fab` 안의 상호작용 요소가 되살림 목록 밖이다: {m.group(1)}")
