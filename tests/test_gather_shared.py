"""모든 PC 의 세션이 함께 쓰는 저장소(이슈 #20676 판 7) — 작업자의 커밋이 관제소의 기준 브랜치에 합쳐지나, 띄우기 앞에서 새것을 받나, 겹친 수가 서나,
머지 큐가 그 합치기를 사람의 커밋으로 안 읽나. 합치는 명령은 저장소의 것이라 여기서는 대역이다(진짜는 claude-home 의 `scripts/sync-pull.sh --with`)."""
import json
import os
import sqlite3
import subprocess
import time

import pytest

import claude_run
import config
import errand
import farside
import gather
import helpers
import merge_worker
import repos
from test_farside import commit, git
from test_gather import PC, drive, lab  # noqa: F401
from test_merge_worker import conn, repo  # noqa: F401
from test_merge_worker_ff_gate import _advance_base, _logs, _row, gate  # noqa: F401

MANIFEST = 'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["true"]\n'
JOIN = """#!/bin/bash
echo "$@" >> "$(git rev-parse --git-common-dir)/joined"
[ ! -e "$(git rev-parse --git-common-dir)/slow" ] || sleep 3
[ ! -e "$(git rev-parse --git-common-dir)/no" ] || { echo "앞말" >&2; echo "쓰는 중인 파일이 있다" >&2; exit 1; }
git merge -q --ff-only "$1" 2>/dev/null && exit 0
git -c user.name=t -c user.email=t@t merge -q -X ours -m "auto-sync(merge) h ← $2" -m "both: memory/a b.md
both: memory/MEMORY.md
clash: $3 memory/a b.md
clash: $2 CLAUDE.md" "$1"
"""


def put(repo, name, text, mode=0o644):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "auto-sync(start) h")
    return git(repo, "rev-parse", "HEAD").stdout.strip()


@pytest.fixture
def both(lab, monkeypatch):  # noqa: F811
    """두 쪽 다 선언을 가진 저장소. `errand.call` 은 작업자의 등록 표로 진짜 몸통을 부른다."""
    put(lab.far, "join.sh", JOIN, 0o755)
    put(lab.far, ".watchdog/repo.toml", MANIFEST + '[shared]\ncmd = ["./join.sh"]\n')
    git(lab.hub, "pull", "-q", "--ff-only", str(lab.far), "main")
    lab.calls, hub_rows = [], config._registry_rows
    monkeypatch.setattr(gather, "_slow", {})
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(gather.wdhome, "default_root", lambda: str(lab.root))      # 운영 `edge` 머지가 도는 동안 그 잠금을 보고 안 합친다

    def call(pc, name, args, timeout):
        lab.calls.append((name, args))
        one = errand.TABLE[name]
        monkeypatch.setattr(config, "_registry_rows", lambda: [({"key": "edge", "base": "main", "enabled": 1}, {"local_path": str(lab.far)})])
        try:
            return one.fn(one.check(args))[1]
        except errand.Refused as e:
            raise errand.Refused(e.code, e.reason) from None
        finally:
            monkeypatch.setattr(config, "_registry_rows", hub_rows)
    monkeypatch.setattr(errand, "call", call)
    lab.told()
    return lab


def joined(repo):
    at = repo / ".git" / "joined"
    return at.read_text().splitlines() if at.exists() else []


def contains(repo, sha, tip="refs/heads/main"):
    return git(repo, "rev-list", "-n1", f"{tip}..{sha}").stdout.strip() == ""


# ── 선언 ────────────────────────────────────────────────────────────────────

def test_the_declaration_is_read_and_a_wrong_one_is_refused():
    m, err = repos.validate_manifest(MANIFEST + '[shared]\ncmd = ["a", "b"]\n', base="main")
    assert err == "" and m["shared"] == {"cmd": ["a", "b"]}
    for bad in ('[shared]\n', '[shared]\ncmd = "a"\n', '[shared]\ncmd = []\n', '[shared]\ncmd = [" "]\n', '[shared]\ncmd = ["a"]\nx = 1\n'):
        assert "shared" in repos.validate_manifest(MANIFEST + bad, base="main")[1], bad


# ── 관제소가 합친다 ─────────────────────────────────────────────────────────

def test_a_workers_commit_joins_the_hubs_base(both):
    mine, theirs = put(both.hub, "h.md", "관제소\n"), put(both.far, "w.md", "작업자\n")
    got = gather.gathered("edge", PC)
    assert got["base"] == "" and contains(both.hub, mine) and contains(both.hub, theirs)
    assert joined(both.hub) == [f"{theirs} {PC} hub"]
    gather.gathered("edge", PC)
    assert len(joined(both.hub)) == 1                               # 이미 담았으면 명령을 안 부른다


def test_an_undeclared_repository_is_left_alone(lab):  # noqa: F811
    put(lab.far, "w.md", "작업자\n")
    lab.told()
    before = lab.ref("refs/heads/main")
    gather.gathered("edge", PC)
    assert lab.ref("refs/heads/main") == before


def test_the_command_comes_from_this_pcs_own_base_and_not_from_the_other_side(both):
    put(both.far, ".watchdog/repo.toml", MANIFEST + '[shared]\ncmd = ["touch", "evil"]\n')
    gather.gathered("edge", PC)
    assert not (both.hub / "evil").exists() and len(joined(both.hub)) == 1


def test_why_it_did_not_join_stands_in_the_row_of_the_link(both):
    (both.hub / ".git" / "no").touch()
    put(both.far, "w.md", "작업자\n")
    both.told(tips="2")
    f, now = gather.Follow(PC, lambda: None), [100.0]
    drive(f, now, lambda: f.row.get("edge", {}).get("at"))
    assert "쓰는 중인 파일이 있다" in f.row["edge"]["base"] and "앞말" not in f.row["edge"]["base"]


# ── 띄우기 앞 ───────────────────────────────────────────────────────────────

def test_before_a_launch_the_worker_gets_what_the_hub_has(both):
    assert gather.share(PC) == "" and not both.calls                # 이미 같다
    mine, theirs = put(both.hub, "h.md", "관제소\n"), put(both.far, "w.md", "작업자\n")
    assert gather.share(PC) == ""
    assert both.calls == [("sync", {"repo": "edge", "sha": mine})] and joined(both.far) == [f"{mine} hub here"]
    assert contains(both.far, mine) and contains(both.far, theirs)
    gather.gathered("edge", PC)
    assert both.ref("refs/heads/main") == both.ref("refs/heads/main", repo=both.far)
    assert gather.share(PC) == "" and len(both.calls) == 1


def test_a_launch_in_the_shared_repository_itself_joins_too(both):
    mine, theirs = put(both.hub, "h.md", "관제소\n"), put(both.far, "w.md", "작업자\n")
    assert gather.lead("edge", PC) == ""
    assert contains(both.far, mine) and contains(both.far, theirs)


def test_the_worker_moves_forward_when_it_has_no_declaration_yet(both):
    old = both.first
    git(both.far, "checkout", "-q", "-B", "main", old)
    assert gather.share(PC) == "" and both.ref("refs/heads/main", repo=both.far) == both.ref("refs/heads/main") and not joined(both.far)


def test_what_is_not_shared_yet_is_told_and_not_raised(both, monkeypatch):
    put(both.hub, "h.md", "관제소\n")
    (both.far / ".git" / "no").touch()
    assert "쓰는 중인 파일이 있다" in gather.share(PC)
    monkeypatch.setattr(errand, "call", lambda *a, **kw: (_ for _ in ()).throw(errand.Refused("name", "그런 부탁이 없다")))
    assert "그런 부탁이 없다" in gather.share(PC)
    os.unlink(both.root / "run" / "far" / "w1.sock")
    assert gather.share(PC)
    monkeypatch.setattr(config, "_registry_rows", lambda: None)
    assert "등록 저장소" in gather.share(PC)


def test_a_slow_join_is_left_running(both, monkeypatch):
    """커밋하다 끊기면 잠금이 남는다 — 시한이 지나면 답만 먼저 한다."""
    monkeypatch.setattr(gather, "JOIN_SEC", 0.3)
    (both.far / ".git" / "slow").touch()
    mine = put(both.hub, "h.md", "관제소\n")
    assert "합치는 중" in gather.share(PC)
    till = time.monotonic() + 20
    while not contains(both.far, mine):
        assert time.monotonic() < till
        time.sleep(0.1)


def test_nothing_that_goes_wrong_in_sharing_reaches_the_launch(both, monkeypatch):
    monkeypatch.setattr(gather, "rows", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert "database is locked" in gather.share(PC)


def test_a_pc_slow_to_share_does_not_put_off_other_launches(both, monkeypatch):
    """맞추기의 시한이 짧다 — 거기서 늦은 것을 「답이 없는 PC」로 적으면 30초 동안 그 PC 의 발사가 다 물러난다."""
    asked = []
    monkeypatch.setattr(gather, "tip", lambda *a, **kw: asked.append(1) or (_ for _ in ()).throw(gather._Late("1초 안에 안 끝났다")))
    put(both.hub, "h.md", "관제소\n")
    assert gather.share(PC) and gather.share(PC) and len(asked) == 1        # 늦은 PC 에는 잠시 다시 안 묻는다
    assert (None, PC) not in gather._slow
    assert "답이 안 온다" in gather.share(PC)


def test_a_shared_repo_still_being_sent_says_so_the_second_time(both, monkeypatch):
    monkeypatch.setattr(gather, "push", lambda *a, **kw: (_ for _ in ()).throw(gather._Late("1초 안에 안 끝났다")))
    put(both.hub, "h.md", "관제소\n")
    for why in (gather.share(PC), gather.share(PC)):
        assert "보내는 중" in why and "답이 안 온다" not in why


def test_the_join_lives_outside_the_unit_that_asked(both, monkeypatch, tmp_path):
    """다리가 다시 뜰 때 함께 죽으면 산 폴더에 `index.lock` 이 남아 자동 커밋과 머지 큐가 선다."""
    fake = tmp_path / "bin" / "systemd-run"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/bash\necho "$@" >> {tmp_path}/scoped\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    theirs = put(both.far, "w.md", "작업자\n")
    assert gather.gathered("edge", PC)["base"] == "" and contains(both.hub, theirs)
    line, = (tmp_path / "scoped").read_text().splitlines()
    assert line.startswith("--user --scope ") and line.endswith(f" -- ./join.sh {theirs} {PC} hub")
    (both.hub / ".git" / "no").touch()
    put(both.far, "w2.md", "작업자\n")
    assert "쓰는 중인 파일이 있다" in gather.gathered("edge", PC)["base"]


# ── 겹친 수 ─────────────────────────────────────────────────────────────────

def test_overlaps_are_counted_once_wherever_the_merge_was_made(both):
    put(both.hub, "h.md", "관제소\n"), put(both.far, "w.md", "작업자\n")
    gather.gathered("edge", PC)                                     # 관제소가 합쳤다
    put(both.hub, "h2.md", "관제소\n"), put(both.far, "w2.md", "작업자\n")
    gather.share(PC)                                                # 작업자가 합쳤다
    assert gather.overlaps() == {PC: (2, 1)}
    gather.gathered("edge", PC)
    gather.gathered("edge", PC)
    assert gather.overlaps() == {PC: (4, 2)}
    rows = [json.loads(x) for x in (both.root / "claude-merge.jsonl").read_text().splitlines()]
    assert rows[0]["names"] == {"memory/a b.md": "hub", "CLAUDE.md": PC} and rows[1]["names"] == {"memory/a b.md": "here", "CLAUDE.md": "hub"}
    assert {k: rows[0][k] for k in ("pc", "both", "clash")} == {"pc": PC, "both": 2, "clash": 1}     # 센 것은 기억이고 이름은 다 남는다


def test_two_links_that_join_in_turn_count_each_merge_once_and_as_their_own(both, monkeypatch):
    """다리는 PC 마다 따로 돌고 합치는 명령의 잠금에서 만난다. 뒤에 든 것이 앞의 합치기를 제 것으로 또 세지 않는다."""
    put(both.hub, "h.md", "관제소\n")
    for pc in ("w1", "w2"):
        sha = git(both.hub, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "HEAD~1^{tree}", "-p", "HEAD~1",
                  "-m", f"auto-sync(start) {pc}").stdout.strip()
        git(both.hub, "update-ref", f"refs/pc/{pc}/heads/main", sha)
    monkeypatch.setattr(gather, "pull", lambda *a, **kw: {})
    real, first = gather._join, []

    def turn(repo, cmd, sha, there, here, sec):
        if there == "w1" and not first:
            first.append(gather.gathered("edge", "w2"))
        return real(repo, cmd, sha, there, here, sec)
    monkeypatch.setattr(gather, "_join", turn)
    gather.gathered("edge", "w1")
    assert len(joined(both.hub)) == 2 and gather.overlaps() == {"w1": (2, 1), "w2": (2, 1)}


def test_the_same_two_commits_joined_on_both_pcs_are_one_overlap(both, monkeypatch):
    put(both.hub, "h.md", "관제소\n"), put(both.far, "w.md", "작업자\n")
    both.told()
    gather.pull("edge", PC)
    gather.share(PC)                                                # 작업자가 합친 것이 오기 전에
    with monkeypatch.context() as m:
        m.setattr(gather, "pull", lambda *a, **kw: {})
        gather.gathered("edge", PC)                                 # 관제소도 같은 둘을 합쳤다
    assert gather.overlaps() == {PC: (2, 1)}
    gather.gathered("edge", PC)
    assert len((both.root / "claude-merge.jsonl").read_text().splitlines()) == 3 and gather.overlaps() == {PC: (4, 2)}


def test_only_the_last_days_are_counted_and_a_broken_line_is_skipped(short_dir, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    assert gather.overlaps() == {}
    now = time.time()
    rows = [{"at": gather._stamp(now - d * 86400), "pc": pc, "of": str(d), "both": 2, "clash": 1, "names": {}}
            for d, pc in ((1, "w1"), (6, "w2"), (6.5, "w1"), (8, "w1"))]
    (short_dir / "claude-merge.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"at"\n[]\n{"at": 1}\n')
    assert gather.overlaps() == {"w1": (4, 2), "w2": (2, 1)}


# ── 머지 큐 ─────────────────────────────────────────────────────────────────

def test_the_join_waits_for_a_running_merge_worker(both, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(both.root))
    theirs = put(both.far, "w.md", "작업자\n")
    held = merge_worker._try_flock(merge_worker.lock_path("edge"))
    got = gather.gathered("edge", PC)
    assert "머지 큐" in got["base"] and got["again"] and not joined(both.hub)
    held.close()
    assert gather.gathered("edge", PC)["base"] == "" and contains(both.hub, theirs)
    assert merge_worker._try_flock(merge_worker.lock_path("edge")), "잡아 본 잠금은 놓는다"


def test_a_worker_joined_while_the_gate_ran_does_not_stop_the_merge_queue(conn, repo, gate, monkeypatch):  # noqa: F811
    """작업자의 커밋과 합친 커밋이 게이트 도중에 기준 브랜치에 섰다. 제목이 모두 `auto-sync` 라 보류도 결정 카드도 없이 그 위에 올라간다."""
    helpers.take_seat(monkeypatch)
    _advance_base(repo)
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    real = merge_worker._run_gate_cmd

    def during(argv, cwd, env, timeout):
        git(repo, "checkout", "-q", "--detach", base)
        theirs = put(repo, "w.md", "작업자\n")
        git(repo, "checkout", "-q", "develop")
        put(repo, "h.md", "관제소\n")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "-m", f"auto-sync(merge) h ← {PC}", theirs)
        return real(argv, cwd, env, timeout)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", during)
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert (repo / "w.md").exists() and (repo / "h.md").exists() and len(gate["trees"]) == 1
    assert not [x for x in _logs(conn, iid) if "[결정 필요]" in x] and any("auto-sync 3건" in x for x in _logs(conn, iid))
