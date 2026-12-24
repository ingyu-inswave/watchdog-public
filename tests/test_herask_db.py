"""「여기서 묻기」(이슈 #20628) 저장 — `here_ask` 표, 하루 상한, 오래된 것 정리, 설정 다섯, 대화 검색에서 빼기, 보관 대장."""
import datetime as dt
import os
import sqlite3

import pytest

import defaults
import herask_db
import retention
import talk
import tracker

NOW = dt.datetime(2026, 12, 22, 12, 0, 0)
RID = "r" + "a1" * 12


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _add(conn, root=None, *, at=None, sid="sid-1", state="done", **kw):
    args = {"root": root, "kind": "ask", "face": "file", "key": "watchdog:a.py", "url": "/code?path=a.py", "label": "a.py",
            "quote": "회차", "q": "", "model": "sonnet", "sid": sid, "src_hash": "h", "part": False, "read": {"face": "file"}}
    args.update({c: v for c, v in kw.items() if c in args})
    i = herask_db.add(conn, **args)
    cols = {"state": state, **{c: v for c, v in kw.items() if c not in args}}
    if at is not None:
        cols["at"] = at.isoformat(timespec="seconds")
    herask_db.update(conn, i, **cols)
    return i


def _file(sid, root=None):
    d = root or herask_db.transcript_dir()
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, sid + ".jsonl")
    open(p, "w").close()
    return p


# ── 행 ──────────────────────────────────────────────────────────────

def test_첫_물음은_자기_번호가_묶음이고_이어_묻기는_묶음을_따른다(conn):
    first = _add(conn)
    more = _add(conn, first)
    assert herask_db.get(conn, first)["root"] == first
    assert [r["id"] for r in herask_db.thread(conn, first)] == [first, more]
    row = herask_db.get(conn, first)
    assert row["read"] == {"face": "file"} and row["src"] == [] and row["at"]
    herask_db.update(conn, first, src=["https://a"], m="뜻", none=True)
    row = herask_db.get(conn, first)
    assert row["src"] == ["https://a"] and row["m"] == "뜻" and row["none"] == 1
    assert herask_db.get(conn, 9999) is None


def test_모르는_칸과_상태는_거절한다(conn):
    i = _add(conn)
    with pytest.raises(ValueError):
        herask_db.update(conn, i, nope=1)
    with pytest.raises(ValueError):
        herask_db.update(conn, i, state="끝")


# ── 같은 말·같은 글 ─────────────────────────────────────────────────

def test_같은_말은_공백을_눌러_본다(conn):
    assert herask_db.qkey("  산  세션은\n\t하나 ") == "산 세션은 하나"
    first = _add(conn, quote="산 세션은\n하나")
    newer = _add(conn, quote="산  세션은 하나")
    _add(conn, quote="산 세션은 하나", state="cut")          # 끝나지 않은 답은 다시 쓰지 않는다
    _add(conn, first, quote="산 세션은 하나")                  # 이어 묻기는 첫 물음이 아니다
    assert herask_db.find_same(conn, "file", ["watchdog:a.py"], " 산 세션은 하나 ") == newer
    assert herask_db.find_same(conn, "file", ["watchdog:a.py"], "산 세션") is None


def test_고른_글이_없는_물음은_같은_말이_없다(conn):
    _add(conn, quote="", q="첫 물음")
    assert herask_db.find_same(conn, "file", ["watchdog:a.py"], "") is None


def test_다른_글은_갈린다(conn):
    a = _add(conn, m="\n  첫 줄\n둘째 줄")
    b = _add(conn, key="watchdog:b.py", label="b.py", h="여기서 한 줄", none=True)
    d = _add(conn, face="docs")
    _add(conn, state="fail", quote="실패한 말")
    assert herask_db.find_same(conn, "file", ["watchdog:b.py"], "회차") == b
    assert herask_db.find_same(conn, "report", ["watchdog:a.py"], "회차") is None
    same, other = herask_db.recent(conn, "file", ["watchdog:a.py"])
    assert [r["root"] for r in same] == [a]
    assert [r["root"] for r in other] == [d, b]
    assert same[0] == {"root": a, "quote": "회차", "q": "", "at": same[0]["at"], "s": "첫 줄", "label": "a.py", "none": False}
    assert other[1]["s"] == "여기서 한 줄" and other[1]["none"] is True
    same, other = herask_db.recent(conn, "file", ["watchdog:a.py"], limit=1)
    assert len(same) == 1 and len(other) == 1


def test_talk_ids_로_묶인_번호는_같은_글(conn):
    old = _add(conn, face="talk", key="12")
    assert herask_db.find_same(conn, "talk", ["501", "12"], "회차") == old
    assert herask_db.find_same(conn, "talk", [501, 12], "회차") == old
    same, other = herask_db.recent(conn, "talk", ["501", "12"])
    assert [r["root"] for r in same] == [old] and other == []


# ── 상한·값 ─────────────────────────────────────────────────────────

def test_하루_100번이면_막는다(conn):
    for _ in range(99):
        _add(conn, at=NOW)
    _add(conn, at=dt.datetime(2026, 12, 21, 23, 59, 59))        # 어제(지역 시각)는 안 센다
    assert herask_db.today(conn, NOW)[0] == 99 and not herask_db.over_cap(conn, NOW)
    _add(conn, at=dt.datetime(2026, 12, 22, 0, 0, 0), state="fail")
    assert herask_db.today(conn, NOW)[0] == herask_db.DAY_CALLS and herask_db.over_cap(conn, NOW)


def test_하루_10달러면_막는다(conn):
    a = _add(conn, at=NOW)
    b = _add(conn, at=dt.datetime(2026, 12, 21, 23, 59, 59))
    herask_db.update(conn, a, cost_usd=9.5)
    herask_db.update(conn, b, cost_usd=5.0)
    assert herask_db.today(conn, NOW) == (1, 9.5) and not herask_db.over_cap(conn, NOW)
    c = _add(conn, at=NOW)
    herask_db.update(conn, c, cost_usd=0.5)
    assert herask_db.over_cap(conn, NOW)


def test_누적값에서_앞_물음을_뺀다(conn):
    first = _add(conn, sid="s-a")
    herask_db.update(conn, first, cost_usd=0.0002612)
    web = _add(conn, first, kind="web", sid="s-w")             # 다른 세션의 값은 안 뺀다
    herask_db.update(conn, web, cost_usd=0.02)
    assert 0.0003499 - herask_db.spent(conn, first, "s-a") == pytest.approx(0.0000887)
    assert herask_db.spent(conn, first, "s-none") == 0.0


def test_어림값은_하루_몫에만_든다(conn):
    a = _add(conn, at=NOW, sid="s-a")
    herask_db.update(conn, a, cost_usd=0.1, est_usd=9.9)
    assert herask_db.today(conn, NOW)[1] == pytest.approx(10.0) and herask_db.over_cap(conn, NOW)
    assert herask_db.spent(conn, a, "s-a") == 0.1


def test_이어_묻기_수는_끝까지_받은_것과_도는_것만_센다(conn):
    first = _add(conn)
    assert herask_db.more_count(conn, first) == 0
    for state in ("done", "run", "cut", "lost", "fail", "stopped"):
        _add(conn, first, state=state)
    _add(conn, first, kind="web")
    assert herask_db.more_count(conn, first) == 2


def test_보낸_표로_찾는다(conn):
    first = _add(conn)                                     # 표 없이 온 물음은 빈 표로도 안 찾는다
    more = herask_db.add(conn, **{"root": first, "kind": "ask", "face": "file", "key": "k", "url": "", "label": "", "quote": "", "q": "왜",
                                  "model": "sonnet", "sid": "s", "src_hash": "", "part": False, "read": {}, "rid": RID})
    assert herask_db.by_rid(conn, RID)["id"] == more
    assert herask_db.by_rid(conn, "") is None and herask_db.by_rid(conn, "r" + "0" * 24) is None


def test_끊긴_행을_닫는다(conn):
    alive = _add(conn, state="run")
    dead = _add(conn, state="run")
    done = _add(conn)
    assert herask_db.close_lost(conn, [alive]) == 1
    assert [herask_db.get(conn, i)["state"] for i in (alive, dead, done)] == ["run", "lost", "done"]
    assert herask_db.get(conn, dead)["ended"]
    assert herask_db.close_lost(conn, []) == 1
    lock = sqlite3.connect(conn.execute("PRAGMA database_list").fetchone()[2], isolation_level=None)
    lock.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("PRAGMA busy_timeout=0")
        assert herask_db.close_lost(conn, []) == 0              # 닫을 것이 없으면 쓰기 잠금을 잡지 않는다
    finally:
        lock.close()


# ── 정리 ────────────────────────────────────────────────────────────

def _ago(days):
    return NOW - dt.timedelta(days=days)


def test_오래된_묶음과_기록_파일을_지운다(conn):
    young = _add(conn, at=_ago(29), sid="s-young")
    old = _add(conn, at=_ago(31), sid="s-old")
    old_web = _add(conn, old, at=_ago(31), sid="s-old-web", kind="web")
    live = _add(conn, at=_ago(60), sid="s-live")                 # 묶음의 마지막 물음이 새로우면 남는다
    live_more = _add(conn, live, at=_ago(1), sid="s-live")
    files = {s: _file(s) for s in ("s-young", "s-old", "s-old-web", "s-live")}
    assert herask_db.sweep(conn, NOW) == 1
    assert [i for i in (young, old, old_web, live, live_more) if herask_db.get(conn, i)] == [young, live, live_more]
    assert [s for s, p in files.items() if os.path.exists(p)] == ["s-young", "s-live"]


def test_두는_날은_설정을_따른다(conn):
    i = _add(conn, at=_ago(8), sid="s-8")
    tracker.setting_set(conn, "here.keep", "7")
    assert herask_db.sweep(conn, NOW) == 1 and herask_db.get(conn, i) is None


def test_기록은_herask_몫의_자리에서만_지운다(conn, tmp_path):
    _add(conn, at=_ago(31), sid="s-old")
    _add(conn, at=_ago(31), sid="../other/s-out")                # 자리 밖을 가리키는 값은 파일을 건드리지 않는다
    mine = _file("s-old")
    stray = _file("s-stray")                                     # 표에 없는 파일은 남는다
    other = _file("s-old", str(tmp_path / "projects" / "other"))
    out = _file("s-out", str(tmp_path / "projects" / "other"))
    herask_db.sweep(conn, NOW)
    assert not os.path.exists(mine)
    assert os.path.exists(stray) and os.path.exists(other) and os.path.exists(out)


def test_파일을_못_지우면_행을_남겨_다음에_다시_한다(conn):
    i = _add(conn, at=_ago(31), sid="s-dir")
    os.makedirs(os.path.join(herask_db.transcript_dir(), "s-dir.jsonl"))      # 폴더라 os.remove 가 진다
    assert herask_db.sweep(conn, NOW) == 0 and herask_db.get(conn, i)


def test_하루에_한_번만_훑는다(conn):
    herask_db.sweep(conn, NOW)
    i = _add(conn, at=_ago(31))
    assert herask_db.sweep(conn, NOW + dt.timedelta(hours=11)) == 0 and herask_db.get(conn, i)
    assert herask_db.sweep(conn, NOW + dt.timedelta(days=1)) == 1 and herask_db.get(conn, i) is None


# ── 설정·검색·대장 ──────────────────────────────────────────────────

def test_설정_여섯의_공장값(conn):
    want = {"here.chip": ("on", ["on", "off"]), "here.model": ("sonnet", ["haiku", "sonnet", "opus", "fable"]),
            "here.effort": ("low", ["low", "medium", "high", "xhigh", "max"]),
            "here.scope": ("all", ["all", "near"]), "here.web": ("click", ["click", "off"]), "here.keep": ("30", ["7", "30", "90"])}
    for key, (value, options) in want.items():
        s = defaults.spec(key)
        assert (s.group, s.scope) == ("ui", "person") and s.label.startswith("여기서 묻기 — ")
        assert [v for v, _ in s.options] == options
        assert defaults.get(conn, key) == value


def test_대화_검색은_herask_기록을_안_읽는다(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(root))
    monkeypatch.setattr(talk, "PROJECTS_DIR", str(root))
    mine = _file("s-mine")
    other = _file("s-other", str(root / "-home-x-repo"))
    assert talk.sources() == [other] and os.path.exists(mine)


def test_보관_대장에_자리가_선다(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    place = {p["key"]: p for p in retention.core_places()}["here-ask"]
    assert place["path"] == herask_db.transcript_dir()
    assert place["disposal"] == "비우기" and place["runner"] == "" and place["clean_why"]["short"]
    assert retention.is_core_key("here-ask")
