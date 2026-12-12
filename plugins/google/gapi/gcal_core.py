"""gcal 순수 로직 — 구글 API·네트워크 import 금지.

이 파일이 구글 의존을 갖는 순간 왓치독 테스트 스위트(시스템 python3)에서
import 가 깨진다. API 호출·OAuth 는 전부 gcal.py 쪽이다.
"""
import argparse
import os

# 쓰기까지 필요한 권한 집합. `calendar.app.created` 하나가
# calendars.insert · events.insert · events.patch · events.list 를 덮고,
# **앱이 만든 캘린더에만** 유효하다 — 공유 중인 개인 캘린더를 이 경로로는
# 건드릴 수 없다는 뜻이라, 격리가 코드 규율이 아니라 구글의 강제가 된다.
# (2026-08-24 Calendar API discovery 문서 실측)
SCOPES = (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.app.created",
)


def missing_scopes(granted):
    """아직 부여되지 않은 권한. 순서는 SCOPES 순서를 따른다(메시지 안정)."""
    have = set(granted or ())
    return [s for s in SCOPES if s not in have]


# 동의 명령의 스크립트 자리 — 이 파일 옆의 gcal.py. gapi 는 google venv 에서 `config` 없이 돌아
# 관제소 위치 상수를 못 싣는다(이슈 #1052 판 C).
_GCAL_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gcal.py")


def scope_help(missing):
    """사람이 읽고 곧장 행동할 수 있는 안내. 무엇이 없고 무엇을 치면 되는지
    둘 다 든다 — 둘 중 하나만 있으면 게이트가 벽이 된다."""
    home = os.environ.get("WATCHDOG_HOME") or "~/.watchdog"   # 안내 글이라 기본은 펼치지 않은 글자
    lines = ["권한이 모자랍니다. 아래 scope 가 아직 없습니다:"]
    lines += [f"  - {s}" for s in missing]
    lines += [
        "",
        "브라우저가 있는 자리에서 다음을 실행해 다시 동의해 주세요:",
        f"  {home}/google/venv/bin/python {_GCAL_PY} auth",
        "  (실행기가 다른 자리면 WATCHDOG_GOOGLE_PY 의 python 으로 — 판 F)",
    ]
    return "\n".join(lines)


# 브라우저 없는 자리(SSH 로 붙은 서버)에서 동의를 받을 때 쓰는 고정 포트.
# **고정이어야 한다** — 구글 데스크톱 클라이언트는 리다이렉트를
# `http://localhost:<포트>` 로만 받으므로, 브라우저가 있는 기기의 localhost 를
# 이 포트로 터널링해 둬야 콜백이 돌아온다. 포트가 매번 바뀌면 터널을 못 판다.
DEFAULT_AUTH_PORT = 9876


def pick_auth_port(env_val, has_browser):
    """동의 서버가 설 포트. 브라우저가 있으면 0(빈 포트 아무거나)이면 되지만,
    없으면 터널 대상이라 반드시 고정값이어야 한다."""
    if env_val:
        try:
            return int(env_val)
        except (TypeError, ValueError):
            pass
    return 0 if has_browser else DEFAULT_AUTH_PORT


def headless_auth_hint(port, host):
    """브라우저가 없는 자리에서 사람이 무엇을 해야 하는지. 아래 URL 을 열라는
    말만으로는 안 된다 — 콜백이 **여는 쪽 기기의 localhost** 로 돌아오므로
    터널이 없으면 마지막 단계에서 조용히 실패한다."""
    return (
        f"이 기기엔 브라우저가 없습니다. 동의 서버를 localhost:{port} 에 세웁니다.\n"
        f"브라우저가 있는 기기에서 **먼저** 터널을 파세요(콜백이 그 기기의\n"
        f"localhost 로 돌아옵니다):\n"
        f"    ssh -N -L {port}:localhost:{port} {host}\n"
        f"그 다음 아래 URL 을 그 기기의 브라우저에서 여세요."
    )


# 관제소가 만든 이벤트임을 구글 쪽에 남기는 표식. **로컬 추측이 아니라 이 값이
# 소유권의 근거다** — 표식 없는 이벤트는 사람이 폰의 구글 캘린더 앱에서 직접
# 만든 것일 수 있고, 그걸 우리 것으로 오인하면 조정이 남의 일정을 지운다.
ESQ_MARK = "esq"
ESQ_ISSUE = "esq_issue"
ESQ_CAT = "esq_cat"


def _private(ev):
    return ((ev.get("extendedProperties") or {}).get("private") or {})


def owned_of(ev):
    """관제소가 만든 이벤트인가 — 구글이 돌려준 표식으로만 판정한다."""
    return _private(ev).get(ESQ_MARK) == "1"


def _issue_id_of(ev):
    try:
        return int(_private(ev).get(ESQ_ISSUE))
    except (TypeError, ValueError):
        return None


def to_record(ev, cal_id):
    """구글 이벤트 → 미러 레코드(cal_event 한 행).

    종일 판별은 `start.date` 유무다 — 시각 일정은 `start.dateTime` 으로 온다.
    이 둘을 뭉치면 종일 일정이 자정 0분 블록으로 그려진다.

    빠진 필드에 관대하다: 취소된 일정은 start/end 없이 오고 제목 없는 일정도
    실제로 온다. KeyError 하나가 동기화 한 사이클을 통째로 죽이면 안 된다."""
    start, end = ev.get("start") or {}, ev.get("end") or {}
    return {
        "id": ev["id"],
        "cal_id": cal_id,
        "title": ev.get("summary") or "(제목 없음)",
        "start_at": start.get("date") or start.get("dateTime") or "",
        "end_at": end.get("date") or end.get("dateTime") or "",
        "allday": 1 if "date" in start else 0,
        "location": ev.get("location") or "",
        "body": ev.get("description") or "",
        "category": _private(ev).get(ESQ_CAT, ""),
        "issue_id": _issue_id_of(ev),
        "owned": 1 if owned_of(ev) else 0,
        "etag": ev.get("etag") or "",
    }


def build_parser():
    """argparse 파서 조립 — 원래 `gcal.py:main()` 안에 있던 것을 여기로
    옮겼다(독립 리뷰 C1). 구글 의존이 없어 왓치독 테스트 스위트(시스템
    python3)에서 그대로 import 해, calsync.py 가 실제로 만드는 argv 를
    subprocess 없이 이 파서에 통과시켜 볼 수 있다 — `delete` 서브커맨드에
    없는 `--json` 을 계속 실어 보내던 결함(모든 삭제 push 가 exit 2 로
    영구 재시도)이 그렇게 잡혔다."""
    parser = argparse.ArgumentParser(description="Google Calendar CLI")
    sub = parser.add_subparsers(dest="command")

    # auth
    sub.add_parser("auth", help="Google 계정 인증")

    # list
    p_list = sub.add_parser("list", help="일정 목록")
    p_list.add_argument("--from", dest="date_from", help="시작일 (YYYY-MM-DD)")
    p_list.add_argument("--to", dest="date_to", help="종료일 (YYYY-MM-DD)")
    p_list.add_argument("--days", type=int, default=7, help="조회 기간 (기본 7일)")
    p_list.add_argument("--limit", type=int, default=100, help="최대 건수")
    p_list.add_argument("--with-id", action="store_true",
                        help="이벤트 id 도 출력 (삭제 대상 지목용)")

    # today
    p_today = sub.add_parser("today", help="오늘 일정")
    p_today.add_argument("--with-id", action="store_true",
                         help="이벤트 id 도 출력 (삭제 대상 지목용)")

    # search
    p_search = sub.add_parser("search", help="키워드 검색")
    p_search.add_argument("query", help="검색어")
    p_search.add_argument("--days-back", type=int, default=30, help="과거 검색 범위 (일)")
    p_search.add_argument("--days-forward", type=int, default=30, help="미래 검색 범위 (일)")
    p_search.add_argument("--limit", type=int, default=50, help="최대 건수")
    p_search.add_argument("--with-id", action="store_true",
                          help="이벤트 id 도 출력 (삭제 대상 지목용)")

    # rooms
    p_rooms = sub.add_parser("rooms", help="회의실 예약 현황 / 빈 시간대")
    p_rooms.add_argument("--date", help="조회일 (YYYY-MM-DD, 기본 오늘)")

    # create
    p_create = sub.add_parser("create", help="일정 생성")
    p_create.add_argument("--title", required=True, help="일정 제목")
    p_create.add_argument("--start", required=True, help="시작 (YYYY-MM-DD HH:MM 또는 YYYY-MM-DD)")
    p_create.add_argument("--end", help="종료 (미지정 시 1시간 후)")
    p_create.add_argument("--location", help="장소")
    p_create.add_argument("--description", help="설명")
    p_create.add_argument("--allday", action="store_true", help="종일 일정")

    # delete — 삭제는 되돌릴 수 없어 --yes 를 명시해야 실제로 지운다(기본은 대상 표시만)
    p_delete = sub.add_parser("delete", help="일정 삭제")
    p_delete.add_argument("--id", required=True,
                          help="이벤트 id (list/search 에 --with-id 로 확인)")
    p_delete.add_argument("--yes", action="store_true",
                          help="실제로 삭제 (없으면 대상만 보여주고 끝)")

    p_upd = sub.add_parser("update", help="일정 수정")
    p_upd.add_argument("--id", required=True)
    p_upd.add_argument("--cal")
    p_upd.add_argument("--title")
    p_upd.add_argument("--start")
    p_upd.add_argument("--end")
    p_upd.add_argument("--allday", action="store_true")
    p_upd.add_argument("--json", action="store_true")

    p_create.add_argument("--issue", type=int, help="이어지는 이슈 번호")
    for _p in (p_list, p_create):
        _p.add_argument("--json", action="store_true", help="기계용 JSON 출력")

    p_cals = sub.add_parser("calendars", help="캘린더 목록·생성")
    p_cals.add_argument("sub", choices=("list", "create"))
    p_cals.add_argument("--name", help="create 시 캘린더 이름")
    p_cals.add_argument("--json", action="store_true", help="기계용 JSON 출력")

    # 캘린더 선택 — 모든 서브커맨드가 받는다. 읽기는 안 주면 primary,
    # 쓰기는 _write_cal 이 부재를 거부한다(기본값을 두지 않는 것이 계약).
    for _p in (p_delete, p_upd):
        _p.add_argument("--force", action="store_true",
                        help="관제소가 만들지 않은 일정도 고치거나 지운다")
    for _p in (p_create, p_delete, p_upd):
        _p.add_argument("--allow-primary", action="store_true",
                        help="공유 중인 개인 캘린더에 쓰는 것을 승인")
    for _p in (p_list, p_today, p_search, p_create, p_delete):
        _p.add_argument("--cal", help="캘린더 ID(기본: primary, 쓰기는 필수)")

    return parser
