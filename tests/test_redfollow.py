"""여러 번 진 머지 요청의 뒤(이슈 #20837 판 2, 설계서 3.5).

그물의 축: ① 상한에 처음 닿으면 진단 세션이 한 번 뜨고, 이어지는 실패에서 또 닿으면 카드를 청한다 ② 진단 지시문은 누가 띄우든 같다 — 그 큐
번호의 사건으로 안다 ③ 사건을 못 적으면 띄우지 않고 사람을 부른다 ④ 「포기했다」로 읽는 자리들이 진단 세션을 포기로 읽지 않는다.

⑤ 5분 점검은 요청마다 카드를 하나만 올리고, 답마다 한 번만 움직이고, 한 단계의 탈로 다른 단계를 잃지 않는다.

발사 자리(`dispatch.run_claude`)·세션 조회(`dispatch.agents`)·알림만 대역이다. 카드 글은 `issues.handle_log` 의 검사를 정말 지나고, 「기준
브랜치에 들었나」는 진짜 git 저장소에 묻는다."""
import datetime as dt
import sqlite3
import subprocess

import pytest

import batch
import config
import decisions
import defaults
import dispatch
import gatelog
import issues
import merge_queue
import merge_worker
import mergehome
import redfollow
import sessguard
import tracker
from helpers import write_session
from test_merge_repair_held import SID_A, _busy_session, _session_ends, alive, conn  # noqa: F401 — fixture 재사용

OWN = f"게이트 종료코드 1 · {merge_worker.MINE_HEAD}A.a"
FIRST = "앞 실패를 모두 읽어라"               # 진단 절의 첫 줄


class Line:
    def __init__(self, conn, runs, notes):                         # noqa: F811
        self.conn, self.runs, self.notes = conn, runs, notes
        self.iid = tracker.create(conn, "이슈", size="M")

    def red(self, detail=OWN, verdict="gate_red", rid=None, iid=None, repo="claude", branch="b"):
        """요청 하나가 졌다 — 워커가 행을 내린 뒤 하는 일까지 → 큐 번호."""
        iid = iid or self.iid
        rid = rid or tracker.merge_req_create(self.conn, iid, branch, "초록", repo=repo)
        tracker.merge_req_mark(self.conn, rid, "failed", detail)
        row = tracker.merge_req(self.conn, rid)
        merge_worker._repair_or_call(self.conn, rid, row, verdict, detail)
        return rid

    def prompts(self):
        return [a[0] for a, _kw in self.runs]

    def events(self):
        return [(r["kind"], r["detail"]) for r in self.conn.execute(
            "SELECT kind, detail FROM session_event WHERE kind LIKE 'merge_%' ORDER BY id")]

    def logs(self, head):
        return [e["text"] for e in tracker.logs(self.conn, self.iid) if e["text"].startswith(head)]


@pytest.fixture
def line(conn, alive, monkeypatch, tmp_path, _isolate_dispatch_run_claude):   # noqa: F811
    notes = []
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch, listing=None: str(tmp_path))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, body, **kw: notes.append((title, body)))
    return Line(conn, _isolate_dispatch_run_claude, notes)


# ── ① 상한에 닿았다 ──────────────────────────────────────────────

def test_the_third_own_red_launches_one_diagnosis_then_asks_for_a_card(line):
    a, b, c = (line.red() for _ in range(3))
    assert [FIRST in p for p in line.prompts()] == [False, False, True]
    assert line.events() == [("merge_diagnosed", str(c))]
    said, = line.logs("[머지 진단]")
    assert said == f"[머지 진단] b (큐 {c}) — 같은 이슈가 이 요청 탓으로 3회 졌다, 앞 회차를 모두 읽는 세션을 띄운다"
    assert not line.logs("[머지 수리 미발사]") and "수리 연속 빨강" not in [t for t, _b in line.notes]
    d = line.red()
    assert len(line.runs) == 3 and line.events()[1:] == [("merge_red_card", str(d))]
    assert not line.logs("[머지 수리 미발사]"), "이 줄은 카드가 정말 올라갔을 때 남는다"


def test_a_landing_starts_it_over(line):
    for _ in range(4):
        line.red()
    done = tracker.merge_req_create(line.conn, line.iid, "b", "초록", repo="claude")
    tracker.merge_req_mark(line.conn, done, "merged", "abc")
    for _ in range(3):
        last = line.red()
    assert [FIRST in p for p in line.prompts()] == [False, False, True, False, False, True]
    assert line.events()[-1] == ("merge_diagnosed", str(last))


@pytest.mark.parametrize("where", ["issue", "repo"])
def test_a_landing_elsewhere_does_not_start_it_over(line, where):
    for _ in range(3):
        line.red()
    other = tracker.create(line.conn, "다른 이슈", size="M") if where == "issue" else line.iid
    done = tracker.merge_req_create(line.conn, other, "z", "초록", repo="claude" if where == "issue" else "edge")
    tracker.merge_req_mark(line.conn, done, "merged", "abc")
    line.red()
    assert [k for k, _d in line.events()] == ["merge_diagnosed", "merge_red_card"]


@pytest.mark.parametrize("now", ["canceled", "approved"])
def test_a_diagnosed_request_that_left_failed_still_counts_as_diagnosed(line, now):
    """사람이 거두거나 다시 줄에 세워도 이어지는 실패다 — 진단이 또 뜨면 한 번이 아니다."""
    rids = [line.red() for _ in range(3)]
    tracker.merge_req_mark(line.conn, rids[-1], now, "")
    line.red(branch="b2")
    assert [k for k, _d in line.events()] == ["merge_diagnosed", "merge_red_card"]


def test_the_same_request_failing_again_asks_for_a_card(line):
    """사람의 「재시도」는 같은 큐 번호를 다시 쓴다."""
    rids = [line.red() for _ in range(3)]
    line.red(rid=rids[-1])
    assert line.events() == [("merge_diagnosed", str(rids[-1])), ("merge_red_card", str(rids[-1]))] and len(line.runs) == 3


def test_the_sixth_conflict_is_diagnosed_too(line):
    for _ in range(6):
        last = line.red("충돌: a.py", "conflict")
    assert [FIRST in p for p in line.prompts()] == [False] * 5 + [True] and "선병합하며 충돌을 해결" in line.prompts()[-1]
    assert line.events() == [("merge_diagnosed", str(last))]


def test_card_asks_at_once(line):
    defaults.put(line.conn, "gate.red_end", "card")
    for _ in range(3):
        last = line.red()
    assert len(line.runs) == 2 and line.events() == [("merge_red_card", str(last))]
    assert "수리 연속 빨강" not in [t for t, _b in line.notes]


def test_notify_is_as_before(line):
    defaults.put(line.conn, "gate.red_end", "notify")
    for _ in range(4):
        line.red()
    assert len(line.runs) == 2 and line.events() == [] and len(line.logs("[머지 수리 미발사]")) == 2
    assert [t for t, _b in line.notes].count("수리 연속 빨강") == 2


# ── ② 진단 지시문 ───────────────────────────────────────────────

def test_the_prompt_lists_each_failure_with_its_log_and_repair(line):
    gatelog.write(line.red("게이트 종료코드 1 · " + OWN + " {wd_bin} 를 찾는다\n둘째 줄 " + "가" * 400), "출력")
    line.red()
    line.red()
    a, b, c = (r["id"] for r in tracker.merge_reqs_for(line.conn, line.iid))
    # 첫 요청의 수리 세션만 남아 있다
    line.conn.execute("DELETE FROM issue_session")
    tracker.add_session(line.conn, line.iid, f"merge-{a}-b", "", "abcd1234", origin="repair")
    text = redfollow.section(line.conn, tracker.merge_req(line.conn, c))
    rows = [x for x in text.splitlines() if x.startswith("- 큐 ")]
    assert [x.split(" · ")[0] for x in rows] == [f"- 큐 {n}" for n in (a, b, c)], "새것이 맨 뒤다"
    assert f"`{gatelog.path(a)}`" in rows[0] and "수리 세션이 있었다" in rows[0]
    assert "게이트 로그 없음" in rows[1] and "수리 세션이 없었다" in rows[1]
    assert "{{wd_bin}} 를 찾는다 둘째 줄" in rows[0] and "가" * 201 not in rows[0]
    assert f"#{line.iid}" in text and "3번" in text
    for cmd in ("issue-log", "issue-ask"):
        assert f"`{config.CLI_BIN}/{cmd} {line.iid} " in text


def test_only_the_last_eight_are_listed(line):
    defaults.put(line.conn, "gate.red_end", "card")
    rids = [line.red() for _ in range(10)]
    text = redfollow.section(line.conn, tracker.merge_req(line.conn, rids[-1]))
    assert [x.split(" · ")[0] for x in text.splitlines() if x.startswith("- 큐 ")] == [f"- 큐 {n}" for n in rids[2:]]
    assert "10번" in text and "앞의 2건" in text


def test_a_request_of_another_pc_reads_the_logs_through_the_console(line):
    for _ in range(3):
        rid = line.red()
    gatelog.write(rid, "출력")
    text = redfollow.section(line.conn, dict(tracker.merge_req(line.conn, rid), pc="lg"))
    assert f"`{{wd_bin}}/merge-status log {rid}`" in text and gatelog.path(rid) not in text and config.CLI_BIN not in text


def test_an_ordinary_repair_has_no_such_section(line):
    rid = line.red()
    assert redfollow.section(line.conn, tracker.merge_req(line.conn, rid)) == ""


def test_a_diagnosis_held_by_a_live_session_comes_back_as_a_diagnosis(line, alive):   # noqa: F811
    line.red()
    line.red()
    _busy_session(line.conn, alive, line.iid)
    rid = line.red()
    assert len(line.runs) == 2 and line.logs("[머지 수리 보류]")
    _session_ends(alive)
    assert merge_worker.sweep_held_repairs(line.conn)["relaunched"] == 1
    assert FIRST in line.prompts()[-1] and line.events() == [("merge_diagnosed", str(rid))]


@pytest.mark.parametrize("how", ["diagnose", "card"])
def test_a_person_launching_it_gets_the_same_prompt_and_spends_nothing(line, monkeypatch, how):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    monkeypatch.setattr(merge_queue, "_fresh_repair", lambda *a: False)
    defaults.put(line.conn, "gate.red_end", how)
    for _ in range(3):
        rid = line.red()
    before, n = line.events(), len(line.runs)
    code, _body, loc = merge_queue.handle_repair(rid, {})
    assert (code, loc) == (200, "/merge#lane-claude"), _body
    assert len(line.runs) == n + 1 and FIRST in line.prompts()[-1] and line.events() == before


def test_a_section_that_cannot_be_read_does_not_stop_the_launch(line, monkeypatch):
    def broken(*a):
        raise RuntimeError("깨졌다")
    monkeypatch.setattr(redfollow, "section", broken)
    for _ in range(3):
        line.red()
    assert len(line.runs) == 3 and "머지하려다 실패했다" in line.prompts()[-1]


# ── ③ 사건을 못 적는다 ────────────────────────────────────────────

@pytest.mark.parametrize("how", ["diagnose", "card"])
def test_a_cap_that_cannot_be_recorded_calls_a_person(line, monkeypatch, how):
    defaults.put(line.conn, "gate.red_end", how)
    line.red()
    line.red()
    real = tracker._event

    def event(conn, kind, *a, **kw):                               # noqa: F811
        real(conn, kind, *a, **kw)
        if kind.startswith("merge_"):
            raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(tracker, "_event", event)
    line.red()
    assert len(line.runs) == 2 and len(line.logs("[머지 수리 미발사]")) == 1 and "수리 연속 빨강" in [t for t, _b in line.notes]
    assert line.events() == [], "반쯤 적힌 사건이 뒤의 commit 에 묻어가지 않는다"


# ── 집이 다른 PC 인 저장소의 워커 ─────────────────────────────────────

@pytest.mark.parametrize("how", ["diagnose", "card"])
def test_a_worker_leaves_the_launch_to_the_hub_and_takes_it_back_for_a_card(line, monkeypatch, how):
    defaults.put(line.conn, "gate.red_end", how)
    line.red()
    line.red()
    pokes = []
    monkeypatch.setattr(mergehome, "poke", lambda what, repo: pokes.append(what))
    rid = tracker.merge_req_create(line.conn, line.iid, "b", "초록", repo="claude")
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker.owner, "worker", lambda: True)
        row = tracker.merge_req(line.conn, rid)
        tracker.merge_req_mark(line.conn, rid, "failed", OWN, merge_worker._owes(line.conn, row, "gate_red", OWN))
        merge_worker._repair_or_call(line.conn, rid, tracker.merge_req(line.conn, rid), "gate_red", OWN)
    owed = line.conn.execute("SELECT key, value FROM setting WHERE key LIKE 'merge.owed.%'").fetchall()
    assert len(line.runs) == 2
    if how == "card":
        assert (owed, pokes, line.events()) == ([], [], [("merge_red_card", str(rid))])
        return
    assert [r["key"] for r in owed] == [f"merge.owed.repair.{rid}"] and pokes == ["repair"]
    row = tracker.merge_req(line.conn, rid)
    assert mergehome._do(line.conn, "repair", "claude", {"verdict": "gate_red", "detail": OWN}, [row]) == "했다"
    assert len(line.runs) == 3 and FIRST in line.prompts()[-1] and line.events() == [("merge_diagnosed", str(rid))]


# ── ④ 「포기했다」로 읽는 자리 ─────────────────────────────────────────

def _screen(line):
    rows = tracker.merge_reqs(line.conn)
    first = min(r["id"] for r in rows)
    reps = merge_queue.repair_map(line.conn, rows, in_base=lambda r: False)
    return merge_queue.halt_repair(rows, reps, "claude", {"issue": line.iid, "row": first, "branch": "b", "reds": 3})


def test_a_diagnosed_request_is_not_given_up_until_the_card(line):
    for _ in range(3):
        rid = line.red()
    # 진단 세션은 등록부에 없다 — 끝난 것이다. 카드가 서기 전에는 포기한 것이 아니다
    assert _screen(line).get("stuck") != "reds"
    assert batch._fail_left(line.conn, tracker.merge_req(line.conn, rid)) == ""
    line.red()
    assert _screen(line)["stuck"] == "reds"


def test_notify_is_given_up_at_once(line):
    defaults.put(line.conn, "gate.red_end", "notify")
    for _ in range(3):
        rid = line.red()
    assert _screen(line)["stuck"] == "reds" and batch._fail_left(line.conn, tracker.merge_req(line.conn, rid))


def test_a_working_diagnosis_reads_as_repairing(line, alive):      # noqa: F811
    for _ in range(3):
        line.red()
    sid = "bbbbbbbb-1111-4222-8333-944455556666"
    bg = tracker.sessions_for(line.conn, line.iid)[-1]["bg_id"]
    line.conn.execute("UPDATE issue_session SET claude_sid=? WHERE bg_id=?", (sid, bg))
    line.conn.commit()
    write_session(sessguard.root(), sid, pid=12, status="busy")
    alive[12] = "100"
    assert _screen(line)["key"] == "repairing"


# ── ⑤ 5분 점검 ─────────────────────────────────────────────────

CONTENTION = "경합: 머지 실패 — abort 했다: index.lock"


def _git(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


def _real_git(path, *args, timeout=60):
    """`merge_queue._git` 자리 — 공용 conftest 가 막아 둔 것을 이 파일의 임시 저장소에만 연다."""
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout


class Swept(Line):
    """점검을 부르고 때를 뒤로 민다. 저장소는 `main` 과, 거기 안 든 브랜치 `b`·`b2`·`b3` 다."""

    def __init__(self, conn, runs, notes, repo, mp):               # noqa: F811
        super().__init__(conn, runs, notes)
        self.repo, self.mp, self.live = repo, mp, []
        mp.setattr(dispatch, "agents", lambda *a, **kw: list(self.live))
        tracker.setting_set(conn, redfollow.SINCE_KEY, "2020-01-01T00:00:00")

    def sweep(self, **kw):
        merge_queue._IN_BASE_MEMO.clear()
        return redfollow.sweep(self.conn, **kw)

    def fail(self, detail=OWN, **kw):
        """행만 진 채로 둔다 — 워커가 뒷일을 하다 만 것이다."""
        rid = tracker.merge_req_create(self.conn, kw.get("iid") or self.iid, kw.get("branch", "b"), "초록", repo="claude")
        tracker.merge_req_mark(self.conn, rid, "failed", detail)
        return rid

    def age(self, hours):
        """지금까지의 일을 모두 그만큼 옛일로 만든다."""
        for table, col in (("merge_request", "updated"), ("session_event", "at"), ("issue_log", "at"), ("issue_decision", "created"),
                           ("issue_decision", "answered_at"), ("issue_session", "created")):
            for r in self.conn.execute(f"SELECT id, {col} v FROM {table} WHERE {col} IS NOT NULL").fetchall():
                back = dt.datetime.fromisoformat(r["v"]) - dt.timedelta(hours=hours)
                self.conn.execute(f"UPDATE {table} SET {col}=? WHERE id=?", (back.isoformat(timespec="seconds"), r["id"]))
        self.conn.commit()

    def capped(self):
        """상한을 지나 카드를 청한 요청 → 큐 번호."""
        return [self.red() for _ in range(4)][-1]

    def cards(self, state=None):
        return tracker.decisions(self.conn, self.iid, state=state)

    def answer(self, **form):
        did = self.cards("open")[-1]["id"]
        code, said, _ = decisions.handle_answer(did, {k: [v] for k, v in form.items()})
        assert code in (200, 302, 303), said
        return did

    def state(self, rid):
        return tracker.merge_req(self.conn, rid)["state"]


@pytest.fixture
def swept(conn, alive, monkeypatch, tmp_path, _isolate_dispatch_run_claude):   # noqa: F811
    repo, notes = tmp_path / "repo", []
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "처음")
    for b in ("b", "b2", "b3"):
        _git(repo, "checkout", "-q", "-b", b, "main")
        (repo / b).write_text(b)
        _git(repo, "add", b)
        _git(repo, "commit", "-q", "-m", b)
    _git(repo, "checkout", "-q", "main")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(repo))
    monkeypatch.setattr(merge_queue, "_git", _real_git)
    launch = dispatch.run_claude

    def run_claude(*a, **kw):                                      # 세션 행의 이름과 번호는 진짜처럼 발사마다 다르다
        _label, rc, _out = launch(*a, **kw)
        return kw["display"], rc, f"backgrounded · {len(_isolate_dispatch_run_claude):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch, listing=None: str(tmp_path))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, body, **kw: notes.append((title, body)))
    return Swept(conn, _isolate_dispatch_run_claude, notes, repo, monkeypatch)


# 카드

def test_one_card_however_many_ticks(swept):
    gatelog.write(swept.red(f"게이트 종료코드 1 · {merge_worker.MINE_HEAD}tests/test_a.py::t — 1) 하나 2) 둘 3) 셋 · 기본값: 1"), "출력")
    for _ in range(3):
        rid = swept.red()
    for _ in range(5):
        out = swept.sweep()
        assert out["reasons"] == []
    d, = swept.cards()
    assert d["title"] == "브랜치 b 의 머지를 더 시도할까" and d["default_opt"] is None and d["default_note"] == "없음 — 기다린다"
    opts = tracker.decision_options(d)
    assert [o.split(" — ")[0] for o in opts] == ["세션을 한 번 더 띄운다", "요청을 거둔다", tracker.STATUS_QUO_PREFIX]
    first = swept.conn.execute("SELECT MIN(id) i FROM merge_request").fetchone()["i"]
    assert all(f"큐 {n}, " in d["body"] for n in range(first, rid + 1)) and "같은 시험이 두 번 졌다, t " in d["body"]
    assert (f"큐 {first} 게이트 로그", f"/merge/{first}/gate") in decisions.see_of(d["body"])
    assert decisions.lint_decision(d["body"]) == []
    line, = swept.logs("[머지 수리 미발사]")
    assert line.startswith(f"[머지 수리 미발사] b (큐 {rid}) — ") and f"{swept.iid}.{d['seq']}" in line
    assert batch._fail_left(swept.conn, tracker.merge_req(swept.conn, rid)) and swept.notes == [n for n in swept.notes if "연속" not in n[0]]


@pytest.mark.parametrize("detail, said", [
    ("게이트 종료코드 1 — 전체 시험(바꾼 파일 a.py) · " + merge_worker.MINE_HEAD + "tests/test_a.py::test_x[True](main 에서 통과), "
     "p/tests/test_b.py::test_y(main 에 없음) 외 2건" + merge_worker.NO_HALT_TAIL, "같은 시험이 두 번 졌다, test_x True, test_y 외 2건"),
    ("게이트 종료코드 1 — " + merge_worker.TWICE_HEAD + "LoginTest > expires() / Xhr — fetch > default GET" + merge_worker.NO_HALT_TAIL,
     "두 번 돌아 두 번 다 졌다, LoginTest expires, 그다음 판에서는 Xhr fetch default GET"),
    ("게이트 종료코드 1 — " + merge_worker.ONCE_HEAD + "hooks 레인 전체 — 로그: /x/1.log", "게이트가 졌다, hooks 레인 전체"),
    ("게이트 종료코드 1 — 진 시험: tests/test_a.py::test_x" + merge_worker.HALT_TAIL + "develop 의 끝이 초록으로 잰 것이 아니다", "게이트가 졌다, test_x"),
    ("충돌: merge_queue.py — 선병합 실패", "충돌 merge_queue 선병합 실패"),
])
def test_a_card_says_which_test_lost(detail, said):
    assert redfollow._brief(detail) == said


def test_the_check_of_the_card_text_really_runs(swept, monkeypatch):
    """결정 글 검사는 출처가 세션일 때만 돈다 — 점검이 그 출처를 심고, 끝나면 되돌린다."""
    seen, real = [], issues._cli_decision_refusal
    monkeypatch.setattr(issues, "_cli_decision_refusal", lambda *a, **kw: seen.append(tracker.src_kind_now()) or real(*a, **kw))
    swept.capped()
    swept.sweep()
    assert seen == ["cli"] and tracker.src_kind_now() == ""


def test_a_refused_card_calls_a_person_once(swept, monkeypatch):
    monkeypatch.setattr(decisions, "lint_decision", lambda text, **kw: ["배경: 없다."])
    rid = swept.capped()
    before = len(swept.notes)
    for _ in range(3):
        swept.sweep()
    assert swept.cards() == [] and [t for t, _b in swept.notes[before:]] == ["머지 연속 실패"]
    line, = swept.logs("[머지 수리 미발사]")
    assert f"(큐 {rid})" in line
    swept.age(1)
    assert swept.sweep()["orphans"] == 0, "이미 사람을 불렀다"


def test_a_card_whose_event_was_lost_is_not_posted_twice(swept, monkeypatch):
    rid = swept.capped()
    real = tracker._event

    def event(conn, kind, *a, **kw):                               # noqa: F811
        if kind == redfollow.CARD_UP_EV:
            raise sqlite3.OperationalError("disk I/O error")
        real(conn, kind, *a, **kw)
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "_event", event)
        assert swept.sweep()["reasons"]
    assert len(swept.cards()) == 1
    swept.sweep()
    swept.sweep()
    d, = swept.cards()
    assert [(k, v) for k, v in swept.events() if k == redfollow.CARD_UP_EV] == [(redfollow.CARD_UP_EV, f"{rid} {d['id']}")]


def test_a_database_failure_leaves_the_card_for_the_next_tick(swept, monkeypatch):
    swept.capped()
    with monkeypatch.context() as mp:
        mp.setattr(issues, "_save_log", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
        assert swept.sweep()["carded"] == 0
    assert swept.sweep()["carded"] == 1 and len(swept.cards()) == 1


def test_the_same_request_failing_again_gets_a_new_card(swept):
    rid = swept.capped()
    swept.sweep()
    swept.answer(opt="1")
    swept.sweep()
    swept.age(1)
    swept.red(rid=rid)
    swept.sweep()
    assert [d["state"] for d in swept.cards()] == ["answered", "open"]


def test_a_request_failing_again_before_the_answer_keeps_the_open_card(swept):
    rid = swept.capped()
    swept.sweep()
    swept.age(1)
    swept.red(rid=rid)
    swept.sweep()
    swept.sweep()
    assert len(swept.cards()) == 1
    swept.answer(opt="1")
    n = len(swept.runs)
    swept.sweep()
    swept.sweep()
    assert len(swept.runs) == n + 1


def test_a_diagnosis_that_just_ends_becomes_a_card(swept):
    for _ in range(3):
        rid = swept.red()
    assert swept.sweep()["carded"] == 0, "방금 띄운 세션은 아직 목록에 없다"
    swept.age(0.2)
    bg = tracker.sessions_for(swept.conn, swept.iid)[-1]["bg_id"]
    swept.live = [{"id": bg, "pid": 7, "state": "working"}]
    assert swept.sweep()["carded"] == 0, "진단 세션이 돌고 있다"
    swept.live = []
    assert swept.sweep()["carded"] == 1
    assert [k for k, _d in swept.events()] == ["merge_diagnosed", "merge_red_card", "merge_red_card_up"]
    assert swept.events()[1][1] == str(rid)


def test_a_diagnosis_still_being_launched_is_not_a_card(swept, monkeypatch):
    """진단 사건은 띄우기보다 먼저 적힌다 — 세션 행이 아직 없는 틈에 점검이 돌아도 「그냥 끝났다」로 읽지 않는다."""
    swept.red()
    swept.red()
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker, "launch_repair", lambda *a: swept.sweep())
        swept.red()
    assert swept.cards() == []
    swept.age(0.2)
    assert swept.sweep()["carded"] == 1, "정말 안 떴으면 곧 묻는다"


@pytest.mark.parametrize("why", ["asked", "again", "landed", "unknown", "waiting"])
def test_a_diagnosis_that_left_something_is_not_a_card(swept, monkeypatch, why):
    for _ in range(3):
        swept.red()
    swept.age(0.2)
    if why == "asked":
        tracker.add_decision(swept.conn, swept.iid, title="다른 물음", body="x")
    elif why == "again":
        tracker.merge_req_create(swept.conn, swept.iid, "b", "초록", repo="claude")
    elif why == "landed":
        _git(swept.repo, "merge", "-q", "b")
    elif why == "unknown":
        monkeypatch.setattr(dispatch, "agents", lambda *a, **kw: (_ for _ in ()).throw(OSError("claude 없음")))
    else:
        tracker.update(swept.conn, swept.iid, tags=tracker.WAIT_PC_TAG)
    out = swept.sweep()
    assert (out["carded"], out["reasons"]) == (0, []) and not [k for k, _d in swept.events() if k == "merge_red_card"]


def test_a_diagnosis_held_too_long_becomes_a_card(swept, alive):   # noqa: F811
    """보류 재집기는 사흘까지만 집는다 — 그 뒤로는 아무도 안 띄우니 사람에게 묻는다."""
    swept.red()
    swept.red()
    _busy_session(swept.conn, alive, swept.iid)
    swept.red()
    assert swept.logs("[머지 수리 보류]")
    swept.age(24 * 2)
    assert swept.sweep()["carded"] == 0
    swept.age(24 * 2)
    assert swept.sweep()["carded"] == 1


def test_a_card_waits_for_a_repair_of_the_same_request(swept):
    """집이 다른 PC 인 저장소 — 카드를 청한 요청에 보통 수리가 먼저 떴다."""
    rid = swept.capped()
    tracker.add_session(swept.conn, swept.iid, f"merge-{rid}-b", "", "abcd1234", origin="repair")
    swept.live = [{"id": "abcd1234", "pid": 7, "state": "working"}]
    assert swept.sweep()["carded"] == 0
    swept.live = []
    assert swept.sweep()["carded"] == 1


def test_the_card_of_a_closed_issue_does_not_expire(swept):
    rid = swept.capped()
    swept.sweep()
    tracker.update(swept.conn, swept.iid, state="done")
    d, = swept.cards()
    swept.conn.execute("UPDATE issue_decision SET notified_at='2020-01-01T00:00:00' WHERE id=?", (d["id"],))
    swept.conn.commit()
    assert batch.settle_closed_issue_decisions() == (0, 0) and swept.cards()[0]["state"] == "open"
    tracker.merge_req_mark(swept.conn, rid, "merged", "abc")
    assert batch.settle_closed_issue_decisions() == (0, 1), "더 물을 것이 없는 카드는 다른 결정처럼 닫힌다"


@pytest.mark.parametrize("how", ["again", "landed", "canceled"])
def test_a_card_with_nothing_left_to_ask_is_taken_back(swept, how):
    """열린 채 두면 닫힌 이슈에 끝없이 남고, 같은 이슈의 다른 브랜치 실패를 아무도 안 맡는다."""
    rid = swept.capped()
    swept.sweep()
    if how == "again":
        done = tracker.merge_req_create(swept.conn, swept.iid, "b", "초록", repo="claude")
        assert not redfollow.awaits(swept.conn, swept.cards()[0]["id"])
        tracker.merge_req_mark(swept.conn, done, "merged", "abc")
    elif how == "landed":
        _git(swept.repo, "merge", "-q", "b")
        merge_queue._IN_BASE_MEMO.clear()
    else:
        tracker.merge_req_mark(swept.conn, rid, "canceled", "")
    other = swept.fail(branch="b2")
    swept.age(1)
    out = swept.sweep()
    assert out["reasons"] == [] and [d["state"] for d in swept.cards()] == ["dropped"]
    assert out["orphans"] == 1 and (redfollow.ORPHAN_EV, str(other)) in swept.events()
    swept.sweep()
    assert len(swept.logs("[머지 카드 거둠]")) == 1 and all(f"(큐 {other})" in d["body"] for d in swept.cards("open"))


def test_taking_the_last_open_card_back_resumes_the_waiting_issue(swept, monkeypatch):
    """세션의 물음에는 답했고 카드만 남아 기다리던 이슈 — 카드를 거두면 이어 뜰 계기가 따로 없다."""
    seen = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda conn, iid, **kw: seen.append((iid, kw["source"])) or ("", ""))
    swept.capped()
    swept.sweep()
    tracker.update(swept.conn, swept.iid, tags=tracker.WAIT_DECISION_TAG)
    swept.sweep()
    assert seen == []
    tracker.merge_req_mark(swept.conn, tracker.merge_req_create(swept.conn, swept.iid, "b", "초록", repo="claude"), "merged", "abc")
    swept.sweep()
    swept.sweep()
    assert seen == [(swept.iid, "hold-release")]


def test_a_card_of_another_branch_does_not_delay_this_one(swept):
    swept.capped()
    swept.sweep()
    swept.age(1)
    done = tracker.merge_req_create(swept.conn, swept.iid, "b3", "초록", repo="claude")
    tracker.merge_req_mark(swept.conn, done, "merged", "abc")
    for _ in range(3):
        rid = swept.red(branch="b2")
    swept.conn.execute("UPDATE issue_decision SET created=?", (dt.datetime.now().isoformat(timespec="seconds"),))
    swept.conn.commit()
    swept.age(0.2)
    swept.sweep()
    assert any(f"(큐 {rid})" in d["body"] for d in swept.cards("open"))


def test_a_request_put_back_in_line_keeps_its_card(swept):
    rid = swept.capped()
    swept.sweep()
    tracker.merge_req_mark(swept.conn, rid, "approved", "")
    swept.sweep()
    assert [d["state"] for d in swept.cards()] == ["open"], "또 지면 같은 물음이다"


def test_a_carried_card_of_a_closed_issue_does_not_expire(swept):
    """이슈를 팀으로 올리면 결정이 새 번호로 간다."""
    swept.capped()
    swept.sweep()
    old, = swept.cards()
    team = tracker.create(swept.conn, "팀 이슈", size="M")
    new = tracker.add_decision(swept.conn, team, title=old["title"], body=old["body"])
    tracker.claim_decision_carried(swept.conn, old["id"], new)
    assert redfollow.awaits(swept.conn, new) and not redfollow.awaits(swept.conn, old["id"])


# 답

def test_answer_one_launches_once(swept):
    swept.capped()
    swept.sweep()
    swept.sweep()
    n = len(swept.runs)
    did = swept.answer(opt="1")
    for _ in range(3):
        swept.sweep()
    assert len(swept.runs) == n + 1 and FIRST in swept.prompts()[-1] and "글로 답했다" not in swept.prompts()[-1]
    assert swept.events()[-1][0] == redfollow.CARD_DONE_EV and swept.events()[-1][1].endswith(f" {did}")


def test_answer_two_takes_the_request_down(swept):
    rid = swept.capped()
    swept.sweep()
    swept.answer(opt="2")
    n = len(swept.runs)
    swept.sweep()
    swept.age(1)
    swept.sweep()
    assert swept.state(rid) == "canceled" and len(swept.runs) == n and len(swept.logs("[머지 취소]")) == 1
    assert not swept.logs("[머지 카드 답]")


def test_taking_it_down_leaves_the_halt_and_says_so(swept):
    rid = swept.capped()
    merge_worker._set_halt(swept.conn, tracker.merge_req(swept.conn, rid), OWN, merge_worker.GATE_HALT)
    swept.sweep()
    swept.answer(opt="2")
    swept.sweep()
    line, = swept.logs("[머지 카드 답]")
    assert "그대로 서 있다" in line and merge_queue._halts(swept.conn, ["claude"])


@pytest.mark.parametrize("opt", ["1", "2"])
@pytest.mark.parametrize("now", ["approved", "merged", "again"])
def test_an_answer_that_came_too_late_only_leaves_a_line(swept, opt, now):
    rid = swept.capped()
    swept.sweep()
    if now == "again":
        rid = tracker.merge_req_create(swept.conn, swept.iid, "b", "초록", repo="claude")
        now = swept.state(rid)
    else:
        tracker.merge_req_mark(swept.conn, rid, now, "")
    swept.answer(opt=opt)
    n = len(swept.runs)
    swept.sweep()
    swept.sweep()
    assert swept.state(rid) == now and len(swept.runs) == n
    # 뒤 요청이 이어받은 옛 실패를 거두라는 답은 그대로 듣는다
    assert len(swept.logs("[머지 카드 답]")) == (0 if opt == "2" and swept.logs("[머지 취소]") else 1)


def test_leaving_it_as_it_is_does_nothing_ever(swept):
    rid = swept.capped()
    swept.sweep()
    swept.answer(opt="3")
    n = len(swept.runs)
    swept.sweep()
    swept.age(1)
    swept.sweep()
    assert (swept.state(rid), len(swept.runs), len(swept.cards())) == ("failed", n, 1)


def test_a_changed_answer_is_followed(swept):
    """사람이 처리된 답을 되돌리고 다르게 답했다."""
    rid = swept.capped()
    swept.sweep()
    did = swept.answer(opt="3")
    swept.sweep()
    swept.age(1)
    tracker.reopen_decision(swept.conn, did)
    swept.sweep()
    swept.answer(opt="2")
    swept.sweep()
    swept.sweep()
    assert swept.state(rid) == "canceled" and len(swept.logs("[머지 취소]")) == 1


def test_an_answer_stamped_by_a_fast_clock_launches_once(swept):
    """다른 PC 에서 온 답은 그 PC 의 시각을 지닌다."""
    swept.capped()
    swept.sweep()
    did = swept.answer(opt="1")
    swept.conn.execute("UPDATE issue_decision SET answered_at=? WHERE id=?", ((dt.datetime.now() + dt.timedelta(minutes=7)).isoformat(timespec="seconds"), did))
    swept.conn.commit()
    n = len(swept.runs)
    for _ in range(3):
        swept.sweep()
    assert len(swept.runs) == n + 1


def test_an_answer_after_the_branch_landed_launches_nothing(swept):
    swept.capped()
    swept.sweep()
    _git(swept.repo, "merge", "-q", "b")
    merge_queue._IN_BASE_MEMO.clear()
    swept.answer(opt="1")
    n = len(swept.runs)
    swept.sweep()
    assert len(swept.runs) == n and len(swept.logs("[머지 카드 답]")) == 1


def test_every_session_that_just_ends_comes_back_as_a_question(swept):
    """「한 번 더 띄운다」로 뜬 세션이 그냥 끝날 때마다 다시 집힌다 — 띄우기마다 사람의 답이 하나씩 있어 끝없이 돌지 않는다."""
    swept.capped()
    swept.sweep()
    for turn in range(3):
        assert len(swept.cards("open")) == 1, turn
        swept.age(0.1)
        swept.answer(opt="1")
        n = len(swept.runs)
        for _ in range(8):
            swept.sweep()
            swept.age(0.6)
        assert len(swept.runs) == n + 1, turn


def test_a_withdrawn_card_does_nothing(swept):
    swept.capped()
    swept.sweep()
    tracker.set_decision_state(swept.conn, swept.cards()[0]["id"], "dropped")
    n = len(swept.runs)
    swept.sweep()
    swept.age(1)
    swept.sweep()
    assert len(swept.runs) == n and len(swept.cards()) == 1


def test_a_written_answer_reaches_the_prompt(swept):
    swept.capped()
    swept.sweep()
    swept.answer(text="{wd_bin} 시험은 빼고\n두 브랜치로 나눠라")
    swept.sweep()
    text = swept.prompts()[-1]
    assert "글로 답했다" in text and "> {{wd_bin}} 시험은 빼고\n> 두 브랜치로 나눠라" in text and FIRST in text


def test_a_written_answer_held_by_a_live_session_still_reaches_the_prompt(swept, alive):   # noqa: F811
    swept.capped()
    swept.sweep()
    _busy_session(swept.conn, alive, swept.iid)
    swept.answer(text="두 브랜치로 나눠라")
    n = len(swept.runs)
    swept.sweep()
    assert len(swept.runs) == n and swept.logs("[머지 수리 보류]")
    _session_ends(alive)
    assert merge_worker.sweep_held_repairs(swept.conn)["relaunched"] == 1
    swept.sweep()
    assert len(swept.runs) == n + 1 and "> 두 브랜치로 나눠라" in swept.prompts()[-1]


def test_an_answer_days_later_is_not_lost_to_a_live_session(swept, alive):   # noqa: F811
    """보류 재집기는 진 지 사흘까지만 집는다."""
    swept.capped()
    swept.sweep()
    swept.age(24 * 5)
    _busy_session(swept.conn, alive, swept.iid)
    swept.answer(opt="1")
    n = len(swept.runs)
    assert swept.sweep()["reasons"] and len(swept.runs) == n and not swept.logs("[머지 수리 보류]")
    _session_ends(alive)
    swept.sweep()
    swept.sweep()
    assert len(swept.runs) == n + 1


def test_dying_between_the_record_and_the_launch_launches_nothing(swept, monkeypatch):
    """답을 한 것으로 적고 죽으면 안 뜨는 쪽이다 — 둘이 뜨지 않는다. 30분 뒤 아무도 안 맡은 실패로 한 번 집힌다."""
    swept.capped()
    swept.sweep()
    swept.age(1)
    swept.answer(opt="1")
    n = len(swept.runs)
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker, "launch_repair", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            swept.sweep()
    swept.sweep()
    assert len(swept.runs) == n
    swept.age(1)
    assert swept.sweep()["orphans"] == 1
    assert swept.sweep()["orphans"] == 0


def test_a_landing_between_does_not_lose_the_written_answer(swept):
    swept.capped()
    swept.sweep()
    done = tracker.merge_req_create(swept.conn, swept.iid, "b2", "초록", repo="claude")
    tracker.merge_req_mark(swept.conn, done, "merged", "abc")
    swept.answer(text="두 브랜치로 나눠라")
    swept.sweep()
    assert "> 두 브랜치로 나눠라" in swept.prompts()[-1] and FIRST not in swept.prompts()[-1]


# 다시 줄

def test_a_contention_goes_back_in_line_once_after_an_hour(swept):
    rid = swept.fail(CONTENTION)
    swept.age(0.9)
    assert swept.sweep()["relined"] == 0 and swept.state(rid) == "failed"
    swept.age(0.2)
    assert swept.sweep()["relined"] == 1
    row = tracker.merge_req(swept.conn, rid)
    assert row["state"] == "approved" and not tracker.merge_req_held(row) and "사람" not in row["detail"]
    assert len(swept.logs("[머지 다시 줄 세움]")) == 1 and swept.runs == []
    # 또 내려갔다 — 한 번 더 세우지 않고 진단으로 간다
    swept.age(1)
    tracker.merge_req_mark(swept.conn, rid, "failed", CONTENTION)
    assert swept.sweep()["launched"] == 0
    swept.age(1.1)
    assert swept.sweep()["launched"] == 1
    assert swept.state(rid) == "failed" and FIRST in swept.prompts()[-1] and "경합" in swept.logs("[머지 진단]")[0]
    n = len(swept.events())
    assert swept.sweep()["launched"] == 0 and len(swept.events()) == n


@pytest.mark.parametrize("n", [1, 2])
def test_with_notice_only_a_repeated_contention_calls_once(swept, n):
    """알림만 가는 설정은 상한의 사건을 안 남긴다 — 점검마다 되풀이하면 알림이 끝없고 다른 실패의 몫을 다 쓴다."""
    defaults.put(swept.conn, "gate.red_end", "notify")
    rids = [swept.fail(CONTENTION, branch=b) for b in ("b", "b2")[:n]]
    swept.age(2)
    assert swept.sweep()["relined"] == n
    swept.age(1)
    for rid in rids:
        tracker.merge_req_mark(swept.conn, rid, "failed", CONTENTION)
    swept.age(2)
    before = len(swept.notes)
    other = swept.fail(branch="b3", iid=tracker.create(swept.conn, "다른", size="M"))
    swept.age(1)
    for _ in range(4):
        swept.sweep()
    assert len(swept.notes) - before - len(swept.runs) == n and len(swept.logs("[머지 수리 미발사]")) == n
    assert (redfollow.ORPHAN_EV, str(other)) in swept.events()


@pytest.mark.parametrize("detail", [CONTENTION, merge_worker.CRASH_HEAD + "KeyError: 'x'"])
def test_a_single_failure_at_the_limit_is_asked_again_too(swept, detail):
    """경합과 탈로 상한에 온 요청은 진 행이 하나뿐이다 — 답으로 뜬 세션이 그냥 끝나면 또 띄우지 않고 다시 묻는다."""
    rid = swept.fail(detail)
    swept.age(2)
    swept.sweep()
    swept.age(1)
    tracker.merge_req_mark(swept.conn, rid, "failed", detail)
    for _ in range(4):
        swept.age(1.1)
        swept.sweep()
    for turn in range(3):
        assert len(swept.cards("open")) == 1, turn
        swept.age(0.1)
        swept.answer(opt="1")
        n = len(swept.runs)
        for _ in range(6):
            swept.sweep()
            swept.age(0.6)
        assert len(swept.runs) == n + 1, turn


@pytest.mark.parametrize("detail", [merge_worker.CRASH_HEAD + "KeyError: 'x'", merge_worker.TIMEOUT_HEAD + "커밋은 남지 않았다",
                                    merge_worker.LATE_FAILED_WHY, merge_worker.RELEASED_HEAD])
def test_a_failure_without_a_verdict_goes_back_in_line_first(swept, detail):
    """게이트가 진 것이 아니다 — 먼저 다시 세우고, 또 그러면 뜨는 세션에게 없는 빨강과 없는 정지를 말하지 않는다."""
    rid = swept.fail(detail)
    swept.age(0.9)
    assert swept.sweep()["orphans"] == 0
    swept.age(0.2)
    assert swept.sweep()["relined"] == 1 and swept.state(rid) == "approved" and swept.runs == []
    swept.age(1)
    tracker.merge_req_mark(swept.conn, rid, "failed", detail)
    swept.age(1.1)
    assert swept.sweep()["launched"] == 1
    text = swept.prompts()[-1]
    assert FIRST in text and "머지 도중에 탈이 나" in text and "정지했다" not in text and "red 다" not in text


def test_failing_again_in_the_very_second_is_not_a_refusal(swept):
    rid = swept.fail(CONTENTION)
    swept.age(2)
    assert swept.sweep()["relined"] == 1
    at, = swept.conn.execute("SELECT at FROM session_event WHERE kind=?", (redfollow.RELINED_EV,)).fetchone()
    tracker.merge_req_mark(swept.conn, rid, "failed", CONTENTION)
    swept.conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (at, rid))
    swept.conn.commit()
    swept.age(2)
    assert swept.sweep()["launched"] == 1


def test_a_refused_reline_says_so_once(swept):
    rid = swept.fail(CONTENTION, branch="gone")
    swept.age(2)
    for _ in range(3):
        swept.sweep()
        swept.age(1)
    line, = swept.logs("[머지 다시 줄 세움]")
    assert "브랜치 gone 가 없다" in line and swept.state(rid) == "failed" and swept.runs == []


def test_a_contention_already_landed_or_taken_over_stays(swept):
    a, b = swept.fail(CONTENTION), swept.fail(CONTENTION, branch="b2")
    _git(swept.repo, "merge", "-q", "b")
    tracker.merge_req_create(swept.conn, swept.iid, "b2", "초록", repo="claude")
    swept.age(2)
    assert swept.sweep()["relined"] == 0 and (swept.state(a), swept.state(b)) == ("failed", "failed")


# 아무도 안 맡은 실패

def test_a_failure_that_may_have_landed_is_not_put_back(swept, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: None)
    a, b = swept.fail(merge_worker.RELEASED_HEAD), swept.fail(CONTENTION, branch="b2")
    swept.age(2)
    swept.sweep()
    assert (swept.state(a), swept.state(b)) == ("failed", "approved")


def test_a_failure_with_unknown_words_is_not_called_a_red(swept):
    """새로 생길 실패 글도 「게이트가 졌고 줄이 섰다」로 읽지 않는다. 옛 빨강(꼬리 없는 것)만 그렇게 읽는다."""
    row = tracker.merge_req(swept.conn, swept.fail())
    said = {d: merge_worker.repair_prompt(row, "gate_red", d) for d in ("처음 보는 까닭", "게이트 종료코드 1", OWN + merge_worker.HALT_TAIL + "x", OWN + merge_worker.NO_HALT_TAIL)}
    assert ["정지했다" in t for t in said.values()] == [False, True, True, False]


@pytest.mark.parametrize("closed", [False, True])
def test_a_failure_nobody_took_is_launched_once(swept, closed):
    rid = swept.fail()
    if closed:
        tracker.update(swept.conn, swept.iid, state="done")
    swept.age(0.4)
    assert swept.sweep()["orphans"] == 0
    swept.age(0.2)
    assert swept.sweep()["orphans"] == 1
    text, = swept.prompts()
    assert ("이미 닫혔지만" in text) is closed and FIRST not in text and swept.events() == [("merge_red_orphan", str(rid))]
    swept.age(2)
    swept.sweep()
    assert len(swept.runs) == 1


def test_a_repair_that_just_ended_counts_as_nobody(swept):
    swept.red()
    swept.age(1)
    assert len(swept.runs) == 1 and swept.sweep()["orphans"] == 1 and len(swept.runs) == 2


@pytest.mark.parametrize("why", ["again", "landed", "gone", "absent", "live", "unknown", "asked", "held", "waiting", "called", "old"])
def test_a_failure_somebody_has_is_left_alone(swept, monkeypatch, alive, why):   # noqa: F811
    rid = swept.fail(branch="gone") if why == "gone" else swept.fail(f"{merge_worker.BRANCH_ABSENT_HEAD}b — 없다") if why == "absent" else swept.fail()
    if why == "again":
        tracker.merge_req_create(swept.conn, swept.iid, "b", "초록", repo="claude")
    elif why == "landed":
        _git(swept.repo, "merge", "-q", "b")
    elif why == "live":
        tracker.add_session(swept.conn, swept.iid, "lbl", SID_A, "aaaaaaaa")
        swept.live = [{"id": "aaaaaaaa", "pid": 7, "state": "working"}]
    elif why == "unknown":
        monkeypatch.setattr(dispatch, "agents", lambda *a, **kw: (_ for _ in ()).throw(OSError("claude 없음")))
    elif why == "asked":
        tracker.add_decision(swept.conn, swept.iid, title="다른 물음", body="x")
    elif why == "held":
        _busy_session(swept.conn, alive, swept.iid)
        merge_worker.launch_repair(tracker.merge_req(swept.conn, rid), "gate_red", OWN)
    elif why == "waiting":
        tracker.update(swept.conn, swept.iid, tags=tracker.WAIT_PC_TAG)
    elif why == "called":
        defaults.put(swept.conn, "gate.red_end", "notify")
        merge_worker._many_reds(swept.conn, rid, tracker.merge_req(swept.conn, rid), "수리 연속 빨강", "3회 졌다")
    swept.age(24 * 3 + 1 if why == "old" else 1)
    out = swept.sweep()
    assert (out["orphans"], out["reasons"], swept.runs) == (0, [], [])


def test_two_launches_a_tick(swept):
    for b in ("b", "b2", "b3"):
        swept.fail(branch=b, iid=tracker.create(swept.conn, b, size="M"))
    swept.age(1)
    assert swept.sweep()["launched"] == 2 and len(swept.runs) == 2
    assert swept.sweep()["launched"] == 1 and len(swept.runs) == 3


def test_failures_before_the_first_sweep_are_left_alone(swept):
    swept.conn.execute("DELETE FROM setting WHERE key=?", (redfollow.SINCE_KEY,))
    swept.fail(CONTENTION)
    swept.fail(branch="b2")
    swept.age(2)
    now = dt.datetime.now()
    for h in (0, 1, 2):
        out = swept.sweep(now=now + dt.timedelta(hours=h))
        assert (out["orphans"], out["relined"]) == (0, 0)
    rid = swept.fail(branch="b3")
    swept.conn.execute("UPDATE merge_request SET updated=? WHERE id=?", ((now + dt.timedelta(minutes=5)).isoformat(timespec="seconds"), rid))
    swept.conn.commit()
    assert swept.sweep(now=now + dt.timedelta(hours=3))["orphans"] == 1


# 탈

@pytest.mark.parametrize("step", ["_answers", "_answer", "_reline", "_card", "_orphan"])
def test_one_broken_step_leaves_the_others(swept, monkeypatch, step):
    other, third = (tracker.create(swept.conn, t, size="M") for t in ("둘째", "셋째"))
    swept.capped()
    swept.sweep()
    swept.answer(opt="2")
    line = swept.fail(CONTENTION, branch="b2", iid=other)
    swept.fail(branch="b3", iid=third)
    swept.age(2)
    for _ in range(4):
        swept.red(iid=other, branch="c")
    n = len(swept.runs)

    def broken(*a):
        raise RuntimeError("깨졌다")
    monkeypatch.setattr(redfollow._Sweep, step, broken)
    out = swept.sweep()
    assert any("깨졌다" in r for r in out["reasons"])
    assert (out["answered"] == 1) is (step not in ("_answers", "_answer"))
    assert (swept.state(line) == "approved") is (step != "_reline")
    assert (len(tracker.decisions(swept.conn, other)) == 1) is (step != "_card")
    assert (len(swept.runs) == n + 1) is (step != "_orphan")


def test_a_broken_sweep_leaves_the_other_stages_of_the_tick(swept, monkeypatch, capsys):
    seen = []
    for name in ("sweep_held_repairs", "notify_unrepaired_halts"):
        monkeypatch.setattr(merge_worker, name, lambda conn, _n=name: seen.append(_n) or {})
    monkeypatch.setattr(redfollow, "sweep", lambda conn: seen.append("red") or (_ for _ in ()).throw(RuntimeError("깨졌다")))
    merge_worker.main(["--tick"])
    assert seen == ["sweep_held_repairs", "red", "notify_unrepaired_halts"]
    assert "red_follow_error" in capsys.readouterr().out
