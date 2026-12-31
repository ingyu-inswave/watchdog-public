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

**산 세션이 있어도 올린다**(이슈 #20080). 사람이 한 번 확인하면(이슈 화면 카드, 또는 세션이 `issue-promote-ask` 로 올린 결정에
사람이 화면에서 「올린다」를 고른 답 — `promote_on_answer`) 그 이슈에 산 세션이 묶여 있어도 올라간다. 올린 직후 옛 번호의 산 세션·
마지막 발사분 행을 새 번호에 복사하고(`rebind_after_promote`, 출처 `origin='promote'`) 잠금 밖에서 소켓으로 새 번호 안내를 넣는다
(`announce_live`) — 세션은 새 번호로 이어 일한다. 옛 번호로 친 CLI 쓰기는 `sealfwd.py` 가 새 번호로 넘기고, 머지 등록 전에
`bin/commit-renumber` 가 브랜치 커밋의 옛 접두를 새 번호로 고친다(`commitfix.py`, 남았으면 머지 등록 문턱이 막는다). 사람 확인이
없는 자동 올리기(`team_pending` 줄 — `auto_pending`·`promote_now`)는 그대로 산 세션이 끝나기를 기다린다. 세션이
묻지 않고 올리다 끊긴 줄(`confirmed='auto'`, 이슈 #20092 — site 설정이 곧 사람 확인이다)은 기다리지 않는다.

**열린 결정은 팀 쪽 한 장만 남는다**(이슈 #20431). 봉한 직후 옛 번호의 열린 결정을 `carried` 로 닫고 새 결정을 가리키게 한다
(`settle_moved`). 이미 나간 알림과 열어 둔 화면이 옛 결정 id 로 답하면 `decisions` 가 `moved_decision` 으로 새 결정에 잇는다.

**한 번에 하나.** 몸통은 모듈 잠금(`_LOCK`) 안에서 돈다 — 요청 스레드의 `promote_now` 와 동기화 스레드의 `auto_pending`
이 겹치면 낡은 줄을 보고 두 번 만들 수 있다. 잠금 안에서 줄을 다시 읽어 잡고, 이미 봉한 이슈면 요청 없이 그 새 번호다.

**막힘.** 끊김·5xx·거절·다시 받기·호출자 트랜잭션은 다음에 다시 한다(줄은 `wait`). 그 밖의 거절(영구 4xx, 응답 꼴이
틀림, 옛 본문 파일이 없음)은 같은 요청을 다시 보내도 같으므로 줄을 `held`(오류 글과 함께)로 막고 한 번 알린다.

서버로 쓰는(GET 아닌) 요청은 모두 `teamsync.remote_first` 를 지나고, 요청은 `teampush.build_request` 가 짓는다."""
import contextlib
import functools
import hashlib
import html
import importlib.util
import json
import os
import re
import sqlite3
import sys
import threading

import issue_file
import issue_report
import migrate
import sitecfg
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
CARRIED_LOG = "[결정 이월] 열린 결정 "              # 옛 번호에만 남는 안내 줄의 머리 — 새 번호로 보내지 않는다(이슈 #20431)
PROMOTE_ORIGIN = "promote"                       # 옛 번호의 묶인 세션 행을 새 번호로 복사한 행의 출처(이슈 #20080)
# 올린 뒤 산 세션에 넣는 글 한 통(이슈 #20080 spec 5.3-4) — `.format(old=, new=)` 뒤 `prompt_pieces.fill_machine` 이
# `{wd_bin}` 을 채운다(관제소 위치 글자를 적지 않는다, 이슈 #1052).
NEW_NUMBER_NOTE = ("이 이슈 #{old} 는 팀 이슈 #{new} 로 올라갔다 — 앞으로 관제소 명령(issue-log·issue-ask·issue-report·"
                   "merge-request·issue-followup·issue-close 등)에는 {new} 를 써라. 옛 번호로 친 명령도 새 번호로 "
                   "넘어가지만 안내 줄이 찍힌다. 머지 등록 전에 이 브랜치 커밋 접두를 "
                   "`{{wd_bin}}/commit-renumber {old} {new}` 로 고친다.")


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
        return tracker.split_driver_tag(value)[0]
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


def _own(conn, fields, row=None):
    """빈 담당을 올린 사람으로 — 로그인이 빈 값이면 그대로 빈 값(이슈 #20080). `fields` 를 고친다. 서버가 안 받아 남은 보낸 요청(화면 보내기·
    화면 마킹 보내기, `row`)은 올린 사람이 아니라 관제소 담당자에게 간다 — 내 담당으로 올리면 요청이 보낸 사람의 일이 된다(이슈 #20442)."""
    if not fields.get("assignee"):
        import screensend  # 함수 안 — screensend 는 repos·teamsync 를 싣는다
        keeper = screensend.keeper(conn) if row is not None and tracker.sent_src(row) in ("screen", "mark") else ""
        fields["assignee"] = keeper or teamsync.login(conn) or ""


def _hold_talk(conn, iid):
    """대화였던 이슈(이슈 #20544)의 제목이나 본문이 아직 대화 글이면 `TeamPromoteBroken` — 팀에 한 번 올라가면 내려오지 않는다. 칸을
    서버로 보내는 자리(`_create_body`·`_promote`·`_send_edits_since`)마다 부른다. 사람에게 까닭을 먼저 말하는 것은 `refusal` 이다."""
    import plainchat   # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    why = plainchat.team_refusal(conn, iid)
    if why:
        raise TeamPromoteBroken(why, "local")


def _create_body(conn, iid, *, op_id, promoted_from=None):
    """`POST /issues` 의 본문 글 — 그 이슈의 지금 칸, 팀 프로젝트 키(`teamsync.create_body`), 출처 `sync`. 사람 확인
    올리기와 조각 올리기는 `promoted_from`(옛 번호)을 싣는다 — 못 닿아 만든 팀 이슈의 자동 올리기는 적어 둔 본문을 그대로
    다시 보내므로 이 함수를 부르지 않는다(계획 8절 갈림 ⑥). 본문은 얼려 두고 같은 바이트로 다시 보낸다.
    `promoted_from` 이 있으면 빈 담당은 올린 사람(`teamsync.login`)이다(이슈 #20080 spec 5.3-2 — 담당이 비면 새 번호에서
    결정 답 재개와 발사 문턱이 막힌다). 대화였던 이슈는 `_hold_talk` 를 먼저 지난다."""
    _hold_talk(conn, iid)
    row = tracker.get(conn, iid)
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=? ORDER BY rowid",
                                       (iid,))]
    fields = _fields(conn, row)
    if promoted_from is not None:
        _own(conn, fields, row)
    raw = teamsync.create_body(conn, fields, pids, (teampush.SRC["kind"], teampush.SRC["detail"]),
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
    연결, 다시 챙길 날 세 칸(이슈 #20147), 방향 `launch_mode`(이슈 #20611), 처음 이슈 칸 `from_id`(이슈 #20134 — 옛 행의 값을 새 행으로,
    옛 번호를 가리키던 것은 새 번호로), 누가 바랐나 `asker`(이슈 #20259)를 잇고, `team_pending.new_id` 를 적어 한 커밋. 실패면 `TeamPromoteBroken`."""
    req = teampush.Request("POST", "/issues", json_bytes=body.encode("utf-8"))
    row = _need(_send(conn, req, "팀 이슈 만들기"), "issue", "팀 이슈 만들기")
    new_id = int(row["id"])
    old = tracker.get(conn, iid) or {}
    with teamschema.applying(conn, "promote"):
        _refuse_if_left(conn)
        teamapply.apply_issue_row(conn, row, ctx=_ctx(conn))
        conn.execute("UPDATE issue SET rank=? WHERE id=? AND rank IS NULL", (old.get("rank"), new_id))
        if pin := tracker.split_driver_tag(old.get("tags"))[1]:         # 구동기 표식(이슈 #20637)도 서버로 안 간다
            conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.norm_tags(f"{row.get('tags') or ''},{pin}"), new_id))
        # from_id(이슈 #20134)도 내 관제소 칸이다 — 옛 이슈의 처음 쪽은 새 행이 물려받고,
        # 옛 이슈를 처음 쪽으로 둔 이슈는 새 번호를 가리킨다
        conn.execute("UPDATE issue SET from_id=? WHERE id=? AND from_id IS NULL", (old.get("from_id"), new_id))
        conn.execute("UPDATE issue SET from_id=? WHERE from_id=?", (new_id, iid))
        # 누가 바랐나(이슈 #20259)도 내 관제소 칸이라 받기가 넣은 새 행은 비어 있다 — 옛 행의 값을 잇는다
        conn.execute("UPDATE issue SET asker=? WHERE id=? AND asker=''", (old.get("asker") or "", new_id))
        # 방향(이슈 #20611)도 내 관제소 칸이다. 새 행이 생기는 이 거래에서 함께 적는다 — 빈 방향은 머지 막이를 지나간다
        conn.execute("UPDATE issue SET launch_mode=? WHERE id=? AND launch_mode=''", (old.get("launch_mode") or "", new_id))
        if old.get("wait_since"):
            # 다시 챙길 날(이슈 #20147 규칙 거)은 내 관제소의 칸이라 서버로는 안 가고 새 번호로 옮긴다. 옛 번호는 봉하는 닫기가 비운다
            conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?",
                         (old.get("archived_until"), old["wait_since"], old.get("wait_note") or "", new_id))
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
    frozen = json.loads(pend["body"])
    sent = frozen.get("fields") or {}
    now = _fields(conn, row)
    if frozen.get("promoted_from") is not None:          # 만들기 본문이 세운 담당을 빈 값으로 되돌리지 않는다(#20080)
        _own(conn, now, row)
    diff = {f: v for f, v in now.items() if _norm(f, sent.get(f)) != v}
    if not diff:
        return
    _hold_talk(conn, iid)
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
    「팀 조건이 됐다」 로그는 그 개인 이슈의 안내라 보내지 않고, 개인 레포의 커밋은 「남길 커밋」이라 보내지 않는다.
    대화였던 이슈(이슈 #20544)는 이슈로 바꾼 뒤의 기록만이다(`plainchat.team_kept`) — 보내기·늦은 기록 다시 훑기·미리 보기가 모두 여기를
    지난다."""
    import plainchat   # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    logs = [r for r in _rows(conn, "SELECT * FROM issue_log WHERE issue_id=? ORDER BY id", iid)
            if r["text"] != teamsync.GAINED_LOG]
    commits = [r for r in _rows(conn, "SELECT * FROM issue_commit WHERE issue_id=? ORDER BY id", iid)
               if teampush._team_commit(conn, {"row_id": r["id"]})]
    kids = [("log", logs),
            ("decision", _rows(conn, "SELECT * FROM issue_decision WHERE issue_id=? ORDER BY id", iid)),
            ("report", _rows(conn, "SELECT * FROM issue_report WHERE issue_id=? ORDER BY id", iid)),
            ("file", _rows(conn, "SELECT * FROM issue_file WHERE issue_id=? ORDER BY id", iid)),
            ("todo", _rows(conn, "SELECT * FROM human_todo WHERE issue_id=? AND done_at IS NOT NULL ORDER BY id",
                           iid)),
            ("commit", commits)]
    return plainchat.team_kept(conn, iid, kids)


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
            # 끊긴 올리기를 다시 돌리면 서버는 처음 응답(그때의 열린 결정)을 되돌려준다 — 그새 새 카드에 답했으면 사본이
            # 더 새것이니 덮지 않는다(이슈 #20431).
            if tracker.get_decision(conn, int(dec["id"])) is None:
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


def promoted_to(conn, iid):
    """이 콘솔에서 팀으로 올려 봉한 개인 번호 `iid` 의 새 팀 번호, 아니면 None. 팀 콘솔로 옮긴 옛 안내 행(주소가 http)은
    이 콘솔에 갈 곳이 없어 None 이다(`sealfwd.forward` 와 같은 자)."""
    new = _sealed_id(conn, iid)
    if new is None or new == int(iid) or migrate.sealed_link(conn, iid) != f"/issues/{new}":
        return None
    return new


def moved_decision(conn, did):
    """팀으로 올라간 이슈의 옛 결정 `did` → 팀 이슈 쪽 결정 행, 아니면 None(올린 이슈가 아니다·아직 안 봉했다·대응표에
    없다·사본에서 사라졌다). 옛 행의 상태는 보지 않는다 — 옛 카드에 온 답은 늘 새 행의 것이다(이슈 #20431)."""
    old = tracker.get_decision(conn, did)
    new = promoted_to(conn, old["issue_id"]) if old is not None else None
    if new is None:
        return None
    to = _mapped(conn, "decision", did)
    row = tracker.get_decision(conn, to) if to is not None else None
    return row if row is not None and row["issue_id"] == new else None


def settle_moved(conn, old, new):
    """봉한 옛 번호 `old` 에 남은 결정을 팀 이슈 `new` 쪽 짝과 맞춘다 → 이월한 수(이슈 #20431). 열린 행은 `carried` 로 닫고
    갈 행을 잇는다 — 안 닫으면 같은 물음이 두 장 뜨고, 한 시간 뒤 옛 이슈에서 기본값으로 확정되거나 만료된다. 밀어 둔 것은
    새 행도 밀어 둔다. 보낸 뒤 봉하기 전에 옛 카드로 들어온 답은 새 행에 옮긴다(로컬 답이 보낼 칸을 세워 서버로 간다) — 새 행이
    이미 답을 받았으면 그 답이 이긴다. 짝이 없는 행은 건드리지 않는다(`resend_stragglers` 가 보낸 뒤 다음 부름이 맞춘다).
    멱등. 커밋한다."""
    import said  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    moved = []
    for r in tracker.decisions(conn, old):
        if r["state"] not in ("open", "answered"):
            continue
        to = moved_decision(conn, r["id"])
        if to is None:
            continue
        if r["state"] == "answered":
            if to["state"] == "open":
                tracker.answer_decision(conn, to["id"], answer=r["answer"], answer_opt=r["answer_opt"],
                                        by=r["answered_by"], at=r["answered_at"], user=r["answered_user"],
                                        expect_state="open")
            continue
        if not tracker.claim_decision_carried(conn, r["id"], to["id"]):
            continue                                     # 그새 옛 카드에 답이 왔다 — 다음 부름이 새 행에 옮긴다
        if r["deferred_at"] and not to["deferred_at"]:
            tracker.defer_decision(conn, to["id"], True, at=r["deferred_at"])
        moved.append(f"{old}.{r['seq']} → {new}.{to['seq']}")
    if moved:
        tracker.add_log(conn, old, f"{CARRIED_LOG}{len(moved)}건을 팀 이슈 #{new} 로 옮겼다 — {', '.join(moved)}")
    # 사람 말의 처리(이슈 #20836)도 새 번호로 — 답을 가리키는 `dec-<번호>` 가 결정과 함께 바뀐다. 여기가 올리기와 묵은 결정 정리가 함께 지나는 자리다
    pairs = {r["id"]: _mapped(conn, "decision", r["id"]) for r in tracker.decisions(conn, old)}
    said.move(conn, old, new, {o: int(n) for o, n in pairs.items() if n is not None})
    return len(moved)


def _settle_quietly(conn, old, new):
    """올리기는 이미 끝났다 — 결정 맞추기가 깨져도 세션 묶기와 알리기를 막지 않는다(동기화 바퀴와 묵은 결정 정리가 다시 맞춘다)."""
    try:
        settle_moved(conn, old, new)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        _warn(f"#{old} 의 열린 결정을 #{new} 로 못 옮겼다 — 다음 바퀴에", str(e))


def _move_launch(conn, old, new):
    """방향과 승인(`launchmode.move`), 비밀값 카드(`secretask.move`, 이슈 #20726), 묻지 않고 정한 기록(`settle.move`, 이슈 #20794), 들고 있는
    폰의 답(`phoneanswer.move`, 이슈 #20790)을 새 번호로 — `_settle_quietly` 처럼 깨져도 올리기를 막지 않는다. 못 옮긴 승인은 없는
    것이 되어 머지 등록이 다시 묻는다. 갓 봉한 이슈는 동기화 바퀴가 다시 맞춘다."""
    import launchmode  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    import phoneanswer
    import secretask
    import settle
    try:
        dids = [r[0] for r in conn.execute("SELECT did FROM launch_ask WHERE issue_id=?1 UNION SELECT did FROM launch_ok"
                                           " WHERE issue_id=?1 UNION SELECT did FROM secret_ask WHERE issue_id=?1"
                                           " UNION SELECT did FROM settled WHERE issue_id=?1"
                                           " UNION SELECT flip_did FROM settled WHERE flip_did IS NOT NULL"
                                           " UNION SELECT a.did FROM app_answer a JOIN issue_decision d ON d.id=a.did WHERE d.issue_id=?1",
                                           (old,))]
        pairs = {d: _mapped(conn, "decision", d) for d in dids}
        did_map = {d: int(m) for d, m in pairs.items() if m is not None}
        launchmode.move(conn, old, new, did_map)
        secretask.move(conn, old, new, did_map)
        settle.move(conn, old, new, did_map)
        phoneanswer.move(conn, did_map)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        _warn(f"#{old} 의 방향과 승인을 #{new} 로 못 옮겼다 — 다음 바퀴에", str(e))


def _move_parked(conn, old, new):
    """다른 PC 를 기다리며 맡겨 둔 답과 회차(`farwait`, 이슈 #20676)를 새 번호로 — 사건은 서버로 안 가 여기서 안 옮기면 새 번호에 표식만 남고 답은 영영 안
    간다. 봉하며 표식이 떨어지니 있었나는 봉하기 직전 태그로 본다. 결정을 맞추고 세션을 묶은 뒤에 부른다. 멱등이고, 깨져도 올리기를 막지 않는다."""
    import farwait  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    try:
        r = conn.execute("SELECT data FROM migrate_map WHERE kind=? AND old_id=?", (migrate.SEAL_KIND, int(old))).fetchone()
        if r is None or tracker.WAIT_PC_TAG not in (json.loads(r["data"] or "{}").get("tags") or "").split(","):
            return
        rows = {d["id"]: d["seq"] for d in tracker.decisions(conn, old)}
        pairs = {d: m for d in rows if (m := _mapped(conn, "decision", d)) is not None}
        farwait.move(conn, old, new, pairs, rows)
    except (sqlite3.Error, ValueError) as e:
        if conn.in_transaction:
            conn.rollback()
        _warn(f"#{old} 의 맡겨 둔 답을 #{new} 로 못 옮겼다 — 다음 바퀴에", str(e))


def _move_asks(conn, old, new):
    """떴는지 모르거나 회차가 안 선 띄우기(이슈 #20676)를 새 번호로 — 두면 새 번호의 가드가 열려 둘째가 뜨고, 정산은 산 세션을 봉한 번호에 붙인다.
    멱등이고, 깨져도 올리기를 막지 않는다."""
    import sessguard  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    try:
        with contextlib.suppress(sessguard.RegistryError):       # 산 목록을 못 읽었으면 있을지 모르니 옮긴다
            if not sessguard.may_block():
                return
        tracker.move_asks(conn, old, new)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        _warn(f"#{old} 의 모르는 띄우기를 #{new} 로 못 옮겼다 — 다음 바퀴에", str(e))


def promoted_from(conn, new):
    """새 팀 번호 `new` 가 올라오기 전 개인 번호 → 없으면 None(올려서 생긴 이슈가 아니거나 대응표가 아직 없다).
    머지 등록 문턱이 옛 번호 접두 커밋을 찾는 데 쓴다(이슈 #20080). 같은 번호 봉함 행(`old_id == new_id`, #1165 팀 콘솔
    옮기기가 쓴다)은 올린 이슈가 아니라 건너뛴다."""
    try:
        r = conn.execute("SELECT old_id FROM migrate_map WHERE kind=? AND new_id=? AND old_id<>new_id"
                         " ORDER BY old_id LIMIT 1",
                         (migrate.SEAL_KIND, int(new))).fetchone()
    except Exception:                                   # noqa: BLE001 — 대응표가 아직 없다
        return None
    return int(r[0]) if r is not None and r[0] is not None else None


def promote(conn, iid, *, first=None):
    """개인 번호 `iid` 를 새 팀 이슈로 올린다 → 새 번호. `team_pending` 줄이 있으면 그 `op_id`·본문으로(못 닿아 만든
    팀 이슈·조각 올리기), 없으면 `first`(=`(op_id, 본문)`) 또는 `<pc>-p<iid>-issue-<iid>` 와 지금 칸의 본문(`promoted_from`
    포함)으로 줄을 세운다. 이미 봉한 이슈면 요청 없이 그 새 번호(남은 줄은 지운다). 끊기면 `TeamPromoteBroken` — 다시
    부르면 이어진다. 몸통은 모듈 잠금 하나로 줄 세운다. 커밋한다(트랜잭션 밖에서 부른다).
    이번 호출이 봉했으면 잠금을 푼 뒤 산 세션에 새 번호를 알린다(`announce_live`, 이슈 #20080)."""
    with _LOCK:
        new_id, fresh = _promote(conn, iid, first=first, pending_only=False)
    if fresh:
        _announce_quietly(conn, iid, new_id)
    return new_id


def _promote(conn, iid, *, first, pending_only):
    """`promote` 의 몸통 — 잠금 안. 줄은 여기서 다시 읽어 잡는다(부르는 쪽이 본 줄은 낡았을 수 있다 — 다른 스레드가
    그새 올리고 줄을 지웠다). `pending_only` 면 잡을 `wait`·`promoting` 줄이 없을 때 아무것도 안 하고 None.
    → `(새 번호, fresh)` — `fresh` 는 이번 호출이 옛 번호를 봉했다(이미 봉한 이슈면 거짓)."""
    sealed = _sealed_id(conn, iid)
    if sealed is not None:
        _settle_quietly(conn, iid, sealed)
        _move_launch(conn, iid, sealed)
        rebind_after_promote(conn, iid, sealed)          # 멱등 — 봉한 뒤 묶기 전에 끊긴 올리기를 여기서 메운다
        with conn:
            conn.execute("DELETE FROM team_pending WHERE issue_id=?", (iid,))
        return sealed, False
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
    try:
        _hold_talk(conn, iid)                            # 줄이 선 뒤 한 번 더 — 이제 대화로 되돌리기가 막힌다(`plainchat.unpromote`)
    except TeamPromoteBroken:
        if pend is None:
            with conn:
                conn.execute("DELETE FROM team_pending WHERE issue_id=? AND new_id IS NULL", (iid,))
        raise
    new_id = pend["new_id"] if pend is not None and pend["new_id"] else _send_create(conn, iid, op, body)
    _send_edits_since(conn, iid, new_id)                 # 만들기 본문 뒤로 바뀐 칸(Review Focus 4)
    for table, rows in _children(conn, iid):             # 로그 → 결정(+답·상태) → 리포트 → 첨부 → 할 일 → 팀 레포 커밋
        for r in rows:
            _send_child(conn, iid, new_id, table, r, op_id=f"{pc}-p{iid}-{table}-{r['id']}")
    migrate.seal_one(conn, iid, new_id, f"/issues/{new_id}")
    try:
        resend_stragglers(conn, iid, int(new_id))        # 보내는 사이 옛 번호에 들어온 기록(이슈 #20080 spec 5.5)
    except TeamPromoteBroken as e:                       # 이미 봉했다 — 여기서 올리기를 깨면 묶기·알리기가 사라진다
        _warn(f"#{iid} 늦은 기록을 못 보냈다 — 동기화 바퀴가 다시 훑는다", str(e))
    _settle_quietly(conn, iid, int(new_id))              # 옛 번호의 열린 결정을 새 번호 쪽 한 장으로(이슈 #20431)
    _move_launch(conn, iid, int(new_id))                 # 받은 승인과 열린 승인 카드도 새 번호로(이슈 #20611)
    rebind_after_promote(conn, iid, int(new_id))         # 로컬 묶음만 — 서버 요청 없음(이슈 #20080)
    with conn:
        conn.execute("DELETE FROM team_pending WHERE issue_id=?", (iid,))
    teamsync.request_sync()                              # 새 팀 이슈 사본은 받기로 들어온다
    return int(new_id), True


RESCAN_WINDOW_S = 900                                  # 봉한 뒤 이 초 동안은 동기화 바퀴마다 옛 번호를 다시 훑는다


def resend_stragglers(conn, old, new):
    """올리는 동안 옛 번호에 들어와 대응표에 없는 기록을 새 번호로 보낸다 → 보낸 수(이슈 #20080 spec 5.5 끝, 넘기기와
    봉하기의 경합 — 트랜잭션으로 닫지 않고 봉한 직후 한 번 + `rescan_recent` 가 닫는다). 빼는 것 — 팀 레포 커밋 표 전체
    (남길 커밋이라 올리기 몸통 몫이다), 봉하기가 남긴 안내 로그, 할 일(`todo` 대응표는 리포트를 보낼 때 적혀 「이미 보냈나」
    의 신호가 못 된다 — 따로 보낼 수 없다). `TeamPromoteBroken` 은 올려 보낸다. 부르는 쪽이 `_LOCK` 을 쥔다."""
    pc = teamsync.pc(conn)
    promoted = migrate.PROMOTED_LOG.format(new_id=new)
    sent = 0
    for table, rows in _children(conn, old):
        if table in ("commit", "todo"):
            continue
        for r in rows:
            if _mapped(conn, table, r["id"]) is not None:
                continue
            if table == "log" and (r["text"] == promoted or r["text"].startswith(CARRIED_LOG)):   # 옛 번호의 안내 줄
                continue
            _send_child(conn, old, new, table, r, op_id=f"{pc}-p{old}-{table}-{r['id']}")
            sent += 1
    return sent


def rescan_recent(conn, *, now=None):
    """갓 봉한(`RESCAN_WINDOW_S` 안) 올리기 안내 행의 옛 번호를 다시 훑어 늦게 들어온 기록을 새 번호로 보낸다 → 보낸 수.
    동기화 바퀴(`teamsync.run_cycle`)가 부른다. 팀 콘솔로 옮긴 안내 행(주소가 http)은 건드리지 않는다. 끊기면 한 줄 남기고
    다음 바퀴에 맡긴다."""
    cutoff = teamsync.plus(now, -RESCAN_WINDOW_S)
    try:
        found = _rows(conn, "SELECT old_id, new_id, data FROM migrate_map WHERE kind=? AND at>=? ORDER BY at",
                      migrate.SEAL_KIND, cutoff)
    except sqlite3.OperationalError:                    # 대응표가 아직 없다
        return 0
    sent = 0
    for m in found:
        try:
            url = (json.loads(m["data"] or "{}") or {}).get("url") or ""
        except ValueError:
            continue
        if m["new_id"] is None or url != f"/issues/{m['new_id']}":
            continue
        try:
            with _LOCK:
                sent += resend_stragglers(conn, int(m["old_id"]), int(m["new_id"]))
                _settle_quietly(conn, int(m["old_id"]), int(m["new_id"]))
                _move_launch(conn, int(m["old_id"]), int(m["new_id"]))
                _move_asks(conn, int(m["old_id"]), int(m["new_id"]))
                _move_parked(conn, int(m["old_id"]), int(m["new_id"]))
        except TeamPromoteBroken as e:
            _warn(f"#{m['old_id']} 늦은 기록 다시 훑기가 끊겼다 — 다음 바퀴에", str(e))
    return sent


def _promote_pending(conn, iid):
    """자동 올리기 한 건 — 잠금 안에서 줄을 다시 읽어 잡고 올린다 → 새 번호, 잡을 줄이 없으면 None. 이번 호출이
    봉했으면 잠금을 푼 뒤 산 세션에 새 번호를 알린다."""
    with _LOCK:
        got = _promote(conn, iid, first=None, pending_only=True)
    if got is None:
        return None
    new_id, fresh = got
    if fresh:
        _announce_quietly(conn, iid, new_id)
    return new_id


# ── 올린 뒤 산 세션 잇기(이슈 #20080 spec 5.3) ───────────────────────

def rebind_after_promote(conn, old, new):
    """옛 번호의 묶인 세션 행(`sessguard._bound` — bg 마다 최신 하나)을 새 번호에 `origin='promote'` 로 복사한다 →
    복사한 bg 목록. 나머지 칸(이름·세션 id·발사 옵션·사람 칸·시작 시각)은 그대로, `attached_at` 은 지금. 새 번호에 같은
    bg 행이 이미 있으면 건너뛴다(멱등). 옛 행은 그대로 둔다. `issue_session` 은 서버로 가지 않는 로컬 표다. 팀원 요청 기다림 줄
    (`ask_wait`)은 복사가 아니라 새 번호로 옮긴다(`askcopy.wait_move`). 다른 PC 로 옮긴 뒤 아직 안 뜬 이슈면 옮긴 행도 복사하고(답에는 안 든다) 옮기기 장부를 옮긴다 —
    작업 폴더가 어느 PC 에 있는지 그 행만 안다(`sessguard._went`). 다른 PC 를 기다리며 맡겨 둔 것(`_move_parked`)과 떴는지 모르는 띄우기(`_move_asks`)도 옮긴다. DB 밖의
    쓰던 글(`talkdraft.follow`)도 따라간다. 커밋한다."""
    import sessguard  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    cols = [r[1] for r in conn.execute("PRAGMA table_info(issue_session)")
            if r[1] not in ("id", "issue_id", "origin", "attached_at")]
    done = []
    bound = sessguard._bound(conn, old)
    went = sessguard._went(conn, old)
    for r in [*([went] if went and went["bg_id"] not in {b["bg_id"] for b in bound} else ()), *bound]:
        bg = r["bg_id"]
        if conn.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND bg_id=?", (new, bg)).fetchone():
            continue
        try:
            conn.execute(f"INSERT INTO issue_session(issue_id, origin, attached_at, {', '.join(cols)})"
                         f" VALUES(?, ?, ?, {', '.join('?' * len(cols))})",
                         (new, PROMOTE_ORIGIN, tracker._now(), *(r[c] for c in cols)))
        except sqlite3.IntegrityError:                  # 그새 같은 쌍이 붙었다(idx_sess_attached_bg) — 멱등
            continue
        if r is not went:
            done.append(bg)
    tracker.pc_move_follow(conn, old, new)
    # 팀원 요청 답을 기다리던 줄(`ask_wait`, 이슈 #20494)도 서버로 가지 않는 로컬 장부라 새 번호로 옮긴다 — 안 옮기면 답이 와도 봉한
    # 옛 번호를 깨운다.
    import askcopy  # 함수 안 — 위와 같다
    askcopy.wait_move(conn, old, new)
    import customer  # 함수 안 — 위와 같다
    customer.moved(conn, old, new)          # 사람이 고친 고객 연결도 이 콘솔에만 있다(이슈 #20796)
    conn.commit()
    _move_asks(conn, old, new)              # 맡겨 둔 회차보다 먼저 — 그 회차를 배치가 띄우기 전에 새 번호의 가드가 서야 한다
    _move_parked(conn, old, new)
    import talkdraft  # 함수 안 — 위와 같다
    talkdraft.follow(old, new)              # 글 칸에 쓰던 글도 새 번호로(이슈 #20783). 못 옮겨도 던지지 않는다
    return done


def _registry_quiet():
    """세션 등록부 — 못 읽으면 None(경고 없이, 부르는 쪽이 로그로 남긴다)."""
    import sessguard
    try:
        return sessguard.registry_rows()
    except sessguard.RegistryError:
        return None


def announce_live(conn, old, new, registry_rows):
    """새 번호에 묶인 산 세션(소켓이 있는 것)마다 새 번호 안내 글 한 통(`batch._post_live`) → 결과 글 목록. 결과는 새 번호에
    로그 한 줄로 남긴다. 등록부가 None 이면 「못 알렸다」 로그(묶인 세션이 없으면 남기지 않는다), 산 세션이 없으면 로그
    없음. 세션마다 최대 2초 기다리므로 올리기 잠금 밖에서 부른다."""
    import batch       # 함수 안 — batch 는 무거운 모듈이고 순환을 피한다
    import prompt_pieces
    import sessguard
    if registry_rows is None:
        if sessguard._bound(conn, new):
            tracker.add_log(conn, new, f"[팀으로 올림] 세션 등록부를 못 읽어 옛 #{old} 의 세션에 새 번호를 알리지 못했다")
        return []
    note = NEW_NUMBER_NOTE.format(old=old, new=new)
    out = []
    for live in sessguard.live_bound(conn, new, registry_rows):
        if not live.get("sock"):
            continue
        try:
            # 다른 PC 의 세션에는 채우지 않고 넣는다 — 그 PC 가 제 자리로 채운다(이슈 #20676)
            held = batch._post_live(live, note if live.get("pc") else prompt_pieces.fill_machine(note))
        except Exception as e:                          # noqa: BLE001 — 소켓 실패는 결과 글로 남긴다
            out.append(f"{live['bg']} 소켓 실패: {e}")
            continue
        out.append(f"{live['bg']} " + ("들어갔는지 모른다" if held == batch.UNSURE else "승인 창에 걸렸다" if held else "전했다"))
    if out:
        tracker.add_log(conn, new, f"[팀으로 올림] 옛 #{old} 의 세션에 새 번호를 알렸다 — {', '.join(out)}")
    return out


def _announce_quietly(conn, old, new):
    """올리기는 이미 끝났다 — 알리기가 무엇으로 깨져도 새 번호를 돌려주는 길을 막지 않는다."""
    try:
        announce_live(conn, old, new, _registry_quiet())
    except Exception as e:                              # noqa: BLE001
        _warn(f"#{old} → #{new} 산 세션 알리기를 못 했다", str(e))


def _broken(conn, iid, exc):
    """끊긴 올리기의 줄 — 다시 해 볼 갈래(`RETRY_REASONS`)면 `wait` 로, 아니면 `held` 로 막고 한 번 알린다 → 막았나."""
    held = exc.reason not in RETRY_REASONS
    with conn:
        conn.execute("UPDATE team_pending SET state=?, error=? WHERE issue_id=?",
                     ("held" if held else "wait", str(exc), iid))
    if held:
        teampush._notify(f"팀으로 올리기가 막혔다: #{iid}", f"{exc} — 서버가 받지 않아 다시 보내지 않는다", iid,
                       about="", gist="팀으로 올리기가 막혔다 — 서버가 받지 않아 다시 보내지 않는다")
    else:
        _warn(f"#{iid} 올리기를 다음에 다시 한다", str(exc))
    return held


def mark_confirmed(conn, iid, how):
    """사람이 확인한 올리기 줄 표시(이슈 #20080) — `how` 는 `"card"`·`"decision:<번호>"`·`"auto"`(site 설정으로 묻지
    않고 올리다 끊김, 이슈 #20092). 표시가 선 줄은 산 세션을
    기다리지 않는다(`_ready`). 줄이 없으면 아무것도 안 한다."""
    with conn:
        conn.execute("UPDATE team_pending SET confirmed=? WHERE issue_id=?", (how, iid))


def _ready(conn, iid, rows):
    """올려도 되나 — 팀 조건이 사라졌거나 못 닿아 기다리던 보낸 요청(화면 보내기·화면 마킹 보내기)을 사람이 닫았으면(이슈 #20442) 줄을 지우고 거짓, 산 세션이 묶였거나 닿지 않는 PC 에 묶인 세션이 있거나 떴는지 모르는 띄우기가 있으면 거짓(이슈 #20676,
    사람이 확인한 줄 `confirmed` 은 산 세션을 기다리지 않는다 — 이슈 #20080). 서버에 새 팀 이슈를 이미 만든
    줄(`new_id`)은 조건과 상관없이 마저 올린다 — 지우면 서버 팀 이슈는 고아로 남고 옛 번호는 봉하지 않아 둘이 된다
    (판 5 결함 5). 지우기도 `new_id IS NULL` 로 걸어 그새 다른 스레드가 `new_id` 를 적은 줄은 건드리지 않는다."""
    import sessguard  # 함수 안 — 맨 위는 동기화 모듈과 뿌리 모듈만
    row = tracker.get(conn, iid)
    closed_ask = row is not None and row["state"] == "done" and tracker.sent_src(row) in ("screen", "mark")
    if closed_ask or not teamsync.judge_issue(conn, iid):
        with conn:
            gone = conn.execute("DELETE FROM team_pending WHERE issue_id=? AND new_id IS NULL", (iid,)).rowcount
        if gone:
            return False
    line = conn.execute("SELECT confirmed FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    if line is not None and line[0]:
        return True
    try:
        return not (sessguard.live_bound(conn, iid, rows) or sessguard.running_hold(conn, iid, rows))
    except sessguard.RegistryError:                     # 없는 것이 아니라 모르는 것이다 — 다음 바퀴에
        return False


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
            # 막혀 굳으면(`held`) 산 세션에도 한 번 알린다(spec 5.2) — 굳은 줄은 이 바퀴가 다시 고르지 않아 한 번뿐이다.
            # 잠금 밖이다(`_promote_pending` 이 잠금을 풀고 던진다). 확인 없는 줄은 산 세션이 묶이면 여기 오지 않는다.
            if _broken(conn, iid, e):
                _note_live(conn, iid, HELD_NOTE_FMT.format(why=str(e)))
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
    row = tracker.get(conn, iid)
    if row is not None and tracker.is_chat(row):
        return _talk_why(conn, iid)
    if not teamsync.judge_issue(conn, iid):
        return "팀 조건(팀 레포 태그·팀 프로젝트)이 없다"
    return ""


def _talk_why(conn, iid):
    """대화였던 이슈를 아직 올릴 수 없는 까닭(`plainchat.team_refusal`) — 카드는 그대로 내고(`offer`) 누르거나 부르면 말한다."""
    import plainchat   # 함수 안 — `_children` 과 같은 까닭
    return plainchat.team_refusal(conn, iid)


def offer(conn, iid):
    """이슈 상세에 「팀으로 올리기」 카드를 낼까 — 앞 세 거절이 없고 아직 안내 행으로 봉하지 않았다."""
    return not _unfit(conn, iid) and _sealed_id(conn, iid) is None


def refusal(conn, iid, *, confirmed, src, registry_rows):
    """사람 확인 올리기의 거절 까닭 — 빈 값이면 올려도 된다. 차례는 합류 → 번호대 → 팀 조건 → 확인(`confirm=1` 또는
    `--yes`) → 출처(세션이 실린 요청은 거절 — `src` 는 `tracker._src_now()` 꼴 `(kind, detail, session)`).
    세션이 올리는 길은 여기가 아니라 `promote-ask` 의 묻지 않고 올리기다(`auto_check` → `promote_auto`, 이슈 #20092).
    산 세션은 거절 까닭이 아니다(이슈 #20080) — 올린 뒤 새 번호로 잇는다. `registry_rows` 는 부르는 쪽 호환으로만
    남고 더 읽지 않는다."""
    why = _unfit(conn, iid)
    if why:
        return why
    if not confirmed:
        return "확인(confirm=1 또는 --yes)이 없다"
    kind, _detail, session = (tuple(src or ()) + ("", "", ""))[:3]
    if session or kind == "session":
        return "세션은 올리지 못한다 — 사람이 확인한다"
    return _talk_why(conn, iid)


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
            "hits": migrate.scan_issue(conn, row, rules, only=_sent_ids(kids)) if row else []}


def _sent_ids(kids):
    return {t: {r["id"] for r in kids[t]} for t in ("log", "decision", "file")}


# ── 세션이 올리는 올리기 결정(이슈 #20080 spec 5.2) ───────────────────

# 올리기 결정 표시 — 로컬 전용 표(서버로 가지 않는다). `issue_decision` 에 칸을 더하지 않는다(서버 표와 같은 꼴을 지킨다).
# 쓰기 전에 실행한다(`migrate.MAP_SCHEMA` 와 같은 관용구).
ASK_SCHEMA = "CREATE TABLE IF NOT EXISTS promote_ask (did INTEGER PRIMARY KEY, issue_id INTEGER NOT NULL, at TEXT NOT NULL)"
ASK_TITLE = "팀으로 올리기"
WAIT_NOTE = "팀으로 올리기가 팀 서버를 기다린다 — 새 번호 알림이 올 때까지 머지 등록을 하지 마라."
HELD_NOTE_FMT = "팀으로 올리기가 막혔다 — {why}. 사람이 이슈 화면에서 다시 올린다 — 머지 등록을 하지 마라."
ASK_YES = 1                                     # 「팀 이슈로 올린다」 — 답의 보기 번호(1부터, `decisions._read_answer`)


def record_ask(conn, did, iid):
    """결정 `did` 가 이슈 `iid` 의 올리기 결정이다 — 표시를 남긴다(멱등). 커밋한다."""
    with conn:
        conn.execute(ASK_SCHEMA)
        conn.execute("INSERT OR REPLACE INTO promote_ask(did, issue_id, at) VALUES(?, ?, ?)",
                     (int(did), int(iid), tracker._now()))


def is_ask(conn, did):
    """결정 `did` 가 올리기 결정인가 — 표가 없으면 거짓."""
    try:
        return conn.execute("SELECT 1 FROM promote_ask WHERE did=?", (int(did),)).fetchone() is not None
    except sqlite3.OperationalError:
        return False


def _open_ask(conn, iid):
    """이 이슈에 답하지 않은 올리기 결정의 주소(`<iid>.<seq>`) — 없으면 빈 값."""
    try:
        r = conn.execute("SELECT d.issue_id, d.seq FROM promote_ask a JOIN issue_decision d ON d.id=a.did"
                         " WHERE a.issue_id=? AND d.state='open' ORDER BY d.id DESC LIMIT 1", (int(iid),)).fetchone()
    except sqlite3.OperationalError:
        return ""
    return f"{r[0]}.{r[1]}" if r is not None else ""


def ask_refusal(conn, iid):
    """세션의 `promote-ask` 를 받지 않는 까닭 — 빈 값이면 받는다(묻지 않고 올리든 결정을 올리든). 까닭은 봉함(이미
    올렸다), `_unfit` 의 셋, 올라갈 차례인 줄(`wait`·`promoting`), 막힌 줄(`held` — 사람이 카드에서 다시 올린다), 답을
    기다리는 올리기 결정."""
    sealed = _sealed_id(conn, iid)
    if sealed is not None:
        return f"이미 팀 이슈 #{sealed} 로 올렸다"
    why = _unfit(conn, iid)
    if why:
        return why
    pend = conn.execute("SELECT state FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    if pend is not None and pend["state"] in ("wait", "promoting"):
        return "올라갈 차례다 — 서버에 닿으면 올라간다"
    if pend is not None and pend["state"] == "held":
        # 서버가 받지 않아 굳은 줄 — 세션이 다시 쳐도 같은 거절과 폰 알림만 되풀이한다(이슈 #20092 리뷰)
        return "올리기가 막혀 있다 — 사람이 이슈 화면의 「팀으로 올리기」 카드에서 다시 올린다"
    addr = _open_ask(conn, iid)
    if addr:
        return f"올리기 결정 {addr} 가 답을 기다린다"
    return _talk_why(conn, iid)


# ── 묻지 않고 올리기(이슈 #20092) ─────────────────────────────────────
# 사람이 2026-12-08 결정 2447.2 에 「팀레포 올리는 것을 묻지 않고 알아서」라고 적었다. 그래서 세션의 `promote-ask` 는
# 기본으로 결정 없이 곧바로 올린다. 비밀값 패턴이 걸린 이슈만 지금처럼 사람에게 묻는다 — 홈 경로·사용자 이름·호스트·
# 고객사 이름은 개발 이슈 거의 모두에 걸려 막으면 매번 묻게 되므로 걸린 수만 로그에 남긴다(결정 20092.1).

AUTO_KEY = "team.promote_without_asking"        # site.toml `[team] promote_without_asking` — 빼면 켬


def auto_on():
    """세션이 묻지 않고 올려도 되나(site 설정, 기본 켬). 참·거짓이 아닌 값은 경고 한 줄과 거짓 — 묻는 쪽이 안전하다."""
    v = sitecfg.get(AUTO_KEY, True)
    if isinstance(v, bool):
        return v
    _warn(f"site.toml 의 {AUTO_KEY} 는 true 나 false 여야 한다 — 묻는 쪽으로 간다", repr(v))
    return False


AUTO_SCAN_MAX = 16 * 1024 * 1024               # 리포트·첨부 한 개에서 훑는 바이트 상한 — 넘는 꼬리는 못 봤다고 묻는다


@functools.lru_cache(maxsize=1)
def _secretshape():
    """`claude-plugin/lib/secretshape.py` 를 싣는다 — 플러그인 훅과 같은 비밀값 꼴을 쓴다(이슈 #20765)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-plugin", "lib", "secretshape.py")
    spec = importlib.util.spec_from_file_location("secretshape", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _secret_rules(values=None):
    """비밀값 규칙 [(이름, 정규식)] — scrub 패턴(`secret:<종류>`), 플러그인과 함께 쓰는 꼴 다섯(`secretshape.RULES`),
    이 머신의 실제 비밀 값(`secret:value`, `pubgate.secret_hits` 와 같은 출처·길이 하한). `values` 가 None 이면
    이 머신의 값을 읽는다."""
    import pubgate
    from pathlib import Path
    scrub = pubgate.scrub_module()
    rules = [(pubgate._secret_rule(repl), pat) for pat, repl in scrub.PATTERNS]
    rules += _secretshape().RULES
    vals = scrub.load_secret_values(Path.home()) if values is None else values
    vals = sorted({v for v in vals if len(v) >= scrub._MIN_DEDICATED_LEN}, key=len, reverse=True)
    if vals:
        rules.append(("secret:value", re.compile("|".join(re.escape(v) for v in vals))))
    return rules


# 글이 아닌 첨부의 머리 — 정규식 비밀값 검사는 글에만 뜻이 있다(이슈 #20303: 고객 JPG 바이트가 cli-password 에 맞았다)
_BINARY_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"%PDF", b"PK\x03\x04", b"\x1f\x8b", b"BZh",
                 b"\xfd7zXZ", b"7z\xbc\xaf", b"Rar!", b"RIFF", b"II*\x00", b"MM\x00*")
_BINARY_PEEK = 8192                            # NUL 바이트를 찾는 앞부분 — git 의 바이너리 판정과 같은 폭


def _is_binary(data):
    """글이 아닌 바이트인가 — 이미지·PDF·압축 머리로 시작하거나 앞부분에 NUL 이 있다."""
    return data.startswith(_BINARY_MAGIC) or b"\x00" in data[:_BINARY_PEEK]


def _blob_hits(path, rules):
    """파일 하나(리포트 본문·첨부 내용)의 비밀값 걸린 수 → (수, 다 읽었나). 못 읽으면 (0, 참) — 그 파일은 올리기가
    그 자리에서 막혀 알린다(`_read`). 바이너리는 훑지 않고 (0, 참), `.html`(리포트)은 이스케이프를 풀고 훑는다 —
    이스케이프된 자리표시(`&lt;…&gt;`)가 원래 꼴로 돌아가 scrub 패턴의 자리표시 제외를 탄다(이슈 #20303)."""
    try:
        with open(path, "rb") as f:
            data = f.read(AUTO_SCAN_MAX + 1)
    except OSError:
        return 0, True
    if _is_binary(data):
        return 0, True
    text = data[:AUTO_SCAN_MAX].decode("utf-8", "replace")
    if str(path).endswith(".html"):
        text = html.unescape(text)
    return sum(len(rx.findall(text)) for _name, rx in rules), len(data) <= AUTO_SCAN_MAX


def secret_count(conn, iid, *, rules=None):
    """올라갈 것 전부에서 비밀값 걸린 수 → (수, 다 훑었나). 미리 보기(`migrate.scan_issue` — 제목·본문·로그·결정·첨부
    이름)에 더해 실제로 보내는 리포트 본문과 첨부 내용(`_children` 의 report·file)까지 훑는다 — 묻지 않고 올리기에서는
    이 검사가 사람 눈을 대신한다(이슈 #20092 리뷰)."""
    rules = _secret_rules() if rules is None else rules
    row = tracker.get(conn, iid)
    kids = dict(_children(conn, iid))
    n = len(migrate.scan_issue(conn, row, rules, only=_sent_ids(kids))) if row else 0
    whole = True
    for r in kids["report"]:
        k, ok = _blob_hits(issue_report.path_for(iid, r["id"]), rules)
        n, whole = n + k, whole and ok
    for r in kids["file"]:
        k, ok = _blob_hits(issue_file.path_for(iid, r["id"]), rules)
        n, whole = n + k, whole and ok
    return n, whole


def auto_check(conn, iid):
    """묻지 않고 올릴 수 있나 → `(갈 수 있나, 글)`. 갈 수 없으면 글은 결정 배경에 실을 까닭(쉼표 없는 한 문장), 갈 수
    있으면 로그에 남길 걸린 수(「걸린 자리 N, 비밀값 0」). 설정이 꺼졌으면 `(False, "")` — 지금처럼 묻는다. 비밀값이
    걸렸거나 너무 커서 다 훑지 못한 파일이 있으면 묻는다."""
    if not auto_on():
        return False, ""
    secrets, whole = secret_count(conn, iid)
    if secrets:
        return False, f"비밀값이 걸린 자리 {secrets}곳이 있어 묻지 않고 올리지 않았다"
    if not whole:
        return False, "다 훑지 못한 큰 리포트나 첨부가 있어 묻지 않고 올리지 않았다"
    p = preview(conn, iid)
    return True, f"걸린 자리 {len(p['hits'])}, 비밀값 0"


AUTO_LOG_FMT = "[팀으로 올리기] 묻지 않고 올린다 — site 설정 {key} 가 켜져 있다. 개인 값·고객사 이름 {counts}"
AUTO_DONE_FMT = ("promoted #{old} → #{new} — 묻지 않고 팀 이슈로 올렸다. 앞으로 관제소 명령에는 {new} 를 쓴다. 다음:"
                 " `{bin}/commit-renumber {old} {new}` 로 브랜치 커밋 접두를 고치고"
                 " `{bin}/merge-request {new} <브랜치> --green \"<증적>\"` 로 다시 등록한다")
AUTO_WAIT_TEXT = ("waiting #{old} — 묻지 않고 올리려 했으나 팀 서버에 닿지 않아 올라갈 차례에 두었다({why}). "
                  "새 번호 알림이 올 때까지 머지 등록을 하지 마라")


def promote_auto(conn, iid, counts):
    """세션 요청으로 묻지 않고 올린다 → `(새 번호 또는 None, CLI 에 찍을 글)`. 부르는 쪽이 `ask_refusal`·`auto_check` 를
    먼저 본다. 기록 한 줄을 옛 번호에 남긴 뒤 올린다(그 줄도 새 번호로 간다). 끊기면 줄에 확인 표시(`auto`)를 적어
    동기화 바퀴가 산 세션을 기다리지 않고 이어 올리게 한다 — 사람 설정이 곧 확인이다. 커밋한다(트랜잭션 밖에서 부른다)."""
    import config      # 함수 안 — 콘솔 설정 모듈(CLI_BIN)
    tracker.add_log(conn, iid, AUTO_LOG_FMT.format(key=AUTO_KEY, counts=counts))
    try:
        new = promote(conn, iid)
    except TeamPromoteBroken as e:
        held = _broken(conn, iid, e)
        mark_confirmed(conn, iid, "auto")
        if held:
            return None, f"올리기가 막혔다 — {e}. 사람이 이슈 화면에서 다시 올린다 — 머지 등록을 하지 마라"
        return None, AUTO_WAIT_TEXT.format(old=iid, why=str(e))
    except Exception as e:                              # noqa: BLE001 — 뜻밖의 멈춤도 세션이 알게 한다(`promote_on_answer` 와 같다)
        if conn.in_transaction:
            conn.rollback()
        tracker.add_log(conn, iid, f"[팀으로 올리기] 올리기가 멈췄다 — {e}. 이슈 화면 카드에서 다시 올린다")
        return None, f"올리기가 멈췄다 — {e}. 사람이 이슈 화면 카드에서 다시 올린다 — 머지 등록을 하지 마라"
    return new, AUTO_DONE_FMT.format(old=iid, new=new, bin=config.CLI_BIN)


def ask_text(conn, iid, *, why_ask=""):
    """세션이 올릴 올리기 결정 → `(결정 한 줄, 거절 까닭)`. 까닭이 있으면 글은 빈 값이다. 까닭은 `ask_refusal` 과 조립
    실패. 늘 기다리는 결정이다(기본값 없음 — 되돌릴 수 없는 일이 자동 확정되면 안 된다). `why_ask` 는 묻지 않고 올리기를
    멈춘 까닭(`auto_check`) — 있으면 배경 첫 줄로 싣는다."""
    import decisions   # 함수 안 — decisions 는 화면 모듈이다
    why = ask_refusal(conn, iid)
    if why:
        return "", why
    p = preview(conn, iid)
    # 배경 줄에는 「 — 」 를 두지 않는다 — 카드에서 두 줄로 갈린다(`compose_decision` 이 거절한다).
    bg = [why_ask] if why_ask else []
    bg += [f"팀 레포 머지는 팀 이슈에만 달린다, 개인 번호 #{iid} 는 머지 등록이 막힌다",
           f"함께 올라갈 것, 로그 {p['logs']} · 결정 {p['decisions']} · 리포트 {p['reports']} · 첨부 {p['files']}"
           f" · 보낼 커밋 {p['commits_send']}"]
    if p["hits"]:
        bg.append(f"개인 값·고객사 이름이 걸린 자리 {len(p['hits'])}, 이슈 화면 카드에서 본다")
    bg.append("되돌릴 수 없다, 한 번 올라가면 내려오지 않는다")
    text, hints = decisions.compose_decision(
        title=ASK_TITLE, bg=bg,
        opts=["팀 이슈로 올린다 => 새 팀 번호가 생기고 이 세션이 그 번호로 이어 간다",
              "올리지 않는다 => 개인 번호로 남고 팀 레포 머지는 막힌 채다"],
        pick=ASK_YES, why="일이 끝났고 팀 레포 머지를 하려면 팀 이슈여야 한다", wait=True,
        goal=f"#{iid} 의 일을 팀 레포에 머지할 수 있게 팀 이슈로 올린다",
        # 「리포트」 낱말이 볼 길을 요구한다 — 볼 것은 카드가 선 이슈 화면이다(spec 5.2).
        see=[f"이슈 화면의 팀으로 올리기 카드 => /issues/{iid}"])
    if hints:
        return "", f"결정 글을 조립하지 못했다 — {'; '.join(hints)}"
    return text, ""


def _note_live(conn, iid, text):
    """옛 번호에 묶인 산 세션(소켓이 있는 것)마다 글 한 통 — 올리기 잠금 밖에서 부른다(세션마다 최대 2초)."""
    import batch       # 함수 안 — `announce_live` 와 같은 이유
    import sessguard
    rows = _registry_quiet()
    if rows is None:
        tracker.add_log(conn, iid, "[팀으로 올리기] 세션 등록부를 못 읽어 산 세션에 기다리라고 알리지 못했다")
        return
    for live in sessguard.live_bound(conn, iid, rows):
        if not live.get("sock"):
            continue
        try:
            batch._post_live(live, text)
        except Exception as e:                          # noqa: BLE001 — 알리기는 부가 기능
            _warn(f"#{iid} 세션 {live['bg']} 에 올리기 대기를 못 알렸다", str(e))


def promote_on_answer(conn, did, opt, by, src):
    """올리기 결정 `did` 에 답이 저장된 뒤 — 사람이 화면에서 「팀 이슈로 올린다」를 골랐으면 그 자리에서 올린다 → 새 번호,
    아니면 None. 사람인가는 요청 출처(`src` = `tracker._src_now()`)와 `by` 로 가른다 — `answered_by` 는 보지 않는다(세션이
    플래그 없이 `issue-answer` 를 쳐도 `user` 로 남는다). 올리기 결정이 아니거나 다른 보기면 아무것도 안 한다. 사람이 아니면
    옛 번호에 로그 한 줄. 끊기면 줄에 「결정으로 확인함」을 적고(동기화 바퀴가 산 세션을 기다리지 않고 이어 올린다) 산
    세션에 기다리라는 글 한 통. 커밋한다(트랜잭션 밖에서 부른다)."""
    if opt != ASK_YES or not is_ask(conn, did):
        return None
    d = tracker.get_decision(conn, did)
    if d is None:
        return None
    iid = int(d["issue_id"])
    kind, _detail, session = (tuple(src or ()) + ("", "", ""))[:3]
    if by != "user" or kind != "web" or session:
        tracker.add_log(conn, iid, f"[팀으로 올리기] 결정 {iid}.{d['seq']} 는 사람이 화면에서 고른 답이 아니라 올리지 않았다")
        return None
    sealed = _sealed_id(conn, iid)
    if sealed is not None:                              # 그새 카드로 올렸다 — 재개는 그 새 번호로
        return sealed
    why = refusal(conn, iid, confirmed=True, src=src, registry_rows=None)
    if why:
        tracker.add_log(conn, iid, f"[팀으로 올리기] 올리지 않았다 — {why}")
        return None
    try:
        return promote(conn, iid)
    except TeamPromoteBroken as e:
        held = _broken(conn, iid, e)
        mark_confirmed(conn, iid, f"decision:{did}")
        _note_live(conn, iid, HELD_NOTE_FMT.format(why=str(e)) if held else WAIT_NOTE)
        return None
    except Exception as e:                              # noqa: BLE001 — 뜻밖의 멈춤도 사람과 세션이 알게 한다
        # 확인 표시는 남기지 않는다 — 같은 실패를 동기화 바퀴가 사람 없이 되풀이하면 안 된다. 카드가 다시 올린다.
        if conn.in_transaction:
            conn.rollback()
        tracker.add_log(conn, iid, f"[팀으로 올리기] 올리기가 멈췄다 — {e}. 이슈 화면 카드에서 다시 올린다")
        _note_live(conn, iid, HELD_NOTE_FMT.format(why=str(e)))
        return None


def new_decision_ids(conn, dids):
    """옛 번호 결정 id 들 → 올린 새 번호의 결정 id 들(대응표 `migrate_map` 의 `decision`, 로컬 사본 행 id 와 같다).
    대응이 없는 것은 뺀다(올리기 전 결정이 아니다)."""
    out = []
    for d in dids or ():
        m = _mapped(conn, "decision", d)
        if m is not None:
            out.append(int(m))
    return out
