"""farjobs — 작업자 PC 에서 도는 배치 몸통(이슈 #20676 판 6, 계획서 「정한 것」).

언제 돌지와 이력은 관제소의 배치(`batch._fire`)가 정하고, 여기는 몸통의 등록부와 그것을 작업자에서 띄우고 결과를 돌려주는 자리다.

    관제소   batch._send_far → 부탁 job_run(잡, 번호, 값)          → 이력 한 줄 「도는 중」
    작업자   errand → start() → 떨어진 유닛 `farjobs.py run <잡> <번호>` → run/far-jobs/<번호>.json
    관제소   다음 회차의 batch.settle_far → 부탁 job_result(번호들) → 그 줄을 결과로 고친다

**잡을 더하는 법.** 셋이면 된다.

1. 카탈로그 항목에 `"where": "each"`(세션 PC 마다), `"res:<자원>"`(사이트 설정 `[pc.resources]` 가 댄 PC), `"home"`(`repo` 칸이 가리키는
   저장소의 집)을 적는다. `console` 은 여기를 안 지난다. 관제소 PC 의 제 몫은 카탈로그의 `run` 이 지금처럼 돌리고 `carry` 와 `far` 는 거기서 안 불린다.
2. 몸통이 든 모듈의 맨 아래에서 `farjobs.register("<카탈로그 키>", carry=뜨기, far=몸통, wall=초)` 를 부른다. `land=받기` 는 더 적을 수 있다.
   - `carry()` 는 **관제소 PC** 의 배치 프로세스에서 회차마다 한 번 불린다(PC 가 여럿이어도 한 번, 닿는 PC 가 없으면 안 불린다). DB 와 설정은 여기서
     읽어 JSON 으로 바뀌는 사전 하나로 돌려준다. 던지면 어느 PC 에도 안 보내고 이력에 실패로 선다. 배치 회차 안에서 도니 몇 초를 넘기지 마라.
     값의 JSON 은 `errand.VALUE_MAX`(약 22MB)까지다. 표를 실으면 뜬 때와 줄 수를 함께 실어라 — 몸통이 모자란 표를 알아볼 길은 그것뿐이다.
   - `far(값)` 은 **작업자 PC** 의 제 프로세스에서 불린다. 받는 것은 `carry()` 의 사전 그대로이고 돌려주는 것은 `batch.RUNNERS` 와 같은
     `(ok, 한 줄)` 이다. 던지면 실패로 적힌다. 한 줄은 200자까지 이력에 선다. **DB 를 열지 마라** — 거기서 `tracker.connect` 는 관제소의 DB 로
     이어진다. 설정(`defaults`)도 DB 다. 알림도 거기서는 안 나가니 결과로 말하거나 `land` 에 맡긴다. 제 PC 의 파일(`wdhome`, `/proc`, 홈)은 마음껏 읽고 쓴다.
     스스로 자식 유닛을 띄우고 돌아오지 마라 — 이미 떨어진 유닛 안이고, 돌아온 답이 이력이 된다.
   - `land(값)` 은 `far` 가 셋째 값(JSON 으로 바뀌는 사전, `LAND_MAX` 바이트까지)을 돌려준 결과마다 **관제소 PC** 의 배치 회차가 한 번 부른다. 알림처럼
     관제소만 할 수 있는 일의 자리다. 던지면 그 줄이 실패가 되고 다시 안 부른다. 부르는 도중에 회차가 끊기면 다음 회차가 한 번 더 부르니, 알림에는
     `dedup` 을 준다.
   - `wall` 은 몸통의 시한(초)이다. 넘기면 실패로 끊긴다. 관제소는 그 두 배(적어도 25분)까지 기다린 뒤 「결과를 모른다」로 적고 다시 보내지 않는다.
   - 같은 잡의 앞 회차가 그 PC 에서 아직 돌면 새로 안 뜨고 이력에 「건너뜀」으로 선다. 몸통이 따로 잠글 것은 없다.
   - 그 PC 가 몸통의 모듈을 못 실으면 까닭과 함께 「실패」로 선다.
   - **파일을 지우거나 옮기는 몸통은 그 PC 의 첫 회차에 목록만 낸다.** 받은 값을 확인한 뒤 `first(<잡>)` 이 참이면 아무것도 안 건드리고
     `listed(<잡>, [(이름, 바이트)], …)` 를 돌려준다. 사람이 켠 것은 관제소 PC 의 목록을 보고서다 — 새로 이은 PC 의 것은 아무도 본 적이 없다.
3. 핵심 모듈이면 이름을 `CORE` 에 더하고(작업자의 새 프로세스가 등록부를 채우는 길이다) `pclink.ERRAND_CODE` 에는 안 더한다 — 몸통은 부탁의
   자식이 아니라 새 프로세스에 실려 늘 지금 코드다.

**개인 플러그인**은 폴더에 빈 파일 `FAR_JOBS` 를 두고 `plugin.py` 의 `register(reg)` 안에서 등록한다. 작업자에서는 그 표식이 있는 켠 플러그인의
`register(reg)` 만 불린다. 이 모듈이 없는 옛 관제소에서도 플러그인이 실려야 하니 싣기를 감싼다. `where` 칸은 옛 관제소가 모르는 칸으로 두고 지나간다.

    def register(reg):
        reg.batch("jobs-archive", {"name": …, "action": "command", "run": "jobs_archive", "seed": […], "where": "each"}, run=run)
        try:
            import farjobs
        except ImportError:         # 옛 관제소 — 관제소 PC 에서만 돈다
            return
        farjobs.register("jobs-archive", carry=carry, far=far, wall=600)

`register(reg)` 는 작업자에서도 도니 그 안과 `plugin.py` 의 머리에서 DB, 비밀값, 사이트 설정의 있음을 당연하게 여기지 마라. 등록 뒤에 다른 등록을
더 할 것이면 `return` 대신 `else` 로 가른다."""
import contextlib
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from typing import Callable, NamedTuple

import owner
import wdhome

CORE = ("tmpsweep", "retention", "worktree_procs")     # 불러오면 제 몸통을 등록하는 핵심 모듈의 이름
MARK = "FAR_JOBS"               # 몸통을 넣는 플러그인의 표식(빈 파일)
KEEP_SEC = 3 * 86400            # 결과 파일을 두는 시간
IDS_MAX = 20                    # `job_result` 하나가 묻는 번호
SAY_MAX = 600
LAND_MAX = 32_000               # `land` 로 갈 값의 JSON — 한 답(`errand.ANSWER_MAX`)에 `IDS_MAX` 개가 든다
FRESH_SEC = 900                 # 받은 값으로 지워도 되는 나이
SKEW_SEC = 120                  # 두 PC 의 시계가 이만큼까지 어긋난 것은 봐준다
GRACE_SEC = 60                  # 유닛의 시한은 몸통의 시한 두 배에 이만큼을 더한 것이다 — 몸통은 제 시한에 스스로 끊고 결과를 적는다
WHERE = re.compile(r"console|each|home|res:[a-z][a-z0-9_-]{0,31}")
JOB = re.compile(r"[a-z][a-z0-9-]*")
ID = re.compile(r"[0-9a-f]{32}")
BUSY = "앞 회차가 아직 돈다"


class Job(NamedTuple):
    carry: Callable
    far: Callable
    wall: int
    land: Callable | None = None


class No(Exception):
    """안 띄웠다. `code` 는 부탁의 답에 실리는 까닭의 이름이다 — `job` 모르는 잡, `busy` 앞 회차가 돈다, `error` 몸통을 못
    실었거나 못 띄웠다."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


JOBS = {}


def register(key, *, carry, far, wall, land=None):
    """잡 하나의 몸통. 뜻은 이 파일의 머리에 있다. 같은 모듈이 다시 부르면 새것으로 바뀌고 다른 모듈의 것과 겹치면 `ValueError` 다."""
    if not (isinstance(key, str) and JOB.fullmatch(key)):
        raise ValueError(f"잡의 이름은 [a-z][a-z0-9-]* 꼴이어야 한다: {key!r}")
    if not (callable(carry) and callable(far) and (land is None or callable(land))):
        raise ValueError(f"{key}: carry 와 far, land 는 함수여야 한다")
    if not (isinstance(wall, int) and not isinstance(wall, bool) and 0 < wall <= 6 * 3600):
        raise ValueError(f"{key}: wall 은 6시간까지의 초다: {wall!r}")
    if (old := JOBS.get(key)) and old.far.__module__ != far.__module__:
        raise ValueError(f"몸통이 이미 있다: {key}({old.far.__module__})")
    JOBS[key] = Job(carry, far, wall, land)


def place(item):
    """카탈로그 항목의 도는 자리 — `console`, `each`, `home`, `res:<자원>`."""
    return item.get("where") or "console"


def place_error(item):
    """`where` 칸의 탈, 없으면 빈 글. 안 적은 것은 여기서 탈이 아니다."""
    where = item.get("where", "console")
    if not (isinstance(where, str) and WHERE.fullmatch(where)):
        return f"where 는 console·each·home·res:<자원> 중 하나다: {where!r}"
    if (where == "each" or where.startswith("res:")) and item.get("action") != "command":
        return f"where={where} 는 command 항목에만 쓴다"
    if (where == "each" or where.startswith("res:")) and item.get("trigger") == "push":
        return f"where={where} 는 스케줄로 도는 항목에만 쓴다"
    return ""


def load():
    """등록부를 채운다 → 못 실은 것의 까닭들. 하나가 못 실려도 나머지는 선다."""
    import importlib
    bad = []
    for name in CORE:
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{name}: {type(e).__name__}: {e}")
    import plugin_registry
    only = set(plugin_registry._driver_dirs(plugins_dir=plugin_registry.PLUGINS_DIR, mark=MARK))
    if only:
        plugin_registry.load_headless(("far_jobs",), only=only)
        bad += [f"{n}: {why}" for (n, kind), why in plugin_registry.HEADLESS_FAILED.items() if kind == "far_jobs"]
    return bad


def job(key):
    """그 잡의 `Job`, 없으면 None. 핵심 모듈의 것은 처음 물을 때 싣는다."""
    if key not in JOBS and CORE:
        import importlib
        for name in CORE:
            importlib.import_module(name)
    return JOBS.get(key)


# ── 작업자 쪽 ────────────────────────────────────────────────────────────────

def _at(*parts):
    return wdhome.path("run", "far-jobs", *parts)


def _mine(path):
    """시험 안에서 이 PC 의 진짜 기록에 쓰려 하면 던진다 — 「첫 목록을 냈다」 표시가 시험 탓에 남으면 새로 이은 PC 의 첫 정리가 목록 없이 지운다."""
    wdhome.refuse_live_in_test(os.path.dirname(os.path.dirname(path)), "작업자 잡의 기록")
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    return path


def _write(path, page):
    _mine(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(page, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def stale(given, life=FRESH_SEC):
    """받은 값으로 지우면 안 되는 까닭, 없으면 빈 글. 지우는 몸통이 첫 줄에 부른다 — `carry()` 는 뜬 때(`time.time()`)를 `at` 에 싣는다. 시계가 어긋나면
    「뜬 뒤에 생긴 것」을 가릴 수 없어 그것도 까닭이다."""
    at = given.get("at") if isinstance(given, dict) else None
    if type(at) not in (int, float):
        return "관제소가 뜬 때가 없다"
    age = time.time() - at
    if not -SKEW_SEC <= age <= life:
        return f"관제소가 뜬 지 {age / 60:.0f}분이라 묵었다" if age > 0 else f"두 PC 의 시계가 {-age:.0f}초 어긋난다"
    return ""


def _listed(key):
    return _at(f"{key}.listed")


MACHINE_ID = "/etc/machine-id"


def _machine():
    """이 PC 를 가리는 값, 못 읽으면 빈 글."""
    try:
        with open(MACHINE_ID, encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def first(key):
    """이 PC 에서 아직 목록을 낸 적이 없는 잡인가. 표시가 없거나 못 읽거나 꼴이 다르거나 다른 PC 의 것이면 첫 회차로 본다. PC 를 못 가려도 그렇다."""
    try:
        with open(_listed(key), encoding="utf-8") as f:
            page = json.load(f)
        return not (page["job"] == key and type(page["at"]) in (int, float) and _machine() == page["machine"] != "")
    except (OSError, ValueError, LookupError, TypeError):
        return True


def console_first(key):
    """관제소 PC 의 제 몫도 이번에는 목록만 낼 차례인가. 관제소가 옮겨 온 PC(`owner.json` 이 있고 `here` 가 참)에서만 `first` 를 본다: 사람이 켠 것은 앞
    관제소 PC 의 목록을 보고서다. 옮긴 적이 없는 관제소는 파일이 없어 늘 거짓이다. 참이면 `listed` 로 답한다."""
    o = owner.state()
    return o.here and os.path.exists(owner.path()) and first(key)


def _bytes(n):
    return f"{n / 1e9:.1f}GB" if n >= 1e8 else f"{n / 1e6:.1f}MB"


def listed(key, todo, verb="지울", note=""):
    """첫 회차의 답 `(ok, 한 줄)` — 건드렸을 것 `todo`(`[(이름, 바이트)]`)의 수와 크기와 앞의 이름을 이력에 말하고, 목록을 냈다고 적는다. 전부는 유닛의
    기록에 있다. 목록을 끝까지 떴을 때만 부른다. 표시를 못 적으면 실패다 — 다음 회차도 목록만 내니 조용하면 영영 안 치운다."""
    todo = [(os.fsencode(name).decode("utf-8", "replace"), size) for name, size in todo]
    for name, size in todo:
        print(f"[farjobs] {key}: 다음 회차부터 {verb} 것  {_bytes(size)}  {name}")
    names = ", ".join(name if len(name) <= 30 else name[:29] + "…" for name, _size in todo[:3])
    line = (f"이 PC 의 첫 회차라 목록만 냈다. 다음 회차부터 {verb} 것 {len(todo):,}개 {_bytes(sum(size for _name, size in todo))}"
            + (f"({note})" if note else "") + (f": {names}" + (f" 외 {len(todo) - 3:,}개" if len(todo) > 3 else "") if todo else ""))
    machine = _machine()
    if not machine:
        return False, f"이 PC 를 가릴 값({MACHINE_ID})을 못 읽어 다음 회차도 목록만 낸다 · {line}"
    try:
        _write(_listed(key), {"job": key, "at": time.time(), "n": len(todo), "machine": machine})
    except OSError as e:
        return False, f"목록을 냈다는 표시를 못 적어 다음 회차도 목록만 낸다({e.strerror}) · {line}"
    return True, line


def _hold(key):
    """잡마다의 잠금을 쥔 파일, 남이 쥐었으면 None. 프로세스가 죽으면 저절로 풀린다."""
    f = open(_mine(_at(f"{key}.lock")), "a", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def sweep(now):
    """`KEEP_SEC` 넘은 결과와 안 집어 간 값을 지운다. 잠금 파일은 둔다."""
    with contextlib.suppress(FileNotFoundError), os.scandir(_at()) as entries:
        for e in list(entries):
            with contextlib.suppress(OSError):
                if e.name.endswith((".json", ".tmp")) and e.stat(follow_symlinks=False).st_mtime < now - KEEP_SEC:
                    os.unlink(e.path)


def start(key, id, carry):
    """몸통을 이 PC 의 떨어진 유닛으로 띄우고 바로 돌아온다. 안 띄웠으면 `No` 다. 부탁의 자식은 오래 살아 새 코드의 잡을 모를 수 있지만, 코드가 바뀌면
    다리가 그 자식을 다시 띄운다."""
    bad = [] if key in JOBS else load()
    known = JOBS.get(key)
    if known is None:
        if bad:                 # 고장이지 「아직 안 왔다」가 아니다 — 건너뜀으로 접으면 회차마다 초록인 채 영영 안 돈다
            raise No("error", f"몸통을 못 실었다 — {' · '.join(bad)}")
        raise No("job", "이 PC 가 모르는 잡이다 — 코드를 맞추는 중이거나 그 플러그인이 꺼져 있다")
    if os.path.exists(_at(f"{id}.json")):
        return
    if (lock := _hold(key)) is None:
        raise No("busy", BUSY)
    lock.close()
    sweep(time.time())
    _write(_at(f"{id}.carry.json"), carry)
    if not _spawn(key, id, known.wall):
        with contextlib.suppress(OSError):
            os.unlink(_at(f"{id}.carry.json"))
        raise No("error", "유닛을 못 띄웠다")


def _spawn(key, id, wall):
    """`merge_queue._spawn_unit` 과 같은 꼴 — 부탁의 자식이 다리와 함께 죽어도 몸통은 끝까지 간다. `wall` 은 자식이 든 값이라 몸통보다 묵었을 수
    있어 유닛의 시한은 넉넉히 준다."""
    import claude_run
    import merge_queue
    workdir = os.path.dirname(os.path.abspath(__file__))
    cmd = [sys.executable, os.path.join(workdir, "farjobs.py"), "run", key, id]
    if not claude_run.systemd_user_ok():
        return merge_queue._spawn_detached(workdir, cmd, log_path=_at("spawn.log"), who=f"[farjobs] {key}")
    argv = ["systemd-run", "--user", "--collect", f"--working-directory={workdir}", f"--property=RuntimeMaxSec={2 * wall + GRACE_SEC}"]
    argv += [f"--setenv={k}={v}" for k, v in sorted(os.environ.items()) if k.startswith(merge_queue._SPAWN_ENV_PREFIXES)]
    try:
        p = subprocess.run([*argv, "--", *cmd], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise                   # 떴는지 모른다 — 부탁이 그렇게 답한다
    except OSError as e:
        print(f"[farjobs] {key}: systemd-run 실패 — {e}", file=sys.stderr, flush=True)
        return False
    if p.returncode != 0:
        print(f"[farjobs] {key}: systemd-run rc={p.returncode} — {(p.stderr or p.stdout or '').strip()[-400:]}", file=sys.stderr, flush=True)
    return p.returncode == 0


def results(ids):
    """번호마다의 결과 → `{번호: {"ok", "detail", "skip"}}`, 관제소가 받을 값이 있으면 `land` 도. 결과 파일이 아직 없는 번호는 빠진다 — 도는지, 죽었는지는 여기서 모른다."""
    out = {}
    for id in ids:
        with contextlib.suppress(FileNotFoundError):
            try:
                with open(_at(f"{id}.json"), encoding="utf-8") as f:
                    page = json.load(f)
                out[id] = {"ok": page["ok"] is True, "detail": str(page["detail"])[:SAY_MAX], "skip": page.get("skip") is True,
                           **({"land": page["land"]} if "land" in page else {})}
            except (ValueError, KeyError, TypeError):
                out[id] = {"ok": False, "detail": "결과 파일이 깨졌다", "skip": False}
    return out


class _Late(BaseException):
    """몸통의 `except Exception` 이 삼키지 못하게 `BaseException` 이다."""


def _ring(_sig, _frame):
    raise _Late


def run(key, id):
    """유닛의 몸 — 몸통을 부르고 결과를 적는다 → 종료 코드."""
    if not (JOB.fullmatch(key) and ID.fullmatch(id)):
        print("잡의 이름이나 번호의 꼴이 틀리다", file=sys.stderr)
        return 2
    at, end = time.time(), _at(f"{id}.json")

    def told(ok, detail, skip=False, land=None):
        _write(end, {"job": key, "at": at, "end": time.time(), "ok": bool(ok), "detail": str(detail)[:SAY_MAX], "skip": skip,
                     **({} if land is None else {"land": land})})
        print(f"[farjobs] {key} {id[:8]}: {'됨' if ok else '실패'} — {detail}", flush=True)
        return 0 if ok else 1
    box = _at(f"{id}.carry.json")
    try:
        with open(box, encoding="utf-8") as f:
            carry = json.load(f)
        os.unlink(box)
    except (OSError, ValueError) as e:
        return told(False, f"받은 값을 못 읽었다 — {type(e).__name__}")
    if (lock := _hold(key)) is None:
        return told(True, BUSY, skip=True)
    with lock:
        bad = load()
        known = JOBS.get(key)
        if known is None:
            return told(False, "이 PC 가 모르는 잡이다" + (f"({' · '.join(bad)})" if bad else ""))
        signal.signal(signal.SIGALRM, _ring)
        signal.setitimer(signal.ITIMER_REAL, known.wall)
        land = None
        try:
            ok, detail, *more = known.far(carry)
            if more and len(json.dumps(more[0])) > LAND_MAX:
                ok, detail = False, f"관제소에 넘길 값이 너무 크다 — {detail}"
            elif more:
                land = more[0]
        except _Late:
            ok, detail = False, f"{known.wall}초 안에 안 끝나 끊었다"
        except Exception as e:  # noqa: BLE001 — 까닭은 이력으로 간다
            ok, detail = False, f"{type(e).__name__}: {e}"
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        return told(ok, detail, land=land)


def main(argv):
    if len(argv) == 3 and argv[0] == "run":
        return run(argv[1], argv[2])
    print("쓰는 법: farjobs.py run <잡> <번호>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    # 몸통의 모듈이 `import farjobs` 로 등록한다 — 같은 등록부를 보게 한다
    sys.modules["farjobs"] = sys.modules[__name__]
    sys.exit(main(sys.argv[1:]))
