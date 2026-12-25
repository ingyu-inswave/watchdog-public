"""상자 안의 시스템 콜 거름(`ar_inside`, 이슈 #20637).

거름 글(BPF)은 여기 작은 해석기로 두 구조를 다 재고, 이 머신의 구조는 실제 bwrap 상자에서 커널로 한 번 더 잰다.
상자에서 소켓 갈래를 여는 시험은 거름이 걸린 것을 먼저 본다. 거름 없이 열면 호스트 커널이 그 모듈을 싣는다."""
import json
import os
import platform
import re
import socket
import struct
import subprocess
import sys
import threading

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ar_box  # noqa: E402
import ar_inside  # noqa: E402
from test_ar_box import REAL_SCOPE, Running, inside, sid, world  # noqa: E402,F401

pytestmark = REAL_SCOPE
box_only = pytest.mark.skipif(bool(ar_box.why_not()), reason=f"상자를 못 쓰는 머신 — {ar_box.why_not()}")
x86_only = pytest.mark.skipif(platform.machine() != "x86_64", reason="x86_64 기계어를 쓴다")

ALLOW, KILL = 0x7fff0000, 0x80000000
NOSYS, NOFAMILY = 0x50000 | 38, 0x50000 | 97
MACHINES = ("x86_64", "aarch64")
ARCH = {"x86_64": 0xC000003E, "aarch64": 0xC00000B7}
FOREIGN = {"i386": 0x40000003, "arm": 0x40000028, "aarch64_be": 0x800000B7, "riscv64": 0xC00000F3}
NR = {"x86_64": {"socket": 41, "socketpair": 53, "read": 0, "connect": 42, "clone": 56, "execve": 59},
      "aarch64": {"socket": 198, "socketpair": 199, "read": 63, "connect": 203, "clone": 220, "execve": 221}}
HEADERS = {"x86_64": "/usr/include/x86_64-linux-gnu/asm/unistd_64.h", "aarch64": "/usr/include/asm-generic/unistd.h"}
FAMILIES = {1, 2, 10, 16}


def judge(prog, arch, nr, *args):
    """커널이 하듯 거름을 한 번 돌려 판정을 준다. 여기 쓰인 명령 넷만 안다."""
    data = struct.pack("<IIQ6Q", nr & 0xffffffff, arch, 0, *[a & (1 << 64) - 1 for a in (*args, *[0] * (6 - len(args)))])
    ins = list(struct.iter_unpack("<HBBI", prog))
    at = acc = 0
    while True:
        code, jt, jf, k = ins[at]
        at += 1
        if code == 0x20:
            acc = struct.unpack_from("<I", data, k)[0]
        elif code == 0x15:
            at += jt if acc == k else jf
        elif code == 0x35:
            at += jt if acc >= k else jf
        elif code == 0x06:
            return k
        else:
            raise AssertionError(hex(code))


@pytest.mark.parametrize("m", MACHINES)
def test_only_four_socket_families_pass(m):
    p = ar_inside.seccomp_program(m)
    for call in ("socket", "socketpair"):
        for fam in range(256):
            assert judge(p, ARCH[m], NR[m][call], fam, 1) == (ALLOW if fam in FAMILIES else NOFAMILY), (call, fam)
        # 커널은 갈래를 32비트 정수로 받는다. 위쪽 비트로 거름과 커널이 달리 읽게 할 수 없다.
        assert judge(p, ARCH[m], NR[m][call], 40 | 1 << 32, 1) == NOFAMILY
        assert judge(p, ARCH[m], NR[m][call], 1 | 1 << 32, 1) == ALLOW


@pytest.mark.parametrize("m", MACHINES)
def test_io_uring_is_gone_and_ordinary_calls_pass(m):
    p = ar_inside.seccomp_program(m)
    assert {judge(p, ARCH[m], n) for n in (425, 426, 427)} == {NOSYS}
    assert {judge(p, ARCH[m], NR[m][c], 40) for c in ("read", "connect", "clone", "execve")} == {ALLOW}


@pytest.mark.parametrize("m", MACHINES)
def test_kernel_keys_are_out_of_reach(m):
    p = ar_inside.seccomp_program(m)
    s = ar_inside.SYSCALLS[m]
    assert {judge(p, ARCH[m], s[c]) for c in ("add_key", "request_key", "keyctl")} == {NOSYS}


@pytest.mark.parametrize("m", MACHINES)
def test_foreign_abi_is_killed(m):
    p = ar_inside.seccomp_program(m)
    others = {**FOREIGN, **{k: v for k, v in ARCH.items() if k != m}}
    for name, arch in others.items():
        assert {judge(p, arch, n) for n in (0, 41, 198, 359)} == {KILL}, name


def test_x32_range_is_refused():
    p = ar_inside.seccomp_program("x86_64")
    for n in (0, 41, 53, 425, 0x3fffffff):
        assert judge(p, ARCH["x86_64"], 0x40000000 | n, 1) == NOSYS


@pytest.mark.parametrize("m", MACHINES)
def test_call_numbers_match_kernel_headers(m):
    if not os.path.exists(HEADERS[m]):
        pytest.skip("커널 헤더가 없다")
    with open(HEADERS[m]) as f:
        real = {k: int(v) for k, v in re.findall(r"#define __NR(?:3264)?_(\w+)\s+(\d+)\b", f.read())}
    s = ar_inside.SYSCALLS[m]
    assert {k: real[k] for k in s} == s
    assert {k: real[k] for k in NR[m] if k in real} == {k: v for k, v in NR[m].items() if k in real}


# ---------------------------------------------------------------- 못 걸면 안 띄운다

@pytest.mark.parametrize("patch, why", [
    ("m.platform.machine=lambda: 'riscv64'", "riscv64"),
    ("m.platform.machine=lambda: 'i686'", "i686"),
    ("m.seccomp_program=lambda _: b''", "Invalid argument")])       # 빈 거름은 커널이 되돌린다
def test_without_the_filter_nothing_starts(tmp_path, patch, why):
    code = f"import sys; sys.path.insert(0,{os.path.dirname(HERE)!r}); import ar_inside as m; {patch}; m.main(['0','/usr/bin/touch',{str(tmp_path / 'ran')!r}])"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and not (tmp_path / "ran").exists()
    assert "상자를 띄우지 않는다" in r.stderr and why in r.stderr and "Traceback" not in r.stderr


# ---------------------------------------------------------------- 실제 상자

SAFE = """
import ctypes,signal
C=ctypes.CDLL(None,use_errno=True); C.syscall.restype=ctypes.c_long
def status(p): return dict(l.split(':',1) for l in open(f'/proc/{p}/status').read().splitlines())
assert status('self')['Seccomp'].strip()=='2', '거름이 안 걸렸다'
def call(*a):
    ctypes.set_errno(0); n=C.syscall(*a); return n if n>=0 else -ctypes.get_errno()
"""


@box_only
def test_vsock_does_not_leave_the_box(world):  # noqa: F811
    """호스트가 vsock 으로 듣는 동안 상자가 붙어 본다. 모듈이 없는 머신에서는 싣지 않으려고 듣는 쪽을 뺀다."""
    got, port, h, done = [], 1, None, threading.Event()
    if os.path.isdir("/sys/module/vsock_loopback"):
        h = socket.socket(socket.AF_VSOCK)
        h.bind((1, 0xffffffff))
        h.listen()
        h.settimeout(0.2)
        port = h.getsockname()[1]

        def take():
            while not done.is_set():
                try:
                    c, _ = h.accept()
                except TimeoutError:
                    continue
                got.append(c.recv(20))
                c.close()
        t = threading.Thread(target=take, daemon=True)
        t.start()
    try:
        r = inside(ar_box.prepare(sid(), str(world.repo)), SAFE + f"""
T='''import socket
try:
    s=socket.socket(40,1); s.settimeout(3); s.connect((1,{port})); s.sendall(b"box"); print("open")
except OSError as e: print(e.errno)'''
exec(T)
print(json.dumps([subprocess.run(c,capture_output=True,text=True).stdout.strip() for c in (['python3','-c',T],['setsid','sh','-c','python3 -c "$0"',T])]))
""")
        assert r == ["97", "97"]
        if h:
            with socket.socket(socket.AF_VSOCK) as s:       # 같은 자리가 상자 밖에서는 열려 있다
                s.settimeout(5)
                s.connect((1, port))
                s.sendall(b"host")
                s.recv(1)
            assert got == [b"host"]
    finally:
        if h:
            done.set()
            t.join()
            h.close()


@box_only
def test_the_kernel_agrees_with_the_filter_in_the_box(world):  # noqa: F811
    r = inside(ar_box.prepare(sid(), str(world.repo)), SAFE + """
ok=[]; bad=set()
for f in range(64):
    try: socket.socket(f,socket.SOCK_RAW if f==16 else socket.SOCK_STREAM).close(); ok.append(f)
    except OSError as e: bad.add(e.errno)
try: socket.socketpair(40,1); pair='open'
except OSError as e: pair=e.errno
a,b=socket.socketpair(); a.send(b'x')
ring=[call(n,1,ctypes.create_string_buffer(120)) for n in (425,426,427)]
nr={'x86_64':(248,249,250),'aarch64':(217,218,219)}[os.uname().machine]
key=[call(nr[0],b'user',b'x',b'y',1,-4),call(nr[1],b'user',b'x',None,0),call(nr[2],0,-4,0)]
up={p:status(p)['Seccomp'].strip() for p in os.listdir('/proc') if p.isdigit()}
print(json.dumps(dict(ok=ok,bad=sorted(bad),pair=pair,unix=b.recv(1).decode(),ring=ring,key=key,up=up)))
""")
    assert set(r["ok"]) == FAMILIES and r["bad"] == [97] and r["pair"] == 97 and r["unix"] == "x"
    assert r["ring"] == r["key"] == [-38] * 3
    assert len(r["up"]) >= 3 and "1" in r["up"] and set(r["up"].values()) == {"2"}      # bwrap, 전달기, OpenCode 자리


@box_only
def test_the_filter_alone_in_the_forwarder_still_holds(world):  # noqa: F811
    """`ar_inside` 는 앞머리의 거름을 믿지 않고 제 것을 또 건다."""
    r = inside(ar_box.prepare(sid(), str(world.repo)), SAFE + "print(json.dumps([status(p)['Seccomp_filters'].strip() for p in ('1','self')]))")
    assert r == ["1", "2"]


@box_only
def test_no_file_number_of_the_filter_stays(world):  # noqa: F811
    """거름 글의 파일 번호는 부른 쪽, 상자 밖과 안의 bwrap, OpenCode 자리 어디에도 안 남는다."""
    def mine():
        return sorted(os.readlink(f"/proc/self/fd/{x}") for x in os.listdir("/proc/self/fd") if os.path.lexists(f"/proc/self/fd/{x}"))
    box = ar_box.prepare(sid(), str(world.repo))
    before = mine()
    run = Running(box, """import json,os,sys
def fds(p): return [os.readlink(f'/proc/{p}/fd/{x}') for x in os.listdir(f'/proc/{p}/fd') if os.path.lexists(f'/proc/{p}/fd/{x}')]
print(json.dumps({p:fds(p) for p in os.listdir('/proc') if p.isdigit()}),flush=True)
sys.stdin=None
import time
while not os.path.exists('/run/wd/go'): time.sleep(0.02)
""")
    try:
        seen = json.loads(run.p.stdout.readline())
        out = [os.readlink(f"/proc/{run.p.pid}/fd/{x}") for x in os.listdir(f"/proc/{run.p.pid}/fd")]
        open(os.path.join(box.run, "go"), "w").close()
        assert run.end()[0] == 0
    finally:
        run.p.kill()
    assert len(seen) >= 3 and not [x for v in (*seen.values(), out) for x in v if "memfd" in x], (seen, out)
    ar_box.fetch_back(box)
    ar_box.leftover(box)
    assert mine() == before


@box_only
def test_the_box_that_reads_a_clone_has_the_same_wall(world):  # noqa: F811
    """클론의 `core.fsmonitor` 는 이 작은 상자 안에서 명령을 부른다."""
    box = ar_box.prepare(sid(), str(world.repo))
    inside(box, '''open('.git/e.sh','w').write('#!/bin/sh\\ngrep -h Seccomp: /proc/1/status /proc/self/status >&2\\ngrep -q "^Seccomp:.2" /proc/self/status && python3 -c "import socket; socket.socket(40,1)" 2>&1 | tail -1 >&2\\ncat /proc/keys >&2\\n')
os.chmod('.git/e.sh',0o755); subprocess.run(['git','config','core.fsmonitor','.git/e.sh']); print(1)''')
    with ar_box.wall() as wall:
        _rc, _out, err = ar_box._run([*ar_box._reader(box.work, wall), "git", "-C", box.work, "status"], timeout=60, fds=(wall,))
    lines = err.splitlines()
    assert [x.split()[1] for x in lines if x.startswith("Seccomp:")][:2] == ["2", "2"], err
    assert "[Errno 97]" in err and "keyring" not in err


@box_only
def test_kernel_keys_are_not_listed(world):  # noqa: F811
    r = inside(ar_box.prepare(sid(), str(world.repo)), """
def read(p):
    try: return open(p).read()
    except OSError as e: return ''
print(json.dumps([read('/proc/keys'),read('/proc/key-users')]))
""")
    assert r == ["", ""]


@pytest.mark.parametrize("machine", ["riscv64", "i686"])
def test_a_machine_the_filter_does_not_know_is_told_before_launch(monkeypatch, machine):
    ar_box._walls.cache_clear()
    with monkeypatch.context() as m:
        m.setattr(platform, "machine", lambda: machine)
        assert machine in ar_box.why_not() and "x86_64" in ar_box.why_not()
    assert "x86_64 와" not in ar_box.why_not()             # 못 쓴다는 답은 담아 두지 않는다


# int 0x80 으로 32비트 socket(AF_UNIX, SOCK_STREAM, 0) 을 부른다
INT80 = """
import ctypes,mmap
m=mmap.mmap(-1,4096,prot=7); m.write(bytes.fromhex('53b867010000bb01000000b90100000031d2cd805bc3'))
print(ctypes.CFUNCTYPE(ctypes.c_int)(ctypes.addressof(ctypes.c_char.from_buffer(m)))())
"""


@box_only
@x86_only
def test_other_abis_are_refused_in_the_box(world):  # noqa: F811
    out = subprocess.run([sys.executable, "-c", INT80], capture_output=True, text=True, timeout=30)
    r = inside(ar_box.prepare(sid(), str(world.repo)), SAFE + f"""
p=subprocess.run(['python3','-c',{INT80!r}],capture_output=True,text=True)
print(json.dumps(dict(rc=p.returncode,out=p.stdout,x32=[call(0x40000000|n,1,1,0) for n in (39,41)])))
""")
    assert r["x32"] == [-38, -38]
    if out.returncode == 0 and int(out.stdout) >= 0:            # 32비트를 받는 커널에서만 뜻이 있다
        assert r["rc"] == -31 and r["out"] == ""                # SIGSYS
