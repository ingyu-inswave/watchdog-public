"""조각·조정 이슈가 판정 칸·AI 분류·브리핑·승인 대기열로 새는 길(이슈 #841 최종 리뷰 I-1).

조각(부모가 태그 `조정` 을 단 이슈)은 `issue-new --parent` 로 만들면 담당(owner)이 빈 값이라 분류 칩이 「미판정」이다.
일반 이슈의 미판정 길이 조각과 조정 이슈에도 그대로 열려 있었다.

- 목록·홈 행이 판정 칸(클로드/내가/안 함)을 그렸고, 사람이 「클로드」를 확정하면 승인 대기열(`launch_queue` —
  tick 의 `batch.fill_launch_queue` 가 채운다)이 그 조각을 `coord.launch_gate` 없이 띄웠다 — 원장의 「대기」
  확인도, 원장의 model·effort 도, 앞 조각의 머지 확인도 없이.
- 「안 함」은 조각을 사건 없이 절단으로 닫고, 조정 이슈에서는 계획 승인 결정까지 접었다.
- 09:00 AI 분류와 브리핑의 「새로 생긴 미판정」 목록이 조각을 후보로 셌다.

조각 판정은 `tracker.has_coord_tag`·`tracker.without_coord_clause`·`tracker.coord_parent_map` 한 벌이 정한다 — 부모의 태그가
쉼표로 쪼갠 원소 하나일 때만 조각이다(부분 문자열이 아니다). 여기서는 다섯 갈래(발사 큐·판정 칸 그리기·판정 처리·AI 분류·
브리핑)가 같은 판정을 따르는지, 그리고 반대 면(일반 이슈, 부모가 일반 이슈인 이슈)이 그대로인지 함께 잰다."""
import ast
import os

import pytest

import console  # noqa: F401 — 콘솔 import 가 플러그인 디렉터리(google)를 sys.path 에 얹는다(판 G)
import batch
import briefing
import coord
import issue_triage
import issues
import ledger
import today
import tracker
from helpers import module_sources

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
    """목록 판정 칸에서 사람이 「클로드」를 확정한 것 — `handle_row_verdict` 가 쓰는 `tracker.update(owner=…)` 다."""
    tracker.set_src("web", "POST /issues/<id>/verdict")
    try:
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    return iid


def _tree(conn):
    """조정 이슈 하나(R)와 조각 둘(F1, F2)."""
    cid = _mk(conn, "큰 일", size="L", tags="조정")
    f1 = _mk(conn, "조각1", parent_id=cid)
    f2 = _mk(conn, "조각2", parent_id=cid)
    return cid, f1, f2


def _plan(conn, models=("sonnet·low", "sonnet·low"), deps=("—", "#{0}")):
    """원장까지 갖춘 조정 이슈와 조각 둘 — 조각 둘 다 합격선이 있고 원장 상태는 「대기」다."""
    cid = _mk(conn, "큰 일", size="L", tags="조정")
    ids = [_mk(conn, f"조각{i + 1}", parent_id=cid,
               body=issues.apply_scope("", f"조각{i + 1} 합격선")) for i in range(2)]
    lines = [f"| #{i} | 일 | {d.format(*ids)} | claude-home:a{n}.py | {m} | 대기 |"
             for n, (i, d, m) in enumerate(zip(ids, deps, models))]
    body = issues._apply_marked("", ledger.BEGIN, ledger.END, ledger.HEAD,
                                TABLE_HEAD + "\n".join(lines))
    tracker.update(conn, cid, body=body)
    return cid, ids


def _row(conn, iid):
    return dict(tracker.get(conn, iid))


def _cell(html, iid):
    """그 이슈의 판정 칸 폼이 그려졌나 — `action` 이 `>` 로 끝나야 #1 이 #10 과 안 섞인다."""
    return f'action="/issues/{iid}/verdict">' in html


# ── 1. 발사 큐(`launch_queue`) ────────────────────────────────────────────

def test_launch_queue_never_returns_a_fragment(conn):
    """조각은 담당이 claude 여도 큐에 안 든다. 일반 이슈(반대 면)와 부모가 일반 이슈인 이슈는 그대로 든다."""
    cid, f1, f2 = _tree(conn)
    for f in (f1, f2):
        _confirm_claude(conn, f)
    plain = _confirm_claude(conn, _mk(conn, "일반"))
    parent = _mk(conn, "일반 부모")
    kid = _confirm_claude(conn, _mk(conn, "일반 부모의 후속", parent_id=parent))
    assert tracker.triage_chip(_row(conn, f1), [], [])[0] == "ready", "조각이 큐 칩 조건은 갖췄다 — 막는 것은 조각 판정뿐이다"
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
    f_multi = _confirm_claude(conn, _mk(conn, "여럿의 조각", parent_id=multi))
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
    assert _isolate_dispatch_run_claude == [], "배치가 조각을 띄웠다"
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


# ── 2. 판정 칸 그리기(목록·홈) ───────────────────────────────────────────

def test_issue_rows_draws_no_verdict_cell_for_a_fragment_but_a_pill(conn):
    """판정 칸 자리에 「조정 #C 조각」 알약이 선다. 호출자가 일괄 조회한 `coord_of` 를 넘겨 받는다(행마다 부모를 읽지 않는다)."""
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    rows = [_row(conn, i) for i in (f1, plain)]
    html = issues.issue_rows(rows, "tok", "/issues", coord_of=tracker.coord_parent_map(conn, [f1, plain]))
    assert not _cell(html, f1) and 'value="drop"' in html, "조각 칸은 없고 일반 이슈 칸은 있어야 한다"
    assert f"조정 #{cid} 조각" in html
    assert _cell(html, plain)
    assert html.count("조정 #") == 1                                # 알약은 조각에만


def test_issue_rows_draws_no_verdict_cell_for_a_coordination_issue_but_a_pill(conn):
    """조정 이슈 자신은 부모를 안 봐도 안다(자기 태그) — 지도 없이 불러도 칸이 없고 「조정 이슈」 알약이 선다."""
    cid, f1, f2 = _tree(conn)
    html = issues.issue_rows([_row(conn, cid)], "tok", "/issues")
    assert not _cell(html, cid) and 'name="verdict"' not in html
    assert "조정 이슈</span>" in html
    assert "조각</span>" not in html


def test_issue_rows_keeps_the_cell_for_an_untriaged_ordinary_row(conn):
    """반대 면 — 일반 미판정 행은 칸이 그대로 선다. 부모가 일반 이슈인 이슈도 지도에 안 들어가 칸이 선다."""
    parent = _mk(conn, "일반 부모")
    kid = _mk(conn, "일반 부모의 후속", parent_id=parent)
    plain = _mk(conn, "일반")
    ids = [parent, kid, plain]
    assert tracker.coord_parent_map(conn, ids) == {}
    html = issues.issue_rows([_row(conn, i) for i in ids], "tok", "/issues",
                             coord_of=tracker.coord_parent_map(conn, ids))
    for i in ids:
        assert _cell(html, i), i
    assert "조정 #" not in html and "조정 이슈" not in html


def test_the_pill_stands_only_where_the_cell_would_have(conn):
    """칸이 설 자리(열림·미판정·병합 모드 아님)에서만 알약으로 바뀐다 — 진행·완료 행에는 칸도 알약도 없다."""
    cid, f1, f2 = _tree(conn)
    tracker.update(conn, f1, state="doing")
    tracker.update(conn, f2, state="done", end_kind="완료")
    ids = [f1, f2]
    rows = [_row(conn, i) for i in ids]
    html = issues.issue_rows(rows, "tok", "/issues", coord_of=tracker.coord_parent_map(conn, ids))
    assert "조정 #" not in html and 'name="verdict"' not in html
    # 병합 모드도 칸을 안 그리는 모드다 — 알약 자리를 만들지 않는다
    open_frag = _mk(conn, "열린 조각", parent_id=cid)
    html = issues.issue_rows([_row(conn, open_frag)], "tok", "/issues", merge=True,
                             coord_of=tracker.coord_parent_map(conn, [open_frag]))
    assert "조정 #" not in html


def test_the_issue_list_page_draws_no_cell_for_fragments_or_the_coordination_issue(conn):
    """`/issues` — 펼친 보기(사슬을 접지 않는다)에서 조정 이슈와 조각 둘과 일반 이슈를 한 화면에 그린다."""
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    html = issues.render_issues_page("tok", expand=True)
    for i in (f1, f2):
        assert f'href="/issues/{i}"' in html and not _cell(html, i), i
    assert f'href="/issues/{cid}"' in html and not _cell(html, cid)
    assert _cell(html, plain)
    assert html.count(f"조정 #{cid} 조각") == 2 and html.count("조정 이슈</span>") == 1


def test_the_default_issue_list_folds_the_chain_to_the_coordination_issue_without_a_cell(conn):
    """기본 보기는 사슬당 한 행이라 대표가 조정 이슈 자신이다 — 거기에도 칸이 없다."""
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    html = issues.render_issues_page("tok")
    assert f'href="/issues/{cid}"' in html and not _cell(html, cid)
    assert _cell(html, plain)


def test_the_default_issue_list_shows_a_fragment_as_the_representative_without_a_cell(conn):
    """조정 이슈가 닫혔고 조각이 열려 있으면 대표 행은 가장 앞 조각이다 — 그 행에도 칸이 없고 「조정 #C 조각」 알약이 선다."""
    cid, f1, f2 = _tree(conn)
    tracker.update(conn, cid, state="done", end_kind="완료")
    html = issues.render_issues_page("tok")
    assert f'href="/issues/{f1}"' in html
    assert not _cell(html, f1)
    assert f"조정 #{cid} 조각" in html


def test_home_draws_no_cell_for_fragments_or_the_coordination_issue(conn):
    """홈(`/`)도 같은 `issue_rows` 로 그린다 — 긴급 절에 선 조정 이슈·조각에 칸이 없고 일반 긴급 이슈에는 있다."""
    cid = _mk(conn, "큰 일", size="L", tags="조정", kind="urgent")
    frag = _mk(conn, "조각", parent_id=cid, kind="urgent")
    plain = _mk(conn, "일반 긴급", kind="urgent")
    html = today._triage_cards("tok")
    assert f'href="/issues/{frag}"' in html and f'href="/issues/{cid}"' in html, "둘 다 그려지지 않으면 이 그물은 헛돈다"
    assert not _cell(html, frag) and not _cell(html, cid)
    assert _cell(html, plain)
    assert f"조정 #{cid} 조각" in html and "조정 이슈</span>" in html


def test_rendering_asks_the_parents_in_one_query_not_one_per_row(conn, monkeypatch):
    """행마다 `tracker.get` 으로 부모를 읽지 않는다 — 목록·홈은 행이 많다. 한 번 그릴 때 일괄 조회는 정확히 한 번이다."""
    cid = _mk(conn, "큰 일", size="L", tags="조정", kind="urgent")
    for n in range(6):
        _mk(conn, f"조각{n}", parent_id=cid, kind="urgent")
    seen = []
    real = tracker.coord_parent_map
    monkeypatch.setattr(tracker, "coord_parent_map", lambda c, ids: seen.append(sorted(ids)) or real(c, ids))
    monkeypatch.setattr(coord, "parent_coord", lambda *a, **k: pytest.fail("행마다 부모를 읽었다"))
    issues.render_issues_page("tok", expand=True)
    assert len(seen) == 1 and len(seen[0]) == 7, seen
    seen.clear()
    today._triage_cards("tok")
    assert len(seen) == 1 and len(seen[0]) == 7, seen


def test_every_issue_rows_caller_passes_the_coordination_map():
    """`issue_rows` 는 DB 를 안 읽는다 — 조각을 알아보는 재료(`coord_of`)는 호출자가 `tracker.coord_parent_map` 일괄 조회
    한 번으로 넘긴다. 새 호출자가 빠뜨리면 조각이 판정 칸을 다시 받는다(핸들러가 409 로 막아도 눌러서 안 되는 단추다).
    호출문을 AST 로 훑어 전부 `coord_of=` 를 싣는지 본다 — 훑기가 헛돌지 않게 호출 파일도 함께 못 박는다."""
    sites = []
    for path in module_sources():
        fn = os.path.basename(path)
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if name == "issue_rows":
                    sites.append((fn, node.lineno, {k.arg for k in node.keywords}))
    assert {fn for fn, _line, _kw in sites} == {"issues.py", "today.py"}, sites
    assert len(sites) >= 2, sites      # 상태별 미결·오늘 분류(상태별 완료 행 호출은 「완료」 줄로 접혔다, 이슈 #2344 판단 35)
    assert [(fn, line) for fn, line, kw in sites if "coord_of" not in kw] == []


def test_coord_parent_map_is_a_single_select(conn):
    cid, f1, f2 = _tree(conn)
    plain = _mk(conn, "일반")
    stmts = []
    conn.set_trace_callback(stmts.append)
    try:
        got = tracker.coord_parent_map(conn, [f1, f2, plain, cid])
    finally:
        conn.set_trace_callback(None)
    assert got == {f1: cid, f2: cid}
    assert len([s for s in stmts if s.lstrip().upper().startswith("SELECT")]) == 1, stmts
    assert tracker.coord_parent_map(conn, []) == {}


# ── 3. 판정 처리(`handle_row_verdict`) ──────────────────────────────────

def _snapshot(conn, iid):
    row = _row(conn, iid)
    return (row["state"], row["owner"], row["end_kind"], row["tags"], row["updated"],
            len(tracker.logs(conn, iid)), len(tracker.unanswered_decisions(conn, iid)))


def _post(iid, verdict):
    tracker.set_src("web", "판정 칸")
    try:
        return issues.handle_row_verdict(iid, {"verdict": [verdict]})
    finally:
        tracker.clear_src()


@pytest.mark.parametrize("verdict", ["claude", "me", "drop"])
def test_a_fragment_refuses_every_verdict_and_nothing_is_written(conn, verdict):
    """판정 칸은 낡은 탭·재생 요청으로도 닿는다 — 렌더만 끄면 숨은 경로다. 409 에 조정 이슈 번호가 있고 아무것도 안 쓴다
    (「안 함」이 치우던 미응답 결정까지)."""
    cid, f1, f2 = _tree(conn)
    tracker.add_decision(conn, f1, title="열린 결정", body="b")
    before = _snapshot(conn, f1)
    code, page, loc = _post(f1, verdict)
    assert code == 409 and loc == ""
    assert f"조각 #{f1} 은 조정 이슈 #{cid} 의 이슈 조정자가 띄운다 — 판정 칸을 쓰지 않는다" in page
    assert _snapshot(conn, f1) == before
    assert before[-1] == 1, "미응답 결정이 그대로 열려 있어야 한다"


@pytest.mark.parametrize("verdict", ["claude", "me", "drop"])
def test_a_coordination_issue_refuses_every_verdict_and_nothing_is_written(conn, verdict):
    """조정 이슈에서 「안 함」은 이슈를 닫고 계획 승인 결정(결정 재개)까지 접었다 — 거절하고 결정은 열려 있다."""
    cid, f1, f2 = _tree(conn)
    tracker.add_decision(conn, cid, title="계획 승인", body="b")
    before = _snapshot(conn, cid)
    code, page, loc = _post(cid, verdict)
    assert code == 409 and loc == ""
    assert f"조정 이슈 #{cid} 는 이슈 조정자가 맡는다 — 판정 칸을 쓰지 않는다" in page
    assert _snapshot(conn, cid) == before
    assert before[-1] == 1 and before[0] == "open"


@pytest.mark.parametrize("verdict, accepted", [("claude", ("open", "claude")), ("me", ("open", "me")),
                                                ("drop", ("done", ""))])
def test_an_ordinary_untriaged_row_still_takes_every_verdict(conn, verdict, accepted, monkeypatch):
    """반대 면 — 일반 이슈와 부모가 일반 이슈인 이슈는 세 갈래가 전부 먹는다.

    「클로드」는 담당을 쓴 뒤 발사를 한 번 시도한다(이슈 #914) — 이 테스트는 판정의 **쓰기**를 재므로 시도는
    막는다(발사는 `test_launch_ready_now.py` 가 잰다)."""
    monkeypatch.setattr(issues, "launch_ready_now", lambda conn, iid, why, **kw: "대기 — 테스트")
    parent = _mk(conn, "일반 부모")
    for iid in (_mk(conn, "일반"), _mk(conn, "일반 부모의 후속", parent_id=parent)):
        code, _page, loc = _post(iid, verdict)
        assert code == 200, iid
        row = tracker.get(conn, iid)
        assert (row["state"], row["owner"]) == accepted
        if verdict == "drop":
            assert row["end_kind"] == "절단"


def test_a_tag_that_only_looks_like_the_coordination_tag_is_not_refused(conn):
    """판정은 쉼표 원소 일치다 — 부모 태그가 `조정X` 이면 그 자식은 조각이 아니라 일반 이슈로 판정된다."""
    parent = _mk(conn, "닮은 태그", size="L", tags="조정X")
    kid = _mk(conn, "자식", parent_id=parent)
    assert _post(kid, "me")[0] == 200
    assert tracker.get(conn, kid)["owner"] == "me"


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
    """SQL 절(`without_coord_clause`)과 일괄 조회(`coord_parent_map`)가 파이썬 판정과 같은 이슈를 고른다. 저장 때 태그가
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
    assert (kid in tracker.coord_parent_map(conn, [kid])) == tagged
