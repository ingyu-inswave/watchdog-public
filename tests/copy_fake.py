"""가짜 사본 PC(이슈 #20676) — 빈 홈에 `pcagent.py` 를 깔고, 그것을 강제 명령처럼 부르는 가짜 ssh 를 준다.

진짜 PC 와 사용자 매니저에는 닿지 않는다. rsync 는 `-e fake.ssh`, git 은 `env=fake.git_env()`, `pcs.call`·`call_raw` 는
`config.PC_SSH_BIN = fake.ssh` 로 붙인다.
"""
import json
import os
import pathlib
import shlex
import subprocess
import sys

WD = pathlib.Path(__file__).resolve().parent.parent
RUN = str(WD / "tests" / "scriptrun.py")                  # 스크립트를 부를 때마다 다시 컴파일하지 않게 한다
TARGET = "fakepc"                                        # 가짜 ssh 는 대상 이름을 안 본다

# 진짜 ssh 처럼 대상 뒤의 낱말을 빈칸으로 이어 한 글로 보낸다. `-o`·`-i`·`-p`·`-l` 만 값을 하나 먹는다.
_SSH = """#!{py} -IS
import json, os, sys
args, i = sys.argv[1:], 0
while i < len(args) and args[i].startswith("-"):
    i += 2 if args[i] in ("-o", "-i", "-p", "-l") else 1
cmd, base = " ".join(args[i + 1:]), {base!r}
with open(os.path.join(base, "ssh.log"), "a") as fh:
    fh.write(json.dumps(cmd) + "\\n")
try:
    fails = json.load(open(os.path.join(base, "fails.json")))
except FileNotFoundError:
    fails = []
for prefix, rc, err in fails:
    if cmd.startswith(prefix):
        sys.stderr.write(err + "\\n")
        sys.exit(rc)
env = {{k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "DBUS_", "GIT_", "RSYNC_"))}}
env.update(HOME={home!r}, SSH_ORIGINAL_COMMAND=cmd, SSH_CONNECTION="x", PATH={bin!r} + ":" + env["PATH"])
os.chdir({home!r})
os.execve({py!r}, [{py!r}, {run!r}, {agent!r}], env)
"""
# 유닛을 띄우는 대신 그 자리에서 끝까지 돈다 — 시험이 기다릴 것이 없다.
_SYSTEMD_RUN = """#!{py} -IS
import json, os, subprocess, sys
args, i = sys.argv[1:], 0
with open(os.path.join({base!r}, "units.log"), "a") as fh:
    fh.write(json.dumps(args) + "\\n")
while args[i].startswith("--"):
    i += 1
env = {{k: v for k, v in os.environ.items() if not k.startswith("SSH_")}}
with open(os.path.join({base!r}, "unit.out"), "ab") as out:
    subprocess.run(args[i:], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
"""


class FakePC:
    """`home` 이 그 PC 의 홈이고 `copy` 가 사본 폴더다."""

    def __init__(self, base):
        self.base = pathlib.Path(base)
        self.home = self.base / "home"
        self.root = self.home / ".local" / "share" / "watchdog-pc"
        self.copy = self.root / "copy"
        self.agent = self.root / "pcagent.py"
        self.root.mkdir(parents=True)
        self.agent.write_bytes((WD / "pcagent.py").read_bytes())
        tools = self.base / "bin"
        tools.mkdir()
        self.ssh = str(self.base / "ssh")
        names = {"py": sys.executable, "base": str(self.base), "home": str(self.home), "bin": str(tools),
                 "agent": str(self.agent), "run": RUN}
        self._exe(self.ssh, _SSH.format(**names))
        self._exe(tools / "systemd-run", _SYSTEMD_RUN.format(**names))
        self._exe(tools / "systemctl", "#!/bin/sh\necho ActiveState=inactive\n")

    @staticmethod
    def _exe(path, text):
        path = pathlib.Path(path)
        path.write_text(text)
        path.chmod(0o755)

    def call(self, words, input=b""):
        """동사 한 번 → `(rc, 표준 출력 바이트, 표준 오류 글)`. `words` 는 낱말 목록이나 ssh 로 갈 글 그대로."""
        text = words if isinstance(words, str) else " ".join(words)
        p = subprocess.run([self.ssh, TARGET, text], input=input, capture_output=True, timeout=120)
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")

    def ask(self, words, input=b""):
        """`call` 의 답 JSON."""
        return json.loads(self.call(words, input)[1])

    def rsync(self, *args, input=b""):
        """`rsync -e <가짜 ssh> --rsync-path=copy-rsync <args>` → `CompletedProcess`. 자리는 `fake.at("state/files/")` 로 적는다."""
        return subprocess.run(["rsync", "-e", shlex.quote(self.ssh), "--rsync-path=copy-rsync", *map(str, args)],
                              input=input, capture_output=True, timeout=120)

    @staticmethod
    def at(rel):
        return TARGET + ":" + rel

    @staticmethod
    def git_url(key):
        return TARGET + ":.local/share/watchdog-pc/copy/repo/" + key + ".git"

    def git_env(self):
        # `GIT_SSH_VARIANT` 이 없으면 git 이 종류를 알아보려고 `ssh -G` 를 한 번 더 부른다
        return dict(os.environ, GIT_SSH_COMMAND=shlex.quote(self.ssh), GIT_SSH_VARIANT="ssh")

    def fail_on(self, *rows):
        """`(명령 글의 앞머리, rc, 표준 오류)` 로 시작하는 부름을 pcagent 에 안 보내고 지게 한다. 인자가 없으면 모두 푼다."""
        (self.base / "fails.json").write_text(json.dumps(rows))

    def patch_agent(self, old, new):
        """깔린 프로그램의 글을 바꾼다 — 낡은 판(`AGENT_VERSION = 9` → 5)이나 디스크 모자람을 꾸밀 때."""
        src = self.agent.read_text(encoding="utf-8")
        assert src.count(old) == 1, (src.count(old), old)
        self.agent.write_text(src.replace(old, new), encoding="utf-8")

    def _rows(self, name):
        path = self.base / name
        return [json.loads(ln) for ln in path.read_text().splitlines()] if path.exists() else []

    def commands(self):
        """지금까지 받은 `SSH_ORIGINAL_COMMAND` 들."""
        return self._rows("ssh.log")

    def units(self):
        """`systemd-run` 으로 띄운 인자들."""
        return self._rows("units.log")
