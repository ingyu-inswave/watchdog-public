"""이 일 지켜보기(이슈 #20791) — 재료 모으기 `facts`·`checking`·`watchable` 과 한 회차 `Worker.once`, 스레드."""
import datetime as dt
import json
import os

import pytest

import flow
import links
import livewatch
import proofask
import sessionlist as sl
import showreg
import tracker
from helpers import new_issue
from livewatch import Facts, Worker

NOW = dt.datetime.now().replace(microsecond=0)


def ago(minutes):
    return NOW - dt.timedelta(minutes=minutes)


def iso(t):
    return t.isoformat(timespec="seconds")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def world(monkeypatch, tmp_path):
    """세션 목록은 비었고 다 모았다. 증거 자리와 확인자 자리는 임시 폴더다."""
    note = {"stale": "", "rows": []}
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: ((note["rows"], [], 0), note["stale"]))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(tmp_path / "proof"))
    monkeypatch.setattr(proofask, "root", lambda: str(tmp_path / "ask"))
    monkeypatch.setattr(livewatch, "_commit_at", lambda probe, iid: None)
    return note


def issue(conn, title="보내기 단추", *, state="doing", body="", done=None, end="", sess=90, parent=None):
    iid = new_issue(conn, title, body=body)
    conn.execute("UPDATE issue SET state=?, done_at=?, end_kind=?, parent_id=? WHERE id=?",
                 (state, iso(ago(done)) if done is not None else None, end, parent, iid))
    if sess is not None:
        conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES(?,'',?,?)", (iid, f"s{iid}", iso(ago(sess))))
    conn.commit()
    return iid


def merge(conn, iid, state, created, updated=None, pan=0, branch="b"):
    rid = conn.execute("INSERT INTO merge_request(issue_id, branch, base, repo, state, created, updated, pan)"
                       " VALUES(?,?,'main','',?,?,?,?)",
                       (iid, f"{branch}{iid}", state, iso(ago(created)), iso(ago(created if updated is None else updated)), pan)).lastrowid
    conn.commit()
    return rid


def decision(conn, iid, minutes):
    did = tracker.add_decision(conn, iid, log_id=None, title="어디로", body="어디로", options=["가", "나"])
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (iso(ago(minutes)), did))
    conn.commit()
    return did


# ── 상태 표(설계서 5절) ─────────────────────────────────────────────────

def fake_row(iid, stage="구현", **kw):
    """`flow.one` 의 행 가운데 `facts` 가 읽는 칸."""
    grp = {"ask_n": 0, "turned": "", "cut": False, "bcode": "", "pc": "", "resv_on": "", "tag": "", "deps": [],
           "held": False, "stopped": False,
           "at": dict.fromkeys(("run", "wait", "asked", "decision", "put", "fail", "merge", "turn", "end"), "")}
    row = {"iid": iid, "stage": {"name": stage}, "asks": False, "lead": "work", "why": "일하는 중", "repair_rid": None,
           "pending": False, "member_ids": [iid], "kind": "", "action": {"kind": "open", "href": ""}, "lim": None,
           "round_said": False, "session": {"live": True}, "ledger": [], "own_code": None}
    at = kw.pop("at", {})
    grp.update(kw.pop("grp", {}))
    grp["at"].update(at)
    return {**row, "grp": grp, **kw}


LIM = {"at": ago(20).timestamp(), "wake_at": (NOW + dt.timedelta(hours=2)).timestamp()}
ASK, REPAIR, BAD = {"asks": True, "lead": "me"}, {"repair_rid": 1, "lead": "bad", "why": "머지 큐 수리 중"}, {"lead": "bad", "why": "머지 실패 · 큐 1"}
PC = {"grp": {"pc": "wait"}, "lead": "wait"}
GONE = {"session": {"live": False}}
PUT = {**GONE, "deferred": True, "lead": "wait", "why": "밀어 둔 결정 2건"}

# 이름, 행의 단계, 행의 사실, 나와야 할 (상태, 단계, 사건)
TABLE = [
    ("답 필요", "구현", {**ASK, "at": {"wait": iso(ago(5))}}, ("ask", 2, "질문")),
    ("권한 요청", "구현", {**ASK, "kind": "perm", "at": {"wait": iso(ago(5))}}, ("ask", 2, "권한 요청")),
    ("머지 승인", "머지", {**ASK, "action": {"kind": "approve", "href": ""}}, ("ask", 4, "머지 승인")),
    ("답이 수리보다 먼저", "머지", {**REPAIR, **ASK}, ("ask", 4, "질문")),
    ("머지가 짐", "머지", REPAIR, ("repair", 4, "시험이 짐")),
    ("수리가 멈춤보다 먼저", "머지", {**BAD, "repair_rid": 1}, ("repair", 4, "시험이 짐")),
    ("머지 실패", "머지", BAD, ("stuck", 4, "머지 실패")),
    ("회차가 끊김", "구현", {"lead": "bad", "why": "회차가 끊김 3시간 2분 전", "grp": {"cut": True}},
     ("stuck", 2, "세션이 끝남, 다시 띄울 차례")),
    ("띄울 차례", "구현", {"lead": "me", "why": "띄울 차례 · 2회차 끝남", "round_said": True}, ("stuck", 2, "세션이 끝남, 다시 띄울 차례")),
    ("닫을 차례", "설계", {"lead": "me", "why": "닫을 차례", "grp": {"turned": "close"}}, ("stuck", 1, "닫을 차례")),
    ("사람 몫 한도", "구현", {"lead": "bad", "why": "계정 한도 · 00:00 풀림", "lim": LIM}, ("stuck", 2, "계정 한도")),
    ("흐른 시간은 뺀다", "구현", {"lead": "bad", "why": "자동 발사가 막힘 12분 전"}, ("stuck", 2, "자동 발사가 막힘")),
    ("머지", "머지", {"lead": "wait", "why": "머지 차례 · 큐 3"}, ("merge", 4, "세션을 띄움")),
    ("머지가 끊김보다 먼저", "머지", {"lead": "lost"}, ("merge", 4, "세션을 띄움")),
    ("PC 가 안 닿음", "구현", {"lead": "lost", "why": "모름"}, ("stuck", 2, "세션이 도는 PC 가 안 닿는다")),
    ("PC 가 시험 자리보다 먼저", "구현", {**PC, "lead": "lost"}, ("stuck", 2, "세션이 도는 PC 가 안 닿는다")),
    ("시험 차례", "구현", PC, ("build", 2, "시험 차례를 기다린다")),
    ("시험 자리가 한도보다 먼저", "구현", {**PC, "lead": "lim", "lim": LIM}, ("build", 2, "시험 차례를 기다린다")),
    ("도는 시험", "구현", {"grp": {"pc": "run"}}, ("build", 2, "세션을 띄움")),
    ("한도", "구현", {"lead": "lim", "why": "00:00 깨움", "lim": LIM}, ("rest", 2, "계정 한도")),
    ("기다림", "설계", {"lead": "wait", "why": "선행 #12 기다림"}, ("rest", 1, "선행 #12 기다림")),
    ("밀어 둔 결정", "구현", {**PUT, "at": {"put": iso(ago(5))}}, ("stuck", 2, "밀어 둔 결정 2건")),
    ("밀어 뒀어도 산 세션", "구현", {**PUT, "session": {"live": True}}, ("rest", 2, "밀어 둔 결정 2건")),
    ("밀어 뒀어도 예약", "구현", {**PUT, "grp": {"resv_on": iso(NOW + dt.timedelta(hours=2))}}, ("rest", 2, "밀어 둔 결정 2건")),
    ("밀어 뒀어도 머지 기다림", "구현", {**PUT, "grp": {"tag": "wait:merge"}}, ("rest", 2, "밀어 둔 결정 2건")),
    ("밀어 뒀어도 선행", "구현", {**PUT, "grp": {"deps": [12]}}, ("rest", 2, "밀어 둔 결정 2건")),
    ("사람이 세움", "구현", {**GONE, "lead": "", "why": "세움 4일", "grp": {"stopped": True}}, ("stuck", 2, "세션을 세움")),
    ("세웠어도 예약", "구현", {**GONE, "lead": "wait", "why": "예약 12-13", "grp": {"stopped": True}}, ("rest", 2, "예약 12-13")),
    ("보류", "구현", {**GONE, "lead": "", "why": "보류", "grp": {"held": True}}, ("stuck", 2, "보류")),
    ("보류가 세움보다 먼저", "구현", {**GONE, "lead": "", "why": "보류", "grp": {"held": True, "stopped": True}}, ("stuck", 2, "보류")),
    ("보류가 선행보다 먼저", "구현", {**GONE, "lead": "wait", "why": "선행 #12 기다림", "grp": {"held": True, "deps": [12]}},
     ("stuck", 2, "보류")),
    ("보류했어도 산 세션", "구현", {"lead": "work", "grp": {"held": True}}, ("build", 2, "세션을 띄움")),
    ("설계", "설계", {}, ("design", 1, "세션을 띄움")),
    ("구현", "구현", {}, ("build", 2, "세션을 띄움")),
    ("단계 모름", "단계 모름", {}, ("none", 0, "세션을 띄움")),
    ("열린 채 끝남", "끝남", {}, ("none", 0, "세션을 띄움")),
]


@pytest.mark.parametrize("case", TABLE, ids=[c[0] for c in TABLE])
def test_mood_table(conn, monkeypatch, case):
    _name, stage, kw, want = case
    iid = issue(conn)
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i, stage, **json.loads(json.dumps(kw))))
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.step, f.event) == want
    livewatch.face(f)       # 어느 상태든 글이 지어진다


def test_resume_only_within_a_day(conn, monkeypatch):
    iid, kw = issue(conn), {"lead": "wait", "why": "예약 12-31 12:00 · 뜨면 먼저"}
    for hours, want in ((3, True), (30, False), (-1, False)):
        when = NOW + dt.timedelta(hours=hours)
        monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i, **kw, grp={"resv_on": iso(when)}))
        f = livewatch.facts(conn, iid, NOW)
        assert (f.mood, f.resume_at) == ("rest", when if want else None)


def test_last_event_is_the_latest(conn, monkeypatch):
    iid = issue(conn)
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i))
    monkeypatch.setattr(livewatch, "_commit_at", lambda probe, i: ago(40))
    assert livewatch.facts(conn, iid, NOW).event == "커밋"
    merge(conn, iid, "canceled", 30)
    f = livewatch.facts(conn, iid, NOW)
    assert (f.event, f.event_at) == ("머지 요청", ago(30))
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i, session={"live": False}, at={"end": iso(ago(10))}))
    assert livewatch.facts(conn, iid, NOW).event == "세션이 끝남"


# ── 진짜 재료로 ─────────────────────────────────────────────────────────

def test_real_decision_asks(conn):
    iid = issue(conn)
    did = decision(conn, iid, 12)
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.event, f.event_at, f.ask_url) == ("ask", "결정 1건", ago(12), f"/decisions?d={did}")


def test_real_deferred_decision_is_stuck(conn):
    """밀어 둔 결정만 남으면 저절로 이어 갈 것이 없다. 예약이 있으면 쉬는 중이다."""
    iid = issue(conn)
    did = decision(conn, iid, 30)
    conn.execute("UPDATE issue_decision SET deferred_at=? WHERE id=?", (iso(ago(10)), did))
    conn.commit()
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.event, f.event_at) == ("stuck", "밀어 둔 결정 1건", ago(10))
    conn.execute("UPDATE issue SET resv_at=? WHERE id=?", ((NOW + dt.timedelta(days=3)).date().isoformat(), iid))
    conn.commit()
    assert livewatch.facts(conn, iid, NOW).mood == "rest"


def test_real_hold_is_stuck_but_machine_hold_is_not(conn, monkeypatch):
    iid = issue(conn, state="hold")
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.event) == ("stuck", "보류")
    import pan_ledger
    monkeypatch.setattr(pan_ledger, "wait_hold_is_ours", lambda c, i: True)     # 관제소가 세운 기다림 보류
    assert livewatch.facts(conn, iid, NOW).mood != "stuck"


def test_pending_list_is_not_measured(conn, world):
    iid = issue(conn)
    world["stale"] = sl.PENDING
    assert livewatch.facts(conn, iid, NOW) is None
    assert livewatch.facts(conn, 987654, NOW) is None


def ledger(*states):
    n = len(states)
    return "<!-- 이정표:시작 -->\n" + "".join(
        f"### 판 {k}/{n} — 일 {k}\n" + (f"상태: {s}\n" if s else "") for k, s in enumerate(states, 1)) + "<!-- 이정표:끝 -->\n"


@pytest.mark.parametrize("there,lost,mood", [(False, False, "landed"), (True, False, "stuck"), (False, True, "stuck")])
def test_a_folder_removed_at_landing_is_not_an_unreadable_one(conn, monkeypatch, tmp_path, there, lost, mood):
    """머지 큐가 지운 작업 폴더가 목록의 기억에 남아 있어도 착지한 일은 끝이다. 정말 못 읽는 폴더와 목록을 모르는 PC 는 끝이라고 하지 않는다."""
    iid = issue(conn)
    merge(conn, iid, "merged", 5, updated=1)
    path = tmp_path / f"i{iid}-work"
    if there:
        path.mkdir()
    monkeypatch.setattr(links, "folder_state", lambda repo, at: "?")
    monkeypatch.setattr(links.Probe, "issue_folders", lambda self, i: [("demo", str(path))] if int(i) == iid else [])
    monkeypatch.setattr(links.Probe, "lost_issues", lambda self: frozenset({iid} if lost else ()))
    assert livewatch.facts(conn, iid, NOW).mood == mood


def test_landed_with_pans_left_goes_on(conn):
    iid = issue(conn, body=ledger("", "진행", ""))
    merge(conn, iid, "merged", 30, 20, pan=1)
    f = livewatch.facts(conn, iid, NOW)
    assert f.mood not in livewatch._ENDS and (f.step, f.pan) == (2, (2, 3))


def ends(conn, end, *, merged=False, **kw):
    iid = issue(conn, state="done", done=10, end=end, sess=74, **kw)
    if merged:
        merge(conn, iid, "merged", 12, 4)
    return iid, livewatch.facts(conn, iid, NOW)


@pytest.mark.parametrize("end,merged,mood,took", [
    ("완료", True, "landed", 70), ("절단", True, "landed", 70), ("완료", False, "nomerge", 64),
    ("절단", False, "dropped", 64), ("인계", False, "handoff", 64), ("인계", True, "handoff", 70)])
def test_ends(conn, end, merged, mood, took):
    iid, f = ends(conn, end, merged=merged)
    assert (f.mood, f.took_min, f.report) == (mood, took, 0)
    rid = conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES(?,?,?)", (iid, "리포트", iso(NOW))).lastrowid
    conn.commit()
    assert livewatch.facts(conn, iid, NOW).report == rid


def test_closed_before_landing_is_still_merging(conn):
    iid = issue(conn, state="done", done=10, end="완료")
    merge(conn, iid, "approved", 12)
    assert livewatch.facts(conn, iid, NOW).mood == "merge"


def test_closed_with_followup_ends_itself(conn):
    """닫혔고 후속이 열린 이슈 — 목록의 행은 후속의 것이지만 알림은 이 이슈의 끝을 말하고 후속으로 안 옮겨 간다."""
    iid = issue(conn, state="done", done=10, end="인계", sess=74)
    kid = issue(conn, "후속", parent=iid)
    f = livewatch.facts(conn, iid, NOW)
    assert (f.issue_id, f.mood, f.next_id) == (iid, "handoff", kid)


@pytest.mark.parametrize("state,mood", [("approved", "merge"), ("waiting", "ask"), ("failed", "stuck"), ("merged", "landed")])
def test_not_own_row_uses_own_material(conn, monkeypatch, state, mood):
    """`flow.one` 이 다른 이슈의 행을 내면 그 이슈의 머지 요청만으로 잰다."""
    iid = issue(conn, state="done", done=10, end="완료")
    kid = issue(conn, "후속", parent=iid)
    merge(conn, iid, state, 12, 5)
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(kid))
    f = livewatch.facts(conn, iid, NOW)
    assert (f.issue_id, f.mood) == (iid, mood)


def test_not_own_row_repair(conn, monkeypatch, world):
    iid = issue(conn, state="done", done=10, end="완료")
    rid = merge(conn, iid, "failed", 12, 5)
    world["rows"] = [{"origin": "repair", "group": "work", "label": f"merge-{rid}-x"}]
    monkeypatch.setattr(flow, "one", lambda c, i, **k: None)
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.step, f.event_at) == ("repair", 4, ago(5))


# ── 확인 ────────────────────────────────────────────────────────────────

def proof(root, name, minutes, *more):
    d = root.joinpath(name, *more)
    d.mkdir(parents=True)
    p = d / ("launch.json" if root.name == "ask" else "prompt.json")
    p.write_text("{}")
    t = ago(minutes).timestamp()
    os.utime(p, (t, t))


def seal(conn, old, new):
    import migrate
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES(?,?,?,?,'')",
                 (migrate.SEAL_KIND, old, new, json.dumps({"url": f"/issues/{new}"})))
    conn.commit()


def test_checking_without_evidence(conn, tmp_path):
    iid = issue(conn)
    proof(tmp_path / "proof", f"{iid}9-b", 5, "check", "1")         # 번호가 이어지는 다른 이슈
    assert livewatch.checking(conn, iid) is False


def test_checking_after_and_before_landing(conn, tmp_path):
    a, b = issue(conn), issue(conn)
    proof(tmp_path / "proof", f"{a}-b", 5, "check", "1")
    assert livewatch.checking(conn, a) is True                       # 착지가 없다
    merge(conn, a, "merged", 30, 20, pan=1)
    assert livewatch.checking(conn, a) is True
    proof(tmp_path / "proof", f"{b}-b", 25, "check", "1")
    merge(conn, b, "merged", 30, 20, pan=1)
    assert livewatch.checking(conn, b) is False


def test_checking_by_api_round(conn, tmp_path):
    iid = issue(conn)
    proof(tmp_path / "ask", str(iid), 5, "1")
    assert livewatch.checking(conn, iid) is True


def test_checking_reads_number_before_promotion(conn, tmp_path):
    old, new = issue(conn), issue(conn)
    seal(conn, old, new)
    proof(tmp_path / "proof", f"{old}-b", 5, "check", "1")
    assert livewatch.checking(conn, new) is True


def test_checking_makes_the_step(conn, monkeypatch, tmp_path):
    iid = issue(conn)
    proof(tmp_path / "proof", f"{iid}-b", 5, "check", "1")
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i))
    f = livewatch.facts(conn, iid, NOW)
    assert (f.mood, f.step) == ("check", 3)
    monkeypatch.setattr(flow, "one", lambda c, i, **k: fake_row(i, "설계"))
    assert livewatch.facts(conn, iid, NOW).step == 1


def test_watchable(conn):
    on, never, shut = issue(conn), issue(conn, sess=None), issue(conn, state="done", done=1, end="완료")
    for name in ("설계", "구현", "머지", "단계 모름"):
        assert livewatch.watchable(conn, on, {"name": name}) is True
    for name in ("시작 전", "내보내기", "쓸 수 있음", "끝남"):
        assert livewatch.watchable(conn, on, {"name": name}) is False
    assert livewatch.watchable(conn, on, None) is False
    assert livewatch.watchable(conn, never, {"name": "구현"}) is False
    assert livewatch.watchable(conn, shut, {"name": "단계 모름"}) is False
    assert livewatch.watchable(conn, shut, {"name": "머지"}) is True


def test_commit_time_only_beyond_base(monkeypatch, tmp_path):
    import config
    from helpers import git
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "처음")
    git(tmp_path, "checkout", "-q", "-b", "w")
    monkeypatch.setattr(config, "merge_repo", lambda key: {"base": "main"})

    class P:
        issue_folders = staticmethod(lambda iid: [("r", str(tmp_path)), ("r", str(tmp_path / "없음"))])
    assert REAL_COMMIT_AT(P, 1) is None
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "일")
    want = int(git(tmp_path, "log", "-1", "--format=%ct").strip())
    assert REAL_COMMIT_AT(P, 1) == dt.datetime.fromtimestamp(want)


REAL_COMMIT_AT = livewatch._commit_at


# ── 회차 ────────────────────────────────────────────────────────────────

class Lists:
    """세션 목록 손잡이 대역 — 기본은 늘 방금 모은 목록이다."""

    def __init__(self):
        self.at, self.asked, self.working = float("inf"), 0, False

    def started(self):
        return self.at

    def busy(self):
        return self.working

    def refresh(self):
        self.asked += 1


class Rig:
    """가짜 재료와 가짜 보내기를 꽂은 `Worker`."""

    def __init__(self, conn, iid):
        self.conn, self.iid, self.ok, self.mark = conn, iid, True, 0
        self.sent, self.counts, self.marks, self.lists = [], 0, 0, Lists()
        self.f = Facts(iid, "일", "build", 2, event="커밋", event_at=NOW)
        self.restart()

    def restart(self):
        self.w = Worker(self.send, mark=self.look, facts=self.facts, lists=self.lists)

    def send(self, row, face, ring, now, only=None):
        self.sent.append((face.title, ring))
        self.last = row, face
        return self.ok

    def look(self, conn):
        self.marks += 1
        return self.mark

    def facts(self, conn, iid, now):
        self.counts += 1
        return self.f and livewatch.dataclasses.replace(self.f, issue_id=iid)

    def to(self, **kw):
        self.f, self.mark = livewatch.dataclasses.replace(self.f, **kw), self.mark + 1

    def at(self, minutes):
        return self.w.once(self.conn, NOW + dt.timedelta(minutes=minutes))

    def row(self):
        return dict(self.conn.execute("SELECT * FROM live_watch ORDER BY id DESC LIMIT 1").fetchone())


@pytest.fixture
def rig(conn):
    for k in ("notify.quiet_from", "notify.quiet_to"):      # 밤에 돌려도 끝이 울린다
        tracker.setting_set(conn, k, "00:00")
    iid = issue(conn)
    livewatch.start(conn, iid, NOW)
    return Rig(conn, iid)


def test_no_watch_reads_nothing(conn):
    r = Rig(conn, 7)
    assert r.at(0) == "idle" and (r.marks, r.counts, r.sent) == (0, 0, [])


def test_state_change_goes_at_once(rig):
    assert rig.at(0) == "sent" and rig.at(1) == "same"
    rig.to(mood="merge", step=4)
    assert rig.at(1.4) == "sent"
    assert (rig.row()["mood"], rig.row()["step"], rig.row()["since"]) == ("merge", 4, iso(NOW + dt.timedelta(minutes=1.4)))
    assert [ring for _t, ring in rig.sent] == [False, False]


def test_event_only_change_waits_15_min(rig):
    rig.at(0)
    rig.to(event_at=NOW + dt.timedelta(minutes=3))
    assert [rig.at(m) for m in (3, 10, 14.9, 15, 16)] == ["same", "same", "same", "sent", "same"]


def test_alive_every_30_min(rig):
    rig.at(0)
    got = [m for m in range(1, 91) if rig.at(m) == "sent"]
    assert got == [30, 60, 90]


def test_recount_only_on_sign_or_two_minutes(rig):
    for sec in range(0, 101, 20):
        rig.at(sec / 60)
    assert rig.counts == 1
    rig.at(2)
    assert rig.counts == 2
    rig.mark += 1
    rig.at(2.3)
    assert rig.counts == 3


def test_waits_for_a_list_newer_than_the_sign(rig):
    rig.lists.at = (NOW - dt.timedelta(minutes=5)).timestamp()      # 보는 창이 없어 묵은 목록
    assert rig.at(0) == "same" and (rig.counts, rig.lists.asked, rig.w.waiting) == (0, 1, True)
    rig.lists.working = True
    rig.at(0.05)
    assert rig.lists.asked == 1 and rig.w.waiting
    rig.lists.working, rig.lists.at = False, NOW.timestamp()
    assert rig.at(0.1) == "sent" and not rig.w.waiting
    rig.mark += 1
    assert rig.at(1) == "same" and rig.counts == 1 and rig.lists.asked == 2
    assert rig.at(5) == "same" and rig.counts == 2                  # 새 목록이 끝내 안 오면 있는 것으로 센다


def test_pending_list_keeps_last_face(rig):
    rig.at(0)
    before, f = rig.row(), rig.f
    rig.f, rig.mark = None, 9
    assert [rig.at(m) for m in (1, 31, 60)] == ["same"] * 3
    assert len(rig.sent) == 1 and rig.row() == before
    rig.f = f
    assert rig.at(61) == "sent"


def test_restart_continues_without_resending(rig):
    rig.at(0)
    rig.restart()
    assert rig.at(1) == "same" and rig.counts == 2
    assert rig.at(30) == "sent"


def test_end_rings_once_and_is_written_first(rig):
    rig.at(0)
    rig.to(mood="landed", step=0, took_min=5)
    seen = []
    real = rig.w._send
    rig.w._send = lambda row, *a: (seen.append(row["state"]), real(row, *a))[1]
    assert rig.at(1) == "end" and seen == ["done"]
    assert rig.sent[-1] == ("끝났다 · 머지까지 마침", True)
    assert (rig.row()["why"], rig.row()["step"], rig.row()["ended"]) == ("landed", 2, iso(NOW + dt.timedelta(minutes=1)))
    assert [rig.at(m) for m in (2, 3, 40)] == ["idle"] * 3 and len(rig.sent) == 2


def test_end_quiet_by_setting(rig):
    tracker.setting_set(rig.conn, "watch.end_ring", "quiet")
    rig.to(mood="nomerge", step=0)
    assert rig.at(0) == "end" and rig.sent == [("끝났다 · 머지할 것 없음", False)]


def test_restart_does_not_ring_twice(rig):
    """끝을 적고 보내기가 졌다. 콘솔이 다시 떠도 소리 없이만, 세 번까지만 다시 보낸다."""
    rig.at(0)
    rig.to(mood="landed", step=0)
    rig.ok = False
    assert rig.at(1) == "end"
    rig.restart()
    for m in range(2, 60):
        rig.at(m)
    assert [ring for _t, ring in rig.sent[1:]] == [True, False, False, False] and rig.row()["tries"] == 3
    assert {t for t, _r in rig.sent[1:]} == {"끝났다 · 머지까지 마침"}


def test_late_end_stops_after_success_and_after_other_watch(rig):
    rig.to(mood="landed", step=0)
    rig.ok = False
    rig.at(0)
    rig.ok = True
    assert [rig.at(m) for m in (0.5, 1, 2, 3)] == ["idle", "sent", "idle", "idle"]


def test_old_unsent_end_is_left(rig):
    rig.to(mood="landed", step=0)
    rig.ok = False
    rig.at(0)
    rig.ok = True
    assert rig.at(13 * 60) == "idle" and len(rig.sent) == 1


def test_over_at_until(rig):
    rig.at(0)
    assert rig.at(12 * 60 - 1) == "sent" and rig.at(12 * 60) == "over"
    assert rig.sent[-1] == ("시간이 다 됐다 · 일은 구현 중", False)
    row = rig.row()
    assert (row["state"], row["why"], row["mood"], row["step"]) == ("over", "time", "build", 2)
    assert livewatch.more(rig.conn, row["id"], NOW + dt.timedelta(hours=12, minutes=5))
    assert rig.at(12 * 60 + 6) == "sent" and rig.sent[-1][0].startswith("구현 중")


def test_end_wins_over_until(rig):
    rig.at(0)
    rig.to(mood="landed", step=0)
    assert rig.at(12 * 60 + 5) == "end"


def test_over_even_if_never_measured(rig):
    rig.f = None
    assert rig.at(12 * 60 + 5) == "same" and rig.at(12 * 60 + 10) == "over"
    assert rig.sent == [("시간이 다 됐다", False)]


def test_unknown_stage_inherits(rig):
    rig.at(0)
    rig.to(mood="none", step=0)
    assert rig.at(1) == "same"                                      # 같은 글이라 다시 안 보낸다
    rig.to(mood="stuck", step=0, event="x")
    assert rig.at(2) == "sent" and rig.sent[-1][0] == "멈췄다 · 구현에서"


def test_failed_send_retries_after_a_minute(rig):
    rig.ok = False
    assert rig.at(0) == "same" and rig.at(0.5) == "same" and len(rig.sent) == 1
    rig.ok = True
    assert rig.at(1) == "sent" and rig.at(2) == "same"


def test_stopped_while_counting_sends_nothing(rig):
    real = rig.w._facts

    def slow(conn, iid, now):
        livewatch.stop(conn, iid=iid, why="page", now=now)
        return real(conn, iid, now)
    rig.w._facts = slow
    assert rig.at(0) == "idle" and rig.sent == [] and rig.row()["state"] == "off"


def test_since_is_when_the_stage_began(rig):
    rig.conn.execute("INSERT INTO issue_stage_log(issue_id, at, to_stage, kind, ref, acc, by, noted) VALUES(?,?,'구현','snap','r','snap','','')",
                     (rig.iid, iso(ago(70))))
    rig.conn.commit()
    rig.at(0)
    assert rig.row()["since"] == iso(ago(70))
    rig.to(mood="ask", event="결정 1건", event_at=NOW + dt.timedelta(minutes=2))
    rig.at(3)
    assert rig.row()["since"] == iso(NOW + dt.timedelta(minutes=2))
    rig.to(mood="build")
    rig.at(9)
    assert rig.row()["since"] == iso(NOW + dt.timedelta(minutes=9))


def test_promoted_number_followed(rig):
    rig.at(0)
    new = issue(rig.conn, "팀 이슈")
    seal(rig.conn, rig.iid, new)
    assert rig.at(1) == "sent"
    assert rig.last[0]["issue_id"] == new and f"#{new} " in rig.last[1].body and rig.row()["state"] == "on"


def test_real_worker_ends_closed_issue(conn):
    """진짜 `facts` 로 한 바퀴 — 닫히고 후속이 열린 이슈가 제 끝을 보낸다."""
    for k in ("notify.quiet_from", "notify.quiet_to"):       # 조용한 시간에 돌려도 끝은 울린다
        tracker.setting_set(conn, k, "00:00")
    iid = issue(conn, state="done", done=10, end="인계", sess=74)
    kid = issue(conn, "후속", parent=iid)
    livewatch.start(conn, iid, NOW)
    sent = []
    w = Worker(lambda row, face, ring, now: sent.append((face.title, face.body, ring)) or True, mark=lambda c: 0, lists=Lists())
    assert w.once(conn, NOW) == "end"
    assert sent[0][0] == "끝났다 · 남은 일은 다른 이슈로" and f"#{kid}" in sent[0][1] and sent[0][2] is True


# ── 스레드 ──────────────────────────────────────────────────────────────

# ── 다시 켠 지켜보기, 그만둔 뒤의 늦은 글, 번호가 바뀐 이슈 ─────────────────

@pytest.mark.parametrize("after", [0.5, 40])
def test_more_does_not_repeat_the_time_over_note(rig, after):
    """「12시간 더」 뒤에 앞의 「시간이 다 됐다」를 다시 보내지 않는다 — 세션 목록이 묵었으면 새 목록을 기다린다."""
    at = lambda m: (NOW + dt.timedelta(minutes=m)).timestamp()  # noqa: E731
    rig.lists.at = at(0)
    rig.at(0)
    rig.lists.at = at(721)
    assert rig.at(721) == "over"
    assert livewatch.more(rig.conn, rig.row()["id"], NOW + dt.timedelta(minutes=721 + after))
    n = len(rig.sent)
    for m in (0, 0.1):
        rig.at(721 + after + m)
        assert (rig.row()["state"], rig.row()["mood"]) == ("on", "build")
    rig.lists.at = at(721 + after + 0.2)
    rig.at(721 + after + 0.2)
    assert {t for t, _r in rig.sent[n:]} == {"구현 중 · 확인, 머지 남음"} and rig.row()["mood"] == "build"


def test_stopped_while_counting_the_same_face_sends_nothing(rig):
    """단계가 그대로여도, 세는 사이 그만뒀으면 안 보낸다."""
    rig.at(0)
    real = rig.facts

    def slow(conn, iid, now):
        livewatch.stop(conn, iid=iid, why="page", now=NOW)
        return real(conn, iid, now)
    rig.facts = slow
    rig.restart()
    assert rig.at(31) == "idle" and len(rig.sent) == 1


@pytest.mark.parametrize("swap", [False, True])
def test_stopped_while_sending_is_taken_down_again(rig, monkeypatch, swap):
    downs = []
    monkeypatch.setattr(livewatch.apppush, "watch_clear", lambda: downs.append(1))
    other = issue(rig.conn, "다른 일")
    real = rig.send

    def slow(row, face, ring, now, only=None):
        if swap:
            livewatch.start(rig.conn, other, NOW)
        else:
            livewatch.stop(rig.conn, iid=rig.iid, why="page", now=NOW)
            livewatch._take_down(rig.conn)      # 거두기가 늦은 글보다 먼저 나갔다
        return real(row, face, ring, now)
    rig.w._send = slow
    assert rig.at(0) == "idle"
    livewatch._take_down(rig.conn)
    assert len(downs) == (0 if swap else 2)


@pytest.mark.parametrize("case,mood", [("left", "build"), ("landed", "landed"), ("approved", "merge"), ("failed", "stuck")])
def test_promoted_issue_is_judged_with_its_old_requests(conn, case, mood):
    """올리기 전 번호로 낸 머지 요청은 옛 번호에 남는다."""
    old = issue(conn, state="done", done=300)
    if case == "left":
        new = issue(conn, body=ledger("대기", "대기"))
        merge(conn, old, "merged", 20, 15, pan=1)
    else:
        new = issue(conn, state="done", done=10, end="완료")
        merge(conn, old, {"landed": "merged"}.get(case, case), 20, 15)
    seal(conn, old, new)
    f = livewatch.facts(conn, new, NOW)
    assert (f.issue_id, f.mood) == (new, mood)
    if case == "failed":
        assert f.event == "머지 실패"


def test_open_promoted_issue_waiting_for_its_old_merge(conn, monkeypatch):
    """목록 행은 옛 번호의 요청을 몰라 「띄울 차례」라 하지만, 머지 차례를 기다리는 중이다."""
    old, new = issue(conn, state="done", done=300), issue(conn)
    merge(conn, old, "approved", 20)
    seal(conn, old, new)
    monkeypatch.setattr(flow, "one", lambda c, i, **kw: fake_row(i, lead="me", why="띄울 차례 · 2회차 끝남", round_said=True))
    assert livewatch.facts(conn, new, NOW).mood == "merge"


@pytest.mark.parametrize("what", ["decision", "perm"])
def test_promoted_issue_in_merge_still_asks_first(conn, monkeypatch, what):
    """옛 번호의 요청이 머지 차례여도 새 번호의 열린 물음이 먼저다."""
    old, new = issue(conn, state="done", done=300), issue(conn)
    merge(conn, old, "approved", 20)
    seal(conn, old, new)
    if what == "decision":
        decision(conn, new, 3)                  # 진짜 목록 행으로 잰다
        event = "결정 1건"
    else:
        monkeypatch.setattr(flow, "one", lambda c, i, **kw: fake_row(i, **ASK, kind="perm", at={"wait": iso(ago(3))}))
        event = "권한 요청"
    f = livewatch.facts(conn, new, NOW)
    assert (f.mood, f.step, f.event, f.event_at) == ("ask", 4, event, ago(3))


def test_unmeasured_landing_with_pans_left_is_not_the_end(conn, monkeypatch):
    iid = issue(conn, body=ledger("대기", "대기"))
    merge(conn, iid, "merged", 20, 15, pan=1)
    monkeypatch.setattr(flow, "one", lambda c, i, **kw: fake_row(i, "단계 모름", ledger=livewatch_pans(conn, i)))
    assert livewatch.facts(conn, iid, NOW).mood not in livewatch._ENDS


def livewatch_pans(conn, iid):
    import pan_ledger
    return pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])


def test_facts_that_keep_failing_still_time_out(rig, capsys):
    def boom(conn, iid, now):
        raise RuntimeError("못 셌다")
    rig.at(0)
    rig.facts = boom
    rig.restart()
    assert rig.at(5) == "same" and capsys.readouterr().err.count("RuntimeError") == 1
    assert rig.at(725) == "same" and rig.at(731) == "over"


def test_deleted_issue_is_dropped_quietly(rig):
    rig.at(0)
    livewatch._DOWN.clear()
    rig.conn.execute("DELETE FROM issue_session WHERE issue_id=?", (rig.iid,))
    rig.conn.execute("DELETE FROM issue WHERE id=?", (rig.iid,))
    rig.conn.commit()
    assert rig.at(1) == "idle" and len(rig.sent) == 1
    assert (rig.row()["state"], rig.row()["why"]) == ("off", "gone") and livewatch._DOWN.is_set()


@pytest.mark.parametrize("mood,title", [("landed", "끝났다 · 머지까지 마침"), ("over", "시간이 다 됐다 · 일은 구현 중")])
def test_unsent_end_goes_out_after_restart_without_facts(rig, mood, title):
    rig.at(0)
    rig.ok = False
    if mood == "over":
        assert rig.at(721) == "over"
    else:
        rig.to(mood=mood, step=2)
        assert rig.at(721) == "end"
    rig.ok, rig.f = True, None          # 다시 뜬 콘솔은 아직 세션 목록을 못 모았다
    rig.restart()
    assert rig.at(723) == "sent" and rig.sent[-1] == (title, False) and rig.row()["tries"] == 1


def test_loop_survives_and_closes(monkeypatch, capsys):
    class Stop(BaseException):
        pass

    class Bad:
        waiting = False

        def once(self, conn, now):
            self.conn = conn
            raise RuntimeError("깨짐")
    bad, waits = Bad(), []

    def wait(sec):
        waits.append(sec)
        bad.waiting = True
        if len(waits) == 2:
            raise Stop
    with pytest.raises(Stop):
        livewatch._loop(bad, wait=wait)
    assert waits == [livewatch.TICK_SEC, livewatch.NEAR_SEC]
    assert capsys.readouterr().err.count("live-watch: 회차 실패 — RuntimeError: 깨짐") == 2
    with pytest.raises(Exception, match="closed"):
        bad.conn.execute("SELECT 1")


def test_kick_wakes(monkeypatch):
    livewatch._KICK.clear()
    livewatch.kick()
    assert livewatch._KICK.wait(0)
    livewatch._KICK.clear()


def test_console_main_starts_the_live_watch(monkeypatch, _no_console_threads):
    import helpers
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "live-watch" in _no_console_threads
    monkeypatch.setattr(livewatch, "start_thread", lambda: "th")
    assert helpers._REAL_LIVE_WATCH() == "th"
