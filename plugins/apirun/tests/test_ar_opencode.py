"""OpenCode 받기(`bin/apirun-opencode`, 이슈 #20637) — 이 머신 안의 가짜 npm 등록부로 잰다."""
import base64
import fcntl
import hashlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import signal
import sys
import tarfile
import threading
import types

import pytest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

import ar_conf  # noqa: E402

_l = importlib.machinery.SourceFileLoader("apirun_opencode", os.path.join(PLUGIN, "bin", "apirun-opencode"))
oc = importlib.util.module_from_spec(importlib.util.spec_from_loader(_l.name, _l))
_l.exec_module(oc)


def tgz(*members):
    """(이름, 내용 또는 TarInfo 를 고치는 함수) 로 꾸러미를 만든다."""
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for name, body in members:
            i = tarfile.TarInfo(name)
            if callable(body):
                body(i)
                t.addfile(i)
            else:
                i.size = len(body)
                t.addfile(i, io.BytesIO(body))
    return b.getvalue()


GOOD = tgz(("package/package.json", b"{}"), ("package/bin/opencode", b"#!/bin/sh\necho hi\n"), ("../../evil", b"x"))


@pytest.fixture
def reg(tmp_path, monkeypatch):
    """등록부. `versions[판]` 은 꾸러미 바이트, `edit(d)` 는 답을 고친다."""
    r = types.SimpleNamespace(versions={"1.0.0": GOOD}, latest="1.0.0", edit=lambda d: d, seen=[], redirect="")

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            r.seen.append(self.path)
            body, code = b"no", 404
            if self.path.startswith("/t/"):
                if r.redirect:
                    self.send_response(302)
                    self.send_header("Location", r.redirect)
                    self.end_headers()
                    return
                body, code = r.versions[self.path[3:]], 200
            elif self.path.startswith("/@opencode%2fcli-linux-"):
                v = self.path.rpartition("/")[2]
                v = r.latest if v == "latest" else v
                if v in r.versions:
                    integ = "sha1-x sha512-" + base64.b64encode(hashlib.sha512(r.versions[v]).digest()).decode()
                    d = {"version": v, "dist": {"tarball": f"{r.url}/t/{v}", "integrity": integ}}
                    body, code = json.dumps(r.edit(d)).encode(), 200
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    r.url = f"http://127.0.0.1:{srv.server_port}"
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(oc, "PROBE", str(tmp_path / "probe.py"))
    r.top = tmp_path / "wd" / "apirun" / "opencode"

    def probe(body):
        (tmp_path / "probe.py").write_text(body)
    r.probe = probe
    probe("raise SystemExit(0)")
    r.install = lambda *a: oc.main(["install", "--registry", r.url, *a])
    yield r
    srv.shutdown()
    srv.server_close()
    t.join(5)


def names(top):
    return sorted(n for n in os.listdir(top) if n != ".lock") if os.path.isdir(top) else []


def test_install_unpacks_only_the_binary_and_switches(reg, tmp_path, capsys):
    reg.probe(f"import sys; open({str(tmp_path / 'args')!r},'w').write(' '.join(sys.argv[1:]))")
    assert reg.install() == 0
    b = reg.top / "1.0.0" / "opencode"
    assert ar_conf.opencode_bin() == str(b) and b.read_bytes().startswith(b"#!/bin/sh") and b.stat().st_mode & 0o777 == 0o755
    assert names(reg.top) == ["1.0.0", "current"] and os.listdir(reg.top / "1.0.0") == ["opencode"]
    assert (tmp_path / "args").read_text() == f"--opencode {b}"
    assert not (tmp_path / "evil").exists() and not (tmp_path / "wd" / "evil").exists()
    assert oc.main(["status"]) == 0 and "쓰는 판: 1.0.0" in capsys.readouterr().out
    n = len(reg.seen)
    assert reg.install() == 0 and [p for p in reg.seen[n:] if p.startswith("/t/")] == []       # 이미 있으면 다시 받지 않는다


def test_new_version_switches_only_when_probe_is_green(reg, capsys):
    assert reg.install() == 0
    reg.versions["1.1.0"], reg.latest = GOOD, "1.1.0"
    reg.probe("raise SystemExit(7)")
    assert reg.install() == oc.PROBE_RC
    assert os.readlink(reg.top / "current") == "1.0.0" and "rc=7" in capsys.readouterr().err
    reg.probe("")
    assert reg.install() == 0 and os.readlink(reg.top / "current") == "1.1.0"
    assert reg.install("--version", "1.0.0") == 0 and os.readlink(reg.top / "current") == "1.0.0"


def test_probing_the_version_in_use_changes_nothing(reg, tmp_path):
    assert oc.main(["probe"]) == 1                              # 쓰는 판이 없다
    assert reg.install() == 0
    reg.versions["1.1.0"], reg.latest = GOOD, "1.1.0"
    n = len(reg.seen)
    reg.probe(f"import sys; open({str(tmp_path / 'args')!r},'w').write(' '.join(sys.argv[1:]))")
    assert oc.main(["probe", "--probe-deadline", "240"]) == 0
    assert (tmp_path / "args").read_text() == f"--opencode {reg.top / '1.0.0' / 'opencode'} --deadline 240"
    reg.probe("raise SystemExit(1)")
    assert oc.main(["probe"]) == oc.PROBE_RC
    assert len(reg.seen) == n and names(reg.top) == ["1.0.0", "current"] and os.readlink(reg.top / "current") == "1.0.0"


def test_a_longer_deadline_waits_longer(reg, monkeypatch):
    monkeypatch.setattr(oc, "PROBE_SEC", 0.1)
    reg.probe("import time; time.sleep(1)")
    assert reg.install("--probe-deadline", "5") == 0 and os.readlink(reg.top / "current") == "1.0.0"


def test_missing_probe_refuses_before_downloading(reg, capsys):
    os.unlink(oc.PROBE)
    assert reg.install() == 1 and reg.seen == [] and "--no-probe" in capsys.readouterr().err
    assert reg.install("--no-probe") == 0 and os.readlink(reg.top / "current") == "1.0.0"


def test_slow_probe_does_not_switch(reg, monkeypatch):
    monkeypatch.setattr(oc, "PROBE_SEC", 0.3)
    reg.probe("import time; time.sleep(30)")
    assert reg.install() == oc.PROBE_RC and names(reg.top) == ["1.0.0"]


def cleaning_probe(reg, tmp_path):
    """SIGTERM 을 받아 치우고 끝나는 점검 — 진짜 점검이 하는 것. `kill` 이면 치웠다는 파일이 안 생긴다."""
    ready, cleaned = tmp_path / "ready", tmp_path / "cleaned"
    reg.probe(f"""import signal, sys, time
def stop(*_):
    time.sleep(0.2)
    open({str(cleaned)!r}, 'w').close()
    sys.exit(1)
signal.signal(signal.SIGTERM, stop)
open({str(ready)!r}, 'w').close()
time.sleep(30)
""")
    return ready, cleaned


def test_slow_probe_is_asked_to_clean_up(reg, tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "PROBE_SEC", 1.0)
    _ready, cleaned = cleaning_probe(reg, tmp_path)
    assert reg.install() == oc.PROBE_RC and cleaned.exists()


@pytest.mark.parametrize("signum, raised", [(signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, SystemExit)])
def test_interrupted_install_lets_the_probe_clean_up(reg, tmp_path, signum, raised):
    ready, cleaned = cleaning_probe(reg, tmp_path)
    before = signal.getsignal(signal.SIGTERM)

    def later():
        while not ready.exists() and not done.wait(0.02):
            pass
        if not done.is_set():
            signal.pthread_kill(threading.main_thread().ident, signum)
    done = threading.Event()
    threading.Thread(target=later, daemon=True).start()
    try:
        with pytest.raises(raised):
            reg.install()
    finally:
        done.set()
    assert cleaned.exists() and names(reg.top) == ["1.0.0"] and signal.getsignal(signal.SIGTERM) == before


def _set(**k):
    def edit(d):
        d["dist"].update({x: v for x, v in k.items() if x != "version"})
        d.update({x: v for x, v in k.items() if x == "version"})
        return d
    return edit


@pytest.mark.parametrize("edit, word", [
    (_set(integrity="sha512-" + base64.b64encode(b"x" * 64).decode()), "다르다"),
    (_set(integrity="sha1-abc"), "sha512"), (_set(integrity=None), "sha512"), (_set(integrity="sha512-YQ=="), "이상"),
    (_set(version="../../x"), "이상"), (_set(version="1.0"), "이상"), (_set(tarball="http://x.example/a"), "https"),
    (_set(tarball="file:///etc/passwd"), "https"), (lambda d: [], "sha512")])
def test_bad_registry_answers_leave_nothing(reg, capsys, edit, word):
    reg.edit = edit
    assert reg.install() == 1
    assert word in capsys.readouterr().err and names(reg.top) == []


def test_redirect_to_plain_http_is_refused(reg, capsys):
    reg.redirect = "http://x.example/a"
    assert reg.install() == 1 and "안전하지 않은" in capsys.readouterr().err and names(reg.top) == []


def _link(i):
    i.type, i.linkname = tarfile.SYMTYPE, "/bin/sh"


@pytest.mark.parametrize("body", [tgz(("package/bin/opencode", _link)), tgz(("package/bin/other", b"x")), tgz(("package/bin/opencode", b"")),
                                  b"not a tar", GOOD[:60]], ids=["link", "other", "empty", "text", "cut"])
def test_bad_packages_leave_nothing(reg, body):
    reg.versions["1.0.0"] = body
    assert reg.install() == 1 and names(reg.top) == []


def test_size_limits(reg, monkeypatch, capsys):
    monkeypatch.setattr(oc, "TGZ_MAX", 10)
    assert reg.install() == 1 and "너무 크다" in capsys.readouterr().err and names(reg.top) == []


def test_version_argument_and_unknown_version(reg, capsys):
    assert reg.install("--version", "../x") == 1 and reg.seen == []
    assert reg.install("--version", "9.9.9") == 1 and "404" in capsys.readouterr().err


def test_check_only_asks_for_the_latest(reg, capsys):
    assert oc.main(["check", "--registry", reg.url]) == 0
    assert capsys.readouterr().out == "1.0.0\n" and not reg.top.exists() and len(reg.seen) == 1


def test_a_stopped_download_leaves_nothing(reg, monkeypatch):
    monkeypatch.setattr(oc, "download", lambda *a: os.kill(os.getpid(), signal.SIGTERM))
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        reg.install()
    assert names(reg.top) == [] and signal.getsignal(signal.SIGTERM) == before


def test_two_installs_do_not_overlap(reg, capsys):
    assert reg.install() == 0
    with open(reg.top / ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert reg.install() == 1 and "다른 받기" in capsys.readouterr().err


def test_status_without_anything(reg, capsys):
    assert oc.main(["status"]) == 1
    out = capsys.readouterr().out
    assert "apirun-opencode install" in out and "없음" in out


@pytest.mark.parametrize("machine, flags, libc, want", [
    ("x86_64", "fpu avx2 bmi", "glibc", "x64"), ("x86_64", "fpu avx", "glibc", "x64-baseline"), ("x86_64", "avx2", "", "x64-musl"),
    ("AMD64", "", "", "x64-baseline-musl"), ("aarch64", "", "glibc", "arm64"), ("arm64", "", "", "arm64-musl")])
def test_package_name(tmp_path, machine, flags, libc, want):
    (tmp_path / "c").write_text(f"processor : 0\nflags\t\t: {flags}\n")
    assert oc.package(machine, str(tmp_path / "c"), libc) == "@opencode/cli-linux-" + want


def test_unknown_machine():
    with pytest.raises(oc.Fail):
        oc.package("riscv64")
