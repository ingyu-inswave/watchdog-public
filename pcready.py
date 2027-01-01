"""작업자의 갖출 것(이슈 #20676 판 7, 설계서 5.4절) — 관제소가 PC 마다 묻고 `run/pc-ready/<PC>.json` 에 적는다. 저절로 고르기와 「PC」 카드가 그것을 읽는다.

    앞 단   다리 없이 아는 것        `pcs.check_items`(ssh 로 부른 `pcagent` 의 `stat`·`probe`)
    뒤 단   다리와 코드가 놓인 뒤    창구의 `ready` 가 부르는 `here()` 와 두 PC 의 견주기(`judge`)

- **모르는 것은 갖춘 것이 아니다.** 못 물었거나 시한을 넘긴 항목은 `unknown` 이고 그 PC 는 `ok` 가 아니다. 파일이 없거나 묵었거나 못 읽어도 그렇다.
- **저장소마다의 것은 그 저장소만 막는다**(`repos`). 폴더 신뢰, 기준 브랜치, 비밀값을 가리는 훅, 개발 환경 확인이다. 폴더가 있고 없음은 때마다 거울(`mirror.places`)에
  묻는다 — 방금 놓은 저장소를 하루 기다리지 않는다.
- **전원과 사내망은 안 적는다.** 그때그때 달라 `pcs.reasons` 가 본다.
- **개발 환경 확인은 `.watchdog/dev-check` 다.** 그 PC 의 기준 브랜치에 커밋된 내용만, 실행 파일일 때만 돌린다. 관제소가 보내는 것은 등록 키뿐이다. 도는 데는
  떨어진 프로세스(`pcready.py dev-check <키>`)가 `DEV_SEC` 까지 돌리고, 창구의 답은 마지막 결과와 「도는 중」만 말한다. 자리는 그 저장소의 폴더다.
- **로그인은 해시 앞자리로 견준다**(`login`). 토큰과 신원 번호는 답에도 파일에도 안 싣고, 해시도 파일에 안 남긴다. 작업자끼리 견줄 마지막 답은 PC 마다
  다른 소금으로 한 번 더 간 값만 `<PC>.login` 에 따로 둔다(`_kept`) — 점검이 콘솔과 `bin/pc` 두 프로세스에서 돌아 메모리로는 모자라다.
- `here()` 는 작업자에서 돈다. 저장소의 표는 작은 읽기 사본에서 읽고 DB 를 안 연다.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import pwd
import re
import secrets
import shlex
import shutil
import signal
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse

import config
import owner
import wdhome

DAY = 86400
STALE_SEC = DAY + 2 * 3600      # 하루 한 번은 다시 본다. 이보다 묵은 답은 모르는 것이다
AHEAD_SEC = 60
ASK_SEC = 30                    # 창구에 물어 기다리는 시간. `HERE_SEC` 보다 길다
HERE_SEC = 20                   # 작업자가 한 번 보는 데 쓰는 시간. 넘기면 남은 항목은 모른다
ONE_SEC = 5
CLOCK_MAX_SEC = 2.0
LOGIN_SAME_MS = DAY * 1000      # 로그인 마감은 갱신해도 초 단위로만 흔들리고, 다시 로그인하면 한 달쯤 옮겨진다
DEV_PATH = ".watchdog/dev-check"
DEV_SEC = 300
DEV_GOOD_SEC, DEV_BAD_SEC = DAY, 1500       # 같은 내용의 확인을 다시 돌리기까지 — 통과한 것, 진 것(`pccheck.FRESH_S` 보다 짧다)
DEV_LOG = 64 << 10
_PC = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")            # `pcs.NAME_RE` 의 꼴
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,31}")
NOT_FRONT = ("power", "net")
NEUTRAL = "중립 작업 폴더의"
NEUTRAL_SEC = 120               # 중립 작업 폴더의 신뢰를 기다리는 PC 를 다시 보는 간격


# ── 두 PC 가 함께 쓰는 읽기 ─────────────────────────────────────────────────

def _run(argv, cwd=None, sec=ONE_SEC, mute=False):
    """→ `(종료 코드, 표준 출력)`. 시한을 넘겼거나 못 띄웠으면 None. 표준 오류는 버리고 `mute` 면 표준 출력도 안 받는다(빈 글)."""
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LC_ALL": "C.UTF-8", "GIT_TERMINAL_PROMPT": "0"}
    if sec <= 0:
        return None
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL if mute else subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                             errors="replace", start_new_session=True)
    except OSError:
        return None
    try:
        out = p.communicate(timeout=sec)[0]
        return p.returncode, out or ""
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.communicate(timeout=ONE_SEC)
        return None


def _short(text):
    return hashlib.sha256(str(text).encode("utf-8", "surrogatepass")).hexdigest()[:16] if text else ""


def _claude_home():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def login():
    """이 PC 의 지금 Claude 로그인 → `{"state": ok|none|unread, "who", "deadline", "chain"}`. `who` 와 `chain` 은 계정 번호와 refresh 토큰의 해시 앞자리이고
    `deadline` 은 로그인 마감(ms, 모르면 0)이다."""
    out = {"state": "none", "who": "", "deadline": 0, "chain": ""}
    top = _claude_home()
    try:
        with open(wdhome.own_in_test(os.path.join(top, ".credentials.json")), encoding="utf-8") as f:
            oauth = json.load(f).get("claudeAiOauth") or {}
        if not (oauth.get("accessToken") and oauth.get("refreshToken")):
            return out                                  # 로그아웃하면 칸만 남는다
        deadline = oauth.get("refreshTokenExpiresAt")
        out |= {"state": "ok", "chain": _short(oauth["refreshToken"]), "deadline": int(deadline) if type(deadline) in (int, float) else 0}
    except FileNotFoundError:
        return out
    except (OSError, ValueError, AttributeError):       # 예외의 글에는 파일의 내용이 섞일 수 있어 안 옮긴다
        return {**out, "state": "unread"}
    state = os.path.join(top, ".claude.json") if os.environ.get("CLAUDE_CONFIG_DIR") else os.path.expanduser("~/.claude.json")
    with contextlib.suppress(OSError, ValueError, AttributeError), open(wdhome.own_in_test(state), encoding="utf-8") as f:
        out["who"] = _short((json.load(f).get("oauthAccount") or {}).get("accountUuid"))
    return out


def _reads_files():
    """세션이 관제소가 준 첨부(`files/**`)를 묻지 않고 읽게 허용돼 있나. 설정을 못 읽었으면 None."""
    want, lost = os.path.join(wdhome.path("files"), "x"), False
    for name in ("settings.json", "settings.local.json"):
        try:
            with open(wdhome.own_in_test(os.path.join(_claude_home(), name)), encoding="utf-8") as f:
                rules = (json.load(f).get("permissions") or {}).get("allow") or []
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            lost = True
            continue
        for rule in rules if isinstance(rules, list) else []:
            if rule == "Read":
                return True
            if isinstance(rule, str) and rule.startswith("Read(") and rule.endswith("/**)"):
                top = rule[5:-3]
                top = top[1:] if top.startswith("//") else os.path.expanduser(top) if top.startswith("~/") else ""
                if top and want.startswith(top):
                    return True
    return None if lost else False


def _git_name(top, sec=ONE_SEC):
    """그 저장소에서 커밋할 때의 `[이름, 메일]`, 못 물었으면 None. 저장소마다의 설정에만 적은 PC 가 있어 저장소에서 묻는다."""
    got = [_run(["git", "config", "--get", k], cwd=top, sec=sec) for k in ("user.name", "user.email")]
    return None if None in got else [out.strip() for _rc, out in got]


def _hooks(top, sec=ONE_SEC):
    """그 저장소의 `core.hooksPath` → `(값, 그 폴더가 있나)`, 못 물었으면 None. 저장소 안의 절대 경로는 안에서의 자리로 바꾼다."""
    got = _run(["git", "config", "--get", "core.hooksPath"], cwd=top, sec=sec)
    if got is None or got[0] not in (0, 1):
        return None
    value = os.path.expanduser(got[1].strip())
    full = os.path.join(top, value)
    if value and os.path.realpath(full).startswith(os.path.realpath(top) + "/"):
        value = os.path.relpath(os.path.realpath(full), os.path.realpath(top))
    elif value:
        value = os.path.normpath(value)
    return value, bool(value) and os.path.isdir(full)


def _registered():
    """`{키: (등록 표의 글자 그대로의 자리, 기준 브랜치)}` — 켜진 것만. 못 읽었으면 None."""
    rows = config._registry_rows()
    return None if rows is None else {r["key"]: (here["local_path"], r.get("base") or "main") for r, here in rows
                                      if r["enabled"] and here and here["local_path"] and _REPO.fullmatch(r["key"])}


# ── 작업자에서 도는 쪽(창구의 `ready`) ──────────────────────────────────────

def here(fresh=False):
    """이 PC 의 갖출 것을 본다 → 칸마다의 값. None 은 모른다. `fresh` 면 개발 환경 확인을 다시 돌린다."""
    import farjobs
    import repos
    until = time.monotonic() + HERE_SEC

    def sec():
        return min(ONE_SEC, until - time.monotonic())
    out = {"user": pwd.getpwuid(os.getuid()).pw_name, "home": os.path.expanduser("~"), "files": wdhome.path("files"), "login": login(), "reads": _reads_files()}
    listed = []
    with contextlib.suppress(FileNotFoundError):
        listed = [n[:-7] for n in os.listdir(wdhome.path("run", "far-jobs")) if n.endswith(".listed")]
    out["listed"] = sum(not farjobs.first(k) for k in listed)
    rows, trust, out["repos"] = _registered(), repos.trusts(None), None
    out["neutral"] = {"path": config.NEUTRAL_DIR, "trust": None if trust is None else repos.trusted_by(trust, config.NEUTRAL_DIR)}
    if rows:                                            # 빈 표도 아직 안 온 사본이다
        out["repos"] = {}
        for key, (path, base) in rows.items():
            top = os.path.expanduser(path)
            if os.path.exists(os.path.join(top, ".git")):
                hooks = _hooks(top, sec())
                out["repos"][key] = {"path": path, "trust": None if trust is None else repos.trusted_by(trust, path), "hooks": hooks and list(hooks),
                                     "git": _git_name(top, sec()), "dev": _dev(key, top, base, fresh, sec)}
    for cell, argv in (("docker", ("docker", "ps", "-q")), ("gh", ("gh", "auth", "token", "--hostname", "github.com"))):      # 뒤의 것은 토큰을 찍는다
        if (has := shutil.which(cell)) and cell == "gh" and not _gh_known():
            out[cell] = "no"
            continue
        got = _run(argv, sec=sec(), mute=True) if has else None
        out[cell] = "none" if not has else None if got is None else "no" if got[0] else "yes"
    out["ca"], out["owner"] = _ca(sec()), list(owner.state())
    return out


def _gh_known():
    """`gh` 가 github.com 에 로그인한 적이 있나. 토큰을 키링에 두는 로그인도 `hosts.yml` 에 호스트는 적는다.

    없는데 물으면 `gh` 가 잠긴 키링을 풀려 들고, 창을 못 띄우는 PC 의 gnome-keyring-daemon 은 그때마다 파일 기술자를 하나씩 흘린다. 1,024개가 차면
    「Too many open files」를 쉬지 않고 찍어 저널을 밀어낸다(이슈 #20884). 못 읽으면 `gh` 에 묻는다."""
    if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"):
        return True
    top = os.environ.get("GH_CONFIG_DIR") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "gh")
    try:
        with open(os.path.join(top, "hosts.yml"), encoding="utf-8", errors="replace") as f:
            return any(line.strip().strip("'\"").startswith("github.com") for line in f)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _ca(sec):
    """이 PC 의 프로그램이 관제소의 인증서를 믿나 — `ok`·`untrusted`, 안 닿거나 https 가 아니면 빈 글."""
    at = urllib.parse.urlsplit(config.OPS_SVC_BASE)
    if at.scheme != "https" or not at.hostname or sec <= 0:
        return ""
    try:
        with socket.create_connection((at.hostname, at.port or 443), timeout=min(sec, 3)) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=at.hostname):
                return "ok"
    except ssl.SSLCertVerificationError:
        return "untrusted"
    except (OSError, ValueError):
        return ""


def _dev_at(key, ext):
    return wdhome.path("run", "dev-check", f"{key}.{ext}")


def _dev_blob(top, base, sec):
    """기준 브랜치의 확인 파일 → `(까닭, 내용의 번호)`. 까닭은 빈 글(돌릴 것)·none(없다)·mode(실행 파일이 아니다)·base(기준 브랜치가 없다)·unknown 이다."""
    ref = "refs/heads/" + base
    got = _run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"], cwd=top, sec=sec)
    if got is None or got[0] not in (0, 1):
        return "unknown", ""
    if got[0]:
        return "base", ""
    got = _run(["git", "ls-tree", ref, "--", DEV_PATH], cwd=top, sec=sec)
    if got is None or got[0]:
        return "unknown", ""
    if not got[1].strip():
        return "none", ""
    mode, kind, sha = got[1].split("\t")[0].split()
    return ("" if (mode, kind) == ("100755", "blob") else "mode"), sha


def _dev_said(key):
    """마지막 결과, 없거나 깨졌으면 빈 사전."""
    try:
        with open(_dev_at(key, "json"), encoding="utf-8") as f:
            row = json.load(f)
        return row if type(row["rc"]) is int and type(row["at"]) in (int, float) and isinstance(row["blob"], str) else {}
    except (OSError, ValueError, LookupError, TypeError):
        return {}


def _dev_lock(key):
    """돌리는 동안 쥐는 잠금, 남이 쥐었으면 None."""
    os.makedirs(wdhome.own_in_test(wdhome.path("run", "dev-check")), mode=0o700, exist_ok=True)
    f = open(_dev_at(key, "lock"), "a", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


def _dev(key, top, base, fresh, sec):
    """개발 환경 확인의 지금 → `{"state": none|mode|base|unknown|ok|bad, "run": 도는 중인가, "rc", "late", "log"}`. 돌릴 때가 됐으면 떨어진 프로세스로 띄운다.
    같은 내용의 앞 결과가 있으면 다시 도는 동안에도 그것이 답이다."""
    why, blob = _dev_blob(top, base, sec())
    if why:
        return {"state": why, "run": False}
    lock = _dev_lock(key)
    said, now, run = _dev_said(key), time.time(), not lock
    same = said.get("blob") == blob
    if lock:
        with lock:                                      # 쥔 채로 넘긴다. 놓고 띄우면 자식이 쥐기 전에 물은 쪽이 「안 돈다」와 앞의 결과를 새 답으로 받는다(이슈 #20900)
            if fresh or not same or not 0 <= now - said["at"] < (DEV_BAD_SEC if said["rc"] else DEV_GOOD_SEC):
                p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "dev-check", key, str(lock.fileno())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(lock.fileno(),))
                threading.Thread(target=p.wait, daemon=True).start()
                run = True
    out = {"state": "unknown", "run": run}
    if same:
        out |= {"state": "bad" if said["rc"] else "ok", "rc": said["rc"], "late": said.get("late") is True, "log": wdhome.shown("run", "dev-check", f"{key}.log")}
    return out


def dev_check(key, lock):
    """확인 하나를 끝까지 돌리고 결과를 적는다 — 떨어진 프로세스의 몸통이다. `lock` 은 띄운 쪽이 쥔 채 넘긴 잠금의 기술자 번호이고, 이 프로세스가 끝나면 풀린다."""
    row = (_registered() or {}).get(key)
    if not row:
        return 1
    top, base = os.path.expanduser(row[0]), row[1]
    with os.fdopen(lock, "a"), tempfile.TemporaryDirectory(prefix=".run-", dir=wdhome.path("run", "dev-check")) as folder:
        why, blob = _dev_blob(top, base, ONE_SEC)
        if why:
            return 0
        script = os.path.join(folder, "dev-check")
        with open(script, "wb") as f:
            subprocess.run(["git", "cat-file", "blob", blob], cwd=top, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.DEVNULL, timeout=30, check=True)
        os.chmod(script, 0o700)
        rc, late, tail = _dev_go(script, top)
        _write(_dev_at(key, "log"), tail)
        _write(_dev_at(key, "json"), json.dumps({"blob": blob, "at": time.time(), "rc": rc, "late": late}).encode())
    return 0


def _dev_go(script, top):
    """→ `(종료 코드, 시한을 넘겼나, 마지막에 찍은 것)`. 끝나면 남은 자손까지 끝낸다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.Popen([script], cwd=top, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        return 126, False, f"못 띄웠다: {e.strerror}\n".encode()
    got, late = bytearray(), False

    def drain():
        with contextlib.suppress(OSError, ValueError):
            while data := p.stdout.read1(1 << 16):
                got.extend(data)
                del got[:-DEV_LOG]
    t = threading.Thread(target=drain, daemon=True)
    t.start()
    try:
        p.wait(DEV_SEC)
    except subprocess.TimeoutExpired:
        late = True
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGKILL)
    rc = p.wait()
    t.join(2)
    return (124 if late else rc), late, bytes(got)


def _write(path, data):
    """읽는 쪽이 반쯤 쓴 파일을 안 보게 바꿔 끼운다."""
    os.makedirs(os.path.dirname(wdhome.own_in_test(path)), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


# ── 관제소: 묻고 견준다 ─────────────────────────────────────────────────────

def _sh(path):
    """셸에 칠 자리 — `~/` 는 따옴표 밖에 둔다."""
    return "~/" + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)


def _at_hub():
    """견줄 관제소 PC 의 값. 등록 표를 못 읽었으면 `rules` 가 None 이다."""
    rows, claude = _registered(), os.path.realpath(_claude_home())
    return {"own": owner.mine(), "user": pwd.getpwuid(os.getuid()).pw_name, "home": os.path.expanduser("~"), "login": login(), "reads": _reads_files(), "repos": rows or {},
            "rules": None if rows is None else next((k for k, (p, _b) in rows.items() if os.path.realpath(os.path.expanduser(p)) == claude), "")}


def _clock(name):
    """→ `(어긋난 초의 가장 작은 값, 가장 큰 값)`, 못 물었으면 None. 작업자가 답한 때는 묻기와 받기 사이 어디다 — 가장 빨리 온 답으로 센다."""
    import farside
    best = None
    for _ in range(3):
        try:
            t0, m0 = time.time(), time.monotonic()
            row, _body = farside.ask(name, "ping", {}, timeout=ONE_SEC)
            took = time.monotonic() - m0
        except farside.Trouble:
            break
        if type(row.get("now")) not in (int, float):
            return None
        if best is None or took < best[1] - best[0]:
            best = row["now"] - t0 - took, row["now"] - t0
    return best


def _link(name):
    """다리가 적어 둔 상태, 없거나 못 읽으면 빈 사전."""
    try:
        with open(wdhome.path("run", f"link-{name}.json"), encoding="utf-8") as f:
            row = json.load(f)
        return row if isinstance(row, dict) else {}
    except (OSError, ValueError):
        return {}


def _stamp(name):
    """다시 볼 까닭이 되는 다리의 지금 — 몇 번째 이음인가, 놓인 코드, 부탁을 받나."""
    row = _link(name)
    code, errand = (row.get(k) if isinstance(row.get(k), dict) else {} for k in ("code", "errand"))
    return [row.get("state"), row.get("gen"), code.get("at"), errand.get("up")]


def _code_item(link):
    """관제소의 코드와 세션 쪽 플러그인 — 다리가 이것을 맞춘 뒤에만 부탁을 받는다."""
    import pcs
    code, errand = (link.get(k) if isinstance(link.get(k), dict) else {} for k in ("code", "errand"))
    if errand.get("up") is True:
        return pcs.item("code", "ok", "관제소의 코드와 세션 쪽 플러그인")
    why = str(errand.get("why") or code.get("why") or "다리가 아직 말하지 않았다")[:300]
    return pcs.item("code", "unknown" if code.get("now") or not (errand.get("why") or code.get("why")) else "block", f"관제소의 코드나 세션 쪽 플러그인이 안 맞는다 — {why}",
                    fix="그 까닭을 고치면 다리가 저절로 다시 맞춘다. 지금 어떤지는 bin/pc-link status 가 말한다")


def _salted(salt, text):
    return _short(f"{salt}:{text}") if text else ""


def _alike(far, other):
    """두 로그인 → same(같은 토큰)·near(마감이 하루 안으로 같다)·blank(마감을 몰라 못 가린다)·빈 글(따로 한 로그인). `other` 에 `salt` 가 있으면 `_kept` 의 것이다."""
    chain, who = (_salted(other["salt"], far.get(k)) if "salt" in other else far.get(k) for k in ("chain", "who"))
    if chain and chain == other["chain"]:
        return "same"
    if who and other["who"] and who != other["who"]:
        return ""
    a, b = far.get("deadline") or 0, other["deadline"]
    return "blank" if not (a and b) else "near" if abs(a - b) < LOGIN_SAME_MS else ""


def _login_items(name, far, hub, now, peers=()):
    """그 PC 의 로그인, 그리고 관제소 PC 의 것과 다른 작업자들의 마지막 것(`peers`, `_kept` 의 답. 못 읽었으면 None)과의 견주기."""
    from pcs import item
    again = {"cmd": "claude auth login", "on": name}
    if not isinstance(far, dict) or far.get("state") not in ("ok", "none"):
        return [item("login", "unknown", "Claude 로그인을 못 읽었다 — 모른다", fix=f"{name} 의 ~/.claude/.credentials.json 이 읽히는지 본다")]
    if far["state"] == "none":
        return [item("login", "block", "Claude 로그인이 없다", **again)]
    if far.get("deadline") and far["deadline"] <= now * 1000:
        return [item("login", "block", "Claude 로그인의 마감이 지났다", **again)]
    out = [item("login", "ok", "Claude 로그인")]
    found = {}
    for label, other in [*([("관제소 PC", hub)] if hub["state"] == "ok" else []), *(peers or ())]:
        found.setdefault(_alike(far, other), []).append(label)
    whose = {k: ", ".join(v) for k, v in found.items()}
    if "same" in whose:
        out.append(item("login-copy", "block", f"복사한 로그인이다 — {whose['same']} 의 것과 같은 토큰이라 한쪽이 갱신하면 다른 쪽이 끊긴다. 이 PC 에서 따로 로그인한다", **again))
    elif hub["state"] == "unread" or peers is None:
        out.append(item("login-copy", "unknown", f"{'다른 작업자' if peers is None else '관제소 PC'} 의 로그인을 못 읽어 복사한 것인지 모른다"))
    elif "near" in whose:
        out.append(item("login-copy", "notice", f"{whose['near']} 의 로그인과 마감이 하루 안으로 같다 — 같은 날 따로 로그인했으면 그대로 두고, 복사했으면 다시 로그인한다", **again))
    elif "blank" in whose:
        out.append(item("login-copy", "notice", f"로그인 마감이 안 적혀 있어 {whose['blank']} 의 것을 복사했는지 못 가린다 — 복사했으면 다시 로그인한다", **again))
    return out


def _git_item(name, there, mine):
    """커밋할 이름과 메일 — 전역 설정 한 줄로 모든 저장소가 풀리게 하나로 묻는다."""
    from pcs import item
    bare = [k for k, got in sorted(there.items()) if got.get("git") is not None and not all(got["git"])]
    if not bare:
        lost = [k for k, got in sorted(there.items()) if got.get("git") is None]
        return item("git-name", "unknown", f"{', '.join(lost)} 의 커밋 이름과 메일을 못 읽었다 — 모른다") if lost else item("git-name", "ok", "커밋 이름과 메일")
    whose = {k: tuple((mine.get(k) or {}).get("git") or ()) for k in bare}
    text, who = f"{', '.join(bare)} 에 커밋 이름이나 메일이 없어 커밋이 안 된다", whose[bare[0]]
    if not (who and all(who)):                          # 자리만 채운 명령은 그대로 쳐도 성공해 그 글이 커밋 이름이 된다
        return item("git-name", "block", text, fix=f"{name} 에서 git config --global 로 user.name 과 user.email 에 커밋할 이름과 메일을 적는다")
    git = "git config --global" if len(set(whose.values())) == 1 else f"git -C {_sh(there[bare[0]]['path'])} config"
    return item("git-name", "block", text, on=name,
                cmd=" && ".join(f"{git} user.{k} {shlex.quote(v)}" for k, v in zip(("name", "email"), who)))


def _repo_items(name, key, got, hub_hooks, rules):
    """저장소 하나 → `(그 저장소만 막는 항목들, PC 를 막는 항목들)`. `hub_hooks` 는 관제소 PC 의 `_hooks` — 그 저장소가 거기 없으면 `("", False)`, None 은 모른다."""
    from pcs import HUB, item
    out, whole, at = [], [], _sh(got["path"])
    if got.get("trust") is None:
        out.append(item("trust", "unknown", f"{key} 의 폴더 신뢰를 못 읽었다 — 모른다"))
    elif not got["trust"]:
        out.append(item("trust", "block", f"{key} 의 폴더를 Claude 가 아직 신뢰하지 않는다", fix="뜬 화면에서 신뢰를 고르고 나온다", cmd=f"cd {at} && claude", on=name))
    want, real = hub_hooks or ("", False)
    hooks = got.get("hooks")
    put = whole if key == rules else out                # 규칙 저장소는 어느 세션이나 커밋한다
    if hub_hooks is None:
        put.append(item("hooks", "unknown", f"관제소 PC 의 {key} 에 커밋 훅이 걸렸는지 못 읽어 견주지 못한다 — 모른다"))
    elif want and real:
        if hooks is None:
            put.append(item("hooks", "unknown", f"{key} 의 커밋 훅이 걸렸는지 못 읽었다 — 모른다"))
        elif hooks[0] == want and not hooks[1]:
            put.append(item("hooks", "block", f"{key} 에 커밋 훅의 폴더({want})가 없어 비밀값이 가려지지 않은 채 커밋된다", fix="관제소 PC 의 그 폴더가 기준 브랜치에 커밋돼 있으면 받고, 아니면 옮겨 둔다"))
        elif not (hooks[0] and hooks[1]):
            put.append(item("hooks", "block", f"{key} 에 커밋 훅이 안 걸려 비밀값이 가려지지 않은 채 커밋된다",
                            cmd=f"git -C {at} config core.hooksPath {_sh(want)}", on=name))
        elif hooks[0] != want:                          # 다른 훅이면 비밀값을 가리는지 모른다
            put.append(item("hooks", "block", f"{key} 의 커밋 훅이 관제소 PC 의 것과 다르다 — {hooks[0]}, 관제소 PC 는 {want}",
                            cmd=f"git -C {at} config core.hooksPath {_sh(want)}", on=name))
    dev = got.get("dev") if isinstance(got.get("dev"), dict) else {}
    state, title = dev.get("state"), f"{key} 의 개발 환경 확인({DEV_PATH})"
    if state == "base":
        out.append(item("base", "block", f"{key} 의 기준 브랜치가 아직 안 왔다", cmd=f"{shlex.quote(config.CLI_BIN)}/pc repo {key} {name}", on=HUB))
    elif state == "mode":
        out.append(item("dev-check", "block", f"{title}이 실행 파일로 커밋돼 있지 않다", fix="저장소에서 git update-index --chmod=+x 로 고쳐 커밋한다"))
    elif state == "bad":
        how = f"{DEV_SEC}초 안에 안 끝났다" if dev.get("late") else f"졌다(종료 코드 {dev.get('rc')})"
        out.append(item("dev-check", "block", f"{title}이 {how}", cmd=f"cat {_sh(str(dev.get('log') or ''))}", on=name))
    elif state == "ok":
        out.append(item("dev-check", "ok", title))
    elif state != "none":
        out.append(item("dev-check", "unknown", f"{title}이 " + ("도는 중이다" if dev.get("run") else "됐는지 모른다"), fix="끝나면 저절로 다시 본다" if dev.get("run") else ""))
    return out, whole


def _owner_items(ssh, said, own, name):
    """이어진 PC 가 누구의 작업자로 적혀 있나(`owner.state` 의 넷). 이어진 사이에 바뀐 것이면 다리도 곧 듣고 끊는다(`pclink.Link.called`). 이 관제소의
    것이면 빈 목록이다 — 앞 단의 `owner` 가 말했다."""
    from pcs import HUB, item, other_item, own_cmd
    here, gen, whose, error = said
    if (here, error) != (False, ""):
        return [item("owner-name", "unknown", f"이 PC 가 누구의 작업자로 적혀 있는지 모른다{f' — {error}' if error else ''}")]
    if whose != own[1]:
        return [other_item("owner-name", ssh, config.WD_DIR, own, whose, gen, name)]
    if gen > own[0]:                        # 작은 것은 괜찮다 — 관제소를 옮기면 번호가 오르고, 이어진 작업자는 새 번호를 `run/link-gen` 에 받아 적었다
        return [item("owner-name", "block", f"이 PC 에 적힌 이 관제소의 번호가 더 새것이다({gen}, 여기는 {own[0]})", fix="관제소가 둘인지 본다 — 새 관제소가 따로 서 있으면 이 PC 는 거기 작업자다")]
    return []


def judge(name, far, hub, *, clock, link, mine, now, peers=(), ssh=""):
    """작업자의 답 `far`(`here`)와 관제소 PC 의 값 `hub` → `(뒤 단의 항목들, {키: {"path", "trust", "run", "items"}})`. 순수하다. `mine` 은 관제소 PC 의
    `{키: {"hooks": _hooks 의 답, "git": _git_name 의 답}}` 이고 `peers` 는 `_kept` 의 답, `ssh` 는 그 PC 의 ssh 대상이다."""
    from pcs import HUB, item
    out = _owner_items(ssh or name, far["owner"], hub["own"], name)
    if (far.get("user"), far.get("home")) == (hub["user"], hub["home"]):
        out.append(item("home", "ok", f"사용자와 홈이 관제소 PC 와 같다({hub['home']})"))
    else:
        out.append(item("home", "block", f"사용자나 홈이 관제소 PC 와 다르다 — {far.get('user')} {far.get('home')}, 관제소 PC 는 {hub['user']} {hub['home']}",
                        fix="그 PC 에 관제소 PC 와 같은 이름의 사용자를 두고 그 사용자의 ssh 대상으로 다시 등록한다"))
    if clock is None or clock[0] < -CLOCK_MAX_SEC <= clock[1] or clock[0] <= CLOCK_MAX_SEC < clock[1]:
        out.append(item("clock", "unknown", "두 PC 의 시계가 맞는지 모른다" + ("" if clock is None else " — 답이 늦게 와 못 잰다")))
    elif clock[0] > CLOCK_MAX_SEC or clock[1] < -CLOCK_MAX_SEC:
        off = sum(clock) / 2
        out.append(item("clock", "block", f"시계가 관제소 PC 보다 {abs(off):.0f}초 {'빠르다' if off > 0 else '늦다'}", fix="관제소 PC 의 시계가 틀렸으면 거기서 친다",
                        cmd="sudo timedatectl set-ntp true", on=name))
    else:
        out.append(item("clock", "ok", "시계"))
    out.append(_code_item(link))
    repos, there = {}, far.get("repos")
    if there is None:
        out.append(item("repos", "unknown", "이 PC 에 놓인 저장소를 못 읽었다 — 모른다"))
    elif not there:
        out.append(item("repos", "block", "놓인 저장소가 하나도 없다", fix=f"저장소 화면에서 저장소를 골라 {name} 에 놓는다"
                        + (f". 등록한 저장소는 {', '.join(sorted(hub['repos']))}" if hub["repos"] else "")))
    else:
        out.append(item("repos", "ok", f"저장소 {len(there)}개 — {', '.join(sorted(there))}"))
    if hub["rules"] is None:
        out.append(item("rules", "unknown", "관제소 PC 의 저장소 등록 표를 못 읽어 규칙과 훅을 견주지 못한다 — 모른다"))
    elif there is not None and hub["rules"]:
        if hub["rules"] in there:
            out.append(item("rules", "ok", "규칙과 스킬, 기억(~/.claude)"))
        else:
            out.append(item("rules", "block", "규칙과 스킬, 기억(~/.claude)이 없다", fix="그 PC 의 ~/.claude 에 무엇이 있으면 먼저 옮긴다",
                            cmd=f"{shlex.quote(config.CLI_BIN)}/pc repo {hub['rules']} {name}", on=HUB))
    there = {k: got for k, got in (there or {}).items() if _REPO.fullmatch(k) and isinstance(got["path"], str)}
    for key, got in sorted(there.items()):
        own, whole = _repo_items(name, key, got, mine[key]["hooks"] if key in mine else ("", False), hub["rules"])
        out += whole
        repos[key] = {"path": got["path"], "trust": got.get("trust"), "run": bool((got.get("dev") or {}).get("run")), "items": own}
    if there:
        out.append(_git_item(name, there, mine))
    if hub.get("only") and (said := _neutral_said(far.get("neutral"))) is not True:     # 저장소 없는 일만 막는다(`takes`)
        at = _sh(config.NEUTRAL_DIR)
        out.append(item("neutral", "notice", f"{NEUTRAL} 신뢰를 못 읽었다 — 모른다") if said is None else
                   item("neutral", "notice", "중립 작업 폴더를 Claude 가 아직 신뢰하지 않아 저장소 없는 이슈와 대화, 배치가 여기서 안 뜬다", fix="뜬 화면에서 신뢰를 고르고 나온다",
                        cmd=f"mkdir -p {at} && cd {at} && claude", on=name))
    if far.get("reads") is None:
        out.append(item("reads", "unknown", "Claude 설정의 읽기 허용을 못 읽었다 — 모른다"))
    elif far["reads"]:
        out.append(item("reads", "ok", "첨부 폴더 읽기 허용"))
    else:
        out.append(item("reads", "notice" if hub["reads"] is False else "block", "세션이 첨부를 읽을 때마다 허락을 묻고 멈춘다",
                        fix=f'그 PC 의 ~/.claude/settings.json 의 permissions.allow 에 "Read(/{far.get("files")}/**)" 를 더한다'))
    out += _login_items(name, far.get("login"), hub["login"], now, peers)
    if far.get("gh") != "yes":
        out.append(item("gh", "notice", {"none": "gh 가 없다", "no": "gh 로그인이 없다"}.get(far.get("gh"), "gh 로그인을 못 물었다") + " — GitHub 로 올리지 못하면 저장소의 집이 못 된다",
                        **({"cmd": "gh auth login", "on": name} if far.get("gh") == "no" else {})))
    if far.get("ca") == "untrusted":
        out.append(item("ca", "notice", "이 PC 가 관제소의 인증서를 안 믿는다 — 세션이 관제소 화면을 브라우저나 curl 로 바로 열지 못한다",
                        fix="관제소의 인증서를 서명한 루트 인증서를 그 PC 의 시스템 저장소에 넣는다(Debian·Ubuntu 는 /usr/local/share/ca-certificates 에 두고 update-ca-certificates)"))
    if far.get("docker") not in ("yes", "none"):
        out.append(item("docker", "notice", "docker 가 답하지 않는다 — 꺼졌거나 이 사용자가 못 쓴다. 임시 폴더 정리가 멈춘다", cmd="sudo systemctl start docker", on=name))
    if not far.get("listed"):
        out.append(item("listed", "notice", "정리 배치가 이 PC 에서 아직 안 돌았다 — 잡마다 첫 회차는 지우지 않고 지울 것의 목록만 낸다"))
    return out, repos


def _neutral_said(got):
    """그 PC 가 말한 중립 작업 폴더의 신뢰, 못 들었거나 다른 자리의 것이면 None."""
    good = isinstance(got, dict) and got.get("path") == config.NEUTRAL_DIR and type(got.get("trust")) is bool
    return got["trust"] if good else None


def _hub_only():
    """관제소 PC 가 세션을 안 받나(`pcpick.hub_only`). 못 읽었으면 아니라고 친다 — 까닭 한 줄이 빠질 뿐이고 고르기는 따로 묻는다."""
    import pcpick
    import tracker
    try:
        with contextlib.closing(tracker.connect_ro()) as conn:
            return pcpick.hub_only(conn)
    except sqlite3.Error:
        return False


def _back(name, fresh, wait, ssh=""):
    """뒤 단을 묻는다 → `judge` 의 답에 그 PC 가 말한 것(`here` 의 답, 못 들었으면 None)을 붙인 셋. 창구가 안 닿으면 뒤 단은 모른다."""
    import farside
    from pcs import item
    until = time.monotonic() + wait
    while True:
        try:
            _row, body = farside.ask(name, "ready", {"fresh": True} if fresh else {}, timeout=ASK_SEC)
            far = json.loads(body)
            there = far["repos"]
            running = any((r.get("dev") or {}).get("run") for r in (there or {}).values())
        except farside.Trouble as e:
            return [item("window", "unknown", f"나머지는 모른다 — {e.why}", fix="다리가 이어지고 관제소의 코드가 놓이면 저절로 다시 본다")], {}, None
        except (ValueError, TypeError, LookupError, AttributeError):
            return [item("window", "unknown", "나머지는 모른다 — 창구의 답을 못 읽었다")], {}, None
        if not running or time.monotonic() >= until:
            break
        fresh = False
        time.sleep(1)
    hub = {**_at_hub(), "only": _hub_only()}
    tops = {k: os.path.expanduser(p) for k, (p, _base) in hub["repos"].items() if k in (there or ())}
    mine = {k: {"hooks": _hooks(top), "git": _git_name(top)} for k, top in tops.items() if os.path.isdir(top)}
    try:
        return *judge(name, far, hub, clock=_clock(name), link=_link(name), mine=mine, now=time.time(), peers=_kept(name), ssh=ssh), {**far, "only": hub["only"]}
    except (TypeError, ValueError, LookupError, AttributeError):     # 앞의 「갖췄다」가 남지 않게 모르는 것으로 적는다
        traceback.print_exc()
        return [item("window", "unknown", "나머지는 모른다 — 창구의 답을 못 읽었다")], {}, None


def _workers():
    """세션을 맡길 작업자들 `{이름: ssh 대상}`, 등록부를 못 읽었으면 None."""
    import tracker
    try:
        with contextlib.closing(tracker.connect_ro()) as conn:
            return {r["name"]: r["ssh"] for r in conn.execute("SELECT name, ssh FROM pc WHERE jobs='session' AND ssh<>'local'")}
    except sqlite3.Error:
        return None


def _keep(name, login):
    """그 PC 가 말한 로그인을 다른 작업자와 견줄 만큼만 남긴다. 로그인이 없다고 했으면 지운다."""
    if login["state"] == "ok":
        salt = secrets.token_hex(8)
        row = {"salt": salt, **{k: _salted(salt, login.get(k)) for k in ("chain", "who")}, "deadline": login.get("deadline") or 0}
        _write(_file(name, "login"), json.dumps(row).encode())
    elif login["state"] == "none":
        with contextlib.suppress(FileNotFoundError):
            os.unlink(wdhome.own_in_test(_file(name, "login")))


def _kept(name):
    """`name` 말고 다른 작업자들의 마지막 로그인 `[(이름, `_keep` 의 행), …]`, 등록부를 못 읽었으면 None. 아직 안 들은 PC 는 빠진다 — 그 PC 를 볼 때 견준다."""
    if (names := _workers()) is None:
        return None
    out = []
    for pc in sorted(names.keys() - {name}):
        with contextlib.suppress(OSError, ValueError, LookupError, TypeError), open(_file(pc, "login"), encoding="utf-8") as f:
            row = json.load(f)
            if all(isinstance(row[k], str) for k in ("salt", "chain", "who")) and type(row["deadline"]) in (int, float):
                out.append((pc, row))
    return out


def _placed(name):
    """거울이 말하는 `[[저장소 폴더, 신뢰하나], …]`, 모르면 None."""
    import mirror
    there, trust = mirror.places(name)
    return None if there is None or trust is None else [[p, p in trust] for p in sorted(there)]


def look(row, front, *, fresh=False, wait=0):
    """세션 PC 하나의 갖출 것을 적는다 → `state(이름)`. 묻는 동안 그 PC 를 뺐거나 대상을 바꿨으면 안 적는다. `front` 는 방금 본 앞 단(`pcs.check_items`)이다. `wait` 는 도는 개발 환경 확인을 기다릴 초다."""
    name, was = row["name"], _read(row["name"]) or {}
    if was.get("ssh", row["ssh"]) != row["ssh"]:
        forget(name)                                    # 다른 PC 가 됐다. 묻는 동안 앞의 답으로 고르지 않는다
    stamp, placed, front = _stamp(name), _placed(name), [i for i in front if i["key"] not in NOT_FRONT]
    back, repos, far = _back(name, fresh, wait, row["ssh"])
    login, trust = (far or {}).get("login"), _neutral_said((far or {}).get("neutral"))
    from pcs import items_ok
    running = (was.get("running") or time.time()) if any(r["run"] for r in repos.values()) else 0
    got = {"at": time.time(), "ssh": row["ssh"], "link": stamp, "placed": placed, "running": running, "front": front, "back": back, "repos": repos, "ok": items_ok([*front, *back]),
           "neutral": {"path": config.NEUTRAL_DIR, "trust": trust, "ask": bool((far or {}).get("only"))}}
    if (_workers() or {}).get(name) == row["ssh"]:      # 등록부를 못 읽었으면 누구의 답인지 모른다. 앞의 기록은 제 때를 달고 그대로 있다
        if isinstance(login, dict):
            _keep(name, login)
        _write(_file(name), json.dumps(got, ensure_ascii=False).encode())
    return state(name)


def refresh(name):
    """그 PC 를 지금 다시 본다(ssh 와 창구에 묻느라 수십 초까지 걸린다) → `state(이름)`. 세션을 맡길 작업자가 아니면 적지 않는다."""
    import pccheck
    row = next((r for r in pccheck._rows() if r["name"] == name), None)
    if row is not None:
        pccheck.check(row)
    return state(name)


# ── 읽기 ────────────────────────────────────────────────────────────────────

def _file(name, ext="json"):
    return wdhome.path("run", "pc-ready", f"{name}.{ext}")


def _read(name):
    """적어 둔 것, 없거나 못 읽거나 꼴이 다르면 None."""
    if not isinstance(name, str) or not _PC.fullmatch(name):
        return None
    try:
        with open(_file(name), encoding="utf-8") as f:
            got = json.load(f)
        good = (type(got["at"]) in (int, float) and type(got["ok"]) is bool and isinstance(got["repos"], dict) and isinstance(got["ssh"], str)
                and all(isinstance(i["key"], str) and isinstance(i["text"], str) and i["level"] in ("ok", "block", "unknown", "notice")
                        for rows in (got["front"], got["back"], *(r["items"] for r in got["repos"].values())) for i in rows)
                and all(isinstance(r["path"], str) for r in got["repos"].values()))
        return got if good else None
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None


def state(name):
    """`{"known", "why", "ok", "at", "ssh", "front", "back", "repos"}`. 항목의 꼴은 `pcs.item`, `repos` 는 `{키: {"path", "trust", "run", "items"}}`(그 저장소만 막는
    것)다. 없거나 못 읽거나 `STALE_SEC` 넘게 묵었으면 `known` 이 거짓이고 `why` 가 까닭이며 `ok` 도 거짓이다. 묵은 것은 앞의 항목을 그대로 든다."""
    got = _read(name)
    if got is None:
        there = isinstance(name, str) and bool(_PC.fullmatch(name)) and os.path.lexists(_file(name))
        return {"known": False, "why": "갖출 것을 본 기록을 못 읽었다" if there else "갖출 것을 아직 안 봤다", "ok": False, "at": None, "ssh": "", "front": [], "back": [], "repos": {}}
    age = time.time() - got["at"]
    known = -AHEAD_SEC <= age <= STALE_SEC
    return {**got, "known": known, "why": "" if known else "갖출 것을 본 지 하루가 넘었다", "ok": known and got["ok"]}


def missing(st):
    """`state` 의 답에서 그 PC 를 막는 항목들."""
    return [i for i in (*st["front"], *st["back"]) if i["level"] in ("block", "unknown")]


def ok(name):
    """새 세션을 저절로 맡길 만큼 갖췄나. 지금 닿는지, 자리가 남았는지는 안 본다."""
    return state(name)["ok"]


def neutral(name):
    """그 PC 에서 Claude 가 중립 작업 폴더를 신뢰하나. 안 봤거나 묵었으면 None."""
    return _neutral_said((_read(name) or {}).get("neutral")) if state(name)["known"] else None


def takes(name, repo_key):
    """그 PC 가 그 저장소의 세션을 받을 만큼 갖췄나 → `(받나, 못 받는 까닭 한 줄)`."""
    import mirror
    st = state(name)
    if not st["known"]:
        return False, st["why"]
    if not st["ok"]:
        return False, next((i["text"] for i in missing(st)), "갖출 것이 모자라다")
    import repos
    if repo_key == repos.NO_REPO:
        trust = _neutral_said((_read(name) or {}).get("neutral"))
        return trust is True, "" if trust else f"{NEUTRAL} 신뢰를 아직 모른다" if trust is None else f"{NEUTRAL} 신뢰가 없다"
    repo = st["repos"].get(repo_key)
    if repo is None:
        return False, f"{repo_key} 저장소가 없다"
    there, trust = mirror.places(name)
    if there is None or trust is None:
        return False, "저장소 폴더를 아직 못 들었다"
    if repo["path"] not in there:
        return False, f"{repo_key} 저장소가 없다"
    if repo["path"] not in trust:
        return False, f"{repo_key} 의 폴더 신뢰가 없다"
    bad = next((i["text"] for i in repo["items"] if i["level"] in ("block", "unknown")), "")
    return not bad, bad


def due(row):
    """때(`pccheck.FRESH_S`)와 상관없이 지금 다시 볼 까닭이 있나 — 앞에 본 뒤로 새로 이어졌거나, 저장소를 놓거나 신뢰했거나, 개발 환경 확인이 돌고 있었다."""
    if row["jobs"] != "session" or row["ssh"] == "local" or (got := _read(row["name"])) is None:
        return False
    if got.get("link") != _stamp(row["name"]) or time.time() - (got.get("running") or 0) < DEV_SEC + 60:       # 결과를 못 적는 확인을 끝없이 묻지 않는다
        return True
    folder = got.get("neutral")
    if isinstance(folder, dict) and folder.get("ask") is True and folder.get("trust") is not True and time.time() - got["at"] >= NEUTRAL_SEC:
        return True
    placed = _placed(row["name"])
    return placed is not None and placed != got.get("placed")


def logged_in(name):
    """마지막으로 봤을 때 그 PC 에 Claude 로그인이 있었나. 못 읽은 뒤에는 그 앞의 답이다(`_keep`)."""
    return bool(_PC.fullmatch(name)) and os.path.exists(_file(name, "login"))


def forget(name):
    """뺀 PC 의 기록을 지운다."""
    if _PC.fullmatch(name):
        for ext in ("json", "login"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(wdhome.own_in_test(_file(name, ext)))


def lines(st):
    """`bin/pc check` 와 카드의 점검 칸이 찍는 뒤 단의 줄. 저장소 하나만 막는 것도 `✘` 로 선다 — PC 는 갖췄어도 그 저장소의 세션은 못 받는다(`takes`)."""
    from pcs import HUB, item, item_lines

    def told(i):
        where = "" if not i["cmd"] else "관제소 PC 에서 친다" if i["on"] == HUB else f"{i['on']} 에서 친다"
        again = "다시 점검한다 — 되풀이되면 그 PC 를 본다" if i["level"] == "unknown" and not (i["fix"] or where) else ""
        return {**i, "fix": " — ".join(x for x in (i["fix"], where, again) if x)}
    import pclink
    failed = pclink._last_failed()                  # 저장한 뒤에 다리를 못 맞춘 까닭. 적어 둔 기록이 아니라 지금 것이다
    note = [item("link-wake", "notice", f"다리를 마지막으로 맞추다 졌다({failed.get('at') or '때를 모른다'}) — {failed['why']}", fix="5분 점검이 다시 맞춘다. 되풀이되면 bin/pc-link status 를 본다")] if failed else []
    back = st["back"] or ([] if st["known"] else [item("window", "unknown", st["why"])])
    return item_lines(map(told, [*note, *back, *(i for _key, repo in sorted(st["repos"].items()) for i in repo["items"])]))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "dev-check" or not _REPO.fullmatch(sys.argv[2]):
        sys.exit("dev-check <저장소> <잠금의 기술자 번호>")
    sys.exit(dev_check(sys.argv[2], int(sys.argv[3])))
