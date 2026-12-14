"""끝난 행 사실 자료 층(이슈 #2417 작업 3) — 후속 찾기(`PAT`)·열린 후속 남은 닫힌 이슈·이슈별 사실·팀 판정."""
import json

import pytest

import donefacts
import screensend
import teamrange
import tracker
from helpers import new_issue

AT = "2026-12-06T09:00:00"
TODAY = "2026-12-06"


@pytest.mark.parametrize("text,ids", [
    ("[인계] 초기화 단추 … 조회 오류는 #2408 로 넘김", [2408]),
    ("[인계] #2403 판 2 로 옮김 — 공유 결정 판", [2403]),
    ("[인계] 빌드 실행 확인 화면 재설계를 EdgeSquare 이슈 #2283(L, evolving-ui)로 넘겨 발사", [2283]),
    ("[인계] #2245 이 덮었다 — 결정 2245.2 답", [2245]),
    ("[인계] 잔여를 후속 #1619 로 넘김", [1619]),
    ("[인계] #2397 을 이 이슈 판 2 로 옮겨 이어서", []),           # 거꾸로 넘긴 글
    ("[인계] #2344 큐 2127 등록", []),                             # 그냥 번호
    # 이미 있는 이슈로 넘긴 꼴(이슈 #20414 — 운영 DB 의 실제 줄)
    ("[인계] 두 주소 차이는 쿠키 탓 — 배지·구획 수 줄 빠짐은 #20200 에 넘김(20351.1)", [20200]),
    ("[인계] 규칙 판 #1606 으로 합쳐 넘김(2026-11-10 사용자 결정, 후속 일괄 처리)", [1606]),
    ("[인계] #20014 로 합쳤다 — 끊김 조용히 닫기와 함께", [20014]),
    ("[인계] 중복 등록 — 같은 일을 #2014 가 맡았다", [2014]),
    ("[인계] #20102 가 맡음 — 시간 초과 시험은 늘 다시 돈다", [20102]),
    ("[인계] 머지 큐 등록(398c7f2a), 나머지 주석 165줄은 #20230 으로", [20230]),
    ("[인계] 넘김 (받은 이슈 #20200)", [20200]),                   # issue-close --to 가 쓰는 표지
    ("[인계] #2397 으로 가는 길은 판 2 에서 본다", []),            # 글 끝이 아닌 「으로」
])
def test_log_targets_follow_the_patterns_only(text, ids):
    assert donefacts.log_targets(text) == ids


def test_log_targets_keep_first_appearance_order_without_duplicates():
    assert donefacts.log_targets("[인계] 후속 #30 · #20 으로 옮김 · 후속 #30") == [30, 20]


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _close(conn, iid, *, archived=None, end_kind=""):
    conn.execute("UPDATE issue SET state='done', done_at=?, archived_until=?, end_kind=? WHERE id=?",
                 (AT, archived, end_kind, iid))


def _state(conn, iid, state):
    conn.execute("UPDATE issue SET state=? WHERE id=?", (state, iid))


def _parent(conn, child, parent):
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, child))


def _log(conn, iid, text):
    conn.execute("INSERT INTO issue_log(issue_id, at, text) VALUES (?,?,?)", (iid, AT, text))


def test_followups_union_children_and_handoff_logs(conn):
    a, b, c = (new_issue(conn, t) for t in "abc")
    _close(conn, a)
    _parent(conn, b, a)
    _log(conn, a, f"[인계] 남은 것은 #{c} 로 넘김")
    _log(conn, a, f"[메모] 후속 #{c} 로 넘김 — 인계 머리가 아니다")
    conn.commit()
    assert donefacts.followups(conn, [a]) == {a: [(b, "부모 연결"), (c, "[인계] 로그")]}
    assert donefacts.followups(conn, []) == {}


def test_followups_prefer_parent_link_when_the_log_names_a_child(conn):
    a, b = new_issue(conn, "a"), new_issue(conn, "b")
    _parent(conn, b, a)
    _log(conn, a, f"[인계] 후속 #{b}")
    conn.commit()
    assert donefacts.followups(conn, [a]) == {a: [(b, donefacts.VIA_PARENT)]}


def test_followups_skip_self_missing_and_idea(conn):
    a, d = new_issue(conn, "a"), new_issue(conn, "d")
    idea = new_issue(conn, "조각")
    conn.execute("UPDATE issue SET kind='idea' WHERE id=?", (idea,))
    _log(conn, a, f"[인계] 후속 #{a}")
    _log(conn, a, "[인계] 후속 #999999")
    _log(conn, a, f"[인계] 후속 #{idea}")
    _log(conn, a, f"[인계] 후속 #{d}")
    _log(conn, d, f"[인계] 후속 #{a}")          # 서로 가리켜도 한 단씩만
    conn.commit()
    got = donefacts.followups(conn, [a, d])
    assert got == {a: [(d, "[인계] 로그")], d: [(a, "[인계] 로그")]}


def test_open_parents_takes_open_or_doing_followups_only(conn):
    ids = {n: new_issue(conn, n) for n in ("p_open", "c_open", "p_doing", "c_doing", "p_hold", "c_hold",
                                          "p_done", "c_done", "p_arch", "c_arch", "p_log", "t_log")}
    for p in ("p_open", "p_doing", "p_hold", "p_done", "p_arch", "p_log"):
        _close(conn, ids[p], archived="2099-01-01" if p == "p_arch" else None)
    for p, c in (("p_open", "c_open"), ("p_doing", "c_doing"), ("p_hold", "c_hold"), ("p_done", "c_done"),
                 ("p_arch", "c_arch")):
        _parent(conn, ids[c], ids[p])
    _state(conn, ids["c_doing"], "doing")
    _state(conn, ids["c_hold"], "hold")
    _close(conn, ids["c_done"])
    _log(conn, ids["p_log"], f"[인계] 후속 #{ids['t_log']}")
    conn.commit()
    got = donefacts.open_parents(conn, TODAY)
    assert {ids["p_open"], ids["p_doing"], ids["p_log"]} <= got
    assert not {ids["p_hold"], ids["p_done"], ids["p_arch"]} & got
    # 보관 기한이 오늘이거나 지났으면 보관 중이 아니다
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (TODAY, ids["p_arch"]))
    conn.commit()
    assert ids["p_arch"] in donefacts.open_parents(conn, TODAY)


def test_tree_maps_parent_and_archive(conn):
    a, b = new_issue(conn, "a"), new_issue(conn, "b")
    _parent(conn, b, a)
    conn.execute("UPDATE issue SET archived_until='2099-01-01' WHERE id=?", (a,))
    conn.commit()
    t = donefacts.tree(conn)
    assert t[a] == (None, "2099-01-01") and t[b] == (a, "")


def test_facts_counts_reports_sessions_files_and_last_chat(conn):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    _close(conn, a, end_kind="인계")
    for title in ("첫 리포트", "둘째 리포트"):
        conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?,?,?)", (a, title, AT))
    for sid, created in (("aaaaaaaa1111", "2026-12-01T09:00:00"), ("bbbbbbbb2222", "2026-12-02T09:00:00"),
                         ("", "2026-12-03T09:00:00")):
        conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)",
                     (a, "t", sid, created))
    conn.execute("INSERT INTO issue_file(issue_id, name, created) VALUES (?,?,?)", (a, "x.png", AT))
    for text in ("처음 글", "마지막 글"):
        conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, created) VALUES (?,?,?,?,?,?)",
                     (a, "s", "m", "send", text, AT))
    conn.commit()
    last = conn.execute("SELECT MAX(id) FROM issue_report WHERE issue_id=?", (a,)).fetchone()[0]
    got = donefacts.facts(conn, [a, b, 999999])
    assert set(got) == {a, b}
    fa = got[a]
    assert (fa["rep_n"], fa["rep_last"], fa["rep_title"]) == (2, last, "둘째 리포트")
    assert (fa["sess_n"], fa["sid8"], fa["files_n"], fa["mine"]) == (3, "bbbbbbbb", 1, "마지막 글")
    assert (fa["title"], fa["state"], fa["end_kind"], fa["done_at"]) == ("가", "done", "인계", AT)
    fb = got[b]
    assert (fb["rep_n"], fb["rep_last"], fb["rep_title"], fb["sess_n"], fb["sid8"], fb["files_n"], fb["mine"]) == \
        (0, None, "", 0, "", 0, "")
    assert donefacts.facts(conn, []) == {}
    conn.execute("UPDATE issue_session_chat SET text=? WHERE issue_id=?", (screensend.HEAD + " 목록이 밀린다", a))
    assert donefacts.facts(conn, [a])[a]["mine"] == "목록이 밀린다"


def test_team_ids_follow_teamrange_not_a_number(conn):
    assert donefacts.team_ids(conn, [2421, 20000, 20001, 2420]) == set()
    conn.execute("INSERT INTO setting(key, value, updated) VALUES (?,?,?)",
                 (teamrange.RANGES_KEY, json.dumps({"issue": [2421, 20000]}), AT))
    conn.commit()
    assert donefacts.team_ids(conn, [2421, 20000, 20001, 2420]) == {2421, 20000}


def _seal(conn, old, new, url=None):
    import migrate
    migrate.seal_one(conn, old, new, url or f"/issues/{new}")


def test_promoted_maps_only_local_promotions_to_existing_issues(conn):
    """팀으로 올린 개인 이슈 → 새 번호(이슈 #20404). 팀 콘솔로 옮긴 안내 행·새 번호가 없는 행은 빠진다."""
    assert donefacts.promoted(conn) == {}                              # 대응표가 없다
    old, new, moved, gone = (new_issue(conn, t) for t in ("올린 일", "팀 사본", "옮긴 일", "새 번호 없는 일"))
    _seal(conn, old, new)
    _seal(conn, moved, moved, "https://team.example/issues/%d" % moved)
    _seal(conn, gone, 99_999)
    assert donefacts.promoted(conn) == {old: new}
    # 후속으로도 잇는다 — 「인계」로 닫혔어도 받은 이슈를 안다
    assert donefacts.followups(conn, [old]) == {old: [(new, donefacts.VIA_PROMOTE)]}



def test_made_list_hides_promoted_personal_issue(conn):
    """만든 순(`tracker.made_rows`·`made_count`)도 팀으로 올린 옛 개인 이슈를 빼고 새 번호 한 행만 보인다(이슈 #20404)."""
    old, new = new_issue(conn, "sso 연계"), new_issue(conn, "sso 연계")
    assert tracker.made_count(conn, "sso") == 2
    _seal(conn, old, new)
    assert [r["id"] for r in tracker.made_rows(conn, q="sso")["rows"]] == [new]
    assert tracker.made_count(conn, "sso") == 1 and tracker.made_count(conn, "sso", state="done") == 0


# ── 받은 곳 — 사람 몫·머지 큐로 넘긴 인계(이슈 #20416) ─────────────────────────

def _handoff(conn, text, done_at=AT):
    iid = new_issue(conn, "넘긴 이슈")
    tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue SET state='done', end_kind='인계', done_at=? WHERE id=?", (done_at, iid))
    conn.commit()
    return iid


def _mr(conn, iid, state, created):
    conn.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES (?,?,?,?,?)",
                 (iid, f"b{iid}", state, created, created))
    conn.commit()


@pytest.mark.parametrize("text", [
    "[인계] develop 대조 최종본을 리포트 묶음에 실었다 — 팀 디스코드 게시는 사용자 몫(결정 1750.1)",   # 운영 #1750
    "[인계] 담당자 이관(09-29 사용자). 고객 몫=.corsfix JAR",                                          # 운영 #720
    "[인계] 공지 발송 " + donefacts.HUMAN_MARK,                                                       # issue-close --to 사람
])
def test_receivers_reads_human_handoff(conn, text):
    iid = _handoff(conn, text)
    assert donefacts.receivers(conn, [iid]) == {iid: donefacts.RECV_HUMAN}
    assert donefacts.unknown_handoffs(conn, TODAY) == []


def test_receivers_merge_queue_counts_only_live_request_before_close(conn):
    landed = _handoff(conn, "[인계] 큐 1711 재등록. 배포·라이브 확인은 잔여 회차로")              # 운영 #1975
    _mr(conn, landed, "failed", "2026-12-06T08:00:00")
    _mr(conn, landed, "merged", "2026-12-06T08:50:00")
    dead = _handoff(conn, "[인계] 큐 등록")
    _mr(conn, dead, "failed", "2026-12-06T08:00:00")
    late = _handoff(conn, "[인계] 나머지는 다음에")
    _mr(conn, late, "merged", "2026-12-06T10:00:00")               # 닫은 뒤 올린 요청은 이 인계를 받지 않았다
    assert donefacts.receivers(conn, [landed, dead, late]) == {landed: donefacts.RECV_MERGE}
    assert donefacts.unknown_handoffs(conn, TODAY) == [dead, late]


def test_unknown_handoffs_skips_followup_archived_and_other_ends(conn):
    named = _handoff(conn, "[인계] 나머지는 #1 에 넘김")
    got = new_issue(conn, "받는 이슈")
    conn.execute("UPDATE issue_log SET text=? WHERE issue_id=?", (f"[인계] 나머지는 #{got} 에 넘김", named))
    kept = _handoff(conn, "[인계] 그냥 닫음")
    conn.execute("UPDATE issue SET archived_until='2099-01-01' WHERE id=?", (kept,))
    lost = _handoff(conn, "[인계] 어디로 갔는지 안 적음")
    conn.commit()
    assert donefacts.unknown_handoffs(conn, TODAY) == [lost]


def test_recv_mark_human_and_number():
    assert donefacts.recv_mark("사람") == donefacts.HUMAN_MARK and donefacts.HUMAN_PAT.search(donefacts.HUMAN_MARK)
    assert donefacts.recv_mark("20200") == "(받은 이슈 #20200)"
