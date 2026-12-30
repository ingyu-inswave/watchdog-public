"""google 팀 플러그인(이슈 #1022 판 G) — 비서·메일 초안, 채팅, 달력과 동기화, 브리핑, 주간 현황.

이사는 세 커밋이다(채팅 → 달력 → 오늘·비서·브리핑). 셋 다 들었다.

- 채팅: 표 둘과 이슈 삭제 정리 훅, 방 화면 하나(`/assist/chat` — 비서 아래, 메뉴 칸·단축키 없음, #2348 판 2),
  조각 둘, 폼 POST 셋, 이슈 상세 채팅 카드 조각, 발사 프롬프트 조각.
- 달력: 표 하나(`cal_event`)와 이슈 삭제 정리 훅, 화면 하나(일정 상세 — 옛 `/calendar` 는 콘솔이 `/plan` 으로 302), 일정 화면
  `/plan` 의 보기 셋(월·주·일, `reg.view` — #2348 판 3), 폼 POST 둘(이슈 등록, 일정 이동·새로·삭제),
  전 화면 스크립트(`web/caldrag.js`), 일정 임박 tick, 설정 셋. 메뉴 칸은 없다.
- 지난번 이야기: 표 하나(`premeet`)와 설정 넷, 일정 한 장(접두 `/assist/meet/`), 기록과 고객 이름(`/assist/meet`), 그 조각 넷,
  고치는 JSON POST 셋, 설정 카드의 링크 한 줄, 5분 일이 부르는 JSON POST 둘(이슈 #20789).
- 비서·브리핑: 화면 조각 열(비서 일정·메일·채팅과 메일 본문), 비서 화면과
  메일 상세(접두), 브리핑 목록과 보기(접두 — 리포트 바이트는 `REPORT_VIEW_HEADERS` 머리로), 폼 POST 넷
  (메모, 비서 일정 둘, 메일→이슈), 배치 잡 다섯(`gjobs.py`), 메뉴 한 줄(「챙기기」 묶음의 알림 뒤 비서, 단축키 `s`).
  옛 오늘 화면(`/today`)은 #2348 판 4 로 걷었다 — 옛 주소는 콘솔 흡수 표가 이슈 화면으로 302 한다(루트의 「지금」도 #20145 판 2 로 이슈에 합쳤다).
  주간 현황(`weekly_report.py`)은 등록이 아니라 유닛(`weekly-report.service`)이 부르는 스크립트다.

처리 함수는 람다 안에서 모듈 속성으로 찾는다(판 E) — 테스트가 `chat.handle_*`·`chat.prompt_block`·
`calendar_page.handle_*`·`cal_soon.calendar_tick`·`assist.handle_*` 를 갈아 끼우면 라우트·조각·tick 도
따라간다. `assist` 는 이 파일이 직접 import 하지 않고(`_assist()` 가 필요할 때 찾는다) `chat`·`gjobs` 의
`mail_drafts` 가 머리에서 싣는 것은 괜찮다 — `console` 사슬이 아니다. 머지 워커·배치처럼 화면 밖 자리만 싣는
프로세스가 `console` 사슬(`batch`·`merge_queue`…)을 끌지 않는 것이 지킬 선이다(`gscreens` 머리말,
`test_headless_load_does_not_import_console`)."""
# 팀 공용 값(결정 1049.4) — 본사 회의실 넷의 Workspace 자원 캘린더 ID(`gapi/gcal.ROOM_CALENDARS`, 이슈 #1051
# 재측정: 회사 공용 자원, 사용자 권한 reader). 개인 리터럴 그물이 이 플러그인 디렉터리 안에서만 받는다.
TEAM_LITERALS = frozenset({
    "c_18800rtbkb1tqhtllonim9po8uupe@resource.calendar.google.com",
    "c_18821un3v8bsegpal46hj1u0hqaes@resource.calendar.google.com",
    "c_18877k00qslg6iu4g20qhfkh7c9v0@resource.calendar.google.com",
    "c_1884g74s19riehlmla3oabef8p3e4@resource.calendar.google.com",
})

import cal_soon  # noqa: E402
import cal_source  # noqa: E402
import calendar_page  # noqa: E402
import calsync  # noqa: E402
import chat  # noqa: E402
import custprov  # noqa: E402
import draftbox  # noqa: E402
import gjobs  # noqa: E402
import gscreens  # noqa: E402
import premeet  # noqa: E402
import premeet_page  # noqa: E402

# 설정 그룹(⑥) — 핵심 GROUPS 에 없어 플러그인이 낸다. 핵심 그룹 뒤에 선다.
_CAL_GROUP = ("cal", "달력·동기화")
_PREMEET_GROUP = ("premeet", "지난번 이야기")


# 달력 설정의 정의는 읽는 쪽(`cal_source`)이 든다 — 읽는 모듈이 이 모듈(`calsync` 를 부른다)을 못 부르니
# 정의를 한 단계 아래에 두고 여기서는 이름만 건다(이슈 #20575: 값은 `defaults.resolve_spec` 으로 읽는다).
CAL_OVERLAY = cal_source.CAL_OVERLAY
CAL_WORK_ID = cal_source.CAL_WORK_ID
CAL_LEAD = cal_source.CAL_LEAD


def register(reg):
    # 타이머 화면 허용 목록(판 2 #20223) — /batch 가 이 두 유닛만 한글 이름으로 보이고 켜고 끈다. 등록은 코드에서만 생긴다.
    reg.timer("calsync", "달력 동기화")
    reg.timer("weekly-report", "주간 현황 메일",
              note="배치 잡 「주간보고」와는 다른 일이다 — 그 잡은 그대로 돈다.")
    # ── 채팅(이사 커밋 1) ──
    reg.schema(chat.SCHEMA, on_issue_delete=lambda conn, iid: chat.purge_issue(conn, iid))
    # 방 화면은 비서 아래다(#2348 판 2). 옛 `/chat` 은 코어 흡수 표가 302 로 받는다 — 여기 다시 등록하면
    # 플러그인 표가 사슬보다 먼저 받아 그 302 가 죽는다. POST·조각 주소는 그대로다.
    reg.get("/assist/chat", gscreens.assist_chat_page)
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
    reg.provider("mail_draft", draftbox)     # 회의록 회신 초안을 임시보관함에(이슈 #20788)
    reg.provider("customer_mail", custprov)          # 고객 화면의 메일과 다가오는 일정(이슈 #20796)
    reg.provider("customer_event", custprov.event)
    # ── 달력(이사 커밋 2) ──
    reg.schema(calsync.SCHEMA, on_issue_delete=lambda conn, iid: calsync.purge_issue(conn, iid))
    for v in calendar_page.plan_views():            # 월·주·일 — 일정 화면의 보기 셋(이슈 #2348 판 3)
        reg.view("/plan", v.key, v.label, v.render)
    reg.prefix("/calendar/event/", gscreens.calendar_event)
    # 달력 빈 칸 클릭 → 이슈 등록(이슈 #214). fetch 전용 평문 계약 — 302 없이 'ok #N'/사유를 낸다.
    reg.post("/calendar/issue/new", gscreens.form(lambda f: calendar_page.handle_issue_new(f)))
    reg.post_match(gscreens.is_calendar_event_post, gscreens.calendar_event_post,
                   label="/calendar/event/<id>/delete")
    # 시간 슬롯 하네스(이슈 #148 단계 2, 옛 `ui.CALDRAG_JS`). **이동·리사이즈·빈 슬롯 작성이 한 상태
    # 기계다** — 취소 경로를 셋으로 늘리지 않으려고 하나에 얹었다. 속성 이름은 `data-slot`·
    # `data-slotgrid`·`data-slotcell` 이다. 기존 둘(`[data-caldrag]`·`.hnd[data-plan]`)과
    # 겹치면 한 번의 누름을 두 하네스가 함께 집는다 — `tests/test_caldrag_js.py` 가 고정한다. **저장
    # 계약은 절대 시각이다**(목표 `start`·`end`). 셸 스크립트 뒤에 선다(판 G — 서로를 막는 듣개는 없다).
    reg.page_script("caldrag.js")
    reg.tick("calendar", lambda now: cal_soon.calendar_tick(now))
    reg.setting(CAL_OVERLAY, group=_CAL_GROUP)
    reg.setting(CAL_WORK_ID, group=_CAL_GROUP)
    reg.setting(CAL_LEAD, group=_CAL_GROUP)
    # ── 지난번 이야기(이슈 #20789) ──
    reg.schema(premeet.SCHEMA)
    for spec in (premeet.ON, premeet.LEAD_MIN, premeet.ALLDAY_AT, premeet.MAIL_DAYS):
        reg.setting(spec, group=_PREMEET_GROUP)
    reg.prefix("/assist/meet/", premeet_page.sheet_page)
    reg.get("/assist/meet", premeet_page.log_page)
    reg.get("/fragment/premeet", premeet_page.sheet_fragment)
    reg.get("/fragment/premeet-log", premeet_page.log_fragment)
    reg.get("/fragment/premeet-pick", premeet_page.pick_fragment)
    reg.get("/fragment/premeet-mail", premeet_page.mail_fragment)
    reg.post("/assist/meet/fix", premeet_page.fix_post, "json")
    reg.post("/assist/meet/names", premeet_page.names_post, "json")
    reg.post("/assist/meet/names/delete", premeet_page.drop_post, "json")
    reg.fragment("settings.tail", lambda gid: premeet_page.settings_link() if gid == _PREMEET_GROUP[0] else "")
    reg.post("/assist/meet/make", premeet_page.make_post, "json")
    reg.post("/assist/meet/told", premeet_page.told_post, "json")
    # ── 비서·브리핑(이사 커밋 3) ──
    for name, fn in gscreens.FRAG_ROUTES.items():       # 조각 열 — 이름 → 페이지 함수 표
        reg.get(f"/fragment/{name}", fn)
    reg.get("/assist", gscreens.assist_page)
    reg.prefix("/assist/mail/", gscreens.assist_mail)
    reg.get("/briefing", gscreens.briefing_list)
    reg.prefix("/briefing/", gscreens.briefing_view)
    for name in gscreens.BRIEFING_RUNS:             # 배치 세션의 `bin/briefing`(이슈 #20676)
        # note 는 한글이 urlencoded 로 글자당 9바이트라 기본 상한이 빠듯하다
        reg.post(f"/briefing/run/{name}", gscreens.briefing_run, "json", max_bytes=512 * 1024 if name == "note" else None)
    reg.post("/memo", gscreens.memo_post)
    reg.post("/assist/event", gscreens.form(lambda f: _assist().handle_event(f)))
    reg.post("/assist/event/delete", gscreens.form(lambda f: _assist().handle_event_delete(f)))
    reg.post("/assist/mail-to-issue", gscreens.form(lambda f: _assist().handle_mail_to_issue(f)))
    # 배치 잡(③). 콘솔은 `load_all` 이, 배치 timer 는 `batch.run_due` 의 지연 등록이 넣는다.
    for key, item, fns in gjobs.JOBS:
        reg.batch(key, item, **fns)
    # 달력 메뉴 칸은 없다 — 일정 `/plan` 의 보기가 됐고 옛 `/calendar` 는 콘솔 흡수 표가 302 한다(#2348 판 3).
    reg.menu("/inbox", "/assist", "비서", "support_agent", after="/notifications", hotkey="s")
    # 오늘 메뉴 칸은 없다 — 지금(`/`)이 흡수했고 옛 `/today` 는 콘솔 흡수 표가 302 한다(#2348 판 4).


def _assist():
    """`assist` 를 부를 때 찾는다(머리말 — 화면 밖 프로세스에 화면 사슬을 안 끈다)."""
    import assist
    return assist
