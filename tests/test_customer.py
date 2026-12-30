"""고객 이름표와 판정(이슈 #20789, `customer.py`) — 제목의 이름으로 고객을 정하고 사람이 고친 연결이 이긴다."""
import pathlib
import re

import pytest

import customer
import migrate
import teampush
import tracker

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def conn():
    c = tracker.connect()
    customer.save(c, 0, "가온물산", ["가온", "한들상사"])
    customer.save(c, 0, "가온물산 물류센터", [])
    customer.save(c, 0, "마루운수", ["마루", "MR"])
    yield c
    c.close()


def _id(conn, name):
    return next(c["id"] for c in customer.book(conn).all() if c["name"] == name)


def _rows(conn):
    return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")]
            for t in ("customer", "customer_name", "customer_fix")]


@pytest.mark.parametrize("text, name, why", [
    ("가온 단말 교체 점검", "가온물산", "title"),
    ("[방문] 가온물산 회의", "가온물산", "title"),
    ("가온 물산_주간 통화", "가온물산", "title"),            # 빈칸과 밑줄
    ("가온물산 물류센터 점검", "가온물산 물류센터", "title"),   # 긴 이름이 먼저, 짧은 이름은 안 걸린다
    ("mr 정기 회의", "마루운수", "title"),                 # 대소문자
    ("ＭＲ 정기 회의", "마루운수", "title"),                # 전각(NFKC)
    ("MRI 예약", "", "none"),                           # 영문 이름의 뒤
    ("산마루 산책", "", "none"),                          # 한글 이름의 앞
    ("추가 온도 점검", "", "none"),                        # 두 글자 이름은 빈칸을 넘지 않는다
    ("팀 점심", "", "none"), ("", "", "none"),
    ("가온·마루운수 합동 시연", "", "two"),
])
def test_judge(conn, text, name, why):
    b = customer.book(conn)
    v = b.judge(text)
    assert (b.name(v.customer_id), v.why) == (name, why)


@pytest.mark.parametrize("name, title", [
    ("ＡＢＣ물류", "abc물류 점검"), ("abc물류", "ＡＢＣ 물류 점검"),          # 전각과 반각
    ("㈜다온", "(주)다온 견적"), ("(주)다온", "㈜다온 견적"),                  # 첫 글자가 NFKC 에서 바뀐다
    ("Delta Lab", "delta_lab 회의"), ("delta lab", "DELTALAB 회의"),          # 대소문자, 밑줄, 빈칸
    ("  다온솔루션", "다 온 솔 루 션 계약"), ("다온_솔루션", "다온_솔루션 계약"),
])
def test_first_letter_skip_does_not_lose_a_name(name, title):
    """제목에 이름의 첫 글자가 없으면 식을 돌리지 않는다 — 비교꼴이 달라 첫 글자를 놓치면 안 된다."""
    assert customer.Book({1: name}, [(1, name)], {}).judge(title).customer_id == 1


def test_matched_is_the_registered_name_that_hit(conn):
    b = customer.book(conn)
    assert b.judge("한들 상사 방문").matched == "한들상사"
    assert b.judge("가온 점검").matched == "가온"


def test_two_lists_both_customers(conn):
    v = customer.book(conn).judge("가온·마루운수 합동 시연")
    assert v.customer_id == 0 and v.matched == ""
    assert sorted(v.others) == sorted([_id(conn, "가온물산"), _id(conn, "마루운수")])



def test_two_customers_come_in_title_order(conn):
    """긴 이름부터 찾지만 사람에게 보이는 차례는 제목의 차례다. 이름이 여러 번 나오면 처음 나온 자리다."""
    ids = {c["name"]: c["id"] for c in customer.book(conn).all()}
    a, b = ids["마루운수"], ids["가온물산 물류센터"]
    assert customer.book(conn).judge("마루·가온물산 물류센터 합동 시연 (마루운수)").others == (a, b)
    assert customer.book(conn).judge("가온물산 물류센터와 마루운수").others == (b, a)


def test_hand_fix_wins_and_unfix_returns_to_title(conn):
    maru = _id(conn, "마루운수")
    customer.fix(conn, "event", "abc", maru)
    v = customer.book(conn).of("event", "abc", "가온 점검")
    assert (v.customer_id, v.why) == (maru, "hand")
    assert customer.book(conn).of("meeting", "abc", "가온 점검").why == "title"   # kind 가 다르면 다른 연결이다
    assert customer.unfix(conn, "event", "abc") is True
    assert customer.unfix(conn, "event", "abc") is False
    assert customer.book(conn).of("event", "abc", "가온 점검").why == "title"


def test_not_customer_fix(conn):
    customer.fix(conn, "event", "abc", 0)
    v = customer.book(conn).of("event", "abc", "가온 점검")
    assert (v.customer_id, v.why) == (0, "not")


@pytest.mark.parametrize("event_id, key", [
    ("abc_20261229T050000Z", "abc"), ("abc_20261229", "abc"), ("abc_R20261201T050000_20261229T050000Z", "abc"),
    ("abc_R20261201T050000", "abc"), ("abc_def", "abc_def"), ("abc", "abc"),
])
def test_event_key(event_id, key):
    assert customer.event_key(event_id) == key


@pytest.mark.parametrize("name, aliases, said", [
    ("  ", [], "고객 이름을 적어야 한다"),
    ("새론식품", ["새"], "한 글자 이름은 아무 제목에나 걸려서 못 쓴다"),
    ("새론식품", ["마루"], "「마루」는 마루운수가 이미 쓴다"),
    ("마 루 운 수", [], "「마 루 운 수」는 마루운수가 이미 쓴다"),
])
def test_save_refuses(conn, name, aliases, said):
    before = _rows(conn)
    for cid in (0, _id(conn, "가온물산")):
        with pytest.raises(ValueError, match=re.escape(said)):
            customer.save(conn, cid, name, aliases)
        assert _rows(conn) == before


def test_save_refuses_missing_customer(conn):
    before = _rows(conn)
    with pytest.raises(ValueError, match="없는 고객"):
        customer.save(conn, 999, "새론식품", [])
    assert _rows(conn) == before


def test_save_keeps_own_names(conn):
    gaon = _id(conn, "가온물산")
    assert customer.save(conn, gaon, "가온물산", ["가온", "한들상사"]) == gaon
    b = customer.book(conn)
    assert [(c["name"], c["aliases"]) for c in b.all()] == [
        ("가온물산", ["가온", "한들상사"]), ("가온물산 물류센터", []), ("마루운수", ["마루", "MR"])]


def test_save_renames_and_drops_old_names(conn):
    gaon = _id(conn, "가온물산")
    customer.save(conn, gaon, "너울건재", ["너울", "너 울", "너울건재", " "])   # 겹치는 것과 빈 것은 한 번만, 본 이름은 별칭이 아니다
    b = customer.book(conn)
    assert b.name(gaon) == "너울건재"
    assert next(c["aliases"] for c in b.all() if c["id"] == gaon) == ["너울"]
    assert b.judge("가온 점검").why == "none"


def test_remove_clears_names_and_fixes(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    customer.fix(conn, "event", "e1", gaon)
    customer.fix(conn, "meeting", "m1", 0, was=gaon)
    customer.fix(conn, "event", "e2", maru)
    customer.fix(conn, "event", "e3", 0, was=gaon)          # 일정의 「고객 아님」은 고객이 없어져도 사람의 말로 남는다
    for kind in ("project", "issue", "mail", "site"):
        customer.fix(conn, kind, f"{kind}-drop", 0, was=gaon)
    for cid in (gaon, maru):
        conn.execute("INSERT INTO customer_mail(customer_id) VALUES(?)", (cid,))
    conn.commit()
    assert customer.remove(conn, gaon) is True
    assert customer.remove(conn, gaon) is False
    b = customer.book(conn)
    assert b.name(gaon) == "" and b.judge("한들상사 방문").why == "none"
    assert [tuple(r) for r in conn.execute("SELECT kind, key FROM customer_fix ORDER BY key")] == [
        ("event", "e2"), ("event", "e3"), ("issue", "issue-drop")]        # 이슈의 「고객 아님」도 남는다
    assert [r[0] for r in conn.execute("SELECT customer_id FROM customer_mail")] == [maru]
    customer.save(conn, 0, "한들상사", [])                    # 지운 고객의 이름은 다시 쓸 수 있다


def test_remove_keeps_what_was_taken_from_another_customer(conn):
    """고객 둘에 선 이슈를 가온에서 빼면 마루 번호로 적힌다 — 마루를 지워도 가온에 되살아나지 않는다."""
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    customer.fix(conn, "issue", "7", maru, "합동 점검", gaon)
    assert customer.remove(conn, maru) is True
    assert customer.book(conn).of("issue", "7", "가온 점검").why == "not"
    assert customer.dropped(conn) == {gaon: [{"kind": "issue", "key": "7", "title": "합동 점검"}]}


def test_remove_does_not_revive_an_issue_taken_from_both_projects(conn):
    """가온과 마루의 프로젝트에 함께 선 이슈를 가온, 마루 차례로 뺐다 — 마루를 지워도 가온에 안 선다."""
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    ps = [_project(conn, "gaon", "가온 창고"), _project(conn, "maru", "마루 배차")]
    iid = _issue(conn, "합동 점검 준비", projects=ps)
    customer.fix(conn, "issue", str(iid), maru, was=gaon)
    customer.fix(conn, "issue", str(iid), 0, was=maru)
    assert customer.remove(conn, maru) is True
    assert _of(conn, iid) == ((), "not")
    assert _fixes(conn) == [("issue", str(iid), 0, 0)]


def test_remove_does_not_move_a_taken_issue_to_the_next_step(conn):
    """제목은 가온, 프로젝트는 마루인 이슈를 가온에서 뺐다 — 가온을 지워도 마루에 안 선다. 회의록의 뺀 줄은 지워진다."""
    gaon = _id(conn, "가온물산")
    iid = _issue(conn, "가온 점검", projects=[_project(conn, "maru", "마루 배차")])
    customer.fix(conn, "issue", str(iid), 0, was=gaon)
    customer.fix(conn, "meeting", "m1", 0, was=gaon)
    assert customer.remove(conn, gaon) is True
    assert _of(conn, iid) == ((), "not")
    assert _fixes(conn) == [("issue", str(iid), 0, 0)]


@pytest.mark.parametrize("kind", ["issue", "meeting"])
def test_fix_taken_from_one_toward_a_deleted_customer_stores_none(conn, kind):
    """한쪽에서 빼는 사이에 남길 고객이 지워졌다 — 없는 번호를 적으면 연결이 없는 셈이라 뺀 고객에 되살아난다."""
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    customer.remove(conn, maru)
    customer.fix(conn, kind, "7", maru, "합동 점검", gaon)
    assert _fixes(conn) == [(kind, "7", 0, gaon)]
    assert customer.book(conn).of(kind, "7", "가온 점검").why == "not"


@pytest.mark.parametrize("cid", [0, -1, 999])
def test_remove_of_no_customer_touches_nothing(conn, cid):
    customer.fix(conn, "event", "e1", 0)
    customer.fix(conn, "meeting", "m1", 0, was=_id(conn, "가온물산"))
    before = _rows(conn)
    assert customer.remove(conn, cid) is False
    assert _rows(conn) == before


def test_fix_to_missing_customer_falls_back(conn):
    customer.fix(conn, "event", "abc", 999)
    v = customer.book(conn).of("event", "abc", "가온 점검")
    assert (v.customer_id, v.why) == (_id(conn, "가온물산"), "title")


def test_dropped_lists_every_kind_newest_first(conn, monkeypatch):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    when = iter(f"2026-12-30T10:00:0{i}" for i in range(9))
    monkeypatch.setattr(tracker, "_now", lambda: next(when))
    customer.fix(conn, "meeting", "m1", 0, "가온 주간 통화", gaon)
    customer.fix(conn, "mail", "t1", 0, "가온 견적", gaon)
    customer.fix(conn, "issue", "7", maru, "가온·마루 점검", gaon)      # 둘 가운데 한쪽에서 뺀 것
    customer.fix(conn, "meeting", "m2", 0, "마루 통화", maru)
    customer.fix(conn, "event", "e1", 0, "가온 점심")                 # 고객 아님(was 0)은 누구의 목록에도 안 든다
    customer.fix(conn, "event", "e2", maru, "옮긴 일정")              # 옮긴 것(was 0)도 그렇다
    assert customer.dropped(conn) == {
        gaon: [{"kind": "issue", "key": "7", "title": "가온·마루 점검"}, {"kind": "mail", "key": "t1", "title": "가온 견적"},
               {"kind": "meeting", "key": "m1", "title": "가온 주간 통화"}],
        maru: [{"kind": "meeting", "key": "m2", "title": "마루 통화"}]}
    customer.unfix(conn, "meeting", "m2")
    assert list(customer.dropped(conn)) == [gaon]


@pytest.mark.parametrize("kind", customer.KINDS)
def test_hand_fix_wins_for_every_kind(conn, kind):
    maru = _id(conn, "마루운수")
    customer.fix(conn, kind, "k", maru)
    v = customer.book(conn).of(kind, "k", "가온 점검")
    assert (v.customer_id, v.why) == (maru, "hand")


def test_fix_refuses_unknown_kind(conn):
    with pytest.raises(ValueError):
        customer.fix(conn, "report", "1", _id(conn, "마루운수"))
    assert _rows(conn)[2] == []


def test_project_of_uses_name_and_hand_fix(conn):
    maru = _id(conn, "마루운수")
    row = {"key": "gaon-wms", "name": "가온 창고 관리"}
    assert customer.project_of(customer.book(conn), row).customer_id == _id(conn, "가온물산")
    customer.fix(conn, "project", "gaon-wms", maru)
    v = customer.project_of(customer.book(conn), row)
    assert (v.customer_id, v.why) == (maru, "hand")


# ── 이슈의 고객 ──────────────────────────────────────────────────────

def _issue(conn, title, source="", projects=()):
    iid = tracker.create(conn, title, size="S", source=source)
    if projects:
        assert tracker.set_issue_projects(conn, iid, list(projects))
    return iid


def _project(conn, key, name):
    return tracker.project_create(conn, key, name)


def _of(conn, iid, notes=None, ids=None):
    ib = customer.IssueBook(conn, customer.book(conn), notes or {}, ids)
    return ib.of(tracker.get(conn, iid))


def test_issue_title_beats_project_and_meeting(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    pid = _project(conn, "maru", "마루 배차")
    iid = _issue(conn, "가온 점검", "meeting:m1#0", [pid])
    assert _of(conn, iid, {"m1": "마루 통화"}) == ((gaon,), "title")
    assert maru not in _of(conn, iid, {"m1": "마루 통화"})[0]


def test_issue_two_in_title_stops(conn):
    pid = _project(conn, "maru", "마루 배차")
    iid = _issue(conn, "가온·마루운수 합동 시연", "meeting:m1#0", [pid])
    assert _of(conn, iid, {"m1": "마루 통화"}) == ((), "two")


def test_issue_of_a_part_follows_the_joined_meeting(conn):
    """합치기 전의 회의록에서 만든 이슈는 합친 회의록의 고객을 따른다(이슈 #20811) — 그 고객을 고치면 함께 옮는다."""
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    row = tracker.get(conn, _issue(conn, "제목에 고객이 없다", "meeting:m1#0"))
    rows = [{"id": "whole", "text": "마루 통화", "parts": ["m1", "m2"]}, {"id": "m9", "text": "가온 통화"}]

    def of():
        return customer.issue_book(conn, customer.book(conn), iter(rows)).of(row)
    assert of() == ((maru,), "meeting")
    customer.fix(conn, "meeting", "whole", gaon, "마루 통화", "합친 회의")
    assert of() == ((gaon,), "meeting")


def test_issue_project_then_meeting_then_none(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    pid, plain = _project(conn, "maru", "마루 배차"), _project(conn, "tool", "사내 도구")
    a = _issue(conn, "화면 고치기", "meeting:m1#0", [pid])
    assert _of(conn, a, {"m1": "가온 통화"}) == ((maru,), "project")
    b = _issue(conn, "화면 더 고치기", "meeting:m1#1,2", [plain])
    assert _of(conn, b, {"m1": "가온 통화"}) == ((gaon,), "meeting")
    assert _of(conn, b) == ((), "none")
    assert _of(conn, _issue(conn, "빈 것", "meeting:m2#0"), {"m2": "가온·마루 합동 통화"}) == ((), "two")


def test_issue_two_projects_stand_in_both(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    ps = [_project(conn, "gaon", "가온 창고"), _project(conn, "maru", "마루 배차"), _project(conn, "gaon2", "가온물산 정비")]
    iid = _issue(conn, "합동 점검 준비", projects=ps)
    assert _of(conn, iid) == ((gaon, maru), "project")


def test_issue_one_project_naming_two_decides_nothing(conn):
    pid = _project(conn, "joint", "가온·마루운수 합동")
    iid = _issue(conn, "시연", "meeting:m1#0", [pid])
    assert _of(conn, iid, {"m1": "가온 통화"}) == ((), "two")
    with_one = _issue(conn, "다른 시연", projects=[pid, _project(conn, "maru", "마루 배차")])
    assert _of(conn, with_one) == ((_id(conn, "마루운수"),), "project")


def test_issue_dropped_stands_nowhere(conn):
    pid = _project(conn, "maru", "마루 배차")
    iid = _issue(conn, "가온 점검", "meeting:m1#0", [pid])
    customer.fix(conn, "issue", str(iid), 0, was=_id(conn, "가온물산"))
    assert _of(conn, iid, {"m1": "마루 통화"}) == ((), "not")


def test_issue_hand_fix(conn):
    maru = _id(conn, "마루운수")
    iid = _issue(conn, "가온 점검")
    customer.fix(conn, "issue", str(iid), maru)
    assert _of(conn, iid) == ((maru,), "hand")


def _seal(conn, old, new):
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, ?)", (old, new, tracker._now()))
    conn.commit()


def test_issue_promoted_keeps_the_meeting_of_the_sealed_number(conn):
    gaon = _id(conn, "가온물산")
    old = _issue(conn, "화면 고치기", "meeting:m1#0")
    new = _issue(conn, "화면 고치기", "")
    notes = {"m1": "가온 통화", "m2": "마루 통화"}
    assert _of(conn, new, notes) == ((), "none")            # 대응표가 없는 DB
    _seal(conn, old, new)
    assert _of(conn, new, notes) == ((gaon,), "meeting")
    assert _of(conn, new, notes, ids=[new]) == ((gaon,), "meeting")
    own = _issue(conn, "화면 둘", "meeting:m2#0")             # 자기 source 에 회의록이 있으면 그것이다
    _seal(conn, old + 1000, own)
    assert _of(conn, own, notes) == ((_id(conn, "마루운수"),), "meeting")


def test_issue_book_reads_only_the_given_ids(conn):
    pid = _project(conn, "maru", "마루 배차")
    a, b = _issue(conn, "화면 고치기", projects=[pid]), _issue(conn, "화면 더", projects=[pid])
    ib = customer.IssueBook(conn, customer.book(conn), {}, ids=[a])
    assert ib.of(tracker.get(conn, a)) == ((_id(conn, "마루운수"),), "project")
    assert ib.of(tracker.get(conn, b)) == ((), "none")
    assert customer.IssueBook(conn, customer.book(conn), {}, ids=[]).of(tracker.get(conn, a)) == ((), "none")


# ── 고치기·옮기기 ────────────────────────────────────────────────────

def _fixes(conn):
    return [tuple(r) for r in conn.execute("SELECT kind, key, customer_id, was FROM customer_fix ORDER BY kind, key")]


def test_pin_writes_only_what_differs_from_the_automatic(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    customer.pin(conn, "meeting", "m1", maru, "가온 통화", "가온 통화")
    assert _fixes(conn) == [("meeting", "m1", maru, 0)]
    customer.pin(conn, "meeting", "m1", gaon, "가온 통화")            # 저절로 정한 값이면 연결을 걷는다
    assert _fixes(conn) == []


def test_pin_issue_takes_the_automatic_ids(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    ps = [_project(conn, "gaon", "가온 창고"), _project(conn, "maru", "마루 배차")]
    iid = _issue(conn, "합동 점검 준비", projects=ps)
    row = tracker.get(conn, iid)
    ib = customer.IssueBook(conn, customer.book(conn), {}, ids=[iid])
    customer.fix(conn, "issue", str(iid), maru, was=gaon)
    assert ib.auto(row) == (gaon, maru)                           # 고친 연결은 안 본다
    customer.pin(conn, "issue", str(iid), maru, ib.auto(row))     # 둘 가운데 하나는 저절로 정한 값과 다르다
    assert _fixes(conn) == [("issue", str(iid), maru, 0)]
    one = _issue(conn, "가온 점검")
    customer.fix(conn, "issue", str(one), maru)
    ib = customer.IssueBook(conn, customer.book(conn), {}, ids=[one])
    customer.pin(conn, "issue", str(one), gaon, ib.auto(tracker.get(conn, one)))
    assert _fixes(conn) == [("issue", str(iid), maru, 0)]


def test_moved_follows_the_new_number(conn):
    gaon, maru = _id(conn, "가온물산"), _id(conn, "마루운수")
    customer.fix(conn, "issue", "1", gaon)
    customer.fix(conn, "issue", "2", gaon)
    customer.fix(conn, "issue", "3", maru)
    customer.fix(conn, "meeting", "1", maru)
    customer.moved(conn, 1, 10)
    customer.moved(conn, 2, 3)              # 새 번호에 이미 있으면 그것이 남고 옛 것은 지운다
    customer.moved(conn, 3, 3)
    assert conn.in_transaction               # 커밋은 부르는 쪽
    conn.commit()
    assert _fixes(conn) == [("issue", "10", gaon, 0), ("issue", "3", maru, 0), ("meeting", "1", maru, 0)]


def test_deleting_project_and_issue_clears_their_fixes(conn):
    gaon = _id(conn, "가온물산")
    pid = _project(conn, "old", "옛 일")
    iid = _issue(conn, "옛 이슈")
    for kind, key in (("project", "old"), ("issue", str(iid)), ("meeting", "old"), ("project", "other")):
        customer.fix(conn, kind, key, gaon)
    assert tracker.project_delete(conn, pid) and tracker.delete(conn, iid)
    assert [(k, key) for k, key, _, _ in _fixes(conn)] == [("meeting", "old"), ("project", "other")]


def test_tables_never_reach_team_server():
    mine = {"customer", "customer_name", "customer_fix", "customer_mail", "customer_mail_quiet"}
    assert not mine & set(teampush._ROW_TABLE.values())
    sql = re.compile(r"\b(?:%s)\b|\b(?:FROM|INTO|UPDATE|JOIN)\s+customer\b" % "|".join(sorted(mine - {"customer"})))
    team = [*ROOT.glob("team*.py"), *ROOT.glob("server/*.py")]
    assert team and [str(p) for p in team if sql.search(p.read_text(encoding="utf-8"))] == []
