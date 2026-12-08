"""기술지원 이슈의 기록·첨부를 산 세션에 넘기기(이슈 #2022) — `sessionchat.forward` 의 문과 두 입구.

넘기는 문: 태그 `기술지원`, 사람이 화면에서 올린 것(출처 `web`), 산 세션이 소켓으로 닿을 때만. 멈춘 세션은 깨우지
않는다. 소켓·등록부는 가짜로 바꾼다 — 진짜 세션에는 아무것도 안 간다.
"""
import pytest

import dispatch
import issue_file
import issue_file_view
import issues
import peersock
import sessionchat
import sessionchat_data as sd
import tracker


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _field_issue(conn, *, claude_sid=sd.SID, bg=sd.BG, tags="기술지원,repo:x"):
    iid = sd.issue_with_session(conn, claude_sid=claude_sid, bg=bg)
    tracker.update(conn, iid, tags=tags)
    return iid


def _reg(sock="/tmp/fwd.sock"):
    return {"pid": 4242, "sock": sock, "status": "idle", "cwd": "/tmp", "name": "t"}


def _posts():
    got = []

    def post(sock, text, **kw):
        got.append((sock, text))
    return got, post


def _logs(conn, iid):
    return [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _fwd(conn, iid, post, *, lookup=lambda s: _reg(), registry=lambda: [], **kw):
    return sessionchat.forward(conn, iid, lookup=lookup, post=post, sock_exists=lambda p: True,
                               registry=registry, now=sd.NOW, **kw)


def test_forward_text_to_live_session_and_records_chat(conn):
    iid = _field_issue(conn)
    got, post = _posts()
    res, why = _fwd(conn, iid, post, text="  서버가 또 죽었다  ")
    assert res == "sent", why
    (sock, body), = got
    assert sock == "/tmp/fwd.sock"
    head = body.split("\n\n")[0]
    assert head.startswith(f"[관제소 이슈 #{iid} 기록 c") and "· 사용자가 이슈 기록에 남김 · 2026-09-25 20:30]" in head
    assert sessionchat.NOTE in body and body.split("\n\n")[2] == "서버가 또 죽었다"
    row = conn.execute("SELECT sid, mode, text, fids FROM issue_session_chat").fetchone()
    assert tuple(row) == (sd.SID, "socket", "서버가 또 죽었다", "")


def test_forward_files_lists_paths_and_keeps_fids(conn):
    iid = _field_issue(conn)
    got, post = _posts()
    res, _ = _fwd(conn, iid, post, files=[("a.zip", "/f/a", "어제 로그", 3), ("b.log", "/f/b", "", 4)])
    assert res == "sent"
    body = got[0][1]
    assert "· 사용자가 첨부 카드에 올림 ·" in body.split("\n\n")[0]
    assert ("첨부 파일 2개 — 형식을 확인하고 읽어라(압축이면 임시 폴더에 풀어라):\n"
            "- a.zip → /f/a — 설명: 어제 로그\n- b.log → /f/b") in body
    assert conn.execute("SELECT fids FROM issue_session_chat").fetchone()[0] == "3,4"


@pytest.mark.parametrize("why, setup", [
    ("tag", lambda conn: _field_issue(conn, tags="repo:x")),
    ("no-live", lambda conn: _field_issue(conn)),
])
def test_forward_skips_without_tag_or_live_session(conn, why, setup):
    iid = setup(conn)
    got, post = _posts()
    lookup = (lambda s: None) if why == "no-live" else (lambda s: _reg())
    res, _ = _fwd(conn, iid, post, text="x", lookup=lookup)
    assert res == "skip" and got == []
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0


def test_forward_skips_when_socket_file_is_missing(conn):
    iid = _field_issue(conn)
    got, post = _posts()
    res, _ = sessionchat.forward(conn, iid, text="x", lookup=lambda s: _reg(), post=post,
                                 sock_exists=lambda p: False, registry=lambda: [], now=sd.NOW)
    assert res == "skip" and got == []


def test_forward_socket_failure_logs_one_line(conn):
    iid = _field_issue(conn)

    def boom(sock, text, **kw):
        raise peersock.PeerError("refused: busy")
    res, why = _fwd(conn, iid, boom, text="x")
    assert res == "fail" and "refused: busy" in why
    assert _logs(conn, iid)[-1].startswith("[대화] 전달 실패 — 세션 소켓에 못 붙었다: refused: busy")
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0


def test_forward_resolves_empty_sid_through_registry_by_bg(conn):
    iid = _field_issue(conn, claude_sid="")
    got, post = _posts()
    seen = []

    def lookup(sid):
        seen.append(sid)
        return _reg()
    res, _ = _fwd(conn, iid, post, text="x", lookup=lookup,
                  registry=lambda: [{"bg": sd.BG, "sid": sd.SID}])
    assert res == "sent" and seen == [sd.SID]


@pytest.mark.parametrize("origin", ["attach", "commit", "inherit"])
def test_forward_skips_session_not_launched_by_console_and_logs_one_line(conn, origin):
    """사람이 붙인 세션(이슈 #2029)은 `crossSessionInbound: accept` 없이 떠서 소켓 글이 승인 창에 걸린다 — 넘기지
    않고 로그 한 줄."""
    iid = tracker.create(conn, "현장", size="S", tags="기술지원,repo:x")
    tracker.attach_session(conn, iid, sd.BG, {"name": "손", "sid": sd.SID}, origin=origin)
    got, post = _posts()
    res, why = _fwd(conn, iid, post, text="x")
    assert res == "skip" and got == [], why
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0
    line, = [x for x in _logs(conn, iid) if x.startswith("[대화]")]
    assert line.startswith("[대화] 넘기지 않음 —") and "관제소가 띄운 세션이 아니다" in line


def test_forward_picks_launched_session_over_newer_attached_one(conn):
    """붙인 세션이 더 새것이어도 관제소가 띄운 세션에 넘긴다 — 로그는 남기지 않는다."""
    iid = _field_issue(conn)
    other = "11111111-2222-3333-4444-555555555555"
    tracker.attach_session(conn, iid, "deadbeef", {"name": "손", "sid": other}, origin="attach")
    conn.execute("UPDATE issue_session SET created='2099-01-01 00:00:00' WHERE bg_id='deadbeef'")
    got, post = _posts()
    res, _ = _fwd(conn, iid, post, text="x", lookup=lambda sid: _reg(f"/tmp/{sid[:8]}.sock"))
    assert res == "sent" and [g[0] for g in got] == [f"/tmp/{sd.SID[:8]}.sock"]
    assert conn.execute("SELECT sid FROM issue_session_chat").fetchone()[0] == sd.SID
    assert not [x for x in _logs(conn, iid) if x.startswith("[대화]")]


# ── 두 입구: 이슈 기록·첨부 카드 ─────────────────────────────────────────


@pytest.fixture
def live_sock(monkeypatch, tmp_path):
    """산 세션 하나 — 등록부 조회·소켓 전송을 가짜로, 소켓 자리는 실제로 있는 빈 파일이다."""
    got, post = _posts()
    sock = tmp_path / "fwd.sock"
    sock.write_bytes(b"")
    monkeypatch.setattr(peersock, "lookup", lambda sid: _reg(str(sock)))
    monkeypatch.setattr(dispatch, "post_chat", post)
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    return got


def test_handle_log_forwards_only_web_non_decision(conn, live_sock):
    iid = _field_issue(conn)
    tracker.set_src("web", "t")
    issues.handle_log(iid, {"text": ["현장 메모 한 줄"]})
    assert len(live_sock) == 1 and "현장 메모 한 줄" in live_sock[0][1]
    issues.handle_log(iid, {"text": ["[결정 필요] 무엇 — 가 / 나"]})
    assert len(live_sock) == 1
    tracker.set_src("cli", "issue-log")
    issues.handle_log(iid, {"text": ["[현장] 세션이 남긴 줄"]})
    assert len(live_sock) == 1                    # 세션 CLI 기록은 되돌아 들어가지 않는다


def test_handle_log_on_plain_issue_sends_nothing(conn, live_sock):
    iid = _field_issue(conn, tags="")
    tracker.set_src("web", "t")
    issues.handle_log(iid, {"text": ["그냥 댓글"]})
    assert live_sock == []


def test_upload_forwards_saved_files_from_web_only(conn, live_sock):
    iid = _field_issue(conn)
    tracker.set_src("web", "t")
    code, _body, loc = issue_file_view.handle_upload(
        iid, {"note": ["어제 것"]}, [{"filename": "a.log", "data": b"ERR\n"}, {"filename": "e.bin", "data": b""}])
    assert code == 200
    assert len(live_sock) == 1, _logs(conn, iid)
    (_sock, body), = live_sock
    fid = tracker.files_for(conn, iid)[0]["id"]
    assert f"- a.log → {issue_file.path_for(iid, fid)}" in body and "e.bin" not in body
    tracker.set_src("cli", "issue-attach")
    issue_file_view.handle_upload(iid, {}, [{"filename": "b.log", "data": b"x"}])
    assert len(live_sock) == 1


# ── 팀으로 올린 이슈(이슈 #20080) ─────────────────────────────────────

def _promote_copy(conn, old, *, tags="기술지원,repo:x"):
    """`old` 의 세션 행을 새 번호에 `origin='promote'` 로 복사하고 옛 번호를 봉한다 → 새 번호."""
    import migrate
    new = tracker.create(conn, "올린 일", size="M", tags=tags)
    (src,) = conn.execute("SELECT * FROM issue_session WHERE issue_id=?", (old,)).fetchall()
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
                 " VALUES(?, ?, ?, ?, ?, 'promote', '2026-09-25T20:00:00')",
                 (new, src["tmux"], src["claude_sid"], src["created"], src["bg_id"]))
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES(?, ?, ?, '{}', '')",
                 (migrate.SEAL_KIND, old, new))
    conn.commit()
    return new


def test_forward_reaches_session_after_promote(conn):
    """관제소가 띄운 세션을 팀으로 올렸다 — 새 번호의 복사 행(`promote`)으로도 화면 글이 넘어간다."""
    new = _promote_copy(conn, _field_issue(conn))
    got, post = _posts()
    res, why = _fwd(conn, new, post, text="올린 뒤 글")
    assert res == "sent", why
    assert len(got) == 1 and f"[관제소 이슈 #{new} 기록 c" in got[0][1]


def test_forward_holds_promoted_attached_session(conn):
    """붙인 세션을 올린 복사 행은 관제소가 띄운 세션이 아니다 — 넘기지 않고 한 줄 남긴다."""
    old = _field_issue(conn)
    conn.execute("UPDATE issue_session SET origin='attach', attached_at='2026-09-25T19:00:00' WHERE issue_id=?", (old,))
    conn.commit()
    new = _promote_copy(conn, old)
    got, post = _posts()
    res, _ = _fwd(conn, new, post, text="x")
    assert res == "skip" and got == []
    assert "관제소가 띄운 세션이 아니다(출처 promote" in _logs(conn, new)[-1]
