"""이슈 화면 세션 대화 라우트(이슈 #769) — 진짜 소켓 위의 콘솔을 지나가며 잰다(LiveConsole).

렌더·보내기 함수를 직접 부르는 그물(test_sessionchat_*.py)은 do_GET·do_POST 의 분기
(경로 허용목록, multipart 분기, Accept 협상)를 한 줄도 안 지난다.
"""
import io
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import dispatch
import issue_file
import sessionchat
import sessionchat_data as sd
import talkdraft
import tracker
import transcript_data as td
from helpers import LiveConsole

BOUNDARY = "----WebKitFormBoundaryI769"


def _multipart(fields, files):
    """(본문, Content-Type). files 는 [(폼 이름, 파일 이름, 바이트)]."""
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, filename, data in files:
        buf.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"; '
                  f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
        buf.write(data)
        buf.write(b"\r\n")
    buf.write(f"--{BOUNDARY}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={BOUNDARY}"


def _post(base, path, body, ctype, accept_json=True):
    """(status, headers, 본문 바이트) — 리다이렉트를 따라가지 않는다."""
    headers = {"Content-Type": ctype}
    if accept_json:
        headers["Accept"] = "application/json"
    req = urllib.request.Request(base + path, data=body, method="POST", headers=headers)

    class _NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None
    try:
        with urllib.request.build_opener(_NR).open(req, timeout=15) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def _post_form(base, path, fields, accept_json=True):
    return _post(base, path, urllib.parse.urlencode(fields).encode(),
                 "application/x-www-form-urlencoded", accept_json)


def _get(base, path):
    """(status, headers, 본문 바이트) — 304 도 예외 없이 돌려준다."""
    req = urllib.request.Request(base + path, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


@pytest.fixture
def env(monkeypatch, tmp_path):
    """토큰·세션 목록·엔진을 가짜로. 돌려준 dict 의 값을 바꿔 갈래를 고른다."""
    st = {"agents": sd.live(), "all": (_stopped(tmp_path), "")}
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none",
                        lambda: (st["agents"], "" if st["agents"] is not None else "ssh 시간 초과"))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: st["all"])
    conn = tracker.connect()                          # 여기는 바로 넘어가는 길을 잰다 — 5초 들고 있기는 test_chathold.py(이슈 #20705)
    try:
        tracker.setting_set(conn, "talk.hold_s", "0")
    finally:
        conn.close()
    return st


def _stopped(cwd):
    return [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(cwd)}]


@pytest.fixture
def sock(tmp_path):
    """진짜 유닉스 소켓 + 레지스트리 행 하나 — 살아 있는 세션을 흉내 낸다.

    `sessionchat.send` 의 lookup·post 기본값은 정의 시점에 묶이므로 peersock 을 갈아 끼워선
    라우트에 안 닿는다. 그래서 레지스트리(WATCHDOG_CLAUDE_SESSIONS)에 진짜 행을 쓰고 진짜
    소켓에 받는다. 돌려주는 리스트에 받은 줄(dict)이 쌓인다."""
    d = tempfile.mkdtemp(prefix="sc")                 # AF_UNIX 경로 상한(108B) — tmp_path 는 넘을 수 있다
    path = os.path.join(d, "s.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(4)
    srv.settimeout(0.2)
    got, stop = [], threading.Event()

    def serve():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                buf = b""
                try:
                    while True:
                        b = conn.recv(65536)
                        if not b:
                            break
                        buf += b
                except OSError:
                    pass
                got.extend(json.loads(ln) for ln in buf.decode().splitlines() if ln)
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    reg = tmp_path / "sessions"
    reg.mkdir(exist_ok=True)
    (reg / "4242.json").write_text(json.dumps(
        {"sessionId": sd.SID, "pid": os.getpid(), "messagingSocketPath": path,
         "status": "idle", "cwd": "/tmp", "name": "t"}))
    try:
        yield got
    finally:
        stop.set()
        t.join(2)
        srv.close()
        shutil.rmtree(d, ignore_errors=True)


def _wait(got, n=1, secs=3.0):
    """소켓 받는 스레드가 줄을 쌓을 때까지 잠깐 기다린다(post 는 답을 안 기다린다)."""
    end = time.monotonic() + secs
    while len(got) < n and time.monotonic() < end:
        time.sleep(0.02)
    return got


def _issue():
    conn = tracker.connect()
    try:
        return sd.issue_with_session(conn)
    finally:
        conn.close()


def _send(c, iid, fields, files=(), accept_json=True):
    body, ctype = _multipart(fields, list(files))
    return _post(c.base, f"/issues/{iid}/sessionchat", body, ctype, accept_json)


def test_paths_and_limits():
    assert console.parse_issue_path("/issues/5/sessionchat") == (5, "sessionchat")
    assert console.parse_issue_path("/issues/5/sessionchat/wake") == (None, "")
    assert console.parse_issue_path("/issues/5/sessionchat/other") == (None, "")
    assert console.file_img_ids("/issues/5/file/7/img") == (5, 7)
    assert console.file_img_ids("/issues/5/file/7") == (None, None)
    assert console.file_view_ids("/issues/5/file/7/img") == (None, None)   # 내려받기 분기는 img 를 안 받는다
    assert console.is_sessionchat_send("/issues/5/sessionchat")
    assert not console.is_sessionchat_send("/issues/5/sessionchat/wake")
    assert console.post_max_bytes("/issues/5/sessionchat") == issue_file.MAX_UPLOAD_BYTES + 64 * 1024


def test_send_route_posts_to_the_socket(env, sock):
    """JSON 성공 + 세션 소켓에 [관제소 이슈 #…] 글이 한 줄 들어간다."""
    iid = _issue()
    with LiveConsole() as c:
        code, headers, raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "안녕"},
                                   [("img", "image.png", sd.PNG)])
    obj = json.loads(raw)
    assert code == 200 and obj["ok"] and obj["mode"] == "socket" and obj["mid"]
    assert headers["Content-Type"].startswith("application/json")
    posted = [g["message"]["content"] for g in _wait(sock)]
    assert len(posted) == 1 and posted[0].startswith(f"[관제소 이슈 #{iid} 대화 {obj['mid']} ")
    assert "안녕" in posted[0]
    # 이미지가 라우트의 `img` 이름 거르기를 지나 저장됐고 글에 실렸다. 이 둘을 안 재면
    # 거르기가 파일을 전부 떨궈도 글만 간 보내기가 초록이다.
    conn = tracker.connect()
    try:
        files = tracker.files_for(conn, iid)
        chats = tracker.session_chats(conn, iid, sd.SID)
    finally:
        conn.close()
    assert len(files) == 1 and re.fullmatch(r"chat-\d{8}-\d{6}-1\.png", files[0]["name"]), files
    assert files[0]["name"] in posted[0] or issue_file.path_for(iid, files[0]["id"]) in posted[0]
    assert [(x["mid"], x["mode"], x["text"]) for x in chats] == [(obj["mid"], "socket", "안녕")]


def test_send_short_read_is_400_and_leaves_nothing(env, sock):
    """최종 리뷰 I-5(M01) — 이미지 안에서 끊긴 본문은 토큰·sid·글만 든 온전한 폼으로 읽힌다
    (파일 0개). 짧은 읽기 검사(`len(data) != length`)가 없으면 반쪽이 글만 보낸 것으로
    200 이 된다. 선언한 Content-Length 보다 적게 보내고 끊는다(test_projects.py 의 SHUT_WR)."""
    iid = _issue()
    body, ctype = _multipart({"token": "tok", "sid": sd.SID, "text": "안녕"},
                             [("img", "a.png", sd.PNG + b"\x00" * 4096)])
    cut = body.index(sd.PNG) + 16                       # 이미지 바이트 한가운데서 끊는다
    with LiveConsole() as c:
        host, port = c.base.replace("http://", "").split(":")
        s = socket.create_connection((host, int(port)), timeout=5)
        s.sendall((f"POST /issues/{iid}/sessionchat HTTP/1.1\r\nHost: x\r\n"
                   f"Content-Type: {ctype}\r\nAccept: application/json\r\n"
                   f"Content-Length: {len(body)}\r\n\r\n").encode() + body[:cut])
        s.shutdown(socket.SHUT_WR)                      # 본문을 다 안 보내고 끊는다
        chunks = []
        while True:                                     # 응답은 recv 한 번에 다 안 올 수 있다
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
        s.close()
    resp = b"".join(chunks).decode("utf-8", "replace")
    assert " 400 " in resp.splitlines()[0], resp[:200]
    assert json.loads(resp.split("\r\n\r\n", 1)[1])["error"].startswith(
        f"본문이 끊겼다: {cut}/{len(body)}B")
    assert sock == []                                   # 세션 소켓에도 아무것도 안 갔다
    conn = tracker.connect()
    try:
        assert tracker.files_for(conn, iid) == []
        assert tracker.session_chats(conn, iid, sd.SID) == []
    finally:
        conn.close()


def test_send_route_normalizes_crlf(env, sock):
    """리뷰 fix round 1 — 브라우저 multipart 가 싣는 CRLF 를 라우트를 지나며 LF 로 맞춘다."""
    iid = _issue()
    with LiveConsole() as c:
        code, _h, raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "첫 줄\r\n둘째 줄"})
    obj = json.loads(raw)
    assert code == 200 and obj["ok"]
    conn = tracker.connect()
    try:
        stored = tracker.session_chats(conn, iid, sd.SID)[0]["text"]
    finally:
        conn.close()
    assert stored == "첫 줄\n둘째 줄"


def test_send_without_accept_redirects_to_the_talk_face(env, sock):
    iid = _issue()
    with LiveConsole() as c:
        code, headers, _raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "안녕"},
                                    accept_json=False)
    assert code == 303 and headers["Location"] == f"/issues/{iid}/talk"


def test_send_failure_without_accept_is_an_html_page(env):
    iid = _issue()
    with LiveConsole() as c:
        code, headers, raw = _send(c, iid, {"token": "tok", "sid": sd.SID2, "text": "안녕"},
                                   accept_json=False)
    assert code == 400 and headers["Content-Type"].startswith("text/html")
    assert "이 이슈의 세션이 아니다" in raw.decode()


def test_send_bad_token_is_403(env):
    iid = _issue()
    with LiveConsole() as c:
        code, _h, raw = _send(c, iid, {"token": "nope", "sid": sd.SID, "text": "안녕"})
    assert code == 403 and json.loads(raw) == {"error": "토큰 불일치"}


def test_send_resume_answers_waking_and_the_job_writes_the_failure(env, monkeypatch, _isolate_sessionwake):
    """설계 5.8 — 깨우기 POST 는 200 `waking` 으로 곧바로 답하고, 이어 띄우기 실패는 일이 행 failed + 까닭으로 남긴다.
    첨부는 다시 보내기를 위해 둔다."""
    iid = _issue()
    env["agents"] = sd.live(pid="")
    monkeypatch.setattr(dispatch, "resume_claude", lambda sid, prompt, cwd: (False, "Workspace not trusted"))
    with LiveConsole() as c:
        code, _h, raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "안녕"},
                              [("img", "image.png", sd.PNG)])
    obj = json.loads(raw)
    assert (code, obj["ok"], obj["state"], obj["mode"]) == (200, True, "waking", "resume") and obj["mid"]
    conn = tracker.connect()
    try:
        assert tracker.session_chats(conn, iid, sd.SID)[0]["state"] == "waking"
        _isolate_sessionwake[0]()                                          # 일 몸통을 이 스레드에서
        row = tracker.session_chats(conn, iid, sd.SID)[0]
        assert (row["state"], row["reason"]) == ("failed", "이어 띄우기 실패 — Workspace not trusted")
        assert len(tracker.files_for(conn, iid)) == 1
    finally:
        conn.close()


def test_send_resume_invalidates_the_agent_cache_when_the_job_ends(env, monkeypatch, _isolate_dispatch_run_claude,
                                                                   _isolate_sessionwake):
    """agents 캐시 비우기는 POST 끝이 아니라 깨우기 일이 끝날 때다(`on_woke`) — 다음 조회가 깨어난 세션을 본다."""
    import sessguard
    import sessionwake
    from helpers import write_session
    iid = _issue()
    env["agents"] = sd.live(pid="")
    hits = []
    monkeypatch.setattr(console, "invalidate_agents", lambda: hits.append(1))
    with LiveConsole() as c:
        code, _h, raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "안녕"})
    assert (code, json.loads(raw)["state"]) == (200, "waking")
    assert hits == [] and [a for a, _kw in _isolate_dispatch_run_claude if a and a[0] == sd.SID] == []
    write_session(sessguard.root(), sd.SID, pid=4242)                     # 깨어난 세션이 등록부에 섰다
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    monkeypatch.setattr(sessionwake, "FORWARD_CAP_S", 0)                   # 넘기기 줄은 기다리지 않는다
    _isolate_sessionwake[0]()
    assert hits == [1]
    resumes = [a for a, _kw in _isolate_dispatch_run_claude if a and a[0] == sd.SID]
    assert len(resumes) == 1 and resumes[0][1].startswith(f"[관제소 이슈 #{iid} 대화 ") and "안녕" in resumes[0][1]
    conn = tracker.connect()
    try:
        assert tracker.session_chats(conn, iid, sd.SID)[0]["state"] == "sent"
    finally:
        conn.close()


def test_urlencoded_post_to_the_send_path_leaves_the_issue_alone(env):
    """허용 목록에 sessionchat 을 더했다 — 폼 catch-all(handle_update)로 새면 제목·본문이
    빈 값으로 덮인다(owner·attach-form 과 같은 사고 유형). multipart 분기가 400 으로 막는다."""
    iid = _issue()
    with LiveConsole() as c:
        code, _loc, _t = c.post(f"/issues/{iid}/sessionchat", {"text": "x"}, token="tok")
    assert code == 400
    conn = tracker.connect()
    try:
        assert tracker.get(conn, iid)["title"] == "대화 이슈"
    finally:
        conn.close()


def test_wake_route_is_gone(env):
    """토큰이 맞아도 404 — 토큰이 틀리면 어느 경로든 403 이라 라우트 유무를 못 가린다."""
    with LiveConsole() as c:
        code, _h, _b = _post(c.base, "/issues/1/sessionchat/wake", b"token=tok&sid=y",
                             "application/x-www-form-urlencoded", True)
        assert code == 404


def test_fragment_get_returns_304_for_the_same_stamp(env, monkeypatch):
    calls = []

    def frag(conn, iid, sid, **kw):
        calls.append(kw.get("stamp_in"))
        return (304, "") if kw.get("stamp_in") == "1:2:idle" else (200, '<div class="sc-frag" data-stamp="1:2:idle"></div>')
    monkeypatch.setattr(sessionchat, "render_fragment", frag)
    with LiveConsole() as c:
        code, _h, body = _get(c.base, f"/issues/1/sessionchat?sid={sd.SID}&stamp=1:2:idle")
        assert code == 304 and body == b""
        code, _h, body = _get(c.base, f"/issues/1/sessionchat?sid={sd.SID}")
        assert code == 200 and b"sc-frag" in body
    assert calls == ["1:2:idle", ""]


@pytest.mark.parametrize("data, ctype", [(sd.JPEG, "image/jpeg"), (sd.PNG, "image/png"),
                                         (sd.GIF, "image/gif"), (sd.WEBP, "image/webp")])
def test_thumbnail_serves_rasters_inline_with_guards(env, data, ctype):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "썸네일", size="M")
        fid = issue_file.save(conn, iid, "a", data)
    finally:
        conn.close()
    with LiveConsole() as c:
        with urllib.request.urlopen(f"{c.base}/issues/{iid}/file/{fid}/img", timeout=10) as r:
            assert r.status == 200 and r.read() == data
            h = r.headers
    assert h["Content-Type"] == ctype
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Content-Security-Policy"] == "default-src 'none'; sandbox allow-same-origin"
    assert h["Content-Disposition"] == "inline"
    assert h["Cache-Control"] == "private, max-age=86400"


def test_thumbnail_404_for_heic_html_and_missing(env):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "썸네일", size="M")
        heic = issue_file.save(conn, iid, "a.heic", sd.HEIC)
        html = issue_file.save(conn, iid, "x.jpg", b"<html><script>alert(1)</script>")
    finally:
        conn.close()
    with LiveConsole() as c:
        for fid in (heic, html, 99999):
            code, _t = c.get(f"/issues/{iid}/file/{fid}/img")
            assert code == 404, fid
        code, _t = c.get(f"/issues/{iid}/file/{heic}")        # 기존 내려받기는 그대로
    assert code == 200


def test_fragment_route_passes_the_session_list_failure(env):
    """최종 리뷰 I-4 — 라우트가 `_agents_or_none` 의 사유를 조각까지 넘긴다. 버리면
    못 물어본 것이 「멈췄다」로 그려진다."""
    iid = _issue()
    conn = tracker.connect()
    try:
        tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "대기 글", [])
    finally:
        conn.close()
    env["agents"] = None
    with LiveConsole() as c:
        code, html = c.get(f"/issues/{iid}/sessionchat?sid={sd.SID}")
    assert code == 200 and "대기 글" in html
    assert "세션 상태를 못 물어봤다" in html and 'title="원문: ssh 시간 초과"' in html
    assert "지금 줄의 「상태 모름」은 세션이 끝났다는 뜻이 아니다" in html
    assert 'data-live="0"' in html and 'data-asked="0"' in html


def _tree(*roots):
    out = []
    for root in roots:
        if os.path.isdir(root):
            out += sorted((d, sorted(ds), sorted((f, os.path.getsize(os.path.join(d, f))) for f in fs))
                          for d, ds, fs in os.walk(root))
    return out


def test_fragment_route_and_get_writes_nothing(env, tmp_path, monkeypatch):
    iid = _issue()
    proj = tmp_path / "projects" / "-home-x"
    proj.mkdir(parents=True)
    (proj / f"{sd.SID}.jsonl").write_text(td.lines([td.answer("세션의 답")]))
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    try:
        tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "보낸 글", [])

        def snap():
            return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                         for t in ("issue_session_chat", "issue_log", "issue_file"))
        before, tree_before = snap(), _tree(str(tmp_path / "projects"), str(tmp_path / "sessions"))
        # 기다리는 요청(`wait=1`, 이슈 #2112 Task 9)도 같은 그물에 든다 — 등록부는 빈 목록으로 갈아 둔다.
        monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
        monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)   # 요청 밖 갱신 스레드는 여기 몫이 아니다
        with LiveConsole() as c:
            code, html = c.get(f"/issues/{iid}/sessionchat?sid={sd.SID}")
            code2, _h = c.get(f"/issues/{iid}/sessionchat?sid={sd.SID2}")
            code3, html3 = c.get(f"/issues/{iid}/sessionchat?sid={sd.SID}&wait=1")
        assert code == 200 and "보낸 글" in html and "세션의 답" in html
        assert code2 == 404
        assert code3 == 200 and "보낸 글" in html3 and "세션의 답" in html3
        # 조각 GET 은 DB 도 세션 기록·레지스트리도 안 쓴다(spec 8.2).
        assert snap() == before
        assert _tree(str(tmp_path / "projects"), str(tmp_path / "sessions")) == tree_before
    finally:
        conn.close()


# --- 조작 라우트 일곱(이슈 #2112 판 2 Task 8) — `POST /issues/<id>/sessionchat/<op>` ---------------------------------

@pytest.mark.parametrize("op", ["stop", "stop/cancel", "kill", "card", "kill-answer", "resend", "withdraw", "model"])
def test_op_routes_need_the_form_token_and_answer_json(env, op, monkeypatch):
    iid = _issue()
    monkeypatch.setattr(console.sessionacts, "act", lambda conn, i, o, f, **kw: (200, {"ok": True, "op": o}))
    with LiveConsole() as c:
        bad = _post_form(c.base, f"/issues/{iid}/sessionchat/{op}", {"token": "x", "sid": sd.SID})
        good = _post_form(c.base, f"/issues/{iid}/sessionchat/{op}", {"token": "tok", "sid": sd.SID})
        slash = _post_form(c.base, f"/issues/{iid}/sessionchat/{op}/", {"token": "tok", "sid": sd.SID})
    assert bad[0] == 403 and json.loads(good[2]) == {"ok": True, "op": op} and slash[0] == 404
    assert good[1]["Cache-Control"] == "no-store" and good[1]["X-Content-Type-Options"] == "nosniff"
    assert good[1]["Content-Type"].startswith("application/json")


def test_unknown_op_is_a_json_404_of_the_same_route(env, monkeypatch):
    """전체 시험 `test_route_error_shape` — 조작 라우트는 `/issues/<id>/sessionchat/<한두 마디>` 전부를 받는다. 없는 조작도 옛 사슬의
    HTML 이 아니라 같은 라우트의 JSON 이다(틀린 토큰 403, 맞는 토큰이면 `sessionacts.act` 의 404 「없는 조작이다」). `mark` 는 앞
    행이 가져가고, 끝 빗금은 여전히 이 라우트가 아니다."""
    iid = _issue()
    with LiveConsole() as c:
        bad = _post_form(c.base, f"/issues/{iid}/sessionchat/nope", {"token": "x", "sid": sd.SID})
        none = _post_form(c.base, f"/issues/{iid}/sessionchat/nope", {"token": "tok", "sid": sd.SID})
    assert (bad[0], bad[1]["Content-Type"].split(";")[0]) == (403, "application/json")
    assert (none[0], json.loads(none[2])) == (404, {"error": "없는 조작이다"})
    assert console.sessionchat_op(f"/issues/{iid}/sessionchat/stop/cancel") == (iid, "stop/cancel")
    assert console.sessionchat_op(f"/issues/{iid}/sessionchat/stop/") is None
    assert console.sessionchat_op(f"/issues/{iid}/sessionchat/mark") is None           # 마킹 라우트 몫(술어 겹침 금지)


def test_op_route_passes_the_console_wiring_to_act(env, monkeypatch):
    """배선 — 같은 가드(`_wake_guard`)·깨우기 뒤 캐시 비우기·등록부 행(튜플의 [0])·폼 필드가 act 에 닿는다(F6·F7)."""
    iid = _issue()
    seen = {}

    def fake_act(conn, i, o, f, **kw):
        seen.update(iid=i, op=o, fields=f, **kw)
        return 409, {"error": "x"}
    monkeypatch.setattr(console.sessionacts, "act", fake_act)
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([{"sessionId": sd.SID}], ""))
    with LiveConsole() as c:
        code, _h, raw = _post_form(c.base, f"/issues/{iid}/sessionchat/withdraw",
                                   {"token": "tok", "sid": sd.SID, "mid": "m1"})
    assert (code, json.loads(raw)) == (409, {"error": "x"})
    assert (seen["iid"], seen["op"], seen["fields"]["mid"]) == (iid, "withdraw", ["m1"])
    assert seen["guard"] is console._wake_guard and seen["on_woke"] is console.invalidate_agents
    assert seen["registry"] == [{"sessionId": sd.SID}] and seen["resume"] is dispatch.resume_claude
    assert seen["agents"] == env["agents"] and seen["agents_all"] is console._agents_all_or_none


@pytest.mark.parametrize("op,code,want", [("kill", 200, 1), ("kill-answer", 200, 1), ("stop", 200, 0), ("kill", 502, 0),
                                          ("kill-answer", 409, 0), ("card", 200, 0), ("model", 200, 1),
                                          ("model", 409, 0)])
def test_op_route_drops_the_agent_cache_only_after_a_kill_succeeds(env, monkeypatch, op, code, want):
    iid = _issue()
    hits = []
    monkeypatch.setattr(console, "invalidate_agents", lambda: hits.append(1))
    monkeypatch.setattr(console.sessionacts, "act", lambda conn, i, o, f, **kw: (code, {"ok": True}))
    with LiveConsole() as c:
        assert _post_form(c.base, f"/issues/{iid}/sessionchat/{op}", {"token": "tok", "sid": sd.SID})[0] == code
    assert len(hits) == want


def test_send_route_no_longer_invalidates_on_resume_reply(env, monkeypatch, _isolate_sessionwake):
    """깨우기로 간 보내기 POST 의 응답 직후엔 캐시를 안 비운다 — 붙잡아 둔 일이 끝날 때(`on_done`) 한 번이다(설계 5.8)."""
    import sessionwake
    iid = _issue()
    env["agents"] = sd.live(pid="")
    hits, held = [], []
    monkeypatch.setattr(console, "invalidate_agents", lambda: hits.append(1))
    monkeypatch.setattr(sessionwake, "run", lambda job, **kw: held.append(job))
    with LiveConsole() as c:
        code, _h, raw = _send(c, iid, {"token": "tok", "sid": sd.SID, "text": "안녕"})
    assert (code, json.loads(raw)["state"]) == (200, "waking") and hits == []
    _isolate_sessionwake[0]()                      # 일 몸통은 가짜 — 붙잡힌 일 하나
    assert len(held) == 1 and hits == []
    held[0]["on_done"]()
    assert hits == [1]


def test_new_number_serves_an_old_number_file_and_nothing_else(env):
    import migrate
    import teampromote
    conn = tracker.connect()
    try:
        old = tracker.create(conn, "올리기 전", size="M")
        fid = issue_file.save(conn, old, "a", sd.PNG)
        wav = issue_file.save(conn, old, "a.wav", b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 32)
        other = tracker.create(conn, "남의 이슈", size="M")
        theirs = issue_file.save(conn, other, "b", sd.PNG)
        new = tracker.create(conn, "올린 것", size="M")
        conn.execute(migrate.MAP_SCHEMA)
        conn.commit()
        teampromote.rebind_after_promote(conn, old, new)
        migrate.seal_one(conn, old, new, f"/issues/{new}")
    finally:
        conn.close()
    with LiveConsole() as c:
        for tail in (f"{fid}/img", f"{fid}", f"{fid}/small", f"{wav}/media"):
            assert c.get(f"/issues/{new}/file/{tail}")[0] == 200, tail
        for tail in (f"{theirs}/img", f"{theirs}", f"{theirs}/small", f"{theirs}/media"):
            assert c.get(f"/issues/{new}/file/{tail}")[0] == 404, tail


def test_drafted_send_reaches_the_session_once(env, sock):
    """쓰던 글의 열쇠(이슈 #20783) — 답을 잃고 같은 폼을 다시 올려도, 다른 기기가 같은 초안을 보내도 세션은 한 번만 받는다."""
    iid = _issue()
    f = talkdraft.upload(iid, "image.png", sd.PNG)[1]["f"]
    k = talkdraft.write(iid, {"rev": 0, "t": "안녕", "f": [f]})[1]["k"]
    form = {"token": "tok", "sid": sd.SID, "text": "안녕", "fids": f["id"], "draft": k, "dn": "a" * 20, "once": "c" * 20}
    with LiveConsole() as c:
        first = _send(c, iid, form)
        again = _send(c, iid, form)
        other = _send(c, iid, {**form, "dn": "b" * 20, "once": "d" * 20})
        reread = _send(c, iid, {**form, "dn": "e" * 20})       # 새로 읽은 화면이 앞 `once` 로 다시 눌렀다
    assert first[0] == again[0] == reread[0] == 200 and other[0] == 409 and json.loads(other[2])["spent"]
    assert json.loads(first[2])["mid"] == json.loads(again[2])["mid"] == json.loads(reread[2])["mid"]
    assert len([g for g in _wait(sock) if "안녕" in g["message"]["content"]]) == 1
    now = talkdraft.look(iid)
    assert now["t"] == "" and now["f"] == [] and now["k"] != k
