"""이슈 #30 — 계보(parent_id)·후속 등록·목록 접기·자동 이어발사.

DB 격리는 conftest 의 autouse fixture(_isolate_tracker_db)가 한다. 발사 경로
테스트는 dispatch.run_claude 와 dispatch.agents 를 반드시 patch 한다 — 안 하면
테스트가 실제 ssh 를 친다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402


def _mk(conn, title, parent_id=None, **kw):
    iid = tracker.create(conn, title, parent_id=parent_id, size=kw.pop("size", "M"), **kw)
    assert iid is not None
    return iid


def _chain3(conn):
    a = _mk(conn, "시작점")
    b = _mk(conn, "후속1", parent_id=a)
    c = _mk(conn, "후속2", parent_id=b)
    return a, b, c


# ---------------------------------------------------------------- tracker

def test_migration_adds_columns_to_old_db():
    """parent_id·발사 옵션 컬럼이 없는 옛 DB 도 connect 한 번으로 채워진다
    (_MIGRATE_COLS 경로 — 무중단 추가)."""
    conn = tracker.connect()
    conn.execute("DROP INDEX idx_issue_parent")      # 옛 DB 에는 칸도 색인도 없다 — SQLite 는 색인이 걸린 칸을 지우지 못한다
    for tbl, col in (("issue", "parent_id"), ("issue_session", "auto_next"),
                     ("issue_session", "ctx_max"), ("issue_session", "model"),
                     ("issue_session", "effort"), ("issue_session", "skip_perms"),
                     # 커밋 카드의 GitHub 슬러그(이슈 #139 후속) — 이 항목은
                     # **표가 이미 있는 라이브 DB 에서만** 의미가 있어서, 여기
                     # 없으면 _MIGRATE_COLS 에서 통째로 떨어져도 스위트가 전부
                     # 초록이고(실측) 배포 뒤 라이브에서 INSERT 가 죽는다.
                     ("issue_commit", "gh_repo"),
                     # 권한 모드(이슈 #197) — launch_sched 는 이 항목으로
                     # _MIGRATE_COLS 에 처음 등장했다. 같은 논거(gh_repo).
                     ("issue_session", "perm_mode"),
                     ("launch_sched", "perm_mode")):
        conn.execute(f"ALTER TABLE {tbl} DROP COLUMN {col}")
    conn.commit()
    conn.close()
    conn = tracker.connect()
    issue_cols = {r["name"] for r in conn.execute("PRAGMA table_info(issue)")}
    sess_cols = {r["name"] for r in
                 conn.execute("PRAGMA table_info(issue_session)")}
    sched_cols = {r["name"] for r in
                  conn.execute("PRAGMA table_info(launch_sched)")}
    conn.close()
    assert "parent_id" in issue_cols
    assert {"auto_next", "ctx_max", "model", "effort", "skip_perms",
            "perm_mode"} <= sess_cols
    assert "perm_mode" in sched_cols
    conn = tracker.connect()
    commit_cols = {r["name"] for r in
                   conn.execute("PRAGMA table_info(issue_commit)")}
    conn.close()
    assert "gh_repo" in commit_cols


def test_chain_walk_up_and_down():
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    assert tracker.chain_root_id(conn, c) == a
    assert tracker.chain_root_id(conn, a) == a
    assert [r["id"] for r in tracker.chain_of(conn, b)] == [a, b, c]
    conn.close()


def test_chain_children_lookup_uses_index():
    """사슬 걷기의 자식 찾기는 이슈 표를 통째로 훑지 않는다(이슈 #20027) — 목록 한 장이 이 조회를 사슬 구성원마다 부른다."""
    conn = tracker.connect()
    try:
        plan = " ".join(r["detail"] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM issue_task WHERE parent_id=? ORDER BY id", (1,)))
    finally:
        conn.close()
    assert "idx_issue_parent" in plan and "SCAN" not in plan, plan


def test_chain_cycle_does_not_hang():
    """수동 조작으로 순환이 생겨도 걷기가 멈춘다 — 목록 전체가 죽으면 안 된다."""
    conn = tracker.connect()
    a = _mk(conn, "가")
    b = _mk(conn, "나", parent_id=a)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.commit()
    assert tracker.chain_root_id(conn, b) in (a, b)
    ids = [r["id"] for r in tracker.chain_of(conn, b)]
    assert set(ids) == {a, b}
    conn.close()


def test_delete_parent_unlinks_children():
    """부모 삭제 시 자식의 parent_id 를 NULL 로 풀어 고아 참조를 막는다."""
    conn = tracker.connect()
    a, b, _c = _chain3(conn)
    tracker.delete(conn, a)
    assert tracker.get(conn, b)["parent_id"] is None
    assert tracker.chain_root_id(conn, b) == b
    conn.close()


def test_create_rejects_non_int_parent():
    conn = tracker.connect()
    assert tracker.create(conn, "제목", parent_id="abc", size="M") is None
    conn.close()


def test_chain_rep_uses_latest_open_issue():
    """시작점 done + 후속 open 사슬의 대표 상태는 말단 미완 이슈의 상태다 —
    시작점 상태로 접으면 '완료처럼 보이는 진행 중 작업'이 된다(이슈 #30)."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    tracker.update(conn, a, state="done")
    tracker.update(conn, c, state="doing")
    rep, n = tracker.chain_rep(tracker.chain_of(conn, a))
    assert (rep, n) == ("doing", 2)
    for iid in (b, c):
        tracker.update(conn, iid, state="done")
    rep, _n = tracker.chain_rep(tracker.chain_of(conn, a))
    assert rep == "done"
    conn.close()


def test_collapse_hides_children_and_sorts_by_rep_state():
    """접힌 사슬은 사슬당 1행 — 미완 1건이면 말단 미완(스펙 A), 미완 여럿이면
    **첫 미완**(최소 id — 이슈 #115 I6: '지금 무슨 판인가')이 표시 행이다.
    여기는 미완 2건이라 후속1 이 선다."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    done_alone = _mk(conn, "혼자 완료")
    tracker.update(conn, done_alone, state="done")
    tracker.update(conn, a, state="done")          # 시작점 done, 후속 2건 open
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    ids = [r["id"] for r in rows]
    assert a not in ids and c not in ids           # 시작점·뒷 판은 숨는다
    assert b in ids and done_alone in ids          # 첫 미완이 표시 행
    disp = next(r for r in rows if r["id"] == b)
    assert disp["_chain_n"] == 2
    assert disp["_rep_state"] == "open"
    # 진행 중 사슬(대표 open)은 순수 완료 이슈보다 앞이다
    assert ids.index(b) < ids.index(done_alone)
    conn.close()


def test_collapse_shows_last_open_member():
    """root done + 미완 1건 사슬은 접힌 행이 말단 미완 이슈다(스펙 A —
    미완 여럿의 첫 미완 표시(I6)와 구분되는 종전 계약)."""
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "후속1", parent_id=a)
    c = _mk(conn, "후속2", parent_id=b)
    tracker.update(conn, a, state="done")
    tracker.update(conn, b, state="done")
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == c and r["title"] == "후속2"
    assert (r["_root_id"], r["_root_title"]) == (a, "부모")
    assert r["_open_n"] == 1 and r["_chain_n"] == 2
    assert r["_rep_state"] == r["state"] == "open"
    conn.close()


def test_collapse_all_done_chain_shows_root():
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "후속", parent_id=a)
    for i in (a, b):
        tracker.update(conn, i, state="done")
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert rows[0]["id"] == a and "_root_id" not in rows[0].keys()
    conn.close()


def test_collapse_root_open_children_done_shows_root():
    """root 만 미완 + 자식 전부 done — 표시 행은 root 다(유일한 미완이라
    '말단 미완'이 root 와 같다). `_root_id` 는 안 붙고(표시 행 = root), 사슬
    표식은 후속 수로 남는다. 이 케이스에서 자식 제목이 목록에 다시 나오면
    접기가 반만 듣는 것이다."""
    conn = tracker.connect()
    a = _mk(conn, "부모미완")
    b = _mk(conn, "후속완료", parent_id=a)
    c = _mk(conn, "후속완료2", parent_id=b)
    for i in (b, c):
        tracker.update(conn, i, state="done")
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == a and "_root_id" not in r.keys()
    assert r["_open_n"] == 1 and r["_chain_n"] == 2
    assert r["_rep_state"] == "open"
    conn.close()
    html = issues.issue_rows(rows, "tok", "/issues", reorder=True)
    assert "후속완료" not in html                    # 완료 자식은 접힌다
    assert "후속 2" in html                          # 사슬 크기는 보인다
    assert f'data-rid="{a}"' in html                 # 드래그 = root(= 표시 행)


def test_collapse_sorts_by_root_rank():
    """표시 행이 자식이어도 순서는 root rank — reorder(root rank 저장)와 일치."""
    conn = tracker.connect()
    a = _mk(conn, "사슬부모")
    b = _mk(conn, "사슬후속", parent_id=a)
    tracker.update(conn, a, state="done")
    solo = _mk(conn, "단독")
    conn.execute("UPDATE issue SET rank=1 WHERE id=?", (a,))
    conn.execute("UPDATE issue SET rank=2 WHERE id=?", (solo,))
    conn.commit()
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    assert [r["id"] for r in rows] == [b, solo]   # 자식이 root rank=1 자리로
    conn.close()


def test_issue_rows_rep_row_render():
    """대표(자식) 행: 굵은 제목=부모(메인), `└` 줄=자식 링크, 원탭은 자식
    대상. 미완 2건이라 표시 행은 첫 미완(후속, 이슈 #115 I6)이다(트리 표현
    이후 — 옛 '↳ 부모' 브레드크럼은 `└` 줄로 대체)."""
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "후속", parent_id=a)
    c = _mk(conn, "후속2", parent_id=b)
    tracker.update(conn, a, state="done")
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    conn.close()
    html = issues.issue_rows(rows, "tok", "/issues", reorder=True)
    assert f'<div class="row-name"><a href="/issues/{a}" data-wd-name>' in html  # 메인
    assert f'<div class="row-tree">└ <a href="/issues/{b}" data-wd-name>' in html  # 현재 판
    assert f'action="/issues/{b}/state"' in html    # 원탭 대상 = 자식(복원)
    assert f'data-rid="{a}"' in html                # 드래그는 root rank
    assert "외 1건 미완" in html                    # open 2건 중 표시 밖 1건


# ---------------------------------------------------------------- 폼 경로

def test_followup_form_inherits_and_closes_parent():
    conn = tracker.connect()
    a = _mk(conn, "원 이슈", tags="관제소,급함")
    pid = tracker.project_create(conn, "proj", "프로젝트")
    tracker.set_issue_projects(conn, a, [pid])
    conn.close()
    code, _body, loc = issues.handle_followup(
        a, {"title": ["잔여 작업"], "close_parent": ["1"], "token": ["t"]})
    conn = tracker.connect()
    new_id = int(loc.rsplit("/", 1)[1])
    row = tracker.get(conn, new_id)
    assert (code, loc) == (200, f"/issues/{new_id}")
    assert row["parent_id"] == a and row["tags"] == "관제소,급함"
    assert [p["id"] for p in tracker.projects_of_issue(conn, new_id)] == [pid]
    parent = tracker.get(conn, a)
    assert parent["state"] == "done"               # 후속 등록 = 인계
    assert any("[인계]" in e["text"] for e in tracker.logs(conn, a))
    conn.close()


def test_followup_form_checkbox_off_keeps_parent_open():
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    conn.close()
    _code, _body, loc = issues.handle_followup(
        a, {"title": ["잔여"], "token": ["t"]})    # close_parent 없음 = 해제
    conn = tracker.connect()
    assert tracker.get(conn, a)["state"] == "open"
    assert loc
    conn.close()


def test_followup_form_blank_title_makes_nothing():
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    conn.close()
    code, body, loc = issues.handle_followup(a, {"title": ["  "], "token": ["t"]})
    assert loc == "" and "후속 제목이 비어 있다" in body
    conn = tracker.connect()
    assert len(tracker.list_issues(conn)) == 1
    conn.close()


def test_detail_renders_lineage_card_with_current_marked():
    conn = tracker.connect()
    a, b, _c = _chain3(conn)
    conn.close()
    _code, html = issues.render_issue_detail("TOK", b)
    assert "계보" in html
    assert f'href="/issues/{a}"' in html           # 시작점으로 가는 링크
    assert "후속 등록" in html                      # 등록 폼 동반
    # 현재 이슈는 링크가 아니라 강조 표기다
    assert f'<a href="/issues/{b}">#{b} 후속1</a>' not in html


def test_list_collapses_by_default_and_expands_on_toggle():
    """접힘 기본 보기: 미완 3건 사슬은 표시 행 = 첫 미완(이슈 #115 I6 —
    '지금 무슨 판인가'). 뒷 구성원은 숨고 시작점이 표시 행 자신이다."""
    conn = tracker.connect()
    a, _b, _c = _chain3(conn)
    conn.close()
    html = issues.render_issues_page("TOK")
    assert "후속1" not in html and "후속2" not in html  # 뒷 판은 숨는다
    assert "시작점" in html and "외 2건 미완" in html   # 첫 미완 + 미완 알약
    assert "expand=1" in html                       # 펼치기 토글
    expanded = issues.render_issues_page("TOK", expand=True)
    assert "후속1" in expanded and "후속2" in expanded


def test_launch_card_has_ctx_option_and_no_auto_next():
    """「자동 이어발사」 칸은 없다 — 넘기는 세 길이 그 값을 안 보니 더 하는 일이 없다(이슈 #1481)."""
    conn = tracker.connect()
    iid = _mk(conn, "제목")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", iid)
    assert 'name="ctx_max"' in html and 'name="auto_next"' not in html
    assert f'<option value="{issues.CTX_DEFAULT}" selected>' in html


def test_parse_ctx_falls_back_to_default():
    assert issues.parse_ctx("50") == 50
    assert issues.parse_ctx("55") == 55                     # 받는 값은 보기가 아니라 폭이다(이슈 #20252)
    assert issues.parse_ctx("95") == issues.CTX_DEFAULT
    assert issues.parse_ctx("") == issues.CTX_DEFAULT
    assert issues.parse_ctx(None) == issues.CTX_DEFAULT


def test_launch_records_options_and_appends_budget(monkeypatch):
    conn = tracker.connect()
    iid = _mk(conn, "제목")
    conn.close()
    captured = {}

    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured["prompt"] = prompt
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")

    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    issues.handle_session_launch(
        iid, {"token": ["t"], "auto_next": ["1"], "ctx_max": ["50"],
              "model": ["sonnet"]})
    assert "사용량이 50% 를" in captured["prompt"]
    assert "자동으로 뜬다" in captured["prompt"]
    assert "사람 몫" not in captured["prompt"]
    assert f"issue-followup {iid} " in captured["prompt"]
    conn = tracker.connect()
    sess = tracker.sessions_for(conn, iid)[0]
    conn.close()
    # 폼이 auto_next=1 을 보내도(옛 화면·스크립트) 칸이 없으니 0 으로 박힌다(이슈 #1481).
    assert (sess["auto_next"], sess["ctx_max"], sess["model"]) == (0, 50, "sonnet")


# ---------------------------------------------------------------- handoff API

def test_handoff_api_launches_even_without_launch_row(monkeypatch):
    """부모에 발사 기록이 없어도(붙인 세션뿐이어도) 후속은 곧바로 뜬다(이슈 #1481)."""
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, *a, **kw: seen.append(nid) or "launched · x")
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "본문 상세")
    assert code == 200 and text.startswith("followup #")
    assert "launched · x" in text and len(seen) == 1
    conn = tracker.connect()
    new_id = int(text.split("#")[1].split(" ")[0])
    row = tracker.get(conn, new_id)
    assert row["parent_id"] == a and row["body"] == "본문 상세"
    # close 는 issue-close 의 몫 — handoff 는 부모를 닫지 않는다
    assert tracker.get(conn, a)["state"] == "open"
    conn.close()


def test_handoff_api_auto_launches_with_inherited_options(monkeypatch):
    captured = {}

    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured.update(prompt=prompt, model=model, seq=seq, effort=effort,
                        skip_perms=skip_perms)
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")

    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    tracker.add_session(conn, a, "subexec-i1x1-x", bg_id="deadbee1",
                        auto_next=1, ctx_max=60, model="sonnet",
                        effort="high", skip_perms=1)
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "")
    assert code == 200 and "launched · 0a1b2c34 (자동 이어발사)" in text
    assert "사용량이 60% 를" in captured["prompt"]
    assert captured["model"] == "sonnet"
    # effort·skip_perms(이슈 #45)도 승계 — 사슬 중간에 위험 플래그가 조용히
    # 꺼지면 후속 회차만 권한 프롬프트에 걸려 고착된다(결정 근거는 _auto_launch)
    assert captured["effort"] == "high"
    assert captured["skip_perms"] is True
    conn = tracker.connect()
    new_id = int(text.split("#")[1].split(" ")[0])
    sess = tracker.sessions_for(conn, new_id)[0]
    conn.close()
    # 옵션이 사슬을 타고 내려간다 — 다음 후속도 같은 계약으로 이어진다
    assert (sess["auto_next"], sess["ctx_max"], sess["model"]) == (1, 60, "sonnet")
    assert (sess["effort"], sess["skip_perms"]) == ("high", 1)
    assert sess["bg_id"] == "0a1b2c34"


def test_handoff_api_auto_launch_inherits_notify(monkeypatch):
    """폰 알림 opt-in(스펙 2026-08-17 D)도 skip_perms 와 같은 논거로 승계된다 —
    사슬 중간에 조용히 꺼지면 완주해도 알림이 안 온다."""
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: ("subexec-x", 0,
                                          "backgrounded · 0a1b2c34 · x"))
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    tracker.add_session(conn, a, "subexec-i1x1-x", bg_id="deadbee1",
                        auto_next=1, notify=1)
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "")
    assert code == 200 and "launched" in text
    conn = tracker.connect()
    new_id = int(text.split("#")[1].split(" ")[0])
    sess = tracker.sessions_for(conn, new_id)[0]
    conn.close()
    assert sess["notify"] == 1


def test_handoff_api_old_session_rows_launch_without_new_flags(monkeypatch):
    """옛 발사 행(effort=''·skip_perms=0 마이그레이션 기본값) 승계 — 플래그
    없이 발사된다(빈 값이 ValueError 로 새면 자동 이어발사가 통째로 죽는다)."""
    captured = {}

    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False, perm_mode=None, issue_id=None):
        captured.update(effort=effort, skip_perms=skip_perms)
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")

    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    tracker.add_session(conn, a, "subexec-i1x1-x", bg_id="deadbee1",
                        auto_next=1, ctx_max=60, model="sonnet")
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "")
    assert code == 200 and "launched" in text
    assert captured["effort"] is None
    assert captured["skip_perms"] is False


def test_handoff_api_launch_failure_still_registers(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("ssh 실패")

    monkeypatch.setattr(issues.dispatch, "run_claude", boom)
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    tracker.add_session(conn, a, "x", bg_id="deadbee1", auto_next=1)
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "")
    assert code == 200                              # 등록은 성공 — 40x 면 재등록을 부른다
    assert text.startswith("followup #") and "launch-failed" in text


def test_handoff_api_launch_flag_zero_disables_auto(monkeypatch):
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("발사하면 안 된다")))
    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    tracker.add_session(conn, a, "x", bg_id="deadbee1", auto_next=1)
    conn.close()
    code, text = issues.handle_handoff_api(a, "잔여", "", launch="0")
    assert code == 200 and "launched" not in text


def test_handoff_api_backstop_stops_runaway_chain(monkeypatch):
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            AssertionError("백스톱을 넘어 발사했다")))
    conn = tracker.connect()
    prev = _mk(conn, "0단")
    for i in range(1, issues.MAX_AUTO_CHAIN - 1):
        prev = _mk(conn, f"{i}단", parent_id=prev)
    tracker.add_session(conn, prev, "x", bg_id="deadbee1", auto_next=1)
    conn.close()
    code, text = issues.handle_handoff_api(prev, "폭주분", "")
    assert code == 200 and "launch-skipped" in text


def test_handoff_api_blank_title_and_missing_issue():
    code, text = issues.handle_handoff_api(1, "  ", "")
    assert code == 400 and "만들지 않았다" in text
    code, _text = issues.handle_handoff_api(99999, "제목", "")
    assert code == 404


def test_followup_form_post_create_failure_reports_created(monkeypatch):
    """create commit 이후 실패는 '아무것도 안 바뀌었다'로 접지 않는다(독립
    리뷰 I1) — 그 말을 믿은 재시도가 중복 후속을 만든다."""
    import sqlite3

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    pid = tracker.project_create(conn, "proj", "프로젝트")
    tracker.set_issue_projects(conn, a, [pid])
    conn.close()
    # 프로젝트 연결은 이제 만들기 안에서 한다(이슈 #2294 판 C 3.6) — 등록 뒤 첫 단계인 로그 쓰기를 깨뜨린다
    monkeypatch.setattr(issues.tracker, "add_log", boom)
    _code, body, loc = issues.handle_followup(
        a, {"title": ["잔여"], "close_parent": ["1"], "token": ["t"]})
    assert loc == ""
    assert "등록됐다" in body and "재등록하지 말고" in body
    assert "아무것도 바뀌지 않았다" not in body
    conn = tracker.connect()
    assert len(tracker.list_issues(conn)) == 2      # 후속은 실제로 존재한다
    conn.close()


def test_handoff_api_post_create_failure_reports_created(monkeypatch):
    import sqlite3

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    conn = tracker.connect()
    a = _mk(conn, "원 이슈")
    pid = tracker.project_create(conn, "proj", "프로젝트")
    tracker.set_issue_projects(conn, a, [pid])
    conn.close()
    # 프로젝트 연결은 이제 만들기 안에서 한다(이슈 #2294 판 C 3.6) — 등록 뒤 첫 단계인 로그 쓰기를 깨뜨린다
    monkeypatch.setattr(issues.tracker, "add_log", boom)
    code, text = issues.handle_handoff_api(a, "잔여", "")
    assert code == 200                               # 500 은 '등록 실패'로 읽힌다
    assert text.startswith("followup #") and "warn:" in text


def test_collapsed_rep_row_toggle_targets_display_issue():
    """접힌 행은 표시 이슈(말단 미완) 자신이 원탭 대상이다(스펙 A) — 시작점
    자신의 버튼은 접힌 목록에 안 나온다(시작점 자체가 그 자리에 없어서다,
    옛 원탭 가드(독립 리뷰 M2)는 표시 행이 root 고정이던 시절 방어라 폐기)."""
    conn = tracker.connect()
    a = _mk(conn, "시작점")
    b = _mk(conn, "후속1", parent_id=a)
    tracker.update(conn, a, state="done")            # root done, 말단 open
    conn.close()
    html = issues.render_issues_page("TOK")
    assert f'action="/issues/{a}/state"' not in html
    assert f'action="/issues/{b}/state"' in html      # 표시 행(말단) 자신의 버튼
    # 펼치면 각자 자기 버튼 — 완료 행은 「닫힘 · 일 아직」 거르기에 선다(후속이 열림, 이슈 #20270)(기본 목록은 「완료」 줄 하나, 이슈 #2344 판단 35)
    expanded = issues.render_issues_page("TOK", expand=True, state="pend")
    assert f'action="/issues/{a}/state"' in expanded


# ---------------------------------------------------------------- 라우팅

def test_parse_issue_path_accepts_new_actions():
    assert console.parse_issue_path("/issues/3/followup") == (3, "followup")
    assert console.parse_issue_path("/issues/3/handoff") == (3, "handoff")
    assert console.is_handoff_call("/issues/3/handoff")
    assert not console.is_handoff_call("/issues/3/close")


# ---------------------------------------------- 후속 열림 표식(완료 라벨 유지)

def test_open_chain_members_excludes_self_and_done():
    """완료 이슈 곁 '후속 열림' 표식의 근거 — 자신·완료 구성원은 빼고
    미완 구성원만 남는다. 전부 완료면 빈 목록(표식 없음)."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    tracker.update(conn, a, state="done")
    tracker.update(conn, b, state="done")
    ids = [r["id"] for r in tracker.open_chain_members(conn, a)]
    assert ids == [c]
    tracker.update(conn, c, state="done")
    assert tracker.open_chain_members(conn, a) == []
    conn.close()


def test_expanded_done_row_shows_open_chain_pill():
    """펼친 보기의 완료 행엔 '후속 열림 #N' 경고 알약 — 접힌 기본 보기는
    대표 상태(열림)가 이미 말하므로 알약이 없다."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    tracker.update(conn, a, state="done")
    conn.close()
    # 완료 행은 「닫힘 · 일 아직」 거르기에 선다(후속이 열림, 이슈 #20270)(기본 목록은 「완료」 줄 하나, 이슈 #2344 판단 35)
    expanded = issues.render_issues_page("TOK", expand=True, state="pend")
    assert f"후속 열림 #{b} #{c}" in expanded
    collapsed = issues.render_issues_page("TOK")
    assert "후속 열림" not in collapsed


def test_expanded_all_done_chain_has_no_open_pill():
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    for i in (a, b, c):
        tracker.update(conn, i, state="done")
    conn.close()
    html = issues.render_issues_page("TOK", expand=True, state="done")   # 완료 행은 「완료」 거르기에 선다
    assert f'href="/issues/{a}"' in html and "후속 열림" not in html


def test_detail_done_issue_shows_open_chain_pill_in_head():
    """상세 머리: 완료 이슈인데 사슬에 미완이 남았으면 경고 알약.
    미완 이슈 자신의 상세엔 붙지 않는다."""
    conn = tracker.connect()
    a, b, _c = _chain3(conn)
    tracker.update(conn, a, state="done")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", a)
    assert "후속 열림" in html
    _code, html_b = issues.render_issue_detail("TOK", b)
    assert "후속 열림" not in html_b


# ------------------------------------------ 상태 필터는 구성원 단위 노출

def test_done_filter_shows_members_not_collapsed_root():
    """완료 필터에 접힌 시작점이 '열림' 대표 상태로 섞이면 역방향 혼란 —
    상태 필터는 매칭 단위(구성원) 그대로 노출하고, 완료 행엔 후속 열림
    알약이 붙는다."""
    conn = tracker.connect()
    a, b, c = _chain3(conn)
    tracker.update(conn, a, state="done")
    conn.close()
    html = issues.render_issues_page("TOK", state="pend")
    assert "시작점" in html                        # done 구성원 자신이 나온다
    assert "후속1" not in html and "후속2" not in html
    assert f"후속 열림 #{b} #{c}" in html
    assert "후속 2" not in html                    # 접힘 뱃지(시작점 행) 없음


def test_open_filter_shows_open_members_individually():
    conn = tracker.connect()
    _a, b, _c = _chain3(conn)
    tracker.update(conn, b, state="done")
    conn.close()
    html = issues.render_issues_page("TOK", state="open")
    assert "시작점" in html and "후속2" in html    # open 구성원 각자
    assert "후속1" not in html                     # done 은 안 나온다
    assert "후속 열림" not in html                 # 미완 행엔 알약 없음


def test_expand_chip_hidden_under_state_filter():
    """상태 필터 화면은 안 접으므로 '후속 펼치기' 칩이 무동작 — 안 낸다."""
    conn = tracker.connect()
    _chain3(conn)
    conn.close()
    assert "후속 펼치기" not in issues.render_issues_page("TOK", state="done")
    assert "후속 펼치기" in issues.render_issues_page("TOK")
