"""relaylate — 관제소에 못 적은 이어달리기 기록(이슈 #20676). 새 세대는 이미 떴으니 버리면 아무 이슈에도 안 묶인 채 일하고, 관제소는 쉬는 옛 세대를 끄고
셋째를 띄운다. 그래서 `bin/relay-guard relay` 가 보내기 **앞에서** `run/relay-late/` 에 적고, 관제소가 답하면 지운다.

다시 보내는 것은 `relay-guard late` 하나이고(오래된 것부터, 한 번에 하나) 부르는 자리는 셋이다: 훅의 문(`code-inbox-gate.sh`), 관제소 명령
(`config.cli_request`), 다리가 다시 이어질 때의 부탁의 자식(`errand.serve` — 관제소가 이 PC 에 일을 시킬 수 있기 앞이다). 앞의 둘은 폴더가 있나만
본다 — 남은 것이 없으면 폴더도 없다. 관제소는 같은 기록을 두 번 받아도 한 번 적는다(`issues._relay_record`).

사흘이 넘었거나 관제소가 거절한 것은 까닭을 `relay.log` 와 표준 오류에 한 줄 남기고 버린다. 적다 만 `.tmp` 는 기록이 아니다 — `TMP_SEC` 이
지나면 `flush` 가 치운다."""
import contextlib
import fcntl
import json
import os
import subprocess
import sys
import time

import wdhome

KEEP_SEC = 3 * 86400
TMP_SEC = 60                # 이보다 새 `.tmp` 는 지금 적는 중일 수 있다 — 적는 프로세스는 20초(`lib/relay.py` 의 `GUARD_TIMEOUT_SEC`)에 끊긴다
REFUSED = (400, 409, 422)   # 다시 보내도 같은 답이다(422 는 비밀값 문, 이슈 #20765). 토큰이나 주소가 틀린 답(401·403·404)과 5xx 는 고쳐질 수 있어 남긴다


def folder():
    return wdhome.path("run", "relay-late")


def waiting(old=None):
    """남은 기록이 있나, `old` 를 주면 그 옛 세대의 것이 있나. 폴더를 못 읽으면 모른다(None)."""
    try:
        names = os.listdir(folder())
    except FileNotFoundError:
        return False
    except OSError:
        return None
    end = ".json" if old is None else f"-{old[:8]}.json"
    return any(n.endswith(end) for n in names)


@contextlib.contextmanager
def sole(wait=0):
    """보내는 것은 하나뿐이다 → 잡았나. `wait` 초까지 기다린다."""
    path = wdhome.path("run", "relay-late.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    until = time.monotonic() + wait
    with open(path, "a") as f:
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    yield False
                    return
                time.sleep(0.1)
        yield True


def put(iid, form):
    """기록 하나를 적는다 → 파일 자리."""
    os.makedirs(folder(), mode=0o700, exist_ok=True)
    path = os.path.join(folder(), f"{time.time_ns():020d}-{form['old_id8'][:8]}.json")
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"iid": iid, "form": form, "at": time.time()}, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(path + ".tmp")
        with contextlib.suppress(OSError):
            os.rmdir(folder())
        raise
    return path


def drop(path, why=""):
    """끝난 기록을 지운다. 못 적고 버리는 것이면 까닭(`why`)을 남긴다."""
    if why:
        line = f"LATE-DROPPED {os.path.basename(path)} {why}"
        print(f"relay-guard: {line}", file=sys.stderr)
        note(line)
    with contextlib.suppress(OSError):
        os.unlink(path)
    with contextlib.suppress(OSError):
        os.rmdir(folder())


def note(line):
    """`lib/relay.py` 의 로그(`LOG_PATH`)와 같은 파일에 한 줄."""
    path = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "watchdog", "relay.log")
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")


def flush(send):
    """남은 것을 오래된 것부터 `send(이슈, 폼)` → `(코드, 글)` 로 보낸다 → 다 비웠나. 닿지 않으면(`send` 가 None) 거기서 멈춘다 — 뒤의 것도 같다."""
    try:
        names = sorted(os.listdir(folder()))
    except OSError:
        return True
    for name in names:
        if name.endswith(".tmp"):
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(os.path.join(folder(), name)) > TMP_SEC:
                    os.unlink(os.path.join(folder(), name))
    for name in (n for n in names if n.endswith(".json")):
        path = os.path.join(folder(), name)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            iid, form, at = int(d["iid"]), dict(d["form"]), float(d["at"])
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError) as e:
            drop(path, f"못 읽었다({e.__class__.__name__})")
            continue
        who = f"old={form.get('old_id8')} new={form.get('new_id8')} #{iid}"
        if time.time() - at > KEEP_SEC:
            drop(path, f"{who} — 사흘 동안 관제소에 못 적었다")
            continue
        got = send(iid, form)
        if got is None:
            return False
        code, said = got
        if code == 200:
            drop(path)
            note(f"LATE-RECORDED {who}")
        elif code in REFUSED:
            drop(path, f"{who} — 관제소가 거절했다: {said}")
        else:
            return False
    with contextlib.suppress(OSError):
        os.rmdir(folder())
    return True


def command():
    """다시 보내기를 부르는 명령. 배포 사본에는 `bin/` 이 없어 제 폴더가 아니라 관제소 명령의 자리(`config.CLI_BIN`)에서 찾는다."""
    import config               # 함수 안 — config 가 이 모듈을 싣는다
    return [sys.executable, os.path.join(os.path.expanduser(config.CLI_BIN), "relay-guard"), "late"]


def kick():
    """폴더가 있으면(남은 기록이나 적다 만 것) 다시 보내기를 떼어 놓고 띄운다 — 부른 쪽을 안 기다리게 한다."""
    if os.path.isdir(folder()):
        with contextlib.suppress(OSError):
            subprocess.Popen(command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
