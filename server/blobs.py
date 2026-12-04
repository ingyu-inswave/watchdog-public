"""리포트·첨부 올리기와 내려받기(이슈 #2294 판 B 2.3·3.7) — 날 본문 끝점.

**저장 몫만 싣는다.** `issue_report`·`issue_file` 의 저장 함수(`save`·`save_with_bundle`·`read`·`unpack_upload`·
`extract_next`·상수)를 그대로 부르고, 화면 함수(`issue_report_view`·`issue_file_view`)는 콘솔만 부른다.

- **올리는 꼴**은 `bin/issue-report` 가 콘솔에 올리는 꼴 그대로다. 묶음이 없으면 HTML 날 본문(`text/html`), 있으면
  `issue_report.pack_upload` 의 tar(`report.html` + `a/<경로>`, `application/x-tar`). 서버는 `unpack_upload` 로 같은
  검사(경로 정규형, 정규 파일만)를 하고, 묶음 링크(`bundle:`)가 묶음에 없으면 400 이다. 요건 문턱·손글씨 문턱은
  다시 재지 않는다(콘솔이 받을 때 쟀다). `verdict` 와 「당신이 할 일」은 서버가 본문에서 다시 뽑고, 할 일은 리포트와
  **같은 트랜잭션**으로 들어간다.
- **크기 상한은 콘솔과 같다** — 리포트 본문 8 MiB, 묶음 8 MiB·파일 200개, 한 번 올리기 17 MiB, 첨부 한 파일 200 MiB.
  콘솔이 받아 준 것이 서버에서 거절되어 보낼 칸에 영영 남는 일을 막는다. 넘으면 413 `too_large` 와 `limit` — 묶음
  파일 수만은 `limit` 이 바이트가 아니라 개수(200)다.
- **sha256.** 받은 리포트 본문(묶음 tar 가 아니라 `report.html`)과 첨부 바이트의 sha256 을 메타에 적고 내려받기 머리
  (`X-Report-Sha256`·`X-File-Sha256`)로 낸다 — 콘솔이 받은 사본을 대조한다.
- **파일과 트랜잭션.** 파일은 지금 `save` 순서(행 다음 파일)대로 쓰고, 트랜잭션을 버리면(일지 쓰기 실패·잠금·디스크)
  막 쓴 파일과 묶음을 지운다 — 같은 번호를 다음 쓰기가 다시 받으므로 남겨 두면 남의 행에 붙는다. 같은 `op_id` 를
  다시 보내면 처음 응답이 돌아갈 뿐 파일은 두 번 생기지 않는다.

이 판의 서버에는 지우기 끝점이 없다 — 리포트와 첨부는 덧붙이기만 받는다(2.3)."""
import hashlib
import io
import os
import shutil
import tarfile
import urllib.parse

import issue_file
import issue_report
import tracker

from server import api, db, journal
from server.app import ApiError, Response

HTML_CTYPE = "text/html"
OCTET = "application/octet-stream"
REPORT_QUERY = ("op_id", "title", "commit_sha", "no_change_reason", "at")
FILE_QUERY = ("op_id", "name", "note", "evidence", "at")


def max_body():
    """접두 POST 행(`/api/v1/issues/`)의 본문 상한 — 가장 큰 몫. 끝점마다 제 상한으로 다시 잰다."""
    return max(issue_file.MAX_FILE_BYTES, issue_report.max_upload_bytes(), api.JSON_MAX)


def _too_large(limit, what):
    return ApiError(413, "too_large", f"{what} 상한({limit})을 넘는다", limit=limit)


def _query(ctx, allowed):
    """쿼리 칸 → 사전. 모르는 칸은 400. 빈 값은 없는 것과 같다 — 2.3 의 꼴(`?op_id=&title=&…&at=`)대로 칸을 모두
    싣는 콘솔이 빈 `at` 으로 거절되지 않게."""
    unknown = sorted(set(ctx.req.query) - set(allowed))
    if unknown:
        raise api.bad_request("모르는 쿼리 칸이 있다", unknown)
    return {k: (ctx.req.arg(k, "") or None) for k in allowed}


def _body_key(data, q):
    """같은 쓰기의 지문 — 본문 바이트와 `op_id` 를 뺀 쿼리. 같은 `op_id` 로 제목만 바꿔 보내도 다른 쓰기다."""
    rest = urllib.parse.urlencode(sorted((k, v) for k, v in q.items() if k != "op_id" and v is not None))
    return data + b"\n" + rest.encode("utf-8")


def _tar_limits(data):
    """tar 머리만 읽어 상한을 잰다(멤버 본문은 읽지 않는다) — 넘으면 413. 꼴이 틀린 tar 는 여기서 거르지 않고
    `unpack_upload` 의 400 에 맡긴다."""
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
    except tarfile.TarError:
        return
    n = total = 0
    with tf:
        try:
            for m in tf:
                if m.name == issue_report._TAR_REPORT:
                    if m.size > issue_report.MAX_REPORT_BYTES:
                        raise _too_large(issue_report.MAX_REPORT_BYTES, "리포트 본문")
                elif m.name.startswith(issue_report._TAR_ASSET):
                    n += 1
                    total += m.size
        except tarfile.TarError:
            return
    if total > issue_report.MAX_BUNDLE_BYTES:
        raise _too_large(issue_report.MAX_BUNDLE_BYTES, "묶음")
    if n > issue_report.MAX_BUNDLE_FILES:
        raise _too_large(issue_report.MAX_BUNDLE_FILES, "묶음 파일 수")


# ── 리포트 ────────────────────────────────────────────────────────────

def upload_report(ctx, iid):
    conn = ctx.conn
    q = _query(ctx, REPORT_QUERY)
    op_id = api.op_id_of(q["op_id"])
    at = api.at_of(q["at"])
    ctype = ctx.ctype()
    if ctype == HTML_CTYPE:
        data = ctx.body(issue_report.MAX_REPORT_BYTES)
    elif ctype == issue_report.TAR_CTYPE:
        data = ctx.body(issue_report.max_upload_bytes())
    else:
        raise ApiError(415, "bad_type", f"리포트 본문은 {HTML_CTYPE} 또는 {issue_report.TAR_CTYPE} 이다")
    if not data:
        raise api.bad_request("빈 본문이다")
    html, files = data, {}
    if ctype == issue_report.TAR_CTYPE:
        _tar_limits(data)
        try:
            html, files = issue_report.unpack_upload(data)
        except ValueError as e:
            raise api.bad_request(f"묶음 거절: {e}") from None
        if not html:
            raise api.bad_request("빈 리포트다")
    if len(html) > issue_report.MAX_REPORT_BYTES:
        raise _too_large(issue_report.MAX_REPORT_BYTES, "리포트 본문")
    why = issue_report.check_bundle_links(html, files)
    if why:
        raise api.bad_request(why)
    sha = hashlib.sha256(html).hexdigest()
    nexts = issue_report.extract_next(html)

    def work(j, cleanup):
        api._issue_or_404(conn, iid)
        db.check_ceiling(conn, "issue_report")
        if nexts:
            db.check_ceiling(conn, "human_todo", len(nexts))
        rid = issue_report.save_with_bundle(conn, iid, q["title"] or "", html, files, at=at,
                                            commit_sha=q["commit_sha"] or "",
                                            no_change_reason=q["no_change_reason"] or "")
        if rid is None:
            raise api.not_found("이슈")
        cleanup.append(lambda: _drop_report_files(iid, rid))
        conn.execute("UPDATE issue_report SET sha256=?, bundle_files=?, bundle_bytes=? WHERE id=?",
                     (sha, len(files), sum(len(b) for b in files.values()), rid))
        j.add("report", "append", rid, issue_id=iid, data=lambda: journal.report_row(conn, rid))
        tids = [r[0] for r in conn.execute("SELECT id FROM human_todo WHERE report_id=? ORDER BY id", (rid,))]
        for tid in tids:
            j.add("todo", "append", tid, issue_id=iid, data=journal.todo_row(conn, tid))
        return 201, {"report": journal.report_row(conn, rid), "todos": [journal.todo_row(conn, t) for t in tids]}

    return api.run_write(ctx, op_id, _body_key(data, q), ("direct", ""), work)


def _drop_report_files(iid, rid):
    try:
        os.remove(issue_report.path_for(iid, rid))
    except FileNotFoundError:
        pass
    shutil.rmtree(issue_report.bundle_dir(iid, rid), ignore_errors=True)


def get_report(ctx, rid):
    conn = ctx.conn
    row = journal.report_row(conn, rid)
    if row is None:
        raise api.not_found("리포트")
    data = issue_report.read(conn, row["issue_id"], rid)
    if data is None:
        raise api.not_found("리포트 본문")
    sha = row["sha256"] or hashlib.sha256(data).hexdigest()
    return Response(200, data, "text/html; charset=utf-8",
                    (("X-Report-Sha256", sha), ("X-Report-Issue", str(row["issue_id"])))
                    + issue_report.REPORT_VIEW_HEADERS)


def bundle_tar(iid, rid):
    """그 리포트의 묶음 → `a/<경로>` 멤버만 든 tar 바이트, 묶음이 없으면 None."""
    root = issue_report.bundle_dir(iid, rid)
    if not os.path.isdir(root):
        return None
    files = {}
    for base, dirs, names in os.walk(root):
        dirs.sort()
        for n in sorted(names):
            full = os.path.join(base, n)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            with open(full, "rb") as f:
                files[os.path.relpath(full, root).replace(os.sep, "/")] = f.read()
    if not files:
        return None
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for rel, data in sorted(files.items()):
            ti = tarfile.TarInfo(issue_report._TAR_ASSET + rel)
            ti.size = len(data)
            ti.mode = 0o600
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def get_bundle(ctx, rid):
    row = journal.report_row(ctx.conn, rid)
    if row is None:
        raise api.not_found("리포트")
    data = bundle_tar(row["issue_id"], rid)
    if data is None:
        return Response(204, b"", issue_report.TAR_CTYPE)
    return Response(200, data, issue_report.TAR_CTYPE)


# ── 첨부 ──────────────────────────────────────────────────────────────

def upload_file(ctx, iid):
    conn = ctx.conn
    q = _query(ctx, FILE_QUERY)
    op_id = api.op_id_of(q["op_id"])
    at = api.at_of(q["at"])
    evidence = q["evidence"] if q["evidence"] is not None else "0"
    if evidence not in ("0", "1"):
        raise api.bad_request("evidence 는 0 또는 1 이다", ["evidence"])
    if ctx.ctype() != OCTET:
        raise ApiError(415, "bad_type", f"첨부 본문은 {OCTET} 이다")
    data = ctx.body(issue_file.MAX_FILE_BYTES)
    if not data:
        raise api.bad_request("빈 파일이다")
    sha = hashlib.sha256(data).hexdigest()

    def work(j, cleanup):
        api._issue_or_404(conn, iid)
        db.check_ceiling(conn, "issue_file")
        fid = issue_file.save(conn, iid, q["name"] or "", data, q["note"] or "", at=at)
        if fid is None:
            raise api.not_found("이슈")
        cleanup.append(lambda: _drop_file(iid, fid))
        conn.execute("UPDATE issue_file SET sha256=?, evidence=? WHERE id=?", (sha, int(evidence), fid))
        j.add("file", "append", fid, issue_id=iid, data=lambda: journal.file_row(conn, fid))
        return 201, {"file": journal.file_row(conn, fid)}

    return api.run_write(ctx, op_id, _body_key(data, q), ("direct", ""), work)


def _drop_file(iid, fid):
    try:
        os.remove(issue_file.path_for(iid, fid))
    except FileNotFoundError:
        pass


def get_file(ctx, fid):
    conn = ctx.conn
    row = journal.file_row(conn, fid)
    if row is None:
        raise api.not_found("첨부")
    data = issue_file.read(conn, row["issue_id"], fid)
    if data is None:
        raise api.not_found("첨부 본문")
    sha = row["sha256"] or hashlib.sha256(data).hexdigest()
    name = urllib.parse.quote(row["name"], safe="")
    return Response(200, data, OCTET, (("X-File-Sha256", sha), ("X-File-Name", name),
                                       ("Content-Disposition", f"attachment; filename*=UTF-8''{name}")))


def file_note(ctx, iid, fid):
    """`POST /issues/<id>/files/<fid>/note` — 온 칸(`note`·`evidence`)만 바꾼다."""
    conn = ctx.conn
    raw, body = ctx.json({"op_id", "note", "evidence", "src"})
    op_id, src = api.op_id_of(body["op_id"]), api.src_of(body.get("src"))
    note = api.str_of(body.get("note"), "note", none=True)
    evidence = body.get("evidence")
    if evidence is not None and (isinstance(evidence, bool) or evidence not in (0, 1)):
        raise api.bad_request("evidence 는 0 또는 1 이다", ["evidence"])

    def work(j, cleanup):
        if tracker.get_file(conn, iid, fid) is None:
            raise api.not_found("첨부")
        before = journal.file_row(conn, fid)
        if note is not None:
            tracker.set_file_note(conn, iid, fid, note)
        if evidence is not None:
            conn.execute("UPDATE issue_file SET evidence=? WHERE id=?", (evidence, fid))
        after = journal.file_row(conn, fid)
        changed = [k for k in ("note", "evidence") if before[k] != after[k]]
        if changed:
            j.add("file", "update", fid, issue_id=iid, fields=changed, data=lambda: journal.file_row(conn, fid))
        return 200, {"file": after}

    return api.run_write(ctx, op_id, raw, src, work)


ROUTES = [
    ("POST", r"/issues/(\d+)/reports", upload_report),
    ("GET", r"/reports/(\d+)", get_report),
    ("GET", r"/reports/(\d+)/bundle", get_bundle),
    ("POST", r"/issues/(\d+)/files", upload_file),
    ("GET", r"/files/(\d+)", get_file),
    ("POST", r"/issues/(\d+)/files/(\d+)/note", file_note),
]
