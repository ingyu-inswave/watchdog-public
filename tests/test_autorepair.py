"""배치 세션과 자동 수리 이슈의 지금(이슈 #20277) — 판정표, 산 세션 읽기, 줄의 자리, 조각."""
import datetime as dt
import os
import pathlib
import re

import pytest

import autorepair
import batch
import config
import sessguard
import tracker
from helpers import fake_job, fake_sessions, write_job_state, write_session

ROOT = pathlib.Path(__file__).resolve().parent.parent
TAG = tracker.REPAIR_TAG


def sess(state="run", mins=5, soft=False, href="", bg="aaaaaaaa"):
    return {"bg": bg, "sid": bg + "-1", "state": state, "soft": soft, "mins": mins, "href": href}


def judge(**kw):
    base = dict(issue_state="open", age=600, sess=None, known=True, asked=False, reqs=[], launched=False, auto=False)
    return autorepair.judge(**{**base, **kw})


# ── 판정표 ────────────────────────────────────────────────────────────

MERGING, MERGED = [(7, "approved")], [(7, "merged")]


@pytest.mark.parametrize("kw, state, word", [
    (dict(sess=sess("perm")), "perm", "막힘 · 권한 요청"),
    (dict(sess=sess("run", 12)), "run", "수리 중 · 12분"),
    (dict(asked=True), "ask", "답 기다림"),
    (dict(sess=sess("ask")), "ask", "답 기다림"),
    (dict(reqs=MERGING), "merge", "머지 기다림 · 큐 7"),
    (dict(reqs=MERGED), "landed", "고침 들어감 · 다음 점검 기다림"),
    (dict(sess=sess("idle", 60)), "idle", "수리 세션 쉬는 중 · 1시간"),
    (dict(sess=sess("idle", 61)), "idle_over", "막힘 · 수리 세션이 1시간 1분째 멈춤"),
    (dict(issue_state="hold"), "hold", "보류"),
    (dict(launched=True), "over", "막힘 · 수리 세션이 끝났는데 안 고쳐짐"),
    (dict(auto=True), "wait", "수리 기다림"),
    (dict(age=15), "wait", "수리 기다림"),
    (dict(age=16), "none", "막힘 · 수리 세션이 안 뜸"),
])
def test_every_row_of_the_table(kw, state, word):
    got = judge(**kw)
    assert got[:2] == (state, word)
    assert got[2] == (word.partition("막힘 · ")[2])          # 까닭은 막힌 줄에만 있다


@pytest.mark.parametrize("upper, kw", [
    ("perm", dict(sess=sess("perm"), asked=True, reqs=MERGING)),
    ("run", dict(sess=sess("run"), asked=True, reqs=MERGING)),
    ("ask", dict(asked=True, reqs=MERGING)),
    ("merge", dict(reqs=[(6, "merged"), (7, "waiting")], sess=sess("idle", 999))),
    ("landed", dict(reqs=MERGED, sess=sess("idle", 999), launched=True)),
    ("idle", dict(sess=sess("idle", 3), issue_state="hold")),
    ("idle_over", dict(sess=sess("idle", 999), issue_state="hold")),
    ("hold", dict(issue_state="hold", launched=True)),
    ("over", dict(launched=True, auto=True, age=1)),
    ("wait", dict(auto=True, age=999)),
])
def test_upper_row_wins(upper, kw):
    assert judge(**kw)[0] == upper


def test_failed_last_request_is_not_landed():
    assert judge(reqs=[(6, "merged"), (7, "failed")], launched=True)[0] == "over"


def test_text_ask_while_queued_waits_for_the_merge():
    assert judge(sess=sess("ask", soft=True), reqs=MERGING)[0] == "merge"
    assert judge(sess=sess("ask"), reqs=MERGING)[0] == "ask"
    assert judge(sess=sess("ask", soft=True), reqs=MERGED)[0] == "ask"
    assert judge(sess=sess("ask", soft=True), reqs=MERGING, asked=True)[0] == "ask"


def test_unread_registry_is_never_stuck():
    assert judge(known=False, launched=True) == ("unread", "수리 세션을 못 물어봄", "")
    assert judge(known=False)[0] == "unread"
    assert judge(known=False, reqs=MERGING)[0] == "merge"
    assert judge(known=False, auto=True)[0] == "wait"


def test_unknown_minutes_are_left_out_and_not_stuck():
    assert judge(sess=sess("idle", None))[:2] == ("idle", "수리 세션 쉬는 중")
    assert judge(sess=sess("run", None))[1] == "수리 중"


# ── 산 세션 ───────────────────────────────────────────────────────────

NOW = dt.datetime.now().replace(microsecond=0)


def ms(mins):
    return int((NOW - dt.timedelta(minutes=mins)).timestamp() * 1000)


def row(bg="aaaaaaaa", name="batch-fix", status="busy", started=30, at=5, waiting_for=""):
    return {"bg": bg, "sid": bg + "-1", "name": name, "status": status, "started_at": ms(started), "status_at": ms(at),
            "waiting_for": waiting_for, "spare": False}


def one(r, job=None):
    if job is not None:
        write_job_state(r["bg"], job)
    return autorepair.job_sessions([r], NOW).get("fix")


def test_session_job():
    assert autorepair.session_job("batch-edge-push") == "edge-push"
    for name in ("", None, "#7 batch-edge-push", "merge-7-x"):
        assert autorepair.session_job(name) == ""


def test_session_states():
    got = one(row())
    assert (got["state"], got["mins"], got["bg"], got["href"]) == ("run", 30, "aaaaaaaa", "")       # 시작부터, 제공자 없음
    assert (one(row(status="idle"))["state"], one(row(status="idle"))["mins"]) == ("idle", 5)        # 그 상태부터
    assert one(row(status="waiting", waiting_for="permission prompt"))["state"] == "perm"
    assert one(row(status="waiting", waiting_for="dialog open"))["state"] == "ask"
    assert one(row(status="shell"))["state"] == "run"
    asked = one(row(status="idle"), {"state": "blocked", "tempo": "blocked"})
    assert (asked["state"], asked["soft"]) == ("ask", True)
    assert one(row(status="idle"), {"state": "working", "inFlight": {"kinds": ["local_agent"]}})["state"] == "run"


@pytest.mark.parametrize("state", ["done", "stopped", "failed"])
def test_ended_session_is_left_out(state):
    assert one(row(status="idle"), {"state": state}) is None


def test_limit_stopped_session_is_idle(monkeypatch):
    monkeypatch.setattr(batch, "_limit_stopped", lambda sid: True)
    assert one(row(status="idle"), {"state": "blocked", "tempo": "blocked"})["state"] == "idle"
    assert one(row(status="waiting", waiting_for="permission prompt"))["state"] == "perm"


def test_latest_live_session_of_a_job_wins():
    live = [row("bbbbbbbb", started=10), row("aaaaaaaa", started=90), row("cccccccc", name="#7 1회 다른 일")]
    assert {k: v["bg"] for k, v in autorepair.job_sessions(live, NOW).items()} == {"fix": "bbbbbbbb"}
    write_job_state("bbbbbbbb", {"state": "done"})
    assert autorepair.job_sessions(live, NOW)["fix"]["bg"] == "aaaaaaaa"


def test_session_link_comes_from_the_provider(monkeypatch):
    fake_sessions(monkeypatch)
    assert one(row())["href"].endswith("/aaaaaaaa-1")


def test_read_live(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], "aaaaaaaa-1", name="batch-fix", status="busy")
    assert [r["name"] for r in autorepair.read_live()] == ["batch-fix"]

    def broken():
        raise sessguard.RegistryError("x")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    assert autorepair.read_live() is None
    assert autorepair.job_sessions(None, NOW) == {}


# ── 줄 ────────────────────────────────────────────────────────────────

@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(batch, "_ensure_plugin_jobs", lambda: None)
    monkeypatch.setitem(config.__dict__, "SELF_REPO", ("home", ""))
    fake_job(monkeypatch, "fix", {"name": "수리", "action": "session", "owner": "rk", "repair_tag": "CI", "follows": "lead",
                                 "payload": "x", "seed": []})
    c = tracker.connect()
    yield c
    c.close()


def issue(conn, tags="CI,repo:rk", title="빨강", ago=600, state="open"):
    iid = tracker.create(conn, title, tags=f"{tags},{TAG}", size="S", state=state)
    made = (NOW - dt.timedelta(minutes=ago)).isoformat()
    conn.execute("UPDATE issue SET created=? WHERE id=?", (made, iid))
    conn.commit()
    return iid


def add_job(conn, *, on=True, sched=True, key="fix"):
    jid = tracker.batch_job_create(conn, key, key, "수리", enabled=on)
    if sched:
        conn.execute("INSERT INTO batch_schedule(job_id,dow,at,created,updated) VALUES(?,'*','10:10','','')", (jid,))
        conn.commit()
    return jid


def ran(conn, jid, detail, ago):
    conn.execute("INSERT INTO batch_run(job_id,at,slot,ok,detail) VALUES(?,?,'',1,?)",
                 (jid, (NOW - dt.timedelta(minutes=ago)).isoformat(), detail))
    conn.commit()


def lines(conn, live=()):
    return autorepair.lines(conn, live=live if live is None else list(live), now=NOW)


def test_only_open_repair_issues_in_made_order(conn):
    late, early = issue(conn, ago=10), issue(conn, ago=90)
    tracker.create(conn, "사람 일", tags="CI,repo:rk", size="S")
    done = issue(conn)
    tracker.update(conn, done, state="done")
    assert [x["iid"] for x in lines(conn)] == [early, late]


def test_line_shape_and_job_place(conn):
    jid, iid = add_job(conn), issue(conn)
    got, = lines(conn)
    assert got == {"iid": iid, "title": "빨강", "job": "fix", "repo": "rk", "state": "wait", "word": "수리 기다림",
                   "stuck": False, "why": "", "sess": None, "place": f"/batch?job={jid}#job-{jid}"}
    assert autorepair.place_href(got) == autorepair.job_href(conn, "fix") == got["place"]


def test_place_on_the_settings_card(conn, monkeypatch):
    jid = add_job(conn)
    issue(conn)
    monkeypatch.setattr(batch, "merge_card_jobs", lambda c: {"rk": [batch.MergeJob({"id": jid}, "follow")]})
    assert autorepair.place_href(lines(conn)[0]) == autorepair.job_href(conn, "fix") == f"/settings?job={jid}#merge-rk"


def test_unknown_job_href_falls_to_the_batch_screen(conn):
    assert autorepair.job_href(conn, "gone") == "/batch"


@pytest.mark.parametrize("tags, repo", [("repo:rk", "rk"), ("CI,repo:other", "other"), ("CI,repo:none", "home"), ("", "home")])
def test_issue_without_a_job_falls_to_main_check(conn, tags, repo):
    add_job(conn)
    issue(conn, tags=tags)
    got, = lines(conn)
    assert (got["job"], got["repo"], got["state"]) == ("", repo, "none")
    assert autorepair.place_href(got) == f"/merge?repo={repo}#main-{repo}"


def test_deleted_job_row_falls_to_main_check(conn):
    issue(conn)
    assert (lines(conn)[0]["job"], autorepair.place_href(lines(conn)[0])) == ("", "/merge?repo=rk#main-rk")


@pytest.mark.parametrize("kw", [dict(on=False), dict(sched=False)])
def test_job_that_is_off_will_not_launch(conn, kw):
    add_job(conn, **kw)
    issue(conn)
    got, = lines(conn)
    assert (got["job"], got["state"], got["stuck"]) == ("fix", "none", True)


def test_launch_before_the_issue_does_not_count(conn):
    jid = add_job(conn)
    issue(conn, ago=60)
    ran(conn, jid, "세션 bbbbbbbb 발사", 90)
    ran(conn, jid, "게이트 — 발사 안 함: 초록", 30)
    assert lines(conn)[0]["state"] == "wait"
    ran(conn, jid, "세션 cccccccc 발사\nopus", 20)
    assert lines(conn)[0]["state"] == "over"
    assert lines(conn, None)[0]["state"] == "unread"


def test_attached_session_then_job_session_then_followed_session(conn):
    add_job(conn)
    iid = issue(conn)
    lead = row("dddddddd", name="batch-lead", started=700)
    job = row("cccccccc")
    mine = row("bbbbbbbb", name="#1 1회 수리")
    tracker.add_session(conn, iid, "x", claude_sid="bbbbbbbb-1", bg_id="bbbbbbbb")

    def got(*live):
        x = lines(conn, live)[0]
        return x["state"], (x["sess"] or {}).get("bg")
    assert got(lead, job, mine) == ("run", "bbbbbbbb")
    assert got(lead, job) == ("run", "cccccccc")
    assert got(lead) == ("run", "dddddddd")
    assert got(dict(lead, status="idle")) == ("over", None)       # 따르는 잡의 쉬는 세션은 수리 세션이 아니다
    assert got(lead, dict(job, status="idle", status_at=ms(90))) == ("idle_over", "cccccccc")
    assert got(job, dict(mine, status="idle", status_at=ms(90))) == ("run", "cccccccc")     # 쉬는 세션이 일하는 세션을 안 가린다


def log(conn, iid, text, ago):
    tracker.add_log(conn, iid, text, at=(NOW - dt.timedelta(minutes=ago)).isoformat())


def lead_bg(conn, started):
    got, = lines(conn, [row("dddddddd", name="batch-lead", started=started)])
    return got["state"], (got["sess"] or {}).get("bg")


def test_followed_session_counts_only_if_up_when_the_red_was_raised(conn):
    jid = add_job(conn)
    iid = issue(conn, ago=100)
    ran(conn, jid, "세션 cccccccc 발사", 90)
    assert lead_bg(conn, 110) == ("run", "dddddddd")
    assert lead_bg(conn, 100) == ("run", "dddddddd")            # 같은 때면 친다
    assert lead_bg(conn, 99) == ("over", None)                  # 뒤에 뜬 정기 push 는 막힘을 풀지 않는다
    conn.execute("INSERT INTO merge_request(issue_id,branch,base,green,state,created,updated) VALUES(?,'b','main','g','merged','','')",
                 (iid,))
    conn.commit()
    assert lead_bg(conn, 30) == ("landed", None)


def merged(conn, iid, ago):
    at = (NOW - dt.timedelta(minutes=ago)).isoformat()
    conn.execute("INSERT INTO merge_request(issue_id,branch,base,green,state,created,updated) VALUES(?,'b','main','g','merged',?,?)",
                 (iid, at, at))
    conn.commit()


@pytest.mark.parametrize("head", ["[재발]", "[재발 — 초록 뒤]"])
def test_red_again_after_the_merge_is_not_landed(conn, head):
    """열린 채 재발하면 새 세션이 안 뜬다 — 앞 고침을 믿고 「고침 들어감」에 머물면 빨강이 숨는다."""
    jid = add_job(conn)
    iid = issue(conn, ago=900)
    ran(conn, jid, "세션 cccccccc 발사", 800)
    log(conn, iid, f"{head} 게이트 run 1", 700)
    merged(conn, iid, 600)
    assert lines(conn)[0]["state"] == "landed"                  # 머지 앞의 재발은 그 고침이 맡았다
    log(conn, iid, f"{head} 게이트 run 2", 500)
    assert lines(conn)[0]["state"] == "over"
    merged(conn, iid, 400)
    assert lines(conn)[0]["state"] == "landed"


def test_reopened_issue_starts_a_new_round(conn):
    """닫힌 뒤 재발은 새 회차다 — 지난 회차의 발사와 세션, 머지를 이번 것으로 치지 않는다."""
    jid = add_job(conn)
    iid = issue(conn, ago=900)
    ran(conn, jid, "세션 cccccccc 발사", 800)
    tracker.add_session(conn, iid, "x", bg_id="cccccccc")
    conn.execute("UPDATE issue_session SET created=?", ((NOW - dt.timedelta(minutes=800)).isoformat(),))
    merged(conn, iid, 700)
    log(conn, iid, "[재발 — 닫힌 뒤] 게이트 run 1", 100)
    assert lines(conn)[0]["state"] == "wait"
    ran(conn, jid, "세션 eeeeeeee 발사", 90)
    assert lines(conn)[0]["state"] == "over"
    log(conn, iid, "[재발] 게이트 run 2", 50)                   # 열린 채 또 나면 이번 회차의 발사를 그대로 센다
    assert lines(conn)[0]["state"] == "over"
    merged(conn, iid, 10)
    assert lines(conn)[0]["state"] == "landed"


@pytest.mark.parametrize("head, after", [("[재발]", "over"), ("[재발 — 닫힌 뒤]", "wait"), ("[재발 — 초록 뒤]", "over")])
def test_recurrence_log_raises_the_red_again(conn, head, after):
    jid = add_job(conn)
    iid = issue(conn, ago=900)
    ran(conn, jid, "세션 cccccccc 발사", 800)
    log(conn, iid, f"{head} 게이트 run 1", 500)
    assert lead_bg(conn, 30) == (after, None)
    log(conn, iid, f"{head} 게이트 run 2", 20)                  # 가장 늦은 줄이 기준이다
    assert lead_bg(conn, 30) == ("run", "dddddddd")
    assert lead_bg(conn, 10) == (after, None)


def test_blocked_relaunch_log_is_not_a_recurrence(conn):
    jid = add_job(conn)
    iid = issue(conn, ago=900)
    ran(conn, jid, "세션 cccccccc 발사", 800)
    log(conn, iid, "[재발사 차단] 산 세션이 있다", 20)
    assert lead_bg(conn, 30) == ("over", None)


def test_commit_link_is_not_a_repair_session(conn):
    iid = issue(conn, tags="repo:rk")
    tracker.add_session(conn, iid, "x", bg_id="bbbbbbbb")
    conn.execute("UPDATE issue_session SET origin='commit'")
    conn.commit()
    assert lines(conn, [row("bbbbbbbb", name="x")])[0]["state"] == "none"


def test_decision_and_merge_request_are_read(conn):
    iid = issue(conn)
    conn.execute("INSERT INTO merge_request(issue_id,branch,base,green,state,created,updated) VALUES(?,'b','main','g','waiting','','')",
                 (iid,))
    conn.commit()
    rid = conn.execute("SELECT MAX(id) FROM merge_request").fetchone()[0]
    assert lines(conn)[0]["word"] == f"머지 기다림 · 큐 {rid}"
    tracker.add_decision(conn, iid, title="물음", body="")
    assert lines(conn)[0]["state"] == "ask"


def test_queries_do_not_grow_with_issues(conn):
    add_job(conn)

    def count():
        seen = []
        conn.set_trace_callback(seen.append)
        lines(conn)
        conn.set_trace_callback(None)
        return len(seen)
    issue(conn)
    first = count()
    for _ in range(5):
        issue(conn)
    assert count() == first


def test_reading_writes_nothing(conn):
    add_job(conn)
    issue(conn)
    before = conn.total_changes
    lines(conn, [row()])
    autorepair.job_href(conn, "fix")
    assert conn.total_changes == before


# ── 조각 ──────────────────────────────────────────────────────────────

def line(**kw):
    return {"iid": 7, "title": "빨강", "job": "", "repo": "rk", "state": "run", "word": "수리 중 · 5분", "stuck": False, "why": "",
            "sess": None, "place": "", **kw}


def test_line_html():
    html = autorepair.line_html(line(title="<b>&", sess=sess(href='/ai/s/"x')))
    assert 'href="/issues/7" title="&lt;b&gt;&amp;">#7 &lt;b&gt;&amp;</a>' in html and 'href="/ai/s/&quot;x"' in html and "대화 열기" in html
    assert "막힘" not in html and " id=" not in html
    assert html.index("#7") < html.index("수리 중 · 5분") < html.index("대화 열기")


def test_stuck_line_has_icon_and_word():
    html = autorepair.line_html(line(state="none", word="막힘 · 수리 세션이 안 뜸", stuck=True))
    assert "report_problem" in html and "막힘" in html and "ar-stuck" in html and "대화 열기" not in html


def test_session_html():
    assert autorepair.session_html(None) == ""
    assert "세션 도는 중 · 1시간 5분" in autorepair.session_html(sess(mins=65))
    assert "<a" not in autorepair.session_html(sess())                       # 제공자가 없으면 표지만
    assert 'href="/ai/x"' in autorepair.session_html(sess("idle", href="/ai/x"))
    perm = autorepair.session_html(sess("perm"))
    assert "report_problem" in perm and "막힘 · 권한 요청" in perm


def test_links_carry_the_base_path(monkeypatch):
    monkeypatch.setattr(config, "base_path", lambda: "/wd")
    html = autorepair.line_html(line(sess=sess(href="/ai/x")))
    assert 'href="/wd/issues/7"' in html and 'href="/wd/ai/x"' in html
    assert autorepair.place_href(line()) == "/merge?repo=rk#main-rk"


def test_icons_exist_and_classes_are_styled():
    have = set((ROOT / "assets/msr-icons.txt").read_text().split())
    assert {autorepair._STUCK_ICON, "chat", *autorepair._ICONS.values()} <= have
    html = autorepair.line_html(line(sess=sess(href="/x"))) + autorepair.session_html(sess())
    used = {c for v in re.findall(r'class="([^"]*)"', html) for c in v.split() if c.startswith("ar-")}
    assert used and all(f".{c}" in autorepair.CSS for c in used)


def test_mainfix_opens_the_same_place():
    """5분 tick 은 `mainfix` 가 낸 알림을 주소로 찾는다 — 두 주소가 갈리면 같은 막힘을 두 번 알린다."""
    import config
    import mainfix
    ran = []
    mainfix._tell(lambda argv: ran.append(argv) or type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})(), "제목", "본문", 7)
    argv = ran[0]
    assert argv[argv.index("--url") + 1] == config.OPS_SVC_BASE + autorepair.main_href(mainfix.REPO_KEY)
