"""상자 안의 플러그인 `oc_plugin/index.js`(이슈 #20643) — node 로 훅만 불러 잰다. 실물 OpenCode 에 실리는 것은 `probe.py` 가 잰다.

여기서 재는 것은 실물로 만들기 어려운 갈래다. 막이가 깨지거나 글 파일이 없을 때 조용히 지나가는가, `workdir` 의 `~` 를 푸는가."""
import json
import os
import shutil
import subprocess

import pytest

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "oc_plugin", "index.js")
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE or not os.path.exists("/usr/bin/python3"), reason="node 가 없다")

DRIVE = """
import plugin from "./plugin.mjs"
const [options, calls, directory] = JSON.parse(process.argv[2])
const hooks = {}
await plugin.setup({ options, location: { directory },
  session: { hook: async (n, f) => (hooks[n] = f) }, tool: { hook: async (n, f) => (hooks[n] = f) } })
const out = []
for (const [name, event] of calls) {
  try {
    if (name === "context") { const e = { system: [], ...event }; await hooks.context(e); out.push(e.system.map((p) => p.text)) }
    else { await hooks["execute.before"](event); out.push("") }
  } catch (x) { out.push("THROWN " + x.message) }
}
console.log(JSON.stringify(out))
"""


@pytest.fixture
def drive(tmp_path):
    shutil.copy(PLUGIN, tmp_path / "plugin.mjs")
    (tmp_path / "drive.mjs").write_text(DRIVE, encoding="utf-8")

    def run(options, calls, directory="/srv/repo", home="/srv/boxhome"):
        p = subprocess.run([NODE, str(tmp_path / "drive.mjs"), json.dumps([options, calls, directory])], capture_output=True,
                           text=True, timeout=30, env={**os.environ, "HOME": home})
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)
    return run


def guard(tmp_path, body):
    p = tmp_path / "guard.py"
    p.write_text("import json,os,sys\ndata = json.load(sys.stdin)\n" + body, encoding="utf-8")
    return str(p)


DENY = """print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'deny',
    'permissionDecisionReason': json.dumps([data['tool_name'], data['tool_input']['command'], data['cwd'], os.environ.get('GIVEN')])}}))"""


def shell(command="ls", **more):
    return ["tool", {"tool": "shell", "input": {"command": command, **more}}]


def test_the_main_session_and_a_helper_get_their_own_text(drive, tmp_path):
    (tmp_path / "rules-main.md").write_text("긴 글", encoding="utf-8")
    (tmp_path / "rules-sub.md").write_text("짧은 글", encoding="utf-8")
    calls = [["context", {"sessionID": "ses_a"}], ["context", {"sessionID": "ses_b"}]]
    assert drive({"dir": str(tmp_path)}, calls) == [["긴 글"], ["긴 글"]]       # 주 세션을 아직 모른다
    (tmp_path / "main-session").write_text("ses_a", encoding="utf-8")
    assert drive({"dir": str(tmp_path)}, calls) == [["긴 글"], ["짧은 글"]]
    (tmp_path / "rules-sub.md").unlink()
    assert drive({"dir": str(tmp_path)}, calls) == [["긴 글"], []]
    assert drive({}, calls) == [[], []]


def test_a_refusal_carries_what_the_guard_said_and_where_the_shell_runs(drive, tmp_path):
    options = {"guard": guard(tmp_path, DENY), "env": {"GIVEN": "저장소"}}
    calls = [shell("git x"), shell(workdir="sub"), shell(workdir="/abs"), shell(workdir="~/w"), shell(workdir="~")]
    got = [json.loads(x.removeprefix("THROWN ")) for x in drive(options, calls)]
    assert got[0] == ["Bash", "git x", "/srv/repo", "저장소"]
    assert [g[2] for g in got[1:]] == ["/srv/repo/sub", "/abs", "/srv/boxhome/w", "/srv/boxhome"]


@pytest.mark.parametrize("body", [
    "sys.exit(1)",
    "print('not json')",
    "print('null')",
    "print(json.dumps({'hookSpecificOutput': {'additionalContext': 'x'}}))",
    "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'allow'}}))",
])
def test_a_guard_that_does_not_say_deny_lets_the_command_through(drive, tmp_path, body):
    assert drive({"guard": guard(tmp_path, body)}, [shell()]) == [""]


def test_what_is_not_a_shell_command_is_not_asked_about(drive, tmp_path):
    calls = [["tool", {"tool": "write", "input": {"command": "x"}}], ["tool", {"tool": "shell", "input": {}}],
             ["tool", {"tool": "shell"}]]
    assert drive({"guard": guard(tmp_path, DENY)}, calls) == ["", "", ""]
    assert drive({}, [shell()]) == [""]
    assert drive({"guard": str(tmp_path / "none.py")}, [shell()]) == [""]
