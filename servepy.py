"""콘솔을 다른 파이썬으로 갈아 태운다(이슈 #20670) — site.toml `[console] serve_python`.

콘솔은 파이썬 프로세스 하나라 계산을 한 번에 하나씩만 한다(GIL). GIL 을 뺀 파이썬으로 띄우면 뒤쪽 일이 도는 동안에도
화면 요청이 줄을 서지 않는다. 그 파이썬은 우분투 꾸러미에 없어 따로 받아 두고, 이 모듈이 콘솔이 뜰 때 그리로 갈아탄다
(`os.execv` — 프로세스 번호가 그대로라 systemd 는 모른다). 유닛을 고치지 않는 것은 유닛 설치가 사람 손이라 배포만으로
닿지도, 저절로 되돌아가지도 못하기 때문이다(`malloctune` 과 같은 까닭). 키를 비우면 아무것도 하지 않는다.

**되돌아가기.** 갈아탄 콘솔이 첫 화면을 내기 전에 죽으면 유닛이 5초마다 다시 띄우며(`Restart=always`) 계속 죽는다. 그래서
갈아타기 바로 앞에 「해 보는 중」(`state_path`, `phase=trying`)을 적고, 첫 화면을 내면 「떴다」로 바꾼다. 다음에 뜰 때
「해 보는 중」이 남아 있으면 표식(`hold_path`)을 놓고 지금 파이썬으로 뜬다. 표식이 있는 동안은 갈아타지 않는다 — 까닭을 보고
사람이 지운다. 급할 때 손으로 되돌리는 것도 같은 파일을 두고(`touch`) 콘솔을 다시 띄우는 것이다. 알림은 자체 점검
(`selfcheck.check_serve_python`)이 전이 때 한 번 낸다.

- 뜨다가 멈춘 것도 죽은 것으로 친다. `BOOT_LIMIT_S` 안에 첫 화면이 없으면 SIGALRM 이 프로세스를 끝낸다(기본 처리라 메인
  스레드가 C 코드에 갇혀도 듣는다).
- 뜨는 중에 사람이나 배포가 다시 띄운 것(SIGTERM)은 죽은 것이 아니다 — `QUIET_S` 안이면 「해 보는 중」을 지우고 끝난다.
  exec 부터 신호 처리기를 달 때까지는 신호를 막아 두었다가 받는다(마스크는 exec 를 넘어간다).
- 코드가 깨져 못 뜬 것은 파이썬 탓이 아니다. 「해 보는 중」과 표식에 코드 지문을 적어, 그 뒤 코드가 바뀌었으면(배포 되돌리기)
  다시 갈아탄다. 지금 파이썬이 같은 코드로 첫 화면을 내면 그때 파이썬 탓으로 굳는다(`confirmed`). 사람이 둔 표식은 굳은 것이다.
- 자리 탓(주소가 늦게 섬, 포트 겹침)도 파이썬 탓이 아니다. 굳기 전에 지금 파이썬도 못 뜬 적이 있으면(`starts`) 굳히지 않고
  표식을 지워 다음에 다시 갈아탄다.
- 첫 화면은 뒤쪽 일이 몰리기 전에 나온다. 떴다가 신호 없이 끝난 것이 `CRASH_WINDOW_S` 안에 `CRASH_MAX` 번이면 되돌아간다.

**자식은 지금 파이썬으로.** 갈아탄 프로세스에서 `sys.executable` 을 갈아타기 전 값으로 되돌려 놓는다(`adopt`). 콘솔이 띄우는
다른 프로세스는 모두 그 값을 물려받으므로 자리마다 고치지 않아도 되고, 플러그인과 앞으로 생길 자리도 빠지지 않는다.
콘솔과 같은 파이썬으로 떠야 하는 짓기 프로세스만 `running()` 을 쓴다.

머리에서 표준 라이브러리만 싣는다 — 콘솔 본체를 싣기 전에 불린다.
"""
import hashlib
import http.client
import importlib.util
import json
import os
import signal
import ssl
import subprocess
import sys
import sysconfig
import threading
import time
import urllib.error
import urllib.request

ENV_SERVE = "WATCHDOG_SERVE_PYTHON_RUN"      # 갈아탄 파이썬 경로
ENV_BASE = "WATCHDOG_BASE_PYTHON"            # 갈아타기 전 파이썬 경로
ENV_PID = "WATCHDOG_SERVE_PYTHON_PID"        # 갈아탄 프로세스 — exec 는 번호를 안 바꾼다. 물려받은 자식을 가른다

# 이 안에 첫 화면이 없으면 못 뜬 것이다. 배포의 도달 시한(90초)보다 길어, 설정만 켠 배포에서 뜨다 멈추면 배포가 먼저 지고
# 몇 분 뒤 스스로 낫는다(docs/deploy.md). 더 줄이면 바쁜 기계의 느린 기동을 죽인다.
BOOT_LIMIT_S = 120
QUIET_S = 60            # 뜨는 중에 받은 SIGTERM 을 「다시 띄우기」로 보는 시간
CRASH_WINDOW_S = 3600
CRASH_MAX = 3
_SIGS = (signal.SIGTERM, signal.SIGINT)
PROBE_TIMEOUT_S = 60
# GIL 없는 파이썬은 메모리를 mimalloc 으로 나눈다. 비운 자리를 바로 돌려주지 않고 스레드마다 쥐는데, 콘솔은 요청마다 스레드를
# 새로 띄워 그 몫이 쌓인다. 0 이면 비우는 즉시 돌려준다. 보통 파이썬은 이 값을 읽지 않는다. 이미 준 값이 있으면 그것을 따른다.
MALLOC_ENV = {"MIMALLOC_PURGE_DELAY": "0"}
GIL_WATCH_S = 300       # 뒤늦게 실린 모듈이 GIL 을 다시 켜는지 보는 간격
MIN_VERSION = (3, 11)
# 콘솔이 없으면 말없이 덜 그리는 꾸러미(코드 색칠) — 지금 파이썬에 있으면 그 파이썬에도 있어야 한다.
SOFT_MODULES = ("pygments",)

_RUNNING = sys.executable       # `adopt` 가 `sys.executable` 을 바꾸기 전 값
_me = {"phase": "", "since": 0.0, "state": {}}


def _say(msg):
    print(f"[serve-python] {msg}", file=sys.stderr, flush=True)


# ── 파일 ──────────────────────────────────────────────────────────────────

def state_path():
    import wdhome
    return wdhome.path("serve-python.json")


def hold_path():
    import wdhome
    return wdhome.path("serve-python.hold")


def _read(path):
    """파일의 dict. 없으면 None, 있는데 못 읽거나 dict 가 아니면(사람이 `touch` 한 빈 파일) 빈 dict."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _drop(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def read_state():
    return _read(state_path()) or {}


def read_hold():
    """되돌아간 표식 — 없으면 None."""
    return _read(hold_path())


def code_mark(root=None):
    """콘솔 코드의 지문 — 최상위 `*.py` 의 이름·크기·고친 때. 배포와 배포 되돌리기가 이 값을 바꾼다."""
    root = root or os.path.dirname(os.path.abspath(__file__))
    rows = []
    for e in os.scandir(root):
        if e.name.endswith(".py"):
            st = e.stat()
            rows.append((e.name, st.st_size, st.st_mtime_ns))
    return hashlib.sha256(repr(sorted(rows)).encode()).hexdigest()[:16]


# ── 갈아타기 ──────────────────────────────────────────────────────────────

def _probe_code(soft):
    mods = ", ".join(("json", "sqlite3", "ssl", "zlib", "ctypes", "tomllib") + tuple(soft))
    return (f"import sys\nif sys.version_info < {MIN_VERSION!r}: sys.exit('파이썬 ' + sys.version.split()[0] + ' 은 낡았다')\n"
            f"import {mods}\nprint('ok')")


def probe(python, soft=None):
    """그 파이썬이 콘솔을 띄울 만한가 — 되면 빈 글자, 아니면 까닭 한 줄."""
    if not os.path.isabs(python):
        return f"절대경로가 아니다: {python}"
    if not os.path.isfile(python):
        return f"그 파이썬이 없다: {python}"
    if soft is None:
        soft = [m for m in SOFT_MODULES if importlib.util.find_spec(m)]
    try:
        p = subprocess.run([python, "-c", _probe_code(soft)], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           errors="replace", timeout=PROBE_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        return f"그 파이썬이 실행되지 않는다: {' '.join(str(e).split())[:200]}"
    if p.returncode == 0 and p.stdout.strip() == "ok":
        return ""
    last = (p.stderr.strip().splitlines() or [f"종료 코드 {p.returncode}"])[-1]
    return f"그 파이썬으로 콘솔을 띄울 수 없다: {last[:200]}"


def _hold(why, python, code, confirmed):
    _write(hold_path(), {"why": why, "python": python, "code": code, "confirmed": confirmed, "at": int(time.time())})
    _say(f"{why} — 지금 파이썬으로 뜬다. 까닭을 보고 {hold_path()} 를 지운 뒤 콘솔을 다시 띄우면 다시 갈아탄다")


def crashes_of(state, want, now):
    """떴다가 신호 없이 끝난 때들(최근 `CRASH_WINDOW_S`) — 지금 `up` 이 남아 있으면 앞 콘솔이 그렇게 끝난 것이라 하나 더한다.
    파이썬을 바꿨으면 새로 센다."""
    if state.get("python") != want:
        return []
    got = [t for t in state.get("crashes") or [] if isinstance(t, (int, float))]
    if state.get("phase") == "up":
        got.append(now)
    return [t for t in got if 0 <= now - t <= CRASH_WINDOW_S]


def decide(want, state, hold, code):
    """갈아탈까 — `go`(갈아탄다) · `held`(표식이 있다) · `died`(앞에서 첫 화면 전에 죽었다). 순수 함수."""
    if hold is not None:
        fresh_code = hold.get("confirmed") is False and hold.get("code") != code
        if not fresh_code:
            return "held"
    if state.get("phase") == "trying" and state.get("python") == want and state.get("code") == code:
        return "died" if hold is None else "go"
    return "go"


def _switch(want):
    if os.environ.get(ENV_PID) == str(os.getpid()):
        _arrived()
        return
    want = os.path.expanduser(want) if want else ""
    if not want:
        return
    if os.path.abspath(want) == os.path.abspath(sys.executable):
        return
    code, state, hold = code_mark(), read_state(), read_hold()
    act = decide(want, state, hold, code)
    if act == "held":
        if hold.get("confirmed") is False:      # 굳기 전에 또 뜬다 — 지금 파이썬도 첫 화면 전에 끝났다
            _write(hold_path(), dict(hold, starts=int(hold.get("starts") or 0) + 1))
        _say(f"되돌아간 표식({hold_path()})이 있어 지금 파이썬으로 뜬다")
        return
    if act == "died":
        _drop(state_path())
        _hold("갈아탄 콘솔이 첫 화면을 내기 전에 죽었다", want, code, False)
        return
    crashes = crashes_of(state, want, int(time.time()))
    if len(crashes) >= CRASH_MAX:
        _drop(state_path())
        _hold(f"갈아탄 콘솔이 한 시간 안에 {len(crashes)}번 죽었다", want, code, True)
        return
    why = probe(want)
    if why:
        _hold(why, want, code, True)
        return
    _drop(hold_path())
    signal.pthread_sigmask(signal.SIG_BLOCK, _SIGS)     # 푸는 곳은 `_arrived` 와 `switch` 의 finally 다
    # 못 적으면 갈아타지 않는다(예외가 `switch` 로 간다) — 되돌아갈 길 없이 갈아타는 것이라서다.
    _write(state_path(), {"phase": "trying", "python": want, "code": code, "at": int(time.time()), "crashes": crashes})
    env = dict(MALLOC_ENV, **os.environ) | {ENV_SERVE: want, ENV_BASE: sys.executable, ENV_PID: str(os.getpid())}
    try:
        sys.stdout.flush()
        os.execve(want, [want, *sys.orig_argv[1:]], env)
    except OSError as e:
        _drop(state_path())
        _hold(f"갈아타지 못했다: {e}", want, code, True)


def switch(want=None):
    """콘솔 본체를 싣기 전에 한 번 부른다. 갈아타면 돌아오지 않고, 갈아탄 뒤 다시 불리면 자리를 잡는다. 던지지 않는다 —
    무엇이 잘못돼도 지금 파이썬으로 뜬다."""
    try:
        if want is None:
            import config
            want = config.SERVE_PYTHON
        _switch(want)
    except Exception as e:  # noqa: BLE001 — 갈아타기가 깨져도 콘솔은 뜬다
        _say(f"갈아타기를 못 했다 — 지금 파이썬으로 뜬다: {e!r}")
        try:
            _drop(state_path())     # 옛 「떴다」가 남으면 자체 점검이 그 파이썬으로 돈다고 말한다
        except (OSError, ValueError):
            pass
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _SIGS)


# ── 갈아탄 뒤 ─────────────────────────────────────────────────────────────

def adopt():
    """`sys.executable` 을 갈아타기 전 파이썬으로 되돌린다 — 이 프로세스가 띄우는 자식은 지금 파이썬으로 돈다. 갈아탄 파이썬으로
    도는 프로세스(콘솔과 짓기 프로세스)에서만 바꾼다. 바꿨으면 True."""
    serve, base = os.environ.get(ENV_SERVE), os.environ.get(ENV_BASE)
    if not serve or not base or os.path.abspath(_RUNNING) != os.path.abspath(os.path.expanduser(serve)):
        return False
    sys.executable = base
    return True


def running():
    """이 프로세스가 실제로 도는 파이썬 — 짓기 프로세스를 콘솔과 같은 파이썬으로 띄울 때 쓴다."""
    return _RUNNING


def _arrived():
    adopt()
    _me.update(phase="trying", since=time.monotonic(), state=read_state())
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(BOOT_LIMIT_S)
    for sig in _SIGS:
        signal.signal(sig, _leave)


def _leave(sig, _frame):
    """끝내라는 신호 — 죽은 것이 아니라고 적고(떴으면 `left`, 뜨는 중에 일찍 받았으면 그것도) 기본 처리로 끝난다."""
    if _me["phase"] == "up" or time.monotonic() - _me["since"] < QUIET_S:
        try:
            _write(state_path(), dict(_me["state"], phase="left", at=int(time.time())))
        except OSError:
            pass
    signal.signal(sig, signal.SIG_DFL)
    os.kill(os.getpid(), sig)


def gil_on():
    """GIL 이 켜져 있나. GIL 을 뺀 판이 아니면(보통 파이썬) None — 잴 것이 없다."""
    if not sysconfig.get_config_var("Py_GIL_DISABLED"):
        return None
    return bool(getattr(sys, "_is_gil_enabled", lambda: True)())


def _first_page(url, wait=1.0, tries=None):
    """스스로 화면 하나를 열어 답이 올 때까지 기다린다. 사람이 안 여는 밤에도 「떴다」가 서야 한다."""
    ctx = ssl._create_unverified_context()      # noqa: S323 — 제 포트에만 묻는다. 인증서 이름은 바인드 주소와 다를 수 있다
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    while tries is None or tries > 0:
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": "watchdog-serve-python"}), timeout=30) as r:
                r.read()
                return True
        except urllib.error.HTTPError as e:
            if e.code < 500:                     # 로그인 요구 같은 답도 콘솔이 낸 답이다
                return True
        except (OSError, ValueError, http.client.HTTPException):
            pass
        tries = None if tries is None else tries - 1
        time.sleep(wait)
    return False


def _up():
    signal.alarm(0)
    _me["phase"] = "up"
    _me["state"] = {"phase": "up", "python": _me["state"].get("python") or _RUNNING, "code": _me["state"].get("code"),
                    "version": sys.version.split()[0], "gil": gil_on(), "pid": os.getpid(), "at": int(time.time()),
                    "crashes": _me["state"].get("crashes") or []}
    _write(state_path(), _me["state"])
    word = {None: "보통 파이썬", True: "GIL 이 켜져 있다", False: "GIL 없음"}[_me["state"]["gil"]]
    _say(f"{_RUNNING} ({_me['state']['version']}, {word})로 떴다")


def _confirm_hold(code):
    """지금 파이썬이 같은 코드로 떴다 — 한 번에 떴으면 앞의 죽음은 그 파이썬 탓이다. 지금 파이썬도 못 뜬 적이 있으면 자리 탓일
    수 있어 표식을 지운다 — 정말 그 파이썬 탓이면 다음에 한 번 더 죽고 그때 굳는다."""
    hold = read_hold()
    if not hold or hold.get("confirmed") is not False or hold.get("code") != code:
        return
    if hold.get("starts"):
        _drop(hold_path())
        _say("지금 파이썬도 못 뜬 적이 있다 — 그 파이썬 탓으로 보지 않는다. 다음에 뜰 때 다시 갈아탄다")
        return
    _write(hold_path(), dict(hold, confirmed=True))


def _watch(url, code):
    try:
        _first_page(url)
        if _me["phase"] != "trying":
            _confirm_hold(code)
            return
        _up()
        while _me["state"]["gil"] is False:
            time.sleep(GIL_WATCH_S)
            if gil_on():
                _me["state"] = dict(_me["state"], gil=True, at=int(time.time()))
                _write(state_path(), _me["state"])
                _say("GIL 이 다시 켜졌다 — 이 파이썬을 모르는 C 모듈이 실렸다")
    except Exception as e:  # noqa: BLE001 — 데몬 스레드라 여기서 죽으면 아무도 모른다. 표식은 안전한 쪽(되돌아감)으로 남는다
        _say(f"떴는지 재지 못했다: {e!r}")


def listening(address, tls):
    """콘솔이 포트를 연 뒤 부른다. 갈아탄 콘솔이거나 되돌아간 까닭을 가려야 할 때만 스레드를 하나 띄운다 → 스레드 또는 None."""
    try:
        hold = read_hold() or {}
        if _me["phase"] != "trying" and hold.get("confirmed") is not False:
            return None
        host, port = address[0], address[1]
        host = {"0.0.0.0": "127.0.0.1", "": "127.0.0.1", "::": "::1"}.get(host, host)
        host = f"[{host}]" if ":" in host else host
        url = f"{'https' if tls else 'http'}://{host}:{port}/infra/check"
        t = threading.Thread(target=_watch, args=(url, code_mark()), name="serve-python", daemon=True)
        t.start()
        return t
    except Exception as e:  # noqa: BLE001 — 재기가 깨져도 콘솔은 뜬다
        _say(f"떴는지 재는 스레드를 못 띄웠다: {e!r}")
        return None
