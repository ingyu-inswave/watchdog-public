"""새 이슈의 세션을 띄울 PC 고르기(이슈 #20676 판 7, 설계 5.3절).

부르는 자리는 `sessguard.launch_spot` 하나다 — 가드, 미리 보기, 발사가 모두 거기를 지나므로 같은 표본에서 같은 답을 듣는다. 앞 회차가 있는 이슈는
고르지 않고 그 PC 의 자리만 묻는다(`full`). 세션을 안 받게 된 관제소 PC 에서 돈 것만 다시 고른다(`stays`). 사람이 고른 이슈는 여기 오지 않고, 다른 PC 가 없으면 이 모듈을 싣지도 않는다.

- **후보**는 관제소 PC 와 「세션까지」 받는 작업자 가운데 그 저장소에서 세션을 띄울 수 있는 곳이다(`Facts.takes`). 폴더가 있는데 지금만 못 받는 작업자
  (닿지 않는다, 빼 두었다, 전원·사내망·닫음, 갖출 것이 모자라거나 모른다)는 「안 받는 곳」이 아니라 기다릴 곳이다.
- **자리**는 산 세션이 `session_slots` 보다 적은 것이다(`Facts.shut`). 관제소 PC 의 0 은 「전체 상한만 따른다」이고 작업자의 0 은 「안 받는다」다.
- **차례**는 과부하가 아니고 메모리가 넉넉한 곳, 늘 켜 둔 곳, 그다음 설정 `launch.pc_order` 다. 바쁜 것은 뒤로 밀릴 뿐 발사를 안 세운다. 부하는 5분
  평균이라 막 뜬 세션을 모른다. 그래서 5분 안에 선 세션을 코어 하나씩으로 얹는다 — 안 얹으면 잇따라 띄우는 이슈가 모두 같은 PC 로 간다.
- 후보가 모두 찼거나 잠깐 못 받는 것뿐이면 `hold` 가 선다. 저절로 띄우는 길은 실패로 세지 않고 다음 차례를 기다린다(`sessguard.waits`).
- **계정**에 여유가 있는 곳을 먼저 고른다(`Facts.spent`). 여유를 모르는 곳은 있는 것으로 친다.
- API 모델 이슈, 이슈 조정자, 조수, 저장소 없는 일은 늘 관제소 PC 이고 자리도 안 본다(`_pinned`).
- **세션을 안 받는 관제소 PC**(`hub_only`)면 API 모델 이슈만 그렇다. 나머지는 세션 PC 가운데서 고르고, 이슈 없는 세션은 `session_pc` 가,
  짧은 Claude 호출(`-p`)은 `short_pcs` 가 고른다."""
import datetime
import functools
import os
import time

import defaults
import driver
import owner
import pace
import pcready
import pcs
import repo_state
import repos
import secretary_ledger
import sessguard
import tracker

FRESH_S = 300               # 5분 부하가 아직 다 못 센 세션
HUB = ""                    # 관제소 PC — `sessguard.Spot.pc` 와 같은 표기
FULL = "자리가 남은 PC 가 없어" + sessguard.WAIT_TAIL


def leaving(row):
    """빼는 중인 PC 인가 — 새 세션을 안 받는다. 칸이 아직 없는 행이면 아니다."""
    return bool(row.get("leaving"))


PLANTED = "pc.hub_planted"      # 관제소 PC 의 행을 옮겨 심었다 — 그 뒤의 「무거운 실행만」은 사람이 고른 것이다


def plant_local(conn, now):
    """관제소 PC 의 행을 「세션까지」로 옮겨 심는다 — 세션을 받는 첫 작업자를 저장하기 **바로 앞에** 부른다. 커밋하지 않으니 그 저장(`pcs.add`·`pcs.update`)과
    한 트랜잭션에 들고, 저장이 지면 함께 되돌아간다. 세션은 늘 관제소 PC 에서 떴는데 행은 처음 값 「무거운 실행만」으로 서 있다.

    한 번만 한다: 이미 심었거나 세션을 받는 작업자가 벌써 있으면 아무것도 안 한다. 이미 「세션까지」면 심었다는 표지만 선다. 관제소 PC 의 행이 없으면
    표지도 안 세운다 — 뒤에 처음 값으로 등록한 행이 사람이 고른 것으로 읽힌다."""
    rows = pcs.rows(conn)
    if tracker.setting_get(conn, PLANTED) or any(r["ssh"] != "local" and r["jobs"] == "session" for r in rows) or not any(r["ssh"] == "local" for r in rows):
        return
    conn.execute("UPDATE pc SET jobs='session', updated=? WHERE ssh='local' AND jobs<>'session'", (pcs._stamp(now),))
    conn.execute("INSERT INTO setting(key, value, updated) VALUES (?, '1', ?)", (PLANTED, pcs._stamp(now)))


def _hub_runs(conn, hub):
    """관제소 PC 의 행 `hub` 이 세션을 안 받나 — 옮겨 심기 앞의 「무거운 실행만」은 처음 값이지 고른 값이 아니다."""
    return hub is not None and hub["jobs"] != "session" and bool(tracker.setting_get(conn, PLANTED))


def others():
    """세션을 받는 작업자가 등록돼 있을 수 있나 — 파일만 보고 SQL 이 없다. 못 훑으면 있다고 본다."""
    import pclink               # 함수 안 — 다리의 모듈이라 고르기만 할 때는 안 싣는다
    try:
        return pclink.wants_any() or sessguard.has_far()
    except sessguard.RegistryError:
        return True


def hub_only(conn):
    """세션을 안 받는 관제소 PC 인가 — 이 PC 의 행이 「무거운 실행만」이고 세션을 받는 작업자가 있다. 저장소 없는 일, 조수, 조정자, 자리가 `console` 인 세션
    배치, 짧은 Claude 호출이 이 하나로 자리를 정한다. 다른 PC 가 없으면 SQL 이 없다."""
    if owner.worker() or not others():
        return False
    table = pcs.rows(conn)
    return bool(_takers(table)) and _hub_runs(conn, next((r for r in table if r["ssh"] == "local"), None))


def _takers(rows):
    """등록 행들 가운데 세션을 받는 작업자. 지금 받을 수 있는지는 `Facts.takes` 가 본다."""
    return [r for r in rows if r["ssh"] != "local" and r["jobs"] == "session" and r["session_slots"] and not leaving(r)]


_LATE = {"power": "전원에 안 꽂혀", "net": "사내망 밖이라", "closed": "제 쪽에서 닫혀 있어",      # `pcs.reasons` 가운데 세션에도 듣는 것
         "cap_day": "오늘 트래픽 한도를 넘어", "cap_hour": "1시간 트래픽 한도를 넘어"}      # 작업자만이다 — 관제소 PC 의 세션은 넘어도 뜬다


class Facts:
    """고르기가 읽는 PC 들의 형편 — 이슈 여럿을 한꺼번에 물을 때 하나를 나눠 쓴다. `far` 가 비었으면 더 읽은 것이 없다."""

    def __init__(self, conn, rows=None):
        self.conn, self.now, table = conn, time.time(), pcs.rows(conn)
        self.far = {r["name"]: r for r in _takers(table)}
        self.off = {r["name"] for r in table if r["ssh"] != "local" and pcs.is_off(r, self.now)}
        self.alone = False              # `hub_only` 의 답. `hub_runs` 는 부르는 쪽이 이 물음만을 위해 바꿀 수 있다
        self.hub, self.hub_runs, self.order, self.rows, self.seen = None, False, "", (), set()
        self.opened = set()             # 닿지 않아도 닿는 것으로 칠 PC(`opens`)
        self.board, self.samples, self._live, self._takes, self._late, self._spent, self.sent = {}, {}, {}, {}, {}, {}, {}
        self._claude = {}
        if not self.far:
            return
        self.hub = next((r for r in table if r["ssh"] == "local"), None)
        self.hub_runs = self.alone = _hub_runs(conn, self.hub)
        self.order = defaults.get(conn, "launch.pc_order")
        state = pcs.read_state() or {}
        fresh = self.now - (state.get("ts") or 0) <= pcs.STATE_FRESH_S
        self.board = {p["name"]: p for p in state.get("pcs") or () if fresh and p.get("name")}
        self.samples = {name: p.get("sample") or {} for name, p in self.board.items()}
        self.rows = sessguard.registry_rows() if rows is None else rows
        self.seen = {r["bg"] for r in self.rows}

    def claude(self, iid=None):
        """이슈 `iid` 의 세션이 Claude 로 뜨나. 구동기를 하나만 켰으면 이슈와 상관없어 한 번만 묻는다. 이슈 없는 물음은 부르는 쪽이 준 모델
        (`driver.choosing`)을 따르므로 기억하지 않는다."""
        key = iid if self._by_model else None
        if key is None and self._by_model:
            return driver.launches_claude(self.conn)
        if key not in self._claude:
            self._claude[key] = driver.launches_claude(self.conn, key)
        return self._claude[key]

    @functools.cached_property
    def _by_model(self):
        return driver.by_model(self.conn)

    def row(self, pc):
        return self.far.get(pc) or self.hub or {"name": "", "on_mode": "always", "rank": 1000, "session_slots": 0}

    def sample(self, pc):
        got = self.samples.get(self.row(pc)["name"]) or {}
        if pc != HUB or got or self.hub:
            return got
        try:                        # 관제소 PC 를 등록하지 않은 관제소는 표본이 없다
            cores = os.cpu_count() or 1
            return {"nproc": cores, "load5_core": os.getloadavg()[1] / cores}
        except OSError:
            return {}

    def live(self, pc):
        """그 PC 의 산 세션 → (수, 그 가운데 `FRESH_S` 안에 선 것). 사람의 터미널 세션과 예비 프로세스는 안 센다. 방금 띄워 아직 산 목록에 없는 것은 센다."""
        if pc not in self._live:
            mine = [r for r in self.rows if (r.get("pc") or "") == pc and r.get("kind") != "interactive" and not r.get("spare")]
            since = (datetime.datetime.now() - datetime.timedelta(seconds=sessguard.SEEN_SEC)).isoformat(timespec="seconds")
            sent = {r["bg_id"] for r in tracker.sessions_started_on(self.conn, pc, since)} - self.seen - {""}
            new = sum(1 for r in mine if (r.get("started_at") or 0) / 1000 > self.now - FRESH_S)
            self._live[pc], self.sent[pc] = (len(mine) + len(sent), new + len(sent)), sent
        return self._live[pc]

    def takes(self, pc, key):
        """그 저장소의 세션을 `pc` 에 띄울 수 있나 → 띄울 수 있으면 "", 기다리면 될 까닭, 안 되면 None."""
        if (pc, key) not in self._takes:
            self._takes[pc, key] = self._ask(pc, key)
        return self._takes[pc, key]

    def _ask(self, pc, key):
        try:
            repos.launch_path(self.conn, key, executor_id=pc or "local", make=False)
        except repos.FarUnready as e:       # 폴더가 있는지 아직 모른다 — 갖출 것을 본 기록이 그 저장소가 없다고 하는 곳만 안 기다린다
            st = pcready.state(pc)
            return (self.late(pc) or e.why) if st["ok"] or st["at"] is None or key in st["repos"] or key == repos.NO_REPO else None
        except repos.NoLaunchRepo:
            return None
        if pc == HUB:
            return None if self.hub_runs else ""
        return self.late(pc) or _unready(pc, key)

    def late(self, pc):
        """작업자 `pc` 가 지금만 새 세션을 못 받는 까닭, 아니면 빈 글. 전원과 사내망은 `pcs.reasons` 가 가른다. 표본이 없는 것은 까닭이 아니지만, 그 둘을 따지는
        PC 면 지켜졌는지 모르는 것이라 기다린다."""
        if pc not in self._late:
            self._late[pc] = self._look(pc)
        return self._late[pc]

    def _look(self, pc):
        row, seen = self.far[pc], self.board.get(pc) or {}
        if pc in self.off:
            return _aside(pc)
        if pc not in self.opened and sessguard.away_why(pc):
            return sessguard.wait_why(pc)
        codes = {r["code"] for r in pcs.reasons(row, {"last_ok_at": None, **seen, "kind": seen.get("kind") or "ok"} if seen else None, self.now)}
        if why := next((text for code, text in _LATE.items() if code in codes), ""):
            return f"{repo_state.josa(pc, '이', '가')} {why}{sessguard.WAIT_TAIL}"
        if (row["only_on_power"] or row["only_on_net"]) and not (self.sample(pc) and (seen.get("kind") or "ok") == "ok"):
            return f"{pc} 의 전원과 망을 아직 못 재{sessguard.WAIT_TAIL}"
        return ""

    def shut(self, pc):
        """`pc` 에 새 세션의 자리가 없나. 계정의 여유는 따로 본다(`spent`)."""
        slots = self.row(pc)["session_slots"]
        return bool(slots or pc != HUB) and self.live(pc)[0] >= slots

    def spent(self, pc):
        """`pc` 가 쓰는 계정에 여유가 없나. 모르면 아니라고 친다. 여기서는 다른 곳을 먼저 고르게만 하고, 모두 그러면 `launchgate.acct_block` 이 저절로 가는
        발사만 세운다 — 사람이 누른 것은 뜬다."""
        if pc not in self._spent:
            import launchgate           # 함수 안 — 다른 PC 가 있을 때만 쓴다
            self._spent[pc] = launchgate.room_state(self.conn, pc=pc).state == "full"
        return self._spent[pc]

    def hot(self, pc):
        """맨 뒤로 미룰 PC 인가 — 과부하이거나 메모리가 모자라다."""
        return pcs.overloaded(self.sample(pc)) or self.tight(pc)

    def tight(self, pc):
        """메모리가 모자란 것이 보이나. 못 잰 작업자는 아니라고 친다 — 부하도 못 재 어차피 뒤에 선다."""
        s = self.sample(pc)
        return pace.sample_tight(s) if s.get("mem_avail_pct") is not None else pc == HUB and pace.mem_tight()

    def load(self, pc):
        """코어마다의 부하에 갓 선 세션을 얹은 값, 못 쟀으면 None."""
        s = self.sample(pc)
        got = s.get("load5_core")
        return got + self.live(pc)[1] / (s.get("nproc") or 1) if isinstance(got, (int, float)) else None

    def turn(self, pc):
        """고르는 차례의 열쇠 — 작을수록 먼저다. 부하를 못 잰 곳은 잰 곳 뒤이고 세션이 적은 곳부터다."""
        row, load = self.row(pc), self.load(pc)
        by = (row["rank"],) if self.order == "rank" else (load is None, self.live(pc)[0] if load is None else load)
        return self.hot(pc), row["on_mode"] != "always", *by, row["name"], pc

    def reason(self, pc, room):
        """`room` 가운데 `pc` 인 까닭 — 순위나 부하로는 더 앞인 곳이 있으면 무엇이 그보다 먼저였나를 말한다."""
        mine = self.turn(pc)
        over = next((t for t in map(self.turn, room) if t[2:] < mine[2:]), None)
        if over:
            return "늘 켜 두는 PC 다" if over[0] == mine[0] else "메모리가 넉넉하다" if self.tight(over[-1]) else "덜 바쁘다"
        return "순위가 앞이다" if self.order == "rank" else "덜 바쁘다"


def _aside(pc):
    return f"{repo_state.josa(pc, '을', '를')} 빼 두어{sessguard.WAIT_TAIL}"


def _unready(pc, key):
    """폴더가 있는 작업자 `pc` 가 갖출 것이 모자라 못 받는 까닭, 갖췄으면 빈 글. 사람이 고쳐야 풀리는 것이면 그렇게 말한다. 두 꼴은 `farwait.tell` 이 되읽는다."""
    good, why = pcready.takes(pc, key)
    if good:
        return ""
    if fix := next((i["text"] for i in lacks(pc, key).values() if i["level"] == "block"), ""):
        return f"{pc} 에 갖출 것이 모자라({fix}) 사람이 고칠 때까지{sessguard.WAIT_TAIL}"
    return f"{pc} 의 갖출 것을 다시 확인할 때까지({why}){sessguard.WAIT_TAIL}"


NO_RECORD = "record:unknown"


def lacks(pc, key=None):
    """작업자 `pc` 에 지금 모자란 것 → {이름표: 항목}. 저장소 `key` 의 것도 든다(None 이면 모든 저장소의 것). 이름표는 글 속의 수가 바뀌어도 그대로다. 본 기록이
    없거나 묵었으면 그것 하나다."""
    st = pcready.state(pc)
    if not st["known"]:
        return {NO_RECORD: {"level": "unknown", "text": st["why"]}}
    items = [("", i) for i in pcready.missing(st)]
    items += [(f"{k}/", i) for k, repo in st["repos"].items() if key in (None, k) for i in repo["items"] if i["level"] in ("block", "unknown")]
    return {f"{head}{i['key']}:{i['level']}": i for head, i in items}


def _pinned(conn, iid, f, key, tags):
    """늘 관제소 PC 에서 도는 이슈인가. `tags` 는 이미 읽은 태그 글이다(None 이면 읽는다)."""
    if not f.claude(iid) or key == "":
        return True
    if f.alone:
        return False
    return key == repos.NO_REPO or _treeless(conn, iid, tags)


def _treeless(conn, iid, tags):
    """워크트리를 안 만드는 이슈인가 — 이슈 조정자와 조수다."""
    tags = (tracker.get(conn, iid) or {}).get("tags") if tags is None else tags
    return tracker.has_coord_tag(tags) or not {secretary_ledger.TAG, secretary_ledger.TEMP_TAG}.isdisjoint((tags or "").split(","))


STAYS = "앞 회차의 워크트리가 관제소 PC 에 있다"


def stays(conn, iid, f, key, tags, chat):
    """앞 회차가 관제소 PC 에서 돈 이슈를 거기서 잇는 까닭 — 새로 골라도 되면 빈 글이다. 고르지 않는 관제소면(관제소 PC 가 세션을 받는다, API 모델이다, 저장소를 안 정했다)
    None. 저장소 이슈는 커밋 안 한 변경이 거기 있어 잇는다. 사람이 고르면 다른 PC 로 간다. `chat()` 은 일반 대화인가다."""
    key = repos.repo_key_for(conn, iid) if key is None else key
    if not f.alone or not f.claude(iid) or key == "":
        return None
    return "" if key == repos.NO_REPO or _treeless(conn, iid, tags) or chat() else STAYS


def pick(conn, iid, repo=None, *, rows=None, facts=None, tags=None):
    """앞 회차가 없는 이슈 `iid` 의 세션이 뜰 자리 → `sessguard.Spot`. `repo` 는 저장소 키(안 주면 이슈의 것), `rows` 는 이미 읽은 산 등록부 행,
    `facts` 는 이미 읽은 형편, `tags` 는 이미 읽은 태그 글이다. 한 이슈를 물을 때마다 자리와 부하를 새로 센다."""
    if owner.worker():
        return sessguard.Spot()
    f = facts or Facts(conn, rows)
    if not f.far:
        return sessguard.Spot()
    key = repos.repo_key_for(conn, iid) if repo is None else repo
    if _pinned(conn, iid, f, key, tags):
        return sessguard.Spot()
    return _spot(f, key, lambda: not (_treeless(conn, iid, tags) or sessguard.talk(conn, iid)))


def session_pc(conn, key):
    """이슈 없는 세션이 저장소 `key`(「저장소 없음」도)로 뜰 자리 → `sessguard.Spot`. 관제소 PC 가 세션을 받으면 늘 거기다(빈 `Spot`). 자리가 다 찬 것은 기다리지 않는다 —
    배치는 제 때에 뜬다."""
    if not hub_only(conn):
        return sessguard.Spot()
    f = Facts(conn)
    if not f.claude():
        return sessguard.Spot()
    spot = _spot(f, key)
    return spot._replace(hold="") if spot.hold == FULL else spot


def opens(conn, key, shut):
    """`shut(pc)`(부탁의 길만 잠깐 닫혔다)인 작업자 가운데 그 길만 열리면 `key` 의 세션을 받을 곳이 있나. 빼 두었거나 갖출 것이 모자란 곳은 아니다."""
    f = Facts(conn)
    f.opened = {pc for pc in f.far if shut(pc)}
    return any(f.takes(pc, key) == "" for pc in f.opened)


def short_pcs(conn, key=None):
    """짧은 Claude 호출(`-p`)이 돌 세션 PC 들을 고르는 차례대로 → `(이름들, 하나도 없는 까닭)`. 관제소 PC 가 세션을 받으면 None 이다 — 지금처럼 여기서 돈다. `key` 는
    그 PC 에 있어야 할 저장소(「저장소 없음」이면 중립 폴더의 신뢰)이고, 폴더를 안 읽는 호출은 안 준다. 자리는 안 센다: 한 턴이면 끝난다. 앞의 PC 가 안 했다는 것을
    알 때(`errand.Refused`)만 다음으로 간다."""
    if not hub_only(conn):
        return None
    f = Facts(conn)
    if not f.claude():
        return None
    said = {pc: (f.late(pc) or _lacking(pc)) if key is None else f.takes(pc, key) for pc in f.far}
    able = sorted((pc for pc, why in said.items() if why == ""), key=lambda pc: (f.spent(pc), *f.turn(pc)))
    if able:
        return able, ""
    late = next(filter(None, said.values()), "")
    return [], late.removesuffix(sessguard.WAIT_TAIL) + " 지금은 돌릴 곳이 없다" if late else f"세션을 받는 PC 가운데 {key} 저장소가 있는 곳이 없다"


def _lacking(pc):
    """작업자 `pc` 가 갖출 것이 모자란 까닭, 갖췄으면 빈 글. 저장소는 안 본다."""
    if pcready.ok(pc):
        return ""
    st = pcready.state(pc)
    return f"{pc} 에 갖출 것이 모자라({st['why'] or next((i['text'] for i in pcready.missing(st)), '까닭을 모른다')}){sessguard.WAIT_TAIL}"


def _spot(f, key, asks=lambda: False):
    """형편 `f` 에서 저장소 `key` 의 새 세션이 뜰 자리. `asks()` 는 사람이 PC 를 고르는 칸이 있는 이슈인가다 — 대화, 조수, 조정자, 배치에는 없다."""
    said = {pc: f.takes(pc, key) for pc in (HUB, *f.far)}
    able = [pc for pc, why in said.items() if why == ""]
    if not able:
        # 사람이 누르면 뜰 수 있는 곳, 닿지 않는 곳, 빼 둔 곳 차례로 댄다
        late = min(((pcs.is_off(f.far[pc], f.now), bool(sessguard.away_why(pc)), i, pc) for i, (pc, why) in enumerate(said.items()) if why), default=None)
        if late is None:                        # 관제소 PC 가 제 까닭으로 거절한다. 세션을 안 받는 PC 면 폴더가 있어도 저절로는 안 띄운다
            if not f.alone:
                return sessguard.Spot(HUB)
            none = f"세션을 받는 PC 가운데 {key} 저장소가 있는 곳이 없"
            if asks():
                return sessguard.FirmSpot(HUB, "", f"{none}어, 그 PC 에 저장소를 놓거나 관제소 PC 를 고를 때까지{sessguard.WAIT_TAIL}")
            return sessguard.Spot(HUB, f"{none}다", f"{none}어{sessguard.WAIT_TAIL}")
        if late[0]:
            return (sessguard.FirmSpot if f.alone else sessguard.Spot)(HUB, "", said[late[-1]])
        return sessguard.Spot(late[-1], "", said[late[-1]])
    room = [pc for pc in able if not f.shut(pc)]
    paid = [pc for pc in room or able if not f.spent(pc)] or room or able
    best = min(paid, key=f.turn)
    if not room:
        return sessguard.Spot(best, "자리가 다 찼다 · 그 가운데 " + f.reason(best, able), FULL)
    if len(able) == 1:
        return sessguard.Spot(best, "받는 PC 가 여기뿐이다")
    if len(paid) < len(room) and best != min(room, key=f.turn):
        return sessguard.Spot(best, "계정에 여유가 있다")
    return sessguard.Spot(best, f.reason(best, room))


def full(conn, iid, pc, f, own, *, repo=None, tags=None):
    """앞 회차가 돈 `pc` 를 빼 두었거나 거기 자리가 없어 기다릴 까닭, 없으면 빈 글. `own()` 은 이 이슈의 세션들의 이름이다 — 그 가운데 거기 살아 있는 것이
    있으면 그 자리를 잇는다. 세션을 더 안 받게 된 PC(자리 0, 빼는 중)는 하던 일을 그대로 잇는다. 빼 둔 PC 에는 산 세션이 있어도 새로 안 띄운다."""
    if owner.worker():
        return ""
    if pc in f.off:
        return "" if _pinned(conn, iid, f, repos.repo_key_for(conn, iid) if repo is None else repo, tags) else _aside(pc)
    if not f.far or pc and pc not in f.far or not f.row(pc)["session_slots"] or not f.shut(pc):
        return ""
    mine = own()
    if any((r.get("pc") or "") == pc and not mine.isdisjoint((r["bg"], r["sid"])) for r in f.rows):
        return ""
    if f.live(pc)[0] - len(f.sent[pc] & mine) < f.row(pc)["session_slots"]:        # 방금 떴다 벌써 끝난 제 세션은 자리가 아니다
        return ""
    if _pinned(conn, iid, f, repos.repo_key_for(conn, iid) if repo is None else repo, tags):
        return ""
    return f"{pc or '관제소 PC'} 에 자리가 없어{sessguard.WAIT_TAIL}"


def elsewhere(conn, key):
    """저장소 `key` 의 세션을 받는 작업자가 있나 — 지금 잠깐 못 받는 곳도 센다. 다른 PC 가 없으면 SQL 이 없다. 못 읽으면 거짓이다: 부르는 쪽이
    관제소 PC 의 까닭을 말한다."""
    try:
        if owner.worker() or key == "" or not sessguard.has_far():
            return False
        f = Facts(conn, ())
        return bool(f.far) and (key != repos.NO_REPO or f.alone) and f.claude() and any(f.takes(pc, key) is not None for pc in f.far)
    except sessguard.RegistryError:
        return False


def roomy(conn):
    """세션을 더 받을 수 있고 메모리가 넉넉한 작업자가 지금 있나 — 수를 안 세고 띄우는 때(`pace.picks`)에 묻는다."""
    try:
        f = Facts(conn)
        return any(pcready.ok(pc) and not (f.late(pc) or f.hot(pc) or f.shut(pc) or f.spent(pc)) for pc in f.far)
    except sessguard.RegistryError:
        return False
