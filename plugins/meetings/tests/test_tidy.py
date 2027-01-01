"""고른 생각의 정리(`tidy`, 이슈 #20744). 자리는 `isolate.py` 가 tmp 로 돌리고, 진짜 세션은 띄우지 않는다."""
import hashlib
import json
import os
import sqlite3
import subprocess
import threading
import time

import pytest

import acctroom
import apprec
import defaults
import helpers
import meetings
import memos
import memounits
import thoughts
import tidy
import tracker
import went
from test_thoughts import INBOX, ogg_page

SECS = 21


@pytest.fixture
def ran(monkeypatch):
    """띄운 메모의 mid 목록. 발사는 늘 된다."""
    out = []
    monkeypatch.setattr(memos, "launch", lambda mid: out.append(mid) or ("s", 0, ""))
    return out


def thought(text, at="261226_143200", secs=SECS):
    data = ogg_page(0) + ogg_page(48000 * secs, text.encode()[:200] or b"x")
    rid = apprec.new({"sha256": hashlib.sha256(data + at.encode()).hexdigest(), "size": len(data), "name": "q.ogg", "title": "",
                      "kind": "quick", "src": "quick", "at": at}, "폰 1")["id"]
    thoughts_dir = os.path.join(thoughts.QUICK_DIR, rid)
    os.makedirs(thoughts_dir)
    thoughts._write(os.path.join(thoughts_dir, "text.txt"), text)
    thoughts._write_meta({"id": rid, "at": int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S"))), "secs": secs,
                          "arrived": 1, "made": 1, "phone": "폰 1", "ext": ".ogg", "memos": []})
    return rid


def account(name="a1", weekly=10, **kw):
    acctroom.publish([{"name": name, "weekly_pct": weekly, "resets_at": None, "active": True}], **kw)


def setting(key, value):
    conn = tracker.connect()
    try:
        defaults.put(conn, key, value)
        conn.commit()
    finally:
        conn.close()


def refused(ids, who=None, once="o"):
    with pytest.raises(tidy.NoTidy) as e:
        tidy.start(ids, tidy.reader()["key"] if who is None else who, once)
    return e.value


def memo_dirs():
    return os.listdir(memos.MEMOS_DIR) if os.path.isdir(memos.MEMOS_DIR) else []


def marks(rid):
    return thoughts.load_meta(rid)["memos"]


def test_only_the_picked_go_into_the_memo(ran):
    account("a1")
    late, early, other = thought("늦은 생각", "261226_143200"), thought("이른 생각", "261225_090500", 65), thought("셋째")
    mid = tidy.start([late, early, late], tidy.reader()["key"], "o1")
    assert ran == [mid]
    assert memos.read_text(mid, "raw.txt") == (
        "## 2026-12-25 09:05 (65초)\n\n이른 생각\n\n## 2026-12-26 14:32 (21초)\n\n늦은 생각\n")
    meta = memos.load_meta(mid)
    assert (meta["title"], meta["source"], meta["source_key"], meta["thoughts"]) == ("아이디어 2건", "quick", "", [early, late])
    for rid in (late, early):
        assert [(m["mid"], m["who"]) for m in marks(rid)] == [(mid, "a1")]
    assert marks(other) == []


def test_unknown_length_has_no_parens(ran):
    rid = thought("생각")
    meta = thoughts.load_meta(rid)
    thoughts._write_meta(dict(meta, secs=None))
    assert memos.read_text(tidy.start([rid], tidy.reader()["key"], "o"), "raw.txt") == "## 2026-12-26 14:32\n\n생각\n"


def test_twice_the_same_press_makes_one_memo(monkeypatch):
    ran, gate = [], threading.Event()

    def slow(mid):
        ran.append(mid)
        gate.wait(5)
        return "s", 0, ""
    monkeypatch.setattr(memos, "launch", slow)
    rid, who, got = thought("생각"), tidy.reader()["key"], []
    both = [threading.Thread(target=lambda: got.append(tidy.start([rid], who, "same"))) for _ in range(2)]
    for t in both:
        t.start()
    gate.set()
    for t in both:
        t.join(10)
    assert len(got) == 2 and got[0] == got[1] and ran == [got[0]] == memo_dirs()
    assert [m["mid"] for m in marks(rid)] == ran
    assert tidy.start([rid], who, "next") != got[0]                      # 새로 고른 것은 새 메모다


def test_the_same_press_after_a_restart_makes_no_second_memo(ran):
    """답을 받기 전에 콘솔이 다시 뜨면 기억이 빈다 — 화면은 같은 `once` 로 다시 누른다."""
    rid, who = thought("생각"), tidy.reader()["key"]
    mid = tidy.start([rid], who, "same")
    tidy._made.clear()
    assert tidy.start([rid], who, "same") == mid and ran == [mid]
    assert tidy.start([rid], who, "") != mid                             # 표가 없는 누름은 앞의 것과 묶지 않는다


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("how", ["fail", "delete"])
def test_the_same_press_starts_afresh_after_its_memo_is_lost(ran, how, restart):
    """진 메모나 지운 메모를 주면 고른 것만 비고 아무것도 안 뜬다."""
    rid, who = thought("생각"), tidy.reader()["key"]
    old = tidy.start([rid], who, "same")
    if how == "fail":
        fail(old)
    else:
        memos.handle_delete(old)
    if restart:
        tidy._made.clear()
    got = []
    both = [threading.Thread(target=lambda: got.append(tidy.start([rid], who, "same"))) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join(10)
    new = ran[-1]
    assert got == [new, new] and len(ran) == 2 and marks(rid)[-1]["mid"] == new
    assert how == "delete" or new != old
    tidy._made.clear()                                                   # 진 것과 도는 것이 같은 표를 달고 있다
    assert tidy.start([rid], who, "same") == new and len(ran) == 2


def test_the_same_press_keeps_a_finished_or_unreadable_memo(ran):
    rid, who = thought("생각"), tidy.reader()["key"]
    mid = tidy.start([rid], who, "same")
    path = memos._meta_path(mid)
    with open(path, encoding="utf-8") as f:
        was = f.read()
    with open(path, "w", encoding="utf-8") as f:                         # 정리 세션이 고쳐 쓰는 중이다
        f.write(was[:20])
    assert tidy.start([rid], who, "same") == mid
    memos._write_meta(mid, dict(json.loads(was), status="완료"))
    assert tidy.start([rid], who, "same") == mid and ran == [mid]


def test_only_the_last_presses_are_remembered(ran):
    rid, who = thought("생각"), tidy.reader()["key"]
    first = tidy.start([rid], who, "0")
    for n in range(1, tidy.ONCE_MAX + 1):
        tidy.start([rid], who, str(n))
    assert len(tidy._made) == tidy.ONCE_MAX and "0" not in tidy._made
    assert tidy.start([rid], who, "0") == first                          # 기억에서 밀려도 메모의 표로 찾는다


def test_a_changed_account_does_not_launch(ran):
    account("a1")
    rid, who = thought("생각"), tidy.reader()["key"]
    account("a2", 40)
    e = refused([rid], who)
    assert (e.word, e.extra["reader"]["name"], e.extra["reader"]["used"]) == ("who", "a2", 40)
    assert (ran, memo_dirs(), marks(rid)) == ([], [], [])
    assert tidy.start([rid], e.extra["reader"]["key"], "o") == ran[0]    # 거절은 기억하지 않는다


def test_a_marked_switch_is_seen_before_the_next_publish(ran):
    """사람이 계정을 바꾼 바로 뒤, 다음 스냅숏이 서기 전에도 옛 계정으로 누른 것은 띄우지 않는다."""
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True},
                      {"name": "a2", "weekly_pct": 73, "resets_at": None, "active": False}])
    rid, who = thought("생각"), tidy.reader()["key"]
    assert acctroom.mark_active("a2") is True
    err = refused([rid], who)
    assert err.word == "who" and (err.extra["reader"]["name"], err.extra["reader"]["used"]) == ("a2", 73)
    assert ran == [] and memo_dirs() == [] and marks(rid) == []


def test_a_deleted_pick_does_not_launch(ran, tmp_path):
    keep, lost = thought("남은 것"), thought("지운 것", "261226_150000")
    assert thoughts.delete(lost, str(tmp_path / INBOX))
    e = refused([keep, lost, "../x"])
    assert (e.word, e.extra["ids"]) == ("gone", [lost, "../x"])
    assert (ran, memo_dirs(), marks(keep)) == ([], [], [])


def test_a_pick_deleted_while_marking_does_not_launch(ran, monkeypatch):
    """확인한 뒤 적는 사이에 지워진 것 — 되돌리고 무엇이 없는지 말한다."""
    keep, lost = thought("남은 것"), thought("지운 것", "261226_150000")
    real = thoughts.add_memo
    monkeypatch.setattr(thoughts, "add_memo", lambda rid, *a, **k: rid != lost and real(rid, *a, **k))
    e = refused([keep, lost])
    assert (e.word, e.extra["ids"], ran, memo_dirs(), marks(keep)) == ("gone", [lost], [], [], [])


def test_limits(ran, monkeypatch):
    assert refused([]).word == "none"
    assert refused([f"{n:032x}" for n in range(51)]).word == "many"
    half = thought("가" * 50_000)
    assert refused([half, thought("나" * 50_001, "261226_150000")]).word == "long"
    assert (ran, memo_dirs()) == ([], [])
    tidy.start([half, thought("다" * 50_000, "261226_160000")], tidy.reader()["key"], "o")
    assert len(ran) == 1


@pytest.mark.parametrize("how", ["rc", "raise"])
def test_a_refused_launch_leaves_no_memo(monkeypatch, how):
    def launch(mid):
        if how == "raise":
            raise RuntimeError("못 띄움")
        return "s", 2, "refused: 못 띄움"
    monkeypatch.setattr(memos, "launch", launch)
    rid = thought("비밀 생각")
    e = refused([rid])
    assert e.word == "launch" and "못 띄움" in e.message and "비밀" not in str(e)
    assert (memo_dirs(), marks(rid), tidy._made) == ([], [], {})


def test_a_timed_out_launch_keeps_the_memo(monkeypatch):
    def launch(*a, **kw):
        raise subprocess.TimeoutExpired("claude-run", 20)
    monkeypatch.setattr(memos.dispatch, "run_claude", launch)
    rid, who = thought("생각"), tidy.reader()["key"]
    mid = tidy.start([rid], who, "o")
    assert memo_dirs() == [mid] == [m["mid"] for m in marks(rid)]
    assert tidy.start([rid], who, "o") == mid


# ── 누가 읽나 ───────────────────────────────────────────────────────────────


def test_reader_names_the_model_when_not_claude(monkeypatch, tmp_path):
    account("a1", 99)
    helpers.fake_driver(monkeypatch, tmp_path)
    setting("driver.on", "api")
    assert tidy.reader() == {"kind": "model", "name": "fake-small", "used": None, "tight": False, "key": "model:fake-small"}


def test_reader_tight_at_the_floor():
    setting("launch.acct_floor", "97")
    for pct, tight in ((97, True), (96, False)):
        account("a1", pct)
        assert tidy.reader() == {"kind": "acct", "name": "a1", "used": pct, "tight": tight, "key": "acct:a1"}
    setting("launch.acct_floor", "0")                                   # 0 은 기준을 끈 것이다
    account("a1", 100)
    assert tidy.reader()["tight"] is False


def test_reader_without_a_fresh_snapshot():
    nobody = {"kind": "none", "name": "", "used": None, "tight": False, "key": "none:"}
    assert tidy.reader() == nobody
    account("a1", 99, now=time.time() - acctroom.STALE_S - 60)          # 낡았다 — 이름만 안다
    assert tidy.reader() == {"kind": "acct", "name": "a1", "used": None, "tight": False, "key": "acct:a1"}


def test_reader_when_no_driver_can_be_picked(monkeypatch):
    def pick(*a, **kw):
        raise tidy.driver.Refused("없다")
    monkeypatch.setattr(tidy.driver, "pick", pick)
    assert tidy.reader()["kind"] == "none"


# ── 메모의 지금 ─────────────────────────────────────────────────────────────


def test_memo_state(ran):
    account("a1")
    mid = tidy.start([thought("생각")], tidy.reader()["key"], "o")
    got = tidy.memo_state(mid, set())
    assert (got["mid"], got["state"], got["title"], got["who"]) == (mid, "run", "아이디어 1건", "a1")
    assert abs(got["at"] - time.time()) < 60
    meta = memos.load_meta(mid)
    old = int(time.time()) - meetings.RUN_GRACE_S - 5
    memos._write_meta(mid, dict(meta, run={"label": "s", "at": old, "rc": 0}))
    assert tidy.memo_state(mid, {"s"})["state"] == "run"
    assert tidy.memo_state(mid, set())["state"] == "fail"
    memos._write_meta(mid, dict(meta, status="완료", subject="장보기"))
    assert (tidy.memo_state(mid)["state"], tidy.memo_state(mid)["title"]) == ("done", "장보기")
    memos.handle_delete(mid)
    assert tidy.memo_state(mid) is None and tidy.memo_state("../x") is None


LOST = tidy.recdoor.RUN_LOST_S


def _memo(run=None, age=0, **over):
    """메타를 `age` 초 전에 마지막으로 쓴 메모 하나."""
    mid = memos.create_memo("글", "아이디어 1건", "quick", extra={"thoughts": [], "at": 1, **over})
    if run is not None:
        memos._write_meta(mid, dict(memos.load_meta(mid), run=run))
    then = time.time() - age
    os.utime(memos._meta_path(mid), (then, then))
    return mid


@pytest.mark.parametrize("live", [None, set()])
def test_a_tidy_without_a_run_record_fails_after_a_while(monkeypatch, live):
    """띄우다 콘솔이 죽으면 발사 기록이 없다 — 메타를 마지막에 쓴 때로 가른다. 메모의 `at`(여기서는 1)은 보지 않는다."""
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: live)
    assert tidy.memo_state(_memo(age=LOST - 60), live)["state"] == "run"
    assert tidy.memo_state(_memo(age=LOST + 60), live)["state"] == "fail"
    assert tidy.memo_state(_memo(age=LOST + 60, status="완료"), live)["state"] == "done"


@pytest.mark.parametrize("live", [None, set()])
def test_a_timed_out_launch_fails_after_a_while(monkeypatch, live):
    """이름 없이 끝난 발사 — 발사한 때로 가른다. 메타를 그 뒤에 고쳤어도 늘어나지 않는다."""
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: live)
    now = int(time.time())
    run = {"label": "", "rc": None}
    assert tidy.memo_state(_memo(dict(run, at=now - LOST + 60), age=2 * LOST), live)["state"] == "run"
    old = dict(run, at=now - LOST - 60)
    assert tidy.memo_state(_memo(old), live)["state"] == "fail"
    assert tidy.memo_state(_memo(old, status="완료"), live)["state"] == "done"


def test_unknown_liveness_falls_back_to_the_clock(monkeypatch):
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: None)
    now = int(time.time())
    fresh, old = ({"label": "s", "at": now - age, "rc": 0} for age in (LOST - 60, LOST + 60))
    assert tidy.memo_state(_memo(fresh, age=2 * LOST))["state"] == "run"
    assert tidy.memo_state(_memo(old))["state"] == "fail"
    assert tidy.memo_state(_memo(old), {"s"})["state"] == "run"         # 생사를 알면 오래 도는 것은 도는 것이다


def test_a_rerun_of_an_old_memo_is_running(monkeypatch):
    """막 다시 띄운 것은 처음 만든 때가 오래됐어도, 발사가 시한을 넘겼어도 「정리 중」이다."""
    seen, mid = [], _memo({"label": "s", "at": 1, "rc": 0}, age=30 * 86400)
    assert tidy.memo_state(mid, set())["state"] == "fail"

    def slow(*a, **kw):
        seen.append(tidy.memo_state(mid, set())["state"])               # 뜨는 사이 — 발사 기록이 없다
        raise subprocess.TimeoutExpired("claude", 1)
    monkeypatch.setattr(memos.dispatch, "run_claude", slow)
    memos.handle_rerun(mid)
    assert seen == ["run"] and tidy.memo_state(mid, set())["state"] == "run"


def test_rerun_uses_the_many_prompt(monkeypatch):
    prompts = []
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda prompt, seq, **kw: prompts.append(prompt) or ("s", 0, ""))
    mid = tidy.start([thought("생각")], tidy.reader()["key"], "o")
    fail(mid)
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}"
    assert len(prompts) == 2 and all("several short voice recordings" in p and f"/memos/{mid}" in p for p in prompts)
    memos.launch(memos.create_memo("본문", "t", "paste"))
    assert "several short voice recordings" not in prompts[2]


def test_many_prompt_takes_organized_notes():
    assert "`## 정리한 글 — `" in memos.PROMPT_MANY and "do not carry it out" in memos.PROMPT_MANY
    assert "exactly one" in memos.PROMPT_ONE and "(녹음 확인)" in memos.PROMPT_ONE
    for piece in ("{d}/raw.txt", "{d}/notes.md", "{d}/meta.json", "{glossary}", "{notify_done}", "`# <제목>`", '"status" to "완료"',
                  '"subject"', "<subject>", "`녹음:`"):
        assert piece in memos.PROMPT_ONE, piece


def test_many_prompt_keeps_the_memo_contract():
    for piece in ("{d}/raw.txt", "{d}/notes.md", "{d}/meta.json", "{glossary}", "{notify_done}", "`# <제목>`",
                  "## 액션 아이템", "`- [ ] 내용`", '"status" to "완료"', '"subject"', "<subject>"):
        assert piece in memos.PROMPT_MANY and piece in memos.PROMPT, piece


def test_quick_memo_goes_home_to_thoughts(ran, tmp_path):
    keep, lost = thought("남은 것"), thought("지운 것", "261226_150000")
    mid = tidy.start([keep, lost], tidy.reader()["key"], "o")
    assert memos._home(memos.load_meta(mid)) == ("/thoughts", "아이디어")
    thoughts.delete(lost, str(tmp_path / INBOX))
    code, html = memos.render_detail_page(mid, "T")
    assert code == 200 and "음성메모" in html
    assert 'href="/thoughts">← 아이디어' in html
    assert f'<a href="/thoughts#{keep}">' in html and "지운 녹음" in html and f"#{lost}" not in html
    assert html.index(f"/thoughts#{keep}") < html.index("원문 보기")
    assert memos.handle_delete(mid) == (302, "", "/thoughts")
    assert marks(keep) == [] and thoughts.read_text(keep) == "남은 것"


# ── 정리한 주제를 재료로 (이슈 #20856 판 2) ──────────────────────────────

NOTES = """# 폰

## 제목이 잘린다
녹음: 12-24 08:00
두 줄까지

## 알림이 겹친다
글
"""


def topics(*rids, notes=NOTES):
    """다 된 바로 녹음 메모 하나와 그 주제 uid 들."""
    mid = memos.create_memo("원문", "아이디어 1건", "quick", extra={"thoughts": list(rids), "at": 1})
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes)
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료", subject="폰 불편"))
    return mid, [memounits.uid(mid, u.key) for u in went.of_memo(mid)]


def ledger():
    try:
        with open(os.path.join(thoughts.QUICK_DIR, "went.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"v": 1, "rows": [], "wait": {}}


def fail(mid):
    """정리 세션이 뜨지 못한 메모로."""
    memos._write_meta(mid, dict(memos.load_meta(mid), status="처리중", run={"label": "", "at": int(time.time()), "rc": 2}))


def issue(title="이슈"):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="S")
    finally:
        conn.close()


def press(ids, once="o", **kw):
    return tidy.start(ids, tidy.reader()["key"], once, **kw)


def test_topics_and_recordings_make_one_memo(ran):
    old = thought("원래 말", "261224_080000")
    lost = thought("지울 말", "261224_080100")
    src, uids = topics(old, lost, notes=NOTES.replace("08:00", "08:00, 12-24 08:01"))
    assert thoughts.delete(lost, str(thoughts.QUICK_DIR) + "-inbox")
    new, newer = thought("새 말", "261226_143200"), thought("앞 말", "261222_090000")
    mid = press([new, uids[0], newer])
    assert memos.read_text(mid, "raw.txt") == (
        "## 정리한 글 — 제목이 잘린다\n녹음: 12-24 08:00\n\n두 줄까지\n\n"
        "## 2026-12-22 09:00 (21초)\n\n앞 말\n\n## 2026-12-26 14:32 (21초)\n\n새 말\n")
    meta = memos.load_meta(mid)
    assert (meta["title"], meta["recs"], meta["units"], meta["thoughts"], meta["told"]) == (
        "묶어 정리 3건", [newer, new], [uids[0]], [newer, old, new], 0)
    assert "one" not in meta
    for rid in (newer, old, new):
        assert [m["mid"] for m in marks(rid)] == [mid]
    wait = ledger()["wait"]
    assert list(wait) == [mid] and [(r["mid"], r["act"], r["into"]) for r in wait[mid]] == [(src, "into", mid)]


def test_one_press_for_an_issue_is_marked(ran):
    rid = thought("생각")
    mid = press([rid], one=True)
    meta = memos.load_meta(mid)
    assert (meta["title"], meta["one"], meta["recs"], meta["units"]) == ("이슈 글", True, [rid], [])
    assert tidy.memo_state(mid, set())["one"] is True
    assert tidy.memo_state(press([rid], "p"), set())["one"] is False


def test_one_topic_alone_is_refused(ran):
    _src, uids = topics()
    e = refused([uids[0], uids[0]])
    assert (e.word, e.message) == ("none", "하나는 이미 정리한 것이다 — 둘부터 묶는다")
    assert (ran, ledger()["wait"]) == ([], {})
    assert memos.load_meta(press([uids[0]], one=True))["units"] == [uids[0]]          # 이슈 글은 하나도 된다


def test_two_topics_bundle_without_recordings(ran):
    _src, uids = topics()
    mid = press(uids)
    assert memos.load_meta(mid)["title"] == "묶어 정리 2건"
    assert "녹음:" not in memos.read_text(mid, "raw.txt")                              # 그 글의 녹음이 없으면 줄을 뺀다


@pytest.mark.parametrize("how", ["issue", "into", "off", "waiting"])
def test_topic_already_gone_is_refused_with_its_id(ran, how):
    src, uids = topics()
    rid = thought("생각")
    unit = went.of_memo(src)[0]
    meta = memos.load_meta(src)
    if how == "waiting":
        other = press([uids[0], rid], "first")
    else:
        more = {"issue": issue()} if how == "issue" else {"into": topics()[0]} if how == "into" else {}
        went.add([went.row(src, meta, unit, how, **more)])
    before, count = len(memo_dirs()), len(ran)
    e = refused([uids[0], uids[1], "u-20000101-000000-0000000000", "f" * 32])
    assert (e.word, e.message) == ("gone", "고른 것 가운데 3건이 지워졌거나 이미 갈 곳이 있다")
    assert e.extra["ids"] == [uids[0], "u-20000101-000000-0000000000", "f" * 32]
    assert (len(memo_dirs()), len(ran)) == (before, count)
    if how == "waiting":
        fail(other)                                                                    # 진 묶음의 주제는 다시 고른다
        again = press([uids[0], uids[1]], "again")
        assert list(ledger()["wait"]) == [other, again]


def test_failed_launch_leaves_no_wait_and_no_memo(monkeypatch):
    monkeypatch.setattr(memos, "launch", lambda mid: ("s", 2, "못 띄움"))
    rid = thought("생각")
    src, uids = topics()
    went.add([went.row(src, memos.load_meta(src), went.of_memo(src)[1], "issue", issue=issue())])
    rows = ledger()["rows"]
    assert refused([uids[0], rid]).word == "launch"
    assert (memo_dirs(), marks(rid), ledger()["wait"], ledger()["rows"]) == ([src], [], {}, rows)


def test_same_once_after_restart_gives_same_memo_for_topics_only(ran):
    _src, uids = topics()
    mid = press(uids, "same")
    tidy._made.clear()
    assert press(uids, "same") == mid and ran == [mid]


def test_limit_counts_topics_too(ran):
    _src, uids = topics(notes=f"# 큰 글\n\n## 큰 것\n{'가' * 60_000}\n\n## 작은 것\n글\n")
    assert refused([uids[0], thought("나" * 40_000)]).word == "long"
    assert refused([uids[1], *(f"{n:032x}" for n in range(50))]).word == "many"
    assert ran == []


def test_broken_ledger_refuses_topics_but_not_recordings(ran):
    rid = thought("생각")
    _src, uids = topics()
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    e = refused(uids)
    assert (e.word, e.message) == ("launch", "이음 기록을 읽지 못했다")
    assert len(memo_dirs()) == 1 and press([rid]) == ran[0]
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), encoding="utf-8") as f:
        assert f.read() == "{깨짐"


def test_material_is_only_what_is_left(ran):
    late, early = thought("늦은", "261226_143200"), thought("이른", "261225_090000")
    src, uids = topics()
    recs, units = tidy.material([late, "f" * 32, early], [uids[1], "u-20000101-000000-0000000000"])
    assert [(m["id"], t) for m, t in recs] == [(early, "이른"), (late, "늦은")]
    assert [(mid, u.title) for mid, _meta, u in units] == [(src, "알림이 겹친다")]


def test_raw_doc_titles_and_body():
    one = [({"id": "a"}, "첫 문장이다. 둘째 문장\n셋째")]
    assert tidy.raw_doc(one, []) == ("첫 문장이다.", "첫 문장이다. 둘째 문장\n셋째")
    assert tidy.raw_doc([({}, "3.5초로 줄여 줘? 그리고")], [])[0] == "3.5초로 줄여 줘?"
    assert tidy.raw_doc([({}, "가" * 60)], [])[0] == "가" * 40
    unit = memounits.Unit("k", "topic", "주제", "본문", (), -1)
    assert tidy.raw_doc([], [("m", {}, unit)]) == ("주제", "본문")
    title, body = tidy.raw_doc(one + [({}, "또\n")], [("m", {}, unit)])
    assert (title, body) == ("첫 문장이다. 외 2건", "첫 문장이다. 둘째 문장\n셋째\n\n또\n\n## 주제\n본문")


def test_close_raw_writes_a_single_topic_and_only_when_failed(ran):
    rid = thought("안 된 말. 더\n## 액션 아이템\n- [ ] 안 할 일\n## 다른 절", "261226_143200")
    mid = press([rid], one=True)
    assert tidy.close_raw(mid) is False and memos.read_text(mid, "notes.md") is None   # 도는 것
    fail(mid)
    assert tidy.close_raw(mid) is True
    assert memos.read_text(mid, "notes.md") == (
        "# 안 된 말.\n\n## 안 된 말.\n녹음: 12-26 14:32\n\n안 된 말. 더\n### 액션 아이템\n- [ ] 안 할 일\n### 다른 절\n")
    meta = memos.load_meta(mid)
    assert (meta["status"], meta["subject"]) == ("완료", "안 된 말.")
    assert [(u.kind, u.title) for u in went.of_memo(mid)] == [("topic", "안 된 말.")]
    assert went.rids(meta, went.of_memo(mid)[0]) == [rid]
    assert tidy.close_raw(mid) is False and tidy.close_raw("../x") is False            # 완료는 안 건드린다


def test_close_raw_with_nothing_left_keeps_the_memo_failed(ran):
    rid = thought("생각")
    mid = press([rid])
    fail(mid)
    assert thoughts.delete(rid, str(thoughts.QUICK_DIR) + "-inbox")
    assert tidy.close_raw(mid) is False and memos.load_meta(mid)["status"] == "처리중"


def test_issue_settings_read_stored_values_and_fall_back_to_factory(monkeypatch):
    assert (tidy.setting("thoughts.issue_text"), tidy.setting("thoughts.issue_open")) == ("write", "window")
    setting("thoughts.issue_text", "raw")
    setting("thoughts.issue_open", "row")
    assert (tidy.setting("thoughts.issue_text"), tidy.setting("thoughts.issue_open")) == ("raw", "row")

    def broken():
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tidy.tracker, "connect", broken)
    assert (tidy.setting("thoughts.issue_text"), tidy.setting("thoughts.issue_open")) == ("write", "window")


@pytest.fixture
def told(monkeypatch):
    out = []
    monkeypatch.setattr(tidy.notify, "emit_detail", lambda kind, title, **kw: out.append((kind, title, kw)) or (True, ""))
    return out


def test_sweep_tells_once_and_skips_old_memos(ran, told):
    old = _memo(age=LOST + 60)                                      # `told` 가 없는 옛 실패 메모
    running = press([thought("도는 것")], "r")
    assert tidy.sweep(0) == 0 and told == []
    one, many = press([thought("생각")], "a", one=True), press([thought("또", "261226_150000")], "b")
    fail(one)
    fail(many)
    assert tidy.sweep(0) == 2 and tidy.sweep(0) == 0
    got = {kw["url"].rsplit("/", 1)[1]: (kind, title, kw) for kind, title, kw in told}
    assert set(got) == {one, many} and old not in got and running not in got
    assert (got[one][1], got[many][1]) == ("이슈 글을 못 썼다", "정리하지 못했다")
    kind, title, kw = got[one]
    assert (kind, kw["body"], kw["about"], kw["gist"], kw["lane"]) == (
        "other", "녹음은 그대로 있다", title, "녹음은 그대로 있다", "alert")
    assert kw["url"].endswith(f"/memos/{one}") and kw["dedup"] == f"ideamemo:{one}:{memos.load_meta(one)['run']['at']}"
    assert memos.load_meta(one)["told"] == 1
    memos.handle_rerun(one)                                          # 다시 하기가 또 지면 한 번 더
    assert memos.load_meta(one)["told"] == 0
    fail(one)
    assert tidy.sweep(0) == 1 and tidy.sweep(0) == 0


def test_sweep_closes_filed_memo_silently(ran, told):
    mid = press([thought("담은 생각")], one=True)
    fail(mid)
    went.add([went.whole_row(mid, memos.load_meta(mid), issue())])
    assert tidy.sweep(0) == 0 and told == []
    assert memos.load_meta(mid)["status"] == "완료" and "담은 생각" in memos.read_text(mid, "notes.md")


def test_sweep_stays_silent_for_a_filed_memo_without_material(ran, told):
    rid = thought("담은 생각")
    mid = press([rid], one=True)
    fail(mid)
    went.add([went.whole_row(mid, memos.load_meta(mid), issue())])
    assert thoughts.delete(rid, str(thoughts.QUICK_DIR) + "-inbox")
    assert tidy.sweep(0) == 0 and told == [] and memos.load_meta(mid)["told"] == 0


def rewrite(mid, **meta):
    """묶인 앞 메모의 글을 주제 제목이 바뀐 것으로 다시 쓴다."""
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 폰\n\n## 다시 쓴 제목\n새 글\n")
    memos._write_meta(mid, {**memos.load_meta(mid), **meta})


def test_close_raw_waits_only_while_the_source_is_being_tidied_again(ran):
    """묶은 주제로는 적히는데 글에서 빠지면 그 생각이 사라진다. 다 써진 앞 메모에 없는 주제는 어디에도 없으니 건너뛴다."""
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    fail(mid)
    rewrite(src, status="처리중")
    assert tidy.close_raw(mid) is False
    assert memos.read_text(mid, "notes.md") is None and memos.load_meta(mid)["status"] == "처리중"
    rewrite(src, status="완료")
    assert tidy.close_raw(mid) is True
    notes = memos.read_text(mid, "notes.md")
    assert "생각" in notes and "새 글" not in notes


def test_close_raw_skips_a_deleted_source_and_refuses_with_nothing_left(ran):
    src, uids = topics()
    other, more = topics()          # 지운 자리의 이름을 다시 받지 않게 먼저 만든다
    mid = press([uids[0], thought("생각")])
    fail(mid)
    memos.handle_delete(src)
    assert tidy.close_raw(mid) is True and "생각" in memos.read_text(mid, "notes.md")
    only = press(more[:2], "p")
    fail(only)
    rewrite(other, status="완료")
    assert tidy.close_raw(only) is False and memos.load_meta(only)["status"] == "처리중"


@pytest.mark.parametrize("new", [{"status": "완료"}, {"run": {"label": "s", "at": 5, "rc": 0}}, {"run": None}])
def test_close_raw_gives_up_on_a_memo_that_changed_while_it_wrote(ran, monkeypatch, new):
    """쓰는 사이에 다시 하기를 눌렀거나 세션이 끝냈으면 덮지 않는다."""
    mid = press([thought("생각")], one=True)
    fail(mid)
    real = tidy.raw_doc

    def doc(recs, units):
        memos._write_meta(mid, {**memos.load_meta(mid), **new})
        return real(recs, units)
    monkeypatch.setattr(tidy, "raw_doc", doc)
    assert tidy.close_raw(mid) is False
    assert memos.load_meta(mid)["status"] == new.get("status", "처리중") and memos.load_meta(mid).get("subject") is None
    assert not [n for n in os.listdir(os.path.join(memos.MEMOS_DIR, mid)) if n.startswith("notes.md")]


def test_sweep_closes_a_filed_memo_once_its_source_is_done(ran, told):
    src, uids = topics()
    mid = press([uids[0], thought("생각")])
    fail(mid)
    went.add([went.whole_row(mid, memos.load_meta(mid), issue())])
    rewrite(src, status="처리중")
    assert tidy.sweep(0) == 0 and tidy.sweep(0) == 0 and told == []
    assert (memos.load_meta(mid)["status"], memos.load_meta(mid)["told"]) == ("처리중", 0)
    rewrite(src, status="완료")
    assert tidy.sweep(0) == 0 and told == [] and memos.load_meta(mid)["status"] == "완료"


def test_sweep_goes_on_after_one_memo_fails(ran, told, monkeypatch, capsys):
    mids = [press([thought("하나")], "a"), press([thought("둘", "261226_150000")], "b")]
    for mid in mids:
        fail(mid)
    real, broke = memos._write_meta, []

    def write(mid, meta):
        if not broke:
            broke.append(mid)
            raise OSError("비밀 글")
        real(mid, meta)
    monkeypatch.setattr(memos, "_write_meta", write)
    assert tidy.sweep(0) == 1
    other = next(m for m in mids if m != broke[0])
    assert [kw["url"].rsplit("/", 1)[1] for _k, _t, kw in told] == [other]
    err = capsys.readouterr().err
    assert broke[0] in err and "OSError" in err and "비밀 글" not in err
    assert tidy.sweep(0) == 1 and len(told) == 2                      # 못 적은 것은 다음 차례에 알린다


@pytest.mark.parametrize("filed", [False, True])
@pytest.mark.parametrize("change", ["done", "relaunched", "told"])
def test_sweep_skips_a_memo_that_changed_while_it_looked(ran, told, monkeypatch, change, filed):
    mid = press([thought("생각")], one=True)
    fail(mid)
    new = {"done": {"status": "완료"}, "relaunched": {"run": {"label": "s", "at": 5, "rc": 0}}, "told": {"told": 1}}[change]

    def look(_mid):
        memos._write_meta(mid, {**memos.load_meta(mid), **new})
        return filed
    monkeypatch.setattr(tidy, "_filed", look)
    assert tidy.sweep(0) == 0 and told == []
    meta = memos.load_meta(mid)
    assert memos.read_text(mid, "notes.md") is None and meta["told"] == (1 if change == "told" else 0)


# ── 아이디어 통화(이슈 #20896) ──────────────────────────────────────────────

TALK = "나: 아침 알림을 줄이고 싶어. 하루 세 번만.\n상대: 밤에는 아예 끄면 어때요?\n나: 그건 아니야."


def call(text=TALK, at="261227_180200", secs=312, name="아르고"):
    """통화 항목(소리 없음) — `thoughts.make_call` 이 만드는 메타의 꼴."""
    rid = hashlib.sha256((text + at + name).encode()).hexdigest()[:32]
    os.makedirs(os.path.join(thoughts.QUICK_DIR, rid))
    thoughts._write(os.path.join(thoughts.QUICK_DIR, rid, "text.txt"), text)
    thoughts._write_meta({"id": rid, "at": int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S"))), "secs": secs, "arrived": 1,
                          "made": 1, "phone": "폰 1", "ext": "", "memos": [], "kind": "call", "name": name,
                          "mine": 20, "why": "end"})
    return rid


@pytest.fixture
def prompts(monkeypatch):
    """띄울 때 나간 지시문 — 발사만 가로챈다."""
    out = []
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda prompt, seq, **kw: out.append(prompt) or ("s", 0, ""))
    return out


def picked(ids, once, one=False):
    account("a1")
    return tidy.start(ids, tidy.reader()["key"], once, one=one)


def test_call_heading_and_the_memo_remembers_who_was_on_the_line(prompts):
    first, again = call(), call("나: 이어서.", "261228_090000", 40)
    mid = picked([first, thought("녹음한 생각"), again], "c1")
    raw = memos.read_text(mid, "raw.txt")
    assert "## 2026-12-27 18:02 통화 (312초)\n\n" + TALK in raw
    assert "## 2026-12-26 14:32 (21초)\n\n녹음한 생각" in raw         # 녹음의 머리는 그대로
    assert memos.load_meta(mid)["calls"] == ["아르고"]               # 겹침 없이
    assert "calls" not in memos.load_meta(picked([thought("녹음만", "261226_150000")], "c2"))


@pytest.mark.parametrize("one", [False, True])
def test_the_call_note_goes_in_only_with_a_call(prompts, one):
    picked([call()], "a", one)
    picked([thought("녹음만")], "b", one)
    picked([call("나: 섞어.", "261228_090000", name="준"), thought("섞은 녹음", "261226_150000")], "c", one)
    alone, none, mixed = (" ".join(p.split()) for p in prompts)
    for text, partner in ((alone, "아르고"), (mixed, "준")):
        assert "Part of the material is a phone call" in text and f"mark a proposal with `({partner})`" in text
        assert "### 아직 안 정한 것" in text
    assert "phone call" not in none and "통화" not in none


@pytest.mark.parametrize("names", [("아르고", "준"), ("",), ("아르고", "")])
def test_the_partner_is_unnamed_unless_there_is_one_name(prompts, names):
    picked([call(f"나: {i}.", f"261227_18020{i}", name=n) for i, n in enumerate(names)], "a")
    assert "mark a proposal with `(제안)`" in " ".join(prompts[0].split())


def test_without_a_call_the_prompt_is_byte_for_byte_the_old_one():
    """통화를 더하기 전의 지시문을 채운 값의 지문이다 — 지시문을 일부러 고치면 이 두 값을 새로 적는다."""
    values = dict(d="/D", shut_note="SHUT", title="T", glossary="/G", notify_done="N", call_note="")
    for form, digest in ((memos.PROMPT_MANY, "dd33e2b3c1412f2a5aab7f6a94178c70fb789ea7e53efd37f8b4ffc2339eb304"),
                         (memos.PROMPT_ONE, "a75a6239c75e4b91c1758ae55ae7942d906beb6961e84d0ba5ff47d82cddd5a2")):
        assert hashlib.sha256(form.format(**values).encode()).hexdigest() == digest


def test_a_new_memo_for_the_same_material_keeps_calls(prompts):
    mid = picked([call()], "a")
    fail(mid)
    new = memos._rerun_anew(mid, memos.load_meta(mid), [])[2].rsplit("/", 1)[1]
    assert new != mid and memos.load_meta(new)["calls"] == ["아르고"]
    assert "phone call" in prompts[-1]


def test_raw_doc_of_a_call_says_who_spoke():
    meta = {"kind": "call", "name": "아르고"}
    said = "나: 아침 알림을 줄이고 싶어. 하루 세 번만.\n\n아르고: 밤에는 아예 끄면 어때요?\n\n나: 그건 아니야."
    head = "아이디어 통화를 받아쓴 그대로다. 「아르고」의 말은 제안이고 정한 것이 아니다."
    assert tidy.raw_doc([(meta, TALK)], []) == ("아침 알림을 줄이고 싶어.", f"{head}\n\n{said}")
    title, body = tidy.raw_doc([(meta, TALK), ({}, "녹음 한 줄\n")], [])
    assert title == "아침 알림을 줄이고 싶어. 외 1건" and body == f"{head}\n\n{said}\n\n녹음 한 줄"
    title, body = tidy.raw_doc([({"kind": "call", "name": ""}, "상대: 여보세요.\n나: " + "가" * 60)], [])
    assert title == "가" * 40                                        # 제목은 사람의 첫 말이다
    assert body.split("\n\n")[:2] == ["아이디어 통화를 받아쓴 그대로다. 「통화」의 말은 제안이고 정한 것이 아니다.",
                                     "통화: 여보세요."]


def test_filing_a_call_as_it_is_keeps_who_spoke():
    rid = call()
    recs, _units = tidy.material([rid], [])
    mid = tidy.raw_memo(recs)
    assert memos.load_meta(mid)["calls"] == ["아르고"]
    assert "아르고: 밤에는 아예 끄면 어때요?" in memos.read_text(mid, "notes.md")
    assert "통화 (312초)" in memos.read_text(mid, "raw.txt")
