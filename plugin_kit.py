"""플러그인 본보기와 사이트 설정 고치기(이슈 #20434 판 3) — `bin/plugin new <이름>`·`bin/plugin enable <자리>` 의 몸.

`scaffold` 는 약속(`plugin_api`) 안에서만 쓰는 본보기 폴더를 만든다 — 화면·메뉴·5분 일·설정 하나씩과 그 시험. 이미 있는 폴더는
덮지 않는다. `site_add`·`apply` 는 사이트 설정(`~/.watchdog/site.toml`)의 `[plugins] path`(와 `enabled` 가 목록이면 그 목록)에
이 플러그인을 더한다 — `bin/install` 이 팀 주소를 더하는 방식 그대로, 글을 고친 뒤 `tomllib` 로 다시 읽어 바꾸려던 칸만 달라졌을
때만 쓴다(600, 임시 파일 뒤 이름 바꾸기). 못 고치면 쓰지 않고 넣을 줄만 보인다.

`enabled` 키가 없는 설정에는 새로 적지 않는다 — 키가 없으면 찾은 플러그인이 켜지는데, 새로 적으면 나머지가 꺼진다.
`OFF_BY_DEFAULT` 파일이 든 것은 키가 없으면 안 켜지므로, 그때는 `[plugins.<이름>] enabled = true` 를 적는다(목록이 있으면
목록에 더하는 것으로 충분하다).
적기 전에 `plugin_check.run` 으로 실리는지 먼저 본다(핵심 화면과 이름이 겹치면 적고 다시 띄워도 그 플러그인만 꺼진다).
`enable` 은 이미 만들어 고친 폴더를 같은 길(`_enable` — 줄 보이기, 승인, 실어 보기, 적기, 다시 띄우기)로 켠다(이슈 #20434 판 4).
`new` 는 이미 있는 폴더를 덮지 않아서, 본보기를 고친 뒤 켜는 길이 따로 있어야 한다."""
import argparse
import copy
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import tomllib

import config
import plugin_api
import plugin_check
import sitecfg

# 기본 부모 폴더는 홈 아래 `watchdog-plugins` 다 — 홈 아래 배포 자리 글자(pubgate deploy_loc)와 같은 꼴이라 이어 짓는다(`instances.py` 와 같다)
DEFAULT_PARENT = "~/" "watch" "dog-plugins"
RESTART_LIMIT_SEC = 60

# ── 본보기 글 ────────────────────────────────────────────────────────────────────────────────────
# string.Template 이라 `$name` 이 이름으로 바뀐다. 글자 `$` 를 쓰려면 `$$`.

_PLUGIN_PY = string.Template('''\
"""플러그인 ${name} — 관제소 본보기(이슈 #20434 판 3).

화면 하나(GET /${name}), 메뉴 한 칸, 5분 일 하나, 설정 항목 하나를 든다. 고칠 자리는 README.md 에 있다.
관제소 모듈을 import 하는 것은 `plugin_api` 하나다 — 그 밖은 약속이 아니라서 관제소가 바꾸면 깨질 수 있다
(`plugin check` 가 「약속 밖」이라고 말한다).
"""
import html
import json
import os
import re
import time

import plugin_api

API = 1   # 이 플러그인이 기대는 약속의 판 — 관제소가 받지 않는 판이면 이 플러그인만 꺼진다

NAME = "${name}"

# 설정 화면에 「플러그인 ${name}」 카드로 선다. 값은 `plugin_api.setting(GREETING)` 으로 읽는다 — 정규식 밖의 글은 공장값이 된다.
GREETING = plugin_api.Spec("${name}.greeting", "plugin_${name}", "인사말", "${name} 화면 머리에 보일 글", "text", (),
                           "안녕하세요", re.compile(r"^.{0,80}\\Z"))


def _beat_file():
    return os.path.join(plugin_api.data_dir(NAME), "last_tick.json")


def _beat(now):
    """5분 일 — 감시 timer 가 띄운 **다른 프로세스**에서 돈다. 화면은 콘솔 프로세스라 모듈 전역으로는 값이 건너가지 않는다.
    그래서 플러그인 자리(`data_dir`)의 파일로 건넨다."""
    path = _beat_file()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"at": now}, f)
    os.replace(tmp, path)          # 화면이 쓰다 만 글을 읽지 않게 이름 바꾸기로 놓는다


def _last_beat():
    try:
        with open(_beat_file(), encoding="utf-8") as f:
            at = json.load(f)["at"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if type(at) not in (int, float) or isinstance(at, bool) or not (0 <= at < 32503680000):   # NaN·무한·터무니없는 값은 아직 없음
        return None
    return at


def _screen(path, q, token=""):
    """GET /${name} — `(코드, 본문, ctype)` 셋을 낸다. 사용자 글은 `html.escape` 를 거친다."""
    greeting = plugin_api.setting(GREETING)
    at = _last_beat()
    when = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)) if at is not None
            else "아직 없다(5분 일이 처음 돌 때까지)")
    body = (f'<section><h2>{html.escape(greeting)}</h2>'
            f'<p>마지막 5분 일: {html.escape(when)}</p></section>')
    return 200, plugin_api.page(NAME, body, active="/${name}"), None


def register(reg):
    reg.get("/${name}", _screen)
    reg.menu("/infra", "/${name}", "${name}", "build", after=None, hotkey="")
    reg.tick("beat", _beat)
    reg.setting(GREETING, group=("plugin_${name}", "플러그인 ${name}"))
''')

_CONFTEST_PY = string.Template('''\
"""본보기 시험 환경 — 운영 상태에 닿지 않게 돌려 놓고, 관제소 디렉터리를 찾아 import 길에 얹는다.

관제소 디렉터리는 환경변수 `WATCHDOG_TREE` 로 주거나, `watchdog tree` 가 PATH 에 있으면 그 출력으로 찾는다."""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

# 관제소 모듈은 import 때 상태 자리를 읽는다 — import 보다 먼저 임시 자리로 돌린다
_HOME = tempfile.mkdtemp(prefix="plugin-${name}-")
atexit.register(shutil.rmtree, _HOME, True)
os.environ["WATCHDOG_HOME"] = _HOME
os.environ["WATCHDOG_TRACKER_DB"] = os.path.join(_HOME, "tracker.db")
os.environ["WATCHDOG_TOKEN_FILE"] = os.path.join(_HOME, "token")
os.environ["WATCHDOG_USAGE_DB"] = os.path.join(_HOME, "usage.db")
os.environ["WATCHDOG_SITE"] = os.path.join(_HOME, "site.toml")
os.environ["WATCHDOG_PLUGIN_PATH"] = ""
os.environ.pop("WATCHDOG_TOKEN", None)


def _tree():
    tree = os.environ.get("WATCHDOG_TREE", "")
    if not tree:
        try:
            tree = subprocess.run(["watchdog", "tree"], capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            tree = ""
    return tree


_TREE = _tree()
if not (_TREE and os.path.isfile(os.path.join(_TREE, "plugin_api.py"))):
    pytest.exit("관제소 디렉터리를 찾지 못했다 — 환경변수 WATCHDOG_TREE 에 관제소 디렉터리를 주거나 "
                "`watchdog tree` 가 PATH 에 있어야 한다", returncode=2)
sys.path.insert(0, _TREE)
''')

_TEST_PY = string.Template('''\
"""본보기 시험 — 기록하는 가짜 `reg` 로 등록을 재고, 화면과 5분 일을 직접 부른다."""
import importlib.util
import os
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    spec = importlib.util.spec_from_file_location("plugin_under_test", os.path.join(HERE, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Rec:
    """`reg.<자리>(...)` 호출을 자리 이름 순으로 기록한다."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, slot):
        def rec(*args, **kw):
            self.calls.append((slot, args, kw))
        return rec


def test_register_takes_one_of_each_slot():
    mod, reg = _load(), Rec()
    mod.register(reg)
    assert sorted(c[0] for c in reg.calls) == ["get", "menu", "setting", "tick"]
    assert mod.API == 1


def test_screen_shows_default_greeting():
    mod = _load()
    code, body, _ctype = mod._screen("/${name}", {})
    assert code == 200 and "안녕하세요" in body


def test_beat_time_shows_on_screen():
    mod = _load()
    mod._beat(1700000000)
    _code, body, _ctype = mod._screen("/${name}", {})
    assert time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1700000000)) in body


def test_bad_beat_file_is_treated_as_none_yet():
    """읽다 만 글·NaN·터무니없는 시각이 화면을 500 으로 만들지 않는다."""
    mod = _load()
    for raw in ('{"at": NaN}', '{"at": Infinity}', '{"at": 1e300}', '{"at": -5}', '{"at": true}', '{"at": "x"}', '[1]', '{'):
        with open(mod._beat_file(), "w", encoding="utf-8") as f:
            f.write(raw)
        code, body, _ctype = mod._screen("/${name}", {})
        assert code == 200 and "아직 없다" in body, raw
''')

_README_MD = string.Template('''\
# ${name}

관제소 플러그인 본보기다(`watchdog plugin new ${name}` 이 만들었다). 화면 하나·메뉴 한 칸·5분 일 하나·설정 항목 하나가 이미 들어 있다.

| 파일 | 하는 일 |
|---|---|
| `plugin.py` | 등록(`register`)과 화면·5분 일·설정. 맨 위 `API = 1` 은 이 플러그인이 기대는 약속의 판이다 |
| `tests/conftest.py` | 시험을 임시 상태 자리에서 돌리고 관제소 디렉터리를 찾는다 |
| `tests/test_plugin.py` | 등록·화면·5분 일 시험 |

## 고칠 자리

- 화면은 `plugin.py` 의 `_screen` — `(코드, 본문, ctype)` 를 돌려준다. 사용자 글은 `html.escape` 를 거친다.
- 메뉴 칸은 `register` 의 `reg.menu(...)`. 아이콘 이름은 관제소 아이콘 폰트에 있는 것만 쓴다(없으면 글자로 뜬다).
- 설정 항목은 `GREETING`. 설정 화면에 「플러그인 ${name}」 카드로 선다.
- 관제소를 직접 import 하지 않는다 — `plugin_api`(`Spec`·`setting`·`page`·`section`·`data_dir`)와 `sitecfg.section` 만 약속이다.
  나머지를 쓰면 `plugin check` 가 「약속 밖」이라고 말한다. 약속 표는 `<관제소>/docs/plugins.md` 에 있다.

## 시험

관제소 디렉터리를 알려 주고 이 폴더에서 돌린다.

    WATCHDOG_TREE=<관제소 디렉터리> python3 -m pytest -q tests

`watchdog` 이 PATH 에 있으면 `WATCHDOG_TREE` 는 생략해도 된다(`watchdog tree` 출력으로 찾는다).

## 켜는 법

1. `watchdog plugin check <이 폴더> --run` — 따로 띄운 프로세스에서 실제로 실어 본다. 이 코드는 내 관제소와 같은 권한으로 돈다.
2. 사이트 설정(`site.toml`)의 `[plugins] path` 에 이 폴더의 부모를 더한다. `enabled` 가 목록이면 `"${name}"` 도 더하고,
   `enabled` 키가 없으면 새로 적지 않는다(적으면 다른 플러그인이 꺼진다). `watchdog plugin new` 가 승인하면 대신 적어 준다.
3. 관제소 콘솔을 다시 띄운다.

관제소 소유자의 PC 는 사이트 설정 정본이 따로 있어서 배포가 덮어쓴다 — 그 PC 는 정본에 더한다.

## 함정 — 화면과 5분 일은 프로세스가 다르다

5분 일(`_beat`)은 감시 timer 가 띄운 `tick.py` 프로세스에서 돌고, 화면(`_screen`)은 콘솔 프로세스에서 돈다.
모듈 전역에 값을 넣어 화면에 건네려 하면 화면에는 안 보인다. 본보기는 `plugin_api.data_dir` 아래 `last_tick.json` 파일로 건넨다.
''')

_GITIGNORE = "__pycache__/\n.pytest_cache/\n"


def _files(name):
    sub = {"name": name}
    return {
        "plugin.py": _PLUGIN_PY.substitute(sub),
        os.path.join("tests", "conftest.py"): _CONFTEST_PY.substitute(sub),
        os.path.join("tests", "test_plugin.py"): _TEST_PY.substitute(sub),
        "README.md": _README_MD.substitute(sub),
        ".gitignore": _GITIGNORE,
    }


def name_problem(name):
    """플러그인 이름이 안 되는 까닭 한 줄, 되면 빈 글 — `scaffold` 와 `plugin enable` 이 함께 쓴다."""
    if not (isinstance(name, str) and plugin_api.NAME_RE.fullmatch(name)):
        return f"플러그인 이름은 [a-z][a-z0-9_]* 꼴이어야 한다: {name!r}"
    if name in plugin_check.core_modules():
        return f"관제소 핵심 모듈과 같은 이름이다: {name} — 플러그인 폴더가 가려진다"
    return ""


def scaffold(name, parent):
    """`<parent>/<name>/` 에 본보기를 만들고 그 경로를 돌려준다. 이름이 안 되거나 폴더가 이미 있으면 `ValueError`(덮지 않는다)."""
    problem = name_problem(name)
    if problem:
        raise ValueError(problem)
    found = config.found_plugin_dirs()
    if name in found:
        raise ValueError(f"같은 이름의 플러그인이 이미 있다: {found[name]}")
    root = os.path.abspath(os.path.expanduser(parent))
    d = os.path.join(root, name)
    os.makedirs(root, exist_ok=True)
    try:
        os.mkdir(d)
    except FileExistsError:
        raise ValueError(f"폴더가 이미 있다 — 덮지 않는다: {d}") from None
    for rel, text in _files(name).items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "x", encoding="utf-8") as f:
            f.write(text)
    return d


# ── 사이트 설정 고치기 ────────────────────────────────────────────────────────────────────────────

_HEADER = re.compile(r"\s*(\[\[?)\s*([^\[\]]+?)\s*(\]\]?)\s*(?:#.*)?$")


def _toml_list(items):
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def _norm(p):
    return os.path.abspath(os.path.expanduser(p))


def _edit(text, want):
    """`[plugins]` 절 안의 `path`·`enabled` 줄만 바꾼 글 — 못 바꾸면 None. `want` 는 {키: 목록}."""
    lines = text.splitlines(keepends=True)
    head, end = None, len(lines)
    for i, ln in enumerate(lines):
        m = _HEADER.match(ln.rstrip("\r\n"))
        if not m:
            continue
        if head is None:
            if m.group(1) == "[" and m.group(2) == "plugins":
                head = i
        else:
            end = i
            break
    if head is None:
        if "enabled" in want:                       # 키는 있는데 절 머리가 없다 — 점 키·인라인 표라 손대지 않는다
            return None
        base = text if (text.endswith("\n") or not text) else text + "\n"
        return base + ("\n" if base.strip() else "") + "[plugins]\npath = " + _toml_list(want["path"]) + "\n"
    for key, val in want.items():
        hits = [i for i in range(head + 1, end) if re.match(rf"\s*{key}\s*=", lines[i])]
        if len(hits) > 1:
            return None
        if hits:
            i = hits[0]
            body = lines[i].rstrip("\r\n")
            m = re.fullmatch(rf"(\s*{key}\s*=\s*)(\[.*?\]|\"(?:[^\"\\]|\\.)*\"|'[^']*')(\s*(?:#.*)?)", body)
            if not m:                               # 여러 줄 배열 등 — 한 줄이 아니면 손대지 않는다
                return None
            lines[i] = m.group(1) + _toml_list(val) + m.group(3) + lines[i][len(body):]
        elif key == "path":
            if not lines[head].endswith("\n"):
                lines[head] += "\n"
            lines.insert(head + 1, "path = " + _toml_list(val) + "\n")
            end += 1
        else:
            return None
    return "".join(lines)


def _opt_in(text, name):
    """`[plugins.<이름>]` 절의 `enabled` 를 true 로 만든 글 — 절이 없으면 끝에 새로 단다. 못 바꾸면 None."""
    lines = text.splitlines(keepends=True)
    heads = [(i, m) for i, ln in enumerate(lines) if (m := _HEADER.match(ln.rstrip("\r\n")))]
    head = next((i for i, m in heads if m.group(1) == "[" and m.group(2) == f"plugins.{name}"), None)
    if head is None:
        base = text if (text.endswith("\n") or not text) else text + "\n"
        return base + ("\n" if base.strip() else "") + "\n".join(_opt_lines(name)) + "\n"
    end = next((i for i, _m in heads if i > head), len(lines))
    hits = [i for i in range(head + 1, end) if re.match(r"\s*enabled\s*=", lines[i])]
    if len(hits) > 1:
        return None
    if hits:
        i = hits[0]
        body = lines[i].rstrip("\r\n")
        m = re.fullmatch(r"(\s*enabled\s*=\s*)([^\s#]+)(\s*(?:#.*)?)", body)
        if not m:
            return None
        lines[i] = m.group(1) + "true" + m.group(3) + lines[i][len(body):]
    else:
        if not lines[head].endswith("\n"):
            lines[head] += "\n"
        lines.insert(head + 1, "enabled = true\n")
    return "".join(lines)


def _opt_lines(name):
    return [f"[plugins.{name}]", "enabled = true"]


def _marked(name, parent):
    """`OFF_BY_DEFAULT` 가 든 폴더인가 — `enabled` 목록이 없는 사이트에서는 제 절이 있어야 실린다."""
    return os.path.isfile(os.path.join(_norm(parent), name, config.OFF_MARK))


def _wanted(plugins, name, parent):
    """(바꿀 칸 {키: 목록}, 보일 줄, 글로는 못 고치는 칸이 있나). 바꿀 것이 없으면 ({}, [], False)."""
    want, shown, stuck = {}, [], False
    raw = plugins.get("path")
    if raw is None:
        items = []
    elif isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list) and all(isinstance(p, str) for p in raw):
        items = list(raw)
    else:
        return {}, None, True
    if not any(_norm(p) == _norm(parent) for p in items):
        want["path"] = items + [parent]
        shown.append("path = " + _toml_list(want["path"]))
    if "enabled" in plugins:
        en = plugins["enabled"]
        if isinstance(en, list) and all(isinstance(p, str) for p in en):
            if name not in en:
                want["enabled"] = en + [name]
                shown.append("enabled = " + _toml_list(want["enabled"]))
        elif isinstance(en, str):
            names = [s.strip() for s in en.split(",") if s.strip()]
            if name not in names:
                shown.append("enabled = " + json.dumps(",".join(names + [name]), ensure_ascii=False))
                stuck = True                        # 쉼표 글은 손대지 않고 줄만 보인다
        else:                                       # 목록도 쉼표 글도 아닌 값 — 줄을 지어 낼 수 없어 할 일을 말로 보인다
            shown.append(f'# enabled 에 "{name}" 를 더한다 — 지금 값 {en!r} 은 문자열 목록이나 쉼표 글이 아니다')
            stuck = True
    return want, shown, stuck


def site_add(text, name, parent):
    """`(새 글 또는 None, 넣을 줄)`. None 이면 고치지 못한 것이고 사람이 줄을 적는다. 고칠 것이 없으면 `(text, [])`.
    `enabled` 키가 없으면 새로 적지 않는다(적으면 다른 플러그인이 꺼진다). 그때 `OFF_BY_DEFAULT` 가 든 폴더는
    `[plugins.<이름>] enabled = true` 를 적는다."""
    marked = _marked(name, parent)
    fresh = ["[plugins]", "path = " + _toml_list([parent])] + (_opt_lines(name) if marked else [])
    if text is None:
        text = ""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None, fresh
    plugins = data.get("plugins", {})
    if not isinstance(plugins, dict):
        return None, fresh
    want, shown, stuck = _wanted(plugins, name, parent)
    if shown is None:
        return None, fresh
    lines = ["[plugins]"] + shown if shown else []
    own = plugins.get(name, {})
    opt = marked and "enabled" not in plugins and not (isinstance(own, dict) and own.get("enabled") is True)
    if opt:
        lines += _opt_lines(name)
    if stuck or (opt and not isinstance(own, dict)):
        return None, lines
    if not want and not opt:
        return text, []
    new = _edit(text, want) if want else text
    if new is not None and opt:
        new = _opt_in(new, name)
    if new is None:
        return None, lines
    exp = copy.deepcopy(data)
    exp.setdefault("plugins", {}).update(want)
    if opt:
        exp["plugins"].setdefault(name, {})["enabled"] = True
    try:
        if tomllib.loads(new) != exp:               # 바꾸려던 칸 밖이 하나라도 달라지면 쓰지 않는다
            return None, lines
    except tomllib.TOMLDecodeError:
        return None, lines
    return new, lines


def _unlisted_neighbors(text, name, parent):
    """`parent` 를 `[plugins] path` 에 더하면 새로 실릴 다른 플러그인 폴더 이름들. `enabled` 목록이 있으면 목록 밖은 안 실리고,
    `parent` 가 이미 경로에 있으면 새로 실리는 것이 없다 — 둘 다 빈 목록이다. `OFF_BY_DEFAULT` 가 든 이웃은 제 절이
    `enabled = true` 가 아니면 안 실리니 세지 않는다."""
    try:
        plugins = tomllib.loads(text or "").get("plugins", {})
    except tomllib.TOMLDecodeError:
        return []
    if not isinstance(plugins, dict) or "enabled" in plugins:
        return []
    raw = plugins.get("path")
    items = [raw] if isinstance(raw, str) else (raw if isinstance(raw, list) else [])
    if any(isinstance(p, str) and _norm(p) == _norm(parent) for p in items):
        return []
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return []
    def stays_off(n):
        own = plugins.get(n)
        return (os.path.isfile(os.path.join(parent, n, config.OFF_MARK))
                and not (isinstance(own, dict) and own.get("enabled") is True))

    return [n for n in names if n != name and not n.startswith((".", "_"))
            and os.path.isfile(os.path.join(parent, n, "plugin.py")) and not stays_off(n)]


def apply(site, name, parent):
    """사이트 설정 파일에 쓴다(600, 임시 파일 뒤 `os.replace`). `(썼거나 이미 됐나, 넣을 줄)` — 못 고치면 `(False, 줄)`."""
    text = None
    if os.path.exists(site):
        try:
            with open(site, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            return False, site_add(None, name, parent)[1]
    new, lines = site_add(text, name, parent)
    if new is None:
        return False, lines
    if new == text:
        return True, []
    target = os.path.realpath(site)
    d = os.path.dirname(target) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".site.toml.new.", dir=d)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True, lines


# ── 명령 ─────────────────────────────────────────────────────────────────────────────────────────

def _is_tty():
    return sys.stdin.isatty()


def _restart():
    """콘솔을 다시 띄운다. 못 하면 손으로 하는 한 줄을 찍는다(종료 코드에는 영향 없다)."""
    unit = config.unit_name("console")
    cmd = ["systemctl", "--user", "restart", unit]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=RESTART_LIMIT_SEC)
        ok = p.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if ok:
        print(f"콘솔을 다시 띄웠다: {unit}")
    else:
        print(f"콘솔을 다시 띄우지 못했다 — 손으로: {' '.join(cmd)}")


def cmd_new(args):
    parent_arg = args.dir or DEFAULT_PARENT
    parent = parent_arg if parent_arg.startswith("~") else os.path.abspath(parent_arg)
    try:
        d = scaffold(args.name, parent)
    except ValueError as e:
        print(f"만들지 않았다: {e}", file=sys.stderr)
        return 1
    rep = plugin_check.static(d)
    print(f"본보기를 만들었다: {d}\n")
    print(plugin_check.render(rep))
    if any(f.level == "막힘" for f in rep.findings):
        print("\n막힘이 있어 사이트 설정은 고치지 않는다")
        return 1
    return _enable(d, args.name, parent, rep, yes=args.yes)


def _enable(d, name, parent, rep, *, yes):
    """사이트 설정에 넣을 줄을 보이고, 승인(`yes` 또는 터미널 y)이면 실어 본 뒤 적고 콘솔을 다시 띄운다 — `new` 와 `enable` 이 함께 쓴다.
    `rep` 는 막힘 없는 읽기 점검 결과다. 종료 코드: 0 적었거나 줄만 보였다 · 1 못 읽었거나 실리지 않는다."""
    site = sitecfg.site_path()
    try:
        with open(site, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = None
    except (OSError, UnicodeDecodeError) as e:
        print(f"\n사이트 설정을 못 읽었다({e}) — 고치지 않는다")
        return 1
    others = _unlisted_neighbors(text, name, parent)
    if others:
        print(f"\n켜지 않았다: {parent} 를 `[plugins] path` 에 더하면 켜기로 하지 않은 플러그인 폴더도 함께 실린다"
              f"(사이트 설정에 `enabled` 목록이 없어 `OFF_BY_DEFAULT` 가 없는 것은 모두 켜진다) — {', '.join(others)}")
        print("플러그인 폴더만 따로 둔 부모 폴더로 옮기거나, 사이트 설정에 `enabled` 목록을 먼저 적는다.")
        return 1
    _new, lines = site_add(text, name, parent)
    print(f"\n사이트 설정({site})에 넣을 줄:")
    if lines:
        print("\n".join("    " + ln for ln in lines))
    if _new is None:
        print("    (이 파일은 글로 안전하게 고칠 수 없어 사람이 위 줄을 적어야 한다)")
        print(f"적은 뒤 `watchdog plugin check {d} --run` 으로 확인하고 콘솔을 다시 띄운다.")
        return 0
    if not lines:
        print("    (넣을 줄이 없다 — 이미 적혀 있다)")
    if not yes:
        if not _is_tty():
            print(f"\n적지 않았다 — 적고 콘솔을 다시 띄우려면 `watchdog plugin enable {d} --yes` 를 치거나, 위 줄을 직접 적고 `watchdog plugin check {d} --run` 을 돌린다.")
            return 0
        try:
            ans = input("\n실제로 실어 본 뒤 적고 콘솔을 다시 띄울까요? [y/N] ")
        except EOFError:
            ans = ""
        if ans.strip().lower() not in ("y", "yes"):
            print("적지 않았다.")
            return 0
    found = plugin_check.run(d)
    if found is not None:
        print("\n" + plugin_check.render(rep, found, ran=True))
        print("실리지 않아 사이트 설정은 고치지 않았다.")
        return 1
    ok, written = apply(site, name, parent)
    if not ok:
        print("\n사이트 설정을 고치지 못했다 — 위 줄을 직접 적는다.")
        return 0
    print("\n" + ("사이트 설정에 적었다." if written else "사이트 설정에는 이미 적혀 있다."))
    print("관제소 소유자의 PC 는 사이트 설정 정본이 따로 있어 배포가 덮어쓴다 — 그 PC 는 정본에 더한다.")
    _restart()
    return 0


def add_new(sub):
    """`plugin new` 하위 명령을 `bin/plugin` 의 파서에 단다."""
    n = sub.add_parser("new", help="본보기 플러그인을 만들고 사이트 설정에 더한다")
    n.add_argument("name", help="플러그인 이름([a-z][a-z0-9_]*)")
    n.add_argument("--dir", default="", help=f"부모 폴더(기본 {DEFAULT_PARENT})")
    n.add_argument("--yes", action="store_true", help="묻지 않고 실어 본 뒤 적고 콘솔을 다시 띄운다")
    n.set_defaults(fn=cmd_new)


def cmd_enable(args):
    d = os.path.abspath(os.path.expanduser(args.path))
    name = os.path.basename(d)
    problem = name_problem(name)
    if problem:
        print(f"켜지 않았다: {problem}", file=sys.stderr)
        return 1
    rep = plugin_check.static(d)
    print(plugin_check.render(rep))
    if any(f.level == "막힘" for f in rep.findings):
        print("\n막힘이 있어 사이트 설정은 고치지 않는다")
        return 1
    return _enable(d, name, os.path.dirname(d), rep, yes=args.yes)


def add_enable(sub):
    """`plugin enable` 하위 명령을 `bin/plugin` 의 파서에 단다 — 이미 만들어 고친 폴더를 `new` 와 같은 길로 켠다."""
    e = sub.add_parser("enable", help="이미 있는 플러그인 폴더를 실어 본 뒤 사이트 설정에 더한다")
    e.add_argument("path", help="plugin.py 가 든 폴더")
    e.add_argument("--yes", action="store_true", help="묻지 않고 실어 본 뒤 적고 콘솔을 다시 띄운다")
    e.set_defaults(fn=cmd_enable)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plugin")
    sub = ap.add_subparsers(dest="cmd", required=True)
    add_new(sub)
    add_enable(sub)
    args = ap.parse_args(argv)
    return args.fn(args)
