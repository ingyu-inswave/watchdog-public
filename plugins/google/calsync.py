"""달력 미러 — 전용 구글 캘린더와 로컬 cal_event 를 맞춘다(이슈 #148 후속).

**소유권으로 가른다.** 관제소가 만든 이벤트(`owned=1`, 근거는 구글이 돌려준
`extendedProperties.private.esq`)만 고치고 지운다. 표식 없는 이벤트는 사람이
폰의 구글 캘린더 앱에서 직접 만든 것일 수 있어, 읽어서 그리되 절대 건드리지
않는다 — 이게 없으면 조정이 "관제소에 없는 건 삭제" 로 남의 일정을 지운다.

구글과 말하는 자는 `plugins/google/gapi/gcal.py` 하나다(전용 venv). 관제소는
표준 라이브러리만 쓰므로 왕복은 subprocess 다 — `assist._run` 과 같은 방식.
화면은 이 모듈을 동기로 부르지 않는다: 드래그마다 구글에 왕복하면 Outlook
감각이 안 난다(/·/assist 가 동기 subprocess 로 6.8~10.3초였던 실측).
"""
import datetime
import json
import os
import sqlite3
import subprocess
import sys

# 스크립트로 돌 때(`calsync.service` 가 `python3 …/plugins/google/calsync.py sync` 로 부른다) 관제소
# 루트(`tools/watchdog`)를 핵심 import 앞에 얹는다. 콘솔·테스트 프로세스에서는 이미 있다.
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import cal_source  # noqa: E402
import defaults  # noqa: E402
import google_gapi  # noqa: E402
import tracker  # noqa: E402

_KST = datetime.timezone(datetime.timedelta(hours=9))

# 달력 미러 표(판 G 가 `tracker.SCHEMA` 에서 옮겼다 — google 플러그인 표). 콘솔은 `reg.schema` 로,
# 콘솔 밖 이 스크립트는 `__main__` 의 `load_headless(("schema",))` 로 싣는다. 전부 IF NOT EXISTS 다.
SCHEMA = """
-- 달력 미러(이슈 #148 후속) — 전용 구글 캘린더의 로컬 사본.
-- 화면은 **이 표만** 읽는다: 드래그마다 구글에 왕복하면 Outlook 감각이 안 난다
-- (/·/assist 가 동기 subprocess 로 6.8~10.3초였던 실측이 근거).
-- `owned` 는 구글이 돌려준 표식(extendedProperties.private.esq)에서 온다 —
-- 로컬 추측이 아니다. 0 인 행은 사람이 구글 앱에서 직접 만든 일정이라 조정이
-- 절대 고치거나 지우지 않는다. 그 구분이 없으면 "관제소에 없는 건 삭제" 가
-- 남의 일정을 지운다.
CREATE TABLE IF NOT EXISTS cal_event (
  id        TEXT PRIMARY KEY,
  cal_id    TEXT NOT NULL,
  title     TEXT NOT NULL DEFAULT '',
  start_at  TEXT NOT NULL,
  end_at    TEXT NOT NULL,
  allday    INTEGER NOT NULL DEFAULT 0,
  location  TEXT NOT NULL DEFAULT '',
  body      TEXT NOT NULL DEFAULT '',
  category  TEXT NOT NULL DEFAULT '',
  issue_id  INTEGER,
  owned     INTEGER NOT NULL DEFAULT 0,
  etag      TEXT NOT NULL DEFAULT '',
  dirty     INTEGER NOT NULL DEFAULT 0,
  deleted   INTEGER NOT NULL DEFAULT 0,
  synced    TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS cal_event_win ON cal_event(start_at, end_at);
CREATE INDEX IF NOT EXISTS cal_event_dirty ON cal_event(dirty) WHERE dirty=1;
"""


def purge_issue(conn, iid):
    """이슈 삭제 정리 훅(`reg.schema(on_issue_delete=)`) — `tracker.delete` 가 이슈 행을 지우기 바로
    앞에서 부른다. commit 은 `tracker.delete` 가 한 번 한다.

    달력 연결 일정(이슈 #214) — 이슈가 사라지면 함께 만든 슬롯 일정도 자리를 잃는다(안 지우면 달력에
    고아 블록이 남아 "삭제가 안 됐다"로 보인다 — 시안 라운드 실보고). 규칙은 `mark_local_delete` 와
    같다. `local:`(구글이 본 적 없음)은 행 삭제, 동기화된 소유(owned=1) 행은 삭제 표시+push 대기,
    남이 만든(owned=0) 일정은 지울 권리가 없어 연결만 푼다."""
    for r in conn.execute(
            "SELECT id, owned FROM cal_event WHERE issue_id=?",
            (iid,)).fetchall():
        if str(r["id"]).startswith("local:"):
            conn.execute("DELETE FROM cal_event WHERE id=?", (r["id"],))
        elif r["owned"]:
            conn.execute(
                "UPDATE cal_event SET deleted=1, dirty=1 WHERE id=?",
                (r["id"],))
        else:
            conn.execute(
                "UPDATE cal_event SET issue_id=NULL WHERE id=?", (r["id"],))


def _norm_ts(s):
    """미러 저장 꼴로 정규화 — 시각이 있고 오프셋이 있으면 KST 벽시계로 환산한다.

    `cal_source._key` 가 저장 문자열을 `s[:16]` 로 잘라 칸을 비교하므로, `+09:00`
    아닌 오프셋(해외 주최 초대)이 그대로 들어오면 겹쳐보기가 조용히 틀린 시간에
    선다. 쓰기 경로는 `calendar_page._parse_ts` 가 닫았고 **pull 경로는 여기가
    유일한 관문**이다(#162 1번). 종일(`YYYY-MM-DD`)·naive·못 읽는 값은 그대로 —
    여기서 지어내지 않는다."""
    v = (s or "").strip()
    if len(v) <= 10:
        return s
    try:
        dt = datetime.datetime.fromisoformat(v)
    except ValueError:
        return s
    if dt.tzinfo is None:
        return s
    return dt.astimezone(_KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")

# `~` 고정이면 워크트리에서 sync 를 돌려도 **메인 체크아웃의** gcal.py 가
# 실행돼, 워크트리에서 고친 것이 안 잡히고 초록만 뜬다(테스트 경로에서
# 이미 한 번 고친 함정 — 리뷰 I-6). `google_gapi.GAPI_DIR` 은 모듈 상대라 그
# 함정을 구조로 막는다(판 F — 옛 `ESQ_GMAIL_DIR` 덮기는 없앴다).
GAPI_DIR = google_gapi.GAPI_DIR
GCAL_PY = google_gapi.GOOGLE_PY
TIMEOUT = 60
# gcal.py list 는 --limit 만 있고 pageToken 이 없다(페이지네이션 없음) —
# 창이 이 한도보다 많은 이벤트를 담으면 응답이 **조용히 잘린다**. 요청과
# 삭제 청소의 "찼는지" 판정이 같은 값을 봐야 하므로 상수로 뽑는다.
LIST_LIMIT = 2500

_COLS = ("id", "cal_id", "title", "start_at", "end_at", "allday", "location",
         "body", "category", "issue_id", "owned", "etag")


def _run(argv):
    """gcal.py 한 번. `assist._run` 과 같은 계약 — stdout 도 본다(gcal 은 사람이
    읽을 사유를 stdout 으로 내고 exit 1 한다. stderr 만 보면 '종료코드 1' 만 남는다)."""
    p = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT,
                       cwd=GAPI_DIR)
    if p.returncode != 0:
        # **stderr 를 먼저 본다.** stdout 을 뒤에 붙여 마지막 줄을 고르면,
        # 대상을 stdout 에 찍고 stderr 로 거부하는 명령(cmd_delete)에서 사유가
        # 아니라 꼬리("  id: E1")가 잡힌다 — 원인도 조치도 없는 문장이다.
        err = [ln for ln in (p.stderr or "").strip().splitlines() if ln.strip()]
        out = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()]
        tail = err or out
        raise RuntimeError(tail[-1] if tail else f"종료코드 {p.returncode}")
    return p.stdout


def upsert(conn, rec):
    """구글에서 온 레코드를 미러에 반영.

    **`dirty` 를 건드리지 않는다** — 로컬 변경이 아직 안 나갔는데 pull 이 그
    표시를 지우면 변경이 조용히 증발하고, 사용자는 방금 옮긴 일정이 되돌아오는
    것만 본다(원인은 아무 데도 안 남는다).

    **`deleted` 는 0 으로 되돌린다** — 응답에 있다는 것 자체가 그 이벤트가
    구글에 살아있다는 증거라, 로컬의 hidden 표시는 낡은 것이다. 이 함수는
    `pull` 이 dirty 행을 건너뛴 뒤에만 불린다(대기 중인 로컬 삭제는 여기 안
    온다) — 그래서 되돌려도 막 지운 행을 되살리는 사고가 아니다."""
    cols = ", ".join(_COLS)
    marks = ", ".join("?" for _ in _COLS)
    sets = ", ".join(f"{c}=excluded.{c}" for c in _COLS if c != "id")
    sets = f"{sets}, deleted=0"
    rec = dict(rec, start_at=_norm_ts(rec.get("start_at")),
               end_at=_norm_ts(rec.get("end_at")))
    conn.execute(
        f"INSERT INTO cal_event({cols}, synced) VALUES({marks}, datetime('now')) "
        f"ON CONFLICT(id) DO UPDATE SET {sets}, synced=datetime('now')",
        tuple(rec[c] for c in _COLS))
    conn.commit()


def pending_push(conn, cal_id=None):
    """구글로 되밀 행. **`owned=1` 조건이 이 함수의 존재 이유다** — 빼면 사람이
    만든 일정이 우리 값으로 덮인다.

    `cal_id` 를 주면 그 캘린더 행으로 좁힌다. 전용 캘린더가 바뀌면(재생성 등)
    옛 캘린더에서 온 dirty 행이 옛 event id 로 새 캘린더에 patch 되어 404 →
    dirty 유지 → 5분마다 영구 재시도가 된다(리뷰 I-3).

    **좁히는 자리가 여기여야 한다** — 쓰기 대상(`--cal`)을 행의 `cal_id` 로
    바꾸는 쪽으로 고치면 쓰기 목적지가 검증된 setting 에서 DB 데이터로
    내려앉아, `cal_id` 에 primary 가 들어가는 어떤 경로든 개인 캘린더 쓰기가
    된다."""
    if cal_id:
        return conn.execute(
            "SELECT * FROM cal_event WHERE dirty=1 AND owned=1 AND cal_id=? "
            "ORDER BY synced", (cal_id,)).fetchall()
    return conn.execute(
        "SELECT * FROM cal_event WHERE dirty=1 AND owned=1 "
        "ORDER BY synced").fetchall()


def mark_local_move(conn, eid, start_at, end_at):
    """화면에서 끌어 옮긴 결과를 미러에 즉시 쓰고 push 대기로 표시한다.

    `owned=0` 이면 **아무것도 하지 않고 False** — 화면이 남의 일정을 못 끌게
    막는 것과 별개로 저장 경로에서도 한 번 더 닫는다(그물은 두 겹)."""
    row = conn.execute("SELECT owned FROM cal_event WHERE id=?",
                       (eid,)).fetchone()
    if row is None or not row["owned"]:
        return False
    conn.execute(
        "UPDATE cal_event SET start_at=?, end_at=?, dirty=1 WHERE id=?",
        (start_at, end_at, eid))
    conn.commit()
    return True


def mark_local_new(conn, title, start_at, end_at, allday=0, issue_id=None,
                   category=""):
    """화면에서 만든 일정을 미러에 즉시 쓰고 push 대기로 표시한다 → 새 로컬 id.

    **전용 캘린더가 없으면 아무것도 안 만들고 빈 문자열.** 목적지 없는 행은
    push 가 갈 곳이 없어 5분마다 영구 재시도가 된다(리뷰 I-3 과 같은 자리).

    id 는 `local:<uuid>` 다 — 구글이 준 id 가 아니라는 사실이 **문자열에 보여야**
    Task 5 의 삭제 청소가 이 행을 건너뛴다."""
    import uuid
    cal = cal_source.work_id(conn)
    if not cal:
        return ""
    eid = f"local:{uuid.uuid4().hex}"
    conn.execute(
        "INSERT INTO cal_event(id, cal_id, title, start_at, end_at, allday,"
        " location, body, category, issue_id, owned, etag, dirty, deleted,"
        " synced) VALUES(?,?,?,?,?,?,'','',?,?,1,'',1,0,datetime('now'))",
        (eid, cal, title, start_at, end_at, int(allday), category, issue_id))
    conn.commit()
    return eid


def mark_local_delete(conn, eid):
    """삭제 표시 + push 대기. `owned=0` 이면 **아무것도 하지 않고 False**.

    이게 방벽의 세 번째 겹이다(`_require_owned` CLI · `pending_push` SQL 과 함께).
    되돌릴 수 없는 쪽이라 겹을 줄이지 마라.

    **`local:` id 는 표시가 아니라 즉시 삭제한다.** 구글이 아직 본 적 없는
    행이라 원격에 지울 것이 없다 — 표시해서 큐에 넣으면 push 가 `gcal delete`
    를 보내고, 그 id 는 구글 쪽에 없으니 404 → `RuntimeError` → `dirty=1`
    그대로 남아 영구 재시도가 된다(리뷰 확인, 2026-08-24). 의도(사용자가
    지우려 했다)는 이미 이루어졌으니 True 를 그대로 돌려준다."""
    row = conn.execute("SELECT owned FROM cal_event WHERE id=?",
                       (eid,)).fetchone()
    if row is None or not row["owned"]:
        return False
    if str(eid).startswith("local:"):
        conn.execute("DELETE FROM cal_event WHERE id=?", (eid,))
        conn.commit()
        return True
    conn.execute("UPDATE cal_event SET deleted=1, dirty=1 WHERE id=?", (eid,))
    conn.commit()
    return True


def _sweep_gone(conn, cal, win_start, win_end, seen, capped):
    """**원격 삭제 반영**(계획서 1 I-4 잔여, Task 6 에서 `pull` 밖으로 뽑아
    전용·개인 두 pull 이 같은 구현을 공유하게 했다). 조회 창 안에서 응답에
    없는 행을 유령으로 보고 지운 것으로 표시한다. 되돌릴 수 없는 쪽이라
    판정 범위를 네 겹으로 좁힌다:
      ① `[win_start, win_end)` — **실제로 조회한 창 안**만. 창 밖 행이 응답에
         없는 것은 '지워졌다' 가 아니라 '안 물어봤다' 이다.
      ② `cal_id = cal` — **그 캘린더**만. 전용 캘린더 청소가 개인 캘린더
         행을, 개인 캘린더 청소가 전용 캘린더 행을 건드리면 안 된다.
      ③ `dirty=0` 만 — 아직 안 나간 로컬 변경은 응답에 없는 게 정상이다.
      ④ `local:` 이 아닌 것만 — 구글에 아직 없는 로컬 표시일 뿐이다.
    구글 삭제는 push 가 `owned=1` 확인 후에만 한다.

    다섯째 겹은 호출자가 넘기는 `capped` 다 — gcal.py list 는 페이지네이션이
    없어(--limit 뿐) 창이 LIST_LIMIT 보다 많은 이벤트를 담으면 응답이 조용히
    잘린다. 이때 네 겹을 통과했다는 이유로 쓸면, 잘려서 응답에 안 실렸을
    뿐인 살아있는 이벤트가 "지워졌다" 로 오판된다 — `capped` 가 참이면 아예
    청소하지 않는다."""
    if capped:
        return 0
    gone = 0
    for row in conn.execute(
            "SELECT id FROM cal_event WHERE deleted=0 AND dirty=0 AND cal_id=? "
            "AND start_at >= ? AND start_at < ? AND id NOT LIKE 'local:%'",
            (cal, win_start, win_end)).fetchall():
        if row["id"] in seen:
            continue
        conn.execute("UPDATE cal_event SET deleted=1, synced=datetime('now') "
                     "WHERE id=?", (row["id"],))
        gone += 1
    return gone


def pull(conn, run=None, days=90, back_days=45):
    """전용 캘린더 → 미러. 아직 안 나간 로컬 변경(`dirty=1`)은 덮지 않는다.

    전용 캘린더가 설정되기 전에는 **아무 일도 안 한다** — primary 로 폴백하면
    개인 일정이 미러에 섞이고, 그 뒤 push 경로가 그걸 우리 것으로 오인할 표면이
    생긴다. 조용한 0 이 폴백보다 낫다.

    실패는 삼키되 사유를 돌려준다: 한 사이클이 죽어도 다음 주기가 돌아야 한다."""
    run = run or _run
    cal = cal_source.work_id(conn)
    if not cal:
        return {"upserted": 0, "full": False}
    # **과거를 포함한다.** gcal list 의 time_min 은 오늘 00:00 이라 그냥
    # --days 만 주면 지난 달·이번 달 앞부분이 통째로 빠진다 — 월 뷰가 그걸
    # 그려야 한다(리뷰 I-4).
    start = (datetime.date.today() - datetime.timedelta(days=back_days))
    argv = [GCAL_PY, "gcal.py", "list", "--cal", cal,
            "--from", start.isoformat(), "--days", str(days + back_days),
            "--limit", str(LIST_LIMIT), "--json"]
    try:
        recs = json.loads(run(argv))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        return {"upserted": 0, "full": False, "error": str(e)}

    dirty = {r["id"] for r in conn.execute(
        "SELECT id FROM cal_event WHERE dirty=1")}
    n = 0
    for rec in recs:
        if rec["id"] in dirty:
            continue
        upsert(conn, rec)
        n += 1

    # 원격 삭제 반영 — 판정은 `_sweep_gone` 하나로(전용·개인 공유, Task 6).
    capped = len(recs) >= LIST_LIMIT
    win_end = (start + datetime.timedelta(days=days + back_days)).isoformat()
    seen = {r["id"] for r in recs}
    gone = _sweep_gone(conn, cal, start.isoformat(), win_end, seen, capped)
    conn.commit()
    return {"upserted": n, "full": True, "gone": gone, "capped": capped}


def overlay_on(conn):
    """개인 캘린더 겹쳐보기 — **기본은 켜짐**(spec 가정 7 권장값). 회의가
    있는 시간에 이슈 작업을 잡지 않으려면 그 자리가 보여야 한다.

    `setting_get` 의 기본값이 빈 문자열이라 '설정한 적 없음'과 '껐음'이 같은
    값으로 보인다. 그래서 **끔을 명시값 `'0'` 으로** 잡는다 — 안 그러면 토글을
    한 번도 안 만진 사람에게 겹쳐보기가 꺼진 채로 나간다."""
    return defaults.resolve_spec(conn, cal_source.CAL_OVERLAY).raw != "0"


def pull_personal(conn, run=None, days=90, back_days=45):
    """개인 캘린더(primary) → 미러. **읽기 전용이다.**

    `--cal` 을 안 준다 — 읽기의 기본 대상이 곧 primary 이고(`_cal_id` 실측),
    `--cal primary` 를 적으면 쓰기 게이트(`--allow-primary`)와 같은 문자열이
    소스에 늘어 "개인 캘린더에 쓴다" 를 grep 으로 가리는 일이 어려워진다.

    **`owned` 를 0 으로 강제하고 `dirty` 는 안 세운다**(spec: 개인 캘린더는
    pull 전용). 구글이 표식을 돌려줘도 0 이다 — 되돌릴 수 없는 쪽의 방벽을
    표식 하나에 기대지 않는다.

    삭제 청소는 `_sweep_gone` 을 `cal_id="primary"` 로 부른다 — 전용
    캘린더용 `pull` 의 청소를 그대로 베끼면 나중 수리가 한쪽에만 붙는다.
    폰에서 지운 개인 일정이 겹쳐보기에 유령으로 남는 것도 이 자리에서
    막는다(브리프가 못 닫은 구멍 — 개인 일정은 전용 캘린더의 청소 대상이
    아니라 영원히 안 지워졌다)."""
    run = run or _run
    if not overlay_on(conn):
        return {"upserted": 0, "gone": 0}
    start = (datetime.date.today() - datetime.timedelta(days=back_days))
    argv = [GCAL_PY, "gcal.py", "list",
            "--from", start.isoformat(), "--days", str(days + back_days),
            "--limit", str(LIST_LIMIT), "--json"]
    try:
        recs = json.loads(run(argv))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        return {"upserted": 0, "gone": 0, "error": str(e)}
    # `pull` 과 달리 dirty 행을 미리 걸러내지 않는다 — 지금은 무해하다.
    # 개인 캘린더 행은 이 함수가 항상 `owned=0` 으로 저장하고, `dirty` 를
    # 세우는 모든 경로(`mark_local_move`)가 `owned=1` 을 요구하므로 개인 행이
    # dirty 가 되는 길이 아예 없다. 그래도 나란히 둔 두 함수를 비교하는
    # 다음 사람에게는 비대칭이 버그처럼 읽힐 수 있어 이유를 남긴다.
    n = 0
    for rec in recs:
        upsert(conn, dict(rec, owned=0))
        n += 1
    capped = len(recs) >= LIST_LIMIT
    win_end = (start + datetime.timedelta(days=days + back_days)).isoformat()
    seen = {r["id"] for r in recs}
    gone = _sweep_gone(conn, "primary", start.isoformat(), win_end, seen, capped)
    conn.commit()
    return {"upserted": n, "gone": gone}


def _fmt(row):
    """gcal update 가 받는 형식으로. 종일은 날짜, 시각은 'YYYY-MM-DD HH:MM'
    (gcal.cmd_update 의 strptime 계약). 둘을 뭉치면 구글이 400 을 내거나
    날짜가 하루 밀린다."""
    if row["allday"]:
        return row["start_at"], row["end_at"], True
    return (row["start_at"][:16].replace("T", " "),
            row["end_at"][:16].replace("T", " "), False)


def push(conn, run=None):
    """미러의 로컬 변경을 구글로. **실패는 `dirty` 로 남긴다** — 지우면 변경이
    조용히 증발하고, 사용자는 화면에서 옮긴 일정이 다음 pull 에 되돌아오는
    것만 본다(원인은 아무 데도 안 남는다)."""
    run = run or _run
    cal = cal_source.work_id(conn)
    if not cal:
        return {"pushed": 0, "failed": 0}
    ok = bad = 0
    for row in pending_push(conn, cal_id=cal):
        start, end, allday = _fmt(row)
        try:
            if row["deleted"] and str(row["id"]).startswith("local:"):
                # 구글이 아직 본 적 없는 id 다 — `mark_local_delete` 가 이제
                # 이 조합을 새로 안 만들지만(위 함수 주석), 그 수정 전에 이미
                # 큐에 박힌 옛 행은 여기서 풀어준다. subprocess 호출 자체가
                # 없다 — 보낼 곳이 없는 delete 는 404 로 영구 재시도만 만든다.
                conn.execute("DELETE FROM cal_event WHERE id=?", (row["id"],))
            elif row["deleted"]:
                # 되돌릴 수 없는 쪽. `--yes` 가 없으면 gcal 은 안 지운다(dry-run
                # 기본값) — 그 계약은 유지하되 여기선 의도가 확정이라 붙인다.
                # **`delete` 서브커맨드엔 `--json` 이 없다**(독립 리뷰 C1 실측 —
                # `gcal.py: error: unrecognized arguments: --json`). 이 오탈만
                # 으로 모든 삭제 push 가 exit 2 → 예외 → `dirty=1` 영구 재시도로
                # 빠졌었다: 화면은 지웠는데 구글·폰엔 영원히 남는 조합.
                argv = [GCAL_PY, "gcal.py", "delete", "--cal", cal,
                        "--id", row["id"], "--yes"]
                run(argv)
                conn.execute("DELETE FROM cal_event WHERE id=?", (row["id"],))
            elif str(row["id"]).startswith("local:"):
                argv = [GCAL_PY, "gcal.py", "create", "--cal", cal,
                        "--title", row["title"], "--start", start,
                        "--end", end, "--json"]
                if allday:
                    argv.append("--allday")
                if row["issue_id"]:
                    argv += ["--issue", str(row["issue_id"])]
                rec = json.loads(run(argv))
                # **구글이 준 id 로 갈아 단다.** 안 바꾸면 다음 pull 이 같은
                # 일정을 새 행으로 또 넣어 화면에 두 개가 서고, Task 5 의 청소는
                # `local:` 을 건너뛰므로 옛 행이 영원히 남는다.
                conn.execute("DELETE FROM cal_event WHERE id=?", (row["id"],))
                upsert(conn, {k: rec.get(k) for k in _COLS})
                conn.execute("UPDATE cal_event SET dirty=0 WHERE id=?",
                             (rec["id"],))
            else:
                # 이동. **제목을 안 보낸다**(리뷰 I-2) — 폰에서 고친 제목이
                # 미러의 옛 값으로 덮인다.
                argv = [GCAL_PY, "gcal.py", "update", "--cal", cal,
                        "--id", row["id"], "--start", start, "--end", end,
                        "--json"]
                if allday:
                    argv.append("--allday")
                run(argv)
                conn.execute("UPDATE cal_event SET dirty=0,"
                             " synced=datetime('now') WHERE id=?", (row["id"],))
        except (RuntimeError, OSError, ValueError,
                subprocess.SubprocessError, sqlite3.Error):
            # sqlite3.Error 도 한 행의 실패다 — 없으면 루프 안 execute 하나가
            # 사이클 전체를 죽인다(#162 2번). 실패 행의 미커밋 부분 작업(create
            # 갈래의 DELETE)이 다음 행의 commit 에 얹혀 나가지 않게 되돌린다.
            conn.rollback()
            bad += 1
            continue
        conn.commit()
        ok += 1
    return {"pushed": ok, "failed": bad}


def sync(conn):
    """1사이클 — **pull 먼저, push 나중.** 뒤집으면 방금 민 변경을 이어지는
    pull 이 서버의 옛 값으로 덮을 창이 열린다.

    개인 캘린더는 읽기라 순서가 상관없고, `pull_personal` 이 자기 실패를
    스스로 삼켜 사유만 돌려주므로 겹쳐보기가 죽어도 전용 캘린더 동기화는
    막히지 않는다 — 겹쳐보기가 없어도 본체는 돌아야 한다."""
    return {"pull": pull(conn), "personal": pull_personal(conn), "push": push(conn)}


def cycle_failures(result):
    """한 사이클 결과 → 실패 사유 목록(비면 성공). **exit 코드의 정본이다.**

    `pull`·`pull_personal`·`push` 는 제 실패를 삼키고 사유만 dict 로 돌려준다
    (한 사이클이 죽어도 다음 주기는 돌아야 하니까). 그런데 `__main__` 이 그
    dict 를 찍고 0 으로 끝나면 systemd 는 매 사이클 `Finished` 를 적는다 —
    2026-09-02~13 열하루 동안 `gcal.py list` 가 HTTP 404 를 내는데도 유닛은
    초록이었다(이슈 #538·#551). **조용한 exit 0 은 실패를 성공으로 보고한다.**

    실패로 치는 것: `pull`/`personal` 에 `error` 가 있거나 `push.failed>0`.
    `pull` 이 `{"upserted":0,"full":False}` 만 돌려준 것(error 키 없음)은
    `cal.work_id` 미설정 = 할 일이 없는 것이라 실패가 아니다. subprocess 없이
    부를 수 있게 순수 함수로 둔다 — 테스트가 판정을 직접 잰다."""
    reasons = []
    for key in ("pull", "personal"):
        err = (result.get(key) or {}).get("error")
        if err:
            reasons.append("%s: %s" % (key, err))
    failed = (result.get("push") or {}).get("failed") or 0
    if failed > 0:
        reasons.append("push: %d건 실패(dirty 로 남음)" % failed)
    return reasons


def alert_failures(bad, emit=None):
    """실패 사유를 폰으로 한 번 알린다(이슈 #551 독립 리뷰 Important 2).

    exit 1 만으로는 `systemctl --failed` 를 열어 보는 사람 말고는 아무도 못
    본다 — checks·collectors 어디에도 calsync 유닛을 읽는 행이 없다. 그래서
    실패 사유 자체를 알림 원장(`notify.emit`)에 태운다. dedup 키를 사유의
    첫 줄로 잡아 **같은 고장은 30일 창에서 한 번만** 울린다 — 404 가 5분마다
    반복돼도 폰은 한 번이다(재발·다른 사유는 새 키라 다시 울린다). 알림이
    죽어도 exit 1 은 그대로 나간다(알림은 부가 신호지 판정이 아니다)."""
    if not bad:
        return False
    try:
        if emit is None:
            import notify
            emit = notify.emit
        first = bad[0][:80]
        return bool(emit("other", "calsync 실패",
                         body=" · ".join(bad)[:400],
                         dedup="calsync-fail:" + first, prio=4,
                         tags=["warning"],
                         # 주소 없는 기타 종류는 기록 갈래라 폰에 안 간다 — 이 알림의 목적이 폰이라 이상 갈래로 올린다(이슈 #20415 판 3)
                         lane="alert", about="달력 동기화", gist="달력 동기화가 실패했다"))
    except Exception as e:                       # noqa: BLE001 — 알림은 부가
        print("calsync: 알림 실패 — %s: %s" % (e.__class__.__name__, e),
              file=sys.stderr)
        return False


if __name__ == "__main__":
    import sys as _sys
    if len(_sys.argv) > 1 and _sys.argv[1] == "sync":
        # 플러그인 표(`cal_event`)를 싣는다 — 새 DB 에서 콘솔이 한 번도 안 뜬 채 timer 가 먼저 돌아도
        # 표가 있다(`tracker.connect` 가 실린 플러그인 표를 깐다).
        # 플러그인 등록(`plugin.py` 의 `import calsync`)이 이 파일의 두 번째 사본을 싣지 않게 이름을 잇는다.
        _sys.modules.setdefault("calsync", _sys.modules[__name__])
        import plugin_registry
        plugin_registry.load_headless(("schema",))
        result = sync(tracker.connect())
        print(result)
        bad = cycle_failures(result)
        if bad:
            # 실패를 실패로 — rc 1 이어야 systemd 가 `Failed` 를 적고 사람이 본다.
            print("calsync: 실패 — " + " · ".join(bad), file=_sys.stderr)
            alert_failures(bad)
            _sys.exit(1)
    else:
        print("사용법: calsync.py sync", file=_sys.stderr)
        _sys.exit(2)
