"""assist — 비서·메모 수집·렌더(/assist). 라운드 3(spec 2026-08-08-assist-page) +
메일→이슈(spec 2026-08-13-request-intake Task 6) + fragment 비동기(2026-08-14).

일정·메일 카드는 페이지가 아니라 **fragment(/fragment/*)가 수집한다** — 동기
수집 시절 /assist 는 실측 10.3초였고 IMAP 이 매달리면 TIMEOUT 까지 화면 전체가
안 떴다. 골격은 즉시 그리고, 카드별 실패 격리는 fragment 단위로 그대로다.
수집 결과는 cache(TTL 3분)로 재방문 왕복을 없애고, 일정 생성·삭제가 캐시를
비운다. 메일 제목·발신·본문은 **외부인이 쓰는 값**이라 이스케이프가 곧 토큰
방어선이다(라운드 1·2와 같은 사슬). 메모는 ~/.watchdog/memo.md 단일 파일 —
저장은 tmp+rename 원자적(잘린 메모 방지). tracker(SQLite)에 쓰는 곳은 메일→이슈
등록(handle_mail_to_issue)뿐이다."""
import contextlib
import os
import sqlite3
import subprocess
import sys
import urllib.parse

import briefing_paths
import cache
import customer_doors
import google_gapi
import requirement
import rowpanel
import tracker
import ui
import wdhome
import email.utils

# HTML→평문은 이 모듈만의 것이 아니다 — 셸 세션이 같은 사슬을 매번 다시 쓰던
# 것을 한 부품으로 올렸다. 부품의 자리는 `google_gapi.GAPI_DIR`(판 F, `plugins/google/gapi/`)
# 하나다 — 제 위치 상대라 저장소·워크트리·배포 사본 어디서나 제 판의 부품이다. 옛 자리
# 폴백(배포 사본의 `lib/`, 형제 `tools/lib`, `~/.claude/tools/lib`)은 걷었다(이슈 #2294 판 A — 관제소가
# claude-home 밖으로 나가면 형제 `lib` 가 없고, 남겨 두면 판이 섞인 부품을 실을 수 있다).
# **디렉터리 유무가 아니라 `html2text.py` 유무로 넣는다.**
# import 는 죽지 않는다(gitlog.py 가 diff-report 를 가져오는 자리와 같은 처리):
# 최상단에서 터지면 콘솔 **전체**가 Restart=always 재시작 루프에 빠진다.
# append — watchdog 자기 모듈 이름을 가리지 않게(insert 면 앞에 선다)
if os.path.isfile(os.path.join(google_gapi.GAPI_DIR, "html2text.py")) and google_gapi.GAPI_DIR not in sys.path:
    sys.path.append(google_gapi.GAPI_DIR)
try:
    from html2text import html_to_text  # noqa: E402
except Exception:              # ImportError 만으로는 부족하다 — 반쯤 저장된
    # 파일의 SyntaxError·부품 최상단 예외·PermissionError 가 여기로 온다.
    # 좁게 잡으면 콘솔 **전체**가 RestartSec=5 로 5초마다 되살아났다 죽는다.
    html_to_text = None

# 구글 스크립트의 자리(판 F) — 자리 규칙은 google_gapi.py.
GAPI_DIR = google_gapi.GAPI_DIR
# 구글 라이브러리는 google 전용 venv 에만 있다 — 시스템 python3 은 ModuleNotFoundError.
GCAL_PY = google_gapi.GOOGLE_PY
MEMO_PATH = wdhome.path("memo.md")
TIMEOUT = 20   # 캘린더 API 왕복이 /work 의 수집보다 느리다

# 캐시 키 — 일정 생성·삭제가 캘린더 캐시를 함께 비우므로 이름의 정본은 여기 한 곳이다
# (옛 오늘 화면 today.py 의 fragment 도 이 이름을 썼다).
CAL3_FRAG = "assist-cal3"          # 3일치 일정(/assist)
CAL3_DAYS, CAL3_LIMIT = 3, 30      # 그 캐시에 담는 날 수와 일정 수 — `custprov` 가 「캐시에 없다」를 읽을 때도 쓴다
MAIL_RECENT_FRAG = "mail-recent"   # 최근 20통(/assist)


def invalidate_calendars():
    """일정 원본을 바꾼 쪽이 부르는 단일 창구. 캘린더 캐시가 늘 때 호출처
    (생성·삭제 두 자리)를 고치는 게 아니라 여기만 고치면 되게 모았다(사연인 옛 로드맵
    창별 키는 #2348 판 3 로 걷혔다)."""
    cache.invalidate(CAL3_FRAG)


# ── 순수 파서 ──────────────────────────────────────────────────────────────

def parse_calendar(raw):
    """gcal.py list 사람용 출력 → [{when,title,place}].

    형식은 우리 도구(gcal.py) 소유라 안정:
    `  [YYYY-MM-DD HH:MM ~ HH:MM] 제목` / 다음 줄 `    장소: …`(선택)."""
    rows, cur = [], None
    for line in (raw or "").splitlines():
        s = line.strip()
        if s.startswith("[") and "] " in s:
            head = s.split("]", 1)[0]
            # 시각 부분(head)만 본다 — 줄 전체를 보면 제목에 '종일'이 든 비정상
            # 대괄호 줄이 일정 행으로 통과한다.
            if "~" not in head and "종일" not in head:
                continue
            when, title = s[1:].split("] ", 1)
            cur = {"when": when.strip(), "title": title.strip(), "place": "",
                   "id": ""}
            rows.append(cur)
        elif s.startswith("장소:") and cur is not None:
            cur["place"] = s[len("장소:"):].strip()
        elif s.startswith("id:") and cur is not None:
            # `--with-id` 로만 나오는 줄. 삭제 대상을 지목하는 유일한 수단이다.
            cur["id"] = s[len("id:"):].strip()
    return rows


def parse_mail(raw):
    """gmail.py list 블록 출력 → [{when,frm,subject,uid,msgid,unread,internal,thread}].

    `--with-meta` 없는 구 출력(Message-ID·Unread 줄이 없음)도 그대로 읽힌다 —
    그때는 uid 만 채워지고 msgid="", unread=False 로 남는다(옛 안읽음 목록 호출이 구 형식을 썼다).
    '메일이 없습니다.'·빈 입력은 [].

    `internal` 은 서버 수신시각(INTERNALDATE)의 ISO 문자열이고 `--with-meta`
    에서만 찬다. **임시보관함 초안은 `when`(Date 헤더)이 비어 있어** 체류시간을
    이 값으로만 잴 수 있다(이슈 #363, 2026-09-22 실측).

    `thread` 는 Gmail 스레드 id(`Thread-Id:` 줄 = IMAP X-GM-THRID)다. 이것도 `--with-meta` 에서만 차고,
    옛 gmail.py 출력엔 줄이 없어 빈 값이다(이슈 #1556 — 같은 스레드 메일은 같은 요건에 단다)."""
    rows, cur = [], None
    for line in (raw or "").splitlines():
        s = line.strip()
        if s.startswith("[UID:"):
            when = s.split("]", 1)[1].strip() if "]" in s else ""
            uid = s[5:s.index("]")] if "]" in s else ""
            cur = {"when": when, "frm": "", "subject": "",
                   "uid": uid, "msgid": "", "unread": False, "internal": "",
                   "thread": ""}
            rows.append(cur)
        elif s.startswith("From:") and cur is not None:
            cur["frm"] = s[len("From:"):].strip()
        elif s.startswith("Subject:") and cur is not None:
            cur["subject"] = s[len("Subject:"):].strip()
        elif s.startswith("Message-ID:") and cur is not None:
            cur["msgid"] = s[len("Message-ID:"):].strip()
        elif s.startswith("Unread:") and cur is not None:
            cur["unread"] = s[len("Unread:"):].strip() == "yes"
        elif s.startswith("Internal-Date:") and cur is not None:
            cur["internal"] = s[len("Internal-Date:"):].strip()
        elif s.startswith("Thread-Id:") and cur is not None:
            cur["thread"] = s[len("Thread-Id:"):].strip()
    return rows


# ── I/O ───────────────────────────────────────────────────────────────────

def _run(argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT,
                       cwd=GAPI_DIR)
    if p.returncode != 0:
        # stdout 도 본다 — gcal 은 "없는 일정입니다" 같은 사람이 읽을 사유를
        # stdout 으로 내고 exit 1 한다. stderr 만 보면 화면에 "종료코드 1"만 뜬다.
        tail = ((p.stderr or "").strip() + "\n"
                + (p.stdout or "").strip()).strip().splitlines()
        raise RuntimeError(tail[-1] if tail else f"종료코드 {p.returncode}")
    return p.stdout


def fetch_calendar():
    """오늘 00:00 부터 3 달력일(오늘·내일·모레). `/` 와 `/assist` 가 이 한 번의
    수집을 나눠 쓴다(캐시 키 CAL3_FRAG).

    limit 를 30 으로 든 이유: 종전엔 오늘분 전용 조회가 50칸을 혼자 썼는데
    이제 3일이 한 칸살림을 나눠 쓴다. 10칸이면 일정 많은 날 모레가 **조용히**
    잘린다 — 파서는 잘림과 '없음'을 구분하지 못한다(독립 리뷰 Minor)."""
    return parse_calendar(_run([GCAL_PY, "gcal.py", "list", "--days", str(CAL3_DAYS),
                                "--limit", str(CAL3_LIMIT), "--with-id"]))


def fetch_calendar_soon():
    """임박 검사 전용 — 오늘 하루만. `fetch_calendar()`(3일·30건)를 쓰면
    5분마다 필요 없는 이틀치를 끌어온다. `--with-id` 는 dedup 키에 쓸 event id
    를 얻는 유일한 수단이라 뺄 수 없다."""
    return parse_calendar(_run([GCAL_PY, "gcal.py", "list", "--days", "1",
                                "--limit", "20", "--with-id"]))


def fetch_calendar_range(from_iso, to_iso, limit=200):
    """[from_iso, to_iso] 기간의 일정 — **절대 날짜**라 과거 창도 조회된다
    (`--days` 만 있는 줄 알고 접지 마라, 2026-08-15 실측). 로드맵의 8주 창이
    쓴다(이슈 #37). 두 인자 모두 **포함** 경계다 — 미포함 경계를 쓰는 쪽이
    하루를 빼서 준다."""
    return parse_calendar(_run([GCAL_PY, "gcal.py", "list",
                                "--from", from_iso, "--to", to_iso,
                                "--limit", str(limit)]))


def fetch_recent_mail():
    """읽음+안읽음 최근 20건 — /assist 카드 전용.

    안 읽은 메일만 보면 '읽었는데 답을 깜빡한 메일'이 안 잡힌다 —
    이 카드가 읽음 포함 목록을 쓰는 이유(spec: 메일→이슈). 옛 오늘 화면의 안읽음 건수 길(`fetch_mail`)은
    그 화면과 함께 걷었다(#2348 판 4)."""
    return parse_mail(_run(["python3", "gmail.py", "list", "--limit", "20",
                            "--with-meta"]))


def parse_read(raw):
    """gmail.py read 출력 → {frm,to,date,subject,msgid,thread,body,attachments}.

    형식은 우리 도구 소유(헤더 5줄 + '-'*60 + 본문). 구분선이 없으면 read 가
    "메일을 찾을 수 없습니다" 같은 실패 문구만 냈다는 뜻이다 — **rc 0 이어도**
    그렇다(cmd_read 는 못 찾아도 정상 종료한다). 그 문구를 그대로 예외로 올려
    카드가 실패를 실패로 그리게 한다."""
    lines = (raw or "").splitlines()
    sep = next((i for i, ln in enumerate(lines) if ln.startswith("----")), None)
    if sep is None:
        raise RuntimeError(lines[0].strip() if lines else "빈 응답")
    out = {"frm": "", "to": "", "date": "", "subject": "", "msgid": "", "thread": ""}
    keymap = (("From:", "frm"), ("To:", "to"), ("Date:", "date"),
              ("Subject:", "subject"), ("Message-ID:", "msgid"), ("Thread-Id:", "thread"))
    for ln in lines[:sep]:
        for prefix, key in keymap:
            if ln.startswith(prefix):
                out[key] = ln[len(prefix):].strip()
                break
    rest = lines[sep + 1:]
    # 본문 뒤 첨부 절(이슈 #1461 — `=`*60 구분선 아래)은 본문이 아니다. 갈라서
    # 따로 둔다 — 안 가르면 모든 메일 카드 본문 끝에 「첨부 없음」이 박힌다.
    # 마지막 구분선으로 자른다: 본문 안에 같은 줄이 있어도 첨부 절은 늘 끝이다.
    att = max((i for i, ln in enumerate(rest) if ln == "=" * 60), default=None)
    out["attachments"] = []
    if att is not None:
        out["attachments"] = [ln.strip() for ln in rest[att + 1:] if ln.strip()]
        rest = rest[:att]
    out["body"] = "\n".join(rest).strip()
    return out


def fetch_mail_read(uid):
    return parse_read(_run(["python3", "gmail.py", "read", uid]))


def strip_html(text):
    """HTML 메일 본문 → 읽을 수 있는 텍스트 근사치. 구현은 `lib/html2text` 다.

    렌더는 안 한다 — 남이 쓴 HTML 을 콘솔에 렌더하면 그게 곧 주입면이다.
    태그를 벗기고 엔티티만 되돌린 뒤 어차피 ui.esc 를 다시 통과한다(표시 전용).

    **이름을 지우지 마라** — 호출부(render_mail_body_fragment)와 그물
    (tests/test_mail_detail.py)이 이 이름으로 붙어 있다. 부품을 못 읽었을 땐
    원문을 그대로 흘리는 대신 **터진다**: 태그를 못 벗긴 HTML 을 본문으로
    내보내는 것이 이 함수가 막으려던 바로 그 사고다. 터져도 죽는 건 이
    fragment 한 장이다(카드별 실패 격리)."""
    if html_to_text is None:
        raise RuntimeError(
            "html2text 를 못 읽었다 — plugins/google/gapi/html2text.py 확인")
    return html_to_text(text)


def gmail_link(msgid):
    """Message-ID → Gmail 웹 검색 딥링크(rfc822msgid 검색). 등록된 이슈의 출처
    링크가 여기로 가야 '메일 원문에서 답장'이 된다."""
    mid = (msgid or "").strip().strip("<>")
    return ("https://mail.google.com/mail/u/0/#search/rfc822msgid:"
            + urllib.parse.quote(mid, safe=""))


def _mail_source_from(uid, msgid):
    """(uid,msgid) → source 문자열(Message-ID 우선, 없으면 uid, 둘 다 없으면 '').

    handle_mail_to_issue(등록)와 _mail_source(렌더 쪽 조회)가 이 하나를 공유
    해야 두 시점의 source 계산이 갈라지지 않는다 — 갈리면 등록은 됐는데 카드가
    영영 ➕ 폼으로 남는(또는 그 반대) 조용한 결함이 된다."""
    if msgid:
        return f"mail:{msgid}"
    if uid:
        return f"mailuid:{uid}"
    return ""


def _mail_back_card():
    return f'<p class="meta"><a href="{ui.base()}/assist">← 목록으로</a></p>'


def handle_mail_to_issue(form):
    """메일 한 통 → 이슈 한 건. source 는 Message-ID 우선(`mail:<id>`), 없으면
    uid(`mailuid:N`) — DB 유니크 인덱스가 중복 등록(같은 메일 두 번 탭)을 막는다.

    조용히 302 하면 '등록했다'로 읽힌다 — dedup·식별자 없음·DB 락은 전부
    issues.handle_* 와 같은 이유로 화면에 낸다(성공만 302)."""
    def f(k):
        return (form.get(k) or [""])[0].strip()

    subject = f("subject")
    if not subject:
        return 200, "", "/assist"
    uid, msgid, frm, when = f("uid"), f("msgid"), f("frm"), f("when")
    thread = f("thread")
    source = _mail_source_from(uid, msgid)
    if not source:
        return 200, ui.page(
            "비서·메모",
            ui.alert("메일 식별자가 없다", "uid·Message-ID 를 모두 못 받았다.",
                     "메일 목록을 새로고침해 다시 시도해라.") + _mail_back_card(),
            active="/assist"), ""
    try:
        conn = tracker.connect()
        try:
            # 같은 메일 스레드의 앞선 이슈가 요건에 달려 있으면 이 이슈도 그 요건에 단다(이슈 #1556).
            # 스레드 값이 없으면(구 화면·구 gmail.py) 아무것도 잇지 않는다.
            iid = tracker.create(conn, subject,
                                 body=f"보낸이: {frm}\n일시: {when}",
                                 requester=frm, channel="메일", source=source,
                                 source_url=gmail_link(msgid) if msgid else "",
                                 size="M",
                                 req_id=requirement.req_of_thread(conn, thread),
                                 mail_thread=thread,
                                 # 출처(이슈 #619 A2) — 화면에서 눌렀지만 이
                                 # 이슈가 온 곳은 메일이다. `web` 이 아니라
                                 # `ingest` 인 이유가 그거다.
                                 src=("ingest", f"메일 {frm}"[:80]))
        finally:
            conn.close()
    except sqlite3.Error as e:  # noqa: BLE001 — 저장 실패를 화면으로 낸다
        return 200, ui.page(
            "비서·메모",
            ui.alert("저장하지 못했다", str(e) or e.__class__.__name__,
                     "다시 시도해라 — 아무것도 바뀌지 않았다.") + _mail_back_card(),
            active="/assist"), ""
    if iid is None:
        return 200, ui.page(
            "비서·메모",
            ui.alert("이미 담긴 메일이다", "같은 메일은 한 번만 등록된다.",
                     "목록에서 이미 등록된 이슈를 확인해라.") + _mail_back_card(),
            active="/assist"), ""
    return 200, "", "/assist"


def build_event_argv(form):
    """폼 → gcal create argv. 제목·시작이 없으면 None(빈 일정 생성 방지).

    폼은 date/time picker 로 받는다(자유 텍스트 "YYYY-MM-DD HH:MM" 손타이핑은
    2026-08-14 실사용에서 '일정 등록 불편'으로 판정) — 여기서 gcal 계약 문자열로
    조합한다. **시각을 비우면 종일이다**: gcal create 는 시각 없는 --start 를
    --allday 없이는 strptime 에서 거부한다(2026-08-14 실측). 옛 자유 텍스트
    start/end 키도 그대로 통과시킨다(하위 호환 — 이 키가 오면 조합 대신 신뢰).

    argv 리스트라 subprocess.run(shell=False) 에서 제목의 특수문자가 셸에 닿지
    않는다 — 이 함수가 그 계약의 단일 지점이다. 플래그는 2026-08-11 실측:
    --title/--start 필수, --end/--location/--description/--allday 선택."""
    def f(k):
        return (form.get(k) or [""])[0].strip()

    title = f("title")
    start, end, allday = f("start"), f("end"), bool(f("allday"))
    if not start:
        date, t_start, t_end = f("date"), f("time_start"), f("time_end")
        if not date:
            return None
        if allday or not t_start:
            start, end, allday = date, "", True
        else:
            start = f"{date} {t_start}"
            end = f"{date} {t_end}" if t_end else ""
    if not title or not start:
        return None
    # `--cal primary --allow-primary` 가 계약이다. 이 폼은 **진짜 약속**을
    # 개인 캘린더에 잡는 자리라, 이슈처리 전용 캘린더로 보내면 안 된다.
    # gcal 은 대상 명시 없는 쓰기를 거부하므로(공유 캘린더 오염 방지)
    # 여기서 의도를 소스에 남긴다 — tests/test_assist.py 가 이 argv 를 잰다.
    argv = [GCAL_PY, "gcal.py", "create", "--cal", "primary",
            "--allow-primary", "--title", title, "--start", start]
    if end:
        argv += ["--end", end]
    for flag in ("location", "description"):
        if f(flag):
            argv += [f"--{flag}", f(flag)]
    if allday:
        argv.append("--allday")
    return argv


def handle_event(form):
    """일정 생성. 실패를 302 로 삼키면 '만들었다'로 읽힌다 — 실패는 화면으로 낸다."""
    argv = build_event_argv(form)
    if argv is None:
        # 돌려보내면 받아진 것으로 읽혀 쓰던 글이 지워진다(web/keep.js) — 빈칸뿐인 제목은 `required` 를 지난다
        return 200, ui.page("비서·메모", ui.alert("일정을 만들지 않았다", "제목이나 날짜가 비었다.",
                                              "비서로 돌아가 채워라. 적던 것은 남아 있다."), active="/assist"), ""
    try:
        _run(argv)
    except Exception as e:  # noqa: BLE001 — 어떤 실패든 사람이 보게 낸다
        return 200, ui.page(
            "비서·메모",
            ui.alert("일정 생성을 확정하지 못했다",
                     str(e) or e.__class__.__name__,
                     "시간 초과였다면 들어갔을 수도 있다 — 목록을 새로고침해 "
                     "확인해라."),
            active="/assist"), ""
    finally:
        # 성공이든 실패든 비운다 — 타임아웃 실패 뒤에도 구글엔 이미 들어갔을 수
        # 있다(위 문구가 확인을 지시하는 이유). 캐시가 남으면 '새로고침해 확인'이
        # TTL 동안 옛 상태만 보여줘 그 지시 자체를 무력화한다.
        invalidate_calendars()
    return 200, "", "/assist"


def build_event_delete_argv(form):
    """폼 → gcal delete argv. id 가 없으면 None.

    `--yes` 를 반드시 붙인다 — gcal 은 그게 없으면 대상만 보여주고 안 지우므로,
    빼면 웹에서 누른 삭제가 조용한 무동작이 된다(사람이 '지웠다'고 믿는다)."""
    eid = (form.get("id") or [""])[0].strip()
    if not eid:
        return None
    return [GCAL_PY, "gcal.py", "delete", "--cal", "primary",
            "--allow-primary", "--id", eid, "--yes"]


def handle_event_delete(form):
    """일정 삭제. **실패 문구가 결과를 단언하면 안 된다.**

    `_run` 은 TIMEOUT 초과 시 자식을 죽이는데, 그때 gcal 은 이미 구글에 delete 를
    보낸 뒤일 수 있다(get → delete 두 왕복 + 토큰 갱신). "일정은 그대로다"라고
    말하면 지워진 회의를 남아 있다고 믿게 만든다 — 되돌릴 수 없는 외부 상태에
    대한 검증 없는 단언이다(리뷰 2R C-1). 확인을 지시하는 문구로 바꾼다."""
    argv = build_event_delete_argv(form)
    if argv is None:
        return 200, "", "/assist"
    try:
        _run(argv)
    except Exception as e:  # noqa: BLE001 — 실패를 실패로 보여야 한다
        return 200, ui.page(
            "비서·메모",
            ui.alert("일정 삭제를 확정하지 못했다",
                     str(e) or e.__class__.__name__,
                     "지워졌는지 알 수 없다 — 아래 일정 목록을 새로고침해 "
                     "직접 확인해라."),
            active="/assist"), ""
    finally:
        # handle_event 와 같은 이유 — 타임아웃 뒤에도 delete 는 이미 갔을 수 있다.
        invalidate_calendars()
    return 200, "", "/assist"


CAL_DELETE_CONFIRM = "한 번 더 누르면 지운다 — 구글 캘린더에서 없어진다"


def _cal_day_href(when, today=None):
    """일정 시각 글(`YYYY-MM-DD HH:MM ~ HH:MM`·`YYYY-MM-DD 종일`)의 날짜 → 관제소 달력 「일」 보기 주소. 못 읽으면 ''."""
    import datetime
    try:
        day = datetime.date.fromisoformat((when or "")[:10])
    except ValueError:
        return ""
    base = today or datetime.date.fromisoformat(tracker.today_str())
    return f"/plan?view=day&off={(day - base).days}"


def _meet_links(rows):
    """일정마다의 「지난번 이야기」(`premeet.links`), 꺼 두었으면 None. 읽다가 져도 None 이다 — 일정 카드는 그것 없이 지금대로 선다.
    일정의 제목과 고객 이름은 로그에 남기지 않는다."""
    import premeet
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return premeet.links(conn, rows) if premeet.is_on(conn) else None
    except Exception as e:  # noqa: BLE001
        print(f"[premeet] 비서의 일정 줄에 못 붙였다: {type(e).__name__}", file=sys.stderr)
        return None


def _meet_line(event_id, link):
    """행의 판에 드는 「지난번 이야기」 줄 — 장이 있으면 그리로 가는 길(폰 누름의 도착지), 없으면 까닭과 고객을 고르는 길이다."""
    import premeet
    import premeet_page
    if link["url"]:
        return f'<a class="mi" href="{ui.esc(ui.addr(link["url"]))}"{rowpanel.GO}>{ui.icon("description")}지난번 이야기 열기</a>'
    return (f'<a class="mi" href="{ui.esc(ui.addr(premeet.url_of(event_id)))}#pick">{ui.icon("swap_horiz")}'
            f'<span>고객 고르기<span class="meta meet-why">{ui.esc(premeet_page.reason(link))}</span></span></a>')


def _calendar_rows_with_delete(rows, token, today=None, end_row="", meets=None):
    """일정 행 — 공용 행 → 판 부품(이슈 #2308 판단 4·6). 행은 제목 · 시각과 장소 꼬리 · 화살표뿐이고, 판의 줄은 「달력에서
    열기」(관제소 달력의 그날 「일」 보기)와 「일정 지우기」(`--danger` 글자, 확인 한 번 — 첫 누름은 글이 「한 번 더 누르면
    지운다」로 바뀌고 두 번째 누름에 보낸다)다. 아이콘만 있는 빨간 단추는 없앴다. id 를 못 받은 행에는 지우기 줄을 안
    그린다 — 눌러도 아무 일이 안 나는 줄은 고장으로 읽힌다. 채운 주 단추는 없다(지우기는 주 동작이 아니다).
    `end_row` 는 같은 목록의 끝 행이다 — 비서는 「일정 추가」(`_event_add_row`, 이슈 #2348 판단 62)를 둔다.
    `meets` 는 `_meet_links` 의 값이다. 장이 있는 행은 꼬리에 「지난번 이야기」가 붙고, 폰 누름이 달력 대신 장으로 간다(이슈 #20789).
    그 말이 붙은 폰의 한 줄에도 장소가 읽히게, 켜져 있으면 모든 행의 때를 「오늘 14:00 ~ 15:00」 꼴로 줄인다(한 목록에 한 꼴)."""
    import premeet_page
    out, now = "", tracker._now()
    for i, r in enumerate(rows):
        tail = ui.esc(r["when"] if meets is None else premeet_page.near(r["when"], now)) + (f' · {ui.esc(r["place"])}' if r.get("place") else "")
        link = (meets or {}).get(r.get("id"))
        meet = _meet_line(r["id"], link) if link else ""
        opens = bool(link and link["url"])
        if opens:       # 자리가 모자라면 이 말이 다음 줄로 내려간다 — 이 말은 안 잘린다
            tail = f'<span class="meet-tx">{tail} ·&nbsp;</span><b>지난번 이야기</b>'
        lines = meet if opens else ""
        href = _cal_day_href(r.get("when"), today)
        if href:        # 폰 누름의 도착지(이슈 #20169) — 행을 누르면 그날 달력으로 간다, 지우기는 길게 눌러 연 시트에서
            lines += (f'<a class="mi" href="{ui.addr(href)}"{"" if opens else rowpanel.GO}{ui.tip("관제소 달력에서 그날을 연다")}>'
                      f'{ui.icon("open_in_new")}달력에서 열기</a>')
        lines += "" if opens else meet
        if r.get("id"):
            lines += (f'<form action="{ui.base()}/assist/event/delete" method="post" data-rp-danger'
                      f' data-rp-confirm="{ui.esc(CAL_DELETE_CONFIRM)}">'
                      f'{ui.hidden("token", token)}{ui.hidden("id", r["id"])}'
                      f'<button type="submit" class="mi">{ui.icon("delete_outline")}일정 지우기</button></form>')
        out += rowpanel.row(key=f'cal-{r.get("id") or i}', icon="event", title_html=ui.esc(r["title"]),
                            tail_html=tail, acts_html=rowpanel.acts(lines, ""))
    return f'<div class="rp-list">{out}{end_row}</div>'


# 폰 폭에선 날짜 칸이 한 줄을 통째로 쓰고 시각 둘은 다음 줄에서 반반이다(#760 G1-3).
# `.formrow` 세 칸 3등분(칸당 ~109px)에서 날짜 `09/24/2026` 이 `09/24/20` 으로 잘려
# 연도가 안 보였다 — 해를 넘기는 일정을 잘못 넣기 쉬운 자리다. `.formrow` 는 이슈
# 편집 폼(`issues.py`)도 쓰므로 이 폼의 `evwhen` 으로만 좁힌다.
_EVENT_CSS = ('<style>@media (max-width:700px){'
              '.formrow.evwhen{flex-wrap:wrap}'
              '.formrow.evwhen>input[type=date]{flex-basis:100%}}</style>')


_MEET_CSS = ('<style>.rp-tail:has(>.meet-tx){display:flex;flex-wrap:wrap}.meet-tx{min-width:0;overflow:hidden;text-overflow:ellipsis}'
             '.rp-tail>.meet-tx~b{flex:none;font-weight:600;color:var(--text)}.meet-why{display:block}</style>')


def _event_form(token):
    """일정 추가 폼 — date/time picker. 「다가오는 일정」 끝 줄 「일정 추가」의 판(폰은 상세 시트) 안에 선다(이슈 #2348
    판단 62 — 옛 따로 선 카드 「일정 만들기」의 폼 그대로).

    "2026-08-20 14:00" 손타이핑은 폰에서 실사용 마찰이었다(2026-08-14 피드백).
    네이티브 picker 는 형식 오류 자체가 불가능하고 iOS/안드로이드가 휠 UI 를
    그려준다. 날짜 기본값은 오늘 — 등록의 대다수가 오늘·근일 일정이다.
    시각을 비우면 종일로 등록된다(build_event_argv 의 규칙, 라벨에도 적는다).

    종일 칸은 체크박스 줄 관용구 `label.cbline` 이다(#760 G1-3) — 인라인 `label.meta`
    에선 20px 상자와 12px 글자의 기준선이 ~5px 어긋났다. 폰 폭 날짜 줄 규칙(`_EVENT_CSS`)은 비서 화면이 싣는다 — 판·시트로
    복제된 폼도 같은 `.formrow.evwhen` 이라 같이 먹는다."""
    return (f'<form action="{ui.base()}/assist/event" method="post" data-draft="event">'
            f'{ui.hidden("token", token)}'
            '<input type="text" name="title" placeholder="일정 제목" required>'
            '<div class="formrow evwhen">'
            f'<input type="date" name="date" value="{ui.esc(tracker.today_str())}">'
            '<input type="time" name="time_start">'
            '<input type="time" name="time_end">'
            '</div>'
            '<input type="text" name="location" placeholder="장소(선택)">'
            '<label class="cbline meta"><input type="checkbox" name="allday" value="1">'
            ' 종일 — 시각을 비워도 종일로 잡힌다</label>'
            '<div class="btns"><button type="submit" class="btn wide">추가</button>'
            '</div></form>')


def _event_add_row(token):
    """「다가오는 일정」 목록의 끝 행 「일정 추가」(이슈 #2348 판단 62) — 누르면 판(폰은 상세 시트)에 일정 추가 폼이 선다.
    폼 전체가 주 동작 칸이다. 입력칸이 있는 폼이라 판·시트의 복제본이 제 값으로 보낸다(`web/rowpanel.js` `onPanelClick`,
    `web/swipe.js` 시트 누름). 판이 열린 동안 입력칸 밖 Enter 는 행의 원래(빈) 폼을 누르는데, 제목이 없어 일정은 안 생긴다
    (`build_event_argv`). `KEEP` 은 조각이 SWR 로 다시 끼워져도 판에 친 값을 지우지 않게 한다(`rowpanel.py`)."""
    return rowpanel.row(key="cal-add", icon="add", title_html="일정 추가",
                        tail_html="제목 · 날짜 · 시각 — 시각을 비우면 종일",
                        acts_html=rowpanel.acts("", _event_form(token)), attrs=rowpanel.KEEP)


def _end_rows(token, meets):
    """「다가오는 일정」 목록의 끝 행들 — 「일정 추가」, 「지난번 이야기」가 켜져 있으면 그 기록으로 가는 길."""
    if meets is None:
        return _event_add_row(token)
    return _event_add_row(token) + rowpanel.row1(key="cal-meet", icon_html=ui.icon("description"), title_html="지난번 이야기의 기록과 고객 이름",
                                                 href="/assist/meet")


def read_memo():
    try:
        with open(MEMO_PATH, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def save_memo(text):
    """원자적 저장 — 쓰다 죽어도 기존 메모가 잘리지 않는다(relay pending 과 같은 패턴)."""
    os.makedirs(os.path.dirname(MEMO_PATH), exist_ok=True)
    tmp = MEMO_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, MEMO_PATH)


# ── 렌더 ──────────────────────────────────────────────────────────────────

def frag_card(title, count, body, age, page, err=None, refetch=None, tail=False):
    """fragment 카드 한 장 — 제목·건수 + 본문 + 수집 시각·새로고침 밑줄.

    err 는 '이번 갱신은 실패했고 본문은 마지막 수집값'이라는 뜻(새로고침 동기
    경로의 스테일 fallback) — 낡음과 실패를 함께 말해야 낡은 값이 현재로 안
    읽힌다. refetch 는 '백그라운드 갱신 중(SWR)'이라는 뜻의 자기 fragment
    경로 — 카드 루트의 data-refetch 를 ui.FRAG_JS 가 보고 몇 초 뒤 다시
    받아 와 새 값으로 바꿔 낀다.

    tail 이 참이면 수집 시각이 밑줄이 아니라 머리 오른쪽 꼬리(「N분 전 수집」)에 서고 밑줄에는 새로고침 링크만 남는다
    (이슈 #2308 판단 1·2 — 무리 A 화면은 머리 부제의 신선도 주석을 걷고 절마다 제 수집 시각을 단다). 무리 밖 화면
    (로드맵 달력 카드)은 종전 밑줄 그대로다."""
    warn = ""
    if err:
        warn = (f'<p class="meta">{ui.icon("warning")} 갱신 실패({ui.esc(err)}) — 아래는 마지막으로 '
                '수집된 값이다.</p>')
    attr = f' data-refetch="{ui.addr(ui.esc(refetch))}"' if refetch else ""
    head_tail = ui.collected_tail(age) if tail else ""
    foot = (ui.refresh_line(page, refreshing=bool(refetch)) if tail
            else ui.collected(age, page, refreshing=bool(refetch)))
    return (f'<div class="card"{attr}><div class="card-head">'
            f'<span class="card-title">{title}</span>'
            f'{head_tail}{ui.pill("idle", str(count))}</div>{warn}{body}'
            f'{foot}</div>')


def render_cal_fragment(token, fresh=False):
    """📅 다가오는 일정(3일) fragment. 목록의 끝 행은 늘 「일정 추가」다(이슈 #2348 판단 62 — 일정 0건이면 「일정이 없다.」
    다음 목록에 그 행 하나). 일정 수집이 실패하면(스테일도 없으면 `cache.cached` 가 던진다) 같은 카드 틀에 경고와 그 행을
    그린다 — 옛 일정 만들기 카드는 조각 밖이라 수집이 죽어도 섰다. `gscreens.frag` 의 일반 경고로 떨어지면 일정을 못 넣는다
    (채팅 절 `chat.render_assist_chat_fragment` 와 같은 꼴). 렌더 결함은 이 try 밖이라 여전히 `gscreens.frag` 로 간다."""
    title = f'{ui.icon("event")} 다가오는 일정(3일)'
    try:
        rows, age, err, refreshing = cache.cached(CAL3_FRAG, fetch_calendar, fresh)
    except Exception as e:  # noqa: BLE001 — 수집 실패만 이 카드에 접는다
        return (f'<div class="card"><div class="card-head"><span class="card-title">{title}</span></div>'
                + ui.alert("일정을 못 가져왔다", str(e) or e.__class__.__name__, "gcal.py auth 상태를 확인한다")
                + f'<div class="rp-list">{_end_rows(token, _meet_links([]))}</div>' + ui.refresh_line("/assist") + "</div>")
    meets = _meet_links(rows)
    add = _end_rows(token, meets)
    body = (_calendar_rows_with_delete(rows, token, end_row=add, meets=meets) if rows
            else f'<p class="meta">일정이 없다.</p><div class="rp-list">{add}</div>')
    return frag_card(title, len(rows), body, age, "/assist",
                     err, "/fragment/assist-cal" if refreshing else None, tail=True)


def render_mail_fragment(token, fresh=False):
    """📬 최근 메일 fragment. rows 만 캐시하고 등록 상태(srcs)는 렌더 시점에
    tracker 에서 읽는다 — 렌더된 HTML 을 캐시하면 방금 등록한 메일이 TTL 동안
    ➕ 로 남는 조용한 결함이 된다(cache 모듈이 rows 만 담는 이유)."""
    rows, age, err, refreshing = cache.cached(MAIL_RECENT_FRAG,
                                              fetch_recent_mail, fresh)
    conn = tracker.connect()
    try:
        srcs = tracker.by_source_prefix(conn, "mail")
        names = customer_doors.book(conn)
    finally:
        conn.close()
    body = (_mail_rows(rows, srcs, token, names) if rows
            else '<p class="meta">최근 메일이 없다.</p>')
    unread = sum(1 for r in rows if r.get("unread"))
    return frag_card(f'{ui.icon("inbox")} 최근 메일(안 읽음 {unread})', len(rows), body, age,
                     "/assist", err,
                     "/fragment/assist-mail" if refreshing else None, tail=True)


def _mail_source(r):
    """행 → 등록됐다면 걸릴 source 문자열('' 이면 uid·msgid 둘 다 없음).

    _mail_source_from 을 그대로 쓴다 — handle_mail_to_issue 가 만드는 source 와
    같은 규칙이어야 srcs 조회가 자기 행을 찾는다(위 함수 docstring 참고)."""
    return _mail_source_from(r.get("uid", ""), r.get("msgid", ""))


def _mail_rows(rows, srcs, token, names=None):
    """최근 메일 행 — 공용 행 → 판 부품(이슈 #2308 판단 4). 제목은 본문 상세(/assist/mail/<uid>)로 가는 링크로 남는다 —
    제목만 보고 이슈로 담을지 판단이 안 되는 메일(2026-08-14 실사용)을 열어 보고 담게 한다. 링크 밖을 누르면 판이 열린다.
    꼬리는 보낸 사람 · 시각 · 안 읽음(상태 낱말) · 등록됐으면 `#N` 이슈 링크. 판의 주 단추는 「이슈로 만들기」(옛 「+」,
    `POST /assist/mail-to-issue`), 이미 등록된 메일은 「이슈 #N 열기」. 줄은 「메일 열기」와 Message-ID 가 있으면 「Gmail 에서
    열기」(이슈 #2348 판단 63, 새 탭). 결정 2348.2 로 판단 63 에서 미리보기(「본문 앞 20줄」)를 뺐다 — 본문 조회가 곧 Gmail 읽음 처리라
    (`render_mail_body_fragment`) 목록을 그릴 때 받으면 모든 메일이 읽음이 되고, 행 → 판 부품에는 판을 열 때 받는 길이 없다.
    그래서 줄 이름도 「본문 전부」가 아니라 「메일 열기」 그대로다.

    names 는 `customer_doors.book` 의 값이다 — 알아본 메일의 판에 「가온물산 기록 보기」가 선다(이슈 #20796). None 이면 안 선다.

    srcs 는 `tracker.by_source_prefix(conn, "mail")` — `mail:`·`mailuid:` 두
    source 형식이 모두 이 접두로 걸린다(호출자 책임)."""
    out = ""
    for i, r in enumerate(rows):
        uid = (r.get("uid") or "").strip()
        subject = ui.esc(r["subject"])
        lines = ""
        source = _mail_source(r)
        iid = srcs.get(source) if source else None
        # 폰 누름의 도착지(이슈 #20169) — 주 동작이 「이슈로 만들기」 폼이면 누름은 메일 본문으로 간다. 등록된 메일은 주 동작
        # 「이슈 #N 열기」 링크가 도착지다
        go = "" if iid else rowpanel.GO
        # uid 는 IMAP 숫자지만 파서를 전적으로 믿진 않는다 — 숫자가 아니면
        # 링크를 안 그린다(눌러도 404 될 링크는 고장으로 읽힌다).
        if uid.isdigit():
            subject = f'<a href="{ui.base()}/assist/mail/{uid}">{subject}</a>'
            lines = (f'<a class="mi" href="{ui.base()}/assist/mail/{uid}"{go}{ui.tip("본문을 연다")}>'
                     f'{ui.icon("mail")}메일 열기</a>')
        if r.get("msgid"):
            lines += (f'<a class="mi" href="{ui.addr(ui.esc(gmail_link(r["msgid"])))}" target="_blank" rel="noopener"'
                      f'{ui.tip("Gmail 에서 원문을 연다 — 답장은 거기서")}>{ui.icon("open_in_new")}Gmail 에서 열기</a>')
        if names:
            import premeet      # 함수 안 — premeet 이 이 모듈을 싣는다. 대화의 열쇠·제목·빼는 메일은 고객 화면의 메일 줄과 같다(`premeet._threads`)
            title = premeet.mail_title(r["subject"])
            if title is not None:
                lines += customer_doors.mail_line(names, r.get("thread") or r.get("msgid") or uid, title)
        # 시각은 화면 표기로(#760 G1-2) — 아래 폼의 숨은 `when` 은 원문 그대로 둔다(`_mail_ts` docstring 과 같은 계약).
        bits = [ui.esc(r["frm"]), _mail_ts(r["when"])]
        if r.get("unread"):
            bits.append('<span class="as-unread">안 읽음</span>')
        if iid:
            bits.append(f'<a href="{ui.base()}/issues/{iid}">#{iid}</a>')
            main = (f'<a class="mi" href="{ui.base()}/issues/{iid}">{ui.icon("open_in_new")}이슈 #{int(iid)} 열기</a>')
        else:
            main = (
                f'<form action="{ui.base()}/assist/mail-to-issue" method="post">'
                f'{ui.hidden("token", token)}'
                f'{ui.hidden("uid", r.get("uid", ""))}'
                f'{ui.hidden("msgid", r.get("msgid", ""))}'
                f'{ui.hidden("thread", r.get("thread", ""))}'
                f'{ui.hidden("subject", r["subject"])}'
                f'{ui.hidden("frm", r["frm"])}'
                f'{ui.hidden("when", r["when"])}'
                f'<button type="submit" class="mi">{ui.icon("note_add")}이슈로 만들기</button></form>')
        out += rowpanel.row(key=f'mail-{uid or i}', icon="mail", title_html=subject, tail_html=" · ".join(bits),
                            acts_html=rowpanel.acts(lines, main))
    return f'<div class="rp-list">{out}</div>'


def render_mail_detail_page(uid):
    """메일 한 통 상세 — 골격만 즉시. 본문(IMAP 왕복 ~2.5초)은 fragment 로 온다.
    uid 검증(숫자만)은 console 라우트 몫이다."""
    body = ui.frag(f"/fragment/mail-body?uid={uid}", "본문", ic="mail")
    body += _mail_back_card()
    return ui.page("메일", body, active="/assist", subtitle="본문은 열 때 수집")


def _mail_ts(raw):
    """메일 `Date:` 헤더(`Fri, 18 Sep 2026 09:28:49 +0900`)를 화면 시각으로
    (이슈 #695 C) — 길고 시간대가 섞여 다른 화면의 `ui.ts` 표기와 안 맞았다.
    못 읽으면 원문 그대로(빈 칸으로 삼키면 값이 없는 것과 구분이 안 된다).
    등록 폼의 `when` 숨은 값은 원문을 유지한다 — 이 함수는 표시 전용이다."""
    try:
        dt = email.utils.parsedate_to_datetime(str(raw or ""))
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        return ui.esc(str(raw or ""))
    return ui.ts(dt.isoformat())


def render_mail_body_fragment(token, uid):
    """본문 fragment — 헤더·본문·등록/원문 액션 한 카드.

    본문·제목·발신은 전부 외부인이 쓰는 값이라 ui.esc 를 통과한다. HTML 메일은
    렌더하지 않고 strip_html 로 텍스트만 추린다 — 남의 HTML 을 콘솔 문서에
    렌더하면 그게 곧 주입면이다(메일 제목 이스케이프와 같은 사슬)."""
    m = fetch_mail_read(uid)
    # cmd_read 는 RFC822(PEEK 아님)라 이 조회가 곧 Gmail 읽음 처리다 — 의도다
    # (콘솔에서 읽었으면 읽은 것). 다만 메일 캐시를 안 비우면 방금 읽은 메일이
    # TTL 동안 "안읽음" 알약·건수로 남아, rows-only 캐시 원칙(등록 상태는
    # 라이브)과 어긋난 유일한 얼어붙음이 된다(리뷰 2026-08-14 Important 3).
    cache.invalidate(MAIL_RECENT_FRAG)
    body_text = m["body"]
    note = ""
    if body_text.startswith("[HTML]"):
        body_text = strip_html(body_text[len("[HTML]"):])
        note = " · HTML 메일 — 텍스트만 추출"
    conn = tracker.connect()
    try:
        srcs = tracker.by_source_prefix(conn, "mail")
    finally:
        conn.close()
    # 목록에서 msgid 로 등록했든(우선순위 같음) 구형식 uid 로 등록했든 다 찾는다.
    iid = (srcs.get(_mail_source_from("", m["msgid"]))
           or srcs.get(_mail_source_from(uid, "")))
    if iid:
        action = (f'<p class="meta"><a href="{ui.base()}/issues/{iid}">'
                  f'등록된 이슈 #{iid}</a></p>')
    else:
        action = (
            f'<form action="{ui.base()}/assist/mail-to-issue" method="post">'
            f'{ui.hidden("token", token)}'
            f'{ui.hidden("uid", uid)}'
            f'{ui.hidden("msgid", m["msgid"])}'
            f'{ui.hidden("thread", m.get("thread", ""))}'
            f'{ui.hidden("subject", m["subject"])}'
            f'{ui.hidden("frm", m["frm"])}'
            f'{ui.hidden("when", m["date"])}'
            '<div class="btns end"><button type="submit" class="btn sm">'
            f'{ui.icon("add")} 이슈로 등록</button></div></form>')
    gmail_btn = ""
    if m["msgid"]:
        gmail_btn = (f'<p class="meta"><a '
                     f'href="{ui.addr(ui.esc(gmail_link(m["msgid"])))}">Gmail 원문 열기'
                     '</a></p>')
    return (f'<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.esc(m["subject"] or "(제목 없음)")}</span></div>'
            f'<p class="meta">{ui.esc(m["frm"])} · {_mail_ts(m["date"])}'
            f'{ui.esc(note)}</p>'
            f'<div class="q">{ui.esc(body_text or "(본문 없음)")}</div>'
            f'{action}{gmail_btn}</div>')


def _memo_card(token):
    """빠른 메모 상자 — 이슈 #354 Task 9: 텍스트 메모 = 조각(spec §5).

    옛 폼은 `/memo`(파일 스크래치, ~/.watchdog/memo.md)로 보내 `read_memo()`
    로 되읽어 보여줬다. `/memos` 화면이 이번 판에서 흡수·리다이렉트로
    접히며 그 파일을 보여줄 곳이 없어졌다 — 만들 수는 있는데 볼 수 없는
    폼을 남기지 않으려고 `/inbox/new` 로 돌렸다(폼 필드명 `text` 는 우연히
    같아 그대로 통한다, inbox.handle_new 참고). 인박스는 매번 새로 던지는
    상자라(inbox.throw_form 과 같은 계약) 이전 내용을 프리필하지 않는다 —
    `/memo`·`read_memo`·`save_memo` 자체는 손대지 않았다(다른 호출자가
    없어졌을 뿐 여전히 산다)."""
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("sticky_note_2")} 메모</span></div>'
            f'<form action="{ui.base()}/inbox/new" method="post" data-draft="inbox">'
            f'{ui.hidden("token", token)}'
            f'<textarea name="text" rows="8" '
            f'placeholder="지금 머릿속에 있는 것 — 인박스에 조각으로 담긴다">'
            '</textarea>'
            f'<div class="btns"><button type="submit" class="btn wide">담기</button>'
            f'</div></form></div>')


def briefing_row(day=None):
    """비서의 「브리핑」 절(이슈 #2348 판단 5·64·31) — 그날 실제로 발행된 슬롯(`report.html` 이 있는 것)만 낸다. **하나도 없으면
    빈 글** — 빈 절은 비서에 아무것도 안 선다(옛 오늘 화면 카드와 같은 규율).

    하나만 발행됐으면 행 자체가 그 브리핑으로 가는 링크(`rowpanel.row1(href=…)`)고, 둘이면 행을 눌러 판에 「개시」·「마감」
    두 줄이 선다(주 단추는 없다). 디스크 파일 확인 몇 번뿐이라 DB 를 안 연다 — 골격에 동기로 넣어도 느려지지 않는다. 발행은
    별도 배치 잡 몫이라 이 절은 실패를 알릴 대상이 아니다: 예외는 모두 삼켜 빈 글로 둔다(비서가 죽으면 안 된다)."""
    try:
        day = day or tracker.today_str()
        found = [s for s in briefing_paths.SLOTS if os.path.exists(briefing_paths.report_path(day, s))]
    except Exception:  # noqa: BLE001 — 브리핑 절이 비서 화면을 죽이면 안 된다
        return ""
    if not found:
        return ""
    labels = [ui.esc(briefing_paths.SLOT_LABEL.get(s, s)) for s in found]
    title = f'오늘 브리핑 — {" · ".join(labels)}'
    icon = ui.icon("description")
    if len(found) == 1:
        row = rowpanel.row1(key="briefing", icon_html=icon, title_html=title,
                            href=f'/briefing/{day}/{found[0]}')   # 접두는 row1 의 `ui.addr` 가 붙인다
    else:
        lines = "".join(f'<a class="mi" href="{ui.base()}/briefing/{day}/{s}">{lb}</a>'
                        for s, lb in zip(found, labels))
        row = rowpanel.row1(key="briefing", icon_html=icon, title_html=title, acts_html=rowpanel.acts(lines, ""))
    return (f'<div class="card"><div class="card-head"><span class="card-title">{icon} 브리핑</span></div>'
            f'<div class="rp-list">{row}</div></div>')


def render_assist_page(token, fresh=False):
    """골격 즉시 — 일정·메일·채팅은 fragment 가 채운다(동기 수집 시절 실측 10.3초).
    fresh 는 '새로고침' 링크(?fresh=1)에서 온다 — fragment 경로에 그대로 실어
    캐시를 건너뛰게 한다. 절 순서는 일정 → 메일 → 채팅 → 브리핑 → 메모다(#2348 판단 31)."""
    q = "?fresh=1" if fresh else ""
    body = ui.frag(f"/fragment/assist-cal{q}", "다가오는 일정(3일)", ic="event")
    body += ui.frag(f"/fragment/assist-mail{q}", "최근 메일", ic="inbox")
    body += ui.frag(f"/fragment/assist-chat{q}", "채팅", ic="chat")
    body += briefing_row()   # 오늘 발행된 것만 — 없으면 빈 글(판단 31)
    body += _memo_card(token)
    # 일정 추가 폼은 「다가오는 일정」 끝 줄의 판 안이다(판단 62) — 폰 폭 날짜 줄 규칙은 조각이 늦게 와도 판·시트 복제본까지
    # 먹도록 화면에 싣는다
    body += _EVENT_CSS + _MEET_CSS
    # 당겨서 새로고침(판단 32) — 공용 당김(web/sheet.js `ptrFire`)이 이 주소로 간다. `fresh=1` 이라 일정·메일·채팅 조각이
    # SWR 캐시를 건너뛰고 새로 받는다(그냥 reload 면 낡은 조각이 다시 뜬다)
    body += f'<div data-ptr-go="{ui.addr("/assist?fresh=1")}" hidden></div>'
    # 일정·메일·채팅 행은 공용 행 → 판 부품이다(이슈 #2308) — 폰 시트는 밀기 엔진의 상세 시트라 엔진을 먼저 싣는다. 행은 조각으로
    # 늦게 와도 두 스크립트가 문서 위임 이벤트로 받는다
    body += f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
    # 자동 갱신 없음 — 메모 textarea 입력을 meta refresh 가 날리면 안 된다(/relay 규칙).
    # 머리에는 제목만 선다(이슈 #2308 판단 1·2) — 옛 부제 「골격 즉시 · 일정·메일 3분 캐시」 대신 일정·메일 카드가 머리
    # 꼬리에 제 수집 시각(「N분 전 수집」)을 단다(`frag_card(tail=True)`).
    return ui.page("비서·메모", body, active="/assist")
