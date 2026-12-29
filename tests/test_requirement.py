"""요건 줄 1단계(이슈 #1556) — 요건 칸과 생성 시 승계.

요건 하나가 이슈 여러 건을 묶는다. 승계 자리는 `tracker.create` 하나다(부모를 받는 세 길이 모두 거기를 지난다).
부모 변경·병합·삭제·옮기기가 그 칸을 어떻게 다루는지 잰다."""
import pytest

import issue_file
import issue_report
import issues
import migrate
import people
import project_file
import requirement
import tracker


def test_columns_and_index_exist(conn):
    cols = {r["name"]: r for r in conn.execute("PRAGMA table_info(issue)")}
    assert cols["is_req"]["notnull"] == 1 and cols["is_req"]["dflt_value"] == "0"
    assert cols["req_id"]["notnull"] == 0
    assert cols["recipient"]["dflt_value"] == "''" and cols["mail_thread"]["dflt_value"] == "''"
    idx = [r["name"] for r in conn.execute("PRAGMA index_list(issue)")]
    assert "idx_issue_req" in idx


def test_old_db_gets_columns_by_alter(tmp_path):
    """옛 DB(칸 없음)를 열면 ALTER 로 칸과 인덱스가 선다 — 배포 규칙은 칸 더하기뿐이다."""
    import sqlite3
    path = str(tmp_path / "old.db")
    c = tracker.connect(path)
    c.close()
    raw = sqlite3.connect(path)
    raw.execute("DROP INDEX idx_issue_req")
    raw.execute("DROP VIEW issue_task")
    for col in ("is_req", "req_id", "recipient", "mail_thread"):
        raw.execute(f"ALTER TABLE issue DROP COLUMN {col}")
    raw.commit()
    raw.close()
    c = tracker.connect(path)
    try:
        have = {r["name"] for r in c.execute("PRAGMA table_info(issue)")}
        assert {"is_req", "req_id", "recipient", "mail_thread"} <= have
        assert "idx_issue_req" in [r["name"] for r in c.execute("PRAGMA index_list(issue)")]
    finally:
        c.close()


def test_create_requirement_defaults(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1, recipient="박상도", mail_thread="t1")
    row = tracker.get(conn, r)
    assert row["is_req"] == 1 and row["req_id"] is None
    assert row["recipient"] == "박상도" and row["mail_thread"] == "t1"
    n = tracker.get(conn, tracker.create(conn, "보통", size="S"))
    assert n["is_req"] == 0 and n["req_id"] is None and n["recipient"] == "" and n["mail_thread"] == ""


def test_child_of_requirement_inherits(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    assert tracker.get(conn, c)["req_id"] == r


def test_grandchild_inherits_same_requirement(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    g = tracker.create(conn, "손자", size="S", parent_id=c)
    assert tracker.get(conn, g)["req_id"] == r


def test_inherit_off_keeps_empty(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r, inherit_req=False)
    assert tracker.get(conn, c)["req_id"] is None


def test_explicit_req_id_wins_over_parent(conn):
    r1 = tracker.create(conn, "요건1", size="M", is_req=1)
    r2 = tracker.create(conn, "요건2", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r1, req_id=r2)
    assert tracker.get(conn, c)["req_id"] == r2


def test_child_of_plain_issue_stays_empty(conn):
    p = tracker.create(conn, "보통", size="S")
    c = tracker.create(conn, "자식", size="S", parent_id=p)
    assert tracker.get(conn, c)["req_id"] is None


def test_delete_requirement_clears_children(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    tracker.delete(conn, r)
    assert tracker.get(conn, c)["req_id"] is None


def test_set_parent_inherits_when_empty(conn):
    """부모를 달린 이슈로 바꾸면 빈 req_id 를 채우고, 이미 찬 값은 그대로 둔다."""
    r1 = tracker.create(conn, "요건1", size="M", is_req=1)
    r2 = tracker.create(conn, "요건2", size="M", is_req=1)
    in1 = tracker.create(conn, "요건1 자식", size="S", parent_id=r1)
    loose = tracker.create(conn, "떠돌이", size="S")
    assert tracker.set_parent(conn, loose, in1) is None
    assert tracker.get(conn, loose)["req_id"] == r1          # 빈 칸이 채워졌다
    # 이미 찬 값은 두고 그대로 — 다른 요건에 달린 부모로 옮겨도 덮지 않는다
    in2 = tracker.create(conn, "요건2 자식", size="S", parent_id=r2)
    assert tracker.set_parent(conn, loose, in2) is None
    assert tracker.get(conn, loose)["req_id"] == r1
    # 요건 자신을 부모로 지정해도 같은 규칙(빈 칸 → 요건 번호)
    other = tracker.create(conn, "또 하나", size="S")
    assert tracker.set_parent(conn, other, r2) is None
    assert tracker.get(conn, other)["req_id"] == r2


def test_set_parent_to_plain_or_none_leaves_req_id(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    plain = tracker.create(conn, "보통", size="S")
    assert tracker.set_parent(conn, c, plain) is None
    assert tracker.get(conn, c)["req_id"] == r
    assert tracker.set_parent(conn, c, None) is None
    assert tracker.get(conn, c)["req_id"] == r


def test_set_parent_does_not_attach_a_requirement_row(conn):
    r1 = tracker.create(conn, "요건1", size="M", is_req=1)
    r2 = tracker.create(conn, "요건2", size="M", is_req=1)
    assert tracker.set_parent(conn, r2, r1) is None
    assert tracker.get(conn, r2)["req_id"] is None


def test_merge_same_requirement_inherits(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    a = tracker.create(conn, "a", size="S", parent_id=r)
    b = tracker.create(conn, "b", size="S", parent_id=r)
    new_id, err = tracker.merge_register(conn, [a, b], "합침", "")
    assert err is None
    assert tracker.get(conn, new_id)["req_id"] == r


def test_merge_mixed_requirements_stays_empty(conn):
    r1 = tracker.create(conn, "요건1", size="M", is_req=1)
    r2 = tracker.create(conn, "요건2", size="M", is_req=1)
    a = tracker.create(conn, "a", size="S", parent_id=r1)
    b = tracker.create(conn, "b", size="S", parent_id=r2)
    new_id, err = tracker.merge_register(conn, [a, b], "합침", "")
    assert err is None
    assert tracker.get(conn, new_id)["req_id"] is None


def test_merge_refuses_requirement_source(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    a = tracker.create(conn, "a", size="S")
    new_id, err = tracker.merge_register(conn, [r, a], "합침", "")
    assert new_id is None and f"#{r}" in err and "요건" in err
    assert tracker.get(conn, r)["state"] != "done"


@pytest.fixture
def two_dbs(tmp_path):
    p = tracker.connect(str(tmp_path / "p.db"))
    t = tracker.connect(str(tmp_path / "t.db"))
    people.add(t, "alice", role="admin")
    dirs = migrate.Dirs(str(tmp_path / "reports"), str(tmp_path / "files"), str(tmp_path / "pfiles"))
    yield p, t, dirs, tmp_path
    p.close()
    t.close()


def test_migrate_clears_req_id(two_dbs, monkeypatch):
    """옮긴 이슈의 req_id 는 NULL — 번호가 콘솔마다 달라 남의 요건을 가리킨다. is_req 는 유지."""
    p, t, dirs, tmp = two_dbs
    monkeypatch.setattr(issue_report, "REPORTS_DIR", dirs.reports)
    monkeypatch.setattr(issue_file, "FILES_DIR", dirs.files)
    monkeypatch.setattr(project_file, "FILES_DIR", dirs.project_files)
    req = tracker.create(p, "요건", size="M", is_req=1)
    kid = tracker.create(p, "자식", size="S", parent_id=req)
    assert tracker.get(p, kid)["req_id"] == req
    rows = migrate.plan(p, identity=[], personal=[], customers=[])
    for r in rows:
        r["proposal"] = "move" if r["id"] in (req, kid) else "keep"
    plan = str(tmp / "plan.tsv")
    migrate.write_plan(rows, plan)
    bundle = str(tmp / "bundle")
    ro = migrate.connect_ro(str(tmp / "p.db"))
    try:
        migrate.export(ro, migrate.read_plan(plan), bundle, dirs=dirs)
    finally:
        ro.close()
    migrate.import_bundle(t, bundle, "alice", dirs=migrate.Dirs(
        str(tmp / "t-reports"), str(tmp / "t-files"), str(tmp / "t-pfiles")))
    moved_req, moved_kid = tracker.get(t, req), tracker.get(t, kid)
    assert moved_req["is_req"] == 1 and moved_req["req_id"] is None
    assert moved_kid["is_req"] == 0 and moved_kid["req_id"] is None


# ── 세션 승계와 --req (이슈 #1556 2단계) ──────────────────────────────────────────

def _launch(conn, iid, sid="abcd1234", bg=""):
    tracker.add_session(conn, iid, "t", claude_sid=sid + "-rest" if sid else "", bg_id=bg)


def _resolve(conn, sid="abcd1234", cli=True, parent_id=None, req_arg="", now=False):
    return requirement.resolve_new(conn, sid=sid, cli=cli, parent_id=parent_id, req_arg=req_arg, now=now)


def test_bound_session_attaches_to_requirement(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r)
    assert _resolve(conn)[0] == r


def test_bound_session_of_attached_issue(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    _launch(conn, c)
    assert _resolve(conn)[0] == r


def test_bound_session_of_plain_issue_attaches_to_nothing(conn):
    i = tracker.create(conn, "보통", size="S")
    _launch(conn, i)
    assert _resolve(conn) == (None, True, "")


def test_launch_row_matched_by_bg_id(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r, sid="", bg="abcd1234")
    assert requirement.session_issue(conn, "abcd1234") == r


def test_attach_row_is_not_binding(conn):
    """origin='attach' 행만 있으면 묶이지 않은 세션이다 — 손으로 붙인 세션은 그 이슈의 일을 하는 세션이 아니다."""
    r = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.attach_session(conn, r, "abcd1234", {"sid": "abcd1234-rest"})
    assert requirement.session_issue(conn, "abcd1234") is None
    assert "--req" in _resolve(conn)[2]


def _relay(conn, iid, bg):
    """이어달리기 세대 — 원장 등재 + `inherit` 붙이기(`issues._relay_ledger`·`relay_inherit` 와 같은 두 줄)."""
    tracker.bg_launch_add(conn, bg, via="handoff-relay")
    tracker.attach_session(conn, iid, bg, {}, origin="inherit")


def test_relayed_generation_inherits_requirement(conn):
    """1세대는 발사 행, 2세대는 승계 행으로 묶인다 — 2세대가 「배치」로 분류돼 요건을 잃으면 안 된다(최종 리뷰 I-1)."""
    r = tracker.create(conn, "요건", size="M", is_req=1)
    kid = tracker.create(conn, "자식", size="S", parent_id=r)
    tracker.add_session(conn, kid, "t", claude_sid="aaaa1111-rest", bg_id="aaaa1111")
    tracker.bg_launch_add(conn, "aaaa1111", via="launch")
    assert _resolve(conn, sid="aaaa1111") == (r, True, "")
    _relay(conn, kid, "bbbb2222")
    assert _resolve(conn, sid="bbbb2222") == (r, True, "")
    _relay(conn, kid, "cccc3333")                      # 3세대도 같다
    assert _resolve(conn, sid="cccc3333") == (r, True, "")


def test_relayed_generation_matched_by_claude_sid(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.attach_session(conn, r, "bg-other", {"sid": "dddd4444-rest"}, origin="inherit")
    assert _resolve(conn, sid="dddd4444") == (r, True, "")


def test_relayed_generation_same_requirement_over_several_issues(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    a = tracker.create(conn, "가", size="S", parent_id=r)
    b = tracker.create(conn, "나", size="S", parent_id=r)
    _relay(conn, a, "bbbb2222")
    tracker.attach_session(conn, b, "bbbb2222", {}, origin="inherit")
    assert requirement.session_req(conn, "bbbb2222") == (True, r, ())
    assert _resolve(conn, sid="bbbb2222") == (r, True, "")


def test_relayed_generation_without_requirement_is_bound_plain(conn):
    """승계한 이슈가 모두 요건 없음이면 요건 없는 이슈에 묶인 발사 세션과 같다 — 거절하지 않는다(원장 밖이어도)."""
    a = tracker.create(conn, "보통 가", size="S")
    b = tracker.create(conn, "보통 나", size="S")
    tracker.attach_session(conn, a, "eeee5555", {}, origin="inherit")
    tracker.attach_session(conn, b, "eeee5555", {}, origin="inherit")
    assert "eeee5555" not in tracker.owned_bg_ids(conn)
    assert _resolve(conn, sid="eeee5555") == (None, True, "")


def test_relayed_generation_split_requirements_refused(conn):
    """승계 행들의 요건이 갈리면 배치로 보고 요건 없이 통과시키지 않는다 — 거절하고 `--req` 를 묻는다."""
    r1 = tracker.create(conn, "요건 하나", size="M", is_req=1)
    r2 = tracker.create(conn, "요건 둘", size="M", is_req=1)
    a = tracker.create(conn, "가", size="S", parent_id=r1)
    b = tracker.create(conn, "나", size="S", parent_id=r2)
    _relay(conn, a, "bbbb2222")
    tracker.attach_session(conn, b, "bbbb2222", {}, origin="inherit")
    assert "bbbb2222" in tracker.owned_bg_ids(conn)
    bound, req, split = requirement.session_req(conn, "bbbb2222")
    assert bound and req is None and sorted(split) == sorted([r1, r2])
    got = _resolve(conn, sid="bbbb2222")
    assert got[0] is None and "--req" in got[2] and f"#{r1}" in got[2] and f"#{r2}" in got[2]
    assert _resolve(conn, sid="bbbb2222", req_arg=str(r2)) == (r2, True, "")   # --req 를 주면 통과
    c = tracker.create(conn, "보통", size="S")                                  # 요건 하나 + 요건 없음도 갈린 것이다
    _relay(conn, a, "ffff6666")
    tracker.attach_session(conn, c, "ffff6666", {}, origin="inherit")
    assert "요건 없음" in _resolve(conn, sid="ffff6666")[2]


def test_launch_row_wins_over_inherit_rows(conn):
    """발사 행이 있으면 승계 행은 안 본다 — 승계 행의 요건이 갈려도 발사 이슈의 요건을 쓴다."""
    r1 = tracker.create(conn, "요건 하나", size="M", is_req=1)
    r2 = tracker.create(conn, "요건 둘", size="M", is_req=1)
    tracker.attach_session(conn, r2, "abcd1234", {}, origin="inherit")
    _launch(conn, r1, sid="", bg="abcd1234")
    assert _resolve(conn) == (r1, True, "")


def test_commit_row_is_not_binding(conn):
    """커밋 메시지로 우연히 붙은 세션(`commit`)도 그 이슈의 일을 하는 세션이 아니다."""
    r = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.attach_session(conn, r, "abcd1234", {"sid": "abcd1234-rest"}, origin="commit")
    assert requirement.session_issue(conn, "abcd1234") is None
    assert requirement.session_req(conn, "abcd1234") == (False, None, ())
    assert "--req" in _resolve(conn)[2]


def test_now_never_attaches(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r)
    assert _resolve(conn, now=True) == (None, False, "")
    assert _resolve(conn, sid="ffff0000", now=True) == (None, False, "")
    assert _resolve(conn, req_arg=str(r), now=True) == (None, False, "")


def test_none_never_attaches_and_stops_inheritance(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r)
    assert _resolve(conn, req_arg="none") == (None, False, "")


def test_unbound_session_refused_with_open_list(conn):
    tracker.create(conn, "열린 요건", size="M", is_req=1)
    why = _resolve(conn, sid="ffff0000")[2]
    assert "--req" in why and "열린 요건" in why and " ‖ " not in why  # 하나뿐이면 구분자가 없다
    tracker.create(conn, "둘째 요건", size="M", is_req=1)
    assert " ‖ " in _resolve(conn, sid="ffff0000")[2]


def test_unbound_refusal_without_open_requirements_still_asks_for_req(conn):
    why = _resolve(conn, sid="ffff0000")[2]
    assert "--req" in why and "(없음)" in why


def test_open_requirements_newest_first_and_open_only(conn):
    a = tracker.create(conn, "가", size="M", is_req=1)
    b = tracker.create(conn, "나", size="M", is_req=1)
    c = tracker.create(conn, "다", size="M", is_req=1)
    tracker.create(conn, "보통", size="S")
    tracker.update(conn, b, state="done")
    assert [r["id"] for r in requirement.open_requirements(conn)] == [c, a]
    assert [r["id"] for r in requirement.open_requirements(conn, limit=1)] == [c]


def test_batch_session_not_refused(conn, monkeypatch):
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda c, days=7: {"ffff0000"})
    assert _resolve(conn, sid="ffff0000")[2] == ""


def test_attach_to_closed_requirement(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.update(conn, r, state="done")
    assert _resolve(conn, sid="ffff0000", req_arg=str(r)) == (r, True, "")


def test_req_number_forms(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    assert _resolve(conn, sid="ffff0000", req_arg=f"#{r}")[0] == r


def test_req_number_not_requirement_refused(conn):
    n = tracker.create(conn, "보통", size="S")
    assert "요건이 아니다" in _resolve(conn, req_arg=str(n))[2]
    assert "없다" in _resolve(conn, req_arg="99999")[2]
    assert "요건 번호" in _resolve(conn, req_arg="xyz")[2]


def test_req_new_attaches_to_nothing_and_stops_inheritance(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r)
    assert _resolve(conn, req_arg="new") == (None, False, "")


def test_web_and_empty_sid_not_gated(conn):
    assert _resolve(conn, sid="ffff0000", cli=False)[2] == ""      # 웹 폼
    assert _resolve(conn, sid="", cli=True)[2] == ""               # 사람 터미널
    assert _resolve(conn, sid="  ", cli=True)[2] == ""


def test_parent_wins_over_session_binding(conn):
    """부모가 있으면 승계는 tracker.create 에 맡긴다 — 묶이지 않은 세션이어도 거절하지 않는다."""
    p = tracker.create(conn, "부모", size="M")
    assert _resolve(conn, sid="ffff0000", parent_id=p) == (None, True, "")


def test_req_of(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "자식", size="S", parent_id=r)
    n = tracker.create(conn, "보통", size="S")
    assert [requirement.req_of(tracker.get(conn, i)) for i in (r, c, n)] == [r, r, None]
    assert requirement.req_of(None) is None


# ── 폼 경로(handle_create) ──────────────────────────────────────────────────────

def _cli(sid="ffff0000"):
    tracker.set_src("cli", "issue-new", sid)


def _form(**kw):
    # `repo:` 태그를 싣는다 — 묶이지 않은 세션의 `issue-new` 는 저장소도 묻는다(이슈 #2005). 여기는 요건만 잰다.
    return {k: [v] for k, v in {"title": "새 이슈", "size": "S", "back": "/", "tags": "repo:claude", **kw}.items()}


def test_form_unbound_cli_session_refused_and_creates_nothing(conn):
    tracker.create(conn, "열린 요건", size="M", is_req=1)
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    _cli()
    status, body, loc = issues.handle_create(_form())
    assert status == 400 and loc == "" and "--req" in body and "열린 요건" in body
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n


def test_form_req_none_creates_unattached(conn):
    _cli()
    status, _b, loc = issues.handle_create(_form(req="none"))
    assert status == 200 and "added=" in loc
    row = tracker.get(conn, int(loc.rsplit("=", 1)[1]))
    assert (row["is_req"], row["req_id"]) == (0, None)


def test_form_req_number_attaches(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _cli()
    _s, _b, loc = issues.handle_create(_form(req=str(r)))
    assert tracker.get(conn, int(loc.rsplit("=", 1)[1]))["req_id"] == r


def test_form_req_new_makes_a_requirement_with_default_size(conn):
    _cli()
    _s, _b, loc = issues.handle_create(_form(req="new", size="", requester="박상도", recipient="김"))
    row = tracker.get(conn, int(loc.rsplit("=", 1)[1]))
    assert (row["is_req"], row["req_id"]) == (1, None)
    assert (row["requester"], row["recipient"]) == ("박상도", "김")
    assert row["size"]                                    # 서버 기본값


def test_form_bound_session_inherits_requirement(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _launch(conn, r, sid="ffff0000")
    _cli()
    _s, _b, loc = issues.handle_create(_form())
    assert tracker.get(conn, int(loc.rsplit("=", 1)[1]))["req_id"] == r


def test_form_web_origin_is_never_gated(conn):
    tracker.set_src("web", "POST /issues/new", "ffff0000")
    status, _b, loc = issues.handle_create(_form())
    assert status == 200 and "added=" in loc


def test_form_process_env_alone_is_not_cli(conn, monkeypatch):
    """스레드에 출처가 안 심겼으면(환경에서 유도) 세션 id 가 있어도 거절하지 않는다."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "ffff0000-aaaa")
    status, _b, loc = issues.handle_create(_form())
    assert status == 200 and "added=" in loc


def test_form_other_cli_name_is_not_gated(conn):
    tracker.set_src("cli", "issue-followup", "ffff0000")
    status, _b, _loc = issues.handle_create(_form())
    assert status == 200


def test_form_parent_inherits_without_req(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    _cli()
    _s, _b, loc = issues.handle_create(_form(parent=str(r)))
    assert tracker.get(conn, int(loc.rsplit("=", 1)[1]))["req_id"] == r


# ── 올리기·달기·떼기·고치기(3단계) ───────────────────────────────────────────────

def _new(conn, title="이슈", **kw):
    kw.setdefault("size", "S")
    return tracker.create(conn, title, **kw)


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[요건]")]


def test_promote_attaches_descendants_and_session_made(conn):
    top = _new(conn, "올릴 이슈")
    child = _new(conn, "자식", parent_id=top)
    grand = _new(conn, "손자", parent_id=child)
    _launch(conn, top, sid="abcd1234")
    made = _new(conn, "세션이 만든 것", src=("cli", "issue-new", "abcd1234"))
    made_kid = _new(conn, "세션이 만든 것의 자식", parent_id=made)
    other = _new(conn, "남")
    got = requirement.promote(conn, top)
    assert sorted(got["attached"]) == sorted([child, grand, made, made_kid]) and got["skipped"] == []
    row = tracker.get(conn, top)
    assert row["is_req"] == 1 and row["req_id"] is None
    assert tracker.get(conn, child)["req_id"] == top and tracker.get(conn, made_kid)["req_id"] == top
    assert tracker.get(conn, other)["req_id"] is None


def test_promote_session_made_matches_bg_id(conn):
    top = _new(conn)
    tracker.add_session(conn, top, "t", claude_sid="", bg_id="bbbb2222")
    made = _new(conn, "세션이 만든 것", src=("cli", "issue-new", "bbbb2222"))
    assert requirement.promote(conn, top)["attached"] == [made]


def test_promote_session_made_by_relay_generation(conn):
    """이어달리기 세대(`inherit`)가 만든 이슈도 그 이슈의 일이다 — 올리기 후보에 든다(최종 리뷰 I-1)."""
    top = _new(conn)
    _launch(conn, top, sid="abcd1234")
    tracker.attach_session(conn, top, "bbbb2222", {}, origin="inherit")
    gen1 = _new(conn, "1세대가 만든 것", src=("cli", "issue-new", "abcd1234"))
    gen2 = _new(conn, "2세대가 만든 것", src=("cli", "issue-new", "bbbb2222"))
    assert requirement.candidates(conn, top) == sorted([gen1, gen2])


def test_promote_session_made_ignores_commit_attached_session(conn):
    top = _new(conn)
    tracker.attach_session(conn, top, "cccc3333", {"sid": "cccc3333-rest"}, origin="commit")
    _new(conn, "다른 데서 만든 것", src=("cli", "issue-new", "cccc3333"))
    assert requirement.candidates(conn, top) == []


def test_promote_session_made_ignores_hand_attached_session(conn):
    """손으로 붙인 세션(origin=attach)이 만든 이슈는 그 이슈의 일이 아니다(발사·승계 행만 본다)."""
    top = _new(conn)
    tracker.attach_session(conn, top, "cccc3333", {"sid": "cccc3333-rest"})
    _new(conn, "다른 데서 만든 것", src=("cli", "issue-new", "cccc3333"))
    assert requirement.promote(conn, top)["attached"] == []


@pytest.mark.parametrize("tag", tracker.SPAWN_TAGS)
def test_promote_skips_out_of_scope_launch(conn, tag):
    top = _new(conn)
    kid = _new(conn, "자식", parent_id=top)
    spawned = _new(conn, "판 밖 발사", parent_id=top, tags=tag)
    spawned_kid = _new(conn, "그 후손", parent_id=spawned)
    _launch(conn, top, sid="abcd1234")
    made_spawn = _new(conn, "세션이 판 밖 발사한 것", src=("cli", "issue-new", "abcd1234"), tags=tag)
    got = requirement.promote(conn, top)
    assert got["attached"] == [kid] and got["skipped"] == []
    for i in (spawned, spawned_kid, made_spawn):
        assert tracker.get(conn, i)["req_id"] is None


def test_promote_keeps_other_requirement(conn):
    other_req = _new(conn, "다른 요건", is_req=1)
    top = _new(conn)
    free = _new(conn, "자유", parent_id=top)
    taken = _new(conn, "이미 달림", parent_id=top, req_id=other_req)
    got = requirement.promote(conn, top)
    assert got == {"attached": [free], "skipped": [taken], "shown": 1}
    assert tracker.get(conn, taken)["req_id"] == other_req


def test_promote_skips_other_requirement_rows_in_closure(conn):
    top = _new(conn)
    sub_req = _new(conn, "아래 요건", parent_id=top, is_req=1)
    got = requirement.promote(conn, top)
    assert got == {"attached": [], "skipped": [], "shown": 0} and tracker.get(conn, sub_req)["req_id"] is None


def test_promote_sets_requester_and_recipient(conn):
    top = _new(conn)
    requirement.promote(conn, top, requester="박상도", recipient="김")
    row = tracker.get(conn, top)
    assert (row["requester"], row["recipient"]) == ("박상도", "김")


def test_promote_without_names_keeps_existing(conn):
    top = _new(conn, requester="원래")
    requirement.promote(conn, top)
    assert tracker.get(conn, top)["requester"] == "원래"


def test_promote_attached_issue_refused(conn):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달린 이슈", req_id=r)
    with pytest.raises(ValueError):
        requirement.promote(conn, c)
    assert tracker.get(conn, c)["is_req"] == 0 and _logs(conn, c) == []


def test_promote_requirement_or_missing_refused(conn):
    r = _new(conn, "요건", is_req=1)
    with pytest.raises(ValueError):
        requirement.promote(conn, r)
    with pytest.raises(ValueError):
        requirement.promote(conn, 99999)


def test_attach_and_move(conn):
    r1 = _new(conn, "요건1", is_req=1)
    r2 = _new(conn, "요건2", is_req=1)
    i = _new(conn)
    requirement.attach(conn, i, r1)
    assert tracker.get(conn, i)["req_id"] == r1
    requirement.attach(conn, i, r2)
    assert tracker.get(conn, i)["req_id"] == r2


def test_attach_target_must_be_requirement(conn):
    plain, i = _new(conn, "보통"), _new(conn)
    with pytest.raises(ValueError):
        requirement.attach(conn, i, plain)
    with pytest.raises(ValueError):
        requirement.attach(conn, i, 99999)
    with pytest.raises(ValueError):
        requirement.attach(conn, 99999, tracker.create(conn, "요건", size="M", is_req=1))
    assert tracker.get(conn, i)["req_id"] is None and _logs(conn, i) == []


def test_requirement_cannot_attach_to_requirement(conn):
    r1, r2 = _new(conn, "요건1", is_req=1), _new(conn, "요건2", is_req=1)
    with pytest.raises(ValueError):
        requirement.attach(conn, r1, r2)
    with pytest.raises(ValueError):
        requirement.attach(conn, r1, r1)
    assert tracker.get(conn, r1)["req_id"] is None


def test_detach_then_followup_does_not_reattach(conn):
    r = _new(conn, "요건", is_req=1)
    i = _new(conn, "뗄 이슈", parent_id=r)
    old_kid = _new(conn, "뗀 이슈의 기존 자식", parent_id=i)
    assert tracker.get(conn, i)["req_id"] == r
    requirement.detach(conn, i)
    assert tracker.get(conn, i)["req_id"] is None
    assert tracker.get(conn, old_kid)["req_id"] == r              # 기존 자식은 그대로
    new_kid = _new(conn, "뗀 뒤 새 자식", parent_id=i)
    assert tracker.get(conn, new_kid)["req_id"] is None


def test_detach_refuses_requirement_and_missing(conn):
    r = _new(conn, "요건", is_req=1)
    with pytest.raises(ValueError):
        requirement.detach(conn, r)
    with pytest.raises(ValueError):
        requirement.detach(conn, 99999)


def test_set_fields_changes_only_given(conn):
    r = _new(conn, "요건", is_req=1, requester="가", recipient="나")
    requirement.set_fields(conn, r, recipient="다")
    row = tracker.get(conn, r)
    assert (row["requester"], row["recipient"]) == ("가", "다")
    requirement.set_fields(conn, r, requester="라", recipient="")
    row = tracker.get(conn, r)
    assert (row["requester"], row["recipient"]) == ("라", "")


def test_set_fields_needs_requirement(conn):
    i = _new(conn)
    with pytest.raises(ValueError):
        requirement.set_fields(conn, i, recipient="x")
    with pytest.raises(ValueError):
        requirement.set_fields(conn, 99999, recipient="x")


def test_every_operation_leaves_one_requirement_log_line(conn):
    r0 = _new(conn, "다른 요건", is_req=1)
    top = _new(conn)
    kid = _new(conn, parent_id=top)
    other = _new(conn, "다른 요건에 달림", parent_id=top, req_id=r0)
    requirement.promote(conn, top, recipient="김")
    lines = _logs(conn, top)
    assert len(lines) == 1 and "올림" in lines[0] and f"#{kid}" in lines[0] and f"#{other}" in lines[0]
    n = _new(conn, "달 이슈")
    requirement.attach(conn, n, top)
    assert len(_logs(conn, n)) == 1 and f"#{top}" in _logs(conn, n)[0]
    requirement.detach(conn, n)
    assert len(_logs(conn, n)) == 2
    requirement.set_fields(conn, top, recipient="박")
    assert len(_logs(conn, top)) == 2 and "박" in _logs(conn, top)[0]


def test_log_source_is_the_thread_source(conn):
    tracker.set_src("cli", "issue-req", "feed0000")
    top = _new(conn)
    requirement.promote(conn, top)
    row = tracker.logs(conn, top)[0]
    assert (row["src_kind"], row["src_detail"], row["src_session"]) == ("cli", "issue-req", "feed0000")


def test_candidates_never_scans_the_issue_table(conn):
    """후손마다 묻는 두 찾기가 색인을 탄다(이슈 #20673) — 세션을 많이 띄운 이슈의 상세가 여기서 짓는 시간의 35%를 썼다."""
    said, root = [], _new(conn, "뿌리")
    _launch(conn, root, "aaaa1111")
    conn.set_trace_callback(said.append)
    requirement.candidates(conn, root)
    conn.set_trace_callback(None)
    asks = [q for q in said if "issue_task" in q]
    plans = [r[3] for q in asks for r in conn.execute("EXPLAIN QUERY PLAN " + q)]
    assert len(asks) == 2 and not [p for p in plans if p.startswith("SCAN")], plans


def test_candidates_is_read_only(conn):
    top = _new(conn)
    kid = _new(conn, parent_id=top)
    assert requirement.candidates(conn, top) == [kid]
    assert tracker.get(conn, top)["is_req"] == 0 and tracker.get(conn, kid)["req_id"] is None


# ── 라우트 ────────────────────────────────────────────────────────────────────

def test_req_route_is_in_the_action_table():
    from helpers import issue_action_dispatch
    assert issue_action_dispatch("req") == ["handle_req"]


@pytest.fixture
def token_console(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    from helpers import LiveConsole
    with LiveConsole() as lc:
        yield lc


def test_req_route_logs_and_redirects(conn, token_console):
    top = _new(conn)
    kid = _new(conn, parent_id=top)
    code, loc, _ = token_console.post(f"/issues/{top}/req", {"op": "promote", "recipient": "김"}, token="tok")
    assert code == 302 and loc == f"/issues/{top}?rq=promote.1#req"     # 요건 카드로 돌아와 알림 한 줄(Task 14)
    assert tracker.get(conn, top)["is_req"] == 1 and tracker.get(conn, kid)["req_id"] == top
    assert tracker.get(conn, top)["recipient"] == "김"
    lines = tracker.logs(conn, top)
    assert [r["text"] for r in lines if r["text"].startswith("[요건]")] and \
        all(r["src_kind"] == "web" for r in lines if r["text"].startswith("[요건]"))
    n = _new(conn)
    code, loc, _ = token_console.post(f"/issues/{n}/req", {"op": "attach", "req": f"#{top}", "back": "/issues"},
                                      token="tok")
    assert code == 302 and tracker.get(conn, n)["req_id"] == top
    code, _l, _b = token_console.post(f"/issues/{n}/req", {"op": "detach"}, token="tok")
    assert code == 302 and tracker.get(conn, n)["req_id"] is None
    code, _l, _b = token_console.post(f"/issues/{top}/req", {"op": "set", "requester": "새", "recipient": "-"},
                                      token="tok")
    row = tracker.get(conn, top)
    assert code == 302 and (row["requester"], row["recipient"]) == ("새", "")


def test_req_route_needs_token(conn, token_console):
    top = _new(conn)
    code, _l, _b = token_console.post(f"/issues/{top}/req", {"op": "promote"})
    assert code == 403 and tracker.get(conn, top)["is_req"] == 0


def test_req_route_refusals_are_400_and_change_nothing(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    n = _new(conn)
    for iid, form in ((c, {"op": "promote"}), (n, {"op": "attach", "req": "99999"}),
                      (n, {"op": "attach", "req": "abc"}), (n, {"op": "attach"}), (n, {"op": "bogus"}),
                      (n, {"op": "set"})):
        code, _l, _b = token_console.post(f"/issues/{iid}/req", form, token="tok")
        assert code == 400, form
    assert tracker.get(conn, c)["is_req"] == 0 and tracker.get(conn, n)["req_id"] is None
    code, _l, _b = token_console.post("/issues/99999/req", {"op": "promote"}, token="tok")
    assert code == 404


def test_api_row_carries_requirement_fields(conn):
    r = _new(conn, "요건", is_req=1, recipient="김")
    c = _new(conn, "달림", req_id=r)
    out = issues._api_row(tracker.get(conn, c), with_body=False)
    assert out["is_req"] == 0 and out["req_id"] == r
    assert issues._api_row(tracker.get(conn, r), with_body=False)["recipient"] == "김"


# ── CLI ───────────────────────────────────────────────────────────────────────

def _run_cli(monkeypatch, base, argv):
    import os
    import runpy
    import sys
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-req")
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setattr(sys, "argv", ["issue-req", *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    try:
        runpy.run_path(bin_, run_name="__main__")
    except SystemExit as e:
        return e.code
    return None


def test_issue_req_cli_sends_src_headers(conn, token_console, monkeypatch, capsys):
    top = _new(conn)
    kid = _new(conn, parent_id=top)
    assert _run_cli(monkeypatch, token_console.base, ["promote", str(top), "--recipient", "김"]) in (None, 0)
    assert tracker.get(conn, top)["is_req"] == 1 and tracker.get(conn, kid)["req_id"] == top
    line = [r for r in tracker.logs(conn, top) if r["text"].startswith("[요건]")][0]
    assert (line["src_kind"], line["src_detail"]) == ("cli", "issue-req")
    n = _new(conn)
    assert _run_cli(monkeypatch, token_console.base, ["attach", str(n), f"#{top}"]) in (None, 0)
    assert tracker.get(conn, n)["req_id"] == top
    assert _run_cli(monkeypatch, token_console.base, ["detach", str(n)]) in (None, 0)
    assert tracker.get(conn, n)["req_id"] is None
    assert _run_cli(monkeypatch, token_console.base, ["set", str(top), "--recipient", "박"]) in (None, 0)
    assert tracker.get(conn, top)["recipient"] == "박"
    capsys.readouterr()
    assert _run_cli(monkeypatch, token_console.base, ["list"]) in (None, 0)
    assert f"#{top}" in capsys.readouterr().out


def test_issue_req_cli_refusal_exits_nonzero(conn, token_console, monkeypatch, capsys):
    n = _new(conn)
    assert _run_cli(monkeypatch, token_console.base, ["attach", str(n), "99999"]) == 1
    assert capsys.readouterr().err.strip()
    assert _run_cli(monkeypatch, token_console.base, ["attach", str(n)]) == 2
    assert _run_cli(monkeypatch, token_console.base, ["bogus"]) == 2


# ── 묶어 읽기와 읽기 경로 (5단계) ────────────────────────────────────────────────

def _answer(conn, iid, title, answer, by):
    did = tracker.add_decision(conn, iid, title=title, body="", options=["가", "나"])
    tracker.answer_decision(conn, did, answer=answer, answer_opt=1, by=by)
    return did


def test_digest_orders_by_time_and_shows_verdict(conn):
    r = _new(conn, "요건 제목", is_req=1, requester="김과장", recipient="박상도")
    second = _new(conn, "둘째", req_id=r)
    first = _new(conn, "첫째", req_id=r)
    other = _new(conn, "남의 일", is_req=1)
    _new(conn, "남의 이슈", req_id=other)
    conn.execute("UPDATE issue SET created='2026-01-02T00:00:00' WHERE id=?", (second,))
    conn.execute("UPDATE issue SET created='2026-01-01T00:00:00' WHERE id=?", (first,))
    conn.commit()
    tracker.add_report(conn, first, "옛 리포트", 10, verdict="옛 판정")
    tracker.add_report(conn, first, "새 리포트", 10, verdict="최신 판정 한 줄")
    out = requirement.digest(conn, r)
    lines = out.splitlines()
    assert f"#{r} 요건 제목" in lines[0]
    assert "김과장" in out and "박상도" in out
    assert out.index(f"#{first} 첫째") < out.index(f"#{second} 둘째")
    assert "[열림]" in out and "[open]" not in out          # 상태는 화면과 같은 이름(tracker.STATE_LABEL)
    assert "요청자: 김과장" in out and "넘긴 사람" not in out
    assert "최신 판정 한 줄" in out and "옛 판정" not in out
    assert "남의" not in out


def test_digest_only_answered_decisions(conn):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    _answer(conn, c, "사람이 답한 물음", "사람의 답", "user")
    _answer(conn, c, "세션 대리 기록", "대리 답", "user-via-session")
    _answer(conn, c, "자동 확정 물음", "자동 답", "default-auto")
    _answer(conn, c, "세션 기본값 물음", "기본값 답", "session-default")
    tracker.add_decision(conn, c, title="열린 물음", body="", options=["가"])
    out = requirement.digest(conn, r)
    assert "사람이 답한 물음" in out and "사람의 답" in out
    assert "세션 대리 기록" in out and "대리 답" in out
    for hidden in ("자동 확정 물음", "자동 답", "세션 기본값 물음", "기본값 답", "열린 물음"):
        assert hidden not in out


def test_digest_omits_sections_that_do_not_exist_yet(conn):
    r = _new(conn, "요건", is_req=1)
    _new(conn, "달림", req_id=r)
    out = requirement.digest(conn, r)
    assert "묶음" not in out and "발송" not in out and "리포트" not in out and "결정" not in out


def test_digest_of_non_requirement_raises(conn):
    plain = _new(conn)
    with pytest.raises(ValueError):
        requirement.digest(conn, plain)
    with pytest.raises(ValueError):
        requirement.digest(conn, 99999)


def test_digest_keeps_one_line_per_long_text(conn):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    tracker.add_report(conn, c, "r", 1, verdict="가\n나 " + "x" * 500)
    _answer(conn, c, "물음", "줄\n바꿈 " + "y" * 500, "user")
    for line in requirement.digest(conn, r).splitlines():
        assert len(line) < 300


def test_context_from_attached_issue_points_to_requirement(conn):
    r = _new(conn, "요건 제목", is_req=1, requester="김", recipient="박")
    c = _new(conn, "달림", req_id=r)
    pid = tracker.project_create(conn, "pk1", "프로젝트")
    key_row = tracker.project_get(conn, "pk1")
    tracker.brief_set(conn, key_row["id"], "현재 상태: 진행 중", note="")
    tracker.set_issue_projects(conn, c, [key_row["id"]])
    ctx = requirement.context(conn, c)
    assert ctx == {"req_id": r, "title": "요건 제목", "requester": "김", "recipient": "박",
                   "brief": "현재 상태: 진행 중", "last_commit": "",
                   "check_rounds": 0, "check_round_cap": requirement.CHECK_ROUND_CAP, "from_check": False,
                   "answered": []}
    assert pid


def test_from_check_by_tag_or_old_origin_line(conn):
    r = _new(conn, "요건", is_req=1)
    tagged = tracker.create(conn, "태그", size="S", req_id=r, tags=f"wait:merge,{requirement.CHECK_ORIGIN_TAG}")
    old = tracker.create(conn, "옛 이슈", size="S", req_id=r,
                         body="## 경위\n#1755 의 받는 사람 점검이 낸 물음. 사용자 결정 1755.4-1 로 등록한다.")
    late = tracker.create(conn, "뒤에만", size="S", req_id=r, body="가" * 500 + " 받는 사람 점검")
    plain = tracker.create(conn, "보통", size="S", req_id=r, body="## 경위\n사용자 요청")
    assert requirement.context(conn, tagged)["from_check"] is True
    assert requirement.context(conn, old)["from_check"] is True
    assert requirement.context(conn, late)["from_check"] is False
    assert requirement.context(conn, plain)["from_check"] is False


def test_context_of_requirement_itself_and_without_project(conn):
    r = _new(conn, "요건", is_req=1)
    ctx = requirement.context(conn, r)
    assert ctx["req_id"] == r and ctx["brief"] == "" and ctx["last_commit"] == ""


def test_context_of_unattached_or_missing_is_none(conn):
    assert requirement.context(conn, _new(conn)) is None
    assert requirement.context(conn, 99999) is None


def test_digest_routes_need_token(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    for tail in ("req-digest", "req-context"):
        code, _h, _b = token_console.request("GET", f"/api/issues/{r}/{tail}")
        assert code == 403


def test_digest_route_returns_plain_text(conn, token_console):
    r = _new(conn, "요건 제목", is_req=1)
    _new(conn, "달림", req_id=r)
    code, headers, body = token_console.request("GET", f"/api/issues/{r}/req-digest", {"X-Watchdog-Token": "tok"})
    assert code == 200 and headers["content-type"].startswith("text/plain")
    assert "요건 제목" in body and "달림" in body


def test_context_route_returns_json(conn, token_console):
    import json
    r = _new(conn, "요건 제목", is_req=1, recipient="박")
    c = _new(conn, "달림", req_id=r)
    code, headers, body = token_console.request("GET", f"/api/issues/{c}/req-context", {"X-Watchdog-Token": "tok"})
    assert code == 200 and headers["content-type"].startswith("application/json")
    assert json.loads(body)["req_id"] == r and json.loads(body)["recipient"] == "박"


def test_digest_routes_404_when_not_in_a_requirement(conn, token_console):
    plain = _new(conn)
    for iid, tail in ((plain, "req-digest"), (plain, "req-context"), (99999, "req-digest"), (99999, "req-context")):
        code, _h, _b = token_console.request("GET", f"/api/issues/{iid}/{tail}", {"X-Watchdog-Token": "tok"})
        assert code == 404, (iid, tail)
    # 달린 이슈에 digest 를 물으면 그 이슈는 요건이 아니라 404 — 요건 번호로 읽는다.
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    code, _h, _b = token_console.request("GET", f"/api/issues/{c}/req-digest", {"X-Watchdog-Token": "tok"})
    assert code == 404


def _run_digest_cli(monkeypatch, base, argv):
    import os
    import runpy
    import sys
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "req-digest")
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setattr(sys, "argv", ["req-digest", *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    try:
        runpy.run_path(bin_, run_name="__main__")
    except SystemExit as e:
        return e.code
    return None


def test_req_digest_cli_prints_digest(conn, token_console, monkeypatch, capsys):
    r = _new(conn, "요건 제목", is_req=1)
    _new(conn, "달림", req_id=r)
    assert _run_digest_cli(monkeypatch, token_console.base, [str(r)]) in (None, 0)
    out = capsys.readouterr().out
    assert "요건 제목" in out and "달림" in out
    assert _run_digest_cli(monkeypatch, token_console.base, [f"#{r}"]) in (None, 0)


def test_req_digest_cli_failures_exit_nonzero(conn, token_console, monkeypatch, capsys):
    assert _run_digest_cli(monkeypatch, token_console.base, ["99999"]) == 1
    assert capsys.readouterr().err.strip()
    assert _run_digest_cli(monkeypatch, token_console.base, []) == 2
    assert _run_digest_cli(monkeypatch, token_console.base, ["abc"]) == 2


def test_digest_404_names_the_requirement_of_an_attached_issue(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    code, _h, body = token_console.request("GET", f"/api/issues/{c}/req-digest", {"X-Watchdog-Token": "tok"})
    assert code == 404 and f"#{r}" in body


# ── 점검 결과 형식 (8단계) ─────────────────────────────────────────────────────────

def test_check_file_name():
    assert requirement.CHECK_FILE == "recipient-check.json"


@pytest.mark.parametrize("raw,bad", [
    (b"not json", True),
    (b'{"questions": []}', True),
    (b'{"questions": [{"text": "q", "kind": "\xea\xb8\xb0\xeb\x8a\xa5"}]}', True),   # evidence 없음
    ('{"questions": [{"text": "q", "kind": "품질", "evidence": "e"}]}'.encode(), True),
    ('{"questions": [{"text": "q", "kind": "기능", "evidence": "1:02"}]}'.encode(), False),
    (b"[]", True),                                                                   # 뿌리가 객체가 아님
    (b'{"questions": "q"}', True),                                                   # 목록이 아님
    ('{"questions": [{"text": " ", "kind": "문서", "evidence": "e"}]}'.encode(), True),  # 빈 물음
    ('{"questions": [{"text": "q", "kind": "납품물", "evidence": ""}]}'.encode(), True),  # 빈 근거
    ('{"questions": [{"text": 1, "kind": "문서", "evidence": "e"}]}'.encode(), True),   # 글이 아님
    (b'\xff\xfe', True),                                                             # UTF-8 아님
    ('{"questions": [{"text": "q", "kind": "문서", "evidence": "e"},'
     ' {"text": "r", "kind": "납품물", "evidence": "f"}]}'.encode(), False),
])
def test_check_result(raw, bad):
    assert bool(requirement.check_result(raw)) is bad


def test_check_result_reason_is_one_line():
    why = requirement.check_result('{"questions": [{"text": "q\\n두 줄", "kind": "품질", "evidence": "e"}]}'.encode())
    assert why and "\n" not in why and len(why) <= 200


# ── 요건 카드 재료(14단계) ─────────────────────────────────────────────────────────

_GOOD_CHECK = '{"questions": [{"text": "새 물음", "kind": "기능", "evidence": "e"}]}'.encode()


def _report(conn, iid, title="r", files=None):
    return issue_report.save_with_bundle(conn, iid, title, b"<html></html>", files or {})


# ── 점검 기록·회차·앞서 답한 물음(이슈 #1975) ──────────────────────────────────────

_CHECK2 = ('{"questions": [{"text": "a", "kind": "기능", "evidence": "e"},'
           ' {"text": "b", "kind": "문서", "evidence": "f"}]}').encode()
_EMPTY = b'{"questions": []}'
_H = {"X-Watchdog-Token": "tok"}


def _record(conn, iid, data=_GOOD_CHECK, note=requirement.CHECK_NOTE_BEFORE):
    return issue_file.save(conn, iid, requirement.CHECK_FILE, data, note=note)


def _all_logs(conn, iid):
    # 위 `_logs` 는 `[요건]` 줄만 거른다 — 같은 이름으로 다시 정의하면 앞 시험들이 이것을 부른다.
    return [x["text"] for x in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]


def test_check_rounds_counts_records_and_bundle_checks(conn):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    assert requirement.check_rounds(conn, c) == 0
    _record(conn, c)
    tracker.add_report(conn, c, "커밋만 단 회차", 1, commit_sha="abc1234")      # 새 관문 1 — 점검이 아니다
    _record(conn, c, note="사람이 올린 같은 이름")                              # 설명이 다르면 기록이 아니다
    assert requirement.check_rounds(conn, c) == 1
    _report(conn, c, "옛 절차 회차", {requirement.CHECK_FILE: _GOOD_CHECK})
    assert requirement.check_rounds(conn, c) == 2
    assert [f["note"] for f in requirement.check_records(conn, c)] == [requirement.CHECK_NOTE_BEFORE]


def test_answered_collects_answers_and_log_lines_of_the_requirement(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림 A", req_id=r)
    b = _new(conn, "달림 B", req_id=r)
    other = _new(conn, "남의 이슈", req_id=_new(conn, "다른 요건", is_req=1))
    _answer(conn, a, "받는 사람 점검 기능 지적", "1) 옵션 없이 돌리면 지워진다: 그대로 둔다", "default-auto")
    _answer(conn, b, "합격선 승인", "이대로 승인", "user")                         # 말이 없으면 안 잡힌다
    did = tracker.add_decision(conn, b, title="합격선 승인", body="받는 사람 점검 물음 2개를 녹였다", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="승인", answer_opt=1, by="user")
    tracker.add_decision(conn, a, title="받는 사람 점검 기능 지적", body="", options=["가", "나"])   # 답이 없다
    _answer(conn, other, "받는 사람 점검 기능 지적", "남의 답", "user")
    tracker.add_log(conn, r, "[받는 사람 점검 기능 지적 — 결정 안 올림] 백업 옵션")
    tracker.add_log(conn, a, "[받는 사람 점검 — 그대로 둠] 경고 문구")
    tracker.add_log(conn, a, f"[받는 사람 점검] 물음 2개(기능 1, 문서 1, 납품물 0) · #{a} 합격선 전")
    got = requirement.context(conn, a)["answered"]
    assert len(got) == 4, got
    assert any(f"#{a} 결정 {a}." in x and "받는 사람 점검 기능 지적 → 1) 옵션 없이" in x for x in got)
    assert any(x.endswith("합격선 승인 → 승인") for x in got) and not any("이대로 승인" in x for x in got)
    assert any(x.endswith(f"#{r} [받는 사람 점검 기능 지적 — 결정 안 올림] 백업 옵션") for x in got)
    assert any(x.endswith(f"#{a} [받는 사람 점검 — 그대로 둠] 경고 문구") for x in got)
    assert not any("남의 답" in x for x in got)


def test_answered_keeps_latest_in_time_order_and_cuts_long_lines(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    for n in range(requirement.ANSWERED_MAX + 5):
        tracker.add_log(conn, a, f"[받는 사람 점검 — 그대로 둠] 요지 {n:02d} " + "가" * 700)
    got = requirement.answered(conn, r)
    assert len(got) == requirement.ANSWERED_MAX
    assert "요지 05" in got[0] and "요지 44" in got[-1]
    assert all(len(x) <= requirement.ANSWERED_LINE_CHARS for x in got)


def test_check_result_allows_empty_only_when_asked():
    assert requirement.check_result(_EMPTY)
    assert requirement.check_result(_EMPTY, allow_empty=True) == ""
    assert requirement.check_result(b'{"questions": "x"}', allow_empty=True)


def test_check_log_line_shape():
    assert (requirement.check_log_line(_CHECK2, 7, False)
            == "[받는 사람 점검] 물음 2개(기능 1, 문서 1, 납품물 0) · #7 합격선 전")
    assert (requirement.check_log_line(_EMPTY, 7, True)
            == "[받는 사람 점검] 물음 0개(앞서 답한 물음으로 덮임) · #7 합격선 뒤")


def test_req_check_route_records_attachment_and_log(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    code, _h, body = token_console.request("POST", f"/issues/{c}/req-check", _H, _CHECK2)
    assert code == 200 and requirement.CHECK_NOTE_BEFORE in body, body
    [rec] = requirement.check_records(conn, c)
    assert rec["note"] == requirement.CHECK_NOTE_BEFORE and issue_file.read(conn, c, rec["id"]) == _CHECK2
    assert f"[받는 사람 점검] 물음 2개(기능 1, 문서 1, 납품물 0) · #{c} 합격선 전" in _all_logs(conn, r)
    assert token_console.request("POST", f"/issues/{_new(conn)}/req-check", _H, _CHECK2)[0] == 404
    assert token_console.request("POST", f"/issues/{c}/req-check", _H, b"{broken")[0] == 400


def test_req_check_route_zero_questions_needs_answered(conn, token_console):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    code, _h, body = token_console.request("POST", f"/issues/{c}/req-check", _H, _EMPTY)
    assert code == 400 and "0개" in body
    assert requirement.check_records(conn, c) == []
    tracker.add_log(conn, r, "[받는 사람 점검 — 그대로 둠] 앞서 답한 것")
    tracker.update(conn, c, body=issues.apply_scope("", "A 를 한다\n- 밖: B"))
    code, _h, body = token_console.request("POST", f"/issues/{c}/req-check", _H, _EMPTY)
    assert code == 200 and requirement.CHECK_NOTE_AFTER in body, body
    assert f"[받는 사람 점검] 물음 0개(앞서 답한 물음으로 덮임) · #{c} 합격선 뒤" in _all_logs(conn, r)


def test_req_check_handler_refuses_empty_and_oversized_before_saving(conn):
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    assert issues.handle_req_check_api(c, b"")[0] == 400
    assert issues.handle_req_check_api(c, b" " * (requirement.CHECK_MAX_BYTES + 1))[0] == 413
    assert requirement.check_records(conn, c) == []


def test_context_route_adds_scoped_and_answered(conn, token_console):
    import json
    r = _new(conn, "요건", is_req=1)
    c = _new(conn, "달림", req_id=r)
    got = json.loads(token_console.request("GET", f"/api/issues/{c}/req-context", _H)[2])
    assert got["scoped"] is False and got["answered"] == []
    tracker.update(conn, c, body=issues.apply_scope("", "A 를 한다\n- 밖: B"))
    assert json.loads(token_console.request("GET", f"/api/issues/{c}/req-context", _H)[2])["scoped"] is True


def _req_with_two(conn):
    req = _new(conn, "요건", is_req=1, requester="백운학", recipient="박상도")
    a = _new(conn, "가", req_id=req)
    b = _new(conn, "나", req_id=req)
    tracker.update(conn, b, state="done")
    return req, a, b


def test_card_requirement_lists_attached_issues_and_fields(conn):
    req, a, b = _req_with_two(conn)
    got = requirement.card_data(conn, req)
    assert got["kind"] == "requirement" and got["req_id"] == req
    assert got["requester"] == "백운학" and got["recipient"] == "박상도"
    assert got["issues"] == [{"id": a, "title": "가", "status": tracker.get(conn, a)["state"], "word": "열림"},
                             {"id": b, "title": "나", "status": "done", "word": "완료"}]
    assert got["suggest_count"] == 0 and got["questions"] == [] and got["questions_from"] is None
    assert got["rounds"] == []
    assert got["req_title"] == "요건" and got["questions_state"] == "none" and got["decisions_open"] == 0
    assert got["open_count"] == 1 and got["suggest_skip"] == 0 and got["suggest"] == []


def test_card_attached_describes_its_requirement(conn):
    req, a, b = _req_with_two(conn)
    rid = _report(conn, b, "나의 리포트")
    got = requirement.card_data(conn, a)
    assert got["kind"] == "attached" and got["req_id"] == req
    assert got["recipient"] == "박상도" and [i["id"] for i in got["issues"]] == [a, b]
    assert [(r["issue"], r["report"], r["title"]) for r in got["rounds"]] == [(b, rid, "나의 리포트")]
    mine = requirement.card_data(conn, req)
    assert {k: v for k, v in mine.items() if k != "kind"} == {k: v for k, v in got.items() if k != "kind"}


def test_card_suggest_needs_two_candidates(conn):
    top = _new(conn, "올릴 만한 것")
    _new(conn, "자식1", parent_id=top)
    assert requirement.card_data(conn, top) is None            # 후보 1
    _new(conn, "자식2", parent_id=top)
    got = requirement.card_data(conn, top)
    assert got["kind"] == "suggest" and got["suggest_count"] == 2 and got["req_id"] is None
    assert got["suggest_skip"] == 0 and [c["title"] for c in got["suggest"]] == ["자식1", "자식2"]
    assert not any(c["elsewhere"] for c in got["suggest"])
    assert requirement.card_data(conn, _new(conn, "외톨이")) is None  # 후보 0
    assert requirement.card_data(conn, 999999) is None


def test_card_questions_from_newest_report_with_check_file(conn):
    req, a, b = _req_with_two(conn)
    old = _report(conn, a, "옛 회차", {requirement.CHECK_FILE:
                                      '{"questions":[{"text":"옛 물음","kind":"문서","evidence":"x"}]}'.encode()})
    new = _report(conn, b, "새 회차", {requirement.CHECK_FILE: _GOOD_CHECK})
    _report(conn, req, "점검 없는 더 새 리포트", {"note.html": b"<p>x</p>"})
    got = requirement.card_data(conn, req)
    assert got["questions"] == [{"text": "새 물음", "kind": "기능", "evidence": "e"}]
    assert got["questions_from"]["issue"] == b and got["questions_from"]["report"] == new
    assert got["questions_from"]["title"] == "새 회차" and got["questions_from"]["at"]
    assert [r["report"] for r in got["rounds"]][1:] == [new, old]      # 최신순


def test_card_broken_check_gives_empty_and_older_does_not_win(conn):
    """깨진 최신 점검은 `broken` — 물음은 비우고 `questions_from` 은 그 깨진 리포트다(옛 회차로 내려가지 않는다)."""
    req, a, _b = _req_with_two(conn)
    _report(conn, a, "옛 회차", {requirement.CHECK_FILE: _GOOD_CHECK})
    broken = _report(conn, a, "깨진 회차", {requirement.CHECK_FILE: b"{not json"})
    got = requirement.card_data(conn, req)
    assert got["questions"] == [] and got["questions_state"] == "broken"
    assert got["questions_from"]["report"] == broken and got["questions_from"]["title"] == "깨진 회차"
    bad = _report(conn, a, "형식 어긋남", {requirement.CHECK_FILE: b'{"questions": "x"}'})
    got = requirement.card_data(conn, req)
    assert got["questions"] == [] and got["questions_state"] == "broken" and got["questions_from"]["report"] == bad
    assert got["questions_from"]["file"] is None and got["questions_from"]["stage"] == "리포트"


def test_card_prefers_newer_of_record_and_bundle(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    old = _report(conn, a, "옛 회차", {requirement.CHECK_FILE: _GOOD_CHECK})
    fid = _record(conn, a, _CHECK2)
    d = requirement.card_data(conn, a)                     # 같은 초면 첨부가 이긴다
    assert d["questions_state"] == "ok" and [q["text"] for q in d["questions"]] == ["a", "b"]
    assert d["questions_from"] == {"issue": a, "report": None, "file": fid, "title": "달림",
                                   "at": d["questions_from"]["at"], "stage": "합격선 전"}
    conn.execute("UPDATE issue_file SET created='2000-01-01T00:00:00' WHERE id=?", (fid,))
    conn.commit()
    qf = requirement.card_data(conn, a)["questions_from"]
    assert qf["report"] == old and qf["file"] is None and qf["stage"] == "리포트"


def test_card_zero_question_record_is_ok(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    _record(conn, a, _EMPTY, requirement.CHECK_NOTE_AFTER)
    d = requirement.card_data(conn, a)
    assert d["questions_state"] == "ok" and d["questions"] == [] and d["questions_from"]["stage"] == "합격선 뒤"
    _record(conn, a, b"x")
    assert requirement.card_data(conn, a)["questions_state"] == "broken"


def test_card_record_of_another_issue_and_non_record_attachments(conn):
    """요건의 다른 이슈 기록도 읽고(제목은 그 이슈의 것), 설명이 기록 글이 아닌 같은 이름 첨부는 기록이 아니다."""
    req, a, b = _req_with_two(conn)
    fid = _record(conn, b, _CHECK2, requirement.CHECK_NOTE_AFTER)
    issue_file.save(conn, a, requirement.CHECK_FILE, b"x", note="사람이 올린 사본")
    d = requirement.card_data(conn, a)
    assert d["questions_state"] == "ok" and d["decisions_open"] == 0
    assert (d["questions_from"]["issue"], d["questions_from"]["file"], d["questions_from"]["title"]) == (b, fid, "나")
    assert d["questions_from"]["at"] == tracker.get_file(conn, b, fid)["created"]
    other = _new(conn, "남")
    _record(conn, other, b"x")                             # 요건 밖 이슈의 기록은 보지 않는다
    assert requirement.card_data(conn, a)["questions_from"]["file"] == fid


def test_card_compare_url_only_when_file_exists(conn):
    req, a, _b = _req_with_two(conn)
    with_cmp = _report(conn, a, "비교 있음", {"compare/index.html": b"<html></html>"})
    without = _report(conn, a, "비교 없음", {"other.html": b"<html></html>"})
    bare = _report(conn, req, "묶음 없음")
    rounds = {r["report"]: r for r in requirement.card_data(conn, req)["rounds"]}
    assert rounds[with_cmp]["compare"] == f"/issues/{a}/report/{with_cmp}/a/compare/index.html"
    assert rounds[without]["compare"] is None and rounds[bare]["compare"] is None
    assert [r["report"] for r in requirement.card_data(conn, req)["rounds"]] == [bare, without, with_cmp]


def test_card_unrelated_reports_stay_out(conn):
    req, a, _b = _req_with_two(conn)
    other = _new(conn, "남")
    _report(conn, other, "남의 리포트")
    assert requirement.card_data(conn, req)["rounds"] == []


def test_card_questions_state_ok_and_decisions_open(conn):
    req, a, b = _req_with_two(conn)
    _report(conn, b, "점검 회차", {requirement.CHECK_FILE: _GOOD_CHECK})
    tracker.add_decision(conn, b, title="열린 하나", body="", options=["가"])
    tracker.add_decision(conn, b, title="열린 둘", body="", options=["가"])
    done = tracker.add_decision(conn, b, title="답한 것", body="", options=["가", "나"])
    tracker.answer_decision(conn, done, answer="가", answer_opt=1, by="user")
    tracker.add_decision(conn, a, title="다른 이슈의 결정", body="", options=["가"])
    got = requirement.card_data(conn, req)
    assert got["questions_state"] == "ok" and got["decisions_open"] == 2


def test_card_round_no_change_reason(conn):
    req, a, _b = _req_with_two(conn)
    plain = _report(conn, a, "보통 회차")
    quiet = issue_report.save_with_bundle(conn, a, "조용한 회차", b"<html></html>", {},
                                          no_change_reason="내부 리팩터만")
    rounds = {r["report"]: r for r in requirement.card_data(conn, req)["rounds"]}
    assert rounds[quiet]["no_change"] == "내부 리팩터만" and rounds[plain]["no_change"] == ""


def test_card_open_count_counts_not_done(conn):
    req, a, b = _req_with_two(conn)
    c = _new(conn, "다", req_id=req)
    tracker.update(conn, c, state="hold")
    assert requirement.card_data(conn, req)["open_count"] == 2      # a(열림)·c(보류), b 는 완료


def test_card_suggest_only_on_unarchived_root(conn):
    """제안은 뿌리(부모 없음)이고 보관 중이 아닐 때만 — 사슬 가운데 마디는 계보 카드 입구로 지정한다."""
    root = _new(conn, "뿌리")
    mid = _new(conn, "가운데", parent_id=root)
    _new(conn, "손1", parent_id=mid)
    _new(conn, "손2", parent_id=mid)
    assert len(requirement.candidates(conn, mid)) == 2
    assert requirement.card_data(conn, mid) is None                  # 부모가 있다
    assert requirement.card_data(conn, root)["suggest_count"] == 3
    assert tracker.archive(conn, root, "2999-01-01")
    assert requirement.card_data(conn, root) is None                 # 보관 중
    tracker.update(conn, root, state="done")
    tracker.unarchive(conn, root)
    assert requirement.card_data(conn, root)["kind"] == "suggest"   # 상태는 따지지 않는다


def test_card_suggest_counts_free_candidates_and_skips_elsewhere(conn):
    other = _new(conn, "다른 요건", is_req=1)
    top = _new(conn, "올릴 만한 것")
    k1 = _new(conn, "자식1", parent_id=top)
    k2 = _new(conn, "자식2", parent_id=top)
    requirement.attach(conn, k2, other)
    assert requirement.card_data(conn, top) is None                  # 빈 후보 1 — 띄우지 않는다
    k3 = _new(conn, "자식3", parent_id=top)
    got = requirement.card_data(conn, top)
    assert (got["suggest_count"], got["suggest_skip"]) == (2, 1)
    assert [(c["id"], c["elsewhere"]) for c in got["suggest"]] == [(k1, False), (k2, True), (k3, False)]


def test_card_suggest_list_is_capped(conn, monkeypatch):
    monkeypatch.setattr(requirement, "SUGGEST_ROWS", 2)
    top = _new(conn, "뿌리")
    for n in range(4):
        _new(conn, f"자식{n}", parent_id=top)
    got = requirement.card_data(conn, top)
    assert got["suggest_count"] == 4 and len(got["suggest"]) == 2


# ── 내리기 ─────────────────────────────────────────────────────────────────────────

def test_demote_detaches_all_and_logs(conn):
    top = _new(conn, "올릴 이슈", requester="백운학", recipient="박상도")
    kids = [_new(conn, f"자식{n}", parent_id=top) for n in range(2)]
    requirement.promote(conn, top)
    moved_in = _new(conn, "옮겨 온 것")
    requirement.attach(conn, moved_in, top)
    got = requirement.demote(conn, top)
    assert got == {"detached": sorted(kids + [moved_in]), "shown": 3}
    row = tracker.get(conn, top)
    assert row["is_req"] == 0 and (row["requester"], row["recipient"]) == ("백운학", "박상도")
    assert all(tracker.get(conn, k)["req_id"] is None for k in kids + [moved_in])
    last = _logs(conn, top)[0]                                       # 로그는 새것부터
    assert last.startswith("[요건] 요건에서 내림 — 뗀 이슈 3건: ") and all(f"#{k}" in last for k in kids)


def test_demote_without_attached_logs_zero(conn):
    r = _new(conn, "빈 요건", is_req=1)
    assert requirement.demote(conn, r) == {"detached": [], "shown": 0}
    assert _logs(conn, r)[0] == "[요건] 요건에서 내림 — 뗀 이슈 0건"


def test_demote_refuses_non_requirement(conn):
    plain = _new(conn)
    r = _new(conn, "요건", is_req=1)
    attached = _new(conn, "달림", req_id=r)
    for iid in (plain, attached):
        with pytest.raises(ValueError, match="요건이 아니다"):
            requirement.demote(conn, iid)
    assert tracker.get(conn, attached)["req_id"] == r
    with pytest.raises(ValueError):
        requirement.demote(conn, 99999)


def test_promote_then_demote_round_trips(conn):
    top = _new(conn, "뿌리")
    kids = [_new(conn, f"자식{n}", parent_id=top) for n in range(2)]
    requirement.promote(conn, top)
    requirement.demote(conn, top)
    assert requirement.card_data(conn, top)["kind"] == "suggest"
    assert requirement.promote(conn, top)["attached"] == kids


def test_demote_shown_counts_what_the_card_counts(conn):
    """조각(kind=idea) 행도 떼지만(되돌리기가 그대로 다시 단다) 알림 수는 카드처럼 `issue_task` 만 센다."""
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "달림", req_id=r)
    idea = tracker.create(conn, "조각", kind="idea", req_id=r)
    assert len(requirement.card_data(conn, r)["issues"]) == 1
    got = requirement.demote(conn, r)
    assert got == {"detached": sorted([a, idea]), "shown": 1}
    assert tracker.get(conn, idea)["req_id"] is None


def test_promote_only_reattaches_exactly_what_demote_detached(conn):
    """리뷰 I-1 장면 — 지정이 c1·c2 를 달고, 사람이 c2 를 떼고 m 을 손으로 단 뒤 내리기 → 되돌리기는 [c1, m] 이다."""
    top = _new(conn, "뿌리")
    c1 = _new(conn, "후속1", parent_id=top)
    c2 = _new(conn, "후속2", parent_id=top)
    m = _new(conn, "손으로 단 것")
    assert requirement.promote(conn, top)["attached"] == [c1, c2]
    requirement.detach(conn, c2)
    requirement.attach(conn, m, top)
    detached = requirement.demote(conn, top)["detached"]
    assert detached == [c1, m]
    got = requirement.promote(conn, top, only=detached)
    assert got == {"attached": [c1, m], "skipped": [], "shown": 2}
    assert [r["id"] for r in conn.execute("SELECT id FROM issue WHERE req_id=? ORDER BY id", (top,))] == [c1, m]
    assert tracker.get(conn, c2)["req_id"] is None
    assert _logs(conn, top)[0].startswith("[요건] 요건으로 올림(내리기 되돌림) — 함께 단 이슈 2건: ")


def test_promote_only_skips_taken_missing_and_requirements(conn):
    top = _new(conn, "뿌리")
    other = _new(conn, "다른 요건", is_req=1)
    free = _new(conn, "자유")
    taken = _new(conn, "다른 데 달림", req_id=other)
    got = requirement.promote(conn, top, only=[free, taken, other, 999999, top])
    assert got == {"attached": [free], "skipped": sorted([taken, other, 999999]), "shown": 1}
    assert tracker.get(conn, taken)["req_id"] == other and tracker.get(conn, other)["req_id"] is None
    assert "없어졌거나 다른 요건에 달려 있어 건너뜀 3건" in _logs(conn, top)[0]


def test_promote_only_empty_attaches_nothing(conn):
    top = _new(conn, "뿌리")
    kid = _new(conn, "후속", parent_id=top)
    assert requirement.promote(conn, top, only=[]) == {"attached": [], "skipped": [], "shown": 0}
    assert tracker.get(conn, top)["is_req"] == 1 and tracker.get(conn, kid)["req_id"] is None


@pytest.mark.parametrize("raw,want", [("2,4", [2, 4]), (" 4 , 2,2", [2, 4]), ("-", []), ("7", [7])])
def test_parse_only(raw, want):
    assert requirement.parse_only(raw) == want


@pytest.mark.parametrize("raw", ["", "a", "2,,4", "2;4", "#2", "-1", "1" * 10])
def test_parse_only_refuses(raw):
    with pytest.raises(ValueError):
        requirement.parse_only(raw)


def test_attach_same_requirement_reports_no_change(conn):
    r = _new(conn, "요건", is_req=1)
    a = _new(conn, "이슈")
    assert requirement.attach(conn, a, r) is True
    n = len(_logs(conn, a))
    assert requirement.attach(conn, a, r) is False and len(_logs(conn, a)) == n


def test_list_issues_req_only(conn):
    req, a, _b = _req_with_two(conn)
    plain = _new(conn, "보통")
    assert [r["id"] for r in tracker.list_issues(conn, req_only=True)] == [req]
    assert {req, a, plain} <= {r["id"] for r in tracker.list_issues(conn)}


def test_issue_req_cli_same_requirement_says_nothing_changed(conn, token_console, monkeypatch, capsys):
    """같은 요건에 다시 달면 CLI 도 「달았다」가 아니라 바뀐 것이 없다고 찍는다(Task 14 재리뷰 Minor 2)."""
    top = _new(conn)
    assert _run_cli(monkeypatch, token_console.base, ["promote", str(top)]) in (None, 0)
    n = _new(conn)
    assert _run_cli(monkeypatch, token_console.base, ["attach", str(n), str(top)]) in (None, 0)
    assert "요건에 달았다" in capsys.readouterr().out
    assert _run_cli(monkeypatch, token_console.base, ["attach", str(n), str(top)]) in (None, 0)
    out = capsys.readouterr().out
    assert "바뀐 것이 없다" in out and "요건에 달았다" not in out


def test_issue_req_and_req_check_help_exit_zero(capsys):
    """도움말을 물으면 종료 코드 0 과 사용법(독립 확인 회차 1 이 짚은 흠)."""
    import os
    import subprocess
    import sys
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
    for name in ("issue-req", "req-check"):
        r = subprocess.run([sys.executable, os.path.join(bin_, name), "--help"], capture_output=True, text=True)
        assert r.returncode == 0 and "usage:" in r.stdout, name
        r = subprocess.run([sys.executable, os.path.join(bin_, name)], capture_output=True, text=True)
        assert r.returncode == 2 and "usage:" in r.stderr, name


def test_from_check_by_decision_reference(conn):
    # #1814·#1815 꼴 — 본문이 「받는 사람 점검」 말 없이 결정 번호만 댄다(이슈 #1819 리뷰).
    r = _new(conn, "요건", is_req=1)
    src = _new(conn, "점검한 이슈", req_id=r)
    did = tracker.add_decision(conn, src, title="받는 사람 점검 기능 지적", body="", options=["가", "나"])
    seq = conn.execute("SELECT seq FROM issue_decision WHERE id=?", (did,)).fetchone()[0]
    other = tracker.add_decision(conn, src, title="이번 판 합격선", body="", options=["가", "나"])
    oseq = conn.execute("SELECT seq FROM issue_decision WHERE id=?", (other,)).fetchone()[0]
    born = tracker.create(conn, "결정으로 연 이슈", size="S", req_id=r,
                          body=f"# 납품 기록에 근거를 남긴다 (#{src} 결정 {src}.{seq}-4)\n\n본문")
    plain = tracker.create(conn, "합격선 결정을 댄 이슈", size="S", req_id=r,
                           body=f"## 경위\n결정 {src}.{oseq} 답으로 연다")
    missing = tracker.create(conn, "없는 결정", size="S", req_id=r, body="결정 99999.1 로 연다")
    assert requirement.context(conn, born)["from_check"] is True
    assert requirement.context(conn, plain)["from_check"] is False
    assert requirement.context(conn, missing)["from_check"] is False
