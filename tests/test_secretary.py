"""조수(이슈 #20111) — 발사문(`secretary.build_prompt`), 꼬리 갈래, 어느 발사 길이든 같은 것(발사문·꼬리·살려 둠),
하나만 뜨는 시작(`secretary.start`)과 세 입구(API·화면·CLI).

시작 시험의 발사는 사람 발사 알맹이(`issues._launch_core`)의 대역이거나, 그 안의 `dispatch.run_claude` 를 루트 conftest 의
스텁(`backgrounded · deadbeef`)이 받는다 — 진짜 세션은 띄우지 않는다."""
import importlib.machinery
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import batch
import config
import console
import dispatch
import helpers
import issues
import launchgate
import preflight
import prompt_pieces
import repos
import secretary
import secretary_ledger
import sessguard
import sessionchat
import sessionchat_data as sd
import sessionwake
import talkflow
import team_fixture
import teamrange
import tracker
import transcript
import transcript_data as td
from helpers import LiveConsole

GUIDE_HEAD = "## 이 세션은 관제소의 조수다"
TAIL_HEAD = "## 세대를 이어 가는 법 (조수)"
ASK = "로그 정리해 줘"
BG = "0a1b2c3d"


def _body(*rows):
    table = "\n".join([secretary_ledger.EMPTY, *rows])
    return f"머리글\n\n{secretary_ledger.BEGIN}\n{secretary_ledger.HEAD}\n\n{table}\n{secretary_ledger.END}\n"


def _issue(conn, *, tags=None, ask=ASK, body=None, key=repos.NO_REPO):
    """조수 이슈 한 행 — 열쇠는 태그 `조수` + `repo:<key>`(시작 시험의 `places` 에서 기본 열쇠는 「저장소 없음」이다)."""
    if body is None:
        body = _body(f"| 12-08 17:36 | {ask} | 진행 | — | 남은 두 곳을 본다 |")
    if tags is None:
        tags = repos.with_tag(secretary_ledger.TAG, key)
    return tracker.get(conn, tracker.create(conn, secretary.title_for(conn, key), body=body, tags=tags, size="S"))


@pytest.fixture
def launched(monkeypatch):
    """발사 대역 — 받은 발사문을 쌓는다."""
    got = []

    def run_claude(prompt, seq, **kw):
        got.append(prompt)
        return f"subexec-{seq}", 0, f"backgrounded · {BG} · x"
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    return got


OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1, "perm_mode": "", "mode": "do"}


def _core(conn, row, prompt=None, **opts):
    prompt = issues.session_prompt(row, "do") if prompt is None else prompt
    res = issues._launch_core(conn, row["id"], row, {**OPTS, **opts}, prompt)
    assert res.kind == "ok", res
    return res


def _auto(conn, row, **kw):
    line = issues._auto_launch(conn, row["id"], {}, auto_next=False, **kw)
    assert line.startswith(f"launched · {BG}"), line
    return line


def _keep(conn, iid):
    return [r["keep"] for r in conn.execute("SELECT keep FROM issue_session WHERE issue_id=?", (iid,))]


# ── 발사문 ──────────────────────────────────────────────────────────────


def test_prompt_carries_guide_ledger_and_generation(conn):
    row = _issue(conn)
    tracker.add_log(conn, row["id"], "사람이 남긴 줄")
    text = secretary.build_prompt(conn, row, gen=3)
    assert text.startswith(f"관제소 이슈 #{row['id']} 「{row['title']}」 — 조수 3세대.\n")
    at = [text.index(s) for s in (GUIDE_HEAD, f"\n{secretary_ledger.HEAD}\n", ASK, "사람이 남긴 줄")]
    assert at == sorted(at)                                     # 지침, 원장, 최근 기록 차례
    assert "머리글" not in text and secretary_ledger.BEGIN not in text


def test_prompt_without_ledger_section_shows_empty_table(conn):
    text = secretary.build_prompt(conn, _issue(conn, body="구획 없는 본문"), gen=1)
    assert f"{secretary_ledger.HEAD}\n\n{secretary_ledger.EMPTY}\n" in text


def test_prompt_reads_the_ledger_as_it_is_now(conn):
    """부른 쪽이 행을 읽은 뒤 앞 세대가 원장을 고쳤으면 고친 원장이 실린다."""
    row = _issue(conn)
    tracker.update(conn, row["id"], body=_body("| 12-08 18:00 | 방금 고친 요청 | 끝 | — | — |"))
    text = secretary.build_prompt(conn, row, gen=2)
    assert "방금 고친 요청" in text and ASK not in text


def test_handed_prompt_says_already_handed(conn):
    row = _issue(conn)
    said = "교체는 앞 세대(abcd1234)가 이미 했다"
    text = secretary.build_prompt(conn, row, gen=2, handed="abcd1234")
    assert said in text and text.index(said) < text.index(GUIDE_HEAD)
    assert "이미 했다" not in secretary.build_prompt(conn, row, gen=2)


def test_ledger_text_is_not_filled(conn):
    """원장과 기록의 `{wd_bin}` 은 사람 글이라 글자 그대로고, 지침의 자리표시만 채워진다. `\\|` 도 그대로다."""
    row = _issue(conn, ask=r"`{wd_bin}/x \| {{issue}}` 가 안 된다")
    tracker.add_log(conn, row["id"], "기록 속 {wd_dir} 글자")
    built = secretary.build_prompt(conn, row, gen=1)
    text = prompt_pieces.fill_machine(built)
    assert r"`{wd_bin}/x \| {{issue}}` 가 안 된다" in text and "기록 속 {wd_dir} 글자" in text
    guide = text[:text.index(f"\n{secretary_ledger.HEAD}\n")]
    assert "{wd_" not in guide and "{{issue}}" not in guide
    assert f"{prompt_pieces.paths()['wd_bin']}/secretary-ledger {row['id']} --file" in guide


def test_guide_commands_exist_and_only_known_placeholders():
    """지침이 부르라는 명령이 `bin/` 에 있고, 자리표시는 채워지는 것뿐이다."""
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        guide = f.read()
    assert set(re.findall(r"\{+\w+\}+", guide)) == {"{{issue}}", "{wd_bin}", "{wd_ctx}"}
    root = os.path.dirname(os.path.dirname(secretary.TEMPLATE))
    cmds = set(re.findall(r"\{wd_bin\}/([\w-]+)", guide))
    assert cmds >= {"secretary-ledger", "issue-new", "issue-launch", "issue-ask", "issue-log", "notify"}
    assert [c for c in sorted(cmds) if not os.access(os.path.join(root, "bin", c), os.X_OK)] == []


def test_guide_ledger_example_passes_the_parser():
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        table = re.search(r"```\n(\| 받은 때.*?)```", f.read(), re.S).group(1)
    rows, errs = secretary_ledger.validate(table)
    assert errs == [] and {r.state for r in rows} == set(secretary_ledger.STATES)


def test_generation_counts_session_rows(conn):
    iid = _issue(conn)["id"]
    assert secretary.generation(conn, iid) == 1
    tracker.add_session(conn, iid, "a", "", "aaaaaaaa")
    tracker.add_session(conn, iid, "b", "", "bbbbbbbb")
    assert secretary.generation(conn, iid) == 3


# ── 어느 발사 길이든 ────────────────────────────────────────────────────


def test_every_launch_path_gets_secretary_prompt(conn):
    row = _issue(conn)
    tracker.add_session(conn, row["id"], "a", "", "aaaaaaaa")
    for text in (issues.session_prompt(row), issues.session_prompt(row, "do"),
                 issues.session_prompt(row, "design"), issues.session_prompt(row, "probe")):
        assert GUIDE_HEAD in text and "조수 2세대" in text
        assert "issue-report" not in text and "issue-close" not in text
    other = _issue(conn, tags="조수실")                       # 태그 전체가 같아야 조수 이슈다
    assert GUIDE_HEAD not in issues.session_prompt(other) and "issue-report" in issues.session_prompt(other)


def test_secretary_tail():
    tail = issues.followup_block(77, 90, False, mode="secretary")
    assert tail.startswith(f"\n\n{TAIL_HEAD}\n")
    for s in ("handoff-relay --ledger 77", "{wd_bin}/issue-new ", "{wd_bin}/issue-launch ", "{wd_bin}/issue-ask 77 ",
              "merge-request 를 부르지 마라", "이 이슈를 닫지 마라"):
        assert s in tail, s
    for s in ("HANDOFF.md", "## 예산", "90%", "issue-report", "## 판 밖 발견"):
        assert s not in tail, s
    # 사람이 plan 이나 다음 판이 있는 채로 띄워도 같은 꼬리다
    assert issues.followup_block(77, 90, False, mode="secretary", perm_mode="plan", next_pan=80, scope="## 합격선\nx") == tail


def test_both_launch_cores_use_secretary_prompt_and_tail(conn, launched):
    for go in (_core, _auto):
        row = _issue(conn)
        go(conn, row)
        text = launched.pop()
        assert GUIDE_HEAD in text and text.count(TAIL_HEAD) == 1
        assert "## 이 판을 끝내는 법" not in text and "## 예산" not in text
        prompt_pieces.fill_machine(text)                        # 실행기가 거절할 자리표시가 남지 않았다
    for mode in ("probe", "design"):                            # 사람이 방향을 골라 띄워도 조수 꼬리다
        _core(conn, _issue(conn), mode=mode)
        assert TAIL_HEAD in launched.pop()


def test_secretary_keeps_its_own_cut_line(conn, monkeypatch):
    """조수는 발사 옵션(90%)이나 설정값과 상관없이 25만에서 바꾼다(이슈 #20692). 보통 이슈는 발사의 상한 그대로다."""
    got = []

    def run_claude(prompt, seq, **kw):
        got.append(kw["ctx_max"])
        return f"subexec-{seq}", 0, f"backgrounded · {BG} · x"
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    for go in (_core, _auto):
        go(conn, _issue(conn))
    assert got == [secretary.CUT_PCT] * 2 and secretary.CUT_PCT == 25
    assert "맥락이 250K 토큰을 넘었을 때" in open(secretary.TEMPLATE, encoding="utf-8").read()      # 지침과 같은 값
    got.clear()
    row = tracker.get(conn, tracker.create(conn, "보통 이슈", size="S"))
    _core(conn, row, ctx_max=40)
    assert got == [40]


def test_issue_screen_launch_is_a_secretary(conn, launched):
    """이슈 화면 「띄우기」(손대지 않은 발사문 칸) — 세션이 하나 있던 이슈면 2세대다."""
    row = _issue(conn)
    tracker.add_session(conn, row["id"], "a", "", "aaaaaaaa")
    shown = prompt_pieces.fill_machine(issues.session_prompt(row))
    _code, page, loc = issues.handle_session_launch(row["id"], {"prompt": [shown], "pf_force": ["1"], "mode": ["probe"]})
    assert loc and not page, page
    assert "조수 2세대" in launched[0] and launched[0].count(TAIL_HEAD) == 1
    assert sorted(_keep(conn, row["id"])) == [0, 1]             # 새 세대만 켠다


def test_edited_prompt_is_kept_but_tail_is_secretary(conn, launched):
    _core(conn, _issue(conn), prompt="사람이 고친 발사문")
    _auto(conn, _issue(conn), prompt_override="사람이 고친 발사문")
    for text in launched:
        assert text.startswith(f"사람이 고친 발사문\n\n{TAIL_HEAD}\n") and GUIDE_HEAD not in text


@pytest.mark.parametrize("go", [_core, _auto])
def test_both_launch_cores_keep(conn, launched, go):
    sec, plain = _issue(conn), _issue(conn, tags="기술지원")
    go(conn, sec)
    go(conn, plain)
    assert (_keep(conn, sec["id"]), _keep(conn, plain["id"])) == ([1], [0])
    assert TAIL_HEAD in launched[0] and TAIL_HEAD not in launched[1]


@pytest.mark.parametrize("go", [_core, _auto])
def test_keep_failure_is_logged_not_raised(conn, launched, monkeypatch, go):
    """세션은 이미 떴다 — 살려 둠을 못 켜도 발사는 성공이고 까닭이 이슈 기록에 남는다."""
    def broken(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "_keep_session", broken)
    row = _issue(conn)
    go(conn, row)
    assert f"[조수] 세션 {BG} 의 살려 둠을 켜지 못했다 — database is locked" in [
        e["text"] for e in tracker.logs(conn, row["id"])]


def test_keep_if_secretary_answers_whether_it_kept(conn):
    sec, plain = _issue(conn), _issue(conn, tags="")
    for row in (sec, plain):
        tracker.add_session(conn, row["id"], "a", "", BG)
    assert issues.keep_if_secretary(conn, sec["id"], sec, BG) is True
    assert issues.keep_if_secretary(conn, sec["id"], sec, BG) is True            # 두 번 켜도 같다
    assert issues.keep_if_secretary(conn, sec["id"], sec, "ffffffff") is False   # 기록에 없는 세션
    assert issues.keep_if_secretary(conn, plain["id"], plain, BG) is False
    assert (_keep(conn, sec["id"]), _keep(conn, plain["id"])) == ([1], [0])



# ── 다른 이슈·옛 세대와 닿는 자리 ───────────────────────────────────────


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def test_followups_do_not_become_secretaries(conn):
    """후속이 태그를 물려받으면 둘째 조수가 뜬다 — 다른 태그(`관제소`)는 물려받는다."""
    sec = _issue(conn, tags=f"{secretary_ledger.TAG},관제소")
    by_split = issues._spawn_child(conn, sec, "쪼갠 판")
    issues.handle_followup(sec["id"], {"title": ["화면 후속"], "size": ["S"]})
    by_form = conn.execute("SELECT id FROM issue WHERE title='화면 후속'").fetchone()["id"]
    for iid in (by_split, by_form):
        assert secretary_ledger.TAG not in _tags(conn, iid) and "관제소" in _tags(conn, iid), iid
    assert secretary_ledger.TAG in _tags(conn, sec["id"])


@pytest.mark.parametrize("kw", [{}, {"outside": "판 밖"}, {"launch": "0"}, {"wait_push": "1"}, {"wait_merge": "1"},
                                {"replace": "다시"}, {"wait_until": "1", "cond": "조건"}])
def test_session_followup_is_refused_on_the_secretary_issue(conn, launched, kw):
    """`issue-followup` 은 원장 없이 다음 회차나 자식을 띄우는 길이다 — 어느 갈래든 아무것도 남기지 않는다. 합격선이 있어도 같다."""
    scoped = f"{_body()}\n## 이번 판 합격선\n\n- 하나\n"
    for body in (None, scoped):
        row = _issue(conn, body=body)
        tracker.add_session(conn, row["id"], "a", "", OLD)
        before = (_count(conn), _texts(conn, row["id"]), tracker.get(conn, row["id"]))
        code, text = issues.handle_handoff_api(row["id"], "잔여", "본문", bg=OLD, size="S", **kw)
        assert code == 409 and f"`handoff-relay --ledger {row['id']}`" in text and "issue-new" in text and len(text) < 300, text
        assert (_count(conn), _texts(conn, row["id"]), tracker.get(conn, row["id"])) == before
    assert launched == []


def test_ordinary_followup_still_launches(conn, launched):
    row = _issue(conn, tags="조수실")
    code, text = issues.handle_handoff_api(row["id"], "잔여", "본문", size="S")
    assert code == 200 and re.match(r"followup #\d+", text) and len(launched) == 1 and GUIDE_HEAD not in launched[0]


def test_secretary_is_not_merged_into_another_issue(conn):
    """병합은 원본 태그를 모아 새 이슈에 달고 원본을 닫는다 — 둘 다 조수 이슈에 맞지 않는다."""
    sec, plain = _issue(conn), _issue(conn, tags="")
    new, why = tracker.merge_register(conn, [plain["id"], sec["id"]], "합친 것", "")
    assert new is None and why == f"#{sec['id']} 는 조수 이슈다 — 병합 대상이 아니다"
    assert [tracker.get(conn, r["id"])["state"] for r in (sec, plain)] == ["open", "open"]


def test_dead_address_in_ledger_does_not_block_auto_launch(conn, launched, monkeypatch):
    """원장의 주소는 사람이 물어본 것이지 이 세션에 필요한 자원이 아니다. 보통 이슈는 종전대로 막는다."""
    monkeypatch.setattr(preflight, "probe", lambda res: [{**r, "ok": False, "detail": "닿지 않음"} for r in res])
    body = _body("| 12-08 17:36 | http://192.0.2.10:8080 이 안 열린다 | 진행 | — | 본다 |")
    sec, plain = _issue(conn, body=body), _issue(conn, body=body, tags="")
    _auto(conn, sec)
    assert issues._auto_launch(conn, plain["id"], {}, auto_next=False).startswith("launch-blocked: 프리플라이트 실패")
    assert len(launched) == 1
    assert not any("프리플라이트" in e["text"] for e in tracker.logs(conn, sec["id"]))


OLD, OLDER, OTHER = "aaaaaaaa", "bbbbbbbb", "cccccccc"


def _stopped(conn):
    return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM work WHERE kind='stop' ORDER BY id")]


def _listed(monkeypatch, *bgs):
    monkeypatch.setattr(dispatch, "agents", lambda: [{"id": b, "state": "blocked", "status": "", "pid": ""} for b in bgs])


def _answered(conn, row):
    """표식을 단 결정에 사람이 답한다 — 산 세션이 없으니 다음 세대가 뜬다."""
    did = tracker.add_decision(conn, row["id"], title="결정", body="본문", options=["가", "나"])
    tracker.add_issue_tag(conn, row["id"], tracker.WAIT_DECISION_TAG)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    return batch.resume_on_decision(conn, row["id"], by="user", source="answer")[0]


@pytest.mark.parametrize("tags,want", [(secretary_ledger.TAG, [OLD]), ("", [])])
def test_answer_launch_stops_the_superseded_generation(conn, launched, monkeypatch, tags, want):
    """조수 세대는 모두 살려 둠이라, 그대로 건너뛰면 옛 세대가 끝없이 남는다. 보통 이슈의 살려 둔 세션은 그대로 둔다."""
    row = _issue(conn, tags=tags)
    tracker.add_session(conn, row["id"], "a", "", OLD)
    issues._keep_session(conn, row["id"], OLD)
    _listed(monkeypatch, OLD, BG)
    assert _answered(conn, row) == "launched"
    assert [(p["bg_id"], p["if_alive"]) for p in _stopped(conn)] == [(bg, BG) for bg in want]


def test_answer_launch_stops_relayed_generation_but_not_a_guest(conn, launched, monkeypatch):
    """`handoff-relay` 로 이은 세대(출처 inherit, 살려 둠)도 옛 세대다. 이 이슈에 붙기만 한 다른 이슈의 세션은 아니다."""
    row, other = _issue(conn), _issue(conn, tags="")
    tracker.add_session(conn, row["id"], "a", "", OLDER)
    tracker.attach_session(conn, row["id"], OLD, {}, origin="inherit")
    tracker.bg_launch_add(conn, OLD, via="handoff-relay")
    issues._keep_session(conn, row["id"], OLD)
    tracker.add_session(conn, other["id"], "c", "", OTHER)
    tracker.attach_session(conn, row["id"], OTHER, {})
    _listed(monkeypatch, OLD, OTHER, BG)                        # OLDER 는 이미 멈춰 목록에 없다
    assert _answered(conn, row) == "launched"
    assert [p["bg_id"] for p in _stopped(conn)] == [OLD]


@pytest.mark.parametrize("tags,want", [(secretary_ledger.TAG, [OLD]), ("", [])])
def test_continue_stop_follows_the_same_rule(conn, tags, want):
    row = _issue(conn, tags=tags)
    tracker.add_session(conn, row["id"], "a", "", OLD)
    issues._keep_session(conn, row["id"], OLD)
    issues._schedule_continue_stop(conn, row["id"], "continue", OLD, BG)
    assert [p["bg_id"] for p in _stopped(conn)] == want


def _backdate(conn):
    """모든 발사를 소유 계보의 7일 창 밖으로 민다."""
    conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00'")
    conn.execute("UPDATE bg_launch SET at='2026-01-01T00:00:00'")
    conn.commit()


@pytest.mark.parametrize("origin,tags,want", [("launch", secretary_ledger.TAG, [OLD]), ("inherit", secretary_ledger.TAG, [OLD]),
                                              ("attach", secretary_ledger.TAG, []), ("launch", "", [])])
def test_a_generation_older_than_the_window_is_still_stopped(conn, launched, monkeypatch, origin, tags, want):
    """조수 한 세대는 7일보다 오래 뜬다. 보통 이슈의 오래된 발사분과 사람이 띄워 붙인 세션은 그대로 둔다."""
    def old():
        row = _issue(conn, tags=tags)
        if origin == "launch":
            tracker.add_session(conn, row["id"], "a", "", OLD)
        else:
            tracker.add_session(conn, row["id"], "a", "", OLDER)
            tracker.attach_session(conn, row["id"], OLD, {}, origin=origin)
        if origin == "inherit":
            tracker.bg_launch_add(conn, OLD, via="handoff-relay")
        if tags:
            issues._keep_session(conn, row["id"], OLD)
        _backdate(conn)
        return row
    _listed(monkeypatch, OLD, BG)
    assert _answered(conn, old()) == "launched"
    assert [p["bg_id"] for p in _stopped(conn)] == want
    conn.execute("DELETE FROM work")
    conn.execute("DELETE FROM issue_session")
    conn.commit()
    issues._schedule_continue_stop(conn, old()["id"], "continue", OLD, BG)
    assert [p["bg_id"] for p in _stopped(conn)] == want


# ── 답 재개 — 열린 카드가 남았을 때 ──────────────────────────────────────


def _two_cards(conn, tags=secretary_ledger.TAG):
    """카드 둘을 올리고 표식을 단 뒤 프로세스가 사라진 이슈 → (번호, 카드 둘)."""
    iid = _issue(conn, tags=tags)["id"]
    tracker.add_session(conn, iid, "a", sd.SID, sd.SID[:8])
    dids = [tracker.add_decision(conn, iid, title=f"카드 {k}", body="본문", options=["가", "나"]) for k in (1, 2)]
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    return iid, dids


def _one_answer(conn, iid, did, by="user", source="answer"):
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by=by)
    return batch.resume_on_decision(conn, iid, by=by, source=source)


@pytest.mark.parametrize("blocked", [False, True])
def test_answer_wakes_a_gone_secretary_with_cards_left(conn, launched, blocked):
    """조수의 카드는 서로 다른 부탁이다 — 남은 카드를 다 기다리면 승인한 일이 남의 답에 묶인다. 남은 카드가 기한을 넘겨 발사를 막고
    있어도(`launchgate` 의 결정 차단) 사람 답이면 뜬다. 차단 사건은 남은 카드의 것이라 풀었다고 적지 않는다."""
    iid, (first, _second) = _two_cards(conn)
    if blocked:
        tracker.add_event(conn, "decision_block", issue_id=iid)
        assert tracker.get(conn, iid)["state"] == "open" and launchgate.decision_blocked(conn, tracker.get(conn, iid))
    status, line = _one_answer(conn, iid, first)
    assert status == "launched" and "남은 결정 1건" in line and "마지막 결정" not in line, line
    assert len(launched) == 1 and GUIDE_HEAD in launched[0]
    assert launchgate.block_marked(conn, iid) is blocked


def test_live_secretary_only_gets_the_answer_and_keeps_the_mark(conn, launched, monkeypatch):
    iid, (first, second) = _two_cards(conn)
    posts = []
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i: {"bg": sd.SID[:8], "sid": sd.SID, "sock": "/s", "status": "idle"})
    monkeypatch.setattr(batch, "_post_live", lambda live, text: posts.append(text) or False)
    assert _one_answer(conn, iid, first)[0] == "waiting"
    assert launched == [] and len(posts) == 1 and "남은 결정 1건" in posts[0]
    said = [t for t in _texts(conn, iid) if t.startswith("[결정 재개")]
    assert len(said) == 2 and all("산 세션이 있어" in t and "모두 답" not in t for t in said), said
    assert tracker.WAIT_DECISION_TAG in _tags(conn, iid)
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i: None)     # 그 뒤 프로세스가 사라져도 남은 답이 깨운다
    assert _one_answer(conn, iid, second)[0] == "launched" and len(launched) == 1


def test_undeliverable_answer_does_not_launch_over_a_live_secretary(conn, launched, monkeypatch):
    iid, (first, _second) = _two_cards(conn)
    monkeypatch.setattr(batch, "_push_answer_to_live", lambda *a, **kw: ("undelivered", "못 넣었다"))
    assert _one_answer(conn, iid, first)[0] == "waiting"
    assert launched == [] and tracker.WAIT_DECISION_TAG in _tags(conn, iid)


@pytest.mark.parametrize("tags,by,source", [("", "user", "answer"), (secretary_ledger.TAG, "default-auto", "auto-confirm"),
                                            (secretary_ledger.TAG, "user-via-session", "answer")])
def test_cards_left_still_wait_otherwise(conn, launched, tags, by, source):
    """보통 이슈와, 조수라도 사람이 화면에서 한 답이 아니면 예전처럼 남은 결정을 기다린다."""
    iid, (first, _second) = _two_cards(conn, tags)
    assert _one_answer(conn, iid, first, by, source)[0] == "waiting"
    assert launched == [] and tracker.WAIT_DECISION_TAG in _tags(conn, iid)


def test_only_an_answer_passes_the_decision_block(conn):
    """다른 자동 발사 길에서는 조수도 막힌다 — 보통 이슈는 사람 답 길에서도 막힌다."""
    for tags, by, held in ((secretary_ledger.TAG, "answer", False), (secretary_ledger.TAG, "event", True), ("", "answer", True)):
        iid, _dids = _two_cards(conn, tags)
        tracker.add_event(conn, "decision_block", issue_id=iid)
        assert bool(launchgate.block(conn, tracker.get(conn, iid), by=by)) is held, (tags, by)


def test_ledger_log_lines_do_not_fill_the_prompt_window(conn):
    row = _issue(conn)
    tracker.add_log(conn, row["id"], "[임시 조수 결과] #7 다 했다")
    for k in range(issues.PROMPT_LOG_MAX + 2):
        tracker.add_log(conn, row["id"], f"{secretary_ledger.LOG_HEAD} 갱신 — 열린 일 {k}개")
    text = secretary.build_prompt(conn, row, gen=2)
    assert "[임시 조수 결과] #7 다 했다" in text and f"{secretary_ledger.LOG_HEAD} 갱신" not in text


def test_session_cannot_close_the_secretary_issue(conn):
    """세션 시작 안내는 붙은 이슈를 `issue-close` 로 닫으라고 말한다 — 조수 이슈는 서버가 거절한다. 사람 화면은 닫는다."""
    iid = _issue(conn)["id"]
    code, text = issues.handle_close_api(iid, "끝", no_report="작은 일", end="완료")
    assert (code, text) == (409, f"조수 이슈 #{iid} 는 닫지 않고 늘 열어 둔다 — 세대는 `handoff-relay --ledger {iid}` 로 넘긴다. "
                            "사람은 이슈 화면에서 닫는다.")
    assert tracker.get(conn, iid)["state"] == "open"
    plain = _issue(conn, tags="")["id"]
    assert issues.handle_close_api(plain, "끝", no_report="작은 일", end="완료")[0] == 200
    issues.handle_state(iid, {"state": ["done"], "end": ["완료"]})
    assert tracker.get(conn, iid)["state"] == "done"


def test_guide_and_tail_ask_so_that_the_answer_comes_back(conn):
    """`--wait` 는 기본값만 없앤다 — 프로세스가 사라진 뒤의 답이 다음 세대를 띄우는 것은 `issue-wait-decision` 표식이다."""
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        guide = f.read()
    asks = re.findall(r"`\{wd_bin\}/issue-ask [^`]*`", guide)
    # 승인 카드(`--approve`)는 스스로 기본값이 없다 — `--wait` 를 주면 CLI 가 거절한다(이슈 #20693)
    assert asks and all("--wait" in a or "--approve" in a for a in asks), asks
    for text in (guide, issues.followup_block("{{issue}}", 90, False, mode="secretary")):
        assert "{wd_bin}/issue-wait-decision {{issue}}" in text


# ── 시작 ────────────────────────────────────────────────────────────────


@pytest.fixture
def places(tmp_path, monkeypatch):
    """저장소를 등록하는 함수 — 전체 기본은 `aa`(등록해 둔다)이고 발사 자리 판정은 진짜다. `trusted=False` 면 거기서 못 띄우고, 같은
    키로 다시 부르면 신뢰만 준다. 중립 작업 폴더는 신뢰해 두고 `distrust_neutral()` 로 뺀다."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    ok = {}

    def put(key, trusted=True):
        if not (tmp_path / key).exists():
            (tmp_path / key).mkdir()
            c = tracker.connect()
            repos.add(c, key, github=f"own/{key}", base="main")
            repos.bind(c, key, "local", str(tmp_path / key))
            c.close()
        if trusted:
            ok[str(tmp_path / key)] = {"hasTrustDialogAccepted": True}
        write()

    def write():
        (tmp_path / ".claude.json").write_text(json.dumps({"projects": ok}), encoding="utf-8")

    def distrust_neutral():
        ok.pop(config.NEUTRAL_DIR, None)
        write()
    ok[config.NEUTRAL_DIR] = {"hasTrustDialogAccepted": True}       # 「저장소 없음」의 중립 작업 폴더(이슈 #20179)
    put("aa")
    put.root, put.distrust_neutral = str(tmp_path), distrust_neutral
    return put


def _ok_launch(calls, bg=BG):
    """`_launch_core` 대역 — 받은 것을 적고 세션 행을 남긴다(살려 둠은 켜지 않는다 — `start` 가 켜는지 잰다)."""
    def launch(conn, iid, row, opts, prompt):
        calls.append((iid, opts, prompt))
        tracker.add_session(conn, iid, "t", "", bg)
        return issues.LaunchResult("ok", bg=bg)
    return launch


def _free(conn, iid, key=None):
    return sessguard.Verdict(True)


def _live(conn, iid, key=None):
    """이슈가 있고 세션 행이 있으면 그 세션이 살아 있다는 가드."""
    row = iid and conn.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
    return sessguard.Verdict(False, "이 이슈에 산 세션이 있다", live=({"bg": row[0]},)) if row else _free(conn, iid)


def _start(conn, calls=None, guard=_free, launch=None, repo=None):
    return secretary.start(conn, repo=repo, launch=launch or _ok_launch([] if calls is None else calls), guard=guard)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


def _texts(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def test_start_creates_issue_once(conn, places):
    calls = []
    got = _start(conn, calls)
    iid = got["issue"]
    assert got == {"issue": iid, "created": True, "launched": True, "existing": False, "bg": BG, "kept": True, "note": ""}
    row = tracker.get(conn, iid)
    assert (row["title"], row["owner"], row["size"]) == ("[조수] 저장소 없음", "me", "S")     # `places` 의 기본 열쇠
    assert "조수" in row["tags"].split(",") and (row["launch_model"], row["launch_effort"]) == ("opus", "high")
    assert secretary_ledger.markers_ok(row["body"]) and secretary_ledger.section(row["body"]) == secretary_ledger.EMPTY
    (at, opts, prompt), = calls
    assert at == iid and "조수 1세대" in prompt and GUIDE_HEAD in prompt
    assert opts == {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1, "perm_mode": "",
                    "mode": "secretary"}
    assert _keep(conn, iid) == [1] and f"[조수 시작] 세션 {BG} — 살려 둠 켬" in _texts(conn, iid)

    again = _start(conn, calls, launch=_ok_launch(calls, bg="beef0002"))         # 앞 세션은 죽었다
    assert (again["issue"], again["created"], again["launched"], again["bg"]) == (iid, False, True, "beef0002")
    assert "조수 2세대" in calls[1][2] and _count(conn) == 1


def test_start_live_session_is_not_relaunched(conn, places):
    iid = _start(conn)["issue"]
    conn.execute("UPDATE issue_session SET keep=0")
    conn.commit()
    before, calls = _texts(conn, iid), []
    got = _start(conn, calls, guard=_live)
    assert (got["issue"], got["existing"], got["launched"], got["bg"], got["kept"]) == (iid, True, False, BG, True)
    assert calls == [] and _keep(conn, iid) == [1] and _texts(conn, iid) == before


def test_two_starts_at_once_launch_one(conn, places):
    """세션 행은 발사가 돌아온 뒤에 서므로, 한 줄로 세우지 않으면 둘째 누름이 이슈를 또 만들거나 가드를 지난다."""
    calls, got, inner = [], [], _ok_launch([])

    def slow(c, iid, row, opts, prompt):
        calls.append(iid)
        time.sleep(0.3)
        return inner(c, iid, row, opts, prompt)

    def one():
        c = tracker.connect()
        try:
            got.append(secretary.start(c, launch=slow, guard=_live))
        finally:
            c.close()
    ts = [threading.Thread(target=one) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert len(calls) == 1 and _count(conn) == 1
    assert sorted((g["launched"], g["existing"]) for g in got) == [(False, True), (True, False)]


def test_find_open_by_repo_tag_pair(conn):
    """열쇠는 태그 `조수` + `repo:<키>` 한 쌍이다 — 제목은 보지 않는다(판단 42)."""
    aa = tracker.create(conn, "아무 제목", size="S", tags="조수,repo:aa")
    bb = tracker.create(conn, "[조수] 관제소", size="S", tags="repo:bb,조수")
    tracker.create(conn, "[조수] 관제소", size="S", tags="다른")
    tracker.create(conn, "[조수] 관제소", size="S", tags="조수실,repo:cc")
    tracker.update(conn, tracker.create(conn, "[조수] 관제소", size="S", tags="조수,repo:cc"), state="done")
    assert secretary.find_open(conn, "aa")["id"] == aa and secretary.find_open(conn, "bb")["id"] == bb
    assert secretary.find_open(conn, "cc") is None
    newer = tracker.create(conn, "딴 제목", size="S", tags="x,조수,repo:aa")
    assert secretary.find_open(conn, "aa")["id"] == newer


def test_find_open_default_key_skips_keyless(conn, places):
    """기본 찾기는 기본 열쇠만 본다 — `repo:` 없이 `조수` 만 단 옛 조수(열쇠 "")는 찾지 않는다(갈림길 F1)."""
    tracker.create(conn, "[조수] 관제소", size="S", tags="조수")
    assert secretary.default_key(conn) == repos.NO_REPO and secretary.find_open(conn) is None
    none = tracker.create(conn, "x", size="S", tags="조수,repo:none")
    assert secretary.find_open(conn)["id"] == none
    places("watchdog")
    assert secretary.default_key(conn) == "watchdog" and secretary.find_open(conn) is None
    wd = tracker.create(conn, "x", size="S", tags="조수,repo:watchdog")
    assert secretary.find_open(conn)["id"] == wd and secretary.find_open(conn, repos.NO_REPO)["id"] == none


def test_open_all_one_per_key(conn):
    """열쇠마다 가장 새 열린 조수 하나 — 등록 차례, 그 뒤 「저장소 없음」, 그 뒤 빈 열쇠."""
    keyless = tracker.create(conn, "x", size="S", tags="조수")
    none = tracker.create(conn, "x", size="S", tags="조수,repo:none")
    tracker.create(conn, "x", size="S", tags="조수,repo:aa")
    aa = tracker.create(conn, "x", size="S", tags="조수,repo:aa")
    tracker.update(conn, tracker.create(conn, "x", size="S", tags="조수,repo:bb"), state="done")
    tracker.create(conn, "x", size="S", tags="임시조수,repo:bb")
    assert [r["id"] for r in secretary.open_all(conn)] == [aa, none, keyless]
    assert [secretary.key_of(r) for r in secretary.open_all(conn)] == ["aa", "none", ""]


def test_open_all_follows_registry_order(conn, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPOS", {"zz": {}, "bb": {}})
    got = [tracker.create(conn, "x", size="S", tags=f"조수,repo:{k}") for k in ("none", "bb", "qq", "zz")]
    assert [secretary.key_of(r) for r in secretary.open_all(conn)] == ["zz", "bb", "qq", "none"]
    assert sorted(r["id"] for r in secretary.open_all(conn)) == sorted(got)


def test_title_for_uses_the_repo_name(conn, places):
    assert secretary.title_for(conn, repos.NO_REPO) == "[조수] 저장소 없음"
    assert secretary.title_for(conn, "aa") == f"[조수] {repos.names(conn)['aa']}"
    assert secretary.title_for(conn, "zz") == "[조수] zz"


def test_start_per_repo_creates_one_each(conn, places):
    places("bb")
    a, b = _start(conn, repo="aa"), _start(conn, repo="bb", launch=_ok_launch([], bg="beef0002"))
    assert a["created"] and b["created"] and a["issue"] != b["issue"] and _count(conn) == 2
    names = repos.names(conn)
    for got, key in ((a, "aa"), (b, "bb")):
        row = tracker.get(conn, got["issue"])
        assert (row["title"], row["tags"]) == (f"[조수] {names[key]}", repos.with_tag(secretary_ledger.TAG, key))
        assert secretary.find_open(conn, key)["id"] == got["issue"]
    again = _start(conn, guard=_live, repo="aa")
    assert (again["issue"], again["existing"], again["created"]) == (a["issue"], True, False) and _count(conn) == 2


def test_start_explicit_repo_does_not_fall_back(conn, places):
    """밝힌 저장소를 못 고르면 「저장소 없음」으로 대체하지 않는다 — 그 열쇠의 조수가 이미 있어도 거절이다(갈림길 F3)."""
    places("bb", trusted=False)
    with pytest.raises(secretary.Refused) as e:
        _start(conn, repo="bb")
    assert e.value.code == 409 and str(e.value).endswith("아무것도 만들지 않았다") and _count(conn) == 0
    tracker.create(conn, "x", size="S", tags="조수,repo:bb")
    calls = []
    with pytest.raises(secretary.Refused):
        _start(conn, calls, repo="bb")
    assert calls == [] and _count(conn) == 1
    for bad in ("zz", "../x", "", "aa\n"):
        with pytest.raises(secretary.Refused) as e:
            _start(conn, repo=bad)
        assert e.value.code == 400 and "모르는 저장소다" in str(e.value)
    assert _count(conn) == 1
    assert not os.path.exists(f"{tracker.DB_PATH}.secretary.aa\n.lock")        # 끝 줄바꿈 열쇠는 잠금 파일 이름이 되기 전에 막는다


def test_start_lock_is_per_repo(conn, places):
    """`aa` 의 느린 시작이 잠금을 쥔 동안 `bb` 시작은 기다리지 않는다 — 잠금 파일이 열쇠마다다."""
    places("bb")
    held, done = threading.Event(), {}
    inner = _ok_launch([])

    def slow(c, iid, row, opts, prompt):
        held.set()
        time.sleep(3)
        return inner(c, iid, row, opts, prompt)

    def one(key, launch):
        c = tracker.connect()
        try:
            secretary.start(c, repo=key, launch=launch, guard=_free)
            done[key] = time.monotonic()
        finally:
            c.close()
    ta = threading.Thread(target=one, args=("aa", slow))
    ta.start()
    assert held.wait(10)
    t0 = time.monotonic()
    one("bb", _ok_launch([], bg="beef0002"))
    assert done["bb"] - t0 < 2 and "aa" not in done                         # 잠금을 3초 쥔다 — 부하에 흔들려도 2초면 안 기다린 것이다
    ta.join(10)
    assert "aa" in done and _count(conn) == 2


def test_hidden_is_per_repo(conn, places, reg):
    """닫힌 `aa` 조수의 산 세대는 `aa` 시작만 막는다 — 다른 열쇠의 시작은 막지 않는다(갈림길 F2)."""
    places("bb")
    iid = _issue(conn, key="aa")["id"]
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.update(conn, iid, state="done")
    reg(OLD)
    with pytest.raises(secretary.Refused) as e:
        _real_start(conn, [], repo="aa")
    assert str(e.value) == f"#{iid} 의 조수(세션 {OLD})가 아직 살아 있다 — 이슈를 다시 열거나 그 세션을 멈춰라. 아무것도 만들지 않았다"
    got = _real_start(conn, [], repo="bb")
    assert got["created"] and got["launched"] and _count(conn) == 2


def test_guard_refusal_creates_nothing(conn, places, monkeypatch):
    calls = []
    with pytest.raises(secretary.Refused) as e:
        _start(conn, calls, guard=lambda c, i, k: sessguard.Verdict(False, "레지스트리를 못 읽었다"))
    assert (e.value.code, str(e.value)) == (409, "레지스트리를 못 읽었다. 아무것도 만들지 않았다")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))   # 폴더 아님 = 못 읽음
    with pytest.raises(secretary.Refused) as e:                                          # 기본 가드
        secretary.start(conn, launch=_ok_launch(calls))
    assert e.value.code == 409 and calls == [] and _count(conn) == 0


def test_guard_refusal_on_existing_issue_changes_nothing(conn, places):
    iid, calls = _start(conn)["issue"], []
    got = _start(conn, calls, guard=lambda c, i, k: sessguard.Verdict(False, "인계 중"))
    assert got["refused"] and (got["issue"], got["reason"], got["launched"], got["existing"]) == (iid, "인계 중", False, False)
    assert calls == []


@pytest.fixture
def reg(tmp_path, monkeypatch):
    """세션을 살리는 함수 — `reg(OLD, OTHER)` 면 그 bg 들만 산다. 판정은 진짜 가드다."""
    root = tmp_path / "reg"
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(root))
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")

    def put(*bgs):
        for f in root.glob("*.json") if root.exists() else ():
            f.unlink()
        for n, bg in enumerate(bgs):
            helpers.write_session(str(root), f"{bg}-1111-4222-8333-444444444444", pid=4242 + n)
    put()
    return put


def _real_start(conn, calls, repo=None):
    return secretary.start(conn, repo=repo, launch=_ok_launch(calls))


@pytest.mark.parametrize("change,how", [({"state": "done"}, "이슈를 다시 열거나"),
                                        ({"tags": "관제소,repo:aa"}, "제목과 태그를 되돌리거나")])
@pytest.mark.parametrize("origin", ["launch", "inherit"])
def test_a_living_secretary_out_of_sight_blocks_a_new_one(conn, places, reg, change, how, origin):
    """화면에서 닫거나 조수 태그를 떼도 세션은 산다 — 조수 이슈를 못 찾았다고 새로 만들면 같은 저장소에 조수가 둘이다. 막는 것은
    같은 열쇠(`repo:aa`)의 행뿐이다(갈림길 F2). 태그를 뗀 행은 제목이 `title_for` 와 같아 알아본다."""
    iid, calls = _issue(conn, key="aa")["id"], []
    if origin == "launch":
        tracker.add_session(conn, iid, "a", "", OLD)
    else:
        tracker.attach_session(conn, iid, OLD, {}, origin="inherit")
        tracker.bg_launch_add(conn, OLD, via="handoff-relay")
    tracker.update(conn, iid, **change)
    reg(OLD)
    with pytest.raises(secretary.Refused) as e:
        _real_start(conn, calls, repo="aa")
    assert (e.value.code, str(e.value)) == (
        409, f"#{iid} 의 조수(세션 {OLD})가 아직 살아 있다 — {how} 그 세션을 멈춰라. 아무것도 만들지 않았다")
    assert calls == [] and _count(conn) == 1
    reg()                                                       # 멈추면 새 이슈가 선다
    got = _real_start(conn, calls, repo="aa")
    assert got["created"] and got["launched"] and got["issue"] != iid and _count(conn) == 2


def test_a_renamed_secretary_is_still_found(conn, places, reg):
    """제목은 열쇠가 아니다 — 제목만 바꾼 조수는 그대로 찾혀 산 세션을 답한다(판단 42)."""
    iid = _issue(conn, key="aa")["id"]
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.update(conn, iid, title="딴 제목")
    reg(OLD)
    got = _real_start(conn, [], repo="aa")
    assert (got["issue"], got["existing"], got["bg"]) == (iid, True, OLD) and _count(conn) == 1


def test_default_keeps_the_open_watchdog_secretary_when_trust_is_lost(conn, places, reg):
    """열린 `조수,repo:watchdog` 조수가 있으면 `watchdog` 을 지금 못 골라도(폴더 신뢰를 잃음) 기본 찾기·시작은 그 조수다 — 「저장소
    없음」으로 대체해 옆에 둘째 조수를 세우지 않는다. 띄워야 하면 발사가 같은 신뢰 까닭으로 거절한다."""
    places("watchdog", trusted=False)
    assert secretary.default_key(conn) == repos.NO_REPO           # 만들 때의 대체는 그대로다
    iid = _issue(conn, key=secretary.REPO)["id"]
    assert secretary.find_open(conn)["id"] == iid
    tracker.add_session(conn, iid, "a", "", OLD)
    reg(OLD)
    got = _real_start(conn, [])
    assert (got["issue"], got["existing"], got["bg"]) == (iid, True, OLD) and _count(conn) == 1
    reg()                                                       # 꺼졌다 — 띄워야 하는데 신뢰가 없다
    got = secretary.start(conn)
    assert got["issue"] == iid and got.get("refused") and not got["launched"] and "신뢰" in got["reason"]
    assert _count(conn) == 1 and secretary.find_open(conn, repos.NO_REPO) is None


def test_a_secretary_moved_to_another_repo_does_not_block(conn, places, reg):
    """`repo:` 태그까지 바뀐 이슈의 산 조수는 옛 열쇠의 시작을 막지 않는다(갈림길 F2)."""
    iid = _issue(conn, key="aa")["id"]
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.update(conn, iid, tags="관제소")
    reg(OLD)
    got = _real_start(conn, [], repo="aa")
    assert got["created"] and got["issue"] != iid


def test_reopening_the_closed_secretary_issue_finds_its_session(conn, places, reg):
    iid = _issue(conn)["id"]
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.update(conn, iid, state="done")
    tracker.update(conn, iid, state="open")
    reg(OLD)
    got = _real_start(conn, [])
    assert (got["issue"], got["existing"], got["bg"]) == (iid, True, OLD)


def test_other_living_sessions_do_not_block_a_new_secretary(conn, places, reg):
    """닫힌 조수 이슈에 붙기만 한 세션, 태그가 비슷할 뿐인 이슈의 세션은 조수가 아니다."""
    closed, near = _issue(conn)["id"], tracker.create(conn, "다른 일", size="S", tags="조수실")
    tracker.attach_session(conn, closed, OTHER, {})
    tracker.add_session(conn, near, "a", "", OLD)
    tracker.update(conn, closed, state="done")
    reg(OTHER, OLD)
    assert _real_start(conn, [])["created"]


def test_start_during_a_handover_answers_the_new_generation(conn, places, reg, monkeypatch):
    """옛 세대에 살려 둠을 다시 켜면 예약된 정지가 취소된다 — 새 세대에만 켠다. 새 세대가 안 살아 있으면 예전처럼 거절이다."""
    iid, calls = _issue(conn)["id"], []
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.attach_session(conn, iid, BG, {}, origin="inherit")
    sessguard.open_lease(conn, iid, "relay", OLD, BG)
    dispatch.schedule_stop(conn, OLD, issue_id=iid, delay=120, if_alive=BG)

    def keeps():
        return dict(conn.execute("SELECT bg_id, keep FROM issue_session WHERE issue_id=?", (iid,)).fetchall())
    reg(OLD)
    got = _real_start(conn, calls)
    assert got["refused"] and got["reason"].startswith("인계 중") and keeps() == {OLD: 0, BG: 0}
    reg(OLD, BG)
    got = _real_start(conn, calls)
    assert (got["issue"], got["existing"], got["launched"], got["bg"], got["kept"]) == (iid, True, False, BG, True)
    assert keeps() == {OLD: 0, BG: 1} and calls == []
    assert [r["state"] for r in conn.execute("SELECT state FROM work WHERE kind='stop'")] == ["queued"]


def test_a_guest_session_is_not_the_secretary(conn, places, reg):
    """조수 이슈에 붙기만 한 세션만 살아 있으면 「이미 있다」가 아니라 까닭을 말하고, 그 세션의 살려 둠은 건드리지 않는다."""
    iid, calls = _issue(conn)["id"], []
    tracker.add_session(conn, iid, "a", "", OLD)
    tracker.attach_session(conn, iid, OTHER, {"started": "2099-01-01T00:00:00"})        # 조수보다 새것이다
    reg(OTHER)
    got = _real_start(conn, calls)
    assert got["refused"] and not got["existing"] and not got["launched"] and calls == []
    assert OTHER in got["reason"] and "조수가 아니다" in got["reason"] and _keep(conn, iid) == [0, 0]
    reg(OTHER, OLD)
    got = _real_start(conn, calls)
    assert (got["existing"], got["bg"]) == (True, OLD) and calls == []
    assert dict(conn.execute("SELECT bg_id, keep FROM issue_session").fetchall()) == {OLD: 1, OTHER: 0}
    reg()
    assert _real_start(conn, calls)["launched"]


def test_relayed_generation_missing_from_launch_ledger_is_still_the_secretary(conn, places, reg):
    """교체 때 발사 원장 등재만 실패한 세대도 조수다 — 손님으로 보면 시작이 거절되거나, 이슈를 닫은 뒤 둘째 조수가 뜬다."""
    iid, calls = _issue(conn)["id"], []
    tracker.attach_session(conn, iid, BG, {}, origin="inherit")
    conn.execute("UPDATE issue_session SET keep=1 WHERE bg_id=?", (BG,))
    conn.commit()
    reg(BG)
    got = _real_start(conn, calls)
    assert (got["existing"], got["bg"]) == (True, BG) and calls == []
    tracker.update(conn, iid, state="done")
    with pytest.raises(secretary.Refused, match=BG):
        _real_start(conn, calls)


def test_repo_prefers_watchdog_then_no_repo(conn, places, monkeypatch):
    """`watchdog` 이 등록되지 않았거나 거기서 못 띄우면 「저장소 없음」(`repo:none`, 중립 작업 폴더)이다 — 전체 기본(팀 저장소일 수
    있는 제품 저장소)으로 가지 않는다(이슈 #20179)."""
    def made():
        got = secretary.start(conn)["issue"]
        tracker.update(conn, got, state="done")
        return repos.tag_repo(tracker.get(conn, got)["tags"]), repos.repo_key_for(conn, got)
    cwds = []

    def run(*a, cwd="", **kw):
        cwds.append(cwd)
        return "n", 0, f"backgrounded · {BG} · x"
    monkeypatch.setattr(dispatch, "run_claude", run)
    assert made() == (repos.NO_REPO, repos.NO_REPO)
    places("watchdog", trusted=False)
    assert made() == (repos.NO_REPO, repos.NO_REPO)
    places("watchdog")
    assert made() == ("watchdog", "watchdog")
    assert cwds == [config.NEUTRAL_DIR, config.NEUTRAL_DIR, places.root + "/watchdog"]


def test_team_default_repo_does_not_make_it_a_team_issue(conn, places, monkeypatch):
    """합류한 콘솔의 전체 기본이 팀 저장소여도 조수 이슈는 이 관제소의 것이다 — 팀 서버에 만들지 않는다. `watchdog` 이 없으면
    전체 기본이 아니라 「저장소 없음」으로 간다(이슈 #20179)."""
    conn.execute("UPDATE repo SET team=1 WHERE key='aa'")
    conn.commit()
    team_fixture.joined(conn)
    api = team_fixture.FakeApi(monkeypatch)
    got = _start(conn)
    assert got["launched"] and api.calls == [] and not teamrange.is_team_id(conn, "issue", got["issue"])
    assert repos.repo_key_for(conn, got["issue"]) == repos.NO_REPO


def test_team_watchdog_repo_keeps_its_tag(conn, places, monkeypatch):
    """저장소 `watchdog` 가 팀 저장소인 콘솔 — 합류한 뒤에도 조수는 그 관제소의 것이라 `repo:watchdog` 태그를 그대로 달고
    팀 서버에 가지 않는다(#20243 — 조수·임시 조수는 팀 판정에서 빠진다)."""
    places("watchdog")
    conn.execute("UPDATE repo SET team=1 WHERE key='watchdog'")
    conn.commit()
    alone = _start(conn)["issue"]
    assert repos.tag_repo(tracker.get(conn, alone)["tags"]) == "watchdog"
    tracker.update(conn, alone, state="done")
    team_fixture.joined(conn)
    api = team_fixture.FakeApi(monkeypatch)
    got = _start(conn, launch=_ok_launch([], bg="beef0002"))
    assert got["launched"] and api.calls == [] and not teamrange.is_team_id(conn, "issue", got["issue"])
    assert tracker.get(conn, got["issue"])["tags"] == repos.with_tag(secretary_ledger.TAG, "watchdog")


def test_existing_issue_keeps_its_repo(conn, places):
    places("watchdog")
    iid = tracker.create(conn, "[조수] 관제소", size="S", tags="조수,repo:aa")
    got = _start(conn, repo="aa")
    assert got["issue"] == iid and tracker.get(conn, iid)["tags"] == "조수,repo:aa"
    other = _start(conn)                                        # 기본 열쇠는 `watchdog` — 다른 조수다
    assert other["created"] and other["issue"] != iid
    assert repos.tag_repo(tracker.get(conn, other["issue"])["tags"]) == "watchdog"


@pytest.mark.parametrize("default", ["", "aa"])
def test_no_place_to_launch_creates_nothing(conn, places, monkeypatch, default):
    """`watchdog` 도 중립 작업 폴더도 못 띄우면 만들지 않는다 — 전체 기본이 띄울 수 있어도 그리 가지 않는다(이슈 #20179)."""
    places("watchdog", trusted=False)
    places.distrust_neutral()
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", default)
    with pytest.raises(secretary.Refused) as e:
        _start(conn)
    assert (e.value.code, str(e.value)) == (409, "저장소 없음에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 만들지 않았다")
    assert _count(conn) == 0


def test_start_through_the_real_core_says_keep_once(conn, places, launched):
    """발사 알맹이가 이미 살려 둠을 켠다 — `start` 가 또 켜도 실패 줄이 서지 않고 답은 실제 상태다."""
    got = secretary.start(conn)
    assert got["kept"] and _keep(conn, got["issue"]) == [1] and launched[0].count(TAIL_HEAD) == 1
    assert [t for t in _texts(conn, got["issue"]) if "살려 둠" in t] == [f"[조수 시작] 세션 {BG} — 살려 둠 켬"]


def test_start_reports_keep_failure(conn, places, monkeypatch):
    def broken(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "_keep_session", broken)
    got = _start(conn)
    assert got["launched"] and not got["kept"] and got["note"] == "살려 둠을 켜지 못했다 — database is locked"
    assert f"[조수 시작] 세션 {BG} — 살려 둠을 켜지 못했다 — database is locked" in _texts(conn, got["issue"])


def test_launch_failure_keeps_the_issue_for_the_next_try(conn, places):
    got = _start(conn, launch=lambda *a: issues.LaunchResult("fail", code=502, reason="끊김"))
    assert got["failed"] and not got["launched"] and got["reason"] == "끊김" and not got["maybe"]
    assert f"{issues.LAUNCH_FAIL_HEAD} 끊김" in _texts(conn, got["issue"])
    assert _start(conn)["issue"] == got["issue"]


# ── 교체 — 원장 신선도와 발사문 ─────────────────────────────────────────────

AT = "2026-12-08T10:00:00"                      # 원장을 갱신한 때(로컬)
CALLER = sd.SID[:8]                             # 교체를 부른 세대 — 진짜 bg id 는 세션 id 의 앞 여덟 자다


def _clock(hms):
    return f"2026-12-08T{hms}"


def _utc(hms):
    """로컬 시각 → 세션 기록의 시각 꼴(UTC `…Z`)."""
    return transcript._utc_iso(transcript._local_epoch(_clock(hms)))


def _ledgered(conn):
    """10:00:00 에 빈 표로 원장을 갱신한 조수 이슈 번호."""
    iid = _issue(conn, body=_body())["id"]
    tracker.add_session(conn, iid, "t", sd.SID, CALLER)
    tracker.add_log(conn, iid, f"{secretary_ledger.LOG_HEAD} 갱신 — 열린 일 0개", at=AT)
    return iid


def _said(conn, iid, created, *, updated=None, state="sent", sid=sd.SID, mid="c0000000a"):
    cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", "이것도 봐 줘", [], state=state)
    conn.execute("UPDATE issue_session_chat SET created=?, updated=? WHERE id=?",
                 (_clock(created), _clock(updated or created), cid))
    conn.commit()
    return cid


def test_ledger_is_fresh_after_an_empty_update_and_stale_without_one(conn):
    assert secretary.ledger_stale(conn, _ledgered(conn), CALLER) == ""
    bare = _issue(conn, body=_body())["id"]
    why = secretary.ledger_stale(conn, bare, CALLER)
    assert why.startswith("원장부터 갱신하라") and "기록이 없다" in why


@pytest.mark.parametrize("at,stale", [("09:59:59", False), ("10:00:00", True), ("10:00:01", True)])
def test_ledger_is_stale_when_anything_is_as_new(conn, at, stale):
    """사람 말, 결정 답, 임시 조수 결과 — 원장과 같은 초면 어느 쪽이 먼저인지 몰라 낡은 것으로 친다."""
    def say(i):
        _said(conn, i, at)

    def answer(i):
        did = tracker.add_decision(conn, i, title="묻는다", body="")
        tracker.answer_decision(conn, did, answer="그래", by="web", at=_clock(at))

    def result(i):
        tracker.add_log(conn, i, "[임시 조수 결과] #5 다 했다", at=_clock(at))
    for make, name in ((say, "사람 말"), (answer, "결정 답"), (result, "[임시 조수 결과]")):
        iid = _ledgered(conn)
        make(iid)
        why = secretary.ledger_stale(conn, iid, CALLER)
        assert bool(why) is stale, (name, why)
        if stale:
            assert why.startswith("원장부터 갱신하라") and f"{name}({at})" in why, why
            tracker.add_log(conn, iid, f"{secretary_ledger.LOG_HEAD} 갱신 — 열린 일 1개", at=_clock("10:00:02"))
            assert secretary.ledger_stale(conn, iid, CALLER) == ""          # 갱신하면 풀린다


def test_late_delivery_counts_from_when_it_reached_the_session(conn):
    """끝난 뒤 보내기 — 원장 앞에 쳤어도 그 뒤에 세션에 닿았으면(`updated`) 원장에 없다."""
    iid = _ledgered(conn)
    _said(conn, iid, "09:00:00", updated="10:05:00")
    assert "사람 말(10:05:00)" in secretary.ledger_stale(conn, iid, CALLER)


def test_undelivered_text_blocks_only_while_someone_will_deliver_it(conn, monkeypatch):
    """`after` 는 일 표에 있어 늘 세고, `held`·`waking` 은 넘기는 일이 콘솔 메모리에 있을 때만 센다 — 콘솔이 다시 뜨면 그 행은
    영영 그 상태로 남아 다음 교체를 모두 막는다. 못 간 글과 거둔 글, 다른 세대에 보낸 글은 안 센다."""
    running = set()
    monkeypatch.setattr(sessionwake, "running", lambda sid: sid in running)
    for state, alone, with_job in (("after", True, True), ("held", False, True), ("waking", False, True),
                                   ("failed", False, False), ("withdrawn", False, False)):
        iid = _ledgered(conn)
        _said(conn, iid, "09:00:00", state=state, updated="10:30:00")
        for job, want in (((), alone), ((sd.SID,), with_job)):
            running.clear()
            running.update(job)
            why = secretary.ledger_stale(conn, iid, CALLER)
            assert why.startswith("아직 안 읽은 사람 말이 있다") is want and bool(why) is want, (state, job, why)
    iid = _ledgered(conn)
    for n, state in enumerate(("after", "sent")):
        _said(conn, iid, "10:30:00", state=state, sid=sd.SID2, mid=f"c0000000{n}")
    assert secretary.ledger_stale(conn, iid, CALLER) == ""


def test_texts_ignores_parked_rows(conn, monkeypatch):
    """새 세션으로 넘어가기(이슈 #20300)의 받아 둔 행(`sid=''`)은 옛 세대 셈에 안 든다 — 깨우기 일이 돌아도. 새 세대 sid 로
    `sent` 가 되면 그 세대 셈에 든다."""
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    iid = _ledgered(conn)
    tracker.add_session(conn, iid, "t", sd.SID2, sd.SID2[:8])
    cid = tracker.park_chat(conn, iid, "c0000000p", "넘길 글", [], kind="gap")
    assert secretary._texts(conn, iid, CALLER) == (0, [])
    assert secretary._texts(conn, iid, sd.SID2[:8]) == (0, [])
    assert tracker.unpark_chat(conn, cid, sid=sd.SID2, state="sent") == 1
    assert secretary._texts(conn, iid, CALLER) == (0, [])
    unread, reached = secretary._texts(conn, iid, sd.SID2[:8])
    assert unread == 0 and len(reached) == 1


def test_caller_texts_are_found_when_the_bg_id_is_not_the_sid_head(conn):
    iid = _ledgered(conn)
    tracker.add_session(conn, iid, "t", sd.SID2, BG)
    _said(conn, iid, "10:30:00", sid=sd.SID2)
    assert "사람 말(10:30:00)" in secretary.ledger_stale(conn, iid, BG)
    assert secretary.ledger_stale(conn, iid, CALLER) == ""


def test_delivered_text_is_measured_by_when_the_session_read_it(conn, tmp_path, monkeypatch):
    """일하는 세션에 보낸 글은 큐에 섰다가 도구 사이에 읽힌다 — 원장을 쓰는 동안 들어온 글은 닿은 때가 원장보다 앞이어도 원장에
    없다. 큐에 남았으면 안 읽은 것이고, 읽은 때가 원장 뒤면 원장이 낡은 것이다."""
    iid, mid = _ledgered(conn), "c0000000a"
    _said(conn, iid, "09:59:50", mid=mid)
    body = sessionchat.forward_body(iid, mid, "이것도 봐 줘", [])
    enq = td.queue_op("enqueue", body, ts=_utc("09:59:50"))

    def stale(*rows):
        sd.rows_file(tmp_path, monkeypatch, [td.user("시작", ts=_utc("09:00:00")), *rows])
        return secretary.ledger_stale(conn, iid, CALLER)
    assert stale() == ""                          # 기록에 흔적이 없으면 DB 의 시각으로만 잰다
    assert stale(enq).startswith("아직 안 읽은 사람 말이 있다")
    late = td.queue_op("remove", body, ts=_utc("10:00:03"), reason="absorbed_mid_turn")
    assert "사람 말(10:00:03)" in stale(enq, late)
    assert stale(enq, td.queue_op("remove", body, ts=_utc("09:59:55"), reason="absorbed_mid_turn")) == ""
    assert stale(enq, td.queue_op("popAll", ts=_utc("09:59:55"))) == ""      # 터미널에서 꺼낸 글 — 영영 막지 않는다


def test_text_queued_in_a_dead_process_does_not_block(conn, tmp_path, monkeypatch):
    """강제로 죽은 프로세스는 끝 행을 안 남겨, 이어 띄운 세션의 같은 기록에 그 큐 글이 남는다 — 다시 올 수 없는 글이라 막지 않는다.
    이 프로세스에서 큐에 선 글은 막고, 시작한 때를 모르면 막는 쪽이다."""
    iid, mid = _ledgered(conn), "c0000000a"
    _said(conn, iid, "09:30:00", mid=mid)
    sd.rows_file(tmp_path, monkeypatch, [
        td.user("시작", ts=_utc("09:00:00")),
        td.queue_op("enqueue", sessionchat.forward_body(iid, mid, "이것도", []), ts=_utc("09:30:00"))])
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "reg"))
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    for started, held in (("09:40:00", False), ("09:20:00", True), ("", True)):
        ms = int(transcript._local_epoch(_clock(started)) * 1000) if started else 0
        helpers.write_session(str(tmp_path / "reg"), sd.SID, started_at=ms)
        assert secretary.ledger_stale(conn, iid, CALLER).startswith("아직 안 읽은 사람 말이 있다") is held, started
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "reg"))       # 등록부를 못 읽는다
    assert secretary.ledger_stale(conn, iid, CALLER) != ""


def test_texts_after_the_ledger_are_counted(conn):
    """허가 뒤 옛 세대에 온 글의 수 — 원장 앞에 읽은 글은 원장에 있고, 못 간 글과 다른 세대의 글은 안 센다."""
    iid = _ledgered(conn)
    _said(conn, iid, "09:59:59", mid="c00000001")
    assert secretary.texts_after_ledger(conn, iid, CALLER) == 0
    _said(conn, iid, "10:00:05", mid="c00000002")
    _said(conn, iid, "10:00:06", mid="c00000003", state="after")
    _said(conn, iid, "10:00:07", mid="c00000004", state="failed")
    _said(conn, iid, "10:00:08", mid="c00000005", sid=sd.SID2)
    assert secretary.texts_after_ledger(conn, iid, CALLER) == 2


def test_guide_passes_late_texts_to_the_new_generation():
    """`SendMessage` 의 주소는 세션 이름이다 — 명령이 찍는 줄 이름(「새 세션」·「이름」·「발사」)으로 가리킨다."""
    with open(secretary.TEMPLATE, encoding="utf-8") as f:
        swap = f.read().split("### 교체\n")[1]
    for s in ("SendMessage", "ListAgents", "「새 세션」", "「이름」", "「발사」", "남은 글", "원문 그대로"):
        assert s in swap, s


def test_handover_prompt_is_the_launch_prompt_filled(conn):
    """relay 는 실행기를 안 지난다 — 발사 길이 실행기에서 받는 글과 같은 글을 여기서 채운다."""
    row = _issue(conn, ask="{wd_bin}/x 가 안 된다")
    tracker.add_session(conn, row["id"], "t", sd.SID, CALLER)
    text = secretary.handover_prompt(conn, row, CALLER)
    assert text == prompt_pieces.fill_machine(secretary.build_prompt(conn, row, gen=2, handed=CALLER)
                                              + issues.followup_block(row["id"], 90, 0, mode="secretary"))
    assert "조수 2세대" in text and f"앞 세대({CALLER})가 이미 했다" in text and TAIL_HEAD in text
    assert text.count("{wd_") == 1 and "{wd_bin}/x 가 안 된다" in text


# ── 기록·첨부 넘기기 ────────────────────────────────────────────────────


def test_forward_reaches_secretary_issue(conn):
    for tags, want in ((secretary_ledger.TAG, "sent"), ("기술지원", "sent"), ("조수실,repo:x", "skip")):
        iid, posts = sd.issue_with_session(conn), []
        tracker.update(conn, iid, tags=tags)
        res, why = sessionchat.forward(
            conn, iid, text="이것도 봐 줘", lookup=lambda s: {"sock": "/tmp/s.sock"}, sock_exists=lambda p: True,
            registry=lambda: [], post=lambda sock, text, **kw: posts.append(text))
        assert (res, len(posts)) == (want, 1 if want == "sent" else 0), (tags, why)


@pytest.mark.parametrize("tags,relayed,want", [(secretary_ledger.TAG, True, "sent"), (secretary_ledger.TAG, False, "skip"),
                                               ("기술지원", True, "skip")])
def test_forward_reaches_relayed_generation(conn, tags, relayed, want):
    """2세대부터는 handoff-relay 가 띄워 출처가 `inherit` 다. 관제소가 넘긴 것(`bg_launch`)이면 조수 이슈에서만 닿는다 — 앞 세대가
    관제소 세션이 아니면(사람이 띄워 붙인 세션) 등재되지 않고, 기술지원 이슈는 예전 그대로다."""
    iid, old, posts = tracker.create(conn, "x", size="S", tags=tags), "aaaaaaaa", []
    if relayed:
        tracker.add_session(conn, iid, "t", "", old)
    else:
        tracker.attach_session(conn, iid, old, {"name": "손", "sid": ""}, origin="attach")
    assert issues._relay_ledger(conn, old, sd.BG) == ("등재" if relayed else "관제소 소유 아님")
    tracker.attach_session(conn, iid, sd.BG, {"name": "2세대", "sid": sd.SID}, origin="inherit")
    res, why = sessionchat.forward(
        conn, iid, text="x", lookup=lambda s: {"sock": "/tmp/s.sock"} if s == sd.SID else None, sock_exists=lambda p: True,
        registry=lambda: [], post=lambda sock, text, **kw: posts.append(text))
    assert (res, len(posts)) == (want, int(want == "sent")), why


def test_a_secretary_older_than_the_ownership_window_still_passes_it_on(conn):
    """소유 계보는 7일 창으로 잰다 — 한 세대가 그보다 오래 떠 있었으면 새 세대가 원장에 안 서고, 그 뒤 모든 세대가 기록을 못
    받는다. 조수 이슈에 묶인 관제소 세션이면 창과 상관없이 잇는다. 보통 이슈와 사람이 띄워 붙인 세션은 예전 그대로다."""
    def old(tags, origin):
        iid, bg = tracker.create(conn, "x", size="S", tags=tags), f"{old.n:08x}"
        old.n += 1
        if origin == "launch":
            tracker.add_session(conn, iid, "t", "", bg)
        else:
            tracker.attach_session(conn, iid, bg, {"name": "손", "sid": ""}, origin=origin)
        if origin == "inherit":
            tracker.bg_launch_add(conn, bg, via="handoff-relay")
        _backdate(conn)
        return iid, bg
    old.n = 1
    for tags, origin, want in ((secretary_ledger.TAG, "launch", "등재"), (secretary_ledger.TAG, "inherit", "등재"),
                               (secretary_ledger.TAG, "attach", "관제소 소유 아님"), ("", "launch", "관제소 소유 아님")):
        iid, bg = old(tags, origin)
        assert issues._relay_ledger(conn, bg, f"{old.n:07x}f", [iid]) == want, (tags, origin)


def test_missing_issue_is_not_a_secretary(conn):
    """대화 면은 없는 이슈를 빈 사전으로 읽는다(지운 이슈의 주소)."""
    assert not secretary_ledger.is_secretary({}) and not secretary_ledger.is_secretary(None)
    assert talkflow.field_issue({}) is False


# ── API·화면 ─────────────────────────────────────────────────────────────


@pytest.fixture
def tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _api(c, token="tok"):
    code, _h, raw = c.request("POST", secretary.API_PATH, {"X-Watchdog-Token": token}, b"")
    return code, json.loads(raw)


def test_api_codes(conn, places, tok, monkeypatch):
    guard = [sessguard.Verdict(False, "못 읽었다")]
    monkeypatch.setattr(secretary, "_guard", lambda c, i, k: guard[0])
    with LiveConsole() as c:
        assert _api(c, "bad")[0] == 403
        assert _api(c) == (409, {"ok": False, "error": "못 읽었다. 아무것도 만들지 않았다"}) and _count(conn) == 0
        guard[0] = sessguard.Verdict(True)
        core = issues._launch_core
        for res, want in ((issues.LaunchResult("refuse", code=409, reason="자리 없음"), 409),
                          (issues.LaunchResult("fail", code=502, reason="끊김"), 502),
                          (issues.LaunchResult("fail", bg=BG, code=500, reason="모름", maybe=True), 500)):
            monkeypatch.setattr(issues, "_launch_core", lambda *a, r=res: r)
            code, obj = _api(c)
            assert (code, obj["ok"], obj["error"], obj["launched"]) == (want, False, res.reason, False) and obj["issue"]
            assert bool(obj.get("maybe")) is res.maybe and obj["bg"] == res.bg
        monkeypatch.setattr(issues, "_launch_core", core)
        code, obj = _api(c)
        iid = obj["issue"]
        assert code == 200 and obj == {"ok": True, "url": f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{iid}", "issue": iid,
                                       "created": False, "launched": True, "existing": False, "bg": "deadbeef", "kept": True,
                                       "note": ""}
        guard[0] = sessguard.Verdict(False, "산 세션", live=({"bg": "deadbeef"},))
        code, obj = _api(c)
        assert (code, obj["existing"], obj["launched"], obj["issue"]) == (200, True, False, iid) and _count(conn) == 1


def test_api_and_form_take_repo(conn, places, tok, monkeypatch):
    """API 는 폼 본문이나 JSON `{"repo"}`, 화면 폼은 칸 `repo` 를 받는다. 폼에 `Accept: application/json` 이면 API 의 답 그대로다."""
    places("bb")
    form = "application/x-www-form-urlencoded"
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", secretary.API_PATH, {"X-Watchdog-Token": "tok", "Content-Type": form}, b"repo=aa")
        obj = json.loads(raw)
        assert code == 200 and obj["ok"] and repos.tag_repo(tracker.get(conn, obj["issue"])["tags"]) == "aa"
        code, _h, raw = c.request("POST", secretary.API_PATH, {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                  json.dumps({"repo": "bb"}).encode())
        obj = json.loads(raw)
        assert code == 200 and repos.tag_repo(tracker.get(conn, obj["issue"])["tags"]) == "bb"
        code, _h, raw = c.request("POST", secretary.API_PATH, {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                  b'{"repo": "zz"}')
        assert code == 400 and "모르는 저장소다" in json.loads(raw)["error"]
        code, h, raw = c.request("POST", secretary.PAGE_PATH, {"Accept": "application/json", "Content-Type": form},
                                 b"token=tok&repo=bb")
        obj = json.loads(raw)
        assert code == 200 and obj["ok"] and obj["issue"] == secretary.find_open(conn, "bb")["id"]
        assert h["content-type"].startswith("application/json") and "location" not in h      # 창의 빈 꼴 시작 단추(#20243 작업 5)
        code, _h, raw = c.request("POST", secretary.PAGE_PATH, {"Accept": "application/json", "Content-Type": form},
                                  b"token=tok&repo=zz")
        assert code == 400 and json.loads(raw)["ok"] is False
        code, page = c.get(secretary.PAGE_PATH + "?repo=bb")
        assert code == 200 and 'name="repo" value="bb"' in page and repos.names(conn)["bb"] in page
    assert _count(conn) == 2


def test_broken_json_body_is_refused(conn, places, tok):
    """JSON 이라 밝힌 본문이 깨졌으면 기본 조수를 조용히 띄우지 않고 400 이다(#20243 리뷰)."""
    with LiveConsole() as c:
        for bad in (b'{"repo": ', b'["bb"]'):
            code, h, raw = c.request("POST", secretary.API_PATH, {"X-Watchdog-Token": "tok", "Content-Type": "application/json"}, bad)
            obj = json.loads(raw)
            assert code == 400 and obj["ok"] is False and "JSON" in obj["error"] and h["content-type"].startswith("application/json")
    assert _count(conn) == 0


def test_form_token_mismatch_answers_json_when_asked(conn, places, tok):
    """창의 시작 단추(`Accept: application/json`)는 토큰 불일치도 JSON 으로 받는다 — 화면 폼은 그대로 HTML 이다."""
    form = "application/x-www-form-urlencoded"
    with LiveConsole() as c:
        code, h, raw = c.request("POST", secretary.PAGE_PATH, {"Accept": "application/json", "Content-Type": form},
                                 b"token=nope&repo=aa")
        assert code == 403 and h["content-type"].startswith("application/json")
        assert json.loads(raw) == {"ok": False, "error": "토큰 불일치"}
        code, h, raw = c.request("POST", secretary.PAGE_PATH, {"Content-Type": form}, b"token=nope")
        assert code == 403 and h["content-type"].startswith("text/html")
    assert _count(conn) == 0


def test_page_starts_then_opens(conn, places, tok, tmp_path, monkeypatch):
    sid = "deadbeef-1111-4222-8333-444444444444"
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "reg"))
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    form = re.compile(r'<form [^>]*action="/secretary/start"[^>]*>')
    with LiveConsole() as c:
        code, page = c.get(secretary.PAGE_PATH)
        assert code == 200 and "조수 시작</span></button>" in page and " data-launch" in form.search(page).group()
        assert c.post(secretary.PAGE_PATH, {}, token="bad")[0] == 403 and _count(conn) == 0
        code, loc, body = c.post(secretary.PAGE_PATH, {}, token="tok")
        iid = secretary.find_open(conn)["id"]
        assert (code, loc) == (302, f"/secretary/{iid}"), body          # 시작한 뒤 도착은 조수 대화(이슈 #20111 판 3)
        helpers.write_session(str(tmp_path / "reg"), sid)
        _code, page = c.get(secretary.PAGE_PATH)
        assert "조수 열기</span></button>" in page and "조수 시작</span>" not in page
        assert " data-launch" not in form.search(page).group()          # 열기는 「띄우는 중」이라고 말하지 않는다
        assert c.post(secretary.PAGE_PATH, {}, token="tok")[:2] == (302, f"/secretary/{iid}")
    assert _count(conn) == 1 and _keep(conn, iid) == [1]


def test_page_is_read_only_and_survives_a_broken_registry(conn, places, monkeypatch):
    tracker.create(conn, "[조수] 저장소 없음", size="S", tags="조수,repo:none")
    before = conn.execute("PRAGMA data_version").fetchone()[0]
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))
    assert "조수 시작</span></button>" in secretary.render_page("t")
    assert conn.execute("PRAGMA data_version").fetchone()[0] == before
    monkeypatch.setattr(config, "BASE_PATH", "/ext")
    assert 'action="/ext/secretary/start"' in secretary.render_page("t")


def test_form_failure_page_says_what_is_left(conn, places, monkeypatch):
    res = [issues.LaunchResult("fail", code=502, reason="끊김"),
           issues.LaunchResult("fail", bg=BG, code=500, reason="확정하지 못했다", maybe=True)]
    monkeypatch.setattr(issues, "_launch_core", lambda *a: res.pop(0))
    code, body, loc = secretary.handle_form()
    iid = secretary.find_open(conn)["id"]
    assert (code, loc) == (502, "") and "끊김" in body and f'href="/issues/{iid}"' in body and "다시 눌러라" in body
    code, body, loc = secretary.handle_form()
    assert (code, loc) == (500, "") and f"세션 {BG} 이 떠 있을 수도 있다" in body and "다시 눌러라" not in body


# ── CLI ─────────────────────────────────────────────────────────────────

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "secretary-start")


def _cli():
    loader = importlib.machinery.SourceFileLoader("secretary_start_cli", CLI)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("secretary_start_cli", loader))
    loader.exec_module(mod)
    return mod


def test_cli_against_live_console(conn, places, tok, monkeypatch, capsys):
    m = _cli()
    with LiveConsole() as c:
        src = ("tok", c.base)
        assert m.run(False, src) == 0
        iid = secretary.find_open(conn)["id"]
        url = f"{c.base}/issues/{iid}"
        assert capsys.readouterr().out.strip() == f"launched #{iid} {url} · 세션 deadbeef · 살려 둠 켬"
        monkeypatch.setattr(secretary, "_guard", _live)
        assert m.run(False, src) == 0
        assert capsys.readouterr().out.strip() == f"existing #{iid} {url} · 세션 deadbeef 이 살아 있다 — 새로 띄우지 않았다"
        assert m.run(True, src) == 0
        assert json.loads(capsys.readouterr().out)["existing"] is True
        monkeypatch.setattr(secretary, "_guard", lambda *a: sessguard.Verdict(False, "인계 중"))
        assert m.run(False, src) == 1
        assert capsys.readouterr().err.strip() == f"띄우지 못했다(409): 인계 중 — 이슈 #{iid} 는 남았다({url})"


def test_cli_says_when_keep_failed():
    obj = {"issue": 5, "bg": BG, "kept": False, "note": "살려 둠을 켜지 못했다 — 잠김"}
    assert _cli().line(obj, "https://h") == f"launched #5 https://h/issues/5 · 세션 {BG} · 살려 둠을 켜지 못했다 — 잠김"
    assert _cli().line({**obj, "existing": True}, "https://h") == \
        f"existing #5 https://h/issues/5 · 세션 {BG} 이 살아 있다 — 새로 띄우지 않았다 · 살려 둠을 켜지 못했다 — 잠김"


def test_cli_help_usage_and_unreachable(tmp_path):
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="dummy", HOME=str(tmp_path))

    def run(*args):
        r = subprocess.run([sys.executable, CLI, *args], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr
    assert os.access(CLI, os.X_OK)
    code, out, _err = run("--help")
    assert code == 0 and out.startswith("secretary-start — ")
    code, _out, err = run("나머지")
    assert code == 2 and "usage: secretary-start" in err
    code, _out, err = run()
    assert code == 1 and "닿지 못했다" in err
    code, _out, err = run("--repo", "none", "--json")                   # 「저장소 없음」은 등록 없이도 고르는 키다
    assert code == 1 and "닿지 못했다" in err
    for bad in (("--repo",), ("--repo", "a", "--repo", "b"), ("--json", "--json")):
        assert run(*bad)[0] == 2, bad


def test_cli_repo_flag(conn, places, tok, monkeypatch, capsys):
    """`--repo <키>` 는 그 저장소의 조수를 띄운다. 등록에 없는 키는 보내기 전에 rc 2 다."""
    places("bb")
    m = _cli()
    monkeypatch.setattr(config, "MERGE_REPOS", {"aa": {}, "bb": {}})
    assert m.main(["secretary-start", "--repo", "zz"]) == 2
    assert "모르는 저장소 키다: zz" in capsys.readouterr().err
    with LiveConsole() as c:
        assert m.run(False, ("tok", c.base), "bb") == 0
        iid = secretary.find_open(conn, "bb")["id"]
        assert capsys.readouterr().out.startswith(f"launched #{iid} ")
        assert repos.tag_repo(tracker.get(conn, iid)["tags"]) == "bb" and _count(conn) == 1


# ── 이슈 번호로 시작(이슈 #20914) ──────────────────────────────────────────────


@pytest.fixture
def spots(places, monkeypatch):
    """발사 대역 — 어느 이슈가 어느 폴더에서 떴나를 쌓는다."""
    got = []

    def run_claude(_prompt, seq, cwd="", issue_id=None, **_kw):
        got.append((issue_id, cwd))
        return f"subexec-{seq}", 0, f"backgrounded · {BG} · x"
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    return got


def test_start_issue_launches_that_issue_only(conn, places, spots):
    """저장소마다 제 것이 뜬다 — 저장소를 안 정한 옛 조수도 기본 조수로 새지 않고, 꼬리표는 그대로다."""
    places("bb")
    rows = {k: _issue(conn, key=k) for k in ("aa", "bb", repos.NO_REPO)}
    rows[""] = _issue(conn, tags=secretary_ledger.TAG)
    want = {"aa": places.root + "/aa", "bb": places.root + "/bb", repos.NO_REPO: config.NEUTRAL_DIR, "": config.NEUTRAL_DIR}
    for key, row in rows.items():
        spots.clear()
        out = secretary.start_issue(conn, row["id"], guard=lambda *_a: sessguard.Verdict(True, ""))
        assert (out["issue"], out["created"], out["launched"]) == (row["id"], False, True), out
        assert spots == [(row["id"], want[key])]
        assert tracker.get(conn, row["id"])["tags"] == row["tags"]
    assert len(secretary.open_all(conn)) == 4


def test_start_issue_refuses_closed_replaced_and_ordinary(conn, places, spots):
    old, new = _issue(conn, key="aa"), _issue(conn, key="aa")
    plain = tracker.create(conn, "보통 일", size="S")
    with pytest.raises(secretary.Refused, match=f"지금 조수는 #{new['id']} 이다"):
        secretary.start_issue(conn, old["id"])
    tracker.update(conn, new["id"], state="done")
    for iid in (new["id"], plain, 999999):
        with pytest.raises(secretary.Refused, match="열린 조수가 아니다"):
            secretary.start_issue(conn, iid)
    assert spots == []


def test_the_form_starts_the_issue_it_names(conn, places, tok, spots):
    other, mine = _issue(conn), _issue(conn, tags=secretary_ledger.TAG)
    with LiveConsole() as c:
        def post(body):
            code, _h, raw = c.request("POST", secretary.PAGE_PATH, {"Accept": "application/json",
                                      "Content-Type": "application/x-www-form-urlencoded"}, body)
            return code, json.loads(raw)
        code, obj = post(f"token=tok&issue={mine['id']}".encode())
        assert (code, obj["ok"], obj["issue"]) == (200, True, mine["id"]) and [i for i, _d in spots] == [mine["id"]]
        for bad in ("x", "0", "-1"):          # 못 읽는 번호가 기본 조수로 떨어지지 않는다
            code, obj = post(f"token=tok&issue={bad}".encode())
            assert code == 409 and not obj["ok"]
    assert [i for i, _d in spots] == [mine["id"]] and not tracker.sessions_for(conn, other["id"])
