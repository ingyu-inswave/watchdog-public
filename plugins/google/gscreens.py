"""google 화면 어댑터(이슈 #1022 판 G) — 옛 콘솔 사슬의 google 갈래를 플러그인 페이지 함수 꼴로 옮겼다.

페이지 함수는 `fn(path, q, token="") -> (code, body, ctype[, headers])` 다(`plugin_registry.Page`).
화면 모듈은 함수 안에서 import 한다. 머지 워커 프로세스(`merge_worker.py` 가 `__main__`)가 채팅
프롬프트 조각을 지연 적재하며 `plugin.py` 를 실을 때, 여기 머리에서 `merge_worker` 를 부르는 화면
모듈(`today`)을 끌면 `merge_worker` 의 두 번째 사본이 생긴다. 머리에서 싣는 것은 경로 규약뿐인
`briefing_paths` 와 핵심 모듈뿐이다(`tests/test_today_plugin.py::test_headless_load_does_not_import_today`).

감싸개 셋:
- `frag(fn)` — 화면 조각(`/fragment/<이름>`). `fn(q, fresh) -> html`. 예외는 옛
  `console.fragment_response` 처럼 카드 공용 alert 조각으로 접는다(로더 `ui.FRAG_JS` 가 그대로 카드
  자리에 꽂는다). 대화 창에 끼우는 조각(`chat-older`)은 실패도 제 모양으로 내므로 여기까지 안 온다.
- `frag_tok(fn)` — `frag` 와 같되 `fn(q, fresh, token)`(폼에 토큰을 심는 비서 카드).
- `form(handler)` — 폼 POST. `handler(form) -> (code, body, loc)` 를 판 E 의 리다이렉트 응답
  `(302, loc, "redirect")` 나 `(code, body, None)` 으로 바꾼다. 토큰 검사는 콘솔의 POST 어댑터가 한다.

달력 화면 함수의 이름 `calendar_page` 는 모듈 이름과 같다 — 모듈은 함수 안에서 `cp` 로 부른다.

홈(`/`)과 홈 조각은 콘솔 프로세스 상태(세션 조회 캐시·현황 스냅숏·요청 Host)를 읽는다. console 을 import
하지 못하므로 콘솔 문맥 `plugin_registry.CONSOLE_CTX` 로 받는다(아래 `_peek_agents` 등). 콘솔 밖이나 가짜
Host 에서는 키가 없고, 그때의 값은 「못 물어봄」이다 — 세션은 `(None, None)`·`(None, "콘솔 밖")`, 스냅숏
`None`, Host 는 빈 문자열."""
import os
import re

import briefing_paths
import issue_report
import issue_report_view
import plugin_registry
import ui


def _fresh(q):
    return (q.get("fresh") or [""])[0] == "1"


def frag(fn):
    def page(path, q, token=""):
        try:
            return 200, fn(q, _fresh(q)), None
        except Exception as e:  # noqa: BLE001 — 카드 하나만 접는다
            return 200, ui.alert("카드를 불러오지 못했다", str(e) or e.__class__.__name__,
                                 "다른 카드는 이 실패와 무관하다."), None
    return page


def frag_tok(fn):
    """`frag` 와 같되 `fn(q, fresh, token)` — 토큰을 폼에 심는 카드(비서의 일정 삭제·메일→이슈)."""
    def page(path, q, token=""):
        return frag(lambda q2, fresh: fn(q2, fresh, token))(path, q, token)
    return page


def form(handler):
    def page(path, f, token=""):
        code, body, loc = handler(f)
        return (302, loc, "redirect") if loc else (code, body, None)
    return page


def assist_chat_page(path, q, token=""):
    """`/assist/chat` — 채팅 방 화면(이슈 #596·#605, 옛 `/chat` — #2348 판 2 로 비서 아래). 실패는 옛 사슬처럼 안내
    화면으로 접는다."""
    import chat
    try:
        return 200, chat.render_page(token, q, fresh=_fresh(q)), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"채팅 화면 조회 실패: {e}", title="채팅", active="/assist"), None


def calendar_page(path, q, token=""):
    """`/calendar` — 월·주·일 달력(이슈 #148). 실패는 옛 사슬처럼 안내 화면으로 접는다."""
    import calendar_page as cp
    try:
        return 200, cp.render_page(
            token, view_raw=(q.get("view") or [""])[0],
            off_raw=(q.get("off") or [""])[0],
            src_raw=(q.get("src") or [""])[0],
            remember_raw=(q.get("remember") or [""])[0]), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"달력 조회 실패: {e}", title="달력", active="/calendar"), None


def _no_path():
    return 404, ui.message_page("없는 경로", active="/calendar"), None


def calendar_event(path, q, token=""):
    """`/calendar/event/<eid>`(접두 행) — JS 가 죽어도 열리는 일정 상세 폴백. 빈 eid 와 `/` 가 든 eid
    는 옛 사슬과 같은 404 화면이다(라우트 골든 `/calendar/event/`, `/calendar/event/a/b`)."""
    import calendar_page as cp
    eid = path[len("/calendar/event/"):]
    if not eid or "/" in eid:
        return _no_path()
    try:
        return 200, cp.render_event_page(eid, token, back=(q.get("back") or [""])[0]), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"일정 조회 실패: {e}", title="일정", active="/calendar"), None


def is_calendar_event_post(path):
    """달력 일정 POST 술어 — 동작 이름은 따지지 않는다. 라우트 골든이 `/calendar/event/e1/nope [anon]`·
    `/calendar/event/move/ [anon]` 을 403 으로 박아 두었다(옛 사슬은 토큰을 먼저 재고 모르는 동작을
    404 로 냈다). 토큰 뒤의 동작 가르기는 `calendar_event_post` 가 한다."""
    return path.startswith("/calendar/event/")


def calendar_event_post(path, f, token=""):
    """달력 드래그 저장(이슈 #148 Task 10) — fetch 전용이라 302 없이 평문 'ok'/사유를 그대로 낸다
    (로드맵 간트 드래그와 같은 계약). 저장 목적지는 늘 setting 에서 오고 폼이 못 준다 — 핸들러가 그
    규칙을 지킨다. 상세 화면의 시각·삭제 폼만 back 을 실어 302 로 돌아간다(이슈 #780 spec 3e).
    `move`·`new`·`delete` 밖의 동작은 404 다."""
    import calendar_page as cp
    eid, action = cp.parse_event_path(path)
    if action == "move":
        code, body, loc = cp.handle_event_move(f)
    elif action == "new":
        code, body, loc = cp.handle_event_new(f)
    elif action == "delete":
        code, body, loc = cp.handle_event_delete(eid, f)
    else:
        return _no_path()
    return (302, loc, "redirect") if loc else (code, body, None)


# ── 오늘 화면(홈)·비서·브리핑(이사 커밋 3) ──

def _ctx(name):
    return plugin_registry.CONSOLE_CTX.get(name)


def _peek_agents(max_age=None):
    fn = _ctx("peek_agents")
    return fn(max_age) if fn else (None, None)


def _agents_or_none():
    fn = _ctx("agents_or_none")
    return fn() if fn else (None, "콘솔 밖")


def _load_snapshot():
    fn = _ctx("load_snapshot")
    return fn() if fn else None


def _request_host():
    fn = _ctx("request_host")
    return fn() if fn else ""


def home(path, q, token=""):
    """`/today` — 오늘 화면(2026-08-11 부터 루트였다가 이슈 #1214 로 옮겼다 — 루트는 코어 지금 화면). 인프라
    현황은 /infra. `added` 는 빠른등록 302 가 싣는 방금 담긴 이슈 id(토스트용)라 숫자만
    통과시킨다 — 임의 문자열이 토스트로 화면에 오르면 안 된다."""
    import today
    added_raw = (q.get("added") or [""])[0]
    added = int(added_raw) if added_raw.isdecimal() else None
    try:
        peek = _peek_agents()
        return 200, today.render_today_page(
            token, fresh=_fresh(q), added=added, host=_request_host(),
            snap=_load_snapshot(), agents=peek[0], agents_age=peek[1],
            cal=today.peek_cal()), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"오늘 화면 조회 실패: {e}", title="오늘", active="/today"), None


def now_tiles():
    """조각 자리 `now.tiles`(이슈 #1214 결정 1214.2) — 지금 머리의 신호 띠. 오늘 화면 골격과 같은 함수·같은 재료다."""
    import today
    peek = _peek_agents()
    return today.tiles_row(_load_snapshot(), peek[0], peek[1], today.peek_cal())


def _today_cal(q, fresh):
    import today
    return today.render_cal_fragment(fresh)


def _today_mail(q, fresh):
    import today
    return today.render_mail_fragment(fresh)


def _today_push(q, fresh):
    # 밀지 않은 커밋. **여기가 fragment 인 이유**는 캐시 미적중이
    # `git fetch origin`(상한 60초)을 타기 때문이다 — 골격에서 그리면
    # 오래 안 연 날 첫 화면 한 장이 그 왕복을 통째로 문다. 밀 것이
    # 없으면 빈 응답이고 FRAG_JS 가 자리 카드를 지운다.
    import today
    return today.render_push_fragment()


def _dash_tiles(q, fresh):
    import today
    # 골격이 `…` 로 남긴 칸(세션·일정)을 채워 띠를 통째로 바꿔 낀다.
    # 값 셋을 여기서 다시 모으는 게 계약이다 — 골격이 넘긴 값을
    # 재활용하면 '방금 캐시가 비었다'가 영원히 `…` 로 굳는다.
    # **0라운드만 세션을 묻는다**(재리뷰 Imp 2). 재조회(4·8·16초)는
    # 일정이 아직 안 와서 도는 것이고, 그 간격은 음수 캐시 창(2초)
    # 밖이라 라운드마다 새 ssh 가 된다 — `dispatch.agents` 의
    # timeout 15초가 화면 하나에 다섯 번 붙고, 그동안 조회 락을 쥐어
    # 다른 화면까지 세운다. I6 이 아낀 비용을 그대로 되갚는 꼴이다.
    rnd = (q.get("r") or ["0"])[0]
    rnd = int(rnd) if (rnd.isdecimal() and len(rnd) < 6) else 0
    if rnd:
        # 표시용 지평으로 본다 — 8초로 자르면 2라운드부터 성공한
        # 조회가 "못 물어봄"이 된다(3차 리뷰 C1).
        agents, age = _peek_agents(today.DASH_AGENTS_MAX_AGE)
        # **0라운드가 실패했다면 그 판정을 이어받는다.** 음수 캐시는
        # 2초짜리라 4초 뒤 라운드까지 못 간다 — 실어 나르지 않으면
        # 실패가 "확인 중"으로 되살아난다.
        state = ("failed" if (q.get("s") or [""])[0] == "0"
                 else "known" if agents is not None else "unasked")
    else:
        agents = _agents_or_none()[0]
        age = 0 if agents is not None else None
        state = "known" if agents is not None else "failed"
    return today.dash_tiles(_load_snapshot(), agents,
                            today.peek_cal(), fragment=True,
                            round_no=rnd, sessions=state,
                            sessions_age=age)


def _today_waiting(q, fresh):
    # 「내 차례」 세션까지 넣은 완성본. 기다리는 게 하나도 없으면 빈
    # 문자열이고, FRAG_JS 가 자리 카드를 지운다.
    import today
    agents, _err = _agents_or_none()
    return today.waiting_card(agents, asked=True)


def _today_sessions(q, fresh):
    import today
    agents, err = _agents_or_none()
    return today.render_sessions_fragment(agents, err)


def _assist_cal(q, fresh, token):
    import assist
    return assist.render_cal_fragment(token, fresh)


def _assist_mail(q, fresh, token):
    import assist
    return assist.render_mail_fragment(token, fresh)


def _assist_chat(q, fresh):
    """비서 「채팅」 절(#2348 판 2) — 링크뿐이라 토큰이 필요 없다."""
    import chat
    return chat.render_assist_chat_fragment(fresh)


def _mail_body(path, q, token=""):
    """`/fragment/mail-body?uid=` — uid 는 IMAP 시퀀스 번호라 숫자만. 그 밖은 옛 사슬처럼 없는 주소 404."""
    uid = (q.get("uid") or [""])[0]
    if not uid.isdecimal():
        return 404, ui.not_found_page(path), None

    def body(q2, fresh, tok):
        import assist
        return assist.render_mail_body_fragment(tok, uid)
    return frag_tok(body)(path, q, token)


# 화면 조각 열(옛 `console.fragment_response` 의 google 갈래 아홉, 같은 순서 + 비서 「채팅」 절 #2348) — 이름 → 페이지 함수.
# gcal·gmail 수집이 페이지 렌더를 막던 6.8~10.3초(2026-08-14 실측)를 조각으로 옮겨 온 자리다.
FRAG_ROUTES = {
    "today-cal": frag(_today_cal),
    "today-mail": frag(_today_mail),
    "today-push": frag(_today_push),
    "dash-tiles": frag(_dash_tiles),
    "today-waiting": frag(_today_waiting),
    "today-sessions": frag(_today_sessions),
    "assist-cal": frag_tok(_assist_cal),
    "assist-mail": frag_tok(_assist_mail),
    "assist-chat": frag(_assist_chat),
    "mail-body": _mail_body,
}


def assist_page(path, q, token=""):
    """`/assist` — 비서·메모. 실패는 옛 사슬처럼 안내 화면으로 접는다."""
    import assist
    try:
        return 200, assist.render_assist_page(token, fresh=_fresh(q)), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"비서 페이지 조회 실패: {e}", title="비서·메모",
                                    active="/assist"), None


def assist_mail(path, q, token=""):
    """`/assist/mail/<uid>`(접두 행) — 메일 상세. 숫자만 — IMAP 시퀀스 번호다. 그 외는 경로 장난으로
    보고 404. 본문을 열면 읽음이 되는 GET 이다(의도 — `/notifications/read` 의 선례)."""
    import assist
    uid = path[len("/assist/mail/"):]
    if not uid.isdecimal():
        return 404, ui.message_page("없는 경로", active="/assist"), None
    return 200, assist.render_mail_detail_page(uid), None


def memo_post(path, f, token=""):
    """`POST /memo` — 메모 저장 뒤 비서 화면으로."""
    import assist
    assist.save_memo((f.get("text") or [""])[0])
    return 302, "/assist", "redirect"


# 저장 리포트의 복귀 줄(#760 G6-2) — 바이트를 그대로 내던 경로(/briefing)엔
# 관제소로 돌아갈 길이 없었다(콘솔 머리·레일·하단 탭 0). 폰 알림으로 새 탭에 열면
# 뒤로 가기 기록도 없어 막다른 길이다. 첫 칸이 그 리포트가 속한 목록이다: 브리핑은
# 목록(/briefing)이 있다. (야간·낡음 리포트 자리는 #961 에서 걷었다.)
STORED_BACK = {
    "briefing": (("/briefing", "← 브리핑 목록"), ("/batch", "배치"), ("/", "관제소")),
}

# 날짜 형식은 **URL 정규식 안에 박아 둔다** — 느슨하게
# 풀면 그 즉시 `..` 가 날짜 자리를 차지한다. 슬롯은 일부러 넓게 잡고
# (`[^/]+`) briefing_view_parts 의 화이트리스트 비교로 넘긴다 — task-3-brief.md
# 가 슬롯에 `\w+` 를 금지하고 화이트리스트를 명시로 요구한 이유가 여기 있다:
# 슬롯 쪽은 형식 정규식이 아니라 **명시적 목록**이 유일한 방어선이어야 한다.
_BRIEFING_RE = re.compile(r"^/briefing/(\d{4}-\d{2}-\d{2})/([^/]+)$")

# `/briefing` 목록(§2)이 훑는 창. 하루 슬롯이 최대 2(open·close)라 상한은
# 사실상 28행 — 옛 nightly._nights_before(#742 에서 걷었다)와 같은 논거로
# 디렉터리 목록 + 필터 + 정렬 + 자르기를 쓴다(달력을 거슬러 오르며 훑지 않는다
# — 없는 날마다 헛읽지 않는다).
_BRIEFING_LIST_DAYS = 14


def briefing_view_parts(path):
    """`/briefing/<날짜>/<슬롯>` → (날짜, 슬롯), 어긋나면 (None, None).

    **파일 경로를 입력에서 만들지 않는다** — 날짜·슬롯은 URL 정규식과 화이트리스트로만 통과한다.
    날짜는 URL 정규식이 형식을 이미 걸렀고, 여기서는 `briefing_paths.valid_day`
    로 달력 실존까지 확인한다(`2026-13-99` 는 형식은 통과하고 여기서 걸린다).
    슬롯은 화이트리스트로만 비교한다 — `briefing_paths.SLOTS` 두 값 밖은
    전부 거부다(`../`·`etc`·`Close` 포함)."""
    m = _BRIEFING_RE.match(path or "")
    if not m:
        return None, None
    day, slot = m.group(1), m.group(2)
    if slot not in briefing_paths.SLOTS or not briefing_paths.valid_day(day):
        return None, None
    return day, slot


def _briefing_rows():
    """(날짜, 슬롯) 목록, 최신순 — 실제로 report.html 이 있는 것만.

    디렉터리를 훑을 때 **이름이 날짜 형식인 것만** 본다(비-날짜 이름은 무시).
    `BRIEFING_DIR` 가 아직 없어도(발행이 한 번도 안 돈 머신) 안 죽는다."""
    try:
        names = os.listdir(briefing_paths.BRIEFING_DIR)
    except OSError:
        names = []
    days = sorted((n for n in names if briefing_paths.valid_day(n)),
                 reverse=True)[:_BRIEFING_LIST_DAYS]
    rows = []
    for day in days:
        for slot in briefing_paths.SLOTS:
            if os.path.exists(briefing_paths.report_path(day, slot)):
                rows.append((day, slot))
    return rows


def render_briefing_list():
    """`/briefing` — 날짜 없이 친 사람이 막다른 길을 만나지 않게 하는 목록
    (§2). 없으면 「아직 없다」 한 줄."""
    rows = _briefing_rows()
    if not rows:
        inner = ui.empty("아직 없다")
    else:
        inner = '<div class="rows">' + "".join(
            f'<a class="row" href="{ui.base()}/briefing/{d}/{s}"><div class="row-main">'
            f'<div class="row-name">{ui.esc(d)} · '
            f'{ui.esc(briefing_paths.SLOT_LABEL.get(s, s))}</div></div></a>'
            for d, s in rows) + '</div>'
    body = (f'<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("description")} 브리핑</span>'
            f'</div>{inner}</div>')
    return ui.page("브리핑", body, active="/batch")


def briefing_list(path, q, token=""):
    """`/briefing` — 날짜 없이 친 사람 — 최근 14일치 목록(§2). 콘솔의 보통 페이지(ui.page)라
    REPORT_VIEW_HEADERS 는 안 붙는다 — 그건 리포트 바이트를 그대로 내는 `briefing_view` 몫이다."""
    return 200, render_briefing_list(), None


def briefing_view(path, q, token=""):
    """`/briefing/<날짜>/<슬롯>`(접두 행) — 폰 알림이 들고 오는 주소(이슈 #559 Task 3). 헤더는 이슈
    리포트와 **같은** `REPORT_VIEW_HEADERS` 다(같은 오리진에 뜨는 우리 HTML 이라 CSP 로 스크립트·
    외부요청을 막는다). 넷째 칸 머리(판 G)가 플러그인 GET 어댑터의 `nosniff` 하나를 대신한다."""
    day, slot = briefing_view_parts(path)
    data = None
    if day:
        try:
            with open(briefing_paths.report_path(day, slot), "rb") as f:
                data = f.read()
        except OSError:
            data = None
    if data is None:
        return 404, ui.message_page("없는 브리핑 — 그 날짜·슬롯의 브리핑이 없다",
                                    active="/batch"), None
    return (200, issue_report_view.with_stored_view(data, STORED_BACK["briefing"]),
            "text/html; charset=utf-8", issue_report.REPORT_VIEW_HEADERS)
