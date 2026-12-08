"""메뉴 숫자(이슈 #20115) — `menucount` 의 셈 셋과 `Counter`, 짓기 프로세스에 맡기기, `GET /menu-counts`.

축: ① 같은 시험 DB 에서 메뉴 수와 화면 머리 수가 0·1·여럿에서 같다 ② 실패는 던지고, 60초까지 앞 값, 넘으면 그 칸만 `null`, 그대로인
수는 낡지 않는다 ③ 이슈 셈의 계기 — 달라졌을 때와 60초마다, 묻는 창이 없으면 목록을 읽지 않는다 ④ 화면 요청 길은 세지 않는다
⑤ 주소의 꼴·머리·감사 줄·사외 길
⑥ 상태 표시줄(이슈 #20109)이 쓰는 앞 행은 수와 같은 셈의 짝이고 같은 규칙으로 고른다."""
import json
import re
import time
import types

import pytest

import cache
import changes
import config
import console
import decisions
import flow_view
import issues
import menucount as mc
import merge_band
import merge_queue
import merge_worker
import permask
import prebuild
import prebuild_worker
import sessguard
import sessionlist as sl
import tlsserve
import tracker
from helpers import LiveConsole, new_issue, relay_request
from test_merge_queue import _unc_work
from test_prebuild import Clock, FakeProc, _get, _mgr
from test_transfer import _raw

HALT = "2026-12-08T18:16:00 · 큐 1 게이트 red"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """기억 셋(브랜치가 들었나·확인 불가·콘솔의 숫자)은 시험마다 비운다. 산 세션은 없고 세션 목록은 빈 채로 다 모였다."""
    monkeypatch.setattr(merge_queue, "_IN_BASE_MEMO", {})
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})
    monkeypatch.setattr(console, "MENU", console.menu_counter())
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _ask(conn, iid, text="이렇게 갈까 — 1) 예 2) 아니오"):
    line = f"{tracker.DECISION_PREFIX} {text}"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, line), line)
    conn.commit()


def _halt(conn, repo="edge", why=HALT):
    tracker.setting_set(conn, merge_worker.halt_key(repo), why)


def _fail(conn, iid, branch):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, "failed", "게이트 종료코드 1")
    return rid


# ── 화면 머리 수와 같다 ───────────────────────────────────────────────────────

def _issues_head():
    return int(re.search(r"내 차례 (\d+)", flow_view.render_page("T")).group(1))


def test_issue_count_is_the_screen_head(conn):
    assert mc.issue_count(conn).n == _issues_head() == 0
    a = new_issue(conn, "결정 걸린 이슈")
    _ask(conn, a)
    assert mc.issue_count(conn).n == _issues_head() == 1
    b = new_issue(conn, "둘째")
    _ask(conn, b)
    _fail(conn, new_issue(conn, "머지 실패"), "i3-x")
    pinned = new_issue(conn, "고정한 이슈")
    _ask(conn, pinned)
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.commit()
    _halt(conn)
    n = mc.issue_count(conn).n
    assert n == _issues_head() == 4            # 결정 둘 + 머지 실패 + 정지 행, 고정은 뺀다


def _decisions_head():
    h = decisions.render_page("T", {})
    cards = re.search(r"질문 카드 (\d+)건", h)
    pill = re.search(r'답할 결정</span><span class="pill idle num">(\d+)<', h)
    return (int(cards.group(1)) if cards else 0) + (int(pill.group(1)) if pill else 0)


def test_decision_count_is_the_screen_head(conn, monkeypatch):
    cards = []
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [dict(x) for x in cards])
    assert mc.decision_count(conn).n == _decisions_head() == 0
    iid = new_issue(conn, "결정 이슈")
    _ask(conn, iid)
    assert mc.decision_count(conn).n == _decisions_head() == 1
    _ask(conn, iid, "둘째 물음 — 1) 예 2) 아니오")
    _ask(conn, iid, "밀어 둘 물음 — 1) 예 2) 아니오")
    tracker.defer_decision(conn, tracker.decisions(conn, iid, state="open")[-1]["id"], True)
    cards += [{"iid": iid, "rid": n, "sid": f"s{n}", "question": "물음", "late": False, "path": f"/issues/{iid}/talk"}
              for n in (1, 2)]
    assert mc.decision_count(conn).n == _decisions_head() == 4        # 결정 둘 + 카드 둘, 밀어 둔 것은 뺀다


def test_issue_rows_follow_the_number_and_the_screen(conn, monkeypatch):
    """정지 행이 맨 앞, 고정 행은 빠지고, 이슈 없는 세션 행은 번호 없이 세션 목록으로 잇는다. 차례는 화면의 차례다."""
    free = {"iid": None, "bg": "aaaaaaaa", "group": "wait", "kind": "ask", "title": "이슈 없는 물음", "wait_min": 3}
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([dict(free)], [], 0), ""))
    a, pinned = new_issue(conn, "결정 <걸린> 이슈"), new_issue(conn, "고정한 이슈")
    _ask(conn, a), _ask(conn, pinned)
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.commit()
    _halt(conn)
    got = mc.issue_count(conn)
    lab = merge_queue.halt_rows(conn)[0][0]
    assert got.n == len(got.rows) == 3 == _issues_head()
    assert got.rows[0] == {"key": f"halt-{lab}", "iid": None, "title": lab, "word": "멈춤", "href": "/merge"}
    by = {r["key"]: r for r in got.rows}
    assert by[f"issue-{a}"] == {"key": f"issue-{a}", "iid": a, "title": "결정 <걸린> 이슈", "word": by[f"issue-{a}"]["word"],
                                "href": f"/issues/{a}"} and "결정 1건 답 기다림" in by[f"issue-{a}"]["word"]
    assert by["bg-aaaaaaaa"]["iid"] is None and by["bg-aaaaaaaa"]["href"] == "/sessions?s=aaaaaaaa"
    page = re.search(r'id="wf-g-me".*?</section>', flow_view.render_page("T"), re.S).group(0)
    assert re.findall(r'data-nav-item data-key="([^"]+)"', page) == [r["key"] for r in got.rows]


def test_only_the_first_five_issue_rows_and_folded_ones_last(conn, monkeypatch):
    rows = [{"bucket": "me", "key": f"issue-{i}", "iid": i, "free": False, "title": f"t{i}", "status": "s", "old_relaunch": i == 1}
            for i in range(1, 8)]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert got.n == 7 and [r["iid"] for r in got.rows] == [2, 3, 4, 5, 6]      # 화면이 접이에 넣는 1 은 뒤다
    del rows[4:]
    assert [r["iid"] for r in mc.issue_count(conn).rows] == [2, 3, 4, 1]


def test_folded_rows_follow_the_two_folds_of_the_screen(conn, monkeypatch):
    """화면의 접이는 둘이다 — 「띄울 차례」 다음에 「오래 끊긴 회차」(`flow_view.render_list`)."""
    rows = [{"bucket": "me", "key": f"issue-{i}", "iid": i, "free": False, "title": f"t{i}", "status": "s", "old_relaunch": old, "round_said": said}
            for i, old, said in ((1, True, False), (2, True, True), (3, False, True), (4, False, False), (5, True, True))]
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = [r["key"] for r in mc.issue_count(conn).rows]
    monkeypatch.setattr(flow_view, "row_html", lambda r, **k: f'<r data-key="{r["key"]}">')
    assert got == re.findall(r'<r data-key="([^"]+)"', flow_view.render_list(rows)) == [f"issue-{i}" for i in (3, 4, 2, 5, 1)]


def test_decision_rows_are_cards_then_the_screen_order(conn, monkeypatch):
    cards = []
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: [dict(x) for x in cards])
    a, b = new_issue(conn, "먼저 만든 이슈"), new_issue(conn, "나중 이슈")
    _ask(conn, b, "나중 이슈의 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "첫 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "둘째 물음 — 1) 예 2) 아니오")
    _ask(conn, a, "밀어 둘 물음 — 1) 예 2) 아니오")
    da, db = tracker.decisions(conn, a, state="open"), tracker.decisions(conn, b, state="open")
    tracker.defer_decision(conn, da[-1]["id"], True)
    conn.execute("UPDATE issue_decision SET created='2026-12-08T09:00:00' WHERE issue_id=?", (b,))
    conn.execute("UPDATE issue_decision SET created='2026-12-08T10:00:00' WHERE issue_id=?", (a,))
    conn.commit()
    cards.append({"iid": b, "rid": 7, "sid": "s", "question": "어느 쪽?", "late": False, "path": f"/issues/{b}/talk"})
    got = mc.decision_count(conn)
    assert got.n == len(got.rows) == 4 == _decisions_head()
    assert got.rows[0] == {"key": "card-7", "iid": b, "title": "나중 이슈", "ask": "어느 쪽?", "since": None, "href": f"/issues/{b}/talk"}
    assert [(r["key"], r["iid"], r["title"]) for r in got.rows[1:]] == [
        (str(da[0]["id"]), a, "먼저 만든 이슈"), (str(da[1]["id"]), a, "먼저 만든 이슈"), (str(db[0]["id"]), b, "나중 이슈")]
    assert got.rows[1] | {"title": ""} == {"key": str(da[0]["id"]), "iid": a, "title": "", "ask": da[0]["title"], "since": "2026-12-08T10:00:00",
                                           "href": f"/issues/{a}/talk#dec-{da[0]['id']}"}
    for _ in range(3):
        _ask(conn, a, "더 — 1) 예 2) 아니오")
    got = mc.decision_count(conn)
    assert got.n == 7 and len(got.rows) == mc.ROWS == 5


def _merge_head(h):
    m = re.search(r'data-sec="needs"><div class="mq-sec-h">손댈 것 <span class="n num">(\d+)<', h)
    return int(m.group(1)) if m else 0


def _merge_heads(conn):
    """화면과 4초 조각의 머리 수 — 둘이 같아야 한다."""
    page = _merge_head(merge_queue.render_page("T"))
    assert page == _merge_head(merge_band.render_fragment(["queue"], "T"))
    return page


def test_merge_count_is_the_screen_head(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)
    assert mc.merge_count(conn) == _merge_heads(conn) == 0
    _halt(conn)
    assert mc.merge_count(conn) == _merge_heads(conn) == 1          # 정지만
    iid = new_issue(conn, "머지 이슈")
    _fail(conn, iid, "i1-fail")
    assert mc.merge_count(conn) == _merge_heads(conn) == 2          # 정지 + 실패
    tracker.merge_req_create(conn, iid, "i1-wait", "초록")           # 승인 대기
    run = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, run, "running", "")
    assert mc.merge_count(conn) == _merge_heads(conn) == 3          # 도는 행은 안 센다
    _unc_work(conn, run, iid, "2026-12-04T14:40:00")
    _halt(conn, "claude", "손으로 세움")
    assert mc.merge_count(conn) == _merge_heads(conn) == 5          # 확인 불가와 둘째 정지


def test_merge_count_measures_what_the_worker_drawn_page_measured(conn, monkeypatch):
    """`/merge` 본문은 짓기 프로세스가 그려 화면이 잰 값이 콘솔에 없다 — 셈이 스스로 재고, 그 값이 콘솔이 그리는 조각에도 닿는다."""
    git = []

    def fake(path, *a, **k):
        git.append(a)
        return (0, "") if a[:2] == ("merge-base", "--is-ancestor") else (1, "")
    monkeypatch.setattr(merge_queue, "_git", fake)
    iid = new_issue(conn, "얹혀 들어간 실패")
    _fail(conn, iid, "i1-ride")
    run = tracker.merge_req_create(conn, iid, "i1-run", "초록", repo="claude", base="main")
    tracker.merge_req_mark(conn, run, "running", "")
    _unc_work(conn, run, iid, "2026-12-04T14:40:00")
    assert mc.merge_count(conn) == 1                                # 들어간 실패는 빼고 확인 불가만
    assert _merge_head(merge_band.render_fragment(["queue"], "T")) == 1
    n = len(git)
    assert mc.merge_count(conn) == 1 and len(git) == n              # 60초 안에는 다시 재지 않는다


# ── 실패는 던진다 ─────────────────────────────────────────────────────────────

def _boom(*_a, **_k):
    raise OSError("잠김")


@pytest.mark.parametrize("note", [sl.PENDING, sl.pending_failed(2, "boom")])
def test_issue_count_fails_without_a_session_list(conn, monkeypatch, note):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), note))
    with pytest.raises(RuntimeError):
        mc.issue_count(conn)


def test_counts_raise_where_screens_swallow(conn, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(permask, "card_waits", _boom)
        assert decisions.question_cards(conn) == []                 # 화면은 접는다
        with pytest.raises(OSError):
            mc.decision_count(conn)
    monkeypatch.setattr(merge_queue, "halt_rows", _boom)
    assert flow_view._halts() == []
    for fn in (mc.merge_count, mc.issue_count):
        with pytest.raises(OSError):
            fn(conn)


# ── Counter ──────────────────────────────────────────────────────────────────

class Lists:
    """가짜 세션 목록 — `refresh` 뒤 `took` 초에 새 목록이 선다. `bad` 면 모으기가 실패해 옛것이 남는다."""

    def __init__(self, clock, took=2.5):
        self.clock, self.took, self.bad, self.kicks = clock, took, False, []
        self.at, self.run, self._bad = clock() - 1000, None, False

    def _land(self):
        if self.run is not None and self.clock() >= self.run + self.took:
            self._bad = self.bad
            if not self.bad:
                self.at = self.run
            self.run = None

    def started(self):
        self._land()
        return self.at

    def busy(self):
        self._land()
        return self.run is not None

    def failed(self):
        self._land()
        return self._bad

    def refresh(self):
        self.kicks.append(self.clock())
        self.run = self.clock()

    def drop(self):                      # 쓰기가 캐시를 지웠다 — 모으던 것도 버린다
        self.at = self.run = None


class Box:
    """시계·셈·계기를 손에 쥔 Counter — `val` 에 예외를 두면 그 칸이 실패한다. `lists` 는 처음엔 늘 새것이라 계기·간격만 잰다."""

    def __init__(self, **val):
        self.clock = Clock()
        self.lists = None
        self.val = {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1, **{"/" + k: v for k, v in val.items()}}
        self.mark, self.calls, self.marks = "m0", [], 0
        self.c = mc.Counter({p: (lambda p=p: self._count(p)) for p in self.val}, self.clock, mark=self._mark)

    def _count(self, p):
        self.calls.append(p)
        if isinstance(self.val[p], Exception):
            raise self.val[p]
        return self.val[p]

    def _mark(self):
        self.marks += 1
        if isinstance(self.mark, Exception):
            raise self.mark
        return self.mark

    def step(self, sec=5.0, n=1, asked=False):
        for _ in range(n):
            self.clock.t += sec
            if asked:
                self.c.asked()
            self.c.tick()

    def issues(self):
        n = self.calls.count(mc.ISSUES)
        self.calls.clear()
        return n

    @property
    def n(self):
        return self.c.reply()["n"]


class Live(Box):
    """세션 목록까지 쥔 Counter — `run` 이 스레드처럼 바퀴(5초)와 걸음(0.5초)을 돈다. 셈마다 (시각, 그때 목록의 시작)을 적는다."""

    def __init__(self):
        super().__init__()
        self.lists, self.seen, self.seq = Lists(self.clock), [], 1
        self.c = mc.Counter({mc.ISSUES: self._issue}, self.clock, mark=self._mark, lists=self.lists, seq=lambda: self.seq)
        self.full_at = self.clock.t

    def _issue(self):
        self.seen.append((self.clock.t, self.lists.started()))
        if self.lists.started() is None:
            raise RuntimeError("목록 없음")
        return 1

    def run(self, sec, asked=True):
        end = self.clock.t + sec
        while self.clock.t < end:
            if asked:
                self.c.asked()
            if self.c.rest(0) or self.clock.t >= self.full_at:
                self.full_at = self.clock.t + mc.TICK_S
                self.c.tick()
            else:
                self.c.step()
            self.clock.t += 0.5

    def settle(self):
        self.run(20)
        self.seen.clear()
        self.lists.kicks.clear()


def test_quiet_window_refreshes_the_list_only_once_a_minute():
    b = Live()
    b.settle()
    b.run(40)
    assert b.seen == [] and b.lists.kicks == []
    b.run(80)
    assert 1 <= len(b.lists.kicks) <= 2 and not b.c._waiting


def test_change_is_final_only_on_a_list_taken_after_it():
    b = Live()
    b.settle()
    b.mark, t0 = "m1", b.clock.t
    b.run(20)
    assert len(b.lists.kicks) == 1 and len(b.seen) == 2               # 있는 목록으로 한 번, 새 목록으로 한 번
    assert b.seen[0][1] < t0 <= b.seen[1][1] and b.seen[1][0] - t0 <= 5 + 2.5 + 1
    assert b.c._need is None


def test_flapping_marks_keep_refreshes_10s_apart_and_within_the_cap():
    """깜박이는 세션 — 앞 모으기의 시작부터 10초를 지키고, 어느 변화든 그 뒤 목록으로 센 때까지 16초(+ 묻기 5초 ≤ 22) 안이다."""
    b = Live()
    b.settle()
    moves = []
    for i in range(40):
        b.mark = f"f{i}"
        moves.append(b.clock.t)
        b.run(3)
    gaps = [y - x for x, y in zip(b.lists.kicks, b.lists.kicks[1:])]
    assert len(gaps) > 5 and min(gaps) >= mc.LIST_GAP_S
    for t in moves[:-6]:
        done = min(at for at, started in b.seen if started is not None and started >= t)
        assert done - t <= 16, (t, done)


def test_other_screens_refresh_counts_for_the_gap():
    b = Live()
    b.settle()
    b.lists.refresh()                                                 # 화면이 걸었다
    b.run(4)
    b.lists.kicks.clear()
    b.mark, k = "m1", b.lists.at
    b.run(15)
    assert len(b.lists.kicks) == 1 and b.lists.kicks[0] - k >= mc.LIST_GAP_S


def test_failing_refresh_does_not_loop():
    b = Live()
    b.settle()
    b.lists.bad, b.mark = True, "m1"
    b.run(40)
    assert len(b.lists.kicks) == 1 and len(b.seen) == 1 and not b.c._waiting
    assert b.n[mc.ISSUES] == 1                                        # 낡은 목록으로 센 값이 선다
    b.run(30)
    assert len(b.lists.kicks) == 2                                    # 60초 셈이 한 번 더


def test_dropped_list_is_collected_at_once_even_twice_and_backs_off_when_failing():
    """답·상태 바꾸기는 목록을 지운다 — 간격을 기다리지 않고 바로 모은다. 모으는 중에 또 지워져도 같다. 모으기가 실패하면 간격을 둔다."""
    b = Live()
    b.settle()
    b.mark = "m1"
    b.run(8)                                                          # 막 모았다
    for k in (2, 3):
        b.lists.drop()
        b.seq, b.mark = k, f"m{k}"
        b.run(1)
    t = b.clock.t
    b.run(5)
    assert b.lists.at is not None and b.seen[-1][1] == b.lists.at and b.seen[-1][0] - t <= 3.5
    assert b.n[mc.ISSUES] == 1
    b.lists.drop()
    b.lists.bad, b.seq, b.mark = True, 9, "m9"
    b.lists.kicks.clear()
    b.run(40)
    assert len(b.lists.kicks) >= 2 and min(y - x for x, y in zip(b.lists.kicks, b.lists.kicks[1:])) >= mc.LIST_GAP_S


def test_ask_that_sees_a_new_seq_wakes_the_thread():
    b = Live()
    b.c.asked()
    assert not b.c.rest(0)                                            # 첫 물음은 깨우지 않는다(기동 직후)
    b.c.asked()
    assert not b.c.rest(0)
    b.seq = 2
    b.c.asked()
    assert b.c.rest(60) and not b.c.rest(0)


def test_real_list_handle_tracks_collection_start(monkeypatch):
    """진짜 손잡이 — 시작 시각은 모으기가 **시작한** 때고, 신선해도 다시 모으고, 지우면 없음이다."""
    import threading
    gate, inside, calls = threading.Event(), threading.Event(), []

    def rows(conn, *, now=None, more=False):
        calls.append(time.time())
        inside.set()
        gate.wait(30)
        return [], [], 0
    monkeypatch.setattr(sl, "list_rows_with_hidden", rows)
    h = mc.SessionList()
    assert h.started() is None and not h.busy() and not h.failed()
    cache.save("sl-list-0", [[], [], 0])
    assert h.started() == 0.0                                         # 이 프로세스가 모은 것이 아니다
    t0 = time.time()
    h.refresh()
    assert h.busy() and inside.wait(30)
    t1 = time.time()
    gate.set()
    for _ in range(1000):
        if not h.busy():
            break
        time.sleep(0.01)
    assert t0 <= h.started() <= calls[0] <= t1 and len(calls) == 1
    assert cache._FETCH["sl-list-0"][1:] == (sl.LIST_LAG_S, sl.LIST_TTL_S)
    sl.drop_list_cache()
    assert h.started() is None and not h.failed()


def test_reply_shape_and_never_counted_slots_are_left_out():
    b = Box()
    assert b.n == {mc.DECISIONS: 0}                                  # 결정은 물을 때 센다, 나머지는 아직 못 셌다
    b.step()
    got = b.c.reply()
    assert got == {"at": b.clock.t, "n": {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1}}


def test_unchanged_number_never_goes_stale():
    b = Box()
    b.step()
    b.clock.t += 100000
    assert b.n == {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: 1}


def test_failure_keeps_value_until_60s_then_null_for_that_slot_only(capsys):
    b = Box()
    b.step()
    b.val[mc.MERGE] = OSError("잠김")
    b.step()                                                         # 첫 실패
    b.step(n=11)                                                     # 55초째
    assert b.n[mc.MERGE] == 1
    assert "menucount" not in capsys.readouterr().err
    b.step(n=3)                                                      # 70초째
    assert b.n == {mc.ISSUES: 3, mc.DECISIONS: 0, mc.MERGE: None}
    assert capsys.readouterr().err.count("/merge") == 1               # 한 줄기에 한 번 적는다
    b.val[mc.MERGE] = 2
    b.step()
    assert b.n[mc.MERGE] == 2
    b.val[mc.MERGE] = OSError("또")
    b.step(n=5)
    assert b.n[mc.MERGE] == 2                                        # 성공이 첫 실패 시각을 지웠다


def test_never_counted_failing_slot_turns_null_after_60s():
    b = Box(merge=OSError("잠김"))
    b.step()
    assert mc.MERGE not in b.n
    b.step(n=12)
    assert b.n[mc.MERGE] is None


def test_decision_is_counted_at_ask_and_fails_alone():
    b = Box()
    b.step()
    b.val[mc.DECISIONS] = 4
    assert b.n[mc.DECISIONS] == 4
    b.val[mc.DECISIONS] = OSError("잠김")
    assert b.n[mc.DECISIONS] == 4


def test_late_started_count_wins():
    """스레드의 셈이 먼저 시작해 늦게 끝나도, 그 사이 요청이 센 새 값을 덮지 않는다."""
    b = Box()
    slow = iter([lambda: (b.c.reply(), 5)[1], lambda: 2])
    b.c._fns[mc.DECISIONS] = lambda: next(slow)()
    b.c._count(mc.DECISIONS)                                         # 5 를 세는 도중 reply 가 2 를 센다
    assert b.c._slots[mc.DECISIONS].got == mc.Tally(2)


def test_number_and_rows_are_one_pair():
    """늦게 시작한 셈이 수와 행을 함께 이긴다. 실패는 앞 짝을 그대로 두고, 60초가 지나면 둘 다 없다."""
    b = Box()
    old, new = mc.Tally(5, [{"key": "old"}]), mc.Tally(1, [{"key": "new"}])
    slow = iter([lambda: (b.c.view(), old)[1], lambda: new])
    b.c._fns[mc.DECISIONS] = lambda: next(slow)()
    b.c._count(mc.DECISIONS)
    assert b.c._slots[mc.DECISIONS].got == new
    b.c._fns[mc.DECISIONS] = _boom
    assert b.c.view() == {mc.DECISIONS: new} and b.n == {mc.DECISIONS: 1}
    b.clock.t += mc.STALE_S
    assert b.c.view() == {mc.DECISIONS: None} and b.n == {mc.DECISIONS: None}


def test_view_is_the_reply_with_rows_and_never_starts_an_issue_count():
    b = Box(issues=mc.Tally(3, [{"key": "issue-1"}]))
    assert b.c.view() == {mc.DECISIONS: mc.Tally(0)} and b.calls == [mc.DECISIONS]         # 아직 못 센 칸은 빠진다
    b.step()
    b.calls.clear()
    got = b.c.view()
    assert got == {mc.ISSUES: mc.Tally(3, [{"key": "issue-1"}]), mc.DECISIONS: mc.Tally(0), mc.MERGE: mc.Tally(1)}
    assert b.calls == [mc.DECISIONS] and b.c._asked_at is None and not b.c._wake.is_set()
    assert b.n == {p: t.n for p, t in got.items()}


def test_issue_counted_only_when_mark_moves_or_60s():
    b = Box()
    b.step(asked=True)
    assert b.issues() == 1
    b.step(n=10, asked=True)
    assert b.issues() == 0                                           # 계기가 그대로다
    b.mark = "m1"
    b.step(asked=True)
    assert b.issues() == 1
    b.step(n=11, asked=True)
    assert b.issues() == 0
    b.step(asked=True)                                               # 60초째 — 달라지지 않아도 센다
    assert b.issues() == 1


def test_merge_number_moving_recounts_issues_in_the_same_tick_once():
    """줄을 세우지 않은 머지 실패는 변경 번호를 안 올린다 — 머지 큐 수가 달라진 바퀴에 이슈도 한 번 세고, 그 뒤로는 되풀이하지 않는다."""
    b = Box()
    b.step(asked=True)
    assert b.issues() == 1                                           # 첫 바퀴 — 머지 수가 처음 선 것이 둘째 셈을 만들지 않는다
    b.step(asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE], b.val[mc.ISSUES] = 2, 4
    b.step(asked=True)
    assert b.calls.index(mc.MERGE) < b.calls.index(mc.ISSUES)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 4
    b.step(n=5, asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE] = OSError("잠김")                                # 못 센 머지 큐는 수가 그대로라 계기가 아니다
    b.step(asked=True)
    b.val[mc.MERGE] = 2
    b.step(asked=True)
    assert b.issues() == 0
    b.val[mc.MERGE] = 1
    b.step(asked=True)
    assert b.issues() == 1


def test_silent_merge_failure_reaches_the_issue_number(conn, monkeypatch):
    """진짜 셈으로 — 정지 없는 실패 행 하나가 다음 바퀴에 두 칸에 선다(변경 번호와 정지 목록은 그대로다)."""
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda *a, **k: False)
    monkeypatch.setattr(console, "_PREBUILD", None)
    iid = new_issue(conn, "머지 실패")
    clock = Clock()
    c = console.menu_counter(clock=clock)
    c._lists = None
    c.asked(), c.tick()
    assert (c.reply()["n"][mc.ISSUES], c.reply()["n"][mc.MERGE]) == (0, 0)
    before = changes.stamp(), merge_queue.halt_rows(conn)
    _fail(conn, iid, "fix/silent")
    conn.commit()
    assert (changes.stamp(), merge_queue.halt_rows(conn)) == before
    clock.t += mc.TICK_S
    c.asked(), c.tick()
    assert (c.reply()["n"][mc.ISSUES], c.reply()["n"][mc.MERGE]) == (1, 1)


def test_no_window_means_no_mark_and_one_count_a_minute():
    b = Box()
    b.step()
    assert b.issues() == 1 and b.marks == 1
    for i in range(23):                                              # 115초 — 계기가 늘 달라져도
        b.mark = i
        b.step()
    assert b.issues() == 1 and b.marks == 2                          # 60초에 한 번, 목록(계기)도 그때만 읽는다
    b.step(asked=True)
    assert b.issues() == 1                                           # 창이 돌아오면 곧바로


def test_failed_issue_count_retries_next_tick_even_if_mark_is_same():
    b = Box()
    b.step(asked=True)
    b.mark, b.val[mc.ISSUES] = "m1", TimeoutError("바쁘다")
    b.step(n=2, asked=True)
    assert b.issues() == 3                                           # 첫 셈 + 실패 둘 — 실패는 앞 계기를 갱신하지 않는다
    b.mark, b.val[mc.ISSUES] = "m0", 7
    b.step(asked=True)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 7
    b.step(asked=True)
    assert b.issues() == 0


def test_failing_issues_without_a_window_slow_down_after_60s():
    b = Box(issues=TimeoutError("목록 없음"))
    b.step(n=12)
    assert b.issues() == 12                                          # 첫 실패부터 60초까지는 바퀴마다
    b.step(n=24)
    assert b.issues() <= 3
    assert b.n[mc.ISSUES] is None


def test_mark_failure_is_a_failed_count():
    b = Box()
    b.mark = OSError("잠김")
    b.step(asked=True)
    assert b.issues() == 0 and mc.ISSUES not in b.n
    b.mark = "m0"
    b.step(asked=True)
    assert b.issues() == 1 and b.n[mc.ISSUES] == 3


def test_issue_mark_reads_the_registry_not_the_list(conn, monkeypatch):
    """계기는 등록부·잡 상태·질문 카드다 — 세션 목록 캐시를 읽지 않고(갱신이 안 걸린다), 시각·폴더·예비 프로세스는 무시한다."""
    monkeypatch.setattr(sl, "_assembled", lambda *a, **k: pytest.fail("계기가 세션 목록을 읽었다"))
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("계기가 갱신을 걸었다"))
    row = {"sid": "s", "bg": "aaaaaaaa", "pid": 1, "status": "busy", "status_at": 1, "waiting_for": "", "sock": "", "cwd": "/a",
           "kind": "bg", "spare": False}
    reg, jobs, cards = [row], {"aaaaaaaa": {"tempo": "active", "state": "working", "detail": "가"}}, []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(reg))
    monkeypatch.setattr(sl, "job_state", lambda bg: jobs.get(bg))
    monkeypatch.setattr(permask, "card_waits", lambda c, live=None: list(cards))
    base = mc.issue_mark(conn)
    reg[:] = [dict(row, status_at=9, cwd="/b"), dict(row, sid="spare", bg="bbbbbbbb", spare=True)]
    jobs["aaaaaaaa"]["detail"] = "나"
    assert mc.issue_mark(conn) == base
    for change in ({"status": "idle"}, {"waiting_for": "permission prompt"}, {"kind": "interactive"}, {"sid": "t"}):
        reg[:] = [dict(row, **change)]
        assert mc.issue_mark(conn) != base, change
    reg[:] = []
    assert mc.issue_mark(conn) != base                               # 세션이 끝났다
    reg[:] = [row]
    jobs["aaaaaaaa"]["tempo"] = "blocked"
    assert mc.issue_mark(conn) != base                               # 글로 물었다
    jobs["aaaaaaaa"]["tempo"] = "active"
    cards.append({"rid": 3})
    assert mc.issue_mark(conn) != base
    cards.clear()
    assert mc.issue_mark(conn) == base
    _halt(conn)
    assert mc.issue_mark(conn) != base
    _halt(conn, why="")
    monkeypatch.setattr(changes, "stamp", lambda: ("b", 99))
    assert mc.issue_mark(conn) != base


def test_unreadable_registry_is_not_a_failure(conn, monkeypatch):
    def broken(*_a, **_k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    monkeypatch.setattr(permask, "card_waits", _boom)
    assert mc.issue_mark(conn) == mc.issue_mark(conn)                # 같은 값이라 60초 셈만 남는다
    assert mc.issue_mark(conn)[2:] == (None, None)


def test_thread_survives_and_is_a_named_daemon(monkeypatch):
    ticks = []

    clock = Clock()

    class C:
        waits = iter([(5, False), (0.5, False), (4.5, False), (1, True)])

        def rest(self, left):
            got = next(self.waits, None)
            if got is None:
                raise SystemExit
            clock.t += got[0]
            ticks.append(round(left, 1))
            return got[1]

        def tick(self):
            ticks.append("tick")
            clock.t += 1                                             # 셈이 1초 걸려도 다음 바퀴는 시작에서 5초 뒤다
            raise ValueError("넘어짐")

        def step(self):
            ticks.append("step")
            raise ValueError("넘어짐")
    with pytest.raises(SystemExit):
        mc._loop(C(), mono=clock)
    assert ticks == [5.0, "tick", 4.0, "step", 3.5, "tick", 4.0, "tick"]
    monkeypatch.setattr(mc, "_loop", lambda c: None)
    th = mc.start_thread(C())
    assert th.name == "menu-count" and th.daemon


# ── 짓기 프로세스에 맡기기 ──────────────────────────────────────────────────────

def test_manager_ask_states():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "n": 2, "fp": "f", "stale": []})
    m = _mgr(proc)
    assert m.ask({"op": "menu-issues"})["n"] == 2 and proc.calls == [{"op": "menu-issues"}]
    proc._ready = False
    assert m.ask({"op": "menu-issues"}) is None                      # 아직 안 떴다 — 콘솔이 센다
    proc._ready = True
    proc.reply = lambda obj, n: None
    with pytest.raises(TimeoutError):
        m.ask({"op": "menu-issues"})
    m.off = "꺼짐"
    assert m.ask({"op": "menu-issues"}) is None
    assert m.stats()["asks"] == 2


def test_manager_ask_steps_back_for_screens(monkeypatch):
    """화면 짓기가 차례를 쥐고 있으면 기다렸다 물러선다 — 그 사이 화면은 막히지 않는다."""
    monkeypatch.setattr(prebuild, "ASK_WAIT_S", 0.05)
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": "b", "fp": "f"})
    m = _mgr(proc)
    assert m.gate.acquire(True, 1)
    with pytest.raises(TimeoutError):
        m.ask({"op": "menu-issues"})
    assert proc.calls == []
    m.gate.release()
    assert _get(m)[0] == 200 and m.ask({"op": "menu-issues"})["ok"]


def test_console_issue_count_prefers_the_worker(conn, monkeypatch):
    asked, kicked = [], []
    rows = [{"key": "issue-3", "iid": 3, "title": "t", "word": "w", "href": "/issues/3"}]
    reply = {"ok": True, "n": 9, "rows": rows, "stale": ["sl-list-0"]}
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=lambda obj: asked.append(obj) or reply))
    monkeypatch.setattr(cache, "kick", lambda n: kicked.append(n) or True)
    assert console._menu_issues() == mc.Tally(9, rows) and kicked == ["sl-list-0"]
    assert asked == [{"op": "menu-issues", "repos": config.repos_mark()}]
    reply = {"ok": False, "error": "캐시 없음: sl-list-0"}
    with pytest.raises(RuntimeError, match="sl-list-0"):
        console._menu_issues()
    _ask(conn, new_issue(conn, "결정"))
    reply = None                                                     # 꺼졌거나 아직 안 떴다
    assert console._menu_issues().n == 1
    monkeypatch.setattr(console, "_PREBUILD", None)
    assert console._menu_issues().n == 1


def test_worker_and_console_give_the_same_tally(conn, monkeypatch):
    """미리 짓기가 꺼졌을 때의 콘솔 안 셈(한 번)과, 짓기 프로세스의 답이 JSON 을 건너온 것이 같다."""
    _ask(conn, new_issue(conn, "결정 하나"))
    _halt(conn)
    calls, real = [], mc.flow.rows
    monkeypatch.setattr(mc.flow, "rows", lambda **k: calls.append(1) or real(**k))
    monkeypatch.setattr(console, "_PREBUILD", None)
    here = console._menu_issues()
    assert len(calls) == 1 and here.n == len(here.rows) == 2
    ask = lambda obj: json.loads(json.dumps(prebuild_worker.handle(json.dumps(obj).encode(), "fp")))       # noqa: E731
    monkeypatch.setattr(console, "_PREBUILD", types.SimpleNamespace(ask=ask))
    assert console._menu_issues() == here


def test_worker_handles_menu_issues(conn):
    _ask(conn, new_issue(conn, "결정"))
    req = json.dumps({"op": "menu-issues", "repos": config.repos_mark()}).encode()
    assert prebuild_worker.handle(req, "fp") == {"ok": True, "n": 1, "rows": mc.issue_count(conn).rows, "fp": "fp", "stale": []}


def test_worker_menu_issues_failures(conn, monkeypatch):
    def miss(more, now, wait=True):
        raise prebuild_worker.CacheMiss("sl-list-0")
    req = json.dumps({"op": "menu-issues"}).encode()
    monkeypatch.setattr(sl, "_assembled", miss)
    got = prebuild_worker.handle(req, "fp")
    assert got["ok"] is False and got["miss"] == "sl-list-0" and got["fp"] == "fp"
    monkeypatch.setattr(sl, "_assembled", _boom)
    assert prebuild_worker.handle(req, "fp")["ok"] is False


def test_real_worker_counts_like_the_screen(conn, tmp_path):
    """진짜 짓기 프로세스 — 화면 요청과 섞여도 같은 프로세스가 둘 다 답하고, 세션 목록 캐시가 없으면 못 셈이다."""
    import test_prebuild_worker as tw
    iid = new_issue(conn, "결정")
    _ask(conn, iid)
    w = tw.Worker(tmp_path, boot=True)
    try:
        def ask():
            w.send_raw(json.dumps({"op": "menu-issues", "repos": config.repos_mark()}).encode())
            return w.read()
        assert ask()["miss"] == "sl-list-0"
        cache.save("sl-list-0", [[], [], 0])
        got = ask()
        assert got["ok"] and got["n"] == 1 and [r["iid"] for r in got["rows"]] == [iid], got
        assert "ok" in w.ask(("/issues", None, True), console.target_ctx(("/issues", None, True)))
        assert ask()["n"] == 1
    finally:
        w.kill()


# ── 주소 ─────────────────────────────────────────────────────────────────────

def test_route_is_json_no_store_and_never_logged(conn, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    _ask(conn, new_issue(conn, "결정"))
    with LiveConsole() as c:
        s, h, b = _raw(c, mc.PATH)
        got = json.loads(b)
        assert s == 200 and h.get("Cache-Control") == "no-store" and h["Content-Type"].startswith("application/json")
        assert isinstance(got["at"], float) and got["n"] == {mc.DECISIONS: 1}
        console.MENU.tick()
        got = json.loads(_raw(c, mc.PATH)[2])
        assert list(got) == ["at", "n"] and got["n"] == {mc.ISSUES: 1, mc.DECISIONS: 1, mc.MERGE: 0}       # 행은 나가지 않는다
        assert not log.exists() or mc.PATH not in log.read_text(encoding="utf-8")
        _raw(c, "/fresh")
    assert "/fresh" in log.read_text(encoding="utf-8")               # 기록 자리는 살아 있다
    assert console.MENU._asked_at is not None


def test_client_gone_leaves_no_line_either(monkeypatch, capsys):
    from test_client_gone import _handler
    h, logged, _sent = _handler(mc.PATH, BrokenPipeError(32, "Broken pipe"), monkeypatch)
    h.do_GET()
    assert logged == [] and "Traceback" not in capsys.readouterr().err


def test_relay_gets_the_same_answer_as_fresh(conn):
    """사외 길 — `/fresh` 와 같은 조건으로 열리고 열쇠(앱 경로)에 접두가 붙지 않는다."""
    _ask(conn, new_issue(conn, "결정"))
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        for path in ("/fresh", mc.PATH):
            s, h, b = relay_request(srv, "GET", path, origin="https://team.example.org")
            assert s == 200 and h["cache-control"] == "no-store", path
    finally:
        srv.server_close()
    assert json.loads(b)["n"] == {mc.DECISIONS: 1}


def test_screens_never_count(conn, monkeypatch):
    """구조(설계 3.8) — 셈 함수가 불리면 터지게 바꿔도 네 화면이 그대로 선다. 주소만 센다."""
    iid = new_issue(conn, "화면 이슈")
    _ask(conn, iid)
    _halt(conn)
    called = []

    def boom(name):
        def f(*_a, **_k):
            called.append(name)
            raise AssertionError(f"화면 길이 {name} 를 불렀다")
        return f
    for name in ("issue_count", "decision_count", "merge_count", "issue_mark"):
        monkeypatch.setattr(mc, name, boom(name))
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    with LiveConsole() as c:
        for path in ("/issues", "/decisions", "/merge", f"/issues/{iid}/talk"):
            s, body = c.get(path)
            assert s == 200 and "내부 오류" not in body and "화면 길이" not in body, path
        assert called == []
        assert json.loads(c.get(mc.PATH)[1])["n"] == {}
    assert called == ["decision_count"]


def test_console_main_starts_the_thread_after_prebuild(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert _no_console_threads.index("menu-count") > _no_console_threads.index("prebuild")
