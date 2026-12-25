"""구동기 `api`(이슈 #20637) — 계약은 `driver` 머리말이다. 세션마다 감독(`ar_super`)을 하나 띄우고, 그 뒤로는 세션 파일(`ar_state`)을
읽거나 감독의 제어 소켓에 시킬 뿐이다. 이 객체는 상태를 들지 않는다 — 부름마다 다른 스레드이고 다른 프로세스(배치, CLI)도 같은 세션을 다룬다.
"""
import contextlib
import errno
import json
import os
import signal
import subprocess
import sys
import time

import ar_box
import ar_conf
import ar_state
import claude_run
import driver

SUPER = os.path.join(ar_conf.HERE, "ar_super.py")       # 시험은 가짜 OpenCode 를 쓰는 감독으로 갈아 끼운다
SEND_SEC, ANSWER_SEC, CUT_SEC, STOP_SEC = 15, 20, 24, 22        # 핵심의 시한(30초)보다 짧다
KILL_SEC = 3
# 이어달리기(`heir`) 하나의 시한. 부른 상자는 120초를 기다린다(`ar_routes` 의 `relay`). 그 안에 옛 상자의 브랜치를 가져오고(FETCH), 클론하고,
# 띄운다. 띄우는 데 적어도 BOOT_LEAST 를 남긴다. 셋이 이 안에 안 되면 못 띄운 것이다
HEIR_SEC, HEIR_FETCH_SEC, HEIR_BOOT_LEAST = 100, 45, 15


def scope(sid):
    """감독을 부른 유닛(콘솔, 머지 워커)에서 떼어 내는 앞머리. 안 떼면 콘솔을 다시 띄울 때 함께 죽는다. 사용자 systemd 가 없으면 빈 목록이다
    (감독이 스스로 `setsid` 한다). 그때는 메모리와 프로세스 수의 상한도 없다."""
    return ar_box.scope(sid)


def why_not():
    """이 머신에서 세션을 못 띄우는 까닭, 없으면 빈 글."""
    if why := ar_box.why_not():
        return why
    try:
        ar_conf.opencode_bin()
    except ar_conf.ConfError as e:
        return str(e)
    return ""


def _spawn(sid, prompt, resume, sec=None):
    """감독을 띄우고 첫 글이 들어갈 때까지 기다린다 → (됐나, 까닭). `sec` 를 주면 상자가 준비되기를 그만큼만 기다린다."""
    try:
        p = subprocess.Popen([*scope(sid), sys.executable, SUPER, sid], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, cwd="/", start_new_session=True)
        # 표준에러는 떨어져 나가기 전의 것뿐이다. 감독은 떨어져 나오며 로그로 돌린다
        out, err = p.communicate(json.dumps({"prompt": prompt, "resume": resume, **({"boot_sec": sec} if sec else {})}, ensure_ascii=False).encode())
    except OSError as e:
        return False, f"감독을 못 띄웠다 — {e}"
    try:
        got = json.loads(out)
        return got["ok"], got["out"]
    except (ValueError, KeyError, TypeError):
        tail = " ".join(err.decode("utf-8", "replace").split())[-200:]
        return False, f"감독이 말없이 끝났다(rc {p.returncode}) — {tail or '로그는 ' + ar_state.path(sid, '.log')}"


def _kill(s):
    """감독을 죽이고 사라질 때까지 기다린다. 상자는 함께 죽는다."""
    with contextlib.suppress(ProcessLookupError):
        if ar_state.alive(s):
            os.kill(s["pid"], signal.SIGKILL)
    return _gone(s, KILL_SEC)


def _gone(s, sec):
    end = time.monotonic() + sec
    while ar_state.alive(s):
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


def _close_asks(rids):
    if not rids:
        return
    import permask
    import tracker
    conn = tracker.connect()
    try:
        for rid in rids:
            permask.close_terminal(conn, rid, "gone")
    finally:
        conn.close()


def _ask(sid, op, sec, **cells):
    try:
        got = ar_state.ask(sid, op, sec, **cells)
        return bool(got["ok"]), str(got["out"])
    except (ar_state.Unreachable, KeyError, TypeError) as e:
        raise driver.DriverError(f"세션 {sid[:8]}: {e}") from None


def _mine(x):
    """x 가 가리키는 내 산 세션 → (sid, 세션). 아니면 `DriverError`."""
    sid = ar_state.sid_of(x)
    if not sid:
        raise driver.DriverError(f"모르는 세션이다: {x}")
    s = ar_state.read(sid)
    if s is None or not ar_state.alive(s):
        raise driver.DriverError(f"세션 {sid[:8]} 은 끝났다")
    return sid, s


class ApiDriver:
    NAME = driver.API
    FEATURES = frozenset()

    # ------------------------------------------------ 띄우고 잇고 끝내기

    def start(self, prompt, seq, *, cwd="~", model=None, once=False, display="", effort=None, skip_perms=False,
              perm_mode=None, heir=None):
        label = display or claude_run.session_name(seq, prompt)
        sid = driver.new_sid()
        try:
            if heir:
                sid, ok, out = self._start_heir(sid, label, prompt, *heir)
            else:
                ok, out = self._start(sid, label, prompt, cwd=cwd, model=model, once=once, effort=effort, skip_perms=skip_perms,
                                      perm_mode=perm_mode)
        except driver.DriverError as e:
            ok, out = False, str(e)
        except Exception as e:  # noqa: BLE001 — 실패는 rc 와 글로 말한다
            ok, out = False, f"{type(e).__name__}: {e}"
        if not ok:
            print(f"[apirun] 세션을 못 띄웠다({label}) — {out}", file=sys.stderr, flush=True)
            return driver.Started(label, 1, f"API 세션을 못 띄웠다 — {out}", "")
        return driver.Started(label, 0, out, "" if once else sid[:8])

    def _start_heir(self, sid, label, prompt, old, branch, head, handoff):
        """옛 세션 `old` 를 잇는 세션 → (sid, 됐나, 까닭). 브랜치와 커밋은 상자가 말한 것이라, 옛 감독에게 가져오게 한 뒤 원래 저장소에
        선 것과 견준다. 모델, effort, 권한, 폴더는 옛 세션 파일의 것이다."""
        end = time.monotonic() + HEIR_SEC
        old, s = _mine(old)
        for x in ar_state.sids():
            with contextlib.suppress(ValueError, OSError):
                got = ar_state.read(x)
                if not got or (got.get("heir_of") or [""])[0] != old:      # 커밋은 안 본다. 옛 세션이 더 커밋하고 다시 불러도 하나다
                    continue
                if got["phase"] == "up" and ar_state.alive(got):
                    return x, True, "이미 이어받은 세션이 떠 있다"
                if got["phase"] == "boot" and not ar_state.abandoned(got):
                    return x, False, "이어받는 세션이 뜨는 중이다. 잠시 뒤 다시 부른다"
        ok, why = _ask(old, "fetch", HEIR_FETCH_SEC, branch=branch)
        if not ok:
            return sid, False, f"옛 세션의 브랜치를 못 가져왔다 — {why}"
        box = ar_box.load(old)
        if why := ar_box.not_brought(box, branch, head):
            return sid, False, why
        ok, why = self._start(sid, label, prompt, cwd=s["cwd"], model=s["model"], once=False, effort=s["effort"], skip_perms=s["skip_perms"],
                              perm_mode=s["perm_mode"], heir_of=(old, branch, head), end=end,
                              heir=ar_box.Heir(box.repo, branch, head, handoff, end - HEIR_BOOT_LEAST))
        return sid, ok, why

    def _start(self, sid, label, prompt, *, cwd, model, heir_of=(), end=0.0, heir=None, **opts):
        if why := why_not():
            return False, why
        model = model or self.models().default
        if not model:
            off = [f"{p.name}: {p.why_off}" for p in ar_conf.places()]
            return False, "쓸 수 있는 곳이 없다 — " + (" / ".join(off) or "[plugins.apirun.places.<이름>] 을 적는다")
        ar_conf.resolve(model)
        now = ar_state.now_ms()
        if not ar_state.create({
                "sid": sid, "name": label, "cwd": os.path.realpath(os.path.expanduser(cwd or "~")), "model": model, **opts, "phase": "boot",
                "pid": 0, "proc_start": "", "by": [os.getpid(), ar_state.proc_start(os.getpid())], "end": "done", "status": "busy", "status_at": now, "started_at": now, "asks": {}, "oc": "",
                "notes": [], "branches": [], "fetch_why": "", "stuck": {}, "kept": "", "note": "",
                "heir_of": list(heir_of), "asked_back": "", "ctx_pct": 0, "ctx_told": False}):
            return False, "세션 id 가 겹쳤다. 다시 띄운다"
        ok = False
        try:
            box = ar_box.prepare(sid, cwd, *([heir] if heir else []))
            with ar_state.edit(sid) as s:
                s["note"] = box.note
            ok, out = _spawn(sid, prompt, False, *([max(1, end - time.monotonic())] if heir else []))
            return ok, (out if not ok else box.note or "띄웠다")
        finally:
            if not ok:
                self._forget(sid)

    @staticmethod
    def _forget(sid):
        """못 띄운 세션의 흔적을 지운다. 감독이 아직 살아 있으면(답을 못 받았다) 죽인 뒤다."""
        s = ar_state.read(sid)
        if s and ar_state.alive(s):
            _kill(s)
        ar_box.discard(sid)
        ar_state.drop(sid)

    def resume(self, sid, prompt, cwd):
        """`cwd` 는 안 본다 — 상자는 처음 띄운 폴더의 클론이고, 이어 띄운다고 바뀌지 않는다."""
        if not ar_state.sid_of(sid):
            return driver.Resumed(False, f"모르는 세션이다: {sid}", "", "")
        if not ar_box.exists(sid):
            return driver.Resumed(False, "상자를 치운 세션이라 이어 띄울 수 없다. 새 세션으로 띄운다", "", "")
        out = ""
        for _ in range(3):              # 다른 쪽이 함께 이어 띄우는 중이면 그쪽 세션에 넣는다
            s = ar_state.read(sid)
            if ar_state.alive(s):
                try:
                    self.send(ar_state.sock_path(sid), prompt)
                    return driver.Resumed(True, "살아 있는 세션에 글을 넣었다", sid[:8], "")
                except driver.Unsure as e:          # 다시 넣으면 두 번 들어갈 수 있다
                    raise driver.Unsure(f"글이 들어갔는지 모른다. 세션의 대화를 보고 없을 때만 다시 보낸다 — {e}") from None
                except driver.DriverError as e:
                    out = str(e)        # 끝나는 중이거나 아직 뜨는 중이다
                    end = time.monotonic() + 20
                    while ar_state.alive(s) and not os.path.exists(ar_state.sock_path(sid)) and time.monotonic() < end:
                        time.sleep(0.05)
                continue
            if why := why_not():
                return driver.Resumed(False, why, "", "")
            ok, out = _spawn(sid, prompt, True)
            if ok:
                return driver.Resumed(True, "이어 띄웠다", sid[:8], "")
            if out != ar_state.TAKEN:
                break
        return driver.Resumed(False, f"API 세션을 못 이었다 — {out}", "", "")

    def stop(self, id8):
        sid = ar_state.sid_of(id8)
        if not sid:
            return False, f"모르는 세션이다: {id8}"
        s = ar_state.read(sid)
        if ar_state.alive(s):
            with contextlib.suppress(driver.DriverError):
                _ask(sid, "stop", STOP_SEC)
                _gone(s, 2)
            if not _kill(s):
                return False, f"세션 {id8} 의 감독 {s['pid']} 이 안 끝난다"
        # 곱게 끝났으면 감독이 이미 적었다. 죽인 것과 전에 끊긴 것은 여기서 닫는다
        asks = []
        with ar_state.edit(sid) as now:
            if now["pid"] and not ar_state.alive(now):
                asks = [a["rid"] for a in now["asks"].values()]
                now.update(pid=0, proc_start="", end="stopped", asks={}, status="idle", status_at=ar_state.now_ms())
        _close_asks(asks)
        return True, f"멈췄다: {id8}"

    # ------------------------------------------------ 산 세션에 시키기

    def send(self, sock, text, *, timeout=None):
        sid, _s = _mine(sock)
        # 부르는 쪽의 시한(3초)은 유닉스 소켓에 적기만 하는 Claude 의 것이다. 끊는 중이면 그보다 기다린다
        try:
            got = ar_state.ask(sid, "send", max(5, min(SEND_SEC, timeout or SEND_SEC)), text=text)
        except ar_state.Unreachable as e:
            raise (driver.Unsure if e.sent else driver.DriverError)(f"세션 {sid[:8]}: {e}") from None
        if got.get("unsure"):
            raise driver.Unsure(f"세션 {sid[:8]}: {got['out']}")
        if not got.get("ok"):
            raise driver.DriverError(f"세션 {sid[:8]} 에 못 넣었다 — {got.get('out')}")

    def interrupt(self, id8):
        try:
            sid, _s = _mine(id8)
            return _ask(sid, "interrupt", CUT_SEC)
        except driver.DriverError as e:
            return False, str(e)

    def answer(self, sid, rid, decision, reason, answers):
        sid, _s = _mine(sid)
        ok, out = _ask(sid, "answer", ANSWER_SEC, rid=rid, decision=decision, reason=reason or "")
        if not ok:
            raise driver.DriverError(f"세션 {sid[:8]} 에 답을 못 전했다 — {out}")
        return True

    # ------------------------------------------------ 읽기

    def live(self, ended=False):
        """깨진 세션 파일은 한 번 말하고 건너뛴다. 던지면 등록부를 못 읽는 것이 되어 Claude 발사까지 멈춘다. 폴더를 못 읽거나 파일을 못 여는
        까닭이 그 파일에 있지 않으면(파일 번호 부족) 그대로 던진다 — 모든 세션이 안 보이는 것을 「없다」로 접지 않는다."""
        out = []
        for sid in ar_state.sids():
            try:
                r = ar_state.row(sid, ended)
            except ValueError as e:
                self._skip(sid, e)
                continue
            except OSError as e:
                if e.errno in (errno.EMFILE, errno.ENFILE, errno.ENOMEM) or not os.access(ar_state.folder(), os.X_OK):
                    raise
                self._skip(sid, e)
                continue
            if r:
                out.append(r)
        return sorted(out, key=lambda r: r["started_at"])

    @staticmethod
    def _skip(sid, e):
        driver.say(f"[apirun] 세션 파일을 못 읽어 건너뛴다 — {ar_state.path(sid, '.json')} ({type(e).__name__}: {e}). 살아 있는 세션이면 "
                   "세션 목록에 안 보이고 「산 세션은 하나」 가드도 못 본다. 그 세션의 감독이 도는지 확인하고 파일을 치운다")

    def session_row(self, id8):
        sid = ar_state.sid_of(id8)
        return ar_state.row(sid, True) if sid else None

    def rows(self, sid):
        try:
            p = ar_state.path(str(sid or ""), ".jsonl")
        except ValueError:
            return None
        return p if os.path.isfile(p) else None

    def row_names(self):
        return frozenset(ar_state.recorded())

    def short(self, system, text, *, what, model, effort, timeout):
        import ar_short             # 콘솔이 뜰 때 중계까지 싣지 않는다
        return ar_short.short(system, text, what=what, model=model, effort=effort, timeout=timeout)

    def models(self):
        on = [p for p in ar_conf.places() if not p.why_off]
        names = tuple(f"{p.name}/{m}" for p in on for m in p.models)
        efforts = tuple(dict.fromkeys(e for p in on for v in (p.efforts, *p.model_efforts.values()) for e in v))
        # 안 적은 곳의 모델도 빈 튜플로 넣는다 — 빠지면 다른 곳 단계의 합집합을 받는 것으로 읽혀, 안 고르던 effort 가 실린다
        by_model = {f"{p.name}/{m}": p.efforts_of(m) or () for p in on for m in p.models}
        return driver.Models(names, efforts, names[0] if names else "", by_model)

    def owns(self, x):
        return bool(ar_state.sid_of(x))
