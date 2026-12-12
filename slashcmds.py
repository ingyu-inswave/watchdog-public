"""대화 입력칸 「/」 목록의 스킬·명령(이슈 #20099) — 받는 세션이 부를 수 있는 스킬과 사용자 명령을 디스크에서 모은다.

보낸 글은 친 그대로(`/이름 인자`) 소켓으로 간다 — 받는 세션의 모델이 스스로 Skill 도구를 부른다(실측). 그래서 여기는 목록만
짓고 글을 바꾸지 않는다. 출처 넷(설정 자리 `cfg` 는 계정 문맥 `claudedirs.current()`, 없으면 `~/.claude`):

- 사용자 스킬 `<cfg>/skills/<폴더>/SKILL.md`(이름은 폴더 이름) · 사용자 명령 `<cfg>/commands/**/*.md`(상대 경로, `/` → `:`)
- 프로젝트 — 받는 세션 cwd 에서 위로(홈·파일 시스템 뿌리는 빼고) 각 층의 `.claude/skills`·`.claude/commands`
- 플러그인 — 설정 `enabledPlugins` 의 켠 키 × `<cfg>/plugins/installed_plugins.json` 의 `installPath`(프로젝트 설치 행은 그
  프로젝트 안에서만), `<플러그인>:<이름>`(스킬은 `skills/<폴더>/SKILL.md`, 명령은 `commands/*.md`)

설정(`skillOverrides`·`enabledPlugins`)은 사용자 `<cfg>/settings.json` 위에 프로젝트 층마다 `.claude/settings.json`, 그 위에
`.claude/settings.local.json` 을 키마다 덮는다(바깥 층부터 — cwd 에 가까운 쪽이 이긴다). 합집합으로 모으지 않는다 — 프로젝트가
켜 되살린 스킬이 사라진다.

모델이 못 부르는 것(`disable-model-invocation: true` — 소켓 길이 통하지 않는다)·`user-invocable: false`·`skillOverrides` 가
`off`·`user-invocable-only` 인 이름은 뺀다. CLI 붙박이 명령(`/clear` 등)과 디스크에 파일이 없는 내장 스킬은 밖이다.

캐시: `(cfg, home, cwd)` 마다 마지막 확인 뒤 `RECHECK_S` 안에는 디스크를 전혀 안 본다. 그 뒤에는 훑을 때 읽은 폴더·파일의
`st_mtime_ns`(없던 자리는 없음 표시)만 다시 재고 달라졌을 때만 다시 훑는다. 깨진·못 읽는 파일은 건너뛰고 예외를 내지 않는다.
관제소 다른 모듈은 `claudedirs` 말고 싣지 않는다(콘솔·플러그인을 모른다)."""
import json
import os
import re
import threading
import time

import claudedirs

RECHECK_S = 30          # 이 안의 두 번째 부름은 디스크를 안 본다
DESC_MAX = 120          # 목록 설명 한 줄 최대 글자(넘으면 「…」)
_READ_MAX = 65536       # 머리글·첫 줄만 쓰니 파일 앞부분만 읽는다(JSON 은 자르면 깨지니 통째로 읽는다)
_CACHE_MAX = 64         # 캐시에 드는 폴더 수 — 넘으면 가장 오래전에 확인한 것을 버린다
_OFF = ("off", "user-invocable-only")

_lock = threading.Lock()
_cache = {}             # (cfg, home, cwd) → (확인한 monotonic, 서명, 항목들)


def invalidate():
    """캐시를 비운다(시험용)."""
    with _lock:
        _cache.clear()


def _mtime(p):
    try:
        return os.stat(p).st_mtime_ns
    except (OSError, ValueError):
        return None


class _Scan:
    """한 번 훑기 — 본 자리마다 (경로, 읽기 직전 mtime) 를 적는다. 읽기 전에 재므로 읽는 사이 바뀌면 다음 확인이 잡는다."""

    def __init__(self):
        self.seen = []

    def _note(self, p):
        self.seen.append((p, _mtime(p)))

    def entries(self, d):
        """[(이름, 폴더인가)] 이름 차례 — 못 읽으면 빈 목록."""
        self._note(d)
        out = []
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        out.append((e.name, e.is_dir()))
                    except OSError:
                        continue
        except (OSError, ValueError):
            return []
        return sorted(out)

    def read(self, p, size=_READ_MAX):
        self._note(p)
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read(size)
        except (OSError, ValueError):
            return None

    def json(self, p):
        text = self.read(p, -1)
        if text is None:
            return {}
        try:
            v = json.loads(text)
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}


_KEY = re.compile(r"([A-Za-z0-9_-]+):(?:\s+(.*))?$")
_BLOCK = re.compile(r"[|>][+-]?[0-9]?[+-]?")


def _unquote(v):
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1].replace("''", "'") if v[0] == "'" else v[1:-1]
    return v


def front(text):
    """머리글(`---` 사이) → (값 dict, 본문 줄들). 머리글이 없거나 안 닫혔으면 ({}, 전체 줄). YAML 은 이 쓰임만큼만 읽는다 —
    `키: 값`(따옴표 벗김), 들여 쓴 이어지는 줄, `|`·`>` 덩이 글."""
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, lines
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, lines
    meta, i = {}, 1
    while i < end:
        m = _KEY.match(lines[i])
        i += 1
        if not m:
            continue
        key, val = m.group(1), (m.group(2) or "").strip()
        more = []
        while i < end and (not lines[i].strip() or lines[i][:1] in " \t"):
            more.append(lines[i].strip())
            i += 1
        if _BLOCK.fullmatch(val):
            if val[0] == "|":
                val = "\n".join(more).strip()
            else:   # `>` 접기 — 빈 줄만 줄바꿈으로 남는다
                val = "\n".join(" ".join(p.split("\n")) for p in "\n".join(more).strip().split("\n\n"))
        else:
            val = _unquote(" ".join([val] + [x for x in more if x]).strip())   # 잇고 나서 벗긴다 — 따옴표가 여러 줄에 걸친다
        meta[key] = val
    return meta, lines[end + 1:]


def one_line(desc):
    """설명 → 목록 한 줄: 첫 줄의 첫 문장, 공백 접기, `DESC_MAX` 넘으면 「…」."""
    s = next((ln.strip() for ln in str(desc or "").splitlines() if ln.strip()), "")
    m = re.search(r"[.!?。](?=\s)", s)
    if m:
        s = s[:m.end()]
    s = " ".join(s.split())
    return s if len(s) <= DESC_MAX else s[:DESC_MAX - 1].rstrip() + "…"


def _word(v):
    """참·거짓 칸의 낱말 — 뒤에 붙은 YAML 주석(` # …`)은 뗀다."""
    return re.split(r"\s#", str(v or ""), maxsplit=1)[0].strip().strip("'\"").lower()


def _item(cmd, text, overrides, src, path):
    """파일 글 → 항목 하나, 빼야 하면 None. `src`(user·project·plugin)·`path`(읽은 파일 절대경로)를 싣는다."""
    meta, body = front(text)
    if _word(meta.get("disable-model-invocation")) == "true" or _word(meta.get("user-invocable")) == "false":
        return None
    if overrides.get(cmd) in _OFF:
        return None
    desc = meta.get("description") or next((ln.strip().lstrip("#").strip() for ln in body if ln.strip()), "")
    return {"cmd": cmd, "desc": one_line(desc), "text": "/" + cmd + " ", "src": src, "path": path}


def _skills(sc, d, prefix, overrides, src):
    out = []
    for name, isdir in sc.entries(d):
        if not isdir or name.startswith("."):
            continue
        p = os.path.join(d, name, "SKILL.md")
        text = sc.read(p)
        if text is not None:
            it = _item(prefix + name, text, overrides, src, p)
            if it:
                out.append(it)
    return out


def _commands(sc, d, prefix, overrides, src, deep=True):
    out = []
    for name, isdir in sc.entries(d):
        if name.startswith("."):
            continue
        p = os.path.join(d, name)
        if isdir:
            if deep:
                out += _commands(sc, p, prefix + name + ":", overrides, src)
        elif name.endswith(".md"):
            text = sc.read(p)
            if text is not None:
                it = _item(prefix + name[:-3], text, overrides, src, p)
                if it:
                    out.append(it)
    return out


def _by_cmd(items):
    return sorted(items, key=lambda x: x["cmd"])


def _project_dirs(cwd, home):
    """cwd 에서 위로 — 홈·뿌리는 빼고. cwd 가 없거나 절대 경로가 아니면 빈 목록."""
    if not cwd or not isinstance(cwd, str) or not os.path.isabs(cwd):
        return []
    d, stop, out = os.path.normpath(cwd), os.path.normpath(home) if home else None, []
    while True:
        parent = os.path.dirname(d)
        if d == stop or parent == d:
            return out
        out.append(d)
        d = parent


def _install_path(rows, dirs):
    """설치 행들 가운데 이 폴더에 닿는 것의 `installPath` — 가까운 프로젝트 행, 없으면 프로젝트에 안 묶인 행. 없으면 None."""
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    at = {os.path.normpath(r["projectPath"]): r for r in reversed(rows) if isinstance(r.get("projectPath"), str) and r["projectPath"]}
    row = next((at[d] for d in dirs if d in at), None) or next((r for r in rows if not r.get("projectPath")), {})
    path = row.get("installPath")
    return path if isinstance(path, str) and path else None


def _settings(sc, cfg, dirs):
    """설정 덮기 → (skillOverrides, enabledPlugins). 사용자 위에 바깥 층부터 프로젝트 층을 키마다 덮는다."""
    overrides, enabled = {}, {}
    for p in [os.path.join(cfg, "settings.json")] + [os.path.join(d, ".claude", n) for d in reversed(dirs)
                                                     for n in ("settings.json", "settings.local.json")]:
        settings = sc.json(p)
        for key, into in (("skillOverrides", overrides), ("enabledPlugins", enabled)):
            v = settings.get(key)
            if isinstance(v, dict):
                into.update(v)
    return overrides, enabled


def _plugins(sc, cfg, enabled, dirs):
    """켠 플러그인 → [(키, installPath)] 키 차례. 설치 행을 못 고르면 뺀다."""
    keys = sorted(k for k, v in enabled.items() if v is True)
    if not keys:
        return []
    installed = sc.json(os.path.join(cfg, "plugins", "installed_plugins.json")).get("plugins")
    installed = installed if isinstance(installed, dict) else {}
    out = []
    for key in keys:
        path = _install_path(installed.get(key), dirs)
        if path:
            out.append((key, path))
    return out


def plugin_roots(cwd, *, cfg=None, home=None):
    """켠 플러그인의 `[(이름, installPath)]` 이름 차례(이름은 키의 `@` 앞). 캐시를 타지 않는다."""
    home = home or os.path.expanduser("~")
    if isinstance(cwd, str) and (cwd == "~" or cwd.startswith("~/")):
        cwd = home + cwd[1:]
    cfg = cfg or claudedirs.current() or os.path.join(home, ".claude")
    sc = _Scan()
    dirs = _project_dirs(cwd, home)
    _overrides, enabled = _settings(sc, cfg, dirs)
    return sorted((key.split("@", 1)[0], path) for key, path in _plugins(sc, cfg, enabled, dirs))


def _scan(cfg, home, cwd):
    sc = _Scan()
    dirs = _project_dirs(cwd, home)
    overrides, enabled = _settings(sc, cfg, dirs)
    user = _by_cmd(_skills(sc, os.path.join(cfg, "skills"), "", overrides, "user")
                   + _commands(sc, os.path.join(cfg, "commands"), "", overrides, "user"))
    proj = []
    for d in dirs:
        proj += _skills(sc, os.path.join(d, ".claude", "skills"), "", overrides, "project")
        proj += _commands(sc, os.path.join(d, ".claude", "commands"), "", overrides, "project")
    plug = []
    for key, path in _plugins(sc, cfg, enabled, dirs):
        pre = key.split("@", 1)[0] + ":"
        plug += _skills(sc, os.path.join(path, "skills"), pre, overrides, "plugin")
        plug += _commands(sc, os.path.join(path, "commands"), pre, overrides, "plugin", deep=False)
    seen, items = set(), []
    for it in user + _by_cmd(proj) + _by_cmd(plug):
        if it["cmd"] not in seen:
            seen.add(it["cmd"])
            items.append(it)
    return items, tuple(sc.seen)


def _signature(sig):
    return tuple((p, _mtime(p)) for p, _old in sig)


def listing(cwd, *, cfg=None, home=None, now=None):
    """받는 세션(cwd)이 부를 수 있는 스킬·명령 → `[{"cmd", "desc", "text", "src", "path"}]`(`text` = `"/" + cmd + " "`, `src` = user·project·plugin, `path` = 읽은 파일). 차례는 사용자(가나다)
    · 프로젝트 · 플러그인, 같은 `cmd` 는 앞이 이긴다. cwd 의 앞 `~` 는 홈으로 편다. `now` 는 monotonic 시각(시험용). 읽기만 한다."""
    home = home or os.path.expanduser("~")
    if isinstance(cwd, str) and (cwd == "~" or cwd.startswith("~/")):
        cwd = home + cwd[1:]
    cfg = cfg or claudedirs.current() or os.path.join(home, ".claude")
    key, t = (cfg, home, cwd), time.monotonic() if now is None else now
    with _lock:
        hit = _cache.get(key)
        if hit and t - hit[0] < RECHECK_S:
            return [dict(x) for x in hit[2]]
        if hit:
            sig = _signature(hit[1])
            if sig == hit[1]:
                _cache[key] = (t, sig, hit[2])
                return [dict(x) for x in hit[2]]
        items, sig = _scan(cfg, home, cwd)
        _cache[key] = (t, sig, items)
        while len(_cache) > _CACHE_MAX:
            del _cache[min(_cache, key=lambda k: _cache[k][0])]
        return [dict(x) for x in items]
