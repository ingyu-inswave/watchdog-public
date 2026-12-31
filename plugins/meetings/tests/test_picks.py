"""회의록에서 고른 할 일의 기록(`picks.py`) — 짝짓기, 갈래, 고르기, 판 JSON(이슈 #20788)."""
import contextlib
import json
import os
import sqlite3
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import config
import join
import meetings
import picks
import tracker

SUBJECT = "가온물산 단말 교체 일정 통화"
# 시안(`specs/2026-12-29-meeting-picks-20788-mockups/src/data.js`)의 지어낸 여섯 건
SIX = [
    "- [ ] (한도윤) 입고 화면이 늦게 뜨는 까닭을 알려 준다 [⏱ 02:41]",
    "- [ ] (한도윤 프로·문태오 PO) 반품 화면 검수 기준 초안을 보낸다 [⏱ 06:18]",
    "- [ ] 창고 와이파이 음영 구역을 다시 잰다 [⏱ 09:05]",
    "- [ ] (익명 화자 1) 예비 단말 수령 날짜를 정한다 [⏱ 11:32]",
    "- [ ] (배 과장) 작업자 명단과 교대표를 보내 준다 [⏱ 12:10]",
    "- [ ] (서지안 프로) 교육 자료의 그림을 새 판으로 바꾼다 [⏱ 14:47]",
]
RAW = "02:30\n시험 단말 두 대 다 입고 화면이 늦게 떠요.\n\n06:00\n반품 쪽은 이번 주 안에 드릴게요.\n"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "ME_NAME", "한도윤")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _notes(mid, lines):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 회의\n\n## 액션 아이템\n\n" + "\n".join(lines) + "\n")


def _mk(lines=SIX, raw=RAW, status="완료"):
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    mid = meetings.create_meeting(raw, "통화", "paste")
    meta = meetings.load_meta(mid)
    meta.update(status=status, subject=SUBJECT)
    meetings._write_meta(mid, meta)
    _notes(mid, lines)
    return mid


def _path(mid):
    return os.path.join(meetings.MEETINGS_DIR, mid, "picks.json")


def _issues(conn):
    return sorted(tracker.list_issues(conn), key=lambda r: r["id"])


def _pick(mid, conn, idx, act, group="", rev=None):
    it = picks.board(mid, conn)["items"][idx]
    ch = {"key": it["k"], "act": act, "rev": it["rev"] if rev is None else rev, "group": group}
    return picks.apply(mid, conn, [ch])


def _item(mid, conn, idx):
    return picks.board(mid, conn)["items"][idx]


# ── 파서와 갈래 ─────────────────────────────────────────────────────────

def test_parser_keeps_question_mark_owner():
    md = "## 액션 아이템\n- [ ] (문태오 PO(?)) 확인한다 [⏱ 02:41]\n- [ ] (한도윤(?)) 보낸다\n- [ ] 이름 (임시) 바꾼다\n"
    a, b, c = meetings.parse_action_items(md)
    assert (a["owner"], a["text"], a["src"]) == ("문태오 PO(?)", "확인한다", 161)
    assert (b["owner"], b["text"]) == ("한도윤(?)", "보낸다")
    assert (c["owner"], c["text"]) == ("", "이름 (임시) 바꾼다")


@pytest.mark.parametrize("owner,g", [("한도윤", "me"), ("한도윤 프로·문태오 PO", "me"), ("한도윤(?)", "me"), ("", "un"), ("미정", "un"),
    ("담당 미언급", "un"), ("익명 화자 2", "un"), ("문태오(?)", "un"), ("배 과장", "ot"), ("가온물산", "ot"),
    ("김미정 과장", "ot"), ("김미정(?)", "un"), ("담당자 미정", "un"), ("담당미정", "un"), ("추후 미정", "un")])
def test_whose(owner, g):
    assert picks.whose(owner, ["한도윤"]) == g


def test_one_letter_name_needs_the_whole_word():
    assert picks.whose("윤", ["윤"]) == "me"
    assert picks.whose("윤 프로·배 과장", ["윤"]) == "me"
    assert picks.whose("한도윤", ["윤"]) == "ot"


def test_strip_title():
    assert [picks.strip_title(x) for x in ("한도윤 프로", "문태오 PO", "배 과장", "한도윤")] == ["한도윤", "문태오", "배 과장", "한도윤"]


def test_names_from_setting_then_site(conn, monkeypatch):
    assert picks.names(conn) == ["한도윤"]
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('meetings.me','문태오 PO, Moon','x')")
    assert picks.names(conn) == ["문태오", "Moon"]
    conn.execute("DELETE FROM setting WHERE key='meetings.me'")
    monkeypatch.setattr(config, "ME_NAME", "")
    assert picks.names(conn) == []


# ── 고르기 ─────────────────────────────────────────────────────────────

def test_issue_and_todo_make_one_issue(conn):
    mid = _mk()
    out = _pick(mid, conn, 0, "issue")
    assert out["raced"] == []
    (r,) = _issues(conn)
    assert (r["size"], r["tags"], r["owner"], r["source"], r["src_kind"]) == ("S", "회의", "", f"meeting:{mid}#0", "ingest")
    assert out["board"]["items"][0]["issue"] == r["id"]
    for act, owner in (("todo", "me"), ("issue", "")):
        assert _pick(mid, conn, 0, act)["raced"] == []
        (r,) = _issues(conn)
        assert r["owner"] == owner
    conn.execute("UPDATE issue SET owner='claude' WHERE id=?", (r["id"],))
    conn.commit()
    _pick(mid, conn, 0, "drop")
    _pick(mid, conn, 0, "issue")
    (r,) = _issues(conn)
    assert r["owner"] == "claude"


def test_todo_first_is_mine(conn):
    mid = _mk()
    _pick(mid, conn, 0, "todo")
    (r,) = _issues(conn)
    assert r["owner"] == "me"


def test_same_change_twice_makes_one_issue(conn):
    mid = _mk()
    ch = [{"key": _item(mid, conn, 0)["k"], "act": "issue", "rev": 0, "group": ""}]
    picks.apply(mid, conn, ch)
    assert picks.apply(mid, conn, ch)["raced"] == []
    assert len(_issues(conn)) == 1


def test_two_threads_make_one_issue():
    mid = _mk()
    c = tracker.connect()
    ch = [{"key": _item(mid, c, 0)["k"], "act": "issue", "rev": 0, "group": ""}]
    c.close()
    gate, errs = threading.Barrier(2), []

    def run():
        own = tracker.connect()
        try:
            gate.wait()
            picks.apply(mid, own, ch)
        except Exception as e:      # 스레드 안의 실패는 시험이 못 본다 — 모아서 단언한다
            errs.append(e)
        finally:
            own.close()

    ts = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    c = tracker.connect()
    assert errs == [] and len(_issues(c)) == 1
    c.close()


def test_stale_rev_is_refused(conn):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    out = _pick(mid, conn, 0, "drop", rev=0)
    assert out["raced"] == [out["board"]["items"][0]["k"]]
    assert out["board"]["items"][0]["act"] == "issue"


def test_drop_keeps_issue(conn):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    no = _item(mid, conn, 0)["issue"]
    _pick(mid, conn, 0, "drop")
    it = _item(mid, conn, 0)
    assert (it["act"], it["issue"], it["keep"]) == ("drop", no, True)
    assert tracker.get(conn, no)["state"] == "open"
    _pick(mid, conn, 0, "issue")
    it = _item(mid, conn, 0)
    assert (it["issue"], it["keep"]) == (no, False)
    assert len(_issues(conn)) == 1


def test_unknown_key_is_raced_and_field_is_not_an_act(conn):
    mid = _mk()
    assert picks.apply(mid, conn, [{"key": "nope", "act": "issue", "rev": 0}])["raced"] == ["nope"]
    with pytest.raises(ValueError):
        _pick(mid, conn, 0, "field")


def test_group_makes_one_issue(conn):
    mid = _mk()
    items = picks.board(mid, conn)["items"]
    picks.apply(mid, conn, [{"key": items[i]["k"], "act": "issue", "rev": 0, "group": "g1"} for i in (3, 0, 2)])
    (r,) = _issues(conn)
    assert (r["size"], r["source"], r["title"]) == ("M", f"meeting:{mid}#0,2,3", f"{SUBJECT} — 액션 3건")
    assert "(한도윤) 입고 화면" in r["body"]
    _pick(mid, conn, 2, "todo")
    assert [_item(mid, conn, i)["act"] for i in (0, 2, 3)] == ["todo"] * 3
    (r,) = _issues(conn)
    assert r["owner"] == "me"


# ── 재정리 ─────────────────────────────────────────────────────────────

def test_retidy_pairs_by_text_then_lone_time(conn):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    _pick(mid, conn, 4, "drop")
    no = _item(mid, conn, 0)["issue"]
    k = _item(mid, conn, 4)["k"]
    _notes(mid, [SIX[4].replace("작업자 명단과 교대표를 보내 준다", "명단과  교대표 전달"), SIX[1], SIX[0]])
    items = picks.board(mid, conn)["items"]
    assert (items[2]["act"], items[2]["issue"]) == ("issue", no)          # 글이 같으면 차례가 바뀌어도
    assert (items[0]["act"], items[0]["k"]) == ("drop", k)                # 시각이 같고 양쪽에 하나씩
    assert picks.board(mid, conn)["old"] == []


def test_retidy_does_not_guess(conn):
    two = ["- [ ] 첫째 일 [⏱ 12:34]", "- [ ] 둘째 일 [⏱ 12:34]"]
    mid = _mk(two)
    _pick(mid, conn, 0, "drop")
    _notes(mid, ["- [ ] 새로 적은 일 [⏱ 12:34]"])
    b = picks.board(mid, conn)
    assert b["items"][0]["act"] == ""
    assert [(o["text"], o["act"]) for o in b["old"]] == [("첫째 일", "drop")]


def test_lost_pair_is_not_reattached_by_time_later(conn):
    mid = _mk(["- [ ] 첫 일 [⏱ 12:34]"])
    _pick(mid, conn, 0, "drop")
    _notes(mid, ["- [ ] 다른 일 [⏱ 20:00]", "- [ ] 또 다른 일 [⏱ 30:00]"])
    _pick(mid, conn, 0, "reply")          # 쓸 때 짝 잃은 기록의 solo 가 꺼진다
    _notes(mid, ["- [ ] 전혀 다른 일 [⏱ 12:34]"])
    assert _item(mid, conn, 0)["act"] == ""


def test_rerun_freezes_legacy_issue(conn, monkeypatch):
    mid = _mk(["- [ ] 가 일", "- [ ] 나 일", "- [ ] 다 일"])
    no = tracker.create(conn, "나 일", size="S", source=f"meeting:{mid}#1")
    launched = []
    monkeypatch.setattr(meetings, "launch", lambda m: launched.append(m))
    assert meetings.handle_rerun(mid)[0] == 302 and launched == [mid]
    _notes(mid, ["- [ ] 나 일", "- [ ] 새 일", "- [ ] 가 일"])
    items = picks.board(mid, conn)["items"]
    assert [(i["act"], i["issue"]) for i in items] == [("issue", no), ("", 0), ("", 0)]


def test_rerun_stops_when_freeze_cannot_read_the_tracker(monkeypatch):
    mid = _mk()
    launched = []
    monkeypatch.setattr(meetings, "launch", lambda m: launched.append(m))
    monkeypatch.setattr(tracker, "connect", _locked_db)
    code, html, loc = meetings.handle_rerun(mid)
    assert (code, loc, launched) == (200, None, [])
    assert "database is locked" in html
    assert meetings.load_meta(mid)["status"] == "완료"


def _locked_db(*_a, **_k):
    raise sqlite3.OperationalError("database is locked")


def test_reused_index_does_not_hit_unique_source(conn):
    mid = _mk(["- [ ] 가 일", "- [ ] 나 일"])
    _pick(mid, conn, 1, "issue")
    _notes(mid, ["- [ ] 가 일", "- [ ] 전혀 다른 일"])
    assert _pick(mid, conn, 1, "issue")["raced"] == []
    assert [r["source"] for r in _issues(conn)] == [f"meeting:{mid}#1", f"meeting:{mid}#1b"]


# ── 사라지거나 번호가 바뀐 이슈 ─────────────────────────────────────────

def test_deleted_issue_can_be_picked_again(conn):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    no = _item(mid, conn, 0)["issue"]
    tracker.delete(conn, no)
    it = _item(mid, conn, 0)
    assert (it["act"], it["issue"], it["keep"]) == ("", 0, False)
    _pick(mid, conn, 0, "issue")
    assert _item(mid, conn, 0)["issue"] not in (0, no)


def test_promoted_issue_shows_new_number(conn):
    import migrate
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    old = _item(mid, conn, 0)["issue"]
    new = tracker.create(conn, "올린 이슈", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, 'x')", (old, new))
    conn.commit()
    assert (_item(mid, conn, 0)["issue"], _item(mid, conn, 0)["act"]) == (new, "issue")
    assert _pick(mid, conn, 0, "todo")["raced"] == []
    assert tracker.get(conn, new)["owner"] == "me" and tracker.get(conn, old)["owner"] == ""


def test_done_is_a_choice_and_leaves_left(conn):
    mid = _mk()
    before = picks.tally(mid, conn)
    assert _pick(mid, conn, 0, "done")["raced"] == []
    it = _item(mid, conn, 0)
    assert (it["act"], it["done"], it["issue"]) == ("done", False, 0)          # 회의록의 완료 표시와 다른 칸이다
    after = picks.tally(mid, conn)
    assert (after["left"], after["me"], after["need"], after["reply"]) == (before["left"] - 1, before["me"] - 1, before["need"], 0)
    assert _issues(conn) == []
    with picks.locked(mid):
        assert picks.new_reply(mid, conn, "t") == (0, [])
    assert picks.field_mark(mid, conn, [it["k"]], 7) == ([], [it["k"]])


# ── 고객 화면의 고르기와 되돌리기 ───────────────────────────────────────


def _key(mid, conn, idx):
    return _item(mid, conn, idx)["k"]


def test_choose_reads_the_rev_itself_and_undo_restores(conn):
    mid = _mk()
    _pick(mid, conn, 0, "drop")
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "done", conn)
    assert (got["ok"], got["why"], got["issue"], got["rev"]) == (True, "", 0, _item(mid, conn, 0)["rev"])
    assert _item(mid, conn, 0)["act"] == "done"
    assert picks.undo(mid, k, got["rev"], conn) == {"ok": True, "why": ""}
    it = _item(mid, conn, 0)
    assert it["act"] == "drop" and it["rev"] > got["rev"]                       # 열려 있던 화면이 바뀐 것을 안다
    assert picks.undo(mid, k, it["rev"], conn)["ok"] is False                    # 한 번만이다
    assert picks.undo(mid, k, got["rev"], conn)["ok"] is False


def test_choose_refuses_what_it_cannot_write(conn):
    mid = _mk(["- [x] (한도윤) 끝난 일", "- [ ] (한도윤) 남은 일"])
    for key, act in ((_key(mid, conn, 0), "done"), ("없는열쇠", "done"), (_key(mid, conn, 1), "field")):
        got = picks.choose(mid, key, act, conn)
        assert (got["ok"], got["issue"], got["rev"]) == (False, 0, 0) and got["why"]
    assert picks.choose("20000101-000000-none", "a", "done", conn)["ok"] is False
    assert picks.undo(mid, "없는열쇠", 1, conn)["ok"] is False
    assert not os.path.exists(_path(mid))


def test_undo_needs_the_rev_choose_returned(conn):
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "done", conn)
    _pick(mid, conn, 0, "drop")                              # 회의록 화면이 그새 바꿨다
    assert picks.undo(mid, k, got["rev"], conn)["ok"] is False
    assert picks.undo(mid, k, _item(mid, conn, 0)["rev"], conn)["ok"] is False      # 남이 고른 것은 되돌릴 것이 아니다
    assert _item(mid, conn, 0)["act"] == "drop"


def test_choose_twice_keeps_the_first_way_back(conn):
    mid = _mk()
    k = _key(mid, conn, 0)
    first = picks.choose(mid, k, "issue", conn)
    again = picks.choose(mid, k, "issue", conn)
    assert again == first and len(_issues(conn)) == 1
    assert picks.undo(mid, k, again["rev"], conn) == {"ok": True, "why": ""}
    assert _item(mid, conn, 0)["act"] == "" and tracker.get(conn, first["issue"])["state"] == "done"


def test_undo_closes_the_issue_choose_made(conn):
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "issue", conn)
    assert got["ok"] and tracker.get(conn, got["issue"])["state"] == "open"
    assert picks.undo(mid, k, got["rev"], conn) == {"ok": True, "why": ""}
    row = tracker.get(conn, got["issue"])
    assert (row["state"], row["end_kind"]) == ("done", "절단")
    assert [r["text"] for r in tracker.logs(conn, got["issue"])] == ["[절단] 안 함 — 회의록에서 고른 것을 되돌렸다"]
    assert conn.execute("SELECT COUNT(*) FROM issue_session").fetchone()[0] == 0 and len(_issues(conn)) == 1
    it = _item(mid, conn, 0)
    assert (it["act"], it["issue"], it["keep"]) == ("", 0, False)
    again = picks.choose(mid, k, "issue", conn)                     # 다시 고르면 새 이슈다
    assert again["ok"] and again["issue"] != got["issue"]


def _promote(conn, iid):
    import migrate
    new = tracker.create(conn, "올린 이슈", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, 'x')", (iid, new))
    conn.commit()


def _project(conn, iid):
    tracker.set_issue_projects(conn, iid, [tracker.project_create(conn, "gaon", "가온물산")])


def _milestone(conn, iid):
    """프로젝트 연결 없이 마일스톤 줄만 — 해시가 마일스톤을 따로 보는지 가른다."""
    conn.execute("INSERT INTO issue_milestone(issue_id, milestone_id) VALUES(?, 1)", (iid,))


@pytest.mark.parametrize("touch", [
    lambda c, i: tracker.add_session(c, i, "label", bg_id="bg000001"),
    lambda c, i: tracker.update(c, i, title="고친 제목"),
    lambda c, i: tracker.update(c, i, body="고친 본문"),
    lambda c, i: tracker.update(c, i, state="doing"),
    lambda c, i: tracker.update(c, i, state="done"),
    lambda c, i: tracker.update(c, i, owner="me"),
    lambda c, i: tracker.add_decision(c, i, title="어느 쪽", body=""),
    lambda c, i: tracker.add_log(c, i, "확인했다"),
    lambda c, i: tracker.add_file(c, i, "a.txt", 1),
    lambda c, i: tracker.add_dep(c, tracker.create(c, "뒤에 할 일", size="S"), i),
    lambda c, i: tracker.create(c, "후속", size="S", parent_id=i),
    _promote,
    lambda c, i: tracker.add_session_chat(c, i, "sid", "m1", "new", "이거 먼저 봐 줘", []),
    _project,
    _milestone,
    lambda c, i: tracker.set_pinned(c, i, True),
    lambda c, i: tracker.set_plan_days(c, i, 2),
    lambda c, i: tracker.update(c, i, due="2027-01-08"),
    lambda c, i: tracker.launch_sched_add(c, i, "2027-01-08T09:00"),
], ids=["세션", "제목", "본문", "상태", "닫힘", "담당", "결정", "글", "첨부", "선행", "후속", "팀에 올림",
        "사람 글", "프로젝트", "마일스톤", "고정", "걸릴 날", "마감", "예약"])
def test_undo_leaves_a_touched_issue(conn, touch, monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: "2027-01-02T09:00:00")      # 같은 초 안의 손질 — `updated` 로는 안 갈린다
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "issue", conn)
    touch(conn, got["issue"])
    conn.commit()
    live = tracker.forward_sealed(conn, got["issue"])
    before = tracker.get(conn, live)
    out = picks.undo(mid, k, got["rev"], conn)
    assert out == {"ok": True, "why": f"이슈 #{live} 은 그새 손을 대서 남겨 두었다"}
    assert tracker.get(conn, live) == before and not conn.in_transaction
    it = _item(mid, conn, 0)
    assert (it["act"], it["issue"], it["keep"]) == ("", live, True)            # 고른 것만 비우고 이슈는 그 줄에 남는다


def test_undo_of_an_owner_change_closes_nothing(conn):
    mid = _mk()
    k = _key(mid, conn, 0)
    _pick(mid, conn, 0, "issue")
    iid = _item(mid, conn, 0)["issue"]
    got = picks.choose(mid, k, "todo", conn)
    assert got["issue"] == iid and tracker.get(conn, iid)["owner"] == "me"
    assert picks.undo(mid, k, got["rev"], conn) == {"ok": True, "why": ""}
    assert (tracker.get(conn, iid)["owner"], tracker.get(conn, iid)["state"]) == ("", "open")
    assert (_item(mid, conn, 0)["act"], _item(mid, conn, 0)["issue"]) == ("issue", iid)


def test_undo_restores_the_bundle(conn):
    mid = _mk()
    items = picks.board(mid, conn)["items"]
    picks.apply(mid, conn, [{"key": it["k"], "act": "issue", "rev": 0, "group": "g"} for it in items[:2]])
    got = picks.choose(mid, items[0]["k"], "todo", conn)
    assert [i["act"] for i in picks.board(mid, conn)["items"][:2]] == ["todo", "todo"]
    assert picks.undo(mid, items[0]["k"], got["rev"], conn)["ok"]
    assert [i["act"] for i in picks.board(mid, conn)["items"][:2]] == ["issue", "issue"]
    assert tracker.get(conn, got["issue"])["owner"] == ""


def test_undo_restores_a_used_reply(conn, monkeypatch):
    mid = _mk()
    k = _key(mid, conn, 0)
    _pick(mid, conn, 0, "reply")
    with picks.locked(mid):
        picks.new_reply(mid, conn, "t")
        rec = picks.load(mid)
        rec["replies"][-1]["state"] = "done"
        picks.save(mid, rec)
    assert _item(mid, conn, 0)["used"] is True
    got = picks.choose(mid, k, "done", conn)
    assert picks.undo(mid, k, got["rev"], conn)["ok"]
    assert (_item(mid, conn, 0)["act"], _item(mid, conn, 0)["used"]) == ("reply", True)


def test_undo_after_the_draft_started_does_not_take_the_item_back(conn):
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "reply", conn)
    with picks.locked(mid):
        picks.new_reply(mid, conn, time.time())
    assert picks.undo(mid, k, got["rev"], conn)["ok"] is False      # 초안에 든 항목은 「고를 것」으로 돌아가지 않는다
    assert (_item(mid, conn, 0)["act"], _item(mid, conn, 0)["used"]) == ("reply", True)


def test_undo_retry_after_a_failed_save_tells_the_truth(conn, monkeypatch):
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "issue", conn)

    def full(*_a):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(picks, "save", full)
        assert picks.undo(mid, k, got["rev"], conn) == {"ok": False, "why": "disk full"}
    assert tracker.get(conn, got["issue"])["state"] == "done"
    assert picks.undo(mid, k, got["rev"], conn) == {"ok": True, "why": ""}
    assert (_item(mid, conn, 0)["act"], _item(mid, conn, 0)["issue"]) == ("", 0)
    assert len(tracker.logs(conn, got["issue"])) == 1


def test_undo_retry_leaves_a_reopened_issue(conn, monkeypatch):
    mid = _mk()
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "issue", conn)
    with monkeypatch.context() as m:
        m.setattr(picks, "save", lambda *_a: (_ for _ in ()).throw(OSError("disk full")))
        assert picks.undo(mid, k, got["rev"], conn)["ok"] is False
    tracker.update(conn, got["issue"], state="open")                  # 그새 사람이 다시 열었다
    out = picks.undo(mid, k, got["rev"], conn)
    assert out == {"ok": True, "why": f"이슈 #{got['issue']} 은 그새 손을 대서 남겨 두었다"}
    assert tracker.get(conn, got["issue"])["state"] == "open"


def test_undone_issue_does_not_show_up_on_a_new_item(conn):
    mid = _mk(["- [ ] 가 일", "- [ ] 나 일"])
    k = _key(mid, conn, 0)
    got = picks.choose(mid, k, "issue", conn)
    assert picks.undo(mid, k, got["rev"], conn)["ok"]
    _notes(mid, ["- [ ] 전혀 다른 일", "- [ ] 나 일"])          # 재정리 뒤 같은 번호에 다른 항목
    it = _item(mid, conn, 0)
    assert (it["act"], it["issue"], it["keep"]) == ("", 0, False)


def test_done_item_is_not_asked(conn):
    mid = _mk(["- [x] (한도윤) 끝난 일", "- [ ] (한도윤) 남은 일"])
    assert _item(mid, conn, 0)["done"] is True
    t = picks.tally(mid, conn)
    assert (t["left"], t["me"], t["need"]) == (1, 1, 2)
    out = _pick(mid, conn, 0, "issue")
    assert len(out["raced"]) == 1 and _issues(conn) == []
    assert not os.path.exists(_path(mid))


# ── 파일 ───────────────────────────────────────────────────────────────

def test_broken_file_is_not_overwritten(conn):
    mid = _mk()
    with open(_path(mid), "w") as f:
        f.write("{")
    with pytest.raises(picks.Broken):
        picks.board(mid, conn)
    with pytest.raises(picks.Broken):
        picks.apply(mid, conn, [{"key": "a", "act": "drop", "rev": 0}])
    with pytest.raises(picks.Broken):
        picks.tally(mid, conn)
    picks.opened(mid)
    assert open(_path(mid)).read() == "{"
    assert _issues(conn) == []


def test_old_form_that_waited_for_a_join_makes_no_issue(monkeypatch):
    """화면의 문을 지난 요청이 합치기가 쥔 잠금을 기다렸다."""
    a, b = _mk(), _mk()
    real = picks.locked

    @contextlib.contextmanager
    def waited(mid):
        monkeypatch.setattr(picks, "locked", real)
        join.make([a, b], launch=False)
        with real(mid):
            yield
    monkeypatch.setattr(picks, "locked", waited)
    code, html, loc = meetings.handle_to_issues(a, {"pick": ["0"]})
    assert (code, loc) == (409, None) and "합친 회의록" in html
    with contextlib.closing(tracker.connect()) as c:
        assert _issues(c) == []


def test_old_form_route_records_picks():
    mid = _mk()
    code, _h, loc = meetings.handle_to_issues(mid, {"pick": ["0"]})
    assert (code, loc) == (200, f"/meetings/{mid}")
    with open(_path(mid), encoding="utf-8") as f:
        (p,) = json.load(f)["picks"]
    assert (p["act"], p["rev"]) == ("issue", 1) and p["issue"] > 0


def test_old_form_route_leaves_a_finished_item(conn):
    mid = _mk()
    _pick(mid, conn, 0, "done")                              # 옛 화면이 열린 채 「끝났다」를 골랐다
    meetings.handle_to_issues(mid, {"pick": ["0"]})
    assert _issues(conn) == [] and _item(mid, conn, 0)["act"] == "done"


def test_launch_marks_the_meeting_and_since_follows_notes(conn, monkeypatch):
    mid = _mk(status="처리중")
    meta = meetings.load_meta(mid)
    assert picks.since(mid, picks.load(mid), meta) == ""
    monkeypatch.setattr(meetings.dispatch, "launch_place_open", lambda **_k: ("/tmp", None))
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *_a, **_k: ("s", 0, ""))
    meetings.launch(mid)
    assert os.path.exists(_path(mid))
    assert picks.since(mid, picks.load(mid), meta) == ""          # 아직 정리 중
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    os.utime(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), (0, 0))
    got = picks.since(mid, picks.load(mid), meta)
    assert got[:4] in ("1969", "1970") and got[10] == "T"
    assert picks.since(mid, {"since": "2026-12-29T15:02:11", "picks": []}, meta) == "2026-12-29T15:02:11"


def test_field_mark_takes_only_unpicked(conn):
    mid = _mk()
    _pick(mid, conn, 0, "drop")
    keys = [_item(mid, conn, i)["k"] for i in (0, 1)]
    assert picks.field_mark(mid, conn, keys + ["nope"], 20910) == ([keys[1]], [keys[0], "nope"])
    it = _item(mid, conn, 1)
    assert (it["act"], it["field"], it["rev"]) == ("field", 20910, 1)
    assert picks.field_mark(mid, conn, [keys[1]], 20910) == ([keys[1]], [])
    assert _pick(mid, conn, 1, "issue")["raced"] == []
    assert (_item(mid, conn, 1)["field"], _item(mid, conn, 1)["act"]) == (0, "issue")


# ── 판과 수 ────────────────────────────────────────────────────────────

def test_board_shape(conn):
    mid = _mk()
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({"status": "ok", "clusters": [{"cid": 0, "name": "배 과장", "turns": [[150, 200]]}]}, f)
    b = picks.board(mid, conn)
    assert (b["v"], b["mid"], b["named"], b["me"], b["since"] != "", b["reviewed"]) == (1, mid, True, "한도윤", False, False)
    assert b["people"] == ["한도윤", "문태오 PO", "배 과장", "서지안 프로"]
    a = b["items"][0]
    assert (a["g"], a["at"], a["sec"], a["anchor"], a["who"]) == ("me", "02:41", 161, 150, "배 과장")
    assert a["quote"].startswith("시험 단말")
    assert (a["act"], a["done"], a["issue"], a["keep"], a["used"], a["field"], a["rev"]) == ("", False, 0, False, False, 0, 0)
    assert len({i["k"] for i in b["items"]}) == 6 and b["old"] == [] and b["draft"] is None


def test_same_text_items_get_distinct_keys_and_keep_their_own_pick(conn):
    mid = _mk(["- [ ] 같은 일", "- [ ] 같은 일"])
    a, b = picks.board(mid, conn)["items"]
    assert b["k"] == a["k"] + "-2"
    _pick(mid, conn, 1, "drop")
    assert [(i["k"], i["act"]) for i in picks.board(mid, conn)["items"]] == [(a["k"], ""), (b["k"], "drop")]


def test_unnamed_puts_everything_in_mine(conn, monkeypatch):
    monkeypatch.setattr(config, "ME_NAME", "")
    mid = _mk()
    b = picks.board(mid, conn)
    assert b["named"] is False and {i["g"] for i in b["items"]} == {"me"}
    t = picks.tally(mid, conn)
    assert (t["me"], t["left"], t["named"]) == (6, 6, False)


def test_draft_and_used(conn):
    mid = _mk()
    _pick(mid, conn, 0, "reply")
    rec = picks.load(mid)
    rec["picks"][0]["reply"] = 1
    rec["replies"] = [{"n": 1, "state": "run", "count": 1, "at": int(time.time())}]
    picks.save(mid, rec)
    assert picks.tally(mid, conn)["reply"] == 0 and _item(mid, conn, 0)["used"] is True
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "reply-1.md"), "w", encoding="utf-8") as f:
        f.write("# 통화 정리\n\n안녕하세요.\n")
    d = picks.board(mid, conn)["draft"]
    assert d == {"n": 1, "state": "run", "why": "", "subject": "통화 정리", "text": "안녕하세요.",
                 "url": "", "nomail": False, "count": 1}
    rec["replies"][0]["state"] = "fail"
    picks.save(mid, rec)
    assert picks.tally(mid, conn)["reply"] == 1 and _item(mid, conn, 0)["used"] is False


def test_wrong_typed_value_is_broken(conn):
    """숫자 칸에 글이 든 기록 — 목록과 상세가 예외 대신 「읽지 못했다」로 떨어진다."""
    mid = _mk()
    _pick(mid, conn, 0, "drop")
    rec = picks.load(mid)
    rec["picks"][0]["issue"] = "x"
    picks.save(mid, rec)
    with pytest.raises(picks.Broken):
        picks.load(mid)


def test_taken_reads_every_meeting_at_once(conn):
    a, b = _mk(), _mk()
    for mid, src in ((a, "0"), (b, "1,3")):
        tracker.create(conn, "전에 담은 것", size="S", source=f"meeting:{mid}#{src}")
    conn.commit()
    got = picks.taken(conn)
    assert {m: set(x) for m, x in got.items()} == {a: {"0"}, b: {"1", "3"}}
    for mid in (a, b):
        assert picks.tally(mid, conn, None, got[mid]) == picks.tally(mid, conn)


def test_tally_counts(conn):
    mid = _mk()
    assert picks.tally(mid, conn) == {"me": 2, "un": 2, "ot": 2, "left": 4, "need": 4, "reply": 0, "named": True}
    _pick(mid, conn, 0, "reply")
    t = picks.tally(mid, conn)
    assert (t["left"], t["reply"], t["need"]) == (3, 1, 4)
    _pick(mid, conn, 1, "issue")
    no = _item(mid, conn, 1)["issue"]
    assert picks.tally(mid, conn)["left"] == 2
    tracker.delete(conn, no)                                  # 파일이 안 바뀌어도 이슈의 생사는 매번 본다
    assert picks.tally(mid, conn)["left"] == 3
    _notes(mid, SIX[:2])
    os.utime(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), ns=(1, 1))
    assert picks.tally(mid, conn)["ot"] == 0


def test_picking_on_an_old_meeting_does_not_make_it_new(conn):
    """이 판 전에 정리된 회의록은 하나 골라도 새 회의록으로 치지 않는다 — 목록 상태가 그대로여야 한다(설계 3.7)."""
    mid = _mk()
    _pick(mid, conn, 0, "drop")
    assert os.path.exists(_path(mid))
    assert picks.board(mid, conn)["since"] == ""


def _seal(conn, old, new):
    conn.execute("CREATE TABLE IF NOT EXISTS migrate_map (kind TEXT NOT NULL, old_id INTEGER NOT NULL, new_id INTEGER, data TEXT, at TEXT)")
    conn.execute("INSERT INTO migrate_map (kind, old_id, new_id) VALUES ('seal', ?, ?)", (old, new))
    conn.commit()


def test_sealed_old_number_does_not_stick_to_another_item(conn):
    """올린 뒤에도 옛 행에 출처 칸이 남는다 — 재정리로 그 번호에 온 새 항목이 「이미 골랐다」가 되면 할 일이 사라진다."""
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    old = _item(mid, conn, 0)["issue"]
    new = tracker.create(conn, "올린 이슈", size="S")
    _seal(conn, old, new)
    _pick(mid, conn, 0, "todo")
    assert (_item(mid, conn, 0)["issue"], tracker.get(conn, new)["owner"], tracker.get(conn, old)["owner"]) == (new, "me", "")
    picks.freeze(mid, conn)
    _notes(mid, ["- [ ] (한도윤) 전혀 새 일 [⏱ 01:00]"] + SIX)
    assert (_item(mid, conn, 0)["act"], _item(mid, conn, 1)["act"]) == ("", "todo")


def test_legacy_issue_promoted_before_shows_new_number(conn):
    mid = _mk()
    old = tracker.create(conn, "옛 담기", size="S", source=f"meeting:{mid}#1")
    new = tracker.create(conn, "올린 이슈", size="S")
    _seal(conn, old, new)
    assert _item(mid, conn, 1)["issue"] == new
    _pick(mid, conn, 1, "todo")
    assert (tracker.get(conn, new)["owner"], tracker.get(conn, old)["owner"]) == ("me", "")


def test_same_words_of_another_person_are_asked(conn):
    mid = _mk(["- [ ] (배 과장) 자료 공유 [⏱ 02:41]", "- [ ] (한도윤) 자료 공유 [⏱ 06:18]"])
    _pick(mid, conn, 0, "drop")
    _notes(mid, ["- [ ] (한도윤) 자료 공유 [⏱ 06:20]"])
    assert _item(mid, conn, 0)["act"] == ""


def test_owner_change_failure_leaves_the_record(conn, monkeypatch):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    with monkeypatch.context() as m:
        m.setattr(tracker, "update", lambda *_a, **_k: False)
        with pytest.raises(sqlite3.Error):
            _pick(mid, conn, 0, "todo")
    assert _item(mid, conn, 0)["act"] == "issue"
    _pick(mid, conn, 0, "todo")
    it = _item(mid, conn, 0)
    assert (it["act"], tracker.get(conn, it["issue"])["owner"]) == ("todo", "me")


# ── 합친 회의록으로 옮기기(이슈 #20811 설계 4.5) ───────────────────────────
#
# 녹음 둘: 팀회의1 은 14:25 까지라 팀회의2 의 「04:12」는 합친 원문의 18:37 이다. 팀회의0 은 그보다 먼저(10분) 녹음했다.

ONE = "- [ ] (한도윤) 검수 기준 초안을 보낸다 [⏱ 04:12]"
MOVED = "- [ ] (한도윤) 검수 기준 초안을 보낸다 [⏱ 18:37]"


def _part(n, at, end, lines):
    os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
    mid = meetings.create_meeting(f"00:00\n첫 말\n{end}\n끝 말\n", f"팀회의{n}", "audio", orig_name=f"팀회의{n}_261229_{at}.m4a",
                                  base=f"20261229-15{n:02d}00")
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    _notes(mid, lines)
    return mid


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(meetings, "launch", lambda mid: None)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())


@pytest.fixture
def two(quiet):
    return [_part(1, "130900", "14:25", [ONE.replace("04:12", "02:00")]), _part(2, "140300", "20:00", [ONE])]


@pytest.fixture
def third(quiet):
    return _part(3, "120000", "10:00", ["- [ ] (한도윤) 배차표를 다시 뽑는다 [⏱ 03:00]"])


def _done(mid, lines):
    """합친 회의록의 정리가 끝난 꼴."""
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    _notes(mid, lines)


def snapshot(mid):
    out = {}
    for name in sorted(n for n in os.listdir(os.path.join(meetings.MEETINGS_DIR, mid)) if not n.startswith(".")):
        with open(os.path.join(meetings.MEETINGS_DIR, mid, name), "rb") as f:
            out[name] = f.read()
    return out


def _acts(mid, conn):
    return [(it["at"], it["act"], it["issue"]) for it in picks.board(mid, conn)["items"]]


def _reply_part(mid, text):
    """회신 초안 하나를 다 쓴 나뉜 회의록."""
    rec = picks.load(mid)
    rec["replies"] = [{"n": 1, "state": "done", "count": 1, "at": 1, "label": ""}]
    rec["picks"][0].update(act="reply", reply=1)
    picks.save(mid, rec)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "reply-1.md"), "w", encoding="utf-8") as f:
        f.write(text)


def test_choices_move_with_their_time_and_make_no_second_issue(two, conn):
    _pick(two[1], conn, 0, "issue")
    mid = join.make(two)
    _done(mid, [MOVED])
    iid = _issues(conn)[0]["id"]
    assert _acts(mid, conn) == [("18:37", "issue", iid)] and picks.load(mid)["picks"][0]["src"] == 1117
    _pick(mid, conn, 0, "issue")
    assert len(_issues(conn)) == 1 and not picks.load(mid).get("since")


def test_an_issue_taken_before_this_feature_is_frozen_first(two, conn):
    iid = tracker.create(conn, "검수 기준 초안을 보낸다", size="S", source=f"meeting:{two[1]}#0")
    mid = join.make(two)
    _done(mid, [MOVED])
    assert _acts(mid, conn) == [("18:37", "issue", iid)]


def test_the_same_key_in_two_parts_gets_a_suffix(two, conn):
    _notes(two[0], [ONE])                                     # 두 녹음의 같은 시각에 같은 글이다 — 열쇠가 같다
    _pick(two[0], conn, 0, "drop")
    _pick(two[1], conn, 0, "reply")
    key = picks.load(two[0])["picks"][0]["key"]
    assert picks.load(two[1])["picks"][0]["key"] == key
    mid = join.make(two)
    assert [(r["key"], r["act"], r["src"]) for r in picks.load(mid)["picks"]] == [(key, "drop", 252), (f"{key}-2", "reply", 1117)]
    _done(mid, [ONE, MOVED])
    assert _acts(mid, conn) == [("04:12", "drop", 0), ("18:37", "reply", 0)]


def test_a_shifted_choice_does_not_jump_to_the_same_words_of_an_earlier_recording(two, conn):
    _notes(two[0], [ONE])
    _pick(two[1], conn, 0, "drop")                            # 뒤 녹음 것만 골랐다
    mid = join.make(two)
    _done(mid, [ONE, MOVED])
    assert _acts(mid, conn) == [("04:12", "", 0), ("18:37", "drop", 0)]


def test_reply_drafts_are_renumbered_with_their_files(two, conn):
    for mid, text in zip(two, ("첫 초안\n가", "둘째 초안\n나")):
        _pick(mid, conn, 0, "reply")
        _reply_part(mid, text)
    mid = join.make(two)
    rec = picks.load(mid)
    assert [r["n"] for r in rec["replies"]] == [1, 2] and [r["reply"] for r in rec["picks"]] == [1, 2]
    for n, text in ((1, "첫 초안\n가"), (2, "둘째 초안\n나")):
        with open(os.path.join(meetings.MEETINGS_DIR, mid, f"reply-{n}.md"), encoding="utf-8") as f:
            assert f.read() == text


def test_a_broken_record_refuses_the_join(two, conn):
    with open(_path(two[1]), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    with pytest.raises(join.Refused) as e:
        join.make(two)
    assert e.value.code == 409 and "picks.json" in e.value.why
    assert len(meetings.list_meetings()) == 2


def test_adding_in_front_moves_earlier_choices_again(two, third, conn):
    _pick(two[1], conn, 0, "issue")
    mid = join.make(two)
    _done(mid, [MOVED])
    join.make([mid, third])
    assert sorted((r["src"], r["act"]) for r in picks.load(mid)["picks"]) == [(1717, "issue")]
    _done(mid, [MOVED.replace("18:37", "28:37")])
    assert _acts(mid, conn) == [("28:37", "issue", _issues(conn)[0]["id"])]


def test_choices_made_on_the_joined_one_survive_adding(two, third, conn):
    _pick(two[1], conn, 0, "reply")
    mid = join.make(two)
    _done(mid, [MOVED])
    _pick(mid, conn, 0, "drop")                               # 합친 뒤에 바꿨다
    _pick(third, conn, 0, "drop")
    rec = picks.load(third)
    picks.save(third, {**rec, "since": "2026-12-29T10:00:00", "told": "run-9", "opened": True})
    join.make([mid, third])
    got = picks.load(mid)
    assert sorted((r["src"], r["act"]) for r in got["picks"]) == [(180, "drop"), (1717, "drop")]
    assert not got.get("since") and "told" not in got and "opened" not in got


def test_an_add_cut_halfway_does_not_move_choices_twice(two, third, conn, monkeypatch):
    _pick(two[1], conn, 0, "issue")
    _pick(third, conn, 0, "drop")
    mid = join.make(two)
    _done(mid, [MOVED])
    with monkeypatch.context() as m:
        def full(*_a):
            raise OSError("디스크가 찼다")
        m.setattr(join, "_write_record", full)
        with pytest.raises(OSError):
            join.make([mid, third])
    join.make([mid, third])
    assert sorted((r["src"], r["act"]) for r in picks.load(mid)["picks"]) == [(180, "drop"), (1717, "issue")]


def test_joining_two_joined_ones_moves_the_second_record_once(two, third, conn):
    other = [_part(4, "160000", "10:00", ["- [ ] (한도윤) 견적을 보낸다 [⏱ 01:00]"]), _part(5, "163000", "05:00", [])]
    a, b = join.make(two), join.make(other)
    _done(a, [MOVED])
    _done(b, ["- [ ] (한도윤) 견적을 보낸다 [⏱ 01:00]"])
    _pick(b, conn, 0, "drop")                                 # 뒤의 합친 회의록에서 골랐다
    _pick(other[0], conn, 0, "reply")                         # 나뉜 것의 옛 값은 다시 읽지 않는다
    assert join.make([a, b]) == a
    assert [(r["src"], r["act"]) for r in picks.load(a)["picks"]] == [(865 + 1200 + 60, "drop")]


def test_reshift_gives_a_boundary_second_to_the_later_recording():
    rec = {"picks": [{"src": s} for s in (0, 100, 150, None)]}
    picks.reshift(rec, [(0, 100, 1000), (100, 150, 5000)])
    assert [r["src"] for r in rec["picks"]] == [1000, 5100, 5150, None]


# ── 더한 뒤 다시 정리하기 전, 되돌려 둔 동안 ──────────────────────────────

@pytest.fixture
def fourth(quiet):
    return _part(4, "160000", "10:00", ["- [ ] (한도윤) 주차 자리를 다시 나눈다 [⏱ 03:00]"])


def _added(two, third, conn):
    """이슈 하나를 고른 합친 회의록에 앞선 녹음을 더한 꼴 — `(mid, 이슈 고른 열쇠)`."""
    _pick(two[1], conn, 0, "issue")
    mid = join.make(two)
    _done(mid, [MOVED])
    key = picks.load(mid)["picks"][0]["key"]
    join.make([mid, third])
    return mid, key


def _src(mid):
    return [r["src"] for r in picks.load(mid)["picks"]]


def test_adding_again_after_a_failed_tidy_keeps_the_moved_time(two, third, fourth, conn):
    mid, _key = _added(two, third, conn)
    meta = meetings.load_meta(mid)
    meetings._write_meta(mid, {**meta, "run": {"rc": 1}})                  # 다시 정리가 졌다
    join.make([mid, fourth])
    assert _src(mid) == [1717] and picks.load(mid)["picks"][0]["solo"] is True


def test_picking_before_the_tidy_after_adding_keeps_the_moved_time(two, third, conn):
    mid, key = _added(two, third, conn)
    assert meetings.read_text(mid, "notes.md") is None                     # 옛 시계의 글은 비켜 둔다
    assert meetings.read_text(two[1], "notes.md") is not None
    assert picks.apply(mid, conn, [{"key": key, "act": "drop", "rev": 1}])["raced"] == [key]
    picks.freeze(mid, conn)
    assert _src(mid) == [1717] and picks.load(mid)["picks"][0]["solo"] is True


@pytest.mark.parametrize("died", ["raw.txt", "join.json"])
def test_another_set_after_a_cut_add_leaves_the_dropped_recording_out(two, third, fourth, conn, monkeypatch, died):
    _pick(two[1], conn, 0, "issue")
    _pick(third, conn, 0, "drop")
    mid = join.make(two)
    _done(mid, [MOVED])
    real = join._write

    def full(target, text):
        if os.path.basename(target) == died:
            raise OSError("디스크가 찼다")
        real(target, text)
    with monkeypatch.context() as m:
        m.setattr(join, "_write", full)
        with pytest.raises(OSError):
            join.make([mid, third])
    join.make([mid, fourth])
    assert [(r["act"], r["src"]) for r in picks.load(mid)["picks"]] == [("issue", 1117)]
    assert not os.path.exists(os.path.join(meetings.MEETINGS_DIR, mid, "picks.before-add.json"))


# 합친 회의록 [A, B] 에 앞선 녹음 C 를 더하다 끊기면 정리본과 `picks.json` 은 C·A·B 의 자리다
_C = "- [ ] (한도윤) 배차표를 다시 뽑는다 [⏱ {}]"
_A = "- [ ] (한도윤) 검수 기준 초안을 보낸다 [⏱ {}]"
_CAB = [_C.format("03:00"), _A.format("12:00"), _A.format("28:37")]
_CABD = [*_CAB, "- [ ] (한도윤) 주차 자리를 다시 나눈다 [⏱ 47:25]"]
_ABD = [_A.format("02:00"), _A.format("18:37"), "- [ ] (한도윤) 주차 자리를 다시 나눈다 [⏱ 37:25]"]


@pytest.fixture(params=[True, False], ids=["picked-first", "nothing-picked"])
def first(request):
    """더하기 앞에 고른 것이 있던 길과 하나도 없던 길 — 없던 길에는 `picks.json` 도 없다."""
    return request.param


def _cut_add(two, third, conn, monkeypatch, first, before=None):
    """합친 회의록에 C 를 더하다 확정 앞에서 끊긴 뒤 다시 정리한 꼴 → `mid`. `first` 면 더하기 앞에 첫 항목(A)을 이슈로 골랐다."""
    if before:
        before()
    mid = join.make(two)
    _done(mid, [_A.format("02:00"), _A.format("18:37")])
    if first:
        _pick(mid, conn, 0, "issue")
    real = join._write

    def full(target, text):
        if os.path.basename(target) == "join.json":
            raise OSError("디스크가 찼다")
        real(target, text)
    with monkeypatch.context() as m:
        m.setattr(join, "_write", full)
        with pytest.raises(OSError):
            join.make([mid, third])
    _done(mid, _CAB)
    return mid


def _pick_c(mid, conn):
    """끊긴 뒤 C 의 할 일을 이슈로 → `(C 의 이슈, A 의 이슈 또는 0)`."""
    had = [row["id"] for row in _issues(conn)]
    _pick(mid, conn, 0, "issue")
    return [row["id"] for row in _issues(conn) if row["id"] not in had][0], had[0] if had else 0


def _a(at, iid):
    return (at, "issue" if iid else "", iid)


def test_what_was_picked_after_a_cut_add_comes_with_the_next_set(two, third, fourth, conn, monkeypatch, first):
    mid = _cut_add(two, third, conn, monkeypatch, first)
    c, a = _pick_c(mid, conn)
    join.make([mid, third, fourth])
    _done(mid, ["- [ ] (한도윤) 배차표 재작성 [⏱ 03:00]", *_CABD[1:]])      # 고쳐 쓴 글도 시각으로 이어진다
    assert _acts(mid, conn) == [_a("03:00", c), _a("12:00", a), _a("28:37", 0), _a("47:25", 0)]
    assert picks.board(mid, conn)["old"] == []
    _pick(mid, conn, 0, "issue")
    assert len(_issues(conn)) == 1 + first


def test_pressing_the_same_add_again_moves_nothing_twice(two, third, conn, monkeypatch, first):
    mid = _cut_add(two, third, conn, monkeypatch, first)
    c, a = _pick_c(mid, conn)
    _pick(mid, conn, 2, "drop")                               # B
    join.make([mid, third])
    _done(mid, _CAB)
    assert _acts(mid, conn) == [_a("03:00", c), _a("12:00", a), ("28:37", "drop", 0)]
    assert len(_issues(conn)) == 1 + first


@pytest.mark.parametrize("words", ["배차표를 다시 뽑는다", "배차표 재작성"])
def test_what_was_picked_on_a_dropped_recording_stays_and_comes_back(two, third, fourth, conn, monkeypatch, first, words):
    mid = _cut_add(two, third, conn, monkeypatch, first)
    c, a = _pick_c(mid, conn)
    join.make([mid, fourth])                                  # C 는 빼고 D 를 더한다
    _done(mid, _ABD)
    assert _acts(mid, conn) == [_a("02:00", a), _a("18:37", 0), _a("37:25", 0)]
    assert [(o["act"], o["issue"]) for o in picks.board(mid, conn)["old"]] == [("issue", c)]
    assert [r["src"] for r in picks.load(mid)["picks"] if r["issue"] == c] == [None]
    join.make([mid, third])                                   # 나중에 C 도 더한다
    _done(mid, [f"- [ ] (한도윤) {words} [⏱ 03:00]", *_CABD[1:]])
    assert _acts(mid, conn)[0] == _a("03:00", c) and picks.board(mid, conn)["old"] == []
    _pick(mid, conn, 0, "issue")
    assert len(_issues(conn)) == 1 + first


def test_a_choice_changed_after_a_cut_add_is_not_rolled_back(two, third, fourth, conn, monkeypatch, first):
    mid = _cut_add(two, third, conn, monkeypatch, first)
    _pick(mid, conn, 1, "drop")                               # A: 고른 것이 있던 길이면 벌에도 있는 줄
    _pick(mid, conn, 2, "drop")                               # B: 벌에 없던 줄. A 와 글·담당이 같다
    join.make([mid, fourth])
    _done(mid, _ABD)
    iid = _issues(conn)[0]["id"] if first else 0
    assert _acts(mid, conn) == [("02:00", "drop", iid), ("18:37", "drop", 0), ("37:25", "", 0)]
    assert len(picks.load(mid)["picks"]) == 2


def test_replacing_one_of_two_same_lines_keeps_the_other_ones_issue(two, fourth, conn, monkeypatch):
    """글·시각이 같은 줄이 둘이면 다시 놓은 한 줄은 녹음에 남은 옛 줄 하나만 대신한다(같은 열쇠 먼저) — 둘 다 거르면 이슈 기록이 사라진다."""
    twins = _part(6, "120000", "10:00", [_C.format("03:00")] * 2)
    _pick(twins, conn, 0, "issue")
    _pick(twins, conn, 1, "drop")
    iid = _issues(conn)[0]["id"]
    mid = _cut_add(two, twins, conn, monkeypatch, False)
    _done(mid, [_C.format("03:00"), *_CAB])
    _pick(mid, conn, 1, "reply")                              # 끊긴 뒤 둘째 줄만 바꾼다
    join.make([mid, fourth])                                  # 그 녹음을 빼고 다른 것을 더했다가
    _done(mid, _ABD)
    join.make([mid, twins])                                   # 다시 더한다
    _done(mid, [_C.format("03:00"), *_CABD])
    assert [(at, act, i) for at, act, i in _acts(mid, conn)[:2]] == [("03:00", "issue", iid), ("03:00", "reply", 0)]
    assert sorted((r["act"], r["issue"]) for r in picks.load(mid)["picks"]) == [("issue", iid), ("reply", 0)]


def test_a_pick_of_a_dropped_recording_goes_back_to_its_own_place(two, third, conn, monkeypatch):
    """빠진 녹음의 줄은 그사이 글이 같은 다른 녹음의 항목에 붙을 수 있다 — 그 녹음이 다시 들면 제 자리에 놓는다."""
    other = _part(6, "160000", "10:00", [_C.format("07:00")])
    mid = _cut_add(two, third, conn, monkeypatch, False)
    c, _a_ = _pick_c(mid, conn)
    join.make([mid, other])                                   # C 는 빼고 글이 같은 것이 든 녹음을 더한다
    _done(mid, [*_ABD[:2], _C.format("42:25")])
    picks.freeze(mid, conn)                                   # 쓰기가 한 번 지나가면 기록의 시각이 남의 항목 것이 된다
    join.make([mid, third])
    assert _src(mid) == [180]
    _done(mid, [_C.format("03:00"), *_CAB[1:], _C.format("47:25")])
    assert [(at, act, i) for at, act, i in _acts(mid, conn) if act] == [("03:00", "issue", c)]


@pytest.mark.parametrize("drop_c", [True, False])
def test_a_reply_draft_written_after_a_cut_add_comes_along(two, third, fourth, conn, monkeypatch, first, drop_c):
    def before():                                             # C 에 제 초안이 있어 합친 쪽의 초안은 그 뒤 번호가 된다
        _pick(third, conn, 0, "reply")
        _reply_part(third, "C 의 초안")
    mid = _cut_add(two, third, conn, monkeypatch, first, before if first else None)
    _pick(mid, conn, 2, "reply")                              # B
    n, _items = picks.new_reply(mid, conn, 7)
    rec = picks.load(mid)
    rec["replies"][-1]["state"] = "done"
    picks.save(mid, rec)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, f"reply-{n}.md"), "w", encoding="utf-8") as f:
        f.write("끊긴 뒤에\n쓴 초안")
    join.make([mid, fourth] if drop_c else [mid, third, fourth])
    rec = picks.load(mid)
    drafts = {}
    for r in rec["replies"]:
        with open(os.path.join(meetings.MEETINGS_DIR, mid, f"reply-{r['n']}.md"), encoding="utf-8") as f:
            drafts[r["n"]] = f.read()
    mine = [k for k, text in drafts.items() if text.startswith("끊긴 뒤에")]
    others = ["C 의 초안"] if first and not drop_c else []
    assert sorted(drafts.values()) == sorted([*others, "끊긴 뒤에\n쓴 초안"]) and len(rec["replies"]) == len(drafts)
    assert [r["reply"] for r in rec["picks"] if r["src"] == (1117 if drop_c else 1717)] == mine


def test_a_refusal_after_putting_the_record_back_changes_nothing(two, third, fourth, conn, monkeypatch, first):
    mid = _cut_add(two, third, conn, monkeypatch, first)
    c, a = _pick_c(mid, conn)
    before = snapshot(mid)
    real = picks.freeze

    def locked_db(part, conn_):
        if part == fourth:
            raise sqlite3.OperationalError("database is locked")
        real(part, conn_)
    with monkeypatch.context() as m:
        m.setattr(picks, "freeze", locked_db)
        with pytest.raises(join.Refused) as got:
            join.make([mid, third, fourth])
    assert got.value.code == 503 and snapshot(mid) == before
    join.make([mid, third, fourth])
    _done(mid, _CABD)
    assert _acts(mid, conn) == [_a("03:00", c), _a("12:00", a), _a("28:37", 0), _a("47:25", 0)]


@pytest.mark.parametrize("later", [False, True], ids=["with-d", "dropped-then-added"])
def test_a_row_of_the_part_changed_on_the_joined_side_leaves_no_ghost(two, third, fourth, conn, monkeypatch, later):
    mid = _cut_add(two, third, conn, monkeypatch, False, lambda: _pick(third, conn, 0, "drop"))
    _pick(mid, conn, 0, "issue")                              # C 의 「버림」을 이슈로
    c = _issues(conn)[0]["id"]
    if later:
        join.make([mid, fourth])
        _done(mid, _ABD)
        join.make([mid, third])
    else:
        join.make([mid, third, fourth])
    _done(mid, _CABD)
    assert _acts(mid, conn)[0] == _a("03:00", c) and picks.board(mid, conn)["old"] == []
    assert len(picks.load(mid)["picks"]) == 1


def test_redo_brings_an_issue_that_replaced_a_deleted_one(two, conn):
    mid = join.make(two)
    _done(mid, [MOVED])
    _pick(mid, conn, 0, "issue")
    gone = _issues(conn)[0]["id"]
    join.undo(mid)
    assert tracker.delete(conn, gone)
    _pick(two[1], conn, 0, "issue")
    iid = _issues(conn)[0]["id"]
    join.redo(mid)
    assert _acts(mid, conn) == [("18:37", "issue", iid)]


def test_redo_brings_what_was_picked_on_the_parts_while_undone(two, conn):
    _pick(two[1], conn, 0, "drop")
    mid = join.make(two)
    _done(mid, [ONE.replace("04:12", "02:00"), MOVED])
    join.undo(mid)
    _pick(two[0], conn, 0, "issue")
    _pick(two[1], conn, 0, "issue")                           # 「버림」을 되돌려 둔 동안 이슈로 바꿨다
    join.redo(mid)
    iids = [row["id"] for row in _issues(conn)]
    want = [("02:00", "issue", iids[0]), ("18:37", "issue", iids[1])]
    assert len(iids) == 2 and _acts(mid, conn) == want and len(picks.load(mid)["picks"]) == 2
    join.undo(mid)
    join.redo(mid)
    assert _acts(mid, conn) == want and len(picks.load(mid)["picks"]) == 2


def test_redo_brings_a_reply_draft_written_while_undone(two, conn):
    _pick(two[1], conn, 0, "reply")
    mid = join.make(two)
    _done(mid, [MOVED])
    join.undo(mid)
    _reply_part(two[1], "되돌려 둔 동안\n쓴 초안")
    join.redo(mid)
    rec = picks.load(mid)
    assert [(r["n"], r["state"]) for r in rec["replies"]] == [(1, "done")] and [r["reply"] for r in rec["picks"]] == [1]
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "reply-1.md"), encoding="utf-8") as f:
        assert f.read().startswith("되돌려 둔 동안")
    join.undo(mid)
    join.redo(mid)
    assert len(picks.load(mid)["replies"]) == 1


def test_joining_the_same_recordings_again_takes_the_undone_one_back(two, conn):
    mid = join.make(two)
    _done(mid, [MOVED])
    _pick(mid, conn, 0, "issue")
    join.undo(mid)
    assert join.make(two) == mid and join.load(mid)["undone"] is False
    assert len(_issues(conn)) == 1 and _acts(mid, conn) == [("18:37", "issue", _issues(conn)[0]["id"])]


def test_another_order_rebuilds_the_text_of_the_undone_one(two, conn):
    _pick(two[1], conn, 0, "issue")
    mid = join.make(two)
    _done(mid, [MOVED])
    join.undo(mid)
    assert join.make(two, order=[two[1], two[0]]) == mid
    assert [p["mid"] for p in join.load(mid)["parts"]] == [two[1], two[0]] and _src(mid) == [252]
    assert meetings.read_text(mid, "notes.md") is None and meetings.load_meta(mid)["status"] == "처리중"



@pytest.mark.parametrize("touched", [False, True])
def test_the_customer_screen_writes_the_same_record(conn, monkeypatch, touched):
    """고객 화면의 주소(`customer_edit`)로 골라도 여기 기록에 적히고, 되돌리면 만든 이슈를 닫는다. 그새 손댄 이슈는 남기고 그렇다고 말한다."""
    import customer
    import customer_edit
    import meetsheet
    import plugin_registry
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_sheet", meetsheet)
    mid = _mk()
    cid = customer.save(conn, 0, "가온물산", [])
    customer.fix(conn, "meeting", mid, cid)

    def post(path, **form):
        return json.loads(customer_edit.post(f"/customers/{cid}/{path}", {k: [str(v)] for k, v in form.items()})[1])
    k = _key(mid, conn, 0)
    got = post("todo", mid=mid, key=k, act="issue")
    assert got["ok"] and _item(mid, conn, 0)["issue"] == got["issue"] and got["rev"]
    if touched:
        tracker.add_log(conn, got["issue"], "사람이 적었다")
    back = post("todo/undo", mid=mid, key=k, rev=got["rev"])
    assert back["ok"] and bool(back["why"]) == touched and _item(mid, conn, 0)["act"] == ""
    assert (tracker.get(conn, got["issue"])["state"] == "done") != touched
    assert not post("todo/undo", mid=mid, key=k, rev=got["rev"])["ok"] and not post("todo", mid=mid, key="", act="done")["ok"]


def test_the_customer_screen_does_not_write_on_a_part(two, conn):
    """고객 화면을 그린 뒤에 합쳐졌으면 나뉜 회의록에는 적지도 되돌리지도 않는다. 옮긴 줄도 합친 쪽에서 되돌리지 않는다 — 그 값의 초안
    번호와 묶음 열쇠는 나뉜 쪽의 것이다."""
    key = _key(two[1], conn, 0)
    got = picks.choose(two[1], key, "done", conn)
    assert got["ok"] and picks.load(two[1])["picks"][0]["before"]
    mid = join.make(two)
    _done(mid, [MOVED])
    before = snapshot(two[1])
    assert not picks.choose(two[1], key, "issue", conn)["ok"] and not picks.undo(two[1], key, got["rev"], conn)["ok"]
    assert snapshot(two[1]) == before and _issues(conn) == []
    assert _acts(mid, conn) == [("18:37", "done", 0)] and "before" not in picks.load(mid)["picks"][0]
    assert not picks.undo(mid, _key(mid, conn, 0), got["rev"], conn)["ok"]
    assert picks.choose(mid, _key(mid, conn, 0), "issue", conn)["issue"]
