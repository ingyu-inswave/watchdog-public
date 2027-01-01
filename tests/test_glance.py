"""한눈 알림(이슈 #20886) — 모으기(`facts`·`doc`·`mark`), 켜는 끝점 `/api/app/glance`, 보이는 폰이 있나(`shown`)."""
import datetime as dt
import json
import os
import re

import pytest

import applink
import appdoor
import apppush
import boxstat
import config
import console
import flow_view
import glance
import menucount
import mirror
import pcs as real_pcs
import sessguard
import sessionlist as sl
import statusbar
import teamapi
import tracker
from helpers import new_issue
from test_statusbar import NOW, TS, Box, _quiet  # noqa: F401
from test_statusbar_far import row, sample

PATH = "/api/app/glance"
ON = {"on": True, "pc": True}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    applink._CODES.clear()
    monkeypatch.setattr(applink.notify, "enabled_sinks", lambda env=None: [])
    monkeypatch.setattr(teamapi, "url", lambda: "")
    monkeypatch.setattr(glance, "_RUN", None)
    monkeypatch.setattr(boxstat, "SAMPLER", Box())
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@pytest.fixture
def pcs(monkeypatch):
    """`pcs(행, …)` 이 표본 파일을 적는다. w1·w2 는 세션을 받게 이어져 있다."""
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1", mirror.LOOP, "w2"])
    monkeypatch.setattr(statusbar.merge_lane, "_role_names", lambda: {"local": "타워"})

    def put(*rows):
        os.makedirs(os.path.dirname(config.PCS_STATE_PATH), exist_ok=True)
        with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"ts": int(TS), "pcs": list(rows)}, f)
    return put


def _sessions(monkeypatch, *rows):
    """세션 목록 — `(iid, group, kind)`. iid 가 None 이면 이슈 없는 세션이다."""
    full = [{"iid": i, "bg": f"{n:08d}", "group": g, "kind": k, "live": True, "title": "t", "wait_min": 3} for n, (i, g, k) in enumerate(rows, 1)]
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([dict(r) for r in full], [], 0), ""))


def _count(monkeypatch, *answers):
    """`run_count` 를 대역으로 — 차례로 내고(예외면 던진다) 마지막 것을 되풀이한다. 부른 수를 세는 목록을 준다."""
    calls = []

    def fake(_conn):
        calls.append(1)
        got = answers[min(len(calls), len(answers)) - 1]
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(menucount, "run_count", fake)
    return calls


def _phone(conn, push=True):
    got = applink.link(conn, applink.new_code(1000.0), "폰", 1000.0)
    pid = applink.who(conn, got["token"])["id"]
    if push:
        applink.set_push(conn, pid, "https://t.example/x", "wdn_abc")
    return pid, got["token"]


def _post(conn, token, data):
    return appdoor.handle(conn, PATH, {applink.TOKEN_HEADER: token}, json.dumps(data).encode())


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM glance_phone ORDER BY phone_id")]


def _later(sec):
    return NOW + dt.timedelta(seconds=sec)


# ── 처리 중 수 ───────────────────────────────────────────────────────────────────────────────

def _run_head():
    """이슈 화면이 그린 「처리 중」 머리의 수 — 0 이면 수를 안 그린다."""
    sec = re.search(r'id="wf-g-run".*?</section>', flow_view.render_page("T"), re.S)
    big = sec and re.search(r"data-gn>(\d+)<", sec.group(0))
    return int(big.group(1)) if big else 0


def test_run_count_equals_the_list_head(conn, monkeypatch):
    """접힌 사슬, 고정한 이슈, 기술지원 창, 이슈 없는 세션, 물음에 선 이슈가 섞여도 목록 머리의 수와 같다."""
    assert menucount.run_count(conn) == _run_head() == 0
    work, pinned, ask, field, root = (new_issue(conn, t, **kw) for t, kw in (
        ("도는 이슈", {}), ("고정하고 도는 이슈", {}), ("물음에 선 이슈", {}), ("현장 창", {"tags": "기술지원"}), ("사슬의 처음", {})))
    new_issue(conn, "아직 안 띄운 이슈")
    tail = new_issue(conn, "사슬의 다음", parent_id=root)
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (pinned,))
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (root,))
    conn.commit()
    _sessions(monkeypatch, *((i, "work", "working") for i in (work, pinned, field, tail, None)), (ask, "wait", "ask"))
    assert menucount.run_count(conn) == _run_head() == 4
    assert menucount.issue_count(conn).n == 1


def test_run_count_raises_without_a_list(conn, monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), sl.PENDING))
    with pytest.raises(RuntimeError, match="세션 목록"):
        menucount.run_count(conn)


# ── 모으기 ───────────────────────────────────────────────────────────────────────────────────

def test_facts_shape(conn, monkeypatch, pcs):
    """「두 저장소의 약속」의 꼴 그대로 — 관제소 PC 가 맨 앞이고, 여유여도 메모리가 있고, 등록 이름이 아니라 `box_name()` 이다."""
    _count(monkeypatch, 9)
    pcs(row("tower", sample(7.7), ssh="local"), row("w1", sample(21.6, avail=4)), {**row("w2"), "last_ok_at": 1798759860.4})
    got = glance.facts(conn, NOW)
    assert got.pop("dec") == 0 and got.pop("dec_at") > 0
    assert got == {"at": int(NOW.timestamp() * 1000), "run": 9,
                   "pcs": [{"n": "타워", "x": 0.4, "lv": "", "m": 75, "mlv": ""},
                           {"n": "w1", "x": 2.7, "lv": "warn", "m": 75, "mlv": ""},
                           {"n": "w2", "off": 1798759860400}]}
    assert glance.facts(conn, NOW, run=3)["run"] == 3 and glance.facts(conn, NOW, run=0)["run"] == 0


def test_hub_levels_are_the_strip_levels(conn, monkeypatch, pcs):
    """정도는 상태 표시줄의 답이다 — 부하 4.2 는 4코어의 1.05배라 바쁨이고 수는 소수 한 자리다."""
    _count(monkeypatch, 0)
    pcs()
    mem = {"used": 95, "total": 100, "free": 5}
    monkeypatch.setattr(boxstat, "SAMPLER", Box(load=(4.2, 1.0, 1.0), mem=mem))
    assert glance.facts(conn, NOW)["pcs"] == [{"n": "타워", "x": 1.1, "lv": "warn", "m": 95, "mlv": "warn"}]
    monkeypatch.setattr(boxstat, "SAMPLER", Box(mem=None))
    assert glance.facts(conn, NOW)["pcs"] == [{"n": "타워", "x": 0.4, "lv": ""}]          # 못 잰 메모리는 칸이 없다


def test_only_seated_pcs(conn, monkeypatch, pcs):
    """띠에 안 서는 PC(빼 둔 시험 PC, 내보내는 중, 이어진 적 없는 PC)는 안 실린다."""
    _count(monkeypatch, 0)
    pcs(row("lg", sample(), jobs="run"), row("out", sample(), jobs="run", codes=((real_pcs.TAKEN_OUT[0], "빼 둠"),)),
        row("bye", sample(), jobs="run", leaving=1), row("stranger", sample()), row("w1", sample()))
    want = [p["n"] for p in statusbar.phone_load(boxstat.SAMPLER, NOW)["pcs"] if p.get("s")]
    got = [p["n"] for p in glance.facts(conn, NOW)["pcs"]]
    assert got == ["타워", *want] and "lg" in got and not {"out", "bye", "stranger"} & set(got)


def test_disk_only_when_stop(conn, monkeypatch, pcs):
    _count(monkeypatch, 0)
    pcs(row("w1", sample(free=14)), row("w2", sample(free=4)))
    monkeypatch.setattr(boxstat, "SAMPLER", Box(disk=[{"path": "/", "pct": 83}]))
    hub, w1, w2 = glance.facts(conn, NOW)["pcs"]
    assert not {"d", "dlv"} & (set(hub) | set(w1))                        # 83%, 86%
    assert (w2["d"], w2["dlv"]) == (96, "stop")
    monkeypatch.setattr(boxstat, "SAMPLER", Box(disk=[{"path": "/", "pct": 40}, {"path": "/data", "pct": 97}]))
    assert glance.facts(conn, NOW)["pcs"][0]["d"] == 97


def test_off_since_unknown_is_zero(conn, monkeypatch, pcs):
    """한 번도 못 읽은 PC 와, 닿았는데 부하만 없는 PC 는 언제부터인지 모른다. 멈춘 수집기는 마지막 값의 때를 안다."""
    _count(monkeypatch, 0)
    pcs(row("w1"), {**row("w2", {**sample(), "load": None}), "last_ok_at": TS})
    monkeypatch.setattr(boxstat, "SAMPLER", Box(at=TS - 600))
    assert glance.facts(conn, NOW)["pcs"] == [{"n": "타워", "off": int((TS - 600) * 1000)}, {"n": "w1", "off": 0}, {"n": "w2", "off": 0}]
    monkeypatch.setattr(boxstat, "SAMPLER", Box(load=None))
    assert glance.facts(conn, NOW)["pcs"][0] == {"n": "타워", "off": 0}


def test_run_missing_while_list_is_empty(conn, monkeypatch, pcs):
    """콘솔이 막 떠 세션 목록이 없으면 `run` 칸이 빠지고 나머지는 산다 — 0 이 서지 않는다."""
    pcs(row("w1", sample()))
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), sl.PENDING))
    got = glance.facts(conn, NOW)
    assert "run" not in got and [p["n"] for p in got["pcs"]] == ["타워", "w1"] and got["dec"] == 0


def test_dec_missing_when_uncounted(conn, monkeypatch, pcs):
    _count(monkeypatch, 2)
    pcs()

    def boom(_conn):
        raise RuntimeError("x")
    monkeypatch.setattr(menucount, "decision_count", boom)
    got = glance.facts(conn, NOW)
    assert not {"dec", "dec_at"} & set(got) and got["run"] == 2


@pytest.mark.parametrize("state", ["first", "restart", "no_file"])
def test_unmeasured_pc_is_left_out(conn, monkeypatch, pcs, state):
    """콘솔이 막 떠 아직 안 잰 PC 는 못 읽은 것이 아니다 — 줄이 빠지고, 이름은 폰에 안 가는 `wait` 에만 든다."""
    _count(monkeypatch, 0)
    monkeypatch.setattr(real_pcs, "SAMPLER", real_pcs.Sampler(rows_fn=lambda: [], runs_fn=lambda *a: []))
    monkeypatch.setattr(boxstat, "SAMPLER", Box(at=None))
    if state == "first":
        pcs(row("w1", code="unseen", why="아직 안 쟀다", at=None), row("w2", sample()))
    elif state == "restart":                                               # 앞 콘솔이 남긴 묵은 줄
        pcs({**row("w1", at=TS - 900), "last_ok_at": TS - 2000}, row("w2", sample()))
    got = glance.facts(conn, NOW)
    if state == "no_file":
        assert got["pcs"] == [] and got["wait"] == ["타워", "w1", "w2"]
    else:
        assert [p["n"] for p in got["pcs"]] == ["w2"] and got["wait"] == (["타워"] if state == "first" else ["타워", "w1"])      # 새로 등록한 PC 는 띠에도 안 선다
    assert "wait" not in glance.doc(got)
    pid, _token = _phone(conn)
    assert "wait" not in json.dumps(glance.phone_act(conn, pid, ON, NOW)[1])


def test_old_row_of_a_measured_pc_is_off(conn, monkeypatch, pcs):
    """이 콘솔이 잰 적 있는데 값이 묵었으면 못 읽은 것이다."""
    _count(monkeypatch, 0)
    s = real_pcs.Sampler(rows_fn=lambda: [], runs_fn=lambda *a: [])
    s._states = {"w1": {}}
    monkeypatch.setattr(real_pcs, "SAMPLER", s)
    pcs({**row("w1", sample(), at=TS - 900), "last_ok_at": TS - 900})
    got = glance.facts(conn, NOW)
    assert got["pcs"][1] == {"n": "w1", "off": int((TS - 900) * 1000)} and "wait" not in got


# ── 글과 지문 ────────────────────────────────────────────────────────────────────────────────

def _pc(n, x=0.7, lv="", m=58, mlv="", **kw):
    return {"n": n, "x": x, "lv": lv, "m": m, "mlv": mlv, **kw}


def _facts(*pcs, run=9, **kw):
    return {"at": 1798761360000, "run": run, "pcs": list(pcs), "dec": 1, "dec_at": 1798761360000, **kw}


def test_doc_is_the_agreed_note():
    f = _facts(_pc("타워"))
    assert glance.doc(f) == {"v": 1, "op": "glance", **f}


def test_doc_drops_idle_pcs_first():
    pcs = [_pc(f"회의실 노트북 {i}") for i in range(60)]
    pcs[20], pcs[40] = _pc("바쁜 PC", 2.7, "warn"), {"n": "못 읽은 PC", "off": 0}
    pcs[58], pcs[59] = _pc("메모리 PC", mlv="warn"), _pc("디스크 PC", d=96, dlv="stop")
    f = _facts(*pcs)
    got = glance.doc(f)
    names = [p["n"] for p in got["pcs"]]
    assert len(apppush._plain(got)) <= apppush.PLAIN_MAX and len(names) < 60 == len(f["pcs"])
    assert {"바쁜 PC", "못 읽은 PC", "메모리 PC", "디스크 PC"} <= set(names)
    assert names[:20] == [f"회의실 노트북 {i}" for i in range(20)]            # 뒤에서부터 뺀다
    assert got["run"] == 9 and got["dec"] == 1


def test_doc_fits_even_when_every_pc_is_busy():
    got = glance.doc(_facts(*(_pc(f"회의실 노트북 {i}", 2.7, "warn") for i in range(60))))
    assert len(apppush._plain(got)) <= apppush.PLAIN_MAX and got["pcs"][0]["n"] == "회의실 노트북 0"


def test_mark_ignores_numbers():
    base = glance.mark(_facts(_pc("타워")))
    assert base == glance.mark(_facts(_pc("타워", 0.8, m=61), at=5, dec=4, dec_at=6))
    others = [_facts(_pc("타워", 1.2, "warn")), _facts(_pc("타워"), run=10), _facts(_pc("타워", d=96, dlv="stop")), _facts(_pc("타워", mlv="warn")),
              _facts({"n": "타워", "off": 0}), _facts(_pc("lg")), _facts(_pc("타워"), _pc("lg"))]
    assert len({base, *map(glance.mark, others)}) == len(others) + 1
    gone = _facts(_pc("타워"))
    del gone["run"]
    assert glance.mark(gone) != base
    assert glance.mark(_facts({"n": "타워", "off": 0})) == glance.mark(_facts({"n": "타워", "off": 5}))


# ── 끝점 ─────────────────────────────────────────────────────────────────────────────────────

def test_on_writes_row_and_answers(conn, monkeypatch, pcs):
    _count(monkeypatch, 9)
    pcs()
    pid, token = _phone(conn)
    code, got = _post(conn, token, ON)
    assert code == 200 and set(got) == {"glance", "dec", "dec_at"} and set(got["glance"]) == {"at", "run", "pcs"}
    assert got["glance"]["run"] == 9 and got["glance"]["pcs"][0]["n"] == "타워"
    r, = _rows(conn)
    assert (r["phone_id"], r["pc"]) == (pid, 1) and r["at"] == r["sent_at"] != ""
    assert r["sent_print"] == glance.mark(got["glance"])                    # 이 답이 그 폰의 첫 글이다
    assert _post(conn, token, {"on": True, "pc": False})[0] == 200 and _rows(conn)[0]["pc"] == 0


def test_on_twice_keeps_sent(conn, monkeypatch, pcs):
    """다시 켜도 보낸 때가 안 지워지고 답을 준 때로 바뀐다."""
    _count(monkeypatch, 9, 10)
    pcs()
    pid, _token = _phone(conn)
    glance.phone_act(conn, pid, ON, NOW)
    first, = _rows(conn)
    glance.phone_act(conn, pid, ON, _later(90))
    second, = _rows(conn)
    assert first["sent_at"] == NOW.isoformat(timespec="seconds") and second["sent_at"] == _later(90).isoformat(timespec="seconds")
    assert second["sent_print"] != first["sent_print"]


def test_failed_gathering_leaves_a_row_to_send_to(conn, monkeypatch, pcs):
    """모으다 져도 켠 것은 남는다 — 지문이 비어 스레드가 5분 뒤에 보낸다."""
    pid, _token = _phone(conn)

    def boom(*_a):
        raise OSError("x")
    monkeypatch.setattr(statusbar, "glance_load", boom)
    with pytest.raises(OSError):
        glance.phone_act(conn, pid, ON, NOW)
    r, = _rows(conn)
    assert r["sent_at"] and r["sent_print"] == ""


def test_off_while_gathering_stays_off(conn, monkeypatch, pcs):
    """모으는 사이에 끈 폰은 꺼진 채다."""
    pid, _token = _phone(conn)
    pcs()

    def off(_conn):
        glance.phone_act(conn, pid, {"on": False, "pc": False})
        return 1
    monkeypatch.setattr(menucount, "run_count", off)
    assert glance.phone_act(conn, pid, ON, NOW)[0] == 200 and _rows(conn) == []


def test_off_removes_row(conn, monkeypatch, pcs):
    _count(monkeypatch, 9)
    pcs()
    _pid, token = _phone(conn)
    _post(conn, token, ON)
    assert _post(conn, token, {"on": False, "pc": False}) == (200, {"ok": True}) and _rows(conn) == []


def test_off_unknown_ok(conn):
    _pid, token = _phone(conn)
    assert _post(conn, token, {"on": False, "pc": True}) == (200, {"ok": True})
    assert glance.phone_act(conn, 999, {"on": False, "pc": True}) == (200, {"ok": True})


@pytest.mark.parametrize("data", [{}, {"on": 1, "pc": True}, {"on": True}, {"on": False}, {"on": True, "pc": None}, [True, True]])
def test_bad_body_400(conn, data):
    _pid, token = _phone(conn)
    code, got = _post(conn, token, data)
    assert (code, got["error"]) == (400, "input") and got["message"] and _rows(conn) == []


def test_needs_a_token(conn):
    assert appdoor.handle(conn, PATH, {}, json.dumps(ON).encode())[0] == 401


def test_run_is_reused_for_60s(conn, monkeypatch, pcs):
    calls = _count(monkeypatch, 9, 10)
    pcs()
    pid, _token = _phone(conn)
    runs = [glance.phone_act(conn, pid, ON, _later(s))[1]["glance"]["run"] for s in (0, 59, 61)]
    assert runs == [9, 9, 10] and len(calls) == 2


def test_recount_held_10s(conn, monkeypatch, pcs):
    """못 센 뒤에도 10초 안에 다시 물으면 다시 안 센다."""
    calls = _count(monkeypatch, RuntimeError("없다"), 9)
    pcs()
    pid, _token = _phone(conn)
    runs = [glance.phone_act(conn, pid, ON, _later(s))[1]["glance"].get("run") for s in (0, 9, 11)]
    assert runs == [None, None, 9] and len(calls) == 2


def test_unlink_drops_row(conn, monkeypatch, pcs):
    _count(monkeypatch, 9)
    pcs()
    pid, token = _phone(conn)
    other, _t = _phone(conn)
    for p in (pid, other):
        glance.phone_act(conn, p, ON, NOW)
    assert appdoor.handle(conn, "/api/app/unlink", {applink.TOKEN_HEADER: token}, b"")[0] == 200
    assert [r["phone_id"] for r in _rows(conn)] == [other]
    glance.phone_act(conn, pid, ON, NOW)                                    # 끊긴 폰은 늦게 온 켜기로도 되살아나지 않는다
    assert [r["phone_id"] for r in _rows(conn)] == [other]


def test_not_a_human_press():
    assert console._human_press(PATH, {}) is False


# ── 보이는 폰 ────────────────────────────────────────────────────────────────────────────────

def test_shown(conn, monkeypatch, pcs):
    _count(monkeypatch, 9)
    pcs()
    assert glance.shown(conn, NOW) is False                                      # 행이 없다
    mute, _t = _phone(conn, push=False)
    glance.phone_act(conn, mute, ON, NOW)
    assert glance.shown(conn, NOW) is False                                      # 보낼 길이 없는 폰
    pid, _t = _phone(conn)
    glance.phone_act(conn, pid, {"on": True, "pc": False}, NOW)
    assert glance.shown(conn, NOW) is False
    glance.phone_act(conn, pid, ON, NOW)
    assert glance.shown(conn, NOW) is True
    conn.execute("UPDATE app_phone SET push_err='relink' WHERE id=?", (pid,))
    assert glance.shown(conn, NOW) is True                                       # 막힌 지 얼마 안 됐다 — 폰의 글이 아직 성하다
    assert glance.shown(conn, NOW + dt.timedelta(minutes=64)) is True
    assert glance.shown(conn, NOW + dt.timedelta(minutes=65)) is False    # 그 뒤로 못 받았다
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (pid,))
    assert glance.shown(conn, NOW) is False
    conn.execute("UPDATE app_phone SET push_err='', off_at='2027-01-01T00:00:00' WHERE id=?", (pid,))
    assert glance.shown(conn, NOW) is False                                      # 끊긴 폰


def test_torn_mark_is_a_change():
    """적힌 지문을 못 읽어도 던지지 않는다 — 그 회차의 다른 폰까지 못 받는다."""
    got = {"at": 1, "run": 9, "pcs": []}
    for torn in ("{", "[1]", "3", "null"):
        assert glance.changed(got, torn) is True and glance.mark(got, torn) == glance.mark(got)


# ── 보내기 ───────────────────────────────────────────────────────────────────────────────────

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
    """가짜 값과 가짜 보내기를 꽂은 `Worker`. `run`·`pcs` 를 고치고 `to` 로 낌새를 바꾼다."""

    def __init__(self, conn, monkeypatch):
        self.conn, self.sign, self.marks, self.gathers, self.lists = conn, 0, 0, 0, Lists()
        self.run, self.pcs, self.wait, self.counts = 9, [_pc("타워")], [], []
        self.sent, self.dead = [], set()
        monkeypatch.setattr(menucount, "run_count", self.count)
        monkeypatch.setattr(apppush, "dec_count", lambda _c: {"dec": 1, "dec_at": 5})
        self.w = glance.Worker(self.send, facts=self.facts, mark=self.look, lists=self.lists)

    def count(self, _conn):
        self.counts.append(1)
        if self.run is None:
            raise RuntimeError("세션 목록이 아직 없다")
        return self.run

    def look(self, _conn):
        self.marks += 1
        return self.sign

    def facts(self, _conn, now, run):
        self.gathers += 1
        return {"at": int(now.timestamp() * 1000), "pcs": list(self.pcs), **({} if run is None else {"run": run}), **({"wait": self.wait} if self.wait else {})}

    def send(self, doc, ids):
        self.sent.append((doc, set(ids)))
        return set(ids) - self.dead

    def to(self, run):
        self.run, self.sign = run, self.sign + 1

    def phone(self, sec=0, run=9):
        """`sec` 초에 켠 폰 — 그때 센 수와 여유인 PC 하나를 첫 글로 받았다."""
        pid, _t = _phone(self.conn)
        at = _later(sec).isoformat(timespec="seconds")
        self.conn.execute("INSERT INTO glance_phone(phone_id, pc, at, sent_at, sent_print) VALUES(?,1,?,?,?)", (pid, at, at, glance.mark(_facts(_pc("타워"), run=run))))
        self.conn.commit()
        glance._RUN = int(_later(sec).timestamp()), run, self.sign
        return pid

    def at(self, minutes, sec=0):
        return self.w.once(self.conn, _later(minutes * 60 + sec))


@pytest.fixture
def rig(conn, monkeypatch):
    return Rig(conn, monkeypatch)


def test_no_phone_reads_one_row(conn, rig):
    seen = []
    conn.set_trace_callback(seen.append)
    assert rig.at(0) == "idle" and len(seen) == 1
    conn.set_trace_callback(None)
    assert (rig.marks, rig.gathers, rig.counts, rig.sent) == (0, 0, [], [])


def test_unreachable_phone_is_not_looked_at(conn, rig):
    pid = rig.phone()
    conn.execute("UPDATE app_phone SET push_err='gone' WHERE id=?", (pid,))
    conn.commit()
    assert rig.at(40) == "idle" and rig.marks == 0


def test_changed_after_5min_sends(conn, rig):
    pid = rig.phone()
    rig.to(10)
    assert rig.at(5) == "sent"
    (doc, ids), = rig.sent
    assert ids == {pid} and (doc["op"], doc["run"], doc["dec"], doc["dec_at"]) == ("glance", 10, 1, 5)
    r, = _rows(conn)
    assert r["sent_at"] == _later(300).isoformat(timespec="seconds") and json.loads(r["sent_print"])[0] == 10
    assert rig.at(10) == "same" and len(rig.sent) == 1


def test_changed_within_5min_waits(rig):
    """5분이 차면 그때의 값으로 한 번."""
    rig.phone()
    for m, n in ((1, 10), (2, 11), (4, 12)):
        rig.to(n)
        assert rig.at(m) == "same"
    assert rig.at(4, 59) == "same" and rig.counts == [] and rig.gathers == 0
    assert rig.at(5) == "sent" and [d["run"] for d, _ in rig.sent] == [12]


def test_same_sends_at_30min(rig):
    rig.phone()
    assert [rig.at(m) for m in (5, 20, 29)] == ["same"] * 3
    assert rig.at(30) == "sent" and rig.at(59) == "same" and rig.at(60) == "sent"


def test_numbers_only_does_not_send(rig):
    rig.phone()
    rig.pcs = [_pc("타워", 0.9, m=70)]
    assert rig.at(6) == "same"
    rig.pcs = [_pc("타워", 1.2, "warn")]
    assert rig.at(7) == "sent"


def test_back_and_forth_sends_nothing(rig):
    rig.phone()
    rig.pcs = [_pc("타워", 1.2, "warn")]
    rig.to(10)
    assert rig.at(3) == "same"
    rig.pcs = [_pc("타워")]
    rig.to(9)
    assert rig.at(6) == "same" and rig.sent == []


def test_two_phones_each_own_clock(rig):
    a, b = rig.phone(0), rig.phone(180)
    rig.pcs = [_pc("타워", 1.2, "warn")]
    assert rig.at(5) == "sent" and rig.at(7) == "same" and rig.at(8) == "sent"
    assert [ids for _, ids in rig.sent] == [{a}, {b}]


def test_failed_send_waits_5min(conn, rig):
    a, b = rig.phone(), rig.phone()
    rig.pcs, rig.dead = [_pc("타워", 1.2, "warn")], {a}
    assert rig.at(5) == "sent"
    assert {r["phone_id"]: r["sent_at"] for r in _rows(conn)} == {a: NOW.isoformat(timespec="seconds"), b: _later(300).isoformat(timespec="seconds")}
    assert rig.at(9, 59) == "same" and rig.at(10) == "fail" and rig.at(14) == "same"
    rig.dead = set()
    assert rig.at(15) == "sent" and [ids for _, ids in rig.sent] == [{a, b}, {a}, {a}]


def test_recount_only_when_marked(rig):
    """낌새가 같으면 안 세고, 바뀌어도 5분에 한 번이다."""
    rig.phone()
    for m in range(5, 30):
        rig.at(m)
    assert rig.counts == []
    for m in range(31, 61):
        rig.sign += 1
        rig.at(m)
    assert 5 <= len(rig.counts) <= 6


def test_recount_after_a_refresh_by_the_phone(rig):
    """끝점이 센 수에는 낌새가 없다 — 그 뒤 5분이 지나 한 번 세고 만다."""
    rig.phone()
    glance._RUN = (*glance._RUN[:2], None)
    for m in range(5, 20):
        rig.at(m)
    assert len(rig.counts) == 1


def test_missing_run_is_no_news(conn, rig):
    """9 → 못 셈 → 9 는 바뀐 것이 아니고, 그 사이 다른 까닭으로 나간 글의 지문도 9 를 잇는다."""
    rig.phone()
    rig.to(None)
    assert rig.at(5) == "same" and len(rig.counts) == 1
    assert rig.at(9) == "same" and len(rig.counts) == 1                     # 못 세어도 5분에 한 번
    rig.pcs = [_pc("타워", 1.2, "warn")]
    assert rig.at(9, 20) == "sent" and "run" not in rig.sent[0][0] and json.loads(_rows(conn)[0]["sent_print"])[0] == 9
    rig.run = 9
    assert rig.at(15) == "same" and len(rig.counts) == 2 and len(rig.sent) == 1


def test_first_known_run_is_news(rig):
    rig.phone(run=None)
    assert rig.at(5) == "sent" and rig.sent[0][0]["run"] == 9


def test_unmeasured_pc_is_no_news(rig):
    """콘솔이 막 떠 아직 안 잰 PC 로는 안 보낸다. 등록에서 뺀 PC 는 바뀐 것이다."""
    rig.phone()
    rig.pcs, rig.wait = [], ["타워"]
    assert rig.at(5) == "same"
    rig.pcs, rig.wait = [_pc("타워")], []
    assert rig.at(6) == "same"
    rig.pcs = []
    assert rig.at(7) == "sent"


def test_empty_print_is_sent(conn, rig):
    rig.phone()
    conn.execute("UPDATE glance_phone SET sent_print=''")
    conn.commit()
    assert rig.at(4) == "same" and rig.at(5) == "sent"


def test_waits_for_fresh_list_then_gives_up_at_180s(rig):
    rig.phone()
    rig.to(10)
    rig.lists.at = _later(0).timestamp()
    assert rig.at(5) == "wait" and rig.w.waiting and rig.lists.asked == 1
    rig.lists.working = True
    assert rig.at(7, 59) == "wait" and rig.lists.asked == 1 and rig.counts == []
    assert rig.at(8) == "sent" and not rig.w.waiting and len(rig.counts) == 1
    rig.lists.at, rig.run = float("inf"), 11                                # 묵은 목록으로 셌으니 낌새가 같아도 한 번 더 센다
    assert rig.at(13) == "sent" and rig.sent[-1][0]["run"] == 11
    assert rig.at(18) == "same" and len(rig.counts) == 2


def test_fresh_list_counts_at_once(rig):
    rig.phone()
    rig.to(10)
    rig.lists.at = _later(0).timestamp()
    assert rig.at(5) == "wait"
    rig.lists.at = _later(301).timestamp()
    rig.sign += 1                                                           # 모으는 사이 또 바뀌었다 — 지금 세고, 5분 뒤 다시 센다
    assert rig.at(5, 3) == "sent" and len(rig.counts) == 1
    rig.lists.at = float("inf")
    assert rig.at(9) == "same" and len(rig.counts) == 1
    assert rig.at(10, 3) == "same" and len(rig.counts) == 2


def test_refresh_while_sending_is_kept(conn, rig):
    """보내는 사이 폰이 새로 고쳤으면 그 답의 때와 지문이 남는다."""
    pid = rig.phone()
    rig.to(10)
    send = rig.send

    def slow(doc, ids):
        conn.execute("UPDATE glance_phone SET sent_at='2030-01-01T00:00:00', sent_print='x' WHERE phone_id=?", (pid,))
        conn.commit()
        return send(doc, ids)
    rig.w._send = slow
    assert rig.at(5) == "sent" and _rows(conn)[0]["sent_print"] == "x"


def test_worker_with_real_facts(conn, monkeypatch, pcs):
    """끝점이 센 수를 스레드가 이어 쓴다 — 진짜 모으기로."""
    calls = _count(monkeypatch, 9)
    pcs()
    pid, _token = _phone(conn)
    glance.phone_act(conn, pid, ON, NOW)
    sent = []
    w = glance.Worker(lambda doc, ids: sent.append(doc) or ids, mark=lambda c: 1, lists=Lists())
    assert w.once(conn, _later(299)) == "same" and len(calls) == 1
    monkeypatch.setattr(boxstat, "SAMPLER", Box(at=TS + 300))
    assert w.once(conn, _later(300)) == "same" and len(calls) == 2
    monkeypatch.setattr(boxstat, "SAMPLER", Box(load=(4.2, 1.0, 1.0), at=TS + 320))
    assert w.once(conn, _later(320)) == "sent" and len(calls) == 2
    assert set(sent[0]) == {"v", "op", "at", "run", "pcs", "dec", "dec_at"}


def test_sink_off_sends_nothing(monkeypatch):
    monkeypatch.setattr(apppush, "glance", lambda doc, ids: ids)
    assert glance._phones({}, {1}) == set()
    monkeypatch.setattr(glance.notify, "enabled_sinks", lambda env=None: ["app"])
    assert glance._phones({}, {1}) == {1}


def test_loop_survives_and_closes(capsys):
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
        bad.waiting = len(waits) == 2
        if len(waits) == 4:
            raise Stop
    with pytest.raises(Stop):
        glance._loop(bad, wait=wait)
    assert waits == [glance.TICK_SEC, glance.TICK_SEC, glance.NEAR_SEC, glance.TICK_SEC]
    assert capsys.readouterr().err.count("[glance] 회차 실패 — RuntimeError: 깨짐") == 3
    with pytest.raises(Exception, match="closed"):
        bad.conn.execute("SELECT 1")


def test_console_main_starts_the_glance(monkeypatch, _no_console_threads):
    import helpers
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "glance" in _no_console_threads
    monkeypatch.setattr(glance, "start_thread", lambda: "th")
    assert helpers._REAL_GLANCE_NOTE() == "th"
