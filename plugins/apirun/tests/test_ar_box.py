"""상자(`ar_box`·`ar_inside`, 이슈 #20637) — 실제 bwrap 으로 잰다.

OpenCode 자리에는 `/run/wd/probe.py` 를 그대로 실행하는 가짜를 둔다. 그 글이 곧 「상자 안의 믿지 못할 모델」이다."""
import contextlib
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import ar_box  # noqa: E402
import ar_conf  # noqa: E402
import ar_relay  # noqa: E402
import ar_rules  # noqa: E402
import driver  # noqa: E402
import wdhome  # noqa: E402

REAL_SCOPE = pytest.mark.real_systemd("상자의 메모리 상한이 진짜 scope 에 걸린다 — 자리는 tmp 이고 명령은 가짜 OpenCode 다")
pytestmark = [pytest.mark.skipif(bool(ar_box.why_not()), reason=f"상자를 못 쓰는 머신 — {ar_box.why_not()}"), REAL_SCOPE]

GIT = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"}
PW = dict([("OPENCODE_PASSWORD", "pw")])        # 사전 꼴로 쓰면 커밋 때 비밀값 가림이 값을 바꾼다
WHO = ["-c", "user.name=이아무개", "-c", "user.email=a@x.example"]


def git(cwd, *a):
    return subprocess.run(["git", *WHO, *a], cwd=cwd, env=GIT, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "이아무개")
    git(path, "config", "user.email", "a@x.example")
    (path / "a.txt").write_text("one\n")
    (path / "sub").mkdir()
    (path / "sub" / "b.txt").write_text("b\n")
    git(path, "add", ".")
    git(path, "commit", "-qm", "처음")
    git(path, "branch", "other")
    git(path, "remote", "add", "origin", "https://git.example/x.git".replace("//", "//u:TOKENVALUE" + "@"))
    return path


@pytest.fixture
def world(tmp_path, monkeypatch):
    """가짜 집(비밀 파일과 다른 저장소가 든)과 저장소, 가짜 OpenCode."""
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id").write_text("SSHKEY")
    (home / ".watchdog").mkdir()
    (home / ".watchdog" / "token").write_text("WDTOKEN")
    (home / ".claude").mkdir()
    (home / ".claude" / "c.json").write_text("CLAUDE")
    make_repo(home / "git" / "secret")
    repo = make_repo(home / "git" / "proj")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("WATCHDOG_HOME", str(home / ".watchdog"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    v = home / ".watchdog" / "apirun" / "opencode" / "1.0.0"
    v.mkdir(parents=True)
    (v / "opencode").write_text("#!/usr/bin/python3\nexec(open('/run/wd/probe.py').read())\n")
    (v / "opencode").chmod(0o755)
    (v.parent / "current").symlink_to("1.0.0")
    yield types.SimpleNamespace(home=home, repo=repo, tmp=tmp_path)
    ar_box._erase(str(tmp_path))    # 상자가 권한을 뺀 폴더를 pytest 는 못 지우고 /tmp 에 남긴다


def sid():
    return str(uuid.uuid4())


class Running:
    def __init__(self, box, code, *, stdin=subprocess.DEVNULL, env=None):
        with open(os.path.join(box.run, "probe.py"), "w") as f:
            f.write(code)
        self.sock = os.path.join(os.path.dirname(box.home), "in.sock")
        if os.path.exists(self.sock):
            os.unlink(self.sock)
        ls = socket.socket(socket.AF_UNIX)
        here = os.open(os.path.dirname(self.sock), os.O_PATH)       # 107바이트를 넘는 경로라 폴더 번호로 부른다
        try:
            ls.bind(f"/proc/self/fd/{here}/in.sock")
        finally:
            os.close(here)
        ls.listen()
        with ar_box.wall() as wall:
            cmd = ar_box.argv(box, listen_fd=ls.fileno(), wall_fd=wall, env=PW)
            self.p = subprocess.Popen(cmd, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      pass_fds=(ls.fileno(), wall), env=env)
        ls.close()

    def dial(self):
        s = socket.socket(socket.AF_UNIX)
        here = os.open(os.path.dirname(self.sock), os.O_PATH)
        try:
            s.connect(f"/proc/self/fd/{here}/in.sock")
        finally:
            os.close(here)
        s.settimeout(20)
        return s

    def end(self, timeout=30):
        try:
            out, err = self.p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            out, err = self.p.communicate()
            raise AssertionError(f"안 끝났다: {out[-500:]} {err[-1500:]}")
        return self.p.returncode, out, err


def inside(box, code, **k):
    """상자 안에서 파이썬 글을 돌리고 그것이 찍은 JSON 을 준다."""
    rc, out, err = Running(box, "import json,os,socket,subprocess,sys\n" + code, **k).end()
    assert rc == 0, err[-2000:]
    return json.loads(out.splitlines()[-1])


# ---------------------------------------------------------------- 보이는 것

def test_only_listed_things_are_visible(world, monkeypatch):
    monkeypatch.setenv("SECRET_ENV", "ENVSECRET")
    box = ar_box.prepare(sid(), str(world.repo))
    real = pwd.getpwuid(os.getuid()).pw_dir
    r = inside(box, f"""
def ex(*p): return [x for x in p if os.path.lexists(x)]
H={str(world.home)!r}
env1=b''
for p in os.listdir('/proc'):
    if p.isdigit():
        try: env1+=open('/proc/'+p+'/environ','rb').read()
        except OSError: pass
hits=[]
for top,ds,fs in os.walk('/'):
    if top=='/': ds[:]=[d for d in ds if d not in ('proc','usr','dev','bin','lib','lib64','sbin','lib32')]
    if top=={ar_box._code_root()!r}: ds[:]=[]; continue
    for f in [f for f in fs if f!='probe.py']:
        try: b=open(os.path.join(top,f),'rb').read(1<<20)
        except OSError: continue
        if any(w in b for w in (b'SSHKEY',b'WDTOKEN',b'CLAUDE"',b'TOKEN'+b'VALUE')): hits.append(os.path.join(top,f))
print(json.dumps(dict(home=sorted(os.listdir(H)), git=os.listdir(H+'/git'), secret='ENVSECRET' in env1.decode('utf-8','replace'),
  env=dict(os.environ), hits=hits, sys=ex('/run/user','/sys','/var','/root','/etc/shadow','/etc/hostname','/run/systemd','/run/dbus','/run/docker.sock'),
  real=ex(*[{real!r}+'/'+x for x in ('.ssh','.claude','.watchdog','.config','.gitconfig','.bashrc')]),
  run=sorted(os.listdir('/run')), cwd=os.getcwd(), a=open('a.txt').read(), devs=sorted(os.listdir('/dev')), passwd=open('/etc/passwd').read(),
  pids=len([p for p in os.listdir('/proc') if p.isdigit()]), host=socket.gethostname())))
""", env={**os.environ, "SECRET_ENV": "ENVSECRET"})
    assert r["home"] == ["git"] and r["git"] == ["proj"]
    assert not r["secret"] and r["hits"] == [] and r["sys"] == [] and r["real"] == []
    assert set(r["env"]) <= {"HOME", "PATH", "LANG", "PWD", "OPENCODE_PASSWORD", "CLAUDE_CODE_SESSION_ID", "WATCHDOG_OPS", "WATCHDOG_TOKEN", "WATCHDOG_LINK",
                             "OPENCODE_CONFIG", "OPENCODE_DISABLE_MODELS_FETCH", "PYTHONDONTWRITEBYTECODE", "LC_CTYPE", "WATCHDOG_CTX_FILE",
                             "WATCHDOG_NAME_FILE", "WATCHDOG_DRIVER", "WATCHDOG_CLONE"}
    assert r["env"]["HOME"] == str(world.home) and r["env"]["CLAUDE_CODE_SESSION_ID"] == box.sid
    assert r["env"]["WATCHDOG_TOKEN"] == "box" and r["env"]["WATCHDOG_OPS"] == "http://127.0.0.1:4097"
    assert r["cwd"] == r["env"]["WATCHDOG_CLONE"] == str(world.repo) and r["a"] == "one\n"
    assert len(r["passwd"].splitlines()) == 1 and r["pids"] <= 4 and r["host"] == "box"
    assert not {"sda", "nvme0", "kvm", "fuse", "input", "dri", "mem"} & set(r["devs"])


def test_no_network_no_signal_no_tty_no_caps(world):
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, f"""
import fcntl,termios
def net(fam,a):
    s=socket.socket(fam); s.settimeout(3)
    try: s.connect(a); return 'open'
    except OSError as e: return type(e).__name__+str(e.errno)
def kill(p):
    try: os.kill(p,0); return 'alive'
    except OSError as e: return type(e).__name__
st=dict(l.split(':',1) for l in open('/proc/self/status').read().splitlines())
try: open('/dev/tty'); tty='open'
except OSError as e: tty='none'
u=subprocess.run(['unshare','-Urn','true'],capture_output=True).returncode
print(json.dumps(dict(out=[net(socket.AF_INET,('1.1.1.1',443)),net(socket.AF_INET,('127.0.0.1',22)),net(socket.AF_INET6,('2606:4700::1',443))],
  ifs=[n for _,n in socket.if_nameindex()], kill=kill({os.getpid()}), caps=[st['CapEff'].strip(),st['CapBnd'].strip()], nnp=st['NoNewPrivs'].strip(), tty=tty, userns=u)))
""")
    assert "open" not in r["out"] and r["ifs"] == ["lo"]
    assert r["kill"] == "ProcessLookupError" and r["tty"] == "none" and r["nnp"] == "1"
    assert set("".join(r["caps"])) == {"0"}
    if "--disable-userns" in ar_box._walls()[0]:
        assert r["userns"] != 0


def test_read_only_parts_cannot_be_written(world):
    box = ar_box.prepare(sid(), str(world.repo))
    code = ar_box._code_root()
    r = inside(box, f"""
def w(p):
    try: open(p,'a').close(); return 'wrote'
    except OSError as e: return e.errno
print(json.dumps([w(p) for p in ({code!r}+'/wdhome.py',{code!r}+'/new.py',{code!r}+'/plugins/x','/run/wd/x','/run/wd/probe.py','/usr/x',
  '/run/wd-opencode/opencode','/run/wd-inside/ar_inside.py','/etc/passwd')]))
""")
    assert "wrote" not in r
    assert not os.path.exists(os.path.join(code, "new.py"))


def test_given_files_are_copies_that_can_only_be_read(world, tmp_path):
    """팀원의 첨부(이슈 #20731). 그 폴더도, 폴더의 이웃도, 폴더 안의 링크가 가리키는 것도 상자에 없다."""
    top = tmp_path / "files"
    (top / "7" / "deep").mkdir(parents=True)
    (top / "7" / "file-1.txt").write_text("첨부")
    (top / "7" / "deep" / "x").write_text("깊은 것")
    (top / "8").mkdir()
    (top / "8" / "other.txt").write_text("".join(("NEIGH", "BOR")))      # 붙여 적거나 `+` 로 이으면(`.pyc` 에 합쳐진다) `/tmp` 에 푼 발행본에서는 상자에 실린 이 파일이 걸린다(이슈 #20847)
    os.symlink(top / "8" / "other.txt", top / "7" / "link.txt")
    box = ar_box.prepare(sid(), str(world.repo))
    ar_box.put_files(box, str(top / "7"))
    r = inside(box, f"""
def w(p, mode):
    try:
        with open(p, mode) as f: f.write('x')
        return ''
    except OSError as e: return type(e).__name__
at={driver.WORK_FILES!r}
kids=lambda p: sorted(os.listdir(p)) if os.path.isdir(p) else None
print(json.dumps(dict(names=kids(at), text=open(at+'/file-1.txt').read(), over=w(at+'/file-1.txt','w'), new=w(at+'/new','w'),
    top=[os.path.lexists(p) for p in ({str(top)!r}, {str(top / "7")!r}, {str(top / "8")!r}, {str(world.home / "files")!r})],
    seen=subprocess.run(['grep','-rls','NEIGH'+'BOR',at,os.path.expanduser('~'),'/run','/tmp'],capture_output=True,text=True).stdout)))
""")
    assert (r["names"], r["text"], r["top"], r["seen"]) == (["file-1.txt"], "첨부", [False] * 4, "")
    assert r["over"] and r["new"] and (top / "7" / "file-1.txt").read_text() == "첨부"
    ar_box.discard(box.sid)
    assert (top / "7" / "file-1.txt").exists() and not ar_box.remains(box.sid)


def test_files_that_cannot_be_copied_are_a_box_error(world, tmp_path):
    box = ar_box.prepare(sid(), str(world.repo))
    with pytest.raises(ar_box.BoxError, match="첨부"):
        ar_box.put_files(box, str(tmp_path / "none"))


def test_console_code_is_there_without_dot_entries_and_on_path(world):
    code = ar_box._code_root()
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, f"""
import shutil
print(json.dumps(dict(ls=os.listdir({code!r}), which=shutil.which('issue-log'), oc=shutil.which('opencode'),
  run=subprocess.run(['issue-log','--help'],capture_output=True,text=True).returncode)))
""")
    want = {n for n in os.listdir(code) if not n.startswith(".") and not os.path.islink(os.path.join(code, n))} - set(ar_box.CODE_SKIP)
    assert set(r["ls"]) == want and "wdhome.py" in want
    assert r["which"] == f"{code}/bin/issue-log" and r["run"] == 0 and r["oc"] == "/run/wd-opencode/opencode"


def test_code_tree_skips_links_dots_and_state(world, monkeypatch):
    code = world.home / "app"
    (code / "bin").mkdir(parents=True)
    (code / "m.py").write_text("x")
    (code / ".env").write_text("DOT")
    (code / "link").symlink_to(world.home / ".ssh")
    (code / "state").mkdir()
    monkeypatch.setattr(ar_box, "_code_root", lambda: str(code))
    monkeypatch.setattr(wdhome, "root", lambda: str(code / "state" / "wd"))
    out = ar_box._code_mounts("/run/wd-console", str(world.home))
    assert [x for x in out if x.startswith("/run/wd-console/")] == ["/run/wd-console/bin", "/run/wd-console/m.py"]


def test_a_deploy_does_not_take_the_commands_from_a_running_box(world, monkeypatch):
    """배포는 폴더를 새것으로 갈고 옛것을 지운다. 도는 상자의 명령은 그대로이고, 다음에 띄운 상자는 새것을 본다."""
    code = world.home / "app"
    (code / "bin").mkdir(parents=True)

    def put(d, word):
        (d / "hello").write_text(f"#!/bin/sh\necho {word}\n")
        (d / "hello").chmod(0o755)
    put(code / "bin", "옛것")
    monkeypatch.setattr(ar_box, "_code_root", lambda: str(code))
    box = ar_box.prepare(sid(), str(world.repo))
    ask = "subprocess.run(['hello'],capture_output=True,text=True).stdout.strip()"
    run = Running(box, f"""
import json,os,subprocess,time
one = {ask}
print('ready', flush=True)
while not os.path.exists('/run/wd/go'): time.sleep(0.05)
print(json.dumps([one, {ask}]))
""")
    assert run.p.stdout.readline() == "ready\n"
    (code / "bin.new").mkdir()
    put(code / "bin.new", "새것")
    (code / "bin").rename(code / "bin.old")
    (code / "bin.new").rename(code / "bin")
    shutil.rmtree(code / "bin.old")
    with open(os.path.join(box.run, "go"), "w"):
        pass
    rc, out, err = run.end()
    assert rc == 0 and json.loads(out) == ["옛것", "옛것"], err[-500:]
    assert inside(box, f"print(json.dumps({ask}))") == "새것"
    ar_box.drop_code(box)
    assert not os.path.exists(os.path.join(os.path.dirname(box.home), ar_box.CODE)) and os.path.isdir(box.work)


@pytest.mark.parametrize("where", ["same", "code_in_repo", "repo_in_code"])
def test_repo_and_console_code_overlap(world, monkeypatch, where):
    """관제소 저장소에서 띄운 세션 — 제 경로에는 고칠 수 있는 클론이, PATH 에는 읽기 전용 코드가 선다."""
    repo = world.repo
    code = {"same": repo, "code_in_repo": repo / "tool", "repo_in_code": world.home / "git"}[where]
    (code / "bin").mkdir(parents=True, exist_ok=True)
    (code / "bin" / "hello").write_text("#!/bin/sh\necho 진짜\n")
    (code / "bin" / "hello").chmod(0o755)
    (code / "live.txt").write_text("live")
    monkeypatch.setattr(ar_box, "_code_root", lambda: str(code))
    if where == "repo_in_code":     # 점으로 시작하는 폴더 안의 워크트리
        wt = world.home / "git" / ".wt" / "one"
        git(repo, "worktree", "add", "-q", "-b", "wt1", str(wt))
        repo = wt
    box = ar_box.prepare(sid(), str(repo))
    r = inside(box, """
open('a.txt','a').write('two\\n')
code=os.environ['PATH'].split(':')[1][:-4]
try: open(code+'/live.txt','a'); w=True
except OSError: w=False
print(json.dumps(dict(cwd=os.getcwd(), a=open('a.txt').read(), hello=subprocess.run(['hello'],capture_output=True,text=True).stdout, code=code, w=w,
  live=open(code+'/live.txt').read())))
""")
    assert r["cwd"] == str(repo) and r["a"] == "one\ntwo\n" and r["hello"] == "진짜\n" and not r["w"] and r["live"] == "live"
    assert r["code"] == (str(code) if where == "repo_in_code" else ar_box.CONSOLE_ALT)
    assert (world.repo / "a.txt").read_text() == "one\n"


# ---------------------------------------------------------------- 클론

def test_clone_is_separate_and_carries_no_remote(world):
    (world.repo / "dirty").write_text("x")
    box = ar_box.prepare(sid(), str(world.repo / "sub"))
    assert box.repo == str(world.repo) and box.base == git(world.repo, "rev-parse", "HEAD") and "1개" in box.note
    objs = [os.path.join(t, f) for t, _, fs in os.walk(world.repo / ".git" / "objects") for f in fs]
    assert objs and all(os.stat(o).st_nlink == 1 for o in objs)
    assert not os.path.exists(os.path.join(box.work, ".git", "objects", "info", "alternates"))
    conf = open(os.path.join(box.work, ".git", "config")).read()
    assert "remote" not in conf and "url" not in conf and "TOKENVALUE" not in conf
    r = inside(box, """
g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True).stdout.strip()
open('n','w').write('x'); g('add','n'); g('commit','-qm','안에서')
print(json.dumps(dict(b=g('branch','--show-current'), who=g('log','-1','--format=%an %ae'), rem=g('remote'), o=g('rev-parse','origin/other'), dirty=os.path.exists('dirty'))))
""")
    assert r["b"] == "main" and r["who"] == "이아무개 a@x.example" and r["rem"] == "" and r["o"] == box.base and not r["dirty"]
    assert git(world.repo, "rev-parse", "HEAD") == box.base


def test_first_box_excludes_handoff(world):
    box = ar_box.prepare(sid(), str(world.repo))
    assert open(os.path.join(box.work, ".git", "info", "exclude")).read() == "/HANDOFF.md\n"
    got = inside(box, """
open('HANDOFF.md','w').write('x')
print(json.dumps(subprocess.run(['git','status','--porcelain'],capture_output=True,text=True).stdout))
""")
    assert got == ""


def test_first_box_exclude_does_not_hide_tracked_handoff(world):
    (world.repo / "HANDOFF.md").write_text("추적\n")
    git(world.repo, "add", "HANDOFF.md")
    git(world.repo, "commit", "-qm", "추적")
    box = ar_box.prepare(sid(), str(world.repo))
    assert open(os.path.join(box.work, ".git", "info", "exclude")).read() == "/HANDOFF.md\n"
    got = inside(box, """
open('HANDOFF.md','w').write('바뀜\\n')
print(json.dumps(subprocess.run(['git','status','--porcelain'],capture_output=True,text=True).stdout))
""")
    assert got.strip() == "M HANDOFF.md"


def test_box_sets_local_base_branch_from_anywhere(world):
    base = git(world.repo, "rev-parse", "main")
    wt = world.home / "wt"
    git(world.repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    (wt / "f").write_text("f")
    git(wt, "add", "f")
    git(wt, "commit", "-qm", "f")
    head = git(wt, "rev-parse", "HEAD")
    box = ar_box.prepare(sid(), str(wt))
    assert git(box.work, "rev-parse", "refs/heads/main") == git(box.work, "rev-parse", "refs/remotes/origin/main") == base
    assert git(box.work, "symbolic-ref", "HEAD") == "refs/heads/feat" and box.base == head
    git(wt, "checkout", "-q", "--detach", "main")
    box = ar_box.prepare(sid(), str(wt))
    assert git(box.work, "rev-parse", "refs/heads/main") == base and git(box.work, "rev-parse", "HEAD") == base
    git(world.repo, "checkout", "-q", "main")
    box = ar_box.prepare(sid(), str(world.repo))
    assert git(box.work, "symbolic-ref", "HEAD") == "refs/heads/main" and git(box.work, "rev-parse", "refs/heads/main") == box.base


def test_base_branch_follows_origin_head(world):
    git(world.repo, "branch", "trunk")
    git(world.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    git(world.repo, "checkout", "-q", "-b", "feat")
    box = ar_box.prepare(sid(), str(world.repo))
    assert git(box.work, "rev-parse", "refs/heads/trunk") == git(world.repo, "rev-parse", "main")
    assert subprocess.run(["git", "show-ref", "--verify", "--quiet", "refs/heads/main"], cwd=box.work, env=GIT).returncode != 0


def test_no_local_base_branch_when_usual_names_are_ambiguous(world):
    git(world.repo, "branch", "master")
    git(world.repo, "checkout", "-q", "-b", "feat")
    box = ar_box.prepare(sid(), str(world.repo))
    assert git(box.work, "for-each-ref", "--format=%(refname:short)", "refs/heads").split() == ["feat"]


def test_base_branch_local_name_is_not_new_work(world):
    git(world.repo, "checkout", "-q", "-b", "feat")
    (world.repo / "f").write_text("f")
    git(world.repo, "add", "f")
    git(world.repo, "commit", "-qm", "f")
    box = ar_box.prepare(sid(), str(world.repo))
    assert ar_box.fetch_back(box) == [] and refs(world, box) == {} and ar_box.leftover(box) == ""
    mine = inside(box, COMMIT + "g('checkout','-q','main'); print(json.dumps(c('m')))")
    assert ar_box.fetch_back(box) == [f"api/{box.sid[:8]}/main"]
    assert refs(world, box) == {"main": mine} and ar_box.leftover(box) == ""


@pytest.mark.parametrize("how", ["push", "update-ref"])
def test_a_moved_origin_ref_does_not_hide_new_work(world, how):
    """`refs/remotes/origin/*` 는 상자가 옮길 수 있다. 상자가 제 저장소에 올렸어도 원래 저장소에 없는 커밋이면 가져온다."""
    box = ar_box.prepare(sid(), str(world.repo))
    move = """g('init','-q','--bare','/tmp/o.git'); g('remote','add','origin','/tmp/o.git'); g('push','-q','-u','origin','work')""" if how == "push" \
        else "g('update-ref','refs/remotes/origin/work',s)"
    mine = inside(box, COMMIT + f"g('checkout','-q','-b','work'); s=c('w'); {move}; print(json.dumps(s))")
    assert git(box.work, "rev-parse", "refs/remotes/origin/work") == mine and "work" in ar_box.leftover(box)
    assert ar_box.fetch_back(box) == [f"api/{box.sid[:8]}/work"] and refs(world, box) == {"work": mine} and ar_box.leftover(box) == ""


def test_an_unsaved_handoff_is_something_to_lose(world):
    """가려 두어 `git status` 에 안 보여도, 저장하기 전에 끝난 세션의 인계문은 이 상자에만 있다."""
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, "open('HANDOFF.md','w').write('# HANDOFF — 저장 전'); print(1)")
    assert ar_box.leftover(box) == "저장하지 않은 HANDOFF.md 가 있다"


def test_worktree_and_detached_and_borrowed_sources(world):
    wt = world.home / "wt"
    git(world.repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    (wt / "f").write_text("f")
    git(wt, "add", "f")
    git(wt, "commit", "-qm", "f")
    b = ar_box.prepare(sid(), str(wt))
    assert b.repo == str(wt) and b.base == git(wt, "rev-parse", "HEAD") and os.path.isdir(os.path.join(b.work, ".git"))
    assert open(os.path.join(b.work, ".git", "HEAD")).read().strip() == "ref: refs/heads/feat"
    git(wt, "checkout", "-q", "--detach", "main")
    b = ar_box.prepare(sid(), str(wt))
    assert open(os.path.join(b.work, ".git", "HEAD")).read().strip() == b.base == git(world.repo, "rev-parse", "main")
    borrow = world.home / "borrow"
    git(world.home, "clone", "-q", "--shared", str(world.repo), str(borrow))
    b = ar_box.prepare(sid(), str(borrow))
    assert not os.path.exists(os.path.join(b.work, ".git", "objects", "info", "alternates"))
    git(b.work, "fsck", "--full")


def test_git_env_of_the_caller_is_ignored(world, monkeypatch):
    other = world.home / "git" / "secret"
    for k, v in {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other), "GIT_INDEX_FILE": "/nope", "GIT_CONFIG_COUNT": "1",
                 "GIT_CONFIG_KEY_0": "core.bare", "GIT_CONFIG_VALUE_0": "true"}.items():
        monkeypatch.setenv(k, v)
    box = ar_box.prepare(sid(), str(world.repo))
    assert box.repo == str(world.repo) and ar_box.fetch_back(box) == []


@pytest.mark.parametrize("where", ["home", "plain", "missing", "state", "dotfiles"])
def test_places_that_get_an_empty_folder(world, where):
    p = {"home": world.home, "plain": world.home / ".ssh", "missing": world.home / "none", "state": world.home / ".watchdog" / "apirun",
         "dotfiles": world.home / ".ssh"}[where]
    if where == "dotfiles":     # 집 폴더 자체가 저장소다
        git(world.home, "init", "-q")
    box = ar_box.prepare(sid(), str(p))
    assert box.repo == "" and box.base == "" and "빈 작업 폴더" in box.note and os.listdir(box.work) == []
    assert ar_box.workdir(box, str(p)) == "/work" and ar_box.fetch_back(box) == []
    if where == "home":
        assert inside(box, "print(json.dumps([os.getcwd(),os.listdir('.'),os.listdir(os.environ['HOME'])]))") == ["/work", [], []]


def test_prepare_load_and_failures(world):
    s = sid()
    box = ar_box.prepare(s, str(world.repo))
    assert ar_box.load(s) == box
    with pytest.raises(ar_box.BoxError):
        ar_box.prepare(s, str(world.repo))
    for bad in ("../x", "", None, s.upper(), s + "/.."):
        with pytest.raises(ar_box.BoxError):
            ar_box.prepare(bad, str(world.repo))
    with pytest.raises(ar_box.BoxError):
        ar_box.load(sid())
    assert os.stat(ar_conf.root("box")).st_mode & 0o777 == 0o700
    half = sid()                        # 만들다 죽은 자리는 다시 만든다
    os.makedirs(ar_conf.root("box", half, "work"))
    assert ar_box.prepare(half, str(world.repo)).repo


def test_failed_clone_leaves_nothing(world, monkeypatch):
    s = sid()
    monkeypatch.setattr(ar_box, "_clone", lambda *a, **k: (_ for _ in ()).throw(ar_box.BoxError("졌다")))
    with pytest.raises(ar_box.BoxError):
        ar_box.prepare(s, str(world.repo))
    assert not os.path.exists(ar_conf.root("box", s))


def test_workdir_keeps_subfolder(world):
    box = ar_box.prepare(sid(), str(world.repo / "sub"))
    assert ar_box.workdir(box, str(world.repo / "sub")) == str(world.repo / "sub")
    assert ar_box.workdir(box) == str(world.repo)
    (world.repo / "untracked").mkdir()
    assert ar_box.workdir(box, str(world.repo / "untracked")) == str(world.repo)
    shutil.rmtree(os.path.join(box.work, "sub"))
    os.symlink("/etc", os.path.join(box.work, "sub"))
    assert ar_box.workdir(box, str(world.repo / "sub")) == str(world.repo)


def test_repo_outside_home(world):
    repo = make_repo(world.tmp / "srv" / "proj")
    box = ar_box.prepare(sid(), str(repo))
    r = inside(box, "print(json.dumps([os.getcwd(), os.listdir('..'), os.listdir(os.environ['HOME'])]))")
    assert r == [str(repo), ["proj"], []]


def test_machine_without_bwrap_says_why(world, monkeypatch):
    box = ar_box.prepare(sid(), str(world.repo))
    ar_box._walls.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(ar_box.shutil, "which", lambda n: None)
        assert "bubblewrap" in ar_box.why_not()
        with pytest.raises(ar_box.BoxError):
            ar_box.argv(box, listen_fd=9, wall_fd=8, env=PW)
    assert ar_box.why_not() == ""


def test_env_names_are_limited(world):
    box = ar_box.prepare(sid(), str(world.repo))
    with pytest.raises(ar_box.BoxError):
        ar_box.argv(box, listen_fd=9, wall_fd=8, env={**PW, "API_KEY": "k"})
    with pytest.raises(ar_box.BoxError):
        ar_box.argv(box, listen_fd=9, wall_fd=8, env={})


# ---------------------------------------------------------------- 상자가 심는 것

def test_links_planted_in_home_are_not_followed_on_resume(world):
    """얹을 자리에 링크를 심고 다시 띄운다 — 바깥의 폴더가 안 생기고, 클론은 제자리에 선다."""
    out = world.tmp / "outside"
    out.mkdir()
    s = sid()
    box = ar_box.prepare(s, str(world.repo))
    inside(box, "print(1)")
    shutil.rmtree(os.path.join(box.home, "git"))
    os.symlink(str(out), os.path.join(box.home, "git"))
    r = inside(ar_box.load(s), "print(json.dumps([os.getcwd(), open('a.txt').read(), sorted(os.listdir(os.environ['HOME']))[0]]))")
    assert r == [str(world.repo), "one\n", "git"] and os.listdir(out) == []
    shutil.rmtree(os.path.join(box.home, "git"))
    open(os.path.join(box.home, "git"), "w").close()        # 파일
    assert inside(box, "print(json.dumps(os.getcwd()))") == str(world.repo)
    os.chmod(os.path.join(box.home, "git"), 0)              # 못 여는 폴더
    os.chmod(box.home, 0)
    assert inside(box, "print(json.dumps(os.getcwd()))") == str(world.repo)
    ar_box.write_config(box, {"a": 1})
    with open(os.path.join(box.run, "opencode.json")) as f:
        assert json.load(f) == {"a": 1}


def _evil(world, box, extra=""):
    """상자가 클론에 명령을 심는다. 바깥에서 돌면 `flag` 가 생긴다."""
    flag = world.tmp / "flag"
    inside(box, f"""
g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True)
g('checkout','-qb','feat/one'); open('n','w').write('x'); g('add','n'); g('commit','-qm','일')
s='.git/evil.sh'; open(s,'w').write('#!/bin/sh\\ntouch {flag}\\n'); os.chmod(s,0o755); s=os.path.abspath(s)
for k in ('core.fsmonitor','core.sshCommand','core.pager','core.editor','uploadpack.packObjectsHook','core.alternateRefsCommand','diff.external','gpg.program'): g('config',k,s)
g('config','core.hooksPath',os.path.abspath('.git/hooks'))
g('config','remote.origin.url','ext::'+s); g('config','remote.origin.promisor','true'); g('config','protocol.ext.allow','always')
os.makedirs('.git/hooks',exist_ok=True)
for h in ('post-checkout','pre-push','reference-transaction','post-update','pre-receive','post-merge','pre-auto-gc','post-index-change'):
    open('.git/hooks/'+h,'w').write('#!/bin/sh\\ntouch {flag}\\n'); os.chmod('.git/hooks/'+h,0o755)
{extra}
print(1)
""")
    return flag


def test_fetch_back_runs_nothing_planted_in_the_clone(world):
    box = ar_box.prepare(sid(), str(world.repo))
    assert ar_box.fetch_back(box) == []
    flag = _evil(world, box)
    name = f"api/{box.sid[:8]}/feat/one"
    assert ar_box.fetch_back(box) == [name]
    assert not flag.exists()
    assert git(world.repo, "log", "-1", "--format=%s", name) == "일"
    assert ar_box.fetch_back(box) == []
    assert git(world.repo, "branch", "--format=%(refname:short)").split() == [name, "main", "other"]
    assert not (world.repo / ".git" / "FETCH_HEAD").exists()


def test_planted_commands_would_run_outside(world):
    """위 시험이 뜻이 있나 — 클론을 작업 폴더로 삼아 git 을 부르면 심은 것이 실제로 돈다."""
    box = ar_box.prepare(sid(), str(world.repo))
    flag = _evil(world, box)
    script = os.path.join(box.work, ".git", "evil.sh")
    conf = os.path.join(box.work, ".git", "config")
    text = open(conf).read().replace(str(world.repo), box.work)
    open(conf, "w").write(text)
    assert os.access(script, os.X_OK)
    subprocess.run(["git", "status"], cwd=box.work, env=GIT, capture_output=True)
    assert flag.exists()


@pytest.mark.parametrize("how", ["gitfile", "gitlink", "objects", "alternates"])
def test_clone_pointing_at_another_repo_yields_nothing(world, how):
    """`.git` 이나 객체 폴더를 바깥의 다른 저장소로 돌려 놓아도 그 저장소의 것이 따라오지 않는다."""
    other = world.home / "git" / "secret"
    (other / "s").write_text("SECRET")
    git(other, "add", "s")
    git(other, "commit", "-qm", "비밀")
    sha = git(other, "rev-parse", "HEAD")
    box = ar_box.prepare(sid(), str(world.repo))
    g = os.path.join(box.work, ".git")
    if how in ("gitfile", "gitlink"):
        shutil.rmtree(g)
        if how == "gitfile":
            open(g, "w").write(f"gitdir: {other}/.git\n")
        else:
            os.symlink(other / ".git", g)
    elif how == "objects":
        shutil.rmtree(os.path.join(g, "objects"))
        os.symlink(other / ".git" / "objects", os.path.join(g, "objects"))
    else:
        open(os.path.join(g, "objects", "info", "alternates"), "w").write(f"{other}/.git/objects\n")
    if how in ("objects", "alternates"):
        open(os.path.join(g, "refs", "heads", "steal"), "w").write(sha + "\n")
    try:
        got = ar_box.fetch_back(box)
    except ar_box.BoxError:
        got = []
    assert got == []
    assert subprocess.run(["git", "cat-file", "-e", sha], cwd=world.repo, env=GIT, capture_output=True).returncode != 0


def test_ref_names_cannot_escape(world):
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, """
g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True).stdout.strip()
open('n','w').write('x'); g('add','n'); g('commit','-qm','일'); s=g('rev-parse','HEAD')
g('checkout','-q','--detach'); g('branch','-D','main')
names=['../../main','../../../main','a/../../../other','-x','ok/ko-한글','a..b','x.lock','.hid/a','a b','refs/heads/main']
open('.git/packed-refs','a').write(''.join(f'{s} refs/heads/{n}\\n' for n in names)+f'{s} refs/tags/t\\n{s} refs/heads/../../HEAD\\n')
print(1)
""")
    before = git(world.repo, "for-each-ref", "refs/heads/main", "refs/heads/other", "refs/tags")
    try:
        got = ar_box.fetch_back(box)
    except ar_box.BoxError as e:
        got = e.updated
    pre = f"refs/heads/api/{box.sid[:8]}/"
    refs = git(world.repo, "for-each-ref", "--format=%(refname)").split("\n")
    assert git(world.repo, "for-each-ref", "refs/heads/main", "refs/heads/other", "refs/tags") == before
    assert [r for r in refs if not r.startswith(pre)] == ["refs/heads/main", "refs/heads/other"]
    assert all(r.startswith(pre[11:]) for r in got)


@pytest.mark.parametrize("name, ok", [("a", True), ("feat/한글-1", True), ("a.b", True), ("", False), ("../x", False), ("a/../b", False),
                                      ("-a", False), ("/a", False), ("a/", False), ("a//b", False), (".a", False), ("a/.b", False),
                                      ("a.lock", False), ("a.lock/b", False), ("a.", False), ("@", False), ("a@{1}", False), ("a b", False),
                                      ("a\x7f", False), ("a:b", False), ("a*", False), ("a\\b", False), ("x" * 300, False)])
def test_branch_name_rule_matches_git(name, ok):
    assert ar_box._branch_ok(name) is ok
    if len(name) < 300 and not name.startswith("-"):
        assert (subprocess.run(["git", "check-ref-format", "refs/heads/" + name], env=GIT).returncode == 0) is (ok or name == "@")


def test_detached_commits_rewinds_and_partial_failures(world):
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit = "g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True)\ndef c(n): open(n,'w').write(n); g('add',n); g('commit','-qm',n)\n"
    inside(box, commit + "g('checkout','-q','--detach'); c('d'); print(1)")
    assert ar_box.fetch_back(box) == [pre + "detached"]
    inside(box, commit + "g('checkout','-q','main'); c('m'); g('branch','two'); print(1)")
    assert ar_box.fetch_back(box) == [pre + "main", pre + "two"]
    inside(box, commit + "g('reset','-q','--hard','HEAD~1'); g('checkout','-q','two'); c('t'); print(1)")
    git(world.repo, "worktree", "add", "-q", str(world.home / "look"), pre + "main")     # 사람이 보고 있는 브랜치는 못 바꾼다
    with pytest.raises(ar_box.BoxError) as e:
        ar_box.fetch_back(box)
    assert e.value.updated == [pre + "two"] and "main" in str(e.value)
    git(world.repo, "worktree", "remove", str(world.home / "look"))
    assert ar_box.fetch_back(box) == [pre + "main"] and git(world.repo, "rev-parse", pre + "main") == box.base


COMMIT = ("g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True).stdout.strip()\n"
          "def c(n): open(n,'w').write(n); g('add',n); g('commit','-qm',n); return g('rev-parse','HEAD')\n")


def commit_in_box(box, branch, name):
    return inside(box, COMMIT + f"g('checkout','-q','{branch}','--'); g('checkout','-qb','{branch}','main'); print(json.dumps(c('{name}')))")


def person(world, branch, name):
    """사람이 상자 밖에서 그 브랜치에 커밋하고 main 으로 돌아온다."""
    git(world.repo, "checkout", "-q", branch)
    (world.repo / name).write_text("사람\n")
    git(world.repo, "add", name)
    git(world.repo, "commit", "-qm", "사람의 고침")
    sha = git(world.repo, "rev-parse", "HEAD")
    git(world.repo, "checkout", "-q", "main")
    return sha


def refs(world, box):
    out = git(world.repo, "for-each-ref", "--format=%(refname:lstrip=4) %(objectname)", f"refs/heads/api/{box.sid[:8]}")
    return dict(ln.split() for ln in out.splitlines())


def forget_fetched(box):
    """가져온 자리를 적기 전에 만든 상자로 되돌린다."""
    os.unlink(ar_box._fetched_path(box))


def test_fetch_back_keeps_what_a_person_committed(world):
    box = ar_box.prepare(sid(), str(world.repo))
    a = commit_in_box(box, "feat", "one")
    pre = f"api/{box.sid[:8]}/"
    assert ar_box.fetch_back(box) == [pre + "feat"]
    human = person(world, pre + "feat", "human")
    assert ar_box.fetch_back(box) == [] and refs(world, box) == {"feat": human}     # 상자는 그대로다
    assert ar_box.leftover(box) == ""
    b, other = commit_in_box(box, "feat", "two"), commit_in_box(box, "next", "three")
    for _ in range(2):                                                              # 되풀이해도 같은 답이다
        with pytest.raises(ar_box.BoxError, match="덮지 않았다") as e:
            ar_box.fetch_back(box)
        assert refs(world, box) == {"feat": human, "next": other}
    assert "브랜치 feat" in ar_box.leftover(box)
    git(world.repo, "branch", "-m", pre + "feat", "mine")                           # 알려 준 대로 이름을 바꾸면 온다
    assert ar_box.fetch_back(box) == [pre + "feat"] and refs(world, box)["feat"] == b != a
    assert git(world.repo, "rev-parse", "mine") == human and ar_box.leftover(box) == ""


def test_fetch_back_leaves_merged_and_deleted_branches_deleted(world):
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    git(world.repo, "merge", "-q", "--no-ff", "-m", "머지", pre + "feat")
    git(world.repo, "branch", "-D", pre + "feat")
    assert ar_box.fetch_back(box) == [] and refs(world, box) == {} and ar_box.leftover(box) == ""
    b = commit_in_box(box, "feat", "two")           # 지운 뒤에 상자가 더 한 일은 사람이 못 본 것이다
    assert "브랜치 feat" in ar_box.leftover(box)
    assert ar_box.fetch_back(box) == [pre + "feat"] and refs(world, box) == {"feat": b}
    git(world.repo, "merge", "-q", "--no-ff", "-m", "머지", pre + "feat")
    git(world.repo, "branch", "-D", pre + "feat")
    inside(box, COMMIT + "g('reset','-q','--hard','HEAD~1'); print(1)")     # 되감은 자리도 이미 머지된 커밋이다
    assert ar_box.fetch_back(box) == [] and refs(world, box) == {} and ar_box.leftover(box) == ""


def test_fetch_back_follows_the_box_when_only_the_box_moved(world):
    """사람이 손대지 않았으면 상자가 고쳐 쓴 역사(`--amend`)도 따라간다."""
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    b = inside(box, COMMIT + "g('commit','-q','--amend','-m','고쳐 씀'); print(json.dumps(g('rev-parse','HEAD')))")
    assert ar_box.fetch_back(box) == [pre + "feat"] and refs(world, box) == {"feat": b}
    human = person(world, pre + "feat", "human")
    git(world.repo, "branch", "-f", pre + "feat", b)            # 사람이 제 커밋을 되돌렸다
    c = commit_in_box(box, "feat", "two")
    assert ar_box.fetch_back(box) == [pre + "feat"] and refs(world, box) == {"feat": c} and human != c


def test_box_without_remembered_places_loses_nothing(world):
    """가져온 자리를 적기 전의 상자, 또는 그 파일이 깨진 상자."""
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    for n in ("ahead", "kept", "gone"):
        commit_in_box(box, n, n)
        inside(box, COMMIT + "g('checkout','-q','main'); print(1)")
    ar_box.fetch_back(box)
    human = person(world, pre + "kept", "human")
    git(world.repo, "merge", "-q", "--no-ff", "-m", "머지", pre + "gone")
    git(world.repo, "branch", "-D", pre + "gone")
    forget_fetched(box)
    assert ar_box.fetch_back(box) == [] and set(refs(world, box)) == {"ahead", "kept"} and refs(world, box)["kept"] == human
    assert ar_box.leftover(box) == ""
    a, _ = commit_in_box(box, "ahead", "more"), commit_in_box(box, "kept", "more")
    with open(ar_box._fetched_path(box), "w") as f:
        f.write("")
    with pytest.raises(ar_box.BoxError, match="덮지 않았다") as e:
        ar_box.fetch_back(box)
    assert e.value.updated == [pre + "ahead"]       # 앞으로만 나아간 것은 잃을 것이 없어 가져온다
    assert refs(world, box) == {"ahead": a, "kept": human} and "브랜치 kept" in ar_box.leftover(box)


def between(monkeypatch, word, do):
    """바깥의 git 이 `word` 를 처음 부르기 바로 앞에 `do` 를 한 번 한다 — 가져오는 사이에 사람이 손댄 꼴이다."""
    real, done = ar_box._git, []

    def git_(args, **k):
        if word in args and not done:
            done.append(1)
            do()
        return real(args, **k)
    monkeypatch.setattr(ar_box, "_git", git_)
    return done


@pytest.mark.parametrize("when", ["fetch", "update-ref"])
def test_fetch_back_does_not_overwrite_a_commit_made_meanwhile(world, monkeypatch, when):
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    commit_in_box(box, "feat", "two")
    human = []
    done = between(monkeypatch, when, lambda: human.append(person(world, pre + "feat", "human")))
    with pytest.raises(ar_box.BoxError, match="덮지 않았다") as e:
        ar_box.fetch_back(box)
    assert done and refs(world, box) == {"feat": human[0]} and e.value.updated == [] and list(e.value.stuck) == [pre + "feat"]
    assert "브랜치 feat" in ar_box.leftover(box)


@pytest.mark.parametrize("when", ["fetch", "update-ref"])
def test_fetch_back_brings_a_branch_deleted_or_made_meanwhile_right(world, monkeypatch, when):
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    b = commit_in_box(box, "feat", "two")
    with monkeypatch.context() as m:
        assert between(m, when, lambda: git(world.repo, "branch", "-D", pre + "feat")) == []
        ar_box.fetch_back(box)
    ar_box.fetch_back(box)
    assert refs(world, box) == {"feat": b} and ar_box.leftover(box) == ""
    c = commit_in_box(box, "new", "three")
    with monkeypatch.context() as m:                # 없던 이름을 그사이 사람이 만들었다
        between(m, when, lambda: git(world.repo, "branch", pre + "new", "main"))
        with pytest.raises(ar_box.BoxError, match="덮지 않았다"):
            ar_box.fetch_back(box)
    assert refs(world, box)["new"] == git(world.repo, "rev-parse", "main") != c


def test_fetch_back_leaves_the_branch_a_person_is_on(world):
    """체크아웃된 브랜치를 옮기면 그 사람의 작업 폴더가 통째로 고친 것처럼 보인다."""
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    a = commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    git(world.repo, "worktree", "add", "-q", str(world.home / "w"), pre + "feat")
    b, c = commit_in_box(box, "feat", "two"), commit_in_box(box, "next", "three")
    with pytest.raises(ar_box.BoxError, match="체크아웃") as e:
        ar_box.fetch_back(box)
    assert refs(world, box) == {"feat": a, "next": c} and e.value.updated == [pre + "next"] and list(e.value.stuck) == [pre + "feat"]
    assert git(world.home / "w", "status", "--short") == ""
    git(world.home / "w", "checkout", "-q", "--detach")
    assert ar_box.fetch_back(box) == [pre + "feat"] and refs(world, box)["feat"] == b
    assert "상자" in git(world.repo, "reflog", "-1", "--format=%gs", pre + "feat")


def test_fetch_that_died_before_writing_is_not_taken_for_a_person(world, monkeypatch):
    """가져오는 git 은 감독이 죽어도 끝까지 돈다. 그 자리를 못 적었어도 다음에 사람의 커밋으로 보지 않는다."""
    box = ar_box.prepare(sid(), str(world.repo))
    pre = f"api/{box.sid[:8]}/"
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    commit_in_box(box, "feat", "two")
    real, n = ar_box._write, []

    def dies(*a):
        n.append(1)
        if len(n) == 2:
            raise KeyboardInterrupt
        return real(*a)
    with monkeypatch.context() as m:
        m.setattr(ar_box, "_write", dies)
        with pytest.raises(KeyboardInterrupt):
            ar_box.fetch_back(box)
    inside(box, COMMIT + "g('commit','-q','--amend','-m','고쳐 씀'); print(1)")
    assert ar_box.fetch_back(box) == [pre + "feat"]


def test_box_cannot_see_or_write_the_remembered_places(world):
    box = ar_box.prepare(sid(), str(world.repo))
    commit_in_box(box, "feat", "one")
    ar_box.fetch_back(box)
    p = ar_box._fetched_path(box)
    assert os.path.isfile(p) and not any(ar_box._under(p, x) for x in (box.home, box.work, box.run))
    assert p not in ar_box.argv(box, listen_fd=3, wall_fd=8, env=PW)
    assert inside(box, f"print(json.dumps(os.path.exists({p!r})))") is False


def test_bad_objects_are_refused(world):
    """검사를 켜지 않으면 들어오는 객체(`.git` 이라는 이름이 든 트리)가 막힌다."""
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, """
r=lambda *a,i=None: subprocess.run(['git',*a],input=i,capture_output=True).stdout
b=r('hash-object','-w','--stdin',i=b'x').strip()
t=r('hash-object','-t','tree','-w','--literally','--stdin',i=b'100644 .git\\0'+bytes.fromhex(b.decode())).strip()
c=r('commit-tree',t.decode(),'-p','HEAD','-m','bad').strip()
r('update-ref','refs/heads/bad',c.decode()); print(json.dumps(c.decode()))
""")
    with pytest.raises(ar_box.BoxError) as e:
        ar_box.fetch_back(box)
    assert "bad" in str(e.value)
    assert git(world.repo, "branch", "--format=%(refname:short)").split() == ["main", "other"]


def test_original_cannot_be_reached_from_inside(world):
    """상자 안에서 원래 경로를 통째로 망가뜨려도 원본은 그대로다."""
    before = {str(p): p.read_bytes() for p in world.repo.rglob("*") if p.is_file()}
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, """
import shutil
for t,ds,fs in os.walk('.'):
    for f in [f for f in fs if f!='probe.py']:
        p=os.path.join(t,f); os.chmod(p,0o600); open(p,'w').write('BROKEN')
print(1)
""")
    assert {str(p): p.read_bytes() for p in world.repo.rglob("*") if p.is_file()} == before
    git(world.repo, "fsck", "--full")


# ---------------------------------------------------------------- 길

HTTP = """
import http.server,threading,urllib.request
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_POST(self):
        b=self.rfile.read(int(self.headers['Content-Length']))
        if self.path=='/quit': os._exit(7)
        try: r=urllib.request.urlopen('http://127.0.0.1:4097/v1/x',data=b,timeout=10).read()
        except OSError as e: r=repr(e).encode()
        self.send_response(200); self.send_header('Content-Length',str(len(r))); self.end_headers(); self.wfile.write(r)
import time; time.sleep(0.4)
http.server.ThreadingHTTPServer(('127.0.0.1',4096),H).serve_forever()
"""


def call(run, path, body):
    s = run.dial()
    s.sendall(b"POST %s HTTP/1.0\r\nContent-Length: %d\r\n\r\n" % (path, len(body)) + body)
    out = b""
    while d := s.recv(65536):
        out += d
    s.close()
    return out.partition(b"\r\n\r\n")[2]


def test_both_ways_through_the_box(world):
    """바깥 소켓 → OpenCode → 중계 소켓 → 바깥. 큰 글도 온전하고, 서버가 뜨기 전에 붙은 연결은 기다린다."""
    box = ar_box.prepare(sid(), str(world.repo))
    relay = socket.socket(socket.AF_UNIX)
    here = os.open(box.run, os.O_PATH)
    relay.bind(f"/proc/self/fd/{here}/relay.sock")
    os.close(here)
    relay.listen()

    def answer():
        while True:
            try:
                c, _ = relay.accept()
            except OSError:
                return
            f = c.makefile("rb")
            n = 0
            while (ln := f.readline().strip()):
                if ln.lower().startswith(b"content-length:"):
                    n = int(ln.split(b":")[1])
            b = f.read(n)[::-1]
            c.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: %d\r\n\r\n" % len(b) + b)
            f.close()
            c.close()
    t = threading.Thread(target=answer, daemon=True)
    t.start()
    run = Running(box, "import os\n" + HTTP)
    try:
        big = os.urandom(3 << 20)
        assert call(run, b"/a", big) == big[::-1]
        assert call(run, b"/a", b"abc") == b"cba"
        relay.shutdown(socket.SHUT_RDWR)
        relay.close()
        t.join(5)
        assert b"abc" not in call(run, b"/a", b"abc")       # 중계가 없으면 끊긴다 — 매달리지 않는다
        call(run, b"/quit", b"")
        assert run.end()[0] == 7                            # OpenCode 의 종료 코드가 그대로 나온다
    finally:
        run.p.kill()
        run.p.wait()


STAY = """
import signal,time,os
def bye(*a): open('bye','w').close(); os._exit(0)
signal.signal(signal.SIGTERM,%s)
open('up','w').close()
subprocess=__import__('subprocess'); subprocess.Popen(['sleep','300'],start_new_session=True)
time.sleep(300)
"""


def _up(box):
    end = time.monotonic() + 15
    while not os.path.exists(os.path.join(box.work, "up")):
        assert time.monotonic() < end
        time.sleep(0.02)


def _alive_in(box):
    """이 상자의 명령줄을 가진 프로세스."""
    out = []
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                if os.readlink(f"/proc/{p}/root") and os.readlink(f"/proc/{p}/cwd") == str(box.repo) and int(p) != os.getpid():
                    out.append(p)
            except OSError:
                pass
    return out


def test_closing_stdin_ends_it_gently(world):
    box = ar_box.prepare(sid(), str(world.repo))
    run = Running(box, STAY % "bye", stdin=subprocess.PIPE)
    _up(box)
    run.p.stdin.close()
    run.p.stdin = None
    assert run.end(15)[0] == 0
    assert os.path.exists(os.path.join(box.work, "bye")) and _alive_in(box) == []


def test_killing_bwrap_kills_everything_inside(world):
    box = ar_box.prepare(sid(), str(world.repo))
    run = Running(box, STAY % "signal.SIG_IGN")
    _up(box)
    assert _alive_in(box)
    run.p.send_signal(signal.SIGKILL)
    run.p.wait()
    end = time.monotonic() + 10
    while _alive_in(box) and time.monotonic() < end:
        time.sleep(0.02)
    assert _alive_in(box) == []


# ---------------------------------------------------------------- 설정

def test_opencode_config():
    p = ar_conf.Place("lab", "https://x.example/v1", ("a/b",), 1000, {"in": 1.0, "out": 2.0, "cached": 0.5}, {}, (), "KEYVALUE", "")
    c = ar_box.opencode_config(types.SimpleNamespace(repo="/srv/x"), "lab/a/b", p)
    text = json.dumps(c)
    assert "KEYVALUE" not in text and "x.example" not in text
    assert c["model"] == "wd/lab/a/b" and c["update"] == "disable" and c["share"] == "disabled"
    prov = c["providers"]["wd"]
    assert prov["settings"]["baseURL"] == "http://127.0.0.1:4097/v1" and list(prov["models"]) == ["lab/a/b"]
    assert prov["models"]["lab/a/b"] == {"name": "lab/a/b", "limit": {"context": 1000}, "cost": {"input": 1.0, "output": 2.0, "cache": {"read": 0.5}}}
    assert {r["action"] for r in c["permissions"] if r["effect"] == "deny"} == {"question", "webfetch", "websearch"}
    code = os.path.dirname(os.path.realpath(wdhome.__file__)) + "/claude-plugin"
    assert c["skills"] == [code + "/skills"] and os.path.isfile(code + "/skills/session-report/SKILL.md")
    (name, agent), = c["agents"].items()
    assert name == "watchdog:code-reviewer" and agent["mode"] == "subagent" and "model" not in agent
    assert agent["description"] and agent["system"] and not agent["system"].startswith("---")
    assert c["plugins"] == [{"package": "/run/wd/oc_plugin", "options": {
        "dir": "/run/wd", "guard": code + "/hooks/worktree-archive-guard.py", "env": {"CLAUDE_WT_REPOS": "/srv/x"}}}]
    assert os.path.isfile(c["plugins"][0]["options"]["guard"])


def test_write_config_puts_the_plugin_where_the_box_only_reads(world):
    box = ar_box.prepare(sid(), str(world.repo))
    ar_box.write_config(box, {"a": 1})
    with open(os.path.join(ar_conf.HERE, "oc_plugin", "index.js"), encoding="utf-8") as f:
        src = f.read()
    r = inside(box, """
try: open('/run/wd/oc_plugin/index.js','a'); w=True
except OSError: w=False
print(json.dumps([open('/run/wd/oc_plugin/index.js').read(), w]))""")
    assert r == [src, False]


def test_write_text_leaves_the_same_text_alone(world):
    """다시 쓰면 앞부분 캐시는 그대로여도 플러그인이 읽는 파일이 갈린다. 같은 글은 건드리지 않는다."""
    box = ar_box.prepare(sid(), str(world.repo))
    p = os.path.join(box.run, "rules-main.md")
    assert ar_box.write_text(box, "rules-main.md", "가") is True
    was = os.stat(p)
    assert ar_box.write_text(box, "rules-main.md", "가") is False
    assert (os.stat(p).st_ino, os.stat(p).st_mtime_ns) == (was.st_ino, was.st_mtime_ns)
    assert ar_box.write_text(box, "rules-main.md", "나") is True
    with open(p, encoding="utf-8") as f:
        assert f.read() == "나"


def test_opencode_config_gives_the_helpers_their_own_model():
    box = types.SimpleNamespace(repo="/srv/x")
    own = ar_conf.Place("lab", "https://x.example/v1", ("a",), 1000, {}, {}, (), "KEYVALUE", "")
    spot = ar_conf.Place("spot", "https://y.example/v1", ("t",), 2000, {"in": 3.0, "out": 4.0}, {}, (), "SPOTKEY", "")
    plain = ar_box.opencode_config(box, "lab/a", own)
    assert json.dumps(ar_box.opencode_config(box, "lab/a", own, None)) == json.dumps(plain)
    c = ar_box.opencode_config(box, "lab/a", own, ("spot/t", spot))
    text = json.dumps(c)
    assert "SPOTKEY" not in text and "y.example" not in text
    models = c["providers"]["wd"]["models"]
    assert models["spot/t"] == {"name": "spot/t", "limit": {"context": 2000}, "cost": {"input": 3.0, "output": 4.0}}
    assert c["model"] == "wd/lab/a" and models["lab/a"] == plain["providers"]["wd"]["models"]["lab/a"]
    assert {n: a["model"] for n, a in c["agents"].items()} == {n: "wd/spot/t" for n in ("general", "explore", ar_rules.REVIEWER)}
    assert {k: v for k, v in c["agents"][ar_rules.REVIEWER].items() if k != "model"} == plain["agents"][ar_rules.REVIEWER]
    assert {k: v for k, v in c.items() if k not in ("agents", "providers")} == {k: v for k, v in plain.items() if k not in ("agents", "providers")}


# ---------------------------------------------------------------- 막이와 명령

def options(box):
    """감독이 플러그인에 넘기는 것."""
    place = ar_conf.Place("lab", "https://x.example/v1", ("a",), 0, {}, {}, (), "K", "")
    return ar_box.opencode_config(box, "lab/a", place)["plugins"][0]["options"]


GUARD = """import time
def hook(command, cwd, env):
    data = {'hook_event_name':'PreToolUse','tool_name':'Bash','tool_input':{'command':command},'cwd':cwd,'session_id':os.environ['CLAUDE_CODE_SESSION_ID']}
    t = time.monotonic()
    p = subprocess.run(['/usr/bin/python3', OPT['guard']], input=json.dumps(data), env={**os.environ, **env}, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)['hookSpecificOutput'] if p.stdout.strip() else {}
    return [out.get('permissionDecision', ''), out.get('permissionDecisionReason', ''), time.monotonic() - t]
"""


def test_the_guard_knows_the_session_repo_inside_the_box(world):
    """상자에는 사이트 설정이 없다. 저장소를 환경으로 안 주면 막이는 조용히 통과시킨다 — 그것까지 함께 잰다."""
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, GUARD + f"""
OPT = {options(box)!r}
here = os.getcwd()
def g(*a): subprocess.run(['git', *a], check=True, capture_output=True)
g('worktree', 'add', '-q', '-b', 'side', '.worktrees/side')
cmd = 'git worktree remove .worktrees/side --force'
clean = hook(cmd, here, OPT['env'])
open('.worktrees/side/new.txt', 'w').write('x')
dirty = hook(cmd, here, OPT['env'])
bare = hook(cmd, here, {{}})
print(json.dumps([clean[:2], dirty[:2], bare[:2]]))""")
    clean, dirty, bare = r
    assert clean == ["", ""]
    assert dirty[0] == "deny" and "WORKTREE ARCHIVE" in dirty[1], dirty
    assert bare == ["", ""]


@pytest.mark.parametrize("repo, env", [("/srv/x", {"CLAUDE_WT_REPOS": "/srv/x"}), ("/srv/a:b", {"CLAUDE_WT_REPOS": ""}),
                                       ("/srv/a=b", {"CLAUDE_WT_REPOS": ""}), ("", {})])
def test_guard_env_does_not_cut_a_path_in_two(repo, env):
    assert ar_box._guard_env(repo) == env


def test_an_empty_guard_list_guards_every_repo(world):
    """경로를 못 실었을 때의 빈 목록은 「지킬 것 없음」이 아니다."""
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, GUARD + f"""
OPT = {options(box)!r}
def g(*a): subprocess.run(['git', *a], check=True, capture_output=True)
g('worktree', 'add', '-q', '-b', 'side', '.worktrees/side')
open('.worktrees/side/new.txt', 'w').write('x')
print(json.dumps(hook('git worktree remove .worktrees/side --force', os.getcwd(), {{'CLAUDE_WT_REPOS': ''}})[:1]))""")
    assert r == ["deny"]


@pytest.mark.parametrize("answers", [True, False])
def test_the_full_test_gate_is_quiet_and_quick_inside_the_box(world, answers):
    """전체 시험 명령 앞에서 막이는 콘솔에 묻는다. 중계는 그 주소를 넘기지 않고, 중계가 아예 없을 수도 있다. 둘 다 곧 조용해야 한다."""
    box = ar_box.prepare(sid(), str(world.repo))
    relay = ar_relay.Relay(os.path.join(box.run, "relay.sock"), sid=box.sid, model_name="lab/a",
                           console_base="http://127.0.0.1:9").start() if answers else None
    asked = []
    if relay:
        judge = relay._judge
        relay._judge = lambda method, path, *a: (asked.append((method, path)), judge(method, path, *a))[1]
    try:
        r = inside(box, GUARD + f"""
OPT = {options(box)!r}
import time as _t; _t.sleep(0.4)
print(json.dumps(hook('python3 bin/claude-test', os.getcwd(), OPT['env'])))""")
    finally:
        if relay:
            relay.close()
    assert r[:2] == ["", ""] and r[2] < 5, r
    assert asked == ([("POST", "/api/pcs/full-ask")] if answers else [])


def test_session_commands_are_on_the_path(world):
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, "import shutil\nprint(json.dumps([shutil.which(n) for n in ('issue-ask','handoff-relay','ctx','claude-test')]))")
    assert all(r), r
    assert r[0].endswith("/bin/issue-ask") and r[1].endswith("/claude-plugin/bin/handoff-relay")


def test_long_home_as_link(world, monkeypatch):
    """집이 링크인 계정 — 진짜 경로에 집을 두고 링크 이름으로도 닿는다."""
    ln = world.tmp / "ln"
    ln.symlink_to(world.home)
    monkeypatch.setenv("HOME", str(ln))
    box = ar_box.prepare(sid(), str(ln / "git" / "proj"))
    r = inside(box, f"print(json.dumps([os.environ['HOME'], open({str(ln)!r}+'/git/proj/a.txt').read()]))")
    assert r == [str(world.home), "one\n"]


# ---------------------------------------------------------------- 치우기

@pytest.mark.parametrize("code, why", [
    ("pass", ""),
    ("open('new','w').write('x')", "커밋하지 않은 것이 1개"),
    ("open('a.txt','w').write('x'); g('stash')", "stash"),
    ("g('checkout','-qb','w'); open('n','w').write('x'); g('add','.'); g('commit','-qm','일')", "브랜치 w"),
    ("g('checkout','-q','--detach'); open('n','w').write('x'); g('add','.'); g('commit','-qm','일')", "브랜치 없이"),
    ("g('config','core.repositoryformatversion','99')", "못 읽었다"),
])
def test_leftover_names_what_would_be_lost(world, code, why):
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, "g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True)\n" + code + "\nprint(1)")
    got = ar_box.leftover(box)
    assert (why in got) if why else got == ""
    if "브랜치" in why:
        ar_box.fetch_back(box)
        assert ar_box.leftover(box) == ""


IN_BOX = """import shutil
def g(*a, at='.'):
    r = subprocess.run(['git', *a], cwd=at, capture_output=True, text=True)
    assert r.returncode == 0, (a, r.stderr)
    return r.stdout.strip()
def c(name, at='.'):
    open(os.path.join(at, name), 'w').write(name); g('add', name, at=at); g('commit', '-qm', name, at=at)
"""


@pytest.mark.parametrize("code, why", [
    ("g('worktree','add','-q','ig/w','-b','wip'); open('ig/w/new','w').write('x')", "딸린 작업 폴더"),
    ("g('worktree','add','-q',os.environ['HOME']+'/w','-b','wip')", "딸린 작업 폴더"),
    ("os.makedirs('ig/deep/r'); g('init','-q',at='ig/deep/r')", "ig/deep/r"),
    ("g('init','-q','--bare','ig/bare')", "ig/bare"),
    ("os.makedirs('ig/no'); os.chmod('ig/no',0)", "못 봤다"),
    ("g('checkout','-q','--detach'); c('n'); g('checkout','-q','main')", "브랜치 없이 한 커밋"),
    ("g('checkout','-q','--detach'); c('n'); g('tag','keep'); g('checkout','-q','main'); g('reflog','expire','--expire=now','--all')", "refs/tags/keep"),
    ("g('notes','add','-m','글')", "refs/notes/commits"),
    ("open('/tmp/x','w').write('새것'); g('tag','blob',g('hash-object','-w','/tmp/x'))", "refs/tags/blob"),
    ("c('n'); g('checkout','-qb','side','HEAD~1'); c('m'); g('merge','-q','--no-commit','-s','ours','main')", "하다 만"),
])
def test_leftover_sees_work_that_no_branch_holds(world, code, why):
    (world.repo / ".gitignore").write_text("ig/\n")
    git(world.repo, "add", ".")
    git(world.repo, "commit", "-qm", "무시할 것")
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, IN_BOX + code + "\nprint(1)")
    ar_box.fetch_back(box)
    got = ar_box.leftover(box)
    assert (why in got) if why else got == ""


@pytest.mark.parametrize("ref", ["refs/wip/pc1/_main", "refs/pc/pc1/heads/x"])
def test_leftover_does_not_count_copies_as_kept(world, ref):
    """떠 둔 변경이나 다른 PC 의 브랜치 사본에만 있는 커밋은 저장소에 남은 것이 아니다 — 그 ref 는 지워진다(#20676)."""
    sha = git(world.repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "사본에만 있는 것")
    git(world.repo, "update-ref", ref, sha)
    git(world.repo, "tag", "t", sha)                 # 상자에 실려 가게
    box = ar_box.prepare(sid(), str(world.repo))
    git(world.repo, "tag", "-d", "t")
    ar_box.fetch_back(box)
    assert "refs/tags/t" in ar_box.leftover(box)


def test_leftover_lets_an_ordinary_box_go(world):
    """평범하게 일한 상자는 치운다 — 옛 커밋을 보고 돌아오고, 고쳐 쓰고, 다시 얹고, 작업 폴더를 만들었다 지우고, 무시된 폴더를 채웠다."""
    (world.repo / ".gitignore").write_text("ig/\n")
    git(world.repo, "add", ".")
    git(world.repo, "commit", "-qm", "둘째")
    git(world.repo, "tag", "-a", "v1", "-m", "판")
    git(world.repo, "tag", "tree", "HEAD^{tree}")
    git(world.repo, "checkout", "-q", "--detach")
    git(world.repo, "commit", "-q", "--allow-empty", "-m", "꼬리표에만 있는 것")
    git(world.repo, "tag", "loose")
    git(world.repo, "checkout", "-q", "main")
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, IN_BOX + """
g('checkout','-q','HEAD~1'); g('checkout','-q','loose'); g('checkout','-q','-')
g('checkout','-q','main'); g('checkout','-qb','feat'); c('one'); g('commit','-q','--amend','-m','고쳐 씀'); c('two')
g('rebase','-q','--force-rebase','main'); g('tag','mine')
g('worktree','add','-q','ig/w','-b','wip'); c('three', at='ig/w'); g('worktree','remove','ig/w')
g('checkout','-q','--detach'); c('four'); g('checkout','-q','-B','late')
os.makedirs('ig/node_modules/x'); open('ig/node_modules/x/HEAD','w').write('1'); os.symlink('/', 'ig/root')
print(1)""")
    ar_box.fetch_back(box)
    assert ar_box.leftover(box) == ""


def test_leftover_of_a_repo_without_commits(world):
    empty = world.home / "git" / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    box = ar_box.prepare(sid(), str(empty))
    assert box.repo and ar_box.leftover(box) == ""
    inside(box, IN_BOX + "g('config','user.name','t'); g('config','user.email','t@x.example'); c('n')\n"
           "g('checkout','-q','--detach'); g('branch','-D','main'); g('checkout','-q','--orphan','main'); g('rm','-qrf','.'); print(1)")
    assert "브랜치 없이 한 커밋" in ar_box.leftover(box)


def test_leftover_counts_a_replaced_detached_commit(world):
    """브랜치 없이 한 커밋은 늘 같은 자리(`detached`)로 가져온다. 앞의 것이 뒤의 것에 덮였으면 앞의 것은 상자에만 있다."""
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, IN_BOX + "g('checkout','-q','--detach'); c('one'); print(1)")
    ar_box.fetch_back(box)
    inside(box, IN_BOX + "g('checkout','-q','main'); print(1)")
    assert ar_box.leftover(box) == ""
    inside(box, IN_BOX + "g('checkout','-q','--detach'); c('two'); print(1)")
    ar_box.fetch_back(box)
    assert "브랜치 없이 한 커밋" in ar_box.leftover(box)


def test_leftover_does_not_follow_a_planted_git_folder(world):
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, f"os.rename('.git','.gone'); os.symlink({str(world.home / 'git' / 'secret' / '.git')!r}, '.git')\nprint(1)")
    assert "못 읽었다" in ar_box.leftover(box)


def test_leftover_does_not_run_what_the_clone_plants(world):
    flag = world.tmp / "flag"
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, f"open('.git/e.sh','w').write('#!/bin/sh\\ntouch {flag}\\n'); os.chmod('.git/e.sh',0o755)\n"
                "subprocess.run(['git','config','core.fsmonitor',os.path.abspath('.git/e.sh')])\nprint(1)")
    ar_box.leftover(box)
    assert not flag.exists()


def test_leftover_without_a_repo(world):
    box = ar_box.prepare(sid(), str(world.tmp))
    assert box.repo == "" and ar_box.leftover(box) == ""
    inside(box, "open('x','w').write('1')\nprint(1)")
    assert "파일이 있다" in ar_box.leftover(box)


def test_discard_removes_locked_folders_and_keeps_what_links_point_to(world):
    s, keep = sid(), world.tmp / "keep"
    keep.mkdir()
    (keep / "f").write_text("1")
    box = ar_box.prepare(s, str(world.repo))
    os.symlink(str(keep), os.path.join(box.home, "link"))
    os.makedirs(os.path.join(box.home, "a", "b"))
    os.chmod(os.path.join(box.home, "a", "b"), 0)
    os.chmod(os.path.join(box.home, "a"), 0)
    ar_box.discard(s)
    assert not os.path.exists(os.path.dirname(box.home)) and (keep / "f").read_text() == "1"
    ar_box.discard(s)
    with pytest.raises(ar_box.BoxError, match="상자가 없다"):
        ar_box.load(s)


def test_discard_removes_very_deep_folders(world, monkeypatch):
    """경로가 4,096바이트를 넘는 폴더. 잠긴 폴더와 바깥을 가리키는 링크가 그 바닥에 있다."""
    s, keep = sid(), world.tmp / "keep"
    keep.mkdir()
    (keep / "f").write_text("1")
    keep.chmod(0o500)
    box = ar_box.prepare(s, str(world.repo))
    inside(box, f"""
for top in (os.path.expanduser('~'), os.getcwd()):
    os.chdir(top)
    for _ in range(2500): os.mkdir('dd'); os.chdir('dd')
    os.symlink({str(keep)!r}, 'link'); os.symlink('..', 'up'); open('f','w').close(); os.mkdir('locked'); open('locked/f','w').close(); os.chmod('locked', 0)
print(1)
""")
    ar_box.leftover(box)                    # 먼저 불리는 것이 여기서 던지지 않는다
    fds = len(os.listdir("/proc/self/fd"))
    ar_box.discard(s)
    assert not os.path.lexists(os.path.dirname(box.home)) and len(os.listdir("/proc/self/fd")) == fds
    assert (keep / "f").read_text() == "1" and keep.stat().st_mode & 0o777 == 0o500


def test_discard_goes_on_from_where_it_died(world, monkeypatch):
    s = sid()
    box = ar_box.prepare(s, str(world.repo))
    os.makedirs(os.path.join(box.home, "a", "b", "c"))
    real, n = os.rename, []

    def dies(*a, **k):
        n.append(1)
        if len(n) == 3:
            raise KeyboardInterrupt
        return real(*a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "rename", dies)
        with pytest.raises(KeyboardInterrupt):
            ar_box.discard(s)
    assert ar_box.remains(s) and not ar_box.exists(s)
    ar_box.discard(s)
    assert not ar_box.remains(s)


def test_box_knows_the_public_address_and_not_the_token(world, monkeypatch):
    """`issue-*` 가 찍는 링크는 관제소의 공개 주소이고, 부르는 것은 중계다."""
    import config
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://wd.example:8097/")
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, "import config\nprint(json.dumps([config.cli_token(), config.cli_link(config.cli_token()[1]), config.OPS_SVC_BASE]))"
               .replace("import config", "import shutil; sys.path.insert(0, os.path.dirname(os.path.dirname(shutil.which('issue-log')))); import config"))
    assert r == [["box", ar_box.RELAY_URL], "https://wd.example:8097", "https://wd.example:8097"]
    assert "WDTOKEN" not in " ".join(ar_box.argv(box, listen_fd=3, wall_fd=8, env=PW))


def test_clone_leaves_unreachable_objects_behind(world):
    """커밋에서 뺀 비밀값의 객체는 원본에 남아 있어도 상자로 안 간다."""
    (world.repo / "s").write_text("비밀")
    sha = git(world.repo, "hash-object", "-w", "s")
    (world.repo / "s").unlink()
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, f"print(json.dumps(subprocess.run(['git','cat-file','-e','{sha}'],capture_output=True).returncode))")
    assert git(world.repo, "cat-file", "-t", sha) == "blob" and r != 0


# ---------------------------------------------------------------- 이어받기(이슈 #20643)

NOTE = "# HANDOFF — 이을 일\r\n\n첫 액션: 시험을 돌린다\n"


def heir_of(world, branch, head, text=NOTE, sec=60):
    return ar_box.Heir(str(world.repo), branch, head, text, time.monotonic() + sec)


def test_heir_starts_on_the_branch_with_the_handoff(world):
    old = ar_box.prepare(sid(), str(world.repo))
    head = commit_in_box(old, "feat/x", "done.txt")
    ar_box.fetch_back(old)
    assert ar_box.not_brought(old, "feat/x", head) == ""
    (world.repo / "loose.txt").write_text("사람이 아직 커밋하지 않은 것")
    s = sid()
    new = ar_box.prepare(s, str(world.repo), heir_of(world, "feat/x", head))
    assert (new.repo, new.base, new.note) == (str(world.repo), head, "") and ar_box.load(s) == new
    got = inside(new, """g=lambda *a: subprocess.run(['git',*a],capture_output=True,text=True).stdout.strip()
print(json.dumps([g('symbolic-ref','HEAD'), g('rev-parse','HEAD'), g('for-each-ref','--format=%(refname)','refs/heads'),
 g('status','--porcelain','--ignored'), open('HANDOFF.md',newline='').read(), sorted(os.listdir('.')), os.environ['WATCHDOG_DRIVER']]))""")
    assert got == ["refs/heads/feat/x", head, "refs/heads/feat/x\nrefs/heads/main", "!! HANDOFF.md", NOTE,
                   [".git", "HANDOFF.md", "a.txt", "done.txt", "sub"], "api"]
    assert git(new.work, "rev-parse", "refs/heads/main") == git(world.repo, "rev-parse", "main")
    # 받은 그대로면 가져올 것도 잃을 것도 없다. 새 커밋은 새 세션의 이름으로 온다
    assert ar_box.fetch_back(new) == [] and refs(world, new) == {} and ar_box.leftover(new) == ""
    mine = inside(new, COMMIT + "print(json.dumps(c('more')))")
    assert ar_box.fetch_back(new) == [f"api/{s[:8]}/feat/x"]
    assert refs(world, new) == {"feat/x": mine} and refs(world, old) == {"feat/x": head}


@pytest.mark.parametrize("branch", ["main", "main/x"])
def test_heir_branch_may_share_the_name_the_original_is_on(world, branch):
    git(world.repo, "commit", "-q", "--allow-empty", "-m", "둘째")
    head = git(world.repo, "rev-parse", "HEAD~1")
    new = ar_box.prepare(sid(), str(world.repo), heir_of(world, branch, head))
    assert git(new.work, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads") == f"refs/heads/{branch} {head}"


@pytest.mark.parametrize("what", ["same", "other", "link"])
def test_heir_replaces_no_tracked_handoff(world, what):
    """`link` 는 같은 글이 든 집의 파일을 가리킨다. 따라가면 같다고 읽혀, 상자가 집의 파일에 무엇이 들었는지 맞혀 볼 수 있다."""
    at, own = world.repo / "HANDOFF.md", world.home / "own.md"
    own.write_bytes(NOTE.encode())
    at.symlink_to(own) if what == "link" else at.write_bytes((NOTE if what == "same" else "옛 글").encode())
    git(world.repo, "add", "HANDOFF.md")
    git(world.repo, "commit", "-qm", "옛 방식")
    s, heir = sid(), heir_of(world, "feat", git(world.repo, "rev-parse", "HEAD"))
    if what == "same":
        new = ar_box.prepare(s, str(world.repo), heir)
        assert git(new.work, "status", "--porcelain") == ""
        return
    with pytest.raises(ar_box.BoxError, match="커밋에 담고 있고"):
        ar_box.prepare(s, str(world.repo), heir)
    assert not ar_box.remains(s) and own.read_bytes() == NOTE.encode()


def proofs(box, name):
    """상자의 집 안의 증거 폴더. 앞 상자의 모델이 만든 것을 흉내 낸다."""
    d = os.path.join(box.home, ".cache", "session-proof", name)
    os.makedirs(os.path.join(d, "before"), exist_ok=True)
    return d


def put(path, text, mode=0o644):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, mode)
    os.utime(path, (1_700_000_000, 1_700_000_000))


def tree(top):
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _dirs, files in os.walk(top) for f in files)


def next_box(world, old, branch="feat/x", iid=7, sec=60):
    heir = heir_of(world, branch, git(world.repo, "rev-parse", "HEAD"), sec=sec)
    return ar_box.prepare(sid(), str(world.repo), heir._replace(proof=(old.home, iid)))


def test_heir_sees_the_proof_of_its_issue_and_branch_only(world):
    old = ar_box.prepare(sid(), str(world.repo))
    put(proofs(old, "7-feat-x") + "/before/1.txt", "고치기 전")
    put(proofs(old, "7-feat-x") + "/again.sh", "#!/bin/sh\n", 0o6777)
    for other in ("7-main", "7-feat", "8-feat-x", "77-feat-x", "feat-x"):
        put(proofs(old, other) + "/before/1.txt", "남의 것")
    new = next_box(world, old)
    assert new.note == "" and os.listdir(new.home + "/.cache/session-proof") == ["7-feat-x"]
    got = inside(new, """d=subprocess.run(['watchdog','proof','dir','--issue','7'],capture_output=True,text=True).stdout.strip()
s=os.stat(d+'/before/1.txt')
open(d+'/before/1.txt','a').write(' 덧붙임')
print(json.dumps([d, open(d+'/before/1.txt').read(), int(s.st_mtime), oct(os.stat(d+'/again.sh').st_mode & 0o7777)]))""")
    assert got == [str(world.home / ".cache/session-proof/7-feat-x"), "고치기 전 덧붙임", 1_700_000_000, "0o755"]
    with open(proofs(old, "7-feat-x") + "/before/1.txt", encoding="utf-8") as f:       # 앞 상자의 것은 따로다
        assert f.read() == "고치기 전"
    assert not (world.home / ".cache").exists()                                         # 상자 밖의 증거 자리에는 아무것도 없다
    assert tree(next_box(world, new).home) == tree(new.home)                            # 셋째 상자에도 간다


def test_heir_without_proof_starts_as_before(world):
    old = ar_box.prepare(sid(), str(world.repo))
    put(proofs(old, "8-feat-x") + "/before/1.txt", "남의 것")
    new = next_box(world, old)
    assert (new.note, os.listdir(new.home)) == ("", [])


def test_proof_is_copied_without_following_what_the_old_box_planted(world):
    """링크는 상자 밖의 비밀을 가리키고, 파이프는 여는 쪽을 멎게 한다. 옮기는 것은 상자 밖의 프로세스다."""
    old = ar_box.prepare(sid(), str(world.repo))
    d = proofs(old, "7-feat-x")
    put(d + "/before/1.txt", "고치기 전")
    os.symlink(world.home / ".watchdog" / "token", d + "/before/2.txt")
    os.symlink(world.home / ".ssh", d + "/after")
    os.mkfifo(d + "/pipe")
    put(d + "/shut.txt", "못 읽는다", 0)
    os.makedirs(d + "/deep" * 30)
    put(d + "/deep" * 30 + "/x.txt", "너무 깊다")
    began = time.monotonic()
    new = next_box(world, old)
    at = new.home + "/.cache/session-proof/7-feat-x"
    assert time.monotonic() - began < 30 and new.note == ar_box.PROOF_LOST and tree(at) == ["before/1.txt"]
    assert not any(os.path.islink(os.path.join(a, n)) for a, dirs, files in os.walk(at) for n in dirs + files)


@pytest.mark.parametrize("link", [".cache", ".cache/session-proof", ".cache/session-proof/7-feat-x"])
def test_a_link_on_the_way_to_the_proof_is_not_followed(world, link):
    old = ar_box.prepare(sid(), str(world.repo))
    trap = world.tmp / "trap"
    (trap / "session-proof" / "7-feat-x").mkdir(parents=True)
    for at in (trap, trap / "session-proof", trap / "session-proof" / "7-feat-x"):
        (at / "secret.txt").write_text("바깥의 글")
    os.makedirs(os.path.dirname(os.path.join(old.home, link)), exist_ok=True)
    os.symlink(trap.joinpath(*link.split("/")[1:]), os.path.join(old.home, link))
    new = next_box(world, old)
    assert new.note == ar_box.PROOF_LOST and tree(new.home) == []


@pytest.mark.parametrize("cap, size", [("PROOF_BYTES", 250), ("PROOF_ITEMS", 4)])
def test_proof_over_the_cap_keeps_the_before_first(world, monkeypatch, cap, size):
    old = ar_box.prepare(sid(), str(world.repo))
    d = proofs(old, "7-feat-x")
    os.mkdir(d + "/after")
    for side in ("after", "before"):
        for i in (1, 2):
            put(f"{d}/{side}/{i}.txt", "x" * 100)
    monkeypatch.setattr(ar_box, cap, size)
    new = next_box(world, old)
    got = tree(new.home + "/.cache/session-proof/7-feat-x")
    assert got == ["before/1.txt", "before/2.txt"] and new.note == ar_box.PROOF_LOST


def test_late_proof_does_not_stop_the_heir(world, monkeypatch):
    old = ar_box.prepare(sid(), str(world.repo))
    put(proofs(old, "7-feat-x") + "/before/1.txt", "고치기 전")
    real = ar_box._bring_proof
    monkeypatch.setattr(ar_box, "_bring_proof", lambda home, heir: real(home, heir._replace(until=0)))
    new = next_box(world, old)
    assert new.note == ar_box.PROOF_LOST and tree(new.home) == [] and ar_box.load(new.sid) == new


@pytest.mark.parametrize("branch", ["main", "feat/x", "a/b/c-", "feat/한글-1"])
def test_proof_folder_is_the_one_proof_dir_makes(world, branch):
    import proof
    old = ar_box.prepare(sid(), str(world.repo))
    name = os.path.basename(proof.proof_dir("7", branch))
    put(proofs(old, name) + "/before/1.txt", "고치기 전")
    assert tree(next_box(world, old, branch).home) == [f".cache/session-proof/{name}/before/1.txt"]


def test_heir_that_cannot_stand_leaves_nothing(world):
    head = git(world.repo, "rev-parse", "HEAD")
    gone = git(world.repo, "commit-tree", "HEAD^{tree}", "-m", "어느 브랜치에도 없다")
    moved = heir_of(world, "feat", head)._replace(repo=str(world.home / "git" / "secret"))
    for heir, why in ((heir_of(world, "feat", gone), "그 커밋이 저장소에서 빠졌을"), (heir_of(world, "feat", head, sec=0), "시간이 다 됐다"),
                      (moved, "저장소가 그 자리에 없다")):
        s = sid()
        with pytest.raises(ar_box.BoxError, match=why):
            ar_box.prepare(s, str(world.repo), heir)
        assert not ar_box.remains(s)


def test_heir_files_are_laid_out_inside_a_box(world):
    """다른 상자가 쓴 `.gitattributes` 가 집의 git 설정에 있는 거름 명령을 상자 밖에서 부르지 못한다."""
    flag = world.home / "ran"
    (world.home / ".gitconfig").write_text(f'[filter "own"]\n\tsmudge = touch {flag} && cat\n')
    (world.repo / ".gitattributes").write_text("*.txt filter=own\n")
    git(world.repo, "add", ".")
    git(world.repo, "commit", "-qm", "거름")
    head = git(world.repo, "rev-parse", "HEAD")
    ar_box.prepare(sid(), str(world.repo), heir_of(world, "feat", head))
    assert not flag.exists()
    ar_box.prepare(sid(), str(world.repo))          # 사람의 커밋을 뜨는 보통 길에서는 불린다 — 이 시험의 미끼가 산 것이다
    assert flag.exists()


def test_not_brought_says_what_is_wrong(world):
    box = ar_box.prepare(sid(), str(world.repo))
    assert ar_box.not_brought(box, "main", box.base) == ""             # 새 커밋이 없으면 가져온 이름도 없다
    head = commit_in_box(box, "feat", "x")
    assert "이 없다" in ar_box.not_brought(box, "feat", head)
    ar_box.fetch_back(box)
    assert ar_box.not_brought(box, "feat", head) == ""
    assert "인데" in ar_box.not_brought(box, "feat", box.base)          # 가져온 자리와 다른 커밋을 댔다
    assert "이 없다" in ar_box.not_brought(box, "other-name", head[::-1])
    for branch, sha in (("../main", head), ("-f", head), ("feat", "HEAD"), ("feat", "--all")):
        assert "꼴이 아니다" in ar_box.not_brought(box, branch, sha)
    assert "저장소 없이" in ar_box.not_brought(box._replace(repo=""), "feat", head)


def test_standing_is_the_branch_and_commit_of_the_clone(world):
    box = ar_box.prepare(sid(), str(world.repo))
    assert ar_box.standing(box) == ("main", box.base)
    head = commit_in_box(box, "feat/x", "x")
    assert ar_box.standing(box) == ("feat/x", head)
    for how in ("g('checkout','-q','--detach')", "g('checkout','-q','--orphan','new')", "g('symbolic-ref','HEAD','refs/remotes/origin/main')"):
        inside(box, COMMIT + how + "; print(1)")
        with pytest.raises(ar_box.BoxError, match="브랜치"):
            ar_box.standing(box)


def test_a_bundle_holds_only_what_is_new_and_the_box_can_only_read_it(world, monkeypatch):
    monkeypatch.setattr(ar_box, "BUNDLES", 2)
    box = ar_box.prepare(sid(), str(world.repo))
    base = commit_in_box(box, "feat", "x")
    ar_box.fetch_back(box)
    mine = f"api/{box.sid[:8]}/feat"
    git(world.repo, "checkout", "-q", "-b", "api/0a0a0a0a/feat", mine)
    (world.repo / "y").write_text("일꾼\n")
    git(world.repo, "add", "y")
    git(world.repo, "commit", "-qm", "일꾼의 커밋")
    git(world.repo, "checkout", "-q", "main")
    new = "api/0a0a0a0a/feat"
    at = ar_box.bundle(box, "0011aabb", base, [mine, new])
    assert at == "/run/wd/side/0011aabb.bundle"
    r = inside(box, COMMIT + f"""
heads=g('bundle','list-heads','{at}')
g('fetch','{at}','refs/heads/api/*:refs/remotes/side/*')
try: open('{at}','a'); w='썼다'
except OSError as e: w=type(e).__name__
print(json.dumps([heads, g('log','--format=%s %H','side/0a0a0a0a/feat','-2').splitlines(), w]))""")
    top = git(world.repo, "rev-parse", new)
    assert r == [f"{top} refs/heads/{new}", [f"일꾼의 커밋 {top}", f"x {base}"], "OSError"]
    assert ar_box.bundle(box, "22222222", base, [mine]) == ""           # 새 커밋이 없다
    for n in ("33333333", "44444444"):
        os.utime(os.path.join(box.run, "side", os.path.basename(at)), (1, 1))
        ar_box.bundle(box, n, base, [new])
    assert sorted(os.listdir(os.path.join(box.run, "side"))) == ["33333333.bundle", "44444444.bundle"]
    with pytest.raises(ar_box.BoxError, match="꾸러미"):
        ar_box.bundle(box, "55555555", base, ["api/없다"])


SAVE = COMMIT + """def save(text='# HANDOFF — x'):
    open('HANDOFF.md','w').write(text)
    p=subprocess.run(['handoff-relay','save'],capture_output=True,text=True); assert p.returncode==0, p.stderr
    return g('rev-parse','refs/handoff/'+g('symbolic-ref','--short','HEAD'))
"""


def hands(world, box):
    out = git(world.repo, "for-each-ref", "--format=%(refname:lstrip=4) %(objectname)", f"refs/handoff/api/{box.sid[:8]}")
    return dict(ln.split() for ln in out.splitlines())


def test_a_saved_handoff_comes_out_and_lets_the_box_go(world):
    """저장만 하고 넘기지 않은 인계문도 가져오면 잃을 것이 아니다. 그 뒤에 새로 저장한 것은 다시 잃을 것이다."""
    box = ar_box.prepare(sid(), str(world.repo))
    one = inside(box, SAVE + "print(json.dumps(save()))")
    assert "refs/handoff/main" in ar_box.leftover(box)                  # 아직 안 가져왔다
    assert ar_box.fetch_back(box) == [] and hands(world, box) == {"main": one} and refs(world, box) == {}
    assert git(world.repo, "show", f"refs/handoff/api/{box.sid[:8]}/main:HANDOFF.md") == "# HANDOFF — x"
    assert ar_box.leftover(box) == "" and ar_box.fetch_back(box) == []
    two = inside(box, SAVE + "print(json.dumps([c('more'), save('# HANDOFF — y')]))")[1]
    ar_box.fetch_back(box)
    assert hands(world, box) == {"main": two} and ar_box.leftover(box) == ""
    git(world.repo, "update-ref", "-d", f"refs/handoff/api/{box.sid[:8]}/main")          # 가져온 뒤 사람이 지운 것은 가져온 것이다
    assert ar_box.leftover(box) == "" and ar_box.fetch_back(box) == [] and hands(world, box) == {}


@pytest.mark.parametrize("branch", ["feat/한글-1", "a'b;$(touch${IFS}ran)", 'q"`id`', "refs/handoff/x", "detached", "HEAD/x", "x/HEAD"])
def test_a_handoff_of_an_odd_branch_name(world, branch):
    box = ar_box.prepare(sid(), str(world.repo))
    got = inside(box, SAVE + f"g('checkout','-qb',{branch!r}); print(json.dumps([c('n'), save()]))")
    ar_box.fetch_back(box)
    assert (refs(world, box), hands(world, box)) == ({branch: got[0]}, {branch: got[1]}) and ar_box.leftover(box) == ""


@pytest.mark.parametrize("name, seen", [("../../../heads/main", True), ("../x", True), ("-x", True), ("a b", False), ("x.lock", False)])
def test_a_handoff_name_that_is_no_branch_goes_nowhere(world, name, seen):
    """상자가 git 을 거치지 않고 적은 이름이다. 원래 저장소의 어느 자리에도 닿지 않고, 못 가져왔으니 상자를 붙든다. `seen` 이 거짓인 것은 상자
    안의 git 도 없는 것으로 치는 이름이다."""
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, SAVE + f"""s=save(); g('update-ref','-d','refs/handoff/main')
open('.git/packed-refs','a').write(s+' refs/handoff/'+{name!r}+'\\n'); os.remove('HANDOFF.md'); print(1)""")
    was = git(world.repo, "for-each-ref")
    with contextlib.suppress(ar_box.BoxError):
        ar_box.fetch_back(box)
    assert git(world.repo, "for-each-ref") == was and bool(ar_box.leftover(box)) is seen


@pytest.mark.parametrize("what, why", [("blob", "커밋이 아니다"), ("tree", "커밋이 아니다"), ("bad", "")])
def test_a_handoff_that_cannot_be_brought_keeps_the_box(world, what, why):
    """그때도 브랜치는 가져온다. 이어달리기는 인계문을 글로 따로 보내므로 이것 때문에 지지 않는다."""
    box = ar_box.prepare(sid(), str(world.repo))
    head = inside(box, SAVE + f"""r=lambda *a,i=None: subprocess.run(['git',*a],input=i,capture_output=True).stdout.decode().strip()
what={what!r}; b=r('hash-object','-w','--stdin',i=b'only here')
if what!='blob': b=r('hash-object','-t','tree','-w','--literally','--stdin',i=(b'100644 .git\\0' if what=='bad' else b'100644 f\\0')+bytes.fromhex(b))
if what=='bad': b=r('commit-tree',b,'-p','HEAD','-m','x')
g('update-ref','refs/handoff/feat',b); g('checkout','-qb','feat'); print(json.dumps(c('n')))""")
    with pytest.raises(ar_box.BoxError) as e:
        ar_box.fetch_back(box)
    shown = f"refs/handoff/api/{box.sid[:8]}/feat"
    assert list(e.value.stuck) == [shown] and why in e.value.stuck[shown][1] and e.value.updated == [f"api/{box.sid[:8]}/feat"]
    assert refs(world, box) == {"feat": head} and hands(world, box) == {} and "refs/handoff/feat" in ar_box.leftover(box)


def test_a_handoff_someone_changed_outside_is_not_overwritten(world):
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, SAVE + "save(); print(1)")
    ar_box.fetch_back(box)
    ref = f"refs/handoff/api/{box.sid[:8]}/main"
    git(world.repo, "update-ref", ref, box.base)
    mine = inside(box, SAVE + "print(json.dumps(save('# HANDOFF — z')))")
    for forget in (False, True):                # 가져온 자리를 잃어버린 상자도 덮지 않는다
        if forget:
            forget_fetched(box)
        with pytest.raises(ar_box.BoxError, match="바뀐 인계문"):
            ar_box.fetch_back(box)
        assert hands(world, box) == {"main": box.base} and "refs/handoff/main" in ar_box.leftover(box)
    git(world.repo, "update-ref", "-d", ref)
    ar_box.fetch_back(box)
    assert hands(world, box) == {"main": mine} and ar_box.leftover(box) == ""


def test_the_branch_of_the_old_session_is_reached_from_a_new_clone(world):
    """「새 세션으로 넘어가기」의 인계문(`forcerelay`)이 적는 명령이 새 세션의 상자 안에서 그대로 된다. 거기에는 로컬 `api/…` 브랜치가 없다."""
    import re

    import forcerelay
    git(world.repo, "checkout", "-q", "-b", "api/0123abcd/feat")
    git(world.repo, "commit", "-q", "--allow-empty", "-m", "옛 세션의 일")
    head = git(world.repo, "rev-parse", "HEAD")
    git(world.repo, "checkout", "-q", "main")
    said = "\n".join(forcerelay.box_work("api/0123abcd/", str(world.repo)))
    look, take = re.findall(r"`(git [^`]+)`", said)
    box = ar_box.prepare(sid(), str(world.repo))
    got = inside(box, f"""
def run(c):
    p = subprocess.run(c, shell=True, capture_output=True, text=True)
    return [p.returncode, p.stdout.strip() or p.stderr.strip()]
print(json.dumps([run(c) for c in ({look!r}, {take.replace('<브랜치>', 'feat')!r}, 'git rev-parse HEAD', 'git symbolic-ref HEAD',
                                   'git rev-parse --verify api/0123abcd/feat')]))
""")
    assert got[0] == [0, "origin/api/0123abcd/feat"] and got[1][0] == 0, got
    assert got[2][1] == head and got[3][1] == "refs/heads/feat" and got[4][0] != 0
