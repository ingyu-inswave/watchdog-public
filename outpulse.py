"""세션 기록에서 새로 붙은 줄만 읽어 출력량과 움직임을 센다(이슈 #20699).

**왜 있나**: 이슈 목록의 진행 중 줄이 「얼마나 썼나, 지금 나오고 있나」를 5초마다 다시 묻는다. 기록은 수십 MB 까지 자라서
매번 통째로 읽을 수 없고, 꼬리만 읽으면 총량을 모른다. 그래서 기록마다 읽은 자리와 거기까지의 셈을 들고 이어 센다.

- `facts` 는 사실만 낸다. 「조용한가」는 `judge` 가 정한다 — 순수 함수라 목록 첫 그림과 5초 값이 같은 답을 낸다.
- 턴과 도구의 뜻은 `transcript.turns`·`open_tools`·`signal` 이 정본이다. 그쪽은 줄 전부를 받아 한 번에 훑고 여기는 붙은 줄에서
  이어 세므로 코드가 따로다. 그쪽 규칙을 고치면 `_Log` 도 고친다(그물 `test_open_tools_match_transcript`).
- 기억은 프로세스마다 따로다. 재시작하면 처음 묻는 기록을 한 번 통째로 읽는다.
- 줄의 값은 `entry` 하나가 낸다. 목록 첫 그림(`attach`)과 5초 답(`reply`)이 함께 부른다. 지난 회차의 몫은 세션 목록을 지을 때
  한 번 더해(`base_of`) 그 행의 `pulse` 로 실려 온다.
- 다른 모듈은 쓰는 함수 안에서 import 한다. `sessionlist` 가 이 모듈을 머리에서 부른다."""
import datetime as dt
import glob
import os
import sys
import threading
from typing import NamedTuple

import transcript

BARS = 10               # 막대 수. 하나가 1분이다
LIVE_S = 60             # 마지막 출력이 이 안이면 지금 나오는 중이다
TOOL_SHOW_S = 60        # 도구가 이만큼 돌아야 말한다 — 도구 대부분이 몇 초 안에 끝나 더 빨리 적으면 글이 깜빡인다
LIM = {"Bash": 600, "tool": 120, "bg": 1800}          # 초, web/busy.js LIM 과 같다
REST = ("idle", "merge", "push", "peer")      # 턴을 마치고 쉬는 종류. `sessionlist.RESTING` 과 같다
KEEP_S = 48 * 3600      # 이만큼 아무도 안 물은 기록의 셈은 버린다
BUSY = ("working", "quiet", "sub", "job")             # 일하는 중 묶음에서 `REST` 가 아닌 종류(`sessionlist.verdict`)
QUIET_S = 180           # 설정을 못 읽을 때의 「출력 없음으로 볼 때까지」
SHARE_S = 2             # 여러 창이 같이 물으면 이만큼 같은 답을 나눠 쓴다
DATA_PATH = "/issues/pulse"


class Facts(NamedTuple):
    out: int            # 출력 총량(하위 작업 포함)
    bars: tuple         # 최근 10분, 맨 뒤가 지금. 하위 작업 포함
    last: float | None  # 마지막 출력 epoch 초(하위 작업 포함)
    moved: float | None # 본 기록의 마지막 움직임 epoch 초
    first: float | None # 본 기록 첫 줄 epoch 초
    ended: float | None # 마지막 턴이 닫힌 때, 열려 있으면 None
    tools: tuple        # 본 기록의 열린 도구 ((이름, 시작 epoch), …) 오래된 것부터
    subs: tuple         # 안 끝난 하위 작업 ((마지막 움직임, tools), …)


class _Turn:
    """`transcript.turns` 의 턴에서 도구를 버릴 때를 정하는 값만 든다."""
    __slots__ = ("key", "prompt", "closed", "ended", "cut")

    def __init__(self, key, prompt=""):
        self.key, self.prompt = key, prompt
        self.closed, self.ended = False, None
        self.cut = False                    # 프로세스가 끝나 끊겼다. 닫히지는 않았다


class _Log:
    """기록 파일 하나의 읽은 자리와 거기까지의 셈. `side` 는 하위 작업의 기록인가."""

    def __init__(self, path, side=False):
        self.path, self.side = path, side
        self._reset(None)

    def _reset(self, ino):
        self.ino, self.pos, self.size = ino, 0, -1      # size 는 끝까지 읽었을 때의 크기(쓰다 만 끝 조각 포함)
        self.msgs = {}                      # message.id → 센 출력. 한 메시지가 블록마다 한 줄이고 usage 가 되풀이된다
        self.out, self.bars = 0, {}         # bars 는 epoch 분 → 출력
        self.last = self.moved = self.first = None
        self.turn = None
        self.tools = {}                     # tool_use id → (이름, 시작, 턴)
        self.early = set()                  # 짝을 못 만난 결과의 id. 결과 줄이 호출 줄보다 먼저 쓰여도 끝난 도구다
        self.mids = set()                   # 이미 읽은 관제소 글. 같은 글이 두 꼴로 적혀도 턴을 한 번만 연다

    def read(self, now):
        """붙은 줄을 마저 센다. 파일이 없거나 못 읽으면 OSError."""
        global _read
        st = os.stat(self.path)
        if st.st_ino == self.ino and st.st_size == self.size:
            return
        oldest = int(now // 60) - BARS      # 이 분까지는 막대에 안 든다
        with open(self.path, "rb") as f:
            st = os.fstat(f.fileno())
            if st.st_ino != self.ino or st.st_size < self.pos:
                self._reset(st.st_ino)
            f.seek(self.pos)
            tail = 0
            for raw in f:
                _read += len(raw)
                if not raw.endswith(b"\n"):
                    tail = len(raw)
                    break
                self.pos += len(raw)        # 세기 전에 옮긴다 — 세다가 터져도 같은 줄을 두 번 세지 않는다
                for r in transcript._rows([raw]):
                    self._row(r, oldest)
            self.size = self.pos + tail
        for m in [m for m in self.bars if m <= oldest]:
            del self.bars[m]

    def _row(self, r, oldest):
        if not isinstance(r.get("message") or {}, dict):
            return
        at = transcript._epoch(r.get("timestamp"))
        if r.get("type") == "assistant":
            self._count(r.get("message") or {}, at, oldest)
        if r.get("type") == transcript.PROCESS_END and not self.side:
            self.tools.clear()
            if self.turn and not self.turn.closed:
                self.turn.cut = True
            return
        if not self.side and r.get("type") == "queue-operation":
            if r.get("operation") == "remove" and r.get("reason") == "absorbed_mid_turn":
                self._mine(transcript._mark_of(r.get("content")))
            return
        if not transcript._wanted(dict(r, isSidechain=False) if self.side else r):
            return
        if at is not None:
            self.first = at if self.first is None else self.first
            self.moved = at if self.moved is None else max(self.moved, at)
        if not self.side:
            self._turns(r, at)
        self._tools(r, at)

    def _count(self, msg, at, oldest):
        use = msg.get("usage")
        n = use.get("output_tokens") if isinstance(use, dict) else None
        if not isinstance(n, int) or n <= 0:
            return
        if at is not None:
            self.last = at if self.last is None else max(self.last, at)
        mid = msg.get("id")
        more = n - self.msgs.get(mid, 0) if mid else n
        if more <= 0:
            return
        if mid:
            self.msgs[mid] = n
        self.out += more
        if at is not None and at // 60 > oldest:
            m = int(at // 60)
            self.bars[m] = self.bars.get(m, 0) + more

    # ── 턴 — `transcript.turns` 와 같은 줄에서 열고 닫는다 ──

    def _drop(self, turn):
        """끝난 턴의 도구를 버린다 — 결과가 영영 안 와, 두면 가장 오래 도는 도구로 남는다."""
        self.tools = {k: t for k, t in self.tools.items() if t[2] is not turn}

    def _open(self, key, prompt=""):
        t = self.turn
        if t and not t.closed and t.prompt and prompt and prompt != t.prompt:
            self._drop(t)
        self.turn = _Turn(key, prompt)

    def _close(self, at):
        if self.turn and not self.turn.closed:
            self.turn.closed, self.turn.ended = True, at
            self._drop(self.turn)

    def _live(self):
        if self.turn is None or self.turn.closed:
            self._open("tail")

    def _mine(self, mid):
        if mid and mid not in self.mids:
            self.mids.add(mid)
            self._live()

    def _turns(self, r, at):
        kind = r["type"]
        if kind == "system":
            if r.get("subtype") == "turn_duration":
                self._close(at)
            elif r.get("subtype") == transcript.DRIVER_NOTE and self.turn is None and str(r.get("content") or "").strip():
                self._live()
                self._close(at)
        elif kind == "attachment":
            a = r.get("attachment")
            if not (isinstance(a, dict) and a.get("type") == "queued_command" and isinstance(a.get("prompt"), str)):
                return
            mid, who = transcript._mark_of(a["prompt"]), transcript._kind_of(a)
            if mid:
                self._mine(mid)
            elif (who == "human" and a["prompt"].strip()) or (who == "peer" and transcript.strip_peer(a["prompt"])):
                self._live()
        elif kind == "user":
            if r.get("toolUseResult") is not None or transcript._blocks(r, "tool_result"):
                return
            text = "\n".join(transcript._texts(r)).strip()
            if text.startswith(transcript.INTERRUPT_HEAD) and not r.get("origin"):
                self._close(at)
                return
            pid, t = r.get("turnPromptId"), self.turn
            if t is None or t.closed or (pid and pid != t.key):
                self._open(str(pid or r.get("uuid") or ""), str(r.get("promptId") or ""))
            self._mine(transcript._mark_of(text))
        elif kind == "assistant":
            t = self.turn
            if t and t.cut and not t.closed and transcript._content_model(r) == transcript.SYNTHETIC:
                return                      # 이어 띄운 세션의 가짜 답은 끊긴 턴의 것이 아니다
            if transcript._blocks(r, "tool_use") or any(x.strip() for x in transcript._texts(r)):
                self._live()

    def _tools(self, r, at):
        if r["type"] not in ("user", "assistant"):
            return
        for b in transcript._blocks(r, "tool_result"):
            if self.tools.pop(b.get("tool_use_id"), None) is None:
                self.early.add(b.get("tool_use_id"))
        if self.turn and self.turn.cut:
            return                          # 끝난 프로세스의 턴에는 도는 도구가 없다
        t0 = at if at is not None else self.moved
        for b in transcript._blocks(r, "tool_use"):
            if b.get("id") not in self.early and t0 is not None:
                self.tools[b.get("id")] = (str(b.get("name") or ""), t0, self.turn)

    def open(self):
        return tuple((name, t0) for name, t0, _turn in self.tools.values())


_LOCK = threading.Lock()
_SEEN = {}              # 기록 경로 → [마지막으로 물은 때, 본 기록 _Log, {하위 기록 경로: _Log}]
_read = 0


def reads():
    """지금까지 읽은 바이트 합(시험과 성능 재기)."""
    return _read


def facts(sid, now) -> Facts | None:
    """세션 하나의 지금 사실. 기록이 없거나 못 읽으면 None. 안 바뀐 기록에는 stat 만 든다."""
    path = transcript.path_for(sid)
    if path is None:
        return None
    with _LOCK:
        seen = _SEEN.get(path)
        if seen is None:
            for p in [p for p, s in _SEEN.items() if now - s[0] > KEEP_S]:
                del _SEEN[p]
            seen = _SEEN[path] = [now, _Log(path), {}]
        seen[0], main, subs = now, seen[1], seen[2]
        try:
            main.read(now)
        except OSError:
            return None
        base = os.path.splitext(path)[0] + "/subagents/agent-"
        for p in glob.glob(glob.escape(base) + "*.jsonl"):
            if p not in subs:
                subs[p] = _Log(p, side=True)
            try:
                subs[p].read(now)
            except OSError:
                continue                    # 못 읽은 하위 작업은 앞서 센 만큼만 더한다
        logs = [main, *subs.values()]
        cur = int(now // 60)
        return Facts(
            out=sum(x.out for x in logs),
            bars=tuple(sum(x.bars.get(m, 0) for x in logs) for m in range(cur - BARS + 1, cur + 1)),
            last=max((x.last for x in logs if x.last is not None), default=None),
            moved=main.moved, first=main.first,
            ended=main.turn.ended if main.turn else None,
            tools=main.open(),
            subs=tuple(_running(base, subs, transcript.subagent_stamp(path))))


def _running(base, subs, stamps):
    """안 끝난 하위 작업마다 `(마지막 움직임, 열린 도구)`. 막 떠서 아직 줄이 없으면 띄운 때(meta 파일의 시각)가 움직임이다."""
    for aid, _mtime, _size in stamps:
        log = subs.get(f"{base}{aid}.jsonl")
        if log is not None and log.moved is not None:
            yield log.moved, log.open()
            continue
        try:
            yield os.stat(f"{base}{aid}.meta.json").st_mtime, ()
        except OSError:
            continue


def _within(tool, now):
    name, t0 = tool
    return now - t0 < LIM["Bash" if name == "Bash" else "tool"]


def judge(f, *, kind, now, quiet_s, halt=False) -> tuple[str, float | None]:
    """줄이 무엇을 말할까 — `("", None)` 평소 | `("tool", 시작)` 명령이 돈다 | `("quiet", 시작)` 그때부터 출력이 없다.
    `kind` 는 `sessionlist.verdict` 의 종류, `quiet_s` 는 출력 없음으로 볼 때까지의 초(설정)다. `halt` 는 세션이 쉬고 백그라운드 작업도
    없다(`Signals.halt`) — 모르면 거짓이고, 그때 닫힌 턴은 백그라운드 명령을 기다리는 것으로 본다. `kind` 만으로는 둘을 못 가른다(둘 다 `working`)."""
    if kind in REST:
        return "", None
    if f.ended is None and f.tools:
        name, t0 = f.tools[0]
        if not (name in ("Agent", "TaskOutput") and f.subs):
            return _waiting(t0, _within(f.tools[0], now), now)
    waits = [(moved, any(_within(t, now) for t in tools)) for moved, tools in f.subs]
    if f.ended is not None and halt:        # 턴을 마치고 쉰다 — 기다리는 것이 없다
        return ("quiet", f.ended) if now - f.ended >= quiet_s else ("", None)
    if f.ended is not None:                 # 턴이 닫히기 전에 멈춘 하위 작업은 끊긴 채 남은 것이지 기다리는 것이 아니다
        waits = [(moved, busy) for moved, busy in waits if busy or moved >= f.ended]
    if waits:
        at = max(m for m in (f.moved, *(moved for moved, _busy in waits)) if m is not None)
        if any(busy for _moved, busy in waits) or now - at < quiet_s:
            return "", None
        return "quiet", at
    if f.ended is not None:                 # 턴을 닫고도 쉬지 않는 세션은 백그라운드 명령을 기다린다
        return _waiting(f.ended, now - f.ended < LIM["bg"], now)
    if f.moved is not None and now - f.moved >= quiet_s:
        return "quiet", f.moved
    return "", None


def _waiting(t0, within, now):
    if not within:
        return "quiet", t0
    return ("tool", t0) if now - t0 >= TOOL_SHOW_S else ("", None)


# ── 줄의 재료 ──

def base_of(rnd, mine, mangru, now, *, live, kind, run_min, start, halt=False) -> dict:
    """세션 목록 행이 싣는 이 회차의 자리와 지난 회차들의 몫. 목록 캐시가 JSON 으로 두니 그 꼴의 값만 든다.
    `run_min` 은 목록을 지은 때까지 이 회차가 돈 분, `start` 는 그 시작(모르면 빈 글)이다.
    지금 세션을 이어 쓴 지난 회차는 시간만 더한다 — 집계기 행도 기록도 세션마다 하나라 출력까지 더하면 이번 출력을 두 번 센다."""
    import sessionlist
    out = {"key": "s-" + rnd.bg[:8], "sid": rnd.sid, "kind": kind, "live": bool(live), "halt": bool(halt), "start": start or "", "run": run_min,
           "prev_out": None, "prev_run": None, "prev_missing": 0, "rounds": 1}
    if rnd.iid is None or len(mine) < 2:
        return out
    out["rounds"] = len(mine)
    added = set()
    for r in mine:
        if r.bg == rnd.bg:
            continue
        row = mangru.get(r.sid) if r.sid else None
        if r.sid and r.sid == rnd.sid:
            out["prev_out"] = out["prev_out"] or 0
        elif not row:
            out["prev_missing"] += 1
        elif r.sid not in added:
            added.add(r.sid)
            out["prev_out"] = (out["prev_out"] or 0) + (row.get("output_tokens") or 0) + (row.get("sub_output_tokens") or 0)
        m = sessionlist._round_run_min(r, row, False, now, None, False)
        if m is not None:
            out["prev_run"] = (out["prev_run"] or 0) + m
    return out


def gate_of(band) -> dict:
    """도는 머지 요청의 띠(`merge_progress.live_bands`)에서 줄이 말할 값. 단계의 보통 시간이 없는 저장소는 띠 전체로 잰다."""
    import merge_band
    stage, _epoch, took, normal = merge_band._cur_stage(band)
    if took is None or not normal:
        took, normal = band.get("elapsed_sec"), (band.get("normal") or {}).get("sec")
    known = took is not None and bool(normal)
    return {"key": f"g-{band['rid']}", "stage": stage, "idx": band["idx"], "total": band["total"],
            "pct": min(99, int(took * 100 / normal)) if known else None,
            "late_s": int(took - normal) if known and took > normal else None,
            "elapsed_s": took, "normal_s": normal, "segs": [s["state"] for s in band["stages"]]}


def entry(base, now, *, quiet_s, gate=None) -> dict | None:
    """줄 하나의 값. `now` 는 epoch 초다. 말할 것이 하나도 없으면 None 이고, 모르는 값은 0 이 아니라 None 이다."""
    b = base or {}
    f = facts(b["sid"], now) if b.get("sid") else None
    if f is not None and f.first is None:       # 기록은 있는데 읽을 줄이 없다 — 빈 기록이거나 꼴이 다른 구동기다
        f = None
    busy = bool(b.get("live")) and b.get("kind") in BUSY
    run = b.get("run")
    t0 = _start(b.get("start")) or (f.first if f else None)
    if busy and t0 is not None:
        run = max(0, int((now - t0) // 60))
    if gate is None and f is None and run is None:
        return None
    k, since = judge(f, kind=b["kind"], now=now, quiet_s=quiet_s, halt=bool(b.get("halt"))) if busy and f and gate is None else ("", None)
    return {"key": gate["key"] if gate else b["key"], "round": f.out if f else None,
            "issue": f.out + b["prev_out"] if f and b.get("prev_out") is not None else None,
            "run": run, "irun": run + b["prev_run"] if run is not None and b.get("prev_run") is not None else None,
            "last": f.last if f else None, "missing": b.get("prev_missing") or 0, "bars": list(f.bars) if f else None,
            "live": bool(f and f.last is not None and now - f.last < LIVE_S),
            "wait": {"k": "gate" if gate else k, "at": since}, "gate": gate}


def _start(iso):
    try:
        return dt.datetime.fromisoformat(iso).timestamp() if iso else None
    except ValueError:
        return None


def quiet_s(conn, viewer):
    """보는 사람의 「출력 없음으로 볼 때까지」(`issues.pulse_quiet_min`)를 초로. 못 읽으면 `QUIET_S` — 설정 하나 때문에 목록이 서면 안 된다."""
    import defaults
    try:
        return int(defaults.get(conn, "issues.pulse_quiet_min", viewer)) * 60
    except Exception:  # noqa: BLE001
        return QUIET_S


def _bands(conn, now):
    import merge_progress
    return merge_progress.live_bands(conn, dt.datetime.fromtimestamp(now).replace(microsecond=0))["bands"]


def _working(s):
    """세션 행이 일하는 중인가 — 그렇다면 게이트가 돌아도 줄은 세션을 말한다."""
    return bool(s) and s.get("group") == "work" and s.get("kind") in BUSY


def attach(conn, rows, now) -> None:
    """진행 중 행에 `row["tk"]`(`entry`)를 단다. 앞자리 표지와 까닭도 그 값에 맞춘다 — 출력이 없는 행은 「조용함」이고,
    세션 목록이 조용하다 했어도 기록이 도는 행은 일하는 글로 돌아온다. 목록은 잡 타임라인만 보므로 15분 넘는 명령이나 긴 턴을 조용하다고 한다.
    터지면 어느 행도 안 바꾼다 — 이 칸 하나 때문에 목록이 서거나 줄마다 다르게 보이면 안 된다."""
    import auth
    import issuegroup
    import issuestage
    try:
        # 닫혔는데 뒷일이 남은 이슈(`blocked`)는 세션이 정말 돌아 「처리 중」에 설 때만이다 — `bucket` 이 `run` 이어도 끝난 회차면 뒷일 줄에 선다
        rows = [r for r in rows if r["bucket"] == "run" and not r.get("pending") and (not r.get("blocked") or issuegroup.group_of(r) == "run")]
        if not rows:
            return
        wait_s = quiet_s(conn, auth.acting_user())
        gated = {r["req"]["id"] for r in rows
                 if (r.get("req") or {}).get("state") == "running" and not _working(r.get("session"))}
        bands = _bands(conn, now) if gated else {}
        got = []
        for r in rows:
            band = bands.get(r["req"]["id"]) if r.get("req") and r["req"]["id"] in gated else None
            got.append(entry(r.get("pulse"), now, quiet_s=wait_s, gate=gate_of(band) if band else None))
    except Exception as e:  # noqa: BLE001
        print(f"[outpulse] 진행 중 줄의 출력을 못 셌다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return
    for r, tk in zip(rows, got):
        if tk is None:
            continue
        r["tk"] = tk
        at = (r.get("grp") or {}).get("at")
        if at is not None and not at.get("run") and tk["run"] is not None:      # 갓 뜬 세션은 장부에 시작이 아직 없다 — 대화 기록의 첫 줄로 「n분째」를 말한다
            at["run"] = dt.datetime.fromtimestamp(now - tk["run"] * 60).isoformat(timespec="seconds")
        s, k = r.get("session") or {}, tk["wait"]["k"]
        if k == "quiet" and r.get("lead") == "work":
            r.update(lead="quiet", why="조용함")
        elif k in ("", "tool") and tk["round"] is not None and r.get("lead") == "quiet" and s.get("kind") == "quiet":
            r.update(lead="work", why=issuestage.work_words(s.get("detail")))


# ── 5초 답 `GET /issues/pulse` ──

_LIST = (None, None)    # (목록 캐시 파일의 시각과 크기, 세션 행의 쓸 칸들)
_SHARED = {}            # 출력 없음 기준(초) → 마지막 답
_REPLY = threading.Lock()


def _listed():
    """캐시된 세션 목록의 행(쓸 칸만). 없으면 None. 목록을 짓지도 갱신을 걸지도 않고, 파일이 그대로면 다시 풀지 않는다(수백 KB 다)."""
    global _LIST
    import cache
    import sessionlist
    st = sessionlist._list_stat()
    if st is None:
        return None
    sig = st.st_mtime_ns, st.st_size
    if _LIST[0] != sig:
        hit = cache.load("sl-list-0", ttl=float("inf"))
        if hit is None:
            return None
        _LIST = sig, [{k: r.get(k) for k in ("iid", "group", "kind", "live", "start", "pulse")} for r in hit[0][0]]
    return _LIST[1]


def reply(conn_factory, now, viewer) -> dict:
    """`{"state": "ready", "at", "rows": [entry…]}`. 줄마다 `say`(`pulse_view.said`)가 더 든다 — 처음 그린 목록과 같은 글로 고쳐 쓰게.
    목록 캐시가 없으면 `{"state": "keep"}` — 화면은 값을 그대로 둔다.

    행은 일하는 중 묶음의 산 세션마다 하나(`s-`), 그 줄의 세션이 쉬는 도는 머지 요청마다 하나(`g-`)다. 머지를 기다리며 쉬는
    세션의 줄은 열쇠가 둘 다 온다 — 30초마다 갈리는 목록이 아직 옛 열쇠를 들고 있을 수 있다. 합은 화면이 제 줄들에서 낸다."""
    import pulse_view
    conn = conn_factory()
    try:
        wait_s = quiet_s(conn, viewer)
        with _REPLY:
            old = _SHARED.get(wait_s)
            if old is not None and 0 <= now - old["at"] < SHARE_S:
                return old
            srows = _listed()
            if srows is None:
                return {"state": "keep"}
            got = [entry(s["pulse"], now, quiet_s=wait_s) for s in srows if s["live"] and s["group"] == "work" and s["pulse"]]
            got += _gates(conn, srows, now, wait_s)
            rows = [{**e, "say": pulse_view.said(e, now)} for e in got if e is not None]
            out = _SHARED[wait_s] = {"state": "ready", "at": now, "rows": rows}
            return out
    finally:
        conn.close()


def _gates(conn, srows, now, wait_s):
    """도는 머지 요청 가운데 그 줄의 세션이 쉬는 것. 도는 요청이 없으면 띠를 짓지 않는다."""
    import flow
    import tracker
    if not any(r["state"] == "running" for r in tracker.merge_reqs_live(conn)):
        return
    for rid, band in _bands(conn, now).items():
        if band["state"] != "running":
            continue
        ids = _line_ids(conn, band["issue"])
        s = flow._pick_session([r for r in srows if r["iid"] in ids])
        if not _working(s):
            yield entry(s and s["pulse"], now, quiet_s=wait_s, gate=gate_of(band))


def _line_ids(conn, iid):
    """그 이슈가 든 목록 줄의 이슈 번호들 — 요청은 앞 이슈의 것이고 세션은 이어받은 이슈의 것일 수 있다(`flow.one` 과 같은 묶기)."""
    import tracker
    issue = tracker.get(conn, iid)
    if issue is None:
        return {iid}
    reps = tracker.collapse_chains(conn, [dict(issue)])
    fold = next((r["_fold"] for r in reps if iid in r.get("_fold", ())), None)
    return fold or {m["id"] for m in tracker.chain_of(conn, iid)} | {iid}
