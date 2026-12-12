"""세션 대화 테스트(이슈 #769)가 함께 쓰는 값과 도우미 — 테스트 모듈이 아니다(pytest 가 안 모은다)."""
import contextlib
import datetime
import os
import time

SID = "11111111-2222-4333-8444-555555555555"
SID2 = "66666666-7777-4888-9999-aaaaaaaaaaaa"
BG = "abcd1234"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 24
GIF = b"GIF89a" + b"\x00" * 24
WEBP = b"RIFF\x20\x00\x00\x00WEBPVP8 " + b"\x00" * 16
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 24
# 2026-09-25 20:30:05 KST. 예시 시각은 타워 시간대로 적는다 — 쓰는 테스트는 pinned_tz 로 맞춘다.
NOW = datetime.datetime(2026, 9, 25, 11, 30, 5, tzinfo=datetime.timezone.utc).timestamp()


@contextlib.contextmanager
def pinned_tz(name):
    """프로세스 TZ 를 잠깐 바꾼다(time.localtime·mktime 이 따른다)."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = name
    time.tzset()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()


def live(pid="4242", state="working", sid=SID, bg=BG, status=None):
    """살아 있는 목록({bg id: 행}, `console.live_agents` 모양) 한 행짜리. status 를 안 주면 그 칸이
    없는 행이다(옛 CLI 모양)."""
    row = {"id": bg, "sid": sid, "pid": pid, "state": state, "cwd": "/tmp", "name": "t"}
    if status is not None:
        row["status"] = status
    return {bg: row}


def issue_with_session(conn, claude_sid=SID, bg=BG):
    """세션 행 하나(`i<N>x1`)가 붙은 이슈 → 이슈 번호."""
    import tracker
    iid = tracker.create(conn, "대화 이슈", size="M")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=claude_sid, bg_id=bg)
    return iid


def reg(sid=SID, bg=BG, status="idle", status_at=1790734800000, pid=4242, started_at=0):
    """등록부 행(`sessguard.registry_rows` 모양) 하나. `started_at` 이 0 이면 프로세스가 선 때를 모르는 행이다."""
    return {"sid": sid, "bg": bg, "pid": pid, "status": status, "status_at": status_at, "started_at": started_at, "sock": ""}


def rows_file(tmp_path, monkeypatch, rows, sid=SID):
    """`tmp_path/projects/-home-x/<sid>.jsonl` 에 기록 행을 쓰고 기록 폴더를 거기로 돌린다 → 파일 경로."""
    import transcript_data as td
    d = tmp_path / "projects" / "-home-x"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    path = d / f"{sid}.jsonl"
    path.write_text(td.lines(rows))
    return path


def respawn_state(flags, bg=BG):
    """잡 폴더(`claude_run.jobs_dir()` — 운영 코드가 읽는 그 자리)에 `<bg>/state.json` 의 `respawnFlags` 를 쓴다 → 파일 경로
    (이슈 #20061, 세션 옵션 되돌리기 시험이 같이 쓴다)."""
    import json

    import claude_run
    d = os.path.join(claude_run.jobs_dir(), bg)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "state.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"respawnFlags": flags}, f)
    return p


def ended_round(conn, iid, bg="a0000001", **kw):
    """끝난 회차 하나 — `issue_session` 행(2026-10-12 09:00)과 잡 폴더(`claude_run.jobs_dir()`)의 `done` state.json
    (이슈 #20061, 다시 띄우기 판정 시험이 같이 쓴다)."""
    import json

    import claude_run
    import tracker
    tracker.add_session(conn, iid, "s1", "", bg, **kw)
    conn.execute("UPDATE issue_session SET created='2026-10-12T09:00:00' WHERE bg_id=?", (bg,))
    conn.commit()
    d = os.path.join(claude_run.jobs_dir(), bg)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        json.dump({"state": "done", "updatedAt": "2026-10-12T03:00:00.000Z"}, f)
