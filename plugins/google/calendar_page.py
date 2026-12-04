"""'/calendar' 월·주 달력 — **날짜의 정본**(이슈 #148).

같은 데이터를 세 화면이 그린다. 무엇의 정본인지 갈리지 않게 못 박는다
(이슈 #148 착수 결정, `bin/issue-log` 로 박제):

    /plan     간트      = **순서와 기간**의 정본(rank·plan_days·예측 캐스케이드)
    /roadmap  8주 타임라인 = **프로젝트 조망**의 정본(레인 비교·마일스톤 막대)
    /calendar 이 화면    = **날짜 그 자체**의 정본 — 어느 날인지 보고, 놓고, 옮긴다

**저장 계약은 절대 날짜 하나다.** 칸이 곧 날짜라 delta("N일 민다")를 얹을 자리가
없다 — 드롭한 칸의 `data-cell` 이 좌표 환산 없이 그대로 값이다(그래서 이 화면엔
`/plan` 의 `dayAt` 같은 좌표→날짜 산술이 아예 없다). 로드맵의 delta 계약
(`ui.TRACKDRAG_JS` → `tracker.shift_iso`)은 **그대로 둔다**: "N일 밀기"와 "그
날짜다"는 다른 동작이고, 도는 화면을 갈아엎는 값이 이 판보다 크지 않다.

모듈 이름이 `calendar.py` 가 아닌 이유: sys.path 가 저장소 루트라 그 이름은
표준 라이브러리 `calendar` 를 통째로 가린다(이 저장소는 표준 라이브러리만 쓴다).

이 화면이 **안 그리는 것**: 완료된 이슈(로드맵과 같은 규칙 — 지난 마감으로
달력을 채우면 앞을 못 본다) · 외부 일정(gcal, 로드맵의 공용 시간자 몫) · 여러
날에 걸친 기간 막대(마일스톤은 마감 ◆ 한 칸으로만 선다).
"""
import datetime
import json
import re
import sqlite3
import sys
import urllib.parse

import cal_grid
import cal_source
import calsync

# `datetime.fromisoformat` 의 bare `Z`·임의 오프셋 파싱은 Python 3.11 부터다(#162 3번).
# 그 아래에서는 `_parse_ts` 가 `Z` 를 거절해 화면 저장이 조용히 실패한다 — 적재에서 막는다
# (google 의 plugin.py 가 이 모듈을 import 하므로 google 플러그인만 꺼진다). 문서 선언은 tools/watchdog/CLAUDE.md.
if sys.version_info < (3, 11):
    raise RuntimeError(f"관제소 달력은 Python >= 3.11 이 필요하다(현재 {sys.version.split()[0]})")
import rowpanel
import tracker
import ui

VIEWS = ("month", "week", "day")
MAX_OFF = 600          # 월 뷰 기준 ±50년. `roadmap.off_int` 와 같은 이유의 clamp
WD = ("월", "화", "수", "목", "금", "토", "일")

# 종류별 표기. 순서는 **읽는 순서** — 프로젝트 일정(◆)이 먼저, 그 다음 사람에게
# 한 약속(●), 그 다음 밀린 마감(↷), 그 다음 오늘·미래 마감(○), 마지막이 완료
# (✓). 표지는 MSR 아이콘이다(이슈 #2308 판 3 판단 11 — 유니코드 글리프를 같은 뜻의 아이콘으로): 일정 `event` · 약속
# `schedule` · 밀린 마감 `history` · 마감 `flag` · 완료 `check_circle`. 범례·칸 안 블록·폰 「일」 행이 같은 표를 쓴다.
# `dict(ic=…)` 꼴은 아이콘 수집기(`icon_scan.RE_KWARG`)가 읽는 자리다 — `{"icon": …}` 딕트로 쓰면 재생성이 이 이름들을 못 보고
# 폰트에서 떨군다(`flag` 는 이 표에만 있다).
KINDS = {
    "ms":       dict(ic="event", cls="ev-ms", word="일정"),
    "promised": dict(ic="schedule", cls="ev-pm", word="약속"),
    "due":      dict(ic="flag", cls="ev-du", word="마감"),
    "roll":     dict(ic="history", cls="ev-roll", word="밀린 마감"),
    "done":     dict(ic="check_circle", cls="ev-done", word="완료"),
}
# 칸 안 순서: 마일스톤 → 약속 → **밀린 것** → 오늘·미래 마감 → 완료.
# 밀린 것을 위로 올리는 이유는 사용자 결정 그대로다 — 바로 할 것이 위에 선다.
ORDER = ("ms", "promised", "roll", "due", "done")

SOURCE_ALL = cal_source.SOURCES


def view_of(raw):
    """뷰 이름 정규화 — 모르는 값은 월. URL 로 아무 글자나 온다."""
    return raw if raw in VIEWS else "month"


def off_int(raw):
    """창 오프셋 정수화 — 비정수는 0, 범위 밖은 clamp(`roadmap.off_int` 와 같은
    이유: 극단값이 date 연산 OverflowError 로 화면 전체를 오류 카드로 접는다)."""
    try:
        off = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(-MAX_OFF, min(MAX_OFF, off))


def _today(today=None):
    return (datetime.date.fromisoformat(today) if today
            else datetime.date.today())


def month_window(off_raw, today=None):
    """(start, end, anchor) — 그 달을 감싸는 **완전한 주**들의 반열림 구간.

    start 는 월요일, end 는 미포함 경계(마지막 주 일요일의 다음날), anchor 는
    그 달 1일이다. 달 밖 칸(앞뒤 주)을 그리는 것이 Outlook 형 그리드의 뜻이라
    창과 anchor 를 함께 낸다 — 칸을 흐리게 할지는 anchor 가 정한다."""
    off = off_int(off_raw)
    t = _today(today)
    m0 = t.year * 12 + (t.month - 1) + off
    anchor = datetime.date(m0 // 12, m0 % 12 + 1, 1)
    n0 = m0 + 1
    nxt = datetime.date(n0 // 12, n0 % 12 + 1, 1)
    start = anchor - datetime.timedelta(days=anchor.weekday())
    last = nxt - datetime.timedelta(days=1)
    end = last + datetime.timedelta(days=7 - last.weekday())
    return start, end, anchor


def week_window(off_raw, today=None):
    """(start, end, anchor) — 오늘이 낀 주의 월요일 + 7·off 일부터 한 주.
    anchor 는 start 와 같다(주 뷰엔 '달 밖 칸'이 없다)."""
    off = off_int(off_raw)
    t = _today(today)
    monday = t - datetime.timedelta(days=t.weekday())
    start = monday + datetime.timedelta(weeks=off)
    return start, start + datetime.timedelta(days=7), start


def day_window(off_raw, today=None):
    """(start, end, anchor) — 일 뷰. 오프셋 1당 하루. 창은 `[d, d+1)`,
    anchor 는 `d` 자신이다(일 뷰엔 '달 밖 칸'이 없다)."""
    d = _today(today) + datetime.timedelta(days=off_int(off_raw))
    return d, d + datetime.timedelta(days=1), d


def window(view, off_raw, today=None):
    v = view_of(view)
    if v == "day":
        return day_window(off_raw, today)
    if v == "week":
        return week_window(off_raw, today)
    return month_window(off_raw, today)


def sources_of(raw):
    """소스 토글 — 모르는 값은 버리고, 전부 꺼지면 기본으로 되돌린다.
    빈 화면을 주면 사용자가 '고장났다' 로 읽는다."""
    got = tuple(s for s in (raw or "").split(",") if s in SOURCE_ALL)
    return got or SOURCE_ALL


def cells(start, end):
    """창의 날짜 목록. 그리드는 7열이므로 길이는 늘 7의 배수다."""
    return [start + datetime.timedelta(days=i) for i in range((end - start).days)]


def _in_window(date_str, start, end):
    """ISO 날짜 → 창 안이면 date, 아니면 None. 파싱 실패는 그 항목만 생략
    (로드맵 `day_index` 와 같은 격리 태도 — 값 하나가 화면을 접지 않는다)."""
    try:
        d = datetime.date.fromisoformat((date_str or "").strip())
    except (ValueError, AttributeError, TypeError):
        return None
    return d if start <= d < end else None


def issue_items(rows, start, end):
    """미완료 이슈의 약속(●)·마감(○) → 항목 목록.

    한 이슈가 두 항목을 낼 수 있다(약속과 마감이 다른 날). 완료는 뺀다 —
    로드맵과 같은 규칙이고, 지난 마감이 칸을 채우면 앞을 못 본다."""
    out = []
    for r in rows:
        if r["state"] == "done":
            continue
        for field in ("promised", "due"):
            d = _in_window(r.get(field) or "", start, end)
            if d is None:
                continue
            out.append({
                "kind": field, "date": d.isoformat(),
                # `short` 는 좁은 화면의 월 뷰가 내는 전부다(칸 폭 47px 실측) —
                # 번호는 그 자체로 이슈를 가리키므로 제목이 잘려 사라져도
                # "무엇의 마감인지"를 되찾을 실마리가 남는다.
                "short": f'#{r["id"]}', "num": r["id"],
                "title": f'#{r["id"]} {r["title"]}',
                "text": r["title"],
                "href": f'/issues/{r["id"]}?back=/calendar',
                "url": f'/issues/{r["id"]}/date', "field": field, "mid": "",
            })
    return out


def milestone_items(rows, start, end):
    """마일스톤 마감(◆) → 항목 목록. **막대가 아니라 마감 한 칸이다** —
    기간 막대는 이 판 밖이고, 로드맵이 그 자리다.

    `project_key` 가 없으면 못 끈다(저장 경로가 `/projects/<key>/milestone/date`
    라 프로젝트 없이는 주소가 없다 — 로드맵 `_track` 의 pkey 와 같은 이유)."""
    out = []
    for m in rows:
        d = _in_window(m.get("due") or "", start, end)
        if d is None:
            continue
        # `project.key` 는 NOT NULL 이고 `project_create` 가 빈 값을 막으므로
        # 이 빈 갈래는 **쿼리로는 도달 불가**다(합성 입력에만 있다 — 리뷰
        # Minor). 방어가 싸서 남긴다.
        key = m.get("project_key") or ""
        out.append({
            "kind": "ms", "date": d.isoformat(),
            # 마일스톤엔 번호가 없다 — 짧은 이름이 곧 라벨이다(대개 짧다).
            "short": m["label"], "title": f'{m["label"]}', "text": "",
            "num": 0, "start": (m.get("start") or ""),
            "href": f'/projects/{urllib.parse.quote(key)}' if key else "",
            "url": (f'/projects/{urllib.parse.quote(key)}/milestone/date'
                    if key else ""),
            "field": "due", "mid": str(m["id"]),
            "proj": m.get("project_name") or "",
        })
    return out


def _from_mark(m, seq):
    """`cal_source.issue_marks` 항목 → 배치판 렌더(`_ev`)가 아는 모양.

    **경과일 배지를 제목에 박는다**(spec: `3일 지남`) — 지연이 눈에 보여야
    롤오버가 방치의 도구가 되지 않는다. `seq` 는 `issue_marks` 가 낸 정렬
    안에서의 자리(핀·우선순위·손순서) — `by_day` 가 이 값을 그대로 따라가야
    "바로 할 것이 위" 규칙이 칸 안에서도 산다(#148 리뷰 Ruling 3).

    **손잡이는 앵커가 곧 `due` 일 때만 준다**(독립 리뷰 I1, 재리뷰로 확장).
    규칙은 목록이 아니라 하나다 — *이 마크가 서 있는 날짜가 드래그가 실제로
    쓰는 필드(`due`)와 같은가.* 서버 저장 경로(`issues.handle_date`)는
    `field` 로 `due`/`promised` 만 받고 `today_on`·`done_at` 은 아예 모른다
    — `cal_source.issue_marks` 는 그래도 늘 `"field": "due"` 로 마크를
    낸다. 그래서 앵커가 `due` 가 아닌 세 경우(`roll`=오늘 칸에 서지만
    앵커는 원래 `due` 나 `today_on`, `today_on` 이 있는 `due` 킨드=앵커가
    `today_on`, `done`=앵커가 `done_at`) 모두 끌면 유일하게 존재하는 서버
    경로인 `due` 로 나가 원래 마감을 되돌릴 수 없게 덮어쓴다 — 재리뷰 실측:
    완료 마크는 `done_at` 칸에서 그려지므로 끌어도 화면은 새로고침 뒤
    제자리로 돌아오는데, 그 사이 `due` 는 이미 드롭 지점 날짜로 영구히
    바뀌어 있다(제스처가 아무 일도 안 한 것처럼 보이면서 이력만 사라지는
    쪽이 눈에 띄는 실패보다 나쁘다). **spec 의 "미래로 끌면 `today_on` 을
    세운다"는 이 단계에서 구현하지 않는다** — 서버에 그 필드가 없어 잘못
    잇느니 손잡이 자체를 거둔다(제스처를 거절하는 게 잘못 저장하는 것보다
    낫다). `url` 을 비우면 `_ev` 가 `data-caldrag` 를 안 붙인다 — `href` 는
    그대로 둬 탭하면 이슈로는 열린다."""
    badge = f' {m["overdue"]}일 지남' if m["overdue"] else ""
    tail = f' (~{m["due"]})' if m["due"] and m["date"] != m["due"] else ""
    no_handle = (m["kind"] in ("roll", "done") or bool(m["today_on"]))
    return {"kind": m["kind"], "date": m["date"],
            "short": f'#{m["num"]}{badge}', "num": m["num"], "seq": seq,
            "title": f'#{m["num"]} {m["title"]}{badge}{tail}',
            "text": m["title"], "href": m["href"],
            "url": "" if no_handle else m["url"],
            "field": m["field"], "mid": ""}


TRAY_MAX = 12
# 접이 기본 노출(이슈 #240 D). 나머지(TRAY_MAX 까지)는 미리 그려 숨기고
# 「N건 더 보기」가 편다 — 상한 12 는 그대로다(잘림 문구도 그대로).
TRAY_SHOW = 6

# 월 칸 기본 높이(px). **CSS 의 `.cell{min-height}` 와 한 벌이고 정본은 여기다**
# — 아래 `_CSS` 가 `__CELL_MIN__` 자리에 이 값을 꽂는다. 사용자 요청(2026-09-02
# "달력의 높이가 더 컸으면")으로 84 → 116 이다. 월 뷰에서 마감 미지정 트레이를
# 빼며 생긴 166px 를 그리드가 되받는 자리이기도 하다.
CELL_MIN_PX = 116
# 칸 안 여백·날짜 숫자가 먹는 높이(브라우저 실측). 테두리 2 + 패딩 5(`1px 3px 4px`)
# = 7px 이 `*{box-sizing:border-box}` 때문에 min-height 안에서 빠지고, 날짜 숫자
# (`.dnum`, `.68rem`×1.4)가 15.2px 를 더 먹는다.
CELL_CHROME_PX = 7 + 15.2
# 블록 한 줄의 높이(데스크톱 19.3px·폰 17.9px — 큰 쪽으로 잡아야 안 넘친다).
BLOCK_PX = 19.3

# 칸 한 개가 그리는 **줄 수** 상한(이슈 #288, 주·일 레인까지 확장). **높이에서
# 파생시킨다** — 종전엔 84px 와 3 이 각각 박혀 있어 한쪽만 고치면 조용히 어긋나는
# 쌍이었다(칸을 키워도 상한이 3 이면 확대가 빈 자리만 키운다). 116px 면
# (116-22.2)/19.3 = 4.86 → **4줄**이 칸을 안 늘리는 최대치다.
#
# **주·일 뷰 종일 레인도 같은 값을 쓴다**(사용자 요청 2026-09-02 "월을 기준으로
# 주,일 쪽도 동일한 UI로 — 월 혼자만 달라"). 레인엔 `min-height` 같은 높이 닻이
# 없지만, 상한을 가르면 같은 화면에서 접이 규칙이 둘이 된다.
CELL_SHOW = int((CELL_MIN_PX - CELL_CHROME_PX) // BLOCK_PX)
#
# **배율(`--cz`)은 이 상한을 모른다**(독립 리뷰 Minor, 알고 남긴다) — `zoom_tools`
# 로 cz=3 을 주면 칸이 348px 인데 여전히 3줄 + 칩만 선다(실측). 확대가 내용이 아니라
# 빈 자리를 키운다. CSS 는 커스텀 속성 **값**으로 선택할 수 없어 서버 표식
# (`.more`)과 배율을 잇는 길이 없고, 배율은 화면 전체 축이라 이 판이 붙들 자리도
# 아니다. 잇겠다면 상한을 서버가 아니라 `:nth-child` 로 옮기고 배율마다 규칙을
# 하나씩 쓰는 판이 따로 필요하다.
#
# 넘치면 **N-1 줄 + 「+N건」 칩** 이다(칩도 한 줄을 먹는다) — 정확히 3줄일 때만
# 칩 없이 셋을 다 낸다. 잘라 내는 게 아니라 트레이(#240 D)와 같은 부품으로
# 미리 그린 채 숨기고, 칩을 누르면 그 칸만 제자리에서 펴진다.


def tray_items(rows):
    """'미지정' 트레이 항목 — 날짜가 **없는** 이슈다. 저장 계약은 칸에 선
    블록과 같다(절대 날짜). 다른 것은 출발값뿐이다: `date` 가 빈 문자열이라
    **어느 칸에 놓아도 값이 바뀐다**(제자리 드롭이라는 개념이 없다).

    delta 계약으로는 원리적으로 못 하는 동작이 이것이다 — 없는 값에 이동량을
    더하면 화면에 없던 날짜를 지어낸다(`issues.handle_date` 가 그래서 빈 값 +
    delta 를 거절한다). 절대 계약을 고른 값이 여기서 나온다."""
    return [{
        "kind": "due", "date": "", "short": f'#{r["id"]}', "num": r["id"],
        "title": f'#{r["id"]} {r["title"]}', "text": r["title"],
        "href": f'/issues/{r["id"]}?back=/calendar',
        "url": f'/issues/{r["id"]}/date', "field": "due", "mid": "",
    } for r in rows]


def by_day(items):
    """{ISO: [항목…]} — 칸 안 순서는 KINDS 순(◆ → ● → ↷ → ○ → ✓).

    같은 종류 안에서는 **`seq`(있으면) 순**을 지킨다 — `cal_source.issue_marks`
    가 이미 핀·우선순위·손순서로 정렬해 낸 자리를 여기서 번호/제목순으로
    다시 섞으면 "바로 할 것이 위" 라는 사용자 결정이 지워진다(#148 리뷰
    Ruling 3). `seq` 가 없는 항목(마일스톤·약속)은 기존 그대로 **번호순**으로
    떨어진다 — 번호를 문자열로 정렬하면 `#10 · #11 · #4` 가 된다(390px
    캡처에서 실측)."""
    out = {}
    for it in sorted(items, key=lambda i: (
            ORDER.index(i["kind"]),
            i["seq"] if i.get("seq") is not None else (i.get("num") or 0),
            i["title"])):
        out.setdefault(it["date"], []).append(it)
    return out


_CSS = """<style>
/* 칸이 곧 날짜다 — 이 화면엔 `translateX(-50%)` 마커가 없어 #141 의 '가로 음수
   마진' 함정을 탈 자리 자체가 없다. 그래도 겹치는 음수 마진은 쓰지 않는다:
   드롭 칸 판정이 `elementFromPoint` 라, 칸 위로 삐져나온 상자는 제 칸이 아닌
   칸을 집어 준다. */
.calwrap{overflow:visible}
.calhead,.calgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:2px}
.calhead{margin-bottom:3px}
.calhead b{font-size:.7rem;font-weight:600;color:var(--muted);text-align:center}
.calhead b.sat{color:var(--accent)}
.calhead b.sun{color:var(--danger)}
.cell{background:var(--surface);border:1px solid var(--border);border-radius:6px;
  min-height:calc(var(--cz,1)*__CELL_MIN__px);padding:1px 3px 4px;overflow:hidden}
/* 달 밖 칸(앞뒤 주) — 지우지 않고 흐린다. 없애면 그리드가 요일과 어긋난다.
   **칸 통째로 opacity 를 걸지 마라**(#760 G3-21) — 그 칸의 이슈 칩·「+N건」
   버튼까지 흐려져 대비가 AA 아래(2.7~3.3:1)로 떨어졌다. 8/31 처럼 경계 칸에도
   일감이 선다. 배경과 날짜 숫자만 흐린다(아래 `.dnum` 규칙). */
.cell.out{background:var(--surface-2)}
.cell.today{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
.cell.drop{background:var(--surface-2);border-color:var(--accent);
  box-shadow:inset 0 0 0 2px var(--accent)}
/* 날짜 숫자가 `<a>`(일 뷰 진입로)가 되면서 밑줄이 붙었다 — 이 저장소엔
   전역 anchor 리셋이 없다(모든 anchor 스타일은 클래스별 opt-in). */
.cell .dnum{display:block;font-size:.68rem;color:var(--muted);text-align:right;
  line-height:1.4;text-decoration:none}
.cell.today .dnum{color:var(--accent);font-weight:700}
.cell.sun .dnum{color:var(--danger)}
/* 머리(`.calhead b.sat`)와 칸이 같은 자를 쓴다 — 갈리면 토요일이 머리에서만
   파랗다(리뷰 Minor). */
.cell.sat .dnum{color:var(--accent)}
/* 달 밖 칸의 흐림은 날짜 숫자 하나가 진다(#760 G3-21) — 주말 색도 누른다
   (0,4,0). 오늘 표시는 달 밖이어도 그대로 둔다. */
.cell.out:not(.today) .dnum{color:var(--muted)}
.ev{display:block;font-size:.66rem;line-height:1.45;margin-top:2px;
  padding:1px 4px;border-radius:4px;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;text-decoration:none;color:var(--text);
  background:var(--surface-2);border-left:3px solid var(--muted);
  /* `touch-action:none` 은 **끄는 요소에만** — 조상(.calgrid·.cell)에 걸면
     두 손가락을 브라우저에서 뺏는다(이슈 #145 가 되돌린 자리). 빈 칸·날짜
     숫자 자리는 그대로 스크롤된다: 칸이 블록보다 높아 늘 여백이 남는다. */
  touch-action:none;-webkit-user-select:none;user-select:none;cursor:grab}
.ev-ms{border-left-color:var(--accent)}
.ev-pm{border-left-color:var(--warn)}
.ev-du{border-left-color:var(--muted)}
.ev-roll{border-left-color:var(--danger)}
.ev-done{border-left-color:var(--ok)}
/* 완료는 취소선 — `done_at` 칸에 남는다는 사실 자체가 "이미 끝났다"는
   뜻이라 눈으로 한 번에 갈려야 한다. */
.ev-done .n,.ev-done .t{text-decoration:line-through;opacity:.7}
/* 종일 일정 칩(_ev_fixed) — `.ev` 의 색·여백은 그대로 빌리되, 끌 수 없는
   링크라 grab 커서는 지운다(#148 리뷰 — 못 하는 손짓을 커서로 약속하지
   않는다). **touch-action 도 되돌린다**(#148 Task 13 라이브 게이트 실측) —
   `.ev` 의 `touch-action:none` 을 그대로 물려받으면, 끌 손잡이가 없는(=
   `data-caldrag` 가 없는) 이 칩 위에서 시작한 스와이프가 스크롤은 죽이고
   드래그는 시작하지도 않는 죽은 자리가 된다. 이 칩은 끄는 대상이 아니므로
   원래 기본값(auto)으로 돌려준다. */
.ev.ev-fix{cursor:pointer;touch-action:auto}
.ev.dragging{opacity:.3}
/* 끄는 동안엔 FAB 를 치운다 — 오른쪽 아래 모서리 칸을 통째로 덮는다(390px
   실측: 마지막 주 일요일 칸에 놓으면 `elementFromPoint` 가 FAB 를 집어
   드롭이 조용히 취소됐다). 하단 탭은 못 치운다(자동 스크롤 띠의 기준이다).
   숨기는 건 드래그 중뿐이라 평소 자리는 그대로다. */
body.caldragging .fab,body.caldragging .fabscrim{display:none}
/* 끄는 동안 손가락을 따라오는 사본. **pointer-events:none 이 계약이다** —
   이게 빠지면 `elementFromPoint` 가 늘 사본을 집어 드롭 칸이 안 잡힌다. */
.calghost{position:fixed;pointer-events:none;z-index:98;opacity:.92;
  box-shadow:0 3px 10px rgba(0,0,0,.3);background:var(--surface)}
/* 목표 날짜 칩 — 뷰포트에 띄운다(/plan·/roadmap 과 같은 부품). */
.dragtip{position:fixed;transform:translateX(-50%);pointer-events:none;
  background:var(--accent);color:var(--accent-ink);font-size:.68rem;
  padding:2px 7px;border-radius:4px;white-space:nowrap;z-index:99;
  box-shadow:0 2px 6px rgba(0,0,0,.25)}
.ev .g{font-style:normal}
.ev .n{font-weight:600;margin-left:3px}
/* 제목은 한 줄 + 말줄임(이슈 #240 E3-3, #189 8항) — 잘림은 블록(`.ev`)의
   `overflow:hidden;text-overflow:ellipsis` 가 받고, 여기의 `nowrap` 은 `.ev` 가
   언젠가 줄바꿈으로 열려도 제목만은 줄을 안 늘리게 못 박는 자리다.
   전문은 `title` 이 낸다(`_ev` 의 tip). 트레이 칩(`.caltray .ev .t`)도 같은 규칙
   위에 `display:inline` 만 얹는다. inline-block 으로 바꾸지 마라 — 번호 뒤 남는
   폭이 아니라 칸 폭 100% 를 받아 말줄임 없이 잘린다. */
.ev .t{font-weight:400;margin-left:3px;white-space:nowrap}
/* 폰의 월 칸은 47px 다(390px 실측) — 제목을 그대로 두면 모든 블록이 '#…' 로
   잘려 **무엇의 마감인지 한 글자도 안 남는다**. 좁은 화면에선 번호(마일스톤은
   라벨)만 내고 제목은 접는다: 전문은 title 과 탭(열기)이 낸다. 주 뷰는 칸이
   일곱뿐이라 그대로 다 낸다. */
@media (max-width:560px){
  .calgrid.month .ev .t{display:none}   /* 트레이는 `.calgrid` 밖이라 안 접힌다 */
  /* 남은 폭이 38px 뿐이라(47px 칸 − 여백·왼쪽 띠) 자간·여백을 조인다 —
     조이기 전엔 마일스톤 라벨이 통째로 '◆ …' 였다. */
  .calgrid.month .ev{font-size:.6rem;padding:1px 2px;letter-spacing:-.03em}
  .calgrid.month .ev .n{margin-left:2px}
  /* 칩도 블록과 같은 자를 쓴다 — **눈으로 한 줄처럼 보이게 하는 규칙이지
     높이를 지키는 규칙이 아니다**(독립 리뷰 Minor, 실측): 이 규칙만 빼면 칩이
     15.9 → 17.3px 로 커져도 칸은 84px 그대로다(여유 3.9px 안이다). 칸이 실제로
     자라기 시작하는 지점은 1.2rem(117.7px) 쯤이다. */
  .calgrid.month .evmore{font-size:.6rem;padding:1px 2px;letter-spacing:-.03em}
}
/* 칸 안 줄 상한(이슈 #288) — 월 칸은 CELL_SHOW 줄까지만 **보인다**. 넘친
   블록은 트레이(#240 D)와 **같은 부품**으로 미리 그린 채 `.more` 로 숨기고,
   「+N건」 칩(`.evmore`)이 그 칸에만 `all` 을 붙여 제자리에서 편다 — 서버
   왕복도 재렌더도 없다. 상한을 안 두면 이벤트가 몰린 하루가 그 **줄의 일곱
   칸을 전부** 늘려(그리드 행 높이는 행 안에서 같다) 문서가 통째로 길어진다.
   **자르지 않고 숨기는 이유**가 둘 더 있다: ① 숨긴 블록도 같은
   `data-caldrag` 손잡이를 그대로 가져 한 번 펴면 드래그 계약에 구멍이 없다
   ② 라이브 게이트(`calendar-width.mjs`)가 `.calmain .ev` 수를 **데이터
   지문**으로 쓰므로, 렌더 수를 줄이면 높이 A/B 가 지문 불일치로 통째로
   건너뛴다(= 이 판의 이득을 재는 자가 사라진다).
   숨김은 **바깥 요소**에 건다 — 완료/재개 토글이 붙은 블록은 바깥이
   `.evwrap` 이라 `.ev` 만 숨기면 토글 버튼만 남아 떠 있다. */
.calgrid.month .ev.more,.calgrid.month .evwrap.more{display:none}
.calgrid.month .cell.all .ev.more{display:block}
.calgrid.month .cell.all .evwrap.more{display:flex}
/* **칩은 펴진 뒤에도 남는다 — 그게 되접는 손잡이다**(독립 리뷰 I3). 트레이
   「N건 더 보기」는 한 방향이지만 그 카드엔 `details>summary` 라는 별도 손잡이가
   있어 다시 접힌다. 칸엔 그 짝이 없으므로 칩을 지우면 **펼친 상태가 새로고침
   전까지 고정**되고, 펼친 칸은 그 줄의 나머지 여섯 칸까지 함께 키운다(실측
   84 → 157.41px, 2건짜리 이웃 칸도 157.41px) — 이 판이 없앤 「한 날이 한 주를
   민다」가 되돌릴 수 없는 형태로 돌아온다. 라벨만 갈아 끼운다. */
.calgrid.month .evmore .mc{display:none}
.calgrid.month .cell.all .evmore .mo{display:none}
.calgrid.month .cell.all .evmore .mc{display:inline}
/* 칩은 `.ev` 가 **아니다**(클래스 토큰을 안 나눠 쓴다) — 나눠 쓰면 위의 지문과
   `_JS` 의 블록 셈이 칩까지 세고, `(pointer:coarse)` 44px 블록도 `.btn`/`.chip`
   만 잡으므로 여기 얹으면 칸이 도로 자란다. 블록과 같은 높이·여백만 빌린다. */
.evmore{display:block;width:100%;margin-top:2px;padding:1px 4px;border:0;
  border-radius:4px;background:var(--surface-2);color:var(--muted);
  font-family:inherit;font-size:.66rem;line-height:1.45;text-align:left;
  cursor:pointer}
.evmore:hover{color:var(--text)}
.calgrid.week .cell{min-height:calc(var(--cz,1)*260px)}
.caltray .trayrow{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}
/* 트레이 항목은 칸 안 블록과 **같은 부품**이다(같은 하네스가 집는다) — 폭만
   내용에 맞춘다. 월 칸처럼 제목을 `display:none` 으로 접지는 않는다(무엇을 올릴지
   고르는 자리다) — 대신 좁은 화면에선 `max-width:46%` 에 걸려 **말줄임이 받는다**
   (폰 390 에서 상한 159px. 이슈 #172 로 트랙이 제 폭을 찾기 전엔 211px 였는데,
   그 폭은 화면 밖이라 아무도 안 읽던 자리다). 전문은 `title` 과 탭(열기)이 낸다. */
/* **두 번째 겹**(이슈 #172 리뷰 I4). 트랙을 `minmax(0,1fr)` 로 연 것이 1겹이고,
   이건 항목 쪽에서 같은 길을 한 번 더 막는다 — 그리드 항목의 자동 최소값을 0 으로
   내려 이 카드가 트랙을 못 밀게 한다(`cal_grid` 의 `.alllane>div{min-width:0}` 이
   같은 처방의 선례이고, 그 주석이 "둘 중 하나만 남기지 마라"를 못 박았다).
   **지금 레이아웃에 영향은 0 이다**: 트랙 하한이 모든 폭에서 고정 0 이다
   (#240 D 로 트레이가 `grid-column:1/-1` 행이 되어 고정 `20rem` 트랙은 없다).
   **다만 이 줄은 트레이 경로만 막는다** — 형제가 하나 더 붙거나 본판이 안 접히는
   자식을 얻으면 다시 트랙이 밀린다. 트랙 선언이 정본인 이유가 그것이다.
   **그리고 이 겹은 라이브 게이트의 눈을 가린다**(실측): 이 줄을 둔 채 트랙만
   `1fr` 로 되돌리면 폰 390 넘침이 **0 그대로**라 브라우저 게이트가 초록이다.
   그래서 트랙 선언을 붙드는 자는 `tests/test_calendar_page.py` 의 문자열 그물
   하나뿐이다 — **그 그물을 지우면 이 판의 수리가 무증거가 된다.** */
/* `grid-column:1/-1` — 트레이는 열이 아니라 그리드 아래 전폭 **행**이다(#240 D,
   아래 `.calshell` 주석). */
.caltray{min-width:0;grid-column:1/-1}
.caltray .ev{display:inline-block;max-width:46%;margin-top:0;
  background:var(--warn-bg);border-left-color:var(--warn)}
.caltray .ev .t{display:inline}
/* 접이(이슈 #240 D). 칩은 TRAY_SHOW(6)건만 보이고 나머지는 **미리 그린 채**
   `.more` 로 숨긴다 — 「N건 더 보기」는 클래스 하나를 옮길 뿐이라 서버 왕복도
   재렌더도 없다. 스크롤 컨테이너를 만들지 않는다: `_JS.edge()` 는 window
   스크롤만 알아 축이 하나 더 생기면 자동 스크롤이 그 상자를 못 굴린다.
   `hidden` 속성이 아닌 이유 — UA 의 `[hidden]{display:none}` 은 위
   `.caltray .ev{display:inline-block}` 에 진다. */
.caltray .ev.more{display:none}
.caltray .trayrow.all .ev.more{display:inline-block}
.caltray .trayrow.all+.trayfoot [data-tray-more]{display:none}
/* 바닥 줄(펼치기 + 잘림 문구) — `.btn`(40px) 이 아니라 칩 높이의 작은 버튼이다.
   이 카드가 있는 이유가 화면 높이라 큰 버튼은 접이가 번 것을 도로 먹는다. */
.caltray .trayfoot{display:flex;gap:8px;align-items:center;flex-wrap:wrap;
  margin-top:5px}
.caltray [data-tray-more]{font:inherit;font-size:12px;padding:2px 9px;
  border:1px solid var(--border);border-radius:6px;background:var(--surface-2);
  color:var(--text);cursor:pointer;line-height:1.3}
.caltray>summary .pill{margin-left:6px}
/* 드롭 타깃 표시 — 칸의 `.cell.drop` 과 같은 문법(카드 전체가 타깃이다). 마감
   있는 블록을 여기로 끌어 내리면 마감이 빠진다(서버 `clear=1`). */
.caltray .trayrow{min-height:28px}
.caltray.drop{outline:2px dashed var(--warn);background:var(--warn-bg)}
.evtog .tg.un:hover{color:var(--warn)}
/* 조작 줄(이슈 #2308 판 3 판단 10·18, 시안 `A/index.html#cal`) — **채운 단추 0**. 역할마다 꼴이 다르다:
   앞·뒤·오늘·칸 크기 = 테두리 단추(`.ob`, 아이콘만이면 `.ib`), 보기 = 나눔 단추(`.cseg`, 고른 칸 `--sel-bg`),
   업무·개인·이슈·완료 = 거르기 칩(`.fc`, 켜짐 = `check` + `--sel-bg`). 옛 줄은 단추 10개가 모두 꽉 찬 강조색이라
   무엇이 켜졌는지 갈리지 않았다(실측 채운 단추 10). 마우스 32px · 손가락 44px(`(pointer:coarse)`) — `.btn`·`.chip` 이
   아니라 셸의 coarse 44px 블록이 안 잡으므로 여기서 준다. 색은 의미 토큰만. */
.calnav .ctool{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center}
.calnav .grp{display:inline-flex;gap:4px;align-items:center}
/* 범위 제목은 줄지 않는다(`flex:1 0 auto`) — 폰 390 에서 앞·오늘·뒤와 제목이 한 줄을 채우면 보기·칸 크기가 다음 줄로 감긴다.
   줄게 두면(옛 `min-width:0`) 「2026.12.04 (금)」이 「2026.1」로 잘렸다(판 3 사본 실측). */
.calnav .crange{flex:1 0 auto;font-size:16px;font-weight:600;white-space:nowrap}
.calnav .ob{display:inline-flex;align-items:center;justify-content:center;gap:4px;min-height:32px;min-width:32px;
  padding:0 12px;border:1px solid var(--control-border);border-radius:8px;background:var(--surface);
  color:var(--text);font-size:14px;font-weight:600;line-height:1;text-decoration:none;cursor:pointer}
.calnav .ob.ib{width:32px;padding:0}
.calnav .ob .msr{font-size:20px;line-height:1}
.calnav .ob.dead{color:var(--muted);border-color:var(--border)}
@media (hover:hover){.calnav .ob:hover,.calnav .cseg a:hover,.calnav .fc:hover{background:var(--surface-2)}}
.calnav .cseg{display:inline-flex;flex:none;border:1px solid var(--control-border);border-radius:8px;overflow:hidden}
.calnav .cseg a{display:inline-flex;align-items:center;justify-content:center;min-height:30px;min-width:40px;
  padding:0 12px;border-left:1px solid var(--control-border);background:var(--surface);color:var(--text);
  font-size:14px;text-decoration:none}
.calnav .cseg a:first-child{border-left:0}
.calnav .cseg a.on{background:var(--sel-bg);font-weight:600}
.calnav .ztools{display:inline-flex;gap:4px;align-items:center}
.calnav .zlab{margin-right:4px;font-size:12px;color:var(--muted);white-space:nowrap}
.calnav .fchips{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}
.calnav .fc{display:inline-flex;align-items:center;gap:4px;min-height:32px;padding:0 12px;
  border:1px solid var(--control-border);border-radius:999px;background:var(--surface);color:var(--text);
  font-size:13px;font-weight:600;text-decoration:none;white-space:nowrap}
.calnav .fc.on{background:var(--sel-bg);border-color:var(--accent)}
.calnav .fc .msr{font-size:16px;line-height:1}
.calnav .ctail{font-size:12px;color:var(--muted)}
@media (pointer:coarse){
  .calnav .ob,.calnav .fc{min-height:44px;min-width:44px}
  .calnav .ob.ib{width:44px}
  .calnav .cseg a{min-height:44px;min-width:44px}
}
/* 완료/재개 토글(이슈 #189 8항) — 블록(<a>) 옆 형제 폼. 래퍼가 flex 한 줄을
   만들고 블록이 남는 폭을 다 가진다(min-width:0 이 말줄임을 지킨다). */
.evwrap{display:flex;gap:2px;margin-top:2px;align-items:stretch}
.evwrap .ev{flex:1 1 0;min-width:0;margin-top:0}
.evtog{display:flex}
.evtog .tg{border:0;border-radius:4px;background:var(--surface-2);
  color:var(--muted);font-size:.6rem;padding:0 3px;cursor:pointer;
  font-family:inherit;line-height:1}
.evtog .tg:hover{color:var(--ok)}
/* 폰 월 칸은 47px(실측) — 토글까지 서면 번호가 설 자리가 없다. 완료 전이는
   블록을 열어 상세에서 한다(제스처를 줄이는 게 아니라 자리를 지키는 선택).
   **손가락이면 폭과 무관하게 같은 판정**이다(이슈 #285): 숨김 기준이 폭뿐일
   때 768px+coarse 태블릿에서 토글 50개가 15×17px 로 섰다 — E3-12 가 세운
   44px 하한(`ui.CSS` 의 `(pointer:coarse)` 블록) 밖이다. 칸 안에서 44px 로
   키우는 갈래는 이벤트 블록마다 44px 이라 월 칸 높이가 통째로 불어나 못
   쓴다(주·일 레인의 칸은 260px 급이라 키울 자리가 있지만, 선택자를 뷰마다
   가르면 같은 부품이 뷰에 따라 다르게 동작한다 — 44px 하한 하나로 족하다).
   그래서 '키운다'가 아니라 '숨긴다' — 터치 기기의 마감 해제·완료 경로는
   폰과 같이 트레이 드롭과 블록 상세다. **단 트레이 드롭은 조건부다**: 미지정
   이슈가 0건이면 `_tray_card` 가 카드를 아예 안 그려 드롭 타깃이 없고, 그때
   남는 길은 블록 탭 → 이슈 상세 → 마감 비우고 저장뿐이다(독립 리뷰 I-1).
   '미지정 0건' 은 드문 상태가 아니라 목표 상태라 이 문장을 지우지 마라. */
@media (max-width:560px),(pointer:coarse){.evwrap .evtog{display:none}}
/* 범례(판단 11) — MSR 아이콘 다섯과 손짓 안내. 폰 「일」 보기(행 목록)에선 끌기 안내 대신 판 안내를 보인다. */
.calkey{margin:8px 0 0;font-size:12px;color:var(--muted)}
.calkey span{display:inline-flex;align-items:center;gap:2px;margin-right:12px;white-space:nowrap}
.calkey .msr{font-size:16px;line-height:1}
.calkey .khint-p{display:none}
/* 칸 안 블록·트레이 칩의 종류 표지(아이콘) — 블록 글자(.66rem)에 맞춘다 */
.ev .g .msr{font-size:1.15em;line-height:1;vertical-align:-.2em}
.evtog .tg .msr{font-size:1.3em;line-height:1}
/* 폰 「일」 보기(판단 12) — 그날 항목을 두 줄 행(행 → 판 공용 부품 `.rp-2`)으로 보이고, 날짜 옮기기는 판(폰 시트)에서 날짜를
   고른다(끌기 아님). 행 목록은 늘 그려 두고 폰 판정(`web/sheet.js`·rowpanel 과 같은 질의)일 때만 보인다 — 그때 시간 격자와
   트레이 카드는 숨는다. 데스크톱·좁은 마우스 창은 종전 격자 그대로다. 칸 크기 무리는 행 목록에 뜻이 없어 숨는다. */
.calrows{display:none}
.calrows .calrows-h{margin:16px 0 4px;font-size:14px;font-weight:600}
.calrows .calrows-h:first-child{margin-top:0}
.calrows .meta{margin:8px 0 0}
.caldate{display:flex;flex-direction:column;gap:8px;margin:0}
.caldate label{display:flex;align-items:center;gap:8px;font-size:14px;margin:0}
.caldate input[type=date]{flex:1;min-width:0;min-height:40px;margin:0}
@media (max-width:1179px) and (pointer:coarse){
  .calday .calrows{display:block}
  .calday .cal .calmain,.calday .cal .caltray{display:none}
  .calnav[data-v=day] .ztools{display:none}
  .calnav[data-v=day] .calkey .khint{display:none}
  .calnav[data-v=day] .calkey .khint-p{display:inline-flex}
  .caldate input[type=date]{min-height:44px}
}
/* 이슈 #354 Task 10 — `_head_card` 밖에 둔다(카드 안에 줄을 더하면 그 카드의
   높이 예산이 자란다, 위 "머리 카드는 세 묶음" 참고). `.calkey` 와 같은
   자·색이라 눈에는 그 카드의 연장처럼 보이되 실제로는 별도 한 줄이다. */
.calsee{margin:2px 0 8px;font-size:.72rem;color:var(--muted)}
.calsee a{color:var(--accent)}
/* 반응형 2단(spec §반응형 규약, #240 D 가 3단→2단) — ≥1600px 2열(미니 달력·본판)
   · <1600px 1열(미니는 숨는다). 트레이는 어느 폭에서든 그리드 아래 행이다.
   2열 문턱은 1100 이었다(이슈 #167 가 올렸다 — 아래 `.calshell` 주석이 그 근거의
   정본이다). `touch-action:none` 은 끄는
   요소에만 걸린다(CALDRAG_JS) — 조상 상자에 걸면 두 손가락을 브라우저에서
   뺏는다(#145 실측). 핀치는 되살리지 않는다. */
/* 트랙은 **`minmax(0,…)`** 로 연다 — `1fr` 은 `minmax(auto,1fr)` 이라 트랙의
   최소값이 *칸 안 내용의 min-content* 다. 그러면 트레이 칩(`.caltray .ev` 는
   `white-space:nowrap`)의 제목 한 줄 폭이 그대로 트랙 하한이 되고, 같은 트랙에
   선 `.calmain` 이 거기까지 **늘어난다**(stretch). 이슈 #172 실측(폰 390): `.calshell`
   370 인데 `.calmain`·`.caltray` 가 나란히 484 였다. **두 값이 같다는 것만으로는
   어느 쪽이 밀었는지 못 가른다** — 어느 쪽이 밀었든 나머지가 stretch 로 따라오니
   그 사실이 말하는 건 '트랙이 484' 까지다. 미는 쪽이 트레이라는 증거는 따로 둘:
   ① `.calmain{min-width:0}` 이 무효였다(본판이 유일한 밀개였다면 그 레버로
   닫혔어야 한다) ② `cal_grid.CSS` 를 싣지도 않는 월 뷰에서도 같은 484. `.caltray .ev{min-width:0}` 도 안 듣는다:
   flex 항목의 **min-content 기여**는 자동 최소값과 달리 `min-width` 로 0 이
   되지 않는다. 칩의 `max-width:46%` 도 못 막는다 — 내재 크기(intrinsic sizing)
   계산에선 퍼센트가 `none` 으로 취급돼 트랙을 정한 **뒤에야** 값이 생긴다.
   트랙 하한을 0 으로 열면 그 순환이 끊겨 46% 가 제 자리(=가용 폭의 46%)를
   가리키고, 넘치던 제목은 칩의 `text-overflow:ellipsis` 가 받는다. */
.calshell{display:grid;grid-template-columns:minmax(0,1fr);gap:.6rem}
.calmini{display:none}
.minihead,.minigrid{display:grid;grid-template-columns:repeat(7,1fr);
  text-align:center;font-size:.7rem}
.minigrid a{padding:.15rem 0;color:var(--text);text-decoration:none;
  border-radius:.2rem}
.minigrid a.out{color:var(--muted)}
.minigrid a.today{background:var(--accent);color:var(--accent-ink)}
/* 트레이는 **열이 아니라 행이다**(이슈 #240 D). 우측 20rem 열이던 동안 700px+
   에서 본판이 그만큼 좁았고, 폰(1열)에선 12건 칩이 그리드 아래 199px 를 차지했다
   (evidence/2026-09-02-cal-tray/baseline.md). 지금은 그리드 아래 전폭 접이 카드
   — 열을 안 차지하니 `:not(:has(.caltray))` 로 빈 열을 되접던 규칙도 필요 없다.
   700~1600 구간의 `.calshell` 은 기본(1열)과 같아 미디어 규칙을 두지 않는다.
   선언 자체는 위 `.caltray{min-width:0;grid-column:1/-1}` 에 있다. */
/* 3열(미니달력+그리드+트레이)은 **1600px 부터**다. 미디어 쿼리는 뷰포트를 보고
   켜지는데 이 상자는 뷰포트가 아니라 본문 칼럼 안에 산다 — 그 둘이 어긋나면
   미니달력 224 + 트레이 320 을 떼고 남는 폭으로 7칸을 나누느라 하루 칸이
   글자를 못 담는다. 문턱이 1100 이던 동안 1920 화면의 하루 칸이 **24px** 였다
   (칼럼이 820px 에 묶여 있었다 — 이슈 #167 실측).
   1600 을 고른 근거는 **하루 칸 폭 실측**이다(레일 판, 1920 세로): 1600 에서
   본문 칼럼이 1284px 라 3열을 떼고도 칸이 98px 로 남고, 그 아래는 2열이 더
   넓다(1440 에서 3열 78px vs 2열 111px). 문턱 숫자가 ui.CSS 의 1600 단과 같은
   건 **우연이 아니라 같은 폭 구간을 쓰는 것뿐**이고, `--colcap` 이 원인은
   아니다 — 이 화면의 `--colcap` 은 `body:has(.calwrap)` 때문에 1680 이라
   1284px 에는 아예 안 문다(칼럼은 `1600 − 레일252 − 여백32×2` 산술 결과다).
   ui.CSS 의 1600 단 `--colcap` 을 고쳐도 이 문턱은 따라오지 않는다. */
@media (min-width:1600px){.calshell{grid-template-columns:14rem minmax(0,1fr)}
  .calmini{display:block}}
/* 아래쪽 띠엔 하단 탭 높이를 더한다 — 안 더하면 칸을 덮어 드롭이 조용히
   취소된다(#149 가 FAB 로 같은 자리를 이미 한 번 닫았다).
   1180px+ 는 하단 탭이 없어(ui.CSS 레일 판) 그 자리가 죽은 여백 51px 이 된다
   — 되돌린다. `body{padding-bottom}` 을 되돌리면서 여기만 빠졌던 자리다. */
.timegrid{padding-bottom:calc(3.2rem + env(safe-area-inset-bottom,0px))}
@media (min-width:1180px){.timegrid{padding-bottom:12px}}
</style>"""
# 칸 높이는 상수가 정본이다(`CELL_MIN_PX`) — 상한 `CELL_SHOW` 가 그 값에서
# 파생되므로 CSS 에 숫자를 따로 박으면 둘이 조용히 어긋난다.
_CSS = _CSS.replace("__CELL_MIN__", str(CELL_MIN_PX))


# 드래그 하네스. `ui.TRACKDRAG_JS`(delta)·`plan._JS`(트랙 좌표→날짜)와 **다른
# 속성 이름**(`data-caldrag`)을 쓴다 — 두 JS 모두 모든 페이지에 실리고 각자
# `[data-drag]`·`.hnd[data-plan]` 로 자기 것을 찾으므로, 이름이 겹치면 한 번의
# 누름을 두 하네스가 함께 집는다.
#
# 이 화면의 저장 계약은 **드롭한 칸**이다. 좌표에서 날짜를 뽑는 산술이 없고
# (`/plan` 의 `dayAt`), 이동량을 세는 자도 없다(`ui.TRACKDRAG_JS` 의 delta).
# 그래서 줌 배율·스크롤 위치·창 폭 중 무엇이 바뀌어도 저장값이 안 흔들린다.
_JS = """
(function(){
  if(!document.querySelector('[data-caldrag]'))return;
  var g=null,THRESH=6,SEQ=0;
  function cellAt(x,y){
    var el=document.elementFromPoint(x,y);
    return el?el.closest('[data-cell]'):null;
  }
  /* 트레이 드롭 타깃(이슈 #240 D) — **마감 있는 이슈 블록(field=due)만** 여기
     놓을 수 있다. 트레이 칩(출발값 '')을 제자리에 놓는 것과 약속(●)은 타깃이
     아니고, **마일스톤(◆, data-mid)도 아니다** — field=due·data-date 를 갖지만
     data-url 이 프로젝트 마일스톤 저장 경로라 clear=1 을 모른다(400 → alert +
     reload, 독립 리뷰 Important 3). 셋 다 강조도 안 하고 드롭도 아무것도 안
     보낸다. */
  function trayAt(x,y){
    if(!g||!g.date0||g.el.dataset.field!=='due'||g.el.dataset.mid)return null;
    var el=document.elementFromPoint(x,y);
    return el?el.closest('[data-tray-drop]'):null;
  }
  document.addEventListener('pointerdown',function(e){
    if(g||e.button||e.isPrimary===false)return;
    var el=e.target.closest('[data-caldrag]');
    if(!el||!el.dataset.url)return;
    var cal=el.closest('.cal');
    if(!cal)return;
    /* **여기서 preventDefault 를 부르지 않는다** — 문턱(6px) 아래면 이 누름은
       드래그가 아니라 탭이고, 칸이 좁아 제목을 다 못 내는 화면에서 탭은
       "열기"여야 한다. 기본 동작은 드래그로 승격될 때만 뺏는다. */
    g={el:el,cal:cal,pid:e.pointerId,x0:e.clientX,y0:e.clientY,
       date0:el.dataset.date,live:false,ghost:null,tip:null,cell:null};
  });
  function begin(){
    var el=g.el,r=el.getBoundingClientRect();
    var ghost=el.cloneNode(true);
    ghost.removeAttribute('href');
    ghost.className=el.className+' calghost';
    ghost.style.width=r.width+'px';
    document.body.appendChild(ghost);
    var tip=document.createElement('i');
    tip.className='dragtip';
    document.body.appendChild(tip);
    g.ghost=ghost;g.tip=tip;g.dx=g.x0-r.left;g.dy=g.y0-r.top;g.live=true;
    g.seq=++SEQ;
    el.classList.add('dragging');
    document.body.classList.add('caldragging');
    /* 트레이가 접혀 있으면 드롭 타깃(.trayrow)이 없다 — 드래그가 시작되면 펴
       두고 끝나도 되돌리지 않는다(사용자가 결과를 봐야 한다). */
    var d=g.cal.querySelector('details.caltray');
    if(d&&!d.open)d.open=true;
    /* capture 는 끄는 요소가 아니라 **안정 노드**(.cal)에 건다 — 요소가
       사라져도 잡은 포인터가 살아 있다(REORDER_JS 주석이 정본). */
    try{g.cal.setPointerCapture(g.pid)}catch(_){}
    (function(seq){requestAnimationFrame(function(){edge(seq)})})(g.seq);
  }
  function aim(x,y){
    g.ghost.style.left=(x-g.dx)+'px';
    g.ghost.style.top=(y-g.dy)+'px';
    var c=cellAt(x,y)||trayAt(x,y);
    if(c!==g.cell){
      if(g.cell)g.cell.classList.remove('drop');
      g.cell=c;
      if(c)c.classList.add('drop');
    }
    g.tip.textContent=(g.cell?(g.cell.dataset.cell||'마감 빼기')
      :(g.date0||'날짜 없음'));
    g.tip.style.left=Math.min(Math.max(x,52),innerWidth-52)+'px';
    g.tip.style.top=Math.max(y-34,4)+'px';
  }
  function move(e){g.x=e.clientX;g.y=e.clientY;aim(g.x,g.y)}
  /* 가장자리 자동 스크롤 — **없으면 화면 밖 주로는 못 옮긴다.** 블록에
     `touch-action:none` 이 걸려 있어 끄는 동안 페이지가 스스로 안 굴러가는데,
     폰에서 월 그리드는 한 화면에 안 들어간다(390x700 실측: 첫 주에서 마지막
     주로 옮기는 길이 통째로 없었다 — 라이브 게이트가 잡은 결함이다).
     `REORDER_JS` 가 목록에서 하는 일과 같은 자리다.
     스크롤한 뒤 **좌표가 그대로여도 칸을 다시 집는다** — 안 그러면 화면만
     흐르고 목표 칸은 처음 자리에 멈춘 채 남는다. */
  /* `seq` 는 **드래그 세대**다. 드롭 직후 16ms 안에 다음 드래그가 시작되면
     이미 큐에 들어간 프레임이 새 드래그를 자기 것으로 보고 계속 돌아, 루프가
     둘이 되어 스크롤 속도가 배로 뛴다. 상태(g)만으로는 못 가른다. */
  function edge(seq){
    if(!g||!g.live||g.seq!==seq)return;
    /* 아래쪽 띠는 **하단 탭 높이만큼 더 두껍다.** 탭은 fixed 라 그 위에서 손을
       떼면 `elementFromPoint` 가 탭을 집어 드롭이 취소된다 — 띠가 탭 밑에만
       있으면 "스크롤은 도는데 저장이 안 되는" 자리가 생긴다(390x700 실측:
       띠 64px 은 통째로 탭 뒤였다). 탭을 재서 그만큼 위로 올린다. */
    var n=document.querySelector('nav');
    var nh=n?n.getBoundingClientRect().height:0;
    var m=64,mb=m+nh,dy=0;
    if(g.y<m)dy=-Math.max(6,(m-g.y)/3);
    else if(g.y>innerHeight-mb)dy=Math.max(6,(g.y-(innerHeight-mb))/3);
    if(dy){scrollBy(0,dy);aim(g.x,g.y)}
    requestAnimationFrame(function(){edge(seq)});
  }
  document.addEventListener('pointermove',function(e){
    if(!g||e.pointerId!==g.pid)return;
    if(!g.live){
      if(Math.abs(e.clientX-g.x0)<THRESH&&Math.abs(e.clientY-g.y0)<THRESH)return;
      begin();
    }
    move(e);
    e.preventDefault();
  });
  function cleanup(s){
    s.el.classList.remove('dragging');
    document.body.classList.remove('caldragging');
    if(s.ghost)s.ghost.remove();
    if(s.tip)s.tip.remove();
    if(s.cell)s.cell.classList.remove('drop');
  }
  function drop(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    if(!s.live)return;              /* 문턱 아래 — 탭이다. 링크로 흘려보낸다 */
    var to=s.cell?s.cell.dataset.cell:'';
    cleanup(s);
    /* 드래그였던 누름 뒤엔 click 이 따라온다 — 한 번만 삼킨다. 안 삼키면
       저장하자마자 이슈 상세로 튀어 결과를 못 본다. */
    /* 실측(2026-08-21)상 두 레인 모두 곧바로 click 이 따라와 스스로 소진됐다.
       그래도 **시한을 둔다** — click 이 안 오는 경로가 하나라도 있으면 이
       리스너가 남아 한참 뒤의 *멀쩡한* 탭 하나를 조용히 먹는다. 그 증상은
       "가끔 안 눌린다"로 보여서 원인에 도달할 길이 없다. */
    /* **끌던 블록 위의 클릭만** 삼킨다(리뷰 Minor) — 넓게 걸면 취소 드래그
       직후 700ms 안의 *무관한* 탭 하나가 먹힌다(실측: 120ms 후 handled=0).
       위험한 경우는 원래 링크가 그대로 열리는 것뿐이라 이 범위면 충분하다. */
    var kill=function(ev){
      if(!s.el.contains(ev.target))return;
      ev.preventDefault();ev.stopPropagation();done()};
    var done=function(){clearTimeout(tid);
      window.removeEventListener('click',kill,true)};
    var tid=setTimeout(done,700);
    window.addEventListener('click',kill,true);
    var b='token='+encodeURIComponent(s.cal.dataset.token)
      +'&field='+encodeURIComponent(s.el.dataset.field);
    /* 트레이에 놓았다(#240 D) — **마감 해제**. `trayAt` 이 이미 출발값 있는
       이슈 due 블록만 타깃으로 집었으므로(마일스톤 제외) 여기선 그 사실만
       다시 확인한다. 같은 `data-url` 에 절대 날짜 대신 `clear=1` 을 보낸다. */
    if(s.cell&&s.cell.hasAttribute('data-tray-drop')){
      if(!s.date0||s.el.dataset.field!=='due'||s.el.dataset.mid)return;
      save(s.el.dataset.url,b+'&clear=1');
      return;
    }
    if(!to||to===s.date0)return;    /* 제자리 — 저장도 reload 도 안 한다 */
    b+='&date='+encodeURIComponent(to);
    if(s.el.dataset.mid)b+='&mid='+encodeURIComponent(s.el.dataset.mid);
    save(s.el.dataset.url,b);
  }
  function save(url,b){
    fetch(url,{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},body:b
    }).then(function(r){
      return r.text().then(function(t){
        if(!r.ok||t.trim()!=='ok')throw new Error(
          (t||'').replace(/<[^>]*>/g,' ').replace(/\\s+/g,' ').trim()
            .slice(0,120)||r.status);
      });
    }).then(function(){location.reload()})
    .catch(function(err){
      alert('날짜를 저장하지 못했다 — 서버 값으로 되돌린다: '+err.message);
      location.reload();
    });
  }
  /* **취소는 저장이 아니다**(독립 리뷰 C1). `pointercancel` 을 `drop` 에 묶으면
     사용자가 손을 뗀 적이 없는데 마지막으로 집힌 칸이 저장된다 — 트레이 칩은
     원래 날짜가 **없던** 이슈라 취소 한 번이 없던 마감을 만들어 낸다(실측:
     칩 + pointercancel → POST date=2026-08-24). 이 판이 지불한 실측("지나가던
     중간 칸에 날짜가 박혔다")의 원인이 바로 이 경로였고, `draggable="false"`
     는 그 **트리거 하나**만 닫았다. 남은 트리거(OS 제스처·브라우저 인계·기기
     회전·전화 수신)는 `draggable` 과 무관하다. */
  function cancel(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    if(s.live)cleanup(s);
  }
  window.addEventListener('pointerup',drop);
  window.addEventListener('pointercancel',cancel);
  /* 포인터를 뺏겼는데 up/cancel 이 영영 안 오는 경로의 종료 신호(리뷰 Minor).
     **우리가 잡은 노드(.cal)에서 잃은 것만** 종료로 친다 — 터치엔 암묵 캡처가
     있어 `setPointerCapture(.cal)` 로 옮기는 순간 *원래 타깃*에서
     `lostpointercapture` 가 발화해 window 까지 올라온다. 걸러내지 않으면 그게
     **드래그 시작 신호가 되어 폰 저장이 통째로 죽는다**(2026-08-21 실측: 폰
     레인 8건이 한꺼번에 빨개졌다. 데스크톱 마우스엔 암묵 캡처가 없어 초록이라
     라이브 두 레인이 없으면 못 본다). 정상 종료에선 pointerup 이 먼저 와
     g 가 이미 비어 있으므로 이 경로는 아무 일도 안 한다. */
  window.addEventListener('lostpointercapture',function(e){
    if(g&&e.target===g.cal)cancel(e);
  });
  function abort(){
    if(!g)return;
    var s=g;
    /* **포인터를 아직 잡고 있으면 드래그는 살아 있다.** 블록을 창 밖으로 끌면
       blur 가 오는 브라우저가 있다(#141 이 390px 폰에서 실측한 자리) — 그
       백스톱이 정상 드래그를 잡아먹으면 "저장이 안 된다"로 보인다. */
    try{if(s.live&&s.cal&&s.cal.hasPointerCapture(s.pid))return}catch(_){}
    g=null;
    if(s.live)cleanup(s);
  }
  /* 백스톱 — `draggable="false"` 를 못 받는 자식이 생기면 여기서 막는다.
     네이티브 드래그가 시작되면 pointercancel 이 온다. 그 뒤는 위 `cancel` 이
     받아 **아무것도 저장하지 않고** 되돌린다(리뷰 C1 전까지는 저장했다). */
  document.addEventListener('dragstart',function(e){
    if(e.target.closest&&e.target.closest('[data-caldrag]'))e.preventDefault();
  });
  window.addEventListener('contextmenu',abort);
  window.addEventListener('blur',abort);
})();
"""


def _tog(it, token, back):
    """블록 옆 완료/재개 미니 폼(이슈 #189 8항 — Outlook 플래그의 대응).

    블록 자신이 `<a>` 라 안에 버튼을 못 넣는다 — 형제 폼으로 세우고 `.evwrap`
    이 둘을 한 줄로 묶는다. 기존 `POST /issues/<id>/state` 를 그대로 쓰므로
    상태 어휘·선행 해제 알림(handle_state)이 전부 따라온다."""
    # 표지는 MSR 아이콘(이슈 #2308 판 3 — 글리프 ↺·✓ 대신). `check_circle`(범례 「완료」 표지)과 갈리게 동작은 `check`·`undo`.
    # 아이콘은 글자 그대로 `ui.icon("…")` 으로 부른다 — 아이콘 수집기(`icon_scan`)가 이름을 보는 꼴이다.
    if it["kind"] == "done":
        state, ic_html, word = "open", ui.icon("undo"), "재개"
    else:
        state, ic_html, word = "done", ui.icon("check"), "완료로"
    name = f'#{it["num"]} {word}'
    return (f'<form class="evtog" method="post"'
            f' action="{ui.base()}/issues/{it["num"]}/state">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<input type="hidden" name="state" value="{state}">'
            f'<input type="hidden" name="back" value="{ui.esc(back)}">'
            f'<button class="tg" title="{name}" aria-label="{name}">{ic_html}'
            f'</button></form>')


def _untog(it, token, back):
    """블록 옆 **마감 빼기** 미니 폼(이슈 #240 D) — `_tog` 의 짝. 같은
    `POST /issues/<id>/date` 에 `field=due&clear=1` 을 보낸다(트레이 드롭이
    보내는 것과 같은 계약 — 해제 경로는 서버에 하나다). 마감(○)·밀린 마감(↷)
    블록에만 붙는다: 약속(●)은 이 화면이 해제를 안 다루고, 마일스톤(◆)은 이슈가
    아니며, 완료(✓)는 이미 끝난 것이라 마감이 의미를 잃었다."""
    return (f'<form class="evtog" method="post"'
            f' action="{ui.base()}/issues/{it["num"]}/date">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            '<input type="hidden" name="field" value="due">'
            '<input type="hidden" name="clear" value="1">'
            f'<input type="hidden" name="back" value="{ui.esc(back)}">'
            f'<button class="tg un" title="#{it["num"]} 마감 빼기" aria-label="#{it["num"]} 마감 빼기">'
            f'{ui.icon("event_busy")}</button></form>')


def _ev(it, token="", back="", more=False):
    """칸 안 블록 한 개. 저장 주소(`url`)가 없으면 **못 끄는 블록**이다 —
    프로젝트 key 없는 마일스톤이 그렇다(주소가 없다). 그때도 그리기는 한다:
    화면에서 지우면 "그날 아무것도 없다"로 읽힌다.

    `token` 이 오고 이슈 번호가 있으면(마일스톤 num=0 제외) 완료/재개 토글을
    형제로 붙인다 — 트레이는 token 을 안 실어 지금 모양 그대로다(`.caltray
    .ev` 의 max-width:46% 말줄임 계약이 래퍼에 흔들리지 않게). 마감(○·↷)
    블록엔 마감 빼기(⊘)도 같은 줄에 선다(#240 D). `more` 는 **접힌 것** 표식
    (`.more`)이다 — 트레이 접이(#240 D)와 월 칸 줄 상한(#288)이 같은 이 표식을
    쓴다. 표식은 바깥 요소에 붙는다(래퍼가 있으면 래퍼)."""
    k = KINDS[it["kind"]]
    tip = f'{k["word"]} · {it["title"]}'
    if it.get("proj"):
        tip += f' ({it["proj"]})'
    # **막대가 있는 마일스톤은 그 사실을 말한다**(독립 리뷰 I4) — 달력은
    # 마일스톤을 마감 한 칸으로만 그리므로, ◆ 를 끌면 기간이 늘어난다는 것을
    # 화면 어디서도 알 수 없다(로드맵에 가서야 늘어난 막대를 본다).
    if it.get("start"):
        tip += f' · {it["start"]} ~ (막대가 늘어난다)'
    drag = ""
    if it["url"]:
        drag = (f' data-caldrag="1" data-url="{ui.addr(ui.esc(it["url"]))}"'
                f' data-field="{ui.esc(it["field"])}"'
                f' data-date="{ui.esc(it["date"])}"'
                + (f' data-mid="{ui.esc(it["mid"])}"' if it["mid"] else ""))
    tag, href = ("a", f' href="{ui.addr(ui.esc(it["href"]))}"') if it["href"] else ("span", "")
    # **`draggable="false"` 가 이 화면의 계약이다.** 블록은 링크(탭하면 열기)라
    # 데스크톱에선 누른 채 움직이는 순간 브라우저의 **기본 링크 드래그**가
    # 시작되고, 그게 우리 포인터를 `pointercancel` 로 끊는다 — 그때 마지막으로
    # 집힌 칸이 곧 저장값이 되어 **손가락이 지나가던 중간 칸에 날짜가 박혔다**
    # (2026-08-21 라이브 실측: 08-26 으로 끌었는데 08-21 이 저장됐다). 폰엔 그
    # 제스처가 없어 터치 레인만 보면 초록이다 — pytest 도, 폰도 못 보는 자리다.
    text = it.get("text") or ""
    block = (f'<{tag} class="ev {k["cls"]}{" more" if more else ""}"{href}'
             f' draggable="false"{drag}'
             f' title="{ui.esc(tip)}"><i class="g">{ui.icon(k["ic"])}</i>'
             f'<b class="n">{ui.esc(it.get("short") or it["title"])}</b>'
             + (f' <span class="t">{ui.esc(text)}</span>' if text else "")
             + f'</{tag}>')
    if token and it.get("num") and it["kind"] in ("promised", "due",
                                                  "roll", "done"):
        # div 인 이유(독립 리뷰 Minor) — span(phrasing) 안 form(flow)은
        # 콘텐츠 모델 위반이다. 브라우저가 관용하지만 정확한 쪽이 싸다.
        un = _untog(it, token, back) if it["kind"] in ("due", "roll") else ""
        # `more` 는 **바깥 요소**에도 실린다(이슈 #288) — 숨김 규칙이 `.ev` 만
        # 잡으면 이 래퍼가 남아 완료/마감빼기 토글 두 개가 빈 줄로 뜬다.
        return (f'<div class="evwrap{" more" if more else ""}">{block}'
                f'{_tog(it, token, back)}{un}</div>')
    return block


def _ev_fixed(e, more=False):
    """레인의 종일 일정 칩. `_ev()`(마감·약속·마일스톤)와 달리 **못 끄는
    링크다** — 이 화면의 절대 날짜 드래그 계약은 `data-caldrag`/`data-cell`
    쌍이 지는데, 시간 그리드의 종일 일정은 그 쌍에 안 얹혀 있다(캘린더
    이벤트는 `handle_event_move` 의 절대 *시각* 계약이 따로 있다 — 여기서
    끌게 하면 두 계약이 한 손짓에서 부딪힌다). 대신 `href`+`data-slot` 을
    실어 GET 폴백(`render_event_page`)과 peek 이 열리게 한다 — 안 그러면
    같은 주의 시간 있는 일정은 열리는데 종일 일정만 아무 데도 안 닿는다
    (#148 리뷰 — `<i>` 태그엔 href 자체가 없었다).

    `more` 는 칸 상한이 접은 것 표식이다 — 레인의 상한은 **종일 일정과 이슈
    블록을 함께** 센다(둘이 한 칸에 나란히 서므로 따로 세면 상한이 거짓말이
    된다)."""
    return (f'<a class="ev ev-fix{" more" if more else ""}"'
            f' href="{ui.addr(ui.esc(e["url"]))}"'
            f' data-slot="{ui.esc(e["id"])}" draggable="false"'
            f' title="{ui.esc(e["title"])}">'
            f'<b class="n">{ui.esc(e["title"])}</b></a>')


def _cell(d, items, anchor, view, today_iso, sources, token="", back=""):
    cls = "cell"
    # 달 밖 칸은 월 뷰에만 있다(주 뷰의 창은 anchor 와 같은 주다).
    if view == "month" and (d.year, d.month) != (anchor.year, anchor.month):
        cls += " out"
    if d.weekday() == 5:
        cls += " sat"
    if d.weekday() == 6:
        cls += " sun"
    if d.isoformat() == today_iso:
        cls += " today"
    # 달이 바뀌는 칸은 '1' 대신 '9/1' — 달 밖 칸이 흐릴 뿐 지워지지 않으므로
    # 숫자만으로는 어느 달인지 못 읽는다.
    num = f'{d:%-m/%-d}' if d.day == 1 else str(d.day)
    # 날짜 숫자가 일 뷰로 가는 입구다 — 하루로 펴서 시간까지 함께 볼 길이 칸
    # 자체에 있다(칸 안 「+N건」 칩은 **그 칸을 제자리에서** 편다 — 다른 일이다.
    # 넘친 것의 출구를 일 뷰 하나로 두지 않는 이유: 일 뷰엔 칸이 하루뿐이라
    # 거기선 블록을 다른 날로 끌 수 없다 → 접힌 이슈가 드래그 계약 밖으로
    # 떨어진다). **src= 를 함께 실어 나른다** — 안 그러면 개인 소스를 끄고 칸을
    # 눌렀을 때 일 뷰가 다시 전부 켜진 기본값으로 열린다(#148 리뷰).
    off = (d - _today(today_iso)).days
    num_html = (f'<a class="dnum" href="{ui.base()}/calendar?view=day&off={off}'
                f'{_src_qs(sources)}" title="{d.isoformat()} 하루 보기">'
                f'{num}</a>')
    # 줄 상한(이슈 #288) — 월 칸만(주·일 레인은 `render_page` 가 같은 `_cap` 을
    # 쓴다). 정확히 CELL_SHOW(=4)줄이면 칩 없이 다 내고,
    # 넘치면 CELL_SHOW-1(=3)줄 + 칩(칩도 한 줄을 먹는다). 남길 것을 새로 고르지
    # 않는다 — `by_day` 의 순서(◆→●→↷→○→✓, 같은 종류 안은 핀·우선순위)가 곧
    # "바로 할 것이 위" 라, 앞을 남기는 것이 그 결정을 그대로 잇는 유일한 규칙이다.
    show = _cap(len(items)) if view == "month" else len(items)
    blocks = "".join(_ev(it, token, back, more=(i >= show))
                     for i, it in enumerate(items))
    return (f'<div class="{cls}" data-cell="{d.isoformat()}">'
            f'{num_html}{blocks}'
            + (_more_chip(len(items) - show) if show < len(items) else "")
            + '</div>')


def _cap(n):
    """상한을 적용해 **보일 개수**를 낸다 — 월 칸과 주·일 종일 레인이 같은 이
    함수를 쓴다(사용자 요청: "월 혼자만 달라"). 정확히 `CELL_SHOW` 면 칩 없이 다
    내고, 넘치면 `CELL_SHOW-1` 이다 — **칩도 한 줄을 먹기 때문**이다."""
    # `max(1, …)` — 이 상수는 주석이 "칸 높이를 키우면 상한이 따라온다"고
    # 광고하는 조정 손잡이다. `CELL_MIN_PX` 를 41.5px 아래로 내리면 `CELL_SHOW`
    # 가 1 이 되어 `show` 가 0, 더 내리면 음수가 되어 **전 블록이 숨고 칩이
    # `+{n+1}건` 이라는 거짓 수**를 낸다(독립 리뷰 Minor).
    return n if n <= CELL_SHOW else max(1, CELL_SHOW - 1)


def _more_chip(n):
    """칸 안 「+N건」 칩(이슈 #288). 접힌 블록을 **그 칸에서** 편다 — `<a>` 가
    아니라 `<button>` 인 이유가 그것이다(어디로도 안 간다). 클래스에 `ev` 토큰을
    안 섞는 이유는 `.evmore` CSS 주석에 있다.

    **라벨 둘을 함께 싣고 CSS 가 고른다**(독립 리뷰 I3) — 칩이 되접는 손잡이도
    겸하므로 펴진 뒤엔 「접기」가 되어야 하는데, 서버는 펼침 상태를 모른다
    (클래스 하나로 끝나는 일에 왕복을 붙이지 않는다)."""
    return (f'<button type="button" class="evmore" data-cell-more'
            f' aria-expanded="false" title="이 칸의 나머지 {n}건 펼치기/접기">'
            f'<span class="mo">+{n}건</span><span class="mc">접기</span>'
            f'</button>')


def render_grid(view, start, end, anchor, groups, today_iso, sources,
                token="", back=""):
    head = "".join(
        f'<b class="{"sat" if i == 5 else "sun" if i == 6 else ""}">{w}</b>'
        for i, w in enumerate(WD))
    body = "".join(_cell(d, groups.get(d.isoformat(), []), anchor, view,
                         today_iso, sources, token, back)
                   for d in cells(start, end))
    return (f'<div class="calhead">{head}</div>'
            f'<div class="calgrid {"week" if view == "week" else "month"}">'
            f'{body}</div>')


SRC_LABEL = {"work": "업무", "personal": "개인", "issue": "이슈", "done": "완료"}


def _src_qs(sources):
    """소스 토글의 querystring 조각. 기본(전부 켜짐, 순서 무관)이면 빈
    문자열 — URL 을 안 어지럽힌다."""
    return ("" if set(sources) == set(SOURCE_ALL) else
            "&src=" + urllib.parse.quote(",".join(sources)))


def _src_toggle(view, off, sources):
    """소스 토글 알약 4개(독립 리뷰 I4 — `done` 이 늘어 셋에서 넷이 됐다). **src=** 는 *그리는 것*만 정한다 — `cal.overlay_personal`
    (동기화가 *미러하는 것*)과는 다른 스위치라 이 화면은 그 설정을 절대
    쓰지 않는다(#148 리뷰 — 두 토글을 섞으면 화면에서 끈 소스가 동기화까지
    끊는 것으로 오인된다)."""
    # 거르기 칩(이슈 #2308 판 3 판단 10) — 켜짐 = `check` 아이콘 + `--sel-bg`, 꺼짐 = 테두리만. 채운 단추가 아니다.
    def chip(s):
        on = s in sources
        rest = tuple(x for x in sources if x != s)
        nxt = rest if on else tuple(x for x in SOURCE_ALL if x in sources or x == s)
        qs = "&src=" + urllib.parse.quote(",".join(nxt)) if nxt else "&src=,"
        return (f'<a class="fc{" on" if on else ""}"'
                f' title="{SRC_LABEL[s]} {"켜짐 — 누르면 끈다" if on else "꺼짐 — 누르면 켠다"}"'
                f' href="{ui.base()}/calendar?view={view}&off={off}{qs}">'
                f'{ui.icon("check") if on else ""}{SRC_LABEL[s]}</a>')
    return "".join(chip(s) for s in SOURCE_ALL)


def _mini(anchor_date, today_iso, sources):
    """사이드의 미니 달력. `render_grid` 를 재사용하지 않는다 — 저 함수는
    끌 수 있는 블록을 그리고, 미니는 **날짜만** 그린다(손잡이가 딸려 오면
    좁은 칸에서 실수로 끌린다)."""
    start, end, _ = month_window("0", anchor_date.isoformat())
    src_qs = _src_qs(sources)
    head = "".join(f'<b>{w}</b>' for w in WD)
    body = []
    for d in cells(start, end):
        off = (d - _today(today_iso)).days
        cls = "mini"
        if d.isoformat() == today_iso:
            cls += " today"
        if (d.year, d.month) != (anchor_date.year, anchor_date.month):
            cls += " out"
        body.append(f'<a class="{cls}" href="{ui.base()}/calendar?view=day&off={off}'
                    f'{src_qs}">{d.day}</a>')
    return (f'<div class="card calmini"><b>{anchor_date:%Y.%m}</b>'
            f'<div class="minihead">{head}</div>'
            f'<div class="minigrid">{"".join(body)}</div></div>')


def _head_card(view, off, start, end, anchor, n, sources):
    last = end - datetime.timedelta(days=1)
    # 일 뷰도 월(`2026.09`)·주(`09.21 – 09.27`)와 같은 점 표기에 요일을 붙인다
    # (#760 G3-22) — 원문 ISO 는 세 뷰 중 혼자 달랐고, 하루 보기에서 가장
    # 필요한 요일이 없었다.
    title = (f'{anchor:%Y.%m}' if view == "month"
             else f'{start:%Y.%m.%d} ({WD[start.weekday()]})' if view == "day"
             else f'{start:%m.%d} – {last:%m.%d}')
    step = f'/calendar?view={view}&off='
    src_qs = _src_qs(sources)

    def tab(v, label):
        # 나눔 단추(이슈 #2308 판 3 판단 10) — 고른 칸은 `--sel-bg` + 굵은 글(`aria-current`), 나머지는 테두리 안 글.
        # 채운 강조 단추가 아니다(켜짐과 동작이 꼴로 갈린다).
        on = v == view
        # **뷰를 바꾸면 off 를 0 으로 되돌린다** — 월 오프셋과 주 오프셋은 단위가
        # 다르다(월 뷰 off=3 은 석 달 뒤, 주 뷰 off=3 은 3주 뒤). 그대로 실어
        # 나르면 "월 3칸 앞"을 누른 사람이 3주 앞 주로 떨어진다.
        # remember=1 은 **탭에만** 싣는다 — cal.view 저장 표식(독립 리뷰
        # Important 1): 날짜 숫자 드릴인("하루 보기")까지 저장하면 넘친 칸을
        # 잠깐 편 것만으로 기본 뷰가 day 로 덮여, 8항의 목표(뷰 유지)와
        # 정반대 회귀가 된다. 탭만이 "이 뷰로 보겠다"는 선언이다. 폰은 이 표식을 떼고 기기에 따로 기억한다
        # (`_PHONE_VIEW_JS` — 폰에서 고른 보기가 데스크톱 기본을 덮지 않게).
        cur = ' class="on" aria-current="true"' if on else ""
        # 폰 주소(`data-phone-href`)는 서버가 짓는다 — `remember=1` 이 없는 같은 주소다. 폰 스크립트는 그 값으로 바꿔 끼울 뿐
        # 이라(`_PHONE_VIEW_JS`) 「폰은 서버 기억을 안 덮는다」가 서버 글자에서 잰다.
        return (f'<a data-seg="{v}"{cur}'
                f' href="{ui.base()}/calendar?view={v}&off=0&remember=1{src_qs}"'
                f' data-phone-href="{ui.base()}/calendar?view={v}&off=0{src_qs}"'
                f'>{label}</a>')

    unit = {"month": "달", "week": "주", "day": "날"}[view]

    # 앞·뒤는 테두리 아이콘 단추(`chevron_left`/`chevron_right`, 이름은 「앞 주」처럼 뷰 단위). clamp 에 닿으면 같은 페이지를
    # 내므로 흐린 꼴(`dead`)로 「눌러도 그대로」를 말한다 — 살아 보이는 단추가 아무 일도 안 하면 "안 눌린다"로 읽힌다(리뷰 Minor).
    def arrow(delta, ic_html, word):
        dead = " dead" if abs(off + delta) > MAX_OFF else ""
        name = f"{word} {unit}"
        return (f'<a class="ob ib{dead}" href="{ui.addr(step)}{off + delta}{src_qs}"'
                f' title="{name}" aria-label="{name}">{ic_html}</a>')

    # `오늘` 은 off=0 에도 상시다(이슈 #189 8항) — 조건부로 사라지면 단추
    # 줄이 뷰마다 접혔다 펴져 손이 기억한 자리가 어긋난다. 제자리에서는
    # 앞·뒤 clamp 와 같은 흐린 꼴로 "눌러도 그대로"를 말한다.
    # 조작 줄(이슈 #2308 판 3 판단 10·18, 시안 `A/index.html#cal`): 앞 · 오늘 · 뒤 · 범위 제목 · 보기 나눔 단추 · 「칸 크기」 무리,
    # 다음 줄에 거르기 칩 넷과 건수 꼬리. **채운 단추는 0 이다** — 앞·뒤·오늘·칸 크기는 테두리 단추, 보기는 나눔 단추, 업무·
    # 개인·이슈·완료는 거르기 칩. 칸 크기 셋은 「칸 크기」 글 이름표가 붙은 무리라 FAB 의 `add` 와 뜻이 섞이지 않는다(판단 18).
    # 단축키는 이 줄에 걸린 것이 없다(셸 단축키 그대로).
    return (f'<div class="card calnav" data-v="{view}"><div class="ctool">'
            '<span class="grp" role="group" aria-label="이동">'
            + arrow(-1, ui.icon("chevron_left"), "앞")
            + (f'<a class="ob{"" if off else " dead"}"'
               f' href="{ui.base()}/calendar?view={view}&off=0{src_qs}">오늘</a>')
            + arrow(1, ui.icon("chevron_right"), "다음")
            + '</span>'
            + f'<b class="crange">{title}</b>'
            '<span class="cseg" role="group" aria-label="보기">'
            + tab("month", "월") + tab("week", "주") + tab("day", "일")
            + '</span>'
            + ui.zoom_tools("cal", zvar="--cz", wrap=".calwrap",
                            zmin=1, zmax=3, zdef=1, wheel="ctrl", label="칸 크기")
            + '</div><div class="fchips" role="group" aria-label="보일 것">'
            + _src_toggle(view, off, sources)
            + f'<span class="ctail">{n}건</span></div>'
            '<p class="calkey">'
            + "".join(f'<span>{ui.icon(KINDS[k]["ic"])}{KINDS[k]["word"]}</span>'
                      for k in ("ms", "promised", "roll", "due", "done"))
            + '<span class="khint">블록을 다른 날 칸으로 끌면 <b>그 날짜로</b> 저장 · 탭하면 열기</span>'
            '<span class="khint-p">행을 누르면 판에서 날짜를 고른다</span></p></div>')


# 이슈 #354 Task 10 진단 — 입구 한 줄(자리가 안 보여서 죽었다 쪽).
# `~/.watchdog/ops.log` 실측: /plan·/roadmap 은 2026-08-25/26 을 기점으로
# 하루 수백 건 → 한 자리 수로 주저앉아 그 뒤 열흘 넘게 그대로였다. 같은
# 기간 /calendar 는 계속 하루 수십~수백 건이었다 — 세 화면이 죽은 게
# 아니라 이 그룹 안에서 **여기만** 안 죽었다. 그런데 이 모듈 docstring이
# 못박듯 세 화면은 서로 다른 것의 정본이라(날짜=calendar, 순서·기간=plan,
# 프로젝트 조망=roadmap) 기능은 안 겹친다 — /calendar 가 두 화면의 일을
# 대신하게 된 게 아니라 그냥 이 그룹에서 사람 눈에 가장 먼저 띄는 자리를
# 차지했을 뿐이다. 그래서 고치는 것도 "가려진 기능을 앞으로 빼는" 쪽이
# 아니라 "가장 많이 보는 화면에서 입구를 놓는" 쪽 하나다(투입 절단 —
# 화면당 개선 1회, 증적 tools/watchdog/evidence/2026-09-05-plan-roadmap-revive/).
def _see_also():
    return ('<p class="calsee">다른 정본 — '
            f'<a href="{ui.base()}/plan">일정</a>(순서·기간) · '
            f'<a href="{ui.base()}/roadmap">로드맵</a>(프로젝트 조망)</p>')


# 빈 창 한 줄(#760 G3-12, 쓰는 자리는 `render_page`) — 설정 링크는 동기화가
# 개인 캘린더를 미러할지 정하는 스위치다(`cal.overlay_personal`).
def _empty_line():
    return ('<p class="meta">이 창엔 일정이 없다 — 이슈에 마감을 달면 그 날 '
            f'칸에 선다 · <a href="{ui.base()}/settings">개인 캘린더 겹쳐보기 설정</a></p>')


def _tray_card(rows, total):
    """칸 밖 한 줄. **비면 카드를 아예 안 그린다** — "미지정 0건"을 늘 띄우면
    그 줄이 곧 배경이 되어, 정말 쌓였을 때도 눈에 안 들어온다."""
    if not rows:
        return ""
    # 버튼은 **더 보이는 수**를, 잘림 문구는 **전체 중 몇 건**을 말한다(#760
    # G3-24) — 「전부 펼치기(12건)」 옆에 「앞선 12건만 — 전체 65건」이 붙어
    # '전부'가 12건으로 읽혔다. 조용한 절단 금지는 그대로다(문구는 남는다).
    cut = (f'<span class="meta">{total}건 중 앞선 {len(rows)}건</span>'
           if total > len(rows) else "")
    # 제목은 **마감** 미지정이다(독립 리뷰 I1). 이 트레이가 세는 것도, 드롭이
    # 쓰는 것도 `due` 하나다 — "날짜"라고 부르면 `promised` 만 있는 이슈가
    # 그리드에 ● 로 서면서 동시에 "날짜 미지정"으로 잡혀 화면이 한 이슈를 두고
    # 두 말을 한다. 어휘를 동작(○=마감)에 맞춘다.
    # **접이 카드**(이슈 #240 D). `<details open>` — 기본은 열림이고 상태는
    # localStorage 가 아니라 이 기본값뿐이다(폰·PC 동일). 칩은 TRAY_SHOW 건만
    # 보이고 나머지는 `.more` 로 숨긴 채 미리 그린다(스크롤 컨테이너 없음 —
    # 이유는 `.caltray .ev.more` CSS 주석). 「N건 더 보기」는 숨긴 칩 수를 말하고,
    # 잘림 문구는 그 뒤에도 남는다(조용한 절단 금지).
    #
    # 카드의 `data-tray-drop` 은 **드롭 타깃 표식**이다 — 마감 있는 블록을
    # 여기로 끌어 내리면 `_JS.drop()` 이 `clear=1` 로 마감을 뺀다(칸의
    # `data-cell` 과 짝). 표식을 `.trayrow`(28px) 가 아니라 **카드 전체**에 두는
    # 이유: 손가락 타깃이고, 사람은 "트레이 카드에" 놓지 칩 줄을 겨누지 않는다
    # (라이브 실측 — 줄만 타깃이면 데스크톱 레인이 놓을 자리를 못 찾았다).
    # `data-tray-total` 은 라이브 게이트가 데이터 지문으로 읽는다
    # (evidence/2026-09-02-cal-tray).
    items = tray_items(rows)
    chips = "".join(
        _ev(it, more=(i >= TRAY_SHOW)) for i, it in enumerate(items))
    more = (f'<button type="button" data-tray-more>'
            f'{len(rows) - TRAY_SHOW}건 더 보기</button>'
            if len(rows) > TRAY_SHOW else "")
    # 안내 한 줄은 **한 줄**로 둔다(폰 390 에서 12px 한 줄 ≈ 30자) — 이 카드의
    # 존재 이유가 화면 높이라, 두 줄 안내와 40px 버튼이 접이로 번 63px 를 도로
    # 먹었다(evidence/2026-09-02-cal-tray: 199 → 207). 잘림 문구는 펼치기 버튼
    # 옆 바닥 줄로 간다(펼친 뒤에도 남는다).
    foot = (f'<div class="trayfoot">{more}{cut}</div>' if more or cut else "")
    return (f'<details class="card caltray fold-inline" open'
            f' data-tray-total="{total}" data-tray-drop="1"><summary>'
            '<span class="card-title">마감 미지정</span>'
            f'{ui.pill("warn", f"{total}건")}</summary>'
            '<p class="meta">칸으로 끌면 그 날이 마감, 여기로 끌면 해제.</p>'
            f'<div class="trayrow">{chips}</div>'
            f'{foot}</details>')


# 폰 「일」 보기의 두 줄 행(이슈 #2308 판 3 판단 12·18) — 행 → 판 공용 부품(`rowpanel`)을 쓴다. 행은 종류 아이콘 · 제목 ·
# 꼬리 한 줄이고 행 안 단추는 0 이다. 판(폰 시트)의 줄이 동작이다:
#   - 날짜를 옮길 수 있는 이슈 항목(칸에서 끌 수 있는 블록과 같은 조건 — `url` 이 있고 이슈 번호가 있다)과 마감 미지정 이슈:
#     「<마감|약속> 날짜」 날짜 칸 + 「이 날짜로 옮기기」. 저장은 칸 끌기와 **같은 서버 길**(`POST /issues/<번호>/date`,
#     `field`·`date`·`back` — 폼이라 302 로 이 보기에 돌아온다)이다. 새 쓰기 길을 내지 않는다. 이슈는 관제소 트래커의 것이라
#     구글로 나가지 않는다.
#   - 「이슈 열기」(·「프로젝트 열기」·「일정 열기」) 링크.
#   - 구글 일정(시간 있는 것·종일)은 옮기는 줄이 없다 — 칸 끌기도 종일 일정은 못 끈다(`_ev_fixed`), 시간 있는 일정을 옮기면
#     구글로 나가는 길(`calsync`)이라 폰 날짜 고르기를 거기 잇지 않는다. 일정 상세(`/calendar/event/<id>`)가 그 자리다.
DAY_UNDATED_TAIL = "눌러서 판에서 마감 날짜를 고른다"
_FIELD_WORD = {"due": "마감", "promised": "약속"}


def _date_form(num, field, date, token, back):
    word = _FIELD_WORD.get(field, "마감")
    return (f'<form class="caldate" method="post" action="{ui.base()}/issues/{num}/date">'
            f'{ui.hidden("token", token)}{ui.hidden("field", field)}{ui.hidden("back", back)}'
            f'<label>{word} 날짜 <input type="date" name="date" value="{ui.esc(date)}" required></label>'
            f'<button type="submit" class="mi">{ui.icon("event")}이 날짜로 옮기기</button></form>')


def _open_line(href, word):
    return f'<a class="mi" href="{ui.addr(ui.esc(href))}">{ui.icon("open_in_new")}{word}</a>' if href else ""


def _day_item_row(it, token, back):
    """이슈·마일스톤 항목 한 줄."""
    k = KINDS[it["kind"]]
    tail = k["word"] + (f' · {it["proj"]}' if it.get("proj") else "")
    movable = bool(it["url"]) and bool(it.get("num")) and it["field"] in _FIELD_WORD and not it.get("mid")
    lines = (_date_form(it["num"], it["field"], it["date"], token, back) if movable else "")
    lines += _open_line(it["href"], "프로젝트 열기" if it["kind"] == "ms" else "이슈 열기")
    return rowpanel.row(key=f'cal-{it["kind"]}-{it.get("mid") or it.get("num")}', icon=k["ic"],
                        title_html=ui.esc(it["title"]), tail_html=ui.esc(tail), acts_html=rowpanel.acts(lines, ""))


def _hm(ts):
    return (ts or "")[11:16]


def _day_event_row(e):
    """구글 일정 한 줄 — 시간 있는 일정은 「09:00~10:00」, 종일은 「종일」. 옮기는 줄은 없다(위 머리말)."""
    when = "종일" if e["allday"] else f'{_hm(e["start_at"])}~{_hm(e["end_at"])}'
    tail = when + f' · {SRC_LABEL.get(e["src"], e["src"])}' + (f' · {e["location"]}' if e.get("location") else "")
    return rowpanel.row(key=f'cal-ev-{e["id"]}', icon="event", title_html=ui.esc(e["title"]),
                        tail_html=ui.esc(tail), acts_html=rowpanel.acts(_open_line(e["url"], "일정 열기"), ""))


def _day_tray_row(r, token, back):
    lines = _date_form(r["id"], "due", "", token, back) + _open_line(f'/issues/{r["id"]}?back=/calendar', "이슈 열기")
    return rowpanel.row(key=f'cal-undated-{r["id"]}', icon=KINDS["due"]["ic"],
                        title_html=ui.esc(f'#{r["id"]} {r["title"]}'), tail_html=ui.esc(DAY_UNDATED_TAIL),
                        acts_html=rowpanel.acts(lines, ""))


def _day_rows(day_iso, lane, timed, tray, tray_n, token, back, show_tray):
    """폰 「일」 보기의 행 목록 카드 — 그날 항목(미완료 이슈 → 시간 있는 일정 → 종일 일정 → 완료) 다음 「마감 미지정 N」.
    `lane` 은 그날 레인 항목(`("ev", 항목)`·`("fix", 일정)`, 레인과 같은 순서)이다."""
    undone = [x for kind, x in lane if kind == "ev" and x["kind"] != "done"]
    done = [x for kind, x in lane if kind == "ev" and x["kind"] == "done"]
    allday = [x for kind, x in lane if kind == "fix"]
    timed = sorted((e for e in timed if e["start_at"][:10] <= day_iso), key=lambda e: e["start_at"])
    rows = ("".join(_day_item_row(it, token, back) for it in undone)
            + "".join(_day_event_row(e) for e in timed)
            + "".join(_day_event_row(e) for e in allday)
            + "".join(_day_item_row(it, token, back) for it in done))
    if not rows and not (show_tray and tray):
        return ""                      # 빈 창 한 줄(`_empty_line`)이 이미 위에서 말한다
    out = ['<section class="card calrows" aria-label="이날 항목">']
    if rows:
        out.append(f'<div class="rp-list">{rows}</div>')
    if show_tray and tray:
        out.append(f'<h3 class="calrows-h">마감 미지정 {tray_n}</h3>'
                   f'<div class="rp-list">{"".join(_day_tray_row(r, token, back) for r in tray)}</div>')
        if tray_n > len(tray):
            out.append(f'<p class="meta">{tray_n}건 중 앞선 {len(tray)}건 — 나머지는 이슈 화면에서</p>')
    out.append("</section>")
    return "".join(out)


# 폰에서 고른 보기를 기기마다 기억한다(판단 12, 이슈 #2308 판 3). 폰 판정(`web/sheet.js`·rowpanel 과 같은 질의)이면:
#   - 주소에 `view=` 가 없을 때 기억한 보기(localStorage `cal-view-phone`)로, 없으면 「일」로 바꿔 연다(`location.replace` —
#     뒤로 가기에 빈 주소가 남지 않는다). 주소에 `view=` 가 있으면(비서의 「달력에서 열기」, 날짜 숫자, 나눔 단추) 그대로다.
#   - 나눔 단추를 누르면 그 보기를 기억하고, 링크를 서버가 지은 폰 주소(`data-phone-href` — `remember=1` 없음)로
#     바꾼다 — 서버 설정 `cal.view` 는 기기 구분이 없어, 폰에서 고른 「일」이 데스크톱의 기본 보기를 덮으면 안 된다. 데스크톱은 종전대로 `cal.view`(`_view_pref`)가 기억한다.
# 본문 맨 앞에 싣는다 — 바꿔 열 때 옛 보기가 그려지는 시간을 줄인다.
PHONE_VIEW_KEY = "cal-view-phone"
_PHONE_VIEW_JS = """(function(){
  var PHONE='(max-width:1179px) and (pointer:coarse)',K='%KEY%',CUR='%CUR%';
  if(!(window.matchMedia&&matchMedia(PHONE).matches))return;
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('.calnav .cseg a[data-seg]'):null;
    if(!a)return;
    try{localStorage.setItem(K,a.getAttribute('data-seg'));}catch(x){}
    a.setAttribute('href',a.getAttribute('data-phone-href'));
  },true);
  var q=new URLSearchParams(location.search);
  if(q.has('view'))return;
  var v=null;try{v=localStorage.getItem(K);}catch(x){}
  if(v!=='month'&&v!=='week'&&v!=='day')v='day';
  if(v===CUR)return;
  q.set('view',v);q.delete('off');q.delete('remember');
  location.replace(location.pathname+'?'+q.toString());
})();"""


def _phone_view_js(view):
    return "<script>" + _PHONE_VIEW_JS.replace("%KEY%", PHONE_VIEW_KEY).replace("%CUR%", view) + "</script>"


def _view_pref(view_raw, remember=False):
    """뷰 결정 — 빈 `view=` 는 마지막으로 쓰던 뷰(설정 `cal.view`)로 연다
    (이슈 #189 8항: 주 뷰로 쓰는 사람이 매번 월로 떨어지지 않게). 저장은
    `remember=1` 이 실린 명시 값(탭 링크)만 한다 — GET 쓰기지만 같은 값
    재저장이 전부라 멱등이고, 탭이 "이 뷰로 보겠다"는 선언이다. 날짜 숫자
    드릴인·미니 달력의 view=day 는 표식이 없어 저장하지 않는다(독립 리뷰
    Important 1 — 칸 하나 펴 본 것이 기본 뷰를 덮으면 역회귀다). DB 오류는
    URL 값(없으면 월)으로 접는다 — 뷰 선호가 화면을 볼모로 잡지 않는다."""
    try:
        conn = tracker.connect()
        try:
            if view_raw in VIEWS:
                if (remember and
                        tracker.setting_get(conn, "cal.view", "") != view_raw):
                    tracker.setting_set(conn, "cal.view", view_raw)
                return view_raw
            return view_of(tracker.setting_get(conn, "cal.view", "month"))
        finally:
            conn.close()
    except sqlite3.Error:
        return view_of(view_raw)


def render_page(token="", view_raw="", off_raw="", today=None, src_raw="",
                remember_raw=""):
    view = _view_pref(view_raw, remember=(remember_raw == "1"))
    off = off_int(off_raw)
    start, end, anchor = window(view, off_raw, today)
    today_iso = (today or tracker.today_str())
    sources = sources_of(src_raw)
    # **연결을 하나만 연다.** 예전엔 주·일 뷰의 `cal_source.events_in` 이
    # 이 try/except 밖에서 두 번째 연결을 새로 열었다 — 거기서 난 sqlite3
    # 오류는 이 함수의 조회-실패 카드로 안 잡히고 콘솔의 범용 500 핸들러로
    # 새어나갔다(#148 리뷰 — "조회 실패" 카드가 아니라 맨 오류 페이지가
    # 떴다). 뷰별로 필요한 조회를 전부 같은 연결·같은 guard 안에서 한다.
    try:
        conn = tracker.connect()
        try:
            # `calendar_issue_rows` 는 §날짜 셋(마감·롤오버·완료)을 한 번에
            # 걷는다 — `dated_issues_between` 자리를 이걸로 갈아끼우지 않으면
            # 롤오버·완료가 조회에서부터 안 온다(#148 리뷰 롤오버 배선).
            rows = tracker.calendar_issue_rows(
                conn, start.isoformat(), end.isoformat(), today_iso)
            ms = tracker.milestones_in_window(
                conn, start.isoformat(), end.isoformat())
            # 월 뷰는 트레이를 안 그리므로 조회도 건너뛴다(독립 리뷰 Minor —
            # 결과를 버리는 쿼리 2회였다).
            tray, tray_n = ([], 0) if view == "month" else (
                tracker.undated_open_issues(conn, TRAY_MAX),
                tracker.undated_open_count(conn))
            evs = (cal_source.events_in(conn, start.isoformat(),
                                        end.isoformat(), sources=sources)
                   if view in ("week", "day") else [])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("달력", ui.alert("조회 실패", str(e), ""),
                       active="/calendar")
    # 롤오버 배선의 핵심 — `cal_source.issue_marks` 로 마감·롤오버·완료를
    # 뽑는다. **약속(●)만은 예외다**: `issue_marks` 는 그 kind 를 안 내므로
    # (spec §날짜 셋은 due/today_on/done_at 만 다룬다), 기존
    # `issue_items(rows, start, end)` 에서 "promised" 만 걸러 함께 싣는다
    # — 안 그러면 약속만 있는 이슈가 화면에서 통째로 사라진다(#148 리뷰
    # Ruling 1).
    #
    # **넷 모두 `issue` 소스에 물린다**(독립 리뷰 I4) — 예전엔 `sources` 가
    # `cal_source.events_in`(구글 work/personal 캘린더) 하나에만 닿아, 화면의
    # `이슈` 알약을 꺼도 마크·약속·마일스톤·트레이가 그대로 남았다(URL 과
    # 알약 스타일만 바뀌고 화면은 그대로 — "고장났다"로 읽히는 자리). `done`
    # 은 별도 토글이다: `issue` 가 켜진 채로도 완료 표시만 끌 수 있어야
    # 한다(spec §완료 고정 — 기본은 켜짐).
    if "issue" in sources:
        marks = cal_source.issue_marks(rows, today_iso, start.isoformat(),
                                       end.isoformat())
        if "done" not in sources:
            marks = [m for m in marks if m["kind"] != "done"]
        promised = [it for it in issue_items(rows, start, end)
                    if it["kind"] == "promised"]
        ms_items = milestone_items(ms, start, end)
    else:
        marks, promised, ms_items = [], [], []
    items = ([_from_mark(m, i) for i, m in enumerate(marks)] + promised
             + ms_items)
    groups = by_day(items)
    # **창 안에 실제로 놓이는 것만 센다.** `items` 에는 롤오버 마커가 섞여
    # 있는데, 그 마커는 항상 "오늘" 칸에만 서므로(`cal_source.issue_marks`)
    # 오늘이 이 창 밖이면 어느 칸에도 안 그려진다 — 그런데도 `len(items)`
    # 로 세면 아무것도 안 그려진 미래 달이 "1건"으로 뜨고, 정작 주·일 뷰의
    # 본문인 `evs` 는 아예 안 세어져 "회의 두 개짜리 주"가 "0건"으로 뜬다
    # (#148 리뷰 — `tracker.dated_issues_between` 문서가 경고한 바로 그
    # 사고: 화면에 안 나타날 행이 집계와 화면을 벌려 놓는다).
    in_window = [it for it in items
                if start.isoformat() <= it["date"] < end.isoformat()]

    # 완료/재개 토글이 돌아올 자리 — 지금 창·뷰·소스 그대로(issues.safe_back
    # 이 이 꼴의 querystring 을 통과시킨다).
    back = f'/calendar?view={view}&off={off}{_src_qs(sources)}'
    # 종일 레인 = 배치판 승계분(마감 ○·약속 ●·마일스톤 ◆·밀린 것 ↷·완료 ✓)
    # + 종일 일정. 월 뷰는 지금 그대로 칸에 그리고(배치판을 지우지 않는다),
    # 주·일 뷰는 레인 + 시간 그리드로 간다.
    if view in ("week", "day"):
        timed = [e for e in evs if not e["allday"]]
        lane, src, fixed = {}, {}, {}
        for e in evs:
            if e["allday"]:
                # **앵커로 그린다** — `<i>` 는 href 도 data-slot 도 없어
                # `/calendar/event/<id>` GET 폴백도 peek 도 못 열었다(같은
                # 주의 시간 있는 일정은 둘 다 열리는데 종일만 막혀 있었다,
                # #148 리뷰). `.ev` 는 재사용하되 끌 수 없으니 grab 커서는
                # `.ev-fix` 로 지운다.
                #
                # **키를 창 첫 날로 자른다**(Minor, 독립 리뷰). `cal_source.
                # events_in` 은 창에 걸치기만 하면 내므로, 창 시작 **전**에
                # 시작해 창 안까지 이어지는 종일 일정은 `start_at[:10]` 이
                # 창 밖 날짜라 그 키의 레인이 아예 없어(`cells(start, end)`
                # 가 만드는 레인 dict 에 그 날짜가 없다) 조용히 안 그려졌다
                # — 헤더 집계(`n`)는 `evs` 를 그대로 세므로 그쪽은 이미
                # 맞았고, 화면만 어긋나 있었다.
                key = max(e["start_at"][:10], start.isoformat())
                fixed.setdefault(key, []).append(e)
        # **레인 순서: 미완료 이슈 → 종일 일정 → 완료(✓)**(독립 리뷰 I4).
        # 종전엔 종일 일정이 무조건 앞이었는데, 상한이 앞을 남기므로 그 순서면
        # **종일 일정 4건이 그날 마감·롤오버를 한 건도 안 남긴다**(리뷰 실측:
        # 종일 5 + 이슈 2 → 이슈 2건이 둘 다 숨었다). 변경 전 레인은 완료만
        # 접었으므로 열린 마감은 늘 보였다 — 그 불변식을 되찾는 순서다.
        # 완료를 맨 뒤로 미는 것은 `by_day`(◆→●→↷→○→✓)와 같은 규칙이고,
        # 종일 일정은 그 사이에 선다(끝난 일보다는 앞, 할 일보다는 뒤).
        for iso_day, its in groups.items():          # 배치판 항목이 레인으로
            for it in its:
                if it["kind"] != "done":
                    src.setdefault(iso_day, []).append(("ev", it))
        for iso_day, evs_ in fixed.items():
            src.setdefault(iso_day, []).extend(("fix", e) for e in evs_)
        for iso_day, its in groups.items():
            for it in its:
                if it["kind"] == "done":
                    src.setdefault(iso_day, []).append(("ev", it))
        # **칸 상한은 월 칸과 같은 것 하나다**(사용자 요청 2026-09-02 — "월을
        # 기준으로 주,일 쪽도 동일한 UI로, 월 혼자만 달라"). 종전엔 이 자리에
        # 완료(✓)만 `cal_grid.done_fold` 로 접는 별도 규칙이 있었는데(#240
        # E3-13), 그 접이의 목적(완료가 레인을 키운다 — 폰 주 뷰 344px)은 일반
        # 상한이 그대로 흡수한다: 완료는 `by_day` 정렬의 맨 뒤라 넘칠 때 **가장
        # 먼저 접힌다**. 둘을 함께 두면 한 레인에 접이가 두 종류라 "동일 UI" 가
        # 성립하지 않아 접이를 하나로 합쳤다.
        #
        # 종일 일정과 이슈 블록을 **한 목록으로 세는 것**이 계약이다 — 따로 세면
        # 칸엔 6줄이 서는데 상한은 "4줄" 이라고 말하는 거짓말이 된다.
        for iso_day, items_ in src.items():
            show = _cap(len(items_))
            lane[iso_day] = [
                (_ev_fixed(x, more=(i >= show)) if kind == "fix"
                 else _ev(x, token, back, more=(i >= show)))
                for i, (kind, x) in enumerate(items_)]
            if show < len(items_):
                lane[iso_day].append(_more_chip(len(items_) - show))
        grid_html = cal_grid.CSS + cal_grid.time_grid(
            [d.isoformat() for d in cells(start, end)], timed, lane,
            today_iso=today_iso)
        # 폰 「일」 보기의 행 목록(판단 12) — 늘 그려 두고 CSS 가 폰 판정일 때만 보인다(`.calrows` 주석).
        day_rows = (_day_rows(start.isoformat(), src.get(start.isoformat(), []), timed, tray, tray_n, token, back,
                              "issue" in sources) if view == "day" else "")
    else:
        grid_html = render_grid(view, start, end, anchor, groups, today_iso,
                                sources, token, back)
        day_rows = ""

    n = len(in_window) + len(evs)
    # `.cal` 이 트레이와 그리드를 **함께** 감싼다 — 드래그가 포인터를 거는
    # 안정 노드가 이것이라, 트레이가 밖에 있으면 거기서 시작한 드래그는
    # 잡을 곳이 없다. 미니 달력은 끌 대상이 아니라 밖에 둔다.
    # 빈 창은 **그리드 위** 한 줄로 말하고 다음 행동을 붙인다(#760 G3-12) —
    # 그리드·트레이 뒤 카드였을 땐 폰 첫 화면(844px) 밖(문서 y≈959)이라 빈 달력이
    # 고장인지 비었는지 못 갈랐고, 무엇을 하면 채워지는지도 없었다.
    empty = (_empty_line() if not in_window and not evs else "")
    # 「일」 보기는 `.calday` 로 감싼다 — 폰 판정이면 그 안의 행 목록(`.calrows`)이 서고 격자·트레이가 숨는다.
    day = view == "day"
    body = (_phone_view_js(view) + _CSS + _head_card(view, off, start, end, anchor, n, sources)
            + empty + _see_also()
            + ('<div class="calday">' + day_rows if day else "")
            + f'<div class="cal" data-token="{ui.esc(token)}"'
            f' data-view="{view}"><div class="calshell">'
            + _mini(anchor, today_iso, sources)
            + '<div class="calmain"><div class="card"><div class="calwrap">'
            + grid_html
            + '</div></div></div>'
            # **월 뷰엔 트레이를 안 그린다**(사용자 요청 2026-09-02 — "월 뷰일
            # 때는 마감 미지정 안 보이게, 달력의 높이가 더 컸으면"). 그 166px 를
            # 그리드가 되받아 칸이 84 → 116px 가 됐다(`CELL_MIN_PX`).
            # **잃는 것이 하나 있다**: 마감 미지정 이슈를 칸으로 끌어 날짜를 주는
            # 경로(#130 이 트레이를 만든 이유)가 월 뷰에서 사라진다 — 주·일 뷰엔
            # 그대로 남으므로 기능 자체가 없어지지는 않는다. 되돌리려면 이
            # `view != "month"` 하나를 빼면 된다.
            + (_tray_card(tray, tray_n)
               if "issue" in sources and view != "month" else "")
            + '</div></div>'
            + ("</div>" if day else "")
            + peek_data(evs)
            + _ISSUE_POP
            + f'<script>{_JS}</script><script>{_ISSUE_JS}</script>'
            + f'<script>{_TRAY_JS}</script>'
            # 행 → 판(폰 「일」 행의 시트·데스크톱 판) — 엔진이 먼저(`ui.ROWPANEL_JS` 주석)
            + (f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>" if day else ""))
    # 머리에는 제목만 선다(이슈 #2308 판단 1·2) — 옛 부제 「칸이 곧 날짜 — 끌어서 옮긴다」는 머리 카드 범례 줄
    # 「블록을 다른 날 칸으로 끌면 그 날짜로 저장」이 이미 말한다.
    return ui.page("달력", body, active="/calendar")


# 트레이 「N건 더 보기」(이슈 #240 D) — 숨긴 칩(`.more`)은 이미 그려져 있다.
# 클래스 하나를 옮길 뿐이라 서버 왕복도 재렌더도 없고, 버튼은 CSS
# (`.trayrow.all+[data-tray-more]`)가 숨긴다. 드래그 하네스와 무관한 배선이라
# `_JS` 밖에 둔다(`_JS` 는 끌 블록이 없으면 통째로 빠진다).
_TRAY_JS = """
(function(){
  var b=document.querySelector('[data-tray-more]');
  if(!b)return;
  b.addEventListener('click',function(){
    var row=b.closest('.caltray').querySelector('.trayrow');
    if(row)row.classList.add('all');
  });
})();
/* 월 칸 「+N건」(이슈 #288) — 칩은 칸마다 있으므로 위임으로 건다. **토글이다**:
   트레이 「N건 더 보기」와 달리 칸엔 `details>summary` 같은 별도 손잡이가 없어,
   한 방향이면 펼친 칸이 그 줄의 일곱 칸을 다시 키운 채 새로고침 전까지 고정된다
   (독립 리뷰 I3 실측 84 → 157.41px). `_ISSUE_JS` 의 빈 칸 클릭 팝오버는
   `closest('a,button,…')` 로 이 클릭을 이미 비켜 간다. */
(function(){
  document.addEventListener('click',function(e){
    var b=e.target.closest?e.target.closest('[data-cell-more]'):null;
    if(!b)return;
    var c=b.closest('[data-cell]');
    if(!c)return;
    b.setAttribute('aria-expanded',String(c.classList.toggle('all')));
  });
})();
"""

# 빈 칸 클릭 → 이슈 등록 팝오버(이슈 #214). hidden 속성 대신 인라인
# display 를 쓴다 — 인라인 display:flex 는 [hidden]{display:none} 을 이겨
# 팝오버가 항상 보이는 사고가 난다(우선순위 함정).
_ISSUE_POP = (
    '<div id="ci-pop" style="display:none;position:fixed;z-index:60;'
    'background:var(--surface);border:1px solid var(--border);'
    'border-radius:8px;padding:10px;box-shadow:0 4px 16px rgba(0,0,0,.35);'
    'flex-direction:column;gap:6px;min-width:230px">'
    '<small class="meta" id="ci-when"></small>'
    '<input id="ci-title" placeholder="이슈 제목" autocomplete="off" '
    'style="font-size:14px;padding:6px">'
    '<div style="display:flex;gap:6px;justify-content:flex-end">'
    '<button type="button" id="ci-cancel">취소</button>'
    '<button type="button" id="ci-save">이슈 등록</button></div></div>')

_ISSUE_JS = ui.BasedJS("""
(function(){
  var cal=document.querySelector('.cal');
  var pop=document.getElementById('ci-pop');
  if(!cal||!pop)return;
  var pend=null;
  function hm(m){return ('0'+Math.floor(m/60)).slice(-2)+':'+('0'+m%60).slice(-2);}
  function iso(day,m){return day+'T'+hm(m)+':00+09:00';}
  function hide(){pop.style.display='none';pend=null;}
  function show(x,y,day,s,e){
    pend={day:day,s:s,e:e};
    document.getElementById('ci-when').textContent=
      day+(s!=null?' '+hm(s)+'~'+hm(e):' 마감으로 등록');
    pop.style.display='flex';
    var w=pop.offsetWidth||240,h=pop.offsetHeight||120;
    pop.style.left=Math.max(6,Math.min(x,innerWidth-w-6))+'px';
    pop.style.top=Math.max(6,Math.min(y,innerHeight-h-6))+'px';
    var t=document.getElementById('ci-title');t.value='';t.focus();
  }
  /* 드래그 뒤 합성 click 방어 두 겹 — 시간 그리드는 CALDRAG_JS 의
     swallowNextClick(capture)이 먼저 삼키지만, 월 그리드 이슈 블록 드래그의
     kill 은 끌던 요소 안 click 만 삼켜 **다른 칸 빈자리에 놓으면** click 이
     여기까지 온다(시안 라운드 실보고 — 드래그 끝마다 팝오버가 튀었다).
     그래서 pointerdown→click 이동량이 드래그 문턱(6px)을 넘으면 클릭으로
     안 친다. */
  var pd=null;
  document.addEventListener('pointerdown',function(e){
    if(e.isPrimary!==false)pd={x:e.clientX,y:e.clientY};
  },true);
  document.addEventListener('click',function(e){
    /* 척도는 CALDRAG_JS 승격 조건과 같은 축별(Chebyshev) — Manhattan 합으로
       재면 폰의 흔들린 정상 탭(축별 3~5px)이 억제 대역에 든다(델타 리뷰 I1).
       e.detail===0(키보드 발화 click)은 선행 pointerdown 이 없어 묵은 pd 와
       비교되므로 가드를 안 태운다. */
    if(pd&&e.detail!==0&&(Math.abs(e.clientX-pd.x)>=6
        ||Math.abs(e.clientY-pd.y)>=6))return;
    if(pop.style.display!=='none'&&!pop.contains(e.target)){hide();return;}
    /* .ev·.evwrap — href 없는 span 블록(키 없는 마일스톤)·블록 여백 클릭이
       "블록을 눌렀는데 등록 팝오버"로 읽히는 것을 막는다(독립 리뷰 Minor). */
    if(e.target.closest('a,button,input,form,[data-slot],.hnd,.ev,.evwrap,#ci-pop'))return;
    var cell=e.target.closest('[data-slotcell]');
    var mcell=e.target.closest('[data-cell]');
    if(cell){
      var day=e.target.closest('[data-day]');
      if(!day)return;
      var r=day.getBoundingClientRect();
      var o=+cell.dataset.open,c=+cell.dataset.close;
      var f=Math.min(1,Math.max(0,(e.clientY-r.top)/Math.max(1,r.height)));
      var m=Math.max(0,Math.min(1380,Math.round((o+f*(c-o))/30)*30));
      show(e.clientX,e.clientY,day.dataset.day,m,Math.min(1440,m+60));
    }else if(mcell){
      show(e.clientX,e.clientY,mcell.dataset.cell,null,null);
    }
  });
  function save(){
    if(!pend||pend._busy)return;
    var t=document.getElementById('ci-title'),ttl=t.value.trim();
    if(!ttl){t.focus();return;}
    pend._busy=true;
    var b='token='+encodeURIComponent(cal.dataset.token||'')
        +'&title='+encodeURIComponent(ttl)
        +'&due='+encodeURIComponent(pend.day);
    if(pend.s!=null)b+='&start='+encodeURIComponent(iso(pend.day,pend.s))
                    +'&end='+encodeURIComponent(iso(pend.day,pend.e));
    fetch('/calendar/issue/new',{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},body:b})
      .then(function(r){return r.text().then(function(x){
        if(r.ok){
          /* 부분 성공(전용 캘린더 없음 등)은 서버가 괄호 note 로 알린다 —
             조용히 reload 하면 "시간 슬롯이 안 생겼는데 아무 말 없음"이
             된다(독립 리뷰 I1). */
          if(x.indexOf('(')!==-1)alert(x);
          location.reload();
        }else{
          pend._busy=false;
          alert(x.replace(/<[^>]*>/g,' ').replace(/\\s+/g,' ').slice(0,300));
        }});})
      .catch(function(){pend._busy=false;alert('저장 실패 — 네트워크');});
  }
  document.getElementById('ci-save').addEventListener('click',save);
  document.getElementById('ci-cancel').addEventListener('click',hide);
  document.getElementById('ci-title').addEventListener('keydown',
    function(e){
      /* isComposing — 한국어 IME 조합 종료 Enter 가 등록을 쏘면 중복 이슈가
         생긴다(독립 리뷰 I2). */
      if(e.key==='Enter'&&!e.isComposing)save();
    });
  /* 떠 있을 때만 Esc 를 받아 소비한다(#953, #780 3j 「가장 위에 뜬 것 하나만 닫는다」) — 소비하지 않으면
     셸의 fab.js 가 같은 Esc 로 밑의 빠른 액션·서랍까지 닫는다. 이 처리기가 셸 번들보다 먼저 등록돼 먼저
     돈다(본문 인라인 → `</body>` 앞 셸). 창 안 포커스는 숨겨진 칸에 남지 않게 푼다 — 소비한 Esc 는
     keys.js 가 건너뛰어 입력칸 blur 를 해 주지 않는다. */
  document.addEventListener('keydown',function(e){
    if(e.key!=='Escape'||e.defaultPrevented||pop.style.display==='none')return;
    e.preventDefault();
    var a=document.activeElement;
    hide();
    if(a&&pop.contains(a)&&a.blur)a.blur();
  });
})();
""",
    # 접두가 있을 때만 싣는 주소 조각(`ui.BasedJS`) — 원문은 개인 모드 글자 그대로다.
    (("fetch('/calendar/issue/new'", "fetch(@B@+'/calendar/issue/new'"),))


def _one(form, key, default=""):
    v = form.get(key)
    return (v[0] if v else default) or default


_KST = datetime.timezone(datetime.timedelta(hours=9))


def _parse_ts(s):
    """요청 시각 문자열을 파싱해 미러 저장 꼴 `YYYY-MM-DDTHH:MM:SS+09:00` 로
    정규화한다. 실패하면 None — 화면 밖에서 오는 POST 가 미러에 쓰레기를
    넣지 못하게 하는 유일한 관문이다(세 핸들러가 전부 이 함수만 거친다).

    **오프셋 없는(naive) 값은 거절한다.** `cal_source._key()` 가 저장된
    시각 문자열을 `s[:16]` 로 잘라 셀 위치를 비교한다 — 오프셋이 다르거나
    없는 값은 파싱은 되지만 잘린 문자열이 가리키는 셀이 실제 순간과
    어긋난다(크래시도 거절도 없이 조용히 옆 칸에 앉는다). 그래서 이 함수는
    **항상 KST 로 정규화한 뒤에만** 저장 가능한 문자열을 돌려준다 — `Z` 나
    다른 오프셋이 와도 거절하지 않고 서울 벽시계 시각으로 환산한다(가리키는
    순간은 이미 명확하므로 거절보다 변환이 유용하다)."""
    try:
        dt = datetime.datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(_KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")


def _cal_back(raw):
    """달력으로 돌아갈 주소 — `/calendar` 와 그 쿼리만 받는다(열린 리다이렉트 금지).
    쿼리 문자 집합은 issues.safe_back 과 같다(이슈 #780)."""
    if re.fullmatch(r"/calendar(\?[A-Za-z0-9=&,%._-]*)?", raw or ""):
        return raw
    return "/calendar"


def _hm_iso(day, hm):
    """`2026-09-28` + `14:30` → `2026-09-28T14:30:00+09:00`(KST 벽시계, 이슈 #780 spec 3e).
    꼴이 틀리면 None — 값의 실재 검사는 `_parse_ts` 가 한다."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or "") \
            or not re.fullmatch(r"\d{2}:\d{2}", hm or ""):
        return None
    return f"{day}T{hm}:00+09:00"


def parse_event_path(path):
    """`/calendar/event/<...>` → (eid|None, action). 모르는 경로는 (None, "")."""
    parts = [p for p in (path or "").split("/") if p]
    if len(parts) < 3 or parts[0] != "calendar" or parts[1] != "event":
        return None, ""
    if len(parts) == 3 and parts[2] in ("move", "new"):
        return None, parts[2]
    if len(parts) == 4 and parts[3] == "delete":
        return parts[2], "delete"
    return None, ""


def handle_event_move(form):
    """블록 이동·리사이즈 저장. 평문 `ok`/사유(fetch 전용). 상세 화면의 시각 폼은
    `day`·`from`·`to`(+`back` 이면 302)를 보낸다(이슈 #780 spec 3e).

    **저장 계약은 절대 시각이다** — 화면이 이동량이 아니라 목표 시각을 보낸다.
    소유권은 `calsync.mark_local_move` 가 한 겹 더 진다(그물은 두 겹)."""
    eid = _one(form, "id")
    start_raw, end_raw = _one(form, "start"), _one(form, "end")
    if not start_raw and not end_raw and _one(form, "day"):
        start_raw = _hm_iso(_one(form, "day"), _one(form, "from")) or ""
        end_raw = _hm_iso(_one(form, "day"), _one(form, "to")) or ""
    s, e = _parse_ts(start_raw), _parse_ts(end_raw)
    if not eid or s is None or e is None:
        return 400, "시각 형식이 아니다", ""
    if e < s:
        # 0초 이동(e == s)은 어색하지만 막지 않는다 — 여기서 거절하는 것은
        # "끝이 시작보다 이르다"는 역전뿐이다(handle_event_new 의 e <= s 와
        # 다른 규칙 — 새 일정은 길이 0 이 무의미하지만, 기존 일정을 순간으로
        # 접는 이동은 그저 드문 값일 뿐 저장을 막을 이유가 아니다).
        return 400, "끝이 시작보다 이르다", ""
    conn = tracker.connect()
    try:
        ev = conn.execute("SELECT allday FROM cal_event WHERE id=? AND deleted=0",
                          (eid,)).fetchone()
        if ev is not None and ev["allday"]:
            # 종일 일정은 시각이 없다 — 화면만 막던 것을 서버도 막는다(이슈 #780).
            return 400, "종일 일정은 시각으로 옮길 수 없다", ""
        if not calsync.mark_local_move(conn, eid, s, e):
            return 400, "옮길 수 없는 일정이다", ""
    finally:
        conn.close()
    back = _one(form, "back")
    return (200, "ok", _cal_back(back)) if back else (200, "ok", "")


def handle_event_new(form):
    """빈 슬롯 끌어 새 일정. **`title` 은 선택**이다 — 화면(`web/caldrag.js`
    의 `save()`)이 드래그가 끝난 뒤(pointerup, 손짓과 안 겹친다) `prompt()`
    로 물어 실어 보내고, 취소·빈 값이면 아래 `(제목 없음)` placeholder 가
    산다(독립 리뷰 I5 — 이전엔 peek 의 [편집]이 채워 줄 것이라고만 적혀
    있었는데 그 버튼은 실제론 편집 화면이 아니라 이슈 상세로 여는 링크였다.
    실제 편집은 stage 3 몫 — 제목·본문 push 는 "이동" 과 "제목 변경"을
    구분해야 하는데, 지금 push 는 그 구분 없이 이동만 보낸다(리뷰 I-2))."""
    s, e = _parse_ts(_one(form, "start")), _parse_ts(_one(form, "end"))
    if s is None or e is None:
        return 400, "시각 형식이 아니다", ""
    if e <= s:
        # 길이 0(e == s)도 거절한다 — handle_event_move 와 달리 여기는 아직
        # 없는 일정을 만드는 자리라, 길이 0 인 새 일정은 애초에 의미가 없다.
        return 400, "끝이 시작보다 이르거나 같다", ""
    title = _one(form, "title") or "(제목 없음)"
    conn = tracker.connect()
    try:
        if not calsync.mark_local_new(conn, title, s, e):
            return 400, "전용 캘린더가 없다", ""
    finally:
        conn.close()
    return 200, "ok", ""


def handle_issue_new(form):
    """POST /calendar/issue/new — 달력 빈 칸 클릭으로 이슈 등록(이슈 #214).
    fetch 전용 평문(302 없음). 마감(due)은 누른 칸 날짜. 시간 그리드 칸이면
    start/end 가 함께 오고, 그 슬롯을 전용 캘린더 일정으로 만들어 이슈에
    연결한다(mark_local_new 의 issue_id).

    **일정 생성 실패(전용 캘린더 미설정)는 이슈 등록을 막지 않는다** — 이슈는
    이미 사실이므로 평문으로 정직하게 알린다(부분 성공 계약, handle_merge_api
    의 논거와 같다). 제목은 이벤트와 달리 필수다 — 이슈 목록에 "(제목 없음)"
    이 쌓이는 것은 placeholder 가 아니라 쓰레기다."""
    title = (_one(form, "title") or "").strip()
    if not title:
        return 400, "제목이 비었다", ""
    due = (_one(form, "due") or "").strip()
    try:
        # 재직렬화 — 3.11+ fromisoformat 은 basic format('20260901')도 통과
        # 시키므로 저장 전에 정규형으로 편다(독립 리뷰 Minor).
        due = datetime.date.fromisoformat(due).isoformat()
    except ValueError:
        return 400, f"날짜 형식이 아니다: {due[:20]}", ""
    s_raw, e_raw = _one(form, "start"), _one(form, "end")
    s = _parse_ts(s_raw) if s_raw else None
    e = _parse_ts(e_raw) if e_raw else None
    if (s_raw or e_raw) and (s is None or e is None):
        return 400, "시각 형식이 아니다", ""
    if s is not None and e is not None and e <= s:
        return 400, "끝이 시작보다 이르거나 같다", ""
    conn = tracker.connect()
    try:
        # 출처(이슈 #619 A2) — 달력 칸에서 연 이슈다.
        iid = tracker.create(conn, title, due=due, size="M",
                             src=("web", "달력 등록"))
        if iid is None:
            return 500, "이슈를 만들지 못했다", ""
        note = ""
        if s is not None:
            if not calsync.mark_local_new(conn, title, s, e, issue_id=iid):
                note = " (전용 캘린더가 없어 시간 슬롯 없이 마감만 등록)"
        try:
            tracker.add_log(conn, iid,
                            f"[달력 등록] {due} 칸에서 등록"
                            + (f" — {s[11:16]}~{e[11:16]} 슬롯 일정 연결"
                               if s is not None and not note else ""))
        except sqlite3.Error:
            pass  # 등록은 이미 사실 — 로그 실패가 결과를 뒤집으면 안 된다
    finally:
        conn.close()
    return 200, f"ok #{iid}{note}", ""


def handle_event_delete(eid, form):
    """peek 의 [삭제]. 로컬 표시일 뿐이고 구글 삭제는 push 가 `owned=1` 확인
    후에만 한다(`gcal delete` 의 dry-run 기본값도 그대로 유지된다)."""
    conn = tracker.connect()
    try:
        if not calsync.mark_local_delete(conn, eid):
            return 400, "지울 수 없는 일정이다", ""
    finally:
        conn.close()
    back = _one(form, "back")
    # 상세 화면의 삭제 폼만 back 을 싣는다 — 작은 창의 fetch 삭제는 지금처럼 ok(이슈 #780).
    return (200, "ok", _cal_back(back)) if back else (200, "ok", "")


PEEK_KEYS = ("title", "start_at", "end_at", "location", "body", "category",
             "issue_id", "owned", "allday")


def peek_data(events):
    """peek 이 읽을 payload. **`</` 를 이스케이프한다** — 본문에 `</script>` 가
    있으면 스크립트가 거기서 끊겨 페이지가 통째로 깨진다(사용자가 제목에 무엇을
    넣든 화면이 살아야 한다)."""
    payload = {e["id"]: {k: e.get(k) for k in PEEK_KEYS} for e in events}
    raw = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/json" data-peek="1">{raw}</script>'


def _event_when(row):
    """일정 페이지의 읽을 수 있는 시각 표기.

    종일은 그대로 찍으면 안 읽힌다 — 구글의 종료일은 **배타적 다음날**이라
    하루짜리 종일 일정도 `2026-08-24 ~ 2026-08-25` 로 보인다(리뷰 지적:
    "중복된 날짜에 오프셋이 붙은 것처럼" 읽힌다). 포함 종료일로 한 번 빼서
    보여준다. 시간 있는 일정은 초·타임존 오프셋을 뗀 `YYYY-MM-DD HH:MM` 만
    남긴다 — 원본 ISO(`2026-08-24T09:00:00+09:00`)를 그대로 찍지 않는다."""
    if row["allday"]:
        try:
            end_incl = (datetime.date.fromisoformat(row["end_at"])
                        - datetime.timedelta(days=1)).isoformat()
        except ValueError:
            end_incl = row["end_at"]
        rng = (row["start_at"] if end_incl == row["start_at"]
               else f'{row["start_at"]} ~ {end_incl}')
        return f'{rng} 종일'

    def hm(ts):
        return (ts or "").replace("T", " ")[:16]
    return f'{hm(row["start_at"])} ~ {hm(row["end_at"])}'


def render_event_page(eid, token="", back=""):
    """JS 가 죽어도 열리는 폴백. peek 은 이 위에 얹는 가속이다."""
    back = _cal_back(back)
    conn = tracker.connect()
    try:
        row = conn.execute(
            "SELECT * FROM cal_event WHERE id=? AND deleted=0",
            (eid,)).fetchone()
        # 구글에서 내려온 제목·본문은 자유 문장이라 `#N` 이 산다(이슈 #715).
        # 확인은 한 번이고, 실존하는 번호만 링크한다.
        known = (tracker.known_refs(conn, row["title"], row["body"])
                 if row is not None else set())
    finally:
        conn.close()
    if row is None:
        return ui.page("일정", ui.alert("없는 일정", "지워졌거나 창 밖이다", ""),
                       active="/calendar")
    when = _event_when(row)
    move = ""
    if row["owned"] and not row["allday"]:
        s = row["start_at"] or ""
        e = row["end_at"] or ""
        if s[:10] and s[:10] == e[:10]:
            move = (f'<form method="post" action="{ui.base()}/calendar/event/move" class="evmove">'
                    f'<input type="hidden" name="token" value="{ui.esc(token)}">'
                    f'<input type="hidden" name="id" value="{ui.esc(eid)}">'
                    f'<input type="hidden" name="back" value="{ui.esc(back)}">'
                    f'<label>날짜 <input type="date" name="day" value="{ui.esc(s[:10])}" required></label>'
                    f'<label>시작 <input type="time" name="from" value="{ui.esc(s[11:16])}" required></label>'
                    f'<label>끝 <input type="time" name="to" value="{ui.esc(e[11:16])}" required></label>'
                    '<button type="submit" class="btn sm">시각 저장</button></form>')
        else:
            # 다른 길을 안내하지 않는다(판정 F-2) — 24시간 이상인 블록은 달력 끌기도
            # 시작을 0 으로 당겨도 끝이 그날을 넘어 저장이 400 이고(web/caldrag.js),
            # 확인하지 않은 길을 새로 가리키지 않는다.
            move = '<p class="meta">여러 날에 걸친 일정은 여기서 시각을 못 바꾼다.</p>'
    act = ""
    if row["owned"]:
        # `owned=0` 엔 삭제 주소를 안 낸다 — 서버도 거절하지만(Task 10), 화면이
        # 못 하는 일을 버튼으로 내밀면 사용자가 서버 오류로 배운다.
        # **확인 없이 되돌릴 수 없는 쪽으로 갔다**(독립 리뷰 I3) — 이 저장소의
        # 다른 삭제 폼 전부(memos·meetings·issues 등)가 `confirm()` 을 두는데
        # 여기만 빠져 있었다. C1 이 고쳐진 지금은 확정 삭제가 5분 안에
        # 구글·폰까지 나간다.
        act = (f'<form method="post" action="{ui.base()}/calendar/event/{ui.esc(eid)}'
               f'/delete" '
               'onsubmit="return confirm(\'이 일정을 삭제할까요? 되돌릴 수 '
               '없습니다\')"><input type="hidden" name="token"'
               f' value="{ui.esc(token)}">'
               f'<input type="hidden" name="back" value="{ui.esc(back)}">'
               f'<button class="btn sm danger">삭제</button></form>')
    body = (f'<div class="card">'
            f'<h3>{ui.link_refs(ui.esc(row["title"]), known)}</h3>'
            f'<p class="muted">{ui.esc(when)}</p>'
            + (f'<p>{ui.esc(row["location"])}</p>' if row["location"] else "")
            + (f'<p>{ui.link_refs(ui.esc(row["body"]), known)}</p>'
               if row["body"] else "")
            # id 는 오늘 INTEGER 라 안전하지만, 자매 삭제 링크가
            # encodeURIComponent 를 쓰는 것과 짝을 맞춘다(리뷰 지적).
            + (f'<p><a href="{ui.base()}/issues/{urllib.parse.quote(str(row["issue_id"]))}'
               f'?back=/calendar">이슈로</a></p>' if row["issue_id"] else "")
            # 삭제는 주 동작(시각 저장)과 떨어진 카드 끝 오른쪽에 둔다(단추 꼴 규칙 4, #1180)
            + move + (f'<div class="btns end">{act}</div>' if act else "")
            + f'<p><a href="{ui.addr(ui.esc(back))}">달력으로</a></p>' + '</div>')
    return ui.page("일정", body, active="/calendar")
