"""새 버전 저절로 깔기(이슈 #20877, 설계서 `specs/2026-12-31-auto-update-20877-design.md`) — 언제 까는지와 끝난 뒤의 알림, 화면 한 줄.

5분 점검(`tick.main`)이 맨 끝에 `tick` 을 부른다. 설정 `update.auto_install` 이 켜진 **공개 설치**에서만, 정한 시간대
(`update.auto_at` 부터 `update.auto_hours` 시간, 이 PC 의 로컬 시각) 안에 한 번 깐다. 까는 일은 사람이 누를 때와 같은 `updaterun.start` 다.
도는 일이 있거나 누가 글을 쓰는 중이면 넘기고 5분 뒤 다시 본다. 시간대가 끝나면 다음 날로 넘어간다.

상태는 `<상태 폴더>/update/auto.json` 하나다. `window` 마지막으로 시작한 시간대의 이름(시작한 날짜), `run` 그때의 실행 기록 id,
`wait` 마지막으로 넘긴 까닭 `{at, window, kind, what}`, `failed` 실패한 버전 `{to, run}`, `told` 알림을 보낸 실행 기록 id.

**회차는 어디서 끊겨도 다음 회차가 잇는다.** `window`·`run`·`failed` 는 늘 실행 기록에서 되짚으므로(`_fold`) 띄운 직후 죽었거나 파일을
잃어도 같은 시간대에 또 깔지 않는다. 기록은 최근 10번뿐이라 파일에도 남긴다. 알림은 `dedup` 이 겹침을 막는다.

`tracker`·`batch`·`hold`·`repo_state` 는 함수 안에서 싣는다(화면이 한 줄만 그릴 때 무거운 모듈을 끌어오지 않게)."""
import datetime as _dt
import json
import os
import sys
import time

import typingmark
import updateinfo
import updaterun

URL = "/update"
TELL_S = 24 * 3600               # 발송이 지는 알림을 이만큼 다시 내 본다 — 켠 발송처가 없는 관제소에서 끝없이 되풀이하지 않게
LOOKS, LOOK_GAP_S = 4, 5        # 도는 일이 보이면 5초씩 두고 네 번까지 본다(`_busy`)
_nap = time.sleep
WAITS = ("busy", "typing", "block")
_OK, _WARN = "up-k-ok", "up-k-warn"
_OFF = "up-k-wait"


# ── 시간대 ──────────────────────────────────────────────────────────────

def _start_on(day, at):
    h, m = at.split(":")
    return int(_dt.datetime.combine(day, _dt.time(int(h), int(m))).timestamp())


def _window(day, at, hours):
    start = _start_on(day, at)
    return day.isoformat(), start, start + hours * 3600


def _days(now, *steps):
    today = _dt.date.fromtimestamp(now)
    return [today + _dt.timedelta(days=n) for n in steps]


def window_at(now, at, hours):
    """`now` 가 든 시간대 `(이름, 시작, 끝)` — 밖이면 None. 이름은 **시작한 날**이라 자정을 넘긴 새벽은 어제 이름이다. 끝은 안 든다."""
    return next((w for w in (_window(d, at, hours) for d in _days(now, 0, -1)) if w[1] <= now < w[2]), None)


def next_window(now, at, hours):
    """`now` 뒤에 처음 시작하는 시간대."""
    return next(w for w in (_window(d, at, hours) for d in _days(now, 0, 1, 2)) if w[1] > now)


def _name_of(run_id, at):
    """그 실행이 든 시간대의 이름 — 기록 id 가 시작한 로컬 시각이다. 그 사이 설정을 바꿔 시간대 밖이 됐어도 바로 앞 시작의 날짜를 낸다."""
    t = _dt.datetime.strptime(run_id, "%Y%m%d-%H%M%S")
    return (t.date() if t.strftime("%H:%M") >= at else t.date() - _dt.timedelta(days=1)).isoformat()


def settings(conn):
    import defaults
    return {"on": bool(defaults.get(conn, "update.auto_install")), "at": defaults.get(conn, "update.auto_at"),
            "hours": int(defaults.get(conn, "update.auto_hours"))}


# ── 상태 ────────────────────────────────────────────────────────────────

def path():
    return os.path.join(updateinfo.state_dir(), "auto.json")


def read_state():
    """`auto.json` — 열쇠 다섯을 늘 든다. 없거나 깨졌으면 빈 값이고, 한 칸이 깨졌으면 그 칸만 비운다."""
    try:
        with open(path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError):
        d = None
    d = d if isinstance(d, dict) else {}
    out = {k: d[k] if isinstance(d.get(k), str) else "" for k in ("window", "run", "told")}
    w, f = d.get("wait"), d.get("failed")
    good_wait = (isinstance(w, dict) and type(w.get("at")) is int and w.get("kind") in WAITS
                 and isinstance(w.get("window"), str) and isinstance(w.get("what"), str))
    good_fail = isinstance(f, dict) and type(f.get("to")) is int and isinstance(f.get("run"), str)
    return {**out, "wait": {k: w[k] for k in ("at", "window", "kind", "what")} if good_wait else None,
            "failed": {"to": f["to"], "run": f["run"]} if good_fail else None}


def _save(st):
    """바뀌었을 때만 원자 쓰기(임시 파일 + `os.replace`)."""
    if st == read_state():
        return
    os.makedirs(updateinfo.state_dir(), mode=0o700, exist_ok=True)
    tmp = f"{path()}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, path())


# ── 실행 기록에서 되짚기 ────────────────────────────────────────────────

def _runs(now):
    """실행 기록, 새것부터 — 도는 것이 있으면 맨 앞이다. 끝을 못 적고 죽은 것은 실패로 든다."""
    done, last = updaterun.history(now=now), updaterun.latest()
    if last and updaterun.running(last, now=now):
        return [last] + [r for r in done if r["id"] != last["id"]]
    return done


def _mine(runs):
    """저절로 띄운 것만 — 배포 잠금에 밀려 아무것도 안 해 본 것은 뺀다."""
    return [r for r in runs if r.get("by") == updaterun.AUTO and r.get("cause") != updaterun.LOCK]


def _fold(st, runs, at):
    """기록을 상태에 얹는다(파일은 안 쓴다). 몇 번을 되풀이해도 같은 값이다."""
    if any(r["id"] == st["run"] and r.get("cause") == updaterun.LOCK for r in runs):
        st["window"] = st["run"] = ""                       # 밀린 것은 시작한 것이 아니다 — 같은 시간대에 다시 본다
    mine = _mine(runs)
    if mine and mine[0]["id"] > st["run"]:                  # 띄우고 못 적은 채 죽은 회차의 것이다
        st["run"], st["window"] = mine[0]["id"], _name_of(mine[0]["id"], at)
        if st["wait"] and updaterun.new_id(st["wait"]["at"]) <= st["run"]:
            st["wait"] = None
    # 마지막 하나만 보면 안 된다 — 실패한 뒤 누른 「다시 시도」가 잠금에 밀렸으면 그 앞의 실패를 놓친다
    for r in reversed(runs):
        to, bad = r.get("to_full"), st["failed"]
        if r.get("cause") == updaterun.LOCK or type(to) is not int or bad and r["id"] <= bad["run"]:
            continue
        if r.get("state") == updaterun.FAILED:
            st["failed"] = {"to": to, "run": r["id"]}
        elif r.get("state") == updaterun.DONE and bad and to >= bad["to"]:
            st["failed"] = None
    return st


def _failed_before(st, status):
    """이 목표가 실패한 버전인가. 공개 갈래는 확인 창보다 새 것을 받다 실패할 수 있어 그 아래도 막고, 팀 갈래는 팀이 버전을 낮출 수 있어
    같은 번호만 막는다."""
    bad, to = st["failed"], status["latest"]["number"]
    return bool(bad) and (to == bad["to"] if status["channel"] == updateinfo.TEAM else to <= bad["to"])


# ── 끝난 것 알리기 ──────────────────────────────────────────────────────

def _tell(conn, rec, now):
    """알림 한 건 → 매듭지었나. 발송이 졌으면 거짓이다. 음소거처럼 사람이 고른 설정이 막은 것은 매듭이다. 조용시간은 부르는 쪽이 같은
    `now` 로 쟀다 — 여기서 다른 때로 재면 경계에서 묶음으로 샌다."""
    import notify
    from repo_state import josa
    to = rec.get("to") or ""
    how = {"url": URL, "dedup": f"autoupdate:{rec['id']}", "same_row": True, "conn": conn,
           "now": _dt.datetime.fromtimestamp(now).isoformat(timespec="seconds")}
    if rec["state"] == updaterun.DONE:
        hm = _dt.datetime.fromisoformat(rec["ended"]).astimezone().strftime("%H:%M")
        n = rec.get("issues")
        title = f"관제소를 {rec.get('from')} 에서 {josa(to, '으로', '로')} 올렸다"
        body = hm if n is None else f"이슈 {n}건이 들어왔다 · {hm}"
        return any(notify.emit_detail("update_done", title, body=body, about=title, gist=body, **how))       # (갔나, 막은 까닭)
    why = (rec.get("why") or "까닭은 실행 로그에 있다").rstrip(". ")
    title = f"관제소 {to} 깔기 실패, {updaterun.STEPS[rec['step'] - 1]} 단계에서 멈췄다"
    body = f"{why}. {josa(to, '은', '는')} 다시 저절로 깔지 않는다"
    return any(notify.emit_detail("update_fail", title, body=body, prio=4, about=title, gist=body, **how))


def _settle(conn, st, now, at):
    """첫 걸음 — 지난 회차가 띄운 것을 거둔다. 설정을 껐거나 시간대 밖이어도 한다."""
    import batch
    runs = _runs(now)
    _save(_fold(st, runs, at))
    ended = [r for r in reversed(_mine(runs)) if r["state"] != updaterun.RUNNING and r["id"] > st["told"]]
    # 조용시간에 보내면 「밤사이 1건」 묶음에 들어가 무엇이 바뀌었는지 안 보인다
    if not ended or batch._in_quiet(conn, _dt.datetime.fromtimestamp(now)):
        return
    for r in ended:
        # 조용시간 사이에 사람이 직접 올렸으면 「다시 저절로 깔지 않는다」가 틀린 말이 된다
        if (r["state"] == updaterun.DONE or st["failed"]) and not _tell(conn, r, now) \
                and updateinfo._age_s(r["ended"], now) < TELL_S:
            return                      # 다음 회차가 다시 낸다
        st["told"] = r["id"]
        _save(st)


# ── 회차 ────────────────────────────────────────────────────────────────

def _busy_word(row):
    """`hold.busy` 의 한 줄 → 사람 말."""
    prog = row.removeprefix("프로그램 ").split(" ")[0] if row.startswith("프로그램 ") else ""
    if row.startswith(("머지", "게이트")) or prog == "merge_worker.py":
        return "머지"
    if row == "배포" or prog in ("deploy-console", "update-run"):
        return "배포"
    if prog == "batch.py":
        return "배치"
    if row == "사본 회차" or prog == "console-copy":
        return "사본 보내기"
    return "못 잰 일" if "모른다" in row else "관제소 일"


def _busy(conn):
    """잇달아 보아도 남는 도는 일. 머지 워커와 배치의 타이머도 5분 박자라, 할 일 없이 1~2초 도는 회차가 이 점검과 같은 초에 뜬다(확인
    회차에서 두 번 이어 봤다). 한 번만 보면 아무 일 없는 관제소가 시간대를 놓친다."""
    import hold
    rows = hold.busy(conn)
    for _ in range(LOOKS - 1):
        if not rows:
            break
        _nap(LOOK_GAP_S)
        rows = hold.busy(conn)
    return rows


def _wait(st, now, window, kind, what=""):
    st["wait"] = {"at": now, "window": window, "kind": kind, "what": what}
    _save(st)
    return f"wait:{kind}"


def _skip(st, name):
    st["wait"] = None           # 깔 것이 없으니 기다리는 것도 없다
    _save(st)
    return f"skip:{name}"


def _round(conn, now):
    st, cfg = read_state(), settings(conn)
    _settle(conn, st, now, cfg["at"])
    if not cfg["on"]:
        return "skip:off"
    win = window_at(now, cfg["at"], cfg["hours"])
    if win is None:
        return "skip:window"
    if st["window"] == win[0]:
        return "skip:begun"
    # 「새 버전 저절로 확인」을 꺼 둔 관제소도 여기서는 확인한다 — 깔려면 알아야 한다
    chk = updateinfo.read_check()
    if chk["error"] or updateinfo._age_s(chk["at"], now) >= updateinfo.settings_now()["check_every"] * 60:
        updateinfo.check_now(now)
    status = updateinfo.status(conn)
    if not status["newer"]:
        return _skip(st, "same")
    if _failed_before(st, status):
        return _skip(st, "failed")
    # 망이 없는 줄 알면서 시작하면 받기에서 져 이 버전이 막힌다. 팀 갈래는 서버가 안 닿아도 마지막으로 안 팀 버전을 받는다
    if status["channel"] != updateinfo.TEAM and (err := updateinfo.read_check()["error"]):
        return _wait(st, now, win[0], "block", err.split(" — ")[0])
    if rows := _busy(conn):
        return _wait(st, now, win[0], "busy", _busy_word(rows[0]))
    # `now` 는 5분 점검이 시작한 때라, 앞 일이 도는 사이에 친 글은 앞날로 보인다 — 진짜 지금으로도 본다
    if typingmark.recent(now) or typingmark.recent():
        return _wait(st, now, win[0], "typing")
    why = updaterun.precheck()
    if why:
        return _wait(st, now, win[0], "block", why.split(" — ")[0])
    last = updaterun.latest()
    said, rc = updaterun.start(by=updaterun.AUTO)
    # rc 가 0 이 아니어도 기록이 생겼으면 시작한 것이다(띄우기 실패) — 다음 회차가 실패로 거둔다
    run = next((r["id"] for r in _runs(now) if r.get("by") == updaterun.AUTO and r["id"] > (last["id"] if last else "")), "")
    if rc != 0 and not run:
        return _wait(st, now, win[0], "block", said.split(" — ")[0])
    st.update(window=win[0], run=run or st["run"], wait=None)
    _save(st)
    return "started"


def tick(now=None):
    """핵심 tick 일 `auto_update` — 한 일 이름 하나를 낸다: `skip:branch`(공개 설치가 아니다) · `skip:off` · `skip:window`(시간대 밖) ·
    `skip:begun`(이 시간대에 이미 시작했다) · `skip:same`(받을 것이 없다) · `skip:failed`(실패한 버전이다) · `wait:busy` ·
    `wait:typing` · `wait:block`(셋은 5분 뒤 다시 본다) · `started` · `error`. **던지지 않는다** — 실패는 stderr 한 줄이다."""
    try:
        now = int(time.time() if now is None else now)
        if updateinfo.branch()["kind"] != updateinfo.PUBLIC:
            return "skip:branch"
        import tracker
        conn = tracker.connect()
        try:
            return _round(conn, now)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — tick 을 죽이지 않는다
        print(f"[watch] 새 버전 저절로 깔기 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return "error"


# ── 화면 한 줄 ──────────────────────────────────────────────────────────

def _hm(t):
    return time.strftime("%H:%M", time.localtime(t))


def _wait_text(wait, past):
    if wait["kind"] == "block":
        return wait["what"]
    if wait["kind"] == "typing":
        return "누가 글을 쓰는 중이" + ("었다" if past else "다")
    from repo_state import josa
    return f"{josa(wait['what'], '이', '가')} 돌고 있" + ("었다" if past else "다")


def line(conn, st, now=None):
    """업데이트 화면 머리 아래 한 줄 `(굵은 글, 이어지는 글, 아이콘, 색)` — `st` 는 `updateinfo.status` 값. 공개 설치가 아니면 None.
    읽기만 한다. 방금 끝난 기록은 다음 회차를 기다리지 않고 여기서도 얹어 본다."""
    if st["branch"] != updateinfo.PUBLIC:
        return None
    now = int(time.time() if now is None else now)
    cfg = settings(conn)
    if not cfg["on"]:
        return "저절로 깔기 꺼짐", "설정에서 켠다", "cloud_off", _OFF
    if why := updaterun.fixed_why():
        return "저절로 깔지 않는다", why.split(" — ")[0], "pause_circle", _OFF
    cur, after = window_at(now, cfg["at"], cfg["hours"]), next_window(now, cfg["at"], cfg["hours"])
    span = f"{_hm(after[1])}~{_hm(after[2])}"
    if not st["newer"]:
        return "저절로 깔기 켜짐", span, "check_circle", _OK
    from repo_state import josa
    runs = _runs(now)
    mem = _fold(read_state(), runs, cfg["at"])
    head = josa(f"r{st['latest']['number']}", "은", "는")
    if _failed_before(mem, st):
        return f"{head} 저절로 깔지 않는다", "한 번 실패했다. 직접 올리거나 다음 버전을 기다린다", "report_problem", _WARN
    wait = mem["wait"]
    if wait and cur and wait["window"] == cur[0]:
        return ("저절로 깔기 기다리는 중", f"{_wait_text(wait, False)} · {_hm(cur[2])} 까지 5분마다 다시 본다", "hourglass_top", _WARN)
    win = cur if cur and mem["window"] != cur[0] else after
    when = f"{win[0][5:]} {span}"
    begun = next((r["id"] for r in runs if r.get("cause") != updaterun.LOCK), "")
    if wait and updaterun.new_id(wait["at"]) > begun:
        return f"{wait['window'][5:]} 에는 못 깔았다", f"{_wait_text(wait, True)} · 다음은 {when}", "hourglass_top", _WARN
    return f"{head} {when} 에 저절로 깐다", "", "check_circle", _OK
