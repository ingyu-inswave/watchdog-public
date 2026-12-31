"""보내기(이슈 #2294 판 C 3.4·3.5) — 보낼 칸(`sync_outbox`) 줄을 서버로 보내고, 응답으로 로컬 사본을 맞추고, 임시 번호의
행을 서버 번호로 바꿔 단다.

- **차례.** 줄은 이슈마다 `id` 차례로 간다(이슈 사이에는 차례가 없다). 같은 이슈의 `issue` 줄은 하나로 접어 바뀐 칸들의
  지금 값을 한 번에 보낸다(`fold_issue`). 같은 결정의 `decision_state` 줄, 같은 이슈의 `issue_projects`·`issue_deps`
  줄도 접는다. 다시 보내야 하면 다음 회차에 이어서 — 그 이슈의 뒤 줄은 앞 줄을 앞지르지 않는다.
- **얼리기**(갈림 F4). JSON 본문은 처음 보낼 때 접은 줄들의 맨 앞 줄 `body` 칸에 적어 두고, 응답을 못 받아 다시 보낼 때
  같은 바이트·같은 `op_id` 로 보낸다(서버의 `op_id` 지문이 날 본문 sha256 이다). 그 사이 새로 생긴 줄은 다음 접기로 간다.
- **결정 로그 붙들기**(갈림 F3). `[결정 필요]` 로그 줄은 그 로그를 가리키는 결정이 생겨 결정 요청이 그 글을 `log_text`
  로 접어 가거나 `HOLD_LOG_SEC` 초가 지날 때까지 보내지 않는다.
- **요청 짓기는 `build_request` 한 자리다** — 서버 먼저 만들기(판 C 작업 6)와 올리기도 이것을 부른다.
- **결과.** 2xx → 응답 행을 받기와 같은 넣기(`teamapply`)로 맞추고 임시 행은 바꿔 단다(`renumber_*`). 실패는
  `teamsync.on_http_fail` 이 가른다 — 끊김은 미루고, 거절·다시 받기는 멈추고, 409 `already_answered`·`not_open` 은
  서버 행으로 덮고(답 경합 알림·로그), 409 `use_ask`(팀원 요청 이슈)는 줄을 접고 그 이슈를 다시 받으며, 그 밖 4xx 는 그 줄만 `held` 로 막는다. 막힌 줄은 그 행에 기대는 뒤 줄(같은 결정의
  답·상태, 같은 첨부의 설명, 같은 리포트의 할 일)만 막는다.
- **바꿔 달기**는 `teamschema.applying` 안에서 하고 커밋하지 않는다. 디스크 파일 옮기기는 커밋 뒤에 할 일로 돌려준다.
  표지 안에서는 `team_` 트리거가 모두 꺼지므로 바꾼 행의 보낼 칸 줄은 여기서 손으로 고친다.

서버로 쓰는(GET 아닌) 요청을 내는 모듈은 이것과 `teamsync`(`remote_first`)·`teampromote` 뿐이다(`tests/test_team_triggers.py`)."""
import dataclasses
import json
import os
import sys

import issue_file
import issue_report
import migrate
import teamapply
import teamrange
import teamschema
import teamsync
import tracker

HOLD_LOG_SEC = 10                     # 결정 로그 줄을 붙드는 시간(갈림 F3)
SRC = {"kind": "sync", "detail": ""}  # 로그 밖 요청의 출처 — 보낼 칸 줄에는 쓴 출처가 남지 않는다
OCTET = "application/octet-stream"
HTML_CTYPE = "text/html"

# 바꿔 달기가 고치는 참조 칸(spec 10절) — 결정·로그·리포트·첨부 번호를 가리키는 칸. 새 칸이 생기면 시험
# (`test_reference_columns_inventory`)이 빨갛게 된다. 보낼 칸 줄(`sync_outbox.row_id`)은 entity 마다 손으로 고친다.
# 글자 속의 번호(`said_mark.mid` 의 `dec-<번호>`)는 이 목록에 못 서서 `said.renumber` 가 `did` 와 함께 고친다.
RENUMBER_REFS = frozenset({"issue_decision.log_id", "issue_decision.carried_from", "issue_decision.carried_to",
                           "human_todo.report_id", "issue_session_chat.fids", "issue_stage_log.ref",
                           "launch_ask.did", "launch_ok.did", "secret_ask.did",
                           "settled.did", "settled.flip_did", "said_mark.did", "app_answer.did"})

_LIVE = ("pending", "sending")
_FOLD_BY_ROW = ("decision_state",)                 # 같은 행의 줄을 하나로 접는다
_FOLD_BY_ISSUE = ("issue_projects", "issue_deps")  # 같은 이슈의 줄을 하나로 접는다
# 아직 안 간 줄이 있는 동안 받기가 서버 값을 건너뛰는 줄(`teamapply.pending_fields`·`_live_line`·`_SKIP_WHEN_LIVE`).
# 이 줄이 막히면 보호가 풀리지만 건너뛴 서버 값은 다시 오지 않는다 — 막을 때 서버 값을 다시 넣는다.
# `decision_state` 는 넣기가 건너뛰지 않으므로 없다.
_PROTECTS = {"issue": "issue", "decision_answer": "decision", "todo": "todo", "file_meta": "file",
             "issue_projects": "projects", "issue_deps": "deps"}


@dataclasses.dataclass
class Request:
    """요청 하나 — JSON 이면 `json_bytes`, 본문(리포트·첨부)이면 `data`·`ctype`·`query` 와 `blob=True`."""
    method: str
    path: str
    json_bytes: bytes | None = None
    data: bytes | None = None
    ctype: str | None = None
    query: dict | None = None
    blob: bool = False


class Unsendable(Exception):
    """보낼 수 없는 줄(본문 파일이 없다 등) — 그 줄을 막는다."""


class _Skip(Exception):
    """지금은 보내지 않는다 — 기대는 행이 먼저 가야 한다(줄은 그대로)."""


class _Gone(Exception):
    """줄이 가리키는 행이 없다 — 줄을 `done`(error `gone`)으로 접는다."""


def _warn(what, exc=""):
    print(f"[teampush] {what} {exc}".rstrip(), file=sys.stderr)


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _json(path, op_id, obj, src=None):
    return Request("POST", path, json_bytes=_dumps({"op_id": op_id, **obj, "src": src or SRC}))


def _ctx(conn):
    return teamapply.Ctx(ranges=teamrange.ranges_of(conn) or {}, me=teamsync.login(conn), after=[])


def _live(conn, entity, row_id):
    return conn.execute(f"SELECT 1 FROM sync_outbox WHERE entity=? AND row_id=? AND state IN {_LIVE} LIMIT 1",
                        (entity, row_id)).fetchone() is not None


def _exists(conn, table, rid):
    return conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (rid,)).fetchone() is not None


# ── 요청 짓기 ─────────────────────────────────────────────────────────

def _read(path, what):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise Unsendable(f"{what} 본문 파일을 못 읽는다({e.strerror or e})") from None


def _options(value):
    if isinstance(value, str):
        try:
            value = json.loads(value or "[]")
        except ValueError:
            value = []
    return list(value or [])


def build_request(conn, entity, row, *, op_id, at=None):
    """요청 짓기의 **유일한 자리** → `Request`. `row` 는 그 개체의 행(사전이나 `sqlite3.Row`) — 아직 행이 없는 서버 먼저
    만들기는 넣으려는 값의 사전을 넘긴다. 그때 리포트는 `html`(바이트)·`files`(묶음 `{경로: 바이트}`), 첨부는 `data`
    (바이트), 결정은 `log_text` 를 실을 수 있다(없으면 디스크·로그 행에서 읽는다). `issue` 는 `{"issue_id", "fields"}`,
    `issue_projects`·`issue_deps` 는 `{"issue_id"}`(목록은 로컬에서 읽는다, `projects`·`deps` 를 주면 그것). `at` 은
    행의 시각 칸 대신 보낼 시각이다. 보낼 수 없으면 `Unsendable`."""
    row = dict(row)
    iid = int(row["issue_id"])
    base = f"/issues/{iid}"
    if entity == "issue":
        fields = dict(row["fields"])
        if "tags" in fields:
            fields["tags"] = tracker.split_driver_tag(fields["tags"])[0]
        return _json(base, op_id, {"fields": fields})
    if entity == "log":
        return _json(f"{base}/logs", op_id, {"text": row["text"], "at": at or row.get("at")},
                     src=teamsync.wire_src(row.get("src_kind"), row.get("src_detail")))
    if entity == "decision":
        obj = {}
        src = None
        lid = row.get("log_id")
        if "log_text" in row:
            obj["log_text"] = row["log_text"]
        elif lid is not None and teamrange.is_team_id(conn, "issue_log", lid):
            obj["log_id"] = lid
        elif lid is not None:
            log = conn.execute("SELECT text, src_kind, src_detail FROM issue_log WHERE id=?", (lid,)).fetchone()
            if log is not None:
                obj["log_text"] = log["text"]
                # 서버는 요청 `src` 로 그 로그를 쓴다 — 로그 요청처럼 그 줄의 출처를 싣는다(작업 12 고침, 판 B 2.3 로그 행 칸)
                src = teamsync.wire_src(log["src_kind"], log["src_detail"])
        obj.update(title=row.get("title") or "", body=row.get("body") or "", options=_options(row.get("options")),
                   default_opt=row.get("default_opt"), default_note=row.get("default_note") or "",
                   step=row.get("step") or "", at=at or row.get("created"))
        cf = row.get("carried_from")
        if cf is not None and teamrange.is_team_id(conn, "issue_decision", cf):
            obj["carried_from"] = cf
        return _json(f"{base}/decisions", op_id, obj, src=src)
    if entity == "decision_answer":
        return _json(f"{base}/decisions/{int(row['seq'])}/answer", op_id,
                     {"answer": row.get("answer") or "", "answer_opt": row.get("answer_opt"),
                      "answered_by": row.get("answered_by") or "", "at": at or row.get("answered_at")})
    if entity == "decision_state":
        obj = {"state": row["state"]}
        ct = row.get("carried_to")
        if ct is not None:
            if not teamrange.is_team_id(conn, "issue_decision", ct):
                raise _Skip()                    # 이월한 곳의 결정이 아직 임시 — 그 결정이 먼저 간다
            obj["carried_to"] = ct
        return _json(f"{base}/decisions/{int(row['seq'])}", op_id, obj)
    if entity == "report":
        html, files = row.get("html"), row.get("files")
        if html is None:
            rid = int(row["id"])
            html = _read(issue_report.path_for(iid, rid), "리포트")
            folder = issue_report.bundle_dir(iid, rid)
            if files is None and os.path.isdir(folder):
                try:
                    files = issue_report.collect_bundle(folder)
                except ValueError as e:
                    raise Unsendable(f"리포트 묶음을 못 싣는다({e})") from None
        data, ctype = (issue_report.pack_upload(html, files), issue_report.TAR_CTYPE) if files else (html, HTML_CTYPE)
        query = {"op_id": op_id, "title": row.get("title") or "", "commit_sha": row.get("commit_sha") or "",
                 "no_change_reason": row.get("no_change_reason") or "", "at": at or row.get("created") or ""}
        return Request("POST", f"{base}/reports", data=data, ctype=ctype, query=query, blob=True)
    if entity == "file":
        data = row.get("data")
        if data is None:
            data = _read(issue_file.path_for(iid, int(row["id"])), "첨부")
        query = {"op_id": op_id, "name": row.get("name") or "", "note": row.get("note") or "",
                 "evidence": "1" if row.get("evidence") else "0", "at": at or row.get("created") or ""}
        return Request("POST", f"{base}/files", data=data, ctype=OCTET, query=query, blob=True)
    if entity == "file_meta":
        return _json(f"{base}/files/{int(row['id'])}/note", op_id,
                     {"note": row.get("note") or "", "evidence": 1 if row.get("evidence") else 0})
    if entity == "todo":
        return _json(f"/todos/{int(row['id'])}", op_id, {"done": row.get("done_at") is not None})
    if entity == "commit":
        return _json(f"{base}/commits", op_id, {k: row.get(k) or "" for k in
                                                ("sha", "subject", "at", "branch", "source", "gh_repo")})
    if entity == "issue_projects":
        keys = row.get("projects")
        if keys is None:
            keys = [r[0] for r in conn.execute(
                "SELECT p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                " WHERE ip.issue_id=? AND p.team=1 ORDER BY p.key", (iid,))]
        return _json(f"{base}/projects", op_id, {"projects": list(keys)})
    if entity == "issue_deps":
        deps = row.get("deps")
        if deps is None:
            deps = [r[0] for r in conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=? AND proposed=0"
                                               " ORDER BY dep_id", (iid,))
                    if teamrange.is_team_id(conn, "issue", r[0])]
        return _json(f"{base}/deps", op_id, {"deps": list(deps)})
    raise ValueError(f"모르는 보낼 칸 개체다: {entity!r}")


# ── 접기·얼리기 ───────────────────────────────────────────────────────

def _op_for(conn, entity, line):
    return line["op_id"] or f"{teamsync.pc(conn)}-{entity}-{line['id']}"


def fold_issue(conn, iid):
    """그 이슈의 `issue` 줄들을 접는다 → `(op_id, 본문 바이트, 줄 id 목록)`, 줄이 없으면 None. 얼린 줄이 있으면(응답을
    못 받은 앞 접기) 같은 본문·같은 `op_id` 와 그 묶음의 줄만. 아니면 줄들의 칸 합집합의 지금 값을 짓고(개인 번호
    부모는 `null`, 작성자 판단 9) 맨 앞 줄에 얼리고 모두 `sending` 으로 — 한 커밋."""
    rows = conn.execute("SELECT * FROM sync_outbox WHERE issue_id=? AND entity='issue' AND state IN ('pending','sending')"
                        " ORDER BY id", (iid,)).fetchall()
    if not rows:
        return None
    frozen = [r for r in rows if r["body"]]
    if frozen:                                   # 응답을 못 받은 앞 접기 — 같은 본문·같은 op_id 로 다시 보낸다
        op = frozen[0]["op_id"]
        ids = [r["id"] for r in rows if r["op_id"] == op]
        return op, frozen[0]["body"].encode("utf-8"), ids
    names = []
    for r in rows:
        for f in (r["fields"] or "").split(","):
            if f and f not in names:
                names.append(f)
    cur = tracker.get(conn, iid)
    if cur is None:
        return None
    vals = {f: cur[f] for f in names}
    if "parent_id" in vals and vals["parent_id"] is not None and not teamrange.is_team_id(conn, "issue", vals["parent_id"]):
        vals["parent_id"] = None                 # 작성자 판단 9
    op = _op_for(conn, "issue", rows[0])
    body = build_request(conn, "issue", {"issue_id": iid, "fields": vals}, op_id=op).json_bytes.decode("utf-8")
    ids = [r["id"] for r in rows]
    with conn:                                   # 얼리기와 sending 표시는 한 커밋
        conn.execute("UPDATE sync_outbox SET body=?, op_id=? WHERE id=?", (body, op, rows[0]["id"]))
        conn.executemany("UPDATE sync_outbox SET op_id=?, state='sending' WHERE id=?", [(op, i) for i in ids])
    return op, body.encode("utf-8"), ids


def _group(conn, line):
    """이 줄과 함께 접는 줄들(id 차례). 접지 않는 개체는 이 줄 하나."""
    entity = line["entity"]
    if entity in _FOLD_BY_ROW:
        where, key = "row_id=?", line["row_id"]
    elif entity in _FOLD_BY_ISSUE:
        where, key = "issue_id=?", line["issue_id"]
    else:
        return [line]
    return conn.execute(f"SELECT * FROM sync_outbox WHERE entity=? AND {where} AND state IN {_LIVE} ORDER BY id",
                        (entity, key)).fetchall()


_ROW_TABLE = {"log": "issue_log", "decision": "issue_decision", "decision_answer": "issue_decision",
              "decision_state": "issue_decision", "report": "issue_report", "file": "issue_file",
              "file_meta": "issue_file", "todo": "human_todo", "commit": "issue_commit"}


def _entity_row(conn, line):
    table = _ROW_TABLE.get(line["entity"])
    if table is None:
        return {"issue_id": line["issue_id"]}
    r = conn.execute(f"SELECT * FROM {table} WHERE id=?", (line["row_id"],)).fetchone()
    return dict(r) if r is not None else None


def _prepare(conn, line):
    """보낼 요청과 그것이 덮는 줄 id 목록 → `(ids, Request)`. 처음 보내면 JSON 본문을 맨 앞 줄에 얼리고 묶음의 줄을
    `sending` 으로(한 커밋), 얼린 줄이 있으면 그 바이트 그대로."""
    entity, iid = line["entity"], line["issue_id"]
    if entity == "issue":
        got = fold_issue(conn, iid)
        if got is None:
            raise _Gone()
        _op, body, ids = got
        return ids, Request("POST", f"/issues/{iid}", json_bytes=body)
    data_row = _entity_row(conn, line)
    if data_row is None:
        raise _Gone()
    group = _group(conn, line)
    frozen = [r for r in group if r["body"]]
    if frozen:
        op = frozen[0]["op_id"]
        req = build_request(conn, entity, data_row, op_id=op)
        if req.blob:
            # 리포트·첨부의 얼린 값은 쿼리 JSON 이다(서버 먼저가 적는다, 판 C 작업 6c) — 본문은 디스크의 같은 바이트
            req.query = json.loads(frozen[0]["body"])
        else:
            req.json_bytes = frozen[0]["body"].encode("utf-8")
        return [r["id"] for r in group if r["op_id"] == op], req
    op = _op_for(conn, entity, group[0])
    req = build_request(conn, entity, data_row, op_id=op)
    ids = [r["id"] for r in group]
    with conn:
        if req.json_bytes is not None:
            conn.execute("UPDATE sync_outbox SET body=? WHERE id=?", (req.json_bytes.decode("utf-8"), ids[0]))
        conn.executemany("UPDATE sync_outbox SET op_id=?, state='sending' WHERE id=?", [(op, i) for i in ids])
    return ids, req


# ── 줄 상태 ───────────────────────────────────────────────────────────
# 줄 고치기는 모두 바뀐 행 수 0 을 견딘다 — 응답을 기다리는 동안 사람이 임시 행을 지우면 트리거가 줄째 지우고,
# 받기의 `apply_commit_row` 는 같은 커밋의 `sending` 줄까지 지운다.

def _marks(ids):
    return ", ".join("?" for _ in ids)


def _mark_done(conn, ids, now_s, error=""):
    conn.execute(f"UPDATE sync_outbox SET state='done', done_at=?, error=? WHERE id IN ({_marks(ids)})",
                 (now_s, error, *ids))


def _later(conn, ids, now):
    """끊겨 다시 보낼 줄 — `tries+1`, `next_try` = 지금 + `backoff_after(tries)`."""
    with conn:
        for i in ids:
            r = conn.execute("SELECT tries FROM sync_outbox WHERE id=?", (i,)).fetchone()
            if r is None:
                continue
            tries = r["tries"] + 1
            conn.execute("UPDATE sync_outbox SET tries=?, next_try=? WHERE id=?",
                         (tries, teamsync.plus(now, teamsync.backoff_after(tries)), i))


def _notify(title, body, iid, lane=None, about="", gist=""):
    """팀 알림 한 건. 종류 `team` 의 갈래는 이상(받기 멈춤 — `_hold`)이고, 내 답이 짐 같은 결과 알림은 `lane="result"` 로 덮는다.
    `about`·`gist` 는 폰 알림 꼴의 두 칸(이슈 #20415 판 3)을 그대로 넘긴다 — 부르는 자리가 준다."""
    try:
        import config
        import notify
        notify.emit_detail("team", title, body=body or "", url=f"{config.OPS_SVC_BASE}/issues/{iid}", issue_id=iid,
                           lane=lane, about=about, gist=gist)
    except Exception as exc:  # noqa: BLE001 — 알림 실패가 보내기를 멈추지 않는다
        _warn("알림 실패", repr(exc))


def _hold(conn, line, ids, error, body=None):
    """그 줄(묶음)을 막는다 — 오류를 적고 한 번 알린다. 받기의 보호를 받던 줄이면 서버 값을 다시 넣는다(controller
    판정 1 — 보호 동안 건너뛴 서버 값은 커서가 지나 다시 오지 않는다)."""
    with conn:
        conn.execute(f"UPDATE sync_outbox SET state='held', error=? WHERE id IN ({_marks(ids)})", (error, *ids))
    iid, entity = line["issue_id"], line["entity"]
    _notify(f"팀 보내기가 막혔다: #{iid} {entity}", f"{error} — /team 에서 다시 보내기나 서버 것으로 맞추기", iid,
            about="", gist="팀 보내기가 막혔다 — 다시 보내거나 서버 것으로 맞춘다")
    key = _PROTECTS.get(entity)
    if key is None:
        return
    if isinstance(body, dict) and body.get(key) is not None:
        ctx = _ctx(conn)
        try:
            with teamschema.applying(conn, "held"):
                teamsync.refuse_if_left(conn)
                _apply_one(conn, entity, iid, body, ctx)
        except teamsync.Left:
            _warn(f"#{iid} 팀을 떠났다 — 거절 응답의 서버 값을 넣지 않는다")
            return
        teamapply.run_after(conn, ctx)
    elif not _refetch_issue(conn, iid):
        _warn(f"#{iid} 막힌 줄의 서버 값을 다시 받지 못했다 — /team 의 「버리고 서버 것으로 맞추기」로 맞춘다")


_ASK_TOLD = set()     # 이번 회차에 「안 나갔다」를 알린 요청 이슈 — 답과 그 답 로그 줄이 알림 둘이 되지 않게(`push_once` 가 비운다)


def _ask_notice(conn, line):
    """안 나간 줄을 사람에게 알려야 하나 → 알릴 글(없으면 None). 사람의 답·메모(출처 web 인 로그)·첨부만이다 — 배치·세션이 쓴 줄은 조용하다."""
    entity = line["entity"]
    if entity == "decision_answer":
        return "답이 나가지 않았다 — 팀원 요청 화면에서 답한다"
    if entity == "log":
        row = conn.execute("SELECT src_kind FROM issue_log WHERE id=?", (line["row_id"],)).fetchone()
        if row is None or row["src_kind"] != "web":
            return None
    elif entity != "file":
        return None
    return "이 글은 나가지 않았다 — 팀원 요청 화면에서 적는다"


def _on_use_ask(conn, line, ids, now_s):
    """409 `use_ask` — 서버가 팀원 요청 이슈의 일반 쓰기를 막았다(이슈 #20494). 줄을 `held` 로 세우지 않고 `done`(error `use_ask`)으로
    접은 뒤 그 이슈를 다시 받아 로컬 사본을 서버 값으로 돌린다 — 아직 안 올린 줄 때문에 막힌 알림이 울리고 `/team` 에 줄이 남지 않게.
    사람이 한 일(답·글 칸의 메모·첨부)만 알린다 — 안 나갔으니 요청 화면에서 다시 해야 한다. 한 회차에 이슈마다 한 번이다."""
    iid = line["issue_id"]
    said = _ask_notice(conn, line)                # 다시 받기 앞에서 잰다 — 다시 받으면 안 올린 로그 줄이 사라질 수 있다
    with conn:
        _mark_done(conn, ids, now_s, "use_ask")
    if not _refetch_issue(conn, iid):
        _warn(f"#{iid} 팀원 요청의 서버 값을 다시 받지 못했다 — /team 의 「버리고 서버 것으로 맞추기」로 맞춘다")
    if said and iid not in _ASK_TOLD:
        _ASK_TOLD.add(iid)
        _notify(said, f"#{iid} 의 요청은 팀원 요청 화면에서 다룬다", iid, lane="result", about="", gist=said)


def hold_answer(conn, line, ids, code, body):
    """서버의 거절 응답으로 그 줄(묶음)을 막는다(`_hold`) — 오류 글은 `<코드> <이름> <까닭>`."""
    err = body if isinstance(body, dict) else {}
    _hold(conn, line, ids, f"{code} {err.get('error', '')} {err.get('message', '')}".strip(), err)


def _apply_one(conn, entity, iid, body, ctx):
    """거절 응답에 실린 서버 행 하나를 넣는다(`_hold`)."""
    if entity == "issue":
        teamapply.apply_issue_row(conn, body["issue"], ctx=ctx)
    elif entity == "decision_answer":
        teamapply.apply_decision_row(conn, body["decision"], ctx)
    elif entity == "todo":
        teamapply.apply_todo_row(conn, body["todo"], ctx)
    elif entity == "file_meta":
        _apply_file(conn, body["file"], ctx)
    elif entity == "issue_projects":
        teamapply.apply_issue_projects(conn, iid, body["projects"])
    elif entity == "issue_deps":
        teamapply.apply_issue_deps(conn, iid, body["deps"], ctx.ranges)


# ── 다시 받기 ─────────────────────────────────────────────────────────

def apply_issue_snapshot(conn, snap):
    """`GET /issues/<id>` 의 응답 하나를 넣는다(그 이슈를 서버 것으로 덮는다) — 아직 안 간 내 쓰기는 넣기가 건너뛴다.
    커밋한다(`applying` 한 번). 넣었으면 참, 그새 팀을 떠났으면 넣지 않고 거짓(`teamsync.refuse_if_left`)."""
    ctx = _ctx(conn)
    iid = int(snap["issue"]["id"])
    try:
        with teamschema.applying(conn, "refetch"):
            teamsync.refuse_if_left(conn)
            _apply_snapshot(conn, iid, snap, ctx)
    except teamsync.Left:
        _warn(f"#{iid} 팀을 떠났다 — 다시 받은 서버 값을 넣지 않는다")
        return False
    teamapply.run_after(conn, ctx)
    return True


def _apply_snapshot(conn, iid, snap, ctx):
    """`apply_issue_snapshot` 의 몸통 — `applying` 안."""
    teamapply.apply_issue_row(conn, snap["issue"], ctx=ctx)
    for r in snap.get("logs") or ():
        teamapply.apply_log_row(conn, r, ctx)
    for r in snap.get("decisions") or ():
        teamapply.apply_decision_row(conn, r, ctx)
    for r in snap.get("reports") or ():
        teamapply.apply_report_meta(conn, r, ctx)
    for r in snap.get("files") or ():
        _apply_file(conn, r, ctx)
    for r in snap.get("todos") or ():
        if not _live(conn, "todo", r["id"]):
            teamapply.apply_todo_row(conn, r, ctx)
    for r in snap.get("commits") or ():
        teamapply.apply_commit_row(conn, r, ctx)
    if "projects" in snap and not _live(conn, "issue_projects", iid):
        teamapply.apply_issue_projects(conn, iid, snap["projects"])
    if "deps" in snap and not _live(conn, "issue_deps", iid):
        teamapply.apply_issue_deps(conn, iid, snap["deps"], ctx.ranges)


def _refetch_issue(conn, iid):
    code, body, _h = teamsync.api(conn, "GET", f"/issues/{int(iid)}", timeout=teamsync.JSON_TIMEOUT)
    if code != 200 or not isinstance(body, dict) or not isinstance(body.get("issue"), dict):
        _warn(f"#{iid} 다시 받기 실패", f"{code}")
        return False
    return apply_issue_snapshot(conn, body)


# ── 보내기 한 줄 ──────────────────────────────────────────────────────

def _team_commit(conn, line):
    """커밋 줄을 보낼까 — `gh_repo` 가 팀 레포(`repo.team=1`)의 GitHub 이름일 때만. 행이 없으면 참(뒤에서 `gone`)."""
    r = conn.execute("SELECT gh_repo FROM issue_commit WHERE id=?", (line["row_id"],)).fetchone()
    if r is None:
        return True
    gh = (r["gh_repo"] or "").strip()
    return bool(gh) and conn.execute("SELECT 1 FROM repo WHERE team=1 AND github<>'' AND lower(github)=lower(?)",
                                     (gh,)).fetchone() is not None


def _apply_file(conn, row, ctx):
    """첨부 메타를 넣는다 — 아직 안 간 설명 줄이 있으면 설명 칸은 로컬 값을 둔다. 본문이 이미 디스크에 있으면(내가
    올린 첨부) 내려받기 줄을 세우지 않는다."""
    fid = int(row["id"])
    row = dict(row)
    if _live(conn, "file_meta", fid):
        cur = conn.execute("SELECT note, evidence FROM issue_file WHERE id=?", (fid,)).fetchone()
        if cur is not None:
            row.update(note=cur["note"], evidence=cur["evidence"])
    teamapply.apply_file_meta(conn, row, ctx)
    if os.path.isfile(issue_file.path_for(row["issue_id"], fid)):
        conn.execute("DELETE FROM team_fetch WHERE kind='file' AND id=? AND state='lazy'", (fid,))


def _apply_ok(conn, line, ids, body, ctx, now_s):
    """2xx 응답을 넣는다(`applying` 안) → 커밋 뒤에 할 일 목록. 줄을 먼저 `done` 으로 바꾼다 — 그래야 넣기가 이 줄의
    칸을 「아직 안 간 내 쓰기」로 건너뛰지 않는다."""
    entity, iid, rid = line["entity"], line["issue_id"], line["row_id"]
    _mark_done(conn, ids, now_s)
    post = []
    if entity == "issue":
        teamapply.apply_issue_row(conn, body["issue"], fields=body.get("fields"), ctx=ctx)
    elif entity == "log":
        post += renumber_log(conn, iid, rid, body["log"])
    elif entity == "decision":
        old = conn.execute("SELECT log_id FROM issue_decision WHERE id=?", (rid,)).fetchone()
        old_log = old["log_id"] if old is not None else None
        post += renumber_decision(conn, iid, rid, body["decision"])   # 결정이 먼저 — 받기가 넣은 서버 결정과
        log = body.get("log")                                          # log_id 가 부딪히지 않게
        if isinstance(log, dict) and old_log is not None and not teamrange.in_range(ctx.ranges, "issue_log", old_log):
            post += renumber_log(conn, iid, old_log, log)
            conn.execute("DELETE FROM sync_outbox WHERE entity='log' AND row_id=? AND state<>'done'", (log["id"],))
    elif entity in ("decision_answer", "decision_state"):
        teamapply.apply_decision_row(conn, body["decision"], ctx)
    elif entity == "report":
        post += renumber_report(conn, iid, rid, body)
    elif entity == "file":
        post += renumber_file(conn, iid, rid, body["file"])
    elif entity == "file_meta":
        _apply_file(conn, body["file"], ctx)
    elif entity == "todo":
        if not _live(conn, "todo", rid):
            teamapply.apply_todo_row(conn, body["todo"], ctx)
    elif entity == "commit":
        teamapply.apply_commit_row(conn, body["commit"], ctx)
    elif entity == "issue_projects":
        if not _live(conn, "issue_projects", iid):
            teamapply.apply_issue_projects(conn, iid, body["projects"])
    elif entity == "issue_deps":
        if not _live(conn, "issue_deps", iid):
            teamapply.apply_issue_deps(conn, iid, body["deps"], ctx.ranges)
    return post


def _on_closed(conn, line, ids, server_row, now_s):
    """409 `already_answered`·`not_open` — 서버 행으로 덮는다. 내 답이 서버 것과 다르면 알리고 그 이슈에 로그를 남긴다
    (로그는 표지 밖에서 써 서버로 간다, 작성자 판단 8). 넣었으면 참, 그새 팀을 떠났으면 아무것도 바꾸지 않고 거짓."""
    mine = tracker.get_decision(conn, line["row_id"])
    ctx = _ctx(conn)
    try:
        with teamschema.applying(conn, "closed"):
            teamsync.refuse_if_left(conn)
            _mark_done(conn, ids, now_s)
            teamapply.apply_decision_row(conn, server_row, ctx)
    except teamsync.Left:
        _warn(f"#{line['issue_id']} 팀을 떠났다 — 409 응답의 서버 결정을 넣지 않는다")
        return False
    teamapply.run_after(conn, ctx)
    if line["entity"] != "decision_answer" or mine is None:
        return True
    same = (server_row.get("state") == "answered" and (server_row.get("answer") or "") == (mine["answer"] or "")
            and server_row.get("answer_opt") == mine["answer_opt"])
    if same:
        return True
    iid = line["issue_id"]
    _notify("내 답이 늦어 서버가 먼저 온 답을 택했다", f"#{iid}.{server_row.get('seq')} {server_row.get('title') or ''}",
            iid, lane="result", about="", gist="내 답이 늦어 서버가 먼저 온 답을 택했다")
    tracker.add_log(conn, iid, f"답 경합: {teamsync.login(conn)} 의 답 {mine['answer']} 은 늦어 버려졌다",
                    src=("sync", ""))
    return True


def send_row(conn, row, *, now=None):
    """보낼 칸 줄 하나를 보낸다 → `"done"`·`"retry"`·`"held"`·`"stop"`·`"skip"`. 요청은 `build_request`, 실패 갈래는
    `teamsync.on_http_fail`. 줄은 다시 읽는다 — 앞 줄의 바꿔 달기가 `row_id` 를 바꿨거나 접어 갔을 수 있다."""
    line = conn.execute("SELECT * FROM sync_outbox WHERE id=?", (row["id"],)).fetchone()
    if line is None or line["state"] not in _LIVE:
        return "skip"
    entity, now_s = line["entity"], teamsync.now_str(now)
    if entity == "commit" and not _team_commit(conn, line):
        with conn:
            _mark_done(conn, [line["id"]], now_s)          # 개인 레포의 커밋은 보내지 않는다
        return "done"
    try:
        ids, req = _prepare(conn, line)
    except _Gone:
        with conn:
            _mark_done(conn, [line["id"]], now_s, "gone")
        return "skip"
    except _Skip:
        return "skip"
    except Unsendable as e:
        _hold(conn, line, [line["id"]], str(e))
        return "held"
    code, body, headers = teamsync.api(conn, req.method, req.path, json_bytes=req.json_bytes, data=req.data,
                                       ctype=req.ctype, query=req.query,
                                       timeout=teamsync.BLOB_TIMEOUT if req.blob else teamsync.JSON_TIMEOUT)
    if 200 <= code < 300 and isinstance(body, dict):
        ctx = _ctx(conn)
        try:
            with teamschema.applying(conn, "push"):
                teamsync.refuse_if_left(conn)       # 요청이 날아가는 사이 떠났으면 지운 팀 행을 되살리지 않는다
                post = _apply_ok(conn, line, ids, body, ctx, now_s)
        except teamsync.Left:
            _warn(f"#{line['issue_id']} 팀을 떠났다 — 보내기 응답을 넣지 않는다")
            return "stop"
        except (KeyError, TypeError, ValueError) as e:
            _hold(conn, line, ids, f"{code} bad_response 응답 꼴이 틀렸다({e!r})")
            return "held"
        teamapply.run_after(conn, ctx)
        for fn in post:
            fn()
        if teamsync.setting(conn, "team.down_tries"):
            teamsync.mark_up(conn)
        return "done"
    kind = teamsync.on_http_fail(conn, code, body, headers, now=now)
    if kind == "net":
        _later(conn, ids, now)
        return "retry"
    if kind in ("refused", "resync"):
        return "stop"                              # 까닭은 설정에 적혔다 — 줄은 그대로
    err = body if isinstance(body, dict) else {}
    if (code == 409 and err.get("error") in ("already_answered", "not_open")
            and entity in ("decision_answer", "decision_state") and isinstance(err.get("decision"), dict)):
        return "done" if _on_closed(conn, line, ids, err["decision"], now_s) else "stop"
    if code == 409 and err.get("error") == "use_ask":
        _on_use_ask(conn, line, ids, now_s)
        return "done"
    hold_answer(conn, line, ids, code, body)
    return "held"


# ── 한 회차 ───────────────────────────────────────────────────────────

def _own_key(row):
    return (row["entity"], row["row_id"]) if row["entity"] in ("decision", "file", "report") else None


def _dep_key(conn, row):
    entity = row["entity"]
    if entity in ("decision_answer", "decision_state"):
        return ("decision", row["row_id"])
    if entity == "file_meta":
        return ("file", row["row_id"])
    if entity == "todo":
        r = conn.execute("SELECT report_id FROM human_todo WHERE id=?", (row["row_id"],)).fetchone()
        return ("report", r["report_id"]) if r is not None else None
    return None


def _held_keys(conn, iid):
    """막힌 줄이 기대게 하는 열쇠 — `("decision", id)` 등."""
    out = set()
    for r in conn.execute("SELECT entity, row_id FROM sync_outbox WHERE issue_id=? AND state='held'", (iid,)):
        key = _own_key(r)
        if key is not None:
            out.add(key)
    return out


def _decision_log_waiting(conn, row, now):
    """F3 — `[결정 필요]` 로그 줄을 붙드나. 그 로그를 가리키는 결정의 `decision` 줄이 아직 살아 있으면(`pending`·
    `sending` — 그 결정의 요청이 로그를 접어 간다) 참, 아니면 줄의 `at` 이 `HOLD_LOG_SEC` 초 안일 때 참. 결정이 있기만
    하면 붙들던 때는 결정 줄이 막혔다가 `dropped` 로 접히면 로그 줄이 영영 남아 「보낼 것」이 0 이 안 됐다(판 5 결함 4)."""
    if row["entity"] != "log":
        return False
    log = conn.execute("SELECT text FROM issue_log WHERE id=?", (row["row_id"],)).fetchone()
    if log is None or not (log["text"] or "").startswith(tracker.DECISION_PREFIX):
        return False
    if conn.execute("SELECT 1 FROM issue_decision d JOIN sync_outbox o ON o.entity='decision' AND o.row_id=d.id"
                    " WHERE d.log_id=? AND o.state IN ('pending','sending')", (row["row_id"],)).fetchone():
        return True
    return teamsync.plus(row["at"], HOLD_LOG_SEC) > teamsync.now_str(now)


def _paused(conn, now):
    """보내기를 멈출 때인가 — 끊김·거절 표시(`can_talk` 거짓)나 다시 받기 표시."""
    return not teamsync.can_talk(conn, now) or teamsync.setting(conn, "team.resync") == "1"


def push_once(conn, *, now=None):
    """보낼 칸 한 회차 → 보낸(`done`) 줄 수. 끊김·거절·다시 받기 표시가 있으면 0 — 멈춘 까닭은 돌려준 값이 아니라
    설정(`team.resync`·`team.state`·`team.down_until`)이 말한다. 회차 안에서 그 표시가 서면 남은 이슈도 보내지 않는다
    — 요청마다 기다리고 미루기를 거듭 올리지 않게(spec 3.8). 모든 시각 비교는 `teamsync.now_str(now)` 를 지난다."""
    if _paused(conn, now):
        return 0
    sent, now_s, out = 0, teamsync.now_str(now), ""
    _ASK_TOLD.clear()
    for (iid,) in conn.execute("SELECT DISTINCT issue_id FROM sync_outbox WHERE state IN ('pending','sending')"
                               " AND (next_try='' OR next_try<=?) ORDER BY issue_id", (now_s,)).fetchall():
        blocked = _held_keys(conn, iid)          # 막힌 줄이 기대게 하는 열쇠 — ('decision', id) 등
        issue_done = False
        for row in conn.execute("SELECT * FROM sync_outbox WHERE issue_id=? AND state IN ('pending','sending')"
                                " ORDER BY id", (iid,)).fetchall():
            if row["next_try"] and row["next_try"] > now_s:
                break                             # 미룬 줄 — 뒤 줄이 앞지르지 않는다
            if row["entity"] == "issue":
                if issue_done:
                    continue                      # 이번 회차에 이 이슈는 이미 한 번 접어 보냈다
                issue_done = True
            if _dep_key(conn, row) in blocked:
                continue
            if _decision_log_waiting(conn, row, now):
                continue                          # F3 — 결정이 접어 가거나 10초가 지날 때까지
            out = send_row(conn, row, now=now)
            if out == "done":
                sent += 1
            elif out == "held":
                key = _own_key(row)
                if key is not None:
                    blocked.add(key)
            if _paused(conn, now):
                out = "stop"                      # 끊김·거절·다시 받기 표시가 섰다 — 회차를 끝낸다(spec 3.8)
                break
            if out in ("retry", "stop"):
                break                             # retry 는 이 이슈의 차례를 지키고, stop 은 까닭이 설정에 적혔다
        if out == "stop":
            break
    if sent:
        teamsync.set_setting(conn, "team.last_push", now_s)
    return sent


# ── 막힌 줄 다루기(/team) ─────────────────────────────────────────────

def retry(conn, oid):
    """막힌 줄을 다시 보낼 줄로 — 막힌 줄이 아니면 False."""
    with conn:
        cur = conn.execute("UPDATE sync_outbox SET state='pending', tries=0, next_try='', error=''"
                           " WHERE id=? AND state='held'", (oid,))
    return cur.rowcount > 0


def drop_and_refetch(conn, oid):
    """그 줄의 이슈를 `GET /issues/<id>` 로 다시 받아 덮고 그 이슈의 막힌 줄을 `done`(error `dropped`)으로. 받기에
    실패하면 아무것도 바꾸지 않고 False."""
    line = conn.execute("SELECT issue_id FROM sync_outbox WHERE id=?", (oid,)).fetchone()
    if line is None or not _refetch_issue(conn, line["issue_id"]):
        return False
    with conn:
        conn.execute("UPDATE sync_outbox SET state='done', error='dropped', done_at=? WHERE issue_id=? AND state='held'",
                     (teamsync.now_str(), line["issue_id"]))
    return True


# ── 바꿔 달기(spec 3.5) ───────────────────────────────────────────────
# 모두 `teamschema.applying` 안에서 부르고 커밋하지 않는다 → 커밋 뒤에 할 일(디스크 옮기기) 목록. 임시 행이 이미
# 없으면(보내는 동안 사람이 지웠다) 응답의 서버 행을 그대로 넣는다 — 서버에 간 행은 로컬에서 지울 수 없다.
# 받기가 서버 번호의 행을 먼저 넣었으면 임시 행을 지운다.

def _renumber_stage_ref(conn, old_id, new_id):
    """단계 바뀜 기록(`issue_stage_log`, 이슈 #20328)의 까닭 사건 `issue_log:<번호>` 도 서버 번호로 — 안 바꾸면 새 번호의 같은 로그가
    다음 훑기에서 새 사건으로 보여 되돌이 줄이 하나 더 선다. 새 번호 ref 줄이 이미 있으면(받기가 서버 행을 먼저 넣어 한 훑기가 둘 다
    썼다) 옛 번호 줄이 되돌이 줄(from = to)일 때만 지운다 — 같은 사건의 중복이다. 단계 바뀜 줄은 지우지 않는다."""
    old, new = f"issue_log:{old_id}", f"issue_log:{new_id}"
    conn.execute("UPDATE OR IGNORE issue_stage_log SET ref=? WHERE ref=?", (new, old))
    conn.execute("DELETE FROM issue_stage_log WHERE ref=? AND from_stage = to_stage", (old,))


def renumber_log(conn, iid, old_id, new_row):
    """임시 로그 → 서버 번호. `issue_decision.log_id` 와 그 줄의 `row_id` 를 함께 바꾸고 대응표 `log` 에 적는다
    `issue_stage_log.ref`(`issue_log:<번호>`)도 같이 바꾼다(본문 색인은 `sj_log_upd` 트리거가 번호 바뀜을 다룬다). 바꿔 단 행은 서버 행의 `at`·글·출처를 받는다 — 결정과 한
    묶음(`log_text`)으로 간 로그는 서버가 결정 요청의 시각으로 쓰므로 로컬 시각과 초 단위로 갈릴 수 있다(작업 12 고침)."""
    new_id = int(new_row["id"])
    if old_id != new_id:
        if _exists(conn, "issue_log", old_id):
            if _exists(conn, "issue_log", new_id):
                # 옮긴 말의 번호는 이 PC 의 칸이라 받은 행에 없다 — 안 이으면 그 말이 목록에서 사라진다(이슈 #20836)
                conn.execute("UPDATE issue_log SET src_mid=(SELECT src_mid FROM issue_log WHERE id=?) WHERE id=? AND src_mid=''",
                             (old_id, new_id))
                conn.execute("DELETE FROM issue_log WHERE id=?", (old_id,))
            else:
                conn.execute("UPDATE issue_log SET id=? WHERE id=?", (new_id, old_id))
        conn.execute("UPDATE issue_decision SET log_id=? WHERE log_id=?", (new_id, old_id))
        conn.execute("UPDATE sync_outbox SET row_id=? WHERE entity='log' AND row_id=?", (new_id, old_id))
        _renumber_stage_ref(conn, old_id, new_id)
    teamapply.apply_log_row(conn, new_row)
    conn.execute("UPDATE issue_log SET at=?, text=?, src_kind=?, src_detail=? WHERE id=?",
                 (new_row["at"], new_row["text"], new_row.get("src_kind") or "", new_row.get("src_detail") or "",
                  new_id))
    migrate.map_put(conn, "log", old_id, new_id)
    return []


def renumber_decision(conn, iid, old_id, new_row):
    """임시 결정 → 서버 번호·주소. `carried_from`·`carried_to`, 승인 표의 `did`, 답·상태 줄의 `row_id` 를 함께 바꾸고 대응표
    `decision`(`data` = `{"issue_id", "seq_old", "seq_new"}`)에 적는다 — 옛 주소 `404.1001` 이 새 결정으로 넘어간다."""
    import said  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    new_id, old = int(new_row["id"]), tracker.get_decision(conn, old_id)
    if old_id != new_id:
        if old is not None and _exists(conn, "issue_decision", new_id):
            # 받기가 먼저 넣었다 — 임시 행에만 있는 로컬 답(아직 안 보낸 decision_answer 줄의 값)을 서버 행으로
            # 옮긴 뒤 임시 행을 지운다. 안 옮기면 답이 사라지고 그 줄이 빈 답을 보낸다.
            if old["state"] == "answered":
                conn.execute("UPDATE issue_decision SET state=?, answer=?, answer_opt=?, answered_at=?, answered_by=?"
                             " WHERE id=?", (old["state"], old["answer"], old["answer_opt"], old["answered_at"],
                                             old["answered_by"], new_id))
            conn.execute("DELETE FROM issue_decision WHERE id=?", (old_id,))
        elif old is not None:
            conn.execute("UPDATE issue_decision SET id=?, seq=? WHERE id=?", (new_id, new_row["seq"], old_id))
        conn.execute("UPDATE issue_decision SET carried_from=? WHERE carried_from=?", (new_id, old_id))
        conn.execute("UPDATE issue_decision SET carried_to=? WHERE carried_to=?", (new_id, old_id))
        conn.execute("UPDATE OR REPLACE launch_ask SET did=? WHERE did=?", (new_id, old_id))   # 승인 카드와 승인(이슈 #20611)
        conn.execute("UPDATE launch_ok SET did=? WHERE did=?", (new_id, old_id))
        conn.execute("UPDATE OR REPLACE secret_ask SET did=? WHERE did=?", (new_id, old_id))   # 비밀값 카드(이슈 #20726)
        conn.execute("UPDATE OR REPLACE settled SET did=? WHERE did=?", (new_id, old_id))      # 묻지 않고 정한 기록(이슈 #20794)
        conn.execute("UPDATE settled SET flip_did=? WHERE flip_did=?", (new_id, old_id))
        import phoneanswer  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
        phoneanswer.move(conn, {old_id: new_id})                                                # 들고 있는 폰의 답(이슈 #20790)
        said.renumber(conn, old_id, new_id)                                                    # 사람 말의 처리(이슈 #20836)
        conn.execute("UPDATE sync_outbox SET row_id=? WHERE row_id=? AND entity IN ('decision_answer','decision_state')",
                     (new_id, old_id))
    row, local = dict(new_row), tracker.get_decision(conn, new_id)
    if local is not None:
        # 아직 안 간 상태 줄이 있으면 상태·이월 칸은 로컬 값이다(넣기는 답 줄만 본다). 서버가 모르는 이월 출처
        # (임시 결정이라 보내지 않았다)도 로컬 값을 둔다.
        if _live(conn, "decision_state", new_id):
            row.update(state=local["state"], carried_to=local["carried_to"])
        if row.get("carried_from") is None and local["carried_from"] is not None:
            row["carried_from"] = local["carried_from"]
    teamapply.apply_decision_row(conn, row, _ctx(conn))   # 답 칸은 decision_answer 줄이 pending 이면 건너뛴다
    migrate.map_put(conn, "decision", old_id, new_id,
                    {"issue_id": iid, "seq_old": old["seq"] if old is not None else None, "seq_new": new_row["seq"]})
    return []


def _queue_fetch(conn, kind, fid, iid, sha):
    conn.execute("INSERT INTO team_fetch(kind, id, issue_id, sha256, state) VALUES(?, ?, ?, ?, 'wait')"
                 " ON CONFLICT(kind, id) DO UPDATE SET state='wait', sha256=excluded.sha256", (kind, fid, iid, sha))
    conn.commit()


def _move_report(conn, iid, old_id, new_id, sha):
    """커밋 뒤 — `<old>.html`·`<old>.d/` 를 새 번호로. 본문을 못 옮기면 서버에서 받게 `team_fetch` 줄을 세운다."""
    ok = True
    for src, dst, need in ((issue_report.path_for(iid, old_id), issue_report.path_for(iid, new_id), True),
                           (issue_report.bundle_dir(iid, old_id), issue_report.bundle_dir(iid, new_id), False)):
        if not os.path.exists(src):
            ok = ok and (not need or os.path.exists(dst))
            continue
        try:
            os.replace(src, dst)
        except OSError as e:
            _warn(f"리포트 {old_id}→{new_id} 옮기기 실패", repr(e))
            ok = False
    if not ok:
        _queue_fetch(conn, "report", new_id, iid, sha)


def renumber_report(conn, iid, old_id, resp):
    """임시 리포트 → 서버 번호(`resp` 는 응답 `{"report", "todos"}`). 로컬 할 일을 지우고 응답의 할 일을 넣되, 사람이
    누른 「했다」는 같은 차례의 서버 할 일로 옮기고 `todo` 줄을 손으로 세운다(표지 안이라 트리거가 꺼져 있다).
    디스크 옮기기는 커밋 뒤 할 일로 돌려준다. 대응표 `report`."""
    new = resp["report"]
    new_id, ctx = int(new["id"]), _ctx(conn)
    moved = old_id != new_id and _exists(conn, "issue_report", old_id)
    if moved:
        if _exists(conn, "issue_report", new_id):
            conn.execute("DELETE FROM issue_report WHERE id=?", (old_id,))
        else:
            conn.execute("UPDATE issue_report SET id=? WHERE id=?", (new_id, old_id))
    if old_id != new_id:
        conn.execute("UPDATE sync_outbox SET row_id=? WHERE entity='report' AND row_id=?", (new_id, old_id))
    teamapply.apply_report_meta(conn, new, ctx)
    if moved:
        conn.execute("DELETE FROM team_fetch WHERE kind='report' AND id=?", (new_id,))   # 본문은 디스크에 있다
    server = list(resp.get("todos") or [])
    local = []
    if old_id != new_id:
        local = conn.execute("SELECT id, done_at FROM human_todo WHERE report_id=? ORDER BY id", (old_id,)).fetchall()
        conn.execute("DELETE FROM human_todo WHERE report_id=?", (old_id,))
        for t in local:
            conn.execute("DELETE FROM sync_outbox WHERE entity='todo' AND row_id=? AND state<>'done'", (t["id"],))
    for t in server:
        teamapply.apply_todo_row(conn, t, ctx)
    now_s = teamsync.now_str()
    for mine, theirs in zip(local, server):
        if mine["done_at"] and not theirs.get("done_at"):
            conn.execute("UPDATE human_todo SET done_at=? WHERE id=?", (mine["done_at"], theirs["id"]))
            conn.execute("INSERT INTO sync_outbox(at, entity, row_id, issue_id) VALUES(?, 'todo', ?, ?)",
                         (now_s, theirs["id"], iid))
    migrate.map_put(conn, "report", old_id, new_id)
    if not moved:
        return []
    sha = new.get("sha256") or ""
    return [lambda: _move_report(conn, iid, old_id, new_id, sha)]


def _move_file(conn, iid, old_id, new_id, sha):
    src, dst = issue_file.path_for(iid, old_id), issue_file.path_for(iid, new_id)
    try:
        os.remove(issue_file.small_path(iid, old_id))      # 줄인 사본은 새 번호로 다시 만든다
    except OSError:
        pass
    try:
        os.replace(src, dst)
    except OSError as e:
        if os.path.exists(dst) and not os.path.exists(src):
            return
        _warn(f"첨부 {old_id}→{new_id} 옮기기 실패", repr(e))
        _queue_fetch(conn, "file", new_id, iid, sha)


def _swap_fids(text, old_id, new_id):
    parts = [p.strip() for p in (text or "").split(",")]
    return ",".join(str(new_id) if p == str(old_id) else p for p in parts)


def renumber_file(conn, iid, old_id, new_row):
    """임시 첨부 → 서버 번호. 그 이슈의 세션 대화 글이 실어 보낸 첨부 번호 목록(`issue_session_chat.fids`)과 첨부·설명
    줄의 `row_id` 를 함께 바꾼다. 디스크 옮기기는 커밋 뒤 할 일. 대응표 `file`."""
    new_id, ctx = int(new_row["id"]), _ctx(conn)
    moved = old_id != new_id and _exists(conn, "issue_file", old_id)
    if moved:
        if _exists(conn, "issue_file", new_id):
            conn.execute("DELETE FROM issue_file WHERE id=?", (old_id,))
        else:
            conn.execute("UPDATE issue_file SET id=? WHERE id=?", (new_id, old_id))
    if old_id != new_id:
        conn.execute("UPDATE sync_outbox SET row_id=? WHERE entity IN ('file','file_meta') AND row_id=?",
                     (new_id, old_id))
        for r in conn.execute("SELECT id, fids FROM issue_session_chat WHERE issue_id=? AND fids<>''",
                              (iid,)).fetchall():
            swapped = _swap_fids(r["fids"], old_id, new_id)
            if swapped != r["fids"]:
                conn.execute("UPDATE issue_session_chat SET fids=? WHERE id=?", (swapped, r["id"]))
    _apply_file(conn, new_row, ctx)
    if moved:
        conn.execute("DELETE FROM team_fetch WHERE kind='file' AND id=?", (new_id,))   # 본문은 디스크에 있다
    migrate.map_put(conn, "file", old_id, new_id)
    if not moved:
        return []
    sha = new_row.get("sha256") or ""
    return [lambda: _move_file(conn, iid, old_id, new_id, sha)]
