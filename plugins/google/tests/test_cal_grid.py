"""cal_grid(순수 산술) 테스트 — DB 도 브라우저도 없이 좌표만 잰다.

경로: tools/watchdog/plugins/google/tests/test_cal_grid.py (대상 tools/watchdog/plugins/google/cal_grid.py)

import 경로를 `~` 로 박지 마라(계획서 1 이탈 1): 워크트리에서 돌려도 메인
체크아웃을 재서 초록만 뜬다."""
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_grid  # noqa: E402


def test_시각을_자정_기준_분으로_읽는다():
    assert cal_grid.day_minutes("2026-08-24T09:30:00+09:00", "2026-08-24") == 570


def test_어제_시작한_일정은_오늘_0분에_붙는다():
    assert cal_grid.day_minutes("2026-08-23T22:00:00+09:00", "2026-08-24") == 0


def test_내일까지_가는_일정은_오늘_1440분에서_잘린다():
    assert cal_grid.day_minutes("2026-08-25T02:00:00+09:00", "2026-08-24") == 1440


def test_창_기준_퍼센트_상자():
    # 09:00~10:00, 창은 하루 전체(0~1440) → top 37.5%, height 100/24%
    b = cal_grid.box("2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00",
                     "2026-08-24", 0, 1440)
    assert round(b["top"], 4) == 37.5
    assert round(b["height"], 4) == round(100 / 24, 4)


def test_창을_09시_18시로_좁히면_같은_일정이_맨_위에_선다():
    b = cal_grid.box("2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00",
                     "2026-08-24", 540, 1080)
    assert b["top"] == 0.0
    assert round(b["height"], 4) == round(100 / 9, 4)


def test_길이가_0인_일정도_보이는_최소_높이를_갖는다():
    # 안 그러면 실수로 만든 0분 일정이 화면에서 사라져 지울 수도 없다.
    b = cal_grid.box("2026-08-24T09:00:00+09:00", "2026-08-24T09:00:00+09:00",
                     "2026-08-24", 0, 1440)
    assert b["height"] == cal_grid.MIN_BLOCK_MIN * 100 / 1440


def test_창_밖_일정은_None():
    assert cal_grid.box("2026-08-24T20:00:00+09:00",
                        "2026-08-24T21:00:00+09:00",
                        "2026-08-24", 540, 1080) is None


def test_다른_날_일정은_None():
    assert cal_grid.box("2026-08-26T09:00:00+09:00",
                        "2026-08-26T10:00:00+09:00",
                        "2026-08-24", 0, 1440) is None


def test_스냅은_30분_반올림이다():
    assert cal_grid.snap(0) == 0
    assert cal_grid.snap(14) == 0
    assert cal_grid.snap(15) == 30
    assert cal_grid.snap(44) == 30
    assert cal_grid.snap(45) == 60
    assert cal_grid.snap(1439) == 1440


def test_스냅은_하루_밖으로_안_나간다():
    assert cal_grid.snap(-5) == 0
    assert cal_grid.snap(2000) == 1440


def test_눈금은_창_안만_낸다():
    t = cal_grid.ticks(540, 1080)
    assert [x["min"] for x in t] == [540, 600, 660, 720, 780, 840, 900, 960, 1020]
    assert t[0]["label"] == "09"
    assert round(t[1]["top"], 4) == round(100 / 9, 4)


def test_안_겹치면_한_열을_다_쓴다():
    r = cal_grid.lay_out([("a", 540, 600), ("b", 660, 720)])
    assert r["a"] == {"col": 0, "cols": 1}
    assert r["b"] == {"col": 0, "cols": 1}


def test_겹치면_좌우로_쪼갠다():
    r = cal_grid.lay_out([("a", 540, 660), ("b", 570, 630)])
    assert r["a"]["cols"] == 2 and r["b"]["cols"] == 2
    assert {r["a"]["col"], r["b"]["col"]} == {0, 1}


def test_맞닿기만_한_것은_안_겹친다():
    # 09:00~10:00 과 10:00~11:00 은 반열림 구간이라 겹치지 않는다.
    r = cal_grid.lay_out([("a", 540, 600), ("b", 600, 660)])
    assert r["a"]["cols"] == 1 and r["b"]["cols"] == 1


def test_사슬로_이어진_무리는_같은_열_수를_쓴다():
    # a∩b, b∩c 지만 a∩c 는 없다 — 셋이 한 무리이므로 폭이 같아야 줄이 안 어긋난다.
    r = cal_grid.lay_out([("a", 540, 600), ("b", 570, 630), ("c", 600, 660)])
    assert r["a"]["cols"] == r["b"]["cols"] == r["c"]["cols"] == 2
    assert r["a"]["col"] == 0 and r["b"]["col"] == 1 and r["c"]["col"] == 0


def test_셋이_한꺼번에_겹치면_열이_셋이다():
    r = cal_grid.lay_out([("a", 540, 660), ("b", 550, 650), ("c", 560, 640)])
    assert {r[k]["cols"] for k in "abc"} == {3}
    assert {r[k]["col"] for k in "abc"} == {0, 1, 2}


def test_입력_순서가_결과를_안_바꾼다():
    # 화면이 매번 같은 자리를 보여야 "어제 그 자리"를 손가락이 기억한다.
    a = cal_grid.lay_out([("a", 540, 660), ("b", 570, 630)])
    b = cal_grid.lay_out([("b", 570, 630), ("a", 540, 660)])
    assert a == b


def _ev(eid, s, e, **kw):
    r = {"src": "work", "id": eid, "title": "회의", "start_at": s, "end_at": e,
         "allday": 0, "location": "", "body": "", "category": "",
         "issue_id": None, "owned": 1, "url": f"/calendar/event/{eid}"}
    r.update(kw)
    return r


def test_블록이_퍼센트_좌표로_선다():
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00")],
        {}, 0, 1440, "2026-08-24")
    assert "top:37.5%" in html.replace(" ", "")
    assert 'data-slot="e1"' in html


def test_남의_일정엔_끄는_손잡이가_없다():
    # owned=0 은 읽기 전용이다 — 손잡이를 주면 화면이 남의 일정을 옮기려 든다.
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("p1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00",
             owned=0, src="personal")],
        {}, 0, 1440, "2026-08-24")
    assert 'data-slot="p1"' not in html
    assert "회의" in html                      # 그리기는 한다


def test_블록은_draggable_false_다():
    # 없으면 데스크톱 기본 링크 드래그가 우리 포인터를 끊어 중간 칸이 저장된다
    # (2026-08-21 라이브 실측). 폰엔 그 제스처가 없어 터치 레인만 보면 초록이다.
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00")],
        {}, 0, 1440, "2026-08-24")
    assert 'draggable="false"' in html


def test_리사이즈_손잡이가_위아래로_둘이다():
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00")],
        {}, 0, 1440, "2026-08-24")
    assert 'data-edge="s"' in html and 'data-edge="e"' in html


def test_빈_슬롯이_끌_수_있는_칸으로_깔린다():
    html = cal_grid.time_grid(["2026-08-24"], [], {}, 540, 1080, "2026-08-24")
    assert 'data-slotcell="2026-08-24"' in html


def test_근무시간_밖은_음영_클래스를_받는다():
    html = cal_grid.time_grid(["2026-08-24"], [], {}, 0, 1440, "2026-08-24")
    assert "offhours" in html


def test_종일_레인이_먼저_선다():
    html = cal_grid.time_grid(
        ["2026-08-24"], [], {"2026-08-24": ['<i class="ev">마감</i>']},
        540, 1080, "2026-08-24")
    assert html.index("alllane") < html.index("timegrid")


def test_범주가_클래스로_나간다():
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00",
             category="회의")],
        {}, 0, 1440, "2026-08-24")
    assert cal_grid.CATEGORIES["회의"] in html


def test_모르는_범주는_기본_색이다():
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09:00:00+09:00", "2026-08-24T10:00:00+09:00",
             category="듣도보도못한것")],
        {}, 0, 1440, "2026-08-24")
    assert cal_grid.CATEGORIES[""] in html


def test_겹치는_블록이_좌우로_갈린다():
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("a", "2026-08-24T09:00:00+09:00", "2026-08-24T11:00:00+09:00"),
         _ev("b", "2026-08-24T09:30:00+09:00", "2026-08-24T10:30:00+09:00")],
        {}, 0, 1440, "2026-08-24")
    assert "width:50%" in html.replace(" ", "")


def test_CSS_에_고정_헥사_색이_없다():
    # 다크에서 글자가 사라지는 자리다. 팔레트 변수에 섞어 쓴다.
    import re
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", cal_grid.CSS)


def test_CSS_주석이_안_깨졌다():
    # 주석의 `*/` 하나가 다음 규칙을 통째로 지운다 — 문자열 그물은 버려진
    # 규칙에서도 초록이라 여기서 본다.
    assert cal_grid.CSS.count("/*") == cal_grid.CSS.count("*/")


def test_시간_텍스트도_이스케이프된다():
    # start_at 의 초 분리자(인덱스13)는 day_minutes 검증을 거치지 않는다 —
    # HH·MM 숫자만 검증되고 그 사이 문자는 그대로 tm 슬라이스에 들어간다.
    # (실측: day_minutes("...T09<00:00+09:00", day) == 540 — 자리를 그대로
    # 잡는다.) time_grid 경로로 그대로 재현된다 — _blk 를 따로 부를 필요 없다.
    html = cal_grid.time_grid(
        ["2026-08-24"],
        [_ev("e1", "2026-08-24T09<00:00+09:00", "2026-08-24T10:00:00+09:00")],
        {}, 0, 1440, "2026-08-24")
    assert "09<00" not in html
    assert "09&lt;00" in html


def test_CSS_dragging은_단독_규칙이_아니다():
    # 이 페이지는 다른 컴포넌트(.ev, .gmark, .track [data-drag], .row)와
    # 같은 "dragging" 클래스를 공유한다 — 단독 `.dragging{...}` 이면 그
    # 컴포넌트들의 드래그 중인 요소까지 반투명해진다. 복합 선택자여야 한다.
    # (".blk.dragging{" 안의 ".dragging{" 부분 문자열은 오탐이라 단순
    # in-검사로는 못 잡는다 — 앞 글자가 클래스 이름 문자인지로 가른다.)
    import re
    assert not re.search(r"(?<![\w\-\]])\.dragging\{", cal_grid.CSS)
    assert ".blk.dragging{" in cal_grid.CSS


def _block(css, head, depth=0):
    """`head` 로 시작하는 규칙/at-rule 의 본문을 **중괄호 균형을 맞춰** 뜯는다.

    두 겹으로 잰다:
      ① 본문을 `split("}",1)[0]` 로 자르면 at-rule 이 첫 내부 규칙에서 끊긴다.
      ② 그것만 고쳐도 블록을 `@media (min-width:99999px){…}` 로 **한 겹 더
         감싸는** 변이(=규칙이 영영 안 켜짐)를 통과시킨다 — 실제로 통과했다
         (이슈 169번 변이 주입 2회차). 그래서 `depth` 로 **어느 깊이에 있는지**
         까지 잰다. 기본값 0 = 스타일시트 최상위.
    주석은 먼저 걷는다 — 주석 안 예시(`.cell{overflow:hidden}` 같은)가 깊이
    계산에 끼어들지 않게."""
    import re
    src = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i = src.index(head)
    assert src.count(head) == 1, f"{head} 가 {src.count(head)}번 나온다"
    got = src[:i].count("{") - src[:i].count("}")
    assert got == depth, f"{head} 가 깊이 {got} 에 있다(기대 {depth})"
    i += len(head)
    d, out = 1, []
    while d:
        c = src[i]
        d += (c == "{") - (c == "}")
        if d:
            out.append(c)
        i += 1
    return "".join(out)


def test_종일_줄의_칸은_내용에_밀리지_않는다():
    """`.alllane>div{min-width:0}` — `@container` 를 못 쓰는 브라우저의 방어선.

    그리드 트랙 `1fr` = `minmax(auto,1fr)` 이고 그 `auto` 최소값은 칸 내용의
    min-content 인데, 종일 줄의 `.ev` 는 `white-space:nowrap` 이라 min-content
    가 제목 전체 길이다. 고치기 전 실측: 칸 폭이 `448·437·4·4·366·4·4` 로
    벌어지고 줄이 컨테이너와 무관하게 1268px, 폰 390 에서 문서 폭이 화면의
    3.3배. **주 뷰가 월 그리드에서 시간 그리드로 옮겨 오며 생긴 구멍**이다
    (월 칸은 `.cell{overflow:hidden}` 이 같은 일을 한다).

    같은 칸의 `container-type:inline-size` 가 지금 브라우저에서는 이미 같은
    일을 해서, 이 줄만 지워도 라이브 게이트는 초록이다(변이 주입 실측). 그래서
    **라이브 게이트로는 이 줄을 지킬 수 없고** 여기서 문자열로 붙든다 —
    `@container` 를 모르는 브라우저에서 이 줄이 유일한 보호이기 때문이다.
    증상은 폰에서 화면이 통째로 축소돼 보이는 형태라 회귀 비용이 크다."""
    assert ".alllane>div{" in cal_grid.CSS
    assert "min-width:0" in _block(cal_grid.CSS, ".alllane>div{")


def test_종일_줄의_제목은_칸_폭으로_갈린다():
    """문턱을 **뷰포트가 아니라 이 줄 자신의 폭**으로 잰다(컨테이너 쿼리).

    칸 폭은 레일(`--rail`)·여백(`--gut`)·읽기 폭(`--colcap`)에 `.calshell` 의
    2열↔3열 전환까지 끼어들어 뷰포트와 단조가 아니다 — 실측으로 뷰포트 1599 에서
    칸 129px 인데 1600 에서 미니달력 14rem 이 켜지며 93px 로 **떨어진다**.
    미디어 쿼리로 잡으면 그 구간에서 문턱이 뒤집힌다(독립 리뷰 I3).
    칸 = 줄 폭 / 7 이라 컨테이너 문턱이 곧 칸 폭이다."""
    assert "container:calday / inline-size" in cal_grid.CSS, "컨테이너 이름이 없다"
    assert "@container alllane" not in cal_grid.CSS, "줄로 재면 일 뷰(칸 1개)가 깨진다"
    # 넓은 칸 줄바꿈 블록은 이슈 #189 8항이 걷었다 — 종일 레인 제목은 트레이와
    # 같은 한 줄 + 말줄임이 기본이고, 되살리면 레인이 여러 줄로 자라 아래 시간
    # 그리드를 민다. 전문은 title 과 탭(열기)이 낸다.
    assert "@container calday (min-width:100px)" not in cal_grid.CSS
    assert "white-space:normal" not in cal_grid.CSS
    narrow = _block(cal_grid.CSS, "@container calday (max-width:70.99px){")
    assert ".alllane .ev .t{display:none" in narrow
    # 뷰포트 문턱으로 되돌아가면 위 1600 함정이 그대로 돌아온다
    assert "@media (min-width:1400px)" not in cal_grid.CSS


def test_주_뷰에_요일_머리줄이_있다():
    """시간 그리드에는 월 뷰의 `.calhead` 에 해당하는 줄이 **아예 없었다**
    (이슈 #169) — 칸이 내용에 밀려 들쭉날쭉하던 동안엔 어차피 못 읽던 자리라
    안 드러났고, 칸을 균등하게 만들자 '오늘' 칸 음영이 유일한 단서가 됐다.
    머리줄·종일 줄은 시간자(2.6rem) 오른쪽에서 시작해야 아래 시간 칸과 세로로
    맞는다 — 안 밀면 같은 요일이 위아래로 41px 어긋난다."""
    html = cal_grid.time_grid(
        ["2026-08-24", "2026-08-29", "2026-08-30"], [], {},
        today_iso="2026-08-24")
    assert '<div class="tdhead"' in html
    assert "월 <span>24</span>" in html
    assert 'class="tdh today"' in html          # 오늘
    assert 'class="tdh sat"' in html            # 토
    assert 'class="tdh sun"' in html            # 일
    assert ".tdhead,.alllane{margin-left:2.6rem}" in cal_grid.CSS
    # 날짜 파싱 실패는 요일 없이 원문만 — 값 하나가 화면을 접지 않는다
    assert "<b>bad</b>" in cal_grid.time_grid(["bad"], [], {})


# ---- #162 4·5: 계획서 픽스처에서 상속된 공백 — 오형식 갈래와 빈/단일 입력 ----

def test_오형식_시각은_None_이다():
    # 값 하나가 화면을 접지 않는다 — 어느 갈래도 예외를 내지 않고 None 을 낸다.
    D = "2026-08-24"
    assert cal_grid.day_minutes("", D) is None                       # 빈 값
    assert cal_grid.day_minutes("2026-08", D) is None                # len < 10
    assert cal_grid.day_minutes("2026-08-24", D) is None             # 종일 — 시간축 대상 아님
    assert cal_grid.day_minutes("2026-08-24Thh:mm", D) is None       # 비숫자 hh/mm
    assert cal_grid.day_minutes("2026-08-24T9", D) is None           # 잘린 시각
    assert cal_grid.day_minutes("2026-08-24T25:00:00+09:00", D) is None   # 범위 밖 hh
    assert cal_grid.day_minutes("2026-08-24T09:60:00+09:00", D) is None   # 범위 밖 mm


def test_끝이_시작보다_앞서면_최소_높이로_그린다():
    # 잘못된 데이터도 화면에는 서야 지울 수 있다 — 유령이 되지 않는다.
    bad = cal_grid.box("2026-08-24T10:00:00+09:00", "2026-08-24T09:00:00+09:00",
                       "2026-08-24", 0, cal_grid.DAY_MIN)
    zero = cal_grid.box("2026-08-24T10:00:00+09:00", "2026-08-24T10:00:00+09:00",
                        "2026-08-24", 0, cal_grid.DAY_MIN)
    assert bad is not None and bad == zero
    assert bad["height"] > 0


def test_빈_입력은_빈_배치다():
    assert cal_grid.lay_out([]) == {}


def test_단일_span_은_한_열을_다_쓴다():
    assert cal_grid.lay_out([("a", 540, 600)]) == {"a": {"col": 0, "cols": 1}}
