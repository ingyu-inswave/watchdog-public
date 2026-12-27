"""고른 생각의 정리(`tidy`, 이슈 #20744). 자리는 `isolate.py` 가 tmp 로 돌리고, 진짜 세션은 띄우지 않는다."""
import hashlib
import os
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
import thoughts
import tidy
import tracker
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
    assert (meta["title"], meta["source"], meta["source_key"], meta["thoughts"]) == ("녹음한 생각 2건", "quick", "", [early, late])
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
    def pick(conn=None):
        raise tidy.driver.Refused("없다")
    monkeypatch.setattr(tidy.driver, "pick", pick)
    assert tidy.reader()["kind"] == "none"


# ── 메모의 지금 ─────────────────────────────────────────────────────────────


def test_memo_state(ran):
    account("a1")
    mid = tidy.start([thought("생각")], tidy.reader()["key"], "o")
    got = tidy.memo_state(mid, set())
    assert (got["mid"], got["state"], got["title"], got["who"]) == (mid, "run", "녹음한 생각 1건", "a1")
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
    mid = memos.create_memo("글", "녹음한 생각 1건", "quick", extra={"thoughts": [], "at": 1, **over})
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
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}"
    assert len(prompts) == 2 and all("several short voice recordings" in p and f"/memos/{mid}" in p for p in prompts)
    memos.launch(memos.create_memo("본문", "t", "paste"))
    assert "several short voice recordings" not in prompts[2]


def test_many_prompt_keeps_the_memo_contract():
    for piece in ("{d}/raw.txt", "{d}/notes.md", "{d}/meta.json", "{glossary}", "{notify_done}", "`# <제목>`",
                  "## 액션 아이템", "`- [ ] 내용`", '"status" to "완료"', '"subject"', "<subject>"):
        assert piece in memos.PROMPT_MANY and piece in memos.PROMPT, piece


def test_quick_memo_goes_home_to_thoughts(ran, tmp_path):
    keep, lost = thought("남은 것"), thought("지운 것", "261226_150000")
    mid = tidy.start([keep, lost], tidy.reader()["key"], "o")
    assert memos._home(memos.load_meta(mid)) == ("/thoughts", "녹음한 생각")
    thoughts.delete(lost, str(tmp_path / INBOX))
    code, html = memos.render_detail_page(mid, "T")
    assert code == 200 and "바로 녹음" in html
    assert 'href="/thoughts">← 녹음한 생각' in html
    assert f'<a href="/thoughts#{keep}">' in html and "지운 녹음" in html and f"#{lost}" not in html
    assert html.index(f"/thoughts#{keep}") < html.index("원문 보기")
    assert memos.handle_delete(mid) == (302, "", "/thoughts")
    assert marks(keep) == [] and thoughts.read_text(keep) == "남은 것"
