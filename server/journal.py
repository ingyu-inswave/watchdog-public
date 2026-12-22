"""변경 일지(이슈 #2294 판 B 2.3·2.4·3.3·3.6) — 한 쓰기의 일지 행, 받기(`changes_after`), 이슈의 `sync_seq`, 행의 꼴.

서버의 모든 쓰기는 행 쓰기와 일지 행을 **한 트랜잭션**(`server.db.tx`)으로 넣는다 — 일지에 없는 변경은 생기지 않는다.
`Journal` 은 그 트랜잭션 하나에 하나다.

- **순번** `team_change.seq` 는 서버 전체에 하나다(콘솔이 묻는 것이 「내가 본 뒤로 어디서든 바뀐 것」이다).
- **묶음** `tx` 는 그 트랜잭션이 넣은 첫 일지 행의 `seq` 다. 쓰기는 `BEGIN IMMEDIATE` 로 줄을 서므로 한 묶음의 순번은
  빈틈없이 이어진다 — `changes_after` 가 묶음을 페이지 경계에서 가르지 않고 끝까지 싣는 근거다.
- **`sync_seq`** — 이슈를 건드린 일지 행(덧붙는 행 포함)마다 그 이슈 행의 `sync_seq` 를 그 순번으로 올린다. `data` 는
  올린 **뒤**에 읽으므로 이슈 행의 `data.sync_seq` 는 제 순번과 같다.
- **누가·어디서·어느 칸을** — `by_login`·`via`(쓰기 요청의 `src.kind`)·`fields` 에 남는다(3.6 「칸을 고친 사람」의 자리).

행의 꼴(`issue_row`·`decision_row`…)은 2.3 「행의 칸」 그대로다 — 일지의 `data`, 이슈 읽기, 쓰기 응답이 같은 함수를 쓴다.
칸이 늘거나 줄면 `tests/test_server_api_contract.py` 가 빨개진다."""
import json

import tracker

# 2.3 「행의 칸」 — 순서까지 계약에 적힌 그대로다.
ISSUE_COLS = ("id", "title", "body", "state", "prio", "kind", "size", "tags", "due", "end_kind", "owner",
              "launch_model", "launch_effort", "parent_id", "assignee", "created_login", "closed_login",
              "created", "updated", "done_at", "src_kind", "src_detail", "sync_seq")
DECISION_COLS = ("id", "issue_id", "seq", "log_id", "title", "body", "options", "default_opt", "default_note",
                 "step", "state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login",
                 "created", "carried_from", "carried_to")
REPORT_COLS = ("id", "issue_id", "title", "bytes", "created", "verdict", "commit_sha", "no_change_reason",
               "sha256", "bundle_files", "bundle_bytes")
FILE_COLS = ("id", "issue_id", "name", "bytes", "created", "note", "evidence", "sha256")
TODO_COLS = ("id", "issue_id", "report_id", "label", "text", "created", "done_at", "done_login")
COMMIT_COLS = ("id", "issue_id", "sha", "subject", "at", "branch", "source", "gh_repo", "recorded")
LOG_KEYS = ("id", "issue_id", "at", "text", "by", "src_kind", "src_detail")
# 팀 주기 작업(이슈 #20223 판 3, `server/tjobs.py`) — 일지 `tjob` 행의 `data` 와 그 안의 일정 하나.
TJOB_COLS = ("id", "repo", "key", "name", "unit", "timeout_s", "note", "enabled", "last_result", "last_at", "prev_result",
             "missed_slot", "schedules", "created_at", "updated_at")
TJOB_SCHED_COLS = ("id", "dow", "at", "every_min", "enabled")
# 팀 기본값·잠금(이슈 #20575, `server/console_settings.py`) — 일지 `console_setting` 행의 `data`(`delete` 의 `data` 는 풀린 행 그대로).
CONSOLE_SETTING_COLS = ("key", "value", "mode", "label", "shown", "note", "by", "updated")
CHANGE_KEYS = ("seq", "tx", "at", "by", "via", "entity", "op", "id", "issue_id", "fields", "data")

ENTITIES = ("issue", "log", "decision", "report", "file", "todo", "commit", "issue_projects", "issue_deps",
            "project", "repo", "setting", "person", "tjob", "ask", "console_setting")


# ── 행의 꼴 ───────────────────────────────────────────────────────────

def _pick(row, cols):
    return {c: row[c] for c in cols} if row is not None else None


def issue_row(conn, iid):
    return _pick(conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone(), ISSUE_COLS)


def decision_row(conn, did):
    r = conn.execute("SELECT * FROM issue_decision WHERE id=?", (did,)).fetchone()
    if r is None:
        return None
    out = _pick(r, DECISION_COLS)
    out["options"] = tracker.decision_options(r)
    return out


def report_row(conn, rid):
    return _pick(conn.execute("SELECT * FROM issue_report WHERE id=?", (rid,)).fetchone(), REPORT_COLS)


def file_row(conn, fid):
    return _pick(conn.execute("SELECT * FROM issue_file WHERE id=?", (fid,)).fetchone(), FILE_COLS)


def todo_row(conn, tid):
    return _pick(conn.execute("SELECT * FROM human_todo WHERE id=?", (tid,)).fetchone(), TODO_COLS)


def commit_row(conn, cid):
    return _pick(conn.execute("SELECT * FROM issue_commit WHERE id=?", (cid,)).fetchone(), COMMIT_COLS)


def log_authors(conn, ids):
    """로그 id → 그 줄을 쓴 사람의 아이디(일지의 `log` `append` 행). 서버를 거치지 않은 줄은 ''."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {int(r["entity_id"]): r["by_login"] for r in conn.execute(
        f"SELECT entity_id, by_login FROM team_change WHERE entity='log' AND op='append' AND entity_id IN ({marks})",
        [str(i) for i in ids])}


def log_row(conn, lid, by=None):
    r = conn.execute("SELECT * FROM issue_log WHERE id=?", (lid,)).fetchone()
    if r is None:
        return None
    if by is None:
        by = log_authors(conn, [lid]).get(int(lid), "")
    return {"id": r["id"], "issue_id": r["issue_id"], "at": r["at"], "text": r["text"], "by": by,
            "src_kind": r["src_kind"], "src_detail": r["src_detail"]}


def issue_project_keys(conn, iid):
    return [r["key"] for r in conn.execute(
        "SELECT p.key FROM project p JOIN issue_project ip ON ip.project_id=p.id WHERE ip.issue_id=? ORDER BY p.key",
        (iid,))]


def issue_dep_ids(conn, iid):
    return [r[0] for r in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=? ORDER BY dep_id", (iid,))]


def project_row(conn, key):
    r = conn.execute("SELECT key, name, state, brief FROM project WHERE key=?", (key,)).fetchone()
    return dict(r) if r is not None else None


def repo_row(conn, key):
    r = conn.execute("SELECT r.key, r.label, r.github, r.base, COALESCE(p.key, '') AS project, r.enabled"
                     " FROM repo r LEFT JOIN project p ON p.id=r.project_id WHERE r.key=?", (key,)).fetchone()
    return dict(r) if r is not None else None


def person_row(conn, login):
    r = conn.execute("SELECT github_login AS login, name, disabled FROM user"
                     " WHERE kind='person' AND github_login=? COLLATE NOCASE", (login,)).fetchone()
    return dict(r) if r is not None else None


def tjob_row(conn, job_id):
    """팀 작업 하나 — 작업·일정·끝난 결과(`prev_result` 는 바로 앞 끝난 결과, `missed_slot` 은 마지막 놓침 기록의 끊김 첫 차례 —
    콘솔 놓침 알림 키). 도는 중 상태(`running_since`·`run_now_at`)와 일정의 `last_slot` 은 일지에 바뀜이 실리지 않으므로 싣지 않는다."""
    r = conn.execute("SELECT * FROM tjob WHERE id=?", (job_id,)).fetchone()
    if r is None:
        return None
    scheds = conn.execute(f"SELECT {', '.join(TJOB_SCHED_COLS)} FROM tjob_sched WHERE job_id=? ORDER BY id", (job_id,))
    return {"id": r["id"], "repo": r["repo_key"], "key": r["job_key"], "name": r["name"], "unit": r["unit"],
            "timeout_s": r["timeout_s"], "note": r["note"], "enabled": r["enabled"], "last_result": r["last_result"],
            "last_at": r["last_at"], "prev_result": r["prev_result"], "missed_slot": r["missed_slot"],
            "schedules": [dict(s) for s in scheds],
            "created_at": r["created_at"], "updated_at": r["updated_at"]}


def ask_row(conn, iid):
    """보낸 요청 하나 — `ask` 행과 달린 파일 줄(본문은 안 싣는다, 기한 `expires` 는 끈 뒤에도 남는다). 요청이 아니면 None."""
    r = conn.execute("SELECT * FROM ask WHERE issue_id=?", (iid,)).fetchone()
    if r is None:
        return None
    files = [{"id": f["id"], "name": f["name"], "bytes": f["bytes"], "expires": f["expires"]}
             for f in conn.execute("SELECT id, name, bytes, expires FROM ask_file WHERE issue_id=? ORDER BY id", (iid,))]
    return {"issue_id": r["issue_id"], "from": r["from_login"], "to": r["to_login"], "state": r["state"],
            "due_at": r["due_at"], "back_count": r["back_count"], "items": json.loads(r["items"] or "[]"),
            "visible": r["visible"], "viewers": json.loads(r["viewers"] or "[]"), "sent_at": r["sent_at"],
            "turned_at": r["turned_at"], "files": files}


def setting_row(conn, key):
    r = conn.execute("SELECT key, value FROM setting WHERE key=?", (key,)).fetchone()
    return dict(r) if r is not None else None


def console_setting_row(conn, key):
    """팀 기본값·잠금 한 칸 — `console_setting` 행. 없으면 None."""
    return _pick(conn.execute("SELECT * FROM console_setting WHERE key=?", (key,)).fetchone(), CONSOLE_SETTING_COLS)


# ── 쓰기 ──────────────────────────────────────────────────────────────

class Journal:
    """한 쓰기 트랜잭션의 일지. `tx()` 안에서 만들고 그 안에서만 `add` 한다."""

    def __init__(self, conn, *, user_id, login, via):
        self.conn, self.user_id, self.login, self.via = conn, user_id, login, via or ""
        self.tx = None
        self.seqs = []

    @property
    def last(self):
        return self.seqs[-1] if self.seqs else None

    def add(self, entity, op, entity_id, *, issue_id=None, fields=(), data):
        """일지 한 행 → 순번. `data` 는 사전이거나, `sync_seq` 를 올린 **뒤**의 행을 읽을 함수다(이슈 행이 제 순번을
        싣게). `server.` 로 시작하는 설정 키는 팀 설정이 아니라 싣지 않는다(3.4) — 부르는 쪽이 거르지 않아도 여기서 막는다."""
        if entity not in ENTITIES:
            raise ValueError(f"모르는 일지 개체: {entity!r}")
        if entity == "setting" and str(entity_id).startswith("server."):
            raise ValueError(f"서버 키는 일지에 쓰지 않는다: {entity_id}")
        conn = self.conn
        cur = conn.execute(
            "INSERT INTO team_change(tx, at, by_user, by_login, via, entity, op, entity_id, issue_id, fields, data)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}')",
            (self.tx or 0, tracker._now(), self.user_id, self.login, self.via, entity, op, str(entity_id),
             issue_id, json.dumps(list(fields), ensure_ascii=False)))
        seq = cur.lastrowid
        if self.tx is None:
            self.tx = seq
            conn.execute("UPDATE team_change SET tx=? WHERE seq=?", (seq, seq))
        if issue_id is not None:
            conn.execute("UPDATE issue SET sync_seq=? WHERE id=?", (seq, issue_id))
        value = data() if callable(data) else data
        conn.execute("UPDATE team_change SET data=? WHERE seq=?", (json.dumps(value, ensure_ascii=False), seq))
        self.seqs.append(seq)
        return seq


# ── 받기 ──────────────────────────────────────────────────────────────

def change(row):
    """일지 행 → 2.3 「변경 하나의 꼴」."""
    return {"seq": row["seq"], "tx": row["tx"], "at": row["at"], "by": row["by_login"], "via": row["via"],
            "entity": row["entity"], "op": row["op"], "id": row["entity_id"], "issue_id": row["issue_id"],
            "fields": json.loads(row["fields"] or "[]"), "data": json.loads(row["data"] or "null")}


def head(conn):
    return conn.execute("SELECT COALESCE(MAX(seq), 0) FROM team_change").fetchone()[0]


def changes_after(conn, after, limit, hide=None):
    """순번이 `after` 보다 큰 변경을 순번 차례로 → `(변경들, next, head, more)`. `limit` 개를 채운 뒤 마지막 행의
    묶음(`tx`)이 덜 끝났으면 그 묶음의 끝까지 더 싣는다. `next` 는 실은 마지막 순번(없으면 `after`), `more` 는
    `head > next`.

    `hide` 는 받는 사람이 못 보는 요청의 이슈 번호를 돌려주는 함수(`asks.hidden_ids`, 설계서 5.4)이거나 `None` 이다 — 그 번호의
    줄은 돌려주는 변경에서만 뺀다. **행을 다 읽은 뒤에** 부른다: 먼저 읽으면 그 사이에 올라온 비공개 요청의 줄이 목록엔 없는 채
    행에만 실려 한 번 새고 커서가 지나간다. 나중에 읽으면 읽은 행의 요청은 반드시 목록에 든다. 요청 줄(`ask`)은 `issue_id` 가 비어도
    `entity_id`(이슈 번호)로 한 번 더 거른다.
    `next`·`more` 는 거르기 **전** 행으로 정한다. 거른 뒤로 재면 거른 줄만 있는 쪽에서 `next` 가 안 나아가 받기가 멈추고, 거른
    줄의 개수로 숨은 줄이 있음이 드러난다."""
    rows = list(conn.execute("SELECT * FROM team_change WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit)))
    if rows:
        last = rows[-1]
        rows += list(conn.execute("SELECT * FROM team_change WHERE tx=? AND seq > ? ORDER BY seq",
                                  (last["tx"], last["seq"])))
    h = head(conn)
    nxt = rows[-1]["seq"] if rows else after
    hidden = hide() if hide else frozenset()
    hidden_text = {str(i) for i in hidden}       # `entity_id` 는 글자 칸이다
    return [change(r) for r in rows if r["issue_id"] not in hidden
            and not (r["entity"] == "ask" and r["entity_id"] in hidden_text)], nxt, h, h > nxt
