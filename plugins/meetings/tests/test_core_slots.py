"""meetings 플러그인이 핵심의 자리로 들어가는 길(판 E, #1017) — 라우트, 검색 출처, 번호 점프 제공자,
백업 대상, 메뉴.

핵심은 meetings 를 import 하지 않는다. 그래서 「회의록 동작 자체」를 재던 핵심 테스트(점프, 검색,
백업, 출처 심기)는 여기로 옮겨 왔고, 핵심 쪽에는 자리를 거쳐 부르는지만 재는 가짜 제공자가 남았다.
플러그인을 끈 콘솔은 import 자체가 갈리므로 자식 프로세스(`HOME`, `WATCHDOG_TRACKER_DB` 임시)에서 잰다."""
import json
import os
import re
import subprocess
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _WD)   # 핵심 — 플러그인→핵심 import 는 허용

import pytest  # noqa: E402

import console  # noqa: E402
import jump  # noqa: E402
import meetings  # noqa: E402
import memos  # noqa: E402
import photos  # noqa: E402
import plugin_registry  # noqa: E402
import search  # noqa: E402
import state_backup  # noqa: E402
import thoughts  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, sync_index  # noqa: E402

TOKEN = "meetings-slots-token"
MID = "20260101-000000"

# **수집 시점**의 값 — 격리(`tests/isolate.py`)는 테스트 함수가 돌 때 걸리므로 여기선 아직 진짜
# 기본값이다(핵심 `test_state_backup._DEFAULTS` 와 같은 이유).
_DEFAULT_TREES = {"meetings": meetings.MEETINGS_DIR, "memos": memos.MEMOS_DIR, "quick": thoughts.QUICK_DIR,
                  "photos": photos.root()}
# 백업 자리는 site.toml `[backup] dir` 이라(이슈 #1051) 사이트 설정 없는 스위트에선 비어 있다 — 핵심
# `test_state_backup.EXAMPLE_BACKUP_DIR` 처럼 운영 문서가 드는 자리로 잰다.
_DEFAULT_BACKUP = "/srv/watchdog-backup"

# 폼 동작 열 개 — 회의록 일곱, 메모 셋. 옛 콘솔 사슬의 허용 목록 그대로다.
_MEETING_ACTS = ("/rerun", "/delete", "/speakers/name", "/terms/add", "/to-issues", "/share",
                 "/reviewed")
_MEMO_ACTS = ("/rerun", "/delete", "/to-issues")
_PICK_ACTS = ("/picks", "/me", "/tidied", "/fielded")      # 고를 할 일 — JSON 으로 답한다(이슈 #20788)


# ── 라우트 ─────────────────────────────────────────────────────────────────

def test_meetings_routes_come_from_the_plugin():
    assert ("meetings", "loaded") in [(r.name, r.state) for r in console.PLUGINS]
    assert console.GET_ROUTES.resolve("GET", "/meetings").name == "meetings:/meetings"
    assert console.GET_ROUTES.resolve("GET", f"/meetings/{MID}").name == "meetings:/meetings/"
    assert console.GET_ROUTES.resolve("GET", f"/memos/{MID}").name == "meetings:/memos/"
    assert console.POST_ROUTES.resolve("POST", "/meetings/upload").name == "meetings:/meetings/upload"
    for tail in _MEETING_ACTS:
        assert console.POST_ROUTES.resolve("POST", f"/meetings/{MID}{tail}").name \
            == "/meetings/<id>/rerun", tail
    for tail in _MEMO_ACTS:
        assert console.POST_ROUTES.resolve("POST", f"/memos/{MID}{tail}").name \
            == "/memos/<id>/rerun", tail
    for tail in _PICK_ACTS:
        row = console.POST_ROUTES.resolve("POST", f"/meetings/{MID}{tail}")
        assert (row.name, row.resp) == ("/meetings/<id>/picks", "json"), tail
    # 허용 목록 밖 꼬리는 표가 모른다 — 토큰 검사 전에 404(라우트 골든의 `…/rerun/` 행).
    assert console.POST_ROUTES.resolve("POST", f"/meetings/{MID}/rerun/") is None
    assert console.POST_ROUTES.resolve("POST", f"/memos/{MID}/share") is None


def test_upload_limit_comes_from_the_plugin_row():
    """옛 `console.UPLOAD_MAX_POST_BYTES` 는 `meetings.UPLOAD_MAX_BYTES` 로 옮겼다 — 413 판정은 표 행의
    상한을 읽는다(`console.post_max_bytes`). 메모 업로드는 콘솔 기본 상한 그대로다."""
    assert not hasattr(console, "UPLOAD_MAX_POST_BYTES")
    assert console.post_max_bytes("/meetings/upload") == meetings.UPLOAD_MAX_BYTES == 2 * 1024 * 1024
    assert console.post_max_bytes("/memos/upload") == console.MAX_POST_BYTES


def test_meetings_post_actions_check_token(monkeypatch):
    """동작 열 개와 업로드 둘을 토큰 없이 보내면 403 이고 처리 함수는 불리지 않는다. 같은 요청에
    토큰을 실으면 처리 함수에 닿는다 — 403 이 「없는 주소」의 다른 모양이 아니라는 대조다.

    옛 `test_console::test_every_destructive_post_route_checks_token` 은 콘솔 소스의 토큰 갈래를 세는
    그물이라 플러그인으로 옮긴 `/to-issues`·`/share` 를 못 본다. 그 자리를 이 테스트가 잇는다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    called = []

    def _handler(name):
        def fn(*a, **_k):
            called.append(name)
            return 200, "<p>닿았다</p>", ""
        return fn
    for name in ("handle_rerun", "handle_delete", "handle_name_speaker", "handle_add_term",
                 "handle_to_issues", "handle_reviewed", "handle_upload"):
        monkeypatch.setattr(meetings, name, _handler("m." + name))
    for name in ("handle_rerun", "handle_delete", "handle_to_issues", "handle_upload"):
        monkeypatch.setattr(memos, name, _handler("n." + name))
    import share
    monkeypatch.setattr(share, "handle_share", _handler("s.handle_share"))
    paths = ([f"/meetings/{MID}{t}" for t in _MEETING_ACTS] + [f"/memos/{MID}{t}" for t in _MEMO_ACTS]
             + ["/meetings/upload", "/memos/upload"])
    assert len(paths) == 12
    with LiveConsole() as lc:
        for p in paths:
            st, _loc, body = lc.post(p, {"x": "1"})
            assert st == 403 and "토큰 불일치" in body, (p, st)
        assert called == []
        for p in paths:
            st, _loc, _body = lc.post(p, {"x": "1"}, token=TOKEN)
            assert st == 200, (p, st)
    # 개수만 세면 동작 ↔ 처리 함수 짝이 뒤바뀌어도(`/delete` → rerun) 통과한다 — 이름과 순서로 잰다.
    expect = {"/rerun": "m.handle_rerun", "/delete": "m.handle_delete",
              "/speakers/name": "m.handle_name_speaker", "/terms/add": "m.handle_add_term",
              "/to-issues": "m.handle_to_issues", "/share": "s.handle_share",
              "/reviewed": "m.handle_reviewed"}
    want = ([expect[t] for t in _MEETING_ACTS] + ["n" + expect[t][1:] for t in _MEMO_ACTS]
            + ["m.handle_upload", "n.handle_upload"])
    assert called == want


def test_post_action_redirects_with_location(monkeypatch):
    """처리 함수가 loc 을 주면 302 와 그 Location 이다(옛 사슬의 PRG 그대로)."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(meetings, "handle_reviewed",
                        lambda mid, form: (302, "", f"/meetings/{mid}"))
    with LiveConsole() as lc:
        st, loc, _body = lc.post(f"/meetings/{MID}/reviewed", {}, token=TOKEN)
    assert (st, loc) == (302, f"/meetings/{MID}")


def test_list_route_passes_filter_text_order_and_upload(monkeypatch):
    """주소 `q` 는 거르기 칸 글(이슈 #20007 판 4), `sort` 는 차례, `upload=1` 은 업로드 폼을 편 목록이다(이슈 #2310)."""
    got = []
    monkeypatch.setattr(meetings, "render_list_page", lambda token, q="", sort="", upload=False, apart=(): got.append((q, sort, upload)) or "목록")
    with LiveConsole() as lc:
        for path in ("/meetings?q=%EC%A3%BC%EA%B0%84&sort=date", "/meetings", "/meetings?upload=1", "/meetings?upload=0"):
            assert lc.get(path)[0] == 200
    assert got == [("주간", "date", False), ("", "", False), ("", "", True), ("", "", False)]


def test_missing_clip_is_the_core_not_found_page():
    """녹음 조각 갈래는 플러그인으로 갔고 404 본문은 핵심과 같은 `ui.not_found_page` 다."""
    path = f"/meetings/{MID}/clip/0.wav"
    with LiveConsole() as lc:
        st, body = lc.get(path)
    # 요청 안에서 그린 화면은 그 경로의 단계 뒤로 단추를 단다(이슈 #20200 판 1) — 견줄 쪽도 같은 경로를 심고 그린다
    ui.set_request_path(path)
    try:
        assert st == 404 and body == ui.not_found_page(path)
        assert body == console._not_found(path)
    finally:
        ui.set_request_path(None)


def test_clip_bytes_go_out_as_audio(monkeypatch):
    monkeypatch.setattr(meetings, "read_clip", lambda mid, clip: b"RIFF\x00wav")
    with LiveConsole() as lc:
        st, hdrs, _body = lc.request("GET", f"/meetings/{MID}/clip/0.wav")
    assert st == 200 and hdrs["content-type"] == "audio/wav"


# ── 메뉴 ───────────────────────────────────────────────────────────────────

def test_records_menu_starts_with_meetings():
    assert ui.SUBNAV["/docs"][0] == ("/meetings", "회의록", "mic")
    assert ui.group_root("/docs") == "/meetings"
    assert ui.HOTKEY_DEFAULTS["/meetings"] == "t"


# ── 검색 출처 ─────────────────────────────────────────────────────────────

def test_meeting_notes_are_searchable(tmp_path, monkeypatch):
    """핵심 `test_search.py` 에서 옮겨 왔다 — 회의록 본문이 「회의록」 갈래로 나오고 주소는 상세다."""
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path))
    d = tmp_path / "20260818-090000"
    d.mkdir()
    (d / "notes.md").write_text("## 결정\n배치 자동화는 목요일에 돈다", encoding="utf-8")
    meetings._write_meta("20260818-090000",
                         {"title": "주간 회의", "created": "2026-08-18 09:00"})
    sync_index(["plugins"])           # 갈래는 본문 색인기가 들인다(이슈 #1382)
    hits = search.search_all("배치 자동화")
    assert hits["회의록"]
    assert hits["회의록"][0]["href"] == "/meetings/20260818-090000"


def test_search_lists_meeting_source_only_when_enabled(monkeypatch):
    """갈래 순서는 핵심 넷 → 회의록 → 메모 → 사진 → 코드다. 핵심 `KINDS` 에는 회의록·메모가 없다 — 출처를
    빼면(플러그인 꺼짐) 갈래가 함께 사라진다."""
    assert "회의록" not in search.KINDS and "메모" not in search.KINDS
    assert search.kinds() == ("이슈", "프로젝트", "결정 로그", "리포트", "회의록", "메모", "사진", "코드")
    assert plugin_registry.SEARCH_SOURCES["회의록"][0] == "meetings"
    for kind in ("회의록", "메모", "사진"):
        monkeypatch.delitem(plugin_registry.SEARCH_SOURCES, kind)
    assert search.kinds() == ("이슈", "프로젝트", "결정 로그", "리포트", "코드")
    assert "회의록" not in search.search_all("배치", code=False)


# ── 번호 점프 ─────────────────────────────────────────────────────────────

def test_meeting_jump_provider_finds_by_number():
    """핵심 `test_jump.py` 의 회의록 칸을 옮겨 왔다 — 번호 → 주제 제목·생성 시각·상세 주소."""
    mid = meetings.create_meeting("본문", "주간 회의", "paste")
    no = meetings.load_meta(mid)["no"]
    c = tracker.connect()
    try:
        got = jump.resolve(c, f"m{no}")
    finally:
        c.close()
    assert [(t.kind, t.label, t.title, t.href) for t in got] == [
        ("meeting", f"M{no}", "주간 회의", f"/meetings/{mid}")]
    assert got[0].detail.startswith("회의록 · ")
    assert plugin_registry.PROVIDERS["meeting_jump"].find(no + 1) is None


def test_malformed_meeting_meta_drops_only_its_kind(capsys):
    """핵심 `test_jump.py` 에서 옮겨 왔다 — 객체가 아닌 메타는 회의록 후보만 지우고 흔적을 남긴다."""
    c = tracker.connect()
    try:
        iid = tracker.create(c, "번호로 갈 이슈", size="S")
        bad = os.path.join(meetings.MEETINGS_DIR, "20260101-000000")
        os.makedirs(bad)
        with open(os.path.join(bad, "meta.json"), "w", encoding="utf-8") as f:
            f.write("[1, 2]")
        capsys.readouterr()
        assert [t.kind for t in jump.resolve(c, str(iid))] == ["issue"]
        assert jump.resolve(c, "m1") == []
    finally:
        c.close()
    assert "TypeError" in capsys.readouterr().err


def test_go_m1_redirects_to_the_meeting():
    """핵심 `test_jump_routes.py` 의 `m1` 칸을 옮겨 왔다 — `/go?q=m1` 이 회의록 상세로 곧장 간다."""
    mid = meetings.create_meeting("본문", "주간 회의", "paste")
    assert meetings.load_meta(mid)["no"] == 1
    with LiveConsole() as lc:
        assert lc.get_raw("/go?q=m1")[:2] == (302, f"/meetings/{mid}")


# ── 백업 대상 ─────────────────────────────────────────────────────────────

def test_backup_sources_take_meeting_trees_from_the_plugin():
    """핵심 `test_state_backup` 의 경로 소유 대조 중 회의록·메모 칸 — 트리 경로는 그 모듈의 상수를 부를
    때 읽는다(격리가 그물에도 걸린다). 핵심 트리 뒤에 등록 순으로 선다."""
    trees = [(n, p) for k, n, p, _t in state_backup.sources() if k == "tree"]
    assert trees[-4:] == [("meetings", meetings.MEETINGS_DIR), ("memos", memos.MEMOS_DIR), ("quick", thoughts.QUICK_DIR),
                          ("photos", photos.root())]
    assert meetings.MEETINGS_DIR != _DEFAULT_TREES["meetings"]       # 격리가 걸렸다


def test_backup_destination_is_not_under_meeting_trees():
    """핵심 `test_backup_destination_cannot_be_reached_through_the_console` 의 회의록·메모 칸 — 양방향."""
    assert _DEFAULT_TREES["meetings"].endswith("/meetings")
    assert _DEFAULT_TREES["memos"].endswith("/memos")
    assert state_backup.BACKUP_DIR != _DEFAULT_BACKUP                 # 격리가 걸렸다
    bk = os.path.realpath(_DEFAULT_BACKUP)
    for name, root in _DEFAULT_TREES.items():
        root = os.path.realpath(root)
        assert not (bk + os.sep).startswith(root + os.sep), f"목적지가 {name}({root}) 아래다"
        assert not (root + os.sep).startswith(bk + os.sep), f"{name}({root}) 이 목적지 아래다"


# ── 출처 심기(핵심 `test_issue_src_paths` 에서 옮겨 왔다) ─────────────────────

_ACTION_NOTES = """## 액션 아이템

- [ ] 개발 슬롯 두 개 정리
- [ ] 대장 갱신
"""


def _latest_src():
    conn = tracker.connect()
    try:
        r = conn.execute("SELECT src_kind, src_detail, src_session FROM issue"
                         " ORDER BY id DESC LIMIT 1").fetchone()
        return r["src_kind"], r["src_detail"], r["src_session"]
    finally:
        conn.close()


def test_memo_to_issue_is_ingest(monkeypatch, tmp_path):
    monkeypatch.setattr(memos, "MEMOS_DIR", str(tmp_path))
    mid = memos.create_memo("원문", "회고 메모", "audio")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(_ACTION_NOTES)
    tracker.set_src("web", f"POST /memos/{mid}/to-issues")
    memos.handle_to_issues(mid, {"pick": ["0"]})
    assert _latest_src()[:2] == ("ingest", f"메모 #{mid}")


def test_meeting_to_issue_is_ingest(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path))
    mid = meetings.create_meeting("원문", "주간 회의", "paste")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(_ACTION_NOTES)
    tracker.set_src("web", f"POST /meetings/{mid}/to-issues")
    meetings.handle_to_issues(mid, {"pick": ["0"]})
    assert _latest_src()[:2] == ("ingest", f"회의록 #{mid}")


# ── 경계 그물 ─────────────────────────────────────────────────────────────

_IMPORT_RE = re.compile(r"^\s*(?:import|from)\s+(?:meetings|memos|share)\b", re.M)


def test_core_does_not_import_meetings():
    """핵심 최상위 `*.py` 는 meetings·memos·share 를 import 하지 않는다 — 검색·점프·백업·메뉴는
    자리로 받는다. 함수 안의 늦은 import 도 센다(정규식이 들여쓰기를 받는다)."""
    offenders = []
    for name in sorted(os.listdir(_WD)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(_WD, name), encoding="utf-8") as f:
            if _IMPORT_RE.search(f.read()):
                offenders.append(name)
    assert offenders == []
    assert not any(os.path.exists(os.path.join(_WD, n)) for n in ("meetings.py", "memos.py", "share.py"))


# ── 플러그인을 끈 콘솔(자식 프로세스) ──────────────────────────────────────

_OFF_PROBE = r'''
import json, os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "tests"))
import console, jump, plugin_registry, search, state_backup, tracker, ui
from helpers import LiveConsole
with LiveConsole() as lc:
    get_list = lc.get("/meetings")[0]
    get_memo = lc.get("/memos/20260101-000000")[0]
    post_up = lc.post("/meetings/upload", {"x": "1"})[0]
    post_act = lc.post("/meetings/20260101-000000/rerun", {"x": "1"})[0]
nav = ui.nav("/")
c = tracker.connect()
try:
    jumped = [t.kind for t in jump.resolve(c, "m1")]
finally:
    c.close()
print(json.dumps({
    "plugins": sorted([r.name, r.state] for r in console.PLUGINS),
    "get_list": get_list, "get_memo": get_memo, "post_up": post_up, "post_act": post_act,
    "menu": "/meetings" in ui.GROUP, "key": "/meetings" in ui.HOTKEY_DEFAULTS,
    "rail": '<a href="/docs" class="">' in nav, "group_root": ui.group_root("/docs"),
    "kinds": list(search.kinds()),
    "provider": "meeting_jump" in plugin_registry.PROVIDERS, "jump": jumped,
    "trees": [n for k, n, _p, _t in state_backup.sources() if k == "tree"],
}))
'''


@pytest.fixture(scope="module")
def off_state(tmp_path_factory):
    """meetings 를 뺀 켤 목록으로 띄운 콘솔의 상태. 콘솔 import 가 무거워 모듈에서 한 번만 띄운다."""
    tmp = tmp_path_factory.mktemp("meetings-off")
    home = tmp / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update({"HOME": str(home), "WATCHDOG_TRACKER_DB": str(tmp / "t.db"),
                "WATCHDOG_PLUGINS": "webpush", "WATCHDOG_PLUGIN_PATH": ""})
    p = subprocess.run([sys.executable, "-c", _OFF_PROBE], cwd=_WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_meetings_routes_absent_when_plugin_off(off_state):
    st = off_state
    # 관제소 레인의 팀 플러그인 셋만 잰다 — 트리에 프로젝트 플러그인이 있으면 켤 목록 밖이라 꺼짐이다(4단계 판 A).
    assert [r for r in st["plugins"] if r[0] in ("google", "meetings", "webpush")] == \
        [["google", "off"], ["meetings", "off"], ["webpush", "loaded"]]
    assert all(state == "off" for name, state in st["plugins"]
               if name not in ("google", "meetings", "webpush"))
    assert (st["get_list"], st["get_memo"], st["post_up"], st["post_act"]) == (404, 404, 404, 404)
    assert (st["menu"], st["key"]) == (False, False)
    # 하단 탭 「기록」은 서브탭 첫 칸 — 회의록 항목이 없으니 그룹 키 `/docs` 다(결정 947.29).
    assert st["group_root"] == "/docs" and st["rail"]


def test_search_and_jump_lose_meetings_when_plugin_off(off_state):
    assert off_state["kinds"] == ["이슈", "프로젝트", "결정 로그", "리포트", "코드"]
    assert off_state["provider"] is False and off_state["jump"] == []


def test_backup_sources_lose_meeting_trees_when_plugin_off(off_state):
    # 핵심 트리 5개만 남는다 — 얼어붙은 이력 `nightly`·`docs-stale` 는 코어 몫이다(이슈 #1096).
    assert off_state["trees"] == ["files", "reports", "project-files", "nightly", "docs-stale"]
