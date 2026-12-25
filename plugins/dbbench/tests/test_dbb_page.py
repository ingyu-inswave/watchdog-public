"""DB 작업대 화면 셸과 화면 스크립트(이슈 #20183 판 1 Task 8) — 셸 GET 은 데이터·디스크·프로세스를 건드리지 않는다."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import config  # noqa: E402
import console  # noqa: E402,F401 — 플러그인이 실린다(메뉴 줄이 SUBNAV 에 든다)
import dbb_page  # noqa: E402
import ui  # noqa: E402

JS_FILE = os.path.join(_PLUGIN, "web", "dbbench.js")


def _js():
    with open(JS_FILE, encoding="utf-8") as f:
        return f.read()


def _body(token="tk"):
    code, body, ctype = dbb_page.page("/dbbench", {}, token=token)
    assert code == 200 and ctype is None
    return body


def test_shell_page_renders_without_data_or_side_effects(tmp_path, monkeypatch):
    d = tmp_path / "dbb"
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(d))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"셸 GET 이 프로세스를 띄웠다: {a!r}"))
    body = _body("tk")
    assert 'data-token="tk"' in body
    import dbb_sql
    assert f'data-cred-keys="{" ".join(dbb_sql.CRED_KEYS)}"' in body      # 쓰던 글에서 거르는 비밀 열쇠(이슈 #20683)
    m = re.search(r'<div id="dbb-band"[^>]*>', body)
    assert m and "hidden" in m.group(0)
    assert "dbbench.js?v=" in body
    assert re.search(r"dbbench\.js\?v=[0-9a-f]{10}\"", body)
    assert 'id="dbb"' in body and "data-own-ptr" in body and 'data-relay="0"' in body
    assert "data-dbb-filter" in body                     # 거르기 칸 한 벌(ui.filter_box)
    assert not d.exists()


def test_relay_notice_only_in_relay():
    import settings_page
    note = "이 화면 내용은 팀 서버를 지난다"
    try:
        config.set_request_base("/watchdog/c/alice")
        body = _body()
        assert note in body
        assert f'title="{ui.esc(settings_page.RELAY_RISK)}"' in body
        assert 'data-relay="1"' in body
    finally:
        config.set_request_base(None)
    body = _body()
    assert note not in body
    assert ui.esc(settings_page.RELAY_RISK) not in body


def test_script_route_serves_bytes_with_js_type():
    code, body, ctype, headers = dbb_page.script(dbb_page.JS_PATH, {})
    assert code == 200
    with open(JS_FILE, "rb") as f:
        assert body == f.read()
    assert ctype == "text/javascript; charset=utf-8"
    h = dict(headers)
    assert h.get("Cache-Control") == "no-cache"
    assert h.get("X-Content-Type-Options") == "nosniff"


def test_script_has_no_html_sinks():
    js = _js()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in js, sink


def test_script_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    r = subprocess.run([node, "--check", JS_FILE], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_script_uses_form_type_and_base():
    js = _js()
    assert "application/x-dbbench-form" in js
    assert "WD_BASE" in js


def test_menu_row_and_hotkey():
    paths = [p for p, _l, _i in ui.SUBNAV["/issues"]]
    assert ("/dbbench", "DB", "database") in ui.SUBNAV["/issues"]
    assert paths.index("/dbbench") > paths.index("/live")
    assert ui.HOTKEY_DEFAULTS["/dbbench"] == "e"       # EdgeSquare `/db` 를 걷어 빈 `e` 를 잇는다(이슈 #20190)


PHASE1_OPS = ("engines", "conns", "conn-save", "conn-delete", "test", "schemas", "tables", "columns", "data", "query", "cancel")
PHASE1_ICONS = ("check_circle", "hourglass_top", "report_problem", "warning_amber", "info", "filter_list", "add", "more_horiz",
                "chevron_right", "terminal", "close", "refresh", "play_arrow", "stop", "expand_more", "expand_less",
                "keyboard", "chevron_left")


def _held_icons():
    with open(os.path.join(os.path.dirname(os.path.dirname(_PLUGIN)), "assets", "msr-icons.txt"), encoding="utf-8") as f:
        return {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}


def test_script_calls_every_phase1_api():
    """판 1 API 열하나를 화면이 모두 부른다 — 이름은 `api('<이름>', …)` 꼴의 글자로 든다."""
    js = _js()
    assert "'/dbbench/api/'" in js
    missing = [op for op in PHASE1_OPS if f"'{op}'" not in js]
    assert not missing, missing


def test_script_icons_are_held():
    """시안 5절 표의 판 1 몫 아이콘이 화면 글에 들고, 화면이 `icon('…')` 로 쓰는 이름이 모두 폰트에 있다(없으면 글자로 뜬다)."""
    js = _js()
    held = _held_icons()
    assert not [n for n in PHASE1_ICONS if f"'{n}'" not in js], "화면 글에 없는 판 1 아이콘"
    assert not [n for n in PHASE1_ICONS if n not in held], "폰트에 없는 판 1 아이콘"
    used = set(re.findall(r"\bicon\(\s*'([a-z_][a-z_0-9]*)'", js))
    assert used and not sorted(used - held), sorted(used - held)
    assert not re.search(r"(?<!function )\bicon\(\s*[^'\s)]", js), "icon() 에 글자가 아닌 이름을 넘겼다 — 아이콘 훑기가 못 본다"


def test_version_is_content_hash():
    import hashlib
    with open(JS_FILE, "rb") as f:
        want = hashlib.sha256(f.read()).hexdigest()[:10]
    assert f"dbbench.js?v={want}" in _body()


def _err_text_outputs(js_src):
    """화면 스크립트의 `errText` 함수만 떼어 node 로 돌린다 — 오류 줄 글이 무엇이 되는지 잰다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    m = re.search(r"\n  function errText\(r\)\{\n.*?\n  \}\n", js_src, re.S)
    assert m, "errText 함수를 찾지 못했다"
    probe = m.group(0) + """
console.log(JSON.stringify([
  errText({error: 'x', vendor_code: 0}), errText({error: 'x', vendor_code: '0'}),
  errText({error: 'x'}), errText({error: 'x', vendor_code: ''}),
  errText({error: 'x', sql_state: '42501', vendor_code: 1031})]));
"""
    r = subprocess.run([node, "-e", probe], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_error_line_omits_vendor_code_zero():
    """vendor_code 0 은 「코드 없음」이다 — 오류 줄에 「· 코드 0」을 붙이지 않는다(최종 리뷰 Minor)."""
    assert _err_text_outputs(_js()) == ["x", "x", "x", "x", "x (SQLSTATE 42501) · 코드 1031"]


def test_late_cancel_answer_attaches_only_to_its_own_run():
    """취소 답이 실행 결과보다 늦게 오면 그 실행의 결과에만 붙는다 — 다음 실행 결과에 「취소했지만 끝까지 돌았다」가 붙지 않는다."""
    js = _js()
    assert "Q.res = {r: r, run: run," in js
    assert "Q.res && Q.res.run === run &&" in js


def test_options_field_warns_against_secret_values():
    """추가 옵션 칸은 평문으로 저장된다 — 비밀 값을 넣지 말라는 한 줄이 상자에 있다(최종 리뷰 Minor)."""
    assert "비밀 값은 넣지 않는다" in _js()


# ── 판 2 Task 7 — 반영 대기 띠·커밋·롤백·알림 ─────────────────────────────

PHASE2_OPS = ("update-row", "commit", "rollback", "tx")


def test_script_calls_every_phase2_api():
    """판 2 의 띠 API 셋을 화면이 부른다 — 이름은 `'<이름>'` 꼴의 글자로 든다(판 1 시험 꼴)."""
    js = _js()
    missing = [op for op in PHASE2_OPS if f"'{op}'" not in js]
    assert not missing, missing
    assert "api('tx'" in js
    assert "api('update-row'" in js
    assert "api(op === 'commit' ? 'commit' : 'rollback'" in js


BAND_TEXTS = ("반영 안 된 변경 ", "손대지 않으면 ", " 뒤 자동 롤백", "곧 자동 롤백 ", "결과를 모르는 요청 ", "결과 모름 ",
              "다른 저장소에 반영 대기 연결 ", "커밋했다 — ", "롤백했다 — ", "커밋할 변경이 없다",
              "결과를 아직 모른다 — 다시 누르기 전에 띠가 풀리기를 기다린다", "저장하면 롤백한 뒤 바꾼다", "confirm_rollback")


def test_band_strings_are_the_decided_text():
    """띠·알림·확인 창 글은 계획이 적은 글자 그대로다."""
    js = _js()
    missing = [t for t in BAND_TEXTS if t not in js]
    assert not missing, missing
    for t in ("커밋할 변경이 없다 — 이미 자동 롤백됐다", "커밋할 변경이 없다 — 다리가 멈추며 사라졌다",
              "· 반영 대기로 본다", " · 확인 중", "응답이 45초 안에 오지 않았다 — DB 에 다시 묻는 중",
              "지우면 롤백한 뒤 지운다", "롤백하고 저장", "롤백하고 지우기", "저장소를 「전체」로 바꾸면 보인다",
              "'반영 대기'", "'확인 중'", "변경 보기", "변경 접기"):
        assert t in js, t


BAND_FUNCS = ("txBtns", "paintBand", "bandRow", "bandBtn", "bandSheet")


def _func(js, name):
    m = re.search(r"\n  function " + name + r"\(.*?\n  \}\n", js, re.S)
    assert m, f"{name} 함수를 찾지 못했다"
    return m.group(0)


def test_band_has_one_filled_button():
    """띠의 채운 단추는 「커밋」 하나다(판단 17) — 데스크톱 띠와 폰 시트가 같은 단추 짓기 함수(`txBtns`)를 쓴다."""
    js = _js()
    bodies = {n: _func(js, n) for n in BAND_FUNCS}
    lines = [ln for b in bodies.values() for ln in b.splitlines() if "dbb-b primary" in ln]
    assert len(lines) == 1, lines
    assert "dbb-b primary" in bodies["txBtns"]
    assert "txBtns(" in bodies["bandRow"] and "txBtns(" in bodies["bandSheet"]


def _band_probe(js_src, probe):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    src = "var CHANGE_CUT = 200;\n" + "".join(_func(js_src, n) for n in ("fmtLeft", "val", "cutv", "chText", "unkN")) + probe
    r = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_band_left_and_change_text():
    """남은 시간은 M:SS(올림), 셀 변경은 `<표> · <PK>=<값> · <열> 「전」에서 「후」로`, 모름 수는 표지 단 변경 수(없으면 1)."""
    out = _band_probe(_js(), """
console.log(JSON.stringify([
  fmtLeft(300000), fmtLeft(59001), fmtLeft(0), fmtLeft(-5), fmtLeft(61000),
  chText({kind: 'cell', table: 'EMP', pk: {ID: '7'}, column: 'NAME', before: 'a', after: null}),
  chText({kind: 'cell', table: 'T', pk: {A: '1', B: null}, column: 'C', before: '', after: 'x'}),
  chText({kind: 'query', sql: 'DELETE FROM t'}),
  unkN({changes: [{unknown: true}, {}, {unknown: true}]}), unkN({unknown: true, changes: []})]));
""")
    assert out == ["5:00", "1:00", "0:00", "0:00", "1:01",
                   "EMP · ID=7 · NAME 「a」에서 「NULL」로", "T · A=1, B=NULL · C 「」에서 「x」로", "DELETE FROM t", 2, 1]


def test_screen_key_c_and_keys_dialog_row():
    """화면 키 `c` 는 띠의 「커밋」에 초점만 둔다 — 「단축키」 창에 한 줄이 있다."""
    js = _js()
    assert "c === 'c'" in js
    assert "row(kb('c')" in js


TX_FUNCS = ("heldSt", "txOf", "byId", "txMark", "heldKey", "applyTx", "loadTx", "pollTx")
TX_STUBS = """
var TX = {conns: {}, at: 0, timer: 0}, TXS = {n: 0, seen: {}, open: {}, busy: {}}, TX_POLL = 3000;
var S = {fq: ''}, filt = null, said = [], calls = [], timers = [], cleared = 0, tid = 0, answers = {};
function conn(id){ return {id: id, name: id}; }
function say(k, t){ said.push(t); }
function reloadTabs(){} function paintBand(){} function renderList(){} function txPaint(){}
function setTimeout(fn){ timers.push(fn); return ++tid; }
function clearTimeout(){ cleared++; }
function api(op, f){ calls.push(op + ':' + (f.id || '*')); var a = answers[f.id || '*']; return Promise.resolve(a ? a() : {ok: false}); }
function held(){ return Object.keys(TX.conns).sort().join(','); }
function flush(){ return new Promise(function(r){ setImmediate(r); }); }
"""


def _tx_probe(js_src, body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    src = TX_STUBS + "".join(_func(js_src, n) for n in TX_FUNCS) + "(async function(){\n" + body + "\n})();"
    r = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_stale_answer_that_disagrees_converges_to_pending():
    """보낸 차례가 서버가 다룬 차례와 다를 때 — 뒤에 보낸 `tx`(자동 롤백 뒤 깨끗함)가 먼저 반영되고 앞서 보낸 쓰기 답(잡힘)이
    옛 차례로 버려져도, 그 연결을 다시 물어 반영 대기로 돌아온다(거짓 「깨끗함」으로 멈추지 않는다)."""
    out = _tx_probe(_js(), """
TX.conns.A = {pending: true, unknown: false, idle_ms_left: 5000, notices: [], changes: [], changes_total: 1};
var m1 = txMark();                     // 쓰기 쿼리를 보낸다
var m2 = txMark();                     // 3초 묻기를 보낸다 — 쿼리가 도는 동안 서버가 먼저 다룬다
applyTx({A: {pending: false, unknown: false, notices: [{kind: 'auto', text: '자동 롤백했다'}]}}, m2);
var afterPoll = held();
answers.A = function(){ return {ok: true, conns: {A: {pending: true, unknown: false, idle_ms_left: 300000, notices: [], changes: [], changes_total: 1}}}; };
applyTx({A: {pending: true, unknown: false, idle_ms_left: 300000, notices: [], changes: [], changes_total: 1}}, m1);   // 쿼리 답 — 옛 차례
var afterStale = held();
await flush(); await flush();
var sameCalls = calls.slice();
calls.length = 0;
applyTx({A: {pending: true, unknown: false, idle_ms_left: 1, notices: [], changes: [], changes_total: 1}}, m1);       // 옛 답이지만 지금과 같다
await flush();
console.log(JSON.stringify([afterPoll, afterStale, sameCalls, held(), calls, said, TX.timer > 0]));
""")
    assert out == ["", "", ["tx:A"], "A", [], ["A · 자동 롤백했다"], True]


def test_load_tx_releases_missing_and_poll_stops_and_rearms():
    """`loadTx()`(전체)는 답에 없는 잡힌 연결을 풀고, `pollTx` 는 잡힌 연결이 있을 때만 하나를 걸며 없으면 끄고 다시 잡히면 다시 건다."""
    out = _tx_probe(_js(), """
var H = function(){ return {pending: true, unknown: false, idle_ms_left: 9000, notices: [], changes: [], changes_total: 0}; };
applyTx({A: H(), B: H()});
var r = [held(), timers.length, TX.timer > 0];
pollTx(); pollTx();
r.push(timers.length);                                  // 이미 걸려 있으면 더 걸지 않는다
answers['*'] = function(){ return {ok: true, conns: {A: H()}}; };
timers[0]();                                            // 3초가 지났다 — 전체를 묻는다
await flush(); await flush();
r.push(held(), calls.slice(), timers.length, TX.timer > 0);   // B 는 풀렸고 A 때문에 다시 건다
answers['*'] = function(){ return {ok: true, conns: {}}; };
timers[1]();
await flush(); await flush();
r.push(held(), TX.timer, cleared, timers.length);       // 다 풀리면 멈춘다(새로 걸지 않는다)
applyTx({C: H()});
r.push(held(), timers.length, TX.timer > 0);            // 다시 잡히면 다시 건다
console.log(JSON.stringify(r));
""")
    assert out == ["A,B", 1, True, 1, "A", ["tx:*"], 2, True, "", 0, 0, 2, "C", 3, True]


# ── 판 2 Task 8 — 셀 고치기(데스크톱 팝·폰 시트·막는 칸)와 쿼리 쓰기 결과 ─────────────

EDIT_TEXTS = (
    "이 표는 고칠 수 없다. 기본 키(PK)가 없어 고친 값이 어느 한 행에만 가는지 보장할 수 없다.",
    "PK 열은 고치지 않는다 — 고칠 행을 찾는 기준이다",
    "이진 값은 보기만 한다",
    "64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로",
    "보기는 된다. 값을 바꾸려면 쿼리 탭에서 WHERE 를 적어 UPDATE 를 돌린다 — 그 결과도 반영 대기 띠에 걸린다.",
    "쿼리 탭에 UPDATE 틀 넣기",
    "적용하면 반영 대기가 된다 — 띠의 「커밋」을 눌러야 반영된다.",
    "고치지 못했다 — 이 칸은 원래 값 그대로다.",
    "앞서 고친 ",
    "두 번 누르기·Enter 로 고친다",
    "칸을 누르면 고친다",
)


def test_cell_edit_strings_and_blocks():
    """셀 고치기 글(막는 까닭 넷·PK 없는 표·시트·실패·상태 줄)은 계획이 적은 글자 그대로다."""
    js = _js()
    missing = [t for t in EDIT_TEXTS if t not in js]
    assert not missing, missing
    for t in ("반영 대기 그대로 남아 있다. 쓴 글은 칸에 남겨 두었다.", "반영 대기 그대로다. 쓴 글은 남겨 두었다.",
              "savepoint 를 못 써 반영 안 된 변경을 모두 롤백했다", "띠에서 커밋해야 반영된다", "열 머리는 열 정보",
              "쿼리 결과는 고치지 않는다 — 표를 열어 고친다", "' 새 값'", "'NULL 로'", "' · NULL 안 됨'", "' · 지금 값 '",
              "' · 반영 대기'", "' · 결과 확인 중'", "' 고치기'", "' 행'", "'취소 '", "'적용 '",
              "SET <열> = <값>\\n WHERE <조건>"):
        assert t in js, t


def test_query_write_texts():
    """쿼리 쓰기 결과·자리 글·DDL 안내는 계획 글자 그대로이고 판 1 의 「조회 문장만」 글은 사라졌다."""
    js = _js()
    for t in ("결과는 여기 선다. 쓰기 문장(INSERT·UPDATE·DELETE)은 실행돼도 띠에서 커밋하기 전에는 반영되지 않는다.",
              "행 바뀜 — 아직 반영 전이다.", " 띠의 「커밋」을 눌러야 다른 연결에서 보인다. ", "'아래' : '위'",
              "DDL 을 실행하는 순간 커밋한다", "함께 커밋된다. 먼저 띠에서 롤백하거나 커밋을 정한다.",
              " 는 CREATE·ALTER·DROP 같은 DDL 을 바로 커밋한다 — 띠의 롤백으로 되돌릴 수 없다."):
        assert t in js, t
    assert "지금은 조회 문장" not in js
    assert "엔진이 DDL 을 바로 커밋한다(CREATE·ALTER·DROP 등)" not in js


def test_clob_edit_max_matches_server():
    """화면의 64KB 문턱은 서버 `dbb_api.CLOB_EDIT_MAX` 와 같다(utf-8 바이트)."""
    import dbb_api
    m = re.search(r"\bvar CLOB_EDIT_MAX = (\d+);", _js())
    assert m, "CLOB_EDIT_MAX 를 찾지 못했다"
    assert int(m.group(1)) == 65536 == dbb_api.CLOB_EDIT_MAX


EDIT_FUNCS = ("val", "cutv", "chText", "utf8len", "pkStr", "pkOf", "editBlock", "editCheck", "cellKey", "cellMarks")
EDIT_STUBS = """
var CLOB_EDIT_MAX = 65536, CHANGE_CUT = 200;
var TX = {conns: {}};
function txOf(id){ var st = TX.conns[id]; return st && (st.pending || st.unknown) ? st : null; }
function tab(pk){ return {cid: 'c1', schema: 'S', table: 'T', d: {pk: pk, cols: [{name: 'ID'}, {name: 'NAME'}, {name: 'PIC', vkind: 'bytes'}, {name: 'DOC', vkind: 'clob'}]}}; }
"""


def _edit_probe(js_src, probe):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    src = EDIT_STUBS + "".join(_func(js_src, n) for n in EDIT_FUNCS) + probe
    r = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_edit_block_reasons_and_send_checks():
    """막는 까닭은 PK 없음 → PK 열 → 이진 → 잘린 CLOB 차례이고, 같은 값은 보내지 않으며 64KB 는 utf-8 바이트로 잰다."""
    out = _edit_probe(_js(), """
var t = tab(['ID']), cols = t.d.cols;
console.log(JSON.stringify([
  editBlock(tab([]), cols[1], 'a'), editBlock(t, cols[0], '1'), editBlock(t, cols[2], {$bytes: 'ff', len: 1}),
  editBlock(t, cols[3], {$clob: 'x', len: 70000, cut: true}), editBlock(t, cols[3], {$clob: 'x', len: 1, cut: false}),
  editBlock(t, cols[1], null), editBlock(t, {name: 'B'}, {$bytes: '00', len: 1}),
  utf8len('a'), utf8len('\\u00e9'), utf8len('\\ud55c'), utf8len('\\ud83d\\ude00'), utf8len('\\ud800'),
  editCheck('a', 'a', false), editCheck('a', 'b', false), editCheck(null, '', false), editCheck(null, 'x', true),
  editCheck('a', 'a', true), editCheck({$clob: 'doc', len: 3, cut: false}, 'doc', false),
  editCheck('a', new Array(65537).join('a'), false), editCheck('a', new Array(65538).join('a'), false),
  editCheck('a', new Array(21847).join('\\ud55c'), false), editCheck('a', new Array(65538).join('a'), true)]));
""")
    nopk, pkcol, bytes_, big = ("이 표는 고칠 수 없다. 기본 키(PK)가 없어 고친 값이 어느 한 행에만 가는지 보장할 수 없다.",
                                "PK 열은 고치지 않는다 — 고칠 행을 찾는 기준이다", "이진 값은 보기만 한다",
                                "64KB 가 넘는 글은 여기서 고치지 않는다 — 쿼리 탭에서 UPDATE 로")
    assert out == [nopk, pkcol, bytes_, big, "", "", bytes_,
                   1, 2, 3, 4, 3,
                   "same", "", "", "same", "", "same",
                   "", "big", "big", ""]


def test_cell_marks_come_from_server_changes_and_cut_value_shows_ellipsis():
    """칸 표지는 서버 `tx.changes`(표·PK·열)에서 짓는다 — 다른 표·쿼리 변경은 빼고, 같은 칸은 뒤 것이 이긴다.
    서버는 `after`·`before` 를 200자에서 자르므로 200자인 값은 끝에 「…」를 붙여 짧은 값을 보낸 것처럼 보이지 않게 한다."""
    out = _edit_probe(_js(), """
var a200 = new Array(201).join('x'), a199 = new Array(200).join('y');
TX.conns.c1 = {pending: true, unknown: true, changes: [
  {kind: 'cell', schema: 'S', table: 'T', pk: {ID: '7'}, column: 'NAME', before: 'a', after: 'b'},
  {kind: 'cell', schema: 'S', table: 'T', pk: {ID: '7'}, column: 'NAME', before: 'b', after: a200, unknown: true},
  {kind: 'cell', schema: 'S', table: 'T', pk: {ID: '8'}, column: 'NAME', before: 'a', after: null},
  {kind: 'cell', schema: 'S', table: 'U', pk: {ID: '7'}, column: 'NAME', before: 'a', after: 'z'},
  {kind: 'query', sql: 'UPDATE T SET NAME = 1'}]};
var t = tab(['ID']), m = cellMarks(t), k7 = cellKey('NAME', pkOf(t, ['7', 'q'])), k8 = cellKey('NAME', pkOf(t, ['8', 'q']));
console.log(JSON.stringify([Object.keys(m).length, m[k7].unknown === true, cutv(m[k7].after).length, cutv(m[k7].after).slice(-1),
  m[k8].after, cutv(m[k8].after), cutv(a199) === a199, cutv(''), pkOf(t, [null, 'q']),
  chText({kind: 'cell', table: 'T', pk: {ID: '7'}, column: 'NAME', before: a200, after: 'b'}).indexOf(a200 + '…') > 0,
  cellKey('A', {Y: '2', X: '1'}) === cellKey('A', {X: '1', Y: '2'}),
  Object.keys(cellMarks({cid: 'none', schema: 'S', table: 'T', d: {pk: ['ID'], cols: []}})).length]));
""")
    assert out == [2, True, 201, "…", None, "NULL", True, "", {"ID": None}, True, True, 0]


def _node(src):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    r = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_api_flags_its_own_replies_and_unsure_rule():
    """이 화면이 지은 답(닿지 못함·끝까지 못 받음·JSON 아닌 본문)은 `net` 이고, 그런 답·시간 초과(기한 지나 안 함은 빼고)·
    다리 죽음은 「실행됐는지 모른다」(`unsure`)다 — 쓰기에서 「원래 값 그대로」로 단정하지 않는다."""
    js = _js()
    out = _node("var TOKEN = 't', WDB = '', FORM = 'f', next;\n"
                "function fetch(){ return next(); }\n" + _func(js, "api") + _func(js, "unsure") + """
function resp(status, body, broken){ return Promise.resolve({status: status, text: function(){ return broken ? Promise.reject(new Error('x')) : Promise.resolve(body); }}); }
(async function(){
  var rs = [];
  next = function(){ return Promise.reject(new Error('down')); }; rs.push(await api('update-row', {}));
  next = function(){ return resp(200, '', true); }; rs.push(await api('update-row', {}));
  next = function(){ return resp(502, '<html>Bad Gateway</html>'); }; rs.push(await api('update-row', {}));
  next = function(){ return resp(400, JSON.stringify({ok: false, error: 'e', sql_state: '23502'})); }; rs.push(await api('update-row', {}));
  var out = rs.map(function(r){ return [r.status, !!r.net, unsure(r)]; });
  out.push([{ok: false, status: 504, expired: true}, {ok: false, status: 504}, {ok: false, status: 502, unknown: true},
            {ok: false, status: 502}, {ok: true, status: 0}].map(unsure));
  console.log(JSON.stringify(out));
})();
""")
    assert out == [[0, True, True], [200, True, True], [502, True, True], [400, False, False],
                   [False, True, True, False, False]]


APPLY_STUBS = """
var CLOB_EDIT_MAX = 65536, CHANGE_CUT = 200, ED = null, sent = [], said = [], painted = 0, refreshed = 0, loaded = 0, answer = null;
var TX = {conns: {c1: {pending: true, changes_total: 2}}};
function api(op, f){ sent.push([op, f]); return Promise.resolve(answer); }
function txMark(){ return 1; } function paintEd(){} function cancelEdit(){ ED = null; } function applyTx(){} function byId(i, s){ return {}; }
function loadTx(){ loaded++; } function closeEdSheet(){} function paintTab(){ painted++; } function refreshTab(){ refreshed++; }
function say(k, t){ said.push(t); } function errText(r){ return r.error || ''; } function focusEd(){}
function flush(){ return new Promise(function(r){ setImmediate(r); }); }
function edit(){
  var long = new Array(301).join('L'), rows = [['1', long], ['2', 'b']];
  var t = {cid: 'c1', schema: 'S', table: 'T', cell: [0, 0], d: {pk: ['ID'], cols: [{name: 'ID'}, {name: 'NAME'}], rows: rows}};
  ED = {t: t, ri: 0, ci: 1, row: rows[0], pk: pkOf(t, rows[0]), orig: long, text: long, nul: false, busy: false, phone: false, gone: false};
  return t;
}
"""


def test_apply_edit_keeps_its_row_cuts_before_and_treats_transport_failure_as_unknown():
    """보내는 사이 표를 다시 읽어 차례가 바뀌어도 연 때의 PK 로 보낸다. `before` 는 서버처럼 200자로 자른다.
    닿지 못한 답은 「모름」 길(칸을 닫고 띠·표지가 푼다)이고, 확실한 거절(400·기한 지나 안 함 504)만 「원래 값 그대로」를 연 칸에 보인다."""
    js = _js()
    funcs = ("utf8len", "pkStr", "pkOf", "editCheck", "unsure", "applyEdit")
    out = _node(APPLY_STUBS + "".join(_func(js, n) for n in funcs) + """
(async function(){
  var r = [];
  var t = edit();
  t.d.rows = [['9', 'z'], ['1', 'x']];                       // 다시 읽어 차례가 바뀌었다
  answer = {ok: false, net: true, status: 0, error: '관제소에 닿지 못했다'};
  await applyEdit(t, 0, 1, 'new', false); await flush();
  var f = sent[0][1];
  r.push([JSON.parse(f.pk), f.before.length, JSON.parse(f.set), ED === null, said.slice(), painted]);
  for (var a of [{ok: false, status: 400, error: '거절', sql_state: '23502'}, {ok: false, status: 504, expired: true, error: '기한'},
                 {ok: false, status: 504, timeout: true, unknown: true, error: '시간 초과'}]) {
    said.length = 0; t = edit(); var e = ED; answer = a;
    await applyEdit(t, 0, 1, 'new', false); await flush();
    r.push([ED === e, e.err ? e.err.n : null, said.length]);
  }
  t = edit(); ED.gone = true;                                // 다시 읽어 버린 칸 — 보내지 않는다
  var before = sent.length; await applyEdit(t, 0, 1, 'new', false); r.push(sent.length - before);
  console.log(JSON.stringify(r));
})();
""")
    assert out[0][0] == {"ID": "1"} and out[0][1] == 200 and out[0][2] == {"NAME": "new"}
    assert out[0][3] is True and out[0][5] == 1
    assert len(out[0][4]) == 1 and out[0][4][0].startswith("고친 결과를 아직 모른다") and "원래 값 그대로" not in out[0][4][0]
    assert out[1:] == [[True, 2, 0], [True, 2, 0], [False, None, 1], 0]


def test_host_of_shows_ssh_target():
    out = _node(_func(_js(), "hostOf") + """
console.log(JSON.stringify([
  hostOf({host: '127.0.0.1', port: 5433, ssh: 'esq@jump.example'}),
  hostOf({host: 'db.example', port: 5432, ssh: ''}),
  hostOf({url_mode: true, effective_url: 'jdbc:postgresql://h:1/x'})]));""")
    assert out == ["127.0.0.1:5433 · SSH esq@jump.example", "db.example:5432", "jdbc:postgresql://h:1/x"]


def test_where_shows_ssh_target():
    out = _node(_func(_js(), "where") + """
console.log(JSON.stringify([
  where({host: '127.0.0.1', port: 5433, database: 'esqtest', ssh: 'esq@jump.example'}),
  where({host: 'db.example', port: 5432, database: 'x', ssh: ''}),
  where({url_mode: true, effective_url: 'jdbc:postgresql://h:1/x'})]));""")
    assert out == ["127.0.0.1:5433 · SSH esq@jump.example · esqtest", "db.example:5432 · x", "jdbc:postgresql://h:1/x"]


def test_dialog_has_ssh_field_and_url_mode_turns_it_off():
    js = _js()
    assert "SSH 터널(선택)" in js
    assert "사람@호스트 — 비우면 직접 붙는다. 호스트·포트는 SSH 서버에서 본 주소다" in js
    body = _func(js, "openDialog")
    assert "inp('ssh'" in body and "F.ssh.disabled = on" in body
    assert re.search(r"ssh:\s*F\.urlMode\.checked\s*\?\s*''\s*:\s*F\.ssh\.value", body)


# ---------------------------------------------------------------- 판 3 — 보는 저장소를 따라간다(설계 8절)

def _first(body):
    m = re.search(r'<div id="dbb"[^>]* data-repo-first="([^"]*)"', body)
    assert m, "셸에 data-repo-first 가 없다"
    return m.group(1)


@pytest.fixture
def scoped():
    ui.clear_scope()
    yield
    ui.clear_scope()
    config.set_request_base(None)


def test_first_repo_order_query_then_cookie_then_local(scoped):
    """사내 길 — 잠시 보기(주소 `?repo=`)가 쿠키를 이기고, 쿠키가 없으면 빈 글(화면 스크립트가 localStorage 로 내려간다)."""
    import scope
    ui.set_scope("aa", None)
    assert dbb_page.first_repo() == "aa" and _first(_body()) == "aa"         # 쿠키
    ui.set_scope("aa", "bb")
    assert _first(_body()) == "bb"                                            # ?repo= 가 이긴다
    ui.set_scope("aa", scope.PEEK_ALL)
    assert _first(_body()) == "all"                                           # ?repo=all 은 이 화면만 전체
    ui.set_scope("", None)
    assert _first(_body()) == "undecided"                                     # 「안 정함」 — 화면 스크립트가 전체로 접는다
    ui.set_scope(None, None)
    assert _first(_body()) == ""                                              # 쿠키 없음 → localStorage


def test_first_repo_relay_starts_from_all(scoped):
    """사외 길 — 쿠키가 떨어지므로 탭이 기억한 값(주소 `repo=`), 없으면 「전체」다. localStorage 로 내려가지 않는다."""
    config.set_request_base("/watchdog/c/alice")
    ui.set_scope(None, None)
    assert _first(_body()) == "all"
    ui.set_scope("aa", None)
    assert _first(_body()) == "aa"


@pytest.fixture
def live_repos(monkeypatch):
    import helpers
    import repos
    import tracker
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(config, "BASE_PATH", "")
    c = tracker.connect()
    for key in ("aa", "bb-vapid"):
        repos.add(c, key, github=f"own/{key}", base="main")
    c.close()
    with helpers.LiveConsole() as lc:
        yield lc


def _get(lc, path, headers):
    code, _h, body = lc.request("GET", path, headers, None)
    return code, body.decode("utf-8", "replace") if isinstance(body, bytes) else body


def test_first_repo_through_the_console_cookie_query_and_relay(live_repos, monkeypatch):
    """진짜 소켓 — 콘솔 들머리(`scope.entry`)가 쿠키·주소를 읽은 값이 셸까지 온다. 사외 길은 쿠키를 무시하고 주소가 없으면 「전체」다."""
    code, body = _get(live_repos, "/dbbench", {"Cookie": "wd_repo_8097=aa"})
    assert code == 200 and _first(body) == "aa"
    code, body = _get(live_repos, "/dbbench?repo=bb-vapid", {"Cookie": "wd_repo_8097=aa"})
    assert code == 200 and _first(body) == "bb-vapid"
    code, body = _get(live_repos, "/dbbench?repo=zz", {"Cookie": "wd_repo_8097=aa"})
    assert code == 200 and _first(body) == "aa"                               # 모르는 주소 값은 잠시 보기가 아니다
    code, body = _get(live_repos, "/dbbench", {})
    assert code == 200 and _first(body) == ""
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, body = _get(live_repos, "/dbbench", {"Cookie": "wd_repo_8097=aa"})
    assert code == 200 and _first(body) == "all"
    code, body = _get(live_repos, "/dbbench?repo=bb-vapid", {})
    assert code == 200 and _first(body) == "bb-vapid"


def test_screen_follows_and_joins_the_picker_text(scoped):
    """작업대는 따라가는 화면이다 — 고르개 판 「따라가는 화면」 줄에 이름이 든다(「저장소를 가리지 않는다」 줄은 이슈 #20485 4-1 로 어디에도 없다)."""
    import scope
    import scope_picker
    assert scope.follow_screen(dbb_page.PATH)
    text = scope_picker.follows_text()
    assert "머지 큐 · DB · 메뉴 숫자" in text


def _repo_probe(first, stored, events):
    """화면 스크립트의 `wordRepo`·`readRepo` 만 떼어 node 로 돌린다 — 첫 값과 `wd:scope` 낱말이 무엇이 되는지 잰다."""
    src = _js()
    a = src.index("  function wordRepo(w){")
    b = src.index("  function writeRepo(v){")
    return ("var root={getAttribute:function(){return " + json.dumps(first) + ";}};"
            "var window={localStorage:{getItem:function(){return " + json.dumps(stored) + ";}}};"
            "var REPO_KEY='k';" + src[a:b]
            + "console.log(JSON.stringify([readRepo()].concat(" + json.dumps(events) + ".map(wordRepo))));")


def test_script_first_repo_and_scope_words():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    cases = [("aa", "bb", ["all", "none", "undecided", "", "aa"], ["aa", "*", "*", "*", "*", "aa"]),
             ("", "bb", [], ["bb"]),
             ("", None, [], ["*"]),
             ("all", "bb", [], ["*"])]
    for first, stored, events, want in cases:
        r = subprocess.run([node, "-e", _repo_probe(first, stored, events)], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
        assert json.loads(r.stdout) == want, (first, stored)


def test_script_listens_to_scope_change_and_remembers_it():
    """따라간 값도 localStorage 에 적는다 — 보는 저장소를 「전체」로 고른 뒤 다시 실으면 쿠키가 없어 localStorage 로 내려가므로, 옛 값이 남으면
    고르개(전체)와 작업대가 갈린다(판 3 리뷰)."""
    src = _js()
    i = src.index("document.addEventListener('wd:scope'")
    block = src[i:src.index("});", i)]
    assert "load()" in block and "writeRepo(v)" in block


def test_pending_apply_marks_use_difference_not_edit_note():
    """이슈 #20279 판 2 어긋남 36 — 반영 대기 표지(`.dbb-st`·`.dbb-dml`·띠)는 `difference`, `edit_note` 는 「적기」 몫."""
    js = _js()
    assert "edit_note" not in js
    assert "el('span', {'class': 'dbb-st warn'}, icon('difference'), '반영 대기')" in js
    assert "el('div', {'class': 'dbb-dml', role: 'status'}, icon('difference')," in js
