"""이슈 #2132 — 산 세션 소켓에 넣은 글이 받는 세션의 승인 창에 걸리면 「전달했다」로 적지 않는다.

진단(2026-11-27): 소켓 쓰기만 성공하면 이슈 로그에 「답을 산 세션 X 에 전달했다」를 남겼다. 받는 세션이
`crossSessionInbound: accept` 없이 떴으면 CLI 가 글을 승인 창에 붙들어(`Held peer message` informational 행)
세션은 답을 못 받는데도 로그는 전달이었다(#2125 로그 29053 — 같은 시각 e1f29722 기록에 Held 행).

기록 꼴은 실측 그대로다 — 받은 글은 `queue-operation`(`enqueue`, `content` 가 채운 글) 행, 붙든 글은 Held 행이
먼저 서고 승인(`Released …`) 뒤에 enqueue 가 붙는다(e1f29722 1581·1586·1584 행).

양 상태(공리 1): 받은 세션·기록 파일이 없는 세션은 종전 그대로 「전달했다」이고 기다림 없이 끝난다.
"""
import json
import os

import pytest

import batch
import dispatch
import notify
import peersock
import tracker
import transcript

SID = "0f0f0f0f-1111-4222-8333-444444444444"
SOCK = "/run/test/peer.sock"


def _held(text, cut=90):
    """CLI 의 Held 행 — 미리보기는 괄호·대시를 걷어 낸 앞머리다(실측 2125.1·2125.2 행)."""
    prev = text.replace("[", "").replace("]", "").replace(" —", "").replace(")", "")[:cut]
    return {"type": "system", "subtype": "informational", "level": "warning", "sessionId": SID,
            "content": ("Held peer message — from an unidentified session [verified pid 2600432]; preview: «"
                        + prev + "» …[1 line, 218 chars total — expand to review before approving] — not delivered "
                        "to Claude (1 held). Review it below, or set \"crossSessionInbound\" to \"accept\".")}


def _enqueue(text):
    return {"type": "queue-operation", "operation": "enqueue", "sessionId": SID, "content": text}


RELEASED = {"type": "system", "subtype": "informational",
            "content": "Released 1 held cross-session message to Claude's queue (you approved it)."}
TEXT = "[관제소] 이슈 #7 의 결정에 사람이 답했다 — 7.1 합격선 승인 → 1) 승인 (남은 결정 0건). `{wd_bin}/issue-decisions 7`"
FILLED = TEXT.replace("{wd_bin}", "/opt/wd/bin")


# ── 판정(transcript.delivery) ─────────────────────────────────────────────

def test_held_row_for_this_text_is_held():
    assert transcript.delivery([_held(FILLED)], TEXT) == "held"


def test_enqueue_of_filled_text_is_received():
    """받는 세션은 채운 글을 적는다 — 표지는 자리표시 앞까지라 채운 글과도 맞는다."""
    assert transcript.delivery([_enqueue(FILLED)], TEXT) == "recv"


def test_held_row_for_another_text_is_not_ours():
    other = "[관제소] 이슈 #8 의 결정에 사람이 답했다 — 8.1 다른 결정 → 2) 고침"
    assert transcript.delivery([_held(other)], TEXT) == ""


def test_release_then_enqueue_is_received_and_release_alone_is_unknown():
    assert transcript.delivery([_held(FILLED), RELEASED], TEXT) == ""
    assert transcript.delivery([_held(FILLED), RELEASED, _enqueue(FILLED)], TEXT) == "recv"


def test_short_preview_still_matches_its_prefix():
    assert transcript.delivery([_held(FILLED, cut=20)], TEXT) == "held"


def test_too_short_text_is_never_judged():
    assert transcript.delivery([_held("[가] 나"), _enqueue("[가] 나")], "[가] 나") == ""


# ── 기다림(transcript.watch_delivery) ─────────────────────────────────────

def _transcript_file(tmp_path, rows=()):
    p = tmp_path / f"{SID}.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return p


def _append(p, row):
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


class _Clock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_watch_sees_only_rows_after_the_mark(tmp_path):
    """보내기 전에 이미 있던 Held 행(앞서 보낸 같은 글)은 이번 글의 운명이 아니다."""
    p = _transcript_file(tmp_path, [_held(FILLED)])
    mark = (str(p), os.path.getsize(p))
    _append(p, _enqueue(FILLED))
    clk = _Clock()
    assert transcript.watch_delivery(mark, TEXT, sleep=clk.sleep, clock=clk) == "recv"
    assert clk.sleeps == []


def test_watch_ignores_an_old_held_row_before_the_mark(tmp_path):
    """앞서 보낸 같은 글이 걸린 행만 있고 이번 글의 줄은 아직 없다 — 「걸렸다」가 아니라 모름이다."""
    p = _transcript_file(tmp_path, [_held(FILLED)])
    mark = (str(p), os.path.getsize(p))
    clk = _Clock()
    assert transcript.watch_delivery(mark, TEXT, wait=0.3, sleep=clk.sleep, clock=clk) == ""


def test_watch_waits_for_a_late_held_row(tmp_path):
    p = _transcript_file(tmp_path)
    mark = (str(p), os.path.getsize(p))
    clk = _Clock()

    def sleep(s):
        clk.sleep(s)
        if len(clk.sleeps) == 3:
            _append(p, _held(FILLED))
    assert transcript.watch_delivery(mark, TEXT, sleep=sleep, clock=clk) == "held"
    assert len(clk.sleeps) == 3


def test_watch_gives_up_after_wait_and_ignores_a_half_written_line(tmp_path):
    p = _transcript_file(tmp_path)
    mark = (str(p), os.path.getsize(p))
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(_held(FILLED), ensure_ascii=False)[:-5])     # 아직 덜 쓴 줄
    clk = _Clock()
    assert transcript.watch_delivery(mark, TEXT, wait=0.5, step=0.1, sleep=clk.sleep, clock=clk) == ""
    assert clk.t == pytest.approx(0.5)


def test_watch_without_a_mark_returns_at_once():
    clk = _Clock()
    assert transcript.watch_delivery(None, TEXT, sleep=clk.sleep, clock=clk) == ""
    assert clk.sleeps == []


def test_delivery_mark_finds_the_transcript_by_sid(tmp_path):
    proj = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-home-x")
    os.makedirs(proj)
    path = os.path.join(proj, f"{SID}.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{}\n")
    assert transcript.delivery_mark(SID) == (path, 3)
    assert transcript.delivery_mark("") is None
    assert transcript.delivery_mark("ffffffff-0000-0000-0000-000000000000") is None


# ── batch 세 자리 ──────────────────────────────────────────────────────────

@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture()
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((kind, title, kw)) or True)
    return got


@pytest.fixture()
def cli(monkeypatch):
    """가짜 CLI — 소켓 글을 받으면 받는 세션 기록에 `mode` 대로 한 줄 쓴다(held·recv·none)."""
    proj = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-home-x")
    os.makedirs(proj, exist_ok=True)
    tpath = os.path.join(proj, f"{SID}.jsonl")
    with open(tpath, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "sessionId": SID, "message": {"content": "일 시작"}}) + "\n")
    state = {"mode": "held", "posts": []}

    def post(sock, text, **kw):
        state["posts"].append(text)
        filled = text.replace("{wd_bin}", "/opt/wd/bin")
        row = {"held": _held(filled), "recv": _enqueue(filled)}.get(state["mode"])
        if row:
            _append(tpath, row)
    monkeypatch.setattr(peersock, "post", post)
    monkeypatch.setattr(transcript, "DELIVERY_WAIT_S", 0.05)
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    with open(os.path.join(d, "0f0f.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": 4242, "sessionId": SID, "messagingSocketPath": SOCK, "status": "busy"}, f)
    return state


def _issue(conn, *, tags="", launch=True):
    iid = tracker.create(conn, "보류 감지 대상", state="open", tags=tags, size="M")
    if launch:
        tracker.add_session(conn, iid, "i1x1", claude_sid=SID, bg_id=SID[:8], skip_perms=1, notify=1)
    else:
        tracker.attach_session(conn, iid, SID[:8], {"name": "터미널", "sid": SID}, origin="commit")
    did = tracker.add_decision(conn, iid, title="합격선 승인", body="본문", options=["승인", "고침"])
    tracker.answer_decision(conn, did, answer="1) 승인", answer_opt=1, by="user")
    return iid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


HELD_LINE = f"[결정 재개] 답을 산 세션 {SID[:8]}(일하는 중)에 보냈지만 {batch.HELD_NOTE}"


def test_untagged_answer_held_is_logged_as_held_and_notified(conn, cli, sent):
    """재현 그대로(#2125) — 표식 없는 이슈의 사람 답이 승인 창에 걸렸다."""
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert (st, line) == ("held", HELD_LINE)
    assert "전달했다" not in line and _logs(conn, iid) == [HELD_LINE]
    assert [(k, t) for k, t, _ in sent] == [("decision_resume", f"승인 창에 걸림: #{iid} 보류 감지 대상")]
    assert sent[0][2]["url"].endswith(f"/issues/{iid}")


def test_untagged_answer_received_is_still_delivered_without_notice(conn, cli, sent):
    """양 상태 — 받은 세션은 종전 문구 그대로, 알림 없음."""
    cli["mode"] = "recv"
    iid = _issue(conn)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert st == "delivered" and "전달했다" in line and sent == []


def test_untagged_answer_without_any_row_falls_back_to_delivered(conn, cli, sent):
    """끝내 모르면(기다림 끝) 종전처럼 전달이다 — 거짓 「걸렸다」를 적지 않는다."""
    cli["mode"] = "none"
    iid = _issue(conn)
    assert batch.resume_on_decision(conn, iid, by="user", source="answer")[0] == "delivered"
    assert sent == []


def test_tagged_answer_held_does_not_launch(conn, cli, sent, monkeypatch):
    """표식 + 발사분 + 산 세션 — 걸렸어도 띄우지 않는다(산 세션이 있으니 가드가 막는다). 알림은 한 통."""
    import issues
    launched = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launched.append(1) or "launched · x")
    iid = _issue(conn, tags=tracker.WAIT_DECISION_TAG)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert (st, line) == ("held", HELD_LINE)
    assert launched == [] and len(sent) == 1


def test_no_opts_answer_held_is_logged_as_held(conn, cli, sent):
    """발사분 없는 이슈(사람이 붙인 세션) — 「발사분이 없어 …」 대신 걸렸다고 적고 알림 한 통."""
    iid = _issue(conn, tags=tracker.WAIT_DECISION_TAG, launch=False)
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert (st, line) == ("held", HELD_LINE)
    assert len(sent) == 1 and tracker.WAIT_DECISION_TAG not in (tracker.get(conn, iid)["tags"] or "")


def test_wake_same_issue_held_is_blocked_not_delivered(conn, cli, sent, monkeypatch):
    """같은 이슈 깨우기 글(착지·날짜 깨우기) — 걸렸으면 `delivered` 가 아니라 `blocked` 다."""
    import sessguard
    iid = _issue(conn)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sessguard, "live_bound", lambda c, i, rows: [{"bg": SID[:8], "sid": SID}])
    monkeypatch.setattr(batch, "handed_off_bgs", lambda c, i: set())
    outcome, line = batch._wake_same_issue(conn, iid, "판 2 끝남 — 이어라", why="t", live_text="[관제소] 판 2 가 착지했다 — 이어라")
    assert outcome == "blocked"
    assert line == f"{batch.SELF_RESUME_TAG} 산 세션 {SID[:8]} 에 보냈지만 {batch.HELD_NOTE}"
    assert len(sent) == 1
    cli["mode"] = "recv"
    assert batch._wake_same_issue(conn, iid, "h", why="t", live_text="[관제소] 판 3 이 착지했다 — 이어라")[0] == "delivered"


def test_team_mode_post_is_not_watched(conn, monkeypatch):
    """팀 모드(실행기 chat 일)는 이 판 밖 — 보류를 보지 않고 종전 (how, err) 에 held=False 를 더한다."""
    monkeypatch.setattr(dispatch, "chat_work", lambda c, sid, text, issue_id=None: 41)
    iid = _issue(conn)
    live = {"bg": "x", "sid": SID, "sock": "", "status": "busy", "team": True}
    assert batch._post_decision_answer(conn, iid, live) == ("(일 #41)", "", False)
