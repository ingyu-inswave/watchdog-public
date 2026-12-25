"""새 세션으로 넘어가기(이슈 #20300) — 관제소가 기록으로 짓는 인계문과 `bin/session-tail`."""
import json
import os
import re
import subprocess
import sys

import pytest

import config
import forcerelay
import prompt_pieces
import talk
import tracker
from test_talk_box_handoff import _save, repo  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _user(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def _asst(*blocks, **kw):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}, **kw}


def _text(t):
    return {"type": "text", "text": t}


def test_last_texts_filters_like_talk():
    rows = [
        _user("사람 글 첫 줄\n둘째 줄<system-reminder>숨길 것</system-reminder>"),
        _asst(_text("세션 글\n  들여 쓴 줄"), {"type": "tool_use", "name": "Bash", "input": {}}),
        {"type": "user", "toolUseResult": {"stdout": "x"},
         "message": {"content": [{"type": "text", "text": "도구 결과"}]}},
        _asst(_text("곁가지 글"), isSidechain=True),
        _user([_text(talk._SKILL_BODY + " /x\n스킬 본문")]),
        _user([_text("<system-reminder>리마인더만</system-reminder>")]),
        {"type": "system", "content": "시스템"},
    ]
    got = forcerelay.last_texts(rows)
    assert got == [("user", "사람 글 첫 줄\n둘째 줄"), ("assistant", "세션 글\n  들여 쓴 줄")]


def test_last_texts_caps():
    rows = [_asst(_text(f"{i:02d}" + "가" * 700)) for i in range(15)]
    got = forcerelay.last_texts(rows)
    assert len(got) == forcerelay.LAST_TEXTS == 12
    assert got[0][1].startswith("03") and got[-1][1].startswith("14")
    assert all(len(t) == forcerelay.TEXT_EACH == 600 for _r, t in got)


def _facts(**over):
    f = {"iid": 777, "n": 6, "sid8": "aaaaaaaa", "busy": True,
         "directive": "지시 첫 줄\n지시 둘째 줄", "directive_at": "2026-12-11T09:12:00",
         "handoff": "/wt/i777-x/HANDOFF.md", "cwd": "/wt/i777-x", "branch": "worktree-i777-x",
         "dirty": [f" M file{i}.py" for i in range(25)], "decisions": ["판 2 를 먼저 할까"],
         "logs": ["- 2026-12-11 [인계] 기록 줄 하나", "- 2026-12-10 기록 줄 둘"],
         "texts": [("user", "사람이 한 말"), ("assistant", "세션이 한 말")],
         "transcript": "/p/x/" + SID + ".jsonl", "more": "{wd_bin}/session-tail " + SID + " --n 40"}
    f.update(over)
    return f


def _heads(text):
    return [ln for ln in text.splitlines() if ln.startswith("#")]


def test_brief_order_and_head():
    text, _parts = forcerelay.build_brief(_facts(), first_msg=True)
    assert _heads(text) == [
        "# #777 강제 이어달리기 — 6회차(aaaaaaaa)를 사람이 끄고 7회차로 넘겼다",
        "## 이번 회차 지시", "## HANDOFF.md", "## 작업 폴더", "## 열린 결정", "## 이슈 기록",
        "## 6회차 마지막 글", "## 더 읽기"]
    assert "옛 세션 aaaaaaaa 은 일하는 중에 끊겼고 인계문을 쓰지 않았다" in text
    assert forcerelay.FIRST_SOON in text
    assert "/wt/i777-x/HANDOFF.md" in text and "먼저 읽어라" in text
    assert "커밋 안 한 파일 25개" in text and " M file19.py" in text and " M file20.py" not in text
    assert "판 2 를 먼저 할까" in text and "기록 줄 둘" in text
    idle, _ = forcerelay.build_brief(_facts(busy=False, handoff=""), first_msg=False)
    assert "쉬는 중에 끊겼고" in idle and forcerelay.FIRST_SOON not in idle
    assert "## HANDOFF.md\n없음" in idle
    long, _ = forcerelay.build_brief(_facts(directive="가" * 5000, texts=[]), first_msg=False)
    assert "가" * forcerelay.DIRECTIVE_MAX in long and "가" * (forcerelay.DIRECTIVE_MAX + 1) not in long


def test_brief_cuts_from_the_bottom():
    texts = [("assistant" if i % 2 else "user", f"<{i:02d}>" + "나" * 700) for i in range(12)]
    f = _facts(texts=forcerelay.last_texts([_asst(_text(t)) for _r, t in texts]), directive="다" * 2000)
    text, _ = forcerelay.build_brief(f, first_msg=False)
    assert len(text) <= forcerelay.BRIEF_MAX
    assert "## 더 읽기" in text and f["transcript"] in text and f["more"] in text
    assert "<11>" in text and "<00>" not in text
    assert "다" * 2000 in text                  # 지시는 마지막에야 자른다 — 글을 빼서 들어갔다


def test_brief_cuts_reach_the_directive_last():
    f = _facts(texts=[("user", "말" * 600)] * 12, logs=["- 줄 " + "기" * 300] * 10,
               decisions=["결" * 300] * 10, dirty=["파" * 300] * 20, directive="다" * 2000,
               handoff="/h/" + "경" * 6000)
    text, parts = forcerelay.build_brief(f, first_msg=False)
    assert len(text) <= forcerelay.BRIEF_MAX
    assert "## 더 읽기" in text and f["handoff"] in text
    assert "말" * 600 not in text and "기" * 300 not in text and "결" * 300 not in text
    assert "다" * 2000 not in text and "다" * 100 in text
    assert "자리가 모자라 뒤" in text and "자를 잘랐다" in text


def test_brief_says_when_directive_hits_its_cap():
    """지시가 `DIRECTIVE_MAX` 를 넘어 잘리면 합계 자르기와 같은 꼴의 알림 줄이 붙는다(작업 1·2 리뷰 Minor 2)."""
    text, _ = forcerelay.build_brief(_facts(directive="가" * 5000, texts=[]), first_msg=False)
    assert f"{forcerelay.DIRECTIVE_MAX}자 상한이라 뒤 3000자를 잘랐다 — 전문은 이슈 기록의 앞 `[잔여 본문]`" in text
    fit, _ = forcerelay.build_brief(_facts(directive="가" * forcerelay.DIRECTIVE_MAX, texts=[]), first_msg=False)
    assert "잘랐다" not in fit
    both, _ = forcerelay.build_brief(_facts(directive="뷁" * 5000, texts=[("user", "말" * 600)] * 12,
                                            logs=["- 줄 " + "기" * 300] * 10, decisions=["결" * 300] * 10,
                                            dirty=["파" * 300] * 20, handoff="/h/" + "경" * 6000), first_msg=False)
    assert len(both) <= forcerelay.BRIEF_MAX
    kept = both.count("뷁")
    assert f"자리가 모자라 뒤 {5000 - kept}자를 잘랐다" in both     # 두 자르기가 겹치면 원문 대비 뺀 수 한 줄


def test_brief_uses_placeholder_not_paths():
    text, _ = forcerelay.build_brief(_facts(), first_msg=False)
    assert "{wd_bin}/session-tail " + SID in text
    for p in {config.WD_DIR, config.DEPLOY_DIR, config.CLI_BIN, ROOT} - {""}:
        assert p not in text
    assert prompt_pieces.fill_machine(text)       # 남는 자리표시자가 없다


def test_brief_protects_human_text():
    f = _facts(directive="지시에 {wd_dir} 글자", texts=[("user", "글에 {wd_bin} 글자")],
               logs=["- 2026-12-11 기록에 {wd_ctx} 글자"], decisions=["결정 {wd_dir}"], dirty=[" M {wd_dir}.py"])
    filled = prompt_pieces.fill_machine(forcerelay.build_brief(f, first_msg=False)[0])
    for s in ("지시에 {wd_dir} 글자", "글에 {wd_bin} 글자", "기록에 {wd_ctx} 글자", "결정 {wd_dir}", " M {wd_dir}.py"):
        assert s in filled


def test_parts_rows():
    text, parts = forcerelay.build_brief(_facts(), first_msg=True)
    assert [p[0] for p in parts] == ["이번 회차 지시", "HANDOFF.md", "작업 폴더", "열린 결정", "이슈 기록",
                                     "6회차 마지막 글", "옛 대화 기록", "새 세션에 줄 말"]
    assert parts[-1][2] is None
    counted = sum(p[2] for p in parts[:-1])
    assert 0 < counted <= len(text)
    assert parts[0][1] == "이슈 기록 [잔여 본문] 09:12"
    assert parts[2][1].endswith("커밋 안 한 파일 25개")
    _t, none = forcerelay.build_brief(_facts(directive="", directive_at="", handoff="", decisions=[]), first_msg=False)
    assert none[0][1] == "없음" and none[1][1] == "없음" and none[3][1] == "없음"
    assert none[-1][1] == "없음" and parts[-1][1] == "글 칸의 글"


def test_an_api_session_does_not_get_the_state_of_the_original_repository(conn):
    """상자의 세션은 클론에서 일한다. 원래 저장소에 있는 남의 브랜치와 고친 파일을 옛 세션의 것으로 적지 않는다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID, "aaaaaaaa", origin="launch")
    asked = []

    def git(cwd, args):
        asked.append(args)
        return "someone-else\n" if args[0] == "rev-parse" else " M theirs.py\n"
    old = {"bg": "aaaaaaaa", "sid": SID, "status": "idle", "busy": False, "cwd": "/repo", "sock": ""}

    def brief():
        f = forcerelay.gather(conn, iid, old, tail=lambda p: [], path_for=lambda sid: None, git=git, handoff=lambda i: "", current=lambda i: None)
        return forcerelay.build_brief(f, first_msg=False)
    text, parts = brief()                       # Claude 세션의 글은 그대로다
    assert "## 작업 폴더\n/repo · someone-else — 커밋 안 한 파일 1개\n M theirs.py\n" in text and parts[2][1] == "/repo · 커밋 안 한 파일 1개"
    asked.clear()
    tracker.bg_launch_add(conn, "aaaaaaaa", via="x", driver="api")
    conn.execute("UPDATE bg_launch SET driver='api' WHERE bg_id='aaaaaaaa'")
    text, parts = brief()
    assert asked == [] and "someone-else" not in text and "theirs.py" not in text and "커밋 안 한 파일" not in text + parts[2][1]
    assert "/repo 저장소의 `api/aaaaaaaa/<브랜치>`" in text and "옛 상자에만" in text and "api/aaaaaaaa/" in parts[2][1]


@pytest.fixture
def boxed(conn, repo):  # noqa: F811
    """이슈에 붙은 API 세션 하나와, 원래 저장소에 있는 남의 `HANDOFF.md`(같은 이슈 번호의 워크트리)."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID, "aaaaaaaa", origin="launch")
    tracker.bg_launch_add(conn, "aaaaaaaa", via="x", driver="api")
    conn.execute("UPDATE bg_launch SET driver='api' WHERE bg_id='aaaaaaaa'")
    conn.commit()
    other = repo / ".claude" / "worktrees" / f"i{iid}-x" / "HANDOFF.md"
    other.parent.mkdir(parents=True)
    other.write_text("남의 인계문")

    def brief():
        f = forcerelay.gather(conn, iid, {"bg": "aaaaaaaa", "sid": SID, "busy": False, "cwd": str(repo)}, tail=lambda p: [], path_for=lambda sid: None)
        return forcerelay.build_brief(f, first_msg=False)
    brief.other = str(other)
    return brief


def _hand(text):
    return text.split("## HANDOFF.md\n")[1].split("\n\n## 작업 폴더")[0]


def test_an_api_session_hands_over_the_handoff_it_saved(boxed, repo):  # noqa: F811
    """새 상자는 그 ref 를 못 본다. 이름만 적지 않고 글을 싣는다. 원래 저장소의 워크트리에 있는 것은 다른 사람의 것이다."""
    text, parts = boxed()
    assert _hand(text) == "옛 세션이 저장한 인계문이 없다" and parts[1] == ("HANDOFF.md", "없음", 0)
    assert boxed.other not in text and "남의 인계문" not in text
    _save(repo, "aaaaaaaa", "옛 판", at=50)
    _save(repo, "aaaaaaaa", "# 이을 일\n{wd_bin} 은 글자다", at=90, branch="i1-x")
    _save(repo, "bbbbbbbb", "다른 세션의 판", at=99)
    text, parts = boxed()
    assert "# 이을 일\n{{wd_bin}} 은 글자다" in _hand(text) and "`i1-x`" in _hand(text) and "먼저 읽어라" in _hand(text)
    assert "잘랐다" not in _hand(text)
    assert "옛 판" not in text and "다른 세션의 판" not in text and boxed.other not in text
    assert "i1-x" in parts[1][1] and parts[1][2] > 0
    assert prompt_pieces.fill_machine(text).count("{wd_bin} 은 글자다") == 1


@pytest.mark.parametrize("name", ["claude", "api"])
@pytest.mark.parametrize("old", ["claude", "api"])
def test_the_old_chat_is_offered_only_to_a_session_that_can_open_it(conn, boxed, monkeypatch, name, old):  # noqa: F811
    """새 세션이 어디서 도는지로 가른다. 옛 세션이 API 여도 Claude 로 넘기면 이 머신의 기록을 읽을 수 있다."""
    monkeypatch.setattr(forcerelay.driver, "pick", lambda conn=None: name)
    if old == "claude":
        conn.execute("UPDATE bg_launch SET driver='' WHERE bg_id='aaaaaaaa'")
        conn.commit()
    text, parts = boxed()
    more, told = text.split("## 더 읽기\n")[1], dict((p[0], p[1]) for p in parts)["옛 대화 기록"]
    assert ("session-tail" in more, "결정 카드로 묻는다" in more) == ((True, False) if name == "claude" else (False, True))
    assert told == ("경로와 더 읽는 명령" if name == "claude" else "새 세션이 못 연다")


def test_held_texts_point_at_the_old_chat_only_when_it_opens(boxed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forcerelay, "last_texts", lambda *a, **k: [])
    f = {"iid": 1, "n": 1, "texts_held": True, "box": "api/aaaaaaaa/"}
    held = {to: forcerelay.build_brief({**_facts(), **f, "texts": [], "to_box": to}, first_msg=False)[0] for to in (True, False)}
    assert "더 읽기」의 옛 대화 기록을 읽어라" in held[False] and "더 읽기」의" not in held[True]


def test_a_huge_saved_handoff_still_leaves_room_in_the_brief(boxed, repo):  # noqa: F811
    """가림이 글을 늘려도 인계문 합계의 상한을 지키고, 잘랐다고 말한다."""
    _save(repo, "aaaaaaaa", "{wd_a}" * 50_000, at=50)
    text, _parts = boxed()
    assert len(text) <= forcerelay.BRIEF_MAX and "300,000바이트" in _hand(text) and "잘랐다" in _hand(text)
    assert "## 더 읽기" in text and "`api/aaaaaaaa/<브랜치>`" in text


def test_a_claude_session_still_points_at_the_worktree_file(conn, boxed, repo):  # noqa: F811
    _save(repo, "aaaaaaaa", "상자의 판", at=50)
    conn.execute("UPDATE bg_launch SET driver='' WHERE bg_id='aaaaaaaa'")
    conn.commit()
    text, parts = boxed()
    assert _hand(text) == f"{boxed.other} — 먼저 읽어라" and parts[1][:2] == ("HANDOFF.md", boxed.other)
    assert "origin/" not in text and "상자" not in text


def test_a_handoff_from_before_the_chat_became_an_issue_stays_out(boxed, repo, monkeypatch):  # noqa: F811
    """대화였던 팀 번호의 인계문은 팀 기록으로 간다. 이슈로 바꾸기 전에 저장한 것은 싣지 않는다."""
    import plainchat
    import talk_data as tk
    _save(repo, "aaaaaaaa", "바꾸기 전의 글", at=50)
    monkeypatch.setattr(plainchat, "team_since", lambda conn, iid: tk.loc(100)[:19])
    assert "바꾸기 전의 글" not in boxed()[0]
    _save(repo, "aaaaaaaa", "바꾼 뒤의 글", at=150)
    assert "바꾼 뒤의 글" in boxed()[0]


def test_gather_reads_sources(conn, tmp_path):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", "zzzzzzzz-1111-4222-8333-944455556666", "zzzzzzzz", origin="launch")
    tracker.add_session(conn, iid, "lbl", SID, "aaaaaaaa", origin="launch")
    tracker.add_log(conn, iid, "[대화] 걸러질 대화 줄")
    tracker.add_log(conn, iid, "보통 기록 줄\n둘째 줄")
    tracker.add_log(conn, iid, "[잔여 본문] 이번 회차 지시 원문")
    lid = conn.execute("SELECT MAX(id) FROM issue_log").fetchone()[0]
    tracker.add_decision(conn, iid, title="열린 결정 제목", body="본문")
    tracker.add_decision(conn, iid, title="답한 결정", body="본문")
    conn.execute("UPDATE issue_decision SET state='answered' WHERE title='답한 결정'")
    conn.commit()
    calls = []

    def git(cwd, args):
        calls.append((cwd, tuple(args)))
        return "worktree-i1\n" if args[0] == "rev-parse" else " M a.py\n?? b.py\n"

    old = {"bg": "aaaaaaaa", "sid": SID, "status": "busy", "busy": True, "cwd": "/wt/i1", "sock": ""}
    rows = [_user("사람 말"), _asst(_text("세션 말"))]
    f = forcerelay.gather(conn, iid, old, tail=lambda p: rows if p == "/p/t.jsonl" else [],
                          path_for=lambda sid: "/p/t.jsonl" if sid == SID else None, git=git,
                          handoff=lambda i: "/wt/i1/HANDOFF.md",
                          current=lambda i: {"id": lid, "body": "이번 회차 지시 원문"})
    assert (f["iid"], f["sid8"], f["busy"], f["n"]) == (iid, "aaaaaaaa", True, 2)
    at = conn.execute("SELECT at FROM issue_log WHERE id=?", (lid,)).fetchone()[0]
    assert f["directive"] == "이번 회차 지시 원문" and f["directive_at"] == at
    assert (f["handoff"], f["cwd"], f["branch"]) == ("/wt/i1/HANDOFF.md", "/wt/i1", "worktree-i1")
    assert f["dirty"] == [" M a.py", "?? b.py"]
    assert f["decisions"] == ["열린 결정 제목"]
    assert not any("[대화]" in ln for ln in f["logs"])
    assert any("보통 기록 줄 둘째 줄" in ln for ln in f["logs"])
    assert any("[잔여 본문]" in ln and "이번 회차 지시 원문" not in ln for ln in f["logs"])
    assert f["texts"] == [("user", "사람 말"), ("assistant", "세션 말")]
    assert f["transcript"] == "/p/t.jsonl"
    assert f["more"] == "{wd_bin}/session-tail " + SID + " --n 40"
    assert all(c[0] == "/wt/i1" for c in calls)

    def bad(cwd, args):
        raise OSError("git 없음")
    f2 = forcerelay.gather(conn, iid, old, tail=lambda p: [], path_for=lambda sid: None, git=bad,
                           handoff=lambda i: "", current=lambda i: None)
    assert f2["dirty"] == [] and f2["branch"] == "" and f2["texts"] == [] and f2["transcript"] == ""
    assert f2["directive"] == "" and f2["directive_at"] == ""


def test_session_tail_cli(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    rows = [dict(_user("첫째"), timestamp="2026-12-11T00:01:00Z"),
            dict(_asst(_text("둘째\n줄")), timestamp="2026-12-11T00:02:00Z"),
            dict(_user("셋째"), timestamp="2026-12-11T00:03:00Z")]
    (proj / f"{SID}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                                       encoding="utf-8")
    env = dict(os.environ, WATCHDOG_CLAUDE_PROJECTS=str(tmp_path))
    r = subprocess.run([sys.executable, "bin/session-tail", SID, "--n", "2"], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "첫째" not in r.stdout and "둘째\n줄" in r.stdout and "셋째" in r.stdout
    assert re.search(r"\[세션 \d\d:\d\d\] 둘째", r.stdout) and re.search(r"\[사람 \d\d:\d\d\] 셋째", r.stdout)
    r2 = subprocess.run([sys.executable, "bin/session-tail", SID, "--n", "1", "--before", "1"], cwd=ROOT, env=env,
                        capture_output=True, text=True, timeout=30)
    assert "둘째" in r2.stdout and "셋째" not in r2.stdout
    r3 = subprocess.run([sys.executable, "bin/session-tail", "bbbbbbbb-0000-4000-8000-000000000000"], cwd=ROOT,
                        env=env, capture_output=True, text=True, timeout=30)
    assert r3.returncode == 1 and len(r3.stdout.strip().splitlines() + r3.stderr.strip().splitlines()) == 1
