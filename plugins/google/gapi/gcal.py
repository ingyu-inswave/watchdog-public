#!/usr/bin/env python3
"""Google Calendar CLI - 일정 조회/생성 도구

사용법:
  gcal.py auth                         # 최초 인증 (브라우저 열림)
  gcal.py list                         # 오늘~7일 일정
  gcal.py list --days 14               # 오늘~14일 일정
  gcal.py list --from 2026-04-03 --to 2026-04-09  # 기간 지정
  gcal.py today                        # 오늘 일정
  gcal.py search "회의"                # 키워드 검색 (기본 30일)
  gcal.py create --title "회의" --start "2026-04-10 14:00" --end "2026-04-10 15:00"
  gcal.py list --with-id                # 삭제하려면 id 가 필요하다
  gcal.py delete --id <eventId>         # 대상만 확인 (안 지움)
  gcal.py delete --id <eventId> --yes   # 실제 삭제

사전 설정:
  1. Google Cloud Console에서 프로젝트 생성
  2. Calendar API 활성화
  3. OAuth 2.0 클라이언트 ID 생성 (데스크톱 앱)
  4. credentials.json 다운로드 → ~/.watchdog/google/credentials.json
     (옛 자리 ~/.claude/tools/gmail/gcal_credentials.json 도 읽는다 — gpaths.py)
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import gcal_core
import gpaths

# scope 정본은 gcal_core 하나다 — 여기에 다시 나열하면 둘이 갈리고,
# 갈린 쪽은 토큰 만료 시점에야 티가 난다(plugins/google/tests/test_gcal_core.py 가 막는다).
SCOPES = list(gcal_core.SCOPES)

# 비밀값과 토큰은 스크립트 옆이 아니라 상태 자리에 있다(판 F) — 자리 규칙은 gpaths.py.
CREDENTIALS_PATH = gpaths.credentials_path()
TOKEN_PATH = gpaths.state_path("gcal_token.json")

KST = timezone(timedelta(hours=9))

# 지금 실행이 `auth` 인가 — 권한 게이트를 자기 자신에게 걸지 않으려는 표식.
# main() 이 파서를 돌기 전에 정해야 한다(get_credentials 가 그 전에도 불린다).
_AUTH_CMD = len(sys.argv) > 1 and sys.argv[1] == "auth"


def _read_cal(args):
    """읽기 대상 캘린더. 안 주면 primary — 읽기는 개인 캘린더도 허용한다
    (달력 겹쳐보기가 그 권한으로 돈다)."""
    return getattr(args, "cal", None) or "primary"


def _write_cal(args):
    """쓰기 대상 캘린더. **기본값이 없다.**

    폴백을 두면 인자를 빠뜨린 스크립트가 공유 중인 개인 캘린더에 쓴다 —
    되돌릴 수 없는 동작이라 기본값 대신 거부를 택한다(cmd_delete 의 dry-run
    기본값과 같은 논거). scope(calendar.app.created)가 경계를 강제하지만
    토큰엔 calendar.events 도 남아 있어(assist 의 일정 만들기 폼) scope 만으로는
    완전 격리가 아니다 — 그물이 plugins/google/tests/test_cal_write_net.py 다."""
    cal = getattr(args, "cal", None)
    if not cal:
        print("--cal <캘린더ID> 가 필요합니다 — 쓰기는 대상을 명시해야 합니다.",
              file=sys.stderr)
        sys.exit(2)
    # primary 는 공유 중인 개인 캘린더다. **한 번 더 명시를 요구한다** —
    # 그러면 "개인 캘린더에 쓴다" 가 소스에서 grep 되는 사실이 되고, 의도된
    # 경로(assist 의 일정 만들기 폼)와 실수로 흘러든 경로가 갈린다.
    if cal == "primary" and not getattr(args, "allow_primary", False):
        print("primary 는 공유 중인 개인 캘린더입니다 — 정말 거기 쓰려면 "
              "--allow-primary 를 함께 주세요.", file=sys.stderr)
        sys.exit(2)
    return cal


def _has_browser():
    """이 기기에서 브라우저를 띄울 수 있나. 서버에 SSH 로 붙어 있으면 아니다 —
    그 경우 동의 URL 을 사람에게 넘기고 콜백은 터널로 받는다."""
    import webbrowser
    try:
        webbrowser.get()
        return True
    except webbrowser.Error:
        return False


def _run_consent():
    """브라우저 동의 창을 띄워 **새 토큰을 받는다.** 저장은 호출자 몫이다.

    클라이언트 파일이 없으면 무엇을 해야 하는지 말하고 멈춘다 — 이 경로는
    사람이 손으로 준비해야 하는 자리라 조용히 실패하면 안 된다."""
    if not os.path.exists(CREDENTIALS_PATH):
        print(f"OAuth 클라이언트 파일이 없습니다: {CREDENTIALS_PATH}")
        print()
        print("설정 방법:")
        print("  1. https://console.cloud.google.com 에서 프로젝트 생성")
        print("  2. Calendar API 활성화")
        print("  3. OAuth 2.0 클라이언트 ID 생성 (데스크톱 앱)")
        print(f"  4. credentials.json 다운로드 → {CREDENTIALS_PATH}")
        sys.exit(1)
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
    has_browser = _has_browser()
    port = gcal_core.pick_auth_port(os.environ.get("GCAL_AUTH_PORT"), has_browser)
    if not has_browser:
        # 서버에 SSH 로 붙어 있는 자리다. 옛 구현은 여기서
        # `webbrowser.Error: could not locate runnable browser` 로 죽었다.
        import socket
        print(gcal_core.headless_auth_hint(port, socket.gethostname()),
              file=sys.stderr)
        print(file=sys.stderr)
    return flow.run_local_server(port=port, open_browser=has_browser)


def _save_token(creds):
    gpaths.ensure_parent(TOKEN_PATH)
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())
    os.chmod(TOKEN_PATH, 0o600)


def get_credentials():
    """저장된 토큰을 로드하거나, 없으면 인증 플로우 실행."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        # `from_authorized_user_file` 은 **코드의** SCOPES 를 토큰에 얹을 뿐,
        # 실제로 부여됐는지는 보지 않는다. 그대로 두면 새 scope 가 필요한
        # 호출만 403 으로 떨어지다가, 토큰이 만료되는 순간 refresh 가
        # "Scope has changed" 로 터져 `/`·`/assist` 의 일정 카드까지 함께
        # 죽는다 — 늘린 시점이 아니라 한참 뒤에. 그래서 여기서 묻고 멈춘다.
        # `auth` 는 예외다: 재동의로 이 상태를 푸는 유일한 길이라, 게이트가
        # 그것까지 막으면 회복 수단이 없어진다.
        if not _AUTH_CMD:
            try:
                granted = json.load(open(TOKEN_PATH)).get("scopes")
            except (OSError, ValueError):
                granted = None
            missing = gcal_core.missing_scopes(granted)
            if missing:
                print(gcal_core.scope_help(missing), file=sys.stderr)
                sys.exit(2)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = _run_consent()

        gpaths.ensure_parent(TOKEN_PATH)
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
        os.chmod(TOKEN_PATH, 0o600)

    return creds


def get_service():
    creds = get_credentials()
    return build("calendar", "v3", credentials=creds)


def _one_line(text):
    """개행을 없애고 첫 줄만 남긴다. 줄 단위 출력에 남의 텍스트를 실을 때 쓴다."""
    return (text or "").splitlines()[0].strip() if (text or "").strip() else ""


def format_event(event, with_id=False):
    """이벤트를 읽기 좋은 문자열로 포맷.

    `with_id` 는 `    id: <eventId>` 줄을 덧붙인다 — 삭제하려면 대상을 지목할 수단이
    필요한데, 기본 출력에 넣으면 사람이 읽는 목록이 지저분해지고 이 형식을 파싱하는
    관제소(assist.parse_calendar)의 기존 동작도 바뀐다. 그래서 옵션으로 둔다."""
    start = event["start"].get("dateTime", event["start"].get("date", ""))
    end = event["end"].get("dateTime", event["end"].get("date", ""))
    # summary·location 은 **남이 보낸 초대**에서 온다. 이 출력은 줄 단위
    # 프로토콜(관제소 assist.parse_calendar 가 읽는다)이라, 개행이 섞이면
    # 가짜 일정 행을 화면에 심을 수 있다 — 진짜 일정이 id 를 잃어 삭제 버튼이
    # 사라지는 부작용까지 따라온다(2026-08-11 실측). description 만 첫 줄로
    # 자르고 있었는데 같은 처리가 이 둘에 없었다.
    summary = _one_line(event.get("summary", "(제목 없음)"))
    location = _one_line(event.get("location", ""))
    status = event.get("status", "")

    # 시간 파싱
    if "T" in start:
        dt_start = datetime.fromisoformat(start)
        dt_end = datetime.fromisoformat(end)
        time_str = f"{dt_start.strftime('%Y-%m-%d %H:%M')} ~ {dt_end.strftime('%H:%M')}"
    else:
        time_str = f"{start} (종일)"

    lines = [f"  [{time_str}] {summary}"]
    if location:
        lines.append(f"    장소: {location}")

    # 참석자
    attendees = event.get("attendees", [])
    if attendees:
        names = [a.get("displayName") or a.get("email", "") for a in attendees[:5]]
        extra = f" 외 {len(attendees) - 5}명" if len(attendees) > 5 else ""
        lines.append(f"    참석: {', '.join(names)}{extra}")

    # 설명 (첫 줄만)
    desc = event.get("description", "")
    if desc:
        first_line = desc.split("\n")[0][:80]
        lines.append(f"    메모: {first_line}")

    if with_id:
        lines.append(f"    id: {event.get('id', '')}")

    return "\n".join(lines)


def cmd_auth(args):
    """인증 실행 — **항상 새로 동의를 받는다.**

    옛 구현은 `get_credentials()` 만 불렀는데, 그 함수는 토큰이 아직 안
    만료됐으면 흐름을 안 돌리고 그대로 돌려준다. 그래서 scope 를 늘린 뒤
    auth 를 쳐도 **브라우저가 안 뜨는데 "인증 완료" 가 찍혔다**(2026-08-24
    실측 — 사용자가 두 번 헛돌았다. 토큰 mtime 이 안 바뀐 것이 증거였다).
    재동의가 이 명령의 존재 이유이므로 기존 토큰을 보지 않는다.

    부여된 scope 를 찍는다 — "인증 완료" 한 줄은 그 거짓 성공과 구분이 안 된다.
    """
    creds = _run_consent()
    granted = sorted(creds.scopes or ())
    missing_now = gcal_core.missing_scopes(granted)
    if missing_now:
        # **저장 전에 막는다.** 동의 화면에서 체크를 하나 빼고 온 경우
        # 멀쩡하던 기존 토큰이 부족한 토큰으로 덮여, 다른 모든 명령이
        # 게이트에 걸린다(회복은 auth 재실행뿐이지만 그 사이가 통째로 죽는다).
        print("동의가 모자랍니다 — 기존 토큰을 그대로 둡니다.", file=sys.stderr)
        for sc in missing_now:
            print(f"  - {sc}", file=sys.stderr)
        sys.exit(2)
    _save_token(creds)
    print("인증 완료. 토큰이 저장되었습니다.")
    print(f"부여된 scope {len(granted)}개:")
    for sc in granted:
        print(f"  - {sc}")



def cmd_calendars(args):
    """캘린더 목록·생성.

    생성은 `calendar.app.created` scope 로 만드는 **보조 캘린더**라 개인
    캘린더와 물리적으로 갈린다 — 그 scope 는 앱이 만든 캘린더에만 유효하다.

    시간대를 Asia/Seoul 로 못박는다. 안 주면 구글 계정 기본을 따르는데, 그게
    KST 가 아니면 종일 일정의 날짜가 하루 밀린다."""
    service = get_service()
    if args.sub == "list":
        rows = [{"id": it["id"], "summary": it.get("summary", ""),
                 "primary": bool(it.get("primary"))}
                for it in service.calendarList().list().execute().get("items", [])]
        if args.json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for r in rows:
                mark = "  (기본)" if r["primary"] else ""
                print(f'{r["id"]}  {r["summary"]}{mark}')
        return

    if not args.name:
        print("--name <이름> 이 필요합니다.", file=sys.stderr)
        sys.exit(2)
    cal = service.calendars().insert(
        body={"summary": args.name, "timeZone": "Asia/Seoul"}).execute()
    out = {"id": cal["id"], "summary": cal.get("summary", "")}
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f'만들었습니다: {out["summary"]}')
        print(f'  id: {out["id"]}')


def cmd_list(args):
    """기간 내 일정 조회."""
    service = get_service()

    now = datetime.now(KST)
    if args.date_from:
        time_min = datetime.strptime(args.date_from, "%Y-%m-%d").replace(tzinfo=KST)
    else:
        time_min = now.replace(hour=0, minute=0, second=0, microsecond=0)

    if args.date_to:
        time_max = datetime.strptime(args.date_to, "%Y-%m-%d").replace(
            hour=23, minute=59, second=59, tzinfo=KST)
    else:
        time_max = time_min + timedelta(days=args.days)

    events_result = service.events().list(
        calendarId=_read_cal(args),
        timeMin=time_min.isoformat(),
        timeMax=time_max.isoformat(),
        maxResults=args.limit,
        singleEvents=True,
        orderBy="startTime",
    ).execute()

    events = events_result.get("items", [])
    if getattr(args, "json", False):
        cal = _read_cal(args)
        print(json.dumps([gcal_core.to_record(e, cal) for e in events],
                         ensure_ascii=False))
        return
    if not events:
        print(f"일정 없음 ({time_min.strftime('%Y-%m-%d')} ~ {time_max.strftime('%Y-%m-%d')})")
        return

    print(f"일정 ({time_min.strftime('%Y-%m-%d')} ~ {time_max.strftime('%Y-%m-%d')}) — {len(events)}건")
    print()

    current_date = None
    for event in events:
        start = event["start"].get("dateTime", event["start"].get("date", ""))
        event_date = start[:10]
        if event_date != current_date:
            current_date = event_date
            dt = datetime.strptime(event_date, "%Y-%m-%d")
            weekday = ["월", "화", "수", "목", "금", "토", "일"][dt.weekday()]
            print(f"── {event_date} ({weekday}) ──")

        print(format_event(event, with_id=getattr(args, "with_id", False)))
        print()


def cmd_today(args):
    """오늘 일정."""
    args.date_from = datetime.now(KST).strftime("%Y-%m-%d")
    args.date_to = args.date_from
    args.days = 1
    args.limit = 50
    cmd_list(args)


def cmd_search(args):
    """키워드로 일정 검색."""
    service = get_service()

    now = datetime.now(KST)
    time_min = now - timedelta(days=args.days_back)
    time_max = now + timedelta(days=args.days_forward)

    events_result = service.events().list(
        calendarId=_read_cal(args),
        timeMin=time_min.isoformat(),
        timeMax=time_max.isoformat(),
        q=args.query,
        maxResults=args.limit,
        singleEvents=True,
        orderBy="startTime",
    ).execute()

    events = events_result.get("items", [])
    if not events:
        print(f'"{args.query}" 검색 결과 없음')
        return

    print(f'"{args.query}" 검색 결과 — {len(events)}건')
    print()
    for event in events:
        print(format_event(event, with_id=getattr(args, "with_id", False)))
        print()


ROOM_CALENDARS = {
    "A": "c_18800rtbkb1tqhtllonim9po8uupe@resource.calendar.google.com",
    "W": "c_18821un3v8bsegpal46hj1u0hqaes@resource.calendar.google.com",
    "P": "c_18877k00qslg6iu4g20qhfkh7c9v0@resource.calendar.google.com",
    "M": "c_1884g74s19riehlmla3oabef8p3e4@resource.calendar.google.com",
}

ROOM_NAMES = {
    "A": "본사-20-A회의실(AI) (12인)",
    "W": "본사-20-W회의실(WebSquare) (6인)",
    "P": "본사-20-P회의실(ProWorks) (6인)",
    "M": "본사-20-M회의실(Matrix) (6인)",
}


def cmd_rooms(args):
    """회의실 예약 현황 및 빈 시간대 조회."""
    service = get_service()

    now = datetime.now(KST)
    if args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=KST)
    else:
        target_date = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # 업무 시간 범위 (09:00 ~ 18:00)
    day_start = target_date.replace(hour=9, minute=0)
    day_end = target_date.replace(hour=18, minute=0)

    # FreeBusy API로 전체 회의실 한 번에 조회
    body = {
        "timeMin": day_start.isoformat(),
        "timeMax": day_end.isoformat(),
        "items": [{"id": cal_id} for cal_id in ROOM_CALENDARS.values()],
    }
    freebusy = service.freebusy().query(body=body).execute()

    weekday = ["월", "화", "수", "목", "금", "토", "일"][target_date.weekday()]
    print(f"회의실 현황 — {target_date.strftime('%Y-%m-%d')} ({weekday}) 09:00~18:00")
    print()

    for key in ["A", "W", "P", "M"]:
        cal_id = ROOM_CALENDARS[key]
        name = ROOM_NAMES[key]
        busy_list = freebusy["calendars"][cal_id].get("busy", [])

        print(f"■ {name}")

        if not busy_list:
            print("  종일 비어있음")
            print()
            continue

        # 예약된 시간대 표시 (UTC→KST 변환)
        busy_slots = []
        for slot in busy_list:
            s = datetime.fromisoformat(slot["start"]).astimezone(KST)
            e = datetime.fromisoformat(slot["end"]).astimezone(KST)
            # 업무시간 밖이면 무시
            if e <= day_start or s >= day_end:
                continue
            s = max(s, day_start)
            e = min(e, day_end)
            busy_slots.append((s, e))
            print(f"  🔴 {s.strftime('%H:%M')}~{e.strftime('%H:%M')} 예약됨")

        # 빈 시간대 계산
        free_slots = []
        prev_end = day_start
        for s, e in sorted(busy_slots):
            if s > prev_end:
                free_slots.append((prev_end, s))
            prev_end = max(prev_end, e)
        if prev_end < day_end:
            free_slots.append((prev_end, day_end))

        if free_slots:
            for s, e in free_slots:
                duration = int((e - s).total_seconds() / 60)
                print(f"  🟢 {s.strftime('%H:%M')}~{e.strftime('%H:%M')} 비어있음 ({duration}분)")
        print()


def cmd_create(args):
    """일정 생성."""
    service = get_service()

    event_body = {"summary": args.title}

    if args.allday:
        event_body["start"] = {"date": args.start}
        event_body["end"] = {"date": args.end or args.start}
    else:
        start_dt = datetime.strptime(args.start, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        if args.end:
            end_dt = datetime.strptime(args.end, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        else:
            end_dt = start_dt + timedelta(hours=1)
        event_body["start"] = {"dateTime": start_dt.isoformat()}
        event_body["end"] = {"dateTime": end_dt.isoformat()}

    if args.location:
        event_body["location"] = args.location
    if args.description:
        event_body["description"] = args.description

    # 소유권 표식 — 조정(reconciliation)이 "우리가 만든 것"만 고치고 지우는
    # 근거다. 이게 없으면 사람이 구글 앱에서 만든 일정을 우리 것으로 오인한다.
    if not getattr(args, "allow_primary", False):
        private = {gcal_core.ESQ_MARK: "1"}
        if getattr(args, "issue", None):
            private[gcal_core.ESQ_ISSUE] = str(args.issue)
        event_body["extendedProperties"] = {"private": private}

    event = service.events().insert(calendarId=_write_cal(args),
                                   body=event_body).execute()
    if getattr(args, "json", False):
        print(json.dumps(gcal_core.to_record(event, _write_cal(args)),
                         ensure_ascii=False))
        return
    print(f"일정 생성 완료: {event.get('summary')}")
    print(f"  링크: {event.get('htmlLink')}")


def _require_owned(service, cal, eid, args):
    """전용 캘린더에서 고치거나 지우기 전에 **구글에게** 소유권을 묻는다.

    `calsync.pending_push` 의 `owned=1` SQL 이 유일한 방벽이면 그물이 한 겹이다.
    단계 2의 peek 카드([편집][삭제])는 화면 핸들러가 이 CLI 를 직접 부르므로 그
    SQL 을 안 지난다 — 그 경로가 생기기 전에 여기서도 닫는다(리뷰 I-5).

    개인 캘린더(--allow-primary)는 면제다: 거기 일정은 사람이 구글에서 직접
    만든 것이 정상이라 표식이 없고, 요구하면 /assist 의 삭제 버튼이 죽는다."""
    if getattr(args, "allow_primary", False):
        return
    if getattr(args, "force", False):
        return
    ev = service.events().get(calendarId=cal, eventId=eid).execute()
    if not gcal_core.owned_of(ev):
        print("관제소가 만든 일정이 아닙니다 — 고치거나 지우지 않습니다.",
              file=sys.stderr)
        print("정말 필요하면 --force 를 주세요.", file=sys.stderr)
        sys.exit(2)


def cmd_update(args):
    """일정 수정 — 달력에서 끌어 옮기거나 늘린 결과를 되민다.

    patch 라 준 필드만 바뀐다. 다만 **start 와 end 는 짝으로 준다** — 시각↔종일
    전환은 둘을 통째로 다시 쓰는 것이라, 한쪽만 주면 구글이 400 을 낸다."""
    service = get_service()
    body = {}
    if args.title:
        body["summary"] = args.title
    if bool(args.start) != bool(args.end):
        print("--start 와 --end 는 함께 주세요(한쪽만 바꾸면 구글이 거부합니다).",
              file=sys.stderr)
        sys.exit(2)
    if args.start:
        if args.allday:
            body["start"] = {"date": args.start}
            body["end"] = {"date": args.end}
        else:
            body["start"] = {"dateTime": datetime.strptime(
                args.start, "%Y-%m-%d %H:%M").replace(tzinfo=KST).isoformat()}
            body["end"] = {"dateTime": datetime.strptime(
                args.end, "%Y-%m-%d %H:%M").replace(tzinfo=KST).isoformat()}
    if not body:
        print("바꿀 것이 없습니다 — --title 또는 --start/--end 를 주세요.",
              file=sys.stderr)
        sys.exit(2)
    cal = _write_cal(args)
    _require_owned(service, cal, args.id, args)
    ev = service.events().patch(calendarId=cal, eventId=args.id,
                                body=body).execute()
    if args.json:
        print(json.dumps(gcal_core.to_record(ev, cal), ensure_ascii=False))
    else:
        print(f'수정 완료: {ev.get("summary")}')


def cmd_delete(args):
    """일정 삭제. 지운 뒤엔 되돌릴 수 없으므로 대상을 먼저 보여준다.

    `--yes` 없이는 지우지 않고 대상만 출력한다(dry-run 이 기본). 되돌릴 수 없는
    동작을 기본값으로 두면, 스크립트가 인자를 잘못 넘겼을 때 조용히 남의 일정이
    사라진다. 사람이 보는 확인 프롬프트를 쓰지 않는 이유는 이 CLI 가 관제소·cron
    에서 비대화형으로도 불리기 때문이다."""
    service = get_service()

    try:
        event = service.events().get(calendarId=_read_cal(args),
                                     eventId=args.id).execute()
    except HttpError as e:
        if e.resp.status == 404:
            print(f"없는 일정입니다: {args.id}")
            sys.exit(1)
        raise

    print("대상:")
    print(format_event(event, with_id=True))

    if not args.yes:
        print()
        print("삭제하지 않았습니다 — 실제로 지우려면 --yes 를 붙이세요.")
        return

    cal = _write_cal(args)
    _require_owned(service, cal, args.id, args)
    service.events().delete(calendarId=cal, eventId=args.id).execute()
    print()
    print(f"삭제 완료: {event.get('summary', '(제목 없음)')}")


def main():
    parser = gcal_core.build_parser()
    args = parser.parse_args()
    cmd_map = {
        "auth": cmd_auth,
        "calendars": cmd_calendars,
        "update": cmd_update,
        "list": cmd_list,
        "today": cmd_today,
        "search": cmd_search,
        "rooms": cmd_rooms,
        "create": cmd_create,
        "delete": cmd_delete,
    }

    if args.command in cmd_map:
        cmd_map[args.command](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
