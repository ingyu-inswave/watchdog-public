"""보내기 전 글이 화면에 닿는 길(이슈 #20289 판 1) — 흐름 자료 `pre`, 흐름 도장, 「내 요청」 자료 `myreq.unsent`."""
import myreq
import sessionchat_data as sd
import talk_data as tk
import talkflow
import talkview
import tracker


def test_build_lists_pre_rows_and_hides_their_files(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = tracker.create(conn, "보내기 전", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    fid = tracker.add_file(conn, iid, "둔 그림.png", 10)
    conn.execute("UPDATE issue_file SET created=?", (tk.loc(5),))
    conn.commit()
    kept = tracker.add_session_chat(conn, iid, "", "c000000d1", "socket", "둔 글", [fid], state="kept")
    sched = tracker.add_session_chat(conn, iid, s1, "c000000d2", "socket", "걸 글", [], state="sched",
                                     due="2026-12-12T09:00:00")
    orphan = tracker.add_session_chat(conn, iid, "", "c000000d3", "socket", "못 간 예약", [], state="failed", via="sched")
    tracker.add_session_chat(conn, iid, s1, "c000000d4", "socket", "실이 그리는 못 간 예약", [], state="failed",
                             via="sched")
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert [c["id"] for c in f["pre"]] == [sched, kept, orphan]
    assert [it for it in f["items"] if it["kind"] == "attach"] == []


def test_flow_stamp_moves_on_pre_rows_even_in_the_same_second(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-11T08:18:00")
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)

    def stamp():
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=[], agents=None, memo={})
    a = stamp()
    cid = tracker.add_session_chat(conn, iid, "", "c000000e1", "socket", "둔 글", [], state="kept")
    b = stamp()
    assert b != a
    tracker.set_session_chat_pre(conn, cid, iid, state="sched", due="2026-12-12T09:00:00", reason="",
                                 only_from="kept", only_due="")
    c = stamp()
    assert c != b
    tracker.set_session_chat_pre(conn, cid, iid, state="sched", due="2026-12-12T10:00:00", reason="",
                                 only_from="sched", only_due="2026-12-12T09:00:00")
    d = stamp()
    assert d != c                                    # 같은 초, 같은 상태 — 보낼 시각만 바뀌었다
    tracker.delete_pre_chat(conn, iid, cid)
    assert stamp() != d


def test_unsent_lists_pre_rows_across_issues(conn):
    a = tracker.create(conn, "가 이슈", size="S")
    b = tracker.create(conn, "나 이슈", size="S")
    k = tracker.add_session_chat(conn, a, "", "c000000e2", "socket", "둔 글", [], state="kept")
    s2 = tracker.add_session_chat(conn, b, "", "c000000e3", "socket", "늦은 예약", [], state="sched",
                                  due="2026-12-12T09:00:00")
    s1 = tracker.add_session_chat(conn, a, "", "c000000e4", "socket", "이른 예약", [], state="sched",
                                  due="2026-12-11T18:00:00")
    tracker.add_session_chat(conn, a, sd.SID, "c000000e5", "socket", "간 글", [])
    got = myreq.unsent(conn)
    assert [(r["id"], r["title"]) for r in got] == [(s1, "가 이슈"), (s2, "나 이슈"), (k, "가 이슈")]
    assert {"text", "due", "state", "reason", "fids", "sid", "mid", "issue_id", "updated"} <= set(got[0])


def test_unsent_on_idea_issue_keeps_its_title(conn):
    """조각(kind='idea') 이슈에 둔 글도 이슈 제목을 단다 — `issue_task` 뷰로 붙이면 제목이 빈다(`test_inbox_leak` 허용 근거)."""
    iid = tracker.create(conn, "조각 이슈", kind="idea")
    tracker.add_session_chat(conn, iid, "", "c000000e6", "socket", "둔 글", [], state="kept")
    assert [r["title"] for r in myreq.unsent(conn)] == ["조각 이슈"]
