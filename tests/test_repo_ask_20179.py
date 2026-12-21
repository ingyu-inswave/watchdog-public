"""발사 자리가 「안 정함」을 가른다(이슈 #20179 판 2 작업 2) — `dispatch.launch_place` 의 `kind` 와 저장소를 묻는 결정 카드.

무인(`auto`)은 카드 한 장과 `wait:decision` 표식을 남기고 멈추고, 답하면 재개 머리(`batch.resume_on_decision`)가 꼬리표를 달아 그
저장소에서 뜬다. 1회성 도우미(`oneshot`)는 중립 작업 폴더, 사람 앞(`launch`·`by="hand"`·`check_launch`)은 카드 없이 「저장소를 먼저
고른다」다. 새 이슈 판은 저장소 접이를 늘 세우고 처음 값은 「안 정함」이다(갈림길 5)."""
import json

import pytest

import batch
import config
import dispatch
import helpers
import issues
import newissue
import notify
import preflight
import repos
import team_fixture
import tracker
import ui

ASK_A = "Alpha — repo:aa 를 달고 그 저장소에서 뜬다"
KEPT = "저장소 카드({0}.{1})에 저장소를 고르지 않고 답했다 — 저장소를 고르거나 직접 띄우면 풀린다"
ASK_B = "관제소 — repo:bb 를 달고 그 저장소에서 뜬다"


def label(conn, key, name):
    repos.store_probe(conn, "local", key, {"sha": "abc1234", "error": "", "trusted": True, "text":
                      f'schema = 1\n[repo]\nlabel = "{name}"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'})


@pytest.fixture
def w(tmp_path, monkeypatch):
    """저장소 넷 — `aa`(「Alpha」)·`bb`(「관제소」)는 뜨고, `off` 는 꺼졌고, `nt` 는 신뢰가 없다. 중립 작업 폴더는 임시 자리이고 신뢰가 있다."""
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    conn = tracker.connect()
    for key, name in (("aa", "Alpha"), ("off", "꺼진것"), ("bb", "관제소"), ("nt", "새것")):
        (tmp_path / key).mkdir()
        repos.add(conn, key, github=f"own/{key}", base="main")
        repos.bind(conn, key, "local", str(tmp_path / key))
        label(conn, key, name)
    repos.set_enabled(conn, "off", False)
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb", "off", "neutral")}}), encoding="utf-8")
    yield conn
    conn.close()


@pytest.fixture
def pushed(monkeypatch):
    """새 결정 폰 알림(`batch.push_new_decision`) 대역 — (이슈, 결정 id) 를 모은다."""
    got = []
    monkeypatch.setattr(batch, "push_new_decision", lambda iid, did, title, body, **kw: got.append((iid, did)) or True)
    return got


@pytest.fixture
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append(kind) or True)
    return got


def issue(conn, tags="", launch=False):
    iid = tracker.create(conn, "저장소 묻기 시험", size="S", tags=tags)
    if launch:
        tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111", skip_perms=1, notify=1)
    return iid


def cards(conn, iid):
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND title=? ORDER BY id",
                        (iid, repos.ASK_TITLE)).fetchall()


def tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def answer(conn, did, text, by="user"):
    opts = tracker.decision_options(tracker.get_decision(conn, did))
    assert tracker.answer_decision(conn, did, answer=text, answer_opt=opts.index(text) + 1, by=by)


def ask(conn, iid):
    with pytest.raises(repos.UndecidedRepo) as e:
        dispatch.launch_place(conn, iid, kind="auto")
    return e.value


# ── 무인 ──────────────────────────────────────────────────────────────

def test_무인_발사는_카드_한_장과_표식을_남기고_멈춘다(w, pushed):
    iid = issue(w)
    e = ask(w, iid)
    [row] = cards(w, iid)
    assert e.asked == row["id"] and str(e) == repos.asked_text(iid, row["seq"])
    assert str(e) == f"저장소를 안 정했다 — 저장소를 묻는 결정을 올렸다({iid}.{row['seq']}), 답하면 그 저장소에서 뜬다"
    assert row["title"] == "세션을 띄울 저장소" and row["body"] == "이 이슈는 어느 저장소 일인지 안 정해져 사람 없이 띄우지 않았다"
    assert tracker.decision_options(row) == [ASK_A, ASK_B, "저장소 없음 — 중립 작업 폴더에서 뜬다", tracker.STATUS_QUO_LABEL]
    assert row["default_opt"] is None and row["state"] == "open"
    assert tracker.WAIT_DECISION_TAG in tags(w, iid) and repos.issue_tag_repo(w, iid) == ""
    assert f"[발사 자리] 저장소를 안 정했다 — 사람 없이 띄우지 않고 저장소를 묻는 결정을 올렸다({iid}.{row['seq']})" in logs(w, iid)
    assert pushed == [(iid, row["id"])]
    again = ask(w, iid)                                          # 두 번 불러도 한 장, 알림도 한 통
    assert again.asked == row["id"] and len(cards(w, iid)) == 1 and pushed == [(iid, row["id"])]


def test_auto_launch_는_거절_기록도_알림도_없이_막힌_줄이다(w, pushed, sent, _isolate_dispatch_run_claude):
    iid = issue(w, launch=True)
    line = issues._auto_launch(w, iid, {}, why="시험", by="event")
    assert line.startswith("launch-held: ") and repos.ASKED in line, line
    assert not any(t.startswith("[발사 자리 거절]") for t in logs(w, iid))
    assert "launch_blocked" not in sent and len(pushed) == 1 and _isolate_dispatch_run_claude == []
    assert issues._spawn_ruled_out(line) is True


def test_결정_재개가_안_정함을_만나면_실패_글도_알림도_없이_기다린다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude):
    """다른 결정에 답해 재개했는데 「안 정함」이면 — 카드 하나만 서고 `[결정 재개 실패]`·결정 재개 알림은 없다."""
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    iid = issue(w, tracker.WAIT_DECISION_TAG, launch=True)
    did = tracker.add_decision(w, iid, title="다른 물음", body="b", options=["가", "나"])
    tracker.answer_decision(w, did, answer="가", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(w, iid, by="user", source="answer")
    assert status == "waiting" and line.startswith("[결정 재개 대기] ") and repos.ASKED in line, line
    assert not any(t.startswith("[결정 재개 실패]") for t in logs(w, iid))
    assert "decision_resume" not in sent and "launch_blocked" not in sent
    assert len(cards(w, iid)) == 1 and len(pushed) == 1 and tracker.WAIT_DECISION_TAG in tags(w, iid)
    assert _isolate_dispatch_run_claude == []


def test_답하면_재개가_꼬리표를_달고_그_저장소에서_띄운다(w, monkeypatch, pushed, _isolate_dispatch_run_claude, tmp_path):
    """답 → `resume_on_decision` → 발사 자리까지 이어지는 한 줄(가짜 `run_claude`)."""
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    iid = issue(w, launch=True)
    assert issues._auto_launch(w, iid, {}, why="시험", by="event").startswith("launch-held")
    [row] = cards(w, iid)
    answer(w, row["id"], ASK_B)
    status, line = batch.resume_on_decision(w, iid, by="user", source="answer")
    assert status == "launched", line
    assert repos.issue_tag_repo(w, iid) == "bb" and tracker.WAIT_DECISION_TAG not in tags(w, iid)
    assert f"[저장소] 안 정함 → 관제소 — 결정 {iid}.{row['seq']} 답" in logs(w, iid)
    [(args, kw)] = _isolate_dispatch_run_claude
    assert kw["cwd"] == str(tmp_path / "bb")


def test_재개는_저장소를_고른_답만_띄우고_현_상태_유지_답은_띄우지_않는다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude,
                                                         tmp_path):
    """같은 `resume_on_decision` 길의 양 상태(리뷰 Important 1) — 저장소를 고른 답은 꼬리표를 달고 그 저장소에서 뜨고, 「현 상태 유지」
    답은 둘째 카드·알림 없이 멈춘다(「사람이 띄울 판」). 그 뒤의 진짜 무인 발사도 다시 묻지 않는다(이슈 #20596)."""
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    picked, kept = issue(w, launch=True), issue(w, launch=True)
    for iid in (picked, kept):
        assert issues._auto_launch(w, iid, {}, why="시험", by="event").startswith("launch-held")
    [rp], [rk] = cards(w, picked), cards(w, kept)
    assert len(pushed) == 2

    answer(w, rp["id"], ASK_A)                                     # (가) 저장소를 고른 답
    status, line = batch.resume_on_decision(w, picked, by="user", source="answer")
    assert status == "launched", line
    assert repos.issue_tag_repo(w, picked) == "aa" and tracker.WAIT_DECISION_TAG not in tags(w, picked)
    [(_args, kw)] = _isolate_dispatch_run_claude
    assert kw["cwd"] == str(tmp_path / "aa")

    sent_before = list(sent)
    answer(w, rk["id"], tracker.STATUS_QUO_LABEL)                  # (나) 「현 상태 유지」 답
    status, line = batch.resume_on_decision(w, kept, by="user", source="answer")
    assert (status, line) == ("skipped", f"{repos.STOP_HEAD} " + KEPT.format(kept, rk["seq"]))
    assert line in logs(w, kept) and repos.issue_tag_repo(w, kept) == ""
    assert tracker.WAIT_DECISION_TAG not in tags(w, kept)
    assert len(cards(w, kept)) == 1 and len(pushed) == 2 and sent == sent_before
    assert len(_isolate_dispatch_run_claude) == 1                  # (가) 의 발사 하나뿐

    # 뒤의 진짜 무인 발사도 다시 묻지 않는다 — 카드도 알림도 표식도 그대로
    assert issues._auto_launch(w, kept, {}, why="시험", by="event").startswith("launch-held")
    assert len(cards(w, kept)) == 1 and len(pushed) == 2 and tracker.WAIT_DECISION_TAG not in tags(w, kept)


def test_조정_이슈도_현_상태_유지_답이면_조정자를_부르지_않는다(w, monkeypatch, pushed, sent):
    """재리뷰 Important — 조정 이슈를 이 판정에서 빼면 조정자 세대 발사가 같은 발사 자리를 지나 둘째 카드를 올린다."""
    iid = issue(w, tags=tracker.COORD_TAG)
    did = ask(w, iid).asked
    tracker.update(w, iid, tags=",".join(t for t in (*tags(w, iid), tracker.WAIT_DECISION_TAG) if t))
    called = []
    monkeypatch.setattr(issues, "_coord_launch", lambda *a, **k: called.append(a) or "launched")
    answer(w, did, tracker.STATUS_QUO_LABEL)
    sent_before, pushed_before = list(sent), len(pushed)
    status, line = batch.resume_on_decision(w, iid, by="user", source="answer")
    assert (status, line) == ("skipped", f"{repos.STOP_HEAD} " + KEPT.format(iid, 1))
    assert called == [] and len(cards(w, iid)) == 1 and len(pushed) == pushed_before and sent == sent_before
    assert tracker.WAIT_DECISION_TAG not in tags(w, iid) and tracker.COORD_TAG in tags(w, iid)


def test_고르지_않은_답은_꼬리표_없이_두고_발사_자리가_다시_묻지_않는다(w, pushed):
    """재개 머리를 거치지 않은 답도 — 발사 자리가 새 카드 없이 멈춤을 세운다."""
    iid = issue(w)
    first = ask(w, iid)
    answer(w, first.asked, tracker.STATUS_QUO_LABEL)
    assert repos.apply_repo_answer(w, iid) is None and repos.issue_tag_repo(w, iid) == ""
    second = ask(w, iid)
    assert second.asked == first.asked and str(second) == KEPT.format(iid, 1)
    assert len(cards(w, iid)) == 1 and len(pushed) == 1 and tracker.NO_LAUNCH_TAG in tags(w, iid)


# ── 고르지 않은 답 뒤의 멈춤(이슈 #20596) ─────────────────────────────

def queued(conn, monkeypatch):
    """담당이 클로드로 확정돼 승인 대기열이 집는 이슈 — #20570 이 정리자 승인 뒤 선 꼴."""
    tracker.set_src("web", "판정 칸")
    try:
        iid = tracker.create(conn, "주간 회고", size="M", owner="claude")
    finally:
        tracker.clear_src()
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: [])
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda *a, **k: 0)
    return iid


def stopped(conn, iid, did, text=tracker.STATUS_QUO_LABEL, opt=True):
    if opt:
        answer(conn, did, text)
    else:
        tracker.answer_decision(conn, did, answer=text, answer_opt=None, by="user")
    return batch.resume_on_decision(conn, iid, by="user", source="answer")


@pytest.mark.parametrize("text, opt", [(tracker.STATUS_QUO_LABEL, True), ("이번 주는 하지말자. 패쓰.", False)])
def test_배치_tick_의_대기열이_답한_카드를_다시_올리지_않는다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude, text, opt):
    """#20570 재현 — 둘째·셋째 카드는 10분마다 도는 `batch.fill_launch_queue` 가 올렸다(12-21 18:10·18:20 저널의 launch-queue 줄)."""
    iid = queued(w, monkeypatch)
    n, said = batch.fill_launch_queue()
    assert n == 0 and repos.ASKED in said and len(cards(w, iid)) == 1
    assert stopped(w, iid, cards(w, iid)[0]["id"], text, opt)[0] == "skipped"
    for _tick in range(3):
        assert batch.fill_launch_queue() == (0, "")
    assert len(cards(w, iid)) == 1 and len(pushed) == 1 and _isolate_dispatch_run_claude == []
    assert tracker.NO_LAUNCH_TAG in tags(w, iid) and tracker.get(w, iid)["state"] == "open"
    assert [t for t in logs(w, iid) if t.startswith(repos.STOP_HEAD)] == [f"{repos.STOP_HEAD} " + KEPT.format(iid, 1)]
    assert issues.launch_ready_now(w, iid, "정리자 승인 — 시험") == "대기 — 내 차례(사람이 띄울 판)"        # 정리자가 부르는 길


@pytest.mark.parametrize("by", ["queue", "date", "event", "own", "answer"])
@pytest.mark.parametrize("tag", [True, False], ids=["표식", "표식_떨어짐"])
def test_무인_길은_모두_멈춤을_지킨다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude, by, tag):
    """`launchgate._SEES` 의 무인 길마다 — 표식이 떨어졌어도(예약을 걸었다) 발사 자리가 카드 없이 돌려보내고 표식을 다시 세운다."""
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    if not tag:
        tracker.claim_issue_tag(w, iid, tracker.NO_LAUNCH_TAG)
    line = issues._auto_launch(w, iid, {}, why="시험", by=by)
    assert line.startswith("launch-held: "), line
    assert len(cards(w, iid)) == 1 and len(pushed) == 1 and _isolate_dispatch_run_claude == [] and "launch_blocked" not in sent
    assert tracker.NO_LAUNCH_TAG in tags(w, iid)


def test_다른_결정에_답해도_저장소_카드를_다시_올리지_않는다(w, monkeypatch, pushed, _isolate_dispatch_run_claude):
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    iid = issue(w, launch=True)
    stopped(w, iid, ask(w, iid).asked)
    did = tracker.add_decision(w, iid, title="다른 물음", body="b", options=["가", "나"])
    tracker.add_issue_tag(w, iid, tracker.WAIT_DECISION_TAG)
    tracker.answer_decision(w, did, answer="가", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(w, iid, by="user", source="answer")
    assert (status, line) == ("skipped", "[결정 재개 안 함] " + KEPT.format(iid, 1))
    assert len(cards(w, iid)) == 1 and _isolate_dispatch_run_claude == [] and tracker.WAIT_DECISION_TAG not in tags(w, iid)


def test_다른_결정의_답은_산_세션에_들어간다(w, monkeypatch, pushed):
    """양 상태 — 멈춤은 새 세션만 막는다. 저장소 카드의 답이 아닌 답은 종전처럼 산 세션이 받는다."""
    iid = issue(w, launch=True)
    stopped(w, iid, ask(w, iid).asked)
    did = tracker.add_decision(w, iid, title="다른 물음", body="b", options=["가", "나"])
    tracker.add_issue_tag(w, iid, tracker.WAIT_DECISION_TAG)
    tracker.answer_decision(w, did, answer="가", answer_opt=1, by="user")
    monkeypatch.setattr(batch, "_push_answer_to_live", lambda *a, **k: ("delivered", "넣었다"))
    assert batch.resume_on_decision(w, iid, by="user", source="answer") == ("delivered", "넣었다")
    assert tracker.WAIT_DECISION_TAG not in tags(w, iid)


def test_저장소를_고르면_풀리고_대기열이_그_저장소에서_띄운다(w, monkeypatch, pushed, _isolate_dispatch_run_claude, tmp_path):
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    repos.pick(w, iid, "aa", where="이슈 화면에서 골랐다")
    assert tracker.NO_LAUNCH_TAG not in tags(w, iid) and repos.STOP_FREE_LOG in logs(w, iid)
    assert batch.fill_launch_queue()[0] == 1
    [(_args, kw)] = _isolate_dispatch_run_claude
    assert kw["cwd"] == str(tmp_path / "aa") and len(cards(w, iid)) == 1


def test_저장소를_골라도_다른_손이_단_표식은_남는다(w, monkeypatch, pushed):
    import reserve
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    tracker.add_log(w, iid, f"{reserve.CANCEL_HEAD} 12-30")          # 그 뒤에 예약을 걸었다 취소했다
    repos.pick(w, iid, "aa", where="가")
    assert tracker.NO_LAUNCH_TAG in tags(w, iid) and repos.STOP_FREE_LOG not in logs(w, iid)


def test_멈춘_까닭이_이슈_화면의_말에_선다(w, monkeypatch, pushed):
    import chain_state
    import diagnose
    import next_view
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    row, lg = dict(tracker.get(w, iid)), tracker.logs(w, iid)
    assert diagnose.mark_by(lg)[0] == "repo"
    said = next_view._mark_reason(w, row, [], lg)
    assert said.startswith("사람이 띄울 판 — ") and said.endswith(KEPT.format(iid, 1)), said
    assert chain_state.manual_mine(w, row) is False                 # 일부러 멈췄다 — 내 차례로 세지 않는다
    assert chain_state._b1(w, row, None) is None


@pytest.mark.parametrize("how", ["태그", "프로젝트"])
def test_저장소를_다른_길로_정해도_다음_tick_이_풀고_띄운다(w, monkeypatch, pushed, _isolate_dispatch_run_claude, tmp_path, how):
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    if how == "태그":
        tracker.update(w, iid, tags=",".join((*tags(w, iid), "repo:aa")))
    else:
        tracker.project_create(w, "pj", "프로젝트")
        repos.set_default(w, "pj", "aa")
        tracker.set_issue_projects(w, iid, [tracker.project_get(w, "pj")["id"]])
    assert batch.fill_launch_queue()[0] == 1
    [(_args, kw)] = _isolate_dispatch_run_claude
    assert kw["cwd"] == str(tmp_path / "aa") and repos.STOP_FREE_LOG in logs(w, iid)


def test_풀린_뒤에_선_표식은_그_멈춤으로_읽지_않는다(w, monkeypatch, pushed):
    import chain_state
    import diagnose
    iid = queued(w, monkeypatch)
    stopped(w, iid, ask(w, iid).asked)
    repos.pick(w, iid, "aa", where="가")
    tracker.add_issue_tag(w, iid, tracker.NO_LAUNCH_TAG)             # 기록 머리를 안 남기는 손(다시 챙길 날 지우기)
    assert diagnose.mark_by(tracker.logs(w, iid)) == ("", None)
    assert chain_state.manual_mine(w, dict(tracker.get(w, iid))) is True
    repos.pick(w, iid, "bb", where="나")
    assert repos.free_stops(w) == [] and tracker.NO_LAUNCH_TAG in tags(w, iid)     # 남의 표식은 떼지 않는다


def test_멈춘_조정_이슈는_다른_조정_이슈의_사건을_막지_않는다(w, pushed):
    a, b = (tracker.create(w, t, size="L", tags="조정") for t in ("가", "나"))
    answer(w, ask(w, a).asked, tracker.STATUS_QUO_LABEL)
    batch.resume_on_decision(w, a, by="user", source="answer")
    assert coord._launchable(w, [a, b]) == b and coord._launchable(w, [a]) == a


@pytest.mark.parametrize("by", ["default-auto", "user-via-session", "session-default"])
def test_띄우지_않는_재개_길에서도_꼬리표가_붙는다(w, pushed, by):
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, ASK_A, by=by)
    status, _line = batch.resume_on_decision(w, iid, by=by, source="auto-confirm" if by == "default-auto" else "answer")
    assert status == "skipped" and repos.issue_tag_repo(w, iid) == "aa"


def test_발사분_없는_사람_답도_꼬리표가_붙는다(w, pushed):
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, "저장소 없음 — 중립 작업 폴더에서 뜬다")
    status, _line = batch.resume_on_decision(w, iid, by="user", source="answer")
    assert status == "no-opts" and repos.issue_tag_repo(w, iid) == repos.NO_REPO


def test_재개를_거치지_않아도_발사_자리가_답을_받는다(w, pushed, tmp_path):
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, ASK_A)
    assert dispatch.launch_place(w, iid, kind="auto") == (str(tmp_path / "aa"), "")
    assert repos.issue_tag_repo(w, iid) == "aa"


def test_답한_뒤_사람이_따로_고른_것은_덮지_않는다(w, pushed):
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, ASK_A)
    assert repos.apply_repo_answer(w, iid)["key"] == "aa"
    repos.pick(w, iid, "", where="이슈 화면에서 골랐다")             # 다시 「안 정함」으로
    assert repos.apply_repo_answer(w, iid) is None and repos.issue_tag_repo(w, iid) == ""


def test_답한_저장소를_그새_못_띄우면_NoLaunchRepo(w, pushed):
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, ASK_A)
    repos.set_enabled(w, "aa", False)
    with pytest.raises(repos.NoLaunchRepo) as e:
        repos.apply_repo_answer(w, iid)
    assert not isinstance(e.value, repos.UndecidedRepo) and "꺼져 있다" in str(e.value)


def test_답이_없는_글은_안_정함에_둔다(w, pushed):
    iid = issue(w)
    did = ask(w, iid).asked
    tracker.answer_decision(w, did, answer="aa 로 해", answer_opt=None, by="user")
    assert repos.apply_repo_answer(w, iid) is None


# ── 1회성 도우미·사람 앞 ──────────────────────────────────────────────

def test_1회성_도우미는_중립_작업_폴더에서_뜬다(w, pushed):
    iid = issue(w)
    assert dispatch.launch_place(w, iid, kind="oneshot") == (config.NEUTRAL_DIR, "")
    assert cards(w, iid) == [] and pushed == []


def test_사람_앞_띄우기는_카드_없이_저장소를_먼저_고른다(w, pushed, sent):
    iid = issue(w, launch=True)
    with pytest.raises(repos.UndecidedRepo) as e:
        dispatch.launch_place(w, iid)
    assert str(e.value) == repos.PICK_FIRST == "저장소를 안 정한 이슈다 — 저장소를 먼저 고른다" and not e.value.asked
    with pytest.raises(repos.UndecidedRepo):
        dispatch.launch_place_open(iid, kind="launch")
    line = issues._auto_launch(w, iid, {}, why="코드 코멘트", by="hand")
    assert line.startswith("launch-blocked: " + repos.PICK_FIRST), line
    with pytest.raises(repos.PickRefused) as p:
        repos.check_launch(w, iid)
    assert (p.value.code, p.value.why, p.value.rule) == (409, repos.PICK_FIRST, True)
    assert cards(w, iid) == [] and pushed == [] and tracker.WAIT_DECISION_TAG not in tags(w, iid)


def test_정한_이슈는_kind_와_상관없이_그_자리다(w, pushed, tmp_path):
    iid = issue(w, "repo:bb")
    for kind in ("auto", "oneshot", "launch"):
        assert dispatch.launch_place(w, iid, kind=kind) == (str(tmp_path / "bb"), "")
    assert cards(w, iid) == []


# ── 팀 이슈 ───────────────────────────────────────────────────────────

def test_팀_이슈_카드는_띄울_수_있는_팀_저장소만_보인다(w):
    w.execute("UPDATE repo SET team=1 WHERE key IN ('bb','off','nt')")
    w.execute("INSERT INTO issue(id,title,size,tags,parent_id,created,updated) VALUES(150,'팀','S','',NULL,'t','t')")
    w.commit()
    team_fixture.joined(w)
    assert repos.team_pick_keys(w, 150) == ["off", "bb", "nt"]
    opts = repos.ask_options(w, 150)
    assert opts == [("bb", ASK_B)]                                 # 꺼진·신뢰 없는 팀 저장소와 「저장소 없음」은 없다
    for key, _t in opts:
        assert repos.pick(w, 150, key, where="시험")["changed"]


def test_띄울_보기가_없으면_카드_없이_보통의_발사_자리_거절이다(w, pushed, sent):
    """띄울 수 있는 팀 저장소가 없는 팀 이슈(리뷰 Minor 1) — 「현 상태 유지」 하나뿐인 카드를 올리지 않고 발사 자리 거절 갈래로 간다."""
    w.execute("UPDATE repo SET team=1 WHERE key IN ('off','nt')")
    w.execute("INSERT INTO issue(id,title,size,tags,parent_id,created,updated) VALUES(150,'팀','S','',NULL,'t','t')")
    w.commit()
    team_fixture.joined(w)
    assert repos.ask_options(w, 150) == []
    with pytest.raises(repos.NoLaunchRepo) as e:
        dispatch.launch_place(w, 150, kind="auto")
    assert not isinstance(e.value, repos.UndecidedRepo) and e.value.why == repos.NO_ASK_OPTS
    assert str(e.value) == "저장소를 안 정했다 — 띄울 수 있는 저장소가 없다, 저장소를 묻는 결정을 올리지 않았다"
    line = issues._auto_launch(w, 150, {}, why="시험", by="event")
    assert line.startswith("launch-blocked: ") and repos.NO_ASK_OPTS in line, line
    assert any(t.startswith("[발사 자리 거절]") for t in logs(w, 150)) and "launch_blocked" in sent
    assert cards(w, 150) == [] and pushed == [] and tracker.WAIT_DECISION_TAG not in tags(w, 150)


# ── 발사 큐 ───────────────────────────────────────────────────────────

def test_발사_큐는_표식을_달지_않고_되돌려_답_뒤_다시_집는다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude):
    tracker.set_src("web", "판정 칸")                              # 사람이 「클로드」를 누른 이슈(담당이 확정된다)
    try:
        iid = tracker.create(w, "큐 시험", size="S", owner="claude")
    finally:
        tracker.clear_src()
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    line = issues.launch_ready_now(w, iid, "시험")
    assert line.startswith("대기 — ") and repos.ASKED in line, line
    assert tracker.NO_LAUNCH_TAG not in tags(w, iid) and tracker.get(w, iid)["state"] == "open"
    assert not any(t.startswith(issues.LAUNCH_READY_FAIL_HEAD) for t in logs(w, iid))
    assert len(cards(w, iid)) == 1 and _isolate_dispatch_run_claude == [] and "launch_blocked" not in sent
    again = issues.launch_ready_now(w, iid, "시험")                 # 답 전에는 열린 카드가 큐에서 뺀다 — 카드도 더 안 선다
    assert again.startswith("대기 — ") and len(cards(w, iid)) == 1, again


# ── 새 이슈 판 ────────────────────────────────────────────────────────

def test_새_이슈_판은_안_정함_접이를_늘_세운다(w):
    html = newissue.block("TOK", "/issues")
    assert ui.REPOPICK_CSS_URL in html and ui.REPOPICK_CSS not in html
    fold = html[html.index('<details class="rk-fold">'):html.index('<div class="ni-drop"')]       # 첨부 칸 앞, 접힌 채
    assert "<b>안 정함</b> · 고르지 않으면 담기만 된다 — 세션은 저장소를 고른 뒤 띄운다" in fold
    assert 'value="" checked' in fold and 'value="aa"' in fold and 'value="bb"' in fold
    assert 'value="off" disabled' in fold and 'value="nt" disabled' in fold
    assert '<template data-ib-line="">' in fold


def test_고르지_않고_담고_띄우면_담기만_되고_저장소를_먼저_고른다(w, pushed):
    code, out, _loc = newissue.handle_post({"text": ["저장소 안 고른 일"], "launch": ["1"], "fmt": ["json"],
                                             "back": ["/issues"], "repo": [""]}, [])
    assert code == 200 and out["issue"] and not out["launched"]
    assert repos.PICK_FIRST in out["why"], out["why"]
    assert repos.issue_tag_repo(w, out["issue"]) == "" and cards(w, out["issue"]) == []


def test_고르고_담고_띄우면_그_저장소에서_뜬다(w, monkeypatch, pushed, _isolate_dispatch_run_claude, tmp_path):
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    code, out, _loc = newissue.handle_post({"text": ["저장소 고른 일"], "launch": ["1"], "fmt": ["json"],
                                             "back": ["/issues"], "repo": ["aa"]}, [])
    assert code == 200 and out["launched"], out
    assert repos.issue_tag_repo(w, out["issue"]) == "aa"
    assert _isolate_dispatch_run_claude[-1][1]["cwd"] == str(tmp_path / "aa")


# ── 조정 이슈(리뷰 1회차 Important 1) — 조정자 세대 발사도 카드 알림 하나만 ─────────────────────

import coord  # noqa: E402
import sessguard  # noqa: E402
from helpers import age_coord_slot  # noqa: E402

SID_C = "cccccccc-1111-4222-8333-944455556666"


def test_조정자_세대_발사는_카드를_올리고_막힌_줄을_돌려준다(w, monkeypatch, pushed, _isolate_dispatch_run_claude):
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    cid = tracker.create(w, "큰 일", size="L", tags="조정")
    ok, line = coord.call(w, cid, who="시험", text="", model="", effort="")
    assert not ok and line.startswith("launch-held: ") and repos.ASKED in line, line
    assert coord.retry_later(line) and len(cards(w, cid)) == 1 and len(pushed) == 1
    assert _isolate_dispatch_run_claude == [] and tracker.coord_slot(w) is None


def test_조정_이슈_결정_재개가_안_정함이면_실패_글도_알림도_없다(w, monkeypatch, pushed, sent, _isolate_dispatch_run_claude):
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    cid = tracker.create(w, "큰 일", size="L", tags=f"조정,{tracker.WAIT_DECISION_TAG}")
    did = tracker.add_decision(w, cid, title="계획 승인", body="b", options=["가", "나"])
    tracker.answer_decision(w, did, answer="가", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(w, cid, by="user", source="answer")
    assert status == "waiting" and line.startswith("[결정 재개 대기] ") and repos.ASKED in line, line
    assert not any(t.startswith("[결정 재개 실패]") for t in logs(w, cid))
    assert "decision_resume" not in sent and len(cards(w, cid)) == 1 and len(pushed) == 1
    assert tracker.WAIT_DECISION_TAG in tags(w, cid) and _isolate_dispatch_run_claude == []


def test_조정자를_새로_띄울_사건_배달이_안_정함이면_실패로_세지_않는다(w, monkeypatch, pushed, sent):
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    cid = tracker.create(w, "큰 일", size="L", tags="조정")
    fid = tracker.create(w, "조각", size="S", parent_id=cid)
    tracker.coord_slot_set(w, SID_C, "cccccccc", 1)
    age_coord_slot(w)
    tracker.add_session(w, cid, "coord1", SID_C, "cccccccc", model="opus", effort="high")
    coord.record_event(w, fid, "close", "완료 — a")
    alerts = []
    out = coord.deliver_all(conn=w, post=lambda sock, text: pytest.fail("소켓"), resume=lambda *a: pytest.fail("깨우기"),
                            agents_all=lambda: [], run=lambda *a, **k: pytest.fail("띄웠다"),
                            alert=lambda rows, why: alerts.append(why))
    assert out == "held"
    [ev] = tracker.coord_events_pending(w)
    assert ev["tries"] == 0 and alerts == [] and "coord" not in sent
    assert len(cards(w, cid)) == 1 and len(pushed) == 1
    assert tracker.coord_slot(w)["bg_id"] == "cccccccc"


def test_답한_저장소를_못_띄워도_1회성_도우미는_중립_폴더로_뜬다(w, pushed):
    """리뷰 1회차 Minor 3 — 꼬리표를 못 달아도 1회성 도우미는 막지 않는다."""
    iid = issue(w)
    did = ask(w, iid).asked
    answer(w, did, ASK_A)
    repos.set_enabled(w, "aa", False)
    assert dispatch.launch_place(w, iid, kind="oneshot") == (config.NEUTRAL_DIR, "")
    with pytest.raises(repos.NoLaunchRepo):
        dispatch.launch_place(w, iid, kind="auto")
