"""systemd 사용자 유닛 템플릿 렌더(이슈 #1053, 3단계 판 D, 결정 1049.7).

유닛은 소유자 디렉터리의 `systemd/<유닛 이름>.in` 템플릿이다 — 핵심은 관제소 디렉터리의 `systemd/`,
플러그인은 `config.enabled_plugin_dirs()` 가 고른 디렉터리의 `systemd/`. 등록부(`reg.*`) 자리는 없다:
`bin/units` 와 `bin/deploy-console` 은 콘솔 밖에서 돌고 플러그인의 `register` 를 실행하지 않아야 한다
(머지 저장소 선언 파일, 결정 947.18 과 같은 까닭). 켤 목록 규칙은 등록부와 같음이 재어진
`enabled_plugin_dirs` 하나를 쓴다 — 꺼진 플러그인의 유닛은 렌더되지도, 요구되지도 않는다.

자리표시자는 `@이름@` 꼴 일곱(`NAMES`)이다. 경로 값은 홈 아래면 systemd 지정자 `%h/<상대>` 로 적는다
(`home_form`). 모르는 `@대문자@` 는 렌더 거절이다 — 조용히 남기면 systemd 가 글자 그대로 경로로 읽는다.
인터프리터는 `@PYTHON@`(site `[console] python`, 기본 `/usr/bin/python3`)이다 — 부른 셸의 인터프리터가 아니라
사이트 값이 정하므로 렌더 결과는 흔들리지 않는다(이슈 #1165: 시스템 파이썬이 3.9 인 머신은 3.11 을 가리킨다).
`@PATH_ENV@` 는 한 줄 전체를 차지하는 자리다 — 파이썬이 기본이면 빈 값이라 그 줄이 통째로 빠지고(렌더가 옛 글자 그대로),
아니면 `Environment=PATH=` 줄이다. PATH 줄은 유저 매니저의 PATH 를 *대체*하므로(JDK·cargo·/usr/local 이 빠진다)
기본 파이썬인 개인 설치에는 싣지 않는다.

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

MARK = re.compile(r"@([A-Z][A-Z0-9_]*)@")
SOLE_MARK = re.compile(r"^@([A-Z][A-Z0-9_]*)@\n", re.M)
NAMES = ("WD_DIR", "DEPLOY_DIR", "TLS_CERT", "TLS_KEY", "CONSOLE_BIND", "PYTHON", "PATH_ENV")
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


def values(home=None):
    """{자리표시자 이름: 값}. `@WD_DIR@` 는 `config.WD_DIR` 가 아니라 `config.CLI_ROOT`(세션 CLI 의 부모)다 —
    워크트리에서 렌더해도 사용자 site 의 `[paths] cli_bin` 으로 메인 체크아웃 자리가 나와야 설치본과 같다.
    사이트 설정이 없는 설치에서는 둘이 같다. `@DEPLOY_DIR@` 는 배포 사본이 없는 설치(빈 값)면 `@WD_DIR@`
    와 같은 값이다 — 빈 글자로 채우면 `ExecStart=/console.py` 같은 유닛이 나온다."""
    return {
        "WD_DIR": home_form(config.CLI_ROOT, home),
        "DEPLOY_DIR": home_form(config.DEPLOY_DIR or config.CLI_ROOT, home),
        "TLS_CERT": home_form(config.TLS_CERT, home),
        "TLS_KEY": home_form(config.TLS_KEY, home),
        "CONSOLE_BIND": config.CONSOLE_BIND,
        "PYTHON": home_form(config.CONSOLE_PYTHON, home),
        "PATH_ENV": path_env(config.CONSOLE_PYTHON),
    }


def templates(env=None, plugins_dir=None):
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


def render(env=None, plugins_dir=None, home=None):
    """{유닛 이름: (소유자, 렌더한 글)} — 이름 순."""
    vals = values(home)
    out = {}
    for owner, name, path in templates(env, plugins_dir):
        out[name] = (owner, render_text(_read(path), vals, where=path))
    return dict(sorted(out.items()))


def _systemctl(args):
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


def check(rendered, unit_dir=UNIT_DIR, systemctl=None):
    """실패 줄 목록(빈 목록이면 통과) — 설치본이 없다 / 렌더 결과와 다르다 / 심링크다 / timer 가 enabled
    가 아니다. 읽기만 한다(`systemctl is-enabled`). 심링크는 내용이 같아도 실패다 — 가리키는 저장소 파일이
    옮겨지거나 바뀌는 순간 설치본이 끊기거나 몰래 바뀐다(판 D 전의 calsync 둘이 그랬다)."""
    systemctl = systemctl or _systemctl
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
        if name.endswith(".timer"):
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


def install(rendered, unit_dir=UNIT_DIR, systemctl=None):
    """`plan_install` 의 파일을 쓰고 `daemon-reload` 한 번, timer 를 켜고 띄운다. 한 일을 줄 목록으로 돌려준다.
    `.wants/` 링크가 unit_dir 밖(옛 저장소 자리)을 가리키는 timer 는 `reenable` 로 링크를 새 설치본으로
    다시 잇고, enabled 가 아닌 timer 는 `enable` 한다. 그다음 active 가 아닌 timer 는 `start` 한다 —
    `enable` 은 다음 부팅의 timers.target 에 걸 뿐이라, 새 설치는 재부팅 전까지 timer 가 하나도 안 돌았다
    (이슈 #1262). 켜져 있지만 손으로 멈춘 timer 도 띄운다. 이미 도는 timer 와 service 는 건드리지 않는다.
    start 직후 발사(2026-10-23 실측, systemd 259): `OnBootSec=` timer 는 부팅 뒤 그 시간이 이미 지났으면
    곧바로 한 번 돈다(watchdog·merge-worker — 둘 다 큐·상태를 훑는 주기 작업이라 한 번 더 돌아도 무해하다).
    `Persistent=true` 인 `OnCalendar=` timer 는 기록이 없는 새 설치에선 바로 돌지 않고 다음 시각을 기다린다."""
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
        raise UnitError(f"systemctl --user daemon-reload 실패(rc={rc}) — 파일은 썼다: {done}")
    done.append("daemon-reload")
    for name in sorted(rendered):
        if not name.endswith(".timer"):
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
        if not name.endswith(".timer"):
            continue
        _rc, out = systemctl(["is-active", name])
        if (out or "").strip() == "active":
            continue
        rc, _ = systemctl(["start", name])
        if rc != 0:
            raise UnitError(f"systemctl --user start {name} 실패(rc={rc}) — 한 일: {done}")
        done.append(f"start {name}")
    return done
