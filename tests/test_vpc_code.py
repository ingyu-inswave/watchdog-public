"""코드가 하나도 없는 작업자가 다리 하나로 갖춰지는 것을 가상 PC 둘에서 운영의 명령 그대로 본다(이슈 #20676 판 4). 틀은 `tests/vpc/` 다.

w1 에는 `~/.local/share/watchdog-pc/pcagent.py` 한 파일과 가짜 `claude` 뿐이다. 관제소는 이 나무의 진짜 묶음을 보낸다. 여기서 못 보는 것: 진짜 회선으로
보내는 시간, 진짜 `claude` 의 플러그인 등록, systemd."""
import json
import os
import re
import time

import pytest

import pclink
import vpc
from test_pcagent_code import CLAUDE

TOP = ".local/share/watchdog-pc"
TOKEN = "tok-" + "9b2c" * 8
CONSOLE = """
import http.server
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"console " + self.path.encode())
web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
print("port", web.server_address[1], flush=True)
web.serve_forever()
"""
# w1 의 명령 — 받은 코드와 사이트 설정만으로 콘솔에 닿는다
COMMAND = """
sys.path[0] = os.path.expanduser("~/.local/share/watchdog-pc/code")
import config, owner
assert config.__file__.startswith(sys.path[0]), config.__file__
print(owner.pc_name(), config.console_opener(config.cli_base()).open(config.cli_base() + "/x", timeout=20).read().decode())
"""
CALL = """
import base64, hashlib, errand
data = sys.argv[2].encode()
print(errand.call("w1", "put", {"path": "7/" + sys.argv[1], "off": 0, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                                "data": base64.b64encode(data).decode()})["done"])
"""
# 도는 부탁 — 짧은 호출(`say`)이 부르는 가짜 `claude -p` 는 시험이 `slow-go` 를 놓을 때까지 돈다. 길이가 정해진 부탁을 쓰면 기계가 밀려 새 코드가
# 그보다 늦게 놓일 때 옛 자식이 먼저 끝나, 둘이 함께 있는 때가 아예 안 온다(이슈 #20778)
SLOW_CLAUDE = CLAUDE + """elif a.startswith("-p "):
    import time
    open(os.path.join(home, "slow-on"), "w").close()
    while not os.path.exists(os.path.join(home, "slow-go")):
        time.sleep(0.1)
"""
SAY = """
import errand
try:
    print("answer", errand.call("w1", "say", {"what": "summary", "model": "haiku", "effort": "", "prompt": "느린 것", "limit": 600}, id=sys.argv[1], timeout=600))
except errand.Unsure:
    print("unsure")
"""
SLOW_ID = "a" * 32


def _want(tower):
    return json.loads(tower.read(".watchdog/run/pc-code/want.json"))


def _coded(b, code, sec=90):
    t0 = time.monotonic()
    vpc.wait(lambda: (r := b.row()).get("code", {}).get("at") == code and not r["code"]["now"] and r["errand"]["up"], sec, f"w1 의 코드 {code[:8]}")
    return round(time.monotonic() - t0, 1)


def _errands(w1):
    """w1 에서 도는 부탁의 자식들의 폴더 이름."""
    # `2>/dev/null` 이 앞이다 — 뒤면 훑는 사이 끝난 프로세스를 못 연 셸의 말이 이름에 섞인다
    out = w1.run("for p in /proc/[0-9]*; do tr '\\0' ' ' 2>/dev/null < $p/cmdline | grep -q 'errand[.]py serve' && readlink $p/cwd; done; true").stdout
    return sorted(os.path.basename(x) for x in out.split())


def _play():
    if why := vpc.missing():
        return {"skip": why}
    told = {}
    with vpc.Lab() as lab:
        try:
            _scene(lab, told)
        except BaseException as e:  # noqa: BLE001
            import traceback
            return {"bad": traceback.format_exc() + f"\n{type(e).__name__}\n" + lab.tails(), "told": told}
    print("코드 놓기:", json.dumps(told, ensure_ascii=False))
    return {"bad": "", "told": told}


def _scene(lab, told):
    tower, w1 = lab.pc("tower"), lab.pc("w1")
    w1.start_sshd()
    with open(os.path.join(vpc.WD, "pcagent.py"), encoding="utf-8") as f:
        w1.write(TOP + "/pcagent.py", f.read(), 0o755)
    w1.write(".local/bin/claude", SLOW_CLAUDE, 0o755)
    wire = lab.wire(tower, w1, agent=f"{vpc.HOME}/{TOP}/pcagent.py")
    for pc, here in ((tower, True), (w1, False)):
        pc.py("import owner\nowner.write(sys.argv[1] == 'True', 3, 'tower')", here)
    web = tower.spawn(tower.py_argv(CONSOLE), "console")
    vpc.wait(lambda: web.text().startswith("port "), 30, "콘솔 대신 서는 것")
    port = web.text().split()[1]
    tower.write(".watchdog/token", TOKEN + "\n")
    tower.write(".watchdog/site.toml", f'[console]\nbind = "127.0.0.1"\nport = {port}\nurl = "http://198.51.100.7:{port}"\n')
    tower.spawn([vpc.PYTHON, vpc.CODE + "/dbdoor.py", "serve"], "door")

    def prepare(dep):
        tower.run([vpc.PYTHON, vpc.CODE + "/pccode.py", "prepare", "--deploy", dep, "--src", vpc.CODE])
        return _want(tower)["code"]
    one = prepare(vpc.CODE)

    # 처음 — 사이트 설정, 코드, 등록, 부탁
    b = lab.bridge(tower, "w1", feed=True, errand=True)
    told["first_sec"] = _coded(b, one)
    told["put_sec"] = float(re.search(r"놓았다\(([0-9.]+)초\)", b.text())[1])
    told["mb"] = round(os.path.getsize(tower.path(f".watchdog/run/pc-code/{one}.tgz")) / 1e6, 1)
    assert _errands(w1) == ["code-" + one]
    assert tower.py(CALL, "1", "처음") == "True"
    assert w1.py(COMMAND) == "w1 console /x"
    assert w1.run([f"{vpc.HOME}/.local/bin/watchdog", "url"]).stdout.strip().startswith(f"http://198.51.100.7:{port}")
    assert "plugin install watchdog@watchdog --scope user" in w1.read("claude-calls")
    assert w1.read("market") == f"{vpc.HOME}/{TOP}/code"

    # 둘째 묶음 — 도는 부탁이 있는 가운데 온다
    tower.py("import tarfile\ntarfile.open(os.path.expanduser(sys.argv[1])).extractall(os.path.expanduser('~/dep'), filter='data')", f"~/.watchdog/run/pc-code/{one}.tgz")
    tower.write("dep/code/CLAUDE.md", "둘째\n")
    want = tower.path(".watchdog/run/pc-code/want.json")
    two = _hidden(tower, want)
    slow = tower.spawn(tower.py_argv(SAY, SLOW_ID), "slow")
    vpc.wait(lambda: b.row()["errand"]["running"] == 1 and w1.exists("slow-on"), 30, "느린 부탁이 도는 것")
    os.replace(want + ".two", want)
    vpc.wait(lambda: _errands(w1) == sorted(["code-" + one, "code-" + two]), 60, "옛 자식과 새 자식이 함께 있는 것")
    w1.write("slow-go", "")
    told["second_sec"] = _coded(b, two)
    assert tower.py(CALL, "2", "둘째") == "True"
    vpc.wait(lambda: _errands(w1) == ["code-" + two], 40, "옛 자식이 끝나는 것")
    assert slow.wait(30) == 0
    end = tower.py("import errand, json\nprint(json.dumps(errand.ask_what('w1', sys.argv[1])))", SLOW_ID)
    told["slow"] = [slow.text().split()[0], *json.loads(end)]
    assert told["slow"][1:] == ["done", {"rc": 0}], f"돌던 부탁이 옛 폴더에서 끝까지 안 갔다: {end}"
    assert len([ln for ln in b.text().splitlines() if "] 이어짐" in ln]) == 1        # 다리는 그대로다

    # 셋째 — 받는 가운데 w1 의 전원이 나간다
    tower.run(["cp", "-a", f"{vpc.HOME}/dep", f"{vpc.HOME}/dep3"])        # 둘째의 배포 사본을 고치면 다리가 묵은 것으로 알고 스스로 짓는다
    tower.write("dep3/code/CLAUDE.md", "셋째\n")
    three = prepare(vpc.HOME + "/dep3/code")
    vpc.wait(lambda: w1.exists(f"{TOP}/code-{three}.new"), 60, "셋째를 받기 시작하는 것")
    w1.kill()
    assert os.readlink(w1.path(TOP + "/code")) == "code-" + two and not w1.exists(f"{TOP}/code-{three}")
    wire.cut()
    w1.boot()
    w1.start_sshd()
    wire.restore()
    told["after_power_sec"] = _coded(b, three)
    assert sorted(n for n in os.listdir(w1.path(TOP)) if n.startswith("code-") and len(n) == 37) == sorted("code-" + x for x in (one, two, three))
    assert not [n for n in os.listdir(w1.path(TOP)) if n.endswith(".new")]
    assert tower.py(CALL, "3", "셋째") == "True" and _errands(w1) == ["code-" + three]

    # 토큰은 두 PC 의 토큰 파일에만
    holds = []
    for pc in (tower, w1):
        for top in (pc.home, pc.logs):
            for d, _, names in os.walk(top):
                for n in names:
                    p = os.path.join(d, n)
                    if os.path.isfile(p) and not os.path.islink(p):
                        with open(p, "rb") as f:
                            if TOKEN.encode() in f.read():
                                holds.append((pc.name, os.path.relpath(p, pc.home)))
    assert sorted(holds) == [("tower", ".watchdog/token"), ("w1", ".watchdog/token")], holds
    assert w1.read(".watchdog/token") == TOKEN + "\n" and os.stat(w1.path(".watchdog/token")).st_mode & 0o777 == 0o600


def _hidden(tower, want):
    """둘째를 지어 두되 다리에는 아직 첫째를 보인다 → 둘째의 지문. 짓는 동안 잠깐 보이는 것을 막으려고 다른 상태 뿌리에서 짓는다."""
    tower.run(["mkdir", "-p", "-m", "700", f"{vpc.HOME}/other/run"])
    for n in ("owner.json", "site.toml", "token"):
        tower.write(f"other/{n}", tower.read(f".watchdog/{n}"))
    tower.run(["env", f"WATCHDOG_HOME={vpc.HOME}/other", vpc.PYTHON, vpc.CODE + "/pccode.py", "prepare", "--deploy", vpc.HOME + "/dep/code", "--src", vpc.CODE])
    got = json.loads(tower.read("other/run/pc-code/want.json"))["code"]
    os.rename(tower.path(f"other/run/pc-code/{got}.tgz"), os.path.join(os.path.dirname(want), got + ".tgz"))
    os.rename(tower.path("other/run/pc-code/want.json"), want + ".two")
    tower.run(["rm", "-rf", f"{vpc.HOME}/other"])
    return got


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    got = vpc.once(tmp_path_factory, "code", _play)
    if "skip" in got:
        pytest.skip(f"가상 PC 를 못 세운다 — {got['skip']}")
    return got


def test_a_bare_worker_is_equipped_and_follows_every_deploy(play):
    """사이트 설정, 코드, 등록이 차례로 놓이고 부탁에 답한다. 둘째 묶음이 오면 다음 부탁은 새 폴더에서 돌고 돌던 것은 옛 폴더에서 끝난다. 받는 가운데
    전원이 나가도 앞의 것이 남고, 켜면 마저 받는다. 토큰은 토큰 파일에만 있다."""
    if play["bad"]:
        pytest.fail(play["bad"], pytrace=False)
    assert play["told"]["put_sec"] < 60 and pclink.CODE_SEC["put"] > 60
