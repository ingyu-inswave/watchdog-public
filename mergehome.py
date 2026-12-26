"""mergehome — 머지가 도는 PC 를 따라간다(이슈 #20676). 집(`repo.home`)이 이 PC 면 아무것도 안 하고, 작업자면 그 PC 에 시키거나 묻는다.

- **띄우기**는 부탁 `merge_spawn` 이다. 몸통은 거기서 `merge_queue.spawn_here` 를 부른다. 두 번 가도 해가 없다 — 둘째 워커는 머지 잠금을 못 잡고 나간다.
- **집이 안 닿으면 요청은 그대로 기다린다.** 다시 깨우는 것은 관제소의 5분 점검(`merge_worker --tick`)이고, 다른 저장소는 그대로 간다.
- **막이는 `not_here` 다.** 워커가 머지 잠금을 쥔 뒤에 DB 의 집을 다시 읽는다. 집을 옮기는 쪽(`repohome`)이 옛 집의 잠금을 쥔 채 적으므로, 쥐고 읽은
  값은 놓을 때까지 안 바뀐다.
- **남의 브랜치는 관제소가 날라 준다.** 집은 다른 PC 에 못 닿으므로 `fresh` 가 콘솔의 문 `POST /api/gather/fresh` 를 부른다. 관제소가 원천에서
  받아 집의 `refs/pc/<PC>/heads/` 로 보내고 그 sha 를 답한다. 답을 못 들었거나 답이 집에 놓인 것과 다르면 못 받은 것이다.
- **세션을 띄우는 뒷일은 관제소가 한다.** 수리 세션, 기다리던 이슈 깨우기, 세션과 플러그인의 머지 훅은 집에서 못 띄운다. 집은 요청의 끝
  상태를 적는 그 트랜잭션에 할 일(`debt`)도 적고 문 `POST /api/gather/owed` 로 찌른다(`poke`). 관제소는 하나씩 집어 한다(`pay`). 찌르기를 못
  들었으면 5분 점검이 하고, 집기가 조건부라 두 번 안 한다. 머지 훅은 집의 패스가 끝난 뒤의 일이라 그때 `ready` 로 바꾸고 찌른다. 바꾸기 앞에
  집이 죽었으면 거기서 워커가 안 도는 것을 보고 한다.
- **도는 중인가**는 창구의 `home` 에 묻고 짧게 기억한다. 화면은 기다리지 않는다. 모르면 None 이다.

머지 뒤 배포 명령이 있는 저장소는 작업자가 집이 못 된다(`repohome._stays`). 그래서 「배포 중인가」는 이 PC 의 잠금만 보면 된다."""
import contextlib
import json
import os
import sys
import time
import urllib.error

import config
import farside
import gather
import mirror
import owner

HUB_WORD = "관제소 PC"
LOOK_SEC = 10                   # 물은 답을 새것으로 치는 시간
OLD_SEC = 60                    # 이보다 묵은 답은 모르는 것이다 — 화면을 한동안 안 열었으면 마지막 값이 며칠 전 것일 수 있다
HAND_SEC = 120                  # 관제소가 원천에서 받아 집으로 보내는 시간. 집은 답이 올 틈을 더 기다린다
POKE_SEC = 40                   # 찌르기 — 콘솔이 유닛을 띄우고 답한다
OWED = "merge.owed."            # `setting` 의 열쇠 머리. 뒤는 `<일>.<머지 요청>`, 값은 `{"repo", …}`
TAKEN_SEC = 1800                # 집어 간 프로세스가 이만큼 끝을 안 적으면 죽은 것이다
ORIGIN_SEC = 30                 # 거기서 받은 `origin/*` 를 이 PC 로 옮기는 시간. 못 옮겨도 다리가 곧 한다


def _me():
    me = owner.pc_name()
    if not me and owner.worker():
        raise farside.Failed("이 PC 의 이름을 아직 못 받아 저장소의 집인지 모른다")
    return me


def _others():
    """다른 PC 의 거울이 있나. 못 훑으면 있다고 본다."""
    try:
        return any(pc != mirror.LOOP for pc in mirror.pcs())
    except OSError:
        return True


def _alone(spec):
    """집을 따로 물을 것이 없나 — 관제소 PC 이고, 다른 PC 를 모르고, 적힌 집도 없다. 이 프로세스의 등록 사전에 없는 저장소는 묻는다."""
    return spec is not None and not (spec.get("home") or owner.worker() or _others())


def where(repo):
    """머지가 도는 다른 PC → 작업자의 이름이나 빈 글(관제소 PC). 이 PC 면 None. 모르면 `farside.Failed`."""
    spec = config.MERGE_REPOS.get(repo)
    if _alone(spec):
        return None
    home = gather.home(repo)
    return None if home == _me() else home


def _runs_in(home):
    return f"이 저장소의 머지는 {home or HUB_WORD} 에서 돈다"


def not_here(repo, conn=None, *, settling=False):
    """머지 잠금을 쥔 워커가 이 PC 에서 돌면 안 되는 까닭, 돌아도 되면 빈 글. 집은 DB 의 것이다 — 이 프로세스의 등록 사전은 뜰 때 굳었다.
    `settling` 은 죽은 워커의 머지를 재기 앞이다 — 머지만 막힌 저장소(`barred`)도 여기서 재고 풀어야 집을 되돌린다."""
    spec = config.MERGE_REPOS.get(repo)
    if _alone(spec):
        return ""
    import tracker
    with contextlib.nullcontext(conn) if conn is not None else contextlib.closing(tracker.connect()) as c:
        row = c.execute("SELECT home FROM repo WHERE key=?", (repo,)).fetchone()
    home = row[0] or "" if row else (spec or {}).get("home") or ""
    try:
        if home != _me():
            return _runs_in(home)
    except farside.Failed as e:
        return e.why
    if home and not settling and (why := barred(repo)):
        return why
    if spec is not None and (spec.get("home") or "") != home:
        config.repos_reload()
        if ((config.MERGE_REPOS.get(repo) or {}).get("home") or "") != home:       # 어느 PC 의 브랜치가 제 것인지를 이 사전으로 가른다
            return "이 PC 의 등록 표가 아직 옛 집을 안다 — 다음 점검이 다시 띄운다"
    return ""


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def _stopped(pc):
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    return f"{repo_state.josa(pc, '이', '가')} 닿지 않아 머지가 섰다"


def barred(repo):
    """작업자 PC 에서 머지하면 안 되는 저장소면 그 까닭. 옮긴 뒤에도 선언에 `deploy` 가 생길 수 있다(`repohome._stays` 는 옮길 때만 본다)."""
    if config.SELF_REPO[0] == repo or (config.MERGE_REPOS.get(repo) or {}).get("deploy"):
        return f"{repo} 는 머지 뒤 배포가 {HUB_WORD} 에서 돌아야 해 작업자 PC 에서 머지하지 않는다 — 집을 {HUB_WORD} 로 되돌린다"
    return ""


def halted(repo, pc):
    """집이 작업자 `pc` 인 저장소의 머지가 지금 설 까닭, 없으면 빈 글. DB 를 안 연다 — 줄이 트랜잭션 안에서도 부른다. 닿는지는 다리의
    상태 파일만 본다."""
    import sessguard
    if why := barred(repo):
        return why
    with contextlib.suppress(sessguard.RegistryError):
        if sessguard.away_why(pc):
            return _stopped(pc)
    return ""


def unreachable(pc):
    """집 `pc` 에 지금 닿지 않으면 그 말, 닿으면 빈 글. 못 물었으면 닿는다고 안 한다."""
    import sessguard
    try:
        return _stopped(pc) if sessguard.away_why(pc) else ""
    except sessguard.RegistryError as e:
        return f"{pc} 에 닿는지 모른다 — {e}"


def stuck(repo):
    """집이 다른 PC 인 저장소의 머지가 섰으면 그 말, 아니면 빈 글."""
    with contextlib.suppress(farside.Trouble):
        if pc := where(repo):
            return halted(repo, pc)
    return ""


def _ask(pc, name, repo):
    """부탁 하나 → `(답, 까닭, 했을 수도 있나)`. 답이 있으면 까닭은 빈 글이다."""
    import errand
    if not pc:
        return None, _runs_in(pc), False
    try:
        return errand.call(pc, name, {"repo": repo}), "", False
    except errand.Refused as e:
        return None, _stopped(pc) if e.code == "away" else e.reason, False
    except errand.Unsure as e:
        return None, e.reason, True


def spawn(repo, pc):
    """집 `pc` 에 그 저장소의 워커를 띄운다 → 못 띄운 까닭, 떴으면 빈 글."""
    _got, why, maybe = _ask(pc, "merge_spawn", repo)
    return f"워커가 떴는지 모른다 — {why}" if maybe else why


def push(repo, pc):
    """집 `pc` 에서 기준 브랜치를 push 한다 → `(됐나, git 이 낸 말)`. 됐는지 모르면 None 이고 다시 하지 않는다."""
    got, why, maybe = _ask(pc, "git_push", repo)
    if got is None:
        return None if maybe else False, why
    return bool(got["ok"]), str(got["text"])


def pending(repo, pc, path):
    """집 `pc` 에서 원격을 받고 안 민 커밋을 센다 → `merge_queue.push_pending` 의 답."""
    import fetchstate
    got = {}

    def run(_path, *_args):
        got.clear()
        res, why, _maybe = _ask(pc, "git_fetch", repo)
        got.update(res or {"rc": 1, "out": why})
        if got["rc"] == 0:
            with contextlib.suppress(farside.Trouble):
                gather.pull(repo, pc, sec=ORIGIN_SEC, wait=2)
        return got["rc"], got["out"]
    rc, out = fetchstate.fetch(repo, path, run)
    if rc != 0:
        return None, f"fetch 실패: {out.strip()[:120]}"
    return got["n"], got["why"]


def _look(repo, pc):
    try:
        return farside.ask(pc, "home", {"repo": repo}, timeout=LOOK_SEC)[0].get("busy")
    except farside.Trouble:
        return None


def running(repo):
    """집에서 그 저장소의 워커가 도나 → True·False, 모르면 None, 집이 안 닿으면 그 말(`stuck`). 집이 이 PC 면 `...` 이다 — 부르는 쪽이 여기서 잰다."""
    import cache
    try:
        pc = where(repo)
    except farside.Trouble:
        return None
    if pc is None:
        return ...
    if not pc:
        return None
    if why := stuck(repo):
        return why
    got = cache.cached_nowait(f"merge-home-{repo}-{pc}", lambda: [_look(repo, pc)], ttl=LOOK_SEC)
    return got[0][0] if got and (got[1] or 0) < OLD_SEC else None


def lanes():
    """집이 다른 PC 인 저장소 가운데 거기서 워커가 도는 것."""
    return {k for k, spec in config.MERGE_REPOS.items() if spec.get("home") and running(k) is True}


def unsure():
    """집이 다른 PC 인데 거기서 도는지 모르는 저장소 — 안 닿는 것도 든다. 「안 돈다」가 아니다."""
    return {k for k, spec in config.MERGE_REPOS.items() if spec.get("home") and running(k) not in (True, False, ...)}


def handle_api(action, form, told):
    """`POST /api/gather/fresh`(`repo`·`pc`(빈 글이면 관제소 PC)·`branch`·`wait`)와 `/owed`(`repo`) → `(코드, 사전)`. 부른 PC(`told`)가 그 저장소의
    집일 때만 한다.
    답은 `{"ok": true, "ref", "sha"}` 나 `{"ok": false, "code", "why"}` 다. `code` 의 `away`·`gone` 은 원천의 것이다."""
    if action not in ("fresh", "owed"):
        return 404, {"error": f"모르는 동작: {action}"}
    import pcs
    form = pcs._flat(form)
    key, pc, branch, wait = (str(form.get(k) or "") for k in ("repo", "pc", "branch", "wait"))
    try:
        home = gather._repo(key).home
        if not told or told != home:
            raise farside.Failed(_runs_in(home), "refused")
        if action == "owed":
            import merge_queue
            return 200, {"ok": merge_queue.spawn_owed()}
        if pc == home:
            raise farside.Failed("집의 브랜치는 집이 읽는다", "refused")
        if pc and not owner._PC.fullmatch(pc):
            raise farside.Failed("PC 의 이름이 아니다", "refused")
        ref, sha = gather.hand(key, pc, branch, home, sec=HAND_SEC, wait=min(int(wait), HAND_SEC) if wait.isdecimal() else gather.LOCK_SEC)
    except farside.Trouble as e:
        return 200, {"ok": False, "code": e.code, "why": e.why}
    return 200, {"ok": True, "ref": ref, "sha": sha}


def nudge(repo):
    """집이 다른 PC 면 거기의 워커를 깨우고 참 — 락 밖 머지 훅의 남은 대기는 집이 돈다. 모르면 다음 점검이 다시 본다."""
    try:
        pc = where(repo)
    except farside.Trouble:
        return True
    if pc:
        spawn(repo, pc)
    return pc is not None


def lock_why(repo):
    """머지 락을 쥐고 돌 작업이 이 PC 에서 못 도는 까닭, 돌아도 되면 빈 글."""
    try:
        pc = where(repo)
    except farside.Trouble as e:
        return f"머지 락이 있어야 하는 작업인데 {e.why}"
    return "" if pc is None else f"머지 락이 있어야 하는 작업인데 {_runs_in(pc)} — 여기서는 아직 못 돌린다"


def base_here(repo):
    """집이 작업자인 저장소의 지금 기준 브랜치를 이 PC(관제소)에서 가리키는 ref → `(ref, 그 PC)`. 집이 이 PC 거나 받아 둔 것이 없으면 빈 글 둘이다."""
    with contextlib.suppress(farside.Trouble):
        if pc := where(repo):
            with contextlib.suppress(farside.Trouble):
                gather.pull(repo, pc, sec=ORIGIN_SEC)
            got = gather._repo(repo)
            ref = gather._base_ref(got)
            if gather._refs(got.path, ref).get(ref):
                return ref, pc
    return "", ""


def pay():
    """집이 적어 둔 뒷일을 한다 → 한 일마다 한 줄. 관제소의 5분 점검과 문(`owed`)이 띄운 유닛이 부르고, 둘이 겹쳐도 하나는 한쪽만 집는다. 머지
    훅은 저장소마다 묶어 한 번이다 — 관제소에서 도는 패스와 같다."""
    import tracker
    out = []
    with contextlib.closing(tracker.connect()) as conn:
        todo = {}
        for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY updated, key", (OWED + "%",)).fetchall():
            key, value = r["key"], r["value"]
            try:
                job = json.loads(value)
                bunch = ("hooks", job["repo"], bool(job.get("ready"))) if _what(key) == "hooks" and not job.get("taken") else key
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                out.append(f"{key[len(OWED):]}: 못 읽었다 — {e.__class__.__name__}")
                continue
            todo.setdefault(bunch, []).append((key, value, job))
        for items in sorted(todo.values(), key=lambda x: _what(x[0][0]) == "hooks"):       # 훅은 깨우기 뒤다
            name = ", ".join(key[len(OWED):] for key, _v, _j in items)
            try:
                out.append(f"{name}: {_pay(conn, items)}")
            except Exception as e:  # noqa: BLE001 — 하나의 탈이 나머지를 막지 않는다
                out.append(f"{name}: {e.__class__.__name__}: {e}"[:300])
    return out


def _what(key):
    return key[len(OWED):].partition(".")[0]


def _swap(conn, key, old, new):
    """값이 `old` 일 때만 바꾼다(`new` 가 None 이면 지운다) → 바꿨나."""
    n = conn.execute(*(("DELETE FROM setting WHERE key=? AND value=?", (key, old)) if new is None else
                       ("UPDATE setting SET value=? WHERE key=? AND value=?", (new, key, old)))).rowcount
    conn.commit()
    return n == 1


def _pay(conn, items):
    """`items` 는 함께 할 일들의 `(열쇠, 값, 푼 값)` — 머지 훅만 여럿일 수 있다."""
    import tracker
    what, job = _what(items[0][0]), items[0][2]
    repo = job["repo"]

    def rows(keys):
        return [r for r in (tracker.merge_req(conn, int(key.rpartition(".")[2])) for key in keys) if r]
    if job.get("taken"):
        key, value, _job = items[0]
        if time.time() - job["taken"] < TAKEN_SEC:
            return "하는 중이다"
        if _swap(conn, key, value, None):
            _lost(conn, what, repo, rows([key]), "하다 멈췄다")
        return "하다 멈췄다 — 다시 하지 않는다"
    try:
        if pc := where(repo):
            if what == "hooks" and not job.get("ready") and _look(repo, pc) is not False:
                return "미뤘다 — 집의 패스가 아직 돌거나 도는지 모른다"
            gather.pull(repo, pc, sec=HAND_SEC)
    except farside.Trouble as e:
        if what != "repair":                # 깨어난 세션은 착지한 것을 봐야 한다. 수리는 받아 둔 기준 브랜치로도 된다
            return f"미뤘다 — 집의 착지를 아직 못 받았다: {e.why}"
    mine = {}
    for key, value, one in items:
        taken = json.dumps({**one, "taken": time.time()}, ensure_ascii=False)
        if _swap(conn, key, value, taken):
            mine[key] = taken
    if not mine:
        return "다른 프로세스가 집었다"
    ours = rows(mine)
    try:
        said = _do(conn, what, repo, job, ours) if ours else "머지 요청이 없다"
    except Exception as e:  # noqa: BLE001 — 열쇠는 지운다. 어디까지 했는지 몰라 다시 하면 두 번이 된다
        said = f"{e.__class__.__name__}: {e}"[:200]
        _lost(conn, what, repo, ours, said)
    for key, taken in mine.items():
        _swap(conn, key, taken, None)
    return said


NAMES = {"repair": "수리 세션 띄우기", "resume": "기다리던 이슈 깨우기", "hooks": "머지 뒤 작업"}
_HEADS = {"repair": "[머지 수리 미발사]", "resume": "[머지 재개 실패]"}


def _lost(conn, what, repo, rows, why):
    """하다가 끊긴 뒷일을 이슈에 적고 알린다."""
    import batch
    import merge_worker
    why = f"{why} — 했는지 모른다, 다시 하지 않는다"
    if what == "hooks":
        batch._report_merge_hook_failures(conn, repo, rows, [(NAMES[what], why)])
        return
    name = NAMES.get(what, what)
    for row in rows:
        merge_worker._log(conn, row["issue_id"], f'{_HEADS.get(what, "[머지 재개 실패]")} {row["branch"]} (큐 {row["id"]}) — {name}: {why}')
        merge_worker._notify(row, f"{name} 실패", why, about="", gist=f"머지 뒤 {name}가 도중에 멈췄다 — 했는지 보고 직접 한다")


def _landed(conn, row, sha):
    """집에서 착지한 요청 하나의 치우기와 깨우기를 `merge_worker._finish_merged` 와 같은 차례로 한다. 다른 PC 의 워크트리는 깨운 뒤에
    치운다. 착지 바로 뒤의 것이라 손댄 것도 거기서 백업하고 지운다 — 훑기만 하면 손댄 것은 끝내 남는다."""
    import merge_worker
    later = []
    token = merge_worker._FAR_LATER.set(later)
    try:
        merge_worker.archive_after_merge(conn, row, sha)
        merge_worker._resume_waiters(conn, row, sha)
    finally:
        merge_worker._FAR_LATER.reset(token)
    merge_worker._tidy_later(later)


def _do(conn, what, repo, job, rows):
    import merge_worker
    import tracker
    row = rows[0]
    if what == "repair":
        if row["state"] != "failed":
            return "요청이 이미 다시 갔다"
        if not merge_worker.held_sweeper(tracker.merge_reqs(conn))(row):
            return "그 브랜치가 이미 다시 등록됐거나 오래된 실패다"
        merge_worker.launch_repair(row, job["verdict"], job["detail"])
    elif what == "resume":
        _landed(conn, row, ((row["detail"] or "").split() or [""])[0])
    elif what == "hooks":
        import batch
        return " · ".join(batch.run_merge_hooks(conn, repo, rows, owed=True)) or "돌 것이 없다"
    else:
        return "모르는 일이다"
    return "했다"


# ── 집에서 도는 쪽(워커) ─────────────────────────────────────────────────────

_hubs = {}      # DB → 관제소 PC 의 이름. 콘솔의 답이 말한 것이 이긴다


def hub():
    """관제소 PC 의 브랜치를 받아 두는 칸의 이름."""
    import tracker
    return _hubs.get(tracker.DB_PATH) or _hubs.setdefault(tracker.DB_PATH, gather.hub_name())


def debt(what, repo, rid, **job):
    """관제소가 할 뒷일(`NAMES`) 하나의 `setting` 행 → `(열쇠, 값)`. 같은 요청의 같은 일은 마지막 것 하나다."""
    return f"{OWED}{what}.{int(rid)}", json.dumps({"repo": repo, **job}, ensure_ascii=False)


def forgive(conn, what, rid):
    """적어 둔 뒷일을 거둔다."""
    conn.execute("DELETE FROM setting WHERE key=?", (f"{OWED}{what}.{int(rid)}",))
    conn.commit()


def ready(conn, repo, rids):
    """집의 패스가 끝났다 — 그 머지들의 훅을 이제 해도 된다고 적고 찌른다. 적어 둔 것이 그대로일 때만 바꾼다. 없으면 관제소가 벌써 집었다."""
    for rid in rids:
        key, value = debt("hooks", repo, rid)
        _swap(conn, key, value, debt("hooks", repo, rid, ready=True)[1])
    poke("hooks", repo)


def poke(what, repo):
    """적어 둔 뒷일이 있다고 관제소를 찌른다. 지면 5분 점검이 한다."""
    try:
        with config.cli_request("merge-worker", "api/gather/owed", data={"repo": repo}, timeout=POKE_SEC) as r:
            why = "" if json.loads(r.read()).get("ok") is True else "콘솔이 못 띄웠다"
    except Exception as e:  # noqa: BLE001 — 적어 두었으니 점검이 한다
        why = f"{e.__class__.__name__}: {e}"
    if why:
        print(f"[mergehome] {NAMES[what]}: 관제소를 못 찔렀다({why}) — 5분 점검이 한다", file=sys.stderr, flush=True)


def drop_landed(repo, ref, tip):
    """착지한 남의 브랜치를 받아 둔 `ref` 를 지운다 — 아직 착지한 끝 `tip` 일 때만."""
    top = gather._repo(repo).path
    if tip and ref.startswith("refs/pc/") and gather._refs(top, ref).get(ref) == tip:
        gather._move(top, [(ref, "", tip)], "gather")


def fresh(repo, pc, branch, *, wait):
    """`pc`(빈 글이면 관제소 PC)의 브랜치를 관제소에 시켜 지금 받아 온다 → 받은 끝. 던지는 것은 `gather.pull` 과 같고, 콘솔이 답을 안 했거나 답이
    이상하면 `Failed` 다."""
    import tracker
    gather.clear_way(repo, pc or hub(), gather._names(branch))
    try:
        with config.cli_request("merge-worker", "api/gather/fresh", data={"repo": repo, "pc": pc, "branch": branch, "wait": int(wait)},
                                timeout=HAND_SEC + 30) as r:
            got = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise farside.Failed(f"관제소가 거절했다(HTTP {e.code})") from None
    except Exception as e:  # noqa: BLE001 — 끊김이든 깨진 답이든 못 들은 것이다
        raise farside.Failed(f"관제소의 답을 못 들었다({e.__class__.__name__}: {e})") from None
    got = got if isinstance(got, dict) else {}
    if got.get("ok") is not True:
        kind = {"gone": farside.Gone, "away": farside.Away}.get(got.get("code"), farside.Failed)
        raise kind(str(got.get("why") or "관제소가 까닭을 안 말했다"))
    ref, sha, tail = got.get("ref"), got.get("sha"), f"/heads/{branch}"
    name = ref[8:-len(tail)] if isinstance(ref, str) and ref.startswith("refs/pc/") and ref.endswith(tail) else ""
    if not name or "/" in name or pc and name != pc or not isinstance(sha, str) or not gather.SHA.fullmatch(sha):
        raise farside.Failed("관제소의 답을 못 읽었다")
    if gather._refs(gather._repo(repo).path, ref).get(ref) != sha:
        raise farside.Failed("관제소가 보냈다는 커밋이 이 PC 에 없다")
    if not pc:
        _hubs[tracker.DB_PATH] = name
    return sha


# ── 집에서 도는 쪽(부탁의 몸통 — DB 를 안 연다) ──────────────────────────────

def _mine(repo):
    """이 PC 가 집인 저장소의 `(자리, 기준 브랜치)`. 부탁의 자식은 오래 살아 등록 표를 새로 읽는다."""
    got = gather.rows().get(repo)
    if not got or not got.path or not os.path.isdir(got.path):
        raise farside.Gone("저장소가 없다")
    if not got.home or got.home != _me():
        raise farside.Failed("저장소의 집이 이 PC 라는 말을 아직 못 들었다")
    return got.path, got.base


def do_spawn(repo):
    """→ 떴나."""
    import merge_queue
    _mine(repo)
    return merge_queue.spawn_here(repo)


def do_push(repo):
    import merge_queue
    ok, text = merge_queue.push_out(*_mine(repo))
    return {"ok": ok, "text": text}


def do_fetch(repo):
    """→ `{"rc", "out"}` 은 `git fetch` 의 것, `{"n", "why"}` 는 안 민 커밋의 수와 못 센 까닭."""
    import merge_queue
    top, base = _mine(repo)
    rc, out = merge_queue._git(top, "fetch", "-q", "origin")
    n, why = merge_queue.count_ahead(top, base) if rc == 0 else (None, "")
    return {"rc": rc, "out": out.strip()[-600:], "n": n, "why": why}
