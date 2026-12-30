#!/usr/bin/env python3
"""보관 현황에서 비우기(이슈 #20485 6-2) — 목록 파일·기록 파일·자식 유닛과 `ops` 두 동작의 몸통.

흐름은 둘이다. 화면(`retention_clean_page`)은 이 모듈이 쓴 파일을 읽기만 한다.

- 재기(`retention-plan`, soft): 콘솔이 목록 파일(`planning`)을 쓰고 재기 자식 유닛을 띄운다. 자식(`run_plan`)이 자리
  실행기의 `clean["plan"]` 을 불러 진행을 1초 넘게 걸러 적고, 끝나면 큰 순으로 `CLEAN_LIST_MAX` 줄까지 잘라 `ready` 로
  바꿔 쓴다. 재기는 아무것도 지우지 않는다.
- 지우기(`retention-clean`, hard): 콘솔이 기록 파일을 잠근 채 번호를 잡고 시작 줄을 쓴 뒤 목록을 `used` 로 바꾸고,
  잠금을 놓고 지우기 자식 유닛을 띄운다. 자식(`run_apply`)이 실행기의 `clean["apply"]` 로 항목마다 기준을 다시 재
  지우고, 항목 줄과 끝 줄을 덧붙인다. 끝 줄 없이 유닛이 사라지면 「중간에 멈춤」이다.

자리:
- 목록 `RETENTION_DIR/clean/<목록 id>.json`(id 는 `<키>-<YYYYMMDD-HHMMSS>-<16진 4자>`). 같은 폴더 임시 파일 +
  `os.replace` 로 바꿔 쓴다. 10분은 `ready_at` 부터 읽을 때 센다(파일을 고치지 않는다). 하루 지난 목록 파일은 새 재기
  자식이 지운다 — 그 폴더 밖은 건드리지 않는다.
- 기록 `RETENTION_DIR/clean.jsonl`(덧붙이기만, `LOG_MAX_BYTES` 를 넘으면 `.1` 한 벌로 민다). 줄은 시작·항목·끝 셋이고
  번호 `no` 는 두 벌의 마지막 번호 + 1 이다.
- 자식 유닛 출력 `RETENTION_DIR/clean.log`.

옮기는 자리(이슈 #20588): 자리의 `clean_verb`·`clean_to` 를 목록 파일과 기록 시작 줄에 옮겨 적고, 화면과 까닭 글은 그 줄만 읽는다
(`wording`·`move_of`) — 플러그인을 끄거나 날수를 바꿔도 옛 기록의 말이 바뀌지 않는다. 두 칸이 없는 옛 줄은 「지우기」다. 파일·상태·
유닛은 두 갈래가 같고, 옮긴 폴더의 자리는 항목 줄 `removed` 의 `why` 로 온다.

사람이 고를 때만 지우는 자리(이슈 #20846, `clean_hand`): 정리 잡이 없어 잡이 켜졌는지도 다음 때도 보지 않는다. 고르기는 거꾸로다 —
아무것도 안 고른 채 시작한다. 숨은 `skip` 이 비었거나 아예 없으면 **모두 뺀 것**이고(콘솔의 `parse_qs` 가 빈 값을 버려 둘은 가를 수
없다), 모두 고른 것은 `SKIP_NONE` 낱말로 온다. 항목의 `needs`(함께 골라야 할 키)가 안 채워진 고르기는 돌지 않는다. `clean_hand` 와
항목의 `parts` 는 목록 파일과 기록 시작 줄에 옮겨 적고, 화면은 그 줄만 읽는다. 칸이 없는 옛 줄은 손 자리가 아니다.

안전 상수는 코드 상수다(설정 항목이 아니다 — 풀면 막으려던 사고가 돌아온다). 시험은 진짜 유닛을 띄우지 않는다:
`SPAWN` 을 대역으로 바꾸고, `_systemd_run` 은 pytest 안이면 `wdhome.LiveStateInTest` 를 던진다.
"""
import datetime as _dt
import fcntl
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.modules.setdefault("retention_clean", sys.modules[__name__])

import config
import retention
import wdhome

# ── 안전 상수(설정 항목이 아니다) ──────────────────────────────────────
CLEAN_LIST_TTL_SEC = 600          # 목록을 잰 뒤 이만큼 지나면 그 목록으로 지우지 않는다
CLEAN_LIST_MAX = 100              # 한 목록의 지울 줄 상한 — 넘친 몫은 `over` 로만 센다
PLAN_BUDGET_SEC = 300             # 재기 시간 상한(실행기 `budget_sec`)
PLAN_GRACE_SEC = 60               # 상한 뒤 이만큼 더 지나도 `planning` 이면 멈춘 것으로 읽는다
SKIP_NONE = "none"                # 「뺀 것 없음」 — 손 자리에서 빈 `skip` 은 「모두 뺌」이라 모두 고른 것은 낱말로 온다
CLEAN_POLL_SEC = 2                # 재는 중·지우는 중 화면이 다시 읽는 간격
LOG_MAX_BYTES = 5_000_000         # 기록 파일 한 벌 상한(tmpsweep 과 같은 값)
LIST_KEEP_SEC = 86400             # 목록 파일을 남기는 시간

LIST_ID_RE = re.compile(r"[a-z][a-z0-9_-]*-\d{8}-\d{6}-[0-9a-f]{4}")
_ID_TAIL = len("-YYYYMMDD-HHMMSS-abcd")
FORWARD_ENV = ("WATCHDOG_TRACKER_DB", "WATCHDOG_SITE", "WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS", "WATCHDOG_HOME",
               "WATCHDOG_RETENTION_DIR", "WATCHDOG_CLAUDE_JOBS", "WATCHDOG_CLAUDE_JOBS_ARCHIVE",
               "WATCHDOG_TMP_SWEEP_ROOT", "WATCHDOG_JOBS_TMP_SWEEP_LOCK", "CLAUDE_CONFIG_DIR")
LIST_PATH = "/retention/clean/"
RECORD_PATH = "/retention/cleaned/"
_COUNT_KEYS = ("removed", "removed_bytes", "gone", "kept", "failed", "failed_bytes")


# ── 자리 ──────────────────────────────────────────────────────────────

def list_dir():
    return os.path.join(config.RETENTION_DIR, "clean")


def log_path():
    return os.path.join(config.RETENTION_DIR, "clean.jsonl")


def _out_log():
    return os.path.join(config.RETENTION_DIR, "clean.log")


def _iso(epoch):
    """로컬 naive ISO 글(초까지) — tmpsweep 기록의 `at` 과 같은 꼴."""
    return _dt.datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def list_href(key, list_id):
    return f"{LIST_PATH}{key}/{list_id}"


def record_href(no):
    return f"{RECORD_PATH}{int(no)}"


# ── 지우기·옮기기 글 ───────────────────────────────────────────────────

_MOVE_SYLLABLE = {"우": "기", "울": "길", "운": "긴", "움": "김", "웠": "겼"}


def is_move(line):
    """자리·목록 문서·기록 시작 줄이 옮기는 쪽인가 — 칸이 없거나 깨졌으면 아니다."""
    return (line or {}).get("clean_verb") == retention.CLEAN_MOVE


def wording(line):
    """그 줄의 말로 글을 내는 함수. 코드에는 지우는 자리의 글을 적고, 옮기는 줄이면 「지우다」의 활용꼴을 「옮기다」로 바꿔 낸다
    (「지울 것」 → 「옮길 것」). 지우는 줄에서는 받은 글 그대로다.

    **코드에 적힌 글에만 쓴다** — 이슈 제목·까닭처럼 밖에서 온 글을 넣으면 남의 말이 바뀐다. HDD 사본을 「지운다」는 글도 넣지 않는다."""
    if not is_move(line):
        return lambda text: text
    return lambda text: re.sub("지([우울운움웠])", lambda m: "옮" + _MOVE_SYLLABLE[m.group(1)], text)


def move_of(line, at):
    """옮기는 줄의 받는 곳 `{"name", "root", "due", "least"}` 또는 None — `due` 는 되찾을 수 있는 마지막 날, `least` 는 자리가 모자라도
    지키는 마지막 날(`date`)이고 `at`(epoch 초)의 날짜부터 센다. 지우는 줄이거나 칸·때가 깨졌으면 None 이다(화면은 그 글만 뺀다)."""
    if not is_move(line) or at is None:
        return None
    try:
        to = retention.check_clean_to(line.get("clean_to"))
        day = _dt.datetime.fromtimestamp(at).date()
        return {"name": to["name"], "root": to["root"], "due": day + _dt.timedelta(days=to["days"]),
                "least": day + _dt.timedelta(days=to["min_days"])}
    except (ValueError, OverflowError, OSError):
        return None


def record_move(start):
    """기록 시작 줄의 `move_of` — 옮기기 시작한 날부터 센다."""
    return move_of(start, _started_epoch(start))


def _verb_fields(line):
    return {"clean_verb": line.get("clean_verb") or retention.CLEAN_DELETE, "clean_to": line.get("clean_to"),
            "clean_hand": line.get("clean_hand") or {}}


# ── 검증(ops params) ──────────────────────────────────────────────────

def valid_key(raw):
    """자리의 키. 다른 PC 의 자리는 `<PC>:<키>` 다(`retention_far`)."""
    s = str(raw or "")
    if not retention.KEY_RE.fullmatch(s) and not (":" in s and _far(s)[0]):
        raise ValueError(f"자리 키 꼴이 아니다: {s!r}")
    return s


def _far(key):
    """→ `(PC, 키)`. 이 PC 의 자리면 PC 가 빈 글이다."""
    if ":" not in key:
        return "", key
    import retention_far
    return retention_far.split(key)


def valid_list(raw):
    s = str(raw or "")
    if not LIST_ID_RE.fullmatch(s):
        raise ValueError(f"목록 id 꼴이 아니다: {s!r}")
    return s


class _NoneSkipped(tuple):
    """`SKIP_NONE` 으로 온 빈 고르기 — 빈 튜플과 같지만, 손 자리에서 `()`(값이 없었다)와 갈린다."""


def parse_skip(raw):
    """뺀 줄 번호 글 「1,4,7」 → 오름차순 튜플. 빈 글은 `()`, `SKIP_NONE` 은 `_NoneSkipped()`. 정수가 아님·음수·겹침·
    `CLEAN_LIST_MAX` 이상은 ValueError."""
    s = str(raw or "").strip()
    if s == SKIP_NONE:
        return _NoneSkipped()
    if not s:
        return ()
    out = []
    for part in s.split(","):
        p = part.strip()
        if not p.isdecimal():
            raise ValueError(f"뺀 줄 번호가 0 이상 정수가 아니다: {p!r}")
        n = int(p)
        if n >= CLEAN_LIST_MAX:
            raise ValueError(f"뺀 줄 번호가 {CLEAN_LIST_MAX} 이상이다: {n}")
        if n in out:
            raise ValueError(f"뺀 줄 번호가 겹친다: {n}")
        out.append(n)
    return tuple(sorted(out))


def key_of_list(list_id):
    return list_id[:-_ID_TAIL]


# ── 목록 파일 ─────────────────────────────────────────────────────────

def new_list_id(key, now):
    return f"{valid_key(key)}-{_dt.datetime.fromtimestamp(now).strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"


def _list_file(list_id):
    return os.path.join(list_dir(), f"{list_id}.json")


def read_list(list_id):
    """목록 문서 또는 None(꼴이 틀린 id·없음·깨짐)."""
    if not (isinstance(list_id, str) and LIST_ID_RE.fullmatch(list_id)):
        return None
    try:
        with open(_list_file(list_id), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("id") == list_id else None


def write_list(doc):
    """같은 폴더 임시 파일에 쓰고 `os.replace` — 읽는 쪽은 옛 것 아니면 새 것만 본다."""
    list_id = valid_list(doc.get("id"))
    d = list_dir()
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{list_id}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        os.replace(tmp, _list_file(list_id))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def list_view(doc, now):
    """`planning`·`ready`·`expired`·`used`·`failed` — 지남과 멈춤은 읽을 때 센다(GET 은 `systemctl` 을 부르지 않는다)."""
    st = doc.get("status")
    if st == "used":
        return "used"
    if st == "failed":
        return "failed"
    if st == "planning":
        started = doc.get("started_at") or 0
        return "failed" if now > started + PLAN_BUDGET_SEC + PLAN_GRACE_SEC else "planning"
    if st == "ready":
        return "expired" if now - (doc.get("ready_at") or 0) > CLEAN_LIST_TTL_SEC else "ready"
    return "failed"


def _lists_of(key):
    """그 자리의 목록 문서들(새 것 먼저)."""
    try:
        names = os.listdir(list_dir())
    except OSError:
        return []
    out = []
    for name in names:
        lid = name[:-len(".json")] if name.endswith(".json") else ""
        if LIST_ID_RE.fullmatch(lid) and key_of_list(lid) == key:
            doc = read_list(lid)
            if doc:
                out.append(doc)
    return sorted(out, key=lambda d: -(d.get("started_at") or 0))


def _sweep_old_lists(now):
    """`list_dir()` 안의 하루 지난 목록 파일(`<목록 id>.json` 꼴의 보통 파일)과 안 집어 간 값과 보낸 번호(`.given`·`.sent`, `retention_far`)만 지운다 — 그 폴더 밖은 안
    건드린다."""
    d = list_dir()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for name in names:
        if not (name.endswith(".json") and LIST_ID_RE.fullmatch(name[:-len(".json")]) or name.endswith((".given", ".sent"))):
            continue
        path = os.path.join(d, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            if now - os.path.getmtime(path) > LIST_KEEP_SEC:
                os.unlink(path)
        except OSError:
            continue


# ── 자리 찾기 ─────────────────────────────────────────────────────────

def place_of(key):
    for p in retention.places():
        if p["key"] == key:
            return p
    return None


def _job_view(place):
    try:
        return (retention.job_views([place]) or {}).get(place["key"]) or {}
    except Exception as e:  # noqa: BLE001 — 잡 표를 못 읽으면 꺼진 것으로 본다(지우지 않는 쪽)
        print(f"[retention_clean] 잡 상태를 못 읽었다: {e}", file=sys.stderr)
        return {}


def job_on(place):
    """정리 잡이 비우기를 막지 않는가 — 손 자리는 잡이 없어 막을 것이 없다."""
    return bool(place.get("clean_hand")) or _job_view(place).get("enabled") is True


def _job_name(place):
    return "" if place.get("clean_hand") else _job_view(place).get("name") or ""


def selected(doc, skip):
    """(지울 항목들, 뺀 항목들) — 줄 번호는 목록 파일의 `todo` 순서. 목록 밖 번호는 ValueError. 손 자리의 목록에서 값이 없는 `()` 는
    모두 뺀 것이다(`SKIP_NONE` 으로 온 것만 모두 고른 것이다)."""
    todo = ((doc.get("plan") or {}).get("todo")) or []
    if doc.get("clean_hand") and not skip and not isinstance(skip, _NoneSkipped):
        skip = range(len(todo))
    bad = [i for i in skip if not 0 <= i < len(todo)]
    if bad:
        raise ValueError(f"뺀 줄 번호가 목록 밖이다: {bad}")
    skip = set(skip)
    return ([t for i, t in enumerate(todo) if i not in skip], [t for i, t in enumerate(todo) if i in skip])


def needs_of(item):
    """항목의 `needs`(함께 골라야 할 키) → 키 튜플. 꼴이 틀렸으면 None — 그 항목은 고를 수 없다."""
    needs = item.get("needs")
    if needs is None:
        return ()
    if not (isinstance(needs, (list, tuple)) and all(isinstance(k, str) for k in needs)):
        return None
    return tuple(needs)


def unmet_needs(items):
    """고른 항목들 가운데 함께 골라야 할 것이 빠진(또는 `needs` 가 깨진) 것이 있는가 — 목록에 없는 키는 채워질 수 없다."""
    picked = {t.get("key") for t in items}
    return any((needs := needs_of(t)) is None or not picked.issuperset(needs) for t in items)


def pickable(todo):
    """고를 수 있는 줄 번호들 — `needs` 가 온전하고, 그 키가 모두 목록에 있으면서 그 줄도 고를 수 있어야 한다."""
    ok = {i for i, t in enumerate(todo) if needs_of(t) is not None}
    while True:
        keys = {todo[i].get("key") for i in ok}
        cut = {i for i in ok if not keys.issuperset(needs_of(todo[i]))}
        if not cut:
            return ok
        ok -= cut


def lock_free(path):
    """그 잠금을 지금 아무도 안 쥐었나 — 잡았다 바로 놓아 본다. 파일이 없으면 빈 것이다(만들지 않는다)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    finally:
        os.close(fd)


# ── 자식 유닛 ─────────────────────────────────────────────────────────

def plan_unit(key):
    return config.unit_name(f"watchdog-retention-plan-{key}")


def apply_unit(no):
    return config.unit_name(f"watchdog-retention-clean-{int(no)}")


def unit_alive(unit):
    try:
        return retention._is_active(unit)
    except Exception:  # noqa: BLE001 — 못 물으면 죽은 것으로(「중간에 멈춤」으로 보인다)
        return False


def _child_argv(*args):
    return [sys.executable, os.path.abspath(__file__), *args]


def _systemd_run(argv, unit):
    """`retention.run_batch` 처방 — `systemd-run --user --collect` 별개 유닛, `Nice=10`·`IOSchedulingClass=idle`, 출력은
    `clean.log` 에 덧붙임, `FORWARD_ENV` 가운데 있는 것만 물려준다. (ok, 까닭) — 시한에 끊겨 떴는지 모르면 ok 가 None 이다."""
    if wdhome.in_pytest():
        raise wdhome.LiveStateInTest(f"시험 안에서 유닛 {unit} 을 띄우려 했다 — retention_clean.SPAWN 을 대역으로 바꿔라")
    import owner
    import tracker
    db = os.environ.get("WATCHDOG_TRACKER_DB") or ("" if owner.worker() else tracker.DB_PATH)     # 작업자 PC 의 유닛은 DB 를 안 연다
    log = _out_log()
    os.makedirs(os.path.dirname(log), exist_ok=True)
    try:
        if os.path.getsize(log) > LOG_MAX_BYTES:
            os.replace(log, log + ".1")
    except OSError:
        pass
    cmd = ["systemd-run", "--user", f"--unit={unit}", "--collect",
           f"--property=StandardOutput=append:{log}", f"--property=StandardError=append:{log}",
           "--property=Nice=10", "--property=IOSchedulingClass=idle", *([f"--setenv=WATCHDOG_TRACKER_DB={db}"] if db else [])]
    for name in FORWARD_ENV:
        if name != "WATCHDOG_TRACKER_DB" and name in os.environ:
            cmd.append(f"--setenv={name}={os.environ[name]}")
    cmd += [f"--working-directory={os.path.dirname(os.path.abspath(__file__))}", "--", *argv]
    try:
        subprocess.run(["systemctl", "--user", "reset-failed", unit], capture_output=True, timeout=30)
    except Exception as e:  # noqa: BLE001
        return False, str(e)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 — systemctl 없음·시간 초과·자원 고갈 등
        return False, str(e)
    if p.returncode != 0:
        return False, f"rc={p.returncode}: {(p.stderr or p.stdout or '').strip()[:150]}"
    return True, ""


SPAWN = _systemd_run


def _spawn(argv, unit):
    """`SPAWN` 을 부르되 던져도 (False, 까닭) — 부르는 쪽은 목록·기록을 이미 썼으니 「못 띄움」을 적어야 한다."""
    try:
        ok, err = SPAWN(argv, unit)
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    return ok if ok is None else bool(ok), str(err or "")


# ── 기록 파일 ─────────────────────────────────────────────────────────

def append(line):
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def _lines():
    """두 벌(`.1` 먼저)의 줄 — 깨진 줄은 건너뛴다."""
    out = []
    for path in (log_path() + ".1", log_path()):
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            continue
        for ln in text.splitlines():
            try:
                obj = json.loads(ln)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("no"), int):
                out.append(obj)
    return out


def _collect():
    """{번호: {"no", "start", "items": {키: 줄}, "end"}} — 시작 줄이 남은 번호만(`.1` 밖으로 밀린 것은 없다)."""
    lines = _lines()
    recs = {}
    for ln in lines:
        if ln.get("kind") == "start":
            recs[ln["no"]] = {"no": ln["no"], "start": ln, "items": {}, "end": None}
    for ln in lines:
        r = recs.get(ln["no"])
        if r is None:
            continue
        if ln.get("kind") == "item" and isinstance(ln.get("key"), str):
            r["items"][ln["key"]] = ln
        elif ln.get("kind") == "end":
            r["end"] = ln
    return recs


def _zero_counts():
    return {"removed": 0, "removed_bytes": 0, "gone": 0, "kept": 0, "kept_names": [], "failed": 0, "failed_bytes": 0}


def counts_of(rec):
    """항목 줄에서 센 셈 `{removed, removed_bytes, gone, kept, kept_names, failed, failed_bytes}` — 끝 줄에 그대로 싣는다."""
    labels = {i.get("key"): i.get("label") or i.get("key") for i in (rec.get("start") or {}).get("items") or ()}
    c = _zero_counts()
    for key, ln in (rec.get("items") or {}).items():
        res, nbytes = ln.get("result"), int(ln.get("bytes") or 0)
        if res == "removed":
            c["removed"] += 1
            c["removed_bytes"] += nbytes
        elif res == "gone":
            c["gone"] += 1
        elif res == "kept":
            c["kept"] += 1
            c["kept_names"].append(labels.get(key, key))
        elif res == "failed":
            c["failed"] += 1
            c["failed_bytes"] += nbytes
    return c


def _started_epoch(start):
    try:
        return _dt.datetime.fromisoformat(str(start.get("at") or "")).timestamp()
    except ValueError:
        return None


def _finish(r):
    """날 기록 → `read_record` 꼴(상태·셈). 끝 줄이 없고 시작이 `LIST_KEEP_SEC` 안일 때만 유닛을 묻는다 — 그보다 옛
    시작 줄은 묻지 않고 「중간에 멈춤」이다(목록 GET 이 옛 기록마다 `systemctl` 을 부르지 않게)."""
    start, end = r["start"], r["end"]
    if end is not None:
        state = "busy" if end.get("busy") else "blocked" if end.get("blocked") else "done"
    else:
        t = _started_epoch(start)
        recent = t is not None and time.time() - t <= LIST_KEEP_SEC
        state = "running" if recent and unit_alive(start.get("apply_unit") or apply_unit(r["no"])) else "cut"
    counts = _zero_counts()
    if end is not None and isinstance(end.get("counts"), dict):
        counts.update(end["counts"])
    else:
        counts = counts_of(r)
    listed = len(start.get("items") or ())
    counts["unknown"] = max(listed - len(r["items"]), 0) if state == "cut" else 0
    counts["skipped"] = len(start.get("skipped") or ())
    return {"no": r["no"], "start": start, "items": r["items"], "end": end, "state": state, "counts": counts}


def read_record(no):
    try:
        no = int(no)
    except (TypeError, ValueError):
        return None
    r = _collect().get(no)
    return _finish(r) if r else None


def recent_records(n=20):
    """최근 n건(새 것 먼저)."""
    recs = _collect()
    return [_finish(recs[no]) for no in sorted(recs, reverse=True)[:n]]


def today_by_mount(now):
    """{마운트: 기록} — 오늘(로컬 날짜) 시작한 기록 가운데 지움이 1개 이상인 마지막 한 건(더하지 않는다)."""
    today = _dt.datetime.fromtimestamp(now).date().isoformat()
    recs = _collect()
    out = {}
    for no in sorted(recs):
        start = recs[no]["start"]
        if not str(start.get("at") or "").startswith(today):
            continue
        rec = _finish(recs[no])
        if rec["counts"].get("removed", 0) >= 1:
            out[start.get("mount") or ""] = rec
    return out


def _last_no():
    return max((ln["no"] for ln in _lines() if ln.get("kind") == "start"), default=0)


def _end_line(no, start, *, busy=False, blocked="", sec=0.0, counts=None, now=None):
    row = retention.df_row(start.get("path") or "") if start.get("path") else None
    after = {"avail": row["avail"], "pct": row["pct"]} if row else start.get("before")
    return {"no": no, "kind": "end", "at": _iso(now or time.time()), "busy": bool(busy), "blocked": blocked or "",
            "after": after, "sec": round(sec, 1), "counts": counts or _zero_counts()}


# ── 실행 전 검사 ──────────────────────────────────────────────────────

def _place_why(place):
    if place is None:
        return "이 자리는 지금 대장에 없다 — 플러그인이 꺼졌을 수 있다"
    if not place.get("clean"):
        return "이 자리는 비우기가 없다"
    if not job_on(place):
        return "정리 잡이 꺼져 있다 — 배치 화면에서 켠 뒤 누른다"
    return ""


CHANGED_WHY = "목록을 잰 뒤 이 자리의 방식이 바뀌었다 — 다시 잰다"
HAND_BUSY = "이 자리를 지우는 일이 이미 돌고 있어 아무것도 지우지 않았다"
HAND_NONE = "고른 줄이 없다 — 목록에서 지울 줄의 칸을 켠다"
HAND_NEEDS = "함께 골라야 하는 줄이 남았다 — 표시된 줄을 본다"


def _way_changed(line, place):
    """목록·기록 시작 줄이 적어 둔 방식(말·받는 곳·날수)이 지금 자리의 것과 다른가 — 두 칸이 없는 옛 줄은 「지우기」·받는 곳 없음이다.
    사람이 확인한 글(「되찾을 수 있다」 또는 「되돌릴 수 없다」)과 실행기가 하는 일이 갈라지지 않게 재기 뒤 바뀐 것을 막는다."""
    return _verb_fields(line) != _verb_fields(place)


def _list_why(doc, key, now):
    if doc is None or doc.get("key") != key:
        return "목록이 없다 — 다시 재 주세요"
    view = list_view(doc, now)
    if view == "used":
        return "이 목록은 이미 썼다 — 그 기록으로"
    if view == "expired":
        return "목록을 잰 지 10분이 지났다 — 다시 재 주세요"
    if view == "planning":
        return "아직 재는 중이다"
    if view == "failed":
        err = doc.get("err") or ""
        return "재기가 끝나지 않고 멈췄다" + (f" — {err}" if err else "")
    return ""


def _skip_why(doc, skip):
    try:
        items, _skipped = selected(doc, skip)
    except ValueError:
        return "뺀 줄 번호가 목록 밖이다"
    if doc.get("clean_hand"):
        return HAND_NONE if not items else HAND_NEEDS if unmet_needs(items) else ""
    if not items:
        return wording(doc)("뺀 뒤 지울 것이 없다")
    return ""


def _log_why(doc):
    """기록 파일에 덧붙일 수 있나 — `os.access` 로만 본다(확인 GET 이 폴더·빈 기록 파일을 만들지 않게). 파일이 없으면 가장 가까운
    있는 조상 폴더에 쓰고 들어갈 수 있어야 한다(`op_apply` 가 그때 만든다)."""
    path = log_path()
    if os.path.lexists(path):
        ok = os.path.isfile(path) and os.access(path, os.W_OK)
        where = path
    else:
        where = os.path.dirname(path)
        while not os.path.lexists(where) and os.path.dirname(where) != where:
            where = os.path.dirname(where)
        ok = os.path.isdir(where) and os.access(where, os.W_OK | os.X_OK)
    return "" if ok else f"{wording(doc)('기록을 남길 수 없어 지우지 않는다')} — {where} 에 쓸 수 없다"


def precheck_plan(key):
    """재기 실행 전 검사 — 대장 없음·비우기 없음·정리 잡 꺼짐 셋."""
    pc, key = _far(key)
    if pc:
        import retention_far
        return retention_far.precheck_plan(pc, key)
    return _place_why(place_of(key))


def precheck_apply(key, list, skip):  # noqa: A002 — ops params 이름이 `list` 다
    pc, key = _far(key)
    if pc:
        import retention_far
        return retention_far.precheck_apply(pc, key, list, skip)
    now = time.time()
    doc = read_list(list)
    why = _list_why(doc, key, now)
    if why:
        return why
    place = place_of(key)
    why = _place_why(place)
    if why:
        return why
    if _way_changed(doc, place):
        return CHANGED_WHY
    if not lock_free(place["clean"]["lock"]()):
        return HAND_BUSY if place["clean_hand"] else "정리 잡이 도는 중이다 — 끝난 뒤 다시 누른다"
    return _log_why(doc) or _skip_why(doc, skip)


# ── ops 콜백 ──────────────────────────────────────────────────────────

def op_plan(key):
    """재기 — 도는 재기 유닛이 있으면 그 자리의 가장 최근 `planning` 목록으로, 아니면 새 목록을 쓰고 유닛을 띄운다."""
    pc, key = _far(key)
    if pc:
        import retention_far
        return retention_far.op_plan(pc, key)
    why = precheck_plan(key)
    if why:
        return why, 1
    place = place_of(key)
    if unit_alive(plan_unit(key)):
        for doc in _lists_of(key):
            if doc.get("status") == "planning":
                return list_href(key, doc["id"]), 0
    now = time.time()
    lid = new_list_id(key, now)
    doc = {"id": lid, "key": key, "label": place["label"], "path": place["path"], "status": "planning",
           "started_at": now, "ready_at": None, "progress": {"seen": 0, "total": 0}, "plan": None, "next_at": None,
           "job_name": _job_name(place), "err": "", "record_no": None,
           **_verb_fields(place)}
    write_list(doc)
    ok, err = _spawn(_child_argv("plan", key, lid), plan_unit(key))
    if not ok:
        write_list({**doc, "status": "failed", "err": f"재기 유닛을 못 띄웠다: {err}"})
    return list_href(key, lid), 0


def _start(key, list_id, skip, now):
    """기록 파일을 잠근 채 번호를 잡고 시작 줄을 쓴 뒤 목록을 `used` 로 → (번호, 새로 잡았나, 까닭)."""
    path = log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a", encoding="ascii") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        doc = read_list(list_id)
        if doc is not None and doc.get("key") == key and doc.get("status") == "used" and doc.get("record_no"):
            return int(doc["record_no"]), False, ""
        why = _list_why(doc, key, now) or _skip_why(doc, skip)
        if why:
            return None, False, why
        items, skipped = selected(doc, skip)
        try:
            if os.path.getsize(path) > LOG_MAX_BYTES:
                os.replace(path, path + ".1")
        except OSError:
            pass
        no = _last_no() + 1
        row = retention.df_row(doc["path"])
        mount = row["path"] if row else retention._mount_of(doc["path"])
        start = {"no": no, "kind": "start", "at": _iso(now), "key": key, "label": doc.get("label") or key,
                 "path": doc["path"], "mount": mount, "apply_unit": apply_unit(no), "list_id": list_id,
                 "listed_at": _iso(doc["ready_at"]) if doc.get("ready_at") else "",
                 "items": [{"key": t["key"], "label": t.get("label") or t["key"], "bytes": t.get("bytes"),
                            **({"parts": t["parts"]} if doc.get("clean_hand") and t.get("parts") else {})} for t in items],
                 "skipped": [{"key": t["key"], "label": t.get("label") or t["key"]} for t in skipped],
                 "before": {"avail": row["avail"], "pct": row["pct"]} if row else None, **_verb_fields(doc),
                 **({"far": True} if doc.get("far") else {})}
        w = wording(doc)
        try:
            append(start)
        except OSError as e:
            return None, False, f"{w('기록을 남길 수 없어 지우지 않는다')} — {e.strerror or e}"
        try:
            write_list({**doc, "status": "used", "record_no": no})
        except OSError as e:
            append(_end_line(no, start, blocked=f"{w('목록을 못 바꿔 지우지 않았다')}: {e.strerror or e}", now=now))
            return None, False, f"{w('목록을 못 바꿔 지우지 않는다')} — {e.strerror or e}"
        return no, True, ""


def start_record(doc, skip, now):
    """시작 줄을 쓰고 번호를 돌려준다(이미 쓴 목록이면 그 번호). 지울 수 없으면 ValueError(까닭)."""
    no, _new, why = _start(doc.get("key"), doc.get("id"), skip, now)
    if why:
        raise ValueError(why)
    return no


def op_apply(key, list, skip):  # noqa: A002 — ops params 이름이 `list` 다
    """지우기 — 시작 줄을 쓰고 지우기 유닛을 띄운다. 이미 쓴 목록이면 그 기록으로 보낸다(두 탭·두 기기)."""
    pc, key = _far(key)
    if pc:
        import retention_far
        return retention_far.op_apply(pc, key, list, skip)
    no, new, why = _start(key, list, skip, time.time())
    if why:
        return why, 1
    if new:
        ok, err = _spawn(_child_argv("apply", str(no)), apply_unit(no))
        if ok is False:                 # 떴는지 모르면(None) 끝 줄을 안 쓴다 — 도는 유닛이 적거나 「중간에 멈춤」으로 읽힌다
            rec = _collect().get(no)
            if rec is not None:
                append(_end_line(no, rec["start"], blocked=f"{wording(rec['start'])('지우기 유닛을 못 띄웠다')}: {err}"))
    return record_href(no), 0


def go(out):
    """ops 결과 → 303 으로 보낼 콘솔 안 경로(목록·기록 주소만). 아니면 빈 글(「실행됨」 화면)."""
    s = str(out or "")
    return s if s.startswith((LIST_PATH, RECORD_PATH)) and "//" not in s else ""


# ── 자식 몸통 ─────────────────────────────────────────────────────────

def _unit_place(line, name):
    """유닛이 볼 자리 — 다른 PC 의 관제소가 시킨 것(`far`)이면 그 관제소가 준 값으로 짓는다(`retention_far.place`)."""
    if not line.get("far"):
        return place_of(line["key"])
    import retention_far
    return retention_far.place(line["key"], name, line["path"] if line.get("kind") == "start" else None)


def run_plan(key, list_id, now=None):
    """재기 자식 — 실행기 `plan` 을 부르고 큰 순으로 `CLEAN_LIST_MAX` 줄까지 잘라 `ready` 로 쓴다. 예외는 `failed`·`err`."""
    doc = read_list(list_id)
    if doc is None or doc.get("key") != key or doc.get("status") != "planning":
        return
    now = time.time() if now is None else now
    try:
        place = _unit_place(doc, list_id)
        why = _place_why(place) if place is None or not place.get("clean") else ""
        if why:
            raise RuntimeError(why)
        if doc.get("far"):
            doc = {**doc, "label": place["label"], "path": place["path"], **_verb_fields(place)}
        try:
            at = _dt.datetime.fromtimestamp(doc["next_at"]) if doc.get("next_at") else None if (
                doc.get("far") or place.get("clean_hand")) else retention.next_at(place, _dt.datetime.fromtimestamp(now))
        except Exception as e:  # noqa: BLE001 — 다음 때는 안내일 뿐이다(「다음 정리 때를 모른다」)
            print(f"[retention_clean] 다음 정리 때를 못 읽었다: {e}", file=sys.stderr)
            at = None
        horizon = at.timestamp() if at else None
        last = [0.0]

        def progress(seen, total):
            t = time.monotonic()
            if t - last[0] < 1.0:
                return
            last[0] = t
            write_list({**doc, "progress": {"seen": int(seen), "total": int(total)}})

        plan = place["clean"]["plan"](now, horizon=horizon, budget_sec=PLAN_BUDGET_SEC, progress=progress)
        todo = sorted(plan.get("todo") or [], key=lambda t: -(t.get("bytes") or 0))
        rest = todo[CLEAN_LIST_MAX:]
        over = dict(plan.get("over") or {"n": 0, "bytes": 0})
        over["n"] = int(over.get("n") or 0) + len(rest)
        over["bytes"] = int(over.get("bytes") or 0) + sum(int(t.get("bytes") or 0) for t in rest)
        plan = {**plan, "todo": todo[:CLEAN_LIST_MAX], "over": over}
        n = len(todo) + sum((plan.get("kept_counts") or {}).values()) + len(plan.get("kept") or ())
        write_list({**doc, "status": "ready", "ready_at": time.time(), "plan": plan, "next_at": horizon,
                    "progress": {"seen": n, "total": n}})
    except Exception as e:  # noqa: BLE001 — 화면이 「재기가 끝나지 않고 멈췄다」로 그린다
        print(f"[retention_clean] 재기 실패 {list_id}: {type(e).__name__}: {e}", file=sys.stderr)
        write_list({**doc, "status": "failed", "err": str(e) or type(e).__name__})
    finally:
        _sweep_old_lists(time.time())


def run_apply(no):
    """지우기 자식 — 시작 줄의 항목만 실행기 `apply` 에 넘기고 항목 줄·끝 줄을 덧붙인다. 이미 끝난 기록은 다시 돌지 않는다.
    실행기가 던지면 끝 줄을 쓰지 않는다 — 유닛이 사라진 뒤 「중간에 멈춤」(항목 줄 없는 것은 「결과 모름」)으로 보인다."""
    r = _collect().get(int(no))
    if r is None or r["end"] is not None:
        return
    start = r["start"]
    t0 = time.monotonic()
    try:
        place = _unit_place(start, str(no))
    except Exception as e:  # noqa: BLE001 — 관제소가 준 값이 온전하지 않으면 하나도 안 지운다
        if not start.get("far"):
            raise
        append(_end_line(no, start, blocked=str(e) or type(e).__name__, sec=time.monotonic() - t0))
        return
    if place is None or not place.get("clean"):
        append(_end_line(no, start, blocked=_place_why(place), sec=time.monotonic() - t0))
        return
    if _way_changed(start, place):   # 확인한 뒤 자리의 방식이 바뀐 것 — 시작 줄이 적은 말대로가 아니면 돌지 않는다
        append(_end_line(no, start, blocked=CHANGED_WHY, sec=time.monotonic() - t0))
        return
    done = {}

    def on_item(key, result, why, nbytes):
        ln = {"no": no, "kind": "item", "key": key, "result": result, "why": why or "", "bytes": int(nbytes or 0)}
        append(ln)
        done[key] = ln

    res = place["clean"]["apply"]([i["key"] for i in start.get("items") or ()], on_item=on_item) or {}
    append(_end_line(no, start, busy=bool(res.get("busy")), blocked=str(res.get("blocked") or ""),
                     sec=time.monotonic() - t0, counts=counts_of({"start": start, "items": done})))


# ── CLI ───────────────────────────────────────────────────────────────

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 3 and argv[0] == "plan" and retention.KEY_RE.fullmatch(argv[1]) and LIST_ID_RE.fullmatch(argv[2]):
        retention._load_plugins()
        run_plan(argv[1], argv[2])
        return 0
    if len(argv) == 2 and argv[0] == "apply" and argv[1].isdecimal():
        retention._load_plugins()
        run_apply(int(argv[1]))
        return 0
    print("쓰는 법: retention_clean.py plan <키> <목록 id> | retention_clean.py apply <번호>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
