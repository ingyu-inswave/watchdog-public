"""작업본 스냅숏(`pcsnap`, 이슈 #20228 판 3 — EdgeSquare remote-run `snapshot.py` 이식)."""
import io
import os
import subprocess
import sys
import tarfile

import pytest

import config
import pcs
import pcsnap


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *a], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()


@pytest.fixture
def wt(tmp_path):
    w = tmp_path / "w"
    w.mkdir()
    _git(w, "init", "-q", "-b", "main")
    _git(w, "config", "user.email", "t@t")
    _git(w, "config", "user.name", "t")
    (w / "a.txt").write_text("a\n")
    (w / ".gitignore").write_text("ign/\n")
    _git(w, "add", ".")
    _git(w, "commit", "-qm", "c")
    return w


def test_clean_tree_is_head(wt):
    s = pcsnap.make(str(wt))
    assert s["clean"] is True and s["sha"] == _git(wt, "rev-parse", "HEAD") and s["fallback"] is None


def test_dirty_tree_is_a_fixed_commit_and_index_is_untouched(wt):
    (wt / "a.txt").write_text("b\n")
    (wt / "new.txt").write_text("n\n")
    (wt / "x.env").write_text("SECRET=1\n")
    (wt / "ign").mkdir()
    (wt / "ign" / "big").write_text("i\n")
    before = _git(wt, "status", "--porcelain")
    s1, s2 = pcsnap.make(str(wt)), pcsnap.make(str(wt))
    assert s1["sha"] == s2["sha"] and s1["clean"] is False and s1["untracked"] == ["new.txt"]
    names = _git(wt, "ls-tree", "-r", "--name-only", s1["sha"]).split()
    assert "new.txt" in names and "x.env" not in names and "ign/big" not in names
    assert _git(wt, "show", f"{s1['sha']}:a.txt") == "b" and _git(wt, "status", "--porcelain") == before
    assert _git(wt, "log", "-1", "--format=%an <%ae>", s1["sha"]) == "pc-run <pc-run@watchdog>"


def test_same_second_same_size_edit_is_not_missed(wt):
    """index 를 쓴 그 초에 같은 크기로 고친 파일도 스냅숏에 든다. git 은 index 의 mtime 이 파일보다 새것이면 내용을 다시 안 본다 —
    임시 index 에 복사한 시각이 찍히면 초를 넘긴 호출이 변경을 통째로 놓친다(이슈 #20354 머지 게이트, 3000회에 14회)."""
    _git(wt, "config", "core.trustctime", "false")      # ctime 은 꾸밀 수 없다 — mtime 만으로 그 순간을 만든다
    sec = 1_700_000_000
    os.utime(wt / "a.txt", (sec, sec))
    _git(wt, "add", "a.txt")
    (wt / "a.txt").write_text("z\n")
    os.utime(wt / "a.txt", (sec, sec))
    os.utime(wt / ".git" / "index", (sec, sec))
    s = pcsnap.make(str(wt))
    assert s["clean"] is False and _git(wt, "show", f"{s['sha']}:a.txt") == "z"


def test_big_untracked_file_falls_back_without_hashing(wt):
    (wt / "huge.bin").write_bytes(b"0" * (pcsnap.FILE_MAX + 1))
    s = pcsnap.make(str(wt))
    assert s["sha"] is None and s["fallback"].startswith("스냅샷 초과: huge.bin")


def test_pack_is_deterministic_and_named(tmp_path):
    d = tmp_path / "plug"
    (d / "x").mkdir(parents=True)
    (d / "x" / "p.py").write_text("p\n")
    raw1, dig1 = pcsnap.pack(str(d), "personal_plugins")
    os.utime(d / "x" / "p.py", (1, 1))
    raw2, dig2 = pcsnap.pack(str(d), "personal_plugins")
    assert dig1 == dig2 and raw1 == raw2
    with tarfile.open(fileobj=io.BytesIO(raw1)) as tf:
        assert sorted(m.name for m in tf.getmembers()) == ["personal_plugins", "personal_plugins/x",
                                                           "personal_plugins/x/p.py"]
    f = tmp_path / "names.txt"
    f.write_text("n\n")
    with tarfile.open(fileobj=io.BytesIO(pcsnap.pack(str(f), "pubgate_names")[0])) as tf:
        assert [m.name for m in tf.getmembers()] == ["pubgate_names"]


def test_pack_skips_symlinks_and_caps_total(tmp_path, monkeypatch):
    d = tmp_path / "plug"
    d.mkdir()
    (d / "real").write_text("r\n")
    os.symlink("real", d / "link")
    os.symlink(str(tmp_path), d / "dirlink")
    with tarfile.open(fileobj=io.BytesIO(pcsnap.pack(str(d), "n1")[0])) as tf:
        assert sorted(m.name for m in tf.getmembers()) == ["n1", "n1/real"]
    monkeypatch.setattr(pcsnap, "TOTAL_MAX", 1)
    with pytest.raises(ValueError):
        pcsnap.pack(str(d), "n1")


def test_pack_leaves_out_bytecode_so_imports_do_not_change_the_digest(tmp_path):
    d = tmp_path / "plug"
    (d / "x").mkdir(parents=True)
    (d / "x" / "p.py").write_text("p\n")
    before = pcsnap.pack(str(d), "n1")
    (d / "x" / "__pycache__").mkdir()
    (d / "x" / "__pycache__" / "p.cpython-312.pyc").write_bytes(b"\x00pyc")
    (d / "x" / "old.pyc").write_bytes(b"\x00pyc")
    after = pcsnap.pack(str(d), "n1")
    assert after == before
    with tarfile.open(fileobj=io.BytesIO(after[0])) as tf:
        assert sorted(m.name for m in tf.getmembers()) == ["n1", "n1/x", "n1/x/p.py"]


def _fake_ssh(tmp_path, home):
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!{sys.executable}\nimport os, sys\nos.chdir({str(home)!r})\n"
                   "os.execvp('sh', ['sh', '-c', sys.argv[-1]])\n")
    ssh.chmod(0o755)
    return ssh


def test_push_through_a_fake_ssh_lands_the_ref(wt, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    ssh = _fake_ssh(tmp_path, home)
    key = tmp_path / "k"
    key.write_text("k")
    bare = home / pcsnap.inbox_path("demo")
    bare.parent.mkdir(parents=True)
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    sha = _git(wt, "rev-parse", "HEAD")
    ok, err = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef", sha, key=str(key),
                          ssh_bin=str(ssh))
    assert ok, err
    assert _git(bare, "rev-parse", "refs/pcrun/run/r261211-101010-abcdef") == sha


def _inbox(tmp_path):
    """가짜 ssh 가 들어갈 PC 홈과 그 안의 빈 bare inbox → `(ssh, 키, bare)`."""
    home = tmp_path / "home"
    home.mkdir()
    key = tmp_path / "k"
    key.write_text("k")
    bare = home / pcsnap.inbox_path("demo")
    bare.parent.mkdir(parents=True)
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    return _fake_ssh(tmp_path, home), key, bare


def test_make_reports_the_worktree_head_in_every_branch(wt):
    head = _git(wt, "rev-parse", "HEAD")
    assert pcsnap.make(str(wt))["head"] == head                     # 깨끗한 트리
    (wt / "a.txt").write_text("z\n")
    s = pcsnap.make(str(wt))
    assert s["head"] == head and s["sha"] != head and _git(wt, "rev-parse", f"{s['sha']}^") == head
    (wt / "huge.bin").write_bytes(b"0" * (pcsnap.FILE_MAX + 1))
    assert pcsnap.make(str(wt))["head"] == head                     # 폴백도 head 는 준다


def test_push_with_head_also_lands_the_keep_ref(wt, tmp_path):
    """실행 ref 와 씨앗 ref 를 한 번의 push 로 — 씨앗은 `_gc` 가 지우지 않아 다음 push 가 차이만 보낸다."""
    ssh, key, bare = _inbox(tmp_path)
    head = _git(wt, "rev-parse", "HEAD")
    (wt / "a.txt").write_text("dirty\n")
    snap = pcsnap.make(str(wt))
    ok, why = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef", snap["sha"], head=snap["head"],
                          key=str(key), ssh_bin=str(ssh))
    assert (ok, why) == (True, "")
    assert _git(bare, "rev-parse", "refs/pcrun/run/r261211-101010-abcdef") == snap["sha"]
    assert _git(bare, "rev-parse", pcsnap.KEEP_REF) == head


def test_rejected_keep_ref_does_not_fail_the_run_push(wt, tmp_path):
    """씨앗만 거절되면(나란한 push 가 잠금을 쥠) 실행 ref 는 들어가고 성공에 까닭 글이 붙는다."""
    ssh, key, bare = _inbox(tmp_path)
    old = _git(wt, "rev-parse", "HEAD")
    assert pcsnap.seed(str(wt), "user@pc-a.example", "demo", old, key=str(key), ssh_bin=str(ssh)) == (True, "")
    _git(wt, "commit", "-q", "--allow-empty", "-m", "d")
    new = _git(wt, "rev-parse", "HEAD")
    (bare / "refs" / "pcrun" / "keep" / "head.lock").write_text("")
    ok, why = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef", new, head=new, key=str(key),
                          ssh_bin=str(ssh))
    assert ok is True and why.startswith("씨앗 ref 를 못 바꿨다 — ")
    assert _git(bare, "rev-parse", "refs/pcrun/run/r261211-101010-abcdef") == new
    assert _git(bare, "rev-parse", pcsnap.KEEP_REF) == old


def test_rejected_run_ref_fails_with_the_rejection_summary(wt, tmp_path):
    ssh, key, bare = _inbox(tmp_path)
    sha = _git(wt, "rev-parse", "HEAD")
    (bare / "refs" / "pcrun" / "run").mkdir(parents=True)
    (bare / "refs" / "pcrun" / "run" / "r261211-101010-abcdef.lock").write_text("")
    ok, why = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef", sha, head=sha, key=str(key),
                          ssh_bin=str(ssh))
    assert ok is False and "rejected" in why


def test_porcelain_reads_only_result_lines():
    text = ("To pc:x.git\n=\taaa:refs/pcrun/keep/head\t[up to date]\n"
            "!\tbbb:refs/pcrun/run/r1\t[remote rejected] (failed to lock)\nDone\n")
    assert pcsnap._porcelain(text) == {"refs/pcrun/keep/head": ("=", "[up to date]"),
                                       "refs/pcrun/run/r1": ("!", "[remote rejected] (failed to lock)")}
    assert pcsnap._ref_result(pcsnap._porcelain(text), "refs/pcrun/keep/head", "") == (True, "")
    assert pcsnap._ref_result({}, "refs/pcrun/run/r1", "Permission denied") == (False, "Permission denied")


def test_local_commits_finds_only_commits_in_this_repo(wt):
    head = _git(wt, "rev-parse", "HEAD")
    tree = _git(wt, "rev-parse", "HEAD^{tree}")
    assert pcsnap.local_commits(str(wt), [head, "0" * 40, tree, "not-a-sha"]) == {head}    # 트리는 커밋이 아니다
    assert pcsnap.local_commits(str(wt), []) == set()
    assert pcsnap.local_commits(str(wt / "nope"), [head]) is None                          # 못 물었다


def test_push_timeouts_are_safety_constants():
    import inspect
    assert inspect.signature(pcsnap.push).parameters["timeout"].default == pcsnap.PUSH_TIMEOUT_S == 60
    assert inspect.signature(pcsnap.seed).parameters["timeout"].default == pcsnap.SEED_TIMEOUT_S == 1800


def test_push_failure_returns_the_ssh_reason_not_git_boilerplate(wt, tmp_path, monkeypatch):
    monkeypatch.setenv("LC_ALL", "ko_KR.UTF-8")          # 한국어 로케일(git 번역이 깔린 PC)에서도 같은 까닭이다
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\necho first >&2\necho 'Permission denied (publickey).' >&2\nexit 255\n")
    ssh.chmod(0o755)
    key = tmp_path / "k"
    key.write_text("k")
    ok, err = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef",
                          _git(wt, "rev-parse", "HEAD"), key=str(key), ssh_bin=str(ssh))
    assert ok is False and err == "Permission denied (publickey)."   # git 이 ssh 의 말 뒤에 붙이는 안내가 아니라 ssh 의 말이다


def test_push_timeout_kills_the_group(wt, tmp_path):
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\nsleep 30\n")
    ssh.chmod(0o755)
    key = tmp_path / "k"
    key.write_text("k")
    ok, err = pcsnap.push(str(wt), "user@pc-a.example", "demo", "r261211-101010-abcdef",
                          _git(wt, "rev-parse", "HEAD"), key=str(key), ssh_bin=str(ssh), timeout=1)
    assert ok is False and "시한" in err


def test_push_ssh_opts_have_no_dash_n():
    assert "-n" in pcs.SSH_OPTS and "-n" not in pcs.PUSH_SSH_OPTS
    assert pcs.PUSH_SSH_OPTS == [o for o in pcs.SSH_OPTS if o != "-n"]


def test_call_raw_feeds_input_to_stdin_and_returns_raw_bytes(tmp_path, monkeypatch):
    cap = tmp_path / "cap"
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" > {cap}.argv\ncat > {cap}.stdin\nprintf '\\377\\000ok'\n")
    ssh.chmod(0o755)
    key = tmp_path / "k"
    key.write_text("k")
    monkeypatch.setattr(config, "PC_SSH_BIN", str(ssh))
    blob = bytes(range(256)) * 10
    rc, out, err = pcs.call_raw("user@pc-a", ["sync-put", "demo", "names", "ab" * 32], key=str(key), input=blob)
    assert rc == 0 and out == b"\xff\x00ok" and err == ""
    assert (tmp_path / "cap.stdin").read_bytes() == blob
    argv = (tmp_path / "cap.argv").read_text()
    assert " -n " not in argv and argv.rstrip().endswith("user@pc-a sync-put demo names " + "ab" * 32)


def test_call_raw_without_input_uses_dash_n_and_missing_key_is_nokey(tmp_path, monkeypatch):
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\nprintf '%s' \"$*\"\n")
    ssh.chmod(0o755)
    key = tmp_path / "k"
    key.write_text("k")
    monkeypatch.setattr(config, "PC_SSH_BIN", str(ssh))
    rc, out, _ = pcs.call_raw("user@pc-a", ["version"], key=str(key))
    assert rc == 0 and b" -n " in out
    assert pcs.call_raw("user@pc-a", ["version"], key=str(tmp_path / "none")) == (255, b"", "nokey")


def test_pack_is_accepted_by_the_pc_agent_sync_put(tmp_path):
    import pcagent
    d = tmp_path / "plug"
    (d / "x").mkdir(parents=True)
    (d / "x" / "p.py").write_text("p\n")
    blob, digest = pcsnap.pack(str(d), "personal_plugins")
    root = tmp_path / "pcroot"
    assert pcagent.sync_put(str(root), "demo", "personal_plugins", digest, io.BytesIO(blob)) == {"ok": True, "same": True}
    assert (root / "sync" / "demo" / "personal_plugins" / "x" / "p.py").read_text() == "p\n"
    assert pcagent.sync_has(str(root), "demo", "personal_plugins", digest) == {"ok": True, "same": True}


def test_reason_skips_git_boilerplate_but_falls_back_to_last_line():
    boiler = ("fatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights\n"
              "and the repository exists.\n")
    assert pcsnap._reason("ssh: connect to host x port 22: Connection refused\n" + boiler) == \
        "ssh: connect to host x port 22: Connection refused"
    assert pcsnap._reason(boiler) == "and the repository exists."
    assert pcsnap._reason("") == ""
