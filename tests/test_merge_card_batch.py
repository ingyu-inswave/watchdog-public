"""설정 화면 머지 큐 카드가 드는 잡과 처리기의 `back`(이슈 #20168).

카드 몫 판정(`merge_card_jobs`)은 잡 표를 아는 `batch.py` 에 있다 — 선언의 작업 행, 선언 `[push] job` 의 배치 push 잡, 그것을
`follows` 하는 카탈로그 잡이다. 처리기 셋(켜고 끄기·시각 저장·지금 실행)은 같은 콘솔의 `/settings#merge-<키>` 꼴 `back` 만
받아 카드로 돌아가고, 그 밖의 값은 종전 `/batch` 갈래다.
"""
import os
import re
import urllib.parse

import pytest

import batch
import repos
import tracker

OLD = "2026-11-01T00:00:00"

MANI = """schema = 1
[repo]
base = "main"
[gate]
cmd = ["x"]
[push]
how = "batch"
job = "fake-push"
[[jobs]]
key = "cmd"
action = "command"
run = ["true"]
when = [{ at = "02:00" }]
[[on.merge]]
key = "hook"
action = "command"
run = ["true"]
"""


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _repo(conn, key="rk", *, on=True, text=MANI, ok=True, path="/없는/자리"):
    """등록 저장소 하나와 이 PC 의 실행기 행 — `ok` 가 거짓이면 선언을 못 읽었다."""
    repos.add(conn, key, github=f"o/{key}", base="main")
    conn.execute("INSERT INTO executor_repo(executor_id,repo_key,local_path,trusted,manifest_sha,manifest_ok,manifest_text,"
                 "manifest_error,reported_at) VALUES('local',?,?,1,'abc1234',?,?,?,?)",
                 (key, path, int(ok), text, "" if ok else "TOML 오류: 3행", OLD))
    conn.execute("UPDATE repo SET enabled=? WHERE key=?", (int(on), key))
    conn.commit()


def _job(conn, key, *, cat="", repo="", trigger="schedule", at="08:00", on=True):
    jid = tracker.batch_job_create(conn, key, cat, key, enabled=on, repo_key=repo, trigger=trigger)
    if at:
        tracker.batch_sched_add(conn, jid, "*", at)
    conn.commit()
    return jid


@pytest.fixture
def fake_push(monkeypatch):
    monkeypatch.setitem(batch.CATALOG, "fake-push", {"name": "가짜 push", "action": "command", "run": "x"})
    monkeypatch.setitem(batch.CATALOG, "fake-check", {"name": "가짜 검사", "action": "command", "run": "x",
                                                      "follows": "fake-push"})


def _keys(conn):
    return {rk: [m.job["key"] for m in v] for rk, v in batch.merge_card_jobs(conn).items()}


# ── 카드 몫 판정 ─────────────────────────────────────────────────────────

def test_card_owns_declared_rows_push_job_and_followers(conn, fake_push):
    _repo(conn)
    _job(conn, "repo.rk.hook", repo="rk", trigger="merge", at="")
    _job(conn, "repo.rk.cmd", repo="rk")
    _job(conn, "fake-check", cat="fake-check")
    _job(conn, "fake-push", cat="fake-push")
    _job(conn, "남의 잡", cat="issue-triage")
    got = batch.merge_card_jobs(conn)
    assert [(m.job["key"], m.rel) for m in got["rk"]] == [
        ("repo.rk.cmd", ""), ("fake-push", "push"), ("fake-check", "follow"), ("repo.rk.hook", "")]


def test_push_rows_come_before_merge_rows(conn, fake_push):
    text = MANI + '[[on.push]]\nkey = "after"\naction = "command"\nrun = ["true"]\n'
    _repo(conn, text=text)
    for k, trig in (("repo.rk.hook", "merge"), ("repo.rk.after", "push"), ("repo.rk.cmd", "schedule")):
        _job(conn, k, repo="rk", trigger=trig, at="" if trig != "schedule" else "08:00")
    assert _keys(conn)["rk"] == ["repo.rk.cmd", "repo.rk.after", "repo.rk.hook"]


def test_catalog_row_is_the_first_of_its_key(conn, fake_push):
    _repo(conn)
    first = _job(conn, "fake-push", cat="fake-push")
    _job(conn, "fake-push-2", cat="fake-push")
    assert [m.job["id"] for m in batch.merge_card_jobs(conn)["rk"] if m.rel == "push"] == [first]


def test_row_dropped_from_declaration_stays_off_the_card(conn):        # 판단 9
    _repo(conn)
    _job(conn, "repo.rk.cmd", repo="rk")
    _job(conn, "repo.rk.gone", repo="rk")
    assert _keys(conn)["rk"] == ["repo.rk.cmd"]


def test_unreadable_declaration_owns_rows_by_key_prefix_only(conn):     # C9
    _repo(conn, ok=False, text="")
    _job(conn, "repo.rk.a", repo="rk")
    _job(conn, "야간", repo="rk")
    assert _keys(conn)["rk"] == ["repo.rk.a"]


def test_broken_text_still_reads_the_push_job_loosely(conn, fake_push):
    # 검증은 못 지나도(base 불일치) TOML 로 읽히면 push 잡은 카드 몫이다
    _repo(conn, ok=True, text=MANI.replace('base = "main"', 'base = "다른"'))
    _job(conn, "fake-push", cat="fake-push")
    _job(conn, "repo.rk.cmd", repo="rk")
    assert _keys(conn)["rk"] == ["repo.rk.cmd", "fake-push"]


def test_same_push_job_in_two_repos_goes_to_the_first(conn, fake_push):
    _repo(conn, "ra")
    _repo(conn, "rb")
    _job(conn, "fake-push", cat="fake-push")
    keys = _keys(conn)
    assert "fake-push" in keys["ra"] and "fake-push" not in keys["rb"]


def test_disabled_repo_still_has_its_card_jobs(conn, fake_push):        # 저장된 선언 사본을 검증해 읽는다
    _repo(conn, on=False)
    _job(conn, "repo.rk.cmd", repo="rk")
    _job(conn, "fake-push", cat="fake-push")
    assert _keys(conn)["rk"] == ["repo.rk.cmd", "fake-push"]


def test_repo_without_an_executor_row_owns_its_prefixed_rows(conn):
    repos.add(conn, "rk", github="o/rk", base="main")
    _job(conn, "repo.rk.a", repo="rk")
    assert _keys(conn) == {"rk": ["repo.rk.a"]}


def test_one_broken_repo_does_not_hide_the_others(conn, monkeypatch):
    _repo(conn, "ra")
    _repo(conn, "rb")
    _job(conn, "repo.rb.cmd", repo="rb")
    real = repos.validate_manifest

    def boom(text, *, base):
        if boom.n == 0:
            boom.n += 1
            raise RuntimeError("깨짐")
        return real(text, base=base)
    boom.n = 0
    monkeypatch.setattr(repos, "validate_manifest", boom)
    assert _keys(conn) == {"ra": [], "rb": ["repo.rb.cmd"]}


# ── back ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, want", [
    ("/settings#merge-rk", "/settings#merge-rk"), ("/batch", ""), ("https://x/settings#merge-rk", ""),
    ("//x/settings#merge-rk", ""), ('/settings#merge-rk"><b>', ""), ("/settings#merge-", ""), ("", ""),
    ("/settings#merge-rk\n", ""), ("/settings#merge-rk\nLocation: x", "")])
def test_safe_back(raw, want):
    assert batch.safe_back({"back": [raw]}) == want


def test_safe_back_without_the_field():
    assert batch.safe_back({}) == ""


def test_back_loc_puts_the_query_before_the_fragment():
    assert batch._back_loc("/settings#merge-rk", saved=5) == "/settings?saved=5#merge-rk"
    assert batch._back_loc("/settings#merge-rk") == "/settings#merge-rk"


def _toggle(conn, jid, **more):
    return batch.handle_toggle(jid, dict({"on": ["0"]}, **more))


def test_handlers_return_to_the_card_only_with_a_safe_back(conn, monkeypatch):
    jid = _job(conn, "잡", cat="issue-triage")
    assert _toggle(conn, jid, back=["/settings#merge-rk"])[2] == "/settings#merge-rk"
    assert _toggle(conn, jid)[2] == "/batch"
    assert _toggle(conn, jid, back=["//evil/settings#merge-rk"])[2] == "/batch"

    sid = tracker.batch_schedules(conn, jid)[0]["id"]
    form = {"sid": [str(sid)], f"preset_{sid}": ["daily"], f"at_{sid}": ["09:00"]}
    assert batch.handle_schedules(jid, dict(form, back=["/settings#merge-rk"]))[2] == f"/settings?saved={jid}#merge-rk"
    assert batch.handle_schedules(jid, dict(form, back=["/batch"]))[2] == f"/batch?saved={jid}"

    code, html, loc = batch.handle_run(jid, {"token": ["T"], "back": ["/settings#merge-rk"]})
    assert (code, loc) == (200, "")
    assert f'action="/batch/{jid}/run"' in html and '<input type="hidden" name="back" value="/settings#merge-rk">' in html
    assert '<a href="/settings#merge-rk">← 그만두기</a>' in html
    plain = batch.handle_run(jid, {"token": ["T"]})[1]
    assert 'name="back"' not in plain and '<a href="/batch">← 그만두기</a>' in plain

    back = {"token": ["T"], "confirm": ["1"], "back": ["/settings#merge-rk"]}
    for res, want, bare in (((None, batch._GATE_PREFIX + "안 열림"), f"/settings?gated={jid}#merge-rk", f"/batch?gated={jid}"),
                            ((None, "선점 패배"), f"/settings?raced={jid}#merge-rk", f"/batch?raced={jid}"),
                            ((True, "끝"), "/settings#merge-rk", "/batch")):
        monkeypatch.setattr(batch, "run_one", lambda j, manual=True, res=res: res)
        assert batch.handle_run(jid, back)[2] == want
        assert batch.handle_run(jid, {"token": ["T"], "confirm": ["1"]})[2] == bare
    monkeypatch.setattr(batch, "run_one", lambda j, manual=True: (False, "종료 1"))
    fail = batch.handle_run(jid, back)[1]
    assert 'href="/settings#merge-rk"' in fail and "배치로 돌아가기" not in fail


def test_schedule_error_links_back_to_the_card(conn):                   # Review Focus 5
    jid = _job(conn, "잡", cat="issue-triage")
    form = {"sid": [str(s["id"]) for s in tracker.batch_schedules(conn, jid)]}
    form.update({f"del_{s}": ["1"] for s in form["sid"]})
    code, html, loc = batch.handle_schedules(jid, dict(form, back=["/settings#merge-rk"]))
    assert (code, loc) == (200, "")
    assert 'href="/settings#merge-rk"' in html and "배치로 돌아가기" not in html and "머지 큐 설정으로 돌아가기" in html
    plain = batch.handle_schedules(jid, form)[1]
    assert "배치로 돌아가기" in plain and "merge-rk" not in plain
    assert tracker.batch_schedules(conn, jid)                               # 오류는 아무것도 안 지운다


def test_handlers_ignore_a_bad_back_in_the_error_page(conn):
    jid = _job(conn, "잡", cat="issue-triage")
    form = {"sid": [str(s["id"]) for s in tracker.batch_schedules(conn, jid)]}
    form.update({f"del_{s}": ["1"] for s in form["sid"]})
    html = batch.handle_schedules(jid, dict(form, back=['/settings#merge-rk"><script>']))[1]
    assert "배치로 돌아가기" in html and "merge-rk" not in html


# ── 카드 작업 행 HTML(Task 2) ─────────────────────────────────────────────

NOW = "2026-12-03T21:23:00"      # 목요일
BACK = "/settings#merge-rk"


def _jd(**kw):
    d = {"id": 7, "key": "k", "catalog_key": "issue-triage", "name": "잡", "enabled": 1, "last_status": "", "repo_key": "",
         "trigger": "schedule", "model": "", "effort": "", "created": OLD, "updated": OLD}
    d.update(kw)
    return d


def _sd(**kw):
    d = {"id": 70, "job_id": 7, "dow": "0,1,2,3,4", "at": "08:00", "enabled": 1, "last_run": None, "created": OLD,
         "updated": OLD}
    d.update(kw)
    return d


def _rd(at="2026-12-03T08:03:00", ok=1, detail="끝", rid=1):
    return {"id": rid, "job_id": 7, "at": at, "ok": ok, "detail": detail, "slot": ""}


def _item(job=None, scheds=None, runs=(_rd(),), rel=""):
    job = job or _jd()
    scheds = [_sd()] if scheds is None else scheds
    return (job, scheds, list(runs), batch.job_state(job, scheds, list(runs), None, NOW), rel)


def _li(item, **kw):
    return batch.merge_job_html("T", item, NOW, {}, back=BACK, **kw)


def _text(h):
    h = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _side(h, on):
    return re.sub(r'<span class="%s">(?:[^<]|<span class="msr[^>]*>[^<]*</span>)*</span>' % ("w-off" if on else "w-on"), "", h)


def _tail(li, on=True):
    t = _side(li, on)
    return t[t.index('<span class="mq-jt">'):t.index("</summary>")]


def _ed(li):
    return li[li.index('<div class="mq-ed'):]


def test_card_row_has_icon_two_lines_and_no_buttons_in_the_summary():     # 판단 12
    li = _li(_item())
    assert li.startswith('<li class="mq-job" data-job="7" data-title="잡" data-key="job-7">')
    summ = li[li.index("<summary"):li.index("</summary>")]
    assert "<button" not in summ and "<form" not in summ and 'class="mq-jn"' in summ and 'class="mq-jt"' in summ
    assert '<details name="mq">' in li and "expand_more" in summ and "chevron_right" in summ
    assert 'class="vh"' in summ


def test_card_tail_words():                                                # C6·C7, 판단 21
    assert _text(_tail(_li(_item()))) == "매주 월·화·수·목·금 08:00 · 지난 성공 12-03 08:03 · 다음 12-04 08:00"
    off = _li(_item(_jd(enabled=0)))
    assert off.startswith('<li class="mq-job off"')
    assert _text(_tail(off, on=False)) == "꺼짐 · 매주 월·화·수·목·금 08:00 · 지난 성공 12-03 08:03"
    failing = _tail(_li(_item(runs=[_rd(ok=0, detail="종료 1")])))
    assert _text(failing).startswith("지금도 실패 · 마지막 실패 12-03 08:03 · ") and 'class="t-bad"' in failing   # r3 판단 78
    assert "지난 성공" not in _text(failing)
    assert _text(_tail(_li(_item(rel="follow")))).startswith("push 뒤 · 매주 월·화·수·목·금 08:00 · ")
    hook = _jd(key="repo.rk.hook", catalog_key="", repo_key="rk", trigger="merge")
    assert _text(_tail(_li(_item(hook, scheds=[])))) == "머지 뒤 · 지난 성공 12-03 08:03"
    fresh = _jd(created="2026-12-03T09:00:00")                              # 지난 예정 뒤에 만들었다 — 놓침이 아니다
    assert _text(_tail(_li(_item(fresh, runs=[])))) == "매주 월·화·수·목·금 08:00 · 실행 기록 없음 · 다음 12-04 08:00"
    missed = _tail(_li(_item(runs=[])))
    assert _text(missed).startswith("예정 실행 놓침 · 12-03 08:00 몫 기록 없음 · ") and 'class="t-bad"' in missed


def test_failing_and_missed_rows_carry_the_red_icon():
    li = _li(_item(runs=[_rd(ok=0, detail="종료 1")]))
    summ = li[li.index("<summary"):li.index("</summary>")]
    assert "report_problem" in summ and "지금도 실패" in summ and "check_circle" not in summ


def test_on_row_icon_is_the_grey_schedule_like_the_tile():               # r3 판단 67
    li = _li(_item())
    jic = li[li.index('<span class="jic">'):li.index('class="mq-jn"')]
    assert '<span class="w-on"><span class="msr" aria-hidden="true">schedule</span></span>' in jic
    assert '<span class="w-off"><span class="msr" aria-hidden="true">pause_circle</span></span>' in jic
    assert "check_circle" not in jic
    css = open(os.path.join(ROOT, "web", "settings.css")).read()
    assert ".jic .w-on{color:var(--muted)}" in css
    assert ".bt-ic .w-on,.bt-st .w-on{color:var(--muted)}" in open(os.path.join(ROOT, "web", "batch.css")).read()


def _many(n):
    return [_rd(at=f"2026-12-0{3 - i // 3}T0{8 - i % 3}:03:00", rid=10 - i) for i in range(n)]


def test_expansion_holds_switch_times_run_and_history():
    job, sid, jid = _jd(), 70, 7
    for runs in ([], _many(2), _many(7)):
        x = _ed(_li(_item(job, runs=runs)))
        assert 'action="/batch/%d/toggle"' % jid in x and "data-bt-sw" in x and 'name="back" value="/settings#merge-rk"' in x
        assert 'role="switch"' in x and 'aria-checked="true"' in x and 'name="on" value="0"' in x
        assert 'action="/batch/%d/schedules"' % jid in x and 'name="preset_%d"' % sid in x and 'name="at_%d"' % sid in x
        assert 'name="del_%d" value="1"' % sid in x and 'name="new_preset"' in x and 'name="new_at"' in x
        assert 'value="custom"' in x and 'name="dow_%d"' % sid in x                   # C1 「직접」
        assert 'name="model"' not in x and 'name="effort"' not in x                  # 세션 잡이 아니면 세션 옵션이 없다
        assert 'action="/batch/%d/run"' % jid in x and "지금 실행" in x
        assert 'action="/batch/%d/delete"' % jid in x and "잡 삭제" in x and 'class="btn sm danger"' in x
        assert x.count("<li class=") == min(len(runs), batch.RUNS_SHOWN)              # _run_li 꼴
        assert x.count('name="token"') == x.count("<form") == x.count('name="back"') == 4
        assert ' id="' not in x                                                       # 폰 시트가 통째로 복제한다
        assert ("아직 실행 기록이 없다" in x) == (not runs)
    assert re.search(r'name="preset_70"[^>]*><option value="weekday" selected>', x)


def test_custom_days_are_ticked_and_the_preset_is_custom():
    x = _ed(_li(_item(scheds=[_sd(dow="1,3")])))
    assert '<option value="custom" selected>' in x
    assert 'name="dow_70" value="1" checked' in x and 'name="dow_70" value="3" checked' in x
    assert 'name="dow_70" value="0" checked' not in x


def test_off_job_switch_sends_on():
    x = _ed(_li(_item(_jd(enabled=0))))
    assert x.startswith('<div class="mq-ed off" data-job="7">') and 'name="on" value="1"' in x and 'aria-checked="false"' in x


def test_hook_rows_have_no_time_form():
    hook = _jd(key="repo.rk.hook", catalog_key="", repo_key="rk", trigger="merge")
    x = _ed(_li(_item(hook, scheds=[])))
    assert "/schedules" not in x and "/toggle" in x and "/run" in x and "/delete" in x
    assert 'name="model"' not in x                                               # 저장소 작업은 세션 옵션이 없다(배치 화면과 같다)


# ── 배치 타일에만 있던 것(리뷰 — 카드로 옮기며 잃지 않는다) ─────────────────

def test_session_job_edits_and_shows_its_launch_options():
    ses = _jd(catalog_key="issue-steward", model="opus", effort="high")
    x = _ed(_li(_item(ses)))
    form = x[x.index('action="/batch/7/schedules"'):]
    form = form[:form.index("</form>")]
    assert re.search(r'<select name="model" aria-label="모델"[^>]*>.*<option value="opus" selected>opus</option>', form)
    assert re.search(r'<select name="effort" aria-label="effort"[^>]*>.*<option value="high" selected>effort high</option>', form)
    assert ">저장</button>" in form and "시각 저장" not in form
    vals = x[x.index('<dl class="mq-vals">'):x.index("</dl>")]
    assert _text(vals) == "세션 옵션 model opus · effort high"
    plain = _ed(_li(_item(_jd(catalog_key="issue-steward"))))
    assert "지정 안 함 — 계정·CLI 기본" in plain and '<option value="" selected>모델 — 지정 안 함</option>' in plain
    assert '<dl class="mq-vals">' not in _ed(_li(_item()))                          # 명령 잡·실패 없음 — 값 줄이 없다


def test_session_job_without_schedules_still_has_the_options_form():
    x = _ed(_li(_item(_jd(catalog_key="issue-steward"), scheds=[])))
    assert 'action="/batch/7/schedules"' in x and 'name="model"' in x and 'name="new_at"' in x


def test_last_failure_text_shows_only_when_it_left_the_history():
    fail = _rd(at="2026-12-01T08:03:00", ok=0, detail="끝까지 읽어야 할 실패 글", rid=1)
    later = [_rd(at=f"2026-12-0{3 - h // 4}T0{8 - h % 4}:03:00", rid=20 - h) for h in range(7)]  # 그 뒤 성공 7번(최신 먼저)
    st = batch.job_state(_jd(), [_sd()], later, dict(fail, n=1), NOW, after=later)  # `batch_recent_failures` 가 준 마지막 실패
    assert st["kind"] == "recovered" and st["bad"]["id"] == 1                       # 실패는 지난 실행 5줄 밖이다
    x = _ed(_li((_jd(), [_sd()], later, st, "")))
    vals = x[x.index('<dl class="mq-vals">'):x.index("</dl>")]
    assert "마지막 실패" in vals and "끝까지 읽어야 할 실패 글" in vals and "12-01 08:03" in vals
    near = _ed(_li(_item(runs=[_rd(ok=0, detail="종료 1")])))                     # 지난 실행 줄에 이미 있다
    assert '<dl class="mq-vals">' not in near and "종료 1" in near


def test_repo_job_delete_says_it_comes_back_from_the_declaration():
    repo = _jd(key="repo.rk.cmd", catalog_key="", repo_key="rk")
    assert batch.REPO_DELETE_NOTE in _ed(_li(_item(repo)))
    assert batch.REPO_DELETE_NOTE not in _ed(_li(_item()))


# ── 착지 행(이슈 #20223 판 1 Task 6 — r3 판단 61·62·75·76, 구현자 몫 12·26) ────────────────────

def _vals(x):
    return _text(x[x.index('<dl class="mq-vals">'):x.index("</dl>")]) if '<dl class="mq-vals">' in x else ""


def _order(x, marks):
    at = [x.index(m) for m in marks]
    assert at == sorted(at), [m for _, m in sorted(zip(at, marks))]


def test_landed_row_is_open_and_marked_and_others_are_not():
    li = _li(_item(), landed=True)
    assert '<details name="mq" open data-landed><summary' in li
    plain = _li(_item())
    assert '<details name="mq"><summary' in plain and "data-landed" not in plain and "ed-fold" not in plain


def test_landed_value_line_follows_the_state():                                # 판단 62·75
    fail = _ed(_li(_item(runs=[_rd(ok=0, detail="종료 1")]), landed=True))       # 지난 실행 줄 안의 실패여도 맨 위에 싣는다
    assert _vals(fail) == "마지막 실패 12-03 08:03 종료 1"
    missed = _ed(_li(_item(runs=[]), landed=True))
    assert _vals(missed) == f"놓친 예정 12-03 08:00 — {batch.MISS_GRACE_MIN}분 넘게 기록이 없다"
    bad = _rd(at="2026-12-02T08:03:00", ok=0, detail="어제 실패", rid=1)
    good = _rd(at="2026-12-03T08:03:00", rid=2)
    st = batch.job_state(_jd(), [_sd()], [good, bad], dict(bad, n=1), NOW, after=[good])
    assert st["kind"] == "recovered"
    rec = _ed(_li((_jd(), [_sd()], [good, bad], st, ""), landed=True))
    assert _vals(rec) == "회복 마지막 실패 12-02 08:03 · 그 뒤 성공 12-03 08:03"
    assert '<dl class="mq-vals">' not in _ed(_li((_jd(), [_sd()], [good, bad], st, "")))  # 착지가 아니면 지금 규칙(다섯 줄 안이라 없다)
    assert '<dl class="mq-vals">' not in _ed(_li(_item(), landed=True))           # 탈이 없어졌다 — 값 줄 없이 펼친다


def test_landed_value_line_keeps_the_session_options_and_the_far_failure():
    ses = _ed(_li(_item(_jd(catalog_key="issue-steward"), runs=[_rd(ok=0, detail="종료 1")]), landed=True))
    assert _vals(ses) == "마지막 실패 12-03 08:03 종료 1 세션 옵션 지정 안 함 — 계정·CLI 기본"
    fail = _rd(at="2026-12-01T08:03:00", ok=0, detail="먼 실패 글", rid=1)
    later = [_rd(at=f"2026-12-0{3 - h // 4}T0{8 - h % 4}:03:00", rid=20 - h) for h in range(7)]
    st = batch.job_state(_jd(), [_sd()], later, dict(fail, n=1), NOW, after=later)
    vals = _vals(_ed(_li((_jd(), [_sd()], later, st, ""), landed=True)))
    assert vals.startswith("회복 마지막 실패 12-01 08:03 · 그 뒤 성공 12-03 08:03 ") and vals.endswith("마지막 실패 12-01 08:03 먼 실패 글")


def test_landed_row_cells_come_in_the_fix_order():                             # 판단 76
    x = _ed(_li(_item(runs=[_rd(ok=0, detail="종료 1")]), landed=True))
    _order(x, ['<dl class="mq-vals">', 'class="ed-sw"', 'class="ed-run"', '<section class="mq-hist">',
               '<details class="ed-fold">', 'class="ed-times"', 'class="ed-del"'])
    fold = x[x.index('<details class="ed-fold">'):]
    assert fold.startswith('<details class="ed-fold"><summary>') and "시각 편집" in fold[:fold.index("</summary>")]
    assert '</form></details><form action="/batch/7/delete"' in fold                                # 시각 폼이 접이 안에 그대로
    assert x.count('name="token"') == x.count("<form") == x.count('name="back"') == 4               # 폼 이름·처리기는 그대로
    assert ' id="' not in x
    plain = _ed(_li(_item(runs=[_rd(ok=0, detail="종료 1")])))                                     # 착지가 아닌 행은 제품 차례
    _order(plain, ['class="ed-sw"', 'class="ed-times"', 'class="ed-run"', '<section class="mq-hist">', 'class="ed-del"'])


def test_landed_hook_row_has_no_time_fold():
    hook = _jd(key="repo.rk.hook", catalog_key="", repo_key="rk", trigger="merge")
    x = _ed(_li(_item(hook, scheds=[]), landed=True))
    assert "ed-fold" not in x and "/schedules" not in x
    _order(x, ['class="ed-sw"', 'class="ed-run"', '<section class="mq-hist">', 'class="ed-del"'])


def test_delete_returns_to_the_card_only_with_a_safe_back(conn):
    jid = _job(conn, "잡", cat="issue-triage")
    code, html, loc = batch.handle_delete(jid, {"token": ["T"], "back": [BACK]})
    assert (code, loc) == (200, "") and tracker.batch_job(conn, jid) is not None
    assert f'action="/batch/{jid}/delete"' in html and f'<input type="hidden" name="back" value="{BACK}">' in html
    assert f'<a href="{BACK}">← 그만두기</a>' in html
    plain = batch.handle_delete(jid, {"token": ["T"]})[1]
    assert 'name="back"' not in plain and '<a href="/batch">← 그만두기</a>' in plain
    assert batch.handle_delete(jid, {"token": ["T"], "confirm": ["1"], "back": ["//evil#merge-rk"]})[2] == "/batch"
    assert tracker.batch_job(conn, jid) is None
    other = _job(conn, "둘", cat="issue-triage")
    assert batch.handle_delete(other, {"token": ["T"], "confirm": ["1"], "back": [BACK]})[2] == BACK
    repo = _job(conn, "repo.rk.cmd", repo="rk")
    assert batch.REPO_DELETE_NOTE in batch.handle_delete(repo, {"token": ["T"], "back": [BACK]})[1]


def test_options_only_save_for_a_session_job_without_schedules(conn):
    jid = tracker.batch_job_create(conn, "세션", "issue-steward", "세션", enabled=True)
    conn.commit()
    loc = batch.handle_schedules(jid, {"model": ["opus"], "effort": ["high"], "back": [BACK]})[2]
    assert loc == f"/settings?saved={jid}#merge-rk"
    job = tracker.batch_job(conn, jid)
    assert (job["model"], job["effort"]) == ("opus", "high") and tracker.batch_schedules(conn, jid) == []
    cmd = _job(conn, "명령", cat="issue-triage", at="")                         # 명령 잡은 저장할 것이 없다 — 종전 오류
    assert "스케줄이 하나도 안 남는다" in batch.handle_schedules(cmd, {"back": [BACK]})[1]
    ses2 = _job(conn, "세션2", cat="issue-steward")                               # 스케줄이 있으면 다 빼는 것은 여전히 오류
    sids = [str(s["id"]) for s in tracker.batch_schedules(conn, ses2)]
    form = {"sid": sids, "model": ["opus"], **{f"del_{s}": ["1"] for s in sids}}
    assert "스케줄이 하나도 안 남는다" in batch.handle_schedules(ses2, form)[1]
    assert tracker.batch_job(conn, ses2)["model"] in ("", None)


def test_names_are_escaped():
    li = _li(_item(_jd(name='<b>"잡"')))
    assert '<b>"잡"' not in li and 'data-title="&lt;b&gt;&quot;잡&quot;"' in li


def test_push_hint_sits_in_the_push_row_only():
    li = _li(_item(rel="push"), hint="알림 글")
    assert '<p class="hint">' in _ed(li) and "알림 글" in li
    assert '<p class="hint">' not in _li(_item(rel="push"))


def test_push_hint_names_the_other_timed_jobs():                          # 판단 16
    pre = _item(_jd(id=1, name="가 미리"), scheds=[_sd(id=1, job_id=1, at="06:20")])
    push = _item(_jd(id=2, name="push"), scheds=[_sd(id=2, job_id=2, at="07:00")], rel="push")
    chk = _item(_jd(id=3, name="검사"), scheds=[_sd(id=3, job_id=3, at="08:10")], rel="follow")
    hook = _item(_jd(id=4, key="repo.rk.h", catalog_key="", repo_key="rk", trigger="merge"), scheds=[])
    assert batch.merge_push_hint([pre, push, chk, hook]) == (
        "push 시각을 옮길 때는 앞뒤 작업 시각도 맞춘다 — "
        "가 미리 매주 월·화·수·목·금 06:20 · 검사 매주 월·화·수·목·금 08:10. 저절로 따라 옮겨지지 않으니 이 카드의 제 줄에서 고친다")
    assert batch.merge_push_hint([push, hook]) == ""


def test_banners_name_the_job():
    a, b = _item(_jd(id=1, name="가")), _item(_jd(id=2, name="나"))
    assert batch.merge_banners([a, b], NOW) == ""
    saved = batch.merge_banners([a, b], NOW, saved=2)
    assert "저장했다" in saved and "나" in saved and "가 —" not in saved
    assert "이미 처리됐다" in batch.merge_banners([a, b], NOW, raced=1)
    assert "조건이 아니라 안 띄웠다" in batch.merge_banners([a, b], NOW, gated=1)


def test_card_loaded_groups_items_by_repo(conn, fake_push):
    _repo(conn)
    _repo(conn, "r2")
    cmd = _job(conn, "repo.rk.cmd", repo="rk")
    push = _job(conn, "fake-push", cat="fake-push")
    conn.execute("INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail) VALUES(?,NULL,?,'',1,'끝')", (cmd, OLD))
    conn.commit()
    cards, refs = batch.merge_card_loaded(conn, NOW)
    assert [(x[0]["id"], x[4]) for x in cards["rk"]] == [(cmd, ""), (push, "push")]
    assert cards["r2"] == [] and isinstance(refs, dict)
    job, scheds, runs, st, rel = cards["rk"][0]
    assert [s["at"] for s in scheds] == ["08:00"] and len(runs) == 1 and st["kind"] in ("on", "miss")


# ── 배치 화면에서 빼고 저장소 줄(Task 3) ──────────────────────────────────

def _page_setup(conn):
    from helpers import mark_catalog_registered
    mark_catalog_registered(conn)
    conn.commit()


def _repo_line(html, rk="rk"):
    i = html.index(f'data-mq-repo="{rk}"')
    i = html.rindex("<a ", 0, i)
    return html[i:html.index("</a>", i) + 4]


def _panel(html, rk="rk"):
    i = html.index(f'id="bt-place-{rk}"')
    i = html.rindex("<details", 0, i)
    nxt = html.find('<details class="bt-sec', i + 1)
    return html[i:nxt if nxt > 0 else html.index('<div class="fbox-zero"')]


def test_card_jobs_leave_the_batch_tiles_and_one_line_per_repo_links_to_the_card(conn, fake_push):
    _repo(conn)
    owned = _job(conn, "repo.rk.cmd", repo="rk")
    push = _job(conn, "fake-push", cat="fake-push")
    orphan = _job(conn, "야간", repo="rk")                              # 키가 선언 꼴이 아니다 — 배치 화면에 남는다(옛 행)
    _page_setup(conn)
    html = batch.render_page("T", now=NOW)
    for jid in (owned, push):
        assert f'data-job="{jid}"' not in html
    assert f'data-job="{orphan}"' in html
    line = _repo_line(html)
    assert line.startswith('<a class="bt-mq" href="/settings#merge-rk" ')
    assert _text(line).startswith("머지 큐 작업 2개 — 머지 큐 설정에서 본다 켜짐 2 · ")
    # 줄은 그 저장소 판의 첫 갈래 머리 바로 아래다(이슈 #20223 판 1, 시안 r3 2회차 판단 3·10 고침)
    panel = _panel(html)
    assert panel[panel.index("</h3>") + 5:].startswith(line)
    # 거르기 칸이 접는 묶음(`data-wd-fhide`) 밖이고, 옮긴 잡의 이름·키로 걸러진다(web/listfind.js)
    assert "<div data-wd-fhide>" not in html[:html.index(line)]
    find = re.search(r'<a class="bt-mq" [^>]*data-wd-mq="([^"]*)">', html).group(1)
    assert find.split() == ["rk", "rk", "repo.rk.cmd", "repo.rk.cmd", "fake-push", "fake-push"]
    assert "저장소 작업은 설정 화면의 머지 큐 카드가 든다." in html


def test_failing_card_job_is_still_counted_and_named_on_its_repo_line(conn):
    _repo(conn)
    jid = _job(conn, "repo.rk.cmd", repo="rk")
    conn.execute("INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail) VALUES(?,NULL,?,'',0,'종료 1')",
                 (jid, "2026-12-03T08:03:00"))
    _page_setup(conn)
    html = batch.render_page("T", now=NOW)
    health = re.search(r'<p class="bt-health [^"]*">(.*?)</p>', html, re.S).group(1)
    assert _text(health).startswith("지금도 실패 1")
    line = _repo_line(html)
    assert "지금도 실패 · repo.rk.cmd" in _text(line) and line.startswith(f'<a class="bt-mq bad" href="/settings?job={jid}#merge-rk" ')
    assert f'data-job="{jid}"' not in html                                       # 카드 잡은 타일에 없다 — 머지 큐 줄이 센다


def test_non_repo_jobs_stay_and_no_repo_line_without_card_jobs(conn):     # 브리핑 같은 카탈로그 잡
    _repo(conn)
    cat = _job(conn, "남의 잡", cat="issue-triage")
    _page_setup(conn)
    html = batch.render_page("T", now=NOW)
    assert f'data-job="{cat}"' in html and 'class="bt-mq' not in html


def test_repo_line_uses_the_display_name(conn):
    _repo(conn, text=MANI.replace('base = "main"', 'base = "main"\nlabel = "이름 붙인 저장소"'))
    _job(conn, "repo.rk.cmd", repo="rk")
    _page_setup(conn)
    html = batch.render_page("T", now=NOW)
    assert "<h2>이름 붙인 저장소</h2>" in _panel(html) and 'aria-label="이름 붙인 저장소"' in html
    assert re.search(r'data-wd-mq="이름 붙인 저장소 rk ', _repo_line(html))


# ── 세션 옵션 「지정 안 함」으로 되돌리기(이슈 #20168 위임 처분 20168.5) ──────────────────────
# 폼 읽기(`parse_qs`)는 빈 값을 버린다 — 「지정 안 함」(`model=`)이 「칸 없음」과 같아져 옛 값이 남았다(사본 콘솔 실측).

@pytest.fixture
def sess_job(monkeypatch):
    monkeypatch.setitem(batch.CATALOG, "t-sess-20168", {"action": "session"})
    return {"catalog_key": "t-sess-20168", "model": "sonnet", "effort": "high"}


def test_opts_form_blank_choice_clears_when_fields_were_shown(sess_job):
    job = sess_job
    form = urllib.parse.parse_qs("opts_shown=1&model=&effort=")
    assert batch.parse_opts_form(job, form) == (("", ""), "")


def test_opts_form_without_fields_keeps_current_values(sess_job):
    job = sess_job
    assert batch.parse_opts_form(job, urllib.parse.parse_qs("sid=1")) == (("sonnet", "high"), "")


def test_both_opts_renderers_carry_the_shown_marker(sess_job):
    job = sess_job
    assert batch.OPTS_SHOWN in batch._opts_rows(job)
    assert batch.OPTS_SHOWN in batch._mq_opts(job)
    assert 'name="opts_shown"' in batch.OPTS_SHOWN


# ── 잡의 띠(이슈 #20277) ─────────────────────────────────────────────────

def test_row_strip_sits_outside_the_press_target_and_on_top_of_the_cell():
    li = _li(_item(), live="<i>띠</i>")
    strip = '<div class="mq-live"><i>띠</i></div>'
    assert li.endswith(f"</details>{strip}</li>") and li.count(strip) == 2
    assert f'data-job="7">{strip}' in li                            # 펼친 칸 맨 위 — 폰 시트가 이 칸을 복제한다
    assert strip not in re.search(r"<summary.*?</summary>", li, re.S).group(0)
    assert li.replace(strip, "") == _li(_item())                    # 띠가 없으면 종전 그대로


def test_landed_row_carries_the_strip_first():
    li = _li(_item(), live="<i>띠</i>", landed=True)
    assert 'data-landed' in li and li.index('class="mq-live"') < li.index("data-bt-sw")
