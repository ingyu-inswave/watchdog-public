"""상자 안의 세션이 시킨 일꾼(이슈 #20731, 설계서 5.5) — 중계(`ar_relay`)의 `POST /side-run` 과 `GET /side-run/<id>` 를 맡는다. 부르는 명령은
상자 안의 `side-run`(`siderun._box`)이고, 일꾼을 돌리는 것은 `ApiDriver.work` 다.

부탁은 `role`(`impl`·`review`)과 `prompt`, 있어도 되는 `model`·`effort`·`sec` 뿐이다. 상자가 쓴 글이라 여기서 다 본다.
- 늘 API 일꾼이다. 역할의 설정(`driver.role.*`)이 Claude 여도 그렇고, 그러면 `note` 로 말한다. 서버 탓에 지면 API 로 한 번 더 하고 멈춘다. 상자가 쓴
  글이 상자 밖에서 도는 Claude 의 지시문이 되면 상자가 뚫린다.
- 저장소는 부른 세션의 것뿐이고 상자가 고르지 못한다. 일꾼은 클론이 서 있는 브랜치의 지금 커밋에서 시작한다. 그 커밋을 원래 저장소로 가져온 뒤, 거기 선 것과
  같은지 보고 띄운다.
- 한 세션에 일꾼은 하나씩이다. 세션이 끝나면 일꾼도 끝난다(부른 프로세스가 이 감독이다). 결과를 `lost` 초 동안 안 물으면 부른 명령이 끊긴 것이라 일꾼을
  끝낸다.

답은 도는 동안 `{"id", "state": "running"}`, 끝나면 `state` 가 `done` 이고 `rc`·`driver`·`model`·`branches`·`note`·`tried`(뜻은 `siderun` 과 같다),
`text`(보고), `bundle`(새 커밋을 싼 파일의 상자 안 경로, 없으면 빈 글)이 붙는다. 결과는 이 프로세스가 `KEEP` 개까지 쥔다."""
import contextlib
import secrets
import sys
import threading
import time
import traceback

import ar_box
import ar_state
import defaults
import driver
import siderun
from ar_relay import Refuse

KEYS = frozenset({"role", "prompt", "model", "effort", "sec"})
KEEP = 4
REPORT_MAX = 1024 * 1024        # 보고의 글자 수
STOP_SEC = 22                   # 일꾼의 감독에게 멈추라고 하고 기다리는 시간


def read(q):
    """부탁의 꼴을 본다 → 다 찬 부탁. 어긋나면 `Refuse(400)`."""
    if left := sorted(set(q) - KEYS):
        raise Refuse(400, f"모르는 칸이다: {', '.join(left)[:200]}")
    out = {"role": q.get("role"), "prompt": q.get("prompt"), "model": q.get("model", ""), "effort": q.get("effort", ""), "sec": q.get("sec", siderun.SEC)}
    try:
        for k in ("role", "prompt", "model", "effort"):
            out[k].encode("utf-8")
    except (AttributeError, UnicodeEncodeError):
        raise Refuse(400, f"「{k}」 이 글이 아니다") from None
    if out["role"] not in siderun.ROLES:
        raise Refuse(400, f"역할은 {' 이나 '.join(siderun.ROLES)} 다")
    if not out["prompt"].strip():
        raise Refuse(400, "지시문이 비었다")
    if type(out["sec"]) is not int or not 1 <= out["sec"] <= siderun.MAX_SEC:
        raise Refuse(400, f"sec 는 1 부터 {siderun.MAX_SEC} 까지의 정수다")
    if out["effort"] and not driver.effort_ok(out["effort"]):
        raise Refuse(400, "모르는 effort 다")
    if out["model"]:
        try:
            m = driver.get(driver.API).models()
        except (driver.DriverError, driver.Refused) as e:
            raise Refuse(503, f"모델 목록을 못 물었다 — {e}") from None
        if out["model"] not in m.names and out["model"] not in m.refused:
            raise Refuse(400, f"세션이 쓰는 모델이 아니다. 쓸 수 있는 것은 {', '.join(m.names)} 다")
    return out


class Side:
    """감독 하나의 일꾼. 중계의 스레드들이 부른다."""

    def __init__(self, sup, lost):
        self.sup, self.lost, self.mu = sup, lost, threading.Lock()
        self.jobs = {}                          # id → {"asked": 마지막으로 물은 때, "end": 끝나면 결과}. 끝에 든 것이 가장 새것이다

    def busy(self):
        with self.mu:
            return any(j["end"] is None for j in self.jobs.values())

    def start(self, q):
        ask = read(q)
        if not self.sup.box.repo:
            raise Refuse(403, "저장소 없이 띄운 세션이라 일꾼에게 줄 저장소가 없다")
        with self.mu:
            if self.sup.closing or self.sup.quit:
                raise Refuse(503, "세션이 끝나는 중이다")
            if any(j["end"] is None for j in self.jobs.values()):
                raise Refuse(409, f"이 세션이 시킨 일꾼이 아직 돈다. 끝난 뒤에 부른다. 기다리던 명령이 끊겼으면 {self.lost}초쯤 뒤 일꾼도 끝난다")
            jid = secrets.token_hex(4)
            job = self.jobs[jid] = {"asked": time.monotonic(), "end": None}
            for old in list(self.jobs)[:-KEEP]:
                del self.jobs[old]
        threading.Thread(target=self._run, args=(jid, job, ask), name="apirun-side", daemon=True).start()
        threading.Thread(target=self._mind, args=(job,), name="apirun-side-mind", daemon=True).start()
        return {"id": jid}

    def look(self, jid):
        with self.mu:
            job = self.jobs.get(jid)
            if job is None:
                raise Refuse(404, "모르는 일이다. 세션이 내려갔다 다시 떴으면 그때 돌던 일꾼은 끝났다")
            job["asked"] = time.monotonic()
            return {"id": jid, "state": "done", **job["end"]} if job["end"] else {"id": jid, "state": "running"}

    # ------------------------------------------------ 돌리기

    def _run(self, jid, job, ask):
        try:
            end = self._do(jid, job, ask)
        except Exception as e:  # noqa: BLE001 — 끝을 안 적으면 부른 쪽이 끝없이 기다린다
            print("[apirun] 시킨 일꾼을 못 마쳤다\n" + traceback.format_exc(), file=sys.stderr, flush=True)
            end = _end(driver.Worked(1, note=f"일꾼을 돌리지 못했다 — {type(e).__name__}: {e}"))
        with self.mu:
            job["end"] = end

    def _do(self, jid, job, ask):
        box, role = self.sup.box, ask["role"]
        try:
            branch, head = ar_box.standing(box)
            ok, why = self.sup.on_fetch({"branch": branch})
            why = ar_box.not_brought(box, branch, head, again="side-run 을 다시 부른다") if ok else f"지금 브랜치를 원래 저장소로 못 가져왔다 — {why}"
        except ar_box.BoxError as e:
            why = str(e)
        if why:
            return _end(driver.Worked(3, note=why))
        got, model, notes = self._work(ask, (branch, head))
        tried, branches = [], list(got.branches)
        if got.rc == 1 and got.note.startswith(driver.SERVER_HEAD) and time.monotonic() - job["asked"] <= self.lost:
            tried = [{"driver": driver.API, "why": got.note}]
            again, used, _ = self._work(ask, (branch, head))
            if again.rc == 3:                   # 앞의 일꾼은 돌았다. 아무것도 안 띄운 것으로 말하지 않는다
                got = got._replace(note=f"{got.note}. 한 번 더 하지 못했다 — {again.note}")
            else:
                if branches:
                    notes.append(f"먼저 진 일꾼이 남긴 브랜치: {', '.join(branches)}")
                got, model, branches = again, used, [*branches, *again.branches]
        at = ""
        if branches:
            try:
                at = ar_box.bundle(box, jid, head, branches)
            except ar_box.BoxError as e:
                notes.append(str(e))
        return _end(got._replace(branches=branches, note=". ".join(x for x in (got.note, *notes) if x)), model, tried, at)

    def _work(self, ask, base):
        """일꾼 하나를 끝까지 → (`Worked`, 모델, 덧붙일 말들). 설정은 부를 때마다 읽는다."""
        import tracker
        role, notes = ask["role"], []
        conn = tracker.connect()
        try:
            if driver.API not in driver.enabled(conn):
                return driver.Worked(3, note=f"설정 「쓸 구동기」 가 「{driver.LABELS[driver.API]}」 를 켜지 않았다"), ask["model"], notes
            effort = ask["effort"] or siderun.role_values(conn, role)[1]
            if not ask["model"] and driver.by_model(conn) and defaults.get(conn, f"driver.role.{role}") == driver.CLAUDE:
                notes = ["설정은 이 역할을 Claude 에 맡기지만 API 세션이 시킨 일이라 API 일꾼이 했다"]
        finally:
            conn.close()
        asked, why_not = (ask["model"], "") if ask["model"] else driver.get(driver.API).worker_model()
        if why_not:
            notes.append(f"{why_not}. 기본 모델로 했다")
        try:
            model, effort = driver.fit(driver.API, asked or None, effort or None)
        except (driver.DriverError, driver.Refused) as e:
            return driver.Worked(3, note=str(e)), ask["model"], notes
        return driver.work(driver.API, role, ask["prompt"], cwd=self.sup.box.repo, model=model, effort=effort, sec=ask["sec"], caller=self.sup.sid,
                           base=base), model, notes

    # ------------------------------------------------ 아무도 안 기다리는 일꾼

    def _mind(self, job):
        """결과를 묻는 쪽이 사라졌으면 일꾼을 멈춘다. 아직 뜨는 중이면 뜬 뒤에 멈춘다."""
        while job["end"] is None:
            time.sleep(min(2, self.lost / 4))
            if time.monotonic() - job["asked"] > self.lost:
                for sid in ar_state.sids():
                    with contextlib.suppress(ValueError, OSError, KeyError, ar_state.Unreachable):
                        s = ar_state.read(sid)
                        if s and (s.get("work") or {}).get("caller") == self.sup.sid and ar_state.alive(s):
                            ar_state.ask(sid, "stop", STOP_SEC)


def _end(got, model="", tried=(), bundle=""):
    text, note = got.report or "", got.note
    if len(text) > REPORT_MAX:
        text, note = text[:REPORT_MAX], ". ".join(x for x in (note, f"보고가 길어 앞의 {REPORT_MAX:,}자에서 잘랐다") if x)
    text, note = (x.encode("utf-8", "replace").decode() for x in (text, note))      # 모델의 글에는 짝 없는 대리 문자가 섞일 수 있다
    return {"rc": got.rc, "driver": driver.API, "model": model or "", "branches": list(got.branches), "note": note, "tried": list(tried), "text": text,
            "bundle": bundle}
