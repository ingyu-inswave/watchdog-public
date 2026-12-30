"""메뉴 숫자(이슈 #20115) — `menucount` 의 셈 셋과 `Counter`, 짓기 프로세스에 맡기기, `GET /menu-counts`.

축: ① 같은 시험 DB 에서 메뉴 수와 화면 머리 수가 0·1·여럿에서 같다 ② 실패는 던지고, 60초까지 앞 값, 넘으면 그 칸만 `null`, 그대로인
수는 낡지 않는다 ③ 이슈 셈의 계기 — 달라졌을 때와 60초마다, 묻는 창이 없으면 목록을 읽지 않는다 ④ 화면 요청 길은 세지 않는다
⑤ 주소의 꼴·머리·감사 줄·사외 길
⑥ 상태 표시줄(이슈 #20109)이 쓰는 앞 행은 수와 같은 셈의 짝이고 같은 규칙으로 고른다."""
import datetime as dt
import json
import re
import time
import types

import pytest

import cache
import chain_state
import changes
import config
import console
import decisions
import flow_view
import issuegroup
import issues
import menucount as mc
import merge_band
import merge_queue
import merge_worker
import permask
import prebuild
import prebuild_worker
import repos
import sessguard
import sessionlist as sl
import tlsserve
import tracker
from helpers import LiveConsole, log_lines, new_issue, relay_request
from test_merge_queue import _unc_work
from test_prebuild import Clock, FakeProc, _get, _mgr
from test_transfer import _raw

HALT = "2026-12-08T18:16:00 · 큐 1 게이트 red"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """기억 셋(브랜치가 들었나·확인 불가·콘솔의 숫자)은 시험마다 비운다. 산 세션은 없고 세션 목록은 빈 채로 다 모였다."""
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})
    monkeypatch.setattr(console, "MENU", console.menu_counter())
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _ask(conn, iid, text="이렇게 갈까 — 1) 예 2) 아니오"):
    line = f"{tracker.DECISION_PREFIX} {text}"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, line), line)
    conn.commit()


def _halt(conn, repo="edge", why=HALT):
    tracker.setting_set(conn, merge_worker.halt_key(repo), why)


def _fail(conn, iid, branch):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    return rid


# ── 화면 머리 수와 같다 ───────────────────────────────────────────────────────

def _my_turn():
    """작업 탭 「내 차례」 묶음의 html — 목록이 통째로 비었으면 묶음도 없다."""
    page = flow_view.render_page("T")
    m = re.search(r'id="wf-g-me".*?</section>', page, re.S)
    assert m or 'class="wf-empty"' in page
    return m.group(0) if m else '<span class="wf-by" data-gby>없음</span>'


def _by():
    """그 머리의 `{갈래: 수}` — 「결정 1 · 머지 1 · 이슈 1」. 셋을 더하면 큰 수(보이는 줄 수)다."""
    sec = _my_turn()
    by = {k: int(n) for k, n in re.findall(r"(결정|머지|이슈) (\d+)", re.search(r'<span class="wf-by" data-gby>([^<]*)', sec).group(1))}
    big = re.search(r"data-gn>(\d+)<", sec)
    assert sum(by.values()) == (int(big.group(1)) if big else 0) == sec.count('<div class="wf-row" data-nav-item'), by
    return by


def _issues_head():
    """메뉴의 이슈 수와 같아야 하는 화면의 수 — 머리의 「이슈 n」."""
    return _by().get("이슈", 0)


def _tabs_head():
    """이슈 화면이 짓는 행(`flow_view._build`)의 작업·내가 할 일 탭과 기술지원 갈래 수(`tab_counts`, 이슈 #20145 판 3 → #20152 판 1) —
    `{"work": [수, 문제 수], …}`. 같은 셈을 화면 재료에서 바로 잰다(「내가 할 일」은 오늘 기준)."""
    import datetime as dt
    c = flow_view.tab_counts(flow_view._build(None)[0], today=dt.date.today())
    return {k: [v["n"], v["bad"]] for k, v in c.items()}


def _sessions(monkeypatch, *rows):
    """세션 목록을 이 행들로 — `(iid, kind)` 나 통째 dict. iid 가 None 이면 이슈 없는 세션이다."""
    full = [r if isinstance(r, dict) else {"iid": r[0], "bg": f"{n:08d}", "group": "wait", "kind": r[1], "live": True, "title": "t", "wait_min": 3}
            for n, r in enumerate(rows, 1)]
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([dict(r) for r in full], [], 0), ""))


def test_issue_count_is_the_screen_head(conn, monkeypatch):
    """이슈 목록의 수다(이슈 #20145 r2 8.2, 조수·기술지원 행은 #20243 판 3 부터 목록 밖) — 「내 차례」 구획 행 + 물음에 선 고정한 작업 이슈. 기술지원 창은 안 센다."""
    assert mc.issue_count(conn).n == _issues_head() == 0
    a, pinned = new_issue(conn, "물음에 선 이슈"), new_issue(conn, "고정한 이슈")
    _sessions(monkeypatch, (a, "ask"), (pinned, "ask"))
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.commit()
    assert _issues_head() == mc.issue_count(conn).n == 2       # 물음에 선 고정 이슈도 센다 — 내 차례 칸에 선다(이슈 #20619)
    assert _tabs_head()["work"][0] == mc.issue_count(conn).n == 2     # 목록 수가 메뉴 수다
    field = new_issue(conn, "현장 창", tags="기술지원")
    _sessions(monkeypatch, (a, "ask"), (pinned, "ask"), (field, "ask"))
    assert mc.issue_count(conn).n == 2                                # 기술지원 창의 물음은 이슈 수가 아니다
    assert _tabs_head() == {"work": [2, 0], "mine": [0, 0], "done": [0, 0], "field": [1, 0]}
    _sessions(monkeypatch, (a, "ask"), (pinned, "ask"), (field, "ask"), (None, "ask"))
    assert mc.issue_count(conn).n == 3


def test_issue_count_has_the_manual_issues_of_the_list(conn, monkeypatch):
    """사람이 띄울 판은 이슈 목록 머리와 메뉴 수에 같이 든다. 등록만 해 둔 것은 둘 다 뺀다(이슈 #20579)."""
    _sessions(monkeypatch)
    a = new_issue(conn, "넘긴 판", tags=tracker.NO_LAUNCH_TAG)
    new_issue(conn, "등록만", tags=f"{tracker.NO_LAUNCH_TAG},{tracker.DISPOSE_HOLD_TAG}")
    got = mc.issue_count(conn)
    assert (got.n, got.bad, _issues_head(), _tabs_head()["work"]) == (1, 0, 1, [1, 0])
    assert got.rows[0]["iid"] == a and "사람이 띄울 판" in got.rows[0]["word"]


def test_issue_count_leaves_job_rows_out(conn, monkeypatch):
    """자동 수리 이슈와 배치 세션(`job`, 이슈 #20277)은 메뉴의 이슈 수에도 문제 수에도 안 든다 — 목록 수와 같다."""
    a, rep = new_issue(conn, "물음에 선 이슈"), new_issue(conn, "develop CI 실패", tags=f"CI,{tracker.REPAIR_TAG}")
    batch = {"iid": None, "bg": "bbbbbbbb", "group": "wait", "kind": "ask", "live": True, "title": "t", "wait_min": 3,
             "name": "batch-edge-push"}
    _sessions(monkeypatch, (a, "ask"), (rep, "ask"), batch, (None, "ask"))
    got = mc.issue_count(conn)
    assert got.n == 2 and got.bad == 0                       # 일반 이슈 하나와 손 세션 하나만 센다
    assert _tabs_head()["work"] == [2, 0]


def test_menu_ignores_mine_tab(conn, monkeypatch):
    """「내가 할 일」 행은 메뉴 수(작업 탭 수)에 안 든다(이슈 #20152 판 1) — 챙길 날이 돌아온 직접 이슈 셋은 전에는 작업 탭 「내 차례」로
    셌다. 같은 이슈의 담당을 비우면(직접 아님) 작업 탭으로 돌아와 다시 센다."""
    ask = new_issue(conn, "물음에 선 이슈")
    _sessions(monkeypatch, (ask, "ask"))
    assert mc.issue_count(conn).n == 1
    direct = [new_issue(conn, f"직접 {n}", owner="me") for n in range(3)]
    for iid in direct:
        conn.execute("UPDATE issue SET archived_until='2000-01-02', wait_since='2000-01-01' WHERE id=?", (iid,))
    conn.commit()
    assert mc.issue_count(conn).n == 1 and _tabs_head()["mine"] == [3, 0]
    conn.execute(f"UPDATE issue SET owner='' WHERE id IN ({','.join('?' * len(direct))})", direct)
    conn.commit()
    assert mc.issue_count(conn).n == 4 and _tabs_head()["mine"] == [0, 0]


def test_work_count_excludes_secretary(conn, monkeypatch):
    """조수·임시 조수가 물음에 서도 메뉴의 이슈 수에 안 든다(이슈 #20243 판단 6) — 목록 작업 수(`data-tabcount` work)와 같다."""
    a = new_issue(conn, "물음에 선 이슈")
    sec = new_issue(conn, "[조수] 관제소", tags="조수,repo:watchdog")
    temp = new_issue(conn, "임시 조수", tags="임시조수")
    _sessions(monkeypatch, (a, "ask"), (sec, "ask"), (temp, "ask"))
    assert mc.issue_count(conn).n == 1 == _tabs_head()["work"][0]


def test_field_count_rides_issue_count(conn, monkeypatch):
    """서브탭 「기술지원」의 수(이슈 #20243 판단 5)는 이슈 셈이 함께 낸다 — 물음·끊긴 회차는 세고 띄울 차례는 안 센다. 작업 수는 그대로다.
    `/menu-counts` 의 `/field` 칸은 이슈 칸 셈에서 나온다 — 따로 세지 않는다."""
    ask, cut, _launch = (new_issue(conn, f"[기술지원] 2026-12-1{n} 고객사{n}", tags="기술지원,repo:aa") for n in (1, 2, 3))
    work = new_issue(conn, "물음에 선 작업")
    _sessions(monkeypatch, (ask, "ask"),                              # 셋째 창은 세션이 없다 — 띄울 차례
              {"iid": cut, "bg": "cccccccc", "group": "wait", "kind": "relaunch", "live": False, "title": "t", "wait_min": 30, "ended": "cut"},
              (work, "ask"))
    got = mc.issue_count(conn)
    assert (got.n, got.bad) == (1, 0) == tuple(_tabs_head()["work"])
    assert (got.field_n, got.field_bad) == (2, 1) == tuple(_tabs_head()["field"])
    assert _by_sums(got) == {"": 1} and got.field_by == {"aa": 2}
    c = mc.Counter({mc.ISSUES: lambda: mc.issue_count(conn)}, clock=lambda: 5.0)
    c.tick()
    reply = c.reply()
    assert reply["n"] == {mc.ISSUES: 1, mc.FIELD: 2} and reply["b"] == {mc.FIELD: 1}
    assert reply["by"] == {mc.ISSUES: {"": 1}, mc.FIELD: {"aa": 2}}
    assert mc.FIELD not in c.view()                                   # 상태 표시줄이 읽는 칸은 그대로다
    worker = lambda obj: json.loads(json.dumps(prebuild_worker.handle(json.dumps(obj).encode(), "fp")))    # noqa: E731
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=worker))
    back = console._menu_issues()                                     # 짓기 프로세스를 건너와도 세 칸이 산다
    assert (back.field_n, back.field_bad, back.field_by) == (2, 1, {"aa": 2})


def test_field_counts_a_window_once_like_the_field_list(conn, monkeypatch):
    """기술지원 수는 창 하나에 하나로 센다 — `/field` 목록 위 구획(답 기다림·끊김)에 서는 창 그대로다(이슈 #20243 판 3 리뷰 Minor 1). 이어받은
    두 세대가 다 열린 채 물어도 1 이고, 목록의 상태 낱말도 「답 기다림」이다(어느 세대가 묻든 — 열린 세대마다 흐름 행이 있다)."""
    import datetime as dt
    import fieldwin
    import flow
    old = new_issue(conn, "[기술지원] 2026-12-07 고객사", tags="기술지원,repo:aa")
    new = new_issue(conn, "[기술지원] 고객사 이어받기", tags="기술지원,repo:aa")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (old, new))
    conn.commit()

    def listed():
        got = flow.collect(conn, branches=False, pins=True)
        got.pop("notes", None)
        got.pop("stale", None)
        frows = {int(r["iid"]): r for r in flow.rows(**got) if r.get("iid") is not None and flow_view.tab_of(r) == "field"}
        return fieldwin.collect(conn, frows, now=dt.datetime.now())

    for turns in (((old, "ask"), (new, "ask")), ((new, "ask"),), ((old, "ask"),)):
        _sessions(monkeypatch, *turns)
        wins = listed()
        assert [(w["now"], w["word"]) for w in wins] == [(new, fieldwin.WAIT[0])], turns
        got = mc.issue_count(conn)
        assert (got.field_n, got.field_bad, dict(got.field_by)) == (1, 0, {"aa": 1}) == (sum(map(fieldwin.hot, wins)), 0, {"aa": 1})
    _sessions(monkeypatch)
    assert mc.issue_count(conn).field_n == 0 == sum(map(fieldwin.hot, listed()))


def test_problem_rows_move_to_my_turn_without_stage_material_too(conn, monkeypatch):
    """문제 행을 「내 차례」로 옮기는 자리는 단계 재료 확인 **앞**이다(이슈 #20145 판 3 리뷰) — 재료 없이 세는 메뉴 수와 재료를 모은
    목록이 같은 행을 같은 구획에 세운다. 재료가 있어야 서는 배포 실패만 목록 몫이다(`test_issue_count_leaves_deploy_failure_to_the_list`).
    도는 머지는 끊긴 회차를 이긴다(`flow._row_for_issue` 구획 규칙) — 두 길 모두 진행 중이고 메뉴 수와 탭 머리 수가 같다."""
    import codestage_facts
    import flow
    x = {"closed": False, "closed_text": "", "field": False, "relaunch": True, "merging": False, "wait_min": 5}
    for stages in (None, {}):
        r = {"iid": 1, "bucket": "run", "grp": {}, "_lx": dict(x)}               # 표지가 문제인데 구획이 아직 진행 중인 행
        flow._attach_lead([r], stages)
        assert (r["bucket"], r["lead"]) == ("me", "bad"), stages
    iid = new_issue(conn, "도는 머지와 끊긴 회차")
    rid = tracker.merge_req_create(conn, iid, "i-run", "초록")
    tracker.merge_req_mark(conn, rid, "running", "")
    conn.commit()
    _sessions(monkeypatch, {"iid": iid, "bg": "dddddddd", "group": "wait", "kind": "relaunch", "live": False, "title": "t",
                            "wait_min": 3, "ended": "cut"})
    monkeypatch.setattr(codestage_facts, "own_stages", lambda c, by_iid, now: {})
    for stages in (None, True):
        got = flow.collect(conn, branches=False, pins=True, stages=stages)
        got.pop("notes", None), got.pop("stale", None)
        (row,) = [r for r in flow.rows(**got) if r["iid"] == iid]
        assert (row["bucket"], row["lead"]) == ("run", "work"), stages
    assert mc.issue_count(conn).n == _tabs_head()["work"][0] == 0


def test_issue_count_carries_bad(conn, monkeypatch):
    """센 줄 가운데 사실이 빨간 것(막힘, 머지 실패 등)의 수가 메뉴의 빨간 표지다 — `/menu-counts` 의 `b` 는 이슈 칸만, 0 이면 빠진다. 끊긴 회차는 다시
    띄우면 되는 경고색이라 안 든다(이슈 #20762)."""
    stuck, ask = new_issue(conn, "막힌 회차"), new_issue(conn, "물음")
    _sessions(monkeypatch, {"iid": stuck, "bg": "aaaaaaaa", "group": "wait", "kind": "relaunch", "live": False, "title": "t",
                            "wait_min": 30, "ended": "cut"}, (ask, "ask"))
    assert (mc.issue_count(conn).n, mc.issue_count(conn).bad) == (2, 0) and _my_turn().count("wf-fact bad") == 0
    _sessions(monkeypatch, (stuck, "blocked"), (ask, "ask"))
    assert _my_turn().count("wf-fact bad") == 1
    got = mc.issue_count(conn)
    assert (got.n, got.bad) == (2, 1)
    worker = lambda obj: json.loads(json.dumps(prebuild_worker.handle(json.dumps(obj).encode(), "fp")))    # noqa: E731
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=worker))
    assert console._menu_issues() == got                              # 짓기 프로세스를 건너와도 문제 수가 산다
    now = [5.0]
    c = mc.Counter({mc.ISSUES: lambda: mc.issue_count(conn), mc.DECISIONS: lambda: mc.decision_count(conn)}, clock=lambda: now[0])
    c.tick()
    assert c.reply()["b"] == {mc.ISSUES: 1} and c.reply()["n"][mc.ISSUES] == 2
    _sessions(monkeypatch, (ask, "ask"))
    now[0] += mc.FULL_S                                               # 다음 바퀴가 `FULL_S` 셈이다
    c.tick()
    assert mc.ISSUES not in c.reply()["b"] and c.reply()["n"][mc.ISSUES] == 1


def test_issue_count_cost(conn, monkeypatch):
    """이슈 80건·세션 13개에서 한 번이 1초 안이다 — 메뉴 스레드가 `FULL_S` 마다 센다. 단계 재료는 모으지 않는다(작업 폴더 git 조회로
    실데이터 한 번이 1.2~2초였다, 이슈 #20145 판 3 작업 1)."""
    ids = [new_issue(conn, f"이슈 {n}") for n in range(80)]
    _sessions(monkeypatch, *((i, ("ask", "relaunch", "decision", "perm")[n % 4]) for n, i in enumerate(ids[:13])))
    calls, real = [], mc.flow.collect
    monkeypatch.setattr(mc.flow, "collect", lambda c, **kw: calls.append(kw) or real(c, **kw))
    mc.issue_count(conn)                                              # 첫 셈은 모듈·캐시를 데운다
    t = time.perf_counter()
    got = mc.issue_count(conn)
    spent = time.perf_counter() - t
    assert got.n >= 10 and spent < 1.0, spent
    assert calls and not any(kw.get("stages") for kw in calls)


def test_issue_count_leaves_deploy_failure_to_the_list(conn, monkeypatch):
    """받아들인 맞바꿈 — 배포 실패만 있는 안 닫힌 이슈는 목록(단계 재료를 모은 행)에서 「내 차례」에 빨갛게 서지만 메뉴 수에는 안 든다."""
    import flow
    iid = new_issue(conn, "배포 실패만")
    rid = tracker.merge_req_create(conn, iid, "i-deploy", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "")
    tracker.add_session(conn, iid, "t", bg_id="eeeeeeee", claude_sid="eeeeeeee-1")     # 착지 뒤 세션 — 「닫을지 정할 차례」(B2)가 아니다
    conn.commit()
    w = {"k": "fail", "rid": rid, "label": "관제소", "fix": "deploy", "det": "관제소 복사 전에 멈춤"}
    code = {"k": "fail", "word": "배포 실패", "det": "관제소 복사 전에 멈춤", "items": [w], "worst": w, "none": False}
    import codestage_facts
    monkeypatch.setattr(codestage_facts, "own_stages", lambda c, by_iid, now: {i: code for i in by_iid})
    got = flow.collect(conn, branches=False, pins=True, stages=True)
    got.pop("notes", None), got.pop("stale", None)
    (row,) = [r for r in flow.rows(**got) if r["iid"] == iid]
    assert (row["bucket"], row["lead"]) == ("me", "bad") and flow_view.tab_counts([row])["work"] == {"n": 1, "bad": 1}
    assert mc.issue_count(conn) == mc.Tally(0, [])


def test_one_thing_is_counted_in_one_cell(conn, monkeypatch):
    """결정·질문 카드·머지 실패·승인 대기·정지는 제 칸만 센다(이슈 #20141). 행은 「내 차례」에 함께 서고 머리가 갈래로 센다."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    dec, card, fail, wait = (new_issue(conn, t) for t in ("결정 이슈", "카드 이슈", "실패 이슈", "승인 이슈"))
    _ask(conn, dec)
    _sessions(monkeypatch, (card, "card"))
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [
        {"iid": card, "rid": 1, "sid": "s", "question": "물음", "late": False, "path": f"/issues/{card}/talk"}])
    _fail(conn, fail, "i-fail")
    tracker.merge_req_create(conn, wait, "i-wait", "초록")
    conn.commit()
    _halt(conn)
    assert mc.issue_count(conn) == mc.Tally(0, []) and _by() == {"결정": 2, "머지": 3}
    assert (mc.decision_count(conn).n, mc.merge_count(conn).n) == (2, 3)
    keys = re.findall(r'data-nav-item data-key="([^"]+)"', _my_turn())
    assert set(keys) - {f"issue-{i}" for i in (dec, card, fail, wait)} == {k for k in keys if k.startswith("halt-")} and len(keys) == 5


def test_another_reason_keeps_the_issue_counted(conn, monkeypatch):
    """다른 까닭이 함께 있으면 내 차례다 — 물음·권한 요청·끊긴 회차. 결정 칸이 모르는 카드도 남는다. 답을 모두 미뤄 둔 이슈는
    안 센다."""
    ids = [new_issue(conn, t) for t in ("물음", "권한", "끊김")]
    for i in ids:
        _fail(conn, i, f"i{i}-x")
    conn.commit()
    _sessions(monkeypatch, *zip(ids, ("ask", "perm", "relaunch")))
    assert mc.issue_count(conn).n == _issues_head() == 3
    _sessions(monkeypatch, (ids[0], "card"))                         # 카드가 결정 칸에 없다 + 나머지 둘은 머지 실패뿐이다
    assert mc.issue_count(conn).n == _issues_head() == 1
    late = new_issue(conn, "밀어 둔 결정")
    _ask(conn, late)
    tracker.defer_decision(conn, tracker.decisions(conn, late, state="open")[0]["id"], True)
    _sessions(monkeypatch, (late, "decision"))
    assert (mc.issue_count(conn).n, _issues_head(), mc.decision_count(conn).n) == (0, 0, 0)     # 미뤄 둔 답은 「미뤄 둔 것」이라 어느 수에도 안 든다(이슈 #20762)
    dead = {"iid": late, "bg": "dddddddd", "group": "wait", "kind": "decision", "live": False, "title": "t", "wait_min": 3}
    _sessions(monkeypatch, dict(dead, ended="cut"))
    assert mc.issue_count(conn).n == _issues_head() == 0             # 회차가 끊겼어도 사람이 미룬 답이 앞이다
    _sessions(monkeypatch, dict(dead, ended="done"))
    assert mc.issue_count(conn).n == _issues_head() == 0


def _perm(conn, sid="", cmd="rm -rf build", cwd=""):
    rid, key, _exp, _sent = permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid,
                                                        "session_name": "세션 이름", "watch": 1, "cwd": cwd})
    return rid, key


def test_open_permission_requests_stand_in_the_decision_cell_only(conn, monkeypatch):
    """고정한 이슈, 보통 이슈, 이슈 없는 세션의 권한 요청은 결정 칸이 세고 이슈 칸은 안 센다(이슈 #20151). 행은 남는다."""
    pinned, plain = new_issue(conn, "고정한 이슈"), new_issue(conn, "보통 이슈")
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    sids = {pinned: "aaaaaaaa-1", plain: "bbbbbbbb-1", None: "cccccccc-1"}
    for iid in (pinned, plain):
        tracker.add_session(conn, iid, f"i{iid}", claude_sid=sids[iid], bg_id=sids[iid][:8])
    keys = {iid: _perm(conn, sid) for iid, sid in sids.items()}
    with monkeypatch.context() as m:                                  # 캐시 밖에서 입히는 자리(`with_perms`)의 결과 꼴
        rows = [{"iid": i, "sid": s, "bg": s[:8], "group": "wait", "kind": "perm", "live": True, "title": "t", "wait_min": 3,
                 "perm": {"id": keys[i][0], "path": f"/perm/{keys[i][1]}", "line": "x"}} for i, s in sids.items()]
        _sessions(m, *rows)
        assert mc.issue_count(conn).n == _issues_head() == 0
        assert (mc.decision_count(conn).n, mc.decision_count(conn).perms, mc.decision_count(conn).rows) == (3, 3, [])
        assert _by() == {"결정": 3}
        assert set(re.findall(r'data-nav-item data-key="([^"]+)"', _my_turn())) == {f"issue-{pinned}", f"issue-{plain}", "bg-cccccccc"}
        # 요청 행 없이 터미널만 묻는 세션은 결정 칸에 없다 — 이슈 칸이 센다. 고정한 이슈의 물음도 이슈 수에 든다(이슈 #20145 r2 8.2)
        _sessions(m, *(dict(r, perm=None) for r in rows))
        assert _issues_head() == mc.issue_count(conn).n == 3
    h = decisions.render_page("T", {})
    assert _decisions_head() == 3 and 'data-fresh="decisions perms"' in h
    for iid, (rid, key) in keys.items():
        line = re.search(rf'<a class="row dl-row" href="/perm/{key}" data-key="perm-{rid}".*?</a>', h, re.S).group(0)
        assert "rm -rf build" in line and ("이슈 없음" if iid is None else f"#{iid}") in line
    permask.answer(conn, keys[pinned][1], "allow")
    assert mc.decision_count(conn).n == _decisions_head() == 2
    conn.execute("UPDATE perm_ask SET created_at='2020-01-01T00:00:00', seen_at='2020-01-01T00:00:00'")      # 맥박이 끊겼다
    conn.commit()
    assert mc.decision_count(conn).n == _decisions_head() == 0


def test_a_question_behind_a_later_decision_in_the_chain_is_counted(conn, monkeypatch):
    """사슬의 대표 세션은 하나지만 다른 세션의 물음도 사람 일이다."""
    a = new_issue(conn, "부모")
    b = new_issue(conn, "자식", parent_id=a)
    _ask(conn, b)
    row = {"group": "wait", "live": True, "title": "t", "wait_min": 3}
    older = dict(row, iid=a, bg="aaaaaaaa", start="2026-12-09T08:00:00")
    newer = dict(row, iid=b, bg="bbbbbbbb", start="2026-12-09T09:00:00", kind="decision")
    for kind in ("ask", "perm", "limit"):
        _sessions(monkeypatch, dict(older, kind=kind), newer)
        assert mc.issue_count(conn).n == _issues_head() == 1, kind
    _sessions(monkeypatch, newer)
    assert mc.issue_count(conn).n == _issues_head() == 0


def test_console_limit_row_is_not_my_turn(conn, monkeypatch):
    """관제소가 깨울 한도 행(「계정 한도」 구획)은 내 몫·내 차례가 아니다 — 사람 몫 한도 행은 센다(이슈 #20290)."""
    def lim(owner, tail):
        return {"owner": owner, "why": "limit", "tail": tail, "head": "", "wake_at": None, "soon": False, "reason": "auto",
                "now_text": "", "at": None, "acct": "", "mode": "any", "tries": 0}
    a, b = new_issue(conn, "관제소 몫 한도"), new_issue(conn, "사람 몫 한도")
    row = {"group": "wait", "kind": "limit", "live": True, "title": "t", "wait_min": 3, "limit_why": "limit"}
    _sessions(monkeypatch, dict(row, iid=a, bg="aaaaaaaa", limit=lim("console", "00:00 깨움")))
    assert mc.issue_count(conn).n == _issues_head() == 0
    _sessions(monkeypatch, dict(row, iid=a, bg="aaaaaaaa", limit=lim("console", "00:00 깨움")),
              dict(row, iid=b, bg="bbbbbbbb", limit=lim("human", "계정 한도 · 00:00 풀림")))
    got = mc.issue_count(conn)
    assert got.n == _issues_head() == 1 and got.bad == 1 and [r["iid"] for r in got.rows] == [b]


@pytest.mark.parametrize("why, n", [(chain_state.B4_OWN_FAILED, 0), ("기다리던 머지가 안 옴 · #9 머지 실패", 1)])
def test_own_failed_merge_wait_is_the_same_thing_as_the_failure(conn, monkeypatch, why, n):
    iid = new_issue(conn, "착지를 기다리다 실패")
    _fail(conn, iid, "i-own")
    conn.commit()
    turn = {"kind": "broken", "word": "끊김", "short": why, "why": why, "miss": "", "resv": "",
            "broken": {"code": "B4", "why": why, "miss": "", "at": "2026-12-09T08:00:00", "ids": []}}
    monkeypatch.setattr(mc.flow, "attach_turns", lambda c, issues, *a: [i.update(_turn=turn) for i in issues])
    assert mc.issue_count(conn).n == n


def _decisions_head():
    h = decisions.render_page("T", {})
    cards = re.search(r"질문 카드 (\d+)건", h)
    pill = re.search(r'답할 결정</span><span class="pill idle num">(\d+)<', h)
    perms = re.search(r"권한 요청 (\d+)건 —", h)
    return sum(int(m.group(1)) for m in (cards, pill, perms) if m)


def test_decision_count_is_the_screen_head(conn, monkeypatch):
    cards = []
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [dict(x) for x in cards])
    assert mc.decision_count(conn).n == _decisions_head() == 0
    iid = new_issue(conn, "결정 이슈")
    _ask(conn, iid)
    assert mc.decision_count(conn).n == _decisions_head() == 1
    _ask(conn, iid, "둘째 물음 — 1) 예 2) 아니오")
    _ask(conn, iid, "밀어 둘 물음 — 1) 예 2) 아니오")
    tracker.defer_decision(conn, tracker.decisions(conn, iid, state="open")[-1]["id"], True)
    cards += [{"iid": iid, "rid": n, "sid": f"s{n}", "question": "물음", "late": False, "path": f"/issues/{iid}/talk"}
              for n in (1, 2)]
    assert mc.decision_count(conn).n == _decisions_head() == 4        # 결정 둘 + 카드 둘, 밀어 둔 것은 뺀다


def test_issue_rows_follow_the_number_and_the_screen(conn, monkeypatch):
    """고정 행과 다른 칸이 세는 행은 빠지고, 이슈 없는 세션 행은 번호 없이 세션 목록으로 잇는다. 차례는 화면의 차례다."""
    free = {"iid": None, "bg": "aaaaaaaa", "group": "wait", "kind": "ask", "title": "이슈 없는 물음", "wait_min": 3}
    a, pinned, dec = new_issue(conn, "물음 <걸린> 이슈"), new_issue(conn, "고정한 이슈"), new_issue(conn, "결정 이슈")
    ask = {"iid": a, "bg": "bbbbbbbb", "group": "wait", "kind": "ask", "title": "t", "wait_min": 9}
    _sessions(monkeypatch, free, ask)
    _ask(conn, pinned), _ask(conn, dec)
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.commit()
    _halt(conn)
    monkeypatch.setattr(flow_view, "LAST_STAGE", {})           # 앞 시험이 그린 목록의 단계를 빌리지 않게
    got = mc.issue_count(conn)
    assert got.n == len(got.rows) == 2 == _issues_head()
    by = {r["key"]: r for r in got.rows}
    assert by[f"issue-{a}"] == {"key": f"issue-{a}", "iid": a, "title": "물음 <걸린> 이슈", "word": "물음 9분",
                                "href": f"/issues/{a}", "repo": ""}       # 목록이 단계를 낸 적 없으면 까닭만(이슈 #20145 r2 16절)
    assert by["bg-aaaaaaaa"]["iid"] is None and by["bg-aaaaaaaa"]["href"] == "/sessions?s=aaaaaaaa"
    keys = re.findall(r'data-nav-item data-key="([^"]+)"', _my_turn())
    assert keys[0] == f"issue-{pinned}" and [k for k in keys if k in by] == [r["key"] for r in got.rows]     # 고정은 묶음 맨 위
    assert _by() == {"결정": 2, "머지": 1, "이슈": 2} and set(keys) - set(by) - {f"issue-{pinned}", f"issue-{dec}"} == {k for k in keys if k.startswith("halt-")}


def test_top_rows_link_where_the_list_links(conn, monkeypatch):
    """상태 표시줄의 「내 차례」 줄은 이슈 화면의 같은 행과 같은 곳으로 간다(이슈 #20145 판단 37) — 재료가 가벼워도(`done_facts` 없음)."""
    live, cut, never, top = (new_issue(conn, t) for t in ("도는 물음", "끊긴 회차", "세션 기록 없는 물음", "부모"))
    kid = new_issue(conn, "자식", parent_id=top)
    _ask(conn, kid)
    for iid, sid in ((live, "aaaaaaaa"), (cut, "bbbbbbbb")):
        tracker.add_session(conn, iid, "t", bg_id=sid, claude_sid=f"{sid}-1")
    row = {"group": "wait", "title": "t", "wait_min": 3}
    _sessions(monkeypatch, dict(row, iid=live, bg="aaaaaaaa", kind="ask", live=True),
              dict(row, iid=cut, bg="bbbbbbbb", kind="relaunch", live=False),
              dict(row, iid=never, bg="cccccccc", kind="ask", live=False),
              dict(row, iid=top, bg="dddddddd", kind="ask", live=True),
              dict(row, iid=None, bg="eeeeeeee", kind="ask", live=True))
    got = {r["key"]: r["href"] for r in mc.issue_count(conn).rows}
    assert got == {f"issue-{live}": f"/issues/{live}/talk#s-aaaaaaaa", f"issue-{cut}": f"/issues/{cut}/talk#s-bbbbbbbb",
                   f"issue-{never}": f"/issues/{never}", f"issue-{top}": f"/issues/{top}/talk",
                   "bg-eeeeeeee": "/sessions?s=eeeeeeee"}
    page = flow_view.render_page("T")
    # 다음 data-nav-item 을 넘지 않는다 — 링크 없는 항목이 뒤 행의 링크를 가로채지 않게
    shown = dict(re.findall(r'data-nav-item data-key="([^"]+)"(?:(?!data-nav-item).)*?<a class="wf-g[lo]" href="([^"]+)"', page, re.S))
    assert {k: shown[k] for k in got} == got


def _me_row(i, at, **kw):
    """내 차례 행 하나 — `at` 은 언제부터 기다렸나(`grp["at"]["wait"]`)."""
    return {"bucket": "me", "key": f"issue-{i}", "iid": i, "free": False, "repo": "", "title": f"t{i}", "status": "s", "grp": {"at": {"wait": at}}, **kw}


def test_only_the_first_five_issue_rows_the_longest_waiting_first(conn, monkeypatch):
    rows = [_me_row(i, f"2026-12-{20 - i:02d}T09:00:00") for i in range(1, 8)]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert got.n == 7 and [r["iid"] for r in got.rows] == [7, 6, 5, 4, 3]


def test_rows_take_the_order_of_the_my_turn_group(conn, monkeypatch):
    """줄의 차례는 화면 「내 차례」 묶음의 차례 그대로다(이슈 #20762) — 고정한 것이 고정 차례대로 앞, 그 뒤는 오래 기다린 것부터. 챙길 차례와 오래
    끊긴 회차도 접지 않고 그 차례에 서고, 결정 화면과 머지 큐가 세는 줄은 빠진다."""
    rows = [_me_row(1, "2026-12-09T09:00:00", old_relaunch=True), _me_row(2, "2026-12-01T09:00:00"),
            _me_row(3, "", rc_only=True, rc={"at": "2026-12-05"}, grp={"at": {"recheck": "2026-12-05"}}),
            _me_row(4, "2026-12-10T09:00:00", pin=True, pin_rank=2), _me_row(5, "2026-12-11T09:00:00", pin=True, pin_rank=1),
            _me_row(6, "2026-12-02T09:00:00", other="dec", grp={"at": {"decision": "2026-12-02T09:00:00"}, "group": "wait", "kind": "decision", "ask_n": 1}),
            _me_row(7, "2026-12-03T09:00:00", other="mq", grp={"at": {"fail": "2026-12-03T09:00:00"}, "fail": True})]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert got.n == 5 and [r["iid"] for r in got.rows] == [5, 4, 2, 3, 1]
    screen = issuegroup.split(rows, dt.datetime.now())["me"]
    assert [r["iid"] for r in screen] == [5, 4, 2, 6, 7, 3, 1]
    assert [r["iid"] for r in screen if issuegroup.kind_of(r) == "issue"] == [r["iid"] for r in got.rows]


def test_decision_rows_are_cards_then_the_screen_order(conn, monkeypatch):
    cards = []
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [dict(x) for x in cards])
    a, b = new_issue(conn, "먼저 만든 이슈"), new_issue(conn, "나중 이슈")
    _ask(conn, b, "나중 이슈의 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "첫 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "둘째 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "밀어 둘 물음 — 1) 예 2) 아니오")
    da, db = tracker.decisions(conn, a, state="open"), tracker.decisions(conn, b, state="open")
    tracker.defer_decision(conn, da[-1]["id"], True)
    conn.execute("UPDATE issue_decision SET created='2026-12-08T09:00:00' WHERE issue_id=?", (b,))
    conn.execute("UPDATE issue_decision SET created='2026-12-08T10:00:00' WHERE issue_id=?", (a,))
    conn.commit()
    cards.append({"iid": b, "rid": 7, "sid": "s", "question": "어느 쪽?", "late": False, "path": f"/issues/{b}/talk"})
    got = mc.decision_count(conn)
    assert got.n == len(got.rows) == 4 == _decisions_head()
    assert got.rows[0] == {"key": "card-7", "iid": b, "title": "나중 이슈", "ask": "어느 쪽?", "since": None, "href": f"/issues/{b}/talk",
                           "repo": ""}
    assert [(r["key"], r["iid"], r["title"]) for r in got.rows[1:]] == [
        (str(da[0]["id"]), a, "먼저 만든 이슈"), (str(da[1]["id"]), a, "먼저 만든 이슈"), (str(db[0]["id"]), b, "나중 이슈")]
    assert got.rows[1] | {"title": ""} == {"key": str(da[0]["id"]), "iid": a, "title": "", "ask": da[0]["title"], "since": "2026-12-08T10:00:00",
                                           "href": f"/issues/{a}/talk#dec-{da[0]['id']}", "repo": ""}
    for _ in range(3):
        _ask(conn, a, "더 — 1) 예 2) 아니오")
    got = mc.decision_count(conn)
    assert got.n == 7 and len(got.rows) == mc.ROWS == 5


def test_decision_tally_carries_every_issue(conn, monkeypatch):
    """탭의 「답할 것」(이슈 #20088)이 읽는 번호 — 행처럼 `ROWS` 로 자르지 않고 수에 든 것 모두다(밀어 둔 것은 빠지고 질문 카드와 권한 요청은 든다)."""
    cards = []
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [dict(x) for x in cards])
    assert mc.decision_count(conn).iids == []
    ids = [new_issue(conn, f"이슈 {i}") for i in range(7)]
    for iid in ids[::-1] + ids[:1]:                      # 이슈 일곱에 결정 여덟
        _ask(conn, iid)
    tracker.defer_decision(conn, tracker.decisions(conn, ids[3], state="open")[0]["id"], True)
    got = mc.decision_count(conn)
    assert got.n == 7 and len(got.rows) == mc.ROWS and got.iids == ids[:3] + ids[4:]
    card = new_issue(conn, "카드만 있는 이슈")
    cards.append({"iid": card, "rid": 1, "sid": "s", "question": "물음", "late": False, "path": f"/issues/{card}/talk"})
    got = mc.decision_count(conn)
    assert got.n == 8 and got.iids == ids[:3] + ids[4:] + [card]
    perm = new_issue(conn, "권한만 묻는 이슈")
    tracker.add_session(conn, perm, "p", claude_sid="dddddddd-1", bg_id="dddddddd")
    for sid in ("dddddddd-1", "eeeeeeee-1"):             # 뒤엣것은 이슈 없는 세션 — 수에만 든다
        _perm(conn, sid)
    got = mc.decision_count(conn)
    assert (got.n, got.perms) == (10, 2) and got.iids == ids[:3] + ids[4:] + [card, perm]


def _merge_head(h):
    m = re.search(r'data-sec="needs"><div class="mq-sec-h">손댈 것 <span class="n num">(\d+)<', h)
    return int(m.group(1)) if m else 0


def _merge_heads(conn):
    """화면과 4초 조각의 머리 수 — 둘이 같아야 한다."""
    page = _merge_head(merge_queue.render_page("T"))
    assert page == _merge_head(merge_band.render_fragment(["queue"], "T"))
    return page


def test_merge_count_is_the_screen_head(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    assert mc.merge_count(conn).n == _merge_heads(conn) == 0
    _halt(conn)
    assert mc.merge_count(conn).n == _merge_heads(conn) == 1          # 정지만
    iid = new_issue(conn, "머지 이슈")
    _fail(conn, iid, "i1-fail")
    assert mc.merge_count(conn).n == _merge_heads(conn) == 2          # 정지 + 실패
    tracker.merge_req_create(conn, iid, "i1-wait", "초록")           # 승인 대기
    run = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, run, "running", "")
    assert mc.merge_count(conn).n == _merge_heads(conn) == 3          # 도는 행은 안 센다
    _unc_work(conn, run, iid, "2026-12-04T14:40:00")
    _halt(conn, "claude", "손으로 세움")
    assert mc.merge_count(conn).n == _merge_heads(conn) == 5          # 확인 불가와 둘째 정지


def test_merge_count_measures_what_the_worker_drawn_page_measured(conn, monkeypatch):
    """`/merge` 본문은 짓기 프로세스가 그려 화면이 잰 값이 콘솔에 없다 — 셈이 스스로 재고, 그 값이 콘솔이 그리는 조각에도 닿는다."""
    git = []

    def fake(path, *a, **k):
        if a[0] != "fetch":                  # 배경 스레드가 제때 부르는 것이라 셈과 상관없이 끼어든다
            git.append(a)
        return (0, "") if a[:2] == ("merge-base", "--is-ancestor") else (1, "")
    monkeypatch.setattr(merge_queue, "_git", fake)
    iid = new_issue(conn, "얹혀 들어간 실패")
    _fail(conn, iid, "i1-ride")
    run = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, run, "running", "")
    _unc_work(conn, run, iid, "2026-12-04T14:40:00")
    assert mc.merge_count(conn).n == 1                                # 들어간 실패는 빼고 확인 불가만
    assert _merge_head(merge_band.render_fragment(["queue"], "T")) == 1
    n = len(git)
    assert mc.merge_count(conn).n == 1 and len(git) == n            # 60초 안에는 다시 재지 않는다


# ── 범위별 수(이슈 #20179 판 3) ───────────────────────────────────────────────

def _by_sums(t):
    """범위별 수의 합은 늘 지금 수다 — 셈마다 이 그물을 지난다."""
    assert isinstance(t.by, dict) and sum(t.by.values()) == t.n and all(isinstance(k, str) and v > 0 for k, v in t.by.items()), t
    return t.by


def test_issue_count_splits_by_the_row_scope(conn, monkeypatch):
    """이슈 목록이 센 행을 행의 범위로 가른다 — 꼬리표 키·「저장소 없음」·「안 정함」·이슈 없는 세션(`-`). 물음에 선 고정 작업 이슈는 그 범위로
    세고(이슈 #20145), 다른 칸이 세는 행과 기술지원 창은 수에도 범위에도 없다."""
    a, b, none, plain, pinned, card, field = (new_issue(conn, t, tags=g) for t, g in (
        ("aa 하나", "repo:aa"), ("aa 둘", "repo:aa"), ("저장소 없음", "repo:none"), ("안 정함", ""), ("고정", "repo:pp"), ("카드", "repo:cc"),
        ("현장 창", "repo:ff,기술지원")))
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.commit()
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [
        {"iid": card, "rid": 1, "sid": "s", "question": "물음", "late": False, "path": f"/issues/{card}/talk"}])
    _sessions(monkeypatch, (a, "ask"), (b, "ask"), (none, "ask"), (plain, "ask"), (pinned, "ask"), (card, "card"), (None, "ask"),
              (field, "ask"))
    got = mc.issue_count(conn)
    assert _issues_head() == got.n == _tabs_head()["work"][0] == 6
    assert _by_sums(got) == {"aa": 2, "none": 1, "": 1, "-": 1, "pp": 1}


def test_issue_count_refuses_a_row_without_a_scope(conn, monkeypatch):
    """범위를 못 단 행(재료에 `repo_of` 가 없다)을 만나면 던진다 — 거짓 범위보다 못 셈이 낫다."""
    _sessions(monkeypatch, (new_issue(conn, "물음"), "ask"))
    real = mc.flow.collect

    def bare(conn, **kw):
        got = real(conn, **kw)
        got.pop("repo_of")
        return got
    monkeypatch.setattr(mc.flow, "collect", bare)
    with pytest.raises(RuntimeError, match="범위"):
        mc.issue_count(conn)


def test_decision_count_splits_by_the_issue_the_decision_hangs_on(conn, monkeypatch):
    """결정·질문 카드는 그 이슈, 권한 요청은 그 세션의 이슈(없으면 `-`)로 가른다. 밀어 둔 결정은 빠진다."""
    dec, card, perm = (new_issue(conn, t, tags=g) for t, g in (("결정", "repo:aa"), ("카드", ""), ("권한", "repo:none")))
    _ask(conn, dec), _ask(conn, dec, "둘째 — 1) 예 2) 아니오"), _ask(conn, dec, "밀어 둘 것 — 1) 예 2) 아니오")
    tracker.defer_decision(conn, tracker.decisions(conn, dec, state="open")[-1]["id"], True)
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [
        {"iid": card, "rid": 1, "sid": "s", "question": "물음", "late": False, "path": f"/issues/{card}/talk"}])
    tracker.add_session(conn, perm, "p", claude_sid="dddddddd-1", bg_id="dddddddd")
    for sid in ("dddddddd-1", "eeeeeeee-1"):             # 뒤엣것은 이슈 없는 세션
        _perm(conn, sid)
    got = mc.decision_count(conn)
    assert (got.n, got.perms) == (5, 2) == (_decisions_head(), 2)
    assert _by_sums(got) == {"aa": 2, "": 1, "none": 1, "-": 1}                 # 폴더 모르는(cwd 빈) 이슈 없는 요청은 `-`


def test_issue_count_stands_issueless_rows_on_the_folder_repo(conn, monkeypatch, tmp_path):
    """이슈 없는 세션 행은 작업 폴더의 저장소에 선다(이슈 #20179 판 4, 판단 55) — 등록 폴더 안은 그 키, 등록 밖·중립 폴더는 「저장소 없음」,
    폴더를 못 읽은(빈 cwd) 행만 `-`. 범위별 합은 그대로 `n` 이다."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "no-repo"))
    repos.add(conn, "aa", github="o/aa", base="main")
    repos.bind(conn, "aa", "local", str(tmp_path / "aa"))
    conn.commit()
    row = lambda n, cwd: {"iid": None, "bg": f"{n:08d}", "group": "wait", "kind": "ask", "live": True, "title": "t", "wait_min": 3,
                          "cwd": cwd}
    _sessions(monkeypatch, row(1, str(tmp_path / "aa" / "sub")), row(2, str(tmp_path / "aa")), row(3, str(tmp_path / "no-repo")),
              row(4, "/elsewhere"), row(5, ""))
    got = mc.issue_count(conn)
    assert got.n == 5 and _by_sums(got) == {"aa": 2, "none": 2, "-": 1}


def test_decision_count_stands_issueless_permission_requests_on_the_folder_repo(conn, tmp_path, monkeypatch):
    """이슈 없는 권한 요청은 요청이 든 작업 폴더로 가른다 — 이슈가 있는 요청은 그 이슈의 범위 그대로(폴더 안 본다)."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "no-repo"))
    repos.add(conn, "aa", github="o/aa", base="main")
    repos.bind(conn, "aa", "local", str(tmp_path / "aa"))
    owned = new_issue(conn, "이슈 있는 요청", tags="repo:bb")
    tracker.add_session(conn, owned, f"i{owned}", claude_sid="dddddddd-1", bg_id="dddddddd")
    for sid, cwd in (("dddddddd-1", str(tmp_path / "aa")), ("eeeeeeee-1", str(tmp_path / "aa" / "x")),
                     ("ffffffff-1", str(tmp_path / "no-repo")), ("99999999-1", "/elsewhere"), ("88888888-1", "")):
        _perm(conn, sid, cwd=cwd)
    got = mc.decision_count(conn)
    assert (got.n, got.perms) == (5, 5)
    assert _by_sums(got) == {"bb": 1, "aa": 1, "none": 2, "-": 1}


def test_waiting_permission_rows_carry_their_scope(conn, tmp_path, monkeypatch):
    """상태 표시줄이 읽는 열린 권한 요청 행(`permask.waiting`)에 범위를 싣는다 — 이슈가 있으면 그 이슈의 범위, 없으면 작업 폴더의 저장소."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "no-repo"))
    repos.add(conn, "aa", github="o/aa", base="main")
    repos.bind(conn, "aa", "local", str(tmp_path / "aa"))
    owned = new_issue(conn, "이슈 있는 요청", tags="repo:bb")
    tracker.add_session(conn, owned, f"i{owned}", claude_sid="dddddddd-1", bg_id="dddddddd")
    for sid, cwd in (("dddddddd-1", "/elsewhere"), ("eeeeeeee-1", str(tmp_path / "aa" / "x")), ("ffffffff-1", "")):
        _perm(conn, sid, cwd=cwd)
    got = permask.waiting(conn)
    assert [(w["iid"], w["scope"]) for w in got] == [(owned, "bb"), (None, "aa"), (None, repos.NO_ISSUE)]


def test_merge_count_splits_by_the_lane_not_the_issue(conn, monkeypatch):
    """머지는 이슈의 저장소가 아니라 요청이 선 줄로 간다(#20149 꼴 — 관제소 꼬리표 이슈가 claude 줄에 머지). 정지는 그 줄 키다."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    assert mc.merge_count(conn) == mc.Tally(0)
    iid = new_issue(conn, "관제소 이슈", tags="repo:wd")
    rid = tracker.merge_req_create(conn, iid, "i1-fail", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    tracker.merge_req_create(conn, iid, "i1-wait", "초록")           # 빈 저장소 칸 — 기본 줄
    conn.commit()
    _halt(conn, "edge"), _halt(conn, "claude", "손으로 세움")
    got = mc.merge_count(conn)
    lane = merge_queue._repo_of({"repo": ""})
    want = {"claude": 2}
    want[lane] = want.get(lane, 0) + 1
    want["edge"] = want.get("edge", 0) + 1
    assert got.n == _merge_heads(conn) == 4 and _by_sums(got) == want and "wd" not in got.by


# ── 범위를 고른 상태 표시줄의 재료(이슈 #20179 판 4 작업 3) ─────────────────────

def test_issue_rows_are_the_first_rows_of_every_scope_in_screen_order(conn, monkeypatch):
    """행은 범위마다 앞 `ROWS` 개의 합집합이고 화면 차례 그대로다 — 범위를 고른 표시줄 판이 다른 범위 행에 밀려 비지 않게. 행마다 `repo` 를 단다.
    「전체」의 앞 `ROWS` 개는 늘 이 합집합 안에 있다(앞에 선 행이 `ROWS` 보다 적으면 제 범위에서도 적다)."""
    rows = [{"bucket": "me", "key": f"issue-{i}", "iid": i, "free": False, "repo": "aa" if i <= 7 else "bb", "title": f"t{i}", "status": "s"}
            for i in range(1, 10)]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert got.n == 9 and _by_sums(got) == {"aa": 7, "bb": 2}
    assert [(r["iid"], r["repo"]) for r in got.rows] == [(i, "aa") for i in range(1, 6)] + [(8, "bb"), (9, "bb")]
    assert [r["iid"] for r in got.rows[:mc.ROWS]] == [1, 2, 3, 4, 5]


def test_issue_count_splits_problems_by_scope(conn, monkeypatch):
    """문제 줄(사실이 빨간 것)의 범위별 수 `bad_by` — 0 인 범위는 없고 합이 `bad` 다. 짓기 프로세스를 건너와도 산다."""
    rows = [{"bucket": "me", "key": f"issue-{i}", "iid": i, "free": False, "repo": repo, "title": f"t{i}", "status": "s", "grp": {"fail": fail}}
            for i, repo, fail in ((1, "aa", True), (2, "aa", False), (3, "bb", True), (4, "bb", True), (5, "cc", False))]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert (got.n, got.bad) == (5, 3) and got.bad_by == {"aa": 1, "bb": 2}
    worker = lambda obj: json.loads(json.dumps(prebuild_worker.handle(json.dumps(obj).encode(), "fp")))    # noqa: E731
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=worker))
    assert console._menu_issues() == got


def test_decision_rows_are_the_first_rows_of_every_scope(conn, monkeypatch):
    """결정 행도 범위마다 앞 `ROWS` 개의 합집합이고 `repo` 는 결정이 달린 이슈의 범위다. 권한 요청의 범위별 수는 `pby` 가 든다 — 표시줄
    결정 칸이 범위 몫에서 권한 요청을 뺀다."""
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [])
    a, b = new_issue(conn, "aa 이슈", tags="repo:aa"), new_issue(conn, "bb 이슈", tags="repo:bb")
    for _ in range(6):
        _ask(conn, a)
    _ask(conn, b)
    tracker.add_session(conn, b, "p", claude_sid="dddddddd-1", bg_id="dddddddd")
    _perm(conn, "dddddddd-1")
    got = mc.decision_count(conn)
    assert (got.n, got.perms) == (8, 1) and _by_sums(got) == {"aa": 6, "bb": 2} and got.pby == {"bb": 1}
    assert sorted(r["repo"] for r in got.rows) == ["aa"] * mc.ROWS + ["bb"]
    assert all(r["repo"] == "bb" for r in got.rows if r["iid"] == b) and len(got.rows) == mc.ROWS + 1


def test_merge_count_names_the_halted_lanes_in_registration_order(conn, monkeypatch):
    """지금 선 줄 키(`halted`) — 등록 차례(`config.MERGE_REPOS`)다. 정지가 없으면 빈 튜플."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    assert mc.merge_count(conn).halted == ()
    keys = list(config.MERGE_REPOS)
    for k in keys[::-1]:
        _halt(conn, k)
    assert mc.merge_count(conn).halted == tuple(keys)


def test_reply_carries_problems_by_scope_and_halted_lanes():
    """`/menu-counts` 의 `bby`({경로: {범위: 문제 수}}, 0 은 뺀다)와 `halt`(지금 선 줄 키 목록) — 판 3 칸(`at`·`n`·`b`·`by`)은 그대로다.
    머지 칸을 못 셌으면 `halt` 는 null 이다."""
    b = Box(issues=mc.Tally(3, by={"aa": 2, "bb": 1}, bad=1, bad_by={"bb": 1}),
            merge=mc.Tally(2, by={"edge": 1, "claude": 1}, halted=("edge", "claude")))
    b.step()
    got = b.c.reply()
    assert list(got) == ["at", "n", "b", "by", "bby", "halt"]
    assert got["bby"] == {mc.ISSUES: {"bb": 1}} and got["halt"] == ["edge", "claude"] and got["b"] == {mc.ISSUES: 1}
    assert json.loads(json.dumps(got)) == got
    b.val[mc.MERGE] = OSError("잠김")
    b.step(n=13)
    assert b.c.reply()["halt"] is None


def test_route_adds_the_remembered_scope(conn, monkeypatch):
    """라우트가 `Counter.reply` 위에 `s` 를 얹는다 — 요청 쿠키의 기억한 범위 키, 전체면 null. 잠시 보기(`?repo=`)는 따르지 않는다(판단 47)."""
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    for key in ("aa", "bb"):
        repos.add(conn, key, github=f"own/{key}", base="main")
    conn.commit()
    with LiveConsole() as c:
        assert json.loads(_raw(c, mc.PATH)[2])["s"] is None
        assert json.loads(_raw(c, mc.PATH, {"Cookie": "wd_repo_8097=aa"})[2])["s"] == "aa"
        assert json.loads(_raw(c, mc.PATH + "?repo=bb", {"Cookie": "wd_repo_8097=undecided"})[2])["s"] == ""
        assert json.loads(_raw(c, mc.PATH, {"Cookie": "wd_repo_8097=gone"})[2])["s"] is None


# ── 실패는 던진다 ─────────────────────────────────────────────────────────────

def _boom(*_a, **_k):
    raise OSError("잠김")


@pytest.mark.parametrize("note", [sl.PENDING, sl.pending_failed(2, "boom")])
def test_issue_count_fails_without_a_session_list(conn, monkeypatch, note):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), note))
    with pytest.raises(RuntimeError):
        mc.issue_count(conn)


def test_counts_raise_where_screens_swallow(conn, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(permask, "card_waits", _boom)
        assert decisions.question_cards(conn) == []                 # 화면은 접는다
        with pytest.raises(OSError):
            mc.decision_count(conn)
    monkeypatch.setattr(merge_queue, "_halts", _boom)
    assert flow_view._halts() == []
    with pytest.raises(OSError):
        mc.merge_count(conn)


# ── Counter ──────────────────────────────────────────────────────────────────

class Lists:
    """가짜 세션 목록 — `refresh` 뒤 `took` 초에 새 목록이 선다. `bad` 면 모으기가 실패해 옛것이 남는다."""

    def __init__(self, clock, took=2.5):
        self.clock, self.took, self.bad, self.kicks = clock, took, False, []
        self.at, self.run, self._bad = clock() - 1000, None, False

    def _land(self):
        if self.run is not None and self.clock() >= self.run + self.took:
            self._bad = self.bad
            if not self.bad:
                self.at = self.run
            self.run = None

    def started(self):
        self._land()
        return self.at

    def busy(self):
        self._land()
        return self.run is not None

    def failed(self):
        self._land()
        return self._bad

    def refresh(self):
        self.kicks.append(self.clock())
        self.run = self.clock()

    def drop(self):                      # 쓰기가 캐시를 지웠다 — 모으던 것도 버린다
        self.at = self.run = None


class Box:
    """시계·셈·계기를 손에 쥔 Counter — `val` 에 예외를 두면 그 칸이 실패한다. `lists` 는 처음엔 늘 새것이라 계기·간격만 잰다."""

    def __init__(self, **val):
        self.clock = Clock()
        self.lists = None
        self.val = {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1, **{"/" + k: v for k, v in val.items()}}
        self.mark, self.calls, self.marks = "m0", [], 0
        self.c = mc.Counter({p: (lambda p=p: self._count(p)) for p in self.val}, self.clock, mark=self._mark)

    def _count(self, p):
        self.calls.append(p)
        if isinstance(self.val[p], Exception):
            raise self.val[p]
        return self.val[p]

    def _mark(self):
        self.marks += 1
        if isinstance(self.mark, Exception):
            raise self.mark
        return self.mark

    def step(self, sec=5.0, n=1, asked=False):
        for _ in range(n):
            self.clock.t += sec
            if asked:
                self.c.asked()
            self.c.tick()

    def issues(self):
        n = self.calls.count(mc.ISSUES)
        self.calls.clear()
        return n

    @property
    def n(self):
        return self.c.reply()["n"]


class Live(Box):
    """세션 목록까지 쥔 Counter — `run` 이 스레드처럼 바퀴(5초)와 걸음(0.5초)을 돈다. 셈마다 (시각, 그때 목록의 시작)을 적는다."""

    def __init__(self):
        super().__init__()
        self.lists, self.seen, self.seq = Lists(self.clock), [], 1
        self.c = mc.Counter({mc.ISSUES: self._issue}, self.clock, mark=self._mark, lists=self.lists, seq=lambda: self.seq)
        self.full_at = self.clock.t

    def _issue(self):
        self.seen.append((self.clock.t, self.lists.started()))
        if self.lists.started() is None:
            raise RuntimeError("목록 없음")
        return 1

    def run(self, sec, asked=True):
        end = self.clock.t + sec
        while self.clock.t < end:
            if asked:
                self.c.asked()
            if self.c.rest(0) or self.clock.t >= self.full_at:
                self.full_at = self.clock.t + mc.TICK_S
                self.c.tick()
            else:
                self.c.step()
            self.clock.t += 0.5

    def settle(self):
        self.run(20)
        self.seen.clear()
        self.lists.kicks.clear()


def test_quiet_window_refreshes_the_list_only_once_a_minute():
    b = Live()
    b.settle()
    b.run(40)
    assert b.seen == [] and b.lists.kicks == []
    b.run(80)
    assert 1 <= len(b.lists.kicks) <= 2 and not b.c._waiting


def test_change_is_final_only_on_a_list_taken_after_it():
    b = Live()
    b.settle()
    b.mark, t0 = "m1", b.clock.t
    b.run(20)
    assert len(b.lists.kicks) == 1 and len(b.seen) == 2               # 있는 목록으로 한 번, 새 목록으로 한 번
    assert b.seen[0][1] < t0 <= b.seen[1][1] and b.seen[1][0] - t0 <= 5 + 2.5 + 1
    assert b.c._need is None


def test_flapping_marks_keep_refreshes_10s_apart_and_within_the_cap():
    """깜박이는 세션 — 앞 모으기의 시작부터 10초를 지키고, 어느 변화든 그 뒤 목록으로 센 때까지 16초(+ 묻기 5초 ≤ 22) 안이다."""
    b = Live()
    b.settle()
    moves = []
    for i in range(40):
        b.mark = f"f{i}"
        moves.append(b.clock.t)
        b.run(3)
    gaps = [y - x for x, y in zip(b.lists.kicks, b.lists.kicks[1:])]
    assert len(gaps) > 5 and min(gaps) >= mc.LIST_GAP_S
    for t in moves[:-6]:
        done = min(at for at, started in b.seen if started is not None and started >= t)
        assert done - t <= 16, (t, done)


def test_other_screens_refresh_counts_for_the_gap():
    b = Live()
    b.settle()
    b.lists.refresh()                                                 # 화면이 걸었다
    b.run(4)
    b.lists.kicks.clear()
    b.mark, k = "m1", b.lists.at
    b.run(15)
    assert len(b.lists.kicks) == 1 and b.lists.kicks[0] - k >= mc.LIST_GAP_S


def test_failing_refresh_does_not_loop():
    b = Live()
    b.settle()
    b.lists.bad, b.mark = True, "m1"
    b.run(40)
    assert len(b.lists.kicks) == 1 and len(b.seen) == 1 and not b.c._waiting
    assert b.n[mc.ISSUES] == 1                                        # 낡은 목록으로 센 값이 선다
    b.run(30)
    assert len(b.lists.kicks) == 2                                    # 60초 셈이 한 번 더


def test_dropped_list_is_collected_at_once_even_twice_and_backs_off_when_failing():
    """답·상태 바꾸기는 목록을 지운다 — 간격을 기다리지 않고 바로 모은다. 모으는 중에 또 지워져도 같다. 모으기가 실패하면 간격을 둔다."""
    b = Live()
    b.settle()
    b.mark = "m1"
    b.run(8)                                                          # 막 모았다
    for k in (2, 3):
        b.lists.drop()
        b.seq, b.mark = k, f"m{k}"
        b.run(1)
    t = b.clock.t
    b.run(5)
    assert b.lists.at is not None and b.seen[-1][1] == b.lists.at and b.seen[-1][0] - t <= 3.5
    assert b.n[mc.ISSUES] == 1
    b.lists.drop()
    b.lists.bad, b.seq, b.mark = True, 9, "m9"
    b.lists.kicks.clear()
    b.run(40)
    assert len(b.lists.kicks) >= 2 and min(y - x for x, y in zip(b.lists.kicks, b.lists.kicks[1:])) >= mc.LIST_GAP_S


def test_ask_that_sees_a_new_seq_wakes_the_thread():
    b = Live()
    b.c.asked()
    assert not b.c.rest(0)                                            # 첫 물음은 깨우지 않는다(기동 직후)
    b.c.asked()
    assert not b.c.rest(0)
    b.seq = 2
    b.c.asked()
    assert b.c.rest(60) and not b.c.rest(0)


def test_real_list_handle_tracks_collection_start(monkeypatch):
    """진짜 손잡이 — 시작 시각은 모으기가 **시작한** 때고, 신선해도 다시 모으고, 지우면 없음이다."""
    import threading
    gate, inside, calls = threading.Event(), threading.Event(), []

    def rows(conn, *, now=None, more=False):
        calls.append(time.time())
        inside.set()
        gate.wait(30)
        return [], [], 0
    monkeypatch.setattr(sl, "list_rows_with_hidden", rows)
    h = mc.SessionList()
    assert h.started() is None and not h.busy() and not h.failed()
    cache.save("sl-list-0", [[], [], 0])
    assert h.started() == 0.0                                         # 이 프로세스가 모은 것이 아니다
    t0 = time.time()
    h.refresh()
    assert h.busy() and inside.wait(30)
    t1 = time.time()
    gate.set()
    for _ in range(1000):
        if not h.busy():
            break
        time.sleep(0.01)
    assert t0 <= h.started() <= calls[0] <= t1 and len(calls) == 1
    assert cache._FETCH["sl-list-0"][1:] == (sl.LIST_LAG_S, sl.LIST_TTL_S)
    sl.drop_list_cache()
    assert h.started() is None and not h.failed()


def test_reply_shape_and_never_counted_slots_are_left_out():
    b = Box()
    assert b.n == {mc.DECISIONS: 0}                                  # 결정은 물을 때 센다, 나머지는 아직 못 셌다
    b.step()
    got = b.c.reply()
    assert got == {"at": b.clock.t, "n": {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1, mc.FIELD: 0}, "b": {},
                   "by": {mc.ISSUES: {}, mc.DECISIONS: {}, mc.MERGE: {}, mc.FIELD: {}}, "bby": {}, "halt": []}       # 기술지원은 이슈 칸을 따라 선다


def test_menu_counts_reply_unchanged(conn):
    """폰이 받는 답은 수와 문제 수, 범위별 수뿐이다 — 행도 이슈 번호도 안 나간다. `at`·`n` 은 그대로고 `b`(이슈 #20145)와 `by`(이슈 #20179 판 3),
    `bby`·`halt`(판 4)가 더해졌다. 머지 칸이 없는 셈이면 `halt` 는 null 이다."""
    _ask(conn, new_issue(conn, "결정", tags="repo:aa"))
    c = mc.Counter({mc.DECISIONS: lambda: mc.decision_count(conn)}, clock=lambda: 5.0)
    assert c.view()[mc.DECISIONS].iids
    assert json.dumps(c.reply()) == ('{"at": 5.0, "n": {"/decisions": 1}, "b": {}, "by": {"/decisions": {"aa": 1}}, '
                                     '"bby": {}, "halt": null}')


def test_reply_by_follows_n_and_turns_null_with_it():
    """범위별 수는 수와 같은 셈의 짝이다 — 실패하면 앞 짝을 그대로 두고, 못 셈(60초)이면 둘 다 None 이다. 「전체」 칸은 따로 없다."""
    b = Box(issues=mc.Tally(3, by={"aa": 2, "-": 1}), merge=mc.Tally(1, by={"claude": 1}))
    b.step()
    got = b.c.reply()
    assert got["n"] == {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1, mc.FIELD: 0}
    assert got["by"] == {mc.ISSUES: {"aa": 2, "-": 1}, mc.DECISIONS: {}, mc.MERGE: {"claude": 1}, mc.FIELD: {}}
    assert json.loads(json.dumps(got)) == got
    b.val[mc.MERGE] = OSError("잠김")
    b.step()
    assert b.c.reply()["by"][mc.MERGE] == {"claude": 1}
    b.step(n=13)
    got = b.c.reply()
    assert got["n"][mc.MERGE] is None and got["by"][mc.MERGE] is None and got["by"][mc.ISSUES] == {"aa": 2, "-": 1}
    assert set(got["by"]) == set(got["n"])


def test_field_slot_turns_null_with_the_issue_slot():
    """서브탭 「기술지원」 칸은 이슈 칸 셈의 짝이다(이슈 #20243 판단 5) — 이슈 칸이 실패하면 앞 값을 두고, 못 셈(60초)이면 수·범위가 함께 None 이고
    문제 수는 안 선다(리뷰 Minor 5)."""
    b = Box(issues=mc.Tally(3, field_n=2, field_bad=1, field_by={"aa": 2}))
    b.step()
    got = b.c.reply()
    assert (got["n"][mc.FIELD], got["b"][mc.FIELD], got["by"][mc.FIELD]) == (2, 1, {"aa": 2})
    b.val[mc.ISSUES], b.mark = OSError("잠김"), "m1"                    # 계기가 바뀌어 다시 센다 — 실패
    b.step()
    assert b.c.reply()["n"][mc.FIELD] == 2
    b.step(n=24)
    got = b.c.reply()
    assert got["n"][mc.ISSUES] is None and got["n"][mc.FIELD] is None and got["by"][mc.FIELD] is None
    assert mc.FIELD not in got.get("b", {}) and set(got["by"]) == set(got["n"])


def test_unchanged_number_never_goes_stale():
    b = Box()
    b.step()
    b.clock.t += 100000
    assert b.n == {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1, mc.FIELD: 0}


def test_failure_keeps_value_until_60s_then_null_for_that_slot_only(capsys):
    b = Box()
    b.step()
    b.val[mc.MERGE] = OSError("잠김")
    b.step()                                                         # 첫 실패
    b.step(n=11)                                                     # 55초째
    assert b.n[mc.MERGE] == 1
    assert "menucount" not in capsys.readouterr().err
    b.step(n=3)                                                      # 70초째
    assert b.n == {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: None, mc.FIELD: 0}
    assert capsys.readouterr().err.count("/merge") == 1               # 한 줄기에 한 번 적는다
    b.val[mc.MERGE] = 2
    b.step()
    assert b.n[mc.MERGE] == 2
    b.val[mc.MERGE] = OSError("또")
    b.step(n=5)
    assert b.n[mc.MERGE] == 2                                        # 성공이 첫 실패 시각을 지웠다


def test_never_counted_failing_slot_turns_null_after_60s():
    b = Box(merge=OSError("잠김"))
    b.step()
    assert mc.MERGE not in b.n
    b.step(n=12)
    assert b.n[mc.MERGE] is None


def test_decision_is_counted_at_ask_and_fails_alone():
    b = Box()
    b.step()
    b.val[mc.DECISIONS] = 4
    assert b.n[mc.DECISIONS] == 4
    b.val[mc.DECISIONS] = OSError("잠김")
    assert b.n[mc.DECISIONS] == 4


def test_late_started_count_wins():
    """스레드의 셈이 먼저 시작해 늦게 끝나도, 그 사이 요청이 센 새 값을 덮지 않는다."""
    b = Box()
    slow = iter([lambda: (b.c.reply(), 5)[1], lambda: 2])
    b.c._fns[mc.DECISIONS] = lambda: next(slow)()
    b.c._count(mc.DECISIONS)                                         # 5 를 세는 도중 reply 가 2 를 센다
    assert b.c._slots[mc.DECISIONS].got == mc.Tally(2)


def test_number_and_rows_are_one_pair():
    """늦게 시작한 셈이 수와 행을 함께 이긴다. 실패는 앞 짝을 그대로 두고, 60초가 지나면 둘 다 없다."""
    b = Box()
    old, new = mc.Tally(5, [{"key": "old"}]), mc.Tally(1, [{"key": "new"}])
    slow = iter([lambda: (b.c.view(), old)[1], lambda: new])
    b.c._fns[mc.DECISIONS] = lambda: next(slow)()
    b.c._count(mc.DECISIONS)
    assert b.c._slots[mc.DECISIONS].got == new
    b.c._fns[mc.DECISIONS] = _boom
    assert b.c.view() == {mc.DECISIONS: new} and b.n == {mc.DECISIONS: 1}
    b.clock.t += mc.STALE_S
    assert b.c.view() == {mc.DECISIONS: None} and b.n == {mc.DECISIONS: None}


def test_view_is_the_reply_with_rows_and_never_starts_an_issue_count():
    b = Box(issues=mc.Tally(3, [{"key": "issue-1"}]))
    assert b.c.view() == {mc.DECISIONS: mc.Tally(0)} and b.calls == [mc.DECISIONS]         # 아직 못 센 칸은 빠진다
    b.step()
    b.calls.clear()
    got = b.c.view()
    assert got == {mc.ISSUES: mc.Tally(3, [{"key": "issue-1"}]), mc.DECISIONS: mc.Tally(0), mc.MERGE: mc.Tally(1)}
    assert b.calls == [mc.DECISIONS] and b.c._asked_at is None and not b.c._wake.is_set()
    assert b.n == {**{p: t.n for p, t in got.items()}, mc.FIELD: 0}         # 기술지원 칸은 `view` 에 없고 답에만 선다


def test_issue_counted_only_when_mark_moves_or_60s():
    b = Box()
    b.step(asked=True)
    assert b.issues() == 1
    b.step(n=10, asked=True)
    assert b.issues() == 0                                           # 계기가 그대로다
    b.mark = "m1"
    b.step(asked=True)
    assert b.issues() == 1
    b.step(n=11, asked=True)
    assert b.issues() == 0
    b.step(asked=True)                                               # 60초째 — 달라지지 않아도 센다
    assert b.issues() == 1


def test_merge_number_moving_recounts_issues_in_the_same_tick_once():
    """줄을 세우지 않은 머지 실패는 변경 번호를 안 올린다 — 머지 큐 수가 달라진 바퀴에 이슈도 한 번 세고, 그 뒤로는 되풀이하지 않는다."""
    b = Box()
    b.step(asked=True)
    assert b.issues() == 1                                           # 첫 바퀴 — 머지 수가 처음 선 것이 둘째 셈을 만들지 않는다
    b.step(asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE], b.val[mc.ISSUES] = 2, 4
    b.step(asked=True)
    assert b.calls.index(mc.MERGE) < b.calls.index(mc.ISSUES)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 4
    b.step(n=5, asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE] = OSError("잠김")                                # 못 센 머지 큐는 수가 그대로라 계기가 아니다
    b.step(asked=True)
    b.val[mc.MERGE] = 2
    b.step(asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE] = 1
    b.step(asked=True)
    assert b.issues() == 1


def test_silent_merge_failure_moves_only_the_merge_number(conn, monkeypatch):
    """진짜 셈으로 — 정지 없는 실패 행 하나가 다음 바퀴에 머지 큐 칸에만 선다(변경 번호와 정지 목록은 그대로다)."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda *a, **k: False)
    monkeypatch.setattr(console, "_PREBUILD", None)
    iid = new_issue(conn, "머지 실패")
    clock = Clock()
    c = console.menu_counter(clock=clock)
    c._lists = None
    c.asked(), c.tick()
    assert (c.reply()["n"][mc.ISSUES], c.reply()["n"][mc.MERGE]) == (0, 0)
    before = changes.stamp(), merge_queue.halt_rows(conn)
    _fail(conn, iid, "fix/silent")
    conn.commit()
    assert (changes.stamp(), merge_queue.halt_rows(conn)) == before
    clock.t += mc.TICK_S
    c.asked(), c.tick()
    assert (c.reply()["n"][mc.ISSUES], c.reply()["n"][mc.MERGE]) == (0, 1)


def test_no_window_means_no_mark_and_one_count_a_minute():
    b = Box()
    b.step()
    assert b.issues() == 1 and b.marks == 1
    for i in range(23):                                              # 115초 — 계기가 늘 달라져도
        b.mark = i
        b.step()
    assert b.issues() == 1 and b.marks == 2                          # 60초에 한 번, 목록(계기)도 그때만 읽는다
    b.step(asked=True)
    assert b.issues() == 1                                           # 창이 돌아오면 곧바로


def test_failed_issue_count_retries_next_tick_even_if_mark_is_same():
    b = Box()
    b.step(asked=True)
    b.mark, b.val[mc.ISSUES] = "m1", TimeoutError("바쁘다")
    b.step(n=2, asked=True)
    assert b.issues() == 3                                           # 첫 셈 + 실패 둘 — 실패는 앞 계기를 갱신하지 않는다
    b.mark, b.val[mc.ISSUES] = "m0", 7
    b.step(asked=True)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 7
    b.step(asked=True)
    assert b.issues() == 0


def test_failing_issues_without_a_window_slow_down_after_60s():
    b = Box(issues=TimeoutError("목록 없음"))
    b.step(n=12)
    assert b.issues() == 12                                          # 첫 실패부터 60초까지는 바퀴마다
    b.step(n=24)
    assert b.issues() <= 3
    assert b.n[mc.ISSUES] is None


def test_mark_failure_is_a_failed_count():
    b = Box()
    b.mark = OSError("잠김")
    b.step(asked=True)
    assert b.issues() == 0 and mc.ISSUES not in b.n
    b.mark = "m0"
    b.step(asked=True)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 3


def test_issue_mark_reads_the_registry_not_the_list(conn, monkeypatch):
    """계기는 등록부·잡 상태·질문 카드다 — 세션 목록 캐시를 읽지 않고(갱신이 안 걸린다), 시각·폴더·예비 프로세스는 무시한다."""
    monkeypatch.setattr(sl, "_assembled", lambda *a, **k: pytest.fail("계기가 세션 목록을 읽었다"))
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("계기가 갱신을 걸었다"))
    row = {"sid": "s", "bg": "aaaaaaaa", "pid": 1, "status": "busy", "status_at": 1, "waiting_for": "", "sock": "", "cwd": "/a",
           "kind": "bg", "spare": False}
    reg, jobs, cards = [row], {"aaaaaaaa": {"tempo": "active", "state": "working", "detail": "가"}}, []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(reg))
    monkeypatch.setattr(sl, "job_state", lambda bg: jobs.get(bg))
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: list(cards))
    base = mc.issue_mark(conn)
    reg[:] = [dict(row, status_at=9, cwd="/b"), dict(row, sid="spare", bg="bbbbbbbb", spare=True)]
    jobs["aaaaaaaa"]["detail"] = "나"
    assert mc.issue_mark(conn) == base
    for change in ({"status": "idle"}, {"waiting_for": "permission prompt"}, {"kind": "interactive"}, {"sid": "t"}):
        reg[:] = [dict(row, **change)]
        assert mc.issue_mark(conn) != base, change
    reg[:] = []
    assert mc.issue_mark(conn) != base                               # 세션이 끝났다
    reg[:] = [row]
    jobs["aaaaaaaa"]["tempo"] = "blocked"
    assert mc.issue_mark(conn) != base                               # 글로 물었다
    jobs["aaaaaaaa"]["tempo"] = "active"
    cards.append({"rid": 3})
    assert mc.issue_mark(conn) != base
    cards.clear()
    assert mc.issue_mark(conn) == base
    _halt(conn)
    assert mc.issue_mark(conn) == base                               # 정지는 이슈 칸이 세지 않는다(이슈 #20141)
    _halt(conn, why="")
    monkeypatch.setattr(changes, "stamp", lambda: ("b", 99))
    assert mc.issue_mark(conn) != base


def test_unreadable_registry_is_not_a_failure(conn, monkeypatch):
    def broken(*_a, **_k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    monkeypatch.setattr(permask, "card_waits", _boom)
    assert mc.issue_mark(conn) == mc.issue_mark(conn)                # 같은 값이라 60초 셈만 남는다
    assert mc.issue_mark(conn)[1:] == (None, None, ())


def test_thread_survives_and_is_a_named_daemon(monkeypatch):
    ticks = []

    clock = Clock()

    class C:
        waits = iter([(5, False), (0.5, False), (4.5, False), (1, True)])

        def rest(self, left):
            got = next(self.waits, None)
            if got is None:
                raise SystemExit
            clock.t += got[0]
            ticks.append(round(left, 1))
            return got[1]

        def tick(self):
            ticks.append("tick")
            clock.t += 1                                             # 셈이 1초 걸려도 다음 바퀴는 시작에서 5초 뒤다
            raise ValueError("넘어짐")

        def step(self):
            ticks.append("step")
            raise ValueError("넘어짐")
    with pytest.raises(SystemExit):
        mc._loop(C(), mono=clock)
    assert ticks == [5.0, "tick", 4.0, "step", 3.5, "tick", 4.0, "tick"]
    monkeypatch.setattr(mc, "_loop", lambda c: None)
    th = mc.start_thread(C())
    assert th.name == "menu-count" and th.daemon


# ── 짓기 프로세스에 맡기기 ──────────────────────────────────────────────────────

def test_manager_ask_states():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "n": 2, "fp": "f", "stale": []})
    m = _mgr(proc)
    assert m.ask({"op": "menu-issues"})["n"] == 2 and proc.calls == [{"op": "menu-issues"}]
    proc._ready = False
    assert m.ask({"op": "menu-issues"}) is None                      # 아직 안 떴다 — 콘솔이 센다
    proc._ready = True
    proc.reply = lambda obj, n: None
    with pytest.raises(TimeoutError):
        m.ask({"op": "menu-issues"})
    m.off = "꺼짐"
    assert m.ask({"op": "menu-issues"}) is None
    assert m.stats()["asks"] == 2


def test_manager_ask_steps_back_for_screens(monkeypatch):
    """화면 짓기가 차례를 쥐고 있으면 기다렸다 물러선다 — 그 사이 화면은 막히지 않는다."""
    monkeypatch.setattr(prebuild, "ASK_WAIT_S", 0.05)
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": "b", "fp": "f"})
    m = _mgr(proc)
    assert m.gate.acquire(True, 1)
    with pytest.raises(TimeoutError):
        m.ask({"op": "menu-issues"})
    assert proc.calls == []
    m.gate.release()
    assert _get(m)[0] == 200 and m.ask({"op": "menu-issues"})["ok"]


def test_console_issue_count_prefers_the_worker(conn, monkeypatch):
    asked, kicked = [], []
    rows = [{"key": "issue-3", "iid": 3, "title": "t", "word": "w", "href": "/issues/3"}]
    reply = {"ok": True, "n": 9, "rows": rows, "bad": 2, "by": {"aa": 8, "-": 1}, "stale": ["sl-list-0"]}
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=lambda obj: asked.append(obj) or reply))
    monkeypatch.setattr(cache, "kick", lambda n: kicked.append(n) or True)
    assert console._menu_issues() == mc.Tally(9, rows, by={"aa": 8, "-": 1}, bad=2) and kicked == ["sl-list-0"]
    assert asked == [{"op": "menu-issues", "repos": config.repos_mark()}]
    reply = {"ok": False, "error": "캐시 없음: sl-list-0"}
    with pytest.raises(RuntimeError, match="sl-list-0"):
        console._menu_issues()
    _sessions(monkeypatch, (new_issue(conn, "물음"), "ask"))
    reply = None                                                     # 꺼졌거나 아직 안 떴다
    assert console._menu_issues().n == 1
    monkeypatch.setattr(console, "_PREBUILD", None)
    assert console._menu_issues().n == 1


def test_worker_and_console_give_the_same_tally(conn, monkeypatch):
    """미리 짓기가 꺼졌을 때의 콘솔 안 셈(한 번)과, 짓기 프로세스의 답이 JSON 을 건너온 것이 같다 — 범위별 수까지."""
    _sessions(monkeypatch, (new_issue(conn, "물음 하나", tags="repo:aa"), "ask"), (None, "ask"))
    calls, real = [], mc.flow.rows
    monkeypatch.setattr(mc.flow, "rows", lambda **k: calls.append(1) or real(**k))
    monkeypatch.setattr(console, "_PREBUILD", None)
    here = console._menu_issues()
    assert len(calls) == 1 and here.n == len(here.rows) == 2 and here.by == {"aa": 1, "-": 1}
    ask = lambda obj: json.loads(json.dumps(prebuild_worker.handle(json.dumps(obj).encode(), "fp")))       # noqa: E731
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=ask))
    assert console._menu_issues() == here


def test_worker_handles_menu_issues(conn, monkeypatch):
    _sessions(monkeypatch, (new_issue(conn, "물음"), "ask"))
    req = json.dumps({"op": "menu-issues", "repos": config.repos_mark()}).encode()
    got = mc.issue_count(conn)
    assert prebuild_worker.handle(req, "fp") == {"ok": True, "n": 1, "rows": got.rows, "bad": 0, "by": {"": 1}, "bad_by": {},
                                                 "field_n": 0, "field_bad": 0, "field_by": {}, "fp": "fp", "stale": []}
    assert got.by == {"": 1}


def test_worker_menu_issues_failures(conn, monkeypatch):
    def miss(more, now, wait=True):
        raise prebuild_worker.CacheMiss("sl-list-0")
    req = json.dumps({"op": "menu-issues"}).encode()
    monkeypatch.setattr(sl, "_assembled", miss)
    got = prebuild_worker.handle(req, "fp")
    assert got["ok"] is False and got["miss"] == "sl-list-0" and got["fp"] == "fp"
    monkeypatch.setattr(sl, "_assembled", _boom)
    assert prebuild_worker.handle(req, "fp")["ok"] is False


def test_real_worker_counts_like_the_screen(conn, tmp_path):
    """진짜 짓기 프로세스 — 화면 요청과 섞여도 같은 프로세스가 둘 다 답하고, 세션 목록 캐시가 없으면 못 셈이다."""
    import test_prebuild_worker as tw
    iid = new_issue(conn, "물음")
    w = tw.Worker(tmp_path, boot=True)
    try:
        def ask():
            w.send_raw(json.dumps({"op": "menu-issues", "repos": config.repos_mark()}).encode())
            return w.read()
        assert ask()["miss"] == "sl-list-0"
        cache.save("sl-list-0", [[{"iid": iid, "bg": "aaaaaaaa", "group": "wait", "kind": "ask", "title": "t", "wait_min": 3}], [], 0])
        got = ask()
        assert got["ok"] and got["n"] == 1 and [r["iid"] for r in got["rows"]] == [iid], got
        assert "ok" in w.ask(("/issues", None, True, None), console.target_ctx(("/issues", None, True, None)))
        assert ask()["n"] == 1
    finally:
        w.kill()


# ── 주소 ─────────────────────────────────────────────────────────────────────

def test_route_is_json_no_store_and_never_logged(conn, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    _ask(conn, new_issue(conn, "결정"))
    _sessions(monkeypatch, (new_issue(conn, "물음"), "ask"))
    with LiveConsole() as c:
        s, h, b = _raw(c, mc.PATH)
        got = json.loads(b)
        assert s == 200 and h.get("Cache-Control") == "no-store" and h["Content-Type"].startswith("application/json")
        assert isinstance(got["at"], float) and got["n"] == {mc.DECISIONS: 1}
        console.MENU.tick()
        got = json.loads(_raw(c, mc.PATH)[2])
        assert list(got) == ["at", "n", "b", "by", "bby", "halt", "s", "load", "nm"]                                          # 행은 나가지 않는다
        assert got["n"] == {mc.ISSUES: 1, mc.DECISIONS: 1, mc.MERGE: 0, mc.TALK: 0, mc.FIELD: 0, mc.TODOS: 0}
        assert got["b"] == {}                                                                                       # 문제가 없으면 빈 칸
        assert got["by"] == {mc.ISSUES: {"": 1}, mc.DECISIONS: {"": 1}, mc.MERGE: {}, mc.TALK: {}, mc.FIELD: {}, mc.TODOS: {}}
        assert not log.exists() or mc.PATH not in log.read_text(encoding="utf-8")
        _raw(c, "/fresh")
        log_lines(str(log), 1)                      # 줄은 응답 뒤에 선다(이슈 #20143)
    assert "/fresh" in log.read_text(encoding="utf-8")               # 기록 자리는 살아 있다
    assert console.MENU._asked_at is not None


def test_console_counter_wires_the_talk_count(conn, monkeypatch):
    """「대화」 칸(이슈 #20544 판단 14) — 콘솔 손잡이가 `talk_count` 를 꽂는다. 수는 「나를 기다림」 행 수이고 범위별로 나뉘며, 새 답은 수에 안 들고 `fresh` 로만 선다."""
    monkeypatch.setattr(console, "_menu_db", lambda fn: fn(conn))
    monkeypatch.setattr(mc, "talk_count", lambda c: mc.Tally(2, by={"aa": 1, "none": 1}, fresh=["aa"]))
    c = console.menu_counter()
    assert c._count(mc.TALK)
    got = c.reply()
    assert got["n"][mc.TALK] == 2 and got["by"][mc.TALK] == {"aa": 1, "none": 1} and got["fresh"] == {mc.TALK: ["aa"]}


def test_client_gone_leaves_no_line_either(monkeypatch, capsys):
    from test_client_gone import _handler
    h, logged, _sent = _handler(mc.PATH, BrokenPipeError(32, "Broken pipe"), monkeypatch)
    h.do_GET()
    assert logged == [] and "Traceback" not in capsys.readouterr().err


def test_relay_gets_the_same_answer_as_fresh(conn):
    """사외 길 — `/fresh` 와 같은 조건으로 열리고 열쇠(앱 경로)에 접두가 붙지 않는다."""
    _ask(conn, new_issue(conn, "결정"))
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        for path in ("/fresh", mc.PATH):
            s, h, b = relay_request(srv, "GET", path, origin="https://team.example.org")
            assert s == 200 and h["cache-control"] == "no-store", path
    finally:
        srv.server_close()
    assert json.loads(b)["n"] == {mc.DECISIONS: 1}


def test_screens_never_count(conn, monkeypatch):
    """구조(설계 3.8) — 셈 함수가 불리면 터지게 바꿔도 네 화면이 그대로 선다. 주소만 센다."""
    iid = new_issue(conn, "화면 이슈")
    _ask(conn, iid)
    _halt(conn)
    called = []

    def boom(name):
        def f(*_a, **_k):
            called.append(name)
            raise AssertionError(f"화면 길이 {name} 를 불렀다")
        return f
    for name in ("issue_count", "decision_count", "merge_count", "issue_mark"):
        monkeypatch.setattr(mc, name, boom(name))
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    with LiveConsole() as c:
        for path in ("/issues", "/decisions", "/merge", f"/issues/{iid}/talk"):
            s, body = c.get(path)
            assert s == 200 and "내부 오류" not in body and "화면 길이" not in body, path
        assert called == []
        assert json.loads(c.get(mc.PATH)[1])["n"] == {}
    assert called == ["decision_count"]


def test_console_main_starts_the_thread_after_prebuild(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert _no_console_threads.index("menu-count") > _no_console_threads.index("prebuild")


def test_turn_word_is_stage_then_reason_borrowed_from_the_list(conn, monkeypatch):
    """상태 표시줄 「내 차례」 줄의 글은 「단계 낱말 · 까닭」이다(이슈 #20145 r2 9절). 셈은 단계를 안 모으고 목록이 마지막으로 낸 낱말을 빌린다."""
    a = new_issue(conn, "물음에 선 이슈")
    _sessions(monkeypatch, {"iid": a, "bg": "cccccccc", "group": "wait", "kind": "ask", "title": "t", "wait_min": 4})
    monkeypatch.setattr(flow_view, "LAST_STAGE", {a: "구현 1/3판"})
    (row,) = mc.issue_count(conn).rows
    assert row["word"] == "구현 1/3판 · 물음 4분"
    monkeypatch.setattr(flow_view, "LAST_STAGE", {})
    assert mc.issue_count(conn).rows[0]["word"] == "물음 4분"
