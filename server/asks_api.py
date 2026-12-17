"""팀원 요청(이슈 #20494) 끝점 — 초안·파일·목록·읽기, 보내기·공 넘기기·끝내기(설계서 5.2).

모두 `gate=False` 다 — 공용 스킬은 관제소가 아니라 판 머리를 안 보낸다. 요청 토큰과 연결 토큰이 같이 쓰고(`who="ask"`), **보내기와
공 넘기기만** 사람 몫이다: 요청 토큰은 403 `ask_only`, `src.kind` 가 `web`(로그인한 화면)이 아니면 403 `person_only`.
번호 경로는 `api._table()` 이 한 행씩 받는 접두 행(`/api/v1/asks/`)이 고르고, 이 행의 본문 상한은 파일 한 개(20MB)지만
JSON 끝점은 `Ctx.json` 이 1 MiB 로 다시 잰다.

- **못 보는 요청은 없는 번호와 같다.** 번호로 읽고 쓰는 끝점은 먼저 `asks.can_see` 를 재어 없는 번호와 같은 404(`없는 요청이다`)를
  낸다 — 본문을 읽기 전이다. 그다음에야 403(보이지만 몫이 아님)이다.
- **초안 쓰기는 일지 없이 커밋한다**(`run_draft`). `api.run_write` 는 일지 행이 없는 쓰기를 되돌려서 못 쓴다. `op_seen` 규칙은
  같다: 같은 (사람, `op_id`)에 같은 경로·같은 본문이면 `replayed` 를 달아 돌려주고 아무것도 다시 쓰지 않는다. 다만 `op_seen` 에는 초안·파일의
  번호(와 `rev`)만 적어(글이 30일 남지 않게) 다시 올 때 지금 있는 부른 사람의 초안·파일은 지금 꼴로, 없으면 그 최소 꼴로 답한다.
- **파일 본문.** 파일을 쓴 `tx` 를 버리면 본문을 지우고(`cleanup`), 본문 지우기는 커밋 뒤에 한다(`after`). 모든 쓰기는 시작할 때
  `askfile.sweep` 으로 기한 지난 본문을 치운다(「다음 쓰기 때 지운다」).
- **보내기·공 넘기기·끝내기**(`do_send`·`do_turn`·`do_close`)는 포털도 바로 부른다 — `ctx.req` 를 안 읽고 `(body, raw)` 만 본다.
  차례는 ① 못 보는 번호 404 ② 같은 `op_id` 의 재생(초안이 없어졌거나 상태가 바뀌었어도 처음 응답) ③ 사람인가 ④ 상태와 칸
  ⑤ 비밀값(쓰기 잠금 밖 — 파일까지 훑으면 길다) ⑥ 트랜잭션 하나다. **상태·`rev`·받는 사람은 트랜잭션 안에서 다시 잰다**(`BEGIN
  IMMEDIATE`) — 둘이 함께 눌러도 하나만 이기고, 훑은 뒤 바뀐 초안은 안 나간다."""
import dataclasses
import datetime as _dt
import hashlib
import json
import re
import time
import types

import tracker

from server import api, askfile, asks, asksecret, blobs, conntoken, db, journal
from server.app import ApiError, json_response

BOXES = ("in", "out")
OCTET = "application/octet-stream"
DUE_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?")      # 답 기한 — 서버 시각(`tracker._now()` 와 같은 꼴), 초는 없어도 된다


# ── 한 번의 쓰기 ──────────────────────────────────────────────────────

def _minimal(out):
    """`op_seen` 에 적을 응답 — 초안과 파일은 번호(와 초안의 `rev`)만 남긴다. 글을 지우거나 초안을 버린 뒤에도 옛 글이 30일 남지 않게 한다."""
    out = dict(out)
    if isinstance(out.get("draft"), dict):
        out["draft"] = {"id": out["draft"]["id"], "rev": out["draft"]["rev"]}
    if isinstance(out.get("file"), dict):
        out["file"] = {"id": out["file"]["id"]}
    return out


def _draft_seen(conn, who, op_id, route, sha):
    """`api._seen` 의 초안판 — 같은 (사람, `op_id`)에 같은 경로·본문이면 처음 응답에 `replayed` 를 달아 돌려주되, 초안과 파일은 **지금** 있고
    부른 사람의 것이면 지금 꼴로, 없으면 적어 둔 최소(`id`·`rev`)로 낸다. 본문이 다르면 409 `op_conflict`. 다시 쓰는 것은 없다."""
    row = conn.execute("SELECT route, body_sha, code, response FROM op_seen WHERE user_id=? AND op_id=?",
                       (who.user_id, op_id)).fetchone()
    if row is None:
        return None
    if row["route"] != route or row["body_sha"] != sha:
        return ApiError(409, "op_conflict", "같은 op_id 로 다른 쓰기를 보냈다").response()
    body = json.loads(row["response"])
    if isinstance(body.get("draft"), dict):
        try:
            body["draft"] = asks.draft_get(conn, who.user_id, body["draft"]["id"])
        except ApiError:
            pass
    if isinstance(body.get("file"), dict):
        f = conn.execute("SELECT * FROM ask_file WHERE id=? AND owner_id=?", (body["file"]["id"], who.user_id)).fetchone()
        if f is not None:
            body["file"] = askfile.file_dict(f)
    body["epoch"] = db.epoch(conn)
    body["replayed"] = True
    return json_response(row["code"], body)


def run_draft(ctx, op_id, body_key, work):
    """초안·파일 쓰기 한 번. `work(cleanup, after)` 는 `tx` 안에서 쓰고 `(코드, 사전)` 을 낸다 — `cleanup` 은 버릴 때 부르는 함수들,
    `after` 는 커밋 **뒤**에 부르는 함수들이다. 일지 행은 안 쓴다. `op_seen` 에는 글 없는 최소 응답만 적는다(`_minimal`)."""
    conn, who = ctx.conn, ctx.who
    route = f"{ctx.req.method} {ctx.req.path}"
    sha = hashlib.sha256(body_key).hexdigest()
    cleanup, after = [], []
    try:
        with db.tx(conn, on_abort=cleanup):
            hit = _draft_seen(conn, who, op_id, route, sha)
            if hit is not None:
                raise api._Seen(hit)
            conn.execute("DELETE FROM op_seen WHERE at < ?", (api._cutoff(),))
            code, obj = work(cleanup, after)
            out = {**obj, "epoch": db.epoch(conn), "seq": None}
            api._record(conn, who, op_id, route, sha, code, _minimal(out))
    except api._Seen as s:
        return s.resp
    for fn in after:
        fn()
    return json_response(code, out)


def _tidy(ctx):
    """쓰기마다 시작할 때 — 기한 지난 본문과 오래 묵은 초안을 치운다. 막히거나 디스크가 실패하면 삼킨다."""
    try:
        askfile.sweep(ctx.conn, int(time.time()))
    except (db.DbBusy, db.IoError):          # 정리는 다음 쓰기가 다시 한다 — 정리 때문에 사람이 친 글을 잃지 않는다
        pass


def _ask_or_404(ctx, iid):
    """볼 수 있는 요청 — 없는 번호와 못 보는 번호는 같은 404 다."""
    ask = asks.ask_of(ctx.conn, iid)
    if ask is None or not asks.can_see(ctx.conn, ctx.who.login, iid):
        raise api.not_found("요청이")
    return ask


def _recipient_or_403(ctx, ask):
    if (ask["to_login"] or "").lower() != ctx.who.login.lower():
        raise ApiError(403, "not_recipient", "답 초안은 요청을 받은 사람만 쓴다")


# ── 읽기 ──────────────────────────────────────────────────────────────

def _people(conn):
    """켜진 사람들 — 받는 사람을 고를 목록."""
    return [dict(r) for r in conn.execute("SELECT github_login AS login, name FROM user"
                                          " WHERE kind='person' AND disabled=0 AND github_login<>'' ORDER BY id")]


def _repos(conn):
    return [journal.repo_row(conn, r[0]) for r in conn.execute("SELECT key FROM repo WHERE enabled=1 ORDER BY key")]


def get_asks(ctx):
    """`GET /asks?box=in|out` — 내가 받은·보낸 요청. 요청 토큰은 `/people`·`/repos` 를 못 부르므로 `me`·켜진 사람·켜진 팀 레포를 함께 싣는다."""
    conn, who = ctx.conn, ctx.who
    box = ctx.req.arg("box", "in") or "in"
    if box not in BOXES:
        raise api.bad_request(f"box 는 {'·'.join(BOXES)} 가운데 하나다", ["box"])
    return api.ok(200, {"box": box, "asks": asks.box_rows(conn, who.login, box),
                        "me": {"login": who.login, "name": who.name}, "people": _people(conn), "repos": _repos(conn)}, conn)


def get_ask(ctx, iid):
    """`GET /asks/<번호>` — 요청과 물음·답·파일 목록(`asks.view`). 받은 사람이 쓰던 답 초안이 있으면 함께 싣는다."""
    conn = ctx.conn
    _ask_or_404(ctx, iid)
    mine = conn.execute("SELECT id FROM ask_draft WHERE owner_id=? AND kind='answer' AND issue_id=?",
                        (ctx.who.user_id, iid)).fetchone()
    return api.ok(200, {"ask": asks.view(conn, iid),
                        "answer_draft": asks.draft_get(conn, ctx.who.user_id, mine["id"]) if mine else None}, conn)


def _file_response(ctx, row):
    data = askfile.read(ctx.conn, row["id"])
    if data is None:
        raise ApiError(404, "file_missing", "파일이 없다")
    return askfile.view_response(row, data, download=ctx.req.arg("dl", "") == "1")


def get_ask_file(ctx, iid, fid):
    """`GET /asks/<번호>/files/<파일>` — 볼 수 있는 사람만. 기한이 지났으면 410, 본문이 디스크에 없으면 404 `file_missing`."""
    _ask_or_404(ctx, iid)
    row = ctx.conn.execute("SELECT * FROM ask_file WHERE id=? AND issue_id=?", (fid, iid)).fetchone()
    if row is None:
        raise api.not_found("파일이")
    if askfile.expired(row):
        raise ApiError(410, "file_expired", "기한이 지났다")
    return _file_response(ctx, row)


def get_drafts(ctx):
    return api.ok(200, {"drafts": asks.draft_list(ctx.conn, ctx.who.user_id)}, ctx.conn)


def get_draft(ctx, did):
    return api.ok(200, {"draft": asks.draft_get(ctx.conn, ctx.who.user_id, did)}, ctx.conn)


def get_draft_file(ctx, did, fid):
    """초안의 파일 — 올린 사람만 연다. 남의 것은 404."""
    asks.draft_get(ctx.conn, ctx.who.user_id, did)
    row = ctx.conn.execute("SELECT * FROM ask_file WHERE id=? AND draft_id=? AND owner_id=?",
                           (fid, did, ctx.who.user_id)).fetchone()
    if row is None:
        raise api.not_found("파일이")
    return _file_response(ctx, row)


# ── 쓰기 ──────────────────────────────────────────────────────────────

def save_draft(ctx):
    """`POST /asks/drafts` — 요청 초안을 넣거나(`draft_id` 없이) 고친다(`draft_id` 와 읽은 `rev`). 온 칸만 덮는다."""
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    raw, body = ctx.json({"op_id", "draft_id", "rev"} | set(asks.REQUEST_KEYS))
    op_id = api.op_id_of(body["op_id"])
    draft_id, rev = api.int_of(body.get("draft_id"), "draft_id", none=True), api.int_of(body.get("rev"), "rev", none=True)
    given = {k: body[k] for k in asks.REQUEST_KEYS if k in body}

    def work(cleanup, after):
        d = asks.draft_save(conn, who.user_id, "request", given, by="agent", draft_id=draft_id, rev=rev)
        return (201 if d["rev"] == 1 else 200), {"draft": d}

    return run_draft(ctx, op_id, raw, work)


def drop_draft(ctx, did):
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    try:
        asks.draft_get(conn, who.user_id, did)
        missing = None
    except ApiError as e:       # 이미 버린 초안에 같은 op_id 가 다시 오면 처음 응답을 돌려줘야 하니 바로 404 를 내지 않는다
        if e.code != 404:
            raise
        missing = e
    try:
        raw, body = ctx.json({"op_id", "rev"})
        op_id, rev = api.op_id_of(body["op_id"]), api.int_of(body.get("rev"), "rev", none=True)
    except ApiError:
        if missing is not None:
            raise missing
        raise

    def work(cleanup, after):
        cur = asks.draft_get(conn, who.user_id, did)
        mine = cur["by"] == "person" or any(not r.get(asks.AI) for r in cur["body"].get("answers", ()))    # 에이전트가 제 줄을 다시 올려도 사람이 쓴 줄은 남는다
        if cur["kind"] == "answer" and mine and cur["rev"] != rev:    # 사람이 저장해 둔 답은 읽은 rev 로만 버린다 — 저장과 같은 막이
            raise ApiError(409, "rev_changed", "사람이 저장해 둔 답 초안이다 — 지금 초안을 읽고 그 rev 로 버려라", draft=cur)
        return 200, {"draft": asks.draft_drop(conn, who.user_id, did, after=after)}
    return run_draft(ctx, op_id, raw, work)


def add_draft_file(ctx, did):
    """`POST /asks/drafts/<초안>/files?op_id=&name=&days=` — 날 본문(`application/octet-stream`). 날수는 1·7·30, 없으면 7."""
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    q = blobs._query(ctx, ("op_id", "name", "days"))
    op_id = api.op_id_of(q["op_id"])
    asks.draft_get(conn, who.user_id, did)
    days = askfile.DEFAULT_DAYS
    if q["days"] is not None:
        if not q["days"].isdecimal():
            raise api.bad_request(f"days 는 {'·'.join(map(str, askfile.DAYS))} 가운데 하나다", ["days"])
        days = int(q["days"])
    if ctx.ctype() != OCTET:
        raise ApiError(415, "bad_type", f"파일 본문은 {OCTET} 이다")
    data = ctx.body(askfile.MAX_BYTES)

    def work(cleanup, after):
        f = askfile.add(conn, who.user_id, did, q["name"] or "", data, days, cleanup=cleanup)
        return 201, {"file": f, "draft": asks.draft_get(conn, who.user_id, did)}

    return run_draft(ctx, op_id, blobs._body_key(data, q), work)


def drop_draft_file(ctx, did, fid):
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    asks.draft_get(conn, who.user_id, did)
    raw, body = ctx.json({"op_id"})

    def work(cleanup, after):
        f = askfile.drop(conn, who.user_id, did, fid, after=after)
        return 200, {"file": f, "draft": asks.draft_get(conn, who.user_id, did)}

    return run_draft(ctx, api.op_id_of(body["op_id"]), raw, work)


def off_file(ctx, iid, fid):
    """`POST /asks/<번호>/files/<파일>/off` — 물은 사람이 파일을 끈다. 기한을 지금으로 적고 일지에 `ask` 변경 한 줄이 나간다."""
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    ask = _ask_or_404(ctx, iid)
    if (ask["from_login"] or "").lower() != who.login.lower():
        raise ApiError(403, "not_sender", "파일은 요청을 보낸 사람만 끌 수 있다")
    raw, body = ctx.json({"op_id"})

    def work(j, cleanup):
        f = askfile.off(conn, j, who.login, iid, fid)
        return 200, {"file": f, "ask": asks.view(conn, iid)}

    return api.run_write(ctx, api.op_id_of(body["op_id"]), raw, ("direct", ""), work)


def save_answer(ctx, iid):
    """`POST /asks/<번호>/draft` — 답 초안. 받은 사람만, 답을 기다리는 동안만 쓰고, 에이전트가 올리므로 사실 물음만 받는다."""
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    ask = _ask_or_404(ctx, iid)
    _recipient_or_403(ctx, ask)
    raw, body = ctx.json({"op_id", "answers", "rev"}, required=("op_id", "answers"))
    rev = api.int_of(body.get("rev"), "rev", none=True)

    def work(cleanup, after):
        d = asks.draft_save(conn, who.user_id, "answer", {"answers": body["answers"]}, by="agent", issue_id=iid, rev=rev)
        return (201 if d["rev"] == 1 else 200), {"draft": d}

    return run_draft(ctx, api.op_id_of(body["op_id"]), raw, work)


# ── 보내기·공 넘기기·끝내기 ───────────────────────────────────────────

def _at(ctx, path):
    """`op_seen` 이 적는 경로를 끝점의 것으로 고정한 ctx — 포털과 API 어느 쪽에서 불러도 같은 쓰기로 친다."""
    return dataclasses.replace(ctx, req=types.SimpleNamespace(method="POST", path=api.API + path))


def _replay(ctx, body, raw):
    """이 `op_id` 로 이미 끝난 쓰기면 처음 응답(`replayed`), 같은 `op_id` 로 다른 본문이면 409 `op_conflict`, 아니면 None."""
    op_id = body.get("op_id")
    if not isinstance(op_id, str):
        return None
    return api._seen(ctx.conn, ctx.who, op_id, f"{ctx.req.method} {ctx.req.path}", hashlib.sha256(raw).hexdigest())


def _person_src(body):
    """사람이 로그인한 화면에서 누른 것인가 — 아니면 403 `person_only`. → `run_write` 의 출처."""
    src = api.src_of(body.get("src"))
    if src[0] != "web":
        raise ApiError(403, "person_only", "보내기는 사람이 로그인한 화면에서 누른다")
    return src


def _scan(parts, allow):
    """비밀값이 걸리면 422 `secret_found`(`hits` 와, 「비밀값이 아니다」를 누를 때 함께 낼 `allow`). 값은 안 싣는다."""
    found = asksecret.hits(parts)
    if not found:
        return
    if len(found) > asksecret.MAX_HITS:
        raise ApiError(422, "secret_found", "비밀값으로 보이는 곳이 너무 많아 보내지 않았다 — 글이나 파일을 고친다", hits=list(found), allow=None)
    key = asksecret.allow_of(found)
    if allow != key:
        raise ApiError(422, "secret_found", "비밀값으로 보이는 곳이 있어 보내지 않았다 — 지우거나, 비밀값이 아니면 그렇다고 하고 다시 보낸다",
                       hits=list(found), allow=key)


def _item_parts(items):
    for n, it in enumerate(items, 1):
        yield f"물음 {n}", it["title"]
        for k, o in enumerate(it["options"], 1):
            yield f"물음 {n} 보기 {k}", o


def _draft_parts(conn, draft, fields):
    """보낼 초안의 글 전부 — 파일 이름도 글이고, 파일 본문은 글만 훑는다(`askfile.scan_text_of` — UTF-8, 글 확장자의 UTF-16·CP949 등. 그림·압축 같은 바이너리는 건너뛴다). 이름 자체가 걸린
    파일은 칸 이름에 그 이름을 안 적는다."""
    yield "제목", fields["title"]
    yield "본문", fields["body"]
    yield from _item_parts(fields["items"])
    for n, f in enumerate(draft["files"], 1):
        yield f"파일 이름 {n}", f["name"]
    for n, f in enumerate(draft["files"], 1):
        data = askfile.read(conn, f["id"])
        if data is None:
            raise ApiError(422, "file_missing", "본문이 없는 파일이 있다 — 빼고 다시 단다", file=f["id"])
        text = askfile.scan_text_of(f["name"], data)
        if text is not None:
            yield (f"파일 {n}" if asksecret.hits([("", f["name"])]) else f"파일 {f['name']}"), text


def _login(conn, login, field):
    try:
        return api.person_login(conn, login)
    except ApiError as e:
        raise ApiError(e.code, e.error, e.message, fields=[field], people=_people(conn)) from None


def _due(value):
    value = value.strip()
    if not value:
        return ""
    try:
        if not DUE_RE.fullmatch(value):
            raise ValueError
        return _dt.datetime.fromisoformat(value).strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        raise ApiError(422, "bad_due", "답 기한은 YYYY-MM-DDTHH:MM 꼴이다", fields=["due_at"]) from None


def _items(items, missing):
    """물음 목록의 마지막 검사 → 보낼 꼴. `missing` 은 함께 짚을 빈 칸 이름들이다."""
    out, empty, quo = asks.clean_items(items)
    missing = missing + (["items"] if empty or not out else [])
    if missing:
        raise ApiError(422, "incomplete", "빈 칸이 있어 보내지 않았다", fields=missing, seqs=empty)
    if quo:
        raise ApiError(422, "bad_option", f"「{tracker.STATUS_QUO_PREFIX}」로 시작하는 보기는 쓰지 않는다", fields=["items"], seqs=quo)
    return out


def _send_fields(conn, who, b):
    """초안 본문 → 보낼 값(`asks.send` 의 `fields`). 빈 칸은 422 `incomplete`, 서버에 없거나 꺼진 사람은 422 `unknown_person` 과 사람 목록,
    꺼졌거나 없는 레포는 422 `unknown_repo` 와 레포 목록."""
    items = _items(b["items"], [k for k in ("to", "title", "repo") if not b[k].strip()])
    to = _login(conn, b["to"], "to")
    if to.lower() == who.login.lower():
        raise ApiError(422, "to_self", "자기에게는 보내지 않는다", fields=["to"])
    repo = b["repo"].strip()
    if conn.execute("SELECT 1 FROM repo WHERE key=? AND enabled=1", (repo,)).fetchone() is None:
        raise ApiError(422, "unknown_repo", "켜진 팀 레포가 아니다", fields=["repo"], repos=_repos(conn))
    viewers = []
    if b["visible"] == "picked":
        viewers = [v for v in dict.fromkeys(_login(conn, v, "viewers") for v in b["viewers"] if v.strip())
                   if v.lower() not in (to.lower(), who.login.lower())]
    return {"to": to, "title": b["title"].strip(), "body": b["body"], "repo": repo, "due_at": _due(b["due_at"]),
            "visible": b["visible"], "viewers": viewers, "items": items}


def _request_draft(conn, who, did):
    d = asks.draft_get(conn, who.user_id, did)
    if d["kind"] != "request":
        raise api.not_found("초안이")
    return d


def _same_rev(draft, rev):
    if draft["rev"] != rev:
        raise ApiError(409, "rev_changed", "읽은 뒤 초안이 바뀌어 보내지 않았다 — 지금 초안을 보고 다시 보낸다", draft=draft)


def do_send(ctx, draft_id, body, raw):
    """요청 초안을 보낸다 → 201 `{"ask": asks.view}`. `body` 는 `op_id`·`rev`·`allow`(없어도 된다)·`src`, `raw` 는 같은 `op_id` 로 같은 쓰기인지
    가르는 바이트다(포털은 폼의 날 본문)."""
    api.check_kind(ctx.who, "person")
    ctx = _at(ctx, f"/asks/drafts/{draft_id}/send")
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    hit = _replay(ctx, body, raw)          # 보낸 초안은 이미 없다 — 404 보다 먼저 본다
    if hit is not None:
        return hit
    draft = _request_draft(conn, who, draft_id)
    op_id, src, rev = api.op_id_of(body.get("op_id")), _person_src(body), api.int_of(body.get("rev"), "rev")
    _same_rev(draft, rev)
    _scan(_draft_parts(conn, draft, _send_fields(conn, who, draft["body"])), body.get("allow"))

    def work(j, cleanup):
        now = _request_draft(conn, who, draft_id)
        _same_rev(now, rev)                # 훑은 것과 같은 글·같은 파일인가(파일을 달거나 빼도 rev 가 오른다)
        iid = asks.send(conn, j, who.login, draft_id, _send_fields(conn, who, now["body"]), int(time.time()))
        return 201, {"ask": asks.view(conn, iid)}

    return api.run_write(ctx, op_id, raw, src, work)


_TURN_KEYS = {"answer": ("rev", "answers"), "ask_back": ("text",), "resend": ("text",), "ask_more": ("items",),
              "decline": ("text",), "withdraw": ("text",)}


def _turn_given(body):
    """본문 → (동작, 그 동작의 칸). 그 동작이 안 쓰는 칸에 값이 있으면 400 — 사람이 쓴 글을 말없이 버리지 않는다."""
    action = body.get("action")
    if not isinstance(action, str) or action not in _TURN_KEYS:
        raise api.bad_request(f"action 은 {'·'.join(_TURN_KEYS)} 가운데 하나다", ["action"])
    extra = [k for k in ("rev", "answers", "text", "items") if body.get(k) not in (None, "", []) and k not in _TURN_KEYS[action]]
    if extra:
        raise api.bad_request(f"{action} 에 쓰지 않는 칸이 있다", extra)
    given = {}
    if action == "answer":
        given = {"answers": body.get("answers") or [], "rev": api.int_of(body.get("rev"), "rev", none=True)}
    elif action == "ask_more":
        given["items"] = _items(asks.request_body({"items": body.get("items") or []})["items"], [])
    else:
        given["text"] = api.str_of(body.get("text") or "", "text").strip()
        if not given["text"] and action != "withdraw":
            raise ApiError(422, "incomplete", "글이 비었다", fields=["text"])
    return action, given


def _turn_parts(given):
    if given.get("text"):
        yield "글", given["text"]
    yield from _item_parts(given.get("items", ()))
    for a in given.get("answers", ()):
        yield f"답 {a['seq']}", a.get("answer", "")
        yield f"근거 {a['seq']}", a.get("basis", "")


def _turn_check(conn, who, iid, action, given):
    """이 동작을 지금 할 수 있나 → `asks.turn` 에 넘길 것(`ask`·답 계획·답 초안 번호). 잠금 밖에서 한 번, 트랜잭션 안에서 한 번."""
    ask = asks.ask_of(conn, iid)
    asks.check_turn(conn, ask, who.login, action)
    if asks.TURNS[action][2] == "waiting":       # 공이 받은 사람에게 간다 — 꺼진 사람에게는 못 보낸다(거두기는 된다)
        _login(conn, ask["to_login"], "to")
    if action != "answer":
        return ask, [], None
    mine = conn.execute("SELECT id FROM ask_draft WHERE owner_id=? AND kind='answer' AND issue_id=?", (who.user_id, iid)).fetchone()
    if mine is not None:
        _same_rev(asks.draft_get(conn, who.user_id, mine["id"]), given["rev"])
    return ask, asks.answer_plan(conn, ask, given["answers"]), mine["id"] if mine is not None else None


def do_turn(ctx, iid, body, raw):
    """공을 넘긴다 → 200 `{"ask": asks.view}`. `body` 는 `op_id`·`action`·`src` 와 그 동작의 칸(`_TURN_KEYS`), `allow`."""
    api.check_kind(ctx.who, "person")
    ctx = _at(ctx, f"/asks/{iid}/turn")
    conn, who, after = ctx.conn, ctx.who, []
    _tidy(ctx)
    _ask_or_404(ctx, iid)
    hit = _replay(ctx, body, raw)
    if hit is not None:
        return hit
    op_id, src = api.op_id_of(body.get("op_id")), _person_src(body)
    action, given = _turn_given(body)
    _turn_check(conn, who, iid, action, given)
    if given.get("text") or given.get("items") or given.get("answers"):      # 나갈 글이 없으면(글 없는 거두기) 규칙 파일이 없어도 된다
        _scan(_turn_parts(given), body.get("allow"))

    def work(j, cleanup):
        ask, answers, mine = _turn_check(conn, who, iid, action, given)
        asks.turn(conn, j, who.login, ask, action, text=given.get("text", ""), items=given.get("items", ()), answers=answers)
        if mine is not None:
            asks.draft_drop(conn, who.user_id, mine, after=after)
        return 200, {"ask": asks.view(conn, iid)}

    resp = api.run_write(ctx, op_id, raw, src, work)
    for fn in after:
        fn()
    return resp


def do_close(ctx, iid, body, raw):
    """물은 사람이 끝낸다 → 200 `{"ask": asks.view}`. 새 글이 안 나가서 요청 토큰으로도 되고 `src` 도 안 가린다. `body` 는 `op_id`(와 `src`)."""
    api.check_kind(ctx.who, conntoken.ASK)
    ctx = _at(ctx, f"/asks/{iid}/close")
    conn, who = ctx.conn, ctx.who
    _tidy(ctx)
    _ask_or_404(ctx, iid)
    hit = _replay(ctx, body, raw)
    if hit is not None:
        return hit

    def work(j, cleanup):
        ask = asks.ask_of(conn, iid)
        asks.check_turn(conn, ask, who.login, "close")
        asks.turn(conn, j, who.login, ask, "close")
        return 200, {"ask": asks.view(conn, iid)}

    return api.run_write(ctx, api.op_id_of(body.get("op_id")), raw, api.src_of(body.get("src")), work)


def send_draft(ctx, did):
    """`POST /asks/drafts/<초안>/send`. 남의 초안과 없는 초안은 본문이 틀려도 같은 404 다."""
    api.check_kind(ctx.who, "person")
    try:
        raw, body = ctx.json({"op_id", "rev", "allow", "src"})
    except ApiError:
        _request_draft(ctx.conn, ctx.who, did)
        raise
    return do_send(ctx, did, body, raw)


def turn_ask(ctx, iid):
    api.check_kind(ctx.who, "person")
    _ask_or_404(ctx, iid)
    raw, body = ctx.json({"op_id", "action", "rev", "answers", "text", "items", "allow", "src"})
    return do_turn(ctx, iid, body, raw)


def close_ask(ctx, iid):
    _ask_or_404(ctx, iid)
    raw, body = ctx.json({"op_id", "src"})
    return do_close(ctx, iid, body, raw)


# 접두 행 하나(`who="ask"`)가 모두 받는다 — 사람 몫인 보내기와 공 넘기기는 끝점이 맨 먼저 요청 토큰을 403 `ask_only` 로 거절한다
ROUTES = [
    ("GET", r"/asks/drafts", get_drafts),
    ("GET", r"/asks/drafts/(\d+)", get_draft),
    ("GET", r"/asks/drafts/(\d+)/files/(\d+)", get_draft_file),
    ("GET", r"/asks/(\d+)", get_ask),
    ("GET", r"/asks/(\d+)/files/(\d+)", get_ask_file),
    ("POST", r"/asks/drafts", save_draft),
    ("POST", r"/asks/drafts/(\d+)/drop", drop_draft),
    ("POST", r"/asks/drafts/(\d+)/files", add_draft_file),
    ("POST", r"/asks/drafts/(\d+)/files/(\d+)/drop", drop_draft_file),
    ("POST", r"/asks/(\d+)/files/(\d+)/off", off_file),
    ("POST", r"/asks/(\d+)/draft", save_answer),
    ("POST", r"/asks/drafts/(\d+)/send", send_draft),
    ("POST", r"/asks/(\d+)/turn", turn_ask),
    ("POST", r"/asks/(\d+)/close", close_ask),
]
