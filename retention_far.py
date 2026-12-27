"""다른 PC 의 보관 자리를 손으로 비우기(이슈 #20676 판 7) — 관제소의 처리기와 그 PC 의 몸통.

    관제소   화면의 단추 → op_plan·op_apply → 부탁 `retention_clean`(op, 갈래의 키, 목록 id, 뺀 줄 번호, 관제소만 아는 값)
    그 PC    do() → 제 목록 파일과 기록 파일(`retention_clean`)을 쓰고 떨어진 유닛을 띄운다 → 유닛이 재거나 지운다
    관제소   화면 → look() → 창구의 동사 `retention_clean` → 그 PC 가 쓴 목록과 기록

- **화면은 무엇을 지울지 못 정한다.** 부탁이 받는 것은 그 PC 가 재어 둔 갈래의 키, 그 PC 가 쓴 목록의 id, 그 목록의 뺀 줄 번호뿐이다. 경로와 이름은 받는
  칸이 없고, 지우는 것은 그 PC 의 목록 파일에 있는 항목이다. 관제소가 제 자리를 재던 때의 목록(`far` 가 없는 것)은 안 받는다.
- **목록 하나는 한 번만 지운다.** 그 PC 가 기록 파일을 잠근 채 목록을 `used` 로 바꾸고 유닛을 띄운다. 두 번 눌러도, 답이 끊긴 부탁이 뒤늦게 돌아도 첫
  누름의 기록으로 간다. 10분도 그 PC 의 시계로 센다.
- **했는지 모르면 모른다고 말한다**(`sent_href` 의 화면). 다리가 끊겨도 유닛은 끝까지 간다. 결과는 다시 닿았을 때 그 PC 의 기록이 말한다.
- **앞 누름이 어떻게 됐는지 알기 전에는 같은 목록으로 또 안 보낸다.** 부탁의 번호를 보내기 앞에 `<PC>.<목록>.sent` 에 적고, 답을 못 들었으면 그 번호를 그 PC 의
  장부에 묻는다(`settle`). 안 돈 번호는 묻는 것으로 막혀, 뒤늦게 닿아도 사람이 다시 고른 것을 앞지르지 못한다.
- **그 PC 에는 DB 가 없다.** 정리 잡의 켜짐, 다음 때, 지우는 기준은 관제소가 부탁마다 새로 떠서 싣는다. `known` 은 자리 대장이 읽는 것(`retention._carry`), `given` 은
  그 자리 정리 잡의 `carry()`(`farjobs`) 그대로다. 자리의 `clean["far"](given)` 이 그것을 검사하고 재기와 지우기를 돌려준다 — 그 칸이 없는 자리는
  다른 PC 에서 손으로 못 비운다. 값은 유닛이 읽자마자 지우는 파일(`.given`)로만 넘긴다.

주소와 `ops` 의 `key` 칸에서 다른 PC 의 자리는 `<PC>:<키>` 다."""
import contextlib
import json
import os
import re
import time
import uuid

import farside
import retention
import retention_clean as rc
import wdhome

NAME = "retention_clean"        # 부탁과 창구 동사의 이름
LOOK_SEC = 8
START_SEC = 20                  # 시작 줄을 쓰고 유닛이 서기까지. 그 사이에 읽은 「중간에 멈춤」은 아직 뜨는 중이다
RECENT = 20
_PC = r"[a-z0-9][a-z0-9-]{0,23}"
MARK = re.compile(rf"({_PC}):({retention.KEY_RE.pattern})")
_NO_WAY = "이 자리는 다른 PC 에서 손으로 비우는 길이 없다. 그 PC 의 정리 잡이 비운다"


class No(Exception):
    """안 했다."""


def split(mark):
    """`<PC>:<키>` → `(PC, 키)`. 관제소 PC 의 자리(키만)면 PC 가 빈 글이다."""
    m = MARK.fullmatch(mark)
    return m.groups() if m else ("", mark)


def names():
    """고를 수 있는 다른 PC 들. 거울을 못 훑으면 빈 목록이다(등록부 알림이 말한다)."""
    import mirror
    try:
        return [pc for pc in mirror.pcs() if pc != mirror.LOOP]
    except mirror.Unreadable:
        return []


def able(place):
    """다른 PC 에서도 손으로 비울 수 있는 자리인가."""
    return bool((place.get("clean") or {}).get("far"))


def sent_href(pc, key, list_id):
    return f"{rc.list_href(f'{pc}:{key}', list_id)}/sent"


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def look(pc, **what):
    """그 PC 의 목록(`key`·`list`), 기록 하나(`no`), 최근 기록(`recent`) → 사전. 못 읽으면 `farside.Trouble` 이다."""
    _row, body = farside.ask(pc, NAME, what, timeout=LOOK_SEC)
    try:
        got = json.loads(body)
        if isinstance(got, dict) and type(got["now"]) in (int, float):
            return got
    except (ValueError, KeyError):
        pass
    raise farside.Failed(f"{pc} 의 답의 꼴을 못 읽었다")


def _place_why(pc, key):
    if pc not in names():
        return f"{pc} 는 지금 등록된 PC 가 아니다"
    place = rc.place_of(key)
    return rc._place_why(place) or ("" if able(place) else _NO_WAY)


def list_why(got, key, skip):
    """그 PC 의 목록으로 지금 못 지우는 까닭, 없으면 빈 글. 때는 그 PC 의 시계다. 지우기 직전의 판정은 그 PC 가 잠근 채 다시 한다."""
    doc = got.get("doc")
    return rc._list_why(doc, key, got["now"]) or rc._skip_why(doc, skip)


def confirm_why(pc, got, key, skip):
    """확인 화면이 단추를 잠글 까닭 — `got` 은 방금 물은 답이다."""
    return _place_why(pc, key) or (list_why(got, key, skip) if got else "목록이 없다 — 다시 재 주세요")


def precheck_plan(pc, key):
    if why := _place_why(pc, key):
        return why
    try:
        got = look(pc, key=key)
    except farside.Trouble as e:
        return f"{e.why}. 재지 않았다"
    return "" if got.get("measured") is True else f"{pc} 이 이 자리를 잰 적이 없다. 크기 재기가 거기서 한 번 돈 뒤에 된다"


def precheck_apply(pc, key, list_id, skip):
    if why := _place_why(pc, key):
        return why
    try:
        return list_why(look(pc, key=key, list=list_id), key, skip)
    except farside.Trouble as e:
        return e.why


def _carry(place):
    import farjobs
    job = farjobs.job(place["runner"][len("batch:"):])
    if job is None:
        raise No(_NO_WAY)
    return {"known": retention._carry(), "given": job.carry()}


def _call(pc, key, op, id="", **more):
    """부탁 하나 → 답. 안 했으면 `No`, 했는지 모르면 `errand.Unsure` 다."""
    import errand
    import work
    if why := _place_why(pc, key):
        raise No(why)
    place = rc.place_of(key)
    try:
        carry = _carry(place)
    except No:
        raise
    except Exception as e:  # noqa: BLE001 — 값이 모자라면 그 PC 가 틀린 기준으로 지운다
        raise No(f"{pc} 에 줄 기준을 못 떴다({type(e).__name__})") from None
    try:
        got = errand.call(pc, NAME, {"op": op, "key": key, **carry, **more}, id=id)
    except work.Refused as e:
        raise No(str(e)) from None
    return got


def op_plan(pc, key):
    import datetime as dt
    import errand
    rc._sweep_old_lists(time.time())
    try:
        place = rc.place_of(key)
        at = retention.next_at(place, dt.datetime.now()) if place else None
        got = _call(pc, key, "plan", next_at=at.timestamp() if at else 0)
        return rc.list_href(f"{pc}:{key}", rc.valid_list(got.get("list"))), 0
    except No as e:
        return str(e), 1
    except (errand.Unsure, ValueError) as e:
        return f"재기가 시작됐는지 모른다({e}). 재기는 아무것도 지우지 않으니 다시 눌러도 된다", 1


def _sent_file(pc, list_id):
    return wdhome.own_in_test(os.path.join(rc.list_dir(), f"{pc}.{list_id}.sent"))


def _sent_id(pc, list_id):
    """앞서 보낸 부탁의 번호. 보낸 적이 없으면 빈 글, 파일은 있는데 번호를 못 읽으면 None 이다."""
    try:
        with open(_sent_file(pc, list_id), encoding="ascii") as f:
            id = f.read()
    except FileNotFoundError:
        return ""
    except (OSError, ValueError):
        return None
    return id if re.fullmatch(r"[0-9a-f]{32}", id) else None


def _forget(pc, list_id, id):
    if _sent_id(pc, list_id) == id:
        with contextlib.suppress(OSError):
            os.unlink(_sent_file(pc, list_id))


def settle(pc, list_id):
    """앞서 누른 지우기가 어떻게 됐나 → `("no", 까닭)` 안 돌았고 앞으로도 안 돈다, `("yes", 기록 번호)`, `("unsure", "")`."""
    import errand
    id = _sent_id(pc, list_id)
    if not id:
        return ("unsure" if id is None else "no"), ""
    try:
        state, got = errand.ask_what(pc, id)
    except errand.Unsure:
        return "unsure", ""
    if state == "none" or state == "refused" or state == "failed" and got.get("code") == "error":
        _forget(pc, list_id, id)
        return "no", str(got.get("reason") or "")
    no = got.get("no")
    return ("yes", no) if state == "done" and type(no) is int and no > 0 else ("unsure", "")


def _note_sent(pc, list_id):
    """새 부탁의 번호를 적는다. 앞서 보낸 것이 어떻게 됐는지 모르면 빈 글이다."""
    path, id = _sent_file(pc, list_id), uuid.uuid4().hex
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for _ in range(2):
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600), "w", encoding="ascii") as f:
                f.write(id)
            return id
        except FileExistsError:
            old = _sent_id(pc, list_id)
            if settle(pc, list_id)[0] == "unsure":
                break
            _forget(pc, list_id, old)           # 돈 것이면 그 PC 가 제 기록으로 답한다
    return ""


def op_apply(pc, key, list_id, skip):
    import errand
    try:
        id = _note_sent(pc, list_id)
    except OSError as e:
        return f"보낸 것을 적어 둘 수 없어 지우지 않는다({e.strerror or e})", 1
    if not id:
        return sent_href(pc, key, list_id), 0
    try:
        got = _call(pc, key, "apply", id=id, list=list_id, skip=list(skip))
    except No as e:
        _forget(pc, list_id, id)
        return str(e), 1
    except errand.Unsure:
        return sent_href(pc, key, list_id), 0
    no = got.get("no")
    return (record_href(pc, no) if type(no) is int and no > 0 else sent_href(pc, key, list_id)), 0


def record_href(pc, no):
    return f"{rc.RECORD_PATH}{pc}:{int(no)}"


# ── 그 PC 쪽: 부탁의 몸통 ───────────────────────────────────────────────────

def _measured(key):
    """이 PC 가 마지막으로 잰 자리의 값, 없으면 None."""
    m = ((retention.last_round() or {}).get("places") or {}).get(key)
    return m if isinstance(m, dict) else None


def _given_file(name):
    return wdhome.own_in_test(os.path.join(rc.list_dir(), f"{name}.given"))


def _hand(name, a):
    path = _given_file(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600), "w", encoding="utf-8") as f:
        json.dump({"known": a["known"], "given": a["given"]}, f, ensure_ascii=False)


def _drop(name):
    """값을 거둔다 → 내가 거뒀나. 유닛도 이것으로 집으니 둘 가운데 하나만 참이다 — 띄운 쪽이 거둔 유닛은 늦게 떠도 아무것도 안 한다."""
    try:
        os.unlink(_given_file(name))
        return True
    except OSError:
        return False


def do(a):
    """부탁의 몸통 → `{"list"}` 또는 `{"no"}`. 안 했으면 `No` 다. 자리와 기준은 유닛이 새 프로세스에서 다시 본다."""
    import claude_run
    key = a["key"]
    m = _measured(key)
    if m is None:
        raise No("이 PC 가 잰 적이 없는 자리다")
    if not claude_run.systemd_user_ok():
        raise No("이 PC 에 사용자 systemd 가 없어 따로 도는 일을 못 띄운다")
    return _plan(a, m) if a["op"] == "plan" else _apply(a)


def _plan(a, m):
    key = a["key"]
    if rc.unit_alive(rc.plan_unit(key)):
        for doc in rc._lists_of(key):
            if doc.get("status") == "planning" and doc.get("far"):
                return {"list": doc["id"]}
    now = time.time()
    lid = rc.new_list_id(key, now)
    doc = {"id": lid, "key": key, "label": "", "path": m.get("path") or "", "status": "planning", "started_at": now, "ready_at": None,
           "progress": {"seen": 0, "total": 0}, "plan": None, "next_at": a["next_at"] or None, "job_name": "", "err": "", "record_no": None, "far": True}
    _hand(lid, a)
    rc.write_list(doc)
    ok, err = rc._spawn(rc._child_argv("plan", key, lid), rc.plan_unit(key))
    if not ok and _drop(lid):
        rc.write_list({**doc, "status": "failed", "err": f"재기 유닛을 못 띄웠다: {err}"})
    return {"list": lid}


def _apply(a):
    doc = rc.read_list(a["list"])
    if doc is None or doc.get("far") is not True:
        raise No("이 PC 에 그 목록이 없다. 다시 잰다")
    skip = tuple(a["skip"])
    no, new, why = rc._start(a["key"], a["list"], skip, time.time())
    if why:
        raise No(why)
    if not new:
        start = (rc._collect().get(no) or {}).get("start")
        if start and [s["key"] for s in start["skipped"]] != [t["key"] for t in rc.selected(doc, skip)[1]]:
            raise No(f"앞서 누른 것이 이미 시작됐다(기록 {no}번). 이번에 고른 대로는 하지 않았다")
    else:
        handed = False
        try:
            _hand(str(no), a)
            handed = True
            ok, err = rc._spawn(rc._child_argv("apply", str(no)), rc.apply_unit(no))
        except OSError as e:
            ok, err = False, e.strerror or str(e)
        if not ok and (_drop(str(no)) or not handed):       # 못 거뒀으면 유닛이 이미 집었다 — 끝은 유닛이 적는다
            start = rc._collect()[no]["start"]
            rc.append(rc._end_line(no, start, blocked=f"{rc.wording(start)('지우기 유닛을 못 띄웠다')}: {err}"))
    return {"no": no}


# ── 그 PC 쪽: 유닛 ──────────────────────────────────────────────────────────

def place(key, name, path=None):
    """유닛이 볼 자리 — 관제소가 준 값으로 대장을 짓고 재기와 지우기를 그 값을 쥔 것으로 바꾼다. 받은 파일은 읽자마자 지운다. 안 되면 `No` 다.
    `path` 는 사람이 본 목록의 자리이고, 지금의 자리와 다르면 안 한다."""
    try:
        with open(_given_file(name), encoding="utf-8") as f:
            got = json.load(f)
        known, given = got["known"], got["given"]
        ok = isinstance(known["repos"], dict) and isinstance(known["tmp_swept"], bool)
    except (OSError, ValueError, LookupError, TypeError):
        ok = False
    if not _drop(name) or not ok:
        raise No("관제소가 준 값을 못 읽었다")
    p = next((p for p in retention.places([], known) if p["key"] == key), None)
    if p is None or not p.get("clean"):
        raise No(rc._place_why(p))
    if not able(p):
        raise No(_NO_WAY)
    if path is not None and p["path"] != path:
        raise No(rc.CHANGED_WHY)
    try:
        hooks = p["clean"]["far"](given)
        return {**p, "clean": {**p["clean"], "plan": hooks["plan"], "apply": hooks["apply"]}}
    except Exception as e:  # noqa: BLE001 — 받은 기준이 온전하지 않다
        raise No(f"관제소가 준 기준으로는 못 한다: {e}") from None


# ── 그 PC 쪽: 창구 ──────────────────────────────────────────────────────────

def check(a):
    """창구 동사의 값."""
    for k, ok in (("key", lambda v: isinstance(v, str) and retention.KEY_RE.fullmatch(v)), ("list", lambda v: isinstance(v, str) and rc.LIST_ID_RE.fullmatch(v)),
                  ("no", lambda v: type(v) is int and v > 0), ("recent", lambda v: v is True)):
        if k in a and not ok(a[k]):
            raise farside.Refused(f"{k} 의 값이 다르다")
    return a


def _rec(rec):
    """기록 하나 — 시작 줄을 쓴 것과 유닛이 선 것 사이를 「중간에 멈춤」으로 안 읽는다."""
    if rec and rec["state"] == "cut":
        at = rc._started_epoch(rec["start"])
        if at is not None and 0 <= time.time() - at < START_SEC:
            return {**rec, "state": "running"}
    return rec


def read(a):
    """창구 동사의 몸통 → JSON 바이트. 때와 디스크는 이 PC 의 것이다."""
    log = rc.log_path()
    if ("no" in a or "recent" in a) and os.path.exists(log) and not os.access(log, os.R_OK):
        raise farside.Failed("손으로 비운 기록을 못 읽었다")
    out, paths = {"now": time.time()}, []
    if "key" in a:
        out["measured"] = _measured(a["key"]) is not None
    if "list" in a:
        doc = out["doc"] = rc.read_list(a["list"])
        if doc and doc.get("far") is not True:
            doc = out["doc"] = None
        paths.append((doc or {}).get("path"))
        paths.append(((doc or {}).get("clean_to") or {}).get("root"))
    if "no" in a:
        rec = out["record"] = _rec(rc.read_record(a["no"]))
        out["last_no"] = rc._last_no()
        paths.append((rec or {"start": {}})["start"].get("path"))
    if "recent" in a:
        out["recent"] = [{**r, "items": {}, "start": {**r["start"], "items": [], "skipped": []}} for r in map(_rec, rc.recent_records(RECENT))]
    out["disk"] = {p: [retention.df_row(p), retention._mount_of(p)] for p in paths if p}
    return json.dumps(out, ensure_ascii=False).encode()
