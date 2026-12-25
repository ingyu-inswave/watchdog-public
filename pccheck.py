"""등록한 PC 의 점검(이슈 #20730) — `bin/pc check` 와 콘솔이 같은 몸통(`check`)을 쓴다.

점검은 손으로 쳐야만 보였다. 토큰 파일이 없고 인증서를 안 믿는 PC 도 설정 화면에서는 「받는다」였다. 그래서 콘솔이 PC 를 저장한 때(`KEEPER.kick`)
점검하고, 그 뒤로는 닿는 PC 만 가끔 다시 본다. 답은 메모리에만 있다 — 콘솔을 다시 띄우면 첫 회차가 채운다.

- 고치지 않는다. 명령을 찍기만 한다(`pcs.check_report`).
- 고리가 부르는 것은 표본이 닿은 PC 뿐이다. 인증이 막힌 PC 를 되풀이해 두드리면 그 PC 의 sshd 가 벌점을 쌓는다(`pcs.BACKOFF_S` 와 같은 까닭).
- 저장이 잇따르면 앞 점검의 답은 버린다(번호 `_gen`) — 옛 주소의 답이 새 주소의 답을 덮지 않게.
- 스레드를 시작하지 않은 프로세스(시험·도구)에서 `kick` 은 아무것도 안 한다.
"""
import threading
import time
import traceback

import config
import pcagent
import pcs
import pcsnap

LOOP_S = 20.0               # 고리가 도는 간격 — 볼 것이 없으면 ssh 를 안 부른다
FRESH_S = 1800.0            # 다 갖춘 PC 를 다시 보는 간격
RETRY_S = 300.0             # 모자란 것이 있던 PC — 사람이 고친 것이 늦지 않게 보인다


def pub_key():
    try:
        with open(config.PC_SSH_KEY + ".pub", encoding="utf-8") as f:
            return f.read().strip() or "<공개 키>"
    except OSError:
        return "<공개 키>"


def _ask(row, words, local_fn):
    """PC 한 곳에 한 동사 — `local` 이면 ssh 없이 이 머신의 `pcagent`."""
    if row["ssh"] != "local":
        return pcs.call(row["ssh"], words)
    try:
        return pcs.Reply("ok", local_fn(), "")
    except Exception as exc:  # noqa: BLE001 — 이 머신 점검이 터져도 까닭을 글로 낸다
        return pcs.Reply("agent", None, f"{type(exc).__name__}: {exc}")


def check(row, seeds=()):
    """PC 한 대를 점검한다 → `{"ssh", "lines", "ok", "stat", "probe", "probe_err", "seeds"}`. `row` 는 보드 항목(`session_up` 이 있으면 쓴다).

    `seeds` 는 씨앗을 볼 저장소 `[(키, 체크아웃)]` 이고 답의 `seeds` 는 저장소마다 `pcs.seed_verdict` 값이다(못 물었으면 빈 글). `stat` 은 첫 부르기의
    `Reply.kind` — `ok` 가 아니면 나머지는 안 봤다."""
    url = config.OPS_SVC_BASE
    stat = _ask(row, ["stat"], pcagent.stat)
    probe, err = None, ""
    if stat.kind == "ok":
        session = row["jobs"] == "session"
        got = _ask(row, ["probe", url] if session else ["probe"], lambda: pcagent.probe(url=url if session else ""))
        if got.kind == "ok":
            probe = got.data
        else:
            err = f"{got.kind} {got.err}".strip()
    lines, ok = pcs.check_report(row, stat, probe, key_path=config.PC_SSH_KEY, pub_key=pub_key(), wd_dir=config.WD_DIR, console_url=url)
    found = {}
    if stat.kind == "ok" and row["ssh"] != "local":
        for repo, top in seeds:
            reply = pcs.call(row["ssh"], ["seed-has", repo])
            shas = pcs.seed_shas(reply.data) if reply.kind == "ok" else None
            present = pcsnap.local_commits(top, shas) if shas else set()
            more, good = pcs.seed_report(row, repo, reply, present=present, wd_dir=config.WD_DIR, cli_bin=config.CLI_BIN)
            lines += more
            ok = ok and good
            found[repo] = pcs.seed_verdict(reply.data, present) if reply.kind == "ok" else ""
    return {"ssh": row["ssh"], "lines": lines, "ok": ok, "stat": stat.kind, "probe": probe, "probe_err": err, "seeds": found}


def split(lines):
    """점검의 줄들 → `(모자란 것, 나머지)` — 저마다 `(첫 줄, 딸린 줄들)` 목록. `✘ ` 로 시작하는 줄과 그 아래 들여 쓴 줄이 모자란 것이다."""
    groups = []
    for ln in lines:
        if ln.startswith("  ") and groups:
            groups[-1][1].append(ln.strip())
        else:
            groups.append((ln, []))
    return [g for g in groups if g[0].startswith("✘")], [g for g in groups if not g[0].startswith("✘")]


def _rows():
    rows = pcs.rows_from_db()
    up = pcs.session_pcs(rows)
    return [{**r, "session_up": r["name"] in up} for r in rows]


def _declared():
    """종류를 선언한 저장소 `[(키, 체크아웃)]` — 씨앗이 있어야 일이 가는 곳들이다."""
    import pcgoes            # 함수 안 — pcgoes 가 이 모듈을 부른다
    return [(r["key"], (config.merge_repo(r["key"]) or {}).get("path") or "") for r in pcgoes.repo_rows() if r["kinds"]]


class Keeper:
    """PC 마다 마지막 점검의 답. 읽는 쪽은 `view()` 하나다."""

    def __init__(self, *, rows_fn=_rows, seeds_fn=_declared, check_fn=check, states_fn=None, clock=time.monotonic, wall=time.time):
        self._rows, self._seeds, self._check = rows_fn, seeds_fn, check_fn
        self._states = states_fn or (lambda: pcs.SAMPLER.view())
        self._clock, self._wall = clock, wall
        self._lock = threading.Lock()
        self._got, self._gen, self._busy = {}, {}, set()
        self.on = False                 # 스레드가 떴나 — 안 떴으면 `kick` 이 ssh 를 부르지 않는다

    def view(self):
        """`{이름: {"ssh", "at", "lines", "ok", "probe", "seeds", "busy"}}` — 아직 답이 없는 PC 는 `at` 이 None 이다. 도는 중이면 앞 답이 함께 든다."""
        with self._lock:
            out = {n: {**g, "busy": n in self._busy} for n, g in self._got.items()}
            for n in self._busy - out.keys():
                out[n] = {"ssh": "", "at": None, "lines": [], "ok": None, "probe": None, "seeds": {}, "busy": True}
        return out

    def _start(self, name):
        with self._lock:
            self._gen[name] = gen = self._gen.get(name, 0) + 1
            self._busy.add(name)
        return gen

    def kick(self, name):
        """그 PC 하나를 지금 점검한다(제 스레드) → 시작했나."""
        if not self.on:
            return False
        gen = self._start(name)
        try:
            threading.Thread(target=self._one, args=(name, gen), name="pc-check", daemon=True).start()
        except RuntimeError:                    # 스레드를 못 띄웠다 — 「점검하는 중」을 남기지 않는다. 고리가 뒤에 본다
            with self._lock:
                if self._gen.get(name) == gen:
                    self._busy.discard(name)
            return False
        return True

    def _one(self, name, gen):
        got = row = None
        try:
            row = next((r for r in self._rows() if r["name"] == name), None)
            if row is not None:
                got = {**self._check(row, self._seeds()), "at": self._wall(), "mono": self._clock()}
        except Exception as e:  # noqa: BLE001 — 점검이 터져도 화면은 「점검하는 중」에 머물지 않는다
            traceback.print_exc()
            got = {"ssh": row["ssh"] if row else None,       # 등록부도 못 읽었으면 어느 주소의 답인지 모른다(None)
                   "at": self._wall(), "mono": self._clock(), "ok": False, "stat": "", "probe": None, "probe_err": "",
                   "seeds": {}, "lines": [f"✘ 점검을 못 마쳤다({type(e).__name__})", "  → 「다시 점검」을 누른다 — 되풀이되면 콘솔 로그를 본다"]}
        with self._lock:
            if self._gen.get(name) != gen:
                return                          # 그새 다시 저장했다 — 나중 점검이 답한다
            self._busy.discard(name)
            if got is None:
                self._got.pop(name, None)
            else:
                self._got[name] = got

    def due(self, now):
        """지금 다시 볼 PC 이름들 — 표본이 닿았고, 답이 없거나 묵었거나 답이 옛 주소의 것이거나 새로 선언한 저장소의 씨앗을 안 봤다."""
        rows, states = self._rows(), self._states()
        want = {k for k, _top in self._seeds()}
        with self._lock:
            got, busy = dict(self._got), set(self._busy)
            for n in got.keys() - {r["name"] for r in rows}:
                del self._got[n]
        out = []
        for r in rows:
            st, g = states.get(r["name"]), got.get(r["name"])
            if r["name"] in busy or not st or st["kind"] != "ok":
                continue
            if (g is None or g["ssh"] != r["ssh"] or now - g["mono"] >= (FRESH_S if g["ok"] else RETRY_S)
                    or r["ssh"] != "local" and g["stat"] == "ok" and want - g["seeds"].keys()):
                out.append(r["name"])
        return out

    def turn(self):
        for name in self.due(self._clock()):
            self._one(name, self._start(name))


KEEPER = Keeper()
_THREAD = None


def _loop(k):
    while True:
        try:
            k.turn()
        except Exception:  # noqa: BLE001 — 고리는 죽지 않는다
            traceback.print_exc()
        time.sleep(LOOP_S)


def start_thread():
    """콘솔이 뜰 때 부른다(`console._pc_sampler`) — 데몬 스레드 `pc-check`. 다시 불러도 하나다."""
    global _THREAD
    KEEPER.on = True
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, args=(KEEPER,), name="pc-check-loop", daemon=True)
        _THREAD.start()
    return _THREAD
