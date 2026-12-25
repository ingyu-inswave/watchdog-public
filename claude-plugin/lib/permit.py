"""작업 허가 — 관제소와 끊긴 작업자 PC 의 배경 세션을 다음 도구 앞에서 붙든다(이슈 #20676 판 4, 설계 9.1).

허가 파일 `<WATCHDOG_HOME 또는 ~/.watchdog>/run/work-permit` 은 한 줄 「<부팅 번호> <부팅 뒤 초>」다. 작업자의 짝이 5초마다 관제소에
묻고, 답이 오면 **물은 때**를 적는다. 때와 지금은 둘 다 `/proc/uptime` 으로 잰다 — 벽시계가 바뀌거나 답이 늦어도 허가가 안 늘어난다.
`time.clock_gettime` 을 안 쓰는 까닭은 셸의 앞 문(`hooks/session-stop-gate.sh`)과 같은 값을 봐야 해서다.

- 파일이 없으면 허가를 안 보는 PC 다(한 PC, 관제소 PC). 지나간다.
- 9분(`FRESH_SEC`) 안의 것이면 살아 있다. 묵었거나, 다른 부팅의 것이거나, 앞날이거나, 못 읽으면 묵은 것이다.
- 셋째 낱말이 `watch` 면 재기만 한다. 묵었을 때 `run/permit-miss.jsonl` 에 적고 지나간다. 다리를 관제소 PC 안에서 켠 때라 주인을 안 본다.
- 묵었는데 이 PC 가 관제소 PC 면 없는 것으로 친다. 관제소를 옮기다 죽으면 허가가 남는데, 새로 적을 이가 없어 저절로 풀리지 않는다.

부르는 쪽은 배경 세션(env `CLAUDE_JOB_DIR`)인지 먼저 본다.
"""
import fcntl
import json
import os
import re
import time

import wdtree

NAME = os.path.join("run", "work-permit")
OWNER = "owner.json"
MISS = os.path.join("run", "permit-miss.jsonl")
FRESH_SEC = 540                     # 셸의 앞 문도 이 수를 따로 든다
HOLD_SEC = 3 * 24 * 3600 - 600      # 훅 시한(`hooks.json` 259200초)보다 짧게 — 시한에 죽으면 도구가 그냥 돈다
POLL_SEC = 1.0
MISS_MAX = 256 * 1024               # 넘으면 옛 절반을 버린다

NONE, FRESH, WATCH, LATE = "none", "fresh", "watch", "late"             # `look` 의 갈래
PASS, WAITED, STOPPED, HELD = "pass", "waited", "stopped", "held"       # `wait` 의 끝
_NUM = re.compile(r"[0-9]{1,12}")


def _first(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.readline().split()


def on_console():
    """이 PC 가 관제소 PC 인가 — `owner.state().here` 와 같은 답이다(시험이 맞춘다). 파일이 있는데 못 읽으면 「모른다」이고 거짓이다."""
    path = os.path.join(wdtree.wd_home(), OWNER)
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return not os.path.islink(path)         # 가리키는 곳이 없는 링크는 놓으려던 파일이다
    except (OSError, ValueError, RecursionError):
        return False
    return (isinstance(d, dict) and d.get("here") is True and type(d.get("gen")) is int and d["gen"] >= 0
            and isinstance(d.get("owner"), str))


def look():
    """허가 → (갈래, 묵은 초, 허가의 글). 묵은 초를 못 재면 None 이다."""
    try:
        got = _first(os.path.join(wdtree.wd_home(), NAME))
    except (FileNotFoundError, NotADirectoryError):
        return NONE, None, ""
    except OSError:
        got = []
    boot, at, mode = (got + ["", "", ""])[:3]
    age = None
    try:
        if boot and boot == _first("/proc/sys/kernel/random/boot_id")[0] and _NUM.fullmatch(at):
            age = int(_first("/proc/uptime")[0].split(".")[0]) - int(at)
    except (OSError, IndexError, ValueError):
        pass
    if age is not None and 0 <= age < FRESH_SEC:
        kind = FRESH
    elif mode == "watch":
        kind = WATCH
    else:
        kind = NONE if on_console() else LATE
    return kind, age, f"{boot} {at}".strip()


def _note(sid, tool, age, mark):
    """멈췄을 자리 한 줄 — 한 번 끊긴 동안(허가의 글이 그대로인 동안) 세션마다 하나. 못 적어도 세션을 막지 않는다."""
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "sid": str(sid)[:64], "tool": str(tool)[:120], "age": age, "permit": mark[:64]}
    try:
        fd = os.open(os.path.join(wdtree.wd_home(), MISS), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
        with open(fd, "r+b") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)       # 남이 쓰는 중이면 이 호출은 거른다 — 다음 호출이 적는다
            lines = f.read().splitlines(keepends=True)
            for line in reversed(lines):
                try:
                    old = json.loads(line)
                    if old["sid"] == row["sid"]:
                        if old["permit"] == row["permit"]:
                            return
                        break
                except (ValueError, KeyError, TypeError):
                    continue
            new = (json.dumps(row, ensure_ascii=False) + "\n").encode()
            if sum(map(len, lines)) + len(new) > MISS_MAX:
                f.seek(0)
                f.truncate()
                f.writelines(lines[len(lines) // 2:])
            f.write(new)
    except OSError:
        pass


def wait(sid="", tool="", limit=HOLD_SEC, stop=None, tick=time.monotonic, sleep=time.sleep):
    """허가가 살아날 때까지 1초마다 본다. `PASS` 안 기다렸다, `WAITED` 기다린 뒤 풀렸다, `STOPPED` 는 `stop()` 이 참,
    `HELD` 는 `limit` 초까지 안 풀렸다. `tick` 은 훅 시한을 재는 하네스와 같은 시계(잔 동안을 안 센다)다."""
    start, waited = tick(), False
    while True:
        kind, age, mark = look()
        if kind == WATCH:
            _note(sid, tool, age, mark)
        if kind != LATE:
            return WAITED if waited else PASS
        if tick() - start >= limit:
            return HELD
        if stop is not None and stop():
            return STOPPED
        sleep(POLL_SEC)
        waited = True
