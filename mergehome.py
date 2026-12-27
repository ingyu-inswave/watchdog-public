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
- **머지 알림도 관제소가 보낸다**(`tell`). 작업자에는 발송처가 없다. 요청 하나에 여럿일 수 있어 열쇠에 구별이 하나 더 붙는다. 되풀이 막이와
  조용한 시간은 보낼 때 `notify.emit` 이 지금처럼 잰다. 적은 뒤 요청의 상태가 바뀌었으면 거둔다.
- **도는 중인가**는 창구의 `home` 에 묻고 짧게 기억한다. 화면은 기다리지 않는다. 모르면 None 이다.

- **머지 뒤 배포도 관제소가 한다**(`_ship`). 배포 원본도 상주 사본도 관제소 PC 의 것이다. 배포는 콘솔을 다시 띄우므로 콘솔 안에서도 5분 점검
  안에서도 안 하고, 따로 도는 유닛(`merge_worker --owed`)만 한다. 할 일은 끝난 뒤에 지운다. 도중에 죽은 배포를 다음 점검이 잇기 위해서다."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sys
import time
import typing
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
OWED = "merge.owed."            # `setting` 의 열쇠 머리. 뒤는 `<일>.<머지 요청>[.<구별>]`, 값은 `{"repo", …}`
SHIP_TRIES = 3                  # 한 커밋의 배포가 이만큼 도중에 죽었으면 그만두고 알린다
TELL_AGAIN = 3                  # 보내다 죽은 알림을 다시 집는 횟수. 넘으면 제목과 글을 이슈에 적고 그만둔다
LATE_SEC = 900                  # 집의 착지를 이만큼 못 받으면 배포가 밀렸다고 한 번 알린다
SHIP_SEC = 5                    # 잠깐 쥐었다 놓는 쪽(다른 저장소의 받기)을 기다리는 시간. 배포가 도는 중이면 다음 점검이 다시 한다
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


def not_here(repo, conn=None):
    """머지 잠금을 쥔 워커가 이 PC 에서 돌면 안 되는 까닭, 돌아도 되면 빈 글. 집은 DB 의 것이다 — 이 프로세스의 등록 사전은 뜰 때 굳었다."""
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
    if spec is not None and (spec.get("home") or "") != home:
        config.repos_reload()
        if ((config.MERGE_REPOS.get(repo) or {}).get("home") or "") != home:       # 어느 PC 의 브랜치가 제 것인지를 이 사전으로 가른다
            return "이 PC 의 등록 표가 아직 옛 집을 안다 — 다음 점검이 다시 띄운다"
    return ""


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def _stopped(pc):
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    return f"{repo_state.josa(pc, '이', '가')} 닿지 않아 머지가 섰다"


def halted(pc):
    """집이 작업자 `pc` 인 저장소들의 머지가 지금 설 까닭, 없으면 빈 글. DB 를 안 연다 — 줄이 트랜잭션 안에서도 부른다. 닿는지는 다리의
    상태 파일만 본다."""
    import sessguard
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
            return halted(pc)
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


def wake_after_deploy():
    """관제소의 배포가 끝났거나 그만뒀다 — 승인 행이 남은 다른 PC 의 집마다 워커를 깨운다. 배포 동안 뜬 워커는 그냥 나갔다
    (`merge_worker.deploy_running`). 새 코드가 아직 안 놓인 PC 에는 다리가 부탁을 안 보낸다(`pclink._Code.no`). 못 깨우면 5분 점검이 한다.
    던지지 않는다."""
    if not _others():
        return
    try:
        import tracker
        with contextlib.closing(tracker.connect()) as conn:
            rows = tracker.merge_reqs(conn, "approved")
        for repo in sorted({r["repo"] or config.MERGE_REPO_DEFAULT for r in rows}):
            nudge(repo)
    except Exception as e:  # noqa: BLE001 — 깨우기가 배포의 결과를 바꾸지 않는다
        print(f"[mergehome] 배포 뒤 워커를 못 깨웠다 — 5분 점검이 한다: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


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


def pay(*, deploy=False):
    """집이 적어 둔 뒷일을 한다 → 한 일마다 한 줄. 관제소의 5분 점검과 문(`owed`)이 띄운 유닛이 부르고, 둘이 겹쳐도 하나는 한쪽만 집는다. 머지
    훅과 배포는 저장소마다 묶어 한 번이다 — 관제소에서 도는 패스와 같다.

    `deploy` 는 따로 도는 유닛만 준다. 아니면 배포할 것이 있을 때 그 유닛을 띄운다. 배포를 한 번 했으면 남은 일은 새 유닛에 맡긴다 — 이
    프로세스는 이제 옛 코드다."""
    import merge_queue
    import tracker
    out, hand = [], False
    with contextlib.closing(tracker.connect()) as conn:
        todo = {}
        for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY updated, key", (OWED + "%",)).fetchall():
            key, value = r["key"], r["value"]
            try:
                job = json.loads(value)
                what, repo = _what(key), job["repo"]
                bunch = (what, repo) if what == "deploy" else (what, repo, bool(job.get("ready"))) if what == "hooks" and not job.get("taken") else key
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                out.append(f"{key[len(OWED):]}: 못 읽었다 — {e.__class__.__name__}")
                continue
            todo.setdefault(bunch, []).append((key, value, job))
        for items in sorted(todo.values(), key=lambda x: _kind(_what(x[0][0])).turn):
            name = ", ".join(key[len(OWED):] for key, _v, _j in items)
            ship, went = _what(items[0][0]) == "deploy", False
            if ship and not deploy:
                hand = True
                out.append(f"{name}: 따로 도는 유닛에 시킨다")
                continue
            try:
                said, went = _ship(conn, items[0][2]["repo"]) if ship else (_pay(conn, items), False)
            except Exception as e:  # noqa: BLE001 — 하나의 탈이 나머지를 막지 않는다
                said = f"{e.__class__.__name__}: {e}"[:300]
            out.append(f"{name}: {said}")
            if went:
                hand = conn.execute("SELECT 1 FROM setting WHERE key LIKE ? LIMIT 1", (OWED + "%",)).fetchone() is not None
                break
    if hand:
        merge_queue.spawn_owed()
    return out


def _put(conn, items, **more):
    """배포의 할 일들에 칸을 더 적는다. 다른 칸은 그대로다 — 집이 그사이 `ready` 를 적을 수 있다."""
    cells = [x for k, v in more.items() for x in ("$." + k, json.dumps(v))]
    conn.executemany(f"UPDATE setting SET value=json_set(value{', ?, json(?)' * len(more)}) WHERE key=?", [(*cells, key) for key, _job in items])
    conn.commit()


def _ship(conn, repo):
    """집이 작업자인 저장소의 배포 한 번 → `(한 말, 배포했나)`. 이 PC 의 그 저장소 머지 잠금을 쥐고 한다. 집이 아닌 여기서는 비어 있고, 죽으면 저절로
    풀려 다음 유닛이 잇는다. 이미 떠 있는 배포에 든 착지는 다시 배포하지 않고 끝난 것으로 적는다. 못 받은 착지는 남겨 두고(`_wait`) 받은 것만 한다."""
    import mainfix
    import merge_worker
    import tracker
    lock = merge_worker.acquire_lock(repo)
    if lock is None:
        return "하는 중이다", False
    with lock:
        items = []
        for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY key", (OWED + "deploy.%",)).fetchall():
            with contextlib.suppress(ValueError, AttributeError):
                if (job := json.loads(r["value"])).get("repo") == repo:
                    items.append((r["key"], job))
        if not items:
            return "다른 프로세스가 했다", False
        if merge_worker.deploy_running():
            return "미뤘다 — 다른 배포가 돈다", False
        cut = ""
        try:
            pc = where(repo)
        except farside.Trouble as e:
            return _wait(conn, repo, items, e.why), False
        try:
            if pc and not any(job.get("ready") for _k, job in items):
                busy = _look(repo, pc)
                if busy or (busy is None and not _is_late(items)):
                    return _wait(conn, repo, items, "" if busy else "집의 패스가 끝났는지 모른다"), False
            if pc:
                gather.pull(repo, pc, sec=HAND_SEC)
        except farside.Trouble as e:
            cut = f"집의 착지를 아직 못 받았다: {e.why}"
        spec = config.merge_repo(repo, fresh=True)
        if spec is None:
            return _wait(conn, repo, items, f"저장소의 선언을 못 읽었다: {config.repo_problem(repo) or '까닭을 모른다'}"), False
        if not merge_worker.deploy_spec(spec):
            if cut:                                         # 배포를 더한 push 를 아직 못 받은 것일 수 있다
                return _wait(conn, repo, items, cut), False
            return _shipped(conn, items, "배포할 것이 없다"), False
        here, rows, shas, away = [], [], [], []
        try:
            tip = _tip(repo)
            for key, job in items:
                r = tracker.merge_req(conn, _rid(key))
                if not r or r["state"] != "merged":
                    _shipped(conn, [(key, job)], "")
                elif sha := _landed_at(spec["path"], r, tip, not cut):
                    here, rows, shas = [*here, (key, job)], [*rows, r], [*shas, sha]
                else:
                    away.append((key, job))
            said = ""
            if away and not cut and _is_late(away):
                _undone(conn, repo, _rows(conn, away), f"{pc or HUB_WORD} 의 기준 브랜치에 그 커밋이 없다. 기다려도 안 온다")
                said = _shipped(conn, away, "그만뒀다 — 집에 그 커밋이 없다")
            elif away:
                said = _wait(conn, repo, away, cut or "집에서 받은 것에 그 커밋이 없다")
            if not here:
                return said or "배포할 것이 없다", False
            if repo == mainfix.REPO_KEY and all(mainfix._deployed(x) for x in shas):
                merge_worker._touch_deploy_stamp()          # 배포하던 것이 표식을 올리기 앞에 죽었을 수 있다. 헛 올림은 패스 한 번이다
                for r in rows:
                    merge_worker._log(conn, r["issue_id"], f"[배포] {repo} — rc=0 · 이미 떠 있는 배포에 들었다")
                merge_worker._fix_after_deploy(conn, [(repo, spec, rows, 0, "")], {"deploy": {repo: {}}})
                return _shipped(conn, here, "이미 배포돼 있다"), False
            return _launch(conn, repo, pc, here, rows, shas)
        except farside.Trouble as e:
            return _wait(conn, repo, here or items, e.why), False


def _is_late(items):
    """처음 미룬 지 `LATE_SEC` 이 지난 것이 있나."""
    return any(time.time() - job["late"] >= LATE_SEC for _key, job in items if job.get("late"))


def _wait(conn, repo, items, why):
    """배포를 미룬다 → 한 말. 처음 미룬 때를 적어 두고, 오래 밀린 것은 한 번 알린다. 할 일은 남는다. `why` 가 비면 집의 패스가 도는 중이라 밀린 것이 아니다."""
    if not why:
        return "미뤘다 — 집의 패스가 아직 돈다"
    _put(conn, [x for x in items if not x[1].get("late")], late=time.time())
    _tell_once(conn, repo, [x for x in items if _is_late([x])], "late", f"{why}. 받으면 5분 안에 저절로 배포한다")
    return f"미뤘다 — {why}"


def _tell_once(conn, repo, items, kind, why, *, together=False):
    """배포를 못 하는 까닭을 그 갈래(`kind`)로 아직 안 들은 할 일의 이슈에 적고 알린다. `together` 면 하나라도 들었을 때 나머지는 적기만 한다."""
    new = [(key, job) for key, job in items if kind not in job.get("told", ())]
    for key, job in new:
        _put(conn, [(key, job)], told=[*job.get("told", ()), kind])
    _undone(conn, repo, _rows(conn, new), why, quiet=together and len(new) < len(items))


def _rows(conn, items):
    """배포의 할 일들의 머지된 요청 행."""
    import tracker
    return [r for key, _job in items if (r := tracker.merge_req(conn, _rid(key))) and r["state"] == "merged"]


def _launch(conn, repo, pc, items, rows, shas):
    """배포 락을 쥐고 체크아웃을 세운 뒤 배포한다 → `_ship` 의 답. 손으로 친 배포와 「지금 업데이트」도 이 체크아웃을 복사하므로 락을 쥔 동안에만 옮긴다. 락을
    못 쥐었으면 할 일이 남는다."""
    import merge_worker
    out = {}
    with contextlib.ExitStack() as hold:
        with gather._lock(repo, HAND_SEC):                  # 다리의 받기도 이 체크아웃을 옮긴다. 배포 락보다 먼저 쥔다 — 받기를 기다리며 배포를 막지 않는다
            lock = merge_worker._wait_deploy_lock(fcntl.LOCK_EX, SHIP_SEC)
            if lock is None:
                return "미뤘다 — 다른 배포가 돈다", False
            hold.callback(lock.close)
            why, head = _stand(repo, pc, shas)
        if why:
            _tell_once(conn, repo, items, "unfit", f"{why}. 풀리면 5분 안에 저절로 배포한다")
            return f"못 했다 — {why}", False
        tries = max((job["tries"] for _k, job in items if job.get("head") == head), default=0)       # 새 커밋은 처음부터 센다
        if tries >= SHIP_TRIES:
            _undone(conn, repo, rows, f"배포가 {tries}번 도중에 죽었다. 직접: bin/deploy-console")
            lock.close()                                    # 죽은 배포를 「도는 중」으로 보고 나간 워커가 있다 — 락을 놓고 깨운다
            wake_after_deploy()
            return _shipped(conn, items, "그만뒀다"), False
        # 착지가 이어지면 한 커밋은 세 번을 못 채운다. 착지마다 겪은 죽음은 커밋이 바뀌어도 이어 세어 알리고, 배포는 계속 한다
        if (died := max(job.get("died", 0) for _k, job in items)) >= SHIP_TRIES:
            _tell_once(conn, repo, items, "dead", f"배포가 {died}번 도중에 죽었다. 저절로 다시 해 본다", together=True)
        for key, job in items:                              # 끝난 배포는 할 일을 지우므로, 남아 있으면 이번 것도 죽은 것이다
            _put(conn, [(key, job)], tries=tries + 1, head=head, died=job.get("died", 0) + 1)
        done = merge_worker._deploy_after_drain(conn, {repo: rows}, out, lock=lock)
    if not done:
        return "미뤘다 — 선언을 못 읽었다", False
    merge_worker._fix_after_deploy(conn, done, out)
    return _shipped(conn, items, f"했다 — rc={done[0][3]}"), True


def _shipped(conn, items, said):
    conn.executemany("DELETE FROM setting WHERE key=?", [(key,) for key, _job in items])
    conn.commit()
    return said


def _undone(conn, repo, rows, why, *, quiet=False):
    """배포를 못 한 것을 이슈마다 적고 한 번 알린다(`quiet` 면 적기만 한다). 종료코드가 없으니 `rc=` 를 안 적는다 — 단계 화면은 머지 뒤 첫 `rc=` 줄을 결과로 읽는다."""
    import merge_worker
    for r in rows:
        merge_worker._log(conn, r["issue_id"], f'{_kind("deploy").head} {repo} — 배포하지 않았다: {why}')
    if rows and not quiet:
        merge_worker._notify(rows[-1], "배포 실패", f"{repo} 머지 {len(rows)}건({merge_worker._merged_issue_refs(rows)})을 배포하지 않았다 — {why}",
                             kind="blocked", about="", gist=f"{repo} 머지는 됐지만 배포하지 않았다")


def _tip(repo):
    """받아 둔 집의 기준 브랜치의 끝. 받은 적이 없으면 빈 글."""
    got = gather._repo(repo)
    ref = gather._base_ref(got)
    return gather._refs(got.path, ref).get(ref, "")


def _landed_at(top, row, tip, fetched):
    """그 요청이 착지한 커밋의 온 이름. 집의 기준 브랜치의 끝 `tip` 에 안 들었으면 빈 글이다 — 아직 못 받았거나 집에서 없어졌다. 이름을 못 적은 착지는 방금
    받은(`fetched`) 끝으로 친다. 집은 제 기준 브랜치에 든 것을 보고 착지로 적는다."""
    sha = ((row["detail"] or "").split() or [""])[0]
    if not re.fullmatch(r"[0-9a-f]{4,64}", sha):
        return tip if fetched else ""
    rc, got, _err = gather._run(top, ["rev-parse", "--verify", "-q", "--end-of-options", sha + "^{commit}"])
    return got.strip() if tip and not rc and _holds(top, got.strip(), tip) else ""


def _holds(top, old, new):
    """`new` 가 `old` 를 품었나."""
    rc, _out, err = gather._run(top, ["merge-base", "--is-ancestor", old, new])
    if rc not in (0, 1):
        raise farside.Failed(gather._last(err))
    return rc == 0


def _stand(repo, pc, shas):
    """배포 원본인 관제소의 체크아웃을 착지한 것까지 앞으로만 당긴다 → `(배포하면 안 되는 까닭, 서 있는 커밋)`. 해도 되면 까닭은 빈 글이다. 커밋 안 한 것이나 집에 없는 커밋이 있으면
    그것까지 배포된다. 이미 더 앞서 있으면 그대로 두고, 집의 기준 브랜치 안이기만 하면 된다. 배포 락과 받기의 잠금은 부르는 쪽이 쥔다."""
    import repohome
    got = gather._repo(repo)
    top, want = got.path, shas[0]
    for x in shas[1:]:
        want = x if _holds(top, want, x) else want
    why = gather.follow_base(top, got.base, want) if pc else ""
    now = repohome.look(repo)
    if unfit := repohome._unfit(repo, HUB_WORD, got.base, now):
        return unfit.partition(" — ")[0], now["base"]
    if not all(_holds(top, x, now["base"]) for x in shas):
        return why or f"{HUB_WORD} 의 {got.base} 에 착지한 커밋이 없다", now["base"]
    tip = gather._base_ref(got)
    return ("" if _holds(top, now["base"], tip) else f"{HUB_WORD} 의 {repo} 에서 {got.base} 에 집에 없는 커밋이 있다 — 집으로 옮기거나 물린다"), now["base"]


def _what(key):
    return key[len(OWED):].partition(".")[0]


def _rid(key):
    return int(key[len(OWED):].split(".")[1])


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
        return [r for r in (tracker.merge_req(conn, _rid(key)) for key in keys) if r]
    if what == "hooks" and _unshipped(conn, [key for key, _v, _j in items]):
        return "미뤘다 — 배포가 먼저다"
    if job.get("taken") and time.time() - job["taken"] < TAKEN_SEC:
        return "하는 중이다"
    # 알림은 다시 집는다 — 두 번 듣는 것이 못 듣는 것보다 낫다
    if job.get("taken") and (what != "notify" or job.get("again", 0) >= TELL_AGAIN):
        key, value, _job = items[0]
        if _swap(conn, key, value, None):
            _lost(conn, what, repo, rows([key]), " — ".join(x for x in (job.get("title"), job.get("message"), "하다 멈췄다") if x))
        return "하다 멈췄다 — 다시 하지 않는다"
    try:
        if _kind(what).landing and (pc := where(repo)):
            if what == "hooks" and not job.get("ready") and _look(repo, pc) is not False:
                return "미뤘다 — 집의 패스가 아직 돌거나 도는지 모른다"
            gather.pull(repo, pc, sec=HAND_SEC)
    except farside.Trouble as e:
        if _kind(what).landing == "must":
            return f"미뤘다 — 집의 착지를 아직 못 받았다: {e.why}"
    mine = {}
    for key, value, one in items:
        again = {"again": one.get("again", 0) + 1} if one.get("taken") else {}
        taken = json.dumps({**one, **again, "taken": time.time()}, ensure_ascii=False)
        if _swap(conn, key, value, taken):
            mine[key] = taken
    if not mine:
        return "다른 프로세스가 집었다"
    ours = rows(mine)
    try:
        said = _do(conn, what, repo, job, ours) if ours or what == "notify" else "머지 요청이 없다"
    except Exception as e:  # noqa: BLE001 — 열쇠는 지운다. 어디까지 했는지 몰라 다시 하면 두 번이 된다
        said = f"{e.__class__.__name__}: {e}"[:200]
        _lost(conn, what, repo, ours, " — ".join(str(x) for x in (job.get("title"), job.get("message"), said) if x))
    for key, taken in mine.items():
        _swap(conn, key, taken, None)
    return said


def _unshipped(conn, hooks):
    """그 머지 훅들보다 먼저 돌 배포가 남았나 — 훅은 상주 사본이 바뀐 뒤를 본다. 못 해서 사람을 부른 배포는 안 기다린다.
    거듭 죽는 배포(`dead`)도 그렇다. 착지가 이어지는 동안에는 끝이 없어 훅이 몇 시간씩 밀린다. 새 착지는 배포를 해 볼 때 그 말을 들으므로 한 번은 기다린다."""
    for key in hooks:
        r = conn.execute("SELECT value FROM setting WHERE key=?", (f"{OWED}deploy.{_rid(key)}",)).fetchone()
        if r and not {"unfit", "dead"} & set(json.loads(r["value"]).get("told", ())):
            return True
    return False


class Kind(typing.NamedTuple):
    """뒷일의 갈래. 새 갈래는 `KINDS` 의 한 줄과 `_do` 의 한 갈래다."""
    name: str
    head: str = "[머지 재개 실패]"      # 하다 멈춘 것을 이슈에 적을 때의 머리
    turn: int = 1                       # 한 번에 집은 것들의 차례 — 작은 것이 먼저다
    landing: str = "must"               # 집의 착지를 먼저 받나 — must 는 못 받으면 미루고, try 는 받아 둔 것으로 하고, 빈 글은 안 받는다


KINDS = {
    "notify": Kind("머지 알림 보내기", head="[머지 알림 실패]", turn=0, landing=""),
    "repair": Kind("수리 세션 띄우기", head="[머지 수리 미발사]", landing="try"),
    "resume": Kind("기다리던 이슈 깨우기"),         # 깨어난 세션은 착지한 것을 봐야 한다
    "deploy": Kind("머지 뒤 배포", head="[배포 실패]", turn=8),         # `_ship` 이 한다
    "hooks": Kind("머지 뒤 작업", turn=9),          # 깨우기와 배포 뒤다
}


def _kind(what):
    return KINDS.get(what) or Kind(what)


def _lost(conn, what, repo, rows, why):
    """하다가 끊긴 뒷일을 이슈에 적고 알린다."""
    import batch
    import merge_worker
    why = f"{why} — 했는지 모른다, 다시 하지 않는다"
    if what == "hooks":
        batch._report_merge_hook_failures(conn, repo, rows, [(_kind(what).name, why)])
        return
    name = _kind(what).name
    for row in rows:
        merge_worker._log(conn, row["issue_id"], f'{_kind(what).head} {row["branch"]} (큐 {row["id"]}) — {name}: {why}')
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


def _open(state):
    import tracker
    return "" if state in tracker.MERGE_OPEN_STATES else state


def _say(job, rows):
    """집의 알림 하나를 보낸다. `rows` 는 그 요청의 지금 행이고, 없으면 적은 대로 보낸다. 도는 중(`running`)은 아직 안 갈린 것이라 거두지 않는다 —
    같은 까닭으로 또 보류되면 집은 다시 안 알린다."""
    import merge_worker
    row, kw = job["row"], job["kw"]
    if rows:
        if job["state"] and _open(rows[0]["state"]) != _open(job["state"]):
            return f"거뒀다 — 요청이 그새 {rows[0]['state']} 다"
        row = {**row, "issue_id": rows[0]["issue_id"]}
    merge_worker._notify(row, job["title"], job["message"], kind=kw["kind"], dedup=kw["dedup"], sent_only=kw["sent_only"], about=kw["about"],
                         gist=kw["gist"])
    return "했다"


def _do(conn, what, repo, job, rows):
    import merge_worker
    import tracker
    if what == "notify":
        return _say(job, rows)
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


def debt(what, repo, rid, *, mark="", **job):
    """관제소가 할 뒷일(`KINDS`) 하나의 `setting` 행 → `(열쇠, 값)`. 같은 요청의 같은 일은 마지막 것 하나다. 요청 하나에 여럿일 수 있는 일은
    `mark` 로 가른다."""
    tail = f".{hashlib.sha256(mark.encode()).hexdigest()[:16]}" if mark else ""
    return f"{OWED}{what}.{int(rid)}{tail}", json.dumps({"repo": repo, **job}, ensure_ascii=False)


def notice(row, title, message, *, state, of=None, kind="merge_fail", dedup="", sent_only=False, about="", gist=""):
    """머지 알림(`merge_worker._notify` 의 인자) 하나를 관제소가 보낼 뒷일로 → `(열쇠, 값)`. `state` 는 이 알림이 말하는 요청의 상태다."""
    import merge_worker
    message = message[:merge_worker.NOTIFY_BODY_MAX]
    return debt("notify", merge_worker._repo_key(row), row.get("id") or of or 0, mark=dedup or f"{title}\n{message}", title=title, message=message,
                kw=dict(kind=kind, dedup=dedup, sent_only=sent_only, about=about, gist=gist),
                row={k: row[k] for k in ("id", "issue_id", "branch", "repo") if k in row}, state=state)


def tell(row, title, message, *, owed=False, **kw):
    """머지 알림 하나를 적고 관제소를 찌른다. `owed` 면 상태와 함께 이미 적었다. 던지지 않는다 — 못 적었으면 stderr 에 남긴다."""
    import merge_worker
    import notify
    import tracker
    try:
        if not owed:
            with contextlib.closing(tracker.connect()) as conn:
                now = tracker.merge_req(conn, row.get("id") or kw.get("of") or 0)
                tracker.setting_set(conn, *notice(row, title, message, state=now["state"] if now else "", **kw))
    except Exception as e:  # noqa: BLE001 — 알림 때문에 큐를 세우지 않는다
        print(f"[mergehome] 알림을 못 적었다 — {title}: {message} ({e.__class__.__name__}: {e})", file=sys.stderr, flush=True)
        return
    if not notify.is_notice(kw.get("kind")):        # 통지는 다음 찌르기에 묻어간다. 「머지 완료」는 치우기 앞에서 나 여기서 찌르면 깨우기가 앞선다
        poke("notify", merge_worker._repo_key(row))


def forgive(conn, what, rid, also=()):
    """적어 둔 뒷일을 거두고 `also` 를 대신 적는다 → 거뒀나. 거둘 것이 없으면 `also` 도 안 적는다."""
    import tracker
    return tracker._commit_with(conn, conn.execute("DELETE FROM setting WHERE key=?", (f"{OWED}{what}.{int(rid)}",)), also)


def ready(conn, repo, rids, what="hooks"):
    """집의 패스가 끝났다 — 그 머지들의 훅(이나 배포)을 이제 해도 된다고 한꺼번에 적고 찌른다. 집어 간 것은 안 건드리고, 없으면 벌써
    했다."""
    for rid in rids:
        conn.execute("UPDATE setting SET value=json_set(value, '$.ready', json('true')) WHERE key=? AND json_extract(value, '$.taken') IS NULL",
                     (debt(what, repo, rid)[0],))
    conn.commit()
    poke(what, repo)


def poke(what, repo):
    """적어 둔 뒷일이 있다고 관제소를 찌른다. 지면 5분 점검이 한다."""
    try:
        with config.cli_request("merge-worker", "api/gather/owed", data={"repo": repo}, timeout=POKE_SEC) as r:
            why = "" if json.loads(r.read()).get("ok") is True else "콘솔이 못 띄웠다"
    except Exception as e:  # noqa: BLE001 — 적어 두었으니 점검이 한다
        why = f"{e.__class__.__name__}: {e}"
    if why:
        print(f"[mergehome] {_kind(what).name}: 관제소를 못 찔렀다({why}) — 5분 점검이 한다", file=sys.stderr, flush=True)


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
