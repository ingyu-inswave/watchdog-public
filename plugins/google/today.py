"""today — 오늘 화면(/). 관제소의 첫 화면이자 폰에서 가장 자주 여는 곳.

여기서 하는 일은 조립뿐이다: 이슈는 tracker, 일정·메일은 assist, 폼·행 렌더는
issues 것을 그대로 쓴다. 이슈(triage)는 로컬 SQLite 라 동기로 그리고, 일정·메일은
fragment 가 채운다 — 동기 수집 시절 이 화면은 실측 6.8초였고 IMAP 이 매달리면
TIMEOUT 까지 안 떴다(2026-08-14). 카드별 실패 격리는 fragment 단위로 그대로다.

루트(/)가 이 화면인 이유: 폰 홈 바로가기가 가리키는 곳이 가장 자주 여는 화면이어야
한다. 인프라 현황은 장애 때만 보므로 /infra 로 내렸다."""
import datetime as _dt
import os
import sqlite3
import time

import assist
import batch
import briefing_paths
import cache
import config
import issues
import merge_queue
import notify
import plugin_registry
import recent
import tracker
import ui


# 카드 틀은 `recent.card` 다(판 G — `/recent` 「지금 진행」 카드와 함께 핵심으로 올렸다).
_card = recent.card

# 이 화면의 신선도 주석(이슈 #2308 판단 1·2) — 예전엔 머리 부제였다. 지금은 빠른등록 뒤 첫 목록 절(「나를 기다리는 것」)
# 머리 오른쪽 꼬리다. 카드마다 제 수집 시각(「N분 전 수집」)은 그 카드 밑줄이 따로 말한다.
FRESH_NOTE = "신호는 즉시 · 세션·일정은 캐시"


# `notify_card`·`decisions_card` 는 이 판(이슈 #558)에서 없앴다 — 미확인 요구와
# 열린 결정은 이제 신호 띠의 한 칸과 「나를 기다리는 것」의 한 줄이다. 한 줄짜리
# 카드 두 장이 PC 에서 1150px 을 각각 차지하던 자리이고, 같은 사실을 카드·타일
# 두 곳에서 세면 갈리는 날 어느 쪽이 참인지 알 방법이 없다.

def briefing_card():
    """오늘치 브리핑 한 줄(이슈 #559 Task 3) — «개시»·«마감» 슬롯 중 실제로
    발행된 것만 링크로 낸다. **하나도 없으면 빈 문자열** — 빈 섹션은 오늘
    화면의 적이다(`waiting_card` 와 같은 규율).

    디스크에 있는 파일 존재 확인 몇 번뿐이다 — DB 를 안 연다. 이 화면의
    골격은 동기 SQLite 라 브리핑 한 줄 때문에 느린 조회를 끌어들이면 안
    된다(task-3-brief.md §3).

    실패 격리는 두 칸의 다른 카드와 같은 관용이다 — 이 칸이 예외를 던져도
    나머지 화면은 떠야 한다. 자리는 왼쪽 칸 위임 큐 아래다(`render_today_page`
    의 `left` 주석). 브리핑 발행은 이 카드와 무관한
    별도 배치 잡이라, 실패를 알릴 대상은 여기가 아니다."""
    try:
        day = tracker.today_str()
        found = [s for s in briefing_paths.SLOTS
                 if os.path.exists(briefing_paths.report_path(day, s))]
    except Exception:  # noqa: BLE001 — 브리핑 칸이 오늘 화면을 죽이면 안 된다
        return ""
    if not found:
        return ""
    links = " · ".join(
        f'<a href="{ui.base()}/briefing/{day}/{s}">'
        f'{ui.esc(briefing_paths.SLOT_LABEL.get(s, s))}</a>' for s in found)
    return _card(f'{ui.icon("description")} 브리핑',
                f'<p class="meta">{links}</p>', "")


# (triage() 키, 카드 제목) — tracker.triage() 의 4개 키·순서를 그대로 따른다.
_TRIAGE_SECTIONS = (
    ("urgent", f'{ui.icon("priority_high")} 긴급'),
    ("unblock", f'{ui.icon("lock_open")} 차단해제 — 아침에 일괄 소진'),
    ("dated", f'{ui.icon("event")} 시작일 도달'),
    ("today", f'{ui.icon("check_circle")} 오늘 다룰 이슈'),
)


def _triage_cards(token):
    """부류별 triage — 긴급/차단해제/시작일 도달/오늘 다룰 이슈 섹션 카드 + 나머지 대기
    한 줄. **DB 장애를 이 카드 안에서 끝낸다.**

    회의록 쪽만 격리하고 여기를 빼두면, 디스크가 차거나 권한이 틀어졌을 때
    /meetings 는 우아하게 접히는데 가장 자주 여는 `/` 는 캘린더·메일·빠른등록까지
    통째로 '오늘 화면 조회 실패' 한 장이 된다 — 같은 결함 클래스를 한 인스턴스에서만
    닫은 셈이었다(리뷰 2R Minor, 옛 `_todo_card`와 같은 관례).

    빈 섹션은 그리지 않는다 — 긴급이 비는 게 정상 상태라 섹션마다 empty 문구를
    채우면 소음이 된다(spec: '오늘 화면 카드 배치' 결정)."""
    try:
        conn = tracker.connect()
        try:
            sections = tracker.triage(conn)
            # 4섹션이 이미 담은 id 는 "나머지 대기" 카운트에서 뺀다 — 안 그러면
            # 오늘 마감/doing/today_on 인 행이 "✅ 오늘 다룰 이슈" 카드와 "나머지
            # 대기 N건"에 동시에 잡혀 숫자가 부풀려진다(리뷰 Important). 이름을
            # "나머지"로 바꾼 이유(이슈 #354) — `backlog_count` 가 이제
            # kind='normal' 만이 아니라 4섹션에 안 걸린 모든 open 이슈(예:
            # 시작일이 아직 안 된 dated 이슈)를 센다 — "일반"이라 부르면
            # 거짓말이 된다.
            claimed = [r["id"] for rows in sections.values() for r in rows]
            rest_open = tracker.backlog_count(conn, claimed)
            # 선행 대기 알약(이슈 #192) — 4섹션 전체를 한 번에 일괄 조회.
            # 이 조회만 실패해도 카드 전체(일정·메일과 무관)를 죽이지는
            # 않는다 — issues._files_block 류와 같은 격리 관용.
            try:
                blockers = tracker.open_blockers_map(conn, claimed)
            except sqlite3.Error:
                blockers = {}
            # 분류 칩 재료(이슈 #703) — render_issues_page 와 같은 일괄조회+
            # 격리 관용을 여기서도 반복한다. 안 하면 `/`(이 화면)와
            # `/issues` 가 **같은 이슈**를 다르게 그린다: owner='me' 행은
            # 열린 결정이 있어도 칩 사유가 "내가 함"으로 뭉개져 결정이
            # 숨고, 미판정 행은 제안된 선행이 있어도 판정 칸에 × 지우기
            # 칩이 안 뜬다(`/issues` 에서는 뜬다).
            try:
                decisions = tracker.open_decisions_map(conn, claimed)
            except sqlite3.Error:
                decisions = {}
            try:
                proposed = tracker.proposed_deps_map(conn, claimed)
            except sqlite3.Error:
                proposed = {}
            # 멈춤 일수(이슈 #710) — 판정 칸의 「안 함」 preselect 재료.
            # 위 셋과 같은 이유로 여기서도 반복한다: 안 하면 이 화면과
            # `/issues` 가 같은 이슈에 다른 갈래를 미리 찍는다.
            try:
                idle = tracker.idle_days_map(conn, claimed)
            except sqlite3.Error:
                idle = {}
            # 조각 표식 재료(이슈 #841 최종 리뷰 I-1) — 위 셋과 같은 이유로 여기서도 반복한다. 안 하면 이 화면은
            # 조각에 판정 칸을 그리고 `/issues` 는 「조정 #C 조각」 알약을 그린다.
            try:
                coord_of = tracker.coord_parent_map(conn, claimed)
            except sqlite3.Error:
                coord_of = {}
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("오늘 다룰 이슈를 읽지 못했다",
                        str(e) or e.__class__.__name__,
                        "일정·메일·빠른등록은 이 실패와 무관하다.")
    body = ""
    for key, title in _TRIAGE_SECTIONS:
        rows = sections.get(key) or []
        if rows:
            body += _card(title, issues.issue_rows(rows, token, "/today",
                                                   blockers=blockers,
                                                   decisions=decisions,
                                                   proposed=proposed,
                                                   idle=idle,
                                                   coord_of=coord_of),
                         "", len(rows))
    if rest_open:
        body += (f'<p class="meta">{ui.icon("inventory_2")} 나머지 대기 {rest_open}건 — '
                 f'<a href="{ui.base()}/issues?state=open">목록에서</a></p>')
    return body


def _delegation_card(token):
    """위임 큐 카드(이슈 #200) — 오늘 화면에서 클로드 소유 open 이슈가
    드러나는 **유일한** 자리(triage·backlog_count 는 owner='claude' 를
    이미 제외한다). 1순위를 라벨에 박은 반자동 다음 발사 버튼을 낸다.

    **진행 중·보류도 이 카드가 유일한 자리다**(접면 리뷰 Critical, 2026-08-27)
    — `claude_queue` 는 `state='open'` 만 세므로 세션이 잡아 `doing` 으로
    넘긴 순간, 또는 사람이 `hold` 로 돌린 순간 그 이슈는 오늘 화면 어디에도
    안 뜬다(세션이 죽으면 완전 실종). `claude_active_count` 로 그 개수만
    한 줄 알린다 — 목록은 `/issues?owner=claude` 로 미룬다(개수만 늘리는
    행을 오늘 화면에 그리면 이 카드가 위임 큐가 아니라 진행 현황판이 된다).

    실패 격리는 `waiting_card` 와 같은 관용이다 — **빈
    섹션 미렌더는 큐·제안·진행중·보류 넷이 전부 0 일 때만**(하나라도 0
    아니면 렌더)."""
    try:
        conn = tracker.connect()
        try:
            queue = tracker.claude_queue(conn)
            hints = tracker.hint_count(conn)
            active = tracker.claude_active_count(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("위임 큐를 읽지 못했다", str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    if not queue and not hints and not active:
        return ""
    body = ""
    if queue:
        top = queue[0]
        body += (f'<a class="row" href="{ui.base()}/issues/{top["id"]}">'
                 f'<div class="row-main"><div class="row-name">'
                 f'#{top["id"]} {ui.esc(top["title"])}</div></div></a>'
                 f'<form action="{ui.base()}/issues/{top["id"]}/session" method="post">'
                 + ui.hidden("token", token) + ui.hidden("notify", "1")
                 + '<div class="btns end"><button type="submit" class="btn sm"'
                 + ui.tip("이 이슈를 맡을 Claude 세션을 백그라운드로 띄운다")
                 + f'>{ui.icon("send")} 다음 발사 — #{top["id"]}</button></div></form>')
    if active:
        body += (f'<p class="meta">진행 중·보류 {active}건 — '
                 f'<a href="{ui.base()}/issues?owner=claude">전체 보기</a></p>')
    if hints:
        body += (f'<p class="meta">분류 제안 {hints}건 — '
                 f'<a href="{ui.base()}/issues?owner=none">미정 목록에서 확인</a></p>')
    body += f'<p class="meta"><a href="{ui.base()}/issues?owner=claude">전체 보기 →</a></p>'
    return _card(f'{ui.icon("send")} 위임 큐', body, "", len(queue))



# ── 신호 띠 + 나를 기다리는 것(이슈 #558) ──────────────────────────────────
# 첫 화면이 "관제소"인데 관제가 없었다 — 머지 큐·점검·슬롯이 전부 다른 화면에
# 있어서, 화면 스물셋 중 지금 어디를 봐야 하는지 말해 주는 자리가 없었다.
# 2026-09-14 실측: PC 1440px 에서 카드 폭 1150px 안에 한 줄짜리 문장이 아홉 장,
# 폰에선 세션 목록이 전체 2221px 중 1059px(48%)을 먹고 오늘 할 일은 y=1562 로
# 1.9 화면 아래였다.
#
# **이 띠는 화면 목록이 아니라 신호 목록이다.** ESQD-141 이 금지한 것은 같은
# 화면들을 두 곳에 나열해 순서가 갈리는 것이고, 그 계약은 `console.screen_tiles`
# 가 `ui.NAV` 를 순회하는 것으로 지킨다. 여기 여섯 칸은 "지금 볼 이유가 있는 값"
# 여섯이라 화면이 늘어도 늘지 않는다 — 일곱 번째를 달고 싶어지면 그건 타일이
# 아니라 카드다.
#
# 값의 비용이 갈린다. 결정·할일·머지는 로컬 SQLite 라 그 자리에서 세고, 점검은
# 감시 데몬이 30초마다 쓰는 `snapshot.json` 한 파일이라 읽는 데 돈이 안 든다.
# 세션(ssh 0.5초)·일정(gcal)만 캐시에서 오고, 캐시가 비면 그 칸만 `…` 로 둔 채
# `/fragment/dash-tiles` 가 띠를 통째로 바꿔 낀다 — 골격 11ms 를 지키는 값이다.

# 낡은 값은 "정상"이 아니라 "모름"이다 — 낡은 초록은 이 띠가 고치려는 고장
# ('초록인데 안 돌았다')을 새로 만든다.
#
# **문턱은 감시 주기에서 나온다: 핵심 `systemd/watchdog.timer.in` 의 `OnUnitActiveSec=5min`.**
# CLAUDE.md 의 "snapshot.json, 30초 자동 갱신"은 **화면** 새로고침 주기지 스냅샷
# 쓰는 주기가 아니다 — 그 줄을 믿고 150초로 잡았다가 첫 렌더에서 age 157초가
# 나와 멀쩡한 점검이 '모름'으로 떨어졌다(2026-09-14 실측).
# **console 과 같은 값을 읽는다**(리뷰 I1). 따로 적었더니 601~720초 창에서
# `/infra` 는 "낡음" 배너를 세우는데 이 타일만 초록이었다 — 같은 파일 하나를
# 보는 두 화면이 다른 진실을 말하는 꼴이고, 이 판이 내건 계약을 스스로 깬다.
_SNAP_CYCLE_SEC = config.WATCH_PERIOD_SEC
_SNAP_STALE_SEC = config.SNAPSHOT_STALE_SEC
# 관제 카드에 남기는 「돌고 있음」 행 수. 나머지는 수로만 말하고 /live 로 보낸다.
_LIVE_ROWS_MAX = 3
# 「최근 끝남」은 수만 내므로 세다가 멈출 자리. 닿으면 `+` 를 붙인다.
_DONE_COUNT_MAX = 50
# 띠를 다시 받아 오는 경로. 골격은 `data-frag` 로, fragment 응답은 남은 차가운
# 칸이 있을 때 `data-refetch` 로 같은 곳을 가리킨다.
_DASH_FRAG = "/fragment/dash-tiles"
_WAIT_FRAG = "/fragment/today-waiting"
# 재조회 라운드 상한. FRAG_JS 는 4/8/16/32초로 네 번까지 도는데, 셋이면 28초라
# gcal 한 번에 넉넉하다. **서버가 라운드를 세는 이유**(재리뷰 Imp 2·4): ① 다음
# 라운드가 없는 응답은 모르는 칸을 `확인 중` 이 아니라 `못 물어봄` 이라고 말해야
# 한다(아무도 안 물어보는데 알아보는 척하면 C1 이 세션 칸에서 고친 거짓말이 일정
# 칸에 그대로 남는다) ② 재조회 라운드는 세션을 **다시 묻지 않는다** — 백오프
# 간격(4·8·16초)이 음수 캐시 창(2초) 밖이라 매 라운드가 새 ssh 가 되고,
# 그러면 미스 합치기로 아낀 비용을 네 배로 되갚는다.
_REFETCH_MAX = 3
# 재조회 라운드가 세션을 훔쳐볼 때의 **표시용 지평**(3차 리뷰 C1). 백오프가
# 4+8+16 = 28초라 그보다 넉넉해야, 0라운드가 성공한 값이 마지막 라운드까지
# 살아 있다. 좁으면 "성공했는데 못 물어봄" 이라는 거짓 종착 화면이 된다.
# FRAG_JS 의 백오프 총합(4+8+16). 지평은 이보다 넓어야 0라운드가 얻은 값이
# 마지막 라운드까지 산다 — 리터럴을 테스트에 박지 않으려고 여기 둔다.
_BACKOFF_TOTAL_SEC = sum(4 * 2 ** n for n in range(_REFETCH_MAX))
DASH_AGENTS_MAX_AGE = 120
# 세션 칸이 받는 상태. **모르는 값은 비관 쪽으로 접는다** — 이 판의 결함이
# 전부 '어느 낱말이 뜨나'였고, 조용히 낙관으로 떨어지면 또 못 잡는다.
_SESSION_STATES = ("known", "failed", "unasked")


def _age_label(age):
    """초 → '방금/N분 전/N시간 전'. `ui.collected` 와 같은 눈금인데 저쪽은
    새로고침 링크까지 달린 한 문단이라, 타일 부제처럼 낱말만 필요한 자리는
    이걸 쓴다."""
    if age is None:
        return ""
    if age < 60:
        return "방금"
    if age < 3600:
        return f"{age // 60}분 전"
    return f"{age // 3600}시간 전"


def _tile(href, label, value, sub="", kind="", tip=""):
    """신호 한 칸. `label`·`sub` 는 호출자가 지은 HTML(아이콘·링크)이고
    `value` 만 여기서 esc 한다.

    **색은 혼자 오지 않는다** — `kind` 는 숫자 색만 바꾸고 판정은 `sub` 의
    낱말이 말한다(ui.py 머리말의 원칙: 색만으로 상태를 말하지 않는다). 색약·
    흑백 인쇄·다크모드에서 색이 죽어도 부제가 남는다."""
    v_cls = f"v {kind}" if kind else "v"
    s = f'<div class="s">{sub}</div>' if sub else ""
    # 부제는 한 줄로 잘린다(CSS) — 잘린 뒤에도 읽을 수 있게 긴 사연은 tip 으로.
    return (f'<a class="tile" href="{ui.addr(ui.esc(href))}"{ui.tip(tip) if tip else ""}>'
            f'<div class="k">{label}</div>'
            f'<div class="{v_cls}">{ui.esc(str(value))}</div>{s}</a>')


# 모양이 어긋난 점검 항목이 서는 자리 — 이름은 `?` 이고 판정은 실패다.
_MALFORMED_CHECK = {"name": "?", "ok": False, "severity": "",
                    "detail": "모양이 어긋난 항목 — 스냅샷에서 읽지 못했다"}


def _check_items(snap):
    """스냅샷의 점검 목록. 띠의 점검 칸과 점검 카드가 **이 함수를 같이 쓴다**.

    `snapshot.json` 은 다른 프로세스(`watch.py`)가 쓰는 파일이라 모양을 보장받지
    못한다. `checks` 가 목록이 아니면 빈 목록이다 — 점검 칸은 `모름` 이고 카드는
    안 그린다(스냅샷이 없는 날과 같은 모양이다).

    dict 가 아닌 항목은 **빼지도, 통과로 치지도 않고** 이름 `?` 의 실패로 바꾼다.
    빼면 남은 정상 항목이 초록을 세우고, 통과로 치면 읽지 못한 것을 정상이라
    말한다. 실패로 두면 무언가 수집됐는데 읽을 수 없다는 사실이 화면에 남는다."""
    items = snap.get("checks") if isinstance(snap, dict) else None
    if not isinstance(items, list):
        return []
    return [c if isinstance(c, dict) else _MALFORMED_CHECK for c in items]


def snapshot_checks(snap):
    """(통과 수, 전체 수, 실패 이름들, 나이 초) — 감시 스냅샷 판정.

    **순수 함수다.** 파일을 읽는 것은 console 쪽(`_load_snapshot`)이고 여기는
    판정만 한다 — checks.py 가 '수집과 판정을 가른다'로 서 있는 것과 같은 층
    나눔이라, 변이를 넣으면 테스트가 빨개진다(핸들러 안에 두면 아무도 못 잰다).

    나이를 함께 내는 게 계약이다. 스냅샷이 멈춘 줄 모르고 마지막 초록을 그리면
    감시가 죽은 바로 그때 화면이 가장 안심시킨다.

    `ts` 가 무한대여도 나이는 None(낡음)이다. `json.load` 는 `Infinity` 와
    `1e400` 을 inf 로 읽고, `int(inf)` 는 OverflowError 라 이걸 안 접으면 `/` 가
    통째로 '오늘 화면 조회 실패' 한 장이 된다(#568)."""
    checks = _check_items(snap)
    try:
        age = int(time.time() - float((snap or {})["ts"]))
    except (KeyError, TypeError, ValueError, OverflowError):
        age = None
    if age is not None and age < 0:
        age = None          # 시계 역행은 낡은 것으로 친다(cache.load 와 같은 판정)
    bad = [str(c.get("name") or "?") for c in checks if not c.get("ok")]
    return len(checks) - len(bad), len(checks), bad, age


def _snap_stale(age):
    """낡음 판정 하나 — 띠의 점검 칸과 점검 카드, 슬롯 카드가 **이 함수를 같이
    쓴다**(보강 리뷰 I1). 문턱과 같은 나이는 싱싱하고(`>`), 나이를 모르면 낡았다.

    카드마다 비교를 따로 적으면 한 곳만 `>=` 로 갈리는 날, 문턱의 1초 동안 같은
    화면이 두 말을 한다."""
    return age is None or age > _SNAP_STALE_SEC


def _snap_age(snap):
    """스냅샷 나이(초) 또는 None. 점검이 없는 카드(슬롯)도 `snapshot_checks` 로
    잰다 — 나이를 따로 셈하면 깨진 `ts` 와 시계 역행 판정이 두 벌이 된다."""
    return snapshot_checks(
        {"ts": snap.get("ts") if isinstance(snap, dict) else None})[3]


def _stale_line(age):
    """낡은 스냅샷 위에 서는 한 줄. 점검 카드와 슬롯 카드가 같은 문장을 쓴다 —
    같은 파일을 보는 두 카드의 말이 갈리면 어느 쪽이 참인지 알 방법이 없다."""
    when = _age_label(age)
    return (f'<p class="meta">{ui.icon("warning")} 낡음 — '
            + (f"{ui.esc(when)} 수집 · " if when else "")
            + '아래는 지금 상태가 아니다.</p>')


def _tile_checks(snap):
    ok_n, total, bad, age = snapshot_checks(snap)
    label = f'{ui.icon("monitoring")} 점검'
    when = _age_label(age)
    tip = f"감시 스냅샷 {when} 수집 · 주기 5분" if when else "감시 스냅샷 없음"
    if not total or _snap_stale(age):
        return _tile("/infra", label, "—",
                     f"모름 · {ui.esc(when)}" if when else "모름",
                     tip=tip)
    if bad:
        return _tile("/infra", label, f"{ok_n}/{total}",
                     ui.esc(" · ".join(bad[:2])) + " 실패", "bad", tip=tip)
    return _tile("/infra", label, f"{ok_n}/{total}", "모두 정상", "ok", tip=tip)


def _tile_sessions(agents, state="unasked", age=None, pending=True, wait=None):
    """세션 칸. agents=None 은 '못 물어봤다'이지 '없다'가 아니다 — 0 으로
    그리면 돌고 있는 세션을 화면이 없다고 말한다(리뷰 I2 계약).

    모르는 데에는 **세 종류**가 있다. bool 로 둘만 가르던 것이 3차 리뷰 C1 의
    뿌리였다:

    - `unasked` — 아직 안 물어봤다(골격의 캐시 미적중). 곧 fragment 가 채우니
      `확인 중` 이 참이다.
    - `failed` — 물어봤는데 실패했다(ssh 죽음). 아무도 다시 안 물어보므로
      `못 물어봄` 이라야 한다. 이 판정은 재조회 라운드로 **실려 나른다** —
      음수 캐시가 2초짜리라 4초 뒤 라운드에서 저절로 "확인 중"으로 되살아난다.
    - `known` — 물어봤고 성공했다. 값이 있으면 그린다.

    셋을 둘로 접으면 "성공했는데 못 물어봄"이라는 거짓이 생긴다(실측: 재조회
    2라운드는 응답 +12초라 8초 지평 밖이었다).

    **네 사실을 다 받는다**(4차 리뷰). 이 칸은 «물어봤나·성공했나·얼마나
    낡았나·뒤에 더 오나» 넷을 낱말 하나로 말하는데, 앞선 판들은 그중 둘을
    함수에 넣지도 않고 낱말만 갈아 끼워서 매번 새 갈래를 열었다.

    - **실패는 캐시를 이긴다.** `live_agents` 의 실패 갈래는 `err` 만 심고
      `rows` 는 안 지우므로, 실패 직전의 캐시가 반드시 남아 있다. 그걸 그리면
      옵저버가 눈이 먼 사실이 화면에서 사라지고, 같은 화면의 「나를 기다리는
      것」 카드와 정면으로 모순한다(카드는 "못 물어봤다"고 말한다).
    - **`pending` 은 뒤에 더 오는가다.** 옆 칸 `_tile_cal` 이 이미 받는 값이다.
      안 받으면 종착 라운드에서 `확인 중` 이 영구히 굳는다 — 발사·종료·인계가
      `invalidate_agents()` 를 부르면 걷는 도중에도 걸린다.
    - **나이는 tip 으로 실토한다.** 120초 지평을 쓰기로 했으면 100초 된 수를
      지금 수처럼 그리면 안 된다(`_tile_checks` 와 같은 계약).

    「내 차례」 수 `wait` 는 부르는 쪽이 `recent.live_partition` 으로 센 wait 묶음
    수다(이슈 #1032) — 「나를 기다리는 것」 카드와 같은 판정이다. agents `state` 로
    세지 않는다: 질문 카드가 열려도 state 는 working 으로 남는다(spec 1.3). 판정을
    못 했으면 None 이고, 그때는 「내 차례」를 0 이라 말하지 않고 `못 셈` 이라 한다."""
    label = f'{ui.icon("play_circle")} 세션'
    # 정규화된 값과 진짜 실패는 **다른 문구**를 쓴다. 오타로 접힌 경우 관제
    # 카드는 세션을 정상으로 그리므로, 여기서 "조회가 실패했다"고 단언하면 한
    # 화면 안에서 또 모순한다 — 이 판이 고쳐 온 바로 그 모양이다(5차 Minor).
    coerced = state not in _SESSION_STATES
    if coerced:
        state = "failed"
    if state == "failed":
        return _tile("/live", label, "—", "못 물어봄",
                     tip=("세션 상태를 못 받았다" if coerced else
                          "세션 조회가 실패했다 — 아래 관제 카드가 사유를 낸다"))
    if agents is None:
        return (_tile("/live", label, "…", "확인 중") if pending
                else _tile("/live", label, "—", "못 물어봄",
                           tip="세션 상태를 못 받았다"))
    live = [a for a in agents.values()
            if a.get("state") in ("blocked", "working")]
    tip = (f"{_age_label(age)} 수집" if age is not None else "")
    if wait is None and live:
        return _tile("/live", label, len(live), "내 차례 못 셈", "",
                     tip=" · ".join(t for t in (tip, "세션 묶음 판정이 실패했다") if t))
    if wait:
        return _tile("/live", label, len(live),
                     f"내 차례 {wait}건", "warn", tip=tip)
    return _tile("/live", label, len(live),
                 "도는 중" if live else "없다", "ok" if live else "", tip=tip)


def _tile_cal(cal, today=None, pending=True):
    """일정 칸 — **오늘분만** 센다. 캐시는 오늘·내일·모레 사흘을 들고 있어서
    그대로 세면 '오늘 회의 몇 건'에 모레 것이 섞인다.

    `pending` 은 이 응답 뒤에 재조회가 더 오는가다. 안 오는데 `확인 중` 을
    띄우면 gcal 이 죽은 날 이 칸이 영원히 알아보는 척한다 — C1 이 세션 칸에서
    고친 바로 그 거짓말이다(재리뷰 Imp 4)."""
    label = f'{ui.icon("event")} 일정'
    if cal is None:
        return (_tile("/calendar", label, "…", "확인 중") if pending
                else _tile("/calendar", label, "—", "못 물어봄"))
    rows, age = cal
    key = (today or _dt.date.today()).isoformat()
    n = sum(1 for r in rows if (r.get("when") or "")[:10] == key)
    return _tile("/calendar", label, n,
                 "오늘 일정" if n else "오늘은 없다", "")


def _tile_merge(waiting, halted, fails=0):
    """머지 칸 — 정지가 가장 앞이고, 그다음 다음 할 일의 머지 실패(이슈 #1327 결정 27·8, 이슈 수). 「대기 없다」는
    실패를 말하지 않아 「실패 N건」이 이긴다. 꼴은 「정지」와 같은 빨강이다."""
    label = f'{ui.icon("account_tree")} 머지'
    if waiting is None:
        return _tile("/merge", label, "—", "못 읽음")
    if halted:
        return _tile("/merge", label, waiting,
                     "정지 " + ui.esc(" · ".join(halted)), "bad")
    if fails:
        return _tile("/merge", label, waiting, f"실패 {int(fails)}건", "bad")
    if waiting:
        return _tile("/merge", label, waiting, "차례 기다림", "")
    return _tile("/merge", label, 0, "대기 없다", "ok")


def _count_my_turn(conn, agents):
    """세션 칸 「내 차례」 수 — 대기 카드와 **같은 판정**(`recent.live_partition`)의 wait 묶음 수
    (이슈 #1032). agents 를 아직 모르면 0(칸이 어차피 `확인 중`·`못 물어봄` 을 그린다). 판정만
    실패하면 None 을 돌려 칸 하나만 `못 셈` 으로 접는다 — 띠의 다른 칸까지 `못 읽음` 으로 끌고
    가지 않는다."""
    if not agents:
        return 0
    try:
        return len(recent.live_partition(conn, agents)[0])
    except Exception:  # noqa: BLE001 — 이 칸 하나만 접는다
        return None


def _count_merge_fails(conn):
    """머지 칸의 「실패 N건」 — 다음 할 일 카드의 「머지 실패 N」과 같은 함수(`next_action.merge_fail_issues`, 이슈 수).
    판정만 터지면 0 — 띠의 다른 칸까지 끌고 가지 않는다."""
    try:
        import next_action
        return next_action.merge_fail_issues(conn, _dt.datetime.now())
    except Exception:  # noqa: BLE001
        return 0


def _ask_rows_known():
    """다음 할 일 카드가 마지막으로 센 답 기다림 행 수(이슈 #1327 결정 27) — 모르면 None."""
    try:
        import next_view
        return next_view.last_ask_count()
    except Exception:  # noqa: BLE001
        return None


def dash_tiles(snap=None, agents=None, cal=None, conn=None, frag="",
               fragment=False, round_no=0, sessions="unasked",
               sessions_age=None):
    """신호 띠 — 결정·오늘 몫·점검·머지·세션·일정 여섯 칸.

    「오늘 몫」 칸은 오늘 화면 네 절(`tracker.triage`)의 이슈 수다. 이름이 「할 일」이던 것을 바꿨다(이슈 #2153) —
    「할 일」은 사람 몫 일곱 갈래를 모은 `/todos` 의 이름이고(GLOSSARY 「할 일 화면」), 이 칸이 그 합을 세면 결정·머지·
    세션 칸과 같은 행을 두 번 센다.

    DB 장애는 여기서 끝낸다(`_triage_cards` 와 같은 논거) — 가장 자주 여는 화면이라
    띠 하나가 전체를 죽이면 안 된다. 못 읽은 칸은 사라지지 않고 `—`·`못 읽음`
    으로 남는다: 칸이 통째로 빠지면 사람이 '그건 원래 없었나'로 읽는다.

    예외는 점검 칸 하나다. 현황 제공자(`PROVIDERS["infra"]`, home 플러그인)가 없는 콘솔에는 감시
    자체가 없어 그 칸이 영영 `모름` 으로 남는다. 그래서 `/infra` 가 점검 카드를 숨기는 것과 같은
    규칙으로 칸을 빼고 다섯 칸을 낸다(판 C 독립 확인 — 「개인 경로를 끄면 그 조각이 함께 사라진다」)."""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            decisions = tracker.pending_decision_total(c)   # 밀어 둔 결정은 뺀다(이슈 #1936)
            sections = tracker.triage(c)
            todo = sum(len(v) for v in sections.values())
            urgent = len(sections.get("urgent") or [])
            waiting, halted = recent.merge_signal(c)
            wait_n = _count_my_turn(c, agents)
            fails = _count_merge_fails(c)
        finally:
            if own:
                c.close()
    except Exception:  # noqa: BLE001 — 띠가 오늘 화면을 죽이면 안 된다
        decisions = todo = urgent = waiting = wait_n = None
        halted, fails = [], 0
    if decisions is None:
        t_dec = _tile("/decisions", f'{ui.icon("call_split")} 결정', "—", "못 읽음")
        t_todo = _tile("/issues", f'{ui.icon("check_circle")} 오늘 몫', "—", "못 읽음")
    else:
        # 다음 할 일 카드와 반대 말을 하지 않게(이슈 #1327 결정 27) — 「다 답했다」는 다음 할 일의 답 기다림까지 0으로
        # 안 때만이다. 결정은 0인데 세션 물음이 있거나 아직 모르면(불러오는 중·읽기 실패) 「열린 결정 없음」(중립)
        if decisions:
            t_dec = _tile("/decisions", f'{ui.icon("call_split")} 결정', decisions, "결정 답 기다림", "warn")
        elif _ask_rows_known() == 0:
            t_dec = _tile("/decisions", f'{ui.icon("call_split")} 결정', 0, "다 답했다", "ok")
        else:
            t_dec = _tile("/decisions", f'{ui.icon("call_split")} 결정', 0, "열린 결정 없음", "")
        t_todo = _tile("/issues", f'{ui.icon("check_circle")} 오늘 몫', todo,
                       f"긴급 {urgent}건" if urgent else
                       ("오늘 볼 이슈" if todo else "오늘 볼 이슈 없다"),
                       "bad" if urgent else "")
    # 골격은 `data-frag`(FRAG_JS 가 한 번 받아 바꿔 낀다).
    #
    # **fragment 응답은 종착점이면 안 된다**(리뷰 C1). 이 경로는 일정을 캐시에서
    # 훔쳐보기만 하는데(`peek_cal`), 3분 넘게 쉰 뒤의 첫 방문에서는 그 캐시가
    # 비어 있고 같은 순간 `/fragment/today-cal` 이 gcal 을 돌고 있다. 이쪽이 먼저
    # 끝나므로 응답이 다시 `…` 를 실어 오고, `data-refetch` 가 없으면 FRAG_JS 는
    # 거기서 멈춘다 — 사람이 새로고침을 한 번 더 눌러야 오늘 일정 수를 본다.
    # 그래서 남은 차가운 칸이 있으면 백오프(4/8/16/32초)에 태운다. 세션은 여기서
    # 이미 물어봤으므로(성공이든 실패든) 다시 받을 이유가 없다 — 일정만 본다.
    more = round_no < _REFETCH_MAX
    if frag:
        fr = f' data-frag="{ui.addr(ui.esc(frag))}"'
    elif fragment and cal is None and more:
        # 0라운드의 실패 판정을 다음 라운드로 실어 나른다(3차 리뷰 C1).
        carry = "&amp;s=0" if sessions == "failed" else ""
        fr = (f' data-refetch="{ui.addr(ui.esc(_DASH_FRAG))}?r={round_no + 1}'
              f'{carry}"')
    else:
        fr = ""
    # `확인 중` 이라 말해도 되는 것은 **뒤에 더 올 때뿐**이다. 세션 칸과 일정
    # 칸이 **같은 값을 쓴다**(4차 리뷰) — 한쪽만 받으면 다른 쪽이 종착에서 굳는다.
    # **fragment 가 아닌 호출은 언제나 pending 이다**(3차 리뷰 I1) — 아무도
    # 물어본 적 없는 값을 "못 물어봄" 이라 말하면 안 된다. 골격이 `cal is None`
    # 일 때 `frag` 를 다는 불변식에 기대면, 그 줄을 정리하는 커밋 한 번에
    # 화면이 조용히 거짓말을 시작한다.
    # **발사 술어에서 역산한다**(5차 리뷰 I1). 위 `elif` 가 실제로 재조회를 내는
    # 조건은 `fragment and cal is None and more` 인데, 종전 `pending` 은 거기서
    # `cal is None` 한 항이 빠져 있었다. 일정 칸은 `cal is None` 일 때만 pending
    # 을 보므로 그 자리에서 두 술어가 우연히 일치했고, **세션 칸만 어긋났다** —
    # 일정이 따뜻해져 루프가 끝난 뒤에도 세션 칸이 `확인 중` 으로 굳었다.
    # 그리고 "일정이 따뜻해졌다"가 이 루프의 **정상 종료 사유**라 흔한 경로다.
    pending = (not fragment) or (more and cal is None)
    t_chk = _tile_checks(snap) if plugin_registry.PROVIDERS.get("infra") is not None else ""
    return (f'<div class="tiles sig"{fr}>'
            + t_dec + t_todo + t_chk + _tile_merge(waiting, halted, fails)
            + _tile_sessions(agents, sessions, sessions_age, pending, wait_n)
            + _tile_cal(cal, pending=pending)
            + '</div>')


def tiles_row(snap, agents, agents_age, cal):
    """골격의 신호 띠 — 오늘 화면과 지금 머리(조각 자리 `now.tiles`, 결정 1214.2)가 같이 쓴다. 차가운 칸(세션·일정)이
    있으면 `data-frag` 로 `/fragment/dash-tiles` 가 띠를 통째로 바꿔 낀다 — 같은 높이의 `…` 칸이 자리표시다."""
    cold = _DASH_FRAG if (agents is None or cal is None) else ""
    return dash_tiles(snap, agents, cal, frag=cold,
                      sessions="known" if agents is not None else "unasked",
                      sessions_age=agents_age)


def peek_cal():
    """캐시에 든 일정만 준다 — **수집하지 않는다**(gcal 은 서브프로세스라 골격을
    막는다). `/fragment/today-cal` 과 **같은 키**를 본다: 따로 모으면 띠의 수와
    카드의 목록이 갈린다. 없으면 None 이고, 그 칸은 `…` 로 남았다가 fragment 가
    채운다."""
    return cache.load(assist.CAL3_FRAG)


def waiting_card(agents=None, conn=None, frag="", asked=False):
    """⚠ 나를 기다리는 것 — 결정·세션 내 차례·분류 제안·미확인 요구·머지 정지.

    첫 화면의 첫 물음은 "지금 나 없이는 못 가는 게 뭔가"다. 종전엔 그 답이
    카드 다섯 장에 흩어져 있었고(알림·결정 대기·위임 큐·관제 카드 첫 절), 그중
    셋은 한 줄짜리 카드라 PC 에서 1150px 을 한 문장이 차지했다.

    **전부 0이면 안 그린다** — 빈 섹션은 오늘 화면의 적이라는 기존 규율
    (`_delegation_card` 와 같은 판단). 아무도 나를 안 기다리는 것이
    정상 상태라, 그때마다 '없다' 한 줄을 그리면 이 카드가 소음이 된다."""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            dec = tracker.open_decision_counts(c, pending_only=True)   # 밀어 둔 결정은 뺀다 — 위 타일과 같은 수(이슈 #1936)
            unread = notify.unread_count(c, fold=True)   # 알림함이 접어 세는 줄 단위(이슈 #1321)
            _, halted = recent.merge_signal(c)
            blocked = recent.blocked_session_rows(c, agents)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("나를 기다리는 것을 읽지 못했다",
                        str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    # **물어봤는데 실패한 것은 '없다'가 아니다**(리뷰 I5). 「내 차례」는 이제
    # 여기밖에 없으므로, ssh 가 죽은 동안 이 카드가 조용히 사라지면 막힌 세션이
    # 첫 화면에서 통째로 증발한다. `_tile_sessions` 가 같은 계약을 이미 갖고
    # 있는데 한쪽에만 적용돼 있었다.
    unknown_sessions = agents is None and asked
    n = (len(dec) + len(blocked) + (1 if unread else 0)
         + (1 if halted else 0) + (1 if unknown_sessions else 0))
    # **`frag` 가 있으면 빈 카드라도 띄운다.** 「내 차례」 세션은 여기가 유일한
    # 자리인데(관제 카드에서 옮겨 왔다), 싼 값이 전부 0인 날 카드를 안 그리면
    # 나중에 채워 넣을 자리가 없어 막힌 세션이 화면에서 통째로 사라진다.
    # FRAG_JS 는 응답이 비면 이 카드를 지우므로, 진짜 아무것도 없으면 흔적도
    # 안 남는다.
    if not n:
        if not frag:
            return ""
        # 기다리는 게 하나도 없는 날엔 **자리만 남기고 안 보인다**. 카드를 그려
        # 두면 "확인 중…" 한 장이 떴다가 사라지는데, 아무도 나를 안 기다리는
        # 것이 정상 상태라 그 깜빡임이 매일 뜬다(빈 섹션은 오늘 화면의 적이다).
        # class 로 숨긴다 — 인라인 style 이면 FRAG_JS 의 실패 갈래가 className
        # 을 'alert' 로 갈아도 style 이 남아 오류 문구까지 안 보인다.
        return f'<div class="frag-stub" data-frag="{ui.addr(ui.esc(frag))}"></div>'
    rows = ""
    for bg, iid, title in blocked[:_LIVE_ROWS_MAX]:
        href = f"/issues/{iid}" if iid is not None else "/live"
        rows += (f'<a class="row" href="{ui.addr(ui.esc(href))}">'
                 f'<div class="row-main"><div class="row-name">'
                 f'{ui.icon("stop_circle")} '
                 + (f"#{iid} " if iid is not None else "")
                 + f'{ui.esc(title)}</div>'
                 f'<div class="row-detail">세션이 입력을 기다린다 · '
                 f'{ui.esc(bg)}</div></div></a>')
    if len(blocked) > _LIVE_ROWS_MAX:
        rows += (f'<p class="meta">그 밖에 {len(blocked) - _LIVE_ROWS_MAX}건 — '
                 f'<a href="{ui.base()}/live">관전에서</a></p>')
    if blocked:
        # 세션 줄 묶음 끝 — 단계·결정·카드는 세션 목록이 편다(이슈 #1024).
        rows += f'<p class="meta"><a href="{ui.base()}/sessions?view=rounds">세션 전체 →</a></p>'
    # 건수 많은 순 → 최근(큰 id) 순. 이슈 번호 오름차순은 "제일 오래 기다린
    # 것"처럼 보이지만 실제로는 이슈가 열린 순서일 뿐이라(결정이 달린 시각이
    # 아니다) 아무 뜻이 없다. 나이를 말하려면 결정 시각이 필요한데 그건 이
    # 판 밖이고, /decisions 가 이미 그 순서를 낸다.
    for iid, cnt in sorted(dec.items(),
                           key=lambda kv: (-kv[1], -kv[0]))[:_LIVE_ROWS_MAX]:
        rows += (f'<a class="row" href="{ui.base()}/issues/{int(iid)}">'
                 f'<div class="row-main"><div class="row-name">'
                 f'{ui.icon("call_split")} #{int(iid)} 결정 {int(cnt)}건</div>'
                 '</div></a>')
    if len(dec) > _LIVE_ROWS_MAX:
        rows += (f'<p class="meta">그 밖에 이슈 {len(dec) - _LIVE_ROWS_MAX}개 — '
                 f'<a href="{ui.base()}/decisions">결정에서</a></p>')
    tail = []
    if unknown_sessions:
        tail.append(f'<a href="{ui.base()}/live">세션을 못 물어봤다 — 「내 차례」가 빠져 '
                    '있다</a>')
    if halted:
        tail.append(f'<a href="{ui.base()}/merge">머지 큐 정지 — '
                    f'{ui.esc(" · ".join(halted))}</a>')
    # 분류 제안은 **위임 큐 카드가 낸다**(리뷰 I7) — 여기에도 적으면 첫 화면
    # 한 장에 같은 문장이 두 번 뜬다. 이 판이 카드 두 장을 지운 근거가 바로
    # "같은 사실을 두 곳에서 세지 않는다" 였으니, 그 규율을 여기서 깨면 안 된다.
    if unread:
        tail.append(f'<a href="{ui.base()}/notifications">미확인 요구 {unread}건</a>')
    if tail:
        rows += f'<p class="meta">{" · ".join(tail)}</p>'
    # 아이콘은 `hourglass_top` — `priority_high` 는 triage 의 「긴급」 절이 쓰는
    # 표식이라 같은 화면에서 둘이 같은 얼굴을 하면 안 된다(긴급한 내 일과, 나를
    # 기다리는 남의 일은 다른 것이다).
    # 머리 꼬리 「신호는 즉시 · 세션·일정은 캐시」는 화면 머리 부제에서 옮겨 왔다(이슈 #2308 — 빠른등록 뒤 첫 목록 절)
    return _card(f'{ui.icon("hourglass_top")} 나를 기다리는 것', rows,
                 "확인 중…", n if not frag else None, frag, tail=FRESH_NOTE)


_WEEKDAY = "월화수목금토일"


def day_label(iso, today):
    """일정 소제목 — 오늘/내일/모레는 이름으로, 그 밖은 날짜로. 어느 쪽이든
    `08-19(수)` 를 함께 낸다: '내일'만 있으면 사람이 머릿속에서 날짜를 다시
    세야 하고, 날짜만 있으면 그게 내일인지 한눈에 안 들어온다."""
    try:
        d = _dt.date.fromisoformat(iso)
    except ValueError:
        return ""
    n = (d - today).days
    name = {0: "오늘", 1: "내일", 2: "모레", -1: "어제"}.get(n, "")
    stamp = f"{d:%m-%d}({_WEEKDAY[d.weekday()]})"
    return f"{name} · {stamp}" if name else stamp


def group_by_day(rows, today):
    """[{when,…}] → [(소제목, [행])] 날짜 묶음(순수 함수, 원래 순서 유지).

    `when` 은 `2026-08-18 14:00 ~ 15:00` 또는 `2026-08-18 종일`(assist.
    parse_calendar 계약). 앞 10글자가 날짜가 아니면 소제목 없는 묶음으로
    떨어뜨린다 — 형식이 바뀌어도 일정이 화면에서 사라지지는 않게."""
    out = []
    for r in rows:
        key = (r.get("when") or "")[:10]
        label = day_label(key, today)
        if not out or out[-1][0] != label:
            out.append((label, []))
        out[-1][1].append(r)
    return out


def _time_of(when):
    """`2026-08-18 14:00 ~ 15:00` → `14:00 ~ 15:00`. 날짜가 소제목으로 올라가
    있으므로 행에서는 뺀다 — 안 빼면 같은 날짜가 행마다 반복된다."""
    s = (when or "").strip()
    if len(s) > 10 and s[4] == "-" and s[7] == "-":
        return s[11:].strip()
    return s


def _calendar_rows(rows, today=None):
    """날짜 소제목 + 행. 3일치를 한 카드에 담으면서 소제목을 안 두면 내일
    14시가 오늘 14시와 같은 얼굴로 서서, '한눈에 본다'가 거짓이 된다
    (이슈 #64 3항)."""
    today = today or _dt.date.today()
    out = ""
    for label, group in group_by_day(rows, today):
        if label:
            out += f'<p class="meta daysep">{ui.esc(label)}</p>'
        out += '<div class="rows">' + "".join(
            f'<div class="row"><div class="row-main">'
            f'<div class="row-name">{ui.esc(r["title"])}</div>'
            f'<div class="row-detail">{ui.esc(_time_of(r.get("when")))}'
            + (f' · {ui.esc(r["place"])}' if r.get("place") else "")
            + '</div></div></div>'
            for r in group) + '</div>'
    return out


def render_cal_fragment(fresh=False):
    """일정 fragment — **오늘·내일·모레**(이슈 #64 3항).

    창을 말할 때 "앞으로 3일"이라고 쓰지 마라 — 오늘+3 = 나흘로 읽힌다.
    실제 창은 `gcal list --days 3`(오늘 00:00 부터 3 달력일)이라 오늘·내일·
    모레까지고, `day_label` 이 이름을 주는 범위와 정확히 같다(독립 리뷰 I-2).

    예전엔 오늘분만 그렸다("3일치를 섞으면 '오늘 뭐 하나'에 답하지 못한다").
    날짜 소제목이 생기면서 그 근거가 사라졌고, 다가오는 일정을 보려고 /assist
    를 한 번 더 여는 쪽이 실사용 마찰이었다. 캐시 키는 /assist 와 **같은**
    `CAL3_FRAG` 다 — 두 화면이 한 번의 수집을 나눠 쓴다(호출 수가 늘지 않는다).
    예외는 console fragment 라우트가 접는다."""
    rows, age, err, refreshing = cache.cached(assist.CAL3_FRAG,
                                              assist.fetch_calendar,
                                              fresh)
    body = (_calendar_rows(rows) if rows
            else '<p class="meta">오늘·내일·모레 일정이 없다.</p>')
    return assist.frag_card(f'{ui.icon("event")} 일정 — 오늘·내일·모레',
                            len(rows), body, age, "/today", err,
                            "/fragment/today-cal" if refreshing else None)


def render_mail_fragment(fresh=False):
    """📬 메일 fragment — 오늘 화면에선 건수만. 제목까지 늘어놓으면 할 일이
    화면 밖으로 밀린다."""
    rows, age, err, refreshing = cache.cached(assist.MAIL_UNREAD_FRAG,
                                              assist.fetch_mail, fresh)
    body = ('<p class="meta">안 읽은 메일 '
            f'{len(rows)}건 — <a href="{ui.base()}/assist">비서에서 보기</a></p>'
            if rows else '<p class="meta">안 읽은 메일이 없다.</p>')
    return assist.frag_card(f'{ui.icon("inbox")} 메일', len(rows), body, age, "/today", err,
                            "/fragment/today-mail" if refreshing else None)


def render_sessions_fragment(agents, agents_error=""):
    """🛰 관제 상황판(스펙 2026-08-17 B) — ⏸ 내 차례 → ▶ 돌고 있음 → ✅ 최근
    끝남(24h). 절 순서는 _LIVE_RANK 철학(막힌 것이 먼저). 세 절 전부 비면 ""
    — FRAG_JS 의 빈 응답 계약이 자리 카드를 지워 오늘 화면 소음을 막는다.
    agents=None(조회 실패)은 alert — '표식 없음'과 '세션 없음'을 가르는 기존
    리뷰 I2 계약."""
    if agents is None:
        return ui.alert("세션 상태를 못 물어봤다", agents_error,
                        "표식이 없는 것이 '도는 세션 없음'이 아니다")
    try:
        conn = tracker.connect()
        try:
            # 행 재료는 `working_session_rows` 가 낸다 — `/recent` 「지금 진행」
            # 카드(이슈 #770)가 같은 함수를 부른다. **「내 차례」(blocked)는
            # 여기서 안 그린다** — 「나를 기다리는 것」 카드로 옮겼다(이슈 #558,
            # `blocked_session_rows`). 두 자리에서 따로 세면 갈리는 날 어느
            # 쪽이 참인지 알 방법이 없다.
            rows_w = []
            for s in recent.working_session_rows(conn, agents):
                iid = s["iid"]
                gen = f' · {s["gen"]}대째' if s["gen"] else ""
                link = (f'<a href="{ui.base()}/issues/{iid}">#{iid} {ui.esc(s["title"])}</a>'
                        if iid is not None else ui.esc(s["name"]))
                unread = " · " + recent.UNREAD_PILL if s.get("unread") else ""
                line = (f'<div class="row"><div class="row-main">'
                        f'<div class="row-name">{link}</div>'
                        f'<div class="row-detail">{ui.esc(s["bg"])}{gen}{unread}</div>'
                        f'</div></div>')
                rows_w.append(line)
            since = (_dt.datetime.now() - _dt.timedelta(hours=24)
                     ).strftime("%Y-%m-%dT%H:%M:%S")
            # **수만 센다** — 행은 /recent 몫이다(이슈 #558). 여덟 행이 폰에서
            # 600px 를 먹고 오늘 할 일을 화면 밖으로 밀던 자리다. 이벤트마다
            # 이슈를 다시 읽어 링크를 짓던 일도 통째로 사라진다(삭제된 이슈에
            # 링크를 안 거는 계약은 이제 /recent 가 갖는다 — test_recent.py).
            #
            # 상한을 8에서 올린 이유: 수를 낼 거면 8은 열두 건 끝난 날에
            # "8건"이라고 거짓말을 한다. 상한에 닿으면 `+` 로 잘렸음을 말한다.
            ev = tracker.events(conn, limit=_DONE_COUNT_MAX,
                                kinds=("close", "report"), since=since)
            # **이슈로 접어 센다**(리뷰 I3). 한 이슈가 리포트하고 닫히는 것이
            # 표준 경로라 이벤트를 그대로 세면 같은 이슈를 두 번 센다 — 실 DB
            # 실측으로 24시간 이벤트 32건이 서로 다른 이슈로는 18개였다(1.8배).
            # 행이 있던 시절엔 사람이 두 줄을 눈으로 알아챘지만, 수 하나만
            # 남으니 대조할 방법이 사라져 부풀린 값이 그대로 참이 된다.
            # 이슈 없는 세션은 bg 단위로 남긴다 — 접어 버리면 실종이 된다.
            # **이슈 없는 행은 접지 않는다**(재리뷰 Imp 3). 운영의 두 writer
            # (`tracker` 의 close·report)가 `bg_id` 를 빈 문자열로 넣어서,
            # `"bg:"+bg_id` 를 키로 쓰면 그 행들이 전부 같은 키가 되어 N 건이
            # 1 건으로 조용히 접힌다 — 첫 수리의 주석은 정반대를 주장했고,
            # 그걸 지킨다는 테스트는 운영이 만들지 않는 bg_id 로 재고 있었다.
            done_n = (len({e["issue_id"] for e in ev
                           if e["issue_id"] is not None})
                      + sum(1 for e in ev if e["issue_id"] is None))
            done_cut = len(ev) >= _DONE_COUNT_MAX
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 카드 하나만 접는다(오늘 화면 관례)
        return ui.alert("상황판을 읽지 못했다", str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    secs = ""
    # radar·pause_circle 은 MSR subset 에 없다(assets/msr-icons.txt 실측,
    # 이슈 #34) — monitoring·stop_circle 로 대체(구현 시점 2026-08-17 확인).
    #
    # 네 번째 열(`more`)은 그 절의 **전체 보기 링크**다(이슈 #477 4항). 「최근
    # 끝남」만 갖는다 — 여긴 24시간·8건 상한이라 라이브에서 실제로 절반이
    # 잘렸고("목록이 너무 짧다"), 그 전체는 `/recent` 가 기간 칩과 페이징으로
    # 낸다. 앞 두 절은 지금 도는 세션이라 잘릴 꼬리가 없다.
    if rows_w:
        secs += (f'<p class="meta">{ui.icon("play_circle")} 돌고 있음 '
                 f'{len(rows_w)}건</p>'
                 f'<div class="rows">{"".join(rows_w[:_LIVE_ROWS_MAX])}</div>')
        if len(rows_w) > _LIVE_ROWS_MAX:
            secs += (f'<p class="meta">그 밖에 '
                     f'{len(rows_w) - _LIVE_ROWS_MAX}건 — '
                     f'<a href="{ui.base()}/live">관전에서</a></p>')
    if done_n:
        more = "+" if done_cut else ""
        secs += (f'<p class="meta">{ui.icon("check_circle")} 최근 끝남 '
                 f'{done_n}{more}건 · '
                 f'<a href="{ui.base()}/recent">전체 보기 →</a></p>')
    if not secs:
        return ""
    return (f'<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.icon("monitoring")} 관제</span></div>{secs}</div>')


# ── 관제 칸 보강(이슈 #558 후속) ──────────────────────────────────────────
# 라이브 시안을 본 판정이 "뭔가 더 보여야 할 것 같다" 였다. PC 는 1180px 부터만
# 두 칸인데(.cols2) 오른쪽 «관제» 칸에 카드가 둘뿐이라 아래 삼분의 일이 비었다.
#
# **여섯 장 전부 관제소가 이미 들고 있는 값이다** — 새 수집기도 새 외부 연동도
# 없다. 값의 비용이 갈리는 것은 신호 띠와 같은 규율이다:
#   · 점검·슬롯 — console 이 `/infra` 와 함께 읽어 인자로 넣어 준 스냅샷 하나를
#     다시 본다. 추가 I/O 가 0이다.
#   · 배치·최근 처리·일별 처리 — 로컬 SQLite 라 그 자리에서 센다. 셋이 **연결
#     하나**를 나눠 쓴다(`render_today_page` 가 열어 넘긴다).
#   · push 대기 — 캐시가 비면 `git fetch origin`(상한 60초)을 타므로 동기로
#     그릴 수 없다. 유일하게 fragment 다.
#
# ESQD-141 은 그대로다: 카드를 늘리는 것과 첫 화면에 화면 목록을 다는 것은 다른
# 일이다. 카드마다 **제 주제의 상세 화면 하나**로만 나간다.

# 점검 실패를 읽는 낱말. 색만으로 상태를 말하지 않는다는 원칙(ui.py 머리말)에
# 더해, 스냅샷이 가진 severity 가 화면에서 증발하지 않게 **낱말로** 가른다.
_CHECK_FAIL_WORD = {"urgent": "긴급 실패", "high": "실패"}
# 「최근 처리」가 홈에 싣는 **이슈** 수(행이 아니다 — `recent.fold_by_issue`).
# 그 위는 `/recent` 몫이고, 거기서는 사건 하나가 한 행 그대로다.
_RECENT_ISSUES = 5
# 일별 처리 막대의 칸 수. `/recent` 의 기본 칩(7일)과 같은 창이라, 두 카드가
# 같은 기간을 말한다.
_BARS_DAYS = 7


def _snap_hosts(snap):
    """스냅샷의 머신 목록. 점검 카드 꼬리와 슬롯 카드가 **이 함수를 같이 쓴다**.

    `snapshot.json` 은 **다른 프로세스**(`watch.py`)가 쓰는 파일이라 이 화면이
    모양을 보장받지 못한다. 카드가 여기서 안 접으면 TypeError 가 인자 자리로
    올라가 `/` 가 통째로 '오늘 화면 조회 실패' 한 장이 된다 — `_load_snapshot`
    이 어떤 실패도 None 으로 접는 것과 같은 논거의 한 겹 아래다.

    `hosts` 가 목록이 아니면 빈 목록이다 — 두 카드는 머신이 없는 스냅샷처럼
    말이 없다(슬롯 카드는 안 그리고, 「없다」 도 말하지 않는다).

    dict 가 아닌 항목은 **빼지 않고** None 으로 둔다. `_check_items` 와 같은
    규칙이다 — 빼면 남은 머신이 멀쩡한 꼬리와 「구동 중인 슬롯이 없다」 를
    세운다. 두 카드는 None 을 `?` 머신의 「읽지 못함」 으로 그린다(`_UNREAD`)."""
    items = snap.get("hosts") if isinstance(snap, dict) else None
    if not isinstance(items, list):
        return []
    return [h if isinstance(h, dict) else None for h in items]


def _host_slots(h):
    """닿은 머신의 (읽은 슬롯들, 읽지 못한 것이 있나).

    `slots` 가 없으면 슬롯 0 이다(수집기가 싣지 않은 것은 없는 것). 있는데 목록이
    아니거나 dict 가 아닌 원소가 끼었으면 **읽지 못한 것이 있다** — 그 원소를
    빼고 남은 것으로 세면 `[1]` 이 「구동 중인 슬롯이 없다」 가 된다. 읽은 슬롯은
    그대로 세운다(`_check_items` 가 정상 항목을 남기는 것과 같다)."""
    if "slots" not in h:
        return [], False
    raw = h["slots"]
    if not isinstance(raw, list):
        return [], True
    slots = [s for s in raw if isinstance(s, dict)]
    return slots, len(slots) != len(raw)


# 머신 항목이나 슬롯 목록을 읽지 못했을 때의 낱말. 점검 카드 꼬리는 앞 것을,
# 슬롯 카드 행은 둘 다 쓴다 — 두 카드가 같은 머신을 같은 말로 부른다.
_UNREAD = "읽지 못함"
_UNREAD_DETAIL = "어떤 슬롯이 도는지 모른다"


def _unknown_rows(name, detail=_UNREAD_DETAIL):
    """슬롯을 확인하지 못한 머신의 한 줄 — 도달 불가와 읽지 못함이 같은 얼굴이다.
    둘 다 슬롯 0 이 아니라 모름이다(`slots_card` 머리말 I2)."""
    return ('<div class="rows"><div class="row">'
            f'<div class="row-main"><div class="row-name">{name}</div>'
            f'<div class="row-detail">{detail}</div>'
            f'</div>{ui.pill("idle", "확인 못 함")}</div></div>')


def checks_card(snap):
    """점검 낱낱 + 호스트 디스크 — 띠가 `4/5` 로 접어 둔 것을 이름·사유까지 편다.

    **수를 박지 않는다.** 점검은 지금 다섯인데(실측 2026-09-14: ntfy·wg_tunnel·
    edgesquare_dev·disk·backup_state) 그 수를 정하는 것은 `watch.py` 다 — 어딘가의
    산문이 여섯이라 적어 두었고, 그게 바로 수를 박으면 안 되는 이유다.

    낡음 판정은 `_tile_checks` 와 **같은 함수**다. 나이는 `snapshot_checks`,
    문턱은 `_snap_stale` 이다. 같은 파일을 보는 띠와 카드가 다른 말을 하면 이
    판이 내건 계약을 스스로 깬다(리뷰 I1 이 이미 한 번 고친 자리다). 낡으면 머리
    알약도 `모름` 이다 — 낡음 줄 옆에서 알약이 「5종 모두 정상」 이라 말하던 것을
    보강 리뷰 I1 이 잡았다.

    스냅샷이 없으면 **안 그린다** — 띠의 점검 칸이 이미 '모름'을 말한다."""
    checks = _check_items(snap)
    if not checks:
        return ""
    ok_n, total, bad, age = snapshot_checks(
        {"ts": (snap or {}).get("ts"), "checks": checks})
    stale = _snap_stale(age)
    # **정상은 접고 틀어진 것만 편다.** 다섯이 각각 이름·사유·배지를 단 행이면
    # 멀쩡한 날에도 285px 다(실측 2026-09-14) — 그 높이의 대부분이 "정상"이라는
    # 같은 말의 반복이다. 접는 것은 정상 쪽의 **사유**뿐이고 이름은 남긴다:
    # 어느 점검이 돌았는지를 잃으면 카드가 숫자만 남는다.
    #
    # **실패는 절대 안 접는다.** 판정을 알약 하나로 접어 두고 사유를 누름 뒤로
    # 숨기면, 그게 이 판이 내내 싸운 '조용한 실패' 를 카드 안에 새로 만드는
    # 일이다. `<details>` 를 안 쓰는 이유도 같다 — 눌러야 보이는 것은 폰에서
    # 안 보이는 것과 같다.
    rows = ""
    ok_names = []
    for c in checks:
        name = str(c.get("name") or "?")
        if c.get("ok"):
            ok_names.append(name)
            continue
        word = _CHECK_FAIL_WORD.get(str(c.get("severity") or ""), "실패")
        rows += (f'<div class="row bad"><div class="row-main">'
                 f'<div class="row-name">{ui.esc(name)}</div>'
                 f'<div class="row-detail">{ui.esc(str(c.get("detail") or ""))}'
                 f'</div></div>{ui.pill("bad", word)}</div>')
    if rows:
        rows = f'<div class="rows">{rows}</div>'
    if ok_names:
        # 낡았으면 슬롯 카드처럼 과거 기준으로 말한다 — 지금 정상이라는 말이 아니다.
        said = "마지막 수집엔 정상" if stale else "정상"
        rows += (f'<p class="meta">{ui.icon("check_circle")} {said} — '
                 + ui.esc(" · ".join(ok_names)) + "</p>")
    # 낡은 초록은 이 화면이 고치려는 고장('초록인데 안 돌았다')을 새로 만든다.
    head = _stale_line(age) if stale else ""
    tail = []
    for h in _snap_hosts(snap):
        if h is None:
            # 읽지 못한 머신을 빼면 남은 머신의 디스크 수치가 온전한 꼬리로 선다.
            tail.append(f"? {_UNREAD}")
            continue
        label = ui.esc(str(h.get("label") or "?"))
        if not h.get("reachable"):
            tail.append(f"{label} 도달 불가")
            continue
        pct = h.get("disk_pct")
        # None 이라고 항목을 빼면 점검은 빨갛게 말하는데 카드는 침묵한다
        # (home `infra_view.machine_cards` 와 같은 판단).
        tail.append(f"{label} 디스크 "
                    + ("?" if pct is None else f"{ui.esc(pct)}%"))
    tail.append(f'<a href="{ui.base()}/infra">인프라에서 →</a>')
    count = (f"{len(bad)}/{total} 실패" if bad else f"{total}종 모두 정상")
    if stale:
        # 낡은 판정은 지금의 판정이 아니다. 띠의 점검 칸과 같은 낱말로 모른다고
        # 말하고, 마지막으로 본 실패 행은 위에서 그대로 펼쳐 둔다.
        count = "모름"
    return _card(f'{ui.icon("tools_wrench")} 점검',
                 head + rows + f'<p class="meta">{" · ".join(tail)}</p>',
                 "", count=count)


def _slot_row(s, stale=False):
    """슬롯 한 줄 — home `infra_view._slot_line` 과 달리 **종료 링크가 없다**.

    종료는 hard op(slot-down)라 확인 화면을 거치는데, 그건 장애 때 여는
    `/infra` 의 몫이다. 첫 화면에 두면 폰에서 오탭 한 번이 슬롯을 내리는
    확인 화면으로 간다 — 홈은 요약, `/infra` 는 상세라는 설계 §9 그대로다.

    `stale` 이면 응답하던 슬롯을 초록으로 세우지 않는다(보강 리뷰 I1). 한 시간
    전 스냅샷의 `응답` 은 그 JVM 이 한 시간 전에 살아 있었다는 말뿐이다. 멈춤과
    꺼짐은 마지막으로 본 모양 그대로 둔다 — 낡았다고 실패를 숨기지 않는다."""
    alive = s.get("alive")
    hung = s.get("hung")
    port = s.get("port")
    where = f":{ui.esc(port)}" if port else ""
    if alive:
        mark = ui.pill("idle", "응답(낡음)") if stale else ui.pill("ok", "응답")
    elif hung:
        mark = ui.pill("bad", "멈춤(JVM 생존)")
    else:
        mark = ui.pill("idle", "꺼짐")
    wt = str(s.get("worktree") or "")
    name = wt.rstrip("/").rsplit("/", 1)[-1] if wt else ""
    detail = f'<div class="row-detail">{ui.esc(name)}</div>' if name else ""
    return (f'<div class="row{"" if alive else " bad"}"><div class="row-main">'
            f'<div class="row-name">슬롯 {ui.esc(s.get("slot"))}{where}</div>'
            f'{detail}</div>{mark}</div>')


def slots_card(snap):
    """지금 도는 JVM 슬롯 — 어느 머신 몇 번 슬롯에서 어느 워크트리가 구워지나.

    「최신 develop 슬롯」 카드와 **자료가 다르다**: 저쪽은 edgesquare 의
    `latest_slot.collect_latest_slot()`(상시 슬롯 한 장의 상태 파일)이고 여기는
    스냅샷의 `hosts[].slots[]`(그 머신에서 실제로 뜬 JVM)다. 둘을 합치면 상시
    슬롯이 죽은 날 그 사실이 목록 속 한 줄로 묻힌다.

    등록만 되고 안 도는 슬롯은 애초에 스냅샷에 없다(`collectors.dev_slots` 가
    구동 중인 것만 싣는다) — 그래서 싱싱한 스냅샷이면 이 목록이 곧 '지금 뭐가
    도나'다.

    **낡은 스냅샷은 지금을 말하지 않는다**(보강 리뷰 I1). 점검 카드와 같은 나이,
    같은 문턱으로 같은 낡음 줄을 달고, 응답하던 슬롯은 초록 `응답` 대신
    `응답(낡음)` 으로 내린다. 감시 타이머가 죽은 날 한 시간 전에 죽었을지 모를
    JVM 이 초록으로 서 있으면, 같은 화면의 띠가 `모름` 이라 말하는 것과 정면으로
    모순한다. 슬롯이 없던 낡은 스냅샷도 '없다'고 하지 않는다.

    **못 물어본 머신은 '없다'가 아니다**(보강 리뷰 I2). 수집기는 도달 불가 머신에
    `slots: []` 를 싣는다(`collectors.collect_infra`). 그걸 슬롯 0 으로 세면 타워가
    끊긴 날 이 카드는 "구동 중인 슬롯이 없다" 고, 같은 화면 점검 카드는 "도달
    불가" 라고 말한다. 그래서 도달 불가 머신은 소제목 아래 `확인 못 함` 을 달고,
    '없다'는 모든 머신에 닿았는데 어디에도 슬롯이 없을 때만 말한다.

    **읽지 못한 것도 '없다'가 아니다**(#568). 머신 항목이 dict 가 아니면 `?` 소제목
    아래, 닿은 머신의 `slots` 에 읽지 못한 원소가 끼었으면 그 머신 소제목 아래
    (읽은 슬롯 행 뒤에) 「읽지 못함」 과 `확인 못 함` 을 단다 — 도달 불가와 같은
    얼굴이다. 빼 버리면 `slots: [1]` 인 머신이 「구동 중인 슬롯이 없다」 가 된다."""
    hosts = _snap_hosts(snap)
    if not hosts:
        return ""
    age = _snap_age(snap)
    stale = _snap_stale(age)
    body = ""
    n = 0
    for h in hosts:
        if h is None:
            body += ('<p class="meta daysep">?</p>' + _unknown_rows(_UNREAD))
            continue
        # 머신 이름을 소제목으로 둔다 — 한 대만 돌고 있어도 **어느 대인지**가
        # 답의 절반이다(타워가 개발 본체, 노트북은 듀얼부팅이라 꺼져 있곤 한다).
        head = (f'<p class="meta daysep">{ui.esc(str(h.get("label") or "?"))}'
                '</p>')
        if not h.get("reachable"):
            # 점검 카드 꼬리의 「도달 불가」와 같은 판정이다. 슬롯 0 이 아니라 모름이다.
            body += head + _unknown_rows("도달 불가")
            continue
        slots, unread = _host_slots(h)
        if not slots and not unread:
            continue
        n += len(slots)
        body += head
        if slots:
            body += ('<div class="rows">'
                     + "".join(_slot_row(s, stale) for s in slots) + "</div>")
        if unread:
            body += _unknown_rows(_UNREAD)
    if not body:
        # 모든 머신에 닿았고 어디에도 슬롯이 없다 — '없다'는 이때뿐이다. 낡았으면
        # 그것도 마지막으로 본 모양이라 과거형으로 말한다.
        body = ('<p class="meta">'
                + ("마지막 수집엔 구동 중인 슬롯이 없었다." if stale
                   else "구동 중인 슬롯이 없다.") + '</p>')
    return _card(f'{ui.icon("terminal")} 구동 중 슬롯',
                 (_stale_line(age) if stale else "") + body, "",
                 count=n if n else None)


def batch_card(conn=None):
    """배치 잡 — 몇이 켜져 있나 · 마지막에 실패한 잡 · 다음에 뭐가 도나.

    **`batch.render_page` 를 부르지 않는다.** 그 함수는 렌더 도중 표를 **쓰기**
    때문이다 — 첫 화면을 여는 것만으로 배치 카탈로그가 자라면 안 된다. 대신
    읽기만 하는 `batch.home_summary` 를 쓴다.

    집계를 저쪽에 둔 이유도 거기 적어 뒀다: 배치 표를 아는 모듈은 `batch.py` 와
    `tracker.py` 둘뿐이라는 계약이 있고, 그게 죽은 칸을 읽는 코드를 잡는 그물의
    적용 범위다(`tests/test_batch_eff_net.py`)."""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            got = batch.home_summary(c)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("배치 잡을 읽지 못했다", str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    if not got["total"]:
        return ""
    body = ""
    failed = got["failed"]
    if failed:
        shown = " · ".join(ui.esc(n) for n in failed[:2])
        more = f" 그 밖에 {len(failed) - 2}건" if len(failed) > 2 else ""
        body += (f'<p class="meta">{ui.icon("warning")} 마지막 실행 실패 — '
                 f'{shown}{more}</p>')
    if got["next"]:
        slot, name = got["next"]
        # 연도는 뗀다 — 다음 실행은 길어야 일주일 뒤라 연도가 자리만 먹는다.
        body += (f'<p class="meta">{ui.icon("schedule")} 다음 — '
                 f'{ui.esc(name)} · {ui.esc(slot[5:])}</p>')
    else:
        body += '<p class="meta">예정된 실행이 없다.</p>'
    body += f'<p class="meta"><a href="{ui.base()}/batch">전체 보기 →</a></p>'
    return _card(f'{ui.icon("schedule")} 배치 잡', body, "",
                 count=f'켜짐 {got["enabled"]}/{got["total"]}')


def render_push_fragment():
    """push 대기 fragment — 밀지 않은 커밋 수(`origin/<base>..<base>`).

    **동기 카드면 안 된다.** `push_pending_cached` 는 캐시가 비면 그 자리에서
    `git fetch origin`(상한 60초)을 친다. 그 캐시는 `/merge` 방문과 이 fragment
    가 함께 데우지만, 7일 넘게 갱신되지 않은 캐시 파일은 콘솔이 뜰 때
    `cache.sweep_old` 가 지운다 — 그런 날 첫 화면 한 장이 최대 1분을 문다.
    그래서 fragment 다.

    밀 것이 없으면 **빈 응답**이다(FRAG_JS 가 카드를 지운다) — 0건 카드가 매일
    서 있으면 그게 이 판이 없애려는 소음이다. 다만 **못 물어본 것은 '없다'가
    아니라서**, 조회 실패는 사유와 함께 남긴다(`_tile_sessions` 와 같은 계약)."""
    rows = ""
    total = 0
    for key in merge_queue.push_repos():
        n, err = merge_queue.push_pending_cached(key)
        label = (config.merge_repo(key) or {}).get("label") or key
        if n is None:
            mark = ui.pill("idle", "확인 못 함")
            detail = ui.esc(err) if err else "사유 없음"
        elif n:
            total += n
            mark = ui.pill("warn", f"{n}건")
            detail = "밀지 않은 커밋"
        else:
            continue
        rows += (f'<div class="row"><div class="row-main">'
                 f'<div class="row-name">{ui.esc(label)}</div>'
                 f'<div class="row-detail">{detail}</div></div>{mark}</div>')
    if not rows:
        return ""
    return _card(f'{ui.icon("upload")} push 대기',
                 f'<div class="rows">{rows}</div>'
                 f'<p class="meta"><a href="{ui.base()}/merge">머지 큐에서 →</a></p>',
                 "", count=total or None)


def recent_card(conn=None, limit=_RECENT_ISSUES):
    """최근 처리 — **이슈 하나가 한 줄**, 그 줄 안에 무슨 일이 있었는지.

    행·제목·삭제된 이슈 판정·묶기는 전부 `recent` 것을 **그대로 쓴다**. 여기서
    다시 적으면 "닫힘·리포트·머지 완료를 센다"는 정의가 두 벌이 되고, 갈리는
    날 어느 쪽이 참인지 알 방법이 없다.

    **왜 이슈 단위인가**(사용자 판정 2026-09-14): 사건 단위로는 다섯 줄을 이슈
    둘이 먹었다(#555 두 줄 · #550 세 줄). 첫 화면에서 알고 싶은 것은 "무슨 일이
    몇 번 일어났나"가 아니라 "어떤 일들이 끝났나"다.

    **창 전체를 읽고 접는다.** 이슈 다섯을 채우는 데 행이 몇 개 필요한지는 미리
    모른다 — 한 이슈가 열 줄을 먹을 수도 있어서 `limit + 1` 로는 못 센다.
    `/recent` 와 같은 상한(`MAX_N`)까지 읽고 접은 뒤 다섯을 자른다.

    상한에 닿으면 `이슈 5+` 다 — 그냥 `5` 면 "그 창에 이슈 다섯뿐"이라는
    거짓말이고, `/recent` 가 생긴 이유가 정확히 그 거짓말이었다. 알약이 단위를
    글자로 말하는 이유는 옆 카드(일별 처리)가 **행**을 세기 때문이다: 5 와 53 이
    같은 종류의 수로 읽히면 안 된다."""
    label = recent.period_label(recent.DEFAULT_PERIOD)
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            since = recent.since_iso(
                recent.period_days(recent.DEFAULT_PERIOD))
            rows = recent._rows(c, since, recent.MAX_N)
            # **줄은 이슈만 받는다**(사용자 판정 ③). 이슈 없는 행은 제목을 달
            # 정체가 없다 — 라이브에서 같은 초(`19:47:58`)에 찍힌 `bg_id=''`·
            # `detail=''` 셋이 최신 다섯에 떨어져, 진짜 일을 밀어내고 "(이슈
            # 없음)" 세 줄이 됐다. 대신 **행 단위로 세어** 꼬리 한 줄에 남긴다 —
            # 막대(`closed_daily`)와 같은 단위라 두 카드가 맞아떨어진다.
            #
            # 거르는 자리가 여기인 이유: 이건 **이 카드의 표현** 결정이다.
            # `recent.fold_by_issue` 는 손실 없는 묶기로 둔다 — None 행을 행마다
            # 제 묶음으로 두는 규칙(무관한 N 건을 가짜 한 줄로 합치지 않는다)이
            # 거기서 그대로 참이다. 수는 묶음이 아니라 `rows` 에서 센다: 묶기가
            # None 을 어떻게 다루든 꼬리 수가 흔들리지 않는다. `/recent` 는 묶기도
            # 이 카드도 안 부르므로 여기서 거른 것이 전체 장부로 번질 길이 없다.
            issueless = sum(1 for r in rows if r["issue_id"] is None)
            issues = [g for g in recent.fold_by_issue(rows)
                      if g["issue_id"] is not None]
            more = len(issues) > limit
            # 행 상한에 닿았으면 이슈를 더 못 봤을 수 있다 — 모르면 `+` 를
            # 붙이는 쪽이 맞다(조용히 "이게 전부" 라고 말하지 않는다).
            capped = len(rows) >= recent.MAX_N
            more = more or capped
            issues = issues[:limit]
            titles = recent._titles(c, issues)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("최근 처리를 읽지 못했다", str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    if issues:
        inner = ('<div class="rows">'
                 + "".join(recent.folded_row_html(g, titles) for g in issues)
                 + "</div>")
    elif issueless:
        # 이슈 없는 처리만 있는 창을 "처리된 것이 없다" 고 하면 거짓이다 —
        # 같은 화면의 막대는 그 행들을 그린다.
        # 상한에 닿았으면 더 옛 행에 이슈가 있었는지 모른다 — 창 전체를 두고
        # "없다" 고 하지 않고 읽은 범위를 댄다(알약의 `+` 와 같은 규칙).
        inner = (f'<p class="meta">최근 {ui.esc(label)} 안에 이슈에 묶인 처리는 없다.</p>'
                 if not capped else
                 f'<p class="meta">최근 {recent.MAX_N}건 안에 이슈에 묶인 처리는 없다 — '
                 '창이 상한에 닿아 더 옛 처리는 못 읽었다.</p>')
    else:
        inner = f'<p class="meta">최근 {ui.esc(label)} 안에 처리된 것이 없다.</p>'
    # 꼬리는 이웃 카드의 "N건 — 어디에서" 꼴 한 줄이다(사용자 판정 ④ — 묶은
    # 규칙을 화면에서 풀어 쓰던 두 줄을 줄였다). 수는 남긴다: 줄로 안 세운 행이
    # 조용히 사라지면 같은 화면 막대의 합과 이 카드가 어긋나 보인다.
    # 행 상한에 닿았으면 창의 옛 행을 못 읽었으니 이 수도 하한이다 — 알약의 `+`
    # 와 같은 규칙이다(라이브 7일 창이 상한의 77% 다, 2026-09-15 리뷰).
    tail = (f'이슈 없는 처리 {issueless}{"+" if capped else ""}건 — '
            if issueless else '')
    inner += f'<p class="meta">{tail}<a href="{ui.base()}/recent">전체 보기 →</a></p>'
    count = f"{len(issues)}+" if more else str(len(issues))
    return _card(f'{ui.icon("access_time")} 최근 처리', inner, "",
                 count=f"이슈 {count}")


def closed_bars_card(conn=None, days=_BARS_DAYS):
    """일별 처리 막대 — 하루에 몇 건씩 닫혔나(최근 7일).

    세는 것은 「최근 처리」와 **같은 정의**다(`tracker.closed_daily` 주석):
    닫힘·리포트·머지 완료. 창의 모양만 다르다 — 목록은 굴러가는 7×24시간이고
    막대는 달력일 일곱 칸이다(막대의 첫 칸이 곧 시작일이라 굴러가는 창으로
    자르면 첫 칸만 반나절짜리가 된다).

    막대 부품은 `ui.bar_chart` 다 — `/ai/usage` 안에 갇혀 있던 것을 올렸다."""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            buckets = tracker.closed_daily(c, days)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("일별 처리를 읽지 못했다", str(e) or e.__class__.__name__,
                        "다른 카드는 이 실패와 무관하다.")
    # 창 전체가 0 이면 카드를 안 그린다(#760 G1-27) — 바로 위 「최근 처리」가 이미
    # 「최근 7일 안에 처리된 것이 없다」고 말하고, 막대 없는 판(~107px)은 같은 없음을
    # 한 번 더 말하며 자리만 먹었다(빈 섹션은 오늘 화면의 적이다 — 이 파일의 규율).
    if not any(n for _iso, n in buckets):
        return ""
    data = []
    for iso, n in buckets:
        d = _dt.date.fromisoformat(iso)
        data.append({"label": f"{d.month}/{d.day}",
                     "title": f"{d:%m-%d}({_WEEKDAY[d.weekday()]})", "n": n})
    today_n = buckets[-1][1] if buckets else 0
    # 최대점은 **축에서 빼고 문장으로 옮긴다.** 축 가운데 칸에 두면 날짜 둘
    # 사이에 값 하나가 껴서 세 칸이 같은 종류로 안 읽힌다(사용자 판정) —
    # 그렇다고 없애면 '어느 날이 많았나' 를 통째로 잃는다. `mid="label"` 은
    # 이 호출만의 요청이고 `/ai/usage` 의 기본값은 그대로다.
    top = max(buckets, key=lambda b: b[1]) if buckets else None
    if top and top[1]:
        d = _dt.date.fromisoformat(top[0])
        peak = f"가장 많은 날 {d.month}/{d.day} · {top[1]}건"
    else:
        peak = f"최근 {days}일 동안 처리 0건"
    return _card(f'{ui.icon("area_chart")} 일별 처리',
                 f'<p class="meta">닫힘 · 리포트 · 머지 완료 — 최근 {days}일 · '
                 '이슈가 아니라 처리 행을 센다(한 이슈가 여러 건일 수 있다).</p>'
                 + ui.bar_chart(data, "n", lambda v: f"{int(v)}건", mid="label")
                 + f'<p class="meta">{ui.esc(peak)}</p>',
                 "", count=f"오늘 {today_n}건")


def render_today_page(token, fresh=False, added=None, host="", snap=None,
                      agents=None, cal=None, agents_age=None):
    """상황판(이슈 #558) — 빠른등록 → 신호 띠 → 나를 기다리는 것 → 오늘·관제 2열.

    종전엔 같은 굵기의 카드 아홉 장이 세로로만 쌓였다. PC 1440px 에서 카드 폭이
    1150px 인데 그 안에 한 줄짜리 문장이 다섯 장 들어앉았고, 폰에선 세션 목록이
    전체 2221px 중 1059px 을 먹어 오늘 할 일이 y=1562 에 있었다(2026-09-14 실측).
    이제 값은 위에서 띠로 한 줄, 행동은 그 아래 두 칸이다.

    `snap`·`agents`·`cal` 은 **console 이 넣어 준다** — 여기서 직접 모으면
    골격 11ms 가 무너진다(snapshot 은 console 이 /infra 와 함께 읽고, agents 는
    캐시에 있을 때만 훔쳐본 값, cal 은 파일 캐시). 셋 다 없어도 화면은 그대로
    뜨고 모르는 칸만 `…` 로 남는다 — 그 칸은 fragment 가 채운다.

    자동 갱신은 없다 — 빠른등록 입력이 날아가면 안 된다(ui.page 주석의 규칙)."""
    q = "?fresh=1" if fresh else ""
    body = issues.quick_form(token, "/today")
    body += tiles_row(snap, agents, agents_age, cal)
    body += waiting_card(agents,
                         frag=_WAIT_FRAG if agents is None else "")
    # 왼쪽은 내가 움직일 것, 오른쪽은 기계가 움직이는 것. 폰에서는 이 순서 그대로
    # 한 줄로 접힌다(.cols2 는 1180px 부터만 두 칸) — 폰 첫 화면에 행동이 먼저
    # 오게 하려면 왼쪽이 앞이어야 한다.
    #
    # **칸 안의 순서는 «지금 손이 가야 하나» 다.** 왼쪽은 할 일과 위임이 머리다 —
    # 폰에서 한 줄로 접히면 이 칸이 첫 화면인데, 그 앞에 지나간 일이 서면 행동이
    # 또 화면 밖으로 밀린다(이 판이 애초에 고친 증상이다). 그 아래 순서의 근거는
    # 레이아웃 밀림이다(아래 `left` 주석). 오른쪽은 지금 고장났을 수 있는 것
    # (점검, 슬롯 두 장) → 오늘 밀 것(push) → 나중 몫(배치) 순이다.
    #
    # DB 를 쓰는 새 카드 셋은 **연결 하나를 나눠 쓴다** — 카드마다 열면
    # `tracker.connect()` 가 스키마·마이그레이션을 매번 돌아(실측 0.84ms/회)
    # 골격 예산을 갉는다. 실패 격리는 그대로다: 못 열면 각 카드가 제 자리에서
    # 다시 열어 보고 제 예외를 제 alert 로 접는다.
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 카드들이 제 자리에서 다시 접는다
        conn = None
    # 알림 경고 띠(이슈 #1108) — 화면 맨 머리, 빠른등록보다 위다. 연결이 없으면 띠도 없다.
    if conn is not None:
        body = ui.sink_banner(notify.sink_health(conn)) + body
    try:
        # **왼쪽 머리는 건드리지 않는다.** 폰에서 `.cols2` 가 한 칸으로 접히면
        # 이 칸이 곧 첫 화면이고, 이 판이 애초에 고친 것이 「오늘 할 일」이
        # y=1562(1.9 화면 아래)에 있던 것이다. triage 앞에 카드를 하나라도
        # 끼우면 그 수리가 조용히 풀린다(`tests` 가 이 순서를 못 박는다).
        #
        # 그 아래 순서의 근거는 취향이 아니라 **레이아웃 밀림**이다. 일정·메일은
        # fragment 라 나중에 도착하면서 높이가 바뀌고, 그때 아래 카드가 밀린다 —
        # 종전엔 최근 처리·일별 처리가 그 밑에 있어 매 방문마다 두 번 뛰었다.
        # fragment 를 맨 아래로 보내면 밀릴 것이 없고, 새 카드 둘은 0건인 메일
        # 카드 밑에 깔리지 않는다(사용자 판정).
        #
        # 브리핑 한 줄(#559, 오늘치 보고서가 있을 때만)은 위임 큐 바로 아래다.
        # main 은 이 줄을 화면 위쪽(옛 notify·decisions 다음)에 뒀지만, 두 칸 위에
        # 두면 폰에서 할 일이 밀리고 fragment 밑이면 도착하는 카드에 밀린다
        # (2026-09-15 main 통합, `test_briefing_line_sits_under_the_todo_head`).
        left = (_triage_cards(token)
                + _delegation_card(token)
                + briefing_card()
                + recent_card(conn)
                + closed_bars_card(conn)
                + ui.frag(f"/fragment/today-cal{q}", "일정 — 오늘·내일·모레",
                          ic="event")
                + ui.frag(f"/fragment/today-mail{q}", "메일", ic="inbox"))
        # 오른쪽은 지금 고장났을 수 있는 것 → 오늘 밀 것 → 나중 몫 순이다.
        #
        # **슬롯 두 장은 붙이되 합치지 않는다.** 같은 주제지만 자료가 다르고
        # (`snap["hosts"][].slots[]` 대 edgesquare 의 `latest_slot.collect_latest_slot()`)
        # 무엇보다 **신선도 시계가 따로 돈다**: 앞은 감시 스냅샷(5분,
        # `_SNAP_STALE_SEC`), 뒤는 조정 루프 상태 파일(3분,
        # `LATEST_SLOT_STALE_SEC`). 한쪽이 낡고 한쪽이 싱싱한 상태가 실재하므로
        # 한 카드로 합치면 낡은 절반이 싱싱한 머리 아래 선다 — 이 판이 내내
        # 싸운 '낡은 초록' 을 카드 안에 새로 만드는 꼴이다. 카드를 둘로 두면
        # 각자 제 신선도를 제 카드 안에서 말한다 — 앞은 낡음 줄과 낮춘 알약
        # (`slots_card`), 뒤는 배지(`latest_slot.latest_slot_card`). 뒤 카드는 조각 자리
        # `home.tile` 로 들어온다 — edgesquare 를 끄면 그 자리가 빈다.
        #
        # push 대기만 `?fresh=1` 을 안 싣는다 — `push_pending_cached` 에 강제
        # 갱신 손잡이가 없어서, 달아 두면 아무것도 안 하는 쿼리가 된다.
        right = (ui.frag(f"/fragment/today-sessions{q}", "관제", ic="monitoring")
                 + checks_card(snap)
                 + slots_card(snap)
                 + plugin_registry.render_fragments("home.tile", host=host)
                 + ui.frag("/fragment/today-push", "push 대기", ic="upload")
                 + batch_card(conn))
    finally:
        if conn is not None:
            conn.close()
    body += (f'<div class="cols2"><div class="col">{left}</div>'
             f'<div class="col">{right}</div></div>')
    if added:
        body += ui.toast(f"#{added} 담김 — 보기", f"/issues/{added}")
    # 공통 밀기 엔진(이슈 #1229 Task 5) — 오늘은 「지금」 묶음 셋째 칩이라 서브탭 넘기기로 들어온다. 엔진을 실어야 같은 손짓으로
    # 맡길 거리로 돌아간다(이 화면에는 행 밀기·상세 시트가 없다 — 엔진은 넘기기만 켠다)
    body += f"<script>{ui.SWIPE_JS}</script>"
    # 머리에는 제목만 선다 — 신선도 주석은 「나를 기다리는 것」 머리 꼬리로 옮겼다(`FRESH_NOTE`, 이슈 #2308)
    return ui.page("오늘", body, active="/today")
