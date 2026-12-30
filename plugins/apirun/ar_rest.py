"""곳의 쉼(이슈 #20731, 설계서 5.5) — 모델 부름이 세 번 내리 지면(`ar_relay`) 그 곳을 `REST_SEC` 동안 쉬게 한다.

상태는 `ar_conf.root("rest.json")` 하나이고 세션의 감독들, 짧은 부름, 콘솔이 함께 읽는다. 고치는 일은 잠금 아래에서만 하고 임시 이름으로 쓴 뒤
바꿔 끼운다(`edit`). 그래서 여러 세션이 한꺼번에 져도 쉼을 적는 쪽은 하나이고, 알림은 그 하나가 낸다. 쉼이 끝난 뒤의 첫 성공이 적은 것을 지운다.
"""
import contextlib
import fcntl
import json
import os
import sys
import tempfile
import time

import ar_conf

REST_SEC = 600
clock = time.time               # 시험이 시계를 간다
_WHY_MAX = 200


def noted(name):
    """`<name>.json` 의 표. 없거나 깨졌으면 빈 표다."""
    try:
        with open(ar_conf.root(name + ".json"), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


@contextlib.contextmanager
def edit(name):
    """`<name>.json` 을 잠근 채 읽고 고친다. 바뀌었을 때만 쓴다. 안에서 던지면 안 쓴다."""
    os.makedirs(ar_conf.root(), mode=0o700, exist_ok=True)
    with open(ar_conf.root(name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)            # 닫히면 풀린다
        d = noted(name)
        was = json.dumps(d)
        yield d
        if json.dumps(d) == was:
            return
        fd, tmp = tempfile.mkstemp(dir=ar_conf.root(), prefix=".new-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, ar_conf.root(name + ".json"))
        except BaseException:
            os.unlink(tmp)
            raise


def _entry(d, name):
    """곳 하나의 (끝나는 때, 까닭). 적힌 것이 없거나 꼴이 다르면 (0.0, "")."""
    e = d.get(name)
    until = e.get("until") if isinstance(e, dict) else None
    if isinstance(until, bool) or not isinstance(until, (int, float)):
        return 0.0, ""
    return float(until), str(e.get("why") or "")


def resting(name, now=None):
    """곳 `name` 의 쉼이 끝나는 때(epoch 초). 안 쉬면 0.0. `now` 는 지금(epoch 초)이고 안 주면 시계를 본다. 이 머신의 파일만 읽는다."""
    until = _entry(noted("rest"), name)[0]
    return until if until > (clock() if now is None else now) else 0.0


def why(name, now=None):
    """그 곳을 지금 안 부르는 까닭, 안 쉬면 빈 글."""
    until, lost = _entry(noted("rest"), name)
    if until <= (clock() if now is None else now):
        return ""
    return f"API 서버 「{name}」 이 {time.strftime('%H:%M', time.localtime(until))}까지 쉰다. 부름이 잇달아 졌다" + (f" — {lost}" if lost else "")


def start(name, lost, now=None):
    """그 곳을 쉬게 하고 사람에게 알린다 → 내가 쉬게 했나. 이미 쉬는 중이면 아무것도 하지 않는다. 상태를 못 적으면 `OSError` 다."""
    now = clock() if now is None else now
    with edit("rest") as d:
        if _entry(d, name)[0] > now:
            return False
        d[name] = {"until": now + REST_SEC, "why": lost[:_WHY_MAX]}
    tell("⛔ API 서버가 답하지 않아 잠시 쉰다", why(name, now), f"「{name}」 을 {REST_SEC // 60}분 쉰다", dedup=f"api_rest:{name}:{int(now)}")
    return True


def ok(name, now=None):
    """그 곳의 부름이 됐다. 끝난 쉼이 적혀 있으면 지운다. 쉬는 중에 끝난 것은 쉬기 전에 이은 연결이라 쉼을 풀지 않는다."""
    now = clock() if now is None else now
    if not 0 < _entry(noted("rest"), name)[0] <= now:
        return
    with contextlib.suppress(OSError), edit("rest") as d:
        if 0 < _entry(d, name)[0] <= now:
            del d[name]


def tell(title, body, gist, *, dedup, path="/infra/api"):
    """관제소 전체의 까닭을 사람에게 알린다(누르면 `path`) → 알림을 남겼나. 못 알려도 부른 일은 그대로다."""
    try:
        import config
        import notify
        notify.emit("launch_blocked", title, body=body, url=config.OPS_SVC_BASE + path, prio=4, tags=["no_entry"], dedup=dedup,
                    lane="alert", about="API 모델", gist=gist)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[apirun] 알림을 못 보냈다({type(e).__name__}) — {title}", file=sys.stderr, flush=True)
        return False
