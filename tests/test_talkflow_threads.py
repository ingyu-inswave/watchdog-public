import talkflow
import talk_data as tk
import tracker
import transcript_data as td


def _two_issues(conn):
    a, b = tracker.create(conn, "가", size="S"), tracker.create(conn, "나", size="S")
    return a, b


def _batch_launch(conn, bg):
    """배치 잡이 그 세션을 띄운 실행 한 줄(`batch_run.detail` 「세션 <bg8> 발사」)."""
    conn.execute("INSERT OR IGNORE INTO batch_job(key, name, created, updated) VALUES ('edge-push', 'edge-push', '', '')")
    jid = conn.execute("SELECT id FROM batch_job WHERE key='edge-push'").fetchone()[0]
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (?, ?, ?)", (jid, tk.loc(0), f"세션 {bg} 발사"))
    conn.commit()


def test_round_numbers_follow_created_and_seams_by_lease_then_origin(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, other = _two_issues(conn)
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 600, n=2, origin="launch")            # continue 잠금으로 뜬 회차는 origin launch 다
    s3, b3 = tk.session(conn, iid, 1200, n=3, origin="commit", tmux="batch-edge-push")
    s4, b4 = tk.session(conn, iid, 1800, n=4, origin="commit")
    tracker.attach_session(conn, other, b4, {"sid": s4, "name": "o"}, origin="commit")   # 다른 이슈에도 붙음
    tracker.lease_add(conn, iid, "continue", b1, b2)
    for s in (s1, s2, s3):
        tk.transcript(tmp_path, monkeypatch, s, [td.answer("x", ts=tk.z(1))])
    th = talkflow.threads(conn, iid)
    assert [(t["n"], t["seam"], t["from_n"]) for t in th] == [
        (1, "launch", None), (2, "handoff", 1), (3, "commit", None), (4, "shared", None)]
    assert th[0]["only"] and not th[3]["only"]


def test_missing_transcript_is_expired_and_batch_flag_comes_from_batch_run(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _ = _two_issues(conn)
    tk.session(conn, iid, 0, n=1, origin="commit")
    _s2, b2 = tk.session(conn, iid, 10, n=2, origin="commit")
    _batch_launch(conn, b2)
    th = talkflow.threads(conn, iid)
    assert th[0]["seam"] == "expired" and th[0]["batch"] is False
    assert th[1]["seam"] == "expired" and th[1]["batch"] is True


def test_only_here_matches_design_sql():
    conn = tracker.connect()
    iid, other = _two_issues(conn)
    _s, b = tk.session(conn, iid, 0, n=1)
    _s2, b2 = tk.session(conn, iid, 10, n=2)
    tracker.add_session(conn, other, "o", bg_id=b2)
    assert talkflow.only_here(conn, iid) == {b}


def _aged(conn, iid, sec, **kw):
    """세션 행 하나를 `sec` 초 전에 뜬 것으로 — 시험 기준 시각 `T0` 와 상관없이 지금 기준이다."""
    import time
    sid, bg = tk.session(conn, iid, 0, **kw)
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - sec))
    conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?", (at, bg))
    conn.commit()
    return sid, bg


def test_a_young_or_running_session_without_a_record_is_not_expired(tmp_path, monkeypatch):
    """기록 파일은 세션이 뜨고 몇 초 뒤에 선다 — 그 사이와 아직 도는 세션을 「보관 기간이 지나 없다」(expired)라 하지 않는다. 오래된 끝난 세션만 그렇다."""
    conn = tracker.connect()
    iid, _ = _two_issues(conn)
    _aged(conn, iid, 3 * 86400, n=1)                          # 사흘 전 · 기록 없음 · 안 돎
    _s2, b2 = _aged(conn, iid, 3 * 86400, n=2)                # 사흘 전 · 기록 없음 · 아직 돈다(등록부에 있다)
    _aged(conn, iid, 20, n=3)                                 # 20초 전 · 기록이 아직 안 섰다
    th = talkflow.threads(conn, iid, agents={b2: {"sid": ""}})
    assert [(t["n"], t["seam"]) for t in th] == [(1, "expired"), (2, "launch"), (3, "launch")]
    assert [t["seam"] for t in talkflow.threads(conn, iid)] == ["expired", "expired", "launch"]      # 도는지 모르면(agents 없음) 나이만 본다


def test_the_seam_line_of_a_young_session_says_nothing_about_expiry(tmp_path, monkeypatch):
    """이슈 대화 흐름의 이음매 줄도 같다 — 갓 뜬 세션에 「이 회차 대화는 보관 기간이 지나 없다」가 서지 않는다."""
    import talkview
    conn = tracker.connect()
    iid, _ = _two_issues(conn)
    _aged(conn, iid, 20, n=1)
    code, h = talkview.render_flow(conn, iid, sid="", token="tok", agents={}, registry=())
    assert code == 200 and "보관 기간이 지나" not in h and "1회차" in h
