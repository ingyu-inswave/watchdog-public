"""포크 저장소의 머지 직전 따라 받기(이슈 #2420) — `[sync]` 선언, `merge_worker.run_sync`, 커밋 목록 접기.

진짜 git 저장소 셋(원 저장소 · 포크 origin · 포크 체크아웃)과 포크 `bin/upstream-sync` 와 같은 종료코드를 내는 스크립트로 잰다.
그물의 축: ① 따라 받은 base 위에서 게이트하고 base 에 원 저장소 커밋이 들어간다 ② 충돌이면 그 줄만 서고 수리가 뜬다
③ 충돌을 브랜치에서 풀어 오면 건너뛰고 머지되며 정지가 풀린다 ④ 종료코드 1 이어도 충돌이 아니면 보류다
⑤ 시한에 끊긴 머지를 남기지 않는다 ⑥ 선언이 없는 저장소는 아무것도 안 돈다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import commits  # noqa: E402
import config  # noqa: E402
import merge_progress  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, use_repo  # noqa: E402,F401
from test_repos import MINIMAL  # noqa: E402

SYNC_SH = """#!/usr/bin/env bash
set -euo pipefail
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "작업 트리가 깨끗하지 않다" >&2; exit 2; }
git fetch -q origin develop
git fetch -q upstream develop
if ! git merge-base --is-ancestor origin/develop HEAD; then
  git merge -q --ff-only origin/develop || { echo "로컬 develop 과 origin/develop 이 갈라졌다" >&2; exit 1; }
fi
if git merge-base --is-ancestor upstream/develop HEAD; then echo "이미 따라 받았다"; exit 0; fi
if ! git merge --no-ff --no-edit -m "upstream 동기화" upstream/develop >/dev/null 2>&1; then
  echo "충돌" >&2; git merge --abort; exit 1
fi
echo "따라 받았다"
"""


def _commit(r, name, text, msg):
    (r / name).write_text(text)
    _sh(r, "add", name)
    _sh(r, "commit", "-m", msg)
    return _sh(r, "rev-parse", "HEAD")


def _ident(r):
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")


@pytest.fixture
def fork(tmp_path, monkeypatch):
    """원 저장소 `up`, 포크 체크아웃 `fork`(remote origin·upstream, develop + feature). `edge` 행이 포크를 가리킨다."""
    up = tmp_path / "up"
    up.mkdir()
    _sh(up, "init", "-b", "develop")
    _ident(up)
    _commit(up, "a.txt", "base\n", "base")
    origin = tmp_path / "origin.git"
    _sh(tmp_path, "clone", "-q", "--bare", str(up), str(origin))
    r = tmp_path / "fork"
    _sh(tmp_path, "clone", "-q", str(origin), str(r))
    _ident(r)
    _sh(r, "remote", "add", "upstream", str(up))
    script = tmp_path / "sync.sh"
    script.write_text(SYNC_SH)
    script.chmod(0o755)
    _sh(r, "checkout", "-b", "feature")
    _commit(r, "b.txt", "feature\n", "feature work")
    _sh(r, "checkout", "develop")
    use_repo(monkeypatch, r)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "sync",
                        {"cmd": [str(script)], "ref": "upstream/develop", "timeout": 30})
    return r, up, script


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """게이트는 초록 대역(돈 트리의 파일만 적는다), 알림과 수리 발사는 적기만 한다."""
    got = {"gates": [], "notes": [], "repairs": []}
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))

    def gate(spec, branch, base, *_a, **_kw):
        got["gates"].append(_sh(spec["path"], "rev-parse", base))
        return True, "초록"
    monkeypatch.setattr(merge_worker, "run_gate", gate)
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, kind="merge_fail", dedup="", **_kw: got["notes"].append(title))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: got["repairs"].append((row["id"], verdict, detail)))
    return got


def _row(conn, branch="feature", iid=None):
    iid = iid or tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _contains(r, sha, ref="develop"):
    return merge_worker.base_is_merged(str(r), sha, ref)


def _clash(r, up):
    """같은 줄을 포크 develop 과 원 저장소가 달리 고쳤다."""
    _commit(r, "a.txt", "fork\n", "fork change")
    _sh(r, "push", "-q", "origin", "develop")
    return _commit(up, "a.txt", "upstream\n", "upstream change")


# ── 머지 워커 ────────────────────────────────────────────────

def test_sync_runs_before_the_gate(conn, fork, seen):
    r, up, _s = fork
    before = _sh(r, "rev-parse", "develop")
    tip = _commit(up, "u.txt", "up\n", "upstream work")
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert _contains(r, tip) and _contains(r, "feature")
    assert len(seen["gates"]) == 1 and seen["gates"][0] != before
    assert _contains(r, tip, seen["gates"][0]), "게이트가 따라 받은 base 를 봐야 한다"
    assert any("[머지 완료]" in e["text"] and "따라 받았다" in e["text"] for e in tracker.logs(conn, iid))


def test_conflict_halts_only_this_lane_and_launches_repair(conn, fork, seen):
    r, up, _s = fork
    _clash(r, up)
    before = _sh(r, "rev-parse", "develop")
    iid, rid = _row(conn)
    _sh(r, "branch", "feature2", "feature")
    _other, rid2 = _row(conn, "feature2")
    out = merge_worker.drain(repo="edge")
    assert out["merged"] == 0 and out["failed"] == 1 and out["stopped"]
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "failed" and row["detail"].startswith("따라 받기 충돌: ") and "a.txt" in row["detail"]
    assert tracker.merge_req(conn, rid2)["state"] == "approved", "같은 줄의 다른 이슈는 기다린다"
    halted = merge_worker._halt_reason(conn, "edge")
    assert f"큐 {rid} #{iid} feature 따라 받기 충돌 — " in halted and "게이트 red" not in halted
    assert merge_worker._halt_reason(conn, "claude") == ""
    assert any(e["text"].startswith("[머지 실패] feature — 따라 받기 충돌: ") for e in tracker.logs(conn, iid))
    assert [(x[0], x[1]) for x in seen["repairs"]] == [(rid, "sync_conflict")] and seen["gates"] == []
    assert _sh(r, "rev-parse", "develop") == before and _sh(r, "status", "--porcelain") == ""
    card = merge_queue._halt_card("T", "edge", halted)
    assert "원 저장소를 따라 받다" in card and "게이트 red 는" not in card


def test_branch_that_resolved_the_conflict_merges_and_releases(conn, fork, seen):
    r, up, _s = fork
    _commit(up, "x.txt", "x\n", "[#900] 남의 커밋")
    tip = _clash(r, up)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "sync_conflict"
    _sh(r, "checkout", "feature")
    _sh(r, "merge", "--no-edit", "develop")
    subprocess.run(["git", "-C", str(r), "merge", "upstream/develop"], capture_output=True)
    (r / "a.txt").write_text("both\n")
    _sh(r, "add", "a.txt")
    _sh(r, "commit", "-m", "충돌 해결")
    _sh(r, "checkout", "develop")
    _iid, fix = _row(conn, iid=iid)
    out = merge_worker.drain(repo="edge")
    assert out["merged"] == 1 and out.get("released") == ["edge"], out
    assert tracker.merge_req(conn, fix)["state"] == "merged"
    assert _contains(r, tip) and (r / "a.txt").read_text() == "both\n"
    assert merge_worker._halt_reason(conn, "edge") == "" and len(seen["gates"]) == 1
    assert {c["subject"] for c in tracker.commits_for(conn, iid)} == \
        {"feature work", "Merge branch 'develop' into feature", "충돌 해결"}, "원 저장소 커밋은 이 이슈 것이 아니다"
    assert merge_worker.run_sync(config.merge_repo("edge"), "feature")[0] == "ok", "다음 머지부터는 이미 최신이다"


def test_diverged_base_is_a_hold_not_a_conflict(conn, fork, seen, tmp_path):
    """종료코드 1 은 「갈라졌다」에도 온다 — 풀 충돌이 없으니 줄을 세우지도 수리를 띄우지도 않는다."""
    r, _up, _s = fork
    other = tmp_path / "other"
    _sh(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    _ident(other)
    _commit(other, "o.txt", "o\n", "elsewhere")
    _sh(other, "push", "-q", "origin", "develop")
    _commit(r, "l.txt", "l\n", "local only")
    iid, rid = _row(conn)
    for k in (1, 2):
        assert merge_worker.process(rid)[2] == "held"
        assert tracker.merge_req(conn, rid)["detail"].startswith(f"보류({k}/3): ")
        assert "갈라졌다" in tracker.merge_req(conn, rid)["detail"]
    assert seen["notes"] == ["머지 보류"], "같은 사유는 다시 알리지 않는다"
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "contention" and summary.startswith("경합: 따라 받기가 3회 연속 보류됐다")
    assert merge_progress._fail_kind({"detail": summary}, None) == merge_progress.FAIL_KIND_HOLD
    assert any("원 저장소 따라 받기 3회 연속 보류" in e["text"] for e in tracker.logs(conn, iid))
    assert tracker.merge_req(conn, rid)["state"] == "failed"
    assert seen["repairs"] == [] and seen["gates"] == [] and merge_worker._halt_reason(conn, "edge") == ""


@pytest.mark.parametrize("body,why", [("echo '네트워크 없음' >&2; exit 128", "네트워크 없음"), (None, "FileNotFoundError")])
def test_other_failures_hold(conn, fork, seen, body, why):
    r, up, script = fork
    _clash(r, up)
    _sh(r, "fetch", "-q", "upstream")                       # 충돌이 실제로 있어도 명령이 1 이 아니면 충돌로 읽지 않는다
    script.write_text(f"#!/usr/bin/env bash\n{body}\n") if body else script.unlink()
    kind, summary = merge_worker.run_sync(config.merge_repo("edge"), "feature")
    assert kind == "hold" and summary.startswith("보류: ") and why in summary


def test_timeout_aborts_the_half_done_merge(fork, seen, monkeypatch):
    r, up, script = fork
    _clash(r, up)
    script.write_text("#!/usr/bin/env bash\ngit fetch -q upstream\ngit merge upstream/develop\nsleep 60\n")
    monkeypatch.setitem(config.MERGE_REPOS["edge"]["sync"], "timeout", 3)
    kind, summary = merge_worker.run_sync(config.merge_repo("edge"), "feature")
    assert kind == "hold" and "시간 초과(3초)" in summary
    assert _sh(r, "status", "--porcelain") == "" and not (r / ".git" / "MERGE_HEAD").exists()


def test_foreign_unfinished_merge_is_left_alone(fork, seen):
    r, up, _s = fork
    (r / ".git" / "MERGE_HEAD").write_text(_sh(r, "rev-parse", "feature") + "\n")
    kind, summary = merge_worker.run_sync(config.merge_repo("edge"), "feature")
    assert kind == "hold" and "MERGE_HEAD" in summary and (r / ".git" / "MERGE_HEAD").exists()


def test_repo_without_sync_never_runs_it(conn, fork, seen, monkeypatch):
    r, up, _s = fork
    tip = _commit(up, "u.txt", "up\n", "upstream work")
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "sync")
    monkeypatch.setattr(merge_worker, "run_sync", lambda *a, **k: pytest.fail("선언 없는 저장소다"))
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert merge_worker._git(str(r), "cat-file", "-e", tip)[0] != 0


def test_sync_conflict_repair_prompt_and_tables(conn, fork):
    _iid, rid = _row(conn)
    text = merge_worker.repair_prompt(tracker.merge_req(conn, rid), "sync_conflict", "따라 받기 충돌: a.txt")
    assert "git merge develop" in text and "git fetch upstream develop" in text and "git merge upstream/develop" in text
    assert "저절로 풀린다" in text and "게이트가 red" not in text
    for verdict in merge_worker.HALT_VERDICTS:
        assert merge_worker._COORD_FINAL[verdict] == "merge_fail" and verdict in merge_worker._REPAIR_TITLE
    assert merge_worker._TITLE_VERDICT["따라 받기 충돌"] == "sync_conflict"


def test_lease_includes_sync_timeout(fork, monkeypatch):
    with_sync = merge_worker.merge_local_lease_sec("edge")
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "sync")
    assert with_sync == merge_worker.merge_local_lease_sec("edge") + 30


# ── 선언 ─────────────────────────────────────────────────────

ER = {"local_path": "/x", "manifest_ok": 1}
REPO = {"enabled": 1, "base": "develop", "github": "o/f", "label": "F"}


def test_manifest_sync_into_spec():
    text = MINIMAL + '[sync]\ncmd = ["bin/upstream-sync", "--no-push"]\nref = "upstream/develop"\n'
    spec, err = repos.spec_of(REPO, dict(ER, manifest_text=text), {})
    assert err == "" and spec["sync"] == {"cmd": ["bin/upstream-sync", "--no-push"], "ref": "upstream/develop",
                                          "timeout": repos.SYNC_TIMEOUT_DEFAULT}
    spec, err = repos.spec_of(REPO, dict(ER, manifest_text=MINIMAL), {})
    assert err == "" and "sync" not in spec


@pytest.mark.parametrize("body,where", [
    ('ref = "upstream/develop"\n', "sync.cmd"),
    ('cmd = ["c"]\n', "sync.ref"),
    ('cmd = []\nref = "upstream/develop"\n', "sync.cmd"),
    ('cmd = ["c"]\nref = "develop"\n', "sync.ref"),
    ('cmd = ["c"]\nref = "--upload-pack=x/y"\n', "sync.ref"),
    ('cmd = ["c"]\nref = "upstream/develop"\ntimeout = 0\n', "sync.timeout"),
    ('cmd = ["c"]\nref = "upstream/develop"\nfoo = 1\n', "schema 밖 키: sync.foo"),
])
def test_manifest_sync_rejects_bad_shapes(body, where):
    m, err = repos.validate_manifest(MINIMAL + "[sync]\n" + body, base="develop")
    assert m is None and where in err, err


# ── 이슈 커밋 목록 ───────────────────────────────────────────

def test_discover_folds_the_same_commit_across_repos(fork, monkeypatch):
    """포크가 이름 순으로 앞이어도 원 저장소 줄이 남고, 포크에만 있는 커밋은 포크 줄로 선다."""
    r, up, _s = fork
    shared = _commit(up, "u.txt", "up\n", "[#77] 원 저장소 작업")
    _sh(r, "pull", "-q", "--no-rebase", "upstream", "develop")
    own = _commit(r, "f.txt", "f\n", "[#77] 포크 작업")
    fork_spec = dict(config.MERGE_REPOS["edge"])
    monkeypatch.setitem(config.MERGE_REPOS, "a-fork", fork_spec)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(up))
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "sync")
    rows, _note = commits.discover(77)
    assert sorted((x["sha"], x["repo"]) for x in rows) == sorted([(shared, "edge"), (own, "a-fork")])
