"""맡길 거리 모델(이슈 #1228) — 머리 가르기·나이·큐 순서·세 묶음·덩어리·묶음 이슈 내용(Task 1),
모집단·세션 경계·`build`(Task 2), 묶음 쓰기(Task 3)."""
import datetime as dt

import pytest

import delegate_model as dm
import steward
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _r(iid, title="t", *, size="S", owner="", hint="", prio="normal", tags="", due=None,
       created="2026-10-15T09:00:00"):
    return {"id": iid, "title": title, "size": size, "owner": owner, "owner_hint": hint, "prio": prio,
            "tags": tags, "due": due, "created": created, "state": "open", "parent_id": None, "body": ""}


def test_tag_human_is_steward_value():
    assert dm.TAG_HUMAN == steward.TAG_HUMAN == "정리자:사람"


def test_split_head():
    assert dm.split_head("배치 게이트 빨강 — wpack-fresh · x") == ("배치 게이트 빨강", "wpack-fresh · x")
    assert dm.split_head("a — b — c") == ("a", "b — c")
    assert dm.split_head("결정 파서가 읽는다") == ("", "결정 파서가 읽는다")
    assert dm.split_head(" — 뒤만") == ("", " — 뒤만")
    assert dm.split_head("앞만 — ") == ("", "앞만 — ")


def test_age_days_is_local_date_difference():
    today = dt.date(2026, 10, 20)
    assert dm.age_days("2026-10-15T23:59:00", today) == 5
    assert dm.age_days("2026-10-20T00:01:00", today) == 0
    assert dm.age_days("2026-10-21T08:00:00", today) == 0      # 시계가 앞선 행도 음수가 아니다
    assert dm.age_days("", today) is None and dm.age_days("x", today) is None


def test_queue_key_matches_queue_order():
    rows = [_r(1, created="2026-10-01T00:00:00"), _r(2, prio="high", created="2026-10-10T00:00:00"),
            _r(3, due="2026-10-30"), _r(4, due="2026-10-25"), _r(5, prio="low", created="2026-09-01T00:00:00")]
    assert [r["id"] for r in sorted(rows, key=dm.queue_key)] == [2, 4, 3, 1, 5]


def test_classify():
    assert dm.classify(_r(1, tags="관제소,정리자:사람", owner="claude")) == "tidy"     # 결정 42
    assert dm.classify(_r(2, size="M", owner="claude")) == "queue"                      # 결정 1·41
    assert dm.classify(_r(3)) == "ready"
    assert dm.classify(_r(4, hint="me")) == "other"                                      # 판정 ①(결정 63)
    assert dm.classify(_r(5, owner="me")) == "other"
    assert dm.classify(_r(6, size=None)) == "other" and dm.classify(_r(7, size="L")) == "other"
    # 확정 안 된 선행 제안이 있으면 어느 묶음이든 「그 밖」이다(이슈 #20619)
    for r in (_r(10), _r(11, size="M", owner="claude"), _r(12, tags="정리자:사람")):
        assert dm.classify({**r, "proposed": [3]}) == "other" and dm.classify({**r, "proposed": []}) != "other"
    assert dm.classify(_r(8, hint="drop")) == "ready" and dm.classify(_r(9, hint="claude")) == "ready"


def test_group_ready_needs_three_and_orders_chunks():
    h = "배치 게이트 빨강 — "
    rows = ([_r(i, h + f"x{i}", created=f"2026-10-1{i}T00:00:00") for i in (1, 2, 3)]
            + [_r(i, f"짧은 — y{i}", created=f"2026-10-0{i - 3}T00:00:00") for i in (4, 5, 6, 7)]
            + [_r(8, "둘 — a"), _r(9, "둘 — b"), _r(10, "머리 없음", created="2026-09-01T00:00:00")])
    chunks, singles = dm.group_ready(rows)
    assert [c["head"] for c in chunks] == ["짧은", "배치 게이트 빨강"]                   # 큰 것 먼저
    assert [r["id"] for r in chunks[0]["rows"]] == [4, 5, 6, 7]
    assert [r["id"] for r in singles] == [10, 8, 9]                                     # 둘짜리는 낱건, 큐 순서


def test_group_ready_tie_by_first_row_queue_order():
    rows = [_r(i, f"나중 — {i}", created="2026-10-10T00:00:00") for i in (1, 2, 3)] + \
           [_r(i, f"먼저 — {i}", created="2026-10-01T00:00:00") for i in (4, 5, 6)]
    assert [c["head"] for c in dm.group_ready(rows)[0]] == ["먼저", "나중"]


def test_tidy_order_high_then_recent():
    rows = [_r(1, created="2026-10-01T00:00:00"), _r(2, created="2026-10-19T00:00:00"),
            _r(3, prio="high", created="2026-09-01T00:00:00"), _r(4, created="2026-10-19T00:00:00")]
    assert [r["id"] for r in dm.tidy_order(rows)] == [3, 4, 2, 1]


def test_hint_summary():
    rows = [_r(1, hint="drop"), _r(2, hint="claude"), _r(3, hint="drop"), _r(4)]
    assert dm.hint_label(rows[3]) == "제안 없음"
    assert dm.hint_summary(rows) == "안 함 2 · 클로드 1 · 제안 없음 1"


def test_bundle_fields():
    rows = [_r(1094, "배치 게이트 빨강 — wpack-fresh · a", tags="관제소,배치,watchdog"),
            _r(1134, "배치 게이트 빨강 — gradle · b", tags="배치,관제소", prio="high"),
            _r(1187, "배치 게이트 빨강 — node · c", tags="관제소,배치")]
    f = dm.bundle_fields("배치 게이트 빨강", rows)
    assert f["title"] == "배치 게이트 빨강 3건 묶음"
    assert f["body"].splitlines()[:3] == ["- #1094 wpack-fresh · a", "- #1134 gradle · b", "- #1187 node · c"]
    assert all(s in f["body"] for s in dm.BUNDLE_STEPS)
    assert f["tags"] == "관제소,배치,묶음" and f["prio"] == "high"
    assert dm.parse_bundle_ids(f["body"]) == [1094, 1134, 1187]
    assert dm.parse_bundle_ids("본문\n- #12 a\n  - #13 들여쓴 줄은 아니다\n-#14 붙은 것도 아니다") == [12]


# ── Task 2: 모집단·세션 경계·build ────────────────────────────────────────────

import sessionlist  # noqa: E402
from test_flow import NOW, _sess  # noqa: E402


def _mk(c, title, *, web=False, **kw):
    kw.setdefault("size", "S")
    if web:
        tracker.set_src("web", "t")
    try:
        return tracker.create(c, title, **kw)
    finally:
        if web:
            tracker.clear_src()


def _sessions(monkeypatch, srows=(), note=""):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: ((list(srows), [], 0), note))


def _ids(rows):
    return sorted(r["id"] for r in rows)


def test_population_filters(conn):
    keep = _mk(conn, "남는다")
    _mk(conn, "기다림", tags="관제소,wait:merge")
    _mk(conn, "묶음 이슈", tags="묶음")
    _mk(conn, "자동 수리 이슈", tags=f"CI,{tracker.REPAIR_TAG}")      # 기계가 연 수리 일이라 맡길 거리가 아니다(이슈 #20277)
    doing = _mk(conn, "진행"); tracker.update(conn, doing, state="doing")
    arch = _mk(conn, "보관"); assert tracker.archive(conn, arch, "2999-01-01")
    _mk(conn, "조각", kind="idea")
    assert _ids(dm.population(conn)) == [keep]
    assert _ids(dm.population(conn, busy={keep})) == []


def test_population_parent_rules(conn):                       # 판정 ③(결정 11)
    p_done = _mk(conn, "끝난 판"); tracker.update(conn, p_done, state="done")
    free = _mk(conn, "끝난 판의 자식", parent_id=p_done)
    p_open = _mk(conn, "도는 판")
    bound = _mk(conn, "다음 판", parent_id=p_open)
    got = _ids(dm.population(conn))
    assert free in got and p_open in got and bound not in got


def test_population_confirmed_open_blocker_only(conn):          # 결정 12
    a = _mk(conn, "선행"); b = _mk(conn, "확정 선행에 걸림"); x = _mk(conn, "제안 선행만")
    tracker.add_dep(conn, b, a)
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES (?,?,?,1)", (x, a, "2026-10-20T00:00:00"))
    conn.commit()
    got = _ids(dm.population(conn))
    assert b not in got and x in got and a in got
    tracker.update(conn, a, state="done")
    assert b in _ids(dm.population(conn))                        # 결정 48 — 선행이 닫히면 돌아온다


def test_build_groups_and_counts(conn, monkeypatch):
    _sessions(monkeypatch)
    q = _mk(conn, "위임 큐 M", size="M", owner="claude", web=True)
    s1, s2, s3 = (_mk(conn, f"배치 게이트 빨강 — {i}") for i in range(3))
    me_hint = _mk(conn, "배치 게이트 빨강 — 내가"); tracker.set_owner_hint(conn, me_hint, "me")
    t = _mk(conn, "정리할 일", size="L", tags="정리자:사람", owner="claude", web=True)
    o1 = _mk(conn, "크기 없음 조각", kind="idea"); o2 = _mk(conn, "직접", owner="me", web=True)
    m = dm.build(conn, now=NOW)
    assert [r["id"] for r in m["queue"]] == [q]
    assert [c["head"] for c in m["chunks"]] == ["배치 게이트 빨강"] and _ids(m["chunks"][0]["rows"]) == [s1, s2, s3]
    # 담당 직접(o2)은 이슈 목록 몫이라 「그 밖」에서 걷혀 `direct` 로 센다(#20152) — 분류 제안 「내가」(me_hint)는 남는다
    assert _ids(m["tidy"]) == [t] and me_hint in _ids(m["other"]) and o2 not in _ids(m["other"]) and o1 not in _ids(m["other"])
    assert m["counts"] == {"ready": 4, "tidy": 1, "other": 1, "total": 6, "direct": 1} and m["sess"] == "ok"
    assert m["queue_n"] == 2 and m["archived_n"] == 0            # 위임 큐 = owner claude 대기 전부(정리 행 t 포함, today 카드와 같은 수)


def test_proposed_blocker_goes_to_other_until_it_is_settled(conn, monkeypatch):
    """확정 안 된 선행 제안이 있는 이슈는 「그 밖」이다(이슈 #20619) — 그 선행이 끝났거나 제안을 지우면 제 묶음으로 돌아온다."""
    _sessions(monkeypatch)
    a, b = _mk(conn, "먼저 할 일", size="M"), _mk(conn, "뒤에 할 일")
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES (?,?,?,1)", (b, a, "2026-10-20T00:00:00"))
    conn.commit()
    m = dm.build(conn, now=NOW)
    assert [r["proposed"] for r in m["other"] if r["id"] == b] == [[a]] and b not in _ids(m["singles"])
    assert dm.shown_ids(conn, now=NOW) == {a, b} and m["counts"]["total"] == 2
    tracker.confirm_dep(conn, b, a)                              # 확정하면 선행이 막으니 이 화면에서 빠진다
    assert dm.shown_ids(conn, now=NOW) == {a}
    conn.execute("UPDATE issue_dep SET proposed=1")
    tracker.update(conn, a, state="done")
    assert _ids(dm.build(conn, now=NOW)["singles"]) == [b]


def test_shown_ids_follow_the_session_boundary(conn, monkeypatch):
    """할 일 화면의 수가 이 화면과 같게 — 끊긴 회차는 둘 다 빠지고, 세션 상태를 못 읽으면 경계 없이 센다."""
    a, b = _mk(conn, "끊긴 회차"), _mk(conn, "멀쩡함")
    _sessions(monkeypatch, [_sess(a, "wait", "relaunch", bg="abcd1234ffff0000")])
    assert dm.shown_ids(conn, now=NOW) == {b} and dm.build(conn, now=NOW)["counts"]["total"] == 1
    now_of = dm.session_state(conn, now=NOW)["now_of"]
    monkeypatch.setattr(dm, "session_state", lambda *x, **k: 1 / 0)
    assert dm.shown_ids(conn, now=NOW) == {a, b}
    # 흐름을 이미 모은 쪽(할 일 조각)은 경계를 건넨다 — 다시 모으지 않는다. 빈 경계도 건넨 것이다
    assert dm.shown_ids(conn, now_of=now_of) == {b} and dm.shown_ids(conn, now_of={}) == {a, b}


def test_other_drops_direct(conn, monkeypatch):                     # #20152 판 1 계획이 정한 것 8
    _sessions(monkeypatch)
    d1 = _mk(conn, "직접 하나", owner="me", web=True)
    d2 = _mk(conn, "직접 둘", size="M", owner="me", web=True)
    u = _mk(conn, "담당 미정 M", size="M")
    f = _mk(conn, "가나은행 현장", owner="me", tags="기술지원", web=True)   # 기술지원은 「내가 할 일」에 안 서니 남는다
    s = _mk(conn, "조수 창", size="M", owner="me", tags="조수", web=True)  # 조수도 같다(`flow.tab_key` 의 `sec`, 최종 리뷰 5)
    m = dm.build(conn, now=NOW)
    assert _ids(m["other"]) == sorted([u, f, s]) and d1 not in _ids(m["other"]) and d2 not in _ids(m["other"])
    assert m["counts"]["direct"] == 2
    assert m["counts"]["other"] == 3 and m["counts"]["total"] == m["counts"]["ready"] + m["counts"]["tidy"] + 3


def test_build_excludes_stalled_open_issue(conn, monkeypatch):     # 결정 39
    a = _mk(conn, "끊긴 회차"); b = _mk(conn, "멀쩡함")
    _sessions(monkeypatch, [_sess(a, "wait", "relaunch", bg="abcd1234ffff0000")])
    m = dm.build(conn, now=NOW)
    assert a not in _ids(m["singles"]) and b in _ids(m["singles"])


def test_build_pending_keeps_rows_and_marks_state(conn, monkeypatch):   # Review Focus 1
    a = _mk(conn, "끊긴 회차")
    _sessions(monkeypatch, [], sessionlist.PENDING)
    m = dm.build(conn, now=NOW)
    assert m["sess"] == "pending" and a in _ids(m["singles"])


def test_running_bundle_line(conn, monkeypatch):                    # 결정 47
    _sessions(monkeypatch)
    a, b = _mk(conn, "원래 1"), _mk(conn, "원래 2")
    bid = _mk(conn, "x 2건 묶음", tags="관제소,묶음")
    tracker.update(conn, bid, state="doing")
    tracker.add_dep(conn, a, bid); tracker.add_dep(conn, b, bid); tracker.update(conn, b, state="done")
    tracker.add_session(conn, bid, "t1")
    (line,) = dm.running_bundles(conn, {}, "ok")
    assert line["id"] == bid and line["left"] == 1 and line["kind"] == "wait" and line["at"]
    assert dm.running_bundles(conn, {bid: "run"}, "ok")[0]["kind"] == "run"
    assert dm.running_bundles(conn, {bid: "stall"}, "ok")[0]["kind"] == "stall"
    assert dm.running_bundles(conn, {}, "pending")[0]["kind"] == "pending"
    tracker.update(conn, bid, state="done")
    assert dm.running_bundles(conn, {}, "ok") == []


# ── Task 3: 묶음 쓰기 ────────────────────────────────────────────────────────

def test_add_deps_is_all_or_nothing(conn):                      # Review Focus 2
    a, b, dep = _mk(conn, "a"), _mk(conn, "b"), _mk(conn, "dep")
    assert tracker.add_deps(conn, [a, b], dep) is None
    assert {r[0] for r in conn.execute("SELECT issue_id FROM issue_dep WHERE dep_id=?", (dep,))} == {a, b}
    done = _mk(conn, "닫힌 선행"); tracker.update(conn, done, state="done")
    c = _mk(conn, "c")
    assert tracker.add_deps(conn, [c, a], done).startswith(f"#{c}:")
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (done,)).fetchone()[0] == 0


def test_create_bundle_idea_is_claude_owned_idea(conn):
    rows = [{"id": i, "title": f"머리 — {i}", "tags": "관제소", "prio": "normal"} for i in (1, 2, 3)]
    tracker.set_src("web", "t")
    try:
        bid = dm.create_bundle_idea(conn, "머리", rows)
    finally:
        tracker.clear_src()
    row = tracker.get(conn, bid)
    assert row["kind"] == "idea" and row["owner"] == "claude" and row["title"] == "머리 3건 묶음"
    assert "묶음" in row["tags"].split(",") and row["size"] in (None, "")


def test_attach_bundle_promotes_links_and_hides_originals(conn, monkeypatch):
    _sessions(monkeypatch)
    ids = [_mk(conn, f"머리 — {i}") for i in range(3)]
    tracker.set_src("web", "t")
    try:
        bid = dm.create_bundle_idea(conn, "머리", [tracker.get(conn, i) for i in ids])
    finally:
        tracker.clear_src()
    tracker.update(conn, bid, state="doing")                     # 발사가 _mark_doing 한 상태
    assert dm.attach_bundle(conn, bid, ids) is None
    row = tracker.get(conn, bid)
    assert row["kind"] == "normal" and row["size"] == "M"        # D3 — 승격이 M 을 채운다
    assert not set(ids) & {r["id"] for r in dm.population(conn)}
    assert dm.attach_bundle(conn, bid, ids) == "묶음 조각이 아니다"


# ── 리뷰 반영(Minor): 「보관 중 N건」은 돌아오면 이 화면에 설 이슈만 ─────────────

def test_archived_count_uses_population_rules(conn, monkeypatch):
    _sessions(monkeypatch)
    plain = _mk(conn, "보관 낱건"); assert tracker.archive(conn, plain, "2999-01-01")
    w = _mk(conn, "보관 기다림", tags="wait:merge"); assert tracker.archive(conn, w, "2999-01-01")
    p = _mk(conn, "도는 판")
    child = _mk(conn, "보관 다음 판", parent_id=p); assert tracker.archive(conn, child, "2999-01-01")
    assert _ids(dm.population(conn, archived=True)) == [plain]
    assert dm.build(conn, now=NOW)["archived_n"] == 1
