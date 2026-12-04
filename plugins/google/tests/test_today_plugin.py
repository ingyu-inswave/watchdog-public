"""오늘·비서·브리핑 이사(판 G 이사 커밋 3, #1022) — 홈 자리, 배치 잡 넷, 브리핑 리포트 머리, 주간
현황 실패 알림, 화면 밖 프로세스의 지연 import, 그리고 google 을 끈 콘솔.

끈 콘솔은 자식 프로세스로 띄운다 — 콘솔은 프로세스에서 한 번만 import 되고 그때 켤 목록을 읽는다."""
import datetime
import json
import os
import re
import subprocess
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import batch  # noqa: E402
import briefing_paths  # noqa: E402
import chat  # noqa: E402
import gjobs  # noqa: E402
import gscreens  # noqa: E402
import issue_report  # noqa: E402
import draft_prune  # noqa: E402
import mail_drafts  # noqa: E402
import weekly_report  # noqa: E402
from helpers import LiveConsole, capture_notes  # noqa: E402

GOOGLE_JOBS = ["weekly-report", "day-open", "day-close", "mail-draft-stale", "mail-draft-prune"]
_DAY = (datetime.date.today() - datetime.timedelta(days=2)).isoformat()


# ── 배치 잡 다섯 ───────────────────────────────────────────────────────────────

def test_google_jobs_register_five_with_two_runners():
    """`gjobs.JOBS` 는 옛 핵심 카탈로그에서 옮긴 줄 가운데 남은 넷(AI 주간보고는 #1977 에서 걷었다)과 오래된
    초안 정리(#2138)다. 실행기는 회신 초안 체류와 오래된 초안 정리 둘이고, 브리핑 payload 는 플러그인 자리의 `briefing.py` 를 부른다(배포 사본 자리 `{wd_dir}` 의 `plugins/google/`)."""
    assert [k for k, _i, _f in gjobs.JOBS] == GOOGLE_JOBS
    fns = {k: f for k, _i, f in gjobs.JOBS}
    assert fns.pop("mail-draft-stale") == {"run": mail_drafts.check}
    assert fns.pop("mail-draft-prune") == {"run": draft_prune.run}
    assert all(f == {} for f in fns.values())
    items = {k: i for k, i, _f in gjobs.JOBS}
    assert {i.get("run") for i in items.values()} == {None, "mail_draft_stale", "mail_draft_prune"}
    for key, slot in (("day-open", "open"), ("day-close", "close")):
        payload = items[key]["payload"]
        for verb in ("collect", "guide", "publish"):
            assert f"python3 {{wd_dir}}/plugins/google/briefing.py {verb} --slot {slot}" in payload
        assert "{wd_dir}/briefing.py" not in payload
    # 등록부가 같은 다섯을 같은 순서로 받고, 핵심 표와 겹치지 않는다
    assert [k for k, _i, _f in ghelpers.register().batches] == GOOGLE_JOBS
    batch.check_jobs(gjobs.JOBS)
    assert not set(GOOGLE_JOBS) & set(batch.CATALOG)


# ── 브리핑 리포트 머리(넷째 칸) ──────────────────────────────────────────────

def test_briefing_view_keeps_report_csp():
    """켠 콘솔의 `/briefing/<날짜>/<슬롯>` 은 리포트 바이트를 `issue_report.REPORT_VIEW_HEADERS` 로 낸다 —
    플러그인 GET 어댑터의 기본 머리(`nosniff` 하나)로 떨어지면 CSP 가 빠진다(판 G 넷째 칸)."""
    os.makedirs(briefing_paths.slot_dir(_DAY, "open"))
    with open(briefing_paths.report_path(_DAY, "open"), "wb") as f:
        f.write(b"<h1>csp-probe</h1>")
    out = gscreens.briefing_view(f"/briefing/{_DAY}/open", {})
    assert out[0] == 200 and out[3] == issue_report.REPORT_VIEW_HEADERS
    import urllib.request
    with LiveConsole() as lc:
        r = urllib.request.urlopen(lc.base + f"/briefing/{_DAY}/open", timeout=10)
        try:
            hdrs = dict(r.headers)
            assert r.status == 200 and b"csp-probe" in r.read()
        finally:
            r.close()
    assert hdrs.get("Content-Security-Policy") == issue_report.REPORT_CSP
    assert hdrs.get("X-Content-Type-Options") == "nosniff"


# ── 주간 현황 실패 알림 ──────────────────────────────────────────────────────

def test_weekly_report_failure_goes_through_notify(monkeypatch):
    """gmail 이 실패하면 알림 단일 경로(`notify._dispatch`)로 한 번 알리고 rc 1 로 끝난다 — phone-say 를
    직접 부르던 옛 갈래(판 E 가 남긴 마지막 하나)는 없다."""
    sent = capture_notes(monkeypatch)
    calls = []

    def fake_run(argv, **kw):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="gmail 인증 실패")

    monkeypatch.setattr(weekly_report.subprocess, "run", fake_run)
    with pytest.raises(SystemExit) as e:
        weekly_report.main()
    assert e.value.code == 1
    assert len(calls) == 1 and calls[0][:3] == ["python3", "gmail.py", "send"]
    assert not any("phone-say" in " ".join(a) for a in calls)
    assert len(sent) == 1
    assert "주간 현황 초안 실패" in json.dumps(sent[0], ensure_ascii=False, default=str)
    assert "gmail 인증 실패" in json.dumps(sent[0], ensure_ascii=False, default=str)
    assert not hasattr(weekly_report, "PHONE_SAY")


# ── 비서 POST 넷의 토큰 ──────────────────────────────────────────────────────

def test_assist_posts_check_the_token(monkeypatch):
    """비서 POST 넷은 플러그인 행이다 — 콘솔의 POST 어댑터가 폼 토큰을 먼저 재고(옛
    `test_console::test_every_destructive_post_route_checks_token` 의 넷), 틀리면 처리 함수까지 안 간다.
    부분일치가 아니라 경로마다 잰다(`/assist/event` 가 `/assist/event/delete` 를 대신 지키는 것처럼 보이면
    안 된다 — 2R I-5)."""
    import assist
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    called = []
    for name in ("save_memo", "handle_event", "handle_event_delete", "handle_mail_to_issue"):
        monkeypatch.setattr(assist, name, lambda *a, _n=name, **k: called.append(_n))
    paths = ("/memo", "/assist/event", "/assist/event/delete", "/assist/mail-to-issue")
    assert {p for p in paths} <= {p.path for p in ghelpers.register().pages if p.method == "POST"}
    with LiveConsole() as lc:
        codes = {p: (lc.post(p, {})[0], lc.post(p, {"token": ["틀림"]})[0]) for p in paths}
    assert codes == {p: (403, 403) for p in paths}
    assert called == []


# ── 화면 밖 프로세스 ─────────────────────────────────────────────────────────

def test_headless_load_does_not_import_today(tmp_path):
    """머지 워커·배치·calsync 처럼 화면 밖 자리만 싣는 프로세스는 오늘 화면 사슬을 안 끈다 —
    `plugin.py`·`gscreens`·`gjobs` 가 `today` 를 머리에서 import 하지 않는다(판 G 지연 import 규칙)."""
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    code = ("import json,sys,plugin_registry,batch\n"
            "plugin_registry.load_headless(('pieces','batch','ticks','schema'))\n"
            "print(json.dumps({'today': 'today' in sys.modules, 'console': 'console' in sys.modules,\n"
            "  'jobs': sorted(batch.CATALOG), 'failed': sorted(map(list, plugin_registry.HEADLESS_FAILED))}))")
    p = subprocess.run([sys.executable, "-c", code], cwd=ghelpers.WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["today"] is False and got["console"] is False
    assert set(GOOGLE_JOBS) <= set(got["jobs"]) and got["failed"] == []


# ── 켠 콘솔의 홈 ─────────────────────────────────────────────────────────────

def test_today_page_moved_when_google_on():
    """오늘 화면은 `/today` 로 옮겼다(이슈 #1214) — 루트는 google 이 켜져 있어도 코어 지금 화면이다."""
    import console
    with LiveConsole() as lc:
        code, loc, body = lc.get_raw("/today")
        rcode, _rloc, rbody = lc.get_raw("/")
    assert (code, loc) == (200, "") and "<title>관제소 · 오늘</title>" in body
    assert rcode == 200 and "<title>관제소 · 지금</title>" in rbody
    assert console.GET_ROUTES.resolve("GET", "/") is None              # 루트는 코어 사슬이 받는다


def _tile_hrefs(html):
    """첫 신호 띠(`div.tiles.sig`) 바로 아래 칸 링크들."""
    from html.parser import HTMLParser

    class P(HTMLParser):
        def __init__(self):
            super().__init__(); self.depth, self.row, self.hrefs = 0, None, []

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == "div":
                self.depth += 1
                if self.row is None and not self.hrefs and set((a.get("class") or "").split()) >= {"tiles", "sig"}:
                    self.row = self.depth
            elif tag == "a" and self.row == self.depth and "tile" in (a.get("class") or "").split():
                self.hrefs.append(a.get("href"))

        def handle_endtag(self, tag):
            if tag == "div":
                if self.row == self.depth:
                    self.row = -1
                self.depth -= 1
    p = P(); p.feed(html)
    return p.hrefs


def test_plugin_fills_now_tiles_slot():
    """지금 머리의 신호 띠(결정 1214.2)는 google 이 조각 자리 `now.tiles` 로 채운다 — 핵심은 플러그인을 import 하지 않는다."""
    import plugin_registry
    import console  # noqa: F401 — 플러그인이 실린 뒤 잰다
    assert [p for p, _fn in plugin_registry.FRAGMENTS["now.tiles"]] == ["google"]


def test_now_page_has_no_tiles_band():
    """#2349 고정 결정 — 지금 쪽은 `now.tiles` 자리를 부르지 않는다(google 이 자리를 채워 둬도 띠가 없다). 오늘 화면의 띠는 그대로."""
    with LiveConsole() as lc:
        _c, now = lc.get("/")
        _c2, today_page = lc.get("/today")
    assert 'class="nw-pg"' in now and 'class="nw-tiles"' not in now and _tile_hrefs(now) == []
    want = _tile_hrefs(today_page)
    assert len(want) >= 5 and "/decisions" in want


def test_today_forms_come_back_to_today():
    import issues
    with LiveConsole() as lc:
        _c, body = lc.get("/today")
    assert 'name="back" value="/today"' in body and 'name="back" value="/"' not in body
    assert issues.safe_back("/today") == "/today"


def test_today_reachable_from_drawer():
    import console  # noqa: F401 — 플러그인 메뉴가 실린 뒤 잰다
    import ui
    assert 'href="/today"' in ui.drawer("/") and ui.GROUP["/today"] == "/" and ui.HOTKEY_DEFAULTS["/today"] == ";"


# ── google 을 끈 콘솔(자식 프로세스) ──────────────────────────────────────────

_OFF_PROBE = r'''
import json, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import batch, console, tracker, ui
from helpers import LiveConsole
c = tracker.connect()
iid = tracker.create(c, "채팅 전달이 있던 이슈", size="M")
# 라이브 DB 처럼 google 이 만들어 둔 채팅 표와 전달분이 남아 있다(끈 뒤에도 표와 데이터는 남는다)
c.executescript(os.environ["CHAT_SQL"])
c.execute("INSERT INTO issue_chat (issue_id, space, space_label, msg, at, sender, text, via, added_at)"
          " VALUES (?,?,?,?,?,?,?,?,?)",
          (iid, "spaces/x", "방", "m1", "2026-10-01T09:00:00", "누구", "남은 전달", "pick",
           "2026-10-01T09:00:00"))
c.commit()
c.close()
with LiveConsole() as lc:
    root = lc.get_raw("/")
    pages = {p: lc.get(p) for p in ("/issues", "/recent", "/roadmap", "/settings", f"/issues/{iid}")}
    gone = {p: lc.get(p)[0] for p in ("/assist", "/assist/mail/1", "/briefing",
                                       "/briefing/2026-10-01/open", "/fragment/dash-tiles",
                                       "/fragment/today-cal", "/fragment/mail-body?uid=1")}
    memo = lc.post("/memo", {"text": "x"})[0]
print(json.dumps({
    "plugins": sorted([r.name, r.state] for r in console.PLUGINS),
    "root": [root[0], root[1]],
    "codes": {p: v[0] for p, v in pages.items()},
    "now_card": "지금 진행" in pages["/recent"][1],
    "detail_title": "채팅 전달이 있던 이슈" in pages[f"/issues/{iid}"][1],
    "gone": gone, "memo": memo,
    "menu": ["/assist" in ui.GROUP, "/assist" in ui.HOTKEY_DEFAULTS, "/assist" in ui.drawer("/issues")],
    "jobs": sorted(set(batch.CATALOG) & set(%r)),
}))
''' % (GOOGLE_JOBS,)


@pytest.fixture(scope="module")
def off_console(tmp_path_factory):
    """google 을 뺀 켤 목록으로 띄운 콘솔 — (상태, stderr). 콘솔 import 가 무거워 모듈에서 한 번만 띄운다."""
    tmp = tmp_path_factory.mktemp("google-home-off")
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "meetings,ntfy", "WATCHDOG_PLUGIN_PATH": "",
                "CHAT_SQL": chat.SCHEMA})
    p = subprocess.run([sys.executable, "-c", _OFF_PROBE], cwd=ghelpers.WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1]), p.stderr


def test_root_is_core_now_when_no_home_plugin(off_console):
    """google 을 뺀 설치의 `/` 는 코어 지금 화면이다(이슈 #1214 — 옛 폴백은 이슈 목록 302)."""
    st, _err = off_console
    assert ["google", "off"] in st["plugins"]
    assert st["root"] == [200, ""]


def test_google_off_leaves_core_screens_whole(off_console):
    """핵심 화면은 google 없이 선다 — 「지금 진행」 카드는 `/recent` 에 그대로(핵심 recent 로 올렸다),
    채팅 전달분이 남은 이슈 상세도 200 이다. google 의 화면·조각·POST·메뉴·잡은 함께 없다."""
    st, err = off_console
    assert st["codes"] == {p: 200 for p in st["codes"]}
    assert st["now_card"] is True and st["detail_title"] is True
    assert st["gone"] == {p: 404 for p in st["gone"]}
    assert st["memo"] == 404
    assert st["menu"] == [False, False, False]
    assert st["jobs"] == []
    assert "플러그인 꺼짐" not in err


# ── 배포 게이트 마커(bin/deploy-console) ───────────────────────────────────────

def _deploy_gate_markers():
    """deploy-console 이 실제로 grep 하는 마커만 뽑는다(주석은 제외)."""
    src = open(os.path.join(ghelpers.WD, "bin", "deploy-console"), encoding="utf-8").read()
    lines = [l for l in src.splitlines() if not l.lstrip().startswith("#")]
    return re.findall(r"grep -q '([^']+)'", "\n".join(lines))


def test_deploy_gate_markers_exist_in_rendered_pages(monkeypatch):
    """소스에 문자열이 있는지가 아니라, 그 마커가 **실제 화면에 나오는지**를 잰다(옛 `tests/test_console.py`
    에서 옮겼다 — 홈이 google 플러그인 화면이라).

    이전 판 테스트는 `assert "오늘 할 일" in src` 라 주석에만 있어도 통과했고,
    문구를 바꾸면 게이트가 영구 red 가 되는데 테스트는 초록이었다(리뷰 2R I-7)."""
    import console
    import today as today_mod
    monkeypatch.setattr(today_mod.assist, "fetch_calendar", lambda: [])
    monkeypatch.setattr(today_mod.assist, "fetch_mail", lambda: [])
    pages = today_mod.render_today_page("TOK") + console.render_dashboard(None)
    markers = _deploy_gate_markers()
    assert markers, "게이트가 본문을 아예 안 본다"
    import plugin_registry
    for m in markers:
        if m == "snapshot 없음":
            continue          # 이건 '있으면 경고' 쪽 마커다
        if m == "워크스페이스" and not plugin_registry.FRAGMENTS.get("infra.hub"):
            continue          # 개인 home 의 `infra.hub` 조각 글자다 — 그 플러그인을 켠 레인(home tests)이 잰다
        assert m in pages, f"게이트 마커 '{m}' 가 어느 화면에도 없다"
