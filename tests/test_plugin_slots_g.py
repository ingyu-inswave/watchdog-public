# tests/test_plugin_slots_g.py
"""판 G 의 등록 자리 넷 — ④ 표·이슈 삭제 훅, ⑥ 설정 항목, ⑦ 값 조각 둘, ⑨ 채팅 프롬프트 조각.

google 화면을 플러그인으로 옮기기 전에 자리만 연다. 호출자는 그대로이므로 가짜 플러그인
디렉터리로 자리의 계약만 잰다. 콘솔 밖 프로세스(calsync·머지 워커)가 쓰는 갈래는 자식
프로세스에서 잰다 — 이 프로세스는 콘솔이 이미 플러그인을 실어 지연 적재가 할 일이 없다."""
import os
import re
import subprocess
import sys
import textwrap

import pytest

import defaults
import plugin_registry
import prompt_pieces
import settings_page
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_NAMES = ("gs1", "gs2", "gs3", "gs4", "gs6", "gs6b", "gs7", "gs7b", "gs7c")


def _plugin(tmp_path, name, body):
    d = tmp_path / "pl" / name
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(textwrap.dedent(body), encoding="utf-8")
    return tmp_path / "pl"


@pytest.fixture
def clean(monkeypatch):
    """표 자리는 비운 채로 시작하고, sys.path·가짜 플러그인 모듈은 테스트 뒤 되돌린다."""
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [])
    monkeypatch.setattr(tracker, "ISSUE_DELETE_HOOKS", [])
    path = list(sys.path)
    yield
    sys.path[:] = path
    for n in _NAMES:
        sys.modules.pop(f"wdplugin_{n}", None)


def _load(root):
    """가짜 Host(라우트·메뉴 없음)로 root 아래 전부를 싣는다. {이름: Result}."""
    host = plugin_registry.Host(route=None, tables={},
                                check_menu=lambda items: None, add_menu=lambda items: None)
    res = plugin_registry.load_all(host, plugins_dir=str(root), env={}, configured=None)
    return {r.name: r for r in res}


def _child(tmp_path, root, name, code):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "child.db"),
               WATCHDOG_PLUGINS=name, WATCHDOG_PLUGIN_PATH=str(root), WATCHDOG_RELAY_SSH="")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=60, cwd=WD, env=env)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


CTAS = "CREATE TABLE IF NOT EXISTS gtest AS SELECT id FROM issue_task WHERE 0;"


def test_schema_slot_creates_plugin_tables_after_core(tmp_path, clean):
    root = _plugin(tmp_path, "gs1", f'''
        def register(reg):
            reg.schema({CTAS!r})
    ''')
    res = _load(root)
    assert res["gs1"].state == "loaded", res["gs1"].reason
    assert tracker.PLUGIN_SCHEMA == [("gs1", CTAS)]
    # issue_task 는 _migrate 가 만드는 뷰다 — 플러그인 SQL 이 핵심 뒤에 돌 때만 CTAS 가 선다.
    conn = tracker.connect(str(tmp_path / "fresh.db"))
    try:
        assert [r[1] for r in conn.execute("PRAGMA table_info(gtest)")] == ["id"]
    finally:
        conn.close()


def test_schema_slot_rejects_table_name_clash_with_core(tmp_path, clean):
    root = _plugin(tmp_path, "gs1", '''
        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS issue (id INTEGER PRIMARY KEY, x TEXT);")
    ''')
    _plugin(tmp_path, "gs2", '''
        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS gmine (id INTEGER);")
    ''')
    _plugin(tmp_path, "gs3", '''
        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS gmine (id INTEGER, y TEXT);")
    ''')
    res = _load(root)
    assert res["gs1"].state == "failed" and "issue" in res["gs1"].reason
    assert res["gs2"].state == "loaded", res["gs2"].reason
    # 먼저 실린 플러그인 표와 겹쳐도 IF NOT EXISTS 가 조용히 건너뛰므로 거절한다.
    assert res["gs3"].state == "failed" and "gmine" in res["gs3"].reason
    assert [p for p, _sql in tracker.PLUGIN_SCHEMA] == ["gs2"]


@pytest.mark.parametrize("sql", [
    "CREATE TABLE gx (a TEXT);",
    "CREATE TABLE IF NOT EXISTS gx (a TEXT); CREATE INDEX gx_a ON gx(a);",
    "CREATE TABLE IF NOT EXISTS gx (a TEXT); INSERT INTO gx(a) VALUES ('씨앗');",
])
def test_schema_slot_rejects_sql_that_cannot_run_twice(tmp_path, clean, sql):
    """`connect` 는 연결마다 플러그인 SQL 을 다시 돈다 — 두 번 못 도는 SQL 은 그 플러그인만 끈다."""
    root = _plugin(tmp_path, "gs1", f'''
        def register(reg):
            reg.schema({sql!r})
    ''')
    res = _load(root)
    assert res["gs1"].state == "failed", res["gs1"].reason
    assert "두 번" in res["gs1"].reason or "다시 돌리면" in res["gs1"].reason
    assert tracker.PLUGIN_SCHEMA == []
    db = str(tmp_path / "twice.db")
    for _ in range(2):                          # 핵심 connect 는 그대로 된다(두 번째 연결까지)
        tracker.connect(db).close()


def test_plugin_tables_survive_when_plugin_off(tmp_path, clean, monkeypatch):
    root = _plugin(tmp_path, "gs1", '''
        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS gkeep (k TEXT);")
    ''')
    assert _load(root)["gs1"].state == "loaded"
    db = str(tmp_path / "keep.db")
    conn = tracker.connect(db)
    conn.execute("INSERT INTO gkeep(k) VALUES ('남는다')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [])       # 플러그인을 끈 콘솔
    conn = tracker.connect(db)
    try:
        assert [r[0] for r in conn.execute("SELECT k FROM gkeep")] == ["남는다"]
    finally:
        conn.close()


def test_issue_delete_runs_plugin_hooks_before_issue_row(tmp_path, clean):
    root = _plugin(tmp_path, "gs4", '''
        SEEN = []

        def _gone(conn, iid):
            row = conn.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()
            SEEN.append(row[0] if row else None)
            conn.execute("DELETE FROM gnote WHERE issue_id=?", (iid,))

        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS gnote (issue_id INTEGER, txt TEXT);",
                       on_issue_delete=_gone)
    ''')
    assert _load(root)["gs4"].state == "loaded"
    conn = tracker.connect(str(tmp_path / "del.db"))
    try:
        iid = tracker.create(conn, "지울 이슈", size="S")
        keep = tracker.create(conn, "남길 이슈", size="S")
        conn.executemany("INSERT INTO gnote(issue_id, txt) VALUES (?, ?)",
                         [(iid, "a"), (keep, "b")])
        conn.commit()
        assert tracker.delete(conn, iid) is True
        assert sys.modules["wdplugin_gs4"].SEEN == ["지울 이슈"]    # 훅 때 이슈 행이 아직 있다
        assert [r[0] for r in conn.execute("SELECT issue_id FROM gnote")] == [keep]
        assert tracker.get(conn, iid) is None
    finally:
        conn.close()


def test_schema_headless_loads_in_separate_process(tmp_path):
    root = _plugin(tmp_path, "zz", '''
        def register(reg):
            reg.schema("CREATE TABLE IF NOT EXISTS gzz (a TEXT);")
    ''')
    out = _child(tmp_path, root, "zz", textwrap.dedent('''
        import plugin_registry, tracker
        print(plugin_registry.load_headless(("schema",)))
        c = tracker.connect()
        print([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name='gzz'")])
    '''))
    assert out.splitlines() == ["[('zz', 'schema')]", "['gzz']"]


SPEC = 'defaults.Spec("gs6.mode", "ui", "가짜 모드", "가짜 설명", "select", (("a", "에이"), ("b", "비")), "a", None)'


def test_setting_slot_appends_specs_without_key_clash(tmp_path, clean):
    core = defaults.keys()
    root = _plugin(tmp_path, "gs6", f'''
        import defaults

        def register(reg):
            reg.setting({SPEC})
    ''')
    _plugin(tmp_path, "gs6b", '''
        import defaults

        def register(reg):
            reg.setting(defaults.Spec("merge.auto", "ui", "겹침", "", "bool", (), "1",
                                      lambda r: r == "1"))
    ''')
    res = _load(root)
    assert res["gs6"].state == "loaded", res["gs6"].reason
    assert res["gs6b"].state == "failed" and "merge.auto" in res["gs6b"].reason
    assert defaults.keys() == core + ("gs6.mode",)
    assert defaults.keys("ui")[-1] == "gs6.mode"
    conn = tracker.connect()
    try:
        assert defaults.get(conn, "gs6.mode") == "a"
    finally:
        conn.close()
    html = settings_page.render_page("T")
    assert 'name="gs6_mode"' in html and "가짜 모드" in html
    # 핵심 칸 뒤에 선다(같은 그룹 「화면·동작」 안에서 merge.auto 뒤).
    assert html.index('name="merge_auto"') < html.index('name="gs6_mode"')


def test_setting_slot_adds_plugin_group_after_core(tmp_path, clean):
    core_groups = defaults.GROUPS
    root = _plugin(tmp_path, "gs7", '''
        import defaults

        def register(reg):
            reg.setting(defaults.Spec("gs7.x", "gs7", "가짜 칸", "", "bool", (), "0",
                                      lambda r: r == "1"), group=("gs7", "가짜 그룹"))
    ''')
    _plugin(tmp_path, "gs7b", '''
        import defaults

        def register(reg):
            reg.setting(defaults.Spec("gs7b.x", "nope", "그룹 없음", "", "bool", (), "0",
                                      lambda r: r == "1"))
    ''')
    _plugin(tmp_path, "gs7c", '''
        import defaults

        def register(reg):
            reg.setting(defaults.Spec("gs7c.x", "ui", "모르는 꼴", "", "slider", (), "0", None))
    ''')
    res = _load(root)
    assert res["gs7"].state == "loaded", res["gs7"].reason
    assert res["gs7b"].state == "failed" and "nope" in res["gs7b"].reason
    assert res["gs7c"].state == "failed" and "slider" in res["gs7c"].reason
    assert defaults.GROUPS == core_groups + (("gs7", "가짜 그룹"),)
    assert defaults.keys("gs7") == ("gs7.x",)
    html = settings_page.render_page("T")
    assert html.index("이슈 정리") < html.index("가짜 그룹")


def test_fragment_results_returns_values_and_isolates_failure(capsys):
    assert {"issue.chat_card"} <= set(plugin_registry.FRAGMENT_SLOTS)
    plugin_registry.FRAGMENTS["issue.chat_card"][:] = [
        ("a", lambda token, iid: (f"<i>{token}{iid}</i>", "")),
        ("b", lambda token, iid: 1 / 0),
        ("c", lambda token, iid: ("", "채팅 전달 0")),
    ]
    assert plugin_registry.fragment_results("issue.chat_card", token="T", iid=3) == [
        ("<i>T3</i>", ""), ("", "채팅 전달 0")]
    assert "조각 실패: b issue.chat_card" in capsys.readouterr().err


def _detail(iid):
    from helpers import LiveConsole
    with LiveConsole() as lc:
        status, body = lc.get(f"/issues/{iid}")
    assert status == 200
    i = body.find('class="card emptycards"')
    if i < 0:
        return body, ""
    depth = 0
    for m in re.finditer(r"<details\b|</details>", body[i:]):
        depth += 1 if m.group() != "</details>" else -1
        if depth == 0:
            return body, body[i:i + m.end()]
    raise AssertionError("빈 카드 묶음의 <details> 가 닫히지 않는다")


def test_issue_detail_without_chat_fragment_renders_no_card():
    """조각(`issue.chat_card`)이 없는 이슈 상세에는 채팅 카드도, 빈 카드 묶음의 「채팅 전달 0」도
    없다(google 을 끈 설치). 대조로 조각을 두면 빈 카드 이름은 묶음으로, 빈 이름은 제자리로 간다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "조각 없는 상세", size="M")
        conn.commit()
    finally:
        conn.close()
    plugin_registry.FRAGMENTS["issue.chat_card"][:] = []
    body, fold = _detail(iid)
    assert "채팅 전달 0" not in body and "gc-chat-card" not in body
    assert fold.startswith('class="card emptycards"') and "첨부 0 · 선행 없음 — 펼쳐서 추가" in fold

    plugin_registry.FRAGMENTS["issue.chat_card"][:] = [
        ("gs", lambda token, iid: (f'<div class="card gc-chat-card">빈 {iid}</div>', "채팅 전달 0"))]
    body, fold = _detail(iid)
    assert "첨부 0 · 채팅 전달 0 · 선행 없음" in fold and f"gc-chat-card\">빈 {iid}" in fold

    plugin_registry.FRAGMENTS["issue.chat_card"][:] = [
        ("gs", lambda token, iid: ('<div class="card gc-chat-card">찬 카드</div>', ""))]
    body, fold = _detail(iid)
    assert "gc-chat-card" in body and "gc-chat-card" not in fold and "채팅 전달 0" not in body


def test_issue_chat_piece_defaults_to_empty_and_loads_lazily(tmp_path, monkeypatch, capsys):
    assert "issue_chat" in prompt_pieces.SLOTS
    monkeypatch.setattr(prompt_pieces, "PIECES", {})
    assert prompt_pieces.issue_chat(7) == ""
    prompt_pieces.PIECES["issue_chat"] = lambda iid: 1 / 0
    assert prompt_pieces.issue_chat(7) == ""
    assert "issue_chat" in capsys.readouterr().err
    root = _plugin(tmp_path, "zz", '''
        def register(reg):
            reg.prompt_piece("issue_chat", lambda iid: f"채팅 줄 {iid}")
    ''')
    out = _child(tmp_path, root, "zz", "import prompt_pieces;print(prompt_pieces.issue_chat(7))")
    assert out == "채팅 줄 7"


# ── Task 2: 화면 쪽 자리 — 전 화면 스크립트, GET 응답 머리, 콘솔 문맥 ─────────────────────

def _console_load(root, monkeypatch, context=None):
    """콘솔 표의 사본에 root 아래 전부를 싣는다(진짜 표를 더럽히지 않는다). {이름: Result}."""
    import console
    import routes
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    res = plugin_registry.load_all(plugin_registry.Host(
        route=console._plugin_route,
        tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
        check_menu=lambda items: None, add_menu=lambda items: None, context=context or {}),
        plugins_dir=str(root), env={}, configured=None)
    return {r.name: r for r in res}


@pytest.fixture
def scripts(monkeypatch, clean):
    """전 화면 스크립트 목록과 자산 표를 사본으로 바꿔 진짜 셸을 더럽히지 않는다."""
    import ui
    monkeypatch.setattr(ui, "PAGE_SCRIPT_URLS", [])
    monkeypatch.setattr(ui, "_ASSETS", dict(ui._ASSETS))
    yield ui
    for n in ("gp1", "gp2", "gp3", "gh1", "gc1"):
        sys.modules.pop(f"wdplugin_{n}", None)


def _raw(lc, path, headers=None):
    """(상태, 머리 dict — 이름 소문자, 바이트 본문)."""
    import http.client
    import urllib.parse
    conn = http.client.HTTPConnection("127.0.0.1", urllib.parse.urlparse(lc.base).port, timeout=30)
    try:
        conn.request("GET", path, headers=headers or {})
        r = conn.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        conn.close()


def test_page_script_slot_is_included_on_every_screen(tmp_path, scripts):
    import hashlib

    from helpers import LiveConsole
    ui = scripts
    root = _plugin(tmp_path, "gp1", '''
        def register(reg):
            reg.page_script("x.js")
    ''')
    js = "window.__gp1 = (window.__gp1 || 0) + 1;\n"
    (root / "gp1" / "web").mkdir()
    (root / "gp1" / "web" / "x.js").write_text(js, encoding="utf-8")
    res = _load(root)
    assert res["gp1"].state == "loaded", res["gp1"].reason
    name = f"gp1-x.{hashlib.sha256(js.encode()).hexdigest()[:12]}.js"
    assert ui.PAGE_SCRIPT_URLS == [f"/assets/{name}"]
    tail = f'<script src="{ui.SHELL_JS_URL}"></script><script src="/assets/{name}"></script>'
    with LiveConsole() as lc:
        for path in ("/issues", "/settings", "/issues?chrome=0"):
            status, html = lc.get(path)
            assert status == 200, path
            assert tail in html, path       # 셸 스크립트 바로 뒤, 크롬 유무와 상관없이
        status, hdrs, body = _raw(lc, f"/assets/{name}")
    assert status == 200 and body == js.encode()
    assert hdrs["content-type"].startswith("text/javascript")


def test_page_script_missing_file_disables_plugin(tmp_path, scripts):
    ui = scripts
    root = _plugin(tmp_path, "gp2", '''
        def register(reg):
            reg.page_script("nope.js")
    ''')
    _plugin(tmp_path, "gp3", '''
        def register(reg):
            reg.page_script("../x.js")
    ''')
    res = _load(root)
    assert res["gp2"].state == "failed" and "nope.js" in res["gp2"].reason
    assert res["gp3"].state == "failed" and "../x.js" in res["gp3"].reason
    assert ui.PAGE_SCRIPT_URLS == []


_HDR_PLUGIN = '''
CSP = "default-src 'none'; style-src 'unsafe-inline'"


def rep(path, q, token=""):
    return 200, b"<p>rep</p>", "text/html; charset=utf-8", (
        ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", CSP))


def plain(path, q, token=""):
    return 200, b"<p>plain</p>", "text/html; charset=utf-8"


def register(reg):
    reg.get("/gh1/rep", rep)
    reg.get("/gh1/plain", plain)
'''


def test_plugin_get_fourth_slot_sets_response_headers(tmp_path, scripts, monkeypatch):
    from helpers import LiveConsole
    root = _plugin(tmp_path, "gh1", _HDR_PLUGIN)
    res = _console_load(root, monkeypatch)
    assert res["gh1"].state == "loaded", res["gh1"].reason
    with LiveConsole() as lc:
        s1, h1, b1 = _raw(lc, "/gh1/rep")
        s2, h2, b2 = _raw(lc, "/gh1/plain")
    assert (s1, b1) == (200, b"<p>rep</p>")
    assert h1["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'"
    assert h1["x-content-type-options"] == "nosniff"
    assert (s2, b2) == (200, b"<p>plain</p>")
    assert h2["x-content-type-options"] == "nosniff"      # 셋 칸 응답은 지금과 같다
    assert "content-security-policy" not in h2


_CTX_PLUGIN = '''
import plugin_registry


def ctx(path, q, token=""):
    c = plugin_registry.CONSOLE_CTX
    body = "|".join([c["greet"](), repr(sorted(c))])
    return 200, body, "text/plain; charset=utf-8"


def register(reg):
    reg.get("/gc1/ctx", ctx)
'''


def test_console_context_is_empty_and_the_seam_still_carries_values(tmp_path, scripts, monkeypatch):
    """콘솔이 넘기는 문맥 키는 없다(#2348 판 4 — 읽던 오늘 화면이 걷혔다). 이음매(`Host(context=…)`)는
    남아 있어, 플러그인이 콘솔 값을 받아야 하면 키를 더하는 것만으로 닿는다."""
    import console
    from helpers import LiveConsole
    assert plugin_registry.CONSOLE_CTX == {}
    root = _plugin(tmp_path, "gc1", _CTX_PLUGIN)
    monkeypatch.setattr(plugin_registry, "CONSOLE_CTX", {})        # 이 시험이 더한 키가 남지 않게
    res = _console_load(root, monkeypatch, context={"greet": lambda: "안녕"})
    assert res["gc1"].state == "loaded", res["gc1"].reason
    with LiveConsole() as lc:
        s, _h, body = _raw(lc, "/gc1/ctx")
    assert s == 200 and body.decode() == "안녕|['greet']"


def test_plugins_load_without_retired_slots(tmp_path):
    """오늘 화면만 부르던 조각 자리 둘(`home.tile`·`now.tiles`)은 걷었다 — 이 저장소의 프로젝트 플러그인
    (google·edgesquare)을 실제로 싣고 오류가 0 이다. 자리를 걷고 그 자리를 등록하던 줄을 남기면
    `reg.fragment` 가 `ValueError` 를 던져 플러그인 통째가 꺼진다.

    발행 트리는 프로젝트 플러그인(`pubgate.PROJECT_PLUGINS`)을 빼므로 트리에 있는 것만 싣고 기대한다(#2402)."""
    assert "home.tile" not in plugin_registry.FRAGMENT_SLOTS
    assert "now.tiles" not in plugin_registry.FRAGMENT_SLOTS
    names = tuple(n for n in ("google", "edgesquare") if os.path.isdir(os.path.join(WD, "plugins", n)))
    assert "google" in names                                    # 핵심 플러그인은 발행 트리에도 있다
    code = ("import json,console\n"
            "print(json.dumps({r.name: [r.state, r.reason] for r in console.PLUGINS\n"
            f"                  if r.name in {names!r}}}))")
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    env.update(HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"), WATCHDOG_PLUGINS=",".join(names))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         timeout=120, cwd=WD, env=env)
    assert out.returncode == 0, out.stderr
    import json
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert {n: v[0] for n, v in got.items()} == {n: "loaded" for n in names}, got


# ── 이사 커밋 3(오늘·비서·브리핑) 뒤의 핵심 ─────────────────────────────────────

# google 층 열셋(판 G 이사 커밋 셋이 plugins/google/ 로 옮겼다). 핵심 최상위는 이 이름을 import 하지 않는다.
GOOGLE_MODULES = ("chat", "chat_ui", "calendar_page", "calsync", "cal_grid", "cal_source",
                  "briefing", "briefing_paths", "assist", "mail_drafts",
                  "weekly_report", "report", "google_gapi")


def test_core_does_not_import_google():
    """grep 그물 — 최상위 `*.py` 에 열셋의 import 가 0줄이고, 그 파일도 최상위에 없다. 층 경계 그물
    (`test_layer_boundary`)은 지도에 적힌 이름만 재는데, 이사가 끝나 지도에서 지운 이름을 핵심이 다시
    부르면 그 그물은 「모르는 이름 = 핵심」으로 읽고 지나간다."""
    pat = re.compile(r"^\s*(?:import|from)\s+(%s)\b" % "|".join(GOOGLE_MODULES))
    hits = []
    for name in sorted(os.listdir(WD)):
        if not name.endswith(".py") or name == "conftest.py":
            continue
        with open(os.path.join(WD, name), encoding="utf-8") as f:
            hits += [f"{name}:{n}: {line.strip()}" for n, line in enumerate(f, 1) if pat.match(line)]
    assert hits == [], hits
    assert not [m for m in GOOGLE_MODULES if os.path.exists(os.path.join(WD, m + ".py"))]
    with open(os.path.join(WD, "conftest.py"), encoding="utf-8") as f:
        assert not [line for line in f if pat.match(line)]


def test_catalog_has_core_jobs_when_only_core(tmp_path):
    """플러그인이 하나도 없는 설치(배치 timer 의 길) — 카탈로그는 핵심 넷(보류 재고는 이슈 #1325),
    실행기 둘·게이트 둘·발사 후 하나다. google 잡 다섯은 플러그인이 넣는다(`plugins/google/gjobs.py`)."""
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_PLUGINS="", WATCHDOG_PLUGIN_PATH="")
    code = ("import batch,json;batch._ensure_plugin_jobs();"
            "print(json.dumps([sorted(batch.CATALOG), sorted(batch.RUNNERS),"
            " sorted(batch.GATES), sorted(batch.AFTER_LAUNCH)]))")
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "플러그인 잡 적재 실패" not in p.stderr
    import json
    catalog, runners, gates, after = json.loads(p.stdout.strip().splitlines()[-1])
    assert catalog == ["cut-gate-effect", "dispose-digest", "dispose-sample", "hold-review", "issue-steward", "issue-triage", "pan-wake",
                       "retention-measure", "secretary-renew", "secretary-swap", "stale-sweep", "tmp-sweep", "usage-scan", "usage-share"]
    assert runners == ["dispose_digest", "dispose_sample", "hold_review", "issue_triage", "pan_wake",
                       "retention_measure", "secretary_renew", "secretary_swap", "stale_sweep", "tmp_sweep", "usage_scan", "usage_share"]
    assert gates == ["effect_every_4_weeks", "steward_has_work"]
    assert after == ["steward_open_lease"]
