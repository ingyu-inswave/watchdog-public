"""배포 표 읽기·판정(이슈 #2298) — `deploymark.read`·`deployed_split` 를 임시 git 저장소로 잰다."""
import json
import os
import subprocess

import pytest

import config
import deploymark


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture(autouse=True)
def _fresh_memo():
    deploymark.reset_for_tests()
    yield
    deploymark.reset_for_tests()


@pytest.fixture
def repo(tmp_path):
    """main 에 커밋 셋(c1 → c2 → c3)이 선 저장소 — 표 sha 를 c2 로 두면 c1·c2 는 배포됨, c3 은 배포 전이다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    shas = []
    for i in range(3):
        (r / "f.txt").write_text(f"{i}\n")
        _sh(r, "add", ".")
        _sh(r, "commit", "-m", f"c{i + 1}")
        shas.append(_sh(r, "rev-parse", "HEAD"))
    return r, shas


def _write(dst, obj):
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "DEPLOYED_FROM").write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")


SHA = "0123456789abcdef0123456789abcdef01234567"


def test_read_good_record(tmp_path):
    _write(tmp_path, {"sha": SHA, "at": "2026-12-03T14:20:05+09:00", "dirty": True})
    assert deploymark.read(str(tmp_path)) == {"sha": SHA, "at": "2026-12-03T14:20:05+09:00", "dirty": True}


def test_read_missing_record(tmp_path):
    assert deploymark.read(str(tmp_path)) is None
    assert deploymark.read(str(tmp_path / "none")) is None


@pytest.mark.parametrize("bad", [
    "{not json",
    "[]",
    json.dumps({"sha": "abc", "at": "", "dirty": False}),                 # 짧은 sha 는 표로 안 받는다
    json.dumps({"sha": SHA.upper(), "at": "", "dirty": False}),
    json.dumps({"sha": SHA, "at": "", "dirty": "false"}),                 # dirty 는 bool 만
    json.dumps({"sha": SHA, "at": 5, "dirty": False}),
    json.dumps({"at": "", "dirty": False}),
])
def test_read_broken_record_is_none(tmp_path, bad):
    _write(tmp_path, bad)
    assert deploymark.read(str(tmp_path)) is None


def test_read_follows_config_deploy_dir_with_tilde(tmp_path, monkeypatch):
    """읽는 쪽 자리 = 쓰는 쪽(`bin/deploy-console` 의 DST) 자리 — `~` 를 펴고 정규화한다. 빈 값이면 표가 없다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    _write(tmp_path / "wd", {"sha": SHA, "at": "", "dirty": False})
    monkeypatch.setattr(config, "DEPLOY_DIR", "~/wd/")
    assert deploymark.deploy_dir() == str(tmp_path / "wd")
    assert deploymark.read()["sha"] == SHA
    monkeypatch.setattr(config, "DEPLOY_DIR", "")
    assert deploymark.deploy_dir() == "" and deploymark.read() is None


def test_ancestor_judgment(repo):
    r, (c1, c2, c3) = repo
    got = deploymark.deployed_split(str(r), c2, [c1, c2, c3])
    assert got == ({c1, c2}, {c3})


def test_short_shas_are_judged_and_returned_as_given(repo):
    """머지 행의 sha 는 워커가 `rev-parse --short` 로 적는다 — 받은 글 그대로 돌려준다."""
    r, (c1, c2, c3) = repo
    got = deploymark.deployed_split(str(r), c2, [c1[:9], c3[:9]])
    assert got == ({c1[:9]}, {c3[:9]})


def test_unknown_sha_is_neither_and_does_not_break_the_rest(repo):
    r, (c1, c2, c3) = repo
    ghost = "dead" * 10
    got = deploymark.deployed_split(str(r), c2, [c1, ghost, c3, "deadbee"])
    assert got == ({c1}, {c3})


def test_mark_not_in_repo_or_bad_repo_is_none(repo, tmp_path):
    r, (c1, _c2, _c3) = repo
    assert deploymark.deployed_split(str(r), "dead" * 10, [c1]) is None
    assert deploymark.deployed_split(str(tmp_path / "nope"), c1, [c1]) is None
    assert deploymark.deployed_split("", c1, [c1]) is None


def test_mark_not_in_repo_is_none_even_without_merge_shas(repo):
    """판정할 머지가 하나도 없어도 표 sha 가 이 저장소에 없으면 None — 빈 판정(→ 「최신」)이 아니다."""
    r, _shas = repo
    assert deploymark.deployed_split(str(r), "dead" * 10, []) is None
    assert deploymark.deployed_split(str(r), "dead" * 10, ["beefbeef"]) is None


def test_no_shas_is_empty_split(repo):
    r, (_c1, c2, _c3) = repo
    assert deploymark.deployed_split(str(r), c2, []) == (set(), set())


def test_same_key_does_not_rerun_git(repo, monkeypatch):
    """30초 자동 갱신 — 같은 (저장소, 표 sha, sha 묶음)이면 git 을 다시 안 띄운다. 묶음 순서는 열쇠를 안 바꾼다."""
    r, (c1, c2, c3) = repo
    calls = []
    real = deploymark._git

    def spy(*a, **kw):
        calls.append(a[1])
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", spy)
    first = deploymark.deployed_split(str(r), c2, [c1, c3])
    n = len(calls)
    assert n == 2                                    # cat-file 한 번 + rev-list 한 번
    assert deploymark.deployed_split(str(r), c2, [c3, c1]) == first
    assert len(calls) == n
    deploymark.deployed_split(str(r), c3, [c1, c3])  # 새 배포 — 열쇠가 바뀌어 다시 잰다
    assert len(calls) == n + 2
    # 같은 표 sha 에 새 머지 sha 가 더해졌다 — 묶음이 열쇠에 들어 다시 재고, 새 sha 도 판정한다
    assert deploymark.deployed_split(str(r), c2, [c1, c2, c3]) == ({c1, c2}, {c3})
    assert len(calls) == n + 4
    assert deploymark.deployed_split(str(r), c2, [c1]) == ({c1}, set())
    assert len(calls) == n + 6


def test_failure_is_not_memoized(repo, monkeypatch):
    """한때의 git 실패(시한 초과 등)는 기억하지 않는다 — 다음 갱신이 다시 재서 판정을 낸다."""
    r, (c1, c2, c3) = repo
    real = deploymark._git
    fail = {"left": 1}

    def flaky(*a, **kw):
        if fail["left"]:
            fail["left"] -= 1
            raise subprocess.TimeoutExpired("git", deploymark.GIT_TIMEOUT_S)
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", flaky)
    assert deploymark.deployed_split(str(r), c2, [c1, c3]) is None
    assert deploymark.deployed_split(str(r), c2, [c1, c3]) == ({c1}, {c3})


# ── 끝남 뒤 단계(#2415)가 쓰는 공개 도우미 셋 — ref_sha · pending · reflog ──

def test_ref_sha_full_and_missing(repo):
    r, (_c1, _c2, c3) = repo
    assert deploymark.ref_sha(str(r), "main") == c3
    assert len(deploymark.ref_sha(str(r), "main")) == 40
    assert deploymark.ref_sha(str(r), "origin/nope") == ""
    assert deploymark.ref_sha("", "main") == ""
    assert deploymark.ref_sha(str(r / "none"), "main") == ""


def test_pending_marker(tmp_path):
    assert deploymark.pending(str(tmp_path)) is False
    (tmp_path / "DEPLOYED_FROM.pending").write_text("")
    assert deploymark.pending(str(tmp_path)) is True
    assert deploymark.pending("") is False


def test_pending_follows_config_deploy_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEPLOY_DIR", str(tmp_path))
    assert deploymark.pending() is False
    (tmp_path / "DEPLOYED_FROM.pending").write_text("")
    assert deploymark.pending() is True


def test_bad_copy_is_beside_the_deploy_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEPLOY_DIR", str(tmp_path / "d") + "/")
    assert deploymark.bad_copy() is False
    (tmp_path / "d.bad").mkdir()
    assert deploymark.bad_copy() is True
    monkeypatch.setattr(config, "DEPLOY_DIR", "")
    assert deploymark.bad_copy() is False


def test_reflog_parsed_in_time_order(repo):
    r, (c1, c2, _c3) = repo
    _sh(r, "update-ref", "-m", "update by push", "refs/remotes/origin/main", c1)
    _sh(r, "update-ref", "-m", "update by push", "refs/remotes/origin/main", c2)
    got = deploymark.reflog(str(r), "origin/main")
    assert [sha for _at, sha in got] == [c1, c2]
    for at, sha in got:
        assert len(sha) == 40
        assert len(at) == 19 and at[10] == "T"            # 로컬 naive `YYYY-MM-DDTHH:MM:SS`
    assert got[0][0] <= got[1][0]
    assert deploymark.reflog(str(r), "origin/nope") == []


def test_reflog_failure_not_memoized(repo, monkeypatch):
    r, (c1, c2, _c3) = repo
    _sh(r, "update-ref", "-m", "update by push", "refs/remotes/origin/main", c1)
    real = deploymark._git
    calls = []
    fail = {"left": 1}

    def flaky(*a, **kw):
        calls.append(a[1])
        if a[1] == "reflog" and fail["left"]:
            fail["left"] -= 1
            raise subprocess.TimeoutExpired("git", deploymark.GIT_TIMEOUT_S)
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", flaky)
    assert deploymark.reflog(str(r), "origin/main") == []        # 한때의 실패 — 기억하지 않는다
    first = deploymark.reflog(str(r), "origin/main")
    assert [s for _a, s in first] == [c1]
    n = calls.count("reflog")
    assert deploymark.reflog(str(r), "origin/main") == first     # 같은 ref sha — 다시 안 띄운다
    assert calls.count("reflog") == n
    _sh(r, "update-ref", "-m", "update by push", "refs/remotes/origin/main", c2)
    assert [s for _a, s in deploymark.reflog(str(r), "origin/main")] == [c1, c2]   # ref 가 움직이면 다시 잰다
    assert calls.count("reflog") == n + 1


def test_reflog_with_head_given_skips_rev_parse(repo, monkeypatch):
    """리뷰 반영 3(c) — 부르는 쪽이 이미 잰 ref sha 를 넘기면 `reflog` 가 rev-parse 를 다시 띄우지 않는다."""
    r, (c1, _c2, _c3) = repo
    _sh(r, "update-ref", "-m", "update by push", "refs/remotes/origin/main", c1)
    real = deploymark._git
    calls = []

    def spy(*a, **kw):
        calls.append(a[1])
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", spy)
    got = deploymark.reflog(str(r), "origin/main", head=c1)
    assert [s for _a, s in got] == [c1]
    assert calls == ["reflog"]


def test_memo_evicts_oldest_not_everything(monkeypatch):
    """리뷰 반영 3(b) — 기억이 가득 차면 가장 오래 안 쓴 열쇠부터 내보낸다. 통째로 비우면 다음 갱신이 git 수백 번을 다시 친다."""
    monkeypatch.setattr(deploymark, "_MEMO_MAX", 3)
    for k in ("a", "b", "c"):
        deploymark._remember(k, k.upper())
    assert deploymark._recall("a") == "A"                 # a 를 썼다 — 이제 b 가 가장 오래 안 쓴 열쇠
    deploymark._remember("d", "D")
    assert set(deploymark._MEMO) == {"a", "c", "d"}
    assert deploymark._recall("b") is None
    deploymark._remember("e", "E")
    assert set(deploymark._MEMO) == {"a", "d", "e"}
