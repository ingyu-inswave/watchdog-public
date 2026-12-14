"""죽은 워커가 남긴 `merge_local` 을 다시 하지 않고 잰다(팀 콘솔 P2, 이슈 #1155 Task 3).

그물의 축: ① 락을 쥔 다음 워커가 `started` 일을 확인 불가로 내리고 base 를 재서 `merged`·`failed`
로 정리하는가(다시 머지하지 않는다) ② 머지됨이면 `wait:merge` 재개까지 하는가 — 행이 이미 `merged`
여도 ③ 잴 수 없으면(MERGE_HEAD) 그 저장소만 서고 다른 저장소는 도는가 ④ 사람이 풀면 다시 도는가
⑤ `--tick` 이 대기 요청 없이도 재는가 ⑥ 옛 회수(`reap_stale_running`)는 `work_id` 없는 행만 거두는가.
"""
import datetime as dt
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import coord
import issues
import merge_queue
import merge_worker
import tracker
import work
from helpers import capture_notes


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _make_repo(path, base="develop"):
    """base + feature(b.txt 를 더함) 임시 저장소 — `test_merge_worker.py` 의 `repo` 꼴."""
    path.mkdir()
    _sh(path, "init", "-b", base)
    _sh(path, "config", "user.email", "t@t")
    _sh(path, "config", "user.name", "t")
    (path / "a.txt").write_text("base\n")
    _sh(path, "add", "."); _sh(path, "commit", "-m", "base")
    _sh(path, "checkout", "-b", "feature")
    (path / "b.txt").write_text("feature\n")
    _sh(path, "add", "."); _sh(path, "commit", "-m", "feature work")
    _sh(path, "checkout", base)
    return path


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = _make_repo(tmp_path / "repo")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


@pytest.fixture
def notes(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def resumed(monkeypatch):
    """`batch.resume_on_merge` 대역 — 부른 (이슈, sha) 를 쌓는다."""
    calls = []
    monkeypatch.setattr(batch, "resume_on_merge",
                        lambda iid, sha, branch="", conn=None, **kw:
                        calls.append((iid, sha)) or (0, ""))
    return calls


@pytest.fixture
def coord_events(monkeypatch):
    """`coord.record_event` 대역 — 조정자 사건 (이슈, 종류) 를 쌓는다. None 을 돌려 찌르기는 안 한다."""
    events = []
    monkeypatch.setattr(coord, "record_event",
                        lambda conn, iid, kind, text: events.append((iid, kind)) or None)
    return events


@pytest.fixture
def no_process(monkeypatch):
    """`process` 가 불리면 실패 — 확인 불가 요청은 다시 머지하지 않는다."""
    monkeypatch.setattr(merge_worker, "process",
                        lambda rid, **kw: pytest.fail(f"요청 {rid} 를 다시 머지했다"))


def _dead_worker(conn, branch="feature", repo="edge", state="started", req_state="running",
                 detail="처리 중"):
    """죽은 워커가 남긴 짝 — 요청은 `running`, 그 `merge_local` 일은 `started`."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, req_state, detail)
    row = tracker.merge_req(conn, rid)
    payload = {"request": rid, "repo": repo, "base": row["base"], "branch": branch,
               "issue": iid, "green": "초록"}
    now = work._now()
    cur = conn.execute(
        "INSERT INTO work(executor_id,kind,payload,state,priority,lease_until,issue_id,"
        "requested_by,result,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (work.LOCAL_EXECUTOR, "merge_local", json.dumps(payload), state, 2,
         work._now(merge_worker.MERGE_LOCAL_LEASE_SEC), iid, "merge-queue", "", now, now))
    conn.commit()
    tracker.merge_req_set_work(conn, rid, cur.lastrowid)
    return iid, rid, cur.lastrowid


def _work(conn, wid):
    r = dict(conn.execute("SELECT * FROM work WHERE id=?", (wid,)).fetchone())
    r["result"] = json.loads(r["result"] or "{}")
    return r


def _logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def test_orphan_measured_merged_resumes_waiters(conn, repo, resumed, notes, no_process):
    """`git merge` 는 끝났는데 `_mark(merged)` 전에 죽었다 — `failed` 가 아니라 `merged` 로 잰다."""
    _sh(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    merge_sha = _sh(repo, "rev-parse", "--short", "HEAD")
    iid, rid, wid = _dead_worker(conn)
    out = merge_worker.drain(repo="edge")
    req = tracker.merge_req(conn, rid)
    assert req["state"] == "merged"
    assert "확인 불가 뒤 잼" in req["detail"] and req["detail"].split()[0] == merge_sha
    assert resumed == [(iid, merge_sha)], "머지됨이면 wait:merge 재개도 한다"
    w = _work(conn, wid)
    assert w["state"] == "done"
    assert w["result"]["verdict"] == "ok" and w["result"]["sha"] == merge_sha
    assert w["result"]["settled"] == "measured"
    assert any(t.startswith("[머지 완료(늦은 확인)] feature → develop") for t in _logs(conn, iid))
    # 끝났다는 통보라 기록 갈래(`merge`)다 — 폰엔 안 가고 원장에 알림함만(`lane`)으로 남는다(이슈 #1231·#20415 판 2)
    assert not any("머지 완료(늦은 확인)" in n["title"] + n["body"] for n in notes)
    held = [dict(r) for r in conn.execute(
        "SELECT kind, gate FROM notification WHERE title LIKE '머지 완료(늦은 확인)%'")]
    assert held == [{"kind": "merge", "gate": "lane"}]
    assert "skipped" not in out
    assert _any_uncertain_note(conn) == 0, "머지됨으로 잰 일은 「확인 불가」 알림을 안 낸다"


def test_row_already_merged_still_resumes_waiters(conn, repo, monkeypatch, notes, no_process):
    """행은 `merged` 로 적혔는데 대기 재개 전에 죽었다 — 태그가 남은 이슈만 깨운다, 한 번만."""
    iid, rid, wid = _dead_worker(conn, req_state="merged", detail="abc1234 — 끝")
    waiter = tracker.create(conn, "후속", tags="wait:merge", parent_id=iid, size="M")
    woke = tracker.create(conn, "이미 깬 후속", tags="", parent_id=iid, size="M")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, last, **kw: launched.append(nid)
                        or "launched · ab12cd34 (머지 재개)")
    real = batch.resume_on_merge
    calls = []

    def spy(issue_id, sha, branch="", conn=None, **kw):
        calls.append((issue_id, sha))
        return real(issue_id, sha, branch=branch, conn=conn, **kw)

    monkeypatch.setattr(batch, "resume_on_merge", spy)
    merge_worker.drain(repo="edge")
    assert calls == [(iid, "abc1234")]
    assert launched == [waiter], "태그가 떨어진 이슈는 깨우지 않는다"
    assert woke not in launched
    w = _work(conn, wid)
    assert w["state"] == "done" and w["result"]["settled"] == "row-final"
    assert tracker.merge_req(conn, rid)["state"] == "merged", "끝난 행은 안 건드린다"
    merge_worker.drain(repo="edge")
    assert calls == [(iid, "abc1234")], "정리된 일은 다음 워커가 다시 깨우지 않는다"


def test_timeout_escape_leaves_row_failed_then_row_final(conn, repo, monkeypatch, notes):
    """`process` 밖으로 TimeoutExpired 가 새면 일은 `uncertain`, 요청은 `failed` — 다음 워커가 정리한다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")

    def boom(rid, **kw):
        raise subprocess.TimeoutExpired("git", 60)

    monkeypatch.setattr(merge_worker, "process", boom)
    merge_worker.drain(repo="edge")
    wid = tracker.merge_req(conn, rid)["work_id"]
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert _work(conn, wid)["state"] == "uncertain"
    monkeypatch.setattr(merge_worker, "process",
                        lambda rid, **kw: pytest.fail("다시 머지했다"))
    out = merge_worker.drain(repo="edge")
    w = _work(conn, wid)
    assert w["state"] == "failed" and w["result"]["settled"] == "row-final"
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert "skipped" not in out, "끝난 행의 일은 저장소를 막지 않는다"


def test_orphan_measured_unmerged_failed_no_repair(conn, repo, monkeypatch, notes, no_process):
    repairs = []
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: repairs.append(a))
    temps = [repo / ".worktrees" / f"_{kind}-feature" for kind in ("gate", "skip", "base")]
    for t in temps:
        _sh(repo, "worktree", "add", "--detach", str(t), "feature")
    iid, rid, wid = _dead_worker(conn)
    merge_worker.drain(repo="edge")
    req = tracker.merge_req(conn, rid)
    assert req["state"] == "failed"
    assert "base 에 머지가 없다" in req["detail"]
    assert repairs == [], "빨강을 본 것이 아니다 — 수리 세션은 없다"
    assert tracker.setting_get(conn, merge_worker.halt_key("edge"), "") == ""
    assert not any(t.exists() for t in temps), "남은 게이트 임시 워크트리를 치운다"
    assert len(_sh(repo, "worktree", "list").splitlines()) == 1, "등록도 남지 않는다"
    w = _work(conn, wid)
    assert w["state"] == "failed" and w["result"]["settled"] == "measured"
    assert any(t.startswith("[머지 실패] feature") for t in _logs(conn, iid))
    # 실패는 요구(`merge_fail`)라 통지 보류에 안 걸리고 폰에 간다(이슈 #1231)
    # 나가는 알림은 꼴 손질을 거쳐 제목·본문이 gist 로 바뀐다(이슈 #20415 판 3) — 원장 행이 아니라 note 를 보므로 gist 로 짚는다
    assert [n["kind"] for n in notes if "확인 불가였던 머지가 결국 실패했다" in n["title"] + n["body"]] == ["merge_fail"]
    assert _any_uncertain_note(conn) == 0, "실패로 잰 일은 「확인 불가」 알림을 안 낸다"


def _uncertain_notes(conn, wid):
    """일 `wid` 의 「머지 확인 불가」 원장 행 — dedup 에 막힌 행(gate='dedup')은 뺀다(울린 것만)."""
    return [dict(r) for r in conn.execute(
        "SELECT kind, title, body, gate FROM notification WHERE dedup=? AND gate<>'dedup'",
        (f"merge_uncertain:{wid}",))]


def _any_uncertain_note(conn):
    return conn.execute("SELECT count(*) FROM notification WHERE title LIKE '머지 확인 불가%'"
                        ).fetchone()[0]


def _blocked_edge(conn, repo):
    """edge 메인 체크아웃에 끝나지 않은 머지를 남기고 그 위에 죽은 워커의 짝을 세운다."""
    _sh(repo, "merge", "--no-ff", "--no-commit", "feature")
    return _dead_worker(conn)


def test_merge_head_keeps_uncertain_and_blocks_only_that_repo(conn, repo, tmp_path,
                                                              monkeypatch, notes):
    claude = _make_repo(tmp_path / "claude", base="main")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(claude))
    _iid, rid, wid = _blocked_edge(conn, repo)
    ciid = tracker.create(conn, "다른 저장소", size="M")
    crid = tracker.merge_req_create(conn, ciid, "feature", "초록", repo="claude")
    tracker.merge_req_mark(conn, crid, "approved", "")
    eiid = tracker.create(conn, "같은 저장소", size="M")
    erid = tracker.merge_req_create(conn, eiid, "feature2", "초록")
    tracker.merge_req_mark(conn, erid, "approved", "대기")
    ran = []
    monkeypatch.setattr(merge_worker, "process",
                        lambda r, **kw: ran.append(r) or (False, "보류", "held"))
    # 줄이 저장소마다라(이슈 #1538) 두 저장소는 각자 drain 이다 — 막힌 edge 줄은 아무것도 안 밀고, claude 줄은 돈다
    out = merge_worker.drain(repo="edge")
    assert _work(conn, wid)["state"] == "uncertain"
    assert tracker.merge_req(conn, rid)["state"] == "running"
    assert "확인 불가" in out["skipped"] and f"큐 {rid}" in out["skipped"]
    assert "끝나지 않은 머지" in out["skipped"]
    assert ran == [], "막힌 저장소는 다시 머지도 다음 요청도 안 민다"
    other = merge_worker.drain(repo="claude")
    assert ran == [crid], "다른 저장소는 돈다"
    assert "skipped" not in other, "claude 줄은 edge 의 확인 불가를 모른다"
    assert tracker.merge_req(conn, erid)["detail"] == "대기", "건너뛴 행의 상태는 안 건드린다"
    release = f"bin/console post /merge/{rid}/uncertain-clear"
    assert release in out["skipped"], "보고는 실제로 푸는 길을 가리킨다(없는 단추가 아니라)"
    assert "/merge 에서 확인 불가 풀기" not in out["skipped"]
    # (a) 확인 불가 일 하나에 요구 알림 한 건 — 소리 없이 서지 않는다
    sent = _uncertain_notes(conn, wid)
    assert len(sent) == 1 and sent[0]["kind"] == "blocked"
    assert sent[0]["title"] == f"머지 확인 불가: #{_iid} feature"
    assert "끝나지 않은 머지" in sent[0]["body"] and release in sent[0]["body"]
    # (b) 같은 일이 아직 확인 불가인 다음 drain 은 다시 울리지 않는다(dedup)
    out2 = merge_worker.drain(repo="edge")
    assert "확인 불가" in out2["skipped"]
    assert len(_uncertain_notes(conn, wid)) == 1, "다음 drain 은 같은 일로 두 번 안 울린다"
    assert _any_uncertain_note(conn) == 2, "두 번째는 dedup 행으로만 남는다"


def test_clear_uncertain_marks_failed_and_unblocks(conn, repo, monkeypatch, notes):
    iid, rid, wid = _blocked_edge(conn, repo)
    eiid = tracker.create(conn, "같은 저장소", size="M")
    erid = tracker.merge_req_create(conn, eiid, "feature2", "초록")
    tracker.merge_req_mark(conn, erid, "approved", "")
    ran = []
    monkeypatch.setattr(merge_worker, "process",
                        lambda r, **kw: ran.append(r) or (False, "보류", "held"))
    merge_worker.drain(repo="edge")
    assert ran == []
    ok, _msg = merge_worker.clear_uncertain(conn, rid)
    assert ok
    w = _work(conn, wid)
    assert w["state"] == "cancelled" and w["result"]["settled"] == "human"
    req = tracker.merge_req(conn, rid)
    assert req["state"] == "failed" and req["detail"] == "확인 불가를 사람이 풀었다"
    assert any("확인 불가" in t for t in _logs(conn, iid))
    assert merge_worker.clear_uncertain(conn, rid) == (False, "확인 불가 상태가 아니다")
    assert len(_uncertain_notes(conn, wid)) == 1
    before = _any_uncertain_note(conn)
    merge_worker.drain(repo="edge")
    assert ran == [erid], "풀고 나면 같은 저장소의 다음 승인 요청이 돈다"
    # (d) 풀고 나면 그 일로 더는 알림이 없다(dedup 행조차 안 생긴다)
    assert _any_uncertain_note(conn) == before


def test_tick_settles_without_approved_rows(conn, repo, resumed, notes, no_process, monkeypatch):
    _sh(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    _iid, rid, wid = _dead_worker(conn)
    assert tracker.merge_req_next(conn) is None
    assert tracker.merge_req_running_with_work(conn)
    assert tracker.merge_req_lanes(conn) == ["edge"], "그 행의 저장소도 줄이다"
    # 워커를 못 띄우면 그 자리에서 그 저장소 drain 이다(이슈 #1538) — 띄우는 길은 test_merge_lanes_1538 이 잰다
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda repo=None: False)
    merge_worker.main(["--tick"])
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert _work(conn, wid)["state"] == "done"
    assert not tracker.merge_req_running_with_work(conn)


def _age(conn, rid, minutes):
    old = (dt.datetime.now() - dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (old, rid))
    conn.commit()


def test_stale_running_skips_work_rows(conn):
    _iid, with_work, _wid = _dead_worker(conn)
    iid = tracker.create(conn, "옛 행", size="M")
    legacy = tracker.merge_req_create(conn, iid, "old", "초록")
    tracker.merge_req_mark(conn, legacy, "running", "")
    _age(conn, with_work, 31)
    _age(conn, legacy, 31)
    assert [r["id"] for r in tracker.merge_req_stale_running(conn, minutes=30)] == [legacy]


def test_legacy_running_without_work_still_reaped(conn):
    iid = tracker.create(conn, "옛 행", size="M")
    rid = tracker.merge_req_create(conn, iid, "old", "초록")
    tracker.merge_req_mark(conn, rid, "running", "")
    _age(conn, rid, 31)
    assert merge_worker.reap_stale_running(conn) == 1
    assert tracker.merge_req(conn, rid)["state"] == "approved"


@pytest.fixture
def live(tmp_path, monkeypatch):
    import threading

    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post(base, path, **fields):
    import urllib.error
    import urllib.parse
    import urllib.request
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{base}{path}", data=data, method="POST")

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None                     # 302 를 그대로 보고 싶다

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.headers.get("Location")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location")


def test_uncertain_clear_route(live, conn, repo):
    _iid, rid, wid = _blocked_edge(conn, repo)
    merge_worker.drain(repo="edge")
    assert _work(conn, wid)["state"] == "uncertain"
    code, _loc = _post(live, f"/merge/{rid}/uncertain-clear")
    assert code == 403, "토큰 없는 요청은 막는다"
    assert _work(conn, wid)["state"] == "uncertain"
    code, loc = _post(live, f"/merge/{rid}/uncertain-clear", token="tok")
    assert (code, loc) == (302, "/merge")
    assert _work(conn, wid)["state"] == "cancelled"
    assert tracker.merge_req(conn, rid)["state"] == "failed"


def test_measured_merged_records_one_coord_event(conn, repo, resumed, notes, no_process,
                                                 coord_events):
    """죽은 워커는 `process` 래퍼의 사건에 못 닿았다 — 잰 결과가 조정자에게 한 번 간다."""
    _sh(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    iid, _rid, _wid = _dead_worker(conn)
    merge_worker.drain(repo="edge")
    merge_worker.drain(repo="edge")
    assert coord_events == [(iid, "merge")]


def test_measured_failed_records_one_coord_event(conn, repo, notes, no_process, coord_events):
    iid, _rid, _wid = _dead_worker(conn)
    merge_worker.drain(repo="edge")
    merge_worker.drain(repo="edge")
    assert coord_events == [(iid, "merge_fail")]


def test_row_final_records_no_coord_event(conn, repo, resumed, notes, no_process, coord_events):
    """행이 이미 끝났으면 사건도 이미 났다(또는 `process` 가 error 사건을 냈다) — 두 번 넣지 않는다."""
    _dead_worker(conn, req_state="merged", detail="abc1234 — 끝")
    _dead_worker(conn, branch="other", req_state="failed", detail="예상 못 한 오류")
    merge_worker.drain(repo="edge")
    assert coord_events == []


def test_human_clear_records_one_coord_event(conn, repo, notes, coord_events):
    iid, rid, _wid = _blocked_edge(conn, repo)
    merge_worker.drain(repo="edge")
    assert coord_events == []
    assert merge_worker.clear_uncertain(conn, rid)[0]
    assert coord_events == [(iid, "merge_fail")]


def test_clear_remeasures_and_marks_merged_when_merge_landed(conn, repo, resumed, notes,
                                                            no_process, coord_events):
    """훅 도중 죽어 커밋은 base 에 있는데 MERGE_HEAD 가 남았다 — 사람이 걷고 풀면 `merged` 로 잰다."""
    feature_tip = _sh(repo, "rev-parse", "feature")
    _sh(repo, "merge", "--no-ff", "feature", "-m", "merge feature")
    merge_sha = _sh(repo, "rev-parse", "--short", "HEAD")
    git_dir = _sh(repo, "rev-parse", "--absolute-git-dir")
    with open(os.path.join(git_dir, "MERGE_HEAD"), "w") as f:
        f.write(feature_tip + "\n")
    iid, rid, wid = _dead_worker(conn)
    out = merge_worker.drain(repo="edge")
    assert "확인 불가" in out["skipped"] and _work(conn, wid)["state"] == "uncertain"
    _sh(repo, "merge", "--quit")                    # 사람이 체크아웃을 보고 성사를 받아들인다
    ok, msg = merge_worker.clear_uncertain(conn, rid)
    assert ok and "다시 재서" in msg
    req = tracker.merge_req(conn, rid)
    assert req["state"] == "merged" and req["detail"].split()[0] == merge_sha
    assert resumed == [(iid, merge_sha)], "머지됨이면 wait:merge 후속을 깨운다"
    w = _work(conn, wid)
    assert w["state"] == "done" and w["result"]["settled"] == "measured"
    assert coord_events == [(iid, "merge")]
