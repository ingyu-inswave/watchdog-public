"""무거운 시험 줄의 글(이슈 #2669) — 순수 함수만. 글은 `specs/2026-12-25-heavy-line-2669-mockups/decisions.md` 3~9절 그대로다."""
import copy
import time

import pytest

import linewords as lw
import pcs

NOW = 1_798_000_000.0
_ids = iter(range(1, 10_000))


def pc(name, *codes, text="", last=None):
    """PC 판 한 줄. `tower` 가 이 머신이다."""
    reasons = [{"code": c, "text": text or c} for c in codes]
    return {"name": name, "ssh": "local" if name == "tower" else f"u@{name}", "takes": not reasons, "reasons": reasons,
            "last_ok_at": last, "slots": 1}


def off(name, text="빼 둠 — 다시 켤 때까지"):
    return pc(name, "off", text=text)


def row(cls="session", **kw):
    i = next(_ids)
    base = {"id": i, "key": f"ln-{i}", "cls": cls, "repo": "edge", "repo_label": "EdgeSquare", "kind": "esq-test", "label": "시험",
            "waiter": "", "sha": "", "issue_ids": [], "reqs": [], "title": "", "pc": "", "state": "run", "came": NOW - 240,
            "called": 0, "started": NOW - 300, "riders": 0, "no": 1, "can": ["lg"], "cands": ["lg", "x1"], "late": False,
            "same": "", "refused": {}, "gone": 0, "none": 0, "alone": False, "fallback": False, "ride": 0,
            "here_only": False}
    base.update(kw)
    return base


def merge(q=3247, **kw):
    kw.setdefault("waiter", f"merge:{q}")
    kw.setdefault("reqs", [{"id": q, "issue_id": 2645, "title": "제목"}])
    return row("merge", **kw)


def run(ran=300, **kw):
    kw.setdefault("pc", "lg")
    return row(started=NOW - ran, **kw)


def board():
    return [pc("lg"), pc("tower"), pc("x1")]


def line_of(waiting=(), running=(), **kw):
    waiting = list(waiting)
    for n, r in enumerate(waiting, 1):
        r["no"] = n
    base = {"now": NOW, "halted": 0, "pcs": board(), "hot_wait": 1200, "bundle": 4, "skip_ahead": True,
            "speed": {("esq-test", "lg"): 21.1}, "stuck": None,
            "after_merge": "batch", "running": list(running), "waiting": waiting}
    base.update(kw)
    return base


def why(line, i=-1):
    return lw.why(line["waiting"][i], line)


def held(name="lg"):
    """그 PC 를 쥔 다른 저장소의 세션 시험."""
    return run(pc=name, repo="watchdog", repo_label="관제소")


# ── 까닭 코드 14개 ──

def test_halted():
    at = NOW - 600
    hm = time.strftime("%H:%M", time.localtime(at))
    w = why(line_of([row()], halted=at))
    assert (w["code"], w["text"], w["phone"]) == ("halted", "줄이 멈춰 있음", "줄 멈춤")
    assert w["long"] == f"시험을 차례로 부르는 일이 {hm} 부터 멈췄다. 차례는 그대로 남고, 다시 돌면 이어진다"


def test_lane():
    w = why(line_of([merge(3250)], [merge(3247, pc="lg")]))
    assert (w["code"], w["text"], w["vf"], w["phone"]) == ("lane", "같은 저장소 앞 요청을 기다림", " (큐 3247)", "")
    assert w["long"] == "EdgeSquare 의 머지는 한 번에 하나만 돈다. lg 에서 도는 큐 3247 이 끝나야 시작한다"


def test_lane_bundle_and_number_particle():
    reqs = [{"id": 3252, "issue_id": 1, "title": "a"}, {"id": 3253, "issue_id": 2, "title": "b"}]
    assert "큐 3252 묶음이 끝나야" in why(line_of([merge(3260)], [merge(pc="lg", reqs=reqs)]))["long"]
    assert "큐 3252 가 끝나야" in why(line_of([merge(3260)], [merge(3252, pc="lg")]))["long"]


def test_other_repo_merge_holds_no_lane():
    w = why(line_of([merge()], [merge(pc="lg", repo="watchdog")]))
    assert w["code"] == "next"


def test_same():
    a, b = row(same="k", can=["lg"]), row(same="k")
    w = why(line_of([row(), a, b], [held()]))
    assert (w["code"], w["text"]) == ("same", "2번째와 함께 시작")
    assert w["long"] == "같은 워크트리의 같은 시험이라 한 번만 돌고 결과를 함께 받는다"


def test_unseen():
    w = why(line_of([row(can=[])], pcs=[pc("lg", "unseen"), pc("tower")]))
    assert (w["code"], w["text"], w["phone"]) == ("unseen", "PC 를 재는 중", "")
    assert w["long"] == "관제소가 막 떠서 PC 를 재고 있다. 30초 안에 정해진다"


def test_unseen_before_none():                          # Review Focus 4
    assert why(line_of([row(can=[])], pcs=[pc("lg", "unseen"), pc("tower", "busy")]))["code"] == "unseen"


def test_refused():
    w = why(line_of([row(can=[], refused={"lg": NOW - 10}, alone=True)]))
    assert (w["code"], w["text"], w["phone"]) == ("refused", "lg 가 받지 않음 · 곧 다시 보냄", "갈 PC 없음")
    assert w["long"] == "lg 가 메모리가 모자라 이 시험을 돌려보냈다. 2분 안에 다시 보낸다"


def test_alone():
    r = row(can=[], alone=True, cands=["lg", "tower"])
    w = why(line_of([r], pcs=[off("lg"), off("tower")]))
    assert (w["code"], w["text"], w["phone"]) == ("alone", "lg·tower 빼 둠 · tower 가 비면 그래도 시작", "갈 PC 없음")
    assert w["long"] == "받는 PC 가 없어 tower 에서 도는 시험이 끝나면 차례 없이 시작한다"


def test_none():
    w = why(line_of([row(can=[])], pcs=[off("lg"), pc("tower"), off("x1")]))
    assert (w["code"], w["text"], w["phone"]) == ("none", "lg·x1 빼 둠 · tower 에선 안 돈다", "갈 PC 없음")
    assert w["long"] == "이 시험은 lg 와 x1 에서만 돈다. 하나라도 다시 받으면 시작한다"


def test_none_single_candidate():
    w = why(line_of([row(can=[], cands=["lg"])], pcs=[off("lg"), pc("tower")]))
    assert w["long"] == "이 시험은 lg 에서만 돈다. 다시 받으면 시작한다"


def test_none_words_group_by_reason():
    w = why(line_of([row(can=[])], pcs=[pc("lg", "down"), pc("tower"), off("x1")]))
    assert w["text"] == "lg 닿지 않음, x1 빼 둠 · tower 에선 안 돈다"


def test_none_keeps_off_until():
    w = why(line_of([row(can=[], cands=["x1"])], pcs=[pc("lg"), off("x1", "빼 둠 — 22:00 까지")]))
    assert w["text"] == "x1 22:00 까지 빼 둠 · lg 에선 안 돈다"


def test_fallback():
    r = row("merge", can=["tower"], cands=["lg", "tower", "x1"], fallback=True)
    w = why(line_of([r], pcs=[off("lg"), pc("tower"), off("x1")]))
    assert (w["code"], w["text"], w["phone"]) == ("fallback", "lg·x1 빼 둠 · tower 가 비면 시작", "")
    assert w["long"] == "원래 lg 와 x1 에서 도는 시험인데 둘 다 안 받아 tower 로 보낸다"


def test_retry():
    w = why(line_of([row(late=True, pc="lg", called=NOW - 200)]))
    assert (w["code"], w["text"]) == ("retry", "lg 에서 시작 못 함 · 다시 부름")
    assert w["long"] == "불렀는데 3분 안에 시작하지 않아 다음 시험을 먼저 보냈다. 제자리로 돌아와 다시 불린다"


def test_soon():
    w = why(line_of([row()]))
    assert (w["code"], w["text"]) == ("soon", "곧 시작")
    assert w["long"] == "lg 가 비어 있어 10초 안에 불린다"


def test_soon_when_the_row_ahead_heads_elsewhere():
    w = why(line_of([row(can=["tower"]), row(can=["lg", "tower"])], [held("tower")]))
    assert w["code"] == "soon"


def test_ride():
    w = why(line_of([merge(3250), merge(3251, ride=1)], [held()]))
    assert (w["code"], w["text"]) == ("ride", "1번째와 함께 시작할 수 있음")
    assert w["long"] == "같은 저장소의 머지는 4건까지 한 게이트로 간다. 몇 건이 함께 갈지는 불릴 때 정해진다"


def test_skip():
    w = why(line_of([row(can=[]), row()], skip_ahead=False))
    assert (w["code"], w["text"]) == ("skip", "1번째가 떠나야 시작")
    assert w["long"] == "앞 시험이 못 떠나면 뒤도 기다리는 설정이다"


def test_skip_when_the_free_pc_waits_behind_a_busy_one():
    w = why(line_of([row(can=["lg"]), row(can=["tower"])], [held("lg")], skip_ahead=False))
    assert w["text"] == "1번째가 떠나야 시작"


def test_skip_when_both_wait_for_different_busy_pcs():
    """tower 가 비어도 `next_calls` 는 1번째에서 멈춘다."""
    w = why(line_of([row(can=["lg"]), row(can=["tower"])], [held("lg"), held("tower")], skip_ahead=False))
    assert (w["code"], w["text"]) == ("skip", "1번째가 떠나야 시작")


def test_skip_setting_is_silent_while_waiting_for_the_same_busy_pc():
    assert why(line_of([row(), row()], [held()], skip_ahead=False))["code"] == "after"


def test_next():
    w = why(line_of([row()], [held()], pcs=[pc("lg")]))
    assert (w["code"], w["text"], w["phone"]) == ("next", "lg 가 비면 시작", "")
    assert w["long"].startswith("lg 에서 도는 시험이 끝나면 바로 시작한다")


def test_next_two_pcs():
    w = why(line_of([row(can=["lg", "tower"], cands=["lg", "tower"])], [held("lg"), held("tower")],
                    pcs=[pc("lg"), pc("tower")]))
    assert w["text"] == "lg·tower 중 하나가 비면 시작"
    assert w["long"] == "lg·tower 에서 도는 시험이 끝나면 바로 시작한다"


def test_after_counts_only_rows_that_share_a_pc():
    ahead = [row(can=["tower"]), row(can=["lg"])]
    w = why(line_of([*ahead, row()], [held("lg"), held("tower")], pcs=[pc("lg"), pc("tower")]))
    assert (w["code"], w["text"]) == ("after", "앞 1건 다음에 lg 에서 시작")
    assert w["long"] == "앞의 1건이 먼저다. 머지, 배치, 세션 순서이고 같은 급은 온 차례다"


def test_after_two_pcs():
    both = dict(can=["lg", "tower"], cands=["lg", "tower"])
    w = why(line_of([row(**both), row(**both)], [held("lg"), held("tower")], pcs=[pc("lg"), pc("tower")]))
    assert w["text"] == "앞 1건 다음 빈 PC 에서 시작"


# ── 덧말 ──

def test_empty_pc_that_cannot_take_it_is_said():        # 디자인 점검 High 2
    w = why(line_of([merge(can=["lg"], cands=["lg", "x1"])], [held("lg")], pcs=[pc("lg"), pc("tower"), off("x1")]))
    assert w["text"] == "lg 가 비면 시작 · tower 에선 안 돈다"
    assert w["long"] == ("lg 에서 도는 시험이 끝나면 바로 시작한다. tower 는 비어 있지만 이 시험은 lg 와 x1 에서만 돈다")


def _hot(**kw):
    r = row("batch", came=NOW - 360, can=["lg"], cands=["lg", "tower"], **kw)
    return line_of([r], [held("lg")], pcs=[pc("lg"), pc("tower", "busy")])


def test_hot_tail_counts_down():
    w = why(_hot())
    assert w["text"].endswith(" · 14분 뒤엔 tower 도")
    assert w["long"].endswith(". tower 가 과부하라 온 지 20분까지는 다른 PC 를 먼저 기다린다")


def test_hot_tail_wins_over_the_later_tails():
    line = _hot(same="k")
    line["running"].append(run(pc="x1", same="k"))
    assert why(line)["text"].endswith(" · 14분 뒤엔 tower 도")


def test_late_twin_tail():
    w = why(line_of([row(same="k")], [run(pc="lg", same="k")]))
    assert w["text"] == "lg 가 비면 시작 · 도는 것보다 늦게 옴"
    assert w["long"].endswith(". 도는 시험은 이 호출보다 먼저 시작해 그 뒤에 고친 코드를 재지 않았다. 그래서 따로 돈다")


def test_same_behind_a_called_twin():
    line = line_of([row(same="k"), row(same="k")], [run(pc="lg", same="k", state="called")], pcs=[pc("lg")])
    for i in (0, 1):                                    # 불린 것이 앞의 기다림보다 먼저다 — 그것이 둘을 함께 맨다
        w = why(line, i)
        assert (w["code"], w["text"]) == ("same", "시작하는 같은 시험과 함께 시작")
        assert w["long"] == "같은 워크트리의 같은 시험이라 한 번만 돌고 결과를 함께 받는다"


def test_no_tail_on_a_ride_row():
    w = why(line_of([merge(3250), merge(3251, ride=1)], [held("lg")]))
    assert w["text"] == "1번째와 함께 시작할 수 있음"


# ── PC 마다 ──

def test_pcs_lines():
    r = row("batch", came=NOW - 360, can=["lg", "y"], cands=["lg", "tower", "x1", "y"])
    line = line_of([r], [held("lg")], pcs=[pc("lg"), pc("tower", "busy"), off("x1"), pc("y"), pc("z")])
    before = copy.deepcopy(line)
    assert why(line)["pcs"] == [("lg", "도는 시험이 끝나면"), ("tower", "14분 뒤부터"), ("x1", "빼 둠 — 다시 켤 때까지"),
                                ("y", "비어 있음"), ("z", "이 시험은 안 돈다")]
    assert line == before                                # 읽기만 한다


# ── 도는 행 ──

def test_state_left():
    assert lw.state(run(ran=9 * 60), line_of()) == {"code": "run", "icon": "progress_activity", "text": "도는 중 · 12분쯤 남음",
                                                    "time": "9분째"}
    assert lw.state(run(ran=21 * 60), line_of())["text"] == "도는 중 · 1분쯤 남음"


def test_over_normal():
    assert lw.state(run(ran=29 * 60), line_of())["text"] == "도는 중 · 보통보다 8분 넘김"


def test_state_unknown_normal():
    assert lw.state(run(ran=9 * 60, kind="other"), line_of())["text"] == "도는 중"
    speed = line_of(speed={("esq-test", "tower"): 21.0})
    part = run(ran=60, pc="tower", cls="batch", label="batch-gate", here_only=True)
    assert lw.state(part, speed)["text"] == "도는 중"
    for other in (run(ran=60, pc="tower", cls="batch", label="batch-gate"), run(ran=60, pc="tower", here_only=True)):
        assert lw.state(other, speed)["text"] == "도는 중 · 20분쯤 남음"


def test_state_called():
    s = lw.state(run(state="called", called=NOW - 30), line_of())
    assert s == {"code": "called", "icon": "play_arrow", "text": "시작하는 중", "time": "방금"}


@pytest.mark.parametrize("code,tail", [("off", " · 다음부터 빼 둠"), ("net", " · 다음부터 사내망 밖"), ("down", " · 지금 닿지 않음"),
                                       ("busy", "")])
def test_state_pc_taken_out(code, tail):
    line = line_of(pcs=[pc("lg", code)])
    assert lw.state(run(ran=9 * 60), line)["text"] == "도는 중 · 12분쯤 남음" + tail


def test_state_says_why_the_pc_is_lost():
    p = pc("lg", "down")
    p["reasons"][0]["word"] = "이름 안 풀림"
    assert lw.state(run(ran=9 * 60), line_of(pcs=[p]))["text"].endswith(" · 지금 이름 안 풀림")


# ── 시간, 부른 쪽, 이름 ──

def test_ago_and_mins():
    assert [lw.ago(s) for s in (0, 59, 240, 119 * 60, 120 * 60, 125 * 60)] == ["방금", "방금", "4분째", "119분째", "2시간째", "2시간 5분째"]
    assert [lw.mins(s) for s in (30, 240, 125 * 60)] == ["방금", "4분", "2시간 5분"]


def test_who():
    three = merge(reqs=[{"id": i, "issue_id": i, "title": ""} for i in (1, 2, 3)])
    assert lw.who(three) == "EdgeSquare 머지 3건 함께"
    assert lw.who(three, bare=True) == "머지 3건 함께"
    assert lw.who(row(riders=2)) == "EdgeSquare 세션 3건 함께"
    assert lw.who(row("batch", repo_label="관제소")) == "관제소 배치"
    assert lw.who(merge()) == "EdgeSquare 머지"


def test_batch_name():
    assert lw.batch_name(row("batch", label="batch-gate")) == "배치 게이트"
    assert lw.batch_name(row("batch", label="batch-gate", here_only=True)) == "배치 게이트 tower 몫"
    assert lw.batch_name(row("batch", label="batch-gate 타워 몫")) == "배치 게이트"
    assert lw.batch_name(row("batch", label="batch-gate", here_only=True), here="hp") == "배치 게이트 hp 몫"
    assert lw.name(row("batch", label="batch-gate", here_only=True), here="hp") == "배치 게이트 hp 몫"
    assert lw.batch_name(row("batch", label="main-check 01234567")) == "main 전체 시험"
    assert lw.batch_name(row("batch", waiter="publish:12", label="x")) == "공개 발행 시험"


def test_name_without_issue():
    assert lw.name(row("batch", label="batch-gate")) == "배치 게이트"
    assert lw.name(row(label="내 시험")) == "내 시험"
    assert lw.name(row(label="")) == "이슈 없는 세션 시험"


# ── PC 한 줄 ──

@pytest.mark.parametrize("p,word,own,icon,text", [
    (pc("lg"), "비어 있음", False, "dns", "lg 비어 있음"),
    (off("x1"), "빼 둠", False, "dns", "x1 빼 둠"),
    (off("x1", "빼 둠 — 22:00 까지"), "22:00 까지 빼 둠", False, "dns", "x1 22:00 까지 빼 둠"),
    (pc("x1", "power"), "전원에 안 꽂힘", False, "dns", "x1 전원에 안 꽂힘"),
    (pc("x1", "net"), "사내망 밖", False, "dns", "x1 사내망 밖"),
    (pc("x1", "closed"), "PC 에서 닫음", False, "dns", "x1 PC 에서 닫음"),
    (pc("lg", "unseen"), "재는 중", False, "dns", "lg 재는 중"),
    (pc("tower", "busy"), "과부하", True, "priority_high", "tower 비어 있음 · 과부하라 머지 아닌 시험은 20분 기다린 뒤 받는다"),
    (pc("lg", "down"), "닿지 않음", True, "priority_high", "lg 닿지 않음"),
    (pc("lg", "auth", text="관제소 키를 안 받는다 — bin/pc check lg"), "손볼 것", True, "handyman", "lg 손볼 것 · 관제소 키를 안 받는다"),
    (pc("lg", "agent", text="PC 쪽 프로그램이 없거나 낡았다 — bin/pc check lg"), "손볼 것", True, "handyman",
     "lg 손볼 것 · PC 쪽 프로그램이 없거나 낡았다"),
])
def test_pc_state(p, word, own, icon, text):
    assert lw.pc_state(p, NOW) == {"word": word, "own": own, "icon": icon, "text": text}


def test_pc_state_down_says_when_and_hot_wait_is_passed_through():
    at = NOW - 3600
    fmt = "%H:%M" if time.localtime(at)[:3] == time.localtime(NOW)[:3] else "%m-%d %H:%M"
    assert lw.pc_state(pc("lg", "down", last=at), NOW)["text"] == "lg 닿지 않음 · 마지막 " + time.strftime(fmt, time.localtime(at))
    assert "10분 기다린 뒤" in lw.pc_state(pc("tower", "busy"), NOW, hot_wait=600)["text"]


# ── 이슈 행 ──

def test_issue_words_prefers_running():
    line = line_of([row(issue_ids=[2636], can=["lg"])], [run(issue_ids=[2636])])
    assert lw.issue_words(2636, line) == {"text": "lg 에서 시험 도는 중 · 5분째 · 하나 더 1번째", "phone": "시험 5분째", "work": True}


def test_issue_words_prefers_run_over_called():
    line = line_of([], [run(issue_ids=[1], state="called", called=NOW, pc="tower"), run(issue_ids=[1])])
    assert lw.issue_words(1, line)["text"].startswith("lg 에서 시험 도는 중")


def test_issue_words_called():
    line = line_of([], [merge(issue_ids=[1], state="called", called=NOW, pc="lg")])
    assert lw.issue_words(1, line) == {"text": "lg 에서 시험 시작하는 중", "phone": "시험 시작하는 중", "work": True}


def test_issue_words_waiting():
    line = line_of([row(), row(issue_ids=[2653])], [held()], pcs=[pc("lg")])
    assert lw.issue_words(2653, line) == {"text": "시험 줄 2번째 · 앞 1건 다음에 lg 에서 시작 · 4분째", "phone": "시험 2번째 · 4분째",
                                          "work": False}


def test_issue_words_no_pc_drops_time():
    line = line_of([row(), row(issue_ids=[2653], can=[])], [held()], pcs=[pc("lg"), off("x1")])
    assert lw.issue_words(2653, line)["phone"] == "시험 2번째 · 갈 PC 없음"


def test_issue_words_halted():
    line = line_of([row(issue_ids=[1], came=NOW - 31 * 60)], halted=NOW - 600)
    assert lw.issue_words(1, line) == {"text": "시험 줄 멈춤 · 31분째", "phone": "시험 줄 멈춤 · 31분째", "work": False}


def test_bundle_counts_every_issue():
    line = line_of([], [merge(pc="lg", issue_ids=[2645, 2647], started=NOW - 9 * 60)])
    for iid in (2645, 2647):
        assert lw.issue_words(iid, line)["text"] == "lg 에서 게이트 도는 중 · 9분째"
    assert lw.issue_words(2647, line)["phone"] == "게이트 9분째"


def test_issue_words_none():
    assert lw.issue_words(1, line_of()) is None


# ── 머리 ──

def test_head_scope():
    waiting = [row() for _ in range(4)] + [row(repo="watchdog") for _ in range(3)]
    line = line_of(waiting, [run(), run(repo="watchdog", pc="tower")])
    assert lw.head(line) == "도는 중 2 · 기다림 7"
    assert lw.head(line, only="edge") == "도는 중 2 · 기다림 4 (전체 7)"


def test_head_called_and_idle():
    assert lw.head(line_of([row()], [run(state="called")])) == "시작하는 중 1 · 기다림 1"
    assert lw.head(line_of()) == "쉼"


def test_icons_table_covers_what_is_returned():
    used = {lw.state(run(), line_of())["icon"], lw.state(run(state="called"), line_of())["icon"]}
    used |= {lw.pc_state(p, NOW)["icon"] for p in (pc("lg"), pc("lg", "busy"), pc("lg", "auth"))}
    assert used == set(lw.ICONS)


# ── 가장자리 ──

def test_fallback_target_outside_candidates_still_has_its_pc_line():
    r = row("merge", can=["tower"], cands=["lg", "x1"], fallback=True)
    w = why(line_of([r], pcs=[off("lg"), pc("tower"), off("x1")]))
    assert dict(w["pcs"])["tower"] == "비어 있음"


def test_no_candidate_pc_leaves_no_broken_sentence():
    w = why(line_of([row(can=[], cands=[])], pcs=[pc("tower", "off")]))
    assert (w["code"], w["text"], w["long"]) == ("none", "갈 PC 없음", "")


def test_usual_time_that_rounds_to_zero_is_unknown():
    assert lw.state(run(ran=300), line_of(speed={("esq-test", "lg"): 0.4}))["text"] == "도는 중"


# ── 숫자로 끝나는 PC 이름의 조사 ──

def test_particles_after_a_name_ending_in_a_digit():
    only = dict(can=["x1"], cands=["x1", "x3"])
    nxt = why(line_of([row(**only)], [held("x1")], pcs=[pc("x1"), off("x3")]))
    assert nxt["text"] == "x1 이 비면 시작"
    assert why(line_of([row(**only)], pcs=[pc("x1"), off("x3")]))["long"] == "x1 이 비어 있어 10초 안에 불린다"
    idle = why(line_of([row(can=["lg"], cands=["lg"])], [held("lg")], pcs=[pc("lg"), pc("x1")]))
    assert idle["long"].endswith(". x1 은 비어 있지만 이 시험은 lg 에서만 돈다")
    refused = why(line_of([row(can=[], refused={"x1": NOW})], pcs=[pc("x1")]))
    assert refused["text"] == "x1 이 받지 않음 · 곧 다시 보냄" and refused["long"].startswith("x1 이 메모리가")
    hot = row("batch", came=NOW - 360, can=["lg"], cands=["lg", "x1"])
    busy_here = {**pc("x1", "busy"), "ssh": "local"}
    assert why(line_of([hot], [held("lg")], pcs=[pc("lg"), busy_here]))["long"].endswith(
        ". x1 이 과부하라 온 지 20분까지는 다른 PC 를 먼저 기다린다")


def test_particles_in_none_alone_and_fallback():
    gone = why(line_of([row(can=[], cands=["x1", "x2"])], pcs=[off("x1"), off("x2")]))
    assert gone["long"].startswith("이 시험은 x1 과 x2 에서만")
    here = {**off("x1"), "ssh": "local"}
    alone = why(line_of([row(can=[], alone=True, cands=["x1"])], pcs=[here]))
    assert alone["text"] == "x1 빼 둠 · x1 이 비면 그래도 시작"
    fb = why(line_of([row("merge", can=["x3"], cands=["x1", "x2"], fallback=True)], pcs=[off("x1"), off("x2"), pc("x3")]))
    assert fb["text"] == "x1·x2 빼 둠 · x3 이 비면 시작"
    assert fb["long"] == "원래 x1 과 x2 에서 도는 시험인데 둘 다 안 받아 x3 으로 보낸다"


# ── 거절한 PC 의 줄 ──

def test_refused_pc_line_wins_over_the_hot_countdown():
    r = row("batch", came=NOW - 360, can=[], cands=["lg", "tower"], refused={"tower": NOW, "lg": NOW})
    w = why(line_of([r], pcs=[pc("lg"), pc("tower", "busy"), pc("x1")]))
    assert w["pcs"] == [("lg", "받지 않음 · 곧 다시 보냄"), ("tower", "받지 않음 · 곧 다시 보냄"), ("x1", "이 시험은 안 돈다")]


def test_candidate_that_is_merely_not_in_can_is_not_said_to_refuse_the_test():
    """거절의 시한은 지났는데 `can` 은 아직 옛 값이다 — 후보인 PC 에 「안 돈다」라고 하지 않는다."""
    w = why(line_of([row(can=["x1"])], [held("lg")]))
    assert dict(w["pcs"])["lg"] == "도는 시험이 끝나면"


# ── 배치 뒤 차례 ──

def test_after_long_when_batch_and_session_come_in_order():
    w = why(line_of([row(), row()], [held()], pcs=[pc("lg")], after_merge="came"))
    assert w["long"] == "앞의 1건이 먼저다. 머지가 먼저이고 나머지는 온 차례다"


# ── `pcs` 와 어긋나지 않게 ──

def test_a_pc_that_takes_no_heavy_tests_is_never_called_empty():
    """줄 화면에서 「비어 있음」은 시험을 받을 수 있다는 말이다 — 세션만 받는 PC 도 그 말을 안 듣는다."""
    word = "무거운 시험 안 받음"
    shut = pc("x1", "noheavy")
    for p in (shut, {**pc("x1"), "slots": 0}):
        assert lw.pc_state(p, NOW) == {"word": word, "own": False, "icon": "dns", "text": f"x1 {word}"}
        line = line_of([row(cands=["lg"], can=["lg"])], [held()], pcs=[pc("tower"), pc("lg"), p])
        assert "x1" not in why(line)["text"]
    shut["name"] = "lg"
    line = line_of([], [held()], pcs=[pc("tower"), shut])
    assert lw.state(line["running"][0], line)["text"].endswith("다음부터 " + word)


def test_reason_words_cover_pcs():
    assert set(pcs.REASONS) <= set(lw._WORD)
    assert lw._TAKEN_OUT == (*pcs.TAKEN_OUT, "cap_day", "cap_hour")     # 트래픽 한도는 「다음부터」 글만이다(이슈 #20768)


def test_unknown_reason_code_is_said_in_its_own_text():
    new = pc("lg", "later", text="새 까닭")
    assert lw.pc_state(new, NOW) == {"word": "새 까닭", "own": False, "icon": "dns", "text": "lg 새 까닭"}
    assert why(line_of([row(can=[], cands=["lg"])], pcs=[new]))["text"] == "lg 새 까닭"
    assert lw.state(run(ran=9 * 60), line_of(pcs=[new]))["text"] == "도는 중 · 12분쯤 남음"
    bare = {**pc("lg", "later"), "reasons": [{"code": "later"}]}
    assert lw.pc_state(bare, NOW)["text"] == "lg"


# ── 요청을 모르는 머지 ──

@pytest.mark.parametrize("reqs", [[], [{"id": 0, "issue_id": 1, "title": ""}]])
def test_lane_without_a_queue_number(reqs):
    w = why(line_of([merge(3250)], [merge(pc="lg", reqs=reqs)]))
    assert (w["code"], w["text"], w["vf"]) == ("lane", "같은 저장소 앞 요청을 기다림", "")
    assert w["long"] == "EdgeSquare 의 머지는 한 번에 하나만 돈다. lg 에서 도는 머지가 끝나야 시작한다"


# ── 저장소별 머지 표의 배치 칸, 내보내기 까닭(이슈 #2669) ──

def gate(**kw):
    kw.setdefault("label", "batch-gate develop")
    return row("batch", **kw)


def test_gate_cell_words():
    running = run(cls="batch", label="batch-gate develop", ran=8 * 60)
    assert lw.gate_cell(line_of(running=[running]), "edge") == "lg 8분째"
    assert lw.gate_cell(line_of(waiting=[merge(), gate()]), "edge") == "줄 2번째"
    assert lw.gate_cell(line_of(waiting=[merge(), merge(), gate(), gate()]), "edge") == "줄 3·4번째"
    assert lw.gate_cell(line_of(waiting=[merge(), gate()], running=[running]), "edge") == "lg 8분째 · 줄 2번째"
    called = run(cls="batch", label="batch-gate develop", state="called", called=NOW - 10)
    assert lw.gate_cell(line_of(running=[called]), "edge") == "lg 시작하는 중"


def test_gate_cell_is_empty_without_a_gate_in_the_line():
    other = [gate(repo="watchdog"), row("batch", label="main-check"), merge()]
    assert lw.gate_cell(line_of(waiting=other), "edge") == ""
    assert lw.gate_cell(None, "edge") == ""
    assert lw.gate_cell({"unread": True}, "edge") == "못 읽음"


def test_gate_reason_names_the_first_waiting_share():
    line = line_of(waiting=[merge(), merge(), merge(), gate(came=NOW - 660), gate(came=NOW - 60)])
    assert lw.gate_reason(line, "edge") == ("시험 줄 4번째 · 11분째", NOW - 660)
    halted = line_of(waiting=[gate(came=NOW - 31 * 60)], halted=NOW - 600)
    assert lw.gate_reason(halted, "edge")[0] == "시험 줄 멈춤 · 31분째"
    assert lw.gate_reason(line_of(running=[run(cls="batch", label="batch-gate x")]), "edge") is None
    assert lw.gate_reason({"unread": True}, "edge") is None


def test_phone_tail_keeps_only_the_place_in_the_line():
    """폰 한 줄 꼬리(390)에 저장소와 게이트 이름까지 서면 기다리는 까닭이 잘린다 — 실제 `codestage` 글로 잰다."""
    import codestage
    import flow_view
    from test_codestage import E1, _gate, _req, _rf, NOW as AT
    for waiting, phone in (("시험 줄 4번째 · 11분째", "시험 4번째 · 11분째"), ("시험 줄 2번째 · 2시간 5분째", "시험 2번째 · 2시간 5분째"),
                           ("시험 줄 1번째 · 방금", "시험 1번째 · 방금"), ("시험 줄 멈춤 · 31분째", "시험 줄 멈춤 · 31분째")):
        det = codestage.judge(_req(1, 2, "edge", "merged", E1, updated="2026-12-05T17:00:00"), _rf(
            "edge", pre=frozenset({E1}), gate=_gate(running_since="2026-12-05T17:20:00", waiting=waiting)), AT)["det"]
        assert lw.gate_phone(det) == phone
        html, gone = flow_view._phone({"lead": "work"}, "why", det + " · 관제소 배포 전")
        assert f">{phone}</span>" in html and not gone
    for other in ("시험 줄 4번째 · 11분째", "EdgeSquare 17:20 시작", ""):
        assert lw.gate_phone(other) == "" and flow_view._phone({"lead": "work"}, "why", other) == (None, False)


@pytest.mark.parametrize("code,word", [("cap_day", "하루 트래픽 넘음"), ("cap_hour", "1시간 트래픽 넘음")])
def test_over_the_traffic_cap_reads_in_the_line(code, word):
    """한도를 넘은 PC 의 낱말, 도는 행의 꼬리 「다음부터」(이슈 #20768) — 도는 시험은 안 옮긴다."""
    st = lw.pc_state(pc("lg", code, text="트래픽 글"), 0)
    assert (st["word"], st["own"], st["text"]) == (word, False, f"lg {word}")
    assert lw.state(run(), line_of(pcs=[pc("lg", code)]))["text"].endswith(f" · 다음부터 {word}")
