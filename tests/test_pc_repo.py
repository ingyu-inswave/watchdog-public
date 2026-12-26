"""`bin/pc repo` — 저장소가 없는 작업자 PC 에 명령 하나로 놓는다(이슈 #20676 판 5). 창구와 git 은 진짜이고 부탁은 몸통을 바로 부른다."""
import importlib.machinery
import importlib.util
import os
import shutil

import pytest

import config
import consolecopy
import errand
import gather
from test_farside import commit, git
from test_gather import PC, WD, lab  # noqa: F401 — 픽스처

ORIGIN = "https://me" + ":" + "비밀" + "@example.com/o/edge.git"        # 이어 적은 자격은 커밋 훅이 가린다


@pytest.fixture
def pc(lab, monkeypatch):  # noqa: F811
    """작업자에 저장소가 없는 관제소의 `bin/pc`. `pc.did` 는 간 부탁, `pc.board` 는 콘솔의 PC 목록이다."""
    loader = importlib.machinery.SourceFileLoader("pc_cli_repo", os.path.join(WD, "bin", "pc"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("pc_cli_repo", loader))
    loader.exec_module(mod)
    mod.board = [{"name": PC, "ssh": "me@w1", "jobs": "session"}, {"name": "hub1", "ssh": "local", "jobs": "session"},
                 {"name": "runner", "ssh": "me@r", "jobs": "run"}]
    mod.did, mod.fail = [], None
    monkeypatch.setattr(mod, "_board", lambda src, root="": (mod.board, "", 0))
    monkeypatch.setattr(mod.config, "cli_token", lambda: ("t", "http://127.0.0.1:1"))
    lead, mod.sec = gather.lead, []
    monkeypatch.setattr(gather, "lead", lambda key, pc, sec: mod.sec.append(sec) or lead(key, pc, sec=sec))
    git(lab.hub, "remote", "add", "origin", ORIGIN)
    commit(lab.hub, "둘")
    git(lab.far, "worktree", "prune")
    shutil.rmtree(lab.far)
    hub = config._registry_rows

    def call(pc, name, args, **kw):
        mod.did.append((name, args))
        if mod.fail:
            raise mod.fail
        there = [({**r, "home": ""}, {"local_path": str(lab.far)}) for r, _at in hub()]
        with monkeypatch.context() as m:
            m.setattr(config, "_registry_rows", lambda: there)
            state, got = errand._outcome(errand.TABLE[name], errand.TABLE[name].check(args))
        if state != "done":
            raise errand.Refused(got["code"], got["reason"])
        return got
    monkeypatch.setattr(errand, "call", call)
    return mod


def test_one_command_lays_the_repo_and_the_next_one_only_follows(pc, lab, capsys):  # noqa: F811
    assert pc.main(["pc", "repo", "edge", PC]) == 0
    said = capsys.readouterr().out
    assert lab.ref("refs/heads/main", lab.far) == lab.ref("refs/heads/main") and git(lab.far, "status", "--porcelain").stdout == ""
    assert (lab.far / "a").read_text() == "둘" and pc.sec == [gather.FETCH_SEC] and gather.ONE_SEC < gather.FETCH_SEC
    assert git(lab.far, "remote", "get-url", "origin").stdout.strip() == consolecopy.clean_url(ORIGIN) and "비밀" not in str(pc.did) + said
    assert "만들었다" in said and f"ssh -t me@w1 'cd {lab.far} && claude'" in said
    new = commit(lab.hub, "셋")
    assert pc.main(["pc", "repo", "edge", PC]) == 0
    assert "이미 있다" in capsys.readouterr().out and lab.ref("refs/heads/main", lab.far) == new


def test_what_stands_in_the_way_is_told_and_not_touched(pc, lab, capsys):  # noqa: F811
    lab.far.mkdir()
    (lab.far / "내것").write_text("x")
    assert pc.main(["pc", "repo", "edge", PC]) == 1
    assert "저장소가 아닌 것이 있다" in capsys.readouterr().err and os.listdir(lab.far) == ["내것"]


@pytest.mark.parametrize("key, name, want", [("edge", "nope", "그런 PC 가 없다"), ("edge", "hub1", "관제소 PC 다"), ("edge", "runner", "세션을 돌리는 PC 가 아니다"),
                                             ("none", PC, "등록 안 됐거나 꺼진 저장소다")])
def test_a_wrong_name_asks_nothing(pc, capsys, key, name, want):
    assert pc.main(["pc", "repo", key, name]) == 1
    assert want in capsys.readouterr().err and pc.did == []


def test_the_home_and_a_cut_are_told(pc, lab, capsys):  # noqa: F811
    lab.home = PC
    assert pc.main(["pc", "repo", "edge", PC]) == 1 and pc.did == [] and "집이라" in capsys.readouterr().err
    lab.home = ""
    pc.fail = errand.Unsure("repo_new", 60, "끊겼다")
    assert pc.main(["pc", "repo", "edge", PC]) == 1 and "됐는지 모른다" in capsys.readouterr().err
    pc.fail = errand.Refused("away", "w1 로 가는 다리가 없다")
    assert pc.main(["pc", "repo", "edge", PC]) == 1 and "안 했다 — w1 로 가는 다리가 없다" in capsys.readouterr().err
