"""프로젝트 첨부(이슈 #240 1항) — `issue_file` 의 project_id 축 미러 계약.

`tests/test_console70.py` 첨부 절을 프로젝트 축으로 복제했다. 두 축이 같은
파서·헤더를 쓰므로 여기서 다시 재는 것은 **배선**(라우트·카드·프롬프트·삭제
캐스케이드)과 **경계**(프로젝트 소속·토큰·저장 루트 분리)다."""
import io
import os
import sqlite3
import urllib.error
import urllib.request

import console
import issue_file
import issues
import project_file
import prompt_pieces
import projects
import tracker
from helpers import LiveConsole


def _conn():
    return tracker.connect()


def _proj(conn, key="pj", name="프젝"):
    return tracker.project_create(conn, key, name)


def _multipart(fields, filename, filedata,
               boundary="----WebKitFormBoundaryX"):
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f"--{boundary}\r\nContent-Disposition: form-data; "
                  f'name="{k}"\r\n\r\n{v}\r\n'.encode())
    buf.write(f"--{boundary}\r\nContent-Disposition: form-data; "
              f'name="file"; filename="{filename}"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n".encode())
    buf.write(filedata)
    buf.write(f"\r\n--{boundary}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={boundary}"


def _post_raw(c, path, body, ctype):
    """(status, Location) — 302 를 따라가지 않는다."""
    req = urllib.request.Request(c.base + path, data=body, method="POST",
                                 headers={"Content-Type": ctype})

    class _NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None
    opener = urllib.request.build_opener(_NR)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.headers.get("Location", "")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", "")


# ── 저장·경계 ────────────────────────────────────────────────────────────

def test_files_dir_is_separate_from_issue_files(tmp_path):
    """같은 루트면 <int> 폴더가 이슈 id·프로젝트 id 로 충돌한다."""
    assert project_file.FILES_DIR != issue_file.FILES_DIR
    assert project_file.path_for(7, 1) != issue_file.path_for(7, 1)


def test_save_read_delete_roundtrip():
    conn = _conn()
    pid = _proj(conn)
    fid = project_file.save(conn, pid, "제안서.pdf", b"hello")
    assert project_file.read(conn, pid, fid) == b"hello"
    assert tracker.project_files_for(conn, pid)[0]["name"] == "제안서.pdf"
    # 프로젝트 경계 — 남의 프로젝트 번호로는 못 읽는다
    other = _proj(conn, "other", "남")
    assert project_file.read(conn, other, fid) is None
    assert tracker.get_project_file(conn, other, fid) is None
    assert project_file.delete(conn, pid, fid) is True
    assert project_file.read(conn, pid, fid) is None
    assert not os.path.exists(project_file.path_for(pid, fid))
    conn.close()


def test_save_unknown_project_returns_none():
    conn = _conn()
    assert project_file.save(conn, 999, "x.txt", b"X") is None
    assert tracker.project_files_for(conn, 999) == []
    conn.close()


def test_save_rolls_back_row_when_file_write_fails(monkeypatch):
    conn = _conn()
    pid = _proj(conn)

    def boom(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr(project_file.os, "replace", boom)
    try:
        project_file.save(conn, pid, "a.txt", b"A")
        assert False, "OSError 가 올라와야 한다"
    except OSError:
        pass
    assert tracker.project_files_for(conn, pid) == []
    conn.close()


def test_partial_save_reported_honestly(monkeypatch):
    """파일 실패 뒤 행 롤백까지 죽으면 '아무것도 안 바뀜'은 거짓 — 화면이
    유령 행 가능성을 말해야 한다(issue_file 과 같은 정직 보고)."""
    conn = _conn()
    _proj(conn)
    conn.close()

    def boom(*a, **kw):
        raise OSError("disk full")

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(project_file.os, "replace", boom)
    monkeypatch.setattr(tracker, "delete_project_file", locked)
    code, body, loc = project_file.handle_upload(
        "pj", {"token": ["t"]}, [{"name": "file", "filename": "a.txt",
                                  "data": b"A"}])
    assert code == 200 and loc == ""
    assert "빈 첨부가 남았을 수 있다" in body
    assert "아무것도 바뀌지 않았다" not in body


def test_handle_upload_unknown_project_404():
    code, _body, loc = project_file.handle_upload(
        "nope", {}, [{"name": "file", "filename": "a.txt", "data": b"A"}])
    assert code == 404 and loc == ""


def test_handle_upload_without_file_is_a_page_not_a_redirect():
    conn = _conn()
    _proj(conn)
    conn.close()
    code, body, loc = project_file.handle_upload("pj", {}, [])
    assert code == 200 and loc == "" and "올릴 파일이 없다" in body


# ── 헤더·프롬프트 ────────────────────────────────────────────────────────

def test_download_headers_reused_never_inline():
    hs = dict(project_file.download_headers({"name": "회신.docx"}, 5))
    assert hs["Content-Type"] == "application/octet-stream"
    assert hs["X-Content-Type-Options"] == "nosniff"
    assert hs["Content-Disposition"].startswith(
        'attachment; filename="file5.docx"')


def test_prompt_block_empty_when_no_rows():
    assert project_file.prompt_block("pj", []) == ""


def test_prompt_block_escapes_single_quote_in_name():
    rows = [{"id": 3, "name": "o'neil.txt", "bytes": 12}]
    block = prompt_pieces.fill_machine(project_file.prompt_block("pj", rows))
    assert "curl -s -o 'o'\\''neil.txt'" in block
    assert "/projects/pj/file/3" in block


def test_session_prompt_includes_project_curl_only_when_present():
    """무첨부 프로젝트의 프롬프트는 바이트 동일 — 첨부가 생기면 curl 절만 는다."""
    conn = _conn()
    pid = _proj(conn, "esq-x", "엑스")
    iid = tracker.create(conn, "일", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    row = tracker.get(conn, iid)
    before = issues.session_prompt(row)
    fid = project_file.save(conn, pid, "제안서.pdf", b"ref")
    after = issues.session_prompt(row)
    conn.close()
    assert "프로젝트 첨부 파일" not in before
    assert "프로젝트 첨부 파일" in after and "curl -s -o" in prompt_pieces.fill_machine(after)
    assert f"/projects/esq-x/file/{fid}" in after
    # 프로젝트 블록 안(닫는 === 앞)에 실린다 — 이슈 본문 앞에 맥락으로 읽힌다
    assert after.index("프로젝트 첨부 파일") < after.index("관제소 이슈 #")


def test_session_prompt_without_files_byte_identical():
    conn = _conn()
    pid = _proj(conn)
    iid = tracker.create(conn, "일", size="M")
    tracker.set_issue_projects(conn, iid, [pid])
    row = tracker.get(conn, iid)
    p1 = issues.session_prompt(row)
    fid = project_file.save(conn, pid, "a.txt", b"A")
    project_file.delete(conn, pid, fid)
    p2 = issues.session_prompt(row)
    conn.close()
    assert p1 == p2


# ── 라우트 ───────────────────────────────────────────────────────────────

def test_parse_project_file_path():
    assert console.parse_project_file_path("/projects/pj/file/3") == ("pj", 3, "")
    assert console.parse_project_file_path("/projects/pj/file/3/delete") \
        == ("pj", 3, "delete")
    assert console.parse_project_file_path("/projects/pj/file/3/edit") \
        == (None, None, "")
    assert console.parse_project_file_path("/projects/pj/file/²") \
        == (None, None, "")
    assert console.parse_project_file_path("/projects/bad key/file/3") \
        == (None, None, "")
    assert console.parse_project_file_path("/issues/1/file/3") \
        == (None, None, "")
    assert console.project_file_view_ids("/projects/pj/file/3/delete") \
        == (None, None)


def test_post_max_bytes_for_project_upload():
    assert console.post_max_bytes("/projects/pj/file") \
        == issue_file.MAX_FILE_BYTES
    assert console.is_project_file_upload("/projects/pj/file")
    assert not console.is_project_file_upload("/projects/pj/brief")


def test_upload_download_delete_route(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    pid = _proj(conn)
    conn.close()
    body, ctype = _multipart({"token": "tok"}, "캡처.png", b"IMG")
    with LiveConsole() as c:
        code, loc = _post_raw(c, "/projects/pj/file", body, ctype)
        assert code == 302 and loc == "/projects/pj"
        conn = _conn()
        rows = tracker.project_files_for(conn, pid)
        conn.close()
        assert len(rows) == 1 and rows[0]["name"] == "캡처.png"
        fid = rows[0]["id"]
        # 내려받기 — 인라인 렌더 금지 헤더
        with urllib.request.urlopen(c.base + f"/projects/pj/file/{fid}",
                                    timeout=10) as r:
            assert r.status == 200 and r.read() == b"IMG"
            assert r.headers["Content-Type"] == "application/octet-stream"
            assert r.headers["X-Content-Type-Options"] == "nosniff"
        # 삭제 경로로 GET 하면 본문이 나오면 안 된다
        code3, _t = c.get(f"/projects/pj/file/{fid}/delete")
        assert code3 == 404
        # 남의 프로젝트 key 로는 못 받는다
        conn = _conn()
        _proj(conn, "other", "남")
        conn.close()
        code4, _t = c.get(f"/projects/other/file/{fid}")
        assert code4 == 404
        # 상세 카드에 행·삭제 폼·업로드 폼
        _c, html = c.get("/projects/pj")
        assert "캡처.png" in html
        assert f'action="/projects/pj/file/{fid}/delete"' in html
        assert 'action="/projects/pj/file" method="post" enctype="multipart/form-data"' in html
        # 삭제(폼 토큰)
        code5, loc5, _b = c.post(f"/projects/pj/file/{fid}/delete", {},
                                 token="tok")
        assert code5 == 302 and loc5 == "/projects/pj"
        code6, _t = c.get(f"/projects/pj/file/{fid}")
        assert code6 == 404
    conn = _conn()
    assert tracker.project_files_for(conn, pid) == []
    conn.close()
    assert not os.path.exists(project_file.path_for(pid, fid))


def test_upload_route_rejects_bad_token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    pid = _proj(conn)
    conn.close()
    body, ctype = _multipart({"token": "wrong"}, "x.txt", b"X")
    with LiveConsole() as c:
        code, _loc = _post_raw(c, "/projects/pj/file", body, ctype)
        assert code == 403
        # 삭제도 토큰 없이는 403
        code2, _l, _b = c.post("/projects/pj/file/1/delete", {})
        assert code2 == 403
    conn = _conn()
    assert tracker.project_files_for(conn, pid) == []
    conn.close()


def test_upload_route_rejects_non_multipart(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    _proj(conn)
    conn.close()
    with LiveConsole() as c:
        code, _loc = _post_raw(c, "/projects/pj/file", b"token=tok",
                               "application/x-www-form-urlencoded")
        assert code == 400


def test_upload_route_unknown_project_404(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    body, ctype = _multipart({"token": "tok"}, "x.txt", b"X")
    with LiveConsole() as c:
        code, _loc = _post_raw(c, "/projects/nope/file", body, ctype)
        assert code == 404


def test_render_card_empty_is_one_fold_line():
    """첨부가 없으면 카드가 아니라 접이 한 줄이다 — 감싸는 카드는 상세가 이웃한 빈 절과 함께 그린다."""
    html = project_file.render_card("tok", "pj", [])
    assert html.startswith("<details ") and html.endswith("</details>")
    assert 'class="card' not in html and 'class="rows"' not in html
    assert 'action="/projects/pj/file"' in html and 'enctype="multipart/form-data"' in html
    assert 'name="token"' in html


def test_attached_rows_stay_outside_the_upload_fold():
    """`#file<번호>` 로 오는 주소가 접힌 곳을 가리키지 않는다."""
    conn = _conn()
    fid = project_file.save(conn, _proj(conn), "a.txt", b"A")
    conn.close()
    html = projects.render_project_detail("tok", "pj")
    i = html.index(f'id="file{fid}"')
    assert "<details" not in html[html.rindex('<div class="card"', 0, i):i]
    assert html.index('data-keep-tab="file-add"') > i
    assert "첨부 없음" not in html


# ── 삭제 캐스케이드 ──────────────────────────────────────────────────────

def test_project_delete_removes_rows_and_files():
    conn = _conn()
    pid = _proj(conn)
    fid = project_file.save(conn, pid, "a.txt", b"A")
    p = project_file.path_for(pid, fid)
    assert os.path.exists(p)
    code, _body, loc = projects.handle_delete("pj", {"token": ["t"]})
    assert code == 200 and loc == "/projects"
    assert not os.path.exists(p)
    assert tracker.project_files_for(conn, pid) == []
    conn.close()


def test_tracker_project_delete_cascades_file_rows():
    conn = _conn()
    pid = _proj(conn)
    tracker.add_project_file(conn, pid, "a.txt", 1)
    tracker.project_delete(conn, pid)
    assert tracker.project_files_for(conn, pid) == []
    conn.close()
