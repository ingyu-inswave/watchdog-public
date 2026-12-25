"""web/mymenu.js(이슈 #1647 설계 6.6) — node 로 순수 함수를, 글자로 손맛 값 계약을 잰다. DOM 동작은 tests/live/my-menu.mjs.

글자 못 박기는 계약 값(decisions.md 8절 손맛 값 — 끌기 가장자리 90px·한 틱 26px·16ms 틱·유예 10초·진동 10ms·줄인 움직임)과
설계 3.2 의 「`[data-reorder]` 를 쓰지 않는다」뿐이다 — 코드 짜임은 못 박지 않는다(판 3 사전 점검 F9). 서버가 그린 글과
JS 가 다시 그리는 글이 같은지는 짝 시험 하나가 잰다(F8)."""
import json
import os
import re
import shutil
import subprocess

import pytest

import config
import menu_days
import mymenu
import mymenu_page
import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(HERE, "web", "mymenu.js")


def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — mymenu.js 검사를 건너뛴다")
    js = "var W = {}; (new Function('window', %s))(W); var M = W._mymenu;\n%s" % (json.dumps(ui.MYMENU_JS), body)
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)      # 인자 하나는 128KB 까지라 표준 입력으로 준다
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_parses_and_runs_without_a_document():
    assert _node("console.log(JSON.stringify(Object.keys(M).sort()))") == sorted(
        ["jo", "suggest", "sugCopy", "msgIn", "msgOut", "msgHome", "badge", "failConn", "failReject", "body", "reason",
         "msgHide", "msgShow", "msgGroup", "msgReset", "between",           # 뒤 다섯은 「도구 모두」(이슈 #20252)
         "normName", "iga", "ro", "nameProblem", "fitNote", "shortNote", "pvTail", "clashList",   # 이름 바꾸기(이슈 #20485)
         "fold", "autoOn", "cuts", "changes", "statText",    # 저절로 행·끊는 줄·저장 줄(이슈 #20485 Task 6)
         "nextKey", "groupClashes", "groupClashText", "groupProblem", "groupCount", "groupWhy", "groupEmpty", "groupLoss",
         "groupChanges", "orderMoved", "toolsBody", "restBadge", "groupCap", "keepAfter", "outTip", "msgGDel", "msgGMove",   # 묶음 고치기(이슈 #20514)
         "stand", "ownText", "markOf", "nameMenu", "keepText", "toolsClashes", "toolsTeamSide", "teamHits", "memberClash", "teamBand",
         "skippedOf", "savedCount", "doneText", "lostText",   # 팀에 건 이름(이슈 #20622)
             "patch", "staleAt", "keptText"])                      # 이 기기에 남긴 초안(이슈 #20683)


def test_josa():
    assert _node("console.log(JSON.stringify(['일정','배치','Claude 계정','/zz-off'].map(M.jo)))") == ["을", "를", "을", "을(를)"]


def test_suggest_threshold_and_order():
    rows = [{"p": "/", "days": 30, "i": 0}, {"p": "/infra", "days": 29, "i": 20}, {"p": "/issues", "days": 29, "i": 3},
            {"p": "/decisions", "days": 29, "i": 6}, {"p": "/plan", "days": 22, "i": 5}, {"p": "/batch", "days": 23, "i": 21}]
    got = _node(f"console.log(JSON.stringify(M.suggest({json.dumps(rows)}, 23)))")
    assert got == ["/", "/issues", "/decisions", "/infra", "/batch"]


def test_suggest_copy_states():
    """문턱은 인자다 — JS 는 뿌리 `data-sug-min` 에서 읽는다(F8, 글자 23 없음)."""
    got = _node("console.log(JSON.stringify([M.sugCopy('ok',[{label:'지금',days:30},{label:'이슈',days:29}],23),"
                "M.sugCopy('ok',[],23), M.sugCopy('counting',[],23), M.sugCopy('failed',[],23), M.sugCopy('ok',[],9)]))")
    assert got[0] == {"btn": "30일 중 23일 이상 연 2화면으로 채우기", "meta": "지금 30일 · 이슈 29일 — 채운 뒤 저장해야 메뉴가 바뀐다"}
    assert got[1] == {"btn": None, "meta": "30일 중 23일 이상 연 화면이 없다 — 아래 목록에서 넣는다"}
    assert got[2] == {"btn": None, "meta": "30일 연 날을 세는 중이라 제안은 아직 없다 — 아래 목록에서 넣을 수 있다"}
    assert got[3] == {"btn": None, "meta": "30일 연 날을 세지 못해 제안이 없다 — 아래 목록에서 넣는다"}
    assert got[4]["meta"].startswith("30일 중 9일 이상")


def test_in_and_out_messages():
    got = _node("console.log(JSON.stringify([M.msgIn('일정',3), M.msgIn('일정',7), M.msgIn('배치',9),"
                "M.msgOut('일정','작업'), M.msgOut('/zz-off','')]))")
    assert got[0]["long"] == "「일정」을 내 메뉴 3째에 넣었다 — 폰 하단 탭 안. 저장 전"
    assert got[1] == {"short": "일정을 7째에 넣었다", "long": "「일정」을 내 메뉴 7째에 넣었다 — 폰 하단 탭 밖, 메뉴 시트 맨 아래 줄. 저장 전"}
    assert got[2]["long"] == "「배치」를 내 메뉴 9째에 넣었다 — 폰 하단 탭 밖, 메뉴 시트 맨 아래 줄 위. 저장 전"
    assert got[3] == {"short": "일정을 뺐다", "long": "「일정」을 뺐다 — 「도구 모두」 작업 묶음으로 돌아간다. 저장 전"}
    assert got[4]["long"] == "「/zz-off」을(를) 뺐다. 저장 전"


def test_badge_fail_and_body():
    got = _node("console.log(JSON.stringify([M.badge(6,1), M.badge(0,0), M.failConn(), M.failReject('모르는 화면: /x'),"
                "M.body('T',['/','/issues']), M.body('T',[])]))")
    assert got[:2] == ["6칸 · 꺼짐 1", "0칸"]
    assert got[2] == "저장하지 못했다 — 관제소가 지금 저장을 받지 못했다. 고친 이름과 묶음은 이 화면에 그대로 있으니 다시 저장한다"
    assert got[3] == "저장하지 못했다 — 콘솔이 받지 않았다(모르는 화면: /x). 고친 것은 이 화면에 남아 있다."
    assert got[4] == "token=T&n=2&p=%2F&p=%2Fissues" and got[5] == "token=T&n=0"


def test_norm_and_problem_match_the_server():
    got = _node("console.log(JSON.stringify([M.normName('  배치\\u3000  작업 '), M.normName('\\u1112\\u1161\\u11ab'),"
                "M.normName('a\\u2028b').err, M.nameProblem('가나다라마바사아자차카타파', '배치', {}, 12),"
                "M.nameProblem('대시보드', '배치', {'대시보드': 1}, 12), M.nameProblem('Git', 'git', {'git': 1}, 12),"
                "M.nameProblem('머지큐다섯', '머지 큐', {}, 4), M.iga('결정'), M.iga('머지'), M.ro('배치 작업'), M.ro('결정')]))")
    assert got[0] == {"v": "배치 작업", "err": ""} and got[1]["v"] == "한"
    assert got[2] == "줄바꿈·제어 글자는 넣지 않는다" and got[3] == "12자까지 적는다"
    assert got[4] == "「대시보드」가 이미 메뉴에 있다 — 다른 이름을 적는다" and got[5] == ""
    assert got[6] == "4자까지 적는다" and got[7:] == ["이", "가", "으로", "으로"]


def test_josa_ro_and_iga_edges():
    """「로」는 받침 없거나 ㄹ 받침, 한글이 아니면 두 꼴을 함께 — 서버 `mymenu._iga` 와 같은 「이(가)」."""
    got = _node("console.log(JSON.stringify([M.ro('머지'), M.ro('일정 달'), M.ro('Git'), M.iga('Git'), M.iga('')]))")
    assert got == ["로", "로", "(으)로", "이(가)", mymenu._iga("")]


def test_fit_notes():
    got = _node("console.log(JSON.stringify(["
                "M.fitNote({slot: true, lines: 1}), M.fitNote({slot: true, lines: 3}),"
                "M.fitNote({slot: true, lines: 2, tl: '계정', name: 'Claude 계정이야'}),"
                "M.fitNote({slot: true, lines: 3, short: '머지', rail: 2}),"
                "M.fitNote({slot: false, sheet: 2, rail: 1}), M.fitNote({slot: false, sheet: 1, rail: 1}), M.shortNote(2)]))")
    assert got[0] == ["", "폰 하단 탭 한 줄에 든다"]
    assert got[1] == ["warn", "폰 하단 탭에서는 두 줄까지만 보이고 뒤는 말줄임 — 아래 짧은 이름 칸에 적으면 하단 탭에는 그 이름이 선다"]
    assert got[2] == ["warn", "폰 하단 탭에서 두 줄로 선다 — 공장 짧은 이름 「계정」 대신 이 이름이 선다"
                              " — 아래 짧은 이름 칸에 적으면 하단 탭에는 그 이름이 선다"]
    assert got[3] == ["", "하단 탭에는 짧은 이름 「머지」가 선다 · 좁은 레일에서 두 줄로 선다 — 다 보인다"]
    assert got[4] == ["", "폰 메뉴 시트에서 두 줄로 선다 — 다 보인다"] and got[5] == ["", ""]
    assert got[6] == ["warn", "폰 하단 탭에서 두 줄로 선다"]


def test_preview_tail_skips_short_name_when_locked():
    """잠긴 이름에는 짧은 이름 칸이 안 열린다 — 따를 수 없는 안내를 하지 않는다(이슈 #20622)."""
    free, mixed, shut = _node("console.log(JSON.stringify([M.pvTail(1, 0), M.pvTail(1, 1), M.pvTail(0, 1)]))")
    assert free.endswith("든다. 짧은 이름 칸에 적거나 그대로 저장해도 된다")
    assert mixed.endswith("잠기지 않은 이름은 짧은 이름 칸에 적거나 그대로 저장해도 된다")
    assert "짧은 이름" not in shut and shut.endswith("팀이 잠근 이름이라 여기서는 못 줄인다")


def test_fit_notes_more():
    got = _node("console.log(JSON.stringify([M.fitNote({slot: false, sheet: 2, rail: 2}), M.fitNote({slot: false, sheet: 1, rail: 2}),"
                "M.fitNote({slot: true, lines: 1, short: '큐'}), M.shortNote(1), M.shortNote(0)]))")
    assert got[0] == ["", "폰 메뉴 시트·좁은 레일에서 두 줄로 선다 — 다 보인다"]
    assert got[1] == ["", "좁은 레일에서 두 줄로 선다 — 다 보인다"]
    assert got[2] == ["", "하단 탭에는 짧은 이름 「큐」가 선다"]
    assert got[3] == ["", "한 줄에 든다"] and got[4] == ["", ""]


def test_auto_on_matches_server():
    got = _node("console.log(JSON.stringify([M.autoOn(['/issues'], [], '/issues', '/field', true),"
                "M.autoOn(['/issues', '/field'], [], '/issues', '/field', true), M.autoOn(['/issues'], ['/field'], '/issues', '/field', true),"
                "M.autoOn(['/decisions'], [], '/issues', '/field', true), M.autoOn(['/issues'], [], '/issues', '/field', false)]))")
    assert got == [True, False, False, False, False]


def test_changes_list():
    """바꾼 것 목록 — 줄 차례와 글. 앞 넷 밖으로 밀린 짧은 이름은 남으니(결정 20485.23) 지움으로 말하지 않는다(사전 점검 P7)."""
    a = {"mine": ["/issues", "/merge", "/plan"], "home": "", "name": {"/batch": "배치"}, "tab": {"/plan": "일"},
         "hide": [], "order": [["/g", ["/docs", "/code"]]], "label": {}, "fl": {"/batch": "배치", "/merge": "머지 큐", "/plan": "일정", "/field": "기술지원",
                                                    "/code": "코드", "/docs": "문서"}, "slots": ["/issues", "/merge", "/plan"]}
    b = {"mine": ["/issues", "/merge", "/code", "/field"], "home": "/merge", "name": {"/docs": "문서함", "/batch": "배치"},
         "tab": {"/merge": "머지", "/plan": "일"}, "hide": ["/live"], "order": [["/g", ["/code", "/docs"]]], "label": {"/live": "관전"}, "fl": a["fl"],
         "slots": ["/issues", "/merge", "/code", "/field"]}
    got = _node(f"console.log(JSON.stringify(M.changes({json.dumps(a)}, {json.dumps(b)})))")
    assert got == ["이름 「문서」를 「문서함」으로", "짧은 이름 「머지」",
                   "「코드」 내 메뉴에 넣음", "「기술지원」 내 메뉴에 넣음", "「일정」 내 메뉴에서 뺌", "첫 화면 「머지 큐」",
                   "「관전」 숨김", "도구 모두 차례"]


def test_changes_list_other_lines():
    """지움·차례만 바뀜·첫 화면 풀기·되살림 — 같은 값이면 빈 목록."""
    fl = {"/batch": "배치", "/merge": "머지 큐", "/plan": "일정", "/issues": "이슈", "/live": "관전"}
    a = {"mine": ["/issues", "/merge"], "home": "/merge", "name": {"/batch": "배치 작업"}, "tab": {"/merge": "머지", "/plan": "일"},
         "hide": ["/live"], "order": [], "label": {}, "fl": fl, "slots": ["/issues", "/merge"]}
    b = dict(a, mine=["/merge", "/issues"], home="", name={}, tab={"/plan": "일"}, hide=[], label={"/batch": "배치"})
    got = _node(f"console.log(JSON.stringify([M.changes({json.dumps(a)}, {json.dumps(b)}), M.changes({json.dumps(a)}, {json.dumps(a)})]))")
    assert got[0] == ["이름 「배치 작업」을 공장 이름으로", "짧은 이름 「머지」 지움", "내 메뉴 차례", "첫 화면 풀기", "「관전」 되살림"]
    assert got[1] == []


def test_stat_text():
    got = _node("console.log(JSON.stringify([M.statText([], false, ''), M.statText(['가','나','다','라','마'], false, ''),"
                "M.statText(['가','나'], true, ''), M.statText([], false, 'edit'), M.statText([], true, 'edit'),"
                "M.statText(['가'], false, 'bad'), M.statText(['가'], true, 'bad')]))")
    assert got == ["저장한 그대로", "바꾼 것 5 — 가, 나, 다 외 2건", "바꾼 것 2", "고치는 중 — Enter로 적용하거나 바로 저장",
                   "고치는 중", "고칠 이름 1 — 그 칸 아래 줄을 본다", "고칠 이름 1"]


def test_stat_text_more():
    got = _node("console.log(JSON.stringify([M.statText(['가','나'], false, ''), M.statText(['가'], false, 'edit'),"
                "M.statText(['가'], true, 'edit')]))")
    assert got == ["바꾼 것 2 — 가, 나", "바꾼 것 1 — 가", "바꾼 것 1"]


# 서버 `str.casefold()` 와 갈리는 글자들 — JS `toLowerCase()` 는 ß·ẞ·ﬁ 를 펴지 않고 끝 시그마(ς)를 남긴다
FOLD_CASES = ["Straße", "STRASSE", "\u1e9e", "ΟΔΟΣ", "οδος", "οδοσ", "\ufb01le", "Git", "İstanbul", "ı", "ſ", "µ",
              "\u13a0\uab70", "배치 작업", ""]


def test_fold_matches_casefold():
    got = _node("console.log(JSON.stringify(%s.map(M.fold)))" % json.dumps(FOLD_CASES))
    assert got == [c.casefold() for c in FOLD_CASES]
    taken = {"strasse": 1}
    assert _node("console.log(JSON.stringify(M.nameProblem('Straße', '배치', %s, 12)))" % json.dumps(taken)) \
        == "「Straße」이(가) 이미 메뉴에 있다 — 다른 이름을 적는다"


def test_cuts_place_the_lines_after_the_fourth_tab():
    """끊는 줄(판단 58) — 첫째는 하단 탭 넷째 행 바로 뒤, 시트 바닥 넷(저절로 행도 든다)이 있을 때만. 둘째는 바닥 넷 끝 행 뒤,
    그 뒤가 있을 때만. `[경로, 'on'|'off'|'auto']` → `{at: 첫 줄 앞 행 자리, foot: 바닥 넷, at2: 둘째 줄 앞 행 자리}`(없으면 -1)."""
    seq = lambda *xs: [[p, k] for p, k in xs]
    cases = [
        seq(("/a", "on"), ("/issues", "on"), ("/field", "auto"), ("/b", "on"), ("/c", "on"), ("/d", "on")),
        seq(("/a", "on"), ("/b", "on"), ("/c", "on"), ("/issues", "on"), ("/field", "auto"), ("/d", "on")),
        seq(("/a", "on"), ("/b", "on"), ("/c", "on"), ("/issues", "on"), ("/field", "auto")),
        seq(("/a", "on"), ("/off", "off"), ("/b", "on"), ("/c", "on"), ("/d", "on")),
        seq(*[(f"/{i}", "on") for i in range(10)]),
    ]
    got = _node("console.log(JSON.stringify(%s.map(M.cuts)))" % json.dumps(cases))
    assert got[0] == {"at": 4, "foot": ["/field", "/d"], "at2": -1}
    assert got[1] == {"at": 3, "foot": ["/field", "/d"], "at2": -1}
    assert got[2] == {"at": 3, "foot": ["/field"], "at2": -1}
    assert got[3] == {"at": -1, "foot": [], "at2": -1}
    assert got[4] == {"at": 3, "foot": ["/4", "/5", "/6", "/7"], "at2": 7}


def test_fail_text_and_body_with_names():
    got = _node("console.log(JSON.stringify([M.failConn(), M.body('T', ['/issues'], '', undefined, '{}')]))")
    assert got[0] == "저장하지 못했다 — 관제소가 지금 저장을 받지 못했다. 고친 이름과 묶음은 이 화면에 그대로 있으니 다시 저장한다"
    assert got[1] == "token=T&n=1&p=%2Fissues&home=&names=%7B%7D"


def test_reject_reason_only_from_plain_text():
    """거절 이유는 평문 응답의 첫 줄만 — text/html(프록시 413·팀 모드 404 페이지) 첫 줄은 `<!doctype` 이라 'HTTP 상태'."""
    got = _node("console.log(JSON.stringify([M.reason(200,'text/plain; charset=utf-8','ok\\n'),"
                "M.reason(400,'text/plain; charset=utf-8','모르는 화면: /x\\n둘째 줄'),"
                "M.reason(413,'text/html; charset=utf-8','<!doctype html>\\n<p>too large'),"
                "M.reason(400,'text/plain',''), M.reason(200,'text/html','<!doctype html>'), M.reason(500,null,'x')]))")
    assert got == [None, "모르는 화면: /x", "HTTP 413", "HTTP 400", "HTTP 200", "HTTP 500"]


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "BASE_PATH", "")
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(mymenu, "_PREV", None)
    st = {"state": "ok", "days": {"/docs": 30, "/issues": 29}, "lo": "2026-10-29", "hi": "2026-11-27",
          "at": "2026-11-28 09:32", "err": None}
    monkeypatch.setattr(menu_days, "state", lambda log_path, today=None: st)

    def render(mine=()):
        ui.set_mine(mine)
        return mymenu_page.render_page("T", {}, str(tmp_path / "ops.log"))
    return render


def test_server_and_js_copy_agree(page):
    """서버가 처음 그린 글과 JS 가 고친 뒤 다시 그리는 글이 같다(F8) — 배지 둘, 제안 문턱(`data-sug-min`), 점선·못 셈 글."""
    html = page(("/issues", "/zz-off", "/docs"))
    mine_badge, rest_badge = re.findall(r'<span class="badge mm-badge"[^>]*>([^<]+)</span>', html)
    n_rest = len(re.findall(r'<li class="mm-row[^"]*" data-p=', html[html.index('data-card="rest"'):]))
    sug_min = int(re.search(r'data-sug-min="(\d+)"', html).group(1))
    # 이슈가 있고 대화·기술지원이 없으니 둘이 저절로 선다 — 배지 「· 저절로 2」(이슈 #20485 판단 63)
    got = _node(f"console.log(JSON.stringify([M.badge(2,1,2), M.restBadge({n_rest},{len(ui.NAV)}), M.sugCopy('ok',[],{sug_min}).meta]))")
    assert got[:2] == [mine_badge, rest_badge]
    assert got[2] == f"30일 중 {mymenu_page.SUGGEST_MIN}일 이상 연 화면이 없다 — 아래 목록에서 넣는다"
    js = ui.MYMENU_JS
    assert mymenu_page.CUT in js and mymenu_page.CUT_TOP in js    # 서버가 점선을 안 그린 초안에서 JS 가 세운다
    assert mymenu_page.NOTE["failed"][1] in js and mymenu_page.DAYS_SR["failed"] in js   # 세는 중 → 못 셈 바꿈
    assert not re.search(r"\b23\b", js)                            # 문턱은 뿌리에서 읽는다


# ── 묶음 고치기(이슈 #20514) ──────────────────────────────────────────────────

with open(os.path.join(HERE, "tests", "group_name_cases.json"), encoding="utf-8") as _f:
    GROUP_CASES = json.load(_f)["cases"]


def test_group_name_verdicts_match_the_server():
    """서버 `norm_group`·`group_clashes` 와 같은 입력 표 — 값과 거절 글이 같다."""
    got = _node("""console.log(JSON.stringify(%s.map(function(c){
      var gs = c.groups.map(function(n, i){ return ['/g' + i, n, n]; }), sc = {};
      c.screens.forEach(function(n, i){ sc['/s' + i] = n; });
      return M.groupProblem(c.raw, '/me', c.own, gs, sc, {}, %d); })))""" % (json.dumps(GROUP_CASES), mymenu.NAME_MAX))
    for c, g in zip(GROUP_CASES, got, strict=True):
        assert (g["err"], None if g["err"] else g["v"]) == (c["error"], c["value"]), c["why"]


def test_group_clashes_match_the_server():
    """초안 전체의 겹침 — 내가 지은 이름만 보고, 공장 이름 그대로인 묶음은 화면과 같아도 겹침이 아니다."""
    sets = [
        ([["/infra", "운영", "시스템"], ["/inbox", "인박스", "인박스"], ["+1", "인박스", ""]], {"/inbox": "인박스", "/ops": "운영"}),
        ([["/infra", "시스템", "시스템"], ["+1", "시스템", ""]], {}),
        ([["/infra", "OPS", "Ops"], ["+2", "ops", ""]], {"/a": "ops"}),
        ([["/infra", "", "시스템"], ["+2", "가", ""]], {"/a": "나"}),
    ]
    got = _node(f"console.log(JSON.stringify({json.dumps(sets)}.map(function(x){{ return M.groupClashes(x[0], x[1]); }})))")
    want = [[list(c) for c in mymenu.group_clashes([tuple(g) for g in gs], sc)] for gs, sc in sets]
    assert got == want
    for clash in [c for cs in want for c in cs]:
        assert _node(f"console.log(JSON.stringify(M.groupClashText({json.dumps(clash)})))") == mymenu.group_clash_text(clash)


def test_group_problem_lets_saved_clashes_through_and_sees_the_other_side():
    had = "(function(){ var h = {}; h[JSON.stringify(['알림', '+1', 'screen', '/n'])] = 1; return h; })()"
    got = _node("console.log(JSON.stringify(["
                f"M.groupProblem('알림', '+1', '', [], {{'/n': '알림'}}, {had}, 12).err,"      # 이미 저장된 겹침은 그대로 둔다
                f"M.groupProblem('알림', '+2', '', [], {{'/n': '알림'}}, {had}, 12).err,"
                "M.groupProblem('', '/infra', '시스템', [['+1', '시스템', '']], {}, {}, 12).err,"   # 공장 이름으로 돌리니 남이 지은 이름과 부딪친다
                "M.groupProblem('', '+1', '', [], {}, {}, 12, true).err]))")                     # 터치에는 Esc 가 없다
    assert got == ["", "「알림」은 화면 이름이다 — 묶음 이름은 화면 이름과 다르게 적는다",
                   "「시스템」 묶음이 이미 있다 — 다른 이름을 적는다",
                   "새 묶음은 이름이 있어야 한다 — 적거나 묶음 메뉴의 「묶음 지우기」로 걷는다"]


def test_next_key_is_the_largest_plus_one():
    got = _node("console.log(JSON.stringify([M.nextKey([]), M.nextKey(['/infra', '+2', '+10', '+x', '+3']), M.nextKey(['/a+9'])]))")
    assert got == ["+1", "+11", "+1"]
    assert all(ui.NEW_GROUP_RE.fullmatch(k) for k in got)


def test_group_texts_match_the_server():
    """셈·지우기 가는 곳·빈 묶음 줄·카드 배지 — 서버가 처음 그린 글과 화면이 다시 그리는 글이 같다."""
    P = mymenu_page
    counts = [(3, 0, 0), (0, 1, 0), (0, 0, 2), (5, 2, 1)]
    whys = [([], "작업"), (["비서"], "작업"), (["결정"], "작업"), (["가", "나", "다"], "기록"), (["가"], None)]
    empties = [([], 0, 0), (["비서"], 1, 0), (["비서", "결정"], 1, 1), (["Git"], 0, 1)]
    got = _node(f"console.log(JSON.stringify([{json.dumps(counts)}.map(function(x){{ return M.groupCount(x[0], x[1], x[2]); }}),"
                f"{json.dumps(whys)}.map(function(x){{ return M.groupWhy(x[0], x[1]); }}),"
                f"{json.dumps(empties)}.map(function(x){{ return M.groupEmpty(x[0], x[1], x[2]); }}),"
                "[M.groupLoss(1, 2, 0), M.groupLoss(0, 0, 1), M.groupLoss(0, 0, 0)]]))")
    assert got[0] == [P._gcount(*c) for c in counts]
    assert got[1] == [P._gwhy(*w) for w in whys]
    assert got[2] == [P._gempty(n, bool(m), bool(h)) for n, m, h in empties]
    assert got[3] == [f"{P.LOSS_NEW} 1 · {P.LOSS_REN} 2 — {P.LOSS_TAIL}", f"{P.LOSS_GONE} 1 — {P.LOSS_TAIL}", ""]
    assert P.GNEW_TAG in ui.MYMENU_JS


def test_group_changes_list():
    a = {"keys": ["/issues", "/infra", "/inbox", "+1"], "names": {"/issues": "작업", "/infra": "시스템", "/inbox": "인박스", "+1": "개발"}}
    b = {"keys": ["/infra", "/issues", "+1", "+2"], "names": {"/issues": "작업", "/infra": "운영", "+1": "개발", "+2": "저장소 관리"}}
    fac = {"/issues": "작업", "/infra": "시스템", "/inbox": "인박스"}
    got = _node(f"console.log(JSON.stringify([M.groupChanges({json.dumps(a)}, {json.dumps(b)}, {json.dumps(fac)}),"
                f"M.groupChanges({json.dumps(b)}, {json.dumps(a)}, {json.dumps(fac)}), M.groupChanges({json.dumps(a)}, {json.dumps(a)}, {json.dumps(fac)})]))")
    assert got[0] == ["묶음 「시스템」을 「운영」으로", "「인박스」 묶음 지움", "「저장소 관리」 묶음 더함", "묶음 차례"]
    assert got[1] == ["묶음 「운영」을 「시스템」으로", "「저장소 관리」 묶음 지움", "「인박스」 묶음 되살림", "묶음 차례"]
    assert got[2] == []


def test_changes_say_the_group_change_without_the_screen_order():
    """묶음 차례·이름·지움만 바꾸면 「도구 모두 차례」는 안 선다 — 지운 묶음을 따라간 화면도 그 묶음의 일이다. 화면을 옮기면 선다."""
    a = [["/issues", ["/plan", "/merge"]], ["/infra", ["/batch"]], ["/inbox", ["/secretary"]]]
    cases = [
        [["/infra", ["/batch"]], ["/issues", ["/plan", "/merge"]], ["/inbox", ["/secretary"]]],     # 차례만
        [["/issues", ["/plan", "/merge"]], ["/infra", ["/batch", "/secretary"]]],                   # 지움
        [*a, ["+1", []]],                                                                           # 빈 새 묶음
        [["/issues", ["/plan"]], ["/infra", ["/batch"]], ["/inbox", ["/secretary"]], ["+1", ["/merge"]]],   # 새 묶음으로 옮김 — 화면 줄이 말한다
        [["/issues", ["/merge", "/plan"]], ["/infra", ["/batch"]], ["/inbox", ["/secretary"]]],     # 안 차례
        [["/issues", ["/plan"]], ["/infra", ["/batch", "/merge"]], ["/inbox", ["/secretary"]]],     # 다른 묶음 끝으로 — 옮김 줄이 말한다
    ]
    assert _node(f"console.log(JSON.stringify({json.dumps(cases)}.map(function(b){{ return M.orderMoved({json.dumps(a)}, b); }})))") \
        == [False, False, False, False, True, False]


def test_changes_lists_each_screen_moved_to_another_group():
    """묶음을 옮긴 화면은 화면마다 한 줄(「알림」을 「운영」 묶음으로) — 묶음 지움이 끌고 간 화면은 말하지 않고, 그 뒤 다른 묶음으로 보낸 화면은 말한다.
    「도구 모두 차례」는 한 묶음 안 차례만."""
    fl = {"/a": "알림", "/b": "배치", "/c": "코드", "/d": "문서"}
    g = lambda keys, names: {"keys": keys, "names": names}
    base = {"mine": [], "home": "", "name": {}, "tab": {}, "hide": [], "label": {}, "fl": fl, "slots": [], "gfac": {}}
    a = dict(base, order=[["/x", ["/a", "/b"]], ["/y", ["/c"]], ["/z", ["/d"]]],
             groups=g(["/x", "/y", "/z"], {"/x": "작업", "/y": "운영", "/z": "기록"}))
    cases = {
        "move": dict(base, order=[["/x", ["/b"]], ["/y", ["/c", "/a"]], ["/z", ["/d"]]],
                     groups=g(["/x", "/y", "/z"], {"/x": "작업", "/y": "운영", "/z": "기록"})),
        "newgroup": dict(base, order=[["/x", ["/b"]], ["/y", ["/c"]], ["/z", ["/d"]], ["+1", ["/a"]]],
                         groups=g(["/x", "/y", "/z", "+1"], {"/x": "작업", "/y": "운영", "/z": "기록", "+1": ""})),
        # 「작업」 지움 — 「운영」(바로 앞이 없어 다음)으로 따라간 /a·/b 는 말하지 않는다
        "carried": dict(base, order=[["/y", ["/c", "/a", "/b"]], ["/z", ["/d"]]],
                        groups=g(["/y", "/z"], {"/y": "운영", "/z": "기록"})),
        # 지운 뒤 /a 를 「기록」으로 보냈다 — 이건 말한다
        "carried-then-moved": dict(base, order=[["/y", ["/c", "/b"]], ["/z", ["/d", "/a"]]],
                                   groups=g(["/y", "/z"], {"/y": "운영", "/z": "기록"})),
        "same": a,
        "inner-order": dict(a, order=[["/x", ["/b", "/a"]], ["/y", ["/c"]], ["/z", ["/d"]]]),
        "particle": dict(base, fl={"/a": "알림", "/b": "배치", "/c": "코드", "/d": "문서"}, order=[["/x", ["/a", "/b", "/c"]], ["/y", []], ["/z", ["/d"]]],
                         groups=g(["/x", "/y", "/z"], {"/x": "작업", "/y": "운영", "/z": "기록"})),
    }
    got = _node(f"var a = {json.dumps(a)}, cs = {json.dumps(cases)}; console.log(JSON.stringify(Object.keys(cs).map(function(k){{ return M.changes(a, cs[k]); }})))")
    assert got[0] == ["「알림」을 「운영」 묶음으로"]
    assert got[1] == ["새 묶음 더함", "「알림」을 새 묶음으로"]
    assert got[2] == ["「작업」 묶음 지움"]
    assert got[3] == ["「작업」 묶음 지움", "「알림」을 「기록」 묶음으로"]
    assert got[4] == [] and got[5] == ["도구 모두 차례"]
    assert got[6] == ["「코드」를 「작업」 묶음으로"]


def test_unnamed_new_group_as_the_destination_has_no_empty_quotes():
    """이름 없는 새 묶음이 이웃이면 「」 묶음이 아니라 「새 묶음」으로 말한다."""
    got = _node("console.log(JSON.stringify([M.groupWhy(['비서'], ''), M.groupWhy(['가', '나'], '').length, M.msgGDel('인박스', ['비서'], '').long,"
                "M.msgGDel('인박스', [], '').long]))")
    assert got[0] == "든 화면 「비서」는 새 묶음 끝으로 간다 — 저장 전에는 「바꾼 것 버리기」로 돌린다"
    assert "「」" not in "".join(map(str, got))
    assert got[2] == "「인박스」 묶음을 지웠다 — 든 화면 「비서」는 새 묶음 끝으로 갔다. 저장 전"


def test_tools_body_keeps_the_old_shape_and_the_kept_groups():
    none = {"order": [], "names": {}, "gone": []}
    keep = {"order": [["/old", ["/off"]]], "names": {"/old": "옛"}, "gone": ["/x"]}
    order = [["/infra", ["/batch"]], ["+1", []]]
    got = _node("console.log(JSON.stringify(["
                f"M.toolsBody([['/infra', ['/batch']]], [], {{}}, [], {json.dumps(none)}),"
                f"M.toolsBody({json.dumps(order)}, ['/live'], {{'/infra': '운영', '+1': '개발'}}, ['/inbox'], {json.dumps(keep)})]))")
    assert got[0] == {"order": [["/infra", ["/batch"]]], "hide": []}                # 묶음을 안 고친 저장은 옛 꼴 그대로
    assert got[1] == {"order": [*order, ["/old", ["/off"]]], "hide": ["/live"],
                      "names": {"/infra": "운영", "+1": "개발", "/old": "옛"}, "gone": ["/inbox", "/x"]}


def test_group_notices_and_out_tip():
    got = _node("console.log(JSON.stringify([M.msgGDel('인박스', ['비서'], '기록'), M.msgGDel('개발', ['가', '나'], '운영').long,"
                "M.msgGDel('개발', [], '운영').long, M.msgGMove('운영', 2).long, M.outTip('기록', false, false), M.outTip('기록', true, false),"
                "M.outTip('기록', false, true), M.statText([], false, 'new'), M.statText(['x'], true, 'new')]))")
    assert got[0] == {"short": "인박스 묶음을 지웠다",
                      "long": "「인박스」 묶음을 지웠다 — 든 화면 「비서」는 「기록」 묶음 끝으로 갔다. 저장 전"}
    assert got[1] == "「개발」 묶음을 지웠다 — 든 화면 2개는 「운영」 묶음 끝으로 갔다. 저장 전"
    assert got[2] == "「개발」 묶음을 지웠다. 저장 전" and got[3] == "「운영」 묶음을 2째로 옮겼다. 저장 전"
    assert got[4:7] == ["빼면 「기록」 묶음으로 돌아간다", "빼면 숨긴 화면으로 간다", "빼면 「이슈」 뒤에 저절로 선다"]
    assert got[7:] == ["새 묶음 — 이름을 적으면 저장할 수 있다", "이름을 적는다"]


def test_group_cap_and_what_a_reset_drops():
    """상한은 저장값이 이미 넘었으면 그 수까지다(서버 `mymenu._check_groups` 와 같은 판정). 상자가 없는 저장값은 「기본 차례로」를
    눌렀을 때만 걷는다 — 이름 하나를 공장 이름으로 되돌린 저장이 사이트가 숨긴 묶음의 이름을 지우지 않는다."""
    none = {"order": [], "names": {}, "gone": []}
    keep = {"order": [["/old", []]], "names": {"/old": "옛"}, "gone": ["/x"]}
    got = _node(f"var k={json.dumps(keep)};console.log(JSON.stringify([[M.groupCap(8, 5), M.groupCap(8, 9)],"
                "M.keepAfter(k, true), M.keepAfter(k, false)]))")
    assert got == [[8, 9], none, keep]


def test_feel_values_are_decisions_8():
    """decisions.md 8절 손맛 값 — 끌기 가장자리 90px·한 틱 최대 26px·16ms 틱, 유예 10초, 진동 10ms, 줄인 움직임이면 끔."""
    js = ui.MYMENU_JS
    for name, val in (("EDGE", 90), ("EDGE_MAX", 26), ("TICK", 16), ("GRACE", 10000), ("HAP", 10)):
        assert re.search(rf"\b{name}\s*=\s*{val}\b", js), name
    assert "prefers-reduced-motion" in js
    assert "data-reorder" not in js and "/issues/reorder" not in js     # 설계 3.2 — reorder.js 의 표식·주소를 쓰지 않는다


def test_node_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "--check", JS], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


def test_change_panel_is_shown_by_one_rule():
    """「바꾼 것 n」 펼침은 화면 스크립트의 `narrow()`(뿌리 폭) 하나가 `hidden` 으로 가른다 — CSS 가 창 폭 미디어로 다시 가르면
    뿌리가 창보다 좁을 때(600~630 창·좁은 판) 상태 글은 감춰지고 펼침은 안 서서 저장 줄이 빈다(Task 6 리뷰)."""
    css = ui.MYMENU_CSS
    assert ".mm-chg" not in css[css.index("@media (max-width:599px)"):]
    assert not re.search(r"\.mm-chg\{[^}]*display:none", css)
    js = ui.MYMENU_JS
    bar = js[js.index("  function bar(){"):js.index("  function quiet(){")]
    assert "var ch = changed(), n = narrow()" in bar and "var open = n && " in bar and "stat.hidden = !!open" in bar
