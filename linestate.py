"""linestate — 원장과 PC 판에서 무거운 시험 줄의 모습(`line`)을 읽는다(이슈 #2669). 글은 `linewords` 가 짓는다.

읽는 길이다 — 원장도 요청도 안 고치고 git·ssh·네트워크를 부르지 않는다. 차례, 갈 수 있는 PC, 묶음, 못 떠남은 다시 세지 않고
`heavyline`·`pcs.line_rows`·`mergebundle.riders`·`linepump` 에 묻는다. 화면이 4초마다 부르니 이슈 제목과 요청은 번호를 모아 한 번에 읽는다."""
import datetime
import json
import re
import sys
import time

import config
import heavyline
import linepump
import lineseat
import mergebundle
import pcrun
import pcs
import pcwait
import tracker

LAST_OK = {"at": 0.0}       # 마지막으로 읽은 때 — 콘솔이 다시 뜨면 모른다
HALT_S = 60                 # 펌프는 `linepump.TICK_S` 마다 모든 자리의 소식을 잇는다 — 이만큼 끊기면 멈춘 것이다
SEEN_S = 1800               # 이 안에 연 이슈를 「보던 이슈」로 표시한다
ENDED_S = 86400
# 앞장 행의 `note` 에 태운 요청을 적는 것은 `merge_worker._board` 다(번호를 `_queue_ids` 가 「·」로 잇는다)
_BUNDLE = re.compile(r"묶음 — 큐 ([0-9]+(?:·[0-9]+)*)")
_MERGE_LABEL = re.compile(r"merge #([0-9]+)\b")
SEATLESS = 10 ** 12         # 자리 없는 요청의 행 번호는 여기에 요청 번호를 더한다 — 온 때가 같으면 이미 선 자리 뒤이고, 워커가 세울 때도 그렇다
# `pc-run` 이 원격을 안 가는 까닭 가운데 종류나 부른 쪽의 말이 아닌 것 — 원격을 잠깐 껐거나 이번 스냅숏이 안 실렸다
_PASSING = ("원격 안 감 — 원격을 꺼 뒀다", "원격 안 감 — 스냅숏")


def _dict(text):
    """원장의 `line` → dict. 비었거나 못 읽으면 빈 dict."""
    try:
        got = json.loads(text) if text else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _line(r):
    """그 행의 `line` 을 읽을 수 있는 꼴로 — 꼴이 어긋난 칸만 버린다. 한 행 때문에 블록이 비지 않게. `refused` 의 때와 `gone`·`none` 은 수다."""
    line = _dict(r["line"])
    if "skip" in line:
        line["skip"] = [n for n in line["skip"] if isinstance(n, str)] if isinstance(line["skip"], list) else []
    if "refused" in line:
        said = line["refused"] if isinstance(line["refused"], dict) else {}
        line["refused"] = {n: at for n, at in said.items() if isinstance(at, (int, float))}
    for key in ("gone", "none"):
        if key in line and not isinstance(line[key], (int, float)):
            line[key] = 0
    return line


def _sound(r):
    """`pcs.line_rows` 가 읽을 수 있는 꼴의 행. 못 읽는 `line` 은 「갈 곳을 모른다」(빈 `can`)로 눕힌다."""
    if not r["line"]:
        return r
    return {**r, "line": json.dumps({"tower": False, "remote": False, "skip": [], **_line(r)})}


def _epoch(stamp):
    try:
        return time.mktime(time.strptime(stamp or "", "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return 0


def _merge_no(r):
    """그 머지 행의 요청 번호 — 자리의 이름, 없으면 라벨. 머지가 아니거나 번호를 모르면 0."""
    if r["caller"] != "merge":
        return 0
    what, n = lineseat.parse(r["waiter"]) or ("", 0)
    if what == "merge":
        return n
    m = _MERGE_LABEL.match(r["label"])
    return int(m.group(1)) if m else 0


def _aboard(note):
    """그 앞장 행에 마지막으로 태운 요청 번호들 — 다시 집힌 자리에는 앞 판의 글이 남는다."""
    found = _BUNDLE.findall(note)
    return [int(n) for n in found[-1].split("·")] if found else []


def _requests(conn, ids):
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["id"]: r for r in conn.execute(f"SELECT id, issue_id, state FROM merge_request WHERE id IN ({marks})", sorted(ids))}


def _ledger(conn, now, halted):
    """줄에 있는 원장 행. 펌프가 멈췄으면 소식이 묵은 자리도 남긴다 — 안 남기면 줄이 빈 것처럼 보인다."""
    rows = pcs.live_runs(conn, now)
    if halted:
        fresh = {r["id"] for r in rows}
        rows += [r for r in pcs.live_runs(conn, 0) if r["state"] == "queued" and r["waiter"] and r["id"] not in fresh]
    return sorted(rows, key=lambda r: r["id"])


def _halted(conn, now):
    """펌프가 멈춘 때(epoch), 안 멈췄으면 0. 펌프는 회차마다 모든 자리의 소식을 이으니 가장 묵은 것이 멈춘 때다 — 가장 새것을 보면 멈춘 뒤에
    선 자리 하나가 멈춤을 가린다."""
    oldest = conn.execute("SELECT MIN(beat) FROM pc_run WHERE state='queued' AND waiter != ''").fetchone()[0]
    return oldest if oldest is not None and now - oldest > HALT_S else 0


def _terms(conn, repo):
    """그 저장소의 요청이 줄에 설 때 말할 것 → `{"kind", "tower", "remote"}`. 워커가 세울지 미리 모르면 None: 짧은 점검이 있어 전체 시험이 들지
    모르거나(`quick`) 게이트가 없거나, 정지했거나, 앞 머지가 확인 불가라 워커가 건너뛴다. 값은 `merge_worker._line_stand` 와 같다 — 머지 트리
    대신 저장소 체크아웃에서 원격 클라이언트를 본다."""
    import merge_worker             # 지연 import — 무거운 모듈
    import work
    spec = config.merge_repo(repo)
    if (not spec or not spec.get("gate") or spec.get("quick") or spec.get("light") or merge_worker._halt_reason(conn, repo)
            or work.open_rows(conn, "merge_local", repo=repo, default_repo=config.MERGE_REPO_DEFAULT)):
        return None
    remote = merge_worker._remote_enabled(spec, spec["path"])
    kind = next(iter(spec["remote"].get("args") or ()), "gate") if remote else "gate"
    return {"kind": kind, "tower": not remote or pcs.can_use_tower(repo, kind), "remote": remote}


def _post_merge(conn, repo, spec):
    """그 저장소의 차례를 미리 못 그리나 — 도는 요청이 없는데 배포가 돌거나 명시 `--repo` 워커가 있거나(`merge_rows._post_why` 와 같은 판정),
    집이 다른 PC 인데 거기서 도는지 모른다."""
    import merge_queue
    import merge_worker
    import mergehome
    if any(merge_queue._repo_of(q) == repo for q in tracker.merge_reqs(conn, "running")):
        return False
    return (repo in (merge_queue.worker_lanes() or ())
            or bool((spec or {}).get("home")) and mergehome.running(repo) is None
            or bool(merge_queue._deploying() and merge_worker.deploy_spec(spec)))


def _seatless(conn, ledger, now):
    """줄에 설 것인데 아직 자리가 없는 승인된 요청의 행(원장 꼴) — 워커는 저장소마다 하나라, 게이트가 도는 동안 등록한 요청은 그 게이트가 끝나야
    자리를 받는다. 그때 설 차례를 미리 그린다. 원장에는 쓰지 않는다. `ledger` 는 원장의 행이고 거기 있는 요청은 뺀다. 머지 뒤 작업 동안은
    워커가 다음 자리를 안 세우니 그 저장소 것도 뺀다 — 불린 머지 자리가 있으면 그 작업이 아니다."""
    import merge_queue              # 지연 import — 순환 피하기
    out, terms = [], {}
    seated = {_merge_no(r) for r in ledger}
    calling = {r["repo"] for r in ledger if r["caller"] == "merge" and r["called"] and 0 <= now - r["called"] < heavyline.CALL_S}
    for q in tracker.merge_reqs(conn, "approved"):
        if q["id"] in seated or merge_queue.is_held(q) and not merge_queue.line_talk(q):
            continue
        repo = merge_queue._repo_of(q)
        if repo not in terms:
            terms[repo] = _terms(conn, repo)
            if terms[repo] and repo not in calling and _post_merge(conn, repo, config.merge_repo(repo)):
                terms[repo] = None
        if terms[repo] is None:
            continue
        t = terms[repo]
        try:                        # `pcs._came` 과 같은 온 때 — 요청마다 다시 묻지 않는다
            came = int(datetime.datetime.fromisoformat(q["created"]).timestamp())
        except ValueError:
            came = int(now)
        out.append({"id": SEATLESS + q["id"], "state": "queued", "pc": "", "repo": repo, "kind": t["kind"], "caller": "merge",
                    "label": f"merge #{q['id']} {q['branch']}", "issue_id": q["issue_id"], "waiter": f"merge:{q['id']}", "came": came,
                    "bump": q["bump"] or 0, "called": 0, "started": "", "queued": q["created"], "sha": "", "same": "", "rides": 0,
                    "note": "", "line": json.dumps({"tower": t["tower"], "remote": t["remote"], "skip": [], "gone": 0})})
    return out


def _marks(r, board, now, can):
    """원장의 `line`·`note` → 행의 칸. 갈 수 있는 곳의 말은 자리가 처음 말한 것(`seat`)이 먼저다 — `line` 은 회차마다 센 값으로 덮인다."""
    line = _line(r)
    seat = line.get("seat")
    if seat is None and r["waiter"] and "gone" in line:      # 펌프가 아직 안 물은 자리 — `lineseat.stand` 가 적은 것이 그 말이다
        seat = line
    if isinstance(seat, dict):
        tower, remote = bool(seat.get("tower")), bool(seat.get("remote"))
        here_only = not remote
    else:
        # `pc-run` 의 `remote` 는 지금 받는 다른 PC 가 없어도 거짓이다. 아예 못 가는 것은 `note` 에 「원격 안 감」으로 남긴다
        tower, remote = bool(line.get("tower")), bool(line.get("remote")) or bool(line) and "원격 안 감" not in r["note"]
        here_only = (bool(line) and not line.get("remote") and "원격 안 감 — " in r["note"]
                     and not any(why in r["note"] for why in _PASSING))
    gone = line.get("gone") or 0
    here = {p["name"] for p in board if p.get("ssh") == "local"}
    # `skip` 은 옛 판이거나 사이트 값이 빈 PC(`pcrun.line_flags`)와 거절한 PC 다 — 거절한 PC 는 곧 다시 부르니 갈 수 있는 곳이다. `seat` 이
    # 없는 `pc-run` 의 행은 거절을 `refused` 에 안 남겨 둘을 못 가른다 — 그 `skip` 으로는 아무 PC 도 빼지 않는다
    never = set(line.get("skip") or ()) - set(line.get("refused") or ()) if isinstance(seat, dict) else set()
    return {"cands": [p["name"] for p in board if (tower if p.get("ssh") == "local" else remote) and p["name"] not in never],
            "here_only": here_only, "refused": linepump._refused(line, now),
            "gone": gone, "none": line.get("none") or 0, "alone": bool(line.get("alone")),
            "fallback": bool(gone and now - gone >= pcrun.DOWN_GRACE_S and isinstance(seat, dict) and not tower and here & set(can))}


def _ride(conn, waiting, specs, bundle):
    """머지를 묶는 저장소의 기다림마다 함께 갈 수 있는 앞 요청의 번호를 `ride` 에 적는다. 앞에서부터 앞장을 세우고
    `mergebundle.riders` 가 태우는 것을 뺀 나머지에서 다음 앞장을 세운다."""
    mine = {r["reqs"][0]["id"]: r for r in waiting
            if r["cls"] == "merge" and r["waiter"] and (specs.get(r["repo"]) or {}).get("gate_bundle")}
    if len(mine) < 2 or bundle < 2:
        return
    # 진 요청은 혼자 돌 까닭을 보는 데만 쓴다 — `mergebundle.alone` 이 읽는 것은 같은 저장소의 혼자 진(`pack` 이 제 번호) 요청뿐이라
    # 실패 내력 전체를 4초마다 읽지 않는다. 빈 저장소 칸은 기본 저장소다
    repos = sorted({r["repo"] for r in mine.values()})
    solo = conn.execute(f"SELECT * FROM merge_request WHERE state='failed' AND pack = CAST(id AS TEXT) "
                        f"AND COALESCE(NULLIF(repo, ''), ?) IN ({','.join('?' * len(repos))})", (config.MERGE_REPO_DEFAULT, *repos))
    reqs = tracker.merge_reqs(conn, "approved") + [dict(q) for q in solo]
    by_id = {q["id"]: q for q in reqs}
    taken = set()
    for n, lead in mine.items():
        if n in taken or n not in by_id:
            continue
        taken.add(n)
        for q in mergebundle.riders(by_id[n], [q for q in reqs if q["id"] not in taken], {}, bundle):
            taken.add(q["id"])
            if q["id"] in mine:
                mine[q["id"]]["ride"] = lead["no"]


def _board(conn, now):
    """PC 판. 표본 스레드가 없는 프로세스(미리 짓기 `prebuild_worker`)의 `pcs.current_board` 는 모든 PC 가 「안 쟀다」라 까닭이 틀린다 —
    그때는 콘솔이 30초마다 `pcs.json` 에 적는 표본을 읽는다. 도는 일과 빈 자리는 파일이 아니라 지금 원장에서 센다. 파일이 없거나
    묵었으면 `current_board` 그대로다."""
    import defaults
    if not pcs.SAMPLER.view():
        data = pcs.read_state() or {}
        ts = data.get("ts")
        if isinstance(ts, (int, float)) and abs(now - ts) <= pcs.STATE_FRESH_S:
            states = {p["name"]: {k: p.get(k) for k in ("kind", "err", "at", "last_ok_at", "sample")}
                      for p in data.get("pcs") or () if p.get("kind")}
            return pcs.board(pcs.rows(conn), states, now, runs=pcs.live_runs(conn, now), busy_load=defaults.get(conn, "pc.busy_load"))
    return pcs.current_board(now)


def read(conn, now=None, board=None):
    """줄의 모습 → `line`(dict). `now` 는 epoch 초, `board` 가 None 이면 `_board`. 못 읽으면 던진다."""
    import defaults
    now = time.time() if now is None else now
    board = _board(conn, now) if board is None else board
    on = bool(defaults.get(conn, "line.on"))
    after_merge = defaults.get(conn, "line.after_merge")
    hot_wait = defaults.get(conn, "line.hot_wait") * 60
    bundle = defaults.get(conn, "line.bundle")
    halted = _halted(conn, now) if on else 0
    ledger = {r["id"]: r for r in _ledger(conn, now, halted)}
    if on:
        ledger.update((r["id"], r) for r in _seatless(conn, list(ledger.values()), now))
    rows = pcs.line_rows([_sound(r) for r in ledger.values()], board, now, hot_wait=hot_wait, join=defaults.get(conn, "line.join"))

    held = [r for r in rows if r["running"] or heavyline.holds(r, now)]
    running_ids = {r["id"] for r in held}
    aboard = {r["id"]: _aboard(ledger[r["id"]]["note"]) for r in held if r["cls"] == "merge"}
    numbers = {i: _merge_no(r) for i, r in ledger.items()}
    requests = _requests(conn, {n for n in numbers.values() if n} | {n for ns in aboard.values() for n in ns})

    def waits(rid):
        """기다리는 줄에 세울 자리인가 — 묶음에 탔거나(`running`) 이미 내려간 요청의 자리는 `queued` 로 남아도 줄이 아니다."""
        req = requests.get(numbers[rid]) if ledger[rid]["waiter"] and numbers[rid] else None
        return rid not in running_ids and (req is None or req["state"] == "approved")

    if on:
        queued = [r for r in heavyline._waiting(rows, now, after_merge) if waits(r["id"])]
    else:
        queued = sorted(({"id": x["id"], "pc": x["pc"], "came": _epoch(x["queued"]), "can": [x["pc"]] if x["pc"] else [], "same": ""}
                         for x in pcwait.waits(list(ledger.values()), now) if waits(x["id"])), key=lambda r: (r["came"], r["id"]))

    specs = {}
    for r in ledger.values():
        if r["repo"] not in specs:
            specs[r["repo"]] = config.merge_repo(r["repo"])
    own = {numbers[r["id"]] for r in held}                  # 제 행으로 도는 요청은 남의 묶음에 안 붙인다
    tied = {}
    for r in ledger.values():
        if r["state"] == "queued" and r["rides"]:
            tied.setdefault(r["rides"], []).append(r)

    def row(x):
        r = ledger[x["id"]]
        n = numbers[r["id"]]
        reqs = []
        if r["caller"] == "merge":
            others = [m for m in aboard.get(r["id"], ()) if m != n and m not in own
                      and m in requests and requests[m]["state"] in ("running", "merged")]
            reqs = [{"id": m, "issue_id": requests[m]["issue_id"] if m in requests else r["issue_id"], "title": ""}
                    for m in [n, *others]]                  # 번호를 모르는 머지 실행은 0 이다
        issues = [q["issue_id"] for q in reqs] or [r["issue_id"]]
        issues += [t["issue_id"] for t in tied.get(r["id"], ())]
        return {"id": r["id"], "key": f"ln-mq{n}" if n else f"ln-{r['id']}", "cls": r["caller"], "repo": r["repo"],
                "repo_label": (specs[r["repo"]] or {}).get("label") or r["repo"], "kind": r["kind"], "label": r["label"],
                "waiter": r["waiter"], "sha": r["sha"], "issue_ids": list(dict.fromkeys(i for i in issues if i is not None)),
                "reqs": reqs, "title": "", "pc": x["pc"], "state": "", "came": x["came"], "called": r["called"], "started": 0.0,
                "riders": len(tied.get(r["id"], ())), "no": 0, "can": list(x["can"]), "same": x["same"], "late": False, "ride": 0,
                "away": x.get("away", ""),
                **_marks(r, board, now, x["can"])}

    running = [{**row(x), "state": "run" if x["running"] else "called",
                "started": _epoch(ledger[x["id"]]["started"]) if x["running"] else 0.0} for x in sorted(held, key=lambda x: x["id"])]
    waiting = []
    for i, x in enumerate(queued):
        w = row(x)
        if on:
            w.update(no=i + 1, late=heavyline._late(x, now))
        else:
            w["cands"] = list(w["can"])
        waiting.append(w)
    if on:
        _ride(conn, waiting, specs, bundle)

    both = running + waiting
    titles = tracker.issue_titles(conn, [i for r in both for i in r["issue_ids"]])
    for r in both:
        r["title"] = titles.get(r["issue_ids"][0], "") if r["issue_ids"] else ""
        r["titles"] = {i: titles.get(i, "") for i in r["issue_ids"]}       # 매인 호출의 이슈는 요청에 없어 여기서만 안다
        for q in r["reqs"]:
            q["title"] = titles.get(q["issue_id"], "")

    stuck = None
    if on:
        try:
            got = linepump.stuck(conn, now, board, after_merge, hot_wait)
        except (ValueError, KeyError, TypeError) as e:          # 못 읽는 `line` 이 섞였다 — 알림 한 줄만 빠진다
            print(f"linestate: 못 떠남을 못 쟀다({type(e).__name__}: {e})", file=sys.stderr)
            got = None
        if got and got["row"]["id"] in {r["id"] for r in waiting}:
            stuck = got["row"]["id"]

    line = {"on": on, "now": now, "halted": halted, "pcs": board, "hot_wait": hot_wait, "bundle": bundle,
            "skip_ahead": defaults.get(conn, "line.skip") == "next", "after_merge": after_merge,
            "speed": pcs.line_speed(conn, now), "stuck": stuck, "running": running, "waiting": waiting}
    LAST_OK["at"] = now
    return line


def safe(conn, now=None, board=None):
    """`read` 인데 못 읽으면 None — 블록만 「못 읽음」이고 나머지 화면은 선다."""
    try:
        return read(conn, now, board)
    except Exception as e:  # noqa: BLE001 — 줄 자료 하나가 화면을 세우지 않는다
        print(f"linestate: 줄을 못 읽었다({type(e).__name__}: {e})", file=sys.stderr)
        return None


def for_view(conn, now=None, board=None, line=...):
    """머지 표·내보내기 까닭·PC 탭이 겹쳐 그릴 때의 꼴 — 줄이 꺼졌으면 None(지금 글), 켜졌는데 못 읽었으면 `{"unread": True}`, 아니면
    `line`. 같은 요청에서 이미 읽었으면 `line` 으로 넘겨받아 다시 안 읽는다(그 값이 None 이면 못 읽은 것이다)."""
    import defaults
    if not defaults.get(conn, "line.on"):
        return None
    if line is ...:
        line = safe(conn, now, board)
    return {"unread": True} if line is None else line


def for_page(board):
    """`for_view` 를 연결째 — 현황 PC 탭용. `board` 는 카드가 그리는 판이라 두 수가 어긋나지 않는다. 판을 못 읽었으면 None(화면이 그 말을
    한다). DB 를 못 열거나 설정을 못 읽으면 `{"unread": True}` — None 은 줄이 꺼진 것을 읽었을 때다. 모르는 채 「받는다」라고 하지 않는다."""
    if board is None:
        return None
    try:
        conn = tracker.connect()
        try:
            return for_view(conn, board=board)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 줄 자료 하나가 PC 탭을 세우지 않는다
        print(f"linestate: 줄을 못 읽었다({type(e).__name__}: {e})", file=sys.stderr)
        return {"unread": True}


def mine(conn, line, user_id, now, asked=0):
    """화면에 표시할 이슈 — 주소로 온 것(`asked`), 없으면 그 사람이 `SEEN_S` 안에 연 것 가운데 줄에 있는 가장 최근 것, 없으면 0."""
    if asked:
        return asked
    ids = sorted({i for r in line["running"] + line["waiting"] for i in r["issue_ids"]}) if line and user_id else []
    if not ids:
        return 0
    got = conn.execute(f"SELECT issue_id FROM issue_seen WHERE user_id=? AND seen_at >= ? AND issue_id IN ({','.join('?' * len(ids))}) "
                       "ORDER BY seen_at DESC LIMIT 1", (user_id, pcs._stamp(now - SEEN_S), *ids)).fetchone()
    return got["issue_id"] if got else 0


def ended(conn, iid, now):
    """`ENDED_S` 안에 끝난 그 이슈의 마지막 시험 → `{"at": epoch, "word"}`, 없으면 None. 앞 호출에 매인 것과 묶음에 탄 요청은 앞 행의
    판정을 읽는다. 돌다 끊긴 `pc-run` 시험은 「판정 없음」이다. 돌지 않고 거둔 자리는 시험이 아니다 — 큐의 자리(`waiter`)를 거둔 것도
    게이트 없이 끝난 것이라 세지 않는다."""
    asked = {r["id"] for r in conn.execute("SELECT id FROM merge_request WHERE issue_id=?", (iid,))}
    for r in conn.execute("SELECT * FROM pc_run WHERE (state IN ('done','failed') AND (started != '' OR rides != 0) "
                          "OR state='cancelled' AND waiter = '' AND started != '') AND ended >= ? "
                          "ORDER BY ended DESC, id DESC", (pcs._stamp(now - ENDED_S),)):
        if r["issue_id"] != iid and not asked.intersection(_aboard(r["note"])):
            continue
        said = (r["rides"] and conn.execute("SELECT rc FROM pc_run WHERE id=?", (r["rides"],)).fetchone()) or r
        word = "판정 없음" if r["state"] == "cancelled" else {0: "초록", 1: "빨강"}.get(said["rc"], "판정 없음")
        return {"at": _epoch(r["ended"]), "word": word}
    return None
