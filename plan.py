"""'/plan' 일정 — 생애주기 큐 간트 (이슈 #49).

spec: specs/2026-08-16-plan-screen-design.md. 시안 3라운드(E2)의 구현.
로컬 SQLite 만 읽는 동기 렌더(외부 I/O 없음).

막대는 손으로 긋는 게 아니라 **순서×크기×용량으로 계산**된다(예측 엔진
`forecast`, 순수 함수). 착수·완료는 상태 전이의 실측(started_at·done_at)이고,
완료 행은 실측 막대로 굳는다. 좌표는 창 기준 % — 저장 조작은 좌표가 아니라
값(ids 순서·days)으로 보낸다.

## 결정 이력 — 실행 단계 deviation (이슈 #141, 2026-08-21)

계획 밖에서 바뀐 값들. 전부 **라이브 실측이 근거**다(계획 문서엔 없다).

- `GHOST_OFFSET_PX`(막대 끝 → 유령 ○) — 처음엔 `GHOST_GAP_DAYS=2.0` 이라는
  **일수**였다. 일수는 배율에 비례해 픽셀이 되므로 확대를 줄이면 유령이 기간
  손잡이 탭 영역 안으로 들어온다(독립 리뷰 I2). `calc(% + px)` 로 바꿔 배율과
  무관하게 만들었다.
- 유령 불투명도 .42 → .55, 그리고 애초에 막대 끝에서 띄운 것 자체 — 첫 판은
  막대 끝에 딱 붙여 손잡이와 같은 자리에 섰고 화면에서도 막대에 묻혔다
  (390px 캡처 실측).
- `.gmark[data-duedrag]` 의 **가로 음수 마진 제거** — 탭 영역을 넓히려고
  `margin:… -7px …` 을 걸었더니 마커가 제 날짜에서 7px 왼쪽에 섰다(실측:
  day 0.50 자리가 day −0.31). 같은 결함이 옛 로드맵 마커에도
  2026-08-15 부터 있었고 그 주석은 반대로 적혀 있었다 — 함께 고쳤다(로드맵은 #2348 판 3 로 걷혔다).

## 보기(이슈 #2348 판 3)

이 화면은 일정(간트)과 달력을 합친 한 쪽이다. 나눔 단추는 등록부 보기(`reg.view` — google 플러그인의 월·주·일)에
코어 「간트」를 맨 끝에 붙인 것이고(`view_bar`), 등록 보기가 없으면 나눔 없이 간트만 선다. 첫 보기는 주소의 `view=`,
없으면 서버 기억 `plan.view`(옛 달력의 `cal.view` 는 읽기만), 그것도 없으면 「주」다(`view_pref`). 폰은 기기마다
localStorage `cal-view-phone` 이 기억한다(`_phone_view_js`). 보기 계약은 `render_page` 머리말.
"""
import datetime
import itertools
import html
import json
import math
import re
import sqlite3
import urllib.parse

import reserve
import tracker
import ui

WINDOW_WEEKS = 6          # 창: 지난주 월요일부터 6주(42일) 고정
DONE_SHOW_DAYS = 7        # 실적 절 노출 범위(라운드 3 결정: 최근 7일)
CAP_DEFAULT = 2.0         # 하루 처리량(일감일수/일) — M(하루짜리) 기준 주 10건
CAP_MIN, CAP_MAX = 0.25, 10.0
# 크기 → 일감일수. tracker.SIZE_LABEL(반나절/하루/이틀+)의 수치화. 미지정은 M.
EFFORT_DAYS = {"S": 0.5, "M": 1.0, "L": 2.0}
SIM_THRESHOLD = 0.5       # 진단: 제목 토큰 Jaccard 임계
STALE_SCAN_DAYS = 90      # 진단: 정체 판정(갱신 없음 일수)
# ── 유령 ○(마감 놓기) ↔ 기간 조정 손잡이 분리 ──────────────────────────
# 간격을 **일수로 잡으면 안 된다**: 일수는 배율에 비례해 픽셀이 되므로, 확대를
# 줄이면(zmin) 같은 간격이 손잡이 탭 영역 안으로 들어온다. 그러면 좁은 막대의
# 손잡이가 영영 안 잡히고, 그 자리에서 손을 떼는 순간 엉뚱한 마감이 저장된다
# (독립 리뷰 I2 — 커밋 2가 z=1.5 한 점에서만 풀었던 결함이 zmin 쪽에 그대로
# 남아 있었다). `left:calc(<창 기준 %> + <px>)` 로 **배율과 무관한 픽셀 오프셋**
# 을 준다 — CSS 가 % 와 px 를 함께 계산해 주므로 배율이 아무리 낮아도 분리가
# 유지된다.
HND_OUTSIDE_PX = 6.0      # .gbar .hnd 가 막대 오른쪽 밖으로 넘긴 탭 영역
GHOST_PAD_PX = 5.0        # 유령의 왼쪽 탭 여백(.gmark.ghost[data-duedrag])
GHOST_OFFSET_PX = 18.0    # 막대 오른쪽 끝 → 유령 중심. 아래 불변식이 근거다
# 유령의 탭 영역 왼쪽 끝(offset − pad)이 손잡이 탭 영역 오른쪽 끝(+outside)보다
# 뒤에 서야 한다. 여유 7px — 손가락 하나가 두 조작 사이에서 흔들리지 않을 만큼.
assert GHOST_OFFSET_PX - GHOST_PAD_PX - HND_OUTSIDE_PX >= 7.0


# 간트 행의 폼·이슈 링크가 돌아올 자리(이슈 #2348 판 3 최종 리뷰 Important 1). 맨 `/plan` 은 판 3 부터 기억한 보기(없으면
# 데스크톱 「주」)라 `back=/plan` 이면 간트에서 「제외」를 누르고 달력으로 떨어진다 — 폰은 서버가 「주」를 그린 뒤 폰 기억
# 스크립트가 다시 바꿔 열어 두 번 그리고, 스크롤 열쇠(`web/scroll_keep.js`, 경로+질의)가 어긋나 자리를 잃는다. 그래서 간트는
# `view=gantt` 를 싣는다. 플러그인을 끈 설치에서도 `gantt` 는 늘 유효한 보기다(`view_pref`).
GANTT_BACK = "/plan?view=gantt"


def gantt_back(src="", cap_raw=""):
    """간트로 돌아올 주소 — `GANTT_BACK` 에 나눔 단추 꼬리(`view_bar` 의 `keep`: `src`·`cap` 순)를 같은 순서로 잇는다.
    나눔 단추로 들어온 주소(`remember` 302 뒤)와 글자가 같아야 스크롤 열쇠가 맞는다. 값은 인코딩한다 — `issues.safe_back`
    의 문자 집합(`[A-Za-z0-9=&,%._-]`)을 지나야 한다."""
    return (GANTT_BACK + (f"&src={urllib.parse.quote(src)}" if src else "")
            + (f"&cap={urllib.parse.quote(cap_raw, safe='')}" if cap_raw else ""))


def cap_float(raw):
    """?cap= 실수화 — 비수치는 기본값, 범위는 clamp(엔진에 0 이 들어가면
    나눗셈이 터지고, 극단값은 막대가 다 뭉개진다)."""
    try:
        c = float(raw)
    except (TypeError, ValueError):
        return CAP_DEFAULT
    return max(CAP_MIN, min(CAP_MAX, c))


def window(today=None):
    """(start, end) — 오늘이 낀 주의 월요일 − 1주부터 6주. end 미포함.
    start 가 항상 월요일이라 주말 음영 위치가 상수가 된다."""
    t = (datetime.date.fromisoformat(today) if today
         else datetime.date.today())
    monday = t - datetime.timedelta(days=t.weekday())
    start = monday - datetime.timedelta(weeks=1)
    return start, start + datetime.timedelta(weeks=WINDOW_WEEKS)


def next_workday(d):
    while d.weekday() >= 5:
        d += datetime.timedelta(days=1)
    return d


def workday_to_cal(base, w):
    """근무일 오프셋 w(float, ≥0) → base(근무일)로부터의 달력 일수(float).

    정수부만큼 근무일을 걷고(주말은 달력 일수만 늘며 건너뜀) 소수부는 그
    근무일 안의 위치다. base 가 주말이면 호출 전에 next_workday 로 옮겨야
    한다 — 여기서 옮기면 '오늘'이 이틀 밀린 채 좌표만 맞는 화면이 된다."""
    full = int(w)
    frac = w - full
    d, cal = base, 0.0
    for _ in range(full):
        d += datetime.timedelta(days=1)
        cal += 1
        while d.weekday() >= 5:
            d += datetime.timedelta(days=1)
            cal += 1
    return cal + frac


def workday_span(base, w0, w1):
    """(w0, w1) 근무일 구간 → 달력 일수 (left, right). 끝이 정확히 경계(다음
    근무일 0시)면 마지막 근무일의 끝으로 당긴다 — 금요일까지 일하는 막대가
    시각적으로 주말을 덮으면 화면이 거짓말한다."""
    a = workday_to_cal(base, w0)
    if w1 > w0 and abs(w1 - round(w1)) < 1e-9:
        b = workday_to_cal(base, round(w1) - 1) + 1.0
    else:
        b = workday_to_cal(base, w1)
    return a, b


def finish_date(base, w1):
    """예측 끝 w1 이 떨어지는 **마지막 근무 달력 날짜** — 지각 판정의 기준."""
    _, b = workday_span(base, 0.0, max(w1, 0.0))
    return base + datetime.timedelta(days=max(int(math.ceil(b - 1e-9)) - 1, 0))


def forecast(items, cap=CAP_DEFAULT):
    """rank 순 큐 → [{'id','w0','w1','dur'}] 근무일 캐스케이드(순수 함수).

    dur = plan_days(수동, 근무일 그대로) 또는 effort/cap. 커서는 항목을
    차례로 소비한다 — 하루 2건(cap=2, M 기준)은 반일씩 전진하는 것과 등가다."""
    out, cur = [], 0.0
    for it in items:
        pd = it.get("plan_days")
        if pd:
            dur = float(pd)
        else:
            dur = EFFORT_DAYS.get(it.get("size") or "M", 1.0) / cap
        out.append({"id": it["id"], "w0": cur, "w1": cur + dur, "dur": dur})
        cur += dur
    return out


def deadline_of(row):
    """행의 판정 기준일 — due·promised 중 이른 쪽(둘 다 없으면 None)."""
    ds = [d for d in (row.get("due"), row.get("promised")) if d]
    return min(ds) if ds else None


def parse_date(s):
    try:
        return datetime.date.fromisoformat((s or "")[:10])
    except (ValueError, AttributeError):
        return None


# ── 진단(순수 함수) ──────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[^\w가-힣]+")
_PREFIX_RE = re.compile(r"^\[([^\]]+)\]")
# 분할 사슬 접두 `[k/N]`(이슈 #115) — 진단에서 제외한다: 서로 다른 사슬의
# `[2/3]` 끼리 묶이거나 분할 형제가 유사 중복 후보로 뜨는 오검출 방지(리뷰 10).
_PAN_PREFIX_RE = re.compile(r"^\[\d+/\d+\]\s*")


def title_tokens(t):
    return {w for w in _TOKEN_RE.split((t or "").lower()) if len(w) >= 2}


def similar_pairs(rows, threshold=SIM_THRESHOLD, dismissed=frozenset()):
    """열린 이슈 중 제목 토큰 Jaccard ≥ threshold 쌍 — 유사도 내림차순.
    이미 같은 사슬(한쪽이 다른 쪽의 parent)인 쌍과 "서로 다른 일" 판정
    기억(dismissed — tracker.scan_dismissed 의 {(a,b)} a<b)은 뺀다(이슈 #51:
    같은 쌍 재질문 금지)."""
    out = []
    for a, b in itertools.combinations(rows, 2):
        if a.get("parent_id") == b["id"] or b.get("parent_id") == a["id"]:
            continue
        if (min(a["id"], b["id"]), max(a["id"], b["id"])) in dismissed:
            continue
        ta = title_tokens(_PAN_PREFIX_RE.sub("", a["title"] or ""))
        tb = title_tokens(_PAN_PREFIX_RE.sub("", b["title"] or ""))
        if not ta or not tb:
            continue
        j = len(ta & tb) / len(ta | tb)
        if j >= threshold:
            out.append((j, a, b))
    out.sort(key=lambda x: -x[0])
    return out


def prefix_groups(rows):
    """제목 접두 `[태그]` 2건 이상 묶음 — {태그: [rows]}, 건수 내림차순."""
    g = {}
    for r in rows:
        if _PAN_PREFIX_RE.match(r["title"] or ""):
            continue                    # 분할 사슬 접두는 묶음 대상이 아니다
        m = _PREFIX_RE.match(r["title"] or "")
        if m:
            g.setdefault(m.group(1), []).append(r)
    return dict(sorted(((k, v) for k, v in g.items() if len(v) >= 2),
                       key=lambda kv: -len(kv[1])))


def stale_rows(rows, today=None, days=STALE_SCAN_DAYS):
    t = (datetime.date.fromisoformat(today) if today
         else datetime.date.today())
    cut = (t - datetime.timedelta(days=days)).isoformat()
    return [r for r in rows if (r.get("updated") or "")[:10] < cut]


# ── 렌더 ────────────────────────────────────────────────────────────────

_CSS = """<style>
/* 두 손가락은 **브라우저 것**이다(이슈 #145). 전엔 `touch-action:pan-x pan-y` 로
   핀치를 채 와 시간축 확대에 썼는데, 폰 실기기에서 기본 핀치줌과의 경합이 매번
   같게 떨어지지 않았다 — 같은 동작이 시간축을 키우기도, 페이지를 키우기도 했다.
   그래서 **안 건다**: 핀치는 평범한 페이지 확대고 시간축은 ＋－⟲ 로 키운다.
   마커의 `touch-action:none` 은 드래그 몫이라 그대로다(그건 한 손가락 계약). */
.gwrap{overflow-x:auto;margin:6px -12px -11px}
.gantt{position:relative;min-width:calc(var(--z,1.5)*100%)}
.gscale{display:flex;border-top:1px solid var(--border)}
.gscale .glabel{font-weight:650;color:var(--muted);font-size:calc(11px * var(--uz, 1))}
.gscale .gtrack{height:34px;font-size:10.5px;color:var(--muted);
  min-height:34px}
.gscale .wk{position:absolute;top:3px;white-space:nowrap}
.gantt .row{display:flex;align-items:stretch;gap:0;padding:0;min-height:38px;
  border-top:1px solid var(--border)}
/* 좌측 항목 열은 가로 스크롤에 **고정**한다(이슈 #64 4항) — 줌을 키우면
   트랙만 길어지는 게 아니라 라벨까지 왼쪽으로 흘러 나가, 확대할수록 "이게
   어느 이슈의 막대인지"를 못 읽었다. 배경을 깔아야 밑을 지나는 막대가 글자를
   뚫고 올라오지 않고, z-index 는 트랙 안 마커 최댓값(.gbadge 3)보다 커야 한다. */
.glabel{flex:none;width:138px;padding:4px 4px 4px 10px;font-size:calc(11.5px * var(--uz, 1));
  line-height:1.3;overflow:hidden;display:flex;align-items:center;gap:4px;
  position:sticky;left:0;z-index:6;background:var(--surface);
  border-right:1px solid var(--border)}
/* 데스크탑 레일 구간(ui.CSS 의 1180/1280 문턱과 짝 — 이슈 #167)에서는 라벨
   열을 넓힌다. 폰 기준 138px 이라 제목이 대부분 잘리는데(좁으면 '[알파은행
   PoC]…' 처럼 대괄호 접두만 남고 정작 제목이 안 보인다), 레일 판에서는
   본문이 924~1680px 라 줄 자리가 있다. 트랙은 flex:1 이라 남는 폭을 먹는다.
   **이 규칙이 ui.CSS 가 아니라 여기 사는 이유**: 간트 CSS 는 <head> 가 아니라
   본문 안 <style> 로 들어온다. ui.CSS 에 `.glabel` 을 두면 같은 특이도로는
   문서 순서에서 지고, 이기려면 `.gantt .glabel` 두 겹이 필요하다 — 그 특이도
   경쟁은 다음 사람이 또 밟는다. 같은 파일 세 줄 아래 두면 138 을 고치는 사람
   눈에 이 규칙이 함께 들어온다. */
/* 중간 폭(1024·가로 폰 844)도 넓힌다(#760 G3-10) — 138px 이라 제목이 8자에서
   잘리고 트랙은 581px 가 남았다. 두 레일 규칙보다 **앞**이어야 문서 순서로
   그 둘에 진다(특이도가 같다). 간트 머리(.gscale)도 같은 클래스라 함께 는다. */
@media (min-width:768px){.glabel{width:220px}}
@media (min-width:1180px){.glabel{width:300px}}
@media (min-width:1280px){.glabel{width:340px}}
.glabel .drag-h{margin:0}
.glabel .tx{min-width:0}
.glabel .id{color:var(--muted);font-size:calc(10.5px * var(--uz, 1));display:block}
.glabel .nm{display:block;overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap}
.gtrack{flex:1;position:relative;min-height:38px}
/* 막대 어휘 셋(이슈 #64 5항) — **채움 = 실측, 빈 칸 = 예측**.
     .done  실적(완료)          초록 채움
     (기본) 진행 중             파랑 채움
     .plan  아직 착수 안 함     파랑 점선 빈 칸
   색만 다르게 두면(초록/파랑) 명도가 비슷해 흑백 캡처·야간 화면에서 구분이
   사라진다 — 채움/빈 칸은 색과 무관하게 읽힌다(ui.CSS '색으로만 말하지
   않는다'와 같은 규칙). 진행 중인 건은 오늘선에서 갈라 왼쪽 실측 + 오른쪽
   예측 두 토막으로 그린다. */
.gbar{position:absolute;top:50%;margin-top:-8px;height:16px;border-radius:5px;
  background:var(--accent);opacity:.92;z-index:1;
  min-width:var(--gbar-floor,0px)}
.gbar.done{background:var(--ok);opacity:1}
.gbar.late{background:var(--danger)}
.gbar.plan{background:var(--surface);border:1.5px dashed var(--accent);
  opacity:1}
.gbar.plan.late{border-color:var(--danger);background:var(--danger-bg)}
/* 막대 바닥 폭(#780 gate3). 폰·세로 태블릿(거친 포인터)에선 막대가 18px 아래로
   안 그려진다. 예전엔 폰 시트 그룹 바의 여백이 같은 이름(`.gbar`) 탓에 이 막대에
   새어 들어와 바닥 폭 노릇을 했다 — #792 에서 시트 쪽 이름을 `.sgbar` 로 갈랐고,
   폭은 여기서만 정한다.
   유령 ○ 도 이 값을 읽어 **그려진** 막대 끝 뒤에 선다(`_lifecycle_marks`) —
   예상 끝(bar_r)에 세우면 짧은 막대의 손잡이 탭 영역을 유령이 덮는다. */
@media (max-width:1179px) and (pointer:coarse){.gantt{--gbar-floor:18px}}
/* 손잡이는 **탭 영역**(22px)과 **보이는 줄**(4px)을 따로 든다. 예전엔 한
   요소가 둘을 겸했는데(padding 으로 영역을 넓히고 그 영역을 칠함), 전역
   box-sizing:border-box 때문에 실제로 12×12 덩어리가 칠해졌다 — 채운 막대
   위에서는 흰 줄로 보여 티가 안 났지만, 빈 막대(.plan)를 들이자 최소폭
   막대를 통째로 덮어 '채운 막대'로 읽혔다(이슈 #64 5항 캡처 실측). 탭 영역은
   막대 오른쪽 밖으로 6px 넘긴다 — 좁은 막대를 밖에서 잡을 수 있어야 한다. */
.gbar .hnd{position:absolute;top:0;bottom:0;right:-6px;width:22px;
  cursor:ew-resize;touch-action:none}
.gbar .hnd::after{content:"";position:absolute;top:1px;bottom:1px;right:8px;
  width:4px;border-radius:2px;background:rgba(255,255,255,.75)}
.gbar.plan .hnd::after{background:var(--accent);opacity:.85}
/* 행 왼쪽 색 막대 — 라벨 열에서도 상태가 읽힌다(막대가 창 밖으로 밀려도). */
.gantt .row.done .glabel{box-shadow:inset 3px 0 0 var(--ok)}
.gantt .row.doing .glabel{box-shadow:inset 3px 0 0 var(--accent)}
.gantt .row.done .nm{color:var(--muted)}
/* 알약이 부모(.id, 10.5px)의 줄 상자를 그대로 쓰면 한글 글자가 배경에 닿아
   잘려 보인다 — inline-block 으로 제 줄높이를 갖게 한다. */
.gtag{font-size:calc(9.5px * var(--uz, 1));font-weight:700;padding:0 4px;border-radius:4px;
  margin-left:3px;white-space:nowrap;display:inline-block;line-height:calc(14px * var(--uz, 1))}
.gtag.ok{background:var(--ok-bg);color:var(--ok)}
.gtag.on{background:var(--accent);color:var(--accent-ink)}
/* 범례 — 글자 옆 실물 조각을 둔다(말로만 쓰면 어느 게 어느 것인지 안 붙는다) */
.gkey{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;
  font-size:calc(11px * var(--uz, 1));color:var(--muted);margin:4px 0 0}
.gkey i{display:inline-block;width:18px;height:9px;border-radius:3px;
  vertical-align:-1px;margin-right:4px}
.gkey i.k-done{background:var(--ok)}
.gkey i.k-doing{background:var(--accent)}
.gkey i.k-plan{background:var(--surface);border:1.5px dashed var(--accent)}
.gkey i.k-late{background:var(--danger)}
.gdot{position:absolute;top:50%;width:9px;height:9px;margin:-4.5px 0 0 -4.5px;
  border:2px solid var(--muted);border-radius:50%;background:var(--surface);
  z-index:2}
.gwait{position:absolute;top:50%;height:0;margin-top:-1px;
  border-top:2px dotted var(--muted);opacity:.75}
/* 시간축 위 표지(.gscale .gtrack·.goff·.gmark·.gduelab·.gbadge·.glinelab)는 보기 설정 글자 크기(--uz)를
   안 따른다 — 날짜 좌표에 선 이름표라 글자만 키우면 겹치고, 시간축은 제 확대(＋－⟲)가 있다(#20317 19절 차트와
   같은 몫). 유령 ○ 의 탭 여백 불변식(GHOST_OFFSET_PX)도 11px 글리프를 전제한다. */
.goff{position:absolute;top:50%;margin-top:-17px;font-size:10px;
  color:var(--muted);left:2px;white-space:nowrap}
.gmark{position:absolute;top:50%;margin-top:-9px;font-size:11px;z-index:2;
  transform:translateX(-50%)}
.gmark.du{color:var(--muted)}.gmark.pm{color:var(--warn)}
/* 마감(○) 끌기(이슈 #141) — touch-action:none 은 마커에만 건다: 트랙 가로
   스크롤·페이지 세로 스크롤은 살아야 한다.
 **가로 음수 마진을 쓰지 마라.** 절대배치 + translateX(-50%) 요소의 박스
   중심은 `left + margin-left` 다 — 탭 영역을 넓히려고 좌우에 음수 마진을 걸면
   그만큼 마커가 **제 날짜에서 왼쪽으로 밀린다**(실측: margin-left −7px 에서
   day 0.50 자리의 마커가 day −0.31 에 섰다 = 7px). padding 만으로 충분하다:
   padding 은 박스를 중심 기준으로 양쪽으로 키우므로 중심이 안 움직인다.
   세로 음수 마진(margin-top)은 padding-top 만큼 되돌리는 몫이라 남긴다. */
.gmark[data-duedrag]{cursor:grab;touch-action:none;padding:4px 7px;
  margin:-13px 0 0}
.gmark[data-duedrag].dragging{cursor:grabbing;color:var(--accent)}
/* 아직 마감이 없는 행의 **유령 ○** — 막대 끝 **조금 뒤**에 흐리게 세워 둔다.
   빈 자리로 두면 "여기를 끌면 마감이 정해진다"를 화면이 말하지 못한다.
   막대 끝에 딱 붙이면 안 된다 — 거기엔 기간 조정 손잡이(.hnd, 막대 밖 6px
   까지가 탭 영역)가 이미 산다. 한 자리에 두 드래그가 겹치면 어느 쪽이 잡힐지
   모르고, 화면에서도 유령이 막대에 묻혀 안 보인다(라이브 캡처 실측). */
.gmark.ghost{opacity:.55;font-weight:700}
/* 유령의 좌우 탭 여백만 좁힌다(공용 7px → GHOST_PAD_PX) — 손잡이와의 분리를
   픽셀로 계산하는 쪽이라 여기 값이 그 계산의 입력이다. 여기도 가로 마진은
   0 이다(위 주석) — 음수 마진을 두면 유령이 왼쪽으로 밀려 손잡이와의 분리가
   그만큼 깎인다. GHOST_OFFSET_PX 불변식이 거짓이 되는 자리다. */
.gmark.ghost[data-duedrag]{padding-left:5px;padding-right:5px;
  margin-left:0;margin-right:0}
.gmark.ghost.dragging{opacity:1}
/* 마감 날짜 글자 — 폰엔 hover 가 없어 title 만으로는 값이 안 읽힌다. */
.gduelab{position:absolute;top:50%;margin-top:4px;font-size:9.5px;
  color:var(--muted);white-space:nowrap;transform:translateX(-50%);
  pointer-events:none;z-index:2}
/* 끄는 동안의 목표 날짜 칩 — 트랙이 아니라 **뷰포트**에 띄운다(.gwrap 의
   overflow-x:auto 안에 두면 창 오른쪽 끝에서 글자가 잘린다). */
.dragtip{position:fixed;transform:translateX(-50%);pointer-events:none;
  background:var(--accent);color:var(--accent-ink);font-size:calc(10.88px * var(--uz, 1));
  padding:2px 7px;border-radius:4px;white-space:nowrap;z-index:99;
  box-shadow:0 2px 6px rgba(0,0,0,.25)}
.gbadge{position:absolute;top:50%;margin-top:-8px;font-size:10px;
  line-height:16px;padding:0 5px;border-radius:5px;white-space:nowrap;
  background:var(--danger-bg);color:var(--danger);font-weight:650;z-index:3}
.gbadge.wb{background:var(--warn-bg);color:var(--warn)}
.gline{position:absolute;top:0;bottom:0;border-left:2px dashed var(--warn);
  opacity:.6;pointer-events:none}
.gline.today{border-left:2px solid var(--danger);opacity:.85}
.glinelab{position:absolute;top:16px;font-size:9.5px;font-weight:650;
  white-space:nowrap;transform:translateX(-50%);padding:0 3px;
  border-radius:4px;background:var(--warn-bg);color:var(--warn);z-index:3;
  pointer-events:none}
/* 절 제목은 띠는 전폭으로 두고 **글자만** 고정한다 — 띠까지 sticky 로 만들면
   배경이 트랙 폭을 못 덮어 확대 시 줄이 끊겨 보인다. */
.seclab{display:block;padding:5px 12px;font-size:calc(11px * var(--uz, 1));
  font-weight:700;color:var(--muted);border-top:1px solid var(--border);
  background:var(--surface-2);letter-spacing:.02em}
.seclab .sk{position:sticky;left:0;display:inline-flex;align-items:center;
  gap:6px}
/* 우측 조작 열은 **모든 행에 같은 폭**으로 둔다 — 행마다 버튼 유무로 폭이
   갈리면 트랙 폭이 어긋나 시간축이 행마다 다른 자가 된다. 버튼 묶음(.rabtns)과
   행 메뉴 ⋯ 가 가로로 선다(#780). */
.rowact{flex:none;width:80px;display:flex;flex-direction:row;
  align-items:center;justify-content:flex-end;padding-right:4px;gap:2px;
  position:sticky;right:0;z-index:6;background:var(--surface);
  border-left:1px solid var(--border)}
.rowact .rabtns{display:flex;flex-direction:column;align-items:flex-end;gap:2px}
.rowact button{border:0;background:none;color:var(--muted);font-size:calc(11.5px * var(--uz, 1));
  padding:3px 4px;cursor:pointer;white-space:nowrap}
.rowact .rowmenu>summary{min-width:26px;min-height:26px}
/* 계획 기간 칸(#780 3e) — 열 왼쪽(트랙 오른쪽 끝 위)에 겹쳐 띄워 행 높이·열 폭을
   안 바꾼다. 평소 투명하고 마우스를 안 받는다(막대 끝 손잡이를 가리지 않게).
   포커스가 행에 들어오거나 마우스가 조작 열 위에 오면 보인다. */
.rowact .pdays{position:absolute;right:100%;top:50%;transform:translateY(-50%);
  margin:0 4px 0 0;opacity:0;pointer-events:none}
.gantt .row:focus-within .rowact .pdays,.rowact:hover .pdays{opacity:1;pointer-events:auto}
.rowact .pdays input{width:62px;padding:2px 4px;font-size:calc(12px * var(--uz, 1))}
/* 열린 메뉴가 다음 행들 밑에 깔린다(#780 T7-c, 리뷰 Important 1) — .rowact 가
   행마다 `position:sticky` 로 독립된 stacking context 를 만들어(z-index:6 은
   그 행 안에서만 통한다) 드롭다운(web/shell.css `.rowmenu .rmenu`, z-index:60)이 다음
   행들의 .rowact 트리 순서에 져 그 밑에 칠해진다. 메뉴가 열린 행의 .rowact
   만 한 단 올려 다음 행들 위로 보낸다. `:focus-within` 은 안 쓴다 — iOS
   사파리는 탭한 summary 에 포커스를 안 준다(리뷰어 실측). */
.gantt .row:has(details.rowmenu[open]) .rowact{z-index:7}
/* 마지막 예측 큐 행의 메뉴는 아래로 펼쳐지는데 `.gwrap{overflow-x:auto}` 가
   overflow-y 도 auto 로 만들어(CSS overflow 계산 규칙 — 한쪽이 visible 아니면
   반대쪽도 auto 로 강제) 절대배치 드롭다운이 `.gwrap` 바닥에서 잘리거나 안쪽
   세로 스크롤을 만든다. 메뉴가 열린 동안만 옮기기 메뉴 높이만큼(넷 고정 —
   내용이 안 변한다, 실측 186px) 바닥 여백을 미리 만든다 — 평소엔 공간을
   안 먹는다. 일정 미지정 절이 비어 큐 마지막 행이 `.gwrap` 의 진짜 마지막
   내용일 때가 최악이라 여백을 그 실측보다 넉넉히 둔다. */
.gwrap:has(.rowmenu[open]){padding-bottom:220px}
/* 폰(거친 포인터)에선 「제외」가 44px 타깃이다(이슈 #240 E3-19 — 스윕 실측
   30×22 ×16, 행 링크와 같은 줄에 confirm 없음). 열 폭도 함께 넓혀 행 링크와
   8px 이상 띄운다. 데스크톱 밀도는 위 규칙 그대로다. */
@media (pointer:coarse){
  /* 폭 계산(#780 T7-f, 리뷰 Minor 2 — justify-content:flex-end 라 모자라면
     왼쪽으로 넘친다, scrollWidth 는 그쪽을 안 센다): 「✋해제」 버튼은
     min-width:44px 를 글자가 밀어 **실측 48px**(제외 44px 보다 넓다)다 —
     해제 48 + 간격 2 + ⋯ 44 + 테두리 1 + 안쪽 여백 8+4 = 107 이 필요한데
     104px 판은 실측 281px(해제 왼쪽) < 284px(내용 상자 왼쪽) 로 3px 넘쳤다
     (수동 기간이 있는 행에서만 — 실측·재현 확인). 110 으로 넉넉히 늘린다. */
  .rowact{width:110px;padding-left:8px}
  .rowact button{min-width:44px;min-height:44px;padding:6px 4px;
    font-size:calc(12.5px * var(--uz, 1))}
  /* ⋯ 도 44px 표적이다(#780 T7-b) — 데스크톱 26px 규칙(특이도 0,2,1)이 이
     미디어 밖 콘솔 전역 하한(ui.py, #240 E3-12)을 이겨 그대로 두면 터치에서도
     26×26 으로 남는다. */
  .rowact .rowmenu>summary{min-width:44px;min-height:44px}
  .rowact .pdays input{width:74px;font-size:calc(16px * var(--uz, 1))}
  /* 「끝난 것」 접이 띠는 터치의 summary 44px 하한(ui.CSS)을 받는데
     `.seclab{display:block}` 이라 글자가 윗단에 붙고 아래 25px 가 비었다
     (#760 G3-9). 띠 높이(탭 표적)는 두고 글자만 세로 가운데로 세운다. */
  details.gsec>summary.seclab{display:flex;align-items:center}
}
/* 크기 무리(단추 규칙 2.7절) — 작게·값·크게 테두리 단추. 일정 달력의 같은 무리와 같은 꼴이다 */
.ztools{display:flex;gap:4px;align-items:center;margin-left:auto}
.ztools .ob{display:inline-flex;align-items:center;justify-content:center;min-height:32px;min-width:32px;padding:0 8px;
  border:1px solid var(--control-border);border-radius:8px;background:var(--surface);color:var(--text);
  font-size:calc(13px * var(--uz, 1));font-weight:600;line-height:1;text-decoration:none;cursor:pointer}
.ztools .ob.ib{width:32px;padding:0}
.ztools .ob.zv{min-width:56px;font-variant-numeric:tabular-nums}
.ztools .ob .msr{font-size:calc(20px * var(--uz, 1));line-height:1}
.ztools .ob[aria-disabled=true]{color:var(--muted);border-color:var(--border);cursor:default}
@media (hover:hover){.ztools .ob:not([aria-disabled=true]):hover{background:var(--surface-2)}}
@media (pointer:coarse){.ztools .ob{min-height:44px;min-width:44px}.ztools .ob.ib{width:44px}}
details.gsec>summary{list-style:none;cursor:pointer}
details.gsec>summary::-webkit-details-marker{display:none}
.planstats{display:flex;gap:8px;margin-bottom:8px}
.planstats .stat{flex:1;background:var(--surface);border:1px solid var(--border);
  border-radius:11px;padding:8px 10px;box-shadow:var(--shadow)}
.planstats .v{font-size:calc(19px * var(--uz, 1));font-weight:750;letter-spacing:-.02em}
.planstats .k{font-size:calc(11px * var(--uz, 1));color:var(--muted)}
</style>"""


def _weekend_bg(days):
    """주말 음영 — 창 시작이 항상 월요일이라 토·일은 5+7k 부터 이틀."""
    seg = []
    for k in range(days // 7):
        a = (5 + 7 * k) / days * 100
        b = (7 + 7 * k) / days * 100
        seg.append(f"transparent {a:.2f}%,var(--surface-2) {a:.2f}%,"
                   f"var(--surface-2) {b:.2f}%,transparent {b:.2f}%")
    return f"linear-gradient(90deg,{','.join(seg)})"


def _scale(start, days, line_labels=""):
    wks = "".join(
        f'<span class="wk" style="left:{(7 * k) / days * 100:.2f}%">'
        f'{(start + datetime.timedelta(weeks=k)):%-m/%-d}</span>'
        for k in range(WINDOW_WEEKS))
    return ('<div class="gscale row"><div class="glabel">순서 ↓</div>'
            f'<div class="gtrack">{wks}{line_labels}</div>'
            '<div class="rowact"></div></div>')


def _line_marks(start, end, today, milestones, known=frozenset()):
    """세로선(오늘선·마일스톤 ◆) — **트랙마다 반복**해 꽂는다(행마다 같은 자를
    쓰면 오버레이 정렬 문제가 아예 없다).
    반환 (per-track 선, 스케일 라벨)."""
    days = (end - start).days
    marks, labels = "", ""
    t = (today - start).days
    if 0 <= t < days:
        # 오늘선은 하루의 왼쪽 경계가 아니라 가운데 — "오늘 진행 중" 위치
        marks += (f'<i class="gline today" '
                  f'style="left:{(t + 0.5) / days * 100:.2f}%"></i>')
    for m in milestones:
        d = parse_date(m.get("due"))
        if d is None or not (start <= d < end):
            continue
        left = ((d - start).days + 1) / days * 100  # 마감일 끝 경계
        marks += f'<i class="gline" style="left:{left:.2f}%"></i>'
        # 일정 이름은 자유 문장이라 `#N` 이 산다(이슈 #715) — 실존하는
        # 번호만 링크한다. `title=` 속성은 그대로다(속성엔 앵커를 못 넣는다).
        labels += (f'<span class="glinelab" style="left:{left:.2f}%" '
                   f'title="{ui.esc(m.get("due") or "")}">'
                   f'◆{ui.link_refs(ui.esc(m.get("label") or ""), known)}'
                   '</span>')
    return marks, labels


def _clip(left, right, days):
    """창 기준 달력 일수 구간을 [0, days] 로 clamp. 겹침 없으면 None."""
    if right <= 0 or left >= days:
        return None
    return max(left, 0.0), min(right, float(days))


def _lifecycle_marks(row, start, days, bar_l, bar_r, cls, extra="",
                     plan_handle=False, dur=None, split_at=None,
                     due_drag=False, ghost_at=None):
    """한 행의 마커 묶음 — ○접수·┈대기·막대(+손잡이)·행 마감/약속 글리프.

    bar_l/bar_r 는 창 기준 달력 일수(float, clip 전). None 이면 막대 없음.
    dur 는 서버가 아는 **근무일수**(기간 조정 저장의 기준값) — 손잡이 드래그가
    화면 폭에서 일수를 역산하면 doing 앵커·창 클리핑·5/7 근사가 전부 저장값에
    새어 든다(독립 리뷰 C2 실측: 0px 드래그가 0.5일을 5.5일로). 막대의
    data-dur 로 내려 JS 가 dur+delta 만 보내게 한다.

    split_at 은 창 기준 달력 일수로 준 **실측/예측 경계**(진행 중인 건의
    오늘선). 막대 안쪽이면 왼쪽은 채운 막대(여기까지는 실제로 했다)·오른쪽은
    빈 막대(여기부터는 계산이다)로 갈라 그린다 — 이슈 #64 5항. 경계가 막대
    밖이면 한 토막 그대로다.

    due_drag 는 마감(○)을 **끌 수 있게** 한다(이슈 #141). ghost_at 은 마감이
    아직 없을 때 유령 ○ 를 세울 창 기준 일수 — 값이 없는 행에도 잡을 자리가
    있어야 "언제까지 끝내겠다"를 드래그로 정할 수 있다. 실적(done) 행에는
    둘 다 안 준다: 끝난 일의 마감을 드래그로 바꾸는 건 조작이 아니라 사고다."""
    out = []
    created = parse_date(row.get("created"))
    cday = (created - start).days if created else None
    bar = _clip(bar_l, bar_r, days) if bar_l is not None else None
    # ○ 접수 — 창 왼쪽 밖이면 텍스트로 실토(마커를 조용히 버리면 접수가 없던
    # 일이 된다). 이관 이슈의 옛 접수가 여기로 온다.
    if cday is not None and cday < 0:
        out.append(f'<span class="goff">◁{created:%-m/%-d} 접수</span>')
        wait_from = 0.0
    elif cday is not None and cday < days:
        out.append(f'<div class="gdot" title="접수 {ui.esc(row["created"][:10])}"'
                   f' style="left:{(cday + 0.5) / days * 100:.2f}%"></div>')
        wait_from = cday + 0.5
    else:
        wait_from = None
    # ┈ 대기 — 접수(또는 창 왼끝)부터 막대 시작까지. 막대가 없는 행(미지정)은
    # 오른끝까지 잇는다 — "편성 안 된 채 계속 대기"의 시각화(시안 E2 결정).
    wait_to = bar[0] if bar is not None else float(days)
    if wait_from is not None and wait_to > wait_from:
        l = wait_from / days * 100
        w = (wait_to - wait_from) / days * 100
        out.append(f'<div class="gwait" style="left:{l:.2f}%;width:{w:.2f}%">'
                   '</div>')
    hnd_l = None   # 손잡이가 사는 토막(마지막)의 왼쪽 % — 유령 ○ 가 읽는다
    if bar is not None:
        # 손잡이와 data-dur 는 **마지막 토막에만** 둔다 — 드래그가 읽는 기준값은
        # 토막 길이가 아니라 행 전체의 근무일수(dur)이고, 손잡이가 둘이면 어느
        # 쪽을 끌었는지에 따라 저장값이 갈린다.
        # 최소폭 바닥(1.2%)은 **토막마다** 걸리므로, 어느 한 토막이 그보다
        # 얇으면 둘을 합친 폭이 실제보다 넓어지고 뒤 토막(.plan, 불투명)이 앞
        # 토막을 덮어 '진행 중'이 '예정'으로 읽힌다(독립 리뷰 Minor 실측).
        # 그럴 땐 가르지 않는다 — 가늘어서 못 보여 줄 경계라면 정보가 아니라
        # 소음이다. 한 토막일 때의 색은 행 상태(cls)를 따른다.
        floor = days * 0.012
        split_ok = (split_at is not None and bar[0] < split_at < bar[1]
                    and split_at - bar[0] >= floor
                    and bar[1] - split_at >= floor)
        segs = ([(bar[0], split_at, cls),
                 (split_at, bar[1], (cls + " plan").strip())]
                if split_ok else [(bar[0], bar[1], cls)])
        for i, (sl, sr, scls) in enumerate(segs):
            last = i == len(segs) - 1
            l = sl / days * 100
            w = max((sr - sl) / days * 100, 1.2)
            hnd = ('<span class="hnd" data-plan="1"></span>'
                   if plan_handle and last else "")
            if hnd:
                hnd_l = l
            dur_attr = (f' data-dur="{dur:.2f}"'
                        if dur is not None and last else "")
            out.append(f'<div class="gbar {scls}"{dur_attr}'
                       f' style="left:{l:.2f}%;width:{w:.2f}%">{hnd}</div>')
    end_d = start + datetime.timedelta(days=days)
    for field, c, glyph, word in (("promised", "pm", "●", "약속"),
                                  ("due", "du", "○", "마감")):
        d = parse_date(row.get(field))
        if d is None or not (start <= d < end_d):
            continue
        left = ((d - start).days + 0.5) / days * 100
        # data-lab 은 **함께 움직일 날짜 글자**의 key — 안 달면 ○ 는 8/30 위에, 글자는 8/20 위에
        # 서서 화면이 두 날짜를 동시에 말한다(독립 리뷰 I1).
        drag = (f' data-duedrag="1" data-rid="{row["id"]}" tabindex="0" role="button"'
                f' aria-label="마감 {ui.esc(row[field])}, 화살표로 옮기고 Enter 로 저장"'
                f' data-lab="due{row["id"]}" data-day="{(d - start).days}"'
                if field == "due" and due_drag else "")
        out.append(f'<b class="gmark {c}"{drag} style="left:{left:.2f}%" '
                   f'title="{word} {ui.esc(row[field])}{" · 끌거나 ← → 로 옮기고 Enter" if drag else ""}">{glyph}</b>')
        if field == "due":
            # 날짜를 **글자로도** 낸다 — 폰엔 hover 가 없어 title 만으로는
            # "언제까지"가 화면에 없는 것과 같다(이 이슈의 요건 그 자체).
            out.append(f'<span class="gduelab" data-key="due{row["id"]}"'
                       f' style="left:{left:.2f}%">{d:%-m/%-d}</span>')
    # 마감이 아직 없는 행 — 잡을 자리(유령 ○)를 막대 끝에 세운다.
    if due_drag and ghost_at is not None and not row.get("due"):
        gl = min(max(ghost_at, 0.0), float(days)) / days * 100
        # 막대 끝에 선 유령은 **그려진** 막대 끝 뒤에 선다(#780 gate3) — 폰에선
        # 막대가 바닥 폭(`--gbar-floor`, _CSS)보다 얇게 안 그려져 손잡이가
        # bar_r 보다 오른쪽에 산다. 오늘 자리로 접힌 유령(M5)은 그대로다.
        at = (f"max({gl:.2f}%, {hnd_l:.2f}% + var(--gbar-floor, 0px))"
              if hnd_l is not None and ghost_at == bar_r else f"{gl:.2f}%")
        out.append(f'<b class="gmark du ghost" data-duedrag="1"'
                   f' data-rid="{row["id"]}" tabindex="0" role="button"'
                   f' aria-label="마감 지정, 화살표로 날을 고르고 Enter 로 저장"'
                   f' style="left:calc({at} + {GHOST_OFFSET_PX:g}px)"'
                   f' title="끌거나 ← → 로 마감 지정 · Enter 로 저장">○</b>')
    out.append(extra)
    return "".join(out)


def _row(row, track_inner, *, rid=None, drag=False, act=None, num="",
         row_cls="", tag="", back=GANTT_BACK):
    """한 행. row_cls 는 행 상태(done|doing) — 라벨 열 왼쪽 색 막대가 여기서
    나온다. tag 는 라벨 안 상태 표식(이슈 #64 5항): 막대 색만으로 말하면
    창 밖으로 밀려 막대가 안 보이는 행이 상태를 잃는다. `back` 은 이슈 링크가
    돌아올 간트 주소(`gantt_back`) — 상세 주소의 질의 값이라 인코딩해 싣는다."""
    back_q = ui.esc(urllib.parse.quote(back, safe="/"))
    n = f'{num} · ' if num != "" else ""
    handle = (f'<span class="drag-h">{ui.icon("drag_indicator")}</span>'
              if drag else "")
    rid_attr = f' data-rid="{rid}"' if rid is not None else ""
    manual = (' <span class="pill warn" style="font-size:calc(9.5px * var(--uz, 1))">✋수동</span>'
              if row.get("plan_days") else "")
    # 어긋남 배지(이슈 #115 D3) — 상세 메타 줄과 같은 판정 함수를 공유한다.
    # done 행엔 안 낸다(실적 행의 경고는 소음 — 리뷰 Minor).
    if (row.get("state") != "done"
            and tracker.size_sessions_mismatch(row.get("size"),
                                               row.get("sessions"))):
        manual += (' <span class="pill warn" style="font-size:calc(9.5px * var(--uz, 1))">'
                   f'⚠{row.get("size")}인데 {row.get("sessions")}판</span>')
    # rowact 는 버튼이 없어도 **같은 폭의 빈 칸**을 둔다 — 행마다 폭이 갈리면
    # 트랙이 행마다 다른 자가 된다(.rowact CSS 주석).
    act = act if act is not None else '<div class="rowact"></div>'
    cls = f" {row_cls}" if row_cls else ""
    # 필터 칸의 행 속성(이슈 #20485 판단 56·59) — 맞출 글 「#번호 제목」, 번호는 앞자리로도, 착지 열쇠는 이슈 번호
    find = ui.find_attrs(f'#{row["id"]} {row["title"]}', (row["id"],), str(row["id"]))
    return (f'<div class="row{cls}"{rid_attr}{find}>'
            f'<div class="glabel">{handle}<span class="tx">'
            # 번호도 링크다(이슈 #715) — 전엔 제목만 링크라 번호를 눌러도
            # 아무 일이 없었다. 제목 링크와 **형제**로 둔다(겹친 앵커 금지).
            f'<span class="id">{ui.esc(n)}'
            f'<a href="{ui.base()}/issues/{row["id"]}?back={back_q}">#{row["id"]}</a>'
            f'{tag}{manual}</span>'
            f'<a class="nm" href="{ui.base()}/issues/{row["id"]}?back={back_q}">'
            f'{ui.esc(row["title"])}</a></span></div>'
            f'<div class="gtrack">{track_inner}</div>{act}</div>')


# 화면 전용 JS — 막대 오른쪽 손잡이 드래그(기간 조정)와 마감(○) 놓기.
# REORDER_JS 처럼 pointer events 다(HTML5 DnD 는 터치에서 안 뜬다).
# 저장 계약: 손잡이 드래그는 좌표가 아니라 **결과 일수**(0.5 단위 반올림)를
# 보낸다 — 서버가 창을 재구성할 필요가 없고 픽셀 반올림 오차가 값에 안 남는다.
# **줌은 여기 없다** — 이슈 #141 에서 `ui.ZOOM_JS`(휠·버튼)로 옮겼다.
# 화면마다 배율 로직을 두면 폰에만 없는 제스처가 생긴다(옛 판의 실제 결함).
_JS = ui.BasedJS("""
(function(){
  var g=null;
  document.addEventListener('pointerdown',function(e){
    if(g||e.button||e.isPrimary===false)return;
    var h=e.target.closest('.hnd[data-plan]');
    if(!h)return;
    var bar=h.closest('.gbar'),row=h.closest('.row'),
        track=h.closest('.gtrack');
    var list=document.querySelector('[data-reorder]');
    if(!bar||!row||!track||!list)return;
    var days=+list.dataset.days||42;
    /* 저장 기준은 화면 폭이 아니라 data-dur(서버가 아는 근무일수)다 —
       폭 역산은 doing 앵커·창 클리핑·5/7 근사를 저장값에 흘린다(리뷰 C2).
       보내는 값은 dur + Δ(0.5일 단위) 하나: Δ=0 이면 저장하지 않는다
       ("0px = 0일" 계약). */
    g={bar:bar,row:row,track:track,pid:e.pointerId,x0:e.clientX,
       w0:parseFloat(bar.style.width),dur:parseFloat(bar.dataset.dur),
       days:days,dayw:track.getBoundingClientRect().width/days,
       token:list.dataset.token,delta:0};
    if(isNaN(g.dur)){g=null;return}
    try{track.setPointerCapture(g.pid)}catch(_){}
    e.preventDefault();
  });
  document.addEventListener('pointermove',function(e){
    if(!g||e.pointerId!==g.pid)return;
    var dpx=e.clientX-g.x0;
    /* 픽셀 → 근무일 Δ: 달력 폭에 5/7 보정, 0.5일 단위. 근사 오차는 Δ에만
       붙고 기준(dur)은 서버 값 그대로다. */
    g.delta=Math.round(dpx/g.dayw*5/7*2)/2;
    var wpc=Math.max(g.w0+dpx/g.dayw/g.days*100,1.2);
    g.bar.style.width=wpc.toFixed(2)+'%';
  });
  function drop(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    if(!s.delta){restore(s);return}
    var nd=Math.min(30,Math.max(0.5,s.dur+s.delta));
    fetch('/issues/'+s.row.dataset.rid+'/sched',{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'token='+encodeURIComponent(s.token)+'&days='+nd
    }).then(function(r){
      return r.text().then(function(t){
        if(!r.ok||t.trim()!=='ok')throw new Error((t||'').slice(0,120)||r.status);
      });
    }).then(function(){location.reload()})
    .catch(function(err){
      alert('기간을 저장하지 못했다 — 서버 값으로 되돌린다: '+err.message);
      location.reload();
    });
  }
  function restore(s){s.bar.style.width=s.w0+'%'}
  /* **취소는 저장이 아니다**(이슈 #149 — 달력 #148 독립 리뷰 C1 과 같은 배선).
     `pointercancel` 은 손을 뗀 게 아니라 브라우저·OS 가 제스처를 가져간
     것이다. `drop` 에 묶여 있으면 끌던 도중의 폭이 그대로 `days=` 로 나가
     사용자가 취소했다고 믿는 기간이 조용히 바뀐다(오기록). 폭만 되돌린다. */
  function cancel(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    restore(s);
  }
  window.addEventListener('pointerup',drop);
  window.addEventListener('pointercancel',cancel);
  /* 우리가 잡은 노드(track)에서 잃은 것만 종료로 친다 — 근거·실측(드래그가
     살아 있는 동안 0건)은 `web/reorder.js` 의 같은 자리 주석이 정본. */
  window.addEventListener('lostpointercapture',function(e){
    if(g&&e.target===g.track)cancel(e);
  });
})();
/* 마감(○) 놓기 — 이슈 #141. **여기만 절대 날짜 계약이다.**

   옛 로드맵 끌기는 delta(상대 이동량)를 보냈다(#2348 판 3 로 계약째 걷혔다). 그 계약은
   "이미 있는 날짜를 민다"는 뜻이라, 값이 **없는** 마감을 새로 놓는 동작을 원리적으로
   표현하지 못했다. 놓기는 "여기다"가 곧 값이므로 트랙 위 좌표에서 날짜를 뽑아
   그대로 보낸다. 반올림 오차 걱정이 없는 것도 같은 이유다: 제자리 탭이
   '이동 0' 이 아니라 '그 날짜로 지정'이고, 날짜는 하루 칸 단위라 픽셀
   반올림이 값에 남을 자리가 없다.

   좌표 → 날짜는 **트랙 실제 폭**에서 낸다 — 줌(--z)이 폭을 바꾸므로 서버가
   내려준 % 를 역산하면 배율마다 다른 날짜가 나온다. */
(function(){
  var g=null;
  function dayAt(track,clientX,days){
    var r=track.getBoundingClientRect();
    if(!(r.width>0))return 0;
    var d=Math.floor((clientX-r.left)/r.width*days);
    return Math.min(Math.max(d,0),days-1);
  }
  function iso(startStr,day){
    var p=(startStr||'').split('-');
    var d=new Date(Date.UTC(+p[0],+p[1]-1,+p[2]+day));
    return isNaN(d)?'':d.toISOString().slice(0,10);
  }
  /* ○ 하나를 잡는다 — 포인터(pid 번호)와 키(pid null)가 같은 상태로 시작한다 */
  function grab(el,pid){
    var track=el.closest('.gtrack'),gantt=el.closest('.gantt');
    if(!track||!gantt)return false;
    var days=+gantt.dataset.days||42;
    var tip=document.createElement('i');
    tip.className='dragtip';
    document.body.appendChild(tip);
    /* 날짜 글자는 별도 형제라 ○ 만 옮기면 제자리에 남아 화면이 두 날짜를
       동시에 말한다(독립 리뷰 I1). key 로 찾아 함께 옮기고 글자도 갱신한다. */
    var lab=el.dataset.lab
      ? track.querySelector('[data-key="'+el.dataset.lab+'"]') : null;
    g={el:el,track:track,gantt:gantt,days:days,tip:tip,pid:pid,
       lab:lab,lab0:lab?lab.textContent:'',
       day0:el.dataset.day===undefined?null:+el.dataset.day,
       day:null,left0:el.style.left,labLeft0:lab?lab.style.left:''};
    el.classList.add('dragging');
    return true;
  }
  document.addEventListener('pointerdown',function(e){
    if(e.button||e.isPrimary===false)return;
    if(g&&g.pid===null)abort();
    if(g)return;
    var el=e.target.closest('[data-duedrag]');
    if(!el||!grab(el,e.pointerId))return;
    move(e);
    try{g.track.setPointerCapture(g.pid)}catch(_){}
    e.preventDefault();
  });
  /* 키로 옮기기(이슈 #20799) — ← → 하루, Shift 와 함께 이레. 끄는 것과 같은 미리 보기를 그리고 Enter 가 놓기, Esc 와 자리 떠나기가 취소다 */
  document.addEventListener('keydown',function(e){
    var el=e.target;
    if(e.defaultPrevented||e.isComposing||e.altKey||e.ctrlKey||e.metaKey||!el.matches||!el.matches('[data-duedrag]'))return;
    var d=e.key==='ArrowLeft'?-1:e.key==='ArrowRight'?1:0;
    if(d){
      if(!g&&!grab(el,null))return;
      if(g.pid!==null)return;
      var b=el.getBoundingClientRect(),x=b.left+b.width/2;
      if(g.day===null)g.day=g.day0===null?dayAt(g.track,x,g.days)-(d>0?1:0):g.day0;
      place(Math.min(g.days-1,Math.max(0,g.day+d*(e.shiftKey?7:1))));
      b=el.getBoundingClientRect();tipAt(b.left+b.width/2,b.top);
    }else if(e.key==='Enter'){if(g&&g.pid===null)put();}
    else if(e.key==='Escape'&&g&&g.pid===null){if(window._kb0&&_kb0.takeEsc(e))abort();e.stopPropagation();return;}
    else return;
    e.preventDefault();e.stopPropagation();
  });
  document.addEventListener('focusout',function(e){if(g&&g.pid===null&&e.target===g.el)abort();});
  function move(e){
    place(dayAt(g.track,e.clientX,g.days));
    tipAt(e.clientX,e.clientY);
  }
  function tipAt(x,y){
    g.tip.style.left=Math.min(Math.max(x,52),innerWidth-52)+'px';
    g.tip.style.top=Math.max(y-34,4)+'px';
  }
  function place(day){
    g.day=day;
    var pc=((g.day+0.5)*100/g.days).toFixed(2)+'%';
    g.el.style.left=pc;
    var d=iso(g.gantt.dataset.start,g.day);
    /* 라벨은 서버가 내는 것과 같은 표기(%-m/%-d) — 정규식 없이 자른다. */
    if(g.lab){g.lab.style.left=pc;
      g.lab.textContent=(+d.slice(5,7))+'/'+(+d.slice(8,10))}
    g.tip.textContent=d;
  }
  document.addEventListener('pointermove',function(e){
    if(!g||e.pointerId!==g.pid)return;
    move(e);
  });
  function drop(e){
    if(!g||e.pointerId!==g.pid)return;
    put();
  }
  function put(){
    var s=g;g=null;
    s.el.classList.remove('dragging');
    s.tip.remove();
    var date=iso(s.gantt.dataset.start,s.day);
    /* 제자리 탭 — 값이 안 바뀌면 저장도 reload 도 안 한다. 폰에서 ○ 를 눌러
       title 을 읽으려던 손가락이 페이지를 새로 고치게 두지 않는다(리뷰 M4). */
    if(!date||s.day===s.day0){restore(s);return}
    fetch('/issues/'+s.el.dataset.rid+'/date',{method:'POST',
      headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:'token='+encodeURIComponent(s.gantt.dataset.token)
        +'&field=due&date='+date
    }).then(function(r){
      return r.text().then(function(t){
        if(!r.ok||t.trim()!=='ok')throw new Error(
          (t||'').replace(/<[^>]*>/g,' ').replace(/\\s+/g,' ').trim()
            .slice(0,120)||r.status);
      });
    }).then(function(){location.reload()})
    .catch(function(err){
      alert('마감을 저장하지 못했다 — 서버 값으로 되돌린다: '+err.message);
      location.reload();
    });
  }
  /* **취소는 저장이 아니다**(이슈 #149). 이 화면은 **절대 날짜** 계약이라
     피해가 더 크다 — 마감이 **없던** 이슈를 끌던 중 제스처를 뺏기면 취소
     한 번이 없던 마감을 지어낸다(달력 트레이 칩에서 실측한 자리와 같다). */
  function cancel(e){
    if(!g||e.pointerId!==g.pid)return;
    var s=g;g=null;
    s.el.classList.remove('dragging');
    s.tip.remove();
    restore(s);
  }
  window.addEventListener('pointerup',drop);
  window.addEventListener('pointercancel',cancel);
  /* 우리가 잡은 노드(track)에서 잃은 것만 종료로 친다(근거·실측은
     `web/reorder.js` 의 같은 자리 주석이 정본). */
  window.addEventListener('lostpointercapture',function(e){
    if(g&&e.target===g.track)cancel(e);
  });
  /* 백스톱 — pointerup 이 삼켜지는 경로(컨텍스트 메뉴·포커스 탈취)가 남으면
     상태(g)가 영구히 남아 드래그가 통째로 막힌다. */
  function restore(s){
    s.el.style.left=s.left0;
    if(s.lab){s.lab.style.left=s.labLeft0;s.lab.textContent=s.lab0}
  }
  function abort(){
    if(!g)return;
    var s=g;
    /* **포인터를 아직 잡고 있으면 드래그는 살아 있다.** 마커를 창 밖으로
       끌면 blur 가 오는 브라우저가 있어(390px 폰 뷰포트에서 실측: 창 오른쪽
       끝을 넘기는 순간 드래그가 조용히 취소돼 저장이 안 됐다), 이 백스톱이
       정상 드래그를 잡아먹었다. 창 끝을 넘겨 끄는 건 폰에서 자연스러운
       동작이라 그 자리를 막으면 기능이 안 먹는 것으로 보인다. */
    try{if(s.pid!==null&&s.track&&s.track.hasPointerCapture(s.pid))return}catch(_){}
    g=null;
    s.el.classList.remove('dragging');
    restore(s);
    s.tip.remove();
  }
  window.addEventListener('contextmenu',abort);
  window.addEventListener('blur',abort);
})();
""",
    # 접두가 있을 때만 싣는 주소 조각(경로 접두는 싣는 때 풀어 넣는다 — `ui.BasedJS`). 원문은 개인 모드 글자 그대로다.
    (("fetch('/issues/'+s.row.dataset.rid+'/sched'", "fetch(@B@+'/issues/'+s.row.dataset.rid+'/sched'"),
     ("fetch('/issues/'+s.el.dataset.rid+'/date'", "fetch(@B@+'/issues/'+s.el.dataset.rid+'/date'")))


def _sched_btn(row, token, mode, label, back=GANTT_BACK):
    return (f'<form method="post" action="{ui.base()}/issues/{row["id"]}/sched">'
            f'{ui.hidden("token", token)}{ui.hidden("mode", mode)}'
            f'{ui.hidden("back", back)}'
            f'<button type="submit" title="{ui.esc(label)}">{ui.esc(label)}'
            '</button></form>')


def _clear_days_btn(row, token, back=GANTT_BACK):
    # days=0 이 해제 토큰이다 — "" 는 parse_qs(빈 값 버림)가 키째 지워 400 이
    # 된다(spec·console-screens.md, 독립 리뷰 C1 실측). parse_qs 쪽을 고치면
    # 콘솔 전 폼의 빈 optional 필드 의미가 바뀌니 절대 그쪽으로 수리하지 마라.
    return (f'<form method="post" action="{ui.base()}/issues/{row["id"]}/sched">'
            f'{ui.hidden("token", token)}{ui.hidden("days", "0")}'
            f'{ui.hidden("back", back)}'
            '<button type="submit" title="수동 기간 해제(자동 계산 복귀)">'
            '✋해제</button></form>')


def _days_form(row, token, auto_days, back=GANTT_BACK):
    """계획 기간 입력칸(이슈 #780 spec 3e) — 막대 손잡이 끌기의 키보드 대체.

    Enter 로 제출하면 302 로 간트 주소(`back`, `gantt_back`)에 돌아온다. 0 은 자동으로 되돌리고 0.25~30 밖은
    서버가 400 이다 — 브라우저도 min·max·step 으로 먼저 막는다. 수동 기간이 없으면
    비워 두고 placeholder 에 지금 자동 기간을 보인다. `required`(#780 T7-d, 리뷰
    Important 2) — 없으면 빈 칸에서 Enter 가 `days=`(빈 문자열) 로 제출되고
    parse_qs 가 빈 값을 버려(issues.py `_f`) days·mode 둘 다 없는 요청이 돼
    400 "days 또는 mode 가 필요하다"(issues.py handle_sched)로 떨어진다.
    placeholder 는 `required` 검증을 면제하지 않는다(HTML5 — 값 자체가 비면
    invalid, placeholder 는 그냥 화면 힌트다)."""
    manual = row.get("plan_days")
    val = f' value="{float(manual):g}"' if manual else ""
    return (f'<form class="pdays" method="post" action="{ui.base()}/issues/{row["id"]}/sched">'
            f'{ui.hidden("token", token)}{ui.hidden("back", back)}'
            f'<input type="number" name="days" min="0" max="30" step="0.25"'
            f' inputmode="decimal"{val} placeholder="{float(auto_days):g}" required'
            f' aria-label="계획 기간(일) #{row["id"]}"></form>')


def _move_menu(row):
    """/plan 행 메뉴(이슈 #780 spec D10) — 옮기기 넷만 담는다. 기존 버튼은 그대로다.

    aria-label 에 행 번호를 싣고(#780 T7-g, 리뷰 Minor 3 — 옆 기간 칸처럼 행마다
    달라야 스크린리더가 어느 행의 ⋯ 인지 가른다) /issues 행 메뉴와 같은 꼴로
    마우스 툴팁도 낸다(issues.py:647-649 의 ui.tip(...) 패턴 — data-tip·title 함께)."""
    return (f'<details class="rowmenu"><summary aria-label="순서 옮기기 #{row["id"]}"'
            + ui.tip("끌기 대신 순서를 옮긴다")
            + f'>{ui.icon("more_horiz")}</summary>'
            f'<div class="rmenu">{ui.MOVE_ITEMS}</div></details>')


MORE_NAME = "더 보기 — 보기"         # 도구줄 ⋯ 의 글 이름 — `flow_view.MORE_NAME` 과 같은 값(뜻 사전 more_horiz, 단추 규칙 #20278 어긋남 32)
# 「이 화면」 칸의 「오늘」 — `(열쇠, 이름, 아이콘, 대상)`. 대상은 달력 조작 줄 「오늘」 단추의 `data-pact`(`plugins/google/calendar_page.py`)
TODAY_ACT = ("today", "오늘", "today", "cal-today")
GANTT = "gantt"                      # 코어 보기 — 등록부 보기와 키가 겹치지 못한다(`plugin_registry.RESERVED_VIEWS`)
VIEW_KEY = "plan.view"               # 서버 기억: 데스크톱에서 나눔 단추로 고른 마지막 보기
LEGACY_VIEW_KEY = "cal.view"         # 옛 달력(`/calendar`)의 기억 — 읽기만 한다
PHONE_VIEW_KEY = "cal-view-phone"    # 폰 localStorage 열쇠 — 옛 달력 것과 같은 이름이라 폰 기억이 이어진다


def view_pref(view_raw, keys, remember=False):
    """보기 결정 — 유효 집합은 `keys + (GANTT,)`. 주소의 `view=` 가 유효하면 그것이고, `remember` 면 서버 설정
    `plan.view` 에 적는다(저장은 `remember=1` 이 실린 나눔 단추만 — GET 쓰기지만 같은 값 재저장이 전부라 멱등이다.
    날짜 숫자·미니 달력의 `view=day` 는 표식이 없어 기억을 덮지 않는다). 아니면 `plan.view` 저장값, 비었으면 옛
    `cal.view` 저장값이 유효할 때 그것. 그 밖은 「주」(없으면 간트). DB 오류는 같은 기본값으로 접는다 — 보기 선호가
    화면을 볼모로 잡지 않는다."""
    valid = tuple(keys) + (GANTT,)
    default = "week" if "week" in keys else GANTT
    try:
        conn = tracker.connect()
        try:
            if view_raw in valid:
                if remember and tracker.setting_get(conn, VIEW_KEY, "") != view_raw:
                    tracker.setting_set(conn, VIEW_KEY, view_raw)
                return view_raw
            for k in (VIEW_KEY, LEGACY_VIEW_KEY):
                v = tracker.setting_get(conn, k, "")
                if v in valid:
                    return v
            return default
        finally:
            conn.close()
    except sqlite3.Error:
        return view_raw if view_raw in valid else default


def remember_loc(query, keys):
    """나눔 단추의 기억 표식(`remember`)을 주소에서 걷는다(판 3 최종 리뷰 Important 1b) — 질의 원문 `query` 에
    `remember` 조각이 없으면 "" 이고, 있으면 `remember=1` 일 때 보기를 적은 뒤(`view_pref`, 진단 `tab=scan` 은 안 적는다)
    표식만 뺀 같은 주소를 낸다. 콘솔 `/plan` 이 이 주소로 302 한다. 나머지 조각은 원문 그대로·순서 그대로다 — 다시
    인코딩하면 `src` 의 `%2C` 가 바뀌고, 글자가 하나라도 다르면 스크롤 열쇠(`web/scroll_keep.js`)와 `gantt_back` 이 어긋난다.
    표식이 주소에 남으면 그 주소를 북마크·새로고침할 때마다 기억을 다시 덮고, 폼이 돌아올 주소(`gantt_back`)와도 다르다."""
    parts = [c for c in (query or "").split("&") if c]
    keep = [c for c in parts if c.partition("=")[0] != "remember"]
    if len(keep) == len(parts):
        return ""
    q = urllib.parse.parse_qs(query)
    if (q.get("remember") or [""])[0] == "1" and (q.get("tab") or [""])[0] != "scan":
        view_pref((q.get("view") or [""])[0], keys, remember=True)
    return "/plan" + ("?" + "&".join(keep) if keep else "")


def _nav_views():
    """하단 「일정」 칸의 보기(이슈 #20564) — 등록부 보기(월·주·일)와 코어 「간트」. 등록 보기는 플러그인이 늦게 싣는 것이라 부를 때 읽는다.
    주소는 폰 주소다 — `remember=1` 을 싣지 않는다(폰 기억은 기기마다라 서버 기억을 덮으면 안 된다, `_phone_view_js`)."""
    import plugin_registry      # 지연 — 등록부는 플러그인을 싣는 쪽이라 이 모듈이 뜰 때 끌어오지 않는다
    return tuple((f"/plan?view={v.key}", v.label) for v in plugin_registry.screen_views("/plan")) + ((f"/plan?view={GANTT}", "간트"),)


ui.set_nav_views("/plan", _nav_views)


def view_bar(view, views, *, scan=False, keep="", cap=""):
    """머리 줄 `.wf-bar` — 보기 나눔 단추(월·주·일은 등록부 보기, 마지막이 코어 「간트」)와 ⋯.

    `keep` 은 칸 주소에 이어 싣는 꼬리(이미 이스케이프한 `&amp;src=…&amp;cap=…`)다 — 안 실으면 칸 전환이 거르기·용량을
    기본값으로 조용히 리셋한다(옛 `_tab_head` 의 「?cap= 을 탭 링크에 싣는다」, 독립 리뷰 Minor). `cap` 은 ⋯ 진단
    주소에 싣는 `&amp;cap=…` 꼬리 하나다. 켜진 칸은 `view`(진단 화면이면 간트). 데스크톱 주소는 `remember=1` 로 첫
    보기를 기억하고, `data-phone-href` 는 그 표식이 없는 주소다 — 폰 기억은 기기마다라 서버 기억을 덮으면 안 된다
    (`_phone_view_js`). ⋯ 는 간트 보기에서만 선다(진단은 거기서 간다). 등록 보기가 없으면 나눔 없이 ⋯ 만 선다."""
    out = ""
    if views:
        on_key = GANTT if scan else view
        raw = html.unescape(keep)     # `ui.view_bar` 가 주소를 이스케이프한다 — 이스케이프한 꼬리를 날 글로 되돌려 넘긴다
        # 공용 보기 바꾸기 줄(`ui.view_bar` — data-tabs 로 본문 ← → 가 보기를 오간다, keys.js viewTab #1179)
        out += ui.view_bar([(f"/plan?view={key}&remember=1{raw}", label, key == on_key,
                             f'data-seg="{ui.esc(key)}" data-phone-href="{ui.base()}/plan?view={ui.esc(key)}{keep}"')
                            for key, label in [(v.key, v.label) for v in views] + [(GANTT, "간트")]])
    if not scan and view == GANTT:
        out += (f'<details class="rowmenu wf-tools"><summary aria-label="{MORE_NAME}"' + ui.tip(f"{MORE_NAME} · 진단(비슷한 이슈·정체)")
                + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">'
                f'<a class="mi" href="{ui.base()}/plan?tab=scan{cap}">진단 — 비슷한 이슈·정체</a></div></details>')
    return f'<div class="wf-bar">{out}</div>'


# 폰에서 고른 보기를 기기마다 기억한다(이슈 #2308 판단 12 → #2348 판 3 에서 `/plan` 으로 옮김). 폰 판정(`web/sheet.js`·
# rowpanel 과 같은 질의)이면:
#   - 주소에 `view=`·`tab=` 이 없을 때 기억한 보기(localStorage `cal-view-phone`)로, 없으면 「일」(없으면 간트)로 바꿔 연다
#     (`location.replace` — 뒤로 가기에 빈 주소가 남지 않는다). `view=` 가 있으면(비서의 「달력에서 열기」, 날짜 숫자,
#     나눔 단추) 그대로고, `tab=scan` 이면 진단이라 건드리지 않는다.
#   - 나눔 단추를 누르면 그 보기를 기억하고, 링크를 서버가 지은 폰 주소(`data-phone-href` — `remember=1` 없음)로 바꾼다 —
#     서버 설정 `plan.view` 는 기기 구분이 없어, 폰에서 고른 「일」이 데스크톱의 기본 보기를 덮으면 안 된다.
# 본문 맨 앞에 싣는다 — 바꿔 열 때 옛 보기가 그려지는 시간을 줄인다.
_PHONE_VIEW_JS = """(function(){
  var PHONE='(max-width:1179px) and (pointer:coarse)',K='%KEY%',CUR='%CUR%',OK=%OK%;
  if(!(window.matchMedia&&matchMedia(PHONE).matches))return;
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('.wf-seg a[data-seg]'):null;
    if(!a)return;
    try{localStorage.setItem(K,a.getAttribute('data-seg'));}catch(x){}
    a.setAttribute('href',a.getAttribute('data-phone-href'));
  },true);
  var q=new URLSearchParams(location.search);
  if(q.has('view')||q.has('tab'))return;
  var v=null;try{v=localStorage.getItem(K);}catch(x){}
  if(OK.indexOf(v)<0)v='%DEF%';
  if(v===CUR)return;
  q.set('view',v);q.delete('off');q.delete('remember');
  location.replace(location.pathname+'?'+q.toString());
})();"""


def _phone_view_js(view, keys):
    """폰 기억 스크립트 한 덩이(`<script>`). `view` 는 지금 그려진 보기, `keys` 는 등록 보기 키들 — 유효 값은 `keys + 간트`."""
    ok = json.dumps(list(keys) + [GANTT]).replace("</", "<\\/")
    return ("<script>" + _PHONE_VIEW_JS.replace("%KEY%", PHONE_VIEW_KEY).replace("%CUR%", view)
            .replace("%OK%", ok).replace("%DEF%", "day" if "day" in keys else GANTT) + "</script>")


def render_gantt(conn, token, cap, today=None, back=GANTT_BACK, fq=""):
    t = (datetime.date.fromisoformat(today) if today
         else datetime.date.today())
    start, end = window(today)
    days = (end - start).days
    base = next_workday(t)          # 예측 커서의 달력 기준(근무일)
    base_off = (base - start).days  # 창 기준 오프셋
    done_since = (t - datetime.timedelta(days=DONE_SHOW_DAYS)).isoformat()
    done, queue, off = tracker.plan_rows(conn, done_since)
    fc = {f["id"]: f for f in forecast(queue, cap)}

    milestones = []
    for p in tracker.project_list(conn):
        if p["state"] != "active":
            continue
        milestones += tracker.milestones(conn, p["id"])

    bg = _weekend_bg(days)
    # 참조 확인은 화면 한 장에 한 번(이슈 #715).
    known = tracker.known_refs(conn, *[m.get("label") or ""
                                       for m in milestones])
    marks, labels = _line_marks(start, end, t, milestones, known)
    rows = []

    # 실적 — 실측 막대(started_at~done_at, started_at 없으면 done_at 하루).
    # 건수는 **그린 행**을 센다 — done_at 파싱 불능 행을 건너뛰면서 len(done)
    # 을 쓰면 제목과 행 수가 어긋난다(독립 리뷰 Minor).
    done_rows, done_n = "", 0
    for r in done:
        d_end = parse_date(r.get("done_at"))
        d_start = parse_date(r.get("started_at")) or d_end
        if d_end is None:
            continue
        bar_l = (d_start - start).days + 0.1
        bar_r = (d_end - start).days + 0.9
        inner = _lifecycle_marks(r, start, days, bar_l, bar_r, "done") + marks
        done_rows += _row(r, inner, num="✓", row_cls="done",
                          tag='<span class="gtag ok">완료</span>', back=back)
        done_n += 1
    # 실적이 길면 기본 접힘 — 이 화면의 본체는 예측 큐인데 실적 19행이 위에
    # 서면 큐가 화면 밖으로 밀린다(배포 직후 라이브 실측).
    open_attr = " open" if done_n <= 5 else ""
    # data-rows 세 무리(끝난 것 접기·순서 컨테이너·일정 미지정 감싸기)가 j/k 로
    # 화면 순서대로 걸린다(이슈 #780 3k). 접혀 있으면 행이 모집단에서 빠진다.
    rows.append(
        f'<details class="gsec"{open_attr} data-wd-fgroup data-rows><summary class="seclab">'
        f'<span class="sk">✓ 끝난 것(실적) — 최근 '
        f'{DONE_SHOW_DAYS}일 완료 {done_n}건 (초록 채움 = 실측) ▾</span>'
        f'</summary>{done_rows or ""}</details>')

    # 예측 큐 — data-reorder 컨테이너(순서 드래그, 기존 REORDER_JS 계약)
    late_n = 0
    q_rows = ""
    for n, r in enumerate(queue, 1):
        f = fc[r["id"]]
        w0, w1 = f["w0"], f["w1"]
        a, b = workday_span(base, w0, w1)
        bar_l, bar_r = base_off + a, base_off + b
        # doing 은 착수 실측으로 왼쪽을 앵커 — 예측 시작보다 이르면 늘린다
        st = parse_date(r.get("started_at"))
        if r["state"] == "doing" and st is not None:
            bar_l = min(bar_l, (st - start).days + 0.1)
        # 채움/빈 칸이 곧 실측/예측이다(이슈 #64 5항). 진행 중인 건은 채운
        # 막대로 두되, 착수 실측이 있으면 오늘선에서 갈라 오른쪽(남은 몫)만
        # 빈 막대로 그린다 — 어디까지 실제로 했는지가 그 경계다.
        doing = r["state"] == "doing"
        cls = "" if doing else "plan"
        split = ((t - start).days + 0.5) if (doing and st is not None) else None
        # 유령 ○ 는 막대 끝(예상 완료)에 세우되, 막대가 창 밖으로 나가면 오늘
        # 자리로 접는다 — 창 끝에 clamp 하면 sticky 조작 열(.rowact, 불투명)
        # **밑**에 깔려 보이지도 눌리지도 않는다(독립 리뷰 M5).
        ghost = bar_r if bar_r + 0.5 < days else (t - start).days + 0.5
        extra = ""
        dl = parse_date(deadline_of(r))
        if dl is not None:
            fin = finish_date(base, w1)
            if fin > dl:
                cls = (cls + " late").strip()
                late_n += 1
                lb = min(bar_r, float(days)) / days * 100
                extra = (f'<div class="gbadge" style="left:{lb + 1:.2f}%">'
                         f'D+{(fin - dl).days} 지각</div>')
        inner = _lifecycle_marks(r, start, days, bar_l, bar_r, cls,
                                 extra, plan_handle=True,
                                 dur=f["dur"], split_at=split,
                                 due_drag=True,
                                 ghost_at=ghost) + marks
        # 기간 칸을 .rabtns 앞에 낸다(#780 T7-e, 리뷰 Minor 1) — CSS 가 칸을
        # 열 왼쪽(트랙 쪽)에 겹쳐 띄우므로(.pdays{right:100%}) 화면에 보이는
        # 왼→오른 순서(기간 칸 → 제외·✋해제 → ⋯)와 Tab 순서를 맞춘다.
        act = ('<div class="rowact">' + _days_form(r, token, f["dur"], back)
               + '<div class="rabtns">'
               + _sched_btn(r, token, "off", "제외", back)
               + (_clear_days_btn(r, token, back) if r.get("plan_days") else "")
               + '</div>' + _move_menu(r)
               + '</div>')
        q_rows += _row(r, inner, rid=r["id"], drag=True, act=act, num=n, back=back,
                       row_cls="doing" if doing else "",
                       tag=('<span class="gtag on">진행중</span>'
                            if doing else ""))
    # 「▶」는 뺐다(#760 G3-9) — 접힌 접이 모양인데 이 띠는 div 라 눌러도
    # 아무 일이 없었다. 접이는 바로 위 「끝난 것」 하나뿐이다.
    rows.append(f'<div class="seclab"><span class="sk">해야 할 것(예측 큐) '
                f'{len(queue)}건 — 순서×용량(하루 {cap:g}일감)이 막대를 '
                f'만든다</span></div>'
                f'<div data-reorder="1" data-reorder-reload="1" data-rows'
                f' data-token="{ui.esc(token)}" data-days="{days}">{q_rows}</div>')

    # 일정 미지정 — 접수·대기만 그린다(막대 없음 = 편성 안 됨의 시각화)
    off_rows = ""
    for r in off:
        booked = reserve.row_date(r)      # 제외까지 된 예약도 날짜를 말한다 — 「복귀」가 서서 제외는 보인다
        why = reserve.state_word(r) if booked or r["state"] == "hold" else "제외"
        # 편성 안 된 행에도 마감은 정할 수 있어야 한다 — 막대가 없으니
        # 유령 ○ 는 오늘 자리에 세운다(창 밖이면 clamp 가 끝을 잡는다).
        inner = _lifecycle_marks(r, start, days, None, None, "",
                                 due_drag=True,
                                 ghost_at=(t - start).days + 0.5) + marks
        act = ('<div class="rowact"><div class="rabtns">'
               + (_sched_btn(r, token, "auto", "복귀", back)
                  if r["state"] != "hold" and r["sched"] == "off" else "")
               + '</div></div>')
        off_rows += _row(r, inner, act=act,
                         num=why, back=back)
    rows.append(f'<div class="seclab"><span class="sk">일정 미지정 '
                f'{len(off)}건 — 용량을 먹지 않는다</span></div>'
                '<div data-rows style="display:contents">' + off_rows + '</div>')

    stats = (
        '<div class="planstats">'
        f'<div class="stat"><div class="v">{len(queue)}</div>'
        '<div class="k">예측 큐</div></div>'
        f'<div class="stat"><div class="v"'
        + (' style="color:var(--danger)"' if late_n else "")
        # 「(이 순서면)」은 한 덩이로 끊는다(#760 G3-8) — 폰 116px 타일에서
        # 「순서」와 「면)」 사이가 갈려 글자 하나가 둘째 줄로 떨어졌다.
        # 셋째 라벨은 무엇이 미지정인지 말한다 — 달력 트레이의 「마감
        # 미지정」과 다른 수를 센다(여긴 편성 밖 = 일정 미지정 절).
        + f'>{late_n}</div><div class="k">지각 위험 '
        '<span class="nw">(이 순서면)</span></div></div>'
        f'<div class="stat"><div class="v">{len(off)}</div>'
        '<div class="k">일정 미지정</div></div></div>')
    # 셋 다 0 이면 **빈 간트 대신** 빈 상태와 다음 행동(#760 G3-11) — 범례·
    # ＋－⟲·주 눈금만 선 간트는 고장인지 비었는지 못 가른다.
    if not queue and not off and not done_n:
        import newissue          # 늦은 import — newissue 가 issues 를 싣는다
        return (stats + '<div class="card">' + ui.empty("예측할 이슈가 없다")
                + '<p class="meta" style="text-align:center">이슈를 만들면 '
                  '순서·용량대로 막대가 선다</p>' + ui.empty_act(newissue.button(empty=True)) + '</div>')

    tools = ('<div class="card-head"><span class="card-title">간트</span>'
             + ui.zoom_tools("plan", zvar="--z", wrap=".gwrap",
                             zmin=1, zmax=8, zdef=1.5, wheel="always", label="배율")
             + '</div>'
             '<p class="meta">드래그로 순서 · 막대 오른쪽 손잡이로 기간 · '
             '○를 날짜 위로 끌어 마감 · 휠/크기 단추로 확대</p>'
             # 범례는 글자만이 아니라 **실물 조각**을 낸다 — "예측/실적" 이라는
             # 말로는 화면의 어느 막대를 가리키는지 안 붙는다(이슈 #64 5항).
             '<p class="gkey">'
             '<span><i class="k-done"></i>완료(실측)</span>'
             '<span><i class="k-doing"></i>진행 중</span>'
             '<span><i class="k-plan"></i>예정(계산)</span>'
             '<span><i class="k-late"></i>지각 위험</span>'
             '<span>○접수 ┈대기 ●약속 ○마감(흐린 ○를 끌면 마감 지정)'
             '</span></p>')

    body_rows = "".join(rows)
    # 주말 음영은 트랙 요소에만 건다 — 행 전체에 걸면 라벨 열까지 줄무늬가
    # 지나간다. 스케일 트랙은 라벨이 읽혀야 해서 뺀다.
    track_bg = (f'<style>.gantt .row .gtrack{{background:{bg}}}'
                '.gantt .gscale .gtrack{background:none}</style>')
    # data-start·data-days 는 마감 드래그가 **절대 날짜**를 만드는 자다
    # (기간 손잡이의 delta 계약과 다르다 — 아래 _DUEDRAG_JS 주석).
    # 필터 칸(이슈 #20485 판단 56·59) — 간트 뿌리는 `.gantt` 다. 막대·끌기는 그대로고 거른 행은 `data-wd-fout` 으로만 숨는다
    find = ui.row_find_bar("번호·제목", "이슈", q=fq, total=done_n + len(queue) + len(off))
    gantt = (f'<div class="card">{tools}{track_bg}<div class="gwrap">'
             f'<div class="gantt" data-start="{start.isoformat()}"'
             f' data-days="{days}" data-token="{ui.esc(token)}" data-wd-rows>'
             f'{_scale(start, days, labels)}'
             f'{body_rows}</div></div></div>')
    return (find + stats + gantt + ui.filter_zero("이슈가") + ui.ROWFIND_SCRIPTS + f"<script>{_JS}</script>"
            + f"<script>{ui.ROWMENU_JS}</script>")


def _js_str(s):
    """JS confirm 문자열 선세척(assist.py 의 safe_title 과 같은 계약).
    ui.esc(html.escape)만으로는 안 된다 — HTML 파서가 속성값을 JS 엔진보다
    먼저 디코드하므로 `'` 가 든 제목 접두는 confirm(...) 을 SyntaxError 로
    깨고, 깨진 confirm 은 **막지 않고 그냥 제출**된다(독립 리뷰 I1)."""
    return (s or "").replace("\\", "").replace("'", "")


def _scan_pair_btn(token, act, a_id, b_id, label, confirm=""):
    """중복 의심쌍 액션 버튼 하나 = 폼 하나(_sched_btn 과 같은 골격).
    수신은 컬렉션 경로 POST /issues/scan-act (이슈 #51). confirm 은 반드시
    _js_str 세척을 거친 문자열만 — raw 삽입이다."""
    js = f' onsubmit="return confirm(\'{confirm}\')"' if confirm else ""
    return (f'<form method="post" action="{ui.base()}/issues/scan-act"{js}>'
            f'{ui.hidden("token", token)}{ui.hidden("act", act)}'
            f'{ui.hidden("a", str(a_id))}{ui.hidden("b", str(b_id))}'
            f'<button type="submit">{ui.esc(label)}</button></form>')


def render_scan(conn, token, fq=""):
    # 보관분 제외(이슈 #712 · 머지 전 리뷰 I3). 이 화면은 병합·사슬·에픽·
    # 정체 일괄 처리 버튼을 달아 「지금 결정하라」고 말하는 자리다 — 사람이
    # 그 날짜까지 안 보기로 정해 치운 것을 여기 세우면 보관이 곧 잔소리가
    # 된다. 브리핑의 정체 절(`_issues_stale_rows`)이 같은 판단을 이미 했다.
    arch, arch_day = tracker.archive_visible()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done' AND is_req=0" + arch,
        (arch_day,))]
    dismissed = tracker.scan_dismissed(conn)
    pairs = similar_pairs(rows, dismissed=dismissed)
    groups = prefix_groups(rows)
    stale = stale_rows(rows)

    def link(r):
        return (f'<a href="{ui.base()}/issues/{r["id"]}?back=/plan?tab=scan">'
                f'#{r["id"]} {ui.esc(r["title"])}</a>')

    def pair_actions(a, b):
        lo, hi = sorted((a["id"], b["id"]))
        return ('<span style="display:flex;gap:6px;margin-top:4px">'
                + _scan_pair_btn(token, "merge", lo, hi, "병합(한 건으로)",
                                 f"#{lo}·#{hi} 를 한 이슈로 병합할까요? "
                                 "원본은 완료 처리됩니다(롤백 가능).")
                + _scan_pair_btn(token, "chain", lo, hi,
                                 f"사슬로(#{hi}→#{lo} 후속)")
                + _scan_pair_btn(token, "dismiss", lo, hi, "서로 다른 일(기억)",
                                 f"#{lo}·#{hi} 를 서로 다른 일로 기억할까요? "
                                 "이 쌍은 다시 묻지 않습니다.")
                + '</span>')

    def fa(title, ids, at):
        """진단 목록 줄의 필터 속성(이슈 #20485 판단 59) — 줄 하나가 한 건이다(쌍·묶음·정체 이슈)."""
        return ui.find_attrs(title, ids, at)

    def pair_find(a, b):
        return fa("#%s %s #%s %s" % (a["id"], a["title"], b["id"], b["title"]), (a["id"], b["id"]), "pair-%s-%s" % (a["id"], b["id"]))

    def group_find(k, v):
        return fa("[%s] " % k + " ".join("#%s %s" % (r["id"], r["title"]) for r in v), [r["id"] for r in v], "grp-%s" % k)

    p_rows = "".join(
        f'<div class="row"{pair_find(a, b)}>'
        f'<span class="t" style="flex:1;font-size:calc(13px * var(--uz, 1))">'
        f'{link(a)}<br>{link(b)}<br>'
        f'<small class="meta">제목 유사도 {j * 100:.0f}%</small>'
        f'{pair_actions(a, b)}</span></div>'
        for j, a, b in pairs) or ui.empty("없음")
    # 빈 문구는 `.row` 로 감싸지 않는다(#760 G3-14) — `.row` 가 flex 라
    # `.empty` 가 내용 폭으로 줄어 왼쪽 끝에 붙었다(다른 화면 빈 문구는 가운데).
    forget = ""
    if dismissed:
        # 무시 기억을 보이게 + 되돌릴 길(독립 리뷰 I2 — 오클릭 한 번이
        # 영구·비가시 침묵이 되면 안 된다). 해제는 전체 비우기 하나만 —
        # 쌍별 해제 UI 는 목록이 커질 때 다음 판.
        forget = (
            '<div class="row"><small class="meta" style="flex:1">'
            f'무시 기억 {len(dismissed)}쌍 — 다시 묻지 않는 중</small>'
            f'<form method="post" action="{ui.base()}/issues/scan-act" '
            f'onsubmit="return confirm(\'무시 기억 {len(dismissed)}쌍을 '
            "전부 비울까요? 다음 진단부터 다시 묻습니다.')\">"
            f'{ui.hidden("token", token)}'
            f'{ui.hidden("act", "dismiss-clear")}'
            '<button type="submit">기억 비우기</button></form></div>')
        p_rows += forget

    def group_form(k, v):
        # 대표(radio) 지정 + 나머지 parent_id 일괄 — 이미 사슬에 속한(부모
        # 있는) 구성원은 handle_scan_act 가 건너뛴다(기존 계보 보존).
        radios = " ".join(
            f'<label style="white-space:nowrap"><input type="radio" '
            f'name="rep" value="{r["id"]}"{" checked" if i == 0 else ""}> '
            f'<a href="{ui.base()}/issues/{r["id"]}?back=/plan?tab=scan">#{r["id"]}</a>'
            '</label>' for i, r in enumerate(v))
        ids = ",".join(str(r["id"]) for r in v)
        return (f'<form method="post" action="{ui.base()}/issues/scan-act" '
                'style="display:flex;gap:8px;align-items:center;'
                'flex-wrap:wrap;margin-top:4px" '
                f'onsubmit="return confirm(\'[{ui.esc(_js_str(k))}] '
                f"{len(v)}건을 대표 이슈의 사슬로 묶을까요?')\">"
                f'{ui.hidden("token", token)}{ui.hidden("act", "epic")}'
                f'{ui.hidden("ids", ids)}'
                f'<span class="meta">대표:</span>{radios}'
                '<button type="submit">에픽 사슬화</button></form>')

    g_rows = "".join(
        f'<div class="row"{group_find(k, v)}>'
        f'<span style="flex:1;font-size:calc(13px * var(--uz, 1))">'
        f'<b>[{ui.esc(k)}]</b> {len(v)}건 — '
        + " · ".join(f'<a href="{ui.base()}/issues/{r["id"]}?back=/plan?tab=scan">'
                     f'#{r["id"]}</a>' for r in v)
        + group_form(k, v) + '</span></div>'
        for k, v in groups.items()) or ui.empty("없음")

    s_rows = "".join(
        f'<div class="row"{fa("#%s %s" % (r["id"], r["title"]), (r["id"],), str(r["id"]))}>'
        f'<label class="t" style="flex:1;font-size:calc(13px * var(--uz, 1))">'
        f'<input type="checkbox" name="sids" value="{r["id"]}"> '
        f'{link(r)} <small class="meta">갱신 {ui.ts(r.get("updated")) or "?"}'
        '</small></label></div>'
        for r in stale) or ui.empty("없음")
    if stale:
        # 체크된 것만 일괄 전이 — 닫기는 done, 보류는 hold. 버튼 두 개가 한
        # 폼의 verdict 값을 가른다.
        s_rows = (
            f'<form method="post" action="{ui.base()}/issues/scan-act" '
            'onsubmit="return event.submitter.value!==\'done\''
            '||confirm(\'체크한 이슈를 완료로 닫을까요?\')">'
            f'{ui.hidden("token", token)}{ui.hidden("act", "stale")}'
            + s_rows
            + '<div class="row" style="gap:6px">'
              '<button type="submit" name="verdict" value="hold">'
              '체크한 것 보류</button>'
              '<button type="submit" name="verdict" value="done">'
              '체크한 것 닫기</button></div></form>')

    # 셋 다 0 이면 카드 하나 한 줄(#760 G3-14) — 「없음」 세 상자가 폰 첫 화면
    # 약 500px 을 먹었다. 무시 기억 줄은 남긴다: 그게 되돌릴 유일한 길이다.
    if not pairs and not groups and not stale:
        return ('<div class="card">'
                + ui.empty("세 진단 모두 해당 없음 — 중복 의심·주제 군집·"
                           f"정체 재고(갱신 {STALE_SCAN_DAYS}일+)")
                + (f'<div class="rows">{forget}</div>' if forget else "")
                + '</div>')
    find = ui.row_find_bar("번호·제목", "진단", q=fq, total=len(pairs) + len(groups) + len(stale))
    return (
        find + '<div data-wd-rows><div class="card" data-wd-fgroup><div class="card-title">중복 의심 '
        f'{ui.pill("bad" if pairs else "idle", f"{len(pairs)}쌍")}</div>'
        '<p class="meta">제목 토큰 유사도 — 같은 사슬 쌍과 "서로 다른 일" '
        '판정 쌍은 뺐다.</p>'
        f'<div class="rows">{p_rows}</div></div>'
        '<div class="card" data-wd-fgroup><div class="card-title">주제 군집 '
        f'{ui.pill("warn" if groups else "idle", f"{len(groups)}묶음")}</div>'
        f'<div class="rows">{g_rows}</div></div>'
        '<div class="card" data-wd-fgroup><div class="card-title">정체 재고 '
        f'{ui.pill("idle", f"갱신 {STALE_SCAN_DAYS}일+ {len(stale)}건")}</div>'
        f'<div class="rows">{s_rows}</div></div></div>' + ui.filter_zero("항목이") + ui.ROWFIND_SCRIPTS)


def _fv(form, key, default=""):
    v = form.get(key)
    return v[0] if v else default


def _scan_fail(title, detail):
    return 200, ui.page("일정", ui.alert(title, detail, "")
                        + f'<p><a href="{ui.base()}/plan?tab=scan">← 진단으로</a></p>',
                        active="/plan"), ""


def handle_scan_act(form):
    """POST /issues/scan-act — 진단 탭 쓰기 액션(이슈 #51). reorder·
    reorder 처럼 컬렉션 수준 경로라 console 이 parse_issue_path **앞**에서
    잡는다(#35 trip-wire 의 경로 차원 이행 — 여기 없는 act 는 400 이고,
    per-issue 폼 키(title/body/state)가 아예 없어 handle_update 로 샐 길이
    없다).

    act=merge   a,b — #70 병합 엔진(tracker.merge_register) 배선. 제목은
                앞(작은 번호) 이슈 것을 승계, 본문에 진단 탭 출처를 남긴다.
    act=chain   a,b — 큰 번호(나중 이슈)를 작은 번호의 후속으로 사슬 연결.
    act=dismiss a,b — "서로 다른 일" 기억 — 같은 쌍은 다시 묻지 않는다.
    act=epic    ids,rep — 대표 외 구성원 parent 를 rep 로 일괄. 이미 부모
                있는 구성원은 건너뛴다(기존 계보 보존).
    act=stale   sids,verdict(done|hold) — 정체 재고 일괄 전이. done 은
                handle_state 와 같은 선행 해제 알림을 낸다. 세션이 hold 를
                보내면 아무것도 안 쓰고 409 다(보류는 사람만 세운다)."""
    back = "/plan?tab=scan"
    act = _fv(form, "act")
    unblocked_emits = []
    try:
        conn = tracker.connect()
        try:
            if act in ("merge", "chain", "dismiss"):
                try:
                    a, b = int(_fv(form, "a")), int(_fv(form, "b"))
                except ValueError:
                    return _scan_fail("잘못된 요청", "이슈 번호가 아니다")
                lo, hi = min(a, b), max(a, b)
                if act == "dismiss":
                    err = tracker.scan_dismiss_add(conn, lo, hi)
                    if err:
                        return _scan_fail("무시 기억 실패", err)
                elif act == "chain":
                    err = tracker.set_parent(conn, hi, lo)
                    if err:
                        return _scan_fail("사슬 연결 실패", err)
                    try:
                        tracker.add_log(conn, hi,
                                        f"[계보] 진단 탭 중복 판정 — 부모를 "
                                        f"#{lo} 로 지정")
                    except sqlite3.Error:
                        pass  # set_parent 는 이미 commit — handle_parent 계약
                else:  # merge
                    row_lo = tracker.get(conn, lo)
                    if row_lo is None:
                        return _scan_fail("병합 실패", f"없는 이슈다: #{lo}")
                    # 출처(이슈 #619) — 생성이 `merge_register` 안쪽이라
                    # `src=` 를 못 넘겨 스레드에 심는다. **A2 표에 없는
                    # 16번째 생성 경로다**(표는 15개를 셌다) — 안 심으면
                    # 요청 층의 기본 라벨(`web` + 경로)로 떨어진다.
                    import plainchat    # 함수 안 — 대화에서 바뀐 이슈의 이름이 팀 제목이 되지 않게(이슈 #20544)
                    title, err = plainchat.merge_title(conn, [lo, hi])
                    if err:
                        return _scan_fail("병합 실패", err)
                    tracker.set_src("web", "진단 탭 중복 병합")
                    new_id, err = tracker.merge_register(
                        conn, [lo, hi], title,
                        f"진단 탭 중복 판정 병합(이슈 #51) — 원본 "
                        f"#{lo}·#{hi}")
                    if err:
                        return _scan_fail("병합 실패", err)
                    return 302, "", f"/issues/{new_id}"
            elif act == "epic":
                try:
                    rep = int(_fv(form, "rep"))
                    ids = [int(s) for s in _fv(form, "ids").split(",") if s]
                except ValueError:
                    return _scan_fail("잘못된 요청", "이슈 번호가 아니다")
                if rep not in ids:
                    return _scan_fail("잘못된 요청", "대표가 묶음 밖이다")
                linked, skipped = [], []
                for iid in ids:
                    if iid == rep:
                        continue
                    row = tracker.get(conn, iid)
                    if row is None or row["parent_id"] is not None:
                        skipped.append(iid)  # 기존 계보 보존
                        continue
                    err = tracker.set_parent(conn, iid, rep)
                    (skipped if err else linked).append(iid)
                if linked:
                    try:
                        tracker.add_log(
                            conn, rep,
                            "[에픽 사슬화] 진단 탭 군집 — "
                            + " ".join(f"#{i}" for i in linked)
                            + f" {len(linked)}건 연결"
                            + (f", {len(skipped)}건 건너뜀(기존 계보 등)"
                               if skipped else ""))
                    except sqlite3.Error:
                        pass
            elif act == "stale":
                verdict = _fv(form, "verdict")
                if verdict not in ("done", "hold"):
                    return _scan_fail("잘못된 요청", f"모르는 판정: {verdict[:20]}")
                sids = form.get("sids") or []
                if not sids:
                    return _scan_fail("정체 판정", "체크한 이슈가 없다")
                sid_ints = set()
                for s in sids:
                    try:
                        sid_ints.add(int(s))
                    except ValueError:
                        pass
                # 세션이 건 보류는 여기서도 거절한다(이슈 #20018) — 하나라도 걸리면 아무 이슈도 안 바꾼다
                import issues  # 순환 회피(모듈 상단 금지)
                for iid in sorted(sid_ints):
                    cur = tracker.get(conn, iid)
                    if refused := issues._session_hold_refusal(iid, cur and cur["state"], verdict):
                        return 409, _scan_fail("바꾸지 않았다", refused)[1], ""
                for iid in sorted(sid_ints):
                    ok = tracker.update(conn, iid, state=verdict)
                    if verdict == "done" and ok:
                        try:
                            # 같은 일괄에서 함께 닫히는 이슈는 해제 대상에서
                            # 뺀다 — "선행 해제 #B" 알림 직후 B 도 닫히는
                            # 노이즈(독립 리뷰 Minor).
                            u = tracker.done_facts(
                                conn, iid, exclude=sid_ints).unblocked
                        except sqlite3.Error:
                            u = []
                        if u:
                            unblocked_emits.append((u, iid))
            elif act == "dismiss-clear":
                tracker.scan_dismiss_clear(conn)
            else:
                return 400, ui.page("일정", ui.alert(
                    "없는 액션", f"scan-act 가 모르는 act 다: {act[:20]}", ""),
                    active="/plan"), ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _scan_fail("저장 실패", str(e))
    if unblocked_emits:
        import issues  # 순환 회피(모듈 상단 금지) — 알림만 빌려 쓴다
        for u, iid in unblocked_emits:
            issues._emit_unblocked(u, iid)
    return 302, "", back


def render_page(token, tab="", cap_raw="", today=None, *, view_raw="", remember_raw="", q=None, views=()):
    """`/plan` 한 쪽 — 머리 줄(나눔 단추) + 고른 보기의 몸.

    보기는 코어 「간트」와 등록부 보기(`views`, `plugin_registry.screen_views("/plan")` — 월·주·일)다. 등록 보기가
    없으면(기본값) 나눔 없이 간트다. `tab=scan` 은 간트 쪽 진단이고 보기 기억을 건드리지 않는다.

    보기 계약(`plugin_registry.View.render`, `reg.view`) — `render(token: str, q: dict[str, list[str]],
    today: str | None = None) -> str`. 본문 HTML 조각을 낸다(`ui.page` 로 감싸지 않는다 — 감싸기·머리 줄·폰 스크립트는
    여기 몫). `q` 는 콘솔의 `parse_qs` 사전 그대로(`off`·`src`·날짜 등 그 보기만의 질의를 거기서 읽는다). 던지면 코어가
    「보기 조회 실패」 상자로 접는다 — 한 보기의 실패가 나눔 단추를 못 쓰게 만들지 않는다."""
    cap = cap_float(cap_raw)
    q = q or {}
    keys = tuple(v.key for v in views)
    cap_tail = f"&amp;cap={ui.esc(cap_raw)}" if cap_raw else ""
    src = (q.get("src") or [""])[0]
    keep = (f"&amp;src={urllib.parse.quote(src)}" if src else "") + cap_tail
    scan = tab == "scan"
    view = GANTT if scan else view_pref(view_raw, keys, remember=(remember_raw == "1"))
    if scan or view == GANTT:
        try:
            conn = tracker.connect()
            try:
                fq = (q.get("q") or [""])[0].strip()
                inner = (render_scan(conn, token, fq) if scan
                         else render_gantt(conn, token, cap, today, back=gantt_back(src, cap_raw), fq=fq))
            finally:
                conn.close()
        except sqlite3.Error as e:
            return ui.page("일정", ui.alert("조회 실패", str(e), act=ui.reread()), active="/plan")
        if scan:
            inner = f'<p class="meta"><a href="{ui.base()}/plan?view=gantt{cap_tail}">← 간트로</a></p>' + inner
        lead = _CSS
    else:
        try:
            inner = next(v for v in views if v.key == view).render(token, q, today)
        except Exception as e:  # 한 보기의 실패를 접는다 — 나눔 단추는 남아 다른 보기로 갈 수 있다
            inner = ui.alert("보기 조회 실패", str(e), act=ui.reread())
        lead = ""
    phone = _phone_view_js(view, keys) if views and not scan else ""
    body = phone + lead + view_bar(view, views, scan=scan, keep=keep, cap=cap_tail) + inner
    # 달력 보기의 「오늘」은 아이콘만 단추라(단추 규칙 #20278 어긋남 21) 폰의 떠 있는 메뉴 「이 화면」에 글자 칸이 있다 — 본문의 단추를 대신 누른다
    # 간트·진단은 필터 칸이 서면 폰 ＋ 「필터 칸」이 그 칸을 찾는다(판단 56·59) — 달력 보기는 칸이 없고 `q` 를 읽지 않는다
    acts = (TODAY_ACT,) if views and view != GANTT else ((ui.FIND_ACT,) if 'data-pact="find"' in inner else ())
    return ui.page("일정", body, active="/plan", fresh="issues", acts=acts)
