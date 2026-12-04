"""gtasks 조정(reconciliation) 순수 로직 — 구글 API·네트워크 import 금지.

이 파일이 구글 의존을 갖는 순간 왓치독 테스트 스위트(시스템 python3)에서
import 가 깨진다. API 호출·OAuth 는 전부 gtasks.py 쪽이다.

단방향 push 의 핵심 성질: 트래커가 진실이라 diff 는 항상 '트래커 → 구글'
한 방향으로만 계산한다. 구글 쪽 수동 변경(체크·수정·삭제)은 다음 사이클에
덮이거나 재생성된다 — 이것은 버그가 아니라 spec 이다.
"""
import hashlib
import json
import os
import sqlite3
import sys
from collections import namedtuple
from datetime import datetime

# Tasks API notes 상한(문서 명시 8192). **단위는 UTF-16 코드 유닛이다** —
# 바이트도 코드 포인트도 아니다(이슈 #551 실측: 8192 코드 포인트·13,707
# 바이트인 #453 은 통과, 8192 코드 포인트·13,162 바이트인데 '📊'(BMP 밖,
# 서로게이트 쌍) 하나로 UTF-16 8193 인 #466 만 400 badRequest).
NOTES_LIMIT = 8192


def _u16len(s):
    # surrogatepass: 홀 서로게이트가 섞인 본문에서 옛 len() 은 안 죽었다 —
    # 길이 재기가 예외를 내면 미러 사이클 전체가 죽는다.
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def _u16cut(s, limit):
    """UTF-16 단위 `limit` 이하의 최장 접두사. 문자 단위로 걷으므로 서로게이트
    쌍(BMP 밖 문자)을 반으로 가르지 않는다."""
    if _u16len(s) <= limit:
        return s
    n = 0
    for i, ch in enumerate(s):
        w = 2 if ord(ch) > 0xFFFF else 1
        if n + w > limit:
            return s[:i]
        n += w
    return s


def _marker(iid):
    return f"— 관제소 #{iid}"


def desired_body(issue):
    """tracker 행 → Tasks task body. due 없음은 None 으로 남긴다 —
    patch 에서 None(null) 이어야 구글 쪽 기존 due 가 지워진다."""
    marker = _marker(issue["id"])
    body_text = (issue.get("body") or "").strip()
    notes = f"{body_text}\n\n{marker}" if body_text else marker
    if _u16len(notes) > NOTES_LIMIT:
        # 표식은 항상 살린다 — 잘려도 어느 이슈 미러인지 알 수 있어야 한다.
        keep = NOTES_LIMIT - _u16len(marker) - 2
        notes = f"{_u16cut(body_text, keep)}\n\n{marker}"
    return {
        "title": issue["title"],
        "notes": notes,
        "status": "completed" if issue["state"] == "done" else "needsAction",
        "due": f"{issue['due']}T00:00:00.000Z" if issue.get("due") else None,
    }


def clean_insert(body):
    """insert 용 — None 값 키 제거. patch 와 달리 새 task 엔 지울 것이 없다."""
    return {k: v for k, v in body.items() if v is not None}


def _due_day(v):
    """'2026-08-20T00:00:00.000Z' → '2026-08-20'. API 가 시각을 버리므로
    날짜부만 비교해야 무한 patch 루프가 안 생긴다."""
    return v[:10] if v else None


def needs_patch(desired, actual):
    return (desired["title"] != actual.get("title", "")
            or desired["notes"] != actual.get("notes", "")
            or desired["status"] != actual.get("status")
            or _due_day(desired.get("due")) != _due_day(actual.get("due")))


def plan_ops(issues, tasks_by_id, mapping):
    """조정 1사이클의 작업 목록.

    op: ("insert", iid, body) / ("patch", iid, tid, body)
        / ("delete", iid, tid) / ("unmap", iid)

    매핑에 없는 task(사용자가 목록에 직접 만든 것)는 절대 안 건드린다."""
    ops = []
    issue_ids = set()
    for it in issues:
        issue_ids.add(it["id"])
        tid = mapping.get(it["id"])
        body = desired_body(it)
        if it["state"] != "done":
            if tid and tid in tasks_by_id:
                if needs_patch(body, tasks_by_id[tid]):
                    ops.append(("patch", it["id"], tid, body))
            else:
                # 매핑 없음(신규) 또는 구글에서 지워짐(재생성) — 둘 다 insert.
                ops.append(("insert", it["id"], body))
        else:
            if tid and tid in tasks_by_id:
                if tasks_by_id[tid].get("status") != "completed":
                    ops.append(("patch", it["id"], tid, body))
            elif tid:
                # 완료본까지 재생성하진 않는다 — 소급 등록 금지와 같은 이유.
                ops.append(("unmap", it["id"]))
    for iid, tid in mapping.items():
        if iid not in issue_ids:
            if tid in tasks_by_id:
                ops.append(("delete", iid, tid))
            else:
                ops.append(("unmap", iid))
    return ops


# ---- 매핑 저장소(sync 프로세스가 유일한 writer — 경합 설계 불필요) ----

_MAP_SCHEMA = """
CREATE TABLE IF NOT EXISTS map (
  issue_id INTEGER PRIMARY KEY,
  task_id  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quarantine (
  iid        INTEGER PRIMARY KEY,
  sig        TEXT NOT NULL,
  err        TEXT NOT NULL,
  first_seen TEXT NOT NULL,
  last_seen  TEXT NOT NULL,
  count      INTEGER NOT NULL,
  skips      INTEGER NOT NULL DEFAULT 0
);
"""


def map_connect(path):
    conn = sqlite3.connect(path)
    conn.executescript(_MAP_SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(quarantine)")}
    if "skips" not in cols:          # 첫 판(43ad4828b)이 만든 표엔 이 칸이 없다
        conn.execute("ALTER TABLE quarantine ADD COLUMN skips"
                     " INTEGER NOT NULL DEFAULT 0")
        conn.commit()
    return conn


def map_load(conn):
    return {r[0]: r[1] for r in conn.execute("SELECT issue_id, task_id FROM map")}


def map_set(conn, iid, tid):
    conn.execute("INSERT OR REPLACE INTO map(issue_id, task_id) VALUES(?,?)",
                 (iid, tid))
    conn.commit()


def map_unset(conn, iid):
    conn.execute("DELETE FROM map WHERE issue_id=?", (iid,))
    conn.commit()


def meta_get(conn, k):
    r = conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else None


def meta_set(conn, k, v):
    conn.execute("INSERT OR REPLACE INTO meta(k, v) VALUES(?,?)", (k, v))
    conn.commit()


# ---- 격리(quarantine) — 같은 모양으로 계속 실패하는 레코드는 API 로 안 보낸다 ----
#
# 한 레코드가 영구히 400 을 내면(#466) `execute_ops` 의 항목별 격리만으로는
# 유닛이 매 사이클 빨갛고, 그 빨강이 **새** 실패를 가린다(이슈 #539/#551).
# 그래서 실패한 op 의 지문(sig)을 기억해 두고, 같은 지문으로 **4xx 가
# QUARANTINE_AFTER 회 연속** 쌓이면 그 뒤로는 보내지 않고 `skipped` 로 따로
# 센다 — 종료코드는 실제로 보내서 실패한 건에만 1 이다.
#
# **격리 자격은 4xx 뿐이다.** 5xx·소켓·타임아웃은 우리 레코드가 아니라 저쪽
# 사정이라 다음 사이클에 멀쩡할 수 있고, 계속 나면 그건 장애다 — 매 사이클
# 실패로 세고 절대 skip 하지 않는다(독립 리뷰: 지문만 보면 503 한 번에 그
# 레코드가 내용이 바뀔 때까지 조용히 exit 0 으로 묻힌다).
#
# 이슈 내용이 바뀌면 지문이 달라져 strike 가 리셋되고 재시도되며, 성공하면
# 행이 지워진다. op 가 아예 안 나오게 되면(조정 완료) 역시 행을 지운다.

_ERR_KEEP = 500
QUARANTINE_AFTER = 3        # 같은 지문의 4xx 연속 횟수 — 이 수부터 skip


def http_status(err):
    """googleapiclient HttpError 의 상태코드(덕 타이핑 — 이 모듈은 구글을
    import 하지 않는다). HttpError 가 아니면 None."""
    resp = getattr(err, "resp", None)
    status = getattr(resp, "status", None)
    return status if isinstance(status, int) else None


def is_permanent(err):
    """4xx 만 우리 레코드의 잘못(격리 자격). 5xx·비 HttpError 는 일시 장애."""
    status = http_status(err)
    return status is not None and 400 <= status < 500


def op_sig(op):
    """op 튜플 전체의 지문 — 종류·task id·본문(title/notes/status/due) 모두
    포함. 어느 하나라도 바뀌면 "다른 시도"라 재시도 대상이 된다."""
    raw = json.dumps(op, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()


def quarantine_load(conn):
    cols = ("iid", "sig", "err", "first_seen", "last_seen", "count", "skips")
    return {r[0]: dict(zip(cols, r)) for r in conn.execute(
        "SELECT iid, sig, err, first_seen, last_seen, count, skips"
        " FROM quarantine")}


def quarantine_list(conn):
    return sorted(quarantine_load(conn).values(), key=lambda r: r["iid"])


def quarantine_put(conn, iid, sig, err, now):
    """4xx strike 기록. 같은 지문이면 count(연속 strike)·last_seen 을 올리고,
    지문이 바뀌었으면 새 실패로 본다(first_seen·count·skips 리셋)."""
    err = str(err)[:_ERR_KEEP]
    row = conn.execute("SELECT sig FROM quarantine WHERE iid=?",
                       (iid,)).fetchone()
    if row and row[0] == sig:
        conn.execute("UPDATE quarantine SET err=?, last_seen=?, count=count+1"
                     " WHERE iid=?", (err, now, iid))
    else:
        conn.execute("INSERT OR REPLACE INTO quarantine"
                     "(iid, sig, err, first_seen, last_seen, count, skips)"
                     " VALUES(?,?,?,?,?,1,0)", (iid, sig, err, now, now))
    conn.commit()


def quarantine_touch(conn, iid, now):
    """skip 한 사이클을 센다 — count(strike)는 그대로, skips 만 오른다."""
    conn.execute("UPDATE quarantine SET last_seen=?, skips=skips+1 WHERE iid=?",
                 (now, iid))
    conn.commit()


def is_quarantined(row, sig):
    """행이 있고 지문이 같고 strike 가 임계에 닿았을 때만 skip 자격."""
    return bool(row) and row["sig"] == sig and row["count"] >= QUARANTINE_AFTER


def quarantine_drop(conn, iid):
    conn.execute("DELETE FROM quarantine WHERE iid=?", (iid,))
    conn.commit()


def quarantine_clear(conn):
    n = conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]
    conn.execute("DELETE FROM quarantine")
    conn.commit()
    return n


def quarantine_prune(conn, live_iids):
    """이번 사이클에 op 가 안 나온 이슈는 조정이 끝난 것 — 격리 행을 걷는다."""
    stale = [iid for iid in quarantine_load(conn) if iid not in live_iids]
    for iid in stale:
        quarantine_drop(conn, iid)
    return stale


def _now():
    return datetime.now().isoformat(timespec="seconds")


OpsResult = namedtuple("OpsResult", "ok fail skipped")

# ---- 실패 알림 — 5분 빨강 유닛은 아무도 안 읽는다(독립 리뷰) ----

# 관제소 루트는 이 파일(`plugins/google/gapi/`)에서 세 겹 위다. realpath 로 푼다 — 옛 자리
# 심링크(`tools/gmail/gtasks_core.py`)로 import 해도 루트를 찾게(판 F).
_WATCHDOG_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.realpath(__file__)))))
NOTIFY_KIND = "other"          # notify.KINDS 에 있는 종류 — 새 종류를 만들지 않는다
NOTIFY_PRIO = 4


def _emit(kind, title, **kw):
    """왓치독 notify 원장 경유(직접 publish 금지 — notify.py 머리말). 같은 관제소
    트리 안이라 워크트리·본 체크아웃 어느 쪽에서도 같은 판의 notify 를 문다."""
    if _WATCHDOG_DIR not in sys.path:
        sys.path.insert(0, _WATCHDOG_DIR)
    import notify                                  # noqa: PLC0415 — 지연 import
    return notify.emit(kind, title, **kw)


def fail_dedup(iid, sig):
    return f"gtasks-fail:{iid}:{sig[:12]}"


def notify_failure(iid, kind, sig, err, emit=None):
    """보내서 실패한 건 1건당 알림 1건 — dedup 키가 (이슈, 지문) 이라 같은
    고장은 30일 창 안에 한 번만 폰에 간다(5분마다 아님). 알림 실패는 본업을
    못 죽인다 — stderr 한 줄로 삼킨다."""
    try:
        (emit or _emit)(
            NOTIFY_KIND, f"gtasks 동기화 실패 — issue={iid} {kind}",
            body=str(err)[:300], dedup=fail_dedup(iid, sig),
            prio=NOTIFY_PRIO, tags=["warning", "gtasks"])
    except Exception as e:                        # noqa: BLE001 — 계약
        print(f"gtasks 알림 실패 issue={iid}: {e}", file=sys.stderr)


def exit_code(result):
    """유닛의 빨강은 **신규** 실패에만 — 격리 skip 은 이미 아는 고장이다."""
    return 1 if result.fail else 0


def summary_line(result, n_ops, n_issues, n_tasks):
    return (f"동기화: 작업 {n_ops}건 성공 {result.ok} 실패(신규) {result.fail}"
            f" 격리 skip {result.skipped} (이슈 {n_issues}, task {n_tasks})")


# ---- 실행부 — service 는 덕 타이핑(실물 googleapiclient / 테스트 stub) ----

def read_issues(db_path):
    """tracker.db 읽기 전용 SELECT. mode=ro 라 파일이 없으면 만들지 않고
    OperationalError — 잘못된 경로로 빈 미러를 만드는 사고를 막는다.

    **`kind <> 'idea'` 는 이 미러의 존재 이유를 지키는 조건이다**(이슈 #354
    코드리뷰 Critical-1). 인박스 조각은 "아직 할 일이 아닌 것"이라 이슈
    화면에서도 가려지는데, 필터가 없으면 5분 주기 단방향 push 가 그 조각의
    제목·본문을 그대로 구글 할 일로 만들어 **폰 알림까지 간다**(실측: 라이브
    `issue.id=358 kind='idea'` 가 이미 미러돼 `gtasks-map.db` 에 매핑이
    있었다). 인박스가 있는 이유가 정확히 "이슈로 만들지 않고 던져 두는 것"
    이라, 그 조각이 할 일이 되는 순간 인박스는 약속을 못 지킨다.

    **`issue_task` 뷰를 안 쓰는 이유** — 이 접속은 `mode=ro` 라 뷰가 아직
    없는 DB(마이그레이션 전, `tracker.connect` 가 한 번도 안 열린 사본)에서
    `OperationalError` 로 죽고, 그러면 미러 사이클 자체가 멈춘다. 컬럼
    `kind` 는 뷰보다 훨씬 오래된 마이그레이션 칸이라 같은 위험이 없다.
    `search._logs` 가 뷰 대신 `kind` 를 직접 보는 것과 같은 판단이다.

    **한 방향 미러의 자가 치유** — 이미 새어 나간 조각은 손으로 지울 필요가
    없다: 다음 사이클에 이 SELECT 가 그 id 를 안 내면 `plan_ops` 의 마지막
    루프가 "매핑엔 있는데 트래커엔 없다"로 보고 `delete`(구글 task 삭제 +
    unmap)를 낸다. 구글 쪽에서 이미 지워졌으면 `unmap` 으로 매핑만 정리한다.
    """
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in
                conn.execute("SELECT id, title, body, state, due FROM issue"
                             " WHERE kind <> 'idea'")]
    finally:
        conn.close()


def execute_ops(service, tlid, mconn, ops, dry=False, log=print, now=None,
                notify=notify_failure):
    """op 목록 실행. 항목별 실패 격리 — 한 건이 사이클을 못 죽인다.
    dry=True 는 API 도 매핑 db 도 격리 표도 안 건드리고 목록만 보여준다.

    반환 OpsResult(ok, fail, skipped): fail 은 **보내서 실패한** 건(4xx 든
    5xx 든 — 격리에 닿기 전 strike 도 여기), skipped 는 격리(같은 지문 4xx
    QUARANTINE_AFTER 회 이상)라 안 보낸 것. 보내서 실패한 건마다 notify 1회
    (skip 은 알리지 않는다 — 이미 아는 고장)."""
    ok = fail = skipped = 0
    now = now or _now()
    quarantined = quarantine_load(mconn)
    for op in ops:
        kind, iid = op[0], op[1]
        sig = op_sig(op)
        held = quarantined.get(iid)
        if is_quarantined(held, sig):
            skipped += 1
            log(f"{'[dry] ' if dry else ''}격리 skip issue={iid}"
                f" (4xx {held['count']}회·skip {held['skips']}회,"
                f" since {held['first_seen']})")
            if not dry:
                quarantine_touch(mconn, iid, now)
            continue
        try:
            if dry:
                log(f"[dry] {kind} issue={iid}")
                ok += 1
                continue
            if kind == "insert":
                _, iid, body = op
                t = service.tasks().insert(
                    tasklist=tlid, body=clean_insert(body)).execute()
                map_set(mconn, iid, t["id"])
            elif kind == "patch":
                _, iid, tid, body = op
                service.tasks().patch(
                    tasklist=tlid, task=tid, body=body).execute()
            elif kind == "delete":
                _, iid, tid = op
                service.tasks().delete(tasklist=tlid, task=tid).execute()
                map_unset(mconn, iid)
            elif kind == "unmap":
                map_unset(mconn, iid)
            ok += 1
            if held:
                quarantine_drop(mconn, iid)
                log(f"격리 해제 issue={iid} (내용 변경 후 성공)")
        except Exception as e:                    # noqa: BLE001 — 격리가 목적
            fail += 1
            log(f"실패 {kind} issue={iid}: {e}")
            if is_permanent(e):
                # 4xx 만 strike — 5xx·소켓은 기록 없이 매 사이클 빨강(장애).
                quarantine_put(mconn, iid, sig, e, now)
            notify(iid, kind, sig, e)
    if not dry:
        for iid in quarantine_prune(mconn, {op[1] for op in ops}):
            log(f"격리 해제 issue={iid} (조정 완료)")
    return OpsResult(ok, fail, skipped)
