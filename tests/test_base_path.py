"""팀 콘솔 P3(이슈 #1157) Task 1 R1 · Task 11 — 경로 접두 `config.BASE_PATH`: `ui.url(path)` 와 콘솔이 내는 모든 주소의 접두.

위쪽 셋은 `ui.url` 자체(Task 1), 아래는 Task 11 의 그물이다.
- 쪽 훑기(`test_pages_all_prefixed`) — 접두 `/watchdog` 의 콘솔에서 라우트 표의 GET 화면을 공유 토큰으로 렌더해, 주소 칸
  (`href`·`action`·`src`·`data-*` 주소 칸)과 3xx `Location` 이 접두를 품는지 센다. 쪽 안 스크립트의 주소 호출도 센다.
- 스크립트 그물(`test_js_uses_wd_base`·`test_python_embedded_js_uses_wd_base`) — 정규식. 접두 없는 **앱 경로**(비교·`back` 값)는
  리터럴 앞에 `/*app*/` 를 달아 밝힌다.
- 소스 그물(`test_python_sources_have_no_bare_root_address_attrs`·`test_no_address_built_at_import_time`) — AST. 렌더가 닿지 못하는
  길(오류 화면·POST 응답)과 import 때 굳은 접두를 소스에서 잰다.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import ui  # noqa: E402


def test_url_identity_when_empty(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert ui.url("/issues?x=1") == "/issues?x=1"
    assert ui.url("/") == "/"


def test_url_prefixes(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert ui.url("/issues?x=1") == "/watchdog/issues?x=1"


@pytest.mark.parametrize("bad", ["//evil", "https://x", "", "issues", "/\\evil", "/\\\\evil", "/a\tb", "/a\nb", "/a\rb",
                                 "/a\x00b", "/a\x7fb"])
def test_url_rejects_external(monkeypatch, bad):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    with pytest.raises(ValueError):
        ui.url(bad)


# ── 쪽 훑기: 팀 모드 접두에서 콘솔이 내는 모든 주소가 접두를 품는다 ─────────────────────────────────
import html as _html  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402
import re  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402

import console  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_route_characterization import FORM_CT, GET_PATHS, PK  # noqa: E402

BASE = "/watchdog"
TOKEN = "base-path-token"
# 주소 칸 — 값이 콘솔 안 경로(`/` 한 칸으로 시작)면 접두를 품어야 한다. `data:`·`#조각`·`?질의`·바깥 주소·상대 경로는 짚지 않는다.
_ATTR_RE = re.compile(r"""(?<![\w-])([a-z][\w:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
# 이름이 주소가 아닌 칸 — 값이 `/…` 로 시작해도 앱 경로 **값**(`back` 처럼 내보낼 때 접두가 붙는다)이거나 글일 뿐이다.
# 이름 허용 목록이 아니라 **불허 목록**이다: 새 `data-*` 주소 칸(lvsec·lvfull·hits…)이 목록에 없어 새던 일을 막는다.
NOT_ADDRESS_ATTRS = {"value", "placeholder", "title", "alt", "aria-label", "content", "data-tip", "data-back", "data-key",
                     "data-sid", "data-name", "data-dir", "data-path", "data-lvpath", "data-lvsig", "data-lvfp", "data-keep",
                     "data-panel", "data-recent", "data-after", "data-token", "data-hk", "data-slot", "data-pane", "data-field",
                     "data-subnav"}   # data-subnav: 서브탭 줄의 묶음 이름(`"/"` = 「지금」 묶음, 이슈 #1229) — 주소가 아니다
# 갱신 meta 의 `url=` 도 주소다.
_REFRESH_RE = re.compile(r"""http-equiv=["']?refresh["']?[^>]*content=["']\s*\d+\s*;\s*url=([^"']*)""", re.I)
# 쪽 안 스크립트(<script> 본문)에서 콘솔 경로 리터럴로 시작하는 호출·대입(서버가 풀어 넣은 접두 리터럴 `"/watchdog" +` 자체는 아니다)
JS_RAW_ADDR = re.compile(
    r"""(?:\bfetch\(\s*|\blocation(?:\.href)?\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\bwindow\.open\(\s*"""
    r"""|\.(?:action|href|src)\s*=\s*|\bgo\(\s*|\bhistory\.(?:push|replace)State\([^,]*,[^,]*,\s*)["'`]/(?!/|watchdog["'`]\s*\+)""")


def _bad_addr(v):
    v = _html.unescape(v).strip()
    if not v.startswith("/") or v.startswith("//"):
        return False
    if v.startswith(BASE + BASE + "/") or v == BASE + BASE:                 # 이중 접두
        return True
    return not (v == BASE or v.startswith(BASE + "/") or v.startswith(BASE + "?") or v.startswith(BASE + "#"))


def stray_addresses(doc):
    """HTML 한 장에서 접두를 못 품은 콘솔 경로 주소 목록 — (칸, 값)."""
    out = [(m.group(1).lower(), m.group(2) if m.group(2) is not None else m.group(3))
           for m in _ATTR_RE.finditer(doc) if m.group(1).lower() not in NOT_ADDRESS_ATTRS]
    out += [("refresh", m.group(1)) for m in _REFRESH_RE.finditer(doc)]
    bad = [(k, v) for k, v in out if _bad_addr(v)]
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", doc, re.S | re.I):
        bad += [("script", m.group(0)[max(0, x.start() - 20):x.end() + 40]) for x in JS_RAW_ADDR.finditer(m.group(1))]
    return bad


def _prefixed_console(monkeypatch, allow_git=False):
    """접두 `/watchdog` 콘솔을 띄우고 (콘솔, 이슈 번호, 토큰 헤더)를 낸다. 밖으로 나가는 길(자식 프로세스·남의 소켓)은
    막는다 — `allow_git` 면 `git`·`tar`·`rg` 만 허용(코드 화면의 스냅샷·찾기용)."""
    real_popen = subprocess.Popen
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(cmd, *a, **kw):
        if allow_git and isinstance(cmd, (list, tuple)) and cmd and os.path.basename(str(cmd[0])) in ("git", "tar", "rg"):
            return real_popen(cmd, *a, **kw)
        raise OSError(f"base path: 자식 프로세스 금지 {cmd!r}")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"base path: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "접두 이슈", body="본문 #1", state="doing", prio="high", tags="alpha", size="M")
        assert iid and tracker.project_create(conn, PK, "접두 프로젝트")
    finally:
        conn.close()
    return lc, iid, {"X-Watchdog-Token": TOKEN}


@pytest.fixture
def prefixed(monkeypatch):
    lc, iid, cookie = _prefixed_console(monkeypatch)
    with lc:
        yield lc, iid, cookie


def _page_paths(iid):
    css = sorted(n for n in ui._ASSETS if n.endswith(".css"))
    paths = [p.replace("{id}", str(iid)).replace("{pk}", PK).replace("{css}", css[0]) for p in GET_PATHS]
    for r in console.GET_ROUTES.routes():
        if r.kind == "exact":
            paths.append(r.pattern)
        elif r.kind == "prefix":
            paths.append(r.pattern + "x")
    seen, out = set(), []
    for p in paths:
        if p not in seen and not p.startswith(("/assets/", "/logout")) and p != "/favicon.ico":
            seen.add(p)
            out.append(p)
    return out


def test_pages_all_prefixed(prefixed):
    """라우트 표의 모든 GET 화면을 렌더해, 주소 칸이 모두 접두를 품는지 센다(200 의 본문, 3xx 의 Location)."""
    lc, iid, cookie = prefixed
    bad, seen_html, seen_redirect = [], 0, 0
    for path in _page_paths(iid):
        status, headers, body = lc.request("GET", path, cookie)
        if 300 <= status < 400:
            seen_redirect += 1
            loc = headers.get("location", "")
            if _bad_addr(loc):
                bad.append((path, "Location", loc))
        ctype = headers.get("content-type", "")
        if ctype.startswith("text/html"):
            seen_html += 1
            bad += [(path, k, v) for k, v in stray_addresses(body)]
    assert seen_html > 60 and seen_redirect > 3, (seen_html, seen_redirect)       # 훑기가 빈손이 아니다
    assert bad == [], f"접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


# ── 그물 둘: 스크립트 파일·소스 속 주소 ─────────────────────────────────────────────────────────────
import ast  # noqa: E402

WD_ROOT = pathlib.Path(__file__).resolve().parent.parent
# 콘솔이 받는 경로의 첫 마디(라우트 표는 술어 행이 많아 표에서 뽑지 못한다) — JS 가 이 마디로 시작하는 문자열을 만들면 접두가 앞에 서야 한다
CONSOLE_SEGS = ("api|issues|fragment|merge|sessions|projects|code|git|docs|infra|settings|notifications|inbox|batch|op|live|"
                "calendar|plan|roadmap|chat|assist|search|go|palette|pending|decisions|meetings|memos|memo|keys|recent|assets|"
                "db|o|work|claude-run|code-inbox|relay|verdict|confirm|briefing|nightly|docs-stale|ai|login|logout|auth|people|"
                "executors|dev|preview|manifest|favicon")
# 따옴표로 열린 문자열이 콘솔 경로로 시작한다
_JS_ADDR_LIT = re.compile(r"""(?<![\w$.\]\)])(['"`])/(?:%s)(?![\w-]*\.[a-z]{2,4}\b)(?=[/?#'"`\\]|$)""" % CONSOLE_SEGS)
# 그 문자열 바로 앞에 접두가 있다(`WDB +`·`WD_BASE +`·`(window.WD_BASE||'') +`·`%s`·서버가 풀어 넣은 `"/watchdog" +` — `ui.BasedJS`)
_PREFIXED = re.compile(r"""(?:WDB|WD_BASE|\bB|\bbase\(\)|\|\|\s*(['"])\1\)|(?P<q>['"])/watchdog(?P=q))\s*\+\s*$""")
# 주소를 곧장 쓰는 호출·대입에 콘솔 경로 리터럴이 바로 온다(이 그물은 앞 접두 검사와 별개로 더 엄하다)
_JS_DIRECT = re.compile(
    r"""(?:\bfetch\(\s*|\blocation(?:\.href)?\s*=\s*|\blocation\.(?:assign|replace)\(\s*|\.(?:action|href)\s*=\s*"""
    r"""|\bwindow\.open\(\s*|\bgo\(\s*)(['"`])/(?!/|watchdog['"`]\s*\+)""")
_JS_LIKE = re.compile(r"\bdocument\.|\bfunction\s*\(|addEventListener|=>")


def _blank(m):
    return re.sub(r"[^\n]", " ", m.group(0))               # 길이와 줄 수를 지켜 비운다(줄 번호·앞 글자 대조가 어긋나지 않게)


def _strip_js_comments(js):
    js = re.sub(r"/\*.*?\*/", _blank, js, flags=re.S)
    return re.sub(r"(?<![:\w'\"\\])//[^\n]*", _blank, js)


_APP_MARK = re.compile(r"/\*app\*/\s*$")


def stray_js_addresses(js):
    """JS 본문에서 접두 없이 만든 콘솔 주소 — (줄 번호, 줄). 앞에 `/*app*/` 를 단 리터럴은 **앱 경로**(접두 없는 값 — 비교·`back`
    값·표시 열쇠)라고 밝힌 것이라 건너뛴다."""
    raw, js = js, _strip_js_comments(js)
    bad = []
    for m in _JS_ADDR_LIT.finditer(js):
        before = js[max(0, m.start() - 40):m.start()]
        if _PREFIXED.search(before) or _APP_MARK.search(raw[max(0, m.start() - 12):m.start()]):
            continue
        bad.append((js.count("\n", 0, m.start()) + 1, js.splitlines()[js.count("\n", 0, m.start())].strip()[:120]))
    for m in _JS_DIRECT.finditer(js):
        bad.append((js.count("\n", 0, m.start()) + 1, js.splitlines()[js.count("\n", 0, m.start())].strip()[:120]))
    return sorted(set(bad))


def _js_files():
    out = sorted(WD_ROOT.glob("web/*.js"))
    out += sorted(WD_ROOT.glob("plugins/*/web/*.js"))
    return out


# ── 저장소·워크트리·인박스·세션이 있어야 뜨는 화면 ───────────────────────────────────────────────
# 위 쪽 훑기는 빈 DB 에서 렌더 가능한 쪽만 본다. 코드 화면·livediff·인박스 상세·세션 화면은 저장소와 항목이 있어야 뜨므로, 이미 그런
# 화면을 렌더하는 시험의 도구(`test_livediff.wt` — 저장소 하나와 워크트리 하나)를 가져다 쓴다.
from test_livediff import _fresh_memos, wt  # noqa: E402,F401  (fixture 로 쓴다 — `_fresh_memos` 는 autouse 메모 비우기)

import codeview  # noqa: E402
import inbox  # noqa: E402
import livediff  # noqa: E402


@pytest.fixture
def prefixed_rich(wt, monkeypatch, code_server_base):
    """`prefixed` + 저장소(`edge`)·워크트리(`feat-wt`)·인박스 항목 둘·세션 한 줄. 자식 프로세스는 `git`·`tar`·`rg` 만 허용한다."""
    repo, _work = wt                                          # 저장소는 막기 전에 만든다
    lc, iid, cookie = _prefixed_console(monkeypatch, allow_git=True)
    monkeypatch.setattr(codeview, "BLAME_CHUNK_LINES", 1)                    # 3줄짜리 파일도 구간 이동 줄이 선다
    monkeypatch.setattr(livediff, "TEXT_MAX_BYTES", 8)                       # 작은 파일도 「잘랐다」→ raw 링크가 선다
    conn = tracker.connect()
    try:
        for t in ("접두 생각 하나", "접두 생각 둘"):
            inbox.handle_new({"text": [t]})
        ideas = [r["id"] for r in tracker.list_ideas(conn)]
        conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin) VALUES (?,?,?,?,?,?)",
                     (iid, f"i{iid}", "aaaaaaaa-1111-4222-8333-444444444444", "2026-10-12T14:00:00", "aaaaaaaa", "launch"))
        conn.commit()
    finally:
        conn.close()
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    with lc:
        yield lc, iid, cookie, ideas, sha


def _rich_paths(iid, ideas, sha):
    # `/code` 첫 화면은 뺀다 — 개인 콘솔에만 서던 칸(`data-fetchpoll`·`data-seencounts`·`data-lfiles-q`)이 접두를 안 품는다.
    # 팀 모드(접두를 쓰던 유일한 꼴)에서는 그리지 않던 칸이라 이 훑기가 재지 않았다(이슈 #2294 판 B 에서 드러남).
    code = ["/code/edge", "/code/edge/main", "/code/edge/main/tree", "/code/edge/main/tree/src",
            "/code/edge/main/blob/src/a.py", "/code/edge/main/blob/doc/r.md", "/code/edge/main/blob/data/t.csv",
            "/code/edge/main/blob/img/logo.png", "/code/edge/main/blame/doc/r.md?from=2", "/code/edge/main/annot/doc/r.md",
            "/code/edge/main/log/src/a.py", "/code/edge/main/changes", "/code/edge/main/hits?q=return",
            "/code/edge/main?q=return", "/code/edge/main/trace/src/a.py", "/code/edge/main/pick/src/a.py",
            f"/code/edge/main/diff/src/a.py?a={sha}", f"/git/edge/{sha}", "/search?q=return&tab=text", "/search?q=a",
            "/search/hits?q=return", "/code-inbox/targets", "/code-inbox/status", "/code/edge/feat/blob/src/a.py",
            "/code/edge/feat/wtdiff/doc/r.md"]
    live = ["/live", "/live/feat-wt", "/live/feat-wt?view=wt", "/live/feat-wt/f/src/a.py", "/live/feat-wt/f/doc/r.md?view=wt",
            "/live/feat-wt/f/img/logo.png", "/live/feat-wt/v", "/live/feat-wt/s/src/a.py", "/live/feat-wt/raw/src/a.py"]
    rest = [f"/inbox/{i}" for i in ideas] + ["/inbox", "/sessions", "/sessions?s=aaaaaaaa", "/sessions/list",
                                             "/sessions/steps?s=aaaaaaaa", f"/issues/{iid}", f"/issues/{iid}/sessionchat",
                                             "/issues/flow", f"/issues/{iid}/panel"]
    return code + live + rest


def test_pages_prefixed_with_repo_worktree_inbox_and_session(prefixed_rich):
    """저장소·워크트리·인박스 항목·세션이 있어야 뜨는 화면(코드·livediff·인박스 상세·세션)도 같은 훑기 — 이전엔 여기가 새도 안 보였다."""
    lc, iid, cookie, ideas, sha = prefixed_rich
    bad, rendered, seen = [], 0, set()
    for path in _rich_paths(iid, ideas, sha):
        status, headers, body = lc.request("GET", path, cookie)
        if 300 <= status < 400 and _bad_addr(headers.get("location", "")):
            bad.append((path, "Location", headers["location"]))
        if headers.get("content-type", "").startswith("text/html") and status == 200:
            rendered += 1
            bad += [(path, k, v) for k, v in stray_addresses(body)]
        elif headers.get("content-type", "").startswith("application/json") and status == 200:
            bad += [(path, k, v) for k, v in stray_addresses(body.replace('\\"', '"').replace("\\/", "/"))]
        seen.add(path)
    assert rendered >= 25, rendered                                                  # 실제로 그려진 쪽이 충분하다
    assert bad == [], f"접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_js_uses_wd_base():
    """`web/*.js`(와 플러그인 `web/*.js`)가 콘솔 경로 리터럴로 주소를 만들면 앞에 `WD_BASE` 접두가 선다 — 정규식 그물.
    `fetch(`·`location.href=`·`.action=` 에 리터럴이 곧장 오는 것은 0 이고, 그 밖에 따옴표로 열린 문자열이 콘솔 경로 마디
    (`/api`·`/issues`·…)로 시작하면 바로 앞이 `WDB +` 꼴이어야 한다."""
    files = _js_files()
    assert len(files) > 25, files
    bad = []
    for f in files:
        # 인라인으로 싣는 파일은 원문이 개인 모드 글자 그대로라 접두가 없다 — 접두 쪽 글자(`ui.BasedJS.based`)를 잰다
        text = (getattr(ui, _BASED_WEB[f.name]).based(BASE) if f.name in _BASED_WEB and f.parent.name == "web"
                else f.read_text(encoding="utf-8"))
        bad += [(f.name, ln, line) for ln, line in stray_js_addresses(text)]
    assert bad == [], "접두 없는 스크립트 주소:\n" + "\n".join(map(repr, bad))


# 인라인으로 싣는 `web/*.js`(파일 이름 → `ui` 상수 이름)
_BASED_WEB = {"sessions.js": "SESSIONS_JS", "flow.js": "FLOW_JS", "sessionchat.js": "SESSIONCHAT_JS",
              "annot.js": "ANNOT_JS", "tray.js": "TRAY_JS"}


def _based_call_ancestor(node, parent):
    """`ui.BasedJS(...)` 호출이나 `_WEB_BASE_EDITS` 표 안에 든 노드인가 — 원문 조각이라 접두가 없는 게 맞다."""
    while node is not None:
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "BasedJS":
            return True
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_WEB_BASE_EDITS" for t in node.targets):
            return True
        node = parent.get(node)
    return False


def test_based_js_is_personal_bytes_and_prefixed_when_based(monkeypatch):
    """R28 — 인라인 스크립트(`ui.BasedJS`)는 개인 모드(접두 빔)에서 원문 글자 그대로이고 `WD_BASE` 참조가 없다. 접두가 서면 서버가
    접두를 글자에 풀어 넣고(`\"/watchdog\"`), 그 글에는 접두 없는 주소가 없다. 표의 조각이 원문에 한 번씩 있는지는 `based()` 가 잰다."""
    import calendar_page  # noqa: F401  (BasedJS 를 만드는 모듈을 모두 싣는다)
    import chat_ui  # noqa: F401
    import plan  # noqa: F401
    assert len(ui.BASED_REGISTRY) >= 8, len(ui.BASED_REGISTRY)
    for js in ui.BASED_REGISTRY:
        assert js.based("") == str(js) and "WD_BASE" not in js, js[:60]
        monkeypatch.setattr(config, "BASE_PATH", "")
        assert f"{js}" == str(js)                                                  # f-string 도 원문
        monkeypatch.setattr(config, "BASE_PATH", BASE)
        based = f"{js}"
        assert based != str(js) and "WD_BASE" not in based and '"/watchdog"' in based, js[:60]
        assert stray_js_addresses(based) == [], (js[:60], stray_js_addresses(based))
    with pytest.raises(ValueError):                                              # 원문을 고치고 표를 안 고친 날
        ui.BasedJS("var a = 1;", (("var b", "var c"),)).based(BASE)


def test_personal_page_inline_scripts_have_no_wd_base(monkeypatch):
    """개인 모드로 렌더한 화면은 인라인 스크립트에 `WD_BASE` 가 한 글자도 없다(R28) — 세션 목록 화면이 대표다."""
    import sessionlist as sl
    monkeypatch.setattr(config, "BASE_PATH", "")
    html = sl.render_page("tok", {})
    assert ui.SESSIONS_JS in html and "WD_BASE" not in html
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    based = sl.render_page("tok", {})
    assert "WDB + '/sessions/steps?s='" in based and ui.SESSIONS_JS not in based


def test_python_embedded_js_uses_wd_base():
    """파이썬 소스에 박힌 스크립트(`plan._JS`·`chat_ui`·`issue_file`…)도 같다 — 스크립트처럼 생긴 문자열 상수만 훑는다."""
    bad = []
    for f in _py_sources():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        parent = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        for node in ast.walk(tree):
            if _based_call_ancestor(node, parent):
                continue                                                          # `ui.BasedJS` 원문 — 접두 쪽 글자는 위 시험이 잰다
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _JS_LIKE.search(node.value):
                bad += [(str(f.relative_to(WD_ROOT)), node.lineno + ln - 1, line)
                        for ln, line in stray_js_addresses(node.value)]
    assert bad == [], "접두 없는 스크립트 주소:\n" + "\n".join(map(repr, bad))


def _py_sources():
    """콘솔의 파이썬 소스 — 시험·증적·diff-report·시안 생성기(`specs/`, 콘솔이 싣지 않는 정적 시안을 찍는 스크립트)는 뺀다."""
    out = []
    for f in sorted(WD_ROOT.rglob("*.py")):
        rel = f.relative_to(WD_ROOT).parts
        if rel[0] in ("tests", "evidence", "diff-report", "specs", "__pycache__") or "tests" in rel or "__pycache__" in rel:
            continue
        out.append(f)
    return out


# 주소 칸을 여는 글자 — `href="`·`action="`·`data-아무거나="`. `data-*` 는 이름 허용 목록이 아니다(새 주소 칸이 목록에 없어 새던 일).
_ATTR_OPEN = re.compile(r"""\b(href|action|src|formaction|poster|data-[\w-]+)=\\?["']""")
_UI_CALL = re.compile(r"\bui\.(?:addr|base|url)\(")           # 접두를 거치는 길 — 모듈의 `url()`(코드 화면 등)은 접두가 없다
_UI_CALL_IN_UI = re.compile(r"(?<![\w.])(?:addr|base|url)\(")
# 팀 서버 포털(`server/portal.py`, 이슈 #2294 판 B)은 `ui` 를 싣지 않는다 — 제 `href()` 가 서버 사이트의 접두
# (`server.conf.base_path`)를 붙인다. 접두가 실제로 붙는지는 `tests/test_server_portal.py` 가 렌더해서 잰다.
_SERVER_CALL = re.compile(r"(?<![\w.])href\(")
# 값이 바깥 주소거나 이미 접두가 붙은 채 들어오는 칸 — (칸 이름, 식 원문). 핵심 파일이 플러그인 파일을 가리키지 않도록 파일 이름은 안 적는다.
ADDR_EXPR_OK = {
    ("href", "NIGHTLY_BOT_BASE"),                                         # 팀 야간 봇 서버(바깥 주소)
    ("href", "esc(href)"),
    ("href", "abs_url"),                                                  # ui.esc_links — 글 속 `https?://` 절대 주소(이슈 #1498)
    ("href", "path_url"),                                                 # ui._esc_paths — `path_href` 가 접두까지 붙여 돌려준 경로 주소(이슈 #1638)
    ("href", "html.escape(g['key'])"),                                    # 리포트 묶음 안 상대 주소 — 묶음 속 정적 한 장(콘솔 화면이 아니라 접두를 붙이면 깨진다, 이슈 #1556)
    ("src", "src"),                                                       # 같은 묶음 안 상대 주소(이미지)
    ("href", "offsite_abs"),                                              # 사내 망 전용 링크 안내의 원래 주소(바깥 절대 주소, 이슈 #20105)
}
_DATA_ADDR_NAME = re.compile(r"url|href|frag|link", re.I)             # data-* 칸의 값 식 이름이 주소처럼 읽히면 접두를 요구한다


def _parts(node):
    """문자열 식을 (종류, 값) 조각 열로 편다 — 상수 조각 `("c", 글)`, 식 조각 `("e", 노드)`. `+` 로 이은 것도, f-string 도 한 열이다."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [("c", node.value)]
    if isinstance(node, ast.JoinedStr):
        out = []
        for v in node.values:
            out += _parts(v) if isinstance(v, ast.Constant) else [("e", v.value)]
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _parts(node.left) + _parts(node.right)
    return [("e", node)]


def stray_attr_sources(tree, fname):
    """AST 에서 접두 없이 주소를 내는 자리 — (줄, 칸, 종류, 값). 조각이 갈린 꼴(`'<form action="' + f"/inbox/…"`)도 본다.
    - 주소 칸이 열린 같은 상수 안에서 값이 `/`(`//` 아님)로 시작하면 `lit`.
    - 칸이 상수 끝에서 열리고 다음 조각이 `/` 로 시작하는 상수면 `split`.
    - 다음 조각이 식이면 `ui.addr(…)`·`ui.base()`·`ui.url(…)` 를 불러야 한다(`href`·`action`·`src`, 그리고 식 이름이 url·href·frag·link 로 읽히는 `data-*`)."""
    parent = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, (ast.JoinedStr, ast.Constant, ast.BinOp))):
            continue
        if isinstance(n, ast.BinOp) and not isinstance(n.op, ast.Add):
            continue
        if isinstance(n, ast.Constant) and not isinstance(n.value, str):
            continue
        up = parent.get(n)
        if isinstance(up, (ast.JoinedStr, ast.FormattedValue)) or (isinstance(up, ast.BinOp) and isinstance(up.op, ast.Add)):
            continue                                      # 뿌리 식만 — 안쪽 조각은 뿌리에서 함께 본다
        if _based_call_ancestor(n, parent):
            continue                                      # `ui.BasedJS` 원문·접두 표 — 스크립트 글이라 위 스크립트 그물이 본다
        ps = _parts(n)
        for i, (kind, val) in enumerate(ps):
            if kind != "c":
                continue
            for m in _ATTR_OPEN.finditer(val):
                name, rest = m.group(1), val[m.end():]
                if rest:
                    if rest.startswith("/") and not rest.startswith("//"):
                        out.append((n.lineno, name, "lit", rest[:30]))
                    continue
                if i + 1 >= len(ps):
                    continue
                nk, nv = ps[i + 1]
                if nk == "c":
                    if nv.startswith("/") and not nv.startswith("//"):
                        out.append((n.lineno, name, "split", nv[:30]))
                    continue
                src = ast.unparse(nv)
                if (_UI_CALL_IN_UI if fname == "ui.py" else _UI_CALL).search(src):
                    continue
                if fname.startswith("server/") and _SERVER_CALL.search(src):
                    continue                              # 서버 포털은 `ui` 를 못 싣는다 — 제 `href()` 가 서버 사이트 접두를 붙인다
                if name.startswith("data-") and not _DATA_ADDR_NAME.search(src):
                    continue
                if (name, src) in ADDR_EXPR_OK:
                    continue
                out.append((n.lineno, name, "expr", src[:70]))
    return out


def test_python_sources_have_no_unprefixed_address_attrs():
    """파이썬 소스의 문자열 식(상수·f-string·`+` 로 이은 것)에서 주소 칸이 접두 없이 나가는 자리가 0 — 렌더 시험이 닿지 못하는 길
    (오류 화면·POST 응답·저장소/세션/인박스가 있어야 뜨는 화면)까지 소스에서 잰다. 접두가 비면 `{ui.base()}` 가 빈 문자열이라
    개인 모드의 출력은 그대로다."""
    bad = []
    for f in _py_sources():
        rel = str(f.relative_to(WD_ROOT))
        bad += [(rel, *x) for x in stray_attr_sources(ast.parse(f.read_text(encoding="utf-8")), rel)]
    assert bad == [], f"접두 없는 주소 칸 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_attr_source_net_sees_split_and_unlisted_names():
    """그물 자체의 시험 — 갈린 상수·목록 밖 `data-*`·접두 없는 식을 잡고, 접두를 단 꼴은 통과시킨다."""
    def run(code, fname="x.py"):
        return stray_attr_sources(ast.parse(code), fname)
    assert run("x = '<form action=\"' + f\"/inbox/{i}/add\"") != []                     # 갈린 상수
    assert run("x = f'<div data-foo=\"/x\">'") != []                                    # 목록에 없는 data-*
    assert run("x = f'<a href=\"{ui.esc(url(k))}\">'") != []                            # 모듈의 url() 은 접두가 없다
    assert run("x = f'<a data-lvsec=\"{ui.esc(sec_url)}\">'") != []                     # 주소처럼 읽히는 식의 data-*
    assert run("x = f'<a href=\"{ui.base()}/x\" data-foo=\"{ui.addr(ui.esc(sec_url))}\">'") == []
    assert run("x = '<form action=\"' + f\"{ui.base()}/inbox/{i}/add\"") == []
    assert run("x = f'<a href=\"#f-{i}\" data-key=\"{key}\">'") == []


# ── 머리·자산·Location ───────────────────────────────────────────────────────────────────────────

def test_addr_prefixes_only_console_paths(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    assert ui.addr("/issues?x=1") == "/watchdog/issues?x=1" and ui.addr("/") == "/watchdog/"
    for same in ("https://github.com/x", "//evil", "/\\evil", "", "issues", "?q=1", "#a", "mailto:a@b", ":8100/p/x", None, 3):
        assert ui.addr(same) == same, same
    for ctl in ("/a\tb", "/search?q=a\nb"):                       # 제어 문자가 든 앱 경로는 접두가 비어도 거절(헤더 주입)
        with pytest.raises(ValueError):
            ui.addr(ctl)
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert ui.addr("/issues?x=1") == "/issues?x=1" and ui.base() == ""


def test_page_head_carries_base_only_when_prefixed(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    plain = ui.page("t", "<p>x</p>")
    assert "wd-base" not in plain and 'window.WD_BASE="' not in plain          # 개인 모드의 머리는 종전 글자 그대로
    assert 'href="/search"' in plain and 'src="/assets/' in plain
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    doc = ui.page("t", "<p>x</p>")
    assert '<meta name="wd-base" content="/watchdog">' in doc and '<script>window.WD_BASE="/watchdog";</script>' in doc
    assert doc.index("wd-base") < doc.index('<script src="/watchdog/assets/shell.')               # 셸 스크립트가 서기 전에 정해진다
    assert stray_addresses(doc) == [], stray_addresses(doc)
    assert 'window.WD_BASE="/watchdog";' in ui.mark_float()
    monkeypatch.setattr(config, "BASE_PATH", "")
    assert 'window.WD_BASE="' not in ui.mark_float()


def test_css_and_manifest_follow_base():
    assert ui.css_with_base("") == ui.CSS and "url(/assets/msr.woff2" in ui.CSS
    css = ui.css_with_base(BASE)
    assert "url(/watchdog/assets/msr.woff2" in css and "url(/assets/" not in css
    m = ui.manifest("")
    assert (m["id"], m["start_url"], m["scope"]) == ("/", "/", "/") and m["icons"][0]["src"] == ui.ICON_PNG_192
    m = ui.manifest(BASE)
    assert (m["id"], m["start_url"], m["scope"]) == ("/watchdog/",) * 3
    assert all(i["src"].startswith("/watchdog/assets/") for i in m["icons"])
    assert m["shortcuts"] and all(s["url"].startswith("/watchdog/") for s in m["shortcuts"])


def test_redirect_after_post_is_prefixed(prefixed):
    """쓰기 뒤 302/303 의 Location 도 접두를 품는다(`send_header` 한 자리)."""
    lc, iid, cookie = prefixed
    body = f"token={cookie['X-Watchdog-Token']}&state=hold&back=/issues".encode()
    status, h, _b = lc.request("POST", f"/issues/{iid}/state", {**cookie, "Content-Type": FORM_CT}, body)
    assert status in (302, 303) and h["location"].startswith(BASE + "/"), (status, h)     # 앱 경로(`back`)에 접두가 붙어 나간다
    assert h["location"] == BASE + "/issues", h["location"]


def test_ops_base_url_carries_the_prefix_when_site_says_so(tmp_path):
    """알림이 싣는 관제소 주소(`config.OPS_SVC_BASE`)는 site.toml `console.url` 그대로다 — 그 값이 접두를 품으면 알림 링크도 품는다."""
    import subprocess
    site = tmp_path / "site.toml"
    site.write_text('[console]\nurl = "https://team.example.org/watchdog"\nbase_path = "/watchdog"\n', encoding="utf-8")
    env = {**os.environ, "WATCHDOG_SITE": str(site), "WATCHDOG_TEST_SITE": str(site)}
    env.pop("WATCHDOG_OPS", None)
    out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import config; "
                          "print(config.OPS_SVC_BASE, config.BASE_PATH)" % str(WD_ROOT)],
                         capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    base_url, base_path = out.stdout.split()
    assert base_path == "/watchdog" and base_url.endswith(base_path)
    assert f"{base_url}/issues/7" == "https://team.example.org/watchdog/issues/7"


_ADDR_CALLS = {"base", "addr", "url", "frag", "toast", "collected", "nav", "subnav", "drawer", "page", "mark_float", "login_page",
               "message_page", "not_found_page", "base_head"}


def test_no_address_built_at_import_time():
    """모듈 수준(함수 밖)에서 접두를 읽는 `ui.base()`·`ui.addr()`·`ui.frag()` 류 호출이 0 — 접두를 import 때 굳히면 부를 때 읽는다는
    계약(`BASE_PATH` 를 시험이 갈아 끼운다)이 깨지고, 굳은 글자는 한 번 틀리면 프로세스가 죽을 때까지 간다. 내용주소 자산(CSS·manifest)만
    `config.BASE_PATH` 를 import 때 읽는 예외이고 `ui.css_with_base`·`ui.manifest` 로 따로 잰다."""
    bad = []
    for f in _py_sources():
        tree = ast.parse(f.read_text(encoding="utf-8"))

        def visit(node, infn):
            for ch in ast.iter_child_nodes(node):
                fn = infn or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                if not fn and isinstance(ch, ast.Call):
                    c = ch.func
                    if ((isinstance(c, ast.Attribute) and c.attr in _ADDR_CALLS and isinstance(c.value, ast.Name)
                         and c.value.id == "ui")
                            or (f.name == "ui.py" and isinstance(c, ast.Name) and c.id in _ADDR_CALLS)):
                        bad.append((str(f.relative_to(WD_ROOT)), ch.lineno))
                visit(ch, fn)
        visit(tree, False)
    assert bad == [], f"import 때 만든 주소: {bad}"


# ── 요청마다의 접두(이슈 #2294 판 F 작업 2) ──────────────────────────────────────────────────────

import hashlib  # noqa: E402
import threading  # noqa: E402

import tlsserve  # noqa: E402

from helpers import RELAY_PREFIX, relay_request as _relay  # noqa: E402,F401 — 옮겼다(이슈 #20059), 이름은 그대로


def _plain_console(monkeypatch):
    """접두 빈 콘솔 — `_prefixed_console` 와 같은 막이고 접두만 비운다."""
    lc, iid, cookie = _prefixed_console(monkeypatch)
    monkeypatch.setattr(config, "BASE_PATH", "")
    return lc, iid, cookie


# 접두가 빈 사내 화면의 바이트 지문 — 이 작업의 코드를 고치기 **전에** 같은 방법(`_golden_bytes`)으로 찍어 박았다.
# 찍은 때: HEAD fd984a0(작업 2 코드 변경 전), 같은 시험을 네 번 돌려 같은 값. 화면 머리·셸·메뉴를 일부러 고치는 날은 이 값도
# 새로 찍는다 — 그때는 접두 빈 출력이 **왜 바뀌는지**가 그 변경의 몫이다(이 작업은 바꾸지 않는다).
# `/settings` 는 판 F 작업 8 이 「사외 길」 카드를 더해 새로 찍었다(HEAD 514859e 에서 카드만 더한 것 — 설정 화면이 바뀐 날의 정당한 갱신).
# 작업 9 가 「알림 링크」 칸(`relay.links`)을 더해 `/settings` 만 다시 찍었다(HEAD ad8c8f6 에서 그 칸만 더한 것 — `/`·`/issues` 지문은 그대로).
# main(ec0c939, 이슈 #2417 — 메뉴의 「대화」→「세션」, 대화 탭 알림, shell.css·sheet.js)을 합치며 세 화면을 다시 찍었다. 합친 전후 HTML 을
# 견줘 차이가 그 #2417 몫뿐임을 확인했다(머지 큐 2215 게이트 red 수리).
# **지문은 발행본 꼴(머지 게이트 관제소 레인과 같은 플러그인 묶음 — 프로젝트 플러그인 끔)에서 찍는다**(머지 큐 2217 게이트 red 수리).
# 프로젝트 플러그인(edgesquare)이 켜지면 메뉴(DB)·바로가기·카드 문구가 더해져 지문이 갈린다 — 그 전 값들은 로컬 기본(찾은
# 플러그인 전부)에서 찍혀 게이트에서만 빨갰다. 두 꼴의 HTML 차이가 그 플러그인 기여물뿐임을 견줘 확인하고 발행본 꼴로 옮겨 찍었다.
# #20004(body 의 신선도 속성 `data-fresh-*`·결정 판 인라인 JS)·#20006·#20008·#20010(셸·keys 자산 해시)을 지나며 세 화면을 다시 찍었다
# (머지 큐 2224 게이트 red 수리). 036e153 골든 시점과 HTML 을 견줘 차이가 그 몫뿐임을 확인했다. 기동 id(`data-fresh-boot`)는
# 프로세스마다 달라 지문에서 비운다.
# #20011(고정 시트·고정 구획 정렬 손잡이 — 셸 CSS·JS 해시, swipe·sheet 의 손잡이 비켜 가기, 차례별 보기의 고정 단추와 pinsort
# 스크립트)을 main(9e437a2)에 합치며 세 화면을 다시 찍었다(머지 큐 2230 게이트 red 수리). 합치기 전 main 과 HTML 을 견줘 차이가
# 그 몫뿐이고 사외 접두가 0번임을 확인했다.
# #20011 판 2(지금 화면 맨 위 고정 자리 `/now/pins` 빈 div, now.js·next.js 다시 받기 조각에 `.nw-pin`·그 주석)가 `/` 만 다시 찍었다.
# 바꾸기 전 HTML 이 옛 지문(5a8cd3…)과 같고, 전후 차이가 그 자리·두 스크립트 줄뿐임을 견줘 확인했다.
# 판 2 머지 전 리뷰 반영(빈 고정 자리 뒤 절의 맨 위 간격 규칙 — shell.css, sheet.js 주석)이 세 화면을 다시 찍었다. 바꾸기 전
# HTML 이 앞 지문과 같고, 차이가 shell·sheet 자산 해시 두 줄뿐임을 견줘 확인했다.
# #20007 판 3 작업 1(거르기 칸 공용 꼴 `.fbox` — shell.css, keys.js `focusFind` 의 `data-wd-nokey` 건너뛰기)이 세 화면을 다시 찍었다.
# 바꾸기 전 HTML 이 앞 지문과 같고, 차이가 shell·keys 자산 해시 두 줄뿐임을 견줘 확인했다.
# #20007 판 3 작업 2·3(칩 그리는 함수 둘 — 나눔 단추에 check·data-keepq, 이슈 세 보기 거르기 칸을 공용 `ui.filter_box` 로,
# 0건 줄을 `ui.filter_zero` 로, 쪽 끝 인라인에 web/filterbox.js 를 issuefind.js 앞에)이 세 화면을 다시 찍었다. 작업 1 커밋(a71fb1a)의
# HTML 이 앞 지문과 같고, 차이가 shell 자산 해시·나눔 단추 줄·거르기 칸·0건 줄·인라인 두 스크립트뿐임을 견줘 확인했다.
# #20007 판 3 작업 7(검색 창이 거르기 칸 글로 열림 — searchwin.js, 키 바탕 Esc 정리 — kbdbase.js: 셸 자산 해시)과 이슈 칠하기
# 자리(차례별 행 `.wf-t` 의 data-wd-name, issuefind.js `names`)가 세 화면을 다시 찍었다. 작업 5 커밋(6e4722f)과 지금 트리를 같은
# 자리(git 밖 사본)에서 찍어 견줘, 차이가 shell 자산 해시 한 줄·행의 data-wd-name·인라인 issuefind.js 의 names 뿐임을 확인했다.
# #20007 판 3 라이브 하네스 수리(칸 안 수 천 단위 쉼표 — 인라인 filterbox.js, 상태별 0건 줄 — 인라인 issuefind.js, 상세 시트가
# 먼저 먹은 Esc 를 비킴 — sheet.js 자산 해시)가 세 화면을 다시 찍었다. d436c5f 를 git 밖 사본에서 찍어 앞 지문과 같음을 보고,
# 지금 트리와 견줘 차이가 sheet 자산 해시 한 줄과 인라인 두 스크립트뿐임을 확인했다.
# 이어서 sheet.js 의 뒤로 가기(시트 칸 위에 쌓인 폰 검색 창 칸이 걷힌 것은 시트를 닫지 않음)가 세 화면을 다시 찍었다 — 0a22891
# 사본이 앞 지문과 같고, 차이가 sheet 자산 해시 한 줄뿐임을 견줘 확인했다.
# 판 3 머지 전 리뷰 반영(인라인 filterbox.js — 다시 붙일 때 빠진 칸 칠하기 버림·Shift+Enter 비킴, 인라인 issuefind.js 주석)이
# `/issues` 만 다시 찍었다 — 8846e25 사본이 앞 지문과 같고, 차이가 그 두 인라인 스크립트 줄뿐임을 견줘 확인했다.
# #20007 판 4 작업 1(네 목록의 거른 행 숨김·칸 감싸개 `.fbox-bar` — shell.css, 나눠 싣는 목록 엔진 `paged`·`eng.url` 글자 꼴 — 인라인
# filterbox.js)이 세 화면을 다시 찍었다 — 6d217bc 사본이 앞 지문과 같고, 차이가 shell 자산 해시 한 줄과 `/issues` 의 그 인라인
# 스크립트뿐임을 견줘 확인했다.
# #2406 웹 푸시 플러그인(발행본 꼴에 새로 듦 — 드로어 「바로가기」 머리와 「웹 푸시」 링크, 플러그인 스크립트 한 줄)이 세 화면을 다시
# 찍었다 — 1b05ed9 사본이 앞 지문과 같고, 차이가 그 두 조각뿐임을 견줘 확인했다(#20019 머지 게이트 수리).
# #20023(새 이슈 판 규칙을 `form.ni` 로 좁힘 — shell.css)이 세 화면을 다시 찍었다 — 6645b9b 사본이 앞 지문과 같고, 차이가 shell 자산
# 해시 한 줄뿐임을 견줘 확인했다(머지 큐 2247 게이트 red 수리 — main 이 c92d66f 부터 빨갰다).
# #2406 앱 되살리기 거두기와 밀린 기록(`webpush.js`)이 세 화면을 다시 찍었다 — 그 파일만 main 것으로 되돌리면 앞 지문과 같아, 차이가
# 플러그인 스크립트 자산 해시 한 줄뿐임을 확인했다(머지 큐 2253 게이트 red 수리).
# #20018 판 1(예약 — shell.css 와 셸 스크립트, `/` 인라인 next.js 의 예약 절 펼침, `/issues` 머리 요약의 「예약 0」)이 세 화면을 다시
# 찍었다 — main(4433610) 사본이 앞 지문과 같고, 차이가 셸 자산 해시 두 줄과 그 두 조각뿐임을 견줘 확인했다(머지 큐 2257 게이트 red 수리).
# #20020(권한 요청 화면 — shell.css)이 세 화면을 다시 찍었다 — 1521d0e 사본이 앞 지문과 같고, 차이가 shell 자산 해시 한 줄뿐임을 견줘
# 확인했다(#2406 수리 — main 이 5deea82 부터 빨갰다).
# #2428(상태 카드 — `webpush.js`)이 세 화면을 다시 찍었다 — main(40cce6c)에서 그 파일만 앞 커밋 것으로 되돌리면 앞 지문과 같아, 차이가
# 플러그인 스크립트 자산 해시 한 줄뿐임을 확인했다(머지 큐 2271 게이트 red 수리 — main 이 40cce6c 부터 빨갰다).
# #20027(행을 누르면 대화 — 인라인 flow.js·issuefind.js, 한 번 알림과 「칸 읽는 법」 글, shell.css 주석)이 세 화면을 다시 찍었다 — main(a369db7) 사본이
# 앞 지문과 같고, 차이가 shell 자산 해시 한 줄과 `/issues` 의 그 글·스크립트뿐임을 견줘 확인했다. #2428 지문 위에 한 번 더 찍었다(main f3c448a 를 합친 뒤).
# #20024(결정 답 「지금 보내기」 — shell.css·swipe.js 등 web 자산)가 세 화면을 다시 찍었다 — web/ 만 main(d420545) 것으로 되돌리면 앞 지문과
# 같음을 확인했다.
# #20028(저장소 화면)이 세 화면을 다시 찍었다 — main(d832e06) 사본이 앞 지문과 같고, 차이가 메뉴 「저장소」 칸, 셸 자산 해시(shell.css·
# sheet.js), `/` 와 `/issues` 의 인라인 swipe.js·rowpanel.js 뿐임을 견줘 확인했다.
# #20041(폰 `/keys` 버튼 44px — shell.css 한 줄)이 세 화면을 다시 찍었다 — shell.css 만 main(fef3eb9) 것으로 되돌리면 앞 지문과 같음을 확인했다.
# #20043(알림 판·「보던 화면으로」 — 셸 번들의 noteover.js·noteback.js 와 shell.css)이 세 화면을 다시 찍었다 — 화면 HTML 은 안 고쳤고 셸 자산 해시만 다르다.
# #20026(상태 점 `.mk` 와 조용함 행 — shell.css)이 세 화면을 다시 찍었다 — 합친 main 사본이 앞 지문과 같고, 차이가 shell 자산 해시 한 줄뿐임을
# 견줘 확인했다.
# #20028(저장소 고르기 — shell.css·fresh.js·toast_url.js·swipe.js)이 세 화면을 다시 찍었다 — main(2ee3598) 사본이 앞 지문과 같고, 차이가 셸 자산 해시
# 두 줄과 `/` 와 `/issues` 의 인라인 swipe.js 뿐임을 견줘 확인했다.
# #20018 판 3(이슈 진단 — shell.css, 셸 스크립트 fresh.js·submit_guard.js)이 세 화면을 다시 찍었다 — 63566b8 사본이 앞 지문과 같고, 차이가
# shell 자산 해시 두 줄뿐임을 견줘 확인했다.
# 같은 판의 지금 화면 진단 판(shell.css·sheet.js, `/` 와 `/issues` 의 인라인 swipe.js, `/` 의 now·rowpanel·next·recent_done·diag)이 다시 찍었다 —
# 577b8c6 사본이 앞 지문과 같고, 차이가 자산 해시 두 줄과 그 인라인 스크립트뿐임을 견줘 확인했다.
# main(#20024·#20027·#20028·#20041, 뒤에 #20026·#20028 판 2·#20043)을 합친 뒤와 리뷰 수정(`/` 의 인라인 diag.js), 층 이름 폭과 고정 행 빈 칸(shell.css 두 줄) 뒤에 한 번씩 더 찍었다.
# #20028 판 4(저장소 화면에서 여는 새 이슈 판 — 인라인 newissue.js)가 `/issues` 만 다시 찍었다 — 그 파일만 main(97b66dd) 것으로 되돌리면
# 앞 지문과 같아, 차이가 그 스크립트뿐임을 확인했다.
# 같은 판의 머지 전 리뷰(담긴 뒤 주소의 쿼리 떼기 — 인라인 newissue.js·recent.js)가 세 화면을 다시 찍었다 — 두 파일만 되돌리면 앞 지문과 같음을 확인했다.
# main(#20018 판 3)을 합친 뒤 한 번 더 찍었다 — 두 파일만 main(63de4d4) 것으로 되돌리면 main 의 지문과 같음을 확인했다.
# #20018 판 4(예약 창 — shell.css, 셸 스크립트 keys.js, `/` 와 `/issues` 의 인라인 resv.js, `/` 의 diag·rowpanel 과 `/issues` 의 flow)가 세 화면을
# 다시 찍었다 — 0bb751f 사본이 앞 지문과 같고, 차이가 자산 해시 두 줄과 그 인라인 스크립트뿐임을 견줘 확인했다.
# 이어 낱말 「다시 띄우기」가 `/` 와 `/issues` 를 다시 찍었다 — 인라인 swipe.js 와 recent_done.js 의 주석뿐이고, 둘만 e8f7a30 것으로 되돌리면 앞 지문과 같다.
# #20064(사외 길 그림 다시 받기 — shell.css, `/issues` 의 인라인 그림 스크립트)가 세 화면을 다시 찍었는데 골든을 안 고쳤다. 이슈 #20068 이
# 「돌아올 날」 select 의 날짜를 지문에서 지우며(`_undate_archive`) 다시 찍었다 — acb3e0e 사본의 `/issues` 를 전날 날짜로 되돌리면 앞 지문과
# 바이트까지 같고, acb3e0e 와 16ba2ff 사본의 차이가 shell 자산 해시 한 줄과 그 인라인 스크립트뿐임을 견줘 확인했다.
# #20060 판 1(재는 줄 — 셸 스크립트 fresh.js)이 세 화면을 다시 찍었다 — fresh.js 만 main(0a70971) 것으로 되돌리면 main 의 지문과 같음을 확인했다.
# #20060 판 2(되살아난 뒤 다시 받기 — 셸 스크립트 fresh.js)가 세 화면을 다시 찍었다 — fresh.js 만 main(f06154d) 것으로 되돌리면 main 의 지문과 같음을 확인했다(되살아난 뒤 받기가 5초 묶음을 열지 않게 고친 뒤 다시 찍음).
# #20074(머리·할 일 바로 완료 — web/diag.js·resv.js·todos.js)가 `/` 와 `/issues` 를 다시 찍었다 — 세 파일만
# main(7d1d594) 것으로 되돌리면 main 의 지문과 같음을 확인했다(머지 큐 2325 게이트 red 수리).
# #20061(대화 ⋮ 메뉴 — web/shell.css, `/issues` 의 인라인 infind.js)가 세 화면을 다시 찍었다 — 두 파일만 main(dbe4259) 것으로
# 되돌리면 main 의 지문과 같음을 확인했다(머지 큐 2331 게이트 red 수리).
# #20060 판 3(되살아난 그림이 선 뒤 다시 받기 — 셸 스크립트 fresh.js, `/issues` 의 인라인 decide.js)가 세 화면을 다시 찍었는데 골든을 안
# 고쳤다 — 두 파일만 844c849~1 것으로 되돌리면 main(e8bfac4)과 합친 사본이 main 의 지문과 같음을 확인했다(머지 큐 2333 게이트 red 수리).
# #20012(폰 검색 창 탭 줄 — web/shell.css, 셸 스크립트 searchwin.js)가 세 화면을 다시 찍었는데 골든을 안 고쳤다 — 두 파일만
# main(c318d03) 것으로 되돌리면 main 과 합친 사본이 main 의 지문과 같음을 확인했다(머지 큐 2346 게이트 red 수리).
# #20071(대화 면 내 글 찾기 — web/shell.css)가 세 화면을 다시 찍었는데 골든을 안 고쳤다 — shell.css 만 main(61dc575) 것으로
# 되돌리면 main 과 합친 사본이 main 의 지문과 같음을 확인했다(머지 큐 2351 게이트 red 수리).
# #20090(데스크톱 이슈 화면 — web/shell.css·flow.js·issuefind.js·mark.js, 서버 flow_view·made_view·now_view·talklist·talkview·ui)가
# 세 화면을 다시 찍었는데 골든을 안 고쳤다 — 그 열 파일만 main(348b5be) 것으로 되돌리면 main 과 합친 사본이 main 의 지문과 같음을
# 확인했다(머지 큐 2354 게이트 red 수리).
# 다시 찍는 법: `WATCHDOG_TEST_PLUGIN_PATH= WATCHDOG_TEST_PLUGINS=<_published_plugins()> python3 -m pytest <이 시험>`.
EMPTY_PREFIX_GOLDEN = {
    "/": (200, "82c751d1e962defd23d406e79296b401f5ec1e716775994a038f247adf5bf802"),
    "/issues": (200, "9af9c31d82615a0af0f47c7574cbca6099d2d031192abaa7b256d8e6832852de"),
    "/settings": (200, "ff61d4c69a99f480bf510dd806efa51f5a6f72edf93dbd4bf84d29fca93869b0"),
}


def _published_plugins():
    """머지 게이트 관제소 레인(레인 (1) core)이 켜는 플러그인 이름들 — `bin/claude-test` 와 같은 목록(`pubgate.lane1_runs`)."""
    import pubgate
    core = next(r for r in pubgate.lane1_runs(str(WD_ROOT), pubgate.PROJECT_PLUGINS) if r.name == "core")
    return sorted(n for n in core.env["WATCHDOG_TEST_PLUGINS"].split(",") if n)


def _loaded_plugins():
    return sorted(r.name for r in console.PLUGINS if r.state == "loaded")


def _undate_archive(raw):
    """`/issues` 행 메뉴의 보관 「돌아올 날」 select(`issues._archive_options`)는 오늘 날짜에서 1주·1달·3달 뒤를 센다 — 날이 바뀌면
    지문이 바뀌어 전날 찍은 골든이 다음 날 아침부터 발행·게이트를 빨갛게 했다(이슈 #20068, 12-08 05:50 부터). 그 select 안의 날짜만
    지운다 — 보기 글(「1주 뒤」 등)과 기본 선택은 지문에 남는다."""
    def strip(m):
        blk = re.sub(rb'value="\d{4}-\d\d-\d\d"', b'value=""', m.group(0))
        return re.sub(rb' \xc2\xb7 \d{1,2}/\d{1,2}</option>', b' \xc2\xb7 </option>', blk)
    return re.sub(rb'<select name="until">.*?</select>', strip, raw, flags=re.S)


def _golden_bytes(lc, cookie):
    """세 화면의 (상태, 본문 sha256). 일부 화면은 처음 열 때 비동기 캐시(세션 목록 등)가 차는 중이라 본문이 한 번 바뀐다 —
    같은 지문이 연달아 두 번 나올 때까지 받아 굳은 값을 잰다."""
    import time
    out = {}
    for path in ("/", "/issues", "/settings"):
        prev = None
        for _ in range(60):
            status, _h, body = lc.request("GET", path, cookie)
            raw = body if isinstance(body, bytes) else body.encode()
            raw = re.sub(rb'data-mpnow="\d+"', b'data-mpnow="0"', raw)       # 머지 큐 띠가 지금 시각(초)을 싣는다 — 이것만 시계다
            raw = re.sub(rb'data-fresh-boot="[^"]*"', b'data-fresh-boot=""', raw)  # 기동 id 는 프로세스마다 다르다(이슈 #20004)
            raw = _undate_archive(raw)                                            # 「돌아올 날」 보기는 오늘에서 센다(이슈 #20068)
            cur = (status, hashlib.sha256(raw).hexdigest())
            if cur == prev:
                break
            prev = cur
            time.sleep(0.1)
        out[path] = cur
    return out


def test_empty_prefix_pages_byte_identical(monkeypatch):
    lc, _iid, cookie = _plain_console(monkeypatch)
    with lc:
        got = _golden_bytes(lc, cookie)
        again = _golden_bytes(lc, cookie)
    assert got == again, "골든이 흔들린다"
    if _loaded_plugins() != _published_plugins():
        # 플러그인이 메뉴·바로가기를 더하니 지문은 발행본 꼴에서만 견준다(위 주석). 흔들림 검사는 어느 꼴에서나 돈다.
        pytest.skip(f"골든은 발행본 꼴 플러그인 {_published_plugins()} 에서 견준다 — 지금 켠 것 {_loaded_plugins()}")
    assert got == EMPTY_PREFIX_GOLDEN, got


def test_request_base_overrides_and_clears(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    config.set_request_base(RELAY_PREFIX)
    try:
        assert ui.url("/issues") == RELAY_PREFIX + "/issues"
        assert ui.base() == RELAY_PREFIX and ui.addr("/x") == RELAY_PREFIX + "/x"
        assert config.base_path() == RELAY_PREFIX and config.request_is_relay()
    finally:
        config.set_request_base(None)
    assert ui.url("/issues") == "/issues" and not config.request_is_relay()
    # 요청 접두는 사이트 접두를 **덮는다**(이어 붙이지 않는다 — 서버가 준 접두가 이미 사이트 접두를 품는다)
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    config.set_request_base(RELAY_PREFIX)
    try:
        assert ui.url("/issues") == RELAY_PREFIX + "/issues"
    finally:
        config.set_request_base(None)
    assert ui.url("/issues") == "/watchdog/issues"


def test_request_origin_rides_with_base_and_clears(monkeypatch):
    """바깥 origin(사외 링크 설계 3.2)은 접두와 함께 심기고 함께 지워진다 — `request_outside_base` 는 `origin + 접두`,
    origin 을 모르면 접두만, 사외 요청이 아니면 빈 값."""
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    assert config.request_outside_base() == ""
    config.set_request_base(RELAY_PREFIX, "https://out.example")
    try:
        assert config.request_outside_base() == "https://out.example" + RELAY_PREFIX
    finally:
        config.set_request_base(None)
    assert config.request_outside_base() == "" and getattr(config._RB, "origin", "") == ""
    config.set_request_base(RELAY_PREFIX)
    try:
        assert config.request_outside_base() == RELAY_PREFIX
    finally:
        config.set_request_base(None)


def test_relay_addr_origin_field():
    """`RelayAddr.origin` 은 기본 빈 값이라 옛 호출(스트림, 접두)이 그대로 돈다. `relay_origin` 은 중계가 아니면 빈 값."""
    old = tlsserve.RelayAddr(3, RELAY_PREFIX)
    new = tlsserve.RelayAddr(3, RELAY_PREFIX, "https://out.example")
    assert old.origin == "" and new.origin == "https://out.example" and new == ("relay", 3) and new.prefix == RELAY_PREFIX

    class H:
        client_address = new
    assert tlsserve.relay_origin(H()) == "https://out.example"
    H.client_address = ("127.0.0.1", 5)
    assert tlsserve.relay_origin(H()) == "" and tlsserve.relay_prefix(H()) is None


def test_request_base_does_not_leak_across_threads(monkeypatch):
    """스레드 A 는 사외 접두를 심고 200번 그리고, 스레드 B 는 접두 없이 200번 그린다 — B 의 출력에 사외 접두가 0번."""
    monkeypatch.setattr(config, "BASE_PATH", "")
    start = threading.Barrier(2)
    seen = {"a": [], "b": []}

    def worker(name, prefix):
        start.wait()
        for _ in range(200):
            config.set_request_base(prefix)
            try:
                seen[name].append(ui.page("t", f'<a href="{ui.url("/issues")}">x</a>'))
            finally:
                config.set_request_base(None)

    ta = threading.Thread(target=worker, args=("a", RELAY_PREFIX))
    tb = threading.Thread(target=worker, args=("b", None))
    ta.start(), tb.start()
    ta.join(30), tb.join(30)
    assert len(seen["a"]) == len(seen["b"]) == 200
    assert all("/watchdog/c/" not in d for d in seen["b"])
    assert all(RELAY_PREFIX + "/issues" in d for d in seen["a"])


# ── 중계(사외 길) 요청을 실제 `console.Handler` 로 ─────────────────────────────────────────────────

# `_relay` 는 `helpers.relay_request`, 고정물 `relay_srv` 는 루트 conftest 로 옮겼다(이슈 #20059).


def test_relay_prefix_location(monkeypatch, relay_srv):
    """사외 길 POST 의 302 Location 은 요청 접두로 시작하고, 사이트 접두가 있어도 겹치지 않는다."""
    lc, iid, cookie = _prefixed_console(monkeypatch)
    with lc:
        for site_base in ("", BASE):
            monkeypatch.setattr(config, "BASE_PATH", site_base)
            body = f"token={TOKEN}&state=hold&back=/issues".encode()
            status, h, _b = _relay(relay_srv, "POST", f"/issues/{iid}/state", {**cookie, "Content-Type": FORM_CT}, body)
            assert status in (302, 303), (site_base, status, h)
            assert h["location"] == RELAY_PREFIX + "/issues", (site_base, h["location"])
            assert "/watchdog/c/alice/watchdog/" not in h["location"]


def test_relay_binding_is_cleared_after_each_request(monkeypatch, relay_srv):
    """중계 요청이 끝나면 접두가 지워진다 — 다음 요청(중계 아님)이 사외 접두를 안 본다."""
    lc, iid, cookie = _plain_console(monkeypatch)
    with lc:
        status, _h, body = _relay(relay_srv, "GET", "/issues", cookie)
        assert status == 200 and (RELAY_PREFIX + "/issues").encode() in body
        assert not config.request_is_relay()
        status, _h, body = lc.request("GET", "/issues", cookie)
        assert status == 200 and "/watchdog/c/" not in (body if isinstance(body, str) else body.decode())


def test_relay_handler_plants_origin_and_clears(monkeypatch, relay_srv):
    """`Handler` 가 중계 요청의 접두와 바깥 origin·표(이슈 #20059)를 함께 심고, 끝나면 `set_request_base(None)` 으로 다 지운다."""
    lc, _iid, cookie = _plain_console(monkeypatch)
    calls, real = [], config.set_request_base
    ticket = "0123456789abcdef0123456789abcdef"

    def spy(value, origin="", ticket=""):
        calls.append((value, origin, ticket))
        real(value, origin, ticket)
    monkeypatch.setattr(config, "set_request_base", spy)
    with lc:
        status, _h, _b = _relay(relay_srv, "GET", "/issues", cookie, origin="https://out.example")
        assert status == 200
        assert calls[0] == (RELAY_PREFIX, "https://out.example", "") and calls[-1][0] is None, calls
        calls.clear()
        status, _h, _b = _relay(relay_srv, "GET", "/issues", {**cookie, "X-Watchdog-Relay-Ticket": ticket},
                                origin="https://out.example")
    assert status == 404                     # 표로 온 요청의 격리 머리 없는 화면은 글 없는 404 로 접힌다(리뷰 Important)
    assert calls[0] == (RELAY_PREFIX, "https://out.example", ticket) and calls[-1][0] is None, calls
    assert config.request_ticket() == ""


def _stray_for(doc, prefix):
    """`stray_addresses` 의 사외 접두판 — 콘솔 안 경로 주소가 `prefix` 로 시작해야 하고 접두가 겹치면 안 된다."""
    def bad(v):
        v = _html.unescape(v).strip()
        if not v.startswith("/") or v.startswith("//"):
            return False
        if v.startswith(prefix + prefix) or "/watchdog/c/alice/watchdog/" in v:
            return True
        return not (v == prefix or v.startswith((prefix + "/", prefix + "?", prefix + "#")))
    out = [(m.group(1).lower(), m.group(2) if m.group(2) is not None else m.group(3))
           for m in _ATTR_RE.finditer(doc) if m.group(1).lower() not in NOT_ADDRESS_ATTRS]
    out += [("refresh", m.group(1)) for m in _REFRESH_RE.finditer(doc)]
    return [(k, v) for k, v in out if bad(v)]


def test_relay_prefix_pages_all_prefixed(monkeypatch, relay_srv):
    """`test_pages_all_prefixed` 의 경로 목록을 사외 접두로 다시 그린다 — 주소 칸과 `Location` 이 모두 사외 접두를 품는다."""
    lc, iid, cookie = _plain_console(monkeypatch)
    bad, seen_html, seen_redirect = [], 0, 0
    with lc:
        for path in _page_paths(iid):
            status, h, body = _relay(relay_srv, "GET", path, cookie)
            if 300 <= status < 400:
                seen_redirect += 1
                loc = h.get("location", "")
                if loc.startswith("/") and not (loc == RELAY_PREFIX or loc.startswith((RELAY_PREFIX + "/", RELAY_PREFIX + "?"))):
                    bad.append((path, "Location", loc))
            if h.get("content-type", "").startswith("text/html"):
                seen_html += 1
                bad += [(path, k, v) for k, v in _stray_for(body.decode("utf-8", "replace"), RELAY_PREFIX)]
    assert seen_html > 60 and seen_redirect > 3, (seen_html, seen_redirect)
    assert bad == [], f"사외 접두 없는 주소 {len(bad)}건:\n" + "\n".join(map(repr, bad[:40]))


def test_relay_shell_css_fonts_prefixed(monkeypatch, relay_srv):
    """셸 CSS 는 접두마다 한 벌이다 — 사외 접두 쪽 글꼴 url( 이 사외 접두의 `/assets/` 로 시작한다."""
    lc, _iid, cookie = _plain_console(monkeypatch)
    with lc:
        status, _h, body = _relay(relay_srv, "GET", "/issues", cookie)
        html_ = body.decode("utf-8", "replace")
        css_href = re.search(r'<link rel="stylesheet" href="([^"]*shell\.[^"]+\.css)"', html_).group(1)
        assert css_href.startswith(RELAY_PREFIX + "/assets/shell.")
        status, _h, css = _relay(relay_srv, "GET", css_href[len(RELAY_PREFIX):], cookie)
    css = css.decode()
    assert status == 200
    urls = [m for m in re.findall(r"url\(([^)]+)\)", css) if m.startswith("/")]
    assert urls and all(m.startswith(RELAY_PREFIX + "/assets/") for m in urls), urls[:5]
