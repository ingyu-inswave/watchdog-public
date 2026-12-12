"""이슈 #1795 — 판 밖 등록 결정에 「이어서 처리」 보기를 더한다.

보기가 「등록 · 기록만」 둘뿐이라 답이 「등록」이어도 세션은 이슈만 만들고 끝났고, 아무도 띄우지 않아 묻혔다 —
처리 줄로 추적되는 등록 37건 가운데 10건이 세션 없이 1~5일 열려 있었다(2026-11-15 tracker.db 실측). 그래서
보기를 넷으로 넓혀 이어서 처리하는 둘을 앞에 두고(이 판에서 이어서 고친다 · 등록하고 이 판 머지 뒤 바로 띄운다),
닫기 그물(#1609)이 「이 판에서」 답에도 처리 줄을 요구하게 했다.

축: ① 「이 판에서」 답 판별 자 ② 닫기 게이트 — 보기마다의 거절·통과와 처리 줄 뒤 통과 ③ 새 보기 이름이 등록 답
판별에 걸리는 방향 ④ 「머지 뒤 바로 띄운다」 꼴(독립 이슈 + 확정 선행 + wait:merge)이 머지 워커에 잡히고 다음 판으로는
안 잡힌다 ⑤ 가르치는 세 곳의 보기 이름이 글자 그대로 같다 ⑥ 등록 폼의 wait:merge 태그가 저장된다 ⑦ 닫기 거절문이
머지 착지 여부로 안내를 가르고 CLI 상한 안에 든다 ⑧ 판 밖 발사 세션 글이 기본값 「머지 뒤 바로 띄운다」를 막는다.
"""
import importlib.machinery
import importlib.util
import json
import os
import re

import pytest

import batch
import issues
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 보기 이름 넷 — 발사 지시문·diff-report 거절문·session-report SKILL.md 가 글자 그대로 같아야 한다.
NAMES = ("이 판에서 이어서 고친다", "후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다",
         "후속 이슈로 등록만 해 둔다", "기록만 남긴다")

ASK = ("[결정 필요] [판 밖 등록] 끊기 API 가 토큰 없이 200 을 낸다 — 화면 판 시험 중에 봤고 이 판은 화면만 고친다 — "
       "1) 이 판에서 이어서 고친다 — 이 판에 인증 검사가 더해진다 "
       "2) 후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다 — 머지되면 인증 판이 뜬다 "
       "3) 후속 이슈로 등록만 해 둔다 — 사람이 띄워야 뜬다 "
       "4) 기록만 남긴다 — 리포트에만 남는다 · 기본값(답 없으면): 2 · 미룰 일이 아니다")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _issue(conn):
    iid = tracker.create(conn, "화면 판", size="M")
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
                 (iid, "결과 리포트", 1, "2026-11-15T00:00:00"))
    conn.commit()
    return iid


def _ask(conn, iid, text=ASK):
    issues.handle_log(iid, _form(text=text, back=""))
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq DESC LIMIT 1",
                        (iid,)).fetchone()


def _answer(conn, d, opt, by="user"):
    opts = json.loads(d["options"])
    tracker.answer_decision(conn, d["id"], answer=f"{opt}) {opts[opt - 1]}", answer_opt=opt, by=by)


def _merged(conn, iid, state="merged"):
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                 " VALUES(?,?,?,?,?,?,?,?,?)",
                 (iid, "claude", f"i{iid}", "main", "초록", state, "", "2026-11-15T00:00:00", "2026-11-15T00:00:00"))
    conn.commit()


# ── ① 「이 판에서」 답 판별 자 ──────────────────────────────────────────

@pytest.mark.parametrize("ans", ["1) 이 판에서 이어서 고친다", "이 판에서 이어서 고친다 — 이 판에 인증 검사가 더해진다",
                                 "1) 이 판에 넣는다(조각 4 로)", "이판에서 고친다", "이 판에서 고쳤다",
                                 # 보기 밖 자유 답(리뷰 Minor) — 「즉시고침」은 1003.2 실측
                                 "즉시고침", "바로 고쳐", "이어서 고쳐", "이번 판에서 고쳐", "이 판 안에서 고쳐"])
def test_fix_here_answer_is_caught(ans):
    assert tracker.is_fix_here_answer(ans)


@pytest.mark.parametrize("ans", ["이 판에서는 하지 않는다",                 # 1353.4 답 실측 — 부정 꼴
                                 "2) 기록만 남긴다 — 이 판에서는 다루지 않는다",  # 설명 쪽 「이 판에서」는 답이 아니다
                                 "4) 기록만 남긴다", "이 판에서 안 고친다", "이 판에 포함하지 말고 기록만",
                                 "다음 판으로 미룬다(이 판에서는 시간이 없다)",
                                 "2) 후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다", "",
                                 "이 판에서는 기록만 남겨",
                                 # 보기 글(첫 ` — ` 앞)만 본다 — 설명 쪽 「이 판에서」에 부정 꼴이 없어도 답이 아니다
                                 "3) 후속 이슈로 등록만 해 둔다 — 이 판에서 할 일은 여기까지다"])
def test_non_fix_here_answer_is_skipped(ans):
    assert not tracker.is_fix_here_answer(ans)


# ── ③ 새 보기 이름이 등록 답 판별에 걸리는 방향 ─────────────────────────

@pytest.mark.parametrize("name,register,fix_here", [(NAMES[0], False, True), (NAMES[1], True, False),
                                                    (NAMES[2], True, False), (NAMES[3], False, False)])
def test_each_option_name_reads_as_intended(name, register, fix_here):
    """「등록하고 이 판 머지 뒤」의 「머지」는 `_REGISTER_NEG_RE` 의 「머지 (큐에) 등록」에 걸리면 안 된다 — 걸리면 그 답은
    처리 줄 없이 닫히고, 「판」 뒤에 「에」가 없어 「이 판에서」 답으로도 안 잡혀 그물이 통째로 빈다."""
    label = f"{name} — 결과"
    assert tracker.is_register_answer(label) is register
    assert tracker.is_fix_here_answer(label) is fix_here


# ── ② 닫기 게이트 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("opt,blocked", [(1, True), (2, True), (3, True), (4, False)])
def test_close_gate_by_option(conn, opt, blocked):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, opt)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert (code == 409) is blocked, text
    assert (tracker.get(conn, iid)["state"] == "done") is not blocked


def test_fix_here_line_lets_close_pass(conn):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and f"{iid}.{d['seq']}" in text and "→ 이 판: <커밋>" in text, text
    issues.handle_log(iid, _form(text=f"[판 밖 등록 처리] {iid}.{d['seq']} → 이 판: abc1234", back=""))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200, text


def test_free_text_fix_here_answer_is_gated(conn):
    """보기 번호 없이 자유 답으로 「이 판에서」라고 해도 같은 몫이다 — 1003.2 「즉시고침」처럼 보기 밖 답이 실제로 왔다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    tracker.answer_decision(conn, d["id"], answer="이 판에서 고쳐라", answer_opt=None, by="user")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 409


# ── ④ 「머지 뒤 바로 띄운다」 꼴 ─────────────────────────────────────────

def test_after_merge_option_wakes_on_merge_and_is_not_next_pan(conn):
    """독립 이슈 + 확정 선행 + `wait:merge` — 머지 워커가 이 판 머지 뒤 깨우고, 이 판의 「다음 판」으로는 안 잡힌다."""
    pan = tracker.create(conn, "이 판", size="M")
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    assert tracker.add_dep(conn, new, pan) is None
    assert conn.execute("SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
                        (new, pan)).fetchone()[0] == 0
    waiting, held = batch.merge_waiters(conn, pan)
    assert [r["id"] for r in waiting] == [new] and held == []
    assert issues._next_open_pan(conn, pan) is None


def test_child_form_would_be_read_as_next_pan(conn):
    """버린 꼴의 대조 — 같은 후속을 자식(`issue-followup --wait-merge`)으로 걸면 이 판 다음 회차가 그것을 「다음 판」으로
    읽는다. 이 차이가 「머지 뒤 바로 띄운다」를 독립 이슈로 거는 까닭이다(#768 설계서의 부작용)."""
    pan = tracker.create(conn, "이 판", size="M")
    child = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge", parent_id=pan)
    assert [r["id"] for r in batch.merge_waiters(conn, pan)[0]] == [child]
    assert issues._next_open_pan(conn, pan)["id"] == child


def test_api_dep_from_a_session_is_a_confirmed_dep(conn):
    """`issue-new --dep` 의 둘째 호출(`POST /api/issues/<id>` 의 `dep`)은 세션 출처여도 확정 선행(proposed=0)이다 —
    제안(proposed=1)으로 접히면 `merge_waiters` 가 안 본다."""
    pan = tracker.create(conn, "이 판", size="M")
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    tracker.set_src("cli", "issue-new", "")
    try:
        code = issues.handle_api_update(new, {"dep": [str(pan)]})[0]
    finally:
        tracker.clear_src()
    assert code == 200
    assert conn.execute("SELECT proposed FROM issue_dep WHERE issue_id=? AND dep_id=?",
                        (new, pan)).fetchone()[0] == 0
    assert [r["id"] for r in batch.merge_waiters(conn, pan)[0]] == [new]


# ── ⑤ 가르치는 세 곳의 보기 이름 ────────────────────────────────────────

def _read(*parts):
    with open(os.path.join(WD, *parts), encoding="utf-8") as f:
        return f.read()


def _diff_report_refusal():
    spec = importlib.util.spec_from_file_location("diff_report_1795", os.path.join(WD, "diff-report", "diff_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(SystemExit) as e:
        mod.check_next_register_asks([("판 밖", "[판 밖 등록] 끊기 API 등록 여부")])
    return str(e.value.code)


def _ask_examples(text):
    """issue-ask 판 밖 등록 꼴(#2373) — `--register … --opt "<이름> => …" … --pick N` 을 (보기 이름들, 기본값)으로."""
    out = []
    for m in re.finditer(r"issue-ask <이슈(?:번호)?> --register\b.*?--pick (\d)", text, re.S):
        names = [n.strip() for n in re.findall(r'--opt "([^"=]+?)\s*=>', m.group(0))]
        out.append((names, int(m.group(1))))
    return out


def _taught_examples():
    ask = r"\[결정 필요\] \[판 밖 등록\]"
    skill = _read("claude-plugin", "skills", "session-report", "SKILL.md")
    lines = {
        "diff-report --next": _ask_examples(_diff_report_refusal()),
        "session-report SKILL.md": _ask_examples(skill),
    }
    # 발사문 `_SPAWN_RULE` 은 전체 명령 꼴을 session-report ⑤ 로 미뤘다(이슈 #20344) — 보기 이름만 따로 잰다.
    for where, src in (("diff-report --next", _diff_report_refusal()),
                       ("session-report SKILL.md", skill)):
        for ex in re.findall(rf"[\"']({ask}[^\"'\n]*)[\"']", src):      # 한 줄 꼴이 남아 있으면 그것도 잰다
            d = tracker.parse_decision(ex)
            lines[where].append(([re.split(r"\s+—\s+", o, maxsplit=1)[0] for o in d["options"]], d["default_opt"]))
    return lines


def test_taught_option_names_match_everywhere():
    for where, exs in _taught_examples().items():
        assert exs, where
        for names, default in exs:
            assert names == list(NAMES), (where, names)
            # 기본값은 이어서 처리하는 두 보기 중 하나다 — 「등록만」·「기록만」이 기본값이면 답이 없을 때 묻힌다.
            assert default in (1, 2), (where, default)


def test_spawned_session_text_names_the_same_options():
    for name in NAMES:
        assert f"「{name}」" in issues._SPAWN_FORBID, name
        assert f"「{name}」" in issues._SPAWN_RULE, name


# ── ⑥ 등록 폼의 wait:merge 태그 ─────────────────────────────────────────

def test_create_form_keeps_wait_merge_tag(conn):
    """`issue-new --tags wait:merge` 와 같은 요청(CLI 출처·req none) — 태그가 그대로 저장돼야 머지 워커가 깨운다."""
    tracker.set_src("cli", "issue-new", "")
    try:
        code, _body, loc = issues.handle_create({"title": ["판 밖 후속 1795"], "size": ["S"], "tags": ["wait:merge"],
                                                 "req": ["none"], "back": ["/issues"]})
    finally:
        tracker.clear_src()
    assert code == 200 and "added=" in loc, loc
    row = conn.execute("SELECT tags FROM issue_task WHERE title=?", ("판 밖 후속 1795",)).fetchone()
    assert batch.WAIT_MERGE_TAG in row["tags"].split(",")


# ── ⑦ 닫기 거절문 ──────────────────────────────────────────────────────

def test_refusal_points_to_wait_merge_before_the_merge_lands(conn):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 2)
    _merged(conn, iid, state="waiting")       # 머지 큐에 올렸지만 아직 착지 전
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and f"--dep {iid} --tags wait:merge" in text and "issue-launch" not in text, text


def test_refusal_points_to_launch_after_the_merge_landed(conn):
    """착지한 판에 `wait:merge` 를 걸게 하면 깨울 머지가 다시 오지 않아 영영 안 뜬다 — 그때는 바로 띄우게 한다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 2)
    _merged(conn, iid)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "issue-launch <새 번호>" in text and "--tags wait:merge" not in text, text


@pytest.mark.parametrize("state", [None, "failed"])
def test_refusal_without_a_pending_merge_offers_both_paths(conn, state):
    """닫는 판에 기다리는 머지 요청이 없으면(요청 없음·실패만) 머지가 뒤따를지는 세션만 안다 — 머지할 브랜치가 없는
    판에 `wait:merge` 만 안내하면 그 후속은 영영 안 뜬다(독립 확인 1회차). 두 길을 함께 적는다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 2)
    if state:
        _merged(conn, iid, state=state)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "기다리는 머지 요청이 없다" in text, text
    assert f"--dep {iid} --tags wait:merge" in text and "issue-launch <새 번호>" in text, text


def _load_close_cli():
    path = os.path.join(WD, "bin", "issue-close")
    spec = importlib.util.spec_from_loader("close_cli_1795", importlib.machinery.SourceFileLoader("close_cli_1795", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("state", [None, "waiting", "merged"])
def test_worst_case_refusal_fits_the_cli_cap(conn, state):
    """갈래가 하나 늘어도 `bin/issue-close` 가 자르는 상한 안에 든다 — 잘리면 아래 명령이 먼저 사라진다(리뷰 C1).
    머지 상태마다 안내 길이가 달라 셋 다 잰다(가장 긴 것은 기다리는 요청이 없을 때다)."""
    iid = _issue(conn)
    for k in range(issues.DECISION_HEADS_MAX + 2):
        d = _ask(conn, iid, ASK.replace("끊기 API 가", f"끊기 API {k} " + "가" * 90 + " 가"))
        _answer(conn, d, 2)
    if state:
        _merged(conn, iid, state=state)
    text = issues._registered_gate(conn, iid, "/" + "b" * 119)
    assert text.endswith("그리고 같은 명령으로 다시 닫아라.")
    assert len(text) < _load_close_cli().MAX_ERR_CHARS, len(text)


# ── ⑧ 판 밖 발사 세션 ──────────────────────────────────────────────────

def test_spawned_session_text_forbids_launch_default():
    """판 밖 발사로 뜬 세션이 기본값을 「머지 뒤 바로 띄운다」로 두면 답 없이 흘러 판 밖 발사가 사람 없이 이어진다."""
    text = issues._SPAWN_FORBID
    assert "기본값을 「머지 뒤 바로 띄운다」로 두지 마라" in text
    # 보기마다 처리 명령은 session-report ⑤ 가 정본이다(이슈 #20344) — 발사문은 그 자리를 가리킨다.
    skill = _read("claude-plugin", "skills", "session-report", "SKILL.md")
    assert "--dep <이슈> --tags wait:merge" in skill and "issue-launch <새 번호>" in skill
    assert "watchdog:session-report` ⑤" in issues._REGISTER_HANDLING
    assert issues._REGISTER_HANDLING in text and issues._REGISTER_HANDLING in issues._SPAWN_RULE


# ── 리뷰 반영 I1 — 머지 재개가 독립 대기자를 이 판의 발사 옵션으로 띄운다 ──────────

def _launch_row(conn, iid, skip=1, model="opus", effort="high"):
    conn.execute("INSERT INTO issue_session(issue_id,tmux,bg_id,origin,skip_perms,model,effort,created)"
                 " VALUES(?,?,?,?,?,?,?,?)", (iid, "", "abcd1234", "launch", skip, model, effort,
                                               "2026-11-15T00:00:00"))
    conn.commit()


def _resume_seen(conn, monkeypatch, pan):
    seen = {}

    def fake(conn_, iid, opts, auto_next=False, why="", by="", kind=""):
        seen[iid] = {k: (opts or {}).get(k) for k in ("skip_perms", "model", "effort")}
        return "launched (가짜)"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    batch.resume_on_merge(pan, "abcdef1234567", "i-pan", conn=conn)
    return seen


def test_merge_resume_borrows_the_merged_pans_launch_options(conn, monkeypatch):
    """발사분 없는 독립 대기자가 설정 기본값(권한 생략 0)으로 떠 권한 프롬프트에 서지 않는다 — 자식과 같은 옵션이다."""
    pan = tracker.create(conn, "이 판", size="M")
    _launch_row(conn, pan)
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    tracker.add_dep(conn, new, pan)
    child = tracker.create(conn, "자식", size="S", tags="wait:merge", parent_id=pan)
    seen = _resume_seen(conn, monkeypatch, pan)
    want = {"skip_perms": 1, "model": "opus", "effort": "high"}
    assert seen[new] == want and seen[child] == want


def test_merge_resume_keeps_the_waiters_own_launch_options(conn, monkeypatch):
    pan = tracker.create(conn, "이 판", size="M")
    _launch_row(conn, pan)
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    tracker.add_dep(conn, new, pan)
    _launch_row(conn, new, skip=0, model="sonnet", effort="medium")
    assert _resume_seen(conn, monkeypatch, pan)[new] == {"skip_perms": 0, "model": "sonnet", "effort": "medium"}


# ── 리뷰 반영 I2·재리뷰 N1 — 기다릴 머지가 이미 끝났으면 wait:merge 는 두고 띄우는 길을 알린다 ──────

def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def test_dep_on_a_closed_pan_is_refused(conn):
    """안내가 기대는 전제 — 선행으로 거는 판은 늘 열려 있다(닫힌 판이면 API 가 거절한다)."""
    pan = tracker.create(conn, "이 판", size="M")
    _merged(conn, pan)
    tracker.update(conn, pan, state="done")
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    assert issues.handle_api_update(new, {"dep": [str(pan)]})[0] == 400


def test_dep_on_a_merged_but_open_pan_waits_for_its_next_merge(conn, monkeypatch):
    """1차 머지 뒤 2차 작업 중인 판(재리뷰 N1) — 태그를 두고 사실을 알리며, 2차 머지가 그 후속을 깨운다."""
    pan = tracker.create(conn, "이 판", size="M")
    _merged(conn, pan)
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge,keep:me")
    code, body = issues.handle_api_update(new, {"dep": [str(pan)]})[:2]
    assert code == 200, body
    assert "wait:merge" in _tags(conn, new)
    note = json.loads(body)["note"]
    assert "그대로 둔다" in note and "뗐다" not in note
    assert f"/issue set {new} --tags 'keep:me' 뒤 " in note and note.endswith(f"/issue-launch {new}")
    _merged(conn, pan)
    assert new in _resume_seen(conn, monkeypatch, pan)


def test_dep_on_a_parent_still_unmerged_keeps_wait_merge_silently(conn):
    """선행은 머지됐어도 부모가 머지 전이면 부모의 머지가 깨운다 — 태그도 안내도 그대로다."""
    parent = tracker.create(conn, "부모 판", size="M")
    pan = tracker.create(conn, "선행 판", size="M")
    _merged(conn, pan)
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge", parent_id=parent)
    code, body = issues.handle_api_update(new, {"dep": [str(pan)]})[:2]
    assert code == 200 and "wait:merge" in _tags(conn, new) and "note" not in json.loads(body)


@pytest.mark.parametrize("state", ["waiting", "running"])
def test_dep_on_a_queued_pan_keeps_wait_merge(conn, state):
    pan = tracker.create(conn, "이 판", size="M")
    _merged(conn, pan, state=state)
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    code, body = issues.handle_api_update(new, {"dep": [str(pan)]})[:2]
    assert code == 200 and "wait:merge" in _tags(conn, new) and "note" not in json.loads(body)


def test_dep_keeps_wait_merge_while_another_wait_is_unmerged(conn):
    """확정 선행이 둘이면 남은 쪽의 머지가 깨운다 — 하나가 끝났다고 떼면 그 머지를 놓친다."""
    done_pan = tracker.create(conn, "끝난 판", size="M")
    _merged(conn, done_pan)
    open_pan = tracker.create(conn, "아직 판", size="M")
    new = tracker.create(conn, "판 밖 후속", size="S", tags="wait:merge")
    tracker.add_dep(conn, new, open_pan)
    code, body = issues.handle_api_update(new, {"dep": [str(done_pan)]})[:2]
    assert code == 200 and "wait:merge" in _tags(conn, new) and "note" not in json.loads(body)


def _load_issue_new():
    path = os.path.join(WD, "bin", "issue-new")
    spec = importlib.util.spec_from_loader("issue_new_1795", importlib.machinery.SourceFileLoader("issue_new_1795", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _issue_new_err(monkeypatch, capsys, payload):
    """가짜 서버 응답 `payload` 로 `issue-new --dep 7 --tags wait:merge` 를 돌려 (첫 표준출력 줄, 표준에러 줄 목록)."""
    cli = _load_issue_new()

    class _Resp:
        headers = {"Location": "/issues?added=42"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(payload).encode()

    class _Opener:
        def open(self, req, timeout=None):
            return _Resp()

    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda *a: _Opener())
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda req, timeout=None: _Resp())
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    cli.main(["issue-new", "제목", "--size", "S", "--dep", "7", "--tags", "wait:merge"])
    out = capsys.readouterr()
    return out.out.splitlines()[0], out.err.splitlines()


def test_issue_new_prints_the_release_note(monkeypatch, capsys):
    """issue-new 는 `--now` 없이 늘 `issue-launch` 줄을 찍는다 — 안내 줄 자체가 실렸는지를 재야 한다(재리뷰 N2)."""
    note = "#7 의 머지가 끝나고 닫혀 깨울 머지가 다시 오지 않는다 — #42 의 wait:merge 를 뗐다."
    first, with_note = _issue_new_err(monkeypatch, capsys, {"id": 42, "note": note})
    assert first == "#42 http://ops.example/issues/42"
    _first, without = _issue_new_err(monkeypatch, capsys, {"id": 42})
    assert [ln for ln in with_note if ln not in without] == [note]
    assert len(with_note) == len(without) + 1


# ── 리뷰 반영 I3 — 「이 판에서」 답이 머지 큐 등록 뒤에 오면 후속으로 돌린다 ─────────────

@pytest.mark.parametrize("state", ["waiting", "merged"])
def test_fix_here_refusal_turns_to_a_followup_once_queued(conn, state):
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    _merged(conn, iid, state=state)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "이미 머지 큐에 올라" in text and "→ 이 판: <커밋>" not in text, text


def test_fix_here_refusal_after_a_failed_merge_points_at_this_branch(conn):
    """머지가 실패한 브랜치는 더 얹고 다시 올릴 수 있다 — 큐에 「올라 있는」 것이 아니다."""
    iid = _issue(conn)
    d = _ask(conn, iid)
    _answer(conn, d, 1)
    _merged(conn, iid, state="failed")
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "→ 이 판: <커밋>" in text, text
