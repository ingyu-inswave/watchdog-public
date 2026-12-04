"""팀 콘솔 P3(이슈 #1157) Task 1 R1 · Task 11 — 경로 접두 `config.BASE_PATH`: `ui.url(path)` 와 콘솔이 내는 모든 주소의 접두.

위쪽 셋은 `ui.url` 자체(Task 1), 아래는 Task 11 의 그물이다.
- 쪽 훑기(`test_team_pages_all_prefixed`) — 접두 `/watchdog` 의 팀 모드에서 라우트 표의 GET 화면을 로그인한 관리자로 렌더해, 주소 칸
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

import auth  # noqa: E402
import console  # noqa: E402
import people  # noqa: E402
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


def _team_console(monkeypatch, allow_git=False):
    """팀 모드·접두 `/watchdog` 콘솔을 띄우고 (콘솔, 이슈 번호, 관리자 헤더, 서버 컨텍스트)를 낸다. 밖으로 나가는 길(자식 프로세스·남의 소켓)은
    막는다 — `allow_git` 면 `git`·`tar`·`rg` 만 허용(코드 화면의 스냅샷·찾기용)."""
    real_popen = subprocess.Popen
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", BASE)
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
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
        uid = people.add(conn, "ada", role="admin")
        cookie, csrf = auth.login_start(conn, uid, ip="127.0.0.1", ua="t")
    finally:
        conn.close()
    return lc, iid, {"Cookie": f"{auth.COOKIE}={cookie}", "X-Watchdog-Token": csrf}


@pytest.fixture
def team_prefixed(monkeypatch):
    lc, iid, cookie = _team_console(monkeypatch)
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


def test_team_pages_all_prefixed(team_prefixed):
    """라우트 표의 모든 GET 화면을 로그인한 관리자로 렌더해, 주소 칸이 모두 접두를 품는지 센다(200 의 본문, 3xx 의 Location)."""
    lc, iid, cookie = team_prefixed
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
def team_prefixed_rich(wt, monkeypatch, code_server_base):
    """`team_prefixed` + 저장소(`edge`)·워크트리(`feat-wt`)·인박스 항목 둘·세션 한 줄. 자식 프로세스는 `git`·`tar`·`rg` 만 허용한다."""
    repo, _work = wt                                          # 저장소는 막기 전에 만든다
    lc, iid, cookie = _team_console(monkeypatch, allow_git=True)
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
    code = ["/code", "/code/edge", "/code/edge/main", "/code/edge/main/tree", "/code/edge/main/tree/src",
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


def test_team_pages_prefixed_with_repo_worktree_inbox_and_session(team_prefixed_rich):
    """저장소·워크트리·인박스 항목·세션이 있어야 뜨는 화면(코드·livediff·인박스 상세·세션)도 같은 훑기 — 이전엔 여기가 새도 안 보였다."""
    lc, iid, cookie, ideas, sha = team_prefixed_rich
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
# 값이 바깥 주소거나 이미 접두가 붙은 채 들어오는 칸 — (칸 이름, 식 원문). 핵심 파일이 플러그인 파일을 가리키지 않도록 파일 이름은 안 적는다.
ADDR_EXPR_OK = {
    ("href", "NIGHTLY_BOT_BASE"),                                         # 팀 야간 봇 서버(바깥 주소)
    ("href", "esc(href)"),                                                # ui.login_page — 위에서 url() 로 접두를 붙인 값
    ("href", "abs_url"),                                                  # ui.esc_links — 글 속 `https?://` 절대 주소(이슈 #1498)
    ("href", "path_url"),                                                 # ui._esc_paths — `path_href` 가 접두까지 붙여 돌려준 경로 주소(이슈 #1638)
    ("href", "html.escape(g['key'])"),                                    # 리포트 묶음 안 상대 주소 — 묶음 속 정적 한 장(콘솔 화면이 아니라 접두를 붙이면 깨진다, 이슈 #1556)
    ("src", "src"),                                                       # 같은 묶음 안 상대 주소(이미지)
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


def test_team_login_screen_and_assets_under_prefix(team_prefixed):
    """로그인 전 화면(`/login`)의 정적 자원 주소도 접두를 품고, 그 자원은 로그인 없이 (접두가 벗겨진 경로로) 받아진다."""
    lc, _iid, _cookie = team_prefixed
    status, _h, body = lc.request("GET", "/login")
    assert status == 200 and stray_addresses(body) == [], stray_addresses(body)
    assert f'href="{BASE}/assets/' in body and f'src="{BASE}/assets/' in body and f'href="{BASE}/auth/github/start"' in body
    for m in re.finditer(r'(?:href|src)="/watchdog(/assets/[^"]+)"', body):
        status, h, data = lc.request("GET", m.group(1))             # 역프록시가 접두를 떼고 넘긴 경로
        assert status == 200, (m.group(1), status)


def test_team_redirect_after_post_is_prefixed(team_prefixed):
    """쓰기 뒤 302/303 의 Location 도 접두를 품는다(`send_header` 한 자리)."""
    lc, iid, cookie = team_prefixed
    status, h, _b = lc.request("GET", "/")                              # 로그인 전 — 게이트의 로그인 안내
    assert status == 302 and h["location"].startswith(f"{BASE}/login?next="), h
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
