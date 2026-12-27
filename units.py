"""systemd 사용자 유닛 템플릿 렌더(이슈 #1053, 3단계 판 D, 결정 1049.7).

유닛은 소유자 디렉터리의 `systemd/<유닛 이름>.in` 템플릿이다 — 핵심은 관제소 디렉터리의 `systemd/`,
플러그인은 `config.enabled_plugin_dirs()` 가 고른 디렉터리의 `systemd/`. 등록부(`reg.*`) 자리는 없다:
`bin/units` 와 `bin/deploy-console` 은 콘솔 밖에서 돌고 플러그인의 `register` 를 실행하지 않아야 한다
(머지 저장소 선언 파일, 결정 947.18 과 같은 까닭). 켤 목록 규칙은 등록부와 같음이 재어진
`enabled_plugin_dirs` 하나를 쓴다 — 꺼진 플러그인의 유닛은 렌더되지도, 요구되지도 않는다.

자리표시자는 `@이름@` 꼴 여덟(`NAMES`)이다. 경로 값은 홈 아래면 systemd 지정자 `%h/<상대>` 로 적는다
(`home_form`). 모르는 `@대문자@` 는 렌더 거절이다 — 조용히 남기면 systemd 가 글자 그대로 경로로 읽는다.
인터프리터는 `@PYTHON@`(site `[console] python`, 기본 `/usr/bin/python3`)이다 — 부른 셸의 인터프리터가 아니라
사이트 값이 정하므로 렌더 결과는 흔들리지 않는다(이슈 #1165: 시스템 파이썬이 3.9 인 머신은 3.11 을 가리킨다).
`@PATH_ENV@` 는 한 줄 전체를 차지하는 자리다 — 파이썬이 기본이면 빈 값이라 그 줄이 통째로 빠지고(렌더가 옛 글자 그대로),
아니면 `Environment=PATH=` 줄이다. PATH 줄은 유저 매니저의 PATH 를 *대체*하므로(JDK·cargo·/usr/local 이 빠진다)
기본 파이썬인 개인 설치에는 싣지 않는다. `@WD_HOME@` 은 상태 뿌리(`WATCHDOG_HOME`, 이슈 #20204)다 — 기본 뿌리면
`%h/.watchdog` 이라 기본 벌 렌더는 판 2 앞 글자 그대로다.

**벌(이슈 #20204 판 2).** site `[instance] name`(`config.INSTANCE`)이 있는 벌은 유닛 이름에 `-<이름>` 이 붙고
(`instances.unit_name`), 짝 지시어(`PARTNER_KEYS`) 값 중 템플릿 이름인 낱말도 접미 이름이 되며, `.service` 는
`[Service]` 바로 다음 줄에 `Environment=WATCHDOG_HOME=<뿌리>` 를 받는다 — 그 줄이 이 벌 유닛의 표식이다.
`stale` 은 제 벌 이름만 본다. 같은 계정의 다른 벌·남의 같은 이름 파일을 덮지 않게 `instance_problem`(이름↔뿌리
규칙, 유닛 이름 겹침)과 `foreign`(표식 없는 같은 이름 설치본)이 쓰기 전에 거절 사유를 낸다. 이름이 빈 값이면
아무것도 바꾸지 않는다(기본 벌 글자 그대로).

**설치는 사람이다(결정 1049.7).** `install` 은 `bin/units install --yes` 로만 불린다. 쓰기는 같은 디렉터리
임시 파일 → `os.replace` 라 심링크였던 자리도 일반 파일이 되고, 그다음 `daemon-reload` 한 번과 timer
켜기·띄우기만 한다. 재시작은 안 한다 — 상주 서비스는 배포(`bin/deploy-console`)나 사람이 다시 띄운다.

로직은 여기가 들고 `bin/units` 는 인자와 출력만 한다(`bin/backup-state` ↔ `state_backup` 과 같은 나눔).
표준 라이브러리와 `config` 만 쓴다."""
import difflib
import glob
import os
import re
import subprocess
import tempfile

import config
import timers

MARK = re.compile(r"@([A-Z][A-Z0-9_]*)@")
SOLE_MARK = re.compile(r"^@([A-Z][A-Z0-9_]*)@\n", re.M)
NAMES = ("WD_DIR", "DEPLOY_DIR", "TLS_CERT", "TLS_KEY", "CONSOLE_BIND", "PYTHON", "PATH_ENV", "WD_HOME")
# 다른 유닛 이름을 값으로 받는 지시어 — 이름 있는 벌은 그 값 중 템플릿 이름인 낱말에 접미를 붙인다.
PARTNER_KEYS = ("Unit", "After", "Before", "Wants", "Requires", "BindsTo", "PartOf", "Conflicts", "OnFailure")
PARTNER_LINE = re.compile(r"^(\s*(?:%s)=)(.*)$" % "|".join(PARTNER_KEYS))
# `Environment=` 한 줄에 그대로 적을 수 없는 뿌리 글자(빈칸은 대입을 가르고 따옴표·역슬래시는 풀린다).
UNSAFE_ENV = re.compile(r"[\s\"'\\]")
UNIT_DIR = os.path.join(os.path.expanduser("~"), ".config", "systemd", "user")
SUFFIX = ".in"


class UnitError(Exception):
    """렌더할 수 없는 템플릿 — 모르는 자리표시자, 소유자 사이의 이름 겹침."""


def home_form(path, home=None):
    """경로를 유닛에 적는 꼴로. `~` 를 펴고 끝 `/` 를 뗀다. 홈 자체면 `%h`, 홈 아래면 `%h/<상대>`,
    아니면 그대로. 홈 접두는 경로 조각 단위로 잰다 — 홈이 `/x/u` 일 때 `/x/ux` 는 홈 아래가 아니다."""
    home = (home or os.path.expanduser("~")).rstrip("/") or "/"
    p = str(path)
    if p == "~" or p.startswith("~/"):
        p = home + p[1:]
    else:
        p = os.path.expanduser(p)
    p = p.rstrip("/") or "/"
    if p == home:
        return "%h"
    if home != "/" and p.startswith(home + "/"):
        return "%h/" + p[len(home) + 1:]
    return p


PATH_ENV_TEXT = (
    "# `#!/usr/bin/env python3` 로 도는 bin/* 이 `~/.local/bin/python3`(시스템 파이썬이 낡은 머신의 3.11 심링크)를 먼저\n"
    "# 보게 한다(이슈 #1165). 사이트 `[console] python` 이 기본이 아닐 때만 실린다.\n"
    "Environment=PATH=%h/.local/bin:/usr/bin:/bin")


def path_env(python):
    """`@PATH_ENV@` 의 값. `python` 이 기본(`config.DEFAULT_PYTHON`)이면 빈 값, 아니면 주석과 PATH 줄."""
    return "" if python == config.DEFAULT_PYTHON else PATH_ENV_TEXT


def values(home=None, root=None):
    """{자리표시자 이름: 값}. `@WD_DIR@` 는 `config.WD_DIR` 가 아니라 `config.CLI_ROOT`(세션 CLI 의 부모)다 —
    워크트리에서 렌더해도 사용자 site 의 `[paths] cli_bin` 으로 메인 체크아웃 자리가 나와야 설치본과 같다.
    사이트 설정이 없는 설치에서는 둘이 같다. `@DEPLOY_DIR@` 는 배포 사본이 없는 설치(빈 값)면 `@WD_DIR@`
    와 같은 값이다 — 빈 글자로 채우면 `ExecStart=/console.py` 같은 유닛이 나온다. `@WD_HOME@` 은 `root`(없으면
    `config.wdhome.root()`)를 같은 `%h` 꼴로 적는다."""
    return {
        "WD_DIR": home_form(config.CLI_ROOT, home),
        "DEPLOY_DIR": home_form(config.DEPLOY_DIR or config.CLI_ROOT, home),
        "TLS_CERT": home_form(config.TLS_CERT, home),
        "TLS_KEY": home_form(config.TLS_KEY, home),
        "CONSOLE_BIND": config.CONSOLE_BIND,
        "PYTHON": home_form(config.CONSOLE_PYTHON, home),
        "PATH_ENV": path_env(config.CONSOLE_PYTHON),
        "WD_HOME": home_form(root or config.wdhome.root(), home),
    }


def templates(env=None, plugins_dir=None, disabled=False):
    """[(소유자, 유닛 이름, 템플릿 경로)] — 핵심(`"core"`, `config.WD_DIR/systemd/*.in`)이 먼저, 그다음
    켠 플러그인의 `<디렉터리>/systemd/*.in`(플러그인 이름 순). 유닛 이름은 파일 이름에서 `.in` 을 뗀 것.
    두 소유자가 같은 이름을 내면 `UnitError` — 설치 자리(`~/.config/systemd/user/`)는 하나라 한쪽이 조용히
    다른 쪽을 덮는다."""
    out = []
    seen = {}

    def add(owner, d):
        sd = os.path.join(d, "systemd")
        try:
            names = sorted(os.listdir(sd))
        except OSError:
            return
        for fn in names:
            p = os.path.join(sd, fn)
            if not (fn.endswith(SUFFIX) and len(fn) > len(SUFFIX) and os.path.isfile(p)):
                continue
            name = fn[:-len(SUFFIX)]
            if name in seen:
                raise UnitError(f"유닛 이름이 겹친다: {name} — {seen[name]} 와 {owner} 가 함께 낸다")
            seen[name] = owner
            out.append((owner, name, p))

    if disabled:                                 # 찾았지만 꺼진 플러그인 몫만(이슈 #20187, `stale` 이 쓴다)
        on = config.enabled_plugin_dirs(env, plugins_dir)
        for owner, d in config.found_plugin_dirs(env, plugins_dir).items():
            if owner not in on:
                add(owner, d)
        return out
    add("core", config.WD_DIR)
    for owner, d in config.enabled_plugin_dirs(env, plugins_dir).items():
        add(owner, d)
    return out


def render_text(text, vals, where="템플릿"):
    """`MARK` 를 `vals` 로 채운다. 모르는 이름은 `UnitError`(어디·몇째 줄인지 담는다). 자리표시자 하나뿐인 줄의
    값이 빈 글자면 그 줄을 통째로 뺀다(빈 줄을 남기지 않는다 — `@PATH_ENV@`)."""
    text = SOLE_MARK.sub(lambda m: "" if vals.get(m.group(1)) == "" else m.group(0), text)
    def sub(m):
        k = m.group(1)
        if k not in vals:
            line = text.count("\n", 0, m.start()) + 1
            raise UnitError(f"{where}:{line}: 모르는 자리표시자 @{k}@ (아는 것: {', '.join(NAMES)})")
        return vals[k]
    return MARK.sub(sub, text)


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _instance(instance):
    return config.INSTANCE if instance is None else config.instances.check_name(instance)


def home_env_line(wd_home):
    """이름 있는 벌 `.service` 의 표식 줄(줄 끝 없이)."""
    return f"Environment=WATCHDOG_HOME={wd_home}"


def _partners(env, plugins_dir):
    """찾은 템플릿 이름 전부 — 켠 것과 꺼진 플러그인 몫."""
    return ({n for _o, n, _p in templates(env, plugins_dir)}
            | {n for _o, n, _p in templates(env, plugins_dir, disabled=True)})


def _for_instance(name, text, inst, partners, wd_home, where="템플릿"):
    """렌더한 글을 이름 있는 벌 `inst` 의 글로 — 짝 지시어 값의 템플릿 이름에 접미, `.service` 는 `[Service]`
    다음 줄에 뿌리 표식. 주석 줄과 템플릿 이름이 아닌 낱말(`network-online.target`)은 그대로다."""
    rest = wd_home[len("%h/"):] if wd_home.startswith("%h/") else wd_home
    if UNSAFE_ENV.search(wd_home) or "%" in rest:
        raise UnitError(f"{where}: 뿌리 {wd_home!r} 는 Environment=WATCHDOG_HOME= 한 줄에 그대로 적을 수 없다"
                        " — 빈칸·따옴표·역슬래시·% 가 없는 경로로")

    def ren(m):
        w = m.group(0)
        return config.instances.unit_name(w, inst) if w in partners else w
    out = []
    placed = not name.endswith(".service")
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        m = None if body.lstrip().startswith(("#", ";")) else PARTNER_LINE.match(body)
        if m:
            line = m.group(1) + re.sub(r"\S+", ren, m.group(2)) + line[len(body):]
        out.append(line)
        if not placed and body.strip() == "[Service]":
            out.append(home_env_line(wd_home) + "\n")
            placed = True
    if not placed:
        raise UnitError(f"{where}: [Service] 절이 없어 WATCHDOG_HOME 을 넣을 자리가 없다(벌 {inst})")
    return "".join(out)


def _render_one(name, path, vals, inst, partners):
    """(설치 이름, 렌더한 글) — 기본 벌은 템플릿 이름·글 그대로."""
    text = render_text(_read(path), vals, where=path)
    if not inst:
        return name, text
    return (config.instances.unit_name(name, inst),
            _for_instance(name, text, inst, partners, vals["WD_HOME"], where=path))


def render(env=None, plugins_dir=None, home=None, instance=None, root=None, over=None):
    """{유닛 이름: (소유자, 렌더한 글)} — 이름 순. `instance` 가 `None` 이면 `config.INSTANCE`, `root` 가 없으면
    `config.wdhome.root()`. 이름 있는 벌이면 이름·짝 이름에 접미가 붙고 `.service` 가 뿌리 표식을 받는다.
    `over` 는 `values` 에 덮을 값이다 — 관제소가 갈 다른 PC 의 유닛을 여기서 지을 때 쓴다(`seat.unit_texts`)."""
    vals = {**values(home, root), **(over or {})}
    if odd := sorted(vals.keys() - set(NAMES)):
        raise UnitError(f"모르는 자리표시자의 값이다: {', '.join(odd)}")
    inst = _instance(instance)
    partners = _partners(env, plugins_dir) if inst else set()
    out = {}
    for owner, name, path in templates(env, plugins_dir):
        key, text = _render_one(name, path, vals, inst, partners)
        if key in out:
            raise UnitError(f"벌 {inst} 의 유닛 이름이 겹친다: {key} — {out[key][0]} 와 {owner}")
        out[key] = (owner, text)
    return dict(sorted(out.items()))


def stale(rendered, env=None, plugins_dir=None, unit_dir=UNIT_DIR, home=None, instance=None, root=None):
    """[(소유자, 유닛 이름)] — 꺼진 플러그인의 유닛인데 설치 자리에 남은 것(이슈 #20187). 플러그인을 켜고 `bin/install`
    을 돌린 뒤 끄고 다시 돌리면 렌더 목록에서만 빠지고 파일과 timer 는 그대로 남아, 설정이 없는 유닛이 실패를
    되풀이했다(노트북 시험 설치 2026-12-09 실측: meetings 를 끈 뒤 stt timer 둘이 계속 돌았다).

    우리가 깐 것만 고른다 — 일반 파일이고, 지금 렌더한 글과 같거나 본문에 배포 자리(`@DEPLOY_DIR@` 값 + `/`)가
    있어야 한다. 심링크, 남의 자리를 가리키는 같은 이름 유닛, 지금 켠 소유자가 내는 이름은 건드리지 않는다.
    읽기만 한다 — 지우기는 `install` 이 한다.

    이름 있는 벌(이슈 #20204)은 템플릿 이름에 제 접미를 붙인 이름만 보고(맨 이름·다른 벌 이름은 안 센다),
    표식에 `Environment=WATCHDOG_HOME=<뿌리>` 줄을 더한다."""
    vals = values(home, root)
    inst = _instance(instance)
    partners = _partners(env, plugins_dir) if inst else set()
    marks = {vals["DEPLOY_DIR"] + "/", vals["WD_DIR"] + "/"}
    for v in (config.DEPLOY_DIR, config.CLI_ROOT):
        if v:
            marks.add(os.path.expanduser(str(v)).rstrip("/") + "/")
    if inst:
        marks.add(home_env_line(vals["WD_HOME"]) + "\n")
    out = []
    for owner, name, tpl in templates(env, plugins_dir, disabled=True):
        uname = config.instances.unit_name(name, inst)
        path = os.path.join(unit_dir, uname)
        if uname in rendered or os.path.islink(path) or not os.path.isfile(path):
            continue
        text = _read(path)
        try:
            mine = text == _render_one(name, tpl, vals, inst, partners)[1]
        except UnitError:
            mine = False
        if mine or any(m in text for m in marks):
            out.append((owner, uname))
    return sorted(out, key=lambda x: x[1])


def instance_problem(env=None, plugins_dir=None, instance=None, root=None, entries=None, home=None):
    """이 벌로 렌더·대조·설치하면 안 되는 사유 목록(빈 목록이면 통과) — 이름↔뿌리 규칙(`instances.resolve`: 기본
    뿌리가 아닌데 이름이 없다 / 기본 뿌리에 이름이 있다)과, 이름 있는 벌이면 유닛 이름 겹침(`instances.unit_clash`
    — 찾은 템플릿 이름 전부와 벌 목록의 다른 벌). `entries` 가 없으면 벌 목록 파일을 읽는다(기본 벌은 안 읽는다)."""
    inst = config.INSTANCE if instance is None else instance
    root = root or config.wdhome.root()
    try:
        config.instances.resolve(root, inst, home=home)
    except ValueError as e:
        return [str(e)]
    if not inst:
        return []
    if entries is None:
        try:
            entries = config.instances.load(config.instances.list_path(home))
        except ValueError as e:
            return [f"벌 목록을 못 읽었다 — {e}"]
    return config.instances.unit_clash(inst, _partners(env, plugins_dir), [n for n in entries if n != inst])


def _activates(name, text):
    """`.service` 가 아닌 유닛이 부르는 서비스 이름 — `Unit=` 값, 없으면 같은 줄기의 `.service`."""
    for line in text.splitlines():
        if line.startswith("Unit="):
            return line[len("Unit="):].split()[0]
    return name.rsplit(".", 1)[0] + ".service"


def foreign(rendered, unit_dir=UNIT_DIR, root=None, instance=None, home=None):
    """이름 있는 벌만 — 설치 자리에 같은 이름 파일(심링크 포함)이 있는데 렌더 글과 다르고 이 벌 표식
    (`Environment=WATCHDOG_HOME=<뿌리>` 줄)이 없는 사유 목록. 이름에 `-` 가 들어가 관제소 것이 아닌 같은 이름
    유닛(타워의 `watchdog-executor.service`)과 부딪칠 수 있다. `.service` 가 아닌 유닛은 표식 줄을 갖지 않으므로
    부르는 서비스(`_activates`) 설치본에 표식이 있으면 이 벌 것으로 본다. 기본 벌은 늘 빈 목록이다."""
    inst = _instance(instance)
    if not inst:
        return []
    mark = home_env_line(home_form(root or config.wdhome.root(), home)) + "\n"

    def marked(path):
        try:
            return mark in _read(path)
        except OSError:                              # 끊긴 링크
            return False
    why = []
    for name, (_owner, text) in sorted(rendered.items()):
        path = os.path.join(unit_dir, name)
        if not os.path.lexists(path):
            continue
        try:
            if _read(path) == text:
                continue
        except OSError:
            pass
        ours = marked(path if name.endswith(".service") else os.path.join(unit_dir, _activates(name, text)))
        if not ours:
            why.append(f"{path} 는 이 벌({inst}) 것이 아닌 같은 이름 유닛이다 — 렌더 글과 다르고 "
                       f"{mark.strip()} 표식이 없다. 덮지 않는다(옮기거나 지운 뒤 다시)")
    return why


def _systemctl(args):
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


def _off_set(off):
    """화면에서 끈 유닛 이름(`.timer` 뗀 꼴)에서 엔진 넷을 한 번 더 뺀다 — `timers.read_off` 가 이미 뺐지만
    두 겹이다(엔진이 꺼진 채 배포가 초록이면 관제소가 멈춘다, 이슈 #20223 판 2)."""
    return frozenset(off or ()) - timers.ENGINE


def _is_off(name, off):
    """렌더된 timer 유닛 이름이 끈 기록에 드나. 기록은 맨 이름이고 이름 있는 벌의 파일은 `<맨 이름>-<벌>.timer` 라(이슈 #20204)
    벌 접미를 뗀 꼴로 견준다."""
    if not name.endswith(".timer"):
        return False
    base = name[:-len(".timer")]
    suf = config.instances.suffix(config.INSTANCE)
    if suf and base.endswith(suf):
        base = base[:-len(suf)]
    return base in off


def off_unit_files(rendered, off):
    """렌더 대상 중 끈 기록에 드는 timer 유닛 파일 이름(`.timer` 붙은 채, 벌 접미 포함, 엔진 제외) — `bin/install` 8단계가
    스스로 고침 시작에서 건너뛸 이름이다."""
    off = _off_set(off)
    return sorted(n for n in rendered if _is_off(n, off))


def off_timers(rendered, off):
    """렌더 대상 중 화면에서 꺼 둔 timer 유닛 이름(`.timer` 뗀 꼴, 엔진 제외) — 계획 찍기용."""
    off = _off_set(off)
    return sorted(n[:-len(".timer")] for n in rendered if _is_off(n, off))


def check(rendered, unit_dir=UNIT_DIR, systemctl=None, off=frozenset()):
    """실패 줄 목록(빈 목록이면 통과) — 설치본이 없다 / 렌더 결과와 다르다 / 심링크다 / timer 가 enabled
    가 아니다. 읽기만 한다(`systemctl is-enabled`). `off`(화면에서 끈 유닛, 엔진 제외)에 든 timer 는
    enable 여부를 묻지 않는다 — 파일 대조는 그대로 한다. 심링크는 내용이 같아도 실패다 — 가리키는 저장소 파일이
    옮겨지거나 바뀌는 순간 설치본이 끊기거나 몰래 바뀐다(판 D 전의 calsync 둘이 그랬다)."""
    systemctl = systemctl or _systemctl
    off = _off_set(off)
    fails = []
    for name, (owner, text) in sorted(rendered.items()):
        path = os.path.join(unit_dir, name)
        if os.path.islink(path):
            fails.append(f"{path} 가 심링크다(→ {os.readlink(path)}) — 일반 파일이어야 한다({owner})")
        elif not os.path.isfile(path):
            fails.append(f"{path} 가 없다({owner})")
            continue
        elif _read(path) != text:
            fails.append(f"{path} 가 렌더 결과와 다르다({owner})")
        if name.endswith(".timer") and not _is_off(name, off):
            rc, out = systemctl(["is-enabled", name])
            state = (out or "").strip()
            if state != "enabled":
                fails.append(f"{name} 가 enable 되지 않았다({state or f'rc={rc}'}) — 깔려만 있으면 안 돈다")
    return fails


def plan_install(rendered, unit_dir=UNIT_DIR):
    """[(이름, "new"|"changed"|"symlink", unified diff)] — 쓸 파일만. 같은 일반 파일은 빠진다."""
    out = []
    for name, (_owner, text) in sorted(rendered.items()):
        path = os.path.join(unit_dir, name)
        if os.path.islink(path):
            kind = "symlink"
            try:
                old = _read(path)
            except OSError:                      # 끊긴 링크
                old = ""
        elif not os.path.exists(path):
            kind, old = "new", ""
        else:
            old = _read(path)
            if old == text:
                continue
            kind = "changed"
        diff = "".join(difflib.unified_diff(old.splitlines(True), text.splitlines(True),
                                            fromfile=path, tofile=f"{name} (렌더)"))
        out.append((name, kind, diff))
    return out


def _wants_outside(name, unit_dir):
    """`<unit_dir>/*.wants/<name>` 링크 중 unit_dir 밖을 가리키는 것이 있나."""
    home_dir = os.path.realpath(unit_dir)
    for link in glob.glob(os.path.join(unit_dir, "*.wants", name)):
        if not os.path.islink(link):
            continue
        target = os.path.join(os.path.dirname(link), os.readlink(link))
        if os.path.realpath(os.path.dirname(os.path.normpath(target))) != home_dir:
            return True
    return False


def place(rendered, unit_dir=UNIT_DIR, systemctl=None, before=()):
    """`plan_install` 의 파일을 쓰고 `daemon-reload` 한다 → 한 일. **켜지도 띄우지도 않는다** — 관제소를 넘겨받는 PC 에는 꺼진 채 깔린다(`seat.sit`). `before` 는
    실패 글에 함께 적을 앞의 일이다."""
    systemctl = systemctl or _systemctl
    done = []
    os.makedirs(unit_dir, exist_ok=True)
    for name, kind, _diff in plan_install(rendered, unit_dir):
        path = os.path.join(unit_dir, name)
        fd, tmp = tempfile.mkstemp(prefix=f".{name}.", dir=unit_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(rendered[name][1])
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        done.append(f"썼다 {name} ({kind})")
    rc, _ = systemctl(["daemon-reload"])
    if rc != 0:
        raise UnitError(f"systemctl --user daemon-reload 실패(rc={rc}) — 파일은 썼다: {[*before, *done]}")
    done.append("daemon-reload")
    return done


def install(rendered, unit_dir=UNIT_DIR, systemctl=None, retire=(), off=frozenset()):
    """`plan_install` 의 파일을 쓰고 `daemon-reload` 한 번, timer 를 켜고 띄운다. 한 일을 줄 목록으로 돌려준다.
    `.wants/` 링크가 unit_dir 밖(옛 저장소 자리)을 가리키는 timer 는 `reenable` 로 링크를 새 설치본으로
    다시 잇고, enabled 가 아닌 timer 는 `enable` 한다. 그다음 active 가 아닌 timer 는 `start` 한다 —
    `enable` 은 다음 부팅의 timers.target 에 걸 뿐이라, 새 설치는 재부팅 전까지 timer 가 하나도 안 돌았다
    (이슈 #1262). 켜져 있지만 손으로 멈춘 timer 도 띄운다. 이미 도는 timer 와 service 는 건드리지 않는다.
    start 직후 발사(2026-10-23 실측, systemd 259): `OnBootSec=` timer 는 부팅 뒤 그 시간이 이미 지났으면
    곧바로 한 번 돈다(watchdog·merge-worker — 둘 다 큐·상태를 훑는 주기 작업이라 한 번 더 돌아도 무해하다).
    `Persistent=true` 인 `OnCalendar=` timer 는 기록이 없는 새 설치에선 바로 돌지 않고 다음 시각을 기다린다.
    `retire`(`stale` 의 결과)는 쓰기 전에 `disable --now` 하고 지운다 — 플러그인을 끈 뒤 다시 돌린 설치가
    그 플러그인의 timer 를 남겨 두지 않게(이슈 #20187).
    `off`(화면에서 끈 유닛, 엔진 제외)에 든 timer 는 파일만 쓰고 enable·reenable·start 하지 않는다 —
    화면에서 끈 것이 다음 설치에 되살아나지 않게(이슈 #20223 판 2)."""
    systemctl = systemctl or _systemctl
    off = _off_set(off)
    done = []
    os.makedirs(unit_dir, exist_ok=True)
    for owner, name in retire:                   # `stale` 몫 — 멈추고 끄고 지운다, 아래 daemon-reload 가 잊게 한다
        rc, _ = systemctl(["disable", "--now", name])
        if rc != 0:
            raise UnitError(f"systemctl --user disable --now {name} 실패(rc={rc}) — 한 일: {done}")
        os.unlink(os.path.join(unit_dir, name))
        done.append(f"걷었다 {name} (꺼진 플러그인 {owner})")
    done += place(rendered, unit_dir, systemctl, done)
    for name in sorted(rendered):
        if not name.endswith(".timer") or _is_off(name, off):
            continue
        if _wants_outside(name, unit_dir):
            verb = "reenable"
        else:
            _rc, out = systemctl(["is-enabled", name])
            if (out or "").strip() == "enabled":
                continue
            verb = "enable"
        rc, _ = systemctl([verb, name])
        if rc != 0:
            raise UnitError(f"systemctl --user {verb} {name} 실패(rc={rc}) — 한 일: {done}")
        done.append(f"{verb} {name}")
    for name in sorted(rendered):
        if not name.endswith(".timer") or _is_off(name, off):
            continue
        _rc, out = systemctl(["is-active", name])
        if (out or "").strip() == "active":
            continue
        rc, _ = systemctl(["start", name])
        if rc != 0:
            raise UnitError(f"systemctl --user start {name} 실패(rc={rc}) — 한 일: {done}")
        done.append(f"start {name}")
    return done
