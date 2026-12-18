"""플러그인 점검(이슈 #20434 판 3) — `bin/plugin check <자리> [--run]` 의 몸.

두 층이다. `static` 은 **코드를 돌리지 않고** 읽기만 한다(ast) — 약속(`plugin_api`) 안에서 쓰는지, 핵심 모듈을 직접 끌어 쓰는지,
핵심 모듈 이름을 가리는지를 말한다. `run` 은 **따로 띄운 프로세스**에서 관제소를 import 해 이 플러그인이 실리는지 본다 —
작업 디렉터리와 `WATCHDOG_HOME` 은 임시 자리이고 운영 DB·토큰 파일 환경변수는 뺀다(운영 상태에 닿지 않는다).
`--run` 은 플러그인 코드를 실제로 돌리므로 `TRUST_LINE` 이 말하는 그 권한으로 돈다 — 점검 전에 읽어 보고 믿는 코드만 돌린다.

`Finding.level` — `막힘`(실리지 않거나 실려도 가려진다) · `약속 밖`(실리지만 약속이 아니라 관제소가 바꾸면 깨질 수 있다) · `알림`."""
import ast
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import config
import plugin_api
import plugin_registry
import sitecfg

Finding = collections.namedtuple("Finding", "level text")
Report = collections.namedtuple("Report", "name path api slots commit findings")

RUN_LIMIT_SEC = 90
TRUST_LINE = "이 코드는 내 관제소와 같은 권한(같은 계정·토큰·DB)으로 돈다. 읽어 보고 믿는 코드만 켠다."

# 점검이 읽는 표는 약속 창구의 것 그대로다 — 따로 적지 않는다
PROMISED_REG = plugin_api.PROMISED_REG
PROMISED_FRAGMENTS = plugin_api.PROMISED_FRAGMENTS
PROMISED_MODULES = plugin_api.PROMISED_MODULES

_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
_GIT_LIMIT_SEC = 5
_MARK = "PLUGIN-CHECK "

# 따로 띄운 프로세스가 도는 글 — `import console` 이 플러그인을 싣고, 이 이름의 결과 행을 한 줄로 찍은 뒤 바로 끝낸다.
_CHILD = """\
import json, os, sys
sys.path.insert(0, sys.argv[1])
import console, plugin_registry
for r in plugin_registry.LAST_RESULTS:
    if r.name == sys.argv[2]:
        print("PLUGIN-CHECK " + json.dumps({"state": r.state, "reason": r.reason}, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
"""


def core_modules():
    """관제소 디렉터리 맨 위 `*.py` 의 이름 — 핵심 모듈."""
    return {e[:-3] for e in os.listdir(_CORE_DIR) if e.endswith(".py")}


def _py_files(d):
    """`d` 아래 `*.py`(캐시·시험 폴더는 뺀다) 경로."""
    skip = plugin_registry.HASH_SKIP | {"tests"}
    for root, dirs, files in os.walk(d):
        dirs[:] = sorted(x for x in dirs if x not in skip)
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _parse(path):
    with open(path, encoding="utf-8") as f:
        return ast.parse(f.read(), filename=path)


def _register_param(tree):
    """맨 위 `def register(<첫 인자>)` 의 첫 인자 이름. 함수가 없거나 인자가 없으면 None."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "register":
            args = node.args.posonlyargs + node.args.args
            return args[0].arg if args else None
    return None


def _api_value(tree):
    """맨 위 `API = <값>` — (줄이 있나, 값, 읽었나)."""
    for node in tree.body:
        target = value = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and target.id == "API":
            try:
                return True, ast.literal_eval(value), True
            except (ValueError, SyntaxError):
                return True, None, False
    return False, None, False


def _slots(tree, param):
    """`<param>.<자리>(...)` 호출의 자리별 횟수. `fragment` 는 첫 인자가 글 리터럴이면 `fragment:<자리>`."""
    slots = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == param):
            continue
        slot = node.func.attr
        if slot == "fragment" and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            slot = f"fragment:{node.args[0].value}"
        slots[slot] = slots.get(slot, 0) + 1
    return slots


def _promised_slot(slot):
    return slot in PROMISED_REG or (slot.startswith("fragment:") and slot[len("fragment:"):] in PROMISED_FRAGMENTS)


def _imports(d, core):
    """폴더 아래 코드가 직접 끌어 쓴 약속 밖 핵심 모듈 이름들(정렬)과 `sitecfg` 의 약속 밖 이름들(정렬)."""
    mods, sitecfg_names = set(), set()
    for path in _py_files(d):
        try:
            tree = _parse(path)
        except (SyntaxError, ValueError, OSError):
            continue                    # 읽지 못하는 파일은 plugin.py 가 아니면 싣는 길에서 드러난다
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
                if names[0] == "sitecfg":
                    sitecfg_names.update(a.name for a in node.names if a.name != "section")
            else:
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == "sitecfg" and node.attr != "section"):
                    sitecfg_names.add(node.attr)
                continue
            mods.update(n for n in names if n in core and n not in PROMISED_MODULES)
    return sorted(mods), sorted(sitecfg_names)


def _last_commit(d):
    """`(한 줄, 까닭)` — 읽었으면 까닭은 빈 글. git 이 아니거나 못 읽으면 한 줄이 빈 글이다."""
    try:
        r = subprocess.run(["git", "-C", d, "log", "-1", "--format=%h %cs %an %s", "--", "."],
                           capture_output=True, text=True, timeout=_GIT_LIMIT_SEC)
    except (OSError, subprocess.SubprocessError):
        return "", "git 저장소가 아니다 — 바뀐 것을 되짚을 길이 없다"
    line = r.stdout.strip()
    if r.returncode != 0:
        return "", "git 저장소가 아니다 — 바뀐 것을 되짚을 길이 없다"
    if not line:
        return "", "이 폴더에 커밋이 아직 없다 — 바뀐 것을 되짚을 길이 없다"
    return line, ""


def static(d):
    """코드를 돌리지 않는 점검. `Report` 를 돌려준다."""
    d = os.path.abspath(d)
    name = os.path.basename(d)
    findings = []
    add = lambda level, text: findings.append(Finding(level, text))      # noqa: E731
    api, slots = None, {}
    if not plugin_api.NAME_RE.fullmatch(name):
        add("막힘", f"폴더 이름 {name!r} 이 이름 꼴 [a-z][a-z0-9_]* 이 아니다 — 관제소가 찾지 않는다")
    plugin_py = os.path.join(d, "plugin.py")
    tree = None
    if not os.path.isfile(plugin_py):
        add("막힘", f"plugin.py 가 없다 — {d}")
    else:
        try:
            tree = _parse(plugin_py)
        except SyntaxError as e:
            add("막힘", f"plugin.py:{e.lineno}: {e.msg}")
        except (ValueError, OSError) as e:
            add("막힘", f"plugin.py 를 못 읽었다: {e}")
    if tree is not None:
        param = _register_param(tree)
        if param is None:
            add("막힘", "맨 위에 def register(reg) 가 없다 — 관제소가 부를 곳이 없다")
        has, value, readable = _api_value(tree)
        if not has:
            add("알림", "API 를 안 적었다 — 지금처럼 실리지만 관제소가 약속을 바꿔도 알아채지 못한다. API = 1 을 적어라")
        elif not readable:
            add("알림", "API 값을 읽지 못했다 — API = 1 처럼 숫자를 그대로 적어라")
        else:
            api = value
            problem = plugin_api.api_problem(value)
            if problem:
                add("막힘", problem)
        if param is not None:
            slots = _slots(tree, param)
            for slot in slots:
                if not _promised_slot(slot):
                    add("약속 밖", f"{param}.{slot} — 약속한 등록 자리가 아니다")
        mods, names = _imports(d, core_modules())
        if mods:
            add("약속 밖", f"핵심 모듈 직접 import: {', '.join(mods)}")
        for n in names:
            add("약속 밖", f"sitecfg.{n} — 약속한 것은 sitecfg.section 뿐이다")
    if os.path.isdir(d):
        core = core_modules()
        for stem in sorted(e[:-3] for e in os.listdir(d) if e.endswith(".py") and e != "plugin.py"):
            if stem in core:
                add("막힘", f"{stem}.py 가 같은 이름의 핵심 모듈을 가린다 — 관제소가 이 플러그인을 싣지 않는다. 이름을 바꿔라")
    other = config.found_plugin_dirs().get(name)
    if other and os.path.realpath(other) != os.path.realpath(d):
        add("막힘", f"같은 이름이 먼저 잡힌다: {other}")
    commit, why = _last_commit(d) if os.path.isdir(d) else ("", "")
    if why:
        add("알림", why)
    return Report(name, d, api, slots, commit, findings)


def render(report, run_finding=None, *, ran=False):
    """사람이 읽는 여러 줄. `ran` 이면 `--run` 을 돌렸다는 뜻이고 `run_finding` 이 None 이면 실린다."""
    r = report
    out = [f"플러그인 {r.name}", f"놓인 곳: {r.path}",
           f"마지막 커밋: {r.commit}" if r.commit else "마지막 커밋: (없음)",
           f"판: API = {r.api!r}" if r.api is not None else "판: (적지 않음)"]
    if r.slots:
        out.append("쓰는 자리: " + ", ".join(f"{k} {v}" for k, v in r.slots.items()))
    out += ["", TRUST_LINE, ""]
    rows = list(r.findings) + ([run_finding] if run_finding else [])
    for level in ("막힘", "약속 밖", "알림"):
        for f in rows:
            if f.level == level:
                out.append(f"[{level}] {f.text}")
    if ran:
        out.append("실행 점검: " + ("실린다" if run_finding is None else "실리지 않는다"))
    blocked = any(f.level == "막힘" for f in rows)
    if not rows:
        out.append("걸린 것이 없다")
    out.append("결과: " + ("막힘이 있다" if blocked else "막힌 곳이 없다"))
    return "\n".join(out)


def _tail(text, n=5):
    return "\n".join([ln for ln in (text or "").strip().splitlines() if ln.strip()][-n:])


def _child_env(d, home):
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_TRACKER_DB", "WATCHDOG_TOKEN_FILE", "WATCHDOG_USAGE_DB", "WATCHDOG_TOKEN")}
    name = os.path.basename(d)
    env["WATCHDOG_HOME"] = home
    # 캐시도 이 임시 자리 안에 둔다(이슈 #20354) — 자식은 `os._exit` 로 끝나 정리가 안 돌아서, 물려받은 캐시 자리를 쓰면 거기에,
    # pytest 아래에서는 `cache` 가 만든 임시 자리가 /tmp 에 남았다. `run` 이 끝날 때 이 자리를 통째로 지운다.
    env["WATCHDOG_CACHE_DIR"] = os.path.join(home, "child-cache")   # `home/cache` 는 이 자식의 「라이브」 자리라 pytest 아래에서 피해 간다
    site = sitecfg.site_path()
    if os.path.isfile(site):
        env["WATCHDOG_SITE"] = site                 # 플러그인 절 `[plugins.<이름>]` 값을 읽게
    else:
        env.pop("WATCHDOG_SITE", None)
    env["WATCHDOG_PLUGIN_PATH"] = os.pathsep.join(config.plugin_path() + [os.path.dirname(d)])
    names = list(config.enabled_plugin_dirs())
    if name not in names:
        names.append(name)
    env["WATCHDOG_PLUGINS"] = ",".join(names)
    return env


def run(d, *, limit=RUN_LIMIT_SEC):
    """따로 띄운 프로세스에서 실어 본다. 실리면 None, 아니면 `Finding("막힘", 까닭)`."""
    d = os.path.abspath(d)
    name = os.path.basename(d)
    home = tempfile.mkdtemp(prefix="plugin-check-")
    try:
        try:
            p = subprocess.run([sys.executable, "-I", "-c", _CHILD, _CORE_DIR, name], cwd=home,
                               env=_child_env(d, home), capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            return Finding("막힘", f"{limit:g}초 안에 끝나지 않았다")
        if p.returncode == plugin_registry.HELD_EXIT:
            return Finding("막힘", f"등록이 {plugin_registry.REGISTER_LIMIT_SEC}초 안에 안 끝났다(멈춤)")
        mark = None
        for line in p.stdout.splitlines():
            if line.startswith(_MARK):
                try:
                    mark = json.loads(line[len(_MARK):])
                except ValueError:
                    pass
        if mark is None:
            tail = _tail(p.stderr)
            if p.returncode == 0:       # 끝까지 돌았는데 이 이름의 행이 없다 — 관제소가 폴더를 플러그인으로 안 봤다
                return Finding("막힘", "관제소가 이 이름의 플러그인을 찾지 못했다" + (f"\n{tail}" if tail else ""))
            return Finding("막힘", f"관제소가 종료 코드 {p.returncode} 로 끝났고 결과 줄이 없다" + (f"\n{tail}" if tail else ""))
        if mark.get("state") == "loaded":
            return None
        reason = str(mark.get("reason") or f"실리지 않았다({mark.get('state')})")
        m = re.search(r"No module named '([^']+)'", reason)
        return Finding("막힘", f"없는 라이브러리: {m.group(1)}" if m else reason)
    finally:
        shutil.rmtree(home, ignore_errors=True)
