"""일 표(`work`)와 내장 실행기(이슈 #1153).

콘솔과 실행기가 한 프로세스다. 그래서 일을 HTTP 로 주고받지 않고, `run` 이
**같은 프로세스에서 처리기를 직접 부르면서** 그 과정을 `work` 표에 적는다.

지킬 것 둘.
- **기록 실패는 일을 막지 않는다.** 장부 한 줄 때문에 세션 발사가 서면 안 된다
  (`dispatch._record_bg_id` 와 같은 판단). 쓰기 락이 걸려 한 번 실패하면 그 호출에서는 더 기록을
  시도하지 않는다 — 대기(`DB_WAIT_SEC`)가 호출 하나에 한 번만 붙는다.
- **`tracker` 는 지연 import 다.** `dispatch` 같은 실행 코어가 DB 없이 import 되는 성질을 지킨다.
  `tracker.DB_PATH` 는 부르는 시점에 읽는다(테스트가 갈아 끼운다).
"""
import contextvars
import datetime
import json
import sqlite3
import subprocess
import sys
import threading
import time

import hold
import wdhome

LOCAL_EXECUTOR = "local"

# 일 종류는 닫힌 목록이다(하위 설계 2 의 3.1). 목록 밖은 `refused`.
KINDS = (
    "launch", "resume", "stop", "chat", "code_mail", "diff", "command", "session",
    "oneshot", "repo_probe", "merge_local", "plugin_job", "chat_after", "secretary_renew", "temp_give",
    "chat_sched", "force_relay", "chat_stt", "chat_hold", "app_answer",
)

# 0 대화·멈춤 · 1 발사·재개·머지 · 2 유지관리. `chat_after` 는 세션 대화의 끝난 뒤 보내기(이슈 #2395, `sessionchat.run_after`),
# `secretary_renew` 는 일하는 조수의 새벽 교체(이슈 #20111, `secretary.run_renew`), `temp_give` 는 조수 대화에서 준 글을 임시
# 조수로 넘기기(이슈 #20111 판 3, `tempsec.run_give` — 콘솔이 다시 떠도 남는 몫, 보통은 보낼 때 띄운 스레드가 먼저 집는다). `chat_sched` 는 예약 발송(이슈 #20289, `chatsched.run_sched`)이다.
# `chat_stt` 는 음성 메시지 받아쓰기와 그 뒤 보내기(이슈 #20346, `chatstt.run`)다.
# `chat_hold` 는 보낸 글을 몇 초 들고 있다가 넘기기(이슈 #20705, `chathold.run_hold`) — 보통은 콘솔 안 타이머가 먼저 넘긴다.
# `app_answer` 는 폰 알림에서 누른 답을 되돌릴 시간 뒤에 저장하기(이슈 #20790, `phoneanswer.run_job`)이고 `chat_hold` 와 같은 틀이다.
# `force_relay` 는 새 세션으로 넘어가기(이슈 #20300, `forcerelay.run_job`) — 누를 때 띄운 스레드가 `run` 으로 도는 장부 행일 뿐이다.
PRIORITY = {k: 2 for k in KINDS}
PRIORITY.update({"chat": 0, "stop": 0, "code_mail": 0, "chat_after": 0, "secretary_renew": 0, "temp_give": 0,
                 "chat_sched": 0, "chat_stt": 0, "force_relay": 0, "chat_hold": 0, "app_answer": 0, "launch": 1, "resume": 1, "session": 1, "merge_local": 1})

# 처리기가 「아직 아니다」(`held`)를 낸 일을 다시 내주기까지(이슈 #1163·#2117).
HELD_RETRY_SEC = 300

LEASE_SEC = 60          # 임대 길이 — 개인 모드는 형식상 적는다
KEEP_DAYS = 14          # 끝난 일의 payload 를 비우는 기준(확정 결정 3)
DB_WAIT_SEC = 2         # 쓰기 락 대기 상한 — 발사를 이보다 오래 붙들지 않는다

_PRUNE_STATES = ("done", "failed", "refused", "cancelled")
_END_STATES = ("done", "failed", "refused")

_HANDLERS = {}
_RECORDS = {}
_UNCERTAIN = {}

# 발사 자리를 차지하는 종류 — `lease` 가 `free` 를 넘겨 내주지 않는다(하위 설계 2 의 3.3).
LAUNCH_KINDS = ("launch", "resume", "session")
# 관제소가 멈춘 동안 시작하지 않는 일(이슈 #20676). 머지(`merge_local`)는 워커가 다음 행 앞에서 접고, 끄기와 산 세션에 넣는 글은 그대로 간다
HOLD_KINDS = (*LAUNCH_KINDS, "oneshot", "command", "plugin_job", "force_relay")

# 일이 생겼다는 신호 — 긴 끌어오기가 붙든 요청을 깨운다. 기다리는 쪽은 `with WAKE: WAKE.wait(t)`.
WAKE = threading.Condition()

# 이 스레드에서 지금 처리기가 도는 일 번호 — 처리기가 자기 행에 닿아야 할 때(확인 불가 정리) 쓴다.
_CURRENT_ID = contextvars.ContextVar("work_current_id", default=None)


class Refused(Exception):
    """처리기(또는 `run`)가 일을 거절한다. `run` 은 상태 `refused` 로 적고 다시 던진다."""


_KEEP = object()


class Held(Refused):
    """관제소가 멈춰 있어 시작하지 않았다(`hold`). 풀린 뒤에 다시 하면 된다."""


def register(kind, handler, *, record=_KEEP):
    """`handler(payload) -> (돌려줄 값, 끝 상태 "done"|"failed"|"refused", 결과 사전)`.

    `record(conn, row, state, result)` 는 결과가 콘솔 DB 에 닿을 때 콘솔 쪽에서 한 번 도는 기록 몫이다.
    `row` 는 일 행 사전(`payload` 는 사전으로 풀려 있다). 개인 모드 `run` 은 처리기 뒤 제 접속으로,
    팀 모드는 `report`(정산 포함)가 부른다. 실패는 삼키고 stderr 한 줄. `record` 를 빼면 이미 등록된 기록 몫을
    그대로 둔다 — 처리기만 갈아 끼우는 재등록(실행기 데몬의 `partial`)이 기록 몫을 조용히 지우면 안 된다.
    지우려면 `record=None` 을 준다."""
    _HANDLERS[kind] = handler
    if record is None:
        _RECORDS.pop(kind, None)
    elif record is not _KEEP:
        _RECORDS[kind] = record


def register_uncertain(kind, fn):
    """`fn(conn, row)` 은 그 종류의 일이 결과 없이 `uncertain` 으로 내려간 순간 콘솔 쪽에서 한 번 도는 몫이다 — 임대가
    지난 것(`expire`)과 실행기가 장부의 「시작」만 보고한 것(`report(state="uncertain")`) 둘 다. `row` 는 전환 뒤 일 행
    사전(`payload` 는 사전). `fn=None` 이면 뗀다."""
    if fn is None:
        _UNCERTAIN.pop(kind, None)
    else:
        _UNCERTAIN[kind] = fn


def _call_uncertain(conn, rows):
    """`uncertain` 으로 막 내려간 행마다 그 종류의 몫을 부른다. 실패는 삼킨다 — 전환은 이미 커밋됐다."""
    for r in rows:
        fn = _UNCERTAIN.get(r["kind"])
        if fn is None:
            continue
        try:
            fn(conn, _row_dict(r))
        except Exception as e:                                  # noqa: BLE001
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            print(f"[work] 확인 불가 몫 실패({r['kind']} #{r.get('id')}): {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)


def _call_record(conn, row, state, result):
    """그 종류의 기록 몫을 한 번 부른다. 실패는 삼킨다 — 결과는 이미 적혔고, 기록 한 줄이 보고를 막지 않는다."""
    rec = _RECORDS.get(row["kind"])
    if rec is None:
        return
    try:
        rec(conn, row, state, result)
    except Exception as e:                                      # noqa: BLE001
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        print(f"[work] 기록 몫 실패({row['kind']} #{row.get('id')}): {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)


def _record_own_conn(row, state, result):
    """개인 모드 — 장부 접속이 아니라 제 접속(`tracker.connect()`)으로 기록 몫을 부른다. 장부 쓰기가
    죽어도 기록(예: `bg_launch` 행)은 남아야 한다(`dispatch._record_bg_id` 가 제 접속을 여는 것과 같다)."""
    if row["kind"] not in _RECORDS:
        return
    import tracker
    try:
        conn = tracker.connect()
    except (sqlite3.Error, OSError) as e:
        print(f"[work] 기록 몫 접속 실패({row['kind']}): {e}", file=sys.stderr, flush=True)
        return
    try:
        _call_record(conn, row, state, result)
    finally:
        conn.close()


def _now(offset_sec=0):
    # tracker._now() 와 같은 모양 — prune 의 문자열 비교가 일관되어야 한다.
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + offset_sec))


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, default=str)


class _Ledger:
    """한 번의 `run` 이 쓰는 자기 접속. 어느 쓰기든 실패하면 죽은 것으로 두고 더 쓰지 않는다."""

    def __init__(self, kind):
        self.kind = kind
        self.conn = None
        self.row_id = None
        self.dead = False

    def _fail(self, e):
        self.dead = True
        print(f"[work] 기록 실패({self.kind}): {e}", file=sys.stderr, flush=True)

    def _open(self):
        import tracker
        path = tracker.DB_PATH
        wdhome.refuse_live_in_test(path, "트래커 DB")   # 이슈 #20411
        import dbdoor
        if dbdoor.side(path) == "door":         # 관제소가 다른 PC 에 있다 — 그 자리의 파일이 아니라 문으로 쓴다(이슈 #20676)
            conn = dbdoor.connect(path, busy=DB_WAIT_SEC)
        else:
            conn = sqlite3.connect(path, timeout=DB_WAIT_SEC)
        conn.row_factory = sqlite3.Row
        return conn, path

    def _insert(self, conn, state, payload, issue_id, requested_by, priority, result):
        now = _now()
        lease = _now(LEASE_SEC) if state == "leased" else None
        cur = conn.execute(
            "INSERT INTO work(executor_id,kind,payload,state,priority,lease_until,issue_id,"
            "requested_by,result,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (LOCAL_EXECUTOR, self.kind, _json(payload), state, priority, lease, issue_id,
             requested_by, result, now, now))
        conn.commit()
        return cur.lastrowid

    def begin(self, payload, issue_id, requested_by, priority, *, state="queued", result="",
              lease_sec=None):
        """행을 만든다. `queued` 로 시작하면 `leased` → `started` 까지 올린다.

        `started` 의 임대는 `lease_sec`(없으면 `LEASE_SEC`) — 오래 도는 종류가 길게 달라고 한다."""
        try:
            conn, path = self._open()
            self.conn = conn
            try:
                self.row_id = self._insert(conn, state, payload, issue_id, requested_by,
                                           priority, result)
            except sqlite3.OperationalError as e:
                if "no such table" not in str(e):
                    raise
                # 표가 없다 — DDL 을 여기 베끼지 않고 tracker 가 스키마를 만들게 한다.
                import tracker
                conn.close()
                tracker.connect(path).close()
                conn, _ = self._open()
                self.conn = conn
                self.row_id = self._insert(conn, state, payload, issue_id, requested_by,
                                           priority, result)
            if state == "queued":
                self._set("leased", lease_until=_now(LEASE_SEC))
                self._set("started", lease_until=_now(lease_sec or LEASE_SEC))
        except (sqlite3.Error, OSError) as e:
            self._fail(e)

    def _set(self, state, *, result=None, lease_until=None):
        sets, args = ["state=?", "updated=?"], [state, _now()]
        if result is not None:
            sets.append("result=?")
            args.append(result)
        if lease_until is not None:
            sets.append("lease_until=?")
            args.append(lease_until)
        self.conn.execute(f"UPDATE work SET {', '.join(sets)} WHERE id=?",
                          (*args, self.row_id))
        self.conn.commit()

    def finish(self, state, result):
        if self.dead or self.row_id is None:
            return
        try:
            self._set(state, result=_json(result))
        except (sqlite3.Error, OSError) as e:
            self._fail(e)

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except sqlite3.Error:
                pass


def current_id():
    """이 스레드에서 지금 처리기가 도는 일의 `work.id`. 밖이거나 장부가 죽었으면 None."""
    return _CURRENT_ID.get()


def _own_row(what, fn):
    """지금 도는 일의 행을 장부처럼 제 접속으로 만진다 → `fn(접속, 번호)` 의 값, 못 하면 None."""
    led = _Ledger(what)
    try:
        led.conn = led._open()[0]
        return fn(led.conn, current_id())
    except (sqlite3.Error, OSError, ValueError) as e:
        led._fail(e)
        return None
    finally:
        led.close()


def put(cells):
    """이 스레드에서 도는 일의 값에 그 칸들을 더한다 → 적었나. 도는 일이 없으면 적을 데도 없다."""
    def go(conn, rid):
        p = json.loads(conn.execute("SELECT payload FROM work WHERE id=?", (rid,)).fetchone()["payload"])
        conn.execute("UPDATE work SET payload=? WHERE id=?", (_json({**p, **cells}), rid))
        conn.commit()
        return True
    return current_id() is not None and _own_row("put", go) is True


def strip(cells):
    """이 스레드에서 도는 일의 값에서 그 칸들을 지운다 → 지웠나. 적힌 행이 없으면 지울 것도 없다."""
    def go(conn, rid):
        p = json.loads(conn.execute("SELECT payload FROM work WHERE id=?", (rid,)).fetchone()["payload"])
        conn.execute("UPDATE work SET payload=? WHERE id=?", (_json({k: v for k, v in p.items() if k not in cells}), rid))
        conn.commit()
        return True
    return current_id() is None or _own_row("strip", go) is True


def rival():
    """이 스레드에서 도는 띄우기보다 먼저 선, 같은 이슈의 끝나지 않았거나 떴는데 아직 회차가 아닌 띄우기가 있나. 못 읽으면 None 이다.
    앞의 것만 보니 함께 선 둘 가운데 하나는 지나간다."""
    from tracker import LOOSE_LAUNCH          # 함수 안 — tracker 가 이 모듈을 싣는다

    def go(conn, rid):
        now, asked = _now(), """payload LIKE '%"ask": "%'"""
        return conn.execute(
            "SELECT 1 FROM work WHERE issue_id=(SELECT issue_id FROM work WHERE id=?) AND kind IN ('launch','session') AND id<?"
            f" AND (state='uncertain' AND {asked} OR {LOOSE_LAUNCH} AND {asked} OR state IN ('leased','started') AND (lease_until>=? OR {asked})"
            " OR state='queued' AND updated>=?) LIMIT 1", (rid, rid, now, _now(-LEASE_SEC))).fetchone() is not None
    return _own_row("rival", go)


def requested_by_default():
    """호출자가 `requested_by` 를 안 적었을 때의 값 — 이 스레드에 심긴 요청의 사람 id 를 글로(`str(user_id)`),
    없으면 빈 값이다(팀 콘솔 P3, 이슈 #1157). 개인 모드는 사람을 안 심으므로 늘 빈 값이다.
    `tracker` 가 `work` 를 import 하므로 여기서는 늦게 부른다."""
    import tracker
    uid = tracker.src_user_now()
    return "" if uid is None else str(uid)


def run(kind, payload, *, issue_id=None, requested_by="", priority=None, lease_sec=None):
    """내장 실행기 — 일을 표에 적으며 처리기를 직접 부르고, 처리기의 첫 값을 돌려준다.

    처리기가 던진 예외는 기록 뒤 **그대로** 다시 던진다(부른 쪽이 지금 받던 그 예외다).
    `lease_sec` 은 `started` 임대 길이(없으면 `LEASE_SEC`)."""
    if kind not in KINDS:
        raise Refused(f"모르는 일 종류: {kind}")
    requested_by = requested_by or requested_by_default()      # 배치·머지 큐가 적은 출처 글은 그대로 둔다
    prio = PRIORITY[kind] if priority is None else priority
    handler = _HANDLERS.get(kind)
    led = _Ledger(kind)
    token, inner = None, current_id() is not None

    def end(state, result):
        # 장부에 끝을 적고, 같은 자리에서 기록 몫을 부른다(팀 모드 `report` 와 같은 순서: 결과 → 기록).
        led.finish(state, result)
        row = {"id": led.row_id, "executor_id": LOCAL_EXECUTOR,
               "kind": kind, "payload": payload, "issue_id": issue_id,
               "requested_by": requested_by, "priority": prio}
        _record_own_conn(row, state, result)

    try:
        if handler is None:
            led.begin(payload, issue_id, requested_by, prio, state="refused",
                      result=_json({"reason": "처리기 없음"}))
            raise Refused(f"처리기 없음: {kind}")
        led.begin(payload, issue_id, requested_by, prio, lease_sec=lease_sec)
        if not led.dead and led.row_id is not None:
            token = _CURRENT_ID.set(led.row_id)
        try:
            # 행을 적은 뒤에 본다 — 멈춤이 이 뒤에 걸리면 `hold.busy` 가 이 행을 본다. 이미 도는 일 안의 것은 끝까지 간다: 넘기기가 옛 세션을 끈 뒤다
            if kind in HOLD_KINDS and not inner and (said := hold.why()):
                raise Held(hold.refusal(said))
            value, state, result = handler(payload)
        except Refused as e:
            end("refused", {"reason": str(e)})
            raise
        except subprocess.TimeoutExpired as e:
            # 결과를 모른다 — 기록 몫은 부르지 않는다(팀 모드 `report(state="uncertain")` 와 같다).
            led.finish("uncertain", {"error": f"{type(e).__name__}: {e}"})
            raise
        except Exception as e:                                  # noqa: BLE001
            end("failed", {"error": f"{type(e).__name__}: {e}"})
            raise
        if state not in _END_STATES:
            state, result = "failed", {"error": f"처리기가 모르는 끝 상태: {state}"}
        end(state, result)
        return value
    finally:
        if token is not None:
            _CURRENT_ID.reset(token)
        led.close()


def prune(conn, days=KEEP_DAYS, now=None):
    """끝난 일 가운데 `updated` 가 기준보다 오래된 행의 payload 를 `'{}'` 로 비운다. 비운 행 수.

    행 자체는 남긴다(이력). payload 가 명령줄·프롬프트 같은 큰 덩어리를 싣기 때문이다."""
    at = now or _now()
    cut = (datetime.datetime.fromisoformat(at)
           - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    ph = ",".join("?" * len(_PRUNE_STATES))
    cur = conn.execute(
        f"UPDATE work SET payload='{{}}' WHERE state IN ({ph}) AND updated<? AND payload!='{{}}'",
        (*_PRUNE_STATES, cut))
    conn.commit()
    return cur.rowcount


def _dicts(conn, sql, args=()):
    """접속의 `row_factory` 와 무관하게 사전 목록으로 돌려준다."""
    cur = conn.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _to_uncertain(conn, where, args):
    """`where` 에 맞는 열린(leased·started) 행을 `uncertain` 으로 내리고, 바뀐 행(전환 뒤 값)을 돌려준다."""
    at = _now()
    rows = _dicts(conn, f"SELECT * FROM work WHERE state IN ('leased','started') AND {where}"
                  " ORDER BY id", args)
    changed = []
    for r in rows:
        # 읽은 뒤 다른 쪽이 끝냈을 수 있다 — 상태를 다시 걸어 그 행은 건드리지 않는다.
        cur = conn.execute(
            "UPDATE work SET state='uncertain', updated=? WHERE id=? AND state IN ('leased','started')",
            (at, r["id"]))
        if cur.rowcount:
            r["state"], r["updated"] = "uncertain", at
            changed.append(r)
    conn.commit()
    return changed


def _kind_filter(kinds):
    if kinds is None:
        return "", ()
    kinds = tuple(kinds)
    return f" AND kind IN ({','.join('?' * len(kinds))})", kinds


def _repo_filter(repo, default_repo):
    """페이로드 저장소 조건(이슈 #1538) — `repo` 가 None 이면 조건 없음.

    머지 락이 저장소마다라, 「락을 쥐었으니 started 는 죽은 처리기의 것」은 **그 저장소 일**에만 참이다. 저장소는
    페이로드 `repo` 이고 비었거나 없으면 `default_repo`(머지 큐의 기본 저장소 — 이 모듈은 config 를 모른다)다.
    깨진 페이로드는 `json_extract` 가 던지므로 `json_valid` 로 먼저 거른다(그 행은 기본 저장소로 센다)."""
    if repo is None:
        return "", ()
    return (" AND COALESCE(NULLIF(CASE WHEN json_valid(payload) THEN json_extract(payload, '$.repo') END, ''),"
            " ?) = ?", (default_repo, repo))


def expire(conn, *, executor_id=LOCAL_EXECUTOR, kinds=None, now=None, repo=None, default_repo=""):
    """임대가 지난 `leased`·`started` 행을 `uncertain` 으로. 바뀐 행을 돌려준다.

    시각은 `_now()` 문자열끼리 비교한다(같은 꼴이라 사전순이 곧 시각순). `kinds` 가 없으면 전 종류.
    `repo` 를 주면 그 저장소 페이로드만(`_repo_filter`). 바뀐 행마다 확인 불가 몫(`register_uncertain`)을 부른다."""
    kf, kargs = _kind_filter(kinds)
    rf, rargs = _repo_filter(repo, default_repo)
    changed = _to_uncertain(conn, f"executor_id=? AND lease_until<?{kf}{rf}",
                            (executor_id, now or _now(), *kargs, *rargs))
    _call_uncertain(conn, changed)
    return changed


def orphan(conn, *, kinds, executor_id=LOCAL_EXECUTOR, repo=None, default_repo=""):
    """임대와 무관하게 그 종류의 `leased`·`started` 행을 `uncertain` 으로. 바뀐 행을 돌려준다.

    부른 쪽이 그 종류의 락을 쥐고 있어 「도는 다른 처리기는 없다」를 아는 자리 전용이다. 락이 저장소마다면
    `repo` 로 그 저장소 일만 고른다(`_repo_filter`) — 안 그러면 다른 저장소의 산 일을 확인 불가로 내린다."""
    kf, kargs = _kind_filter(kinds)
    rf, rargs = _repo_filter(repo, default_repo)
    return _to_uncertain(conn, f"executor_id=?{kf}{rf}", (executor_id, *kargs, *rargs))


def reopen(conn, ids):
    """됐다고 적힌 띄우기 가운데 회차가 안 선 것(`tracker.loose_launches`)을 정산이 끝내게 `uncertain` 으로 되돌린다. 결과는 둔다."""
    for i in ids:
        conn.execute("UPDATE work SET state='uncertain', updated=? WHERE id=? AND state='done'", (_now(), i))
    if ids:
        conn.commit()


def unsure_asks(conn, kinds, since):
    """다리로 다른 PC 에 보냈고 끝을 모르는 행(이슈 #20676, id 순, `payload` 는 사전). 돌던 콘솔이 죽어 임대가 지난 채 남은 `leased`·`started` 도
    먼저 내린다 — 때가 있는 일(`not_before`)은 대기 일 고리가 스스로 되돌리니 두고, 값에 번호(`ask`)가 없는 행은 `since` 뒤의 `uncertain` 만 낸다(번호는
    `dispatch.ask_of` 가 짓는다)."""
    kf, kargs = _kind_filter(kinds)
    asked = """payload LIKE '%"ask": "%'"""
    _call_uncertain(conn, _to_uncertain(conn, f"{asked} AND COALESCE(not_before,'')='' AND lease_until<?{kf}", (_now(), *kargs)))
    return [_row_dict(r) for r in _dicts(
        conn, f"SELECT * FROM work WHERE executor_id=? AND state='uncertain' AND ({asked} OR updated>=?){kf} ORDER BY id",
        (LOCAL_EXECUTOR, since, *kargs))]


def open_rows(conn, kind, *, executor_id=LOCAL_EXECUTOR, states=("uncertain",), repo=None, default_repo=""):
    """그 종류의 `states` 행 목록(id 순). `payload` 는 사전으로 풀어 준다(깨졌으면 `{}`). `repo` 는 `orphan` 과 같다."""
    states = tuple(states)
    rf, rargs = _repo_filter(repo, default_repo)
    rows = _dicts(
        conn, f"SELECT * FROM work WHERE executor_id=? AND kind=? AND state IN "
        f"({','.join('?' * len(states))}){rf} ORDER BY id", (executor_id, kind, *states, *rargs))
    for r in rows:
        try:
            r["payload"] = json.loads(r["payload"])
        except (TypeError, ValueError):
            r["payload"] = {}
    return rows


def ask_release(conn, row, asked):
    """사람이 확인 불가를 풀라고 했는데 재는 PC 가 여기가 아니다 — 일(`open_rows` 의 `row`)의 페이로드에 적어 두면 그 PC 의 재기가 못 잴 때
    보고 푼다. `asked` 는 누른 요청과 그때의 모습이고, None 이면 적어 둔 것을 거둔다. `updated`(화면의 「바뀐 때」)는 안 옮긴다."""
    payload = {k: v for k, v in row["payload"].items() if k != "release"}
    if asked:
        payload["release"] = asked
    conn.execute("UPDATE work SET payload=? WHERE id=? AND state='uncertain'", (_json(payload), row["id"]))
    conn.commit()


def settle(conn, work_id, state, result, *, how):
    """`uncertain` 인 행만 `state`(done·failed·refused·cancelled)로 푼다. 풀었으면 True.

    `refused` 는 실행기 장부가 돌려준 거절이 `uncertain` 을 풀 때 온다(팀 콘솔 P4).

    결과 JSON 에 `"settled": how`(잰 것인지 사람이 푼 것인지)를 더한다. 조건부 UPDATE 라 이미 풀린
    행이면 False — 두 번 풀려도 뒤엣것이 앞엣것을 덮지 않는다."""
    if state not in ("done", "failed", "refused", "cancelled"):
        raise ValueError(f"settle 이 모르는 끝 상태: {state}")
    cur = conn.execute(
        "UPDATE work SET state=?, result=?, updated=? WHERE id=? AND state='uncertain'",
        (state, _json({**result, "settled": how}), _now(), work_id))
    conn.commit()
    return cur.rowcount == 1


# ── 팀 모드: 콘솔이 쌓고 실행기가 끌어간다(팀 콘솔 P4, 하위 설계 2 의 3절) ──────────

def _plus(at, sec):
    """`_now()` 꼴 시각 글에 초를 더한다."""
    return (datetime.datetime.fromisoformat(at)
            + datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")


def _row_dict(r):
    """일 행 사전 — `payload` 를 사전으로 풀어 준다(깨졌으면 `{}`)."""
    r = dict(r)
    try:
        r["payload"] = json.loads(r["payload"])
    except (TypeError, ValueError):
        r["payload"] = {}
    return r


def _get(conn, work_id):
    rows = _dicts(conn, "SELECT * FROM work WHERE id=?", (work_id,))
    return _row_dict(rows[0]) if rows else None


def _result_of(row):
    try:
        return json.loads(row.get("result") or "{}")
    except (TypeError, ValueError):
        return {}


def wake():
    """붙든 끌어오기를 깨운다 — 일을 넣은 트랜잭션이 커밋된 뒤에 부른다."""
    with WAKE:
        WAKE.notify_all()


def enqueue(conn, kind, payload, *, executor_id, issue_id=None, requested_by="", priority=None,
            not_before=None, commit=True):
    """`queued` 행을 넣고 붙든 끌어오기를 깨운다. 일 번호를 돌려준다. 목록 밖 종류는 `Refused`.

    `requested_by` 를 안 적으면 이 스레드에 심긴 사람(`run` 과 같다). `not_before` 는 `_now()` 꼴 글.
    `commit=False` 면 커밋도 깨우기도 하지 않는다 — 부른 쪽이 연 트랜잭션 안에 남기고, 커밋한 뒤 `wake()` 를
    부른다."""
    if kind not in KINDS:
        raise Refused(f"모르는 일 종류: {kind}")
    requested_by = requested_by or requested_by_default()
    prio = PRIORITY[kind] if priority is None else priority
    now = _now()
    cur = conn.execute(
        "INSERT INTO work(executor_id,kind,payload,state,priority,not_before,issue_id,"
        "requested_by,created,updated) VALUES(?,?,?,'queued',?,?,?,?,?,?)",
        (executor_id, kind, _json(payload), prio, not_before, issue_id, requested_by, now, now))
    if commit:
        conn.commit()
        wake()
    return cur.lastrowid


def lease(conn, executor_id, *, free, now=None, delayed_only=False):
    """그 실행기의 `queued` 이고 때가 된(`not_before <= now`) 일을 `priority, created` 순으로 골라
    `leased`·`lease_until=now+60` 으로 바꾸고 돌려준다. `delayed_only` 면 `not_before` 가 적힌 일만 — 내장 실행기의
    대기 일 고리(`run_queued`)용이다. 발사 셋(`LAUNCH_KINDS`)은 `free` 개까지만 내준다(하위 설계 2 의 3.3).
    머지 요청의 배타는 실행기 flock 이 지킨다.

    한 트랜잭션(`BEGIN IMMEDIATE`)이라 두 끌어오기가 같은 일을 함께 집지 못한다. 한 번 내준 일은
    `queued` 가 아니므로 다시 나가지 않는다(at-most-once)."""
    at = now or _now()
    until = _plus(at, LEASE_SEC)
    room = max(0, int(free))
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = _dicts(
            conn, "SELECT * FROM work WHERE executor_id=? AND state='queued'"
            " AND (not_before IS NULL OR not_before='' OR not_before<=?)"
            + (" AND COALESCE(not_before,'')<>''" if delayed_only else "")
            + " ORDER BY priority, created, id", (executor_id, at))
        out = []
        for r in rows:
            k = r["kind"]
            if k in LAUNCH_KINDS and room <= 0:
                continue
            room -= k in LAUNCH_KINDS
            conn.execute("UPDATE work SET state='leased', lease_until=?, updated=? WHERE id=?",
                         (until, at, r["id"]))
            r.update(state="leased", lease_until=until, updated=at)
            out.append(_row_dict(r))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return out


_REPORT_STATES = ("started", "uncertain", "held") + _END_STATES


def report(conn, executor_id, work_id, state, result, *, lease_sec=None, retry_sec=None):
    """실행기가 제 일의 상태를 보고한다. 바뀐 뒤(또는 그대로인) 행 사전을 돌려준다.

    - 남의 일이면 `PermissionError`, 없는 일이면 `LookupError`, 모르는 상태면 `ValueError`.
    - `started`: `leased`·`started` 인 일의 임대를 `now+(lease_sec or 60)` 으로 늘린다.
    - 끝 상태(`done`·`failed`·`refused`): `leased`·`started` 면 `result` 를 적고 기록 몫을 부른다.
      `uncertain` 이면 `settle(how="journal")` 로 풀고 기록 몫을 부른다. 이미 끝난 일이면 아무것도
      바꾸지 않고 돌려준다(같은 끝 상태의 재보고는 멱등, 다른 끝 상태면 stderr 한 줄).
    - `uncertain`: 재접속한 실행기의 장부에 「시작」만 있는 일 — `leased`·`started` 면 `uncertain` 으로
      내린다. 기록 몫은 부르지 않는다(결과를 모른다). 막 내려갔으면 확인 불가 몫(`register_uncertain`)을 부른다.
    - 끝 상태가 「확인 불가 풀기」로 `cancelled` 가 된 일(내준 적이 있다)에 오면 그 결과로 풀고 기록 몫을 부른다
      (`_settle_cancelled`, 하위 설계 2 의 3.4).
    - `held`(풀 소진 — 처리기를 부르지 않았다, #1163): `leased`·`started` 인 일을 `queued`·`not_before=now+
      HELD_RETRY_SEC`(`retry_sec` 를 주면 그 값)·`lease_until=NULL` 로 되돌리고 `result` 를 적는다. 같은 일 번호로 다시
      나간다. 기록 몫은 부르지 않는다. 그 밖 상태면 바꾸지 않는다(stderr 한 줄)."""
    if state not in _REPORT_STATES:
        raise ValueError(f"보고가 모르는 상태: {state}")
    row = _get(conn, work_id)
    if row is None:
        raise LookupError(f"없는 일: {work_id}")
    if row["executor_id"] != executor_id:
        raise PermissionError(f"다른 실행기의 일: {work_id}")
    result = result or {}
    if state == "started":
        conn.execute("UPDATE work SET state='started', lease_until=?, updated=?"
                     " WHERE id=? AND state IN ('leased','started')",
                     (_now(lease_sec or LEASE_SEC), _now(), work_id))
        conn.commit()
        return _get(conn, work_id)
    if state == "uncertain":
        _call_uncertain(conn, _to_uncertain(conn, "id=?", (work_id,)))
        return _get(conn, work_id)
    if state == "held":
        cur = conn.execute("UPDATE work SET state='queued', not_before=?, lease_until=NULL, result=?, updated=?"
                           " WHERE id=? AND state IN ('leased','started')",
                           (_now(HELD_RETRY_SEC if retry_sec is None else retry_sec), _json(result), _now(), work_id))
        conn.commit()
        row = _get(conn, work_id)
        if cur.rowcount != 1:
            print(f"[work] 보고 무시(#{work_id}): {row['state']} 인 일에 held", file=sys.stderr, flush=True)
        return row
    cur = conn.execute("UPDATE work SET state=?, result=?, updated=?"
                       " WHERE id=? AND state IN ('leased','started')",
                       (state, _json(result), _now(), work_id))
    conn.commit()
    if cur.rowcount == 1:
        row = _get(conn, work_id)
        _call_record(conn, row, state, result)
        return row
    if settle(conn, work_id, state, result, how="journal") or _settle_cancelled(conn, work_id, state, result):
        row = _get(conn, work_id)
        _call_record(conn, row, state, result)
        return row
    row = _get(conn, work_id)
    if row["state"] != state:
        print(f"[work] 보고 무시(#{work_id}): {row['state']} 인 일에 {state}",
              file=sys.stderr, flush=True)
    return row


def _settle_cancelled(conn, work_id, state, result):
    """「확인 불가 풀기」(`uncertain` → `cancelled`) 뒤에 실행기가 돌아와 실제 끝을 보고한 일을 그 끝으로 푼다.
    풀었으면 True. 하위 설계 2 의 3.4 — 세션이 실제로 떴으면 그 이슈에 세션 둘이 보이고 산 세션 가드가 잡아야
    한다. 취소로 남겨 두면 기록 몫이 안 불려 세션 행·토큰 묶기가 없고, 맥박 답의 `cancel` 에 실려 실행기 장부가
    그 세션을 놓는다(맥박에서도 사라진다). 내준 적 없는 일(`lease_until` 빈 값 — `queued` 에서 취소)은 실행기가
    결과를 가질 수 없으니 풀지 않는다. 결과 JSON 에 취소한 사람(`cancelled_by`)을 남긴다."""
    row = _get(conn, work_id)
    if row is None or row["state"] != "cancelled" or not row["lease_until"] or state not in _END_STATES:
        return False
    by = _result_of(row).get("cancelled_by")
    extra = {"settled": "journal", **({"cancelled_by": by} if by else {})}
    cur = conn.execute(
        "UPDATE work SET state=?, result=?, updated=? WHERE id=? AND state='cancelled' AND lease_until<>''",
        (state, _json({**result, **extra}), _now(), work_id))
    conn.commit()
    return cur.rowcount == 1


def _requeue_stale_stops(conn, now):
    """내장 실행기의 늦춘 멈춤 가운데 이 고리가 집은 채(`leased`·`started`) 임대가 지난 것을 `queued` 로 되돌린다 — 처리
    도중 콘솔이 재기동되면 그 일을 끝낼 쪽이 없어 그 세션의 정리 예약이 조용히 사라진다(머지 전 리뷰 Minor). 이 고리는
    콘솔 프로세스의 스레드 하나라, 임대가 지난 행은 도는 처리기가 없는 행이다. `stop`·`chat_after`·`chat_sched`·`chat_stt`·`chat_hold`·`app_answer`·`secretary_renew`·`temp_give` 만 — 끝난 세션을 다시
    멈추는 것은 해가 없고, 새벽 교체(`secretary_renew`)는 돌 때마다 산 조수를
    다시 보고 글이 두 번 가도 교체는 한 번이며, 끝난 뒤 보내기(이슈 #2395)는 글 행의 `after → sent` 한 문장이 한 번만 넘기게 한다(at-most-once 를
    풀어도 되는 종류). 예약 발송(이슈 #20289)도 글 행의 `sched → sent` 한 문장이 한 번만 보내고, 음성 메시지(이슈 #20346)도 `stt → sent` 로 같다. 들고 있던 글(`chat_hold`, 이슈 #20705)도 `hold` 를 잡는 한 문장이 가른다. 폰 알림에서 누른 답(`app_answer`, 이슈 #20790)은 열린 결정에만 저장한다. 임시 조수 넘기기(`temp_give`)는 잠금 안에서 행이 아직 `temp` 일 때만 띄운다. 안 돌리면 그 글이 영영 「관제소가
    들고 있다」로 남는다. `run` 의 장부 행(`not_before` 없음)은 건드리지 않는다."""
    cur = conn.execute(
        "UPDATE work SET state='queued', lease_until=NULL, updated=? WHERE executor_id=? AND kind IN ('stop','chat_after','chat_sched','chat_stt','chat_hold','app_answer','secretary_renew','temp_give')"
        " AND state IN ('leased','started') AND COALESCE(not_before,'')<>'' AND lease_until<?",
        (now, LOCAL_EXECUTOR, now))
    conn.commit()
    if cur.rowcount:
        print(f"[work] 임대가 지난 늦춘 멈춤·끝난 뒤 보내기·예약 발송·음성 메시지·폰의 답·새벽 교체·임시 조수 넘기기 {cur.rowcount}건을 다시 넣었다(콘솔 재기동)", file=sys.stderr,
              flush=True)


def run_queued(conn, *, executor_id=LOCAL_EXECUTOR, now=None):
    """내장 실행기의 대기 일 — 그 실행기의 `queued` 이고 때가 된(`not_before`) 일을 임대해 처리기를 부르고 `report` 로
    끝을 적는다(기록 몫도 거기서). 처리한 일 번호 목록. 개인 모드의 늦춘 멈춤(`dispatch.schedule_stop`, 열린 결정 4)이
    이 길로 돈다 — 콘솔 프로세스의 고리(`console._local_queue`)가 부른다. **`not_before` 가 적힌 일만 집는다** —
    `run` 의 장부는 행을 `queued` 로 넣고 곧바로 `leased` 로 올리는데, 그 사이를 이 고리가 집으면 같은 일을 두 번
    돈다(`run` 은 `not_before` 를 적지 않는다). 발사 셋도 내주지 않는다(`free=0`). 처리기 예외는 `run` 과 같이
    접는다(거절 `refused`, 시간 초과 `uncertain`, 그 밖 `failed`). 처리기가 `held` 를 내면 같은 일을 결과의 `retry_sec` 뒤로
    다시 넣는다(이슈 #2117)."""
    if executor_id == LOCAL_EXECUTOR:
        _requeue_stale_stops(conn, now or _now())
    done = []
    for r in lease(conn, executor_id, free=0, now=now, delayed_only=True):
        handler = _HANDLERS.get(r["kind"])
        if hold.why():                      # 집은 뒤에 멈췄다 — 도로 놓는다
            report(conn, executor_id, r["id"], "held", {})
            continue
        try:
            if handler is None:
                raise Refused(f"처리기 없음: {r['kind']}")
            report(conn, executor_id, r["id"], "started", {})
            token = _CURRENT_ID.set(r["id"])
            try:
                _value, state, result = handler(r["payload"])
            finally:
                _CURRENT_ID.reset(token)
            if state not in _END_STATES + ("held",):
                state, result = "failed", {"error": f"처리기가 모르는 끝 상태: {state}"}
        except Refused as e:
            state, result = "refused", {"reason": str(e)}
        except subprocess.TimeoutExpired as e:
            state, result = "uncertain", {"error": f"{type(e).__name__}: {e}"}
        except Exception as e:                                  # noqa: BLE001
            state, result = "failed", {"error": f"{type(e).__name__}: {e}"}
        result = result if isinstance(result, dict) else {}
        if state == "held":
            # 처리기가 「아직 아니다」라고 했다(이슈 #2117, 이어달리기 옛 세대의 턴 끝 기다림) — 같은 일 번호로
            # `retry_sec`(없으면 HELD_RETRY_SEC) 뒤 다시 낸다.
            retry = result.get("retry_sec")
            report(conn, executor_id, r["id"], "held", result,
                   retry_sec=retry if isinstance(retry, int) and not isinstance(retry, bool) and retry >= 0 else None)
        else:
            report(conn, executor_id, r["id"], state, result)
        done.append(r["id"])
    return done


def cancel(conn, work_id, *, by):
    """`queued`·`uncertain` 인 일만 `cancelled` 로 돌린다. 돌렸으면 True. 누가 해도 되는지는 부른 쪽 몫
    (시킨 사람과 관리자, 라우트가 본다). `uncertain` 을 풀면 그 이슈가 새 발사를 받는다(3.4 「확인 불가 풀기」)."""
    cur = conn.execute(
        "UPDATE work SET state='cancelled', result=?, updated=? WHERE id=? AND state IN ('queued','uncertain')",
        (_json({"cancelled_by": by}), _now(), work_id))
    conn.commit()
    return cur.rowcount == 1
