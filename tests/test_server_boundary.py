"""서버 모듈의 import 경계(이슈 #2294 판 B 3.1) — 서버는 콘솔 모듈과 플러그인을 건너서도 싣지 않는다.

서버(`server/`)는 뿌리 모듈(`tracker`·`people`·`issue_report`·`issue_file`·`repos`·`sitecfg`·`config`·`defaults`·
`teamrange` 등과, 표준 라이브러리만 쓰고 아무것도 import 하지 않는 그림 모듈 `qr`)만 import 한다. 콘솔 모듈(`console`·`issues`·`ui`·`codeview`·`plugin_registry`)이 건너 import 로라도
딸려 오면 서버가 화면·플러그인 등록부를 싣고, 콘솔을 고치는 커밋이 서버를 깨뜨린다. 그래서 두 겹으로 잰다.

1. **정적 그래프** — `server/*.py` 에서 시작해 모듈 맨 위(import 때 도는) import 를 끝까지 따라간 닫힘에 금지 모듈이
   없다. 함수 안의 늦은 import 는 그 함수를 부를 때만 돌므로 세지 않는다 — 대신 2 가 실제로 실리는 것을 잰다.
2. **실제 실림** — 새 파이썬에서 서버 모듈을 모두 싣고 서버를 세우고 `health` 를 부른 뒤 `sys.modules` 에 금지
   모듈이 없다(늦은 import 가 서버 길에서 돌면 여기서 잡힌다).

서버는 팀 주기 작업의 일정과 장부(`server/tjobs.py`, 이슈 #20223)를 들어도 아무것도 실행하지 않고 바깥으로 나가지 않는다 —
실행은 143 작업 실행기가 하고, 그 원칙(세션·계정 없음, 자기 머신 저장소가 선언한 유닛만, 한 저장소만)은 CLAUDE.md 「팀 서버」."""
import ast
import json
import os
import pathlib
import re
import subprocess
import sys

WD = pathlib.Path(__file__).resolve().parent.parent
SERVER = WD / "server"
FORBIDDEN = ("console", "issues", "ui", "codeview", "plugin_registry")


def _top_modules():
    return {p.stem for p in WD.glob("*.py")}


def _top_level_imports(path, roots):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for a in node.names:
                out.add(a.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module)
            if node.module == "server":
                out.update(f"server.{a.name}" for a in node.names)
    res = set()
    for name in out:
        head = name.split(".")[0]
        if name.startswith("server.") and (SERVER / f"{name.split('.', 1)[1]}.py").is_file():
            res.add(name)
        elif head in roots:
            res.add(head)
    return res


def _file_of(mod):
    if mod.startswith("server."):
        return SERVER / f"{mod.split('.', 1)[1]}.py"
    return WD / f"{mod}.py"


def test_static_graph_has_no_console_module():
    roots = _top_modules()
    start = [f"server.{p.stem}" for p in SERVER.glob("*.py") if p.stem != "__init__"]
    assert start, "server/ 에 모듈이 없다"
    parent = {m: None for m in start}
    stack = list(start)
    while stack:
        m = stack.pop()
        for d in _top_level_imports(_file_of(m), roots):
            if d not in parent:
                parent[d] = m
                stack.append(d)
    bad = []
    for f in FORBIDDEN:
        if f in parent:
            chain, x = [f], f
            while parent[x]:
                x = parent[x]
                chain.append(x)
            bad.append(" <- ".join(chain))
    assert not bad, "서버가 콘솔 모듈을 건너 import 한다:\n" + "\n".join(bad)


def test_runtime_modules_after_health(tmp_path):
    """새 파이썬에서 서버를 세우고 health 를 부른 뒤 실린 모듈을 본다 — 플러그인 경로도 비운다."""
    code = f"""
import json, os, sys, threading, urllib.request
sys.path.insert(0, {str(WD)!r})
from server import conf
conf.env_defaults()
import importlib, pkgutil
import server
for m in pkgutil.iter_modules(server.__path__):
    importlib.import_module("server." + m.name)
from server import app, db
c = db.connect(); db.init(c); c.close()
srv = app.make_server("127.0.0.1", 0, base="")
t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
with urllib.request.urlopen(f"http://127.0.0.1:{{srv.server_address[1]}}/api/v1/health") as r:
    body = json.loads(r.read())
srv.shutdown()
print(json.dumps({{"ok": body["ok"], "mods": sorted(sys.modules)}}))
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path), "WATCHDOG_SITE": str(tmp_path / "site.toml"),
                "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""})
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["ok"] is True
    loaded = set(out["mods"])
    hit = [m for m in FORBIDDEN if m in loaded]
    assert not hit, f"서버 길에서 콘솔 모듈이 실렸다: {hit}"
    plugins = [m for m in loaded if m.startswith("plugins.") or m == "plugins"]
    assert not plugins, f"서버 길에서 플러그인이 실렸다: {plugins}"
    # 서버 상태 디렉터리 기본이 HOME 아래로 잡혔다 — ~/.watchdog 과 섞이지 않는다
    assert (tmp_path / ".watchdog-server" / "tracker.db").is_file()
    assert not (tmp_path / ".watchdog" / "tracker.db").exists()


def test_server_makes_no_outbound_connection_except_github_and_firebase():
    """서버는 바깥으로 나가는 연결을 GitHub 로그인(`webauth.py`)과 Firebase 알림(`fcm.py` — `server/appapi.py` 가 부른다) 말고는
    열지 않는다 — 사외 길 중계(`relay.py`)는 콘솔이 여는 연결을 받기만 한다(판 F B4). `server/*.py` 에서는 `webauth.py` 만 연결을
    열고(`appapi.py` 는 `fcm.Sender` 를 부를 뿐이다), `fcm.py` 가 여는 호스트는 구글 둘뿐이다."""
    hits = {p.name for p in SERVER.glob("*.py")
            if re.search(r"socket\.create_connection|urlopen\(|http\.client\.HTTPS?Connection\(", p.read_text(encoding="utf-8"))}
    assert hits <= {"webauth.py"}, hits


def test_fcm_opens_only_the_two_google_hosts():
    """`fcm.py` 의 주소 상수가 가리키는 호스트는 토큰 받기(`oauth2.googleapis.com`)와 보내기(`fcm.googleapis.com`) 둘뿐이고,
    파일 안의 다른 `http(s)://` 글은 서명 범위 글자(`www.googleapis.com/auth/…`) 하나뿐이다 — 연결을 여는 새 주소가 슬며시 늘지 않는다."""
    import urllib.parse
    import fcm
    hosts = {urllib.parse.urlsplit(u).hostname for u in (fcm.TOKEN_URL, fcm.SEND_URL)}
    assert hosts == {"oauth2.googleapis.com", "fcm.googleapis.com"}, hosts
    text = (WD / "fcm.py").read_text(encoding="utf-8")
    literals = set(re.findall(r"https?://([A-Za-z0-9.-]+)", text))
    assert literals == hosts | {"www.googleapis.com"}, literals
    assert fcm.SCOPE.startswith("https://www.googleapis.com/auth/")
    assert not re.search(r"socket\.create_connection|http\.client\.HTTPS?Connection\(", text)
