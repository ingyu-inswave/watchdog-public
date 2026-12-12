"""상태 파일 + 전이 판정. 전이(ok<->fail)일 때만 이벤트 문자열을 반환한다."""
import json
import os


def load(path):
    """상태 dict. 없거나 못 읽거나 **객체가 아닌 JSON**(`["a"]`·`null`)이면 `{}`.

    호출자는 전부 `.get` 으로 읽는다 — 객체가 아닌 값을 그대로 넘기면 깨진 파일
    하나가 tick 마다 AttributeError 를 낸다(#430). 못 읽는 JSON 과 같은 취급이다."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def transition(stateobj, name, ok, now):
    """stateobj를 제자리 갱신. 반환: 'to_fail'/'to_ok'(전이) 또는 None(무변화).

    최초 관측이 ok면 이벤트 없음(정상 기준선), 최초가 fail이면 'to_fail'."""
    new_status = "ok" if ok else "fail"
    prev = stateobj.get(name)
    if prev is None:
        stateobj[name] = {"status": new_status, "since": now}
        return "to_fail" if not ok else None
    if prev["status"] == new_status:
        return None
    stateobj[name] = {"status": new_status, "since": now}
    return "to_ok" if ok else "to_fail"


def confirm(stateobj, name, ok, need=2):
    """같은 관찰이 `need` 번 이어졌을 때만 그 값을 돌려준다(아니면 None). 엎치락뒤치락하는 관찰은 셈을 새로 연다.

    부르는 쪽은 None 이면 `transition` 을 부르지 않는다 — 한 번 튄 값이 알림이 되지 않게 하는 층이다.
    셈은 `stateobj["_streak"][name] = {"ok", "n"}` 에 둔다(`n` 은 `need` 에서 멈춘다)."""
    ok = bool(ok)
    streaks = stateobj.setdefault("_streak", {})
    prev = streaks.get(name)
    same = isinstance(prev, dict) and prev.get("ok") is ok and isinstance(prev.get("n"), int)
    n = prev["n"] + 1 if same else 1
    streaks[name] = {"ok": ok, "n": min(n, need)}
    return ok if n >= need else None


def forget(stateobj, names):
    """그 이름들의 전이 칸과 `confirm` 셈 칸을 지운다."""
    streaks = stateobj.get("_streak")
    for name in names:
        stateobj.pop(name, None)
        if isinstance(streaks, dict):
            streaks.pop(name, None)
