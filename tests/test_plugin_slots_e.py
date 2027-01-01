# tests/test_plugin_slots_e.py
"""판 E 의 등록 자리 — 라우트 자리 넷(술어 POST, 행별 상한, POST 리다이렉트, GET 바이트).

회의록·메모 POST 는 표가 모르던 꼴이다. 라우트 골든의 회의록 행이 「동작 허용 목록 밖이면 토큰
검사 전에 404」, 「업로드만 2MB 상한」을 고정하므로, 플러그인이 같은 꼴을 낼 수 있는지 가짜
플러그인으로 잰다. 가짜 플러그인은 콘솔 표의 사본에 싣는다(진짜 표를 더럽히지 않는다)."""
import sys
import textwrap

import pytest

import console
import plugin_registry
import routes
from helpers import LiveConsole, sync_index

TOKEN = "slots-e-token"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}

FAKE = '''
import re

LIMIT = [4096]
_ACT = re.compile(r"/x1017/([0-9]+)/(rerun|delete)")


def act(path, form, token=""):
    m = _ACT.fullmatch(path)
    return 200, "<p>act " + m.group(1) + " " + m.group(2) + "</p>", None


def upload(path, form, token=""):
    return 302, "/x1017/9", "redirect"


def clip(path, q, token=""):
    return 200, b"RIFF\\x00\\x01wav", "audio/wav"


def register(reg):
    reg.post_match(lambda p: bool(_ACT.fullmatch(p)), act, label="/x1017/<id>/rerun",
                   max_bytes=lambda: LIMIT[0])
    reg.post("/x1017/upload", upload, max_bytes=2 * 1024 * 1024)
    reg.get("/x1017/clip", clip)
'''


@pytest.fixture
def tables(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    path = list(sys.path)
    yield
    sys.path[:] = path
    for k in [k for k in sys.modules if k.startswith("wdplugin_")]:
        if k[len("wdplugin_"):] in ("x1017", "aa", "bb", "cc"):
            del sys.modules[k]


def _load(tmp_path, plugins):
    root = tmp_path / "plugins"
    for name, body in plugins.items():
        d = root / name
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(textwrap.dedent(body), encoding="utf-8")
    res = plugin_registry.load_all(plugin_registry.Host(
        route=console._plugin_route,
        tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
        check_menu=lambda items: None, add_menu=lambda items: None),
        plugins_dir=str(root), env={}, configured=None)
    return {r.name: r for r in res}


@pytest.fixture
def fake(tmp_path, tables):
    res = _load(tmp_path, {"x1017": FAKE})
    assert res["x1017"].state == "loaded", res["x1017"].reason
    with LiveConsole() as lc:
        yield lc


def _ctype(h):
    return (h.get("content-type") or "").split(";")[0]


def test_post_match_route_404s_unmatched_path_before_token(fake):
    row = console.POST_ROUTES.resolve("POST", "/x1017/5/rerun")
    assert (row.kind, row.name, row.auth, row.body) == ("pred", "/x1017/<id>/rerun", "field", "form")
    # 술어 밖(끝 슬래시 변형, 모르는 동작)은 표가 모르는 주소 — 토큰이 없어도 404 다.
    for bad in ("/x1017/5/rerun/", "/x1017/5/share", "/x1017/x/rerun"):
        s, _h, _ = fake.request("POST", bad, FORM, b"")
        assert s == 404, bad
    s, _h, _ = fake.request("POST", "/x1017/5/rerun", FORM, b"token=wrong")
    assert s == 403
    s, h, body = fake.request("POST", "/x1017/5/delete", FORM, f"token={TOKEN}".encode())
    assert (s, _ctype(h)) == (200, "text/html") and "act 5 delete" in body


def test_post_row_max_bytes_sets_413_threshold(fake):
    assert console.post_max_bytes("/x1017/upload") == 2 * 1024 * 1024
    # 함수로 준 상한은 조회 시점에 읽는다.
    assert console.post_max_bytes("/x1017/7/rerun") == 4096
    sys.modules["wdplugin_x1017"].LIMIT[0] = 100
    assert console.post_max_bytes("/x1017/7/rerun") == 100
    s, h, _ = fake.request("POST", "/x1017/7/rerun", {**FORM, "Content-Length": "101"}, b"")
    assert (s, _ctype(h)) == (413, "text/html")
    # 술어 밖 경로는 콘솔 기본 상한이다.
    assert console.post_max_bytes("/x1017/7/rerun/") == console.MAX_POST_BYTES


def test_plugin_post_redirect_sends_location(fake):
    s, h, _ = fake.request("POST", "/x1017/upload", FORM, f"token={TOKEN}".encode())
    assert (s, h.get("location")) == (302, "/x1017/9")


def test_plugin_get_sends_bytes_body_as_is(fake):
    s, h, _ = fake.request("GET", "/x1017/clip", {}, b"")
    assert (s, _ctype(h)) == (200, "audio/wav")
    assert h.get("x-content-type-options") == "nosniff"
    s2, raw = _get_bytes(fake, "/x1017/clip")
    assert (s2, raw) == (200, b"RIFF\x00\x01wav")


def _get_bytes(lc, path):
    import http.client
    import urllib.parse
    conn = http.client.HTTPConnection("127.0.0.1", urllib.parse.urlparse(lc.base).port, timeout=30)
    try:
        conn.request("GET", path)
        r = conn.getresponse()
        return r.status, r.read()
    finally:
        conn.close()


OVER_A = '''
import re
def act(path, form, token=""):
    return 200, "a", None
def register(reg):
    reg.post_match(lambda p: bool(re.fullmatch(r"/ov/[0-9]+/(go|run)", p)), act, label="/ov/<id>/go")
'''
OVER_B = '''
import re
def act(path, form, token=""):
    return 200, "b", None
def register(reg):
    reg.post_match(lambda p: bool(re.fullmatch(r"/ov/[0-9]+/run", p)), act, label="/ov/<id>/run")
'''


def test_post_match_overlap_disables_plugin(tmp_path, tables):
    """두 플러그인의 술어가 같은 경로를 받으면 뒤 플러그인이 꺼진다 — 표본 주소가 둘 이상의
    술어에 맞는 표는 `resolve` 가 AmbiguousRoute 로 서므로 등록에서 거절한다."""
    res = _load(tmp_path, {"aa": OVER_A, "bb": OVER_B})
    assert res["aa"].state == "loaded"
    assert res["bb"].state == "failed" and "/ov/" in res["bb"].reason
    assert console.POST_ROUTES.resolve("POST", "/ov/1/run").name == "/ov/<id>/go"


def test_post_match_overlap_with_core_pred_disables_plugin(tmp_path, tables):
    res = _load(tmp_path, {"aa": '''
        def act(path, form, token=""):
            return 200, "a", None
        def register(reg):
            reg.post_match(lambda p: p.startswith("/issues/") and p.endswith("/report"), act,
                           label="/issues/<id>/report-x/report")
    '''})
    assert res["aa"].state == "failed"
    assert console.POST_ROUTES.resolve("POST", "/issues/1/report").name == "/issues/<id>/report"


def test_post_match_rejects_label_its_pred_refuses():
    reg = plugin_registry.Reg("x")
    fn = lambda path, form, token="": (200, "", None)   # noqa: E731
    with pytest.raises(ValueError, match="표본 주소"):
        reg.post_match(lambda p: p == "/y/1/go", fn, label="/y/<id>/run")
    with pytest.raises(ValueError, match="표본 주소"):
        reg.post_match(lambda p: True, fn, label="y/<id>/run")
    with pytest.raises(ValueError, match="술어가 함수"):
        reg.post_match("/y/<id>/go", fn, label="/y/<id>/go")
    reg.post_match(lambda p: p == "/y/1/go", fn, label="/y/<id>/go")
    page = reg.pages[-1]
    assert (page.method, page.kind, page.label) == ("POST", "pred", "/y/<id>/go")


# ── Task 2: 검색 출처, 회의록 점프 제공자, 백업 대상 자리 ────────────────────────────

SRC = '''
ROWS = [{"id": "s1", "title": "바늘 회의", "subject": "", "created": "2026-10-12"},
        {"id": "s2", "title": "다른 것", "subject": "", "created": "2026-10-11"}]
BODY = {"s1": "본문", "s2": "여기에 바늘이 있다"}


def register(reg):
    reg.search_source("가짜록", lambda: ROWS, BODY.get, "/fakerec")
'''


def test_search_source_slot_adds_kind_between_core_and_code(tmp_path, tables):
    import search
    res = _load(tmp_path, {"aa": SRC})
    assert res["aa"].state == "loaded", res["aa"].reason
    kinds = search.kinds()
    assert kinds.index("리포트") < kinds.index("가짜록") < kinds.index("코드")
    assert kinds[-1] == "코드"
    sync_index(["plugins"])           # 갈래는 본문 색인기가 들인다(이슈 #1382)
    out = search.search_all("바늘", code=False)
    assert list(out) == list(kinds)
    assert {h["href"] for h in out["가짜록"]} == {"/fakerec/s1", "/fakerec/s2"}
    # 출처 함수가 던지면 그 갈래의 원천만 실패로 남고, 직전에 들인 문서는 지우지 않는다(「없음」 과 「못
    # 봤음」 을 가른다 — 계획 결정 이력 7). 다른 원천은 그대로 돈다.
    plugin_registry.SEARCH_SOURCES["가짜록"] = ("aa", lambda: 1 / 0, BODY_GET, "/fakerec")
    res = sync_index(["plugins"])
    assert "ZeroDivisionError" in res["sources"]["plugins"]["error"]
    assert {h["href"] for h in search.search_all("바늘", code=False)["가짜록"]} == {"/fakerec/s1",
                                                                                  "/fakerec/s2"}


def BODY_GET(_id):
    return ""


def test_search_source_kind_clash_disables_plugin(tmp_path, tables):
    before = list(plugin_registry.SEARCH_SOURCES)     # 콘솔이 실은 진짜 출처(판 E Task 4 부터 회의록·메모)
    res = _load(tmp_path, {"aa": SRC, "bb": SRC,
                           "cc": SRC.replace('"가짜록"', '"이슈"')})
    assert res["aa"].state == "loaded"
    assert res["bb"].state == "failed" and "가짜록" in res["bb"].reason
    assert res["cc"].state == "failed" and "이슈" in res["cc"].reason
    assert list(plugin_registry.SEARCH_SOURCES) == before + ["가짜록"]
    reg = plugin_registry.Reg("x")
    reg.search_source("k", list, str, "/k")
    with pytest.raises(ValueError, match="겹친다"):
        reg.search_source("k", list, str, "/k2")
    with pytest.raises(ValueError, match="접두"):
        reg.search_source("k2", list, str, "/k2/")


def test_app_rec_provider_slot_requires_call():
    assert plugin_registry.PROVIDER_SLOTS["app_rec"] == ("call",)
    reg = plugin_registry.Reg("x")
    with pytest.raises(ValueError):
        reg.provider("app_rec", object())


def test_photo_provider_slots():
    assert plugin_registry.PROVIDER_SLOTS["app_photo"] == ("call",)
    assert plugin_registry.PROVIDER_SLOTS["photo_note"] == ("rows", "find", "put", "commit")
    reg = plugin_registry.Reg("x")
    for name in ("app_photo", "photo_note"):
        with pytest.raises(ValueError):
            reg.provider(name, object())


def test_meeting_jump_provider_slot_requires_find():
    assert plugin_registry.PROVIDER_SLOTS["meeting_jump"] == ("find",)
    reg = plugin_registry.Reg("x")
    with pytest.raises(ValueError, match="find"):
        reg.provider("meeting_jump", object())

    class P:
        def find(self, n):
            return ("제목", "회의록", f"/m/{n}")
    reg.provider("meeting_jump", P())
    assert reg.providers["meeting_jump"].find(3) == ("제목", "회의록", "/m/3")


BAK = '''
PATH = []


def register(reg):
    reg.backup("tree", "zzdocs", lambda: PATH[0])
'''


def test_backup_slot_adds_plugin_trees_to_sources(tmp_path, tables):
    import state_backup
    core = state_backup.sources()
    res = _load(tmp_path, {"aa": BAK})
    assert res["aa"].state == "loaded", res["aa"].reason
    mod = sys.modules["wdplugin_aa"]
    mod.PATH.append(str(tmp_path / "one"))
    got = state_backup.sources()
    assert got[:-1] == core
    assert got[-1] == ("tree", "zzdocs", str(tmp_path / "one"), ())
    mod.PATH[0] = str(tmp_path / "two")          # 경로는 부를 때 읽는다
    assert state_backup.sources()[-1][2] == str(tmp_path / "two")


def test_backup_headless_loads_in_separate_process(tmp_path):
    root = tmp_path / "ext"
    d = root / "zz"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(textwrap.dedent('''
        def register(reg):
            reg.backup("tree", "zzdocs", lambda: "/tmp/zz-backup-src")
    '''), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    import os
    import subprocess
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_PLUGINS="zz", WATCHDOG_PLUGIN_PATH=str(root), WATCHDOG_RELAY_SSH="")
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c",
                          "import json,state_backup;print(json.dumps(state_backup.sources()[-1]))"],
                         capture_output=True, text=True, timeout=60, cwd=wd, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == '["tree", "zzdocs", "/tmp/zz-backup-src", []]'


def test_backup_name_clash_is_rejected(tmp_path, tables):
    reg = plugin_registry.Reg("x")
    reg.backup("tree", "aa", lambda: "/a")
    with pytest.raises(ValueError, match="겹친다"):
        reg.backup("tree", "aa", lambda: "/b")
    for bad in (("db", "bb", lambda: "/b"), ("tree", "B-b", lambda: "/b"), ("tree", "bb", "/b")):
        with pytest.raises(ValueError, match="백업 대상은"):
            reg.backup(*bad)
    before = [n for _p, _k, n, _f in plugin_registry.BACKUPS]   # 콘솔이 실은 진짜 대상
    res = _load(tmp_path, {"aa": BAK, "bb": BAK})
    assert res["aa"].state == "loaded"
    assert res["bb"].state == "failed" and "zzdocs" in res["bb"].reason
    assert [n for _p, _k, n, _f in plugin_registry.BACKUPS] == before + ["zzdocs"]


def test_backup_name_clash_with_core_tree_is_rejected(tmp_path, tables):
    """플러그인 백업 이름이 핵심 트리 이름(`state_backup` 의 핵심 목록)과 같으면 스냅샷 안 디렉터리가
    겹친다 — 그 플러그인을 끈다. 핵심 이름은 `state_backup` 에서 읽는다(목록 두 벌 금지)."""
    import state_backup
    core = [n for _k, n, _p, _t in state_backup._core_sources()]
    assert core == [n for _k, n, _p, _t in state_backup.sources()][:len(core)]
    with pytest.raises(ValueError, match="핵심"):
        plugin_registry._backups_check([("tree", "reports", lambda: "/r")], [])
    res = _load(tmp_path, {"aa": BAK.replace('"zzdocs"', '"files"')})
    assert res["aa"].state == "failed" and "files" in res["aa"].reason


BROKEN = '''
raise ImportError("부러진 플러그인")
'''


def test_headless_records_enabled_plugins_that_failed(tmp_path, tables):
    """켰는데 못 실은 플러그인(던짐·못 찾음)은 `HEADLESS_FAILED` 에 (이름, 종류) 로 남는다. 안 켠
    플러그인은 남지 않는다 — 「일부러 끔」과 「켰는데 깨짐」을 백업이 가르는 근거다."""
    root = tmp_path / "plugins"
    for name, body in {"aa": BAK, "bb": BROKEN, "cc": BAK.replace("zzdocs", "zzcc")}.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.py").write_text(textwrap.dedent(body), encoding="utf-8")
    done = plugin_registry.load_headless(("backups",), env={"WATCHDOG_PLUGINS": "aa,bb,dd"},
                                         plugins_dir=str(root))
    assert done == [("aa", "backups")]
    failed = plugin_registry.HEADLESS_FAILED
    assert set(failed) == {("bb", "backups"), ("dd", "backups")}
    assert "부러진" in failed[("bb", "backups")] and "못 찾았다" in failed[("dd", "backups")]
    import state_backup
    assert set(state_backup.plugin_failures()) == {"bb", "dd"}


def test_headless_shadowed_plugin_counts_as_failed(tmp_path, tables, monkeypatch):
    """콘솔 밖에서도 가림 검사를 한다 — 옛 최상위 파일이 플러그인 모듈을 가리면 실패로 남는다."""
    root = tmp_path / "plugins"
    (root / "aa").mkdir(parents=True)
    (root / "aa" / "plugin.py").write_text(textwrap.dedent(BAK), encoding="utf-8")
    (root / "aa" / "zz1017mod.py").write_text("X = 1\n", encoding="utf-8")
    old = tmp_path / "old"
    old.mkdir()
    (old / "zz1017mod.py").write_text("X = 0\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(old))
    monkeypatch.delitem(sys.modules, "zz1017mod", raising=False)
    import zz1017mod  # noqa: F401 — 옛 최상위 파일이 먼저 실렸다
    done = plugin_registry.load_headless(("backups",), env={"WATCHDOG_PLUGINS": "aa"},
                                         plugins_dir=str(root))
    assert done == []
    assert "가린다" in plugin_registry.HEADLESS_FAILED[("aa", "backups")]
    sys.modules.pop("zz1017mod", None)


def test_judge_degradation_cries_for_failed_plugin_even_without_baseline():
    """켠 플러그인을 못 실은 밤은 기준선이 없어도 퇴화다 — 갓 깐 머신의 조용함과 다른 일이다."""
    import state_backup
    meta = {"sources": {}, "plugin_failed": {"meetings": "ImportError: x"}}
    why = state_backup._judge_degradation(meta, None)
    assert len(why) == 1 and "meetings" in why[0] and "ImportError" in why[0]
    assert state_backup._judge_degradation({"sources": {}}, None) == []


def _backup_child(tmp_path, plugins, enabled):
    """별도 프로세스로 `bin/backup-state --no-prune` 을 돌린다(임시 HOME·트래커 DB)."""
    import os
    import subprocess
    root = tmp_path / "ext"
    for name, body in plugins.items():
        (root / name).mkdir(parents=True)
        (root / name / "plugin.py").write_text(textwrap.dedent(body), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    src = tmp_path / "zzsrc"
    src.mkdir()
    (src / "a.md").write_text("본문", encoding="utf-8")
    env = dict(os.environ, HOME=str(home), WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_PLUGINS=enabled, WATCHDOG_PLUGIN_PATH=str(root), WATCHDOG_RELAY_SSH="")
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-c", "import tracker;tracker.connect().close()"],
                   check=True, cwd=wd, env=env, timeout=60)
    bk = tmp_path / "bk"
    out = subprocess.run([sys.executable, os.path.join(wd, "bin", "backup-state"),
                          "--dir", str(bk), "--no-prune"],
                         capture_output=True, text=True, timeout=120, cwd=wd, env=env)
    snaps = sorted(p for p in bk.iterdir() if p.is_dir()) if bk.is_dir() else []
    return out, snaps


GOOD_SRC = BAK.replace("lambda: PATH[0]", "lambda: __import__('os').path.join("
                       "__import__('os').path.dirname(__import__('os').environ['HOME']), 'zzsrc')")


def test_backup_state_is_loud_when_enabled_plugin_breaks(tmp_path):
    """켠 플러그인이 깨지면 나머지는 담되 퇴화로 1 을 낸다(정리 생략) — 조용한 초록 금지."""
    out, snaps = _backup_child(tmp_path, {"zz": BROKEN}, "zz")
    assert out.returncode == 1, (out.stdout, out.stderr)
    assert "퇴화" in out.stderr and "zz" in out.stderr
    assert len(snaps) == 1 and (snaps[0] / "tracker.db").exists()
    import json
    meta = json.loads((snaps[0] / "meta.json").read_text(encoding="utf-8"))
    assert "zz" in meta["plugin_failed"] and meta["degraded"]


def test_backup_state_healthy_plugin_is_green(tmp_path):
    out, snaps = _backup_child(tmp_path, {"zz": GOOD_SRC}, "zz")
    assert out.returncode == 0, (out.stdout, out.stderr)
    assert (snaps[0] / "zzdocs" / "a.md").exists()


def test_backup_state_disabled_plugin_is_quiet(tmp_path):
    """일부러 안 켠 플러그인(깨져 있어도)은 조용하다 — 그 트리도 없다."""
    out, snaps = _backup_child(tmp_path, {"zz": BROKEN, "yy": GOOD_SRC}, "")
    assert out.returncode == 0, (out.stdout, out.stderr)
    assert not (snaps[0] / "zzdocs").exists()
