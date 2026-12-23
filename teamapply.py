"""받은 변경을 로컬 사본에 넣기(이슈 #2294 판 C 3.7) — 받기 페이지, 보내기 응답, 서버 먼저 넣기가 함께 쓴다.

**호출자가 `teamschema.applying` 안에서 부른다.** 여기 함수는 날 SQL 만 쓰고 커밋하지 않는다 — `tracker` 함수를
거치지 않는 까닭은 그 함수들이 번호를 새로 매기고 맡는 방식 문턱을 다시 걸며, 몇몇은 스스로 커밋하기 때문이다
(커밋된 `sync_applying` 표지는 다른 연결의 보낼 칸까지 막는다). 표지 안에서는 `team_` 트리거가 모두 꺼지므로,
임시 행을 지울 때 그 행의 보낼 칸 줄도 여기서 손으로 지운다(`c_*_del` 트리거가 돌지 않는다).

넣기는 몇 번 해도 같다 — 받기 커서가 겹쳐도(합류 CLI 와 스레드), 세대가 바뀌어 처음부터 다시 받아도 행은 하나다.
넣은 뒤(커밋 뒤)에 할 일(재개·알림)은 `Ctx.after` 에 쌓고 `run_after` 가 커밋 뒤에 한다. 다시 받은 옛 변경이
알림·재개를 또 부르지 않게, 할 일은 「로컬에서 실제로 바뀌었을 때」만 쌓는다(넣기 전 값과 견준다).

팀 레포·프로젝트의 부딪힘(판 E 3.6 의 ㄱ~ㅁ)은 `reconcile_repo`·`reconcile_project` 한 자리가 고르고 `team_conflict`
에 적는다 — `/team` 과 `watchdog team check` 가 읽는다."""
import dataclasses
import datetime
import json
import sys

import recheck
import teamrange
import teamschema

PREFETCH_DAYS = 30           # 리포트 본문을 미리 받는 이슈 — 열렸거나 이 날 수 안에 바뀐 것(spec 3.7, 갈림길 2)
_TS = "%Y-%m-%dT%H:%M:%S"    # tracker._now() 꼴
MERGE_WORKER_SRC = "batch"   # 머지 워커 줄의 출처 갈래 — `merge_worker.LOG_SRC` 가 띄운 경로와 상관없이 심는다(판 5 재리뷰)

_ISSUE_SERVER_COLS = ("created_login", "closed_login", "updated", "done_at", "sync_seq")   # 늘 서버 값
_ISSUE_CREATE_COLS = ("created", "src_kind", "src_detail")                                 # 처음 넣을 때만
_ANSWER_COLS = ("state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login")
_DECISION_COLS = ("issue_id", "seq", "log_id", "title", "body", "options", "default_opt", "default_note", "step",
                  "state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login", "created",
                  "carried_from", "carried_to")
_REPORT_COLS = ("issue_id", "title", "bytes", "created", "verdict", "commit_sha", "no_change_reason", "sha256",
                "bundle_files", "bundle_bytes")
_FILE_COLS = ("issue_id", "name", "bytes", "created", "note", "evidence", "sha256")
_TODO_COLS = ("issue_id", "report_id", "label", "text", "created", "done_at", "done_login")
_COMMIT_COLS = ("issue_id", "sha", "subject", "at", "branch", "source", "gh_repo", "recorded")
_LIVE = ("pending", "sending")   # 아직 서버에 안 간 보낼 칸 줄


@dataclasses.dataclass
class Ctx:
    """넣기 한 묶음의 문맥. `after` 는 커밋 뒤에 할 일 —
    `("resume", iid, by)`·`("notify", title, body, iid)`·`("notify_decision", title, body, iid, did)`·
    `("merged", iid, branch, sha)`·`("notify_job", 제목, 본문, 주소, 중복 키)`·`("ask_turn", iid, 앞 상태, 뒤 상태)`·`("fetch", kind, id)`. `seen` 이 있으면(세대가 바뀌어 처음부터 다시 받을 때) 넣은 `(표, id)` 를 더한다.
    `held` 는 그때 팀 기본값·잠금 일지(`console_setting`)를 넣지 않고 키마다 마지막 것만 모으는 사전이다(`teamset.swap` 이 끝에서 한 번에 바꾼다)."""
    ranges: dict
    me: str
    after: list
    seen: set | None = None
    held: dict | None = None


def _now():
    return datetime.datetime.now().strftime(_TS)


def _see(ctx, table, rid):
    if ctx is not None and ctx.seen is not None and rid is not None:
        ctx.seen.add((table, int(rid)))


def _upsert(conn, table, rid, row, cols, *, keep=()):
    """`id` 로 넣거나 덮는다 — `keep` 의 칸은 이미 있는 행에서 건드리지 않는다."""
    names = ("id",) + cols
    sets = ", ".join(f"{c}=excluded.{c}" for c in cols if c not in keep)
    conn.execute(f"INSERT INTO {table}({', '.join(names)}) VALUES({', '.join('?' for _ in names)})"
                 f" ON CONFLICT(id) DO UPDATE SET {sets}",
                 (rid,) + tuple(row.get(c) for c in cols))


def _live_line(conn, entity, row_id):
    """그 행에 아직 안 간 보낼 칸 줄이 있나."""
    return conn.execute(f"SELECT 1 FROM sync_outbox WHERE entity=? AND row_id=? AND state IN {_LIVE} LIMIT 1",
                        (entity, row_id)).fetchone() is not None


# ── 이슈 ──────────────────────────────────────────────────────────────

def pending_fields(conn, iid):
    """그 이슈의 아직 안 간 `issue` 보낼 칸 줄들의 `fields` 합집합 — 넣기가 건너뛸 칸(내 쓰기가 서버에 가면 나중
    도착이 이기므로 그때 서버가 정한다, 작성자 판단 4)."""
    out = set()
    for (fields,) in conn.execute(f"SELECT fields FROM sync_outbox WHERE entity='issue' AND issue_id=?"
                                  f" AND state IN {_LIVE}", (iid,)):
        out.update(f for f in (fields or "").split(",") if f)
    return out


def apply_issue_row(conn, row, *, fields=None, ctx, create=False):
    """서버 이슈 행 하나를 넣는다. 쓸 칸 = (`fields` 가 주어지면 그 가운데 함께 쓰는 칸, 아니면 함께 쓰는 칸 전부) −
    `pending_fields`. 로컬에 없던 행이면 처음 넣는 것이라 함께 쓰는 칸 전부와 `created`·`src_kind`·`src_detail` 도
    쓴다(`create=True` 여도 그 셋을 쓴다). `updated`·`done_at`·사람 칸·`sync_seq` 는 늘 서버 값이다.
    `parent_id` 가 서버에서 None 인데 로컬 부모가 팀 번호대가 아니면 로컬 값을 둔다(보내지 않은 개인 연결,
    작성자 판단 9). 실제로 쓴 함께 쓰는 칸의 집합을 돌려준다."""
    iid = int(row["id"])
    before = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    if before is None:
        conn.execute("INSERT OR IGNORE INTO issue(id, title, created, updated) VALUES(?, ?, ?, ?)",
                     (iid, row.get("title") or "", row.get("created") or _now(), row.get("updated") or _now()))
        fields = None
        create = True
    want = teamschema.SHARED_ISSUE_FIELDS if fields is None else [f for f in fields
                                                                  if f in teamschema.SHARED_ISSUE_FIELDS]
    skip = pending_fields(conn, iid)
    cols = [f for f in want if f not in skip and f in row]
    if "parent_id" in cols and row.get("parent_id") is None and before is not None:
        local = before["parent_id"]
        if local is not None and not teamrange.in_range(ctx.ranges, "issue", local):
            cols.remove("parent_id")
    if "tags" in cols:
        import tracker  # 함수 안 — 맨 위는 가볍게 둔다
        # 구동기 표식은 이 관제소 몫이다. 서버 값에 딸려 와도 안 받고, 내 것은 지킨다
        mine = tracker.split_driver_tag(before["tags"] if before is not None else "")[1]
        row = {**row, "tags": tracker.norm_tags(f"{tracker.split_driver_tag(row['tags'])[0]},{mine}")}
    server = [c for c in _ISSUE_SERVER_COLS if c in row]
    if create:
        server += [c for c in _ISSUE_CREATE_COLS if c in row]
    every = cols + server
    sets = [f"{c}=?" for c in every]
    if "state" in cols and row["state"] == "done" and before is not None and before["state"] != "done":
        # 받은 닫기도 로컬 닫기(`tracker.update`)처럼 다시 챙길 날 세 칸을 비운다(이슈 #20147 규칙 너) — 동료가 닫은 팀 이슈에
        # 날짜가 남으면 「최근 끝남」에서 숨고, 닫힌 이슈라 창에서 지울 수도 없고, 다시 열면 옛 날짜가 돌아온다. 받은 다시
        # 열기는 아무것도 되살리지 않는다.
        sets.append(recheck.CLOSE_CLEAR_SQL)
    if sets:
        conn.execute(f"UPDATE issue SET {', '.join(sets)} WHERE id=?", tuple(row[c] for c in every) + (iid,))
    _see(ctx, "issue", iid)
    return set(cols)


# ── 덧붙는 행 ─────────────────────────────────────────────────────────

def apply_log_row(conn, row, ctx=None):
    """로그 — 서버 번호 그대로, 이미 있으면 건너뛴다(로그는 고치지 않는다). 새로 넣었으면 참. 쓴 사람(`by`)은 `by_login` 에
    담고, 이미 있던 줄이면 빈 칸만 채운다(이슈 #20519)."""
    cur = conn.execute("INSERT OR IGNORE INTO issue_log(id, issue_id, at, text, src_kind, src_detail, by_login)"
                       " VALUES(?, ?, ?, ?, ?, ?, ?)",
                       (row["id"], row["issue_id"], row["at"], row["text"], row.get("src_kind") or "",
                        row.get("src_detail") or "", row.get("by") or ""))
    if cur.rowcount <= 0:
        fill_log_by(conn, row)
    _see(ctx, "issue_log", row["id"])
    return cur.rowcount > 0


def fill_log_by(conn, row):
    """이미 있는 로그 줄의 빈 쓴 사람 칸을 서버 행 `row` 의 `by` 로 채운다. 번호와 이슈가 둘 다 맞는 줄만."""
    if row.get("by"):
        conn.execute("UPDATE issue_log SET by_login=? WHERE id=? AND issue_id=? AND by_login=''",
                     (row["by"], row["id"], row["issue_id"]))


def apply_decision_row(conn, row, ctx):
    """결정 — 서버 번호로 넣거나 덮는다. 그 결정에 아직 안 간 `decision_answer` 줄이 있으면 답 칸은 건너뛴다(내
    답이 서버에 가서 먼저 온 것이 이기는지는 보내기의 409 가 정한다). 각자 칸(`notified_at`·`deferred_at`)은 손대지
    않는다. 답 칸을 건너뛰었으면 참."""
    did = int(row["id"])
    data = dict(row)
    data["options"] = json.dumps(list(row.get("options") or []), ensure_ascii=False)
    keep = _ANSWER_COLS if _live_line(conn, "decision_answer", did) else ()
    _upsert(conn, "issue_decision", did, data, _DECISION_COLS, keep=keep)
    _see(ctx, "issue_decision", did)
    return bool(keep)


def _fetch_state(conn, iid):
    r = conn.execute("SELECT state, updated FROM issue WHERE id=?", (iid,)).fetchone()
    if r is None:
        return "lazy"
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=PREFETCH_DAYS)).strftime(_TS)
    return "wait" if r["state"] != "done" or (r["updated"] or "") >= cutoff else "lazy"


def _queue_fetch(conn, kind, row, state, ctx):
    cur = conn.execute("INSERT OR IGNORE INTO team_fetch(kind, id, issue_id, sha256, state) VALUES(?, ?, ?, ?, ?)",
                       (kind, row["id"], row["issue_id"], row.get("sha256") or "", state))
    if cur.rowcount and state == "wait" and ctx is not None:
        ctx.after.append(("fetch", kind, int(row["id"])))


def apply_report_meta(conn, row, ctx):
    """리포트 메타만 넣고 본문은 `team_fetch` 에 줄을 세운다 — 그 이슈가 열렸거나 30일 안에 바뀌었으면 `wait`(스레드가
    미리 받는다), 아니면 `lazy`(처음 열 때 받는다)."""
    _upsert(conn, "issue_report", int(row["id"]), row, _REPORT_COLS)
    _queue_fetch(conn, "report", row, _fetch_state(conn, row["issue_id"]), ctx)
    _see(ctx, "issue_report", row["id"])


def apply_file_meta(conn, row, ctx):
    """첨부 메타만 넣고 본문은 늘 `lazy`(처음 열 때 받는다, spec 9절 갈림길 2 보기 1)."""
    _upsert(conn, "issue_file", int(row["id"]), row, _FILE_COLS)
    _queue_fetch(conn, "file", row, "lazy", ctx)
    _see(ctx, "issue_file", row["id"])


def apply_todo_row(conn, row, ctx=None):
    """할 일 — 넣거나 `done_at`·`done_login` 을 덮는다(나머지 칸은 리포트가 정해 바뀌지 않는다)."""
    conn.execute("INSERT INTO human_todo(id, issue_id, report_id, label, text, created, done_at, done_login)"
                 " VALUES(?, ?, ?, ?, ?, ?, ?, ?)"
                 " ON CONFLICT(id) DO UPDATE SET done_at=excluded.done_at, done_login=excluded.done_login",
                 (row["id"],) + tuple(row.get(c) if c not in ("label", "done_login") else (row.get(c) or "")
                                      for c in _TODO_COLS))
    _see(ctx, "human_todo", row["id"])


def apply_commit_row(conn, row, ctx=None):
    """커밋 — 같은 (이슈, sha) 의 임시 행(번호가 상한 위)이 있으면 그 행과 그 보낼 칸 줄을 지우고 서버 행을 넣는다
    (표지 안이라 `c_issue_commit_del` 트리거가 돌지 않는다). 아니면 이미 있으면 건너뛴다."""
    ceiling = teamrange.CEILINGS["issue_commit"]
    for (old,) in conn.execute("SELECT id FROM issue_commit WHERE issue_id=? AND sha=? AND id>?",
                               (row["issue_id"], row["sha"], ceiling)).fetchall():
        conn.execute("DELETE FROM sync_outbox WHERE entity='commit' AND row_id=? AND state<>'done'", (old,))
        conn.execute("DELETE FROM issue_commit WHERE id=?", (old,))
    conn.execute(f"INSERT OR IGNORE INTO issue_commit(id, {', '.join(_COMMIT_COLS)})"
                 f" VALUES({', '.join('?' for _ in range(len(_COMMIT_COLS) + 1))})",
                 (row["id"],) + tuple(row.get(c) if c in ("issue_id", "sha", "recorded") else (row.get(c) or "")
                                      for c in _COMMIT_COLS))
    _see(ctx, "issue_commit", row["id"])


# ── 연결(통째 바꾸기) ─────────────────────────────────────────────────

def _team_project_id(conn, key):
    """서버 프로젝트 키 → 로컬 팀 프로젝트 id. 개인 프로젝트이거나 ㄹ 부딪힘이 남은 키는 None(묶지 않는다)."""
    if not key:
        return None
    r = conn.execute("SELECT id FROM project WHERE key=? AND team=1 AND NOT EXISTS"
                     " (SELECT 1 FROM team_conflict WHERE kind='project' AND key=? AND rule='ㄹ')",
                     (key, key)).fetchone()
    return r[0] if r is not None else None


def apply_issue_projects(conn, iid, keys):
    """그 이슈의 팀 프로젝트 연결만 서버 목록으로 바꾼다 — 개인 프로젝트 연결은 둔다. 로컬에 팀 프로젝트로 없는
    키(ㄹ 포함)는 묶지 않는다. 풀린 프로젝트의 마일스톤 연결은 함께 걷는다(`tracker.set_issue_projects` 의 불변식)."""
    conn.execute("DELETE FROM issue_project WHERE issue_id=? AND project_id IN (SELECT id FROM project WHERE team=1)",
                 (iid,))
    for key in keys or ():
        pid = _team_project_id(conn, key)
        if pid is not None:
            conn.execute("INSERT OR IGNORE INTO issue_project(issue_id, project_id) VALUES(?, ?)", (iid, pid))
    conn.execute("DELETE FROM issue_milestone WHERE issue_id=? AND milestone_id IN"
                 " (SELECT m.id FROM project_milestone m WHERE m.project_id NOT IN"
                 "  (SELECT project_id FROM issue_project WHERE issue_id=?))", (iid, iid))


def apply_issue_deps(conn, iid, deps, ranges):
    """그 이슈의 팀 번호대 선행만 서버 목록(`proposed=0`)으로 바꾼다 — 개인 선행은 둔다. 그대로 남는 선행은 건 시각(`created`)을
    지킨다 — 「기다리기 시작한 뒤의 착지인가」를 이 시각으로 가른다(`handdep._code`, 이슈 #20539)."""
    first, ceiling = ranges["issue"]
    was = {d: at for d, at in conn.execute(
        "SELECT dep_id, created FROM issue_dep WHERE issue_id=? AND dep_id BETWEEN ? AND ?", (iid, first, ceiling))}
    conn.execute("DELETE FROM issue_dep WHERE issue_id=? AND dep_id BETWEEN ? AND ?", (iid, first, ceiling))
    now = _now()
    for dep in deps or ():
        conn.execute("INSERT OR IGNORE INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(?, ?, ?, 0)",
                     (iid, int(dep), was.get(int(dep), now)))


# ── 사람·설정 ─────────────────────────────────────────────────────────

def apply_person(conn, row):
    conn.execute("INSERT INTO team_person(login, name, disabled, updated) VALUES(?, ?, ?, ?)"
                 " ON CONFLICT(login) DO UPDATE SET name=excluded.name, disabled=excluded.disabled,"
                 " updated=excluded.updated",
                 (row["login"], row.get("name") or "", 1 if row.get("disabled") else 0, _now()))


def delete_person(conn, row):
    """서버가 사람을 지웠다(이슈 #20104 — 잘못 넣은 사람만 지운다) — 사본에서 그 아이디를 뺀다. 같은 아이디를 다시 넣으면
    뒤의 `upsert` 가 되살린다. 처음부터 다시 받아도 순번대로 넣으니 끝 상태가 같다."""
    conn.execute("DELETE FROM team_person WHERE login=? COLLATE NOCASE", (row["login"],))


def apply_setting(conn, row):
    """팀 설정은 `team.srv.<키>` 로 넣는다 — 콘솔 키와 섞지 않는다."""
    now = _now()
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)"
                 " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                 (f"team.srv.{row['key']}", str(row.get("value") if row.get("value") is not None else ""), now))


def apply_tjob(conn, change, data, ctx):
    """팀 작업 일지 행(이슈 #20223 판 3) — 사본 `team_tjob` 에 넣고(지금 상태 셋은 그대로), 끝난 결과가 나쁜 쪽으로 바뀐 행이면
    알림을 쌓는다(`teamjobs.result_notice` — `fields` 에 `last_result` 가 든 행만이라 켜기·일정 행이 되풀이 알리지 않는다).
    앞 상태는 서버가 `prev_result`(끝난 결과만)로 싣고 오므로 도는 중·못 읽음 같은 중간 상태가 앞 상태를 덮지 않는다.
    다시 받기(`ctx.seen`)면 받은 작업 id 를 `("team_tjob", id)` 로 더한다."""
    import teamjobs  # 함수 안 — 맨 위는 가볍게 둔다
    teamjobs.upsert_journal(conn, data)
    if ctx.seen is not None:                      # 세대가 바뀌어 다시 받는 중 — 오지 않은 작업은 `teampull.resync` 가 걷는다
        ctx.seen.add(("team_tjob", int(data["id"])))
    got = teamjobs.result_notice(data, change.get("fields"))
    if got is not None:
        ctx.after.append(("notify_job",) + got)


def apply_ask(conn, change, data, ctx):
    """팀원 요청 일지 행(이슈 #20494 판 2) — 사본 `team_ask` 에 넣는다(JSON 칸 `items`·`viewers`·`files` 는 글로). 이슈 번호가 키라
    `_upsert`(`id` 열 기준)를 못 쓴다. 넣기 전 행을 돌려준다(없던 행이면 None — 알림이 앞뒤 상태를 견준다). 다시 받기(`ctx.seen`)면
    이슈 번호를 `("team_ask", iid)` 로 더한다."""
    import askcopy  # 함수 안 — 맨 위는 가볍게 둔다
    iid = int(data.get("issue_id") or change["issue_id"])
    before = askcopy.row(conn, iid)
    vals = (iid, data.get("from") or "", data.get("to") or "", data.get("state") or "", data.get("due_at") or "",
            int(data.get("back_count") or 0), json.dumps(data.get("items") or [], ensure_ascii=False),
            data.get("visible") or "all", json.dumps(data.get("viewers") or [], ensure_ascii=False),
            data.get("sent_at") or "", data.get("turned_at") or "", json.dumps(data.get("files") or [], ensure_ascii=False))
    cols = ("issue_id", "from_login", "to_login", "state", "due_at", "back_count", "items", "visible", "viewers",
            "sent_at", "turned_at", "files")
    sets = ", ".join(f"{c}=excluded.{c}" for c in cols[1:])
    conn.execute(f"INSERT INTO team_ask({', '.join(cols)}) VALUES({', '.join('?' for _ in cols)})"
                 f" ON CONFLICT(issue_id) DO UPDATE SET {sets}", vals)
    _see(ctx, "team_ask", iid)
    # 공이 넘어온 요청이면 알림 하나를 쌓는다 — 내 쓰기가 되돌아온 줄(`by == me`)과 바뀐 것 없는 다시 받기는 쌓지 않는다.
    # 이슈·결정 줄이 같은 묶음에서 먼저 오든 나중에 오든 그쪽 알림은 `run_after` 가 요청 번호로 막는다(M-3, 설계서 7.2).
    now = askcopy.row(conn, iid)
    if ctx is not None and (change.get("by") or "") != ctx.me and (
            before is None or (before["state"], before["turned_at"]) != (now["state"], now["turned_at"])):
        ctx.after.append(("ask_turn", iid, before["state"] if before else None, now["state"]))
    return before


# ── 레포·프로젝트 부딪힘(판 E 3.6) ────────────────────────────────────

def _conflict(conn, kind, key, rule, detail):
    conn.execute("INSERT INTO team_conflict(kind, key, rule, detail, at) VALUES(?, ?, ?, ?, ?)"
                 " ON CONFLICT(kind, key) DO UPDATE SET rule=excluded.rule, detail=excluded.detail, at=excluded.at",
                 (kind, key, rule, detail, _now()))


def _clear_conflict(conn, kind, key):
    conn.execute("DELETE FROM team_conflict WHERE kind=? AND key=?", (kind, key))


def _enabled(row):
    return 0 if row.get("enabled") in (0, False, "0") else 1


def _update_repo_team_cols(conn, key, row):
    """이미 팀 레포 — 서버가 정하는 칸만 갱신한다. 머지에 닿는 칸(`base` 등)은 로컬 값이다."""
    conn.execute("UPDATE repo SET label=?, github=?, project_id=?, enabled=?, updated=? WHERE key=?",
                 (row.get("label") or "", row.get("github") or "", _team_project_id(conn, row.get("project")),
                  _enabled(row), _now(), key))


def _adopt_repo(conn, key, row):
    """ㄱ — 개인 레포를 입양한다. 서버 값으로 쓰는 칸은 `team`·`label`·`project_id`·`enabled` 뿐이다(`updated` 는
    지금 시각). `base`·`manifest_path`·체크아웃 묶기·`merge_redirect`·실행기 칸은 로컬 값을 둔다."""
    conn.execute("UPDATE repo SET team=1, label=?, project_id=?, enabled=?, updated=? WHERE key=?",
                 (row.get("label") or "", _team_project_id(conn, row.get("project")), _enabled(row), _now(), key))


def _insert_team_repo(conn, row):
    now = _now()
    conn.execute("INSERT INTO repo(key, label, github, base, project_id, enabled, team, created, updated)"
                 " VALUES(?, ?, ?, ?, ?, ?, 1, ?, ?)",
                 (row["key"], row.get("label") or "", row.get("github") or "", row.get("base") or "",
                  _team_project_id(conn, row.get("project")), _enabled(row), now, now))


def reconcile_repo(conn, row):
    """팀 레포 한 줄을 로컬에 맞춘다 → 고른 규칙 글자. ㄱ 같은 키·같은 GitHub(대소문자 무시) — 입양.
    ㄴ 같은 키·다른 GitHub — 바꾸지 않고 적는다(그 키의 팀 이슈 발사는 3.9 문턱이 거절한다). ㄷ 다른 키·같은
    GitHub — 팀 행을 새로 넣고 개인 행은 두며 적는다. 이미 팀 행이면 `same`, 아무것도 없으면 `new`."""
    key, gh = row["key"], (row.get("github") or "")
    same_key = conn.execute("SELECT * FROM repo WHERE key=?", (key,)).fetchone()
    same_gh = conn.execute("SELECT * FROM repo WHERE lower(github)=lower(?) AND key<>?",
                           (gh, key)).fetchone() if gh else None
    if same_key and same_key["team"] == 1:
        _update_repo_team_cols(conn, key, row)
        return "same"
    if same_key and (same_key["github"] or "").lower() == gh.lower():
        _adopt_repo(conn, key, row)
        _clear_conflict(conn, "repo", key)
        return "ㄱ"
    if same_key:
        _conflict(conn, "repo", key, "ㄴ",
                  f"팀 레포 {key}({gh}) 가 이 PC 의 개인 레포 {key}({same_key['github']}) 와 키가 같다")
        return "ㄴ"
    _insert_team_repo(conn, row)
    if same_gh:
        _conflict(conn, "repo", key, "ㄷ", f"팀 레포 {key} 와 개인 레포 {same_gh['key']} 가 같은 GitHub {gh} 다")
        return "ㄷ"
    _clear_conflict(conn, "repo", key)
    return "new"


def reconcile_project(conn, row):
    """팀 프로젝트 한 줄을 로컬에 맞춘다 → 고른 규칙 글자. 같은 키의 팀 프로젝트면 칸을 갱신(`same`), 같은 키의 개인
    프로젝트면 ㄹ(바꾸지 않고 적는다 — 입양 전에는 팀 이슈의 그 연결을 묶지 않는다), 없으면 `team=1` 로 넣고, 이름만
    같은 다른 프로젝트가 있으면 ㅁ(둘 다 두고 정보 줄만), 아니면 `new`."""
    key, name = row["key"], row.get("name") or ""
    now = _now()
    same_key = conn.execute("SELECT * FROM project WHERE key=?", (key,)).fetchone()
    if same_key and same_key["team"] == 1:
        conn.execute("UPDATE project SET name=?, state=?, brief=?, updated=? WHERE key=?",
                     (name, row.get("state") or "active", row.get("brief") or "", now, key))
        return "same"
    if same_key:
        _conflict(conn, "project", key, "ㄹ",
                  f"팀 프로젝트 {key} 가 이 PC 의 개인 프로젝트 {key} 와 키가 같다 — 입양 전에는 팀 이슈의 연결을 묶지 않는다")
        return "ㄹ"
    conn.execute("INSERT INTO project(key, name, state, brief, created, updated, team) VALUES(?, ?, ?, ?, ?, ?, 1)",
                 (key, name, row.get("state") or "active", row.get("brief") or "", now, now))
    other = conn.execute("SELECT key FROM project WHERE name=? AND key<>?", (name, key)).fetchone()
    if other:
        _conflict(conn, "project", key, "ㅁ", f"팀 프로젝트 {key} 와 이 PC 의 프로젝트 {other['key']} 가 이름({name})이 같다")
        return "ㅁ"
    _clear_conflict(conn, "project", key)
    return "new"


def adopt_project(conn, row):
    """ㄹ 부딪힘의 개인 프로젝트를 팀 프로젝트로 입양한다(판 E 3.6, `watchdog team adopt-project`) → `{"id",
    "brief_changed"}`. `row` 는 서버 `GET /projects` 의 한 줄(`key`·`name`·`state`·`brief`).

    **이 모듈에서 유일하게 스스로 커밋하고 `teamschema.applying` 밖에서 부르는 함수다.** 사람 명령이고, 브리프를
    `tracker.brief_set` 으로 넣어 옛 브리프가 판본 기록에 남게 하는데 그 함수가 커밋한다. `project` 표에는 `team_`
    트리거가 없어 보낼 칸 메아리가 생기지 않으니 표지가 필요 없다. 로컬 행의 `id`·판본·마일스톤·첨부·`branch`·
    `default_repo` 같은 로컬 칸은 그대로 두고 `team=1`, 이름·상태·브리프만 서버 값으로 바꾼다. 부딪힘 줄을 지우고
    `team.resync='1'` 을 세운다 — 입양 전에 묶지 않았던 팀 이슈의 연결은 처음부터 다시 받기(`teampull.resync`)가 묶는다.

    로컬 행이 없거나 이미 팀이면 `ValueError`(아무것도 안 바꾼다). 예외면 되돌리고 다시 던진다."""
    import tracker  # 함수 안 — 맨 위는 가볍게 둔다
    key = row["key"]
    cur = conn.execute("SELECT id, team FROM project WHERE key=?", (key,)).fetchone()
    if cur is None:
        raise ValueError(f"이 PC 에 프로젝트 {key} 가 없다 — 다음 받기가 팀 프로젝트로 넣는다")
    if cur["team"] == 1:
        raise ValueError(f"이미 팀 프로젝트다: {key}")
    pid = cur["id"]
    state = row.get("state") if row.get("state") in tracker.PROJECT_STATES else "active"
    now = _now()
    try:
        conn.execute("UPDATE project SET team=1, name=?, state=?, updated=? WHERE id=?",
                     (row.get("name") or "", state, now, pid))
        _clear_conflict(conn, "project", key)
        conn.execute("INSERT INTO setting(key, value, updated) VALUES('team.resync', '1', ?)"
                     " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated", (now,))
        changed = tracker.brief_set(conn, pid, row.get("brief") or "", note="팀 프로젝트로 입양 — 서버 브리프",
                                    author="team")                                # 바뀌면 여기서 커밋한다
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"id": pid, "brief_changed": bool(changed)}


# ── 변경 한 줄 ────────────────────────────────────────────────────────

def _issue_of(conn, iid):
    return conn.execute("SELECT title, assignee FROM issue WHERE id=?", (iid,)).fetchone()


def _decision_text(conn, row):
    """결정 알림 본문 — `issues.handle_log` 와 같게 그 결정 로그의 글(접두 뺀 300자). 로그가 아직 없으면 제목·본문."""
    import tracker  # 함수 안 — 맨 위는 가볍게 둔다
    log = None
    if row.get("log_id") is not None:
        log = conn.execute("SELECT text FROM issue_log WHERE id=?", (row["log_id"],)).fetchone()
    if log is not None:
        text = log["text"]
        return text[len(tracker.DECISION_PREFIX):].strip()[:300] if text.startswith(tracker.DECISION_PREFIX) \
            else text[:300]
    return f"{row.get('title') or ''}\n{row.get('body') or ''}".strip()[:300]


def _apply_issue_change(conn, change, data, ctx, by):
    iid = int(data["id"])
    old = _issue_of(conn, iid)
    written = apply_issue_row(conn, data, fields=change.get("fields") if change.get("op") != "create" else None,
                              ctx=ctx, create=change.get("op") == "create")
    new = _issue_of(conn, iid)
    if ("assignee" in written and by != ctx.me and new["assignee"] == ctx.me
            and (old is None or old["assignee"] != ctx.me)):
        ctx.after.append(("notify", f"#{iid} 담당이 나에게 넘어왔다({by})", new["title"], iid))


def _apply_log_change(conn, data, ctx, by):
    """로그 한 줄 — 남의 로그인이 낸 머지 완료 줄(`tracker.merged_log`)을 새로 넣었으면 머지 재개를 쌓는다(판 5 결함 1).
    머지 재개는 머지한 콘솔의 워커만 부르므로, 다른 PC 에서 머지된 이슈를 기다리는 내 대기자는 이 길이 없으면 영영 안
    깬다. 내 로그인이 낸 줄은 그 PC 의 워커가 이미 깨웠고(같은 로그인의 다른 PC 도 내 담당을 깨운다), 이미 있던 줄은
    보낸 내 줄이 서버 번호로 바뀌었거나 다시 받은 옛 줄이다 — 둘 다 쌓지 않는다.

    출처도 머지 워커의 것(`MERGE_WORKER_SRC` — `merge_worker.LOG_SRC` 가 늘 `batch`·`merge-worker` 로 심는다)이어야 한다 — 팀원이 손으로 친
    같은 꼴의 줄(`web`·`cli`·`session` …)이 내 대기자를 발사하지 않게(판 5 리뷰). 라벨 `merge-worker` 도 서버까지 가지만
    지금은 갈래만 본다 — 사람 손을 거르는 데는 그것으로 족하다."""
    if not apply_log_row(conn, data, ctx) or by == ctx.me or data.get("src_kind") != MERGE_WORKER_SRC:
        return
    import tracker  # 함수 안 — 맨 위는 가볍게 둔다
    got = tracker.merged_log(data.get("text"))
    if got is not None:
        ctx.after.append(("merged", int(data["issue_id"]), got[0], got[1]))


def _apply_decision_change(conn, change, data, ctx, by):
    did, iid, op = int(data["id"]), int(data["issue_id"]), change.get("op")
    before = conn.execute("SELECT state FROM issue_decision WHERE id=?", (did,)).fetchone()
    skipped = apply_decision_row(conn, data, ctx)
    if by == ctx.me:
        return
    issue = _issue_of(conn, iid)
    if issue is None or issue["assignee"] != ctx.me:
        return
    if op == "answer" and not skipped and data.get("state") == "answered" \
            and (before is None or before["state"] != "answered"):
        ctx.after.append(("resume", iid, data.get("answered_by")))
    elif op == "create" and before is None and data.get("state") == "open":
        ctx.after.append(("notify_decision", f"🧭 결정 필요: #{iid} {issue['title']}".strip(),
                          _decision_text(conn, data), iid, did))


# 아직 안 간 내 쓰기가 있으면 받은 변경을 건너뛰는 개체 — 보내기가 로컬 지금 값을 통째로 보내 나중 도착이 이긴다
# (작성자 판단 4 를 이슈 칸 밖의 통째 바꾸기·「했다」·첨부 설명에도 같게 적용한다).
_SKIP_WHEN_LIVE = {("todo", "update"): "todo", ("file", "update"): "file_meta",
                   ("issue_projects", "set"): "issue_projects", ("issue_deps", "set"): "issue_deps"}


def apply(conn, change, ctx):
    """spec 2.3 의 변경 한 줄을 넣는다(`entity`·`op`·`id`·`issue_id`·`fields`·`data`·`by`). 호출자가
    `teamschema.applying` 안에서 부른다 — 커밋하지 않는다. 모르는 개체는 건너뛴다(서버가 앞선 판이면 생길 수 있다)."""
    entity, op, data, by = change.get("entity"), change.get("op"), change.get("data") or {}, change.get("by") or ""
    live = _SKIP_WHEN_LIVE.get((entity, op))
    if live is not None:
        row_id = int(change["issue_id"]) if entity.startswith("issue_") else int(change["id"])
        if _live_line(conn, live, row_id):
            return
    if entity == "issue":
        _apply_issue_change(conn, change, data, ctx, by)
    elif entity == "log":
        _apply_log_change(conn, data, ctx, by)
    elif entity == "decision":
        _apply_decision_change(conn, change, data, ctx, by)
    elif entity == "report":
        apply_report_meta(conn, data, ctx)
    elif entity == "file":
        apply_file_meta(conn, data, ctx)
    elif entity == "todo":
        apply_todo_row(conn, data, ctx)
    elif entity == "commit":
        apply_commit_row(conn, data, ctx)
    elif entity == "issue_projects":
        apply_issue_projects(conn, int(data["issue_id"]), data.get("projects") or [])
    elif entity == "issue_deps":
        apply_issue_deps(conn, int(data["issue_id"]), data.get("deps") or [], ctx.ranges)
    elif entity == "repo":
        reconcile_repo(conn, data)
    elif entity == "project":
        reconcile_project(conn, data)
    elif entity == "person":
        if op == "delete":
            delete_person(conn, data)
        else:
            apply_person(conn, data)
    elif entity == "setting":
        apply_setting(conn, data)
    elif entity == "tjob":
        apply_tjob(conn, change, data, ctx)
    elif entity == "ask":
        apply_ask(conn, change, data, ctx)
    elif entity == "console_setting":                 # 팀 기본값·잠금(이슈 #20575) — 사본 `team.srv.cs.<키>`
        import teamset  # 함수 안 — 맨 위는 가볍게 둔다
        teamset.apply_change(conn, change, ctx)


# ── 커밋 뒤 ───────────────────────────────────────────────────────────

def _warn(what, exc):
    print(f"[teamapply] {what} 실패: {exc!r}", file=sys.stderr)


def run_after(conn, ctx):
    """커밋 뒤에 부른다 — 쌓인 할 일(결정 재개·머지 재개·알림)을 한다. 하나가 실패해도 나머지는 하고, 예외는 삼켜 stderr 에만
    남긴다(넣기는 이미 커밋됐다). `fetch` 는 받기 스레드의 몫이라 여기서는 하지 않는다.

    팀원 요청(`team_ask` 행이 있는 이슈)의 `notify`·`notify_decision`·`resume` 은 건너뛰고 `ask_turn` 이 알림 하나로 갈음한다 —
    요청 확인은 커밋 뒤라야 같은 묶음의 `ask` 줄이 이미 들어 있다. 공이 물은 사람(나)에게 돌아온 `ask_turn`(답·되물음·답하지 못함)은
    알림 뒤에 그 요청을 기다리던 이슈를 이어 간다(`batch.resume_on_ask`) — 요청 이슈를 깨우는 길은 이것 하나다."""
    try:
        import askcopy
        asks = askcopy.ask_ids(conn, [i[3] if i[0] in ("notify", "notify_decision") else i[1]
                                      for i in ctx.after if i[0] in ("notify", "notify_decision", "resume")])
    except Exception as exc:  # noqa: BLE001 — 알림 막기 조회가 실패해도 넣기는 이미 커밋됐다
        _warn("요청 알아보기", exc)
        asks = frozenset()
    for item in list(ctx.after):
        kind = item[0]
        if asks and kind in ("notify", "notify_decision", "resume") \
                and int(item[3] if kind != "resume" else item[1]) in asks:
            continue
        try:
            # 함수 안에서 싣는다 — 무거운 모듈이고 넣기 자체는 이것 없이 돈다. 싣기 실패도 아래에서 삼킨다.
            import config
            import notify
            if kind == "resume":
                import batch
                _, iid, by = item
                batch.resume_on_decision(conn, iid, by=by, source="answer")
            elif kind == "merged":
                # 남의 PC 의 머지 — 내 담당 대기자만 깨운다(`merge_waiters` 의 「내 담당만」 조건). 머지된 이슈 자신의
                # 다음 회차는 그 PC 의 워커 몫이라 깨우지 않는다(`wake_self=False`).
                import batch
                _, iid, branch, sha = item
                batch.resume_on_merge(iid, sha, branch=branch, conn=conn, wake_self=False)
            elif kind == "notify":
                _, title, body, iid = item
                # 이슈 알림이라 about="" — 손질이 `#N <이슈 제목>` 을 짓는다. gist 는 제목에서 `#N 이 ` 머리를 뺀 말(이슈 #20415 판 3)
                lead = f"#{iid} 이 "
                notify.emit_detail("team", title, body=body or "", url=f"{config.OPS_SVC_BASE}/issues/{iid}",
                                   issue_id=iid, lane="result", about="",
                                   gist=title[len(lead):] if title.startswith(lead) else title)
            elif kind == "notify_job":
                _, title, body, url, dedup = item
                import teamjobs
                about, gist = teamjobs.notice_shape(title)
                notify.emit("team", title, body=body or "", url=url, prio=4, tags=["warning"], dedup=dedup,
                            about=about, gist=gist)
            elif kind == "ask_turn":
                import askcopy
                _, iid, before, after = item
                try:
                    got = askcopy.turn_notice(conn, iid, before, after)
                    if got is not None:
                        title, body, dedup = got
                        # 제목엔 요청 번호를 단다 — 알림함이 같은 날 같은 제목을 한 줄로 접고 읽음도 함께 적어서(이슈 #1321), 번호가
                        # 없으면 같은 사람·물음 수·기한의 두 요청이 한 줄이 된다. 이슈별 묶음 안의 제목 줄(gist)은 번호 없이 둔다.
                        notify.emit_detail("team", f"#{int(iid)} {title}", body=body, url=f"{config.OPS_SVC_BASE}/issues/{iid}",
                                           issue_id=iid, lane="ask" if after in ("waiting", "asked_back") else "result", about="",
                                           gist=title, dedup=dedup)
                except Exception as exc:  # noqa: BLE001 — 알림이 깨져도 기다리던 세션은 깨운다
                    _warn("ask_turn 알림", exc)
                # 공이 물은 사람(나)에게 돌아왔다 — 이 요청을 기다리던 이슈를 이어 간다(Task 4). 요청 이슈의 `resume` 은 위에서 건너뛰었으니
                # 깨우는 길은 여기 하나다.
                r = askcopy.row(conn, iid) if after in ("answered", "asked_back", "declined") else None
                if r is not None and r["from_login"] and r["from_login"] == askcopy.me(conn):
                    import batch
                    batch.resume_on_ask(conn, iid)
                if after == "waiting":
                    try:
                        import askdraft
                        askdraft.offer_auto(conn, iid)     # 공이 내게 왔다 — 저절로 쓸지는 설정·상한이 정한다(이슈 #20494 판 3)
                    except Exception as exc:  # noqa: BLE001 — 초안은 덤이라 알림·이어 가기를 막지 않는다
                        _warn("askdraft 저절로 초안", exc)
            elif kind == "notify_decision":
                import batch
                _, title, body, iid, did = item
                # 내 결정 알림과 같은 길(대화 면을 보는 중이면 미룬다, 이슈 #20173)
                batch.push_new_decision(iid, did, title, body or title)
        except Exception as exc:  # noqa: BLE001 — 커밋 뒤 부가 일이라 넣기를 되돌리지 않는다
            _warn(kind, exc)
