"""팀 작업 — 콘솔 쪽 사본·읽기·손잡이(이슈 #20223 판 3, 계획 Task 4·5).

팀 서버가 일정과 장부를 들고 143 작업 실행기가 돌린다. 이 콘솔은 **돌리지 않는다** — 서버 `tjob` 일지 행을 `team_tjob` 에 사본으로 두고
(받기 `teamapply.apply_tjob`), 배치 tick 에 목록을 한 번 읽어 지금 상태 셋(도는 중·지금 돌리기 요청·연락 없는 차례)과 내 역할을
채운다(`refresh`). 손잡이(켜고 끄기·일정·지금 돌리기)는 관리자만이고 서버가 판정한다 — 이 모듈은 요청을 보내고 답을 사본에 반영할 뿐이다.

| 쓰는 곳 | 함수 |
|---|---|
| 그리기(Task 6) | `rows(conn)`·`state(row)`·`my_role(conn)`·`jobs_api(conn)`·`STATE_*` |
| 받기 | `result_notice`·`schedules_json` (`teamapply.apply_tjob` 이 부른다) |
| 배치 tick | `tick()` → `refresh(conn)` |
| `team-sync` 스레드 | `refresh_live(conn)` — 도는 중·대기 작업이 있을 때만 1분에 한 번 목록 다시 읽기(이슈 #20427) |
| 콘솔 라우트 | `handle(job_id, action, form)`(POST `/batch/team/<id>/toggle|run|schedule`)·`handle_runs(job_id, q)`(GET `.../runs`) |

알림 둘 — ① 끝난 결과가 나쁜 무리(실패·시한 넘김·놓침)로 들어갔을 때 — 앞 끝난 결과가 나쁜 무리가 아닐 때만(나쁜 → 나쁜 은 알리지
않는다), 일지 `fields` 에 `last_result` 가 든 행만, 켜진 작업만, 첫 따라잡기는 알리지 않는다. ② 연락 없는 차례(`overdue_slot`)가 새로
나타났을 때(결정서 P13) — 콘솔의 첫 목록 읽기는 알리지 않는다. **놓침 하나는 알림 하나다** — ②와, 나중에 차례 요청이 같은 끊김을
놓침으로 적은 일지 행의 ①은 둘 다 끊김의 첫 차례로 키를 짓는다(`tjob_missed:<id>:<차례>`, 서버가 일지에 `missed_slot` 으로 싣는다).
실패·시한 넘김은 끝난 때로 키를 지어 다른 실패는 따로 알린다. 알림 주소는 `/batch#place-<저장소 키>`."""
import json
import sqlite3
import sys
import uuid

BAD = ("fail", "timeout", "missed")
STATE_FAIL, STATE_MISSED, STATE_RUNNING, STATE_QUEUED, STATE_ON, STATE_OFF = "fail", "missed", "running", "queued", "on", "off"
STATES = (STATE_FAIL, STATE_MISSED, STATE_RUNNING, STATE_QUEUED, STATE_ON, STATE_OFF)

ROLE_KEY = "team.srv.my_role"        # `admin`·`member` — 모르면 빈 값(/batch 그리기는 서버를 부르지 않고 이 값만 읽는다)
API_KEY = "team.jobs_api"            # `ok`(목록을 받았다)·`old`(서버가 이 기능을 모른다 — 404) — 모르면 빈 값
NOT_ADMIN_MSG = "팀 서버 관리자만 팀 작업을 켜고 끄고 일정을 고치고 지금 돌린다"
OLD_MSG = "팀 서버가 이 기능을 모른다(옛 판)"
RESULT_WORD = {"fail": "실패", "timeout": "시한 넘김", "missed": "놓침"}
SYNC_COLS = ("repo_key", "job_key", "name", "unit", "timeout_s", "note", "enabled", "last_result", "last_at", "prev_result",
             "schedules", "created_at", "updated_at")           # 일지가 싣는 칸
LIVE_COLS = ("running_since", "run_now_at", "overdue_slot")      # 목록 읽기가 채우는 지금 상태
ACTIONS = ("toggle", "run", "schedule")
OPS_TIMEOUT = 8                                                  # tick 이 서버를 기다리는 상한(초)
LIVE_EVERY = 60          # 도는 중·대기 작업이 사본에 있는 동안 목록을 다시 읽는 간격(초, 이슈 #20427) — 서버를 부르는 빈도의 상한이라 코드 상수
LIVE_AT_KEY = "team.jobs_live_at"                                # 그 다시 읽기를 마지막으로 한 때


# ── 순수 판정 ─────────────────────────────────────────────────────────

def state(row):
    """작업 한 행의 상태 하나(결정서 P3) — 꺼짐 > 도는 중 > 놓침(연락 없는 차례·끝난 결과 놓침) > 지금 실행 대기 > 실패 > 켜짐.
    꺼진 작업은 지난 결과가 실패여도 꺼짐이다(사람이 끈 것을 붉게 두지 않는다). 시한 넘김은 실패로 센다."""
    if not row.get("enabled"):
        return STATE_OFF
    if row.get("running_since"):
        return STATE_RUNNING
    if row.get("overdue_slot") or row.get("last_result") == "missed":
        return STATE_MISSED
    if row.get("run_now_at"):
        return STATE_QUEUED
    if row.get("last_result") in ("fail", "timeout"):
        return STATE_FAIL
    return STATE_ON


def schedules_json(value):
    """서버 일정 목록 → 사본 칸의 JSON 글(칸 순서 고정)."""
    out = [{k: s.get(k) for k in ("id", "dow", "at", "every_min", "enabled")} for s in (value or []) if isinstance(s, dict)]
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def _job_url(repo_key):
    import config
    return f"{config.OPS_SVC_BASE}/batch#place-{repo_key}"


def missed_key(job_id, slot):
    """놓침 알림의 중복 키 — 연락 없는 차례(`overdue_notice`)와 일지의 놓침(`result_notice`)이 같은 끊김이면 같은 값이다."""
    return f"tjob_missed:{job_id}:{slot}"


def result_notice(data, fields):
    """일지 `tjob` 행 하나가 낼 실패 알림 → `(제목, 본문, 주소, 중복 키)` 또는 None.

    끝난 결과가 바뀐 행(`fields` 에 `last_result`)만 보고, 켜진 작업이고, 새 결과가 나쁜 무리(`BAD`)이고, 앞 끝난 결과(`prev_result`)가
    나쁜 무리가 아닐 때만이다 — 서버는 끝난 결과가 실제로 바뀐 행만 싣으므로 실패↔시한 넘김↔놓침 사이의 바뀜도 행이 되는데, 그건 같은
    고장이 이어지는 것이라 알리지 않는다. 켜기·일정·이름 같은 다른 바뀜 행도 `prev_result` 를 싣지만 `fields` 로 걸러 되풀이 알림을 막는다.
    놓침의 키는 `missed_key(id, missed_slot)` 이라 목록에서 먼저 알린 연락 없는 차례와 한 번으로 합쳐진다(옛 서버는 `missed_slot` 이
    없어 끝난 때로 가른다)."""
    if "last_result" not in (fields or ()) or not data.get("enabled"):
        return None
    new, prev = data.get("last_result"), data.get("prev_result")
    if new not in BAD or prev in BAD:
        return None
    name = data.get("name") or data.get("key") or "팀 작업"
    title = f"{name} 팀 작업 놓침" if new == "missed" else f"{name} 팀 작업 실패"
    when = data.get("last_at") or ""
    body = (f"{RESULT_WORD[new]}" + (f" · {when}" if when else "") + " · 이력은 배치 화면에서")[:400]
    key = missed_key(data.get("id"), data.get("missed_slot") or when) if new == "missed" else f"tjob:{data.get('id')}:{new}:{when}"
    return title, body, _job_url(data.get("repo") or data.get("repo_key") or ""), key


def notice_shape(title):
    """팀 작업 알림 제목 → 알림 꼴 칸 `(about, gist)`(이슈 #20415 판 3 — 폰 갈래 호출부는 두 칸을 준다).
    제목은 `result_notice`·`overdue_notice` 가 짓는 `<이름> 팀 작업 실패|놓침` 꼴이라 이름을 about 으로, 뒤를 요지로 바꾼다."""
    for tail, gist in ((" 팀 작업 놓침", "팀 작업 차례를 놓쳤다"), (" 팀 작업 실패", "팀 작업이 실패했다")):
        if title.endswith(tail) and len(title) > len(tail):
            return title[:-len(tail)], gist
    return "팀 작업", title


def overdue_notice(job, before):
    """목록 읽기에서 연락 없는 차례(`overdue_slot`)가 **새로** 나타났을 때의 알림 → `(제목, 본문, 주소, 중복 키)` 또는 None.
    `before` 는 사본의 앞 값(없는 행이면 None). 같은 차례는 되풀이하지 않고, 꺼진 작업은 알리지 않는다. 서버의 차례는 실행기가 죽어
    있는 동안 끊김의 첫 차례로 고정되므로 한 끊김에 한 번이고, 키(`missed_key`)는 나중에 오는 놓침 일지 행의 알림과 같다."""
    slot = job.get("overdue_slot")
    if not slot or not job.get("enabled") or slot == before:
        return None
    name = job.get("name") or job.get("key") or "팀 작업"
    return (f"{name} 팀 작업 놓침", f"{slot} 차례에 작업 실행기가 연락하지 않았다 · 실행기가 서버에 닿지 못했을 수 있다",
            _job_url(job.get("repo") or ""), missed_key(job.get("id"), slot))


# ── 사본 읽기 ─────────────────────────────────────────────────────────

def _row(r):
    d = dict(r)
    try:
        d["schedules"] = json.loads(d.get("schedules") or "[]")
    except ValueError:
        d["schedules"] = []
    d["state"] = state(d)
    return d


def rows(conn):
    """로컬 사본 → `{저장소 키: [작업 행…]}`(저장소 키·작업 id 차례). 행 = `team_tjob` 칸 + `schedules`(목록으로 푼 것) + `state`.
    표가 없으면(합류 안 함) 빈 사전 — 서버를 부르지 않는다."""
    import sqlite3
    try:
        got = conn.execute("SELECT * FROM team_tjob ORDER BY repo_key, id").fetchall()
    except sqlite3.OperationalError:
        return {}
    out = {}
    for r in got:
        out.setdefault(r["repo_key"], []).append(_row(r))
    return out


def one(conn, job_id):
    import sqlite3
    try:
        r = conn.execute("SELECT * FROM team_tjob WHERE id=?", (int(job_id),)).fetchone()
    except sqlite3.OperationalError:
        return None
    return _row(r) if r is not None else None


def my_role(conn):
    """이 콘솔 사람의 팀 서버 역할 — `admin`·`member`, 아직 못 읽었으면 빈 글. 손잡이는 `admin` 일 때만 보인다."""
    import tracker
    import people
    v = tracker.setting_get(conn, ROLE_KEY, "")
    return v if v in people.ROLES else ""


def i_am_admin(conn):
    """이 콘솔 사람이 팀 서버 관리자인가 — 역할 문자열 비교는 `people` 에 맡긴다(`tests/test_auth_nets.py`)."""
    import people
    return people.is_admin({"role": my_role(conn)})


def jobs_api(conn):
    """서버의 팀 작업 기능 — `ok`·`old`(404 — 옛 서버)·빈 글(아직 못 읽음)."""
    import tracker
    return tracker.setting_get(conn, API_KEY, "")


# ── 사본 쓰기 ─────────────────────────────────────────────────────────

def upsert_journal(conn, data):
    """일지 `tjob` 행의 `data` → 사본. 지금 상태 셋은 건드리지 않는다(목록 읽기 몫). 커밋하지 않는다."""
    vals = (int(data["id"]), data.get("repo") or "", data.get("key") or "", data.get("name") or "", data.get("unit") or "",
            int(data.get("timeout_s") or 0), data.get("note") or "", 1 if data.get("enabled") else 0,
            data.get("last_result"), data.get("last_at"), data.get("prev_result"), schedules_json(data.get("schedules")),
            data.get("created_at") or "", data.get("updated_at") or "")
    names = ("id",) + SYNC_COLS
    sets = ", ".join(f"{c}=excluded.{c}" for c in SYNC_COLS)
    conn.execute(f"INSERT INTO team_tjob({', '.join(names)}) VALUES({', '.join('?' for _ in names)})"
                 f" ON CONFLICT(id) DO UPDATE SET {sets}", vals)


def store(conn, job):
    """서버가 낸 작업 한 개(목록 항목·손잡이 응답 — 일지 칸 + 지금 상태 셋) → 사본 전체 갈이. 커밋하지 않는다.
    → 앞 `overdue_slot`(없던 행이면 None) — 새 연락 없는 차례 알림 판정용."""
    before = conn.execute("SELECT overdue_slot FROM team_tjob WHERE id=?", (int(job["id"]),)).fetchone()
    upsert_journal(conn, job)
    conn.execute("UPDATE team_tjob SET running_since=?, run_now_at=?, overdue_slot=? WHERE id=?",
                 (job.get("running_since") or None, job.get("run_now_at") or None, job.get("overdue_slot") or None,
                  int(job["id"])))
    return before["overdue_slot"] if before is not None else None


def _set(conn, key, value):
    import tracker
    if tracker.setting_get(conn, key, "") != value:
        tracker.setting_set(conn, key, value)


# ── 서버 부르기 ───────────────────────────────────────────────────────

def _get(conn, path, query=None):
    """읽기 한 번 → `(코드, 본문, 사유)`. 못 닿는 갈래(끊김·거절·사본 DB)는 코드 0 과 사유 글. 실패 상태는 `teamsync.on_http_fail` 이 고친다."""
    import teamsync
    if not teamsync.can_talk(conn):
        return 0, None, "down"
    code, body, headers = teamsync.api(conn, "GET", path, query=query, timeout=OPS_TIMEOUT)
    if 200 <= code < 300:
        teamsync.mark_up(conn)
        return code, body, ""
    return code, body, teamsync.on_http_fail(conn, code, body, headers)


def _say(code, body, reason):
    """실패 한 번 → 사람 글. 403 은 관리자만, 404 는 옛 서버(없는 작업이면 그 글)."""
    err = body.get("error", "") if isinstance(body, dict) else ""
    if code == 403 and err == "admin_only":
        return NOT_ADMIN_MSG
    if code == 409 and err == "job_disabled":
        return "꺼진 작업은 지금 돌릴 수 없다"
    if code == 404:
        return "없는 팀 작업이다" if err == "not_found" else OLD_MSG
    if reason in ("down", "net"):
        return "팀 서버에 닿지 못했다 — 잠시 뒤에 다시"
    if reason == "refused":
        return "팀 서버가 이 콘솔을 받지 않는다 — 팀 화면을 본다"
    if isinstance(body, dict) and body.get("message"):
        return str(body["message"])[:200]
    return f"팀 서버가 받지 않았다(코드 {code})"


def refresh(conn, *, emit=None, role=True):
    """배치 tick 의 팀 작업 몫 — 합류했고 말할 수 있을 때만 `GET /me`(역할)와 `GET /teamjobs`(지금 상태)를 읽어 사본에 싣고, 연락 없는
    차례가 새로 나타난 켜진 작업마다 알림 한 번. 이 콘솔의 첫 목록 읽기(`API_KEY` 가 아직 `ok` 가 아님 — 새로 합류했거나 옛 서버가
    올라왔다)는 조용히 싣기만 한다 — 사본의 앞 값이 비어 이미 있던 차례가 모두 새것으로 보이기 때문이다(첫 따라잡기와 같다).
    합류 안 했으면 아무것도 안 한다. 못 닿으면 사본을 그대로 둔다. `role` 이 거짓이면 `GET /me` 를 건너뛴다(`refresh_live`).
    → 보낸 알림 수."""
    import teamrange
    import teamsync
    if not teamrange.joined(conn) or not teamsync.can_talk(conn):
        return 0
    if role:
        code, body, _why = _get(conn, "/me")
        import people
        if code == 200 and isinstance(body, dict) and body.get("role") in people.ROLES:
            _set(conn, ROLE_KEY, body["role"])
    code, body, _why = _get(conn, "/teamjobs")
    if code == 404:
        _set(conn, API_KEY, "old")
        return 0
    if code != 200 or not isinstance(body, dict) or not isinstance(body.get("jobs"), list):
        return 0
    jobs = [j for j in body["jobs"] if isinstance(j, dict) and isinstance(j.get("id"), int)]
    quiet = jobs_api(conn) != "ok"
    notices = []
    try:
        for j in jobs:
            n = overdue_notice(j, store(conn, j))
            if n is not None and not quiet:
                notices.append(n)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    _set(conn, API_KEY, "ok")
    return _send(notices, emit)


def _has_live(conn):
    """사본에 도는 중이거나 지금 실행을 걸어 둔 켜진 작업이 있나 — 사본 표가 없으면(합류 안 한 콘솔) 거짓."""
    try:
        return conn.execute("SELECT 1 FROM team_tjob WHERE enabled=1 AND (running_since IS NOT NULL OR run_now_at IS NOT NULL)"
                            " LIMIT 1").fetchone() is not None
    except sqlite3.OperationalError:
        return False


def refresh_live(conn, *, now=None, emit=None):
    """`team-sync` 스레드 한 바퀴의 팀 작업 몫(이슈 #20427) — 사본에 도는 중·대기 작업이 있을 때만 `LIVE_EVERY` 초에 한 번 목록을
    다시 읽는다(`/me` 는 배치 tick 몫). 서버는 끝난 결과가 앞과 같으면 일지 행을 남기지 않아(`server/tjobs.py` `_finish`) 끝남이
    받기로 오지 않고, 배치 tick(10분, :x0)은 실행기가 :x0 에 띄운 작업을 「도는 중」으로 읽어 10분 동안 둔다 — 그 틈을 1분으로
    줄인다. 화면은 여전히 사본만 읽는다. → 보낸 알림 수."""
    import teamsync
    if not _has_live(conn):
        return 0
    last = teamsync.setting(conn, LIVE_AT_KEY)
    if last and teamsync.plus(last, LIVE_EVERY) > teamsync.now_str(now):
        return 0
    teamsync.set_setting(conn, LIVE_AT_KEY, teamsync.now_str(now))
    return refresh(conn, emit=emit, role=False)


def _send(notices, emit=None):
    if not notices:
        return 0
    if emit is None:
        import notify
        emit = notify.emit
    sent = 0
    for title, text, url, dedup in notices:
        try:
            about, gist = notice_shape(title)
            emit("team", title, body=text, url=url, prio=4, tags=["warning"], dedup=dedup, about=about, gist=gist)
            sent += 1
        except Exception as e:  # noqa: BLE001 — 알림 하나의 실패가 나머지를 막지 않는다
            print(f"[teamjobs] 알림 실패: {e!r}", file=sys.stderr)
    return sent


def tick(*, emit=None):
    """배치 tick 이 부른다 — 자기 연결로 `refresh` 하고 팀 값 사본을 채운다(`teamset.fill`). 예외는 부른 쪽이 stderr 로만 남긴다. → 보낸 알림 수."""
    import tracker
    conn = tracker.connect()
    try:
        sent = refresh(conn, emit=emit)
        import teamsync
        teamsync.fill_team_values(conn)        # 팀 기본값·잠금 사본 채우기 — 옛 서버가 올라온 것과 새 토큰의 `cs_seen` 을 10분마다 잡는다(이슈 #20575)
        return sent
    finally:
        conn.close()


def runs(conn, job_id, limit=20):
    """`GET /teamjobs/<id>/runs?limit=` → `{ok, runs, msg}`. 못 읽으면 `ok` 가 거짓이고 `msg` 가 까닭 글이다."""
    code, body, why = _get(conn, f"/teamjobs/{int(job_id)}/runs", {"limit": max(1, min(int(limit), 200))})
    if code == 200 and isinstance(body, dict) and isinstance(body.get("runs"), list):
        return {"ok": True, "runs": body["runs"], "msg": ""}
    return {"ok": False, "runs": [], "msg": _say(code, body, why)}


def _post(conn, job_id, tail, payload):
    """관리자 쓰기 한 번 → `{ok, msg, job}`. 성공하면 응답의 작업을 사본에 싣고(받기가 따라잡기 전에 화면이 맞게) 역할을 관리자로,
    403 이면 팀원으로 적는다(`GET /me` 를 다시 부르지 않는다)."""
    import teamsync
    op_id = f"{teamsync.pc(conn) or 'pc'}-tj-{uuid.uuid4().hex[:12]}"
    raw = json.dumps({"op_id": op_id, **payload}, ensure_ascii=False).encode("utf-8")
    r = teamsync.remote_first(conn, "POST", f"/teamjobs/{int(job_id)}/{tail}", op_id=op_id, json_bytes=raw)
    if r.ok and isinstance(r.body, dict) and isinstance(r.body.get("job"), dict):
        try:
            store(conn, r.body["job"])
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        _set(conn, ROLE_KEY, "admin")
        return {"ok": True, "msg": "", "job": one(conn, job_id)}
    if r.code == 403:
        _set(conn, ROLE_KEY, "member")
    return {"ok": False, "msg": _say(r.code, r.body, r.reason), "job": None}


def set_enabled(conn, job_id, enabled):
    return _post(conn, job_id, "enabled", {"enabled": 1 if enabled else 0})


def set_schedule(conn, job_id, schedules):
    return _post(conn, job_id, "schedule", {"schedules": schedules})


def run_now(conn, job_id):
    return _post(conn, job_id, "run-now", {})


# ── 콘솔 라우트 ───────────────────────────────────────────────────────

def parse_path(path):
    """`/batch/team/<작업 id>/<동작>` → `(id, 동작)`. 꼴 밖은 `(None, "")`."""
    parts = path.strip("/").split("/")
    if len(parts) != 4 or parts[:2] != ["batch", "team"] or not parts[2].isdecimal() or len(parts[2]) > 9:
        return None, ""
    return int(parts[2]), parts[3]


def _fail_page(msg, code=200):
    import ui
    return code, ui.page("배치", ui.alert("팀 작업", msg, ""), active="/batch"), "", ""


def handle(job_id, action, form):
    """POST `/batch/team/<id>/toggle|run|schedule` — 토큰은 부르는 쪽(콘솔)이 잰다. → `(코드, 본문, 302 주소, 감사 꼬리)`.

    - `toggle`: 폼 `on=0|1`. **끄기는 확인 1단**(공용 자원이라 — `confirm=1` 이 오면 건너뛴다. 화면이 10초 유예 뒤 `confirm=1` 을 싣는다). 켜기는 바로.
    - `run`: 확인 1단(작업의 `note` 한 줄, 결정서 P16). `confirm=1` 이면 요청.
    - `schedule`: 폼 `schedules` = JSON 목록(`[{dow,at,every_min,enabled}…]`). 서버가 꼴을 검사한다.
      `schedules` 가 없으면 화면 편집 폼의 칸(`batch.team_scheds_from_form`)을 읽는다.
    성공은 `/batch#place-<저장소 키>` 로 302, 실패는 까닭 글 화면. 관리자 판정은 서버 몫(403 → 「관리자만」)이다."""
    import batch
    import tracker
    import ui
    if action not in ACTIONS:
        return 404, ui.page("배치", ui.empty("없는 경로다"), active="/batch"), "", ""
    token = (form.get("token") or [""])[0]
    confirmed = (form.get("confirm") or [""])[0] == "1"
    conn = tracker.connect()
    try:
        job = one(conn, job_id)
        if job is None:
            return 404, ui.page("배치", ui.empty("없는 팀 작업이다 — 목록을 다시 받는다"), active="/batch"), "", ""
        loc = f"/batch#place-{job['repo_key']}"
        if action == "toggle":
            want = {"0": 0, "1": 1}.get((form.get("on") or [""])[0])
            if want is None:
                return 400, ui.page("배치", ui.empty("켤지 끌지(on=0|1)가 없다"), active="/batch"), "", ""
            if want == 0 and not confirmed:
                return 200, batch._confirm_page(
                    "정말 끌까", f"「{job['name']}」 팀 작업을 끈다 — 팀 모두에게 서버가 더는 이 작업의 차례를 내지 않는다.",
                    f"/batch/team/{job_id}/toggle", token, "끄기", extra=ui.hidden("on", "0")), "", ""
            got = set_enabled(conn, job_id, want)
            mark = f"{job_id}:{'on' if want else 'off'}"
        elif action == "run":
            if not confirmed:
                note = f" {job['note']}" if job.get("note") else ""
                return 200, batch._confirm_page(
                    "정말 지금 돌릴까", f"「{job['name']}」 팀 작업을 한 번 돌린다({job['unit']}) — 다음 차례 요청에 실행기가 돌린다.{note}",
                    f"/batch/team/{job_id}/run", token, "지금 실행"), "", ""
            got = run_now(conn, job_id)
            mark = f"{job_id}:run"
        else:
            if "schedules" not in form:             # 화면 편집 폼(`batch._tj_edit`) — 배치 편집 줄 꼴을 목록으로 옮긴다
                scheds, err = batch.team_scheds_from_form(form)
                if err:
                    return _fail_page(err)
            else:
                try:
                    scheds = json.loads((form.get("schedules") or [""])[0])
                except ValueError:
                    scheds = None
                if not isinstance(scheds, list):
                    return 400, ui.page("배치", ui.empty("일정(schedules)이 JSON 목록이 아니다"), active="/batch"), "", ""
            got = set_schedule(conn, job_id, scheds)
            mark = f"{job_id}:schedule"
        if not got["ok"]:
            return _fail_page(got["msg"])
        return 200, "", loc, f"{mark}:ok"
    finally:
        conn.close()


def handle_runs(job_id, q):
    """GET `/batch/team/<id>/runs?limit=` → `(코드, JSON 사전)`. `{ok, runs:[{id,job_id,slot,kind,started_at,ended_at,result,exit_code,tail}], msg}`.
    못 읽으면 `ok` 가 거짓이고 `msg` 가 까닭이다(이력 칸의 「다시 받기」가 같은 주소를 다시 부른다)."""
    import tracker
    raw = (q.get("limit") or [""])[0]
    limit = int(raw) if raw.isdecimal() and int(raw) > 0 else 20
    conn = tracker.connect()
    try:
        if one(conn, job_id) is None:
            return 404, {"ok": False, "runs": [], "msg": "없는 팀 작업이다"}
        return 200, runs(conn, job_id, limit)
    finally:
        conn.close()
