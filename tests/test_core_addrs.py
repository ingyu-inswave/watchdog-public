"""핵심이 답하는 주소를 플러그인이 가로채지 못한다(이슈 #20454).

라우트 표가 손 갈래(`Handler._do_get`·`_do_post` 의 `u.path` 사슬)보다 먼저 맞으므로, 손 갈래 주소는 `console.CORE_SCREENS`·
`CORE_SUBTREES` 가 알아야 막힌다. 두 상수는 손으로 적는 목록이라 갈래를 더할 때 빠뜨리기 쉽다. 그래서 여기서 두 함수의 글을 ast 로
읽어 `u.path` 를 견주는 `if` 마다 그 주소를 막이가 덮는지 본다. 새 꼴의 갈래라 못 읽으면 그것도 진다(모르는 채 지나가지 않는다)."""
import ast
import json
import pathlib
import sys
import types

import pytest

import console
import plugin_registry
import routes

ROOT = pathlib.Path(__file__).resolve().parent.parent

# 핵심 갈래가 있지만 플러그인 몫으로 열어 둔 접두 — 갈래는 모르는 이름의 404 하나다(`console.CORE_SUBTREES` 머리말)
OPEN_PREFIXES = {"/fragment/"}
# 주소를 글로 안 적고 함수로 가르는 갈래의 표본 주소 — 그 조건을 정말 만족하는지도 아래에서 잰다
SAMPLES = {
    "_SEC_TALK_RE.fullmatch(u.path)": "/secretary/12",
    "merge_gate_view.parse_path(u.path)[0] is not None": "/merge/12/gate",
    "parse_issue_path(u.path)[1] == askcard.TURN_ACTION": "/issues/12/ask-turn",
    "parse_issue_path(u.path)[1] == askcard.DRAFT_ACTION": "/issues/12/ask-draft",
    "(sessionchat_voice_ids(u.path) or (0, None))[1] is not None": "/issues/12/sessionchat/voice/3",
}


def _is_path(node):
    return ast.unparse(node) == "u.path"


def _read(node, ns):
    """조건 하나가 받는 주소 → `[(꼴, 주소)]`, 주소를 좁히지 않는 조건이면 None."""
    if isinstance(node, ast.BoolOp):
        parts = [_read(v, ns) for v in node.values]
        if isinstance(node.op, ast.Or):
            return None if None in parts else sum(parts, [])
        known = [p for p in parts if p is not None]
        # `and` 는 좁히는 조건 하나만 덮여도 갈래가 덮인다 — 새는 것이 가장 적은 쪽을 고른다
        return min(known, key=lambda p: len(_leaks(p))) if known else None
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and _is_path(node.left):
        if isinstance(node.ops[0], (ast.Eq, ast.In)):
            v = eval(ast.unparse(node.comparators[0]), ns)  # noqa: S307 — 우리 저장소의 글이다
            return [("exact", v)] if isinstance(v, str) else [("exact", x) for x in v]
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "startswith"
            and _is_path(node.func.value)):
        return [("prefix", eval(ast.unparse(node.args[0]), ns))]  # noqa: S307
    text = ast.unparse(node)
    if text in SAMPLES:
        assert eval(text, ns, {"u": types.SimpleNamespace(path=SAMPLES[text])}), f"표본 주소가 낡았다: {text}"  # noqa: S307
        return [("exact", SAMPLES[text])]
    return None


def _leaks(addrs):
    return [p for kind, p in addrs if not console._core_owner(p + "x" if kind == "prefix" else p) and p not in OPEN_PREFIXES]


def _scan(source, ns):
    """(읽은 주소 전부, 막이가 모르는 주소와 줄, 못 읽은 조건과 줄)."""
    seen, leaks, unread = set(), [], []
    for fn in ast.walk(ast.parse(source)):
        if not (isinstance(fn, ast.FunctionDef) and fn.name in ("_do_get", "_do_post")):
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.If) or not any(_is_path(n) for n in ast.walk(node.test)):
                continue
            addrs = _read(node.test, ns)
            if addrs is None:
                unread.append((node.lineno, ast.unparse(node.test)))
                continue
            seen.update(addrs)
            leaks += [(node.lineno, p) for p in _leaks(addrs)]
    return seen, leaks, unread


def test_every_hand_branch_address_is_guarded():
    seen, leaks, unread = _scan((ROOT / "console.py").read_text(encoding="utf-8"), vars(console))
    assert not unread, f"이 조건이 받는 주소를 못 읽었다 — `_read` 나 `SAMPLES` 에 더한다: {unread}"
    assert not leaks, f"플러그인이 가로챌 수 있는 핵심 주소 — `console.CORE_HAND_ADDRS` 나 `CORE_SUBTREES` 에 더한다: {leaks}"
    # 빈 채로 초록이지 않게 — 두 함수에서 실제로 읽었나
    assert len(seen) > 120 and {("exact", "/statusbar"), ("exact", "/op"), ("prefix", "/issues/")} <= seen


@pytest.mark.parametrize("test, leak, unread", [
    ("u.path == '/new929'", ["/new929"], 0),
    ("u.path in ('/issues', '/new929')", ["/new929"], 0),
    ("u.path.startswith('/new929/') and u.path.endswith('/log')", ["/new929/"], 0),
    ("u.path == '/issues' or u.path.startswith('/new929/')", ["/new929/"], 0),
    ("u.path.startswith('/issues/') and '/new929/' in u.path", [], 0),
    ("parse_new929(u.path)", [], 1),
    ("u.path.endswith('/new929')", [], 1)])
def test_scan_sees_a_new_branch(test, leak, unread):
    """그물이 정말 무는지 — 손 갈래를 새로 더한 글을 읽혀 본다."""
    _seen, leaks, missed = _scan(f"def _do_get(self):\n    if {test}:\n        pass\n", vars(console))
    assert [p for _l, p in leaks] == leak and len(missed) == unread


def test_core_table_prefix_and_predicate_rows_are_guarded():
    """표의 핵심 접두·술어 행도 플러그인 정확 행보다 늦게 맞는다. 정확 행은 `Registry.add` 가 겹침으로 거절한다."""
    def plugin_row(r):      # 핵심 행의 핸들러는 메서드 이름(글)이고, 플러그인 행은 `_plugin_get`·`_plugin_post` 가 만든 함수다
        return not isinstance(r.handler, str)
    rows = [r for t in (console.GET_ROUTES, console.POST_ROUTES) for r in t.routes() if r.kind != "exact" and not plugin_row(r)]
    assert len(rows) > 30
    open_ = [r.label for r in rows
             if not console._core_owner(r.pattern + "x" if r.kind == "prefix" else plugin_registry.pred_sample(r.label))]
    assert not open_


def test_golden_addresses_core_answers_are_guarded():
    """라우트 골든에서 404 가 아닌 주소는 플러그인 행이 받는 것이 아니면 막이가 덮는다 — 글을 읽는 위 그물과 다른 길로 잰다.
    본문 상한(413, `[huge]`)은 주소를 가르기 전에 나므로 뺀다."""
    cases = json.loads((ROOT / "tests" / "fixtures" / "route_golden.json").read_text(encoding="utf-8"))["cases"]
    # 핵심 골든이 드는 일반 플러그인(google·meetings)의 주소 — 그 플러그인이 꺼져 있어도 같은 답이게 글로 적는다
    plugin = ("/assist", "/briefing", "/calendar/", "/chat/", "/meetings", "/memos/", "/memo", "/fragment/", "/gitbench", "/webpush")
    checked, open_ = 0, []
    for key, got in cases.items():
        method, path = key.split(" ")[:2]
        path = path.split("?")[0].replace("{id}", "7").replace("{pk}", "k").replace("{css}", "a.css")
        if got["status"] == 404 or key.endswith("[huge]") or (path.startswith(plugin) and path != "/memos"):
            continue
        table = console.GET_ROUTES if method == "GET" else console.POST_ROUTES
        if (method, path) in {(r.method, r.pattern) for r in table.routes() if r.kind == "exact"}:
            continue                        # 핵심 정확 행 — 겹침은 표가 거절한다
        checked += 1
        if not console._core_owner(path):
            open_.append(key)
    assert checked > 150 and not open_


PLUGIN = '''
def page(path, form, token=""):
    return 200, "x", None

def register(reg):
    {call}
'''


def _load(tmp_path, call):
    d = tmp_path / "plugins" / "grab929"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(PLUGIN.format(call=call), encoding="utf-8")
    tables = {"GET": routes.Registry(console.GET_ROUTES.routes()), "POST": routes.Registry(console.POST_ROUTES.routes())}
    path = list(sys.path)
    try:
        res = plugin_registry.load_all(plugin_registry.Host(
            route=console._plugin_route, tables=tables, check_menu=lambda items: None, add_menu=lambda items: None),
            plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    finally:
        sys.path[:] = path
        sys.modules.pop("wdplugin_grab929", None)
    return res[0], tables


@pytest.mark.parametrize("call, taken", [
    ("reg.get('/statusbar', page)", "/statusbar"), ("reg.get('/skyline', page)", "/skyline"),
    ("reg.prefix('/skyline/', page)", "/skyline/data"), ("reg.get('/infra/perf/data', page)", "/infra/perf/data"),
    ("reg.post('/usage/clear', page)", "/usage/clear"), ("reg.get('/today', page)", "/today"),
    ("reg.prefix('/secretary/', page)", "/secretary/"), ("reg.get('/offsite/x', page)", "/offsite/"),
    ("reg.prefix('/f/', page)", "/f/"), ("reg.prefix('/show/k/', page)", "/show/"),
    ("reg.post_match(lambda p: p in ('/op', '/x929/1'), page, label='/x929/<id>')", "/op"),
    ("reg.post_match(lambda p: p.startswith('/issues/'), page, label='/issues/<id>/x929')", "/issues/")])
def test_plugin_on_a_hidden_core_address_is_turned_off(tmp_path, call, taken):
    res, _tables = _load(tmp_path, call)
    assert res.state == "failed" and f"핵심 화면 주소를 가로챈다: {taken}" in res.reason


def test_predicate_row_never_answers_a_core_address(tmp_path):
    """표본으로 안 드러나는 술어(핵심 상세 주소 하나만 더 받는 것)는 실리지만 그 주소는 핵심이 답한다."""
    res, tables = _load(tmp_path, "reg.post_match(lambda p: p in ('/issues/5/state', '/x929/1'), page, label='/x929/<id>')")
    assert res.state == "loaded"
    assert tables["POST"].resolve("POST", "/issues/5/state") is None
    assert tables["POST"].resolve("POST", "/x929/1").label == "/x929/<id>"
