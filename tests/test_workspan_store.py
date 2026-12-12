"""#20134 판 2 Task 1 — `issue.from_id`(세션이 곁에서 만든 이슈를 그 세션이 하던 이슈에 잇는 이 PC 칸).

규칙 전문은 `specs/2026-12-10-work-span-design.md` 4절. 만들 때 한 번만 채우고, 부모 칸이 있으면 부모가 이기며,
허브(기술지원·조수·임시조수·조정·제목 머리 「[기술지원]」)와 조각(idea)·없는 이슈는 처음 쪽이 되지 않는다."""
import re

import pytest

import disposition
import teampromote
import tracker
from test_teampromote import _console, _piled, srv  # noqa: F401 — 가짜 서버 한 벌을 그대로 쓴다


def _new_from_session(conn, bg8, title="이어", **kw):
    tracker.set_src("cli", "issue-new", bg8)
    try:
        return tracker.create(conn, title, size="S", **kw)
    finally:
        tracker.clear_src()


def test_hub_words_match_their_modules():
    import fieldstart
    import secretary_ledger
    assert set(tracker.HUB_TAGS) == {fieldstart.FIELD_TAG, secretary_ledger.TAG, secretary_ledger.TEMP_TAG,
                                     tracker.COORD_TAG}


def test_is_hub_reads_tags_and_title_head():
    assert not tracker.is_hub(None)
    assert not tracker.is_hub({"tags": "관제소,wait:push", "title": "보통"})
    for tag in ("기술지원", "조수", "임시조수", "조정"):
        assert tracker.is_hub({"tags": f"관제소,{tag}", "title": "x"})
    assert tracker.is_hub({"tags": "", "title": f"{tracker.HUB_TITLE_HEAD} 어느 사이트"})
    assert not tracker.is_hub({"tags": "기술지원부", "title": "x"})          # 쉼표 원소가 같아야 한다
    assert not tracker.is_hub({"tags": "", "title": f"앞 {tracker.HUB_TITLE_HEAD}"})


def test_session_issue_new_links_to_launch_issue(conn):
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    b = _new_from_session(conn, "abcd1234")
    assert tracker.get(conn, b)["from_id"] == a


def test_two_issues_prefer_launch_origin(conn):
    a = tracker.create(conn, "처음", size="S")
    c = tracker.create(conn, "붙인 쪽", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    tracker.attach_session(conn, c, "abcd1234-xxxx", {})
    assert conn.execute("SELECT COUNT(*) FROM issue_session WHERE substr(bg_id,1,8)='abcd1234'").fetchone()[0] == 2
    b = _new_from_session(conn, "abcd1234")
    assert tracker.get(conn, b)["from_id"] == a


def test_ambiguous_leaves_empty(conn):
    a = tracker.create(conn, "처음 1", size="S")
    c = tracker.create(conn, "처음 2", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    tracker.add_session(conn, c, "t", bg_id="abcd1234-yyyy")
    b = _new_from_session(conn, "abcd1234")
    assert tracker.get(conn, b)["from_id"] is None


def test_parent_wins_over_from(conn):
    a = tracker.create(conn, "처음", size="S")
    p = tracker.create(conn, "부모", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    b = _new_from_session(conn, "abcd1234", parent_id=p)
    row = tracker.get(conn, b)
    assert row["parent_id"] == p and row["from_id"] is None
    c = tracker.create(conn, "명시", size="S", parent_id=p, from_id=a)
    assert tracker.get(conn, c)["from_id"] is None


@pytest.mark.parametrize("kind,detail", [("web", "form"), ("batch", "x"), ("sync", ""), ("ingest", "mail"),
                                         ("child", "followup"), ("steward", "x"), ("direct", ""),
                                         ("session", ""), ("cli", "issue-followup")])
def test_human_form_and_batch_leave_empty(conn, kind, detail):
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    tracker.set_src(kind, detail, "abcd1234")
    try:
        b = tracker.create(conn, "이어", size="S")
    finally:
        tracker.clear_src()
    assert tracker.get(conn, b)["from_id"] is None


@pytest.mark.parametrize("tags,title", [("기술지원", "처음"), ("조수", "처음"), ("임시조수", "처음"), ("조정", "처음"),
                                        ("", "[기술지원] 어느 사이트")])
def test_hub_origin_leaves_empty(conn, tags, title):
    a = tracker.create(conn, title, size="S", tags=tags)
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    b = _new_from_session(conn, "abcd1234")
    assert tracker.get(conn, b)["from_id"] is None


def test_idea_or_missing_origin_leaves_empty(conn):
    a = tracker.create(conn, "조각", kind="idea")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    assert tracker.get(conn, _new_from_session(conn, "abcd1234"))["from_id"] is None
    # 명시한 처음 쪽이 없는 이슈여도 비운다
    assert tracker.get(conn, tracker.create(conn, "x", size="S", from_id=99999))["from_id"] is None


def test_explicit_from_id_is_taken_and_hub_still_refused(conn):
    a = tracker.create(conn, "처음", size="S")
    h = tracker.create(conn, "허브", size="S", tags="조수")
    assert tracker.get(conn, tracker.create(conn, "x", size="S", from_id=a))["from_id"] == a
    assert tracker.get(conn, tracker.create(conn, "y", size="S", from_id=h))["from_id"] is None


def test_new_issue_itself_is_excluded_from_candidates(conn):
    # 새 이슈 번호는 INSERT 뒤에야 정해진다 — 후보 집합에서 자신을 빼는 자리가 실제로 자기 이슈를 거른다
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    b = _new_from_session(conn, "abcd1234")
    assert tracker._resolve_from(conn, b, None, None, "cli", "issue-new", "abcd1234") == a
    tracker.add_session(conn, b, "t", bg_id="abcd1234-zzzz")      # 자기 자신에게 붙은 같은 id8 행
    assert tracker._resolve_from(conn, b, None, None, "cli", "issue-new", "abcd1234") == a


def test_dispose_register_only_sets_origin(conn, origin_bound):
    o = origin_bound.iid
    code, text = disposition.act(conn, "등록만", o, {"title": "x 오타", "body": "재현…", "why": "판 밖", "size": "S"},
                                 origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, text
    new = int(re.search(r"#(\d+)", text).group(1))
    assert tracker.get(conn, new)["from_id"] == o


def test_from_index_exists(conn):
    names = {r["name"] for r in conn.execute("PRAGMA index_list(issue)")}
    assert "idx_issue_from" in names


def test_from_id_not_shared_with_team():
    import teamschema
    assert "from_id" not in teamschema.SHARED_ISSUE_FIELDS


def test_delete_clears_from_id(conn):
    a = tracker.create(conn, "처음", size="S")
    b = tracker.create(conn, "이어", size="S", from_id=a)
    c = tracker.create(conn, "다른", size="S")
    assert tracker.get(conn, b)["from_id"] == a
    assert tracker.delete(conn, a)
    assert tracker.get(conn, a) is None
    assert tracker.get(conn, b) is not None and tracker.get(conn, b)["from_id"] is None
    assert tracker.get(conn, c)["from_id"] is None


def test_from_id_write_on_team_issue_makes_no_outbox_row():
    """`from_id` 는 이 PC 칸이라 팀 번호 행에 써도 보낼 칸(outbox)에 한 줄도 안 남는다 — 트리거는 함께 쓰는 칸만 본다."""
    import team_fixture
    c = tracker.connect()
    try:
        team_fixture.joined(c)
        team_fixture.team_issue(c, 150, title="팀")
        origin = tracker.create(c, "처음", size="S")
        c.execute("UPDATE issue SET from_id=? WHERE id=?", (origin, 150))
        c.commit()
        assert c.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0
        assert tracker.get(c, 150)["from_id"] == origin
        # 눈먼 트리거가 아니다 — 함께 쓰는 칸을 고치면 한 줄이 선다
        assert tracker.update(c, 150, title="새 제목")
        rows = c.execute("SELECT entity, fields FROM sync_outbox").fetchall()
        assert [(r["entity"], r["fields"]) for r in rows] == [("issue", "title")]
    finally:
        c.close()


def test_promote_moves_from_id(tmp_path, monkeypatch, srv):
    """올리면 옛 이슈를 가리키던 from_id 는 새 번호로, 옛 이슈 자신의 from_id 는 새 행으로 옮겨진다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        origin = tracker.create(conn, "처음", size="S")
        iid, _ = _piled(conn)
        conn.execute("UPDATE issue SET from_id=? WHERE id=?", (origin, iid))
        follower = tracker.create(conn, "이어 생긴", size="S", from_id=iid)
        conn.commit()
        assert tracker.get(conn, follower)["from_id"] == iid
        new_id = teampromote.promote(conn, iid)
        assert new_id != iid
        assert tracker.get(conn, follower)["from_id"] == new_id
        assert tracker.get(conn, new_id)["from_id"] == origin
        assert conn.execute("SELECT COUNT(*) FROM issue WHERE from_id=?", (iid,)).fetchone()[0] == 0
    finally:
        conn.close()


# ── 팀으로 올려 봉한 번호 — 처음 쪽은 늘 새 번호다(판 A 최종 리뷰) ──────────────────────────────────────────────
# 올리기(`teampromote`)는 대응표 `migrate_map(kind='seal')` 에 옛→새를 적고 세션 행을 새 번호에 `origin='promote'` 로 복사한다.
# 전체 올리기 흐름 대신 그 두 흔적만 직접 넣는다.

def _fake_promote(conn, old, bg_id="abcd1234-xxxx", same=False):
    """`old` 를 올려 봉한 것처럼 — 새 번호 행(로컬 번호, 번호대는 이 시험에 상관없다)·대응표 seal 행·세션 복사 행."""
    import migrate
    new = old if same else tracker.create(conn, "올린 새 번호", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2000-01-01T00:00:00')",
                 (old, new))
    if not same:
        tracker.add_session(conn, new, "t", bg_id=bg_id)
        conn.execute("UPDATE issue_session SET origin='promote' WHERE issue_id=?", (new,))
    conn.commit()
    return new


def test_issue_new_after_promote_links_to_new_number(conn):
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    n = _fake_promote(conn, a)
    assert tracker.get(conn, _new_from_session(conn, "abcd1234"))["from_id"] == n


def test_issue_new_after_promote_without_copy_row_links_to_new_number(conn):
    # 복사 행이 아직 없어도(올리기 중간) 후보 하나가 봉한 번호면 새 번호로 바뀐다
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    n = _fake_promote(conn, a)
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (n,))
    conn.commit()
    assert tracker.get(conn, _new_from_session(conn, "abcd1234"))["from_id"] == n


def test_explicit_from_id_of_sealed_number_maps_to_new(conn):
    a = tracker.create(conn, "처음", size="S")
    n = _fake_promote(conn, a)
    assert tracker.get(conn, tracker.create(conn, "발견처", size="S", from_id=a))["from_id"] == n


def test_same_number_seal_row_is_not_a_promotion(conn):
    # 팀 콘솔로 옮긴 옛 안내 행(`new_id == old_id`)은 올린 것이 아니다 — 그대로 둔다
    a = tracker.create(conn, "처음", size="S")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    _fake_promote(conn, a, same=True)
    assert tracker.get(conn, _new_from_session(conn, "abcd1234"))["from_id"] == a
