"""#914 Task 5 — 관리인 판정 층: 정책 검사(spec 5.2)·실행권·태그 초기화·게이트."""
import pytest

import config
import steward
import tracker
from helpers import new_issue, open_round

NOW = "2026-10-06T09:00:00"
IN_ROUND = "2026-10-06T09:30:00"
WHY = "가" * 20     # 전제 소멸(void)이 요구하는 spec 5.2 의 20자까지 채운 근거
CAPPED = ("launch", "close", "merge", "dep")      # 하루 상한이 걸리는 넷(spec 5.2) — 모듈 상수를 안 읽는다


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def rnd(conn):
    """관리인 회차 하나 — 잡 행(켜짐)과 09:00 에 연 실행권(제안 모드)."""
    return open_round(conn, NOW)


def _check(conn, action, **args):
    return steward.check(conn, action, {k: str(v) for k, v in args.items()},
                         now=IN_ROUND)


def _blank_size(conn, iid):
    """크기 칸을 비운다 — 크기 게이트(#703) 앞에 만들어진 옛 행의 모양이다(`create` 는 못 만든다)."""
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    conn.commit()


def _valid(conn):
    """행동마다 지금 통과하는 인자 한 벌 — 정책 표(spec 5.2)의 허용 쪽 한 줄씩."""
    tracker.setting_set(conn, "steward.focus", "미뤄도 됨: 매뉴얼")
    a, b, blank = new_issue(conn, "a"), new_issue(conn, "b"), new_issue(conn, "빈칸")
    _blank_size(conn, blank)
    return {"launch": {"iid": a, "why": WHY},
            "close": {"iid": a, "kind": "dup", "ref": f"#{b}", "why": WHY},
            "merge": {"ids": f"{a},{b}", "title": "합침", "why": WHY},
            "dep": {"iid": a, "on": b, "why": WHY},
            "defer": {"iid": a, "why": WHY},
            "human": {"iid": a, "hint": "me", "why": WHY},
            "size": {"iid": blank, "size": "M"},
            "done": {}}


def _counted(conn, iid, n):
    """실행 모드가 남기는 효과 줄 n 건 — 하루 상한이 세는 줄머리(`COUNTED`)다."""
    for _ in range(n):
        tracker.add_log(conn, iid, f"{steward.HEAD_LAUNCH} 근거 — launched",
                        src=("steward", "launch"))


def _suggested(conn, iid, n):
    """제안 모드가 남기는 줄 n 건 — 줄머리가 달라 하루 상한이 안 센다."""
    for _ in range(n):
        tracker.add_log(conn, iid, "[정리자 제안] 승인 — 근거", src=("steward", "launch"))


# ── 공통 관문: 잡·실행권·후보 ──────────────────────────────────────────────

def test_every_action_has_a_passing_call(rnd):
    """허용 쪽 — 정책 표의 여덟 행이 각자 통과하는 호출을 가진다(거절 쪽은 아래 개별 테스트)."""
    for action, args in _valid(rnd).items():
        assert _check(rnd, action, **args) is None, action


def test_a_disabled_job_refuses_everything(rnd):
    calls = _valid(rnd)
    tracker.batch_set_enabled(rnd, tracker.batch_job_by_key(rnd, steward.JOB_KEY)["id"], False)
    for action, args in calls.items():
        assert "꺼져 있다" in _check(rnd, action, **args), action


def test_no_lease_refuses(conn):
    tracker.batch_job_create(conn, steward.JOB_KEY, steward.JOB_KEY, "이슈 정리")
    for action, args in _valid(conn).items():
        assert _check(conn, action, **args) == "실행권이 없다 — 정리 회차 밖이다", action


def test_action_after_expiry_is_refused(rnd):
    for action, args in _valid(rnd).items():
        late = steward.check(rnd, action, {k: str(v) for k, v in args.items()},
                             now="2026-10-06T11:00:00")
        assert late == "실행권이 없다 — 정리 회차 밖이다", action


def test_action_after_human_verdict_is_refused(rnd):
    """Review Focus 1 — sheet 와 행동 사이에 사람이 판정 칸에서 먼저 처리했다."""
    iid = new_issue(rnd, "sheet 에 실린 이슈")
    assert _check(rnd, "launch", iid=iid, why="근거") is None
    tracker.set_src("web", "판정 칸")
    tracker.update(rnd, iid, owner="me")
    tracker.clear_src()
    assert "후보가 아니다" in _check(rnd, "launch", iid=iid, why="근거")
    assert tracker.get(rnd, iid)["owner"] == "me"


def test_an_empty_why_and_an_unknown_action_are_refused(rnd):
    iid = new_issue(rnd, "x")
    assert _check(rnd, "launch", iid=iid, why="  ") == "근거(--why)가 비었다"
    assert _check(rnd, "bogus", iid=iid) == "모르는 행동이다: bogus"
    assert _check(rnd, "launch", iid="abc", why="근거") == "이슈 번호가 아니다"
    assert _check(rnd, "launch", iid=99999, why="근거") == "없는 이슈다: #99999"


@pytest.mark.parametrize("action", ["launch", "close", "merge", "dep", "defer", "human"])
def test_the_judging_actions_need_a_why(rnd, action):
    args = _valid(rnd)[action]
    assert _check(rnd, action, **args) is None
    assert _check(rnd, action, **{**args, "why": " "}) == "근거(--why)가 비었다"


def test_check_writes_nothing(rnd):
    """정책 검사는 읽기만 한다 — 통과든 거절이든 DB 가 한 글자도 안 바뀐다(계획 Global Constraints)."""
    calls = _valid(rnd)
    before = "\n".join(rnd.iterdump())
    for action, args in calls.items():
        assert _check(rnd, action, **args) is None
        _check(rnd, action, **{**args, "why": ""})               # 거절 쪽도 쓰지 않는다
        steward.check(rnd, action, {k: str(v) for k, v in args.items()},
                      now="2026-10-06T12:00:00")                # 실행권 밖
    _check(rnd, "bogus")
    assert "\n".join(rnd.iterdump()) == before


# ── 행동별 추가 조건(spec 5.2) ─────────────────────────────────────────────

@pytest.mark.parametrize("size, ok", [("S", True), ("M", True), ("L", False)])
def test_launch_takes_only_s_and_m(rnd, size, ok):
    iid = new_issue(rnd, "x", size=size)
    assert (_check(rnd, "launch", iid=iid, why="근거") is None) is ok


def test_launch_refuses_a_blank_size(rnd):
    iid = new_issue(rnd, "x")
    _blank_size(rnd, iid)
    assert "빈칸" in _check(rnd, "launch", iid=iid, why="근거")


def test_launch_with_a_proposed_dep_needs_a_choice(rnd):
    dep = new_issue(rnd, "선행")
    iid = new_issue(rnd, "후행")
    assert tracker.add_dep(rnd, iid, dep) is None
    rnd.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=?", (iid,))
    rnd.commit()
    assert "--deps" in _check(rnd, "launch", iid=iid, why="근거")
    assert _check(rnd, "launch", iid=iid, why="근거", deps="keep") is None
    assert _check(rnd, "launch", iid=iid, why="근거", deps="drop") is None
    assert "keep·drop" in _check(rnd, "launch", iid=iid, why="근거", deps="maybe")
    assert "high" in _check(rnd, "launch", iid=iid, why="근거", deps="keep", prio="low")
    assert _check(rnd, "launch", iid=iid, why="근거", deps="keep", prio="high") is None


def test_close_dup_needs_another_existing_issue(rnd):
    a, b = new_issue(rnd, "a"), new_issue(rnd, "b")
    assert "--ref" in _check(rnd, "close", iid=a, kind="dup", why="근거")
    assert "자기 자신" in _check(rnd, "close", iid=a, kind="dup", ref=f"#{a}", why="근거")
    assert "없는 이슈" in _check(rnd, "close", iid=a, kind="dup", ref="#99999", why="근거")
    assert _check(rnd, "close", iid=a, kind="dup", ref=f"#{b}", why="근거") is None


def test_close_done_needs_a_closed_issue_or_a_known_commit(rnd, monkeypatch):
    a, still_open, closed = new_issue(rnd, "a"), new_issue(rnd, "열림"), new_issue(rnd, "닫힘")
    tracker.update(rnd, closed, state="done", end_kind="완료")
    assert "안 닫혔다" in _check(rnd, "close", iid=a, kind="done",
                                  ref=f"#{still_open}", why="근거")
    assert _check(rnd, "close", iid=a, kind="done", ref=f"#{closed}", why="근거") is None
    assert "없는 이슈" in _check(rnd, "close", iid=a, kind="done", ref="#99999", why="근거")
    assert "없는 이슈" in _check(rnd, "close", iid=a, kind="done", ref="#abc", why="근거")
    monkeypatch.setattr(steward, "_commit_exists", lambda sha: sha == "abc1234")
    assert _check(rnd, "close", iid=a, kind="done", ref="abc1234", why="근거") is None
    assert "못 찾았다" in _check(rnd, "close", iid=a, kind="done", ref="def5678", why="근거")
    assert "sha" in _check(rnd, "close", iid=a, kind="done", ref="고쳐짐", why="근거")


def test_close_void_needs_a_long_reason(rnd):
    a = new_issue(rnd, "a")
    assert "20자" in _check(rnd, "close", iid=a, kind="void", why="짧다")
    assert _check(rnd, "close", iid=a, kind="void", why="가" * 20) is None
    assert "dup·done·void" in _check(rnd, "close", iid=a, kind="later", why="근거")


def test_commit_exists_looks_in_both_repos(monkeypatch):
    import gitlog
    seen = []

    def resolve(path, sha):
        seen.append(path)
        if path == "/repo/edge":
            raise gitlog.NotFound("없음")
        return "f" * 40
    monkeypatch.setattr(config, "merge_repo", lambda key: {"path": f"/repo/{key}"})
    monkeypatch.setattr(gitlog, "resolve", resolve)
    assert steward._commit_exists("abc1234") is True
    assert seen == ["/repo/edge", "/repo/claude"]


def test_commit_exists_looks_in_every_registered_repo(monkeypatch):
    """등록 행이 셋(`edge`·`claude`·`watchdog`)이면 셋째 저장소에서도 커밋을 찾는다 — 저장소 키를 코드에 박지 않는다
    (이슈 #2294 판 A 작업 3)."""
    import gitlog
    seen = []

    def resolve(path, sha):
        seen.append(path)
        if path != "/repo/watchdog":
            raise gitlog.NotFound("없음")
        return "f" * 40
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {"path": "/repo/watchdog", "base": "main"})
    monkeypatch.setattr(config, "merge_repo", lambda key: config.MERGE_REPOS.get(key) and {"path": f"/repo/{key}"})
    monkeypatch.setattr(gitlog, "resolve", resolve)
    assert steward._commit_exists("abc1234") is True
    assert seen == ["/repo/edge", "/repo/claude", "/repo/watchdog"]


def test_commit_exists_is_false_when_git_fails(monkeypatch):
    import gitlog

    def broken(path, sha):
        raise gitlog.GitError("손상")
    monkeypatch.setattr(config, "merge_repo", lambda key: {"path": f"/repo/{key}"})
    monkeypatch.setattr(gitlog, "resolve", broken)
    assert steward._commit_exists("abc1234") is False


def test_merge_needs_two_to_five_small_candidates(rnd):
    a, b = new_issue(rnd, "a"), new_issue(rnd, "b")
    big = new_issue(rnd, "큰 것", size="L")
    assert "2~5" in _check(rnd, "merge", ids=f"{a}", title="합침", why="근거")
    six = ",".join(str(new_issue(rnd, f"n{i}")) for i in range(6))
    assert "2~5" in _check(rnd, "merge", ids=six, title="합침", why="근거")
    assert "S·M 만" in _check(rnd, "merge", ids=f"{a},{big}", title="합침", why="근거")
    assert "제목" in _check(rnd, "merge", ids=f"{a},{b}", title=" ", why="근거")
    assert "번호가 아니다" in _check(rnd, "merge", ids=f"{a},x", title="합침", why="근거")
    assert "없는 이슈" in _check(rnd, "merge", ids=f"{a},99999", title="합침", why="근거")
    assert _check(rnd, "merge", ids=f"{a},{b}", title="합침", why="근거") is None


def test_merge_refuses_a_non_candidate_or_a_merge_source(rnd, monkeypatch):
    a, b, c = new_issue(rnd, "a"), new_issue(rnd, "b"), new_issue(rnd, "c")
    tracker.set_src("web", "t")
    tracker.update(rnd, c, owner="me")
    tracker.clear_src()
    assert "후보가 아니다" in _check(rnd, "merge", ids=f"{a},{c}", title="합침", why="근거")
    monkeypatch.setattr(tracker, "is_merge_source", lambda conn, i: i == b)
    assert "다른 병합의 원본" in _check(rnd, "merge", ids=f"{a},{b}", title="합침", why="근거")


def test_dep_follows_add_deps_rules(rnd):
    a, b = new_issue(rnd, "a"), new_issue(rnd, "b")
    assert "자기 자신" in _check(rnd, "dep", iid=a, on=a, why="근거")
    assert "번호가 아니다" in _check(rnd, "dep", iid=a, on="x", why="근거")
    assert _check(rnd, "dep", iid=a, on=b, why="근거") is None
    assert tracker.add_dep(rnd, b, a) is None
    assert "순환" in _check(rnd, "dep", iid=a, on=b, why="근거")
    done = new_issue(rnd, "끝남")
    tracker.update(rnd, done, state="done", end_kind="완료")
    assert "이미 완료" in _check(rnd, "dep", iid=a, on=done, why="근거")


def test_defer_needs_a_focus_memo(rnd):
    a = new_issue(rnd, "a")
    assert "메모가 비어" in _check(rnd, "defer", iid=a, why="미뤄도 됨: 매뉴얼")
    tracker.setting_set(rnd, "steward.focus", "미뤄도 됨: 매뉴얼")
    assert _check(rnd, "defer", iid=a, why="미뤄도 됨: 매뉴얼") is None


def test_human_needs_a_known_hint(rnd):
    a = new_issue(rnd, "a")
    assert "claude·me·drop" in _check(rnd, "human", iid=a, hint="maybe", why="이유")
    assert _check(rnd, "human", iid=a, hint="me", why="이유") is None


def test_size_fills_only_a_blank(rnd):
    a = new_issue(rnd, "a")
    assert "이미 S" in _check(rnd, "size", iid=a, size="M")
    _blank_size(rnd, a)
    assert _check(rnd, "size", iid=a, size="M") is None
    assert "S·M·L" in _check(rnd, "size", iid=a, size="XL")


# ── 하루 상한(spec 5.2) — 모드와 상관없이 걸리고, 제안 기록은 안 센다 ────────

def test_daily_cap_boundary_in_run_mode(conn):
    open_round(conn, NOW, mode="run")
    filler, a = new_issue(conn, "기록용"), new_issue(conn, "a")
    _counted(conn, filler, 29)
    assert _check(conn, "launch", iid=a, why="근거") is None
    _counted(conn, filler, 1)
    assert "하루 상한 30건" in _check(conn, "launch", iid=a, why="근거")
    assert _check(conn, "human", iid=a, hint="me", why="이유") is None    # 사람 몫은 안 센다


@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_suggestion_lines_never_count_toward_the_cap(conn, mode):
    """제안 모드 회차가 남긴 줄은, 그날 실행 모드로 바꾼 뒤에도 상한에 안 든다."""
    open_round(conn, NOW, mode=mode)
    filler, a = new_issue(conn, "기록용"), new_issue(conn, "a")
    _suggested(conn, filler, 30)
    assert steward.actions_today(conn) == 0
    assert _check(conn, "launch", iid=a, why="근거") is None


@pytest.mark.parametrize("mode", ["suggest", "run"])
def test_the_cap_refuses_the_four_effects_in_either_mode(conn, mode):
    """제안 모드도 상한 검사를 면제받지 않는다 — 앞서 실행 모드였던 날의 효과 줄이 30건이면 닿는다."""
    open_round(conn, NOW, mode=mode)
    calls = _valid(conn)
    _counted(conn, calls["launch"]["iid"], 30)
    assert steward.round_mode(conn) == mode
    for action, args in calls.items():
        got = _check(conn, action, **args)
        if action in CAPPED:
            assert got is not None and "하루 상한 30건" in got, action
        else:
            assert got is None, action          # defer·human·size 는 안 세고, done 은 늘 닫을 수 있다


# ── 어휘·번호 읽기 ────────────────────────────────────────────────────────

def test_every_action_has_a_label():
    assert set(steward.ACTION_LABEL) == set(steward.ACTIONS)


@pytest.mark.parametrize("raw, want", [
    ("12", 12), ("#12", 12), (" #12 ", 12), ("123456789", 123456789),
    ("1234567890", None), pytest.param("9" * 5000, None, id="5000-digits"),
    ("", None), (None, None), ("#", None), ("1a", None), ("-3", None),
    pytest.param("²", None, id="superscript-two")])
def test_int_takes_only_short_issue_numbers(raw, want):
    """`int()` 가 4300자리 넘는 숫자·`²` 같은 글자에서 ValueError(→ 500)를 내는 함정을 막는다."""
    assert steward._int(raw) == want


def test_merge_ids_keep_order_and_drop_duplicates_and_junk():
    assert steward._merge_ids({"ids": "#5, 3,5,x,,7"}) == [5, 3, 7]
    assert steward._merge_ids({}) == []


# ── 실행권·태그 초기화·게이트 ──────────────────────────────────────────────

def test_open_lease_opens_two_hours(conn):
    ok, line = steward.open_lease(conn, NOW)
    assert ok and line.startswith("실행권 09:00~11:00 · 모드 제안")
    s = steward.lease_state(conn, "2026-10-06T10:59:00")
    assert s["open"] and s["opened"] == NOW and s["until"] == "2026-10-06T11:00:00"
    steward.close_lease(conn)
    s = steward.lease_state(conn, "2026-10-06T10:59:00")
    assert s["open"] is False and s["opened"] == NOW      # 여는 시각은 요약 중복 방지 키로 남는다


def test_open_lease_resets_tags_only_when_mode_or_memo_changed(conn):
    steward.open_lease(conn, NOW)                       # 첫 회차가 모드·메모를 찍는다
    s = new_issue(conn, "제안됨", tags=steward.TAG_SUGGEST)
    d = new_issue(conn, "미룸", tags=steward.TAG_DEFER)
    steward.open_lease(conn, "2026-10-06T13:00:00")     # 그대로 — 둘 다 남는다
    assert steward.TAG_SUGGEST in tracker.get(conn, s)["tags"]
    assert steward.TAG_DEFER in tracker.get(conn, d)["tags"]
    tracker.setting_set(conn, "steward.mode", "run")
    assert steward.round_mode(conn) == "suggest"        # 회차 도중엔 찍어 둔 모드가 이긴다
    _ok, line = steward.open_lease(conn, "2026-10-06T17:00:00")
    assert steward.TAG_SUGGEST not in tracker.get(conn, s)["tags"]
    assert steward.TAG_DEFER in tracker.get(conn, d)["tags"]
    assert "제안 1건을 다시 본다" in line and steward.round_mode(conn) == "run"
    tracker.setting_set(conn, "steward.focus", "미뤄도 됨: 없음")
    _ok, line = steward.open_lease(conn, "2026-10-07T09:00:00")
    assert steward.TAG_DEFER not in tracker.get(conn, d)["tags"]
    assert "미룬 1건을 다시 본다" in line


def test_a_mode_change_strips_the_tag_even_from_a_closed_issue(conn):
    """spec 5.7 은 「전부 뗀다」 — 그 사이 사람이 닫은 이슈의 옛 제안 태그도 남기지 않는다."""
    steward.open_lease(conn, NOW)
    gone = new_issue(conn, "닫힌 제안", tags=steward.TAG_SUGGEST)
    tracker.update(conn, gone, state="done", end_kind="완료")
    tracker.setting_set(conn, "steward.mode", "run")
    steward.open_lease(conn, "2026-10-06T13:00:00")
    assert steward.TAG_SUGGEST not in tracker.get(conn, gone)["tags"]


def test_has_work_folds_on_an_open_lease_or_no_candidates(conn):
    assert steward.has_work(conn, NOW) == (False, "볼 이슈 0건")
    new_issue(conn, "a")
    assert steward.has_work(conn, NOW) == (True, "볼 이슈 1건")
    steward.open_lease(conn, NOW)
    assert steward.has_work(conn, "2026-10-06T10:00:00") == (
        False, "앞 회차 실행권이 아직 열려 있다")
    assert steward.has_work(conn, "2026-10-06T11:00:00") == (True, "볼 이슈 1건")
