"""상태 표시줄(`statusbar.py`·`GET /statusbar`, 이슈 #20109) — 문턱 표, 값 모으기, 칸·판 조각, 10분 바탕, 라우트."""
import datetime as dt
import json
import os
import re
import sqlite3
from html.parser import HTMLParser

import pytest

import boxstat
import cache
import changes
import config
import console
import helpers
import issues
import menucount as mc
import merge_progress
import merge_queue
import merge_worker
import notify
import permask
import plugin_registry
import sessionlist
import settings_page
import statusbar as sb
import teamapi
import teamver
import tracker

NOW = dt.datetime.now().replace(microsecond=0)
TS = NOW.timestamp()
GB = 1 << 30
EVIL = '<img src=x onerror=1>"&'
KEYS = ["dec", "turn", "perm", "sink", "merge", "sess", "batch", "acct", "infra", "conn", "cpu", "load", "temp", "mem", "disk"]


def iso(d=NOW, **back):
    return (d - dt.timedelta(**back)).strftime("%Y-%m-%dT%H:%M:%S")


_REAL_SINK_STATE = getattr(notify, "sink_state", None)         # 아래 `_quiet` 가 「정상」으로 덮는다


def real_sinks(monkeypatch, names=("x",)):
    """진짜 발송 판정 — 켠 발송처는 `names`, 등록된 것은 `x` 하나."""
    monkeypatch.setattr(notify, "sink_state", _REAL_SINK_STATE)
    monkeypatch.setattr(notify, "_SINKS", {"x": lambda *a, **k: None})
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", ",".join(names))


class Box:
    """가짜 수집기 — `boxstat.Sampler` 의 읽는 쪽 둘만."""

    def __init__(self, **over):
        self.asked = 0
        self.v = {"at": TS, "cores": 4, "cpu": 12.0, "core_pct": [10.0, 95.0, 0.0, None], "cpu_hist": [None, 5.0, 95.0, 12.0],
                  "load": (1.5, 2.0, 2.5), "temp": {"now": 60.0, "high": 80.0},
                  "mem": {"used": 48 * GB, "total": 64 * GB, "free": 16 * GB},
                  "disk": {"path": "/", "pct": 62, "used": 600 * GB, "size": 1800 * GB, "avail": 900 * GB},
                  "net": [{"dev": "eno1", "rx": 2048.0 * 1024, "tx": 1024.0, "rx_hist": [None, 2048.0 * 1024], "tx_hist": [None, 1024.0]}],
                  "procs": {"state": "off", "by_cpu": []}, **over}

    def view(self):
        return self.v

    def procs_wanted(self):
        self.asked += 1


class Clock:
    def __init__(self, t=TS):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """조용한 콘솔 — 발송 정상, 플러그인 없음, 팀·사외 길 없음. 시험이 필요한 것만 켠다."""
    monkeypatch.setattr(notify, "sink_state", lambda conn, now=None: None)
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    monkeypatch.setattr(teamapi, "url", lambda: "")
    monkeypatch.setattr(sessionlist, "_LIVE_N", (None, None))
    monkeypatch.setattr(sb, "_STAGE_MEMO", (None, {}))
    tracker.connect().close()


def menu(dec=mc.Tally(0), turn=mc.Tally(0)):
    """메뉴 숫자 손잡이(`Counter.view`)의 답 — `...` 을 주면 아직 못 센 칸이다."""
    return lambda: {p: t for p, t in ((mc.DECISIONS, dec), (mc.ISSUES, turn)) if t is not ...}


def board(box=None, **kw):
    kw.setdefault("menu", menu())
    kw.setdefault("clock", Clock())
    kw.setdefault("seq", lambda: 0)
    return sb.Board(box or Box(), **kw)


def line(box=None, **kw):
    return board(box, **kw).reply()["line"]


def pane(key, box=None, **kw):
    return board(box, **kw).reply(key)["pane"]["html"]


def cls(html):
    return re.match(r'<a class="([^"]*)"', html).group(1).split()


def text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr".*?</span>', "", html)).split())


# ── 문턱 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key, value, want", [
    ("cpu", 89, ""), ("cpu", 90, "warn"), ("cpu", 100, "warn"),
    ("load", 1.0, ""), ("load", 1.01, "warn"),
    ("temp", -1, ""), ("temp", 0, "warn"), ("temp", 9, "warn"), ("temp", 10, "stop"),
    ("mem", 89, ""), ("mem", 90, "warn"),
    ("disk", 85, ""), ("disk", 86, "warn"), ("disk", 94, "warn"), ("disk", 95, "stop"),
    ("acct", 79, ""), ("acct", 80, "warn"), ("acct", 94, "warn"), ("acct", 95, "stop"),
    ("batch", 3 * 3600, "warn"), ("batch", 3 * 3600 + 1, ""),
    ("sess", 120, ""), ("sess", 121, "warn"),
    ("cpu", None, ""), ("batch", None, "")])
def test_judge_boundaries(key, value, want):
    assert sb.judge(key, value) == want


def test_infra_screen_reads_the_same_disk_limit():
    assert console.DISK_WARN_PCT == sb.warn_at("disk") == 85


# ── 답의 꼴과 들고 있기 ───────────────────────────────────────────────────────

def test_reply_shape_and_quiet_console():
    got = board().reply()
    assert list(got) == ["at", "line", "pane"] and got["at"] == TS and got["pane"] is None
    assert list(got["line"]) == KEYS
    ln = got["line"]
    assert [k for k in KEYS if not ln[k]] == ["sink", "acct", "infra", "conn"]          # 플러그인도 팀도 없는 콘솔
    assert all(v.startswith('<a class="sb-c') and v.endswith("</a>") for v in ln.values() if v)
    assert all(cls(ln[k]) == ["sb-c", "sb-hand", "sb-keep", "sb-zero"] for k in ("dec", "turn", "perm"))
    assert "sb-calm" in cls(ln["merge"]) and "쉼" in text(ln["merge"])
    assert "sb-calm" in cls(ln["batch"]) and "sb-calm" in cls(ln["temp"]) and "sb-calm" in cls(ln["mem"])
    assert "sb-calm" not in cls(ln["cpu"]) + cls(ln["load"]) + cls(ln["disk"])        # 좁아져도 남는 타워 칸


def test_unknown_pane_is_null_and_only_box_asks_processes():
    box = Box()
    b = board(box)
    assert b.reply("hand")["pane"] is None and b.reply("")["pane"] is None
    assert b.reply("me")["pane"]["key"] == "me" and b.reply("ops")["pane"]["key"] == "ops"
    assert box.asked == 0
    assert b.reply("box")["pane"]["key"] == "box"
    b.reply("box")                       # 앞 답을 다시 내도 물음은 이어진다 — 안 그러면 수집기가 15초 뒤 훑기를 끈다
    assert box.asked == 2


def test_same_answer_within_four_seconds_unless_change_number_moved(monkeypatch):
    clock, seq, n = Clock(), [0], []
    real = sb.ops
    monkeypatch.setattr(sb, "ops", lambda conn, now: n.append(1) or real(conn, now))
    b = board(clock=clock, seq=lambda: seq[0])
    first = b.reply()
    clock.t += 3.9
    assert b.reply()["line"] is first["line"] and b.reply("ops")["at"] == first["at"] and len(n) == 1
    seq[0] += 1
    assert b.reply()["at"] == clock.t and len(n) == 2
    clock.t += 4
    b.reply()
    assert len(n) == 3
    clock.t -= 100                       # 시계가 거꾸로 갔다
    b.reply()
    assert len(n) == 4


def test_late_request_with_an_older_number_uses_the_newer_answer():
    """번호는 요청 들머리에 잡힌다 — 줄을 서는 동안 뒤 요청이 새 번호로 지었으면 그 답을 쓴다. 되지으면 다음 요청이 또 짓는다."""
    nums = iter([("b", 7), ("b", 6), ("b", 7), ("b", 8)])
    b = board(seq=lambda: next(nums))
    got = [b.reply()["line"] for _ in range(4)]
    assert got[1] is got[0] and got[2] is got[0] and got[3] is not got[0]


# ── 한 갈래의 실패 ────────────────────────────────────────────────────────────

def test_one_failing_source_only_darkens_its_cell(monkeypatch, capsys):
    monkeypatch.setattr(merge_queue, "_halts", lambda conn, keys=None: 1 / 0)
    b = board()
    got = b.reply("ops")
    assert "못 읽음" in text(got["line"]["merge"]) and '<i class="sb-mk sb-off"></i>' in got["line"]["merge"]
    assert "sb-calm" not in cls(got["line"]["merge"])
    assert "못 읽음" not in "".join(text(v) for k, v in got["line"].items() if k != "merge")
    assert "머지 큐" in text(got["pane"]["html"]) and "못 읽음" in text(got["pane"]["html"])
    b.reply()
    assert capsys.readouterr().err.count("division by zero") == 1                  # 5초마다 묻는다 — 같은 실패는 한 번만 적는다


def test_drawing_failure_only_darkens_its_cell(monkeypatch):
    monkeypatch.setitem(sb._DRAW, "batch", lambda v, now, fresh: 1 / 0)
    ln = line()
    assert "못 읽음" in text(ln["batch"]) and "쉼" in text(ln["merge"])


def test_box_lives_when_the_database_does_not_open(monkeypatch):
    real_sinks(monkeypatch)

    def dead():
        raise OSError("DB 가 없다")
    got = board(connect=dead).reply("me")
    assert all("못 읽음" in text(got["line"][k]) for k in ("perm", "sink", "merge", "batch", "conn"))
    assert "DB 가 없다" in got["line"]["perm"] and "12%" in got["line"]["cpu"]
    assert "못 읽음" in text(got["pane"]["html"])


def _sink_says(b):
    got = b.reply("me")
    return text(got["line"]["sink"]), text(got["pane"]["html"]).split("알림 발송 ")[1]


def test_unreadable_sink_source_is_not_healthy(monkeypatch, tmp_path):
    """열리지만 읽히지 않는 DB 와 터지는 발송처 판정 — 「정상」이 아니라 「못 읽음」이다."""
    real_sinks(monkeypatch)
    assert _sink_says(board()) == ("", "발송처가 모두 동작한다 알림 설정 열기")         # 읽히면 정상이다
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database " * 400)

    def junk():
        c = sqlite3.connect(f"file:{bad}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        return c
    cell, box = _sink_says(board(connect=junk))
    assert cell == "알림 못 읽음" and box.startswith("못 읽음") and "동작한다" not in box
    monkeypatch.setattr(notify, "working_sinks", lambda: 1 / 0)
    cell, box = _sink_says(board())
    assert cell == "알림 못 읽음" and "division by zero" in box
    assert notify.sink_state is _REAL_SINK_STATE and helpers._REAL_SINK_HEALTH(None) is None       # 화면 머리 띠는 지금처럼 접는다


def test_sink_warning_from_the_real_check(monkeypatch):
    real_sinks(monkeypatch, names=("gone",))
    cell, box = _sink_says(board())
    assert cell == "알림 못 보냄" and box.startswith("알림을 보낼 곳이 없다")


def test_reading_does_not_write(monkeypatch):
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("세션 목록 갱신을 걸었다"))
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("쓰기 연결을 열었다"))
    b = board()
    for p in (None, *sb.BOXES):
        b.reply(p)


# ── 이스케이프 ────────────────────────────────────────────────────────────────

class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.keys, self.links = [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        assert not any(k.startswith("on") for k in a), attrs
        self.tags.append(tag)
        if tag in ("a", "button"):
            self.links += 1
            assert a.get("href") is None or a["href"].startswith("/"), a
            if "data-k" in a:
                self.keys.append(a["data-k"])


def test_outside_text_stays_text(monkeypatch, conn):
    """프로세스 이름·명령·멈춤 까닭·계정 이름·점검 글·팀 글은 남이 정하는 글이다."""
    _perm(conn, EVIL)
    monkeypatch.setattr(merge_queue, "_halts", lambda c, keys=None: {"edge": f"{iso()} · {EVIL}"})
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: {"why": "send_failed", "count": 2, "first": EVIL})
    _slot(monkeypatch, [_acc(EVIL, me=True, p5=96, p7=1)])
    helpers.fake_infra(monkeypatch, _snap([("x" + EVIL, "urgent", EVIL)]))
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "token", "since": EVIL, "server": EVIL}))
    monkeypatch.setattr(settings_page, "relay_state", lambda: ({"state": "down", "since": 0, "reason": EVIL}, True, "", "x"))
    box = Box(procs={"state": "ready", "by_cpu": [{"name": EVIL, "n": 3, "cpu": 50.0, "rss": GB}]},
              net=[{"dev": d, "rx": 1.0, "tx": 1.0, "rx_hist": [1.0], "tx_hist": [1.0]} for d in (EVIL, "eno1")])
    b = board(box, menu=menu(mc.Tally(1, [_dec(1, 5, EVIL, ask=EVIL)]), mc.Tally(1, [_turn(5, EVIL, EVIL)])))
    parts = list(b.reply()["line"].values()) + [b.reply(p)["pane"]["html"] for p in sb.BOXES]
    seen = _Tags()
    for h in parts:
        assert "<img" not in h
        seen.feed(h)
    seen.close()
    assert "img" not in seen.tags
    me = b.reply("me")["pane"]["html"]
    assert me.split("내 차례")[0].count("&lt;img") == 2 and me.split("내 차례")[1].split("권한 요청")[0].count("&lt;img") == 2
    assert "&lt;img" in b.reply("box")["pane"]["html"] and "&lt;img" in b.reply("ops")["pane"]["html"]


def test_every_focusable_in_a_pane_has_its_own_key(monkeypatch, conn):
    _perm(conn, "ls")
    _perm(conn, "pwd")
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: {"why": "no_sink", "count": 0, "first": ""})
    _slot(monkeypatch, [_acc("a1", me=True)])
    helpers.fake_infra(monkeypatch, _snap([]))
    _relay(monkeypatch, "up")
    halt = {"key": "halt-관제소", "iid": None, "title": "관제소", "word": "멈춤", "href": "/merge"}
    b = board(menu=menu(mc.Tally(9, [_dec(1, 5), _dec(2, 5), dict(_dec(1, 5), key="card-1")]), mc.Tally(9, [halt, _turn(1), _turn(5)])))
    for p in sb.BOXES:
        t = _Tags()
        t.feed(b.reply(p)["pane"]["html"])
        assert t.links and len(t.keys) == t.links == len(set(t.keys)), (p, t.keys)
        assert all(k.startswith(p + ".") for k in t.keys)


# ── 10분 바탕 ─────────────────────────────────────────────────────────────────

def test_fresh_remembers_when_a_warning_first_showed():
    clock = Clock()
    f = sb.Fresh(clock)
    assert f("a", {"w": None}) is False                 # 기동 뒤 처음 봤을 때 이미 켜져 있었다
    assert f("b", {}) is False
    clock.t += 5
    assert f("b", {"w": None}) is True
    clock.t += sb.FRESH_S - 1
    assert f("b", {"w": None}) is True and f("a", {"w": None}) is False
    clock.t += 1
    assert f("b", {"w": None}) is False
    assert f("b", {}) is False and f("b", {"w": None}) is True        # 꺼졌다 다시 켜지면 새 경고다


def test_fresh_uses_the_known_time_and_the_newest_warning():
    f = sb.Fresh(Clock())
    old, new = TS - sb.FRESH_S, TS - sb.FRESH_S + 1
    assert f("a", {"w": old}) is False and f("a", {"w": new}) is True
    assert f("a", {"w": old, "v": new}) is True and f("a", {"w": old}) is False
    assert f("a", {"w": None}) is False                     # 앞에서 안 시각을 잇는다
    assert f("a", {"w": None, "x": None}) is True


def test_future_time_is_not_fresh():
    f = sb.Fresh(Clock())
    assert f("a", {"w": TS + 1}) is False and f("a", {"w": TS}) is True


def test_fresh_holds_what_it_cannot_tell():
    clock = Clock()
    f = sb.Fresh(clock)
    assert f("a", {}, hold=("w",)) is False and f("a", {"w": None}) is False          # 기동 직후의 「잇는 중」은 꺼짐이 아니다
    assert f("a", {}) is False and f("a", {}, hold=("w",)) is False
    assert f("a", {"w": None}) is True                                               # 꺼진 것을 본 뒤다
    clock.t += sb.FRESH_S
    assert f("a", {}, hold=("w",)) is False and f("a", {"w": None}) is False


def _steps_of(b, clock, key, steps):
    """`steps` = [(지난 초, 바꾸는 함수)] 마다 그 칸에 10분 바탕이 있나."""
    out = []
    for sec, change in steps:
        clock.t += sec
        change()
        h = b.reply()["line"][key]
        out.append("sb-fresh" in cls(h) if h else None)
    return out


def test_long_offsite_outage_gets_old_although_the_client_keeps_retrying(monkeypatch):
    """다시 잇기마다 중계 스레드의 `since` 가 새로 찍힌다 — 그 시각으로 재면 하루 끊긴 길이 늘 새 경고다."""
    clock = Clock()
    b = board(clock=clock)
    go = lambda state, on=True: lambda: _relay(monkeypatch, state, on, since=clock.t)       # noqa: E731
    up, down, again = go("up"), go("down"), go("connecting")
    assert _steps_of(b, clock, "conn", [(0, up), (5, again), (5, down), (290, again), (5, down), (290, again), (5, down)]) == [
        False, False, True, False, True, False, True]
    assert _steps_of(b, clock, "conn", [(5, again), (5, down), (290, again), (5, down), (3600, down)]) == [False] * 5
    assert _steps_of(b, clock, "conn", [(5, up), (5, down)]) == [False, True]                  # 정말 이어졌다 끊기면 새 경고다
    assert _steps_of(b, clock, "conn", [(700, down), (5, go("up", False)), (5, down)]) == [False, None, True]      # 껐다 켠 것도


def test_offsite_outage_across_a_console_restart_is_old(monkeypatch):
    clock = Clock()
    b = board(clock=clock)
    seq = [(5, lambda s=s: _relay(monkeypatch, s, since=clock.t)) for s in ("off", "connecting", "down", "connecting", "down")]
    assert _steps_of(b, clock, "conn", seq) == [False] * 5


def test_second_failing_check_is_fresh_in_an_already_warning_cell(monkeypatch):
    clock = Clock()
    b = board(clock=clock)

    def bad(*names):
        def change():
            s = _snap([(n, "high", "x") for n in names])
            s["ts"] = clock.t
            helpers.fake_infra(monkeypatch, s)
        return change
    assert _steps_of(b, clock, "infra", [(0, bad()), (5, bad("a")), (3600, bad("a")), (5, bad("a", "b")), (595, bad("a", "b")), (5, bad("a", "b"))]) == [
        False, True, False, True, True, False]
    assert _steps_of(b, clock, "infra", [(5, bad("b")), (5, bad("a", "b")), (5, bad("b")), (5, bad())]) == [False, True, False, False]


def test_new_offsite_outage_is_fresh_next_to_an_old_team_warning(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "9.9"}))
    clock = Clock()
    b = board(clock=clock)
    assert _steps_of(b, clock, "conn", [(0, lambda: _relay(monkeypatch, "up")), (5, lambda: _relay(monkeypatch, "down")),
                                        (600, lambda: None)]) == [False, True, False]


class Team:
    """합류한 콘솔 — 진짜 `teamsync.status` 가 읽는 설정과 보낼 칸을 가짜 시계에 맞춰 바꾼다. 끊김은 `down` 뒤 60초까지고 그다음 다시 부르기
    전까지 상태가 「맞음」이다."""

    def __init__(self, conn, **back):
        import team_fixture
        import teamsync
        self.conn, self.ts, self.clock = team_fixture.joined(conn), teamsync, Clock()
        self.b = board(clock=self.clock)
        for key, sec in back.items():
            self.set(f"team.{key}", self.at(-sec))

    def at(self, sec=0):
        return iso(dt.datetime.fromtimestamp(self.clock.t + sec))

    def set(self, key, value):
        tracker.setting_set(self.conn, key, value)

    def down(self):
        self.ts.mark_down(self.conn, retry_after=60, now=self.at())

    def up(self):
        self.ts.mark_up(self.conn)
        self.set("team.last_pull", self.at())

    def push(self):
        self.ts.mark_up(self.conn)
        self.set("team.last_push", self.at())

    def hold_row(self):
        self.conn.execute("INSERT INTO sync_outbox(at, entity, row_id, issue_id, state) VALUES(?, 'issue', 1, 1, 'held')", (self.at(),))
        self.conn.commit()

    def rest(self):
        """아무 일 없음 — 시간만 간다."""

    def see(self, *steps):
        """[(지난 초, 한 일)] 마다 (칸의 글, 10분 바탕이 있나)."""
        out = []
        for sec, do in steps:
            self.clock.t += sec
            do()
            h = self.b.reply()["line"]["conn"]
            out.append((text(h).removeprefix("연결").strip(), "sb-fresh" in cls(h)))
        return out


def test_long_team_outage_is_fresh_from_minute_ten_to_twenty(conn):
    """경고가 켜진 때는 마지막 맞춤 + 10분이다 — 다시 부르기 전마다 잠깐 「맞음」이 되어도 새 경고가 되지 않는다."""
    t = Team(conn, last_pull=0)
    assert t.see((60, t.down), (500, t.down)) == [("끊김", False)] * 2             # 10분 안의 끊김은 경고가 아니다
    assert t.see((50, t.down), (500, t.down)) == [("끊김", True)] * 2              # 10분 10초, 18분 30초
    assert t.see((100, t.down), (61, t.rest), (5, t.down), (3600, t.down)) == [("끊김", False), ("", False), ("끊김", False), ("끊김", False)]
    assert t.see((5, t.up), (5, t.rest)) == [("", False)] * 2
    assert t.see((300, t.down), (310, t.down)) == [("끊김", False), ("끊김", True)]       # 이어졌다 다시 끊긴 것은 새 경고다


def test_old_stuck_pull_is_not_fresh_after_a_recent_push(conn):
    t = Team(conn, last_pull=5 * 3600, last_push=0)
    t.set("team.pull_fail", "받기 실패")
    assert t.see((0, t.rest), (60, t.down), (11 * 60 - 5, t.down), (8 * 60, t.down)) == [
        ("멈춤", False), ("멈춤", False), ("끊김", True), ("끊김", True)]                # 밀어 넣은 뒤 11분부터는 끊김 자체가 새 경고다
    assert t.see((5, t.push), (60, t.down), (500, t.down)) == [("멈춤", False)] * 3


def test_short_outage_next_to_an_old_held_row_is_not_fresh(conn):
    t = Team(conn, last_pull=0)
    assert t.see((0, t.rest), (5, t.hold_row)) == [("", False), ("막힌 줄", True)]
    assert t.see((7200, t.up), (60, t.down), (30, t.down)) == [("막힌 줄", False)] * 3            # 10분 안의 끊김은 경고가 아니다
    assert "sb-stop" not in cls(t.b.reply()["line"]["conn"])


def test_never_synced_outage_gets_old_between_retries(conn):
    """한 번도 못 맞춘 콘솔은 끊긴 때를 잴 데가 없어 처음 본 때로 잰다 — 다시 부르기 전의 「맞음」이 그 기억을 지우지 않는다."""
    t = Team(conn)
    assert t.see((0, t.rest), (5, t.down)) == [("", False), ("끊김", False)]          # 처음 봤을 때 끊겨 있었는지 모른다 — 오래된 것이다
    t.set("team.last_pull", t.at())
    assert t.see((5, t.up)) == [("", False)]
    t.set("team.last_pull", "")
    assert t.see((5, t.down), (61, t.rest), (5, t.down), (500, t.down)) == [("끊김", True), ("", False), ("끊김", True), ("끊김", True)]
    assert t.see((61, t.rest), (5, t.down), (61, t.rest), (5, t.down)) == [("", False), ("끊김", False)] * 2


def test_never_synced_outage_is_remembered_under_a_version_warning(monkeypatch, conn):
    """판 경고가 더 나빠 앞에 서도 맞추기 쪽의 기억은 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:1")
    t = Team(conn)
    t.set(teamver.KEY, json.dumps({"state": "behind", "since": t.at(-7200), "server": "99.9"}))
    assert [f for _w, f in t.see((0, t.rest), (5, t.down), (61, t.rest), (5, t.down))] == [False] * 4


@pytest.mark.parametrize("back, want", [(9, True), (11, False)])
def test_timed_warnings_are_fresh_for_ten_minutes(monkeypatch, conn, back, want):
    monkeypatch.setattr(merge_queue, "_halts", lambda c, keys=None: {"edge": f"{iso(minutes=back)} · 큐 1 {merge_worker.GATE_HALT} — x"})
    _batch(conn, False, iso(minutes=back))
    _list(age=120 + back * 60)                      # 낡음은 120초를 넘긴 때 켜진다
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(minutes=back), "server": "9.9"}))
    ln = line()
    assert {k: "sb-fresh" in cls(ln[k]) for k in ("merge", "batch", "sess", "conn")} == dict.fromkeys(
        ("merge", "batch", "sess", "conn"), want)


def test_sink_warning_that_was_on_at_start_is_old(monkeypatch):
    bad, clock = {"why": "no_sink", "count": 0, "first": "x"}, Clock()
    state = [bad]
    monkeypatch.setattr(notify, "sink_state", lambda c, now=None: state[0])
    b = board(clock=clock)
    h = b.reply()["line"]["sink"]
    assert cls(h) == ["sb-c", "sb-stop"] and "못 보냄" in text(h)
    for state[0], want in ((None, None), (bad, True)):
        clock.t += 5
        h = b.reply()["line"]["sink"]
        assert (("sb-fresh" in cls(h)) if h else None) is want


# ── 내 몫 ─────────────────────────────────────────────────────────────────────

def _perm(conn, cmd, back=3, sid=""):
    at = NOW - dt.timedelta(minutes=back)
    rid, key, _exp, _n = permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid,
                                                     "watch": True}, now=at)
    conn.execute("UPDATE perm_ask SET seen_at=? WHERE id=?", (iso(), rid))
    conn.commit()
    return rid, key


def test_permission_cell_and_box(conn):
    for i in range(7):
        rid, _key = _perm(conn, f"echo 명령{i}", back=20 - i)
    b = board()
    got = b.reply("me")
    h = got["line"]["perm"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">7</b>' in h and 'href="/todos"' in h
    p = got["pane"]["html"]
    assert "echo 명령0" in p and "echo 명령4" in p and "echo 명령5" not in p and "외 2건" in text(p)
    assert "20분째" in text(p)


def test_permission_row_opens_the_approval_screen(conn, monkeypatch):
    rid, key = _perm(conn, "ls")
    monkeypatch.setattr(permask, "perm_path", lambda c, r: f"/perm/{key}" if r == rid else "")
    assert f'href="/perm/{key}"' in pane("me")
    monkeypatch.setattr(permask, "perm_path", lambda c, r: "")
    assert 'href="/sessions"' in pane("me")             # 승인 화면 주소를 모르면 그 세션을 보는 자리


def _dec(did, iid, title="이슈 제목", ask="어느 쪽으로 갈까", back=24):
    return {"key": str(did), "iid": iid, "title": title, "ask": ask, "since": iso(minutes=back), "href": f"/issues/{iid}/talk#dec-{did}"}


def _turn(iid, title="이슈 제목", word="구현 · 물음 3분째"):
    return {"key": f"issue-{iid}", "iid": iid, "title": title, "word": word, "href": f"/issues/{iid}"}


def _boxes(html):
    """판의 상자들 — {머리 글: 상자 html}, 왼쪽부터."""
    return {text(re.search(r'<a class="sb-bxh".*?</a>', x).group(0)): x for x in re.findall(r"<section.*?</section>", html)}


def test_decision_cell_and_box():
    rows = [dict(_dec(9, 3, "셋째 이슈", "카드 물음"), key="card-9", since=None, href="/issues/3/talk"), _dec(4, 1, "주간 보고", "언제 보낼까"),
            dict(_dec(5, 1, "주간 보고", "누구에게"), since="")]
    got = board(menu=menu(mc.Tally(3, rows))).reply("me")
    h = got["line"]["dec"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">3</b>' in h and 'href="/decisions"' in h
    assert "#1 주간 보고: 「언제 보낼까」 24분째" in h and "외" not in h
    boxes = _boxes(got["pane"]["html"])
    assert list(boxes) == ["결정 대기 3", "내 차례 0", "권한 요청 0", "알림 발송"]
    box = boxes["결정 대기 3"]
    assert text(box) == "결정 대기 3 #3 셋째 이슈 「카드 물음」 질문 카드 #1 주간 보고 「언제 보낼까」 24분째 #1 주간 보고 「누구에게」"
    assert 'data-k="me.dec.4" href="/issues/1/talk#dec-4"' in box and 'data-k="me.dec.card-9" href="/issues/3/talk"' in box


def test_turn_cell_and_box():
    halt = {"key": "halt-관제소", "iid": None, "title": "관제소", "word": "멈춤", "href": "/merge?repo=watchdog"}
    free = {"key": "bg-aaaaaaaa", "iid": None, "title": "이슈 없는 물음", "word": "단계 모름 · 물음", "href": "/sessions?s=aaaaaaaa"}
    got = board(menu=menu(turn=mc.Tally(7, [halt, _turn(12, "사진 옮기기"), free]))).reply("me")
    h = got["line"]["turn"]
    assert cls(h) == ["sb-c", "sb-hand", "sb-keep"] and '<b class="sb-big">7</b>' in h and 'href="/issues"' in h
    assert "내 차례 7건 — 관제소 멈춤 · #12 사진 옮기기 · 이슈 없는 물음 외 4건" in h
    box = _boxes(got["pane"]["html"])["내 차례 7"]
    assert text(box) == "내 차례 7 관제소 멈춤 #12 사진 옮기기 구현 · 물음 3분째 이슈 없는 물음 단계 모름 · 물음 외 4건 모두 보기"
    assert 'href="/merge?repo=watchdog">관제소</a><i class="sb-mk sb-dg"></i>' in box and 'data-k="me.turn.issue-12" href="/issues/12"' in box


@pytest.mark.parametrize("handle, word, why", [
    (None, "세는 중", "아직"), (menu(..., ...), "세는 중", "아직"), (menu(None, None), "못 읽음", "60초 넘게"),
    (lambda: 1 / 0, "못 읽음", "division by zero")])
def test_uncounted_is_never_zero(handle, word, why):
    """못 셈과 아직 안 셈 — 거짓 0 이 없고, 같은 판의 권한 요청은 산다. 손잡이를 안 준 도구도 「세는 중」이다."""
    got = board(menu=handle).reply("me")
    boxes = _boxes(got["pane"]["html"])
    for key, name in (("dec", "결정 대기"), ("turn", "내 차례")):
        h = got["line"][key]
        assert text(h).endswith(word) and why in h and "sb-big" not in h and '<i class="sb-mk sb-off"></i>' in h
        assert text(boxes[name]).startswith(f"{name} {word} — ") and why in boxes[name]
    assert cls(got["line"]["perm"]) == ["sb-c", "sb-hand", "sb-keep", "sb-zero"] and "권한 요청 0" in boxes


def test_numbers_are_the_menu_numbers_and_follow_an_answer(conn, monkeypatch):
    """진짜 `Counter` — 줄의 수가 `/menu-counts` 와 같고, 답한 직후 변경 번호가 오르면 새 수다. 이슈 셈과 「묻는 창」은 건드리지 않는다."""
    a, b = helpers.new_issue(conn, "첫 <이슈>"), helpers.new_issue(conn, "둘째")
    for iid in (a, b):
        ln = f"{tracker.DECISION_PREFIX} 갈까 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, ln), ln)
    conn.commit()
    monkeypatch.setattr(console, "_PREBUILD", None)
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    c, seq = console.menu_counter(), [0]
    bd = board(menu=c.view, seq=lambda: seq[0])
    got = bd.reply()["line"]
    assert "sb-big\">2<" in got["dec"] and "세는 중" in text(got["turn"])
    c.tick()
    monkeypatch.setattr(mc, "issue_count", lambda *a: pytest.fail("표시줄이 이슈를 셌다"))
    tracker.defer_decision(conn, tracker.decisions(conn, a, state="open")[0]["id"], True)
    seq[0] += 1
    got = bd.reply("me")
    n = c.reply()["n"]
    assert (n[mc.DECISIONS], n[mc.ISSUES]) == (1, 2) and c._asked_at is None
    boxes = _boxes(got["pane"]["html"])
    assert "결정 대기 1" in boxes and "내 차례 2" in boxes
    assert "첫 " not in boxes["결정 대기 1"] and "첫 &lt;이슈&gt;" in boxes["내 차례 2"]


def test_quiet_mine_pane():
    t = text(pane("me"))
    assert "결정 대기 0 답할 결정이 없다 결정 열기 내 차례 0 내 차례인 이슈가 없다 이슈 열기" in t
    assert "권한 요청 0 기다리는 권한 요청이 없다" in t and "발송처가 모두 동작한다" in t


# ── 머지 ──────────────────────────────────────────────────────────────────────

def _req(conn, state, repo="edge"):
    iid = tracker.create(conn, "머지할 이슈", size="S")
    rid = tracker.merge_req_create(conn, iid, f"b{iid}", "초록", repo=repo)
    conn.execute("UPDATE merge_request SET state=?, created=?, updated=? WHERE id=?", (state, iso(minutes=9), iso(minutes=2), rid))
    conn.commit()
    return rid


def test_merge_halt_wins_and_pane_lists_every_lane(conn):
    _req(conn, "approved")
    _req(conn, "waiting")
    tracker.setting_set(conn, merge_worker.halt_key("edge"), f"{iso(hours=1)} · 큐 7 #3 b {merge_worker.GATE_HALT} — 빨강 둘")
    got = board().reply("ops")
    h = got["line"]["merge"]
    assert cls(h) == ["sb-c", "sb-stop"] and text(h) == "머지 멈춤" and "빨강 둘" in h
    t = text(got["pane"]["html"])
    assert re.search(r"EdgeSquare 멈춤 게이트 실패 \S* ?\d\d:\d\d 대기 2", t), t
    for k in config.MERGE_REPOS:
        assert merge_queue._repo_label(k) in t


def test_merge_running_shows_step_and_reads_bands_only_then(conn, monkeypatch):
    calls, real = [], merge_progress.live_bands
    monkeypatch.setattr(merge_progress, "live_bands", lambda *a, **k: calls.append(1) or real(*a, **k))
    rid = _req(conn, "approved")
    clock = Clock()
    b = board(clock=clock)
    assert "대기 1" in text(b.reply()["line"]["merge"]) and calls == []
    conn.execute("UPDATE merge_request SET state='running' WHERE id=?", (rid,))
    conn.commit()
    tracker.merge_progress_reset(conn, rid, iso(minutes=2))
    clock.t += 5
    h = b.reply()["line"]["merge"]
    assert re.search(r"머지 \d+/\d+", text(h)) and '<i class="sb-mk sb-run"></i>' in h and "sb-calm" not in cls(h)
    clock.t += 5
    b.reply()
    assert len(calls) == 1                              # 단계 기록이 그대로면 다시 세지 않는다
    tracker.merge_stage_put(conn, rid, "pytest", seq=1, lane=0, started_at=iso(minutes=1), result="run")
    clock.t += 5
    assert "pytest" in b.reply("ops")["pane"]["html"] and len(calls) == 2


# ── 세션 ──────────────────────────────────────────────────────────────────────

def _list(age=5, live=3, notes=()):
    cache.save("sl-list-0", [[{"live": True, "bg": f"b{i}", "sid": f"s{i}"} for i in range(live)] + [{"live": False}], list(notes), 0])
    os.utime(cache._path("sl-list-0"), (TS - age, TS - age))


def test_session_cell_fresh_stale_failed_and_missing(monkeypatch):
    h = line()["sess"]
    assert "모으는 중" in text(h)
    _list(age=5)
    h = line()["sess"]
    assert cls(h) == ["sb-c", "sb-calm"] and text(h) == "세션 3"
    _list(age=120)
    assert text(line()["sess"]) == "세션 3"
    _list(age=24 * 60)
    got = board().reply("ops")
    h = got["line"]["sess"]
    assert cls(h) == ["sb-c", "sb-staled"] and text(h) == "세션 24분 전" and "산 세션 3개" in h
    assert "산 세션 3 24분 전 값" in text(got["pane"]["html"])
    assert "새로고침 중" not in h + got["pane"]["html"] and "아직 다시 모으지 않았다" in h        # 표시줄은 갱신을 걸지 않는다
    monkeypatch.setattr(sessionlist, "list_busy", lambda: True)
    got = board().reply("ops")
    assert "(새로고침 중)" in got["line"]["sess"] and "값 · 새로고침 중" in text(got["pane"]["html"])
    _list(age=5)
    monkeypatch.setitem(cache._FAILS, "sl-list-0", (1, "등록부 <깨짐>"))
    h = line()["sess"]
    assert "sb-staled" in cls(h) and text(h) == "세션 갱신 실패" and "등록부 &lt;깨짐&gt;" in h


@pytest.mark.parametrize("age, err, chip, warn", [
    (59, "", None, False), (60, "", "보임", False), (120, "", "보임", False), (121, "", "감춤", True), (90, "갱신 오류", "감춤", True),
    (5, "갱신 오류", "감춤", True)])
def test_screen_chip_hides_only_while_the_bar_warns(monkeypatch, age, err, chip, warn):
    """칸이 감추는 낡음 칩(`on-bar`)과 세션 칸의 ◆ 는 같은 문턱이다 — 어느 나이에도 둘 다 조용하지 않다."""
    _list(age=age)
    if err:
        monkeypatch.setitem(cache._FAILS, "sl-list-0", (1, err))
    monkeypatch.setattr(cache, "cached_nowait", lambda *a, **k: (([], [], 0), age, err or None, False))
    note = sessionlist._assembled_base(False, None, wait=False)[1]
    assert (None if not note else "감춤" if "on-bar" in note else "보임") == chip
    assert ("sb-mk sb-wr" in line()["sess"]) is warn


def test_session_tip_says_the_issue_rows_are_old_too():
    _list(age=24 * 60)
    assert "이슈 행의 세션 상태도 그때 값이다" in line()["sess"]
    _list(age=5)
    assert "그때 값" not in line()["sess"]


def test_session_count_unknown_when_registry_was_unreadable():
    _list(age=5, notes=[[sessionlist.REGISTRY_FAIL, "x", "y"]])
    h = line()["sess"]
    assert text(h) == "세션 모름" and "sb-off" in h


def test_list_age_never_starts_a_refresh(monkeypatch):
    monkeypatch.setattr(cache, "_refresh_async", lambda *a, **k: pytest.fail("갱신을 걸었다"))
    assert sessionlist.list_age(TS) == (None, "") and sessionlist.list_live_n() is None
    _list(age=500, live=2)
    assert sessionlist.list_age(TS) == (500, "") and sessionlist.list_live_n() == 2
    assert sessionlist.list_age(TS - 1000) == (None, "")                        # 시계가 거꾸로 갔다
    monkeypatch.setattr(cache, "load", lambda *a, **k: pytest.fail("그대로인 파일을 다시 풀었다"))
    assert sessionlist.list_live_n() == 2
    monkeypatch.setitem(cache._FAILS, "sl-list-0", (3, "왜"))
    assert sessionlist.list_age(TS) == (500, "왜")


# ── 배치 ──────────────────────────────────────────────────────────────────────

def _batch(conn, ok, at):
    jid = conn.execute("SELECT id FROM batch_job WHERE key='j1'").fetchone()
    if jid is None:
        conn.execute("INSERT INTO batch_job(key, name, created, updated) VALUES('j1', '잡', ?, ?)", (iso(), iso()))
        jid = conn.execute("SELECT id FROM batch_job WHERE key='j1'").fetchone()
    conn.execute("INSERT INTO batch_run(job_id, at, slot, ok, detail) VALUES(?,?,?,?,'')", (jid[0], at, at, int(ok)))
    conn.commit()


def test_batch_cell(conn):
    _batch(conn, True, iso(minutes=1))
    _batch(conn, False, iso(hours=30))                  # 24시간 밖
    assert cls(line()["batch"]) == ["sb-c", "sb-calm"]
    _batch(conn, False, iso(hours=5))
    got = board().reply("ops")
    assert "sb-calm" in cls(got["line"]["batch"]) and "실패 1 / 2번" in text(got["pane"]["html"])
    assert "5시간 전" in text(got["pane"]["html"])
    _batch(conn, False, iso(hours=2))
    got = board().reply("ops")
    h = got["line"]["batch"]
    assert cls(h) == ["sb-c"] and text(h) == "배치 실패" and "sb-mk sb-wr" in h
    assert "실패 2 / 3번" in text(got["pane"]["html"])


# ── 계정 ──────────────────────────────────────────────────────────────────────

def _acc(name, me=False, p5=10, p7=20, back=60):
    return {"name": name, "me": me, "p5": p5, "p7": p7, "at": TS - back}


def _slot(monkeypatch, rows):
    monkeypatch.setitem(plugin_registry.FRAGMENTS, sb.ACCT_SLOT, [("p", rows if callable(rows) else lambda: rows)])


def test_account_slot_is_open_to_plugins():
    assert sb.ACCT_SLOT == "statusbar.accounts" and sb.ACCT_SLOT in plugin_registry.FRAGMENT_SLOTS


def test_account_cell_marks_only_my_account(monkeypatch):
    _slot(monkeypatch, [_acc("edge01", me=True, p5=41, p7=63), _acc("edge02", p7=96)])
    got = board().reply("ops")
    h = got["line"]["acct"]
    assert cls(h) == ["sb-c", "sb-calm"] and text(h) == "계정 01" and h.count('class="sb-gm') == 2 and "edge02 5시간 10% · 7일 96%" in h
    assert '<b class="sb-num sb-dg">96</b>' in got["pane"]["html"] and "01 지금" in text(got["pane"]["html"])
    _slot(monkeypatch, [_acc("edge01", me=True, p5=41, p7=80)])
    h = line()["acct"]
    assert cls(h) == ["sb-c"] and "80%" in text(h) and "sb-mk sb-wr" in h
    _slot(monkeypatch, [_acc("edge01", me=True, p5=95, p7=None)])
    h = line()["acct"]
    assert cls(h) == ["sb-c", "sb-stop"] and "95%" in text(h) and "7일 모름" in h


def test_account_value_time_shows_after_twenty_minutes(monkeypatch):
    _slot(monkeypatch, [_acc("a1", me=True, back=20 * 60)])
    assert text(line()["acct"]) == "계정 1"
    _slot(monkeypatch, [_acc("a1", me=True, back=20 * 60 + 1), _acc("a2")])
    at = (NOW - dt.timedelta(seconds=20 * 60 + 1)).strftime("%H:%M")
    got = board().reply("ops")
    assert at in text(got["line"]["acct"]) and text(got["pane"]["html"]).count(at + " 값") == 1


def test_account_names_stay_whole_when_they_do_not_share_a_stem(monkeypatch):
    _slot(monkeypatch, [_acc("edge01", me=True), _acc("home01")])
    assert "edge01" in text(line()["acct"]) and "home01" in text(pane("ops"))


def test_account_slot_empty_broken_or_odd(monkeypatch, capsys):
    _slot(monkeypatch, [])
    assert line()["acct"] == "" and "계정" not in text(pane("ops"))

    def boom():
        raise RuntimeError("x")
    _slot(monkeypatch, boom)
    b = board()
    assert "못 읽음: RuntimeError: x" in b.reply()["line"]["acct"]
    b._kept = None
    b.reply()
    assert capsys.readouterr().err.count("RuntimeError: x") == 1                     # 5초마다 묻는다 — 같은 실패는 한 번만 적는다
    _slot(monkeypatch, [{"name": "a", "me": True, "p5": "90", "p7": True}, None, "글"])
    assert "5시간 모름 · 7일 모름" in line()["acct"]


# ── 현황 ──────────────────────────────────────────────────────────────────────

def _snap(bad, age=10, ok=("ntfy",)):
    return {"ts": TS - age, "checks": [{"name": n, "ok": True, "severity": "urgent", "detail": f"{n} 정상"} for n in ok]
            + [{"name": n, "ok": False, "severity": s, "detail": d} for n, s, d in bad]}


@pytest.mark.parametrize("bad, want, word", [
    ([], ["sb-c", "sb-calm"], "현황"),
    ([("dev", "high", "무응답")], ["sb-c"], "현황 dev"),
    ([("dev", "high", "무응답"), ("wg", "urgent", "끊김")], ["sb-c", "sb-stop"], "현황 wg 외 1"),
    ([("dev", "odd", "무응답")], ["sb-c"], "현황 dev"),
    # 이 머신의 디스크는 디스크 칸이 말한다. 다른 호스트와 못 잰 것은 남는다
    ([("disk", "high", "디스크 임계 초과: self 86%")], ["sb-c", "sb-calm"], "현황"),
    ([("disk", "high", "디스크 임계 초과: self 86%, lig 91%")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 임계 초과: lig 91%")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 임계 초과: self 86% / 못 쟀다: lig")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "디스크 못 쟀다: self")], ["sb-c"], "현황 disk"),
    ([("disk", "high", "모르는 꼴")], ["sb-c"], "현황 disk")])
def test_infra_cell(monkeypatch, bad, want, word):
    helpers.fake_infra(monkeypatch, _snap(bad))
    got = board().reply("ops")
    assert (cls(got["line"]["infra"]), text(got["line"]["infra"])) == (want, word)
    t = text(got["pane"]["html"])
    assert "ntfy 정상" in t and all(d in t for _n, _s, d in bad)


@pytest.mark.parametrize("snap", [None, {}, {"ts": "x", "checks": [{"name": "a", "ok": False}]},
                                  {"ts": TS + 999, "checks": [{"name": "a", "ok": True}]}])
def test_infra_without_a_readable_snapshot_is_unknown(monkeypatch, snap):
    helpers.fake_infra(monkeypatch, snap)
    h = line()["infra"]
    assert '<i class="sb-mk sb-off"></i>' in h and "sb-calm" not in cls(h)


def test_infra_stale_snapshot_does_not_speak_for_now(monkeypatch):
    helpers.fake_infra(monkeypatch, _snap([("wg", "urgent", "끊김")], age=config.SNAPSHOT_STALE_SEC + 60))
    h = line()["infra"]
    assert text(h) == f"현황 {(config.SNAPSHOT_STALE_SEC + 60) // 60}분 전" and "sb-stop" not in cls(h) and "sb-off" in h


# ── 연결 ──────────────────────────────────────────────────────────────────────

def _relay(monkeypatch, state, on=True, since=TS - 3600):
    monkeypatch.setattr(settings_page, "relay_state",
                        lambda: ({"state": state, "since": since, "reason": "까닭", "next_try": None}, on, "나", "https://t"))


@pytest.mark.parametrize("state, on, want, word", [
    ("up", False, None, ""), ("up", True, ["sb-c", "sb-conn", "sb-calm"], "연결"),
    ("connecting", True, ["sb-c", "sb-conn", "sb-calm"], "연결 잇는 중"),
    ("down", True, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"), ("token_refused", True, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김")])
def test_offsite_part(monkeypatch, state, on, want, word):
    _relay(monkeypatch, state, on)
    h = line()["conn"]
    assert h == "" if want is None else (cls(h), text(h)) == (want, word)
    if want:
        assert 'href="/settings"' in h and "사외" in text(pane("ops"))


@pytest.mark.parametrize("kind, want, word", [("behind", ["sb-c", "sb-conn"], "연결 뒤처짐"), ("blocked", ["sb-c", "sb-conn", "sb-stop"], "연결 멈춤"),
                                              ("token", ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"), ("ok", None, "")])
def test_team_version_part(monkeypatch, conn, kind, want, word):
    """합류하지 않았어도 판 상태는 뜬다 — 화면 머리 띠(`teamver.band`)와 같은 조건이다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    st = {"state": kind, "since": iso(hours=2), "server": "99.9", "min": 1}
    tracker.setting_set(conn, teamver.KEY, json.dumps(st))
    got = board().reply("ops")
    h = got["line"]["conn"]
    if want is None:
        assert h == ""
        return
    assert (cls(h), text(h)) == (want, word) and 'href="/team"' in h
    assert teamver.words(st)[0] in text(got["pane"]["html"])
    tracker.setting_set(conn, "team.state", "left")
    assert line()["conn"] == ""                         # 떠난 콘솔은 서버를 더 안 불러 막힘이 풀린 것을 모른다


def _sync(monkeypatch, st):
    import teamsync
    monkeypatch.setattr(teamsync, "status", lambda conn, now=None: st)
    monkeypatch.setattr(tracker, "_teamsync", lambda conn: teamsync)


@pytest.mark.parametrize("over, want, word", [
    ({}, ["sb-c", "sb-conn", "sb-calm"], "연결"),
    # 10분 안의 끊김은 아직 경고가 아니다
    ({"state": "down", "state_label": "끊김", "last_pull": iso(minutes=9)}, ["sb-c", "sb-conn", "sb-calm"], "연결 끊김"),
    ({"state": "down", "state_label": "끊김", "warn": True}, ["sb-c", "sb-conn", "sb-stop"], "연결 끊김"),
    ({"state": "refused", "state_label": "연결 거절"}, ["sb-c", "sb-conn", "sb-stop"], "연결 연결 거절"),
    ({"pull_stuck": True, "warn": True}, ["sb-c", "sb-conn", "sb-stop"], "연결 멈춤"),
    ({"held": [1], "warn": True}, ["sb-c", "sb-conn"], "연결 막힌 줄"),
    ({"state": "copy", "state_label": "사본", "warn": True}, ["sb-c", "sb-conn", "sb-calm"], "연결 사본")])
def test_team_sync_part(monkeypatch, over, want, word):
    st = {"joined": True, "state": "ok", "state_label": "맞음", "last_pull": iso(hours=2), "last_push": "", "held": [], "pending": [], "outbox": 4,
          "pull_stuck": False, "warn": False, **over}
    _sync(monkeypatch, st)
    got = board().reply("ops")
    h = got["line"]["conn"]
    assert (cls(h), text(h)) == (want, word) and "보낼 것 4" in h and "보낼 것 4" in text(got["pane"]["html"])


def test_team_tip_names_every_team_warning(monkeypatch, conn):
    """화면 머리의 팀 띠와 팀 한 줄을 칸에서 감춘다 — 팀 경고가 둘이면 풍선이 둘 다 말한다."""
    monkeypatch.setattr(teamapi, "url", lambda: "http://127.0.0.1:1")
    t = Team(conn, last_pull=0)
    t.set(teamver.KEY, json.dumps({"state": "behind", "since": t.at(-7200), "server": "99.9"}))
    t.hold_row()
    h = t.b.reply()["line"]["conn"]
    assert text(h) == "연결 뒤처짐" and "서버 API 가 바뀌었다" in h and "막힌 줄 1" in h


@pytest.mark.parametrize("over, says", [({}, ("맞춤 ", "보낼 것 7")), ({"state": "down", "state_label": "끊김"}, ("끊김 · 마지막 맞춤", "보낼 것 7"))])
def test_version_warning_does_not_swallow_the_team_line(monkeypatch, conn, over, says):
    """감춘 「팀 서버 —」 한 줄의 글은 판 경고가 앞에 서도 풍선과 판에 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _sync(monkeypatch, {"joined": True, "state": "ok", "state_label": "맞음", "last_pull": iso(minutes=3), "last_push": "", "held": [], "pending": [],
                        "outbox": 7, "pull_stuck": False, "warn": False, **over})
    got = board().reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert text(h) == "연결 뒤처짐" and "sb-stop" not in cls(h)
    for words in (h, p):
        assert all(s in words for s in ("서버 API 가 바뀌었다", *says))
    assert got["pane"]["html"].count('data-k="ops.conn.team"') == 1


@pytest.mark.parametrize("kind", ["behind", "blocked", "token", "ok"])
def test_pane_prints_how_to_recover_the_team_link(monkeypatch, conn, kind):
    """화면 머리의 팀 띠를 칸에서 감추니 갱신 명령과 토큰 안내를 고르고 복사할 곳이 판이다 — 풍선의 글은 고를 수 없다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    monkeypatch.setattr(teamver, "_update_cmd", lambda: "cd '/x/<내 클론>' && git pull && bin/install")
    st = {"state": kind, "since": iso(hours=2), "server": "99.9", "min": 98}
    tracker.setting_set(conn, teamver.KEY, json.dumps(st))
    html = pane("ops")
    codes = re.findall(r"<code[^>]*>(.*?)</code>", html)
    if kind == "ok":
        assert "sb-note" not in html and codes == []
        return
    assert codes == ([] if kind == "token" else ["cd &#x27;/x/&lt;내 클론&gt;&#x27; &amp;&amp; git pull &amp;&amp; bin/install"])
    why = teamver.words(st)[1]
    assert bool(why) == (kind != "behind") and sb.ui.esc(why) in html
    for row in re.findall(r'<span class="sb-kv([^"]*)"><span class="sb-k"></span><span class="sb-v"><(?:code|span)[^>]*>(?:cd |포털|이 콘솔)', html):
        assert row == " sb-wide sb-note"                                            # 줄임표가 아니라 줄을 바꾼다
    assert html.count(" sb-wide sb-note") == {"behind": 1, "blocked": 2, "token": 1}[kind]


def test_recovery_lines_stay_under_a_worse_sync_state(monkeypatch, conn):
    """맞추기 쪽이 더 나빠 앞에 서도 판 경고의 명령이 제 줄 밑에 남는다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _sync(monkeypatch, {"joined": True, "state": "refused", "state_label": "연결 거절", "last_pull": iso(minutes=3), "last_push": "", "held": [],
                        "pending": [], "outbox": 0, "pull_stuck": False, "warn": False})
    got = board().reply("ops")
    assert text(got["line"]["conn"]) == "연결 연결 거절"
    assert re.search(r"서버 API 가 바뀌었다.*?<code[^>]*>[^<]*bin/install</code>", got["pane"]["html"])


def test_one_unreadable_link_leaves_the_other_warning(monkeypatch, conn, capsys):
    """팀과 사외는 따로 못 읽는다 — 한쪽의 예외가 다른 쪽 경고를 ○ 로 덮으면, 화면 머리의 팀 띠도 감춘 때라 말하는 곳이 없다."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "99.9"}))
    monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    b = board()
    got = b.reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert (cls(h), text(h)) == (["sb-c", "sb-conn", "sb-stop"], "연결 멈춤") and "사외 길 — 못 읽음: division by zero" in h
    assert "팀 팀 이슈 맞추기가 멈췄다" in p and "사외 못 읽음 — division by zero" in p
    b._kept = None
    b.reply()
    assert capsys.readouterr().err.count("division by zero") == 1                    # 한쪽만 못 읽어도 저널에 한 번 적는다

    _relay(monkeypatch, "down")
    monkeypatch.setattr(teamver, "state", lambda conn: {}["x"])
    got = board().reply("ops")
    h, p = got["line"]["conn"], text(got["pane"]["html"])
    assert (cls(h), text(h)) == (["sb-c", "sb-conn", "sb-stop"], "연결 끊김") and "팀 못 읽음" in p and "사외 " + settings_page.RELAY_STATE_WORDS["down"].partition(" — ")[0] in p

    monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    h = line()["conn"]
    assert text(h) == "연결 못 읽음" and "sb-off" in h and "sb-calm" not in cls(h)


def test_version_warning_survives_an_unreadable_sync_state(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "blocked", "since": iso(hours=2), "server": "99.9"}))
    monkeypatch.setattr(tracker, "_teamsync", lambda conn: 1 / 0)
    got = board().reply("ops")
    assert text(got["line"]["conn"]) == "연결 멈춤" and "못 읽음 — division by zero" in text(got["pane"]["html"])


def test_unreadable_moment_does_not_make_an_old_warning_new(monkeypatch):
    clock, bad = Clock(), lambda: monkeypatch.setattr(settings_page, "relay_state", lambda: 1 / 0)
    down = lambda: _relay(monkeypatch, "down")          # noqa: E731
    assert _steps_of(board(clock=clock), clock, "conn", [(0, lambda: _relay(monkeypatch, "up")), (5, down), (700, down), (5, bad), (5, down)]) == [
        False, True, False, False, False]


def test_worst_part_names_the_connection_cell(monkeypatch, conn):
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    tracker.setting_set(conn, teamver.KEY, json.dumps({"state": "behind", "since": iso(hours=2), "server": "99.9"}))
    _relay(monkeypatch, "down")
    h = line()["conn"]
    assert "sb-stop" in cls(h) and 'href="/settings"' in h and "서버 API 가 바뀌었다" in h


# ── 타워 ──────────────────────────────────────────────────────────────────────

def test_box_cells_and_thresholds():
    ln = line(Box(cpu=96.4, load=(4.1, 1.0, 1.0), temp={"now": 91.0, "high": 80.0}, mem={"used": 58 * GB, "total": 64 * GB, "free": 6 * GB},
                  disk={"path": "/", "pct": 86, "used": 1, "size": 1800 * GB, "avail": 244 * GB}))
    assert [text(ln[k]) for k in ("cpu", "load", "temp", "mem", "disk")] == ["CPU 96%", "부하 4.1", "온도 91°", "메모리 91%", "디스크 86%"]
    assert cls(ln["temp"]) == ["sb-c", "sb-stop"] and "sb-mk sb-dg" in ln["temp"]
    assert all("sb-mk sb-wr" in ln[k] and "sb-stop" not in cls(ln[k]) for k in ("cpu", "load", "mem", "disk"))
    assert "244G 남음" in ln["disk"] and "1.8T" in ln["disk"] and 'style="--v:100%"' in ln["load"]


def test_shown_number_and_mark_agree():
    """89.6% 는 「90%」로 보인다 — 보이는 수로 판정해야 표지와 어긋나지 않는다."""
    assert "sb-mk sb-wr" in line(Box(cpu=89.6))["cpu"] and "sb-mk" not in line(Box(cpu=89.4))["cpu"]
    assert "sb-mk" not in line(Box(load=(4.04, 0, 0)))["load"]


def test_box_pane():
    box = Box(procs={"state": "ready", "by_cpu": [{"name": "pytest", "n": 18, "cpu": 1140.4, "rss": 8 * GB}, {"name": "qemu", "n": 1, "cpu": 3.0, "rss": GB}]})
    t = text(pane("box", box))
    assert "CPU · 4코어" in t and "1.5 / 4 2.0 2.5" in t and "60° / 80" in t
    assert "메모리 48.0G / 64.0G" in t and "남음 16.0G" in t and "62% 900G 남음" in t
    assert "받음 2.0M" in t and "보냄 1.0K" in t
    assert "pytest ×18 1140% 8.0G qemu 3% 1.0G" in t
    assert "90% 이상 1 / 4" in t and pane("box", box).count('style="--v:') >= 4
    assert "재는 중" in text(pane("box"))                # 프로세스 순위는 물은 뒤 몇 초 걸린다


def test_network_sums_devices_and_lists_them():
    dev = lambda d, rx: {"dev": d, "rx": rx, "tx": 0.0, "rx_hist": [rx], "tx_hist": [0.0]}
    t = text(pane("box", Box(net=[dev("eno1", 3.0 * 1024), dev("wlp0", 1024.0)])))
    assert "받음 4.0K" in t and "eno1 받음 3.0K 보냄 0B" in t and "wlp0 받음 1.0K" in t
    assert "장치 없음" in text(pane("box", Box(net=[])))
    first = {"dev": "eno1", "rx": None, "tx": None, "rx_hist": [None], "tx_hist": [None]}
    assert "네트워크 · 8분 받음 재는 중 보냄 재는 중" in text(pane("box", Box(net=[first])))


@pytest.mark.parametrize("over, word, why", [
    ({"at": None, "cpu": None, "load": None, "temp": None, "mem": None, "disk": None, "cpu_hist": []}, "재는 중", "첫 값"),
    ({"at": TS - 31}, "못 읽음", "수집기 응답 없음, 마지막 값")])
def test_box_without_current_values(over, word, why):
    got = board(Box(**over)).reply("box")
    for k in ("cpu", "load", "temp", "mem", "disk"):
        assert word in text(got["line"][k]) and "sb-off" in got["line"][k] and why in got["line"][k], k
    p = got["pane"]["html"]
    assert p.count("<section") == 4 and why in text(p) and 'class="sb-base"' in p and "<path" not in p


def test_missing_single_values():
    ln = line(Box(cpu=None, cpu_hist=[None]))
    assert "재는 중" in text(ln["cpu"]) and "1.5" in ln["load"]                   # 사용률은 두 표본의 차다
    assert "못 읽음" in text(line(Box(cpu=None))["cpu"])
    assert line(Box(temp=None))["temp"] == "" and "센서 없음" in text(pane("box", Box(temp=None)))
    h = line(Box(temp={"now": 99.0, "high": None}))["temp"]                        # 센서가 기준을 안 주면 판정하지 않는다
    assert "sb-calm" in cls(h) and "sb-mk" not in h
    assert "sb-mk" not in line(Box(cores=None, load=(99.0, 1, 1)))["load"]


@pytest.mark.parametrize("key", ["load", "mem", "disk"])
def test_unread_value_says_why_in_words(key):
    h = line(Box(**{key: None}))[key]
    assert "못 읽음: 이번 표본에서 못 읽었다" in h and "NoneType" not in h


def test_dots_are_one_path_per_colour():
    svg = sb.dots("sb-cpu sb-mini", [None, 0, 1, 50, 100, 95], rows=4, width=96, tone=lambda v: sb.judge("cpu", v))
    assert svg.count("<path") == 2 and svg.count("<circle") == 0 and 'viewBox="0 0 96 16"' in svg
    d = dict(re.findall(r'<path class="(\S+)" d="([^"]*)"', svg))
    n = {c: v.count("h0") for c, v in d.items()}
    assert n == {"sb-k": 1 + 2, "sb-wr": 4 + 4}
    assert d["sb-wr"].startswith("M94.5 14h0")                                      # 오른쪽 끝이 지금이고 바닥에서 쌓는다
    assert sb.dots("x", [5] * 500, rows=4, width=96).count("14h0") == 32                 # 폭에 드는 것만
    assert 'preserveAspectRatio="xMaxYMid slice"' in svg and "vector-effect" not in svg


def test_pane_graphs_fill_the_box_with_eight_minutes():
    """표본 96개가 그림 폭을 꽉 채우고, 그림은 상자 폭으로 늘고 준다 — 넓은 상자에서 왼쪽이 비지 않는다."""
    h = pane("box", Box(cpu_hist=[50.0] * boxstat.KEEP))
    svgs = re.findall(r"<svg.*?</svg>", h)
    assert len(svgs) == 3
    for s in svgs:
        assert f'viewBox="0 0 {3 * boxstat.KEEP} ' in s and 'preserveAspectRatio="none"' in s
        assert s.count("<path") == s.count('vector-effect="non-scaling-stroke"')
    assert "M1.5 22h0" in svgs[0] and f"M{3 * boxstat.KEEP - 1.5:g} 22h0" in svgs[0]


# ── 이름 ──────────────────────────────────────────────────────────────────────

def test_box_name_is_the_dashboard_machine_name(monkeypatch):
    monkeypatch.setattr(config, "dash_machine_names", lambda: {})
    assert sb.box_name() == "이 머신"
    monkeypatch.setattr(config, "dash_machine_names", lambda: {"local": "타워"})
    assert sb.box_name() == "타워" and "타워 CPU" in line()["cpu"]


# ── 라우트 ────────────────────────────────────────────────────────────────────

def test_route_hands_over_the_menu_counter(conn, monkeypatch):
    """콘솔이 `BOARD` 에 꽂은 손잡이는 부를 때의 `console.MENU` 를 본다."""
    monkeypatch.setattr(sb, "BOARD", board(menu=sb.BOARD.menu))
    monkeypatch.setattr(console, "MENU", mc.Counter({mc.ISSUES: lambda: mc.Tally(4, [_turn(12)]), mc.DECISIONS: lambda: mc.Tally(0)}))
    console.MENU._count(mc.ISSUES)
    with helpers.LiveConsole() as c:
        got = json.loads(c.get(sb.PATH + "?pane=me")[1])
    assert 'sb-big">4<' in got["line"]["turn"] and "me.turn.issue-12" in got["pane"]["html"] and "sb-zero" in got["line"]["dec"]
    assert console.MENU._asked_at is None


def test_route_answers_json_without_an_audit_line(tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(sb, "BOARD", board())
    import urllib.request
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + sb.PATH + "?pane=ops", timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            got = json.load(r)
        assert list(got["line"]) == KEYS and got["pane"]["key"] == "ops"
        code, body = c.get(sb.PATH + "?pane=zzz")
        assert code == 200 and json.loads(body)["pane"] is None
        c.get("/fresh")
    assert [ln.split()[3] for ln in log.read_text().splitlines()] == [changes.PATH]


def test_route_is_closed_on_the_offsite_path(relay_srv, monkeypatch):
    monkeypatch.setattr(sb, "BOARD", None)
    code, headers, body = helpers.relay_request(relay_srv, "GET", sb.PATH + "?pane=box")
    assert code == 404 and body == b"" and "application/json" not in headers.get("content-type", "")
