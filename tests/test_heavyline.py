"""무거운 시험 한 줄의 판정(이슈 #20701, 설계 2.2·4.4) — 순수 함수만."""
import heavyline as hl

NOW = 100_000.0
T, L = "tower", "lg"


def _row(i, cls="session", *, repo="r%s", kind="k", came=0, pc="", running=False, called=0, can=(T, L), bump=0):
    return {"id": i, "cls": cls, "repo": repo % i if "%" in repo else repo, "kind": kind, "came": NOW - 1000 + came, "bump": bump,
            "pc": pc, "called": called, "running": running, "can": can}


def _pc(name, *, takes=True, codes=(), local=False):
    return {"name": name, "ssh": "local" if local else f"u@{name}", "takes": takes, "reasons": [{"code": c} for c in codes]}


def _next(rows, pcs=(T, L), **kw):
    return hl.next_calls(rows, list(pcs), NOW, **kw)


def test_merge_then_batch_then_session_and_first_come():
    rows = [_row(1, "session", came=0), _row(2, "batch", came=5), _row(3, "merge", came=9), _row(4, "merge", came=8)]
    assert _next(rows, (T,)) == {4: T}
    assert _next(rows) == {4: T, 3: L}
    assert _next(rows[:2], (T,)) == {2: T}
    assert _next(rows[:2], (T,), after_merge="came") == {1: T}
    assert _next([rows[3], _row(5, "merge", came=20, bump=1)], (T,)) == {5: T}            # 당긴 요청이 앞


def test_one_run_per_pc():
    rows = [_row(1, pc=L, running=True), _row(2, "merge"), _row(3, "merge", came=1)]
    assert _next(rows) == {2: T}
    assert _next([_row(1, pc=L, running=True), _row(4, pc=T, running=True), _row(2, "merge")]) == {}


def test_one_that_cannot_run_there_lets_the_next_go():
    rows = [_row(1, "merge", can=(T,)), _row(2, "session", can=(T, L)), _row(9, pc=T, running=True)]
    assert _next(rows) == {2: L}
    assert _next(rows, skip_ahead=False) == {}


def test_merges_of_one_repo_go_one_at_a_time():
    rows = [_row(1, "merge", repo="edge", pc=L, running=True), _row(2, "merge", repo="edge"), _row(3, "merge", repo="other", came=5)]
    assert _next(rows) == {3: T}
    assert _next([_row(2, "merge", repo="edge"), _row(4, "merge", repo="edge", came=1)]) == {2: T}
    assert _next(rows[:2] + [_row(5, "session")], skip_ahead=False) == {5: T}             # 저장소 차례를 기다리는 것은 줄을 세우지 않는다
    assert hl.place(2, rows, NOW) == (0, "같은 저장소의 앞 요청을 기다린다")


def test_the_faster_pc_for_that_kind():
    speed = {("esq", L): 15.6, ("esq", T): 17.0, ("wd", T): 17.4, ("wd", L): 24.6}
    assert _next([_row(1, kind="esq")], speed=speed) == {1: L}
    assert _next([_row(1, kind="wd")], speed=speed) == {1: T}
    assert _next([_row(1, kind="new")], speed=speed) == {1: T}
    assert _next([_row(1, kind="half")], speed={("half", L): 9}) == {1: L}


def test_a_called_row_holds_its_pc_then_steps_back_then_returns():
    late = lambda ago: [_row(1, "merge", pc=T, called=NOW - ago, can=(T,)), _row(2, "session", can=(T,))]
    assert _next(late(10)) == {}
    assert _next(late(hl.CALL_S)) == {2: T}
    assert _next(late(hl.CALL_S)[:1]) == {1: T}                                           # 다른 것이 없으면 바로 다시 부른다
    assert _next(late(2 * hl.CALL_S)) == {1: T}


def test_overload_alone_keeps_a_pc_in_the_line():
    board = [_pc(T, takes=False, codes=("busy",), local=True), _pc(L), _pc("x1", takes=False, codes=("off",)),
             _pc("y", takes=False, codes=("busy", "off"))]
    assert hl.open_pcs(board) == [T, L]


def test_a_pc_set_to_take_no_heavy_tests_is_not_in_the_line():
    shut = {"slots": 0, "takes": False, "reasons": [{"code": "noheavy"}, {"code": "busy"}]}
    assert hl.open_pcs([{**_pc(L), **shut}]) == []                              # 과부하가 겹쳐도 열리지 않는다
    board = [{**_pc(T, local=True), "slots": 0}, {**_pc(L), "slots": 4}, {**_pc("x1"), "slots": 1}]
    assert hl.open_pcs(board) == [L, "x1"] == list(hl.eligible(_row(1), board, NOW))


def test_hot_tower_waits_for_another_pc_first():
    hot, cool = _pc(T, takes=False, codes=("busy",), local=True), _pc(T, local=True)
    can = lambda row, board, **kw: hl.eligible(row, board, NOW, hot_wait=1200, **kw)
    young, old = _row(1, came=0), _row(1, came=-200)                                      # 1000초·1200초 전에 왔다
    assert can(young, [hot, _pc(L)]) == (L,) and can(old, [hot, _pc(L)]) == (T, L)
    assert can(young, [cool, _pc(L)]) == (T, L)
    assert can(_row(1, "merge"), [hot, _pc(L)]) == (T, L)
    assert can(young, [hot]) == (T,) == can(young, [hot, _pc(L)], skip={L}) == can(young, [hot, _pc(L)], remote=False)
    assert can(young, [hot, _pc(L)], tower=False) == (L,)
    assert can(young, [hot], tower=False) == ()


def test_place_says_how_many_are_ahead_and_why():
    rows = [_row(1, pc=T, running=True), _row(2, "merge", can=(L,)), _row(3, "session", can=(T, L)), _row(4, "session", came=3, can=())]
    assert hl.place(3, rows, NOW) == (1, "tower·lg 가 비면 시작한다")
    assert hl.place(4, rows, NOW) == (2, "받는 PC 가 없다")
    assert hl.place(1, rows, NOW) == hl.place(99, rows, NOW) == (0, "")
