"""대화 면 미디어 길 셋(이슈 #2245 판 3, 설계 6.9) — 기록 그림 `talk/img`·리포트 대표 `report/<r>/thumb`·
음성 영상 구간 `file/<f>/media`. 라우트를 진짜 소켓으로 지나가며 잰다(`tests/test_talk_routes.py` 꼴).

시각은 지금 기준 상대값이다(`talk_data.loc`·`z`)."""
import base64
import builtins
import http.client
import os
import sys

import pytest

import console
import issue_file
import issue_report
import sessionchat_data as sd
import talk_data as tk
import tracker
import transcript_data as td
from helpers import LiveConsole, ThisThreadStderr, this_thread_only

PNG_B64 = base64.b64encode(sd.PNG).decode()
JPEG_B64 = base64.b64encode(sd.JPEG).decode()
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
WEBM = b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 40          # 10244 바이트 — 앞 4바이트가 EBML 머리
OTHER_SID = "99999999-2222-4333-8444-555555555555"

IMAGE_HEADERS = {"X-Content-Type-Options": "nosniff",
                 "Content-Security-Policy": "default-src 'none'; sandbox allow-same-origin",
                 "Content-Disposition": "inline",
                 "Cache-Control": "private, max-age=86400"}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)


def _issue(conn, sid=sd.SID, bg=sd.BG):
    iid = sd.issue_with_session(conn, claude_sid=sid, bg=bg)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (tk.loc(0), iid))
    conn.commit()
    return iid


def _get(c, path, headers=None):
    """(상태, 헤더 dict, 본문 바이트) — 요청 헤더(Range)를 실을 수 있고 본문을 바이트 그대로 받는다."""
    host, port = c.base.rsplit("//", 1)[1].split(":")
    h = http.client.HTTPConnection(host, int(port), timeout=10)
    try:
        h.request("GET", path, headers=headers or {})
        r = h.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        h.close()


def _transcript(tmp_path, monkeypatch, sid=sd.SID):
    """Read 그림 결과(toolu_r — PNG·JPEG 두 장) · 선언 png 인데 SVG 바이트(toolu_s) · 그림 없는 결과(toolu_t)."""
    svg_b64 = base64.b64encode(SVG).decode()
    return tk.transcript(tmp_path, monkeypatch, sid, [
        td.tool_use("Read", tid="toolu_r", inp={"file_path": "/srv/a.png"}, ts=tk.z(10)),
        td.tool_result("toolu_r", "", ts=tk.z(11), images=[("image/png", PNG_B64), ("image/png", JPEG_B64)]),
        td.tool_use("Read", tid="toolu_s", inp={"file_path": "/srv/b.png"}, ts=tk.z(12)),
        td.tool_result("toolu_s", "", ts=tk.z(13), images=[("image/png", svg_b64)]),
        td.tool_use("Bash", tid="toolu_t", inp={"command": "true"}, ts=tk.z(14)),
        td.tool_result("toolu_t", "x", ts=tk.z(15)),
    ])


# ── 파서 ─────────────────────────────────────────────────────────────────────

def test_paths():
    assert console.parse_issue_path("/issues/5/talk/img") == (5, "talk/img")
    assert console.parse_issue_path("/issues/5/talk/img/x") == (None, "")
    assert console.report_thumb_ids("/issues/5/report/7/thumb") == (5, 7)
    assert console.report_thumb_ids("/issues/5/report/7") == (None, None)
    assert console.report_view_ids("/issues/5/report/7/thumb") == (None, None)      # 본문 갈래는 thumb 를 안 받는다
    assert console.file_media_ids("/issues/5/file/7/media") == (5, 7)
    assert console.file_media_ids("/issues/5/file/7/img") == (None, None)
    assert console.file_view_ids("/issues/5/file/7/media") == (None, None)          # 내려받기 갈래는 media 를 안 받는다
    assert console.file_img_ids("/issues/5/file/7/media") == (None, None)
    for bad in ("/issues/²/file/7/media", "/issues/5/file/²/media", "/issues/5/report/²/thumb"):
        assert console.file_media_ids(bad) == (None, None) and console.report_thumb_ids(bad) == (None, None)


# ── talk/img ─────────────────────────────────────────────────────────────────

def test_talk_img_serves_block(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    _transcript(tmp_path, monkeypatch)
    with LiveConsole() as c:
        a = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=0")
        b = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=1")
    assert a[0] == 200 and a[2] == sd.PNG and a[1]["Content-Type"] == "image/png"
    assert b[0] == 200 and b[2] == sd.JPEG and b[1]["Content-Type"] == "image/jpeg"    # 선언 png 여도 바이트가 형식을 정한다
    for k, v in IMAGE_HEADERS.items():
        assert a[1][k] == v, k


def test_talk_img_foreign_sid_404(env, tmp_path, monkeypatch):
    """Review Focus 5 — 다른 이슈 세션의 그림은 이 이슈 주소로 못 빼 간다. tid 꼴·n 범위·형식이 어긋나도 404."""
    conn = tracker.connect()
    iid = _issue(conn)
    other = _issue(conn, sid=OTHER_SID, bg="99999999")
    _transcript(tmp_path, monkeypatch)
    _transcript(tmp_path, monkeypatch, sid=OTHER_SID)
    with LiveConsole() as c:
        own_other = _get(c, f"/issues/{other}/talk/img?sid={OTHER_SID}&tid=toolu_r&n=0")      # 제 이슈에서는 열린다
        foreign = _get(c, f"/issues/{iid}/talk/img?sid={OTHER_SID}&tid=toolu_r&n=0")
        bad_tid = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=..%2Ftoolu_r&n=0")
        dotted = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu.r&n=0")
        out = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=2")
        neg = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=-1")
        sup = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=%C2%B2")       # '²' 함정
        no_n = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r")
        svg = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_s&n=0")              # 선언 png·실제 SVG
        none = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_t&n=0")
        miss = _get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_9&n=0")
        gone = _get(c, f"/issues/99999/talk/img?sid={sd.SID}&tid=toolu_r&n=0")
        no_sid = _get(c, f"/issues/{iid}/talk/img?tid=toolu_r&n=0")
    assert own_other[0] == 200 and own_other[2] == sd.PNG
    for name, r in (("foreign", foreign), ("bad_tid", bad_tid), ("dotted", dotted), ("out", out), ("neg", neg),
                    ("sup", sup), ("no_n", no_n), ("svg", svg), ("none", none), ("miss", miss), ("gone", gone),
                    ("no_sid", no_sid)):
        assert r[0] == 404, name
        assert b"<svg xmlns" not in r[2], name      # 올린 SVG — ＋ 단추의 고리도 `<svg` 라 그 글로만 가른다


# ── report/<r>/thumb ─────────────────────────────────────────────────────────

def _uri(raw, mt="image/png"):
    return f"data:{mt};base64," + base64.b64encode(raw).decode()


def test_report_thumb(env):
    conn = tracker.connect()
    iid = _issue(conn)
    other = tracker.create(conn, "남의 이슈", size="S")
    shot = f'<html><body><button class="pv-shot"><img src="{_uri(sd.JPEG, "image/png")}" alt="p"></button></body></html>'
    with_shot = issue_report.save(conn, iid, "그림 든 리포트", shot.encode())
    plain = issue_report.save(conn, iid, "그림 없는 리포트", b"<html><body><p>ok</p></body></html>")
    svg = issue_report.save(conn, iid, "SVG 리포트",
                            f'<span class="gal-th"><img src="{_uri(SVG, "image/svg+xml")}"></span>'.encode())
    dropped = issue_report.save(conn, iid, "행만 지운 리포트", shot.encode())
    tracker.delete_report(conn, iid, dropped)                              # 행만 지운다 — 본문 파일은 디스크에 남는다
    assert os.path.exists(issue_report.path_for(iid, dropped))
    os.makedirs(os.path.dirname(issue_report.path_for(other, with_shot)), exist_ok=True)
    with open(issue_report.path_for(other, with_shot), "wb") as f:         # 남의 이슈 자리에 같은 번호 파일
        f.write(shot.encode())
    with LiveConsole() as c:
        ok = _get(c, f"/issues/{iid}/report/{with_shot}/thumb")
        none = _get(c, f"/issues/{iid}/report/{plain}/thumb")
        bad = _get(c, f"/issues/{iid}/report/{svg}/thumb")
        foreign = _get(c, f"/issues/{other}/report/{with_shot}/thumb")
        miss = _get(c, f"/issues/{iid}/report/99999/thumb")
        gone = _get(c, f"/issues/{iid}/report/{dropped}/thumb")
        body = _get(c, f"/issues/{iid}/report/{with_shot}")                               # 본문 갈래는 그대로
    assert ok[0] == 200 and ok[2] == sd.JPEG and ok[1]["Content-Type"] == "image/jpeg"
    for k, v in IMAGE_HEADERS.items():
        assert ok[1][k] == v, k
    assert none[0] == bad[0] == foreign[0] == miss[0] == gone[0] == 404
    assert b"<svg xmlns" not in bad[2]
    assert body[0] == 200 and b"pv-shot" in body[2]


# ── file/<f>/media ───────────────────────────────────────────────────────────

def _attach(conn, iid, name, data):
    return issue_file.save(conn, iid, name, data)


def test_media_full_and_range(env):
    conn = tracker.connect()
    iid = _issue(conn)
    fid = _attach(conn, iid, "clip.webm", WEBM)
    n = len(WEBM)
    with LiveConsole() as c:
        full = _get(c, f"/issues/{iid}/file/{fid}/media")
        head = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=0-1"})
        tail = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=-10"})
        mid = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=100-"})
    assert full[0] == 200 and full[2] == WEBM and full[1]["Content-Length"] == str(n)
    assert "Content-Range" not in full[1]
    for r in (full, head, tail, mid):
        h = r[1]
        assert h["Content-Type"] == "video/webm" and h["Accept-Ranges"] == "bytes"
        assert h["Cache-Control"] == "private, max-age=86400"
        assert h["X-Content-Type-Options"] == "nosniff" and h["Content-Disposition"] == "inline"
        assert h["Content-Security-Policy"] == "default-src 'none'; sandbox allow-same-origin"     # 덧대기 방어(최종 리뷰 Minor 2)
        assert "Content-Encoding" not in h
    assert head[0] == 206 and head[2] == WEBM[:2] and head[1]["Content-Range"] == f"bytes 0-1/{n}"
    assert head[1]["Content-Length"] == "2"
    assert tail[0] == 206 and tail[2] == WEBM[-10:] and tail[1]["Content-Range"] == f"bytes {n - 10}-{n - 1}/{n}"
    assert mid[0] == 206 and mid[2] == WEBM[100:] and mid[1]["Content-Range"] == f"bytes 100-{n - 1}/{n}"


def test_media_unsatisfiable(env):
    conn = tracker.connect()
    iid = _issue(conn)
    fid = _attach(conn, iid, "clip.webm", WEBM)
    n = len(WEBM)
    with LiveConsole() as c:
        r = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": f"bytes={n}-"})
    assert r[0] == 416 and r[1]["Content-Range"] == f"bytes */{n}" and r[2] == b""


def test_media_non_av_404(env):
    conn = tracker.connect()
    iid = _issue(conn)
    png = _attach(conn, iid, "a.png", sd.PNG)
    pdf = _attach(conn, iid, "a.pdf", b"%PDF-1.7\n" + b"\0" * 80)
    html = _attach(conn, iid, "x.webm", b"<html><script>alert(1)</script></html>")
    empty = _attach(conn, iid, "e.webm", b"")
    with LiveConsole() as c:
        got = {fid: _get(c, f"/issues/{iid}/file/{fid}/media") for fid in (png, pdf, html, empty)}
    for fid, r in got.items():
        assert r[0] == 404, fid
        assert b"<script>alert" not in r[2], fid


def test_media_deleted_or_foreign_fid_404(env):
    """`/file/<f>/img` 과 같은 경계 — 첨부 행이 이 이슈 소속이어야 한다. 남의 이슈 fid·지운 fid·없는 fid 는 404,
    디스크에 같은 번호 파일이 남아 있어도 그렇다."""
    conn = tracker.connect()
    iid = _issue(conn)
    other = tracker.create(conn, "남의 이슈", size="S")
    theirs = _attach(conn, other, "their.webm", WEBM)
    gone = _attach(conn, iid, "gone.webm", WEBM)
    tracker.delete_file(conn, iid, gone)                                   # 행만 지운다 — 파일은 디스크에 남는다
    assert os.path.exists(issue_file.path_for(iid, gone))
    os.makedirs(os.path.dirname(issue_file.path_for(iid, theirs)), exist_ok=True)
    with open(issue_file.path_for(iid, theirs), "wb") as f:               # 남의 fid 와 같은 번호 파일을 이 이슈 자리에
        f.write(WEBM)
    with LiveConsole() as c:
        foreign = _get(c, f"/issues/{iid}/file/{theirs}/media")
        deleted = _get(c, f"/issues/{iid}/file/{gone}/media")
        unknown = _get(c, f"/issues/{iid}/file/99999/media")
        own = _get(c, f"/issues/{other}/file/{theirs}/media")
    assert foreign[0] == deleted[0] == unknown[0] == 404
    assert own[0] == 200 and own[2] == WEBM


class _GoneWire:
    """받는 쪽이 헤더만 받고 끊은 소켓 — 첫 쓰기(헤더 묶음)는 받고, 그 뒤 쓰기는 `exc` 를 던진다."""

    def __init__(self, exc):
        self.exc, self.writes = exc, []

    def write(self, b):
        if self.writes:
            raise self.exc
        self.writes.append(bytes(b))
        return len(b)

    def flush(self):
        pass


@pytest.mark.parametrize("exc", [BrokenPipeError(32, "Broken pipe"), ConnectionResetError(104, "reset")])
def test_media_client_gone_mid_body_ends_quietly(env, monkeypatch, exc):
    """최종 리뷰 Minor 1 — 본문을 보내는 중 받는 쪽이 끊으면(브라우저가 `preload="metadata"` 뒤 `bytes=0-` 를 끊는다)
    `_do_get` 의 500 갈래로 가지 않는다: 감사 로그는 보낸 상태(206) 하나, `_send(500)` 덧쓰기 없음, traceback 없음,
    연결은 닫는다. 소켓 없이 `do_GET` 을 태우고 쓰기 쪽만 끊긴 소켓으로 바꾼다.

    감사 로그 대역과 stderr 는 이 스레드 것만 센다 — 앞 시험(`LiveConsole`)의 처리 스레드가 부하로 늦게 `_log(…, 200)`
    을 부르면 목록에 섞여 공개 발행이 빨갰다(이슈 #20081)."""
    conn = tracker.connect()
    iid = _issue(conn)
    fid = _attach(conn, iid, "big.webm", b"\x1a\x45\xdf\xa3" + os.urandom(300 * 1024))
    logged, sent = [], []
    monkeypatch.setattr(console, "_log", this_thread_only(lambda m, p, tok, code: logged.append(code)))
    err_cap = ThisThreadStderr(sys.stderr)
    monkeypatch.setattr(sys, "stderr", err_cap)
    h = console.Handler.__new__(console.Handler)
    h.headers = {"Range": "bytes=0-"}
    h.path = f"/issues/{iid}/file/{fid}/media"
    h.request_version, h.requestline, h.command = "HTTP/1.1", f"GET {h.path} HTTP/1.1", "GET"
    h.client_address = ("127.0.0.1", 0)
    h.close_connection = False
    h.wfile = _GoneWire(exc)
    h._send = lambda code, body: sent.append(code)
    h.do_GET()
    err = err_cap.text()
    assert len(h.wfile.writes) == 1 and h.wfile.writes[0].split(b"\r\n", 1)[0].endswith(b" 206 Partial Content")
    assert logged == [206] and sent == [] and h.close_connection is True
    assert "Traceback" not in err, err


def test_media_range_reads_slice_only(env, monkeypatch):
    """Review Focus 2 — 요청마다 파일을 통째로 읽지 않는다. 앞 64바이트(형식 가름)와 요청 구간만 읽고, 전체 응답도
    64KB 씩 끊어 읽는다. `issue_file.read`(통째 읽기)는 부르지 않는다."""
    conn = tracker.connect()
    iid = _issue(conn)
    big = b"\x1a\x45\xdf\xa3" + os.urandom(2 * 1024 * 1024)
    fid = _attach(conn, iid, "big.webm", big)
    monkeypatch.setattr(issue_file, "read", lambda *a, **k: (_ for _ in ()).throw(AssertionError("whole read")))
    reads = []
    real_open = builtins.open

    class Counting:
        def __init__(self, f):
            self.f = f

        def read(self, n=-1):
            got = self.f.read(n)
            reads.append((n, len(got)))
            return got

        def __getattr__(self, k):
            return getattr(self.f, k)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

    def counting_open(p, *a, **k):
        f = real_open(p, *a, **k)
        return Counting(f) if str(p) == issue_file.path_for(iid, fid) else f

    monkeypatch.setattr(console, "open", counting_open, raising=False)
    with LiveConsole() as c:
        head = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=0-1"})
        sliced = sum(got for _n, got in reads)
        reads.clear()
        tail = _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=-10"})
        tail_read = sum(got for _n, got in reads)
        reads.clear()
        full = _get(c, f"/issues/{iid}/file/{fid}/media")
    assert head[0] == 206 and head[2] == big[:2]
    assert tail[0] == 206 and tail[2] == big[-10:]
    assert full[0] == 200 and full[2] == big
    assert sliced <= 64 + 2 and tail_read <= 64 + 10
    assert reads and all(0 < n <= 64 * 1024 for n, _got in reads)         # 통째 읽기(-1)·64KB 넘는 한 번 읽기 없음


def test_media_get_writes_nothing(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = _issue(conn)
    tpath = _transcript(tmp_path, monkeypatch)
    fid = _attach(conn, iid, "clip.webm", WEBM)
    shot = f'<button class="pv-shot"><img src="{_uri(sd.PNG)}"></button>'.encode()
    rid = issue_report.save(conn, iid, "리포트", shot)
    tables = ("issue_session_chat", "issue_log", "issue_file", "issue_report", "search_journal")
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables)

    def tree():
        out = {}
        for root, _dirs, files in os.walk(tmp_path):
            for f in files:
                p = os.path.join(root, f)
                # 감사 로그(`ops.log`)는 모든 GET 이 한 줄씩 남긴다 — 이 길들이 쓰는 데이터가 아니다
                if not p.endswith(("-wal", "-shm", "-journal", "ops.log")):
                    out[p] = os.stat(p).st_mtime_ns
        return out
    before, files_before = snap(), tree()
    with LiveConsole() as c:
        codes = [_get(c, f"/issues/{iid}/talk/img?sid={sd.SID}&tid=toolu_r&n=0")[0],
                 _get(c, f"/issues/{iid}/report/{rid}/thumb")[0],
                 _get(c, f"/issues/{iid}/file/{fid}/media", {"Range": "bytes=0-1"})[0],
                 _get(c, f"/issues/{iid}/file/{fid}/media")[0]]
    assert codes == [200, 200, 206, 200]
    assert snap() == before and tree() == files_before
    assert os.path.exists(tpath)
