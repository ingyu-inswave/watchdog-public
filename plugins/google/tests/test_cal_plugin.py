"""google 달력이 핵심의 자리로 들어가는 길(판 G 이사 커밋 2, #1022) — 전 화면 스크립트, 표와 이슈 삭제
훅, 콘솔 밖 동기화 프로세스의 표, 끈 콘솔.

핵심은 calendar_page·calsync 를 import 하지 않는다. 달력 드래그 하네스(`caldrag.js`)는 플러그인 전 화면
스크립트 자산으로, `cal_event` 표는 플러그인 표로, 이슈 삭제의 달력 갈래는 `calsync.purge_issue` 훅으로
간다. 플러그인을 끈 콘솔과 콘솔 밖 `calsync.py sync` 는 import 자체가 갈리므로 자식 프로세스(`HOME`,
`WATCHDOG_TRACKER_DB` 임시)에서 잰다."""
import json
import os
import re
import sqlite3
import subprocess
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import calendar_page  # noqa: E402
import calsync  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

_CALDRAG = os.path.join(ghelpers.PLUGIN_DIR, "web", "caldrag.js")
_ASSET_RE = re.compile(r'<script src="(/assets/google-caldrag\.[0-9a-f]{12}\.js)"></script>')


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


# ── 전 화면 스크립트(caldrag.js) ─────────────────────────────────────────────

def test_caldrag_asset_served_and_linked_when_on():
    """켠 콘솔의 화면은 플러그인 자산 URL 을 셸 스크립트 뒤에 싣고, 그 URL 은 파일 바이트를 낸다."""
    with open(_CALDRAG, "rb") as f:
        want = f.read()
    with LiveConsole() as lc:
        code, html = lc.get("/issues")
        assert code == 200
        m = _ASSET_RE.search(html)
        assert m, "화면에 caldrag 자산이 없다"
        assert html.index(ui.SHELL_JS_URL) < m.start()     # 셸 뒤에 선다
        import urllib.request
        with urllib.request.urlopen(lc.base + m.group(1), timeout=10) as r:
            assert r.status == 200
            assert r.read() == want
    # 셸 묶음에는 더 없다 — 두 번 실리면 듣개가 두 벌 선다
    assert not hasattr(ui, "CALDRAG_JS")
    assert want.decode() not in "\n".join(ui.SHELL_JS_PARTS)


# ── 표와 이슈 삭제 훅 ─────────────────────────────────────────────────────

def test_issue_delete_cleans_cal_event_through_hook():
    """이슈 삭제가 연결 일정을 정리한다(시안 라운드 실보고 — 이슈를 지워도 슬롯 일정이 달력에 고아로
    남았다). 정리는 핵심 `tracker.delete` 가 아니라 플러그인 훅 `calsync.purge_issue` 가 한다. 세 규칙:
    `local:`(구글이 본 적 없음)은 행 삭제, 동기화된 소유(owned=1)는 삭제 표시+push 대기, 남이 만든
    (owned=0) 일정은 연결만 푼다."""
    assert any(p == "google" for p, _h in tracker.ISSUE_DELETE_HOOKS)

    def _seeded():
        code, body, _ = calendar_page.handle_issue_new(
            _f(title="삭제 연쇄", due="2026-09-02",
               start="2026-09-02T10:00:00+09:00", end="2026-09-02T11:00:00+09:00"))
        assert code == 200
        iid = int(body.split("#")[1].split()[0])
        conn = tracker.connect()
        for eid, owned, day in (("gsync-%d" % iid, 1, "03"), ("gother-%d" % iid, 0, "04")):
            calsync.upsert(conn, {
                "id": eid, "cal_id": "cal-1", "title": "행",
                "start_at": f"2026-09-{day}T10:00:00+09:00",
                "end_at": f"2026-09-{day}T11:00:00+09:00", "allday": 0, "location": "",
                "body": "", "category": "", "issue_id": iid, "owned": owned, "etag": "e"})
        return conn, iid

    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    conn.close()
    conn, iid = _seeded()
    try:
        tracker.delete(conn, iid)
        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM cal_event")}
    finally:
        conn.close()
    assert not any(k.startswith("local:") for k in rows)          # local: 은 행 삭제
    assert rows[f"gsync-{iid}"]["deleted"] == 1 and rows[f"gsync-{iid}"]["dirty"] == 1
    assert rows[f"gother-{iid}"]["deleted"] == 0                  # 남의 행은 못 지운다
    assert rows[f"gother-{iid}"]["issue_id"] is None              # 연결만 푼다


def test_issue_delete_without_google_hook_leaves_cal_rows(monkeypatch):
    """훅을 뺀 핵심 삭제는 `cal_event` 를 모른다 — 정리가 훅에만 있다는 대조."""
    monkeypatch.setattr(tracker, "ISSUE_DELETE_HOOKS",
                        [(p, h) for p, h in tracker.ISSUE_DELETE_HOOKS if p != "google"])
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "cal.work_id", "cal-1")
        iid = tracker.create(conn, "훅 없는 삭제", size="S")
        calsync.mark_local_new(conn, "남는 일정", "2026-09-02T10:00:00+09:00",
                               "2026-09-02T11:00:00+09:00", issue_id=iid)
        conn.commit()
        assert tracker.delete(conn, iid) is True
        n = conn.execute("SELECT COUNT(*) FROM cal_event WHERE issue_id=?", (iid,)).fetchone()[0]
    finally:
        conn.close()
    assert n == 1


def test_core_schema_has_no_cal_event():
    """핵심 `tracker.SCHEMA` 는 달력 표를 모른다 — 표는 `calsync.SCHEMA` 가 플러그인 표로 낸다."""
    assert "cal_event" not in tracker.SCHEMA
    assert "CREATE TABLE IF NOT EXISTS cal_event" in calsync.SCHEMA


# ── 콘솔 밖 동기화(calsync.py sync) ─────────────────────────────────────────

def test_calsync_main_creates_cal_event_on_fresh_db(tmp_path):
    """콘솔이 한 번도 안 뜬 새 DB 에서 timer 가 먼저 돌아도 표가 있다 — `__main__` 이 `tracker.connect()`
    앞에서 `load_headless(("schema",))` 를 부른다. 구글에는 닿지 않는다(`WATCHDOG_GOOGLE_PY=/bin/false`)."""
    home = tmp_path / "home"
    home.mkdir()
    db = tmp_path / "t.db"
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_PLUGINS"}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(db),
                "WATCHDOG_GOOGLE_PY": "/bin/false", "WATCHDOG_NOTIFY_SINKS": "",
                "WATCHDOG_PLUGIN_PATH": ""})
    p = subprocess.run([sys.executable, os.path.join(ghelpers.PLUGIN_DIR, "calsync.py"), "sync"],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode in (0, 1), p.stderr[-2000:]
    assert "Traceback" not in p.stderr, p.stderr[-2000:]
    conn = sqlite3.connect(str(db))
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()
    assert {"cal_event", "cal_event_win", "cal_event_dirty"} <= names


def test_calsync_without_sync_arg_prints_usage(tmp_path):
    """인자가 `sync` 가 아니면 동기화를 안 한다 — import 오류 없이 사용법과 종료코드 2."""
    env = dict(os.environ, HOME=str(tmp_path), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    p = subprocess.run([sys.executable, os.path.join(ghelpers.PLUGIN_DIR, "calsync.py")],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2, p.stderr[-2000:]
    assert "사용법: calsync.py sync" in p.stderr
    assert not (tmp_path / "t.db").exists()


# ── google 을 끈 콘솔(자식 프로세스) ──────────────────────────────────────────

_OFF_PROBE = r'''
import json, os, re, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import console, tick, ui
from helpers import LiveConsole
with LiveConsole() as lc:
    cal = lc.get_raw("/calendar?view=week&off=2")[:2]
    ev = lc.get("/calendar/event/e1")[0]
    post = lc.post("/calendar/issue/new", {"x": "1"})[0]
    settings = lc.get("/settings")[1]
    issues_html = lc.get("/issues")[1]
    plan = lc.get("/plan")[1]
    planwk = lc.get("/plan?view=week")[1]
print(json.dumps({
    "plugins": sorted([r.name, r.state] for r in console.PLUGINS),
    "cal": cal, "ev": ev, "post": post,
    "drawer": "/calendar" in ui.drawer("/"), "group": "/calendar" in ui.GROUP,
    "key": "/calendar" in ui.HOTKEY_DEFAULTS,
    "settings_cal": bool(re.search(r'name="cal_', settings)),
    "settings_group": "달력·동기화" in settings,
    "script": "google-caldrag" in issues_html,
    "tick": "calendar" in [n for n, _ in tick.TICKS],
    "plan_seg": "data-seg=" in plan + planwk,
    "plan_cal": "calnav" in plan + planwk,
    "plan_scan": "/plan?tab=scan" in plan,
}))
'''


@pytest.fixture(scope="module")
def off_state(tmp_path_factory):
    """google 을 뺀 켤 목록으로 띄운 콘솔의 상태. 콘솔 import 가 무거워 모듈에서 한 번만 띄운다."""
    tmp = tmp_path_factory.mktemp("google-cal-off")
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "edgesquare,meetings", "WATCHDOG_PLUGIN_PATH": "",
                "XDG_RUNTIME_DIR": str(home)})       # 사용자 systemd 없음 — 세션 조회가 진짜 scope 를 안 띄운다(이슈 #20710)
    p = subprocess.run([sys.executable, "-c", _OFF_PROBE], cwd=ghelpers.WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_calendar_off_leaves_gantt_only_plan(off_state):
    st = off_state
    assert ["google", "off"] in st["plugins"]
    assert tuple(st["cal"]) == (302, "/plan")
    assert (st["ev"], st["post"]) == (404, 404)
    assert (st["plan_seg"], st["plan_cal"], st["plan_scan"]) == (False, False, True)
    assert (st["drawer"], st["group"], st["key"]) == (False, False, False)
    assert (st["settings_cal"], st["settings_group"]) == (False, False)
    assert st["script"] is False
    assert st["tick"] is False


# ── google 을 켠 tick 러너(자식 프로세스) ─────────────────────────────────────

_ON_TICK_PROBE = r'''
import json, sys
import plugin_registry, tick
plugin_registry.load_headless(tick.HEADLESS)
print(json.dumps({"ticks": [n for n, _ in tick.TICKS],
                  "failed": sorted(map(list, plugin_registry.HEADLESS_FAILED))}))
'''


@pytest.fixture(scope="module")
def on_tick_names(tmp_path_factory):
    """google 만 켠 tick 프로세스가 `load_headless(tick.HEADLESS)` 로 싣는 일 이름. 등록 이름만 읽는다 —
    `calendar_tick` 은 부르지 않으니 gcal 에 닿지 않는다."""
    tmp = tmp_path_factory.mktemp("google-cal-on-tick")
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "google", "WATCHDOG_PLUGIN_PATH": "",
                "WATCHDOG_NOTIFY_SINKS": ""})
    p = subprocess.run([sys.executable, "-c", _ON_TICK_PROBE], cwd=ghelpers.WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["failed"] == [], out["failed"]
    return out["ticks"]


def test_calendar_tick_registered_when_on(on_tick_names):
    """켠 쪽 그물 — 「일정 임박」 tick 은 home 개인 플러그인에서 google 로 옮겨 왔다(판 G). 등록 줄이
    빠지면 알림이 조용히 멈추는데 끈 쪽 단언(`tick is False`)만으로는 안 잡힌다."""
    assert "calendar" in on_tick_names
