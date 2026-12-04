"""판 번호를 단 머지와 착지 때 끝남 쓰기(이슈 #1779 판 1, Task 5).

판을 끝내는 머지는 `merge-request … --pan <판>` 으로 올라오고(`merge_request.pan`), 그 머지가 착지하면 머지 워커가
`_resume_waiters` 에서 그 판의 상태 줄에 `끝남 <sha>` 를 적는다(`pan_ledger.mark_landed`). 수리 세션의 재등록은
`--pan` 을 빼먹어도 실패한 앞 행의 판 번호를 물려받는다."""
import sqlite3
import sys

import pytest

import batch
import config
import merge_queue
import merge_worker
import pan_ledger as pl
import tracker
from test_pan_ledger import LEDGER


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _ledgered(conn):
    return tracker.create(conn, "트랙", size="L", body=LEDGER)


def _pans(conn, iid):
    return {p.k: p for p in pl.parse_ledger(tracker.get(conn, iid)["body"])}


def _row(conn, rid):
    """워커가 받는 꼴 그대로 — `sqlite3.Row`(`.get` 이 없다)."""
    return conn.execute("SELECT * FROM merge_request WHERE id=?", (rid,)).fetchone()


def _pan_logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith(pl.LOG_TAG)]


@pytest.fixture
def no_resume(monkeypatch):
    seen = []

    def _resume(*a, **k):
        seen.append(a)
        return 0, ""
    monkeypatch.setattr(batch, "resume_on_merge", _resume)
    return seen


# ── 칸과 등록 ─────────────────────────────────────────────────────────

def test_pan_column_migrates_and_defaults_zero(conn, tmp_path):
    # 칸이 생기기 전 꼴의 표에 옛 행 하나 — tracker 로 열면 칸이 붙고 옛 행은 0 으로 읽힌다.
    old = tmp_path / "old.db"
    raw = sqlite3.connect(old)
    raw.executescript(
        "CREATE TABLE merge_request (id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER NOT NULL, "
        "repo TEXT NOT NULL DEFAULT 'edge', branch TEXT NOT NULL, base TEXT NOT NULL DEFAULT 'develop', "
        "green TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'waiting', detail TEXT NOT NULL DEFAULT '', "
        "created TEXT NOT NULL, updated TEXT NOT NULL);"
        "INSERT INTO merge_request(issue_id, branch, green, state, detail, created, updated) "
        "VALUES (7, 'i7-old', '초록', 'merged', 'aaaaaaaaaa', '2026-01-01', '2026-01-01');")
    raw.commit()
    assert "pan" not in {r[1] for r in raw.execute("PRAGMA table_info(merge_request)")}
    raw.close()
    migrated = tracker.connect(str(old))
    try:
        assert "pan" in {r["name"] for r in migrated.execute("PRAGMA table_info(merge_request)")}
        old_row = migrated.execute("SELECT * FROM merge_request WHERE branch='i7-old'").fetchone()
        assert old_row["pan"] == 0 and merge_worker._row_pan(old_row) == 0
    finally:
        migrated.close()
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i1-a", "초록")
    assert tracker.merge_req(conn, rid)["pan"] == 0
    assert merge_worker._row_pan(_row(conn, rid)) == 0
    assert merge_worker._row_pan({"id": 1}) == 0                  # 칸이 없는 옛 행
    rid2 = tracker.merge_req_create(conn, iid, "i1-b", "초록", pan=3)
    assert merge_worker._row_pan(_row(conn, rid2)) == 3


def test_request_with_pan_stores_it(conn):
    iid = _ledgered(conn)
    code, text = merge_queue.handle_request_api(iid, "i1-pan", "초록", pan="2")
    assert code == 200, text
    row = tracker.merge_reqs_for(conn, iid)[-1]
    assert row["branch"] == "i1-pan" and row["pan"] == 2


def test_pan_must_be_a_positive_integer(conn):
    iid = _ledgered(conn)
    for bad in ("0", "-1", "x", "2.0", " ", "٢"):
        code, text = merge_queue.handle_request_api(iid, "i1-bad", "초록", pan=bad)
        assert code == 400, (bad, text)
    assert tracker.merge_reqs_for(conn, iid) == []


def test_pan_length_is_capped_before_int(conn):
    iid = _ledgered(conn)
    code, text = merge_queue.handle_request_api(iid, "i1-long", "초록", pan="9" * 5000)
    assert code == 400 and len(text) < 200, text
    assert merge_queue.handle_request_api(iid, "i1-long", "초록", pan="0000002")[0] == 400   # 7자
    assert tracker.merge_reqs_for(conn, iid) == []


def test_team_console_passes_pan_through(conn, monkeypatch):
    """팀 모드도 판 번호를 받는다(이슈 #2078) — 형식 검사는 같은 자리에서 하고, 판 번호는 팀 등록 경로로 넘긴다.
    끝에서 끝(등록 → 실행기 머지 → 판 끝남·같은 이슈 깨우기)은 `test_merge_local_team.py` 가 잰다."""
    iid = _ledgered(conn)
    monkeypatch.setattr(config, "is_team", lambda: True)
    seen = []
    monkeypatch.setattr(merge_queue, "_handle_request_team", lambda *a: seen.append(a) or (200, "팀 등록"))
    assert merge_queue.handle_request_api(iid, "i1-team", "초록", pan="2") == (200, "팀 등록")
    assert merge_queue.handle_request_api(iid, "i1-team", "초록") == (200, "팀 등록")
    assert seen == [(iid, "i1-team", "초록", None, "2"), (iid, "i1-team", "초록", None, "")]
    assert merge_queue.handle_request_api(iid, "i1-team", "초록", pan="0")[0] == 400   # 형식 거절은 팀 경로 전
    assert len(seen) == 2


def test_pan_not_in_ledger_refused(conn):
    iid = _ledgered(conn)
    code, text = merge_queue.handle_request_api(iid, "i1-nine", "초록", pan="9")
    assert code == 409 and text == "판 장부에 판 9 가 없다 — 장부를 먼저 등록하라"
    plain = tracker.create(conn, "장부 없는 이슈", size="M")
    code, text = merge_queue.handle_request_api(plain, "i1-plain", "초록", pan="1")
    assert code == 409 and "판 1 가 없다" in text
    assert tracker.merge_reqs_for(conn, iid) == [] and tracker.merge_reqs_for(conn, plain) == []


def test_pan_inherited_from_failed_request(conn):
    iid = _ledgered(conn)
    assert merge_queue.handle_request_api(iid, "i1-fix", "초록", pan="2")[0] == 200
    first = tracker.merge_reqs_for(conn, iid)[-1]["id"]
    tracker.merge_req_mark(conn, first, "failed", "게이트 빨강")
    code, text = merge_queue.handle_request_api(iid, "i1-fix", "다시 초록")
    assert code == 200, text
    again = tracker.merge_reqs_for(conn, iid)[-1]
    assert again["id"] != first and again["pan"] == 2
    line = next(e["text"] for e in tracker.logs(conn, iid) if f"[머지 대기] 큐 {again['id']} " in e["text"])
    assert line.endswith(f" · 판 2 번호를 큐 {first} 에서 물려받음")


def test_pan_not_inherited_unless_last_row_failed(conn):
    iid = _ledgered(conn)
    assert merge_queue.handle_request_api(iid, "i1-ok", "초록", pan="2")[0] == 200
    first = tracker.merge_reqs_for(conn, iid)[-1]["id"]
    tracker.merge_req_mark(conn, first, "merged", "dddddddddd")
    assert merge_queue.handle_request_api(iid, "i1-ok", "고침")[0] == 200
    again = tracker.merge_reqs_for(conn, iid)[-1]
    assert again["pan"] == 0
    assert not any("물려받음" in e["text"] for e in tracker.logs(conn, iid))
    # 다른 브랜치의 실패 행은 물려주지 않는다
    assert merge_queue.handle_request_api(iid, "i1-x", "초록", pan="3")[0] == 200
    x = tracker.merge_reqs_for(conn, iid)[-1]["id"]
    tracker.merge_req_mark(conn, x, "failed", "빨강")
    assert merge_queue.handle_request_api(iid, "i1-y", "초록")[0] == 200
    assert tracker.merge_reqs_for(conn, iid)[-1]["pan"] == 0


# ── 착지 ──────────────────────────────────────────────────────────────

def _merged(conn, iid, pan, sha="dddddddddd", branch="i1-land"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", pan=pan)
    tracker.merge_req_mark(conn, rid, "merged", sha)
    return rid


def test_landing_writes_done_for_pan(conn, no_resume):
    iid = _ledgered(conn)
    rid = _merged(conn, iid, 2)
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    p = _pans(conn, iid)[2]
    assert p.state == "끝남" and p.sha == "dddddddddd"
    assert _pan_logs(conn, iid) == [f"[판 장부] 판 2: 진행 → 끝남 dddddddddd (큐 {rid} 착지)"]
    assert len(no_resume) == 1                                     # 재개는 그대로 돈다


def test_landing_replaces_an_older_done_sha(conn, no_resume):
    """고침 머지 — 이미 끝남인 판에 새 착지 sha 를 적는다(근거 대조 없이)."""
    iid = _ledgered(conn)
    rid = _merged(conn, iid, 1, sha="eeeeeeeeee")
    merge_worker._resume_waiters(conn, _row(conn, rid), "eeeeeeeeee")
    assert _pans(conn, iid)[1].sha == "eeeeeeeeee"
    assert _pan_logs(conn, iid) == [f"[판 장부] 판 1: 끝남 52811040e8 → 끝남 eeeeeeeeee (큐 {rid} 착지)"]


def test_landing_without_pan_leaves_ledger(conn, no_resume):
    iid = _ledgered(conn)
    before = tracker.get(conn, iid)["body"]
    rid = _merged(conn, iid, 0)
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    assert tracker.get(conn, iid)["body"] == before
    assert _pan_logs(conn, iid) == []
    assert pl.mark_landed(conn, _row(conn, rid), "dddddddddd") == ""
    assert len(no_resume) == 1


def test_landing_on_missing_pan_logs_cannot_write(conn, no_resume):
    iid = _ledgered(conn)
    before = tracker.get(conn, iid)["body"]
    rid = _merged(conn, iid, 5)
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    assert tracker.get(conn, iid)["body"] == before
    assert _pan_logs(conn, iid) == ["[판 장부] 판 5 끝남을 못 씀 — 판 5 이 장부에 없다 (머지 dddddddddd)"]
    plain = tracker.create(conn, "장부 없는 이슈", size="M")
    rid2 = _merged(conn, plain, 1, branch="i1-plain")
    merge_worker._resume_waiters(conn, _row(conn, rid2), "dddddddddd")
    assert _pan_logs(conn, plain) == ["[판 장부] 판 1 끝남을 못 씀 — 판 장부가 없다 (머지 dddddddddd)"]
    assert len(no_resume) == 2


def test_landing_error_is_logged_and_resume_continues(conn, no_resume, monkeypatch):
    iid = _ledgered(conn)
    rid = _merged(conn, iid, 2)

    def _boom(*a, **k):
        raise RuntimeError("터짐")
    monkeypatch.setattr(pl, "mark_landed", _boom)
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    assert _pan_logs(conn, iid) == ["[판 장부] 판 2 끝남을 못 씀 — 오류 터짐"]
    assert len(no_resume) == 1


def test_landing_import_failure_is_logged_and_resume_continues(conn, no_resume, monkeypatch):
    """판 장부 모듈을 못 읽어도(import 실패) 로그 줄은 판 번호를 달고 남고, 재개는 돈다 — 핸들러가 다시 터지지 않는다."""
    iid = _ledgered(conn)
    rid = _merged(conn, iid, 2)
    monkeypatch.setitem(sys.modules, "pan_ledger", None)          # `import pan_ledger` 가 ImportError 를 낸다
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    logs = _pan_logs(conn, iid)
    assert len(logs) == 1 and logs[0].startswith("[판 장부] 판 2 끝남을 못 씀 — 오류 "), logs
    assert len(no_resume) == 1


def test_landing_is_written_before_resume(conn, monkeypatch):
    """끝남 쓰기가 재개보다 먼저다 — 재개 대역이 불릴 때 본문은 이미 그 판의 `끝남 <sha>` 를 읽는다."""
    iid = _ledgered(conn)
    rid = _merged(conn, iid, 2)
    seen = []

    def _resume(issue_id, sha, **k):
        p = _pans(conn, issue_id)[2]
        seen.append((p.state, p.sha, sha))
        return 0, ""
    monkeypatch.setattr(batch, "resume_on_merge", _resume)
    merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    assert seen == [("끝남", "dddddddddd", "dddddddddd")]


def test_landing_is_collected_not_written_on_an_executor(conn, no_resume):
    """수집 모드(실행기)에선 아무것도 쓰지 않는다 — 콘솔이 `_replay` 로 같은 함수를 다시 부른다."""
    iid = _ledgered(conn)
    before = tracker.get(conn, iid)["body"]
    rid = _merged(conn, iid, 2)

    class _Col:
        def __init__(self):
            self.steps = []

        def add(self, *a):
            self.steps.append(a)
    col = _Col()
    tok = merge_worker._COLLECT.set(col)
    try:
        merge_worker._resume_waiters(conn, _row(conn, rid), "dddddddddd")
    finally:
        merge_worker._COLLECT.reset(tok)
    assert col.steps == [("resume", "dddddddddd")]
    assert tracker.get(conn, iid)["body"] == before and no_resume == []


# ── 수리 안내 ─────────────────────────────────────────────────────────

def test_repair_prompt_carries_pan(conn):
    iid = _ledgered(conn)
    with_pan = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "i1-r", "초록", pan=2))
    without = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "i1-s", "초록"))
    for verdict in ("conflict", "gate_red", "contention"):
        p = merge_worker.repair_prompt(with_pan, verdict, "상세")
        assert f'i1-r --green "<무엇이 초록인지>" --pan 2`' in p, verdict
        assert "--pan" not in merge_worker.repair_prompt(without, verdict, "상세"), verdict


# ── 다시 올리는 안내에 판 번호 ───────────────────────────────────────────

from test_merge_branch_absent import _absent_detail, two  # noqa: E402,F401 — 진짜 저장소 둘 픽스처
from test_merge_predict import _rival_setup, live, repo  # noqa: E402,F401 — 충돌 예측 픽스처


def test_absent_branch_hint_carries_pan(conn, two):
    iid = _ledgered(conn)
    code, text = merge_queue.handle_request_api(iid, "only-claude", "초록", repo="edge", pan="2")
    assert code == 400 and "--repo claude --pan 2 로 다시 등록해라" in text, text
    code, text = merge_queue.handle_request_api(iid, "only-claude", "초록", repo="edge")
    assert code == 400 and "--repo claude 로 다시 등록해라" in text and "--pan" not in text


def test_retry_wrong_repo_hint_carries_pan(conn, two):
    iid = _ledgered(conn)
    for pan, want in ((2, "--repo claude --pan 2 로 다시 등록해라"), (0, "--repo claude 로 다시 등록해라")):
        rid = tracker.merge_req_create(conn, iid, "only-claude", "초록", repo="edge", pan=pan)
        tracker.merge_req_mark(conn, rid, "failed", _absent_detail("only-claude"))
        code, body, _loc = merge_queue.handle_retry(rid, {})
        assert code == 200 and want in body, body
        assert ("--pan" in body) == bool(pan)


def test_prediction_refusal_and_wait_carry_pan(conn, live):
    _rival_setup(conn, live)
    me = tracker.create(conn, "내 트랙", size="L", body=LEDGER)
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", pan="2")
    assert code == 409, text
    assert f'merge-request {me} mine --green "<같은 증적>" --repo edge --pan 2 --wait' in text
    assert f'--repo edge --pan 2 --anyway' in text
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge")
    assert code == 409 and "--pan" not in text
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait", pan="2")
    assert code == 200 and "merge-request(--pan 2) 로 다시 등록한다" in text, text
    assert any(t.startswith("[머지 충돌 예측 — 대기] mine") and "merge-request(--pan 2) 로 다시 등록해라" in t
               for t in [e["text"] for e in tracker.logs(conn, me)])
