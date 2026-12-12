"""시간 그리드의 자 — **DB 도 구글도 모른다**(이슈 #148, 단계 2).

이 모듈이 아는 것은 분(minute)뿐이다. 그래서 "3시 30분 블록이 어느 자리에
서나"를 브라우저 없이 pytest 가 잰다 — 좌표를 렌더 안에 섞으면 그 질문은
라이브 게이트로만 답할 수 있고, 게이트는 느리고 사람 손이 든다.

**픽셀이 아니라 %를 낸다.** 칸 높이는 반응형으로 바뀌는 값이라(폰 1단 ↔
데스크톱 3단) 픽셀로 굳히면 화면 폭이 바뀔 때마다 블록이 어긋난다.
"""

import datetime

import ui

# 주 뷰 머리줄의 요일 이름. `calendar_page.WD` 와 같은 값이지만 **가져오지
# 않는다** — `calendar_page` 가 이 모듈을 import 하므로 역방향은 순환이다.
WD = ("월", "화", "수", "목", "금", "토", "일")

SLOT_MIN = 30            # 슬롯 한 칸 = 30분(Outlook 과 같다)
DAY_MIN = 24 * 60
MIN_BLOCK_MIN = 15       # 길이 0 인 일정도 손가락이 닿을 만큼은 그린다


def day_minutes(ts, day):
    """시각 문자열 → `day` 자정 기준 분. 그 날 밖이면 **경계로 접는다**
    (앞선 날 = 0, 뒷날 = 1440). 파싱 실패는 None — 값 하나가 화면을 접지 않는다.

    종일 일정('YYYY-MM-DD')은 이 자의 대상이 아니다(종일 레인이 그린다) —
    시각이 없으므로 None 을 낸다."""
    s = (ts or "").strip()
    if len(s) < 10:
        return None
    d, rest = s[:10], s[10:]
    if not rest:
        return None                      # 종일 — 시간축 대상이 아니다
    if d < day:
        return 0
    if d > day:
        return DAY_MIN
    try:
        hh, mm = int(rest[1:3]), int(rest[4:6])
    except (ValueError, IndexError):
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def box(start_at, end_at, day, open_min, close_min):
    """`day` 의 창(open~close, 분)에서 이 일정이 차지하는 상자 → `{"top","height"}`
    둘 다 **%**. 창에 안 걸치면 None.

    끝 < 시작이면(잘못된 데이터) 최소 높이로 그린다 — 안 그리면 화면에서
    지울 수도 없는 유령이 된다."""
    s = day_minutes(start_at, day)
    e = day_minutes(end_at, day)
    if s is None or e is None:
        return None
    if e < s:
        e = s
    if e - s < MIN_BLOCK_MIN:
        e = s + MIN_BLOCK_MIN
    span = max(1, close_min - open_min)
    if e <= open_min or s >= close_min:
        return None
    top = (max(s, open_min) - open_min) * 100.0 / span
    height = (min(e, close_min) - max(s, open_min)) * 100.0 / span
    return {"top": top, "height": height}


def snap(minutes, step=SLOT_MIN):
    """가장 가까운 슬롯 경계로. 하루 밖으로는 안 나간다.

    **`round()` 를 쓰지 마라** — 파이썬의 반올림은 짝수로 붙어(banker's)
    `round(15/30)` 이 0 이다. 15분을 끌었는데 제자리로 돌아오는 손짓이 되고,
    그게 슬롯의 절반에서만 일어나 재현이 어렵다(2026-08-24 계획 검증 실측).
    정수 half-up 으로 못 박는다."""
    m = max(0, min(DAY_MIN, int(minutes)))
    return max(0, min(DAY_MIN, ((m + step // 2) // step) * step))


def ticks(open_min, close_min, step=60):
    """좌측 시간 눈금. `label` 은 두 자리 시(09) — 폰에서 '09:00' 은 안 들어간다."""
    span = max(1, close_min - open_min)
    out = []
    m = open_min - (open_min % step)
    if m < open_min:
        m += step
    while m < close_min:
        out.append({"min": m, "label": f"{m // 60:02d}",
                    "top": (m - open_min) * 100.0 / span})
        m += step
    return out


def lay_out(spans):
    """겹치는 블록을 열로 나눈다 → `{key: {"col", "cols"}}`.

    **무리(cluster) 단위로 폭을 맞춘다.** a∩b, b∩c 인데 a∩c 가 없다고 a 와 c 를
    전폭으로 그리면 같은 시간대에서 블록 폭이 들쭉날쭉해져 어느 것이 어느 열인지
    눈이 못 따라간다. 무리 안에서 폭은 하나다.

    **입력 순서에 안 흔들린다** — (시작, 끝, key) 로 정렬해서 배치하므로 같은
    입력 집합은 늘 같은 자리를 낸다. 화면이 매번 같아야 손가락이 기억한다."""
    items = sorted(spans, key=lambda t: (t[1], t[2], str(t[0])))
    out, cluster, cluster_end = {}, [], None
    def flush(group):
        if not group:
            return
        cols = []                          # cols[i] = 그 열의 마지막 끝시각
        placed = []
        for key, s, e in group:
            for i, end in enumerate(cols):
                if end <= s:
                    cols[i] = e
                    placed.append((key, i))
                    break
            else:
                cols.append(e)
                placed.append((key, len(cols) - 1))
        n = len(cols)
        for key, i in placed:
            out[key] = {"col": i, "cols": n}
    for key, s, e in items:
        if cluster and s < cluster_end:
            cluster.append((key, s, e))
            cluster_end = max(cluster_end, e)
        else:
            flush(cluster)
            cluster, cluster_end = [(key, s, e)], e
    flush(cluster)
    return out


WORK_OPEN, WORK_CLOSE = 9 * 60, 18 * 60      # 근무시간 — setting 으로 뺄 자리

# 범주 → CSS 클래스. **색 리터럴을 여기 두지 않는다** — 다크 대응은 CSS 쪽
# `color-mix` 가 지고, 여기는 이름만 안다.
CATEGORIES = {"": "c0", "회의": "c1", "작업": "c2", "외부": "c3", "개인": "c4"}

CSS = """<style>
/* 시간 그리드(이슈 148번, 단계 2). 색은 전부 팔레트 변수에 섞는다 — 고정 헥사를
   박으면 다크에서 글자가 사라진다. */
.timewrap{position:relative;display:grid;grid-template-columns:2.6rem 1fr;gap:0}
.tgutter{position:relative}
.tgutter i{position:absolute;left:0;right:.25rem;text-align:right;
  font-size:calc(10.88px * var(--uz, 1));color:var(--muted);transform:translateY(-.5em)}
.timegrid{position:relative;display:grid;overflow:auto;
  border-left:1px solid var(--border)}
.tday{position:relative;border-right:1px solid var(--border);min-height:32rem}
.tday.today{background:color-mix(in srgb,var(--accent) 6%,transparent)}
.offhours{position:absolute;left:0;right:0;background:var(--surface-2);
  pointer-events:none}
.tline{position:absolute;left:0;right:0;border-top:1px solid var(--border);
  opacity:.55;pointer-events:none}
.blk{position:absolute;overflow:hidden;border-radius:.35rem;padding:.1rem .3rem;
  font-size:calc(11.52px * var(--uz, 1));line-height:1.15;border:1px solid var(--border);
  background:var(--surface);color:var(--text);text-decoration:none}
/* touch-action:none 은 **끄는 블록에만, 그것도 정적으로** 건다(이슈
   148번 Task 13 라이브 게이트 실측 — 폰 레인 이동·리사이즈 4건이 이 자리
   하나 때문에 전부 죽어 있었다). 컴포지터 스레드는 스크롤 허용 여부를
   `touchstart` 시점의 **정적** touch-action 으로 이미 정해 버린다 — 메인
   스레드 JS 가 나중에(문턱을 넘긴 뒤) `style.touchAction` 을 아무리 바꿔도
   그 결정엔 안 닿는다(첫 touchmove 가 오기도 전에 판정이 끝나 있다).
   그래서 CALDRAG_JS 의 `begin()` 이 하던 동적 대입은 늦은 조치였고 이제
   지운다 — 대신 여기, `[data-slot]` 을 가진(=owned=1, 실제로 끌 수 있는)
   블록에만 정적으로 건다. **`.tday`·`.timegrid`·`.slotcell` 같은 조상엔
   여전히 안 건다** — 조상에 걸면 그 날짜 칸 전체가 두 손가락 제스처를
   브라우저에서 뺏겨 핀치·확대가 죽는다(月 그리드가 145번 이슈에서 이미
   밟은 함정과 같은 자리 — `calendar_page.py` 의 `.ev` 주석이 같은 이유를
   적어 뒀다). `[data-slot]` 이 없는 읽기전용 블록(`.blk.ro`)은 이 선택자에
   안 걸려 원래대로 스크롤에 순순히 응한다. */
.blk[data-slot]{touch-action:none}
.blk.ro{opacity:.72;border-style:dashed}
.blk b{display:block;font-weight:600}
.blk .tm{color:var(--muted)}
.blk .hnd{position:absolute;left:0;right:0;height:.5rem;cursor:ns-resize}
.blk .hnd.s{top:-.15rem}
.blk .hnd.e{bottom:-.15rem}
.blk.c0{background:color-mix(in srgb,var(--surface-2) 70%,var(--surface))}
.blk.c1{background:color-mix(in srgb,var(--accent) 18%,var(--surface))}
.blk.c2{background:color-mix(in srgb,var(--ok) 18%,var(--surface))}
.blk.c3{background:color-mix(in srgb,var(--warn) 20%,var(--surface))}
.blk.c4{background:color-mix(in srgb,var(--danger) 14%,var(--surface))}
/* 머리줄·종일 줄은 시간자(2.6rem) 오른쪽에서 시작해야 **아래 시간 그리드의
   일곱 칸과 세로로 맞는다**. 둘은 `.timewrap` 밖이라 그 자의 폭을 모르고,
   안 밀면 같은 요일이 위아래로 41px 어긋난 채 선다(실측: `.alllane` 1015 vs
   `.timegrid` 974). 이 값은 `.timewrap` 의 첫 트랙과 한 벌이다 — 한쪽만
   고치면 도로 어긋난다. */
.tdhead,.alllane{margin-left:2.6rem}
.tdhead{display:grid;padding:.15rem 0 .2rem}
.tdhead b{font-size:calc(11.2px * var(--uz, 1));font-weight:600;color:var(--muted);text-align:center}
.tdhead b span{font-weight:700;color:var(--text);margin-left:.15rem}
.tdhead b.sat span{color:var(--accent)}
.tdhead b.sun span{color:var(--danger)}
/* 오늘은 아래 `.tday.today` 음영과 짝이다 — 음영만 있으면 '무슨 요일의 오늘'
   인지를 머리줄에서 못 읽는다. */
.tdhead b.today,.tdhead b.today span{color:var(--accent)}
.alllane{display:grid;border-bottom:1px solid var(--border);min-height:1.6rem}
/* `min-width:0` 은 **컨테이너 쿼리를 못 쓰는 브라우저의 유일한 방어선**이다.
   그리드 트랙의 `1fr` 은 `minmax(auto,1fr)` 이고 그 `auto` 최소값은 칸 내용의
   min-content 다. 종일 줄에 서는 `.ev` 는 `white-space:nowrap` 이라 min-content
   가 **제목 전체 길이**여서, 긴 제목 하나가 그 칸을 통째로 밀어 일곱 칸이
   컨테이너를 넘겼다. 고치기 전 실측(2026-08-25 데이터): 칸 폭이
   `448·437·4·4·366·4·4` 로 벌어지고 줄 전체가 **컨테이너와 무관하게** 1268px —
   폰 390 에서 문서 폭이 화면의 3.3배, 1920 에서도 2141px 라 가로 스크롤.
   **절대값은 그 주에 가장 긴 제목이 정한다** — 재현할 때 숫자가 달라도 놀라지
   마라. 모양(칸 넷이 4px 로 눌리고 둘이 400px 대)이 이 결함의 지문이다.
   `min-width:0` 이 그 자동 최소값을 없애 트랙이 제 몫(1fr)으로 접힌다.
   **아래 `container-type:inline-size` 가 같은 일을 이미 한다**(크기 담기가
   칸의 min-content 기여를 0으로 만든다) — 실제로 이 한 줄만 지워도 지금
   브라우저에서는 증상이 안 난다(라이브 게이트 변이 주입 실측). 그래도 남긴다:
   `@container` 를 모르는 브라우저는 그 속성을 통째로 무시하므로 거기선 이 줄이
   유일한 보호다. **둘 중 하나만 남기지 마라** — 지울 거면 지원선을 먼저 정해라.
   **주 뷰가 월 그리드에서 시간 그리드로 옮겨 오면서 생긴 구멍이다** — 월 칸은
   `.cell{overflow:hidden}` 이 같은 일을 하고 있었다.
   **교차 파일 의존이 하나 있다**: `.ev{overflow:hidden}`(`calendar_page.py`)이
   빠지면 잘린 글자가 다시 칸 밖으로 나가 같은 증상이 돌아온다. */
.alllane>div{border-right:1px solid var(--border);padding:.1rem;min-width:0;
  container:calday / inline-size}
/* 제목을 얼마나 낼지는 **칸 폭**이 정한다. 그런데 이 칸 폭은 뷰포트가 아니라
   본문 칼럼에서 갈린다 — 레일(`--rail`)·여백(`--gut`)·읽기 폭(`--colcap`)에
   `.calshell` 의 2열↔3열 전환까지 끼어들어, 미디어 쿼리로 문턱을 잡으면 **넓힐수록
   칸이 좁아지는 구간**이 생긴다(실측: 뷰포트 1599 에서 칸 129px 인데 1600 에서
   미니달력 14rem 이 켜지며 93px 로 떨어진다). `docs/console-screens.md` 가
   바로 앞 절에서 같은 함정을 적어 뒀는데(이슈 167번의 `.calshell` 3열 문턱) 뷰포트로
   재면 세 번째로 같은 자리를 밟는다.
   그래서 **컨테이너 쿼리로 칸 자신의 폭을 직접 잰다.** 문턱이 곧 칸 폭이라
   레일·여백·열 전환이 어떻게 바뀌어도 따라온다.
   **컨테이너는 줄(`.alllane`)이 아니라 칸(`.alllane>div`)이다** — 줄로 재면
   `칸 = 줄/7` 을 가정하게 되는데 **일 뷰는 칸이 하나**라 그 가정이 깨진다
   (실측: 폰 390 일 뷰의 칸은 302px 인데 줄은 347px 이라, 줄로 재면 302px 짜리
   널찍한 칸에서 제목이 접힌다 — 이 판에서 새로 깐 라이브 게이트가 잡았다).
   못 쓰는 브라우저에서는 이 블록이 조용히 무시돼 **한 줄 + 말줄임**으로 남는다
   — 안전한 쪽으로 떨어진다(`:has()` 를 이미 쓰는 저장소라 지원선은 같다).
   **넓은 칸에서도 줄바꿈은 하지 않는다**(이슈 189번 8항) — 종일 레인이 제목
   줄바꿈으로 여러 줄이 되면 아래 시간 그리드가 밀린다. 트레이와 같은 한 줄 +
   말줄임이 기본이고, 전문은 title 과 탭(열기)이 낸다. */
/* 칸 71px 미만에서는 월 칸과 같은 처방 — 번호(마일스톤은 라벨)만
   내고 제목은 접는다. 안 접으면 모든 블록이 '#…' 로 잘려 무엇의 마감인지 한
   글자도 안 남는다. 폰만의 문제가 아니다: 700~1100px 구간은 `.calshell` 이
   트레이 20rem 을 떼 가서 칸이 40~54px 로 **폰(390 에서 49.6px)보다도 좁은데**
   뷰포트로 재던 동안은 제목이 그대로 나왔다(이슈 169번 독립 리뷰 I4 실측). */
@container calday (max-width:70.99px){
  .alllane .ev .t{display:none}
  .alllane .ev{font-size:calc(9.6px * var(--uz, 1));padding:1px 2px;letter-spacing:-.03em}
  .alllane .ev .n{margin-left:2px}
  /* 칩도 블록과 같은 자를 쓴다 — 월 칸의 같은 규칙과 짝이다. */
  .alllane .evmore{font-size:calc(9.6px * var(--uz, 1));padding:1px 2px;letter-spacing:-.03em}
}
/* 종일 줄 칸 상한 — **월 칸과 같은 부품·같은 상수**(`calendar_page.CELL_SHOW`)
   다(사용자 요청 2026-09-02: "월을 기준으로 주,일 쪽도 동일한 UI로. 월 혼자만
   달라"). 넘친 블록은 `.more` 로 숨기고 「+N건」 칩(`.evmore`)이 그 칸에만 `all`
   을 붙여 편다 — **칸이 이미 `data-cell` 을 달고 있어**(드래그 드롭 판정용)
   `calendar_page._TRAY_JS` 의 위임 토글이 수정 없이 그대로 붙는다.

   **이 자리에 있던 완료 접이(`.donefold`, 이슈 240번 E3-13)를 이것이 대체한다.**
   그 접이가 풀던 문제(완료 35건이 폰 주 뷰 줄을 344px 로 키워 시간 그리드가
   첫 화면 밖 y=747 로 밀렸다)는 일반 상한이 그대로 흡수한다 — 완료(✓)는
   `calendar_page.by_day` 정렬의 맨 뒤라 **넘칠 때 가장 먼저 접힌다**. 되살리지
   마라: 한 레인에 접이가 두 종류면 사용자가 요청한 "동일 UI" 가 깨진다.

   **바뀐 것 하나는 알고 두는 값이다** — 종전엔 완료가 *몇 건이든* 늘 접혔고,
   지금은 칸이 상한을 안 넘으면 그대로 보인다(월 칸과 같은 규칙). 「완료를 아예
   안 보겠다」는 소스 알약 `완료` 가 그대로 받는다.

   숨김은 **바깥 요소**에 건다 — 토글이 붙은 블록은 바깥이 `.evwrap` 이라 `.ev`
   만 숨기면 토글 버튼만 남아 떠 있다(월 칸과 같은 함정). */
.alllane>div .ev.more,.alllane>div .evwrap.more{display:none}
.alllane>div.all .ev.more{display:block}
.alllane>div.all .evwrap.more{display:flex}
.alllane>div .evmore .mc{display:none}
.alllane>div.all .evmore .mo{display:none}
.alllane>div.all .evmore .mc{display:inline}
.slotcell{position:absolute;left:0;right:0;top:0;bottom:0}
/* .blk 로 스코프한다 — 이 스타일시트는 /calendar 에서 다른 컴포넌트의
   드래그 하네스와 한 페이지를 공유하는데, 그쪽도 전부 같은 "dragging"
   클래스를 쓴다. 여기서 벗기면(.dragging 단독) 그 컴포넌트들의 드래그
   중인 요소까지 반투명해진다. */
.blk.dragging{opacity:.5}
</style>"""


def _pct(v):
    """퍼센트를 소수 넷째 자리까지 재되, 끝의 0/점은 접어 낸다 — `.4f` 그대로면
    37.5 가 "37.5000%" 로 나가 문자열 비교 테스트가 값을 못 잡는다."""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _blk(ev, day, open_min, close_min, lay):
    """블록 하나. **`owned=0` 엔 손잡이를 안 단다** — 읽기 전용이라는 사실이
    DOM 에 있어야 하네스가 남의 일정을 집지 않는다(그물 두 겹 중 화면 쪽)."""
    b = box(ev["start_at"], ev["end_at"], day, open_min, close_min)
    if b is None:
        return ""
    pos = lay.get(ev["id"], {"col": 0, "cols": 1})
    w = 100.0 / max(1, pos["cols"])
    cls = CATEGORIES.get(ev.get("category") or "", CATEGORIES[""])
    ro = not ev.get("owned")
    style = (f'top:{_pct(b["top"])}%;height:{_pct(b["height"])}%;'
             f'left:{_pct(pos["col"] * w)}%;width:{_pct(w)}%')
    hnd = "" if ro else ('<i class="hnd s" data-edge="s"></i>'
                         '<i class="hnd e" data-edge="e"></i>')
    drag = "" if ro else (
        f' data-slot="{ui.esc(ev["id"])}"'
        f' data-url="{ui.addr(ui.esc(ev["url"]))}"'
        f' data-start="{ui.esc(ev["start_at"])}"'
        f' data-end="{ui.esc(ev["end_at"])}"')
    tm = ev["start_at"][11:16] if len(ev["start_at"]) > 10 else ""
    return (f'<a class="blk {cls}{" ro" if ro else ""}" style="{style}"'
            f' href="{ui.addr(ui.esc(ev["url"]))}" draggable="false"{drag}'
            f' title="{ui.esc(ev["title"])}">'
            f'<b>{ui.esc(ev["title"])}</b>'
            + (f'<span class="tm">{ui.esc(tm)}</span>' if tm else "")
            + hnd + '</a>')


def _dhead(d, today_iso):
    """머리줄 한 칸 — `월 25`. 어느 칸이 무슨 요일인지 말하는 유일한 자리다.

    시간 그리드에는 월 뷰의 `.calhead` 에 해당하는 줄이 **아예 없었다**(이슈
    #169). 칸 폭이 내용에 밀려 들쭉날쭉하던 동안엔 어차피 못 읽던 자리라
    안 드러났는데, 칸이 균등해지자 남은 단서가 '오늘' 칸 음영 하나뿐이었다.
    날짜 파싱 실패는 요일 없이 원문만 낸다 — 값 하나가 화면을 접지 않는다."""
    try:
        dt = datetime.date.fromisoformat(d)
    except ValueError:
        return f'<b>{ui.esc(d)}</b>'
    wd = dt.weekday()
    cls = " today" if d == today_iso else (
        " sat" if wd == 5 else (" sun" if wd == 6 else ""))
    return f'<b class="tdh{cls}">{WD[wd]} <span>{dt.day}</span></b>'


def time_grid(days, events, allday, open_min=WORK_OPEN, close_min=WORK_CLOSE,
              today_iso=""):
    """종일 레인 + 시간 그리드 HTML.

    **종일 레인이 먼저 선다** — 배치판(`calendar_page`)의 마감·마일스톤이 승계
    하는 자리이고, 시간축 위에 얹으면 하루 종일짜리가 09시 자리를 먹는다.

    `events` 는 Task 3 의 Event dict 목록, `allday` 는 `{ISO: [HTML 조각]}`.

    레인의 날짜 칸마다 `data-cell="{ISO}"` 를 단다 — 배치판의 절대 날짜
    드래그 하네스(`calendar_page._JS`)가 드롭 지점을 `closest('[data-cell]')`
    로 찾는다. 시간 그리드 자체엔 그 속성이 없어서(여긴 `data-slotcell`
    이 다른 몫이다), 이 자리가 없으면 레인으로 승계된 마감·약속·마일스톤
    블록을 끌어도 놓을 칸이 없어 제스처가 조용히 버려진다(#148 리뷰 — 주
    렌더에서 `data-caldrag="1"` 은 둘인데 `data-cell=` 은 0 이었다)."""
    n = max(1, len(days))
    cols = f"grid-template-columns:repeat({n},1fr)"
    head = "".join(_dhead(d, today_iso) for d in days)
    lane = "".join(f'<div data-cell="{d}">{"".join(allday.get(d, []))}</div>'
                   for d in days)
    span = max(1, close_min - open_min)
    lines = "".join(f'<i class="tline" style="top:{_pct(t["top"])}%"></i>'
                    for t in ticks(open_min, close_min))
    gutter = "".join(f'<i style="top:{_pct(t["top"])}%">{t["label"]}</i>'
                     for t in ticks(open_min, close_min))
    body = []
    for d in days:
        todays = [e for e in events
                  if box(e["start_at"], e["end_at"], d, open_min,
                         close_min) is not None]
        lay = lay_out([(e["id"],
                        day_minutes(e["start_at"], d) or 0,
                        day_minutes(e["end_at"], d) or 0) for e in todays])
        off = ""
        if open_min < WORK_OPEN < close_min:
            off += (f'<i class="offhours" style="top:0;height:'
                    f'{_pct((WORK_OPEN - open_min) * 100.0 / span)}%"></i>')
        if open_min < WORK_CLOSE < close_min:
            off += (f'<i class="offhours" style="top:'
                    f'{_pct((WORK_CLOSE - open_min) * 100.0 / span)}%;bottom:0">'
                    f'</i>')
        blocks = "".join(_blk(e, d, open_min, close_min, lay) for e in todays)
        body.append(
            f'<div class="tday{" today" if d == today_iso else ""}"'
            f' data-day="{d}">'
            f'<i class="slotcell" data-slotcell="{d}"'
            f' data-open="{open_min}" data-close="{close_min}"></i>'
            f'{off}{lines}{blocks}</div>')
    return (f'<div class="tdhead" style="{cols}">{head}</div>'
            f'<div class="alllane" style="{cols}">{lane}</div>'
            f'<div class="timewrap"><div class="tgutter">{gutter}</div>'
            f'<div class="timegrid" style="{cols}" data-slotgrid="1">'
            + "".join(body) + '</div></div>')
