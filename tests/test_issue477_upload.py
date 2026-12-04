"""첨부 다중 선택 + 업로드 진행률(이슈 #477 5항).

이 판의 실패 양식은 하나다 — **고른 파일이 조용히 빠지는 것**. 그래서 그물이
재는 것도 거기에 모여 있다: 여러 파트가 전부 착지하는가, 거절된 파일이 화면에서
이름과 사유로 말해지는가, 상한 셋(파일 하나·총량·개수)이 각각 살아 있는가,
그리고 **JS 를 걷어내도 평범한 폼 제출이 그대로 도는가**(점진적 향상).

파서는 진짜 브라우저 본문으로 민다 — 한글 파일명과 **미선택 파일 칸의 빈
파트**(브라우저가 실제로 보낸다)를 같은 본문에 섞어, 빈 파트가 0바이트 첨부
행을 만들지 않는지를 저장 결과로 확인한다.
"""
import io
import os
import re
import urllib.error
import urllib.request

import console
import issue_file
import issue_file_view
import tracker
from helpers import LiveConsole

BOUNDARY = "----WebKitFormBoundaryESQ477"


def _multipart(fields, files, boundary=BOUNDARY):
    """(본문, Content-Type). files 는 [(폼이름, 파일명, 바이트)].

    파일명이 빈 파트는 **미선택 `<input type=file>`** 이다 — 브라우저가 실제로
    그렇게 보낸다(빼면 이 그물이 재려는 상황이 사라진다). 헤더는 UTF-8 바이트로
    싣는다(Chrome·Safari 실측 관행 — RFC 5987 filename* 는 폼 업로드에 안 쓴다).
    """
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f'--{boundary}\r\nContent-Disposition: form-data; '
                  f'name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, filename, data in files:
        buf.write(f'--{boundary}\r\nContent-Disposition: form-data; '
                  f'name="{name}"; filename="{filename}"\r\n'
                  'Content-Type: application/octet-stream\r\n\r\n'.encode())
        buf.write(data)
        buf.write(b"\r\n")
    buf.write(f"--{boundary}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={boundary}"


def _post_raw(base, path, body, ctype, length=None):
    """(status, Location, 본문) — 302 를 따라가지 않는다. length 를 주면
    Content-Length 를 그 값으로 위조한다(본문 상한 게이트 시험용)."""
    headers = {"Content-Type": ctype}
    if length is not None:
        headers["Content-Length"] = str(length)
    req = urllib.request.Request(base + path, data=body, method="POST",
                                 headers=headers)

    class _NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None
    opener = urllib.request.build_opener(_NR)
    try:
        with opener.open(req, timeout=15) as r:
            return r.status, r.headers.get("Location", ""), \
                r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", ""), \
            e.read().decode("utf-8", "replace")


def _files(iid):
    conn = tracker.connect()
    try:
        return tracker.files_for(conn, iid)
    finally:
        conn.close()


def _mk(title="첨부 이슈"):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="M")
    finally:
        conn.close()


# ── 폼: 다중 선택 + 진행률 손잡이 ───────────────────────────────────────

def test_form_offers_multiple_selection():
    """`multiple` 이 없으면 브라우저 고르기 창이 한 개만 받는다 — 서버가 여러
    파트를 받아도 사람은 한 번에 하나밖에 못 올린다."""
    html = issue_file_view.render_card("tok", 7, [])
    m = re.search(r'<input type="file"[^>]*>', html)
    assert m, "파일 입력이 없다"
    assert " multiple" in m.group(0), m.group(0)


def test_plain_form_still_posts_without_javascript():
    """점진적 향상의 바닥 — 스크립트를 통째로 걷어내도 남는 마크업이 그대로
    업로드 폼이어야 한다(action·method·enctype·토큰·파일칸)."""
    html = issue_file_view.render_card("tok", 7, [])
    chrome = re.sub(r"<script>.*?</script>", "", html, flags=re.S)
    form = chrome[chrome.index('<form class="upload-form"'):
                  chrome.index("</form>")]
    assert 'action="/issues/7/file"' in form
    assert 'method="post"' in form and 'enctype="multipart/form-data"' in form
    assert 'name="token"' in form and 'name="file"' in form
    # onsubmit 로 막아 두면 JS 가 죽은 브라우저에서 제출 자체가 안 된다
    assert "onsubmit" not in form


def test_progress_bar_is_hidden_until_js_takes_over():
    """JS 가 없으면 막대는 영영 0% 에 서 있다 — 죽은 손잡이를 보여 주면
    사람이 '멈췄다'고 읽는다. 그래서 hidden 으로 태어난다."""
    html = issue_file_view.render_card("tok", 7, [])
    bar = re.search(r"<progress[^>]*>", html).group(0)
    assert " hidden" in bar, bar
    assert "bar.hidden=false" in issue_file_view.UPLOAD_JS   # 걷는 쪽도 있어야 짝이다


def test_script_only_intercepts_after_setup_succeeded():
    """`preventDefault()` 는 **위험한 준비가 끝난 뒤**에만 불려야 한다.
    먼저 부르고 나서 FormData·XHR 생성이 던지면 되돌릴 길이 없어 업로드가
    통째로 증발한다(점진적 향상이 무너지는 정확한 지점)."""
    js = issue_file_view.UPLOAD_JS
    setup = js.index("new XMLHttpRequest()")
    guard = js.index("catch(err){return;}")
    stop = js.index("e.preventDefault()")
    assert setup < stop and guard < stop, "preventDefault 가 준비보다 앞선다"
    assert "if(!window.FormData||!window.XMLHttpRequest)return;" in js
    assert "upload.onprogress" in js


def test_script_registers_its_listener_only_once():
    """카드가 한 화면에 둘 이상 뜬다(이슈 상세 첨부 카드 + 판정 회차 증적 카드).
    표식이 없으면 같은 위임이 두 번 걸려 XHR 이 두 번 나간다."""
    js = issue_file_view.UPLOAD_JS
    assert "window.__esqUploadHooked" in js
    assert js.index("if(window.__esqUploadHooked)return;") \
        < js.index("document.addEventListener('submit'")
    # id 를 쓰면 카드 둘이 같은 id 를 갖는다 — 막대가 엉뚱한 폼에서 움직인다
    html = issue_file_view.render_card("tok", 7, [])
    form = html[html.index('<form class="upload-form"'):html.index("</form>")]
    assert 'id="' not in form, form
    assert "querySelector('progress.upbar')" in js   # 폼 기준 상대 탐색


# ── 여러 파트가 전부 착지한다 ────────────────────────────────────────────

def test_every_file_in_one_submit_lands():
    iid = _mk()
    code, body, loc = issue_file_view.handle_upload(
        iid, {"token": ["t"]},
        [{"name": "file", "filename": "a.txt", "data": b"AAA"},
         {"name": "file", "filename": "b.txt", "data": b"BB"},
         {"name": "file", "filename": "c.txt", "data": b"C"}])
    assert (code, loc, body) == (200, f"/issues/{iid}", "")
    rows = _files(iid)
    assert {r["name"]: r["bytes"] for r in rows} == {"a.txt": 3, "b.txt": 2,
                                                     "c.txt": 1}
    conn = tracker.connect()
    try:
        assert [issue_file.read(conn, iid, r["id"]) for r in rows] \
            == [b"C", b"BB", b"AAA"]          # files_for 는 id DESC
    finally:
        conn.close()


def test_evidence_checkbox_marks_every_saved_file():
    """한 벌의 검증 산출물을 한 번에 올리는 것이 이 칸의 쓰임새다 — 첫 파일만
    증적이 되면 나머지는 판정 카드에서 아예 안 보인다."""
    iid = _mk()
    issue_file_view.handle_upload(
        iid, {"evidence": ["1"]},
        [{"name": "file", "filename": "t1.log", "data": b"1"},
         {"name": "file", "filename": "t2.log", "data": b"2"}])
    assert [r["evidence"] for r in _files(iid)] == [1, 1]


# ── 부분 실패: 화면이 파일마다 말한다 ────────────────────────────────────

def test_oversize_file_is_rejected_and_named_while_others_land(monkeypatch):
    monkeypatch.setattr(issue_file, "MAX_FILE_BYTES", 10)
    iid = _mk()
    code, body, loc = issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": "작은.txt", "data": b"ok"},
                  {"name": "file", "filename": "큰파일.bin", "data": b"x" * 11},
                  {"name": "file", "filename": "또작은.txt", "data": b"ok2"}])
    assert code == 200 and loc == ""          # 302 로 접으면 사람이 못 본다
    assert [r["name"] for r in _files(iid)] == ["또작은.txt", "작은.txt"]
    assert "큰파일.bin" in body and "상한" in body
    assert "3개 중 2개 저장 · 1개 거절" in body


def test_total_cap_rejects_only_the_overflowing_file(monkeypatch):
    """총량 상한은 **콘솔이 본문을 메모리로 읽기 때문에** 있다. 넘긴 파일만
    거절하고 이미 통과한 것은 살린다(전부 취소는 폰에서 다시 고르게 만든다)."""
    monkeypatch.setattr(issue_file, "MAX_UPLOAD_BYTES", 10)
    iid = _mk()
    _code, body, _loc = issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": "a", "data": b"x" * 6},
                  {"name": "file", "filename": "b", "data": b"x" * 6}])
    assert [r["name"] for r in _files(iid)] == ["a"]
    assert "b" in body and "총량 상한" in body


def test_file_count_cap_names_the_dropped_files(monkeypatch):
    """총량만으로는 600B 짜리 10만 개를 못 막는다 — 개수 상한이 따로 산다."""
    monkeypatch.setattr(issue_file, "MAX_UPLOAD_FILES", 2)
    iid = _mk()
    _code, body, _loc = issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": f"f{i}.txt", "data": b"x"}
                  for i in range(3)])
    assert [r["name"] for r in _files(iid)] == ["f1.txt", "f0.txt"]
    assert "f2.txt" in body and "2개까지" in body


def test_zero_byte_file_is_reported_not_silently_dropped():
    iid = _mk()
    _code, body, loc = issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": "빈.txt", "data": b""},
                  {"name": "file", "filename": "찬.txt", "data": b"x"}])
    assert loc == "" and [r["name"] for r in _files(iid)] == ["찬.txt"]
    assert "빈.txt" in body and "0 바이트" in body


def test_result_page_does_not_claim_nothing_changed():
    """부분 저장인데 '아무것도 바뀌지 않았다'로 접으면 거짓이다(리뷰 I3 계열)."""
    iid = _mk()
    _code, body, _loc = issue_file_view.handle_upload(
        iid, {}, [{"name": "file", "filename": "빈.txt", "data": b""},
                  {"name": "file", "filename": "찬.txt", "data": b"x"}])
    assert "아무것도 바뀌지 않았다" not in body
    assert "저장된 파일은 그대로 남아 있다" in body


# ── 본문 상한(console) ──────────────────────────────────────────────────

def test_issue_upload_gets_total_cap_project_upload_keeps_single_cap():
    """이슈 첨부만 총량으로 넓어진다 — 프로젝트 첨부는 아직 한 건짜리 폼이라
    파일 하나 상한 그대로다(넓히면 그쪽 파서가 못 받는 만큼 메모리만 연다)."""
    assert console.post_max_bytes("/issues/24/file") \
        == issue_file.MAX_UPLOAD_BYTES
    assert console.post_max_bytes("/projects/pj/file") \
        == issue_file.MAX_FILE_BYTES
    assert issue_file.MAX_UPLOAD_BYTES > issue_file.MAX_FILE_BYTES
    # 변이 가드 — 상한 완화가 이웃 경로로 새면 안 된다
    for p in ("/issues/24", "/issues/24/log", "/memo"):
        assert console.post_max_bytes(p) == console.MAX_POST_BYTES, p


def test_over_limit_message_reads_in_megabytes():
    """KB 고정이면 총량 상한이 '307200KB' 로 찍힌다 — 사람이 못 읽는다."""
    assert console._limit_label(issue_file.MAX_UPLOAD_BYTES) == "300MB"
    assert console._limit_label(console.MAX_POST_BYTES) == "64KB"


def test_body_over_total_cap_gets_413_before_being_read(monkeypatch):
    """상한 초과는 **읽지 않고** 거절한다 — 잘라 읽으면 말없는 절단 저장이
    된다(ESQD-141 계열). 화면이 상한을 MB 로 말해야 한다.

    본문을 진짜 300MB 보내지 않고 Content-Length 만 위조한다 — 게이트가 그
    헤더만 보고 접는다는 사실 자체가 이 계약이고, 300MB 를 소켓에 밀면 서버가
    안 읽는 바람에 연결이 리셋돼 응답을 못 읽는다(실측)."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _mk()
    body, ctype = _multipart({"token": "tok"}, [("file", "큰.bin", b"x" * 64)])
    with LiveConsole() as c:
        code, _loc, text = _post_raw(c.base, f"/issues/{iid}/file", body, ctype,
                                     length=issue_file.MAX_UPLOAD_BYTES + 1)
    assert code == 413
    assert "300MB 상한을 넘는다" in text and "저장되지 않았다" in text
    assert _files(iid) == []


# ── 진짜 브라우저 본문으로 파서를 끝까지 민다 ────────────────────────────

def test_real_multipart_three_parts_with_blank_input_and_utf8_name(monkeypatch):
    """한글 파일명 + 빈 파일칸 + 평범한 파트가 섞인 실제 제출 본문.

    **빈 파일칸은 0바이트 첨부 행을 만들면 안 된다** — 브라우저는 미선택
    `<input type=file>` 에 filename="" 파트를 실제로 보낸다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _mk()
    body, ctype = _multipart(
        {"token": "tok", "evidence": "1"},
        [("file", "테스트 결과 (1).txt", "3 passed".encode()),
         ("file", "", b""),                       # 미선택 칸
         ("file", "shot.png", b"\x89PNG\x00\x1a")])
    with LiveConsole() as c:
        code, loc, _t = _post_raw(c.base, f"/issues/{iid}/file", body, ctype)
        assert (code, loc) == (302, f"/issues/{iid}")
        rows = _files(iid)
        assert [(r["name"], r["bytes"], r["evidence"]) for r in rows] == [
            ("shot.png", 6, 1), ("테스트 결과 (1).txt", 8, 1)]
        # 디스크에 정말 그 바이트가 있는가 — 내려받기 라우트로 되읽는다
        got = {}
        for r in rows:
            st, text = c.get(f"/issues/{iid}/file/{r['id']}")
            got[r["name"]] = (st, text)
    assert got["테스트 결과 (1).txt"] == (200, "3 passed")
    assert got["shot.png"][0] == 200
    files_dir = os.path.join(issue_file.FILES_DIR, str(iid))
    assert sorted(os.listdir(files_dir)) == sorted(
        str(r["id"]) for r in rows), "빈 파트가 파일을 만들었다"


def test_parser_copies_file_bytes_once():
    """파서 추가 peak 는 본문의 1배다(이슈 #1312) — 상한 300MB 가 이 값에 기댄다.

    옛 파서는 split·슬라이스·partition 으로 파일 바이트를 세 번 복사해 2~3배였다.
    그 꼴로 돌아가면 상한을 그대로 둔 채 요청 하나가 1GB 를 잡는다."""
    import tracemalloc
    blob = b"\x00\x01" * (2 * 1024 * 1024)               # 4MB
    body, ctype = _multipart({"token": "tok"},
                             [("file", "rec.mp4", blob), ("file", "", b"")])
    del blob
    tracemalloc.start()
    try:
        fields, files = issue_file.parse_multipart(body, ctype)
        _cur, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert fields == {"token": ["tok"]}
    assert [len(f["data"]) for f in files] == [4 * 1024 * 1024]
    assert peak < 1.5 * len(body), f"파서 추가 peak {peak / len(body):.2f}배"


def test_real_multipart_partial_failure_shows_every_file(monkeypatch):
    """라우트를 끝까지 지나간 부분 실패 — 302 가 아니라 결과 화면이 떠야 한다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(issue_file, "MAX_FILE_BYTES", 8)
    iid = _mk()
    body, ctype = _multipart(
        {"token": "tok"},
        [("file", "ok.txt", b"1234"),
         ("file", "넘친 파일.bin", b"x" * 9),
         ("file", "", b"")])
    with LiveConsole() as c:
        code, loc, text = _post_raw(c.base, f"/issues/{iid}/file", body, ctype)
    assert code == 200 and loc == ""
    assert "ok.txt" in text and "넘친 파일.bin" in text
    assert "2개 중 1개 저장 · 1개 거절" in text      # 빈 파트는 세지 않는다
    assert [r["name"] for r in _files(iid)] == ["ok.txt"]


def test_file_count_cap_counts_stored_files_not_parts(tmp_path, monkeypatch):
    """개수 상한은 **저장한 수**로 센다(독립 리뷰 Minor).

    원본 part 인덱스로 세면 빈 파일 5개 + 정상 20개를 한 번에 올렸을 때 실제
    저장은 15건인데 뒤 5건이 "한 번에 20개까지" 로 거절된다 — 화면 문구가
    실제로 일어난 일을 안 말한다."""
    import inspect
    # 저장 알맹이는 `store_files` 로 빠졌다(이슈 #2344 판 3 — 새 이슈 판 한 번 길과 함께 쓴다)
    src = inspect.getsource(issue_file.store_files)
    assert "if stored >= MAX_UPLOAD_FILES:" in src
    assert "for idx, f in enumerate(form_files)" not in src
