"""`migrate seal`·`undo` — 개인 콘솔의 안내 행과 되돌리기(이슈 #1165 A10, spec 2026-10-16-team-migration 4.4·4.6).

타워의 개인 DB 에서 옮긴 이슈를 같은 번호의 안내 행으로 만든다: 옮기기 직전 상태·종료 유형·태그를
`migrate_map(kind='seal')` 에 적고, 상태 `done`·종료 유형 `인계`·마지막 로그 「팀 콘솔로 옮김 — <url>/issues/<N>」.
연결 프로젝트(`console-hub` 밖)는 「팀 콘솔로 옮김」 상태가 된다. 다음 번호는 20001 이다. `undo` 는 그 행으로
상태와 태그를 되돌리고 「옮기기 되돌림」 한 줄을 더한다 — 다음 번호는 되돌리지 않는다.

화면 몫: 안내 행의 이슈 화면 맨 위에 팀 링크, 팀 콘솔에서 부모가 옮겨 오지 않은 번호면 링크 대신
「개인 콘솔 #N(옮기지 않음)」 글. 눈 확인용 DB 는 `build_capture_db` 가 만든다(리포트에 주소와 명령)."""
import os
import subprocess
import sys

import pytest

import config
import issues
import migrate
import projects
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAM = "https://esqdev.inswave.kr/watchdog"


def _world(conn):
    """옮길 a(태그 edgesquare·wait:merge·hold:migrate, doing, 프로젝트 kb-thek·console-hub), 남길 b."""
    pid = tracker.project_create(conn, "kb-thek", "KB 차세대")
    hub = tracker.project_create(conn, "console-hub", "관제소")
    a = tracker.create(conn, "옮길 일", size="M", tags="edgesquare,wait:merge")
    b = tracker.create(conn, "남길 일", size="M", tags="console")
    tracker.update(conn, a, state="doing")
    assert tracker.set_issue_projects(conn, a, [pid, hub])
    tracker.add_log(conn, a, "옮기기 전 로그")
    assert tracker.add_issue_tag(conn, a, migrate.HOLD_TAG)
    return {"a": a, "b": b, "pid": pid, "hub": hub}


def _plan(tmp_path, s):
    path = str(tmp_path / "plan.tsv")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{migrate.PLAN_HEADER}\n{s['a']}\t옮길 일\tmove\t\t\n{s['b']}\t남길 일\tkeep\t\t\n")
    return migrate.read_plan(path), path


@pytest.fixture
def sealed(tmp_path):
    conn = tracker.connect(str(tmp_path / "p.db"))
    s = _world(conn)
    rows, path = _plan(tmp_path, s)
    s.update(conn=conn, rows=rows, plan=path, before=tracker.get(conn, s["a"]))
    s["res"] = migrate.seal(conn, rows, TEAM)
    yield s
    conn.close()


def _tags(row):
    return set(filter(None, row["tags"].split(",")))


def test_seal_sets_done_handoff_and_log(sealed):
    c, a = sealed["conn"], sealed["a"]
    row = tracker.get(c, a)
    assert row["state"] == "done" and row["end_kind"] == "인계"
    assert tracker.logs(c, a)[0]["text"] == f"팀 콘솔로 옮김 — {TEAM}/issues/{a}"
    assert sealed["res"]["sealed"] == [a]
    # 남길 이슈는 그대로
    b = tracker.get(c, sealed["b"])
    assert b["state"] == "open" and tracker.logs(c, sealed["b"]) == []
    # 옮기기 직전 상태가 대응표에 있다
    saved = migrate.seal_state(c, a)
    assert saved["state"] == "doing" and saved["end_kind"] == ""
    assert set(saved["tags"].split(",")) == {"edgesquare", "wait:merge", migrate.HOLD_TAG}
    # 연결 프로젝트는 「팀 콘솔로 옮김」, console-hub 는 그대로
    assert tracker.project_get(c, sealed["pid"])["state"] == "moved"
    assert tracker.PROJECT_STATE_LABEL["moved"] == "팀 콘솔로 옮김"
    assert tracker.project_get(c, sealed["hub"])["state"] == "active"


def test_seal_bumps_to_20001(sealed):
    assert tracker.create(sealed["conn"], "개인 콘솔 새 이슈", size="S") == 20001


def test_seal_removes_hold_tag(sealed):
    tags = _tags(tracker.get(sealed["conn"], sealed["a"]))
    assert migrate.HOLD_TAG not in tags and "edgesquare" in tags


def test_seal_twice_is_noop(sealed):
    c, a = sealed["conn"], sealed["a"]
    n_logs = len(tracker.logs(c, a))
    n_map = c.execute("SELECT COUNT(*) FROM migrate_map").fetchone()[0]
    res = migrate.seal(c, sealed["rows"], TEAM)
    assert res["sealed"] == [] and res["already"] == [a] and res["projects"] == []
    assert len(tracker.logs(c, a)) == n_logs
    assert c.execute("SELECT COUNT(*) FROM migrate_map").fetchone()[0] == n_map
    assert migrate.seal_state(c, a)["state"] == "doing"        # 두 번째가 「done」 으로 덮지 않는다


def test_seal_refuses_before_changing_anything(tmp_path):
    """옮길 이슈가 없거나 이미 닫혔으면(안내 행이 아닌데) 아무것도 바꾸지 않고 거절한다. 팀 주소 꼴도 본다."""
    conn = tracker.connect(str(tmp_path / "p.db"))
    s = _world(conn)
    rows, _ = _plan(tmp_path, s)
    with pytest.raises(migrate.MigrateError, match="주소"):
        migrate.seal(conn, rows, "javascript:alert(1)")
    tracker.update(conn, s["a"], state="done")
    with pytest.raises(migrate.MigrateError, match=f"#{s['a']}"):
        migrate.seal(conn, rows, TEAM)
    with pytest.raises(migrate.MigrateError, match="#999"):
        migrate.seal(conn, [{"id": 999, "proposal": "move"}], TEAM)
    with pytest.raises(migrate.MigrateError, match="move"):
        migrate.seal(conn, [r for r in rows if r["proposal"] == "keep"], TEAM)
    assert migrate.seal_state(conn, s["a"]) is None
    assert tracker.create(conn, "번호", size="S") < 20001
    conn.close()


def test_undo_restores_state_and_tags(sealed):
    c, a = sealed["conn"], sealed["a"]
    res = migrate.undo(c, sealed["rows"])
    assert res["restored"] == [a]
    row = tracker.get(c, a)
    assert row["state"] == "doing" and row["end_kind"] == "" and row["done_at"] is None
    # 태그는 옮기기 직전 그대로 — 단 hold:migrate 는 되돌리지 않는다(되돌리기는 옮기기를 접는 것이다 —
    # 남기면 그 이슈가 발사를 계속 거절한다). seal 이 완료 전이로 뗀 wait:merge 는 돌아온다.
    assert _tags(row) == {"edgesquare", "wait:merge"}
    assert tracker.project_get(c, sealed["pid"])["state"] == "active"
    assert migrate.seal_state(c, a) is None
    # 다음 번호는 되돌리지 않는다
    assert tracker.create(c, "되돌린 뒤 새 이슈", size="S") == 20001
    # 두 번째 undo 는 할 것이 없다
    assert migrate.undo(c, sealed["rows"])["restored"] == []


def test_undo_keeps_log_adds_line(sealed):
    c, a = sealed["conn"], sealed["a"]
    migrate.undo(c, sealed["rows"])
    texts = [r["text"] for r in tracker.logs(c, a)]
    assert texts[0] == "옮기기 되돌림"
    assert texts[1] == f"팀 콘솔로 옮김 — {TEAM}/issues/{a}"
    assert "옮기기 전 로그" in texts
    assert migrate.undo(c, sealed["rows"])["restored"] == [] and len(tracker.logs(c, a)) == len(texts)


def test_seal_after_undo_seals_again(sealed):
    """되돌린 뒤 다시 seal 하면 다시 안내 행이 된다(대응표 행을 undo 가 지운다)."""
    c, a = sealed["conn"], sealed["a"]
    migrate.undo(c, sealed["rows"])
    assert tracker.add_issue_tag(c, a, migrate.HOLD_TAG)
    assert migrate.seal(c, sealed["rows"], TEAM + "/")["sealed"] == [a]
    assert tracker.logs(c, a)[0]["text"] == f"팀 콘솔로 옮김 — {TEAM}/issues/{a}"   # 끝 / 는 한 번만


def test_cli_seal_undo(tmp_path):
    db = str(tmp_path / "p.db")
    conn = tracker.connect(db)
    s = _world(conn)
    _rows, plan = _plan(tmp_path, s)
    conn.close()
    env = dict(os.environ, WATCHDOG_TRACKER_DB=db)
    run = [sys.executable, os.path.join(WD, "bin", "migrate")]
    p = subprocess.run(run + ["seal", "--plan", plan, "--team-url", TEAM], capture_output=True, text=True,
                       env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert f"#{s['a']}" in p.stdout and "20001" in p.stdout
    p = subprocess.run(run + ["seal", "--plan", plan, "--team-url", TEAM], capture_output=True, text=True,
                       env=env, timeout=60)
    assert p.returncode == 0 and "이미" in p.stdout, (p.stdout, p.stderr)
    p = subprocess.run(run + ["undo", "--plan", plan], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0 and f"#{s['a']}" in p.stdout, (p.stdout, p.stderr)
    assert f"#{s['a']}: wait:merge" in p.stdout, p.stdout       # 되살린 기다림을 이슈마다 알린다
    p = subprocess.run(run + ["seal", "--plan", plan], capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 2                                       # --team-url 은 꼭 준다
    conn = tracker.connect(db)
    assert tracker.get(conn, s["a"])["state"] == "doing"
    conn.close()


def _untouched(conn, s, before):
    """거절 뒤 아무것도 안 바뀌었다 — 이슈 행·로그·seal 행·다음 번호."""
    assert tracker.get(conn, s["a"]) == before["row"]
    assert len(tracker.logs(conn, s["a"])) == before["logs"]
    assert migrate.seal_state(conn, s["a"]) is None
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='issue'").fetchone()
    assert (seq[0] if seq else 0) == before["seq"] and before["seq"] < 20001


def _snapshot(conn, s):
    seq = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='issue'").fetchone()
    return {"row": tracker.get(conn, s["a"]), "logs": len(tracker.logs(conn, s["a"])), "seq": seq[0] if seq else 0}


def test_seal_undo_refuse_import_target_db(tmp_path):
    """import 를 받은 DB(대응표 kind='issue' 행 = 팀 DB 사본을 --db 로 준 경우)면 아무것도 쓰기 전에 거절한다."""
    conn = tracker.connect(str(tmp_path / "t.db"))
    s = _world(conn)
    rows, _ = _plan(tmp_path, s)
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('issue', ?, ?, 'sha', ?)",
                 (s["a"], s["a"], tracker._now()))
    conn.commit()
    before = _snapshot(conn, s)
    with pytest.raises(migrate.MigrateError, match="import"):
        migrate.seal(conn, rows, TEAM)
    with pytest.raises(migrate.MigrateError, match="import"):
        migrate.undo(conn, rows)
    _untouched(conn, s, before)
    conn.close()


@pytest.mark.parametrize("server_shaped", [True, False])
def test_seal_undo_refuse_server_db(tmp_path, server_shaped):
    """팀 서버 DB(일지 `team_change` 표가 있다)면 대응표가 비어 있어도 거절한다 — 거기서 seal 하면 다음 번호가 20001 로
    상한 20000 을 넘는다. 개인 DB(표 없음)는 그대로 봉한다(두 상태)."""
    conn = tracker.connect(str(tmp_path / "s.db"))
    s = _world(conn)
    rows, _ = _plan(tmp_path, s)
    if server_shaped:
        from server import schema
        schema.ensure(conn)
        conn.commit()
        before = _snapshot(conn, s)
        with pytest.raises(migrate.MigrateError, match="서버"):
            migrate.seal(conn, rows, TEAM)
        with pytest.raises(migrate.MigrateError, match="서버"):
            migrate.undo(conn, rows)
        _untouched(conn, s, before)
    else:
        migrate.seal(conn, rows, TEAM)
        assert migrate.seal_state(conn, s["a"]) is not None
        assert tracker.get(conn, s["a"])["state"] == "done"
    conn.close()


def test_cli_seal_undo_refuse_import_target_db(tmp_path):
    db = str(tmp_path / "t.db")
    conn = tracker.connect(db)
    s = _world(conn)
    _rows, plan = _plan(tmp_path, s)
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('issue', ?, ?, 'sha', ?)",
                 (s["a"], s["a"], tracker._now()))
    conn.commit()
    before = _snapshot(conn, s)
    conn.close()
    env = dict(os.environ, WATCHDOG_TRACKER_DB=db)
    run = [sys.executable, os.path.join(WD, "bin", "migrate")]
    for args in (["seal", "--plan", plan, "--team-url", TEAM], ["undo", "--plan", plan]):
        p = subprocess.run(run + args, capture_output=True, text=True, env=env, timeout=60)
        assert p.returncode == 1, (args, p.stdout, p.stderr)
        assert "개인 콘솔" in p.stderr and "아무것도 바꾸지 않았다" in p.stderr, p.stderr
        assert "Traceback" not in p.stderr
    conn = tracker.connect(db)
    _untouched(conn, s, before)
    conn.close()


# ── 화면 ──────────────────────────────────────────────────────────────────

def build_capture_db(path):
    """눈 확인용 DB 한 장 → (안내 행 번호, 팀 쪽 「옮기지 않음」 부모를 가진 번호).

    개인 쪽: 옮긴 이슈 하나를 seal 한다. 팀 쪽 흉내: 같은 DB 에 부모 번호가 없는 이슈를 「넣은 이슈」로
    대응표(kind='issue')에 적는다 — 팀 콘솔에서 부모가 옮겨 오지 않은 모양이다. 두 화면을 한 콘솔에서 본다."""
    conn = tracker.connect(path)
    try:
        s = _world(conn)
        migrate.seal(conn, [{"id": s["a"], "proposal": "move"}], TEAM)
        kid = tracker.create(conn, "부모가 개인 콘솔에 남은 일", size="M")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (kid + 500, kid))
        migrate.ensure_map(conn)
        conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('issue', ?, ?, '', ?)",
                     (kid, kid, tracker._now()))
        conn.commit()
        return s["a"], kid
    finally:
        conn.close()


def test_issue_page_shows_team_link_on_top():
    conn = tracker.connect()
    s = _world(conn)
    migrate.seal(conn, [{"id": s["a"], "proposal": "move"}], TEAM)
    conn.close()
    code, html = issues.render_issue_detail("tok", s["a"])
    assert code == 200
    url = f"{TEAM}/issues/{s['a']}"
    i = html.index(f'href="{url}"')
    head = html.index('class="card id-head"')      # 요소로 찾는다 — 실린 CSS 에도 `.id-head` 글자가 있다(web/repopick.css)
    assert html.index('class="card moved-note"') < head    # 머리 카드보다 위
    assert i < head
    assert "팀 콘솔로 옮김" in html
    # 남길 이슈 화면에는 없다
    code, html = issues.render_issue_detail("tok", s["b"])
    assert "moved-note" not in html


def test_issue_page_unmoved_parent_is_text():
    """팀 콘솔: 넣은 이슈의 부모 번호가 이 DB 에 없으면 링크 대신 「개인 콘솔 #N(옮기지 않음)」."""
    conn = tracker.connect()
    kid = tracker.create(conn, "넣은 이슈", size="M")
    other = tracker.create(conn, "부모가 지워진 이슈", size="M")
    conn.execute("UPDATE issue SET parent_id=? WHERE id IN (?, ?)", (kid + 500, kid, other))
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('issue', ?, ?, '', '2026-10-21')",
                 (kid, kid))
    conn.commit()
    conn.close()
    code, html = issues.render_issue_detail("tok", kid)
    assert code == 200
    assert f"개인 콘솔 #{kid + 500}(옮기지 않음)" in html
    assert f'/issues/{kid + 500}"' not in html
    # 넣은 이슈가 아니면(옮기기와 무관) 그 글을 지어내지 않는다
    code, html = issues.render_issue_detail("tok", other)
    assert "옮기지 않음" not in html


def test_issue_page_without_map_is_unchanged():
    """개인 모드 — 옮기기를 한 번도 안 한 DB(대응표 없음)는 두 줄 다 없다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "평범한 이슈", size="M")
    conn.close()
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200 and "moved-note" not in html and "옮기지 않음" not in html


def test_projects_page_lists_moved_with_closed():
    """「팀 콘솔로 옮김」 프로젝트는 진행 목록이 아니라 종결 접기에 선다. 편집 폼은 그 상태에서만 그 값을 보인다."""
    conn = tracker.connect()
    s = _world(conn)
    migrate.seal(conn, [{"id": s["a"], "proposal": "move"}], TEAM)
    moved, hub = tracker.project_get(conn, s["pid"]), tracker.project_get(conn, s["hub"])
    conn.close()
    html = projects.render_projects_page("tok")
    if isinstance(html, tuple):
        html = html[1]
    head, _, closed = html.partition("종결 1건")
    assert "KB 차세대" in closed and "KB 차세대" not in head and "관제소" in head
    assert "팀 콘솔로 옮김" in projects._edit_fields(moved, "moved")
    assert "팀 콘솔로 옮김" not in projects._edit_fields(hub, "active")


def test_capture_db_builds(tmp_path):
    a, kid = build_capture_db(str(tmp_path / "cap.db"))
    conn = tracker.connect(str(tmp_path / "cap.db"))
    assert migrate.sealed_link(conn, a) == f"{TEAM}/issues/{a}"
    assert migrate.unmoved_parent(conn, tracker.get(conn, kid)) == kid + 500
    conn.close()
