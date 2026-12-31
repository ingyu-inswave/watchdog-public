"""진 시험만 다시 도는 명령이 없는 저장소는 혼자 돈 게이트가 지면 한 번 더 돈다(이슈 #20837 판 2, 설계서 3.2).

그물의 축: ① 첫 빨강은 줄을 세우지도 수리 세션을 띄우지도 않고 뒤의 요청이 먼저 간다 ② 다시 돌아 초록이면 머지하고 앞 판에서 진 시험을
flaky 표에 남긴다 ③ 또 지면 두 판을 견준 표지를 달고 떨어진다 ④ 줄의 글이 덮이든 워커가 죽든 두 번 넘게 안 돈다.

저장소는 진짜다. 게이트는 `plan` 의 n 번째 목록을 진 시험으로 찍는 가짜 스크립트다. 둘째 빨강 뒤에 줄이 서는지는 여기서 안 잰다."""
import json
import sqlite3
import sys

import pytest

import config
import defaults
import gatefail
import gatelog
import helpers
import merge_worker
import tracker
from test_merge_bundle import pack  # noqa: F401 — fixture 재사용
from test_merge_worker import _sh, conn, repo  # noqa: F401
from test_merge_worker_line import _epoch, line  # noqa: F401

A, B, C, D = (f"com.x.{n}Test > {n.lower()}()" for n in "ABCD")
GATE = '''import json, os, sys
d = os.environ["RED_DIR"]
with open(os.path.join(d, "calls"), "a") as f:
    f.write("x\\n")
n = len(open(os.path.join(d, "calls")).readlines())
plan = json.load(open(os.path.join(d, "plan")))
bad = plan[min(n, len(plan)) - 1]
print("> Task :app:test")
for name in bad:
    print(name if name.startswith("> Task ") or name == "?" else name + " FAILED")
print("시험 : 실행됨")
sys.exit(1 if bad else 0)
'''


class Rig:
    def __init__(self, conn, repo, d):                             # noqa: F811
        self.conn, self.repo, self.d, self.repairs, self.notes = conn, repo, d, [], []

    def plan(self, *runs):
        """판마다 진 시험들. 마지막 것이 그 뒤로 되풀이된다. `?` 는 이름 없이 진 것이다."""
        (self.d / "plan").write_text(json.dumps(runs))

    def calls(self):
        p = self.d / "calls"
        return len(p.read_text().splitlines()) if p.exists() else 0

    def request(self, branch="feature", iid=None):
        iid = iid or tracker.create(self.conn, branch, size="M")
        rid = tracker.merge_req_create(self.conn, iid, branch, "초록")
        tracker.merge_req_mark(self.conn, rid, "approved", "")
        return rid

    def req(self, rid):
        return tracker.merge_req(self.conn, rid)

    def again(self, rid):
        return json.loads(self.req(rid)["again"] or "{}")

    def flaky(self):
        return [tuple(r) for r in self.conn.execute("SELECT mr_id, lane, test FROM merge_flaky ORDER BY id")]

    def quiet(self):
        """줄도 수리도 알림도 없다."""
        return not (self.repairs or self.notes or tracker.setting_get(self.conn, merge_worker.halt_key("edge"), ""))

    def logs(self, rid, head):
        return [e["text"] for e in tracker.logs(self.conn, self.req(rid)["issue_id"]) if e["text"].startswith(head)]

    def measured(self):
        """develop 의 끝을 초록으로 잰 기록이 있다 — 진 요청이 줄을 안 세우고 그 요청 탓의 표지를 지닌다."""
        tracker.setting_set(self.conn, merge_worker.green_key("edge"), _sh(self.repo, "rev-parse", "develop"))

    def move_base(self, name="c.txt"):
        """브랜치가 base 를 안 담게 한다 — 담으면 게이트를 건너뛴다."""
        (self.repo / name).write_text("base 전진\n")
        _sh(self.repo, "add", name)
        _sh(self.repo, "commit", "-m", "base moves")


@pytest.fixture
def rig(repo, conn, tmp_path, monkeypatch):                        # noqa: F811
    helpers.take_seat(monkeypatch)
    d = tmp_path / "red"
    d.mkdir()
    (d / "gate.py").write_text(GATE)
    monkeypatch.setenv("RED_DIR", str(d))
    spec = config.MERGE_REPOS["edge"]
    for k in ("remote", "gate_ledger", "gate_bundle", "skip_check"):
        monkeypatch.delitem(spec, k, raising=False)
    for k, v in {"gate": [sys.executable, str(d / "gate.py")], "gate_marks": ("시험 : 실행됨",), "gate_timeout": 60}.items():
        monkeypatch.setitem(spec, k, v)
    r = Rig(conn, repo, d)
    r.move_base()
    monkeypatch.setattr(merge_worker, "launch_repair", lambda row, verdict, detail: r.repairs.append((row, verdict, detail)))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: r.notes.append((title, msg)))
    return r


def _first_red(rig, rid):
    """한 판 돌리고, 조용히 줄로 돌아갔는지 본다 → 행의 글."""
    ok, summary, verdict = merge_worker.process(rid)
    row = rig.req(rid)
    assert (ok, verdict, row["state"]) == (False, "held", "approved"), summary
    assert row["detail"].startswith(merge_worker.AGAIN_WAIT + "앞 판에서 진 시험: ") and rig.quiet()
    return row["detail"]


# ── 첫 빨강 ─────────────────────────────────────────────

def test_first_red_goes_back_in_line(rig):
    rig.plan([A, B, C, D])
    rid = rig.request()
    dev = _sh(rig.repo, "rev-parse", "develop")
    said = _first_red(rig, rid)
    assert all(n in said for n in (A, B, C)) and D not in said and said.endswith("외 1건")
    cell = rig.again(rid)
    assert cell["why"] == "게이트가 졌다" and cell["tests"] == [["gradle", n] for n in (A, B, C, D)]
    assert abs(_epoch(cell["at"]) - _epoch(tracker._now())) < 60 and "last" not in cell
    assert cell["tip"] == _sh(rig.repo, "rev-parse", "feature"), "게이트한 브랜치 끝을 온전한 sha 로 적는다"
    assert _sh(rig.repo, "rev-parse", "develop") == dev and rig.flaky() == []


def test_the_next_request_goes_in_between(rig):
    _sh(rig.repo, "checkout", "-q", "-b", "other", "develop~1")
    (rig.repo / "o.txt").write_text("o\n")
    _sh(rig.repo, "add", "o.txt")
    _sh(rig.repo, "commit", "-m", "other")
    _sh(rig.repo, "checkout", "-q", "develop")
    rig.plan([A], [])
    first, second = rig.request(), rig.request("other")
    out = merge_worker.drain(repo="edge")
    assert (out["held"], out["merged"], out["failed"], out["stopped"]) == (1, 1, 0, False), out
    assert [rig.req(r)["state"] for r in (first, second)] == ["approved", "merged"] and rig.quiet()


# ── 둘째 판이 초록 ─────────────────────────────────────────────

def test_second_green_merges_and_writes_the_flaky_table(rig):
    rig.plan([A, B], [])
    rid = rig.request()
    _first_red(rig, rid)
    assert merge_worker.process(rid)[2] == "ok"
    assert rig.flaky() == [(rid, "gradle", A), (rid, "gradle", B)] and rig.calls() == 2
    done, = rig.logs(rid, tracker.MERGED_LOG_HEAD)
    assert f"다시 도니 통과: {A}, {B}" in done


def test_a_branch_changed_in_between_is_not_a_flaky_pass(rig):
    """다시 서 있는 사이 브랜치에 커밋이 들어왔다 — 초록은 고친 덕일 수 있어 앞 판의 시험을 흔들렸다고 적지 않는다."""
    rig.plan([A], [])
    rid = rig.request()
    _first_red(rig, rid)
    _sh(rig.repo, "checkout", "-q", "feature")
    (rig.repo / "fix.txt").write_text("고침\n")
    _sh(rig.repo, "add", "fix.txt")
    _sh(rig.repo, "commit", "-m", "fix")
    _sh(rig.repo, "checkout", "-q", "develop")
    assert merge_worker.process(rid)[2] == "ok" and rig.calls() == 2
    assert rig.flaky() == [] and "다시 도니 통과" not in rig.logs(rid, tracker.MERGED_LOG_HEAD)[0]


def test_a_mark_without_a_tip_still_counts_the_pass(rig):
    """끝을 모르면(이 열쇠가 없던 칸) 견줄 것이 없다."""
    rid = rig.request()
    tracker.merge_req_set_again(rig.conn, rid, json.dumps({"why": "게이트가 졌다", "tests": [["gradle", A]], "at": tracker._now()}))
    rig.plan([])
    assert merge_worker.process(rid)[2] == "ok"
    assert rig.flaky() == [(rid, "gradle", A)]


@pytest.mark.parametrize("line_,lane,name", [
    ("?", *gatefail.UNREAD), ("> Task :app:lint FAILED", "gradle", "> Task :app:lint")])
def test_what_is_not_a_test_opens_no_issue(rig, line_, lane, name):
    """표에는 남지만 레인 하나나 「못 읽음」을 고치라는 이슈는 맡을 사람이 없다."""
    for i in range(merge_worker.FLAKY_ACROSS_AT + 1):
        rig.plan([line_], [])
        (rig.d / "calls").unlink(missing_ok=True)
        if i:
            rig.repo.joinpath(f"n{i}").write_text("x\n")
            _sh(rig.repo, "checkout", "-q", "-b", f"b{i}", "develop~1")
            _sh(rig.repo, "add", f"n{i}")
            _sh(rig.repo, "commit", "-m", f"b{i}")
            _sh(rig.repo, "checkout", "-q", "develop")
        rid = rig.request(f"b{i}" if i else "feature")
        _first_red(rig, rid)
        assert merge_worker.process(rid)[2] == "ok"
        assert rig.flaky()[-1] == (rid, lane, name)
    assert rig.conn.execute("SELECT COUNT(*) FROM issue_task WHERE source LIKE 'merge-flaky:%'").fetchone()[0] == 0


def test_a_merge_without_the_gate_is_not_a_pass(rig):
    """그새 브랜치가 base 를 담아 게이트를 건너뛴 머지다 — 앞 판의 시험은 다시 돈 적이 없다."""
    rig.plan([A])
    rid = rig.request()
    _first_red(rig, rid)
    _sh(rig.repo, "checkout", "-q", "feature")
    _sh(rig.repo, "merge", "--no-edit", "develop")
    _sh(rig.repo, "checkout", "-q", "develop")
    assert merge_worker.process(rid)[2] == "ok" and rig.calls() == 1
    assert rig.flaky() == [] and "다시 도니 통과" not in rig.logs(rid, tracker.MERGED_LOG_HEAD)[0]


@pytest.mark.parametrize("skip,wrote", [("allow", False), ("same-tree", True)])
def test_only_a_green_of_the_same_tree_is_a_pass(rig, monkeypatch, skip, wrote):
    """허용 목록 생략은 그 트리를 아무도 안 돌았다. 같은 트리의 초록 기록은 누가 돈 것이다."""
    rig.plan([A], [])
    rid = rig.request()
    _first_red(rig, rid)
    real = merge_worker.run_gate

    def gate(*a, **kw):
        ok, _summary, gated = real(*a, **kw)
        return ok, f"{merge_worker.LEDGER_REUSE_HEAD}: x", dict(gated, skip=skip)
    monkeypatch.setattr(merge_worker, "run_gate", gate)
    assert merge_worker.process(rid)[2] == "ok"
    assert rig.flaky() == ([(rid, "gradle", A)] if wrote else [])


# ── 둘째 판도 빨강 ─────────────────────────────────────────────

TASK = "> Task :app:lint"


@pytest.mark.parametrize("one,two,tail", [
    ([A, B], [B, C], merge_worker.MINE_HEAD + B),
    ([A], [B], f"{merge_worker.TWICE_HEAD}{A} / {B}"),
    (["?"], ["?"], f"진 시험: {gatefail.UNREAD[1]} / {gatefail.UNREAD[1]}"),
    ([TASK + " FAILED"], [TASK + " FAILED"], f"{merge_worker.TWICE_HEAD}{TASK} / {TASK}"),
    ([TASK + " FAILED"], [A], f"{merge_worker.TWICE_HEAD}{TASK} / {A}")])
def test_second_red_says_what_failed_in_both(rig, one, two, tail):
    rig.measured()
    rig.plan(one, two)
    rid = rig.request()
    _first_red(rig, rid)
    before = rig.again(rid)
    ok, summary, _verdict = merge_worker.process(rid)
    row = rig.req(rid)
    assert (ok, row["state"], row["detail"]) == (False, "failed", summary) and rig.calls() == 2 and rig.flaky() == []
    assert f" — {tail}" in row["detail"]
    cell = rig.again(rid)
    assert {k: cell[k] for k in before} == before
    assert [tuple(t) for t in cell["last"]] == gatefail.failed(gatelog.read(rid))
    (sent, verdict, detail), = rig.repairs
    assert (verdict, detail) == ("gate_red", summary) and json.loads(sent["again"]) == cell, "수리 지시문이 이번 판까지 본다"


def test_repair_prompt_lists_both_runs(rig):
    rig.plan([A, B], [B, C])
    rid = rig.request()
    _first_red(rig, rid)
    row = rig.req(rid)
    assert "앞 판에서 진 시험" not in merge_worker.repair_prompt(row, "conflict", "충돌: x")
    merge_worker.process(rid)
    row = rig.req(rid)
    text = merge_worker.repair_prompt(row, "gate_red", row["detail"])
    assert f"- 앞 판에서 진 시험: `{A}`, `{B}`\n- 이번 판에서 진 시험: `{B}`, `{C}`\n" in text
    assert "앞 판에서 진 시험" not in merge_worker.repair_prompt(dict(row, again=""), "gate_red", "게이트 종료코드 1")


def test_a_test_that_failed_twice_is_not_left_to_another_issue(rig):
    """다른 이슈가 맡은 시험이라도 두 판에서 졌으면 여기서 고친다. 한 판에서만 진 것은 그 이슈의 것이다."""
    owner = tracker.create(rig.conn, "흔들리는 시험", size="S")
    for t in (B, C):
        tracker.merge_flaky_issue_set(rig.conn, "edge", t, owner)
    rig.plan([A, B], [B, C])
    rid = rig.request()
    _first_red(rig, rid)
    merge_worker.process(rid)
    row = rig.req(rid)
    known = merge_worker._known_flaky(rig.conn, row, "gate_red", row["detail"])
    assert known == [(C, owner)]
    assert "목록이 잘렸다" not in merge_worker.repair_prompt(row, "gate_red", row["detail"] + " 외 2건", flaky=known)


def test_off_drops_at_the_first_red(rig):
    rig.measured()
    defaults.put(rig.conn, "gate.red_again", "off")
    rig.plan([A])
    rid = rig.request()
    assert merge_worker.process(rid)[0] is False
    row = rig.req(rid)
    assert row["state"] == "failed" and rig.calls() == 1 and len(rig.repairs) == 1
    assert f" — {merge_worker.ONCE_HEAD}{A}" in row["detail"]
    cell = rig.again(rid)
    assert abs(_epoch(cell.pop("at")) - _epoch(tracker._now())) < 60
    assert cell == {"why": "한 판만 돌았다", "tests": [["gradle", A]], "once": True, "tip": _sh(rig.repo, "rev-parse", "feature")}
    assert json.loads(rig.repairs[0][0]["again"])["once"], "수리에 넘기는 행도 같은 칸을 지닌다"
    text = merge_worker.repair_prompt(row, "gate_red", row["detail"])
    assert "두 번 돌아" not in text and "앞 판에서 진 시험" not in text
    assert tracker.merge_req_came(row) == _epoch(row["created"]), "줄에 다시 선 것이 아니라 온 때는 그대로다"


def test_retry_after_a_single_run_starts_over(rig):
    rig.measured()
    defaults.put(rig.conn, "gate.red_again", "off")
    rig.plan([A])
    rid = rig.request()
    merge_worker.process(rid)
    assert rig.again(rid)["once"]
    assert tracker.merge_req_mark_if(rig.conn, rid, ("failed",), "approved", "사람이 재시도", clear_bump=True)
    assert rig.again(rid) == {}


@pytest.mark.parametrize("then", ["green", "off", "on"])
def test_a_single_run_mark_left_by_a_dead_worker_is_not_a_second_turn(rig, then):
    """칸을 적고 행을 내리기 전에 워커가 죽어 다시 집은 요청이다. 다시 줄을 선 적은 없다."""
    rig.measured()
    if then == "off":
        defaults.put(rig.conn, "gate.red_again", "off")
    rid = rig.request()
    tracker.merge_req_set_again(rig.conn, rid, json.dumps(
        {"why": "한 판만 돌았다", "tests": [["gradle", B]], "at": "2099-01-01T00:00:00", "once": True}))
    assert tracker.merge_req_came(rig.req(rid)) == _epoch(rig.req(rid)["created"])
    rig.plan([] if then == "green" else [A])
    if then == "on":
        _first_red(rig, rid)
        assert "once" not in rig.again(rid) and rig.again(rid)["tests"] == [["gradle", A]]
        return
    merge_worker.process(rid)
    if then == "green":
        assert rig.req(rid)["state"] == "merged" and rig.flaky() == []
    else:
        assert f" — {merge_worker.ONCE_HEAD}{A}" in rig.req(rid)["detail"] and "last" not in rig.again(rid)


def test_unreadable_setting_is_the_factory_value(rig, monkeypatch):
    real = defaults.get

    def get(c, key):
        if key == "gate.red_again":
            raise sqlite3.OperationalError("database is locked")
        return real(c, key)
    monkeypatch.setattr(defaults, "get", get)
    rig.plan([A])
    _first_red(rig, rig.request())


@pytest.mark.parametrize("head", [merge_worker.MINE_HEAD, merge_worker.TWICE_HEAD, merge_worker.ONCE_HEAD])
def test_every_head_counts_to_three(rig, head):
    iid = tracker.create(rig.conn, "이슈", size="M")
    for i in range(merge_worker.REPAIR_RED_LIMIT):
        assert merge_worker._too_many(rig.conn, {"issue_id": iid, "repo": "edge"}, "gate_red") is None
        rid = tracker.merge_req_create(rig.conn, iid, f"b{i}", "초록")
        tracker.merge_req_mark(rig.conn, rid, "failed", f"게이트 종료코드 1 — {head}{A}")
    assert merge_worker._too_many(rig.conn, {"issue_id": iid, "repo": "edge"}, "gate_red") == ("수리 연속 빨강", "이 요청 탓으로 3회 졌다")


# ── 두 번 넘게 안 돈다 ─────────────────────────────────────────────

def test_a_worker_that_dies_after_the_mark_does_not_give_a_third_run(rig, monkeypatch):
    rig.plan([A])
    rid = rig.request()

    def die(*a, **kw):
        raise SystemExit("죽었다")
    with monkeypatch.context() as m, pytest.raises(SystemExit):
        m.setattr(merge_worker, "_wait_held", die)
        merge_worker.process(rid)
    assert rig.req(rid)["state"] == "running" and rig.again(rid)["tests"]
    tracker.merge_req_mark(rig.conn, rid, "approved", "워커가 멈춰 회수했다 — 다시 집는다")
    merge_worker.process(rid)
    assert rig.req(rid)["state"] == "failed" and rig.calls() == 2


def test_a_broken_mark_still_counts_as_one(rig):
    """못 읽는 칸을 빈 칸으로 읽으면 끝없이 돈다."""
    rig.measured()
    rig.plan([A])
    rid = rig.request()
    tracker.merge_req_set_again(rig.conn, rid, "{깨짐")
    merge_worker.process(rid)
    assert rig.req(rid)["state"] == "failed" and f"{merge_worker.TWICE_HEAD}{gatefail.UNREAD[1]} / {A}" in rig.req(rid)["detail"]


def test_retry_by_a_person_starts_over(rig):
    rig.plan([A])
    rid = rig.request()
    _first_red(rig, rid)
    merge_worker.process(rid)
    assert tracker.merge_req_mark_if(rig.conn, rid, ("failed",), "approved", "사람이 재시도", clear_bump=True)
    assert rig.again(rid) == {}
    for key in (merge_worker.halt_key("edge"), merge_worker.halt_meta_key("edge")):
        tracker.setting_set(rig.conn, key, "")
    rig.repairs.clear()
    rig.notes.clear()
    _first_red(rig, rid)


def test_the_hold_count_is_carried_over(rig):
    rig.plan([A])
    rid = rig.request()
    tracker.merge_req_mark(rig.conn, rid, "approved", "보류(2/3): 앞 사유")
    assert _first_red(rig, rid).endswith(" · 보류 2/3 유지")


# ── 같은 길을 타는 다른 빨강 ─────────────────────────────────────────────

@pytest.mark.parametrize("second", [[], [A]])
def test_red_of_the_skip_check_goes_the_same_way(rig, monkeypatch, second):
    """브랜치가 base 를 담아 생략 점검만 돈 요청이다. 다시 돈 점검이 초록이면 앞 판의 시험은 정말 다시 돌아 통과했다."""
    gate = config.MERGE_REPOS["edge"]["gate"]
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "skip_check",
                        {"cmd": gate, "cwd": "", "marks": ("시험 : 실행됨",), "timeout": 60})
    _sh(rig.repo, "checkout", "-q", "feature")
    _sh(rig.repo, "merge", "--no-edit", "develop")
    _sh(rig.repo, "checkout", "-q", "develop")
    rig.measured()
    rig.plan([A], second)
    rid = rig.request()
    assert A in _first_red(rig, rid)
    assert rig.again(rid)["tip"] == _sh(rig.repo, "rev-parse", "feature")
    ok = merge_worker.process(rid)[0]
    row = rig.req(rid)
    assert rig.calls() == 2 and (ok, row["state"]) == ((False, "failed") if second else (True, "merged"))
    if second:
        assert f" — {merge_worker.MINE_HEAD}{A}" in row["detail"]
    else:
        assert rig.flaky() == [(rid, "gradle", A)] and f"다시 도니 통과: {A}" in rig.logs(rid, tracker.MERGED_LOG_HEAD)[0]


def test_a_branch_fixed_after_the_skip_check_is_not_a_flaky_pass(rig, monkeypatch):
    gate = config.MERGE_REPOS["edge"]["gate"]
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "skip_check",
                        {"cmd": gate, "cwd": "", "marks": ("시험 : 실행됨",), "timeout": 60})
    _sh(rig.repo, "checkout", "-q", "feature")
    _sh(rig.repo, "merge", "--no-edit", "develop")
    _sh(rig.repo, "checkout", "-q", "develop")
    rig.plan([A], [])
    rid = rig.request()
    _first_red(rig, rid)
    _sh(rig.repo, "checkout", "-q", "feature")
    (rig.repo / "fix.txt").write_text("고침\n")
    _sh(rig.repo, "add", "fix.txt")
    _sh(rig.repo, "commit", "-m", "fix")
    _sh(rig.repo, "checkout", "-q", "develop")
    assert merge_worker.process(rid)[0] and rig.calls() == 2 and rig.flaky() == []


def test_the_request_that_stopped_the_line_also_gets_a_second_run(rig):
    rig.plan([A], [])
    rid = rig.request()
    merge_worker._set_halt(rig.conn, rig.req(rid), "앞 빨강")
    halt = tracker.setting_get(rig.conn, merge_worker.halt_key("edge"), "")
    assert merge_worker.process(rid)[2] == "held" and rig.req(rid)["state"] == "approved"
    assert tracker.setting_get(rig.conn, merge_worker.halt_key("edge"), "") == halt and not rig.repairs
    assert merge_worker.process(rid)[2] == "ok"
    assert tracker.setting_get(rig.conn, merge_worker.halt_key("edge"), "") == "", "둘째 판의 초록이 정지를 푼다"


def test_red_gate_gives_what_it_measured(rig):
    rig.plan([A])
    ok, _summary, gated = merge_worker.run_gate(merge_worker._spec({"repo": "edge"}), "feature", "develop", 1)
    assert ok is False and f"{A} FAILED" in gated["text"]
    assert [gated[k] for k in ("base", "branch")] == [_sh(rig.repo, "rev-parse", b) for b in ("develop", "feature")]
    assert _sh(rig.repo, "rev-parse", f'{gated["merge"]}^1', f'{gated["merge"]}^2').split() == [gated["base"], gated["branch"]]


# ── 줄과 묶음 ─────────────────────────────────────────────

def test_it_stands_from_when_it_came_back(line):                   # noqa: F811
    """다시 설 때 행의 글은 「줄에서 기다린다」로 덮인다. 그래도 두 번 넘게 안 돌고, 온 때는 다시 선 때다."""
    line.local()
    (line.d / "gate-rc").write_text("1")
    rid = line.request(files=None)
    (line.repo / "c.txt").write_text("base 전진\n")
    _sh(line.repo, "add", "c.txt")
    _sh(line.repo, "commit", "-m", "base moves")
    line.drain()
    assert line.seat(rid)["came"] == _epoch(line.req(rid)["created"])
    line.call(rid)
    assert line.drain()["held"] == 1 and line.req(rid)["detail"].startswith(merge_worker.AGAIN_WAIT)
    assert (line.seat(rid)["state"], line.seat(rid)["rc"]) == ("done", 1), "다시 서는 빨강도 부른 자리는 닫는다"
    line.drain()
    seat, at = line.seat(rid), json.loads(line.req(rid)["again"])["at"]
    assert line.req(rid)["detail"] == merge_worker.LINE_WAIT and (seat["state"], seat["came"]) == ("queued", _epoch(at))
    line.call(rid)
    line.drain()
    assert line.req(rid)["state"] == "failed" and len(line.gates()) == 2


def test_after_a_red_alone_nobody_rides_along(pack):               # noqa: F811
    one, = pack.stand("one", bad=("one",))
    assert pack.run(one)["held"] == 1 and pack.req(one)["pack"] == str(one)
    two = pack.request("two", ["two.txt"])
    pack.conn.execute("UPDATE merge_request SET created='2099-01-01T00:00:00' WHERE id=?", (two,))      # 다시 선 것보다 뒤에 왔다
    pack.conn.commit()
    pack.drain()
    assert pack.run(one)["merged"] == 0 and pack.sizes() == [1, 1]
    assert pack.states([one, two]) == ["failed", "approved"]
