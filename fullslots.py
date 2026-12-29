"""fullslots — 맨 `pytest` 로 친 관제소 전체 시험을 거절하고 무거운 시험 줄로 보낸다.

전체 시험은 이 머신에서 한 번에 하나만 돈다(`heavy.lock`, 이슈 #20701). 2026-12-04 실측: 오전 4.7시간 동안 세션 23개가 전체 시험을
69번 돌렸다(머지 게이트는 12번). 한 순간 5벌이 겹쳐 load 75(코어 24)·CPU 압박 56% 였고, 직렬로 돌던 한 벌은 1,127초 동안 CPU 를
287초만 받았다. 전체 시험은 관제소가 3시간마다 main 에 돈다(`bin/main-check`, 이슈 #20121) — 세션은 바꾼 곳의 시험만 돌리면 된다.

그래서 루트 conftest 가 **게이트 밖 전체 시험**에 둘을 건다.
  · 바로 rc=4 로 끝내고 `bin/pc-run claude-test` 로 줄에 서라고 한다. `WATCHDOG_FULL_TEST_WAIT=1` 이면 `heavy.lock` 을 혼자 쥘 때까지
    기다려 돈다. `pc-run` 이 돌리는 실행(`WATCHDOG_PCRUN_INSIDE`)과 차례를 받고 도는 발행(`WATCHDOG_LINE_TURN`)은 이미 그 잠금을 쥔
    쪽 아래라 그대로 지난다.
  · xdist 워커 상한 `WORKERS`(기본 6) — `-n auto` 는 코어 수(24)만큼 띄웠다. 줄을 지나 도는 실행에도 건다.

nice 는 걸지 않는다 — 시험이 띄운 브라우저까지 물려받는다. nice 10 을 건 첫 판(load 75)에서 실제 브라우저 시험
15건이 30초 대기 시간 초과로 졌고(단독으로는 통과), nice 의 몫을 가르지 못해 뺐다. 세션이 그 실패를 다시 돌리면
줄이려던 부하가 도로 는다.

잠금은 `flock` 이라 쥔 프로세스가 죽으면 저절로 풀린다(묵은 잠금 정리가 필요 없다).

전체 시험이 아닌 것: 인자 경로가 `<루트>/tests` 와 같거나 그 조상인 것이 하나도 없을 때(파일·nodeid 지정),
`--collect-only`·`-k`·`-m`·`--lf`(거의 안 돈다). 면제: 게이트(`bin/claude-test` 가 `WATCHDOG_GATE_RUN=1`),
xdist 워커, 그리고 pytest 안에서 띄운 pytest(`WATCHDOG_TEST_OUTER` — 시험이 발행본 트리 등에 pytest 를 돌린다.
그것을 거절하면 그 시험이 진다).
"""
import fcntl
import os
import time

GATE_ENV = "WATCHDOG_GATE_RUN"
OUTER_ENV = "WATCHDOG_TEST_OUTER"
WAIT_ENV = "WATCHDOG_FULL_TEST_WAIT"
WORKERS_ENV = "WATCHDOG_FULL_TEST_WORKERS"
INSIDE_ENV = "WATCHDOG_PCRUN_INSIDE"    # `pc-run` 이 돌리는 실행
TURN_ENV = "WATCHDOG_LINE_TURN"         # 부른 쪽이 `heavy.lock` 을 쥐고 띄운 실행(`bin/publish`)
WORKERS = 6
WAIT_POLL_SEC = 5

_held = None  # 쥔 잠금 파일 — 프로세스가 끝날 때까지 열어 둔다(닫히면 풀린다)


def _int_env(env, name, default):
    try:
        v = int(env.get(name, ""))
    except ValueError:
        return default
    return v if v > 0 else default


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


def heavy_path(env):
    """`heavy.lock` — `pcrun.heavy_path` 와 같은 자리다. `pcrun` 은 안 싣는다: 모든 pytest 가 이 모듈을 싣는다."""
    import config                       # 지연 import — 전체 시험일 때만 쓴다
    return os.path.join(env.get("WATCHDOG_PCRUN_SLOTS") or config.PCRUN_SLOT_DIR, "heavy.lock")


def _try_heavy(lock):
    """`heavy.lock` 을 혼자 쥔 열린 파일, 남이 쥐고 있으면 None."""
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    f = open(lock, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def refusal():
    return ("[전체 시험 자리 없음] 전체 시험은 무거운 시험 한 줄에서 돈다 — 여기서 바로 돌지 않는다(이슈 #20701).\n"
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
        if not env.get(WAIT_ENV):
            return refusal()
        lock = heavy_path(env)
        f = _try_heavy(lock)
        if f is None:
            out("[전체 시험 자리 대기] 무거운 시험이 돌고 있다 — 끝나면 시작한다.")
            while f is None:
                time.sleep(WAIT_POLL_SEC)
                f = _try_heavy(lock)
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
