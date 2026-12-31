"""기다리던 머지를 한 게이트로 묶는다(이슈 #20701 판 3) — 차례가 온 요청(앞장)이 뒤의 요청을 태워 사슬을 재고 한 번에 올린다.

그물의 축: ① 셋이 게이트 하나로 들어가고 요청마다 제 머지 커밋이 적힌다 ② 못 합치는 것은 빼고, 빨강이면 갈라서 하나 남은 것만 진다
③ 도는 사이 무엇이라도 움직이면 아무것도 안 올라간다 ④ 어디서 죽어도 올라간 것은 머지됨, 아닌 것은 대기다 ⑤ 선언이 없거나
정지한 저장소는 안 묶는다.

저장소와 게이트 명령은 진짜다. 게이트는 사슬의 길이(base 뒤의 머지 커밋 수)를 적고 `bad.txt` 가 있으면 빨강이다. 차례는 펌프 대신
시험이 부른다."""
import json
import os
import time

import pytest

import config
import coord
import linepump
import lineseat
import defaults
import merge_worker
import mergebundle
import tracker
import work
from test_merge_worker import _sh, conn, repo  # noqa: F401 — fixture·헬퍼 재사용
from test_merge_worker_line import LG, _epoch, line  # noqa: F401
from test_merge_worker_ledger import RUN, SKIP, _commit_cli, _plans, led  # noqa: F401
from test_merge_worker_remote import _infra_out

GATE = """#!/bin/sh
git rev-list --count --first-parent develop..HEAD >> "$LINE_DIR/gate"
echo "시험 : 실행됨"
[ ! -f bad.txt ] || { printf '> Task :app:test\\ncom.x.BadTest > bad() FAILED\\n'; exit 1; }
"""


@pytest.fixture
def pack(line, monkeypatch):                                      # noqa: F811
    """묶기를 켠 저장소. `pack.stand(…)` 는 요청들을 만들어 줄에 세운다."""
    line.local()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_bundle", True)
    (line.repo / "gate.sh").write_text(GATE)
    _sh(line.repo, "commit", "-am", "사슬을 세는 게이트")
    old, new = _sh(line.repo, "rev-parse", "develop~1"), line.request

    def request(branch, files):
        """base 보다 뒤처진 브랜치의 요청 — base 를 담은 브랜치는 게이트를 건너뛴다."""
        _sh(line.repo, "checkout", "-q", "-b", branch, old)
        for name in files:
            (line.repo / name).write_text(branch + "\n")
        _sh(line.repo, "add", ".")
        _sh(line.repo, "commit", "-m", branch)
        _sh(line.repo, "checkout", "-q", "develop")
        rid = new(branch)
        line.conn.execute("UPDATE merge_request SET created=? WHERE id=?", (f"2026-12-01T09:{rid % 60:02d}:00", rid))
        line.conn.commit()
        return rid
    line.request, line.repairs = request, []
    monkeypatch.setattr(merge_worker, "launch_repair", lambda row, verdict, why: line.repairs.append((row["id"], verdict)))

    def stand(*branches, bad=()):
        rids = [line.request(b, ["bad.txt" if b in bad else f"{b}.txt"]) for b in branches]
        line.drain()
        assert all(line.seat(r)["state"] == "queued" for r in rids)
        return rids

    def during(action):
        """게이트가 끝난 바로 뒤에 한 번 부른다."""
        real, todo = merge_worker._run_gate_cmd, [action]

        def run(*a, **kw):
            out = real(*a, **kw)
            if todo:
                todo.pop()()
            return out
        monkeypatch.setattr(merge_worker, "_run_gate_cmd", run)
    line.stand, line.during = stand, during
    line.states = lambda rids: [line.req(r)["state"] for r in rids]
    line.sizes = lambda: [int(n) for n in line.gates()]
    line.top = lambda: _sh(line.repo, "rev-parse", "develop")
    line.logs = lambda rid: [e["text"] for e in tracker.logs(line.conn, line.req(rid)["issue_id"])]

    def run(rid, *pc):
        """펌프처럼 쓸모없어진 자리를 거두고 `rid` 를 부른 뒤 워커를 돌린다."""
        for r in linepump._seats(line.conn):
            why = linepump._useless(line.conn, r)
            if why:
                lineseat.drop(line.conn, r["id"], why, now=time.time())
        line.call(rid, *pc)
        return line.drain()
    line.run = run
    return line


def _commit(repo, branch, name):                                  # noqa: F811
    """그 브랜치에 커밋 하나 — 메인 체크아웃은 develop 에 둔다."""
    wt = repo.parent / f"wt-{branch}"
    _sh(repo, "worktree", "add", str(wt), branch)
    (wt / name).write_text("늦은 커밋\n")
    _sh(wt, "add", ".")
    _sh(wt, "commit", "-m", f"{branch} 에 늦은 커밋")
    _sh(repo, "worktree", "remove", "--force", str(wt))


def _waits(pack, rid):
    """집기 전 모습으로 줄에서 기다리나 — 온 때도 그대로다."""
    seat = pack.seat(rid)
    return (pack.req(rid)["state"], pack.req(rid)["detail"], seat["state"], seat["came"]) == (
        "approved", merge_worker.LINE_WAIT, "queued", _epoch(pack.req(rid)["created"]))


# ── 한 게이트로 들어간다 ─────────────────────────────────────────────

def test_three_go_through_one_gate(pack, monkeypatch):
    seen, events = [], []
    monkeypatch.setattr(merge_worker, "_hooks_after_drain", lambda conn, merged, out: seen.append(merged))
    monkeypatch.setattr(coord, "record_event", lambda conn, iid, kind, text: events.append((iid, kind)))
    rids, base = pack.stand("one", "two", "three"), pack.top()
    out = pack.run(rids[0])
    assert (out["merged"], out["failed"], out["held"]) == (3, 0, 0) and pack.sizes() == [3]
    assert pack.states(rids) == ["merged"] * 3
    assert [r["id"] for r in seen[-1]["edge"]] == rids
    issues = [pack.req(r)["issue_id"] for r in rids]
    assert sorted(events) == sorted((i, "merge") for i in issues)
    # 요청마다 머지 커밋 하나 — 적힌 sha 가 제 브랜치를 들인 커밋이고, 문구에 제 이슈가 있다
    chain = _sh(pack.repo, "rev-list", "--first-parent", "--reverse", f"{base}..develop").split()
    assert len(chain) == 3
    for rid, iid, merge, branch in zip(rids, issues, chain, ("one", "two", "three")):
        assert merge.startswith(pack.req(rid)["detail"]) and pack.req(rid)["bundle"] == rids[0]
        assert _sh(pack.repo, "rev-parse", f"{merge}^2") == _sh(pack.repo, "rev-parse", branch)
        assert _sh(pack.repo, "log", "-1", "--format=%s", merge).startswith(f"[#{iid}] 머지: {branch} — 관제소 머지 큐")
        shas = [r["sha"] for r in pack.conn.execute("SELECT sha FROM issue_commit WHERE issue_id=?", (iid,))]
        assert shas == [_sh(pack.repo, "rev-parse", branch)], "커밋은 제 것만 적는다"
        done = [t for t in pack.logs(rid) if t.startswith(tracker.MERGED_LOG_HEAD)]
        assert len(done) == 1 and f"한 묶음(큐 {'·'.join(map(str, rids))})" in done[0]
        assert not [t for t in pack.logs(rid) if "게이트 트리" in t]
    assert (pack.repo / "three.txt").exists() and _sh(pack.repo, "status", "--porcelain", "--untracked-files=no") == ""
    assert f"묶음 — 큐 {rids[1]}·{rids[2]}" in pack.seat(rids[0])["note"]


def test_only_the_leader_has_gate_times(pack):
    """게이트 판 수를 요청 수로 세지 않게 — 태운 요청은 집은 때와 끝난 때만 남는다."""
    rids = pack.stand("one", "two")
    pack.run(rids[0])
    lead, rider = (tracker.merge_progress_map(pack.conn, rids)[r] for r in rids)
    assert lead["gate_start_at"] and lead["gate_end_at"] and lead["finished_at"]
    assert (rider["gate_start_at"], rider["gate_end_at"], rider["gate_skipped"]) == (None, None, 0)
    assert rider["picked_at"] and rider["finished_at"]


def test_the_setting_limits_the_bundle(pack):
    rids = pack.stand("one", "two", "three")
    tracker.setting_set(pack.conn, "line.bundle", "2")
    pack.run(rids[0])
    assert pack.sizes() == [2] and pack.states(rids) == ["merged", "merged", "approved"]


def test_a_blocked_request_gives_its_place_to_the_next(pack):
    """`precheck` 이 까닭을 내는 요청은 안 태운다 — 까닭은 제 차례에 말한다."""
    rids = pack.stand("one", "two", "three")
    tracker.setting_set(pack.conn, "line.bundle", "2")
    (pack.repo / "two.txt").write_text("미커밋\n")
    pack.run(rids[0])
    assert pack.states(rids) == ["merged", "approved", "merged"] and _waits(pack, rids[1])


def test_the_conflicting_one_is_left_out(pack):
    rids = [pack.request("one", ["same.txt"]), pack.request("two", ["same.txt"]), pack.request("three", ["three.txt"])]
    pack.drain()
    assert pack.run(rids[0])["merged"] == 2 and pack.sizes() == [2]
    assert pack.states(rids) == ["merged", "approved", "merged"] and _waits(pack, rids[1])
    assert (pack.repo / "same.txt").read_text() == "one\n" and pack.req(rids[1])["bundle"] == 0 and not pack.repairs


def test_alone_after_a_conflict_it_is_the_old_single_request(pack):
    """태운 것이 다 빠지면 요청 하나와 같다 — 빨강이면 저장소가 서고 수리 세션이 뜬다."""
    defaults.put(pack.conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    rids = [pack.request("one", ["bad.txt"]), pack.request("two", ["bad.txt"])]
    pack.drain()
    out = pack.run(rids[0])
    assert (out["failed"], out["stopped"], pack.sizes()) == (1, True, [1])
    assert pack.states(rids) == ["failed", "approved"] and pack.repairs == [(rids[0], "gate_red")]
    assert pack.req(rids[0])["pack"] == str(rids[0])


def test_the_hook_gets_every_branch(pack, tmp_path):
    rec, hook = tmp_path / "hook", pack.repo / ".git" / "hooks" / "post-merge"
    hook.write_text(f'#!/bin/sh\n[ "$(git rev-parse --show-toplevel)" = "{pack.repo}" ] || exit 0\n'
                    f'echo "$GIT_REFLOG_ACTION|$WATCHDOG_MERGED_BRANCHES" >> "{rec}"\n')
    hook.chmod(0o755)
    rids = pack.stand("one", "two")
    pack.run(rids[0])
    assert rec.read_text() == "merge one two|one two\n"
    (last,) = pack.stand("three")
    pack.run(last)
    assert rec.read_text().splitlines()[1:] == ["merge three|"]


def test_one_finishing_that_throws_does_not_stop_the_others(pack, monkeypatch):
    rids, woke, events = pack.stand("one", "two", "three"), [], []
    monkeypatch.setattr(coord, "record_event", lambda conn, iid, kind, text: events.append(iid))

    def archive(conn, row, sha):                                  # noqa: F811 — 깨우기 바로 앞이다
        if row["branch"] != "three":
            raise RuntimeError("치우다 멈췄다")
    monkeypatch.setattr(merge_worker, "archive_after_merge", archive)
    monkeypatch.setattr(merge_worker, "_resume_waiters", lambda conn, row, sha: woke.append(row["id"]))
    assert pack.run(rids[0])["merged"] == 3
    assert pack.states(rids) == ["merged"] * 3 and sorted(woke) == rids, "던진 요청도 기다리던 이슈는 깨운다"
    assert sorted(events) == sorted(pack.req(r)["issue_id"] for r in rids), "조정자 사건은 요청마다 하나다"
    assert any(t.startswith("[머지 뒤처리 실패] one") for t in pack.logs(rids[0]))


def test_a_throw_right_after_the_upload_does_not_send_riders_back(pack, monkeypatch):
    """올린 뒤 끝맺기 앞에서 던져도 태운 요청은 머지됨이다 — 대기로 돌리면 이미 든 브랜치를 또 돌린다."""
    rids = pack.stand("one", "two")

    def boom(*a, **kw):
        raise RuntimeError("끝맺기 앞")
    monkeypatch.setattr(merge_worker, "_finish_bundle", boom)
    assert pack.run(rids[0])["merged"] == 1
    assert pack.req(rids[1])["state"] == "merged"


def test_ledger_green_covers_the_bundle(pack, led):               # noqa: F811
    """같은 트리의 초록 기록이면 게이트 없이 묶음이 들어간다."""
    _commit_cli(pack.repo)
    _plans(led, default=RUN)
    rids = pack.stand("one", "two")
    _plans(led, default=SKIP)
    config.MERGE_REPOS["edge"]["gate_marks"] = ("  test task : 실행됨",)
    assert pack.run(rids[0])["merged"] == 2 and pack.sizes() == [] and pack.states(rids) == ["merged"] * 2
    assert [pack.req(r)["bundle"] for r in rids] == [rids[0]] * 2


# ── 빨강 ─────────────────────────────────────────────

def test_red_splits_until_one_is_left(pack):
    rids = pack.stand("one", "two", "three", "four", bad=("three",))
    a, b, c, d = rids
    out = pack.run(a)
    assert (out["held"], out["failed"], out["stopped"]) == (1, 0, False)
    assert all(_waits(pack, r) for r in rids) and not pack.repairs
    assert [pack.req(r)["pack"] for r in rids] == [f"{a},{b}"] * 2 + [f"{c},{d}"] * 2
    assert all(any(f"묶음이 빨강이라 갈라 다시 돈다 — 큐 {a}·{b} / {c}·{d}" in t for t in pack.logs(r)) for r in rids)
    assert pack.run(a)["merged"] == 2
    assert pack.run(c)["held"] == 1 and _waits(pack, c) and _waits(pack, d) and not pack.repairs
    out = pack.run(c)      # 갈려 혼자 남은 빨강도 한 번 더 돈다(#20837) — 줄도 수리도 아직이다
    assert (out["held"], out["failed"], out["stopped"]) == (1, 0, False) and not pack.repairs
    assert pack.req(c)["detail"].startswith(merge_worker.AGAIN_WAIT) and pack.req(c)["pack"] == str(c)
    # 다시 선 c 는 온 때가 새로워 d 가 앞선다. 여기서는 c 가 마저 지는 것을 재려고 온 때를 처음으로 되돌려 둔다
    cell = dict(tracker.merge_req_again(pack.req(c)), at=pack.req(c)["created"])
    tracker.merge_req_set_again(pack.conn, c, json.dumps(cell, ensure_ascii=False))
    pack.drain()      # 다음 순회가 다시 선 요청의 자리를 만든다
    out = pack.run(c)      # 앞 묶음이 develop 의 끝을 초록으로 재 두어 줄은 안 선다(#20837)
    assert (out["failed"], out["stopped"]) == (1, False)
    assert pack.sizes() == [4, 2, 2, 1, 1]
    assert pack.states(rids) == ["merged", "merged", "failed", "approved"] and pack.repairs == [(c, "gate_red")]
    assert not merge_worker._halt_reason(pack.conn, "edge")
    # 고쳐 다시 올린 요청도 혼자 돈다
    pack.drain()
    assert pack.run(d)["merged"] == 1 and pack.sizes()[5:] == [1]
    _sh(pack.repo, "worktree", "add", str(pack.repo.parent / "fix"), "three")
    _sh(pack.repo.parent / "fix", "rm", "-q", "bad.txt")
    _sh(pack.repo.parent / "fix", "commit", "-m", "고쳤다")
    again = tracker.merge_req_create(pack.conn, pack.req(c)["issue_id"], "three", "초록")
    tracker.merge_req_mark(pack.conn, again, "approved", "")
    pack.conn.execute("UPDATE merge_request SET created=? WHERE id=?", (pack.req(c)["created"], again))      # 줄의 맨 앞으로
    pack.conn.commit()
    five = pack.request("five", ["five.txt"])
    pack.drain()
    pack.run(again)
    assert pack.sizes()[-1] == 1 and pack.states([again, five]) == ["merged", "approved"]


def test_red_with_a_cancelled_rider_measures_the_rest_again(pack):
    """둘을 잰 빨강은 남은 하나의 탓이 아니다."""
    rids = pack.stand("one", "two", bad=("two",))
    pack.during(lambda: tracker.merge_req_mark(pack.conn, rids[1], "canceled", "사람이 취소"))
    assert pack.run(rids[0])["held"] == 1
    assert pack.states(rids) == ["approved", "canceled"] and not pack.repairs
    assert pack.run(rids[0])["merged"] == 1 and pack.sizes() == [2, 1]


# ── 도는 사이 움직였다 ─────────────────────────────────────────────

def test_a_commit_on_a_rider_stops_the_upload(pack):
    rids, base = pack.stand("one", "two", "three"), pack.top()
    pack.during(lambda: _commit(pack.repo, "two", "late.txt"))
    assert pack.run(rids[0])["merged"] == 0
    assert pack.top() == base and pack.states(rids) == ["approved"] * 3
    held = pack.req(rids[1])["detail"]
    assert held.startswith("보류(1/3): ") and "브랜치가 움직였다" in held
    assert mergebundle.alone(pack.req(rids[1]), [], held), "워커가 쓰는 글을 고르는 쪽이 알아본다"
    assert _waits(pack, rids[0]) and _waits(pack, rids[2])
    assert pack.run(rids[0])["merged"] == 2 and pack.states(rids) == ["merged", "approved", "merged"]
    assert pack.run(rids[1])["merged"] == 1 and (pack.repo / "late.txt").exists() and pack.sizes() == [3, 2, 1]


def test_a_commit_on_the_leader_counts_on_the_leader(pack):
    rids, base = pack.stand("one", "two"), pack.top()
    pack.during(lambda: _commit(pack.repo, "one", "late.txt"))
    pack.run(rids[0])
    assert pack.top() == base and "브랜치가 움직였다" in pack.req(rids[0])["detail"] and _waits(pack, rids[1])
    # 다시 줄에 서며 글이 덮여도 혼자 돈다 — 또 묶여 헛돌지 않는다
    tracker.merge_req_mark(pack.conn, rids[0], "approved", "대기: 무거운 시험 줄에서 차례를 기다린다 · 보류 1/3 유지")
    row = pack.req(rids[0])
    assert row["pack"] == str(rids[0]) and mergebundle.alone(row, [row], row["detail"])


def test_a_commit_just_before_the_upload_stops_it(pack, monkeypatch):
    rids, base = pack.stand("one", "two"), pack.top()
    real = merge_worker._wait_index_clean
    monkeypatch.setattr(merge_worker, "_wait_index_clean", lambda *a: (_commit(pack.repo, "two", "late.txt"), real(*a))[1])
    pack.run(rids[0])
    assert pack.top() == base and "게이트 뒤 브랜치가 움직였다" in pack.req(rids[1])["detail"] and _waits(pack, rids[0])


def test_a_cancelled_rider_stops_the_upload_and_stays_cancelled(pack):
    rids, base = pack.stand("one", "two", "three"), pack.top()
    pack.during(lambda: tracker.merge_req_mark(pack.conn, rids[1], "canceled", "사람이 취소"))
    pack.run(rids[0])
    assert pack.top() == base and pack.states(rids) == ["approved", "canceled", "approved"]
    assert pack.req(rids[1])["detail"] == "사람이 취소" and _waits(pack, rids[0]) and _waits(pack, rids[2])
    assert pack.run(rids[0])["merged"] == 2 and not (pack.repo / "two.txt").exists()


@pytest.mark.parametrize("subject", ["남의 머지", "auto-sync: 세션 기록"])
def test_a_moved_base_holds_only_the_leader(pack, subject):
    """묶음은 3-way 로 올리지 않는다 — 끼어든 것이 auto-sync 뿐이어도."""
    rids = pack.stand("one", "two")
    pack.during(lambda: _sh(pack.repo, "commit", "--allow-empty", "-m", subject))
    pack.run(rids[0])
    assert _sh(pack.repo, "log", "-1", "--format=%s") == subject
    assert pack.req(rids[0])["detail"].startswith("보류(1/3): 게이트 도중 develop 가 움직였다")
    assert pack.req(rids[0])["state"] == "approved" and _waits(pack, rids[1])


def test_infra_hold_counts_only_on_the_leader(pack, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "remote", {"client": "bin/pc-run", "args": ["esq-test"]})
    rids = pack.stand("one", "two")
    pack.client(75, _infra_out("ssh 끊김"))
    monkeypatch.setattr(merge_worker, "_seat_end", lambda conn, seat: lineseat.end(conn, seat.rid, "done", now=time.time()))
    pack.run(rids[0], LG)
    assert pack.req(rids[0])["state"] == "approved" and pack.req(rids[0])["detail"] != merge_worker.LINE_WAIT
    assert _waits(pack, rids[1])


@pytest.mark.parametrize("landed,rc", [(True, 124), (True, 1), (False, 124), (False, 1)])
def test_a_failed_upload_is_judged_by_the_end_of_the_chain(pack, monkeypatch, landed, rc):
    rids, base, real = pack.stand("one", "two"), pack.top(), merge_worker._git_merge_retrying_index_lock

    def cut(path, *args, **kw):
        if "--ff-only" not in args:
            return real(path, *args, **kw)
        if landed:
            real(path, *args, **kw)
        return rc, "", "올리다 끊겼다"
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", cut)
    pack.run(rids[0])
    if landed:
        assert pack.states(rids) == ["merged"] * 2 and "타임아웃" in pack.req(rids[1])["detail"]
    else:
        assert pack.top() == base and pack.states(rids) == ["approved"] * 2 and not pack.repairs
        assert pack.req(rids[0])["detail"].startswith("보류(1/3): 잰 묶음을 못 올렸다") and _waits(pack, rids[1])


def test_a_commit_on_top_during_the_late_hook_is_still_our_upload(pack, monkeypatch):
    """올린 뒤 늦은 훅이 시한에 끊기는 사이 base 에 커밋이 더 얹혔다 — 묶음은 올라간 것이고, 남의 커밋을 우리 트리로 재지 않는다."""
    rids, real = pack.stand("one", "two"), merge_worker._git_merge_retrying_index_lock

    def cut(path, *args, **kw):
        out = real(path, *args, **kw)
        if "--ff-only" not in args:
            return out
        (pack.repo / "top.txt").write_text("남의 커밋\n")
        _sh(pack.repo, "add", "top.txt")
        _sh(pack.repo, "commit", "-m", "남의 커밋")
        return 124, "", "60초 안에 안 끝났다(timeout)"
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock", cut)
    assert pack.run(rids[0])["merged"] == 2 and pack.states(rids) == ["merged"] * 2
    chain = _sh(pack.repo, "rev-list", "--first-parent", "--reverse", "-3", "develop").split()
    assert all(m.startswith(pack.req(r)["detail"].split()[0]) for r, m in zip(rids, chain))
    assert not [t for r in rids for t in pack.logs(r) if "게이트 트리" in t]


# ── 죽은 워커 ─────────────────────────────────────────────

def _die(pack, rid, where, nth=1):
    """부른 요청을 도는 워커가 `merge_worker.<where>` 의 `nth` 번째 부름에서 죽는다 — 뒷정리 없이."""
    pack.call(rid)
    pid = os.fork()
    if pid == 0:
        try:
            real, seen = getattr(merge_worker, where), []

            def die(*a, **kw):
                seen.append(1)
                if len(seen) == nth:
                    os._exit(9)
                return real(*a, **kw)
            setattr(merge_worker, where, die)
            merge_worker.drain(repo="edge")
        finally:
            os._exit(1)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 9


@pytest.mark.parametrize("where,nth", [("_finish_bundle", 1), ("_finish_merged", 1), ("_finish_merged", 2), ("_resume_waiters", 1),
                                       ("_resume_waiters", 2), ("_coord_after", 1)])
def test_a_worker_dead_after_the_upload(pack, monkeypatch, where, nth):
    rids = pack.stand("one", "two", "three")
    _die(pack, rids[0], where, nth)
    top, woke, cut = pack.top(), [], where == "_resume_waiters" and rids[nth - 1]
    assert (pack.repo / "three.txt").exists() and "running" in pack.states(rids)
    left = [r for r in rids if pack.req(r)["state"] == "running"]
    monkeypatch.setattr(merge_worker, "_resume_waiters", lambda conn, row, sha: woke.append(row["id"]))
    pack.drain()
    assert pack.states(rids) == ["merged"] * 3 and pack.top() == top
    assert set(left) <= set(woke), "기다리던 이슈를 깨운다"
    assert not cut or cut in woke, "머지됨까지 적고 깨우기 앞에서 끊긴 요청도 깨운다"
    chain = _sh(pack.repo, "rev-list", "--first-parent", "--reverse", "-3", "develop").split()
    assert all(m.startswith(pack.req(r)["detail"].split()[0]) for r, m in zip(rids, chain))
    assert [pack.req(r)["bundle"] for r in rids] == [rids[0]] * 3
    assert not work.open_rows(pack.conn, "merge_local", states=("started", "uncertain"))


def test_a_worker_dead_before_the_upload(pack):
    rids, base = pack.stand("one", "two", "three"), pack.top()
    _die(pack, rids[0], "_base_move_plan")
    pack.drain()
    assert pack.top() == base and pack.states(rids) == ["failed", "approved", "approved"]
    assert [pack.req(r)["detail"] for r in rids[1:]] == [merge_worker.REAPED] * 2 and not pack.repairs
    assert all(pack.seat(r)["came"] == _epoch(pack.req(r)["created"]) for r in rids[1:])
    pack.conn.execute("UPDATE pc_run SET beat=0 WHERE state='running'")      # 죽은 자리는 소식이 끊겨 빠진다
    pack.conn.commit()
    assert pack.run(rids[1])["merged"] == 2


def test_a_worker_dead_while_boarding(pack):
    """새 일을 적기 전에 죽었다 — 줄에 섰던 요청은 옛 일 번호가 남아 30분 회수가 안 거둔다."""
    rids = pack.stand("one", "two")
    _die(pack, rids[0], "run_local")
    assert pack.states(rids) == ["running"] * 2
    pack.drain()
    assert pack.states(rids) == ["approved"] * 2


def test_a_bundle_nobody_can_measure_waits_for_a_person(pack):
    rids = pack.stand("one", "two")
    _die(pack, rids[0], "_base_move_plan")
    head = pack.repo / ".git" / "MERGE_HEAD"
    head.write_text(pack.top() + "\n")
    pack.drain()
    assert pack.states(rids) == ["running"] * 2, "앞장을 못 재면 태운 요청도 손대지 않는다"
    ok, _why = merge_worker.clear_uncertain(pack.conn, rids[1])
    assert ok and pack.states(rids) == ["failed"] * 2, "한 요청을 풀면 묶음이 함께 풀린다"


def test_letting_go_leaves_no_gap_for_the_reaper(pack, monkeypatch):
    """사람이 푸는 도중 다른 워커가 돌아도 푼 요청이 대기로 되살아나지 않는다 — 풀기는 저장소 락 없이 돈다."""
    rids = pack.stand("one", "two")
    _die(pack, rids[0], "_base_move_plan")
    head, settle = pack.repo / ".git" / "MERGE_HEAD", work.settle
    head.write_text(pack.top() + "\n")
    pack.drain()

    def settle_then_reap(*a, **kw):
        out = settle(*a, **kw)
        head.unlink(missing_ok=True)
        merge_worker.reap_lost_running(pack.conn, "edge")
        return out
    monkeypatch.setattr(work, "settle", settle_then_reap)
    assert merge_worker.clear_uncertain(pack.conn, rids[0])[0] and pack.states(rids) == ["failed"] * 2


# ── 안 묶는다 ─────────────────────────────────────────────

@pytest.mark.parametrize("off", ["선언", "설정"])
def test_no_bundle_without_the_declaration_or_setting(pack, monkeypatch, off):
    if off == "선언":
        monkeypatch.delitem(config.MERGE_REPOS["edge"], "gate_bundle")
    else:
        tracker.setting_set(pack.conn, "line.bundle", "1")
    rids = pack.stand("one", "two")
    pack.run(rids[0])
    assert pack.sizes() == [1] and pack.states(rids) == ["merged", "approved"] and pack.req(rids[0])["bundle"] == 0


def test_no_bundle_in_a_halted_repo(pack):
    """정지를 건 이슈의 요청은 정지 중에도 돈다 — 그 초록이 정지를 푸는 근거라 남을 태우지 않는다."""
    rids = pack.stand("one", "two")
    merge_worker._set_halt(pack.conn, pack.req(rids[0]), "빨강")
    pack.run(rids[0])
    assert pack.sizes() == [1] and pack.states(rids) == ["merged", "approved"]
    assert merge_worker._halt_reason(pack.conn, "edge") == ""


def test_undeclared_repo_red_writes_no_pack(pack, monkeypatch):
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "gate_bundle")
    defaults.put(pack.conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    (rid,) = pack.stand("one", bad=("one",))
    pack.run(rid)
    assert pack.req(rid)["state"] == "failed" and pack.req(rid)["pack"] == ""
