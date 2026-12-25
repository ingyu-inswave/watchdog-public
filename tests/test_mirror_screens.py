"""화면이 세션의 PC 와 「모름」을 말한다(이슈 #20676 판 3) — 세션 목록, 이슈 목록, 대화의 머리와 작성칸, 상태 표시줄.

`w1` 은 닿는 다른 PC, `w2` 는 190초째 닿지 않는 PC, 나머지는 이 PC 다. 거울은 진짜 `mirror.Sink` 로 짓는다(`test_mirror_read.Pc`)."""
import datetime as dt
import json
import os
import re
import threading
import time

import pytest

import codesend
import dispatch
import helpers
import flow_view
import mirror
import pcmark
import sessguard
import sessionlist
import statusbar
import talkview
import tracker
import wdhome
from test_mirror_read import Pc, far_row
from transcript_data import answer, lines, tool_use, turn_end, turn_user

AGENTS = helpers._REAL_AGENTS
HERE, NEAR, LOST, FREE, GONE = (f"{c * 8}-1111-4222-8333-944455556666" for c in "abcde")
LOST_FOR = 190
LOST_SAY = "w2 가 3분째 닿지 않는다 · 마지막 값"
AWAY_SAY = "이 세션은 w1 에 있다 — 여기서는 볼 수만 있다"


def z(ago):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def record(sid, *, ended=False):
    """일하는 중(열린 도구)이거나 턴이 끝난 기록."""
    tail = [answer("다 했다.", ts=z(40)), turn_end(ts=z(39))] if ended else [tool_use("Bash", f"t-{sid[:4]}", {"command": "ls"}, ts=z(20))]
    return lines([turn_user("일 해 줘", f"p-{sid[:4]}", ts=z(600)), *tail])


def busy(sid, **kw):
    return far_row(sid, status="busy", status_at=int((time.time() - 20) * 1000), started_at=int((time.time() - 600) * 1000), **kw)


class Scene:
    """한 관제소의 이슈와 세션 — `far()` 를 부르기 전에는 다른 PC 가 없다."""

    def __init__(self, conn, tmp_path, monkeypatch):
        self.conn, self.projects, self.alive, self.iid = conn, tmp_path / "projects", {}, {}
        monkeypatch.setattr(sessguard, "proc_start", self.alive.get)
        monkeypatch.setattr(dispatch, "agents", AGENTS)
        self.mine = []
        monkeypatch.setattr(dispatch, "_claude_agents", lambda: [dict(r) for r in self.mine])

    def issue(self, key, sid, title, pc="", ago=600):
        iid = self.iid[key] = tracker.create(self.conn, title, size="M")
        tracker.add_session(self.conn, iid, f"#{iid} 1회 {title}", claude_sid=sid, bg_id=sid[:8], pc=pc)
        tracker.update(self.conn, iid, state="doing")
        at = (dt.datetime.now() - dt.timedelta(seconds=ago)).strftime("%Y-%m-%dT%H:%M:%S")
        self.conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (at, iid))
        self.conn.commit()
        return iid

    def here(self, sid, pid=11, *, ended=False):
        self.alive[pid] = "100"
        root = sessguard.root()
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, f"{pid}.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "sessionId": sid, "procStart": "100", "status": "idle" if ended else "busy", "kind": "bg", "jobId": sid[:8],
                       "statusUpdatedAt": int((time.time() - 20) * 1000)}, f)
        self.mine.append({"id": sid[:8], "sid": sid, "name": "", "kind": "background", "cwd": "", "state": "working", "status": "busy",
                          "pid": str(pid), "startedAt": ""})
        p = self.projects / "-home-here" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(record(sid, ended=ended), encoding="utf-8")

    def far(self):
        """w1 에 이슈 세션과 이슈 없는 세션, 190초째 닿지 않는 w2 에 이슈 세션."""
        w1, w2 = Pc("w1"), Pc("w2")
        w1.record(NEAR, record(NEAR))
        w1.record(FREE, record(FREE))
        w2.record(LOST, record(LOST))
        w1.live(busy(NEAR), busy(FREE, name="로그 정리"))
        w2.live(busy(LOST), age=LOST_FOR)
        return w1, w2

    def rows(self):
        (rows, _notes, _hid), _stale = sessionlist._assembled(False, dt.datetime.now())
        return {r["key"]: r for r in rows}

    def sessions(self):
        return sessionlist.render_list_fragment({}, now=dt.datetime.now())

    def issues(self):
        return flow_view.render_list_fragment("t", now=dt.datetime.now())

    def flow(self, key, **kw):
        code, h = talkview.render_flow(self.conn, self.iid[key], sid="", token="t", agents={a["id"]: a for a in dispatch.agents()}, registry=sessguard.registry_rows(), **kw)
        assert code == 200
        return h

    def page(self, key):
        code, h = talkview.render_page("t", self.iid[key], agents={a["id"]: a for a in dispatch.agents()}, registry=sessguard.registry_rows())
        assert code == 200
        return h


@pytest.fixture
def scene(conn, tmp_path, monkeypatch):
    d = tmp_path / "wd"
    d.mkdir()
    monkeypatch.setenv(wdhome.ENV, str(d))
    for memo in (mirror._live, mirror._index, sessguard._JOBS):
        memo.clear()
    s = Scene(conn, tmp_path, monkeypatch)
    s.issue("here", HERE, "여기서 도는 일")
    s.here(HERE)
    return s


@pytest.fixture
def three(scene):
    scene.issue("near", NEAR, "다른 PC 의 일", pc="w1")
    scene.issue("lost", LOST, "모르는 PC 의 일", pc="w2")
    scene.pcs = scene.far()
    return scene


def item(html, sid):
    """세션 목록의 그 세션 행 하나."""
    return re.search(rf'<div class="sl-item[^"]*"[^>]*data-key="{sid[:8]}".*?(?=<div class="sl-item|</section>|$)', html, re.S)[0]


def flow_row(html, iid):
    """이슈 목록의 그 이슈 행 하나."""
    return re.search(rf'<div class="wf-row[^>]*data-key="issue-{iid}".*?(?=<div class="wf-row|<section|$)', html, re.S)[0]


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def attr(html, name):
    m = re.search(rf'<div class="sc-frag"[^>]* {name}="([^"]*)"', html)
    return m and m[1]


def sql_of(monkeypatch, fn):
    """`fn` 이 이 스레드에서 여는 모든 연결의 SQL 문 — 요청 밖 갱신 스레드의 것은 안 센다."""
    seen, real, me = [], tracker.connect, threading.get_ident()

    def connect(*a, **kw):
        c = real(*a, **kw)
        c.set_trace_callback(lambda q: seen.append(q) if threading.get_ident() == me else None)
        return c
    with monkeypatch.context() as m:
        m.setattr(tracker, "connect", connect)
        fn()
    return seen


# ── 다른 PC 가 없을 때 ─────────────────────────────────────────────────────

NEW_MARKS = ("pc-n", "pc-why", "sl-lost", "data-at-pc", "data-lock-why", "tk-pc", "모름", "cloud_off", " lost")


def test_다른_PC_가_없으면_새_글도_새_칸도_없다(scene):
    for h in (scene.sessions(), scene.issues(), scene.flow("here")):
        assert not [m for m in NEW_MARKS if m in re.sub(r"<(script|style)\b.*?</\1>", "", h, flags=re.S)]


def test_자기_거울만_있으면_없는_것과_글자까지_같다(scene, monkeypatch):
    now = dt.datetime.now()

    def shots():
        rows = sessionlist._assembled(False, now)[0][0]
        return (rows, "".join(sessionlist._row_html(r) for r in rows), flow_view.render_list_fragment("t", now=now),
                re.sub(r'data-stamp="[^"]*"', "", scene.flow("here", now=now.timestamp())))         # 도장에는 읽은 사본의 시각이 든다
    before = shots()
    p = Pc(mirror.LOOP)
    p.record(HERE, (scene.projects / "-home-here" / f"{HERE}.jsonl").read_text(encoding="utf-8"))
    p.live(busy(HERE), age=600)
    assert [a == b for a, b in zip(before, shots())] == [True] * 4


# ── 세션 목록 ──────────────────────────────────────────────────────────────

def test_세션_목록이_닿는_PC_는_이름을_닿지_않는_PC_는_모름을_말한다(three):
    h = three.sessions()
    near, lost, here, free = (item(h, s) for s in (NEAR, LOST, HERE, FREE))
    assert '<span class="pc-n">w1</span>' in near and "모름" not in near
    assert f"모름 · {LOST_SAY}" in text(lost) and "pc-n" not in lost and 'class="sl-item lost"' in lost
    assert "sl-pulse" not in lost.split("sl-bar")[0] and " data-quiet" in lost
    assert "pc-n" not in here and "모름" not in here
    assert '<span class="pc-n">w1</span>' in free
    assert re.search(r'<p class="sl-lost" role="status">.*?</p>', h, re.S) and text(re.search(r'<p class="sl-lost".*?</p>', h, re.S)[0]).endswith(LOST_SAY)


def test_모르는_PC_의_세션도_일하는_중_묶음에_남는다(three):
    assert {k: r["group"] for k, r in three.rows().items()} == dict.fromkeys((HERE[:8], NEAR[:8], LOST[:8], FREE[:8]), "work")


def test_끊긴_동안_조용함이_안_늘고_돌아오면_바로_풀린다(three):
    w2 = three.pcs[1]
    w2.age(3 * 3600)
    r = three.rows()[LOST[:8]]
    assert r["lost"] and "3시간째" in r["status"] and "조용함" not in r["said"]
    w2.live(busy(LOST))
    r = three.rows()[LOST[:8]]
    assert "lost" not in r and r["pc"] == "w2"


def test_여럿이_닿지_않으면_머리_한_줄이_모두_말한다(three):
    Pc("w3")
    os.makedirs(os.path.join(mirror.root(), "w3"), exist_ok=True)
    three.pcs[0].age(75)
    assert pcmark.lost_line() == "w1 이 1분째, w2 가 3분째 닿지 않는다 · 마지막 값 · w3 이 닿지 않는다 · 받은 값이 없다"


def test_다른_PC_의_이슈_없는_세션은_끄기가_잠기고_까닭이_선다(three):
    row = three.rows()[FREE[:8]]
    h = sessionlist.stop_form(dict(row, stop=True), "t")
    assert "disabled" in h and "<form" not in h and AWAY_SAY in h


# ── 이슈 목록 ──────────────────────────────────────────────────────────────

def test_이슈_행이_닿는_PC_는_이름을_닿지_않는_PC_는_모름을_말한다(three):
    h = three.issues()
    near, lost, here = (flow_row(h, three.iid[k]) for k in ("near", "lost", "here"))
    assert '<span class="pc-n">w1</span>' in near and "모름" not in near
    assert "모름" in lost and LOST_SAY in lost and re.match(r'<div class="wf-row[^"]* lost[ "]', lost) and "pc-n" not in lost
    assert "pc-n" not in here and "모름" not in here
    assert '<span class="vm">w2 3분째 안 닿음</span>' in lost                     # 폰 한 줄에도 어느 PC 인지가 남는다
    assert re.search(r'class="wf-ic"><span class="msr wf-mk m-lost" [^>]*aria-label="모름"[^>]*>cloud_off<', lost)
    assert text(re.search(r'data-vt="now">.*?</dd>', lost, re.S)[0].split(">", 1)[1]) == "지금 cloud_off 모름"      # 같은 낱말을 두 번 안 쓴다


def test_이슈_없는_다른_PC_의_세션도_대화로_열리고_잠긴다(three):
    """「대화로 열기」 — 번호를 받고, 세션 행에 그 PC 가 적힌다."""
    import plainoutside
    p = three.pcs[0].record(FREE, lines([dict(turn_user("로그 봐 줘", "p-f", ts=z(600)), entrypoint="cli", cwd="/srv/app"),
                                     tool_use("Bash", "t-f", {"command": "ls"}, ts=z(20))]))
    os.utime(p)                                                # `Pc.put` 은 옛 시각으로 쓴다 — 묵은 기록은 후보가 아니다
    assert plainoutside.can(three.conn, FREE)
    three.iid["free"] = plainoutside.adopt(three.conn, FREE)
    assert [s["pc"] for s in tracker.sessions_for(three.conn, three.iid["free"])] == ["w1"]
    assert (attr(three.flow("free"), "data-at-pc"), attr(three.flow("free"), "data-lock")) == ("w1", "away")


# ── 대화 ───────────────────────────────────────────────────────────────────

def test_닿는_다른_PC_의_대화는_PC_와_까닭을_싣고_잠근다(three):
    h = three.flow("near")
    assert (attr(h, "data-at-pc"), attr(h, "data-lock"), attr(h, "data-lock-why"), attr(h, "data-ph")) == ("w1", "away", AWAY_SAY, "보낼 수 없다")
    assert "상태 모름" not in text(h)
    page = three.page("near")
    assert re.search(rf'<span class="meta tk-lock">{AWAY_SAY}</span>', page) and "#launch" not in page.split("tk-lock")[0][-400:]


def test_닿지_않는_PC_의_대화는_일하는_중이라_하지_않는다(three):
    h = three.flow("lost")
    assert (attr(h, "data-at-pc"), attr(h, "data-lock"), attr(h, "data-block")) == ("w2", "away", "unknown")
    assert attr(h, "data-lock-why") == "w2 가 3분째 닿지 않는다 — 여기서는 볼 수만 있다" and LOST_SAY in text(h)
    assert "작업 중" not in text(h.split("sc-mid")[1].split("sc-subx")[0])


def test_이_PC_의_대화는_다른_PC_가_있어도_앞과_같다(scene):
    now = time.time()
    before = scene.flow("here", now=now)
    scene.issue("near", NEAR, "다른 PC 의 일", pc="w1")
    scene.issue("lost", LOST, "모르는 PC 의 일", pc="w2")
    scene.far()
    assert scene.flow("here", now=now) == before


def test_끝난_다른_PC_의_세션도_잠기고_다시_띄우기가_안_선다(three):
    three.issue("gone", GONE, "다른 PC 에서 끝난 일", pc="w1")
    three.pcs[0].record(GONE, record(GONE, ended=True))
    h = three.flow("gone")
    assert (attr(h, "data-at-pc"), attr(h, "data-lock"), attr(h, "data-relaunch")) == ("w1", "away", "")
    assert attr(h, "data-lock-why") == "이 세션은 w1 에서 끝났다 — 여기서는 볼 수만 있다. 이어서 하려면 w1 에서 잇는다"


def test_다른_PC_의_질문_카드는_어디서_답하나를_말하고_끄고_답하기가_없다(three):
    ask = tool_use("AskUserQuestion", "t-q", {"questions": [{"question": "갈까?", "header": "길", "options": [{"label": "예"}, {"label": "아니오"}]}]}, ts=z(60))
    three.pcs[0].record(NEAR, lines([turn_user("일 해 줘", "p-q", ts=z(600)), ask]))
    mid = three.flow("near").split("sc-mid")[1].split("sc-subx")[0]
    assert "<b>이 질문은 w1 에서 답한다.</b>" in mid and "끄고 답" not in mid and "data-act=" not in mid
    p = three.projects / "-home-here" / f"{HERE}.jsonl"
    p.write_text(lines([turn_user("일 해 줘", "p-q", ts=z(600)), ask]), encoding="utf-8")
    assert "answer-kill" in three.flow("here")                  # 이 PC 의 세션은 앞과 같다


def test_끊긴_시간이_흐르면_대화_도장이_바뀐다(three):
    def stamp(key):
        return attr(three.flow(key, now=1_800_000_000), "data-stamp")
    first, near = stamp("lost"), stamp("near")
    assert stamp("lost") == first
    three.pcs[1].age(LOST_FOR + 60)
    assert stamp("lost") != first and stamp("near") == near


# ── 수와 받는 세션 ─────────────────────────────────────────────────────────

def test_상태_표시줄은_닿지_않는_PC_의_이슈에_앞_값을_둔다(three):
    memo = {}
    first = statusbar._turns(three.conn, dt.datetime.now(), memo, {a["id"]: a for a in dispatch.agents()})
    iid = three.iid["lost"]
    assert iid in first
    memo["last"][iid] = mark = ("앞", "값")
    again = statusbar._turns(three.conn, dt.datetime.now(), memo, {a["id"]: a for a in dispatch.agents()})
    assert again[iid] == mark and set(again) == set(first)


def test_코드_화면은_다른_PC_에서_끝난_세션을_이어_띄울_후보로_안_낸다(three, monkeypatch):
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    rows = codesend.targets("", [], {}, [GONE[:8]], away={GONE[:8]})
    assert not rows and codesend.targets("", [], {}, [GONE[:8]])


# ── SQL ────────────────────────────────────────────────────────────────────

def test_세션이_다른_PC_에_있어도_화면이_묻는_SQL_수가_같다(scene, monkeypatch):
    """세 이슈의 세션이 모두 이 PC 에 있을 때와 견준다 — PC 를 말하느라 더 묻는 SQL 이 없다."""
    scene.issue("near", NEAR, "다른 PC 의 일")
    scene.issue("lost", LOST, "모르는 PC 의 일")
    scene.here(NEAR, 12)
    scene.here(LOST, 13)
    fns = {"세션 목록": scene.sessions, "이슈 목록": scene.issues, "대화": lambda: scene.flow("near"), "모르는 PC 의 대화": lambda: scene.flow("lost")}

    def counts():
        [f() for f in fns.values()]                          # 처음 한 번만 도는 것들을 먼저
        return {k: min(len(sql_of(monkeypatch, f)) for _ in range(3)) for k, f in fns.items()}       # 짧은 캐시가 다하는 순간을 피한다
    local = counts()
    for pid, sid in ((12, NEAR), (13, LOST)):
        os.unlink(os.path.join(sessguard.root(), f"{pid}.json"))
        os.unlink(scene.projects / "-home-here" / f"{sid}.jsonl")
    del scene.mine[1:]
    w1, w2 = Pc("w1"), Pc("w2")
    w1.record(NEAR, record(NEAR))
    w2.record(LOST, record(LOST))
    w1.live(busy(NEAR))
    w2.live(busy(LOST), age=LOST_FOR)
    assert counts() == local
