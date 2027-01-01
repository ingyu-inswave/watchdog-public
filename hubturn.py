"""hubturn — 관제소가 다른 PC 로 옮겨 갈 때 DB 의 관점을 뒤집는다(이슈 #20676 판 8, 설계서 11.3절).

DB 에서 관제소 PC 는 빈 글이고 작업자는 이름이다(`tracker.PC_CELLS`). 관제소가 `old` 에서 `new` 로 가면 두 뜻이 함께 바뀐다: 빈 글은 `old` 가 되고
`new` 는 빈 글이 된다. 셋째 PC 의 행은 그대로다.

- **`turn` 은 한 트랜잭션이다.** 지면 아무것도 안 바뀐다. `turn(a, b)` 뒤의 `turn(b, a)` 는 처음과 같고, 그 사이에 선 행은 `b` 의 것이 된다. 짝으로 안 풀리는 것(등록 행의
  세션 칸, 새로 지은 행)은 설정 `KEPT` 에 적어 두었다가 돌아올 때 되돌린다.
- **부탁으로 보낸 일(`work`)은 장부가 있는 PC 를 따라간다.** `new` 에 보낸 것의 장부는 이제 이 PC 에 있어 빈 글이 아니라 자기 다리(`mirror.LOOP`)다. 빈 글이면 정산이
  그 행을 영영 건너뛴다.
- **부탁을 안 지난 띄우기는 최근 것만 고친다**(`_own_launch`). 오래전에 죽은 콘솔이 남긴 `started` 행에 PC 를 적으면 정산과 빼기가 그것을 산 일로 읽는다.
- 이름으로 적힌 것(`pc_run.pc`, `merge_request.gate_log`, `pc.left.<PC>`, `repo.home_left.<PC>.*`, `farwait.told`·`farwait.lacks`)은 PC 가 역할을 바꿔도 그대로 참이라 안 건드린다.

파일과 다리와 git 은 안 본다. 부르는 쪽(`seat`, `fromcopy`)이 한다."""
import datetime
import json
import re
import time

import mirror
import pcs
import tracker

KEPT = "move.kept"          # 되돌아올 때 쓸 것 `{"from", "to", "at", "rows": {PC: 등록 행의 세션 칸}, "made": {"pc", "planted", "repos", "bound"}}`
CELLS = ("ssh", "jobs", "session_slots")
OPEN = ("leased", "started", "uncertain")
YOUNG_DAYS = 3              # 부탁의 장부가 남는 날수(`errand.KEEP_SEC`)
STEP, STALE_MIN, STEP_MIN = 1000, 30, 50        # 건너뛰는 번호 · 이보다 묵은 사본이면 · 묵은 분마다 더
SEQ_STEP = 20               # 결정의 보이는 번호는 사람이 읽는다 — 한 이슈에 10분 동안 이만큼 서지 않는다
_BG = re.compile(r"[0-9a-f]{8}")
_NAME = re.compile(r"#([0-9]{1,18})(?:\s|$)")      # 이슈 회차의 이름은 `#N K회 제목` 이다(`claude_run.issue_display`). `#N.K` 는 결정의 번호다


class Refused(ValueError):
    """안 뒤집었다. DB 는 그대로다."""


# ── 뒤집기 ──────────────────────────────────────────────────────────────────

def hub_name(conn):
    """등록 표가 아는 관제소 PC 의 이름, 없으면 빈 글."""
    r = conn.execute("SELECT name FROM pc WHERE ssh='local' ORDER BY name LIMIT 1").fetchone()
    return r[0] if r else ""


def why_not(conn, old, new):
    """관제소를 `old` 에서 `new` 로 못 뒤집는 까닭, 되면 빈 글. 읽기만 한다 — 옮기기 앞의 점검도 이것을 묻는다."""
    if not all(isinstance(n, str) and pcs._NAME_RE.fullmatch(n) for n in (old, new)) or mirror.LOOP in (old, new):
        return f"PC 의 이름이 아니다: {old!r} → {new!r}"
    if old == new:
        return f"{old} 는 이미 관제소 PC 다"
    if old in (pcs.HUB, "origin"):
        return f"작업자는 {old} 라는 이름을 못 쓴다(`pcs.validate`) — 관제소 PC 의 이름부터 바꾼다"
    rows = {r["name"]: r for r in pcs.rows(conn)}
    hubs = [n for n, r in rows.items() if r["ssh"] == "local"]
    if hubs and hubs != [old]:
        return f"등록 표의 관제소 PC 는 {'·'.join(sorted(hubs))} 다 — {old} 가 아니다"
    if not hubs and old in rows:
        return f"{old} 가 다른 PC 로 등록돼 있다({rows[old]['ssh']}) — 관제소 PC 의 이름을 다르게 준다"
    if new not in rows:
        return f"등록 안 된 PC 다: {new}"
    if off := [n for n in (old, new) if n in rows and rows[n]["leaving"]]:
        return f"{'·'.join(off)} 의 세션을 정리하는 중이다 — 끝나거나 취소한 뒤에 한다"
    return ""


def turn(conn, old, new, *, ssh_old="", sessions=False, seats=None):
    """관제소를 `old` 에서 `new` 로 옮긴 DB 로 고친다. 못 하면 `Refused` 이고 DB 는 그대로다. 부르는 쪽의 트랜잭션 안에서는 안 한다.

    `ssh_old` 는 새 관제소가 `old` 에 닿는 ssh 대상이다. 비우면 앞서 작업자이던 때의 것을 쓴다. `sessions` 는 새 관제소 PC 가 세션도 받나이고, None 이면 앞서
    관제소이던 때대로다(그런 적이 없으면 안 받는다). `seats` 는 `old` 의 세션 자리이고, 안 주면 앞의 값, 관제소 PC 의 칸, 동시 상한의 차례로 고른다.

    → `{"from", "to", "back": 되돌아온 것인가, "cells": {"표.칸": 고친 수}, "work": 고친 일의 번호들, "repos": 자리를 새로 적은 저장소들, "dropped": 겹쳐 지운 행들,
    "copy_pc": 바뀐 사본 PC 나 빈 글, "notes": 사람에게 할 말들}`"""
    if conn.in_transaction:
        raise Refused("열린 트랜잭션 안에서는 안 뒤집는다")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if why := why_not(conn, old, new):
            raise Refused(why)
        t = _Turn(conn, old, new)
        t.registry(ssh_old, sessions, seats)
        t.cells()
        t.moves()
        t.repos()
        t.work()
        t.waits()
        t.settings()
        t.keep()
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return t.out


class _Turn:
    def __init__(self, conn, old, new):
        self.conn, self.old, self.new, self.at = conn, old, new, tracker._now()
        try:
            was = json.loads(tracker.setting_get(conn, KEPT) or "{}")
        except ValueError:
            was = {}
        self.was = was if isinstance(was, dict) else {}
        self.back = (self.was.get("from"), self.was.get("to")) == (new, old)
        self.undo = self.was.get("made") or {} if self.back else {}
        self.rows = dict(self.was.get("rows") or {})
        self.made = {}
        self.out = {"from": old, "to": new, "back": self.back, "cells": {}, "work": [], "repos": [], "dropped": [], "copy_pc": "", "notes": []}

    def flip(self, name):
        """이름 하나의 새 뜻."""
        return {"": self.old, self.new: ""}.get(name, name)

    # -- 등록 표 --

    def registry(self, ssh_old, sessions, seats):
        """두 행의 `ssh` 와 세션 칸만 바꾼다. 무거운 시험을 받는지, 차례, 빼 두기, 전원과 망의 조건은 그 PC 의 것이라 남는다."""
        conn, old, new = self.conn, self.old, self.new
        a, b = pcs.get(conn, old), pcs.get(conn, new)
        first, kept = a is None, self.rows.pop(old, None) or {}
        hub = self.rows.pop(new, None)
        ssh = ssh_old or kept.get("ssh") or ""
        if ssh == "local" or not pcs._SSH_RE.fullmatch(ssh):
            raise Refused(f"새 관제소가 {old} 에 닿을 ssh 대상이 없거나 틀렸다: {ssh!r}")
        if twin := next((r["name"] for r in pcs.rows(conn) if r["ssh"] == ssh and r["name"] not in (old, new) and r["jobs"] == "session"), ""):
            raise Refused(f"{ssh} 는 이미 {twin} 의 ssh 대상이다")
        if first and conn.execute("SELECT 1 FROM pc_link WHERE name=?", (old,)).fetchone():
            raise Refused(f"{old} 은 「PC 에 붙기」에 더한 이름이다 — 그 줄을 지우고 다시 옮긴다")
        if not self.back:
            self.rows[new] = {k: b[k] for k in CELLS}
            if not first:
                self.rows[old] = {k: a[k] for k in CELLS}
        elif self.undo.get("pc"):                   # 처음에 행이 없던 관제소 PC 로 돌아왔다
            conn.execute("DELETE FROM pc WHERE name=?", (new,))
        # 옮긴 동안 거기서 뜬 세션이 있으면 세션 PC 여야 잇는다
        lived = self.back and conn.execute("SELECT 1 FROM issue_session WHERE pc='' AND bg_id<>'' AND created>=? LIMIT 1", (self.was.get("at") or "",)).fetchone()
        jobs = "session" if not kept or lived else kept["jobs"]
        if kept and kept["jobs"] == jobs and not seats:
            slots = kept["session_slots"]
        else:
            slots = min(int(seats or a and a["session_slots"] or _seats(conn)) or 1, pcs.SEATS_MAX) if jobs == "session" else 0
        now = pcs._stamp(time.time())
        if first:
            conn.execute("INSERT INTO pc(name, ssh, jobs, session_slots, created, updated) VALUES (?,?,?,?,?,?)", (old, ssh, jobs, slots, now, now))
            self.made["pc"] = True
        else:
            conn.execute("UPDATE pc SET ssh=?, jobs=?, session_slots=? WHERE name=?", (ssh, jobs, slots, old))
        takes = hub["jobs"] == "session" if hub and sessions is None else bool(sessions)
        slots = 0 if not takes else hub["session_slots"] if hub else b["session_slots"]
        conn.execute("UPDATE pc SET ssh='local', jobs=?, session_slots=? WHERE name=?", ("session" if takes else "run", slots, new))
        self._planted()
        if conn.execute("UPDATE setting SET value=? WHERE key='copy.pc' AND value=?", (old, new)).rowcount:
            self.out["copy_pc"] = old

    def _planted(self):
        """새 관제소 PC 의 「무거운 실행만」은 고른 것이다. 표지가 없으면 처음 값으로 읽혀 거기에 세션이 뜬다."""
        import pcpick               # 함수 안 — 관제소의 모듈을 많이 싣는다
        if self.undo.get("planted"):
            self.conn.execute("DELETE FROM setting WHERE key=?", (pcpick.PLANTED,))
        elif self.conn.execute("INSERT OR IGNORE INTO setting(key, value, updated) VALUES (?, '1', ?)", (pcpick.PLANTED, self.at)).rowcount and not self.back:
            self.made["planted"] = True

    # -- 칸 --

    def cells(self):
        first = "CASE WHEN json_valid(m.more) THEN COALESCE(json_extract(m.more, '$.first'), 0) ELSE 0 END"       # 처음 띄우던 것을 거두고 자리를 다시 고르는 옮김
        with_rule = {"moved": "moved_at<>'' AND NOT (moved_to='' AND EXISTS (SELECT 1 FROM pc_move m WHERE m.issue_id=issue_session.issue_id"
                              f" AND m.done_at=issue_session.moved_at AND m.to_pc='' AND {first}))",
                     "decided": f"done_at<>'' AND NOT (to_pc='' AND {first.replace('m.', '')})"}
        for (table, cell), kind in tracker.PC_CELLS.items():
            if kind == "name":
                continue
            if kind == "waiting":
                self._waiting(table, cell)
            if (table, cell) in (("show", "pc"), ("pc_move", "pc")):
                self._apart(table)
            self._swap(table, cell, with_rule.get(kind, "1"))

    def _count(self, what, n):
        if n:
            self.out["cells"][what] = self.out["cells"].get(what, 0) + n

    def _swap(self, table, cell, only):
        """한 문장으로 바꾼다. 유일 칸은 행마다 견주므로 그 표들만 잠깐 딴 이름을 거친다 — 이름에 못 쓰는 글자라 다른 행과 안 섞인다."""
        run, hold = self.conn.execute, "\x01"
        if (table, cell) in (("show", "pc"), ("pc_move", "pc")):
            run(f"UPDATE {table} SET {cell}=? WHERE {cell}=?", (hold, self.new))
            n = run(f"UPDATE {table} SET {cell}=? WHERE {cell}=''", (self.old,)).rowcount
            n += run(f"UPDATE {table} SET {cell}='' WHERE {cell}=?", (hold,)).rowcount
        else:
            n = run(f"UPDATE {table} SET {cell}=CASE {cell} WHEN '' THEN ? ELSE '' END WHERE {cell} IN ('', ?) AND {only}", (self.old, self.new)).rowcount
        self._count(f"{table}.{cell}", n)

    def _waiting(self, table, cell):
        """`new` 에 보내고 결과를 기다리는 줄의 답은 이제 이 PC 의 장부에 있다. 빈 글이면 기다리는 줄로 안 읽혀 영영 「도는 중」이다."""
        tail = f"far_id<>'' AND substr(detail, -{len(tracker.FAR_WAIT)})=?"
        n = self.conn.execute(f"UPDATE {table} SET {cell}=? WHERE {cell}=?", (self.old, mirror.LOOP)).rowcount
        n += self.conn.execute(f"UPDATE {table} SET {cell}=? WHERE {cell}=? AND {tail}", (mirror.LOOP, self.new, tracker.FAR_WAIT)).rowcount
        self._count(f"{table}.{cell}", n)

    def _apart(self, table):
        """`old` 의 이름으로 이미 적힌 행이 관제소 PC 의 행과 같은 것을 가리키면 하나만 둔다 — 관제소 PC 의 이름은 빈 글로 적으니 이름으로 적힌 쪽이 옛것이다."""
        conn = self.conn
        if table == "show":
            for r in conn.execute("SELECT o.key FROM show o JOIN show n ON n.pc='' AND n.target=o.target WHERE o.pc=?", (self.old,)).fetchall():
                conn.execute("DELETE FROM show WHERE key=?", (r[0],))
                self.out["dropped"].append(f"show {r[0]}")
        else:
            for r in conn.execute("SELECT o.id FROM pc_move o JOIN pc_move n ON n.pc='' AND n.issue_id=o.issue_id AND n.back_at='' WHERE o.pc=? AND o.back_at=''", (self.old,)).fetchall():
                conn.execute("UPDATE pc_move SET back_at=? WHERE id=?", (self.at, r[0]))
                self.out["dropped"].append(f"pc_move {r[0]}")

    def moves(self):
        """옮긴 장부의 글(`pc_move.more`)에 든 PC — 하던 워크트리가 있는 곳(`src`)과 거듭 답이 없던 곳(`skip`)."""
        n = 0
        for r in self.conn.execute("SELECT id, more FROM pc_move WHERE instr(more, '\"src\"') OR instr(more, '\"skip\"')").fetchall():
            try:
                d = json.loads(r["more"])
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            now = {**d, **({"src": self.flip(d["src"])} if isinstance(d.get("src"), str) else {}),
                   **({"skip": sorted(self.flip(x) for x in d["skip"])} if isinstance(d.get("skip"), list) else {})}
            if now != d:
                self.conn.execute("UPDATE pc_move SET more=? WHERE id=?", (json.dumps(now, ensure_ascii=False), r["id"]))
                n += 1
        self._count("pc_move.more", n)

    # -- 저장소의 자리 --

    def repos(self):
        """저장소의 자리(`executor_repo`)는 이름이 셋이다: `local`(관제소 PC), `pc:<이름>`(그 PC 가 집일 때 잰 선언), `<이름>`(그 PC 에만 따로 묶은 자리). `new` 의 행이 없는
        저장소는 관제소의 자리를 그대로 물려준다 — `local` 이 없으면 그 저장소가 화면과 명령에서 사라진다."""
        conn, names = self.conn, [r["name"] for r in self.conn.execute("PRAGMA table_info(executor_repo)")]
        have = {(r["executor_id"], r["repo_key"]): dict(r) for r in conn.execute("SELECT * FROM executor_repo")}
        put = f"INSERT OR REPLACE INTO executor_repo({', '.join(names)}) VALUES ({', '.join('?' * len(names))})"
        made, bound = [], []
        n = 0
        for key in sorted({k for _e, k in have}):
            was, mine = have.get(("local", key)), have.get((f"pc:{self.new}", key))
            own = (have.get((self.new, key)) or was or {}).get("local_path") or ""         # 따로 안 묶은 PC 는 관제소와 같은 자리다(`repos.launch_path`)
            if was is None and mine is None and not own:
                continue
            for e in ("local", f"pc:{self.new}"):
                conn.execute("DELETE FROM executor_repo WHERE executor_id=? AND repo_key=?", (e, key))
            now = dict(mine or was or dict.fromkeys(names, ""), executor_id="local", repo_key=key)
            if own and own != now["local_path"]:
                now.update(local_path=own, manifest_sha="", **({} if mine or was else {"trusted": 0, "manifest_ok": 0}))
            conn.execute(put, [now[c] for c in names])
            n += 1
            if mine is None:
                made.append(key)
            if was and key not in (self.undo.get("repos") or ()):
                conn.execute(put, [dict(was, executor_id=f"pc:{self.old}")[c] for c in names])
                if was["local_path"] != now["local_path"] and (self.old, key) not in have:
                    conn.execute(put, [{**dict.fromkeys(names, ""), "trusted": was["trusted"], "manifest_ok": 0, "executor_id": self.old, "repo_key": key,
                                        "local_path": was["local_path"]}[c] for c in names])
                    bound.append(key)
            if key in (self.undo.get("bound") or ()):
                conn.execute("DELETE FROM executor_repo WHERE executor_id=? AND repo_key=?", (self.new, key))
        self._count("executor_repo.executor_id", n)
        self.out["repos"] = made
        self.made.update({k: v for k, v in (("repos", made), ("bound", bound)) if v})

    # -- 일 --

    def work(self):
        """부탁의 PC(`payload.pc`)와 머지가 돈 집(`payload.home`). 글의 짜임은 `work._json` 그대로 둔다 — 부탁인지를 글 꼴로 가른다(`tracker._ASKED`)."""
        conn = self.conn
        top = conn.execute("SELECT MAX(created) FROM work").fetchone()
        young = _ago(top[0], YOUNG_DAYS) if top[0] else ""
        rows = conn.execute(
            "SELECT id, kind, state, created, payload, CASE WHEN instr(result, '\"pc\": ') THEN result ELSE '' END AS result FROM work WHERE kind='merge_local' AND payload<>'{}'"
            f" OR instr(payload, '\"pc\": ') OR kind IN ('launch','session','resume') AND created>=? AND state IN ({','.join('?' * len(OPEN))})", (young, *OPEN)).fetchall()
        for r in rows:
            try:
                p, res = json.loads(r["payload"]), json.loads(r["result"] or "{}")
            except ValueError:
                continue
            if not isinstance(p, dict) or not isinstance(res, dict):
                continue
            q, got = dict(p), dict(res)
            if res.get("pc") == self.new:
                got["pc"] = ""
            elif res.get("pc") == "" and p.get("pc") == mirror.LOOP:
                got["pc"] = self.old
            if r["kind"] == "merge_local":
                self._merge(q)
            elif p.get("turned"):                   # 앞의 뒤집기가 적은 것 — 그 PC 가 다시 관제소면 걷는다
                if p.get("at_pc") == self.new:
                    for k in (*p["turned"], "turned", "at_pc"):
                        q.pop(k, None)
            elif p.get("pc"):
                q["pc"] = {self.new: mirror.LOOP, mirror.LOOP: self.old}.get(p["pc"], p["pc"])
            elif r["kind"] in ("launch", "session", "resume") and r["state"] in OPEN and r["created"] >= young:
                self._own_launch(r, p, q)
            if q == p and got == res:
                continue
            conn.execute("UPDATE work SET payload=? WHERE id=?", (_json(q), r["id"]))
            if got != res:
                conn.execute("UPDATE work SET result=? WHERE id=?", (_json(got), r["id"]))
            self.out["work"].append(r["id"])

    def _merge(self, q):
        """집의 이름은 작업자에서 돈 것에만 있다(`merge_worker.run_local`). `old` 의 것이 되면 적어야 옛 집의 착지를 찾는다(`merge_worker.landed_by`)."""
        home = self.flip(q.pop("home", ""))
        if home:
            q["home"] = home

    def _own_launch(self, r, p, q):
        """`old` 가 관제소일 때 스스로 띄우다 끝을 못 적은 것. 그 PC 의 장부에는 없어 산 목록이 말한다. 이어 띄우기는 이름이 없어 못 찾으니 자기 다리의 것으로 적어
        「모른다」로 끝나게 한다. `turned` 는 정산도 읽는다(`errand._settle_one`): 이 일은 어느 장부에도 없으니 「모르는 번호」라는 답이 안 했다는 말이 아니다."""
        import dispatch             # 함수 안 — 관제소의 모듈을 많이 싣는다
        q["pc"] = mirror.LOOP if r["kind"] == "resume" else self.old
        added = ["pc"]
        if not p.get("ask"):
            q["ask"] = dispatch.ask_of(r["id"], p)
            added.append("ask")
        q.update(turned=added, at_pc=self.old)

    # -- 기다림과 설정 --

    def waits(self):
        """다른 PC 를 기다리며 맡겨 둔 것(`farwait`). 빈 PC 는 「모른다」이기도 해, 관제소 PC 로 옮긴 이슈의 것만 `old` 로 바꾼다."""
        n = 0
        for r in self.conn.execute("SELECT id, issue_id, detail FROM session_event WHERE kind=? AND detail<>'{}'", (tracker.PC_WAIT_EV,)).fetchall():
            try:
                d = json.loads(r["detail"])
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            pc = d.get("pc") or ""
            if not pc and d.get("was") != self.old:
                last = self.conn.execute("SELECT to_pc FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY id DESC LIMIT 1", (r["issue_id"],)).fetchone()
                if last is None or last[0] != self.old:         # 장부는 위에서 이미 뒤집었다
                    continue
            to = self.flip(pc)
            if to == pc:
                continue
            was = {} if d.get("was", to) == to and "was" in d else {"was": d.get("was", pc)}       # 되돌아올 때 「모른다」와 관제소 PC 를 가른다
            d = {**({"pc": to} if to else {}), **{k: v for k, v in d.items() if k not in ("pc", "was")}, **was}
            self.conn.execute("UPDATE session_event SET detail=? WHERE id=?", (json.dumps(d, ensure_ascii=False), r["id"]))
            n += 1
        self._count("session_event.detail", n)

    def settings(self):
        """값에 저장소의 집이 든 설정."""
        import merge_worker         # 함수 안 — 관제소의 모듈을 많이 싣는다
        import repohome
        flip, n = self.flip, 0

        def ends(d):
            return {**d, "from": [flip(x) for x in d["from"]], "to": flip(d["to"])}
        heads = ((merge_worker.UNPUSHED, lambda d: {**d, "home": flip(d["home"])}), (merge_worker.TAKEN, ends), (merge_worker.FOUND, ends),
                 (repohome.STUCK, lambda d: {**d, "pc": flip(d["pc"]), **({"whys": {flip(k): v for k, v in d["whys"].items()}} if d.get("whys") else {})}))
        for head, change in heads:
            for key, value in self.conn.execute("SELECT key, value FROM setting WHERE substr(key, 1, ?)=?", (len(head), head)).fetchall():
                try:
                    was = json.loads(value)
                    now = change(was)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.out["notes"].append(f"설정 {key} 를 못 읽어 그대로 두었다")
                    continue
                if now != was:
                    self.conn.execute("UPDATE setting SET value=? WHERE key=?", (json.dumps(now, ensure_ascii=False), key))
                    n += 1
        self._count("setting.value", n)
        left = f"{repohome.LEFT}{self.new}."
        for (key,) in self.conn.execute("SELECT key FROM setting WHERE substr(key, 1, ?)=? ORDER BY key", (len(left), left)).fetchall():
            self.out["notes"].append(f"{self.new} 가 돌아온 뒤 {key[len(left):]} 의 기준 브랜치를 아직 안 맞췄다 — 새 관제소에서 손으로 견준다")

    def keep(self):
        """되돌아올 때 쓸 것. 처음으로 돌아왔고 남길 것이 없으면 행도 없다."""
        now = {"from": self.old, "to": self.new, "at": self.at, "rows": self.rows, "made": self.made}
        if self.rows or self.made:
            self.conn.execute(tracker._SETTING_PUT, (KEPT, json.dumps(now, ensure_ascii=False), self.at))
        else:
            self.conn.execute("DELETE FROM setting WHERE key=?", (KEPT,))


def _json(d):
    return json.dumps(d, ensure_ascii=False, default=str)


def _ago(at, days):
    try:
        return (datetime.datetime.fromisoformat(at) - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    except ValueError:
        return at


def _seats(conn):
    """관제소 PC 의 자리 0 은 「전체 상한만 따른다」다. 작업자의 0 은 「안 받는다」라 그 상한을 수로 적는다 — 두 동시 상한의 높음 값이다."""
    import defaults
    import pace
    return sum(pace.scale("high", defaults.get(conn, key), pace.typed(conn, kind)) for kind, key in pace.KINDS.items())


# ── 격리 ────────────────────────────────────────────────────────────────────

def quarantined(conn):
    """아직 못 돌아온 작업자에 남은 옛 세션 → `{PC: [{"sid", "bg", "issue"}]}` — 새 관제소가 `quarantine.add(PC, 행들, target=그 PC 의 ssh)` 로 격리 파일을 짓는 재료다. 옮긴
    장부의 지금 행(`back_at` 이 빈 것)이 말한다: 세션 행의 `moved_at` 은 돌아온 뒤에도 남는다. 집만 넘겨주고 끊긴 PC 는 빈 목록으로 든다 — 돌아와 새 집을 듣기 앞에
    허가를 받으면 안 된다. 번호 없는 줄은 이슈마다 하나씩 든다: 떴는지 모르는 띄우기를 이름의 이슈 번호로 찾는 줄이다(`pcmove.mark`). 관제소 PC, 등록에서 지운 PC, 세션이 모두 끝난
    것을 보고 뺀 PC(`tracker.pcs_left`)의 그 앞의 것은 안 든다. `turn` 앞이든 뒤든 답이 맞다."""
    import repohome
    far = {r["name"] for r in pcs.rows(conn) if r["ssh"] != "local"}
    out, left = {}, tracker.pcs_left(conn)
    for r in conn.execute("SELECT m.pc, m.issue_id, m.done_at, s.claude_sid, s.bg_id FROM pc_move m LEFT JOIN issue_session s ON s.issue_id=m.issue_id AND s.pc=m.pc"
                          " AND s.moved_at<>'' WHERE m.back_at='' AND m.done_at<>'' ORDER BY m.pc, m.issue_id, s.id"):
        if r["pc"] in far and r["done_at"] > left.get(r["pc"], ""):
            rows = out.setdefault(r["pc"], [])
            for sid, bg in (("", ""), (r["claude_sid"] or "", r["bg_id"] or "")):
                if r["issue_id"] and (row := {"sid": sid, "bg": bg, "issue": r["issue_id"]}) not in rows:
                    rows.append(row)
    for (key,) in conn.execute("SELECT key FROM setting WHERE substr(key, 1, ?)=? ORDER BY key", (len(repohome.LEFT), repohome.LEFT)):
        pc = key[len(repohome.LEFT):].partition(".")[0]
        if pc in far:
            out.setdefault(pc, [])
    return out


# ── 묵은 사본 ────────────────────────────────────────────────────────────────

def skip(conn, minutes):
    """사본 뒤에 죽은 관제소가 냈을 번호를 건너뛴다. `minutes` 는 사본이 묵은 분이다. 한 트랜잭션이고, 부를 때마다 또 건너뛰니 한 번만 부른다.

    `AUTOINCREMENT` 표는 모두 — 행이 한 번도 없던 표도 — 다음 번호를 `STEP` 이상 올린다. 팀에 드는 관제소의 개인 번호는 늘 팀 번호대의 위라(`teamrange`) 올려도 팀의
    번호가 되지 않는다. 보낼 칸(`sync_outbox`)의 줄 번호도 올린다: 보내는 이름에 그 번호가 들어, 같은 번호에 다른 내용이면 서버가 거절한다. 결정의 보이는 번호
    (`<이슈>.<차례>`)는 이슈마다 세므로 닫지 않은 이슈와 최근에 닫은 이슈에 바닥(`tracker.SEQ_FLOOR`)을 적는다. 결정이 없던 이슈에도 적는다 — 처음 것이 사라졌을 수 있다.

    → `{"step", "tables": {표: 다음 번호}, "floors": 바닥을 적은 이슈 수, "short": [사이트의 이슈 상한에 걸려 덜 올린 표]}`"""
    import config
    import teamrange
    minutes = max(0.0, float(minutes))
    step = STEP + (int(minutes) * STEP_MIN if minutes > STALE_MIN else 0)
    if conn.in_transaction:
        raise Refused("열린 트랜잭션 안에서는 안 건너뛴다")
    out = {"step": step, "tables": {}, "floors": 0, "short": []}
    conn.execute("BEGIN IMMEDIATE")
    try:
        joined, now = teamrange.joined(conn), tracker._now()
        seqs = dict(conn.execute("SELECT name, COALESCE(seq, 0) FROM sqlite_sequence").fetchall())
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND instr(upper(sql), 'AUTOINCREMENT') ORDER BY name").fetchall():
            to = int(seqs.get(table, 0)) + step
            if joined and table in teamrange.CEILINGS:
                to = max(to, teamrange.CEILINGS[table] + step)
            if table == "issue" and (top := config.issue_id_ceiling()) and to > top - 1:
                to = max(int(seqs.get(table, 0)), top - 1)          # 상한에 닿으면 새 이슈를 못 만든다
                out["short"].append(table)
            tracker.bump_next_id(conn, table, to + 1, commit=False)
            out["tables"][table] = to + 1
        newest = conn.execute("SELECT MAX(updated) FROM issue").fetchone()[0] or now
        gap = SEQ_STEP * (2 if minutes > STALE_MIN else 1)
        rows = conn.execute("SELECT i.id, COALESCE((SELECT MAX(seq) FROM issue_decision d WHERE d.issue_id=i.id), 0),"
                            " COALESCE((SELECT CAST(value AS INTEGER) FROM setting WHERE key=?||i.id), 0) FROM issue i WHERE i.state<>'done' OR i.updated>=?",
                            (tracker.SEQ_FLOOR, _ago(newest, YOUNG_DAYS))).fetchall()
        for iid, seq, floor in rows:
            if teamrange.is_team_id(conn, "issue", iid):
                seq = max(seq, 1000)                # 못 닿을 때의 임시 결정은 1001 부터 센다(`tracker.add_decision`)
            conn.execute(tracker._SETTING_PUT, (f"{tracker.SEQ_FLOOR}{iid}", str(max(seq, floor) + gap), now))
        out["floors"] = len(rows)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return out


def adopt(conn, pc, rows, before=None):
    """사본에 없는 산 세션을 그 이슈의 회차로 적는다 → `(적은 것, 못 묶은 것)`. `rows` 는 그 PC 의 산 목록(`mirror.live(pc).rows`)이고 None 이면 못 읽은 것이라 `Refused` 다.
    `pc` 는 PC 의 이름이고 관제소 PC 면 이름이든 빈 글이든 된다. 여러 번 불러도 한 번이다. 회차의 차례는 선 때로 서므로 그 뒤에 뜬 회차가 있으면 다음 회차의 자리는
    그쪽이다. 선 때를 모르는 세션은 `before`(그 전에 선 것이 분명한 때)로, 안 주면 지금으로 적는다.

    이슈는 세션 이름의 머리 `#N` 에서만 읽고, 팀으로 올린 이슈면 새 번호에 적는다. 닫힌 이슈에도 적고 상태는 안 바꾼다. 세션 번호나 발사 번호로 벌써 행이 있는 세션은 어느 이슈의 것이든 안 건드린다. 사람의
    터미널 세션, 예비 프로세스, 발사 원장에 있는 이슈 없는 세션(배치)은 말하지 않는다.

    적은 것 `[{"issue", "bg", "sid", "name", "row"}]`, 못 묶은 것 `[{"bg", "sid", "name", "why"}]`."""
    import teampromote
    if rows is None:
        raise Refused(f"{pc or '관제소 PC'} 의 산 목록을 못 읽었다")
    at = "" if pc in ("", hub_name(conn)) else pc
    if at and pcs.get(conn, at) is None:
        raise Refused(f"등록 안 된 PC 다: {at}")
    done, left = [], []
    for r in sorted(rows, key=lambda r: r.get("started_at") or 0):
        sid, bg, name = r.get("sid") or "", r.get("bg") or "", r.get("name") or ""
        if r.get("kind") == "interactive" or r.get("spare") or not (bg or sid):
            continue
        if conn.execute("SELECT 1 FROM issue_session WHERE bg_id<>'' AND bg_id=? OR claude_sid<>'' AND claude_sid=? LIMIT 1", (bg, sid)).fetchone():
            continue

        def no(why):
            left.append({"bg": bg, "sid": sid, "name": name, "why": why})
        m = _NAME.match(name)
        if m is None:
            if not conn.execute("SELECT 1 FROM bg_launch WHERE bg_id=?", (bg,)).fetchone():
                no("이름에 이슈 번호가 없다")
            continue
        iid = int(m[1])
        if not _BG.fullmatch(bg):
            no("발사 번호가 없다")
            continue
        iid = teampromote.promoted_to(conn, iid) or iid
        if tracker.get(conn, iid) is None:
            no(f"이슈 #{iid} 가 이 사본에 없다")
            continue
        last = conn.execute("SELECT * FROM issue_session WHERE issue_id=? AND origin='launch' ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
        keep = {k: last[k] for k in ("auto_next", "ctx_max", "model", "effort", "skip_perms", "notify")} if last else {}
        born = (r.get("started_at") or 0) / 1000 or before or 0
        tracker.bg_launch_add(conn, bg, via=name, pc=at)
        row = tracker.add_session(conn, iid, name, sid, bg, auto=True, user=last["user_id"] if last else None, pc=at, once=True,
                                  at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(born)) if born else "", **keep)
        done.append({"issue": iid, "bg": bg, "sid": sid, "name": name, "row": row})
    return done, left
