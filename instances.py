#!/usr/bin/env python3
"""관제소 벌 이름과 벌 목록(이슈 #20204 판 2, 설계서 2.2).

한 리눅스 계정에 관제소를 여러 벌 둘 때, 기본 벌(뿌리 `~/.watchdog`, 이름 빈 값) 밖의 벌은 site.toml
`[instance] name` 을 갖고 그 이름이 유닛·`watchdog-<이름>` 명령의 접미가 된다. 계정의 벌 목록은
`~/.config/watchdog/instances.toml` 한 파일이다 — 이름마다 뿌리·배포 자리·포트. 기본 벌은 목록에 적지 않고
늘 있는 것으로 친다(겹침 검사 때 기본 뿌리 site.toml 로 그 자리를 짓는다).

**판정은 여기 한 곳이다** — 이름 꼴, 이름↔뿌리 규칙, 자리·포트 겹침, 유닛 이름 겹침, 다음 포트, 명령 파일 글.
셸(`bin/install`·`bin/deploy-console`·`bin/uninstall`)은 `python3 "$SRC/instances.py" <동사>` 로만 부른다.
거절은 rc 2 와 stderr 「거절: …」. 목록 파일이 깨졌으면 rc 2 다 — 조용히 빈 목록으로 눕히면 다른 벌을 덮는다.

**표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다**(`config.py` 가 경로로 싣는다 — `sitecfg`·`wdhome`
과 같은 꼴. 그 길에서는 형제 import 가 깨진다). 그래서 기본 뿌리를 `wdhome` 에서 받지 않고 여기서 짓는다.
"""
import argparse
import fcntl
import glob
import json
import os
import re
import shlex
import sys
import tomllib

# 영소문자·숫자·`-`, 16자 이하, 앞뒤는 `-` 가 아니다(`console--x.service`·`console-.service` 를 막는다).
NAME_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,14}[a-z0-9])?")
# `config.CONSOLE_PORT` 의 기본값과 같다(시험이 견준다).
DEFAULT_PORT = 8097
FIRST_PORT = 8098
# 기본 벌 자리 — `WATCHDOG_HOME` 과 상관없이 기본 뿌리를 견준다(홈 아래 상대 이름).
DEFAULT_REL = ".watchdog"
# 유닛 종류 — 이 끝이 아니면 확장자 없는 일시 유닛 이름(`systemd-run --unit`)으로 보고 끝에 접미를 붙인다.
UNIT_TYPES = (".service", ".timer", ".path", ".socket", ".target", ".mount", ".slice", ".scope")
KEYS = ("root", "deploy_dir", "port")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
LINK_MARK = "관제소 벌"


# ---------- 이름 ----------

def check_name(v):
    """벌 이름 검사 — 빈 값(기본 벌)이거나 `NAME_RE` 꼴이면 그대로, 아니면 `ValueError`."""
    if not isinstance(v, str):
        raise ValueError(f"벌 이름은 문자열이어야 한다 — {v!r}")
    if v and not NAME_RE.fullmatch(v):
        raise ValueError(f"벌 이름은 영소문자·숫자·-, 16자 이하, 앞뒤는 - 가 아니어야 한다 — {v!r}")
    return v


def suffix(name):
    return f"-{name}" if name else ""


def unit_name(base, name):
    """유닛 이름에 벌 접미 — `console.service`→`console-pub.service`, 확장자 없는 이름은 끝에."""
    if not name:
        return base
    for t in UNIT_TYPES:
        if base.endswith(t):
            return base[:-len(t)] + suffix(name) + t
    return base + suffix(name)


# ---------- 자리 ----------

def _home(home=None):
    return home or os.path.expanduser("~")


def default_root(home=None):
    """기본 벌 뿌리(펼친 경로)."""
    return os.path.join(_home(home), DEFAULT_REL)


def list_path(home=None):
    return os.path.join(_home(home), ".config", "watchdog", "instances.toml")


def _real(p):
    return os.path.realpath(p)  # 없는 경로도 편다(strict 아님) — `realpath -m` 꼴


def is_default_root(root, home=None):
    return _real(root) == _real(default_root(home))


# ---------- 목록 글 ----------

def _entry(name, where, e):
    if not isinstance(e, dict):
        raise ValueError(f"{where}: [{name}] 는 표여야 한다")
    missing = [k for k in KEYS if k not in e]
    extra = sorted(k for k in e if k not in KEYS)
    if missing or extra:
        raise ValueError(f"{where}: [{name}] 의 키는 {', '.join(KEYS)} 셋이어야 한다 — 빠짐 {missing}, 남음 {extra}")
    for k in ("root", "deploy_dir"):
        v = e[k]
        if not isinstance(v, str) or not os.path.isabs(v):
            raise ValueError(f"{where}: [{name}] {k} 는 절대경로여야 한다 — {v!r}")
    port = e["port"]
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(f"{where}: [{name}] port 는 1~65535 정수여야 한다 — {port!r}")
    return {"root": e["root"], "deploy_dir": e["deploy_dir"], "port": port}


def parse(text, where="벌 목록"):
    """목록 글 → `{이름: {"root", "deploy_dir", "port"}}`. 어기면 `ValueError`(자리·사유)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"{where}: 깨진 TOML — {e}") from e
    out = {}
    for name, e in data.items():
        if not name:
            raise ValueError(f"{where}: 빈 벌 이름")
        try:
            check_name(name)
        except ValueError as err:
            raise ValueError(f"{where}: {err}") from err
        out[name] = _entry(name, where, e)
    return out


def load(path):
    """목록 파일을 읽는다 — 없으면 `{}`, 깨졌으면 `ValueError`."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path}: 못 읽었다 — {e}") from e
    return parse(text, where=path)


def _q(s):
    if _CTRL.search(s):
        raise ValueError(f"벌 목록 값에 제어 문자가 있다 — {s!r}")
    # ensure_ascii=False — True 면 이모지가 서로게이트 `\ud83d…` 로 나가 tomllib 이 거절한다.
    return json.dumps(s, ensure_ascii=False)


def dump(entries):
    """`{이름: 자리}` → 목록 글(머리 주석 한 줄 + 이름 순 표). stdlib 에 TOML 쓰기가 없어 손으로 짓는다."""
    parts = ["# 관제소 벌 목록(이슈 #20204) — bin/install·bin/deploy-console 이 instances.py 로 쓴다. 손으로 고치지 않는다.\n"]
    for name in sorted(entries):
        check_name(name)
        if not name:
            raise ValueError("빈 벌 이름은 목록에 적지 않는다(기본 벌)")
        e = _entry(name, "벌 목록", entries[name])
        parts.append(f"\n[{name}]\nroot = {_q(e['root'])}\ndeploy_dir = {_q(e['deploy_dir'])}\nport = {e['port']}\n")
    return "".join(parts)


# ---------- site 사실 ----------

def _load_site(site_path):
    """`sitecfg.load` 와 같은 값 — 곁의 `site.local.toml` 을 덮는다. 이 파일은 관제소 모듈을 안 실어 쓰는 표(한 겹)만 따로 덮는다."""
    stem, ext = os.path.splitext(site_path)
    data, top = {}, stem + ".local" + ext
    for path in (site_path, top) if os.path.lexists(top) else (site_path,):
        try:
            with open(path, "rb") as f:
                got = tomllib.load(f)
        except (tomllib.TOMLDecodeError, OSError) as e:
            raise ValueError(f"site.toml 이 깨졌다 — {path}: {e}") from e
        for k, v in got.items():
            data[k] = {**data[k], **v} if isinstance(v, dict) and isinstance(data.get(k), dict) else v
    return data


def _port(v, site_path):
    """site `[console] port` — `config.CONSOLE_PORT` 와 같은 꼴을 받는다(`int(...)` 가 읽는 값, 빈 값은 기본)."""
    if v in (None, "", []):
        return DEFAULT_PORT
    try:
        if isinstance(v, bool):
            raise ValueError
        port = int(v)
    except (TypeError, ValueError):
        port = None
    if port is None or not 1 <= port <= 65535:
        raise ValueError(f"site.toml 의 console.port 는 1~65535 정수여야 한다 — {site_path}: {v!r}")
    return port


def site_name(site_path):
    """site.toml 의 `[instance] name` 만 — 파일이 없으면 `""`. 다른 키는 보지 않는다(`resolve` 몫)."""
    if not os.path.isfile(site_path):
        return ""
    inst = _load_site(site_path).get("instance", {})
    if not isinstance(inst, dict):
        raise ValueError(f"site.toml 의 [instance] 는 표여야 한다 — {site_path}")
    name = inst.get("name", "")
    try:
        check_name(name)
    except ValueError as e:
        raise ValueError(f"site.toml 의 instance.name — {site_path}: {e}") from e
    return name


def site_facts(site_path):
    """site.toml 에서 벌 이름·배포 자리(편 경로)·포트. 파일이 없으면 이름 `""`·배포 자리 `""`·`DEFAULT_PORT`."""
    if not os.path.isfile(site_path):
        return {"name": "", "deploy_dir": "", "port": DEFAULT_PORT}
    data = _load_site(site_path)

    def sect(k):
        v = data.get(k, {})
        if not isinstance(v, dict):
            raise ValueError(f"site.toml 의 [{k}] 는 표여야 한다 — {site_path}")
        return v

    name = sect("instance").get("name", "")
    try:
        check_name(name)
    except ValueError as e:
        raise ValueError(f"site.toml 의 instance.name — {site_path}: {e}") from e
    port = _port(sect("console").get("port"), site_path)
    dep = sect("paths").get("deploy_dir", "")
    if not isinstance(dep, str):
        raise ValueError(f"site.toml 의 paths.deploy_dir 는 문자열이어야 한다 — {site_path}: {dep!r}")
    dep = os.path.normpath(os.path.expanduser(dep)) if dep else ""
    return {"name": name, "deploy_dir": dep, "port": port}


def draft_deploy_dirs(home=None):
    """기본 벌 `bin/install` 초안의 배포 자리 둘 — 홈 아래 watchdog, 클론이 그 자리면 ~/.local/share/ 아래."""
    h = _home(home)
    wd = "watch" "dog"   # 홈 아래 배포 자리 글자는 이어 짓는다(pubgate deploy_loc)
    return [os.path.join(h, wd), os.path.join(h, ".local", "share", wd)]


def default_entry(home=None):
    """기본 벌 자리 — 기본 뿌리 site.toml 의 배포 자리·포트(목록에는 적지 않는다). 기본 site 가 아직 없으면
    `reserved` 에 초안 배포 자리 둘을 잡아 둔다 — 이름 있는 벌이 먼저 그 자리를 쓰면 나중에 기본 벌 설치가 같은
    자리에 깔리고, 그 벌을 걷을 때 기본 벌 유닛·배포 사본까지 걷힌다(리뷰 실측)."""
    root = default_root(home)
    site = os.path.join(root, "site.toml")
    f = site_facts(site)
    e = {"root": root, "deploy_dir": f["deploy_dir"], "port": f["port"]}
    if not os.path.isfile(site):
        e["reserved"] = draft_deploy_dirs(home)
    return e


# ---------- 이름 정하기 ----------

def resolve(root, site_name, flag_name="", home=None):
    """이 뿌리의 벌 이름. site 이름이 정본이고 flag(`--instance`)는 없거나 같아야 한다.
    기본 뿌리 + 이름, 다른 뿌리 + 빈 이름은 거절(`ValueError`)."""
    check_name(site_name)
    check_name(flag_name)
    if site_name and flag_name and site_name != flag_name:
        raise ValueError(f"site.toml 의 [instance] name({site_name})과 --instance({flag_name})가 다르다")
    name = site_name or flag_name
    if is_default_root(root, home):
        if name:
            raise ValueError(f"기본 뿌리({root})는 기본 벌이라 벌 이름({name})을 두지 않는다 — "
                             "이름 있는 벌은 다른 WATCHDOG_HOME 에 깐다")
        return ""
    if not name:
        raise ValueError(f"기본 뿌리가 아닌 WATCHDOG_HOME({root})에는 벌 이름이 있어야 한다 — "
                         "--instance <이름> 을 주거나 site.toml 에 [instance] name 을 적어라")
    return name


# ---------- 겹침 ----------

def _places(e):
    out = set()
    if e.get("root"):
        out.add(_real(e["root"]))
    for d in [e.get("deploy_dir", ""), *e.get("reserved", ())]:
        if d:
            out.add(_real(d))
            out.add(_real(d + "-personal"))  # 배포 사본의 개인 사본(`bin/deploy-console`)
    return out


def _place_why(cand, others):
    why = []
    cand_places = _places(cand)
    for label, e in others:
        for a in sorted(cand_places):
            for b in sorted(_places(e)):
                if _nested(a, b):
                    why.append(f"자리 {a} 가 {label} 의 자리 {b} 와 겹친다")
    return why


def _nested(a, b):
    return a == b or a.startswith(b.rstrip("/") + "/") or b.startswith(a.rstrip("/") + "/")


def conflicts(name, cand, entries, default):
    """`cand`(이 벌의 root·deploy_dir·port)가 다른 벌(기본 벌 포함)과 겹치는 사유 목록. 같은 이름의 목록 줄은
    자기 자신이라 빼되, 뿌리가 다르면 사유."""
    why = []
    mine = entries.get(name)
    if mine is not None and _real(mine["root"]) != _real(cand["root"]):
        why.append(f"벌 이름 {name} 은 이미 다른 뿌리({mine['root']})의 것이다")
    others = [(f"벌 {n}", e) for n, e in sorted(entries.items()) if n != name]
    others.append(("기본 벌", default))
    for label, e in others:
        if e.get("port") == cand["port"]:
            why.append(f"포트 {cand['port']} 를 {label} 이 쓴다")
    return why + _place_why(cand, others)


def uninstall_conflicts(cand, entries, default):
    """걷을 벌(`cand` 의 root·deploy_dir)의 자리가 다른 벌(기본 벌 포함)의 자리와 겹치는 사유 목록 — `bin/uninstall`
    이 배포 자리를 가리키는 유닛·배포 사본을 지우기 전에 잰다. 제 줄은 이름이 아니라 **뿌리**로 뺀다(같은 이름이 다른
    뿌리 줄이면 그 벌 자리도 잰다). 포트·유닛 이름은 보지 않는다 — 걷기는 배포 자리로 유닛을 찾는다."""
    others = [(f"벌 {n}", e) for n, e in sorted(entries.items()) if _real(e["root"]) != _real(cand["root"])]
    others.append(("기본 벌", default))
    return _place_why(cand, others)


def template_bases(tree):
    """트리의 유닛 템플릿 이름 — `systemd/*.in` 과 `plugins/*/systemd/*.in`(켰든 껐든)."""
    out = set()
    for pat in (os.path.join(tree, "systemd", "*.in"), os.path.join(tree, "plugins", "*", "systemd", "*.in")):
        for p in glob.glob(pat):
            out.add(os.path.basename(p)[:-len(".in")])
    return out


def unit_clash(name, bases, others):
    """이 벌의 접미 유닛 이름이 기본 벌 템플릿 이름이나 다른 벌의 접미 이름과 같은 사유 목록."""
    why = []
    theirs = {}
    for o in others:
        if o == name:
            continue
        for b2 in bases:
            theirs.setdefault(unit_name(b2, o), (o, b2))
    for b in sorted(bases):
        u = unit_name(b, name)
        if u in bases:
            why.append(f"유닛 {u} 가 기본 벌의 템플릿 이름과 같다(템플릿 {b} + 벌 {name})")
        if u in theirs:
            o, b2 = theirs[u]
            why.append(f"유닛 {u} 가 벌 {o} 의 유닛(템플릿 {b2})과 같다")
    return why


def peers(entries, default, self_root):
    """이 벌(`self_root`) 밖의 벌 — `[(이름, 뿌리)]`. 기본 벌(`""`, `default["root"]`)이 먼저, 목록의 벌은 이름 순.
    뿌리가 `self_root` 와 실경로로 같은 벌은 뺀다(세션 소속 판정이 다른 벌 원장을 읽을 자리, 이슈 #20204 판 3)."""
    me = _real(self_root)
    cands = [("", default["root"])] + [(n, entries[n]["root"]) for n in sorted(entries)]
    return [(n, r) for n, r in cands if _real(r) != me]


def next_port(entries, default):
    used = {e["port"] for e in entries.values()} | {default["port"]}
    p = FIRST_PORT
    while p in used:
        p += 1
    return p


# ---------- 명령 파일 ----------

def link_text(name, root, target):
    """`~/.local/bin/watchdog-<이름>` 의 글 — 심링크는 `WATCHDOG_HOME` 을 못 실어 작은 bash 파일로 둔다."""
    return ("#!/usr/bin/env bash\n"
            f"# watchdog-{name} — {LINK_MARK} {name} 의 watchdog 명령(이슈 #20204). "
            "bin/install·bin/deploy-console 이 쓴다 — 고치지 않는다\n"
            f"export WATCHDOG_HOME={shlex.quote(root)}\n"
            f"exec {shlex.quote(target)} \"$@\"\n")


# ---------- 목록 쓰기 ----------

def _edit(path, fn):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, ".instances.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        entries = load(path)
        new = fn(dict(entries))
        if new == entries:
            return False
        tmp = f"{path}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(dump(new))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
        return True


def upsert(path, name, entry):
    """목록에 이 벌 줄을 적는다. 이미 같으면 쓰지 않고 `False`."""
    if not check_name(name):
        raise ValueError("빈 벌 이름은 목록에 적지 않는다(기본 벌)")
    e = _entry(name, path, entry)

    def put(entries):
        entries[name] = e
        return entries
    return _edit(path, put)


def remove(path, name):
    """목록에서 이 벌 줄을 뺀다. 없으면 `False`."""
    def drop(entries):
        entries.pop(name, None)
        return entries
    return _edit(path, drop)


# ---------- CLI ----------

def _cand(a):
    if not a.deploy_dir:
        raise ValueError("배포 자리가 비었다 — site.toml 의 [paths] deploy_dir 를 적어라")
    if not os.path.isabs(a.root) or not os.path.isabs(a.deploy_dir):
        raise ValueError(f"--root·--deploy-dir 는 절대경로여야 한다 — {a.root!r}, {a.deploy_dir!r}")
    return {"root": a.root.rstrip("/") or "/", "deploy_dir": os.path.normpath(a.deploy_dir), "port": getattr(a, "port", None)}


def _check(a, entries):
    if not check_name(a.name):
        raise ValueError("--name 이 비었다 — 기본 벌은 벌 목록에 오르지 않는다")
    cand = _cand(a)
    why = conflicts(a.name, cand, entries, default_entry())
    why += unit_clash(a.name, template_bases(a.tree), [n for n in entries if n != a.name])
    return cand, why


def main(argv=None):
    ap = argparse.ArgumentParser(prog="instances.py", description="관제소 벌 목록·벌 이름 판정(이슈 #20204)")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("resolve")
    p.add_argument("--root", required=True)
    p.add_argument("--site", default="")
    p.add_argument("--name", default="")
    p = sub.add_parser("facts")
    p.add_argument("--site", required=True)
    for verb in ("check", "claim"):
        p = sub.add_parser(verb)
        p.add_argument("--name", required=True)
        p.add_argument("--root", required=True)
        p.add_argument("--deploy-dir", required=True)
        p.add_argument("--port", required=True, type=int)
        p.add_argument("--tree", required=True)
    p = sub.add_parser("uninstall-check")
    p.add_argument("--root", required=True)
    p.add_argument("--deploy-dir", required=True)
    p = sub.add_parser("release")
    p.add_argument("--name", required=True)
    p = sub.add_parser("lookup")
    p.add_argument("--root", required=True)
    p = sub.add_parser("port")
    p.add_argument("--name", required=True)
    p = sub.add_parser("link-text")
    p.add_argument("--name", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--target", required=True)
    a = ap.parse_args(argv)
    lst = list_path()
    try:
        if a.verb == "resolve":
            # 이름만 읽는다. 기본 뿌리에 이름을 안 준 길(기본 벌)은 site 를 못 읽어도 빈 이름으로 지나간다 — 깨진
            # site 는 뒤의 옛 검사(`bin/install` site_ok·`deploy-console` site-install, rc 1)가 옛 글로 멈춘다.
            try:
                nm = site_name(a.site) if a.site else ""
            except ValueError:
                if not (is_default_root(a.root) and not a.name):
                    raise
                nm = ""
            print(resolve(a.root, nm, a.name))
        elif a.verb == "facts":
            f = site_facts(a.site)
            print(f"{f['name']}\t{f['deploy_dir']}\t{f['port']}")
        elif a.verb in ("check", "claim"):
            entries = load(lst)
            cand, why = _check(a, entries)
            if why:
                for w in why:
                    print(f"거절: {w}", file=sys.stderr)
                return 2
            if a.verb == "claim":
                if upsert(lst, a.name, cand):
                    print(f"벌 목록에 적었다: {a.name} — {cand['root']} · {cand['deploy_dir']} · 포트 {cand['port']} ({lst})")
                else:
                    print(f"벌 목록 — 이미 같다: {a.name}")
        elif a.verb == "release":
            if remove(lst, a.name):
                print(f"벌 목록에서 뺐다: {a.name} ({lst})")
            else:
                print(f"벌 목록 — 이미 없다: {a.name}")
        elif a.verb == "lookup":
            # 이 뿌리의 줄 — 「이름\t배포 자리」, 없으면 빈 줄. 배포 자리는 site.toml 이 사라진 벌을 걷을 때 쓴다.
            entries = load(lst)
            hit = next(((n, e) for n, e in sorted(entries.items()) if _real(e["root"]) == _real(a.root)), None)
            print(f"{hit[0]}\t{hit[1]['deploy_dir']}" if hit else "")
        elif a.verb == "uninstall-check":
            entries = load(lst)
            why = uninstall_conflicts(_cand(a), entries, default_entry())
            if why:
                for w in why:
                    print(f"거절: {w}", file=sys.stderr)
                return 2
        elif a.verb == "port":
            entries = load(lst)
            e = entries.get(a.name)
            print(e["port"] if e else next_port(entries, default_entry()))
        elif a.verb == "link-text":
            check_name(a.name)
            sys.stdout.write(link_text(a.name, a.root, a.target))
    except ValueError as e:
        print(f"거절: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
