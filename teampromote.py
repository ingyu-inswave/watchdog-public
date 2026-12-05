"""팀으로 올리기(이슈 #2294 판 C 3.6) — 개인 번호의 이슈를 서버의 새 팀 이슈로 올리고 옛 번호를 안내 행으로 봉한다.

올리는 이슈는 셋이다. 못 닿아 개인 번호로 만든 팀 이슈(`tracker.create` 가 `team_pending` 에 적었다), 팀 조건으로 이슈가
된 인박스 조각(`teamsync.on_idea_promoted`), 사람이 확인한 쌓인 개인 이슈. 앞 둘은 사람 확인 없이 오른다 —
`auto_pending`(동기화 스레드의 바퀴마다)과 `promote_now`(조각을 띄우기 직전). 셋째는 이슈 상세의 「팀으로 올리기」
카드(`preview` 가 수와 걸린 자리를 낸다)나 사람 터미널의 `bin/issue promote <번호> --yes` 가 콘솔의
`POST /issues/<id>/promote`(`issues.handle_promote`)로 확인하고, `refusal` 이 빈 값일 때만 `promote` 를 부른다 — 올리기
잠금(`_LOCK`)이 콘솔 프로세스 안에서만 걸리므로 콘솔 밖에서 `promote` 를 부르는 길은 두지 않는다.

**차례**(`promote`): `POST /issues`(적어 둔 같은 `op_id`·같은 바이트 — 처음 요청이 사실은 닿았으면 서버가 `replayed`
로 처음 응답을 준다) → 만들기 본문 뒤로 바뀐 칸을 고치기 한 번(`_send_edits_since`) → 로그 → 결정(+답·상태) → 리포트 →
첨부 → 할 일의 「했다」 → 팀 레포 커밋을 원래 시각과 함께 하나씩 → 옛 번호 봉하기(`migrate.seal_one`). 기록 한 행마다
`op_id` 가 `<pc>-p<옛 번호>-<표>-<옛 행 id>` 로 정해져 있어 도중에 끊겨도(`TeamPromoteBroken`) 다시 부르면 서버가 앞 행은
`replayed` 로 같은 답을 주고 이어진다(`team_pending.state='promoting'`, 받은 새 번호는 `new_id`). 옛 기록은 옛 번호에
그대로 남고 옛 번호 → 새 번호는 대응표(`migrate_map` 의 `log`·`decision`·`report`·`file`·`todo`)에 적는다. 서버가
돌려준 행은 표지 안에서 새 사본에 넣는다(띄우기가 곧바로 새 번호를 쓴다) — 나머지는 받기가 들인다.

**한 번에 하나.** 몸통은 모듈 잠금(`_LOCK`) 안에서 돈다 — 요청 스레드의 `promote_now` 와 동기화 스레드의 `auto_pending`
이 겹치면 낡은 줄을 보고 두 번 만들 수 있다. 잠금 안에서 줄을 다시 읽어 잡고, 이미 봉한 이슈면 요청 없이 그 새 번호다.

**막힘.** 끊김·5xx·거절·다시 받기·호출자 트랜잭션은 다음에 다시 한다(줄은 `wait`). 그 밖의 거절(영구 4xx, 응답 꼴이
틀림, 옛 본문 파일이 없음)은 같은 요청을 다시 보내도 같으므로 줄을 `held`(오류 글과 함께)로 막고 한 번 알린다.

서버로 쓰는(GET 아닌) 요청은 모두 `teamsync.remote_first` 를 지나고, 요청은 `teampush.build_request` 가 짓는다."""
import hashlib
import json
import os
import re
import sys
import threading

import issue_file
import issue_report
import migrate
import teamapply
import teampush
import teamrange
import teamschema
import teamsync
import tracker

AUTO_LIMIT = 5                                    # 자동 올리기가 한 바퀴에 손대는 줄
RETRY_REASONS = ("net", "down", "refused", "resync", "in_tx")   # 다음 바퀴에 다시 — 줄은 `wait`
_STR_FIELDS = ("title", "body", "state", "prio", "kind", "end_kind", "owner", "launch_model", "launch_effort",
               "assignee")


class TeamPromoteBroken(RuntimeError):
    """올리기가 도중에 끊겼다 — 다시 부르면 이어진다. `reason` 은 `teamsync.Remote.reason` 의 갈래(`"net"`·`"down"`·
    `"http"` …) 또는 `"local"`(옛 본문 파일을 못 읽었다)."""

    def __init__(self, message, reason="http"):
        super().__init__(message)
        self.reason = reason


def _warn(what, exc=""):
    print(f"[teampromote] {what} {exc}".rstrip(), file=sys.stderr)


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _ctx(conn):
    return teamapply.Ctx(ranges=teamrange.ranges_of(conn) or {}, me=teamsync.login(conn), after=[])


# ── 만들기 본문과 고치기 ──────────────────────────────────────────────

def _norm(name, value):
    """칸 값의 견줄 꼴 — 만들기 본문(`tracker.create` 의 팀 길이 지은 것 포함)과 지금 행을 같은 꼴로."""
    if name == "tags":
        return tracker.norm_tags(value or "")
    if name in ("due", "size"):
        return value or None
    if name == "parent_id":
        return int(value) if value is not None else None
    return value if value is not None else ""


def _fields(conn, row):
    """이슈 행 → 서버 이슈 칸 사전(함께 쓰는 칸 전부). 개인 번호 부모는 `None`(작성자 판단 9)."""
    out = {f: _norm(f, row.get(f)) for f in teamschema.SHARED_ISSUE_FIELDS}
    for f in _STR_FIELDS:
        out[f] = out[f] or ""
    if out["parent_id"] is not None and not teamrange.is_team_id(conn, "issue", out["parent_id"]):
        out["parent_id"] = None
    return out


def _create_body(conn, iid, *, op_id, promoted_from=None):
    """`POST /issues` 의 본문 글 — 그 이슈의 지금 칸, 팀 프로젝트 키(`teamsync.create_body`), 출처 `sync`. 사람 확인
    올리기와 조각 올리기는 `promoted_from`(옛 번호)을 싣는다 — 못 닿아 만든 팀 이슈의 자동 올리기는 적어 둔 본문을 그대로
    다시 보내므로 이 함수를 부르지 않는다(계획 8절 갈림 ⑥). 본문은 얼려 두고 같은 바이트로 다시 보낸다."""
    row = tracker.get(conn, iid)
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=? ORDER BY rowid",
                                       (iid,))]
    raw = teamsync.create_body(conn, _fields(conn, row), pids, (teampush.SRC["kind"], teampush.SRC["detail"]),
                               op_id=op_id)
    obj = json.loads(raw)
    if promoted_from is not None:
        obj["promoted_from"] = int(promoted_from)
    return _dumps(obj)


def _send(conn, req, what, *, ok_codes=()):
    """요청 하나를 서버 먼저로 → 응답 사전. 실패면 `TeamPromoteBroken`(갈래는 `remote_first` 의 `reason`).
    `ok_codes` 의 `(코드, error)` 는 받아들인다(이미 답한 결정 등)."""
    r = teamsync.remote_first(conn, req.method, req.path, op_id=_op_of(req), json_bytes=req.json_bytes,
                              data=req.data, ctype=req.ctype, query=req.query, blob=req.blob)
    body = r.body if isinstance(r.body, dict) else {}
    if r.ok and isinstance(r.body, dict):
        return body
    if not r.ok and (r.code, body.get("error")) in ok_codes:
        return body
    detail = f"{r.code} {body.get('error', '')} {body.get('message', '')}".strip() if r.code else r.reason
    raise TeamPromoteBroken(f"{what}: {detail}", r.reason or "http")


def _need(resp, key, what):
    """응답의 행 하나 — 없거나 꼴이 틀렸으면 `TeamPromoteBroken`(다시 보내도 같은 답이라 막는다)."""
    row = resp.get(key)
    if not isinstance(row, dict) or "id" not in row:
        raise TeamPromoteBroken(f"{what}: 응답 꼴이 틀렸다({key} 없음)")
    return row


def _op_of(req):
    if req.json_bytes is not None:
        return json.loads(req.json_bytes)["op_id"]
    return (req.query or {}).get("op_id", "")


def _send_create(conn, iid, op, body):
    """만들기를 보내 새 번호를 받는다 — 서버 행을 새 사본으로 넣고(표지 안) 옛 이슈의 순서(`rank`)와 로컬 프로젝트
    연결을 잇고, `team_pending.new_id` 를 적어 한 커밋. 실패면 `TeamPromoteBroken`."""
    req = teampush.Request("POST", "/issues", json_bytes=body.encode("utf-8"))
    row = _need(_send(conn, req, "팀 이슈 만들기"), "issue", "팀 이슈 만들기")
    new_id = int(row["id"])
    old = tracker.get(conn, iid) or {}
    with teamschema.applying(conn, "promote"):
        _refuse_if_left(conn)
        teamapply.apply_issue_row(conn, row, ctx=_ctx(conn))
        conn.execute("UPDATE issue SET rank=? WHERE id=? AND rank IS NULL", (old.get("rank"), new_id))
        conn.execute("INSERT OR IGNORE INTO issue_project(issue_id, project_id)"
                     " SELECT ?, project_id FROM issue_project WHERE issue_id=?", (new_id, iid))
        conn.execute("UPDATE team_pending SET new_id=? WHERE issue_id=?", (new_id, iid))
    return new_id


def _send_edits_since(conn, iid, new_id):
    """만들기 본문 뒤로 바뀐 칸(Review Focus 4) — 지금 로컬 행과 얼린 본문의 `fields` 를 칸마다 견주어 다른 함께 쓰는
    칸만 `POST /issues/<새 번호>` 한 번(`op_id` = `<pc>-p<옛 번호>-edit-<새 번호>-<본문 sha256 앞 8자>`). 다른 칸이
    없으면 부르지 않는다."""
    pend = conn.execute("SELECT body FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    row = tracker.get(conn, iid)
    if pend is None or row is None:
        return
    sent = json.loads(pend["body"]).get("fields") or {}
    now = _fields(conn, row)
    diff = {f: v for f, v in now.items() if _norm(f, sent.get(f)) != v}
    if not diff:
        return
    # op_id 에 고칠 본문의 지문을 붙인다 — 같은 본문의 다시 보내기는 서버가 `replayed` 로 받고, 끊긴 사이 옛 이슈가 또
    # 바뀌어 본문이 달라지면 새 쓰기다(고정 op_id 면 409 `op_conflict` 로 영영 막힌다).
    probe = teampush.build_request(conn, "issue", {"issue_id": new_id, "fields": diff}, op_id="")
    mark = hashlib.sha256(probe.json_bytes).hexdigest()[:8]
    req = teampush.build_request(conn, "issue", {"issue_id": new_id, "fields": diff},
                                 op_id=f"{teamsync.pc(conn)}-p{iid}-edit-{new_id}-{mark}")
    resp = _send(conn, req, "만든 뒤 바뀐 칸 보내기")
    if isinstance(resp.get("issue"), dict):
        with teamschema.applying(conn, "promote"):
            _refuse_if_left(conn)
            teamapply.apply_issue_row(conn, resp["issue"], fields=resp.get("fields"), ctx=_ctx(conn))


# ── 기록 ──────────────────────────────────────────────────────────────

def _rows(conn, sql, *args):
    return [dict(r) for r in conn.execute(sql, args)]


def _children(conn, iid):
    """보낼 기록 `[(표, 행들)]` — 로그 → 결정 → 리포트 → 첨부 → 할 일(「했다」만) → 팀 레포 커밋, 표 안은 `id` 차례.
    「팀 조건이 됐다」 로그는 그 개인 이슈의 안내라 보내지 않고, 개인 레포의 커밋은 「남길 커밋」이라 보내지 않는다."""
    logs = [r for r in _rows(conn, "SELECT * FROM issue_log WHERE issue_id=? ORDER BY id", iid)
            if r["text"] != teamsync.GAINED_LOG]
    commits = [r for r in _rows(conn, "SELECT * FROM issue_commit WHERE issue_id=? ORDER BY id", iid)
               if teampush._team_commit(conn, {"row_id": r["id"]})]
    return [("log", logs),
            ("decision", _rows(conn, "SELECT * FROM issue_decision WHERE issue_id=? ORDER BY id", iid)),
            ("report", _rows(conn, "SELECT * FROM issue_report WHERE issue_id=? ORDER BY id", iid)),
            ("file", _rows(conn, "SELECT * FROM issue_file WHERE issue_id=? ORDER BY id", iid)),
            ("todo", _rows(conn, "SELECT * FROM human_todo WHERE issue_id=? AND done_at IS NOT NULL ORDER BY id",
                           iid)),
            ("commit", commits)]


def _mapped(conn, kind, old_id):
    if old_id is None:
        return None
    try:
        r = conn.execute("SELECT new_id FROM migrate_map WHERE kind=? AND old_id=?", (kind, int(old_id))).fetchone()
    except Exception:                                   # noqa: BLE001 — 대응표가 아직 없다
        return None
    return r[0] if r is not None else None


def _read(path, what):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise TeamPromoteBroken(f"{what} 본문 파일을 못 읽는다({e.strerror or e})", "local") from None


def _put(conn, label, fn):
    """서버 행을 새 사본에 넣는다(표지 안, 한 커밋)."""
    with teamschema.applying(conn, label):
        _refuse_if_left(conn)
        fn(_ctx(conn))


def _refuse_if_left(conn):
    """서버 응답을 넣는 `applying` 몸통의 첫 줄 — 요청이 날아가는 사이 팀을 떠났으면(`leave --purge` 가 지운 팀 행을
    되살리지 않게) 되돌리고 다음에 다시 할 끊김(`"refused"`, `RETRY_REASONS`)으로 끝낸다. 줄은 `wait` 로 남는다 —
    다시 합류하면 같은 `op_id` 로 이어 올린다(판 5 리뷰, `teamsync.refuse_if_left` 와 같은 자리)."""
    if teamsync.is_left(conn):
        raise TeamPromoteBroken("팀을 떠났다 — 서버 응답을 넣지 않는다", "refused")


def _send_child(conn, iid, new_id, table, r, *, op_id):
    """기록 한 행을 새 팀 이슈에 덧붙인다 — 요청은 `teampush.build_request`(원래 시각 `at`). 성공한 행은 서버 행을 새
    사본에 넣고 대응표에 옛 → 새를 적는다. 결정은 만든 뒤 답(`answered`)이나 상태(`expired`·`dropped`·`carried`)를,
    리포트는 응답의 할 일을 로컬 할 일과 차례로 맞춰 대응표 `todo` 에 적는다(「했다」는 `todo` 표에서 보낸다)."""
    pc = teamsync.pc(conn)
    row = dict(r, issue_id=new_id)
    if table == "log":
        log = _need(_send(conn, teampush.build_request(conn, "log", row, op_id=op_id, at=r["at"]), f"로그 {r['id']}"),
                    "log", f"로그 {r['id']}")

        def put(ctx):
            teamapply.apply_log_row(conn, log, ctx)
            migrate.map_put(conn, "log", r["id"], int(log["id"]))
        _put(conn, "promote", put)
    elif table == "decision":
        lid = _mapped(conn, "log", r["log_id"])
        if lid is not None:
            row["log_id"] = lid                          # 먼저 올라간 로그에 묶는다(새 로그를 짓지 않는다)
        row["carried_from"] = _mapped(conn, "decision", r["carried_from"])
        resp = _send(conn, teampush.build_request(conn, "decision", row, op_id=op_id, at=r["created"]),
                     f"결정 {r['id']}")
        dec = _need(resp, "decision", f"결정 {r['id']}")

        def put_decision(ctx):
            if isinstance(resp.get("log"), dict):
                teamapply.apply_log_row(conn, resp["log"], ctx)
            teamapply.apply_decision_row(conn, dec, ctx)
            migrate.map_put(conn, "decision", r["id"], int(dec["id"]),
                            {"issue_id": iid, "seq_old": r["seq"], "seq_new": dec["seq"], "new_issue_id": new_id})
        _put(conn, "promote", put_decision)
        closed = ((409, "already_answered"), (409, "not_open"))
        after = None
        if r["state"] == "answered":
            after = _send(conn, teampush.build_request(
                conn, "decision_answer", {"issue_id": new_id, "seq": dec["seq"], "answer": r["answer"],
                                          "answer_opt": r["answer_opt"], "answered_by": r["answered_by"],
                                          "answered_at": r["answered_at"]},
                op_id=f"{pc}-p{iid}-decision_answer-{r['id']}"), f"결정 {r['id']} 답", ok_codes=closed)
        elif r["state"] in ("expired", "dropped", "carried"):
            after = _send(conn, teampush.build_request(
                conn, "decision_state", {"issue_id": new_id, "seq": dec["seq"], "state": r["state"],
                                         "carried_to": _mapped(conn, "decision", r["carried_to"])},
                op_id=f"{pc}-p{iid}-decision_state-{r['id']}"), f"결정 {r['id']} 상태", ok_codes=closed)
        if after is not None and isinstance(after.get("decision"), dict):
            _put(conn, "promote", lambda ctx: teamapply.apply_decision_row(conn, after["decision"], ctx))
    elif table == "report":
        row["html"] = _read(issue_report.path_for(iid, r["id"]), f"리포트 {r['id']}")
        folder = issue_report.bundle_dir(iid, r["id"])
        if os.path.isdir(folder):
            try:
                row["files"] = issue_report.collect_bundle(folder)
            except ValueError as e:
                raise TeamPromoteBroken(f"리포트 {r['id']} 묶음을 못 싣는다({e})", "local") from None
        resp = _send(conn, teampush.build_request(conn, "report", row, op_id=op_id, at=r["created"]),
                     f"리포트 {r['id']}")
        rep, todos = _need(resp, "report", f"리포트 {r['id']}"), list(resp.get("todos") or [])
        local = [t["id"] for t in _rows(conn, "SELECT id FROM human_todo WHERE report_id=? ORDER BY id", r["id"])]

        def put(ctx):
            teamapply.apply_report_meta(conn, rep, ctx)
            for t in todos:
                teamapply.apply_todo_row(conn, t, ctx)
            migrate.map_put(conn, "report", r["id"], int(rep["id"]))
            for mine, theirs in zip(local, todos):
                migrate.map_put(conn, "todo", mine, int(theirs["id"]))
        _put(conn, "promote", put)
    elif table == "file":
        row["data"] = _read(issue_file.path_for(iid, r["id"]), f"첨부 {r['id']}")
        resp = _send(conn, teampush.build_request(conn, "file", row, op_id=op_id, at=r["created"]), f"첨부 {r['id']}")
        f = _need(resp, "file", f"첨부 {r['id']}")

        def put(ctx):
            teamapply.apply_file_meta(conn, f, ctx)
            migrate.map_put(conn, "file", r["id"], int(f["id"]))
        _put(conn, "promote", put)
    elif table == "todo":
        tid = _mapped(conn, "todo", r["id"])
        if tid is None:
            return                                       # 서버에 짝이 없는 할 일(리포트가 다른 할 일을 냈다)
        resp = _send(conn, teampush.build_request(conn, "todo", {"issue_id": new_id, "id": tid,
                                                                  "done_at": r["done_at"]}, op_id=op_id),
                     f"할 일 {r['id']}")
        if isinstance(resp.get("todo"), dict):
            _put(conn, "promote", lambda ctx: teamapply.apply_todo_row(conn, resp["todo"], ctx))
    elif table == "commit":
        resp = _send(conn, teampush.build_request(conn, "commit", row, op_id=op_id), f"커밋 {r['sha']}")
        if isinstance(resp.get("commit"), dict):
            _put(conn, "promote", lambda ctx: teamapply.apply_commit_row(conn, resp["commit"], ctx))
    else:
        raise ValueError(f"모르는 기록 표다: {table!r}")


# ── 올리기 ────────────────────────────────────────────────────────────

_LOCK = threading.Lock()   # 올리기 몸통은 한 번에 하나 — 요청 스레드(`promote_now`)와 동기화 스레드(`auto_pending`)


def _sealed_id(conn, iid):
    """이미 안내 행으로 봉한 이슈면 그 새 번호, 아니면 None."""
    try:
        r = conn.execute("SELECT new_id FROM migrate_map WHERE kind=? AND old_id=?",
                         (migrate.SEAL_KIND, int(iid))).fetchone()
    except Exception:                                   # noqa: BLE001 — 대응표가 아직 없다
        return None
    return int(r[0]) if r is not None and r[0] is not None else None


def promote(conn, iid, *, first=None):
    """개인 번호 `iid` 를 새 팀 이슈로 올린다 → 새 번호. `team_pending` 줄이 있으면 그 `op_id`·본문으로(못 닿아 만든
    팀 이슈·조각 올리기), 없으면 `first`(=`(op_id, 본문)`) 또는 `<pc>-p<iid>-issue-<iid>` 와 지금 칸의 본문(`promoted_from`
    포함)으로 줄을 세운다. 이미 봉한 이슈면 요청 없이 그 새 번호(남은 줄은 지운다). 끊기면 `TeamPromoteBroken` — 다시
    부르면 이어진다. 몸통은 모듈 잠금 하나로 줄 세운다. 커밋한다(트랜잭션 밖에서 부른다)."""
    with _LOCK:
        return _promote(conn, iid, first=first, pending_only=False)


def _promote(conn, iid, *, first, pending_only):
    """`promote` 의 몸통 — 잠금 안. 줄은 여기서 다시 읽어 잡는다(부르는 쪽이 본 줄은 낡았을 수 있다 — 다른 스레드가
    그새 올리고 줄을 지웠다). `pending_only` 면 잡을 `wait`·`promoting` 줄이 없을 때 아무것도 안 하고 None."""
    sealed = _sealed_id(conn, iid)
    if sealed is not None:
        with conn:
            conn.execute("DELETE FROM team_pending WHERE issue_id=?", (iid,))
        return sealed
    pend = conn.execute("SELECT * FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    if pending_only and (pend is None or pend["state"] not in ("wait", "promoting")):
        return None
    pc = teamsync.pc(conn)
    if pend is None:
        op = f"{pc}-p{iid}-issue-{iid}"
        op, body = first or (op, _create_body(conn, iid, op_id=op, promoted_from=iid))
        with conn:
            conn.execute("INSERT INTO team_pending(issue_id, at, op_id, body, state) VALUES(?, ?, ?, ?, 'promoting')",
                         (iid, tracker._now(), op, body))
    else:
        op, body = pend["op_id"], pend["body"]
        with conn:
            conn.execute("UPDATE team_pending SET state='promoting', error='' WHERE issue_id=?", (iid,))
    new_id = pend["new_id"] if pend is not None and pend["new_id"] else _send_create(conn, iid, op, body)
    _send_edits_since(conn, iid, new_id)                 # 만들기 본문 뒤로 바뀐 칸(Review Focus 4)
    for table, rows in _children(conn, iid):             # 로그 → 결정(+답·상태) → 리포트 → 첨부 → 할 일 → 팀 레포 커밋
        for r in rows:
            _send_child(conn, iid, new_id, table, r, op_id=f"{pc}-p{iid}-{table}-{r['id']}")
    migrate.seal_one(conn, iid, new_id, f"/issues/{new_id}")
    with conn:
        conn.execute("DELETE FROM team_pending WHERE issue_id=?", (iid,))
    teamsync.request_sync()                              # 새 팀 이슈 사본은 받기로 들어온다
    return int(new_id)


def _promote_pending(conn, iid):
    """자동 올리기 한 건 — 잠금 안에서 줄을 다시 읽어 잡고 올린다 → 새 번호, 잡을 줄이 없으면 None."""
    with _LOCK:
        return _promote(conn, iid, first=None, pending_only=True)


def _broken(conn, iid, exc):
    """끊긴 올리기의 줄 — 다시 해 볼 갈래(`RETRY_REASONS`)면 `wait` 로, 아니면 `held` 로 막고 한 번 알린다."""
    held = exc.reason not in RETRY_REASONS
    with conn:
        conn.execute("UPDATE team_pending SET state=?, error=? WHERE issue_id=?",
                     ("held" if held else "wait", str(exc), iid))
    if held:
        teampush._notify(f"팀으로 올리기가 막혔다: #{iid}", f"{exc} — 서버가 받지 않아 다시 보내지 않는다", iid)
    else:
        _warn(f"#{iid} 올리기를 다음에 다시 한다", str(exc))


def _ready(conn, iid, rows):
    """올려도 되나 — 팀 조건이 사라졌으면 줄을 지우고 거짓, 산 세션이 묶였으면 거짓. 서버에 새 팀 이슈를 이미 만든
    줄(`new_id`)은 조건과 상관없이 마저 올린다 — 지우면 서버 팀 이슈는 고아로 남고 옛 번호는 봉하지 않아 둘이 된다
    (판 5 결함 5). 지우기도 `new_id IS NULL` 로 걸어 그새 다른 스레드가 `new_id` 를 적은 줄은 건드리지 않는다."""
    import sessguard  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    if not teamsync.judge_issue(conn, iid):
        with conn:
            gone = conn.execute("DELETE FROM team_pending WHERE issue_id=? AND new_id IS NULL", (iid,)).rowcount
        if gone:
            return False
    return not sessguard.live_bound(conn, iid, rows)


def _registry():
    import sessguard
    try:
        return sessguard.registry_rows()
    except sessguard.RegistryError as e:
        _warn("세션 등록부를 못 읽어 올리기를 미룬다", str(e))
        return None


def auto_pending(conn):
    """`team_pending` 의 `wait`·`promoting` 줄을 사람 확인 없이 올린다 → 올린 수(그새 다른 스레드가 올려 봉한 것도 센다). 팀 조건이 사라졌으면 줄을 지우고, 산
    세션이 묶였으면 건너뛴다(세션 등록부를 못 읽으면 모두 건너뛴다). 한 바퀴에 `AUTO_LIMIT` 건까지, 끊김 표시가 서면
    거기서 멈춘다. 동기화 스레드의 바퀴(`teamsync.run_cycle`)가 부른다."""
    lines = [r["issue_id"] for r in conn.execute(
        "SELECT issue_id FROM team_pending WHERE state IN ('wait','promoting') ORDER BY at, issue_id")]
    if not lines:
        return 0
    rows = _registry()
    if rows is None:
        return 0
    raised = tried = 0
    for iid in lines:
        if tried >= AUTO_LIMIT or not teamsync.can_talk(conn):
            break
        if not _ready(conn, iid, rows):
            continue
        tried += 1
        try:
            if _promote_pending(conn, iid) is not None:
                raised += 1
        except TeamPromoteBroken as e:
            _broken(conn, iid, e)
    return raised


def promote_now(conn, iid):
    """띄우기 직전의 올리기(인박스 조각) → 새 팀 번호, 올리지 못했으면 None(옛 번호로 띄운다 — 줄은 남아 스레드가
    올린다). 올릴 줄이 없거나 막혔으면 None. 이미 봉한 이슈면(그새 다른 스레드가 올리고 줄을 지웠다) 그 새 번호다 —
    줄만 보고 None 을 돌려주면 안내 행이 된 옛 번호로 띄운다."""
    sealed = _sealed_id(conn, iid)
    if sealed is not None:
        return sealed
    pend = conn.execute("SELECT state FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    if pend is None or pend["state"] not in ("wait", "promoting"):
        return None
    rows = _registry()
    if rows is None or not _ready(conn, iid, rows):
        return None
    try:
        return _promote_pending(conn, iid)
    except TeamPromoteBroken as e:
        _broken(conn, iid, e)
        return None


# ── 사람 확인 올리기(작업 7) ──────────────────────────────────────────

_DATA_IMG = re.compile(rb"data:image/", re.IGNORECASE)


def _unfit(conn, iid):
    """카드를 낼 이슈가 아닌 까닭(앞 세 거절) — 빈 값이면 개인 번호이고 합류했고 팀 조건이다."""
    if not teamrange.joined(conn):
        return "팀에 합류하지 않았다"
    if teamrange.is_team_id(conn, "issue", iid):
        return "이미 팀 이슈다"
    if not teamsync.judge_issue(conn, iid):
        return "팀 조건(팀 레포 태그·팀 프로젝트)이 없다"
    return ""


def offer(conn, iid):
    """이슈 상세에 「팀으로 올리기」 카드를 낼까 — 앞 세 거절이 없고 아직 안내 행으로 봉하지 않았다."""
    return not _unfit(conn, iid) and _sealed_id(conn, iid) is None


def refusal(conn, iid, *, confirmed, src, registry_rows):
    """사람 확인 올리기의 거절 까닭 — 빈 값이면 올려도 된다. 차례는 합류 → 번호대 → 팀 조건 → 확인(`confirm=1` 또는
    `--yes`) → 출처(세션이 실린 요청은 거절 — `src` 는 `tracker._src_now()` 꼴 `(kind, detail, session)`) → 산 세션.
    `registry_rows` 는 `sessguard.registry_rows()` 이고 None 이면 등록부를 못 읽은 것이다 — 세션이 끝났는지 모르므로
    통과로 치지 않는다."""
    why = _unfit(conn, iid)
    if why:
        return why
    if not confirmed:
        return "확인(confirm=1 또는 --yes)이 없다"
    kind, _detail, session = (tuple(src or ()) + ("", "", ""))[:3]
    if session or kind == "session":
        return "세션은 올리지 못한다 — 사람이 확인한다"
    import sessguard  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    if registry_rows is None:
        return "세션이 끝난 뒤 올린다 — 세션 등록부를 못 읽어 산 세션이 있는지 모른다"
    live = sessguard.live_bound(conn, iid, registry_rows)
    if live:
        return f"세션이 끝난 뒤 올린다 — {sessguard.describe(live)}"
    return ""


def _data_images(iid, rid):
    """리포트 본문의 `data:` 이미지 수 — 본문 파일을 못 읽으면 0(올리기가 그 자리에서 막혀 알린다)."""
    try:
        with open(issue_report.path_for(iid, rid), "rb") as f:
            return len(_DATA_IMG.findall(f.read()))
    except OSError:
        return 0


def _customer_rule(customers):
    """고객사 이름 규칙 `("customer", 정규식)` — 이름이 없으면 None. 낱말 경계를 두지 않는다: 한글 이름 뒤에는 조사가
    바로 붙는다(「한빛은행에서」) — `pubgate.identity_rx` 의 경계로는 그 자리를 놓친다. 긴 이름부터 맞춘다."""
    names = sorted({n.strip() for n in customers or () if n and n.strip()}, key=len, reverse=True)
    if not names:
        return None
    return "customer", re.compile("|".join(re.escape(n) for n in names), re.IGNORECASE)


def _site_customers():
    """이 site 의 고객사 이름 목록(`migrate.customer_names`) — 못 읽으면 경고 한 줄과 [](카드는 그대로 선다)."""
    try:
        return migrate.customer_names()
    except Exception as e:  # noqa: BLE001 — 목록 파일·site 를 못 읽어도 미리 보기는 선다
        _warn("고객사 이름 목록을 못 읽어 그 검사를 뺀다", str(e))
        return []


def preview(conn, iid, *, rules=None, customers=None):
    """「팀으로 올리기」 카드의 재료 — 함께 올라갈 것의 수(`_children` 이 보낼 것과 같은 셈)와 개인 값·고객사 이름이
    걸린 자리(spec 3.6). `hits` 는 `migrate.scan_issue` 그대로다. `rules` 가 None 이면 이 머신·이 site 의 규칙
    (`migrate.text_rules()`)이고, 거기에 고객사 이름 규칙(`customer`)을 더한다 — `customers` 가 None 이면 site 의 목록
    (`migrate.customer_names()`). `migrate.text_rules` 자체는 고치지 않는다: 옮기기 검사는 고객사 이름을 일부러 글에 걸지
    않는다(spec 4.3 — 업무 이슈라 당연히 있다). 올리기 카드는 사람이 보고 고르는 자리라 걸린 자리를 보인다."""
    kids = dict(_children(conn, iid))
    every = conn.execute("SELECT COUNT(*) FROM issue_commit WHERE issue_id=?", (iid,)).fetchone()[0]
    row = tracker.get(conn, iid)
    rules = list(migrate.text_rules() if rules is None else rules)
    cust = _customer_rule(_site_customers() if customers is None else customers)
    if cust is not None:
        rules.append(cust)
    return {"logs": len(kids["log"]), "decisions": len(kids["decision"]), "reports": len(kids["report"]),
            "report_data_images": sum(_data_images(iid, r["id"]) for r in kids["report"]),
            "files": len(kids["file"]), "file_bytes": sum(int(r["bytes"] or 0) for r in kids["file"]),
            "commits_send": len(kids["commit"]), "commits_keep": every - len(kids["commit"]),
            "hits": migrate.scan_issue(conn, row, rules) if row else []}
