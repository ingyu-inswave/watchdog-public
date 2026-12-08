"""메뉴 숫자 — 이슈·결정·머지 큐 칸에 설 「내가 볼 건수」의 셈과 들고 있기(이슈 #20115).

정본은 `specs/2026-12-08-menu-badge-20115-mockups/decisions.md` 3.1·3.2 다. 화면 요청은 세지 않는다 — 콘솔 스레드
`menu-count` 가 `TICK_S` 마다 세어 메모리에 들고, `GET /menu-counts`(`PATH`)가 그 값을 낸다. 숫자는 들어간 화면 머리의 수와
같은 함수로 센다.

- 셈 셋 — `issue_count`(이슈 화면 「내 차례」), `decision_count`(「답할 결정」 + 질문 카드), `merge_count`(머지 큐 「손댈 것」,
  정지 행까지). 실패는 삼키지 않고 던진다. 거짓 0 이 「?」보다 나쁘다.
- 앞의 둘은 수와 함께 앞 `ROWS` 행을 낸다(`Tally`) — 상태 표시줄(`statusbar`, 이슈 #20109)이 `Counter.view` 로 읽는다. 수와 행은
  같은 셈에서 나온 짝이고, `/menu-counts` 에는 행이 나가지 않는다.
- `Counter` — 칸마다 앞 값과 「실패가 이어진 첫 시각」. 이슈 셈은 무거워(CPU 0.2~0.9초) 계기(`issue_mark` + 머지 큐 칸의 마지막
  수)가 달라졌을 때와 `FULL_S` 마다만 센다. 최근 `FULL_S` 안에 물은 창이 없으면 계기도 보지 않는다.
- 세션 목록 — 다시 모으기가 콘솔 CPU 약 2초라 계기는 목록을 읽지 않고 세션 등록부를 읽는다. 계기가 T 에 달라졌으면 있는 목록으로 한
  번 세고, T 뒤에 모으기 시작한 목록으로 다시 세어야 끝난다. 이 스레드가 거는 다시 모으기는 앞 모으기 시작부터 `LIST_GAP_S` 뒤이고,
  목록이 지워졌을 때(답·상태 바꾸기)만 바로 건다. 다시 모으기가 실패하면 그만두고 `FULL_S` 셈에 맡긴다.

늦음의 상한(모으기 C ≈ 2.5초, 셈 N ≤ 1초, 기다림 걸음 `STEP_S` 0.5초, 창이 묻는 간격 5초):
- 세션 상태만 바뀜 — 거는 때는 max(바퀴 5, 앞 모으기 + 10) ≤ 10초다. 10 + C + 0.5 + N + 5 ≈ 19초 ≤ 22(C 가 5.5초일 때까지).
- 이슈·결정의 변경 — 변경 번호가 오른 것을 본 물음(≤ 5초)이 스레드를 바로 깨운다. C + 0.5 + N < 5 면 다음 물음(5초)이 새 값을
  받아 ≤ 10초다.
- 줄을 세우지 않은 머지 실패 — `merge_request` 는 변경 번호를 안 올리지만, 바퀴마다 이슈보다 먼저 세는 머지 큐 수가 달라진 것이
  계기다. 바퀴 5 + 머지 셈과 N ≈ 1.5 + 5 ≈ 12초다.
- 어느 계기에도 없는 변화 — `FULL_S` + C + 0.5 + N + 5 ≈ 69초. 대화 기록에만 남는 붙들림·계정 한도, 날짜가 바뀌어 지난 예약이 되는
  것, 한 바퀴 안에서 실패 하나가 풀리고 다른 하나가 나 머지 큐 수가 그대로인 것이 여기다.

이 모듈은 `console` 을 import 하지 않는다 — 연결 열기와 짓기 프로세스에 묻기는 콘솔이 함수로 넣는다."""
import datetime as dt
import sys
import threading
import time
import traceback
import typing

import changes
import decisions
import flow
import flow_view
import merge_queue
import merge_rows
import sessguard
import sessionlist
import tracker

PATH = "/menu-counts"
ISSUES, DECISIONS, MERGE = "/issues", "/decisions", "/merge"
HALT = "halt-"                 # 정지 행의 `key` 앞말(화면 행의 data-key 와 같다)
TICK_S = 5.0
FULL_S = 60.0                  # 이슈 셈의 가장 긴 간격이자 「묻는 창이 있다」로 치는 시간
LIST_GAP_S = 10.0              # 이 스레드가 세션 목록을 다시 모으는 가장 짧은 간격(목록의 신선 기한과 같다)
STEP_S = 0.5                   # 새 목록을 기다리는 동안의 걸음
STALE_S = 60.0                 # 첫 실패부터 이만큼 이어 실패하면 못 셈(`null`)
ROWS = 5                       # 수와 함께 내는 앞 행 — 상태 표시줄 판의 목록 길이


# ── 셈 ────────────────────────────────────────────────────────────────────────────────────────────

class Tally(typing.NamedTuple):
    """셈 하나 — 수와 그 수를 이루는 앞 `ROWS` 행(dict, 화면 차례). 행의 글은 이스케이프 전이고 `href` 는 접두 없는 콘솔 경로다.
    짓기 프로세스의 답으로도 건너오므로 JSON 을 거쳐도 같은 값만 담는다."""
    n: int
    rows: typing.Sequence = ()


def decision_count(conn):
    """`/decisions` 의 「답할 결정」(밀어 둔 것 빼고) + 그 위 질문 카드. 행은 `{key, iid, title(이슈 제목), ask(물음), since(물은 때,
    질문 카드는 None), href}` 이고 결정마다 하나다(화면은 이슈마다 한 줄이지만 수는 결정 수다)."""
    cards, groups = decisions.waiting_cards(conn), {}
    for r in tracker.decisions(conn, state="open"):
        if not r["deferred_at"]:
            groups.setdefault(r["issue_id"], []).append(r)
    rows = [{"key": f"card-{c['rid']}", "iid": c["iid"], "ask": c["question"] or "물음 글을 못 읽었다", "since": None, "href": c["path"]}
            for c in cards]
    rows += [{"key": str(r["id"]), "iid": iid, "ask": r["title"], "since": r["created"], "href": f"/issues/{iid}/talk#dec-{r['id']}"}
             for iid, items in decisions._by_recent(groups) for r in items]
    top = rows[:ROWS]
    titles = tracker.issue_titles(conn, [r["iid"] for r in top])
    return Tally(len(rows), [{**r, "title": titles.get(r["iid"]) or f"이슈 #{r['iid']}"} for r in top])


def merge_count(conn):
    """`/merge` 의 「손댈 것」 — 정지한 저장소 + `merge_rows.needs_rows`.

    「브랜치가 이미 base 에 들었나」를 여기서 잰다(`branch_in_base`, 실패마다 60초에 한 번). `/merge` 본문은 짓기 프로세스가
    그려 화면이 잰 값이 이 프로세스에 없다 — 기억만 읽으면(`branch_in_base_peek`) 이미 들어간 실패를 영영 센다. 확인 불가도 같은
    까닭으로 재고 남긴다(`_uncertain_for`) — 4초 조각이 그 값을 읽어 화면 머리 수가 메뉴와 같다."""
    rows = tracker.merge_reqs(conn)
    repairs = merge_queue.repair_map(conn, rows, dt.datetime.now().replace(microsecond=0),
                                     in_base=merge_queue.branch_in_base)
    uncertain = merge_queue._uncertain_for(conn, rows, peek=False)
    return len(merge_queue.halt_rows(conn)) + len(merge_rows.needs_rows(rows, repairs, uncertain))


def _fold(r):
    """내 차례 행이 서는 자리 — 0 목록, 1 「n일 넘은 띄울 차례」 접이, 2 「오래 끊긴 회차」 접이(`flow_view.render_list`)."""
    return 0 if not r.get("old_relaunch") else 1 if r.get("round_said") else 2


def issue_count(conn):
    """`/issues` 의 「내 차례」(고정 행 빼고 정지 행까지). 세션 목록을 아직 못 모았거나 잇달아 못 모았으면 던진다 — 세션 행이 0 이라
    물음·멈춤이 빠진 수가 된다. 행은 `{key(화면 행의 data-key), iid(이슈 없는 세션과 정지 행은 None), title, word(상태 글), href}` 다."""
    got = flow.collect(conn, branches=False, pins=True)
    got.pop("notes", None)
    state = sessionlist.list_state(got.pop("stale", ""))
    if state != "ok":
        raise RuntimeError(f"세션 목록이 아직 없다({state})")
    rows, halts = flow.rows(**got), merge_queue.halt_rows(conn)
    mine = sorted((r for r in rows if r["bucket"] == "me" and not r.get("pin")), key=_fold)
    top = [{"key": HALT + name, "iid": None, "title": name, "word": "멈춤", "href": MERGE} for name, _why in halts]
    top += [{"key": r["key"], "iid": r["iid"], "title": r["title"], "word": r["status"], "href": flow_view.row_href(r)}
            for r in mine[:ROWS]]
    return Tally(flow_view.bucket_counts(rows, len(halts))["me"], top[:ROWS])


def _session_marks():
    """산 세션마다 (sid, 등록부 상태·까닭·종류, 잡의 tempo·state) — 예비 프로세스는 뺀다. 등록부를 못 읽으면 None(60초 셈에 맡긴다).
    잡 상태를 함께 읽는 까닭: 글로 물은 세션은 등록부가 먼저 `idle` 이 되고 `tempo=blocked` 는 그 뒤에 잡 파일에만 적힌다 — 등록부만
    보면 그 사이에 모은 목록이 물음을 놓치고 60초를 기다린다."""
    try:
        rows = [r for r in sessguard.registry_rows() if not sessionlist._is_spare(r)]
    except sessguard.RegistryError:
        return None
    out = set()
    for r in rows:
        job = sessionlist.job_state(r["bg"])
        job = job if isinstance(job, dict) else {}
        out.add((r["sid"], r["status"], r["waiting_for"], r["kind"], str(job.get("tempo")), str(job.get("state"))))
    return frozenset(out)


def issue_mark(conn):
    """이슈 셈의 계기 — (변경 번호, 정지 목록, 산 세션 상태, 답을 기다리는 질문 카드). 같으면 다시 세지 않는다. 세션 목록 캐시를 읽지
    않는다(읽으면 낡은 목록의 갱신이 걸린다). 질문 카드는 훅이 기다리는 동안 등록부가 `busy` 라 따로 본다."""
    try:
        cards = frozenset(c["rid"] for c in decisions.waiting_cards(conn))
    except Exception:  # noqa: BLE001 — 결정 칸이 제 실패로 말한다
        cards = None
    return changes.stamp(), tuple(merge_queue.halt_rows(conn)), _session_marks(), cards


class SessionList:
    """`Counter` 가 쥐는 세션 목록 손잡이 — 시험이 가짜를 넣는다."""
    started = staticmethod(sessionlist.list_started)
    busy = staticmethod(sessionlist.list_busy)
    failed = staticmethod(sessionlist.list_failed)
    refresh = staticmethod(sessionlist.refresh_list)


# ── 들고 있기 ─────────────────────────────────────────────────────────────────────────────────────

class _Slot:
    __slots__ = ("got", "turn", "since", "told")

    def __init__(self):
        self.got = None          # 마지막으로 센 것(`Tally`)
        self.turn = 0            # 그 값(또는 실패)을 낸 셈의 시작 차례
        self.since = None        # 실패가 이어진 첫 시각
        self.told = False        # 이 실패 줄기를 저널에 적었나


class Counter:
    """칸 → 수. `count_fns` 는 `{경로: 인자 없는 셈 함수}`(수나 `Tally` 를 내고 실패는 던진다), `mark` 는 이슈 셈의 계기 함수(같다고
    견줄 수 있는 값), `lists` 는 세션 목록 손잡이(`SessionList`), `seq` 는 변경 번호 함수 — 물은 창이 새 번호를 보면 스레드를 깨운다.

    `tick` 은 스레드가, `asked`·`reply`·`view` 는 요청이 부른다. 두 쪽이 함께 세는 결정 칸은 **늦게 시작한 셈이 이긴다.**"""

    def __init__(self, count_fns, clock=time.time, *, mark=None, lists=None, seq=None):
        self._fns, self._clock, self._mark_fn, self._lists, self._seq_fn = dict(count_fns), clock, mark, lists, seq
        self._slots = {p: _Slot() for p in self._fns}
        self._lock = threading.Lock()
        self._turn = 0                 # 셈을 시작한 차례 — 시계가 거꾸로 가도 늦게 시작한 셈을 가른다
        self._asked_at = None
        self._wake = threading.Event()
        self._seq = None               # 물은 창이 마지막으로 본 변경 번호
        # 아래는 스레드만 만진다
        self._mark = None              # 마지막으로 본 계기
        self._need = None              # 이때 뒤에 모으기 시작한 목록으로 세어야 끝난다(없으면 끝났다)
        self._kicked = False           # 지금 `_need` 몫으로 다시 모으기를 걸었나
        self._kick_at = None           # 마지막으로 건 때
        self._used = None              # 마지막 셈이 읽은 목록을 모으기 시작한 때
        self._waiting = False          # 새 목록을 기다린다 — 걸음(`STEP_S`)으로 돈다
        self._tried_at = None          # 마지막 이슈 셈을 시작한 때(실패도)

    @staticmethod
    def _within(now, at, span):
        """`at` 이 지금부터 `span` 초 안인가 — 시계가 거꾸로 갔으면 아니다."""
        return at is not None and 0 <= now - at < span

    def _start(self):
        with self._lock:
            self._turn += 1
            return self._turn, self._clock()

    def _put(self, path, turn, at, got=None, err=None):
        with self._lock:
            s = self._slots[path]
            if turn < s.turn:
                return                                  # 더 늦게 시작한 셈이 이미 적었다
            s.turn = turn
            if err is None:
                s.got, s.since, s.told = got, None, False
                return
            if s.since is None:
                s.since = at
            tell = not s.told and at - s.since >= STALE_S
            s.told = s.told or tell
        if tell:
            print(f"[menucount] {path} 를 {STALE_S:g}초 넘게 못 셌다: {type(err).__name__}: {err}", file=sys.stderr, flush=True)

    def _held(self, path):
        """그 칸에 마지막으로 센 수(못 셌거나 없는 칸은 None)."""
        with self._lock:
            s = self._slots.get(path)
            return None if s is None or s.got is None else s.got.n

    def _count(self, path):
        turn, at = self._start()
        try:
            got = self._fns[path]()
            got = got if isinstance(got, Tally) else Tally(int(got))
        except Exception as e:  # noqa: BLE001 — 실패는 칸에 적는다
            self._put(path, turn, at, err=e)
            return False
        self._put(path, turn, at, got)
        return True

    def tick(self):
        """한 바퀴 — 결정·머지 큐는 늘, 이슈는 때가 됐을 때만 센다. 이슈가 마지막이다(머지 큐 수가 이슈의 계기다)."""
        for path in self._fns:
            if path != ISSUES:
                self._count(path)
        self._issues(look=True)

    def step(self):
        """바퀴 사이의 걸음 — 새 목록이 왔으면 이슈만 다시 센다. 계기는 보지 않는다."""
        self._issues(look=False)

    def _issues(self, *, look):
        """세는 때: 한 번도 안 셌거나 `FULL_S` 가 지났다 · 계기가 달라졌다 · 그 계기 뒤의 새 목록이 왔다 · 앞 셈이 실패했다. 묻는 창이 없으면
        계기를 보지 않고, 실패 다시 세기도 첫 실패부터 `STALE_S` 까지만이다(그 뒤는 `FULL_S` 마다)."""
        if ISSUES not in self._fns:
            return
        count = look and self._look()
        started = self._list_step()
        if not count and (self._need is None or started is None or started == self._used):
            return
        self._used = started
        self._tried_at = self._clock()
        if self._count(ISSUES) and self._need is not None and (self._lists is None or (started or 0) >= self._need):
            self._need, self._waiting = None, False

    def _look(self):
        """계기를 보고 지금 셀지 정한다. 달라졌거나 `FULL_S` 가 지났으면 `_need` 를 지금으로 세운다."""
        now = self._clock()
        with self._lock:
            since, asked = self._slots[ISSUES].since, self._within(now, self._asked_at, FULL_S)
        full = not self._within(now, self._tried_at, FULL_S)
        retry = since is not None and (asked or self._within(now, since, STALE_S))
        if not (full or retry or asked):
            return False
        try:
            # 머지 큐 칸의 마지막 수를 더한다 — `tick` 이 이슈보다 먼저 세어 같은 바퀴의 값이다. 실패한 셈은 수를 안 바꿔 계기도 그대로고,
            # 이슈 셈은 이 수를 바꾸지 않아 되풀이가 없다
            mark = (self._mark_fn() if self._mark_fn is not None else None, self._held(MERGE))
        except Exception as e:  # noqa: BLE001
            self._tried_at = now
            self._put(ISSUES, *self._start(), err=e)
            return False
        if full or mark != self._mark:
            self._mark, self._need, self._kicked = mark, self._clock(), False      # 계기를 읽은 **뒤**의 시각 — 그 뒤 목록은 이 변경을 담는다
            return True
        return retry

    def _list_step(self):
        """`_need` 뒤의 목록이 오게 한다 → 지금 목록을 모으기 시작한 때(없으면 None). 갱신 중인지 먼저 본다 — 거꾸로면 그 사이 끝난
        갱신을 실패로 읽는다."""
        if self._lists is None:
            return None
        busy, started, now = self._lists.busy(), self._lists.started(), self._clock()
        self._waiting = self._need is not None and (started is None or started < self._need)
        if not self._waiting or busy:
            return started
        gap = not self._within(now, max(started or 0.0, self._kick_at or 0.0), LIST_GAP_S)
        if started is None:
            go = gap or not self._lists.failed()           # 쓰기가 지웠다 — 바로 모은다. 모으기가 실패 중이면 간격을 둔다
        elif self._kicked:
            self._need, self._waiting = None, False        # 걸었는데 새 목록이 안 왔다 — `FULL_S` 셈에 맡긴다
            return started
        else:
            go = gap
        if go:
            self._kicked, self._kick_at = True, now
            self._lists.refresh()
        return started

    def asked(self):
        """창 하나가 물었다. 변경 번호가 앞 물음과 다르면 스레드를 깨운다 — 다음 물음이 새 값을 받게."""
        seq = self._seq_fn() if self._seq_fn is not None else None
        with self._lock:
            self._asked_at = self._clock()
            moved, self._seq = self._seq is not None and seq != self._seq, seq
        if moved:
            self._wake.set()

    def rest(self, left):
        """다음 바퀴까지 `left` 초 쉰다(새 목록을 기다리면 걸음만큼) → 깨워졌으면 True."""
        woke = self._wake.wait(max(0.0, min(left, STEP_S) if self._waiting else left))
        self._wake.clear()
        return woke

    def reply(self):
        """`GET /menu-counts` 의 답 dict — `at`(서버 epoch 초)과 `n`(경로 → 수, 못 셈은 None, `view` 와 같은 칸). `at` 은 세기 전에
        잡는다 — 먼저 센 답이 늦게 나가도 옛 답으로 읽힌다."""
        at = self._clock()
        return {"at": at, "n": {path: None if got is None else got.n for path, got in self.view().items()}}

    def view(self):
        """경로 → 마지막으로 센 `Tally`, 못 셈은 None. 한 번도 못 센 칸은 첫 실패부터 `STALE_S` 가 될 때까지 빠진다. 결정만 지금 센다 —
        이슈 셈을 걸지 않고 「묻는 창」(`asked`)으로도 치지 않는다."""
        at = self._clock()
        if DECISIONS in self._fns:
            self._count(DECISIONS)
        out = {}
        with self._lock:
            for path, s in self._slots.items():
                if s.since is not None and at - s.since >= STALE_S:
                    out[path] = None
                elif s.got is not None:
                    out[path] = s.got
        return out


def _loop(counter, *, mono=time.monotonic):
    # 먼저 쉰다 — 기동 직후엔 짓기 프로세스가 아직 없어 이슈를 콘솔 안에서 세게 된다
    full_at = mono() + TICK_S
    while True:
        try:
            if counter.rest(full_at - mono()) or mono() >= full_at:
                full_at = mono() + TICK_S                  # 바퀴 시작에서 시작까지 — 셈이 길어도 늘어지지 않는다
                counter.tick()
            else:
                counter.step()
        except Exception:  # noqa: BLE001 — 스레드는 죽지 않는다
            traceback.print_exc()


def start_thread(counter):
    """숫자 스레드 `menu-count`(데몬)를 띄운다 — `console.main` 만 부른다."""
    th = threading.Thread(target=_loop, args=(counter,), name="menu-count", daemon=True)
    th.start()
    return th
