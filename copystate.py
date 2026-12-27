"""사본 상태 파일(이슈 #20676) — 보내는 쪽(`consolecopy.py`)이 쓰고, 설정·PC 화면과 점검(`selfcheck`)이 `status()` 로 읽는다.

화면과 5분 tick 이 부르므로 `wdhome` 밖의 관제소 모듈을 싣지 않는다. 시각은 모두 epoch 초다.
이력(`first_begin`·`ok_at`·회차)은 PC 하나 몫이라 PC 가 바뀌면 처음부터다. 비밀값을 놓은 기록은 PC 마다 따로 남는다.
파일이 깨졌으면 「이력 없음」과 가른다 — 같이 치면 점검이 초록으로 선다."""
import contextlib
import fcntl
import json
import os
import tempfile

import wdhome

LATE_S = 40 * 60            # 마지막으로 다 된 사본이 이보다 묵으면 늦음. 안전 막이라 설정이 아니다
FIRST_LATE_S = 6 * 3600     # 첫 사본은 수십 GB 라 이만큼 봐 준다


def path():
    return wdhome.path("console-copy", "state.json")


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _sane(d):
    if not isinstance(d, dict):
        return False
    if any(d.get(k) is not None and not _num(d[k]) for k in ("first_begin", "ok_at")):
        return False
    if any(d.get(k) is not None and not isinstance(d[k], dict) for k in ("run", "last", "secrets")):
        return False
    run = d.get("run")
    return run is None or (_num(run.get("started")) and isinstance(run.get("steps"), list))


def _load():
    """(사전, 깨졌나). 파일이 없으면 ({}, False)."""
    try:
        with open(path(), encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}, False
    except (OSError, ValueError):
        return {}, True
    return (d, False) if _sane(d) else ({}, True)


@contextlib.contextmanager
def _edit():
    """읽고 고쳐 바꿔 끼운다. 회차와 `--secrets` 가 다른 프로세스라 잠근다."""
    target = path()
    os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
    with open(target + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        d, broken = _load()
        if broken:                          # 새로 쓰되 잃은 것을 적는다 — 「이력 없음」으로 두면 늦은 사본이 초록이 된다
            d = {"first_begin": 0, "secrets_lost": True}
        yield d
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, target)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)


def _proc_start(pid):
    """살아 있는 프로세스의 시작 때(`/proc/<pid>/stat` 22번째 칸), 없거나 좀비면 None. pid 가 다시 쓰인 것을 가른다."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            raw = f.read()
        rest = raw[raw.rfind(b")") + 2:].split()
        return None if rest[0] in (b"Z", b"X") else rest[19].decode()
    except (OSError, ValueError, TypeError, IndexError):
        return None


def _turn_to(d, pc, now):
    """이력을 `pc` 의 것으로 — PC 가 바뀌었으면 비운다. 깨진 파일을 새로 쓴 사전(`pc` 가 없다)의 `first_begin` 0 은 남긴다."""
    if d.get("pc") != pc:
        for k in ("first_begin", "ok_at", "run", "last") if "pc" in d else ():
            d.pop(k, None)
        d["pc"] = pc
    d.setdefault("first_begin", now)


def chosen(pc, now):
    """점검(`selfcheck`)이 부른다 — 고른 PC 를 처음 본 때를 적는다. 회차가 한 번도 안 열려도(배치 잡이 꺼짐) 여섯 시간 뒤에는 늦음이다."""
    d, broken = _load()
    if not broken and (d.get("pc") != pc or d.get("first_begin") is None):
        with _edit() as d:
            _turn_to(d, pc, now)


def watched(pc, on):
    """사본 PC 가 말한 감시 타이머(`copywatch`)의 있음. 말하지 않는 옛 짝이면 None 이다."""
    with _edit() as d:
        d["watch"] = {"pc": pc, "on": on}


def begin(pc, now):
    """`pc` 로 보내는 회차 하나를 연다. 부른 프로세스가 그 회차다 — 그 프로세스가 죽으면 「도는 중」이 아니다."""
    with _edit() as d:
        _turn_to(d, pc, now)
        d["run"] = {"started": now, "pid": os.getpid(), "start": _proc_start(os.getpid()), "finished": None,
                    "ok": None, "error": "", "steps": []}


def step(name, ok, now, secs=None, err="", bytes_=None):
    """도는 회차의 걸음 하나. 같은 이름이면 갈아 끼운다."""
    with _edit() as d:
        run = d.get("run")
        if run:
            row = {"name": name, "ok": bool(ok), "at": now, "secs": secs, "err": err, "bytes": bytes_}
            run["steps"] = [s for s in run["steps"] if s.get("name") != name] + [row]


def _line(*parts):
    """빈 것을 빼고 한 줄로."""
    return " · ".join(t for t in (" ".join(str(p).split()) for p in parts) if t)


def _failed(run):
    return [f"{s.get('name')}: {s.get('err') or '까닭 모름'}" for s in run["steps"] if not s.get("ok")]


def finish(now, ok, error=""):
    """도는 회차를 닫는다. 다 됐을 때(`ok`)만 `ok_at` 을 새로 적는다. `error` 는 걸음에 안 담기는 까닭이다."""
    with _edit() as d:
        run = d.get("run")
        if not run:
            return
        line = "" if ok else (_line(error, *_failed(run)) or "까닭 모름")
        run.update(finished=now, ok=bool(ok), error=line)
        d["last"] = {"finished": now, "ok": bool(ok), "error": line}
        if ok:
            d["ok_at"] = now


def secrets(pc, stamps, now):
    """`pc` 에 지금 놓여 있는 비밀값의 `{이름: 도장(크기·mtime)}`. 값은 담지 않는다."""
    with _edit() as d:
        d.setdefault("secrets", {})[pc] = {"at": now, "stamps": dict(stamps)}
        d.pop("secrets_lost", None)


def status(pc, now):
    """`pc`(설정 `copy.pc`, 빈 글이면 끔)의 상태. `secrets` 는 `{이름: 도장}` 이고 한 번도 안 놓았으면 None 이다.
    `watch` 는 그 PC 에 감시 타이머가 있나이고 모르면 None 이다.
    `secrets_lost` 는 상태 파일이 깨져 무엇을 놓았는지 모른다는 표지다."""
    pc = pc or ""
    out = {"pc": pc, "on": bool(pc), "ok_at": None, "started": None, "running": False, "first": True, "late": False,
           "error": "", "steps": [], "secrets": None, "secrets_lost": False, "watch": None}
    if not pc:
        return out
    d, broken = _load()
    if broken:
        out.update(late=True, secrets_lost=True, error=f"상태 파일을 못 읽었다 — {path()}")
        return out
    out["secrets_lost"] = bool(d.get("secrets_lost"))
    placed = (d.get("secrets") or {}).get(pc)
    if isinstance(placed, dict):
        out["secrets"] = placed.get("stamps")
    if isinstance(d.get("watch"), dict) and d["watch"].get("pc") == pc:
        out["watch"] = d["watch"].get("on")
    if d.get("pc") != pc:
        return out
    run, last, ok_at = d.get("run"), d.get("last") or {}, d.get("ok_at")
    out.update(ok_at=ok_at, first=ok_at is None)
    before = "" if last.get("ok", True) else last.get("error", "")
    if run:
        running = run.get("finished") is None and run.get("start") is not None and _proc_start(run.get("pid")) == run["start"]
        out.update(started=run["started"], running=running, steps=run["steps"])
        if run.get("finished") is not None:
            out["error"] = run.get("error", "")
        elif running:
            out["error"] = _line(*_failed(run)) or before
        else:
            out["error"] = _line(*_failed(run), "지난 회차가 끝나지 않고 끊겼다")
    else:
        out["error"] = before
    if ok_at is not None:
        out["late"] = now - ok_at > LATE_S
    else:
        began = d.get("first_begin")
        out["late"] = (began is not None and now - began > FIRST_LATE_S) or not last.get("ok", True)
    return out
