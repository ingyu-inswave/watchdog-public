"""조각·조정 이슈가 발사 큐·맡길 거리·AI 분류·브리핑·승인 대기열로 새는 길(이슈 #841 최종 리뷰 I-1).

조각(부모가 태그 `조정` 을 단 이슈)은 `issue-new --parent` 로 만들면 담당(owner)이 빈 값이라 분류 칩이 「미판정」이다.
일반 이슈의 미판정 길이 조각과 조정 이슈에도 그대로 열려 있었다.

- 사람이 「클로드」를 확정하면 승인 대기열(`launch_queue` — tick 의 `batch.fill_launch_queue` 가 채운다)이 그 조각을
  `coord.launch_gate` 없이 띄웠다 — 원장의 「대기」 확인도, 원장의 model·effort 도, 앞 조각의 머지 확인도 없이.
- 「안 함」은 조각을 사건 없이 절단으로 닫고, 조정 이슈에서는 계획 승인 결정까지 접었다.
- 09:00 AI 분류와 브리핑의 「새로 생긴 미판정」 목록이 조각을 후보로 셌다.

조각 판정은 `tracker.has_coord_tag`·`tracker.without_coord_clause` 한 벌이 정한다 — 부모의 태그가 쉼표로 쪼갠 원소 하나일
때만 조각이다(부분 문자열이 아니다). 여기서는 다섯 갈래(발사 큐·맡길 거리·「안 하고 닫기」·AI 분류·브리핑)가 같은 판정을
따르는지, 그리고 반대 면(일반 이슈, 부모가 일반 이슈인 이슈)이 그대로인지 함께 잰다."""
import pytest

import console  # noqa: F401 — 콘솔 import 가 플러그인 디렉터리(google)를 sys.path 에 얹는다(판 G)
import batch
import briefing
import coord
import delegate_model
import delegate_view
import issue_triage
import issues
import ledger
import repo_pick
import tracker

TABLE_HEAD = ("| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |\n"
              "|---|---|---|---|---|---|\n")
FAR_PAST, FAR_FUTURE = "1970-01-01T00:00:00", "2999-01-01T00:00:00"


def _mk(conn, title, **kw):
    """사람이 화면에서 만든 것처럼(web) 이슈를 만든다 — `owner="claude"` 는 web 출처만 확정 담당으로 받는다."""
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _confirm_claude(conn, iid):
    """사람이 화면에서 담당 「클로드」를 확정한 것 — `tracker.update(owner=…)`."""
    tracker.set_src("web", "POST /issues/<id>/owner")
    try:
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    return iid


def _tree(conn):
    """조정 이슈 하나(R)와 조각 둘(F1, F2)."""
    cid = _mk(conn, "큰 일", size="L", tags="조정")
    f1 = _mk(conn, "하위 이슈1", parent_id=cid)
    f2 = _mk(conn, "하위 이슈2", parent_id=cid)
    return cid, f1, f2


def _plan(conn, models=("sonnet·low", "sonnet·low"), deps=("—", "#{0}")):
    """원장까지 갖춘 조정 이슈와 조각 둘 — 조각 둘 다 합격선이 있고 원장 상태는 「대기」다."""
    cid = _mk(conn, "큰 일", size="L", tags="조정")
    ids = [_mk(conn, f"하위 이슈{i + 1}", parent_id=cid,
               body=issues.apply_scope("", f"하위 이슈{i + 1} 합격선")) for i in range(2)]
    lines = [f"| #{i} | 일 | {d.format(*ids)} | claude-home:a{n}.py | {m} | 대기 |"
             for n, (i, d, m) in enumerate(zip(ids, deps, models))]
    body = issues._apply_marked("", ledger.BEGIN, ledger.END, ledger.HEAD,
                                TABLE_HEAD + "\n".join(lines))
    tracker.update(conn, cid, body=body)
    return cid, ids


def _row(conn, iid):
    return dict(tracker.get(conn, iid))


# ── 1. 발사 큐(`launch_queue`) ────────────────────────────────────────────

def test_launch_queue_never_returns_a_fragment(conn):
    """조각은 담당이 claude 여도 큐에 안 든다. 일반 이슈(반대 면)와 부모가 일반 이슈인 이슈는 그대로 든다."""
    cid, f1, f2 = _tree(conn)
    for f in (f1, f2):
        _confirm_claude(conn, f)
    plain = _confirm_claude(conn, _mk(conn, "일반"))
    parent = _mk(conn, "일반 부모")
    kid = _confirm_claude(conn, _mk(conn, "일반 부모의 후속", parent_id=parent))
    assert tracker.triage_chip(_row(conn, f1), [], [])[0] == "ready", "하위 이슈가 큐 칩 조건은 갖췄다 — 막는 것은 하위 이슈 판정뿐이다"
    assert [r["id"] for r in tracker.launch_queue(conn, limit=10)] == [plain, kid]


def test_a_fragment_the_queue_skips_does_not_use_up_the_limit(conn):
    """거르는 일은 `limit` 을 세기 전이다 — 조각이 더 오래됐어도 일반 이슈가 limit 안으로 들어온다."""
    cid, f1, f2 = _tree(conn)                      # 조각이 먼저 만들어졌다(큐는 오래된 것부터)
    for f in (f1, f2):
        _confirm_claude(conn, f)
    p1 = _confirm_claude(conn, _mk(conn, "일반1"))
    p2 = _confirm_claude(conn, _mk(conn, "일반2"))
    assert [r["id"] for r in tracker.launch_queue(conn, limit=2)] == [p1, p2]
    assert [r["id"] for r in tracker.launch_queue(conn, limit=1)] == [p1]


def test_a_fragment_stays_out_of_the_queue_when_its_parent_tag_is_one_of_several(conn):
    """부모의 태그가 여럿 중 하나여도 조각이다(쉼표 원소 일치). `조정X`·`x조정` 처럼 이름만 비슷한 태그의 자식은 조각이 아니다."""
    multi = _mk(conn, "여럿", size="L", tags="a,조정,b")
    f_multi = _confirm_claude(conn, _mk(conn, "여럿의 하위 이슈", parent_id=multi))
    lookalike = _mk(conn, "닮은 태그", size="L", tags="조정X,x조정")
    kid = _confirm_claude(conn, _mk(conn, "닮은 태그의 자식", parent_id=lookalike))
    assert [r["id"] for r in tracker.launch_queue(conn, limit=10)] == [kid]
    assert f_multi not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_the_batch_queue_cannot_launch_a_fragment_the_gate_refuses(conn, _isolate_dispatch_run_claude):
    """리뷰 재현 — 조각을 사람이 「클로드」로 확정하면 승인 대기열(tick 의 `batch.fill_launch_queue`)이 `launch_gate` 없이
    띄웠다. 앞 조각(F1)이 닫혔어도 머지 요청이 대기 중이라 게이트는 F2 를 거절하는데(사용자 결정 2), 대기열은 F2 를
    띄웠다. 반대 면: 같은 조각은 `coord-launch` 로 원장의 model·effort 로 뜬다."""
    cid, (f1, f2) = _plan(conn)
    tracker.add_dep(conn, f2, f1)
    for f in (f1, f2):
        _confirm_claude(conn, f)
    tracker.update(conn, f1, state="done")
    tracker.merge_req_create(conn, f1, "feat/f1", "claude-test green")
    ok, why, *_ = coord.launch_gate(conn, f2)
    assert not ok and "머지 안 됨" in why, why
    assert batch.fill_launch_queue() == (0, "")
    assert _isolate_dispatch_run_claude == [], "배치가 하위 이슈를 띄웠다"
    assert tracker.get(conn, f2)["state"] == "open"
    # 반대 면 — 앞 조각이 머지돼 게이트를 통과하는 조각은 coord-launch 로 원장의 model·effort 로 뜬다
    tracker.merge_req_mark(conn, tracker.merge_reqs_for(conn, f1)[-1]["id"], "merged", "abc")
    code, obj = issues.handle_coord_launch_api(f2, "")
    assert code == 200, obj
    assert [(kw["model"], kw["effort"]) for _a, kw in _isolate_dispatch_run_claude] == [("sonnet", "low")]


def test_the_batch_queue_still_launches_an_ordinary_issue(conn, monkeypatch, _isolate_dispatch_run_claude):
    """반대 면 — 조각이 큐에서 빠져도 일반 이슈는 같은 배치에서 뜬다(세션 수 조회는 됐다 — 실패면 안 뜬다)."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    cid, (f1, f2) = _plan(conn, deps=("—", "—"))
    for f in (f1, f2):
        _confirm_claude(conn, f)
    plain = _confirm_claude(conn, _mk(conn, "일반"))
    n, msg = batch.fill_launch_queue()
    assert n == 1 and msg.startswith(f"#{plain} launched")
    assert len(_isolate_dispatch_run_claude) == 1
    assert tracker.get(conn, plain)["state"] == "doing"
    assert [tracker.get(conn, f)["state"] for f in (f1, f2)] == ["open", "open"]


# ── 2. 맡길 거리(목록·홈 판정 칸의 자리, 이슈 #20619) ────────────────────

def _offered(conn):
    """맡길 거리에 서는 번호(네 갈래 전부)."""
    parts, _direct = delegate_model.split_population(conn)
    return {r["id"] for rows in parts.values() for r in rows}


def _small_tree(conn):
    """크기 S 라 걸러지지 않으면 「바로 맡길 수 있음」에 「맡기기」가 선다 — 조정 이슈, 조각 둘, 일반 이슈."""
    cid = _mk(conn, "큰 일", size="S", tags="조정")
    return cid, _mk(conn, "하위 이슈1", parent_id=cid, size="S"), _mk(conn, "하위 이슈2", parent_id=cid, size="S"), _mk(conn, "일반", size="S")


@pytest.fixture
def places_open(monkeypatch):
    """저장소 판정으로 막히는 일이 없게 한다 — 막히면 「맡기기」가 없는 까닭이 조각 판정이 아니어도 통과한다."""
    monkeypatch.setattr(repo_pick, "blocked", lambda place: "")


def test_the_delegate_screen_leaves_fragments_to_the_open_coordination_issue(conn, places_open):
    cid, f1, f2, plain = _small_tree(conn)
    assert not {f1, f2} & _offered(conn)
    assert not {f1, f2} & delegate_view.givable(conn, {f1, f2, plain})
    assert plain in delegate_view.givable(conn, {f1, f2, plain})       # 반대 면


def test_the_delegate_screen_does_not_offer_the_coordination_issue(conn, places_open):
    """조정 이슈는 이슈 조정자가 맡는다 — 옛 목록은 판정 칸을 세우지 않았다."""
    cid, f1, f2, plain = _small_tree(conn)
    assert _offered(conn) == {plain}
    assert delegate_view.givable(conn, {cid, plain}) == {plain}


def test_the_delegate_screen_does_not_offer_fragments_left_after_the_coordination_issue_closed(conn, places_open):
    """조정 이슈가 닫혀도 조각은 조각이다 — 원장·앞 조각 머지를 보는 `coord.launch_gate` 를 거치지 않는 「맡기기」가 서면 안 된다."""
    cid, f1, f2, plain = _small_tree(conn)
    tracker.update(conn, cid, state="done", end_kind="완료")
    assert _offered(conn) == {plain}
    assert delegate_view.givable(conn, {f1, f2, plain}) == {plain}


@pytest.mark.parametrize("which", ["fragment of an open coordination issue", "coordination issue",
                                   "fragment of a closed coordination issue"])
def test_give_refuses_the_coordination_tree_and_launches_nothing(conn, places_open, _isolate_dispatch_run_claude, which):
    """「맡기기」는 낡은 탭·재생 요청으로도 닿는다 — 화면에서만 빼면 숨은 경로다."""
    cid, f1, f2, plain = _small_tree(conn)
    if which == "fragment of a closed coordination issue":
        tracker.update(conn, cid, state="done", end_kind="완료")
    iid = cid if which == "coordination issue" else f1
    code, _body, loc = delegate_view.handle_give(iid, {"token": ["tok"]})
    assert (code, loc) == (409, "")
    assert _isolate_dispatch_run_claude == []
    assert tracker.get(conn, iid)["state"] == "open"


# ── 3. 「안 하고 닫기」(`handle_state` withdraw) ─────────────────────────

def _snapshot(conn, iid):
    row = _row(conn, iid)
    return (row["state"], row["owner"], row["end_kind"], row["tags"], row["updated"],
            len(tracker.logs(conn, iid)), len(tracker.unanswered_decisions(conn, iid)))


def _drop(iid):
    return issues.handle_state(iid, {"state": ["done"], "end": ["절단"], "was": ["open"], "withdraw": ["1"]})


@pytest.mark.parametrize("which", ["fragment", "coordination issue"])
def test_the_coordination_tree_refuses_the_drop_close_and_nothing_is_written(conn, which):
    """조정 이슈에서 「안 하고 닫기」는 이슈를 닫고 계획 승인 결정(결정 재개)까지 접는다 — 409 이고 결정은 열려 있다."""
    cid, f1, f2 = _tree(conn)
    iid = f1 if which == "fragment" else cid
    tracker.add_decision(conn, iid, title="열린 결정", body="b")
    before = _snapshot(conn, iid)
    code, body, _loc = _drop(iid)
    assert code == 409 and "이슈 조정자" in body
    assert _snapshot(conn, iid) == before
    assert before[-1] == 1 and before[0] == "open"


def test_a_tag_that_only_looks_like_the_coordination_tag_is_not_refused(conn):
    """판정은 쉼표 원소 일치다 — 부모 태그가 `조정X` 이면 그 자식은 조각이 아니라 일반 이슈다."""
    parent = _mk(conn, "닮은 태그", size="L", tags="조정X")
    kid = _mk(conn, "자식", parent_id=parent)
    assert _drop(kid)[0] == 200
    assert tracker.get(conn, kid)["end_kind"] == "절단"


# ── 4. AI 분류 후보 · 브리핑 미판정 ─────────────────────────────────────

def test_ai_triage_candidates_skip_fragments_and_coordination_issues(conn):
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    parent = _mk(conn, "일반 부모")
    kid = _mk(conn, "일반 부모의 후속", parent_id=parent)
    got = sorted(r["id"] for r in issue_triage.candidates(conn))
    assert got == sorted([plain, parent, kid]), got
    assert not {cid, f1, f2} & set(got)


def test_ai_triage_candidates_limit_counts_only_candidates(conn):
    """거르는 일이 `LIMIT` 앞이다 — 조각이 앞서 만들어졌어도 limit 안에 일반 이슈가 들어온다."""
    cid, f1, f2 = _tree(conn)
    p1, p2 = _mk(conn, "일반1"), _mk(conn, "일반2")
    assert [r["id"] for r in issue_triage.candidates(conn, limit=2)] == [p1, p2]


def test_the_briefing_untriaged_list_skips_fragments_and_coordination_issues(conn):
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    parent = _mk(conn, "일반 부모")
    kid = _mk(conn, "일반 부모의 후속", parent_id=parent)
    got = sorted(r["id"] for r in briefing._untriaged_new_rows(conn, FAR_PAST, FAR_FUTURE))
    assert got == sorted([plain, parent, kid]), got


# ── 5. 판정 한 벌 ────────────────────────────────────────────────────────

TAG_CASES = ["조정", "조정,x", "x,조정", "x,조정,y", "조정X", "x조정", "조정 ", " 조정", "", "x,y"]


@pytest.mark.parametrize("tags", TAG_CASES)
def test_the_tag_predicate_agrees_with_coord_is_coord(conn, tags):
    """`tracker.has_coord_tag` 와 `coord.is_coord` 는 같은 판정이다 — 갈라지면 화면이 조각이라 부르는 이슈를 발사 길이 일반
    이슈로 본다. 값이 없는 행도 같다."""
    assert tracker.has_coord_tag(tags) == coord.is_coord({"tags": tags})
    assert tracker.has_coord_tag(None) is False and coord.is_coord(None) is False and coord.is_coord({}) is False


@pytest.mark.parametrize("tags", TAG_CASES)
def test_the_sql_clause_agrees_with_the_python_predicate(conn, tags):
    """SQL 절(`without_coord_clause`)이 파이썬 판정과 같은 이슈를 고른다. 저장 때 태그가
    정규화되므로(`norm_tags`) 공백 변형은 행에 직접 써서 잰다 — LIKE '%조정%' 라면 `조정X`·`x조정` 에서 갈린다."""
    parent = tracker.create(conn, "부모", size="L", tags="x")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tags, parent))
    conn.commit()
    kid = tracker.create(conn, "자식", size="M", parent_id=parent)
    tagged = tracker.has_coord_tag(tags)                       # 부모가 조정 이슈인가
    frag_sql, frag_args = tracker.without_coord_clause()
    both_sql, both_args = tracker.without_coord_clause(coords=True)
    kept_f = {r[0] for r in conn.execute("SELECT id FROM issue_task WHERE 1=1" + frag_sql, frag_args)}
    kept_b = {r[0] for r in conn.execute("SELECT id FROM issue_task WHERE 1=1" + both_sql, both_args)}
    assert (kid in kept_f) == (not tagged)                     # 조각만 거른다 — 조정 이슈 자신은 그대로
    assert parent in kept_f
    assert (kid in kept_b) == (not tagged)
    assert (parent in kept_b) == (not tagged)                  # coords=True 면 조정 이슈 자신도 거른다
