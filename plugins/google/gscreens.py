"""google 화면 어댑터(이슈 #1022 판 G) — 옛 콘솔 사슬의 google 갈래를 플러그인 페이지 함수 꼴로 옮겼다.

페이지 함수는 `fn(path, q, token="") -> (code, body, ctype[, headers])` 다(`plugin_registry.Page`).
화면 모듈은 가능하면 함수 안에서 import 한다(`assist` 는 여기서 늘 함수 안이다). `plugin.py` 가 머리에서
싣는 `chat` 은 `assist` 를 끌어오므로 모든 화면 모듈이 지연이라는 뜻은 아니고, 지키는 선은 하나다 —
머지 워커 프로세스(`merge_worker.py` 가 `__main__`)가 채팅 프롬프트 조각을 지연 적재하며 `plugin.py` 를 실을 때
`console` 사슬과 `merge_worker` 를 부르는 화면 모듈을 머리에서 끌지 않는다. 끌면 `merge_worker` 의 두 번째 사본이
생긴다(옛 오늘 화면 `today` 가 그랬다). 머리에서 싣는 것은 경로 규약뿐인 `briefing_paths` 와 핵심 모듈뿐이고,
그물은 `console` 이 적재되지 않았는지를 잰다(`plugins/google/tests/test_today_plugin.py::test_headless_load_does_not_import_console`).

감싸개 셋:
- `frag(fn)` — 화면 조각(`/fragment/<이름>`). `fn(q, fresh) -> html`. 예외는 옛
  `console.fragment_response` 처럼 카드 공용 alert 조각으로 접는다(로더 `ui.FRAG_JS` 가 그대로 카드
  자리에 꽂는다). 대화 창에 끼우는 조각(`chat-older`)은 실패도 제 모양으로 내므로 여기까지 안 온다.
- `frag_tok(fn)` — `frag` 와 같되 `fn(q, fresh, token)`(폼에 토큰을 심는 비서 카드).
- `form(handler)` — 폼 POST. `handler(form) -> (code, body, loc)` 를 판 E 의 리다이렉트 응답
  `(302, loc, "redirect")` 나 `(code, body, None)` 으로 바꾼다. 토큰 검사는 콘솔의 POST 어댑터가 한다.

달력 모듈 `calendar_page` 는 함수 안에서 `cp` 로 부른다(옛 `/calendar` 화면 함수는 #2348 판 3 으로 걷었다).

옛 홈(오늘 화면)은 콘솔 프로세스 상태를 콘솔 문맥 `plugin_registry.CONSOLE_CTX` 로 받았다. 그 화면과 함께
문맥 키가 걷혔다(#2348 판 4) — 이 모듈은 콘솔 문맥을 읽지 않는다."""
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys
import urllib.parse

import briefing_paths
import issue_report
import issue_report_view
import tracker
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


def _no_path():
    return 404, ui.message_page("없는 경로", active="/plan"), None


def calendar_event(path, q, token=""):
    """`/calendar/event/<eid>`(접두 행) — JS 가 죽어도 열리는 일정 상세 폴백. 빈 eid 와 `/` 가 든 eid
    는 옛 사슬과 같은 404 화면이다(라우트 골든 `/calendar/event/`, `/calendar/event/a/b`)."""
    import calendar_page as cp
    eid = path[len("/calendar/event/"):]
    if not eid or "/" in eid:
        return _no_path()
    try:
        return 200, cp.render_event_page(urllib.parse.unquote(eid), token, back=(q.get("back") or [""])[0]), None
    except Exception as e:  # noqa: BLE001
        return 200, ui.message_page(f"일정 조회 실패: {e}", title="일정", active="/plan"), None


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


# ── 비서·브리핑(이사 커밋 3 — 옛 오늘 화면은 #2348 판 4 로 걷었다) ──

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


# 화면 조각 열(비서 일정·메일·채팅 절과 메일 본문 — 옛 오늘 조각 여섯은 #2348 판 4 로 걷었다) — 이름 → 페이지 함수.
# gcal·gmail 수집이 페이지 렌더를 막던 6.8~10.3초(2026-08-14 실측)를 조각으로 옮겨 온 자리다.
FRAG_ROUTES = {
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


# 브리핑 세 단의 시한(초, 이슈 #20676). 몸통은 `briefing.py` 를 자식으로 돌린다 — 수집은 저장소 git 과 휴일 가드로
# 수십 초가 걸리고 리포트 조립까지 콘솔 프로세스에 실을 일이 아니다. `bin/briefing` 은 가장 긴 것보다 오래 기다린다.
BRIEFING_RUNS = {"collect": 240, "note": 30, "publish": 120}


def briefing_run(path, f, token=""):
    """`POST /briefing/run/<collect|note|publish>` — 배치 세션이 `bin/briefing` 으로 청한다. 답은 자식의
    `{"rc", "out", "err"}` 이고 명령이 그대로 옮긴다. 폼에서 온 글은 `note` 의 표준 입력으로만 간다.

    (날짜, 슬롯, 명령)마다 자식은 하나다 — 부른 쪽이 먼저 끊겨도 자식은 돌고, 겹치면 알림이 두 번 간다. 잠금은 자식이 물려받아
    콘솔이 죽어도 자식이 사는 동안 잡혀 있고 자식이 죽으면 풀린다."""
    name = path.rsplit("/", 1)[1]
    slot = (f.get("slot") or [""])[0]
    if slot not in briefing_paths.SLOTS:
        return 400, "모르는 슬롯", "text/plain; charset=utf-8"
    argv = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "briefing.py"), name, "--slot", slot]
    if name == "collect":
        argv.append("--json")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", WATCHDOG_BRIEFING_DIR=briefing_paths.BRIEFING_DIR,
               WATCHDOG_TRACKER_DB=tracker.DB_PATH)
    try:
        d = briefing_paths.slot_dir(datetime.date.today().isoformat(), slot)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{name}.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = subprocess.run(argv, input=(f.get("text") or [""])[0] if name == "note" else "", env=env,
                               capture_output=True, encoding="utf-8", errors="replace", timeout=BRIEFING_RUNS[name],
                               pass_fds=(lock.fileno(),))
        got = {"rc": r.returncode, "out": r.stdout, "err": r.stderr}
    except BlockingIOError:
        got = {"rc": 1, "out": "", "err": f"오류: 앞 것이 돈다 — 같은 {name} 이 아직 안 끝났다\n"}
    except subprocess.TimeoutExpired:
        got = {"rc": 1, "out": "", "err": f"오류: {name} 이 시한 {BRIEFING_RUNS[name]}초를 넘겼다\n"}
    except OSError as e:
        got = {"rc": 1, "out": "", "err": f"오류: {name} 을 못 띄웠다: {e}\n"}
    return 200, json.dumps(got, ensure_ascii=False), "application/json; charset=utf-8"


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
