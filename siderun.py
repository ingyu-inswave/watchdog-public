"""한 가지 일을 일꾼 하나에 맡기고 보고를 받는다(이슈 #20731, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.5) — `bin/side-run`.

도는 세션이나 사람이 부른다. 일꾼은 부른 쪽과 다른 구동기의 것일 수 있다. API 일꾼은 구동기의 `work`(`driver` 머리말)가 돌리고, Claude
일꾼은 여기서 `claude -p` 로 돌린다.

    side-run <impl|review> <작업 폴더> <지시문 파일 | -> [--model M] [--driver claude|api] [--sec N] [--report FILE]

표준 출력은 JSON 한 줄 `{"rc", "driver", "model", "report", "branches", "note", "tried"}` 이고 사람이 읽을 말은 표준 오류로 간다. 종료 코드는 0 마쳤다,
1 잘못 끝났다(오류, 끊김, 빈 답), 2 쓰는 법이 틀렸다(JSON 이 없다), 3 거절해서 아무것도 안 띄웠다, 4 시한이 지났다.

- 구동기: `--driver`, `--model`(그 모델의 구동기), 설정 `driver.role.<역할>`, 관제소의 기본 구동기 차례다. 역할 설정은 「쓸 구동기」가 「둘 다」일
  때만 본다. 고른 구동기가 꺼졌거나 실리지 않았으면 거절한다 — 다른 것으로 넘기지 않는다.
- 실린 API 구동기가 거절하거나(3) 잘못 끝나면(1) Claude 로 한 번 더 한다. 둘 다 켰고 `--driver` 를 안 줬을 때만이다. 마친 일(0)은 다시 안
  한다 — 결과가 맞는지는 부른 쪽이 본다. 시한(`--sec`)은 일꾼마다 따로 센다.
- API 일꾼은 커밋된 것의 사본에서 일하고 새 브랜치를 남긴다. Claude 일꾼은 그 폴더에서 바로 일한다.
- 보고 파일은 `<상태 뿌리>/side-run/` 에 0600 으로 두고, 새로 쓸 때 `KEEP_DAYS` 지난 것을 지운다.
- 일꾼은 일꾼을 부르지 못한다(`MARK`).
- API 세션의 상자 안에서는 중계에 부탁하고 결과를 물으며 기다린다(`_box`). 늘 API 일꾼이고, 서버 탓에 졌을 때 다시 하는 것도 API 다. 일꾼은 그 클론의
  지금 커밋에서 시작하고 새 커밋은 `/run/wd/side/` 의 꾸러미로 온다. 가져오는 명령을 `note` 로 말한다. 맡는 쪽은 `plugins/apirun/ar_side.py` 다."""
import argparse
import contextlib
import http.client
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

import claude_run
import config
import defaults
import driver
import owner
import tracker
import wdhome

ROLES = ("impl", "review")
OK, BAD, USAGE, REFUSED, LATE = 0, 1, 2, 3, 4
SEC, MAX_SEC = 3600, 7200
KEEP_DAYS = 14
KILL_WAIT_S = 5
POLL_SEC, MUTE_SEC = 2, 60      # 상자 안에서 결과를 묻는 간격과, 이만큼 답을 못 들으면 그만두는 시간. 묻기를 그치면 일꾼도 끝난다
MARK = "WATCHDOG_SIDE_RUN"      # 일꾼의 환경에 선다
CLAUDE_DEFAULT = "sonnet"       # 설정 「subagent」 의 모델이 「채우지 않음」일 때
NO_WRITE = "Write,Edit,NotebookEdit"
SETTING = {"impl": "default", "review": "review"}       # 역할이 따르는 설정 `subagent.model_*`·`subagent.effort_*`
# 부른 세션의 환경에서 `CLAUDE` 로 시작하는 것 가운데 일꾼에게 넘기는 것 — 계정과 접속 방법이다. 나머지는 그 세션의 신분이다
ENV_KEEP = re.compile(r"CLAUDE_CONFIG_DIR|CLAUDE_CODE_(OAUTH_TOKEN|USE_\w+|SKIP_\w+_AUTH|SUBAGENT_MODEL)")
WD_KEEP = ("WATCHDOG_HOME", "WATCHDOG_TREE")
POPEN = None                    # 시험이 넣는 대역. 비었으면 `subprocess.Popen` 이고, 시험 안에서는 던진다

HEAD = {
    "impl": "너는 다른 세션이 맡긴 일 하나를 하는 일꾼이다. 물어볼 사람이 없으니 아래 일만 끝까지 하고 멈춘다. "
            "마지막 답이 그대로 보고서가 된다. 무엇을 했고 무엇을 확인했고 무엇이 남았는지 적는다.",
    "review": "너는 다른 세션이 맡긴 검토 하나를 하는 일꾼이다. 물어볼 사람이 없다. 읽고 보고만 한다. 파일도 저장소도 고치지 않는다. "
              "마지막 답이 그대로 보고서가 된다.",
}


class Usage(Exception):
    """쓰는 법이 틀렸다. 글이 곧 까닭이다."""


# ------------------------------------------------- 고르기

def _choose(conn, role, model, want):
    """구동기 이름. 고른 것이 꺼졌거나 실리지 않았으면 `driver.Refused`·`driver.DriverError`."""
    if want:
        if want not in driver.enabled(conn):
            raise driver.Refused(f"설정 「쓸 구동기」 가 「{driver.LABELS[want]}」 를 켜지 않았다")
        return driver.get(want).NAME
    if not driver.by_model(conn):
        return driver.pick(conn, model or "-")
    if model:
        return driver.CLAUDE if model in claude_run.SHORT_MODELS else driver.pick(conn, model)
    name = defaults.get(conn, f"driver.role.{role}")
    return driver.get(name).NAME if name else driver.pick(conn, "-")


def _takes(name, model):
    if name == driver.CLAUDE:
        return model in claude_run.SHORT_MODELS
    try:
        m = driver.get(name).models()
    except Exception as e:  # noqa: BLE001 — 구동기가 던지는 것은 정해 둘 수 없다
        raise driver.Refused(f"구동기 「{driver.LABELS[name]}」: 모델 목록을 못 물었다 — {e}") from e
    return model in m.names or model in m.refused


def role_values(conn, role):
    """설정 「subagent」 에서 그 역할의 (모델, effort). 채우지 않음은 빈 글이다."""
    got = (defaults.get(conn, f"subagent.{k}_{SETTING[role]}") for k in ("model", "effort"))
    return tuple("" if v in (defaults.INHERIT, "-") else v for v in got)


def _perm_args(conn, caller):
    """Claude 일꾼의 권한 인자 — 부른 세션을 띄운 값이고, 그 세션을 모르거나 사람이 불렀으면 설정 「세션 발사 기본값」이다."""
    row = conn.execute("SELECT skip_perms, perm_mode FROM issue_session WHERE claude_sid=? OR (bg_id<>'' AND bg_id=?)"
                       " ORDER BY id DESC LIMIT 1", (caller, caller[:8])).fetchone() if caller else None
    skip, mode = tuple(row) if row else (defaults.get(conn, "launch.skip_perms"), defaults.get(conn, "launch.perm_mode"))
    if mode in claude_run.PERM_MODES:
        return ["--permission-mode", mode]
    return ["--dangerously-skip-permissions"] if skip in (1, True, "1") else []


# ------------------------------------------------- 돌리기

def run(role, prompt, *, cwd, model="", want="", sec=SEC, caller=""):
    """일 하나를 끝까지 돌린다 → `(driver.Worked, 구동기, 모델, 진 것들)`. 모르는 모델이면 `Usage`."""
    conn = tracker.connect()
    try:
        try:
            name = _choose(conn, role, model, want)
            known = not model or model in claude_run.SHORT_MODELS or driver.model_ok(model)
            fits = not model or _takes(name, model)
        except (driver.Refused, driver.DriverError) as e:
            return driver.Worked(REFUSED, note=str(e)), want, model, []
        if not known:
            raise Usage(f"모르는 모델이다: {model}")
        if not fits and not want:
            return driver.Worked(REFUSED, note=f"구동기 「{driver.LABELS[name]}」 만 켠 관제소라 모델 「{model}」 을 못 쓴다"), name, model, []
        set_model, effort = role_values(conn, role)
        perms, both = _perm_args(conn, caller), driver.by_model(conn)
    finally:
        conn.close()
    notes = [] if fits else [f"「{model}」 은 구동기 「{driver.LABELS[name]}」 의 모델이 아니라 기본 모델로 했다"]
    tried = []
    if name != driver.CLAUDE:
        used = model
        try:
            own = None if model else getattr(driver.get(name), "worker_model", None)
            asked, why_not = own() if own else (model if fits else None, "")
            if why_not:
                notes.append(f"{why_not}. 기본 모델로 했다")
            used, effort_api = driver.fit(name, asked or None, effort or None)
        except (driver.Refused, driver.DriverError) as e:
            got = driver.Worked(REFUSED, note=str(e))
        else:
            if _dirty(cwd):
                notes.append("커밋 안 된 변경은 API 일꾼에게 안 보인다")
                _tell(notes[-1])
            got = driver.work(name, role, prompt, cwd=cwd, model=used, effort=effort_api, sec=sec, caller=caller)
        if got.rc not in (BAD, REFUSED) or want or not both:
            return _noted(got, notes), name, used, tried
        tried.append({"driver": name, "why": got.note})
        notes = [f"진 API 일꾼이 남긴 브랜치: {', '.join(got.branches)}"] if got.branches else []
        _tell(f"API 일꾼이 졌다 — {got.note}. Claude 로 한 번 더 한다")
        fits = False
    used = model if model and fits else set_model if set_model in claude_run.SHORT_MODELS else CLAUDE_DEFAULT
    return _noted(_claude(role, prompt, cwd, used, effort, sec, perms), notes), driver.CLAUDE, used, tried


def _noted(got, notes):
    return got._replace(note=". ".join(x for x in (got.note, *notes) if x))


def _git(cwd, *args):
    """git 의 출력. 저장소가 아니거나 못 돌리면 빈 글이다."""
    try:
        p = subprocess.run(["git", "--no-optional-locks", "-C", cwd, *args], capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def _dirty(cwd):
    return bool(_git(cwd, "status", "--porcelain"))


def _claude(role, prompt, cwd, model, effort, sec, perms):
    """`claude -p` 일꾼 → `driver.Worked`. 지시문은 표준 입력으로 준다. 세션 기록을 남기지 않아 목록에 안 서고 이어 띄울 수 없다."""
    argv = [os.path.expanduser(config.CLAUDE_BIN), "-p", "--model", model, *claude_run.effort_args(effort), "--output-format", "json",
            "--no-session-persistence", *perms, *(["--disallowedTools", NO_WRITE] if role == "review" else [])]
    head = _git(cwd, "rev-parse", "HEAD")
    try:
        rc, out, err = _spawn(argv, f"{HEAD[role]}\n\n{prompt}", cwd, sec)
    except OSError as e:
        return driver.Worked(REFUSED, note=f"Claude 를 못 띄웠다 — {e.strerror or e}")
    now = _git(cwd, "rev-parse", "HEAD")
    branch = _git(cwd, "symbolic-ref", "--short", "-q", "HEAD") if now != head else ""
    branches = [branch] if branch else []
    if rc is None:
        return driver.Worked(LATE, "", branches, f"Claude 일꾼이 {sec}초 안에 못 끝냈다")
    text, why = _read(rc, out, err)
    return driver.Worked(BAD if why else OK, text, branches, why)


def _read(rc, out, err):
    """`--output-format json` 의 출력 → (답, 진 까닭)."""
    try:
        got = json.loads(out)
    except ValueError:
        got = None
    tail = (err.strip().splitlines() or [""])[-1][:200]
    if not isinstance(got, dict):
        return "", f"Claude 의 답을 못 읽었다(종료 코드 {rc})" + (f" — {tail}" if tail else "")
    text = got.get("result") if isinstance(got.get("result"), str) else ""
    if rc or got.get("is_error"):
        return "", f"Claude 일꾼이 잘못 끝났다(종료 코드 {rc}) — {' '.join(text.split())[:200] or got.get('subtype') or tail or '까닭을 모른다'}"
    return (text, "") if text.strip() else ("", "Claude 일꾼의 답이 빈 글이다")


def child_env(env=None):
    """일꾼의 환경 — 부른 세션의 신분(`CLAUDE_CODE_SESSION_ID`, 잡 폴더, 끊을 선)과 관제소의 토큰을 뺀다."""
    env = os.environ if env is None else env
    drop = {"AI_AGENT", "ESQ_CTX_BUDGET"}
    mine = driver.CLAUDE.upper()    # 글자로 적지 않는다 — 상자 시험(`test_ar_box`)이 코드 사본에서 그 꼴을 새어 나간 자격으로 센다
    out = {k: v for k, v in env.items() if k not in drop and (
        k in WD_KEEP if k.startswith("WATCHDOG_") else ENV_KEEP.fullmatch(k) if k.startswith(mine) else True)}
    return {**out, MARK: "1"}


def _tie():
    """이 프로세스가 `SIGKILL` 로 죽어도 일꾼이 함께 죽게 하는 `preexec_fn`(PR_SET_PDEATHSIG). 없는 기계면 None."""
    try:
        import ctypes
        prctl = ctypes.CDLL(None).prctl         # 갈라진 뒤에 싣지 않게 미리
    except (ImportError, OSError, AttributeError):
        return None
    return lambda: prctl(1, int(signal.SIGKILL), 0, 0, 0)


def _spawn(argv, text, cwd, sec):
    """제 프로세스 그룹에서 돌린다 → (종료 코드, 출력, 오류). 시한이 지나면 종료 코드가 None 이다. 어떻게 끝나든 그룹에 남은 것까지 끝낸다.
    주고받는 글은 파일로 둔다 — 관이면 일꾼이 남긴 자식이 쥐고 있는 동안 끝난 줄을 모른다. 시험 안에서는 진짜 것을 띄우지 않는다."""
    if POPEN is None and wdhome.in_pytest():
        raise RuntimeError("시험이 진짜 claude 를 부르려 했다 — siderun.POPEN 을 갈아 끼운다")
    with tempfile.TemporaryFile() as fin, tempfile.TemporaryFile() as fout, tempfile.TemporaryFile() as ferr:
        fin.write(text.encode())
        fin.seek(0)
        p = (POPEN or subprocess.Popen)(argv, stdin=fin, stdout=fout, stderr=ferr, cwd=cwd, env=child_env(), start_new_session=True, preexec_fn=_tie())
        try:
            rc = p.wait(sec)
        except subprocess.TimeoutExpired:
            rc = None
        finally:
            _end(p)
        for f in (fout, ferr):
            f.seek(0)
        return rc, fout.read().decode("utf-8", "replace"), ferr.read().decode("utf-8", "replace")


def _end(p):
    """그 프로세스 그룹을 끝낸다. `KILL_WAIT_S` 안에 안 끝나면 강제로 끝낸다."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(p.pid, sig)
        end = time.monotonic() + KILL_WAIT_S
        while time.monotonic() < end:
            p.poll()
            try:
                os.killpg(p.pid, 0)
            except (ProcessLookupError, PermissionError):
                return
            time.sleep(0.05)


# ------------------------------------------------- API 세션의 상자 안

def _relay(path, asked=None):
    """중계에 한 번 묻는다 → (HTTP 코드, 답). 거절은 까닭의 글이고, 닿지 못했으면 코드가 0 이다."""
    data = None if asked is None else json.dumps(asked).encode()
    try:
        with config.cli_request("side-run", path, data=data, method="GET" if asked is None else "POST", timeout=60,
                                headers={} if asked is None else {"Content-Type": "application/json"}) as r:
            return r.status, json.loads(r.read())
    except OSError as e:            # `HTTPError` 도 `OSError` 다
        if getattr(e, "code", 0):
            return e.code, e.read().decode("utf-8", "replace").strip()
        return 0, f"관제소의 중계에 닿지 못했다 — {getattr(e, 'reason', None) or e}"
    except (http.client.HTTPException, ValueError) as e:
        return 0, f"관제소의 중계에 닿지 못했다 — {type(e).__name__}"


def _box(role, prompt, *, cwd, model="", want="", sec=SEC, caller=""):
    """상자 안의 `run`. 같은 꼴로 답한다. `caller` 는 중계가 안다."""
    def no(why):
        return driver.Worked(REFUSED, note=why), want or driver.API, model, []
    mine = os.environ.get("WATCHDOG_CLONE", "")
    if want == driver.CLAUDE:
        return no("API 세션은 API 일꾼만 시킨다")
    if not mine:
        return no("저장소 없이 띄운 세션이라 일꾼에게 줄 저장소가 없다")
    if os.path.realpath(_git(cwd, "rev-parse", "--show-toplevel") or "/") != os.path.realpath(mine):
        raise Usage(f"작업 폴더는 이 세션의 클론({mine}) 안이어야 한다")
    notes = ["커밋 안 된 변경은 일꾼에게 안 보인다"] if _dirty(cwd) else []
    code, got = _relay("/side-run", {"role": role, "prompt": prompt, "sec": sec, **({"model": model} if model else {})})
    if code == 400:
        raise Usage(got)
    if code != 200:
        return no(got)
    jid, heard = got["id"], time.monotonic()
    while True:
        code, got = _relay(f"/side-run/{jid}")
        if code == 200:
            heard = time.monotonic()
            if got["state"] == "done":
                break
        elif code == 404 or time.monotonic() - heard > MUTE_SEC:
            return driver.Worked(BAD, note=f"일꾼의 결과를 못 들었다 — {got}"), driver.API, model, []
        time.sleep(POLL_SEC)
    if got["bundle"]:
        names = ", ".join("side/" + b.removeprefix("api/") for b in got["branches"])
        notes.append(f"새 커밋은 `git fetch {got['bundle']} 'refs/heads/api/*:refs/remotes/side/*'` 로 가져온다. 그러면 {names} 에 선다")
    return _noted(driver.Worked(got["rc"], got["text"], got["branches"], got["note"]), notes), got["driver"], got["model"], got["tried"]


# ------------------------------------------------- 보고 파일

def _write(path, text):
    """0600 으로 새로 써서 바꿔 끼운다."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".side-run-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:      # 모델의 글에는 짝 없는 대리 문자가 섞일 수 있다
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return path


def save(text, at=""):
    """보고를 쓴다 → 그 경로. `at` 이 없거나 거기 못 쓰면 상태 뿌리 아래다."""
    if at:
        try:
            return _write(at, text)
        except OSError as e:
            _tell(f"보고를 {at} 에 못 썼다({e.strerror or e}). 상태 뿌리 아래에 쓴다")
    d = wdhome.path("side-run")
    os.makedirs(d, mode=0o700, exist_ok=True)
    old = time.time() - KEEP_DAYS * 86400
    for e in os.scandir(d):
        with contextlib.suppress(OSError):
            if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < old:
                os.unlink(e.path)
    return _write(os.path.join(d, f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}.md"), text)


# ------------------------------------------------- 명령

def _tell(text):
    print(f"side-run: {text}", file=sys.stderr, flush=True)


def _parser():
    ap = argparse.ArgumentParser(
        prog="side-run", allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter,
        usage="side-run <impl|review> <작업 폴더> <지시문 파일 | -> [--model M] [--driver claude|api] [--sec N] [--report FILE]",
        description="경계가 분명한 일 하나를 일꾼에게 맡기고 끝날 때까지 기다린다. impl 은 고치고 review 는 읽고 보고만 한다.",
        epilog="표준 출력은 JSON 한 줄이다. report 가 보고 파일, branches 가 새 커밋이 든 브랜치, tried 가 먼저 져서 Claude 로 다시 한 일꾼이다.\n"
               "종료 코드: 0 마쳤다, 1 잘못 끝났다, 2 쓰는 법이 틀렸다, 3 거절해서 안 띄웠다, 4 시한이 지났다.\n"
               "마쳤다는 것은 답을 냈다는 뜻이다. 결과가 맞는지는 부른 쪽이 확인한다.")
    ap.add_argument("role", choices=ROLES, help="impl 구현, review 검토")
    ap.add_argument("cwd", help="작업 폴더. API 일꾼은 커밋된 것만 본다")
    ap.add_argument("prompt", help="지시문 파일. - 면 표준 입력")
    ap.add_argument("--model", default="", help="모델. 그 모델의 구동기로 돈다")
    ap.add_argument("--driver", default="", choices=("", *driver.NAMES), metavar="claude|api", help="구동기를 못 박는다. 져도 다른 구동기로 다시 안 한다")
    ap.add_argument("--sec", type=int, default=SEC, help=f"일꾼 하나의 시한(초). 기본 {SEC}, 최대 {MAX_SEC}")
    ap.add_argument("--report", default="", help="보고를 쓸 파일. 안 주면 관제소의 상태 폴더 아래다")
    return ap


def _prompt(at):
    try:
        if at == "-":
            text = sys.stdin.read()
        else:
            with open(at, encoding="utf-8") as f:
                text = f.read()
    except (OSError, ValueError) as e:
        raise Usage(f"지시문을 못 읽었다: {getattr(e, 'strerror', None) or e}") from e
    if not text.strip():
        raise Usage("지시문이 비었다")
    return text


def _in_box():
    return os.environ.get("WATCHDOG_DRIVER") == driver.API


def _closed():
    """지금 이 자리에서 일꾼을 못 부르는 까닭, 부를 수 있으면 빈 글. 상자 안이면 중계가 정한다."""
    if os.environ.get(MARK):
        return "일꾼은 다른 일꾼을 부르지 못한다"
    return "관제소 PC 에서만 부른다" if not _in_box() and owner.worker() else ""


def main(argv):
    """→ 종료 코드."""
    try:
        a = _parser().parse_args(argv)
    except SystemExit as e:
        return e.code or OK
    got, name, model, tried = driver.Worked(REFUSED, note=_closed()), a.driver, a.model, []
    if not got.note:
        try:
            cwd, at = os.path.abspath(a.cwd), a.report and os.path.abspath(a.report)
            if not os.path.isdir(cwd):
                raise Usage(f"작업 폴더가 없다: {a.cwd}")
            if at and (os.path.isdir(at) or not os.access(os.path.dirname(at), os.W_OK | os.X_OK)):
                raise Usage(f"보고를 쓸 수 없는 자리다: {a.report}")
            if not 1 <= a.sec <= MAX_SEC:
                raise Usage(f"--sec 는 1 부터 {MAX_SEC} 까지다")
            got, name, model, tried = (_box if _in_box() else run)(a.role, _prompt(a.prompt), cwd=cwd, model=a.model, want=a.driver, sec=a.sec,
                                                                   caller=os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip())
        except Usage as e:
            _tell(str(e))
            return USAGE
    report = "" if got.rc == REFUSED else save(got.report, at)
    if got.note:
        _tell(got.note)
    print(json.dumps({"rc": got.rc, "driver": name, "model": model or "", "report": report,
                      "branches": [] if a.role == "review" else list(got.branches), "note": got.note, "tried": tried}, ensure_ascii=False))
    return got.rc


def cli(argv):
    """`bin/side-run` 의 몸통. 끊는 신호를 받으면 일꾼을 끝내고 나간다."""
    signals = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

    def cut(sig, _frame):
        for s in signals:
            signal.signal(s, signal.SIG_IGN)        # 치우는 사이에 또 온 신호가 치우기를 끊지 않게
        raise SystemExit(128 + sig)
    for s in signals:
        signal.signal(s, cut)
    sys.exit(main(argv))


# ------------------------------------------------- 세션에게 하는 말

def guide(conn, iid, model):
    """발사문에 붙일 절 — 구동기를 둘 다 켜고 API 구동기가 실린 관제소에서 `model` 로 뜨는 세션이 Claude 일 때만, 아니면 빈 글이다."""
    if not driver.by_model(conn) or driver.missing(driver.API) or not driver.launches_claude(conn, iid, model):
        return ""
    return ("\n## API 모델 일꾼\n"
            "- 경계가 분명한 일 하나(작은 구현 한 덩이, 검토 한 번)는 API 모델에 맡길 수 있다. 지시문을 파일로 쓰고 "
            "`{wd_bin}/side-run <impl|review> <작업 폴더> <지시문 파일> --model <API 모델>` 을 배경으로 부른다. 모델을 안 적으면 설정이 정한 "
            "구동기로 돈다.\n"
            "- API 일꾼은 커밋된 것만 보고, 결과를 새 브랜치에 남긴다. 끝나면 JSON 한 줄로 보고 파일과 브랜치를 준다. 결과는 직접 확인하고 합친다. "
            "나머지는 `--help` 에 있다.\n")
