"""코드 코멘트 보내기(이슈 #746) — 다듬기·글·받는 쪽·전달 갈래."""
import subprocess
import time

import pytest

import codeinbox
import codesend
import dispatch
import sessionchat
from test_codecache import _g  # noqa: E402,F401 — 헬퍼 재사용(git 커맨드)
from test_codeview import changes_wt  # noqa: E402,F401 — fixture 재사용(저장소+워크트리)

SID = "0f0e0d0c-1111-4222-8333-944455556666"
OTHER = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture(autouse=True)
def _inbox(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CODE_INBOX", str(tmp_path / "inbox"))


def _payload(**over):
    p = {"items": [{"repo": "edge", "ref": "feat", "sha": "a" * 40, "wt": True, "path": "src/a.py",
                    "start": 2, "end": 3, "snippet": "x = 1\ny = 2", "note": "이름을 바꿔라",
                    "seen": "17:39:00"}],
         "note": "전체 지시", "target": {"mode": "session", "sid": SID, "bg": "abcd1234"}}
    p.update(over)
    return p


def test_items_max_sot_is_codeinbox():
    """fix round 1, 판정 P47 — 곳 수 상한은 `codeinbox.ITEMS_MAX` 하나가 SOT 다. 값이
    같다는 것만 재면(`==`) 두 모듈이 각자 20 을 따로 적어도 초록이라 SOT 가 하나라는
    계약을 안 지킨다 — `codeinbox.ITEMS_MAX` 를 바꾼 뒤 `codesend` 를 다시 불러(reload)
    `codesend.ITEMS_MAX` 도 **같이** 바뀌는지(= `codesend` 가 그 이름을 참조만 하는지)
    직접 재확인한다. `monkeypatch` 는 테스트 함수가 끝난 **뒤**에야 되돌리므로, 여기선
    직접 저장·복원한다 — 안 그러면 finally 에서 되살리는 reload 가 아직 3 인 값을
    다시 읽어 복원이 안 된다."""
    import importlib
    assert codesend.ITEMS_MAX == codeinbox.ITEMS_MAX
    original = codeinbox.ITEMS_MAX
    codeinbox.ITEMS_MAX = 3
    try:
        importlib.reload(codesend)
        assert codesend.ITEMS_MAX == 3
    finally:
        codeinbox.ITEMS_MAX = original
        importlib.reload(codesend)   # 다음 테스트를 위해 정상 상수로 되돌린다
    assert codesend.ITEMS_MAX == original == 20


def test_issue_of_reads_the_launch_naming():
    assert codesend.issue_of("worktree-i746-code-live-window") == 746
    assert codesend.issue_of("feat", "/x/.worktrees/i720-site-a-menu-filter") == 720
    assert codesend.issue_of("develop") is None


def test_clean_trims_and_rejects_bad_shapes():
    assert codesend.clean(_payload())["items"][0]["start"] == 2
    with pytest.raises(ValueError):
        codesend.clean(_payload(items=[]))
    with pytest.raises(ValueError):
        codesend.clean(_payload(target={"mode": "nope"}))
    bad = _payload()
    bad["items"][0]["end"] = 1
    with pytest.raises(ValueError):
        codesend.clean(bad)
    big = _payload()
    big["items"] = big["items"] * 50
    assert len(codesend.clean(big)["items"]) == codesend.ITEMS_MAX


def test_render_carries_refs_notes_and_snippets():
    full, short = codesend.render(codesend.clean(_payload()), now=0)
    assert "src/a.py:2-3 · edge@feat (작업 트리, 17:39:00 기준)" in full
    assert "메모: 이름을 바꿔라" in full and "전체 메모: 전체 지시" in full and "x = 1" in full
    assert "x = 1" not in short and "src/a.py:2-3" in short


def test_send_to_live_session_posts_and_logs_the_issue(monkeypatch):
    logged = []
    monkeypatch.setattr(codesend, "_log_issue", lambda conn, iid, t: logged.append((iid, t)))
    p = codesend.clean(_payload(target={"mode": "session", "sid": SID, "bg": "abcd1234", "issue": "746"}))
    # pid 있음 = 살아 있다(P51) — 없으면 409(멈췄다 — 이어 띄우기를 고르라)로 접힌다.
    code, obj = codesend.send(p, agents=[{"sid": SID, "id": "abcd1234", "pid": "12345"}], where={},
                              conn=object(), launch=None, resume=None)
    assert code == 200 and codeinbox.status(SID, obj["mid"])[0] == "pending"
    assert logged == [(746, f"[코드 코멘트] 1곳 → 세션 abcd1234 (우편 {obj['mid']})")]


def test_send_refuses_an_unknown_session_but_trusts_a_where_record():
    p = codesend.clean(_payload())
    assert codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=None)[0] == 409
    code, _ = codesend.send(p, agents=[], where={SID: {"cwd": "/w", "at": "2026-09-23T10:00:00"}},
                            conn=None, launch=None, resume=None)
    assert code == 200


def test_log_and_launch_need_an_issue_and_resume_needs_the_spike(monkeypatch):
    p = codesend.clean(_payload(target={"mode": "log"}))
    assert codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=None)[0] == 400
    monkeypatch.setattr(codesend, "RESUME_OK", False)
    p = codesend.clean(_payload(target={"mode": "resume", "bg": "abcd1234"}))
    assert codesend.send(p, agents=[], where={}, conn=None, launch=None,
                         resume=lambda b, t: (True, ""))[0] == 409


def test_targets_rank_sessions_inside_the_worktree_first(tmp_path):
    wt = tmp_path / "wt"
    (wt / "sub").mkdir(parents=True)
    agents = [{"sid": OTHER, "id": "11111111", "name": "밖", "cwd": str(tmp_path), "pid": "1"},
              {"sid": SID, "id": "22222222", "name": "안", "cwd": "/launch/elsewhere", "pid": "2"}]
    where = {SID: {"cwd": str(wt / "sub"), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}}
    rows = codesend.targets(str(wt), agents, where, [])
    assert [(r["name"], r["why"]) for r in rows] == [("안", "이 워크트리에서 도는 중"), ("밖", "다른 세션")]


def test_targets_offer_fresh_where_only_sessions(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    now = time.time()
    where = {SID: {"cwd": str(wt), "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))},
             OTHER: {"cwd": str(wt), "at": "2020-01-01T00:00:00"}}
    rows = codesend.targets(str(wt), [], where, [], now=now)
    assert [r["sid"] for r in rows] == [SID] and rows[0]["mode"] == "session"


# ── P11: 가장 구체적인(최長-prefix) 워크트리만 세션의 주인이다 ──────────────────
# trunk(본 체크아웃)는 자기 아래에 중첩 워크트리를 폴더로 담고 있어, 단순 접두
# 비교면 trunk 페이지가 남의 워크트리에서 도는 세션까지 가로챈다.

def test_targets_trunk_page_does_not_claim_a_nested_worktree_session(tmp_path):
    trunk = tmp_path / "trunk"
    nested = trunk / ".worktrees" / "other-branch"
    nested.mkdir(parents=True)
    agents = [{"sid": SID, "id": "22222222", "name": "안", "cwd": str(nested), "pid": "1"}]
    rows = codesend.targets(str(trunk), agents, {}, [], other_worktrees=[str(nested)])
    assert rows == [{"sid": SID, "bg": "22222222", "name": "안", "state": "",
                     "why": "다른 세션", "mode": "session"}]


def test_targets_other_worktrees_default_keeps_old_behaviour(tmp_path):
    """양 상태 — `other_worktrees` 를 안 주면(기존 호출자) 예전처럼 접두만 본다."""
    wt = tmp_path / "wt"
    wt.mkdir()
    agents = [{"sid": SID, "id": "22222222", "name": "안", "cwd": str(wt), "pid": "1"}]
    rows = codesend.targets(str(wt), agents, {}, [])
    assert rows[0]["why"] == "이 워크트리에서 도는 중"


# ── P22·P34: 감독자가 멈춘 세션은 `session` 대상이 아니라 `resume` 대상이다 ──────

def test_targets_offers_a_done_agent_row_as_resume_when_allowed(tmp_path, monkeypatch):
    """리뷰 재라운드 M2(판정 P34 분명화) — 멈춘 행의 사유는 「도는 중」을 절대
    안 쓰고(스스로 모순되는 문구를 피한다), state 철자는 하나(`stopped`)로
    모은다 — 입력(agents 원행)은 CLI 그대로 `done` 이어도 출력은 이 모듈의
    판단인 `stopped` 다. **판정 근거는 P51 — pid 가 없다는 것**이지 `state`
    철자가 아니다(아래 `pid` 를 명시로 비워 둔다 — `test_targets_liveness_…`
    가 이 둘의 갈림을 직접 잰다)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    wt = tmp_path / "wt"
    wt.mkdir()
    agents = [{"sid": SID, "id": "abcd1234", "name": "멈춘거", "cwd": str(wt), "state": "done", "pid": ""}]
    rows = codesend.targets(str(wt), agents, {}, [])
    assert len(rows) == 1
    assert rows[0]["mode"] == "resume" and rows[0]["state"] == "stopped"
    assert rows[0]["sid"] == SID and rows[0]["bg"] == "abcd1234"
    assert rows[0]["why"] == "이 워크트리의 멈춘 세션"
    assert "도는 중" not in rows[0]["why"]
    assert "(멈춤)" in rows[0]["name"]


def test_targets_stopped_labels_never_say_running_and_cover_all_three_buckets(tmp_path, monkeypatch):
    """리뷰 재라운드 M2 — 멈춘 행의 사유가 스스로 모순되지 않는지(도는 중 없음)
    세 버킷(워크트리 안·이슈·그 밖) 전부를 잰다. 「이 브랜치 이슈의 멈춘 세션」
    은 agents 행이든 합성 행이든 **글자가 같아야** 한다(전엔 agents 행만
    「이 브랜치 이슈의 세션 (멈춤)」으로 갈렸다 — M2 의 둘째 결함). 셋 다
    `pid` 를 명시로 비워 둔다 — 판정 근거는 P51(pid 없음)이지 `state` 가 아니다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    wt = tmp_path / "wt"
    wt.mkdir()
    issue_bg = "cafe1234"
    agents = [
        {"sid": SID, "id": "abcd1234", "name": "안", "cwd": str(wt), "state": "done", "pid": ""},
        {"sid": OTHER, "id": issue_bg, "name": "이슈것", "cwd": "/elsewhere", "state": "done", "pid": ""},
        {"sid": "3b3c4d5e-1111-4222-8333-944455556666", "id": "22223333",
         "name": "남", "cwd": "/elsewhere", "state": "done", "pid": ""},
    ]
    rows = {r["sid"]: r for r in codesend.targets(str(wt), agents, {}, [issue_bg])}
    for r in rows.values():
        assert "도는 중" not in r["why"]
        assert r["state"] == "stopped"
    assert rows[SID]["why"] == "이 워크트리의 멈춘 세션"
    assert rows[OTHER]["why"] == "이 브랜치 이슈의 멈춘 세션"
    assert rows["3b3c4d5e-1111-4222-8333-944455556666"]["why"] == "다른 멈춘 세션"

    # 합성 행(순수 이슈 이력, agents 목록엔 없는 bg)도 같은 문구·같은 state 다.
    synth = codesend.targets(str(wt), [], {}, ["deadbeef"])
    assert synth[0]["why"] == "이 브랜치 이슈의 멈춘 세션" == rows[OTHER]["why"]
    assert synth[0]["state"] == "stopped" == rows[OTHER]["state"]


def test_targets_drops_a_done_agent_row_when_resume_is_unavailable(tmp_path, monkeypatch):
    """양 상태 — 이어 띄우기가 막혀 있으면(스파이크 빨강) 살릴 길이 없는 대상은
    아예 안 보인다. 「session」으로 내보내면 훅이 못 깨우는 세션 앞으로 우편이
    영원히 쌓인다(P22)."""
    monkeypatch.setattr(codesend, "RESUME_OK", False)
    wt = tmp_path / "wt"
    wt.mkdir()
    agents = [{"sid": SID, "id": "abcd1234", "name": "멈춘거", "cwd": str(wt), "state": "done", "pid": ""}]
    assert codesend.targets(str(wt), agents, {}, []) == []


# ── P51: 살았음은 pid 다 — state 철자("done"·"stopped" 등)와 무관하다 ───────────

def test_targets_liveness_is_the_pid_not_the_state_spelling(tmp_path, monkeypatch):
    """이슈 #746 P51(P18 양 상태) — `state` 철자가 무엇이든(`done`·`working`·
    `blocked` 등) pid 가 있으면 살아 있는 `session` 대상이고 「(멈춤)」이 절대
    안 붙는다. pid 가 없으면 `state` 가 `done` 이든 `stopped` 든 똑같이 멈춘
    `resume` 대상이다 — 옛 코드는 `state == "done"` 만 봐서 pid 있는 유휴
    세션(측정: done+pid 는 살아서 우편이 닿는다)을 「(멈춤)」으로 잘못
    가로챘다(codesend.py:192, 이 판 전)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    wt = tmp_path / "wt"
    wt.mkdir()
    agents = [
        {"sid": SID, "id": "11111111", "name": "유휴", "cwd": str(wt), "state": "done", "pid": "111"},
        {"sid": OTHER, "id": "22222222", "name": "끝남done", "cwd": str(wt), "state": "done", "pid": ""},
        {"sid": "3b3c4d5e-1111-4222-8333-944455556666", "id": "33333333",
         "name": "끝남stopped", "cwd": str(wt), "state": "stopped", "pid": ""},
    ]
    rows = {r["sid"]: r for r in codesend.targets(str(wt), agents, {}, [])}
    live = rows[SID]
    assert live["mode"] == "session" and live["why"] == "이 워크트리에서 도는 중"
    assert "(멈춤)" not in live["name"]
    for sid in (OTHER, "3b3c4d5e-1111-4222-8333-944455556666"):
        r = rows[sid]
        assert r["mode"] == "resume" and r["state"] == "stopped"
        assert "(멈춤)" in r["name"]


# ── P50: agents_all(--all)의 끝난(pid 없는) 행을 이어 띄우기 후보로 얹는다 ──────

def test_targets_agents_all_offers_only_the_newest_ended_rows_inside_the_worktree(tmp_path, monkeypatch):
    """이슈 #746 P50 — `agents_all`(--all)에서 온 끝난(pid 없는) 세션은 이
    워크트리 안인 것만, 최신 `ENDED_MAX`(3)개까지만 후보로 얹는다. 워크트리
    밖인 것·pid 있는 것은 하나도 안 낀다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    wt = tmp_path / "wt"
    wt.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    def _sid(n):
        return f"{n:08x}-1111-4222-8333-944455556666"

    live_sid = _sid(1)
    ended_inside = [{"sid": _sid(i), "id": f"{i:08x}", "name": f"e{i}", "cwd": str(wt),
                     "startedAt": str(1000 * i)} for i in range(2, 7)]      # 5개(2..6)
    ended_outside = {"sid": _sid(9), "id": "90000009", "name": "밖", "cwd": str(outside),
                     "startedAt": "9999999"}
    live_pid_row = {"sid": live_sid, "id": "00000001", "name": "삶", "cwd": str(wt), "pid": "1"}

    rows = codesend.targets(str(wt), [live_pid_row], {}, [],
                            agents_all=[live_pid_row, ended_outside] + ended_inside)

    resume_sids = {r["sid"] for r in rows if r["mode"] == "resume"}
    assert resume_sids == {_sid(4), _sid(5), _sid(6)}      # 최신 3개(startedAt 큰 순)
    assert live_sid not in resume_sids                      # pid 있는 행은 절대 안 낀다
    assert _sid(9) not in resume_sids                       # 워크트리 밖은 안 낀다
    live_row = next(r for r in rows if r["sid"] == live_sid)
    assert live_row["mode"] == "session"                    # agents_all 이 살아있는 행을 안 덮어쓴다


def test_targets_agents_all_does_not_duplicate_a_sid_already_in_the_live_list(tmp_path, monkeypatch):
    """agents_all 이 주는 pid 없는 행 중, 이미 살아있는 목록(agents)에서 같은
    sid 로 나온 것은 다시 안 얹는다(중복 방지) — 살아있는 목록 쪽이 이미
    권위 있는 행이다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    wt = tmp_path / "wt"
    wt.mkdir()
    dup_sid = "07070707-1111-4222-8333-944455556666"
    live_stopped = {"sid": dup_sid, "id": "07070707", "name": "이미멈춤", "cwd": str(wt),
                    "state": "done", "pid": ""}
    same_in_all = {"sid": dup_sid, "id": "07070707", "name": "이미멈춤", "cwd": str(wt),
                   "startedAt": "9999999"}
    rows = codesend.targets(str(wt), [live_stopped], {}, [], agents_all=[same_in_all])
    assert [r["sid"] for r in rows].count(dup_sid) == 1


def test_targets_where_only_loop_skips_a_sid_agents_all_shows_ended_even_past_the_cap(tmp_path):
    """이슈 #746 P51 — `ENDED_MAX` 컷에 밀려 resume 후보로도 안 뜬 sid 라도,
    `agents_all` 이 pid 없다고 밝힌 이상 where-only 로도 안 내놓는다(「session」
    으로 내놓으면 우편이 대기 중에 갇힌다) — 컷 여부와 무관하다. `agents_all`
    에 아예 없는(모르는) sid 는 그대로 제안한다(양 상태)."""
    wt = tmp_path / "wt"
    wt.mkdir()
    now = time.time()
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))

    def _sid(n):
        return f"{n:08x}-1111-4222-8333-944455556666"

    # 4개 다 이 워크트리 안, pid 없음 — ENDED_MAX=3 이라 가장 오래된 하나는
    # resume 후보에서 밀린다.
    ended = [{"sid": _sid(i), "id": f"{i:08x}", "name": f"e{i}", "cwd": str(wt),
             "startedAt": str(1000 * i)} for i in range(1, 5)]
    oldest_sid = _sid(1)            # startedAt 최소 → 컷 밖
    unknown_sid = OTHER             # agents_all 에 아예 없다
    where = {oldest_sid: {"cwd": str(wt), "at": at}, unknown_sid: {"cwd": str(wt), "at": at}}
    rows = codesend.targets(str(wt), [], where, [], now=now, agents_all=ended)
    resume_sids = {r["sid"] for r in rows if r["mode"] == "resume"}
    session_sids = {r["sid"] for r in rows if r["mode"] == "session"}
    assert oldest_sid not in resume_sids            # 컷 밖(ENDED_MAX)
    assert oldest_sid not in session_sids            # where-only 로도 안 뜬다(P51)
    assert unknown_sid in session_sids                # agents_all 이 모르면 그대로 제안


def test_targets_response_agents_ok_needs_both_queries_to_succeed():
    """이슈 #746 P50 — `agents_ok` 는 살아있는 목록(agents)과 --all(agents_all)
    **둘 다** 됐을 때만 참이다. --all 만 실패해도(agents_all=None) live 목록
    행은 그대로 실린다 — 반쪽 실패가 화면을 통째로 비우면 안 된다."""
    live_sid = "1a2b3c4d-1111-4222-8333-944455556666"
    agents = [{"sid": live_sid, "id": "deadbeef", "name": "세션", "cwd": "/x", "pid": "1"}]
    resp = codesend.targets_response("develop", "", agents, {}, None, agents_all=None)
    assert resp["agents_ok"] is False
    assert [r["sid"] for r in resp["rows"]] == [live_sid]        # live 행은 그대로 있다
    resp2 = codesend.targets_response("develop", "", agents, {}, None, agents_all=[])
    assert resp2["agents_ok"] is True


def test_send_session_mode_gates_on_pid_not_state_spelling():
    """이슈 #746 P51(옛 이름: test_send_to_a_done_session_points_at_resume) —
    살았음의 판정은 pid 다. pid 없는 행(예전엔 `state == "done"` 으로만 걸렀다)
    은 409 로 이어 띄우기를 가리키고, `done` 이라도 pid 있는 행(유휴)은 평범한
    200 이다(양 상태, P18)."""
    p = codesend.clean(_payload())
    code, obj = codesend.send(p, agents=[{"sid": SID, "id": "abcd1234", "state": "done", "pid": ""}],
                              where={}, conn=None, launch=None, resume=None)
    assert code == 409 and "이어" in obj["error"]

    code, obj = codesend.send(p, agents=[{"sid": SID, "id": "abcd1234", "state": "done", "pid": "999"}],
                              where={}, conn=None, launch=None, resume=None)
    assert code == 200 and codeinbox.status(SID, obj["mid"])[0] == "pending"


# ── P23·P33·P50: 이어 띄우기는 전체 sessionId 로만, id8 로 되돌아가지 않는다 ─────
# P50 — sid 를 이미 믿어도(P33) `--all` 행 조회는 여전히 필요하다: cwd 는 그
# 행에만 있다(세션은 제가 시작한 폴더에서만 이어질 수 있다).

def test_send_resume_trusts_a_given_sid_but_still_needs_the_all_row_for_cwd(monkeypatch, tmp_path):
    """옛 이름: test_send_resume_trusts_a_given_sid_without_an_all_lookup — "조회
    없이"는 P50 부터 더는 참이 아니다: sid 를 알아도 agents_all 이 없으면
    (None) 502 다(cwd 를 모른다)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    calls = []

    def fake_resume(sid, prompt, cwd):
        calls.append((sid, prompt, cwd))
        return True, "woke"
    folder = tmp_path / "session-cwd"
    folder.mkdir()
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=fake_resume,
                              agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}])
    assert code == 200 and obj["sid"] == SID
    assert calls == [(SID, codesend.RESUME_PROMPT, str(folder))]
    assert codeinbox.status(SID, obj["mid"])[0] == "pending"

    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=lambda s, t, c: pytest.fail("agents_all 없이 resume 이 불렸다"),
                              agents_all=None, agents_all_err="ssh 시간 초과")
    assert code == 502 and "시간 초과" in obj["error"]


def test_send_resume_with_a_given_sid_absent_from_agents_all_is_409():
    """sid 는 유효해도(SID_RE 통과) `--all` 행에 그 sid 가 없으면(이미 지워졌을
    수 있다) 409 다 — bg id8 로 되돌아가 찾지 않는다(P23/P33)."""
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=lambda s, t, c: pytest.fail("못 찾았는데 resume 이 불렸다"),
                              agents_all=[])
    assert code == 409 and "지워졌을" in obj["error"]


def test_send_resume_resolves_bg_via_agents_all_and_never_falls_back_to_it(monkeypatch, tmp_path):
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    folder = tmp_path / "cwd"
    folder.mkdir()

    def fake_resume(sid, prompt, cwd):
        assert codeinbox.SID_RE.match(sid), f"resume 이 UUID 가 아닌 값을 받았다: {sid!r}"
        assert cwd == str(folder)
        return True, ""
    p = codesend.clean(_payload(target={"mode": "resume", "bg": "abcd1234"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=fake_resume,
                              agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}])
    assert code == 200 and obj["sid"] == SID
    # 못 찾으면 409 — id8 로 되돌아가 부르지 않는다(resume 은 아예 안 불린다)
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=lambda s, t, c: pytest.fail("id8 로 되돌아갔다"),
                              agents_all=[])
    assert code == 409


# ── P50·P51·P52: 이어 띄우기 게이트 — 살아 있음·cwd 안전성은 우편 발송보다 먼저 ──

def test_send_resume_gates_on_pid_and_cwd_before_posting_any_mail(monkeypatch, tmp_path):
    """이슈 #746 P50·P51·P52 — 넷 다 `codeinbox.post` **앞**이다(우편이 남으면
    안 된다): 살아 있는 행(pid)·빈 cwd·안전하지 않은 cwd(공백)·없는 폴더. 넷
    다 `resume` 은 아예 안 불린다(응답에 mid 도 안 실린다)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    refuse = lambda s, t, c: pytest.fail("게이트를 통과해 resume 이 불렸다")
    missing = str(tmp_path / "no-such-dir")
    cases = [
        ("살아있음", {"id": "abcd1234", "sid": SID, "pid": "999", "cwd": str(tmp_path)}),
        ("빈 cwd", {"id": "abcd1234", "sid": SID, "cwd": ""}),
        ("공백 cwd", {"id": "abcd1234", "sid": SID, "cwd": str(tmp_path) + " x"}),
        ("없는 폴더", {"id": "abcd1234", "sid": SID, "cwd": missing}),
    ]
    for label, row in cases:
        p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
        code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                                  resume=refuse, agents_all=[row])
        assert code == 409, label
        assert "mid" not in obj, label
    assert not codeinbox.pending_any(SID)          # 정말 아무 우편도 안 남았다

    folder = tmp_path / "ok-cwd"
    folder.mkdir()
    calls = []

    def fake_resume(sid, prompt, cwd):
        calls.append((sid, prompt, cwd))
        return True, "woke"
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=fake_resume,
                              agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}])
    assert code == 200 and obj["sid"] == SID
    assert calls == [(SID, codesend.RESUME_PROMPT, str(folder))]


def test_send_resume_failure_is_502_but_the_mail_stays_pending(monkeypatch, tmp_path):
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    folder = tmp_path / "cwd"
    folder.mkdir()
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None,
                              resume=lambda s, t, c: (False, "boom"),
                              agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}])
    assert code == 502 and obj["mid"]
    assert codeinbox.status(SID, obj["mid"])[0] == "pending"


def _resumed(monkeypatch, tmp_path, resume):
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    sessionchat._waking.clear()
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    return codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=resume,
                         agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(tmp_path)}])


def test_send_resume_that_may_have_happened_is_not_a_failure(monkeypatch, tmp_path):
    """떴는지 모르는 것과 이미 도는 것(이슈 #20676). 우편은 어느 쪽이든 들어 있다."""
    def unsure(*a):
        raise subprocess.TimeoutExpired(["claude"], 20)
    code, obj = _resumed(monkeypatch, tmp_path, unsure)
    assert code == 502 and obj["unsure"] and obj["mid"] and "모른다" in obj["note"] and "실패" not in obj["note"]
    assert sessionchat.waking(SID)                      # 곧바로 또 띄우지 않는다
    code, obj = _resumed(monkeypatch, tmp_path, lambda *a: dispatch.Awake((False, "이미 돈다")))
    assert code == 200 and obj["ok"] and codeinbox.status(SID, obj["mid"])[0] == "pending"


def test_a_resume_that_gave_its_turn_keeps_the_mail_and_the_text(monkeypatch, tmp_path):
    """같은 이슈의 다른 띄우기가 먼저다(이슈 #20676). 조금 기다려 보고, 그래도 안 되면 우편은 한 통만 남고 곧바로 다시 보낼 수 있다."""
    turn = dispatch.Turn((False, "#1 의 세션을 먼저 띄우는 일이 있다 — 기다린다"))
    monkeypatch.setattr(sessionchat.time, "sleep", lambda s: None)
    got = [turn, (True, "woke")]
    assert _resumed(monkeypatch, tmp_path, lambda *a: got.pop(0))[1]["ok"] and got == []
    monkeypatch.setattr(codesend, "TURN_WAIT_S", 0)
    code, obj = _resumed(monkeypatch, tmp_path, lambda *a: turn)
    assert code == 200 and not obj["ok"] and "다음에 깨면 받는다" in obj["note"] and codeinbox.status(SID, obj["mid"])[0] == "pending"
    assert not sessionchat.waking(SID)


@pytest.mark.parametrize("mode", ["session", "resume"])
def test_mail_that_may_be_in_says_so_and_does_not_wake(monkeypatch, tmp_path, mode):
    def unsure(*a):
        raise dispatch.errand.Unsure("code_mail", 10, "w1: 보낸 뒤에 끊겼다. 됐는지 모른다")
    monkeypatch.setattr(dispatch, "post_code_mail", unsure)
    if mode == "resume":
        code, obj = _resumed(monkeypatch, tmp_path, lambda *a: pytest.fail("읽을 것이 있는지 모르는데 깨웠다"))
        assert not sessionchat.waking(SID)
    else:
        code, obj = codesend.send(codesend.clean(_payload()), agents=[{"sid": SID, "pid": 1}], where={}, conn=None, launch=None, resume=None)
    assert code == 502 and obj["unsure"] and obj["error"].startswith(sessionchat.UNSURE_FAIL)


def test_send_resume_exception_folds_to_502_with_sid_and_mid(monkeypatch, tmp_path):
    """리뷰 재라운드 I3(판정 P33) — `resume()` 이 예외를 던지면(subprocess
    타임아웃·OSError 등) 우편은 이미 들어갔다. `_launch_for_comment` 와 같은
    방식으로 (False, 사유) 로 접어야 HTML 500 으로 새지 않고 트레이가 mid 로
    「전달됨」 을 계속 쫓을 수 있다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    folder = tmp_path / "cwd"
    folder.mkdir()
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))

    def boom(sid, prompt, cwd):
        raise TimeoutError("20s timeout")
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=boom,
                              agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}])
    assert code == 502
    assert obj["sid"] == SID and obj["mid"]
    assert "다음에" in obj["note"] and "깨면" in obj["note"]
    assert codeinbox.status(SID, obj["mid"])[0] == "pending"


def test_send_resume_reports_a_failed_all_query_distinctly_from_not_found(monkeypatch):
    """리뷰 재라운드 I4 — `agents_all=None`(조회 자체가 실패, ssh 시간 초과 등)과
    `agents_all=[]`(물어봤는데 없다)를 같은 409 로 접으면, 못 물어본 것이 "이미
    지워졌다" 는 틀린 진단으로 둔갑한다. 조회 실패는 `resume()` 을 부르지도
    않는다(부를 sid 를 못 골랐다)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    p = codesend.clean(_payload(target={"mode": "resume", "bg": "abcd1234"}))
    refuse = lambda s, t, c: pytest.fail("sid 를 못 골랐는데 resume 이 불렸다")
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=refuse,
                              agents_all=None, agents_all_err="ssh 연결 시간 초과")
    assert code == 502 and "시간 초과" in obj["error"]
    code, obj = codesend.send(p, agents=[], where={}, conn=None, launch=None, resume=refuse,
                              agents_all=[])
    assert code == 409 and "지워졌을" in obj["error"]


# ── 이슈 #841: 이어 깨우기 가드(`guard`) — 우편 앞에서 거절한다 ──────────────────
# 가드 람다는 conn 을 안 본다. 실 구현은 `guard and conn is not None` 일 때만 가드를 부르므로
# 이 테스트들은 conn=None 꼴을 베끼지 않고 아무 객체(`object()`)를 넘긴다.

def test_send_session_mode_guard_refuses_before_posting_any_mail(monkeypatch):
    """세션 모드 — 가드는 `(conn, sid[:8], False)` 로 불린다(살아 있는 세션에 글을 넣는 길이라 깨우기가
    아니다). bg 는 바구니가 실어 온 값이 아니라 검증된 sid 의 앞 8자다(이슈 #841 PF-T6) — 여기 바구니의
    bg(`abcd1234`)는 sid 와 일부러 어긋나 있다. 바구니 값을 믿으면 다른 세션의 묶음으로 판정돼 조정 이슈의
    「현재 조정자만」 규칙을 비켜 간다. 거절이면 409 이고 우편·이슈 로그가 아무것도 안 남는다. 통과면
    평소처럼 간다(양 상태)."""
    logged = []
    monkeypatch.setattr(codesend, "_log_issue", lambda conn, iid, t: logged.append(t))
    conn, calls = object(), []

    def refuse(c, bg, resume):
        calls.append((c, bg, resume))
        return "막힘"
    p = codesend.clean(_payload(target={"mode": "session", "sid": SID, "bg": "abcd1234",
                                        "issue": "746"}))
    live = [{"sid": SID, "id": "abcd1234", "pid": "12345"}]
    code, obj = codesend.send(p, agents=live, where={}, conn=conn, launch=None, resume=None,
                              guard=refuse)
    assert (code, obj) == (409, {"error": "막힘"})
    assert calls == [(conn, SID[:8], False)]
    assert not codeinbox.pending_any(SID) and logged == []

    calls.clear()
    code, obj = codesend.send(p, agents=live, where={}, conn=conn, launch=None, resume=None,
                              guard=lambda c, bg, resume: calls.append((bg, resume)) or "")
    assert code == 200 and codeinbox.status(SID, obj["mid"])[0] == "pending"
    assert calls == [(SID[:8], False)] and len(logged) == 1


def test_send_session_mode_guard_falls_back_to_the_sid_prefix_without_a_bg():
    """바구니가 bg 를 안 실었어도(where 기록만 있는 세션) 가드는 세션 uuid 앞 8자로 묻는다 — 가드의 bg 는
    바구니 값과 상관없이 늘 sid 앞 8자다(위 테스트, 이슈 #841 PF-T6)."""
    calls = []
    p = codesend.clean(_payload(target={"mode": "session", "sid": SID, "bg": ""}))
    code, obj = codesend.send(p, agents=[], where={SID: {"cwd": "/w", "at": "2026-09-23T10:00:00"}},
                              conn=object(), launch=None, resume=None,
                              guard=lambda c, bg, resume: calls.append((bg, resume)) or "막힘")
    assert (code, obj) == (409, {"error": "막힘"}) and calls == [(SID[:8], False)]
    assert not codeinbox.pending_any(SID)


def test_send_resume_mode_guard_refuses_before_posting_mail_or_waking(monkeypatch, tmp_path):
    """resume 모드 — 가드는 `(conn, sid[:8], True)` 로 불린다(`--all` 행에서 푼 전체 sessionId 의 앞 8자,
    바구니의 bg 가 아니다). 거절이면 409 이고 우편도 깨우기도 없다. 통과면 우편이 가고 깨운다(양 상태)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    folder = tmp_path / "cwd"
    folder.mkdir()
    conn, calls, woke = object(), [], []

    def refuse(c, bg, resume):
        calls.append((c, bg, resume))
        return "막힘"
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    rows = [{"id": "abcd1234", "sid": SID, "cwd": str(folder)}]
    code, obj = codesend.send(p, agents=[], where={}, conn=conn, launch=None,
                              resume=lambda s, t, c: pytest.fail("가드가 거절했는데 resume 이 불렸다"),
                              agents_all=rows, guard=refuse)
    assert (code, obj) == (409, {"error": "막힘"})
    assert calls == [(conn, SID[:8], True)]
    assert not codeinbox.pending_any(SID)

    calls.clear()
    code, obj = codesend.send(p, agents=[], where={}, conn=conn, launch=None,
                              resume=lambda s, t, c: woke.append((s, c)) or (True, "woke"),
                              agents_all=rows,
                              guard=lambda c, bg, resume: calls.append((bg, resume)) or "")
    assert code == 200 and obj["sid"] == SID and codeinbox.status(SID, obj["mid"])[0] == "pending"
    assert calls == [(SID[:8], True)] and woke == [(SID, str(folder))]


def _resume_send(folder, resume, guard=None):
    """resume 모드 보내기 한 번 — 대상은 멈춘 세션 SID(작업 폴더 folder)다."""
    p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
    return codesend.send(p, agents=[], where={}, conn=object(), launch=None, resume=resume,
                         agents_all=[{"id": "abcd1234", "sid": SID, "cwd": str(folder)}],
                         guard=guard or (lambda c, bg, resume: ""))


def test_send_resume_mode_waits_while_another_wake_holds_the_session(monkeypatch, tmp_path):
    """이어 깨우기 자리(`sessionchat._claim_wake`, 이슈 #841 PF-T9) — 세션 대화나 조정자 호출이 그
    세션을 깨우는 중이면 우편도 깨우기도 없이 409 다. 둘 다 --resume 을 내면 같은 세션의 사본이
    뜬다(#746). 가드가 거절하면 자리를 잡지 않는다 — 거절된 요청이 남의 깨우기를 막으면 안 된다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)
    code, obj = _resume_send(tmp_path, lambda s, t, c: pytest.fail("거절했는데 깨웠다"),
                             guard=lambda c, bg, resume: "막힘")
    assert code == 409 and not sessionchat.waking(SID)
    assert sessionchat._claim_wake(SID)                       # 다른 요청이 그 세션을 깨우는 중
    code, obj = _resume_send(tmp_path, lambda s, t, c: pytest.fail("두 번 깨웠다"))
    assert (code, obj) == (409, {"error": sessionchat.WAKING_BUSY})
    assert not codeinbox.pending_any(SID)


@pytest.mark.parametrize("outcome, held", [("woke", True), ("refused", False), ("raised", False)])
def test_send_resume_mode_keeps_the_claim_only_after_a_wake(monkeypatch, tmp_path, outcome, held):
    """세션 대화와 같은 유예 규칙 — 깨웠으면 RESUME_GRACE_S 동안 자리를 쥐고(그동안 조정자 호출·세션
    대화는 그 세션을 다시 깨우지 않는다), 실패나 예외면 곧바로 놓는다."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)

    def resume(sid, prompt, cwd):
        if outcome == "raised":
            raise TimeoutError("ssh 시간 초과")
        return (outcome == "woke"), outcome
    code, obj = _resume_send(tmp_path, resume)
    assert code == (200 if held else 502) and sessionchat.waking(SID) is held


def test_send_launch_mode_hands_the_logged_comment_to_the_launcher(monkeypatch):
    """새 세션 모드 — 발사 콜백은 이슈 로그에 적은 코멘트 글을 `text=` 로 같이 받는다(이슈 #841: 조정
    이슈는 새 세션 대신 조정자를 불러 이 글을 사람 말로 싣는다). 응답의 note 는 콜백이 돌려준 줄이다."""
    logged, got = [], []
    monkeypatch.setattr(codesend, "_log_issue", lambda conn, iid, t: logged.append((iid, t)))

    def launch(conn, iid, text=""):
        got.append((iid, text))
        return True, "launched · cccccccc (1세대 이슈 조정 세션 — 글)"
    p = codesend.clean(_payload(target={"mode": "launch", "issue": "841"}))
    code, obj = codesend.send(p, agents=[], where={}, conn=object(), launch=launch, resume=None)
    assert (code, obj) == (200, {"ok": True, "mode": "launch", "issue": 841,
                                 "note": "launched · cccccccc (1세대 이슈 조정 세션 — 글)"})
    assert got == [(841, logged[0][1])] and "이름을 바꿔라" in got[0][1]


def test_send_resume_mode_guard_runs_after_the_other_gates(monkeypatch, tmp_path):
    """가드는 우편 앞이지만 살아 있음·cwd 게이트보다는 뒤다 — 이미 거절된 요청에는 불리지 않는다
    (가드의 판정은 잠금 정리로 세션 정지·알림 같은 부수효과를 낼 수 있다)."""
    monkeypatch.setattr(codesend, "RESUME_OK", True)

    def never(c, bg, resume):
        pytest.fail("앞선 게이트가 거절했는데 가드가 불렸다")
    cases = [("살아있음", {"id": "abcd1234", "sid": SID, "pid": "999", "cwd": str(tmp_path)}),
             ("없는 폴더", {"id": "abcd1234", "sid": SID, "cwd": str(tmp_path / "no-such-dir")})]
    for label, row in cases:
        p = codesend.clean(_payload(target={"mode": "resume", "sid": SID, "bg": "abcd1234"}))
        code, _ = codesend.send(p, agents=[], where={}, conn=object(), launch=None,
                                resume=None, agents_all=[row], guard=never)
        assert code == 409, label


def test_send_without_a_conn_never_calls_the_guard():
    """conn 이 없으면(DB 를 모르면) 가드를 건너뛴다 — 로그를 건너뛰는 `_log_issue` 와 같은 관례다."""
    p = codesend.clean(_payload())
    code, obj = codesend.send(
        p, agents=[{"sid": SID, "id": "abcd1234", "pid": "12345"}], where={}, conn=None,
        launch=None, resume=None, guard=lambda c, bg, resume: pytest.fail("conn 없이 가드가 불렸다"))
    assert code == 200 and codeinbox.status(SID, obj["mid"])[0] == "pending"


# ── P24: 대기자가 깨운 글은 Stop 훅 오류 틀로 온다 — 훅 오류가 아니라고 밝힌다 ───

def test_render_head_says_user_comment_not_hook_error():
    full, short = codesend.render(codesend.clean(_payload()), now=0)
    assert "훅 오류" in full and "사용자" in full
    assert "훅 오류" in short          # 머리는 short 에도 그대로 실린다


# ── 콘솔 경유 그물(라우트가 인자를 빠뜨려도 초록이 되지 않게) ───────────────────

def test_send_route_enforces_the_token_and_answers_json(monkeypatch):
    import json as _json
    import urllib.error
    import urllib.parse
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    # 운영과 같은 모양 — live_agents() 는 {bg_id: 행} dict 를 준다(리스트로 흉내 내면 dict 결함이 숨는다)
    # pid 있음 = 살아 있다(P51) — 없으면 세션 모드 send 가 409(멈췄다)로 접힌다.
    # (mode="session" 이라 이 라우트는 _agents_all_or_none 을 안 부른다.)
    monkeypatch.setattr(console, "_agents_or_none",
                        lambda: ({"abcd1234": {"sid": SID, "id": "abcd1234", "pid": "1"}}, ""))
    body = lambda tok: urllib.parse.urlencode({"token": tok, "payload": _json.dumps(_payload())}).encode()
    with LiveConsole() as c:
        try:
            urllib.request.urlopen(c.base + "/code-inbox/send", data=body("bad"))
            raise AssertionError("403 이어야 한다")
        except urllib.error.HTTPError as e:
            assert e.code == 403
        with urllib.request.urlopen(c.base + "/code-inbox/send", data=body("tok")) as r:
            obj = _json.loads(r.read())
    assert obj["ok"] and codeinbox.status(SID, obj["mid"])[0] == "pending"


def test_targets_route_resolves_the_worktree_via_branch_map(changes_wt, monkeypatch):
    """GET /code-inbox/targets 가 실제 저장소·`codeview._branch_map` 을 지나
    `codesend.targets_response` 까지 옳게 배선됐는지 — 단위 테스트는 `targets()`
    를 손으로 지은 wt_path 로 재지만, 이 라우트가 그 인자를 실제로 만드는
    자리(`_branch_map(spec["path"]).get(ref)`)는 여기서만 잰다."""
    import json as _json
    import urllib.request
    import console
    from helpers import LiveConsole
    repo, work = changes_wt
    live_sid = "1a2b3c4d-1111-4222-8333-944455556666"
    monkeypatch.setattr(console, "_agents_or_none",
                        lambda: ({"deadbeef": {"sid": live_sid, "id": "deadbeef",
                                              "name": "세션", "cwd": str(work), "pid": "1"}}, ""))
    # tests/conftest.py 는 dispatch.agents_all 을 예외로 막는다(ssh 를 안 탄다).
    # wt_path 가 있으면 이 라우트가 그 조회를 직접 부르므로(P50) 여기서
    # console._agents_all_or_none 자체를 갈아 끼운다 — 안 그러면 agents_ok 가
    # 스텁의 예외 때문에 거짓으로 접힌다(실 CLI 로 새는 것도 아니다).
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + "/code-inbox/targets?repo=edge&ref=feat") as r:
            obj = _json.loads(r.read())
    assert obj["agents_ok"] is True and obj["issue"] is None
    assert [row["why"] for row in obj["rows"] if row["sid"] == live_sid] == ["이 워크트리에서 도는 중"]


def test_targets_route_does_not_claim_a_session_in_a_detached_nested_worktree(changes_wt, monkeypatch):
    """리뷰 재라운드 I2(판정 P11) — `codeopen.branch_map` 은 detached 워크트리를
    뺀다(브랜치 이름이 없어서). trunk 페이지의 `other_worktrees` 를 그걸로만
    지으면, trunk 아래 detached 로 만든 워크트리(EdgeSquare 의 `.worktrees/
    latest-develop`·`.worktrees/nightly-full` 이 실제로 이 모양이다) 안에서 도는
    세션을 trunk 페이지가 「이 워크트리에서 도는 중」(1순위)으로 가로챈다.
    `_worktree_map`(슬러그 기준, detached 포함)으로 고쳤으니 「다른 세션」이어야
    한다."""
    import json as _json
    import urllib.request
    import codeview
    import console
    from helpers import LiveConsole
    repo, work = changes_wt
    codeview._WORKTREE_MAP_CACHE.clear()
    detached = repo / ".worktrees" / "detached-branch"
    detached.parent.mkdir(parents=True, exist_ok=True)
    _g(repo, "worktree", "add", "--detach", "-q", str(detached))
    live_sid = "2b3c4d5e-1111-4222-8333-944455556666"
    monkeypatch.setattr(console, "_agents_or_none",
                        lambda: ({"cafebabe": {"sid": live_sid, "id": "cafebabe",
                                              "name": "detached", "cwd": str(detached), "pid": "1"}}, ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + "/code-inbox/targets?repo=edge&ref=main") as r:
            obj = _json.loads(r.read())
    assert [row["why"] for row in obj["rows"] if row["sid"] == live_sid] == ["다른 세션"]


def test_status_route_reports_pending_then_delivered():
    import json as _json
    import urllib.request
    from helpers import LiveConsole
    mid = codeinbox.post(SID, "전문", "요약", {})
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + f"/code-inbox/status?m={SID}:{mid}") as r:
            obj = _json.loads(r.read())
    assert obj == {f"{SID}:{mid}": {"state": "pending", "at": ""}}
    codeinbox.claim(SID)
    with LiveConsole() as c:
        with urllib.request.urlopen(c.base + f"/code-inbox/status?m={SID}:{mid}") as r:
            obj = _json.loads(r.read())
    assert obj[f"{SID}:{mid}"]["state"] == "delivered"


def test_code_send_max_post_bytes_admits_every_payload_clean_accepts():
    """판정 P40(재리뷰 I5 가 잡음) — 상한은 `clean()` 이 받아 주는 모양을 전부
    담아야 한다. 항목마다 조각·메모를 각각 4,000자까지, 전체 메모도 4,000자까지
    한글로 채운 「다 채운」 제출을 실제로 폼 인코딩해서 재야, 주석이 스스로
    SOT 라 부른 상한에서 참인지 안다(주석이 필드 하나만 세면 실측의 절반만
    잡는다 — 재리뷰가 잡은 함정)."""
    import json as _json
    import urllib.parse
    import console
    assert console.CODE_SEND_MAX_POST_BYTES == 2 * 1024 * 1024
    assert console.post_max_bytes("/code-inbox/send") == 2 * 1024 * 1024
    item = {"repo": "e" * 40, "ref": "r" * 200, "sha": "a" * 40, "wt": True,
            "path": "p" * 500, "start": 2, "end": 3, "snippet": "가" * codesend.SNIP_CHARS,
            "note": "나" * codesend.NOTE_MAX, "seen": "17:39:00"}
    maxed = codesend.clean({"items": [item] * codesend.ITEMS_MAX, "note": "다" * codesend.NOTE_MAX,
                            "target": {"mode": "session", "sid": SID, "bg": "abcd1234"}})
    body = urllib.parse.urlencode({"token": "t" * 40, "payload": _json.dumps(maxed, ensure_ascii=False)})
    body_bytes = len(body.encode())
    assert body_bytes < console.CODE_SEND_MAX_POST_BYTES, \
        f"다 채운 제출({body_bytes}B)이 상한을 넘는다 — 정상 제출이 413 이 난다"
    assert body_bytes > 1024 * 1024, "실측이 1 MiB 를 이미 넘는다는 판정 P40 전제가 깨졌다"


# ── 코드 코멘트 발사의 auto_next(이슈 #759 항목 6) ──────────────────────────
# `_launch_for_comment` 가 남긴 새 발사 행이 곧 `tracker.last_launch_session`
# 의 답이 된다 — 이어 발사 게이트 셋(닫기의 다음 판·합격선 안 이어달리기·
# 인계 후속)이 그 값을 읽는다. 그 행에 auto_next=0 을 박으면 사람이 켜 둔
# 사슬 자동화가 코멘트 한 번에 꺼진다. 발사는 진짜 `_auto_launch` 를 지나고
# 바깥(ssh)만 대역으로 막는다(test_issue106 의 자동 발사 테스트와 같은 모양).

@pytest.mark.parametrize("prev,expected", [(1, 1), (0, 0), (None, 0)],
                         ids=["prev-on", "prev-off", "no-prev"])
def test_comment_launch_inherits_auto_next_from_the_last_launch_row(
        conn, monkeypatch, prev, expected):
    import console
    import dispatch
    import issues
    import preflight
    import tracker
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    calls = []
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: calls.append(kw)
                        or ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "코멘트 받을 이슈", body="본문", size="M")
    if prev is not None:
        tracker.add_session(conn, iid, "sess-1", "", "abc12345", auto_next=prev)
    ok, msg = console._launch_for_comment(conn, iid)
    assert ok and len(calls) == 1, msg
    row = tracker.last_launch_session(conn, iid)
    assert row["bg_id"] == "def45678", "방금 띄운 행이 최신 발사 행이어야 한다"
    assert row["auto_next"] == expected
