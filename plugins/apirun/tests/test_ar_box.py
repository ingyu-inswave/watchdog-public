"""상자(`ar_box`·`ar_inside`, 이슈 #20637) — 실제 bwrap 으로 잰다.

OpenCode 자리에는 `/run/wd/probe.py` 를 그대로 실행하는 가짜를 둔다. 그 글이 곧 「상자 안의 믿지 못할 모델」이다."""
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
    if top=={ar_box._code_root()!r}: ds[:]=[]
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
                             "OPENCODE_CONFIG", "OPENCODE_DISABLE_MODELS_FETCH", "PYTHONDONTWRITEBYTECODE", "LC_CTYPE"}
    assert r["env"]["HOME"] == str(world.home) and r["env"]["CLAUDE_CODE_SESSION_ID"] == box.sid
    assert r["env"]["WATCHDOG_TOKEN"] == "box" and r["env"]["WATCHDOG_OPS"] == "http://127.0.0.1:4097"
    assert r["cwd"] == str(world.repo) and r["a"] == "one\n"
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


def test_console_code_is_there_without_dot_entries_and_on_path(world):
    code = ar_box._code_root()
    box = ar_box.prepare(sid(), str(world.repo))
    r = inside(box, f"""
import shutil
print(json.dumps(dict(ls=os.listdir({code!r}), which=shutil.which('issue-log'), oc=shutil.which('opencode'),
  run=subprocess.run(['issue-log','--help'],capture_output=True,text=True).returncode)))
""")
    want = {n for n in os.listdir(code) if not n.startswith(".") and not os.path.islink(os.path.join(code, n))}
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
    out = ar_box._code_mounts("/run/wd-console")
    assert [x for x in out if x.startswith("/run/wd-console/")] == ["/run/wd-console/bin", "/run/wd-console/m.py"]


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
    monkeypatch.setattr(ar_box, "_clone", lambda *a: (_ for _ in ()).throw(ar_box.BoxError("졌다")))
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
    c = ar_box.opencode_config(None, "lab/a/b", p)
    text = json.dumps(c)
    assert "KEYVALUE" not in text and "x.example" not in text
    assert c["model"] == "wd/lab/a/b" and c["update"] == "disable" and c["share"] == "disabled"
    prov = c["providers"]["wd"]
    assert prov["settings"]["baseURL"] == "http://127.0.0.1:4097/v1" and list(prov["models"]) == ["lab/a/b"]
    assert prov["models"]["lab/a/b"] == {"name": "lab/a/b", "limit": {"context": 1000}, "cost": {"input": 1.0, "output": 2.0, "cache": {"read": 0.5}}}
    assert {r["action"] for r in c["permissions"] if r["effect"] == "deny"} == {"question", "webfetch", "websearch"}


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
