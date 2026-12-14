"""팀 주기 작업 끝점(이슈 #20223 판 3) — 서버가 일정과 장부를 들고, 143 작업 실행기가 차례 된 작업을 돌린다.

서버는 여전히 아무것도 실행하지 않고 바깥으로 나가지 않는다. 차례 판정은 `server/tjobs_sched.py` 의 순수 함수다.

| 끝점 | 누가 | 하는 일 |
|---|---|---|
| `POST /teamjobs/register` | 기계 | 저장소가 선언한 작업 목록(빈 목록은 400) — 없는 작업은 만들고 처음 일정을 심는다. 있는 작업은 이름·유닛·시한·메모만 맞추고 일정은 건드리지 않는다(장부 소유). 빠진 작업은 끄고(`disabled_by='register'`), 그렇게 꺼졌던 작업이 다시 선언되면 켠다. 관리자가 끈 작업(`disabled_by='admin'`)은 등록이 켜지 않는다 |
| `POST /teamjobs/turn` | 기계 | 「내 차례?」 — 시한 넘긴 실행을 닫고, 놓친 슬롯을 적고, 차례인 작업(지금 돌리기 포함)을 선점해 돌려준다 |
| `POST /teamjobs/result` | 기계 | 실행 하나의 결과 — 이력 행을 닫고 작업의 끝난 결과를 바꾼다 |
| `POST /teamjobs/<id>/enabled`·`/schedule`·`/run-now` | 관리자 | 켜고 끄기·일정 통째 바꾸기·지금 돌리기(다음 차례에 뜬다) |
| `GET /teamjobs`·`/teamjobs/<id>/runs` | 사람 누구나 | 작업 목록(일정·마지막 결과·연락 없는 차례 `overdue_slot`)·최근 이력 |

- **주체.** 실행기 끝점은 기계 토큰만, 나머지는 사람 토큰만(`api.endpoint(who=)`). 관리자 판정은 `people_srv.can_admin` —
  관리자가 없는 서버는 켜진 사람 모두다. **기계 토큰은 저장소 하나에 묶인다**(`conntoken` — 원칙 ③) — 등록·차례의 `repo` 나
  결과를 보낸 실행의 작업 저장소가 토큰의 저장소와 다르면 403 `repo_mismatch` 다. 실행기는 차례 응답의 `unit` 을 믿지 않고
  자기 `jobs.toml` 과 맞춰 본다(판 4 계약).
- **쓰기 한 번.** 쓰기는 모두 `op_id` 멱등이다(`api._seen`·`_record`). 실행 이력·선점·도는 중은 일지에 싣지 않으므로 일지 행이
  없는 쓰기도 남아야 해서 `api.run_write`(일지 행이 없으면 되돌린다)를 쓰지 않고 `_write` 를 쓴다.
- **일지.** `tjob` 개체 행은 작업 만들기·이름/유닛/시한 바뀜·켜짐·일정·**끝난 결과가 실제로 바뀔 때만** 하나다. `op` 는 늘
  `upsert` 이고 `fields` 가 바뀐 칸이다 — 끝난 결과가 바뀐 행만 `fields` 에 `last_result` 가 든다. `data` 는 `tjob_row`
  (`prev_result` 는 바로 앞 끝난 결과). 같은 결과가 되풀이되면 `last_at` 만 고치고 일지에 싣지 않는다(update 가 10분마다 돈다).
- **놓침과 시한.** 차례 요청 때 유예를 넘긴 미선점 슬롯은 돌리지 않고 「놓침」 이력 한 행을 남긴다. 그 놓침이 끝난 결과를 바꾸면
  일지 행의 `missed_slot` 에 끊김의 첫 차례(그 순간의 `overdue_slot`)를 실어, 콘솔이 목록에서 먼저 본 연락 없는 차례 알림과 같은
  키로 한 번만 알린다. 작업이 **도는 중**에 유예를 넘긴 슬롯은 이력에만 남기고 끝난 결과는 건드리지 않는다(ok↔missed 로
  뒤집히지 않게). 실행기가 결과를 못 보낸
  실행은 시한(`timeout_s`)에 `STALE_MARGIN_S` 를 더해 지나면 서버가 「시한 넘김」(timeout)으로 닫는다 — 안 그러면 그 작업은
  영영 도는 중으로 남아 다시 차례가 오지 않는다."""
import datetime as _dt
import hashlib
import json
import re

from server import api, db, journal, people_srv
from server import tjobs_sched as ts
from server.app import ApiError, json_response

VIA = "machine"                    # 기계 주체가 쓴 일지 행의 `via`
ADMIN_VIA = "direct"
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9@._:-]{1,120}\.service$")
NAME_MAX = 80
NOTE_MAX = 200
TIMEOUT_MAX = 24 * 3600
JOBS_MAX = 100
SCHEDS_MAX = 20
TAIL_MAX = 4096                    # 출력 꼬리 바이트 상한 — 끝쪽을 남긴다
STALE_MARGIN_S = 300
RUNS_LIMIT_DEFAULT = 20
RUNS_LIMIT_MAX = 200
RUNNER_RESULTS = ("ok", "fail", "timeout")
BUSY_TAIL = "앞 실행이 도는 중이라 이 차례는 건너뛰었다(이력만 — 끝난 결과는 그대로)"
FINISHED = ("ok", "fail", "missed", "timeout")

SCHED_COLS = journal.TJOB_SCHED_COLS
LIVE_COLS = ("running_since", "run_now_at", "overdue_slot")    # 목록·손잡이 응답에만 — 일지에 싣지 않는 지금 상태
RUN_COLS = ("id", "job_id", "slot", "kind", "started_at", "ended_at", "result", "exit_code", "tail")


def _clock():
    """지금(초 단위). 시험이 갈아 끼운다."""
    return _dt.datetime.now().replace(microsecond=0)


def _stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S")


# ── 행의 꼴 ───────────────────────────────────────────────────────────

def _scheds(conn, job_id):
    return [dict(r) for r in conn.execute(
        "SELECT id, dow, at, every_min, enabled, last_slot FROM tjob_sched WHERE job_id=? ORDER BY id", (job_id,))]


tjob_row = journal.tjob_row


def job_item(conn, job_id, now=None):
    """목록·손잡이 응답의 작업 하나 — `tjob_row` 에 지금 상태(도는 중·지금 돌리기 요청·연락 없는 차례)를 더한다.
    `overdue_slot` 은 유예를 넘겼는데 아무도 선점하지 않은 가장 늦은 슬롯(`ts.overdue_slot`) — 실행기가 안 왔다는 뜻이다."""
    out = tjob_row(conn, job_id)
    if out is None:
        return None
    r = conn.execute("SELECT enabled, running_since, run_now_at FROM tjob WHERE id=?", (job_id,)).fetchone()
    out.update({"running_since": r["running_since"], "run_now_at": r["run_now_at"],
                "overdue_slot": ts.overdue_slot(dict(r), _scheds(conn, job_id), now or _clock())})
    return out


def run_row(conn, run_id):
    r = conn.execute("SELECT * FROM tjob_run WHERE id=?", (run_id,)).fetchone()
    return {c: r[c] for c in RUN_COLS} if r is not None else None


def _journal(j, conn, job_id, fields):
    j.add("tjob", "upsert", job_id, fields=list(fields), data=lambda: tjob_row(conn, job_id))


# ── 쓰기 한 번 ────────────────────────────────────────────────────────

def _write(ctx, op_id, raw, work):
    """`op_id` 멱등 쓰기 — `api.run_write` 와 같은 차례(같은 쓰기 기록 → 쓰기 → 응답 기록)이되 일지 행이 없어도 커밋한다.
    `work(j, now)` 는 `(코드, 사전)` 을 낸다."""
    conn, who = ctx.conn, ctx.who
    route = f"{ctx.req.method} {ctx.req.path}"
    sha = hashlib.sha256(raw).hexdigest()
    via = VIA if who.kind == "machine" else ADMIN_VIA
    with db.tx(conn):
        hit = api._seen(conn, who, op_id, route, sha)
        if hit is not None:
            return hit
        conn.execute("DELETE FROM op_seen WHERE at < ?", (api._cutoff(),))
        j = journal.Journal(conn, user_id=who.user_id, login=who.login, via=via)
        code, obj = work(j, _clock())
        out = {**obj, "epoch": db.epoch(conn), "seq": j.last}
        api._record(conn, who, op_id, route, sha, code, out)
    return json_response(code, out)


def _finish(conn, j, job_id, result, now, missed_slot=""):
    """작업의 끝난 결과를 `result` 로 — 실제로 바뀌면 앞 결과를 `prev_result` 로 밀고 일지 한 행, 같으면 `last_at` 만.
    놓침이면 `missed_slot`(끊김의 첫 차례)을 함께 적는다 — 일지 행이 그 값을 싣고 콘솔 놓침 알림 키가 된다."""
    cur = conn.execute("SELECT last_result FROM tjob WHERE id=?", (job_id,)).fetchone()["last_result"]
    if result == "missed":
        conn.execute("UPDATE tjob SET missed_slot=? WHERE id=?", (missed_slot, job_id))
    if cur == result:
        conn.execute("UPDATE tjob SET last_at=? WHERE id=?", (_stamp(now), job_id))
        return
    conn.execute("UPDATE tjob SET prev_result=?, last_result=?, last_at=?, updated_at=? WHERE id=?",
                 (cur, result, _stamp(now), _stamp(now), job_id))
    _journal(j, conn, job_id, ("last_result", "prev_result", "last_at") + (("missed_slot",) if result == "missed" else ()))


def _set_scheds(conn, job_id, scheds, now, *, from_next=False):
    """일정을 통째 바꾼다. 같은 꼴(요일·시각·간격)의 옛 일정이 있으면 그 `last_slot` 을 잇고(같은 슬롯을 두 번 돌리지 않게),
    새 꼴이면 유예를 넘긴 지난 슬롯을 선점한 것으로 둔다(`ts.settle` — 저장소가 처음 심는 일정은 유예 안이면 곧 돈다).
    `from_next` 면(관리자가 바꾼 일정) 지금 앞의 가장 늦은 슬롯을 유예와 상관없이 선점해 바꾼 뒤의 다음 차례부터 돈다(`ts.start_slot`)."""
    old = {(s["dow"], s["at"], s["every_min"]): s["last_slot"] for s in _scheds(conn, job_id)}
    conn.execute("DELETE FROM tjob_sched WHERE job_id=?", (job_id,))
    for s in scheds:
        key = (s["dow"], s["at"], s["every_min"])
        if key in old:
            last = old[key]
        elif from_next:
            last = ts.start_slot(s, now)
        else:
            last = ts.settle({**s, "last_slot": None}, now)
        conn.execute("INSERT INTO tjob_sched(job_id, dow, at, every_min, enabled, last_slot) VALUES (?,?,?,?,?,?)",
                     (job_id, s["dow"], s["at"], s["every_min"], s["enabled"], last))


def _settle_all(conn, job_id, now):
    for s in _scheds(conn, job_id):
        conn.execute("UPDATE tjob_sched SET last_slot=? WHERE id=?", (ts.settle(s, now), s["id"]))


# ── 칸 검사 ───────────────────────────────────────────────────────────

def _schedules_of(value, key="schedules"):
    if not isinstance(value, list) or len(value) > SCHEDS_MAX:
        raise api.bad_request(f"{key} 는 일정 {SCHEDS_MAX}개까지의 목록이다", [key])
    try:
        return [ts.clean_sched(s) for s in value]
    except ValueError as e:
        raise api.bad_request(str(e), [key]) from None


def _job_of(value, i):
    where = f"jobs[{i}]"
    if not isinstance(value, dict):
        raise api.bad_request(f"{where} 는 객체다", ["jobs"])
    need = {"key", "name", "unit", "timeout_s", "schedules"}
    if not need <= set(value) <= need | {"note"}:
        raise api.bad_request(f"{where} 는 key·name·unit·timeout_s·schedules(와 note)를 갖는다", ["jobs"])
    note = value.get("note", "")
    note = " ".join(note.split()) if isinstance(note, str) else None
    if note is None or len(note) > NOTE_MAX:
        raise api.bad_request(f"{where}.note 는 {NOTE_MAX}자까지의 글이다", ["jobs"])
    key, name, unit, timeout = value["key"], value["name"], value["unit"], value["timeout_s"]
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise api.bad_request(f"{where}.key 는 소문자·숫자·._- 로 1~64자다", ["jobs"])
    name = " ".join(name.split()) if isinstance(name, str) else ""
    if not name or len(name) > NAME_MAX:
        raise api.bad_request(f"{where}.name 은 1~{NAME_MAX}자다", ["jobs"])
    if not isinstance(unit, str) or not UNIT_RE.match(unit):
        raise api.bad_request(f"{where}.unit 은 systemd 서비스 유닛 이름(.service)이다", ["jobs"])
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 0 < timeout <= TIMEOUT_MAX:
        raise api.bad_request(f"{where}.timeout_s 는 1~{TIMEOUT_MAX} 초다", ["jobs"])
    return {"key": key, "name": name, "unit": unit, "timeout_s": timeout, "note": note,
            "schedules": _schedules_of(value["schedules"], "jobs")}


def _own_repo(ctx, repo):
    """기계 토큰이 묶인 저장소가 `repo` 가 아니면 403 `repo_mismatch` — 저장소 칸이 빈 옛 토큰은 어느 저장소도 못 쓴다."""
    if not ctx.who.repo or ctx.who.repo != repo:
        raise ApiError(403, "repo_mismatch", "이 기계 토큰은 다른 저장소의 것이다 — 기계 토큰은 발급 때 정한 저장소 하나만 쓴다")


def _repo_of(ctx, value):
    if not isinstance(value, str) or not value:
        raise api.bad_request("repo 는 저장소 키다", ["repo"])
    _own_repo(ctx, value)
    if ctx.conn.execute("SELECT 1 FROM repo WHERE key=?", (value,)).fetchone() is None:
        raise api.not_found("저장소")
    return value


def _job_or_404(conn, job_id):
    r = conn.execute("SELECT * FROM tjob WHERE id=?", (job_id,)).fetchone()
    if r is None:
        raise api.not_found("팀 작업")
    return r


def _admin(ctx):
    if not people_srv.can_admin(ctx.conn, ctx.who.user_id):
        raise ApiError(403, "admin_only", "팀 서버 관리자만 팀 작업을 켜고 끄고 일정을 고치고 지금 돌린다")


# ── 실행기(기계) ──────────────────────────────────────────────────────

def register(ctx):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "repo", "jobs"}, ("op_id", "repo", "jobs"))
    op_id = api.op_id_of(body["op_id"])
    repo = _repo_of(ctx, body["repo"])
    if not isinstance(body["jobs"], list) or not 0 < len(body["jobs"]) <= JOBS_MAX:
        # 빈 목록은 거절한다 — 받으면 그 저장소의 작업이 모두 꺼진다(선언 파일을 못 읽은 실행기가 보낼 수 있는 꼴이다)
        raise api.bad_request(f"jobs 는 작업 1~{JOBS_MAX}개의 목록이다", ["jobs"])
    jobs = [_job_of(v, i) for i, v in enumerate(body["jobs"])]
    if len({x["key"] for x in jobs}) != len(jobs):
        raise api.bad_request("jobs 에 같은 key 가 둘 있다", ["jobs"])

    def work(j, now):
        created, updated, disabled, enabled = [], [], [], []
        have = {r["job_key"]: r for r in conn.execute("SELECT * FROM tjob WHERE repo_key=?", (repo,))}
        for x in jobs:
            r = have.get(x["key"])
            if r is None:
                jid = conn.execute(
                    "INSERT INTO tjob(repo_key, job_key, name, unit, timeout_s, note, enabled, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,1,?,?)",
                    (repo, x["key"], x["name"], x["unit"], x["timeout_s"], x["note"], _stamp(now),
                     _stamp(now))).lastrowid
                _set_scheds(conn, jid, x["schedules"], now)
                _journal(j, conn, jid, ("repo", "key", "name", "unit", "timeout_s", "note", "enabled", "schedules"))
                created.append(x["key"])
                continue
            changed = [c for c in ("name", "unit", "timeout_s", "note") if r[c] != x[c]]
            if changed:
                conn.execute("UPDATE tjob SET name=?, unit=?, timeout_s=?, note=?, updated_at=? WHERE id=?",
                             (x["name"], x["unit"], x["timeout_s"], x["note"], _stamp(now), r["id"]))
                updated.append(x["key"])
            if not r["enabled"] and r["disabled_by"] == "register":
                # 선언에서 빠져 꺼졌던 작업이 돌아왔다 — 켜되 꺼진 동안의 지난 슬롯은 놓침으로 남기지 않는다(관리자 켜기와 같다)
                _settle_all(conn, r["id"], now)
                conn.execute("UPDATE tjob SET enabled=1, disabled_by='', updated_at=? WHERE id=?", (_stamp(now), r["id"]))
                changed.append("enabled")
                enabled.append(x["key"])
            if changed:
                _journal(j, conn, r["id"], changed)
        listed = {x["key"] for x in jobs}
        for key, r in sorted(have.items()):
            if key not in listed and r["enabled"]:
                conn.execute("UPDATE tjob SET enabled=0, disabled_by='register', run_now_at='', updated_at=? WHERE id=?",
                             (_stamp(now), r["id"]))
                _journal(j, conn, r["id"], ("enabled",))
                disabled.append(key)
        return 200, {"repo": repo, "created": created, "updated": updated, "disabled": disabled, "enabled": enabled}
    return _write(ctx, op_id, raw, work)


def _close_stale(conn, j, job, now):
    """시한에 말미를 더해 넘긴 도는 중 실행을 「시한 넘김」으로 닫는다 → 닫았으면 True."""
    if not job["running_since"]:
        return False
    cut = _stamp(now - _dt.timedelta(seconds=job["timeout_s"] + STALE_MARGIN_S))
    if job["running_since"] > cut:
        return False
    conn.execute("UPDATE tjob_run SET result='timeout', ended_at=? WHERE job_id=? AND result='running'",
                 (_stamp(now), job["id"]))
    conn.execute("UPDATE tjob SET running_since='' WHERE id=?", (job["id"],))
    _finish(conn, j, job["id"], "timeout", now)
    return True


def _claim_slot(conn, sched, slot):
    """일정의 슬롯 선점(compare-and-swap) — `tracker.batch_sched_claim` 과 같은 꼴. 이겼으면 True."""
    cur = conn.execute("UPDATE tjob_sched SET last_slot=? WHERE id=? AND last_slot IS ?",
                       (slot, sched["id"], sched["last_slot"]))
    return cur.rowcount == 1


def turn(ctx):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "repo"}, ("op_id", "repo"))
    op_id = api.op_id_of(body["op_id"])
    repo = _repo_of(ctx, body["repo"])

    def work(j, now):
        runs = []
        for job in list(conn.execute("SELECT * FROM tjob WHERE repo_key=? ORDER BY id", (repo,))):
            job = dict(job)
            if _close_stale(conn, j, job, now):
                job["running_since"] = ""
            if not job["enabled"]:
                continue
            due = []
            scheds = _scheds(conn, job["id"])
            outage = ts.overdue_slot(job, scheds, now)        # 끊김의 첫 차례 — 놓침 일지 행이 싣는다(목록의 값과 같다)
            for s in scheds:
                m = ts.missed(job, s, now)
                if m is not None and _claim_slot(conn, s, m):
                    busy = bool(job["running_since"])
                    conn.execute("INSERT INTO tjob_run(job_id, slot, kind, started_at, ended_at, result, tail)"
                                 " VALUES (?,?,'sched',?,?,'missed',?)",
                                 (job["id"], m, _stamp(now), _stamp(now), BUSY_TAIL if busy else ""))
                    if not busy:                              # 도는 동안 지난 슬롯은 이력에만 — 끝난 결과를 뒤집지 않는다
                        _finish(conn, j, job["id"], "missed", now, outage or m)
                    continue
                d = ts.due(job, s, now) if not job["running_since"] else None
                if d is not None and _claim_slot(conn, s, d):
                    due.append(d)
            now_hit = False
            if not job["running_since"] and job["run_now_at"]:
                now_hit = conn.execute("UPDATE tjob SET run_now_at='' WHERE id=? AND run_now_at=?",
                                       (job["id"], job["run_now_at"])).rowcount == 1
            if not due and not now_hit:
                continue
            kind, slot = ("sched", max(due)) if due else ("now", "")
            if conn.execute("UPDATE tjob SET running_since=? WHERE id=? AND running_since=''",
                            (_stamp(now), job["id"])).rowcount != 1:
                continue
            rid = conn.execute("INSERT INTO tjob_run(job_id, slot, kind, started_at, result) VALUES (?,?,?,?,'running')",
                               (job["id"], slot, kind, _stamp(now))).lastrowid
            runs.append({"run_id": rid, "job_key": job["job_key"], "unit": job["unit"], "timeout_s": job["timeout_s"]})
        return 200, {"runs": runs}
    return _write(ctx, op_id, raw, work)


def _tail_of(value):
    if not isinstance(value, str):
        raise api.bad_request("tail 은 글이다", ["tail"])
    data = value.encode("utf-8")
    return data[-TAIL_MAX:].decode("utf-8", "ignore") if len(data) > TAIL_MAX else value


def result(ctx):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "run_id", "result", "exit_code", "tail"}, ("op_id", "run_id", "result"))
    op_id = api.op_id_of(body["op_id"])
    run_id = api.int_of(body["run_id"], "run_id")
    res = body["result"]
    if res not in RUNNER_RESULTS:
        raise api.bad_request(f"result 는 {'·'.join(RUNNER_RESULTS)} 가운데 하나다", ["result"])
    code = body.get("exit_code")
    if code is not None and (isinstance(code, bool) or not isinstance(code, int) or not -2**31 <= code < 2**31):
        raise api.bad_request("exit_code 는 정수거나 null 이다", ["exit_code"])
    tail = _tail_of(body.get("tail", ""))

    def work(j, now):
        r = conn.execute("SELECT * FROM tjob_run WHERE id=?", (run_id,)).fetchone()
        if r is None:
            raise api.not_found("실행")
        _own_repo(ctx, conn.execute("SELECT repo_key FROM tjob WHERE id=?", (r["job_id"],)).fetchone()["repo_key"])
        if r["result"] != "running":
            raise ApiError(409, "run_closed", "이미 닫힌 실행이다", result=r["result"])
        conn.execute("UPDATE tjob_run SET result=?, ended_at=?, exit_code=?, tail=? WHERE id=?",
                     (res, _stamp(now), code, tail, run_id))
        conn.execute("UPDATE tjob SET running_since='' WHERE id=?", (r["job_id"],))
        _finish(conn, j, r["job_id"], res, now)
        return 200, {"run": run_row(conn, run_id)}
    return _write(ctx, op_id, raw, work)


# ── 손잡이(관리자) ────────────────────────────────────────────────────

def set_enabled(ctx, job_id):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "enabled"}, ("op_id", "enabled"))
    op_id = api.op_id_of(body["op_id"])
    want = body["enabled"]
    if isinstance(want, bool) or not isinstance(want, int) or want not in (0, 1):
        raise api.bad_request("enabled 는 0 이나 1 이다", ["enabled"])
    _admin(ctx)
    _job_or_404(conn, job_id)

    def work(j, now):
        if _job_or_404(conn, job_id)["enabled"] != want:
            if want:
                _settle_all(conn, job_id, now)
            conn.execute("UPDATE tjob SET enabled=?, run_now_at=CASE WHEN ?=0 THEN '' ELSE run_now_at END, updated_at=?"
                         " WHERE id=?", (want, want, _stamp(now), job_id))
            _journal(j, conn, job_id, ("enabled",))
        # 끈 주체는 관리자로 — 등록에서 빠져 꺼졌던 작업이라도 관리자가 끄면 다시 선언돼도 켜지지 않는다. 켜면 지운다
        conn.execute("UPDATE tjob SET disabled_by=? WHERE id=?", ("" if want else "admin", job_id))
        return 200, {"job": job_item(conn, job_id, now)}
    return _write(ctx, op_id, raw, work)


def set_schedule(ctx, job_id):
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "schedules"}, ("op_id", "schedules"))
    op_id = api.op_id_of(body["op_id"])
    scheds = _schedules_of(body["schedules"])
    _admin(ctx)
    _job_or_404(conn, job_id)

    def work(j, now):
        before = [{c: s[c] for c in SCHED_COLS if c != "id"} for s in _scheds(conn, job_id)]
        if before != scheds:
            _set_scheds(conn, job_id, scheds, now, from_next=True)
            conn.execute("UPDATE tjob SET updated_at=? WHERE id=?", (_stamp(now), job_id))
            _journal(j, conn, job_id, ("schedules",))
        return 200, {"job": job_item(conn, job_id, now)}
    return _write(ctx, op_id, raw, work)


def run_now(ctx, job_id):
    conn = ctx.conn
    raw, body = ctx.json({"op_id"}, ("op_id",))
    op_id = api.op_id_of(body["op_id"])
    _admin(ctx)
    _job_or_404(conn, job_id)

    def work(j, now):
        if not _job_or_404(conn, job_id)["enabled"]:
            raise ApiError(409, "job_disabled", "꺼진 작업은 지금 돌리지 않는다 — 먼저 켠다")
        conn.execute("UPDATE tjob SET run_now_at=? WHERE id=? AND run_now_at=''", (_stamp(now), job_id))
        return 200, {"job": job_item(conn, job_id, now)}
    return _write(ctx, op_id, raw, work)


# ── 읽기(사람 누구나) ─────────────────────────────────────────────────

def get_jobs(ctx):
    now = _clock()
    ids = [r[0] for r in ctx.conn.execute("SELECT id FROM tjob ORDER BY repo_key, job_key")]
    return api.ok(200, {"jobs": [job_item(ctx.conn, i, now) for i in ids]}, ctx.conn)


def get_runs(ctx, job_id):
    conn = ctx.conn
    raw = ctx.req.arg("limit", None)
    limit = RUNS_LIMIT_DEFAULT
    if raw is not None:
        if not raw.isdecimal() or not 1 <= int(raw) <= RUNS_LIMIT_MAX:
            raise api.bad_request(f"limit 은 1~{RUNS_LIMIT_MAX} 다", ["limit"])
        limit = int(raw)
    _job_or_404(conn, job_id)
    ids = [r[0] for r in conn.execute("SELECT id FROM tjob_run WHERE job_id=? ORDER BY id DESC LIMIT ?",
                                      (job_id, limit))]
    return api.ok(200, {"runs": [run_row(conn, i) for i in ids]}, conn)


ROUTES = [
    ("GET", r"/teamjobs/(\d+)/runs", get_runs),
    ("POST", r"/teamjobs/(\d+)/enabled", set_enabled),
    ("POST", r"/teamjobs/(\d+)/schedule", set_schedule),
    ("POST", r"/teamjobs/(\d+)/run-now", run_now),
]
