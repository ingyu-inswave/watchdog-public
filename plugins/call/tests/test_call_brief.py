"""상태 한 장과 「세션이 끝났나」(이슈 #20871 설계 4.4, 4.6)."""
import json
import os
import re
import sys
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_brief  # noqa: E402
import calllog  # noqa: E402
import secretgate  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
SID2 = "99999999-2222-3333-4444-555555555555"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _transcript(tmp_path, sid, *turns, open_turn=False):
    """(답 글, 끝난 시각) 턴들로 된 세션 기록."""
    d = tmp_path / "projects" / "p"
    d.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (say, end) in enumerate(turns):
        rows.append({"type": "user", "uuid": f"u{i}", "timestamp": end, "promptId": f"p{i}", "turnPromptId": f"p{i}",
                     "message": {"role": "user", "content": "해 줘"}})
        rows.append({"type": "assistant", "uuid": f"a{i}", "timestamp": end,
                     "message": {"role": "assistant", "content": [{"type": "text", "text": say}]}})
        if not (open_turn and i == len(turns) - 1):
            rows.append({"type": "system", "subtype": "turn_duration", "uuid": f"s{i}", "timestamp": end, "durationMs": 1})
    path = d / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return path


def _session(conn, iid, sid):
    tracker.add_session(conn, iid, "t", claude_sid=sid, bg_id=sid[:8])


def _sheet(conn, iid, lines=(), registry=(), **kw):
    return call_brief.sheet(conn, iid, lines=list(lines), agents=[], registry=list(registry), **kw)


def _line(out, head):
    return next(x for x in out.split("\n") if x.startswith(head))


def test_sheet_has_title_decisions_merge_and_lines(conn, tmp_path):
    iid = new_issue(conn, "통화 화면 만들기", body="화면을 새로 만든다")
    tracker.add_decision(conn, iid, title="통화 시안 고르기", body="셋 중에", options=["가", "나"])
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,state,created,updated) VALUES(?,?,?,?,?,?)",
                 (iid, "watchdog", "worktree-x", "running", "2026-12-31T10:00:00", "2026-12-31T10:00:00"))
    conn.commit()
    out = _sheet(conn, iid, lines=[{"who": "me", "text": "어디까지 했어?", "heard": None, "hand": None}])
    assert "통화 화면 만들기" in out and "화면을 새로 만든다" in out
    assert "통화 시안 고르기" in out
    assert "watchdog" in out and "시험 중" in out
    assert "worktree-x" not in out
    assert "사람: 어디까지 했어?" in out


def test_sheet_says_nothing_is_there(conn):
    iid = new_issue(conn, "빈 이슈")
    out = _sheet(conn, iid)
    assert "이 이슈에서 답을 기다리는 결정 카드(화면에서만 답한다): 없음" in out and "머지 요청: 없음" in out


def test_sheet_marks_cut_answer_and_hand(conn):
    iid = new_issue(conn, "x")
    out = _sheet(conn, iid, lines=[
        {"who": "call", "text": "넷까지 끝냈어요. 가장 빠른 것은 영 점 삼 초예요.", "heard": 9, "hand": None},
        {"who": "call", "text": "하나도 안 들린 말", "heard": 0, "hand": None},
        {"who": "me", "text": "시험 돌려", "heard": None, "hand": "sent"},
        {"who": "me", "text": "지워", "heard": None, "hand": "dropped"}])
    assert "넷까지 끝냈어요." in out and "영 점 삼" not in out and "끊김" in out
    assert "하나도 안 들린 말" not in out
    assert "[시작함]" in out and "[취소함]" in out


def test_sheet_keeps_the_limit_and_the_newest_lines(conn, tmp_path):
    iid = new_issue(conn, "긴 " * 300, body="본문 " * 2000)
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("답 " * 2000, "2026-12-31T01:00:00Z"))
    for i in range(10):
        tracker.add_decision(conn, iid, title=f"결정 {i} " + "길" * 100, body="b", options=["가"])
    lines = [{"who": "me", "text": f"{i}번째 말 " + "가" * 200, "heard": None, "hand": None} for i in range(30)]
    out = _sheet(conn, iid, lines=lines)
    assert len(out) <= 6000
    assert "29번째 말" in out and "사람: 0번째 말" not in out
    assert "10건" in out


def test_sheet_hides_paths_shas_and_tool_names(conn, tmp_path):
    iid = new_issue(conn, "x", body="/srv/watchdog/call_brain.py 를 고친다")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("**plugins/call/call_brief.py** 를 커밋 `54a67c857` 에 넣었고 Bash 로 확인했다. 시험은 3/5 통과, "
                                "call_room.py는 남았다. https://example.com/a/b", "2026-12-31T01:00:00Z"))
    out = _sheet(conn, iid)
    for bad in ("/home/", "call_brain.py", "plugins/", "54a67c857", "Bash", "call_room.py", "https://", "**", "`"):
        assert bad not in out, bad
    assert "3/5" in out


def test_sheet_says_what_the_session_is_doing(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    path = _transcript(tmp_path, SID, ("읽어 볼게요", "2026-12-31T01:00:00Z"), open_turn=True)
    with open(path, "a") as f:
        f.write(json.dumps({"type": "assistant", "uuid": "t", "timestamp": "2026-12-31T01:00:01Z", "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": "k", "name": "Bash", "input": {}}]}}) + "\n")
    out = _sheet(conn, iid, registry=[{"sid": SID, "status": "busy", "status_at": 0, "waiting_for": "", "bg": SID[:8]}])
    assert "일하는 중" in out and "명령" in out
    assert "네 작업은 지금: 지금 하는 일 없음" in _sheet(conn, iid)
    assert "알 수 없" in call_brief.sheet(conn, iid, lines=[], agents=None, registry=None)


def test_sheet_without_session(conn):
    iid = new_issue(conn, "x")
    assert _line(_sheet(conn, iid), "네 작업은 지금: ") == "네 작업은 지금: 아직 시작 안 함"


def test_session_done_reports_a_turn_once(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"))
    seen, text = call_brief.session_done(conn, iid, None)
    assert text is None                                    # 처음은 바탕만 잡는다
    assert call_brief.session_done(conn, iid, seen) == (seen, None)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"), ("새 답 " + "가" * 3000, "2026-12-31T01:05:00Z"))
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text.startswith("새 답") and len(text) <= 1500
    assert call_brief.session_done(conn, iid, seen) == (seen, None)
    with open(tmp_path / "projects" / "p" / f"{SID}.jsonl", "a") as f:
        f.write(json.dumps({"type": "ai-title", "title": "t"}) + "\n")
    seen2, text = call_brief.session_done(conn, iid, seen)  # 파일만 자랐다
    assert text is None and seen2[3] == seen[3]


def test_session_done_waits_for_the_turn_to_end(conn, tmp_path):
    iid = new_issue(conn, "x")
    seen, text = call_brief.session_done(conn, iid, None)    # 아직 세션이 없다
    assert text is None
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("하는 중", "2026-12-31T01:00:00Z"), open_turn=True)
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text is None
    _transcript(tmp_path, SID, ("다 했어", "2026-12-31T01:00:00Z"))
    seen, text = call_brief.session_done(conn, iid, seen)
    assert text == "다 했어"


def test_session_done_ignores_an_older_session_being_touched(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _session(conn, iid, SID2)
    old = _transcript(tmp_path, SID, ("더 옛 답", "2026-12-30T01:00:00Z"))
    new = _transcript(tmp_path, SID2, ("지난 답", "2026-12-31T01:00:00Z"))
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    seen, _ = call_brief.session_done(conn, iid, None)
    os.utime(old, (3000, 3000))
    assert call_brief.session_done(conn, iid, seen)[1] is None


def test_sheet_tells_the_name_and_what_was_missed(conn):
    iid = new_issue(conn, "가")
    got = call_brief.sheet(conn, iid, lines=[], agents=None, registry=[], name="보미", missed=2)
    assert "너의 이름: 보미" in got and "못 알아들은 말: 2번" in got
    assert "너의 이름" not in _sheet(conn, iid) and "못 알아들은" not in _sheet(conn, iid)


def test_sheet_shows_what_was_understood_and_what_waits(conn):
    iid = new_issue(conn, "가")
    out = _sheet(conn, iid, lines=[
        {"who": "me", "text": "100% 배포해", "heard": None, "hand": "held", "way": "held",
         "mean": [{"t": "백업한 뒤\n배포한다", "was": "100%로 배포한다", "k": ""}, {"t": "", "was": "로그를 지운다", "k": ""}, {"t": "시험을 돌린다", "k": ""}]},
        {"who": "me", "text": "서버도", "heard": None, "hand": "dropped", "way": "swap", "mean": []},
        {"who": "me", "text": "운영에", "heard": None, "hand": "sent", "way": "swapsent", "mean": None},
        {"who": "me", "text": "그만", "heard": None, "hand": "dropped", "way": "drop"}])
    assert "사람: 100% 배포해 (알아들은 뜻: 백업한 뒤 배포한다 / 시험을 돌린다) [아직 시작 안 함. 사람이 정하기를 기다림]" in out
    assert "사람: 서버도 [뒤의 말로 이어져 따로 시작 안 함]\n사람: 운영에 [뒤의 말로 바꿔 시작함]\n사람: 그만 [취소함]" in out
    assert "안 맡긴 뜻" not in out


def test_sheet_tells_the_waiting_meanings_even_when_it_is_full(conn):
    iid = new_issue(conn, "가")
    lines = [{"who": "me", "text": "가" * 300, "heard": None, "hand": None} for _ in range(30)]
    got = call_brief.sheet(conn, iid, lines=lines, agents=None, registry=[], pending=["백업한 뒤 배포한다", " ", "시험을 돌린다"])
    assert "\n아직 안 맡긴 뜻: 백업한 뒤 배포한다 / 시험을 돌린다\n" in got and len(got) <= call_brief.LIMIT


NOW = 1798790700.0          # 2027-01-01 (금) 의 한때


def _world(at=NOW, **groups):
    base = {g: {"n": 0, "rows": []} for g in ("me", "run", "resv", "fresh", "done")}
    return {"at": at, "groups": {**base, **groups}, "live": None}


def _row(iid, title, fact=""):
    return {"iid": iid, "title": title, "when": "", "fact": fact}


def test_sheet_says_when_it_is(conn):
    iid = new_issue(conn, "x")
    at = time.mktime((2027, 1, 1, 17, 5, 0, 0, 0, -1))
    assert "\n지금: 1월 1일 금요일 17:05\n" in _sheet(conn, iid, now=at)


def test_sheet_without_the_world_does_not_say_there_is_nothing(conn):
    iid = new_issue(conn, "x")
    for world in (None, {"at": NOW, "groups": None, "live": []}, _world(at=NOW - 181)):
        out = _sheet(conn, iid, world=world, now=NOW)
        assert "관제소 전체: 아직 못 읽었다(없다는 뜻이 아니다)" in out and "관제소 전체, " not in out, world


def test_sheet_carries_the_working_and_my_turn_groups(conn):
    iid = new_issue(conn, "x")
    world = _world(run={"n": 9, "rows": [_row(100 + i, f"일 {i}", "시험 도는 중") for i in range(9)]},
                   me={"n": 2, "rows": [_row(1, "배포 확인", "승인 대기"), _row(None, "PC 가 안 닿는다", "이슈 1건")]})
    out = _sheet(conn, iid, world=world, now=NOW)
    run = _line(out, "관제소 전체, 처리 중 9건: ")
    assert "#100 일 0" in run and "#105 일 5" in run and "#106" not in run and "시험 도는 중" not in run
    assert _line(out, "관제소 전체, 내 차례 2건: ") == "관제소 전체, 내 차례 2건: #1 배포 확인(승인 대기) / PC 가 안 닿는다(이슈 1건)"
    empty = _sheet(conn, iid, world=_world(), now=NOW)
    assert "관제소 전체, 처리 중 0건: 없음" in empty and "관제소 전체, 내 차례 0건: 없음" in empty


LEDGER = ("<!-- 이정표:시작 -->\n## 판 장부\n### 판 1/4 — 화면을 켜 둔 통화\n상태: 끝남 52811040e8\n### 판 2/4 — 통화 둘째\n"
          "상태: 안 함 404.2\n### 판 3/4 — 통화 셋째\n### 판 4/4 — 아르고와 직접 대화하는 통화\n상태: 진행\n<!-- 이정표:끝 -->\n")


def test_sheet_names_the_pans_and_their_state(conn):
    iid = new_issue(conn, "x", body=LEDGER)
    assert _line(_sheet(conn, iid), "판: ") == (
        "판: 1 화면을 켜 둔 통화(끝남) / 2 통화 둘째(안 함) / 3 통화 셋째(손대지 않음) / 4 아르고와 직접 대화하는 통화(진행)")
    assert "판: " not in _sheet(conn, new_issue(conn, "장부 없음", body="그냥 글"))


def test_sheet_gives_the_card_choices_and_the_recommended_one(conn):
    iid = new_issue(conn, "x")
    tracker.add_decision(conn, iid, title="시안 고르기", body="b", options=["가 안", "나 안 " + "길" * 130 + " (권장)"])
    tracker.add_decision(conn, iid, title="날짜 고르기", body="b", options=["오늘", "내일", "모레"], default_opt=3)
    tracker.add_decision(conn, iid, title="모르는 쪽", body="b", options=["예", "아니오"])
    tracker.add_decision(conn, iid, title="넷째 카드", body="b", options=["예"])
    got = _line(_sheet(conn, iid), "이 이슈에서 답을 기다리는 결정 카드(화면에서만 답한다): ")
    first, second, third = got.split(" // ")
    assert first.startswith("이 이슈에서 답을 기다리는 결정 카드(화면에서만 답한다): 4건 — 시안 고르기 — 보기: 1) 가 안 2) 나 안 ")
    assert first.endswith(" 권하는 쪽: 2") and "(권장)" not in first and "…" in first
    assert second.startswith("날짜 고르기 — 보기: 1) 오늘 2) 내일 3) 모레") and second.endswith(" 권하는 쪽: 3")
    assert third.startswith("모르는 쪽 — 보기: 1) 예 2) 아니오") and "권하는 쪽" not in third and "넷째 카드" not in got


def _answered(conn, iid, title, answer, at, by="user"):
    did = tracker.add_decision(conn, iid, title=title, body="b", options=["가"])
    tracker.answer_decision(conn, did, answer=answer, by=by, at=at)
    conn.commit()


OTHERS = "다른 이슈에서 이 사람의 답을 기다리는 결정"


def _asked(conn, iid, title="물음"):
    return tracker.add_decision(conn, iid, title=title, body="b", options=["예", "아니오"])


def test_sheet_tells_the_decisions_waiting_in_other_issues(conn):
    iid = new_issue(conn, "이 일")
    _asked(conn, iid)
    assert OTHERS not in _sheet(conn, iid)                      # 이 이슈의 것뿐이면 줄이 없다
    first = new_issue(conn, "다른 일 하나")
    _asked(conn, first)
    _asked(conn, first)
    second = new_issue(conn, "다른 일 둘 " + "길" * 100)
    _asked(conn, second)
    got = _line(_sheet(conn, iid), OTHERS)
    assert got.startswith(OTHERS + "(화면에서만 답한다): 3건 — ")
    assert f"#{first} 다른 일 하나(2건)" in got and f"#{second} 다른 일 둘" in got and "…" in got and "외 " not in got


def test_sheet_caps_the_other_issues_and_skips_the_put_off(conn):
    iid = new_issue(conn, "이 일")
    others = [new_issue(conn, f"다른 일 {k}") for k in range(8)]
    dids = [_asked(conn, o) for o in others]
    tracker.defer_decision(conn, dids[0], True)                 # 밀어 둔 것은 안 센다
    conn.commit()
    got = _line(_sheet(conn, iid), OTHERS)
    assert "7건 — " in got and got.count(" / ") == 5 and got.endswith("외 이슈 2곳") and f"#{others[0]} " not in got


def test_sheet_lists_the_last_eight_things_the_person_decided(conn):
    iid = new_issue(conn, "x")
    for i in range(10):
        _answered(conn, iid, f"결정{i}", f"답{i}", f"2027-01-01T10:{i:02d}:00")
    _answered(conn, iid, "저절로 정해짐", "가", "2027-01-01T11:00:00", by="default-auto")
    got = _line(_sheet(conn, iid), "최근에 이 사람이 정한 것: ")
    assert got.startswith("최근에 이 사람이 정한 것: 01-01 결정9 → 답9 // 01-01 결정8 → 답8 // ")
    assert got.count(" → ") == 8 and "결정1 " not in got and "저절로" not in got
    assert "최근에 이 사람이 정한 것: 없음" in _sheet(conn, new_issue(conn, "y"))


def test_sheet_quotes_the_end_of_the_last_finished_call_only(conn):
    iid = new_issue(conn, "x")
    old = calllog.open_call(conn, iid, "me", "pc")
    calllog.add_line(conn, old, "me", "아주 옛 말")
    calllog.close_call(conn, old, "bye")
    last = calllog.open_call(conn, iid, "me", "pc")
    for i in range(6):
        calllog.add_line(conn, last, "me", f"물음{i} " + "가" * 200)
        calllog.add_line(conn, last, "call", f"대답{i}")
    calllog.close_call(conn, last, "bye")
    now = calllog.open_call(conn, iid, "me", "pc")
    calllog.add_line(conn, now, "me", "지금 하는 통화의 말")
    out = _sheet(conn, iid)
    head = _line(out, "지난 통화(")
    assert re.fullmatch(r"지난 통화\(\d\d-\d\d \d\d:\d\d\)의 끝말:", head)
    past = out.split(head + "\n")[1].split("\n이 통화에서 오간 말:")[0].split("\n")
    assert len(past) == 8 and past[0].startswith("사람: 물음2 ") and past[-1] == "너: 대답5" and len(past[0]) <= 115
    assert "아주 옛 말" not in out and "지금 하는 통화의 말" not in out


def _huge(conn, tmp_path):
    iid = new_issue(conn, "긴 제목 " * 100, body=LEDGER + "본문 " * 10000)
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("답 " * 2500, "2026-12-31T01:00:00Z"))
    for i in range(27):
        _answered(conn, iid, f"정한{i} " + "길" * 100, "답" * 200, f"2027-01-01T10:{i:02d}:00")
    for i in range(3):
        tracker.add_decision(conn, iid, title=f"결정{i} " + "길" * 200, body="b", options=["보" * 300] * 4, default_opt=1)
    old = calllog.open_call(conn, iid, "me", "pc")
    for i in range(8):
        calllog.add_line(conn, old, "me", "옛" * 300)
    calllog.close_call(conn, old, "bye")
    return iid


def test_sheet_keeps_room_for_this_calls_words(conn, tmp_path):
    iid = _huge(conn, tmp_path)
    world = _world(run={"n": 6, "rows": [_row(i, "처" * 90) for i in range(6)]},
                   me={"n": 4, "rows": [_row(i, "내" * 90, "사" * 60) for i in range(4)]})
    lines = [{"who": "me", "text": f"{i}번째 말 " + "가" * 90, "heard": None, "hand": None} for i in range(40)]
    out = _sheet(conn, iid, lines=lines, world=world, now=NOW, name="아르고", missed=2, wait="하는 중", pending=["뜻" * 300])
    fixed, said = out.split("이 통화에서 오간 말:\n")
    assert len(out) <= call_brief.LIMIT == 6000 and call_brief.TALK_MIN == 1500 and call_brief.PAST == 8
    assert len(fixed) <= call_brief.LIMIT - call_brief.TALK_MIN and len(said) >= 1300 and "39번째 말" in said
    assert "아직 안 맡긴 뜻: 뜻뜻" in fixed and "네가 맡은 일은 지금: 하는 중" in fixed and "못 알아들은 말: 2번" in fixed
    assert "지난 통화" not in fixed                          # 가장 먼저 줄인다
    assert len(_line(out, "네가 마지막에 한 말(작업 결과): ")) > 200


def test_sheet_never_says_session_in_its_own_words(conn, tmp_path):
    iid = new_issue(conn, "x")
    assert "세션" not in _sheet(conn, iid)
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("했어요", "2026-12-31T01:00:00Z"))
    for status in ("busy", "idle", "waiting", "shell"):
        reg = [{"sid": SID, "status": status, "status_at": 0, "waiting_for": "", "bg": SID[:8]}]
        out = _sheet(conn, iid, registry=reg, lines=[{"who": "me", "text": "해", "heard": None, "hand": h, "way": w} for h, w in (
            ("hold", None), ("held", None), ("sent", None), ("dropped", None), ("failed", None), ("dropped", "swap"),
            ("sent", "swapsent"), ("sent", "keep"))])
        assert "세션" not in out, status
    assert not any("세션" in w for w in (*call_brief._NOW.values(), *call_brief._HAND.values(), *call_brief._WAY.values()))


def test_sheet_shortens_the_last_call_before_anything_else(conn, tmp_path):
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("답 " * 1000, "2026-12-31T01:00:00Z"))
    for i in range(8):
        _answered(conn, iid, f"정한{i} " + "길" * 100, "답" * 200, f"2027-01-01T10:{i:02d}:00")
    old = calllog.open_call(conn, iid, "me", "pc")
    for i in range(8):
        calllog.add_line(conn, old, "me", f"옛말{i} " + "옛" * 300)
    calllog.close_call(conn, old, "bye")
    world = _world(run={"n": 6, "rows": [_row(100 + i, "처" * 90) for i in range(6)]},
                   me={"n": 4, "rows": [_row(i, "내" * 90, "사" * 60) for i in range(4)]})
    out = _sheet(conn, iid, world=world, now=NOW)
    assert _line(out, "최근에 이 사람이 정한 것: ").count(" → ") == 8 and "#105 " in out
    assert len(_line(out, "네가 마지막에 한 말(작업 결과): ")) > 1400
    assert "옛말7" in out and "옛말0" not in out, "지난 통화만 앞에서부터 덜어 낸다"


def test_sheet_quotes_only_what_was_heard_in_the_last_call(conn):
    iid = new_issue(conn, "x")
    old = calllog.open_call(conn, iid, "me", "pc")
    calllog.set_line(conn, calllog.add_line(conn, old, "call", "앞부분만 들린 대답 뒷부분"), heard=4)
    calllog.set_line(conn, calllog.add_line(conn, old, "call", "하나도 안 들린 대답"), heard=0)
    calllog.close_call(conn, old, "bye")
    out = _sheet(conn, iid)
    assert "너: 앞부분만\n" in out and "뒷부분" not in out and "안 들린" not in out


TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3                      # 글자 그대로 적으면 이 파일이 비밀값 검사에 걸린다


def _with_secrets(conn, tmp_path):
    """상태 한 장이 남의 글을 읽는 자리마다 비밀값 한 줄과 평범한 한 줄."""
    def both(mark):
        return f"{mark} 남는다\ntoken={TOKEN}"

    iid = new_issue(conn, both("제목줄"), body=both("본문줄") + "\n" + LEDGER.replace("화면을 켜 둔 통화", f"token={TOKEN}"))
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, (both("답줄"), "2026-12-31T01:00:00Z"))
    _answered(conn, iid, both("정한제목"), both("정한답"), "2027-01-01T10:00:00")
    tracker.add_decision(conn, iid, title=both("카드제목"), body="b", options=[both("카드보기")])
    old = calllog.open_call(conn, iid, "me", "pc")
    calllog.add_line(conn, old, "me", "지난사람말 남는다")             # 사람 말은 한 줄로 이어 읽어, 비밀값이 든 줄은 줄째 빠진다
    calllog.add_line(conn, old, "me", f"token={TOKEN}")
    calllog.add_line(conn, old, "call", both("지난대답"))
    calllog.close_call(conn, old, "bye")
    world = _world(run={"n": 1, "rows": [_row(7, both("묶음제목"), "f")]}, me={"n": 1, "rows": [_row(8, "내 일", both("묶음사실"))]})
    return iid, world


_MARKS = ("제목줄", "본문줄", "답줄", "정한제목", "정한답", "카드제목", "카드보기", "지난사람말", "지난대답", "묶음제목", "묶음사실")


def test_sheet_drops_lines_that_look_like_secrets_wherever_they_come_from(conn, tmp_path):
    iid, world = _with_secrets(conn, tmp_path)
    out = _sheet(conn, iid, world=world, now=NOW)
    assert TOKEN[:12] not in out and "ghp" not in out and "token=" not in out
    for mark in _MARKS:
        assert f"{mark} 남는다" in out, mark
    assert "사람: \n" not in out


def test_sheet_sends_no_tracker_text_when_the_rules_cannot_be_read(conn, tmp_path, monkeypatch):
    iid, world = _with_secrets(conn, tmp_path)
    monkeypatch.setattr(secretgate, "_rules", lambda: None)
    out = _sheet(conn, iid, lines=[{"who": "me", "text": "지금 한 말"}], world=world, now=NOW)
    assert "ghp" not in out and "못 읽었다" in out and "사람: 지금 한 말" in out
    for mark in _MARKS:
        assert mark not in out, mark


def test_a_secret_cut_in_the_middle_by_the_size_limit_does_not_survive(conn, tmp_path):
    """크기로 자른 끝에 비밀값이 걸리면 잘린 값은 꼴에 안 맞는다 — 줄은 끝까지 걸러야 한다."""
    iid = new_issue(conn, "x", body="가" * 1480 + f" token={TOKEN}")          # 본문은 500자의 세 배까지만 본다
    assert "ghp" not in _sheet(conn, iid)
    assert call_brief._safe("가" * 20 + f" token={TOKEN}", 12) == ""


def test_session_done_drops_a_secret_line_from_the_result(conn, tmp_path):
    """들려줄 결과도 모델로 간다 — 상태 한 장과 같은 거르개를 거친다."""
    iid = new_issue(conn, "x")
    _session(conn, iid, SID)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"))
    seen, _ = call_brief.session_done(conn, iid, None)
    _transcript(tmp_path, SID, ("옛 답", "2026-12-31T01:00:00Z"), (f"열쇠를 바꿨습니다.\ntoken={TOKEN}\n시험이 통과했습니다.", "2026-12-31T01:05:00Z"))
    _, text = call_brief.session_done(conn, iid, seen)
    assert TOKEN not in text and "열쇠를 바꿨습니다." in text and "시험이 통과했습니다." in text
