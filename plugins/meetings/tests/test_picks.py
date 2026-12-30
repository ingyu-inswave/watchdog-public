"""회의록에서 고른 할 일의 기록(`picks.py`) — 짝짓기, 갈래, 고르기, 판 JSON(이슈 #20788)."""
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
