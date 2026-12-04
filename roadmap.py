"""'/roadmap' 타임라인 — 프로젝트별 일정·다음 할 일 가시화(이슈 #35).

spec: specs/2026-08-15-roadmap-design.md. 로컬 SQLite 만 읽는 동기 렌더
(fragment·캐시 불필요 — gcal·gmail 같은 외부 I/O 가 없다). 날짜 파싱 실패는
마커 단위 격리: 그 마커만 생략하고 레인·화면은 산다.
"""
import datetime
import sqlite3
import urllib.parse

import plugin_registry
import projects
import tracker
import ui

WEEKS = 8   # 창 폭(주)
STEP = 4    # ◀▶ 한 번에 움직이는 주 수


def off_int(raw):
    """주 오프셋 정수화 — 비정수는 0, |off| 는 1000주(≈19년)로 clamp(리뷰
    Minor: 극단값이 date 연산 OverflowError 로 페이지 전체를 오류 카드로
    접는다 — 마커 격리 태도와 어긋난다)."""
    try:
        off = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(-1000, min(1000, off))


def window(off_raw, today=None):
    """(start, end) — (오늘이 낀 주의 월요일 − 1주) + 7·off 일부터 WEEKS 주.
    end 는 미포함 경계. off 비정수는 0."""
    off = off_int(off_raw)
    t = (datetime.date.fromisoformat(today) if today
         else datetime.date.today())
    monday = t - datetime.timedelta(days=t.weekday())
    start = monday + datetime.timedelta(weeks=off - 1)
    return start, start + datetime.timedelta(weeks=WEEKS)


def day_index(date_str, start, end):
    """ISO 날짜 → 창 안 일 인덱스(0-base). 창 밖(end 미포함)·빈 값·파싱 실패는
    None. 드래그 마커가 `data-day` 로 싣는 값이고 `pos_pct` 의 재료다 — 화면이
    쓰는 좌표와 드래그가 쓰는 좌표가 갈리면 안 되므로 한 곳에서 낸다."""
    try:
        d = datetime.date.fromisoformat((date_str or "").strip())
    except (ValueError, AttributeError):
        return None
    if not (start <= d < end):
        return None
    return (d - start).days


def pos_pct(date_str, start, end):
    """ISO 날짜 → 트랙 왼쪽 % 위치. 창 밖(end 미포함)·빈 값·파싱 실패는
    None — 호출자는 None 마커를 그리지 않는다."""
    day = day_index(date_str, start, end)
    if day is None:
        return None
    return day * 100.0 / (end - start).days


def next_issue(rows):
    """정본 정렬 결과(issues_of_project)에서 open·doing 첫 행 — hold 는 보류라
    '다음'이 아니다(spec: 보류를 다음이라 말하면 화면이 거짓말한다)."""
    for r in rows:
        if r["state"] in ("open", "doing"):
            return r
    return None


_CSS = """<style>
/* 두 손가락은 브라우저 것이다(이슈 #145, plan `.gwrap` 과 같은 이유) — 핀치를
   채 오지 않는다. 시간축 확대는 ＋－⟲ 버튼이 정본. */
.lane .trackwrap{overflow-x:auto}
/* 가로 확대(이슈 #141) — 배율은 `ui.ZOOM_JS` 가 :root 에 꽂는 --rz 다.
   기준을 `max(640px,100%)` 로 잡아야 배율 1 이 **이 화면의 종전 폭 그대로**가
   된다(좁은 폰은 640px 고정, 넓은 화면은 상자 폭). 100% 만 쓰면 폰에서 배율
   1 이 기존보다 좁아지고, 640px 만 쓰면 넓은 화면에서 확대가 안 먹는다. */
.lane .track{position:relative;height:52px;
  min-width:calc(var(--rz,1)*max(640px,100%));
  border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
/* 날짜 눈금 줄 — 이 화면엔 **주 라벨이 아예 없었다**(눈금선만 있고 날짜가
   없어 마커가 언제인지 못 읽었다, 390px 실측). 레인 트랙과 같은 상자 계열
   (.trackwrap)이라 줌·스크롤 동기를 그대로 탄다. */
.lane .track.rscale{height:20px;border-bottom:0}
.lane .rwk{position:absolute;top:3px;transform:none;font-size:.66rem;
  color:var(--muted);white-space:nowrap;padding-left:2px}
.lane .tick{position:absolute;top:0;bottom:0;width:1px;background:var(--border);
  opacity:.5}
.lane .todayline{position:absolute;top:0;bottom:0;width:2px;
  background:var(--danger)}
.lane .msbar{position:absolute;top:8px;height:8px;border-radius:4px;
  background:var(--bar);opacity:.55}
.lane b{position:absolute;transform:translateX(-50%);font-weight:400}
.lane .ms{top:2px;color:var(--accent)}
.lane .pm{top:20px;color:var(--warn)}
.lane .du{top:20px;color:var(--muted)}
.lane .mslabel{position:absolute;top:32px;transform:translateX(-50%);
  font-size:.72rem;color:var(--muted);white-space:nowrap}
.lane .nextline{margin:6px 0 0;font-size:.9rem}
.lane i{font-style:normal}
.rmnav .btn{flex:none;width:auto;padding:6px 16px}
.rmnav .card-title{flex:1;text-align:center}
/* 확대 도구는 ◀▶ 보다 작다 — 창 이동이 이 화면의 주 조작이고 배율은 곁가지다.
   선택자에 `.rmnav` 를 붙인 건 **특이도로 이기기 위해서**다(클래스 3개 = 0,3,0
   > `.rmnav .btn` 의 0,2,0) — 순서에 기대면 규칙이 위로 옮겨지는 순간 조용히
   져서 ＋－⟲ 가 ◀▶ 만큼 커지고 머리 카드가 화면 한 장을 먹는다(그 상태를
   라이브 캡처에서 실측했다). 순서가 아니라 클래스 수가 근거다. */
.rmnav .ztools{display:flex;gap:6px;align-items:center}
.rmnav .ztools .btn{padding:3px 11px;font-size:13px}
/* 드래그(이슈 #37) — touch-action:none 은 마커에만: 트랙 가로 스크롤·페이지
   세로 스크롤은 산다.
 **가로 음수 마진을 쓰지 마라.** 절대배치 + translateX(-50%) 요소의 박스
   중심은 `left + margin-left` 다 — 탭 영역을 넓히려고 좌우에 음수 마진을 걸면
   그만큼 마커가 **제 날짜에서 왼쪽으로 밀린다**(실측: margin-left −7px 에서
   day 0.50 자리의 마커가 day −0.31 에 섰다 = 7px). padding 만으로 충분하다:
   padding 은 박스를 중심 기준으로 양쪽으로 키우므로 중심이 안 움직인다.
   세로 음수 마진(margin-top)은 padding-top 만큼 되돌리는 몫이라 남긴다.

   2026-08-21(이슈 #141) 정정: 옛 주석은 "padding 은 대칭이라 중심이 안 밀린다"
   고 적었지만 **밀렸다** — ◆·●·○ 가 전부 제 날짜보다 0.53일(7px) 왼쪽에 서
   있었다(실측). 저장은 delta 라 값은 안 틀렸고 **위치와 탭 영역만** 틀렸다. */
.track [data-drag]{cursor:grab;touch-action:none;padding:3px 7px;margin:-3px 0}
/* 기간 띠는 **점이 아니라 띠**다 — 폭이 기간 비율이라 트랙을 거의 덮을 수 있고
   높이는 10px 다. 마커의 `touch-action:none` 을 그대로 물려받으면 그 줄에
   손가락이 닿는 순간 **세로 페이지 스크롤이 죽는다**(독립 리뷰 I2). 이 규칙은
   #141 의 주석 사고로 파서가 버려 와 여태 실효된 적이 없고 이 판에서 처음
   걸리므로, 걸리기 전에 좁힌다: 끄는 방향은 가로뿐이니 세로는 브라우저 몫. */
.track .msbar[data-drag]{padding:0;margin:0;height:10px;top:7px;
  touch-action:pan-y}
.track [data-drag].dragging{cursor:grabbing;opacity:.85}
.dragtip{position:fixed;transform:translateX(-50%);pointer-events:none;
  background:var(--accent);color:var(--accent-ink);font-size:.68rem;
  padding:2px 7px;border-radius:4px;white-space:nowrap;z-index:99;
  box-shadow:0 2px 6px rgba(0,0,0,.25)}
/* 외부 일정(gcal, google 플러그인의 roadmap-cal 조각) — 관제소 마커(◆●○)와 색·모양을 갈라
   "남의 일정"으로 읽히게 */
.lane .cal{top:14px;color:var(--ok)}
.lane .caln{position:absolute;top:2px;transform:translateX(-50%);
  font-size:.66rem;color:var(--muted)}
</style>"""


def _bar_days(s_str, due_str, start, end):
    """마일스톤 막대의 (왼쪽 일, 오른쪽 일) — 창을 걸치면 경계로 clamp(리뷰
    Minor: 끝점이 창 밖이라고 막대를 통째로 지우면 긴 일정이 안 보인다).
    파싱 실패·역순·창과 겹침 없음은 None."""
    try:
        s = datetime.date.fromisoformat((s_str or "").strip())
        d = datetime.date.fromisoformat((due_str or "").strip())
    except (ValueError, AttributeError):
        return None
    if not (s < d and d >= start and s < end):
        return None
    days = (end - start).days
    return max((s - start).days, 0), min((d - start).days, days)


def _bar_pcts(s_str, due_str, start, end):
    """막대의 (left%, right%) — `_bar_days` 의 % 표현."""
    span = _bar_days(s_str, due_str, start, end)
    if span is None:
        return None
    days = (end - start).days
    return span[0] * 100.0 / days, span[1] * 100.0 / days


def _grid(start, end):
    """주 눈금 + 오늘선 — 레인 트랙과 외부 일정 트랙이 **같은 자**를 쓰게
    한 곳에서 낸다(두 벌이면 겹쳐 놓은 두 줄이 서로 어긋난다)."""
    days = (end - start).days
    # 주 눈금: w주 × 7일 × 100% / 전체 일수
    out = "".join(f'<i class="tick" style="left:{w * 700.0 / days:.2f}%"></i>'
                  for w in range(1, WEEKS))
    tod = pos_pct(tracker.today_str(), start, end)
    if tod is not None:
        out += f'<i class="todayline" style="left:{tod:.2f}%"></i>'
    return out


def _wrap(inner, start, end, token=""):
    """트랙 상자. data-start·data-days 는 드래그 중 **목표 날짜 칩**용이고
    저장 계산엔 안 쓴다(저장 계약은 delta 일 하나 — spec). data-token 은
    fetch 가 실을 토큰."""
    return ('<div class="trackwrap"><div class="track"'
            f' data-start="{start.isoformat()}" data-days="{(end - start).days}"'
            f' data-token="{ui.esc(token)}">{inner}</div></div>')


def _scale_track(start, end):
    """주 날짜 눈금 한 줄 — 레인들과 **같은 자**를 쓴다(`_grid` 와 같은 이유).
    `.lane` 으로 감싸는 건 트랙 CSS 가 전부 `.lane .track` 하위 선택자라
    이 클래스가 없으면 position 이 안 걸리기 때문(google `roadmap_cal._cal_track` 과 같은 함정)."""
    days = (end - start).days
    wks = "".join(
        f'<span class="rwk" style="left:{(7 * k) * 100.0 / days:.2f}%">'
        f'{(start + datetime.timedelta(weeks=k)):%-m/%-d}</span>'
        for k in range(WEEKS))
    return ('<div class="lane"><div class="trackwrap">'
            f'<div class="track rscale" data-days="{days}">{wks}</div>'
            '</div></div>')


def _drag(url, field, day, key, move, mid="", grow=""):
    """끌 수 있는 마커의 공통 속성. data-move 는 **같이 움직일 key 목록** —
    막대를 끌면 due 도 밀리므로 ◆·라벨이 따라가야 화면이 거짓말을 안 한다.
    data-grow 는 **오른쪽 끝이 이 마커에 묶인 막대**의 key — ◆(마감)를 끄는
    동안 막대가 안 따라오면 "막대는 그대로인데 마감만 움직인다"가 된다."""
    return (f' data-drag="1" data-url="{ui.addr(ui.esc(url))}" data-field="{field}"'
            f' data-day="{day}" data-key="{key}" data-move="{move}"'
            + (f' data-mid="{mid}"' if mid else "")
            + (f' data-grow="{grow}"' if grow else ""))


def _track(ms, issues, start, end, ms_left=None, token="", pkey="",
           known=frozenset()):
    """한 레인의 시간축 — 주 눈금·오늘선·마일스톤(막대/◆)·약속(●)·마감(○).
    None 위치(창 밖·파싱 실패)는 그 마커만 생략한다(막대는 clamp — _bar_days).
    ms_left 는 {마일스톤 id: 잔여(미완료 연결 이슈) 수}(이슈 #36) — 마커
    title 에만 실린다(라벨 줄은 좁아서 알약이 겹친다).

    pkey 가 있을 때만 마일스톤이 끌린다 — 마일스톤 저장 경로가
    `/projects/<key>/milestone/date` 라 프로젝트 없이는 주소가 없다."""
    ms_left = ms_left or {}
    days = (end - start).days
    out = _grid(start, end)
    for m in ms:
        due = day_index(m["due"], start, end)
        span = _bar_days(m["start"], m["due"], start, end)
        murl = f'/projects/{urllib.parse.quote(pkey)}/milestone/date'
        dkey, skey = f'msdue{m["id"]}', f'msspan{m["id"]}'
        if span is not None:
            drag = (_drag(murl, "span", span[0], skey, f"{skey} {dkey}",
                          m["id"]) if pkey else "")
            out += (f'<i class="msbar"{drag} style="left:'
                    f'{span[0] * 100.0 / days:.2f}%;'
                    f'width:{(span[1] - span[0]) * 100.0 / days:.2f}%"></i>')
        if due is not None:
            n = ms_left.get(m["id"])
            t = (f'{ui.esc(m["label"])} {ui.esc(m["due"])}'
                 + (f' · 잔여 {n}건' if n is not None else ""))
            drag = (_drag(murl, "due", due, dkey, dkey, m["id"],
                          skey if span is not None else "")
                    if pkey else "")
            out += (f'<b class="ms"{drag} style="left:{due * 100.0 / days:.2f}%"'
                    f' title="{t}">◆</b>'
                    f'<span class="mslabel" data-key="{dkey}" data-day="{due}"'
                    f' style="left:{due * 100.0 / days:.2f}%">'
                    f'{ui.link_refs(ui.esc(m["label"]), known)}</span>')
    for r in issues:
        if r["state"] == "done":
            continue
        iurl = f'/issues/{r["id"]}/date'
        for field, cls, glyph, word in (("promised", "pm", "●", "약속"),
                                        ("due", "du", "○", "마감")):
            day = day_index(r[field] or "", start, end)
            if day is None:
                continue
            key = f'{field}{r["id"]}'
            out += (f'<b class="{cls}"{_drag(iurl, field, day, key, key)}'
                    f' style="left:{day * 100.0 / days:.2f}%" title="{word} '
                    f'#{r["id"]} {ui.esc(r["title"])}">{glyph}</b>')
    return _wrap(out, start, end, token)


def _next_line(nxt):
    # 아이콘(→)이 이미 화살표라 문구는 "다음"만 — "→ 다음→" 중복 회피
    if nxt is None:
        return (f'<p class="nextline">{ui.icon("arrow_right_alt")} '
                '다음 (없음)</p>')
    # `?back=/roadmap` — 상세에서 [다음으로]·저장을 누르면 여기로 돌아온다
    # (이슈 #36 소소). 없으면 /issues 로 떨어져, 방금 본 타임라인이 어떻게
    # 바뀌었는지 확인할 자리를 잃는다.
    return (f'<p class="nextline">{ui.icon("arrow_right_alt")} 다음 '
            f'<a href="{ui.base()}/issues/{nxt["id"]}?back=/roadmap">#{nxt["id"]} '
            f'{ui.esc(nxt["title"])}</a></p>')


def _lane(lane, start, end, token="", known=frozenset()):
    p, nm = lane["proj"], lane["next_ms"]
    left = lane.get("ms_left") or {}
    pills = ui.pill("idle", f'미완 {lane["open_n"]}건')
    if nm:
        pills += f' {projects._dday_pill(nm["due"])}'
    head = ('<div class="card-head"><span class="card-title">'
            f'<a href="{ui.base()}/projects/{ui.esc(p["key"])}">{ui.esc(p["name"])}</a>'
            f'</span><span>{pills}</span></div>')
    sub = ""
    if nm:
        # 다음 일정의 **잔여 n건**(이슈 #36) — 레인 총계(미완 n건)는 프로젝트
        # 전체라 "이 일정까지 뭐가 남았나"를 못 말한다. **연결이 하나도 없는**
        # 마일스톤에만 안 붙인다: 다 끝낸 일정은 "잔여 0건"으로 보여야 한다
        # (spec 결정 5 — 두 상태를 같은 빈 자리로 그리면 화면이 거짓말한다).
        n = left.get(nm["id"])
        sub = (f'<p class="meta">다음 일정 ◆ '
               f'{ui.link_refs(ui.esc(nm["label"]), known)} '
               f'{ui.esc(nm["due"])}'
               + (f' {ui.pill("idle", f"잔여 {n}건")}' if n is not None else "")
               + '</p>')
    return (f'<div class="card lane">{head}{sub}'
            f'{_track(lane["ms"], lane["rows"], start, end, left, token, p["key"], known)}'
            f'{_next_line(lane["next"])}</div>')


def _head_card(off, start, end):
    last = end - datetime.timedelta(days=1)
    # 확대 도구는 머리 카드 한 곳에만 둔다 — 배율은 :root 변수라 레인 전부에
    # 한 번에 걸리고, 가로 스크롤도 `data-zsync` 로 묶여 함께 움직인다(레인마다
    # 따로 확대되면 위아래 레인이 다른 주를 보여 비교가 통째로 거짓말이 된다).
    return ('<div class="card rmnav"><div class="card-head">'
            f'<a class="btn" href="{ui.base()}/roadmap?off={off - STEP}">◀</a>'
            f'<span class="card-title">{start:%m.%d} – {last:%m.%d}</span>'
            f'<a class="btn" href="{ui.base()}/roadmap?off={off + STEP}">▶</a>'
            '</div><div class="card-head">'
            # 맨 휠은 확대로 안 쓴다 — 레인 트랙이 이 화면 세로 면적의 거의
            # 전부라, 맨 휠 확대는 **페이지 세로 스크롤을 막는다**(독립 리뷰
            # C2: 카드 사이 여백으로 커서를 옮겨야만 내려가는 회귀였다).
            + ui.zoom_tools("roadmap", zvar="--rz", wrap=".lane .trackwrap",
                            zmin=1, zmax=8, zdef=1, sync=True, wheel="ctrl")
            # 터치엔 Ctrl+휠이 없다 — `.fine-only` 가 coarse 에서 숨긴다(이슈 #695 L).
            + '<span class="meta fine-only" style="flex:1;text-align:right">'
            '＋－, Ctrl+휠로 확대</span></div>'
            + _scale_track(start, end) + '</div>')


def render_page(off_raw="", token="", fresh=False):
    start, end = window(off_raw)
    try:
        conn = tracker.connect()
        try:
            lanes = []
            _today = tracker.today_str()      # 루프 밖에서 한 번
            for p in tracker.project_list(conn):
                if p["state"] != "active":
                    continue
                # 보관분은 레인에서 뺀다(이슈 #712 · 재리뷰 N2). 이 화면의
                # 다른 절(`unassigned_dated_issues`)은 이미 가리므로, 안
                # 가리면 **같은 화면의 두 레인이 같은 사실에 반대로 답한다**
                # — 더 나쁜 것은 프로젝트 레인의 「다음 할 일」이 사람이 다음
                # 달까지 치운 이슈를 지목하는 것이다.
                # `issues_of_project` 자체는 안 건드린다 — 호출자가 셋이고
                # (여기·프로젝트 상세·세션 프롬프트의 형제 목록) 각각 다른
                # 판단이 필요하다. 여기서 한 줄로 거르는 것이 최소 수리다.
                rows = [r for r in tracker.issues_of_project(conn, p["id"])
                        if not ((r["archived_until"] or "") > _today)]
                # 마일스톤은 레인당 **한 번만** 읽는다 — 예전엔
                # projects._next_milestone 이 같은 조회를 한 번 더 했다
                # (이슈 #36 소소). 임박 일정 도출은 순수 함수로 뽑았다.
                ms = tracker.milestones(conn, p["id"])
                lanes.append({
                    "proj": p,
                    "rows": rows,
                    "open_n": sum(1 for r in rows if r["state"] != "done"),
                    "next": next_issue(rows),
                    "next_ms": projects.next_milestone_of(ms),
                    "ms": ms,
                    # 레인 목록과 **같은 기준**이어야 한다(3라운드 리뷰) —
                    # 목록만 거르면 한 카드가 「미완 1건 / 잔여 2건」이라고
                    # 두 말을 한다.
                    "ms_left": tracker.milestone_open_counts(
                        conn, p["id"], exclude_archived=True),
                })
            extra = tracker.unassigned_dated_issues(conn)
            # 일정 이름의 `#N` 을 잇는다(이슈 #715) — 확인은 화면 한 장에
            # 한 번이라 레인이 늘어도 쿼리는 그대로다.
            known = tracker.known_refs(
                conn, *[m["label"] or "" for l in lanes for m in l["ms"]])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("로드맵", ui.alert("조회 실패", str(e), ""),
                       active="/roadmap")
    # 레인 정렬 — 다음 마일스톤 due 오름차순, 없는 프로젝트는 뒤, 동순위 이름순
    lanes.sort(key=lambda l: (l["next_ms"] is None,
                              (l["next_ms"] or {}).get("due", ""),
                              l["proj"]["name"]))
    off = off_int(off_raw)
    body = _CSS + _head_card(off, start, end)
    # 외부 일정(이슈 #37)은 머리 밑 공용 시간자 한 줄이다 — google 플러그인이 조각 자리
    # `roadmap.calendar` 로 카드 자리를 낸다(판 G, `roadmap_cal.placeholder`). fresh 를 넘겨야
    # 카드의 '새로고침' 링크가 fragment 경로까지 캐시를 건너뛴다(독립 리뷰 I1).
    body += plugin_registry.render_fragments("roadmap.calendar", off=off, fresh=fresh)
    if lanes:
        body += "".join(_lane(l, start, end, token, known) for l in lanes)
    else:
        # 막힌 자리에서 갈 곳을 준다(#760 G3-13) — 레인은 진행 중 프로젝트가
        # 세우고, 프로젝트를 만드는 폼은 /projects 에 있다.
        body += (f'<div class="card">{ui.empty("진행 중 프로젝트가 없다")}'
                 '<p class="meta" style="text-align:center">'
                 f'<a href="{ui.base()}/projects">프로젝트 만들기</a></p></div>')
    if extra:
        body += ('<div class="card lane"><div class="card-head">'
                 '<span class="card-title">(프로젝트 없음)</span>'
                 f'{ui.pill("idle", f"{len(extra)}건")}</div>'
                 f'{_track([], extra, start, end, None, token)}'
                 f'{_next_line(next_issue(extra))}</div>')
    return ui.page("로드맵", body, active="/roadmap",
                   subtitle="프로젝트별 일정과 다음 할 일")
