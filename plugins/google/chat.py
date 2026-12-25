"""관제소 채팅(이슈 #596) — Google Chat 메시지를 이슈에 전달하고 공간을 구독한다.

구글과 말하는 코드는 여기 없다. `plugins/google/gapi/gchat.py --json` 을
subprocess 로 부르고 JSON Lines 를 파싱한다(assist 가 gmail.py 를 부르는 방식).
테스트는 `_run` 하나만 가짜로 바꾼다.

"대화를 따라간다"의 정의: 세션은 상주 봇이 아니라 이슈마다 발사되므로,
발사 프롬프트를 만들 때(`prompt_block`) 구독 공간의 커서 이후 메시지를
끌어와 싣고 커서를 전진시킨다. 실행 중 캐치업은 프롬프트에 박힌 명령 한 줄.

화면 부분(방 화면 라우트·렌더·전달/구독 핸들러)은 Task 5 에서 더했다. 방 화면 주소는 `/chat` 이었다가
#2348 판 2 로 비서 아래 `/assist/chat` 이 됐다 — 옛 주소는 코어 흡수 표(`console.absorbed_dest`)가 302 로 보낸다.
POST(`/chat/pick`·`/chat/subscribe`·`/chat/unsubscribe`)와 조각 주소는 그대로다.

채팅방 보기(이슈 #605): 오른쪽이 최신이 아래인 대화 창이 됐다 — 최신 50건,
「이전 50건 더 보기」 조각(`/fragment/chat-older`), 이슈 채팅 카드에서 연 원문의
앞뒤 맥락(점프 모드). DOM 계약은 `specs/2026-09-15-chat-room-view.md`, 화면 전용
CSS·JS 는 `chat_ui.py` 가 갖는다.

google 플러그인(이슈 #1022 판 G)으로 옮겼다. 채팅 표 둘(`SCHEMA`)은 플러그인 표 자리로 핵심 DB 에
들고(`reg.schema`), 이슈 삭제의 정리는 `purge_issue` 훅이, 이슈 상세 카드는 조각
`issue.chat_card`(`issue_card`)가, 발사 프롬프트 절은 프롬프트 조각 `issue_chat`(`prompt_block`)이
낸다. 표를 읽고 쓰는 `chat_*` 일곱은 tracker 에서 이름 그대로 옮겨 왔다 — 핵심은 이 표 이름을 모른다.
"""
import concurrent.futures
import datetime
import json
import os
import sqlite3
import subprocess
import urllib.parse

import assist
import cache
import chat_ui
import google_gapi
import rowpanel
import textlinks
import tracker
import ui

KST = datetime.timezone(datetime.timedelta(hours=9))

GAPI_DIR = google_gapi.GAPI_DIR      # 구글 스크립트의 자리(판 F) — 자리 규칙은 google_gapi.py
GCHAT_PY = google_gapi.GOOGLE_PY
TIMEOUT = 20
SPACES_FRAG = "chat-spaces"        # cache 키(10분)
ASSIST_CHAT_FRAG = "assist-chat"   # 비서 「채팅」 절 cache 키(10분, SPACES_FRAG 와 같은 TTL) — #2348 판 2
ASSIST_ROOMS = 6                   # 비서 절에 싣는 방 수(활동 순 위, 판단 61)
ASSIST_MSGS = 5                    # 방 판에 싣는 최근 메시지 수(판단 61)
COLLECT_LIMIT = 200                # 구독 한 공간에서 한 발사에 끌어오는 상한
PROMPT_CHAT_MAX = 30               # 프롬프트 절에 싣는 건수
PROMPT_TEXT_MAX = 300              # 한 건 본문 상한(자)
PAGE_LIMIT = 50                    # 대화 창 첫 화면·「이전 더 보기」 한 번에 받는 수
CONTEXT_EACH = 25                  # 점프 모드(이슈에서 연 원문) 앞뒤 각각
GROUP_GAP_SEC = 300                # 같은 발신자를 한 묶음으로 보는 간격(초)
TYPE_LABEL = {"SPACE": "공간", "GROUP_CHAT": "그룹", "DIRECT_MESSAGE": "DM"}
WEEKDAYS = "월화수목금토일"
EMPTY_TEXT = "(본문 없음 — 카드/이모지/첨부)"

# ── 채팅 전달·구독 표(이슈 #596) — 판 G 에서 `tracker.SCHEMA` 에서 옮겨 왔다. 결정 로그와 표를
# 가른다: 발사 프롬프트의 로그 창(PROMPT_LOG_MAX)이 채팅으로 채워지면 결정 지침이 밀려난다.
# 플러그인 표 자리(`reg.schema`)가 `tracker.connect` 마다 돌리므로 전부 `IF NOT EXISTS` 다.
# 플러그인을 꺼도 이미 만든 표와 행은 남는다.
SCHEMA = """
CREATE TABLE IF NOT EXISTS issue_chat (
  id INTEGER PRIMARY KEY,
  issue_id INTEGER NOT NULL,
  space TEXT NOT NULL,
  space_label TEXT NOT NULL,
  msg TEXT NOT NULL UNIQUE,
  at TEXT NOT NULL,
  sender TEXT NOT NULL,
  text TEXT NOT NULL,
  via TEXT NOT NULL DEFAULT 'pick',
  added_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_issue_chat_issue ON issue_chat(issue_id, at);
CREATE TABLE IF NOT EXISTS issue_chat_sub (
  id INTEGER PRIMARY KEY,
  issue_id INTEGER NOT NULL,
  space TEXT NOT NULL,
  space_label TEXT NOT NULL,
  cursor TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(issue_id, space)
);
"""


def purge_issue(conn, iid):
    """이슈 삭제 정리 훅(`reg.schema(on_issue_delete=)`) — `tracker.delete` 가 이슈 행을 지우기 바로
    앞에서 부른다. 채팅 전달·구독(이슈 #596) — 안 지우면 `msg UNIQUE` 때문에 그 메시지가
    어떤 이슈에도 다시 전달되지 않는다(최종 리뷰 F2). commit 은 `tracker.delete` 가 한다."""
    conn.execute("DELETE FROM issue_chat WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM issue_chat_sub WHERE issue_id=?", (iid,))


def chat_add(conn, iid, rows, via):
    """전달 메시지 넣기. msg 유니크 충돌(같은 메시지 재전달)은 건너뛴다.
    넣은 수를 돌려준다. commit 은 호출자."""
    n = 0
    added = tracker._now()
    for r in rows:
        cur = conn.execute(
            "INSERT OR IGNORE INTO issue_chat"
            " (issue_id, space, space_label, msg, at, sender, text, via, added_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (int(iid), r["space"], r["space_label"], r["msg"], r["at"],
             r["sender"], r["text"], via, added))
        n += cur.rowcount
    return n


def chat_rows(conn, iid, limit=None):
    sql = "SELECT * FROM issue_chat WHERE issue_id=? ORDER BY at DESC, id DESC"
    args = [int(iid)]
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args)]


def chat_count(conn, iid):
    return conn.execute("SELECT COUNT(*) FROM issue_chat WHERE issue_id=?",
                        (int(iid),)).fetchone()[0]


def chat_sub_add(conn, iid, space, space_label, cursor):
    """구독 한 건. (이슈, 공간) 중복이면 None."""
    try:
        cur = conn.execute(
            "INSERT INTO issue_chat_sub (issue_id, space, space_label, cursor, created_at)"
            " VALUES (?,?,?,?,?)",
            (int(iid), space, space_label, cursor, tracker._now()))
    except sqlite3.IntegrityError:
        return None
    return cur.lastrowid


def chat_sub_remove(conn, sub_id):
    return conn.execute("DELETE FROM issue_chat_sub WHERE id=?",
                        (int(sub_id),)).rowcount == 1


def chat_subs(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_chat_sub WHERE issue_id=? ORDER BY id", (int(iid),))]


def chat_sub_advance(conn, sub_id, cursor):
    conn.execute("UPDATE issue_chat_sub SET cursor=? WHERE id=?",
                 (cursor, int(sub_id)))


def _run(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT,
                           cwd=GAPI_DIR)
    except (subprocess.SubprocessError, OSError) as e:
        # 타임아웃(TimeoutExpired)·실행 파일 없음(FileNotFoundError) 등도 호출자가
        # 계약대로 `except RuntimeError:` 하나로 잡게 통일한다.
        raise RuntimeError(str(e)) from e
    if p.returncode != 0:
        tail = ((p.stderr or "").strip() + "\n"
                + (p.stdout or "").strip()).strip().splitlines()
        raise RuntimeError(tail[-1] if tail else f"종료코드 {p.returncode}")
    return p.stdout


def _jsonl(text):
    rows = []
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def fetch_spaces():
    return _jsonl(_run([GCHAT_PY, "gchat.py", "spaces", "--json"]))


def fetch_messages(space, since=None, limit=COLLECT_LIMIT, before=None):
    """오래된 순 메시지. `since` 만 주면 그 뒤 첫 limit 건, `before` 를 주면 그 앞
    최신 limit 건(gchat 이 DESC 로 받아 뒤집는다)."""
    argv = [GCHAT_PY, "gchat.py", "messages", space, "--json", "--limit", str(int(limit))]
    if since:
        argv += ["--since", since]
    if before:
        argv += ["--before", before]
    return _jsonl(_run(argv))


def _kst(rfc):
    """Chat API 의 `createTime` 은 UTC `Z` — 저장·표시는 KST 로 통일한다."""
    try:
        return datetime.datetime.fromisoformat(
            rfc.replace("Z", "+00:00")).astimezone(KST).isoformat(timespec="seconds")
    except (ValueError, AttributeError):
        return rfc or ""


# 이보다 앞선 시각은 「시각 없음」으로 본다(#760 G1-24) — 활동이 없는 공간이 epoch 0
# (`1970-01-01`)을 달고 와 목록에 `1970/1/1` 로 섰다. 가장 오래된 실제 날짜처럼
# 읽히므로 못 읽은 값과 같게 접는다(빈 표기·목록 맨 뒤). Chat 이 세상에 나오기 전이라
# 진짜 활동이 이 선에 걸릴 일은 없다.
_TS_FLOOR_YEAR = 2000


def _ts(v):
    """시각 문자열(RFC3339 `Z`·오프셋·소수 초) → aware datetime, 못 읽으면 None.
    화면의 정렬·날짜 가르기·기준 시각 검사가 쓴다. 문자열로 비교하면 `Z`·`+09:00`·
    소수 초 자릿수가 섞일 때 순서가 틀린다. 오프셋 없는 값은 KST 로 본다(gchat
    `parse_since` 와 같은 규칙). `_TS_FLOOR_YEAR` 앞의 값(epoch 0)도 None 이다."""
    try:
        dt = datetime.datetime.fromisoformat(str(v or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.year < _TS_FLOOR_YEAR:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=KST)


def _now_kst(now=None):
    now = now or datetime.datetime.now(KST)
    return (now if now.tzinfo else now.replace(tzinfo=KST)).astimezone(KST)


def _to_row(m, space, space_label):
    return {"space": space, "space_label": space_label, "msg": m["name"],
            "at": _kst(m["at"]), "sender": m.get("sender") or m.get("sender_id") or "?",
            "text": m.get("text") or ""}


def collect_for_launch(conn, iid):
    """구독마다 커서 이후 메시지를 끌어와 issue_chat 에 넣고 커서를 마지막
    메시지 시각으로 전진시킨다. (넣은 수, 실패한 공간 label 목록). 넣기와 커서
    전진은 같은 연결 안에서 하고 commit 은 호출자 — 실패하면 둘 다 안 남아
    다음 발사가 다시 시도한다(중복은 msg 유니크가 막는다)."""
    total, failed = 0, []
    for sub in chat_subs(conn, iid):
        try:
            msgs = fetch_messages(sub["space"], since=sub["cursor"], limit=COLLECT_LIMIT)
        except (RuntimeError, subprocess.SubprocessError, OSError, ValueError):
            failed.append(sub["space_label"])
            continue
        if not msgs:
            continue
        total += chat_add(
            conn, iid, [_to_row(m, sub["space"], sub["space_label"]) for m in msgs], "sub")
        chat_sub_advance(conn, sub["id"], max(_kst(m["at"]) for m in msgs))
    return total, failed


def _fold(text, limit=PROMPT_TEXT_MAX):
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"


def prompt_block(iid):
    """발사 프롬프트의 채팅 절('' 또는 '\\n채팅 전달분…\\n'). 전달·구독이 없는
    이슈는 '' — 종전 프롬프트와 바이트 동일. 어떤 실패도 '' 로 접는다
    (_logs_block·_files_block 과 같은 격리 원칙: 채팅이 없어도 발사는 된다)."""
    try:
        conn = tracker.connect()
        try:
            subs = chat_subs(conn, iid)
            failed = []
            if subs:
                _n, failed = collect_for_launch(conn, iid)
                conn.commit()
            rows = chat_rows(conn, iid, limit=PROMPT_CHAT_MAX)
            total = chat_count(conn, iid)
            subs = chat_subs(conn, iid)
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return ""
    if not rows and not subs:
        return ""
    lines = [f"- {r['at'][5:16].replace('T', ' ')} {r['sender']}: {_fold(r['text'])}"
             for r in rows]
    if total > len(rows):
        lines.append(f"(외 {total - len(rows)}건 — 이슈 페이지 채팅 카드)")
    for s in subs:
        lines.append(
            f"구독 공간: {s['space_label']} — 실행 중 캐치업은\n"
            f"  cd {GAPI_DIR} && {GCHAT_PY} gchat.py messages "
            f"\"{s['space']}\" --since {s['cursor']}")
    for label in failed:
        lines.append(f"(구독 공간 {label} 수집 실패 — 직접 캐치업)")
    return (f"\n채팅 전달분(최근이 위, 최대 {PROMPT_CHAT_MAX}건 — 전체는 이슈 페이지 "
            "채팅 카드):\n" + "\n".join(lines) + "\n")


def _jump_url(r, iid):
    """이슈 채팅 카드 행 → 대화 창 점프 모드(원문 앞뒤 맥락). `at` 은 issue_chat.at
    (KST 초 단위) 그대로다 — `_q` 가 `+09:00` 을 인코딩해야 재파싱 때 공백이 안 된다."""
    return (_room_url(r["space"], r["space_label"] or r["space"], str(int(iid)))
            + f"&msg={_q(r['msg'])}&at={_q(r['at'])}")


def render_card(token, iid, rows, subs):
    """이슈 상세의 채팅 카드 — 전달분 최근 5건 + 구독 목록(해지 폼) + 방 화면(`/assist/chat`) 링크.
    행은 대화 창 점프 링크다(이슈 #605) — 누르면 원문 앞뒤 맥락이 열리고 강조된다."""
    items = "".join(
        f'<a class="row" href="{ui.addr(ui.esc(_jump_url(r, iid)))}"><div class="row-main">'
        f'<div class="row-name">{ui.esc(r["sender"])}'
        f' <span class="row-detail">{ui.esc(r["at"][5:16].replace("T", " "))}'
        f' · {ui.esc(r["space_label"])}</span></div>'
        f'<div class="row-detail">{ui.esc(_fold(r["text"], 160))}</div>'
        '</div></a>' for r in rows[:5])
    tracker_count = len(rows)
    sub_items = "".join(
        '<div class="row"><div class="row-main"><div class="row-name">'
        f'{ui.icon("notifications")} {ui.esc(s["space_label"])}</div>'
        f'<div class="row-detail">커서 {ui.esc(s["cursor"][:16].replace("T", " "))}'
        ' — 발사 때 이 시각 이후 메시지를 싣는다</div></div>'
        f'<form action="{ui.base()}/chat/unsubscribe" method="post" '
        'onsubmit="return confirm(\'구독을 해지할까요? 전달된 메시지는 남습니다\')">'
        f'{ui.hidden("token", token)}{ui.hidden("sub", str(s["id"]))}'
        f'{ui.hidden("issue", str(int(iid)))}'
        f'<button type="submit" class="btn sm danger" aria-label="구독 해지"{ui.tip("이 공간 구독을 해지한다")}>'
        f'{ui.icon("close")}</button></form></div>' for s in subs)
    head = (f'<div class="card-head"><span class="card-title">{ui.icon("mail")} 채팅'
            f' <span class="row-detail">전달 {tracker_count}건 · 구독 {len(subs)}개</span></span>'
            f'<span class="card-acts"><a href="{ui.base()}/assist/chat?issue={int(iid)}">{ui.icon("open_in_new")} 채팅 화면</a></span></div>')
    body = (f'<div class="rows">{items}</div>' if items else "") + \
           (f'<div class="rows">{sub_items}</div>' if sub_items else "")
    if not body:
        body = '<div class="row-detail">전달된 메시지가 없다 — 채팅 화면에서 골라 보낸다.</div>'
    return f'<div class="card">{head}{body}</div>'


EMPTY_CARD = "채팅 전달 0"     # 전달분도 구독도 없다는 표 — 조각의 둘째 값


def issue_card(token, iid):
    """조각 `issue.chat_card`(판 G) — `(html, 빈 이름)`. 전달분이나 구독이 있으면 빈 이름이 빈 글이고 html 은 채팅 카드다
    (이슈 상세가 세션 칸 뒤에 세운다). 둘 다 없으면 이름이 `EMPTY_CARD` 이고 html 은 세션 칸 끝에 끼우는 「구글 채팅에서
    메시지 가져오기」 한 줄이다(이슈 #20621 답 27). 행·구독은 제 연결로 읽는다."""
    conn = tracker.connect()
    try:
        rows = chat_rows(conn, iid)
        subs = chat_subs(conn, iid)
    finally:
        conn.close()
    if rows or subs:
        return render_card(token, iid, rows, subs), ""
    return (f'<a class="ses-chat" href="{ui.base()}/assist/chat?issue={int(iid)}">'
            f'{ui.icon("arrow_right_alt")}구글 채팅에서 메시지 가져오기</a>'), EMPTY_CARD


# --- 방 화면(`/assist/chat`)·fragment·전달/구독 핸들러(이슈 #596 Task 5) ------


def _f(form, k):
    return (form.get(k) or [""])[0].strip()


def _fl(form, k):
    return [v for v in (form.get(k) or [])]


def _q(v):
    """302 URL 조각 인코딩. 기본 safe='/' 라 공간 이름(`spaces/AAA`)의 구분자는
    그대로 남고, KST 오프셋의 `+`·한글 라벨은 %-인코딩돼 재파싱(`parse_qs`)
    때 `+`→공백으로 안 뭉개진다."""
    return urllib.parse.quote(str(v))


def _q1(q, k):
    return (q.get(k) or [""])[0]


def _room_url(space, label, issue=""):
    """대화 창 주소(최신 모드). 이슈 칸 기본값은 있을 때만 싣는다."""
    url = f"/assist/chat?space={_q(space)}&label={_q(label)}"
    return url + (f"&issue={_q(issue)}" if issue else "")


def _issue_or_none(conn, raw):
    """설계서 「오류 처리」: 이슈 번호가 없거나 닫힌 이슈는 None — 화면에
    경고만 내고 아무것도 쓰지 않는다(최종 리뷰 F4). "닫힌" 은 `done` 뿐이다
    — `doing`·`hold` 는 진행 중인 이슈라 이전대로 받는다(수리 라운드 2,
    F4 회귀: `state != "open"` 로 걸렀더니 `doing`·`hold` 까지 밀려났다).
    `tracker.set_owner_hint` 가 완료 판정에 쓰는 리터럴('done')과 맞춘다."""
    try:
        iid = int(raw)
    except (TypeError, ValueError):
        return None
    row = tracker.get(conn, iid)
    if row is None or row["state"] == "done":
        return None
    return row


def _back_card():
    return f'<p class="meta"><a href="{ui.base()}/assist/chat">← 채팅 화면으로</a></p>'


def _alert_page(title, detail, why=""):
    return 200, ui.page("채팅", ui.alert(title, detail, why) + _back_card(), active="/assist"), ""


def activity_label(raw, now=None):
    """공간 목록 오른쪽 활동 표기(KST) — 오늘 `오늘 10:46`, 어제 `어제`, 올해 `9/10`,
    그 전 `2025/9/10`, 빈 값·못 읽는 값은 ''. 날짜는 KST 로 가른다(UTC 로 가르면 새벽
    활동이 어제로 읽힌다). `now` 를 받는 순수 함수 — 테스트가 날짜를 고정한다."""
    dt = _ts(raw)
    if dt is None:
        return ""
    now = _now_kst(now)
    d = dt.astimezone(KST)
    days = (now.date() - d.date()).days
    if days <= 0:                      # 시계가 조금 앞선 값('내일')도 오늘로 친다
        return f"오늘 {d:%H:%M}"
    if days == 1:
        return "어제"
    if d.year == now.year:
        return f"{d.month}/{d.day}"
    return f"{d.year}/{d.month}/{d.day}"


def day_label(day, now=None):
    """대화 창 날짜 구분선 표기 — `9월 15일 화요일`. 올해가 아니면 연도를 앞에 붙인다
    (「이전 더 보기」로 해를 넘기면 같은 월·일이 연도 없이 두 번 나온다)."""
    head = f"{day.month}월 {day.day}일 {WEEKDAYS[day.weekday()]}요일"
    return head if day.year == _now_kst(now).year else f"{day.year}년 {head}"


def _by_activity(rows):
    """최근 활동 내림차순, 활동 시각이 비었거나 못 읽는 공간은 맨 뒤(받은 순서 유지)."""
    def key(r):
        dt = _ts(r.get("last_active"))
        return (0, -dt.timestamp()) if dt else (1, 0.0)
    return sorted(rows, key=key)


def _space_row(r, selected, now):
    name = r.get("name") or ""
    label = str(r.get("label") or name)
    raw = r.get("last_active") or ""
    kind = r.get("type") or ""
    # title 은 전문(#760 G1-26) — 이름 칸이 말줄임(`.chat-space-name`)이라 1024·1280
    # 목록에서 35행 중 19행이 잘렸는데 전문을 볼 길이 없었다(말줄임 + title 관례).
    # href 뒤에 둔다 — 고른 행 찾기가 `class=… href=` 순서에 기댄다.
    # 거르기는 공용 칸(web/filterbox.js 기본 엔진, 이슈 #20007 판 3)이 `data-title` 로 하고 칠하기는 `data-wd-name` 자리다.
    # `data-keepq` — 치는 동안 행 주소에 거르기 글(`q`)이 실려 방을 옮겨도 거르기가 남는다(결정 이력 7).
    return (f'<a class="row chat-space{" sel" if name == selected else ""}" '
            f'href="{ui.addr(ui.esc(_room_url(name, label)))}" data-title="{ui.esc(label)}" data-keepq '
            f'title="{ui.esc(label)}">'
            f'<span class="row-main"><span class="chat-space-name" data-wd-name>{ui.esc(label)}</span> '
            f'<span class="chat-space-type">{ui.esc(TYPE_LABEL.get(kind, kind))}</span></span>'
            f'<time class="chat-space-at" datetime="{ui.esc(raw)}">'
            f'{ui.esc(activity_label(raw, now))}</time></a>')


def render_spaces_fragment(fresh=False, selected="", now=None):
    """공간 목록 카드(fragment, 10분 캐시) — 최근 활동순 + 공용 거르기 칸(`ui.filter_box`, 이슈 #20007 판 3).
    칸은 빈 채로 그린다 — 조각이 캐시·뒤 갱신으로 갈려 서므로 글은 화면 스크립트(`chat_ui.CHAT_JS` 의 `adopt`)가
    주소 `q` 에서 되살리고 `web/filterbox.js` 기본 엔진이 `[data-wd-spaces]` 안 `data-title` 행을 거른다.
    실패는 alert 카드 — 낡은 값을 현재로 안 읽게."""
    rows, age, err, refreshing = cache.cached(SPACES_FRAG, fetch_spaces, fresh, ttl=600)
    now = _now_kst(now)
    if rows:
        body = (ui.filter_box("공간 이름", "공간", keys=("f",), lst="[data-wd-spaces]")
                + '<div class="rows chat-spaces" data-wd-spaces>'
                + "".join(_space_row(r, selected, now) for r in _by_activity(rows))
                + '</div>' + ui.filter_zero("공간이"))
    else:
        body = '<p class="meta">공간이 없다.</p>'
    # 백그라운드 갱신 뒤 바꿔 끼울 때도 고른 공간 표시(`sel`)가 남게 selected 를 싣는다
    refetch = f"/fragment/chat-spaces?selected={_q(selected)}" if refreshing else None
    return assist.frag_card(f'{ui.icon("mail")} 공간', len(rows), body, age, "/assist/chat", err, refetch)


def fetch_room_previews():
    """비서 「채팅」 절의 원천 — 활동 순 위 `ASSIST_ROOMS` 개 공간 dict 에 `msgs`(최근 `ASSIST_MSGS` 건, 오래된 순 —
    since·before 없이 부르면 gchat 이 최신 limit 건을 뒤집어 준다, `_load_room` 과 같은 길)와 `err`(그 방 메시지를 못
    받은 사유, 없으면 "")를 붙인다. 공간 목록 실패는 그대로 올린다 — 절 전체가 경고 카드가 된다. 방 하나의 실패는
    `err` 로 접어 그 방 행은 서고 판에 사유가 뜬다. 단 방이 **모두** 실패하면 첫 사유로 `RuntimeError` 를 올린다 —
    접어서 돌려주면 `cache.cached` 가 성공으로 보고 좋은 캐시를 실패 행 여섯으로 10분 덮는다(캐시 계약 「실패는 캐시에
    남기지 않는다」). 올리면 백그라운드 갱신은 낡은 값을 지키고, 새로고침은 낡은 값 + 「갱신 실패」를 낸다.
    일부만 실패하면 실패한 방은 캐시에 그 방의 미리보기가 있을 때 그것을 잇되 사유(`err`)는 지우지 않는다 — 행이
    낡은 미리보기 아래 「갱신 실패 — 사유」를 단다. 사유를 지우면 거듭 실패하는 방이 낡은 값을 표시 없이 이어 간다.
    방 메시지는 동시에 받는다(순차면 새로고침이 방 수만큼 gchat 왕복을 기다렸다 — 사본 콘솔 실측 22.7초). 공간 목록은
    먼저 혼자 받는다 — 그 호출이 만료 토큰을 갱신해 두어 병렬 호출이 토큰 파일을 함께 쓰지 않는다."""
    old = cache.load(ASSIST_CHAT_FRAG, ttl=float("inf"))
    kept = {r.get("name"): r["msgs"] for r in (old[0] if old else []) if isinstance(r, dict) and r.get("msgs")}
    rooms = _by_activity(fetch_spaces())[:ASSIST_ROOMS]

    def one(r):
        try:
            return fetch_messages(r.get("name") or "", limit=ASSIST_MSGS), ""
        except (RuntimeError, ValueError) as e:      # ValueError — 깨진 jsonl 한 줄도 그 방에서 멈춘다
            return [], str(e) or e.__class__.__name__

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(rooms))) as pool:
        got = list(pool.map(one, rooms))
    out = []
    for r, (msgs, err) in zip(rooms, got):
        if err and r.get("name") in kept:            # 사유는 그대로 둔다 — 아래 「모두 실패」 판정도 이 err 로 선다
            msgs = kept[r.get("name")]
        out.append(dict(r, msgs=msgs, err=err))
    if out and all(r["err"] for r in out):
        raise RuntimeError(out[0]["err"])
    return out


def _preview_line(m):
    """판 미리보기 한 줄 — 보낸 사람(` <` 앞) · `HH:MM` · 본문 160자."""
    sender = (m.get("sender") or m.get("sender_id") or "?").split(" <", 1)[0].strip() or "?"
    dt = _ts(m.get("at"))
    hhmm = dt.astimezone(KST).strftime("%H:%M") if dt else "?"
    text = _fold(m.get("text"), 160) or EMPTY_TEXT
    return f'<p class="meta"><b>{ui.esc(sender)}</b> {ui.esc(hhmm)} · {ui.esc(text)}</p>'


def _assist_room_row(r, now):
    """방 하나 — 행 → 판(#2308). 판의 줄 둘(판단 30)과 주 동작은 모두 방 화면으로 간다 — 고르기·구독은 거기서 한다."""
    name = r.get("name") or ""
    label = str(r.get("label") or name)
    kind = r.get("type") or ""
    tail = " · ".join(x for x in (TYPE_LABEL.get(kind, kind), activity_label(r.get("last_active"), now)) if x)
    room = _room_url(name, label)
    # 주소 칸마다 `ui.addr` 를 그 자리에서 부른다 — 접두 그물(`tests/test_base_path.py`)이 소스 식을 잰다
    lines = (f'<a class="mi" href="{ui.addr(ui.esc(room))}">{ui.icon("attach_file")}메시지 골라 이슈에 붙이기</a>'
             f'<a class="mi" href="{ui.addr(ui.esc(room))}">{ui.icon("notifications")}이 방을 이슈에 구독</a>')
    main = f'<a class="mi" href="{ui.addr(ui.esc(room))}">{ui.icon("arrow_right_alt")}방 전체 열기</a>'
    if r.get("msgs"):
        info = "".join(_preview_line(m) for m in r["msgs"])
        if r.get("err"):                             # 낡은 미리보기를 이어 받은 방 — 현재로 안 읽게 사유를 단다
            info += f'<p class="meta">{ui.icon("warning")} 갱신 실패 — {ui.esc(r["err"])}</p>'
    elif r.get("err"):
        info = f'<p class="meta">{ui.icon("warning")} 메시지를 못 가져왔다 — {ui.esc(r["err"])}</p>'
    else:
        info = '<p class="meta">메시지가 없다.</p>'
    return rowpanel.row(key=f"chat-{name}", icon="chat", title_html=ui.esc(label), tail_html=ui.esc(tail),
                        acts_html=rowpanel.acts(lines, main), info_html=info)


def _assist_rooms_door():
    return (f'<p class="meta"><a href="{ui.base()}/assist/chat">{ui.icon("format_list_bulleted")} 방 모두 보기</a>'
            '</p>')


def render_assist_chat_fragment(fresh=False, now=None):
    """비서 「채팅」 절(fragment, 10분 SWR — 일정·메일 조각과 같은 계약). 공간 목록을 못 받으면(캐시도 없으면) 같은 카드
    틀에 경고와 끝 줄 「방 모두 보기」를 그린다 — `gscreens.frag` 의 일반 경고로 떨어지면 그 문이 사라진다."""
    title = f'{ui.icon("chat")} 채팅'
    try:
        rooms, age, err, refreshing = cache.cached(ASSIST_CHAT_FRAG, fetch_room_previews, fresh, ttl=600)
    except Exception as e:  # noqa: BLE001 — 공간 목록 실패만 이 카드에 접는다(렌더 결함은 gscreens.frag 로 간다)
        return (f'<div class="card"><div class="card-head"><span class="card-title">{title}</span></div>'
                + ui.alert("채팅방을 못 가져왔다", str(e) or e.__class__.__name__, "gchat.py auth 상태를 확인한다")
                + _assist_rooms_door() + ui.refresh_line("/assist") + "</div>")
    now = _now_kst(now)
    body = (f'<div class="rp-list">{"".join(_assist_room_row(r, now) for r in rooms)}</div>' if rooms
            else '<p class="meta">채팅방이 없다.</p>')
    return assist.frag_card(title, len(rooms), body + _assist_rooms_door(), age, "/assist", err,
                            "/fragment/assist-chat" if refreshing else None, tail=True)


def render_page(token, q, fresh=False):
    """`/assist/chat` 한 장. 쿼리 `msg`+`at` 이 있으면 점프 모드(이슈 채팅 카드에서 연 원문 앞뒤),
    없으면 최신 모드. 옛 `since` 쿼리는 더 안 읽는다 — 옛 링크는 최신으로 열린다."""
    space = _q1(q, "space")
    label = _q1(q, "label") or space
    issue_pref = _q1(q, "issue")
    picked, dup, subscribed = _q1(q, "picked"), _q1(q, "dup"), _q1(q, "subscribed")
    toast = ""
    if picked:
        toast = ui.alert("전달했다", f"이슈에 {ui.esc(picked)}건 전달" + (f"(중복 {ui.esc(dup)}건 제외)" if dup and dup != "0" else ""), "") if picked != "0" else \
                ui.alert("새로 전달된 것이 없다", f"고른 {ui.esc(dup)}건이 모두 이미 전달돼 있다", "")
    if subscribed:
        toast += ui.alert("구독했다", "이 공간의 모든 새 메시지가 발사 때 이슈에 쌓인다 — 이슈 전용 공간에만 켜라", "")
    left = ui.frag(f"/fragment/chat-spaces?selected={_q(space)}" + ("&fresh=1" if fresh else ""),
                   "공간", ic="mail")
    # 빈 방 안내는 방향을 안 말한다(#760 G1-25) — 900px 미만은 한 칸이라 목록이 위,
    # 이 카드가 목록 35행 **아래** 맨 끝에 서서 「왼쪽에서」 가 없는 자리를 가리켰다.
    # 한 칸 배치에선 아예 숨긴다(`chat_ui.CHAT_CSS` 의 `.chat-noroom`). `.chat-pick` 은
    # 메시지 고르기 체크박스 이름이라 쓰면 안 된다 — 숨김 규칙이 체크박스까지 먹는다.
    right = (_room_card(token, space, label, issue_pref, _q1(q, "msg"), _q1(q, "at")) if space else
             '<div class="card chat-noroom"><div class="row-detail">'
             '공간을 고르면 대화가 여기 열린다.</div></div>')
    # 화면 전용 CSS·JS 는 셸 번들(ui.SHELL_JS_PARTS)이 아니라 이 본문에 싣는다 — 번들에
    # 넣으면 모든 화면이 짐을 진다. 공간 거르기는 공간을 고르기 전에도 돌아야 해 늘 싣는다.
    # 공용 거르기 모듈(`ui.FILTERBOX_JS`)은 화면 스크립트 앞 — `adopt` 가 조각의 칸에 `wdFilter.mount` 를 부른다.
    return ui.page("채팅", chat_ui.CHAT_CSS + toast + f'<div class="chat-cols">{left}{right}</div>'
                   f"<script>{ui.FILTERBOX_JS}</script><script>{chat_ui.CHAT_JS}</script>", active="/assist")


def _issue_datalist(conn):
    opts = "".join(f'<option value="{r["id"]}">#{r["id"]} {ui.esc(r["title"])}</option>'
                   for r in tracker.list_issues(conn, state="open", limit=50))
    return f'<datalist id="chat-issues">{opts}</datalist>'


def _already(conn, space):
    """이 공간에서 이미 어느 이슈엔가 전달된 메시지 → 이슈 번호(`issue_chat.msg` 유니크)."""
    return {r["msg"]: r["issue_id"] for r in conn.execute(
        "SELECT msg, issue_id FROM issue_chat WHERE space=?", (space,))}


def _msg_key(m):
    dt = _ts(m.get("at"))
    return (0, dt.timestamp()) if dt else (1, 0.0)


def _load_room(space, target, at):
    """(오래된 순 메시지, 점프 모드인가, 목표를 찾았나, 더 오래된 것이 남았을 수 있나).
    `msg` 가 있어도 `at` 을 못 읽으면 범위를 못 잡으니 최신 모드로 연다."""
    at_dt = _ts(at) if target else None
    if at_dt is None:
        msgs = fetch_messages(space, limit=PAGE_LIMIT)
        return msgs, False, False, len(msgs) == PAGE_LIMIT
    # `at` 은 초 단위로 잘린 KST(issue_chat.at)라 원문 createTime 은 [at, at+1초) 안에
    # 있다 — 기준을 1초 뒤로 잡아야 목표가 `older`(createTime < 기준) 쪽에 든다.
    pivot = (at_dt.replace(microsecond=0) + datetime.timedelta(seconds=1)).isoformat()
    older = fetch_messages(space, before=pivot, limit=CONTEXT_EACH)
    newer = fetch_messages(space, since=pivot, limit=CONTEXT_EACH)
    by_name = {}
    for m in older + newer:
        by_name.setdefault(m.get("name"), m)
    msgs = sorted(by_name.values(), key=_msg_key)
    return msgs, True, target in by_name, len(older) == CONTEXT_EACH


def _room_card(token, space, label, issue_pref, target, at):
    """오른쪽 대화 창 카드(계약 §3.2). 조회 실패는 대화 창 자리에 alert."""
    try:
        msgs, jump, found, more = _load_room(space, target, at)
    except (RuntimeError, subprocess.SubprocessError, OSError, ValueError) as e:
        return ui.alert("메시지를 못 가져왔다", str(e) or e.__class__.__name__,
                        "gchat.py auth 상태·API 를 확인한다")
    conn = tracker.connect()
    try:
        datalist = _issue_datalist(conn)
        already = _already(conn, space)
    finally:
        conn.close()
    latest = ui.esc(_room_url(space, label, issue_pref))
    head = (f'<div class="card-head"><span class="card-title">{ui.icon("mail")} {ui.esc(label)}'
            f' <span class="row-detail" data-chat-count>{len(msgs)}건</span></span>'
            '<div class="chat-search" role="search">'
            '<input type="search" class="chat-q" placeholder="불러온 범위에서 찾기" '
            'aria-label="불러온 메시지에서 찾기"><span class="chat-hits" aria-live="polite"></span>'
            # 글리프 화살표다 — MSR 부분 폰트에 keyboard_arrow_up/down 이 없다(없는 이름은
            # 글자 그대로 뜨고 tests/test_icons.py 가 막는다)
            '<button type="button" class="btn chat-prev" aria-label="이전 결과">↑</button>'
            '<button type="button" class="btn chat-next" aria-label="다음 결과">↓</button>'
            '</div></div>')
    ctx = older_bar = newer_bar = target_attr = ""
    if jump:
        miss = ("" if found else f'<br>{ui.icon("warning")} 원문을 이 범위에서 찾지 못했다 — '
                "삭제됐거나 볼 수 없는 메시지일 수 있다")
        ctx = (f'<div class="chat-ctx row-detail">이슈에서 연 원문 앞뒤 · '
               f'<a href="{ui.addr(latest)}">최신 메시지로</a>{miss}</div>')
        newer_bar = f'<div class="chat-newer-bar"><a href="{ui.addr(latest)}">최신 메시지로</a></div>'
        target_attr = f' data-chat-target="{ui.esc(target)}"'
    if more and msgs:
        older_bar = ('<div class="chat-older-bar"><button type="button" class="btn chat-older" '
                     f'data-before="{ui.esc(msgs[0].get("at") or "")}">이전 {PAGE_LIMIT}건 더 보기'
                     '</button></div>')
    log = (render_messages(msgs, already) if msgs
           else '<p class="meta chat-empty-log">메시지가 없다.</p>')
    form = (f'<form method="post" action="{ui.base()}/chat/pick" class="chat-form" data-draft="chat-pick:{ui.esc(space)}">'
            f'{ui.hidden("token", token)}{ui.hidden("space", space)}{ui.hidden("space_label", label)}'
            # 구독 버튼(같은 폼의 formaction)이 읽는 커서 — 렌더 이후의 새 메시지부터 싣는다
            f'{ui.hidden("since", datetime.datetime.now(KST).isoformat(timespec="seconds"))}'
            f'<div class="chat-log" data-space="{ui.esc(space)}" data-label="{ui.esc(label)}"{target_attr}>'
            f'{older_bar}{log}{newer_bar}</div>'
            '<div class="chat-bar"><span class="chat-selcount" data-chat-selcount>0건 선택</span>'
            f'<input name="issue" list="chat-issues" placeholder="이슈 #" value="{ui.esc(issue_pref)}" '
            'size="6" required inputmode="numeric">'
            # disabled 없이 낸다 — 0건일 때 끄는 건 스크립트 몫이라 스크립트가 죽어도 전달은 된다
            f'<button type="submit" class="btn chat-send">{ui.icon("send")} 전달</button>'
            f'<button type="submit" class="btn chat-sub" formaction="{ui.base()}/chat/subscribe"'
            f'{ui.tip("이 공간의 새 메시지를 발사 때마다 이슈에 싣는다 — 이슈 전용 공간에만")}>'
            f'{ui.icon("notifications")} 구독</button></div></form>')
    return f'<div class="card chat-room" data-chat-room>{head}{ctx}{form}{datalist}</div>'


def render_messages(msgs, already, now=None):
    """메시지 조각 — 날짜 구분선 + 말풍선(계약 §3.3). 본 화면과 older fragment 가 **같은
    함수**로 낸다. 구분선·묶음(`chat-cont`)은 조각 안에서만 판단한다 — 조각을 위에 끼울
    때의 이음새는 화면 스크립트가 고친다.

    폼 짝 계약(#596 F1): 체크박스는 글자 그대로 `name="msg" value="…"` 이고 hidden 넷은
    전달됨 메시지에도 싣는다 — `handle_pick` 이 `msg_all` 인덱스로 짝을 찾는다."""
    now = _now_kst(now)
    out, prev = [], None
    for m in msgs:
        name, raw = m.get("name") or "", m.get("at") or ""
        sid, sender, text = m.get("sender_id") or "", m.get("sender") or "", m.get("text") or ""
        dt = _ts(raw)
        k = dt.astimezone(KST) if dt else None
        day = k.date().isoformat() if k else ""
        if prev is None or day != prev[1]:
            out.append(f'<div class="chat-day" data-day="{day}">'
                       f'{ui.esc(day_label(k.date(), now) if k else "날짜 모름")}</div>')
        cont = bool(prev and sid and k and prev[2] and sid == prev[0] and day == prev[1]
                    and 0 <= (k - prev[2]).total_seconds() <= GROUP_GAP_SEC)
        prev = (sid, day, k)
        done = already.get(name)
        cls = ("chat-msg" + (" chat-mine" if m.get("mine") else "")
               + (" chat-cont" if cont else "") + (" chat-done" if done else ""))
        kst = _kst(raw)
        shown = sender.split(" <", 1)[0].strip() or sid or "?"
        tag = ' <span class="chat-tag">스레드 답글</span>' if m.get("thread_reply") else ""
        att = (f'<span class="chat-att">첨부 {ui.esc(m["attachments"])}</span>'
               if m.get("attachments") else "")
        badge = (f'<a class="chat-done-badge" href="{ui.base()}/issues/{int(done)}">#{int(done)} 전달됨</a>'
                 if done else "")
        out.append(
            f'<div class="{cls}" data-msg="{ui.esc(name)}" data-day="{day}" data-ts="{ui.esc(raw)}" '
            f'data-sender="{ui.esc(sid)}"><label class="chat-bubble">'
            f'<input type="checkbox" autocomplete="off" name="msg" value="{ui.esc(name)}" class="chat-pick"'
            f'{" disabled" if done else ""}>'
            f'{ui.hidden("msg_all", name)}{ui.hidden("at", kst or "?")}'
            f'{ui.hidden("sender", sender or sid or "?")}{ui.hidden("text", text or EMPTY_TEXT)}'
            f'<span class="chat-meta"><b class="chat-sender">{ui.esc(shown)}</b> '
            f'<time datetime="{ui.esc(kst)}">{k.strftime("%H:%M") if k else "?"}</time>{tag}</span>'
            f'<span class="chat-text{"" if text else " chat-empty"}">{textlinks.esc(text or EMPTY_TEXT)}</span>'
            f'{att}{badge}</label></div>')
    return "".join(out)


def _chunk_error(reason):
    return (f'<div class="chat-chunk" data-count="0" data-more="1" '
            f'data-error="{ui.esc(reason)}"></div>')


def render_older_fragment(q):
    """`GET /fragment/chat-older?space=&label=&before=` — 「이전 50건 더 보기」 조각.
    카드가 아니라 화면 스크립트가 대화 창 맨 위에 끼울 `chat-chunk` 라서 **실패도 같은
    모양(200 + data-error)으로 낸다** — fragment 라우트의 alert 접기는 카드 자리용이라
    조각을 기다리는 스크립트가 못 읽는다. `before` 는 가장 오래된 말풍선의 `data-ts`
    (원본 createTime) 그대로 넘기되, 시각으로 못 읽는 값은 gchat 인자로 보내지 않는다."""
    space, before = _q1(q, "space"), _q1(q, "before")
    if not space or _ts(before) is None:
        return _chunk_error("공간이나 기준 시각이 비었거나 잘못됐다 — 화면을 새로고침한다")
    try:
        msgs = fetch_messages(space, before=before, limit=PAGE_LIMIT)
        conn = tracker.connect()
        try:
            already = _already(conn, space)
        finally:
            conn.close()
        inner = render_messages(msgs, already)
    except Exception as e:  # noqa: BLE001 — 조각 모양을 지키는 것이 계약이다
        return _chunk_error(str(e) or e.__class__.__name__)
    oldest = (msgs[0].get("at") or "") if msgs else ""
    return (f'<div class="chat-chunk" data-count="{len(msgs)}" '
            f'data-more="{1 if len(msgs) == PAGE_LIMIT else 0}" data-before="{ui.esc(oldest)}">'
            f'{inner}</div>')


def handle_pick(form):
    """고른 메시지 → issue_chat(via='pick'). 성공만 302(/assist/chat?space=…&label=…&issue=N&picked=n&dup=k)."""
    space, label = _f(form, "space"), _f(form, "space_label")
    msgs = _fl(form, "msg")
    if not space or not msgs:
        return _alert_page("고른 메시지가 없다", "체크한 뒤 전달을 누른다")
    msg_all, at, sender = (_fl(form, k) for k in ("msg_all", "at", "sender"))
    # 브라우저는 폼을 보낼 때 줄바꿈을 CRLF 로 바꾼다(HTML 폼 인코딩 규칙) — 되돌리지
    # 않으면 API 원문(LF)과 다른 값이 쌓인다(#603 실측: DB 값 == API 값의 LF→CRLF).
    text = [t.replace("\r\n", "\n").replace("\r", "\n") for t in _fl(form, "text")]
    rows = []
    for m in msgs:
        try:
            i = msg_all.index(m)
            rows.append({"space": space, "space_label": label or space, "msg": m,
                         "at": at[i], "sender": sender[i], "text": text[i]})
        except (ValueError, IndexError):
            return _alert_page("폼이 어긋났다", f"{m} 의 짝 필드가 없다", "화면을 새로고침해 다시 고른다")
    try:
        conn = tracker.connect()
        try:
            row = _issue_or_none(conn, _f(form, "issue"))
            if not row:
                return _alert_page("없는 이슈", f"이슈 {_f(form, 'issue') or '(비움)'} 이 없다", "번호를 확인한다")
            n = chat_add(conn, row["id"], rows, "pick")
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _alert_page("저장하지 못했다", str(e) or e.__class__.__name__, "다시 시도해라 — 아무것도 바뀌지 않았다")
    return 200, "", (f"/assist/chat?space={_q(space)}&label={_q(label)}&issue={row['id']}"
                     f"&picked={n}&dup={len(rows) - n}")


def handle_subscribe(form):
    space, label, since = _f(form, "space"), _f(form, "space_label"), _f(form, "since")
    if not space:
        return _alert_page("공간이 없다", "화면에서 공간을 고른 뒤 누른다")
    try:
        conn = tracker.connect()
        try:
            row = _issue_or_none(conn, _f(form, "issue"))
            if not row:
                return _alert_page("없는 이슈", f"이슈 {_f(form, 'issue') or '(비움)'} 이 없다", "번호를 확인한다")
            sid = chat_sub_add(conn, row["id"], space, label or space,
                                       since or datetime.datetime.now(KST).isoformat(timespec="seconds"))
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _alert_page("저장하지 못했다", str(e) or e.__class__.__name__, "다시 시도해라")
    if sid is None:
        return _alert_page("이미 구독 중", f"이슈 #{row['id']} 가 이 공간을 이미 추적한다", "이슈 상세의 채팅 카드에서 해지할 수 있다")
    return 200, "", f"/assist/chat?space={_q(space)}&label={_q(label)}&issue={row['id']}&subscribed=1"


def handle_unsubscribe(form):
    try:
        conn = tracker.connect()
        try:
            ok = chat_sub_remove(conn, _f(form, "sub") or "0")
            conn.commit()
        finally:
            conn.close()
    except (sqlite3.Error, ValueError) as e:
        return _alert_page("해지하지 못했다", str(e) or e.__class__.__name__, "")
    if not ok:
        return _alert_page("없는 구독", "이미 해지됐거나 잘못된 번호다", "")
    iid = _f(form, "issue")
    return 200, "", f"/issues/{int(iid)}" if iid.isdigit() else "/assist/chat"
