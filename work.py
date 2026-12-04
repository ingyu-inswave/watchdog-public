"""일 표(`work`)와 내장 실행기 — 팀 콘솔 P1(이슈 #1153), 개인 모드 바탕.

개인 모드에서는 콘솔과 실행기가 한 프로세스다. 그래서 일을 HTTP 로 주고받지 않고, `run` 이
**같은 프로세스에서 처리기를 직접 부르면서** 그 과정을 `work` 표에 적는다. 같은 표 모양을 팀 모드
(콘솔이 일을 쌓고 실행기가 가져가는 쪽)가 그대로 쓴다.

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

LOCAL_EXECUTOR = "local"

# 일 종류는 닫힌 목록이다(하위 설계 2 의 3.1). 목록 밖은 `refused`.
KINDS = (
    "launch", "resume", "stop", "chat", "code_mail", "diff", "command", "session",
    "oneshot", "repo_probe", "merge_local", "submit", "merge_prepare", "gate",
    "merge_land", "merge_after", "submit_after", "plugin_job",
)

# 머지 계열 일곱(하위 설계 4 의 7.1) — `priority` 는 모두 1, 발사와 같은 층이다(7.2).
MERGE_KINDS = ("merge_local", "submit", "merge_prepare", "gate", "merge_land", "merge_after", "submit_after")

# 0 대화·멈춤 · 1 발사·재개·머지 계열 · 2 유지관리.
PRIORITY = {k: 2 for k in KINDS}
PRIORITY.update({"chat": 0, "stop": 0, "code_mail": 0,
                 "launch": 1, "resume": 1, "session": 1})
PRIORITY.update({k: 1 for k in MERGE_KINDS})

# 개인 락(flock `merge-worker.<저장소>.lock`, 이슈 #1538) 아래서 도는 종류 — 부른 쪽이 그 저장소 락을 쥔 채 `orphan` 을
# 그 저장소로 부른다. 팀 모드 `lease` 는
# 한 실행기에 이 셋 가운데 `leased`·`started`·`uncertain` 인 일을 하나 넘게 두지 않는다(7.2).
PERSONAL_LOCK_KINDS = ("merge_local", "submit", "submit_after")
# 팀 락(실행기 flock `merge-team.lock`) — 한 머지 실행기에 이 셋 가운데 `leased`·`started` 인 일은 하나뿐(7.2). 큐에
# 미리 쌓지 않고 머지 실행기가 비었을 때 `lease` 가 `team_queue.next_team_work` 로 골라 그 자리에서 넣는다.
TEAM_LOCK_KINDS = ("merge_prepare", "merge_land", "merge_after")
# 게이트 자리를 쓰는 종류 — 한 실행기의 `leased`·`started` 합이 그 실행기의 `[gate] max_parallel`(hello 의
# `gate_max_parallel`, 기본 1)과 끌어오기의 `gate_free` 를 넘지 않는다. 발사 자리(`free`)는 쓰지 않는다(Y12).
GATE_SLOT_KINDS = ("gate", "merge_local")
GATE_MAX_PARALLEL_DEFAULT = 1
# 실행기가 락 flock 을 못 잡아 「끝나지 않음」(`done` + `{"not_done": …}`)을 보고한 일을 다시 내기까지(preflight F4).
NOT_DONE_RETRY_SEC = 60
# 풀 소진(`held`, 이슈 #1163) — 공용 실행기가 후보 계정이 없어 띄우지 못한 일을 다시 내주기까지.
HELD_RETRY_SEC = 300

LEASE_SEC = 60          # 임대 길이 — 개인 모드는 형식상 적는다
KEEP_DAYS = 14          # 끝난 일의 payload 를 비우는 기준(확정 결정 3)
DB_WAIT_SEC = 2         # 쓰기 락 대기 상한 — 발사를 이보다 오래 붙들지 않는다

_PRUNE_STATES = ("done", "failed", "refused", "cancelled")
_END_STATES = ("done", "failed", "refused")

_HANDLERS = {}
_RECORDS = {}
_UNCERTAIN = {}
_STARTED = {}

# 발사 자리를 차지하는 종류 — `lease` 가 `free` 를 넘겨 내주지 않는다(하위 설계 2 의 3.3).
LAUNCH_KINDS = ("launch", "resume", "session")
# 저장소의 `maint_executor`(없으면 공용 실행기)로 가고, 사람이 누르지 않았으면 클로드 행이 주인인 종류.
MAINT_KINDS = ("command", "session", "oneshot", "plugin_job")
# 이미 떠 있는 세션에 닿는 종류 — 누가 시켰든 그 이슈의 앞 세션을 띄운 실행기로 간다.
SESSION_KINDS = ("resume", "stop", "chat", "code_mail", "diff")

# 일이 생겼다는 신호 — 긴 끌어오기가 붙든 요청을 깨운다. 기다리는 쪽은 `with WAKE: WAKE.wait(t)`.
WAKE = threading.Condition()

# 이 스레드에서 지금 처리기가 도는 일 번호 — 처리기가 자기 행에 닿아야 할 때(확인 불가 정리) 쓴다.
_CURRENT_ID = contextvars.ContextVar("work_current_id", default=None)


class Refused(Exception):
    """처리기(또는 `run`)가 일을 거절한다. `run` 은 상태 `refused` 로 적고 다시 던진다."""


_KEEP = object()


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
    사전(`payload` 는 사전). 팀 머지 큐가 붙인다(`team_queue.on_uncertain`). `fn=None` 이면 뗀다."""
    if fn is None:
        _UNCERTAIN.pop(kind, None)
    else:
        _UNCERTAIN[kind] = fn


def register_started(kind, fn):
    """`fn(conn, row)` 은 그 종류의 일을 실행기가 처음 `started` 로 보고한 순간(`leased` → `started`) 콘솔 쪽에서 한 번
    도는 몫이다. `row` 는 전환 뒤 일 행 사전. 팀 모드 개인 큐가 붙인다(`merge_worker.on_local_started` — 요청을 그때
    running 으로). `fn=None` 이면 뗀다."""
    if fn is None:
        _STARTED.pop(kind, None)
    else:
        _STARTED[kind] = fn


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
    token = None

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
    부른다(제출 칸 고치기와 일 넣기를 한 트랜잭션으로 묶는 `team_queue`)."""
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


def requeue_later(conn, row, *, delay_sec=NOT_DONE_RETRY_SEC, commit=True):
    """「끝나지 않음」으로 돌아온 일(`row`, 일 행 사전)을 같은 실행기·종류·페이로드로 `not_before=지금+delay_sec` 를
    붙여 다시 넣는다 — 실패로 치지 않는다(preflight F4, 실행기가 락 flock 을 `LOCK_NB` 로 못 잡았다). 새 일 번호.
    팀 락 종류는 이것을 쓰지 않는다 — 기록 몫이 제출 단계만 되돌리고 다음 `lease` 가 다시 고른다(행이 둘 생기지 않게)."""
    return enqueue(conn, row["kind"], row.get("payload") or {}, executor_id=row["executor_id"],
                   issue_id=row.get("issue_id"), requested_by=row.get("requested_by") or "",
                   priority=row.get("priority"), not_before=_now(delay_sec), commit=commit)


def _count(conn, executor_id, kinds, states):
    (n,) = conn.execute(
        f"SELECT COUNT(*) FROM work WHERE executor_id=? AND kind IN ({','.join('?' * len(kinds))})"
        f" AND state IN ({','.join('?' * len(states))})", (executor_id, *kinds, *states)).fetchone()
    return n


def gate_max_parallel(conn, executor_id):
    """그 실행기가 hello 로 알린 `gate_max_parallel`(`executor.toml` 의 `[gate] max_parallel`). 모르면 1."""
    r = conn.execute("SELECT hello FROM executor WHERE id=?", (executor_id,)).fetchone()
    try:
        hello = json.loads((r[0] if r is not None else "") or "{}")
    except ValueError:
        hello = {}
    n = hello.get("gate_max_parallel") if isinstance(hello, dict) else None
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else GATE_MAX_PARALLEL_DEFAULT


def _team_cooling(conn, executor_id, at):
    """그 실행기의 마지막 팀 락 일이 「끝나지 않음」으로 `NOT_DONE_RETRY_SEC` 안에 끝났나 — 그러면 아직 새로 고르지
    않는다. 팀 락 일은 다시 넣는 행이 없으므로(F4) 이것이 그 종류의 `not_before` 다. 없으면 flock 을 쥔 다른 프로세스가
    놓을 때까지 끌어오기마다 고르고·거절당하기를 되풀이한다."""
    r = conn.execute(
        f"SELECT state, result, updated FROM work WHERE executor_id=? AND kind IN"
        f" ({','.join('?' * len(TEAM_LOCK_KINDS))}) ORDER BY id DESC LIMIT 1",
        (executor_id, *TEAM_LOCK_KINDS)).fetchone()
    if r is None or r[0] != "done" or (r[2] or "") <= _plus(at, -NOT_DONE_RETRY_SEC):
        return False
    try:
        result = json.loads(r[1] or "{}")
    except ValueError:
        return False
    return isinstance(result, dict) and bool(result.get("not_done"))


def _issue_team_work(conn, executor_id, at):
    """팀 모드에서 머지 실행기가 비었으면(팀 락 종류의 `queued`·`leased`·`started` 가 없다) 다음 팀 일 하나를 골라
    넣는다 — 부른 쪽(`lease`)의 트랜잭션 안에서, 순서는 `team_queue.next_team_work` → `enqueue(commit=False)` →
    `team_queue.note_issued`(T4a). 넣은 일 번호, 없으면 None. 사람이 시킨 일이 아니라 주인은 클로드 행(`owner_of`).
    고르다 예외가 나면 그 몫만 되돌리고(SAVEPOINT) stderr 한 줄 — 팀 큐 한 군데 탈이 그 실행기의 다른 일(발사·대화)
    내주기를 막지 않는다."""
    import config
    if not config.is_team() or executor_id == LOCAL_EXECUTOR:
        return None
    if _count(conn, executor_id, TEAM_LOCK_KINDS, ("queued", "leased", "started")) or \
            _team_cooling(conn, executor_id, at):
        return None
    import team_queue
    conn.execute("SAVEPOINT team_issue")
    try:
        picked = team_queue.next_team_work(conn, executor_id)
        wid = None
        if picked is not None:
            kind, payload = picked
            wid = enqueue(conn, kind, payload, executor_id=executor_id, requested_by=owner_of(conn, kind),
                          commit=False)
            team_queue.note_issued(conn, kind, payload, wid)
    except Exception as e:                                      # noqa: BLE001
        conn.execute("ROLLBACK TO team_issue")
        conn.execute("RELEASE team_issue")
        print(f"[work] 팀 일 고르기 실패({executor_id}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None
    conn.execute("RELEASE team_issue")
    return wid


def lease(conn, executor_id, *, free, gate_free=0, now=None, delayed_only=False):
    """그 실행기의 `queued` 이고 때가 된(`not_before <= now`) 일을 `priority, created` 순으로 골라
    `leased`·`lease_until=now+60` 으로 바꾸고 돌려준다. `delayed_only` 면 `not_before` 가 적힌 일만 — 내장 실행기의
    대기 일 고리(`run_queued`)용이다. 고르는 규칙(하위 설계 2 의 3.3, 하위 설계 4 의 7.2):

    - 발사 셋(`LAUNCH_KINDS`)은 `free` 개까지만.
    - 개인 락(`PERSONAL_LOCK_KINDS`): 그 실행기에 `leased`·`started`·`uncertain` 인 것이 있으면 내주지 않고, 없으면 하나만.
    - 팀 락(`TEAM_LOCK_KINDS`): `leased`·`started` 인 것이 있으면 내주지 않고, 없으면 하나만. 팀 모드에서 비었으면 먼저
      `_issue_team_work` 가 다음 팀 일을 골라 넣는다(같은 트랜잭션). 착지 확인 불가로 머지 실행기를 막는 것은
      `next_team_work` 몫이고, 확인 불가인 준비·머지 뒤 작업은 락을 쥐지 않는다(확인 불가 몫이 받는다).
    - 게이트 자리(`GATE_SLOT_KINDS`): `leased`·`started` 합이 `gate_max_parallel` 과 「도는 수 + `gate_free`」를 넘지
      않게. `gate_free` 를 안 주면 0 이라 게이트 자리 일은 나가지 않는다.

    머지 셋(개인 락·팀 락·게이트 자리)은 **팀 모드에서만** 건다 — 콘솔이 실행기에 내주는 규칙이다. 개인 모드의 `lease`
    (내장 실행기의 대기 일 고리 `run_queued`)는 지금처럼 발사 자리만 본다. 개인 큐의 배타는 실행기 flock 이 지키고,
    「끝나지 않음」으로 다시 넣은(`requeue_later`) `merge_local` 이 `gate_free` 없이도 때가 되면 나간다.

    한 트랜잭션(`BEGIN IMMEDIATE`)이라 두 끌어오기가 같은 일을 함께 집지 못한다. 한 번 내준 일은
    `queued` 가 아니므로 다시 나가지 않는다(at-most-once). 팀 일을 넣었으면 커밋 뒤에 `wake()`."""
    at = now or _now()
    until = _plus(at, LEASE_SEC)
    room = max(0, int(free))
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        import config
        team_mode = config.is_team()
        issued = None if delayed_only else _issue_team_work(conn, executor_id, at)
        rows = _dicts(
            conn, "SELECT * FROM work WHERE executor_id=? AND state='queued'"
            " AND (not_before IS NULL OR not_before='' OR not_before<=?)"
            + (" AND COALESCE(not_before,'')<>''" if delayed_only else "")
            + " ORDER BY priority, created, id", (executor_id, at))
        if team_mode:
            personal = _count(conn, executor_id, PERSONAL_LOCK_KINDS, ("leased", "started", "uncertain"))
            team = _count(conn, executor_id, TEAM_LOCK_KINDS, ("leased", "started"))
            gate_room = max(0, min(gate_max_parallel(conn, executor_id)
                                   - _count(conn, executor_id, GATE_SLOT_KINDS, ("leased", "started")),
                                   int(gate_free)))
        out = []
        for r in rows:
            k = r["kind"]
            if (k in LAUNCH_KINDS and room <= 0) or team_mode and (
                    (k in PERSONAL_LOCK_KINDS and personal) or (k in TEAM_LOCK_KINDS and team)
                    or (k in GATE_SLOT_KINDS and gate_room <= 0)):
                continue
            room -= k in LAUNCH_KINDS
            if team_mode:
                personal += k in PERSONAL_LOCK_KINDS
                team += k in TEAM_LOCK_KINDS
                gate_room -= k in GATE_SLOT_KINDS
            conn.execute("UPDATE work SET state='leased', lease_until=?, updated=? WHERE id=?",
                         (until, at, r["id"]))
            r.update(state="leased", lease_until=until, updated=at)
            out.append(_row_dict(r))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if issued is not None:
        wake()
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
        fn = _STARTED.get(row["kind"]) if row["state"] == "leased" else None
        if fn is not None:
            try:
                fn(conn, _get(conn, work_id))
            except Exception as e:                              # noqa: BLE001 — 전환은 이미 커밋됐다
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                print(f"[work] 시작 몫 실패({row['kind']} #{work_id}): {type(e).__name__}: {e}",
                      file=sys.stderr, flush=True)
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
    콘솔 프로세스의 스레드 하나라, 임대가 지난 행은 도는 처리기가 없는 행이다. `stop` 만 — 끝난 세션을 다시 멈추는 것은
    해가 없다(at-most-once 를 풀어도 되는 유일한 종류). `run` 의 장부 행(`not_before` 없음)은 건드리지 않는다."""
    cur = conn.execute(
        "UPDATE work SET state='queued', lease_until=NULL, updated=? WHERE executor_id=? AND kind='stop'"
        " AND state IN ('leased','started') AND COALESCE(not_before,'')<>'' AND lease_until<?",
        (now, LOCAL_EXECUTOR, now))
    conn.commit()
    if cur.rowcount:
        print(f"[work] 임대가 지난 늦춘 멈춤 {cur.rowcount}건을 다시 넣었다(콘솔 재기동)", file=sys.stderr, flush=True)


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


# ── 어느 실행기로, 누구의 일로(하위 설계 2 의 3.5·3.6) ─────────────────────────────

def _live_executor(conn, executor_id):
    """폐기되지 않은 실행기면 그 id, 아니면 빈 값."""
    if not executor_id:
        return ""
    r = conn.execute("SELECT id FROM executor WHERE id=? AND revoked_at=''", (executor_id,)).fetchone()
    return r[0] if r else ""


def _last_session_executor(conn, issue_id):
    """그 이슈의 앞 세션을 띄운 실행기 — 세션 행이 먼저, 아직 없으면(발사가 막 나갔다) 마지막 `launch` 일.

    팀 모드에서 `local` 은 「앞 실행기 없음」이다. 씨앗 행이라 살아 있지만 끌어가는 데몬이 없고, 지금
    `tracker.add_session` 은 팀 모드에서도 `local` 을 적는다 — 그 값을 따르면 이어지는 일이 아무도
    안 가져가는 대기열에 쌓인다."""
    import config
    skip = ("", LOCAL_EXECUTOR) if config.is_team() else ("",)
    ph = ",".join("?" * len(skip))
    r = conn.execute(f"SELECT executor_id FROM issue_session WHERE issue_id=? AND executor_id NOT IN ({ph})"
                     " ORDER BY id DESC LIMIT 1", (issue_id, *skip)).fetchone()
    if r is None:
        r = conn.execute(f"SELECT executor_id FROM work WHERE issue_id=? AND kind='launch'"
                         f" AND executor_id NOT IN ({ph}) ORDER BY id DESC LIMIT 1",
                         (issue_id, *skip)).fetchone()
    return _live_executor(conn, r[0]) if r else ""


def _public_executor(conn):
    """공용 실행기 — `unattended=1` 이고 폐기되지 않은 첫 행. 없으면 빈 값."""
    r = conn.execute("SELECT id FROM executor WHERE unattended=1 AND revoked_at=''"
                     " ORDER BY rowid LIMIT 1").fetchone()
    return r[0] if r else ""


def _maint_executor(conn, repo, issue_id):
    """저장소의 `maint_executor`, 없으면 공용 실행기(`unattended=1` 인 첫 행)."""
    import repos
    key = repo or repos.repo_key_for(conn, issue_id)
    r = conn.execute("SELECT maint_executor FROM repo WHERE key=?", (key,)).fetchone() if key else None
    return (_live_executor(conn, r[0]) if r else "") or _public_executor(conn)


def _merge_executor(conn, repo):
    """저장소의 `merge_executor`(폐기되지 않았으면), 없으면 공용 실행기 — `_maint_executor` 와 같은 꼴(하위 설계 4 의 3.3).
    `team_queue.merge_executor_of` 도 이것을 쓴다(내주는 쪽과 갈 곳이 갈리지 않게)."""
    r = conn.execute("SELECT merge_executor FROM repo WHERE key=?", (repo,)).fetchone() if repo else None
    return (_live_executor(conn, r[0]) if r else "") or _public_executor(conn)


def _merge_route(conn, kind, repo, submission, request, executor):
    """머지 계열 일곱의 갈 곳(하위 설계 4 의 7.1 「받는 실행기」). 못 찾으면 `LookupError`.

    - `merge_prepare`·`merge_land`·`merge_after` — 저장소의 머지 실행기(`_merge_executor`).
    - `gate`·`submit_after` — 그 제출(`submission`)의 제출자 실행기(`merge_submission.executor`).
    - `submit` — 개인 develop 을 제출할 실행기(`executor`, 제출 줄은 아직 없다).
    - `merge_local` — 그 요청(`request`)의 실행기(`merge_request.executor`)."""
    if kind in TEAM_LOCK_KINDS:
        eid = _merge_executor(conn, repo)
        if eid:
            return eid
        raise LookupError(f"머지 실행기도 공용 실행기도 없다: {kind} ({repo})")
    if kind in ("gate", "submit_after"):
        r = conn.execute("SELECT executor FROM merge_submission WHERE id=?", (submission,)).fetchone() \
            if submission is not None else None
        eid = _live_executor(conn, r[0]) if r else ""
    elif kind == "merge_local":
        r = conn.execute("SELECT executor FROM merge_request WHERE id=?", (request,)).fetchone() \
            if request is not None else None
        eid = _live_executor(conn, r[0]) if r else ""
    else:
        eid = _live_executor(conn, executor)
    if eid:
        return eid
    raise LookupError(f"갈 실행기가 없다: {kind} (제출 {submission}, 요청 {request}, 실행기 {executor!r})")


def _person(principal):
    """시킨 사람의 id — 사람이 없으면(자동 경로, 서비스 토큰) None. 서비스 토큰(`via="service"`)은 콘솔
    머신 상주 데몬의 몫이라 클로드 행을 달고 오지만 사람이 누른 일이 아니다(결정 1158.4 의 1)."""
    if principal is None or getattr(principal, "via", "") == "service":
        return None
    return getattr(principal, "user_id", None)


def _usable_by(conn, principal, kind, eid):
    """사람이 시킨 발사·재개(새 `claude` 프로세스를 띄우는 일)는 그 사람이 쓸 수 있는 실행기로만 간다.
    남의 실행기면 `PermissionError` — 실행기는 그 사람의 Claude 계정과 머신을 쓴다(상위 설계 5절).
    사람이 없는 일과 `stop`·`chat`·`code_mail`·`diff` 는 보지 않는다."""
    if kind in LAUNCH_KINDS and _person(principal) is not None:
        import people
        if not people.can_use_executor(principal, people.executor_get(conn, eid)):
            raise PermissionError(f"남의 실행기로는 {kind} 를 시킬 수 없다: {eid}"
                                  " — 앞 세션을 띄운 사람이나 그 실행기 주인이 해야 한다")
    return eid


def route(conn, kind, *, issue_id=None, principal=None, chosen="", repo="", submission=None, request=None,
          executor=""):
    """일이 갈 실행기 id(하위 설계 2 의 3.5). 머지 계열 일곱(`MERGE_KINDS`)은 아래 순서를 타지 않고 `_merge_route` 가
    정한다(`repo`·`submission`·`request`·`executor` 를 쓴다, 하위 설계 4 의 7.1). 그 밖의 순서:

    ① 화면에서 고른 실행기 `chosen` — `people.can_use_executor` 를 못 넘으면 `PermissionError`.
    ② 유지관리·배치·`oneshot`·`plugin_job`(`MAINT_KINDS`) — 저장소의 `maint_executor`, 없으면 공용 실행기.
       저장소는 `repo`, 비었으면 `repos.repo_key_for(issue_id)`.
    ③ 떠 있는 세션에 닿는 종류(`SESSION_KINDS`) — 그 이슈의 앞 세션을 띄운 실행기. 사람이 시킨 `resume` 은
       그 실행기를 그 사람이 쓸 수 있어야 한다(아니면 `PermissionError`).
    ④ 세션 토큰(`via == "session"`) — 그 세션의 실행기.
    ⑤ 사람이 없는 이어지는 일(자동 이어발사·`wait:*` 재개·이어달리기) — 그 이슈의 앞 세션을 띄운 실행기.
    ⑥ 사람 — 그 사람의 기본 실행기.
    아무 데도 못 가면 `LookupError` — 팀 모드 ⑥ 의 글은 빠진 것 하나를 말한다(`_no_default_why`). 팀 모드에서 `local` 은 앞 세션 실행기로 치지 않는다. 서비스 토큰은
    사람 없음으로 다룬다. ③~⑥ 에서 사람이 시킨 `launch`·`resume` 은 `_usable_by` 를 넘어야 한다
    (유지관리 갈래 ② 의 배치 `session` 은 사람이 눌러도 저장소의 유지관리 실행기로 간다)."""
    if kind in MERGE_KINDS:
        return _merge_route(conn, kind, repo, submission, request, executor)
    if chosen:
        import people
        if not people.can_use_executor(principal, people.executor_get(conn, chosen)):
            raise PermissionError(f"쓸 수 없는 실행기: {chosen}")
        return chosen
    if kind in MAINT_KINDS:
        eid = _maint_executor(conn, repo, issue_id)
        if eid:
            return eid
        raise LookupError("유지관리 실행기도 공용 실행기도 없다")
    if issue_id is not None and kind in SESSION_KINDS:
        eid = _last_session_executor(conn, issue_id)
        if eid:
            return _usable_by(conn, principal, kind, eid)
    if getattr(principal, "via", "") == "session":
        eid = _live_executor(conn, getattr(principal, "executor_id", ""))
        if eid:
            return _usable_by(conn, principal, kind, eid)
    uid = _person(principal)
    if uid is None and issue_id is not None:
        eid = _last_session_executor(conn, issue_id)
        if eid:
            return eid
    if uid is not None:
        r = conn.execute("SELECT default_executor FROM user WHERE id=?", (uid,)).fetchone()
        eid = _live_executor(conn, r[0]) if r else ""
        if eid:
            return _usable_by(conn, principal, kind, eid)
        import config
        if config.is_team():
            raise LookupError(_no_default_why(conn, uid, r[0] if r else ""))
    raise LookupError(f"갈 실행기가 없다: {kind} (이슈 {issue_id})")


def _no_default_why(conn, uid, default):
    """사람의 기본 실행기로 못 간 까닭 — 빠진 것 하나와 고칠 자리 `/setup`(이슈 #1267 T2). 팀 모드 몫이다."""
    import config
    setup = f"{config.OPS_SVC_BASE}/setup"
    (live,) = conn.execute("SELECT COUNT(*) FROM executor WHERE user_id=? AND revoked_at=''", (uid,)).fetchone()
    if default:
        fix = "다른 실행기를 기본으로 골라라" if live else "실행기 토큰을 새로 발급해 설치해라"
        return f"기본 실행기 {default} 가 폐기됐다 — {setup} 에서 {fix}"
    if not live:
        return f"내 실행기가 없다 — {setup} 에서 실행기 토큰을 발급해 내 머신에 실행기를 설치해라"
    return f"기본 실행기가 정해지지 않았다 — {setup} 에서 내 실행기 하나를 기본으로 골라라"


def executor_load(conn, executor_id):
    """(쓰는 자리, 상한) — 팀 모드 동시 상한(하위 설계 2 의 3.7). 쓰는 자리는 그 실행기의 `leased`·`started` 인 발사 일
    (`LAUNCH_KINDS`) 수와 맥박이 올린 그 실행기의 산 세션(`live` 가 false 가 아닌 — 상태 모름도 자리를 쓴다) 수의 합,
    상한은 그 실행기가 `hello` 로 알린 `max_sessions`(모르면 0 — 가득으로 친다)."""
    ph = ",".join("?" * len(LAUNCH_KINDS))
    (busy,) = conn.execute(f"SELECT COUNT(*) FROM work WHERE executor_id=? AND kind IN ({ph})"
                           " AND state IN ('leased','started')", (executor_id, *LAUNCH_KINDS)).fetchone()
    live = 0
    for (data,) in conn.execute("SELECT data FROM session_status WHERE executor_id=?", (executor_id,)):
        try:
            d = json.loads(data or "{}")
        except ValueError:
            d = {}
        if not (isinstance(d, dict) and d.get("live") is False):
            live += 1
    r = conn.execute("SELECT hello FROM executor WHERE id=?", (executor_id,)).fetchone()
    try:
        hello = json.loads((r[0] if r is not None else "") or "{}")
    except ValueError:
        hello = {}
    cap = hello.get("max_sessions") if isinstance(hello, dict) else None
    cap = cap if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0 else 0
    return busy + live, cap


def executor_full(conn, executor_id):
    """그 실행기에 빈 자리가 없나(`executor_load`) — 팀 모드 `wait:slot` 판정."""
    used, cap = executor_load(conn, executor_id)
    return used >= cap


def owner_of(conn, kind, *, issue_id=None, principal=None):
    """일의 `requested_by`(하위 설계 2 의 3.6) — 사람 id 글.

    사람이 시킨 일(세션 토큰이면 그 토큰을 받은 사람)은 그 사람. 사람이 없으면 배치 `session`·유지관리
    `command`·`oneshot`·`plugin_job` 은 클로드 행, 그 밖(자동 이어발사·`wait:*` 재개·이어달리기)은 그
    이슈의 마지막 `launch` 일의 `requested_by`, 그것도 없으면 클로드 행."""
    uid = _person(principal)
    if uid is not None:
        return str(uid)
    if kind not in MAINT_KINDS and issue_id is not None:
        r = conn.execute("SELECT requested_by FROM work WHERE issue_id=? AND kind='launch'"
                         " AND requested_by<>'' ORDER BY id DESC LIMIT 1", (issue_id,)).fetchone()
        if r:
            return r[0]
    import people
    r = people.claude_user(conn)
    return str(r["id"]) if r else ""
