"""이슈 출처 가르기 판 A(이슈 #20259 설계 4.1·4.2) — 누가 바랐나(`issue.asker`) 규칙과 만들 때 적기."""
import pytest

import auth
import disposition
import teamschema
import tracker
from helpers import new_issue


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


def _of(conn, **kw):
    base = dict(src_kind="cli", src_mid="", parent_id=None, src_session="", from_id=None, by_hand=False, new_id=0)
    return tracker.asker_of(conn, **{**base, **kw})


def _issue(conn, title="x", tags="", asker=None):
    iid = tracker.create(conn, title, size="S", tags=tags)
    if asker:
        conn.execute("UPDATE issue SET asker=? WHERE id=?", (asker, iid))
        conn.commit()
    return iid


def _from_session(conn, bg8, title="곁에서", **kw):
    tracker.set_src("cli", "issue-new", bg8)
    try:
        return tracker.create(conn, title, size="S", **kw)
    finally:
        tracker.clear_src()


def test_window_tags_are_hub_tags_without_coord():
    assert tracker.WINDOW_TAGS == ("기술지원", "조수", "임시조수")
    assert tracker.COORD_TAG not in tracker.WINDOW_TAGS
    assert tracker.is_window({"tags": "관제소,임시조수", "title": "x"})
    assert tracker.is_window({"tags": "", "title": f"{tracker.HUB_TITLE_HEAD} 사이트"})
    assert not tracker.is_window({"tags": "조정", "title": "x"}) and not tracker.is_window(None)


def test_is_auto_reads_empty_as_me(conn):
    assert tracker.is_auto({"asker": "auto"}) and not tracker.is_auto({"asker": ""})
    assert not tracker.is_auto({"asker": "me"}) and not tracker.is_auto({"title": "칸 없음"})
    iid = _issue(conn, asker="auto")
    assert tracker.is_auto(conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone())


def test_column_is_local_and_not_editable():
    assert "asker" not in teamschema.SHARED_ISSUE_FIELDS and "asker" not in tracker._EDITABLE


def test_conversation_mid_is_me_but_decision_mid_is_not(conn):
    a = _issue(conn, "일하던")
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    assert _of(conn, src_mid="c0123abcd", src_session="abcd1234", from_id=a, new_id=999) == "me"
    assert _of(conn, src_mid="dec-42", src_session="abcd1234", from_id=a, new_id=999) == "auto"   # 결정 4


def test_web_and_ingest_are_me(conn):
    p = _issue(conn, asker="auto")
    assert _of(conn, src_kind="web", parent_id=p) == "me"
    assert _of(conn, src_kind="ingest") == "me"


def test_hand_followup_of_auto_parent_is_me_session_followup_follows(conn):
    p = _issue(conn, asker="auto")
    assert _of(conn, src_kind="child", parent_id=p, by_hand=True) == "me"
    assert _of(conn, src_kind="child", parent_id=p, by_hand=False) == "auto"


def test_parent_value_followed_empty_or_missing_parent_is_me(conn):
    assert _of(conn, src_kind="dispose", parent_id=_issue(conn, asker="auto")) == "auto"
    assert _of(conn, src_kind="dispose", parent_id=_issue(conn)) == "me"
    assert _of(conn, src_kind="dispose", parent_id=987654) == "me"


@pytest.mark.parametrize("kind", ["dispose", "steward", "batch"])
def test_machine_kinds_are_auto(conn, kind):
    assert _of(conn, src_kind=kind) == "auto"


@pytest.mark.parametrize("tags,title,want", [("조수", "창", "me"), ("임시조수", "창", "me"), ("", "[기술지원] 12-11 a", "me"),
                                             ("조정", "조정 이슈", "auto")])
def test_session_on_window_or_coord_issue(conn, tags, title, want):
    hub = _issue(conn, title, tags=tags)
    tracker.add_session(conn, hub, "t", bg_id="abcd1234-xxxx")
    assert _of(conn, src_session="abcd1234", new_id=999) == want


def test_session_with_work_issue_is_auto_unattached_or_undetermined_is_me(conn):
    a, b = _issue(conn, "하나"), _issue(conn, "둘")
    assert _of(conn, src_session="ffff0000", new_id=999) == "me"                        # 어느 이슈에도 안 붙음(결정 5)
    tracker.add_session(conn, a, "t", bg_id="abcd1234-xxxx")
    assert _of(conn, src_session="abcd1234", from_id=a, new_id=999) == "auto"
    tracker.attach_session(conn, b, "abcd1234-xxxx", {})
    assert _of(conn, src_session="abcd1234", from_id=None, new_id=999) == "me"          # 여럿에 붙어 못 정함


@pytest.mark.parametrize("kind", ["cli", "direct", "sync", ""])
def test_sessionless_and_other_kinds_are_me(conn, kind):
    assert _of(conn, src_kind=kind) == "me"


def test_create_records_asker(conn):
    assert tracker.get(conn, new_issue(conn, "사람이 폼에서"))["asker"] == "me"
    work = _issue(conn, "일하던")
    tracker.add_session(conn, work, "t", bg_id="abcd1234-xxxx")
    row = tracker.get(conn, _from_session(conn, "abcd1234"))
    assert (row["from_id"], row["asker"]) == (work, "auto")
    sec = _issue(conn, "조수 창", tags="조수")
    tracker.add_session(conn, sec, "t", bg_id="5ec00000-xxxx")
    assert tracker.get(conn, _from_session(conn, "5ec00000"))["asker"] == "me"
    assert tracker.get(conn, tracker.create(conn, "등록만", size="S", src=("dispose", "t")))["asker"] == "auto"


def test_create_followup_by_hand_vs_by_session(conn):
    p = _issue(conn, asker="auto")
    tracker.set_src("web", "POST /issues/1/followup")
    hand = tracker.create(conn, "사람 후속", size="S", parent_id=p, src=("child", f"#{p} 후속"))
    tracker.set_src("cli", "issue-followup", "abcd1234")
    sess = tracker.create(conn, "인계 후속", size="S", parent_id=p, src=("child", f"#{p} 인계 후속"))
    assert (tracker.get(conn, hand)["asker"], tracker.get(conn, sess)["asker"]) == ("me", "auto")


def test_by_hand_now_is_the_one_rule(monkeypatch):
    tracker.set_src("web", "t")
    assert tracker.by_hand_now() and disposition.by_hand()
    monkeypatch.setattr(auth, "session_caller", lambda: True)
    assert not tracker.by_hand_now() and not disposition.by_hand()
    monkeypatch.setattr(auth, "session_caller", lambda: False)
    tracker.set_src("cli", "issue-launch", "abcd1234")
    assert not tracker.by_hand_now()


def test_set_asker_moves_once_and_logs_once(conn):
    iid = _issue(conn)
    assert tracker.set_asker(conn, iid, "auto", line=tracker.ASKER_LINE["auto"])
    assert not tracker.set_asker(conn, iid, "auto", line=tracker.ASKER_LINE["auto"])
    assert [r["text"] for r in tracker.logs(conn, iid)].count(tracker.ASKER_LINE["auto"]) == 1
    other = _issue(conn)                                   # 빈 값 행 — `me` 로 옮겨도 읽히는 값이 같다
    conn.execute("UPDATE issue SET asker='' WHERE id=?", (other,))
    conn.commit()
    assert not tracker.set_asker(conn, other, "me", line="안 남는다")
    assert "안 남는다" not in [r["text"] for r in tracker.logs(conn, other)]
    with pytest.raises(ValueError):
        tracker.set_asker(conn, iid, "남")


def _blank(conn, *ids):
    conn.executemany("UPDATE issue SET asker='' WHERE id=?", [(i,) for i in ids])
    conn.commit()


def test_fill_only_empty_and_again_is_zero(conn):
    a = tracker.create(conn, "등록만", size="S", src=("dispose", "t"))
    b = tracker.create(conn, "사람이 옮긴", size="S", src=("dispose", "t"))
    _blank(conn, a)
    tracker.set_asker(conn, b, "me")
    assert tracker.fill_asker(conn) == 1
    assert (tracker.get(conn, a)["asker"], tracker.get(conn, b)["asker"]) == ("auto", "me")
    assert tracker.fill_asker(conn) == 0


def test_fill_resolves_later_parent_first(conn):
    child = tracker.create(conn, "자식", size="S", src=("cli", "issue-new"))
    parent = tracker.create(conn, "부모", size="S", src=("dispose", "t"))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, child))
    _blank(conn, child, parent)
    assert tracker.fill_asker(conn) == 2 and tracker.get(conn, child)["asker"] == "auto"


def test_fill_parent_cycle_ends_as_me(conn):
    a = tracker.create(conn, "가", size="S", src=("dispose", "t"))
    b = tracker.create(conn, "나", size="S", src=("dispose", "t"))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    _blank(conn, a, b)
    tracker.fill_asker(conn)
    assert {tracker.get(conn, a)["asker"], tracker.get(conn, b)["asker"]} <= {"me", "auto"}
    assert "" not in (tracker.get(conn, a)["asker"], tracker.get(conn, b)["asker"])


def test_fill_applies_decision_mid_rule(conn):
    work = tracker.create(conn, "일하던", size="S")
    row = tracker.create(conn, "결정 답으로 등록 승인", size="S", src=("cli", "issue-new", "abcd1234"),
                         src_mid="dec-7", from_id=work)
    _blank(conn, row)
    tracker.fill_asker(conn)
    assert tracker.get(conn, row)["asker"] == "auto"


def test_old_db_gains_asker_filled_once(tmp_path, monkeypatch):
    full = tracker._MIGRATE_COLS
    p = str(tmp_path / "old.db")
    stripped = dict(full)
    stripped["issue"] = tuple((c, d) for c, d in full["issue"] if c != "asker")
    monkeypatch.setattr(tracker, "_MIGRATE_COLS", stripped)
    old = tracker.connect(p)
    old.execute("INSERT INTO issue(title,created,updated,src_kind) VALUES('기계','2026-01-01T00:00:00','2026-01-01T00:00:00','batch')")
    old.execute("INSERT INTO issue(title,created,updated,src_kind) VALUES('사람','2026-01-01T00:00:00','2026-01-01T00:00:00','web')")
    old.commit()
    old.close()
    monkeypatch.setattr(tracker, "_MIGRATE_COLS", full)
    c = tracker.connect(p)
    got = dict(c.execute("SELECT title, asker FROM issue").fetchall())
    c.close()
    assert got == {"기계": "auto", "사람": "me"}


def test_fill_runs_only_on_the_connect_that_adds_the_column(tmp_path, monkeypatch):
    calls = []
    real = tracker.fill_asker
    monkeypatch.setattr(tracker, "fill_asker", lambda conn: calls.append(1) or real(conn))
    p = str(tmp_path / "fresh.db")
    for _ in range(2):
        tracker.connect(p).close()
    assert calls == [1]


def test_fill_covers_idea_rows(conn):
    idea = tracker.create(conn, "조각", kind="idea", src=("dispose", "t"))
    _blank(conn, idea)
    assert tracker.fill_asker(conn) == 1 and tracker.get(conn, idea)["asker"] == "auto"


def test_promise_tag_is_always_me(conn):
    """회의록에서 세션이 뽑은 고객 약속(태그 「약속」)은 사람 쪽이다 — 결정 20259.6. 낱말 일부(「약속관리」)는 아니다."""
    work = _issue(conn, "회의록 정리")
    tracker.add_session(conn, work, "t", bg_id="abcd1234-xxxx")
    assert _of(conn, src_session="abcd1234", from_id=work, new_id=999, tags="고객A,약속") == "me"
    assert _of(conn, src_session="abcd1234", from_id=work, new_id=999, tags="고객A,약속관리") == "auto"
    assert _of(conn, src_kind="dispose", tags="약속") == "me"
    auto_parent = _issue(conn, "세션 부모", asker="auto")
    assert _of(conn, parent_id=auto_parent, tags=" 약속") == "me"
    assert tracker.get(conn, _from_session(conn, "abcd1234", tags="고객A,약속"))["asker"] == "me"     # 만들 때 적기
    assert tracker.get(conn, _from_session(conn, "abcd1234", tags="고객A"))["asker"] == "auto"
    old = _from_session(conn, "abcd1234", tags="약속")
    conn.execute("UPDATE issue SET asker='' WHERE id=?", (old,))
    conn.commit()
    tracker.fill_asker(conn)
    assert tracker.get(conn, old)["asker"] == "me"                                          # 옛 행 채우기도 같은 규칙
