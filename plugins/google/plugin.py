"""google 팀 플러그인(이슈 #1022 판 G) — 오늘 화면(홈), 비서·메일 초안, 채팅, 달력과 동기화, 브리핑, 주간 현황.

이사는 세 커밋이다(채팅 → 달력 → 오늘·비서·브리핑). 셋 다 들었다.

- 채팅: 표 둘과 이슈 삭제 정리 훅, 화면 하나, 조각 둘, 폼 POST 셋, 이슈 상세 채팅 카드 조각, 발사
  프롬프트 조각, 메뉴 한 줄(「인박스」 그룹의 비서 뒤, 단축키 `z`).
- 달력: 표 하나(`cal_event`)와 이슈 삭제 정리 훅, 화면 둘(`/calendar`, 일정 상세), 폼 POST 둘(이슈 등록,
  일정 이동·새로·삭제), 로드맵 외부 일정 조각(카드 자리와 `/fragment/roadmap-cal`), 전 화면 스크립트
  (`web/caldrag.js`), 일정 임박 tick, 설정 셋, 메뉴 한 줄(「이슈」 그룹의 이슈 뒤, 단축키 `c` — 일정
  `/plan` 과의 인접 계약 #142 이 그 자리다).
- 오늘·비서·브리핑: 오늘 화면(`/today`, 이슈 #1214 — 루트는 코어 지금 화면), 화면 조각 아홉, 비서 화면과
  메일 상세(접두), 브리핑 목록과 보기(접두 — 리포트 바이트는 `REPORT_VIEW_HEADERS` 머리로), 폼 POST 넷
  (메모, 비서 일정 둘, 메일→이슈), 배치 잡 다섯(`gjobs.py`), 메뉴 두 줄(「인박스」 그룹의 알림 뒤 비서, 단축키 `s` ·
  「지금」 그룹의 지금 뒤 오늘, 단축키 `;`).
  주간 현황(`weekly_report.py`)은 등록이 아니라 유닛(`weekly-report.service`)이 부르는 스크립트다.

처리 함수는 람다 안에서 모듈 속성으로 찾는다(판 E) — 테스트가 `chat.handle_*`·`chat.prompt_block`·
`calendar_page.handle_*`·`cal_soon.calendar_tick`·`assist.handle_*` 를 갈아 끼우면 라우트·조각·tick 도
따라간다. `assist`·`today` 는 여기 머리에서 import 하지 않는다 — 머지 워커·배치처럼 화면 밖 자리만 싣는
프로세스가 오늘 화면 사슬(`today` → `batch`·`merge_queue`…)을 끌지 않게 한다(`gscreens` 머리말).
`gjobs` 가 `mail_drafts` 를 통해 `assist` 를 싣는 것은 괜찮다 — 화면 사슬이 아니다."""
# 팀 공용 값(결정 1049.4) — 본사 회의실 넷의 Workspace 자원 캘린더 ID(`gapi/gcal.ROOM_CALENDARS`, 이슈 #1051
# 재측정: 회사 공용 자원, 사용자 권한 reader). 개인 리터럴 그물이 이 플러그인 디렉터리 안에서만 받는다.
TEAM_LITERALS = frozenset({
    "c_18800rtbkb1tqhtllonim9po8uupe@resource.calendar.google.com",
    "c_18821un3v8bsegpal46hj1u0hqaes@resource.calendar.google.com",
    "c_18877k00qslg6iu4g20qhfkh7c9v0@resource.calendar.google.com",
    "c_1884g74s19riehlmla3oabef8p3e4@resource.calendar.google.com",
})

import re  # noqa: E402

import cal_soon  # noqa: E402
import calendar_page  # noqa: E402
import calsync  # noqa: E402
import chat  # noqa: E402
import defaults  # noqa: E402
import gjobs  # noqa: E402
import gscreens  # noqa: E402
import roadmap_cal  # noqa: E402

# 설정 그룹(⑥) — 핵심 GROUPS 에 없어 플러그인이 낸다. 핵심 그룹 뒤에 선다.
_CAL_GROUP = ("cal", "달력·동기화")
_VIEW_LABEL = {"month": "월", "week": "주", "day": "일"}


def _not_zero(raw):
    # '명시 "0" 이어야 꺼짐'(calsync.overlay_on) — 값이 없는 사람과 끈 사람을
    # 가르는 판정. tracker.setting_get 주석이 SOT.
    return raw != "0"


# 달력 설정 셋(이슈 #240 C — 옛 `defaults.SPECS` 의 줄을 그대로 옮겼다). 판정의 주인은 그대로다 —
# `cal.view` 는 `calendar_page._view_pref`, `cal.overlay_personal` 은 `calsync.overlay_on`.
CAL_VIEW = defaults.Spec(
    "cal.view", "ui", "달력 기본 뷰",
    "빈 주소(/calendar)로 들어올 때 열리는 뷰. 달력에서 탭을 눌러도 저장된다",
    "select", tuple((v, _VIEW_LABEL.get(v, v)) for v in calendar_page.VIEWS), "month", None)
CAL_OVERLAY = defaults.Spec(
    "cal.overlay_personal", "cal", "개인 캘린더 겹쳐보기",
    "동기화가 개인 캘린더를 미러할지. 달력 화면의 소스 알약(그리는 것)과는 "
    "다른 스위치다",
    "bool", (), "1", _not_zero)
CAL_WORK_ID = defaults.Spec(
    "cal.work_id", "cal", "업무 캘린더 id",
    "동기화가 push 할 구글 캘린더 id(…@group.calendar.google.com). 비우면 "
    "push 가 서고 로컬 일정만 남는다",
    "text", (), "", re.compile(r"^[A-Za-z0-9._%+@-]*$"))


def register(reg):
    # ── 채팅(이사 커밋 1) ──
    reg.schema(chat.SCHEMA, on_issue_delete=lambda conn, iid: chat.purge_issue(conn, iid))
    reg.get("/chat", gscreens.chat_page)
    reg.get("/fragment/chat-spaces", gscreens.frag(
        lambda q, fresh: chat.render_spaces_fragment(fresh, (q.get("selected") or [""])[0])))
    # 채팅방 「이전 50건 더 보기」(이슈 #605). 카드가 아니라 대화 창에 끼울 조각이라 실패도 조각
    # 모양(data-error)으로 온다 — `frag` 의 alert 접기로 안 내려온다.
    reg.get("/fragment/chat-older", gscreens.frag(lambda q, fresh: chat.render_older_fragment(q)))
    reg.post("/chat/pick", gscreens.form(lambda f: chat.handle_pick(f)))
    reg.post("/chat/subscribe", gscreens.form(lambda f: chat.handle_subscribe(f)))
    reg.post("/chat/unsubscribe", gscreens.form(lambda f: chat.handle_unsubscribe(f)))
    reg.fragment("issue.chat_card", lambda token, iid: chat.issue_card(token, iid))
    reg.prompt_piece("issue_chat", lambda iid: chat.prompt_block(iid))
    # ── 달력(이사 커밋 2) ──
    reg.schema(calsync.SCHEMA, on_issue_delete=lambda conn, iid: calsync.purge_issue(conn, iid))
    reg.get("/calendar", gscreens.calendar_page)
    reg.prefix("/calendar/event/", gscreens.calendar_event)
    # 달력 빈 칸 클릭 → 이슈 등록(이슈 #214). fetch 전용 평문 계약 — 302 없이 'ok #N'/사유를 낸다.
    reg.post("/calendar/issue/new", gscreens.form(lambda f: calendar_page.handle_issue_new(f)))
    reg.post_match(gscreens.is_calendar_event_post, gscreens.calendar_event_post,
                   label="/calendar/event/<id>/delete")
    # 로드맵의 외부 일정 한 줄(이슈 #37). 창(off)이 캐시 키에 들어가야 ◀▶ 로 옮긴 창에 이전 창
    # 일정이 안 나온다 — roadmap_cal 쪽 계약.
    reg.get("/fragment/roadmap-cal", gscreens.frag(
        lambda q, fresh: roadmap_cal.render_cal_fragment((q.get("off") or [""])[0], fresh)))
    reg.fragment("roadmap.calendar", lambda off, fresh: roadmap_cal.placeholder(off, fresh))
    # 시간 슬롯 하네스(이슈 #148 단계 2, 옛 `ui.CALDRAG_JS`). **이동·리사이즈·빈 슬롯 작성이 한 상태
    # 기계다** — 취소 경로를 셋으로 늘리지 않으려고 하나에 얹었다. 속성 이름은 `data-slot`·
    # `data-slotgrid`·`data-slotcell` 이다. 기존 셋(`[data-drag]`·`[data-caldrag]`·`.hnd[data-plan]`)과
    # 겹치면 한 번의 누름을 두 하네스가 함께 집는다 — `tests/test_caldrag_js.py` 가 고정한다. **저장
    # 계약은 절대 시각이다**(목표 `start`·`end`). 셸 스크립트 뒤에 선다(판 G — 서로를 막는 듣개는 없다).
    reg.page_script("caldrag.js")
    reg.tick("calendar", lambda now: cal_soon.calendar_tick(now))
    reg.setting(CAL_VIEW)
    reg.setting(CAL_OVERLAY, group=_CAL_GROUP)
    reg.setting(CAL_WORK_ID, group=_CAL_GROUP)
    # ── 오늘·비서·브리핑(이사 커밋 3) ──
    reg.get("/today", gscreens.home)                     # 오늘 화면(이슈 #1214 — 루트는 코어 지금 화면)
    reg.fragment("now.tiles", lambda: gscreens.now_tiles())  # 지금 머리의 신호 띠(결정 1214.2) — 오늘 화면과 같은 띠
    for name, fn in gscreens.FRAG_ROUTES.items():       # 조각 아홉 — 이름 → 페이지 함수 표
        reg.get(f"/fragment/{name}", fn)
    reg.get("/assist", gscreens.assist_page)
    reg.prefix("/assist/mail/", gscreens.assist_mail)
    reg.get("/briefing", gscreens.briefing_list)
    reg.prefix("/briefing/", gscreens.briefing_view)
    reg.post("/memo", gscreens.memo_post)
    reg.post("/assist/event", gscreens.form(lambda f: _assist().handle_event(f)))
    reg.post("/assist/event/delete", gscreens.form(lambda f: _assist().handle_event_delete(f)))
    reg.post("/assist/mail-to-issue", gscreens.form(lambda f: _assist().handle_mail_to_issue(f)))
    # 배치 잡(③). 콘솔은 `load_all` 이, 배치 timer 는 `batch.run_due` 의 지연 등록이 넣는다.
    for key, item, fns in gjobs.JOBS:
        reg.batch(key, item, **fns)
    # 메뉴 — 달력은 이슈·대화 바로 뒤다(이슈 #2348, `after="/sessions"`). 팀 모드는 `/sessions` 가 서브탭에 없어 이슈 바로 뒤에 선다.
    # 비서가 채팅보다 먼저다(`after="/assist"` 가 같은 묶음 안에서 앞 줄을 본다, `ui._menu_plan`)
    reg.menu("/issues", "/calendar", "달력", "event", after="/sessions", hotkey="c")
    reg.menu("/inbox", "/assist", "비서", "support_agent", after="/notifications", hotkey="s")
    reg.menu("/inbox", "/chat", "채팅", "chat", after="/assist", hotkey="z")
    # 「지금」 그룹 셋째 칸에 오늘 화면 — 코어 서브탭 「지금 · 맡길 거리」 뒤다(이슈 #1228, 결정 61).
    # 영문 소문자는 다 찼다(이슈 #1214 D14).
    reg.menu("/", "/today", "오늘", "today", after="/delegate", hotkey=";")


def _assist():
    """`assist` 를 부를 때 찾는다(머리말 — 화면 밖 프로세스에 오늘 화면 사슬을 안 끈다)."""
    import assist
    return assist
