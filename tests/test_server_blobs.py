"""서버의 리포트·첨부 올리기와 내려받기(이슈 #2294 판 B 작업 5) — 두 꼴(HTML·tar)의 왕복과 sha256, 상한마다 413,
묶음 링크 대조, 할 일이 리포트와 한 트랜잭션, 첨부 설명의 `evidence`, 다시 보내기와 버린 트랜잭션의 파일.

응답 꼴은 `test_server_api_contract.py` 가 잰다. 서버는 임시 DB·임시 리포트·첨부 트리 위에 루프백으로 뜬다."""
import hashlib
import html
import io
import json
import os
import sqlite3
import tarfile
import urllib.parse

import pytest

import issue_file
import issue_report

from server import journal
from server_api_fixture import Running


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


def _report(verdict="잘 됐다", todos=(("확인", "눈으로 본다"),), extra=""):
    meta = f'<meta name="dr-verdict" content="{html.escape(verdict)}">'
    if todos:
        meta += f'<meta name="dr-next" content="{html.escape(json.dumps([list(t) for t in todos], ensure_ascii=False))}">'
    return (f"<!doctype html><html><head>{issue_report.GENERATOR_MARK.decode()}{meta}</head>"
            f"<body><h1>리포트</h1>{extra}</body></html>").encode("utf-8")


def _rows(run, sql, args=()):
    c = run.db()
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def _up(run, iid, data, *, ctype="text/html", who="alice", op_id=None, **q):
    q = {"op_id": op_id or f"rep-{hashlib.sha1(data).hexdigest()[:10]}-{len(q)}", **q}
    return run.api.call("POST", f"/issues/{iid}/reports?" + urllib.parse.urlencode(q), raw=data, ctype=ctype, who=who)


def _file(run, iid, data, *, ctype="application/octet-stream", op_id="file-1", **q):
    q = {"op_id": op_id, **q}
    return run.api.call("POST", f"/issues/{iid}/files?" + urllib.parse.urlencode(q), raw=data, ctype=ctype)


def _disk_reports(iid):
    d = os.path.join(issue_report.REPORTS_DIR, str(iid))
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


# ── 리포트 왕복 ───────────────────────────────────────────────────────

def test_html_round_trip_with_sha_and_todos(run):
    a = run.api
    iid = a.new_issue()
    data = _report()
    code, _, out = _up(run, iid, data, title="첫 리포트", commit_sha="abc1234", at="2026-12-01T09:00:00")
    assert code == 201, out
    rep = out["report"]
    assert rep["sha256"] == hashlib.sha256(data).hexdigest() and rep["bytes"] == len(data)
    assert (rep["title"], rep["verdict"], rep["commit_sha"], rep["created"]) == \
        ("첫 리포트", "잘 됐다", "abc1234", "2026-12-01T09:00:00")
    assert (rep["bundle_files"], rep["bundle_bytes"]) == (0, 0)
    assert [(t["label"], t["text"], t["report_id"]) for t in out["todos"]] == [("확인", "눈으로 본다", rep["id"])]
    code, h, body = a.get(f"/reports/{rep['id']}")
    assert code == 200 and body == data
    assert h["X-Report-Sha256"] == rep["sha256"] and h["X-Report-Issue"] == str(iid)
    assert h["Content-Type"] == "text/html; charset=utf-8"
    assert h["Content-Security-Policy"] == issue_report.REPORT_CSP
    code, _, body = a.get(f"/reports/{rep['id']}/bundle")
    assert (code, body) == (204, b"")


def test_tar_round_trip_with_bundle(run):
    a = run.api
    iid = a.new_issue()
    page = _report(todos=(), extra='<a href="bundle:proto/index.html">시안</a>')
    files = {"proto/index.html": b"<p>proto</p>", "proto/style.css": b"p{}"}
    tar = issue_report.pack_upload(page, files)
    code, _, out = _up(run, iid, tar, ctype=issue_report.TAR_CTYPE, title="묶음")
    assert code == 201, out
    rep = out["report"]
    assert rep["sha256"] == hashlib.sha256(page).hexdigest()
    assert (rep["bundle_files"], rep["bundle_bytes"]) == (2, sum(len(b) for b in files.values()))
    assert out["todos"] == []
    code, h, body = a.get(f"/reports/{rep['id']}")
    assert code == 200 and body == page and h["X-Report-Sha256"] == rep["sha256"]
    code, h, body = a.get(f"/reports/{rep['id']}/bundle")
    assert code == 200 and h["Content-Type"] == issue_report.TAR_CTYPE
    with tarfile.open(fileobj=io.BytesIO(body)) as tf:
        got = {m.name: tf.extractfile(m).read() for m in tf}
    assert got == {f"a/{k}": v for k, v in files.items()}


def test_tar_link_missing_from_bundle_is_400(run):
    iid = run.api.new_issue()
    page = _report(extra='<a href="bundle:missing.html">x</a>')
    code, _, out = _up(run, iid, issue_report.pack_upload(page, {"other.html": b"x"}), ctype=issue_report.TAR_CTYPE)
    assert (code, out["error"]) == (400, "bad_request") and "missing.html" in out["message"]
    code, _, out = _up(run, iid, page)                       # 묶음 없이 링크만
    assert code == 400 and "묶음" in out["message"]
    code, _, out = _up(run, iid, b"not a tar", ctype=issue_report.TAR_CTYPE)
    assert code == 400
    assert _rows(run, "SELECT COUNT(*) n FROM issue_report")[0]["n"] == 0 and _disk_reports(iid) == []


def test_report_bad_type_empty_and_unknown_query(run):
    iid = run.api.new_issue()
    assert _up(run, iid, _report(), ctype="text/plain")[2]["error"] == "bad_type"
    assert _up(run, iid, b"")[0] == 400
    code, _, out = _up(run, iid, _report(), color="red")
    assert (code, out["fields"]) == (400, ["color"])
    assert run.api.call("POST", f"/issues/{iid}/reports", raw=_report(), ctype="text/html")[2]["fields"] == ["op_id"]
    assert _up(run, 999, _report())[0] == 404
    assert run.api.get("/reports/999")[0] == 404 and run.api.get("/reports/999/bundle")[0] == 404


# ── 상한마다 413 ──────────────────────────────────────────────────────

def test_413_report_body(run, monkeypatch):
    iid = run.api.new_issue()
    monkeypatch.setattr(issue_report, "MAX_REPORT_BYTES", 100)
    code, _, out = _up(run, iid, b"x" * 101)
    assert (code, out["error"], out["limit"]) == (413, "too_large", 100)
    tar = issue_report.pack_upload(b"y" * 150, {})            # tar 안 report.html 도 같은 상한
    code, _, out = _up(run, iid, tar, ctype=issue_report.TAR_CTYPE)
    assert (code, out["limit"]) == (413, 100)


def test_413_bundle_bytes_files_and_upload(run, monkeypatch):
    iid = run.api.new_issue()
    page = _report(todos=())
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_BYTES", 10)
    code, _, out = _up(run, iid, issue_report.pack_upload(page, {"a.html": b"0123456789AB"}),
                       ctype=issue_report.TAR_CTYPE)
    assert (code, out["error"], out["limit"]) == (413, "too_large", 10)
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_BYTES", 8 * 1024 * 1024)
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_FILES", 1)
    code, _, out = _up(run, iid, issue_report.pack_upload(page, {"a.html": b"a", "b.html": b"b"}),
                       ctype=issue_report.TAR_CTYPE)
    assert (code, out["limit"]) == (413, 1)                 # 묶음 파일 수 — limit 은 개수다
    monkeypatch.setattr(issue_report, "MAX_REPORT_BYTES", 10)
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_BYTES", 10)
    limit = issue_report.max_upload_bytes()
    code, _, out = _up(run, iid, b"\0" * (limit + 1), ctype=issue_report.TAR_CTYPE)
    assert (code, out["limit"]) == (413, limit)


def test_413_attachment(run, monkeypatch):
    iid = run.api.new_issue()
    assert issue_file.MAX_FILE_BYTES == 200 * 1024 * 1024        # 콘솔과 같은 한 파일 200 MiB(결정)
    monkeypatch.setattr(issue_file, "MAX_FILE_BYTES", 16)
    code, _, out = _file(run, iid, b"z" * 17)
    assert (code, out["error"], out["limit"]) == (413, "too_large", 16)
    assert _file(run, iid, b"z" * 16, op_id="file-ok")[0] == 201


# ── 할 일은 리포트와 한 트랜잭션 ──────────────────────────────────────

def test_todos_land_in_the_same_tx_as_the_report(run):
    iid = run.api.new_issue()
    code, _, out = _up(run, iid, _report(todos=(("확인", "하나"), ("배포", "둘"))))
    assert code == 201
    rows = _rows(run, "SELECT * FROM team_change WHERE entity IN ('report', 'todo') ORDER BY seq")
    assert [r["entity"] for r in rows] == ["report", "todo", "todo"]
    assert len({r["tx"] for r in rows}) == 1
    assert out["seq"] == rows[-1]["seq"]


def test_failed_todo_journal_drops_report_todos_and_file(run, monkeypatch):
    iid = run.api.new_issue()
    real = journal.Journal.add

    def add(self, entity, *args, **kw):
        if entity == "todo":
            raise sqlite3.OperationalError("disk I/O error")
        return real(self, entity, *args, **kw)
    monkeypatch.setattr(journal.Journal, "add", add)
    page = _report(extra='<a href="bundle:p.html">p</a>')
    code, _, out = _up(run, iid, issue_report.pack_upload(page, {"p.html": b"<p>"}), ctype=issue_report.TAR_CTYPE)
    assert (code, out["error"]) == (500, "io_error")
    assert _rows(run, "SELECT COUNT(*) n FROM issue_report")[0]["n"] == 0
    assert _rows(run, "SELECT COUNT(*) n FROM human_todo")[0]["n"] == 0
    assert _rows(run, "SELECT COUNT(*) n FROM team_change WHERE entity IN ('report', 'todo')")[0]["n"] == 0
    assert _disk_reports(iid) == []                     # 본문도 묶음도 지웠다


def test_rolled_back_file_upload_leaves_no_file(run, monkeypatch):
    iid = run.api.new_issue()

    def boom(self, *args, **kw):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(journal.Journal, "add", boom)
    code, _, _ = _file(run, iid, b"bytes")
    assert code == 500
    d = os.path.join(issue_file.FILES_DIR, str(iid))
    assert not os.path.isdir(d) or os.listdir(d) == []
    assert _rows(run, "SELECT COUNT(*) n FROM issue_file")[0]["n"] == 0


def test_dropped_upload_file_is_removed_while_the_write_lock_is_held(run, monkeypatch):
    """버린 쓰기의 파일 정리는 되돌리기(잠금 풀림) **전**에 돈다 — 풀린 뒤면 같은 번호(AUTOINCREMENT 되감김)를 받은
    다른 올리기가 막 커밋한 파일을 지울 수 있다. 정리 순간에 다른 연결이 쓰기 잠금을 못 잡아야 한다."""
    import tracker
    from server import blobs
    iid = run.api.new_issue()
    seen = []
    real_drop = blobs._drop_file

    def probe(i, f):
        c = sqlite3.connect(tracker.DB_PATH, timeout=0)
        try:
            c.execute("BEGIN IMMEDIATE")
            c.rollback()
            seen.append("unlocked")
        except sqlite3.OperationalError:
            seen.append("locked")
        finally:
            c.close()
        real_drop(i, f)

    def boom(self, *args, **kw):
        raise RuntimeError("뜻밖의 실패")
    monkeypatch.setattr(blobs, "_drop_file", probe)
    monkeypatch.setattr(journal.Journal, "add", boom)
    code, _, _ = _file(run, iid, b"bytes", op_id="f-lock")
    assert code == 500
    assert seen == ["locked"]
    d = os.path.join(issue_file.FILES_DIR, str(iid))
    assert not os.path.isdir(d) or os.listdir(d) == []


# ── 다시 보내기 ───────────────────────────────────────────────────────

def test_resend_never_creates_the_file_twice(run):
    iid = run.api.new_issue()
    data = _report()
    first = _up(run, iid, data, op_id="rep-once", title="한 번")
    again = _up(run, iid, data, op_id="rep-once", title="한 번")
    assert first[0] == again[0] == 201
    assert again[2].pop("replayed") is True and again[2] == first[2]
    assert _rows(run, "SELECT COUNT(*) n FROM issue_report")[0]["n"] == 1
    assert _rows(run, "SELECT COUNT(*) n FROM human_todo")[0]["n"] == 1
    assert _disk_reports(iid) == [f"{first[2]['report']['id']}.html"]
    # 같은 op_id 에 다른 제목은 다른 쓰기다
    assert _up(run, iid, data, op_id="rep-once", title="다른 제목")[2]["error"] == "op_conflict"
    f1, f2 = _file(run, iid, b"abc", op_id="f-once"), _file(run, iid, b"abc", op_id="f-once")
    assert f1[0] == f2[0] == 201 and f2[2]["replayed"] is True
    assert os.listdir(os.path.join(issue_file.FILES_DIR, str(iid))) == [str(f1[2]["file"]["id"])]


# ── 첨부 ──────────────────────────────────────────────────────────────

def test_file_round_trip(run):
    a = run.api
    iid = a.new_issue()
    data = os.urandom(3000)
    code, _, out = _file(run, iid, data, name="화면 캡처 1.png", note="첫\n화면", evidence="1",
                         at="2026-11-01T08:00:00")
    assert code == 201, out
    f = out["file"]
    assert (f["name"], f["note"], f["evidence"], f["bytes"], f["created"]) == \
        ("화면 캡처 1.png", "첫 화면", 1, 3000, "2026-11-01T08:00:00")
    assert f["sha256"] == hashlib.sha256(data).hexdigest()
    code, h, body = a.get(f"/files/{f['id']}")
    assert code == 200 and body == data
    assert h["X-File-Sha256"] == f["sha256"]
    assert urllib.parse.unquote(h["X-File-Name"]) == "화면 캡처 1.png" and " " not in h["X-File-Name"]
    assert h["Content-Type"] == "application/octet-stream"
    assert a.get("/files/999")[0] == 404


def test_file_bad_type_and_evidence(run):
    iid = run.api.new_issue()
    assert _file(run, iid, b"x", ctype="image/png")[2]["error"] == "bad_type"
    assert _file(run, iid, b"x", evidence="2")[2]["fields"] == ["evidence"]
    assert _file(run, iid, b"")[0] == 400
    assert _file(run, 999, b"x", op_id="f-404")[0] == 404


def test_note_endpoint_changes_only_given_fields(run):
    a = run.api
    iid = a.new_issue()
    _, _, out = _file(run, iid, b"x", note="원래 설명")
    fid = out["file"]["id"]
    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"evidence": 1})
    assert code == 200 and out["file"]["evidence"] == 1 and out["file"]["note"] == "원래 설명"
    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"note": "새 설명"})
    assert out["file"]["note"] == "새 설명" and out["file"]["evidence"] == 1
    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"note": "새 설명", "evidence": 1})
    assert out["seq"] is None
    code, _, out = a.post(f"/issues/{iid}/files/{fid}/note", {"evidence": 0, "note": ""})
    assert (out["file"]["evidence"], out["file"]["note"]) == (0, "")
    updates = _rows(run, "SELECT fields FROM team_change WHERE entity='file' AND op='update' ORDER BY seq")
    assert [json.loads(r["fields"]) for r in updates] == [["evidence"], ["note"], ["note", "evidence"]]
    assert a.post(f"/issues/{iid}/files/{fid}/note", {"evidence": True})[0] == 400
    other = a.new_issue("남")
    assert a.post(f"/issues/{other}/files/{fid}/note", {"note": "x"})[0] == 404


# ── 번호 상한 ─────────────────────────────────────────────────────────

def test_id_ceiling_report_file_todo(run, tmp_path, monkeypatch):
    iid = run.api.new_issue()
    assert _up(run, iid, _report(), op_id="r1")[0] == 201                 # 리포트 1·할 일 1
    assert _file(run, iid, b"x", op_id="f1")[0] == 201
    import sitecfg
    p = tmp_path / "server-site.toml"
    p.write_text("[server.ceilings]\nissue_report = 2\nissue_file = 1\nhuman_todo = 2\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    code, _, out = _file(run, iid, b"y", op_id="f2")
    assert (code, out["error"], out["table"], out["ceiling"]) == (409, "id_ceiling", "issue_file", 1)
    code, _, out = _up(run, iid, _report(todos=(("a", "둘"), ("b", "셋"))), op_id="r2")
    assert (code, out["table"], out["ceiling"]) == (409, "human_todo", 2)
    assert _up(run, iid, _report(todos=()), op_id="r3")[0] == 201         # 리포트 2 — 상한 안
    code, _, out = _up(run, iid, _report(todos=(), verdict="넷"), op_id="r4")
    assert (code, out["table"]) == (409, "issue_report")
    assert len(_disk_reports(iid)) == 2
