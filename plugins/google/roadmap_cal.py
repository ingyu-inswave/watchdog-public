"""로드맵의 외부 일정 한 줄(이슈 #37, 판 G #1022) — `/roadmap` 머리 카드 밑 공용 시간자 트랙.

옛 `roadmap` 의 외부 일정(gcal) 겹침 절을 옮겼다. 핵심 로드맵은 조각 자리 `roadmap.calendar` 로
`placeholder(off, fresh)` 를 받고, 카드 본문은 `/fragment/roadmap-cal?off=N` 이 뒤따라 붙인다.
창 계산과 격자(`window`, `off_int`, `day_index`, `_grid`, `_wrap`, `WEEKS`)는 핵심 `roadmap` 것을 쓴다
(google → 핵심). 마커 스타일(`.lane .cal`·`.caln`)은 로드맵 페이지의 `_CSS` 에 산다 — 조각 응답에
`<style>` 을 붙이면 카드 자리를 차지한다(`render_cal_fragment` 주석)."""
import datetime

import assist
import cache
import roadmap
import ui

CAL_LIMIT = 200   # 8주 창의 상한. gcal list 기본(100)으로는 바쁜 창이 잘린다


def cal_frag_key(start):
    """캐시 키 — **창을 담는다**. WEEKS 가 상수라 start 하나가 창을 결정한다.
    안 담으면 ◀▶ 로 창을 옮겨도 이전 창 일정이, 그것도 '신선'하다는 얼굴로
    그대로 나온다."""
    return f"roadmap-cal-{start.isoformat()}"


def fetch_cal(start, end):
    """창 전체의 gcal 일정. `--to` 는 **포함** 경계라 end 하루 전을 준다
    (end 는 미포함 경계). 조회 자체는 assist 몫이다 — GCAL_PY·타임아웃·파서가
    거기 살고, 여기서 남의 비공개 `_run` 을 부르면 그 계약이 두 곳으로 샌다."""
    last = end - datetime.timedelta(days=1)
    return assist.fetch_calendar_range(start.isoformat(), last.isoformat(),
                                       CAL_LIMIT)


def group_by_date(rows, start, end):
    """[{when,title,…}] → {일 인덱스: [제목…]}. `when` 은 시각형
    `YYYY-MM-DD HH:MM ~ HH:MM` 과 종일형 `YYYY-MM-DD (종일)` 둘 다 앞 10자가
    날짜다. 창 밖·형식 밖 행은 **버린다**(마커 단위 격리 — 한 줄이 트랙을
    통째로 못 지운다)."""
    out = {}
    for r in rows:
        day = roadmap.day_index((r.get("when") or "")[:10], start, end)
        if day is None:
            continue
        out.setdefault(day, []).append(r.get("title") or "(제목 없음)")
    return out


def _cal_track(by_day, start, end):
    """외부 일정 한 줄 — 날짜별 마커 1개(제목별 아님). 8주 창에 하루 여러
    건이면 같은 x 에 겹쳐 못 읽으므로, 제목은 title 속성에 모으고 2건 이상만
    건수를 작게 붙인다. 여기 마커는 **끌 수 없다** — 남의 캘린더다."""
    days = (end - start).days
    out = roadmap._grid(start, end)
    for day in sorted(by_day):
        titles = by_day[day]
        # **날 가운데**(day+0.5)에 세운다(#760 G3-28) — 날 시작(0%)에 서면
        # `translateX(-50%)` 가 창 첫날 마커·건수의 왼쪽 반을 트랙 밖으로 밀어
        # `overflow-x:auto` 에 잘렸다(「▌」「²」). 끌 수 없는 표시 전용이라
        # 드래그 좌표(`pos_pct`·`data-day`) 계약과 무관하다 — 끄는 마커는 그대로다.
        left = (day + 0.5) * 100.0 / days
        d = (start + datetime.timedelta(days=day)).isoformat()
        t = ui.esc(f"{d} · " + " / ".join(titles))
        out += f'<b class="cal" style="left:{left:.2f}%" title="{t}">■</b>'
        if len(titles) > 1:
            out += (f'<span class="caln" style="left:{left:.2f}%">'
                    f'{len(titles)}</span>')
    # `lane` 으로 감싼다 — 트랙 CSS 가 전부 `.lane .track` 꼴의 **하위 선택자**라
    # 이 클래스가 없으면 position 이 안 걸려 마커가 왼쪽에 줄줄이 붙는다
    # (라이브 라운드 1 에서 실측: 시간축이 통째로 무너진 채 카드는 멀쩡해 보였다).
    return f'<div class="lane">{roadmap._wrap(out, start, end)}</div>'


def _truncated(rows):
    """상한에 닿았으면 실토 한 줄 — 안 내면 건수 알약이 조용히 거짓이 된다
    (200건에서 잘린 창을 '30건'처럼 말한다)."""
    if len(rows) < CAL_LIMIT:
        return ""
    return (f'<p class="meta">{ui.icon("warning")} 상한 {CAL_LIMIT}건에서 '
            '잘렸다 — 이 창엔 더 있다.</p>')


def render_cal_fragment(off_raw="", fresh=False):
    """`/fragment/roadmap-cal?off=N` — 외부 일정 한 줄 트랙 한 장.

    `/roadmap` 은 로컬 SQLite 만 읽는 동기 렌더다. 외부 I/O 를 그 안에 넣으면
    2026-08-14 에 fragment 체계를 만든 이유(동기 수집 6.8~10.3초)를 그대로
    되밟는다 — 골격(레인들)은 즉시 그리고 이 카드만 뒤따라 붙는다."""
    off = roadmap.off_int(off_raw)
    start, end = roadmap.window(off_raw)
    rows, age, err, refreshing = cache.cached(
        cal_frag_key(start), lambda: fetch_cal(start, end), fresh)
    by_day = group_by_date(rows, start, end)
    body = (_cal_track(by_day, start, end) if by_day
            else '<p class="meta">이 기간엔 외부 일정이 없다.</p>')
    body = _truncated(rows) + body
    # 건수는 **일정 수**(날짜 수가 아니다) — 창 안에 든 것만 센다.
    n = sum(len(v) for v in by_day.values())
    # **_CSS 를 앞에 붙이지 마라.** ui.FRAG_JS 는 응답의 `firstElementChild`
    # **하나만** 꽂으므로, <style> 이 앞에 오면 그게 카드 자리를 차지하고
    # 카드는 통째로 사라진다(라이브에서 실측). 스타일은 페이지가 이미 싣는다.
    return assist.frag_card(
        f'{ui.icon("event")} 외부 일정', n, body, age, f"/roadmap?off={off}",
        err, f"/fragment/roadmap-cal?off={off}" if refreshing else None)


def placeholder(off, fresh):
    """조각 자리 `roadmap.calendar` — 로드맵 머리 카드 밑에 서는 비동기 카드 자리 한 장.

    외부 일정은 레인마다 겹치지 않고 **공용 시간자 한 줄**로 머리 밑에 둔다 —
    프로젝트에 안 매인 일정이라 어느 레인에도 진짜로 속하지 않는다(이슈 #37).
    fresh 는 카드의 '새로고침' 링크(?fresh=1)에서 온다 — **fragment 경로에
    그대로 실어야** 캐시를 건너뛴다(assist·today 와 같은 계약). 안 실으면
    페이지만 다시 그려지고 카드는 TTL 동안 같은 값이라, 사람이 요구한
    "지금 값"이 몇 번을 눌러도 안 온다(독립 리뷰 I1)."""
    return ui.frag(f"/fragment/roadmap-cal?off={off}"
                   + ("&fresh=1" if fresh else ""), "외부 일정", "event")
