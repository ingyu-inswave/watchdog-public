"""fullslots — 머지 게이트 밖 관제소 전체 시험의 자리 제한.

2026-12-04 실측: 오전 4.7시간 동안 세션 23개가 전체 시험을 69번 돌렸다(머지 게이트는 12번). 한 순간 5벌이 겹쳐
load 75(코어 24)·CPU 압박 56% 였고, 직렬로 돌던 한 벌은 1,127초 동안 CPU 를 287초만 받았다. 전체 시험은 관제소가
3시간마다 main 에 돈다(`bin/main-check`, 이슈 #20121) — 세션은 바꾼 곳의 시험만 돌리면 된다.

그래서 루트 conftest 가 **게이트 밖 전체 시험**에 둘을 건다.
  · 기계 전체 동시 `SLOTS` 벌(기본 2). 자리가 없으면 바로 rc=4 로 끝나고 누가 쥐었는지와 할 일을 찍는다.
    기다리려면 `WATCHDOG_FULL_TEST_WAIT=1`.
  · xdist 워커 상한 `WORKERS`(기본 6) — `-n auto` 는 코어 수(24)만큼 띄웠다.

nice 는 걸지 않는다 — 시험이 띄운 브라우저까지 물려받는다. nice 10 을 건 첫 판(load 75)에서 실제 브라우저 시험
15건이 30초 대기 시간 초과로 졌고(단독으로는 통과), nice 의 몫을 가르지 못해 뺐다. 세션이 그 실패를 다시 돌리면
줄이려던 부하가 도로 는다.

자리는 `flock` 이라 쥔 프로세스가 죽으면 저절로 풀린다(묵은 잠금 정리가 필요 없다).

**무거운 시험 한 줄이 켜졌으면**(`line-on` 표지, 이슈 #20701) 두 자리 대신 거절하고 `bin/pc-run claude-test` 로 줄에 서라고 한다.
`WATCHDOG_FULL_TEST_WAIT=1` 이면 `heavy.lock` 을 혼자 쥘 때까지 기다려 돈다. `pc-run` 이 돌리는 실행(`WATCHDOG_PCRUN_INSIDE`)과
차례를 받고 도는 발행(`WATCHDOG_LINE_TURN`)은 이미 그 잠금을 쥔 쪽 아래라 줄이 켜져도 두 자리 그대로다. 표지는 콘솔의
펌프(`linepump`)가 10초마다 설정에 맞춘다.

전체 시험이 아닌 것: 인자 경로가 `<루트>/tests` 와 같거나 그 조상인 것이 하나도 없을 때(파일·nodeid 지정),
`--collect-only`·`-k`·`-m`·`--lf`(거의 안 돈다). 면제: 게이트(`bin/claude-test` 가 `WATCHDOG_GATE_RUN=1`),
xdist 워커, 그리고 pytest 안에서 띄운 pytest(`WATCHDOG_TEST_OUTER` — 시험이 발행본 트리 등에 pytest 를 돌린다.
그것이 바깥 판의 자리를 두고 다투면 자리 2개가 다 찼을 때 그 시험이 진다).
"""
import fcntl
import os
import time
import wdhome

GATE_ENV = "WATCHDOG_GATE_RUN"
OUTER_ENV = "WATCHDOG_TEST_OUTER"
WAIT_ENV = "WATCHDOG_FULL_TEST_WAIT"
SLOTS_ENV = "WATCHDOG_FULL_TEST_SLOTS"
WORKERS_ENV = "WATCHDOG_FULL_TEST_WORKERS"
DIR_ENV = "WATCHDOG_TEST_SLOT_DIR"
INSIDE_ENV = "WATCHDOG_PCRUN_INSIDE"    # `pc-run` 이 돌리는 실행
TURN_ENV = "WATCHDOG_LINE_TURN"         # 부른 쪽이 `heavy.lock` 을 쥐고 띄운 실행(`bin/publish`)
SLOTS = 2
WORKERS = 6
WAIT_POLL_SEC = 5

_held = None  # 쥔 자리 파일 — 프로세스가 끝날 때까지 열어 둔다(닫히면 자리가 풀린다)


def _int_env(env, name, default):
    try:
        v = int(env.get(name, ""))
    except ValueError:
        return default
    return v if v > 0 else default


def slot_dir(env):
    return env.get(DIR_ENV) or os.path.join(wdhome.default_root(), "test-slots")


def exempt_reason(env):
    """이 판이 제한을 안 받는 까닭(없으면 None) — 인자를 보기 전에 env 만으로 가른다."""
    if env.get(GATE_ENV):
        return "게이트"
    if env.get("PYTEST_XDIST_WORKER"):
        return "xdist 워커"
    if env.get(OUTER_ENV):
        return "pytest 안의 pytest"
    return None


def is_full_run(args, invocation_dir, root):
    """인자 경로 가운데 `<root>/tests` 와 같거나 그 조상인 디렉터리가 있나. 인자가 없으면 부른 자리를 본다."""
    tests = os.path.realpath(os.path.join(root, "tests"))
    for a in (args or [str(invocation_dir)]):
        p = os.path.realpath(os.path.join(str(invocation_dir), str(a).split("::", 1)[0]))
        if os.path.isdir(p) and (tests == p or tests.startswith(p.rstrip(os.sep) + os.sep)):
            return True
    return False


def narrowed(option):
    """전체 디렉터리를 줘도 거의 안 도는 판 — 수집만·키워드·마커·직전 실패만."""
    return bool(getattr(option, "collectonly", False) or getattr(option, "keyword", "")
                or getattr(option, "markexpr", "") or getattr(option, "lf", False))


def _holders(d, n):
    out = []
    for i in range(n):
        try:
            with open(os.path.join(d, f"slot{i}.lock")) as f:
                pid, cwd, t0 = f.read().strip().split("\t")
            out.append(f"pid {pid} · {os.path.basename(cwd)} · {max(0, int(time.time() - float(t0))) // 60}분째")
        except (OSError, ValueError):
            out.append("(알 수 없음)")
    return out


def try_acquire(d, n, cwd):
    """빈 자리 하나를 쥐고 그 파일을 돌려준다. 다 찼으면 None."""
    os.makedirs(d, exist_ok=True)
    for i in range(n):
        f = open(os.path.join(d, f"slot{i}.lock"), "a+")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            continue
        f.seek(0)
        f.truncate()
        f.write(f"{os.getpid()}\t{cwd}\t{time.time()}\n")
        f.flush()
        return f
    return None


def refusal(n, holders):
    who = " / ".join(holders)
    return (f"[전체 시험 자리 없음] 관제소 전체 시험이 이미 {n}벌 돌고 있다({who}).\n"
            "전체 시험은 관제소가 3시간마다 main 에 돈다 — 바꾼 곳의 시험 파일만 지정해 돌려라"
            "(예: python3 -m pytest tests/test_<바꾼 모듈>.py -q).\n"
            f"꼭 전체를 돌려야 하면 {WAIT_ENV}=1 을 붙여 자리가 날 때까지 기다린다.")


def line_paths(env):
    """(`line-on` 표지, `heavy.lock`) — `pcrun.line_mark`·`slot_path` 와 같은 자리다. `pcrun` 은 안 싣는다: 모든 pytest 가 이 모듈을 싣는다."""
    import config                       # 지연 import — 전체 시험일 때만 쓴다
    d = env.get("WATCHDOG_PCRUN_SLOTS") or config.PCRUN_SLOT_DIR
    return os.path.join(d, "line-on"), os.path.join(d, "heavy.lock")


def _try_heavy(lock):
    """`heavy.lock` 을 혼자 쥔 열린 파일, 남이 쥐고 있으면(함께 쥔 것도) None."""
    f = open(lock, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def line_refusal():
    return ("[전체 시험 자리 없음] 무거운 시험 한 줄이 켜져 있어 여기서 바로 전체 시험을 돌지 않는다(이슈 #20701).\n"
            "`bin/pc-run claude-test` 로 줄에 서라 — 차례가 오면 돈다. 바꾼 곳만 볼 것이면 시험 파일을 지정해 돌려라"
            "(예: python3 -m pytest tests/test_<바꾼 모듈>.py -q).\n"
            f"꼭 여기서 돌려야 하면 {WAIT_ENV}=1 을 붙여 도는 무거운 시험이 끝날 때까지 기다린다.")


def cap_workers(option, cap):
    """xdist 의 `maxprocesses` 를 cap 으로 — xdist 는 `-n auto`·`-n N` 을 워커 목록으로 바꿀 때 이 값을 상한으로 쓴다."""
    if not hasattr(option, "maxprocesses"):
        return
    cur = option.maxprocesses
    option.maxprocesses = min(cur, cap) if cur else cap


def guard(config, root, env=None, out=print):
    """루트 conftest 의 `pytest_cmdline_main` 이 xdist 보다 먼저 부른다. 거절이면 안내 글을, 아니면 None 을 돌려준다."""
    global _held
    env = os.environ if env is None else env
    if exempt_reason(env):
        return None
    env[OUTER_ENV] = "1"  # 이 판이 띄우는 pytest 는 면제(모듈 머리말)
    if narrowed(config.option) or not is_full_run(config.args, config.invocation_params.dir, root):
        return None
    if not env.get(INSIDE_ENV) and not env.get(TURN_ENV):
        mark, lock = line_paths(env)
        if os.path.exists(mark):
            if not env.get(WAIT_ENV):
                return line_refusal()
            f = _try_heavy(lock)
            if f is None:
                out("[전체 시험 자리 대기] 무거운 시험이 돌고 있다 — 끝나면 시작한다.")
                while f is None:
                    time.sleep(WAIT_POLL_SEC)
                    f = _try_heavy(lock)
            _held = f
            cap_workers(config.option, _int_env(env, WORKERS_ENV, WORKERS))
            return None
    d, n = slot_dir(env), _int_env(env, SLOTS_ENV, SLOTS)
    cwd = str(config.invocation_params.dir)
    f = try_acquire(d, n, cwd)
    if f is None and env.get(WAIT_ENV):
        out(f"[전체 시험 자리 대기] {n}벌이 돌고 있다({' / '.join(_holders(d, n))}) — 자리가 나면 시작한다.")
        while f is None:
            time.sleep(WAIT_POLL_SEC)
            f = try_acquire(d, n, cwd)
    if f is None:
        return refusal(n, _holders(d, n))
    _held = f
    cap_workers(config.option, _int_env(env, WORKERS_ENV, WORKERS))
    return None


def check(config, root):
    """루트 conftest 의 wrapper 훅 본문 — 거절이면 안내를 stdout 에 찍고(`| tail` 로도 보이게) UsageError(rc=4)."""
    msg = guard(config, root)
    if msg:
        import pytest
        print(msg, flush=True)
        raise pytest.UsageError("전체 시험 자리 없음 — 위 안내를 봐라")
