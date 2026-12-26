"""linepump — 무거운 시험 줄의 펌프(이슈 #20701, 설계 4.2·4.4). 콘솔의 스레드 하나가 `TICK_S` 마다 돈다.

`pc-run` 은 붙어서 제 차례를 묻지만, 머지 워커와 배치 작업은 자리(`lineseat`)만 두고 떠난다. 펌프가 그 행들을 대신해 소식을 잇고,
차례를 묻고, 불리면 부른 쪽을 띄운다. 띄운 부름은 `fired` 에 적는다 — 콘솔 둘이 겹쳐 돌아도 한 부름에 한 번만 띄운다.
갈 PC 가 하나도 없는 채 `pcrun.DOWN_GRACE_S` 가 이어진 자리는 차례 없이 띄운다(`alone`) — 붙어 기다리는 `pc-run` 의 `line_blind` 와 같다.
줄을 끄면 자리를 모두 거두고 옛 방식으로 띄운다.
집(이슈 #20676) 때문에 머지가 `STUCK_S` 동안 선 것도 여기서 알린다(`_tell_away`) — 줄을 꺼도, 자리가 없는 요청이어도."""
import contextlib
import json
import os
import sys
import threading
import time
import traceback

import config
import heavyline
import lineseat
import owner
import pcrun
import pcs
import sitecfg
import wdhome
import work

TICK_S = 10             # 회차 간격
STUCK_S = 3600          # 줄의 맨 앞이 이만큼 못 떠나면 알린다
FREED_S = 60            # 시험이 끝난 지 이만큼 안이면 빈 PC 로 안 본다 — 붙어 있는 맨 앞이 5초 간격으로 물어 곧 받아 간다
TOLD = "못 떠난다고 알렸다"


def _try(what, fn, *args, **kw):
    """띄우기 하나 → 됐나. 던져도 나머지 자리가 막히지 않는다."""
    try:
        return bool(fn(*args, **kw))
    except Exception:  # noqa: BLE001 — 한 자리의 실패가 다른 자리를 세우지 않는다
        print(f"linepump: {what} 실패", file=sys.stderr)
        traceback.print_exc()
        return False


def _seats(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM pc_run WHERE state='queued' AND waiter != '' ORDER BY id")]


def _useless(conn, row):
    """기다릴 까닭이 사라졌으면 그 까닭, 아니면 빈 글."""
    what, n = lineseat.parse(row["waiter"]) or ("", 0)
    if what == "merge":
        import merge_worker         # 지연 import — 무거운 모듈
        req = conn.execute("SELECT state, repo, issue_id FROM merge_request WHERE id=?", (n,)).fetchone()
        if req is None or req["state"] not in ("approved", "running"):
            return "머지 요청이 대기에서 내려갔다"
        if merge_worker._halt_reason(conn, req["repo"]) and merge_worker._halt_issue(conn, req["repo"]) != req["issue_id"]:
            return "머지 큐가 정지했다"
        if work.open_rows(conn, "merge_local", repo=req["repo"], default_repo=config.MERGE_REPO_DEFAULT):
            return "앞 머지가 확인 불가라 저장소 큐가 섰다"          # 워커가 건너뛴다(`merge_worker.settle_uncertain` 의 `blocked`)
        return ""
    if what in ("job", "publish"):
        import tracker
        job = tracker.batch_job(conn, n)
        return "" if job and (job["enabled"] or lineseat.by_hand(row["line"])) else "배치 작업이 꺼졌거나 지워졌다"
    return "모르는 자리다"


def _launch(row, rid, pc, spawn_merge, launch_job):
    """자리의 주인을 띄운다 → 띄웠나. 차례표 없이 띄우면 `rid=0`, 자리는 있는데 차례가 없으면(`alone`) `pc=""` 다."""
    what, n = lineseat.parse(row["waiter"])
    if what == "merge":
        return _try("머지 워커 띄우기", spawn_merge, row["repo"])
    return _try("배치 작업 띄우기", launch_job, n, rid, pc, "publish" if what == "publish" else "")


def _release(conn, now, spawn_merge, launch_job):
    """줄이 꺼졌다 — 자리를 모두 거두고 옛 방식으로 띄운다 → 거둔 행 id 들."""
    out, repos = [], set()
    for r in _seats(conn):
        useless = _useless(conn, r)
        if not lineseat.drop(conn, r["id"], "줄이 꺼졌다", now=now):
            continue
        out.append(r["id"])
        if useless or r["caller"] == "merge" and r["repo"] in repos:        # 저장소의 워커 하나가 그 저장소 요청을 모두 본다
            continue
        if r["caller"] == "merge":
            repos.add(r["repo"])
        if not _launch(r, 0, "", spawn_merge, launch_job):
            print(f"linepump: 줄을 끄며 거둔 자리를 못 띄웠다 — {r['repo']} {r['waiter']}", file=sys.stderr)
    return out


def _refused(line, now):
    """그 자리를 거절한 지 `pcrun.TIGHT_RETRY_S` 가 안 된 PC → 거절한 때. 바로 다시 부르면 메모리가 모자란 PC 를 회차마다 두드린다."""
    said = line.get("refused")          # 꼴이 어긋난 칸은 거절이 없던 것으로 — 한 행 때문에 펌프와 화면이 터지지 않게
    return {pc: at for pc, at in (said.items() if isinstance(said, dict) else ())
            if isinstance(at, (int, float)) and now - at < pcrun.TIGHT_RETRY_S}


def _unseen(p):
    """아직 안 쟀을 뿐인 PC 인가 — 콘솔이 막 떴다. 못 가는 PC 인지 모른다."""
    return [r["code"] for r in p.get("reasons") or []] == ["unseen"]


def _ask(row, board, now, beat):
    """그 자리가 지금 갈 수 있는 곳 → `pcs.run_turn` 의 인자들. 자리를 잡을 때 말한 것은 `line` 의 `seat` 에 따로 둔다 — `run_turn` 이 회차마다
    센 값으로 덮어써서, 안 두면 갈 PC 가 없던 한 회차가 그 자리를 끝까지 바꿔 놓는다. `beat` 는 이 회차 앞의 소식이다.

    `line` 에 함께 남기는 것: `gone` 은 다른 PC 에만 가는 머지에 받는 다른 PC 가 없기 시작한 때, `none` 은 이 머신까지 쳐도 갈 PC 가 없기
    시작한 때다. 이어진 시간만 센다. `alone` 은 `none` 이 `pcrun.DOWN_GRACE_S` 를 넘었다는 표지다(`lineseat.seats` 의 `blind`)."""
    if row["caller"] == "merge" and (home := (config.MERGE_REPOS.get(row["repo"]) or {}).get("home")):
        import mergehome            # 함수 안 — 집이 있는 머지 행에서만 쓴다
        if not mergehome.halted(row["repo"], home):         # 못 도는 집의 자리는 까닭이 풀리기를 기다린다
            board = pcs._seen_from(board, home)
    line = json.loads(row["line"])
    seat = line.get("seat") or {"tower": line["tower"], "remote": line["remote"]}
    flags, unseen = {"tower": seat["tower"], "remote": False, "skip": []}, False
    if seat["remote"]:
        kinds = ((config.MERGE_REPOS.get(row["repo"]) or {}).get("pcrun") or {}).get("kinds") or {}
        if row["kind"] in kinds:
            blocked = pcrun.remote_blocker(kinds[row["kind"]], row["repo"], sitecfg.get)
            flags = pcrun.line_flags(kinds[row["kind"]], board, row["repo"], sitecfg.get, tower=seat["tower"], blocked=blocked)
            unseen = not blocked and any(_unseen(p) for p in board if p.get("ssh") != "local")

    def since(key, missing):
        """없기 시작한 때, 없지 않으면 0. 펌프가 쉬던 동안은 재지 않았으니 처음부터 센다."""
        return (now - beat <= pcs.RUN_STALE_S and line.get(key) or int(now)) if missing else 0

    def goes(tower):
        return bool(heavyline.eligible({"cls": "merge"}, board, now, **{**flags, "tower": tower}))
    far_merge = row["caller"] == "merge" and not seat["tower"]
    gone = since("gone", far_merge and not unseen and not goes(False))
    if far_merge:                           # 받는 다른 PC 가 이어서 없었을 때만 이 머신을 준다
        flags["tower"] = bool(gone) and now - gone >= pcrun.DOWN_GRACE_S
    unseen = unseen or any(_unseen(p) for p in board if p.get("ssh") == "local")
    none = since("none", (far_merge or seat["tower"]) and not unseen and not goes(True))
    alone = bool(none) and now - none >= pcrun.DOWN_GRACE_S
    refused = _refused(line, now)           # 위의 셈 뒤에 뺀다 — 거절한 PC 는 없는 PC 가 아니다
    extra = {"gone": gone, "none": none, "alone": alone, "seat": seat, "refused": refused}
    return {**flags, "skip": sorted({*flags["skip"], *refused}), "extra": extra, "seat": row}


def _fire(conn, rid, spawn_merge, launch_job):
    """불린 자리의 주인을 띄운다 → 이번에 띄웠나. 띄우기 앞에 그 부름을 `fired` 로 집어 겹쳐 도는 콘솔이 또 띄우지 않게 하고,
    못 띄웠으면 도로 놓아 다음 회차가 다시 띄운다."""
    row = conn.execute("SELECT * FROM pc_run WHERE id=? AND state='queued' AND waiter != '' AND called > 0 AND fired != called", (rid,)).fetchone()
    if row is None:
        return False
    won = conn.execute("UPDATE pc_run SET fired=called WHERE id=? AND state='queued' AND waiter=? AND called=? AND fired != called",
                       (rid, row["waiter"], row["called"])).rowcount
    conn.commit()
    if not won:
        return False
    if _launch(row, rid, row["pc"], spawn_merge, launch_job):
        return True
    conn.execute("UPDATE pc_run SET fired=0 WHERE id=? AND fired=?", (rid, row["called"]))
    conn.commit()
    return False


def _fire_alone(conn, row, now, repos, spawn_merge, launch_job):
    """받는 PC 가 하나도 없는 자리의 주인을 차례 없이 띄운다 → 이번에 띄웠나. 이 머신에서 다른 시험이 돌면 자리로 돌아오므로 `CALL_S` 에 한 번만
    띄운다(못 띄웠어도). 저장소의 워커 하나가 그 저장소 자리를 모두 보니 `repos` 에 든 저장소는 또 안 띄운다."""
    won = conn.execute("UPDATE pc_run SET fired=? WHERE id=? AND state='queued' AND waiter=? AND fired<=?",
                       (int(now), row["id"], row["waiter"], int(now) - heavyline.CALL_S)).rowcount
    conn.commit()
    if not won or row["caller"] == "merge" and row["repo"] in repos:
        return False
    if row["caller"] == "merge":
        repos.add(row["repo"])
    return _launch(row, row["id"], "", spawn_merge, launch_job)


def stuck(conn, now, board, after_merge, hot_wait):
    """줄의 맨 앞이 온 지 `STUCK_S` 를 넘겼는데 도는 시험을 기다리는 것도 아니면 `{"row": 원장 행, "free": 비어 있는 갈 PC, "refused"}`,
    아니면 None. 알림(`_tell_stuck`)과 화면(`linestate`)이 함께 읽는다 — 알렸다는 표지는 보지 않는다."""
    if any(_unseen(p) for p in board):
        return None                     # 갈 PC 가 없는 것인지 모른다
    live = {r["id"]: r for r in pcs.live_runs(conn, now)}
    rows = pcs.line_rows(live.values(), board, now, hot_wait=hot_wait)
    front = min((r for r in rows if not r["running"] and not r.get("away")), key=lambda r: heavyline.order_key(r, after_merge), default=None)
    if front is None or now - front["came"] <= STUCK_S or heavyline.holds(front, now):
        return None
    held = [r for r in rows if heavyline.holds(r, now)]
    free = [n for n in front["can"] if n not in {r["pc"] for r in held}]
    if front["can"] and not free or front["cls"] == "merge" and any(r["cls"] == "merge" and r["repo"] == front["repo"] for r in held):
        return None
    me = live[front["id"]]
    line = json.loads(me["line"])
    if any(line.get(k) and now - line[k] < pcrun.DOWN_GRACE_S for k in ("gone", "none")):
        return None                     # 곧 이 머신을 받거나 차례 없이 뜬다(`_ask`)
    fresh = me["queued"] > pcs._stamp(now - STUCK_S)            # 오래된 요청이라도 줄에 선 지는 얼마 안 됐다
    here = next((p["name"] for p in board if p.get("ssh") == "local"), "")
    if line.get("alone") and (fresh or any(r["running"] and r["pc"] == here for r in rows)):
        return None                     # 차례 없이 띄우고 있다 — 이 머신에서 도는 시험이 끝나면 돈다
    refused = _refused(line, now)
    if refused and fresh:
        return None                     # 거절 한 번은 멈춘 것이 아니다
    if free and conn.execute("SELECT 1 FROM pc_run WHERE pc != '' AND ended >= ? LIMIT 1", (pcs._stamp(now - FREED_S),)).fetchone():
        return None
    return {"row": me, "free": free, "refused": refused}


def _tell_stuck(conn, now, board, after_merge, hot_wait, emit):
    """`stuck` 이면 한 번 알린다. 알린 표지는 알림이 돌아온 뒤 그 행의 `note` 에 남긴다 — 그 사이에 죽어 또 부르는 것은 `dedup` 이 거른다."""
    got = stuck(conn, now, board, after_merge, hot_wait)
    if got is None or TOLD in got["row"]["note"]:
        return
    me, free, refused = got["row"], got["free"], got["refused"]
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    why = (f"{repo_state.josa('·'.join(free), '이', '가')} 비었는데 시작하지 못했다" if free
           else f"{repo_state.josa('·'.join(refused), '이', '가')} 거절했다" if refused else pcrun.NO_PC)
    try:
        emit("batch", "무거운 시험 줄이 멈췄다", prio=4, about="무거운 시험 줄", gist="무거운 시험 줄의 맨 앞이 한 시간 넘게 못 떠난다",
             body=f"맨 앞 시험이 {int(now - me['came']) // 60}분째 못 떠난다 — {why} · {me['repo']} {me['label'] or me['kind']}",
             url=f"{config.OPS_SVC_BASE.rstrip('/')}/infra/pc", dedup=f"line-stuck:{me['id']}")
    except Exception:  # noqa: BLE001 — 알림이 터져도 줄은 돈다. 표지를 안 남겨 다음 회차가 다시 알린다
        traceback.print_exc()
        return
    conn.execute("UPDATE pc_run SET note=CASE WHEN note='' THEN ? ELSE note || ' · ' || ? END WHERE id=? AND instr(note, ?)=0",
                 (TOLD, TOLD, me["id"], TOLD))
    conn.commit()


def _may_stand():
    """집이 다른 PC 인 저장소가 있거나 있었을 수 있나 — 관제소 PC 하나면 DB 를 안 묻는다."""
    if any(spec.get("home") for spec in config.MERGE_REPOS.values()):
        return True
    import sessguard
    with contextlib.suppress(sessguard.RegistryError):
        return sessguard.has_far()
    return False


def _standing(conn):
    """집 때문에 선 머지 → (`{집: {저장소: 막힌 까닭, 안 닿을 뿐이면 빈 글}}`, 닿는지 못 물은 집들)."""
    import mergehome
    import sessguard
    out, unknown = {}, set()
    for repo, spec in config.MERGE_REPOS.items():
        home = spec.get("home") or ""
        if not home or not conn.execute("SELECT 1 FROM merge_request WHERE repo=? AND state IN ('approved','running')", (repo,)).fetchone():
            continue
        why = mergehome.barred(repo)
        if not why:
            try:
                if not sessguard.away_why(home):
                    continue
            except sessguard.RegistryError:
                unknown.add(home)
                continue
        out.setdefault(home, {})[repo] = why
    return out, unknown


def _away_text(conn, home, repos):
    """알림의 본문 — 어느 PC 의 어느 저장소이고 무엇을 하면 되나."""
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    minutes = STUCK_S // 60
    out = []
    if away := [r for r, why in repos.items() if not why]:
        out.append(f"{repo_state.josa(home, '이', '가')} 닿지 않아 {'·'.join(away)} 의 머지가 {minutes}분 넘게 섰다 — {home} 의 전원과 네트워크를 본다"
                   "(`bin/pc-link status`). 이어지면 저절로 다시 돈다")
    hub = conn.execute("SELECT name FROM pc WHERE ssh='local'").fetchone()
    out += [f"{why}: `bin/pc home {r} {hub[0] if hub else '<관제소 PC 이름>'}`" for r, why in repos.items() if why]
    return " / ".join(out)


def _tell_away(conn, now, emit):
    """집 때문에 선 지 `STUCK_S` 가 지난 머지를 집마다 한 번 알린다. 설정 `retract.AWAY_KEY` 의 표 `{집: {since, dedup, told}}` 가 그 시작과
    알림을 든다 — 다시 움직이면 표에서 빠지고, 거두기(`retract`)는 표에 없는 dedup 을 해소로 본다."""
    if not _may_stand():
        return
    import retract
    import tracker
    was = retract.away_homes(conn) or {}
    standing, unknown = _standing(conn)
    seen = {h: v for h, v in was.items() if h in unknown}           # 못 물은 집은 그대로 둔다 — 풀린 것이 아니다
    for home, repos in standing.items():
        seen[home] = entry = was.get(home) or {"since": int(now), "dedup": f"{retract.AWAY_HEAD}{home}:{int(now)}", "told": False}
        if entry["told"] or now - entry["since"] < STUCK_S:
            continue
        try:
            emit("blocked", "머지가 섰다", prio=4, about=f"머지 · {home}", gist=f"{home} 때문에 머지가 한 시간 넘게 섰다",
                 body=_away_text(conn, home, repos), url=f"{config.OPS_SVC_BASE.rstrip('/')}/merge", dedup=entry["dedup"])
            seen[home] = {**entry, "told": True}
        except Exception:  # noqa: BLE001 — 알림이 터져도 줄은 돈다. 다음 회차가 다시 알린다
            traceback.print_exc()
    if seen != was:
        tracker.setting_set(conn, retract.AWAY_KEY, json.dumps(seen, sort_keys=True))


def tick(conn, now, *, board, spawn_merge, launch_job, emit):
    """펌프 한 회차 → `{"called": 이번에 띄운 행 id 들, "dropped": 거둔 행 id 들}`.

    `spawn_merge(repo)`·`launch_job(jid, rid, pc, step)` 은 띄웠으면 참이다. 차례표가 없으면 `rid=0, pc=""`, 차례 없이 띄우는 자리면
    `pc=""` 만이다. `step` 은 `""` 이나 `"publish"`."""
    import defaults
    _tell_away(conn, now, emit)
    if not defaults.get(conn, "line.on"):
        return {"called": [], "dropped": _release(conn, now, spawn_merge, launch_job)}
    called, dropped, beat, repos = [], [], {}, set()
    for r in _seats(conn):
        why = _useless(conn, r)
        if why and lineseat.drop(conn, r["id"], why, now=now):
            dropped.append(r["id"])
        beat[r["id"]] = r["beat"]
    # 차례를 묻기 앞에 모두의 소식을 잇는다 — 콘솔이 쉬던 사이 묵은 앞 자리를 건너뛰고 뒤의 것이 불리지 않게
    conn.execute("UPDATE pc_run SET beat=? WHERE state='queued' AND waiter != ''", (int(now),))
    conn.commit()
    after_merge = defaults.get(conn, "line.after_merge")
    rows = [r for r in pcs.live_runs(conn, now) if r["state"] == "queued" and r["waiter"]]
    for r in sorted(rows, key=lambda r: heavyline.order_key({**r, "cls": r["caller"]}, after_merge)):
        ask = _ask(r, board, now, beat.get(r["id"], now))
        turn = pcs.run_turn(conn, r["id"], now=now, board=board, **ask)
        if turn and (_fire(conn, r["id"], spawn_merge, launch_job) if turn["pc"] else
                     ask["extra"]["alone"] and _fire_alone(conn, r, now, repos, spawn_merge, launch_job)):
            called.append(r["id"])
    _tell_stuck(conn, now, board, after_merge, defaults.get(conn, "line.hot_wait") * 60, emit)
    return {"called": called, "dropped": dropped}


def _spawn_merge(repo):
    import merge_queue
    return merge_queue.spawn_worker(repo)


def _launch_job(jid, rid, pc, step):
    import batch
    return batch.launch_line_job(jid, rid, pc, step)


def _live_db(path):
    """운영 자리의 트래커 DB 인가 — 사본 콘솔과 시험은 DB 를 제 자리로 돌린다."""
    return os.path.realpath(path) == os.path.realpath(wdhome.path("tracker.db"))


def one_round(now):
    """관제소 PC 의 운영 DB 에서만 한 회차. 운영 DB 를 떠 간 사본 콘솔이 돌면 그 안의 요청으로 진짜 저장소에 머지 워커를 띄운다."""
    import defaults
    import notify
    import tracker
    if not owner.state().here or not _live_db(tracker.DB_PATH):
        return
    conn = tracker.connect()
    try:
        on = defaults.get(conn, "line.on")
        pcrun.remember_line(on)         # 콘솔을 거치지 않는 맨 `pytest`(`fullslots`)도 켜고 끈 것을 한 회차 안에 안다
        if on or _seats(conn) or _may_stand():
            tick(conn, now, board=pcs.current_board(now) if on else [], spawn_merge=_spawn_merge, launch_job=_launch_job, emit=notify.emit)
    finally:
        conn.close()


def _loop():
    while True:
        try:
            one_round(time.time())
        except Exception:  # noqa: BLE001 — 한 회차가 터져도 고리는 산다. 자리는 DB 에 있어 다음 회차가 잇는다
            traceback.print_exc()
        time.sleep(TICK_S)


_THREAD = None


def start_thread():
    """콘솔이 뜰 때 부른다(`console._line_pump`) — 데몬 스레드 `line-pump`. 다시 불러도 도는 것 하나다."""
    global _THREAD
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, name="line-pump", daemon=True)
        _THREAD.start()
    return _THREAD
