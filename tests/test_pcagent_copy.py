"""PC 쪽 프로그램의 사본 받기(`copy-*`, 이슈 #20676) — 진짜 rsync 와 git 을 가짜 ssh 로 끝까지 돌린다."""
import datetime
import io
import os
import pathlib
import shutil
import stat
import subprocess
import time

import pytest

import pcagent
import pcs
from copy_fake import FakePC

AT = "20261224"
SEND = ["-a", "--numeric-ids", "--timeout=120", "--partial-dir=.rsync-partial", "--bwlimit=300000", "--stats"]
FLAGS = "-logDtpre.iLsfxCIvu"
need_rsync = pytest.mark.skipif(not shutil.which("rsync"), reason="rsync 없음")


def _gone(rel):
    """따라 지우는 차례의 옵션 — `rel` 은 끝 빗금 없는 자리."""
    return ["-a", "--numeric-ids", "--timeout=120", "--delete", "--backup",
            "--backup-dir=" + "../" * (rel.count("/") + 1) + "trash/%s/%s" % (AT, rel)]


@pytest.fixture
def pc(tmp_path):
    base = tmp_path / "pc"
    base.mkdir()
    return FakePC(base)


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "src"
    (d / "sub").mkdir(parents=True)
    (d / "a").write_text("a")
    (d / "sub" / "b").write_text("b")
    return d


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def _tree(top):
    return sorted(str(p.relative_to(top)) for p in pathlib.Path(top).rglob("*") if not p.is_dir())


# ── rsync 인자 ────────────────────────────────────────────────────────────

GOOD = "copy-rsync --server %s --timeout=120 . state/files/" % FLAGS


@pytest.mark.parametrize("cmd,rel,is_dir,day", [
    (GOOD, "state/files", True, None),
    ("copy-rsync --server -logDtpre.iLsfxCIvu --timeout=120 --bwlimit=30000 --stats --partial-dir .rsync-partial"
     " --numeric-ids . projects/", "projects", True, None),
    ("copy-rsync --server -logDtpRe.LsfxCIvu --timeout=120 --max-size=20971520 --stats . scratch/i1/", "scratch/i1", True, None),
    ("copy-rsync --server %s . bin/console-copy" % FLAGS, "bin/console-copy", False, None),
    ("copy-rsync --server %s . db/cur" % FLAGS, "db/cur", True, None),
    ("copy-rsync --server %s . projects/한글\\ 이름/a\\'b/" % FLAGS, "projects/한글 이름/a'b", True, None),
    ("copy-rsync --server -blogDtpre.iLsfxCIvu --backup-dir ../../trash/20261224/state/files --delete . state/files/",
     "state/files", True, AT),
    ("copy-rsync --server -blogDtpre.iLsfxCIvu --backup-dir ../trash/20261224/projects --delete --ignore-existing --existing"
     " . projects/", "projects", True, AT),
])
def test_rsync_plan_accepts_what_the_sender_makes(cmd, rel, is_dir, day):
    verb, words = pcagent.parse_ssh(cmd)
    flags, *rest = pcagent.rsync_plan(words)
    assert verb == "copy-rsync" and rest == [rel, is_dir, day] and "--backup-dir" not in flags


DEL = "copy-rsync --server -blogDtpre.iLsfxCIvu --delete --backup-dir %s . state/files/"


@pytest.mark.parametrize("cmd", [
    "copy-rsync", "copy-rsync --version", "copy-rsync --daemon . state/files/ x",
    GOOD.replace("--server", "--server --sender"), GOOD.replace("--server", "--daemon"),
    GOOD.replace(" . ", " "), GOOD.replace(" . ", " . . "), GOOD + " state/other/",
    *[GOOD.replace("--timeout=120", bad) for bad in (
        "--timeout=1;id", "--timeout=120 --timeout=9", "--config=/x", "--log-file=/tmp/x", "--log-file-format=x",
        "--temp-dir /tmp", "--temp-dir=/tmp", "-T /tmp", "--copy-dest /x", "--link-dest /x", "--compare-dest /x",
        "--write-devices", "--copy-devices", "--inplace", "--append", "--keep-dirlinks", "--remove-source-files",
        "--files-from /etc/passwd", "--files-from=-", "--rsh=sh", "-e sh", "--partial-dir /tmp", "--partial-dir ../x",
        "--partial-dir=/tmp", "--partial-dir", "--delete", "--delete-excluded", "--force", "--backup", "--suffix=x",
        "--chmod=777", "--usermap=0:0", "--chown=a", "--super", "--fake-super", "--mkpath", "--secluded-args", "-s",
        "--log-format=%i", "--iconv=x", "--use-chroot", "-M--x", "--", "--no-super", "--stop-after=1", "--batch")],
    *[GOOD.replace(FLAGS, bad) for bad in (
        "-logDtpre", "-logDtprKe.iLsfxCIvu", "-slogDtpre.iLsfxCIvu", "-logDtpre.iLsfxCIvu/x", "-logDtpre.sh;id",
        "-logDtprze.iLsfxCIvu", "-blogDtpre.iLsfxCIvu", "-e.x", "logDtpre.i", "-LlogDtpre.i", "-logDtpre.i\\ x")],
    *[GOOD.replace("state/files/", bad) for bad in (
        "/etc/", "state/../secrets/", "../x/", "state/files/..", "./state/", "state//x/", "state/files//", "secrets/",
        "secrets/token", "manifest.json", "repo/edge.git/", "trash/20261224/", "db/", "db/keep/20261224-000000/", "db/curx/",
        "statex/", "~/x/", "''", "-x", "state/a\nb/", "projects/한글 이름/")],
    *[DEL % bad for bad in (
        "/tmp/x", "trash/20261224/state/files", "../trash/20261224/state/files", "../../../trash/20261224/state/files",
        "../../trash/20261224/state/other", "../../trash/20261224", "../../trash/20261399/state/files",
        "../../trash/2026122/state/files", "../../trash/20261224/../../secrets", "../../secrets", "''",
        "../../trash/20261224/state/files/")],
    (DEL % "../../trash/20261224/state/files").replace("-blog", "-log"),
    (DEL % "../../trash/20261224/state/files").replace("--delete ", ""),
    (DEL % "../../trash/20261224/state/files").replace("files/", "files").replace("files .", "files . "),
])
def test_rsync_plan_refuses(cmd):
    with pytest.raises(pcagent.Refusal) as e:
        pcagent.parse_ssh(cmd)
    assert e.value.code == "bad-request"


@need_rsync
def test_send_a_tree(pc, src):
    (src / "link").symlink_to("/etc/hostname")
    got = pc.rsync(*SEND, "%s/" % src, pc.at("state/files/"))
    assert got.returncode == 0, got.stderr
    dest = pc.copy / "state" / "files"
    assert _tree(dest) == ["a", "link", "sub/b"] and os.readlink(dest / "link") == "/etc/hostname"
    assert b"Number of files" in got.stdout
    assert [_mode(p) for p in (pc.copy, pc.copy / "state")] == [0o700, 0o700]


@need_rsync
def test_send_a_list_with_a_size_cap(pc, src):
    (src / "big").write_bytes(b"x" * 5000)
    (src / "sub" / "한글 이름").write_text("k")
    names = "\0".join(["a", "big", "sub/한글 이름"]).encode()
    got = pc.rsync(*SEND, "--files-from=-", "--from0", "--max-size=4k", "%s/" % src, pc.at("scratch/i20676/"), input=names)
    assert got.returncode == 0, got.stderr
    assert _tree(pc.copy / "scratch" / "i20676") == ["a", "sub/한글 이름"]


@need_rsync
@pytest.mark.parametrize("rel", ["projects", "state/files", "state/한글 이름/[x] $y 'z'"])
def test_delete_pass_moves_into_trash_at_any_depth(pc, src, rel):
    dest, trash = pc.copy / rel, pc.copy / "trash" / AT / rel
    assert pc.rsync(*SEND, "%s/" % src, pc.at(rel + "/")).returncode == 0
    shutil.rmtree(src / "sub")
    assert pc.rsync(*SEND, "%s/" % src, pc.at(rel + "/")).returncode == 0
    assert _tree(dest) == ["a", "sub/b"]                                       # 보내기만으로는 안 지운다
    got = pc.rsync(*_gone(rel), "%s/" % src, pc.at(rel + "/"))
    assert got.returncode == 0, got.stderr
    assert _tree(dest) == ["a"] and _tree(trash) == ["sub/b"]


@need_rsync
def test_a_folder_that_became_a_file_needs_the_delete_pass(pc, src):
    """보내기는 rc 23 으로 지고, `--existing --ignore-existing` 를 붙인 지우기로는 안 풀린다. 붙이지 않은 꼴이 푼다."""
    to = pc.at("state/files/")
    assert pc.rsync(*SEND, "%s/" % src, to).returncode == 0
    shutil.rmtree(src / "sub")
    (src / "sub").write_text("now a file")
    assert pc.rsync(*SEND, "%s/" % src, to).returncode == 23
    assert pc.rsync(*_gone("state/files"), "--existing", "--ignore-existing", "%s/" % src, to).returncode == 0
    assert (pc.copy / "state/files/sub").is_dir()
    assert pc.rsync(*_gone("state/files"), "%s/" % src, to).returncode == 0
    assert (pc.copy / "state/files/sub").read_text() == "now a file"
    assert (pc.copy / "trash" / AT / "state/files/sub/b").read_text() == "b"


@need_rsync
def test_send_single_files(pc, src):
    assert pc.rsync(*SEND, src / "a", pc.at("db/cur/")).returncode == 0
    assert pc.rsync(*SEND, src / "a", pc.at("db/cur")).returncode == 0          # 빗금이 없어도 폴더로 본다
    assert pc.rsync(*SEND, src / "a", pc.at("bin/console-copy")).returncode == 0
    assert _tree(pc.copy) == ["bin/console-copy", "db/cur/a"]


@need_rsync
def test_symlinks_never_lead_a_write_outside(pc, src, tmp_path):
    out = tmp_path / "outside"
    out.mkdir()
    (pc.copy / "state").mkdir(parents=True)
    (pc.copy / "state" / "files").symlink_to(out)
    got = pc.rsync(*SEND, "%s/" % src, pc.at("state/files/"))
    assert got.returncode != 0 and b"bad-request" in got.stderr
    assert pc.rsync(*SEND, "%s/" % src, pc.at("state/files/deep/")).returncode != 0
    (pc.copy / "bin").mkdir()
    (pc.copy / "bin" / "x").symlink_to(out)
    assert pc.rsync(*SEND, src / "a", pc.at("bin/x")).returncode != 0
    # 자리 안쪽에 놓인 심링크 폴더는 rsync 가 진짜 폴더로 바꾼다 — 목록을 줄 때도 같다
    for args, stdin in ((["%s/" % src], b""), (["--files-from=-", "--from0", "%s/" % src], b"sub/b\0")):
        inner = pc.copy / "state" / "ok" / "sub"
        shutil.rmtree(inner.parent, ignore_errors=True)
        inner.parent.mkdir()
        inner.symlink_to(out)
        assert pc.rsync(*SEND, *args, pc.at("state/ok/"), input=stdin).returncode == 0
        assert not inner.is_symlink() and (inner / "b").read_text() == "b"
    # 버리는 자리로 가는 길의 심링크
    (pc.copy / "trash").symlink_to(out)
    assert pc.rsync(*_gone("state/ok"), "%s/" % src, pc.at("state/ok/")).returncode != 0
    assert list(out.iterdir()) == []


@need_rsync
def test_the_copy_folder_itself_may_live_on_another_disk(pc, src, tmp_path):
    disk = tmp_path / "disk"
    disk.mkdir()
    pc.copy.symlink_to(disk)
    assert pc.rsync(*SEND, "%s/" % src, pc.at("state/files/")).returncode == 0
    assert _tree(disk) == ["state/files/a", "state/files/sub/b"] and _mode(disk) == 0o700


@need_rsync
def test_rsync_pull_and_refusal_reason(pc, src):
    assert pc.rsync(*SEND, "%s/" % src, pc.at("state/files/")).returncode == 0
    got = pc.rsync("-a", pc.at("state/files/"), "%s/back/" % src)
    assert got.returncode != 0 and b"bad-request" in got.stderr and not (src / "back" / "a").exists()


def test_received_commands_run_idle(pc, monkeypatch, tmp_path):
    seen = tmp_path / "bin-rsync"
    pc._exe(pc.base / "bin" / "rsync", "#!/bin/sh\nnice > %s\nionice >> %s 2>/dev/null\nexit 0\n" % (seen, seen))
    assert pc.call(GOOD)[0] == 0
    lines = seen.read_text().split()
    assert lines[0] == "19" and (not shutil.which("ionice") or lines[1] == "idle")


# ── git ──────────────────────────────────────────────────────────────────

def _git(cwd, *a, env=None, ok=True):
    p = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True,
                       text=True, env=env)
    assert not ok or p.returncode == 0, p.stderr
    return p.stdout.strip() if ok else p


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "f").write_text("1")
    _git(r, "add", "f")
    _git(r, "commit", "-qm", "1")
    for ref in ("refs/remotes/origin/main", "refs/wip/tower/_main", "refs/handoff/x", "refs/tags/v1"):
        _git(r, "update-ref", ref, "HEAD")
    return r


def _refs(path):
    return _git(path, "for-each-ref", "--format=%(refname)").split()


ALL = "+refs/*:refs/*"


def test_push_every_ref_and_prune(pc, repo):
    bare = pc.copy / "repo" / "edge.git"
    env, url = pc.git_env(), pc.git_url("edge")
    _git(repo, "push", "-q", url, ALL, env=env)
    assert _refs(bare) == _refs(repo) and "refs/heads/main" in _refs(bare)
    for key, want in pcagent.COPY_GIT_CONF:
        assert _git(bare, "config", "--local", "--get", key) == want
    assert not (pc.root / "edge.git").exists()                                 # 일을 받는 inbox 와 다른 저장소다
    _git(bare, "symbolic-ref", "HEAD", "refs/heads/main")                      # HEAD 의 브랜치도 지울 수 있어야 한다
    (repo / "f").write_text("2")
    _git(repo, "commit", "-qam", "2", "--amend")                               # 되감긴 브랜치도 덮는다
    _git(repo, "checkout", "-q", "-b", "next")
    _git(repo, "branch", "-D", "main")
    _git(repo, "update-ref", "-d", "refs/wip/tower/_main")
    _git(repo, "push", "-q", url, ALL, env=env)
    assert "refs/heads/main" in _refs(bare)
    _git(repo, "push", "-q", "--prune", url, ALL, env=env)
    assert _refs(bare) == _refs(repo)


def test_stash_needs_its_own_name(pc, repo):
    """git 은 `refs/*` 에서 `refs/stash` 를 말없이 빼고, 받는 쪽도 그 이름을 거절한다. 다른 이름으로 함께 보내면 된다."""
    bare = pc.copy / "repo" / "edge.git"
    env, url = pc.git_env(), pc.git_url("edge")
    (repo / "f").write_text("wip")
    _git(repo, "stash", "-q")
    _git(repo, "push", "-q", url, ALL, env=env)
    assert "refs/stash" not in _refs(bare)
    assert "funny ref" in _git(repo, "push", url, "+refs/stash:refs/stash", env=env, ok=False).stderr
    for prune in ([], ["--prune"]):
        _git(repo, "push", "-q", *prune, url, ALL, "+refs/stash:refs/kept/stash", env=env)
        assert _git(bare, "rev-parse", "refs/kept/stash") == _git(repo, "rev-parse", "refs/stash")


def test_a_branch_that_became_a_folder_needs_prune(pc, repo):
    bare = pc.copy / "repo" / "edge.git"
    env, url = pc.git_env(), pc.git_url("edge")
    _git(repo, "branch", "a")
    _git(repo, "push", "-q", url, ALL, env=env)
    _git(repo, "branch", "-D", "a")
    _git(repo, "branch", "a/b")
    assert _git(repo, "push", "-q", url, ALL, env=env, ok=False).returncode == 1
    _git(repo, "push", "-q", "--prune", url, ALL, env=env)
    assert _refs(bare) == _refs(repo)


@pytest.mark.parametrize("path", [
    "copy/repo/Edge.git", "copy/repo/../edge.git", "copy/repo/a/b.git", "copy/edge.git", "copy/repo/edge", "copy/repo/.git",
    "copy/repo/edge.git/", "copy/state/edge.git"])
def test_copy_receive_takes_one_literal_form(path):
    with pytest.raises(pcagent.Refusal):
        pcagent.parse_ssh("git-receive-pack '.local/share/watchdog-pc/%s'" % path)


def test_copy_receive_refuses_a_symlinked_repo(pc, repo, tmp_path):
    (pc.copy / "repo").mkdir(parents=True)
    (pc.copy / "repo" / "edge.git").symlink_to(tmp_path / "elsewhere")
    got = _git(repo, "push", pc.git_url("edge"), ALL, env=pc.git_env(), ok=False)
    assert got.returncode != 0 and "bad-request" in got.stderr and not (tmp_path / "elsewhere").exists()


# ── 벌 남기기 ─────────────────────────────────────────────────────────────

def _every(start, minutes, count):
    t = datetime.datetime.strptime(start, "%Y%m%d-%H%M%S")
    return [(t + datetime.timedelta(minutes=minutes * i)).strftime("%Y%m%d-%H%M%S") for i in range(count)]


def _left(names, made):
    return sorted(set(names) - set(pcagent.keep_drop(names, made)))


def test_keep_drop_newest_six_and_three_days():
    names = _every("20261218-000000", 10, 6 * 24 * 7)                          # 이레 동안 10분마다
    left = _left(names, names[-1])
    assert left == ["20261221-235000", "20261222-235000", "20261223-235000"] + names[-6:]


@pytest.mark.parametrize("names,left", [
    (["20261224-000000"], ["20261224-000000"]),
    (_every("20261224-000000", 10, 6), _every("20261224-000000", 10, 6)),
    (_every("20261224-000000", 10, 7), _every("20261224-000000", 10, 7)[1:]),
    # 자정을 막 넘긴 때 — 새것 여섯에 어제가 섞여도 어제의 벌은 하나면 된다
    (_every("20261223-230000", 10, 8), _every("20261223-230000", 10, 8)[2:]),
    # 한 주를 쉰 뒤 — 새것 여섯에 드는 옛 벌은 남는다
    (_every("20261210-000000", 10, 6) + ["20261224-000000"], _every("20261210-000000", 10, 6)[1:] + ["20261224-000000"]),
    # 달과 해가 바뀐다
    (["20261228-120000", "20261229-120000", "20261230-120000", "20261231-120000"] + _every("20270101-000000", 10, 6),
     ["20261229-120000", "20261230-120000", "20261231-120000"] + _every("20270101-000000", 10, 6)),
])
def test_keep_drop_timelines(names, left):
    assert _left(names, max(names)) == left


def test_keep_drop_survives_a_wrong_clock():
    ahead = _every("20300101-000000", 10, 9)
    now = _every("20261224-000000", 10, 8)
    left = _left(ahead + now, now[-1])
    assert left == now[-6:] + ahead[-6:]                                       # 앞선 이름이 새 벌을 밀어내지 않는다
    back = "20200101-000000"
    assert back in _left(now + [back], back) and set(now[-6:]) <= set(_left(now + [back], back))


@pytest.mark.parametrize("step", [7, 10, 61, 60 * 25])
def test_keep_drop_run_over_time_always_keeps_the_new_one(step):
    have = []
    for made in _every("20261220-000000", step, 300):
        have = _left(have + [made], made)
        assert made in have and len(have) <= 9
    assert len(have) >= 6


def test_copy_keep(pc):
    assert pc.ask(["copy-keep", "20261224-100000"])["code"] == "empty"
    cur = pc.copy / "db" / "cur"
    (cur / ".rsync-partial").mkdir()
    (cur / ".rsync-partial" / "t.db").write_text("half")
    (cur / ".t.db.Ab12Cd").write_text("half")
    (cur / "link").symlink_to("/etc/hostname")
    assert pc.ask(["copy-keep", "20261224-100000"])["code"] == "empty"
    assert os.listdir(pc.copy / "db" / "keep") == []
    (cur / "t.db").write_text("1")
    (pc.copy / "db" / "keep" / ".20261224-095000.tmp").mkdir()
    (pc.copy / "db" / "keep" / "mine").mkdir()
    for i, when in enumerate(_every("20261224-100000", 10, 7)):
        (cur / "t.db").write_text(str(i))
        got = pc.ask(["copy-keep", when])
        assert got["ok"] and when in got["kept"]
    assert got["dropped"] == ["20261224-100000"] and len(got["kept"]) == 6
    keep = pc.copy / "db" / "keep"
    assert sorted(os.listdir(keep)) == got["kept"] + ["mine"]                  # 때 꼴이 아닌 이름은 안 지운다
    assert _tree(keep / when) == ["t.db"] and (keep / got["kept"][0] / "t.db").read_text() == "1"
    assert pc.ask(["copy-keep", when])["code"] == "exists"


@pytest.mark.parametrize("cmd", ["copy-keep", "copy-keep 20261399-000000", "copy-keep 20261224", "copy-keep ../x", "copy-put",
                                 "copy-put ../x", "copy-put .x", "copy-put a/b", "copy-put 한글", "copy-put a b", "copy-put -x",
                                 "copy-put " + "a" * 101, "copy-begin x", "copy-done x", "copy-tidy x", "_copy-tidy"])
def test_other_verbs_refuse_bad_arguments(cmd):
    with pytest.raises(pcagent.Refusal):
        pcagent.parse_ssh(cmd)


# ── 비밀값, 요약, 시작 ─────────────────────────────────────────────────────

def test_copy_put_keeps_the_value_out_of_the_answer(pc):
    rc, out, err = pc.call(["copy-put", "token"], b"s3cret")
    place = pc.copy / "secrets" / "token"
    assert rc == 0 and pcagent.json.loads(out) == {"ok": True, "name": "token", "bytes": 6} and err == ""
    assert place.read_bytes() == b"s3cret" and _mode(place) == 0o600 and _mode(place.parent) == 0o700
    place.chmod(0o644)
    assert pc.ask(["copy-put", "token"], b"new")["ok"] and _mode(place) == 0o600
    assert pc.ask(["copy-put", "token"])["ok"] is False                        # 빈 입력은 옛 값을 남긴다
    assert pc.ask(["copy-put", "token"], b"x" * ((1 << 20) + 1))["ok"] is False
    assert place.read_bytes() == b"new" and os.listdir(place.parent) == ["token"]


def test_copy_put_refuses_folders_and_symlinks(pc, tmp_path):
    d = pc.copy / "secrets"
    (d / "dir").mkdir(parents=True)
    (tmp_path / "victim").write_text("v")
    (d / "link").symlink_to(tmp_path / "victim")
    for name in ("dir", "link"):
        assert pc.ask(["copy-put", name], b"x")["ok"] is False
    assert (tmp_path / "victim").read_text() == "v" and (d / "link").is_symlink()


def test_copy_put_is_0600_before_any_byte_is_written(tmp_path, monkeypatch):
    seen, real = [], os.fsync
    monkeypatch.setattr(pcagent.os, "fsync", lambda fd: (seen.append(stat.S_IMODE(os.fstat(fd).st_mode)), real(fd)))
    old = os.umask(0)
    try:
        assert pcagent.copy_put(str(tmp_path), "t", io.BytesIO(b"x"))["ok"]
    finally:
        os.umask(old)
    assert seen == [0o600]


def test_copy_done_and_begin(pc):
    got = pc.ask(["copy-begin"])
    assert got["ok"] and got["free"] > 0 and got["size"] >= got["free"] and got["keeps"] == [] and got["manifest_at"] is None
    text = '{"at": 1, "글": "x"}'.encode()
    assert pc.ask(["copy-done"], text) == {"ok": True, "bytes": len(text)}
    for bad in (b"", b"[1]", b'{"a":', b"\xff", b"[" * 100000):
        assert pc.ask(["copy-done"], bad)["code"] == "bad-request"
    assert (pc.copy / "manifest.json").read_bytes() == text
    (pc.copy / "db" / "keep" / "20261224-100000").mkdir()
    got = pc.ask(["copy-begin"])
    assert got["keeps"] == ["20261224-100000"] and got["manifest_at"] > 0


def test_copy_done_caps_the_size(tmp_path, monkeypatch):
    monkeypatch.setattr(pcagent, "COPY_MANIFEST_MAX", 4)
    assert pcagent.copy_done(str(tmp_path), io.BytesIO(b'{"a":1}'))["ok"] is False


# ── 손질 ─────────────────────────────────────────────────────────────────

def test_old_trash_only_dates_past_three_days():
    today = datetime.date(2027, 1, 2)
    names = ["20261228", "20261229", "20261230", "20270102", "20270105", "20261399", "2026122", "x", "20261228x", "state"]
    assert pcagent.old_trash(names, today) == ["20261228", "20261229"]


def test_copy_tidy_runs_as_one_unit(pc, repo):
    _git(repo, "push", "-q", pc.git_url("edge"), ALL, env=pc.git_env())
    bare = pc.copy / "repo" / "edge.git"
    loose = _git(bare, "hash-object", "-w", "--stdin")                         # 닿지 않는 새 객체
    old = pc.copy / "trash" / "20200101" / "state" / "x"
    old.mkdir(parents=True)
    (old / "f").write_text("1")
    old.chmod(0o500)
    (pc.copy / "trash" / "keep-me").mkdir()
    today = pc.copy / "trash" / datetime.date.today().strftime("%Y%m%d")
    today.mkdir()
    assert pc.ask(["copy-tidy"]) == {"ok": True, "started": True}
    argv, = pc.units()
    assert {"--unit=" + pcagent.COPY_TIDY_UNIT, "--collect", "--property=Nice=19", "--property=IOSchedulingClass=idle",
            "--property=RuntimeMaxSec=%d" % (4 * pcagent.COPY_GIT_TIMEOUT_S)} <= set(argv) and argv[-1] == "_copy-tidy"
    assert sorted(os.listdir(pc.copy / "trash")) == sorted([today.name, "keep-me"])
    text = (pc.base / "unit.out").read_text()
    assert "edge.git: repack rc=0" in text and "edge.git: prune rc=0" in text, text
    _git(bare, "cat-file", "-e", loose)
    _git(bare, "fsck", "--strict")


def test_unreachable_objects_go_away_after_a_weekly_cruft_repack(pc, repo):
    """`repack --geometric` 은 닿지 않는 것도 pack 에 넣어 `prune` 이 못 지운다 — 한 주에 한 번 `--cruft` 로 싼다."""
    bare = pc.copy / "repo" / "edge.git"
    _git(repo, "push", "-q", pc.git_url("edge"), ALL, env=pc.git_env())
    lost = _git(bare, "hash-object", "-w", "--stdin")
    mark = bare / pcagent.COPY_CRUFT_MARK

    def tidy():
        seen = []

        def run(argv, timeout=60):
            seen.append("--cruft" in argv)
            p = subprocess.run(argv, capture_output=True, text=True)
            return p.returncode, p.stdout, p.stderr
        pcagent.copy_tidy_run(str(pc.copy.parent), runner=run)
        return any(seen)
    assert tidy() is False and mark.exists(), "처음 본 저장소는 표시만"
    old = time.time() - 20 * 86400
    for top, _dirs, names in os.walk(bare / "objects"):
        for n in names:
            os.utime(os.path.join(top, n), (old, old))
    assert tidy() is False, "한 주가 안 됐다"
    assert subprocess.run(["git", "-C", str(bare), "cat-file", "-e", lost]).returncode == 0
    os.utime(mark, (old, old))
    assert tidy() is True and tidy() is False
    assert subprocess.run(["git", "-C", str(bare), "cat-file", "-e", lost], capture_output=True).returncode != 0
    _git(bare, "fsck", "--strict")


def test_copy_tidy_tells_running_from_broken(tmp_path):
    def runner(state):
        return lambda argv, timeout=60: (1, "", "already loaded\nx") if argv[0] == "systemd-run" else (0, state + "\n", "")
    root = str(tmp_path)
    assert pcagent.copy_tidy(root, runner=runner("ActiveState=active")) == {"ok": True, "started": False}
    got = pcagent.copy_tidy(root, runner=runner("ActiveState=inactive"))
    assert (got["ok"], got["code"], got["reason"]) == (False, "launch", "already loaded")


def test_copy_tidy_skips_a_symlinked_day_and_goes_on_after_a_failure(tmp_path, capsys):
    out = tmp_path / "out"
    (out / "x").mkdir(parents=True)
    for key in ("a", "b"):
        (tmp_path / "copy" / "repo" / (key + ".git")).mkdir(parents=True)
    (tmp_path / "copy" / "trash").mkdir()
    (tmp_path / "copy" / "trash" / "20200101").symlink_to(out)
    calls = []
    assert pcagent.copy_tidy_run(str(tmp_path), runner=lambda argv, timeout=60: calls.append((argv[2][-5:], argv[3], timeout))
                                 or (1, "", "boom")) == 0
    assert calls == [(k, v, 3600) for k in ("a.git", "b.git") for v in ("repack", "prune")] and (out / "x").is_dir()
    assert "boom" in capsys.readouterr().out


# ── 판 ───────────────────────────────────────────────────────────────────

def test_versions(pc):
    assert pc.ask("version")["version"] == pcagent.AGENT_VERSION == 10 and pcs.COPY_AGENT_MIN == 6 and pcs.AGENT_MIN == 4
    for verb in ("copy-begin", "copy-rsync", "copy-keep", "copy-put", "copy-done", "copy-tidy"):
        assert "    " + verb in pcagent.__doc__
    pc.patch_agent("AGENT_VERSION = 10", "AGENT_VERSION = 5")
    assert pc.ask("version")["version"] == 5


def test_the_fake_can_fail_a_verb(pc):
    pc.fail_on(["copy-begin", 255, "Connection reset"])
    assert pc.call(["copy-begin"]) == (255, b"", "Connection reset\n")
    pc.fail_on()
    assert pc.ask(["copy-begin"])["ok"] and pc.commands() == ["copy-begin", "copy-begin"]
