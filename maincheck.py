"""main 의 끝 커밋에 전체 시험을 한 번 돈다(이슈 #20121, 설계서 4·5절). 명령은 `bin/main-check` 이고 배치가 3시간마다 부른다.

    초록 → 그 커밋을 발행한다(`bin/publish --push --ref <sha>`)
           진 시험이 `SHAKY_MAX` 까지이고 하나씩 다시 돌아 모두 통과한 판도 초록이다
    빨강 → 탓한 머지를 찾고 수리 이슈를 하나 연다(`mainfix`). 발행하지 않는다
    못 쟀다 → 기록을 그대로 두고 다음 차례가 다시 잰다

머지 큐의 락을 쥐지 않는다. 도는 동안에도 머지는 계속되고, 재고 발행하는 것은 시작할 때 읽은 sha 다. 관제소 배포를 멈춰 둔 것이 있으면
(`deployhold`, 이슈 #20816) 판정을 적자마자 머지 워커를 깨운다.

종료코드: 0 초록이거나 할 일이 없다(잇달아 못 잰 첫째와 둘째도), 1 main 이나 발행본의 시험이 빨강, 2 세 번 넘게 잇달아 못 쟀거나 선언에
`gate.all`·`gate.rerun` 이 없거나 저장소의 집이 다른 PC 다, 3 초록인데 발행이 멈췄다. 배치는 0 이 아니면 그때마다 사람에게 알린다.

기록은 `mainfix.update` 로만 고친다: `last`(잰 커밋 `sha`, `verdict`, 진 시험, 탓, 아직 못 연 수리 이슈 `todo`, 발행 `publish`), `green`(마지막
초록 커밋), `published`(마지막으로 발행한 커밋), `unsure`(잇달아 못 잰 수), `fix` 와 `seen`(`mainfix` 의 칸).

어느 순간에 죽어도(배치의 시한은 SIGKILL 이다) 다음 차례가 이어 한다. 할 일을 먼저 적고(`publish` 의 `todo`, `last.todo`) 끝난 뒤에 지우고,
같은 커밋의 다음 차례(`same`)가 남은 것을 마저 한다.

초록으로 잰 커밋의 발행이 남은 채 main 이 앞으로 갔으면 다음 차례는 그 발행부터 한 번 더 한다(`owed`, 이슈 #20689). 바쁜 날에는 3시간 안에 늘
머지가 있어서, 새 커밋부터 재면 발행이 계속 밀린다. 한 번만이다 — 발행이 늘 멈추는 고장이어도 재는 일은 한 차례만 밀린다.

배치는 무거운 시험 줄에서 차례가 온 뒤 차례표(`Called`)를 들려 부른다(이슈 #20701). 전체 시험은 그 자리로 `pc-run` 이 돌고, 발행은
기록에 `todo` 로 둔 채 제 자리(`publish:<작업>`)를 따로 잡아 다시 불린다. 이 머신에서 직접 도는 것(여기서 재기, 발행)은 `heavy.lock` 을 혼자
쥐어야 한다(`Turn.heavy`).
"""
import argparse
import contextlib
import os
import re
import shlex
import signal
import sqlite3
import subprocess
import sys
import time

import config
import gatefail
import lineseat
import merge_worker
import mainfix
import pcrun
import repos
import tmpsweep
import tracker

TEMP = "_main-check"                # 임시 워크트리 이름 — 하나라서 죽은 실행이 남긴 것을 다음 실행이 그 자리에서 치운다
KEEP_LOGS = 30
UNSURE_LIMIT = 3
SHAKY_MAX = gatefail.SHAKY_MAX  # 까닭은 `gatefail` 에
# 다시 불러도 안 돈 시험(`gatefail.IDLE`)의 까닭 — 혼자 부르면 통과하는 것이 많아 `--rerun` 으로는 고친 것을 못 본다(이슈 #20837)
NOT_ALONE = "다시 불러도 모이기만 하거나 건너뛰어 안의 시험이 안 돌았다. 함께 모을 때만 지는 것일 수 있으니 전체 시험으로 본다"
BLAME_SEC = 600
RECORD_SEC = 60            # 탓 찾기 뒤에 빨강을 적고 이슈를 여는 몫
# 발행 한 번에 드는 시간(초, 안전 상수, 이슈 #20689) — 12-24 한밤의 발행이 2,450초였다(core 2,064 와 작은 레인 둘, 트리 짓기). 이만큼 안 남은
# 차례는 시작하지 않는다. 시작해도 못 끝내고 타워만 40분 쓴다.
PUBLISH_MIN_SEC = 2700
PUBLISH_TAIL_SEC = 300              # 시험 뒤 클론을 쓰고 push 하는 몫 — 발행 시험은 남은 시간에서 이것을 뺀 만큼 돈다
MERGES_SHOWN = 40
PUBLISH_LEFT = ("todo", "stop")     # 기록의 `publish` 가 이 값이면 잰 커밋의 발행이 남았다
PUBLISH_STEP = "publish"            # 줄에서 발행 차례로 불렸다는 표지(`pcrun.STEP_ENV`)의 값
PUB = "발행본: "                     # 발행본에서 진 시험의 이름 머리 — main 이 초록인 것만으로는 풀리지 않은 고장이다

_clock = time.monotonic


class Unsure(Exception):
    """못 쟀다 — 빨강도 초록도 아니다."""


class Refused(Exception):
    """이 저장소는 여기서 잴 수 없다."""


# ── 탓한 머지 ─────────────────────────────────────────────────────────

def merges(repo, good, bad):
    """`good` 다음부터 `bad` 까지 첫 부모 줄의 커밋들(오래된 것부터). `good` 이 없거나 `bad` 의 조상이 아니면 빈 목록이다."""
    if not good or merge_worker._git(repo, "merge-base", "--is-ancestor", good, bad)[0] != 0:
        return []
    rc, out, _err = merge_worker._git(repo, "rev-list", "--first-parent", "--reverse", f"{good}..{bad}")
    return out.split() if rc == 0 else []


def blame(repo, good, bad, names, rerun, deadline):
    """`bad` 에서 지는 시험마다 처음 지는 커밋 → `{이름: {"commit": sha|None, "why": …, "range": (sha, sha)|None}}`.

    `rerun(sha, names)` 는 그 커밋에서 잰 것만 `{이름: "짐"|"통과"|"없음"|"안 돎"}` 으로 준다(다 못 쟀으면 None). 못 잰 것은 통과로도 짐으로도 치지
    않고 옆 커밋을 잰다. `why` 는 네 가지다.
    - `found` 바로 앞 커밋은 안 지고 이 커밋부터 진다. 「없음」은 안 진 것이다.
    - `base` 좋은 커밋에서도 진다. 머지 탓이 아니다.
    - `range` 거기까지만 좁혔다. 앞 sha 다음부터 뒤 sha 까지가 후보다.
    - `no-good` 견줄 좋은 커밋이 없다.

    한 커밋에서 남은 시험을 한꺼번에 묻는다. `deadline` 은 `_clock` 의 시각이고 넘기면 더 묻지 않는다."""
    line = merges(repo, good, bad)
    if not line:
        return {n: {"commit": None, "why": "no-good", "range": None} for n in names}
    line = [good, *line]
    low, high = dict.fromkeys(names, 0), dict.fromkeys(names, len(line) - 1)     # 안 지는 쪽 끝과 지는 쪽 끝
    passed, base, odd = set(), set(), {n: set() for n in names}                 # `passed` 는 안 지는 쪽 끝을 실제로 잰 시험이다

    def ask(i, who):
        got = rerun(line[i], who) or {}
        for n in who:
            if n not in got:
                odd[n].add(i)
            elif got[n] != "짐":
                low[n] = i
                passed.add(n)
            elif i == 0:
                base.add(n)
            else:
                high[n] = i

    if _clock() < deadline:
        ask(0, list(names))
    while _clock() < deadline:
        left = {n: [i for i in range(low[n] + 1, high[n]) if i not in odd[n]] for n in names if n not in base}
        wide = max((n for n in left if left[n]), key=lambda n: high[n] - low[n], default=None)
        if wide is None:
            break
        i = min(left[wide], key=lambda i: abs(2 * i - low[wide] - high[wide]))
        ask(i, [n for n in left if i in left[n]])

    def told(n):
        if n in base:
            return {"commit": None, "why": "base", "range": None}
        if n in passed and high[n] - low[n] == 1:
            return {"commit": line[high[n]], "why": "found", "range": None}
        return {"commit": None, "why": "range", "range": (line[low[n]], line[high[n]])}
    return {n: told(n) for n in names}


# ── 한 차례 ───────────────────────────────────────────────────────────

def declared(repo):
    """(base 끝 sha, 그 커밋 선언의 `[gate]`). 브랜치 이름만 펴 둔 선언 파일에서 읽는다. 잴 수 없으면 `Refused`."""
    try:
        with open(os.path.join(repo, repos.DEFAULT_MANIFEST), encoding="utf-8") as f:
            base = repos.loose_manifest(f.read())["repo"]["base"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Refused(f"선언에서 기준 브랜치를 못 읽었다({type(e).__name__}: {e}) — {repo}") from e
    rc, sha, err = merge_worker._git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}^{{commit}}")
    if rc != 0 or not sha:
        raise Refused(f"{base} 의 끝을 못 읽었다 — {repo} {err[:200]}")
    rc, text, err = merge_worker._git(repo, "show", f"{sha}:{repos.DEFAULT_MANIFEST}")
    m, why = repos.validate_manifest(text, base=base) if rc == 0 else (None, err[:200])
    if m is None:
        raise Refused(f"{base} 의 선언을 못 쓴다 — {why}")
    missing = [f"gate.{k}" for k in ("all", "rerun") if k not in m["gate"]]
    if missing:
        raise Refused(f"선언에 {', '.join(missing)} 이 없다 — main 전체 시험을 켜지 않은 저장소다")
    return sha, m["gate"]


def _lock_paths(repo, state_path):
    """기록 하나에 한 벌, 임시 워크트리 자리 하나에 한 벌이다. 기록을 고치는 잠금(`mainfix.update`)과 다른 파일이어야 머지 워커가 안 기다린다."""
    rc, own, _err = merge_worker._git(repo, "rev-parse", "--absolute-git-dir")       # 체크아웃마다 하나다. 작업 트리에 두면 더러워진다
    return (state_path + ".run", *([os.path.join(own, "main-check.lock")] if rc == 0 and own else []))


@contextlib.contextmanager
def _tree(repo, sha):
    """`sha` 를 편 임시 워크트리. 자리가 하나라 앞 실행이 남긴 것부터 치운다. 못 만들면 `Unsure`."""
    temp = os.path.join(repo, ".worktrees", TEMP)
    merge_worker._cleanup_temp_worktree(repo, temp)
    try:
        rc, _out, err = merge_worker._git(repo, "worktree", "add", "--detach", temp, sha)
        if rc != 0:
            raise Unsure(f"{sha[:12]} 워크트리를 못 만들었다: {err[:200]}")
        yield temp
    finally:
        merge_worker._cleanup_temp_worktree(repo, temp)


PCRUN_INFRA_RC = 69        # `bin/pc-run` 의 종료코드: 69 는 PC 에서 못 돌렸다(인프라), 그 밖은 명령 자신의 결과
# PC 로 보낸 전체 시험의 마감(초, 안전 상수) — PC 의 pytest 레인 시한 3600(`bin/claude-test` `PYTEST_TIMEOUT_PC_SEC`)과 나머지 레인
# 약 200초를 담는다. 보낸 명령의 시한은 이것 + `PCRUN_GRACE_S` 다 — 차례는 줄이 작업을 띄우기 앞에서 기다린다.
MAINCHECK_PC_DEADLINE_S = 4320
PCRUN_GRACE_S = 60
LINE_HAND_WAIT_S = 3600    # 손으로 부른 것이 줄에서, 또 이 머신이 비기를 기다리는 한도 — 작업 시한이 없어 길게 준다(이슈 #20701)
# 이 작업의 시한(초) — 선언 `public-publish` 의 `timeout` 과 같다. 더 올리면 10:30·16:30 회차가 12시·18시 배치 push 와 겹친다.
MAINCHECK_WALL_SEC = 5400
# 전체 시험 한 번이 쓸 수 있는 가장 긴 시간(초). 발행부터 한 차례는 이만큼 남았을 때만 새 커밋까지 잰다.
MEASURE_SEC = MAINCHECK_PC_DEADLINE_S + PCRUN_GRACE_S + merge_worker.BASE_RERUN_TIMEOUT_SEC


def _pcrun_argv(gate, sha, here=0):
    """선언 `gate.all_kind` 가 있으면 전체 시험을 그 pc-run 종류로 배치로 보낼 명령, 아니면 None(여기서 잰다). `here` 는 이 머신의 차례만 받아
    돌 때의 마감(초)이다 — PC 에서 못 재 물러난 판이 쓴다. 명령은 `gate.all` 에서 실행 파일만 떼어 넘긴다 — `gate.all` 은 `--here` 를 달고 있어 PC 쪽이 되받아 또 보내지 않는다. 머지 게이트의 `[gate.remote]` 는
    보지 않는다 — 게이트를 타워에 두어도 main 점검은 PC 로 간다."""
    kind = gate.get("all_kind")
    if not kind:
        return None
    return [merge_worker.PCRUN_CLIENT, kind, "--priority", "batch", "--deadline", str(here or MAINCHECK_PC_DEADLINE_S),
            "--label", f"main-check {sha[:8]}", *(["--only-here"] if here else []), "--", *gate["all"][1:]]


def here_timeout(timeout, spent):
    """PC 에 못 보내 여기서 도는 판의 시한(초). `spent` 는 이 차례가 이미 쓴 시간이다. PC 마감을 다 쓴 뒤에 게이트 시한을 그대로 주면
    작업 시한을 넘긴다(4380 + 2400 > 5400) — 그 시한은 SIGKILL 이라 못 쟀다는 기록도 안 남으니, 진 시험을 다시 잴 몫까지 빼고 남은
    만큼만 준다(이슈 #20631). 그것이 게이트 시한의 절반이 안 되면 `Unsure` 다 — 못 끝낼 시험으로 이 머신을 붙잡지 않는다."""
    left = int(MAINCHECK_WALL_SEC - merge_worker.BASE_RERUN_TIMEOUT_SEC - spent)
    if left * 2 < timeout:
        raise Unsure(f"PC 에서 못 쟀고, 남은 {max(0, left)}초로는 여기서 못 끝낸다")
    return min(timeout, left)


class Called:
    """배치가 줄에서 불러 띄운 몫(이슈 #20701) — 환경에서 읽고 **지운다**. 차례표는 `pc-run` 한 번에만 넘긴다: 다시 돌기나 발행이 띄우는
    것까지 물려받으면 한 자리를 두 번 쓴다. 손으로 부르면 셋 다 비었다(`job` 이 0)."""

    def __init__(self, env):
        self.ticket = env.pop(pcrun.TICKET_ENV, "")
        self.step = env.pop(pcrun.STEP_ENV, "")
        job = env.pop(pcrun.JOB_ENV, "")
        self.job = int(job) if job.isdecimal() else 0
        self.rid = (pcrun.ticket({pcrun.TICKET_ENV: self.ticket}) or (0, ""))[0]
        self.used = False           # 그 자리로 무거운 것을 돌렸나
        self.seat = self.look()

    def leave(self):
        """안 쓴 자리를 거둔다. 쓴 자리는 `pc-run` 이나 배치가 결과로 닫는다."""
        if self.rid and not self.used:
            _in_db("자리를 못 거뒀다", lambda conn: lineseat.end(conn, self.rid, "cancelled", now=time.time()))

    def look(self):
        """집은 자리의 행(저장소와 손 표지). 처음에 한 번 읽어 둔다 — `pc-run` 이 줄에 붙어 다시 기다리면 표지가 든 칸을 새로 쓴다."""
        def go(conn):
            r = conn.execute("SELECT repo, line FROM pc_run WHERE id=?", (self.rid,)).fetchone()
            return r and (r["repo"], lineseat.by_hand(r["line"]))
        return _in_db("자리를 못 읽었다", go) if self.rid else None

    def stand(self, sha):
        """발행 자리를 잡는다 → 잡았나. 사람이 돌린 회차의 발행은 작업의 일정이 꺼져 있어도 한다(`hand`)."""
        now = self.look()                               # 도는 사이 사람이 「지금 실행」으로 붙었을 수도 있다
        self.seat = self.seat or now
        if self.seat is None:
            return False
        return bool(_in_db("발행 자리를 못 잡았다", lambda conn: lineseat.stand(
            conn, f"publish:{self.job}", repo=self.seat[0], kind="publish", caller="batch", label=f"공개 발행 {sha[:8]}", issue_id=None,
            now=time.time(), tower=True, remote=False, sha=sha, hand=self.seat[1] or bool(now and now[1]))))

    def back(self):
        """발행하러 불렸는데 지금 못 한다 → 제 자리를 줄로 돌려보냈나. 같은 행이라 온 때와 선 때가 남고(한 시간 넘게 못 떠나면 펌프가
        알린다), 못 받은 이 머신은 잠깐 빠진다(`pcs.run_update` 의 `refused`)."""
        if self.step != PUBLISH_STEP or not self.rid:
            return False
        rid, self.rid = self.rid, 0                     # 돌려보낸 자리를 `leave` 가 거두지 않게
        return bool(_in_db("줄로 못 돌아갔다", lambda conn: lineseat.back(conn, rid, "", now=time.time()) or True))


def _in_db(what, fn):
    """`fn(트래커 DB)` 의 값, DB 가 거절하면 한 줄 찍고 None. 줄의 일을 못 한 것이 판정이나 종료코드를 바꾸지 않는다."""
    try:
        with contextlib.closing(tracker.connect_plain()) as conn:       # 아직 배포되지 않은 코드다 — 스키마를 깔지 않는다
            return fn(conn)
    except sqlite3.Error as e:
        print(f"[main-check] {what} — {type(e).__name__}: {e}", flush=True)


def _deploy_held(last=None):
    """관제소 배포를 멈춰 둔 머지가 있나(이슈 #20816). 빨강의 기록 `last` 를 주면 그 빨강이 배포를 계속 막는지 답한다 — 다른 머지 탓이면 안 막는다
    (`deployhold.red_by`). 못 읽었으면 없다고 답한다 — 판정이나 종료코드를 바꾸지 않는다."""
    try:
        import deployhold
        with contextlib.closing(tracker.connect_ro()) as conn:
            return bool(deployhold.any_held(conn)) and (
                last is None or deployhold.red_by(config.merge_repo(mainfix.REPO_KEY), last) is not None)
    except Exception as e:  # noqa: BLE001
        print(f"[main-check] 멈춰 둔 배포가 있는지 못 읽었다 — {type(e).__name__}: {e}", flush=True)
        return False


def _wake_held():
    """멈춰 둔 배포가 있으면 배포본의 머지 워커를 깨운다(`merge_queue.spawn_deployed`). 못 깨워도 5분 점검이 깨운다."""
    if not _deploy_held():
        return
    try:
        import merge_queue
        if not merge_queue.spawn_deployed():
            print("[main-check] 머지 워커를 못 깨웠다 — 5분 점검이 깨운다", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[main-check] 머지 워커를 못 깨웠다 — {type(e).__name__}: {e}", flush=True)


def _arg(name):
    return f"{name[0]}={name[1]}"


class Turn:
    def __init__(self, repo, state_path, sha, gate, *, publish, fix, called):
        self.repo, self.state_path, self.sha, self.gate = repo, state_path, sha, gate
        self.publish, self.fix, self.called = publish, fix, called
        self.t0 = _clock()
        self.log = os.path.join(os.path.dirname(state_path), "main-check", f"{sha[:12]}.log")
        self.named = False                              # 선언한 레인이 다 돈 판의 빨강이고 진 시험의 이름을 다 읽었나(`measure`)

    def say(self, line):
        print(f"[main-check] {line}", flush=True)

    def note(self, line):
        """화면과 그 커밋의 로그에 함께."""
        self.say(line)
        self.keep(f"[main-check] {line}\n")

    def keep(self, text, mode="a"):
        """그 커밋의 로그에 쓴다. 로그를 못 쓴 것이 판정을 바꾸지 않는다."""
        try:
            os.makedirs(os.path.dirname(self.log), exist_ok=True)
            with open(self.log, mode, encoding="utf-8", errors="replace") as f:
                f.write(text)
            if mode == "w":
                here = os.path.dirname(self.log)
                old = [os.path.join(here, n) for n in os.listdir(here) if re.fullmatch(r"[0-9a-f]{12}\.log", n)]
                for p in sorted(old, key=os.path.getmtime, reverse=True)[KEEP_LOGS:]:
                    os.unlink(p)
        except OSError as e:
            self.say(f"로그를 못 썼다 — {e}")

    def state(self):
        return mainfix.load(self.state_path)

    def save(self, change):
        mainfix.update(self.state_path, change)

    # ── 무거운 시험 한 줄 ──

    @contextlib.contextmanager
    def heavy(self):
        """이 머신에서 무거운 것을 돌아도 되나 — `heavy.lock` 을 혼자 쥔 동안만 참이다."""
        f = None
        with contextlib.suppress(OSError):
            f = pcrun.heavy_slot(wait_s=pcrun.LINE_LOCK_S if self.called.job else 0)
            if f is None and not self.called.job:
                self.say("이 머신에서 도는 무거운 시험이 끝나기를 기다린다")
                f = pcrun.heavy_slot(wait_s=LINE_HAND_WAIT_S)
        try:
            yield f is not None
        finally:
            if f is not None:
                f.close()

    # ── 시험 ──

    def command(self, argv, cwd, timeout, **env):
        """게이트와 같은 낮은 우선순위, 같은 환경(`env` 를 더해)으로 → CompletedProcess."""
        return merge_worker._run_gate_cmd([*merge_worker._low_prio_prefix(), *argv], cwd=cwd, env={**merge_worker._gate_env(), **env},
                                          timeout=timeout)

    def rerun(self, sha, names, end):
        """`sha` 에서 그 시험들만 다시 돈다 → (잰 것만 담은 dict, 하나도 못 쟀으면 None · 시한에 걸려 못 잰 시험들 · 차례가 안 와
        안 돈 시험들). 워크트리를 못 만들면 `Unsure`. 시한은 이 부름의 것과 게이트가 레인에 거는 것 둘이다."""
        said, late, idle = [], set(), set()

        def run(argv, cwd, env, timeout):
            try:
                p = merge_worker._run_gate_cmd(argv, cwd=cwd, env=env, timeout=timeout)
            except subprocess.TimeoutExpired:
                late.update(names)
                raise
            said.append(p.stdout or "")
            idle.update(n for n in names if f" 못 잼 · {_arg(n)!r} · {gatefail.NOT_RUN}" in (p.stderr or ""))
            late.update(n for n in names if f" 못 잼 · {_arg(n)!r} · 시한 " in (p.stderr or ""))
            return p

        with _tree(self.repo, sha) as temp:
            def once(who):
                return gatefail.rerun([*merge_worker._low_prio_prefix(), *self.gate["rerun"]],
                                      os.path.join(temp, self.gate["cwd"]), who, env=merge_worker._gate_env(),
                                      timeout=max(1, end - _clock()), run=run)
            got = once(names)
            if got is None and said:
                # 하나라도 못 재면 전부 못 쟀다고 온다. 줄이 나온 것만 다시 부르면 못 재는 시험 하나가 나머지를 가리지 않는다
                some = [n for n in names if f" 다시 · {_arg(n)} · " in said[0]]
                got = once(some) if some and len(some) < len(names) else None
            return got, late - idle - set(got or ()), idle - set(got or ())

    def measure(self):
        """(진 시험들, 이름 없이 진 레인 `{레인: 요약}`, 이번 커밋에서 다시 잰 값, 차례가 안 와 못 잰 시험들). 앞 둘이 비면 초록이다.
        못 쟀으면 `Unsure`."""
        timeout = self.gate.get("timeout") or merge_worker.GATE_TIMEOUT_SEC
        limit = timeout                                  # 지금 도는 명령에 준 시한 — 넘긴 까닭 줄이 이 값을 말한다
        hand = not self.called.job                      # `pc-run` 이 줄에 붙어 차례를 기다린다. 작업 시한이 없어 넉넉히 준다
        with _tree(self.repo, self.sha) as temp:
            try:
                cwd, p, sent = os.path.join(temp, self.gate["cwd"]), None, _pcrun_argv(self.gate, self.sha)
                if sent:
                    limit = MAINCHECK_PC_DEADLINE_S + (LINE_HAND_WAIT_S if hand else 0) + PCRUN_GRACE_S
                    p = self.command(sent, cwd, limit, **({pcrun.TICKET_ENV: self.called.ticket} if self.called.ticket else {}))
                    if p.returncode == pcrun.BACK_RC:        # 자리를 못 지켰고 되돌리는 알림도 못 갔다 — 잰 것이 없다
                        raise Unsure("시험이 줄로 돌아갔다")
                    if p.returncode == PCRUN_INFRA_RC:       # PC 에 못 보냈다 — 빨강이 아니다. 여기서 한 번 더 잰다
                        self.note("PC 로 못 보냈다 — 여기서 잰다")
                        p = None
                    else:
                        self.called.used = True
                if p is None:
                    ends, spent = not hand and bool(sent), _clock() - self.t0        # 작업 시한 안에서 PC 가 쓰고 남긴 만큼만 돈다
                    left = here_timeout(timeout, spent) if ends else timeout
                    short = tmpsweep.room_for_full()     # PC 로 보낸 갈래는 이 머신의 자리를 안 쓴다
                    if short:
                        raise Unsure(short)
                    if sent:                             # 물러난 판도 이 머신의 차례를 새로 받는다(설계 4.3) — 줄 밖에서 돌면 줄이 이 머신을 비었다고 본다
                        limit = (int(MAINCHECK_WALL_SEC - merge_worker.BASE_RERUN_TIMEOUT_SEC - spent) if ends
                                 else left + LINE_HAND_WAIT_S + PCRUN_GRACE_S)          # 마감은 도는 시간, 이것은 기다릴 몫까지다
                        p = self.command(_pcrun_argv(self.gate, self.sha, here=left), cwd, limit)
                        if p.returncode in (pcrun.BACK_RC, PCRUN_INFRA_RC):
                            raise Unsure("이 머신의 차례를 못 받았다")
                        self.called.used = True
                    else:
                        with self.heavy() as free:
                            if not free:
                                raise Unsure("이 머신에서 도는 무거운 시험이 안 끝났다")
                            limit, self.called.used = left, True
                            p = self.command(self.gate["all"], cwd, limit)
                rc, text = p.returncode, (p.stdout or "") + (p.stderr or "")
            except subprocess.TimeoutExpired as e:
                rc, text = None, merge_worker._as_text(e.stdout) + merge_worker._as_text(e.stderr)
            except OSError as e:
                raise Unsure(f"게이트 명령을 못 돌렸다({type(e).__name__}: {e})") from e
        self.keep(text, "w")
        if rc == merge_worker.GATE_LATE_RC:              # 진 레인이 모두 시한에 끊겼다. 진 시험이 섞였으면 게이트가 1 로 끝낸다
            raise Unsure(f"게이트가 제 시한에 끊겼다(종료코드 {rc})")
        if rc == 0:
            ok, why = merge_worker.gate_verdict({"gate_marks": self.gate["marks"]}, text, rc)
            return [], {} if ok else {"게이트": why}, {}, []
        names, whole = gatefail.parse(text)
        lanes = gatefail.unnamed(text)
        again, late, idle = (self.rerun(self.sha, names, _clock() + merge_worker.BASE_RERUN_TIMEOUT_SEC) if names
                             else ({}, set(), set()))
        again = again or {}
        shaky = [n for n in names if again.get(n) == "통과"]
        self.named = whole and rc == 1 and len(shaky) <= SHAKY_MAX and gatefail.ran_all(text, self.gate["marks"])
        for n in shaky:
            self.note(f"흔들림 · {_arg(n)} — 혼자 돌리면 통과한다")
        for n in names:
            if again.get(n) == gatefail.IDLE:
                self.note(f"안 돌았다 · {_arg(n)} — {NOT_ALONE}")
        red = [n for n in names if n not in shaky]
        if whole and not red and not lanes and rc == 1 and len(names) <= SHAKY_MAX:
            self.note(f"진 시험 {len(names)}개가 하나씩 다시 돌리면 모두 통과한다 — 초록으로 본다")
            return [], {}, {}, []
        idle = [n for n in red if n in idle]
        if idle:
            self.note(f"차례가 안 와 못 쟀다 · {mainfix.few([_arg(n) for n in idle])}")
            red = [n for n in red if n not in idle]      # 안 돈 시험은 멎은 것일 수도 없다 — 빨강으로 세지 않는다(이슈 #20735)
        if red and late.issuperset(red):
            self.note(f"다시 재다 시한을 넘겼다 · {mainfix.few([_arg(n) for n in red])}")
            red = []                                    # 하나도 확인하지 못했다 — 부하로 느린 것을 빨강으로 치면 헛 수리 세션이 뜬다
        if not red and not lanes:
            first = next((ln.strip()[:200] for ln in text.splitlines() if " : 실패 · " in ln), f"게이트 종료코드 {rc}")
            raise Unsure("진 시험을 다시 재다 시한을 넘겼다" if late else
                         f"진 시험 {len(idle)}개가 다시 잴 차례를 못 받았다" if idle else
                         f"진 시험 {len(shaky)}개가 혼자 돌리면 다 통과한다" if shaky else
                         f"시한 {limit}초를 넘겼다" if rc is None else f"다시 잴 시험 이름이 없다: {first}")
        return red, lanes, again, idle

    # ── 판정마다 ──

    def go(self):
        did = mainfix.resume("deploy", state_path=self.state_path) if self.fix else None
        if did:
            self.say(f"앞에서 못 끝낸 배포 수리 이슈를 마저 했다({did})")
        last = self.state().get("last") or {}
        if last.get("sha") == self.sha:
            return self.same(last)
        rc = self.owed(last)
        if rc is not None and (rc or self.state()["last"].get("publish") in PUBLISH_LEFT or self.left() < MEASURE_SEC):
            self.say(f"새 커밋 {self.sha[:12]} 은 다음 차례가 잰다")
            return rc
        self.say(f"전체 시험 · {self.sha[:12]}")
        try:
            red, lanes, again, idle = self.measure()
        except Unsure as e:
            return self.unsure(e)
        return self.red(red, lanes, again, idle) if red or lanes else self.green()

    def left(self):
        """이 차례에 남은 시간(초). 줄에 붙어 손으로 돌린 것은 작업 시한이 없어 늘 처음 그대로다."""
        return MAINCHECK_WALL_SEC - (int(_clock() - self.t0) if self.called.job else 0)

    def owed(self, last):
        """잰 커밋의 발행이 남았는데 main 이 앞으로 갔다 → 그 발행을 먼저 한 종료코드, 할 것이 없거나 이미 한 번 이렇게 했으면 None."""
        if not self.publish or last.get("verdict") != "green" or last.get("publish") not in PUBLISH_LEFT or last.get("again"):
            return None
        self.save(lambda s: s["last"].update(again=True))       # 하다 죽어도 다음 차례는 새 커밋을 잰다
        self.say(f"앞서 초록으로 잰 {last['sha'][:12]} 의 발행부터 한다")
        old = Turn(self.repo, self.state_path, last["sha"], None, publish=True, fix=self.fix, called=self.called)
        old.t0 = self.t0
        return old.hand_over()

    def same(self, last):
        """지난번에 잰 커밋 그대로다 — 시험은 다시 안 돌고, 그때 못 끝낸 것만 마저 한다."""
        if last.get("verdict") == "green":
            self.freed(last.get("publish"))
        if last.get("todo") and self.fix:
            self.open()
        elif last.get("publish") in PUBLISH_LEFT and self.publish:
            return self.hand_over()
        else:
            self.say(f"할 일 없음 — 지난번에 잰 {self.sha[:12]} 그대로다({'초록' if last.get('verdict') == 'green' else '빨강'})")
        return 0

    def unsure(self, why):
        n = self.state().get("unsure", 0) + 1
        self.save(lambda s: s.update(unsure=n))
        self.note(f"못 쟀다({n}번째 잇달아) — {why}. 기록은 그대로 두고 다음 차례가 다시 잰다 · 로그 {self.log}")
        return 2 if n >= UNSURE_LIMIT else 0

    def record(self, verdict, **more):
        last = {"sha": self.sha, "verdict": verdict, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "log": self.log, **more}
        self.save(lambda s: s.update(last=last, unsure=0, **({"green": self.sha} if verdict == "green" else {})))
        _wake_held()                    # 발행(40분까지)보다 앞이다 — 멈춰 둔 배포가 발행을 기다리지 않는다

    def green(self):
        self.record("green", publish="todo")
        self.note(f"초록 · {self.sha[:12]}")
        self.freed("todo")
        return self.hand_over()

    def hand_over(self):
        """발행할 것이 남았다 → 종료코드. 줄에서 불린 작업이면 발행은 제 자리를 따로 잡는다 — 이어서 하면 전체 시험의 차례 하나로 타워를
        두 번 쓰고, 차례를 기다리는 시간이 작업 시한을 먹는다."""
        if not (self.publish and self.called.job):
            return self.release()
        self.note("발행은 줄에 따로 섰다 — 차례가 오면 한다" if self.called.stand(self.sha) else "발행은 다음 차례가 한다")
        return 0

    def freed(self, publish):
        """main 이 초록이다 — 열린 시험 수리를 기록에서 뺀다. 발행본에서 진 시험이 든 칸은 발행까지 돼야(`publish` 가 `ok`) 풀린 것이다."""
        what = "main 전체 시험 초록" + ("이고 발행됐다" if publish == "ok" else "")
        if publish != "ok" and any(t.startswith(PUB) for t in mainfix.slot(self.state(), "tests").get("tests", ())):
            return
        issue = mainfix.settle("tests", f"{what} — {self.sha[:12]}", state_path=self.state_path)
        if issue:
            self.say(f"{what} — 수리 이슈 #{issue} 를 기록에서 뺐다")

    def release(self):
        """잰 커밋을 발행한다 → 종료코드."""
        if not self.publish:
            self.say("발행하지 않았다(--no-publish) — 다음 차례가 한다")
            return 0
        try:
            with self.heavy() as free:
                if not free:
                    self.note("발행하지 않았다 — 이 머신에서 도는 무거운 시험이 안 끝났다. "
                              + ("줄로 돌아간다" if self.called.back() else "다음 차례가 한다"))
                    return 0
                left = self.left()
                if left < PUBLISH_MIN_SEC:
                    self.note(f"발행하지 않았다 — 남은 {left}초로는 못 끝낸다. 다음 차례가 이 발행부터 한다")
                    return 0
                self.called.used = True
                p = merge_worker._run_gate_cmd([os.path.join(self.repo, "bin", "publish"), "--push", "--ref", self.sha,
                                                "--tests-within", str(left - PUBLISH_TAIL_SEC)],
                                               cwd=self.repo, env={**os.environ, "WATCHDOG_LINE_TURN": "1"}, timeout=left - 60)
            rc, text = p.returncode, (p.stdout or "") + (p.stderr or "")
        except subprocess.TimeoutExpired as e:
            rc, text = None, merge_worker._as_text(e.stdout) + f"\n시한 {int(e.timeout)}초를 넘겼다"
        except OSError as e:
            rc, text = None, f"발행 명령을 못 돌렸다({type(e).__name__}: {e})"
        self.keep(text)
        tail = next((ln.strip() for ln in reversed(text.splitlines()) if ln.strip()), "출력 없음")
        if rc in (0, 4):                                # 4 는 push 는 됐고 발행 도구의 상태 파일만 못 쓴 것이다
            def done(s):
                s["last"]["publish"] = "ok"
                s["published"] = self.sha
            self.save(done)
            self.freed("ok")
            self.note(f"발행 · {self.sha[:12]} · {tail}")
            return 0 if rc == 0 else 3
        if rc == 1 and _published_tree_red(text):
            todo = self.publish_todo(text, tail)
            self.save(lambda s: s["last"].update(publish="red", todo=todo))
            self.note(f"발행본 시험이 빨강 — 발행하지 않았다 · {tail}")
            self.open()
            return 1
        self.save(lambda s: s["last"].update(publish="stop"))
        self.note(f"main 은 초록인데 발행이 멈췄다(종료코드 {rc}) — 다음 차례가 발행만 다시 한다 · {tail}")
        return 3

    def red(self, red, lanes, again, idle):
        good = self.state().get("green")
        end = _clock() + max(0, min(BLAME_SEC, self.left() - RECORD_SEC))      # 작업 시한은 SIGKILL 이다 — 탓을 못 찾아도 빨강은 적는다

        def ask(sha, names):
            try:
                return self.rerun(sha, names, end)[0]
            except Unsure as e:
                self.note(f"탓 찾기 · {e}")
                return None
        # 이번 커밋에서 못 잰 시험은 다른 커밋에서도 믿을 수 없다 — 나머지만 묻고 범위는 통째로 둔다
        why = blame(self.repo, good, self.sha, [n for n in red if again.get(n) == "짐"], ask, end)
        whole = {"commit": None, "why": "range", "range": (good, self.sha)} if merges(self.repo, good, self.sha) else {
            "commit": None, "why": "no-good", "range": None}
        why = {n: why.get(n, whole) for n in red}
        # `sure` 는 `blame` 이 이 빨강의 전부라는 표지다 — 안 잰 시험이 있으면 멈춰 둔 배포를 풀 근거가 못 된다(`deployhold.red_by`)
        facts = {"blame": {_arg(n): why[n] for n in red}, "sure": self.named and not lanes and not idle}
        todo = self.red_todo(red, lanes, why, good, idle, _deploy_held({"verdict": "red", **facts}),
                             {n for n in red if again.get(n) == gatefail.IDLE})
        self.record("red", tests=todo["tests"], **facts, todo=todo)
        self.note(f"빨강 · {self.sha[:12]} · {todo['title']} · 탓한 이슈 "
                  + (", ".join(f"#{i}" for i in todo["blamed"]) or "없음"))
        self.open()
        return 1

    def open(self):
        """기록에 적어 둔 수리 이슈(`last.todo`)를 연다. 못 열었으면 적어 둔 채 남겨 다음 차례가 다시 한다."""
        if not self.fix:
            self.say("수리 이슈를 열지 않았다(--no-fix) — 다음 차례가 한다")
            return
        todo = self.state()["last"]["todo"]
        got = mainfix.open_fix("tests", todo["title"], todo["body"], todo["tests"], self.sha, state_path=self.state_path,
                               blamed=todo["blamed"])
        if got["issue"] is None:
            self.note("수리 이슈를 못 열었다 — 다음 차례가 다시 한다")
            return
        self.save(lambda s: s["last"].update(todo=None))
        did = {"new": "열고 세션을 띄웠다", "kept": "이미 고치는 중이다", "noted": "새로 진 시험을 더했다",
               "stop": "같은 고장이 되풀이돼 사람을 불렀다", "failed": "세션이나 로그를 못 붙였다"}[got["did"]]
        self.note(f"빨강 · {todo['title']} — 수리 이슈 #{got['issue']}: {did}")

    # ── 수리 이슈의 글 ──

    def subject(self, sha):
        _rc, out, _err = merge_worker._git(self.repo, "log", "-1", "--format=%s", sha)
        return out.split(" — ", 1)[0][:120]

    def since(self, good, bad, what):
        """`good` 뒤 `bad` 까지의 머지 목록 절. 견줄 것이 없으면 그 까닭이다."""
        line = merges(self.repo, good, bad)
        if not line:
            return [f"## {what} 뒤의 머지", "", f"{what} 기록이 없다." if not good else
                    f"{what}({good[:12]})이 {bad[:12]} 의 조상이 아니다. 이력이 바뀌었거나 사이에 머지가 없다."]
        head = [f"- 앞의 {len(line) - MERGES_SHOWN}개는 뺐다"] if len(line) > MERGES_SHOWN else []
        return [f"## {what}({good[:12]}) 뒤의 머지", "", *head,
                *(f"- `{c[:12]}` {self.subject(c)}" for c in line[-MERGES_SHOWN:])]

    def red_todo(self, red, lanes, why, good, idle, held, unproved=()):
        """(진 시험, 탓, 차례가 안 와 못 잰 시험, 이 빨강이 관제소 배포를 막나, 다시 불러도 안 돈 진 시험) → 수리 이슈 하나의 재료. 같은 시험이 두 레인(짧은 점검과 pytest)에서 지면 한 줄이다."""
        by_name = {}
        for n in red:
            by_name.setdefault(n[1], n)
        tests = [*by_name, *(f"{lane} 레인" for lane in lanes)]
        rows, blamed, spans = [], [], []
        seen = mainfix._seen(self.state(), "tests")      # 앞 수리 이슈의 수 — 이번 것은 이슈를 만든 뒤에 오른다. 못 읽으면 빈 기록이다

        def often(name):
            n = seen.get(name, [0])[0]
            return f" · 최근 7일 안에 수리 이슈 {n + 1}번째" if n else ""
        for name, n in by_name.items():
            w = why[n]
            if w["why"] == "found":
                subject = self.subject(w["commit"])
                said = f"`{w['commit'][:12]}` {subject} 부터 진다"
                blamed += re.findall(r"\A\[#(\d+)\]", subject)
            elif w["why"] == "base":
                said = f"마지막 초록({good[:12]})에서도 진다. 머지 탓이 아니다. 개인 플러그인, 날짜, 이 컴퓨터의 상태를 본다"
            elif w["why"] == "range":
                said = f"`{w['range'][0][:12]}` 다음부터 `{w['range'][1][:12]}` 까지로만 좁혔다"
                spans.append(tuple(w["range"]))
            else:
                said = "견줄 마지막 초록이 없어 탓을 찾지 않았다"
                spans.append((good, self.sha))
            rows.append(f"- `{name}`({n[0]}): {said}{often(name)}" + (f". {NOT_ALONE}" if n in unproved else ""))
        rows += [f"- {lane} 레인: 다시 돌 시험 이름이 없다. {said[:300]}{often(f'{lane} 레인')}" for lane, said in lanes.items()]
        if lanes:
            spans.append((good, self.sha))
        alone = [_arg(n) for n in by_name.values() if n not in unproved]
        again = [shlex.join([*self.gate["rerun"], *alone])] if alone else []
        again += [shlex.join(self.gate["all"])] if lanes or len(alone) < len(by_name) else []
        unrun = {n[1]: n[0] for n in idle if n[1] not in by_name}
        unrun = ["## 못 잰 시험", "", "전체 시험에서는 졌는데, 다시 잴 때 다른 실행이 자리를 쥐고 있어 차례가 안 와 돌지 못했다. 진 시험으로 세지 않았고 "
                 "탓한 머지도 찾지 않았다. main 을 다음에 잴 때 함께 잰다.", "", *(f"- `{n}`({lane})" for n, lane in unrun.items()), ""] if unrun else []
        goes = ("머지는 계속되지만 관제소 배포가 멈춰 있다. 급하면 사람이 손으로 `bin/deploy-console` 로 배포한다." if held
                else "머지는 계속되고, 이 빨강은 관제소 배포를 막지 않는다.")
        body = [f"main {self.sha[:12]} 의 전체 시험이 졌다. 고칠 때까지 공개 발행이 멈춘다. {goes}", "",
                "## 진 시험", "", *rows, "", *unrun, "## 다시 도는 명령", "", *(f"    {c}" for c in again), ""]
        for a, b in dict.fromkeys(spans):
            body += [*self.since(a, b, "마지막 초록" if a == good else "좁힌 자리"), ""]
        return {"title": "main 전체 시험 빨강 — " + _first(tests), "body": "\n".join([*body, *self.ending(held)]), "tests": tests,
                "blamed": list(dict.fromkeys(int(i) for i in blamed))}

    def publish_todo(self, text, tail):
        names = [gatefail._name(ln.rstrip()) or ln.split()[1] for ln in text.splitlines() if re.match(r"(FAILED|ERROR) \S", ln)]
        tests = [PUB + n for n in dict.fromkeys(names)] or [PUB + "게이트"]
        body = [f"main {self.sha[:12]} 은 전체 시험이 초록인데 발행본(공개 트리)의 시험이 졌다. 고칠 때까지 공개 발행이 멈춘다.", "",
                "발행본에는 `specs/` 와 프로젝트 플러그인이 없다. 거기 기대는 시험이나 코드가 흔한 까닭이다. 탓한 머지는 찾지 않았다.", "",
                "## 진 시험", "", *(f"- `{t[len(PUB):]}`" for t in tests), "", f"발행 도구의 마지막 줄: {tail[:300]}", "",
                "## 다시 도는 명령", "", "    bin/publish --dry-run --ref HEAD", "",
                *self.since(self.state().get("published"), self.sha, "마지막 발행"), ""]
        return {"title": "공개 발행 빨강 — " + _first([t[len(PUB):] for t in tests]), "body": "\n".join([*body, *self.ending()]),
                "tests": tests, "blamed": []}

    def ending(self, held=False):
        """「할 일」 절. `held` 면 관제소 배포가 main 초록을 기다리는 중이라(`deployhold`), 고침이 머지되면 3시간 차례 전에 다시 잰다."""
        again = ("관제소 배포가 멈춰 있어, 고침이 머지되면 main 전체 시험을 바로 다시 띄우고 초록이면 배포가 풀린다. 급하면 사람이 손으로 "
                 "`bin/deploy-console` 로 배포한다." if held else "main 은 다음 3시간 차례에 다시 잰다(급하면 `bin/main-check`).")
        return ["## 할 일", "", "고치거나, 탓한 머지를 되돌리는 커밋을 만들어 머지 큐에 올린다. 머지 큐의 짧은 점검은 이 시험을 돌지 않을 수 있으니 "
                f"올리기 전에 위 명령으로 통과를 본다. {again}", "",
                mainfix.revert_note(), "",
                "이 시험이 수리 이슈에 두 번째부터 오른 것이면, 고칠 때 짧은 점검에 넣을지 본다: `bin/claude-test` 의 `PRECHECK`. "
                "넣는 것은 진짜 브라우저를 띄우지 않고 부하에 흔들리지 않는 시험만이다.", "", f"로그: {self.log}"]


def _published_tree_red(text):
    """발행 도구가 시험이나 게이트의 빨강으로 멈췄나. 종료코드 1 은 잡지 못한 예외(디스크가 찬 것 등)의 것이기도 하고, 시한을 넘기거나 요약
    없이 죽은 pytest 도 판정은 빨강이다. 그런 것은 코드 탓이 아니라서 다음 차례가 발행만 다시 한다."""
    return bool(re.search(r"^\[publish\] 판정 · 빨강", text, re.M) and re.search(
        r"^\[publish\] pytest (?:· 건너뜀\(게이트 빨강\)|\S+ · 빨강 · .*(?:\d+ (?:failed|errors?)\b|· 첫 실패 ))", text, re.M))


def _first(tests):
    return tests[0][:120] + (f" 외 {len(tests) - 1}건" if len(tests) > 1 else "")


def _elsewhere(repo):
    """저장소의 집이 다른 PC 라 여기서 못 재는 까닭, 재도 되면 빈 글(이슈 #20676). 관제소 PC 는 제 기준 브랜치가 집에서 받은 끝과 같으면 잰다 — 재는 것은 커밋 하나의
    임시 워크트리라 어디서 재도 같다. 기록과 발행 사본이 여기 있어 발행도 여기서 이어진다. 집이 끊겼으면 마지막으로 받은 끝을 잰다."""
    import config
    import farside
    import mergehome
    top = os.path.realpath(repo)
    for key, spec in config.MERGE_REPOS.items():
        if spec.get("path") and os.path.realpath(spec["path"]) == top:
            try:
                pc = mergehome.where(key)
            except farside.Trouble as e:
                return f"재지 않았다 — {e.why}"
            if pc is None:
                return ""
            if why := _behind(key, pc) if pc else "관제소 PC 가 잰다":
                return f"재지 않았다 — {key} 의 집이 {pc or mergehome.HUB_WORD} 다. {why}"
    return ""


HOME_SEC = 60                   # 집의 끝을 받는 시한


def _behind(key, pc):
    """이 관제소 PC 의 기준 브랜치가 집 `pc` 에서 받은 끝과 다른 까닭, 같으면 빈 글. 안 닿는 집은 새로 못 받을 뿐이다."""
    import farside
    import gather
    try:
        repo = gather._repo(key)
        with contextlib.suppress(farside.Trouble):
            gather.pull(key, pc, repo.base, sec=HOME_SEC)
        with gather._lock(key, HOME_SEC):
            why, _later = gather._home_base(repo, pc)
    except farside.Trouble as e:
        why = e.why
    return why and f"여기 {key} 가 집의 끝을 못 따라갔다({why})"


def run(repo, state_path, *, publish=True, fix=True):
    """전체 시험 한 차례 → 종료코드(머리말)."""
    if why := _elsewhere(repo):
        print(f"[main-check] {why}", flush=True)
        return 2
    called = Called(os.environ)
    try:
        return _run(os.path.realpath(repo), os.path.abspath(state_path), called, publish=publish, fix=fix)
    finally:
        called.leave()


def _lock(path):
    """락 하나, 1초를 다시 보고도 못 쥐면 None. 이 락이 비었나를 재는 쪽(`deployhold._running`)이 눈 깜짝할 사이 쥔다 — 그것을 도는 것으로
    읽으면 3시간 회차 하나가 빈다."""
    for _ in range(5):
        lock = merge_worker._try_flock(path)
        if lock is not None:
            return lock
        time.sleep(0.2)
    return None


def _run(repo, state_path, called, **opts):
    only_publish = called.step == PUBLISH_STEP
    try:
        sha, gate = (None, None) if only_publish else declared(repo)
    except Refused as e:
        print(f"[main-check] {e}", flush=True)
        return 2
    with contextlib.ExitStack() as held:
        for path in _lock_paths(repo, state_path):
            lock = _lock(path)
            if lock is None:
                # 도는 쪽이 못 쟀거나 빨강이면 앞서 초록이던 커밋을 발행할 이가 없다 — 발행할 것이 남았으면 줄에 남는다
                left = only_publish and (mainfix.load(state_path).get("last") or {}).get("publish") in PUBLISH_LEFT
                print("[main-check] 이미 도는 것이 있다 — " + ("발행은 줄로 돌아간다" if left and called.back() else "아무것도 하지 않았다"),
                      flush=True)
                return 0
            held.callback(lock.close)
        if only_publish:                # main 의 지금 끝은 아직 안 쟀다 — 잰 커밋을 발행한다
            last = mainfix.load(state_path).get("last") or {}
            if last.get("publish") not in PUBLISH_LEFT:
                print("[main-check] 할 일 없음 — 발행할 것이 남지 않았다", flush=True)
                return 0
            return Turn(repo, state_path, last["sha"], None, called=called, **opts).release()
        return Turn(repo, state_path, sha, gate, called=called, **opts).go()


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(prog="main-check", description="main 의 끝 커밋에 전체 시험을 한 번 돌고 초록이면 발행한다")
    ap.add_argument("--repo-dir", default=here, metavar="DIR", help="잴 저장소(기본은 이 명령이 든 체크아웃)")
    ap.add_argument("--state", default=mainfix.DEFAULT_STATE, metavar="FILE", help=f"기록 파일(기본 {mainfix.DEFAULT_STATE})")
    ap.add_argument("--no-publish", action="store_true", help="초록이어도 발행하지 않는다")
    ap.add_argument("--no-fix", action="store_true", help="빨강이어도 수리 이슈를 열지 않는다")
    a = ap.parse_args(argv)
    # 사람이나 systemd 가 멈출 때 도는 시험과 워크트리를 거두고 나간다. 배치의 시한은 SIGKILL 이라 여기 안 온다 — 그때 남은 것은 다음 실행이 치운다
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    return run(os.path.expanduser(a.repo_dir), os.path.expanduser(a.state), publish=not a.no_publish, fix=not a.no_fix)
