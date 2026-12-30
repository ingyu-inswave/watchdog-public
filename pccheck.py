"""등록한 PC 의 점검(이슈 #20730) — `bin/pc check` 와 콘솔이 같은 몸통(`check`)을 쓴다.

점검은 손으로 쳐야만 보였다. 토큰 파일이 없고 인증서를 안 믿는 PC 도 설정 화면에서는 「받는다」였다. 그래서 콘솔이 PC 를 저장한 때(`KEEPER.kick`)
점검하고, 그 뒤로는 닿는 PC 만 가끔 다시 본다. 답은 메모리에만 있다 — 콘솔을 다시 띄우면 첫 회차가 채운다.

- 고치지 않는다. 명령을 찍기만 한다(`pcs.check_report`).
- 고리가 부르는 것은 표본이 닿은 PC 와 다리가 다른 작업자를 거쳐 이어진 PC(`hop`)뿐이다. 인증이 막힌 PC 를 되풀이해 두드리면 그 PC 의 sshd 가 벌점을 쌓는다(`pcs.BACKOFF_S` 와 같은 까닭).
- 저장이 잇따르면 앞 점검의 답은 버린다(번호 `_gen`) — 옛 주소의 답이 새 주소의 답을 덮지 않게.
- 스레드를 시작하지 않은 프로세스(시험·도구)에서 `kick` 은 아무것도 안 한다.
"""
import os
import threading
import time
import traceback

import config
import owner
import pcaddr
import pcagent
import pcready
import pcs
import pcsnap

LOOP_S = 20.0               # 고리가 도는 간격 — 볼 것이 없으면 ssh 를 안 부른다
FRESH_S = 1800.0            # 다 갖춘 PC 를 다시 보는 간격
RETRY_S = 300.0             # 모자란 것이 있던 PC — 사람이 고친 것이 늦지 않게 보인다
AGAIN_S = 20.0              # 놓았던 다리가 다시 이름을 듣기를 기다리는 시간
LOST = pcs.LOST             # 곧은 길이 막힌 `Reply.kind` — 다리가 다른 작업자를 거쳐 이어져 있을 수 있다


def pub_key():
    try:
        with open(config.PC_SSH_KEY + ".pub", encoding="utf-8") as f:
            return f.read().strip() or "<공개 키>"
    except OSError:
        return "<공개 키>"


def hop(row):
    """세션 PC 의 다리가 지금 다른 작업자를 거쳐 이어져 있으면 `(그 작업자, 그 ssh 대상)`, 아니면 빈 짝."""
    if row["jobs"] != "session" or row["ssh"] == "local":
        return "", ""
    import pclink
    links = {r["name"]: r for r in pclink.links()}
    me = links.get(row["name"]) or {}
    if not (me.get("alive") and me.get("state") == pclink.LINKED and me.get("target") == row["ssh"]):
        return "", ""
    via = me.get("via") or ""
    at = (links.get(via) or {}).get("target") or ""
    return (via, at) if at else ("", "")


def takes_link(row, gen, at=""):
    """세션 PC 의 짝이 이 관제소의 다리를 받겠다고 하나 → `(코드, 까닭)`. 받으면 `ok` 다. 이어져 있으면 그것이 답이고, 아니면 소켓 없는 `link` 를 한 번 부른다:
    거절이면 까닭의 코드가 오고, 받을 것이면 짝이 소켓을 잠깐 기다리다 「없다」로 끝낸다. 그때는 그 PC 에 이어진 것을 안 건드린다. 짝은 번호만 봐서
    이때의 `ok` 에는 까닭 자리에 `unheard` 가 온다. 다른 관제소의 것이라 다리를 놓았으면 `other` 이고 까닭은 `<번호> <이름>` 이다."""
    import pclink
    if got := pclink.theirs(row["name"], row["ssh"]):
        return "other", f"{got['gen']} {got['owner']}"
    if any(r["name"] == row["name"] and r["alive"] and r["state"] in (pclink.LINKED, pclink.HELD) and r.get("target") == row["ssh"] for r in pclink.links()):
        return "ok", ""
    got = _ask(row, ["link", str(gen), os.urandom(4).hex()], None, at)
    data = got.data if isinstance(got.data, dict) else {}
    code = str(data.get("code") or got.kind)
    return ("ok", "unheard") if code == "no-socket" else (code, str(data.get("reason") or got.err or ""))


def _reheard(row):
    """사람이 다시 점검했다 — 다른 관제소의 것이라 놓은 다리가 다시 묻게 하고 그 답을 잠깐 기다린다."""
    import pclink
    if not pclink.again(row["name"]):
        return
    until = time.monotonic() + AGAIN_S
    while time.monotonic() < until and not pclink.theirs(row["name"], row["ssh"]) and not any(
            r["name"] == row["name"] and r["alive"] and r["state"] in (pclink.LINKED, pclink.HELD) for r in pclink.links()):
        time.sleep(0.5)


def _ask(row, words, local_fn, at=""):
    """PC 한 곳에 한 동사 — `local` 이면 ssh 없이 이 머신의 `pcagent`. `at` 은 거쳐 갈 PC 의 ssh 대상이다."""
    if row["ssh"] != "local":
        return pcs.call(row["ssh"], words, **({"via": at} if at else {}))
    try:
        return pcs.Reply("ok", local_fn(), "")
    except Exception as exc:  # noqa: BLE001 — 이 머신 점검이 터져도 까닭을 글로 낸다
        return pcs.Reply("agent", None, f"{type(exc).__name__}: {exc}")


def check(row, seeds=(), *, fresh=False, wait=0):
    """PC 한 대를 점검한다 → `{"ssh", "lines", "ok", "stat", "probe", "probe_err", "seeds"}`. `row` 는 보드 항목(`session_up` 이 있으면 쓴다).

    `seeds` 는 씨앗을 볼 저장소 `[(키, 체크아웃)]` 이고 답의 `seeds` 는 저장소마다 `pcs.seed_verdict` 값이다(못 물었으면 빈 글). `stat` 은 첫 부르기의
    `Reply.kind` — `ok` 가 아니면 나머지는 안 봤다. 세션 PC 면 다리 너머의 갖출 것도 보고 적는다(`pcready.look`). `ok` 는 저장소 하나만 막는 것까지 센다 — PC 의 것만 본 답은
    `pcready.ok` 다. `fresh` 는 사람이 부른 점검이라 개발 환경 확인을 다시 돌리고 놓아 둔 다리도 다시 잇게 한다. `wait` 는
    그것을 기다릴 초다."""
    stat, via, at = _ask(row, ["stat"], pcagent.stat), "", ""
    if stat.kind in LOST:
        via, at = hop(row)
        if at:
            stat = _ask(row, ["stat"], pcagent.stat, at)
    probe, err = None, ""
    if stat.kind == "ok":
        got = _ask(row, ["probe"], pcagent.probe, at)
        if got.kind == "ok":
            probe = got.data
        else:
            err = f"{got.kind} {got.err}".strip()
    row = {**row, "way": None if row["ssh"] == "local" else pcaddr.look(row["ssh"])}        # 이 점검이 간 길이다 — 보드의 것은 앞 회차의 것이다
    known, far = {"key_path": config.PC_SSH_KEY, "pub_key": pub_key(), "wd_dir": config.WD_DIR, "via": via}, row["jobs"] == "session" and row["ssh"] != "local" and not owner.worker()
    if far:
        if fresh and stat.kind == "ok":
            _reheard(row)
        known["own"] = own = owner.mine()
        known["said"] = takes_link(row, own[0], at) if stat.kind == "ok" else None
    lines, ok = pcs.check_report(row, stat, probe, **known)
    if far:
        ready = pcready.look(row, pcs.check_items(row, stat, probe, **known), fresh=fresh, wait=wait)
        lines += pcready.lines(ready)
        ok = ok and ready["ok"] and all(pcs.items_ok(r["items"]) for r in ready["repos"].values())
    found = {}
    if stat.kind == "ok" and row["ssh"] != "local":
        for repo, top in seeds:
            reply = _ask(row, ["seed-has", repo], None, at)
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

    def __init__(self, *, rows_fn=_rows, seeds_fn=_declared, check_fn=check, states_fn=None, ready_fn=pcready.due, hop_fn=hop, clock=time.monotonic, wall=time.time):
        self._rows, self._seeds, self._check = rows_fn, seeds_fn, check_fn
        self._due = ready_fn            # 세션 PC 를 때와 상관없이 다시 볼 까닭이 있나
        self._hop = hop_fn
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
            threading.Thread(target=self._one, args=(name, gen, True), name="pc-check", daemon=True).start()
        except RuntimeError:                    # 스레드를 못 띄웠다 — 「점검하는 중」을 남기지 않는다. 고리가 뒤에 본다
            with self._lock:
                if self._gen.get(name) == gen:
                    self._busy.discard(name)
            return False
        return True

    def _one(self, name, gen, fresh=False):
        got = row = None
        try:
            row = next((r for r in self._rows() if r["name"] == name), None)
            if row is not None:
                got = {**self._check(row, self._seeds(), fresh=fresh), "at": self._wall(), "mono": self._clock()}
        except Exception as e:  # noqa: BLE001 — 점검이 터져도 화면은 「점검하는 중」에 머물지 않는다
            traceback.print_exc()
            if row and row["jobs"] == "session":
                pcready.forget(name)                    # 앞의 「갖췄다」로 세션을 보내지 않는다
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
        """지금 다시 볼 PC 이름들 — 표본이 닿았거나 다리가 거쳐 이어져 있고, 답이 없거나 묵었거나 답이 옛 주소의 것이거나 새로 선언한 저장소의 씨앗을 안 봤다."""
        rows, states = self._rows(), self._states()
        want = {k for k, _top in self._seeds()}
        with self._lock:
            got, busy = dict(self._got), set(self._busy)
            for n in got.keys() - {r["name"] for r in rows}:
                del self._got[n]
        out = []
        for r in rows:
            st, g = states.get(r["name"]), got.get(r["name"])
            if r["name"] in busy or not st or st["kind"] != "ok" and not (st["kind"] in LOST and self._hop(r)[0]):
                continue
            if (g is None or g["ssh"] != r["ssh"] or now - g["mono"] >= (FRESH_S if g["ok"] else RETRY_S)
                    or r["ssh"] != "local" and g["stat"] == "ok" and want - g["seeds"].keys() or self._due(r)):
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
