"""상태 줄 머지 칸의 수집기(이슈 #1862) — 도는 머지 요청의 진행률 재료와 게이트 장비 부하를 캐시 JSON 하나에 쓴다.

상태 줄(`statusline-command.sh`)은 3초마다, 세션마다 뜨는 셸이라 import 도 ssh 도 못 한다. 그래서 일을 둘로 나눈다.

- **대기 수는 상태 줄이 DB 에서 바로 센다**(질의 한 줄). 이 모듈은 세지 않는다 — 캐시가 늦으면 수가 틀리기 때문이다.
- **도는 요청의 재료는 이 모듈이 낸다**: 시작 시각·보통 시간·지금 단계는 `merge_progress.band()` 를 그대로 부른다.
  관제소 머지 띠와 같은 숫자여야 해서 식을 새로 쓰지 않는다. 진행률(경과 ÷ 보통)은 상태 줄이 렌더마다 지금 시각으로
  계산한다 — 그래야 캐시가 10초 늦어도 진행률은 3초마다 움직인다.
- 부하는 게이트가 도는 장비의 1분 loadavg ÷ 코어 수(`load_pct`)와 그 게이트 몫 CPU(`gate_pct`, 같은 분모)다.
  로컬 게이트는 `merge_worker._low_prio_prefix` 가 사용자 매니저의 `esqgate.slice` 아래 scope 로 띄우므로 그 slice 의
  cgroup 이 곧 게이트 몫이다(머지 워커 유닛 `merge-worker.service` 는 timer tick 이라 게이트 동안 죽어 있다 — 독립 리뷰
  2026-11-16 실측). 저장소별 레인이 로컬 게이트를 동시에 돌리면(claude 게이트 + edge 로컬 폴백) **두 게이트의 합**이다 —
  그래서 같은 장비의 로컬 게이트는 같은 게이트 몫을 보인다. main 전체 시험과 발행의 시험(3시간마다, 이슈 #20121)도 같은 slice 라
  게이트와 겹친 동안에는 함께 더해진다.
  원격 게이트의 클라이언트는 `bin/pc-run`(등록 PC 보내기, 이슈 #20228 판 3) 하나다 — PC 실행 원장(`pc_run`)에서 이 요청의 도는
  행의 PC 를 찾고, 그 PC 의 부하는 `pcs.json` 보드의 표본(없으면 이름만)에서 읽는다. ssh 도 실행 관리자도 부르지 않는다.
  `gate_pct` 는 두 수집 사이 `usage_usec` 의 차이라 첫 수집에는 없다. 옛 remote-run 실행 관리자 길(`ls` 로 실행을 찾아 cgroup 을
  ssh 로 읽기)과 laptop-run 의 `lt` 이름 길은 판 6 에서 걷었다.

**DB 에 쓰지 않는다.** 요청 행은 읽기 전용 연결로 읽고, 저장소 spec 은 조립해 둔 사본(`config.merge_repo(fresh=False)`)
으로 읽는다 — `merge_worker._spec()` 은 머지 일 밖에서 `fresh=True` 탐침(git + `executor_repo` UPDATE)을 하므로 부르지
않는다(독립 리뷰 2026-11-16, DB 사본 해시로 재현).
같은 캐시를 여러 세션이 보므로 수집기는 `flock` 으로 하나만 돈다(잠겼으면 그냥 끝난다). 관제소 모듈 import(약 90ms)는
그 잠금 **뒤에** 한다 — 수집이 길어지는 동안 세션마다 뜨는 수집기가 import 만 하고 끝나지 않게.
"""
import datetime as dt
import fcntl
import json
import os
import sqlite3
import sys
import time

CACHE_NAME = "claude-statusline-merge.json"
GATE_SLICE = "esqgate.slice"             # `merge_worker._low_prio_prefix` 의 --slice 값
LAPTOP_HOST = "lt"                       # laptop-run 게이트의 장비 이름(상태 줄 두 글자 — 사용자 확정 #1874) — 머지 큐 줄 판이 노트북 레인 이름에 쓴다
PREV_MAX_SEC = 60                        # 이보다 오래된 직전 수집과는 게이트 몫을 재지 않는다(몇 분 평균이 「지금」이 된다)


def cache_path(env=None):
    env = os.environ if env is None else env
    return os.path.join(env.get("XDG_RUNTIME_DIR") or "/tmp", CACHE_NAME)


def host_label(nodename):
    """이 머신의 짧은 이름 — `<사용자>-hp` → `hp`. 상태 줄 폭이 좁아 원격 호스트 이름(`lg`)과 같은 길이로 맞춘다."""
    short = nodename.split(".")[0]
    return short.rsplit("-", 1)[-1] or short


# ── 부하 읽기 ──────────────────────────────────────────────────────────────────

def parse_cpu_usec(text):
    """cgroup `cpu.stat` 글 → usage_usec(int) 또는 None."""
    for line in (text or "").splitlines():
        k, _, v = line.partition(" ")
        if k == "usage_usec" and v.strip().isdigit():
            return int(v)
    return None


def gate_slice_stat(uid=None):
    uid = os.getuid() if uid is None else uid
    return "/sys/fs/cgroup/user.slice/user-%d.slice/user@%d.service/%s/cpu.stat" % (uid, uid, GATE_SLICE)


def probe_local(stat_path=None, host=None):
    """이 장비의 부하와 로컬 게이트 slice 의 누적 CPU. slice 가 아직 없으면(게이트가 한 번도 안 돎) usec 은 None.
    `host` 를 주면 장비 이름을 그 값으로 적는다(등록 PC 이름 — pc-run 갈래)."""
    usec = None
    try:
        with open(stat_path or gate_slice_stat(), encoding="utf-8") as f:
            usec = parse_cpu_usec(f.read())
    except OSError:
        usec = None
    return {"host": host or host_label(os.uname().nodename), "run": GATE_SLICE, "load1": os.getloadavg()[0],
            "ncpu": os.cpu_count() or 1, "usec": usec}


def _remote_client(row):
    """그 요청 저장소의 원격 길 — (spec 의 remote 사전, 클라이언트 파일 이름 `pc-run`·'').

    spec 은 **조립해 둔 사본**으로 읽는다(`fresh=False`) — `merge_worker._spec()` 은 머지 일 밖에서 탐침으로 git 을
    돌리고 tracker.db 에 쓴다. 수집기는 늘 새 프로세스라 사본이 묵을 일도 없다."""
    import config
    import merge_worker
    spec = config.merge_repo(merge_worker._repo_key(row)) or {}
    remote = spec.get("remote") or {}
    return remote, os.path.basename(remote.get("client") or "")


def _is_pcrun(client):
    import merge_worker
    return client == os.path.basename(merge_worker.PCRUN_CLIENT)


def _pcs_board():
    """`pcs.json` 의 보드 행들, 못 읽으면 []."""
    import pcs
    board = (pcs.read_state() or {}).get("pcs")
    return [r for r in board if isinstance(r, dict) and r.get("name")] if isinstance(board, list) else []


def remote_host_names(repo_key):
    """그 저장소 원격 게이트의 장비 이름 목록 — pc-run 이면 `pcs.json` 보드에서 이 관제소 자신(`ssh == "local"`)이 아닌
    PC 이름들(차례대로). 원격이 아니거나 파일을 못 읽으면 [].
    관제소 머지 큐 줄 판이 장비 이름을 고를 때 쓴다(#2413 판 3 — 화면 길에서만)."""
    if _is_pcrun(_remote_client({"repo": repo_key})[1]):
        return [r["name"] for r in _pcs_board() if r.get("ssh") != "local"]
    return []


def probe_pcrun(conn, row, now=None):
    """pc-run 게이트의 부하 — 원장에서 이 요청(`merge #<번호> …` 라벨)의 도는 행의 PC 를 찾아 보드 표본으로 낸다.
    행이 없거나 beat 가 `pcs.RUN_STALE_S` 보다 묵었으면(부른 쪽이 죽었다) None. 그 PC 가 이 관제소 자신(`ssh == "local"`)이면
    로컬 게이트 slice 도 같이 잰다. 표본의 코어 수가 1 보다 작으면 이름만 낸다(나눗셈이 캐시 쓰기를 깨지 않게)."""
    import pcs
    now = time.time() if now is None else now
    got = conn.execute("SELECT pc FROM pc_run WHERE caller='merge' AND state='running' AND label LIKE ? AND beat >= ? "
                       "ORDER BY id DESC LIMIT 1", ("merge #%d %%" % row["id"], int(now) - pcs.RUN_STALE_S)).fetchone()
    pc = got[0] if got else None
    if not pc:
        return None
    entry = next((r for r in _pcs_board() if r["name"] == pc), {})
    if entry.get("ssh") == "local":
        return probe_local(host=pc)
    sample = entry.get("sample")
    try:
        load1, ncpu = float(sample["load"][0]), int(sample["nproc"])
    except (TypeError, KeyError, IndexError, ValueError):
        return {"host": pc}
    return {"host": pc, "load1": load1, "ncpu": ncpu} if ncpu >= 1 else {"host": pc}


# ── 모으기 ─────────────────────────────────────────────────────────────────────

def gate_pct(prev, cur, now_epoch):
    """두 수집 사이 게이트 몫 CPU(장비 코어 수 분모 %). 같은 요청·같은 호스트·같은 실행이고 직전 수집이
    `PREV_MAX_SEC` 안일 때만 잰다 — 렌더가 몇 분 쉬었다 오면 그 몇 분의 평균이 「지금」 값으로 뜬다."""
    if not prev or cur.get("usec") is None or prev.get("usec") is None:
        return None
    if (prev.get("host"), prev.get("run")) != (cur.get("host"), cur.get("run")):
        return None
    d_t, d_u = now_epoch - (prev.get("at") or 0), cur["usec"] - prev["usec"]
    if d_t <= 0.5 or d_t > PREV_MAX_SEC or d_u < 0:
        return None
    return int(round(min(100.0, d_u / (d_t * 1e6 * cur["ncpu"]) * 100)))


def collect(conn, now_epoch, prev=None, probe=None):
    """캐시 사전. `probe(row, band)` 는 부하 읽기(시험이 갈아 끼운다) — {"host","load1","ncpu","usec"[,"run"]},
    장비 이름만 아는 {"host"}(보드에 표본이 없는 PC), 또는 None."""
    import merge_progress as mp
    import tracker
    probe = probe or (lambda row, b: _probe(row, b, conn))
    now = dt.datetime.fromtimestamp(now_epoch)
    before = {r.get("rid"): r for r in (prev or {}).get("running") or []}
    out = {"at": now_epoch, "running": []}
    for row in tracker.merge_reqs(conn, "running"):
        b = mp.band(conn, row["id"], now, with_next=False)
        if b is None:
            continue
        normal = b.get("normal") or {}
        item = {"rid": row["id"], "issue": row["issue_id"], "repo": b["repo"], "where": b["where"],
                "start_epoch": b["start_epoch"], "normal_sec": normal.get("sec"), "seed": bool(normal.get("seed")),
                "stage": (b.get("current") or {}).get("name"), "at": now_epoch}
        got = probe(row, b)
        if got:
            item["host"] = got["host"]
        if got and got.get("load1") is not None:
            item.update(run=got.get("run"), ncpu=got["ncpu"], usec=got.get("usec"),
                        load_pct=int(round(min(999.0, got["load1"] / got["ncpu"] * 100))))
            item["gate_pct"] = gate_pct(before.get(row["id"]), item, now_epoch)
        out["running"].append(item)
    return out


def _probe(row, b, conn=None):
    if b.get("where") == "remote":
        if conn is not None and _is_pcrun(_remote_client(row)[1]):
            return probe_pcrun(conn, row)
        return None                                    # pc-run 이 아닌 원격은 없다(판 6) — 부하를 모른다
    return probe_local()


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def read_cache(path=None):
    """캐시 사전을 읽기만 한다(없음·깨짐·사전 아님 → None). 관제소 머지 큐 줄 판의 부하 칸이 쓴다(#2413 판 3 —
    신선도는 그리는 쪽이 `at` 과 `PREV_MAX_SEC` 로 가른다)."""
    return _read_json(path or cache_path())


def _write_json(path, obj):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def main(argv=None):
    path = (argv or sys.argv[1:] or [cache_path()])[0]
    lock = open(path + ".lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                                  # 다른 세션의 수집기가 돈다
    try:
        import tracker                            # 관제소 모듈은 잠금 뒤에 싣는다(모듈 머리말)
        conn = sqlite3.connect("file:%s?mode=ro" % tracker.DB_PATH, uri=True, timeout=2)
        conn.row_factory = sqlite3.Row
        try:
            data = collect(conn, time.time(), _read_json(path))
        finally:
            conn.close()
        _write_json(path, data)
    except Exception as e:                        # 상태 줄 뒤에서 도는 일이라 남길 자리가 캐시뿐이다
        _write_json(path, {"at": time.time(), "running": [], "error": "%s: %s" % (type(e).__name__, e)})
        return 1
    finally:
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
