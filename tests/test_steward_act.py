"""#914 Task 7 — 관리인 적용 층: act 와 행동 일곱(spec 5.3), 출처 심기 순서(spec 5.4). 최종 리뷰 I-2 — 승인·닫기의
조건부 쓰기 트랜잭션."""
import sqlite3
import threading

import pytest

import issues
import notify
import steward
import tracker
from helpers import new_issue, open_round

NOW = "2026-10-06T09:00:00"
IN_ROUND = "2026-10-06T09:30:00"


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def suggest_round(conn):
    return open_round(conn, NOW, "suggest")


@pytest.fixture
def run_round(conn):
    return open_round(conn, NOW, "run")


@pytest.fixture
def launched(monkeypatch):
    calls = []

    def fake(conn, iid, why, *, live=None):
        calls.append((iid, why))
        return f"launched · cafe0000 ({why})"
    monkeypatch.setattr(issues, "launch_ready_now", fake)
    return calls


@pytest.fixture
def real_launcher(monkeypatch):
    """`launch_ready_now` 는 진짜로 두고 발사만 기록 스텁으로 바꾼다 — conftest 가 `claude agents`
    조회를 터뜨리므로 조회는 성공·산 세션 없음(`{}`)으로 돌려놓는다."""
    sent = []

    def fake(conn, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        sent.append((iid, why))
        return f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_auto_launch", fake)
    return sent


@pytest.fixture
def emitted(monkeypatch):
    sent = []

    def fake(kind, title, **kw):
        sent.append((kind, title))
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", fake)
    return sent


def _act(conn, action, now=IN_ROUND, **args):
    """라우트처럼 요청 출처(헤더 `cli:steward` → `cli`)를 심고 부른다."""
    tracker.set_src("cli", "steward")
    try:
        return steward.act(conn, action, {k: str(v) for k, v in args.items()}, now=now)
    finally:
        tracker.clear_src()


def _logs(conn, iid):
    return [(e["text"], e["src_kind"]) for e in tracker.logs(conn, iid)]


def _tags(conn, iid):
    return [t for t in tracker.get(conn, iid)["tags"].split(",") if t]


def _reject_lines(conn):
    """[정리자 거절] 줄 전부 — (이슈 번호, 글, 출처). 있는 이슈에만 남았는지 재는 데 쓴다."""
    return [(r["issue_id"], r["text"], r["src_kind"]) for r in conn.execute(
        "SELECT issue_id, text, src_kind FROM issue_log WHERE text LIKE '[정리자 거절]%'"
        " ORDER BY id")]


def _calls(conn):
    """일곱 효과 행동이 각자 지금 통과하는 호출 한 벌 — (이슈 번호 열, [(행동, 인자)]). 이슈를 행동마다 따로
    만들어 한 행동의 효과가 다른 행동의 후보를 깨지 않는다. 크기 칸은 마지막 이슈만 비운다."""
    tracker.setting_set(conn, "steward.focus", "미뤄도 됨: 매뉴얼")
    n = [new_issue(conn, f"i{k}") for k in range(10)]
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (n[9],))
    conn.commit()
    return n, [
        ("launch", {"iid": n[0], "why": "근거", "deps": "keep", "prio": "high"}),
        ("close", {"iid": n[1], "kind": "dup", "ref": f"#{n[2]}", "why": "같은 일"}),
        ("merge", {"ids": f"{n[3]},{n[4]}", "title": "합침", "body": "본문", "why": "같은 일"}),
        ("dep", {"iid": n[5], "on": n[6], "why": "b 결과가 전제"}),
        ("defer", {"iid": n[7], "why": "메모 줄"}),
        ("human", {"iid": n[8], "hint": "me", "why": "고객 확인"}),
        ("size", {"iid": n[9], "size": "M"}),
    ]


# ── 어휘·거절·출처 심기(spec 5.4) ──────────────────────────────────────────

def test_every_routed_action_has_a_handler():
    """검사를 통과한 행동이 처리기가 없어 KeyError 로 500 이 나는 길을 막는다."""
    assert steward.ROUTE_ACTIONS == ("sheet",) + steward.ACTIONS
    assert set(steward._EFFECTS) == set(steward.ACTIONS) - {"done"}
    assert set(steward.CLOSE_LABEL) == set(steward.CLOSE_KINDS)


def test_a_refusal_is_logged_with_the_request_source(conn):
    iid = new_issue(conn, "x")
    code, obj = _act(conn, "launch", iid=iid, why="근거")
    reason = "이슈 정리 잡이 꺼져 있다 — 배치 화면에서 켜야 행동을 받는다"
    assert (code, obj) == (409, {"ok": False, "msg": f"거절 — {reason}"})
    assert _logs(conn, iid) == [(f"[정리자 거절] 승인 — {reason}", "cli")]
    assert tracker.get(conn, iid)["owner"] == ""


def test_a_passing_action_is_recorded_as_steward(suggest_round):
    iid = new_issue(suggest_round, "x")
    assert _act(suggest_round, "human", iid=iid, hint="me", why="고객 확인")[0] == 200
    assert ("[정리자] 사람 몫 — 고객 확인 (권고: 내가)", "steward") in _logs(suggest_round, iid)


def test_the_steward_source_is_planted_after_the_check_and_dropped_after_the_effect(
        run_round, monkeypatch):
    """검사 → 출처 심기 → 효과 → 되돌림 순서가 계약이다(spec 5.4). 검사가 `steward` 출처 아래 돌면
    검사가 거르는 것을 효과가 그대로 통과하고, 되돌리지 않으면 이 스레드의 다음 쓰기가 담당 게이트를 연다."""
    tracker.setting_set(run_round, "steward.focus", "미뤄도 됨: 매뉴얼")
    iid = new_issue(run_round, "x")
    seen = []
    real_check, real_effect = steward.check, steward._EFFECTS["defer"]

    def spy_check(conn, action, args, *, now=None):
        seen.append(("check", tracker.src_kind_now()))
        return real_check(conn, action, args, now=now)

    def spy_effect(conn, args, run):
        seen.append(("effect", tracker.src_kind_now()))
        return real_effect(conn, args, run)
    monkeypatch.setattr(steward, "check", spy_check)
    monkeypatch.setitem(steward._EFFECTS, "defer", spy_effect)
    tracker.set_src("cli", "steward")
    try:
        assert steward.act(run_round, "defer", {"iid": str(iid), "why": "메모 줄"},
                           now=IN_ROUND)[0] == 200
        after = tracker.src_kind_now()
    finally:
        tracker.clear_src()
    assert seen == [("check", "cli"), ("effect", "steward")]
    assert after == "cli"


@pytest.mark.parametrize("effect_raises", [False, True], ids=["returns", "raises"])
def test_the_request_source_comes_back_whether_act_returns_or_raises(
        run_round, monkeypatch, effect_raises):
    """돌아온 뒤 이 스레드의 출처는 요청의 것(종류·자리·세션 전부)이다 — `steward` 가 남는 길이 없다.
    효과 줄은 요청의 세션 id 를 물려받아 `steward` 로 남는다(누가 불렀는지 추적된다)."""
    tracker.setting_set(run_round, "steward.focus", "미뤄도 됨: 매뉴얼")
    iid = new_issue(run_round, "x")
    if effect_raises:
        def boom(conn, args, run):
            raise RuntimeError("효과가 죽었다")
        monkeypatch.setitem(steward._EFFECTS, "defer", boom)
    def call():
        return steward.act(run_round, "defer", {"iid": str(iid), "why": "메모 줄"}, now=IN_ROUND)

    tracker.set_src("cli", "steward", "abcd1234")
    try:
        if effect_raises:
            with pytest.raises(RuntimeError):
                call()
        else:
            assert call()[0] == 200
        tracker.add_log(run_round, iid, "act 뒤의 줄")
    finally:
        tracker.clear_src()
    logs = tracker.logs(run_round, iid)
    after = logs[0]
    assert (after["text"], after["src_kind"], after["src_detail"], after["src_session"]) == (
        "act 뒤의 줄", "cli", "steward", "abcd1234")
    if not effect_raises:
        deferred = logs[1]
        assert deferred["text"] == "[정리자 미룸] 메모 줄"
        assert (deferred["src_kind"], deferred["src_detail"], deferred["src_session"]) == (
            "steward", "defer", "abcd1234")


def test_a_steward_source_left_on_the_thread_is_not_brought_back(run_round):
    """`act` 밖에서 새어 든 `steward` 를 복원하지 않는다 — 돌아온 뒤 출처가 `steward` 인 길은 없다."""
    iid = new_issue(run_round, "x")
    tracker.set_src("steward", "새어 든 것")
    assert steward.act(run_round, "human", {"iid": str(iid), "hint": "me", "why": "고객 확인"},
                       now=IN_ROUND)[0] == 200
    assert tracker.src_kind_now() == ""


@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_every_path_hands_the_request_source_back(conn, launched, emitted, mode):
    """일곱 효과 행동과 거절·sheet·done 모두 — 돌아온 뒤 이 스레드의 출처는 요청의 것이다. 어느 갈래가
    심기·되돌림 짝에서 빠지면 그 갈래만 `steward`(또는 빈 출처)를 남긴다."""
    open_round(conn, NOW, mode)
    _n, calls = _calls(conn)
    paths = [(a, args, 200) for a, args in calls]
    paths += [("launch", {"iid": 987654, "why": "근거"}, 409),      # 없는 이슈 — 거절
              ("sheet", {}, 200), ("done", {}, 200)]               # done 이 실행권을 닫으니 마지막이다
    for action, args, want in paths:
        tracker.set_src("cli", "steward", "abcd1234")
        try:
            code, _obj = steward.act(conn, action, {k: str(v) for k, v in args.items()},
                                     now=IN_ROUND)
            kept = tracker._src_now()
        finally:
            tracker.clear_src()
        assert code == want, (action, code)
        assert kept == ("cli", "steward", "abcd1234"), (action, kept)


# ── 사람 판정 보호·거절 기록의 한도 ────────────────────────────────────────

@pytest.mark.parametrize("action, extra", [
    ("launch", {}),
    ("close", {"kind": "void", "why": "가" * 20}),
], ids=["launch", "close"])
@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_a_human_verdict_after_the_sheet_is_not_overwritten(conn, launched, mode, action, extra):
    """Review Focus 1 — sheet 에 실린 뒤 사람이 판정 칸에서 먼저 「내가」를 눌렀다. 검사 층 단언은
    `check` 가 안 쓰니 아무것도 증명하지 않는다 — 효과 쪽(`act`)이 이 판정을 덮지 않아야 한다.
    출처 `steward` 는 담당 게이트가 열려 있어 검사 없이 효과가 돌면 `owner='me'` 도 덮는다."""
    open_round(conn, NOW, mode)
    iid = new_issue(conn, "sheet 에 실린 이슈")
    assert steward.is_candidate(conn, iid)
    tracker.set_src("web", "판정 칸")
    tracker.update(conn, iid, owner="me")
    tracker.clear_src()
    code, obj = _act(conn, action, iid=iid, **{"why": "근거", **extra})
    assert code == 409 and "후보가 아니다" in obj["msg"]
    row = tracker.get(conn, iid)
    assert row["owner"] == "me" and row["owner_hint"] == "" and row["state"] == "open"
    assert launched == []
    texts = [t for t, _kind in _logs(conn, iid)]
    assert not [t for t in texts if t.startswith(("[정리자 승인]", "[정리자 닫음]", "[정리자 제안]"))]
    assert [(t, k) for t, k in _logs(conn, iid) if t.startswith("[정리자 거절]")] == [
        (f"[정리자 거절] {steward.ACTION_LABEL[action]} — {obj['msg'][len('거절 — '):]}", "cli")]


def test_a_refused_merge_logs_at_most_five_lines_and_never_on_a_missing_issue(run_round):
    """거절 줄은 있는 이슈에만, 최대 5건(원본 상한 `2~5`)이다 — 요청이 로그를 부풀리거나 없는 이슈 번호로
    유령 줄을 쌓는 길을 막는다."""
    ids = [new_issue(run_round, f"m{i}") for i in range(7)]
    code, obj = _act(run_round, "merge", ids=",".join(map(str, ids)), title="합침", why="근거")
    assert code == 409 and obj["msg"] == "거절 — 병합은 서로 다른 이슈 2~5건이다"
    assert [i for i, _t, _k in _reject_lines(run_round)] == ids[:5]
    # 없는 번호가 섞이면 있는 것에만 남는다.
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    ghosts = [987654, 987655]
    before = len(_reject_lines(run_round))
    code, obj = _act(run_round, "merge", ids=f"{ghosts[0]},{a},{ghosts[1]},{b}",
                     title="합침", why="근거")
    assert code == 409 and obj["msg"] == f"거절 — 없는 이슈다: #{ghosts[0]}"
    new = _reject_lines(run_round)[before:]
    assert [i for i, _t, _k in new] == [a, b]
    assert all(t == f"[정리자 거절] 병합 — 없는 이슈다: #{ghosts[0]}" and k == "cli"
               for _i, t, k in new)
    # 한 건짜리 행동도 같다 — 없는 이슈에는 거절 줄을 안 남긴다.
    assert _act(run_round, "launch", iid=ghosts[0], why="근거")[0] == 409
    assert run_round.execute("SELECT COUNT(*) FROM issue_log WHERE issue_id IN (?,?)",
                             ghosts).fetchone()[0] == 0


# ── 인자 정규화 — 검사와 효과가 같은 값을 본다 ──────────────────────────────

@pytest.mark.parametrize("kind", ["dup", " dup", "dup ", "\tdup\n"],
                         ids=["plain", "lead", "trail", "tab-newline"])
@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_a_padded_kind_is_handled_exactly_like_the_plain_one(conn, mode, kind):
    """`check` 는 `kind` 를 다듬어 검사하는데 효과가 날값을 읽으면 정책을 지난 뒤 KeyError(500)가 난다."""
    open_round(conn, NOW, mode)
    a, b = new_issue(conn, "a"), new_issue(conn, "b")
    code, obj = _act(conn, "close", iid=a, kind=kind, ref=f" #{b} ", why=" 같은 일 ")
    assert code == 200, obj
    want = (f"[정리자 닫음] 중복 #{b} — 같은 일" if mode == "run"
            else f"[정리자 제안] 닫기(중복 #{b}) — 같은 일")
    assert (want, "steward") in _logs(conn, a)


def test_every_action_ignores_padding_around_its_values(run_round, launched):
    """값마다 앞뒤 공백을 붙여도 일곱 효과 행동이 모두 같은 효과를 낸다 — `act` 가 한 번 다듬은 사본을
    검사와 효과 둘에 넘기는지 가린다(효과 하나라도 날값을 읽으면 이 중 하나가 거절·예외로 떨어진다)."""
    n, calls = _calls(run_round)
    for action, args in calls:
        code, obj = _act(run_round, action, **{k: f"  {v}\t" for k, v in args.items()})
        assert code == 200, (action, obj)
    assert tracker.get(run_round, n[0])["owner"] == "claude"
    assert tracker.get(run_round, n[1])["state"] == "done"
    assert tracker.get(run_round, n[3])["state"] == "done"
    assert [d["id"] for d in tracker.deps_of(run_round, n[5])] == [n[6]]
    assert steward.TAG_DEFER in _tags(run_round, n[7])
    assert tracker.get(run_round, n[8])["owner_hint"] == "me"
    assert tracker.get(run_round, n[9])["size"] == "M"


# ── 제안 모드(spec 5.3) ────────────────────────────────────────────────────

def test_suggest_launch_only_preselects_the_verdict(suggest_round, launched):
    iid = new_issue(suggest_round, "x")
    code, obj = _act(suggest_round, "launch", iid=iid, why="혼자 끝낼 S", prio="high")
    assert code == 200 and obj["msg"].startswith("제안 — ")
    row = tracker.get(suggest_round, iid)
    assert row["owner"] == "" and row["owner_hint"] == "claude" and row["prio"] == "normal"
    assert steward.TAG_SUGGEST in _tags(suggest_round, iid) and launched == []
    assert ("[정리자 제안] 승인 · 우선순위 높음 — 혼자 끝낼 S", "steward") in _logs(
        suggest_round, iid)


def test_suggest_launch_leaves_the_proposed_deps_alone(suggest_round, launched):
    """제안 모드는 선행도 안 건드린다 — `--deps drop` 이어도 제안 선행은 그대로 남는다."""
    iid, dep = _proposed_dep(suggest_round)
    assert _act(suggest_round, "launch", iid=iid, why="근거", deps="drop")[0] == 200
    assert suggest_round.execute("SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?",
                                 (iid,)).fetchall()[0][:] == (dep, 1)
    assert ("[정리자 제안] 승인 · 선행 drop — 근거", "steward") in _logs(suggest_round, iid)


def test_suggest_close_preselects_drop_and_keeps_the_issue_open(suggest_round):
    a, b = new_issue(suggest_round, "a"), new_issue(suggest_round, "b")
    assert _act(suggest_round, "close", iid=a, kind="dup", ref=f"#{b}", why="같은 일")[0] == 200
    row = tracker.get(suggest_round, a)
    assert row["state"] == "open" and row["owner_hint"] == "drop"
    assert steward.TAG_SUGGEST in _tags(suggest_round, a)
    assert (f"[정리자 제안] 닫기(중복 #{b}) — 같은 일", "steward") in _logs(suggest_round, a)


def test_suggest_merge_and_dep_change_nothing(suggest_round):
    a, b = new_issue(suggest_round, "a"), new_issue(suggest_round, "b")
    before = suggest_round.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    assert _act(suggest_round, "merge", ids=f"{a},{b}", title="합침", why="같은 일 쪼갬")[0] == 200
    assert _act(suggest_round, "dep", iid=a, on=b, why="b 결과가 전제")[0] == 200
    assert suggest_round.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before
    assert tracker.deps_of(suggest_round, a) == []
    assert tracker.get(suggest_round, b)["state"] == "open"
    assert tracker.get(suggest_round, a)["state"] == "open"
    assert (f"[정리자 제안] 병합 #{a},#{b} — 같은 일 쪼갬", "steward") in _logs(suggest_round, b)
    assert steward.TAG_SUGGEST in _tags(suggest_round, a)


def test_suggest_mode_takes_a_second_action_on_the_same_issue(suggest_round):
    """Review Focus 2 — 선행을 적은 이슈에 이어서 승인을 제안한다(계획 P6)."""
    a, b = new_issue(suggest_round, "a"), new_issue(suggest_round, "b")
    assert _act(suggest_round, "dep", iid=a, on=b, why="b 뒤")[0] == 200
    code, obj = _act(suggest_round, "launch", iid=a, why="혼자 끝낼 S")
    assert code == 200, obj
    assert ("[정리자 제안] 승인 — 혼자 끝낼 S", "steward") in _logs(suggest_round, a)
    assert (f"[정리자 제안] 선행 #{b} 뒤 — b 뒤", "steward") in _logs(suggest_round, a)
    row = tracker.get(suggest_round, a)
    assert row["owner_hint"] == "claude" and row["owner"] == ""
    assert steward.TAG_SUGGEST in _tags(suggest_round, a)


def test_mode_flip_mid_round_waits_for_next_round(suggest_round, launched, emitted):
    """Review Focus 4 — 회차 도중 실행으로 바꿔도 그 회차는 제안 모드다(계획 P5)."""
    a = new_issue(suggest_round, "a")
    tracker.setting_set(suggest_round, "steward.mode", "run")
    assert _act(suggest_round, "launch", iid=a, why="근거")[0] == 200
    assert tracker.get(suggest_round, a)["owner"] == "" and launched == []
    steward.finish(suggest_round)
    steward.open_lease(suggest_round, "2026-10-06T13:00:00")      # 다음 회차
    assert steward.TAG_SUGGEST not in _tags(suggest_round, a)
    code, _obj = _act(suggest_round, "launch", now="2026-10-06T13:10:00", iid=a, why="근거")
    assert code == 200 and tracker.get(suggest_round, a)["owner"] == "claude"
    assert [c[0] for c in launched] == [a]


# ── 실행 모드(spec 5.3) ────────────────────────────────────────────────────

def _proposed_dep(conn):
    dep = new_issue(conn, "선행")
    iid = new_issue(conn, "x")
    assert tracker.add_dep(conn, iid, dep) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (iid,))
    conn.commit()
    return iid, dep


def test_run_launch_approves_and_tries_to_launch(run_round, launched):
    """승인 줄은 발사 전에 써서 발사 결과를 안 싣는다 — 결과는 응답 한 줄에 있다(최종 리뷰 FR2)."""
    iid, _dep = _proposed_dep(run_round)
    code, obj = _act(run_round, "launch", iid=iid, why="혼자 끝낼 S", deps="keep", prio="high")
    row = tracker.get(run_round, iid)
    assert code == 200 and row["owner"] == "claude" and row["owner_hint"] == ""
    assert row["prio"] == "high"
    assert run_round.execute("SELECT proposed FROM issue_dep WHERE issue_id=?",
                             (iid,)).fetchone()[0] == 0
    assert launched == [(iid, "정리자 승인 — 혼자 끝낼 S")]
    assert obj["msg"] == f"승인 #{iid} — launched · cafe0000 (정리자 승인 — 혼자 끝낼 S)"
    assert ("[정리자 승인] 혼자 끝낼 S · 선행 keep · 우선순위 높음", "steward") in _logs(run_round, iid)


def test_run_launch_drop_removes_the_proposed_deps(run_round, launched):
    iid, _dep = _proposed_dep(run_round)
    assert _act(run_round, "launch", iid=iid, why="근거", deps="drop")[0] == 200
    assert tracker.deps_of(run_round, iid) == []


def test_run_launch_goes_through_the_real_launcher(run_round, real_launcher):
    """스텁 없이 `launch_ready_now` 로 간다 — 담당을 먼저 써야 대기열에 들어 발사 시도에 닿는다."""
    iid = new_issue(run_round, "x")
    code, obj = _act(run_round, "launch", iid=iid, why="근거")
    assert code == 200 and obj["msg"] == f"승인 #{iid} — launched · deadbeef (정리자 승인 — 근거)"
    assert real_launcher == [(iid, "정리자 승인 — 근거")]
    assert ("[정리자 승인] 근거", "steward") in _logs(run_round, iid)
    assert tracker.get(run_round, iid)["state"] == "doing"         # 발사 앞에서 선점됐다


def test_an_approval_stands_when_the_launcher_has_to_wait(run_round, real_launcher):
    """승인은 서고 발사만 기다린다 — 동시 상한 0 이면 대기열에 남아 tick 이 띄운다."""
    tracker.setting_set(run_round, "launch.queue_cap", "0")
    iid = new_issue(run_round, "x")
    code, obj = _act(run_round, "launch", iid=iid, why="근거")
    assert (code, obj["msg"]) == (200, f"승인 #{iid} — 대기 — 자동 발사 꺼짐(동시 상한 0)")
    assert tracker.get(run_round, iid)["owner"] == "claude" and real_launcher == []
    assert ("[정리자 승인] 근거", "steward") in _logs(run_round, iid)


def test_a_launch_exception_still_records_the_approval(run_round, monkeypatch):
    """승인 줄은 발사 전에 쓴다(최종 리뷰 FR2 — Task 7 A) — 발사 시도가 예외로 죽어도 승인은 서 있고 하루 상한에
    든다. 예외는 `[발사 시도 예외]` 줄로 따로 남고, 시도가 이슈를 잡기 전에 죽었으니 대기열에 남는다고 말한다."""
    def boom(conn, iid, why, *, live=None):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "launch_ready_now", boom)
    iid = new_issue(run_round, "x")
    exc = "[발사 시도 예외] OperationalError: database is locked — 대기열에 남아 tick 이 다시 띄운다"
    assert _act(run_round, "launch", iid=iid, why="근거") == (
        200, {"ok": True, "msg": f"승인 #{iid} — {exc}"})
    assert tracker.get(run_round, iid)["owner"] == "claude"
    assert _logs(run_round, iid)[:2] == [(exc, "steward"), ("[정리자 승인] 근거", "steward")]
    assert steward.actions_today(run_round) == 1


def test_the_approval_is_committed_before_the_launch_attempt(run_round, monkeypatch):
    """발사 시도가 시작될 때 승인 묶음(담당 클로드·승인 줄)은 이미 커밋돼 다른 연결(tick 등)에도 보인다."""
    seen = []

    def spy(conn, iid, why, *, live=None):
        other = tracker.connect()
        try:
            seen.append((tracker.get(other, iid)["owner"],
                         [e["text"] for e in tracker.logs(other, iid)]))
        finally:
            other.close()
        return "대기 — 자리 없음"
    monkeypatch.setattr(issues, "launch_ready_now", spy)
    iid = new_issue(run_round, "x")
    assert _act(run_round, "launch", iid=iid, why="근거")[0] == 200
    assert seen == [("claude", ["[정리자 승인] 근거"])]


@pytest.mark.parametrize("kind, ref, label", [
    ("dup", "#{b}", "중복 #{b}"),
    ("dup", "{b}", "중복 #{b}"),
    ("done", "#{b}", "이미 해결 #{b}"),
    ("void", "", "전제 소멸"),
], ids=["dup", "dup-bare-number", "done", "void"])
def test_run_close_cuts_the_issue(run_round, kind, ref, label):
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    if kind == "done":
        tracker.update(run_round, b, state="done", end_kind="완료")
    why = "가" * 20
    code, obj = _act(run_round, "close", iid=a, kind=kind, ref=ref.format(b=b), why=why)
    assert code == 200, obj
    row = tracker.get(run_round, a)
    assert row["state"] == "done" and row["end_kind"] == "절단"
    assert (f"[정리자 닫음] {label.format(b=b)} — {why}", "steward") in _logs(run_round, a)


def test_run_close_drops_a_decision_that_opened_after_the_check(run_round, monkeypatch):
    """판정 칸 「안 함」과 같은 순서다 — 열린 결정을 `dropped` 로 먼저 치우고 닫는다. 후보는 열린 결정이
    없으니 이 갈래는 검사를 지난 뒤 그새 생긴 결정에만 닿는다."""
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    real_check = steward.check

    def racing_check(conn, action, args, *, now=None):
        reason = real_check(conn, action, args, now=now)
        tracker.add_decision(conn, a, title="질문", body="그새 생긴 결정")
        return reason
    monkeypatch.setattr(steward, "check", racing_check)
    assert _act(run_round, "close", iid=a, kind="dup", ref=f"#{b}", why="같은 일")[0] == 200
    assert [d["state"] for d in tracker.decisions(run_round, a)] == ["dropped"]
    assert tracker.get(run_round, a)["state"] == "done"


def test_run_merge_makes_an_unowned_candidate(run_round):
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    code, obj = _act(run_round, "merge", ids=f"{a},{b}", title="합침", body="합친 본문",
                     why="같은 일 쪼갬")
    new = obj["new"]
    assert code == 200 and tracker.get(run_round, new)["owner"] == ""
    assert steward.is_candidate(run_round, new)
    assert tracker.get(run_round, a)["state"] == "done"
    assert tracker.get(run_round, b)["state"] == "done"
    assert (f"[정리자 병합] #{a},#{b} — 같은 일 쪼갬", "steward") in _logs(run_round, new)
    # 병합 이슈의 출처도 `steward` 다 — 생성 경로(그물 `_CREATION_SITES`)가 act 의 출처 심기 아래서 돈다.
    made = tracker.get(run_round, new)
    assert (made["src_kind"], made["src_detail"]) == ("steward", "merge")


def test_run_dep_confirms_even_an_existing_proposal(run_round):
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    assert tracker.add_dep(run_round, a, b) is None
    run_round.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (a,))
    run_round.commit()
    assert _act(run_round, "dep", iid=a, on=b, why="b 결과가 전제")[0] == 200
    assert run_round.execute("SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
                             (a, b)).fetchone()[0] == 0
    assert (f"[정리자 선행] #{b} 뒤 — b 결과가 전제", "steward") in _logs(run_round, a)


@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_defer_human_and_size_act_in_both_modes(conn, mode):
    open_round(conn, NOW, mode)
    tracker.setting_set(conn, "steward.focus", "미뤄도 됨: 매뉴얼")
    a, b, c = new_issue(conn, "a"), new_issue(conn, "b"), new_issue(conn, "c")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (c,))
    conn.commit()
    assert _act(conn, "defer", iid=a, why="미뤄도 됨: 매뉴얼")[0] == 200
    assert _act(conn, "human", iid=b, hint="me", why="고객 확인")[0] == 200
    assert _act(conn, "size", iid=c, size="M")[0] == 200
    assert steward.TAG_DEFER in _tags(conn, a)
    rb = tracker.get(conn, b)
    assert steward.TAG_HUMAN in _tags(conn, b) and rb["owner_hint"] == "me" and rb["owner"] == ""
    assert tracker.get(conn, c)["size"] == "M"
    assert ("[정리자 미룸] 미뤄도 됨: 매뉴얼", "steward") in _logs(conn, a)
    assert ("[정리자] 크기 M", "steward") in _logs(conn, c)


# ── 효과 단계의 거절 — 검사 뒤 그새 바뀐 것 ───────────────────────────────

def test_a_register_refusal_after_the_check_is_a_409_and_logs_no_merge(run_round, monkeypatch):
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    monkeypatch.setattr(tracker, "merge_register",
                        lambda conn, ids, title, body: (None, "이미 다른 병합의 원본이다"))
    assert _act(run_round, "merge", ids=f"{a},{b}", title="합침", why="근거") == (
        409, {"ok": False, "msg": "거절 — 이미 다른 병합의 원본이다"})
    assert not [t for i in (a, b) for t, _k in _logs(run_round, i) if t.startswith("[정리자 병합]")]
    assert tracker.get(run_round, a)["state"] == "open"


def test_a_dep_refusal_after_the_check_is_a_409_and_logs_no_dep(run_round, monkeypatch):
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    monkeypatch.setattr(tracker, "add_dep", lambda conn, iid, on: "순환이 된다")
    assert _act(run_round, "dep", iid=a, on=b, why="근거") == (
        409, {"ok": False, "msg": "거절 — 순환이 된다"})
    assert tracker.deps_of(run_round, a) == []
    assert not [t for t, _k in _logs(run_round, a) if t.startswith("[정리자 선행]")]


def test_a_size_a_human_filled_after_the_check_is_not_overwritten(conn, monkeypatch):
    """크기는 조건부 UPDATE 로 쓴다 — 검사와 효과 사이에 사람이 채웠으면 0행이라 그 값이 이긴다."""
    open_round(conn, NOW, "run")
    iid = new_issue(conn, "x")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    conn.commit()
    real_check = steward.check

    def racing_check(conn, action, args, *, now=None):
        reason = real_check(conn, action, args, now=now)
        conn.execute("UPDATE issue SET size='L' WHERE id=?", (iid,))   # 사람이 그새 채웠다
        conn.commit()
        return reason
    monkeypatch.setattr(steward, "check", racing_check)
    assert _act(conn, "size", iid=iid, size="M") == (
        409, {"ok": False, "msg": "거절 — 그새 크기가 채워졌다"})
    assert tracker.get(conn, iid)["size"] == "L"
    assert not [t for t, _k in _logs(conn, iid) if t.startswith("[정리자] 크기")]


# 승인·닫기의 쓰기는 조건부 쓰기로 시작하는 트랜잭션 하나다(최종 리뷰 I-2). 검사 뒤 사람이 판정 칸에서 「내가」를
# 누르면 출처 `steward` 가 담당 게이트를 지나 그 판정을 덮고 띄우거나(승인) 사람이 가져간 이슈를 닫았다(닫기).
RACED_409 = "#{} 는 지금 후보가 아니다 — 검사 뒤 담당·상태가 바뀌었다(사람 판정 등), 아무것도 바꾸지 않았다"


def _human_takes_it_right_after_the_check(monkeypatch, iid, *, decision=False):
    """`check` 를 통과한 바로 뒤 사람이 판정 칸에서 「내가」를 누른다 — 다른 콘솔 스레드(제 연결·제 출처). `decision`
    이면 그새 결정도 하나 생긴다(후보는 열린 결정이 없으니 검사 뒤에만 생길 수 있다)."""
    real_check = steward.check
    errors = []

    def human():
        tracker.set_src("web", f"POST /issues/{iid}/verdict")
        other = tracker.connect()
        try:
            assert tracker.update(other, iid, owner="me") is True
            if decision:
                tracker.add_decision(other, iid, title="질문", body="그새 생긴 결정")
        except Exception as e:                     # noqa: BLE001 — 스레드 예외는 단언으로 드러낸다
            errors.append(e)
        finally:
            other.close()
            tracker.clear_src()

    def racing_check(conn, action, args, *, now=None):
        reason = real_check(conn, action, args, now=now)
        t = threading.Thread(target=human)
        t.start()
        t.join(timeout=30)
        assert errors == []
        return reason
    monkeypatch.setattr(steward, "check", racing_check)


@pytest.mark.parametrize("deps", ["keep", "drop"])
def test_launch_does_not_overwrite_a_human_verdict_that_lands_after_the_check(
        run_round, launched, monkeypatch, deps):
    """담당 쓰기가 「담당 빈칸·열림」일 때만 맞는 조건부 쓰기라 409 「후보가 아니다」다(역할 지시문이 이 머리로 그 이슈를
    두고 넘어간다). 같은 트랜잭션이라 선행·우선순위도 안 바뀌고, 승인 줄도 발사도 없다."""
    iid, dep = _proposed_dep(run_round)
    _human_takes_it_right_after_the_check(monkeypatch, iid)
    code, obj = _act(run_round, "launch", iid=iid, why="근거", deps=deps, prio="high")
    assert (code, obj) == (409, {"ok": False, "msg": "거절 — " + RACED_409.format(iid)})
    row = tracker.get(run_round, iid)
    assert (row["owner"], row["state"], row["prio"]) == ("me", "open", "normal")
    assert [tuple(r) for r in run_round.execute(
        "SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?", (iid,))] == [(dep, 1)]
    assert launched == []
    assert not [t for t, _k in _logs(run_round, iid) if t.startswith(steward.HEAD_LAUNCH)]
    assert steward.actions_today(run_round) == 0
    assert not run_round.in_transaction


def test_close_does_not_close_an_issue_a_human_took_after_the_check(run_round, monkeypatch):
    """닫기도 「담당 빈칸·열림」일 때만 닫는다 — 사람이 가져간 이슈는 열린 채, 그새 생긴 결정도 열린 채다."""
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    _human_takes_it_right_after_the_check(monkeypatch, a, decision=True)
    code, obj = _act(run_round, "close", iid=a, kind="dup", ref=f"#{b}", why="같은 일")
    assert (code, obj) == (409, {"ok": False, "msg": "거절 — " + RACED_409.format(a)})
    row = tracker.get(run_round, a)
    assert (row["owner"], row["state"], row["end_kind"], row["done_at"]) == ("me", "open", "", None)
    assert [d["state"] for d in tracker.decisions(run_round, a)] == ["open"]
    assert not [t for t, _k in _logs(run_round, a) if t.startswith(steward.HEAD_CLOSE)]
    assert tracker.events(run_round, kinds=("close",)) == []
    assert steward.actions_today(run_round) == 0


@pytest.mark.parametrize("deps", ["keep", "drop"])
def test_a_failure_inside_the_launch_batch_applies_nothing(run_round, launched, monkeypatch, deps):
    """승인 묶음(담당·우선순위·선행 확정 또는 제거·승인 줄)은 하나로 커밋된다 — 마지막 승인 줄 쓰기가 죽으면 앞의
    쓰기도 전부 되돌아간다(행은 `updated` 까지 그대로, 제안 선행은 제안 그대로). 담당만 먼저 커밋되면 `--deps`
    처리 전에 tick 이 띄울 수 있다. keep·drop 두 갈래 모두 같은 묶음이다(리뷰 M1)."""
    iid, dep = _proposed_dep(run_round)
    before = tracker.get(run_round, iid)
    real_add_log = tracker.add_log

    def flaky(conn, i, text, **kw):
        if text.startswith(steward.HEAD_LAUNCH):
            raise sqlite3.OperationalError("disk I/O error")
        return real_add_log(conn, i, text, **kw)
    monkeypatch.setattr(tracker, "add_log", flaky)
    with pytest.raises(sqlite3.OperationalError):
        _act(run_round, "launch", iid=iid, why="근거", deps=deps, prio="high")
    assert tracker.get(run_round, iid) == before
    assert [tuple(r) for r in run_round.execute(
        "SELECT dep_id, proposed FROM issue_dep WHERE issue_id=?", (iid,))] == [(dep, 1)]
    assert launched == [] and not run_round.in_transaction


def test_a_failure_inside_the_close_batch_applies_nothing(run_round, monkeypatch):
    """닫기 묶음(닫기·결정 치우기·닫음 줄)도 하나로 커밋된다 — 닫음 줄 쓰기가 죽으면 이슈는 열린 채, 결정도 열린 채다."""
    a, b = new_issue(run_round, "a"), new_issue(run_round, "b")
    real_check = steward.check

    def racing_check(conn, action, args, *, now=None):
        reason = real_check(conn, action, args, now=now)
        tracker.add_decision(conn, a, title="질문", body="그새 생긴 결정")
        return reason
    monkeypatch.setattr(steward, "check", racing_check)
    before = tracker.get(run_round, a)
    real_add_log = tracker.add_log

    def flaky(conn, i, text, **kw):
        if text.startswith(steward.HEAD_CLOSE):
            raise sqlite3.OperationalError("disk I/O error")
        return real_add_log(conn, i, text, **kw)
    monkeypatch.setattr(tracker, "add_log", flaky)
    with pytest.raises(sqlite3.OperationalError):
        _act(run_round, "close", iid=a, kind="dup", ref=f"#{b}", why="같은 일")
    assert tracker.get(run_round, a) == before
    assert [d["state"] for d in tracker.decisions(run_round, a)] == ["open"]
    assert tracker.events(run_round, kinds=("close",)) == []
    assert not run_round.in_transaction


# ── 로그 줄머리 — 세는 쪽(상한·요약)과 같은 글자 ───────────────────────────

def test_the_effect_lines_are_what_the_daily_cap_and_the_digest_count(run_round, launched):
    """효과를 쓰는 쪽과 세는 쪽(`actions_today`·`digest`)이 같은 글자를 쓴다 — 줄머리를 따로 적으면
    어긋난 쪽이 조용히 0건을 센다(상한이 안 걸리고 요약에서 행동이 빠진다)."""
    _n, calls = _calls(run_round)
    for action, args in calls:
        assert _act(run_round, action, **args)[0] == 200, action
    assert steward.actions_today(run_round) == 4            # 승인·닫기·병합·선행만 센다
    d = steward.digest(run_round, "2000-01-01T00:00:00")
    assert d["counts"] == {"승인": 1, "닫음": 1, "병합": 1, "선행": 1, "미룸": 1, "사람 몫": 1,
                           "크기": 1}


def test_suggestions_never_count_toward_the_daily_cap(suggest_round):
    a, b, c = (new_issue(suggest_round, t) for t in "abc")
    assert _act(suggest_round, "launch", iid=a, why="근거")[0] == 200
    assert _act(suggest_round, "close", iid=b, kind="dup", ref=f"#{c}", why="같은 일")[0] == 200
    assert _act(suggest_round, "dep", iid=c, on=a, why="a 뒤")[0] == 200
    assert _act(suggest_round, "merge", ids=f"{a},{b}", title="합침", why="같은 일")[0] == 200
    assert steward.actions_today(suggest_round) == 0


# ── done · sheet ───────────────────────────────────────────────────────────

def test_done_twice_sends_one_digest(suggest_round, emitted):
    """Review Focus 3 — 두 번째 done 은 실행권이 없어 거절되고 요약은 한 번만 간다."""
    first = _act(suggest_round, "done")
    second = _act(suggest_round, "done")
    assert first[0] == 200 and first[1]["msg"].startswith("🗂 이슈 정리자 제안 — 0건")
    assert second == (409, {"ok": False, "msg": "거절 — 실행권이 없다 — 정리 회차 밖이다"})
    assert len(emitted) == 1


def test_sheet_through_act(conn):
    new_issue(conn, "a")
    code, obj = steward.act(conn, "sheet", {}, now=IN_ROUND)
    assert code == 200 and obj["ok"] and "## 이번에 볼 이슈 1건" in obj["text"]
