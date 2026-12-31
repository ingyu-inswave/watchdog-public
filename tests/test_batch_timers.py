"""배치 화면의 systemd 타이머 행·확인·POST·tick 실패 알림(이슈 #20223 판 2 Task 4, 화면 결정서 T1~T19·구현자 몫 6).

렌더는 가짜 캐시 파일(tmp_path)로 잰다 — 화면 경로는 systemctl 을 부르지 않는다. POST 는 가짜 `timers.act` 로 잰다(실제
타이머를 켜고 끄지 않는다). 자리·갈래 세계는 판 1 시험(`test_batch_places`)의 가짜 저장소 둘을 그대로 쓴다 — edge 는 팀 저장소,
자기 저장소는 claude 다.
"""
import json
import re
import time

import pytest

import batch
import console
import plugin_registry
import timers
from helpers import LiveConsole
from test_batch_places import NOW, _page, _panel_tag, _panels, _root, _text, _tiers, cat, world  # noqa: F401 — 픽스처

PLUGIN_TIMERS = [("edgep", "esq-x", "엣지 일", "user", "edge"),
                 ("edgep", "esq-sys", "엣지 점검", "system", "edge"),
                 ("outp", "cal-x", "달력 맞추기", "user", None),
                 ("outp", "gone-x", "없는 유닛", "user", None)]


def _ep(s):
    return int(time.mktime(time.strptime(s, "%Y-%m-%d %H:%M")))


def _cell(name, kind, state, *, last="ok", owner=None, plugin=None, **kw):
    c = {"name": name, "kind": kind, "owner": owner, "plugin": plugin, "state": state, "last": last, "why": "",
         "schedule": kw.pop("schedule", "매일 04:00"), "desc": "", "next": _ep("2026-12-04 04:00"),
         "last_at": _ep("2026-12-03 04:00"), "result": "success", "status": "0", "svc": "inactive",
         "exit_at": _ep("2026-12-03 04:01"), "start_at": _ep("2026-12-03 04:00"), "persistent": False,
         "boot": "enabled", "mono": False}
    c.update(kw)
    return c


def _cells():
    mono = {"schedule": "5분마다", "mono": True}
    return {
        "watchdog": _cell("관제소 점검", "engine", "on", **mono),
        "merge-worker": _cell("머지 워커 안전망", "engine", "on", **mono),
        "batch": _cell("배치 확인", "engine", "on", **mono),
        "talk-index": _cell("대화 색인", "engine", "on", **mono),
        "issue-remind": _cell("이슈 알림", "user", "on", persistent=True, schedule="매일 08:30"),
        "backup-state": _cell("관제소 상태 백업", "user", "off", boot="enabled"),   # 멈췄지만 부팅 뒤 켜진다
        "esq-x": _cell("엣지 일", "user", "fail", last="fail", owner="edge", plugin="edgep", result="exit-code",
                       status="1", svc="failed", exit_at=_ep("2026-12-03 03:13")),
        "esq-sys": _cell("엣지 점검", "system", "on", owner="edge", plugin="edgep"),
        "cal-x": _cell("달력 맞추기", "user", "running", plugin="outp", svc="active", start_at=_ep("2026-12-03 21:20")),
        "gone-x": _cell("없는 유닛", "user", "missing", plugin="outp"),
    }


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """가짜 캐시 자리 — `timers` 의 기본 경로를 tmp 로 돌리고 플러그인 타이머 넷을 등록한다. 쓰기 함수를 돌려준다."""
    path = tmp_path / "timers-cache.json"
    monkeypatch.setattr(timers, "_cache_path", lambda p=None: p or str(path))
    monkeypatch.setattr(plugin_registry, "TIMERS", list(PLUGIN_TIMERS))
    monkeypatch.setattr(plugin_registry, "TIMER_NOTES", {"esq-x": "엣지 일을 끄면 아침 확인이 멈춘다."})

    def write(units=None, **extra):
        path.write_text(json.dumps(dict({"at": _ep("2026-12-03 21:20"), "units": _cells() if units is None else units},
                                        **extra)), encoding="utf-8")
    return write


def _tile(html, unit):
    m = re.search(r'<article class="card bt bt-t[^"]*"[^>]*data-unit="%s">.*?</article>' % re.escape(unit), html, re.S)
    return m and m.group(0)


# ── 자리·갈래(T1·T2·T3) ──────────────────────────────────────────────────

def test_timers_sit_in_the_place_of_their_repo_inside_the_existing_tier(world, cache):
    cache()
    ps = _panels(_page())
    assert list(ps)[:3] == ["claude", "edge", "personal"]
    for unit in ("watchdog", "issue-remind", "backup-state"):        # 핵심 → 관제소 판
        assert _tile(ps["claude"], unit), unit
    assert _tile(ps["edge"], "esq-x") and _tile(ps["edge"], "esq-sys")    # owner 를 밝힌 플러그인 → 그 저장소 판
    assert _tile(ps["personal"], "cal-x")                              # 밝히지 않은 플러그인 → 저장소 밖
    # 새 갈래를 세우지 않는다 — edge 는 이미 선 「공용 · 이 관제소가 돌린다」 갈래에 든다(T2)
    tiers = _tiers(ps["edge"])
    assert [(t[0], t[1]) for t in tiers] == [("team", "here")]
    assert _tile(tiers[0][3], "esq-x") and _tile(tiers[0][3], "esq-sys")


def test_failed_timer_goes_up_to_the_trouble_grid_and_the_rest_sit_in_the_bundle(world, cache):
    cache()
    edge = _tiers(_panels(_page())["edge"])[0][3]
    first_grid = re.search(r'<div class="tilegrid">(.*?)</div><details', edge, re.S).group(1)
    assert _tile(first_grid, "esq-x")                                  # 탈 격자 — 배치 잡 실패와 섞인다
    bundle = edge[edge.index('<details class="bt-ons bt-tmr" data-bt-ons open>'):]
    assert not _tile(bundle, "esq-x") and _tile(bundle, "esq-sys")
    assert "systemd 타이머 1" in _text(bundle) and "일정은 유닛 파일이 든다" in _text(bundle)
    assert "보기만 1" in _text(bundle)                                  # 시스템 타이머는 「보기만」 접이(T5)


def test_bundle_order_running_then_on_then_off_and_view_only_fold(world, cache):
    cache()
    claude = _panels(_page())["claude"]
    bundle = claude[claude.index("bt-tmr"):]
    assert bundle.index('data-unit="issue-remind"') < bundle.index('data-unit="backup-state"') < bundle.index("보기만 4")
    fold = bundle[bundle.index('<details class="bt-more">'):]
    for unit in ("watchdog", "merge-worker", "batch", "talk-index"):
        assert _tile(fold, unit)
    assert "관제소 점검 · 머지 워커 안전망 · 배치 확인 외" in _text(fold)


def test_missing_units_are_not_drawn(world, cache):
    cache()
    html = _page()
    assert "gone-x" not in html and "없는 유닛" not in html


def test_off_plugin_timer_is_not_drawn_even_if_cached(world, cache, monkeypatch):
    cache()
    monkeypatch.setattr(plugin_registry, "TIMERS", [t for t in PLUGIN_TIMERS if t[1] != "cal-x"])
    assert "cal-x" not in _page()


# ── 타일(T9~T13) ─────────────────────────────────────────────────────────

def test_tile_tails_and_handles(world, cache):
    cache()
    html = _page()
    fail = _tile(html, "esq-x")
    assert ">report_problem<" in fail and "지금도 실패 · 종료 코드 1 · 마지막 실패 12-03 03:13" in _text(fail)
    assert "ActiveState=failed · Result=exit-code · ExecMainStatus=1" in fail
    assert "journalctl --user -u esq-x.service -n 50" in fail
    on = _tile(html, "issue-remind")
    assert "지난 성공 12-03 04:01 · 다음 12-04 04:00" in _text(on)
    assert "놓친 몫은 켜질 때 한 번 돈다(Persistent)" in on
    assert 'action="/batch/timer/issue-remind/toggle"' in on and 'name="on" value="0"' in on and "타이머 끄기" in on
    assert 'action="/batch/timer/issue-remind/run"' in on
    assert 'data-title="이슈 알림 issue-remind"' in on                 # 거르기 칸은 유닛 이름으로도 찾는다(T16)
    off = _tile(html, "backup-state")
    assert " off" in off.split(">")[0] and "꺼짐 · 지난 성공" in _text(off) and 'name="on" value="1"' in off
    assert "타이머 켜기" in off and "부팅 뒤 켜진다" in _text(off)
    assert "부팅 뒤" not in _text(on)                                  # 켜짐과 부팅 값이 같으면 줄이 없다
    run = _tile(html, "cal-x")
    assert "도는 중 · 12-03 21:20 시작" in _text(run) and "disabled" in run and "끝난 뒤 돌릴 수 있다" in run
    eng = _tile(html, "watchdog")
    assert "5분마다 · 보기만" in _text(eng)                           # 단조 타이머는 다음 시각 대신 주기(T10)
    assert "/batch/timer/watchdog/" not in eng and "관제소 엔진이라" in eng
    sysx = _tile(html, "esq-sys")
    assert "/batch/timer/" not in sysx and "시스템 타이머라" in sysx and "journalctl -u esq-sys.service" in sysx


def test_running_tile_keeps_previous_failure_time(world, cache):
    cells = _cells()
    cells["cal-x"]["prev_fail_at"] = _ep("2026-12-02 03:13")
    cache(cells)
    assert "지난번 실패 12-02 03:13" in _text(_tile(_page(), "cal-x"))


# ── 수(T16) ──────────────────────────────────────────────────────────────

def _health(html):
    return _text(re.search(r'<p class="bt-health[^"]*">.*?</p>', html, re.S).group(0))


def test_timer_counts_join_heads_tabs_health_and_subtitle(world, cache, monkeypatch):
    monkeypatch.setattr(plugin_registry, "TIMERS", [])
    base = _page()
    base_ps = _panels(base)
    monkeypatch.setattr(plugin_registry, "TIMERS", list(PLUGIN_TIMERS))
    cache()
    html = _page()
    ps = _panels(html)
    bad = lambda p: int(re.search(r'data-bad="(\d+)"', _panel_tag(p)).group(1))   # noqa: E731
    assert bad(ps["edge"]) == bad(base_ps["edge"]) + 1
    assert bad(ps["claude"]) == bad(base_ps["claude"])
    sub = re.search(r'켜짐 (\d+) · 지금도 실패 (\d+) · 놓침', _text(html))
    sub0 = re.search(r'켜짐 (\d+) · 지금도 실패 (\d+) · 놓침', _text(base))
    # 켜짐: 엔진 넷 + issue-remind + esq-x(실패도 켜진 타이머) + esq-sys + cal-x(도는 중) = 8
    assert int(sub.group(1)) == int(sub0.group(1)) + 8 and int(sub.group(2)) == int(sub0.group(2)) + 1
    m, m0 = re.search(r"지금도 실패 (\d+)", _health(html)), re.search(r"지금도 실패 (\d+)", _health(base))
    assert int(m.group(1)) == int(m0.group(1)) + 1
    e1, e0 = re.search(r"EdgeSquare (\d+)", _health(html)), re.search(r"EdgeSquare (\d+)", _health(base))
    assert int(e1.group(1)) == int(e0.group(1)) + 1                    # 탈 난 자리 링크의 수에도 든다
    # 판 머리: 관제소는 꺼짐에 backup-state 가 더해진다
    head = lambda p: _text(re.search(r'<span class="bt-n">(.*?)</span></summary>', p, re.S).group(1))   # noqa: E731
    off = lambda p: int(re.search(r"꺼짐 (\d+)", head(p)).group(1))    # noqa: E731
    assert off(ps["claude"]) == off(base_ps["claude"]) + 1
    tab = re.search(r'<a class="tab"[^>]*data-tab="edge">.*?</a>', html, re.S).group(0)
    assert f'<span class="tc">{bad(ps["edge"])}</span>' in tab


def test_timer_only_place_raises_a_panel(conn, cat, cache, monkeypatch):
    """배치 잡이 하나도 없는 등록 저장소라도 읽은 타이머가 있으면 판을 세운다(못 읽은 타이머만으로는 안 세운다)."""
    from test_batch_places import _repo
    monkeypatch.delitem(batch.CATALOG, "t-edge")                      # edge 를 밝힌 배치 잡이 없게
    _repo(conn, "edge", team=True)
    cache()
    ps = _panels(_page())
    assert "edge" in ps and _tile(ps["edge"], "esq-x")
    cache({u: c for u, c in _cells().items() if not u.startswith("esq-")})
    assert "edge" not in _panels(_page())


# ── 빈 상태(T17) ─────────────────────────────────────────────────────────

def test_no_cache_says_unread_under_the_tier_head(world, cache, monkeypatch):
    monkeypatch.setattr(plugin_registry, "TIMERS", [])
    claude = _panels(_page())["claude"]
    assert "systemd 타이머 6 — 아직 상태를 못 읽었다" in _text(claude) and ">hourglass_top<" in claude
    assert 'class="bt-ons bt-tmr"' not in claude
    tier = _tiers(claude)[0][3]
    assert tier.index("bt-mq") < tier.index("bt-tmw idle")             # 머지 큐 줄이 갈래 머리 바로 아래 그대로


def test_read_failure_keeps_values_and_warns_in_the_bundle_head(world, cache):
    cache(fail="Failed to connect to bus: No medium found", fail_at=_ep("2026-12-03 21:30"))
    claude = _panels(_page())["claude"]
    bundle = claude[claude.index("bt-tmr"):]
    assert "12-03 21:20 에 읽은 값이다 — 그 뒤 읽기 실패" in _text(bundle) and "No medium found" in bundle
    assert _tile(bundle, "issue-remind")                               # 값은 그대로 선다


def test_no_timers_no_bundle(world, cache, monkeypatch):
    cache({})
    monkeypatch.setattr(timers, "allowlist", lambda: {})
    html = _page()
    assert 'class="bt-ons bt-tmr"' not in html and 'class="bt-tmw' not in html


# ── 배너(T15) ────────────────────────────────────────────────────────────

def test_banner_after_action(world, cache):
    cache()
    html = _page(timer=("backup-state", "off", 0))
    after = html[html.index('<p class="bt-health'):]
    note = re.search(r'<div class="bt-note[^"]*" role="status">.*?</div>', after, re.S).group(0)
    assert "껐다" in note and "backup-state.timer 를 껐다" in note and ">pause_circle<" in note
    assert ">progress_activity<" in _page(timer=("issue-remind", "run", 0)).split('<div class="fbox-bar">')[0]
    bad = _page(timer=("issue-remind", "on", 5))
    assert "못 켰다" in bad and "rc=5" in bad
    assert batch.parse_timer_mark("issue-remind:off:0") == ("issue-remind", "off", 0)
    assert batch.parse_timer_mark("<b>:off:0") is None and batch.parse_timer_mark("x:kill:0") is None


# ── POST(T14·T19) ────────────────────────────────────────────────────────

@pytest.fixture
def fake_act(monkeypatch):
    calls = []

    def act(unit, verb, **kw):
        calls.append((unit, verb))
        return (True, "껐다", 0)
    monkeypatch.setattr(timers, "act", act)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    return calls


def test_toggle_asks_once_then_acts_and_logs(world, cache, fake_act, tmp_path, monkeypatch):
    cache()
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        code, loc, body = c.post("/batch/timer/issue-remind/toggle", {"on": ["0"]}, token="tok")
        assert code == 200 and not loc and fake_act == []                 # 확인 화면이 먼저다
        assert "정말 끌까" in body and "배포하거나 부팅해도 꺼진 채다" in body and "다시 챙길 날" in body
        assert 'name="confirm" value="1"' in body and 'name="on" value="0"' in body
        assert 'action="/batch/timer/issue-remind/toggle"' in body
        code, loc, _b = c.post("/batch/timer/issue-remind/toggle", {"on": ["0"], "confirm": ["1"]}, token="tok")
    assert code == 302 and loc == "/batch?timer=issue-remind:off:0"
    assert fake_act == [("issue-remind", "off")]
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[-1].endswith(" -> 302 timer=issue-remind:off:rc=0")
    assert "timer=" not in lines[0]                                    # 확인 화면 요청에는 꼬리가 없다


def test_run_and_on_confirm_texts(world, cache, fake_act):
    cache()
    with LiveConsole() as c:
        _code, _loc, body = c.post("/batch/timer/issue-remind/run", {}, token="tok")
        assert "정말 지금 돌릴까" in body and "issue-remind.service" in body and "다음 예정(12-04 04:00)은 그대로다" in body
        _code, _loc, body = c.post("/batch/timer/backup-state/toggle", {"on": ["1"]}, token="tok")
        assert "정말 켤까" in body and "매일 04:00 일정대로 다시 돈다" in body
        _code, _loc, body = c.post("/batch/timer/esq-x/toggle", {"on": ["0"]}, token="tok")
        assert "엣지 일을 끄면 아침 확인이 멈춘다." in body               # 플러그인이 든 끄기 글(T14)
        code, loc, _b = c.post("/batch/timer/esq-x/run", {"confirm": ["1"]}, token="tok")
    assert code == 302 and loc == "/batch?timer=esq-x:run:0" and fake_act == [("esq-x", "run")]


def test_view_only_unknown_bad_form_and_bad_token_are_refused(world, cache, fake_act):
    cache()
    with LiveConsole() as c:
        assert c.post("/batch/timer/watchdog/toggle", {"on": ["0"], "confirm": ["1"]}, token="tok")[0] == 400
        assert c.post("/batch/timer/esq-sys/run", {"confirm": ["1"]}, token="tok")[0] == 400
        assert c.post("/batch/timer/nope-zz/run", {"confirm": ["1"]}, token="tok")[0] == 404
        assert c.post("/batch/timer/issue-remind/kill", {"confirm": ["1"]}, token="tok")[0] == 404
        assert c.post("/batch/timer/issue-remind/toggle", {"confirm": ["1"]}, token="tok")[0] == 400
        assert c.post("/batch/timer/issue-remind/run", {"confirm": ["1"]}, token="bad")[0] == 403
        assert c.post("/batch/timer/a/b/run", {"confirm": ["1"]}, token="tok")[0] == 404
    assert fake_act == []


def test_failed_act_still_redirects_with_its_rc(world, cache, monkeypatch):
    cache()
    monkeypatch.setattr(timers, "act", lambda unit, verb, **kw: (False, "실패: 권한 없음", 4))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _b = c.post("/batch/timer/issue-remind/run", {"confirm": ["1"]}, token="tok")
    assert code == 302 and loc == "/batch?timer=issue-remind:run:4"


# ── tick 실패 알림(구현자 몫 6) ──────────────────────────────────────────

def _c(state, kind="user"):
    return {"name": "이름", "kind": kind, "state": state}


def test_newly_failed_only_from_on_or_running_and_not_engines():
    prev = {"units": {"a": _c("on"), "b": _c("running"), "c": _c("fail"), "d": _c("off"), "e": _c("on", "engine"),
                      "f": _c("on", "system"), "g": _c("unknown")}}
    new = {"units": {u: dict(_c("fail", c["kind"])) for u, c in prev["units"].items()}}
    new["units"]["h"] = _c("fail")                                      # 처음 읽은 유닛 — 앞 칸 없음
    assert [u for u, _c2 in timers.newly_failed(prev, new)] == ["a", "b", "f"]
    assert timers.newly_failed(new, new) == []                           # 실패에 머무는 동안 되풀이 없음
    assert timers.newly_failed({"at": None, "units": {}}, new) == []


def test_timer_tick_refreshes_and_alerts_once(monkeypatch):
    prev = {"at": 1, "units": {"esq-x": _c("on")}}
    new = {"at": 2, "units": {"esq-x": dict(_c("fail"), name="엣지 일", result="exit-code", status="1",
                                             exit_at=_ep("2026-12-03 03:13"))}}
    monkeypatch.setattr(timers, "refresh", lambda: new)
    monkeypatch.setattr(batch, "_ensure_plugin_jobs", lambda: None)
    sent = []
    n = batch.timer_tick(prev, emit=lambda kind, title, **kw: sent.append((kind, title, kw)))
    assert n == 1 and sent[0][0] == "batch" and sent[0][1] == "엣지 일 타이머 실패"
    assert "종료 코드 1" in sent[0][2]["body"] and sent[0][2]["url"].endswith("/batch") and sent[0][2]["prio"] == 4
    sent.clear()
    assert batch.timer_tick(new, emit=lambda *a, **kw: sent.append(a)) == 0 and sent == []


def test_batch_loads_plugin_timers_headless(monkeypatch):
    got = []
    monkeypatch.setattr(batch, "_PLUGIN_JOBS_LOADED", False)
    monkeypatch.setattr(plugin_registry, "load_headless", lambda kinds, **kw: got.append(tuple(kinds)) or [])
    batch._ensure_plugin_jobs()
    assert got and "timers" in got[0]


@pytest.mark.parametrize("far, own", [(False, ""), (True, "관제소 PC 의 ")])
def test_timers_name_the_console_pc_only_beside_other_pcs(monkeypatch, far, own):
    """타이머는 관제소 PC 의 것만 읽는다 — 다른 PC 가 있을 때만 그 말을 앞에 붙인다(이슈 #20676)."""
    monkeypatch.setattr(batch.pcmark, "far", lambda: far)
    cell = {"kind": "user", "state": "on", "name": "가"}
    bundle = batch._tm_bundle([cell], lambda c: "", {})
    assert f"<span>{own}systemd 타이머 1개</span>" in bundle and f"<b>{own}systemd 타이머 1</b>" in bundle
    assert f"<b>{own}systemd 타이머 6</b> — 아직" in batch._tm_unread_line(6)


# ── 백업의 실패 꼬리(이슈 #20872) ─────────────────────────────────────

def test_backup_failure_tail_says_whether_the_snapshot_was_taken():
    c = _cell("관제소 상태 백업", "user", "fail", last="fail", result="timeout", status="15", says="스냅샷은 떴다")
    assert "지금도 실패</span> · 스냅샷은 떴다 · 시간 넘김 · 종료 코드 15" in batch._tm_tail(c)
    c.pop("says")
    assert "지금도 실패</span> · 시간 넘김" in batch._tm_tail(c)


def test_refresh_asks_the_backup_only_when_it_failed(monkeypatch, tmp_path):
    import state_backup
    asked = []
    monkeypatch.setattr(state_backup, "run_word", lambda at: asked.append(at) or "스냅샷은 떴다")

    def show(result):
        def run(argv, _t):
            if "show" not in argv:
                return 0, "[]", ""
            return 0, "\n\n".join(
                f"Id={u}\nLoadState=loaded\nActiveState={'active' if u.endswith('timer') else 'inactive'}\nUnitFileState=enabled\n"
                f"Result={result if u == timers._un('backup-state', 'service') else 'success'}\nExecMainStatus=0\n"
                "ExecMainStartTimestamp=Thu 2026-12-31 04:00:00 KST" for u in argv if u.endswith((".timer", ".service"))), ""
        return run
    p = str(tmp_path / "c.json")
    assert "says" not in timers.refresh(path=p, run=show("success"))["units"]["backup-state"] and asked == []
    units = timers.refresh(path=p, run=show("timeout"))["units"]
    assert units["backup-state"]["says"] == "스냅샷은 떴다" and asked == [_ep("2026-12-31 04:00")]
    assert [u for u, c in units.items() if "says" in c] == ["backup-state"]
