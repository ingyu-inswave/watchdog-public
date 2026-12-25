"""단계 조립(이슈 #1024 spec 5.4·5.6). 입력은 합성 — assemble 은 순수 함수다."""
import datetime as dt

import pytest

import config
import sessfacts
import sessionlist as sl
import sessionsteps as ss
import workledger as wl

NOW = dt.datetime(2026, 10, 12, 15, 0, 0)
RND = sl.Round(7, 2, 2, "aaaaaaaa", "sid-1", "inherit", "2026-10-12T09:00:00", "")


def _inp(**kw):
    base = dict(rnd=RND, live=True, now=NOW, scan={"cards": [], "skills": [], "agents": [], "writes": [],
                                                   "first": "", "last": ""},
                decisions=[], reports=[], merges=[], commits=[], ledger=None, notes=[],
                mangru=None, mangru_ok=True)
    base.update(kw)
    return ss.Inputs(**base)


def _z(hhmm):          # KST 시각 → 대화 기록 UTC 문자열
    h, m = map(int, hhmm.split(":"))
    return (dt.datetime(2026, 10, 12, h, m) - dt.timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _phase(out, name):
    return next(p for p in out["phases"] if p["name"] == name)


@pytest.mark.parametrize("name,want", [
    ("머지 준비와 등록(controller)", "머지"),
    ("증거판·독립 확인·리포트(`issue-report 987`)", "리포트"),
    ("code-reviewer (머지 전 독립 리뷰, 범위 develop..x)", "머지"),      # 2.1-2 — 말이 여럿이면 뒤 단계
    ("`merge-request 905 …` → `issue-close`", "구현"),                   # 영어는 단계 말이 아니다
    ("plan 사용자 검토 + 실행 방식 선택", "구현"),
    ("spec 작성과 설계 합의", "설계"),
    ("계획서 펼치기", "계획"),
])
def test_stage_of_task_spec_rule_pins_known_misfits(name, want):
    assert ss.stage_of_task(name) == want


def test_stage_of_skill():
    assert ss.stage_of_skill("superpowers:brainstorming") == "설계"
    assert ss.stage_of_skill("writing-plans") == "계획"
    assert ss.stage_of_skill("superpowers:subagent-driven-development") == "구현"
    assert ss.stage_of_skill("session-report") is None     # 착수 때 전 상태를 찍는 호출도 같은 스킬이다(#1082)
    assert ss.stage_of_skill("evolving-ui") is None


def test_session_report_skill_call_alone_is_not_report_evidence():
    """`session-report` 스킬 호출만 있고 리포트 행이 없는 회차 — 리포트는 아직(`u`)이다(이슈 #1082).
    착수 때 전 상태를 찍으려고 부른 호출(스킬 절차 ⓪)이 회차를 리포트 단계로 보이게 하던 버릇을 막는다."""
    scan = {"cards": [], "first": _z("09:00"), "last": _z("10:30"), "agents": [], "writes": [],
            "skills": [{"at": _z("09:05"), "name": "session-report"},
                       {"at": _z("09:10"), "name": "superpowers:brainstorming"}]}
    out = ss.assemble(_inp(scan=scan))
    states = {p["name"]: p["state"] for p in out["phases"]}
    assert states["리포트"] == "u" and states["설계"] == "c"
    assert out["last_phase"] == "설계"


def test_report_row_is_report_evidence():
    """리포트 근거는 `issue_report` 행(`inp.reports`)뿐이다 — 행이 있으면 리포트 단계에 근거가 선다."""
    scan = {"cards": [], "first": _z("09:00"), "last": _z("12:30"), "agents": [], "writes": [],
            "skills": [{"at": _z("09:10"), "name": "superpowers:brainstorming"},
                       {"at": _z("09:20"), "name": "session-report"}]}
    reps = [{"id": 4, "title": "1회차", "created": "2026-10-12T12:00:00"}]
    out = ss.assemble(_inp(scan=scan, reports=reps))
    states = {p["name"]: p["state"] for p in out["phases"]}
    assert states["리포트"] != "u" and states["설계"] == "d"
    assert out["last_phase"] == "리포트"


def test_assemble_carries_first_evidence_time_per_phase():
    """큰 단계마다 첫 근거 시각(KST, 초까지) — 작업 흐름 패널의 큰 아홉 칸이 단계 이름 밑에 단다(이슈 #1082)."""
    scan = {"cards": [], "first": _z("09:00"), "last": _z("12:30"), "agents": [], "writes": [],
            "skills": [{"at": _z("09:10"), "name": "superpowers:brainstorming"},
                       {"at": _z("09:40"), "name": "superpowers:brainstorming"}]}
    reps = [{"id": 4, "title": "1회차", "created": "2026-10-12T12:00:00"}]
    out = ss.assemble(_inp(scan=scan, reports=reps))
    assert out["evidence"] == {"설계": "2026-10-12T09:10:00", "리포트": "2026-10-12T12:00:00"}


def test_no_evidence_is_all_dotted():
    out = ss.assemble(_inp())
    assert [p["state"] for p in out["phases"]] == ["u"] * 6


_SANDBOX_SKILLS = {"cards": [], "first": _z("09:00"), "last": _z("10:30"), "agents": [], "writes": [],
                   "skills": [{"at": _z("09:10"), "name": "superpowers:brainstorming"},
                              {"at": _z("10:00"), "name": "superpowers:writing-plans"}]}


def test_evidence_without_steps_is_solid_in_live_round():
    # 원장·기록·저장소 안 파일 없이 스킬 근거만 있는 회차(샌드박스) — 근거 있는 단계는 실선이다(spec 5.4).
    out = ss.assemble(_inp(scan=_SANDBOX_SKILLS))
    states = {p["name"]: p["state"] for p in out["phases"]}
    assert states["설계"] == "d"                       # 뒤 단계(계획)에 근거가 있다 → 끝남
    assert states["계획"] == "c"                       # 도는 회차의 지금 단계
    assert [states[n] for n in ("구현", "리뷰", "리포트", "머지")] == ["u"] * 4   # 근거 없음 → 점선
    bar = dict(out["bar"])
    assert bar["설계"] == ["d"] and bar["계획"] == ["c"] and bar["구현"] == ["u"]   # 목록 막대도 같은 결과
    assert out["last_phase"] == "계획"


def test_evidence_without_steps_is_done_when_round_ended():
    ended = sl.Round(7, 2, 2, "aaaaaaaa", "sid-1", "inherit", "2026-10-12T09:00:00", "2026-10-12T11:00:00")
    out = ss.assemble(_inp(rnd=ended, live=False, scan=_SANDBOX_SKILLS))
    states = {p["name"]: p["state"] for p in out["phases"]}
    assert states["설계"] == "d" and states["계획"] == "d"
    assert dict(out["bar"])["계획"] == ["d"] and dict(out["bar"])["머지"] == ["u"]


def test_evidence_orders_phases_and_places_asked_decision():
    scan = {"cards": [], "first": _z("09:00"), "last": _z("12:00"), "agents": [],
            "skills": [{"at": _z("09:10"), "name": "superpowers:brainstorming"},
                       {"at": _z("10:00"), "name": "superpowers:writing-plans"}],
            "writes": [{"at": _z("09:50"),
                        "path": config.MERGE_REPOS["claude"]["path"] + "/tools/watchdog/specs/x-design.md"}]}
    dec = [{"id": 5, "seq": 1, "title": "계획 승인", "created": "2026-10-12T10:30:00", "state": "open",
            "answered_at": None, "answered_by": None, "step": "", "options": "[]", "answer": ""}]
    out = ss.assemble(_inp(scan=scan, decisions=dec))
    plan = _phase(out, "계획")
    (step,) = [s for s in plan["steps"] if s["kind"] == "decision"]
    assert step["state"] == "w" and step["tag"] == "결정 · 답 기다림 270분째"
    assert plan["state"] == "w" and _phase(out, "설계")["state"] in ("d", "c", "p")
    assert out["open_decision_phase"] == "계획"
    assert any(l[1].startswith("/code/") for s in _phase(out, "설계")["steps"] for l in s["links"])


def test_session_decided_goes_to_step_or_free_line():
    decs = [{"id": 1, "seq": 1, "title": "리뷰 반영", "created": "2026-10-12T11:00:00", "state": "answered",
             "answered_at": "2026-10-12T11:00:00", "answered_by": "session-decided", "step": "리뷰",
             "options": "[]", "answer": "a"},
            {"id": 2, "seq": 2, "title": "칸 없음", "created": "2026-10-12T11:01:00", "state": "answered",
             "answered_at": "2026-10-12T11:01:00", "answered_by": "session-decided", "step": "",
             "options": "[]", "answer": "b"}]
    out = ss.assemble(_inp(decisions=decs))
    assert [s["tag"] for s in _phase(out, "리뷰")["steps"]] == ["결정 · 세션이 정함"]
    assert [d["title"] for d in out["decided_free"]] == ["칸 없음"]


def test_asked_decision_before_any_evidence_is_unstaged():
    dec = [{"id": 3, "seq": 1, "title": "이른 물음", "created": "2026-10-12T09:01:00", "state": "answered",
            "answered_at": "2026-10-12T09:04:26", "answered_by": "user", "step": "", "options": "[]", "answer": "1"}]
    out = ss.assemble(_inp(decisions=dec))
    assert [(s["kind"], s["name"]) for s in out["unstaged"]] == [("decision", "이른 물음")]
    assert out["unstaged"][0]["tag"] == "결정 · 3분 만에 답함"


def test_cards_placed_and_tagged():
    scan = {"first": _z("09:00"), "last": _z("13:00"), "agents": [], "writes": [],
            "skills": [{"at": _z("09:00"), "name": "superpowers:subagent-driven-development"}],
            "cards": [{"id": "c1", "open": _z("10:00"), "close": _z("11:40"),
                       "input": {"questions": []}, "answers": None, "rejected": True},
                      {"id": "c2", "open": _z("14:40"), "close": "", "input": {"questions": []},
                       "answers": None, "rejected": False}]}
    out = ss.assemble(_inp(scan=scan))
    tags = [s["tag"] for s in _phase(out, "구현")["steps"] if s["kind"] == "card"]
    assert tags == ["질문 카드 · 100분 만에 되물음", "질문 카드 · 답 기다림 20분째"]
    assert out["open_card_min"] == 20


def test_ledger_tasks_split_into_phases_and_records_attach():
    lg = wl.Ledger((wl.Task("5", "구현 하나", "d", "handoff"), wl.Task("6", "머지 준비·등록", "t", "handoff")),
                   (), "handoff")
    merges = [{"id": 9, "created": "2026-10-12T12:00:00", "state": "merged", "branch": "b", "repo": "claude"}]
    out = ss.assemble(_inp(ledger=lg, merges=merges))
    m = _phase(out, "머지")
    assert [s["name"] for s in m["steps"]] == ["머지 준비·등록"]
    assert ["머지 #9", "/merge?all=1&at=9#mq9"] in m["steps"][0]["links"]          # 기록은 태스크의 결과물로
    assert ["머지 로그", "/merge/9/gate"] in m["steps"][0]["links"]   # 게이트 로그 보기(이슈 #1328 결정 20)


def test_record_without_matching_task_is_its_own_step():
    reps = [{"id": 4, "title": "1회차", "created": "2026-10-12T12:00:00"}]
    out = ss.assemble(_inp(reports=reps))
    (s,) = _phase(out, "리포트")["steps"]
    assert s["kind"] == "record" and ["리포트 #4", "/issues/7/report/4"] in s["links"]


def test_wait_times_and_running():
    scan = {"first": _z("09:00"), "last": _z("15:00"), "agents": [], "writes": [],
            "skills": [{"at": _z("09:00"), "name": "superpowers:subagent-driven-development"}],
            "cards": [{"id": "c", "open": _z("10:00"), "close": _z("10:30"), "input": {}, "answers": {},
                       "rejected": False}]}
    dec = [{"id": 1, "seq": 1, "title": "d", "created": "2026-10-12T10:20:00", "state": "answered",
            "answered_at": "2026-10-12T11:00:00", "answered_by": "user", "step": "", "options": "[]", "answer": "1"}]
    w = ss.assemble(_inp(scan=scan, decisions=dec))["wait"]
    assert (w["run_min"], w["me_min"], w["work_min"]) == (360, 60, 300)     # 10:00~11:00 합침
    assert abs(sum(f for _k, f in w["segs"]) - 1) < 0.01


def test_failures_are_notes_not_absence():
    out = ss.assemble(_inp(scan=None, notes=["git 기록을 못 읽었다 — rc=128"],
                           ledger=wl.Ledger((), (("HANDOFF.md", 4, "| 2 | ❓ |"),), "handoff")))
    assert "git 기록을 못 읽었다 — rc=128" in out["notes"]
    assert "원장 1줄을 못 읽었다(HANDOFF.md:4)" in out["notes"]
    assert any(n.startswith("대화 기록을 못 읽었다") for n in out["notes"])


def test_cost_sums_subagents_and_none_when_missing():
    m = {"input_tokens": 10, "output_tokens": 20, "cache_creation_tokens": 30, "cache_read_tokens": 940,
         "estimated_cost_usd": 5.76, "sub_cost_usd": 21.05, "sub_count": 2, "sub_input_tokens": 1,
         "sub_output_tokens": 1, "sub_cache_creation_tokens": 1, "sub_cache_read_tokens": 1,
         "updated_at": "2026-10-12 05:30:00", "last_activity_at": "2026-10-12T05:59:00.000Z"}
    c = ss.assemble(_inp(mangru=m))["cost"]
    assert round(c["usd"], 2) == 26.81 and c["sub_n"] == 2 and c["age_min"] == 30
    assert (c["total"], c["cache_read"], c["new_input"], c["output"]) == (1004, 941, 42, 21)
    assert ss.assemble(_inp(mangru=None))["cost"] is None


def test_summary_remaining_and_soon():
    lg = wl.Ledger((wl.Task("1", "구현", "d", "sdd"), wl.Task("2", "리포트 쓰기", "t", "sdd"),
                    wl.Task("3", "머지 등록", "t", "sdd")), (), "sdd")
    s = ss.summary_of(ss.assemble(_inp(ledger=lg)))
    assert s["soon"] is True and s["remaining"] == 2
    assert ss.summary_of(ss.assemble(_inp()))["remaining"] is None     # 원장이 없으면 숫자를 안 낸다
    busy = wl.Ledger((wl.Task("1", "구현", "c", "sdd"), wl.Task("2", "머지 등록", "t", "sdd")), (), "sdd")
    assert ss.summary_of(ss.assemble(_inp(ledger=busy)))["soon"] is False   # 구현이 남았으면 곧 끝남이 아니다


def test_live_round_scans_only_what_was_added(monkeypatch, conn, tmp_path):
    """도는 회차의 단계 재료는 통째로 훑은 것(`transcript.scan`)과 같고, 다시 물으면 늘어난 몫만 읽는다. 끝난 회차는 기억에 안 든다."""
    import tracker
    import transcript
    import transcript_data as td
    import test_sessfacts as facts
    iid = tracker.create(conn, "도는 회차", size="M")
    path = tmp_path / "s.jsonl"
    path.write_text(td.lines(facts.LONG[:5]), encoding="utf-8")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(path))
    monkeypatch.setattr(sessfacts, "_MEMO", {})
    read, real = [], sessfacts._scan
    monkeypatch.setattr(sessfacts, "_scan", lambda f, got, at, size: read.append(at) or real(f, got, at, size))
    rnd = RND._replace(iid=iid)
    assert ss.load_inputs(conn, rnd, live=False, now=NOW).scan == transcript.scan(str(path)) and sessfacts._MEMO == {}
    for i in range(5, len(facts.LONG)):
        at = path.stat().st_size
        with open(path, "a", encoding="utf-8") as f:
            f.write(td.lines([facts.LONG[i]]))
        assert ss.load_inputs(conn, rnd, live=True, now=NOW).scan == transcript.scan(str(path))
        assert read[-1] == (0 if i == 5 else at)


def test_steps_for_caches_ended_round_and_never_caches_failures(monkeypatch):
    import tracker
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "캐시", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", "", "2026-10-12T09:00:00", "bbbbbbbb"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        calls = []
        real = ss.load_inputs
        monkeypatch.setattr(ss, "load_inputs", lambda *a, **k: calls.append(1) or real(*a, **k))
        monkeypatch.setattr(ss, "_ledger_for", lambda *a, notes, **k: notes.append("git 기록을 못 읽었다 — rc=128"))
        ss.steps_for(conn, rnd, live=False, now=NOW)
        ss.steps_for(conn, rnd, live=False, now=NOW)
        assert len(calls) == 2            # git 을 못 읽은 조립은 저장하지 않는다
    finally:
        conn.close()


def test_steps_for_keeps_noted_ended_round_for_five_minutes(monkeypatch):
    """재료는 다 읽었는데 대화 기록이 없는 끝난 회차 — 다시 조립해도 같은 답이라 5분 둔다(이슈 #20027). 영구는 아니다."""
    import cache
    import tracker
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "기록 없음", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", "", "2026-10-12T09:00:00", "bbbbbbbb"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        calls = []
        real = ss.load_inputs
        monkeypatch.setattr(ss, "load_inputs", lambda *a, **k: calls.append(1) or real(*a, **k))
        first = ss.steps_for(conn, rnd, live=False, now=NOW)
        assert first["notes"] and ss.steps_for(conn, rnd, live=False, now=NOW) == first and len(calls) == 1
        load = cache.load
        monkeypatch.setattr(cache, "load", lambda n, ttl=0: (load(n, ttl=ttl)[0], ss.NOTED_TTL_S))
        ss.steps_for(conn, rnd, live=False, now=NOW)
        assert len(calls) == 2
    finally:
        conn.close()


def test_steps_for_uses_given_mangru_row(monkeypatch):
    """목록이 준 mangru 행을 쓰고 회차마다 다시 묻지 않는다. None(물었는데 없음)도 준 값이다 — 색인 전으로 센다."""
    import tracker
    sid, _calls = _clean_ended_round(monkeypatch, mangru=True)
    monkeypatch.setattr(ss.sessionref, "get", lambda: (_ for _ in ()).throw(AssertionError("asked")))
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "준 행", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", sid, "2026-10-12T09:00:00", "eeeeeeee"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        assert ss.load_inputs(conn, rnd, live=False, now=NOW, mrow=None).mangru_ok is False
        row = {"session_id": sid, "estimated_cost_usd": 1.0, "sub_cost_usd": 0.0}
        assert ss.load_inputs(conn, rnd, live=False, now=NOW, mrow=row).mangru == row
    finally:
        conn.close()


def _clean_ended_round(monkeypatch, *, mangru):
    """대화 기록 하나·git 원천 없음(실패 아님)인 끝난 회차와 `load_inputs` 부름 수. mangru 행은 있거나 없다."""
    import json
    import os

    from helpers import fake_sessions
    monkeypatch.setattr(config, "MERGE_REPOS", {})          # git 인계 기록 원천 없음 = 실패 아님
    sid = "11111111-2222-4333-8444-555555555555"
    fake_sessions(monkeypatch, rows=[{"session_id": sid, "last_activity_at": "2026-10-12T01:00:00Z",
                                      "estimated_cost_usd": 1.0, "sub_cost_usd": 0.0}] if mangru else [])
    proj = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(proj, exist_ok=True)
    with open(os.path.join(proj, f"{sid}.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "user", "timestamp": _z("09:00"), "message": {"content": "x"}}) + "\n")
    calls = []
    real = ss.load_inputs
    monkeypatch.setattr(ss, "load_inputs", lambda *a, **k: calls.append(1) or real(*a, **k))
    return sid, calls


def test_steps_for_does_not_freeze_ended_round_without_mangru_row(monkeypatch):
    """mangru 가 아직 색인하지 않은 끝난 회차는 영구 캐시하지 않는다 — 비용·끝난 시각이 「없음」으로 얼어붙는다."""
    import tracker
    sid, calls = _clean_ended_round(monkeypatch, mangru=False)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "색인 전", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", sid, "2026-10-12T09:00:00", "dddddddd"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        first = ss.steps_for(conn, rnd, live=False, now=NOW)
        ss.steps_for(conn, rnd, live=False, now=NOW)
        assert first["notes"] == [] and first["cost"] is None and len(calls) == 2
    finally:
        conn.close()


def test_cached_ended_round_shows_the_current_cost(monkeypatch):
    """끝난 회차의 영구 캐시에 0달러가 얼어 있어도 금액은 지금 행으로 낸다(이슈 #20700) — 다시 모으지는 않는다."""
    import tracker
    sid, calls = _clean_ended_round(monkeypatch, mangru=True)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "얼어붙은 0달러", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", sid, "2026-10-12T09:00:00", "ffffffff"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        row = {"session_id": sid, "output_tokens": 9, "estimated_cost_usd": 0, "sub_cost_usd": 0.0}

        def usd(**k):
            return ss.steps_for(conn, rnd, live=False, now=NOW, **k)["cost"]["usd"]
        assert usd(mrow=row) == 0
        assert usd(mrow={**row, "estimated_cost_usd": 9.5}) == 9.5
        assert usd() == 1.0                                   # 행을 안 주면 직접 묻는다
        assert usd(mrow=None) == 0 and len(calls) == 1        # 행이 없으면 캐시의 금액
    finally:
        conn.close()


def test_steps_for_caches_clean_ended_round(monkeypatch, tmp_path):
    """실패 없는 끝난 회차(mangru 행 있음)는 영구 캐시 — 두 번째 부름은 다시 모으지 않는다."""
    import tracker
    sid, calls = _clean_ended_round(monkeypatch, mangru=True)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "캐시 깨끗", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", sid, "2026-10-12T09:00:00", "cccccccc"))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        first = ss.steps_for(conn, rnd, live=False, now=NOW)
        again = ss.steps_for(conn, rnd, live=False, now=NOW)
        assert first["notes"] == [] and again == first and len(calls) == 1
    finally:
        conn.close()


def test_steps_for_cache_key_prefix_is_ss3(monkeypatch):
    """조립 규칙이 바뀌면(이슈 #1082 리포트 근거) 키 머리를 올린다 — 영구 캐시된 끝난 회차가 옛 단계를 낸다."""
    import cache
    import tracker
    sid, _calls = _clean_ended_round(monkeypatch, mangru=True)
    keys = []
    real = cache.load
    monkeypatch.setattr(cache, "load", lambda key, **k: keys.append(key) or real(key, **k))
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "키 머리", size="M")
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id)"
                     " VALUES (?,?,?,?,?)", (iid, "t", sid, "2026-10-12T09:00:00", "eeeeeeee"))
        conn.commit()
        ss.steps_for(conn, sl.rounds_of(conn, iid)[0], live=False, now=NOW)
        assert keys and all(k.startswith("ss3-") for k in keys)
    finally:
        conn.close()


def test_stop_until_next_round_counts_as_waiting():
    """끝난 회차: 마지막 활동 → 다음 회차 시작이 「나를 기다림」이고, 막대는 그 구간까지 간다."""
    rnd = RND._replace(end="2026-10-12T14:00:00")
    m = {"last_activity_at": "2026-10-12T04:00:00.000Z", "updated_at": "2026-10-12 04:00:00"}   # 13:00 KST
    w = ss.assemble(_inp(rnd=rnd, live=False, mangru=m))
    assert (w["wait"]["run_min"], w["wait"]["me_min"], w["wait"]["work_min"]) == (300, 60, 240)
    assert w["ended_at"] == "2026-10-12T13:00:00"


def test_ended_round_plan_read_failure_is_a_note(monkeypatch):
    """사본의 계획서를 git 에서 못 읽으면(시간 초과) notes 에 남는다 — 「계획서 없음」으로 그려 영구 캐시하지 않는다."""
    import tracker
    monkeypatch.setattr(config, "MERGE_REPOS", {"claude": {"path": "/r", "base": "main"}})

    def boom(repo, base, rel):
        raise wl.GitError("TimeoutExpired: 시간 초과")
    monkeypatch.setattr(wl, "plan_text", boom)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "사본 계획", size="M")
        tracker.ledger_copy_add(conn, issue_id=iid, repo="claude", branch="b", wt_path="/w",
                                file_path=".superpowers/sdd/p/progress.md",
                                content="plan: plans/p.md\nTask 1: complete\n", at="2026-10-12T10:00:00")
        rnd = sl.Round(iid, 1, 1, "aaaaaaaa", "", "launch", "2026-10-12T09:00:00", "2026-10-12T11:00:00")
        notes = []
        lg = ss._ledger_for(conn, rnd, {"tags": ""}, live=False, notes=notes)
    finally:
        conn.close()
    assert [t.key for t in lg.tasks] == ["1"]                  # 번호로는 그린다
    assert notes and "git" in notes[0]


def test_ended_round_reads_handoff_from_ref_snapshots_only(tmp_path, monkeypatch):
    """HANDOFF.md 를 브랜치에 커밋하지 않은 회차(이슈 #1136) — 판은 `refs/handoff/<브랜치>` 에만 있다.
    끝난 회차의 원장은 회차 안 첫 판·마지막 판으로 그리고, 회차 밖 판은 쓰지 않는다."""
    import subprocess

    import tracker
    r = tmp_path / "repo"
    r.mkdir()
    env = {**__import__("os").environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def g(*args, inp="", at=None):
        e = {**env, **({"GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at} if at else {})}
        p = subprocess.run(["git", "-C", str(r), *args], input=inp, capture_output=True, text=True, env=e)
        assert p.returncode == 0, p.stderr
        return p.stdout.strip()
    g("init", "-q", "-b", "main")
    (r / "a.txt").write_text("a\n"); g("add", "."); g("commit", "-q", "-m", "base")
    g("branch", "i5-x")
    old = ""
    for at, rows in (("2026-10-12T08:00:00+09:00", "| 9 | 회차 전 | ⬜ | |\n"),
                     ("2026-10-12T09:30:00+09:00", "| 1 | 하나 | 🔶 | |\n"),
                     ("2026-10-12T10:30:00+09:00", "| 1 | 하나 | ✅ | |\n| 2 | 둘 | ⬜ | |\n")):
        blob = g("hash-object", "-w", "--stdin", inp="| # | 태스크 | 상태 | x |\n|---|---|---|---|\n" + rows)
        tree = g("mktree", inp=f"100644 blob {blob}\tHANDOFF.md\n")
        parents = (["-p", old] if old else []) + ["-p", g("rev-parse", "i5-x")]
        sha = g("commit-tree", tree, *parents, "-m", "[#5] 인계: 판", at=at)
        g("update-ref", "refs/handoff/i5-x", sha, old or "0" * 40)
        old = sha
    monkeypatch.setattr(config, "MERGE_REPOS", {"claude": {"path": str(r), "base": "main"}})
    conn = tracker.connect()
    try:
        rnd = sl.Round(5, 1, 1, "aaaaaaaa", "", "launch", "2026-10-12T09:00:00", "2026-10-12T11:00:00")
        notes = []
        lg = ss._ledger_for(conn, rnd, {"tags": ""}, live=False, notes=notes)
    finally:
        conn.close()
    assert notes == []
    assert [(t.key, t.state, t.mid) for t in lg.tasks] == [("1", "d", False), ("2", "t", True)]


# ── 이슈 #1031 — 막대·펼친 목록은 근거 있는 단계만, 건너뛴 빈 단계는 뺀다 ──
_SKIPPED = {"cards": [], "first": _z("09:00"), "last": _z("10:30"), "writes": [],
            "skills": [{"at": _z("09:10"), "name": "superpowers:brainstorming"}],
            "agents": [{"at": _z("10:00"), "type": "code-reviewer"}]}


def test_skipped_empty_phases_leave_bar_and_expanded_list():
    ended = sl.Round(7, 2, 2, "aaaaaaaa", "sid-1", "inherit", "2026-10-12T09:00:00", "2026-10-12T11:00:00")
    out = ss.assemble(_inp(rnd=ended, live=False, scan=_SKIPPED))
    # 설계 d · 계획 u · 구현 u · 리뷰 d · 리포트 u · 머지 u — 리뷰 앞 두 점선은 건너뛴 단계
    assert [n for n, _c in out["bar"]] == ["설계", "리뷰", "리포트", "머지"]
    assert dict(out["bar"])["리포트"] == ["u"] and dict(out["bar"])["머지"] == ["u"]   # 뒤 점선은 「아직」
    assert len(out["phases"]) == 6                           # 조립 결과(원본)는 여섯 그대로
    html = ss.render_steps(out, ended, token="t", rounds=[ended])
    names = [p.split("</span>")[0] for p in html.split('<span class="sl-pn">')[1:]]
    assert names == ["설계", "리뷰", "리포트", "머지"]           # 펼친 목록도 막대와 같다


def test_all_dotted_keeps_six_cells_and_no_invented_tasks():
    out = ss.assemble(_inp())
    assert out["bar"] == [[p, ["u"]] for p in ss.PHASES]
    html = ss.render_steps(out, RND, token="t", rounds=[RND])
    assert html.count('<span class="sl-pn">') == 6


def test_visible_phases_keeps_trailing_dotted():
    ph = lambda n, s: {"name": n, "state": s, "steps": []}       # noqa: E731
    got = ss.visible_phases([ph("설계", "u"), ph("계획", "d"), ph("구현", "u"), ph("리뷰", "c"),
                             ph("리포트", "u"), ph("머지", "u")])
    assert [p["name"] for p in got] == ["계획", "리뷰", "리포트", "머지"]


def test_expanded_summary_says_cost_pending_without_mangru_row():
    out = ss.assemble(_inp())
    html = ss.render_steps(out, RND, token="t", rounds=[RND])
    assert '<span title="비용 집계가 아직 이 세션을 읽지 않았다">집계 전</span> ▸</summary>' in html
    assert "—" not in html.split('class="sl-sum"')[1]


def test_expanded_summary_shows_round_and_total_and_basis():
    """펼친 요약은 이번 회차와 전 회차 합, 산정 기준을 함께 적는다(이슈 #20209)."""
    m = {"estimated_cost_usd": 1.5, "sub_cost_usd": 0.3, "output_tokens": 9, "cache_read_tokens": 119991,
         "updated_at": "2026-10-12 05:30:00"}
    out = ss.assemble(_inp(mangru=m))
    total = sl.CostTotal(80.7, 13, 1, 2, 2_200_000)
    html = ss.render_steps(out, RND, token="t", rounds=[RND], cost_text="합 $80.7", cost_total=total)
    assert "합 $80.7 ▸</summary>" in html
    assert "이번 회차 $1.8(120K) · 13회차 합 $80.7 이상(2.2M) · 집계 전 회차 1개 빠짐" in html
    assert "단가를 못 찾은 모델이 든 회차 2개" in html
    assert sl.COST_BASIS in html and "추정치" in sl.COST_BASIS and "agmon" not in sl.COST_BASIS.lower()
    assert "단가를 못 찾은 모델이 들어 이 금액은" not in html        # 이번 회차는 단가가 다 있다
    one = ss.render_steps(out, RND, token="t", rounds=[RND], cost_total=sl.CostTotal(1.8, 1, 0, 0))
    assert "회차 합" not in one
    timed = ss.render_steps(out, RND, token="t", rounds=[RND], cost_total=total._replace(run=300))
    assert "13회차 합 $80.7 이상(2.2M) · 돈 시간 합 5시간 · 집계 전 회차 1개 빠짐" in timed      # 이슈 #20485 5-1 — 머리의 시간은 이번 회차 것


def test_cost_basis_and_unpriced_come_from_provider_row():
    """기준 문구 뒤에는 제공자가 그 행에 단 기준이 붙고, 단가 못 찾음 표시가 있으면 비용이 0 이 아니어도 한 줄이 선다
    (이슈 #20211). 본체 문구에는 집계기 이름이 없다(사람 답 20209.4)."""
    assert "agmon" not in (sl.COST_BASIS + sl.COST_PENDING_TITLE).lower()
    m = {"estimated_cost_usd": 1.5, "sub_cost_usd": 0.3, "output_tokens": 9, "updated_at": "2026-10-12 05:30:00",
         "cost_basis": "가짜 집계기 단가표로 셌다.", "cost_unpriced_models": ["claude-zzz-9"]}
    html = ss.render_steps(ss.assemble(_inp(mangru=m)), RND, token="t", rounds=[RND])
    assert f"{sl.COST_BASIS} 가짜 집계기 단가표로 셌다." in html
    assert "단가를 못 찾은 모델이 들어 이 금액은 실제보다 적다" in html
    assert "$1.8 이상 ▸" in html and "본 세션 $1.5 이상 · 하위 에이전트 0개 $0.3<" in html      # 토큰을 안 쓴 쪽에는 안 붙는다
    zero = {**m, "estimated_cost_usd": 0, "sub_cost_usd": 0, "sub_output_tokens": 5, "sub_count": 1}
    html = ss.render_steps(ss.assemble(_inp(mangru=zero)), RND, token="t", rounds=[RND, RND],
                           cost_total=sl.CostTotal(4.0, 2, 0, 1, 20))
    assert "단가 모름 ▸" in html and "본 세션 단가 모름 · 하위 에이전트 1개 단가 모름<" in html
    assert "이번 회차 단가 모름(14) · 2회차 합 $4.0 이상(20)" in html and "$0.0" not in html
    assert sl._unpriced(m) and not sl._unpriced({**m, "cost_unpriced_models": []})
    assert sl._unpriced({"output_tokens": 3, "estimated_cost_usd": 0})          # 표시 없는 제공자의 옛 판정은 그대로


def test_quiet_round_watch_link_is_the_given_href():
    """관전 링크는 호출부가 바로가기 묶음에서 얻은 주소 그대로다(이슈 #1119) — 폴더 이름으로 짓지 않는다.
    주소가 없으면(워크트리가 하나로 안 정해짐) 링크도 없다."""
    out = ss.assemble(_inp())
    html = ss.render_steps(out, RND, token="t", rounds=[RND], quiet=True, watch="/live/i7-work")
    assert '<p class="sl-lk"><a href="/live/i7-work">관전 ▸</a></p>' in html
    assert 'class="sl-lk"' not in ss.render_steps(out, RND, token="t", rounds=[RND], quiet=True)
    assert 'class="sl-lk"' not in ss.render_steps(out, RND, token="t", rounds=[RND], watch="/live/i7-work")


def test_expanded_summary_links_to_usage_detail_from_the_start():
    """펼친 요약 끝에 토큰 사용량 상세(처음부터의 합)로 가는 길이 하나 선다(이슈 #20436). 번호 없는 회차는 안 선다."""
    out = ss.assemble(_inp())
    html = ss.render_steps(out, RND, token="t", rounds=[RND])
    tail = html.split('class="sl-sum"')[1]
    assert f'<a class="sl-us" href="/usage?issue={int(RND.iid)}&amp;days=all">' in tail
    assert ss.USAGE_LABEL in tail and "data_usage" in tail
    assert ss._usage_link(RND._replace(iid=None)) == "" and ss._usage_link(RND._replace(iid="x1")) == ""
