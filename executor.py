"""실행기 데몬 — 팀 콘솔 P4(이슈 #1159, 하위 설계 2 의 3·5·7절).

팀원 머신(과 공용 실행기)에서 돌고, 팀 콘솔에 **묻기만 한다** — 열린 포트가 없다. 하는 일:

- `hello` 로 저를 알리고(도커 도달 `docker_ok` 를 싣는다 — 팀 게이트 도커 레인, 하위 설계 5 의 2.3. 게이트 자리 상한
  `gate_max_parallel` 도 싣는다), 끌어오기 스레드 하나가 `GET /api/executor/work?free=<n>&gate_free=<g>` 을 늘 하나 열어 둔다(콘솔이
  25초까지 붙든다). 받은 일은 일마다 작업 스레드에서 `run_one` 으로 처리한다.
- 맥박 스레드 하나가 15초마다 `POST /api/executor/beat` 를 보낸다. 장부의 미보고 결과와, 이 실행기가 띄운 세션의
  칸·세션 기록 증분·우편 칸(`executor_beat.collect`)을 싣는다. 공용 실행기(hello 답의 `unattended`)면 계정 풀의
  줄(`accounts`, `pool.rows`)도 싣고, 사용량 스레드 하나가 `pool.READ_EVERY_SEC` 마다 계정을 차례로 읽는다(#1163).
- 네트워크 오류는 2초에서 두 배씩 60초까지 기다렸다가 다시 붙는다. 401(토큰 폐기)이면 「토큰 폐기됨」을 남기고
  종료 코드 3 으로 멈춘다(유닛의 `RestartPreventExitStatus=3`). SIGTERM 이면 `bye` 를 보내고 0 으로 끝난다.
  고리들은 예상 밖 예외에도 죽지 않는다 — 남기고 같은 백오프로 다시 돈다(맥박 실패도 같은 2→60초).
- 한 머신에 데몬은 하나다 — 장부 옆 잠금 파일(`daemon.lock`)에 `flock` 을 걸고, 이미 잡혀 있으면 시작 정리도
  hello 도 하지 않고 `EXIT_LOCKED`(4)로 끝난다.

**장부**(`JOURNAL`, JSON 줄): 일을 시작하기 전에 「시작」을, 끝나면 「결과」를 적고 그다음 콘솔에 보낸다. 한 번 임대된
일은 다시 오지 않지만(at-most-once), 오더라도 장부에 「시작」이 있으면 **다시 실행하지 않는다** — 결과가 있으면 그
결과를, 없으면 `uncertain` 을 보고한다(3.4 의 3겹). 착지(`merge_land`)는 「시작」 줄에 페이로드를 적어 두고, 결과가
없으면 다시 하지 않고 잰 끝 결과를 보고한다(결정 Y14). 보내지 못한 결과는 다음 맥박이 싣는다.

**처리기는 직접 부른다**(`work.run` 을 지나지 않는다) — `work.run` 은 이 머신의 tracker DB 에 행을 쓰고 콘솔 쪽 기록
몫(`dispatch._rec_launch` 따위)까지 부른다. 기록 몫은 결과가 콘솔에 닿을 때 콘솔이 부른다.

**발사 몫**: 세션 토큰이 실린 일(`launch`·`resume`·`session`)은 처리기를 부르기 전 `.pending-<일>` 표식을 두고,
id8 을 받자마자 `session-tokens/<id8>`(0600)를 쓰고 표식을 지운다(세션 CLI 는 표식이 있을 때만 제 토큰 파일을
기다린다, `config._session_token`). `launch`·`session` 은 같은 토큰을 세션 env 로도 건넨다(열린 결정 2).

**거절 규칙**(`check`): 이 실행기가 처리하지 않는 종류, 발사 옵션 밖 칸, 무인 발사를 안 받는 실행기의 `skip_perms`,
그 이슈에 묶인 세션이 이 머신에 살아 있음(3.4 의 2겹), 등록 저장소 밖 `cwd`. 남은 기계 자리표시는 처리기 안의 `dispatch._fill` 이 `work.Refused` 로 거절한다(한 번만 채운다).

이 모듈은 DB 를 열지 않는다(실행기 머신에는 콘솔 DB 가 없다)."""
import contextlib
import datetime
import fcntl
import functools
import glob
import http.client
import json
import os
import re
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import claude_run
import claudedirs
import config
import executor_beat
import pool
import transcript
import work
from executor_beat import PROTO, VERSION

JOURNAL = os.path.expanduser("~/.watchdog/executor/journal.jsonl")
LAST_BEAT = os.path.expanduser("~/.watchdog/executor/last-beat")
BEAT_SEC = 15
POLL_TIMEOUT_SEC = 40           # 콘솔이 25초 붙드는 끌어오기보다 넉넉히
CALL_TIMEOUT_SEC = 15
STOP_JOIN_SEC = 5               # 멈춘 뒤 고리 스레드를 기다리는 상한(끌어오기는 40초 붙들릴 수 있어 다 기다리지 않는다)
BACKOFF_START, BACKOFF_CAP = 2, 60
EXIT_LOCKED = 4                 # 같은 장부를 쓰는 데몬이 이미 돈다(3 은 토큰 폐기 — 유닛이 다시 띄우지 않는 값)
# 맥박 하나에 싣는 장부 몫의 상한 — 콘솔 상한(1 MiB, `executor_api.BEAT_MAX_BYTES`)보다 넉넉히 작게(F8).
BEAT_JOURNAL_BYTES = 700_000
KEEP_DAYS = 14                  # 보고된 장부 줄을 남겨 두는 날 수(다시 받으면 실행하지 않으려고)
STALE_REASON = "실행기가 결과를 적기 전에 멈췄다 — 세션·명령이 돌았는지 모른다"
TEAM_LEASE_PAD_SEC = 600        # 머지 계열 `started` 임대의 여유(하위 설계 4 의 7.3 「+ 10분」)

# 이 실행기가 처리하는 종류(전역 제약). 머지 계열 일곱 — `submit`·`submit_after`(Task 8), 팀 락 셋
# `merge_prepare`·`merge_land`·`merge_after`(Task 9), 팀 게이트 `gate`(Task 10), 개인 큐 `merge_local`(Task 11).
DAEMON_KINDS = ("launch", "resume", "stop", "chat", "code_mail", "diff", "command", "session",
                "oneshot", "repo_probe", "plugin_job", "submit", "submit_after",
                "merge_prepare", "merge_land", "merge_after", "gate", "merge_local")
# 장부 「시작」 줄에 페이로드를 적는 종류 — 죽은 뒤 재기 때 다시 하지 않고 잰다(결정 Y14, preflight F6).
# `merge_land` 는 `team_merge_exec.measure_land`, `merge_local` 은 `merge_worker.measure_merge_local`.
_JOURNAL_PAYLOAD_KINDS = ("merge_land", "merge_local")
# 처리기 페이로드에 일 번호를 싣는 칸 — `merge_after` 가 선언을 읽은 뒤 제 `started` 임대를 다시 보고한다.
_WORK_KEY = "_work"
UPLOAD_TIMEOUT_SEC = 120        # bundle 올리기·받기(50MB 까지) 한 소켓 동작의 기다림
# 발사 처리기(`dispatch._h_launch`)를 타는 종류 — 페이로드가 `run_claude` 의 인자 사전이다.
_LAUNCHERS = ("launch", "session", "oneshot")
# 세션을 띄우는 종류 — 그 결과 줄의 `result.id8` 이 맥박에 싣는 「이 실행기가 띄운 세션」이다. `chat` 은 세션을
# 되살렸을 때만 결과에 `id8` 이 있다(소켓으로 닿은 대화는 없다, `dispatch._chat_by_sid`).
_SESSION_KINDS = ("launch", "session", "resume", "chat")
# 세션 env 로도 토큰을 건네는 종류(열린 결정 2) — `resume` 은 토큰 파일만.
_ENV_KINDS = ("launch", "session")
# 발사 페이로드에서 받는 칸(F2) — 구조 칸과 옵션 칸. 정본 이름 `name`·`resume` 도 받는다.
_STRUCT_KEYS = frozenset({"prompt", "seq", "cwd", "once", "display", "token", "bound_sids"})
_OPTION_KEYS = frozenset({"model", "effort", "skip_perms", "perm_mode", "name", "resume"})
# 계정 풀(#1163) — 콘솔 답의 `pool` 칸이 없거나 꼴이 아닐 때의 고르기 문턱(전역 제약 `five_hour < 80%`·
# `seven_day < 90%`). 후보가 없으면 처리기를 부르지 않고 이 보고 상태·까닭으로 돌려준다(콘솔이 5분 뒤 다시 낸다).
POOL_FIVE_MAX, POOL_SEVEN_MAX = 80.0, 90.0
HELD = "held"
HELD_REASON = "pool-exhausted"
# 이어 띄우기 전 확인(#1163 Review Focus 2) — 기록이 없는 계정 디렉터리로 `--resume` 하면 CLI 가 그 프롬프트로 새 세션을
# 띄우고 성공처럼 보인다. 띄우기 전에 그 기록 파일을 보고 없으면 이 까닭으로 거절한다.
NO_TRANSCRIPT = "세션 기록이 그 계정 디렉터리에 없다"


def _log(msg):
    print(f"[executor] {msg}", file=sys.stderr, flush=True)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)


# ── 장부 ─────────────────────────────────────────────────────────────────

class Journal:
    """실행기 장부. 줄 꼴 `{"t","work","ev":"start"|"result","kind","issue","state","result","reported"}`, 띄운 세션이
    끝나 맥박에서 뺀 발사 일의 결과 줄은 `"ended": true` 를 더 갖는다.

    붙여 쓰기(시작·결과, fsync)와 통째 다시 쓰기(보고 표시·지우기, 임시 파일 뒤 `os.replace`)가 있다. 다시 쓸 때는
    일마다 마지막 줄만 남기고, 보고된 지 `KEEP_DAYS` 지난 일은 버린다. 끝이 잘린 줄은 읽을 때 건너뛴다."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._last = {}
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            return
        for n, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
                wid = d["work"]
                if not isinstance(wid, int) or d.get("ev") not in ("start", "result"):
                    raise ValueError("꼴이 아니다")
            except (ValueError, KeyError, TypeError) as e:
                _log(f"장부 {n}번째 줄을 건너뛴다({e}): {line[:120]!r}")
                continue
            self._last[wid] = d

    def _append(self, d):
        _private_dir(os.path.dirname(self.path))
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(d, ensure_ascii=False) + "\n").encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        self._last[d["work"]] = d

    def _rewrite(self):
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
        self._last = {w: d for w, d in self._last.items()
                      if not (d.get("reported") and d.get("t", "") < cutoff)}
        _private_dir(os.path.dirname(self.path))
        tmp = f"{self.path}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            body = "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in self._last.values())
            os.write(fd, body.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, self.path)

    def start(self, work_id, kind="", issue=None, payload=None):
        """「시작」 줄. 잴 종류(`_JOURNAL_PAYLOAD_KINDS`)면 페이로드도 적는다 — 재기 때 그것으로 잰다(preflight F6).
        다른 종류는 적지 않는다(발사 페이로드에는 세션 토큰이 실린다)."""
        d = {"t": _now(), "work": work_id, "ev": "start", "kind": kind, "issue": issue,
             "state": "started", "result": {}, "reported": False}
        if kind in _JOURNAL_PAYLOAD_KINDS and isinstance(payload, dict):
            d["payload"] = payload
        with self._lock:
            self._append(d)

    def result(self, work_id, state, result):
        with self._lock:
            prev = self._last.get(work_id) or {}
            self._append({"t": _now(), "work": work_id, "ev": "result", "kind": prev.get("kind", ""),
                          "issue": prev.get("issue"), "state": state, "result": result or {}, "reported": False})

    def seen(self, work_id):
        """그 일의 마지막 줄(사전 사본) 또는 None."""
        with self._lock:
            d = self._last.get(work_id)
            return dict(d) if d is not None else None

    def unreported(self):
        with self._lock:
            return [dict(d) for d in sorted(self._last.values(), key=lambda d: (d.get("t", ""), d["work"]))
                    if d["ev"] == "result" and not d.get("reported")]

    def started(self, kinds=None):
        """「시작」만 있고 결과가 아직 없는 일 번호들."""
        with self._lock:
            return [w for w, d in self._last.items()
                    if d["ev"] == "start" and (kinds is None or d.get("kind") in kinds)]

    def mark_reported(self, work_id):
        with self._lock:
            d = self._last.get(work_id)
            if d is None or d["ev"] != "result" or d.get("reported"):
                return
            self._last[work_id] = dict(d, reported=True)
            self._rewrite()

    def owned(self):
        """이 실행기가 띄워 아직 맥박에 싣는 세션 — id8 → `{work, issue, at}`. 세션을 띄운 종류(`_SESSION_KINDS`)의
        `done` 결과 줄 가운데 `result.id8` 이 꼴이고 「끝남」이 없는 것. 같은 id8 이 둘이면 나중 일."""
        with self._lock:
            lines = sorted(self._last.values(), key=lambda d: (d.get("t", ""), d["work"]))
        out = {}
        for d in lines:
            id8 = (d.get("result") or {}).get("id8")
            if (d["ev"] == "result" and d.get("kind") in _SESSION_KINDS and d.get("state") == "done"
                    and not d.get("ended") and isinstance(id8, str) and claude_run.BG_ID_RE.match(id8)):
                out[id8] = {"work": d["work"], "issue": d.get("issue"), "at": d.get("t", "")}
        return out

    def account_of(self, id8):
        """그 세션(id8)을 띄운·되살린 결과 줄의 계정 이름(`result.account`) 또는 None — 같은 id8 이 둘이면 나중 줄.
        세션을 띄우는 종류(`_SESSION_KINDS`)의 결과 줄만 본다. 계정 없이 띄운 세션(풀 밖)은 None."""
        with self._lock:
            lines = sorted(self._last.values(), key=lambda d: (d.get("t", ""), d["work"]))
        got = None
        for d in lines:
            res = d.get("result") or {}
            if d["ev"] == "result" and d.get("kind") in _SESSION_KINDS and res.get("id8") == id8:
                acct = res.get("account")
                got = acct if isinstance(acct, str) and acct else None
        return got

    def mark_ended(self, work_id):
        """띄운 세션이 끝났고 마지막 증분이 콘솔에 닿았다 — 다시 떠도 맥박에 싣지 않게 적는다."""
        with self._lock:
            d = self._last.get(work_id)
            if d is None or d.get("ended"):
                return
            self._last[work_id] = dict(d, ended=True)
            self._rewrite()

    def drop(self, work_id):
        """콘솔에서 이미 취소된 일 — 장부에서 지운다."""
        with self._lock:
            if self._last.pop(work_id, None) is not None:
                self._rewrite()

    def recover(self, measure=None):
        """데몬이 뜰 때 — 앞 프로세스가 「시작」만 남긴 일은 결과를 모른다. `measure(종류, 페이로드)` 가 끝 결과
        `(상태, 결과)` 를 내면(잴 수 있는 종류 — `merge_land`·`merge_local`, 결정 Y14) 그것을, 아니면 `uncertain` 을 결과로 적어 첫
        맥박에 싣는다."""
        for wid in self.started():
            d = self.seen(wid) or {}
            got = measure(d.get("kind"), d.get("payload")) if measure is not None else None
            self.result(wid, *(got or ("uncertain", {"reason": STALE_REASON})))


# ── 거절 규칙 ─────────────────────────────────────────────────────────────

def _common_dir(path):
    """그 폴더가 속한 저장소의 공용 git 디렉터리(워크트리끼리 같다). 못 재면 빈 값."""
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    out = r.stdout.strip()
    if r.returncode != 0 or not out:
        return ""
    return os.path.realpath(os.path.join(path, out))


def cwd_registered(cwd, conf):
    """`cwd` 가 실행기 설정 `[repos]` 의 저장소나 그 워크트리(그 안 폴더 포함)인가 — 공용 git 디렉터리로 견준다."""
    if not isinstance(cwd, str) or not cwd.strip():
        return False
    mine = _common_dir(os.path.expanduser(cwd))
    if not mine:
        return False
    for path in (conf.get("repos") or {}).values():
        if isinstance(path, str) and path and _common_dir(os.path.expanduser(path)) == mine:
            return True
    return False


def live_bound(bound_sids):
    """콘솔이 실은 「그 이슈에 묶인 세션 id」(sessionId 나 bg id) 가운데 이 머신 등록부에 산 것 하나, 없으면 None.
    등록부를 못 읽으면 `"?"` — 닫히는 쪽으로 틀린다(하위 설계 2 의 3.4 의 2겹: 대조만 한다, DB 는 콘솔 몫).

    등록부는 홈과 계정 디렉터리마다(`pool.names()`, #1163) 따로다 — 모두 대조하고, 하나라도 못 읽으면 `"?"`. 세션을
    한 번도 안 띄운 계정(등록부 폴더 없음)은 「없음」이다(`pool.running`)."""
    ids = {i for i in (bound_sids or ()) if isinstance(i, str) and i}
    if not ids:
        return None
    import sessguard
    try:
        rows = list(sessguard.registry_rows())
        for name in pool.names():
            rows += pool.running(name)
    except (sessguard.RegistryError, ValueError):
        return "?"
    return next((r["bg"] or r["sid"][:8] for r in rows if r["sid"] in ids or r["bg"] in ids), None)


def check(item, conf):
    """거절 이유 또는 None. 발사 처리기를 타는 종류(`launch`·`session`·`oneshot`)만 페이로드를 본다 — 칸 이름,
    `perm_mode`(plan 만), `resume`(이 처리기는 이어 띄우지 않는다 — 빈 값만), 무인 발사 허용, 묶인 세션이 살아 있음
    (`live-session:<id8>`, 등록부를 못 읽으면 `live-session:?`), `cwd` 순."""
    kind = item.get("kind")
    if kind not in DAEMON_KINDS:
        return "kind-not-in-this-executor"
    if kind not in _LAUNCHERS:
        return None
    p = item.get("payload") or {}
    for key in sorted(p):
        if key not in _STRUCT_KEYS and key not in _OPTION_KEYS:
            return f"bad-option:{key}"
    if p.get("perm_mode") not in (None, "", "plan"):
        return "bad-option:perm_mode"
    if p.get("resume") not in (None, "", "-"):
        return "bad-option:resume"
    if p.get("skip_perms") and not conf.get("allow_skip_perms"):
        return "unattended-off"
    live = live_bound(p.get("bound_sids"))
    if live:
        return f"live-session:{live}"
    if not cwd_registered(p.get("cwd"), conf):
        return "cwd-not-registered"
    return None


# ── 처리기 ───────────────────────────────────────────────────────────────

def machine_vals(conf):
    """기계 자리표시 값 — 설정의 `wd_bin`·`wd_dir`·`ctx_cmd`, 비면 이 실행기 코드 트리 자리다(같은 머신 개인 설치의
    `paths.cli_bin` 을 따라가지 않는다)."""
    return {"wd_bin": conf.get("wd_bin") or os.path.join(config.WD_DIR, "bin"),
            "wd_dir": conf.get("wd_dir") or config.WD_DIR,
            "wd_ctx": conf.get("ctx_cmd") or config.CTX_CMD}


def _repo_path(conf, key):
    return ((conf.get("repos") or {}).get(key) or "") if isinstance(key, str) else ""


def _handler(kind, conf):
    """그 종류의 처리기(기계 몫). 부를 때 이름으로 찾는다 — 시험이 몸통을 갈아 끼운다. 무거운 모듈은 지연 import."""
    import dispatch
    if kind in _LAUNCHERS:
        return dispatch._h_launch
    if kind == "repo_probe":
        # 경로는 콘솔이 넣은 값이 아니라 이 실행기의 `[repos]` 다(없으면 재지 않는다).
        return lambda p: dispatch._h_repo_probe(dict(p, local_path=_repo_path(conf, p.get("repo_key"))))
    if kind == "command":
        import repo_jobs
        return functools.partial(repo_jobs.run_command, resolve_path=lambda key: _repo_path(conf, key))
    if kind == "plugin_job":
        import batch
        return functools.partial(batch.run_plugin_job, plugins_dir=conf.get("plugins") or None)
    if kind == "diff":
        import livediff
        return livediff.run_diff
    if kind == "merge_local":
        import merge_worker         # 개인 큐 머지 한 건 — 기계 몫만(기록 몫은 콘솔, 하위 설계 4 의 9.1)
        return lambda p: merge_worker.merge_local_machine(p, conf)
    if kind in ("submit", "submit_after", "merge_prepare", "merge_land", "merge_after", "gate"):
        import team_merge_exec      # 팀 머지 큐의 git 일(개인 락·팀 락 안, 게이트는 락 밖) — 처리기 꼴 `(값, 끝 상태, 결과)` 로 감싼다
        if kind == "submit_after":
            return lambda p: (None, *team_merge_exec.do_submit_after(p, conf))
        if kind == "merge_after":
            return lambda p: (None, *team_merge_exec.do_after(
                p, conf, report_lease=functools.partial(_report_after_lease, conf, p.get(_WORK_KEY))))
        if kind == "gate":
            return lambda p: (None, *team_merge_exec.do_gate(
                p, conf, Client(conf),
                report_lease=functools.partial(_report_gate_lease, conf, p.get(_WORK_KEY))))
        fn = {"submit": team_merge_exec.do_submit, "merge_prepare": team_merge_exec.do_prepare,
              "merge_land": team_merge_exec.do_land, "gate": team_merge_exec.do_gate}[kind]
        return lambda p: (None, *fn(p, conf, Client(conf)))
    return {"resume": dispatch._h_resume, "stop": dispatch._h_stop, "chat": dispatch._h_chat,
            "code_mail": dispatch._h_code_mail}[kind]


def _report_after_lease(conf, work_id, timeouts):
    """`merge_after` 가 선언을 읽은 뒤 — `started` 를 명령 제한 시간 합 + 600초 임대로 다시 보고한다(preflight F7). 닿지
    못해도 일은 계속 돈다(첫 임대 600초 안에 끝나면 그만이고, 아니면 콘솔이 확인 불가로 알린다)."""
    if not isinstance(work_id, int):
        return
    try:
        Client(conf).report(work_id, "started", {}, lease_sec=merge_after_lease_sec(timeouts))
    except Exception as e:                                      # noqa: BLE001 — 임대 연장은 최선 노력
        _log(f"#{work_id} 머지 뒤 작업 임대 연장을 못 보냈다: {type(e).__name__}: {e}")


def _report_gate_lease(conf, work_id, timeout):
    """팀 게이트가 `origin/<base>` 선언을 읽은 뒤 — `started` 를 그 선언의 제한 시간 + 600초 임대로 다시 보고한다(7.3
    「게이트 기한 + 10분」의 기한은 게이트가 실제로 도는 선언의 것이다). 콘솔이 `started` 로 받았으면 True — 그때만
    게이트가 페이로드 `deadline`(콘솔 사본으로 정한 기한) 대신 선언 시한을 쓴다. 닿지 못했거나 거절이면 False."""
    if not isinstance(work_id, int):
        return False
    try:
        reply = Client(conf).report(work_id, "started", {}, lease_sec=int(timeout) + TEAM_LEASE_PAD_SEC)
    except Exception as e:                                      # noqa: BLE001 — 임대 연장은 최선 노력
        _log(f"#{work_id} 게이트 임대 연장을 못 보냈다 — 페이로드 기한을 지킨다: {type(e).__name__}: {e}")
        return False
    return (reply or {}).get("state") == "started"


def _measure(kind, payload, conf):
    """장부에 「시작」만 남은 일의 끝 결과를 잰다(결정 Y14) → `(끝 상태, 결과)`, 잴 수 없으면 None(→ `uncertain`).
    `merge_land` 는 `team_merge_exec.measure_land` — `landed` 면 `done`, 아니면 `failed`. `merge_local` 은
    `merge_worker.measure_merge_local` — 브랜치 끝이 개인 develop 에 있으면(`verdict` `ok`) `done`, 아니면 `failed`."""
    if kind not in _JOURNAL_PAYLOAD_KINDS or not isinstance(payload, dict):
        return None
    try:
        if kind == "merge_local":
            import merge_worker
            got = merge_worker.measure_merge_local(payload, conf)
            return ("done" if got.get("verdict") == "ok" else "failed"), got
        import team_merge_exec
        got = team_merge_exec.measure_land(payload, conf)
    except Exception as e:                                      # noqa: BLE001 — 잴 수 없으면 확인 불가 그대로
        _log(f"{kind} 결과를 못 쟀다 — uncertain 으로 둔다: {type(e).__name__}: {e}")
        return None
    return ("done" if got.get("landed") else "failed"), got


def _handler_payload(kind, payload, conf):
    """처리기에 넘길 페이로드 — 토큰·묶인 세션 목록을 빼고, 발사는 `name` 을 `display` 로, 세션 env 를 더한다."""
    p = {k: v for k, v in payload.items() if k not in ("token", "bound_sids")}
    if kind in _LAUNCHERS:
        name = p.pop("name", None)
        p.pop("resume", None)
        if name and not p.get("display"):
            p["display"] = name
        if kind in _ENV_KINDS and payload.get("token"):
            p["extra_env"] = {"WATCHDOG_TOKEN": payload["token"], "WATCHDOG_OPS": conf.get("console", "")}
    return p


def _call(kind, payload, conf):
    """처리기를 부르고 `(끝 상태, 결과)`. `work.run` 과 같은 접기: 거절은 `refused`, 시간 초과는 결과를 모르니
    `uncertain`, 그 밖 예외는 `failed`."""
    try:
        _value, state, result = _handler(kind, conf)(payload)
    except work.Refused as e:
        return "refused", {"reason": str(e)}
    except subprocess.TimeoutExpired as e:
        return "uncertain", {"error": f"{type(e).__name__}: {e}"}
    except Exception as e:                                      # noqa: BLE001
        return "failed", {"error": f"{type(e).__name__}: {e}"}
    if state not in ("done", "failed", "refused"):
        return "failed", {"error": f"처리기가 모르는 끝 상태: {state}"}
    return state, result if isinstance(result, dict) else {}


def _write_token(id8, token):
    """`session-tokens/<id8>`(0600, 토큰 한 줄) — 임시 파일에 쓰고 바꿔 끼운다(읽는 쪽이 반쯤 쓴 파일을 보지 않게)."""
    d = config.SESSION_TOKEN_DIR
    _private_dir(d)
    tmp = os.path.join(d, f".tmp-{id8}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (token + "\n").encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, os.path.join(d, id8))


def _remove_token(id8):
    if claude_run.BG_ID_RE.match(id8 or ""):
        try:
            os.remove(os.path.join(config.SESSION_TOKEN_DIR, id8))
        except FileNotFoundError:
            pass


def _pending_path(work_id):
    return os.path.join(config.SESSION_TOKEN_DIR, f".pending-{work_id}")


def clear_pending():
    """남은 발사 중 표식을 치운다(데몬 시작) — 죽은 프로세스의 표식이 남으면 같은 머신 개인 세션의 CLI 가 5초씩 선다."""
    for p in glob.glob(os.path.join(glob.escape(config.SESSION_TOKEN_DIR), config.LAUNCH_PENDING_GLOB)):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def _pool_conf(conf):
    p = conf.get("pool")
    return p if isinstance(p, dict) else {}


def _limit(v, default):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 100 else default


def _pool_limits(conf):
    """(`five_hour` 문턱, `seven_day` 문턱) — 콘솔 답의 `pool.five_hour_max`·`seven_day_max`, 없거나 꼴이 아니면 기본."""
    p = _pool_conf(conf)
    return _limit(p.get("five_hour_max"), POOL_FIVE_MAX), _limit(p.get("seven_day_max"), POOL_SEVEN_MAX)


def _pool_off(conf):
    """콘솔이 끈 계정 이름들(`pool.off`). 실효 off 는 이것과 로컬 `<이름>/off` 파일의 합이다 — 콘솔 목록으로 로컬
    파일을 쓰거나 지우지 않는다(그러면 콘솔 답이 실행기 셸의 `executor account off` 를 되돌린다)."""
    off = _pool_conf(conf).get("off")
    return [n for n in off if isinstance(n, str) and n] if isinstance(off, list) else []


def _pool_rows(conf, now=None, running=None):
    five, seven = _pool_limits(conf)
    return pool.rows(now=now, running=running, near=(five, seven), off=_pool_off(conf))


def _pool_running():
    """계정 이름 → 그 계정 디렉터리 등록부에 산 세션 수(`pool.running`) — 맥박 계정 줄의 `running`. 등록부를 못 읽은
    계정은 남기고 뺀다(그 줄은 0). 고르기는 이 값을 쓰지 않는다."""
    out = {}
    for name in pool.names():
        try:
            out[name] = len(pool.running(name))
        except Exception as e:                                  # noqa: BLE001
            _log(f"{name} 의 세션 등록부를 못 읽어 도는 세션 수를 0 으로 보낸다: {type(e).__name__}: {e}")
    return out


def _choose_account(conf, prefer=None):
    """발사 직전 계정 고르기 — `(이름, None)` 또는 후보가 없으면 `(None, held 결과)`. 값이 `pool.FRESH_SEC` 보다
    오래된 계정만 먼저 다시 읽는다(한 계정의 읽기 실패는 남기고 넘어간다 — 앞 값이 `STALE_SEC` 안이면 그대로 쓴다).
    고른 계정은 `last_pick` 을 적는다(동점 가르기). 재설정 시각은 `pool.earliest_reset`.

    `prefer`(이어 띄울 세션의 원래 계정)가 `pool.pick` 의 후보면 그 계정이다 — 결정 D3. 아니면 고른 계정."""
    now = time.time()
    rows = _pool_rows(conf, now)
    stale = pool.due(rows, now=now)
    for name in stale:
        try:
            pool.refresh(name)
        except Exception as e:                                  # noqa: BLE001
            _log(f"{name} 사용량을 발사 전에 못 읽었다 — 앞 값으로 고른다: {type(e).__name__}: {e}")
    if stale:
        now = time.time()
        rows = _pool_rows(conf, now)
    five, seven = _pool_limits(conf)
    name = prefer and pool.pick([r for r in rows if r["name"] == prefer], five_max=five, seven_max=seven, now=now)
    name = name or pool.pick(rows, five_max=five, seven_max=seven, now=now)
    if name is None:
        return None, {"held": HELD_REASON,
                      "resets_at": pool.earliest_reset(rows, now=now, five_max=five, seven_max=seven)}
    try:
        pool.mark_pick(name, now=now)
    except OSError as e:
        _log(f"{name} 의 고른 시각을 못 적었다: {e}")
    return name, None


def _execute(item, conf, journal=None):
    """처리기를 부르는 몸통. 공용 실행기(`pool.enabled`)의 발사 셋은 계정을 골라 그 문맥(`claudedirs.account`, 이
    작업 스레드) 안에서 부르고 결과에 `account` 를 더한다. 후보가 없으면 처리기를 부르지 않고 `held`(#1163).
    풀이 꺼졌으면(팀원 실행기·계정 디렉터리 없음) 지금 그대로다. 이어지는 일(`stop`·`resume`·`chat`)은 그 세션의
    계정(장부 `journal.account_of`)을 따른다 — `_follow`."""
    kind = item["kind"]
    if kind in ("stop", "resume", "chat"):
        return _follow(item, conf, journal)
    account = ctx = None
    if kind in _LAUNCHERS and pool.enabled(conf):
        try:
            account, held = _choose_account(conf)
            ctx = pool.config_dir(account) if account else None
        except Exception as e:                                  # noqa: BLE001 — 처리기는 아직 안 불렸다
            return "failed", {"error": f"계정을 고르지 못했다: {type(e).__name__}: {e}"}
        if account is None:
            _log(f"#{item['id']} 풀 소진 — 띄우지 않고 held 로 보고한다(재설정 {held['resets_at'] or '모름'})")
            return HELD, held
    with claudedirs.account(ctx):
        state, result = _execute_here(item, conf)
    if account:
        result = dict(result, account=account)
    return state, result


def _session_account(journal, sid):
    """그 세션(sessionId 나 bg id — 앞 8자가 id8)을 띄운·되살린 계정 이름(장부) 또는 None(풀 밖·장부 없음)."""
    id8 = sid[:8] if isinstance(sid, str) else ""
    return journal.account_of(id8) if journal is not None and id8 else None


def _account_dir(name):
    return pool.config_dir(name) if name else None


def _transcript_ready(sid, cwd):
    """이 문맥의 세션 기록 `<projects>/<cwd 슬러그>/<sid>.jsonl` 이 있나 — `--resume` 은 그 폴더 슬러그 밑에서만 기록을
    찾는다. 슬러그는 Claude Code 꼴(영숫자 밖 글자를 `-` 로)이고, 기호 링크를 푼 폴더 꼴도 본다. 계정 디렉터리의
    `projects` 는 기준 심링크라(결정 D2) 계정이 바뀌어도 같은 기록을 본다."""
    if not (isinstance(sid, str) and sid and isinstance(cwd, str) and cwd):
        return False
    path = os.path.expanduser(cwd)
    for c in dict.fromkeys((path, os.path.realpath(path))):
        if os.path.isfile(os.path.join(transcript.projects_root(), re.sub(r"[^A-Za-z0-9]", "-", c), f"{sid}.jsonl")):
            return True
    return False


def _socket_session(sid):
    """대화가 소켓으로 닿는가(이 문맥 등록부에 그 세션이 있다). 못 읽으면 참 — 처리기가 같은 조회로 그 실패를 낸다."""
    import peersock
    try:
        return peersock.lookup(sid) is not None
    except Exception:                                           # noqa: BLE001 — 처리기 몫(`failed`)
        return True


def _follow(item, conf, journal):
    """이어지는 일 — 그 세션의 계정 문맥에서 처리기를 부른다(#1163). 장부에 계정이 없으면(사람이 띄운 세션·풀 밖) 문맥
    없이 지금 그대로다.

    - `stop`: `bg_id` 의 계정. 이어달리기의 `if_alive` 새 세대가 다른 계정에 떴으면 그 계정의 `claude agents` 로 산 것을
      보고(`_stop_after`), 멈춤은 옛 세션의 계정에서 한다.
    - `chat`: 소켓으로 닿으면(원래 계정 등록부에 산 세션) 원래 계정. 되살릴 때만 `resume` 과 같다(`_wake`).
    - `resume`: `_wake`."""
    kind, p = item["kind"], item.get("payload") or {}
    if kind == "stop":
        return _stop_after(item, conf, journal)
    sid = p.get("session_id") if kind == "resume" else p.get("sid")
    orig = _session_account(journal, sid)
    try:
        ctx = _account_dir(orig)
    except ValueError as e:
        return "failed", {"error": f"세션의 계정 디렉터리를 못 정했다: {e}"}
    if kind == "chat":
        revive = "sock" not in p and p.get("revive") is True and p.get("resume_cwd")
        with claudedirs.account(ctx):
            if not revive or _socket_session(sid):
                return _execute_here(item, conf)
    return _wake(item, conf, orig, sid, p.get("cwd") if kind == "resume" else p.get("resume_cwd"))


def _wake(item, conf, orig, sid, cwd):
    """멈춘 세션 이어 띄우기(`resume`·`chat` 의 되살리기). 공용 실행기면 결정 D3 — 원래 계정이 후보면 그 계정, 아니면
    고른 계정, 후보가 없으면 `held`. 풀이 꺼진 실행기는 원래 계정(없으면 문맥 없이 지금 그대로). 계정 문맥이면 띄우기
    전에 그 디렉터리에서 세션 기록을 보고, 없으면 `refused`(`NO_TRANSCRIPT`) — 띄우지 않으니 고아 세션도 없다. 결과에
    이어 띄운 계정 `account`."""
    account = orig
    try:
        if pool.enabled(conf):
            account, held = _choose_account(conf, prefer=orig)
            if account is None:
                _log(f"#{item['id']} 풀 소진 — 이어 띄우지 않고 held 로 보고한다(재설정 {held['resets_at'] or '모름'})")
                return HELD, held
        ctx = _account_dir(account)
    except Exception as e:                                      # noqa: BLE001 — 처리기는 아직 안 불렸다
        return "failed", {"error": f"계정을 고르지 못했다: {type(e).__name__}: {e}"}
    with claudedirs.account(ctx):
        if ctx and not _transcript_ready(sid, cwd):
            _log(f"#{item['id']} {account} 디렉터리에 세션 {sid} 의 기록이 없다 — 이어 띄우지 않는다")
            return "refused", {"reason": NO_TRANSCRIPT}
        state, result = _execute_here(item, conf)
    if account:
        result = dict(result, account=account)
    return state, result


def _stop_after(item, conf, journal):
    """멈춤 — `bg_id` 를 띄운 계정 문맥에서 처리기를 부른다. `if_alive`(이어달리기의 새 세대)가 다른 계정 디렉터리에
    떴으면 산 것인지는 그 계정에서 보고(없으면 거절, 못 물어보면 실패) 처리기에는 `if_alive` 없이 넘긴다."""
    p = item.get("payload") or {}
    after = p.get("if_alive") or ""
    try:
        ctx = _account_dir(_session_account(journal, p.get("bg_id")))
        after_ctx = _account_dir(_session_account(journal, after)) if after else ctx
    except ValueError as e:
        return "failed", {"error": f"세션의 계정 디렉터리를 못 정했다: {e}"}
    if after_ctx != ctx:
        # 새 세대가 다른 계정 디렉터리에 떴다 — 옛 계정의 agents 목록에는 없으니 그 계정에서 본다(`_h_stop` 과 같은 판정)
        import dispatch
        try:
            with claudedirs.account(after_ctx):
                alive = after in {a.get("id") for a in dispatch.agents()}
        except Exception as e:                                  # noqa: BLE001 — 못 물어봤다
            return "failed", {"error": f"{type(e).__name__}: {e}"}
        if not alive:
            return "refused", {"reason": f"새 세션 {after} 이 agents 목록에 없다 — 옛 세션 {p.get('bg_id')} 은 그대로 "
                                         "둔다(STOP-SKIPPED)"}
        item = dict(item, payload={k: v for k, v in p.items() if k != "if_alive"})
    with claudedirs.account(ctx):
        return _execute_here(item, conf)


def _execute_here(item, conf):
    """처리기를 부르는 몸통 — 발사 몫(표식, 토큰 파일)과 `stop` 뒤 토큰 파일 지우기를 둘러싼다."""
    wid, kind = item["id"], item["kind"]
    payload = item.get("payload") or {}
    token = payload.get("token") if isinstance(payload.get("token"), str) else ""
    hp = _handler_payload(kind, payload, conf)
    if kind in ("merge_after", "gate"):
        hp[_WORK_KEY] = wid
    if not token:
        state, result = _call(kind, hp, conf)
    else:
        _private_dir(config.SESSION_TOKEN_DIR)
        pending = _pending_path(wid)
        os.close(os.open(pending, os.O_WRONLY | os.O_CREAT, 0o600))
        try:
            state, result = _call(kind, hp, conf)
            id8 = result.get("id8") or ""
            if state == "done" and claude_run.BG_ID_RE.match(id8):
                try:
                    _write_token(id8, token)
                except OSError as e:
                    # 세션은 이미 떴다 — 발사 결과(id8)를 지우면 콘솔이 세션을 묶지 못한다. 세션 CLI 는 표식이
                    # 사라지면 기다리지 않고 env 토큰(launch·session)이나 개인 토큰 길로 간다
                    _log(f"#{wid} 세션 {id8} 의 토큰 파일을 못 썼다: {e}")
        finally:
            try:
                os.remove(pending)
            except FileNotFoundError:
                pass
    if kind == "stop" and state == "done":
        _remove_token(payload.get("bg_id"))
    return state, result


# ── 콘솔 클라이언트 ───────────────────────────────────────────────────────

class NetError(Exception):
    """닿지 못했다(연결·TLS·시간 초과·5xx) — 기다렸다가 다시."""


class TlsError(NetError):
    """인증서 검증 실패 — 데몬에게는 다른 네트워크 오류와 같다(다시). 설치 확인은 따로 안내한다(`hello_check`)."""


class CaError(Exception):
    """설정의 `ca` 파일을 못 읽는다(없음·PEM 아님) — 다시 해도 같다. 문구는 그 경로를 짚는 한 줄이다."""


class Revoked(Exception):
    """401 — 실행기 토큰이 폐기됐거나 틀렸다. 데몬은 멈춘다(종료 코드 3)."""


class HttpError(Exception):
    """콘솔이 확정적으로 거절했다(4xx). 다시 보내도 같다."""

    def __init__(self, code, msg):
        super().__init__(f"HTTP {code}: {msg}")
        self.code = code
        self.msg = msg


class Client:
    """실행기가 콘솔에 보내는 요청 — 끝점 다섯(hello·끌어오기·보고·맥박·bye)과 저장소 묶기, bundle 올리기·받기(팀 머지 큐).
    인증은 `X-Watchdog-Token` 하나. 콘솔 주소는 경로를 품을 수 있다(`config.console_url`). TLS 는 `config.ssl_context`(설정 `ca`)."""

    def __init__(self, conf):
        self.base = conf.get("console") or ""
        self.token = conf.get("token") or ""
        self.ca = config.executor_ca(self.base, conf)           # 이 클라이언트가 믿는 CA 파일('' 이면 시스템 CA)
        try:
            self.ctx = config.ssl_context(self.base, conf)
        except OSError as e:                                    # ssl.SSLError 도 OSError 다
            why = e.strerror if isinstance(e, FileNotFoundError) else str(e)
            raise CaError(f"`ca` 파일 {self.ca} 를 못 읽는다 — 경로와 PEM 꼴을 확인: {why}") from None

    def _call(self, method, path, body=None, timeout=CALL_TIMEOUT_SEC, *, upload=None):
        """`upload` 가 파일 경로면 본문은 그 파일 바이트(`application/octet-stream`, 길이를 미리 단다)다."""
        headers = {"X-Watchdog-Token": self.token}
        with contextlib.ExitStack() as stack:
            if upload is not None:
                data = stack.enter_context(open(upload, "rb"))
                headers["Content-Type"] = "application/octet-stream"
                headers["Content-Length"] = str(os.fstat(data.fileno()).st_size)
            else:
                data = None if body is None else executor_beat.wire(body)
                if data is not None:
                    headers["Content-Type"] = "application/json"
            req = urllib.request.Request(config.console_url(self.base, path), data=data, method=method,
                                         headers=headers)
            raw = self._open(req, timeout)
        try:
            out = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HttpError(200, "응답이 JSON 이 아니다 — 콘솔 주소가 경로를 품는지 확인") from None
        if not isinstance(out, dict):
            raise HttpError(200, "응답이 JSON 객체가 아니다")
        return out

    def _open(self, req, timeout, sink=None):
        """응답 본문 바이트. `sink`(쓰기 파일)가 있으면 본문을 거기로 흘려 쓰고 빈 바이트를 낸다(bundle 받기)."""
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.ctx) as r:
                if sink is not None:
                    shutil.copyfileobj(r, sink, 1024 * 1024)
                    return b""
                return r.read()
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode("utf-8", "replace")
            if e.code == 401:
                raise Revoked(msg) from None
            if e.code >= 500:
                raise NetError(f"HTTP {e.code}: {msg}") from None
            raise HttpError(e.code, msg) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            if isinstance(e, ssl.SSLCertVerificationError) or isinstance(
                    getattr(e, "reason", None), ssl.SSLCertVerificationError):
                raise TlsError(f"{type(e).__name__}: {e}") from None
            raise NetError(f"{type(e).__name__}: {e}") from None

    def hello(self, body):
        return self._call("POST", "/api/executor/hello", body)

    def poll(self, free, gate_free=0):
        """`gate_free` 가 0 이면 싣지 않는다 — 콘솔은 없는 값을 0 으로 읽는다."""
        q = f"free={int(free)}" + (f"&gate_free={int(gate_free)}" if gate_free else "")
        return self._call("GET", f"/api/executor/work?{q}", timeout=POLL_TIMEOUT_SEC).get("work") or []

    def report(self, work_id, state, result, lease_sec=None):
        body = {"state": state, "result": result or {}}
        if lease_sec is not None:
            body["lease_sec"] = int(lease_sec)
        return self._call("POST", f"/api/executor/work/{int(work_id)}", body)

    def beat(self, body):
        return self._call("POST", "/api/executor/beat", body)

    def bye(self):
        return self._call("POST", "/api/executor/bye", {})

    def repo(self, body):
        """저장소 묶기(`bin/executor repo`) — 데몬은 부르지 않는다."""
        return self._call("POST", "/api/executor/repo", body)

    def default(self):
        """이 실행기를 주인의 기본 실행기로(`bin/executor install --default`, 이슈 #1267 T8) — 데몬은 부르지 않는다."""
        return self._call("POST", "/api/executor/default", {})

    def get(self, path):
        """실행기 토큰으로 닿는 그 밖의 JSON 받기(팀 머지 큐의 제출 후보 `merge_bundles.MERGED_API` 따위)."""
        return self._call("GET", path)

    def upload(self, path, file_path):
        """bundle 올리기(팀 머지 큐, `merge_bundles` 끝점) — `path` 는 쿼리까지 든 끝점 경로, 본문은 파일 바이트."""
        return self._call("POST", path, timeout=UPLOAD_TIMEOUT_SEC, upload=file_path)

    def download(self, path, file_path):
        """bundle 받기(팀 머지 큐, `merge_bundles` 끝점) — 본문(JSON 이 아니라 bundle 바이트)을 `file_path` 에 쓴다.
        오류 응답은 다른 요청과 같이 접는다(401 은 `Revoked`, 4xx 는 `HttpError`)."""
        req = urllib.request.Request(config.console_url(self.base, path), method="GET",
                                     headers={"X-Watchdog-Token": self.token})
        with open(file_path, "wb") as f:
            self._open(req, UPLOAD_TIMEOUT_SEC, sink=f)


# hello 한 번의 판정 문구(설치 4단계·`bin/executor hello`). 콘솔 주소가 경로를 품는다(하위 설계 5 의 3.4) — 뿌리 주소로
# 치면 프록시가 404 나 다른 앱의 HTML 을 낸다.
HELLO_TLS = "시스템 CA 가 이 주소의 인증서를 믿지 않는다 — `ca` 를 지정하거나 주소를 확인"
HELLO_TLS_CA = "`ca`({ca})가 이 주소의 인증서를 믿지 않는다 — `ca` 파일이나 주소를 확인"
HELLO_TOKEN = "토큰이 틀렸거나 폐기됨"
HELLO_PATH = "콘솔 주소가 경로를 품는지 확인(예: …/watchdog)"


def hello_check(client, body):
    """hello 한 번 → (종료 코드, 한 줄). 0 이면 줄은 콘솔 답(JSON), 3 은 401, 1 은 그 밖의 실패와 그 까닭."""
    try:
        out = client.hello(body)
    except Revoked as e:
        return 3, f"{HELLO_TOKEN} ({e})"
    except TlsError as e:
        ca = getattr(client, "ca", "")
        return 1, f"{HELLO_TLS_CA.format(ca=ca) if ca else HELLO_TLS} ({e})"
    except HttpError as e:
        if e.code in (200, 404):                 # 200 은 JSON 이 아닌 답(`Client._call`)
            return 1, f"{HELLO_PATH} ({e})"
        return 1, f"콘솔이 hello 를 거절했다: {e}"
    except NetError as e:
        return 1, f"콘솔에 못 닿았다 — 주소를 확인: {e}"
    return 0, json.dumps(out, ensure_ascii=False)


def hello_once(conf):
    """그 설정(디스크가 아니어도 된다 — 설치는 쓰기 전의 새 값으로 친다)으로 hello 한 번 → `hello_check` 의
    (종료 코드, 한 줄). `ca` 파일을 못 읽으면 (1, 그 경로를 짚는 한 줄)."""
    try:
        client = Client(conf)
    except CaError as e:
        return 1, str(e)
    return hello_check(client, Daemon(conf, client=client, journal=object()).hello_body())


def code_server_alive(url, wait):
    """설치 7단계(이슈 #1246)의 확인 — 이 머신 code-server 의 `url`(`/healthz`, 인증 없이 답한다)이 `wait` 초 안에 200 을
    내나. 콘솔 호출이 아니라 `config.cli_request` 를 거치지 않는다(설치 CLI 의 맨 요청 그물 밖으로 여기 둔다).
    인증서는 재지 않는다 — 살아 있나만 묻는 자리라 자체 서명도 통과시킨다(믿을지는 보는 사람 브라우저의 몫이다)."""
    import ssl
    ctx = ssl._create_unverified_context()
    deadline = time.monotonic() + max(0.0, wait)
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2, context=ctx) as r:
                if r.status == 200:
                    return True
        except (OSError, ValueError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def skip_perm_prompt_ok():
    """이 머신 claude 설정(`$CLAUDE_CONFIG_DIR` 또는 `~/.claude`)의 `settings.json` 에 `skipDangerousModePermissionPrompt`
    가 참인가 — hello 의 `skip_perm_prompt_ok` 칸(이슈 #1267 T7). 없으면 무인 발사가 `--bg with bypassPermissions
    requires accepting the disclaimer first` 로 죽는다(2026-10-23 실측). 계정 풀의 계정은 이 `settings.json` 을
    심링크로 나눠 쓴다(`pool.LINKS`). 못 읽음·깨짐·참이 아닌 값은 False."""
    d = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join("~", ".claude")
    try:
        with open(os.path.join(os.path.expanduser(d), "settings.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("skipDangerousModePermissionPrompt") is True


def docker_ok(timeout=5):
    """`docker info` 가 `timeout` 초 안에 0 으로 끝나면 True — hello 의 `docker` 칸(하위 설계 5 의 2.3: 팀 게이트의
    도커 레인을 이 실행기에서 돌릴 수 있나). 없음·실패·시간 초과는 False."""
    try:
        r = subprocess.run(["docker", "info"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


# ── 일 하나 ──────────────────────────────────────────────────────────────

def _pos_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def merge_after_lease_sec(timeouts):
    """`merge_after` 의 임대 — 안에 든 `command` 작업 제한 시간의 합 + 600초(하위 설계 4 의 7.3). 실행기가 선언을 읽은
    뒤 이 값으로 `started` 를 다시 보고한다(preflight F7). 읽기 전 첫 보고는 합이 0 이다."""
    return sum(t for t in timeouts if _pos_int(t)) + TEAM_LEASE_PAD_SEC


def _lease_sec(kind, payload):
    """`started` 보고의 임대 길이 — 저장소 `command` 는 제한 시간 + 120초(동기 길의 `task.timeout + 120` 과 같다).
    머지 계열(하위 설계 4 의 7.3): `submit`·`merge_prepare`·`merge_land`·`submit_after` 는 600초, `gate` 는 페이로드의
    `deadline` + 600초, `merge_local` 은 개인 큐 게이트 기한 + 600초(`merge_worker.merge_local_lease_sec` — 저장소 선언 시한),
    `merge_after` 는 `merge_after_lease_sec`. 그 밖은 None(콘솔 기본 60초)."""
    t = payload.get("timeout")
    if kind == "command" and _pos_int(t):
        return t + 120
    if kind in ("submit", "merge_prepare", "merge_land", "submit_after"):
        return TEAM_LEASE_PAD_SEC
    if kind == "gate":
        d = payload.get("deadline")
        return (d if _pos_int(d) else 0) + TEAM_LEASE_PAD_SEC
    if kind == "merge_local":
        import merge_worker
        return merge_worker.merge_local_lease_sec(payload.get("repo"))
    if kind == "merge_after":
        return merge_after_lease_sec(())
    return None


def _send(journal, client, work_id, state, result):
    """결과 하나를 보고하고, 콘솔이 받았거나 확정 거절했으면 보고된 것으로 적는다. 닿지 못했거나(네트워크)
    본문이 끝점 상한을 넘었으면(413) 미보고로 남겨 맥박이 싣는다. 401 은 그대로 올린다."""
    try:
        client.report(work_id, state, result)
    except NetError as e:
        _log(f"#{work_id} 결과를 못 보냈다 — 맥박이 싣는다: {e}")
        return
    except HttpError as e:
        if e.code == 413:
            _log(f"#{work_id} 결과가 보고 상한을 넘었다 — 맥박이 싣는다")
            return
        _log(f"#{work_id} 결과를 콘솔이 거절했다: {e}")
    journal.mark_reported(work_id)


def run_one(item, conf, journal, client):
    """일 하나(하위 설계 2 의 3.3·3.4). ① 장부에 이미 있으면 실행하지 않고 그 결과(없으면 잰 끝 결과 — `merge_land`
    ·`merge_local` 만, 결정 Y14 — 그것도 없으면 `uncertain`)를 보고
    ② `check` 가 이유를 내면 `refused` ③ 「시작」을 적고 `started` 보고(그 답이 `cancelled` 면 그만둔다)
    ④ 처리기(자리표시는 그 안의 `dispatch._fill` 이 한 번 채운다) ⑤ 「결과」를 적고 보고. 401 은 올린다."""
    wid, kind = item["id"], item.get("kind")
    payload = item.get("payload") or {}
    seen = journal.seen(wid)
    if seen is not None and not (seen["ev"] == "result" and seen.get("state") == HELD):
        # `held`(풀 소진) 결과 줄은 「안 돈 일」이다 — 콘솔이 같은 일 번호로 다시 내준 것을 이번에는 돌린다
        if seen["ev"] == "result":
            state, result = seen["state"], seen.get("result") or {}
        else:
            state, result = _measure(seen.get("kind"), seen.get("payload"), conf) or \
                ("uncertain", {"reason": STALE_REASON})
            journal.result(wid, state, result)
        _log(f"#{wid} 은 장부에 이미 있다 — 실행하지 않고 {state} 를 보고한다")
        _send(journal, client, wid, state, result)
        return
    why = check(item, conf)
    if why:
        journal.result(wid, "refused", {"reason": why})
        _send(journal, client, wid, "refused", {"reason": why})
        return
    journal.start(wid, kind, item.get("issue_id"), payload)
    entered = False
    try:
        try:
            reply = client.report(wid, "started", {}, lease_sec=_lease_sec(kind, payload))
        except (NetError, HttpError) as e:
            reply = {}
            _log(f"#{wid} 시작 보고를 못 했다 — 그대로 실행한다: {e}")
        if (reply or {}).get("state") == "cancelled":
            _log(f"#{wid} 은 콘솔에서 취소됐다 — 실행하지 않는다")
            journal.drop(wid)
            return
        entered = True
        state, result = _execute(item, conf, journal)
    except BaseException as e:
        # 시작 줄 뒤의 예상 밖 예외 — 결과 줄 없이 두면 그 일이 「시작」으로 남아 발사 자리가 재기동 때까지 새고,
        # 콘솔은 임대 만료 뒤 `uncertain` 만 본다. 처리기 몸통에 들어간 뒤면 돌았는지 모르니 `uncertain`, 그 앞이면
        # 돌지 않았으니 `failed`. 401 이면 결과 줄만 남기고 올린다(데몬이 멈추고, 새 토큰의 첫 맥박이 싣는다)
        state = "uncertain" if entered else "failed"
        result = {"error": f"{type(e).__name__}: {e}"}
        if entered:
            result["reason"] = STALE_REASON
        journal.result(wid, state, result)
        if isinstance(e, Revoked) or not isinstance(e, Exception):
            raise
        _log(f"#{wid} 처리 중 예상 밖 예외 — {state} 로 적는다: {result['error']}")
    else:
        journal.result(wid, state, result)
    _send(journal, client, wid, state, result)


# ── 데몬 ─────────────────────────────────────────────────────────────────

class Backoff:
    """2→4→…→60초. `reset` 하면 처음부터."""

    def __init__(self):
        self.cur = None

    def next(self):
        self.cur = BACKOFF_START if self.cur is None else min(BACKOFF_CAP, self.cur * 2)
        return self.cur

    def reset(self):
        self.cur = None


def _fit_journal(lines, cap):
    """맥박에 실을 장부 줄 — 합이 `cap` 을 넘지 않게 앞에서부터. 첫 줄 혼자 넘치면 결과를 오류 한 줄로 줄여 보낸다
    (그대로 두면 그 맥박이 매번 413 이라 그 실행기의 정산이 영영 멈춘다)."""
    out, size = [], 0
    for d in lines:
        entry = {"work": d["work"], "state": d["state"], "result": d.get("result") or {}}
        n = len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
        if n > cap and not out:
            entry = {"work": d["work"], "state": "failed",
                     "result": {"error": f"결과가 {n}바이트로 맥박 상한을 넘어 버렸다({d['state']})"}}
            return [entry]
        if size + n > cap:
            break
        out.append(entry)
        size += n
    return out


def _code_url(conf):
    """실행기 설정 `[code] server_url`(설치 7단계가 적는다, 이슈 #1246) — 글이 아니면 빈 값."""
    code = conf.get("code")
    url = code.get("server_url") if isinstance(code, dict) else ""
    return url.strip() if isinstance(url, str) else ""


class Daemon:
    def __init__(self, conf, *, client=None, journal=None):
        self.conf = conf
        self.client = client if client is not None else Client(conf)
        self.journal = journal if journal is not None else Journal(JOURNAL)
        self.beat_sec = BEAT_SEC
        self.last_beat = LAST_BEAT      # 맥박 시각 자리 — 만들 때 잡는다(멈춘 뒤 남은 맥박이 바뀐 전역을 읽지 않게, 이슈 #1238)
        self.inflight = {}              # 작업 스레드에 넘긴 일 번호 → 종류
        self.live = 0                   # 마지막 맥박이 산 것으로 보고한 세션 수
        self.offsets = {}               # sid → 콘솔에 닿은 세션 기록 끝 바이트(맥박 200 뒤에만 나아간다)
        self.misses = {}                # id8 → 레지스트리에서 연달아 안 보인 맥박 수(끝남 문턱, 맥박 200 뒤에만 나아간다)
        self.held = {}                  # id8 → 깨진 레지스트리 파일 탓에 셈을 버틴 연달은 맥박 수(상한, 같은 때 나아간다)
        self.pids = {}                  # id8 → 마지막으로 보인 (pid, 시작 시각) — 깨진 파일의 귀속(같은 때 나아간다)
        self.exit_code = 0
        self._stop = threading.Event()
        self._lock = threading.Lock()

    # 시험이 갈아 끼운다 — 멈추라는 신호가 오면 True.
    def wait(self, sec):
        return self._stop.wait(sec)

    def stop(self, code=None):
        if code is not None:
            self.exit_code = code
        self._stop.set()

    def _revoked(self, e):
        _log(f"토큰 폐기됨 — 콘솔이 401 을 냈다. 멈춘다(새 토큰으로 다시 설치): {e}")
        self.stop(3)

    def prepare(self):
        """시작 정리 — 남은 발사 표식 치우기, 앞 프로세스가 「시작」만 남긴 일을 `uncertain` 으로, 기계 값 정하기."""
        import dispatch
        clear_pending()
        self.journal.recover(measure=lambda kind, payload: _measure(kind, payload, self.conf))
        dispatch.use_machine_vals(machine_vals(self.conf))

    def hello_body(self):
        return {"proto": PROTO, "version": VERSION, "wd_bin": machine_vals(self.conf)["wd_bin"],
                "max_sessions": int(self.conf.get("max_sessions") or 0),
                "allow_skip_perms": bool(self.conf.get("allow_skip_perms")),
                "repos": sorted(self.conf.get("repos") or {}), "docker": docker_ok(),
                "gate_max_parallel": self.gate_max_parallel(), "skip_perm_prompt_ok": skip_perm_prompt_ok()}

    def gate_max_parallel(self):
        """`executor.toml` 의 `[gate] max_parallel`(기본 1) — 콘솔이 게이트 자리 상한으로 쓴다(hello)."""
        n = (self.conf.get("gate") or {}).get("max_parallel")
        return n if _pos_int(n) else work.GATE_MAX_PARALLEL_DEFAULT

    def hello(self):
        """닿을 때까지 `hello`. 닿으면 True, 멈춰야 하면(401·확정 거절·멈춤 신호) False."""
        back = Backoff()
        while not self._stop.is_set():
            try:
                self._take_hello(self.client.hello(self.hello_body()))
                return True
            except Revoked as e:
                self._revoked(e)
                return False
            except HttpError as e:
                _log(f"hello 를 콘솔이 거절했다 — 멈춘다: {e}")
                self.stop(1)
                return False
            except NetError as e:
                delay = back.next()
                _log(f"콘솔에 못 닿았다 — {delay}초 뒤 다시: {e}")
                if self.wait(delay):
                    return False
        return False

    def _take_hello(self, reply):
        """hello 답에서 이 실행기가 쓸 값을 `conf` 에 남긴다 — `unattended`(그 실행기 행의 값, 계정 풀을 켤지).
        칸이 없는 콘솔(P6 이전)이면 거짓이다."""
        reply = reply if isinstance(reply, dict) else {}
        self.conf["unattended"] = reply.get("unattended") is True
        self._take_pool(reply)

    def _take_pool(self, reply):
        """hello·맥박 답의 `pool` 칸(문턱·콘솔이 끈 계정)을 `conf["pool"]` 로 — 칸이 없는 답(옛 콘솔)은 앞 값을 둔다."""
        if isinstance(reply.get("pool"), dict):
            self.conf["pool"] = reply["pool"]

    def free(self):
        """빈 발사 자리 = `max_sessions` − (장부상 시작한 발사 일 ∪ 작업 스레드에 넘긴 발사 일 + 산 세션)."""
        with self._lock:
            mine = {w for w, k in self.inflight.items() if k in work.LAUNCH_KINDS}
        busy = mine | set(self.journal.started(kinds=work.LAUNCH_KINDS))
        return max(0, int(self.conf.get("max_sessions") or 0) - len(busy) - self.live)

    def gate_free(self):
        """빈 게이트 자리 = `[gate] max_parallel` − (장부상 시작한 `gate`·`merge_local` ∪ 작업 스레드에 넘긴 그 일)."""
        with self._lock:
            mine = {w for w, k in self.inflight.items() if k in work.GATE_SLOT_KINDS}
        busy = mine | set(self.journal.started(kinds=work.GATE_SLOT_KINDS))
        return max(0, self.gate_max_parallel() - len(busy))

    def _worker(self, item):
        try:
            run_one(item, self.conf, self.journal, self.client)
        except Revoked as e:
            self._revoked(e)
        except Exception as e:                                  # noqa: BLE001
            _log(f"#{item.get('id')} 처리 중 예외: {type(e).__name__}: {e}")
        finally:
            with self._lock:
                self.inflight.pop(item.get("id"), None)

    def _dispatch(self, item):
        """받은 일 하나를 작업 스레드에 넘긴다. 같은 일 번호가 이미 처리 중이면 건너뛴다 — 장부 확인(`seen`)과 시작 줄
        사이에 거절 규칙(git 서브프로세스)이 끼어 있어, 겹쳐 온 같은 일은 장부만으로는 두 번 돈다. 스레드를 못 띄우면
        실행하지 않은 일이니 `failed` 결과 줄을 적어 맥박이 싣게 한다."""
        if not isinstance(item, dict) or not isinstance(item.get("id"), int):
            _log(f"꼴이 아닌 일을 건너뛴다: {item!r:.200}")
            return
        wid = item["id"]
        with self._lock:
            if wid in self.inflight:
                _log(f"#{wid} 은 이미 처리 중이다 — 겹쳐 온 것을 건너뛴다")
                return
            self.inflight[wid] = item.get("kind")
        try:
            threading.Thread(target=self._worker, args=(item,), daemon=True, name=f"executor-work-{wid}").start()
        except Exception as e:                                  # noqa: BLE001
            with self._lock:
                self.inflight.pop(wid, None)
            _log(f"#{wid} 작업 스레드를 못 띄웠다 — 실행하지 않고 failed 로 적는다: {type(e).__name__}: {e}")
            if self.journal.seen(wid) is None:
                self.journal.result(wid, "failed", {"error": f"작업 스레드를 못 띄웠다: {type(e).__name__}: {e}"})

    def poll_loop(self):
        """끌어오기 고리. 예상 밖 예외에도 스레드가 끝나지 않는다(남기고 같은 백오프로 다시) — 끝나면 맥박은 「살아
        있음」을 말하는데 일을 영영 받지 않는 반쯤 죽은 데몬이 되고, 프로세스가 살아 있어 유닛도 다시 띄우지 않는다."""
        back = Backoff()
        while not self._stop.is_set():
            try:
                items = self.client.poll(self.free(), self.gate_free())
                back.reset()
                for item in items:
                    self._dispatch(item)
                continue
            except Revoked as e:
                self._revoked(e)
                return
            except (NetError, HttpError) as e:
                why = f"끌어오기 실패: {e}"
            except Exception as e:                              # noqa: BLE001
                why = f"끌어오기 중 예상 밖 예외: {type(e).__name__}: {e}"
            delay = back.next()
            _log(f"{why} — {delay}초 뒤 다시")
            if self.wait(delay):
                return

    def account_rows(self):
        """맥박 `accounts` 칸 — 계정 풀을 쓰는 공용 실행기면 `pool.rows()`(콘솔 문턱·끈 목록, 계정마다 도는 세션 수
        `_pool_running`으로), 아니면 빈 목록."""
        return _pool_rows(self.conf, running=_pool_running()) if pool.enabled(self.conf) else []

    def live_conf(self):
        """맥박 `worktrees`·`code_server_url` 이 읽는 실행기 설정 — 파일을 맥박마다 다시 읽는다(이슈 #1246). 데몬이 뜬 뒤
        `executor repo` 가 `[repos]` 에 저장소를 더하고, 설치 7단계가 데몬을 띄운 뒤에 `[code] server_url` 을 적기
        때문이다(다시 띄우지 않아도 다음 맥박에 실린다). 파일이 없거나 깨졌으면 데몬이 뜰 때 읽은 값."""
        try:
            return config.executor_conf() or self.conf
        except (OSError, ValueError):
            return self.conf

    def session_dirs(self, owned):
        """id8 → 그 세션을 띄운·되살린 계정 디렉터리(장부 `account`, #1163). 풀 밖 세션은 없다(홈). 계정 디렉터리를
        못 정하면 ValueError — 홈으로 떨어뜨리면 그 세션이 「안 보임」으로 세어져 끝난다(맥박은 장부만 보낸다)."""
        out = {}
        for id8 in owned:
            name = self.journal.account_of(id8)
            if name:
                out[id8] = pool.config_dir(name)
        return out

    def _collect(self):
        """맥박 모으기 — 장부의 미보고 결과(`BEAT_JOURNAL_BYTES` 안)와 장부가 아는 세션(`executor_beat.collect`),
        계정 줄(`account_rows`). 맥박 전체는 `executor_beat.BEAT_LIMIT` 아래다(장부 몫이 먼저, 계정 줄 몫을 뺀
        남은 자리를 세션 기록 증분이 쓴다). 계정 줄을 못 만들면 `accounts` 칸을 뺀다 — 빈 목록은 「계정 없음」이라
        콘솔이 그 실행기의 계정 줄을 지운다."""
        lines = _fit_journal(self.journal.unreported(), BEAT_JOURNAL_BYTES)
        owned = self.journal.owned()
        live = self.live_conf()
        try:
            accounts = self.account_rows()
        except Exception as e:                                  # noqa: BLE001
            _log(f"계정 줄을 못 만들었다 — accounts 칸 없이 보낸다: {type(e).__name__}: {e}")
            accounts = None
        try:
            got = dict(executor_beat.collect(owned, dict(self.offsets), lines, misses=dict(self.misses),
                                             held=dict(self.held), pids=dict(self.pids),
                                             attached=executor_beat.tmux_attached(),
                                             slot_rows=executor_beat.slots(self.conf.get("slots_cmd")),
                                             limit=executor_beat.BEAT_LIMIT - len(executor_beat.wire(accounts or [])),
                                             accounts=self.session_dirs(owned),
                                             worktree_rows=executor_beat.worktrees(live.get("repos")),
                                             code_url=_code_url(live)),
                       owned=owned)
        except Exception as e:                                  # noqa: BLE001
            # 세션 칸 모으기가 깨져도 맥박(꺼짐 판정·장부 정산)은 계속 간다. `sessions` 칸이 없으면 콘솔은 세션 행과
            # 토큰을 건드리지 않는다
            _log(f"세션 칸을 못 모았다 — 장부만 보낸다: {type(e).__name__}: {e}")
            got = {"beat": {"proto": PROTO, "version": VERSION, "journal": lines},
                   "offsets": dict(self.offsets), "drop": [], "misses": dict(self.misses),
                   "held": dict(self.held), "pids": dict(self.pids), "owned": owned}
        if accounts is None:
            got["beat"].pop("accounts", None)
        else:
            got["beat"]["accounts"] = accounts
        return got

    def beat_body(self):
        return self._collect()["beat"]

    def beat_once(self):
        got = self._collect()
        body = got["beat"]
        try:
            reply = self.client.beat(body)
        except Revoked as e:
            self._revoked(e)
            return False
        except (NetError, HttpError) as e:
            _log(f"맥박 실패: {e}")
            return False
        self._take_pool(reply if isinstance(reply, dict) else {})
        cancel = set(reply.get("cancel") or ())
        for line in body["journal"]:
            if line["work"] in cancel:
                _log(f"#{line['work']} 은 콘솔에서 취소됐다 — 장부에서 지운다")
                self.journal.drop(line["work"])
            else:
                self.journal.mark_reported(line["work"])
        if "sessions" in body:
            self.live = sum(1 for s in body["sessions"] if s.get("live") is not False)
        self._forget(got)
        _write_last_beat(self.last_beat)
        return True

    def _forget(self, got):
        """맥박이 닿았다 — offset 을 옮기고, 끝난 세션(`drop`)은 장부에 「끝남」을 적고 토큰 파일을 지운다(정본 5.3).
        「끝남」은 모을 때 본 일 번호에 적는다(그 사이 같은 id8 을 되살린 새 일은 건드리지 않는다). 끝남 셈
        (`misses`·`held`·`pids`)도 여기서만 옮긴다 — 콘솔에 안 닿은 맥박의 관측으로 세션을 끝내지 않는다."""
        offsets, misses, held, pids = dict(got["offsets"]), dict(got["misses"]), dict(got["held"]), dict(got["pids"])
        if got["drop"]:
            owned = got["owned"]
            sids = {s["id8"]: s["sid"] for s in got["beat"]["sessions"]}
            for id8 in got["drop"]:
                offsets.pop(sids.get(id8), None)
                misses.pop(id8, None)
                held.pop(id8, None)
                pids.pop(id8, None)
                if id8 in owned:
                    self.journal.mark_ended(owned[id8]["work"])
                _remove_token(id8)
                _log(f"세션 {id8} 이 끝났다 — 맥박에서 빼고 토큰 파일을 지운다")
        self.offsets = offsets
        self.misses = misses
        self.held = held
        self.pids = pids

    def beat_loop(self):
        """맥박 고리. 닿으면 `beat_sec` 뒤, 실패하면(예상 밖 예외 포함) 끌어오기와 같은 2→4→…→60초 뒤 다시."""
        back = Backoff()
        while not self._stop.is_set():
            try:
                ok = self.beat_once()
            except Exception as e:                              # noqa: BLE001
                _log(f"맥박 중 예상 밖 예외: {type(e).__name__}: {e}")
                ok = False
            if ok:
                back.reset()
                delay = self.beat_sec
            else:
                delay = back.next()
            if self.wait(delay):
                return

    def usage_loop(self):
        """사용량 고리 — `pool.READ_EVERY_SEC` 마다 계정을 하나씩 차례로 읽는다(`pool.refresh`, 계정 수가 적고 끝점은
        계정 단위 제한이 있다). 한 계정의 예외는 남기고 다음 계정으로 간다 — 고리가 끝나면 값이 묵어 모든 계정이
        `stale` 로 빠진다. 풀이 꺼져 있으면(계정 없음) 그 바퀴는 아무것도 안 읽는다."""
        while not self._stop.is_set():
            try:
                for name in (pool.names() if pool.enabled(self.conf) else ()):
                    if self._stop.is_set():
                        return
                    try:
                        pool.refresh(name)
                    except Exception as e:                      # noqa: BLE001
                        _log(f"{name} 사용량을 못 읽었다: {type(e).__name__}: {e}")
            except Exception as e:                              # noqa: BLE001
                _log(f"사용량 고리 중 예상 밖 예외: {type(e).__name__}: {e}")
            if self.wait(pool.READ_EVERY_SEC):
                return

    def loops(self):
        """`serve` 가 띄우는 고리 — 맥박·끌어오기, 그리고 공용 실행기(hello 답의 `unattended`)면 사용량. 팀원
        실행기는 사용량 고리를 띄우지 않는다(네트워크를 타는 스레드를 더하지 않는다)."""
        out = [self.beat_loop, self.poll_loop]
        if self.conf.get("unattended"):
            out.append(self.usage_loop)
        return out

    def _take_lock(self):
        """장부 옆 잠금 파일에 배타 `flock` — 잡았으면 fd, 다른 데몬이 잡고 있으면 None."""
        path = lock_path(self.journal.path)
        _private_dir(os.path.dirname(path))
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        return fd

    def serve(self):
        """데몬 고리. 종료 코드 — 0 멈춤 신호(SIGTERM), 3 토큰 폐기, 1 콘솔이 hello 를 거절, 4 데몬이 이미 돈다.

        잠금을 잡지 못하면 시작 정리(`prepare`)도 하지 않는다 — 둘째 데몬이 첫째의 살아 있는 발사 표식을 지우고, 첫째가
        지금 돌리는 일을 `uncertain` 으로 보고하고, 두 프로세스가 장부를 각자의 판으로 다시 써 서로의 줄을 지우는 길이다."""
        lock = self._take_lock()
        if lock is None:
            _log(f"실행기 데몬이 이미 돈다 — 멈춘다(잠금 {lock_path(self.journal.path)}). "
                 "유닛이 도는 중이면 손으로 띄우지 말 것")
            return EXIT_LOCKED
        old = None
        if threading.current_thread() is threading.main_thread():
            old = signal.signal(signal.SIGTERM, lambda *_: self.stop())
        try:
            self.prepare()
            if not self.hello():
                return self.exit_code or 0
            threads = [threading.Thread(target=fn, daemon=True, name=f"executor-{fn.__name__}") for fn in self.loops()]
            for t in threads:
                t.start()
            self._stop.wait()
            deadline = time.monotonic() + STOP_JOIN_SEC
            for t in threads:
                t.join(max(0, deadline - time.monotonic()))
            if self.exit_code == 0:
                try:
                    self.client.bye()
                except (NetError, HttpError, Revoked) as e:
                    _log(f"bye 실패: {e}")
            return self.exit_code
        finally:
            if old is not None:
                signal.signal(signal.SIGTERM, old)
            os.close(lock)


def lock_path(journal_path):
    """데몬 하나 잠금 파일 — 장부와 같은 폴더."""
    return os.path.join(os.path.dirname(journal_path), "daemon.lock")


def _write_last_beat(path):
    """맥박이 200 을 받은 시각 — `bin/executor status` 가 읽는다(F16). 자리는 부르는 쪽이 한 번 잡아 넘긴다 —
    전역을 두 번 읽으면 그 사이 바뀐 값에 임시 파일과 대상이 갈린다(이슈 #1238)."""
    try:
        _private_dir(os.path.dirname(path))
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(_now() + "\n")
        os.replace(tmp, path)
    except OSError as e:
        _log(f"마지막 맥박 시각을 못 적었다: {e}")


def status_lines():
    """`bin/executor status` — 장부 미보고 수와 마지막 맥박 시각."""
    try:
        with open(LAST_BEAT, encoding="utf-8") as f:
            last = f.read().strip() or "없음"
    except OSError:
        last = "없음"
    return [f"미보고 {len(Journal(JOURNAL).unreported())}", f"마지막 맥박 {last}"]
