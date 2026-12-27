"""저장소 놓기의 몸통과 상태 파일(`repolay`, 이슈 #20676 판 7). 창구와 git 은 진짜이고 부탁은 몸통을 바로 부른다."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

import config
import errand
import gather
import repolay
import tracker
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처

ROW = {"name": PC, "ssh": "me@w1", "jobs": "session", "leaving": ""}


@pytest.fixture
def empty(lab, monkeypatch):  # noqa: F811
    """작업자에 저장소가 없다."""
    commit(lab.hub, "둘")
    git(lab.far, "worktree", "prune")
    shutil.rmtree(lab.far)
    hub = config._registry_rows

    def call(pc, name, args, **kw):
        there = [({**r, "home": ""}, {"local_path": str(lab.far)}) for r, _at in hub()]
        with monkeypatch.context() as m:
            m.setattr(config, "_registry_rows", lambda: there)
            state, got = errand._outcome(errand.TABLE[name], errand.TABLE[name].check(args))
        if state != "done":
            raise errand.Refused(got["code"], got["reason"])
        return got
    monkeypatch.setattr(errand, "call", call)
    return lab


@pytest.mark.parametrize("line, want", [
    ("Counting objects:  62% (5/8)", {"phase": "count"}),
    ("Writing objects:  62% (620/1000), 1.60 GiB | 3.00 MiB/s", {"phase": "write", "pct": 62, "sent": "1.60GB"}),
    ("Writing objects: 100% (3/3), 210 bytes | 210.00 KiB/s, done.", {"phase": "write", "pct": 100, "sent": "210B"}),
    ("remote: Resolving deltas:  10% (1/10)", {"phase": "unpack", "pct": 100}),
    ("! [remote rejected] main (안 받는다)", None), ("Total 3 (delta 0), reused 0", None)])
def test_what_git_says_becomes_progress(line, want):
    assert repolay.progress(line) == want


def test_a_run_leaves_its_steps_and_end(empty):
    heard, seen = [], []
    got = repolay.run(ROW, "edge", lambda step, **facts: (heard.append(step), seen.append(repolay.look(PC, "edge")["state"])))
    assert got["made"] and empty.ref("refs/heads/main", empty.far) == empty.ref("refs/heads/main")
    assert heard[:2] == ["make", "send"] and set(seen) == {"run"}
    end = repolay.look(PC, "edge", "me@w1")
    assert (end["state"], end["step"], end["path"]) == ("done", "trust", str(empty.far))
    assert repolay.look(PC, "edge", "me@other") is None and not repolay.running(PC, "edge")


def test_a_folder_that_is_not_a_repo_is_left_alone(empty):
    empty.far.mkdir()
    (empty.far / "내것").write_text("x")
    with pytest.raises(repolay.Stuck):
        repolay.run(ROW, "edge")
    end = repolay.look(PC, "edge")
    assert end["state"] == "failed" and "저장소가 아닌 것이 있다" in end["why"] and os.listdir(empty.far) == ["내것"]


def test_stopping_and_dying_can_be_continued(empty, monkeypatch):
    def halt(step, **facts):
        if step == "send":
            assert repolay.stop(PC, "edge")
    with pytest.raises(repolay.Stuck) as e:
        repolay.run(ROW, "edge", halt)
    assert e.value.how == "stopped" and repolay.look(PC, "edge")["state"] == "stopped" and not repolay.stop(PC, "edge")
    code = ("import sys, os; sys.path.insert(0, %r); import repolay\n"
            "held = repolay._hold('w1', 'edge'); repolay._fresh({'name': 'w1', 'ssh': 'me@w1'}, 'edge')\n"
            "repolay._write('w1', 'edge', {**repolay._read('w1', 'edge'), 'step': 'send'}); print('go', flush=True); sys.stdin.read()" % config.WD_DIR)
    p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "go\n"
        assert repolay.look(PC, "edge")["state"] == "run"
        monkeypatch.setattr(repolay, "_spawn", lambda pc, key: pytest.fail("도는 것에 붙어야 한다"))
        assert repolay.begin(ROW, "edge") == ""
        monkeypatch.setattr(repolay, "HOLD_SEC", 0)
        with pytest.raises(repolay.Stuck) as e:
            repolay.run(ROW, "edge")
        assert e.value.how == "busy" and repolay.look(PC, "edge")["state"] == "run"
    finally:
        p.kill()
        p.wait()
    assert repolay.look(PC, "edge")["state"] == "lost"
    assert repolay.run(ROW, "edge")["made"] is False and repolay.look(PC, "edge")["state"] == "done"
    assert empty.ref("refs/heads/main", empty.far) == empty.ref("refs/heads/main")


def test_the_unit_that_never_came_is_told(empty, monkeypatch):
    monkeypatch.setattr(repolay, "_spawn", lambda pc, key: "")
    assert repolay.begin(ROW, "edge") == "" and repolay.look(PC, "edge")["state"] == "run"
    monkeypatch.setattr(repolay, "START_SEC", -1)
    assert repolay.look(PC, "edge")["state"] == "lost"
    monkeypatch.setattr(repolay, "_spawn", lambda pc, key: "유닛을 못 띄웠다")
    assert repolay.begin(ROW, "edge") and repolay.look(PC, "edge")["why"] == "유닛을 못 띄웠다"


def test_two_pairs_with_one_file_name_do_not_mix(empty):
    repolay._fresh({"name": "a-b", "ssh": "x"}, "c")
    assert repolay.look("a-b", "c") and repolay.look("a", "b-c") is None


def test_a_push_that_loses_says_why(empty, monkeypatch):
    monkeypatch.setattr(gather, "lead", lambda *a, **kw: pytest.fail("못 보냈으면 안 맞춘다"))
    real = repolay._watch

    def cut(p, tell, stop):
        p.kill()
        return real(p, tell, stop) + "\nfatal: 끊겼다"
    monkeypatch.setattr(repolay, "_watch", cut)
    with pytest.raises(repolay.Stuck) as e:
        repolay.run(ROW, "edge")
    assert e.value.how == "send" and "끊겼다" in e.value.why


@pytest.mark.parametrize("row, want", [({"ssh": "local"}, "놓을 것이 없다"), ({"jobs": "run"}, "세션을 돌리는 PC 가 아니다"), ({"leaving": "{}"}, "정리하는 중")])
def test_a_pc_that_takes_no_repo(empty, row, want):
    assert want in repolay.begin({**ROW, **row}, "edge") and repolay.look(PC, "edge") is None


def test_a_broken_record_is_no_record(empty):
    os.makedirs(os.path.dirname(repolay._file(PC, "edge")))
    for text in ("", "[]", json.dumps({"pc": PC, "repo": "edge", "at": "x", "tick": 1, "state": "run", "step": "send"})):
        with open(repolay._file(PC, "edge"), "w") as f:
            f.write(text)
        assert repolay.look(PC, "edge") is None


def test_a_refusal_line_of_the_push_is_kept(empty, monkeypatch):
    monkeypatch.setattr(gather, "lead", lambda *a, **kw: pytest.fail("못 보냈으면 안 맞춘다"))
    real = repolay._watch

    def refused(p, tell, stop):
        p.kill()
        return real(p, tell, stop) + "\n! [remote rejected] main -> main (안 받는다)\nerror: failed to push some refs"
    monkeypatch.setattr(repolay, "_watch", refused)
    with pytest.raises(repolay.Stuck) as e:
        repolay.run(ROW, "edge")
    assert "remote rejected" in e.value.why


@pytest.mark.parametrize("trust, want", [(True, "거기서도 뜬다"), (False, "폴더 신뢰를 고른다"), (None, "아직 모른다")])
def test_the_end_is_told_as_far_as_it_is_known(empty, monkeypatch, trust, want):
    import pcready
    import pcs
    told = []
    monkeypatch.setattr(tracker, "connect_ro", lambda: sqlite3.connect(":memory:"))
    monkeypatch.setattr(pcs, "get", lambda conn, pc: ROW)
    monkeypatch.setattr(repolay, "_label", lambda conn, key: key)
    monkeypatch.setattr(repolay, "run", lambda row, key: {"path": "/srv/edge"})
    monkeypatch.setattr(repolay, "_seen", lambda pc, path: True)
    monkeypatch.setattr(repolay, "trusted", lambda pc, path: trust)
    monkeypatch.setattr(pcready, "refresh", lambda pc: None)
    monkeypatch.setattr(repolay, "_tell_end", lambda pc, key, title, body: told.append(title + " " + body))
    assert repolay._go("edge", PC) == 0 and want in told[0]


def test_an_unforeseen_end_is_told_too(empty, monkeypatch):
    import pcs
    told = []
    monkeypatch.setattr(tracker, "connect_ro", lambda: sqlite3.connect(":memory:"))
    monkeypatch.setattr(pcs, "get", lambda conn, pc: ROW)
    monkeypatch.setattr(repolay, "_label", lambda conn, key: key)
    monkeypatch.setattr(repolay, "run", lambda row, key: {}["x"])
    monkeypatch.setattr(repolay, "_tell_end", lambda pc, key, title, body: told.append(title))
    with pytest.raises(KeyError):
        repolay._go("edge", PC)
    assert "못 놓았다" in told[0]
