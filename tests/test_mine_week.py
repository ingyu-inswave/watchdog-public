"""「내가 할 일」 매주 하는 일 쓰기 길(이슈 #20152 판 3 작업 4) — `POST /issues/<id>/week`(`mineweekact.handle_week`)와
초안 작업 목록 `batch.draft_jobs`.

기준일은 `tracker.today_str` 를 2026-12-09(수)로 둔다(시험마다 바꾸는 것은 그 자리에서 다시 둔다). 이름은 모두 지어낸 것이다."""
import json
import re
from datetime import datetime, timedelta

import pytest

import batch
import mineweek
import mineweekact
import teamrange
import tracker
from helpers import LiveConsole, new_issue
from test_repo_jobs import _job, _manifest, _register

TODAY = "2026-12-09"            # 수요일

WEEKLY = """\
    [[jobs]]
    key = "weekly"
    name = "주간보고 초안"
    action = "session"
    prompt = "주간보고 초안을 쓴다"
    when = [{ dow = "thu", at = "08:30" }]
    """
MONTHLY = """\
    [[jobs]]
    key = "monthly"
    name = "월간 정리"
    action = "session"
    prompt = "월간 정리를 쓴다"
    when = [{ dow = "wed", at = "08:30" }]
    """
NIGHTLY = """\
    [[jobs]]
    key = "nightly"
    name = "야간"
    action = "command"
    run = ["true"]
    when = [{ dow = "mon-fri", at = "02:00" }]
    """


@pytest.fixture(autouse=True)
def _wed(monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)


@pytest.fixture
def jobs(conn, tmp_path):
    """저장소 `rk` 에 선언 셋(session 둘, command 하나)을 커밋해 등록하고 행을 맞춘 뒤 `weekly` 만 켠다."""
    _register(conn, tmp_path, _manifest(WEEKLY, MONTHLY, NIGHTLY))
    batch.sync_repo_jobs(conn, "2026-12-09T01:00:00")
    tracker.batch_set_enabled(conn, _job(conn, "repo.rk.weekly")["id"], True)
    return conn


def _post(iid, **kw):
    form = {"token": ["tok"], "fmt": ["json"]}
    form.update({k: [str(v)] for k, v in kw.items()})
    code, body, loc = mineweekact.handle_week(iid, form)
    assert loc == ""
    return code, json.loads(body)


def _was(conn, iid):
    row = tracker.get(conn, iid)
    return mineweek.was_of(row["due"], row["state"], tracker.repeat_get(conn, iid))


def _logs(conn, iid):
    return [dict(r) for r in conn.execute("SELECT id, text, src_kind FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def _weekly(conn, title="주간 보고 올리기", *, days="목", due="2026-12-10", **rep):
    iid = new_issue(conn, title, owner="me", due=due)
    tracker.repeat_put(conn, iid, days=days, **rep)
    return iid


def _state(conn, iid):
    """기한과 반복 줄의 여섯 칸 — 되돌리기가 바이트 그대로 되쓰는지 잰다."""
    rep = tracker.repeat_get(conn, iid)
    cols = None if rep is None else tuple(rep[k] for k in ("days", "job", "done", "draft_due", "draft_at"))
    return tracker.get(conn, iid)["due"], cols


# ------------------------------------------------------------------ 초안 작업 목록

def test_draft_jobs_lists_session_jobs_only(jobs):
    conn = jobs
    got = batch.draft_jobs(conn)
    assert [j["key"] for j in got] == ["repo.rk.weekly", "repo.rk.monthly"]        # 선언 차례, command 없음
    weekly, monthly = got
    assert weekly["on"] is True and weekly["name"] == "주간보고 초안"
    assert weekly["when"] == "매주 목 08:30" and weekly["scheds"] == [({3}, "08:30")]
    assert weekly["jid"] == _job(conn, "repo.rk.weekly")["id"]
    assert monthly["on"] is False and monthly["when"] == "매주 수 08:30"
    import repos
    repos.set_enabled(conn, "rk", False)
    assert batch.draft_jobs(conn) is None


def test_draft_jobs_without_repos_is_none(conn):
    assert batch.draft_jobs(conn) is None


def test_draft_jobs_daily_is_all_days(conn, tmp_path):
    """선언의 `daily`(스케줄 `*`)는 이레 모두다 — 어긋남 줄이 서지 않는다(F8)."""
    _register(conn, tmp_path, _manifest(WEEKLY.replace('dow = "thu"', 'dow = "daily"')))
    batch.sync_repo_jobs(conn, "2026-12-09T01:00:00")
    (j,) = batch.draft_jobs(conn)
    assert j["scheds"] == [(set(range(7)), "08:30")] and j["when"] == "매일 08:30"
    assert mineweek.mismatch("목", j["scheds"]) == ""


@pytest.mark.parametrize("dow", ["*", "3", "0,3", "4,5,6", "2"])
def test_sched_word_matches_batch_label(dow):
    """같은 스케줄이면 `mineweek.sched_word`(어긋남 줄)와 `batch.dow_label` + 시각(고르개·배치 화면)의 글이 같다."""
    assert mineweek.sched_word([(batch._dows(dow), "08:30")]) == f"{batch.dow_label(dow)} 08:30"


# ------------------------------------------------------------------ 이번 차례 끝·건너뛰기

def test_end_moves_due_and_logs_memo(conn):
    a = _weekly(conn)
    code, got = _post(a, do="end", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    assert got["due"] == "2026-12-17" and tracker.get(conn, a)["due"] == "2026-12-17"
    assert tracker.repeat_get(conn, a)["done"] == "2026-12-10"
    last = _logs(conn, a)[-1]
    assert last["text"] == "12/10(목) 차례를 끝냈다" and last["src_kind"] == "web"
    assert got["said"] == "12/10(목) 차례를 끝냈다. 다음은 12/17(목)"
    assert got["sec"] == "soon"
    assert got["updated"] == _was(conn, a)
    assert got["undo"]["undo"] == "1" and got["undo"]["lid"] == last["id"] and got["undo"]["was"] == got["updated"]


def test_end_late_goes_after_today(conn, monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-12")          # 토요일 — 늦게 끝낸다
    a = _weekly(conn)
    assert _post(a, do="end", was=_was(conn, a))[1]["due"] == "2026-12-17"
    b = _weekly(conn, "월목 보고", days="월목")
    assert _post(b, do="end", was=_was(conn, b))[1]["due"] == "2026-12-14"


def test_skip(conn):
    a = _weekly(conn)
    code, got = _post(a, do="skip", was=_was(conn, a))
    assert code == 200 and got["said"] == "건너뛰었다. 다음은 12/17(목)"
    assert _logs(conn, a)[-1]["text"] == "12/10(목) 차례를 건너뛰었다"
    assert tracker.repeat_get(conn, a)["done"] == "2026-12-10"
    assert tracker.get(conn, a)["due"] == "2026-12-17"


def test_end_without_due_refused(conn):
    a = _weekly(conn, due=None)
    code, got = _post(a, do="end", was=_was(conn, a))
    assert code == 409 and got["ok"] is False and f"#{a}" in got["said"]
    assert tracker.repeat_get(conn, a)["done"] == ""


# ------------------------------------------------------------------ 요일 바꾸기

def test_day_toggle_creates_changes_and_clears(conn):
    a = new_issue(conn, "보고서 올리기", owner="me", due="2026-12-11")
    n_logs = len(_logs(conn, a))
    code, got = _post(a, do="day", day="월", was=_was(conn, a))
    assert code == 200 and got["said"] == "매주로 바꿨다. 다음은 12/14(월)"
    assert tracker.repeat_get(conn, a)["days"] == "월" and tracker.get(conn, a)["due"] == "2026-12-14"
    code, got = _post(a, do="day", day="목", was=_was(conn, a))
    assert code == 200 and got["said"] == "요일을 바꿨다. 다음은 12/10(목)"
    assert tracker.repeat_get(conn, a)["days"] == "월목" and tracker.get(conn, a)["due"] == "2026-12-10"
    _post(a, do="day", day="월", was=_was(conn, a))
    code, got = _post(a, do="day", day="목", was=_was(conn, a))
    assert code == 200 and got["said"] == "반복을 껐다. 기한은 그대로다"
    assert tracker.repeat_get(conn, a) is None and tracker.get(conn, a)["due"] == "2026-12-10"
    assert len(_logs(conn, a)) == n_logs                                       # 기록 줄은 늘지 않는다


def test_day_change_counts_after_done(conn):
    """요일을 바꾸면 이미 끝낸 차례 뒤의 첫 요일이다(계획이 정한 것 2)."""
    a = _weekly(conn, due="2026-12-17", done="2026-12-10")
    code, got = _post(a, do="day", day="금", was=_was(conn, a))
    assert code == 200 and tracker.get(conn, a)["due"] == "2026-12-11"
    assert tracker.repeat_get(conn, a)["days"] == "목금"


@pytest.mark.parametrize("day", ["", "월목", "x", "월,"])
def test_day_bad_value(conn, day):
    a = _weekly(conn)
    before = _state(conn, a)
    code, got = _post(a, do="day", day=day, was=_was(conn, a))
    assert code == 400 and got["ok"] is False
    assert _state(conn, a) == before


# ------------------------------------------------------------------ 초안 작업 고르기

def test_job_pick_and_clear(jobs):
    conn = jobs
    a = _weekly(conn)
    code, got = _post(a, do="job", job="repo.rk.weekly", was=_was(conn, a))
    assert code == 200 and got["said"] == "초안 작업을 이었다 — 주간보고 초안"
    assert tracker.repeat_get(conn, a)["job"] == "repo.rk.weekly"
    code, got = _post(a, do="job", job="", was=_was(conn, a))
    assert code == 200 and got["said"] == "초안 없이 직접 쓴다"
    assert tracker.repeat_get(conn, a)["job"] == ""
    # 화면은 빈 값을 안 싣는다(`_mineKit.post`, F7) — `job` 칸이 없어도 떼기다
    _post(a, do="job", job="repo.rk.weekly", was=_was(conn, a))
    code, got = _post(a, do="job", was=_was(conn, a))
    assert code == 200 and got["said"] == "초안 없이 직접 쓴다" and tracker.repeat_get(conn, a)["job"] == ""
    # 꺼진 작업·선언에 없는 작업·command 작업은 못 고른다
    for key in ("repo.rk.monthly", "repo.rk.nope", "repo.rk.nightly"):
        code, got = _post(a, do="job", job=key, was=_was(conn, a))
        assert code == 409 and got["said"] == "고를 수 없는 작업이다 — 꺼져 있거나 선언에 없다", key
    assert tracker.repeat_get(conn, a)["job"] == ""


def test_job_on_not_weekly_refused(jobs):
    conn = jobs
    a = new_issue(conn, "그냥 일", owner="me", due="2026-12-10")
    code, got = _post(a, do="job", job="repo.rk.weekly", was=_was(conn, a))
    assert code == 409 and got["said"] == "매주 하는 일이 아니다"


def test_job_taken_by_open_issue_refused(jobs):
    conn = jobs
    b = _weekly(conn, "먼저 쥔 일", job="repo.rk.weekly")
    a = _weekly(conn)
    code, got = _post(a, do="job", job="repo.rk.weekly", was=_was(conn, a))
    assert code == 409 and got["ok"] is False and got["said"] == f"이미 #{b} 이 쓴다"
    assert tracker.repeat_get(conn, a)["job"] == "" and tracker.repeat_get(conn, b)["job"] == "repo.rk.weekly"


def test_job_taken_from_closed_issue(jobs):
    conn = jobs
    b = _weekly(conn, "닫힌 일", job="repo.rk.weekly")
    tracker.update(conn, b, state="done")
    a = _weekly(conn)
    code, got = _post(a, do="job", job="repo.rk.weekly", was=_was(conn, a))
    assert code == 200 and got["ok"] is True
    assert tracker.repeat_get(conn, a)["job"] == "repo.rk.weekly" and tracker.repeat_get(conn, b)["job"] == ""


# ------------------------------------------------------------------ 되돌리기

@pytest.mark.parametrize("do", ["end", "skip", "day-on", "day-change", "day-off", "job"])
def test_undo_each_restores_exact(jobs, do):
    conn = jobs
    if do == "day-on":
        a = new_issue(conn, "보고서 올리기", owner="me", due="2026-12-11")
        kw = {"do": "day", "day": "월"}
    else:
        a = _weekly(conn, days="월목" if do == "day-off" else "목", job="repo.rk.monthly", done="2026-12-03",
                    draft_due="2026-12-10", draft_at="2026-12-09T08:30:00")
        kw = {"end": {"do": "end"}, "skip": {"do": "skip"}, "day-change": {"do": "day", "day": "금"},
              "day-off": {"do": "day", "day": "월"}, "job": {"do": "job", "job": "repo.rk.weekly"}}[do]
    if do == "day-off":
        _post(a, do="day", day="목", was=_was(conn, a))           # 월목 → 월, 이제 월을 끄면 반복이 꺼진다
    before, logs_before = _state(conn, a), _logs(conn, a)
    code, got = _post(a, was=_was(conn, a), **kw)
    assert code == 200 and got["ok"] is True, got
    assert _state(conn, a) != before
    code, back = _post(a, **got["undo"])
    assert code == 200 and back["ok"] is True and back["said"] == "되돌렸다"
    assert _state(conn, a) == before
    assert _logs(conn, a) == logs_before                                  # 끝·건너뛰기의 메모 줄도 없어진다
    assert back["updated"] == _was(conn, a) and back["due"] == (before[0] or "")
    # 두 번 되돌리기는 지문이 달라 거절된다
    code, again = _post(a, **got["undo"])
    assert code == 409 and again.get("stale") is True


def test_undo_refuses_stale(conn):
    a = _weekly(conn)
    code, got = _post(a, do="end", was=_was(conn, a))
    tracker.update(conn, a, due="2026-12-24")                             # 손으로 기한을 바꿨다
    after = _state(conn, a), _logs(conn, a)
    code, back = _post(a, **got["undo"])
    assert code == 409 and back["ok"] is False and back["stale"] is True
    assert (_state(conn, a), _logs(conn, a)) == after


def test_undo_refuses_old(conn, monkeypatch):
    a = _weekly(conn)
    code, got = _post(a, do="end", was=_was(conn, a))
    after = _state(conn, a), _logs(conn, a)
    at = datetime.fromisoformat(json.loads(got["undo"]["snap"])["at"])
    late = (at + timedelta(seconds=mineweek.UNDO_MAX_SEC + 1)).strftime("%Y-%m-%dT%H:%M:%S")
    monkeypatch.setattr(tracker, "_now", lambda: late)
    code, back = _post(a, **got["undo"])
    assert code == 409 and back["ok"] is False
    assert (_state(conn, a), _logs(conn, a)) == after


@pytest.mark.parametrize("draft_at", ["2026-12-09 08:30:00", "2026-12-09T08:30", "2026-12-09 08:30"])
def test_undo_end_accepts_draft_at_forms(conn, draft_at):
    """`draft_at` 이 빈칸 가름이거나 분 단위여도 「이번 차례 끝」 되돌리기가 선다 — 때 칸은 `mineweek._stamp` 하나로 잰다."""
    a = _weekly(conn, job="repo.rk.weekly", draft_due="2026-12-10", draft_at=draft_at)
    before, logs_before = _state(conn, a), _logs(conn, a)
    code, got = _post(a, do="end", was=_was(conn, a))
    assert code == 200
    code, back = _post(a, **got["undo"])
    assert code == 200 and back["ok"] is True, back
    assert _state(conn, a) == before and _state(conn, a)[1][4] == draft_at
    assert _logs(conn, a) == logs_before


def test_undo_refuses_future_at(conn, monkeypatch):
    a = _weekly(conn)
    code, got = _post(a, do="end", was=_was(conn, a))
    after = _state(conn, a), _logs(conn, a)
    at = datetime.fromisoformat(json.loads(got["undo"]["snap"])["at"])
    early = (at - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%S")      # 쓴 때가 지금보다 앞날이다
    monkeypatch.setattr(tracker, "_now", lambda: early)
    code, back = _post(a, **got["undo"])
    assert code == 409 and back["ok"] is False
    assert (_state(conn, a), _logs(conn, a)) == after


@pytest.mark.parametrize("snap", ["", "{", "[]", '{"due": "12/10"}',
                                  '{"due": "", "days": "목월", "job": "", "done": "", "draft_due": "", "draft_at": "", '
                                  '"at": "2026-12-09T08:00:00"}'])
def test_undo_bad_values(conn, snap):
    a = _weekly(conn)
    before = _state(conn, a)
    code, got = _post(a, undo="1", snap=snap, lid="", was=_was(conn, a))
    assert code == 400 and got["ok"] is False
    assert _state(conn, a) == before


@pytest.mark.parametrize("field,stamp", [("draft_at", "2026-12-09T08:30:00+09:00"), ("draft_at", "2026-12-09T08:30:00Z"),
                                         ("at", "2026-12-09T08:00:00+09:00")])
def test_undo_refuses_zoned_stamps(conn, field, stamp):
    """시간대가 붙은 때 칸은 되돌리기가 받지 않는다 — 받아 두면 naive 표식·이력과 견주는 자리(`_fresh_report`·`draft_state`·
    `_age`)가 TypeError 로 터진다(최종 리뷰 고침)."""
    a = _weekly(conn)
    snap = {"due": "2026-12-10", "days": "목", "job": "", "done": "", "draft_due": "", "draft_at": "", "at": "2026-12-09T08:00:00"}
    snap[field] = stamp
    before = _state(conn, a)
    code, got = _post(a, undo="1", snap=json.dumps(snap), lid="", was=_was(conn, a))
    assert code == 400 and got["ok"] is False
    assert _state(conn, a) == before


# ------------------------------------------------------------------ 거절

def test_refuse_team_closed_not_weekly(conn, monkeypatch):
    a = _weekly(conn)
    c = _weekly(conn, "닫힌 매주 일")
    tracker.update(conn, c, state="done")
    plain = new_issue(conn, "그냥 일", owner="me", due="2026-12-10")
    code, got = _post(plain, do="end", was=_was(conn, plain))
    assert code == 409 and got["said"] == "매주 하는 일이 아니다"
    code, got = _post(plain, do="skip", was=_was(conn, plain))
    assert code == 409 and got["said"] == "매주 하는 일이 아니다"
    code, got = _post(c, do="end", was=_was(conn, c))
    assert code == 409 and got["said"] == "끝난 일은 바꾸지 않는다"
    code, got = _post(a, do="later", was=_was(conn, a))
    assert code == 400 and got["ok"] is False
    code, got = _post(999999, do="end", was="x")
    assert code == 404 and got["said"] == "없는 이슈다"
    monkeypatch.setattr(teamrange, "is_team_id", lambda *a, **k: True)
    code, got = _post(a, do="end", was=_was(conn, a))
    assert code == 409 and got["said"] == "팀 이슈라 매주는 바꾸지 않는다"
    assert tracker.get(conn, a)["due"] == "2026-12-10" and tracker.repeat_get(conn, a)["done"] == ""


def test_stale_was_refused(conn):
    a = _weekly(conn)
    was = _was(conn, a)
    tracker.repeat_put(conn, a, days="월목")                               # 다른 기기에서 요일을 바꿨다
    before = _state(conn, a), _logs(conn, a)
    code, got = _post(a, do="end", was=was)
    assert code == 409 and got == {"ok": False, "stale": True, "said": mineweekact.STALE}
    assert (_state(conn, a), _logs(conn, a)) == before


def test_no_js_redirects(conn):
    a = _weekly(conn)
    form = {"token": ["tok"], "do": ["end"], "was": [_was(conn, a)]}
    assert mineweekact.handle_week(a, form) == (200, "", "/issues?t=mine")
    assert tracker.get(conn, a)["due"] == "2026-12-17"


def test_lead_setting(conn):
    assert mineweekact.lead(conn) == 1
    import people
    people.pref_set(conn, "mine.week_lead", None, "2")
    assert mineweekact.lead(conn) == 2
    people.pref_set(conn, "mine.week_lead", None, "엉뚱")                  # 못 읽으면 공장값
    assert mineweekact.lead(conn) == 1


def test_route_wired(monkeypatch):
    import console
    assert console.ISSUE_FORM_ACTIONS["week"] == "handle_week"
    assert console.parse_issue_path("/issues/7/week") == (7, "week")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    a = _weekly(conn)
    was = _was(conn, a)
    conn.close()
    with LiveConsole() as c:
        code, _loc, _body = c.post(f"/issues/{a}/week", {"do": "end", "was": was, "fmt": "json"}, token="bad")
        assert code == 403
        code, _loc, body = c.post(f"/issues/{a}/week", {"do": "end", "was": was, "fmt": "json"}, token="tok")
        assert code == 200 and json.loads(body)["ok"] is True
    conn = tracker.connect()
    assert tracker.get(conn, a)["due"] == "2026-12-17"
    conn.close()


def test_every_list_ends_only_this_turn(conn, monkeypatch):
    """이슈 #20619 — 매주 하는 일은 내 담당이 아니어도 어느 목록의 ⋯ 에서든 「완료로」(반복까지 닫는다) 대신 「이번 차례 끝」이다. 폰의 바로 맡길 수 있는
    행은 ⋯ 가 없어 시트의 줄이 그것이고, 어느 목록이 실은 지문이든 서버가 받는다."""
    import delegate_view
    import flow_view
    import made_view
    a, b = _weekly(conn), new_issue(conn, "매주가 아닌 일", owner="claude")
    c = new_issue(conn, "주간 점검", due="2026-12-10")            # 담당이 안 정해졌다 — 맡길 거리와 만든 순에 선다
    d = new_issue(conn, "클로드의 주간 점검", owner="claude", due="2026-12-10")
    for i in (c, d):
        tracker.repeat_put(conn, i, days="목")
    want = {i: _was(conn, i) for i in (a, c, d)}

    def menus(h):
        return {int(i): (ks.split()[0], (re.search(r'data-wwas="(\w+)"', rest) or [None, None])[1])
                for ks, i, rest in re.findall(r'<details class="rowmenu ra[^"]*" data-ra="([^"]*)" data-iid="(\d+)"([^>]*)>', h)}
    work, mine_tab = (menus(flow_view.render_list_fragment("tok", t=t)) for t in ("work", "mine"))
    made, h = menus(made_view.render_page({})), delegate_view.render_list_fragment("tok")
    give = menus(h)
    assert mine_tab[a] == made[a] == ("wend", want[a])
    assert work[d] == made[d] == ("wend", want[d]) and made[c] == ("wend", want[c])
    assert work[b][0] == made[b][0] == "done"
    assert give[c] == ("wend", want[c])
    sheet = re.findall(rf'<form method="post" action="/issues/{c}/(\w+)" data-pl="(\w+)" data-ra-f="\w+".*?</form>', h)
    assert sheet and {x for x in sheet if x[1] != "pin"} == {("week", "wend")}
    assert _post(c, do="end", was=give[c][1])[0] == 200

    # 닫힌 이슈와 팀 이슈(매주 쓰기를 안 받는다)는 지문이 없다
    tracker.update(conn, d, state="done")
    rows = [tracker.get(conn, i) for i in (a, c, d)]
    assert set(mineweekact.was_map(conn, rows)) == {a, c}
    monkeypatch.setattr(teamrange, "ranges_of", lambda _c: {"issue": (a, a)})
    assert set(mineweekact.was_map(conn, rows)) == {c}
