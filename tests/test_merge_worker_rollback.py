"""머지 뒤 배포가 되돌려졌을 때 머지 워커가 하는 일(이슈 #20121 설계서 7절).

그물의 축: ① 관제소 배포의 종료코드 5 만 「되돌림」이고, 다른 종료코드와 다른 저장소의 5 는 여느 배포 실패다 ② 수리 이슈를 여닫다 실패해도
머지 보고와 push 가 그대로이고 큐가 안 선다 ③ 지난 배포가 수리 칸을 비운다 — 안 비우면 풀린 고장의 세션이 다음 `main-check` 에 뜬다
④ 다음 행을 집을 때 이 저장소의 긴 배포 시한을 남긴다.

배포와 push 는 가짜이고 관제소 명령도 부르지 않는다. 종료코드 5 와 마지막 줄의 글은 `test_deploy_rollback.py` 가 지킨다.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import codestage_facts  # noqa: E402
import config  # noqa: E402
import mainfix  # noqa: E402
import merge_worker  # noqa: E402
import retract  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn  # noqa: E402,F401 — fixture·헬퍼 재사용

KEY = mainfix.REPO_KEY
TITLE = "배포한 콘솔이 안 떠서 되돌렸다"
LAST = "되돌림: /infra — 직전 배포로 돌려놓았다"
BACK = (5, f"갱신: a.py\n실패: /infra 가 000 — https://x/infra (60회·90초 안에서 시도)\n되돌리기: /infra — 직전 배포를 제자리에 놓는다\n{LAST}")


class Pass:
    """가짜 배포로 도는 패스 하나. `deploy` 는 차례로 쓸 (종료코드, 출력)이고 `steps` 는 일어난 차례다."""

    def __init__(self, conn, repo):                            # noqa: F811
        self.conn, self.repo = conn, repo
        self.deploy, self.steps, self.notes, self.cli = [(0, "배포 완료")], [], [], []

    def commit(self):
        _sh(self.repo, "commit", "-q", "--allow-empty", "-m", "c")
        return _sh(self.repo, "rev-parse", "HEAD")

    def add(self, branch="b", iid=None, key=KEY):
        iid = iid or tracker.create(self.conn, f"이슈 {branch}", size="M")
        rid = tracker.merge_req_create(self.conn, iid, branch, "초록", repo=key)
        tracker.merge_req_mark(self.conn, rid, "approved", "")
        return iid

    def logs(self, iid, head):
        return [r["text"] for r in tracker.logs(self.conn, iid) if r["text"].startswith(head)]


@pytest.fixture
def world(conn, monkeypatch, tmp_path):                        # noqa: F811
    repo = tmp_path / "wd"
    repo.mkdir()
    _sh(repo, "init", "-q", "-b", "main")
    _sh(repo, "config", "user.email", "t@t")
    _sh(repo, "config", "user.name", "t")
    w = Pass(conn, repo)
    w.commit()
    for key in (KEY, "claude"):
        monkeypatch.setitem(config.MERGE_REPOS, key, {
            "label": key, "path": str(repo), "base": "main", "gate": ["x"], "gate_cwd": "", "gate_marks": (), "slots": False,
            "push": {"how": "direct", "window": False, "after_merge": True}, "deploy": {"cmd": ["bin/d"], "cwd": "", "timeout": 600}})

    def process(rid, **_kw):
        w.sha = w.commit()
        tracker.merge_req_mark(tracker.connect(), rid, "merged", w.sha[:9])
        return True, "머지", "ok"

    def deploy(_spec):
        w.steps.append("deploy")
        return w.deploy.pop(0)

    def run(argv):
        name = os.path.basename(argv[0])
        w.cli.append((name, *argv[1:]))
        w.steps.append(name)
        # 배포 락을 쥔 채 콘솔을 부르면 그동안 다른 저장소의 워커가 다 비켜선다
        assert not merge_worker.deploy_running()
        out = ""
        if name == "issue-new":
            out = f"#{tracker.create(w.conn, argv[1], body=argv[argv.index('--body') + 1], size='S')} http://x\n"
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
    monkeypatch.setattr(merge_worker, "process", process)
    monkeypatch.setattr(merge_worker, "run_deploy", deploy)
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: w.steps.append("push") or (0, "ok"))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, t, m, kind="merge_fail", **_kw: w.notes.append((kind, t, m, row["issue_id"])))
    monkeypatch.setattr(mainfix, "_run", run)
    return w


def _slot():
    return mainfix.slot(mainfix.load(mainfix.DEFAULT_STATE), "deploy")


# ── 되돌렸다 ──────────────────────────────────────────────────────────

def test_rolled_back_deploy_is_told_on_every_issue_and_opens_one_repair(world, conn):              # noqa: F811
    ids = [world.add("b1"), world.add("b2")]
    world.deploy = [BACK]
    out = merge_worker.drain(repo=KEY)
    for iid in ids:
        assert world.logs(iid, "[배포") == [f"[배포 되돌림] {KEY} — rc=5 · {LAST}"]
    (kind, title, text, who), = world.notes
    assert (kind, title, who) == ("blocked", "배포 되돌림", ids[-1])
    assert all(f"#{i}" in text for i in ids) and text.endswith(LAST) and len(text) <= merge_worker.NOTIFY_BODY_MAX
    assert "직접: bin/deploy-console" not in text, "사람이 손으로 배포할 일이 아니다"
    assert "수리 이슈를 연다" in text, "알림이 먼저라 아직 열린 이슈가 없다"
    new, = [c for c in world.cli if c[0] == "issue-new"]
    body = new[new.index("--body") + 1]
    assert new[1] == TITLE
    shas = [r["detail"] for i in ids for r in tracker.merge_reqs_for(conn, i)]
    assert len(shas) == 2 and all(s in body for s in shas) and all(f"#{i}" in body for i in ids)
    assert "실패: /infra 가 000" in body and LAST in body and world.sha[:12] in body and mainfix.revert_note() in body
    fix = out["deploy"][KEY]["fix"]
    assert fix["did"] == "new" and ("issue-launch", str(fix["issue"])) in world.cli
    assert _slot()["sha"] == world.sha and len(_slot()["sha"]) == 40
    assert (out["merged"], out["failed"], out["stopped"]) == (2, 0, False) and merge_worker._halt_reason(conn, KEY) == ""
    assert world.steps[:2] == ["deploy", "push"], "수리 이슈를 여는 동안 push 가 기다리지 않는다"


def test_issue_is_blamed_only_when_the_pass_has_one(world):
    only = world.add("b1")
    world.deploy = [BACK, BACK]
    merge_worker.drain(repo=KEY)
    assert [c[1] for c in world.cli if c[0] == "issue-log"] == [str(only)]
    os.remove(mainfix.DEFAULT_STATE)
    world.cli.clear()
    world.add("b2")
    world.add("b3")
    merge_worker.drain(repo=KEY)
    assert [c[0] for c in world.cli] == ["issue-new", "issue-launch"]


def test_body_names_the_deploy_that_is_up(world, monkeypatch, tmp_path):
    """앞 배포들이 복사 전에 멈췄으면 까닭이 이 패스의 머지가 아닐 수 있다 — 떠 있는 커밋부터가 후보다."""
    d = tmp_path / "deploy"
    d.mkdir()
    up = _sh(world.repo, "rev-parse", "HEAD")
    (d / "DEPLOYED_FROM").write_text(json.dumps({"sha": up, "at": "2026-12-09T04:13:37+09:00", "dirty": False}))
    monkeypatch.setattr(config, "DEPLOY_DIR", str(d))
    world.add()
    world.deploy = [BACK]
    merge_worker.drain(repo=KEY)
    body = next(c[c.index("--body") + 1] for c in world.cli if c[0] == "issue-new")
    assert f"{up[:12]}..{world.sha[:12]}" in body and str(d) not in body


def test_next_rollback_keeps_the_open_repair(world):
    world.deploy = [BACK, BACK]
    world.add("b1")
    first = merge_worker.drain(repo=KEY)["deploy"][KEY]["fix"]["issue"]
    world.cli.clear()
    second = world.add("b2")
    assert merge_worker.drain(repo=KEY)["deploy"][KEY]["fix"] == {"issue": first, "did": "kept"}
    assert world.cli == [] and world.logs(second, "[배포 되돌림]") and len(world.notes) == 2


@pytest.mark.parametrize("deploy,name", [(BACK, "open_fix"), ((0, "배포 완료"), "settle")])
def test_broken_repair_bookkeeping_leaves_the_report_and_the_push(world, conn, monkeypatch, deploy, name):  # noqa: F811
    iid = world.add()
    world.deploy = [deploy]

    def boom(*_a, **_kw):
        raise RuntimeError("기록 파일이 잠겼다")
    monkeypatch.setattr(mainfix, name, boom)
    out = merge_worker.drain(repo=KEY)
    assert (out["merged"], out["failed"], out["stopped"], out["push"][KEY]["rc"]) == (1, 0, False, 0)
    assert "error" not in out and "deploy_error" not in out and "기록 파일이 잠겼다" in out["deploy_fix_error"]
    assert merge_worker._halt_reason(conn, KEY) == "" and len(world.logs(iid, "[배포")) == 1
    # 되돌렸는데 수리가 안 열렸으면 사람을 따로 부른다. 지난 배포의 칸을 못 비운 것은 다음 배포가 한다.
    late = [n for n in world.notes if n[1] != "배포 되돌림"]
    if name == "settle":
        assert late == []
    else:
        (kind, title, text, who), = late
        assert (kind, title, who) == ("blocked", "배포 수리 이슈 실패", iid) and "기록 파일이 잠겼다" in text
        assert title in retract._AFTER_MERGE_LABELS, "머지된 요청이라 안 넣으면 곧바로 해소로 읽혀 거둬진다"


# ── 되돌린 것이 아니다 ────────────────────────────────────────────────

@pytest.mark.parametrize("key,rc,text", [
    (KEY, 1, "실패: 유닛이 저장소와 다르다"), (KEY, 1, "실패: 직전 배포로 되돌렸는데도 /infra 가 000"), (KEY, 124, "시간 초과(600초) — bin/d"),
    ("claude", 5, LAST)])
def test_other_failures_are_told_as_before(world, key, rc, text):
    iid = world.add(key=key)
    world.deploy = [(rc, text)]
    out = merge_worker.drain(repo=key)
    assert world.logs(iid, "[배포") == [f"[배포 실패] {key} — rc={rc} · {text}"]
    assert world.notes == [("blocked", "배포 실패", f"{key} 머지 1건(#{iid})은 됐지만 상주 사본 반영이 rc={rc} 로 실패했다 — 큐는 안 세웠다. "
                            f"직접: bin/deploy-console · {text}", iid)]
    assert world.cli == [] and not os.path.exists(mainfix.DEFAULT_STATE)
    assert out["deploy"][key] == {"rc": rc, "tail": text}


# ── 지난 배포가 칸을 비운다 ───────────────────────────────────────────

@pytest.mark.parametrize("text", ["배포 완료 — 모듈 3개", "변경 없음 — 복사·재시작 생략"])
def test_good_deploy_settles_the_repair(world, text):
    """「변경 없음」도 지난 배포다 — 되돌린 자리에는 미완 표식이 있어, 그 뒤 누가 끝까지 지나야 그 길로 끝난다."""
    world.deploy = [BACK, (0, text)]
    world.add("b1")
    n = merge_worker.drain(repo=KEY)["deploy"][KEY]["fix"]["issue"]
    world.cli.clear()
    iid = world.add("b2")
    out = merge_worker.drain(repo=KEY)
    assert out["deploy"][KEY]["fix"] == {"issue": n, "did": "settled"}
    (name, who, line), = world.cli
    assert (name, who) == ("issue-log", str(n)) and world.sha[:12] in line
    assert not line.startswith(codestage_facts.DEPLOY_LINES), "이 줄은 그 이슈의 머지가 배포됐다는 말이 아니다"
    assert _slot() == {} and "deploy" not in mainfix.load(mainfix.DEFAULT_STATE)["seen"]
    assert world.logs(iid, "[배포") == [f"[배포] {KEY} — rc=0 · {text}"]


def test_good_deploy_drops_a_launch_that_never_happened(world, monkeypatch):
    world.deploy = [BACK, (0, "배포 완료")]
    world.add("b1")
    run = mainfix._run

    def killed(argv):
        if argv[0].endswith("issue-launch"):
            raise KeyboardInterrupt
        return run(argv)
    monkeypatch.setattr(mainfix, "_run", killed)
    with pytest.raises(KeyboardInterrupt):
        merge_worker.drain(repo=KEY)
    assert _slot()["todo"] == "launch"
    monkeypatch.setattr(mainfix, "_run", run)
    world.add("b2")
    merge_worker.drain(repo=KEY)
    assert mainfix.resume("deploy", state_path=mainfix.DEFAULT_STATE) is None
    assert not [c for c in world.cli if c[0] == "issue-launch"]


@pytest.mark.parametrize("key,deploy", [(KEY, (1, "실패: 유닛이 저장소와 다르다")), ("claude", (0, "배포 완료"))])
def test_what_is_not_a_good_console_deploy_leaves_the_repair(world, key, deploy):
    world.deploy = [BACK, deploy]
    world.add("b1")
    merge_worker.drain(repo=KEY)
    kept = _slot()
    world.cli.clear()
    world.add("b2", key=key)
    assert "fix" not in merge_worker.drain(repo=key)["deploy"][key]
    assert _slot() == kept and world.cli == []


def test_deploy_that_never_ran_leaves_the_repair(world, monkeypatch):
    world.deploy = [BACK]
    world.add("b1")
    merge_worker.drain(repo=KEY)
    kept = _slot()
    world.add("b2")
    monkeypatch.setattr(merge_worker, "_wait_deploy_lock", lambda *_a: None)
    assert merge_worker.drain(repo=KEY)["deploy"][KEY]["rc"] == 1 and _slot() == kept


def test_good_deploy_without_a_repair_writes_nothing(world):
    world.add()
    assert "fix" not in merge_worker.drain(repo=KEY)["deploy"][KEY]
    assert world.cli == [] and not os.path.exists(mainfix.DEFAULT_STATE)


# ── 패스의 시간 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("timeout,left", [(600, 900), (300, 300), (None, 300)])
def test_pass_keeps_room_for_a_long_deploy(world, monkeypatch, timeout, left):
    """배포 시한이 기본(300초)보다 긴 저장소는 여유 위에 그 시한을 더 남긴다 — 모자라면 유닛 상한이 되돌리는 도중에 끊는다. 그 밖의 셈은 그대로다."""
    spec = config.MERGE_REPOS[KEY]
    monkeypatch.setitem(spec, "deploy", {"cmd": ["bin/d"], "cwd": "", **({"timeout": timeout} if timeout else {})})
    room = merge_worker.DRAIN_WALL_SEC - merge_worker.repo_request_wall(KEY) - left
    now = [0.0]
    real = merge_worker.process

    def process(rid, **kw):
        now[0] += took
        return real(rid, **kw)
    monkeypatch.setattr(merge_worker, "process", process)
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])
    world.deploy = [(0, "배포 완료")] * 2
    for took, merged in ((room, 2), (room + 1, 1)):
        now[0] = 0.0
        world.add(f"a{merged}")
        world.add(f"b{merged}")
        out = merge_worker.drain(limit=2, repo=KEY)
        assert (out["merged"], "deferred" in out) == (merged, merged == 1), out


def test_repos_without_a_long_deploy_keep_the_old_reserve():
    assert [merge_worker.pass_end_reserve(k) for k in ("edge", "claude", "nope")] == [merge_worker.DRAIN_WALL_MARGIN_SEC] * 3 == [300] * 3
