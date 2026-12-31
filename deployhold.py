"""관제소 배포를 main 전체 시험이 끝날 때까지 멈춰 둔다(이슈 #20816, 결정 20816.3·20816.5).

위험한 파일(선언 `[gate.quick]` 의 `full_paths`·`full_grep`)을 고친 관제소 요청도 짧은 점검만 받고 머지된다(설정 `gate.full_when` 이 `after` 일 때).
그 변경이 재지 않은 채 운영에 놓이지 않게, 머지 워커가 패스 끝에 `pass_end` 를 지나 배포할 것을 받는다.

푸는 것은 초록, 또는 진 시험이 모두 다른 머지 탓으로 밝혀진 빨강이다(`red_by`). 다른 머지가 깨뜨린 것은 이 막이가 없던 때처럼 운영에 나간다 —
main 은 빨간 날이 많아, 초록만 기다리면 위험한 머지 하나에 모든 배포가 하루 가까이 선다. 탓을 하나라도 못 찾았으면 막는다.

main 의 끝이 막혔어도 **잰 커밋까지는 나간다**(`reach`). 전체 시험은 30분에서 한 시간 걸려, 낮에는 그 사이 위험한 머지가 또 들어온다. 끝이 풀리기만
기다리면 초록이 나도 아무것도 안 나간다(12-31 에 4시간 23분). 그때 배포할 체크아웃은 그 커밋을 꺼낸 클론이다(`take`).

**막나는 저장하지 않고 그때마다 계산한다**(`why`). 저장한 표지로 막으면, 적기 앞에 죽은 패스가 재지 않은 코드를 다음 패스에 배포한다. 저장하는
것은 막힌 머지의 번호와 처음 막힌 때, 전체 시험을 머지 뒤로 미룬 요청, 전체 시험을 청한 기록, 알린 갈래뿐이다(`KEY`). 번호는 배포를 한 **뒤에** 뺀다(`done`) — 도중에 죽으면 다음
패스가 한 번 더 배포한다. 「변경 없음」으로 끝나니 해가 없고, 먼저 빼면 그 이슈들에는 배포했다는 줄이 영영 없다.

막지 않는 것: push 와 머지 뒤 작업, 손 배포(`bin/deploy-console`), 「지금 업데이트」, 다른 저장소. 저장소의 집이 다른 PC 면 그 PC 는 지금까지처럼 전체
시험을 머지 전에 돈다(`wanted`) — 잴 재료(배포 표, `main-check.json`)가 관제소 PC 에만 있다.

부르는 쪽은 머지 워커(`wanted`·`owe`·`pass_end`·`done`, 저장소 락 안), `maincheck`(`any_held`), 화면(`facts`)이다. 뒤의 둘은 읽기만 한다."""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time

import claude_run
import config
import deploymark
import mainfix
import owner
import pcrun
import pcs
import tracker

KEY = "deploy.held"      # setting: {"rows": [머지 요청 번호…], "owed": [머지 요청 번호…], "since": 초, "asked": {"sha", "at", "n"}, "told": [갈래…]}
HEAD = "[배포 대기]"       # 막힌 머지의 이슈 로그 머리표. 배포를 읽는 쪽은 `[배포]`·`[배포 실패]`·`[배포 되돌림]` 만 결과로 친다
TREE = "_deploy-src"     # 잰 커밋을 꺼내는 클론의 이름 — 하나라서 죽은 배포가 남긴 것을 다음이 치운다(저장소 락 안이다)
AFTER = "after"          # 설정 `gate.full_when` 의 값 — 전체 시험을 머지 뒤에 돈다

# 셋은 안전 상수다(설정 아님)
ASK_AGAIN_SEC = 600      # 같은 커밋의 전체 시험을 다시 청하는 간격
ASK_MAX = 3              # 한 커밋을 이만큼 청해도 못 쟀으면 사람을 부른다
LATE_SEC = 7200          # 이만큼 막혀 있으면 사람을 부른다

UNIT = config.unit_name("watchdog-main-check")      # 이름이 하나라 겹쳐 띄운 둘째는 systemd 가 거절한다
# 줄에서 기다리는 한도와 재기 한 벌, 탓 찾기를 담는다(`maincheck` 의 `LINE_HAND_WAIT_S`·`MEASURE_SEC`·`BLAME_SEC`·`RECORD_SEC`, 시험이 견준다)
UNIT_MAX_SEC = 10800
MAIN_CHECK_LABEL = "main-check "                    # `maincheck._pcrun_argv` 가 무거운 시험 줄에 적는 이름의 머리

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_GIT = {}                # `_once` 의 기억


# ── 설정과 판정 ───────────────────────────────────────────────────────

def wanted(conn, repo, spec):
    """위험한 파일을 고친 요청의 전체 시험을 머지 뒤로 미루나. 아니면 지금까지처럼 머지 전에 돈다. DB 를 못 읽으면 던진다."""
    if repo != mainfix.REPO_KEY or not (spec or {}).get("quick") or not spec.get("gate_all") or owner.worker():
        return False
    import defaults         # 지연 import — 이 모듈은 머지 워커와 `main-check` 도 싣는다
    return defaults.get(conn, "gate.full_when") == AFTER


def owe(conn, rid):
    """그 요청의 전체 시험을 미뤘다고 머지 **앞에** 적는다. 머지와 패스 끝 사이에 설정이 바뀌거나 워커가 죽어도 다음 패스가 그 머지를 막고
    전체 시험을 청한다. 머지되지 않은 요청은 패스 끝이 지운다."""
    box = _load(conn)
    if rid not in box["owed"]:
        _save(conn, {**box, "owed": [*box["owed"], rid]})


def _state_path():
    return os.path.expanduser(mainfix.DEFAULT_STATE)


def _once(key, fn):
    """커밋 sha 로만 정해지는 git 의 답을 기억한다 — 화면 조각이 4초마다 같은 것을 묻는다. `fn` 이 None(못 쟀다)이면 기억하지 않는다."""
    if key not in _GIT:
        got = fn()
        if got is None:
            return None
        if len(_GIT) >= 256:
            _GIT.clear()
        _GIT[key] = got
        return got
    return _GIT.get(key)            # 다른 스레드가 막 비웠으면 None — 못 쟀다와 같다


def _risk(spec, a, b):
    """커밋 `a` 다음부터 `b` 까지에 전체 시험을 받아야 할 변경이 있으면 그 글, 없으면 빈 글. 못 쟀으면 그 글(`FULL_UNKNOWN`)이고 기억하지 않는다."""
    import merge_worker
    said = []

    def go():
        said.append(merge_worker.full_first_reason(spec, a, b))
        return None if said[0].startswith(merge_worker.FULL_UNKNOWN) else said[0]
    got = _once(("risk", spec["path"], json.dumps(spec["quick"], sort_keys=True), a, b), go)
    return said[0] if got is None else got


def _live():
    """깨끗하고 끝까지 지난 지금 배포본의 커밋, 없으면 None."""
    mark = deploymark.read()
    return mark["sha"] if mark and not mark["dirty"] and not deploymark.pending() else None


def _inside(path, a, b):
    """커밋 `a` 가 `b` 에 들었나. 못 쟀으면 안 든 것으로 답한다."""
    import merge_worker
    return bool(_once(("in", path, a, b), lambda: {0: 1, 1: 0}.get(merge_worker._git(path, "merge-base", "--is-ancestor", a, b)[0])))


def red_by(spec, last):
    """전체 시험의 기록 `last` 가 빨강일 때 그것이 배포를 막는 까닭. 초록이거나 막지 않으면 None, 막으면 탓한 위험한 머지의 커밋, 탓을 못
    찾았으면 빈 글이다.

    막지 않는 빨강은 진 시험을 다 확인했고(`last.sure`), 그 하나하나가 위험하지 않은 머지부터 지거나 마지막 초록에서도 지는 것이다. 지금
    배포본에 이미 든 머지의 탓이면 막아 봐야 지킬 것이 없어 세지 않는다. 표지(`sure`)가 없는 옛 기록은 막는다."""
    import merge_worker
    if last.get("verdict") != "red":
        return None
    blame = last.get("blame")
    if last.get("sure") is not True or not blame:
        return ""
    hits = [w for w in blame.values() if w.get("why") != "base"]
    if any(w.get("why") != "found" or not isinstance(w.get("commit"), str) or not _SHA.fullmatch(w["commit"]) for w in hits):
        return ""
    live, bad = _live(), []
    for c in dict.fromkeys(w["commit"] for w in hits):
        if live and _inside(spec["path"], c, live):
            continue
        risk = _risk(spec, c + "^", c)
        if risk.startswith(merge_worker.FULL_UNKNOWN):
            return ""
        if risk:
            bad.append(c)
    return bad[0] if bad else None


def _bases(spec):
    """이미 잰 것으로 치는 커밋들 — 마지막 초록, 다른 머지 탓으로 밝혀진 빨강, 지금 배포본. 배포본이 드는 것은 손 배포가 막힘을 푸는 길이라서다."""
    state = mainfix.load(_state_path())
    last = state.get("last") or {}
    got = (state.get("green"), last.get("sha") if last.get("verdict") == "red" and red_by(spec, last) is None else None, _live())
    return list(dict.fromkeys(b for b in got if isinstance(b, str) and _SHA.fullmatch(b)))


def _newest(path, bases):
    """`bases` 가운데 다른 것의 조상이 아닌 것들. 이 저장소에 없는 커밋은 뺀다 — 남은 옛것과 견주면 더 막을 뿐이다."""
    import merge_worker
    if len(bases) < 2:
        return bases

    def go():
        rc, out, _err = merge_worker._git(path, "merge-base", "--independent", *bases)
        return out.split() if rc == 0 else None
    return _once(("tops", path, *bases), go) or [b for b in bases if deploymark.ref_sha(path, b)]


def why(conn, repo, spec):
    """배포를 막는 까닭, 막지 않으면 빈 글. 설정은 보지 않는다(`pass_end` 가 본다).

    바탕(`_bases` 의 더 새것)과 기준 브랜치의 끝 사이에 전체 시험을 받아야 할 변경이 있으면 그 글이다. 못 재도 막는다. 바탕이 하나도 없는
    새 설치는 막지 않는다."""
    import merge_worker
    if not spec:
        return ""
    if not spec.get("quick"):       # 짧은 점검의 선언을 걷었다 — 이제 요청마다 전체 시험을 받지만, 막아 둔 머지는 아직 안 쟀다
        if not any_held(conn):
            return ""
        spec = {**spec, "quick": {"full_paths": ["**"], "full_grep": "^"}}
    path, state = spec["path"], _state_path()
    bases = _bases(spec)
    if not bases:
        broken = os.path.exists(state) and not mainfix.load(state)
        return f"{merge_worker.FULL_UNKNOWN}: 전체 시험 기록({state})을 못 읽었다" if broken else ""
    tops = _newest(path, bases)
    if not tops:
        return f"{merge_worker.FULL_UNKNOWN}: 마지막 초록과 배포본의 커밋이 이 저장소에 없다"
    tip = deploymark.ref_sha(path, "refs/heads/" + spec["base"])
    if not tip:
        return f"{merge_worker.FULL_UNKNOWN}: {spec['base']} 의 끝을 못 읽었다"
    return next((r for b in tops if (r := _risk(spec, b, tip))), "")


def reach(conn, spec, rows):
    """main 의 끝은 막혔어도 지금 놓아도 되는 가장 새 커밋과 거기 든 `rows` 의 행들 → `(커밋, 행들)`, 없으면 `("", [])`.

    바탕부터 그 커밋까지에 전체 시험을 받아야 할 변경이 없는 데까지다 — `why` 가 끝에 묻는 것을 끝 대신 그 커밋에 묻는다. 떠 있는 배포본을
    모르거나 그것이 더 새것이면 없다: 옛 커밋을 놓으면 되돌리는 배포다. 나갈 행이 없어도 없다(같은 것을 패스마다 다시 배포하지 않는다). 배포본에 이미
    든 행이 남아 있으면(배포하고 `done` 앞에서 죽었거나 사람이 손으로 배포했다) 한 번 더 놓아 행을 뺀다 — 「변경 없음」으로 끝난다."""
    import links
    import merge_worker
    none, path, live = ("", []), spec["path"], _live()
    tip = deploymark.ref_sha(path, "refs/heads/" + spec["base"])
    tops = _newest(path, _bases(spec)) if live and tip and spec.get("quick") else []
    if len(tops) != 1 or not _inside(path, tops[0], tip) or not _inside(path, live, tops[0]):
        return none
    rc, out, _err = merge_worker._git(path, "rev-list", "--first-parent", "--reverse", f"{tops[0]}..{tip}")
    if rc != 0:
        return none
    at = tops[0]
    for c in out.split():
        if not _inside(path, tops[0], c) or _risk(spec, tops[0], c):        # 앞은 가지를 거꾸로 이어 붙인 이력 — 바탕이 빠진 커밋이다
            break
        at = c
    shas = {r["id"]: links.merge_sha_of(r) for r in _merged(conn, [r["id"] for r in rows])}      # 이 패스의 행은 머지 앞에 읽은 것이다
    split = deploymark.deployed_split(path, at, list(shas.values()))
    go = [r for r in rows if split and shas.get(r["id"]) in split[0]]
    return (at, go) if go else none


def newer(spec, sha):
    """떠 있는 배포본을 모르거나 그것이 `sha` 보다 새것이면(또는 줄기가 다르면) 참. `reach` 뒤에 배포 락을 기다리는 사이 사람이 손으로 배포할 수
    있어, 락을 쥔 뒤 다시 묻는다."""
    live = _live()
    return not live or not _inside(spec["path"], live, sha)


# ── 잰 커밋의 체크아웃 ─────────────────────────────────────────────────

def take(spec, sha):
    """`sha` 를 꺼낸 클론에서 배포할 명세 → `(명세, "")`, 못 꺼냈거나 그것으로 배포할 수 없으면 `(None, 까닭)`. 다 쓰면 `drop` 한다. 명세의
    `at` 은 그 커밋이고, `env` 는 개인 묶음의 자리다 — 형제 폴더로 찾는 설치에서 클론의 형제는 메인 체크아웃의 형제가 아니다.

    메인 체크아웃은 옮기지 않는다 — 세션들이 읽는 자리다. 워크트리가 아니라 클론인 까닭: `bin/deploy-console` 은 워크트리에서 배포를 거절하고,
    여기서 도는 것은 그 커밋의 스크립트라 새 인자를 가르칠 수 없다. 배포에 안 드는 `specs`·`evidence`(700MB)는 꺼내지 않는다.

    그 커밋 뒤에 유닛 틀이 바뀌었으면 설치본이 벌써 새것일 수 있다. 스크립트의 유닛 대조가 져서 헛 실패 알림이 가므로 먼저 대조해 본다."""
    import merge_worker
    path, dst = spec["path"], os.path.join(spec["path"], ".worktrees", TREE)
    shutil.rmtree(dst, ignore_errors=True)
    steps = ((path, "clone", "-q", "--shared", "--no-checkout", path, dst),
             (dst, "config", "core.hooksPath", "/dev/null"),
             (dst, "sparse-checkout", "set", "--no-cone", "/*", "!/specs/", "!/evidence/"),
             (dst, "checkout", "-q", "--detach", sha))
    got = {**spec, "path": dst, "at": sha}
    try:
        got["env"] = {"WATCHDOG_PERSONAL_SRC": config.personal_src(path)}
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        for where, *words in steps:
            rc, _out, err = merge_worker._git(where, *words)
            if rc != 0:
                raise OSError(f"{sha[:12]} 을 못 꺼냈다(git {words[0]} rc={rc}): {(err or '원인 불명').strip()[-200:]}")
        rc, out, _err = merge_worker._git(path, "diff", "--name-only", sha, "refs/heads/" + spec["base"], "--", ":(top,glob)**/systemd/**")
        if rc != 0 or out.strip():
            env = {**os.environ, **got["env"], "WATCHDOG_PLUGIN_PATH": got["env"]["WATCHDOG_PERSONAL_SRC"]}
            p = subprocess.run([sys.executable, os.path.join(dst, "bin", "units"), "check"], cwd=dst, env=env, capture_output=True, text=True, timeout=60)
            if p.returncode != 0:
                raise OSError(f"깔린 유닛이 {sha[:12]} 의 것과 다르다 — 그 뒤의 머지와 함께 나간다")
    except Exception as e:  # noqa: BLE001 — 무엇으로 졌든 기다리는 까닭이 된다. 던지면 전체 시험도 못 청한다
        drop(got)
        return None, str(e)[:300]
    return got, ""


def drop(got):
    """`take` 가 꺼낸 클론을 지운다. 못 지우면 다음 `take` 가 치운다."""
    shutil.rmtree(got["path"], ignore_errors=True)


# ── 막힌 머지의 칸 ────────────────────────────────────────────────────

def _load(conn):
    try:
        got = json.loads(tracker.setting_get(conn, KEY, "") or "{}")
    except ValueError:
        got = {}
    got = got if isinstance(got, dict) else {}
    return {"rows": list(got.get("rows") or ()), "owed": list(got.get("owed") or ()), "since": got.get("since") or 0, "asked": got.get("asked") or {}, "told": list(got.get("told") or ())}


def _save(conn, box):
    """막힌 머지가 없으면 칸을 지운다 — 처음 막힌 때와 알린 갈래가 다음 막힘으로 새지 않게."""
    if box["rows"] or box["owed"]:
        tracker.setting_set(conn, KEY, json.dumps(box, ensure_ascii=False))
    else:
        conn.execute("DELETE FROM setting WHERE key=?", (KEY,))
        conn.commit()


def _merged(conn, ids):
    """그 번호들의 요청 행 가운데 아직 머지됨인 것 — 막아 둔 사이 물린 요청은 배포를 기다리지 않는다."""
    rows = (tracker.merge_req(conn, i) for i in ids)
    return [r for r in rows if r and r["state"] == "merged"]


def any_held(conn):
    """배포를 기다리는 머지가 있나."""
    box = _load(conn)
    return bool(box["rows"] or box["owed"])


def pass_end(conn, merged, out, repo):
    """머지 워커의 패스 끝 — `{저장소: 머지된 행들}` 을 받아 `(지금 배포할 것만, {저장소: 명세})` 을 돌려준다. `repo` 는 이 패스가 락을 쥔 저장소다.

    막히면 그 저장소를 빼고 행을 칸에 적은 뒤 전체 시험을 청한다. 풀렸으면 막혀 있던 행을 앞에 더한다. 칸은 `done` 이 비운다. 끝은 막혔지만 잰
    커밋까지 놓을 수 있으면(`reach`) 거기 든 행만 남기고 뒤 칸에 그 커밋을 꺼낸 명세(`take`)를 싣는다. 못 꺼냈으면 막힌 것과 같다. 뒤 칸이 비면 main 의 끝을
    배포한다.

    판정이 터지면 행을 적어 두고 그대로 던진다 — 부른 쪽은 배포하지 않고, 적어 둔 행이 있어 5분 점검이 다시 본다."""
    if repo != mainfix.REPO_KEY or owner.worker():
        return merged, {}
    new, box = list(merged.get(repo) or ()), _load(conn)
    owed = set(box["owed"])
    new += _merged(conn, [i for i in box["owed"] if i not in box["rows"] and i not in {r["id"] for r in new}])     # 머지하고 죽은 패스의 것
    if owed:
        box = {**box, "owed": []}           # 아래에서 `new` 와 함께 `rows` 로 옮긴다 — 저장도 그때 한 번에 한다
    if not new and not box["rows"]:
        if owed:
            _save(conn, box)
        return merged, {}
    import merge_worker
    spec = config.merge_repo(repo)
    rest = {k: v for k, v in merged.items() if k != repo}
    old = [r for r in _merged(conn, box["rows"]) if r["id"] not in {n["id"] for n in new}]
    if not merge_worker.deploy_spec(spec):          # 선언에서 배포를 걷었다 — 기다릴 것이 없다
        if box["rows"] or owed:
            _save(conn, {**box, "rows": []})
        return merged, {}
    ids = [r["id"] for r in (*old, *new)]
    stop, failed, got, go = "", None, None, []
    try:
        if box["rows"] or owed.intersection(ids) or wanted(conn, repo, spec):
            stop = why(conn, repo, spec)
            if stop:
                sha, go = reach(conn, spec, [*old, *new])
                if go:
                    got, bad = take(spec, sha)
                    if not got:
                        stop, go = f"{stop} · {sha[:9]} 까지는 쟀지만 못 내보냈다: {bad}", []
    except Exception as e:  # noqa: BLE001 — 적어 두고 아래에서 다시 던진다
        failed = e
    if not stop and failed is None:
        if box["rows"] or owed:                     # 배포하다 죽어도 이번 패스의 행까지 다음 패스가 이어받는다
            _save(conn, {**box, "rows": ids})
        return ({**rest, repo: [*old, *new]} if ids else rest), {}
    now = time.time()
    box = {**box, "rows": ids, "since": box["since"] or int(now)}
    _save(conn, box)
    if failed is not None:
        raise failed
    left = [r for r in (*old, *new) if r not in go]
    said = out.setdefault("deploy", {})[repo] = {"held": [r["id"] for r in left], "why": stop}
    for r in new:
        if r in go:
            continue
        merge_worker._log(conn, r["issue_id"], f"{HEAD} {repo} — main 전체 시험이 초록이거나 진 시험이 다른 머지 탓이면 배포한다 · {stop}")
    if not ids:
        return rest, {}
    if not go:                      # 일부라도 나가면 멈춘 때를 새로 센다(`done`)
        _alarm(conn, spec, box, left, stop, now)
    said["asked"] = ask(conn, spec, now)
    return ({**rest, repo: go}, {repo: got}) if go else (rest, {})


def done(conn, deployed):
    """배포를 했으면(종료코드와 상관없이) 그 행들을 칸에서 뺀다. `deployed` 는 `merge_worker._deploy_after_drain` 이 돌려준 것이다.

    잰 커밋까지만 나가 남은 행이 있으면 멈춘 때를 지금부터 새로 센다 — 「두 시간 넘게 멈춰 있다」는 그동안 아무것도 안 나갔다는 말이다."""
    gone = {r["id"] for repo, _spec, rows, _rc, _tail in deployed if repo == mainfix.REPO_KEY for r in rows}
    box = _load(conn)
    if gone.intersection(box["rows"]):
        went = any(repo == mainfix.REPO_KEY and rc == 0 for repo, _spec, _rows, rc, _tail in deployed)
        _save(conn, {**box, "rows": [i for i in box["rows"] if i not in gone], **({"since": int(time.time()), "told": []} if went else {})})


# ── main 전체 시험 ────────────────────────────────────────────────────

def _running():
    """`main-check` 가 지금 도나 — 그것이 도는 내내 쥐는 락을 잡아 보고 곧 놓는다. 함께 보는 둘이 서로를 도는 것으로 읽지 않게 SH 로 잡는다."""
    import merge_worker
    path = _state_path() + ".run"
    if not os.path.exists(path):
        return False
    lock = merge_worker._try_flock(path, fcntl.LOCK_SH)
    if lock is None:
        return True
    lock.close()
    return False


def _look(spec, box, now):
    """(기준 브랜치의 끝, 그 전체 시험의 처지). 처지는 `red` 빨강으로 재졌다, `running` 도는 것이 있다, `stuck` 청할 만큼 청했는데 못 쟀다,
    `wait` 조금 전에 청했다, `idle` 청할 차례다."""
    tip = deploymark.ref_sha(spec["path"], "refs/heads/" + spec["base"])
    last, asked = mainfix.load(_state_path()).get("last") or {}, box["asked"]
    if tip and last.get("sha") == tip and last.get("verdict") == "red":
        return tip, "red"
    if _running():
        return tip, "running"
    if not tip or asked.get("sha") != tip:
        return tip, "idle"
    if now - asked["at"] < ASK_AGAIN_SEC:
        return tip, "wait"
    return tip, "stuck" if asked["n"] >= ASK_MAX else "idle"


def ask(conn, spec, now):
    """main 전체 시험을 띄운다 → 한 말. 발행은 하지 않는다 — 3시간 회차의 몫이다.

    띄우기 **앞에** 청했다고 적는다. 띄우다 죽거나 띄운 것이 곧 죽어도 세어지고, 5분마다 새로 띄우지 않는다."""
    if not claude_run.systemd_user_ok():
        return "전체 시험을 못 띄웠다 — 이 PC 에 systemd 사용자 인스턴스가 없다. 직접: bin/main-check --no-publish"
    box = _load(conn)
    tip, st = _look(spec, box, now)
    if not tip:
        return f"전체 시험을 못 띄웠다 — {spec['base']} 의 끝을 못 읽었다"
    if st != "idle":
        return {"red": f"{tip[:12]} 은 이미 빨강이다 — 수리를 기다린다", "running": "전체 시험이 이미 돈다", "wait": "조금 전에 청했다",
                "stuck": f"{tip[:12]} 을 {ASK_MAX}번 청했는데 못 쟀다"}[st]
    n = box["asked"]["n"] + 1 if box["asked"].get("sha") == tip else 1
    _save(conn, {**box, "asked": {"sha": tip, "at": int(now), "n": n}})
    bad = _launch(spec["path"])
    return f"전체 시험을 못 띄웠다 — {bad}" if bad else f"전체 시험을 띄웠다 · {tip[:12]}"


def _launch(path):
    """`bin/main-check --no-publish` 를 저장소 체크아웃에서 따로 도는 유닛으로 띄운다 → 못 띄운 까닭, 띄웠으면 빈 글. 워커의 자식으로 두면
    워커의 유닛이 끝날 때 함께 죽는다. 배포본에는 `bin/` 이 없다."""
    import merge_queue      # 지연 import — 거꾸로도 싣는다
    argv = ["systemd-run", "--user", "--collect", f"--unit={UNIT}", f"--working-directory={path}",
            f"--property=RuntimeMaxSec={UNIT_MAX_SEC}"]
    mine = (pcrun.TICKET_ENV, pcrun.STEP_ENV, pcrun.JOB_ENV)       # 부른 쪽의 줄 자리다 — 물려받으면 남의 자리로 돈다
    argv += [f"--setenv={k}={v}" for k, v in sorted(os.environ.items()) if k.startswith(merge_queue._SPAWN_ENV_PREFIXES) and k not in mine]
    argv += ["--", sys.executable, os.path.join(path, "bin", "main-check"), "--no-publish"]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{e.__class__.__name__}: {e}"[:200]
    return "" if p.returncode == 0 else f"systemd-run rc={p.returncode}: {((p.stderr or '') + (p.stdout or '')).strip()[-200:]}"


def _alarm(conn, spec, box, rows, stop, now):
    """오래 막혔거나 전체 시험을 거듭 못 쟀으면 사람을 부른다 — 막혀 있는 동안 갈래마다 한 번이다. 둘이 함께 왔으면 하나만 보낸다."""
    import merge_worker
    due = {}
    if _look(spec, box, now)[1] == "stuck":
        due["unsure"] = f"main 전체 시험을 {ASK_MAX}번 못 쟀다"
    if now - box["since"] >= LATE_SEC:
        due["late"] = f"관제소 배포가 {LATE_SEC // 3600}시간 넘게 멈춰 있다"
    new = [k for k in due if k not in box["told"]]
    if not new:
        return
    _save(conn, {**box, "told": [*box["told"], *new]})
    merge_worker._notify(rows[-1], "배포 대기", f"{due[new[0]]} — 머지 {len(rows)}건({merge_worker._merged_issue_refs(rows)})이 배포를 기다린다. "
                         f"급하면 직접: bin/deploy-console · 막은 까닭: {stop}", kind="blocked", about="", gist=due[new[0]])


# ── 화면 ──────────────────────────────────────────────────────────────

def _in_line(conn, now):
    """도는 `main-check` 가 아직 무거운 시험 줄에서 차례를 기다리나."""
    r = conn.execute("SELECT state FROM pc_run WHERE substr(label, 1, ?)=? AND state IN ('queued', 'running') AND beat>=? ORDER BY id DESC LIMIT 1",
                     (len(MAIN_CHECK_LABEL), MAIN_CHECK_LABEL, int(now) - pcs.RUN_STALE_S)).fetchone()
    return r is not None and r["state"] == "queued"


def facts(conn):
    """화면이 읽는 막힘 → 없으면 None. 막힌 것이 풀려 다음 패스가 배포할 참이어도 None 이다.

    `rows` 막힌 머지 요청 번호들(온 차례), `issues` 그 이슈 번호들(겹침 없이), `since` 처음 막힌 때(초), `why` 막은 까닭, `state` 는 `running`
    전체 시험이 돈다, `red` 빨강이다, `asked` 줄에서 기다리거나 곧 띄운다, `stuck` 거듭 못 쟀다. `fix` 는 열려 있는 수리 이슈 번호나 None.
    `by` 는 빨강일 때만 있는 글이다 — 탓한 머지의 이슈 번호(없으면 커밋 앞자리), 탓을 못 찾았으면 빈 글."""
    box = _load(conn)
    rows = _merged(conn, box["rows"])
    spec = config.merge_repo(mainfix.REPO_KEY) if rows else None
    stop = why(conn, mainfix.REPO_KEY, spec) if spec else ""
    if not stop:
        return None
    now = time.time()
    st = _look(spec, box, now)[1]
    if st == "running" and _in_line(conn, now) or st in ("wait", "idle"):
        st = "asked"
    return {"rows": [r["id"] for r in rows], "issues": list(dict.fromkeys(r["issue_id"] for r in rows)), "since": box["since"], "why": stop,
            "state": st, "fix": mainfix.slot(state := mainfix.load(_state_path()), "tests").get("issue"),
            **({"by": _whose(spec, state.get("last") or {})} if st == "red" else {})}


def _whose(spec, last):
    """막는 빨강의 탓을 사람이 읽는 글로 — `#번호`, 이슈 번호가 없는 커밋이면 앞 12자리, 못 찾았으면 빈 글."""
    import merge_worker
    c = red_by(spec, last)
    if not c:
        return ""
    head = _once(("subject", spec["path"], c), lambda: merge_worker._git(spec["path"], "log", "-1", "--format=%s", c)[1] or None)
    got = re.match(r"\[(#\d+)\]", head or "")
    return got[1] if got else c[:12]
