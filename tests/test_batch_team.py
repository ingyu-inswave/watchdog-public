"""`/batch` 「공용 · 팀 서버가 돌린다」 갈래(이슈 #20223 판 3, 계획 Task 6) — 화면 결정서 P1~P17.

그리기는 순수하게 잰다 — 사본 행(`teamjobs.store`)·역할·받은 때를 넣고 `batch._places_html`·`_tj_tier_html` 의 HTML 을 본다. 망은 부르지
않는다(`/batch` 그리기는 서버를 부르지 않는다). 지난 실행 그리기·간격 안내는 `web/batchteam.js` 를 node 로 돌려 잰다."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import batch
import config
import team_fixture
import teamjobs
import tracker
import ui

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOW = "2026-12-14T21:10:00"          # 월요일
FRAG = '<p>팀 서버가 돈다 — 리포트 <a href="https://x/r">야간</a></p>'


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ("claude", "tools/watchdog"))
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


def job(jid, key, **kw):
    base = {"id": jid, "repo": "rk", "key": key, "name": f"작업 {key}", "unit": f"bot-{key}.service", "timeout_s": 0, "note": "",
            "enabled": 1, "last_result": "ok", "last_at": "2026-12-14T06:00:00", "prev_result": None,
            "schedules": [{"id": jid * 10, "dow": "*", "at": "06:00", "every_min": 0, "enabled": 1}],
            "created_at": "2026-12-10T00:00:00", "updated_at": "2026-12-10T00:00:00",
            "running_since": None, "run_now_at": None, "overdue_slot": None}
    return base | kw


def seed(conn, *jobs):
    for j in jobs:
        teamjobs.store(conn, j)
    conn.commit()


def world(conn):
    seed(conn,
         job(1, "collect", last_result="fail", last_at="2026-12-14T05:53:00", prev_result="ok"),
         job(2, "repair", last_result="timeout", last_at="2026-12-14T06:20:00"),
         job(3, "run", last_result="missed", last_at="2026-12-14T00:00:00"),
         job(4, "update", schedules=[{"id": 40, "dow": "*", "at": "", "every_min": 10, "enabled": 1}], overdue_slot="2026-12-14 20:50"),
         job(5, "push", running_since="2026-12-14T21:03:00"),
         job(6, "report", run_now_at="2026-12-14T21:09:00"),
         job(7, "security", schedules=[{"id": 70, "dow": "*", "at": "23:00", "every_min": 0, "enabled": 1}]),
         job(8, "draft", enabled=0, last_result="fail"),
         job(9, "other", repo="nope-zz"))


def view(**kw):
    return {"rows": {}, "admin": True, "api": "ok", "down": False, "pulled": "2026-12-14T21:08:00"} | kw


def pairs():
    return [({"key": "claude", "label": "관제소", "github": "", "team": 0}, None),
            ({"key": "rk", "label": "판RK", "github": "", "team": 1}, None)]


def places(conn, tj, frags=None):
    frags = [{"place": "rk", "at": "server", "html": FRAG}] if frags is None else frags
    return batch._places_html("tok", [], {}, NOW, {}, pairs(), frags, tm=([], {"at": None}, []), tj=tj)


def panel(html, key):
    m = re.search(rf'<details class="bt-sec[^"]*" data-bt-sec id="bt-place-{key}".*?</details>(?=<details class="bt-sec|$)', html, re.S)
    return m.group(0) if m else ""


def server_tier(h):
    i = h.index('data-run="server"')
    return h[h.rindex("<section", 0, i):]


def tiles(h):
    return re.findall(r'<article class="card bt bt-tm[^"]*"[^>]*>.*?</article>', h, re.S)


def tile(h, jid):
    return next(t for t in tiles(h) if f'data-job="tj-{jid}"' in t)


def text(h):
    h = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def tier_of(conn, **kw):
    v = batch.team_jobs_view(conn) | kw
    return server_tier(panel(places(conn, v)[1], "rk"))


# ── 합류·판 고르기 ─────────────────────────────────────────────────────

def test_not_joined_console_keeps_the_old_branch(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ("claude", "tools/watchdog"))
    c = tracker.connect()
    assert batch.team_jobs_view(c) is None
    _tabs, panels, *_ = places(c, None)
    t = server_tier(panel(panels, "rk"))
    assert 'class="bt-team"' in t and "bt-tm" not in t and "bt-adm" not in t and "bt-tmh" not in t
    c.close()


def test_view_reads_rows_role_api_and_pull(conn):
    world(conn)
    tracker.setting_set(conn, teamjobs.ROLE_KEY, "member")
    tracker.setting_set(conn, teamjobs.API_KEY, "ok")
    tracker.setting_set(conn, "team.last_pull", "2026-12-14T21:08:00")
    v = batch.team_jobs_view(conn)
    assert sorted(v["rows"]) == ["nope-zz", "rk"] and v["admin"] is False and v["api"] == "ok"
    assert v["pulled"] == "2026-12-14T21:08:00" and v["down"] is False      # 사본 DB(copy)는 「닿지 않음」이 아니다


def test_rows_go_to_the_place_of_their_repo_key_only(conn):
    world(conn)
    _tabs, panels, *_ = places(conn, batch.team_jobs_view(conn) | {"admin": True})
    rk, me = panel(panels, "rk"), panel(panels, "claude")
    assert len(tiles(rk)) == 8 and "tj-9" not in panels                 # 등록 안 된 저장소 키의 행은 서지 않는다
    assert me == ""                                                     # 관제소 판은 잡이 없어 서지 않는다
    t = server_tier(rk)
    assert text(t[:t.index("</h3>")]).startswith("공용 · 팀 서버가 돌린다")


def test_rows_alone_raise_the_place_without_a_fragment(conn):
    seed(conn, job(1, "collect"))
    _tabs, panels, *_ = places(conn, batch.team_jobs_view(conn), frags=[])
    assert "bt-tm" in panel(panels, "rk") and "bt-team" not in panels


def test_head_counts_tab_mark_and_where_count_team_rows(conn):
    world(conn)
    tabs, panels, _rest, where, _st = places(conn, batch.team_jobs_view(conn))
    rk = panel(panels, "rk")
    assert 'data-bad="4"' in rk                                         # 실패 2(fail·timeout) + 놓침 2(missed·overdue)
    head = text(re.search(r"<summary class=\"bt-sh\">(.*?)</summary>", rk, re.S).group(1))
    assert head == "판RK 실패 2 · 놓침 2 · 켜짐 7 · 꺼짐 1"
    assert ("rk", "판RK", 4) in where and 'data-tab="rk">판RK<i class="mk dg"' in tabs
    th = text(re.search(r'<h3 class="bt-th">(.*?)</h3>', server_tier(rk), re.S).group(1))
    assert th.endswith("실패 2 · 놓침 2 · 켜짐 7 · 꺼짐 1")


# ── 상태 여섯(P3)·꼬리(P1·P2·P12·P13) ──────────────────────────────────

def test_each_state_has_its_class_icon_and_tail(conn):
    world(conn)
    t = tier_of(conn, admin=True)
    want = {1: ("st-fail", "report_problem", "지금도 실패 · 마지막 실패 12-14 05:53"),
            2: ("st-fail", "report_problem", "지금도 실패 · 시한 넘김 · 마지막 실패 12-14 06:20"),
            3: ("st-miss", "report_problem", "예정 실행 놓침 · 실행기가 서버에 닿지 못했다 · 12-14 00:00 몫 기록 없음 · 다음 12-15 06:00"),
            4: ("st-miss", "report_problem", "예정 실행 놓침 · 작업 실행기가 차례에 연락하지 않았다 · 12-14 20:50 몫 기록 없음 · "
                                               "지난 성공 12-14 06:00 · 다음 12-14 21:20"),
            5: ("st-run", "progress_activity", "도는 중 · 21:03 시작 · 작업 실행기"),
            6: ("st-wait", "schedule_send", "지금 실행 대기 · 21:09 에 걸었다 · 1분 안에 작업 실행기가 띄운다"),
            7: ("st-on", "schedule", "지난 성공 12-14 06:00 · 다음 12-14 23:00"),
            8: ("st-off", "pause_circle", "꺼짐 · 지난 실패 12-14 06:00")}
    for jid, (cls, ic, tail) in want.items():
        tl = tile(t, jid)
        assert f"bt-tm {cls}" in tl, jid
        head = tl[tl.index('<span class="bt-ic">'):tl.index('<span class="bt-txt">')]
        assert f">{ic}<" in head, jid
        raw = re.search(r'<span class="bt-tail">(.*?)</span></span></summary>', tl, re.S).group(1)
        hide = "w-on" if cls == "st-off" else "w-off"                  # 꺼짐·켜짐 두 벌 가운데 보이는 쪽만
        assert text(re.sub(rf'<span class="{hide}">[^<]*</span>', "", raw)) == tail, jid
    assert " off" in tile(t, 8).split(">")[0]


def test_order_busy_then_trouble_newest_first_then_on_fold_then_off(conn):
    world(conn)
    t = tier_of(conn)
    ids = [int(x) for x in re.findall(r'<article [^>]*data-job="tj-(\d+)"', t)]
    assert ids == [5, 6, 4, 2, 1, 3, 7, 8]                              # 놓침(20:50)·시한(06:20)·실패(05:53)·놓침(00:00)
    fold = t[t.index("data-bt-ons"):]
    assert "켜짐 1개" in fold and fold.index("tj-7") < fold.index("tj-8")


def test_overdue_warns_once_above_the_tiles(conn):
    world(conn)
    t = tier_of(conn)
    assert t.count("차례에 연락하지 않았다</b>") == 1 and "작업 update" in t
    assert t.index("bt-tmw") < t.index("<article")


def test_lead_line_says_who_runs_and_when_pulled(conn):
    world(conn)
    tracker.setting_set(conn, "team.last_pull", "2026-12-14T21:08:00")
    t = tier_of(conn)
    assert "작업 실행기가 돌린다 · 팀 서버에서 12-14 21:08 에 받음" in text(t)


# ── 관리자·팀원(P8) ────────────────────────────────────────────────────

def test_admin_gets_switch_run_and_schedule_edit(conn):
    world(conn)
    t = tier_of(conn, admin=True)
    assert "bt-adm" not in t and "bt-ro" not in t
    c = tile(t, 7)
    assert 'action="/batch/team/7/toggle" method="post" data-tj-sw>' in c and 'name="on" value="0"' in c
    assert 'role="switch" aria-checked="true" class="bt-sw" data-bt-sw>' in c
    assert 'action="/batch/team/7/run"' in c and 'action="/batch/team/7/schedule"' in c
    assert 'name="token" value="tok"' in c
    assert 'name="on" value="1"' in tile(t, 8)                          # 꺼진 작업은 켤 값을 싣는다
    busy = tile(t, 5)                                                   # 도는 중은 지금 실행이 비활성이고 까닭을 단다
    assert 'action="/batch/team/5/run"' not in busy and "도는 중이다 — 끝난 뒤 돌릴 수 있다" in busy


def test_member_sees_admin_only_note_and_no_handles(conn):
    world(conn)
    t = tier_of(conn, admin=False)
    head = t[:t.index("</h3>")]
    assert '<span class="bt-adm"><span class="msr" aria-hidden="true">person</span>관리자만 켜고 끈다</span>' in head
    assert 'action="/batch/team/' not in t and "data-bt-sw" not in t and "bt-edit" not in t
    assert t.count('class="bt-ro"') == 8 and batch.TJ_ADMIN_ONLY in t


def test_down_disables_handles_with_reason_and_warns(conn):
    world(conn)
    t = tier_of(conn, admin=True, down=True, pulled="2026-12-14T20:41:00")
    c = tile(t, 7)
    assert 'data-bt-sw disabled aria-describedby="tj-why-7"' in c and 'id="tj-why-7"' in c and ">cloud_off<" in c
    assert 'action="/batch/team/7/run"' not in c and "bt-edit" not in c
    assert "팀 서버에 닿지 않는다</b> — 12-14 20:41 에 받은 값이다" in t and "bt-tmh" not in t


# ── 작업 없음·옛 서버·못 읽음(P11) ─────────────────────────────────────

def test_old_server_line_admin_link_member_text(conn):
    t = tier_of(conn, api="old", admin=True)
    assert ">update<" in t and "팀 주기 작업을 모르는 판이다" in t and 'href="/docs/console/deploy.md"' in t
    m = tier_of(conn, api="old", admin=False)
    assert "관리자 몫이다" in m and "/docs/" not in m and "bt-adm" in m


def test_empty_waits_for_the_runner(conn):
    t = tier_of(conn, api="ok")
    assert ">hourglass_top<" in t and "작업 실행기를 기다린다" in t and "<article" not in t and "bt-n" not in t[:t.index("</h3>")]


def test_unknown_api_without_rows_keeps_the_old_branch(conn):
    t = tier_of(conn, api="")
    assert "hourglass_top" not in t and "update" not in t and "bt-adm" not in t and 'class="bt-team"' in t


def test_fragment_line_sits_at_the_branch_end(conn):
    world(conn)
    t = tier_of(conn)
    box = t.index('class="bt-team"')
    assert box > t.rindex("</article>") and t.rindex("</section>") > box
    assert t.count('class="bt-team"') == 1 and ">group<" in t


def test_only_one_tile_on_the_page_is_tab_stop(conn):
    world(conn)
    _tabs, panels, *_ = places(conn, batch.team_jobs_view(conn))
    assert panels.count('tabindex="0"') == 1


def test_history_slot_points_to_runs_and_shows_the_kept_last_result(conn):
    world(conn)
    c = tile(tier_of(conn), 1)
    assert 'data-tj-hist="1" data-tj-runs="/batch/team/1/runs"' in c
    assert '<li class="bad"><span class="msr" aria-hidden="true">report_problem</span><time>12-14 05:53</time><b>실패</b></li>' in c


def test_values_show_schedule_next_unit_limit_and_pull(conn):
    seed(conn, job(1, "repair", timeout_s=10800, schedules=[{"id": 1, "dow": "*", "at": "02:00", "every_min": 0, "enabled": 1},
                                                            {"id": 2, "dow": "*", "at": "06:00", "every_min": 0, "enabled": 1}]),
         job(2, "update", schedules=[{"id": 3, "dow": "*", "at": "", "every_min": 10, "enabled": 1}]))
    t = tier_of(conn, pulled="2026-12-14T21:08:00")
    a = text(tile(t, 1))
    assert "스케줄 매일 02:00 · 06:00" in a and "다음 12-15 02:00" in a
    assert "유닛 bot-repair.service 작업 실행기가 띄운다 · 시한 3시간 0분" in a and "받은 때 12-14 21:08" in a
    assert "스케줄 10분마다" in text(tile(t, 2))


# ── 스케줄 편집(P4) ────────────────────────────────────────────────────

def test_edit_form_picks_kind_and_reuses_batch_rows(conn):
    seed(conn, job(1, "collect", schedules=[{"id": 11, "dow": "0,1,2,3,4", "at": "01:30", "every_min": 0, "enabled": 1}]),
         job(2, "update", schedules=[{"id": 21, "dow": "*", "at": "", "every_min": 10, "enabled": 1}]))
    t = tier_of(conn, admin=True)
    a, b = tile(t, 1), tile(t, 2)
    assert 'value="time" data-kind-pick checked' in a and '<div data-kind="every" hidden>' in a
    assert 'name="sid" value="11"' in a and '<option value="weekday" selected>' in a and 'name="at_11" value="01:30"' in a
    assert 'value="every" data-kind-pick checked' in b and '<div data-kind="time" hidden>' in b
    assert '<option value="10" selected>10분</option>' in b and ":00 · :10 · :20 · :30 · :40 · :50 에 돈다" in b


def test_marks_text():
    assert batch._tj_marks(10) == ":00 · :10 · :20 · :30 · :40 · :50 에 돈다"
    assert batch._tj_marks(5) == ":00 · :05 · :10 … :55(한 시간 12번) 에 돈다"
    assert batch._tj_marks(60) == "매시 :00 에 돈다" and batch._tj_marks(90) == "0시부터 90분마다 돈다"


def test_scheds_from_form_every_and_time():
    assert batch.team_scheds_from_form({"kind": ["every"], "every": ["10"]}) == ([{"dow": "*", "every_min": 10}], "")
    assert batch.team_scheds_from_form({"kind": ["every"], "every": ["0"]})[0] is None
    form = {"kind": ["time"], "sid": ["11", "12"], "preset_11": ["weekday"], "at_11": ["01:30"],
            "preset_12": ["daily"], "at_12": ["05:50"], "del_12": ["1"],
            "new_preset": ["custom"], "new_at": ["06:00"], "new_dow": ["3", "1"]}
    assert batch.team_scheds_from_form(form) == ([{"dow": "0,1,2,3,4", "at": "01:30"}, {"dow": "1,3", "at": "06:00"}], "")
    assert batch.team_scheds_from_form({"kind": ["time"], "sid": ["11"], "del_11": ["1"]})[0] is None
    assert batch.team_scheds_from_form({"sid": ["11"], "preset_11": ["daily"], "at_11": ["25:00"]})[1].startswith("시각이")


def test_scheds_from_form_keeps_weekdays_and_the_other_kind():
    """「분마다」 저장이 요일을 `*` 로 바꾸지 않고, 시각과 간격을 함께 가진 작업은 어느 쪽을 저장해도 다른 쪽이 남는다(m1)."""
    keep = json.dumps([{"dow": "0,1,2,3,4", "every_min": 10, "enabled": 1}])
    assert batch.team_scheds_from_form({"kind": ["every"], "every": ["20"], "every_keep": [keep]}) == \
        ([{"dow": "0,1,2,3,4", "every_min": 20, "enabled": 1}], "")
    mixed = {"sid": ["11"], "preset_11": ["daily"], "at_11": ["06:00"], "every": ["10"], "every_keep": [keep]}
    both = [{"dow": "*", "at": "06:00"}, {"dow": "0,1,2,3,4", "every_min": 10, "enabled": 1}]
    assert batch.team_scheds_from_form(mixed | {"kind": ["time"]}) == (both, "")
    assert batch.team_scheds_from_form(mixed | {"kind": ["every"], "every": ["30"]}) == \
        ([{"dow": "*", "at": "06:00"}, {"dow": "0,1,2,3,4", "every_min": 30, "enabled": 1}], "")
    # 시각만 있던 작업을 「분마다」로 고르면 하나를 고른 것이다 — 시각은 갈린다(간격만 있던 작업의 반대도 같다)
    only_time = {"kind": ["every"], "every": ["10"], "sid": ["11"], "preset_11": ["daily"], "at_11": ["06:00"]}
    assert batch.team_scheds_from_form(only_time) == ([{"dow": "*", "every_min": 10}], "")
    assert batch.team_scheds_from_form({"kind": ["time"], "every": ["10"], "every_keep": [keep], "new_at": ["07:00"],
                                        "new_preset": ["daily"]}) == ([{"dow": "*", "at": "07:00"}], "")
    assert batch.team_scheds_from_form({"kind": ["every"], "every": ["10"], "every_keep": ["{엉터리"]}) == \
        ([{"dow": "*", "every_min": 10}], "")


def test_edit_form_carries_the_interval_schedules(conn):
    seed(conn, job(2, "update", schedules=[{"id": 21, "dow": "0,1,2,3,4", "at": "", "every_min": 10, "enabled": 1}]))
    b = tile(tier_of(conn, admin=True), 2)
    assert 'name="every_keep" value="[{&quot;dow&quot;:&quot;0,1,2,3,4&quot;,&quot;every_min&quot;:10,&quot;enabled&quot;:1}]"' in b


def test_handle_schedule_reads_the_screen_form(conn, monkeypatch):
    seed(conn, job(1, "collect"))
    got = []
    monkeypatch.setattr(teamjobs, "set_schedule", lambda c, jid, s: got.append((jid, s)) or {"ok": True, "msg": "", "job": None})
    code, body, loc, mark = teamjobs.handle(1, "schedule", {"token": ["t"], "kind": ["every"], "every": ["15"]})
    assert (code, loc, mark) == (200, "/batch#place-rk", "1:schedule:ok") and got == [(1, [{"dow": "*", "every_min": 15}])]
    code, body, loc, _m = teamjobs.handle(1, "schedule", {"token": ["t"], "kind": ["time"]})
    assert loc == "" and "하나도 안 남는다" in body and len(got) == 1


# ── 다음 차례(서버 규칙) ────────────────────────────────────────────────

@pytest.mark.parametrize("scheds,want", [
    ([{"dow": "*", "at": "23:00"}], "2026-12-14 23:00"),
    ([{"dow": "*", "at": "21:10"}], "2026-12-15 21:10"),                  # 지금 그 분은 지났다
    ([{"dow": "0,1,2,3,4", "at": "08:50"}], "2026-12-15 08:50"),
    ([{"dow": "5,6", "at": "08:00"}], "2026-12-19 08:00"),
    ([{"dow": "*", "every_min": 10}], "2026-12-14 21:20"),
    ([{"dow": "*", "every_min": 700}], "2026-12-14 23:20"),               # 0시부터 700분마다 — 0:00·11:40·23:20
    ([{"dow": "*", "every_min": 600}], "2026-12-15 00:00"),               # 그날 끝을 넘으면 다음 날 0시
    ([{"dow": "*", "at": "22:00", "enabled": 0}, {"dow": "*", "at": "23:30"}], "2026-12-14 23:30"),
    ([], None),
    ([{"dow": "*", "at": "bad"}], None),
])
def test_next_slot(scheds, want):
    got = batch._tj_next(scheds, NOW)
    assert (got.strftime("%Y-%m-%d %H:%M") if got else None) == want


# ── 경계 ───────────────────────────────────────────────────────────────

def test_no_repo_or_site_names_in_the_team_branch():
    src = (ROOT / "batch.py").read_text(encoding="utf-8")
    body = src[src.index("# ── 팀 서버 갈래"):src.index("# ── 타이머 행")]
    for word in ("edge", "esq", "143", "nightly", "jobs.toml"):
        assert word not in body.lower(), word
    js = (ROOT / "web" / "batchteam.js").read_text(encoding="utf-8")
    assert "'/batch" not in js and "\"/batch" not in js and "edge" not in js.lower()   # 주소 글자 없이 화면이 그린 칸에서 읽는다


def test_page_loads_the_team_script_after_batch_js():
    assert ui.BATCHTEAM_JS and "wdTeamRuns" in ui.BATCHTEAM_JS
    src = (ROOT / "batch.py").read_text(encoding="utf-8")
    assert "<script>{ui.BATCH_JS}</script><script>{ui.BATCHTEAM_JS}</script>" in src
    assert "wdTeamRuns.load(body)" in ui.BATCH_JS                         # 폰 시트가 열려도 지난 실행을 받는다


# ── web/batchteam.js(node) ─────────────────────────────────────────────

NODE = shutil.which("node")


def _node(expr):
    code = ("global.window={};" + (ROOT / "web" / "batchteam.js").read_text(encoding="utf-8")
            + f";process.stdout.write(JSON.stringify({expr}));")
    p = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.skipif(NODE is None, reason="node 가 없다")
def test_js_marks_match_python():
    got = _node("[1,5,10,15,20,30,60,90].map(window.wdTeamRuns.marks)")
    assert got == [batch._tj_marks(n) for n in (1, 5, 10, 15, 20, 30, 60, 90)]


@pytest.mark.skipif(NODE is None, reason="node 가 없다")
def test_js_runs_list_lines_tail_and_more():
    runs = [{"result": "running", "kind": "sched", "started_at": "2026-12-14T21:00:00"},
            {"result": "ok", "kind": "now", "started_at": "2026-12-14T20:00:00", "ended_at": "2026-12-14T20:41:00", "exit_code": 0},
            {"result": "fail", "kind": "sched", "started_at": "2026-12-14T05:50:00", "ended_at": "2026-12-14T05:53:00",
             "exit_code": 1, "tail": "가\n<나>\n"},
            {"result": "fail", "kind": "sched", "started_at": "2026-12-13T05:50:00", "ended_at": "2026-12-13T05:53:00",
             "exit_code": 1, "tail": "다"},
            {"result": "missed", "kind": "sched", "slot": "2026-12-13 00:00", "started_at": "2026-12-13T00:16:00"}]
    h = _node(f"window.wdTeamRuns.list({json.dumps(runs)},5)")
    lis = re.findall(r"<li .*?</li>", h, re.S)
    assert len(lis) == 5
    assert "<b>도는 중</b>" in lis[0]
    assert "<b>성공</b><span class=\"bt-d\">20:41 끝 · 41분 · 종료 코드 0 · 지금 실행</span>" in lis[1]
    assert '<details class="bt-out" open><summary>' in lis[2] and "출력 꼬리 2줄" in lis[2] and "&lt;나&gt;" in lis[2]
    assert '<details class="bt-out"><summary>' in lis[3]                  # 가장 최근 실패만 펴 둔다
    assert "<time>12-13 00:00</time><b>놓침</b>" in lis[4]
    assert 'data-hist-more="25"' in h and "이력 20줄 더" in h
    assert "data-hist-more" not in _node(f"window.wdTeamRuns.list({json.dumps(runs[:2])},5)")
    assert "아직 실행 기록이 없다" in _node("window.wdTeamRuns.list([],5)")
    e = _node("window.wdTeamRuns.err('팀 서버에 닿지 못했다')")
    assert "data-hist-retry" in e and "팀 서버에 닿지 못했다" in e
