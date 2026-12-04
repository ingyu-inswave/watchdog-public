"""`migrate plan` — 옮길 업무 이슈 제안과 글 검사(이슈 #1165 A8, spec 2026-10-16-team-migration 4.1·4.3).

열린 이슈(`open`·`doing`·`hold`)마다 신호로 옮김·남김·물음을 붙이고, 사슬로 이어진 열린 이슈는 한 덩어리로 같은
쪽이다(엇갈리면 덩어리 전체가 물음). 글(제목·본문·로그·결정·첨부 이름)에 비밀값 패턴, 이 머신 신원 값, 개인 site 의
`migrate.personal_values` 를 걸어 걸린 줄을 보인다. 고객사 이름은 걸지 않는다(업무 이슈라 당연히 있다)."""
import os
import subprocess
import sys

import pytest

import issues
import migrate
import sitecfg
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _plan(conn, **kw):
    kw.setdefault("identity", [])
    kw.setdefault("personal", [])
    kw.setdefault("customers", [])
    return {r["id"]: r for r in migrate.plan(conn, **kw)}


def _mr(conn, iid, repo):
    conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated)"
                 " VALUES(?,?,?,?,?,?)", (iid, repo, f"b{iid}", "merged", "2026-10-01", "2026-10-01"))
    conn.commit()


def test_plan_edge_tag_moves(conn):
    a = tracker.create(conn, "화면 고침", size="M", tags="edgesquare")
    b = tracker.create(conn, "머지만 edge", size="M")
    _mr(conn, b, "edge")
    pid = tracker.project_create(conn, "kb-thek", "KB 차세대")
    c = tracker.create(conn, "고객 프로젝트 일", size="M")
    assert tracker.set_issue_projects(conn, c, [pid])
    d = tracker.create(conn, "고객사 태그", size="M", tags="가상금고")
    rows = _plan(conn, customers=["가상금고"])
    for iid in (a, b, c, d):
        assert rows[iid]["proposal"] == "move", rows[iid]
    assert "edgesquare" in rows[a]["reason"]
    assert "edge" in rows[b]["reason"]
    assert "kb-thek" in rows[c]["reason"]
    assert "가상금고" in rows[d]["reason"]


def test_plan_console_hub_keeps(conn):
    pid = tracker.project_create(conn, "console-hub", "관제소")
    a = tracker.create(conn, "관제소 일", size="M")
    assert tracker.set_issue_projects(conn, a, [pid])
    b = tracker.create(conn, "kvm 일", size="M", tags="kvm")
    c = tracker.create(conn, "claude 머지", size="M")
    _mr(conn, c, "claude")
    rows = _plan(conn)
    for iid in (a, b, c):
        assert rows[iid]["proposal"] == "keep", rows[iid]
    assert "console-hub" in rows[a]["reason"]


def test_plan_unknown_is_question(conn):
    a = tracker.create(conn, "아무 신호 없음", size="M")
    b = tracker.create(conn, "양쪽 신호", size="M", tags="edgesquare,console")
    done = tracker.create(conn, "닫힌 것", size="M", tags="edgesquare")
    tracker.update(conn, done, state="done")
    rows = _plan(conn)
    assert rows[a]["proposal"] == "question"
    assert rows[b]["proposal"] == "question"
    assert done not in rows                           # 닫힌 이슈는 목록에 없다(남긴다)


def test_plan_chain_mixed_is_question(conn):
    # 부모·자식이 엇갈리면 덩어리 전체가 물음이다 — 한쪽만 옮겨지면 안 된다
    p = tracker.create(conn, "부모", size="M", tags="edgesquare")
    ch = tracker.create(conn, "자식", size="M", tags="console", parent_id=p)
    # 선행(issue_dep)으로 이어진 셋째도 같은 덩어리다
    w = tracker.create(conn, "기다리는 이", size="M")
    assert tracker.add_dep(conn, w, ch) is None
    # 같은 쪽으로만 이어진 덩어리는 신호 없는 이까지 그 쪽을 따른다
    q = tracker.create(conn, "옮길 부모", size="M", tags="edgesquare")
    q2 = tracker.create(conn, "신호 없는 자식", size="M", parent_id=q)
    # 신호 없는 이끼리의 덩어리는 엇갈림이 아니라 그냥 물음이다
    n1 = tracker.create(conn, "신호 없는 부모", size="M")
    n2 = tracker.create(conn, "신호 없는 자식", size="M", parent_id=n1)
    rows = _plan(conn)
    assert rows[n1]["proposal"] == rows[n2]["proposal"] == "question"
    assert "엇갈" not in rows[n2]["reason"] and "신호 없음" in rows[n2]["reason"]
    for iid in (p, ch, w):
        assert rows[iid]["proposal"] == "question", rows[iid]
        assert "엇갈" in rows[iid]["reason"]
    assert rows[q]["proposal"] == rows[q2]["proposal"] == "move"
    assert f"#{q}" in rows[q2]["reason"]


def test_plan_closed_parent_reason(conn):
    p = tracker.create(conn, "닫힌 부모", size="M")
    ch = tracker.create(conn, "열린 자식", size="M", tags="edgesquare", parent_id=p)
    dep = tracker.create(conn, "닫힌 선행", size="M")
    assert tracker.add_dep(conn, ch, dep) is None
    tracker.update(conn, p, state="done")
    tracker.update(conn, dep, state="done")
    rows = _plan(conn)
    assert rows[ch]["proposal"] == "move"           # 닫힌 고리는 제안을 바꾸지 않는다
    assert f"부모 #{p}" in rows[ch]["reason"] and "번호만 둔다" in rows[ch]["reason"]
    assert f"선행 #{dep}" in rows[ch]["reason"] and "고리를 지운다" in rows[ch]["reason"]


def test_plan_flags_personal_text(conn, tmp_path, monkeypatch):
    site = tmp_path / "site.toml"
    site.write_text('[migrate]\npersonal_values = ["192.0.2.8"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    assert migrate.personal_values() == ["192.0.2.8"]
    a = tracker.create(conn, "업무", size="M", tags="edgesquare", body="본문은 깨끗하다")
    tracker.add_log(conn, a, "리포트 https://192.0.2.8:8097/issues/1 을 봐라")
    tok = "ghp_" + "A" * 36
    tracker.add_log(conn, a, f"토큰 {tok} 이 찍혔다")
    tracker.add_decision(conn, a, title="어느 길", body="someone-host 의 설정 를 쓰나")
    tracker.add_file(conn, a, "192.0.2.8-capture.png", 3)
    clean = tracker.create(conn, "깨끗한 업무", size="M", tags="edgesquare")
    rows = _plan(conn, personal=None, identity=["someone-host"])
    hits = rows[a]["hits"]
    assert any(h.startswith("로그") and "personal" in h and "192.0.2.8" in h for h in hits), hits
    assert any(h.startswith("로그") and "secret" in h for h in hits), hits
    assert not any(tok in h for h in hits), "비밀값 자체는 목록에 싣지 않는다"
    assert any(h.startswith("결정") and "identity" in h for h in hits), hits
    assert any(h.startswith("첨부 이름") for h in hits), hits
    assert rows[clean]["hits"] == []
    # 글을 지우지 않는다
    assert conn.execute("SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text LIKE '%192.0.2.8%'",
                        (a,)).fetchone()[0] == 1


def test_plan_customer_name_not_flagged(conn):
    a = tracker.create(conn, "가상금고 SSE", size="M", tags="가상금고",
                       body="가상금고 운영 서버에서 가상은행 과 같은 증상")
    tracker.add_log(conn, a, "가상금고 담당자에게 물었다")
    rows = _plan(conn, customers=["가상금고", "가상은행"])
    assert rows[a]["proposal"] == "move"
    assert rows[a]["hits"] == []


def test_plan_tsv_roundtrip_and_mark(conn, tmp_path):
    a = tracker.create(conn, "옮길\t제목", size="M", tags="edgesquare")
    b = tracker.create(conn, "남길", size="M", tags="console")
    c = tracker.create(conn, "물음", size="M")
    rows = migrate.plan(conn, identity=[], personal=[], customers=[])
    out = tmp_path / "plan.tsv"
    migrate.write_plan(rows, str(out))
    got = migrate.read_plan(str(out))
    assert [(r["id"], r["proposal"]) for r in got] == [(a, "move"), (b, "keep"), (c, "question")]
    assert all(len(line.split("\t")) == 5 for line in out.read_text(encoding="utf-8").splitlines()
               if line and not line.startswith("#"))
    assert migrate.mark(conn, rows) == [a]
    assert migrate.HOLD_TAG in tracker.get(conn, a)["tags"].split(",")
    assert migrate.HOLD_TAG not in tracker.get(conn, b)["tags"].split(",")


def test_plan_cli_writes_tsv(tmp_path):
    db = tmp_path / "t.db"
    c = tracker.connect(str(db))
    a = tracker.create(c, "옮길 것", size="M", tags="edgesquare")
    c.close()
    out = tmp_path / "plan.tsv"
    env = dict(os.environ, WATCHDOG_TRACKER_DB=str(db))
    p = subprocess.run([sys.executable, os.path.join(WD, "bin", "migrate"), "plan", "--out", str(out), "--mark"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert f"{a}\t옮길 것\tmove\t" in out.read_text(encoding="utf-8")
    assert "옮김 1" in p.stdout
    c = tracker.connect(str(db))
    assert migrate.HOLD_TAG in tracker.get(c, a)["tags"]
    c.close()


def test_hold_migrate_blocks_launch(conn, _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "옮기는 중", size="M", tags=f"edgesquare,{migrate.HOLD_TAG}")
    line = issues._auto_launch(conn, iid, None, auto_next=False, why="시험")
    assert line.startswith("launch-blocked"), line
    assert migrate.HOLD_TAG in line
    code, page, loc = issues.handle_session_launch(iid, {"token": ["t"], "pf_force": ["1"]})
    assert loc == ""
    assert migrate.HOLD_TAG in page
    assert _isolate_dispatch_run_claude == []
    # 태그를 떼면 다시 발사된다(되돌리기)
    assert tracker.claim_issue_tag(conn, iid, migrate.HOLD_TAG)
    line = issues._auto_launch(conn, iid, None, auto_next=False, why="시험")
    assert not line.startswith("launch-blocked"), line


def test_hold_migrate_queue_tick_is_quiet(conn, monkeypatch, _isolate_dispatch_run_claude):
    """담당 클로드인 🟢 이슈에 표식을 단 뒤 승인 대기열 tick 이 돌아도 이슈는 그대로다(리뷰 I1) — 칩이 「대기(옮기는
    중)」라 대기열에 들지 않는다. 선점(open→doing)도, 보류 내림도, 「[발사 실패]」 로그도, 차단 알림도 없다. 그래야
    export 가 담는 상태와 seal 이 적어 둘 「옮기기 직전 상태」가 사람이 둔 그대로다."""
    import batch
    import notify
    tracker.set_src("web", "판정 칸")
    try:
        iid = tracker.create(conn, "옮길 바로가능", size="S", owner="claude", tags="edgesquare")
    finally:
        tracker.clear_src()
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=None)]
    assert migrate.mark(conn, [{"id": iid, "proposal": "move"}]) == [iid]
    before = dict(tracker.get(conn, iid))
    n_logs = len(tracker.logs(conn, iid))
    sent = []
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: (sent.append((a, k)), (True, ""))[1])
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda c, agents=None: 0)
    assert batch.fill_launch_queue()[0] == 0
    line = issues.launch_ready_now(conn, iid, "판정 칸 「클로드」", live=0)   # 판정 칸·관리인 길도 같은 함수다
    assert line.startswith("대기 — ") and "옮기는 중" in line, line
    assert dict(tracker.get(conn, iid)) == before                  # 상태·담당·updated·착수 시각 그대로
    assert len(tracker.logs(conn, iid)) == n_logs
    assert sent == []
    assert _isolate_dispatch_run_claude == []
    chip, why = tracker.triage_chip(tracker.get(conn, iid), [], [])
    assert (chip, why) == ("wait", "옮기는 중")
    # 표식을 떼면 다시 🟢 다
    assert tracker.claim_issue_tag(conn, iid, migrate.HOLD_TAG)
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=None)]
